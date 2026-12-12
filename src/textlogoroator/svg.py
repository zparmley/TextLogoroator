"""SVG output: the same logo as ``render.render_logo``, as shapes instead of pixels.

Letters are saved as outlines, so the SVG does not need the font. Everything is
calculated on the PNG's supersampled canvas, so that patterns fall in the same
places, and divided by ``supersample`` when it is written.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from functools import cache
from xml.sax.saxutils import quoteattr

from textlogoroator.blend import blend_steps
from textlogoroator.gradient import GradientField, LetterField
from textlogoroator.outlines import centered_text_path, text_path
from textlogoroator.paints import PaintError, scale_params
from textlogoroator.paints._shapes import Circle, Glyph, Polygon, Shape, Stripe
from textlogoroator.render import (
    RenderError,
    ResolvedLayer,
    layer_fade,
    letter_masks,
    letter_positions,
    resolve_layers,
    text_mask,
)
from textlogoroator.spec import LogoSpec
from textlogoroator.themes import RGB, resolve_colors

_STOPS = 32  # steps in a gradient; SVG blends in straight lines between them


def _plain(value: float) -> str:
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def _hex(rgb: RGB) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


class _Writer:
    def __init__(self, spec: LogoSpec) -> None:
        self.spec = spec
        self.ss = spec.supersample
        self.layers = resolve_layers(spec)
        self.mask, self.out_size = text_mask(spec, self.ss)
        self.letters = cache(lambda: letter_masks(spec, self.ss))
        self.defs: list[str] = []
        self.body: list[str] = []

    def number(self, value: float) -> str:
        return _plain(value / self.ss)

    def document(self) -> str:
        spec, (w, h) = self.spec, self.out_size
        colors = resolve_colors(spec.palette, spec.background_role, None, spec.base_role)
        if not spec.transparent:
            self.body.append(f'<rect width="{w}" height="{h}" fill="{_hex(colors.background)}"/>')
        clipped = any(r.paint_set.needs_clip(r.params) for r in self.layers)
        letters = []
        if clipped or colors.base is not None:
            letters = self._letter_paths()
        if colors.base is not None:
            self.body.append(f'<g fill="{_hex(colors.base)}">')
            self.body += [f'<path d="{d}"/>' for d in letters]
            self.body.append("</g>")
        if clipped:
            self.defs.append('<clipPath id="letters">')
            self.defs += [f'<path d="{d}"/>' for d in letters]
            self.defs.append("</clipPath>")
        for i, resolved in enumerate(self.layers, 1):
            self._layer(i, resolved)

        label = quoteattr("".join(c if c.isprintable() else " " for c in spec.text))
        head = f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label={label}>'
        defs = ["<defs>", *self.defs, "</defs>"] if self.defs else []
        return "\n".join(['<?xml version="1.0" encoding="UTF-8"?>', head, *defs, *self.body, "</svg>"]) + "\n"

    def _letter_paths(self) -> list[str]:
        spec = self.spec
        if spec.shape is not None:
            raise RenderError(
                "SVG cannot yet save an SVG shape that clips a pattern or has a fill. Save a PNG"
            )
        size = spec.size * self.ss
        paths = [
            text_path(spec.font, size, char, x, y, self.number) for char, x, y in letter_positions(spec, self.ss)
        ]
        paths = [d for d in paths if d]
        if not paths and self.mask.getbbox() is not None:
            raise RenderError("This font has no letter outlines, so it cannot be saved as SVG")
        return paths

    def _layer(self, index: int, resolved: ResolvedLayer) -> None:
        layer, paint_set, params, colors, to_color = resolved
        scaled = scale_params(paint_set, params, self.ss)
        field, vary, opacity_to = layer_fade(resolved, scaled, self.mask, self.letters, self.ss)
        if isinstance(field, LetterField) and (to_color is not None or opacity_to is not None):
            raise RenderError(
                "SVG cannot yet save a color or opacity gradient that restarts on each letter. "
                "Set the gradient's span to text, or save a PNG"
            )

        attributes = [f'id="layer{index}"']
        if to_color is None:
            attributes.append(f'fill="{_hex(colors.paint)}"')
        else:
            steps = blend_steps(colors.paint, to_color)
            self._gradient(f"color{index}", field, lambda t: f'stop-color="{_hex(steps[round(t * 255)])}"')
            attributes.append(f'fill="url(#color{index})"')
        if paint_set.needs_clip(params):
            attributes.append('clip-path="url(#letters)"')
        if opacity_to is not None:
            start = layer.opacity
            self._gradient(
                f"fade{index}",
                field,
                lambda t: f'stop-color="#fff" stop-opacity="{_plain((start + (opacity_to - start) * t) / 100)}"',
            )
            w, h = self.out_size
            area = f'x="0" y="0" width="{w}" height="{h}"'
            self.defs.append(
                f'<mask id="mask{index}" maskUnits="userSpaceOnUse" {area}>'
                f'<rect {area} fill="url(#fade{index})"/></mask>'
            )
            attributes.append(f'mask="url(#mask{index})"')
        elif layer.opacity < 100:
            attributes.append(f'opacity="{_plain(layer.opacity / 100)}"')
        if layer.offset_x or layer.offset_y:
            attributes.append(f'transform="translate({_plain(layer.offset_x)} {_plain(layer.offset_y)})"')

        self.body.append(f"<g {' '.join(attributes)}>")
        drawn = [self._element(s) for s in paint_set.shapes(self.mask.size, self.mask, scaled, self.letters, **vary)]
        self.body += [element for element in drawn if element]
        self.body.append("</g>")
        # As for a PNG, a glyph with no ink is an error, unless it faded away.
        if drawn and not any(drawn) and not vary and paint_set.name == "glyphs":
            raise PaintError(f"glyphs.char {params.char!r} has no outline to draw")

    def _gradient(self, name: str, field: GradientField, stop: Callable[[float], str]) -> None:
        """Define a gradient. ``stop`` gives the attributes at a progress from 0 to 1."""
        g, n = field.gradient, self.number
        if g.radial:
            place = f'cx="{n(field.cx)}" cy="{n(field.cy)}" r="{n(field.radius)}"'
            kind = "radialGradient"
        else:
            (ux, uy), low, high = field.u, field.low, field.high
            place = f'x1="{n(low * ux)}" y1="{n(low * uy)}" x2="{n(high * ux)}" y2="{n(high * uy)}"'
            kind = "linearGradient"
        inward = g.shape == "radial-in"
        self.defs.append(f'<{kind} id="{name}" gradientUnits="userSpaceOnUse" {place}>')
        for i in range(_STOPS + 1):
            along = (g.start + (g.end - g.start) * i / _STOPS) / 100
            if inward:
                along = 1 - (g.end - (g.end - g.start) * i / _STOPS) / 100
            progress = g.position(1 - along if inward else along)
            self.defs.append(f'<stop offset="{along:.5g}" {stop(progress)}/>')
        self.defs.append(f"</{kind}>")

    def _element(self, shape: Shape) -> str:
        n = self.number
        if isinstance(shape, Glyph):
            d = centered_text_path(shape.font, shape.size, shape.text, shape.x, shape.y, shape.rotation, n)
            return f'<path d="{d}"/>' if d else ""
        if isinstance(shape, Circle):
            return f'<circle cx="{n(shape.x)}" cy="{n(shape.y)}" r="{n(shape.r)}"/>'
        points = shape.points if isinstance(shape, Polygon) else _stripe_corners(shape)
        w, h = self.mask.size
        xs, ys = [x for x, _ in points], [y for _, y in points]
        if max(xs) < 0 or max(ys) < 0 or min(xs) > w or min(ys) > h:
            return ""
        return f'<polygon points="{" ".join(f"{n(x)},{n(y)}" for x, y in points)}"/>'


def _stripe_corners(stripe: Stripe) -> list[tuple[float, float]]:
    (x0, y0), (x1, y1), width = stripe
    k = width / 2 / math.hypot(x1 - x0, y1 - y0)
    dx, dy = (y1 - y0) * k, (x0 - x1) * k
    return [(x0 + dx, y0 + dy), (x1 + dx, y1 + dy), (x1 - dx, y1 - dy), (x0 - dx, y0 - dy)]


def render_svg(spec: LogoSpec) -> tuple[str, tuple[int, int]]:
    """Return a logo as an SVG document, and its size in pixels."""
    writer = _Writer(spec)
    return writer.document(), writer.out_size
