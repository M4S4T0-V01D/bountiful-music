#!/usr/bin/env python3
"""The shared pipeline (bountiful/pipeline): loudness profiles, Skyport's mix and master as reusable functions, and
the renderer's opt-in gain staging.

The reference_* functions below are Skyport's mix and master code as it was before it moved (main() in
skyport.py, 2026-12-16), kept verbatim apart from passing sr/n in. The pipeline must give the same bytes.
BOUNTIFUL_SLOW=1 also renders Skyport '97 in full and checks it against tests/fingerprints/skyport-97.json.
Run: BOUNTIFUL_ENGINE=$PWD/renderer python -I tests/test_pipeline.py"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
from scipy import ndimage, signal

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "bountiful")]

from bountiful.pipeline import master as PM  # noqa: E402
from bountiful.pipeline import mix as PX  # noqa: E402

SR = 44100


def noise(seconds: float, seed: int, gain: float = 0.2) -> np.ndarray:
    return (np.random.default_rng(seed).standard_normal((int(seconds * SR), 2)) * gain).astype(np.float32)


def same(a: np.ndarray, b: np.ndarray) -> bool:
    return a.dtype == b.dtype and a.shape == b.shape and a.tobytes() == b.tobytes()


# --- Skyport's code before the move, frozen ------------------------------------------------------------------

def _db(x):
    return 10 ** (x / 20)


def _filt(x, kind, f, order=2):
    return signal.sosfilt(signal.butter(order, f, kind, fs=SR, output="sos"), x, axis=0).astype(np.float32)


def _env(pts, n):
    ts, vs = zip(*pts)
    return np.interp(np.arange(n) / SR, ts, vs).astype(np.float32)


def _true_peak_db(x):
    return 20 * np.log10(np.max(np.abs(signal.resample_poly(x, 4, 1, axis=0))) + 1e-12)


def _level(x, lufs):
    have = pyln.Meter(SR).integrated_loudness(x)
    return (x * _db(lufs - have)).astype(np.float32) if np.isfinite(have) else x


def reference_master(mix, length_s, target):
    meter = pyln.Meter(SR)
    mix = mix.copy()
    mix *= _db(target - 1.5 - meter.integrated_loudness(mix))
    mix = np.tanh(mix * 1.15) / 1.15
    mix = mix.astype(np.float32)
    end = _env([(0, 0), (0.05, 1), (length_s - 2.2, 1), (length_s, 0)], len(mix))
    mix *= end[:, None]

    def limit(y, ceil_db):
        c = _db(ceil_db)
        pk = np.abs(signal.resample_poly(y, 4, 1, axis=0)).max(axis=1).reshape(-1, 4).max(axis=1)[:len(y)]
        g = np.minimum(1.0, c / np.maximum(pk, 1e-9))
        g = ndimage.minimum_filter1d(g, int(0.003 * SR), origin=0)
        rel = np.exp(-1 / (0.08 * SR))
        g = signal.lfilter([1 - rel], [1, -rel], g[::-1])[::-1]
        g = np.minimum(g, ndimage.minimum_filter1d(np.minimum(1.0, c / np.maximum(pk, 1e-9)), 32))
        return (y * g[:, None]).astype(np.float32)

    for _ in range(4):
        mix *= _db(target - meter.integrated_loudness(mix))
        mix = limit(mix, -1.2)
    tp = _true_peak_db(mix)
    if tp > -1.0:
        mix *= _db(-1.0 - tp)
    return mix.astype(np.float32)


def reference_bus(st, levels, sends, group, by_lmms, lmms_hall, n):
    loud = lambda x: pyln.Meter(SR).integrated_loudness(x)  # noqa: E731
    measured, groups = {}, {g: np.zeros((n, 2), np.float32) for g in ("drums", "bass", "music", "atmos")}
    hall_in, echo_in = np.zeros((n, 2), np.float32), np.zeros((n, 2), np.float32)
    for name, x in st.items():
        x = _level(x, levels[name])
        measured[name] = round(loud(x), 2)
        h, e = sends.get(name, (0, 0))
        if name in by_lmms:
            h += lmms_hall
        hall_in += x * h
        echo_in += x * e
        groups[group.get(name, "music")] += x
    return measured, groups, hall_in, echo_in


def reference_gloss(mix):
    mix = _filt(mix, "highpass", 38)
    return mix + 0.4 * _filt(mix, "bandpass", [2000, 5500]) + 0.45 * _filt(mix, "highpass", 4500) + 0.25 * _filt(mix, "highpass", 9000)


def reference_echo(x, beats, spb, n, fb=0.35, taps=6):
    d = int(beats * spb * SR)
    out = np.zeros_like(x)
    for k in range(1, taps + 1):
        g = fb ** k
        sl = x[:n - d * k] * g
        if k % 2:
            sl = sl[:, ::-1]
        out[d * k:] += sl
    return _filt(_filt(out, "highpass", 400), "lowpass", 6000)


def reference_reverb(x, rt60, seed, n, lp=7000):
    r = np.random.default_rng(seed)
    m = int(rt60 * SR)
    t = np.arange(m) / SR
    ir = r.standard_normal((m, 2)) * np.exp(-6.9 * t / rt60)[:, None]
    ir[: int(0.012 * SR)] = 0
    ir = _filt(ir, "lowpass", lp)
    ir /= np.sqrt(np.sum(ir ** 2, axis=0))
    return np.stack([signal.fftconvolve(x[:, c], ir[:, c])[:n] for c in range(2)], 1).astype(np.float32)


# --- tests -----------------------------------------------------------------------------------------------------

def test_loudness_profiles():
    assert PM.PROFILES["streaming"] == -14.0 and PM.PROFILES["club"] == -11.0 and PM.PROFILES["loud"] == -10.0
    assert PM.target_lufs({"profile": "streaming"}) == -14.0
    assert PM.target_lufs({"profile": "loud", "target_lufs": -9.5}) == -9.5     # a song's own value wins
    assert PM.target_lufs({}, default=-12.0) == -12.0                           # legacy default kept
    assert PM.target_lufs(None) == -11.0
    assert PM.target_lufs({"profile": "skyport", "target_lufs": -11.0, "true_peak_db": -1.0}) == -11.0
    try:
        PM.target_lufs({"profile": "very-loud"})
        raise AssertionError("an unknown profile must not fall back silently")
    except ValueError:
        pass


def test_master_is_skyports_chain():
    mix = noise(8.0, 1) * np.linspace(0.2, 1.5, int(8 * SR), dtype=np.float32)[:, None]
    for target in (-11.0, -14.0):
        assert same(PM.skyport(mix, SR, 8.0, target), reference_master(mix, 8.0, target)), target
    before = mix.copy()
    PM.skyport(mix, SR, 8.0)
    assert same(mix, before)                     # the input is not changed


def test_bus_is_skyports_loop():
    n = int(4 * SR)
    st = {"kick": noise(4, 2, 0.5), "bass": noise(4, 3, 0.1), "ep": noise(4, 4), "air": noise(4, 5, 0.05),
          "silent": np.zeros((n, 2), np.float32)}
    levels = {"kick": -18.0, "bass": -21.5, "ep": -25.5, "air": -40.0, "silent": -30.0}
    sends = {"ep": (0.2, 0.1), "air": (0.5, 0)}
    group = {"kick": "drums", "bass": "bass", "air": "atmos"}
    for by_lmms in ([], ["ep", "bass"]):
        seen = []
        b = PX.bus(st, levels, sends, group, SR, extra_hall={k: 0.12 for k in by_lmms},
                   on_stem=lambda k, x: seen.append(k))
        m, g, h, e = reference_bus(st, levels, sends, group, by_lmms, 0.12, n)
        assert b["measured"] == m and seen == list(st)
        assert list(b["groups"]) == list(g) and all(same(b["groups"][k], g[k]) for k in g)
        assert same(b["hall"], h) and same(b["echo"], e)


def test_effects_are_skyports():
    x, n = noise(3, 6), int(3 * SR)
    spb = 60 / 128
    assert same(PX.gloss(x, SR), reference_gloss(x))
    assert same(PX.echo(x, 0.75, spb, SR), reference_echo(x, 0.75, spb, n))
    assert same(PX.reverb(x, 2.6, 7, SR), reference_reverb(x, 2.6, 7, n))
    g = PX.duck([0.5, 1.0, 2.99], n, SR, 4.5)
    assert g.shape == (n, 1) and abs(float(g[int(0.5 * SR), 0]) - 10 ** (-4.5 / 20)) < 1e-6 and g[0, 0] == 1.0
    assert same(PX.pan(x[:, 0], 0.3), PX.pan(x[:, 0], 0.3)) and PX.pan(x[:, 0], 0.3).shape == (n, 2)


def _render_midi():
    spec = importlib.util.spec_from_file_location("render_midi", ROOT / "renderer" / "studio" / "render_midi.py")
    rm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rm)
    return rm


def test_gain_stage_helper():
    rm = _render_midi()
    x = noise(2, 8)[:, 0]
    y = rm.gain_stage(x, -20.0)
    assert abs(pyln.Meter(SR).integrated_loudness(y.astype(np.float64)) + 20.0) < 0.01
    z = np.zeros(SR, np.float32)
    assert rm.gain_stage(z, -20.0) is z                      # silence untouched
    s = x[: SR // 4]
    assert rm.gain_stage(s, -20.0) is s                      # too short to measure: untouched
    assert same(PX.stage(noise(2, 9), -20.0, SR), PX.stage(noise(2, 9), -20.0, SR))


def test_gain_stage_is_opt_in_and_closes_the_gap():
    """two parts 14 dB apart in velocity: the default render keeps the gap, gain staging closes it"""
    import mido
    rm = _render_midi()
    tmp = Path(tempfile.mkdtemp())
    mf = mido.MidiFile(ticks_per_beat=480)
    for name, ch, pitch, vel in (("loud", 0, 48, 127), ("soft", 1, 60, 25)):
        t = mido.MidiTrack([mido.MetaMessage("track_name", name=name)])
        for _ in range(4):
            t += [mido.Message("note_on", channel=ch, note=pitch, velocity=vel, time=0),
                  mido.Message("note_off", channel=ch, note=pitch, velocity=0, time=480)]
        mf.tracks.append(t)
    mid = tmp / "gs.mid"
    mf.save(mid)
    tracks = {"loud": {"kind": "pad", "preset": "pad-night.json"}, "soft": {"kind": "pad", "preset": "pad-night.json"}}

    def stems(mix: dict) -> dict:
        out = tmp / ("on" if mix else "off")
        cfg = {"tracks": json.loads(json.dumps(tracks)), "mix": mix, "tail_s": 0.5}
        rm.render(mid, cfg, ROOT / "renderer", out, out / "stems", do_mp3=False, log=lambda *a: None)
        import soundfile as sf
        return {k: pyln.Meter(SR).integrated_loudness(sf.read(out / "stems" / f"{k}.wav")[0]) for k in tracks}

    off, on = stems({}), stems({"gain_stage_lufs": -20.0})
    assert off["loud"] - off["soft"] > 4, off
    assert abs(on["loud"] - on["soft"]) < 1.5, on


def test_ir_carries_gain_staging_and_target():
    from bountiful.core import ir, midi
    folder = Path(tempfile.mkdtemp()) / "gs-song"
    folder.mkdir()
    (folder / "gs-song.mid").write_bytes(midi.smf([midi.tempo_track(100.0, 480)], 480))
    (folder / "instruments.toml").write_text('[master]\ntarget_lufs = -12.0\n\n[mix]\ngain_stage_lufs = -20.0\n')
    song = ir.from_track_folder(folder)
    assert song["mix"]["gain_stage_lufs"] == -20.0 and PM.target_lufs(song["master"]) == -12.0
    (folder / "instruments.toml").write_text('[master]\ntarget_lufs = -12.0\n')
    assert "gain_stage_lufs" not in ir.from_track_folder(folder)["mix"]


def test_skyport_render_fingerprint():
    """BOUNTIFUL_SLOW=1: render Skyport '97 into a scratch folder and hold it to the pinned fingerprint"""
    if os.environ.get("BOUNTIFUL_SLOW") != "1":
        print("      (skipped; BOUNTIFUL_SLOW=1 renders Skyport, about a minute)")
        return
    import soundfile as sf
    fp = json.loads((ROOT / "tests" / "fingerprints" / "skyport-97.json").read_text())
    out = Path(tempfile.mkdtemp()) / "skyport"
    subprocess.run([sys.executable, str(ROOT / "bountiful" / "skyport.py"), "--out", str(out)], check=True,
                   capture_output=True, cwd=ROOT)
    wav = next((out / "exports").glob("*.wav"))
    x, sr = sf.read(wav, dtype="float64")
    info = json.loads((out / "render_info.json").read_text())
    assert abs(len(x) / sr - fp["seconds"]) < 0.001
    assert abs(pyln.Meter(sr).integrated_loudness(x) - fp["lufs"]) <= 0.05
    assert 20 * np.log10(np.abs(signal.resample_poly(x, 4, 1, axis=0)).max()) <= fp["true_peak_dbtp"] + 0.05
    for k, v in fp["sections_lufs"].items():
        assert abs(info["sections_lufs"][k] - v) <= 0.1, (k, info["sections_lufs"][k], v)
    assert info["levels_lufs"].keys() == fp["levels_lufs"].keys()
    exact = hashlib.md5(wav.read_bytes()).hexdigest() == fp["wav_md5"] and all(
        hashlib.md5((out / "stems" / f"{k}.wav").read_bytes()).hexdigest() == v for k, v in fp["stems_md5"].items())
    print(f"      (master and stems {'byte-identical to' if exact else 'within tolerance of, not identical to'} the pin)")


if __name__ == "__main__":
    fails = 0
    for fname, fn in list(globals().items()):
        if fname.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok    {fname}")
            except Exception as ex:
                fails += 1
                import traceback
                traceback.print_exc()
                print(f"FAIL  {fname}: {ex}")
    sys.exit(1 if fails else 0)
