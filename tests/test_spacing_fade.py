from __future__ import annotations

import itertools

import pytest
from PIL import Image

from textlogoroator.cli import format_layer_spec, parse_layer_spec
from textlogoroator.gradient import Gradient, GradientField
from textlogoroator.paints import PAINT_SETS, PaintError, get_paint_set
from textlogoroator.paints._grid import mark_points
from textlogoroator.render import render_logo
from textlogoroator.spec import LogoSpec

BOX = (0, 0, 800, 400)


def _points(gradient=Gradient(), start=10.0, to=20.0, **kw):
    dots = get_paint_set("dots")
    params = dots.Params(spacing=start, **kw)
    vary = GradientField(gradient, BOX).vary(dots, params, {"spacing": to})
    return [(x, y) for x, y, _ in mark_points((800, 400), params, vary, lambda x, y: 0 <= x < 800 and 0 <= y < 400)]


def _render(palette, layer):
    spec = LogoSpec(text="HHH", palette=palette, size=100, supersample=2, transparent=True, layers=(parse_layer_spec(layer),))
    return render_logo(spec).getchannel("A")


@pytest.mark.parametrize("layer", [*(f"{p}:spacing=10..10" for p in PAINT_SETS), "lines:spacing=9..9,cap=round",
                                   "lines-stretch:spacing=9..9,span=letter", "dots:spacing=10..10,stagger=true"])
def test_flat_fade_matches_no_fade(palette, layer):
    start, _, rest = layer.partition("..")
    plain = start + "," + rest.partition(",")[2]
    assert _render(palette, layer).tobytes() == _render(palette, plain).tobytes()


def test_marks_thin_out_but_stay_on_the_grid():
    points = _points()
    quarters = [sum(a <= x < a + 200 for x, _ in points) for a in (0, 200, 400, 600)]
    assert quarters == sorted(quarters, reverse=True) and quarters[0] > 1.8 * quarters[3]
    assert all((x - 400) % 10 == 0 and (y - 200) % 10 == 0 for x, y in points)


def test_double_spacing_is_a_grid_of_double_spacing():
    # Past the end of the fade, every second row and column is left.
    points = [(x, y) for x, y in _points(Gradient(end=50)) if x >= 400]
    assert set(points) == {(x, y) for x in range(400, 800, 20) for y in range(0, 400, 20)}


def test_closer_spacing_uses_the_closer_grid():
    points = _points(Gradient(end=50), start=20.0, to=10.0)
    right = [p for p in points if p[0] >= 400]
    assert len(right) == 40 * 40


def test_radial_thinning():
    points = _points(Gradient(shape="radial-out"), to=40.0)
    middle = sum(abs(x - 400) < 100 and abs(y - 200) < 100 for x, y in points)
    corner = sum(x < 200 and y < 200 for x, y in points)
    assert middle > 3 * corner


def _stripes(gradient: Gradient, name="lines", angle=0.0, **kw):
    """Centers of the stripes that cross a wide box, top to bottom."""
    from textlogoroator.themes import PaintColors

    paint_set = get_paint_set(name)
    mask = Image.new("L", (800, 400), 255)
    params = paint_set.Params(angle=angle, spacing=10.0, width=3.0, **kw)
    vary = GradientField(gradient, BOX).vary(paint_set, params, {"spacing": 40.0})
    colors = PaintColors(background=(0, 0, 0), paint=(255, 0, 0), base=None)
    alpha = paint_set.paint(mask.size, mask, colors, params, vary=vary).getchannel("A")
    column = alpha.crop((400, 0, 401, 400)).tobytes() if angle == 0 else alpha.crop((0, 200, 800, 201)).tobytes()
    runs = [list(g) for on, g in itertools.groupby(enumerate(column), key=lambda p: p[1] > 0) if on]
    return [(r[0][0] + r[-1][0]) / 2 for r in runs]


def _gaps(stripes):
    return [b - a for a, b in itertools.pairwise(stripes)]


@pytest.mark.parametrize("name, kw", [("lines", {}), ("lines", {"cap": "round"}), ("lines-stretch", {})])
def test_lines_spread_out_across_their_direction(name, kw):
    # Horizontal lines spread downward, though the gradient runs left to right.
    gaps = _gaps(_stripes(Gradient(), name, **kw))
    assert gaps == pytest.approx(sorted(gaps), abs=1) and gaps[0] < 13 and gaps[-1] > 33


def test_line_spread_follows_the_gradient_direction():
    up = _gaps(_stripes(Gradient(angle=90)))
    assert up[0] > 33 and up[-1] < 13
    left = _gaps(_stripes(Gradient(angle=180), angle=90.0))
    assert left[0] > 33 and left[-1] < 13
    right = _gaps(_stripes(Gradient(), angle=90.0))
    assert right[0] < 13 and right[-1] > 33


def test_radial_line_spread():
    gaps = _gaps(_stripes(Gradient(shape="radial-out")))
    assert min(gaps) < 14 and gaps[0] > 30 and gaps[-1] > 30
    inward = _gaps(_stripes(Gradient(shape="radial-in")))
    assert max(inward[len(inward) // 2 - 1:len(inward) // 2 + 2]) > 28 and inward[0] < 14


@pytest.mark.parametrize("paint", list(PAINT_SETS))
@pytest.mark.parametrize("extra", ["", ",gradient-span=letter", ",gradient-shape=radial-in"])
def test_every_paint_set_renders(palette, paint, extra):
    image = _render(palette, f"{paint}:spacing=8..24{extra}")
    assert image.getbbox() is not None
    assert image.tobytes() != _render(palette, f"{paint}:spacing=8").tobytes()


def test_spacing_with_other_fades(palette):
    for layer in ("lines:spacing=8..24,width=6..1", "dots:spacing=8..24,radius=4..1,opacity=100..20"):
        assert _render(palette, layer).getbbox() is not None


def test_layer_spec(palette):
    layer = parse_layer_spec("lines:spacing=8..24")
    assert layer.gradient.to == {"spacing": 24} and parse_layer_spec(format_layer_spec(layer, palette)) == layer
    with pytest.raises(PaintError, match="must be from 1"):
        parse_layer_spec("dots:spacing=8..0")
