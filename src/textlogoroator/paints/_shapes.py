"""The shapes that paint sets are made of, in canvas pixels.

``draw_shapes`` draws them for a PNG; ``textlogoroator.svg`` writes them to an SVG.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, NamedTuple

from PIL import ImageDraw

Point = tuple[float, float]


class Circle(NamedTuple):
    x: float
    y: float
    r: float


class Polygon(NamedTuple):
    points: list[Point]


class Stripe(NamedTuple):
    """A straight line with butt ends."""

    start: Point
    end: Point
    width: int


class Glyph(NamedTuple):
    """Text whose ink is centered on a point. SVG only: a PNG uses an image of the text."""

    text: str
    font: str | None  # as for ``fonts.resolve_font``
    size: int
    x: float
    y: float
    rotation: float  # degrees counter-clockwise


Shape = Circle | Polygon | Stripe | Glyph


def moved(shape: Circle | Polygon, dx: float, dy: float) -> Circle | Polygon:
    if isinstance(shape, Circle):
        return Circle(shape.x + dx, shape.y + dy, shape.r)
    return Polygon([(x + dx, y + dy) for x, y in shape.points])


def draw_shapes(draw: ImageDraw.ImageDraw, shapes: Iterable[Shape], fill: Any) -> None:
    for shape in shapes:
        if isinstance(shape, Circle):
            x, y, r = shape
            draw.ellipse((x - r, y - r, x + r, y + r), fill=fill)
        elif isinstance(shape, Polygon):
            draw.polygon(shape.points, fill=fill)
        elif isinstance(shape, Stripe):
            draw.line((*shape.start, *shape.end), fill=fill, width=shape.width)
        else:
            raise TypeError(f"Cannot draw {shape!r}")
