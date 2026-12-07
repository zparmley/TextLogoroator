from __future__ import annotations

import pytest
from PIL import Image

from textlogoroator.cli import main

from .conftest import BG


def test_render_writes_png(theme_file, tmp_path, capsys):
    out = tmp_path / "logo.png"
    code = main(["render", "Hi", "--theme", str(theme_file), "-o", str(out), "--size", "60", "--supersample", "2"])
    assert code == 0
    assert "Wrote" in capsys.readouterr().out
    with Image.open(out) as image:
        assert image.format == "PNG"
        assert image.getpixel((0, 0)) == BG


def test_render_paint_options(theme_file, tmp_path):
    out = tmp_path / "logo.png"
    argv = ["render", "Hi", "--theme", str(theme_file), "-o", str(out), "--size", "60", "--supersample", "1",
            "--paint", "lines", "--lines-angle", "-30", "--lines-width", "2", "--transparent"]
    assert main(argv) == 0
    with Image.open(out) as image:
        assert image.mode == "RGBA"


def test_render_dots_bool_and_choice(theme_file, tmp_path):
    out = tmp_path / "logo.png"
    argv = ["render", "Hi", "--theme", str(theme_file), "-o", str(out), "--size", "60", "--supersample", "1",
            "--dots-stagger", "--dots-placement", "clip"]
    assert main(argv) == 0


def test_options_for_other_paint_set_are_rejected(theme_file, tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["render", "Hi", "--theme", str(theme_file), "-o", str(tmp_path / "x.png"), "--lines-angle", "10"])
    assert exc.value.code == 2
    assert "--lines-angle has no effect with --paint dots" in capsys.readouterr().err


@pytest.mark.parametrize(
    "extra, message",
    [
        (["--paint-role", "highlight"], "no color 'highlight'"),
        (["--font", "No-Such-Font-xyz"], "not found"),
        (["--font", "Orbitron:Bold"], "no style 'Bold'"),
        (["--font", "/no/such.ttf"], "Font file not found"),
        (["--dots-spacing", "0"], "spacing must be >= 1"),
    ],
)
def test_errors_exit_1(theme_file, tmp_path, capsys, extra, message):
    code = main(["render", "Hi", "--theme", str(theme_file), "-o", str(tmp_path / "x.png"), *extra])
    assert code == 1
    assert message in capsys.readouterr().err


def test_missing_output_folder(theme_file, tmp_path, capsys):
    code = main(["render", "Hi", "--theme", str(theme_file), "-o", str(tmp_path / "no" / "x.png")])
    assert code == 1
    assert "Output folder does not exist" in capsys.readouterr().err


def test_list_commands(capsys):
    assert main(["fonts"]) == 0
    captured = capsys.readouterr()
    assert captured.out.splitlines() == ["Audiowide:Regular", "Orbitron:Regular", "Orbitron:Black"]
    assert "Default font: Audiowide:Regular" in captured.err
    assert main(["paints"]) == 0
    out = capsys.readouterr().out
    assert "--dots-spacing" in out and "--lines-angle" in out


def _spec_from_argv(argv):
    """Parse ``render_argv`` output back into the values the CLI would render."""
    from textlogoroator.cli import _paint_params, build_parser
    from textlogoroator.spec import PaintLayer

    parser = build_parser()
    args = parser.parse_args(argv[1:])
    return args, _paint_params(parser, args, PaintLayer())


def test_render_argv_omits_defaults(theme_file):
    from textlogoroator.cli import render_argv
    from textlogoroator.spec import LogoSpec
    from textlogoroator.themes import load_theme

    spec = LogoSpec(text="Hi", palette=load_theme(theme_file),
                    background_role="background", paint_role="accent")
    argv = render_argv(spec, theme_file, "out.png")
    assert argv == ["textlogoroator", "render", "--theme", str(theme_file), "-o", "out.png", "Hi"]


def test_render_argv_round_trip(theme_file):
    from textlogoroator.cli import render_argv
    from textlogoroator.paints import get_paint_set
    from textlogoroator.spec import LogoSpec
    from textlogoroator.themes import load_theme

    params = get_paint_set("dots").Params(spacing=9.5, stagger=True, placement="clip")
    spec = LogoSpec(text="-dash\nline", palette=load_theme(theme_file), font="Orbitron:Black",
                    size=120, padding=0, paint="dots", paint_params=params, background_role="surface",
                    paint_role="text", base_role="accent", transparent=True, supersample=3)
    argv = render_argv(spec, theme_file, "out.png", theme_name="sunset")
    args, parsed_params = _spec_from_argv(argv)
    assert args.text == "-dash\nline"
    assert parsed_params == params
    assert (args.font, args.size, args.padding, args.supersample) == ("Orbitron:Black", 120, 0, 3)
    assert (args.background_role, args.paint_role, args.base_role) == ("surface", "text", "accent")
    assert args.transparent and args.theme_name == "sunset"

    # A bool turned off against a True default would use --no-<flag>; check the False→default path too.
    off = render_argv(LogoSpec(text="x", palette=spec.palette, paint_params=get_paint_set("dots").Params()), theme_file, "o.png")
    assert not any(a.startswith("--dots") for a in off)


def test_render_multiple_layers_cli(theme_file, tmp_path):
    out = tmp_path / "layers.png"
    argv = [
        "render",
        "Hi",
        "--theme",
        str(theme_file),
        "-o",
        str(out),
        "--size",
        "60",
        "--supersample",
        "2",
        "--layer",
        "lines:role=text,angle=30,spacing=8",
        "--layer",
        "dots:role=accent,stagger=true,placement=clip",
    ]
    assert main(argv) == 0
    with Image.open(out) as image:
        assert image.format == "PNG"


def test_layer_rejects_mixing_with_single_paint_flags(theme_file, tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        main([
            "render",
            "Hi",
            "--theme",
            str(theme_file),
            "-o",
            str(tmp_path / "x.png"),
            "--layer",
            "dots",
            "--paint",
            "lines",
        ])
    assert exc.value.code == 2
    assert "Cannot combine --layer" in capsys.readouterr().err


@pytest.mark.parametrize(
    "bad_layer, message",
    [
        ("nope", "Unknown paint set"),
        ("dots:badopt=1", "Unknown option"),
        ("dots:spacing=abc", "expected number"),
        ("dots:stagger=maybe", "expected true/false"),
        ("dots:justkey", "must be key=value"),
    ],
)
def test_invalid_layer_spec_exits_1(theme_file, tmp_path, capsys, bad_layer, message):
    code = main(["render", "Hi", "--theme", str(theme_file), "-o", str(tmp_path / "x.png"), "--layer", bad_layer])
    assert code == 1
    assert message in capsys.readouterr().err


def test_render_argv_multi_layer_round_trip(theme_file):
    from textlogoroator.cli import parse_layer_spec, render_argv
    from textlogoroator.paints import get_paint_set
    from textlogoroator.spec import LogoSpec, PaintLayer
    from textlogoroator.themes import load_theme

    palette = load_theme(theme_file)
    layers = (
        PaintLayer(paint="lines", params=get_paint_set("lines").Params(angle=30.0), role="text"),
        PaintLayer(paint="dots", params=get_paint_set("dots").Params(stagger=True, radius=5.0), role="accent"),
        PaintLayer(paint="lines", role="surface", visible=False),
    )
    spec = LogoSpec(text="Hi", palette=palette, layers=layers)
    argv = render_argv(spec, theme_file, "out.png")
    assert argv.count("--layer") == 2  # hidden layer omitted
    layer_args = [argv[i + 1] for i, tok in enumerate(argv) if tok == "--layer"]
    parsed = tuple(parse_layer_spec(s) for s in layer_args)
    assert parsed[0] == layers[0]
    assert parsed[1] == PaintLayer(paint="dots", params=layers[1].params, role=None)  # default role omitted


def test_fonts_command_filters(capsys, fixture_fonts):
    assert main(["fonts", "orbitron"]) == 0
    assert capsys.readouterr().out.splitlines() == ["Orbitron:Regular", "Orbitron:Black"]
    assert main(["fonts", "--families"]) == 0
    assert capsys.readouterr().out.splitlines() == ["Audiowide", "Orbitron"]
    assert main(["fonts", "black", "--paths"]) == 0
    assert capsys.readouterr().out.strip() == f"Orbitron:Black\t{fixture_fonts / 'Orbitron-Black.ttf'}"
    assert main(["fonts", "zzz"]) == 1
    assert "No fonts match" in capsys.readouterr().err


def test_render_with_system_font_and_default(theme_file, tmp_path):
    from textlogoroator.cli import render_argv
    from textlogoroator.spec import LogoSpec
    from textlogoroator.themes import load_theme

    base = ["render", "Hi", "--theme", str(theme_file), "--size", "40", "--supersample", "1"]
    assert main([*base, "-o", str(tmp_path / "a.png"), "--font", "orbitron:black"]) == 0
    assert main([*base, "-o", str(tmp_path / "b.png")]) == 0  # default font
    with Image.open(tmp_path / "a.png") as a, Image.open(tmp_path / "b.png") as b:
        assert a.tobytes() != b.tobytes()
    # The default font (None) is omitted from commands; a chosen font is kept.
    palette = load_theme(theme_file)
    assert "--font" not in render_argv(LogoSpec(text="x", palette=palette), theme_file, "o.png")
    argv = render_argv(LogoSpec(text="x", palette=palette, font="Orbitron:Black"), theme_file, "o.png")
    assert argv[argv.index("--font") + 1] == "Orbitron:Black"
