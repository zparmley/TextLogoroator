"""Load ImageThemeExtractor JSON themes and resolve logo color roles.

Accepted format (ImageThemeExtractor ``JSON (RGB)`` / ``JSON (Hex)`` exports)::

    { "<theme_name>": { "<key>": [r, g, b] | "#RRGGBB", ... }, ... }

See ``docs/design.md`` (Themes) for the full rules.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RGB = tuple[int, int, int]

MIN_COLORS = 2
MAX_COLORS = 16

# snake_case keys of ImageThemeExtractor's ROLE_ORDER (core/theme_roles.py).
ROLE_KEYS: tuple[str, ...] = (
    "background",
    "text",
    "accent",
    "surface",
    "accent_2",
    "muted",
    "border",
    "highlight",
    "accent_3",
    "surface_2",
    "divider",
    "shadow",
    "accent_4",
    "surface_3",
    "muted_2",
    "border_2",
)

_HEX_RE = re.compile(r"^#([0-9a-fA-F]{6})$")


class ThemeError(ValueError):
    """Raised for an unreadable or invalid theme file, or an unknown role key."""


@dataclass(frozen=True)
class Palette:
    """One named theme: ordered mapping of color key to RGB."""

    name: str
    colors: dict[str, RGB]

    @property
    def keys(self) -> list[str]:
        return list(self.colors)

    def get(self, key: str) -> RGB:
        try:
            return self.colors[key]
        except KeyError:
            raise ThemeError(
                f"Theme {self.name!r} has no color {key!r}; available: {', '.join(self.colors)}"
            ) from None


@dataclass(frozen=True)
class PaintColors:
    """Resolved colors for the logo layers."""

    background: RGB
    paint: RGB
    base: RGB | None = None


def parse_color(value: Any, where: str) -> RGB:
    """Parse ``[r, g, b]`` (ints 0..255) or ``"#RRGGBB"`` into an RGB tuple."""
    if isinstance(value, str):
        m = _HEX_RE.match(value.strip())
        if not m:
            raise ThemeError(f"{where}: expected '#RRGGBB', got {value!r}")
        h = m.group(1)
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    if isinstance(value, list) and len(value) == 3:
        if all(isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= 255 for c in value):
            return (value[0], value[1], value[2])
    raise ThemeError(f"{where}: expected [r, g, b] with integers 0-255 or '#RRGGBB', got {value!r}")


def parse_themes(data: Any) -> dict[str, Palette]:
    """Parse decoded theme JSON into palettes, keyed by theme name (file order kept)."""
    if not isinstance(data, dict) or not data:
        raise ThemeError("Theme file must be a JSON object mapping theme name to colors")
    themes: dict[str, Palette] = {}
    for name, inner in data.items():
        if not isinstance(inner, dict):
            raise ThemeError(f"Theme {name!r}: expected an object of color keys")
        if not (MIN_COLORS <= len(inner) <= MAX_COLORS):
            raise ThemeError(
                f"Theme {name!r}: expected {MIN_COLORS}-{MAX_COLORS} colors, got {len(inner)}"
            )
        colors = {key: parse_color(val, f"Theme {name!r}, key {key!r}") for key, val in inner.items()}
        themes[name] = Palette(name=name, colors=colors)
    return themes


def load_themes(path: str | Path) -> dict[str, Palette]:
    """Read and parse every theme in a JSON theme file."""
    p = Path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ThemeError(f"Cannot read theme file {p}: {exc.strerror or exc}") from exc
    except json.JSONDecodeError as exc:
        raise ThemeError(f"Theme file {p} is not valid JSON: {exc}") from exc
    return parse_themes(data)


def select_theme(themes: dict[str, Palette], theme_name: str | None = None) -> Palette:
    """Pick a theme by name; the name is optional when only one theme exists."""
    if theme_name is not None:
        if theme_name not in themes:
            raise ThemeError(f"No theme {theme_name!r}; available: {', '.join(themes)}")
        return themes[theme_name]
    if len(themes) == 1:
        return next(iter(themes.values()))
    raise ThemeError(f"Theme file has several themes; choose one with a theme name: {', '.join(themes)}")


def load_theme(path: str | Path, theme_name: str | None = None) -> Palette:
    """Load one theme from a JSON theme file."""
    return select_theme(load_themes(path), theme_name)


def default_role_keys(palette: Palette, background_role: str | None = None) -> tuple[str, str]:
    """Return the default ``(background_key, paint_key)`` for a palette.

    - background: ``background_role`` > ``background`` > first key
    - paint: ``accent`` > ``text`` > first key not used by the background
    """
    keys = palette.keys
    if background_role is not None:
        bg_key = background_role
    else:
        bg_key = "background" if "background" in palette.colors else keys[0]
    paint_key = next(
        (k for k in ("accent", "text") if k in palette.colors),
        next((k for k in keys if k != bg_key), keys[0]),
    )
    return bg_key, paint_key


_LAYER_ROLE_PREFERENCE: tuple[str, ...] = (
    "accent",
    "accent_2",
    "accent_3",
    "accent_4",
    "text",
    "highlight",
    "border",
    "muted",
    "surface",
)


def next_layer_role(
    palette: Palette,
    used_roles: Collection[str] = (),
    background_role: str | None = None,
) -> str:
    """Pick a distinct default theme key for a new paint layer.

    When ``used_roles`` is empty, returns the same key as ``default_role_keys``.
    Otherwise prefers the next unused accent/foreground key not matching the background.
    """
    bg_key, default_paint = default_role_keys(palette, background_role)
    candidates: list[str] = []
    for key in (default_paint, *_LAYER_ROLE_PREFERENCE, *palette.keys):
        if key in palette.colors and key != bg_key and key not in candidates:
            candidates.append(key)
    if not candidates:
        return bg_key
    used = set(used_roles)
    for key in candidates:
        if key not in used:
            return key
    return candidates[len(used_roles) % len(candidates)]


def resolve_colors(
    palette: Palette,
    background_role: str | None = None,
    paint_role: str | None = None,
    base_role: str | None = None,
) -> PaintColors:
    """Map palette keys to logo layers. ``None`` roles use ``default_role_keys``; base defaults to none."""
    bg_key, default_paint = default_role_keys(palette, background_role)
    paint_key = paint_role if paint_role is not None else default_paint
    return PaintColors(
        background=palette.get(bg_key),
        paint=palette.get(paint_key),
        base=palette.get(base_role) if base_role is not None else None,
    )


def bundled_theme_files() -> list[Path]:
    """Theme files shipped with the package."""
    return sorted(bundled_sample_theme().parent.glob("*.json"), key=lambda p: p.name.lower())


def load_bundled_themes() -> dict[Path, dict[str, Palette]]:
    """Every theme shipped with the package, by file. Files that are not themes are left out."""
    loaded = {}
    for path in bundled_theme_files():
        try:
            loaded[path] = load_themes(path)
        except ThemeError:
            continue
    return loaded


def bundled_sample_theme() -> Path:
    """Path of the sample theme shipped with the package (used by the GUI at startup)."""
    from importlib.resources import files

    return Path(str(files("textlogoroator") / "assets" / "themes" / "sample.json"))
