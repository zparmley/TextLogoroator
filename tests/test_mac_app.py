from __future__ import annotations

import os
import plistlib
import subprocess
import sys

import pytest

from textlogoroator import mac_app

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or sys.prefix == sys.base_prefix, reason="needs a POSIX virtual environment"
)


def test_bundle_runs_this_environment(tmp_path):
    folder = tmp_path / "with space"
    python = mac_app.build_app(folder)
    assert mac_app.build_app(folder) == python  # again, over the first one
    contents = folder / "TextLogoroator.app" / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    assert info["CFBundleName"] == "TextLogoroator"
    assert (contents / "Resources" / info["CFBundleIconFile"]).read_bytes()[:4] == b"icns"
    assert os.access(contents / "MacOS" / info["CFBundleExecutable"], os.X_OK)
    code = "import sys, PIL, textlogoroator; print(sys.prefix, textlogoroator.__file__)"
    out = subprocess.run([python, "-P", "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.startswith(str(contents)) and os.path.dirname(mac_app.__file__) in out


@pytest.fixture
def execs(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(os, "execv", lambda path, args: calls.append(args))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    return calls


def test_relaunch_keeps_the_options(execs):
    mac_app.relaunch(["gui", "--theme", "t.json"])
    assert [args[1:] for args in execs] == [["-P", "-m", "textlogoroator", "gui", "--theme", "t.json"]]


@pytest.mark.parametrize("argv", [[], ["render", "Hi"], ["gui", "--help"]])
def test_only_the_gui_relaunches(execs, argv):
    mac_app.relaunch(argv)
    assert execs == []


def test_no_relaunch_inside_the_bundle_or_elsewhere(execs, monkeypatch, tmp_path):
    with monkeypatch.context() as m:
        m.setattr(sys, "prefix", str(tmp_path / "TextLogoroator.app" / "Contents"))
        mac_app.relaunch(["gui"])
    monkeypatch.setattr(sys, "platform", "linux")
    mac_app.relaunch(["gui"])
    assert execs == []


def test_gui_still_opens_if_the_bundle_cannot_be_made(execs, monkeypatch):
    def fail(folder):
        raise PermissionError

    monkeypatch.setattr(mac_app, "build_app", fail)
    mac_app.relaunch(["gui"])
    assert execs == []
