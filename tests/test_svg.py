from __future__ import annotations

import dataclasses
import io
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import resvg_py
from PIL import Image, ImageChops, ImageStat

from textlogoroator.cli import main, parse_layer_spec
from textlogoroator.fonts import FontError
from textlogoroator.gradient import Gradient
from textlogoroator.outlines import text_path
from textlogoroator.paints import PAINT_SETS, PaintError
from textlogoroator.recipes import Recipe, load_recipe, save_recipe
from textlogoroator.render import RenderError, render_logo
from textlogoroator.spec import LogoSpec, PaintLayer
from textlogoroator.svg import render_svg

NS = "{http://www.w3.org/2000/svg}"
ICON = Path(__file__).parent / "fixtures" / "shapes" / "icon.svg"


def _spec(palette, *layers: str | PaintLayer, **kw) -> LogoSpec:
    parsed = tuple(parse_layer_spec(x) if isinstance(x, str) else x for x in layers)
    return LogoSpec(**{"text": "Rg\n&o", "palette": palette, "size": 100, "padding": 20, "supersample": 8, "layers": parsed, **kw})


def _image(svg: str) -> Image.Image:
    return Image.open(io.BytesIO(bytes(resvg_py.svg_to_bytes(svg_string=svg)))).convert("RGBA")


def _mean(image: Image.Image) -> float:
    return sum(ImageStat.Stat(image).mean) / len(image.getbands())


def _assert_matches_png(spec: LogoSpec) -> None:
    svg, size = render_svg(spec)
    png, drawn = render_logo(spec).convert("RGBA"), _image(svg)
    assert png.size == drawn.size == size
    blank = Image.new("RGBA", size, png.getpixel((0, 0)))
    painted = _mean(ImageChops.difference(png, blank))
    assert painted > 0
    # Edges differ a little, less with more supersampling; a pattern in the wrong place or color differs much more.
    assert _mean(ImageChops.difference(png, drawn)) < 0.25 * painted


@pytest.mark.parametrize("layer", [
    *PAINT_SETS,
    *(f"{name}:opacity=50,offset_x=6,offset_y=-4" for name in PAINT_SETS),
    "dots:placement=clip,radius=2..6", "stars:placement=clip,rotation=0..90", "dots:spacing=8..20",
    "glyphs:char=Ab,rotation=30,spacing=34", "crosses:cap=round,width=3", "hashes:size=4..14",
    "lines:width=1..7", "lines:cap=round,width=5,clip=true", "lines-stretch:span=letter,overhang=4",
    "lines-stretch:spacing=8..20,cap=pointed",
])
def test_svg_matches_png(palette, layer):
    _assert_matches_png(_spec(palette, layer))


@pytest.mark.parametrize("font", ["Audiowide", "Orbitron:Black"])
def test_letters_match_png(palette, font):
    _assert_matches_png(_spec(palette, font=font, base_role="text", text="AVATé\nTo go"))


@pytest.mark.parametrize("change", [{"to_role": "text"}, {"to": {"opacity": 0.0}}])
@pytest.mark.parametrize("place", [
    {}, {"angle": 35.0, "start": 20.0, "end": 70.0, "mid": 25.0},
    {"shape": "radial-out", "center_x": 20.0}, {"shape": "radial-in", "start": 10.0, "mid": 70.0},
])
def test_fades_match_png(palette, change, place):
    layer = dataclasses.replace(parse_layer_spec("lines:width=8"), gradient=Gradient(**change, **place))
    _assert_matches_png(_spec(palette, layer))


def test_per_letter_sizes(palette):
    sizes = dataclasses.replace(parse_layer_spec("dots"), gradient=Gradient(span="letter", to={"radius": 1.0}))
    _assert_matches_png(_spec(palette, sizes))


@pytest.mark.parametrize("change", [
    {"to_role": "text"}, {"to": {"opacity": 0.0}}, {"to_role": "text", "to": {"opacity": 20.0, "width": 2.0}},
])
@pytest.mark.parametrize("layer", ["lines:width=8", "lines:width=8,clip=true,offset_x=5", "dots:spacing=8"])
@pytest.mark.parametrize("place", [{"angle": 90.0, "mid": 30.0}, {"shape": "radial-in", "center_x": 30.0}])
def test_per_letter_fades_match_png(palette, change, layer, place):
    faded = dataclasses.replace(parse_layer_spec(layer), gradient=Gradient(span="letter", **change, **place))
    if "width" in faded.gradient.to and not layer.startswith("lines"):
        faded = dataclasses.replace(faded, gradient=Gradient(span="letter", to_role="text"))
    _assert_matches_png(_spec(palette, faded))


def test_per_letter_structure(palette):
    layer = dataclasses.replace(parse_layer_spec("dots"), gradient=Gradient(span="letter", to_role="text"))
    svg, _ = render_svg(_spec(palette, layer, layer))
    root = ET.fromstring(svg.encode())
    # The shapes are saved once for each layer, and used once for each letter, each with its own fade.
    assert len(root.findall(f"{NS}defs/{NS}g")) == 2
    assert len(root.findall(f"{NS}defs/{NS}clipPath")) == 4  # the regions are shared by the layers
    uses = root.findall(f"{NS}g/{NS}use")
    assert len(uses) == 8 and len({u.get("fill") for u in uses}) == 8
    assert {u.get("{http://www.w3.org/1999/xlink}href") for u in uses} == {"#shapes1", "#shapes2"}


@pytest.mark.parametrize("layer", [
    "lines:width=6", "dots:placement=clip", "lines-stretch:span=letter,clip=true",
])
@pytest.mark.parametrize("fill", [None, "text"])
def test_shape_matches_png(palette, layer, fill):
    spec = _spec(palette, layer, text="", shape=ICON, base_role=fill)
    _assert_matches_png(spec)


def test_shape_per_letter_fade_matches_png(palette):
    layer = dataclasses.replace(parse_layer_spec("lines:width=8"), gradient=Gradient(span="letter", to_role="text"))
    _assert_matches_png(_spec(palette, layer, text="", shape=ICON, base_role="text"))


def test_shape_without_outlines(palette, tmp_path):
    shape = tmp_path / "words.svg"
    shape.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50">'
        '<rect width="40" height="40"/><text x="50" y="40" font-size="30">Hi</text></svg>'
    )
    render_svg(_spec(palette, "dots", text="", shape=shape))  # outlines are only needed to clip or fill
    with pytest.raises(RenderError, match="convert the text to outlines.*Save a PNG"):
        render_svg(_spec(palette, "lines", text="", shape=shape))


def test_background_and_structure(palette):
    svg, (w, h) = render_svg(_spec(palette, "dots", "lines", text='<"A&\x07'))
    root = ET.fromstring(svg.encode())
    assert root.get("viewBox") == f"0 0 {w} {h}" and root.get("aria-label") == '<"A& '
    assert ET.fromstring(render_svg(_spec(palette, "dots", text="", shape=ICON))[0]).get("aria-label") == "icon"
    assert [g.get("id") for g in root.findall(f"{NS}g")] == ["layer1", "layer2"]
    assert _image(svg).getpixel((0, 0)) == (*palette.get("background"), 255)
    svg, _ = render_svg(_spec(palette, "dots", transparent=True))
    assert _image(svg).getpixel((0, 0))[3] == 0


def test_outline_errors(tmp_path, palette, monkeypatch):
    with pytest.raises(PaintError):
        render_svg(_spec(palette, "glyphs:char= "))
    from textlogoroator import outlines

    def broken(*args, **kw):
        raise outlines.TTLibError("no outlines")

    monkeypatch.setattr(outlines, "TTFont", broken)
    outlines._load.cache_clear()
    with pytest.raises(FontError, match="SVG"):
        text_path("Audiowide", 20, "A", 0, 0, str)


def test_cli_and_recipe(theme_file, tmp_path, palette):
    out = tmp_path / "logo.SVG"
    assert main(["render", "Hi", "--theme", str(theme_file), "-o", str(out), "--size", "60"]) == 0
    assert ET.parse(out).getroot().tag == f"{NS}svg"
    spec = _spec(palette, "dots")
    path = save_recipe(Recipe.from_spec(spec, theme_file, tmp_path / "r.svg"), tmp_path / "r.recipe.json")
    assert load_recipe(path).output == tmp_path / "r.svg"
    assert main(["render", "--recipe", str(path)]) == 0
    assert (tmp_path / "r.svg").read_text().startswith("<?xml")


@pytest.mark.parametrize("supersample", [1, 3])
def test_shape_outlines_in_place(palette, supersample):
    hidden = dataclasses.replace(parse_layer_spec("dots"), visible=False)
    spec = _spec(palette, hidden, text="", shape=ICON, base_role="text", transparent=True, supersample=supersample)
    svg, _ = render_svg(spec)
    png, drawn = render_logo(spec).getchannel("A"), _image(svg).getchannel("A")
    assert _mean(ImageChops.difference(png, drawn)) < 0.02 * _mean(png)
