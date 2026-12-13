"""Rendering core: text mask, paint layer, compositing."""

from __future__ import annotations

import dataclasses
import math
import unicodedata
from collections.abc import Iterator
from functools import cache
from typing import Any, NamedTuple

from PIL import Image, ImageChops, ImageDraw

from textlogoroator.fonts import load_font
from textlogoroator.gradient import GradientField, LetterField, validate_gradient
from textlogoroator.paints import (
    LetterMask,
    Letters,
    PaintSet,
    font_fields,
    get_paint_set,
    param_fields,
    scale_params,
    validate_params,
)
from textlogoroator.shapes import ShapeError, pieces, shape_mask
from textlogoroator.spec import LogoSpec, PaintLayer
from textlogoroator.themes import RGB, PaintColors, resolve_colors


class RenderError(ValueError):
    """Raised when a LogoSpec cannot be rendered."""


def _check_sizes(spec: LogoSpec, ss: int) -> None:
    if ss < 1:
        raise RenderError(f"supersample must be at least 1, got {ss}")
    if spec.size < 1:
        raise RenderError(f"size must be at least 1, got {spec.size}")
    if spec.padding < 0:
        raise RenderError(f"padding must be at least 0, got {spec.padding}")


def shape_layout(
    spec: LogoSpec, ss: int, parts: tuple[str, ...] = ()
) -> tuple[Image.Image, tuple[int, int], tuple[int, int]]:
    """The SVG shape (or only ``parts``) at ``ss`` x output size, its top left on the canvas, and the output size.

    Parts are drawn on the whole drawing's area, so they are in the same place.
    """
    _check_sizes(spec, ss)
    assert spec.shape is not None
    try:
        shape = shape_mask(spec.shape, spec.size * ss, parts)
    except ShapeError as exc:
        raise RenderError(str(exc)) from exc
    out = (math.ceil(shape.width / ss) + 2 * spec.padding, spec.size + 2 * spec.padding)
    return shape, ((out[0] * ss - shape.width) // 2, spec.padding * ss), out


def _shape_mask(spec: LogoSpec, ss: int, parts: tuple[str, ...] = ()) -> tuple[Image.Image, tuple[int, int]]:
    """The SVG shape centered on its canvas, like the text in ``text_mask``."""
    shape, origin, out = shape_layout(spec, ss, parts)
    mask = Image.new("L", (out[0] * ss, out[1] * ss), 0)
    mask.paste(shape, origin)
    return mask, out


def area_mask(spec: LogoSpec, parts: tuple[str, ...] = (), supersample: int | None = None) -> Image.Image:
    """The mask that a layer with ``parts`` fills: the whole text or shape, or only those parts."""
    ss = spec.supersample if supersample is None else supersample
    if not parts:
        return text_mask(spec, ss)[0]
    if spec.shape is None:
        raise RenderError("Only an SVG shape has parts; remove the layer's parts to use text")
    return _shape_mask(spec, ss, tuple(parts))[0]


def _layout(spec: LogoSpec, ss: int):
    """Return ``(font, origin, canvas_size, output_size)`` for the text at ``ss`` x output size."""
    _check_sizes(spec, ss)
    if not spec.text.strip():
        raise RenderError("Text must not be empty")

    font = load_font(spec.font, spec.size * ss)
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    left, top, right, bottom = probe.multiline_textbbox((0, 0), spec.text, font=font, align="center")
    text_w, text_h = right - left, bottom - top

    out_w = math.ceil(text_w / ss) + 2 * spec.padding
    out_h = math.ceil(text_h / ss) + 2 * spec.padding
    canvas = (out_w * ss, out_h * ss)
    origin = ((canvas[0] - text_w) / 2 - left, (canvas[1] - text_h) / 2 - top)
    return font, origin, canvas, (out_w, out_h)


def text_mask(spec: LogoSpec, supersample: int | None = None) -> tuple[Image.Image, tuple[int, int]]:
    """Render the text as an ``"L"`` mask at ``supersample`` x output size.

    Returns ``(mask, output_size)``. The mask size is exactly ``output_size * supersample``.
    Multi-line text (``\\n``) is centre-aligned.
    """
    ss = spec.supersample if supersample is None else supersample
    if spec.shape is not None:
        return _shape_mask(spec, ss)
    font, origin, canvas, out_size = _layout(spec, ss)
    mask = Image.new("L", canvas, 0)
    ImageDraw.Draw(mask).multiline_text(origin, spec.text, font=font, fill=255, align="center")
    return mask, out_size


def _clusters(line: str) -> list[tuple[int, int]]:
    """``(start, end)`` of each character, keeping combining marks with their base."""
    spans: list[tuple[int, int]] = []
    for i, ch in enumerate(line):
        if spans and unicodedata.category(ch).startswith("M"):
            spans[-1] = (spans[-1][0], i + 1)
        else:
            spans.append((i, i + 1))
    return spans


def letter_positions(spec: LogoSpec, ss: int) -> Iterator[tuple[str, float, float]]:
    """``(character, x, y)`` of the top left of each character at ``ss`` x output size, placed as in ``text_mask``.

    Assumes left-to-right text without ligatures (Pillow's basic layout).
    """
    if spec.shape is not None:
        raise RenderError("An SVG shape has no characters")
    font, (ox, oy), _, _ = _layout(spec, ss)
    lines = spec.text.split("\n")
    # Mirrors ImageDraw.multiline_text(align="center") with its default spacing of 4.
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    line_height = probe.textbbox((0, 0), "A", font=font)[3] + 4
    widths = [font.getlength(line) for line in lines]
    for row, line in enumerate(lines):
        x0 = ox + (max(widths) - widths[row]) / 2
        for start, end in _clusters(line):
            cluster = line[start:end]
            # Measure with the preceding text so that kerning is included.
            x = x0 + font.getlength(line[:end]) - font.getlength(cluster)
            yield cluster, x, oy + row * line_height


def letter_masks(spec: LogoSpec, supersample: int | None = None, parts: tuple[str, ...] = ()) -> list[LetterMask]:
    """One cropped mask per visible character, placed as in ``text_mask``.

    For an SVG shape, one mask per separate piece of the shape (or of ``parts``).
    """
    ss = spec.supersample if supersample is None else supersample
    if spec.shape is not None or parts:
        return [LetterMask(mask, offset) for mask, offset in pieces(area_mask(spec, parts, ss))]
    font, _, canvas, _ = _layout(spec, ss)
    masks: list[LetterMask] = []
    for cluster, x, y in letter_positions(spec, ss):
        mask = Image.new("L", canvas, 0)
        ImageDraw.Draw(mask).text((x, y), cluster, font=font, fill=255)
        box = mask.getbbox()
        if box is not None:
            masks.append(LetterMask(mask.crop(box), box[:2]))
    return masks


def fade_box(spec: LogoSpec, span: str, parts: tuple[str, ...] = ()) -> tuple[int, int, int, int] | None:
    """The box that a gradient fades across, in output pixels: the text's (or the parts'), or the widest letter's."""
    if span == "letter":
        boxes = [(x, y, x + m.width, y + m.height) for m, (x, y) in letter_masks(spec, 1, parts)]
        return max(boxes, key=lambda b: b[2] - b[0], default=None)
    return area_mask(spec, parts, 1).getbbox()


class ResolvedLayer(NamedTuple):
    """A visible layer that has passed its checks, with its colors."""

    layer: PaintLayer
    paint_set: PaintSet
    params: Any  # in output pixels
    colors: PaintColors
    to_color: RGB | None
    fill: RGB | None  # fills the layer's area under its pattern


def resolve_layers(spec: LogoSpec) -> list[ResolvedLayer]:
    """Check every layer, and return the visible ones."""
    resolved_layers = []
    for layer in spec.effective_layers():
        paint_set = get_paint_set(layer.paint)
        params = layer.params if layer.params is not None else paint_set.Params()
        validate_params(paint_set, params)
        if not (math.isfinite(layer.offset_x) and math.isfinite(layer.offset_y)):
            raise RenderError("Layer offsets must be finite numbers")
        if not 0 <= layer.opacity <= 100:
            raise RenderError(f"Layer opacity must be from 0 to 100, got {layer.opacity:g}")
        if layer.gradient is not None:
            validate_gradient(paint_set, layer.gradient)
        layer_colors = resolve_colors(spec.palette, spec.background_role, layer.role, spec.base_role)
        to_color = None
        if layer.gradient is not None and layer.gradient.to_role is not None:
            to_color = spec.palette.get(layer.gradient.to_role)
        fill = spec.palette.get(layer.fill_role) if layer.fill_role is not None else None
        if layer.parts and spec.shape is None:
            raise RenderError("Only an SVG shape has parts; remove the layer's parts to use text")
        if layer.visible:
            if spec.font is not None:
                inherit = {f.name: spec.font for f in font_fields(paint_set) if not getattr(params, f.name)}
                params = dataclasses.replace(params, **inherit)
            resolved_layers.append(ResolvedLayer(layer, paint_set, params, layer_colors, to_color, fill))
    return resolved_layers


class LayerFade(NamedTuple):
    """What a layer's gradient does. All empty if the layer has none."""

    field: GradientField | None = None
    vary: dict[str, Any] = {}  # extra arguments for the paint set
    opacity_to: float | None = None


def layer_fade(resolved: ResolvedLayer, scaled: Any, mask: Image.Image, letters: Letters, ss: int) -> LayerFade:
    """Place a layer's gradient on the canvas. ``scaled`` is its params at ``ss`` x output size."""
    gradient, paint_set = resolved.layer.gradient, resolved.paint_set
    if gradient is None or not gradient.active:
        return LayerFade()
    if gradient.span == "letter" and letters():
        field = LetterField(gradient, letters(), mask.size)
    else:
        field = GradientField(gradient, mask.getbbox() or (0, 0, *mask.size))
    ramps = dict(gradient.to)
    opacity_to = ramps.pop("opacity", None)
    if not ramps:
        return LayerFade(field, {}, opacity_to)
    lengths = {f.name for f in param_fields(paint_set) if f.metadata.get("unit") == "px"}
    ramps = {name: value * ss if name in lengths else value for name, value in ramps.items()}
    return LayerFade(field, {"vary": field.vary(paint_set, scaled, ramps)}, opacity_to)


class Areas:
    """The mask and letters of each set of parts that layers fill, made when first asked for."""

    def __init__(self, spec: LogoSpec, ss: int, mask: Image.Image) -> None:
        self.spec, self.ss = spec, ss
        self._masks: dict[tuple[str, ...], Image.Image] = {(): mask}
        self._letters: dict[tuple[str, ...], Letters] = {}

    def mask(self, parts: tuple[str, ...]) -> Image.Image:
        if parts not in self._masks:
            self._masks[parts] = area_mask(self.spec, parts, self.ss)
        return self._masks[parts]

    def letters(self, parts: tuple[str, ...]) -> Letters:
        """A function that gives the letters, computed only if a paint set asks."""
        if parts not in self._letters:
            self._letters[parts] = cache(lambda: letter_masks(self.spec, self.ss, parts))
        return self._letters[parts]


def render_logo(spec: LogoSpec) -> Image.Image:
    """Render a logo. Returns ``RGBA`` if ``spec.transparent`` else ``RGB``."""
    resolved_layers = resolve_layers(spec)
    base_colors = resolve_colors(spec.palette, spec.background_role, None, spec.base_role)

    ss = spec.supersample
    mask, out_size = text_mask(spec, ss)
    canvas = mask.size
    areas = Areas(spec, ss, mask)

    bg_alpha = 0 if spec.transparent else 255
    image = Image.new("RGBA", canvas, (*base_colors.background, bg_alpha))

    if base_colors.base is not None:
        base = Image.new("RGBA", canvas, (*base_colors.base, 255))
        base.putalpha(mask)
        image.alpha_composite(base)

    for resolved in resolved_layers:
        layer, paint_set, params, layer_colors, to_color, fill = resolved
        scaled = scale_params(paint_set, params, ss)
        area, letters = areas.mask(layer.parts), areas.letters(layer.parts)
        field, extra, opacity_to = layer_fade(resolved, scaled, area, letters, ss)
        painted = paint_set.paint(canvas, area, layer_colors, scaled, letters, **extra)
        if to_color is not None:
            blend = field.colors(canvas, layer_colors.paint, to_color)
            blend.putalpha(painted.getchannel("A"))
            painted = blend
        if paint_set.needs_clip(params):
            painted.putalpha(ImageChops.multiply(painted.getchannel("A"), area))
        if fill is not None:
            under = Image.new("RGBA", canvas, (*fill, 255))
            under.putalpha(area)
            under.alpha_composite(painted)
            painted = under
        if opacity_to is not None:
            fade = field.alpha(canvas, layer.opacity, opacity_to)
            painted.putalpha(ImageChops.multiply(painted.getchannel("A"), fade))
        elif layer.opacity < 100:
            factor = layer.opacity / 100
            painted.putalpha(painted.getchannel("A").point(lambda a, k=factor: round(a * k)))
        shift = (round(layer.offset_x * ss), round(layer.offset_y * ss))
        if shift != (0, 0):
            # After clipping, so the letter shapes move with the pattern.
            moved = Image.new("RGBA", canvas, (0, 0, 0, 0))
            moved.paste(painted, shift)
            painted = moved
        image.alpha_composite(painted)

    if ss != 1:
        image = image.resize(out_size, Image.Resampling.LANCZOS)
    return image if spec.transparent else image.convert("RGB")
