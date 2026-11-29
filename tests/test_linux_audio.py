import subprocess
import sys

import pytest

from voicefork import linux_audio as la


class _CP:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def test_session_and_hotkeys(monkeypatch):
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    assert la.session_type() == "wayland"
    assert la.hotkeys_supported() is False
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    assert la.hotkeys_supported() is True


def test_sink_exists_detects_module(monkeypatch):
    monkeypatch.setattr(la.shutil, "which", lambda _: "/usr/bin/pactl")
    monkeypatch.setattr(la, "_run", lambda a: _CP(0, f"7\tmodule-null-sink\tsink_name={la.SINK_NAME}\n"))
    assert la.sink_exists() is True
    monkeypatch.setattr(la, "_run", lambda a: _CP(0, "7\tmodule-foo\n"))
    assert la.sink_exists() is False


def test_create_sink_idempotent(monkeypatch):
    monkeypatch.setattr(la.sys, "platform", "linux")
    monkeypatch.setattr(la.shutil, "which", lambda _: "/usr/bin/pactl")
    monkeypatch.setattr(la, "sink_exists", lambda: True)
    logs = []
    assert la.create_sink(log=logs.append) is True
    assert any("already" in m for m in logs)


def test_create_sink_loads_then_verifies(monkeypatch):
    monkeypatch.setattr(la.sys, "platform", "linux")
    monkeypatch.setattr(la.shutil, "which", lambda _: "/usr/bin/pactl")
    seen = {"exists": False}
    monkeypatch.setattr(la, "sink_exists", lambda: seen["exists"])

    def fake_run(args):
        assert args[:3] == ["pactl", "load-module", "module-null-sink"]
        seen["exists"] = True
        return _CP(0, "42\n")

    monkeypatch.setattr(la, "_run", fake_run)
    assert la.create_sink() is True


def test_create_sink_no_pactl(monkeypatch):
    monkeypatch.setattr(la.sys, "platform", "linux")
    monkeypatch.setattr(la.shutil, "which", lambda _: None)
    with pytest.raises(RuntimeError):
        la.create_sink()


def test_create_sink_non_linux(monkeypatch):
    monkeypatch.setattr(la.sys, "platform", "win32")
    with pytest.raises(RuntimeError):
        la.create_sink()
