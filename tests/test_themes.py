from __future__ import annotations

import json

import pytest

from textlogoroator.themes import (
    Palette,
    ThemeError,
    load_theme,
    next_layer_role,
    parse_color,
    parse_themes,
    resolve_colors,
)


def test_parse_color_rgb_and_hex():
    assert parse_color([1, 2, 3], "x") == (1, 2, 3)
    assert parse_color("#FF7840", "x") == (255, 120, 64)
    assert parse_color("#ff7840", "x") == (255, 120, 64)


@pytest.mark.parametrize(
    "value", [[1, 2], [1, 2, 256], [-1, 0, 0], [1.0, 2, 3], [True, 0, 0], "FF7840", "#FFF", "#GG0000", None]
)
def test_parse_color_rejects_invalid(value):
    with pytest.raises(ThemeError):
        parse_color(value, "x")


def test_hex_export_format(tmp_path):
    path = tmp_path / "t.json"
    path.write_text(json.dumps({"night": {"background": "#121628", "text": "#F4ECDC"}}))
    palette = load_theme(path)
    assert palette.name == "night"
    assert palette.colors == {"background": (18, 22, 40), "text": (244, 236, 220)}


def test_rgb_export_format_keeps_key_order(theme_file):
    palette = load_theme(theme_file)
    assert palette.keys == ["background", "text", "accent", "surface"]


def test_several_themes_need_a_name(tmp_path):
    path = tmp_path / "t.json"
    path.write_text(json.dumps({"a": {"x": "#000000", "y": "#FFFFFF"}, "b": {"x": "#111111", "y": "#EEEEEE"}}))
    with pytest.raises(ThemeError, match="several themes"):
        load_theme(path)
    assert load_theme(path, "b").colors["x"] == (17, 17, 17)
    with pytest.raises(ThemeError, match="No theme 'c'"):
        load_theme(path, "c")


@pytest.mark.parametrize(
    "data",
    [
        [],
        {},
        {"t": ["#000000"]},
        {"t": {"only": "#000000"}},
        {"t": {f"color_{i}": "#000000" for i in range(17)}},
    ],
)
def test_invalid_structure(data):
    with pytest.raises(ThemeError):
        parse_themes(data)


def test_unreadable_files(tmp_path):
    with pytest.raises(ThemeError, match="Cannot read"):
        load_theme(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(ThemeError, match="not valid JSON"):
        load_theme(bad)


def test_default_roles(palette):
    colors = resolve_colors(palette)
    assert colors.background == palette.colors["background"]
    assert colors.paint == palette.colors["accent"]
    assert colors.base is None


def test_paint_falls_back_to_text():
    p = Palette("t", {"background": (0, 0, 0), "text": (9, 9, 9), "muted": (5, 5, 5)})
    assert resolve_colors(p).paint == (9, 9, 9)


def test_unroled_palette_uses_first_two_colors():
    p = Palette("t", {"color_1": (1, 1, 1), "color_2": (2, 2, 2), "color_3": (3, 3, 3)})
    colors = resolve_colors(p)
    assert (colors.background, colors.paint) == ((1, 1, 1), (2, 2, 2))
    # With an explicit background, the paint is the first other key.
    assert resolve_colors(p, background_role="color_1").paint == (2, 2, 2)
    assert resolve_colors(p, background_role="color_2").paint == (1, 1, 1)


def test_role_overrides(palette):
    colors = resolve_colors(palette, background_role="surface", paint_role="text", base_role="accent")
    assert colors.background == palette.colors["surface"]
    assert colors.paint == palette.colors["text"]
    assert colors.base == palette.colors["accent"]


def test_unknown_role(palette):
    with pytest.raises(ThemeError, match="no color 'highlight'"):
        resolve_colors(palette, paint_role="highlight")


def test_next_layer_role_prefers_distinct_accents():
    p = Palette(
        "t",
        {
            "background": (0, 0, 0),
            "text": (240, 240, 240),
            "accent": (255, 0, 0),
            "accent_2": (0, 255, 0),
            "surface": (30, 30, 30),
        },
    )
    assert next_layer_role(p) == "accent"
    assert next_layer_role(p, used_roles=["accent"]) == "accent_2"
    assert next_layer_role(p, used_roles=["accent", "accent_2"]) == "text"
    assert next_layer_role(p, used_roles=["accent", "accent_2", "text"]) == "surface"
    # Cycles once all non-background roles are used.
    assert next_layer_role(p, used_roles=["accent", "accent_2", "text", "surface"]) == "accent"
