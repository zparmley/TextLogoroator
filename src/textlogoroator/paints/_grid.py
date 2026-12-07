"""Geometry helpers shared by paint sets."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from textlogoroator.gradient import Vary


def rotated_basis(angle_deg: float) -> tuple[tuple[float, float], tuple[float, float]]:
    """Return image-space unit vectors (u, v) rotated counter-clockwise by ``angle_deg``.

    Image y points down, so a visually counter-clockwise rotation negates the y term.
    ``u`` is the rotated x axis; ``v`` is perpendicular to ``u``.
    """
    a = math.radians(angle_deg)
    u = (math.cos(a), -math.sin(a))
    v = (math.sin(a), math.cos(a))
    return u, v


def _grid_cells(
    size: tuple[int, int], spacing: float, angle_deg: float, stagger: bool
) -> Iterator[tuple[int, int, float, float]]:
    """Yield ``(column, row, x, y)`` of grid points that cover the canvas, centred on the canvas centre."""
    w, h = size
    cx, cy = w / 2, h / 2
    n = math.ceil(math.hypot(w, h) / 2 / spacing) + 1
    u, v = rotated_basis(angle_deg)
    for j in range(-n, n + 1):
        shift = spacing / 2 if stagger and j % 2 else 0.0
        for i in range(-n, n + 1):
            a = i * spacing + shift
            b = j * spacing
            yield i, j, cx + a * u[0] + b * v[0], cy + a * u[1] + b * v[1]


def _rank(i: int, j: int) -> float:
    """When the mark in column ``i``, row ``j`` is dropped as a grid thins out: 0 (last) to 1 (first).

    A 16 x 16 Bayer matrix: at a quarter of the marks, every second column and row is left.
    """
    rank = 0
    for bit in range(4):
        a, b = (i >> bit) & 1, (j >> bit) & 1
        rank = rank << 2 | (a ^ b) << 1 | b
    return rank / 256


def mark_points(
    size: tuple[int, int], params: Any, vary: Vary | None, wanted: Callable[[float, float], bool]
) -> Iterator[tuple[float, float, Any]]:
    """Yield ``(x, y, params there)`` for each grid point where ``wanted(x, y)``.

    If the spacing varies, the grid has the closest spacing, and marks are left out
    where it must be wider. The remaining marks stay in rows and columns.
    """
    spacing = params.spacing if vary is None else min(end.spacing for end in vary.ends)
    for i, j, x, y in _grid_cells(size, spacing, params.angle, params.stagger):
        if not wanted(x, y):
            continue
        at = params if vary is None else vary(x, y)
        if _rank(i, j) < (spacing / at.spacing) ** 2:
            yield x, y, at
