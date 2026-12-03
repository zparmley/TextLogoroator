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
    assert "Orbitron-Black" in capsys.readouterr().out
    assert main(["paints"]) == 0
    out = capsys.readouterr().out
    assert "--dots-spacing" in out and "--lines-angle" in out


def _spec_from_argv(argv):
    """Parse ``render_argv`` output back into the values the CLI would render."""
    from textlogoroator.cli import _paint_params, build_parser

    parser = build_parser()
    args = parser.parse_args(argv[1:])
    return args, _paint_params(parser, args)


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
    spec = LogoSpec(text="-dash\nline", palette=load_theme(theme_file), font="Audiowide-Regular",
                    size=120, padding=0, paint="dots", paint_params=params, background_role="surface",
                    paint_role="text", base_role="accent", transparent=True, supersample=3)
    argv = render_argv(spec, theme_file, "out.png", theme_name="sunset")
    args, parsed_params = _spec_from_argv(argv)
    assert args.text == "-dash\nline"
    assert parsed_params == params
    assert (args.font, args.size, args.padding, args.supersample) == ("Audiowide-Regular", 120, 0, 3)
    assert (args.background_role, args.paint_role, args.base_role) == ("surface", "text", "accent")
    assert args.transparent and args.theme_name == "sunset"

    # A bool turned off against a True default would use --no-<flag>; check the False→default path too.
    off = render_argv(LogoSpec(text="x", palette=spec.palette, paint_params=get_paint_set("dots").Params()), theme_file, "o.png")
    assert not any(a.startswith("--dots") for a in off)
