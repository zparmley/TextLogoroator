"""LogoSpec: every input to one logo render."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from textlogoroator.gradient import Gradient
from textlogoroator.themes import Palette, PaintColors, resolve_colors

DEFAULT_SIZE = 200
DEFAULT_PADDING = 40
DEFAULT_PAINT = "dots"
DEFAULT_SUPERSAMPLE = 4


@dataclass(frozen=True)
class PaintLayer:
    """One paint pass composited over the background and optional letter fill."""

    paint: str = DEFAULT_PAINT
    # Instance of the paint set's ``Params``; ``None`` uses its defaults.
    params: Any = None
    role: str | None = None
    visible: bool = True
    # Moves the whole painted layer, in output pixels (positive: right, down).
    offset_x: float = 0.0
    offset_y: float = 0.0
    opacity: float = 100.0  # percent
    gradient: Gradient | None = None
    # Names of the SVG shape's parts that this layer fills (``shapes.shape_parts``); empty: all of it.
    parts: tuple[str, ...] = ()
    # Theme key of a color that fills the layer's letters (or parts) under its pattern.
    fill_role: str | None = None


@dataclass(frozen=True)
class LogoSpec:
    """All inputs to ``render_logo``. The CLI and the GUI both build one of these."""

    text: str
    palette: Palette
    # "Family:Style", "Family", or a font file path; None uses fonts.default_font().
    font: str | None = None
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
    # An SVG file drawn instead of the text; ``size`` is then its height.
    shape: Path | None = None
    # Ordered bottom-to-top paint layers. When set, overrides ``paint``,
    # ``paint_params``, and ``paint_role``.
    layers: tuple[PaintLayer, ...] | None = None

    def effective_layers(self) -> tuple[PaintLayer, ...]:
        """Return ordered (bottom-to-top) paint layers for this spec."""
        if self.layers is not None:
            return self.layers
        return (PaintLayer(paint=self.paint, params=self.paint_params, role=self.paint_role),)

    def colors(self, paint_role: str | None = None) -> PaintColors:
        role = self.paint_role if paint_role is None else paint_role
        return resolve_colors(self.palette, self.background_role, role, self.base_role)
