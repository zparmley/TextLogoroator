from __future__ import annotations

import dataclasses
import shutil

import pytest
from PIL import Image, ImageChops, ImageDraw

from textlogoroator.cli import build_parser, format_layer_spec, main, parse_layer_spec, render_argv
from textlogoroator.fonts import FontError
from textlogoroator.paints import PaintError, get_paint_set, validate_params
from textlogoroator.recipes import Recipe, RecipeError, load_recipe, save_recipe
from textlogoroator.render import render_logo
from textlogoroator.spec import LogoSpec, PaintLayer
from textlogoroator.themes import PaintColors, load_theme

MARKS = ["crosses", "hashes", "stars", "glyphs"]


def _stamp(name: str, **kw) -> Image.Image:
    paint_set = get_paint_set(name)
    return paint_set.stamp(paint_set.Params(**kw))


def _arms(stamp: Image.Image, radius: float) -> int:
    """Number of separate runs of ink on a circle around the center."""
    import math

    c = (stamp.width - 1) / 2
    ring = [
        stamp.getpixel((round(c + radius * math.cos(a)), round(c - radius * math.sin(a)))) > 0
        for a in (math.radians(d / 2) for d in range(720))
    ]
    return sum(ring[i] and not ring[i - 1] for i in range(len(ring)))


@pytest.mark.parametrize("legs", [1, 2, 3, 4, 6])
def test_crosses_legs(legs):
    assert _arms(_stamp("crosses", size=100, width=6, legs=legs), 40) == 2 * legs


def test_two_legs_make_an_x():
    stamp = _stamp("crosses", size=100, width=6)
    c = stamp.width // 2
    assert stamp.getpixel((c + 25, c - 25)) and not stamp.getpixel((c, c - 25))
    plus = _stamp("crosses", size=100, width=6, rotation=45)
    assert plus.getpixel((c, c - 25)) and not plus.getpixel((c + 25, c - 25))


def test_hash_has_four_strokes_and_a_hole():
    stamp = _stamp("hashes", size=100, width=6, gap=40, slant=0)
    c = stamp.width // 2
    assert not stamp.getpixel((c, c))
    for x, y in ((20, 0), (-20, 0), (0, 20), (0, -20)):
        assert stamp.getpixel((c + x, c + y))
    assert _arms(stamp, 48) == 8


@pytest.mark.parametrize("points", [3, 5, 8])
def test_star_points(points):
    assert _arms(_stamp("stars", size=100, points=points), 42) == points


@pytest.mark.parametrize("name, kw", [
    ("crosses", {"size": 60, "width": 20, "cap": "pointed", "rotation": 20}),
    ("hashes", {"size": 60, "width": 20, "gap": 50, "cap": "square", "slant": 60}),
    ("stars", {"size": 60}),
])
def test_stamp_is_not_cut_off(name, kw):
    stamp = _stamp(name, **kw)
    left, top, right, bottom = stamp.getbbox()
    assert left > 0 and top > 0 and right < stamp.width and bottom < stamp.height


@pytest.mark.parametrize("name", MARKS)
def test_placement(name):
    """center: only marks whose center is inside the mask; clip: every mark, cut by the renderer."""
    mask = Image.new("L", (200, 100), 0)
    ImageDraw.Draw(mask).rectangle((90, 40, 110, 60), fill=255)  # holds only the center grid point
    paint_set = get_paint_set(name)
    colors = PaintColors(background=(0, 0, 0), paint=(255, 0, 0), base=None)
    params = paint_set.Params(spacing=40, size=10)
    left, top, right, bottom = paint_set.paint(mask.size, mask, colors, params).getchannel("A").getbbox()
    assert left >= 88 and right <= 113 and top >= 38 and bottom <= 63
    assert (left + right) / 2 == pytest.approx(100, abs=1.5) and (top + bottom) / 2 == pytest.approx(50, abs=1.5)
    clip = dataclasses.replace(params, placement="clip")
    assert paint_set.needs_clip(clip) and not paint_set.needs_clip(params)
    assert paint_set.paint(mask.size, mask, colors, clip).getchannel("A").getbbox()[0] < 60


def _render(palette, layer, font="Orbitron:Black"):
    return render_logo(LogoSpec(text="HO", palette=palette, font=font, size=80, supersample=2, layers=(layer,)))


def _glyphs(**kw) -> PaintLayer:
    return PaintLayer("glyphs", get_paint_set("glyphs").Params(**kw))


def test_glyph_font_cascades_or_is_separate(palette):
    inherited = _render(palette, _glyphs(char="w"))
    assert inherited.tobytes() == _render(palette, _glyphs(char="w", font="Orbitron:Black")).tobytes()
    other = _render(palette, _glyphs(char="w", font="Audiowide"))
    assert ImageChops.difference(inherited, other).getbbox() is not None
    with pytest.raises(FontError):
        _render(palette, _glyphs(font="Nope"))


def test_glyph_char_must_not_be_empty(tmp_path, palette):
    glyphs = get_paint_set("glyphs")
    with pytest.raises(PaintError, match="must not be empty"):
        validate_params(glyphs, glyphs.Params(char=" "))
    recipe = Recipe(text="x", palette=palette, layers=(_glyphs(char=""),))
    with pytest.raises(RecipeError, match="must not be empty"):
        save_recipe(recipe, tmp_path / "r.recipe.json")


@pytest.mark.parametrize("char", [",", "\\", "=", ":", "a,b", "-", "--x", "é"])
def test_awkward_chars_survive_cli(theme_file, char):
    palette = load_theme(theme_file)
    layer = _glyphs(char=char, font="Orbitron:Black")
    assert parse_layer_spec(format_layer_spec(layer, palette)).params == layer.params
    argv = render_argv(LogoSpec(text="x", palette=palette, layers=(layer,)), theme_file, "o.png")
    args = build_parser().parse_args(argv[1:])
    assert args.param__glyphs__char == char


def test_recipe_glyph_font_file_is_relative(theme_file, tmp_path, fixture_fonts, palette):
    folder = tmp_path / "a"
    folder.mkdir()
    font = next(fixture_fonts.rglob("Audiowide*.ttf"))
    shutil.copy(font, folder / "g.ttf")
    shutil.copy(theme_file, folder / "t.json")
    layer = _glyphs(char="w", font=str(folder / "g.ttf"))
    path = save_recipe(Recipe(text="x", theme_path=folder / "t.json", layers=(layer,)), folder / "r.recipe.json")
    assert '"font_file": "g.ttf"' in path.read_text()
    moved = tmp_path / "b"
    folder.rename(moved)
    assert load_recipe(moved / "r.recipe.json").layers[0].params.font == str(moved / "g.ttf")


@pytest.mark.parametrize("name", MARKS)
def test_cli_renders(theme_file, tmp_path, name):
    out = tmp_path / "o.png"
    assert main(["render", "Hi", "--theme", str(theme_file), "-o", str(out), "--size", "60",
                 "--paint", name, f"--{name}-rotation", "15", f"--{name}-stagger"]) == 0
    assert out.exists()
    with pytest.raises(SystemExit):
        main(["render", "--help"])
