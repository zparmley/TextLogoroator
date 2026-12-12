"""Mark paint sets: one small shape repeated on a grid.

``crosses`` (lines through one point: x, *, ...), ``hashes`` (#), ``stars`` and
``glyphs`` (any character). Each draws its mark once as an ``"L"`` stamp, then
pastes the stamp at every grid point.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import cache
from typing import TYPE_CHECKING, Any

from PIL import Image, ImageDraw

from textlogoroator.fonts import load_font
from textlogoroator.paints import Letters, PaintError, register
from textlogoroator.paints._grid import mark_points
from textlogoroator.paints._shapes import Circle, Glyph, Polygon, Shape, draw_shapes, moved
from textlogoroator.paints.lines import CAPS, LinesParams, segment_polygons
from textlogoroator.themes import PaintColors

if TYPE_CHECKING:
    from textlogoroator.gradient import Vary


def _px(default: float, help: str, minimum: float = 0.5, **metadata: Any) -> Any:
    return field(default=default, metadata={"unit": "px", "min": minimum, "help": help, **metadata})


def _size(default: float, help: str) -> Any:
    return _px(default, help, 0.0, gradient=True)


def _deg(default: float, help: str, limit: float = 360.0, **metadata: Any) -> Any:
    return field(default=default, metadata={"unit": "deg", "min": -limit, "max": limit, "help": help, **metadata})


def _cap() -> Any:
    return field(
        default="butt",
        metadata={"choices": CAPS, "help": "Line ends; all but butt extend each end by half the width"},
    )


@dataclass(frozen=True)
class MarkParams:
    spacing: float = _px(14.0, "Distance between mark centers", 1.0, gradient=True)
    size: float = _size(10.0, "Mark size")
    rotation: float = _deg(0.0, "Rotation of each mark", gradient=True)
    angle: float = _deg(0.0, "Grid rotation")
    stagger: bool = field(
        default=False, metadata={"help": "Offset alternate rows by half a spacing (hex-like grid)"}
    )
    placement: str = field(
        default="center",
        metadata={
            "choices": ("center", "clip"),
            "help": "center: whole marks whose center is inside a letter; clip: cut marks at letter edges",
        },
    )


class _Marks:
    """Base class: subclasses give the shapes of one mark in ``mark``, and its size in ``reach``."""

    Params: type = MarkParams

    def needs_clip(self, params: MarkParams) -> bool:
        return params.placement == "clip"

    def stamp(self, params: Any) -> Image.Image:
        """One ``"L"`` mark, with its center at the center of the image."""
        c = math.ceil(self.reach(params)) + 1
        stamp = Image.new("L", (2 * c + 1, 2 * c + 1), 0)
        draw_shapes(ImageDraw.Draw(stamp), self.mark(params, c), 255)
        return stamp

    def reach(self, params: Any) -> float:
        """The farthest that a mark goes from its center."""
        raise NotImplementedError

    def mark(self, params: Any, c: int) -> Iterator[Circle | Polygon]:
        """The shapes of one mark, centered on ``(c, c)``."""
        raise NotImplementedError

    def shape_at(self, params: Any, x: float, y: float) -> Iterator[Shape]:
        """The shapes of one mark, centered on a canvas point."""
        for shape in self.mark(params, 0):
            yield moved(shape, x, y)

    def paint(
        self,
        size: tuple[int, int],
        mask: Image.Image,
        colors: PaintColors,
        params: MarkParams,
        letters: Letters | None = None,
        vary: Vary | None = None,
    ) -> Image.Image:
        w, h = size
        stamp_for = cache(self.stamp)
        alpha = Image.new("L", size, 0)
        for x, y, at in self._places(size, mask, params, vary):
            try:
                stamp = stamp_for(at)
            except PaintError:
                if vary is None:
                    raise
                continue  # faded to a size with no visible pixels
            sw, sh = stamp.size
            left, top = round(x - sw / 2), round(y - sh / 2)
            if left < w and top < h and left + sw > 0 and top + sh > 0:
                alpha.paste(255, (left, top), stamp)
        layer = Image.new("RGBA", size, (*colors.paint, 255))
        layer.putalpha(alpha)
        return layer

    def shapes(
        self,
        size: tuple[int, int],
        mask: Image.Image,
        params: MarkParams,
        letters: Letters | None = None,
        vary: Vary | None = None,
    ) -> Iterator[Shape]:
        w, h = size
        for x, y, at in self._places(size, mask, params, vary):
            # The canvas grid reaches far past its corners.
            reach = self.reach(at)
            if -reach < x < w + reach and -reach < y < h + reach:
                yield from self.shape_at(at, x, y)

    @staticmethod
    def _places(
        size: tuple[int, int], mask: Image.Image, params: MarkParams, vary: Vary | None
    ) -> Iterator[tuple[float, float, Any]]:
        """``(x, y, params there)`` of each mark."""
        w, h = size
        check_center = params.placement == "center"
        px = mask.load()

        def wanted(x: float, y: float) -> bool:
            return not check_center or (0 <= x < w and 0 <= y < h and px[int(x), int(y)] >= 128)

        for x, y, at in mark_points(size, params, vary, wanted):
            if at.size >= 0.5:
                yield x, y, at


def _stroke(
    center: int, t: float, length: float, angle: float, width: float, cap: str
) -> Iterator[Circle | Polygon]:
    """A line of ``length``, moved sideways from the center by ``t``."""
    line = LinesParams(width=width, angle=angle, cap=cap)
    polygon, circles = segment_polygons((t, -length / 2, length / 2), line, (2 * center, 2 * center))
    yield Polygon(polygon)
    yield from circles


@dataclass(frozen=True)
class CrossesParams(MarkParams):
    legs: int = field(
        default=2,
        metadata={"min": 1, "max": 24, "help": "Number of lines through the center: 2 looks like x, 3 like *"},
    )
    width: float = _px(2.0, "Line thickness", scales_with="size")
    cap: str = _cap()


class Crosses(_Marks):
    name = "crosses"
    Params = CrossesParams

    def reach(self, params: CrossesParams) -> float:
        return params.size / 2 + params.width

    def mark(self, params: CrossesParams, c: int) -> Iterator[Circle | Polygon]:
        # One leg is vertical, except that two legs make an x rather than a +.
        first = params.rotation + (45.0 if params.legs == 2 else 90.0)
        for i in range(params.legs):
            yield from _stroke(c, 0.0, params.size, first + i * 180.0 / params.legs, params.width, params.cap)


@dataclass(frozen=True)
class HashesParams(MarkParams):
    spacing: float = _px(18.0, "Distance between mark centers", 1.0, gradient=True)
    size: float = _size(14.0, "Length of each line")
    width: float = _px(1.5, "Line thickness", scales_with="size")
    gap: float = _px(5.0, "Distance between parallel lines", scales_with="size")
    slant: float = _deg(10.0, "Lean of the upright lines", 60.0)
    cap: str = _cap()


class Hashes(_Marks):
    name = "hashes"
    Params = HashesParams

    def reach(self, params: HashesParams) -> float:
        return math.hypot(params.size / 2 + params.width, params.gap / 2 + params.width)

    def mark(self, params: HashesParams, c: int) -> Iterator[Circle | Polygon]:
        for angle in (params.rotation, params.rotation + 90.0 - params.slant):
            for t in (-params.gap / 2, params.gap / 2):
                yield from _stroke(c, t, params.size, angle, params.width, params.cap)


@dataclass(frozen=True)
class StarsParams(MarkParams):
    size: float = _size(12.0, "Diameter, tip to tip")
    points: int = field(default=5, metadata={"min": 3, "max": 24, "help": "Number of points"})
    inner: int = field(
        default=38,
        metadata={
            "unit": "%",
            "min": 5,
            "max": 100,
            "help": "Inner radius as a percentage of the outer radius; smaller is spikier",
        },
    )


class Stars(_Marks):
    name = "stars"
    Params = StarsParams

    def reach(self, params: StarsParams) -> float:
        return params.size / 2

    def mark(self, params: StarsParams, c: int) -> Iterator[Circle | Polygon]:
        outer = params.size / 2
        polygon = []
        for i in range(2 * params.points):
            r = outer * params.inner / 100 if i % 2 else outer
            a = math.radians(90.0 + params.rotation + i * 180.0 / params.points)
            polygon.append((c + r * math.cos(a), c - r * math.sin(a)))
        yield Polygon(polygon)


@dataclass(frozen=True)
class GlyphsParams(MarkParams):
    char: str = field(default="o", metadata={"nonempty": True, "help": "Character (or short text) to repeat"})
    font: str = field(
        default="",
        metadata={"font": True, "help": "Font as Family[:Style] or a font file path; empty uses the logo's font"},
    )
    size: float = _size(18.0, "Font size")


class Glyphs(_Marks):
    name = "glyphs"
    Params = GlyphsParams

    def stamp(self, params: GlyphsParams) -> Image.Image:
        font = load_font(params.font or None, self._font_size(params))
        char = params.char.strip()
        left, top, right, bottom = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox((0, 0), char, font=font)
        stamp = Image.new("L", (math.ceil(right - left) + 4, math.ceil(bottom - top) + 4), 0)
        ImageDraw.Draw(stamp).text((2 - left, 2 - top), char, font=font, fill=255)
        box = stamp.getbbox()
        if box is None:
            raise PaintError(f"glyphs.char {params.char!r} has nothing to draw")
        stamp = stamp.crop(box)  # center the ink, not the text line
        if params.rotation % 360:
            stamp = stamp.rotate(params.rotation, Image.Resampling.BICUBIC, expand=True)
        return stamp

    @staticmethod
    def _font_size(params: GlyphsParams) -> int:
        return max(1, round(params.size))

    def reach(self, params: GlyphsParams) -> float:
        # Generous: the text can have several wide characters.
        return params.size * (len(params.char.strip()) + 1)

    def shape_at(self, params: GlyphsParams, x: float, y: float) -> Iterator[Shape]:
        yield Glyph(params.char.strip(), params.font or None, self._font_size(params), x, y, params.rotation)


for _paint_set in (Crosses(), Hashes(), Stars(), Glyphs()):
    register(_paint_set)
