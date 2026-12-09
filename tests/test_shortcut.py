"""Windows shortcuts (with a fake Windows shortcut API) and Linux .desktop entries. Works on any OS."""
import sys
import types
from pathlib import Path

from voicefork import shortcut


class FakeLnk:
    saved = []

    def __init__(self, path):
        self.path = path

    def Save(self):
        Path(self.path).write_bytes(b"lnk")   # the real API writes the file; create() checks it exists
        FakeLnk.saved.append(self)


def fake_windows(monkeypatch, tmp_path):
    FakeLnk.saved = []
    shell = types.SimpleNamespace(CreateShortcut=FakeLnk)
    client = types.ModuleType("comtypes.client")
    client.CreateObject = lambda name, dynamic=False: shell
    monkeypatch.setitem(sys.modules, "comtypes", types.ModuleType("comtypes"))
    monkeypatch.setitem(sys.modules, "comtypes.client", client)
    monkeypatch.setattr(shortcut.sys, "platform", "win32")
    monkeypatch.setattr(shortcut, "targets", lambda d=True, s=True:
                        [tmp_path / n for n, on in (("Desktop.lnk", d), ("Programs.lnk", s)) if on])
    app = tmp_path / "O'Neil apps" / "voicefork"
    app.mkdir(parents=True)
    (app / "Start Voicefork.bat").write_text("@echo off")
    monkeypatch.setattr(shortcut, "APP_DIR", app)
    monkeypatch.setattr(shortcut, "LAUNCHER", app / "Start Voicefork.bat")
    monkeypatch.setattr(shortcut, "ICON", app / "voicefork" / "icon.ico")
    return app


def test_makes_desktop_and_start_menu_shortcuts(monkeypatch, tmp_path):
    app = fake_windows(monkeypatch, tmp_path)
    msg = shortcut.create()
    assert "desktop and Start menu" in msg
    assert len(FakeLnk.saved) == 2
    lnk = FakeLnk.saved[0]
    assert lnk.TargetPath == str(app / "Start Voicefork.bat")
    assert lnk.WorkingDirectory == str(app)
    assert lnk.IconLocation.endswith("icon.ico,0")
    assert lnk.WindowStyle == 7


def test_only_desktop(monkeypatch, tmp_path):
    fake_windows(monkeypatch, tmp_path)
    shortcut.create(desktop=True, start_menu=False)
    assert [l.path for l in FakeLnk.saved] == [str(tmp_path / "Desktop.lnk")]


def test_icon_is_shipped():
    ico = Path(shortcut.__file__).with_name("icon.ico")
    assert ico.is_file() and ico.read_bytes()[:4] == b"\x00\x00\x01\x00"   # ICO header


def test_other_platforms_are_harmless(monkeypatch):
    monkeypatch.setattr(shortcut.sys, "platform", "darwin")
    assert "only" in shortcut.create()


def test_no_powershell_or_scripts():
    src = Path(shortcut.__file__).read_text().lower()
    assert "subprocess" not in src and "\"powershell\"" not in src and "os.system" not in src


def test_missing_comtypes_says_how_to_fix(monkeypatch, tmp_path):
    fake_windows(monkeypatch, tmp_path)
    monkeypatch.setitem(sys.modules, "comtypes.client", None)     # import fails
    msg = shortcut.create()
    assert "comtypes" in msg and "pip install comtypes" in msg


# ---------------------------------------------------------------- Linux
def fake_linux(monkeypatch, tmp_path, with_desktop=True):
    app = tmp_path / "My Apps" / "voicefork"          # a space in the path on purpose
    app.mkdir(parents=True)
    (app / "start-voicefork.sh").write_text("#!/usr/bin/env bash\n")
    cfg, data = tmp_path / "cfg", tmp_path / "data"
    cfg.mkdir()
    desktop = tmp_path / "Escritorio"                 # translated Desktop folder, found via user-dirs.dirs
    if with_desktop:
        desktop.mkdir()
    (cfg / "user-dirs.dirs").write_text(f'XDG_DESKTOP_DIR="{desktop}"\n')
    monkeypatch.setenv("XDG_CONFIG_HOME", str(cfg))
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setattr(shortcut.sys, "platform", "linux")
    monkeypatch.setattr(shortcut, "APP_DIR", app)
    monkeypatch.setattr(shortcut, "LAUNCHER_SH", app / "start-voicefork.sh")
    monkeypatch.setattr(shortcut, "UNINSTALL_SH", app / "uninstall-voicefork.sh")
    monkeypatch.setattr(shortcut, "_install_icon", lambda: "voicefork")   # Qt isn't needed here
    return app, data, desktop


def test_linux_makes_menu_and_desktop_entries(monkeypatch, tmp_path):
    app, data, desktop = fake_linux(monkeypatch, tmp_path)
    msg = shortcut.create()
    assert "applications menu and desktop" in msg
    for path in (data / "applications" / "voicefork.desktop", desktop / "voicefork.desktop"):
        text = path.read_text()
        assert text.startswith("[Desktop Entry]\n")
        assert f'Exec="{app}/start-voicefork.sh"' in text          # quoted: the path has a space
        assert f"Path={app}" in text and "Icon=voicefork" in text and "Terminal=false" in text
        assert path.stat().st_mode & 0o111                           # executable
        assert "Actions=Uninstall;" in text and "[Desktop Action Uninstall]" in text
        assert f'Exec="{app}/uninstall-voicefork.sh"' in text


def test_linux_only_menu(monkeypatch, tmp_path):
    _app, data, desktop = fake_linux(monkeypatch, tmp_path)
    shortcut.create(desktop=False, start_menu=True)
    assert (data / "applications" / "voicefork.desktop").is_file()
    assert not (desktop / "voicefork.desktop").exists()


def test_linux_skips_a_desktop_that_does_not_exist(monkeypatch, tmp_path):
    _app, data, desktop = fake_linux(monkeypatch, tmp_path, with_desktop=False)
    shortcut.create()
    assert (data / "applications" / "voicefork.desktop").is_file()
    assert not desktop.exists()                                      # we don't invent a Desktop folder


def test_linux_missing_launcher_says_so(monkeypatch, tmp_path):
    app, *_ = fake_linux(monkeypatch, tmp_path)
    (app / "start-voicefork.sh").unlink()
    assert "start-voicefork.sh" in shortcut.create()


def test_desktop_exec_quoting():
    q = shortcut._desktop_quote
    assert q("/a b/c") == '"/a b/c"'
    assert q("/a/$HOME") == '"/a/\\\\$HOME"'      # $ is escaped, then the backslash is doubled for the file
    assert q("/50%/x") == '"/50%%/x"'


def test_launcher_scripts_are_shipped_and_executable():
    root = Path(shortcut.__file__).resolve().parent.parent
    for name in ("start-voicefork.sh", "fix_ai.sh", "uninstall-voicefork.sh"):
        f = root / name
        assert f.read_bytes().startswith(b"#!/usr/bin/env bash\n"), name    # LF, not CRLF
        assert b"\r" not in f.read_bytes(), name
