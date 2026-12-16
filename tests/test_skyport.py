#!/usr/bin/env python3
"""The seeded song maker (skyport.py): no seed is still Skyport '97 note for note, seeds make different songs,
a title doesn't change the song, and every seed's lead fits its chords. Uses --dry (MIDI only, no audio).
Run: python tests/test_skyport.py"""
from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKYPORT_MD5 = "79ff9de430f0099579cc47fb5bb0dca4"
# seeded songs, pinned 2026-12-16 (v0.3.0+): a change here means a released seed no longer makes the same song
SEED_MD5 = {1: "adb5de3a672dae6e0c0119768cf50f37", 5: "7e59fa64b39a2895ba9d31dbccb2e2c2",
            17: "2d33c9064b97c77b7866a4143292ead6", 24: "0ca7ee723331dc1191116d10bd64c85e"}


def dry(*args: str) -> dict:
    out = subprocess.run([sys.executable, str(ROOT / "bountiful" / "skyport.py"), "--dry", *args],
                         capture_output=True, text=True, check=True, cwd=ROOT).stdout
    return json.loads(out)


def test_no_seed_is_skyport_note_for_note():
    d = dry()
    assert d["midi_md5"] == SKYPORT_MD5, d["midi_md5"]
    assert d["plan"]["title"] == "Skyport '97" and d["out"].endswith("skyport-97")


def test_seeds_keep_their_songs():
    with ThreadPoolExecutor(4) as ex:
        got = dict(ex.map(lambda s: (s, dry("--seed", str(s))["midi_md5"]), SEED_MD5))
    assert got == SEED_MD5, got


def test_seeds_make_different_songs():
    a, b = dry("--seed", "17")["plan"], dry("--seed", "5")["plan"]
    assert dry("--seed", "17")["plan"] == a          # a seed is repeatable
    assert (a["key"], a["bpm"]) != (b["key"], b["bpm"])
    assert a["chords"] != b["chords"] and a["hook"] != b["hook"] and a["chorus_tune"] != b["chorus_tune"]


def test_a_title_does_not_change_the_song():
    a, b = dry("--seed", "17"), dry("--seed", "17", "--title", "Clearwater Login")
    assert a["midi_md5"] != SKYPORT_MD5 and b["out"].endswith("clearwater-login")
    pa, pb = dict(a["plan"]), dict(b["plan"])
    assert pb.pop("title") == "Clearwater Login"
    pa.pop("title")
    assert pa == pb


def test_every_seed_fits_its_chords_and_length():
    with ThreadPoolExecutor(8) as ex:
        runs = list(ex.map(lambda s: (s, dry("--seed", str(s))), range(1, 25)))
    for s, d in runs:
        assert not d["fits"], (s, d["fits"][:3])
        assert d["midi_md5"] != SKYPORT_MD5, s
        assert 165 <= d["plan"]["length_s"] <= 180, (s, d["plan"]["length_s"])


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
