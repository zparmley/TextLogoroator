from __future__ import annotations

import dataclasses

import pytest
from PIL import Image

from textlogoroator.cli import format_layer_spec, main, parse_layer_spec, render_argv
from textlogoroator.gradient import Gradient, GradientField, LetterField
from textlogoroator.paints import PAINT_SETS, LetterMask, PaintError, get_paint_set
from textlogoroator.recipes import Recipe, RecipeError, load_recipe, recipe_from_dict, recipe_to_dict, save_recipe
from textlogoroator.render import render_logo
from textlogoroator.spec import LogoSpec, PaintLayer
from textlogoroator.themes import load_theme

SPEC = "dots:radius=2..6,opacity=90..20,gradient-angle=90,gradient-start=10,gradient-end=80,gradient-mid=40"


def _alpha(palette, layer: PaintLayer | str) -> Image.Image:
    layer = parse_layer_spec(layer) if isinstance(layer, str) else layer
    spec = LogoSpec(text="HH", palette=palette, size=100, padding=20, supersample=2, transparent=True, layers=(layer,))
    return render_logo(spec).getchannel("A")


def _halves(image: Image.Image) -> tuple[float, float, float, float]:
    """Total ink in the left, right, top and bottom halves."""
    w, h = image.size
    boxes = ((0, 0, w // 2, h), (w // 2, 0, w, h), (0, 0, w, h // 2), (0, h // 2, w, h))
    return tuple(sum(i * n for i, n in enumerate(image.crop(b).histogram())) for b in boxes)


def test_position():
    g = Gradient(start=20, end=60, mid=25)
    assert [g.position(f) for f in (0, 0.2, 0.6, 1)] == [0, 0, 1, 1]
    assert g.position(0.3) == pytest.approx(0.5)  # 25 % of the way from 20 to 60
    assert Gradient().position(0.3) == pytest.approx(0.3)


@pytest.mark.parametrize("angle, first, last", [
    (0, (100, 75), (300, 75)), (180, (300, 75), (100, 75)), (90, (200, 100), (200, 50)), (-90, (200, 50), (200, 100)),
])
def test_field_spans_the_text_box(angle, first, last):
    field = GradientField(Gradient(angle=angle), (100, 50, 300, 100))
    assert field.at(*first) == pytest.approx(0) and field.at(*last) == pytest.approx(1)
    assert field.at(200, 75) == pytest.approx(0.5)


@pytest.mark.parametrize("angle", [0, 37, 90, 200, -45])
def test_alpha_mask_matches_field(angle):
    field = GradientField(Gradient(angle=angle, mid=30), (20, 10, 180, 90))
    mask = field.alpha((200, 100), 100, 20)
    for x, y in ((0, 0), (199, 0), (0, 99), (199, 99), (100, 50), (40, 70)):
        expected = (100 - 80 * field.at(x + 0.5, y + 0.5)) * 2.55
        assert mask.getpixel((x, y)) == pytest.approx(expected, abs=4)


@pytest.mark.parametrize("paint", list(PAINT_SETS))
def test_opacity_fade_on_every_paint_set(palette, paint):
    left, right, *_ = _halves(_alpha(palette, f"{paint}:opacity=100..0"))
    assert left > 2 * right > 0


@pytest.mark.parametrize("paint", ["dots", "crosses", "hashes", "stars", "glyphs"])
def test_size_fade(palette, paint):
    name = "radius" if paint == "dots" else "size"
    left, right, *_ = _halves(_alpha(palette, f"{paint}:{name}=8..0"))
    assert left > 2 * right > 0
    *_, top, bottom = _halves(_alpha(palette, f"{paint}:{name}=8..0,gradient-angle=90"))
    assert bottom > 2 * top > 0
    assert _alpha(palette, f"{paint}:{name}=0").getbbox() is None


def test_flat_gradient_matches_no_gradient(palette):
    for plain, ramp in (("dots:radius=5", "dots:radius=5..5"), ("crosses:size=9", "crosses:size=9..9"),
                        ("stars:rotation=20", "stars:rotation=20..20")):
        assert _alpha(palette, plain).tobytes() == _alpha(palette, ramp).tobytes()


def test_thickness_scales_with_size():
    crosses = get_paint_set("crosses")
    field = GradientField(Gradient(), (0, 0, 100, 10))
    for size, to in ((20, 10), (10, 20)):
        vary = field.vary(crosses, crosses.Params(size=size, width=4), {"size": to})
        ends = {round(p.size): p.width for p in (vary(0, 5), vary(100, 5))}
        assert ends == {20: pytest.approx(4), 10: pytest.approx(2)}


def test_layer_spec_round_trip(palette):
    layer = parse_layer_spec(SPEC)
    assert layer.params.radius == 2 and layer.opacity == 90
    assert layer.gradient == Gradient(90, 10, 80, 40, {"radius": 6, "opacity": 20})
    again = parse_layer_spec(format_layer_spec(layer, palette))
    assert again == layer
    default = PaintLayer("dots", gradient=Gradient(to={"radius": 1.0}))  # From is a default value
    assert parse_layer_spec(format_layer_spec(default, palette)).gradient == default.gradient
    assert parse_layer_spec("crosses:rotation=-10..-30").gradient.to == {"rotation": -30}


@pytest.mark.parametrize("text, message", [
    ("dots:spacing=5..9", "cannot follow a gradient"),
    ("lines:spacing=5..9", "cannot follow a gradient"),
    ("dots:radius=5..x", "expected FROM..TO"),
    ("dots:radius=x..5", "expected number"),
    ("dots:radius=5..-1", "must be from 0"),
    ("dots:opacity=100..101", "must be from 0 to 100"),
    ("dots:opacity=100..nan", "must be from 0 to 100"),
    ("dots:gradient-angle=9", "need a setting with a range"),
    ("dots:opacity=1..2,gradient-mid=0", "mid must be"),
    ("dots:opacity=1..2,gradient-start=60,gradient-end=40", "start less than end"),
    ("dots:opacity=1..2,gradient-angle=nan", "finite"),
])
def test_bad_layer_specs(text, message):
    with pytest.raises(PaintError, match=message):
        parse_layer_spec(text)


def test_cli_and_recipe(theme_file, tmp_path):
    out, path = tmp_path / "a.png", tmp_path / "a.recipe.json"
    spec = LogoSpec(text="Hi", palette=load_theme(theme_file), size=60, layers=(parse_layer_spec(SPEC),))
    argv = render_argv(spec, theme_file, out)[1:]
    assert main([*argv[:-1], "--save-recipe", str(path), argv[-1]]) == 0
    with Image.open(out) as image:
        assert image.tobytes() == render_logo(spec).tobytes()
    assert load_recipe(path).layers == spec.layers

    # A passed option replaces only its own fade.
    changed = tmp_path / "b.recipe.json"
    assert main(["render", "--recipe", str(path), "--opacity", "50", "--save-recipe", str(changed)]) == 0
    [layer] = load_recipe(changed).layers
    assert layer.opacity == 50 and layer.gradient == dataclasses.replace(spec.layers[0].gradient, to={"radius": 6})
    assert main(["render", "--recipe", str(path), "--paint", "lines", "--save-recipe", str(changed)]) == 0
    assert load_recipe(changed).layers[0].gradient.to == {"opacity": 20}


def test_bad_recipe_gradient(tmp_path, palette):
    recipe = Recipe(text="x", palette=palette, layers=(parse_layer_spec(SPEC),))
    for gradient in ({"mid": "x"}, {"mid": 0}, {"to": {"nope": 1}}, {"to": []}):
        data = recipe_to_dict(recipe, tmp_path)
        data["layers"][0]["gradient"].update(gradient)
        with pytest.raises(RecipeError):
            recipe_from_dict(data, tmp_path)
    bad = PaintLayer("lines", gradient=Gradient(to={"radius": 1}))
    with pytest.raises(RecipeError):
        save_recipe(dataclasses.replace(recipe, layers=(bad,)), tmp_path / "r.recipe.json")


def _columns(image: Image.Image, x: int) -> int:
    """Painted pixels in column ``x``."""
    return sum(v > 127 for v in image.crop((x, 0, x + 1, image.height)).tobytes())


def _tapered(name: str, mask: Image.Image, to: float, **kw) -> Image.Image:
    from textlogoroator.themes import PaintColors

    paint_set = get_paint_set(name)
    params = paint_set.Params(**{"angle": 0.0, "spacing": 1000.0, **kw})  # one line, through the center
    vary = GradientField(Gradient(), mask.getbbox()).vary(paint_set, params, {"width": to})
    colors = PaintColors(background=(0, 0, 0), paint=(255, 0, 0), base=None)
    return paint_set.paint(mask.size, mask, colors, params, vary=vary).getchannel("A")


def _bar_mask() -> Image.Image:
    mask = Image.new("L", (240, 100), 0)
    mask.paste(255, (20, 10, 220, 90))
    return mask


@pytest.mark.parametrize("name, kw", [
    ("lines", {}), ("lines", {"cap": "round"}), ("lines-stretch", {}), ("lines-stretch", {"cap": "pointed"}),
])
def test_line_width_tapers(name, kw):
    alpha = _tapered(name, _bar_mask(), 10, width=40, **kw)
    assert _columns(alpha, 24) == pytest.approx(40, abs=2)
    assert _columns(alpha, 120) == pytest.approx(25, abs=2)
    assert _columns(alpha, 216) == pytest.approx(10, abs=2)


def test_tapered_caps_use_the_local_width():
    left, _, right, _ = _tapered("lines-stretch", _bar_mask(), 10, width=40, cap="square").getbbox()
    assert left == pytest.approx(0, abs=2) and right == pytest.approx(225, abs=2)


def test_line_fades_to_nothing():
    alpha = _tapered("lines-stretch", _bar_mask(), 0, width=40)
    assert _columns(alpha, 30) > 30 and _columns(alpha, 219) == 0
    assert _tapered("lines", _bar_mask(), 0, width=0).getbbox() is None


def test_taper_touches_letters_by_its_local_thickness():
    mask = Image.new("L", (240, 100), 0)
    mask.paste(255, (20, 45, 60, 55))  # on the line, thick end
    mask.paste(255, (180, 65, 220, 75))  # 15 px below the line, thin end
    left, _, right, _ = _tapered("lines-stretch", mask, 4, width=40).getbbox()
    assert left == pytest.approx(20, abs=2) and right == pytest.approx(60, abs=2)
    *_, right, _ = _tapered("lines-stretch", mask, 40, width=40).getbbox()
    assert right == pytest.approx(220, abs=2)


@pytest.mark.parametrize("layer", ["lines:width=8..0", "lines:width=8..0,cap=round,overhang=3",
                                   "lines-stretch:width=8..0", "lines-stretch:width=8..0,span=letter"])
def test_tapered_lines_render(palette, layer):
    left, right, *_ = _halves(_alpha(palette, layer))
    assert left > 1.5 * right > 0


RADIAL = Gradient(shape="radial-out")


def test_radial_field():
    out = GradientField(RADIAL, (100, 50, 300, 150))
    assert out.at(200, 100) == 0 and out.at(100, 50) == pytest.approx(1) and out.at(300, 150) == pytest.approx(1)
    assert out.at(200, 50) == pytest.approx(50 / (50 * 5**0.5))  # a circle, not an ellipse
    inward = GradientField(Gradient(shape="radial-in"), (100, 50, 300, 150))
    assert inward.at(200, 100) == 1 and inward.at(100, 50) == pytest.approx(0)
    corner = GradientField(Gradient(shape="radial-out", center_x=0, center_y=100), (100, 50, 300, 150))
    assert corner.at(100, 150) == 0 and corner.at(300, 50) == pytest.approx(1)


@pytest.mark.parametrize("size", [(200, 100), (1501, 703)])
def test_radial_alpha_matches_field(size):
    w, h = size
    field = GradientField(Gradient(shape="radial-out", start=20, end=80), (20, 10, w - 20, h - 10))
    mask = field.alpha(size, 100, 20)
    assert mask.size == size
    for x, y in ((0, 0), (w - 1, 0), (w - 1, h - 1), (w // 2, h // 2), (w // 4, h // 3)):
        assert mask.getpixel((x, y)) == pytest.approx((100 - 80 * field.at(x + 0.5, y + 0.5)) * 2.55, abs=4)


@pytest.mark.parametrize("paint", list(PAINT_SETS))
def test_radial_fade_on_every_paint_set(palette, paint):
    def middle_and_sides(shape):
        image = _alpha(palette, f"{paint}:opacity=100..0,gradient-shape={shape}")
        w, h = image.size
        ink = [sum(i * n for i, n in enumerate(image.crop((a, 0, b, h)).histogram()))
               for a, b in ((0, w // 4), (w // 4, 3 * w // 4), (3 * w // 4, w))]
        return ink[1], ink[0] + ink[2]

    middle_out, sides_out = middle_and_sides("radial-out")
    middle_in, sides_in = middle_and_sides("radial-in")
    assert middle_out / sides_out > 2 * middle_in / sides_in


@pytest.mark.parametrize("kw", [{}, {"cap": "round"}])
def test_radial_taper_can_vanish_in_the_middle(kw):
    from textlogoroator.themes import PaintColors

    mask = _bar_mask()
    colors = PaintColors(background=(0, 0, 0), paint=(255, 0, 0), base=None)
    for name in ("lines", "lines-stretch"):
        paint_set = get_paint_set(name)
        params = paint_set.Params(angle=0.0, spacing=1000.0, width=0.0, **kw)
        vary = GradientField(dataclasses.replace(RADIAL, start=30), mask.getbbox()).vary(paint_set, params, {"width": 40})
        alpha = paint_set.paint(mask.size, mask, colors, params, vary=vary).getchannel("A")
        assert _columns(alpha, 120) == 0
        assert _columns(alpha, 30) == pytest.approx(_columns(alpha, 209), abs=3) and _columns(alpha, 30) > 20


def test_radial_layer_spec_and_recipe(palette, tmp_path):
    layer = parse_layer_spec("dots:opacity=100..0,gradient-shape=radial-in,gradient-center-x=20,gradient-center-y=80")
    assert layer.gradient == Gradient(shape="radial-in", center_x=20, center_y=80, to={"opacity": 0})
    assert parse_layer_spec(format_layer_spec(layer, palette)) == dataclasses.replace(
        layer, params=get_paint_set("dots").Params()
    )
    path = save_recipe(Recipe(text="x", palette=palette, layers=(layer,)), tmp_path / "r.recipe.json")
    assert load_recipe(path).layers == (layer,)
    for bad in ("gradient-shape=square", "gradient-center-x=101"):
        with pytest.raises(PaintError):
            parse_layer_spec(f"dots:opacity=100..0,{bad}")


def _letter_field(**kw) -> LetterField:
    """Letters at x 10-50 and 110-190, y 20-80."""
    letters = [LetterMask(Image.new("L", (40, 60), 255), (10, 20)), LetterMask(Image.new("L", (80, 60), 255), (110, 20))]
    return LetterField(Gradient(span="letter", **kw), letters, (200, 100))


def test_letter_field_restarts_on_each_letter():
    field = _letter_field()
    for left, right in ((10, 50), (110, 190)):
        assert field.at(left, 50) == pytest.approx(0)
        assert field.at((left + right) / 2, 50) == pytest.approx(0.5)
        assert field.at(right - 0.5, 50) == pytest.approx(1, abs=0.02)
    # Between letters the nearest one counts; outside the canvas too.
    assert field.at(70, 50) == 1 and field.at(90, 50) == 0
    assert field.at(-50, 50) == 0 and field.at(500, 50) == 1


def test_letter_field_uses_shapes_where_boxes_overlap():
    a, b = Image.new("L", (100, 100), 0), Image.new("L", (100, 100), 0)
    a.paste(255, (0, 0, 100, 50))  # top of its box
    b.paste(255, (0, 50, 100, 100))  # bottom of its box, which overlaps the first one
    field = LetterField(Gradient(span="letter"), [LetterMask(a, (0, 0)), LetterMask(b, (50, 0))], (150, 100))
    assert field.at(75, 25) == pytest.approx(0.75) and field.at(75, 75) == pytest.approx(0.25)


@pytest.mark.parametrize("shape", ["linear", "radial-out"])
def test_letter_alpha_matches_field(shape):
    field = _letter_field(shape=shape, start=10)
    mask = field.alpha((200, 100), 90, 10)
    for x, y in ((12, 50), (30, 50), (45, 30), (115, 60), (150, 50), (185, 50)):
        assert mask.getpixel((x, y)) == pytest.approx((90 - 80 * field.at(x + 0.5, y + 0.5)) * 2.55, abs=4)


@pytest.mark.parametrize("paint", list(PAINT_SETS))
def test_every_letter_fades_the_same_way(palette, paint):
    name = {"dots": "radius", "lines": "width", "lines-stretch": "width"}.get(paint, "size")
    for ramp in (f"{name}=8..0", "opacity=100..0", "role=accent..text,opacity=90..10"):
        image = _alpha(palette, f"{paint}:{ramp},gradient-span=letter" + (",angle=0" if "lines" in paint else ""))
        w, h = image.size
        left, right, *_ = _halves(image)
        # "HH": both letters have about the same ink, unlike a fade across the text.
        assert left == pytest.approx(right, rel=0.45) and left > 0
        first, second = _halves(image.crop((20, 0, w // 2, h)))[:2]
        assert first > 1.3 * second


def test_letter_span_round_trips(palette, tmp_path):
    layer = parse_layer_spec("lines-stretch:width=8..1,span=letter,gradient-span=letter")
    assert layer.params.span == "letter" and layer.gradient.span == "letter"
    again = parse_layer_spec(format_layer_spec(layer, palette))
    assert again.gradient == layer.gradient and again.params.span == "letter"
    path = save_recipe(Recipe(text="x", palette=palette, layers=(layer,)), tmp_path / "r.recipe.json")
    assert load_recipe(path).layers == (layer,)
    with pytest.raises(PaintError, match="span must be one of"):
        parse_layer_spec("dots:opacity=100..0,gradient-span=word")
