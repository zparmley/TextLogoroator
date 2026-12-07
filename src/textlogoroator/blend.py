"""Vivid color blending in OKLCH (lightness, chroma, hue).

Mixing the RGB values of contrasting colors passes through gray. Here the hue
turns from one color to the other, the short way around the color wheel, so the
middle stays about as colorful as the ends.
"""

from __future__ import annotations

import math

from textlogoroator.themes import RGB

# OKLab, by Björn Ottosson: https://bottosson.github.io/posts/oklab/
_RGB_TO_LMS = (
    (0.4122214708, 0.5363325363, 0.0514459929),
    (0.2119034982, 0.6806995451, 0.1073969566),
    (0.0883024619, 0.2817188376, 0.6299787005),
)
_LMS_TO_LAB = (
    (0.2104542553, 0.7936177850, -0.0040720468),
    (1.9779984951, -2.4285922050, 0.4505937099),
    (0.0259040371, 0.7827717662, -0.8086757660),
)
_LAB_TO_LMS = (
    (1.0, 0.3963377774, 0.2158037573),
    (1.0, -0.1055613458, -0.0638541728),
    (1.0, -0.0894841775, -1.2914855480),
)
_LMS_TO_RGB = (
    (4.0767416621, -3.3077115913, 0.2309699292),
    (-1.2684380046, 2.6097574011, -0.3413193965),
    (-0.0041960863, -0.7034186147, 1.7076147010),
)


def _multiply(matrix, vector):
    return [sum(m * x for m, x in zip(row, vector)) for row in matrix]


def _to_lch(rgb: RGB) -> tuple[float, float, float]:
    linear = [v / 12.92 if (v := c / 255) <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for c in rgb]
    lightness, a, b = _multiply(_LMS_TO_LAB, [math.cbrt(x) for x in _multiply(_RGB_TO_LMS, linear)])
    return lightness, math.hypot(a, b), math.atan2(b, a)


def _to_linear(lightness: float, chroma: float, hue: float) -> list[float]:
    lab = (lightness, chroma * math.cos(hue), chroma * math.sin(hue))
    return _multiply(_LMS_TO_RGB, [x**3 for x in _multiply(_LAB_TO_LMS, lab)])


def _to_rgb(lightness: float, chroma: float, hue: float) -> RGB:
    # Clip colors that a screen cannot show. Reducing the chroma until they fit
    # makes a visible jump near pure blue.
    clipped = [min(1.0, max(0.0, x)) for x in _to_linear(lightness, chroma, hue)]
    r, g, b = (round(255 * (12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055)) for x in clipped)
    return r, g, b


def blend_steps(start: RGB, end: RGB, count: int = 256) -> list[RGB]:
    """``count`` colors from ``start`` to ``end``, both exact."""
    start, end = tuple(start), tuple(end)
    if start == end:
        return [start] * count
    l0, c0, h0 = _to_lch(start)
    l1, c1, h1 = _to_lch(end)
    turn = math.remainder(h1 - h0, math.tau)
    steps = [start]
    for i in range(1, count - 1):
        t = i / (count - 1)
        chroma = (1 - t) * c0 + t * c1
        # Near-gray colors have no clear hue, so each end counts by how colorful it is.
        hue = h0 + turn * (t * c1 / chroma if chroma > 1e-6 else t)
        steps.append(_to_rgb((1 - t) * l0 + t * l1, chroma, hue))
    return [*steps, end]
