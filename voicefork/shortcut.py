"""Desktop and menu shortcuts, so Voicefork opens like any other app.

Linux: a freedesktop ".desktop" entry in the applications menu (and on the Desktop, if the
user has one) pointing at "start-voicefork.sh". Written as plain text files, no helper tools.

Windows:

Made with Windows' built-in shortcut API. The shortcut points at "Start Voicefork.bat"
(minimised), which keeps packages in step after an update and then opens the app without
a console window.

Folders are resolved with SHGetKnownFolderPath, not the legacy CSIDL call: with OneDrive's
Known Folder Move the real Desktop is redirected into OneDrive, and the old CSIDL path puts
the .lnk somewhere the user never sees ("shortcut never appeared"). Known folders follow the
redirection.

Run again any time with:  python -m voicefork shortcut   (e.g. after moving the folder)
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
LAUNCHER = APP_DIR / "Start Voicefork.bat"
LAUNCHER_SH = APP_DIR / "start-voicefork.sh"
UNINSTALL_SH = APP_DIR / "uninstall-voicefork.sh"
ICON = Path(__file__).resolve().parent / "icon.ico"
NAME = "Voicefork"

# Known-folder GUIDs (shlobj). Desktop and the user's Start-menu Programs folder.
_FOLDERID_Desktop = "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}"
_FOLDERID_Programs = "{A77F5D77-2E2B-44C3-A6A2-ABA601054A51}"


def _known_folder(guid_str: str) -> Path | None:
    """Resolve a known folder, honouring OneDrive redirection. None if unavailable."""
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD), ("Data4", ctypes.c_byte * 8)]

        def __init__(self, s):
            super().__init__()
            s = s.strip("{}")
            p = s.split("-")
            self.Data1 = int(p[0], 16)
            self.Data2 = int(p[1], 16)
            self.Data3 = int(p[2], 16)
            rest = bytes.fromhex(p[3] + p[4])
            self.Data4 = (ctypes.c_byte * 8)(*rest)

    ptr = ctypes.c_wchar_p()
    hr = ctypes.windll.shell32.SHGetKnownFolderPath(
        ctypes.byref(GUID(guid_str)), 0, None, ctypes.byref(ptr))
    try:
        if hr != 0 or not ptr.value:
            return None
        return Path(ptr.value)
    finally:
        if ptr.value:
            ctypes.windll.ole32.CoTaskMemFree(ptr)


def _legacy_folder(csidl: int) -> Path | None:
    """Fallback to the old CSIDL call if the known-folder lookup fails."""
    import ctypes
    from ctypes import wintypes
    buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
    if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf) == 0 and buf.value:
        return Path(buf.value)
    return None


def targets(desktop: bool = True, start_menu: bool = True) -> list[Path]:
    """Where the .lnk files go: the user's own Desktop and Start-menu Programs folders."""
    out = []
    for want, folderid, csidl in (
            (desktop, _FOLDERID_Desktop, 0x10),      # CSIDL_DESKTOPDIRECTORY
            (start_menu, _FOLDERID_Programs, 0x02)):  # CSIDL_PROGRAMS
        if not want:
            continue
        base = _known_folder(folderid) or _legacy_folder(csidl)
        if base:
            out.append(base / f"{NAME}.lnk")
    return out


def create(desktop: bool = True, start_menu: bool = True) -> str:
    """Make the shortcuts for this platform."""
    if sys.platform == "win32":
        return _create_windows(desktop, start_menu)
    if sys.platform.startswith("linux"):
        return _create_linux(desktop, start_menu)
    return "Shortcuts are only made on Windows and Linux."


# ---------------------------------------------------------------- Windows
def _create_windows(desktop: bool, start_menu: bool) -> str:
    """Make the shortcuts with Windows' own shortcut API (no scripts, no PowerShell)."""
    if not LAUNCHER.is_file():
        return f"Can't find {LAUNCHER.name} next to the app."
    try:
        from comtypes.client import CreateObject
    except ImportError:
        return ("Couldn't make the shortcut: the 'comtypes' package is missing. "
                "Start Voicefork with Start Voicefork.bat once (it installs it), "
                "or run:  .venv\\Scripts\\python -m pip install comtypes")

    places = targets(desktop, start_menu)
    if not places:
        return "Couldn't find your Desktop or Start-menu folder to put the shortcut in."
    try:
        shell = CreateObject("WScript.Shell", dynamic=True)
        made = []
        for lnk_path in places:
            lnk_path.parent.mkdir(parents=True, exist_ok=True)
            lnk = shell.CreateShortcut(str(lnk_path))
            lnk.TargetPath = str(LAUNCHER)
            lnk.WorkingDirectory = str(APP_DIR)
            lnk.IconLocation = f"{ICON},0"
            lnk.WindowStyle = 7          # minimised: no console flash
            lnk.Description = "Voicefork: free, open-source voice changer"
            lnk.Save()
            if lnk_path.is_file():       # confirm it actually landed
                made.append(lnk_path)
    except Exception as e:  # noqa: BLE001
        return f"Couldn't make the shortcut: {e}"
    if not made:
        return "Tried to make the shortcut but it didn't appear. Check Desktop permissions."
    labels = [n for n, on in (("desktop", desktop), ("Start menu", start_menu)) if on]
    return (f"Voicefork shortcut added to the {' and '.join(labels)}:\n  "
            + "\n  ".join(str(p) for p in made))


# ---------------------------------------------------------------- Linux
def _data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def _desktop_dir() -> Path:
    """The user's Desktop folder, from ~/.config/user-dirs.dirs (it can be renamed or translated)."""
    cfg = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "user-dirs.dirs"
    try:
        for line in cfg.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("XDG_DESKTOP_DIR="):
                value = line.split("=", 1)[1].strip().strip('"')
                return Path(value.replace("$HOME", str(Path.home())))
    except OSError:
        pass
    return Path.home() / "Desktop"


def linux_targets(desktop: bool = True, start_menu: bool = True) -> list[Path]:
    """Where the .desktop files go. The Desktop copy is skipped if the user has no Desktop folder."""
    out = []
    if start_menu:
        out.append(_data_home() / "applications" / "voicefork.desktop")
    if desktop and _desktop_dir().is_dir():
        out.append(_desktop_dir() / "voicefork.desktop")
    return out


def _desktop_quote(arg: str) -> str:
    """Quote one Exec= argument the way the Desktop Entry spec wants it."""
    quoted = '"' + "".join("\\" + c if c in '"`$\\' else c for c in arg) + '"'
    return quoted.replace("\\", "\\\\").replace("%", "%%")   # then the file-level escapes


def desktop_entry(icon: str) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={NAME}\n"
        "Comment=Free, open-source voice changer\n"
        f"Exec={_desktop_quote(str(LAUNCHER_SH))}\n"
        f"Path={APP_DIR}\n"
        f"Icon={icon}\n"
        "Terminal=false\n"
        "Categories=AudioVideo;Audio;\n"
        "Keywords=voice;changer;microphone;effects;soundboard;\n"
        "Actions=Uninstall;\n"
        "\n"
        "[Desktop Action Uninstall]\n"
        "Name=Uninstall Voicefork\n"
        f"Exec={_desktop_quote(str(UNINSTALL_SH))}\n"
        f"Icon={icon}\n"
    )


def _install_icon() -> str:
    """Menus want a PNG, the app ships an .ico: save its largest image into the user's icon theme.
    Returns the icon name to use, or a stock icon if Qt can't convert it."""
    fallback = "audio-input-microphone"
    try:
        from PySide6.QtGui import QImageReader
        reader = QImageReader(str(ICON))
        best = None
        for i in range(max(reader.imageCount(), 1)):
            reader.jumpToImage(i)
            img = reader.read()
            if not img.isNull() and (best is None or img.width() > best.width()):
                best = img
        if best is None:
            return fallback
        out = _data_home() / "icons" / "hicolor" / "256x256" / "apps" / "voicefork.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        if not best.scaled(256, 256).save(str(out), "PNG"):
            return fallback
        return "voicefork"
    except Exception:  # noqa: BLE001 - a missing icon must never stop the shortcut
        return fallback


def _create_linux(desktop: bool, start_menu: bool) -> str:
    if not LAUNCHER_SH.is_file():
        return f"Can't find {LAUNCHER_SH.name} next to the app."
    paths = linux_targets(desktop, start_menu)
    if not paths:
        return "Couldn't find a place for the shortcut (no applications folder or Desktop)."
    text = desktop_entry(_install_icon())
    try:
        for path in paths:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            path.chmod(0o755)    # some desktops only show .desktop files on the Desktop if they're executable
    except OSError as e:
        return f"Couldn't make the shortcut: {e}"
    where = " and ".join(("applications menu" if p.parent.name == "applications" else "desktop") for p in paths)
    msg = f"Voicefork shortcut added to your {where}."
    if any(p.parent.name != "applications" for p in paths):
        msg += " If the desktop icon shows a warning, right-click it and choose Allow Launching."
    return msg
