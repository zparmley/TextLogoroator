from __future__ import annotations

import pytest
from PIL import Image, ImageChops, ImageFilter

from textlogoroator.paints import PaintError, get_paint_set
from textlogoroator.render import RenderError, render_logo, text_mask
from textlogoroator.spec import LogoSpec, PaintLayer

from .conftest import ACCENT, BG, SURFACE, TEXT

SMALL = dict(text="Ab", size=80, padding=10, supersample=2)


def _changed(image: Image.Image, bg: tuple[int, int, int]) -> Image.Image:
    """``"L"`` mask of pixels that differ from the background."""
    diff = ImageChops.difference(image.convert("RGB"), Image.new("RGB", image.size, bg))
    return diff.convert("L").point(lambda v: 255 if v > 8 else 0)


def _outside(changed: Image.Image, mask: Image.Image, grow: int) -> int:
    """Count changed pixels outside the mask grown by ``grow`` pixels."""
    grown = mask.point(lambda v: 255 if v else 0).filter(ImageFilter.MaxFilter(2 * grow + 1))
    outside = ImageChops.multiply(changed, ImageChops.invert(grown))
    return sum(outside.histogram()[1:])


def _has_color(image: Image.Image, color: tuple[int, int, int], tol: int = 24) -> bool:
    """True if any pixel is within ``tol`` of ``color`` per channel (thin marks are anti-aliased)."""
    return any(
        all(abs(a - b) <= tol for a, b in zip(c, color))
        for _, c in image.convert("RGB").getcolors(1 << 24)
    )


def test_mask_size_matches_output(palette):
    spec = LogoSpec(palette=palette, **SMALL)
    mask, out = text_mask(spec)
    assert mask.size == (out[0] * 2, out[1] * 2)
    assert mask.getbbox() is not None
    # Padding is kept clear.
    left, top, right, bottom = mask.getbbox()
    assert left >= 2 * 10 - 2 and top >= 2 * 10 - 2


def test_render_size_and_background(palette):
    spec = LogoSpec(palette=palette, **SMALL)
    image = render_logo(spec)
    _, out = text_mask(spec)
    assert image.mode == "RGB"
    assert image.size == out
    assert image.getpixel((0, 0)) == BG


def test_transparent_background(palette):
    image = render_logo(LogoSpec(palette=palette, transparent=True, **SMALL))
    assert image.mode == "RGBA"
    assert image.getpixel((0, 0))[3] == 0


@pytest.mark.parametrize(
    "paint, params, grow",
    [
        ("lines", None, 1),
        ("dots", get_paint_set("dots").Params(placement="clip"), 1),
        # Whole dots may extend past the letter edge by up to one radius.
        ("dots", None, 5),
    ],
)
def test_paint_stays_inside_letters(palette, paint, params, grow):
    spec = LogoSpec(palette=palette, paint=paint, paint_params=params, **SMALL)
    image = render_logo(spec)
    # Use the render's own supersampled mask, scaled down: a mask drawn at 1x
    # hints and positions glyphs slightly differently.
    big, out = text_mask(spec)
    mask = big.resize(out, Image.Resampling.BOX)
    changed = _changed(image, BG)
    assert changed.getbbox() is not None, "paint drew nothing"
    assert _outside(changed, mask, grow) == 0
    # The paint color is present.
    assert _has_color(image, ACCENT)


def test_base_fill_covers_letters(palette):
    spec = LogoSpec(palette=palette, paint="lines", base_role="surface", **SMALL)
    image = render_logo(spec)
    assert _has_color(image, SURFACE)


def test_invalid_inputs(palette):
    with pytest.raises(RenderError, match="empty"):
        render_logo(LogoSpec(palette=palette, text="  "))
    with pytest.raises(PaintError, match="Unknown paint set"):
        render_logo(LogoSpec(palette=palette, text="A", paint="nope"))
    with pytest.raises(PaintError, match="spacing must be >= 1"):
        render_logo(LogoSpec(palette=palette, text="A", paint="lines", paint_params=get_paint_set("lines").Params(spacing=0)))
    with pytest.raises(PaintError, match="placement must be one of"):
        render_logo(LogoSpec(palette=palette, text="A", paint_params=get_paint_set("dots").Params(placement="x")))
    with pytest.raises(PaintError, match="must be DotsParams"):
        render_logo(LogoSpec(palette=palette, text="A", paint="dots", paint_params=get_paint_set("lines").Params()))


def test_multiline_text(palette):
    one = render_logo(LogoSpec(palette=palette, **{**SMALL, "text": "Ab"}))
    two = render_logo(LogoSpec(palette=palette, **{**SMALL, "text": "Ab\nAb"}))
    assert two.height > one.height * 1.5


def test_multiple_layers_composite_in_order(palette):
    lines = PaintLayer(paint="lines", params=get_paint_set("lines").Params(spacing=8.0, width=3.0), role="text")
    dots = PaintLayer(paint="dots", params=get_paint_set("dots").Params(spacing=12.0, radius=4.0), role="accent")
    combined = render_logo(LogoSpec(palette=palette, layers=(lines, dots), **SMALL))
    assert _has_color(combined, TEXT)
    assert _has_color(combined, ACCENT)

    swapped = render_logo(LogoSpec(palette=palette, layers=(dots, lines), **SMALL))
    assert combined.tobytes() != swapped.tobytes()


def test_hidden_and_empty_layers(palette):
    dots = PaintLayer(paint="dots", role="accent")
    hidden_lines = PaintLayer(paint="lines", role="text", visible=False)
    a = render_logo(LogoSpec(palette=palette, layers=(dots,), **SMALL))
    b = render_logo(LogoSpec(palette=palette, layers=(dots, hidden_lines), **SMALL))
    assert a.tobytes() == b.tobytes()

    empty = render_logo(LogoSpec(palette=palette, layers=(), base_role="surface", **SMALL))
    assert _has_color(empty, SURFACE)
    assert not _has_color(empty, ACCENT)


def test_invalid_layer_raises(palette):
    bad = PaintLayer(paint="nope")
    with pytest.raises(PaintError, match="Unknown paint set"):
        render_logo(LogoSpec(palette=palette, text="A", layers=(bad,)))
