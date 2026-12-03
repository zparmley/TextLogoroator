"""``lines`` paint set: parallel stripes, clipped to the letters."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from PIL import Image, ImageDraw

from textlogoroator.paints import register
from textlogoroator.paints._grid import rotated_basis
from textlogoroator.themes import PaintColors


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


class Lines:
    name = "lines"
    Params = LinesParams

    def needs_clip(self, params: LinesParams) -> bool:
        return True

    def paint(
        self, size: tuple[int, int], mask: Image.Image, colors: PaintColors, params: LinesParams
    ) -> Image.Image:
        w, h = size
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        fill = (*colors.paint, 255)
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
        return layer


register(Lines())
