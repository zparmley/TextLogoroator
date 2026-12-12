"""``lines`` and ``lines-stretch`` paint sets: parallel stripes over the letters.

``lines`` paints a stripe wherever it crosses a letter. ``lines-stretch`` paints
each stripe as one segment from the first letter it touches to the last one,
across the gaps between letters; with ``span="letter"`` each stripe is instead
stretched inside each character separately. Both take an ``overhang`` that moves each
segment end along the line (positive: past the letter edge; negative: short of
it) and a ``cap`` style for the segment ends.

A stripe "touches" a letter where any part of its thickness covers the letter
mask. Segments are found in a rotated copy of the mask where the stripes run
horizontally, then drawn as polygons in canvas space.

When ``width`` follows a gradient, stripes taper: ``vary(x, y)`` gives the params
at each point along a stripe. When ``spacing`` follows a gradient, stripes spread
out across their direction, whatever the gradient's angle is.
"""

from __future__ import annotations

import dataclasses
import math
import re
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING
from dataclasses import dataclass, field

from PIL import Image, ImageChops, ImageDraw

from textlogoroator.paints import Letters, register
from textlogoroator.paints._grid import rotated_basis
from textlogoroator.paints._shapes import Circle, Polygon, Shape, Stripe, draw_shapes
from textlogoroator.themes import PaintColors

if TYPE_CHECKING:
    from textlogoroator.gradient import Vary

CAPS = ("butt", "square", "round", "pointed")
_RUN = re.compile(rb"[^\x00]+")
_MASK_THRESHOLD = 128  # anti-aliased mask pixels at or above this count as letter


@dataclass(frozen=True)
class LinesParams:
    spacing: float = field(
        default=10.0, metadata={"unit": "px", "min": 1.0, "gradient": True, "help": "Distance between line centers"}
    )
    width: float = field(default=3.0, metadata={"unit": "px", "min": 0.0, "gradient": True, "help": "Line thickness"})
    angle: float = field(
        default=45.0,
        metadata={"unit": "deg", "min": -360.0, "max": 360.0, "help": "Line angle (0 = horizontal)"},
    )
    overhang: float = field(
        default=0.0,
        metadata={
            "unit": "px",
            "help": "Move each line end along the line: positive extends past the letter edge, negative stops short",
        },
    )
    cap: str = field(
        default="butt",
        metadata={
            "choices": CAPS,
            "help": "Line ends: butt (flat at the end), square (flat, extended by half the width), "
            "round, pointed",
        },
    )
    clip: bool = field(
        default=False,
        metadata={"help": "Cut lines at the letter edges. Lines with no overhang and butt ends are always cut"},
    )


@dataclass(frozen=True)
class LinesStretchParams(LinesParams):
    span: str = field(
        default="text",
        metadata={
            "choices": ("text", "letter"),
            "help": "text: stretch each line across the whole text; letter: across each character separately",
        },
    )


Segment = tuple[float, float, float]  # (t across lines, s0, s1 along the line), canvas-centred
WidthAt = Callable[[float, float], float]  # (s, t) -> line thickness

_TAPER_STEP = 8  # supersampled px between width samples along a tapered line
_MIN_WIDTH = 0.5  # supersampled px; thinner parts are not drawn


def _stops(s0: float, s1: float) -> list[float]:
    n = max(1, math.ceil((s1 - s0) / _TAPER_STEP))
    return [s0 + (s1 - s0) * i / n for i in range(n + 1)]


def line_segments(
    mask: Image.Image,
    params: LinesParams,
    stretch: bool,
    offset: tuple[int, int] = (0, 0),
    canvas: tuple[int, int] | None = None,
    width_at: WidthAt | None = None,
    stripes: list[float] | None = None,
) -> list[Segment]:
    """Segments where each stripe's band touches the mask, before overhang and caps.

    ``s`` and ``t`` are measured from the canvas centre along ``u`` and ``v`` of
    ``rotated_basis(params.angle)``. With ``stretch`` each stripe gives at most
    one segment, from its first to its last touch. A cropped ``mask`` needs its
    ``offset`` on the ``canvas``, so that stripes line up between letters.
    With ``width_at``, stripes taper, and ``params.width`` is the largest thickness.
    ``stripes`` gives the ``t`` of each stripe; by default they are evenly spaced.
    """
    w, h = mask.size
    cx, cy = w / 2, h / 2
    u, v = rotated_basis(params.angle)
    # Mask centre relative to the canvas centre, along u (ds) and v (dt).
    full_w, full_h = canvas or mask.size
    dx, dy = offset[0] + cx - full_w / 2, offset[1] + cy - full_h / 2
    ds, dt = dx * u[0] + dy * u[1], dx * v[0] + dy * v[1]
    half_width = params.width / 2
    side = math.ceil(math.hypot(w, h)) + 2 * math.ceil(half_width) + 2
    half = side / 2
    # Output pixel (i, j) samples canvas point centre + (i - half) * u + (j - half) * v.
    affine = (u[0], v[0], cx - half * (u[0] + v[0]), u[1], v[1], cy - half * (u[1] + v[1]))
    binary = mask.point(lambda p: 255 if p >= _MASK_THRESHOLD else 0)
    rotated = binary.transform((side, side), Image.Transform.AFFINE, affine, Image.Resampling.NEAREST)

    segments: list[Segment] = []
    if stripes is None:
        first = math.floor((dt - half) / params.spacing)
        last = math.ceil((dt + half) / params.spacing)
        stripes = [k * params.spacing for k in range(first, last + 1)]
    for t in stripes:
        row_t = half + t - dt
        top = max(0, math.floor(row_t - half_width))
        bottom = min(side, max(top + 1, math.ceil(row_t + half_width)))
        if top >= side or bottom <= 0:
            continue
        if width_at is None:
            row = _band_row(rotated, top, bottom)
        else:
            # Keep only the part of the band that the tapered stripe covers.
            stops = [(i, width_at(i - half + ds, t) / 2) for i in _stops(0, side)]
            stops = [(i, r) for i, r in stops if 2 * r >= _MIN_WIDTH]
            if len(stops) < 2:
                continue
            shape = Image.new("L", (side, bottom - top), 0)
            outline = [(i, row_t - r - top) for i, r in stops] + [(i, row_t + r - 1 - top) for i, r in reversed(stops)]
            ImageDraw.Draw(shape).polygon(outline, fill=255)
            band = ImageChops.darker(rotated.crop((0, top, side, bottom)), shape)
            row = _band_row(band, 0, bottom - top)
        runs = [(m.start(), m.end()) for m in _RUN.finditer(row)]
        if not runs:
            continue
        if stretch:
            runs = [(runs[0][0], runs[-1][1])]
        segments.extend((t, a - half + ds, b - half + ds) for a, b in runs)
    return segments


def _band_row(rotated: Image.Image, top: int, bottom: int) -> bytes:
    """One row of bytes, non-zero where any row in ``[top, bottom)`` is non-zero."""
    row = rotated.crop((0, top, rotated.width, top + 1))
    for y in range(top + 1, bottom):
        row = ImageChops.lighter(row, rotated.crop((0, y, rotated.width, y + 1)))
    return row.tobytes()


def segment_polygons(
    segment: Segment, params: LinesParams, size: tuple[int, int], width_at: WidthAt | None = None
) -> tuple[list[tuple[float, float]], list[Circle]]:
    """Polygon (and end circles for round caps) for one segment, after overhang and cap."""
    t, s0, s1 = segment
    s0 -= params.overhang
    s1 += params.overhang
    if s1 <= s0:
        return [], []
    half = {}  # half the thickness at each stop
    if width_at is None:
        r0 = r1 = params.width / 2
    else:
        stops = _stops(s0, s1)
        s0, s1 = stops[0], stops[-1]
        half = {s: width_at(s, t) / 2 for s in stops}
        r0, r1 = half[s0], half[s1]
    if params.cap == "square":
        s0, s1 = s0 - r0, s1 + r1
    half[s0], half[s1] = r0, r1
    cx, cy = size[0] / 2, size[1] / 2
    u, v = rotated_basis(params.angle)

    def pt(s: float, d: float) -> tuple[float, float]:
        return (cx + s * u[0] + (t + d) * v[0], cy + s * u[1] + (t + d) * v[1])

    along = sorted(half)
    upper = [pt(s, -half[s]) for s in along]
    lower = [pt(s, half[s]) for s in reversed(along)]
    polygon = upper + lower
    circles: list[Circle] = []
    if params.cap == "pointed":
        polygon = [*upper, pt(s1 + r1, 0), *lower, pt(s0 - r0, 0)]
    elif params.cap == "round":
        for s, r in ((s0, r0), (s1, r1)):
            circles.append(Circle(*pt(s, 0), r))
    return polygon, circles


def _spread(spacing_at: Callable[[float], float], limit: float) -> list[float]:
    """Stripe positions from ``-limit`` to ``limit``, out from 0, with a spacing that varies."""
    stripes = [0.0]
    for sign in (1, -1):
        t = 0.0
        while abs(t) < limit:
            # The spacing halfway to the next stripe.
            t += sign * spacing_at(t + sign * spacing_at(t) / 2)
            stripes.append(t)
    return sorted(stripes)


def visible_parts(segment: Segment, overhang: float, width_at: WidthAt) -> list[Segment]:
    """Split a tapered segment, after overhang, where it is too thin to draw."""
    t, s0, s1 = segment
    if s1 + overhang <= s0 - overhang:
        return []
    parts: list[list[float]] = [[]]
    for s in _stops(s0 - overhang, s1 + overhang):
        if width_at(s, t) >= _MIN_WIDTH:
            parts[-1].append(s)
        elif parts[-1]:
            parts.append([])
    return [(t, part[0], part[-1]) for part in parts if len(part) > 1]


class Lines:
    name = "lines"
    Params = LinesParams
    stretch = False

    def needs_clip(self, params: LinesParams) -> bool:
        return params.clip or self._plain(params)

    def _plain(self, params: LinesParams) -> bool:
        # The classic look: full-canvas stripes clipped to the letter outlines.
        return not self.stretch and params.overhang == 0 and params.cap == "butt"

    def paint(
        self,
        size: tuple[int, int],
        mask: Image.Image,
        colors: PaintColors,
        params: LinesParams,
        letters: Letters | None = None,
        vary: Vary | None = None,
    ) -> Image.Image:
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        draw_shapes(ImageDraw.Draw(layer), self.shapes(size, mask, params, letters, vary), (*colors.paint, 255))
        return layer

    def shapes(
        self,
        size: tuple[int, int],
        mask: Image.Image,
        params: LinesParams,
        letters: Letters | None = None,
        vary: Vary | None = None,
    ) -> Iterator[Shape]:
        width_at = None
        u, v = rotated_basis(params.angle)
        cx, cy = size[0] / 2, size[1] / 2
        if vary is not None and vary.ends[0].width != vary.ends[1].width:

            def width_at(s: float, t: float) -> float:
                return vary(cx + s * u[0] + t * v[0], cy + s * u[1] + t * v[1]).width

            widest = max(end.width for end in vary.ends)
            params = dataclasses.replace(params, width=widest)
        if params.width < _MIN_WIDTH / 2:
            return
        limit = math.hypot(*size) / 2 + params.width
        if vary is not None and vary.ends[0].spacing != vary.ends[1].spacing:
            at = vary.across(v, (cx, cy))
            stripes = _spread(lambda t: at(t).spacing, limit)
        else:
            n = math.ceil(limit / params.spacing) + 1
            stripes = [k * params.spacing for k in range(-n, n + 1)]
        if self._plain(params) and width_at is None:
            yield from self._stripes(size, params, stripes)
            return
        if self._plain(params):
            half = math.hypot(*size) / 2
            segments = [(t, -half, half) for t in stripes]
        else:
            segments = self._segments(size, mask, params, letters, width_at, stripes)
        if width_at is not None:
            segments = [part for segment in segments for part in visible_parts(segment, params.overhang, width_at)]
            params = dataclasses.replace(params, overhang=0.0)
        for segment in segments:
            polygon, circles = segment_polygons(segment, params, size, width_at)
            if polygon:
                yield Polygon(polygon)
            yield from circles

    def _segments(
        self,
        size: tuple[int, int],
        mask: Image.Image,
        params: LinesParams,
        letters: Letters | None,
        width_at: WidthAt | None,
        stripes: list[float],
    ) -> list[Segment]:
        return line_segments(mask, params, self.stretch, width_at=width_at, stripes=stripes)

    @staticmethod
    def _stripes(size: tuple[int, int], params: LinesParams, stripes: list[float]) -> Iterator[Stripe]:
        w, h = size
        width = max(1, round(params.width))
        cx, cy = w / 2, h / 2
        half = math.hypot(w, h) / 2 + params.width
        u, v = rotated_basis(params.angle)  # u: along the line, v: across lines
        for t in stripes:
            ox, oy = cx + t * v[0], cy + t * v[1]
            yield Stripe((ox - half * u[0], oy - half * u[1]), (ox + half * u[0], oy + half * u[1]), width)


class LinesStretch(Lines):
    name = "lines-stretch"
    Params = LinesStretchParams
    stretch = True

    def _segments(
        self,
        size: tuple[int, int],
        mask: Image.Image,
        params: LinesStretchParams,
        letters: Letters | None,
        width_at: WidthAt | None,
        stripes: list[float],
    ) -> list[Segment]:
        if params.span == "text":
            return super()._segments(size, mask, params, letters, width_at, stripes)
        if letters is None:
            raise ValueError("span='letter' needs letter masks")
        return [
            segment
            for letter in letters()
            for segment in line_segments(letter.mask, params, True, letter.offset, size, width_at, stripes)
        ]


register(Lines())
register(LinesStretch())
