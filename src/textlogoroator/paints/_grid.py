"""Geometry helpers shared by paint sets."""

from __future__ import annotations

import math
from collections.abc import Iterator


def rotated_basis(angle_deg: float) -> tuple[tuple[float, float], tuple[float, float]]:
    """Return image-space unit vectors (u, v) rotated counter-clockwise by ``angle_deg``.

    Image y points down, so a visually counter-clockwise rotation negates the y term.
    ``u`` is the rotated x axis; ``v`` is perpendicular to ``u``.
    """
    a = math.radians(angle_deg)
    u = (math.cos(a), -math.sin(a))
    v = (math.sin(a), math.cos(a))
    return u, v


def grid_points(
    size: tuple[int, int], spacing: float, angle_deg: float, stagger: bool = False
) -> Iterator[tuple[float, float]]:
    """Yield grid points that cover the canvas, centred on the canvas centre."""
    w, h = size
    cx, cy = w / 2, h / 2
    n = math.ceil(math.hypot(w, h) / 2 / spacing) + 1
    u, v = rotated_basis(angle_deg)
    for j in range(-n, n + 1):
        shift = spacing / 2 if stagger and j % 2 else 0.0
        for i in range(-n, n + 1):
            a = i * spacing + shift
            b = j * spacing
            yield cx + a * u[0] + b * v[0], cy + a * u[1] + b * v[1]
