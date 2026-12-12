"""SVG shapes: an SVG file drawn instead of text.

The SVG is drawn flat with resvg; its colors are ignored, and everything that is
not transparent is the shape. Each separate piece of the drawing counts as a
letter (for ``span`` ``letter``).
"""

from __future__ import annotations

import io
import re
from functools import lru_cache
from pathlib import Path

import resvg_py
from PIL import Image, ImageDraw

_INK = re.compile(rb"[^\x00]+")


class ShapeError(ValueError):
    """Raised when an SVG file cannot be used as a shape."""


def shape_mask(path: Path, height: int) -> Image.Image:
    """The shape as an ``"L"`` mask, ``height`` pixels high. Cached while the file does not change."""
    try:
        stat = Path(path).stat()
    except OSError as exc:
        raise ShapeError(f"Cannot read SVG file {path}: {exc.strerror or exc}") from exc
    return _draw(Path(path), stat.st_mtime_ns, stat.st_size, height).copy()


@lru_cache(maxsize=8)
def _draw(path: Path, _mtime: int, _size: int, height: int) -> Image.Image:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ShapeError(f"Cannot read SVG file {path}: {exc}") from exc
    try:
        png = resvg_py.svg_to_bytes(svg_string=text, height=height, resources_dir=str(path.parent))
    except ValueError as exc:
        raise ShapeError(f"{path.name} is not a readable SVG file: {exc}") from exc
    mask = Image.open(io.BytesIO(bytes(png))).convert("RGBA").getchannel("A")
    if mask.getbbox() is None:
        raise ShapeError(f"{path.name} has nothing to draw")
    return mask


def pieces(mask: Image.Image) -> list[tuple[Image.Image, tuple[int, int]]]:
    """Each separate piece of ``mask``, cropped, with its top left; left to right.

    Pieces that touch, also at a corner, are one piece.
    """
    w, h = mask.size
    data = mask.tobytes()
    parent: list[int] = []
    runs: list[tuple[int, int, int]] = []  # (y, x0, x1)

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    above: list[int] = []
    for y in range(h):
        row = []
        for m in _INK.finditer(data, y * w, (y + 1) * w):
            i = len(runs)
            runs.append((y, m.start() - y * w, m.end() - y * w))
            parent.append(i)
            row.append(i)
            x0, x1 = runs[i][1], runs[i][2]
            for j in above:
                if runs[j][1] <= x1 and runs[j][2] >= x0:  # overlapping or touching at a corner
                    a, b = root(i), root(j)
                    if a != b:
                        parent[a] = b
        above = row

    groups: dict[int, list[int]] = {}
    for i in range(len(runs)):
        groups.setdefault(root(i), []).append(i)
    found = []
    for members in groups.values():
        left = min(runs[i][1] for i in members)
        right = max(runs[i][2] for i in members)
        top, bottom = runs[members[0]][0], runs[members[-1]][0] + 1
        region = Image.new("L", (right - left, bottom - top), 0)
        draw = ImageDraw.Draw(region)
        for i in members:
            y, x0, x1 = runs[i]
            draw.line((x0 - left, y - top, x1 - 1 - left, y - top), fill=255)
        piece = Image.new("L", region.size, 0)
        piece.paste(mask.crop((left, top, right, bottom)), (0, 0), region)
        found.append((piece, (left, top)))
    found.sort(key=lambda p: (p[1][0], p[1][1]))
    return found
