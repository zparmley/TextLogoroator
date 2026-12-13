"""SVG output: the same logo as ``render.render_logo``, as shapes instead of pixels.

Letters are saved as outlines, so the SVG does not need the font. Everything is
calculated on the PNG's supersampled canvas, so that patterns fall in the same
places, and divided by ``supersample`` when it is written.

An SVG shape is saved as the outlines that ``shapes.shape_outlines`` reads. A color
or opacity fade that restarts on each letter is drawn once for each letter,
clipped to the part of the canvas that follows that letter's fade.

A layer that fills some parts of an SVG shape uses those parts' outlines, letters
and clip path; each set of parts is defined once.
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
    Areas,
    RenderError,
    ResolvedLayer,
    layer_fade,
    letter_positions,
    resolve_layers,
    shape_layout,
    text_mask,
)
from textlogoroator.shapes import ShapeError, shape_outlines
from textlogoroator.spec import LogoSpec
from textlogoroator.themes import RGB, resolve_colors

_STOPS = 32  # steps in a gradient; SVG blends in straight lines between them


def _plain(value: float) -> str:
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def _exact(value: float) -> str:
    return f"{value:.6g}"


def _hex(rgb: RGB) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


class _Writer:
    def __init__(self, spec: LogoSpec) -> None:
        self.spec = spec
        self.ss = spec.supersample
        self.layers = resolve_layers(spec)
        self.mask, self.out_size = text_mask(spec, self.ss)
        self.areas = Areas(spec, self.ss, self.mask)
        self.outlines = cache(self._outlines)
        self.clip_ids: dict[tuple[str, ...], str] = {}
        self.region_ids: dict[tuple[str, ...], list[str | None]] = {}
        self.defs: list[str] = []
        self.body: list[str] = []

    def number(self, value: float) -> str:
        return _plain(value / self.ss)

    def document(self) -> str:
        spec, (w, h) = self.spec, self.out_size
        colors = resolve_colors(spec.palette, spec.background_role, None, spec.base_role)
        if not spec.transparent:
            self.body.append(f'<rect width="{w}" height="{h}" fill="{_hex(colors.background)}"/>')
        if colors.base is not None:
            self.body.append(f'<g fill="{_hex(colors.base)}">')
            self.body += self._outline_elements("fill-rule")
            self.body.append("</g>")
        for i, resolved in enumerate(self.layers, 1):
            self._layer(i, resolved)

        name = spec.shape.stem if spec.shape is not None else spec.text
        label = quoteattr("".join(c if c.isprintable() else " " for c in name))
        head = f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label={label}>'
        defs = ["<defs>", *self.defs, "</defs>"] if self.defs else []
        return "\n".join(['<?xml version="1.0" encoding="UTF-8"?>', head, *defs, *self.body, "</svg>"]) + "\n"

    def _outline_elements(self, rule: str, parts: tuple[str, ...] = ()) -> list[str]:
        """The letters (or the shape, or ``parts``) as ``<path>`` elements. ``rule`` is ``fill-rule`` or ``clip-rule``."""
        return [
            f'<path d="{d}"{place}{f' {rule}="evenodd"' if evenodd else ""}/>'
            for d, place, evenodd in self.outlines(parts)
        ]

    def clip_id(self, parts: tuple[str, ...]) -> str:
        """Define a clip path of the letters (or ``parts``) once; return its id."""
        if parts not in self.clip_ids:
            name = "letters" if not parts else f"parts{len(self.clip_ids) + 1}"
            self.defs += [f'<clipPath id="{name}">', *self._outline_elements("clip-rule", parts), "</clipPath>"]
            self.clip_ids[parts] = name
        return self.clip_ids[parts]

    def _outlines(self, parts: tuple[str, ...]) -> list[tuple[str, str, bool]]:
        """``(path data, transform attribute, even-odd)`` for each letter or piece of the shape."""
        spec, ss = self.spec, self.ss
        if spec.shape is not None:
            shape, (left, top), _ = shape_layout(spec, ss)
            try:
                outlines = shape_outlines(spec.shape, parts)
            except ShapeError as exc:
                raise RenderError(
                    f"{exc}. Without its outlines, an SVG file cannot fill the shape or clip patterns to it. Save a PNG"
                ) from exc
            sx, sy, tx, ty = outlines.placement(shape.size)
            matrix = " ".join(map(_exact, (sx / ss, 0, 0, sy / ss, (left + tx) / ss, (top + ty) / ss)))
            return [(path.d, f' transform="matrix({matrix})"', path.evenodd) for path in outlines.paths]
        size = spec.size * ss
        paths = [text_path(spec.font, size, char, x, y, self.number) for char, x, y in letter_positions(spec, ss)]
        paths = [d for d in paths if d]
        if not paths and self.mask.getbbox() is not None:
            raise RenderError("This font has no letter outlines, so it cannot be saved as SVG")
        return [(d, "", False) for d in paths]

    def regions(self, field: LetterField, parts: tuple[str, ...]) -> list[str | None]:
        """Define a clip path for the part of the canvas that follows each letter's fade; return their ids.

        They are the same for every layer that fills the same parts, so they are defined once for those.
        """
        if parts in self.region_ids:
            return self.region_ids[parts]
        prefix = "region" if not parts else f"region{len(self.region_ids) + 1}-"
        ids: list[str | None] = []
        n = self.number
        for i, boxes in enumerate(field.regions(self.mask.size), 1):
            if not boxes:
                ids.append(None)
                continue
            d = " ".join(f"M{n(l)} {n(t)}H{n(r)}V{n(b)}H{n(l)}Z" for l, t, r, b in boxes)
            self.defs.append(f'<clipPath id="{prefix}{i}"><path d="{d}"/></clipPath>')
            ids.append(f"{prefix}{i}")
        self.region_ids[parts] = ids
        return ids

    def _layer(self, index: int, resolved: ResolvedLayer) -> None:
        layer, paint_set, params, colors, to_color, fill = resolved
        parts = layer.parts
        scaled = scale_params(paint_set, params, self.ss)
        area, letters = self.areas.mask(parts), self.areas.letters(parts)
        field, vary, opacity_to = layer_fade(resolved, scaled, area, letters, self.ss)
        attributes = [f'id="layer{index}"']
        if to_color is None:
            attributes.append(f'fill="{_hex(colors.paint)}"')
        if paint_set.needs_clip(params):
            attributes.append(f'clip-path="url(#{self.clip_id(parts)})"')
        if opacity_to is None and layer.opacity < 100:
            attributes.append(f'opacity="{_plain(layer.opacity / 100)}"')
        if layer.offset_x or layer.offset_y:
            attributes.append(f'transform="translate({_plain(layer.offset_x)} {_plain(layer.offset_y)})"')

        def fades(name: str, part: GradientField) -> list[str]:
            """Define the color and opacity fades of ``part``; return the attributes that use them."""
            used = []
            if to_color is not None:
                steps = blend_steps(colors.paint, to_color)
                self._gradient(f"color{name}", part, lambda t: f'stop-color="{_hex(steps[round(t * 255)])}"')
                used.append(f'fill="url(#color{name})"')
            if opacity_to is not None:
                start = layer.opacity
                self._gradient(
                    f"fade{name}",
                    part,
                    lambda t: f'stop-color="#fff" stop-opacity="{_plain((start + (opacity_to - start) * t) / 100)}"',
                )
                w, h = self.out_size
                area = f'x="0" y="0" width="{w}" height="{h}"'
                self.defs.append(
                    f'<mask id="mask{name}" maskUnits="userSpaceOnUse" {area}>'
                    f'<rect {area} fill="url(#fade{name})"/></mask>'
                )
                used.append(f'mask="url(#mask{name})"')
            return used

        per_letter = isinstance(field, LetterField) and (to_color is not None or opacity_to is not None)
        if field is not None and not per_letter:
            attributes += fades(str(index), field)
        drawn = [self._element(s) for s in paint_set.shapes(area.size, area, scaled, letters, **vary)]
        elements = [element for element in drawn if element]
        if fill is not None:  # under the pattern, and faded with it
            elements = [f'<g fill="{_hex(fill)}">', *self._outline_elements("fill-rule", parts), "</g>", *elements]
        if per_letter:
            # The shapes once, then one copy for each letter, with that letter's fades.
            self.defs += [f'<g id="shapes{index}">', *elements, "</g>"]
            elements = []
            for i, (part, region) in enumerate(zip(field.fields, self.regions(field, parts)), 1):
                if region is not None:
                    used = " ".join([f'clip-path="url(#{region})"', *fades(f"{index}-{i}", part)])
                    elements.append(f'<use xlink:href="#shapes{index}" {used}/>')
        self.body += [f"<g {' '.join(attributes)}>", *elements, "</g>"]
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
