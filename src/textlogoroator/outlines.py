"""Letter outlines from font files, as SVG path data.

Pillow draws letters but does not give their outlines, so fontTools reads them.
Pillow still says where each character goes, so that an SVG matches the PNG.
"""

from __future__ import annotations

import math
import struct
from collections.abc import Callable
from functools import lru_cache
from typing import Any

from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont, TTLibError

from textlogoroator.fonts import FontError, FontFace, load_font, resolve_font

Number = Callable[[float], str]  # formats a coordinate


class _Outlines:
    """The glyphs of one font face."""

    def __init__(self, face: FontFace) -> None:
        collection = face.path.suffix.lower() in (".ttc", ".otc")
        # In a .dfont, fontTools counts faces from 1.
        resource = face.index + 1 if face.path.suffix.lower() == ".dfont" else None
        try:
            font = TTFont(face.path, fontNumber=face.index if collection else -1, res_name_or_index=resource)
            self.units = font["head"].unitsPerEm
            self.glyphs = font.getGlyphSet()
            self._names = font.getBestCmap()
            if self._names is None:  # a symbol font: Pillow finds its characters by the font's own codes
                symbols = font["cmap"].getcmap(3, 0)
                self._names = symbols.cmap if symbols is not None else {}
            self._missing = font.getGlyphOrder()[0]
        except (TTLibError, KeyError, struct.error, AssertionError) as exc:
            raise FontError(f"Cannot read letter outlines from {face.name}, so it cannot be saved as SVG") from exc

    def glyph(self, char: str) -> Any:
        return self.glyphs[self._names.get(ord(char), self._missing)]


@lru_cache(maxsize=16)
def _load(face: FontFace) -> _Outlines:
    return _Outlines(face)


def _placed(font: str | None, size: int, text: str) -> tuple[_Outlines, list[tuple[Any, float]], float, float]:
    """``(outlines, [(glyph, x), ...], scale, baseline)`` of one line of text with its top left at ``(0, 0)``."""
    face = resolve_font(font)
    outlines = _load(face)
    pillow_font = load_font(font, size)
    glyphs = []
    for i, char in enumerate(text):
        x = pillow_font.getlength(text[: i + 1]) - pillow_font.getlength(char)
        glyphs.append((outlines.glyph(char), x))
    return outlines, glyphs, size / outlines.units, pillow_font.getmetrics()[0]


def text_path(font: str | None, size: int, text: str, x: float, y: float, number: Number) -> str:
    """Path data of ``text``, placed as ``ImageDraw.text((x, y), ...)`` places it."""
    outlines, glyphs, scale, baseline = _placed(font, size, text)
    pen = SVGPathPen(outlines.glyphs, ntos=number)
    for glyph, dx in glyphs:
        glyph.draw(TransformPen(pen, (scale, 0, 0, -scale, x + dx, y + baseline)))
    return pen.getCommands()


@lru_cache(maxsize=512)
def _ink_center(font: str | None, size: int, text: str) -> tuple[float, float] | None:
    outlines, glyphs, scale, baseline = _placed(font, size, text)
    pen = BoundsPen(outlines.glyphs)
    for glyph, dx in glyphs:
        glyph.draw(TransformPen(pen, (scale, 0, 0, -scale, dx, baseline)))
    if pen.bounds is None:
        return None
    left, top, right, bottom = pen.bounds
    return (left + right) / 2, (top + bottom) / 2


def centered_text_path(
    font: str | None, size: int, text: str, x: float, y: float, rotation: float, number: Number
) -> str:
    """Path data of ``text`` with its ink centered on ``(x, y)``, turned counter-clockwise by ``rotation`` degrees."""
    center = _ink_center(font, size, text)
    if center is None:
        return ""
    outlines, glyphs, scale, baseline = _placed(font, size, text)
    cos, sin = math.cos(math.radians(rotation)), math.sin(math.radians(rotation))
    pen = SVGPathPen(outlines.glyphs, ntos=number)
    for glyph, dx in glyphs:
        ox, oy = dx - center[0], baseline - center[1]
        at = (x + ox * cos + oy * sin, y - ox * sin + oy * cos)
        glyph.draw(TransformPen(pen, (scale * cos, -scale * sin, -scale * sin, -scale * cos, *at)))
    return pen.getCommands()
