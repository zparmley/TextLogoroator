"""Parts of an SVG shape: layers that fill only some parts, and layer fills."""

from __future__ import annotations

import dataclasses
import io
import json
import shlex
from pathlib import Path

import pytest
import resvg_py
from PIL import Image, ImageChops

from textlogoroator.cli import format_layer_spec, main, parse_layer_spec, render_argv
from textlogoroator.gradient import Gradient
from textlogoroator.paints import PaintError
from textlogoroator.recipes import Recipe, load_recipe, save_recipe
from textlogoroator.render import RenderError, area_mask, fade_box, letter_masks, render_logo, text_mask
from textlogoroator.shapes import Part, ShapeError, shape_mask, shape_outlines, shape_parts
from textlogoroator.spec import LogoSpec, PaintLayer
from textlogoroator.svg import render_svg

LAYERS = Path(__file__).parent / "fixtures" / "shapes" / "layers.svg"
ICON = Path(__file__).parent / "fixtures" / "shapes" / "icon.svg"


def _spec(palette, *layers: str | PaintLayer, **kw) -> LogoSpec:
    parsed = tuple(parse_layer_spec(x) if isinstance(x, str) else x for x in layers)
    return LogoSpec(**{"text": "", "shape": LAYERS, "palette": palette, "size": 100, "padding": 10, "layers": parsed, **kw})


def _svg(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "s.svg"
    path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50">{body}</svg>')
    return path


def test_inkscape_layers_are_parts():
    # The hidden layer and the named view are not parts.
    assert shape_parts(LAYERS) == [Part("Back", "group of 1"), Part("Front", "group of 2")]


def test_top_level_elements_are_parts(tmp_path):
    assert shape_parts(ICON) == [Part("1", "rect"), Part("2", "group of 1"), Part("3", "path")]
    # A group that holds everything is opened. Names: label, data-name, an id in any namespace, id;
    # repeated or numeric names are replaced by the number.
    path = _svg(
        tmp_path,
        '<title>t</title><g><g><g><rect id="box" width="5" height="5"/><circle data-name="Ring" r="5"/>'
        '<rect xmlns:serif="http://www.serif.com/" serif:id="Logo mark" width="5" height="5"/>'
        '<rect id="same" width="5" height="5"/><rect id="same" width="5" height="5"/><rect id="2" width="5" height="5"/>'
        "</g></g></g>",
    )
    names = [p.name for p in shape_parts(path)]
    assert names == ["box", "Ring", "Logo mark", "4", "5", "6"]


def test_part_masks(tmp_path):
    whole = shape_mask(LAYERS, 100)
    back, front = (shape_mask(LAYERS, 100, (name,)) for name in ("Back", "Front"))
    assert back.size == front.size == whole.size
    assert back.getbbox() == (0, 0, 120, 100)
    assert front.getbbox() == (125, 5, 180, 90)  # the circle, and the <use> of a path in <defs>
    assert ImageChops.lighter(back, front).tobytes() == whole.tobytes()
    assert shape_mask(LAYERS, 100, ("Back", "Front")).tobytes() == whole.tobytes()
    with pytest.raises(ShapeError, match="no part 'Side'; its parts are Back, Front"):
        shape_mask(LAYERS, 100, ("Side",))
    with pytest.raises(ShapeError, match="Part 1 of s.svg has nothing to draw"):
        shape_mask(_svg(tmp_path, '<g/><rect width="9" height="9"/>'), 20, ("1",))


def test_part_outlines():
    # SVG 2's href on <use> works (picosvg reads only xlink:href).
    assert len(shape_outlines(LAYERS, ("Front",)).paths) == 2
    assert len(shape_outlines(LAYERS).paths) == 3


def test_layer_fills_only_its_parts(palette):
    spec = _spec(palette, "dots:parts=Front,spacing=4,radius=1.5,placement=clip", supersample=1)
    image = render_logo(spec)
    front = area_mask(spec, ("Front",), 1).point(lambda p: 255 if p else 0)
    background = palette.get("background")
    painted = Image.new("L", image.size, 0)
    painted.putdata([255 if pixel != background else 0 for pixel in image.get_flattened_data()])
    assert painted.getbbox() is not None
    assert ImageChops.subtract(painted, front).getbbox() is None


def test_letters_and_gradient_box_follow_the_parts(palette):
    spec = _spec(palette, "dots")
    assert len(letter_masks(spec, 1, ("Front",))) == 2 and len(letter_masks(spec, 1, ("Back",))) == 1
    assert len(letter_masks(spec, 1)) == 3
    assert fade_box(spec, "text", ("Front",)) == (135, 15, 190, 100)
    assert fade_box(spec, "text") == text_mask(spec, 1)[0].getbbox()


def test_layer_fill(palette):
    layer = parse_layer_spec("lines:parts=Back,fill=surface,spacing=30,width=1")
    image = render_logo(_spec(palette, layer, supersample=1))
    assert image.getpixel((20, 60)) == palette.get("surface")  # in Back, between lines
    assert image.getpixel((160, 40)) == palette.get("background")  # in Front
    # A fill also works on text, and moves and fades with the layer.
    text = LogoSpec(text="I", palette=palette, size=80, padding=10, supersample=1,
                    layers=(parse_layer_spec("lines:fill=surface,opacity=50,offset_x=200"),))
    assert len(set(render_logo(text).get_flattened_data())) == 1  # moved out of the logo


def test_parts_need_a_shape(palette):
    with pytest.raises(RenderError, match="Only an SVG shape has parts"):
        render_logo(LogoSpec(text="A", palette=palette, layers=(parse_layer_spec("dots:parts=1"),)))
    with pytest.raises(RenderError, match="Only an SVG shape has parts"):
        area_mask(LogoSpec(text="A", palette=palette), ("1",))


def _assert_svg_matches_png(spec: LogoSpec) -> None:
    svg, size = render_svg(spec)
    png = render_logo(spec).convert("RGBA")
    drawn = Image.open(io.BytesIO(bytes(resvg_py.svg_to_bytes(svg_string=svg)))).convert("RGBA")
    blank = Image.new("RGBA", size, png.getpixel((0, 0)))

    def mean(image: Image.Image) -> float:
        return sum(sum(band.get_flattened_data()) for band in image.split()) / (4 * size[0] * size[1])

    assert mean(ImageChops.difference(png, drawn)) < 0.25 * mean(ImageChops.difference(png, blank))


@pytest.mark.parametrize("layers", [
    ("lines:parts=Back,clip=true,fill=surface", "dots:parts=Front,placement=clip"),
    ("lines:parts=Front,fill=text,role=accent..surface,gradient-span=letter,width=6,clip=true",),
    ("dots:parts=Front+Back,opacity=100..10,fill=surface,offset_x=4",),
])
def test_svg_matches_png(palette, layers):
    _assert_svg_matches_png(_spec(palette, *layers, supersample=8))


def test_svg_defines_each_clip_once(palette):
    svg, _ = render_svg(_spec(palette, "lines:parts=Back,clip=true", "lines:parts=Back,clip=true", "lines:clip=true"))
    assert svg.count("<clipPath id=") == 2


@pytest.mark.parametrize("names", [("Back",), ("a+b", "c,d", "e\\f"), ("1", "2", "3")])
def test_layer_spec_round_trip(palette, names):
    layer = PaintLayer(paint="dots", params=parse_layer_spec("dots").params, parts=names, fill_role="surface")
    text = format_layer_spec(layer, palette)
    assert parse_layer_spec(text) == layer
    assert "parts=" in text and "fill=surface" in text
    with pytest.raises(PaintError, match="parts"):
        parse_layer_spec("dots:parts=a++b")


def test_cli(palette, theme_file, tmp_path, capsys):
    assert main(["parts", str(LAYERS)]) == 0
    assert capsys.readouterr().out == "Back\tgroup of 1\nFront\tgroup of 2\n"
    assert main(["parts", str(tmp_path / "missing.svg")]) == 1

    out = tmp_path / "a.png"
    spec = _spec(palette, "dots:parts=Front,fill=surface")
    argv = render_argv(spec, theme_file, out)
    assert "--layer" in argv  # only --layer can give parts or a fill
    assert main(shlex.split(shlex.join(argv))[1:]) == 0
    with Image.open(out) as image:
        assert image.tobytes() == render_logo(dataclasses.replace(spec, palette=spec.palette)).tobytes()


def test_recipe_round_trip(palette, theme_file, tmp_path):
    spec = _spec(palette, "dots:parts=Front+Back,fill=surface", "lines")
    path = save_recipe(Recipe.from_spec(spec, theme_file, tmp_path / "a.png"), tmp_path / "r.recipe.json")
    data = json.loads(path.read_text())
    assert data["layers"][0]["parts"] == ["Front", "Back"] and data["layers"][0]["fill_role"] == "surface"
    assert "parts" not in data["layers"][1] and "fill_role" not in data["layers"][1]
    assert load_recipe(path).to_spec().layers == spec.layers


def test_gui_keeps_parts_and_fill():
    from textlogoroator.ui.main_window import _LayerState

    layer = PaintLayer(parts=("Front",), fill_role="surface", gradient=Gradient(to_role="text"))
    state = _LayerState.from_paint_layer(layer, "accent")
    assert state.to_paint_layer().parts == ("Front",) and state.clone().fill_role == "surface"
