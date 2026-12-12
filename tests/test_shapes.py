from __future__ import annotations

import dataclasses
import shlex
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageDraw

from textlogoroator.cli import main, parse_layer_spec, render_argv
from textlogoroator.gradient import Gradient
from textlogoroator.recipes import Recipe, load_recipe, save_recipe
from textlogoroator.render import RenderError, fade_box, letter_masks, render_logo, text_mask
from textlogoroator.shapes import ShapeError, pieces, shape_mask
from textlogoroator.spec import LogoSpec
from textlogoroator.svg import render_svg

ICON = Path(__file__).parent / "fixtures" / "shapes" / "icon.svg"


def _spec(palette, **kw) -> LogoSpec:
    return LogoSpec(**{"text": "", "shape": ICON, "palette": palette, "size": 100, "padding": 10, **kw})


def test_mask_size_and_position(palette):
    mask, out = text_mask(_spec(palette, supersample=3))
    assert out == (220, 120) and mask.size == (660, 360)
    # The 100 px high viewBox fills the height inside the padding; the square starts 10 units in.
    left, top, right, bottom = mask.getbbox()
    assert (left, top, bottom) == pytest.approx((60, 54, 324), abs=1)  # ring stroke: 8; line: 98
    assert mask.getpixel((150, 150)) == 255  # inside the square
    assert mask.getpixel((450, 180)) == 0  # inside the ring


def test_colors_do_not_matter(palette, tmp_path):
    gray = tmp_path / "gray.svg"
    gray.write_text(ICON.read_text().replace("#c03", "#fff").replace("#06c", "#000"))
    assert text_mask(_spec(palette, shape=gray))[0].tobytes() == text_mask(_spec(palette))[0].tobytes()


def test_pieces_are_letters(palette):
    letters = letter_masks(_spec(palette, supersample=2))
    # The square, then the ring with the line that crosses it.
    assert len(letters) == 2
    assert letters[0].offset[0] < letters[1].offset[0]
    union = Image.new("L", text_mask(_spec(palette, supersample=2))[0].size)
    for mask, offset in letters:
        placed = Image.new("L", union.size)
        placed.paste(mask, offset)
        union = ImageChops.lighter(union, placed)
    assert union.tobytes() == text_mask(_spec(palette, supersample=2))[0].tobytes()
    assert fade_box(_spec(palette), "letter") is not None


def test_pieces_touching_at_a_corner():
    mask = Image.new("L", (20, 10))
    draw = ImageDraw.Draw(mask)
    draw.rectangle((0, 0, 3, 3), fill=255)
    draw.rectangle((4, 4, 6, 6), fill=200)  # touches the first at a corner
    draw.rectangle((10, 0, 12, 9), fill=255)
    found = pieces(mask)
    assert [offset for _, offset in found] == [(0, 0), (10, 0)]
    assert found[0][0].size == (7, 7) and found[0][0].getpixel((5, 5)) == 200


@pytest.mark.parametrize("layer", ["dots", "lines", "lines-stretch:span=letter", "stars:placement=clip"])
def test_render(palette, layer):
    image = render_logo(_spec(palette, base_role="surface", layers=(parse_layer_spec(layer),)))
    assert image.size == (220, 120)
    assert image.getpixel((5, 5)) == palette.get("background")
    assert len(set(image.get_flattened_data())) > 2


def test_per_letter_gradient(palette):
    layer = dataclasses.replace(parse_layer_spec("dots"), gradient=Gradient(span="letter", to_role="text"))
    render_logo(_spec(palette, layers=(layer,)))


def test_bad_files(palette, tmp_path):
    bad = tmp_path / "bad.svg"
    for content, message in (("<svg", "not a readable SVG"), ('<svg xmlns="http://www.w3.org/2000/svg" width="5" height="5"/>', "nothing to draw")):
        bad.write_text(content)
        with pytest.raises(ShapeError, match=message):
            shape_mask(bad, 50)
        with pytest.raises(RenderError, match=message):
            render_logo(_spec(palette, shape=bad))
    with pytest.raises(RenderError, match="Cannot read"):
        render_logo(_spec(palette, shape=tmp_path / "missing.svg"))


def test_file_changes_are_seen(palette, tmp_path):
    shape = tmp_path / "s.svg"
    shape.write_text(ICON.read_text())
    before = text_mask(_spec(palette, shape=shape))[0].tobytes()
    shape.write_text(ICON.read_text().replace('width="80"', 'width="40"'))
    assert text_mask(_spec(palette, shape=shape))[0].tobytes() != before


def test_svg_export(palette):
    svg, _ = render_svg(_spec(palette, layers=(parse_layer_spec("dots"),)))  # no clip, no fill
    assert "<circle" in svg
    with pytest.raises(RenderError, match="SVG shape"):
        render_svg(_spec(palette, layers=(parse_layer_spec("lines"),)))


def test_cli_recipe_round_trip(palette, theme_file, tmp_path):
    out = tmp_path / "a.png"
    assert main(["render", "--shape", str(ICON), "--theme", str(theme_file), "-o", str(out), "--size", "60"]) == 0
    with Image.open(out) as image:
        assert image.size[1] == 60 + 2 * 40

    spec = _spec(palette)
    argv = render_argv(spec, theme_file, out)
    assert argv[-2:] == ["--shape", str(ICON)]
    recipe_path = save_recipe(Recipe.from_spec(spec, theme_file, out), tmp_path / "r.recipe.json")
    assert '"shape": ' in recipe_path.read_text()
    assert load_recipe(recipe_path).to_spec().shape == ICON

    # Text replaces the recipe's shape; text and --shape together are an error.
    assert main(["render", "--recipe", str(recipe_path), "Hi", "-o", str(tmp_path / "b.png")]) == 0
    with Image.open(tmp_path / "b.png") as image:
        assert image.size != (220, 120)
    with pytest.raises(SystemExit):
        main(["render", "Hi", "--shape", str(ICON), "--theme", str(theme_file), "-o", str(out)])
