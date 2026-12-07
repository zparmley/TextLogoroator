"""Layer gradients: settings that change gradually across the text.

A ``Gradient`` says where the fade runs, and gives the To value of each setting
that follows it. The From value is the setting's normal value.
See ``docs/plans/gradients.md``.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import cache
from typing import Any

from PIL import Image

from textlogoroator.blend import blend_steps
from textlogoroator.paints import PaintError, PaintSet, param_fields
from textlogoroator.paints._grid import rotated_basis
from textlogoroator.themes import RGB

SHAPES = ("linear", "radial-out", "radial-in")
_RADIAL_SAMPLES = 60_000  # points at which a radial fade is computed, before smoothing
_LEVELS = 256  # marks are drawn in this many steps, so that stamps can be reused


@dataclass(frozen=True)
class Gradient:
    angle: float = 0.0  # degrees counter-clockwise; 0 runs left to right
    start: float = 0.0  # percent across the text
    end: float = 100.0
    mid: float = 50.0  # percent from start to end where the halfway value falls
    # To values: "opacity", or a paint param with ``gradient`` metadata.
    to: Mapping[str, float] = field(default_factory=dict)
    to_role: str | None = None  # theme key of the To color
    # "radial-out" runs from the center (From) to the farthest corner of the text; "radial-in" is the reverse.
    shape: str = "linear"
    center_x: float = 50.0  # radial: percent across the text, from the left
    center_y: float = 50.0  # radial: percent down the text, from the top

    @property
    def radial(self) -> bool:
        return self.shape != "linear"

    @property
    def active(self) -> bool:
        """True if any setting follows the gradient."""
        return bool(self.to) or self.to_role is not None

    def position(self, fraction: float) -> float:
        """Progress from 0 (From) to 1 (To) at ``fraction`` (0 to 1) of the way across the text."""
        t = (fraction * 100 - self.start) / (self.end - self.start)
        t = min(1.0, max(0.0, t))
        return t ** (math.log(0.5) / math.log(self.mid / 100))


#: Gradient settings that are single numbers.
SETTINGS = {f.name: f.default for f in dataclasses.fields(Gradient) if f.name not in ("to", "to_role", "shape")}


def gradient_limits(paint_set: PaintSet) -> dict[str, tuple[float, float]]:
    """Settings of a layer with ``paint_set`` that can follow a gradient, with their ranges."""
    limits = {"opacity": (0.0, 100.0)}
    for f in param_fields(paint_set):
        if f.metadata.get("gradient"):
            limits[f.name] = (f.metadata.get("min", -math.inf), f.metadata.get("max", math.inf))
    return limits


def validate_gradient(paint_set: PaintSet, gradient: Gradient) -> None:
    for name in SETTINGS:
        if not math.isfinite(getattr(gradient, name)):
            raise PaintError(f"Gradient {name} must be a finite number")
    if not 0 <= gradient.start < gradient.end <= 100:
        raise PaintError("Gradient start and end must be from 0 to 100, with start less than end")
    if not 1 <= gradient.mid <= 99:
        raise PaintError(f"Gradient mid must be from 1 to 99, got {gradient.mid:g}")
    if gradient.shape not in SHAPES:
        raise PaintError(f"Gradient shape must be one of {', '.join(SHAPES)}, got {gradient.shape!r}")
    if not (0 <= gradient.center_x <= 100 and 0 <= gradient.center_y <= 100):
        raise PaintError("Gradient center must be from 0 to 100")
    limits = gradient_limits(paint_set)
    for name, value in gradient.to.items():
        if name not in limits:
            raise PaintError(f"{paint_set.name}.{name} cannot follow a gradient; supported: {', '.join(limits)}")
        low, high = limits[name]
        if not (math.isfinite(value) and low <= value <= high):
            raise PaintError(f"Gradient {paint_set.name}.{name} must be from {low:g} to {high:g}, got {value:g}")


@dataclass(frozen=True)
class Vary:
    """Params that depend on the position: call with a canvas point."""

    at: Callable[[float, float], Any]
    ends: tuple[Any, Any]  # params at From and To

    def __call__(self, x: float, y: float) -> Any:
        return self.at(x, y)


class GradientField:
    """A gradient placed on a canvas. ``box`` is the text's bounding box."""

    def __init__(self, gradient: Gradient, box: tuple[int, int, int, int]) -> None:
        self.gradient = gradient
        self.u = rotated_basis(gradient.angle)[0]
        self.low, self.high = self._extent(box)
        left, top, right, bottom = box
        self.cx = left + (right - left) * gradient.center_x / 100
        self.cy = top + (bottom - top) * gradient.center_y / 100
        self.radius = max(math.hypot(x - self.cx, y - self.cy) for x in (left, right) for y in (top, bottom)) or 1

    def _extent(self, box: tuple[int, int, int, int]) -> tuple[float, float]:
        left, top, right, bottom = box
        along = [x * self.u[0] + y * self.u[1] for x in (left, right) for y in (top, bottom)]
        return min(along), max(along)

    def _progress(self, along: float) -> float:
        return self.gradient.position((along - self.low) / ((self.high - self.low) or 1))

    def at(self, x: float, y: float) -> float:
        """Progress from 0 (From) to 1 (To) at a canvas point."""
        if self.gradient.radial:
            fraction = math.hypot(x - self.cx, y - self.cy) / self.radius
            return self.gradient.position(1 - fraction if self.gradient.shape == "radial-in" else fraction)
        return self._progress(x * self.u[0] + y * self.u[1])

    def alpha(self, size: tuple[int, int], start: float, end: float) -> Image.Image:
        """``"L"`` mask that fades from ``start`` to ``end`` percent."""
        if self.gradient.radial:
            return self._radial_alpha(size, start, end)
        low, high = self._extent((0, 0, *size))
        low -= 1
        # One sample per pixel along the gradient, then spread over the canvas.
        strip = Image.new("L", (math.ceil(high - low) + 2, 1))
        percents = (start + (end - start) * self._progress(low + i + 0.5) for i in range(strip.width))
        strip.putdata([round(p * 2.55) for p in percents])
        return strip.transform(
            size, Image.Transform.AFFINE, (self.u[0], self.u[1], -low, 0, 0, 0.5), Image.Resampling.NEAREST
        )

    def _radial_alpha(self, size: tuple[int, int], start: float, end: float) -> Image.Image:
        # Computed at a lower resolution, then enlarged smoothly.
        step = max(1, round(math.sqrt(size[0] * size[1] / _RADIAL_SAMPLES)))
        w, h = math.ceil(size[0] / step), math.ceil(size[1] / step)
        small = Image.new("L", (w, h))
        small.putdata([
            round((start + (end - start) * self.at((i + 0.5) * step, (j + 0.5) * step)) * 2.55)
            for j in range(h)
            for i in range(w)
        ])
        return small.resize((w * step, h * step), Image.Resampling.BILINEAR).crop((0, 0, *size))

    def colors(self, size: tuple[int, int], start: RGB, end: RGB) -> Image.Image:
        """``"RGB"`` image that fades from ``start`` to ``end``."""
        progress = self.alpha(size, 0, 100)
        channels = zip(*blend_steps(start, end))
        return Image.merge("RGB", [progress.point(list(channel)) for channel in channels])

    def vary(self, paint_set: PaintSet, params: Any, to: Mapping[str, float]) -> Vary:
        """Return a function that gives the params at a canvas point. ``to`` lengths are already scaled."""
        scaled = [f for f in param_fields(paint_set) if f.metadata.get("scales_with") in to]

        @cache
        def at_level(level: int) -> Any:
            t = level / (_LEVELS - 1)
            changes = {name: (1 - t) * getattr(params, name) + t * end for name, end in to.items()}
            for f in scaled:
                # The largest mark has the set thickness; smaller ones are in proportion.
                source = f.metadata["scales_with"]
                largest = max(getattr(params, source), to[source])
                if largest:
                    changes[f.name] = getattr(params, f.name) * changes[source] / largest
            return dataclasses.replace(params, **changes)

        return Vary(lambda x, y: at_level(round(self.at(x, y) * (_LEVELS - 1))), (at_level(0), at_level(_LEVELS - 1)))
