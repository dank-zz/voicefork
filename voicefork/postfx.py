"""Optional post-conversion polish for AI voices.

A subtle chain applied AFTER RVC, meant to tame the thin "sheen" that some
voices/models leave on sibilants and the very top end:

  1. high-pass   - drop sub-bass rumble the model sometimes invents
  2. de-ess      - gentle, dynamic pull-down of the sibilance band (~6 kHz)
  3. EQ tilt     - a small high-shelf cut so the top is less glassy

Everything is pure numpy/scipy and runs per block with carried-over filter
state, so it's click-free across block boundaries. It is OFF by default and,
when on, defaults to a very light touch - this is polish, not an effect.

Layout + DSP by Dank (Voicefork).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

try:  # scipy is a dependency, but never let a bad import kill the audio path
    from scipy.signal import butter, lfilter, lfilter_zi, sosfilt, sosfilt_zi
    _SCIPY = True
except Exception:  # noqa: BLE001
    _SCIPY = False


@dataclass
class PostFXSettings:
    """All knobs are gentle on purpose. `amount` (0..1) scales the de-ess and
    tilt so the user has one dial if they don't want to tweak each stage."""
    enabled: bool = False
    amount: float = 0.5           # 0 = neutral, 1 = the full (still subtle) chain
    highpass_hz: float = 90.0     # 0 disables the high-pass
    deess_hz: float = 6000.0      # centre of the sibilance band we watch
    deess_reduction: float = 0.35  # max fraction of the sibilance band removed
    tilt_db: float = -1.5         # high-shelf gain (negative = tame the top)
    tilt_hz: float = 4500.0


def _highshelf(sr: float, f0: float, gain_db: float):
    """RBJ cookbook high-shelf biquad -> (b, a). S=1 (gentle slope)."""
    A = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * np.pi * (f0 / sr)
    cw, sw = np.cos(w0), np.sin(w0)
    S = 1.0
    alpha = sw / 2.0 * np.sqrt((A + 1.0 / A) * (1.0 / S - 1.0) + 2.0)
    two_sqrtA_alpha = 2.0 * np.sqrt(A) * alpha
    b0 = A * ((A + 1.0) + (A - 1.0) * cw + two_sqrtA_alpha)
    b1 = -2.0 * A * ((A - 1.0) + (A + 1.0) * cw)
    b2 = A * ((A + 1.0) + (A - 1.0) * cw - two_sqrtA_alpha)
    a0 = (A + 1.0) - (A - 1.0) * cw + two_sqrtA_alpha
    a1 = 2.0 * ((A - 1.0) - (A + 1.0) * cw)
    a2 = (A + 1.0) - (A - 1.0) * cw - two_sqrtA_alpha
    b = np.array([b0, b1, b2], dtype=np.float64) / a0
    a = np.array([1.0, a1 / a0, a2 / a0], dtype=np.float64)
    return b, a


class PostFX:
    """Stateful per-block post chain. Build once per stream/samplerate; call
    process() on each converted block. All filter state is carried between
    blocks, so switching it on/off live is click-free enough for polish."""

    def __init__(self, sr: int, settings: PostFXSettings):
        self.sr = int(sr)
        self.s = settings
        self.ok = _SCIPY
        self._build()

    def _build(self):
        if not self.ok:
            return
        sr = self.sr
        nyq = sr / 2.0
        amt = float(np.clip(self.s.amount, 0.0, 1.0))

        # 1) high-pass (fixed, not scaled by amount: it only removes rumble)
        self._hp = None
        if self.s.highpass_hz and self.s.highpass_hz > 0:
            wc = min(self.s.highpass_hz / nyq, 0.99)
            self._hp = butter(2, wc, btype="high", output="sos")
            self._hp_zi = sosfilt_zi(self._hp).astype(np.float64)

        # 2) de-ess: a sibilance-band high-pass we watch + a one-pole envelope.
        self._deess_red = float(np.clip(self.s.deess_reduction * amt, 0.0, 0.9))
        self._sib = None
        if self._deess_red > 0:
            wc = min(self.s.deess_hz / nyq, 0.98)
            self._sib = butter(2, wc, btype="high", output="sos")
            self._sib_zi = sosfilt_zi(self._sib).astype(np.float64)
            # ~2 ms one-pole follower on the rectified band
            tau = 0.002
            self._env_a = float(np.exp(-1.0 / (tau * sr)))
            eb = np.array([1.0 - self._env_a], dtype=np.float64)
            ea = np.array([1.0, -self._env_a], dtype=np.float64)
            self._env_b, self._env_a_coef = eb, ea
            self._env_zi = (lfilter_zi(eb, ea) * 0.0).astype(np.float64)
            # threshold the band envelope is compared against (quiet-ish)
            self._thr = 0.03

        # 3) EQ tilt high-shelf, scaled by amount
        self._tilt = None
        tilt_db = float(self.s.tilt_db) * amt
        if abs(tilt_db) > 0.01 and self.s.tilt_hz < nyq:
            b, a = _highshelf(sr, self.s.tilt_hz, tilt_db)
            self._tilt_b, self._tilt_a = b, a
            self._tilt = True
            self._tilt_zi = (lfilter_zi(b, a) * 0.0).astype(np.float64)

    def reset(self):
        """Zero all carried state (call on voice switch / stream restart)."""
        self._build()

    def process(self, x: np.ndarray) -> np.ndarray:
        if not self.ok or not self.s.enabled or x is None or len(x) == 0:
            return x
        y = x.astype(np.float64, copy=True)

        if self._hp is not None:
            y, self._hp_zi = sosfilt(self._hp, y, zi=self._hp_zi)

        if self._sib is not None:
            sib, self._sib_zi = sosfilt(self._sib, y, zi=self._sib_zi)
            rect = np.abs(sib)
            env, self._env_zi = lfilter(self._env_b, self._env_a_coef, rect, zi=self._env_zi)
            over = np.maximum(env - self._thr, 0.0)
            reduction = over / (over + self._thr + 1e-6)   # 0..1, smooth
            band_gain = 1.0 - self._deess_red * reduction  # per-sample gain in band
            y = y - (1.0 - band_gain) * sib                 # subtract attenuated sibilance

        if self._tilt is not None:
            y, self._tilt_zi = lfilter(self._tilt_b, self._tilt_a, y, zi=self._tilt_zi)

        return y.astype(np.float32, copy=False)
