from __future__ import annotations

import os
import shutil

import pytest

from textlogoroator.fonts import (
    FONT_DIRS_ENV,
    FontError,
    default_font,
    find_face,
    font_families,
    load_font,
    parse_font_name,
    resolve_font,
    style_sort_key,
    system_font_dirs,
    system_fonts,
)

from .conftest import FIXTURE_FONTS


def test_index_uses_family_and_style_names():
    assert [f.name for f in system_fonts()] == ["Audiowide:Regular", "Orbitron:Regular", "Orbitron:Black"]
    assert list(font_families()) == ["Audiowide", "Orbitron"]


def test_font_dirs_override(monkeypatch, tmp_path):
    monkeypatch.setenv(FONT_DIRS_ENV, f"{tmp_path}{os.pathsep}{FIXTURE_FONTS}")
    assert system_font_dirs() == [tmp_path, FIXTURE_FONTS]


def test_first_folder_wins_for_duplicates(monkeypatch, tmp_path):


    shutil.copy(FIXTURE_FONTS / "Orbitron-Black.ttf", tmp_path / "copy.ttf")
    monkeypatch.setenv(FONT_DIRS_ENV, f"{tmp_path}{os.pathsep}{FIXTURE_FONTS}")
    assert find_face("Orbitron:Black").path == tmp_path / "copy.ttf"


@pytest.mark.parametrize(
    "name, expected",
    [
        ("Orbitron:Black", "Orbitron:Black"),
        ("orbitron:black", "Orbitron:Black"),
        ("Orbitron", "Orbitron:Regular"),
        ("  Orbitron : Black ", "Orbitron:Black"),
        ("Audiowide:", "Audiowide:Regular"),
    ],
)
def test_find_face(name, expected):
    assert find_face(name).name == expected


def test_find_face_errors():
    with pytest.raises(FontError, match="Did you mean: Orbitron"):
        find_face("Orbitronn")
    with pytest.raises(FontError, match="no style 'Bold'; available: Regular, Black"):
        find_face("Orbitron:Bold")


def test_parse_font_name():
    assert parse_font_name("A B:Bold Italic") == ("A B", "Bold Italic")
    assert parse_font_name("A B") == ("A B", None)


def test_default_font_falls_back_to_first_face():
    assert default_font().name == "Audiowide:Regular"
    assert resolve_font(None).name == "Audiowide:Regular"


def test_default_font_prefers_candidates(monkeypatch):
    monkeypatch.setattr("textlogoroator.fonts.DEFAULT_FONT_CANDIDATES", ("Missing:Bold", "Orbitron:Black"))
    assert default_font().name == "Orbitron:Black"


def test_no_fonts_installed(monkeypatch, tmp_path):
    monkeypatch.setenv(FONT_DIRS_ENV, str(tmp_path))
    with pytest.raises(FontError, match="No system fonts found"):
        default_font()


def test_font_file_path():
    path = FIXTURE_FONTS / "Orbitron-Black.ttf"
    assert resolve_font(str(path)).name == "Orbitron:Black"
    assert load_font(str(path), 20).size == 20
    with pytest.raises(FontError, match="Font file not found"):
        resolve_font("/no/such/font.ttf")


def test_unreadable_font_file(tmp_path):
    bad = tmp_path / "bad.ttf"
    bad.write_bytes(b"not a font")
    with pytest.raises(FontError, match="Cannot load font file"):
        resolve_font(str(bad))


def test_load_font_by_name():
    font = load_font("Orbitron:Black", 40)
    assert font.size == 40
    assert font.getname() == ("Orbitron", "Black")
    with pytest.raises(FontError):
        load_font("Orbitron", 0)


def test_style_order():
    styles = ["Bold Italic", "Black", "Condensed Bold", "Italic", "Light", "Regular", "Extra Bold", "Thin", "Demi Bold"]
    assert sorted(styles, key=style_sort_key) == [
        "Thin", "Light", "Regular", "Demi Bold", "Extra Bold", "Black", "Italic", "Bold Italic", "Condensed Bold",
    ]
