#!/usr/bin/env python3
"""The composer interface: the registry, and each composer giving exactly the songs its legacy path makes
(skyport.py; build.py compose + produce; electronium_song.song).
Run: BOUNTIFUL_ENGINE=$PWD/renderer python -I tests/test_composers.py"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bountiful import composers  # noqa: E402
from bountiful.core import ir  # noqa: E402

SEEDS = [None, 1, 5, 17, 24]
QUIET = lambda *_: None  # noqa: E731


def md5(b: bytes) -> str:
    return hashlib.md5(b).hexdigest()


def legacy_midi(folder: Path) -> str:
    return md5(next(folder.glob("*.mid")).read_bytes())


def dry_md5(seed):
    args = ["--seed", str(seed)] if seed is not None else []
    out = subprocess.run([sys.executable, str(ROOT / "bountiful" / "skyport.py"), "--dry", *args],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)["midi_md5"]


def test_registry():
    have = composers.available()
    assert {"seeded", "abundant", "electronium"} <= set(have)
    assert all(isinstance(c, composers.Composer) and c.identity == k for k, c in have.items())
    assert "skyport" in composers.get("seeded").styles()
    for bad in (lambda: composers.get("nope"), lambda: composers.get("seeded").compose("nope"),
                lambda: composers.get("abundant").compose("nope", 1), lambda: composers.get("electronium").compose("nope")):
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
    for c, style, seed in (("seeded", "skyport", 17), ("abundant", "atmospheric-jungle-95", 7),
                           ("electronium", "legacy", 1969)):
        song = composers.get(c).compose(style, seed)
        assert ir.migrate(json.loads(ir.dumps(song))) == song, c


def test_abundant_gives_builds_songs_note_for_note():
    from bountiful.composers._legacy import module
    B, ab = module("build"), composers.get("abundant")
    for style, seed in (("atmospheric-jungle-95", 7), ("deep-house-mezzanine", 123)):
        song = ab.compose(style, seed)
        assert ir.validate(song) == [], ir.validate(song)
        want = {"composer": "abundant", "style": style, "seed": seed, "arrangement_seed": 1}
        assert {k: song["origin"].get(k) for k in want} == want, song["origin"]
        assert "abundant" in song["extra"] and "song" not in song["extra"].get("source", {})
        g = B.genres()[style]
        with tempfile.TemporaryDirectory() as td:
            f = B.compose(g, 0, [seed], out=Path(td) / "s", log=QUIET)[0]
            track = B.produce(Path(f), g, None, out=Path(td) / "t", seed=1, log=QUIET)
            assert md5(ir.to_midi(song)) == legacy_midi(track), (style, seed)
        assert ir.to_midi(ab.compose(style, seed)) == ir.to_midi(song), "not deterministic"


def test_abundant_draws_and_records_a_seed():
    song = composers.get("abundant").compose("atmospheric-jungle-95")
    assert isinstance(song["origin"]["seed"], int)
    again = composers.get("abundant").compose("atmospheric-jungle-95", song["origin"]["seed"])
    assert ir.to_midi(again) == ir.to_midi(song)


def test_electronium_gives_its_songs_note_for_note():
    from bountiful.composers._legacy import module
    ES, el = module("electronium_song"), composers.get("electronium")
    for style, bounty in (("legacy", 1969), ("legacy", "C-Lizzy"), ("house", 42)):
        song = el.compose(style, bounty, novelty_max=1.0)
        assert ir.validate(song) == [], ir.validate(song)
        assert song["origin"]["composer"] == "electronium" and song["origin"]["seed"] == bounty
        assert song["origin"]["style"] == style and "electronium" in song["extra"]
        with tempfile.TemporaryDirectory() as td:
            track = ES.song(bounty, style=style, out=Path(td) / "t", log=QUIET, novelty_max=1.0)
            assert md5(ir.to_midi(song)) == legacy_midi(track), (style, bounty)


def test_electronium_auto_records_the_style_it_chose():
    song = composers.get("electronium").compose("auto", 7, novelty_max=1.0)
    assert song["origin"]["requested_style"] == "auto" and song["origin"]["style"] in composers.get("electronium").styles()
    assert song["origin"]["style"] not in ("auto", "legacy")


def test_a_title_never_changes_the_notes():
    for c, style, seed in (("abundant", "atmospheric-jungle-95", 7), ("electronium", "legacy", 1969)):
        a, b = composers.get(c).compose(style, seed), composers.get(c).compose(style, seed, title="Some Name")
        assert b["meta"]["title"] == "Some Name"
        assert [p["notes"] for p in a["parts"]] == [p["notes"] for p in b["parts"]], c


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
