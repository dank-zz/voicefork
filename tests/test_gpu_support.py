"""GPU choice (CUDA / DirectML / CPU), the launcher's PyTorch plan, device re-finding and Custom presets.
None of these need a real GPU, PyTorch or sound card."""
import sys
import types

import numpy as np
import pytest

from voicefork import _install, devices, presets
from voicefork.ai import device as hw


# ---------------------------------------------------------------- launcher plan
@pytest.fixture(autouse=True)
def _no_override(monkeypatch):
    monkeypatch.delenv("VOICEFORK_TORCH", raising=False)
    monkeypatch.delenv("VOICEFORK_DEVICE", raising=False)


@pytest.mark.parametrize("nvidia, others, platform, plan", [
    (["NVIDIA GeForce RTX 4060 Ti"], [], "win32", "cu128"),
    (["NVIDIA GeForce GTX 1660 SUPER"], [], "win32", "cu128"),      # Turing: cu128 still runs it
    (["NVIDIA GeForce GTX 1060 6GB"], [], "win32", "cu126"),        # Pascal: cu128 dropped it
    (["NVIDIA GeForce GTX 970"], [], "win32", "cu126"),
    (["NVIDIA GeForce MX250"], [], "win32", "cu126"),
    (["NVIDIA GeForce RTX 3060", "NVIDIA GeForce GTX 1080"], [], "win32", "cu126"),
    ([], ["AMD Radeon RX 580 Series"], "win32", "dml"),
    ([], ["AMD Radeon(TM) Graphics", "Intel(R) UHD Graphics"], "win32", "dml"),
    ([], ["Intel(R) Arc(TM) A770 Graphics"], "win32", "dml"),
    ([], ["Intel(R) HD Graphics 4000"], "win32", "cpu"),
    ([], ["03:00.0 VGA compatible controller: AMD/ATI Navi 31 [Radeon RX 7900 XTX]"], "linux", "rocm"),
    ([], ["01:00.0 VGA compatible controller: AMD/ATI Ellesmere [Radeon RX 470/480/570/580]"], "linux", "cpu"),
    ([], [], "win32", "cpu"),
])
def test_plan_per_card(nvidia, others, platform, plan):
    assert _install.choose(nvidia, others, platform) == plan


def test_plan_override(monkeypatch):
    monkeypatch.setenv("VOICEFORK_TORCH", "cpu")
    assert _install.choose(["NVIDIA GeForce RTX 4090"], [], "win32") == "cpu"


@pytest.mark.parametrize("plan, version, dml, ok", [
    ("cu128", "2.7.1+cu128", False, True),
    ("cu126", "2.7.1+cu128", False, False),     # GTX 10 users on the old launcher get fixed
    ("cpu", "2.7.1+cpu", False, True),
    ("cpu", "2.7.1", False, True),
    ("dml", "2.4.1+cpu", True, True),
    ("dml", "2.7.1+cpu", False, False),
    ("cu128", "2.4.1+cpu", True, False),        # bought an NVIDIA card: leave DirectML
    ("rocm", "2.7.1+rocm6.3", False, True),
    ("cu128", "", False, False),
])
def test_torch_matches(plan, version, dml, ok):
    assert _install.torch_matches(plan, version, dml) is ok


def test_dml_install_pins_the_matching_torch():
    cmds = _install.torch_command("dml")
    flat = " ".join(" ".join(c) for c in cmds)
    assert "torch==2.4.1" in flat and "torch-directml" in flat


def test_failure_hints(capsys):
    _install.explain_failure("ERROR: ... [SSL: DECRYPTION_FAILED_OR_BAD_RECORD_MAC] decryption failed")
    assert "antivirus" in capsys.readouterr().out
    _install.explain_failure("error: metadata-generation-failed\n... meson ...")
    assert "Python 3.12" in capsys.readouterr().out


# ---------------------------------------------------------------- device choice
def fake_torch(monkeypatch, cuda=False, name="NVIDIA GeForce RTX 4060 Ti", cap=(8, 9), vram_gb=8, hip=None):
    t = types.ModuleType("torch")

    class Dev:
        def __init__(self, s):
            self.type = s.split(":")[0]

        def __str__(self):
            return self.type
    t.device = Dev
    t.cuda = types.SimpleNamespace(
        is_available=lambda: cuda, get_device_name=lambda *_: name,
        get_device_capability=lambda *_: cap,
        get_device_properties=lambda *_: types.SimpleNamespace(total_memory=vram_gb * 1024 ** 3))
    t.version = types.SimpleNamespace(hip=hip)
    monkeypatch.setitem(sys.modules, "torch", t)
    return t


def fake_dml(monkeypatch, present=True):
    m = types.ModuleType("torch_directml")
    m.device_count = lambda: 1 if present else 0
    m.default_device = lambda: 0
    m.device = lambda i: types.SimpleNamespace(type="privateuseone")
    m.device_name = lambda i: "AMD Radeon RX 580 Series"
    monkeypatch.setitem(sys.modules, "torch_directml", m)


def test_pick_prefers_cuda_then_dml_then_cpu(monkeypatch):
    fake_torch(monkeypatch, cuda=True)
    fake_dml(monkeypatch)
    assert hw.kind_of(hw.pick()[0]) == "cuda"
    fake_torch(monkeypatch, cuda=False)
    dev, name = hw.pick()
    assert hw.kind_of(dev) == "dml" and "RX 580" in name
    assert hw.kind_of(hw.pick("cpu")[0]) == "cpu"
    monkeypatch.setitem(sys.modules, "torch_directml", None)     # not installed
    assert hw.kind_of(hw.pick()[0]) == "cpu"


def test_env_override(monkeypatch):
    fake_torch(monkeypatch, cuda=True)
    monkeypatch.setenv("VOICEFORK_DEVICE", "cpu")
    assert hw.kind_of(hw.pick()[0]) == "cpu"


def test_fp16_rules(monkeypatch):
    fake_torch(monkeypatch, cuda=True)
    cuda = types.SimpleNamespace(type="cuda")
    assert hw.use_half(cuda, "Auto", "NVIDIA GeForce RTX 4060 Ti")
    assert not hw.use_half(cuda, "Auto", "NVIDIA GeForce GTX 1660 SUPER")   # garbled voices
    assert hw.use_half(cuda, "On", "NVIDIA GeForce GTX 1660 SUPER")         # the user insists
    assert not hw.use_half(cuda, "Off", "NVIDIA GeForce RTX 4090")
    fake_torch(monkeypatch, cuda=True, cap=(6, 1))
    assert not hw.use_half(cuda, "Auto", "NVIDIA GeForce GTX 1080")
    assert not hw.use_half(types.SimpleNamespace(type="privateuseone"), "On")


def test_graphs_default_off_on_small_cards_and_off_nvidia(monkeypatch):
    cuda = types.SimpleNamespace(type="cuda")
    fake_torch(monkeypatch, cuda=True, vram_gb=8)
    assert hw.graphs_ok_by_default(cuda)
    fake_torch(monkeypatch, cuda=True, vram_gb=4)
    assert not hw.graphs_ok_by_default(cuda)
    fake_torch(monkeypatch, cuda=True, vram_gb=16, hip="6.3")
    assert not hw.graphs_ok_by_default(cuda)
    assert not hw.graphs_ok_by_default(types.SimpleNamespace(type="privateuseone"))


def test_dml_uses_fcpe_and_labels():
    dml = types.SimpleNamespace(type="privateuseone")
    assert hw.pitch_tracker(dml, "rmvpe") == "fcpe"
    assert hw.pitch_tracker(types.SimpleNamespace(type="cuda"), "rmvpe") == "rmvpe"
    assert hw.label(dml, "AMD Radeon RX 580 Series") == "Radeon RX 580 Series · DirectML"
    assert hw.label(types.SimpleNamespace(type="cuda"), "NVIDIA GeForce RTX 4060 Ti", True) == "RTX 4060 Ti · fp16"


# ---------------------------------------------------------------- stale device numbers
def test_resolve_refinds_a_renumbered_device(monkeypatch):
    listing = [{"name": "Speakers", "hostapi": 0}, {"name": "Mic (USB)", "hostapi": 0},
               {"name": "CABLE Input", "hostapi": 0}]
    monkeypatch.setattr(devices, "IS_LINUX", False)
    monkeypatch.setattr(devices.sd, "query_devices", lambda *a: listing)
    monkeypatch.setattr(devices, "preferred_hostapi", lambda: 0)
    assert devices.resolve(2, "CABLE Input") == 2
    assert devices.resolve(23, "CABLE Input") == 2          # index from before a rescan
    assert devices.resolve(0, "Mic (USB)") == 1
    with pytest.raises(RuntimeError, match="isn't available"):
        devices.resolve(5, "Headset")
    assert devices.resolve(None, "x") is None


# ---------------------------------------------------------------- Custom presets
def test_custom_preset_changes_the_sound():
    sr = 48000
    x = (0.3 * np.sin(2 * np.pi * 220 * np.arange(sr) / sr)).astype(np.float32)
    neutral = presets.build_chain(presets.set_custom("flat", {k: 0 for k in
                                  ("pitch", "formant", "drive", "reverb", "bitcrush", "wobble")}), sr, gate_db=None)
    wild = presets.build_chain(presets.set_custom("wild", {"pitch": -7, "drive": 0.6, "reverb": 0.4,
                                                           "bitcrush": 0.5, "wobble": 0.7, "formant": 3}),
                               sr, gate_db=None)
    run = lambda c: np.concatenate([c.process(x[i:i + 256]) for i in range(0, sr, 256)])  # noqa: E731
    a, b = run(neutral), run(wild)
    assert np.isfinite(b).all() and b.dtype == np.float32
    assert np.allclose(a, x, atol=0.02)                  # all knobs neutral: (limited) pass-through
    assert np.abs(a - b).mean() > 0.05


def test_custom_survives_bad_values_and_unknown_names():
    assert presets.custom_effects({"pitch": "oops", "reverb": None}, 48000) == []
    with pytest.raises(KeyError):
        presets.build_chain("custom:never-saved", 48000)


def test_vibrato_is_continuous():
    from voicefork import effects as fx
    sr = 48000
    v = fx.Vibrato(sr, rate_hz=5, depth_ms=3)
    x = np.sin(2 * np.pi * 300 * np.arange(sr) / sr).astype(np.float32)
    y = np.concatenate([v.process(x[i:i + 300]) for i in range(0, sr, 300)])
    assert len(y) == sr and np.abs(np.diff(y[2000:])).max() < 0.2   # no clicks between blocks
