"""Per-user GUI settings: last-used folders for the file dialogs.

Adapted from ImageThemeExtractor (``core/app_paths.py``, ``core/recent_dirs.py``).
"""

from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path

APP_DIR_NAME = "textlogoroator"

THEME_DIR = "theme_dir"
FONT_DIR = "font_dir"
EXPORT_DIR = "export_dir"
RECIPE_DIR = "recipe_dir"
SHAPE_DIR = "shape_dir"


def app_data_dir() -> Path:
    """Return ``$XDG_DATA_HOME/textlogoroator`` (default ``~/.local/share/textlogoroator``).

    Resolved on each call so tests can redirect it.
    """
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".local" / "share"
    return base / APP_DIR_NAME


def default_settings_path() -> Path:
    return app_data_dir() / "settings.json"


class RecentDirs:
    """Remember one folder per dialog key in a small JSON settings file.

    A missing or corrupt file reads as empty. Write failures are ignored:
    remembering a folder must never break opening or exporting.
    Unknown keys are kept on write.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def _read(self) -> dict[str, object]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def get(self, key: str) -> Path | None:
        """Return the remembered folder for ``key`` if it still exists."""
        value = self._read().get(key)
        if not isinstance(value, str) or not value:
            return None
        directory = Path(value)
        return directory if directory.is_dir() else None

    def set(self, key: str, directory: str | Path) -> None:
        """Remember ``directory`` for ``key`` (best effort)."""
        data = self._read()
        data[key] = str(Path(directory).absolute())
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
