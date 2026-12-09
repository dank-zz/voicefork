"""Virtual-cable detection and the setup text, with fake device lists (no audio hardware)."""
import os
import types

import pytest

try:
    import sounddevice  # noqa: F401  (needs the PortAudio library)
except (ImportError, OSError):
    pytest.skip("sounddevice/PortAudio not available", allow_module_level=True)

from voicefork import devices  # noqa: E402
from voicefork.devices import SETUP, has_virtual_cable, is_virtual, setup_info  # noqa: E402


def dev(name, i=0, o=2):
    return {"name": name, "max_input_channels": i, "max_output_channels": o}


def test_is_virtual():
    assert is_virtual("CABLE Input (VB-Audio Virtual Cable)")
    assert is_virtual("BlackHole 2ch")
    assert is_virtual("VoiceMeeter Input (VB-Audio VoiceMeeter VAIO)")
    assert not is_virtual("Speakers (Realtek(R) Audio)")
    assert not is_virtual("Headphones (Yeti X)")
    assert not is_virtual("")


def test_has_virtual_cable_needs_a_playback_side():
    assert not has_virtual_cable([dev("Speakers (Realtek)"), dev("Microphone (Yeti X)", 1, 0)])
    # the recording side alone ("CABLE Output") isn't something we can play into
    assert not has_virtual_cable([dev("Speakers"), dev("CABLE Output (VB-Audio Virtual Cable)", 2, 0)])
    assert has_virtual_cable([dev("Speakers"), dev("CABLE Input (VB-Audio Virtual Cable)")])


def test_setup_info_per_platform():
    assert setup_info("win32")[0] == "VB-CABLE"
    assert setup_info("darwin")[0] == "BlackHole"
    assert setup_info("freebsd") == SETUP["linux"]
    for what, url, steps in SETUP.values():
        assert url.startswith("https://") and steps


def test_changes_lists_plugged_and_unplugged():
    from voicefork.devices import changes
    before = ["Speakers (Realtek)", "CABLE Input", "Headphones (Arctis)"]
    after = ["Speakers (Realtek)", "CABLE Input", "Microphone (Yeti X)", "Headphones (Yeti X)"]
    assert changes(before, after) == (["Microphone (Yeti X)", "Headphones (Yeti X)"], ["Headphones (Arctis)"])
    assert changes(after, after) == ([], [])


# ---------------------------------------------------------------- Linux virtual mic
@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(devices, "IS_LINUX", True)
    monkeypatch.delenv("PULSE_SINK", raising=False)
    yield
    devices.set_output_sink(None)


def fake_pactl(monkeypatch, sinks=(), sources=(), fail=()):
    """Stand in for the pactl command. Records every call; `fail` lists load-module names that error."""
    calls = []

    def run(*args):
        calls.append(args)
        if args[:3] == ("list", "short", "sinks"):
            return True, "\n".join(f"{i}\t{n}\tmodule\ts16le\tIDLE" for i, n in enumerate(sinks))
        if args[:3] == ("list", "short", "sources"):
            return True, "\n".join(f"{i}\t{n}\tmodule\ts16le\tIDLE" for i, n in enumerate(sources))
        if args[0] == "load-module":
            return (False, "Module initialization failed") if args[1] in fail else (True, "42")
        return False, "unexpected"
    monkeypatch.setattr(devices, "_pactl", run)
    monkeypatch.setattr(devices.shutil, "which", lambda name: "/usr/bin/pactl")
    return calls


def test_voicefork_virtual_mic_counts_as_virtual():
    assert is_virtual(devices.LINUX_OUT_LABEL)
    assert not is_virtual("pulse")


def test_linux_setup_steps_start_with_the_button():
    what, _url, steps = setup_info("linux")
    assert "Voicefork" in what and "Create virtual mic" in steps[0]


def test_sink_exists_reads_pactl_listing(linux, monkeypatch):
    fake_pactl(monkeypatch, sinks=["alsa_output.pci-0000", devices.LINUX_SINK])
    assert devices.linux_sink_exists()
    fake_pactl(monkeypatch, sinks=["alsa_output.pci-0000"])
    assert not devices.linux_sink_exists()


def test_create_makes_sink_then_microphone(linux, monkeypatch):
    calls = fake_pactl(monkeypatch)
    ok, msg = devices.create_linux_virtual_mic()
    loads = [c for c in calls if c[0] == "load-module"]
    assert ok and "Voicefork-Mic" in msg
    assert loads[0][1:3] == ("module-null-sink", "sink_name=voicefork_sink")
    assert loads[1][1] == "module-remap-source"
    assert "master=voicefork_sink.monitor" in loads[1] and "source_name=voicefork_mic" in loads[1]


def test_create_twice_does_nothing_the_second_time(linux, monkeypatch):
    calls = fake_pactl(monkeypatch, sinks=[devices.LINUX_SINK], sources=[devices.LINUX_SOURCE])
    ok, _msg = devices.create_linux_virtual_mic()
    assert ok and not [c for c in calls if c[0] == "load-module"]


def test_create_without_remap_source_still_works(linux, monkeypatch):
    fake_pactl(monkeypatch, fail={"module-remap-source"})
    ok, msg = devices.create_linux_virtual_mic()
    assert ok and "Monitor of Voicefork" in msg


def test_create_reports_a_failed_sink_and_missing_pactl(linux, monkeypatch):
    fake_pactl(monkeypatch, fail={"module-null-sink"})
    ok, msg = devices.create_linux_virtual_mic()
    assert not ok and "Module initialization failed" in msg
    monkeypatch.setattr(devices.shutil, "which", lambda name: None)
    ok, msg = devices.create_linux_virtual_mic()
    assert not ok and "pactl" in msg


def test_output_route_sets_pulse_sink_only_while_open(linux):
    devices.set_output_sink("voicefork_sink")
    with devices.output_route():
        assert os.environ["PULSE_SINK"] == "voicefork_sink"
    assert "PULSE_SINK" not in os.environ


def test_output_route_restores_a_value_the_user_had_and_survives_errors(linux, monkeypatch):
    monkeypatch.setenv("PULSE_SINK", "my_own_sink")
    devices.set_output_sink("voicefork_sink")
    with pytest.raises(RuntimeError):
        with devices.output_route():
            raise RuntimeError("stream failed to open")
    assert os.environ["PULSE_SINK"] == "my_own_sink"


def test_output_route_does_nothing_without_a_sink(linux):
    devices.set_output_sink(None)
    with devices.output_route():
        assert "PULSE_SINK" not in os.environ


def test_set_output_sink_is_ignored_off_linux(monkeypatch):
    monkeypatch.setattr(devices, "IS_LINUX", False)
    devices.set_output_sink("voicefork_sink")
    assert devices._route_sink is None


def test_find_device_prefers_the_voicefork_sink_on_linux(linux, monkeypatch):
    listing = [
        {"name": "default", "max_input_channels": 2, "max_output_channels": 2, "hostapi": 0},
        {"name": "pulse", "max_input_channels": 32, "max_output_channels": 32, "hostapi": 0},
    ]
    monkeypatch.setattr(devices, "sd", types.SimpleNamespace(query_devices=lambda *a: listing))
    monkeypatch.setattr(devices, "preferred_hostapi", lambda: 0)
    fake_pactl(monkeypatch, sinks=[devices.LINUX_SINK])
    assert devices.find_device(None, "output") == 1          # the "pulse" device ...
    assert devices._route_sink == devices.LINUX_SINK         # ... routed into our sink


def test_find_device_explains_what_to_do_when_there_is_no_virtual_mic(linux, monkeypatch):
    listing = [{"name": "default", "max_input_channels": 2, "max_output_channels": 2, "hostapi": 0}]
    monkeypatch.setattr(devices, "sd", types.SimpleNamespace(query_devices=lambda *a: listing))
    monkeypatch.setattr(devices, "preferred_hostapi", lambda: 0)
    fake_pactl(monkeypatch)
    with pytest.raises(SystemExit, match="Create virtual mic"):
        devices.find_device(None, "output")


# ---------------------------------------------------------------- Linux: the sound server's own device lists
JSON_SOURCES = """[
 {"index": 1, "name": "alsa_input.pci-0000_00_1f.3.analog-stereo", "description": "Built-in Audio Analog Stereo",
  "monitor_of_sink": null, "state": "RUNNING"},
 {"index": 2, "name": "alsa_output.pci-0000_00_1f.3.analog-stereo.monitor",
  "description": "Monitor of Built-in Audio Analog Stereo", "monitor_of_sink": "alsa_output.pci-0000_00_1f.3.analog-stereo"},
 {"index": 3, "name": "voicefork_sink.monitor", "description": "Monitor of Voicefork", "monitor_of_sink": "voicefork_sink"},
 {"index": 4, "name": "voicefork_mic", "description": "Voicefork-Mic", "monitor_of_sink": null},
 {"index": 5, "name": "bluez_input.AA_BB", "monitor_of_sink": null}
]"""


def test_parse_keeps_real_microphones_only():
    found = devices.parse_pactl_devices("sources", JSON_SOURCES)
    assert found == [("alsa_input.pci-0000_00_1f.3.analog-stereo", "Built-in Audio Analog Stereo"),
                     ("bluez_input.AA_BB", "bluez_input.AA_BB")]     # no monitors, no Voicefork's own, name as fallback


def test_parse_sinks_leaves_out_voicefork_sink():
    text = '[{"name": "voicefork_sink", "description": "Voicefork"}, {"name": "alsa_output.x", "description": "Speakers"}]'
    assert devices.parse_pactl_devices("sinks", text) == [("alsa_output.x", "Speakers")]


def test_linux_audio_devices_uses_json_then_falls_back_to_names(linux, monkeypatch):
    monkeypatch.setattr(devices, "_pactl", lambda *a: (True, JSON_SOURCES) if "--format=json" in a else (False, ""))
    assert devices.linux_audio_devices("sources")[0][1] == "Built-in Audio Analog Stereo"

    def old_pactl(*args):       # an old pactl: no --format=json, only the short listing
        if "--format=json" in args:
            return False, "unrecognized option"
        return True, "1\talsa_input.x\tmodule\t\tIDLE\n2\talsa_output.x.monitor\tmodule\t\tIDLE\n3\tvoicefork_mic\tm\t\tIDLE"
    monkeypatch.setattr(devices, "_pactl", old_pactl)
    assert devices.linux_audio_devices("sources") == [("alsa_input.x", "alsa_input.x")]


def pulse_listing(with_input=True):
    return [{"name": "default", "max_input_channels": 2, "max_output_channels": 2, "hostapi": 0},
            {"name": "pulse", "max_input_channels": 32 if with_input else 0, "max_output_channels": 32, "hostapi": 0}]


def test_device_lists_need_the_pulse_device_and_pactl(linux, monkeypatch):
    monkeypatch.setattr(devices, "sd", types.SimpleNamespace(query_devices=lambda *a: pulse_listing()))
    monkeypatch.setattr(devices, "linux_audio_devices", lambda kind: [("n", "Name")])
    assert devices.linux_device_lists() == {"pulse": 1, "sources": [("n", "Name")], "sinks": [("n", "Name")]}
    monkeypatch.setattr(devices, "linux_audio_devices", lambda kind: [])            # pactl isn't working
    assert devices.linux_device_lists() is None
    monkeypatch.setattr(devices, "linux_audio_devices", lambda kind: [("n", "Name")])
    monkeypatch.setattr(devices, "sd", types.SimpleNamespace(query_devices=lambda *a: pulse_listing(with_input=False)))
    assert devices.linux_device_lists() is None                                     # no "pulse" with a microphone side
    monkeypatch.setattr(devices, "IS_LINUX", False)
    assert devices.linux_device_lists() is None


def test_stream_route_sets_both_variables_only_while_open(linux, monkeypatch):
    monkeypatch.delenv("PULSE_SOURCE", raising=False)
    monkeypatch.setenv("PULSE_SINK", "mine")
    with devices.stream_route(sink="voicefork_sink", source="alsa_input.x"):
        assert os.environ["PULSE_SINK"] == "voicefork_sink" and os.environ["PULSE_SOURCE"] == "alsa_input.x"
    assert os.environ["PULSE_SINK"] == "mine" and "PULSE_SOURCE" not in os.environ


def test_stream_route_source_only_leaves_the_sink_alone(linux):
    with devices.stream_route(source="alsa_input.x"):
        assert os.environ["PULSE_SOURCE"] == "alsa_input.x" and "PULSE_SINK" not in os.environ


def test_stream_route_is_a_no_op_off_linux(monkeypatch):
    monkeypatch.setattr(devices, "IS_LINUX", False)
    monkeypatch.delenv("PULSE_SINK", raising=False)
    with devices.stream_route(sink="voicefork_sink"):
        assert "PULSE_SINK" not in os.environ


def test_output_route_uses_the_chosen_sink_and_microphone(linux):
    devices.set_output_sink("voicefork_sink")
    devices.set_input_source("alsa_input.x")
    try:
        with devices.output_route():
            assert os.environ["PULSE_SINK"] == "voicefork_sink" and os.environ["PULSE_SOURCE"] == "alsa_input.x"
    finally:
        devices.set_input_source(None)
    assert "PULSE_SINK" not in os.environ and "PULSE_SOURCE" not in os.environ


def test_set_input_source_is_ignored_off_linux(monkeypatch):
    monkeypatch.setattr(devices, "IS_LINUX", False)
    devices.set_input_source("alsa_input.x")
    assert devices._route_source is None
