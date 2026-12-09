"""Install the right PyTorch for this PC, then the AI-voice packages. Run by the launchers:

    .venv\\Scripts\\python -m voicefork._install

Picks one plan from the graphics cards it finds:

  cu128  NVIDIA RTX 20-series and newer, GTX 16-series     (CUDA 12.8 build, ~3 GB)
  cu126  NVIDIA GTX 9xx / 10xx, older Quadro/Titan         (CUDA 12.6: cu128 dropped these cards)
  dml    AMD Radeon / Intel Arc or Iris, no NVIDIA card    (DirectML, experimental; Windows only)
  rocm   AMD RX 6000/7000/9000 on Linux                    (ROCm build, experimental)
  cpu    anything else                                     (Laptop mode on the processor)

Override with VOICEFORK_TORCH=cu128|cu126|dml|rocm|cpu. Only reinstalls PyTorch when the
installed build doesn't match the plan, so an update that changes nothing is quick.
Kept in plain Python so the batch file stays simple (CMD mis-parses inline logic).
"""
from __future__ import annotations

import importlib.metadata as md
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TORCH = "2.7.1"
TORCH_DML = "2.4.1"           # torch-directml 0.2.5 is built against exactly this PyTorch
DML_PKG = "torch-directml==0.2.5.dev240914"
INDEX = "https://download.pytorch.org/whl/"
PLANS = ("cu128", "cu126", "dml", "rocm", "cpu")

# NVIDIA cards that the cu128 build no longer runs on (Maxwell / Pascal).
_OLD_NVIDIA = re.compile(r"GTX\s?(9\d\d|10\d\d)|GTX TITAN X|TITAN Xp?\b|Quadro (M|P)\d|Tesla (M|P)\d|MX\s?[1-3]\d\d",
                         re.I)
_DML_GPU = re.compile(r"Radeon|Arc\b|Iris Xe", re.I)
_ROCM_GPU = re.compile(r"Navi\s?(2\d|3\d|4\d)|RX\s?(6\d\d\d|7\d\d\d|9\d\d\d)", re.I)


def say(msg: str = "") -> None:
    print(f"  {msg}" if msg else "", flush=True)


def _out(cmd: list[str], timeout: float = 20) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def nvidia_gpus() -> list[str]:
    if not shutil.which("nvidia-smi"):
        return []
    return [line.strip() for line in _out(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"]).splitlines()
            if line.strip()]


def other_gpus() -> list[str]:
    """Names of all display adapters (Windows: WMI; Linux: lspci)."""
    if sys.platform == "win32":
        text = _out(["powershell", "-NoProfile", "-Command",
                     "(Get-CimInstance Win32_VideoController).Name"])
    else:
        text = "\n".join(line for line in _out(["lspci"]).splitlines()
                         if re.search(r"VGA|3D|Display", line))
    return [line.strip() for line in text.splitlines() if line.strip()]


def choose(nvidia: list[str], others: list[str], platform: str = sys.platform) -> str:
    """The install plan for these cards. Pure, so it can be tested."""
    forced = os.environ.get("VOICEFORK_TORCH", "").strip().lower()
    if forced in PLANS:
        return forced
    if nvidia:
        # a mixed old+new box: the newest card wins only if every card is new
        return "cu126" if any(_OLD_NVIDIA.search(n) for n in nvidia) else "cu128"
    if platform == "win32" and any(_DML_GPU.search(n) for n in others):
        return "dml"
    if platform.startswith("linux") and any(_ROCM_GPU.search(n) for n in others):
        return "rocm"
    return "cpu"


def installed_torch() -> str:
    try:
        return md.version("torch")
    except md.PackageNotFoundError:
        return ""


def has_dml() -> bool:
    try:
        md.version("torch-directml")
        return True
    except md.PackageNotFoundError:
        return False


def torch_matches(plan: str, version: str, dml_present: bool) -> bool:
    """Is the installed torch build already the one this plan wants?"""
    if not version:
        return False
    base, _, local = version.partition("+")
    if plan == "dml":
        return base == TORCH_DML and dml_present
    if dml_present:
        return False                      # switching away from DirectML: replace the old torch
    if base != TORCH:
        return False
    if plan == "rocm":
        return local.startswith("rocm")
    if plan == "cpu":
        return local in ("", "cpu")       # Windows/Linux CPU wheels are "+cpu" (PyPI's Windows one has none)
    return local == plan


def torch_command(plan: str) -> list[list[str]]:
    """pip argument lists that install PyTorch for the plan."""
    if plan == "dml":
        return [["install", "--force-reinstall", f"torch=={TORCH_DML}", f"torchaudio=={TORCH_DML}",
                 "torchvision==0.19.1", "--index-url", INDEX + "cpu"],
                ["install", DML_PKG]]
    index = {"rocm": "rocm6.3"}.get(plan, plan)
    extra = ["torch-directml", "torchvision"] if has_dml() else []   # torchvision came with DirectML
    cmds = [["uninstall", "-y", *extra]] if extra else []
    cmds.append(["install", "--force-reinstall", f"torch=={TORCH}", f"torchaudio=={TORCH}",
                 "--index-url", INDEX + index])
    return cmds


LABELS = {
    "cu128": "NVIDIA GPU found: installing AI voices for it, about 3 GB, takes a while ...",
    "cu126": "Older NVIDIA GPU (GTX 900/1000 series) found: installing the build that supports it, about 3 GB ...",
    "dml": "AMD/Intel graphics card found: installing AI voices with DirectML (experimental), about 1 GB ...",
    "rocm": "AMD Radeon found: installing AI voices with ROCm (experimental), about 4 GB ...",
    "cpu": "No supported GPU found: installing Laptop mode for AI voices on the processor ...",
}


def pip(args: list[str]) -> int:
    cmd = [sys.executable, "-m", "pip", "--disable-pip-version-check", "-q", *args]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        explain_failure(r.stdout + r.stderr)
    return r.returncode


def explain_failure(log: str) -> None:
    """Turn pip's wall of text into the one thing the user should do."""
    tail = "\n".join(log.strip().splitlines()[-15:])
    print(tail, flush=True)
    say()
    low = log.lower()
    if "ssl" in low or "decryption_failed" in low or "bad_record_mac" in low or "certificate" in low:
        say("The download was damaged or blocked on the way (SSL error). This is your network,")
        say("not Voicefork: pause your antivirus' HTTPS/web scanning (ESET, Kaspersky, Avast,")
        say("Bitdefender ...), turn off any VPN, or try another network (a phone hotspot). Then run again.")
    elif "no space left" in low or "errno 28" in low:
        say("Your drive is full. AI voices need about 5 GB free. Free some space and run again.")
    elif "metadata-generation-failed" in low or "meson" in low or "microsoft visual c++" in low:
        say("pip tried to compile a package because this Python version has no ready-made build.")
        say("Install Python 3.12 from python.org, delete the .venv folder next to Start Voicefork.bat,")
        say("and run Start Voicefork.bat again.")
    elif "could not find a version" in low or "no matching distribution" in low:
        say("A package isn't available for this Python version. Use Python 3.12 (python.org),")
        say("delete the .venv folder next to Start Voicefork.bat, and run it again.")
    elif "connection" in low or "timed out" in low or "getaddrinfo" in low or "proxy" in low:
        say("Couldn't reach the download servers. Check your internet connection (and that")
        say("Offline mode / a firewall isn't blocking Python), then run again.")


def main(argv: list[str]) -> int:
    if "--plan" in argv:                       # just print what we'd install (for support)
        print(choose(nvidia_gpus(), other_gpus()))
        return 0
    nv = nvidia_gpus()
    plan = choose(nv, [] if nv else other_gpus())
    say(LABELS[plan])
    if not torch_matches(plan, installed_torch(), has_dml()):
        for args in torch_command(plan):
            if pip(args) != 0 and args[0] != "uninstall":
                if plan in ("dml", "rocm"):
                    say("The experimental GPU build didn't install; using Laptop mode (processor) instead.")
                    plan = "cpu"
                    if any(pip(a) for a in torch_command("cpu")):
                        return 1
                    break
                return 1
    # --only-binary: never try to compile numpy & co. (that only fails, after a page of compiler errors)
    req = ROOT / "requirements-ai.txt"
    if pip(["install", "--only-binary=numpy,scipy", "-r", str(req)]) != 0:
        return 1
    try:
        (Path(sys.prefix) / ".torch-plan").write_text(plan, encoding="utf-8")
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
