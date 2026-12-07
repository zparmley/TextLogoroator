"""System font discovery and font resolution.

TextLogoroator ships no fonts. It indexes the platform's font folders with
Pillow (FreeType family and style names) and names a face ``"Family:Style"``,
for example ``"Helvetica Neue:Bold"``. A font file path is also accepted.
See ``docs/design.md`` (Fonts).
"""

from __future__ import annotations

import difflib
import os
import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

FONT_SUFFIXES = (".ttf", ".otf", ".ttc", ".otc", ".dfont")
_COLLECTION_SUFFIXES = (".ttc", ".otc", ".dfont")
_MAX_FACES = 64

#: Overrides the platform font folders (``os.pathsep``-separated). Used by tests.
FONT_DIRS_ENV = "TEXTLOGOROATOR_FONT_DIRS"

#: Tried in order when no font is given; the first installed face wins.
DEFAULT_FONT_CANDIDATES = (
    "Helvetica Neue:Bold",
    "Helvetica:Bold",
    "Arial:Bold",
    "Segoe UI:Bold",
    "DejaVu Sans:Bold",
    "Liberation Sans:Bold",
    "Noto Sans:Bold",
)

# Weight words, lightest to heaviest, for ordering styles in lists.
_WEIGHTS = (
    ("hairline", "thin"),
    ("ultra light", "ultralight", "extra light", "extralight"),
    ("light",),
    ("book", "regular", "roman", "normal", "plain"),
    ("medium",),
    ("demi bold", "demibold", "semi bold", "semibold", "demi"),
    ("extra bold", "extrabold", "ultra bold", "ultrabold"),
    ("bold",),
    ("heavy", "black", "ultra", "fat"),
)
_REGULAR_STYLES = ("regular", "book", "roman", "normal", "plain", "medium")


class FontError(ValueError):
    """Raised when a font cannot be found or loaded."""


@dataclass(frozen=True)
class FontFace:
    """One face in a font file. ``index`` selects the face in a collection (``.ttc``)."""

    family: str
    style: str
    path: Path
    index: int = 0

    @property
    def name(self) -> str:
        return f"{self.family}:{self.style}"


def style_sort_key(style: str) -> tuple[int, int, int, str]:
    """Order styles: upright before italic, lighter before heavier, narrower last."""
    s = style.lower()
    italic = int("italic" in s or "oblique" in s)
    width = int(any(w in s for w in ("condensed", "narrow", "compressed", "extended", "wide")))
    weight = 3  # regular
    best = 0
    for rank, words in enumerate(_WEIGHTS):
        for word in words:
            if re.search(rf"\b{re.escape(word)}\b", s) and len(word) > best:
                weight, best = rank, len(word)
    return (width, italic, weight, s)


def system_font_dirs() -> list[Path]:
    """Font folders to index, user folders first so user fonts win over system copies."""
    override = os.environ.get(FONT_DIRS_ENV)
    if override is not None:
        return [Path(p).expanduser() for p in override.split(os.pathsep) if p]
    home = Path.home()
    if sys.platform == "darwin":
        return [home / "Library" / "Fonts", Path("/Library/Fonts"), Path("/System/Library/Fonts")]
    if sys.platform.startswith("win"):
        dirs = []
        local = os.environ.get("LOCALAPPDATA")
        if local:
            dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
        dirs.append(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts")
        return dirs
    xdg_data = os.environ.get("XDG_DATA_HOME") or str(home / ".local" / "share")
    data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    return [
        Path(xdg_data) / "fonts",
        home / ".fonts",
        *(Path(d) / "fonts" for d in data_dirs.split(":") if d),
    ]


def read_faces(path: Path) -> list[FontFace]:
    """Return every face Pillow can open in ``path`` (empty if unreadable)."""
    faces: list[FontFace] = []
    count = _MAX_FACES if path.suffix.lower() in _COLLECTION_SUFFIXES else 1
    for index in range(count):
        try:
            family, style = ImageFont.truetype(str(path), 12, index=index).getname()
        except (OSError, ValueError):
            break
        if family and not family.startswith("."):  # "."-prefixed families are OS-private
            faces.append(FontFace(family.strip(), (style or "Regular").strip(), path, index))
    return faces


@lru_cache(maxsize=8)
def _index(dirs: tuple[Path, ...]) -> tuple[FontFace, ...]:
    seen: set[tuple[str, str]] = set()
    faces: list[FontFace] = []
    for d in dirs:
        if not d.is_dir():
            continue
        for path in sorted(d.rglob("*")):
            if path.suffix.lower() not in FONT_SUFFIXES or not path.is_file():
                continue
            for face in read_faces(path):
                key = (face.family.casefold(), face.style.casefold())
                if key not in seen:  # first folder wins
                    seen.add(key)
                    faces.append(face)
    faces.sort(key=lambda f: (f.family.casefold(), style_sort_key(f.style)))
    return tuple(faces)


def system_fonts(refresh: bool = False) -> tuple[FontFace, ...]:
    """All indexed faces, sorted by family then style. Cached per set of font folders."""
    if refresh:
        _index.cache_clear()
    return _index(tuple(system_font_dirs()))


def font_families() -> dict[str, list[FontFace]]:
    """Faces grouped by family (sorted), each list sorted by style."""
    families: dict[str, list[FontFace]] = {}
    for face in system_fonts():
        families.setdefault(face.family, []).append(face)
    return families


def default_style(faces: list[FontFace]) -> FontFace:
    """The face to use when only a family is given: Regular-like if present, else the first."""
    for wanted in _REGULAR_STYLES:
        for face in faces:
            if face.style.casefold() == wanted:
                return face
    return faces[0]


def parse_font_name(name: str) -> tuple[str, str | None]:
    """Split ``"Family:Style"`` (style optional) into ``(family, style)``."""
    family, sep, style = name.partition(":")
    return family.strip(), (style.strip() or None) if sep else None


def find_face(name: str) -> FontFace:
    """Resolve ``"Family"`` or ``"Family:Style"`` (case-insensitive) to an installed face."""
    family, style = parse_font_name(name)
    families = font_families()
    match = next((faces for fam, faces in families.items() if fam.casefold() == family.casefold()), None)
    if match is None:
        close = difflib.get_close_matches(family, list(families), n=3, cutoff=0.6)
        hint = f" Did you mean: {', '.join(close)}?" if close else " Run 'textlogoroator fonts' to list fonts."
        raise FontError(f"Font family {family!r} not found.{hint}")
    if style is None:
        return default_style(match)
    for face in match:
        if face.style.casefold() == style.casefold():
            return face
    styles = ", ".join(f.style for f in match)
    raise FontError(f"Font {match[0].family!r} has no style {style!r}; available: {styles}")


def default_font() -> FontFace:
    """The first installed ``DEFAULT_FONT_CANDIDATES`` face, else the first indexed face."""
    for candidate in DEFAULT_FONT_CANDIDATES:
        try:
            return find_face(candidate)
        except FontError:
            continue
    faces = system_fonts()
    if not faces:
        raise FontError(
            "No system fonts found. Install a font or pass a font file path with --font."
        )
    return faces[0]


def is_font_file(font: str) -> bool:
    """True if a font argument means a file path rather than ``"Family[:Style]"``."""
    path = Path(font).expanduser()
    return path.suffix.lower() in FONT_SUFFIXES or path.is_file()


def resolve_font(font: str | None) -> FontFace:
    """Resolve a font argument: ``None`` (default), a font file path, or ``"Family[:Style]"``."""
    if font is None or not font.strip():
        return default_font()
    path = Path(font).expanduser()
    if is_font_file(font):
        if not path.is_file():
            raise FontError(f"Font file not found: {path}")
        faces = read_faces(path)
        if not faces:
            raise FontError(f"Cannot load font file {path}")
        return faces[0]
    return find_face(font)


def load_font(font: str | None, size: int) -> ImageFont.FreeTypeFont:
    """Load a font for rendering at ``size`` pixels. See ``resolve_font`` for ``font``."""
    if size < 1:
        raise FontError(f"Font size must be at least 1, got {size}")
    face = resolve_font(font)
    try:
        return ImageFont.truetype(str(face.path), size, index=face.index)
    except OSError as exc:
        raise FontError(f"Cannot load font {face.name} from {face.path}: {exc}") from exc
