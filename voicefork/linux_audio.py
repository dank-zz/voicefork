"""Linux virtual microphone: a PipeWire/PulseAudio null sink called 'voicefork_sink'.

Voicefork plays into the sink; its monitor ("Monitor of Voicefork") is what Discord,
OBS and games pick as a microphone - the Linux answer to VB-CABLE. On PipeWire this
goes through its PulseAudio layer (pactl), which every modern desktop ships; a plain
PulseAudio system works too. No GUI here on purpose, so it imports without PySide6 and
is easy to test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

SINK_NAME = "voicefork_sink"
DESCRIPTION = "Voicefork"  # what Discord/OBS show: "Monitor of Voicefork"
MODULE_ARGS = [
    f"sink_name={SINK_NAME}",
    f"sink_properties=device.description={DESCRIPTION}",
]


def is_linux() -> bool:
    return sys.platform.startswith("linux")


def have_pactl() -> bool:
    return shutil.which("pactl") is not None


def _run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=15)


def sink_exists() -> bool:
    """True if our null sink is already loaded."""
    if not have_pactl():
        return False
    try:
        r = _run(["pactl", "list", "short", "modules"])
    except Exception:  # noqa: BLE001
        return False
    return r.returncode == 0 and f"sink_name={SINK_NAME}" in r.stdout


def create_sink(log=lambda s: None) -> bool:
    """Load a null sink named voicefork_sink. Idempotent; returns True when it is present.

    No download and no reboot: PipeWire/PulseAudio makes the sink immediately. The sink
    lasts for this login session (it is not persisted across reboots on purpose).
    """
    if not is_linux():
        raise RuntimeError("Create virtual mic is Linux-only here.")
    if not have_pactl():
        raise RuntimeError(
            "pactl was not found. Install it - Debian/Ubuntu: "
            "sudo apt install pulseaudio-utils , Arch: sudo pacman -S libpulse - and try again.")
    if sink_exists():
        log("Virtual mic already set up.")
        return True
    log("Creating the virtual mic...")
    r = _run(["pactl", "load-module", "module-null-sink", *MODULE_ARGS])
    if r.returncode != 0:
        raise RuntimeError((r.stderr or "pactl could not create the sink").strip())
    if not sink_exists():
        raise RuntimeError("The virtual mic did not appear after creating it.")
    return True


def session_type() -> str:
    """'x11', 'wayland' or '' when unknown."""
    return (os.environ.get("XDG_SESSION_TYPE") or "").lower()


def hotkeys_supported() -> bool:
    """Global hotkeys use X11; Wayland blocks global key listening for security."""
    return session_type() != "wayland"
