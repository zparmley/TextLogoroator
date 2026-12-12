"""Paint sets: patterns painted over the letter shapes.

A paint set is an object registered in ``PAINT_SETS``. Each paint set has:

- ``name``: the registry name used by the CLI (``--paint NAME``) and the GUI.
- ``Params``: a frozen dataclass. Field defaults are the CLI/GUI defaults.
  Field ``metadata`` keys (all optional):
    ``unit``    ``"px"`` lengths are scaled by the renderer's supersample factor;
                ``"deg"`` and ``"%"`` are informational.
    ``min`` / ``max``  inclusive numeric bounds checked by ``validate_params``.
    ``choices`` allowed values for ``str`` fields.
    ``nonempty`` ``True`` if a ``str`` field must not be blank.
    ``font``    ``True`` for a font name or font file path. The renderer replaces
                an empty value with the logo's font.
    ``gradient`` ``True`` if a ``float`` field can follow a layer gradient.
    ``scales_with`` name of a length field; when that field follows a gradient,
                this one changes in proportion.
    ``help``    one-line description for CLI help and GUI tooltips.
- ``paint(size, mask, colors, params, letters) -> RGBA Image``: draws the pattern on a
  transparent canvas of ``size``. ``params`` lengths are already scaled.
  ``letters()`` returns one ``LetterMask`` per visible character (computed on
  first use); most paint sets ignore it. A paint set with ``gradient`` fields also
  takes ``vary`` (``gradient.Vary``): if given, ``vary(x, y)`` returns the params there.
- ``needs_clip(params) -> bool``: ``True`` if the renderer must clip the
  layer to the letter mask; ``False`` if the paint set placed marks itself.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator
from typing import Any, NamedTuple, Protocol

from PIL import Image

from textlogoroator.paints._shapes import Shape
from textlogoroator.themes import PaintColors


class LetterMask(NamedTuple):
    """One character's ``"L"`` mask, cropped; ``offset`` is its top-left on the canvas."""

    mask: Image.Image
    offset: tuple[int, int]


Letters = Callable[[], list[LetterMask]]


class PaintSet(Protocol):
    name: str
    Params: type

    def paint(
        self,
        size: tuple[int, int],
        mask: Image.Image,
        colors: PaintColors,
        params: Any,
        letters: Letters | None = None,
        # Also ``vary``, if any field has ``gradient`` metadata.
    ) -> Image.Image: ...

    def shapes(
        self, size: tuple[int, int], mask: Image.Image, params: Any, letters: Letters | None = None
    ) -> Iterator[Shape]:
        """The same pattern as ``paint``, for an SVG. Takes ``vary`` as ``paint`` does."""
        ...

    def needs_clip(self, params: Any) -> bool: ...


class PaintError(ValueError):
    """Raised for an unknown paint set or invalid paint parameters."""


PAINT_SETS: dict[str, PaintSet] = {}


def register(paint_set: PaintSet) -> PaintSet:
    PAINT_SETS[paint_set.name] = paint_set
    return paint_set


def get_paint_set(name: str) -> PaintSet:
    try:
        return PAINT_SETS[name]
    except KeyError:
        raise PaintError(f"Unknown paint set {name!r}; available: {', '.join(PAINT_SETS)}") from None


def param_fields(paint_set: PaintSet) -> tuple[dataclasses.Field, ...]:
    return dataclasses.fields(paint_set.Params)


def default_params(paint_set: PaintSet) -> Any:
    return paint_set.Params()


def validate_params(paint_set: PaintSet, params: Any) -> None:
    """Check ``params`` against field ``min``/``max``/``choices`` metadata."""
    if not isinstance(params, paint_set.Params):
        raise PaintError(f"Params for {paint_set.name!r} must be {paint_set.Params.__name__}")
    for f in param_fields(paint_set):
        value = getattr(params, f.name)
        meta = f.metadata
        label = f"{paint_set.name}.{f.name}"
        if "min" in meta and value < meta["min"]:
            raise PaintError(f"{label} must be >= {meta['min']}, got {value}")
        if "max" in meta and value > meta["max"]:
            raise PaintError(f"{label} must be <= {meta['max']}, got {value}")
        if meta.get("nonempty") and not value.strip():
            raise PaintError(f"{label} must not be empty")
        if "choices" in meta and value not in meta["choices"]:
            raise PaintError(f"{label} must be one of {', '.join(meta['choices'])}, got {value!r}")


def font_fields(paint_set: PaintSet) -> tuple[dataclasses.Field, ...]:
    return tuple(f for f in param_fields(paint_set) if f.metadata.get("font"))


def scale_params(paint_set: PaintSet, params: Any, factor: float) -> Any:
    """Return ``params`` with every ``unit="px"`` field multiplied by ``factor``."""
    changes = {
        f.name: getattr(params, f.name) * factor
        for f in param_fields(paint_set)
        if f.metadata.get("unit") == "px"
    }
    return dataclasses.replace(params, **changes)


# Register built-in paint sets.
from textlogoroator.paints import dots as _dots  # noqa: E402,F401
from textlogoroator.paints import lines as _lines  # noqa: E402,F401
from textlogoroator.paints import marks as _marks  # noqa: E402,F401
