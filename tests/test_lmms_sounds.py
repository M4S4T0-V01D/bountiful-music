#!/usr/bin/env python3
"""LMMS sounds (lmms_sounds.py): the catalog, giving a part an LMMS sound and taking it back, the octave check.
The parts that need LMMS are skipped when it isn't installed.
Run: python tests/test_lmms_sounds.py"""
from __future__ import annotations

import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bountiful"))
import lmms_sounds as LS  # noqa: E402

TOML = """seed = 1

[tracks.lead]
kind = "polylead"
preset = "seq-pluck.json"
hp = 220
sends = { echo = 0.25 }
gain_db = -9.0
transpose = 12

[tracks.drums]
kind = "drums"
"""


def song() -> Path:
    d = Path(tempfile.mkdtemp())
    (d / "instruments.toml").write_text(TOML)
    return d


def test_the_catalog_has_every_family():
    gs = " ".join(LS.groups())
    for fam in ("ZynAddSubFX", "Mallets STK", "Calf Organ", "TripleOscillator", "built-in"):
        assert fam in gs, fam
    ids = [e["id"] for e in LS.catalog()]
    assert len(ids) > 1000 and len(ids) == len(set(ids))
    assert not any(e["group"] in LS.SILENT_GROUPS for e in LS.catalog())


def test_find_and_get():
    assert all("marimba" in e["name"].lower() for e in LS.find("marimba"))
    e = LS.get("soft flute")
    assert e["voice"] == {"zyn": "Collection/0057-Soft Flute.xiz"}
    assert LS.get(e["id"]) is e
    try:
        LS.get("no such sound anywhere")
        raise AssertionError("expected a KeyError")
    except KeyError:
        pass


def test_a_part_keeps_its_mix_and_falls_back_to_its_sound():
    t = LS.track_for("soft flute", tomllib.loads(TOML)["tracks"]["lead"], transpose=-12)
    assert t["kind"] == "lmms" and t["voice"]["zyn"].endswith("Soft Flute.xiz")
    assert t["hp"] == 220 and t["gain_db"] == -9.0 and t["sends"] == {"echo": 0.25}
    assert t["fallback"] == {"kind": "polylead", "preset": "seq-pluck.json"}
    assert "transpose" not in t                  # the part's +12 and the sound's measured -12 cancel
    again = LS.track_for("marimba", t)
    assert again["fallback"] == t["fallback"]


def test_set_and_restore_a_part():
    d = song()
    try:
        LS.set_parts(d, {"lead": "soft flute"}, tuned=False, log=lambda *_: None)
        cfg = tomllib.loads((d / "instruments.toml").read_text())
        assert cfg["tracks"]["lead"]["kind"] == "lmms" and cfg["tracks"]["drums"]["kind"] == "drums" and cfg["seed"] == 1
        assert list(LS.parts(d)) == ["lead"]
        assert LS.current(cfg["tracks"]["lead"]).startswith("LMMS: Soft Flute")
        back = LS.restore_part(d, "lead")
        assert back["kind"] == "polylead" and back["gain_db"] == -9.0
        try:
            LS.set_parts(d, {"vox": "choir"}, tuned=False)
            raise AssertionError("expected a KeyError")
        except KeyError:
            pass
    finally:
        shutil.rmtree(d)


def test_the_octave_check_reads_a_spectrum():
    sr, hz = LS.SR, 261.63
    t = np.arange(int(0.9 * sr)) / sr
    tone = lambda f0, ks: sum(np.sin(2 * np.pi * f0 * k * t) / k for k in ks)
    assert LS._octave(tone(hz, (1, 2, 3, 4)), hz) == 0
    assert LS._octave(tone(hz / 2, (1, 2, 3)), hz) == 12
    assert LS._octave(tone(hz * 2, (1, 2, 3)), hz) == -12
    assert LS._octave(np.zeros_like(t), hz) == 0


def test_lmms_renders_a_preview_and_a_tuning():
    if not LS.available():
        print("  (LMMS not installed: skipped)")
        return
    e = LS.get("mallets-stk-physical-models-marimba")
    x, sr = LS.audition(dict(e, preview=None))
    assert x.ndim == 2 and x.shape[1] == 2 and np.abs(x).max() > 0.1 and sr == LS.SR
    assert LS.tune([e], write=False)[e["id"]] == 0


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
