"""uninstall-voicefork.sh, run for real against a fake home folder and a fake pactl."""
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs bash")


@pytest.fixture
def box(tmp_path):
    home, app, bindir = tmp_path / "home", tmp_path / "app", tmp_path / "bin"
    for d in (home / ".local/share/applications", home / "Desktop", home / ".voicefork", home / ".config/voicefork",
              app / ".venv/bin", bindir):
        d.mkdir(parents=True)
    for name in ("start-voicefork.sh", "uninstall-voicefork.sh"):
        shutil.copy(ROOT / name, app / name)
    shutil.copytree(ROOT / "voicefork", app / "voicefork", ignore=shutil.ignore_patterns("__pycache__"))
    (app / "install-log.txt").write_text("log")
    entry = f'[Desktop Entry]\nExec="{app}/start-voicefork.sh"\n'
    (home / ".local/share/applications/voicefork.desktop").write_text(entry)
    (home / "Desktop/voicefork.desktop").write_text(entry)
    (home / "Desktop/other.desktop").write_text('Exec="/usr/bin/other"\n')
    (home / "Desktop/voicefork.desktop.mine").write_text("keep")
    (home / ".voicefork/voice.bin").write_text("my voice")
    pactl = bindir / "pactl"
    pactl.write_text(
        '#!/bin/sh\n'
        'if [ "$1 $2 $3" = "list short modules" ]; then\n'
        "  printf '5\\tmodule-null-sink\\tsink_name=voicefork_sink\\n"
        "6\\tmodule-remap-source\\tsource_name=voicefork_mic\\n9\\tmodule-other\\tx\\n'\n"
        'elif [ "$1" = unload-module ]; then echo "$2" >> "$FAKE_LOG"; fi\n')
    pactl.chmod(pactl.stat().st_mode | stat.S_IXUSR)
    env = {**os.environ, "HOME": str(home), "PATH": f"{bindir}:{os.environ['PATH']}", "FAKE_LOG": str(tmp_path / "log")}
    for k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME"):
        env.pop(k, None)
    return home, app, env, tmp_path / "log"


def run(app, env, *args):
    return subprocess.run(["bash", str(app / "uninstall-voicefork.sh"), *args], env=env, text=True,
                          stdin=subprocess.DEVNULL, capture_output=True, timeout=60)


def test_yes_removes_app_but_keeps_user_files(box):
    home, app, env, log = box
    r = run(app, env, "--yes")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not app.exists()
    assert not (home / ".local/share/applications/voicefork.desktop").exists()
    assert not (home / "Desktop/voicefork.desktop").exists()
    assert (home / "Desktop/other.desktop").exists() and (home / "Desktop/voicefork.desktop.mine").exists()
    assert (home / ".voicefork/voice.bin").read_text() == "my voice"       # voices survive
    assert log.read_text().split() == ["6", "5"]                            # mic unloaded before the sink, others untouched


def test_purge_data_and_keep_folder(box):
    home, app, env, _ = box
    r = run(app, env, "--yes", "--purge-data", "--keep-folder")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not (home / ".voicefork").exists() and not (home / ".config/voicefork").exists()
    assert app.is_dir() and not (app / ".venv").exists() and not (app / "install-log.txt").exists()


def test_a_foreign_shortcut_is_left_alone(box):
    home, app, env, _ = box
    (home / "Desktop/voicefork.desktop").write_text('Exec="/somewhere/else/start-voicefork.sh"\n')
    run(app, env, "--yes", "--keep-folder")
    assert (home / "Desktop/voicefork.desktop").exists()


def test_without_a_terminal_and_without_yes_nothing_is_deleted(box):
    _home, app, env, _ = box
    env = {**env, "VF_SHOWN": "1", "PATH": f"{app.parent / 'bin'}:/usr/bin:/bin"}   # no terminal emulators can be found
    r = run(app, env)
    assert r.returncode == 1 and "--yes" in r.stdout
    assert (app / ".venv").is_dir()


def test_refuses_outside_a_voicefork_folder(tmp_path):
    shutil.copy(ROOT / "uninstall-voicefork.sh", tmp_path / "uninstall-voicefork.sh")
    r = subprocess.run(["bash", str(tmp_path / "uninstall-voicefork.sh"), "--yes"], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL)
    assert r.returncode == 1 and "doesn't look like a Voicefork folder" in r.stdout
    assert (tmp_path / "uninstall-voicefork.sh").exists()


def test_unknown_option_is_rejected(box):
    _h, app, env, _ = box
    assert run(app, env, "--bogus").returncode == 2
