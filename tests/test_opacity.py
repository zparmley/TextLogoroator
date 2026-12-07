from __future__ import annotations

import json

import pytest
from PIL import Image

from textlogoroator.cli import format_layer_spec, main, parse_layer_spec, render_argv
from textlogoroator.paints import PAINT_SETS
from textlogoroator.recipes import RecipeError, load_recipe
from textlogoroator.render import RenderError, render_logo
from textlogoroator.spec import LogoSpec, PaintLayer
from textlogoroator.themes import load_theme


def _render(palette, transparent=True, **kw):
    layers = (PaintLayer(**kw),)
    return render_logo(LogoSpec(text="Hi", palette=palette, size=60, supersample=1, transparent=transparent, layers=layers))


@pytest.mark.parametrize("paint", list(PAINT_SETS))
def test_opacity_scales_alpha(palette, paint):
    full = _render(palette, paint=paint).getchannel("A")
    half = _render(palette, paint=paint, opacity=50).getchannel("A")
    assert full.getbbox() is not None
    assert half.tobytes() == full.point(lambda a: round(a * 0.5)).tobytes()
    assert _render(palette, paint=paint, opacity=0).getchannel("A").getbbox() is None


def test_opacity_blends_with_background(palette):
    colors = palette.colors
    expected = tuple((a + b) / 2 for a, b in zip(colors["background"], colors["accent"]))
    counts = _render(palette, transparent=False, paint="dots", opacity=50).getcolors(100_000)
    painted = [c for _, c in counts if c != colors["background"]]
    assert any(all(abs(x - y) <= 1 for x, y in zip(c, expected)) for c in painted)


@pytest.mark.parametrize("value", [-1, 101, float("nan")])
def test_opacity_range(palette, value):
    with pytest.raises(RenderError, match="opacity"):
        _render(palette, opacity=value)


def test_cli_and_recipe(theme_file, tmp_path):
    palette = load_theme(theme_file)
    layer = parse_layer_spec("dots:opacity=0")
    assert layer.opacity == 0
    assert parse_layer_spec(format_layer_spec(layer, palette)).opacity == 0
    assert format_layer_spec(PaintLayer(), palette) == "dots"

    out, path = tmp_path / "a.png", tmp_path / "a.recipe.json"
    spec = LogoSpec(text="Hi", palette=palette, size=60, layers=(PaintLayer(opacity=40),))
    argv = render_argv(spec, theme_file, out)[1:]
    assert main([*argv[:-1], "--save-recipe", str(path), argv[-1]]) == 0
    with Image.open(out) as image:
        assert image.tobytes() == render_logo(spec).tobytes()
    assert load_recipe(path).layers[0].opacity == 40
    assert main(["render", "--recipe", str(path), "--opacity", "101"]) == 1

    data = json.loads(path.read_text())
    data["layers"][0]["opacity"] = 150
    path.write_text(json.dumps(data))
    with pytest.raises(RecipeError, match="opacity"):
        load_recipe(path)
    del data["layers"][0]["opacity"]
    path.write_text(json.dumps(data))
    assert load_recipe(path).layers[0].opacity == 100
