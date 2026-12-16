"""Audio helpers shared by the makers, the singles and the pipeline.

Two filter families exist in the catalogue and both are kept: Skyport filters causally (sosfilt), the jazz-hop
singles filter zero-phase (sosfiltfilt). Pick with `zero_phase`; changing a song's family changes its sound.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence

import numpy as np
from scipy import signal


def db(x: float) -> float:
    """decibels -> linear gain"""
    return 10 ** (x / 20)


def sos(kind: str, f, sr: int, order: int = 2) -> np.ndarray:
    return signal.butter(order, f, kind, fs=sr, output="sos")


def filt(x: np.ndarray, kind: str, f, sr: int, order: int = 2, zero_phase: bool = False) -> np.ndarray:
    """Butterworth lowpass/highpass/bandpass along axis 0, as float32"""
    run = signal.sosfiltfilt if zero_phase else signal.sosfilt
    return run(sos(kind, f, sr, order), x, axis=0).astype(np.float32)


def true_peak_db(x: np.ndarray) -> float:
    """peak of the 4x oversampled signal, dBTP"""
    return 20 * np.log10(np.max(np.abs(signal.resample_poly(x, 4, 1, axis=0))) + 1e-12)


def envelope(points: Sequence[tuple[float, float]], n: int, sr: int) -> np.ndarray:
    """(seconds, value) breakpoints, linearly interpolated over n samples, float32"""
    ts, vs = zip(*points)
    return np.interp(np.arange(n) / sr, ts, vs).astype(np.float32)


def duck(times: Iterable[float], n: int, sr: int, depth_db: float, length: int, tau: float) -> np.ndarray:
    """a sidechain gain curve (n samples, 1-D): at each time (seconds) the gain drops by depth_db and recovers
    exponentially with time constant tau (samples) over length samples. Overlaps keep the deeper gain.
    Skyport: length = int(release * 3 * sr), tau = release * sr.
    Jazz-hop singles: length = int(release * sr), tau = 0.35 * length."""
    g = np.ones(n, np.float32)
    shape = 1 - (1 - db(-depth_db)) * np.exp(-np.arange(length) / tau)
    for t in times:
        a = int(t * sr)
        m = min(length, n - a)
        if m > 0:
            g[a:a + m] = np.minimum(g[a:a + m], shape[:m])
    return g


def loudness(x: np.ndarray, sr: int) -> float:
    """integrated loudness (LUFS, BS.1770 via pyloudnorm)"""
    import pyloudnorm as pyln
    return pyln.Meter(sr).integrated_loudness(x)


def level(x: np.ndarray, lufs: float, sr: int) -> np.ndarray:
    """x scaled to an integrated loudness; silence is returned unchanged"""
    have = loudness(x, sr)
    return (x * db(lufs - have)).astype(np.float32) if np.isfinite(have) else x
