"""SVG shapes: an SVG file drawn instead of text.

The SVG is drawn flat with resvg; its colors are ignored, and everything that is
not transparent is the shape. Each separate piece of the drawing counts as a
letter (for ``span`` ``letter``).

For SVG output, ``shape_outlines`` reads the shape as plain filled paths with
picosvg, which turns strokes, ``<use>``, clip paths and transforms into paths.

A drawing has parts (``shape_parts``): its top-level elements, or the layers of an
Inkscape file. A paint layer can fill some parts only; the other parts are then hidden
(``display:none``), so that the drawing keeps its size and references still work.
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


_SVG_NS = "{http://www.w3.org/2000/svg}"
_XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
# Elements that are not drawn where they are, so they are never parts.
_NOT_PARTS = {
    "defs", "style", "metadata", "title", "desc", "script", "symbol", "clipPath", "mask",
    "linearGradient", "radialGradient", "pattern", "marker", "filter",
}
_LABELS = ("{http://www.inkscape.org/namespaces/inkscape}label", "data-name")


class Part(NamedTuple):
    name: str  # its label or id, else its number from 1
    kind: str  # for example "path" or "group of 4"


def _key(path: Path) -> tuple[Path, int, int]:
    try:
        stat = Path(path).stat()
    except OSError as exc:
        raise ShapeError(f"Cannot read SVG file {path}: {exc.strerror or exc}") from exc
    return Path(path), stat.st_mtime_ns, stat.st_size


def shape_mask(path: Path, height: int, parts: tuple[str, ...] = ()) -> Image.Image:
    """The shape as an ``"L"`` mask, ``height`` pixels high. Cached while the file does not change.

    With ``parts``, only those parts are drawn; the mask has the size of the whole drawing.
    """
    return _draw(*_key(path), height, tuple(parts)).copy()


def shape_parts(path: Path) -> list[Part]:
    """The parts of the drawing, in drawing order."""
    return _parts(*_key(path))[1]


@lru_cache(maxsize=8)
def _text(path: Path, _mtime: int, _size: int) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ShapeError(f"Cannot read SVG file {path}: {exc}") from exc


def _tree(path: Path, mtime: int, size: int):
    from lxml import etree

    parser = etree.XMLParser(resolve_entities=True, no_network=True, huge_tree=True, remove_comments=True)
    try:
        return etree.fromstring(_text(path, mtime, size).encode("utf-8"), parser)
    except etree.XMLSyntaxError as exc:
        raise ShapeError(f"{path.name} is not a readable SVG file: {exc}") from exc


def _hidden(element) -> bool:
    style = (element.get("style") or "").replace(" ", "")
    return element.get("display") == "none" or "display:none" in style


def _part_elements(root) -> list:
    """The elements that are parts. A single group that holds everything is opened."""
    while True:
        found = [
            e
            for e in root
            if isinstance(e.tag, str) and e.tag.startswith(_SVG_NS)
            and e.tag.removeprefix(_SVG_NS) not in _NOT_PARTS and not _hidden(e)
        ]
        if len(found) == 1 and found[0].tag == f"{_SVG_NS}g" and len(found[0]):
            root = found[0]
            continue
        return found


@lru_cache(maxsize=8)
def _parts(path: Path, mtime: int, size: int) -> tuple[list[str], list[Part]]:
    """The ids of the part elements in a parsed copy (by position), and the parts."""
    elements = _part_elements(_tree(path, mtime, size))
    names = []
    for element in elements:
        label = next((element.get(a) for a in _LABELS if element.get(a)), None)
        if label is None:  # an id in any namespace, such as Affinity's serif:id
            label = next((v for k, v in element.attrib.items() if k.rsplit("}", 1)[-1] == "id"), None)
        names.append(label.strip() if label and label.strip() else None)
    parts = []
    for i, (element, name) in enumerate(zip(elements, names), 1):
        if name is None or names.count(name) > 1 or name.isdigit():
            name = str(i)
        tag = element.tag.removeprefix(_SVG_NS)
        inside = _part_elements(element) if tag == "g" else []
        parts.append(Part(name, f"group of {len(inside)}" if tag == "g" else tag))
    return [str(i) for i in range(len(parts))], parts


def _part_text(path: Path, mtime: int, size: int, parts: tuple[str, ...]) -> str:
    """The SVG with only ``parts`` shown; all of it if ``parts`` is empty."""
    if not parts:
        return _text(path, mtime, size)
    from lxml import etree

    known = [p.name for p in _parts(path, mtime, size)[1]]
    for name in parts:
        if name not in known:
            raise ShapeError(f"{path.name} has no part {name!r}; its parts are {', '.join(known)}")
    root = _tree(path, mtime, size)
    for element, name in zip(_part_elements(root), known):
        if name not in parts:
            style = (element.get("style") or "").strip().rstrip(";")
            element.set("style", f"{style};display:none" if style else "display:none")
    return etree.tostring(root, encoding="unicode")


@lru_cache(maxsize=16)
def _draw(path: Path, mtime: int, size: int, height: int, parts: tuple[str, ...]) -> Image.Image:
    text = _part_text(path, mtime, size, parts)
    try:
        # resvg-py's default of 0 dpi makes sizes in mm, cm, in or pt invalid.
        png = resvg_py.svg_to_bytes(svg_string=text, height=height, dpi=96.0, resources_dir=str(path.parent))
    except ValueError as exc:
        raise ShapeError(f"{path.name} is not a readable SVG file: {exc}") from exc
    mask = Image.open(io.BytesIO(bytes(png))).convert("RGBA").getchannel("A")
    if mask.getbbox() is None:
        which = f"Part {', '.join(parts)} of {path.name}" if parts else path.name
        raise ShapeError(f"{which} has nothing to draw")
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


def shape_outlines(path: Path, parts: tuple[str, ...] = ()) -> Outlines:
    """The shape (or only ``parts``) as filled paths, for SVG output. Cached while the file does not change."""
    return _outlines(*_key(path), tuple(parts))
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
    for use in root.iter(f"{_SVG_NS}use"):  # picosvg reads only xlink:href, not SVG 2's href
        if use.get("href") and not use.get(_XLINK_HREF):
            use.set(_XLINK_HREF, use.attrib.pop("href"))
    if root.get("viewBox"):  # the size then only sets the aspect ratio, which the placement handles
        for name in ("width", "height"):
            root.attrib.pop(name, None)


@lru_cache(maxsize=16)
def _outlines(path: Path, mtime: int, size: int, parts: tuple[str, ...]) -> Outlines:
    from picosvg.svg import SVG  # loads skia-pathops; only SVG output needs it

    text = _part_text(path, mtime, size, parts)
    try:
        svg = SVG.fromstring(text)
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
        which = f"Part {', '.join(parts)} of {path.name}" if parts else path.name
        raise ShapeError(f"{which} has no outlines to draw")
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
