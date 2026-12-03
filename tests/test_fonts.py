from __future__ import annotations

import pytest

from textlogoroator.fonts import DEFAULT_FONT, FontError, bundled_fonts, load_font


def test_bundled_fonts():
    fonts = bundled_fonts()
    assert set(fonts) == {"Audiowide-Regular", "Orbitron-Black", "Orbitron-Regular"}
    assert DEFAULT_FONT in fonts


def test_load_by_name_and_path():
    font = load_font("Orbitron-Black", 40)
    assert font.size == 40
    assert load_font(str(bundled_fonts()["Audiowide-Regular"]), 20).size == 20


def test_unknown_font():
    with pytest.raises(FontError, match="not found"):
        load_font("No-Such-Font-xyz", 20)


def test_bad_size():
    with pytest.raises(FontError):
        load_font(DEFAULT_FONT, 0)
