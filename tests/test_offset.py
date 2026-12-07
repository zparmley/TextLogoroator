from __future__ import annotations

import json

import pytest
from PIL import ImageChops

from textlogoroator.cli import format_layer_spec, main, parse_layer_spec, render_argv
from textlogoroator.paints import PAINT_SETS, PaintError
from textlogoroator.recipes import load_recipe
from textlogoroator.render import RenderError, render_logo
from textlogoroator.spec import LogoSpec, PaintLayer
from textlogoroator.themes import load_theme


def _render(palette, *layers):
    return render_logo(
        LogoSpec(text="Hi", palette=palette, size=60, padding=30, supersample=2, transparent=True, layers=layers)
    )


@pytest.mark.parametrize("paint", list(PAINT_SETS))
def test_offset_moves_whole_layer(palette, paint):
    plain = _render(palette, PaintLayer(paint=paint)).getchannel("A")
    moved = _render(palette, PaintLayer(paint=paint, offset_x=7, offset_y=-5)).getchannel("A")
    w, h = plain.size
    a, b = plain.crop((0, 5, w - 7, h)), moved.crop((7, 0, w, h - 5))
    assert a.getbbox() is not None
    # The LANCZOS filter is the same at every pixel, so the images match away from the edges.
    diff = ImageChops.difference(a, b).crop((4, 4, a.width - 4, a.height - 4))
    assert diff.getextrema()[1] <= 1


def test_offset_out_of_canvas_and_not_finite(palette):
    gone = _render(palette, PaintLayer(offset_x=-9999, offset_y=9999))
    assert gone.getchannel("A").getbbox() is None
    with pytest.raises(RenderError):
        _render(palette, PaintLayer(offset_x=float("nan")))


def test_layer_spec_round_trip(palette):
    layer = parse_layer_spec("lines:role=text,offset-x=-4,offset_y=6.5,angle=30")
    assert (layer.offset_x, layer.offset_y) == (-4, 6.5)
    assert parse_layer_spec(format_layer_spec(layer, palette)).offset_y == 6.5
    with pytest.raises(PaintError):
        parse_layer_spec("lines:offset_x=far")


def test_cli_single_layer_and_recipe(theme_file, tmp_path):
    out, recipe = tmp_path / "a.png", tmp_path / "a.recipe.json"
    spec = LogoSpec(text="Hi", palette=load_theme(theme_file), size=60, layers=(PaintLayer(offset_x=-3, offset_y=4),))
    argv = render_argv(spec, theme_file, out)[1:]
    assert argv[argv.index("--offset-x") + 1] == "-3"
    assert main([*argv[:-1], "--save-recipe", str(recipe), argv[-1]]) == 0
    [layer] = load_recipe(recipe).layers
    assert (layer.offset_x, layer.offset_y) == (-3, 4)

    assert main(["render", "--recipe", str(recipe), "--offset-y", "9", "--save-recipe", str(recipe)]) == 0
    [layer] = load_recipe(recipe).layers
    assert (layer.offset_x, layer.offset_y) == (-3, 9)

    # Recipes saved before offsets existed still load.
    data = json.loads(recipe.read_text())
    del data["layers"][0]["offset_x"], data["layers"][0]["offset_y"]
    recipe.write_text(json.dumps(data))
    assert load_recipe(recipe).layers[0].offset_x == 0
