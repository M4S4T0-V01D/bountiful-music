#!/usr/bin/env python3
"""Styles, forms and the motif writer (styles.py, motif.py): songs that differ, hooks that return, exact lengths.
Run: python tests/test_variety.py"""
from __future__ import annotations

import itertools
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bountiful"))
import electronium_song as ES  # noqa: E402
import motif as MO  # noqa: E402
import styles as STY  # noqa: E402

BOUNTIES = [1, 7, 42, 97, 1969, 3141]
_SONGS = {}


def songs(style):
    if style not in _SONGS:
        out = []
        for b in BOUNTIES:
            pl = ES.plan(str(b), style=style)
            perf = ES.perform(pl)
            out.append((pl, perf, MO.analyse(pl, perf)))
        _SONGS[style] = out
    return _SONGS[style]


def mean_cos(hs):
    return float(np.mean([MO.cos(a, b) for a, b in itertools.combinations(hs, 2)]))


def test_the_legacy_planner_is_untouched():
    pl = ES.plan("1969")
    assert "style" not in pl and pl["patch"].get("writer") != "motif"


def test_every_style_plans_and_performs():
    for st in STY.STYLES:
        pl, perf, ch = songs(st)[0]
        assert pl["style"] == st and perf["parts"]["lead"], st


def test_songs_in_one_style_differ_in_rhythm():
    for st in STY.STYLES:
        sim = mean_cos([MO.onset_hist(p["parts"]["lead"]) for _, p, _ in songs(st)])
        assert sim < 0.833, (st, sim)        # the legacy planner's songs were 0.833 alike


def test_styles_differ_from_each_other():
    hs = {st: [MO.onset_hist(p["parts"]["lead"]) for _, p, _ in songs(st)] for st in STY.STYLES}
    pairs = [MO.cos(a, b) for s, t in itertools.combinations(hs, 2) for a in hs[s] for b in hs[t]]
    assert np.mean(pairs) < 0.6, np.mean(pairs)


def test_the_hook_returns_and_fits_the_chords():
    for st in STY.STYLES:
        for pl, _, ch in songs(st):
            assert ch["hook_return"] >= 0.8, (st, pl["bounty"], ch["hook_return"])
            assert ch["chord_fit"] >= 0.75, (st, pl["bounty"], ch["chord_fit"])


def test_the_lead_breathes():
    for st in STY.STYLES:
        rs = [ch["rest_share"] for _, _, ch in songs(st)]
        assert 0.25 <= np.mean(rs) <= 0.4, (st, rs)
        assert min(rs) >= 0.2 and max(rs) <= 0.46, (st, rs)


def test_seconds_are_exact_when_the_tempo_is_free():
    for secs, form in ((45, None), (32, "loop"), (90, "aaba"), (171.5, "pop")):
        pl = ES.plan("8080", style="house", seconds=secs, form=form)
        bars = sum(s["bars"] for s in pl["sections"])
        assert abs(bars * 240 / pl["bpm"] - secs) < 0.01, (secs, bars, pl["bpm"])
        assert all(s["bars"] >= 4 or s["kind"] in ("intro", "outro") for s in pl["sections"]), pl["sections"]


def test_forms_have_their_sections():
    kinds = lambda f: [s["kind"] for s in ES.plan("97", style="aero", form=f)["sections"]]
    assert "prechorus" in kinds("pop") and kinds("loop")[-1] == "chorus"
    pl = ES.plan("97", style="aero", form="pop", length="long")
    assert any(s.get("tr") for s in pl["sections"]) or any(s.get("double") for s in pl["sections"])


def test_a_given_theme_is_the_hook_at_its_own_pitch():
    pl = ES.plan("42", style="chip", motif="E5:2 G#5:2 B5:4 r:2 A5:2 G#5:4")
    perf = ES.perform(pl)
    c = next(s for s in pl["sections"] if s["kind"] == "chorus")
    t0 = (c["start"] - 1) * 4
    got = [n[2] - c.get("tr", 0) for n in sorted(perf["parts"]["lead"]) if t0 <= n[0] < t0 + 4]
    assert got[:5] == [76, 80, 83, 81, 80], got


def test_a_brief_picks_a_style():
    assert STY.pick(5, "a lofi study beat, rainy and soft") == "lofi"
    assert STY.pick(5, "8-bit chiptune boss") == "chip"


def test_the_novelty_guard_sees_a_copy():
    pl = ES.plan("3141", style="synthwave")
    perf = ES.perform(pl)
    lib = [MO.tokens(perf["parts"]["lead"])]
    assert MO.novelty(pl, perf, lib) > 0.9
    assert MO.novelty(pl, perf, []) == 0.0


def test_song_writes_checks_and_replays_from_source():
    with tempfile.TemporaryDirectory() as d:
        out = ES.song("55555", style="lofi", seconds=40, out=Path(d) / "t", log=lambda *_: None)
        ch = json.loads((out / "checks.json").read_text())
        src = json.loads((out / "source.json").read_text())
        assert {"chord_fit", "hook_return", "rest_share", "novelty"} <= set(ch)
        assert src["style"] == "lofi" and "Checks:" in (out / "notes.txt").read_text()
        pl = ES.plan_from_source(src)
        assert sum(s["bars"] for s in pl["sections"]) * 240 / pl["bpm"] == 40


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
