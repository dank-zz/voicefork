"""python -m voicefork diagnose: finds out, step by step, why there is no sound.

It tests each link of the chain on THIS computer and prints a report (also saved to
diagnose-report.txt) that can be sent along with a bug report:

  1. which audio devices PortAudio and the sound server (PulseAudio/PipeWire) offer
  2. whether a test tone really lands in the Voicefork virtual mic (Linux)
  3. whether each microphone delivers sound while you talk
  4. whether the real engine runs: audio blocks arrive, no dropouts, input and output levels
"""
from __future__ import annotations

import os
import platform
import re
import sys
import time
from pathlib import Path

import numpy as np

from . import devices

SR = 48000


# ------------------------------------------------------------------ pure helpers (tested without audio)
def parse_sink_inputs(text: str) -> list[dict]:
    """The playing streams from `pactl list sink-inputs`: [{'id', 'sink' (id), 'pid', 'app'}]."""
    out = []
    for block in re.split(r"(?m)^Sink Input #", text)[1:]:
        ident = re.match(r"(\d+)", block)
        sink = re.search(r"(?m)^\s*Sink:\s*(\d+)", block)
        pid = re.search(r'application\.process\.id\s*=\s*"(\d+)"', block)
        app = re.search(r'application\.name\s*=\s*"([^"]*)"', block)
        out.append({"id": int(ident.group(1)) if ident else None,
                    "sink": int(sink.group(1)) if sink else None,
                    "pid": pid.group(1) if pid else None,
                    "app": app.group(1) if app else ""})
    return out


def parse_short_ids(text: str) -> dict[int, str]:
    """{id: name} from `pactl list short sinks|sources`."""
    out = {}
    for line in text.splitlines():
        cols = line.split("\t")
        if len(cols) > 1 and cols[0].isdigit():
            out[int(cols[0])] = cols[1]
    return out


def tone_strength(samples, sr: int = SR, freq: float = 440.0) -> float:
    """The share (0..1) of the last second's signal power that sits at `freq`. A clean test tone is close to 1;
    speech, room noise, silence or some other tone stay near 0. That tells "the tone came through the
    virtual mic" from "we recorded the real microphone"."""
    x = np.asarray(samples, dtype=np.float64)
    if len(x) < sr // 4:
        return 0.0
    x = x[-sr:]
    power = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
    total = float(power.sum())
    if total <= 0:
        return 0.0
    k = int(round(freq * len(x) / sr))
    return float(power[max(k - 3, 0):k + 4].sum() / total)


def level_bar(peak: float, width: int = 24) -> str:
    db = 20 * np.log10(max(peak, 1e-5))
    n = int(max(0, min(1, (db + 60) / 60)) * width)
    return "#" * n + "." * (width - n)


class Report:
    """Prints as it goes and keeps everything for the file."""

    def __init__(self):
        self.lines: list[str] = []
        self.problems: list[str] = []

    def say(self, text: str = "") -> None:
        print(text, flush=True)
        self.lines.append(text)

    def ok(self, text: str) -> None:
        self.say(f"  [ OK ]  {text}")

    def bad(self, text: str, fix: str = "") -> None:
        self.say(f"  [FAIL]  {text}")
        self.problems.append(f"{text}" + (f"\n      -> {fix}" if fix else ""))
        if fix:
            self.say(f"          -> {fix}")

    def info(self, text: str) -> None:
        self.say(f"          {text}")

    def head(self, text: str) -> None:
        self.say("")
        self.say(f"== {text}")


# ------------------------------------------------------------------ the steps
def system(r: Report) -> None:
    import sounddevice as sd
    r.head("System")
    r.info(f"{platform.platform()}   Python {platform.python_version()}")
    if devices.IS_LINUX:
        r.info(f"desktop: {os.environ.get('XDG_CURRENT_DESKTOP', '?')}   "
               f"session: {os.environ.get('XDG_SESSION_TYPE', '?')}")
    try:
        r.info(f"sounddevice {sd.__version__}   {sd.get_portaudio_version()[1]}")
    except Exception as e:  # noqa: BLE001
        r.info(f"sounddevice: {e}")


def portaudio_devices(r: Report) -> None:
    import sounddevice as sd
    r.head("Audio devices as PortAudio sees them")
    for i, d in enumerate(sd.query_devices()):
        r.info(f"{i:>3}  in {d['max_input_channels']:>2}  out {d['max_output_channels']:>2}  "
               f"{devices.hostapi_name(d['hostapi'])[:8]:<8} {d['name']}")
    try:
        r.info(f"defaults: input {sd.default.device[0]}, output {sd.default.device[1]}")
    except Exception:  # noqa: BLE001
        pass


def sound_server(r: Report) -> dict:
    """Linux: what PulseAudio/PipeWire has. Returns what later steps need."""
    r.head("Sound server (pactl)")
    found = {"pulse": devices.linux_pulse_device(need_input=True), "sink": False, "source": False}
    ok, info = devices._pactl("info")
    if not ok:
        r.bad(f"pactl doesn't work: {info}",
              "install it (Debian/Ubuntu/Fedora: pulseaudio-utils, Arch: libpulse) and make sure PipeWire "
              "or PulseAudio is running")
        return found
    for line in info.splitlines():
        if line.split(":")[0] in ("Server Name", "Default Sink", "Default Source"):
            r.info(line.strip())
    sinks = devices._pactl_names("sinks")
    sources = devices._pactl_names("sources")
    r.info("sinks:   " + ", ".join(sinks))
    r.info("sources: " + ", ".join(sources))
    if found["pulse"] is None:
        r.bad("PortAudio has no \"pulse\" device",
              "install the ALSA PulseAudio plugin: libasound2-plugins (Debian/Ubuntu/Mint), "
              "alsa-plugins-pulseaudio (Fedora), pulseaudio-alsa (Arch)")
    else:
        r.ok(f"PortAudio's \"pulse\" device is #{found['pulse']}")
    found["sink"] = devices.LINUX_SINK in sinks
    found["source"] = devices.LINUX_SOURCE in sources
    if found["sink"]:
        r.ok(f"virtual output \"{devices.LINUX_SINK}\" exists")
    else:
        r.bad("the Voicefork virtual mic doesn't exist (it is lost on logout/reboot)",
              "click \"Create virtual mic\" in the app, or run:  python -m voicefork linux-mic")
    if found["sink"] and not found["source"]:
        r.info(f"no \"{devices.LINUX_SOURCE}\" microphone entry: apps must use \"Monitor of Voicefork\"")
    return found


def loopback_test(r: Report, found: dict) -> None:
    """Play a tone into the Voicefork sink and record it back from the virtual microphone."""
    import sounddevice as sd
    r.head("Virtual mic loop test: tone -> Voicefork sink -> Voicefork-Mic")
    if found["pulse"] is None or not found["sink"]:
        r.info("skipped (needs the \"pulse\" device and the virtual mic)")
        return
    pulse = found["pulse"]
    source = devices.LINUX_SOURCE if found["source"] else f"{devices.LINUX_SINK}.monitor"
    n = [0]
    rec: list[np.ndarray] = []

    def play(outdata, frames, _t, _s):
        t = (np.arange(frames) + n[0]) / SR
        outdata[:] = (0.3 * np.sin(2 * np.pi * 440 * t))[:, None]
        n[0] += frames

    def capture(indata, _f, _t, _s):
        rec.append(indata[:, 0].copy())
    try:
        with devices.stream_route(sink=devices.LINUX_SINK):
            out = sd.OutputStream(device=pulse, samplerate=SR, channels=2, dtype="float32", callback=play)
            out.start()
        with devices.stream_route(source=source):
            inp = sd.InputStream(device=pulse, samplerate=SR, channels=1, dtype="float32", callback=capture)
            inp.start()
    except Exception as e:  # noqa: BLE001
        r.bad(f"couldn't open the test streams: {e}")
        return
    time.sleep(1.5)
    ok1, text = devices._pactl("list", "sink-inputs")
    ok2, short = devices._pactl("list", "short", "sinks")
    time.sleep(1.5)
    for s in (out, inp):
        s.stop()
        s.close()
    if ok1 and ok2:
        names = parse_short_ids(short)
        mine = [s for s in parse_sink_inputs(text) if s["pid"] == str(os.getpid())]
        landed = [names.get(s["sink"], f"sink #{s['sink']}") for s in mine]
        if not mine:
            r.info("couldn't find the test tone among the playing streams")
        elif devices.LINUX_SINK in landed:
            r.ok(f"the test tone went into \"{devices.LINUX_SINK}\"")
        else:
            r.bad(f"the test tone went to \"{', '.join(landed)}\", not into \"{devices.LINUX_SINK}\"",
                  "PULSE_SINK was ignored by the sound server: Voicefork can't route its output "
                  "(send this report)")
    heard = np.concatenate(rec) if rec else np.zeros(0, np.float32)
    peak = float(np.max(np.abs(heard))) if len(heard) else 0.0
    strength = tone_strength(heard)
    r.info(f"level read back from \"{source}\": {level_bar(peak)} {peak:.3f}   test tone share: {strength:.0%}")
    if peak > 0.02 and strength > 0.5:
        r.ok("the virtual mic carries the test tone: Discord/OBS can hear what Voicefork plays into it")
    elif peak > 0.02:
        r.bad("the virtual mic delivered sound, but not our test tone",
              "the recording came from somewhere else (a real microphone?): Voicefork can't route its "
              "microphone/output on this sound server (send this report)")
    else:
        r.bad("nothing came out of the virtual mic",
              "the tone didn't reach it: see the lines above (wrong sink, or the microphone entry is broken)")


def mic_test(r: Report, found: dict, seconds: float = 4.0) -> None:
    """Which microphones actually deliver sound while the user talks?"""
    import sounddevice as sd
    r.head("Microphone test")
    pulse = found.get("pulse")
    if pulse is None:
        r.info("skipped (needs the \"pulse\" device)")
        return
    targets = [("system default microphone", None)] + [
        (desc, name) for name, desc in devices.linux_audio_devices("sources")][:5]
    peaks, streams = {}, []

    def make(label):
        peaks[label] = 0.0

        def cb(indata, _f, _t, _s):
            peaks[label] = max(peaks[label], float(np.max(np.abs(indata))))
        return cb
    for label, name in targets:
        try:
            with devices.stream_route(source=name):
                s = sd.InputStream(device=pulse, samplerate=SR, channels=1, dtype="float32", callback=make(label))
                s.start()
            streams.append(s)
        except Exception as e:  # noqa: BLE001
            r.bad(f"couldn't open \"{label}\": {e}")
    r.say(f"          >>> SAY SOMETHING NOW (about {int(seconds)} seconds) <<<")
    time.sleep(seconds)
    for s in streams:
        s.stop()
        s.close()
    for label, peak in peaks.items():
        r.info(f"{label[:44]:<44} {level_bar(peak)} {peak:.3f}")
    heard = [k for k, v in peaks.items() if v > 0.01]
    if heard:
        r.ok("sound was picked up by: " + ", ".join(heard))
    else:
        r.bad("no microphone picked up anything",
              "unmute the microphone / raise its volume in your system's Audio settings, or speak louder")


def engine_test(r: Report, found: dict, seconds: float = 3.0) -> None:
    """Run the real VoiceEngine the way Go live does and look at the numbers."""
    r.head("Engine test (the same stream Go live opens)")
    from .engine import VoiceEngine
    if devices.IS_LINUX:
        if found.get("pulse") is None:
            r.info("skipped (needs the \"pulse\" device)")
            return
        inp = out = found["pulse"]
        devices.set_output_sink(devices.LINUX_SINK if found["sink"] else None)
        devices.set_input_source(None)
    else:
        inp, out = devices.find_device(None, "input"), devices.find_device(None, "output")
    eng = VoiceEngine(inp, out)
    try:
        eng.start()
    except Exception as e:  # noqa: BLE001
        r.bad(f"the engine couldn't start: {e}")
        return
    r.say("          >>> keep talking <<<")
    time.sleep(seconds)
    cb, xr, pin, pout = eng.callbacks, eng.xruns, eng.peak_in, eng.peak_out
    lat = eng.latency_ms
    eng.stop()
    r.info(f"audio blocks received: {cb}   dropouts: {xr}   latency: {lat:.0f} ms")
    r.info(f"input level  {level_bar(pin)} {pin:.3f}")
    r.info(f"output level {level_bar(pout)} {pout:.3f}")
    if cb == 0:
        r.bad("the stream opened but no audio blocks arrived",
              "PortAudio/ALSA isn't delivering audio on this setup (send this report)")
    else:
        r.ok("audio blocks are flowing")
    if cb and xr > cb * 0.2:
        r.bad(f"many dropouts ({xr} of {cb} blocks)", "the system is too slow for this block size (send this report)")
    if cb and pin < 0.001:
        r.bad("the engine heard nothing from the microphone", "see the microphone test above")
    elif cb:
        r.ok("the engine hears the microphone")


# ------------------------------------------------------------------ entry
def run() -> int:
    r = Report()
    r.say("Voicefork diagnose: this takes about 15 seconds. Keep your microphone ready.")
    try:
        system(r)
        portaudio_devices(r)
        found = {}
        if devices.IS_LINUX:
            found = sound_server(r)
            loopback_test(r, found)
            mic_test(r, found)
        engine_test(r, found)
    except Exception as e:  # noqa: BLE001
        r.bad(f"the diagnose itself failed: {type(e).__name__}: {e}")
    r.head("Summary")
    if r.problems:
        r.say(f"  {len(r.problems)} problem(s) found:")
        for i, p in enumerate(r.problems, 1):
            r.say(f"  {i}. {p}")
    else:
        r.say("  Everything checked out. If it still doesn't work, the problem is in the app that listens "
              "(Discord/OBS): pick \"Voicefork-Mic\" there and turn off its noise suppression.")
    path = Path.cwd() / "diagnose-report.txt"
    try:
        path.write_text("\n".join(r.lines) + "\n", encoding="utf-8")
        r.say(f"\nThis report was saved to {path}. Please send it along with your bug report.")
    except OSError:
        pass
    return 1 if r.problems else 0
