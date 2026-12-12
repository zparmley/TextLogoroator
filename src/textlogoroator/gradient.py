"""Layer gradients: settings that change gradually across the text.

A ``Gradient`` says where the fade runs, and gives the To value of each setting
that follows it. The From value is the setting's normal value.
See ``docs/plans/gradients.md``.
"""

from __future__ import annotations

import dataclasses
import itertools
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import cache
from typing import Any

from PIL import Image

from textlogoroator.blend import blend_steps
from textlogoroator.paints import LetterMask, PaintError, PaintSet, param_fields
from textlogoroator.paints._grid import rotated_basis
from textlogoroator.themes import RGB

SHAPES = ("linear", "radial-out", "radial-in")
SPANS = ("text", "letter")
_SAMPLES = 60_000  # points at which a radial or per-letter fade is computed, before smoothing
_LEVELS = 256  # marks are drawn in this many steps, so that stamps can be reused


def _sample_step(size: tuple[int, int]) -> int:
    """Pixels between the points at which a sampled fade is computed."""
    return max(1, round(math.sqrt(size[0] * size[1] / _SAMPLES)))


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

    span: str = "text"  # "letter": the fade restarts on each character

    @property
    def radial(self) -> bool:
        return self.shape != "linear"

    @property
    def active(self) -> bool:
        """True if any setting follows the gradient."""
        return bool(self.to) or self.to_role is not None

    def moved(self, name: str, percent: float) -> Gradient:
        """Set ``start``, ``mid`` or ``end`` as near to ``percent`` as it can go."""
        low, high = {"start": (0, self.end - 1), "end": (self.start + 1, 100), "mid": (1, 99)}[name]
        changed = dataclasses.replace(self, **{name: float(min(high, max(low, percent)))})
        # A fractional value from a recipe can leave less than 1 % between start and end.
        return changed if 0 <= changed.start < changed.end <= 100 else self

    def position(self, fraction: float) -> float:
        """Progress from 0 (From) to 1 (To) at ``fraction`` (0 to 1) of the way across the text."""
        t = (fraction * 100 - self.start) / (self.end - self.start)
        t = min(1.0, max(0.0, t))
        return t ** (math.log(0.5) / math.log(self.mid / 100))


#: Gradient settings that are single numbers.
SETTINGS = {f.name: f.default for f in dataclasses.fields(Gradient) if f.name not in ("to", "to_role", "shape", "span")}
#: Gradient settings with fixed choices.
CHOICES = {"shape": SHAPES, "span": SPANS}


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
    for name, choices in CHOICES.items():
        value = getattr(gradient, name)
        if value not in choices:
            raise PaintError(f"Gradient {name} must be one of {', '.join(choices)}, got {value!r}")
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
    # across(v, origin)(t): params at distance t from ``origin`` along the unit vector ``v``, for a
    # fade that runs along ``v`` whatever the gradient's angle is.
    across: Callable[[tuple[float, float], tuple[float, float]], Callable[[float], Any]]

    def __call__(self, x: float, y: float) -> Any:
        return self.at(x, y)


class GradientField:
    """A gradient placed on a canvas. ``box`` is the text's bounding box."""

    def __init__(self, gradient: Gradient, box: tuple[int, int, int, int]) -> None:
        self.gradient = gradient
        self.box = box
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

    def across(self, v: tuple[float, float], origin: tuple[float, float]) -> Callable[[float], float]:
        """Progress at distance ``t`` from ``origin`` along ``v``, for a fade that runs along ``v``.

        A linear fade runs whichever way along ``v`` is nearer to its angle.
        """
        g = self.gradient
        left, top, right, bottom = self.box
        ts = [(x - origin[0]) * v[0] + (y - origin[1]) * v[1] for x in (left, right) for y in (top, bottom)]
        low, high = min(ts), max(ts)
        if g.radial:
            cx = left + (right - left) * g.center_x / 100
            cy = top + (bottom - top) * g.center_y / 100
            center = (cx - origin[0]) * v[0] + (cy - origin[1]) * v[1]
            reach = max(high - center, center - low) or 1
            inward = g.shape == "radial-in"
            return lambda t: g.position(1 - abs(t - center) / reach if inward else abs(t - center) / reach)
        u = rotated_basis(g.angle)[0]
        flip = u[0] * v[0] + u[1] * v[1] < -1e-9
        return lambda t: g.position(((high - t) if flip else (t - low)) / ((high - low) or 1))

    def alpha(self, size: tuple[int, int], start: float, end: float) -> Image.Image:
        """``"L"`` mask that fades from ``start`` to ``end`` percent."""
        if self.gradient.radial:
            return self._sampled_alpha(size, start, end)
        low, high = self._extent((0, 0, *size))
        low -= 1
        # One sample per pixel along the gradient, then spread over the canvas.
        strip = Image.new("L", (math.ceil(high - low) + 2, 1))
        percents = (start + (end - start) * self._progress(low + i + 0.5) for i in range(strip.width))
        strip.putdata([round(p * 2.55) for p in percents])
        return strip.transform(
            size, Image.Transform.AFFINE, (self.u[0], self.u[1], -low, 0, 0, 0.5), Image.Resampling.NEAREST
        )

    def _sampled_alpha(self, size: tuple[int, int], start: float, end: float) -> Image.Image:
        # Computed at a lower resolution, then enlarged smoothly.
        step = _sample_step(size)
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

        def at_progress(progress: float) -> Any:
            return at_level(round(progress * (_LEVELS - 1)))

        def across(v: tuple[float, float], origin: tuple[float, float]) -> Callable[[float], Any]:
            progress = self.across(v, origin)
            return lambda t: at_progress(progress(t))

        return Vary(lambda x, y: at_progress(self.at(x, y)), (at_level(0), at_level(_LEVELS - 1)), across)


class LetterField(GradientField):
    """A gradient that restarts on each letter. Points between letters use the nearest one."""

    def __init__(self, gradient: Gradient, letters: list[LetterMask], size: tuple[int, int]) -> None:
        self.gradient = gradient
        self.size = size
        self.boxes = [(x, y, x + m.width, y + m.height) for m, (x, y) in letters]
        self.fields = [GradientField(gradient, box) for box in self.boxes]
        lefts, tops, rights, bottoms = zip(*self.boxes)
        self.box = (min(lefts), min(tops), max(rights), max(bottoms))  # for ``across``, which spans the text
        # 1 + the index of the letter at each pixel. Boxes alone can overlap (italics, kerning).
        labels = Image.new("I", size, 0)
        for i, (mask, offset) in enumerate(letters):
            labels.paste(i + 1, offset, mask.point(lambda p: 255 if p >= 128 else 0))
        self._labels = labels.load()
        self._progress_mask = cache(lambda canvas: self._sampled_alpha(canvas, 0, 100))

    def _nearest(self, x: float, y: float) -> int:
        def distance(i: int) -> tuple[float, float]:
            left, top, right, bottom = self.boxes[i]
            dx, dy = max(left - x, 0, x - right), max(top - y, 0, y - bottom)
            return dx * dx + dy * dy, abs(x - (left + right) / 2)

        return min(range(len(self.boxes)), key=distance)

    def letter_at(self, x: float, y: float) -> int:
        """Index of the letter whose fade a canvas point follows."""
        label = self._labels[int(x), int(y)] if 0 <= x < self.size[0] and 0 <= y < self.size[1] else 0
        return label - 1 if label else self._nearest(x, y)

    def at(self, x: float, y: float) -> float:
        return self.fields[self.letter_at(x, y)].at(x, y)

    def regions(self, size: tuple[int, int]) -> list[list[tuple[int, int, int, int]]]:
        """For each letter, the boxes ``(left, top, right, bottom)`` of the canvas that follow its fade.

        Found on the grid at which ``alpha`` computes the fade, so that they match a PNG.
        """
        step = _sample_step(size)
        columns, rows = math.ceil(size[0] / step), math.ceil(size[1] / step)
        found: list[list[tuple[int, int, int, int]]] = [[] for _ in self.fields]
        growing: dict[tuple[int, int, int], int] = {}  # (first column, end column, letter) -> first row
        for row in range(rows + 1):
            runs = set()
            if row < rows:
                labels = [self.letter_at((c + 0.5) * step, (row + 0.5) * step) for c in range(columns)]
                column = 0
                for letter, group in itertools.groupby(labels):
                    end = column + len(list(group))
                    runs.add((column, end, letter))
                    column = end
            for run, top in list(growing.items()):
                if run not in runs:  # rows of the same run become one box
                    first, end, letter = run
                    box = (first * step, top * step, min(end * step, size[0]), min(row * step, size[1]))
                    found[letter].append(box)
                    del growing[run]
            for run in runs:
                growing.setdefault(run, row)
        return found

    def alpha(self, size: tuple[int, int], start: float, end: float) -> Image.Image:
        return self._progress_mask(size).point([round((start + (end - start) * i / 255) * 2.55) for i in range(256)])
