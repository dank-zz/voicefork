"""The parts of `voicefork diagnose` that don't need sound hardware: reading pactl output."""
import pytest

try:
    from voicefork import diagnose
except OSError:                      # PortAudio isn't installed (e.g. a bare dev machine)
    pytest.skip("PortAudio not available", allow_module_level=True)

SINK_INPUTS = """Sink Input #52
\tDriver: protocol-native.c
\tOwner Module: 4294967295
\tClient: 87
\tSink: 61
\tSample Specification: float32le 2ch 48000Hz
\tProperties:
\t\tapplication.name = "ALSA plug-in [python3.12]"
\t\tapplication.process.id = "4242"

Sink Input #53
\tClient: 12
\tSink: 40
\tProperties:
\t\tapplication.name = "Firefox"
\t\tapplication.process.id = "999"
"""


def test_sink_inputs_say_which_sink_each_stream_plays_into():
    streams = diagnose.parse_sink_inputs(SINK_INPUTS)
    assert [(s["id"], s["sink"], s["pid"]) for s in streams] == [(52, 61, "4242"), (53, 40, "999")]
    assert streams[0]["app"] == "ALSA plug-in [python3.12]"


def test_sink_inputs_of_an_idle_server_are_empty():
    assert diagnose.parse_sink_inputs("") == []


def test_short_listing_maps_ids_to_names():
    text = "61\tvoicefork_sink\tPipeWire\ts16le 2ch 48000Hz\tIDLE\n40\talsa_output.x\tPipeWire\ts16le 2ch 48000Hz\tRUNNING\nbad line"
    assert diagnose.parse_short_ids(text) == {61: "voicefork_sink", 40: "alsa_output.x"}


def test_level_bar_grows_with_the_signal():
    assert diagnose.level_bar(0.0).count("#") == 0
    assert diagnose.level_bar(1.0).count("#") == 24
    assert 0 < diagnose.level_bar(0.05).count("#") < 24


def test_report_collects_problems_and_fixes():
    r = diagnose.Report()
    r.ok("fine")
    r.bad("broken", "do this")
    assert r.problems == ["broken\n      -> do this"] and any("[FAIL]" in line for line in r.lines)


def test_a_clean_tone_is_told_apart_from_noise_speech_and_other_tones():
    import numpy as np
    rng = np.random.default_rng(1)
    t = np.arange(48000) / 48000
    tone = 0.3 * np.sin(2 * np.pi * 440 * t)
    speechish = sum(0.1 / k * np.sin(2 * np.pi * 120 * k * t) for k in range(1, 12)) + rng.normal(0, 0.02, 48000)
    assert diagnose.tone_strength(tone) > 0.9
    assert diagnose.tone_strength(tone + rng.normal(0, 0.02, 48000)) > 0.9        # still found with a noise floor
    assert diagnose.tone_strength(rng.normal(0, 0.1, 48000)) < 0.05               # room noise
    assert diagnose.tone_strength(speechish) < 0.05                               # a voice
    assert diagnose.tone_strength(0.3 * np.sin(2 * np.pi * 1000 * t)) < 0.05     # some other tone
    assert diagnose.tone_strength(np.zeros(48000)) == 0.0
    assert diagnose.tone_strength(tone[:1000]) == 0.0                              # too little to judge
