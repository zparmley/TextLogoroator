"""``dots`` paint set: a grid of filled circles."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from PIL import Image, ImageDraw

from textlogoroator.paints import Letters, register
from textlogoroator.paints._grid import grid_points
from textlogoroator.themes import PaintColors


@dataclass(frozen=True)
class DotsParams:
    spacing: float = field(
        default=12.0, metadata={"unit": "px", "min": 1.0, "help": "Distance between dot centers"}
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
        vary: Callable[[float, float], DotsParams] | None = None,
    ) -> Image.Image:
        w, h = size
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        fill = (*colors.paint, 255)
        r = params.radius
        check_center = params.placement == "center"
        px = mask.load()
        for x, y in grid_points(size, params.spacing, params.angle, params.stagger):
            if vary is not None:
                r = vary(x, y).radius
            if r < 0.25:
                continue
            if x < -r or y < -r or x > w + r or y > h + r:
                continue
            if check_center:
                ix, iy = int(x), int(y)
                if not (0 <= ix < w and 0 <= iy < h) or px[ix, iy] < 128:
                    continue
            draw.ellipse((x - r, y - r, x + r, y + r), fill=fill)
        return layer


register(Dots())
