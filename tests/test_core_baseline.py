#!/usr/bin/env python3
"""bountiful/core against the code it replaces. The helpers are taken from each script's own source (by AST, so
no script runs) and fed the same inputs as core: the MIDI writers must match byte for byte, the DSP to the bit,
and core's instruments.toml writer must match the one in renderer/studio/midi_studio.py.
Run: python -I tests/test_core_baseline.py"""
from __future__ import annotations

import ast
import struct
import sys
import tomllib
from pathlib import Path

import numpy as np
from scipy import signal

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bountiful"))

from core import dsp, instruments, midi  # noqa: E402
from pipeline import mix as pmix  # noqa: E402

SKYPORT = "skyport"
# the singles with a 5-field STEMS (program, bank, channel, reverb, gain) and a FORM-driven tempo track
SINGLES = ["lighthouse_late", "ninth_street", "paper_lanterns", "sapporo", "sonora", "window_frost"]
HELPERS = {"vlq", "chunk", "smf", "tempo_track", "stem_track", "db", "sos", "filt", "true_peak_db", "env", "duck"}
SR, PPQ = 44100, 480


def script(name: str) -> Path:
    """a script's source: the one-off songs live in catalog/, the ones the product still uses in bountiful/"""
    return next(p for p in (ROOT / "catalog" / f"{name}.py", ROOT / "bountiful" / f"{name}.py") if p.exists())


def extract(path: Path, names: set[str], env: dict) -> dict:
    """the named top-level functions of a file, defined in a namespace holding env"""
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    ns = {"np": np, "signal": signal, "struct": struct, **env}
    exec(compile(ast.Module(body=body, type_ignores=[]), str(path), "exec"), ns)
    return ns


def song(rng: np.random.Generator, n: int = 200):
    """notes that touch (an end on the next start) and pile up on one tick, CC11 and pitch bends"""
    notes = []
    t = 0.0
    for _ in range(n):
        d = float(rng.choice([0.25, 0.5, 1 / 3, 0.75, 1.0]))
        notes.append((t, d, int(rng.integers(30, 100)), int(rng.integers(20, 127))))
        if rng.random() < 0.3:
            notes.append((t, d, int(rng.integers(30, 100)), 90))
        t += d if rng.random() < 0.7 else 0
    ctrl = [(float(b), (0xB0, 11, int(rng.integers(0, 127)))) for b in rng.uniform(0, t, 30)]
    ctrl += [(float(b), (0xE0, 0, int(rng.integers(0, 127)))) for b in rng.uniform(0, t, 10)]
    return notes, ctrl


def test_midi_writers_match_every_script():
    rng = np.random.default_rng(1)
    notes, ctrl = song(rng)
    sky_ctrl = [(b, bytes(m)) for b, m in ctrl]
    for bpm in (120, 117, 93.5):
        ns = extract(ROOT / "bountiful" / f"{SKYPORT}.py", HELPERS,
                     {"BPM": bpm, "PPQ": PPQ, "STEMS": {"ep": (5, 3, 40)}, "NOTES": {"ep": notes},
                      "CTRL": {"ep": sky_ctrl}})
        old = ns["smf"]([ns["tempo_track"](), ns["stem_track"]("ep")])
        new = midi.smf([midi.tempo_track(bpm, PPQ), midi.part_track("ep", 3, 5, PPQ, notes, ctrl, reverb=40)], PPQ)
        assert old == new, (SKYPORT, bpm)
        assert ns["vlq"](0x0FFFFFFF) == midi.vlq(0x0FFFFFFF)
    # meter changes: 4/4, 3/4 at bar 3, back to 4/4 at bar 5
    form = [("a", 4, 0, 0), ("a", 4, 0, 0), ("b", 3, 0, 0), ("b", 3, 0, 0), ("c", 4, 0, 0)]
    starts = [0.0, 4.0, 8.0, 11.0, 14.0]
    meters = [(s, m) for s, (_s, m, _c, _i) in zip(starts, form)]
    for name in SINGLES:
        ns = extract(script(name), HELPERS,
                     {"BPM": 84, "PPQ": PPQ, "FORM": form, "BAR_START": starts,
                      "STEMS": {"keys": (4, 8, 2, 50, 1.0)}, "NOTES": {"keys": notes}, "CTRL": {"keys": sky_ctrl}})
        old = ns["smf"]([ns["tempo_track"](), ns["stem_track"]("keys")])
        new = midi.smf([midi.tempo_track(84, PPQ, meters),
                        midi.part_track("keys", 2, 4, PPQ, notes, ctrl, bank=8, reverb=50)], PPQ)
        assert old == new, name


def test_dsp_matches_both_families():
    rng = np.random.default_rng(2)
    n = SR * 2
    x = (rng.standard_normal((n, 2)) * 0.2).astype(np.float32)
    times_beats = [0.0, 1.0, 1.25, 3.5, 3.9]
    pts = [(0, 0), (0.05, 1), (1.2, 0.4), (2.0, 0)]
    spb = 0.5
    sky = extract(ROOT / "bountiful" / f"{SKYPORT}.py", HELPERS, {"SR": SR, "N": n, "pmix": pmix})
    for kind, f in (("lowpass", 3000), ("highpass", 200), ("bandpass", [2000, 5500])):
        assert np.array_equal(sky["filt"](x, kind, f), dsp.filt(x, kind, f, SR)), kind
        assert np.array_equal(sky["filt"](x, kind, f, 4), dsp.filt(x, kind, f, SR, 4)), kind
    assert sky["db"](-6.0) == dsp.db(-6.0)
    assert sky["true_peak_db"](x) == dsp.true_peak_db(x)
    assert np.array_equal(sky["env"](pts), dsp.envelope(pts, n, SR))
    secs = [b * spb for b in times_beats]
    for depth, rel in ((4.5, 0.16), (7.0, 0.11)):
        assert np.array_equal(sky["duck"](secs, depth, rel)[:, 0],
                              dsp.duck(secs, n, SR, depth, int(rel * 3 * SR), rel * SR)), (depth, rel)
    for name in ("sonora", "window_frost"):
        ns = extract(script(name), HELPERS, {"SR": SR, "SPB": spb})
        for kind, f in (("lowpass", 3000), ("highpass", 200)):
            assert np.array_equal(ns["filt"](x, kind, f), dsp.filt(x, kind, f, SR, zero_phase=True)), (name, kind)
        assert ns["true_peak_db"](x) == dsp.true_peak_db(x)
        assert np.array_equal(ns["env"](pts, n)[:, 0], dsp.envelope(pts, n, SR))
        length = int(0.12 * SR)
        assert np.array_equal(ns["duck"](times_beats, n, 6.0)[:, 0],
                              dsp.duck(secs, n, SR, 6.0, length, 0.35 * length)), name


def test_instrument_map_writer_matches_midi_studio():
    ref = extract(ROOT / "renderer" / "studio" / "midi_studio.py", {"_val", "_key", "to_toml"},
                  {"json": __import__("json"), "re": __import__("re")})
    cfgs = [{"version": 2, "meta": {"title": "Tëst \"q\"", "bpm": 120.123456}, "mix": {"hall": 0.25, "on": True},
             "master": {"lufs": -11.0}, "sends": {"hall": {"rt60": 2.6}},
             "tracks": {"drums": {"kind": "kit", "map": {"36": "kick.wav", "38 snare": "s.wav"},
                                  "sounds": {"a": [1, 2.5]}, "stems": {"x": "y"}, "gain_db": -3}},
             "automation": [{"track": "ep", "points": [[0, 1.0], [4, 0.5]]}]}]
    cfgs += [tomllib.loads(f.read_text(encoding="utf-8")) for f in sorted((ROOT / "tracks").glob("*/instruments.toml"))]
    for cfg in cfgs:
        assert instruments.to_toml(cfg) == ref["to_toml"](cfg), cfg.get("meta")
        assert tomllib.loads(instruments.to_toml(cfg)) == tomllib.loads(ref["to_toml"](cfg))


def test_level_reaches_target():
    x = (np.random.default_rng(3).standard_normal((SR * 3, 2)) * 0.1).astype(np.float32)
    assert abs(dsp.loudness(dsp.level(x, -20.0, SR), SR) + 20.0) < 0.01
    assert dsp.level(np.zeros((SR, 2), np.float32), -20.0, SR).max() == 0


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok    {name}")
            except Exception as ex:
                fails += 1
                import traceback
                traceback.print_exc()
                print(f"FAIL  {name}: {ex}")
    sys.exit(1 if fails else 0)
