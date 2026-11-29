# Voicefork installer

A proper Windows installer so users double-click `VoiceforkSetup.exe` instead of cloning
from GitHub and running a `.bat`. It fixes the long-standing onboarding pain:

- **No Python needed** — an embeddable Python 3.12 is bundled.
- **No GitHub needed** — one setup file.
- **Stable install location** (`%LOCALAPPDATA%\Programs\Voicefork`) — so the shortcut never
  points at a Downloads folder that moved, and an update doesn't restart first-time setup.
- **Real shortcuts at install time** — desktop + Start menu, with Voicefork's icon and the
  `voicefork.app` AppUserModelID (which also lines the taskbar icon up with the branded
  `Voicefork.exe`, not Python).
- **No admin required** — per-user install.

## What ships inside

The installer lays down, under the install folder:
- `python\` — the embeddable Python with the core deps (PySide6, numpy, scipy, sounddevice,
  soundfile, pynput, comtypes) pre-installed, plus the `voicefork` package in its
  `site-packages`.
- `python\Voicefork.exe` — a copy of the bundled `pythonw.exe` with Voicefork's icon; the
  shortcuts launch this with `-m voicefork gui`.
- `icon.ico`, `setup-ai.bat`, `requirements-ai.txt`.

**AI voices (PyTorch, ~3 GB) are not bundled** — too large for an installer. The wizard has
an optional "Install AI voice support now" checkbox, and `setup-ai.bat` sits in the install
folder to run (or re-run) any time. Effects, the soundboard and routing all work without it.

## Build it (on Windows)

Prerequisites:
1. **Inno Setup 6** — https://jrsoftware.org/isdl.php (gives you `ISCC.exe`).
2. Internet (the build downloads the embeddable Python, pip, rcedit).

Then, from this `installer\` folder:

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

It assembles `build\payload\` and compiles `dist\VoiceforkSetup-<version>.exe`. The version
is read from `voicefork\__init__.py`, so it always matches the app.

Options:
- `-PyVersion 3.12.8` — pick the embeddable Python version to bundle.
- `-NoCompile` — assemble the payload only (skip ISCC), e.g. to inspect it.

## Before publishing a build

- **Test on a clean Windows machine** (or a fresh user account) with no Python installed —
  that's the whole point. Confirm: install → desktop/Start shortcut appears → launches →
  taskbar shows the Voicefork icon → VB-CABLE first-run prompt works → effects work. Then
  tick "Install AI voice support" (or run `setup-ai.bat`) and confirm an AI voice loads.
- **Upload the setup .exe to VirusTotal** and keep the link for the release, same as the zip.
  (The installer is unsigned; a code-signing cert would remove SmartScreen warnings but needs
  a legal entity — tracked separately.)

## Notes

- This is additive: the existing `Start Voicefork.bat` flow for GitHub-zip users still works.
  The installer is just the friendlier front door.
- Updating: ship a new `VoiceforkSetup-<version>.exe`; running it installs over the top into
  the same stable folder. The in-app update bar still points users to the GitHub release.

— Dank (Voicefork)
