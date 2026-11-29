# TODO(Dank): verify DeepFilterNet license vs MIT, and measure added live latency
"""Optional mic clean-up stage that runs BEFORE RVC.

If the user has the `deepfilternet` (`df`) package installed and turns on
"Clean input" in Settings, each incoming mic block is run through
DeepFilterNet speech enhancement before it reaches HuBERT/RVC. The idea is to
hand the voice model a cleaner signal (less room noise / hiss) so the converted
voice is steadier.

This is a soft, optional dependency:
  * the import is guarded - Voicefork never hard-depends on `df`,
  * it is OFF by default,
  * any init/runtime failure disables the stage and passes audio through
    unchanged, so a missing or broken install can never take down the live path.

User note (surface this in the UI): don't stack this with Discord's or OBS's
own noise suppression - running two suppressors back-to-back smears speech and
adds latency; pick one.

DSP wiring by Dank (Voicefork).
"""
from __future__ import annotations

import numpy as np

try:  # soft dependency: present only if the user installed deepfilternet
    from df.enhance import enhance as _df_enhance, init_df as _df_init
    _HAS_DF = True
    _DF_IMPORT_ERR = None
except Exception as _e:  # noqa: BLE001
    _HAS_DF = False
    _DF_IMPORT_ERR = repr(_e)

DF_SR = 48000  # DeepFilterNet runs at 48 kHz


def available() -> bool:
    """True if the deepfilternet package can be imported (no model load yet)."""
    return _HAS_DF


def import_error() -> str | None:
    return _DF_IMPORT_ERR


class CleanInput:
    """Per-block DeepFilterNet enhancement. Build once per stream; call
    process() on each mic block (mono float32 at the stream's samplerate).

    DeepFilterNet works at 48 kHz, so blocks are resampled in and back out.
    `df_state` is kept between blocks so the model's internal buffers stay
    continuous. If anything goes wrong it flips `ok` to False and becomes a
    transparent pass-through for the rest of the session."""

    def __init__(self, in_sr: int, device="cpu"):
        self.in_sr = int(in_sr)
        self.ok = False
        self.error: str | None = None
        self.model = None
        self.df_state = None
        if not _HAS_DF:
            self.error = _DF_IMPORT_ERR or "deepfilternet not installed"
            return
        try:
            self._init(device)
            self.ok = True
        except Exception as e:  # noqa: BLE001 - never raise into the audio path
            self.error = repr(e)
            self.ok = False

    def _init(self, device):
        # init_df() loads the default DeepFilterNet model + a stateful DF object.
        self.model, self.df_state, _ = _df_init()
        try:
            import torch
            if getattr(device, "type", str(device)) == "cuda" and torch.cuda.is_available():
                self.model = self.model.to(device)
            self.model = self.model.eval()
        except Exception:  # noqa: BLE001 - CPU is a fine fallback
            pass

    @staticmethod
    def _resample(x: np.ndarray, src: int, dst: int) -> np.ndarray:
        if src == dst:
            return x
        from scipy.signal import resample_poly
        from math import gcd
        g = gcd(src, dst)
        return resample_poly(x, dst // g, src // g).astype(np.float32, copy=False)

    def process(self, mono: np.ndarray) -> np.ndarray:
        if not self.ok or mono is None or len(mono) == 0:
            return mono
        n = len(mono)
        try:
            import torch
            x48 = self._resample(np.asarray(mono, dtype=np.float32), self.in_sr, DF_SR)
            with torch.no_grad():
                t = torch.from_numpy(np.ascontiguousarray(x48)).unsqueeze(0)  # (1, samples)
                out = _df_enhance(self.model, self.df_state, t)
            y48 = out.squeeze(0).detach().cpu().numpy().astype(np.float32, copy=False)
            y = self._resample(y48, DF_SR, self.in_sr)
            # keep the block length exactly what the caller handed us
            if len(y) >= n:
                return np.ascontiguousarray(y[:n])
            out_buf = np.zeros(n, dtype=np.float32)
            out_buf[: len(y)] = y
            return out_buf
        except Exception as e:  # noqa: BLE001 - disable and pass through
            self.error = repr(e)
            self.ok = False
            return mono

    def reset(self):
        """Rebuild the DF state so a stream restart starts clean."""
        if not _HAS_DF:
            return
        try:
            self.model, self.df_state, _ = _df_init()
            self.ok = True
            self.error = None
        except Exception as e:  # noqa: BLE001
            self.error = repr(e)
            self.ok = False
