"""``dots`` paint set: a grid of filled circles."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from PIL import Image, ImageDraw

from textlogoroator.paints import Letters, register
from textlogoroator.paints._grid import mark_points
from textlogoroator.paints._shapes import Circle, draw_shapes
from textlogoroator.themes import PaintColors

if TYPE_CHECKING:
    from textlogoroator.gradient import Vary


@dataclass(frozen=True)
class DotsParams:
    spacing: float = field(
        default=12.0, metadata={"unit": "px", "min": 1.0, "gradient": True, "help": "Distance between dot centers"}
    )
    radius: float = field(default=4.0, metadata={"unit": "px", "min": 0.0, "gradient": True, "help": "Dot radius"})
    angle: float = field(
        default=0.0, metadata={"unit": "deg", "min": -360.0, "max": 360.0, "help": "Grid rotation"}
    )
    stagger: bool = field(
        default=False, metadata={"help": "Offset alternate rows by half a spacing (hex-like grid)"}
    )
    placement: str = field(
        default="center",
        metadata={
            "choices": ("center", "clip"),
            "help": "center: whole dots whose center is inside a letter; clip: cut dots at letter edges",
        },
    )


class Dots:
    name = "dots"
    Params = DotsParams

    def needs_clip(self, params: DotsParams) -> bool:
        return params.placement == "clip"

    def paint(
        self,
        size: tuple[int, int],
        mask: Image.Image,
        colors: PaintColors,
        params: DotsParams,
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
        params: DotsParams,
        letters: Letters | None = None,
        vary: Vary | None = None,
    ) -> Iterator[Circle]:
        w, h = size
        check_center = params.placement == "center"
        px = mask.load()

        def wanted(x: float, y: float) -> bool:
            return not check_center or (0 <= x < w and 0 <= y < h and px[int(x), int(y)] >= 128)

        for x, y, at in mark_points(size, params, vary, wanted):
            r = at.radius
            if r < 0.25 or x < -r or y < -r or x > w + r or y > h + r:
                continue
            yield Circle(x, y, r)


register(Dots())
