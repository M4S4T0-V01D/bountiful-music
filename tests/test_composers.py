#!/usr/bin/env python3
"""The composer interface: the registry, and the seeded composer giving exactly the songs skyport.py makes.
Run: BOUNTIFUL_ENGINE=$PWD/renderer python -I tests/test_composers.py"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bountiful import composers  # noqa: E402
from bountiful.core import ir  # noqa: E402

SEEDS = [None, 1, 5, 17, 24]


def dry_md5(seed):
    args = ["--seed", str(seed)] if seed is not None else []
    out = subprocess.run([sys.executable, str(ROOT / "bountiful" / "skyport.py"), "--dry", *args],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)["midi_md5"]


def test_registry():
    have = composers.available()
    assert "seeded" in have and isinstance(have["seeded"], composers.Composer)
    assert "skyport" in composers.get("seeded").styles()
    for bad in (lambda: composers.get("nope"), lambda: composers.get("seeded").compose("nope")):
        try:
            bad()
            raise AssertionError("expected ComposerError")
        except composers.ComposerError:
            pass
    try:
        composers.register(object())
        raise AssertionError("expected TypeError")
    except TypeError:
        pass


def test_seeded_composer_gives_skyports_songs_note_for_note():
    seeded = composers.get("seeded")
    for seed in SEEDS:
        song = seeded.compose("skyport", seed=seed)
        assert not ir.validate(song)
        o = song["origin"]
        assert (o["composer"], o["style"], o["seed"], o["lmms"]) == ("skyport", "skyport", seed, False)
        assert hashlib.md5(ir.to_midi(song)).hexdigest() == dry_md5(seed), seed
        assert [p["name"] for p in song["parts"]][:3] == ["ep", "marimba", "glock"]
        assert sum(s["bars"] for s in song["sections"]) == song["extra"]["plan"]["bars"]
        if seed is None:
            assert song["meta"]["title"] == "Skyport '97" and ir.bpm(song) == 120


def test_a_title_only_names_the_song():
    seeded = composers.get("seeded")
    a, b = seeded.compose("skyport", seed=5), seeded.compose("skyport", seed=5, title="Some Name")
    assert b["meta"]["title"] == "Some Name" and a["parts"] == b["parts"]


def test_the_ir_survives_json():
    song = composers.get("seeded").compose("skyport", seed=17)
    assert ir.migrate(json.loads(ir.dumps(song))) == song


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
