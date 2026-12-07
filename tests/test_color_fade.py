from __future__ import annotations

import pytest
from PIL import Image

from textlogoroator.cli import format_layer_spec, main, parse_layer_spec, render_argv
from textlogoroator.paints import PAINT_SETS, PaintError
from textlogoroator.recipes import load_recipe
from textlogoroator.render import render_logo
from textlogoroator.spec import LogoSpec
from textlogoroator.themes import ThemeError, load_theme

from .conftest import ACCENT, TEXT


def _render(palette, text):
    layers = (parse_layer_spec(text),)
    return render_logo(LogoSpec(text="HHH", palette=palette, size=100, supersample=1, transparent=True, layers=layers))


def _column_color(image, x):
    """Color of a solid pixel in or just after column ``x``."""
    for col in range(x, x + 14):
        for y in range(image.height):
            *rgb, a = image.getpixel((col, y))
            if a == 255:
                return rgb
    raise AssertionError("no paint")


@pytest.mark.parametrize("paint", list(PAINT_SETS))
def test_color_fades_and_shape_is_unchanged(palette, paint):
    faded = _render(palette, f"{paint}:role=accent..text")
    assert faded.getchannel("A").tobytes() == _render(palette, f"{paint}:role=accent").getchannel("A").tobytes()
    left, _, right, _ = faded.getbbox()
    for x, share in ((left, 0.03), ((left + right) // 2, 0.52), (right - 18, 0.96)):
        expected = [a + (b - a) * share for a, b in zip(ACCENT, TEXT)]
        assert _column_color(faded, x) == pytest.approx(expected, abs=18)


def test_same_color_is_flat(palette):
    flat = _render(palette, "dots:role=accent")
    assert _render(palette, "dots:role=accent..accent").tobytes() == flat.tobytes()


def test_unknown_color(palette):
    with pytest.raises(ThemeError):
        _render(palette, "dots:role=accent..nope")


def test_layer_spec_round_trip(palette):
    layer = parse_layer_spec("dots:role=accent..text,gradient-angle=90,opacity=100..50")
    assert layer.role == "accent" and layer.gradient.to_role == "text" and layer.gradient.angle == 90
    assert parse_layer_spec(format_layer_spec(layer, palette)) == layer
    for bad in ("role=..text", "role=accent.."):
        with pytest.raises(PaintError, match="FROM..TO"):
            parse_layer_spec(f"dots:{bad}")


def test_cli_and_recipe(theme_file, tmp_path):
    out, path = tmp_path / "a.png", tmp_path / "a.recipe.json"
    layer = parse_layer_spec("dots:role=accent..text")
    spec = LogoSpec(text="Hi", palette=load_theme(theme_file), size=60, layers=(layer,))
    argv = render_argv(spec, theme_file, out)[1:]
    assert main([*argv[:-1], "--save-recipe", str(path), argv[-1]]) == 0
    with Image.open(out) as image:
        assert image.tobytes() == render_logo(spec).tobytes()
    assert load_recipe(path).layers == (layer,)
    assert main(["render", "--recipe", str(path), "--paint-role", "text", "--save-recipe", str(path)]) == 0
    assert load_recipe(path).layers[0].gradient is None
