"""SVG shapes: an SVG file drawn instead of text.

The SVG is drawn flat with resvg; its colors are ignored, and everything that is
not transparent is the shape. Each separate piece of the drawing counts as a
letter (for ``span`` ``letter``).

For SVG output, ``shape_outlines`` reads the shape as plain filled paths with
picosvg, which turns strokes, ``<use>``, clip paths and transforms into paths.
"""

from __future__ import annotations

import io
import re
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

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
        # resvg-py's default of 0 dpi makes sizes in mm, cm, in or pt invalid.
        png = resvg_py.svg_to_bytes(svg_string=text, height=height, dpi=96.0, resources_dir=str(path.parent))
    except ValueError as exc:
        raise ShapeError(f"{path.name} is not a readable SVG file: {exc}") from exc
    mask = Image.open(io.BytesIO(bytes(png))).convert("RGBA").getchannel("A")
    if mask.getbbox() is None:
        raise ShapeError(f"{path.name} has nothing to draw")
    return mask


class Outline(NamedTuple):
    d: str  # path data in the SVG's own units
    evenodd: bool  # fill rule


class Outlines(NamedTuple):
    paths: list[Outline]
    view_box: tuple[float, float, float, float]
    aspect: str  # the root's preserveAspectRatio

    def placement(self, size: tuple[int, int]) -> tuple[float, float, float, float]:
        """``(sx, sy, tx, ty)``: the SVG's units to pixels of the ``shape_mask`` with this ``size``."""
        x, y, w, h = self.view_box
        width, height = size
        words = [word for word in self.aspect.split() if word != "defer"] or ["xMidYMid"]
        align = words[0]
        if align == "none":
            return width / w, height / h, -x * width / w, -y * height / h
        k = (max if words[1:] == ["slice"] else min)(width / w, height / h)
        ax = {"xMin": 0.0, "xMax": 1.0}.get(align[:4], 0.5)
        ay = {"YMin": 0.0, "YMax": 1.0}.get(align[4:], 0.5)
        return k, k, (width - w * k) * ax - x * k, (height - h * k) * ay - y * k


def shape_outlines(path: Path) -> Outlines:
    """The shape as filled paths, for SVG output. Cached while the file does not change."""
    try:
        stat = Path(path).stat()
    except OSError as exc:
        raise ShapeError(f"Cannot read SVG file {path}: {exc.strerror or exc}") from exc
    return _outlines(Path(path), stat.st_mtime_ns, stat.st_size)


_SVG_NS = "{http://www.w3.org/2000/svg}"
_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
_SELECTOR = re.compile(r"([.#]?)([\w-]+)")


def _inline_styles(root) -> None:
    """Copy the rules of ``<style>`` elements to each element's ``style``; picosvg reads only that.

    Only simple selectors (``.class``, ``#id``, ``tag``) are supported, as written by drawing apps.
    """
    rules = []  # (specificity, order, kind, name, declarations)
    for style in list(root.iter(f"{_SVG_NS}style")):
        css = re.sub(r"/\*.*?\*/", "", style.text or "", flags=re.S)
        if "@" in css:
            raise ShapeError("its <style> has @ rules")
        for selectors, body in _RULE.findall(css):
            for selector in selectors.split(","):
                match = _SELECTOR.fullmatch(selector.strip())
                if not match:
                    raise ShapeError(f"its <style> has a selector that is not supported: {selector.strip()}")
                kind, name = match.groups()
                rules.append(({"": 0, ".": 1, "#": 2}[kind], len(rules), kind, name, body.strip().strip(";")))
        style.getparent().remove(style)
    rules.sort()
    for element in root.iter():
        if not isinstance(element.tag, str):  # comments
            continue
        classes = (element.get("class") or "").split()
        tag = element.tag.removeprefix(_SVG_NS)
        found = [
            body
            for _, _, kind, name, body in rules
            if body
            and (
                (kind == "" and name == tag)
                or (kind == "." and name in classes)
                or (kind == "#" and name == element.get("id"))
            )
        ]
        if found:
            element.set("style", ";".join([*found, element.get("style", "")]).strip(";"))


_UNITS = {"px": 1.0, "pt": 4 / 3, "pc": 16.0, "mm": 96 / 25.4, "cm": 96 / 2.54, "in": 96.0}
_LENGTH = re.compile(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)(px|pt|pc|mm|cm|in)\s*")
_LENGTHS = {
    "x", "y", "width", "height", "r", "rx", "ry", "cx", "cy", "x1", "y1", "x2", "y2",
    "stroke-width", "stroke-dashoffset", "stroke-miterlimit",
}


def _plain_length(value: str) -> str:
    match = _LENGTH.fullmatch(value)
    return f"{float(match[1]) * _UNITS[match[2]]:g}" if match else value


def _plain_lengths(root) -> None:
    """Write lengths such as ``6px`` or ``2in`` as plain numbers (pixels); picosvg reads only those."""
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        for name in _LENGTHS & set(element.attrib):
            element.set(name, _plain_length(element.get(name)))
        if "style" in element.attrib:
            declarations = []
            for declaration in element.get("style").split(";"):
                name, _, value = declaration.partition(":")
                if name.strip() in _LENGTHS:
                    value = _plain_length(value)
                declarations.append(f"{name.strip()}:{value.strip()}" if value else declaration)
            element.set("style", ";".join(declarations))
    if root.get("viewBox"):  # the size then only sets the aspect ratio, which the placement handles
        for name in ("width", "height"):
            root.attrib.pop(name, None)


@lru_cache(maxsize=8)
def _outlines(path: Path, _mtime: int, _size: int) -> Outlines:
    from picosvg.svg import SVG  # loads lxml and skia-pathops; only SVG output needs them

    try:
        svg = SVG.parse(str(path))
    except Exception as exc:  # lxml and picosvg raise many kinds of errors
        raise ShapeError(f"{path.name} is not a readable SVG file: {exc}") from exc
    try:
        _inline_styles(svg.svg_root)
        _plain_lengths(svg.svg_root)
        pico = svg.topicosvg()
        view_box = pico.view_box()
    except Exception as exc:
        reason = str(exc).removeprefix("Unable to convert to picosvg: ")
        if "BadElement" in reason:
            element = reason.rsplit("/", 1)[-1].split("[")[0]
            reason = f"it has a <{element}> element"
            if element == "text":
                reason += "; convert the text to outlines (paths) in your drawing app"
        raise ShapeError(f"Cannot read outlines from {path.name}, because {reason}") from exc
    if view_box is None or view_box.w <= 0 or view_box.h <= 0:
        raise ShapeError(f"Cannot read outlines from {path.name}, because it has no size")
    paths = [Outline(shape.d, shape.fill_rule == "evenodd") for shape in pico.shapes() if shape.d]
    if not paths:
        raise ShapeError(f"{path.name} has no outlines to draw")
    aspect = pico.svg_root.get("preserveAspectRatio", "")
    return Outlines(paths, (view_box.x, view_box.y, view_box.w, view_box.h), aspect)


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
