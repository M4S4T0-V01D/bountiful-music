"""Mastering: named loudness profiles and the master chains that reach them."""
from __future__ import annotations

import numpy as np
from scipy import ndimage, signal

try:
    from ..core import dsp
except ImportError:                     # flat import (bountiful/ on sys.path), as the scripts run
    from core import dsp

# integrated loudness targets (LUFS). A song names its profile in the IR (master.profile); a song that states
# master.target_lufs keeps that value, so legacy songs master as they always have.
PROFILES: dict[str, float] = {"streaming": -14.0, "club": -11.0, "loud": -10.0, "skyport": -11.0}
DEFAULT_PROFILE = "club"


def target_lufs(master: dict | None, default: float | None = None) -> float:
    """the loudness a song masters to: its own target_lufs, else its profile's, else `default`, else club"""
    master = master or {}
    if master.get("target_lufs") is not None:
        return float(master["target_lufs"])
    prof = master.get("profile")
    if prof is not None and prof not in PROFILES:
        raise ValueError(f"unknown loudness profile {prof!r} (known: {', '.join(PROFILES)})")
    if prof is not None:
        return PROFILES[prof]
    return PROFILES[DEFAULT_PROFILE] if default is None else float(default)


def limit(y: np.ndarray, ceil_db: float, sr: int) -> np.ndarray:
    """Skyport's brickwall: 4x oversampled peaks, 3 ms hold, attack ahead of the peak, 80 ms release"""
    c = dsp.db(ceil_db)
    pk = np.abs(signal.resample_poly(y, 4, 1, axis=0)).max(axis=1).reshape(-1, 4).max(axis=1)[:len(y)]
    g = np.minimum(1.0, c / np.maximum(pk, 1e-9))
    g = ndimage.minimum_filter1d(g, int(0.003 * sr), origin=0)
    rel = np.exp(-1 / (0.08 * sr))
    g = signal.lfilter([1 - rel], [1, -rel], g[::-1])[::-1]
    g = np.minimum(g, ndimage.minimum_filter1d(np.minimum(1.0, c / np.maximum(pk, 1e-9)), 32))
    return (y * g[:, None]).astype(np.float32)


def skyport(mix: np.ndarray, sr: int, length_s: float, target: float = -11.0, ceiling_db: float = -1.2,
            true_peak: float = -1.0, fade_in: float = 0.05, fade_out: float = 2.2, passes: int = 4) -> np.ndarray:
    """Skyport's master: glue gain 1.5 dB under the target, gentle tanh saturation, end fades, then `passes` rounds
    of gain-to-target and limiting, and a final trim to the true-peak ceiling. `mix` (n, 2) is not changed."""
    import pyloudnorm as pyln
    meter = pyln.Meter(sr)
    mix = mix.copy()
    mix *= dsp.db(target - 1.5 - meter.integrated_loudness(mix))
    mix = np.tanh(mix * 1.15) / 1.15
    mix = mix.astype(np.float32)
    end = dsp.envelope([(0, 0), (fade_in, 1), (length_s - fade_out, 1), (length_s, 0)], len(mix), sr)
    mix *= end[:, None]
    for _ in range(passes):
        mix *= dsp.db(target - meter.integrated_loudness(mix))
        mix = limit(mix, ceiling_db, sr)
    tp = dsp.true_peak_db(mix)
    if tp > true_peak:
        mix *= dsp.db(true_peak - tp)
    return mix.astype(np.float32)
