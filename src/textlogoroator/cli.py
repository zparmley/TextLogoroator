"""Command-line interface: ``textlogoroator render|fonts|paints|parts|gui``."""

from __future__ import annotations

import argparse
import dataclasses
import re
import sys
from pathlib import Path
from typing import Any, Sequence

from textlogoroator.export import save_logo
from textlogoroator.fonts import FontError, default_font, font_families, system_font_dirs, system_fonts
from textlogoroator.gradient import CHOICES, SETTINGS, Gradient, gradient_limits, validate_gradient
from textlogoroator.paints import PAINT_SETS, PaintError, get_paint_set, param_fields, validate_params
from textlogoroator.recipes import Recipe, RecipeError, load_recipe, save_recipe
from textlogoroator.render import RenderError
from textlogoroator.shapes import ShapeError, shape_parts
from textlogoroator.spec import (
    DEFAULT_PADDING,
    DEFAULT_PAINT,
    DEFAULT_SIZE,
    DEFAULT_SUPERSAMPLE,
    LogoSpec,
    PaintLayer,
)
from textlogoroator.themes import Palette, ThemeError, default_role_keys

PROG = "textlogoroator"
# PaintLayer number fields and their defaults.
_LAYER_NUMBERS = {name: getattr(PaintLayer(), name) for name in ("offset_x", "offset_y", "opacity")}


def _param_dest(paint: str, field_name: str) -> str:
    return f"param__{paint}__{field_name}"


def _param_flag(paint: str, field_name: str) -> str:
    return f"--{paint}-{field_name.replace('_', '-')}"


def _add_paint_params(parser: argparse.ArgumentParser) -> None:
    """Add one ``--<paint>-<param>`` option per paint-set Params field."""
    for name, paint_set in PAINT_SETS.items():
        group = parser.add_argument_group(f"{name} paint options")
        for f in param_fields(paint_set):
            meta = f.metadata
            help_text = f"{meta.get('help', f.name)} (default: {f.default})"
            kwargs: dict[str, Any] = {"dest": _param_dest(name, f.name), "default": None, "help": help_text}
            if f.type in (bool, "bool"):
                kwargs["action"] = argparse.BooleanOptionalAction
            elif "choices" in meta:
                kwargs["choices"] = meta["choices"]
            else:
                kwargs["type"] = {"int": int, "float": float, "str": str}.get(str(f.type), f.type)
                kwargs["metavar"] = {"deg": "DEG", "px": "PX"}.get(
                    meta.get("unit"), f.name.upper() if f.type == "str" else "N"
                )
            group.add_argument(_param_flag(name, f.name), **kwargs)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=PROG, description="Generate stylized text logos.")
    sub = parser.add_subparsers(dest="command", required=True)

    render = sub.add_parser("render", help="Render a logo to a PNG or SVG file")
    render.add_argument("text", nargs="?", help="Logo text (use a literal newline for several lines)")
    render.add_argument("-o", "--output", type=Path, help="Output path: .svg saves an SVG, anything else a PNG (required unless the recipe has one)")
    render.add_argument("--theme", type=Path, help="ImageThemeExtractor JSON theme file (required without --recipe)")
    render.add_argument(
        "--shape", metavar="FILE.svg", type=Path, help="Draw this SVG instead of text; --size is then its height"
    )
    render.add_argument("--recipe", type=Path, help="Recipe file to replay; any other option overrides its value")
    render.add_argument("--save-recipe", metavar="FILE", type=Path, help="Also save these settings as a recipe file")
    render.add_argument("--theme-name", help="Theme to use when the file has several themes")
    render.add_argument(
        "--font",
        metavar="FAMILY[:STYLE]|PATH",
        help="System font as 'Family:Style' (e.g. 'Helvetica Neue:Bold'; style defaults to Regular) "
        "or a font file path (default: first installed of Helvetica Neue, Helvetica, Arial, ... in Bold)",
    )
    render.add_argument("--size", type=int, help=f"Font size in output pixels (default: {DEFAULT_SIZE})")
    render.add_argument("--padding", type=int, help=f"Space around the text in pixels (default: {DEFAULT_PADDING})")
    render.add_argument("--background-role", metavar="KEY", help="Theme key for the background (default: background)")
    render.add_argument("--paint-role", metavar="KEY", help="Theme key for the paint (default: accent, then text)")
    render.add_argument("--base-role", metavar="KEY", help="Theme key to fill the letters under the paint (default: none)")
    render.add_argument("--transparent", action=argparse.BooleanOptionalAction, default=None, help="Use a transparent background")
    render.add_argument(
        "--paint", default=None, choices=list(PAINT_SETS), help=f"Paint set (default: {DEFAULT_PAINT})"
    )
    render.add_argument("--offset-x", metavar="PX", type=float, help="Move the paint layer right (negative: left)")
    render.add_argument("--offset-y", metavar="PX", type=float, help="Move the paint layer down (negative: up)")
    render.add_argument("--opacity", metavar="N", type=float, help="Paint layer opacity, 0 to 100 percent (default: 100)")
    render.add_argument(
        "--layer",
        action="append",
        metavar="SPEC",
        help="Paint layer 'PAINT[:key=value,...]' (bottom-to-top, repeatable; overrides --paint). "
        "A value FROM..TO, such as opacity=100..20, makes a gradient. fill=KEY fills the layer's letters "
        "under its pattern; parts=1+3 fills only those parts of an SVG shape (see 'parts')",
    )
    render.add_argument("--supersample", type=int, help=f"Drawing scale for anti-aliasing (default: {DEFAULT_SUPERSAMPLE})")
    _add_paint_params(render)

    fonts = sub.add_parser("fonts", help="List installed system fonts as Family:Style")
    fonts.add_argument("filter", nargs="?", help="Only fonts whose name contains this text (case-insensitive)")
    fonts.add_argument("--families", action="store_true", help="List family names only")
    fonts.add_argument("--paths", action="store_true", help="Also print each font file path")
    sub.add_parser("paints", help="List paint sets and their parameters")
    parts = sub.add_parser("parts", help="List the parts of an SVG file, for a layer's parts=")
    parts.add_argument("shape", metavar="FILE.svg", type=Path)
    gui = sub.add_parser("gui", help="Open the TextLogoroator window")
    gui.add_argument("--theme", type=Path, help="Theme file to open (default: the bundled sample theme)")
    gui.add_argument("--recipe", type=Path, help="Recipe file to open")
    return parser


def _fmt(value: Any) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


def _parse_bool(raw: str, label: str) -> bool:
    low = raw.strip().lower()
    if low in ("true", "1", "yes", "on"):
        return True
    if low in ("false", "0", "no", "off"):
        return False
    raise PaintError(f"{label}: expected true/false, got {raw!r}")


def _split_layer_options(text: str, separator: str = ",") -> list[str]:
    """Split on ``separator``. A backslash escapes it or a backslash."""
    items = [""]
    pattern = rf"\\([\\{re.escape(separator)}])|({re.escape(separator)})|(.)"
    for escaped, split, other in re.findall(pattern, text, re.DOTALL):
        if split:
            items.append("")
        else:
            items[-1] += escaped or other
    return items


def _escape_layer_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace(",", "\\,")


def parse_layer_spec(spec_text: str) -> PaintLayer:
    """Parse ``PAINT[:key=value,...]`` into a validated ``PaintLayer``."""
    paint_name, sep, rest = spec_text.partition(":")
    paint_set = get_paint_set(paint_name.strip())
    fields_by_name = {f.name: f for f in param_fields(paint_set)}
    role: str | None = None
    fill_role: str | None = None
    parts: tuple[str, ...] = ()
    numbers: dict[str, float] = {}
    gradient: dict[str, Any] = {}
    ramps: dict[str, float] = {}
    to_role: str | None = None
    overrides: dict[str, Any] = {}
    if sep and rest.strip():
        for item in _split_layer_options(rest):
            item = item.strip()
            if not item:
                continue
            if "=" not in item:
                raise PaintError(f"Layer option {item!r} must be key=value")
            raw_key, raw_val = item.split("=", 1)
            key = raw_key.strip().replace("-", "_")
            val = raw_val.strip()
            if key == "role":
                if not val:
                    raise PaintError("Layer option 'role' must not be empty")
                start, dots, end = val.partition("..")
                if dots and not (start.strip() and end.strip()):
                    raise PaintError(f"role: expected FROM..TO, got {val!r}")
                role = start.strip()
                to_role = end.strip() or None
                continue
            if key == "fill":
                if not val:
                    raise PaintError("Layer option 'fill' must not be empty")
                fill_role = val
                continue
            if key == "parts":
                parts = tuple(p.strip() for p in _split_layer_options(raw_val.strip(), "+"))
                if not all(parts):
                    raise PaintError(f"parts: expected part names joined with +, got {val!r}")
                continue
            if key.startswith("gradient_") and key.removeprefix("gradient_") in CHOICES:
                gradient[key.removeprefix("gradient_")] = val
                continue
            if key.removeprefix("gradient_") != key and key.removeprefix("gradient_") in SETTINGS:
                try:
                    gradient[key.removeprefix("gradient_")] = float(val)
                except ValueError:
                    raise PaintError(f"{key}: expected number, got {val!r}") from None
                continue
            is_number = key in _LAYER_NUMBERS or (key in fields_by_name and fields_by_name[key].type == "float")
            if is_number and ".." in val:
                if key not in gradient_limits(paint_set):
                    supported = ", ".join(gradient_limits(paint_set))
                    raise PaintError(f"{paint_set.name}.{key} cannot follow a gradient; supported: {supported}")
                val, _, end = val.partition("..")
                try:
                    ramps[key] = float(end)
                except ValueError:
                    raise PaintError(f"{key}: expected FROM..TO, got {raw_val.strip()!r}") from None
            if key in _LAYER_NUMBERS:
                try:
                    numbers[key] = float(val)
                except ValueError:
                    raise PaintError(f"{key}: expected number, got {val!r}") from None
                continue
            if key not in fields_by_name:
                raise PaintError(f"Unknown option {raw_key.strip()!r} for paint set {paint_set.name!r}")
            f = fields_by_name[key]
            ftype = str(f.type)
            label = f"{paint_set.name}.{f.name}"
            if f.type in (bool, "bool") or ftype == "bool":
                overrides[f.name] = _parse_bool(val, label)
            elif f.type in (int, "int") or ftype == "int":
                try:
                    overrides[f.name] = int(val)
                except ValueError:
                    raise PaintError(f"{label}: expected integer, got {val!r}") from None
            elif f.type in (float, "float") or ftype == "float":
                try:
                    overrides[f.name] = float(val)
                except ValueError:
                    raise PaintError(f"{label}: expected number, got {val!r}") from None
            else:
                overrides[f.name] = val
    params = paint_set.Params(**overrides)
    validate_params(paint_set, params)
    has_gradient = bool(ramps) or to_role is not None
    if gradient and not has_gradient:
        raise PaintError("Gradient options need a setting with a range, for example opacity=100..20")
    layer_gradient = Gradient(**gradient, to=ramps, to_role=to_role) if has_gradient else None
    if layer_gradient is not None:
        validate_gradient(paint_set, layer_gradient)
    return PaintLayer(
        paint=paint_set.name,
        params=params,
        role=role,
        gradient=layer_gradient,
        parts=parts,
        fill_role=fill_role,
        **numbers,
    )


def format_layer_spec(layer: PaintLayer, palette: Palette, background_role: str | None = None) -> str:
    """Format a ``PaintLayer`` as ``PAINT[:key=value,...]``, omitting defaults."""
    paint_set = get_paint_set(layer.paint)
    _, default_paint = default_role_keys(palette, background_role)
    parts: list[str] = []
    if layer.gradient is not None and layer.gradient.to_role is not None:
        parts.append(f"role={_escape_layer_value(f'{layer.role or default_paint}..{layer.gradient.to_role}')}")
    elif layer.role is not None and layer.role != default_paint:
        parts.append(f"role={_escape_layer_value(layer.role)}")
    if layer.fill_role is not None:
        parts.append(f"fill={_escape_layer_value(layer.fill_role)}")
    if layer.parts:
        names = "+".join(name.replace("\\", "\\\\").replace("+", "\\+") for name in layer.parts)
        parts.append(f"parts={_escape_layer_value(names)}")
    to = layer.gradient.to if layer.gradient is not None else {}
    for name, default in _LAYER_NUMBERS.items():
        value = getattr(layer, name)
        if name in to:
            parts.append(f"{name}={_fmt(value)}..{_fmt(to[name])}")
        elif value != default:
            parts.append(f"{name}={_fmt(value)}")
    if layer.gradient is not None and layer.gradient.active:
        for name, choices in CHOICES.items():
            value = getattr(layer.gradient, name)
            if value != choices[0]:
                parts.append(f"gradient-{name}={value}")
        for name, default in SETTINGS.items():
            value = getattr(layer.gradient, name)
            if value != default:
                parts.append(f"gradient-{name.replace('_', '-')}={_fmt(value)}")
    params = layer.params if layer.params is not None else paint_set.Params()
    for f in param_fields(paint_set):
        if f.name in to:
            parts.append(f"{f.name}={_fmt(getattr(params, f.name))}..{_fmt(to[f.name])}")
    if layer.params is not None:
        for f in param_fields(paint_set):
            value = getattr(layer.params, f.name)
            if value == f.default or f.name in to:
                continue
            if isinstance(value, bool):
                parts.append(f"{f.name}={'true' if value else 'false'}")
            else:
                parts.append(f"{f.name}={_escape_layer_value(_fmt(value))}")
    return f"{layer.paint}:{','.join(parts)}" if parts else layer.paint


def render_argv(
    spec: LogoSpec, theme_path: str | Path, output: str | Path, theme_name: str | None = None
) -> list[str]:
    """Return the ``textlogoroator render`` argv that reproduces ``spec``; defaults are omitted."""
    argv = [PROG, "render", "--theme", str(theme_path)]
    if theme_name is not None:
        argv += ["--theme-name", theme_name]
    argv += ["-o", str(output)]
    if spec.font is not None:
        argv += ["--font", spec.font]
    if spec.size != DEFAULT_SIZE:
        argv += ["--size", str(spec.size)]
    if spec.padding != DEFAULT_PADDING:
        argv += ["--padding", str(spec.padding)]
    default_bg, _ = default_role_keys(spec.palette)
    if spec.background_role is not None and spec.background_role != default_bg:
        argv += ["--background-role", spec.background_role]
    if spec.base_role is not None:
        argv += ["--base-role", spec.base_role]
    if spec.transparent:
        argv.append("--transparent")

    visible_layers = tuple(layer for layer in spec.effective_layers() if layer.visible)
    # Only --layer can express a gradient, a layer fill or parts.
    layer_only = any(
        (layer.gradient is not None and layer.gradient.active) or layer.fill_role is not None or layer.parts
        for layer in visible_layers
    )
    if len(visible_layers) == 1 and not layer_only:
        layer = visible_layers[0]
        _, default_paint = default_role_keys(spec.palette, spec.background_role)
        if layer.role is not None and layer.role != default_paint:
            argv += ["--paint-role", layer.role]
        if layer.paint != DEFAULT_PAINT:
            argv += ["--paint", layer.paint]
        for name, default in _LAYER_NUMBERS.items():
            if getattr(layer, name) != default:
                argv += [f"--{name.replace('_', '-')}", _fmt(getattr(layer, name))]
        paint_set = get_paint_set(layer.paint)
        if layer.params is not None:
            for f in param_fields(paint_set):
                value = getattr(layer.params, f.name)
                if value == f.default:
                    continue
                flag = _param_flag(layer.paint, f.name)
                if isinstance(value, bool):
                    argv.append(flag if value else f"--no-{flag[2:]}")
                elif isinstance(value, str) and value.startswith("-"):
                    argv.append(f"{flag}={value}")  # or argparse reads the value as an option
                else:
                    argv += [flag, _fmt(value)]
    else:
        for layer in visible_layers:
            argv += ["--layer", format_layer_spec(layer, spec.palette, spec.background_role)]

    if spec.supersample != DEFAULT_SUPERSAMPLE:
        argv += ["--supersample", str(spec.supersample)]
    if spec.shape is not None:
        argv += ["--shape", str(spec.shape)]
    else:
        # "--" keeps text that starts with "-" from being read as an option.
        argv += ["--", spec.text] if spec.text.startswith("-") else [spec.text]
    return argv


def _has_any_paint_param(args: argparse.Namespace) -> bool:
    return any(
        getattr(args, _param_dest(name, f.name)) is not None
        for name, paint_set in PAINT_SETS.items()
        for f in param_fields(paint_set)
    )


def _paint_params(parser: argparse.ArgumentParser, args: argparse.Namespace, layer: PaintLayer) -> Any:
    """Build the chosen paint set's Params on top of ``layer``; reject options for other paint sets."""
    selected = args.paint or layer.paint
    for name, paint_set in PAINT_SETS.items():
        if name == selected:
            continue
        for f in param_fields(paint_set):
            if getattr(args, _param_dest(name, f.name)) is not None:
                parser.error(f"{_param_flag(name, f.name)} has no effect with --paint {selected}")
    paint_set = get_paint_set(selected)
    overrides = {
        f.name: value
        for f in param_fields(paint_set)
        if (value := getattr(args, _param_dest(selected, f.name))) is not None
    }
    if selected == layer.paint and layer.params is not None:
        return dataclasses.replace(layer.params, **overrides)
    return paint_set.Params(**overrides)


def _gradient_from_args(args: argparse.Namespace, layer: PaintLayer) -> Gradient | None:
    """``layer``'s gradient, without the settings that the passed options replace."""
    if layer.gradient is None:
        return None
    paint_set = get_paint_set(layer.paint)
    replaced = {name for name in _LAYER_NUMBERS if getattr(args, name) is not None}
    for f in param_fields(paint_set):
        if getattr(args, _param_dest(layer.paint, f.name)) is not None or args.paint not in (None, layer.paint):
            replaced.add(f.name)
    to = {name: value for name, value in layer.gradient.to.items() if name not in replaced}
    to_role = layer.gradient.to_role if args.paint_role is None else None
    gradient = dataclasses.replace(layer.gradient, to=to, to_role=to_role)
    return gradient if gradient.active else None


def _recipe_from_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> Recipe:
    """Apply the options that were passed on top of ``--recipe``, or on top of the defaults."""
    if args.recipe is None:
        if args.text is not None and args.shape is not None:
            parser.error("give text or --shape, not both")
        text = args.text if args.shape is None else ""
        missing = [n for n, v in (("text or --shape", text), ("--theme", args.theme), ("-o/--output", args.output)) if v is None]
        if missing:
            parser.error(f"the following arguments are required: {', '.join(missing)} (or --recipe)")
        base = Recipe(text=text, shape=args.shape)
    else:
        base = load_recipe(args.recipe)

    changes: dict[str, Any] = {
        name: value
        for name in ("text", "font", "size", "padding", "background_role", "base_role", "transparent", "supersample", "output")
        if (value := getattr(args, name)) is not None
    }
    if args.shape is not None:
        if args.text is not None:
            parser.error("give text or --shape, not both")
        changes["shape"] = args.shape
    elif args.text is not None:
        changes["shape"] = None  # text replaces the recipe's shape
    if args.theme is not None:  # another file: the recipe's theme name and saved colors do not apply
        changes.update(theme_path=args.theme, theme_name=args.theme_name, palette=None)
    elif args.theme_name is not None:
        changes["theme_name"] = args.theme_name
        if args.theme_name != base.theme_name:
            changes["palette"] = None

    numbers = {name: value for name in _LAYER_NUMBERS if (value := getattr(args, name)) is not None}
    paint_options = (
        args.paint is not None or args.paint_role is not None or bool(numbers) or _has_any_paint_param(args)
    )
    if args.layer:
        if paint_options:
            parser.error("Cannot combine --layer with --paint, --paint-role, --offset-x/-y, --opacity, or per-paint options")
        changes["layers"] = tuple(parse_layer_spec(s) for s in args.layer)
    elif paint_options:
        if len(base.layers) > 1:
            parser.error("The recipe has several layers; use --layer to replace them")
        layer = base.layers[0]
        changes["layers"] = (
            dataclasses.replace(
                layer,
                paint=args.paint or layer.paint,
                params=_paint_params(parser, args, layer),
                role=args.paint_role if args.paint_role is not None else layer.role,
                gradient=_gradient_from_args(args, layer),
                **numbers,
            ),
        )
    recipe = dataclasses.replace(base, **changes)
    if recipe.output is None:
        parser.error("the recipe has no output path; use -o/--output")
    return recipe


def _cmd_render(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    recipe = _recipe_from_args(parser, args)
    output = recipe.output
    assert output is not None
    if not output.parent.is_dir():
        raise RenderError(f"Output folder does not exist: {output.parent}")
    if args.save_recipe is not None and not args.save_recipe.parent.is_dir():
        raise RecipeError(f"Recipe folder does not exist: {args.save_recipe.parent}")
    if recipe.uses_saved_colors() and recipe.theme_path is not None:
        print(f"{PROG}: theme file {recipe.theme_path} not found; using the colors saved in the recipe", file=sys.stderr)
    spec = recipe.to_spec()
    width, height = save_logo(spec, output)
    print(f"Wrote {output} ({width}x{height})")
    if args.save_recipe is not None:
        print(f"Wrote {save_recipe(Recipe.from_spec(spec, recipe.theme_path, output), args.save_recipe)}")
    return 0


def _cmd_fonts(args: argparse.Namespace) -> int:
    needle = (args.filter or "").casefold()
    if args.families:
        lines = [family for family in font_families() if needle in family.casefold()]
    else:
        lines = []
        for face in system_fonts():
            if needle not in face.name.casefold():
                continue
            location = f"\t{face.path}" + (f" (face {face.index})" if face.index else "")
            lines.append(face.name + (location if args.paths else ""))
    if not lines:
        searched = ", ".join(str(d) for d in system_font_dirs())
        print(f"No fonts match. Searched: {searched}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    if not args.filter:
        print(f"Default font: {default_font().name}", file=sys.stderr)
    return 0


def _cmd_paints() -> int:
    for name, paint_set in PAINT_SETS.items():
        print(name)
        for f in param_fields(paint_set):
            unit = f.metadata.get("unit", "")
            extra = f" choices: {', '.join(f.metadata['choices'])}" if "choices" in f.metadata else ""
            print(f"  {_param_flag(name, f.name):<22} default {f.default}{unit}  {f.metadata.get('help', '')}{extra}")
    return 0


def _cmd_parts(args: argparse.Namespace) -> int:
    try:
        parts = shape_parts(args.shape)
    except ShapeError as exc:
        raise RenderError(str(exc)) from exc
    for part in parts:
        print(f"{part.name}\t{part.kind}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "render":
            return _cmd_render(parser, args)
        if args.command == "fonts":
            return _cmd_fonts(args)
        if args.command == "paints":
            return _cmd_paints()
        if args.command == "parts":
            return _cmd_parts(args)
        if args.command == "gui":
            from textlogoroator.ui import main as gui_main

            return gui_main(theme=args.theme, recipe=args.recipe)
    except (ThemeError, FontError, PaintError, RecipeError, RenderError) as exc:
        print(f"{PROG}: error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"{PROG}: error: {exc}", file=sys.stderr)
        return 1
    parser.error(f"Unknown command {args.command!r}")
    return 2  # unreachable; parser.error exits

