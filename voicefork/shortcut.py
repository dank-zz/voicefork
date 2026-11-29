"""Desktop and Start-menu shortcuts on Windows, so Voicefork opens like any other app.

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

import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
LAUNCHER = APP_DIR / "Start Voicefork.bat"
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
    """Make the shortcuts with Windows' own shortcut API (no scripts, no PowerShell)."""
    if sys.platform != "win32":
        return "Shortcuts are only made on Windows."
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
    where = " and ".join(str(p.parent) for p in made)
    return f"Voicefork shortcut added:\n  " + "\n  ".join(str(p) for p in made)
