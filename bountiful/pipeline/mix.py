"""Mixing: stem levelling, send buses, groups, and the effects and tone moves the makers share."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence

import numpy as np
from scipy import signal

try:
    from ..core import dsp
except ImportError:                     # flat import (bountiful/ on sys.path), as the scripts run
    from core import dsp


def pan(x: np.ndarray, p: float) -> np.ndarray:
    """mono -> stereo, p in -1..1 (constant power)"""
    return np.stack([x * np.sqrt((1 - p) / 2), x * np.sqrt((1 + p) / 2)], 1).astype(np.float32)


def sweep(x: np.ndarray, pts: Sequence[tuple[float, float]], sr: int, block: int = 512) -> np.ndarray:
    """a 2nd-order lowpass whose cutoff follows (seconds, Hz) points, blockwise with the filter state carried;
    at 19 kHz and above the block passes dry. x is stereo (n, 2)."""
    ts, fs = zip(*pts)
    out = np.empty_like(x)
    zi = np.zeros((1, 2, 2))
    for a in range(0, len(x), block):
        fc = float(np.interp(a / sr, ts, fs))
        if fc >= 19000:
            out[a:a + block] = x[a:a + block]
            zi[:] = 0
            continue
        sos = signal.butter(2, fc, "lowpass", fs=sr, output="sos")
        out[a:a + block], zi = signal.sosfilt(sos, x[a:a + block], axis=0, zi=zi)
    return out


def duck(times: Iterable[float], n: int, sr: int, depth_db: float, release: float = 0.16) -> np.ndarray:
    """Skyport's sidechain pump as an (n, 1) gain: down depth_db at each time, back over 3 x release"""
    return dsp.duck(times, n, sr, depth_db, int(release * 3 * sr), release * sr)[:, None]


def reverb(x: np.ndarray, rt60: float, seed: int, sr: int, lp: float = 7000) -> np.ndarray:
    """a seeded noise-tail hall (12 ms predelay, lowpassed), energy-normalised; output length = len(x)"""
    r = np.random.default_rng(seed)
    m = int(rt60 * sr)
    t = np.arange(m) / sr
    ir = r.standard_normal((m, 2)) * np.exp(-6.9 * t / rt60)[:, None]
    ir[: int(0.012 * sr)] = 0
    ir = dsp.filt(ir, "lowpass", lp, sr)
    ir /= np.sqrt(np.sum(ir ** 2, axis=0))
    return np.stack([signal.fftconvolve(x[:, c], ir[:, c])[:len(x)] for c in range(2)], 1).astype(np.float32)


def echo(x: np.ndarray, beats: float, spb: float, sr: int, fb: float = 0.35, taps: int = 6) -> np.ndarray:
    """a ping-pong delay of `beats` (spb = seconds per beat), band-limited to 400 Hz - 6 kHz"""
    n = len(x)
    d = int(beats * spb * sr)
    out = np.zeros_like(x)
    for k in range(1, taps + 1):
        g = fb ** k
        sl = x[:n - d * k] * g
        if k % 2:
            sl = sl[:, ::-1]
        out[d * k:] += sl
    return dsp.filt(dsp.filt(out, "highpass", 400, sr), "lowpass", 6000, sr)


def bus(stems: dict[str, np.ndarray], levels: dict[str, float], sends: dict[str, tuple[float, float]],
        group_of: dict[str, str], sr: int, groups: Sequence[str] = ("drums", "bass", "music", "atmos"),
        default_group: str = "music", extra_hall: dict[str, float] | None = None,
        on_stem: Callable[[str, np.ndarray], None] | None = None) -> dict:
    """Level every stem to its LUFS, feed the hall and echo sends, and sum it into its group, in stem order.
    on_stem(name, levelled) sees each stem as it goes (to write it). Returns groups, hall, echo (send inputs)
    and measured (each stem's loudness after levelling)."""
    n = len(next(iter(stems.values())))
    out = {g: np.zeros((n, 2), np.float32) for g in groups}
    hall_in, echo_in = np.zeros((n, 2), np.float32), np.zeros((n, 2), np.float32)
    measured = {}
    for name, x in stems.items():
        x = dsp.level(x, levels[name], sr)
        measured[name] = round(dsp.loudness(x, sr), 2)
        if on_stem:
            on_stem(name, x)
        h, e = sends.get(name, (0, 0))
        h += (extra_hall or {}).get(name, 0)
        hall_in += x * h
        echo_in += x * e
        out[group_of.get(name, default_group)] += x
    return {"groups": out, "hall": hall_in, "echo": echo_in, "measured": measured}


def gloss(mix: np.ndarray, sr: int) -> np.ndarray:
    """Skyport's mix tone: a 38 Hz highpass, then a glossy air shelf (presence band plus two highpassed layers)"""
    mix = dsp.filt(mix, "highpass", 38, sr)
    return mix + 0.4 * dsp.filt(mix, "bandpass", [2000, 5500], sr) + 0.45 * dsp.filt(mix, "highpass", 4500, sr) \
        + 0.25 * dsp.filt(mix, "highpass", 9000, sr)


def stage(x: np.ndarray, lufs: float, sr: int) -> np.ndarray:
    """gain staging: x levelled to `lufs` before it is mixed (silence unchanged)"""
    return dsp.level(x, lufs, sr)
