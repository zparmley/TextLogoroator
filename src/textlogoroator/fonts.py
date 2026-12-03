"""Bundled-font discovery and font resolution."""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

from PIL import ImageFont

DEFAULT_FONT = "Orbitron-Black"
FONT_SUFFIXES = (".ttf", ".otf", ".ttc")


class FontError(ValueError):
    """Raised when a font cannot be found or loaded."""


def bundled_fonts_dir() -> Path:
    return Path(str(files("textlogoroator") / "assets" / "fonts"))


def bundled_fonts() -> dict[str, Path]:
    """Return bundled fonts keyed by file stem, sorted by name."""
    d = bundled_fonts_dir()
    found = [p for p in d.iterdir() if p.suffix.lower() in FONT_SUFFIXES] if d.is_dir() else []
    return {p.stem: p for p in sorted(found, key=lambda p: p.stem.lower())}


def load_font(font: str, size: int) -> ImageFont.FreeTypeFont:
    """Load a font by bundled stem, file path, or file name Pillow finds in system font folders."""
    if size < 1:
        raise FontError(f"Font size must be at least 1, got {size}")
    bundled = bundled_fonts()
    if font in bundled:
        return ImageFont.truetype(str(bundled[font]), size)
    path = Path(font).expanduser()
    if path.is_file():
        try:
            return ImageFont.truetype(str(path), size)
        except OSError as exc:
            raise FontError(f"Cannot load font file {path}: {exc}") from exc
    try:
        # Pillow searches the platform's system font folders for a bare file name.
        return ImageFont.truetype(font, size)
    except OSError:
        raise FontError(
            f"Font {font!r} not found. Use a bundled font ({', '.join(bundled)}), "
            "a font file path, or a system font file name such as 'Arial.ttf'."
        ) from None
