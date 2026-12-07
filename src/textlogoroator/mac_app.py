"""A small macOS app bundle, so the GUI has its own name and icon.

macOS takes an app's name from its bundle. Without one, the Dock and the app
switcher show "python3.12". The bundle only links to this Python environment.
"""

from __future__ import annotations

import os
import plistlib
import shlex
import shutil
import sys
from pathlib import Path

APP_NAME = "TextLogoroator"
_ICON = Path(__file__).resolve().parent / "assets" / "icons" / "app.icns"


def build_app(folder: Path) -> Path:
    """Create or update ``TextLogoroator.app`` in ``folder``, and return its Python executable."""
    contents = folder / f"{APP_NAME}.app" / "Contents"
    macos, resources = contents / "MacOS", contents / "Resources"
    macos.mkdir(parents=True, exist_ok=True)
    resources.mkdir(exist_ok=True)
    # The bundle is also a virtual environment: pyvenv.cfg and lib are this environment's.
    _link(macos / "python", Path(sys.executable).resolve())
    _link(contents / "lib", Path(sys.prefix) / "lib")
    shutil.copyfile(Path(sys.prefix) / "pyvenv.cfg", contents / "pyvenv.cfg")
    shutil.copyfile(_ICON, resources / "app.icns")
    # For a start from Finder or the Dock.
    launcher = macos / APP_NAME
    launcher.write_text(f"#!/bin/sh\nexec {shlex.quote(str(macos / 'python'))} -P -m textlogoroator gui\n")
    launcher.chmod(0o755)
    info = {
        "CFBundleName": APP_NAME,
        "CFBundleDisplayName": APP_NAME,
        "CFBundleIdentifier": "local.textlogoroator",
        "CFBundleExecutable": APP_NAME,
        "CFBundleIconFile": "app.icns",
        "CFBundlePackageType": "APPL",
        "NSHighResolutionCapable": True,
    }
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    return macos / "python"


def _link(link: Path, target: Path) -> None:
    if link.is_symlink():
        if link.readlink() == target:
            return
        link.unlink()
    link.symlink_to(target)


def relaunch(argv: list[str]) -> None:
    """On macOS, restart ``textlogoroator gui`` inside the app bundle.

    Returns if that is not needed or not possible; the GUI then runs as plain Python.
    """
    if sys.platform != "darwin" or argv[:1] != ["gui"] or sys.prefix == sys.base_prefix:
        return
    if {"-h", "--help"} & set(argv) or f"{APP_NAME}.app" in Path(sys.prefix).parts:
        return
    from textlogoroator.ui.settings import app_data_dir

    try:
        python = str(build_app(app_data_dir()))
        os.execv(python, [python, "-P", "-m", "textlogoroator", *argv])
    except OSError:
        return
