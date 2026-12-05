from __future__ import annotations

import pytest
from PIL import Image, ImageChops, ImageDraw

from textlogoroator.cli import main, parse_layer_spec, render_argv
from textlogoroator.paints import PAINT_SETS, get_paint_set
from textlogoroator.paints.lines import LinesParams, line_segments, segment_polygons
from textlogoroator.render import render_logo, text_mask
from textlogoroator.spec import LogoSpec, PaintLayer
from textlogoroator.themes import PaintColors, load_theme

SIZE = (200, 100)
FILL = (255, 0, 0)


def _two_boxes() -> Image.Image:
    """Two 40x40 squares with a 40 px gap: x 40-80 and 120-160, y 30-70."""
    mask = Image.new("L", SIZE, 0)
    draw = ImageDraw.Draw(mask)
    draw.rectangle((40, 30, 79, 69), fill=255)
    draw.rectangle((120, 30, 159, 69), fill=255)
    return mask


def _horizontal(**kw) -> LinesParams:
    return LinesParams(**{"spacing": 10.0, "width": 4.0, "angle": 0.0, **kw})


def _paint(name: str, mask: Image.Image, params) -> Image.Image:
    colors = PaintColors(background=(0, 0, 0), paint=FILL, base=None)
    return get_paint_set(name).paint(mask.size, mask, colors, params).getchannel("A")


def _row_span(alpha: Image.Image, y: int) -> tuple[int, int] | None:
    """Painted ``[start, end)`` columns in row ``y``. Pillow fills polygon edges
    inclusively, so the last column is one past the segment end; drop it."""
    box = alpha.crop((0, y, alpha.width, y + 1)).getbbox()
    return (box[0], box[2] - 1) if box else None


def test_registered():
    assert "lines-stretch" in PAINT_SETS
    assert get_paint_set("lines-stretch").Params().cap == "butt"


def test_segments_per_letter_and_stretched():
    mask = _two_boxes()
    plain = line_segments(mask, _horizontal(), stretch=False)
    stretched = line_segments(mask, _horizontal(), stretch=True)
    # Lines at t = -20..10 (y 30..60) cross both boxes; the line at y 70 touches by its thickness.
    assert sorted({t for t, *_ in plain}) == [-20.0, -10.0, 0.0, 10.0, 20.0]
    assert [(s0, s1) for t, s0, s1 in plain if t == 0] == [(-60.0, -20.0), (20.0, 60.0)]
    assert [(s0, s1) for t, s0, s1 in stretched if t == 0] == [(-60.0, 60.0)]
    assert len(stretched) == 5


def test_band_touch_uses_thickness():
    mask = Image.new("L", SIZE, 0)
    ImageDraw.Draw(mask).rectangle((50, 52, 150, 52), fill=255)  # 1 px row, 2 px below the centre line
    assert line_segments(mask, _horizontal(width=2.0), stretch=True) == []
    assert [t for t, *_ in line_segments(mask, _horizontal(width=6.0), stretch=True)] == [0.0]


def test_overhang_and_caps_geometry():
    seg = (0.0, -10.0, 10.0)
    poly, circles = segment_polygons(seg, _horizontal(overhang=5.0), SIZE)
    assert [x for x, _ in poly] == [85.0, 115.0, 115.0, 85.0] and circles == []
    poly, _ = segment_polygons(seg, _horizontal(cap="square"), SIZE)
    assert min(x for x, _ in poly) == 88.0 and max(x for x, _ in poly) == 112.0
    poly, _ = segment_polygons(seg, _horizontal(cap="pointed"), SIZE)
    assert len(poly) == 6 and (112.0, 50.0) in poly and (88.0, 50.0) in poly
    _, circles = segment_polygons(seg, _horizontal(cap="round"), SIZE)
    assert circles == [(88.0, 48.0, 92.0, 52.0), (108.0, 48.0, 112.0, 52.0)]
    assert segment_polygons(seg, _horizontal(overhang=-10.0), SIZE) == ([], [])


def test_stretch_bridges_gap_and_overhang_moves_ends():
    mask = _two_boxes()
    assert _row_span(_paint("lines-stretch", mask, _horizontal()), 50) == (40, 160)
    assert _row_span(_paint("lines-stretch", mask, _horizontal(overhang=8.0)), 50) == (32, 168)
    assert _row_span(_paint("lines-stretch", mask, _horizontal(overhang=-8.0)), 50) == (48, 152)
    # Plain lines leave the gap between letters empty, even with overhang.
    alpha = _paint("lines", mask, _horizontal(overhang=8.0))
    assert _row_span(alpha, 50) == (32, 168)
    assert alpha.getpixel((100, 50)) == 0


def test_plain_lines_default_still_clips():
    lines = get_paint_set("lines")
    assert lines.needs_clip(lines.Params())
    assert not lines.needs_clip(lines.Params(overhang=1.0))
    assert not lines.needs_clip(lines.Params(cap="round"))
    stretch = get_paint_set("lines-stretch")
    assert not stretch.needs_clip(stretch.Params())


@pytest.mark.parametrize("angle", [0.0, 30.0, -60.0, 90.0])
def test_stretch_render_stays_near_text(palette, angle):
    spec = LogoSpec(
        palette=palette,
        text="Ab",
        size=80,
        padding=10,
        supersample=2,
        layers=(PaintLayer(paint="lines-stretch", params=get_paint_set("lines-stretch").Params(angle=angle)),),
    )
    image = render_logo(spec)
    mask, _ = text_mask(spec)
    small = mask.resize(image.size, Image.Resampling.BOX)
    painted = ImageChops.difference(image, Image.new("RGB", image.size, image.getpixel((0, 0)))).convert("L")
    assert painted.getbbox() is not None
    # Painted pixels lie inside the text's bounding box, grown by the line thickness.
    left, top, right, bottom = small.getbbox()
    pl, pt, pr, pb = painted.point(lambda v: 255 if v > 8 else 0).getbbox()
    assert (pl, pt) >= (left - 3, top - 3) and (pr, pb) <= (right + 3, bottom + 3)


def test_cli_flags_and_layer_round_trip(theme_file, tmp_path):
    out = tmp_path / "s.png"
    argv = ["render", "Hi", "--theme", str(theme_file), "-o", str(out), "--size", "60", "--supersample", "2",
            "--paint", "lines-stretch", "--lines-stretch-overhang", "-2", "--lines-stretch-cap", "pointed"]
    assert main(argv) == 0 and out.exists()

    params = get_paint_set("lines-stretch").Params(overhang=-3.0, cap="round", angle=10.0)
    layer = PaintLayer(paint="lines-stretch", params=params, role="text")
    spec = LogoSpec(text="Hi", palette=load_theme(theme_file), layers=(layer, PaintLayer(paint="dots")))
    args = render_argv(spec, theme_file, "out.png")
    specs = [args[i + 1] for i, tok in enumerate(args) if tok == "--layer"]
    assert parse_layer_spec(specs[0]) == layer
