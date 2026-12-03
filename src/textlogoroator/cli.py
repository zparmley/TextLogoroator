"""Command-line interface: ``textlogoroator render|fonts|paints``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Sequence

from textlogoroator.fonts import DEFAULT_FONT, FontError, bundled_fonts
from textlogoroator.paints import PAINT_SETS, PaintError, get_paint_set, param_fields
from textlogoroator.render import RenderError, render_logo
from textlogoroator.spec import (
    DEFAULT_PADDING,
    DEFAULT_PAINT,
    DEFAULT_SIZE,
    DEFAULT_SUPERSAMPLE,
    LogoSpec,
)
from textlogoroator.themes import ThemeError, default_role_keys, load_theme

PROG = "textlogoroator"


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
                kwargs["metavar"] = "DEG" if meta.get("unit") == "deg" else "PX" if meta.get("unit") == "px" else "N"
            group.add_argument(_param_flag(name, f.name), **kwargs)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=PROG, description="Generate stylized text logos.")
    sub = parser.add_subparsers(dest="command", required=True)

    render = sub.add_parser("render", help="Render a logo to a PNG file")
    render.add_argument("text", help="Logo text (use a literal newline for several lines)")
    render.add_argument("-o", "--output", required=True, type=Path, help="Output PNG path")
    render.add_argument("--theme", required=True, type=Path, help="ImageThemeExtractor JSON theme file")
    render.add_argument("--theme-name", help="Theme to use when the file has several themes")
    render.add_argument(
        "--font", default=DEFAULT_FONT, help=f"Bundled font name, font file path, or system font file name (default: {DEFAULT_FONT})"
    )
    render.add_argument("--size", type=int, default=DEFAULT_SIZE, help=f"Font size in output pixels (default: {DEFAULT_SIZE})")
    render.add_argument("--padding", type=int, default=DEFAULT_PADDING, help=f"Space around the text in pixels (default: {DEFAULT_PADDING})")
    render.add_argument("--background-role", metavar="KEY", help="Theme key for the background (default: background)")
    render.add_argument("--paint-role", metavar="KEY", help="Theme key for the paint (default: accent, then text)")
    render.add_argument("--base-role", metavar="KEY", help="Theme key to fill the letters under the paint (default: none)")
    render.add_argument("--transparent", action="store_true", help="Use a transparent background")
    render.add_argument("--paint", default=DEFAULT_PAINT, choices=list(PAINT_SETS), help=f"Paint set (default: {DEFAULT_PAINT})")
    render.add_argument("--supersample", type=int, default=DEFAULT_SUPERSAMPLE, help=f"Drawing scale for anti-aliasing (default: {DEFAULT_SUPERSAMPLE})")
    _add_paint_params(render)

    sub.add_parser("fonts", help="List bundled fonts")
    sub.add_parser("paints", help="List paint sets and their parameters")
    gui = sub.add_parser("gui", help="Open the TextLogoroator window")
    gui.add_argument("--theme", type=Path, help="Theme file to open (default: the bundled sample theme)")
    return parser


def _fmt(value: Any) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


def render_argv(
    spec: LogoSpec, theme_path: str | Path, output: str | Path, theme_name: str | None = None
) -> list[str]:
    """Return the ``textlogoroator render`` argv that reproduces ``spec``; defaults are omitted."""
    argv = [PROG, "render", "--theme", str(theme_path)]
    if theme_name is not None:
        argv += ["--theme-name", theme_name]
    argv += ["-o", str(output)]
    if spec.font != DEFAULT_FONT:
        argv += ["--font", spec.font]
    if spec.size != DEFAULT_SIZE:
        argv += ["--size", str(spec.size)]
    if spec.padding != DEFAULT_PADDING:
        argv += ["--padding", str(spec.padding)]
    default_bg, _ = default_role_keys(spec.palette)
    if spec.background_role is not None and spec.background_role != default_bg:
        argv += ["--background-role", spec.background_role]
    _, default_paint = default_role_keys(spec.palette, spec.background_role)
    if spec.paint_role is not None and spec.paint_role != default_paint:
        argv += ["--paint-role", spec.paint_role]
    if spec.base_role is not None:
        argv += ["--base-role", spec.base_role]
    if spec.transparent:
        argv.append("--transparent")
    if spec.paint != DEFAULT_PAINT:
        argv += ["--paint", spec.paint]
    paint_set = get_paint_set(spec.paint)
    if spec.paint_params is not None:
        for f in param_fields(paint_set):
            value = getattr(spec.paint_params, f.name)
            if value == f.default:
                continue
            flag = _param_flag(spec.paint, f.name)
            if isinstance(value, bool):
                argv.append(flag if value else f"--no-{flag[2:]}")
            else:
                argv += [flag, _fmt(value)]
    if spec.supersample != DEFAULT_SUPERSAMPLE:
        argv += ["--supersample", str(spec.supersample)]
    # "--" keeps text that starts with "-" from being read as an option.
    argv += ["--", spec.text] if spec.text.startswith("-") else [spec.text]
    return argv


def _paint_params(parser: argparse.ArgumentParser, args: argparse.Namespace) -> Any:
    """Build the chosen paint set's Params; reject options for other paint sets."""
    for name, paint_set in PAINT_SETS.items():
        if name == args.paint:
            continue
        for f in param_fields(paint_set):
            if getattr(args, _param_dest(name, f.name)) is not None:
                parser.error(f"{_param_flag(name, f.name)} has no effect with --paint {args.paint}")
    paint_set = get_paint_set(args.paint)
    overrides = {
        f.name: value
        for f in param_fields(paint_set)
        if (value := getattr(args, _param_dest(args.paint, f.name))) is not None
    }
    return paint_set.Params(**overrides)


def _cmd_render(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    params = _paint_params(parser, args)
    if not args.output.parent.is_dir():
        raise RenderError(f"Output folder does not exist: {args.output.parent}")
    palette = load_theme(args.theme, args.theme_name)
    spec = LogoSpec(
        text=args.text,
        palette=palette,
        font=args.font,
        size=args.size,
        padding=args.padding,
        paint=args.paint,
        paint_params=params,
        background_role=args.background_role,
        paint_role=args.paint_role,
        base_role=args.base_role,
        transparent=args.transparent,
        supersample=args.supersample,
    )
    image = render_logo(spec)
    image.save(args.output, format="PNG")
    print(f"Wrote {args.output} ({image.width}x{image.height})")
    return 0


def _cmd_fonts() -> int:
    for name, path in bundled_fonts().items():
        print(f"{name}\t{path.name}")
    return 0


def _cmd_paints() -> int:
    for name, paint_set in PAINT_SETS.items():
        print(name)
        for f in param_fields(paint_set):
            unit = f.metadata.get("unit", "")
            extra = f" choices: {', '.join(f.metadata['choices'])}" if "choices" in f.metadata else ""
            print(f"  {_param_flag(name, f.name):<22} default {f.default}{unit}  {f.metadata.get('help', '')}{extra}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "render":
            return _cmd_render(parser, args)
        if args.command == "fonts":
            return _cmd_fonts()
        if args.command == "paints":
            return _cmd_paints()
        if args.command == "gui":
            from textlogoroator.ui import main as gui_main

            return gui_main(theme=args.theme)
    except (ThemeError, FontError, PaintError, RenderError) as exc:
        print(f"{PROG}: error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"{PROG}: error: {exc}", file=sys.stderr)
        return 1
    parser.error(f"Unknown command {args.command!r}")
    return 2  # unreachable; parser.error exits

