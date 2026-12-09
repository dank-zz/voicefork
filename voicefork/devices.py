"""Finding the real microphone and the virtual cable.

On Windows the output goes to VB-CABLE's playback side ("CABLE Input");
Discord/OBS/games then pick its recording side ("CABLE Output") as the mic.
We prefer the WASAPI host API: lowest latency of the non-exclusive APIs and,
with auto_convert, it resamples for us so device rates never have to match.

On Linux (PulseAudio or PipeWire) there is no cable to install: Voicefork makes a
null sink with `pactl` and a "Voicefork-Mic" source on top of it. PortAudio only lists
ALSA devices there, and individual sinks are not among them, so the output stream is
opened on ALSA's "pulse" device and sent to the sink with PULSE_SINK (see output_route).
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys

import sounddevice as sd

IS_LINUX = sys.platform.startswith("linux")
LINUX_SINK = "voicefork_sink"        # what Voicefork plays into
LINUX_SOURCE = "voicefork_mic"       # what Discord/OBS pick as the microphone
LINUX_OUT_LABEL = "Voicefork virtual mic"   # how the sink is named in the output list
LINUX_DEFAULT_MIC = "System default microphone"
LINUX_DEFAULT_OUT = "System default output"

PREFERRED_HOSTAPIS = {
    "win32": ["Windows WASAPI", "MME"],
    "darwin": ["Core Audio"],
    "linux": ["PulseAudio", "JACK Audio Connection Kit", "ALSA"],
}
CABLE_NAMES = ["CABLE Input", "VB-Audio Virtual Cable", "BlackHole", "voicefork_sink"]
# anything that acts as a virtual mic when we play into it (other cables count too)
VIRTUAL_HINTS = CABLE_NAMES + ["Virtual Audio Cable", "Voicemeeter", "VoiceMeeter", LINUX_OUT_LABEL]


def is_virtual(name: str) -> bool:
    n = (name or "").lower()
    return any(h.lower() in n for h in VIRTUAL_HINTS)


# Linux: PCMs that route through PipeWire/PulseAudio instead of grabbing the sound
# card exclusively. Opening a raw ALSA "hw:" device while PipeWire owns the card fails
# with PaErrorCode -9985 (device unavailable), so prefer these shared PCMs for capture.
LINUX_SHARED_PCMS = ("pulse", "pipewire", "default")   # "pulse" first: it honours PULSE_SOURCE / PULSE_SINK


def _linux_shared_device(devices, channel_key: str):
    """Index of the first shared PipeWire/Pulse PCM with the given channels, or None."""
    for want in LINUX_SHARED_PCMS:
        for i, d in enumerate(devices):
            name = (d["name"] or "").lower()
            if d[channel_key] > 0 and (name == want or name.startswith(want + ":")
                                       or name.startswith(want + " ")):
                return i
    return None


def has_virtual_cable(devices) -> bool:
    """True if some playback device is a virtual cable (other apps can then hear us as a mic)."""
    return any(d["max_output_channels"] > 0 and is_virtual(d["name"]) for d in devices)


def virtual_mic_ready(devices) -> bool:
    """A virtual cable is listed, or (Linux) the Voicefork sink exists in PulseAudio/PipeWire."""
    return has_virtual_cable(devices) or linux_sink_exists()


# ---- Linux: PulseAudio / PipeWire (via pactl) -------------------------------
_route_sink: str | None = None      # PulseAudio sink the engine's output goes to (None = default)
_route_source: str | None = None    # PulseAudio source the engine's microphone reads (None = default)


def _pactl(*args: str) -> tuple[bool, str]:
    """Run pactl. Returns (ok, output-or-error). Works on PipeWire too (pipewire-pulse)."""
    if shutil.which("pactl") is None:
        return False, "pactl not found"
    try:
        r = subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=8)
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    if r.returncode != 0:
        return False, (r.stderr or r.stdout).strip()
    return True, r.stdout.strip()


def _pactl_names(kind: str) -> list[str]:
    """Names of the sinks or sources pactl knows about (`kind` is 'sinks' or 'sources')."""
    ok, out = _pactl("list", "short", kind)
    if not ok:
        return []
    return [cols[1] for cols in (line.split("\t") for line in out.splitlines()) if len(cols) > 1]


def linux_sink_exists() -> bool:
    return IS_LINUX and LINUX_SINK in _pactl_names("sinks")


def create_linux_virtual_mic() -> tuple[bool, str]:
    """Make the null sink and a microphone entry on top of it. Safe to repeat.
    Lasts until the sound server restarts (log out / reboot); the README shows how to keep it."""
    if not IS_LINUX:
        return False, "This is only needed on Linux."
    if shutil.which("pactl") is None:
        return False, ("Couldn't find the 'pactl' command. Install it and try again "
                       "(Debian/Ubuntu/Fedora: pulseaudio-utils, Arch: libpulse).")
    if LINUX_SINK not in _pactl_names("sinks"):
        ok, out = _pactl("load-module", "module-null-sink", f"sink_name={LINUX_SINK}",
                         "sink_properties=device.description=Voicefork")
        if not ok:
            return False, f"Couldn't create the virtual output: {out}"
    if LINUX_SOURCE not in _pactl_names("sources"):
        ok, _out = _pactl("load-module", "module-remap-source", f"master={LINUX_SINK}.monitor",
                          f"source_name={LINUX_SOURCE}", "source_properties=device.description=Voicefork-Mic")
        if not ok:
            return True, ("Created the virtual output, but not a separate microphone entry. "
                          "In Discord/OBS pick \"Monitor of Voicefork\" as the microphone.")
    return True, "Virtual mic created. In Discord/OBS pick \"Voicefork-Mic\" as the microphone."


def linux_pulse_device(need_input: bool = False) -> int | None:
    """PortAudio index of ALSA's "pulse" device: the one that honours PULSE_SINK / PULSE_SOURCE. None if
    missing (install the ALSA PulseAudio plugin: libasound2-plugins / pulseaudio-alsa / alsa-plugins-pulseaudio)."""
    for i, d in enumerate(sd.query_devices()):
        if d["name"].lower() == "pulse" and d["max_output_channels"] > 0 \
                and (d["max_input_channels"] > 0 or not need_input):
            return i
    return None


def set_output_sink(name: str | None) -> None:
    """Remember which PulseAudio/PipeWire sink the next engine stream should play into
    (None = the system default). Ignored off Linux."""
    global _route_sink
    _route_sink = name if IS_LINUX else None


def set_input_source(name: str | None) -> None:
    """Same for the microphone: which PulseAudio/PipeWire source the next engine stream reads
    (None = the system default microphone). Ignored off Linux."""
    global _route_source
    _route_source = name if IS_LINUX else None


@contextlib.contextmanager
def stream_route(sink: str | None = None, source: str | None = None):
    """Wrap opening AND starting an audio stream. On Linux this sets PULSE_SINK / PULSE_SOURCE while
    the stream connects, so that stream (and only that one) uses the chosen sink / source. A no-op
    everywhere else and when nothing was chosen. PULSE_SINK and PULSE_SOURCE are read when the stream
    connects, so streams opened outside the block are not affected."""
    wanted = {k: v for k, v in (("PULSE_SINK", sink), ("PULSE_SOURCE", source)) if v}
    if not wanted or not IS_LINUX:
        yield
        return
    old = {k: os.environ.get(k) for k in wanted}
    os.environ.update(wanted)
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def output_route():
    """stream_route() with the devices the user picked (set_output_sink / set_input_source).
    The engines wrap opening their stream in this."""
    return stream_route(_route_sink, _route_source)


def parse_pactl_devices(kind: str, text: str) -> list[tuple[str, str]]:
    """[(name, description)] from `pactl --format=json list <kind>` output; kind is 'sinks' or 'sources'.
    Leaves out monitors ("Monitor of ...") and Voicefork's own devices: the user wants real hardware."""
    out = []
    for d in json.loads(text):
        name = d.get("name", "")
        if not name or name in (LINUX_SINK, LINUX_SOURCE) or name.endswith(".monitor") or d.get("monitor_of_sink"):
            continue
        out.append((name, d.get("description") or name))
    return out


def linux_audio_devices(kind: str) -> list[tuple[str, str]]:
    """The real microphones ('sources') or outputs ('sinks') of the sound server, by their proper names."""
    ok, out = _pactl("--format=json", "list", kind)
    if ok:
        try:
            return parse_pactl_devices(kind, out)
        except (ValueError, AttributeError):
            pass
    # older pactl without JSON: names only
    return [(n, n) for n in _pactl_names(kind)
            if n not in (LINUX_SINK, LINUX_SOURCE) and not n.endswith(".monitor")]


def linux_device_lists() -> dict | None:
    """What the device pickers should offer on Linux, or None to use PortAudio's own list.
    Needs ALSA's "pulse" device (the way in to PulseAudio/PipeWire) and a working pactl."""
    if not IS_LINUX:
        return None
    pulse = linux_pulse_device(need_input=True)
    if pulse is None:
        return None
    sources, sinks = linux_audio_devices("sources"), linux_audio_devices("sinks")
    if not sources and not sinks:
        return None
    return {"pulse": pulse, "sources": sources, "sinks": sinks}


def changes(before: list[str], after: list[str]) -> tuple[list[str], list[str]]:
    """(plugged in, unplugged) device names between two scans, in listing order."""
    return [n for n in after if n not in before], [n for n in before if n not in after]


def resolve(index: int | None, name: str) -> int | None:
    """The device's index *now*. PortAudio renumbers devices whenever the list is re-read (a headset
    plugged in, a driver waking up), so an index picked earlier can point at nothing or at another
    device ("Error querying device 23", then a hard crash). Look it up again by name.
    Linux lists the sound server's devices under ALSA's "pulse" index, so it is left alone there."""
    if index is None or IS_LINUX or not name:
        return index
    devs = sd.query_devices()
    try:
        if devs[index]["name"] == name:
            return index
    except (IndexError, TypeError, sd.PortAudioError):
        pass
    pref = preferred_hostapi()
    for i, d in enumerate(devs):
        if d["name"] == name and (pref is None or d["hostapi"] == pref):
            return i
    for i, d in enumerate(devs):
        if d["name"] == name:
            return i
    raise RuntimeError(f"The audio device \"{name}\" isn't available any more. Plug it back in, "
                       "or pick another one in Settings, then try again.")


def rescan() -> None:
    """Make PortAudio list devices again (e.g. after installing a cable) without restarting."""
    sd._terminate()
    sd._initialize()


# One-time setup per platform: (what to install, download page, steps)
SETUP = {
    "win32": ("VB-CABLE", "https://vb-audio.com/Cable/", [
        "Download VB-CABLE (free) and unzip it.",
        "Right-click VBCABLE_Setup_x64.exe → Run as administrator → Install Driver.",
        "Restart your PC.",
        "Open Voicefork: the output is set to \"CABLE Input\" automatically.",
        "In Discord: Settings → Voice & Video → Input Device → \"CABLE Output\". "
        "Turn off Discord's noise suppression (Krisp), it fights the effects.",
    ]),
    "darwin": ("BlackHole", "https://existential.audio/blackhole/", [
        "Install BlackHole 2ch (free), or run: brew install blackhole-2ch",
        "Restart Voicefork: the output is set to \"BlackHole 2ch\" automatically.",
        "In Discord: Settings → Voice & Video → Input Device → \"BlackHole 2ch\".",
    ]),
    "linux": ("The Voicefork virtual mic", "https://wiki.archlinux.org/title/PipeWire", [
        "Click \"Create virtual mic\" below (works on PulseAudio and PipeWire; no driver or restart needed).",
        "Back in Voicefork, the output is set to \"Voicefork virtual mic\". Hit Go live.",
        "In Discord/OBS: pick \"Voicefork-Mic\" as the microphone (or \"Monitor of Voicefork\" if it isn't listed). "
        "Turn off Discord's noise suppression (Krisp), it fights the effects.",
        "It goes away when you log out or reboot: click the button again next time, "
        "or see the README to make it permanent.",
    ]),
}


def setup_info(platform: str = sys.platform):
    return SETUP.get(platform, SETUP["linux"])


def hostapi_name(index: int) -> str:
    return sd.query_hostapis(index)["name"]


def preferred_hostapi() -> int | None:
    names = PREFERRED_HOSTAPIS.get(sys.platform, [])
    apis = sd.query_hostapis()
    for want in names:
        for i, api in enumerate(apis):
            if api["name"] == want:
                return i
    return None


def list_devices() -> None:
    pref = preferred_hostapi()
    print(f"{'#':>3}  {'in':>2} {'out':>3}  {'host API':<16} name")
    for i, d in enumerate(sd.query_devices()):
        star = "*" if d["hostapi"] == pref else " "
        print(f"{i:>3}{star} {d['max_input_channels']:>2} {d['max_output_channels']:>3}  "
              f"{hostapi_name(d['hostapi'])[:16]:<16} {d['name']}")
    print("\n* = preferred host API. Use --input / --output with a number or part of a name.")


def find_device(query: str | int | None, kind: str) -> int:
    """kind is 'input' or 'output'. query: index, name substring, or None for a sensible default."""
    devices = sd.query_devices()
    pref = preferred_hostapi()
    ch_key = "max_input_channels" if kind == "input" else "max_output_channels"

    if query is not None and str(query).isdigit():
        idx = int(query)
        if devices[idx][ch_key] < 1:
            raise SystemExit(f"device {idx} has no {kind} channels")
        return idx

    def matches(names: list[str]) -> list[int]:
        hits = [i for i, d in enumerate(devices)
                if d[ch_key] > 0 and any(n.lower() in d["name"].lower() for n in names)]
        hits.sort(key=lambda i: devices[i]["hostapi"] != pref)  # preferred host API first
        return hits

    if query is not None:
        hits = matches([str(query)])
        if not hits:
            raise SystemExit(f"no {kind} device matching {query!r}. Run: python -m voicefork devices")
        return hits[0]

    if kind == "output":
        if linux_sink_exists():
            idx = linux_pulse_device()
            if idx is not None:
                set_output_sink(LINUX_SINK)
                return idx
        hits = matches(CABLE_NAMES)
        if not hits:
            if IS_LINUX:
                raise SystemExit(
                    "No virtual mic found. Create one with the app's \"Create virtual mic\" button, or run:\n"
                    f"  pactl load-module module-null-sink sink_name={LINUX_SINK}\n"
                    "(the ALSA \"pulse\" device must also exist: install libasound2-plugins / "
                    "pulseaudio-alsa). Or pass --output explicitly.")
            raise SystemExit(
                "No virtual cable found. Install VB-CABLE (https://vb-audio.com/Cable/), reboot, "
                "or pass --output explicitly.")
        return hits[0]

    if kind == "input" and sys.platform.startswith("linux"):
        shared = _linux_shared_device(devices, "max_input_channels")
        if shared is not None:
            return shared
    if pref is not None:
        idx = sd.query_hostapis(pref)["default_input_device"]
        if idx >= 0:
            return idx
    return sd.default.device[0]


def wasapi_settings(device: int):
    """Shared-mode WASAPI with automatic sample-rate/channel conversion, else None."""
    if hostapi_name(sd.query_devices(device)["hostapi"]) == "Windows WASAPI":
        return sd.WasapiSettings(auto_convert=True)
    return None


# --- One-click VB-CABLE install (Windows) -------------------------------------
# We download VB-Audio's official driver pack on demand and run their own setup;
# we never re-host their binary, so this is use-not-redistribution. VB-CABLE is
# free donationware by VB-Audio (https://vb-audio.com/Cable/). A kernel audio
# driver needs admin rights and, by Windows design, a one-time "install this
# device software?" trust prompt that cannot be suppressed; a reboot follows.
CABLE_PACK_URL = "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack46.zip"


def install_cable(log=lambda s: None) -> bool:
    """Download VB-CABLE's official pack, unzip it, and launch its setup elevated.

    Returns True once the installer has been started. The driver install itself,
    the Windows trust prompt and the reboot all happen outside this process, so a
    True return means "handed off to VB-CABLE's setup", not "installed". Windows
    only; raises RuntimeError elsewhere or if the handoff fails.
    """
    if sys.platform != "win32":
        raise RuntimeError("Automatic install is Windows-only. Use the Download button instead.")
    import ctypes
    import os
    import tempfile
    import urllib.request
    import zipfile

    tmp = tempfile.mkdtemp(prefix="voicefork_cable_")
    zip_path = os.path.join(tmp, "vbcable.zip")

    log("Downloading VB-CABLE…")
    urllib.request.urlretrieve(CABLE_PACK_URL, zip_path)  # VB-Audio's own server

    log("Extracting…")
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(tmp)

    # 64-bit setup on 64-bit Python, else the 32-bit one; fall back to whatever shipped.
    exe = "VBCABLE_Setup_x64.exe" if sys.maxsize > 2 ** 32 else "VBCABLE_Setup.exe"
    setup = os.path.join(tmp, exe)
    if not os.path.exists(setup):
        cands = [f for f in os.listdir(tmp)
                 if f.lower().startswith("vbcable_setup") and f.lower().endswith(".exe")]
        if not cands:
            raise RuntimeError("Setup program not found in the VB-CABLE download.")
        setup = os.path.join(tmp, cands[0])

    log("Starting the installer — accept the Windows prompt…")
    # ShellExecute 'runas' → UAC elevation; "-i -h" = install with VB-CABLE's own UI hidden.
    # (The separate Windows driver-trust dialog still shows; that one is not suppressible.)
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", setup, "-i -h", tmp, 1)
    if rc <= 32:  # <=32 is a ShellExecute error (e.g. 1223 path = user declined the admin prompt)
        raise RuntimeError(
            "Couldn't start the installer — the admin prompt may have been declined. "
            "You can use the Download button and run it manually instead.")
    return True
