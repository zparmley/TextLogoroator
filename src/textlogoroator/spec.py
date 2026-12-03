"""LogoSpec: every input to one logo render."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from textlogoroator.fonts import DEFAULT_FONT
from textlogoroator.themes import Palette, PaintColors, resolve_colors

DEFAULT_SIZE = 200
DEFAULT_PADDING = 40
DEFAULT_PAINT = "dots"
DEFAULT_SUPERSAMPLE = 4


@dataclass(frozen=True)
class LogoSpec:
    """All inputs to ``render_logo``. The CLI and the GUI both build one of these."""

    text: str
    palette: Palette
    font: str = DEFAULT_FONT
    size: int = DEFAULT_SIZE
    padding: int = DEFAULT_PADDING
    paint: str = DEFAULT_PAINT
    # Instance of the paint set's ``Params``; ``None`` uses its defaults.
    paint_params: Any = None
    background_role: str | None = None
    paint_role: str | None = None
    base_role: str | None = None
    transparent: bool = False
    supersample: int = DEFAULT_SUPERSAMPLE

    def colors(self) -> PaintColors:
        return resolve_colors(self.palette, self.background_role, self.paint_role, self.base_role)
