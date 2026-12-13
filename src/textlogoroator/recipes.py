"""Recipe files: a portable JSON description of one complete logo.

A recipe holds the text (or SVG shape), theme, font, sizes, color roles, paint layers and
output path. ``textlogoroator render --recipe`` replays it, and the GUI saves
and reopens it. Modelled on ImageThemeExtractor's ``core/recipes.py``.
See ``docs/design.md`` (Recipes).

Paths are stored relative to the recipe file when possible. The theme's colors
are stored too, and are used when the theme file is missing.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from textlogoroator.fonts import is_font_file, resolve_font
from textlogoroator.gradient import CHOICES, SETTINGS, Gradient, validate_gradient
from textlogoroator.paints import PaintError, font_fields, get_paint_set, param_fields, validate_params
from textlogoroator.spec import DEFAULT_PADDING, DEFAULT_SIZE, DEFAULT_SUPERSAMPLE, LogoSpec, PaintLayer
from textlogoroator.themes import Palette, ThemeError, bundled_sample_theme, load_theme, parse_themes

RECIPE_KIND = "textlogoroator.recipe"
RECIPE_SCHEMA_VERSION = 1
RECIPE_SUFFIX = ".recipe.json"
#: Stored with the file name, instead of a path into the installed package.
_BUNDLED_THEME = "bundled:"


class RecipeError(ValueError):
    """Raised for an unreadable or invalid recipe file."""


@dataclass(frozen=True)
class Recipe:
    """One complete logo. Paths loaded from a file are absolute."""

    text: str
    theme_path: Path | None = None
    theme_name: str | None = None
    # Saved copy of the theme; used only when ``theme_path`` does not exist.
    palette: Palette | None = None
    font: str | None = None  # as LogoSpec.font
    size: int = DEFAULT_SIZE
    padding: int = DEFAULT_PADDING
    background_role: str | None = None
    base_role: str | None = None
    transparent: bool = False
    supersample: int = DEFAULT_SUPERSAMPLE
    layers: tuple[PaintLayer, ...] = (PaintLayer(),)  # bottom to top
    output: Path | None = None
    shape: Path | None = None  # an SVG file drawn instead of the text

    @classmethod
    def from_spec(cls, spec: LogoSpec, theme_path: str | Path | None, output: str | Path | None) -> Recipe:
        return cls(
            text=spec.text,
            theme_path=Path(theme_path) if theme_path is not None else None,
            theme_name=spec.palette.name,
            palette=spec.palette,
            font=spec.font,
            size=spec.size,
            padding=spec.padding,
            background_role=spec.background_role,
            base_role=spec.base_role,
            transparent=spec.transparent,
            supersample=spec.supersample,
            layers=spec.effective_layers(),
            output=Path(output) if output is not None else None,
            shape=spec.shape,
        )

    def uses_saved_colors(self) -> bool:
        """True if the theme file is missing and the recipe has its own copy of the colors."""
        return self.palette is not None and (self.theme_path is None or not self.theme_path.is_file())

    def load_palette(self) -> Palette:
        """The theme file's current colors, or the saved copy if the file is missing."""
        if self.uses_saved_colors():
            assert self.palette is not None
            return self.palette
        if self.theme_path is None:
            raise ThemeError("The recipe has no theme")
        return load_theme(self.theme_path, self.theme_name)

    def to_spec(self) -> LogoSpec:
        return LogoSpec(
            text=self.text,
            palette=self.load_palette(),
            font=self.font,
            size=self.size,
            padding=self.padding,
            background_role=self.background_role,
            base_role=self.base_role,
            transparent=self.transparent,
            supersample=self.supersample,
            layers=self.layers,
            shape=self.shape,
        )


# ---- paths ------------------------------------------------------------------


def _normalize(path: str | Path) -> Path:
    # Not resolve(): symlinked folders (macOS /var -> /private/var) give odd relative paths.
    return Path(os.path.normpath(Path(path).expanduser().absolute()))


def _path_text(path: str | Path, base_dir: Path) -> str:
    """Relative to ``base_dir`` (POSIX separators); absolute if on another Windows drive."""
    target = _normalize(path)
    try:
        return Path(os.path.relpath(target, base_dir)).as_posix()
    except ValueError:
        return target.as_posix()


def _path_from(text: str, base_dir: Path) -> Path:
    return _normalize(base_dir / Path(text).expanduser())


# ---- writing ----------------------------------------------------------------


def _layer_to_dict(layer: PaintLayer, base_dir: Path) -> dict[str, Any]:
    paint_set = get_paint_set(layer.paint)
    params = layer.params if layer.params is not None else paint_set.Params()
    try:
        validate_params(paint_set, params)
        if layer.gradient is not None:
            validate_gradient(paint_set, layer.gradient)
    except PaintError as exc:
        raise RecipeError(str(exc)) from exc
    data: dict[str, Any] = {"paint": layer.paint}
    if layer.role is not None:
        data["role"] = layer.role
    data["visible"] = layer.visible
    data["offset_x"] = layer.offset_x
    data["offset_y"] = layer.offset_y
    data["opacity"] = layer.opacity
    if layer.fill_role is not None:
        data["fill_role"] = layer.fill_role
    if layer.parts:
        data["parts"] = list(layer.parts)
    if layer.gradient is not None:
        data["gradient"] = {name: getattr(layer.gradient, name) for name in SETTINGS} | {
            **{name: getattr(layer.gradient, name) for name in CHOICES},
            "to": dict(layer.gradient.to),
        }
        if layer.gradient.to_role is not None:
            data["gradient"]["to_role"] = layer.gradient.to_role
    data["params"] = {f.name: getattr(params, f.name) for f in param_fields(paint_set)}
    for f in font_fields(paint_set):  # as for the logo's font: a path goes in "<name>_file"
        if is_font_file(getattr(params, f.name)):
            data["params"][f"{f.name}_file"] = _path_text(data["params"].pop(f.name), base_dir)
    return data


def recipe_to_dict(recipe: Recipe, base_dir: Path) -> dict[str, Any]:
    """JSON-compatible data, with paths relative to ``base_dir`` when possible."""
    data: dict[str, Any] = {"kind": RECIPE_KIND, "schema_version": RECIPE_SCHEMA_VERSION, "text": recipe.text}
    theme: dict[str, Any] = {}
    if recipe.theme_path is not None:
        bundled = _normalize(recipe.theme_path).parent == _normalize(bundled_sample_theme()).parent
        theme["path"] = _BUNDLED_THEME + recipe.theme_path.name if bundled else _path_text(recipe.theme_path, base_dir)
    if recipe.theme_name is not None:
        theme["name"] = recipe.theme_name
    if recipe.palette is not None:
        theme["colors"] = {key: "#{:02X}{:02X}{:02X}".format(*rgb) for key, rgb in recipe.palette.colors.items()}
    data["theme"] = theme
    if recipe.font is not None and is_font_file(recipe.font):
        data["font_file"] = _path_text(recipe.font, base_dir)
    else:
        # Name the default font, so the recipe does not depend on the machine's default.
        data["font"] = recipe.font if recipe.font is not None else resolve_font(None).name
    data["size"] = recipe.size
    data["padding"] = recipe.padding
    if recipe.background_role is not None:
        data["background_role"] = recipe.background_role
    if recipe.base_role is not None:
        data["base_role"] = recipe.base_role
    data["transparent"] = recipe.transparent
    data["supersample"] = recipe.supersample
    data["layers"] = [_layer_to_dict(layer, base_dir) for layer in recipe.layers]
    if recipe.output is not None:
        _check_output(recipe.output)
        data["output"] = _path_text(recipe.output, base_dir)
    if recipe.shape is not None:
        data["shape"] = _path_text(recipe.shape, base_dir)
    return data


def save_recipe(recipe: Recipe, path: str | Path) -> Path:
    """Write ``recipe`` as indented JSON, with paths relative to the file's folder."""
    target = _normalize(path)
    if recipe.theme_path is not None and target.exists() and recipe.theme_path.exists():
        if target.samefile(recipe.theme_path):
            raise RecipeError(f"{target.name} is the theme file; save the recipe under another name")
    data = recipe_to_dict(recipe, target.parent)
    target.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target


# ---- reading ----------------------------------------------------------------


def _check_output(path: Path) -> None:
    # A recipe from elsewhere can overwrite a PNG or SVG, but must not overwrite other kinds of files.
    if path.suffix.lower() not in (".png", ".svg"):
        raise RecipeError(f"Recipe 'output' must be a .png or .svg file, got {str(path)!r}")


_TYPE_NAMES = {str: "a string", int: "an integer", float: "a number", bool: "true or false", dict: "an object", list: "a list"}


def _typed(value: Any, kind: type, label: str) -> Any:
    ok = isinstance(value, (int, float) if kind is float else kind)
    if isinstance(value, bool) and kind is not bool:
        ok = False
    if ok and kind is float:
        ok = math.isfinite(value)
    if not ok:
        raise RecipeError(f"Recipe {label!r} must be {_TYPE_NAMES[kind]}, got {value!r}")
    return float(value) if kind is float else value


def _get(data: dict[str, Any], key: str, kind: type, default: Any = None, prefix: str = "") -> Any:
    value = data.get(key)
    return default if value is None else _typed(value, kind, prefix + key)


def _layer_from_dict(raw: Any, label: str, base_dir: Path) -> PaintLayer:
    data = _typed(raw, dict, label)
    prefix = f"{label}."
    name = _get(data, "paint", str, prefix=prefix)
    if name is None:
        raise RecipeError(f"Recipe {label!r} is missing 'paint'")
    try:
        paint_set = get_paint_set(name)
        kinds = {
            f.name: {"bool": bool, "int": int, "float": float, "str": str}[str(f.type)]
            for f in param_fields(paint_set)
        }
        font_files = {f"{f.name}_file": f.name for f in font_fields(paint_set)}
        values = {}
        for key, value in _get(data, "params", dict, {}, prefix).items():
            if key in font_files:
                path = _typed(value, str, f"{prefix}params.{key}")
                values[font_files[key]] = str(_path_from(path, base_dir))
                continue
            if key not in kinds:
                raise RecipeError(f"Recipe {label!r}: unknown option {key!r} for paint set {name!r}")
            values[key] = _typed(value, kinds[key], f"{prefix}params.{key}")
        params = paint_set.Params(**values)
        validate_params(paint_set, params)
        gradient = None
        raw_gradient = _get(data, "gradient", dict, prefix=prefix)
        if raw_gradient is not None:
            inner = f"{prefix}gradient."
            settings = {key: _get(raw_gradient, key, float, default, inner) for key, default in SETTINGS.items()}
            to = _get(raw_gradient, "to", dict, {}, inner)
            to = {key: _typed(value, float, f"{inner}to.{key}") for key, value in to.items()}
            choices = {key: _get(raw_gradient, key, str, options[0], inner) for key, options in CHOICES.items()}
            gradient = Gradient(**settings, **choices, to=to, to_role=_get(raw_gradient, "to_role", str, prefix=inner))
            validate_gradient(paint_set, gradient)
    except PaintError as exc:
        raise RecipeError(f"Recipe {label!r}: {exc}") from exc
    parts = tuple(_typed(p, str, f"{prefix}parts[{i}]") for i, p in enumerate(_get(data, "parts", list, [], prefix)))
    opacity = _get(data, "opacity", float, 100.0, prefix)
    if not 0 <= opacity <= 100:
        raise RecipeError(f"Recipe {prefix + 'opacity'!r} must be from 0 to 100, got {opacity:g}")
    return PaintLayer(
        paint=name,
        params=params,
        role=_get(data, "role", str, prefix=prefix),
        visible=_get(data, "visible", bool, True, prefix),
        offset_x=_get(data, "offset_x", float, 0.0, prefix),
        offset_y=_get(data, "offset_y", float, 0.0, prefix),
        opacity=opacity,
        gradient=gradient,
        parts=parts,
        fill_role=_get(data, "fill_role", str, prefix=prefix),
    )


def recipe_from_dict(data: Any, base_dir: Path) -> Recipe:
    """Validate recipe data. Relative paths resolve against ``base_dir``; unknown keys are ignored."""
    if not isinstance(data, dict) or data.get("kind") != RECIPE_KIND:
        raise RecipeError(f'Not a TextLogoroator recipe (expected "kind": "{RECIPE_KIND}")')
    version = _typed(data.get("schema_version"), int, "schema_version")
    if version > RECIPE_SCHEMA_VERSION:
        raise RecipeError(
            f"Recipe schema_version {version} is newer than this version of TextLogoroator "
            f"supports ({RECIPE_SCHEMA_VERSION}). Upgrade TextLogoroator."
        )
    if version < 1:
        raise RecipeError(f"Invalid recipe schema_version: {version}")
    text = _get(data, "text", str)
    if text is None:
        raise RecipeError("Recipe is missing 'text'")

    theme = _get(data, "theme", dict, {})
    path_text = _get(theme, "path", str, prefix="theme.")
    theme_path = None
    if path_text is not None:
        if path_text.startswith(_BUNDLED_THEME):
            theme_path = bundled_sample_theme().parent / Path(path_text.removeprefix(_BUNDLED_THEME)).name
        else:
            theme_path = _path_from(path_text, base_dir)
    theme_name = _get(theme, "name", str, prefix="theme.")
    colors = _get(theme, "colors", dict, prefix="theme.")
    palette = None
    if colors is not None:
        name = theme_name or "theme"
        try:
            palette = parse_themes({name: colors})[name]
        except ThemeError as exc:
            raise RecipeError(f"Recipe 'theme.colors': {exc}") from exc
    if theme_path is None and palette is None:
        raise RecipeError("Recipe 'theme' needs a 'path' or 'colors'")

    font = _get(data, "font", str)
    font_file = _get(data, "font_file", str)
    if font is not None and font_file is not None:
        raise RecipeError("Recipe must not have both 'font' and 'font_file'")
    if font_file is not None:
        font = str(_path_from(font_file, base_dir))

    layers_raw = _get(data, "layers", list, [{"paint": PaintLayer().paint}])
    if not layers_raw:
        raise RecipeError("Recipe 'layers' must not be empty")

    size = _get(data, "size", int, DEFAULT_SIZE)
    padding = _get(data, "padding", int, DEFAULT_PADDING)
    supersample = _get(data, "supersample", int, DEFAULT_SUPERSAMPLE)
    for key, value, low in (("size", size, 1), ("padding", padding, 0), ("supersample", supersample, 1)):
        if value < low:
            raise RecipeError(f"Recipe {key!r} must be at least {low}, got {value}")

    output_text = _get(data, "output", str)
    output = None
    if output_text is not None:
        output = _path_from(output_text, base_dir)
        _check_output(output)

    shape_text = _get(data, "shape", str)
    return Recipe(
        shape=_path_from(shape_text, base_dir) if shape_text is not None else None,
        text=text,
        theme_path=theme_path,
        theme_name=theme_name,
        palette=palette,
        font=font,
        size=size,
        padding=padding,
        background_role=_get(data, "background_role", str),
        base_role=_get(data, "base_role", str),
        transparent=_get(data, "transparent", bool, False),
        supersample=supersample,
        layers=tuple(_layer_from_dict(raw, f"layers[{i}]", base_dir) for i, raw in enumerate(layers_raw)),
        output=output,
    )


def load_recipe(path: str | Path) -> Recipe:
    """Read and validate a recipe file. Relative paths resolve against its folder."""
    target = _normalize(path)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except OSError as exc:
        raise RecipeError(f"Cannot read recipe {target}: {exc.strerror or exc}") from exc
    except ValueError as exc:  # JSONDecodeError, UnicodeDecodeError
        raise RecipeError(f"Recipe {target} is not valid JSON: {exc}") from exc
    return recipe_from_dict(data, target.parent)
