"""Rendering core: text mask, paint layer, compositing."""

from __future__ import annotations

import math

from PIL import Image, ImageChops, ImageDraw

from textlogoroator.fonts import load_font
from textlogoroator.paints import get_paint_set, scale_params, validate_params
from textlogoroator.spec import LogoSpec
from textlogoroator.themes import resolve_colors


class RenderError(ValueError):
    """Raised when a LogoSpec cannot be rendered."""


def text_mask(spec: LogoSpec, supersample: int | None = None) -> tuple[Image.Image, tuple[int, int]]:
    """Render the text as an ``"L"`` mask at ``supersample`` x output size.

    Returns ``(mask, output_size)``. The mask size is exactly ``output_size * supersample``.
    Multi-line text (``\\n``) is centre-aligned.
    """
    ss = spec.supersample if supersample is None else supersample
    if ss < 1:
        raise RenderError(f"supersample must be at least 1, got {ss}")
    if not spec.text.strip():
        raise RenderError("Text must not be empty")
    if spec.padding < 0:
        raise RenderError(f"padding must be at least 0, got {spec.padding}")

    font = load_font(spec.font, spec.size * ss)
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    left, top, right, bottom = probe.multiline_textbbox((0, 0), spec.text, font=font, align="center")
    text_w, text_h = right - left, bottom - top

    out_w = math.ceil(text_w / ss) + 2 * spec.padding
    out_h = math.ceil(text_h / ss) + 2 * spec.padding
    canvas = (out_w * ss, out_h * ss)

    mask = Image.new("L", canvas, 0)
    origin = ((canvas[0] - text_w) / 2 - left, (canvas[1] - text_h) / 2 - top)
    ImageDraw.Draw(mask).multiline_text(origin, spec.text, font=font, fill=255, align="center")
    return mask, (out_w, out_h)


def render_logo(spec: LogoSpec) -> Image.Image:
    """Render a logo. Returns ``RGBA`` if ``spec.transparent`` else ``RGB``."""
    resolved_layers = []
    for layer in spec.effective_layers():
        paint_set = get_paint_set(layer.paint)
        params = layer.params if layer.params is not None else paint_set.Params()
        validate_params(paint_set, params)
        layer_colors = resolve_colors(spec.palette, spec.background_role, layer.role, spec.base_role)
        if layer.visible:
            resolved_layers.append((paint_set, params, layer_colors))

    base_colors = resolve_colors(spec.palette, spec.background_role, None, spec.base_role)

    ss = spec.supersample
    mask, out_size = text_mask(spec, ss)
    canvas = mask.size

    bg_alpha = 0 if spec.transparent else 255
    image = Image.new("RGBA", canvas, (*base_colors.background, bg_alpha))

    if base_colors.base is not None:
        base = Image.new("RGBA", canvas, (*base_colors.base, 255))
        base.putalpha(mask)
        image.alpha_composite(base)

    for paint_set, params, layer_colors in resolved_layers:
        painted = paint_set.paint(canvas, mask, layer_colors, scale_params(paint_set, params, ss))
        if paint_set.needs_clip(params):
            painted.putalpha(ImageChops.multiply(painted.getchannel("A"), mask))
        image.alpha_composite(painted)

    if ss != 1:
        image = image.resize(out_size, Image.Resampling.LANCZOS)
    return image if spec.transparent else image.convert("RGB")
