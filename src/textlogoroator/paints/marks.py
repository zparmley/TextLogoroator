"""Mark paint sets: one small shape repeated on a grid.

``crosses`` (lines through one point: x, *, ...), ``hashes`` (#), ``stars`` and
``glyphs`` (any character). Each draws its mark once as an ``"L"`` stamp, then
pastes the stamp at every grid point.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from typing import Any

from PIL import Image, ImageDraw

from textlogoroator.fonts import load_font
from textlogoroator.paints import Letters, PaintError, register
from textlogoroator.paints._grid import grid_points
from textlogoroator.paints.lines import CAPS, LinesParams, segment_polygons
from textlogoroator.themes import PaintColors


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
    spacing: float = _px(14.0, "Distance between mark centers", 1.0)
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
    """Base class: subclasses draw one mark in ``stamp``."""

    Params: type = MarkParams

    def needs_clip(self, params: MarkParams) -> bool:
        return params.placement == "clip"

    def stamp(self, params: Any) -> Image.Image:
        """One ``"L"`` mark, with its center at the center of the image."""
        raise NotImplementedError

    def paint(
        self,
        size: tuple[int, int],
        mask: Image.Image,
        colors: PaintColors,
        params: MarkParams,
        letters: Letters | None = None,
        vary: Callable[[float, float], Any] | None = None,
    ) -> Image.Image:
        w, h = size
        stamp_for = cache(self.stamp)
        check_center = params.placement == "center"
        px = mask.load()
        alpha = Image.new("L", size, 0)
        for x, y in grid_points(size, params.spacing, params.angle, params.stagger):
            if check_center and (not (0 <= x < w and 0 <= y < h) or px[int(x), int(y)] < 128):
                continue
            at = params if vary is None else vary(x, y)
            if at.size < 0.5:
                continue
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


def _blank(radius: float) -> tuple[Image.Image, ImageDraw.ImageDraw, int]:
    """A square stamp that holds ``radius``, its drawing context, and its center pixel."""
    center = math.ceil(radius) + 1
    stamp = Image.new("L", (2 * center + 1, 2 * center + 1), 0)
    return stamp, ImageDraw.Draw(stamp), center


def _stroke(draw: ImageDraw.ImageDraw, center: int, t: float, length: float, angle: float, width: float, cap: str) -> None:
    """A line of ``length``, moved sideways from the center by ``t``."""
    line = LinesParams(width=width, angle=angle, cap=cap)
    polygon, circles = segment_polygons((t, -length / 2, length / 2), line, (2 * center, 2 * center))
    draw.polygon(polygon, fill=255)
    for box in circles:
        draw.ellipse(box, fill=255)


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

    def stamp(self, params: CrossesParams) -> Image.Image:
        stamp, draw, c = _blank(params.size / 2 + params.width)
        # One leg is vertical, except that two legs make an x rather than a +.
        first = params.rotation + (45.0 if params.legs == 2 else 90.0)
        for i in range(params.legs):
            _stroke(draw, c, 0.0, params.size, first + i * 180.0 / params.legs, params.width, params.cap)
        return stamp


@dataclass(frozen=True)
class HashesParams(MarkParams):
    spacing: float = _px(18.0, "Distance between mark centers", 1.0)
    size: float = _size(14.0, "Length of each line")
    width: float = _px(1.5, "Line thickness", scales_with="size")
    gap: float = _px(5.0, "Distance between parallel lines", scales_with="size")
    slant: float = _deg(10.0, "Lean of the upright lines", 60.0)
    cap: str = _cap()


class Hashes(_Marks):
    name = "hashes"
    Params = HashesParams

    def stamp(self, params: HashesParams) -> Image.Image:
        stamp, draw, c = _blank(math.hypot(params.size / 2 + params.width, params.gap / 2 + params.width))
        for angle in (params.rotation, params.rotation + 90.0 - params.slant):
            for t in (-params.gap / 2, params.gap / 2):
                _stroke(draw, c, t, params.size, angle, params.width, params.cap)
        return stamp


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

    def stamp(self, params: StarsParams) -> Image.Image:
        outer = params.size / 2
        stamp, draw, c = _blank(outer)
        polygon = []
        for i in range(2 * params.points):
            r = outer * params.inner / 100 if i % 2 else outer
            a = math.radians(90.0 + params.rotation + i * 180.0 / params.points)
            polygon.append((c + r * math.cos(a), c - r * math.sin(a)))
        draw.polygon(polygon, fill=255)
        return stamp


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
        font = load_font(params.font or None, max(1, round(params.size)))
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


for _paint_set in (Crosses(), Hashes(), Stars(), Glyphs()):
    register(_paint_set)
