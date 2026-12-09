"""Which processor runs the AI voices, in one place.

Order (with "auto"): NVIDIA GPU (CUDA; on Linux also AMD through ROCm, which PyTorch exposes
as "cuda") -> any other DirectX 12 GPU through DirectML (Windows: AMD Radeon, Intel Arc/Iris;
experimental) -> the processor ("Laptop mode").

DirectML comes from the `torch-directml` package, which the launcher installs only on PCs
without an NVIDIA GPU. It pins an older PyTorch (2.4.1) and has no fp16 or CUDA graphs, so
those are off there. RMVPE needs an extra ONNX model on DirectML, so the pitch tracker is
FCPE (rvc_lib/fcpe.py has a DirectML path).

Override with VOICEFORK_DEVICE=cuda|dml|cpu (or the "AI runs on" choice in Advanced).
"""
from __future__ import annotations

import os
import platform

ENV = "VOICEFORK_DEVICE"
KINDS = ("auto", "cuda", "dml", "cpu")

# Cards where fp16 is known to give silent or garbled voices (Turing without tensor cores).
_FP16_BAD = ("GTX 16",)
# Total VRAM below this: CUDA graphs default to off (captures need headroom; small cards hit
# "captures_underway ... CUDACachingAllocator" when a voice loads next to the live engine).
GRAPH_MIN_TOTAL_GB = 6.0


def kind_of(dev) -> str:
    """'cuda', 'dml' or 'cpu' for a torch.device (or its string)."""
    t = getattr(dev, "type", None) or str(dev).split(":", 1)[0]
    t = str(t).lower()
    if t == "privateuseone":
        return "dml"
    return "cuda" if t == "cuda" else "cpu"


def dml_device():
    """The DirectML torch device, or None when torch-directml isn't installed or finds no GPU."""
    try:
        import torch_directml
    except Exception:  # noqa: BLE001 - missing, or a broken install: just don't use it
        return None
    try:
        if torch_directml.device_count() < 1:
            return None
        return torch_directml.device(torch_directml.default_device())
    except Exception:  # noqa: BLE001
        return None


def dml_name() -> str:
    try:
        import torch_directml
        return torch_directml.device_name(torch_directml.default_device()) or "DirectML GPU"
    except Exception:  # noqa: BLE001
        return "DirectML GPU"


def wanted(pref: str | None = None) -> str:
    """The user's choice: argument, else VOICEFORK_DEVICE, else auto."""
    w = (pref or os.environ.get(ENV) or "auto").strip().lower()
    if w in ("directml", "amd", "gpu-dml"):
        w = "dml"
    return w if w in KINDS else "auto"


def pick(pref: str | None = None):
    """(torch.device, readable name). Falls back down the list when the wanted one isn't there."""
    import torch
    w = wanted(pref)
    if w in ("auto", "cuda") and torch.cuda.is_available():
        return torch.device("cuda:0"), torch.cuda.get_device_name(0)
    if w in ("auto", "dml", "cuda"):
        dev = dml_device()
        if dev is not None:
            return dev, dml_name()
    return torch.device("cpu"), platform.processor() or "CPU"


def default_half(dev, name: str = "") -> bool:
    """fp16 when it's safe and helps: CUDA cards from Volta (7.0) on, except the GTX 16 series."""
    if kind_of(dev) != "cuda":
        return False
    try:
        import torch
        if getattr(torch.version, "hip", None):
            return False                       # AMD ROCm (experimental): full precision is the safe start
        if torch.cuda.get_device_capability(dev) < (7, 0):
            return False                       # Pascal/Maxwell: fp16 is slow or broken there
        name = name or torch.cuda.get_device_name(dev)
    except Exception:  # noqa: BLE001
        return True
    return not any(bad in name for bad in _FP16_BAD)


def use_half(dev, pref: str = "Auto", name: str = "") -> bool:
    """Advanced 'GPU precision': On forces fp16 on CUDA, Off forces fp32, Auto = default_half."""
    if kind_of(dev) != "cuda":
        return False
    if pref == "On":
        return True
    if pref == "Off":
        return False
    return default_half(dev, name)


def graphs_ok_by_default(dev) -> bool:
    """CUDA graphs on 'Auto': only on CUDA cards with enough VRAM to capture safely."""
    if kind_of(dev) != "cuda":
        return False
    try:
        import torch
        if getattr(torch.version, "hip", None):
            return False                       # AMD ROCm: HIP graphs are untested with this pipeline
        total = torch.cuda.get_device_properties(dev).total_memory / 1024 ** 3
    except Exception:  # noqa: BLE001
        return True
    return total >= GRAPH_MIN_TOTAL_GB


def pitch_tracker(dev, wanted_f0: str) -> str:
    """RMVPE needs an ONNX model + onnxruntime-directml on DirectML; use FCPE there."""
    return "fcpe" if kind_of(dev) == "dml" else wanted_f0


def sync(dev) -> None:
    """Wait for queued GPU work (for honest timings). No-op on CPU/DirectML."""
    if kind_of(dev) == "cuda":
        import torch
        torch.cuda.synchronize(dev)


def label(dev, name: str = "", half: bool = False) -> str:
    """Short text for the status bar, e.g. 'RTX 4060 Ti · fp16', 'Radeon RX 580 · DirectML', 'cpu'."""
    k = kind_of(dev)
    if k == "cpu":
        return "cpu"
    short = (name or "GPU").replace("NVIDIA GeForce ", "").replace("AMD Radeon(TM) ", "Radeon ")
    short = short.replace("AMD ", "")
    return f"{short} · {'DirectML' if k == 'dml' else ('fp16' if half else 'fp32')}"


def describe(kind: str) -> str:
    """Where AI voices run, in words for dialogs."""
    return {"cuda": "NVIDIA GPU", "dml": "graphics card (DirectML, experimental)",
            "cpu": "processor"}.get(kind, "processor")
