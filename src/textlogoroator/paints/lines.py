"""``lines`` and ``lines-stretch`` paint sets: parallel stripes over the letters.

``lines`` paints a stripe wherever it crosses a letter. ``lines-stretch`` paints
each stripe as one segment from the first letter it touches to the last one,
across the gaps between letters. Both take an ``overhang`` that moves each
segment end along the line (positive: past the letter edge; negative: short of
it) and a ``cap`` style for the segment ends.

A stripe "touches" a letter where any part of its thickness covers the letter
mask. Segments are found in a rotated copy of the mask where the stripes run
horizontally, then drawn as polygons in canvas space.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from PIL import Image, ImageChops, ImageDraw

from textlogoroator.paints import register
from textlogoroator.paints._grid import rotated_basis
from textlogoroator.themes import PaintColors

CAPS = ("butt", "square", "round", "pointed")
_RUN = re.compile(rb"[^\x00]+")
_MASK_THRESHOLD = 128  # anti-aliased mask pixels at or above this count as letter


@dataclass(frozen=True)
class LinesParams:
    spacing: float = field(
        default=10.0, metadata={"unit": "px", "min": 1.0, "help": "Distance between line centers"}
    )
    width: float = field(default=3.0, metadata={"unit": "px", "min": 0.5, "help": "Line thickness"})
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


@dataclass(frozen=True)
class LinesStretchParams(LinesParams):
    pass


Segment = tuple[float, float, float]  # (t across lines, s0, s1 along the line), canvas-centred


def line_segments(mask: Image.Image, params: LinesParams, stretch: bool) -> list[Segment]:
    """Segments where each stripe's band touches the mask, before overhang and caps.

    ``s`` and ``t`` are measured from the canvas centre along ``u`` and ``v`` of
    ``rotated_basis(params.angle)``. With ``stretch`` each stripe gives at most
    one segment, from its first to its last touch.
    """
    w, h = mask.size
    cx, cy = w / 2, h / 2
    u, v = rotated_basis(params.angle)
    half_width = params.width / 2
    side = math.ceil(math.hypot(w, h)) + 2 * math.ceil(half_width) + 2
    half = side / 2
    # Output pixel (i, j) samples canvas point centre + (i - half) * u + (j - half) * v.
    affine = (u[0], v[0], cx - half * (u[0] + v[0]), u[1], v[1], cy - half * (u[1] + v[1]))
    binary = mask.point(lambda p: 255 if p >= _MASK_THRESHOLD else 0)
    rotated = binary.transform((side, side), Image.Transform.AFFINE, affine, Image.Resampling.NEAREST)

    segments: list[Segment] = []
    n = math.ceil(half / params.spacing) + 1
    for k in range(-n, n + 1):
        t = k * params.spacing
        top = max(0, math.floor(half + t - half_width))
        bottom = min(side, max(top + 1, math.ceil(half + t + half_width)))
        if top >= side or bottom <= 0:
            continue
        row = _band_row(rotated, top, bottom)
        runs = [(m.start(), m.end()) for m in _RUN.finditer(row)]
        if not runs:
            continue
        if stretch:
            runs = [(runs[0][0], runs[-1][1])]
        segments.extend((t, a - half, b - half) for a, b in runs)
    return segments


def _band_row(rotated: Image.Image, top: int, bottom: int) -> bytes:
    """One row of bytes, non-zero where any row in ``[top, bottom)`` is non-zero."""
    row = rotated.crop((0, top, rotated.width, top + 1))
    for y in range(top + 1, bottom):
        row = ImageChops.lighter(row, rotated.crop((0, y, rotated.width, y + 1)))
    return row.tobytes()


def segment_polygons(
    segment: Segment, params: LinesParams, size: tuple[int, int]
) -> tuple[list[tuple[float, float]], list[tuple[float, float, float, float]]]:
    """Polygon (and end circles for round caps) for one segment, after overhang and cap."""
    t, s0, s1 = segment
    s0 -= params.overhang
    s1 += params.overhang
    if s1 <= s0:
        return [], []
    r = params.width / 2
    if params.cap == "square":
        s0, s1 = s0 - r, s1 + r
    cx, cy = size[0] / 2, size[1] / 2
    u, v = rotated_basis(params.angle)

    def pt(s: float, d: float) -> tuple[float, float]:
        return (cx + s * u[0] + (t + d) * v[0], cy + s * u[1] + (t + d) * v[1])

    polygon = [pt(s0, -r), pt(s1, -r), pt(s1, r), pt(s0, r)]
    circles: list[tuple[float, float, float, float]] = []
    if params.cap == "pointed":
        polygon = [pt(s0, -r), pt(s1, -r), pt(s1 + r, 0), pt(s1, r), pt(s0, r), pt(s0 - r, 0)]
    elif params.cap == "round":
        for s in (s0, s1):
            x, y = pt(s, 0)
            circles.append((x - r, y - r, x + r, y + r))
    return polygon, circles


class Lines:
    name = "lines"
    Params = LinesParams
    stretch = False

    def needs_clip(self, params: LinesParams) -> bool:
        # The classic look: full-canvas stripes clipped to the letter outlines.
        return not self.stretch and params.overhang == 0 and params.cap == "butt"

    def paint(
        self, size: tuple[int, int], mask: Image.Image, colors: PaintColors, params: LinesParams
    ) -> Image.Image:
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        fill = (*colors.paint, 255)
        if self.needs_clip(params):
            self._paint_stripes(draw, size, params, fill)
            return layer
        for segment in line_segments(mask, params, self.stretch):
            polygon, circles = segment_polygons(segment, params, size)
            if polygon:
                draw.polygon(polygon, fill=fill)
            for box in circles:
                draw.ellipse(box, fill=fill)
        return layer

    @staticmethod
    def _paint_stripes(draw: ImageDraw.ImageDraw, size: tuple[int, int], params: LinesParams, fill) -> None:
        w, h = size
        width = max(1, round(params.width))
        cx, cy = w / 2, h / 2
        half = math.hypot(w, h) / 2 + params.width
        n = math.ceil(half / params.spacing) + 1
        u, v = rotated_basis(params.angle)  # u: along the line, v: across lines
        for k in range(-n, n + 1):
            ox, oy = cx + k * params.spacing * v[0], cy + k * params.spacing * v[1]
            draw.line(
                (ox - half * u[0], oy - half * u[1], ox + half * u[0], oy + half * u[1]),
                fill=fill,
                width=width,
            )


class LinesStretch(Lines):
    name = "lines-stretch"
    Params = LinesStretchParams
    stretch = True


register(Lines())
register(LinesStretch())
