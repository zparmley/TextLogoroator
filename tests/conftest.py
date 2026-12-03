from __future__ import annotations

import json
from pathlib import Path

import pytest

from textlogoroator.themes import Palette

BG = (18, 22, 40)
TEXT = (244, 236, 220)
ACCENT = (255, 120, 64)
SURFACE = (30, 36, 60)


@pytest.fixture
def palette() -> Palette:
    return Palette("sunset", {"background": BG, "text": TEXT, "accent": ACCENT, "surface": SURFACE})


@pytest.fixture
def theme_file(tmp_path: Path) -> Path:
    """An ImageThemeExtractor ``JSON (RGB)`` export."""
    path = tmp_path / "sunset.json"
    data = {"sunset": {"background": list(BG), "text": list(TEXT), "accent": list(ACCENT), "surface": list(SURFACE)}}
    path.write_text(json.dumps(data, indent=2))
    return path


@pytest.fixture(autouse=True)
def isolated_user_dirs(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point HOME and XDG_DATA_HOME at a temp dir so tests never touch real user data."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    return home
