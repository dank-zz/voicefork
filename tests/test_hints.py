"""Platform wording for fix-it messages: no Windows commands shown on Linux."""
import importlib
import sys

import pytest

from voicefork import hints


@pytest.fixture
def platform(monkeypatch):
    def set_to(name):
        monkeypatch.setattr(sys, "platform", name)
        return importlib.reload(hints)
    yield set_to
    monkeypatch.undo()
    importlib.reload(hints)


def test_windows_wording(platform):
    h = platform("win32")
    assert h.LAUNCHER == "Start Voicefork.bat" and h.FIX_AI == "fix_ai.bat"
    assert h.pip_install("pynput") == ".venv\\Scripts\\python -m pip install pynput"


def test_linux_wording(platform):
    h = platform("linux")
    assert h.LAUNCHER == "start-voicefork.sh" and h.FIX_AI == "fix_ai.sh"
    assert h.pip_install("pynput") == ".venv/bin/python -m pip install pynput"
