#!/usr/bin/env python3
"""The DAW's create flow and undo: placing a song in a new folder (never over another), rendering with the engine
that made it, exporting, IR snapshots of the notes, and the undo history.
Run: BOUNTIFUL_ENGINE=$PWD/renderer python -I tests/test_create.py"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "bountiful")]

from bountiful import composers  # noqa: E402
from bountiful.core import ir  # noqa: E402
from bountiful.daw import create as C  # noqa: E402
from bountiful.daw import model as M  # noqa: E402
from bountiful.daw.history import History  # noqa: E402

QUIET = lambda *_: None  # noqa: E731


def small_song(title="Little Song") -> dict:
    song = ir.new(title, 480, 120.0)
    song["origin"].update(composer="abundant", style="test", seed=3)
    song["parts"].append(ir.part("lead", 0, 81, [[0, 480, 64, 100], [480, 960, 67, 90]], []))
    song["sections"] = [{"name": "intro", "start": 1, "bars": 1}]
    song["instruments"] = {"tracks": {"lead": {"gain_db": -3}}}
    return ir.check(song)


def test_to_track_folder_round_trip_and_never_overwrites():
    with tempfile.TemporaryDirectory() as td:
        song = small_song()
        f = ir.to_track_folder(song, Path(td) / "little-song")
        assert (f / "little-song.mid").read_bytes() == ir.to_midi(song)
        assert (f / "instruments.toml").exists() and (f / "source.json").exists()
        assert ir.load(f / "song.json") == ir.load(f / "song.json") and ir.to_midi(ir.load(f / "song.json")) == ir.to_midi(song)
        back = M.load(f)
        assert back.title == "Little Song" and [s["name"] for s in back.sections] == ["intro"]
        assert [(n.t, n.p) for n in back.parts["lead"]] == [(0.0, 64), (1.0, 67)]
        before = (f / "little-song.mid").read_bytes()
        try:
            ir.to_track_folder(small_song("Other"), f)
            raise AssertionError("wrote into a folder that holds a song")
        except FileExistsError:
            pass
        assert (f / "little-song.mid").read_bytes() == before


def test_place_picks_a_new_folder_every_time():
    with tempfile.TemporaryDirectory() as td:
        a = C.place(small_song(), Path(td))
        b = C.place(small_song(), Path(td))
        c = C.place(small_song(), Path(td))
        assert [p.name for p in (a, b, c)] == ["little-song", "little-song-2", "little-song-3"]
        assert all((p / "song.json").exists() for p in (a, b, c))


def test_seeded_songs_keep_their_own_settings():
    song = small_song()
    song["origin"].update(composer="skyport", midi="skyport.mid", seed=None)
    with tempfile.TemporaryDirectory() as td:
        f = C.place(song, Path(td))
        assert (f / "skyport.mid").exists() and not (f / "instruments.toml").exists()
        logs = []
        assert C.render(f, bars="1-8", log=logs.append) == 1 and "Render" in logs[-1]      # no preview
        t = M.load(f)
        t.parts["lead"][0].p = 70
        t.save_midi()
        logs.clear()
        assert C.render(f, log=logs.append) == 1 and "edited" in logs[-1]                # edits are never replaced
        assert not (f / "exports").exists()


def test_render_keeps_build_render_for_other_folders():
    calls = []
    old = C.B.render
    C.B.render = lambda folder, bars=None, log=print: calls.append((Path(folder).name, bars)) or 0
    try:
        with tempfile.TemporaryDirectory() as td:
            legacy = Path(td) / "old-track"                 # made before song.json existed
            legacy.mkdir()
            (legacy / "old-track.mid").write_bytes(ir.to_midi(small_song()))
            new = C.place(small_song(), Path(td))
            assert C.render(legacy, log=QUIET) == 0 and C.render(new, bars="1-8", log=QUIET) == 0
            assert calls == [("old-track", None), ("little-song", "1-8")]
    finally:
        C.B.render = old


def test_compose_sets_the_loudness_profile():
    ab = composers.get("abundant")
    style = ab.styles()[0]
    song = C.compose("abundant", style, 11, "Loud One", profile="streaming")
    assert song["master"]["profile"] == "streaming" and song["instruments"]["master"]["target_lufs"] == -14.0
    plain = C.compose("abundant", style, 11, "Loud One")
    assert ir.to_midi(plain) == ir.to_midi(song)                 # loudness never changes the notes
    try:
        C.compose("abundant", style, 11, profile="deafening")
        raise AssertionError("unknown profile accepted")
    except C.CreateError:
        pass


def test_export_writes_the_current_song():
    with tempfile.TemporaryDirectory() as td:
        f = C.place(small_song(), Path(td))
        out = C.export(f)
        assert out == f / "exports" / "little-song.song.json" and ir.to_midi(ir.load(out)) == ir.to_midi(small_song())
        tr = M.load(f)
        tr.parts["lead"][0].p = 72
        out = C.export(f, tr.snapshot())
        assert ir.load(out)["parts"][0]["notes"][0][2] == 72


def test_snapshot_restore_round_trip():
    with tempfile.TemporaryDirectory() as td:
        f = C.place(small_song(), Path(td))
        tr = M.load(f)
        first = tr.snapshot()
        assert ir.to_midi(first) == tr._patched_midi()
        tr.parts["lead"][1].p = 60
        tr.parts["pad"] = [M.Note(0, 4, 48, 0.5)]
        edited = tr.snapshot()
        tr.restore(first)
        assert [n.p for n in tr.parts["lead"]] == [64, 67] and "pad" not in tr.parts
        tr.restore(edited)
        assert [n.p for n in tr.parts["lead"]] == [64, 60] and tr.parts["pad"][0].p == 48
        assert ir.to_midi(tr.snapshot()) == ir.to_midi(edited)
        assert (f / "little-song.mid").read_bytes() == ir.to_midi(small_song())     # nothing written yet
    unsaved = M.Track(Path("/nonexistent"), "New", 100.0, {"lead": [M.Note(0, 1, 60, 0.5)]})
    assert unsaved.snapshot()["parts"]


def test_history_undo_redo():
    h = History(limit=3)
    assert not h.can_undo and h.undo() is None
    h.reset({"n": 0})
    assert h.at_saved
    h.record({"n": 1})
    h.record({"n": 1})                        # no change, no step
    h.record({"n": 2})
    assert not h.at_saved and h.undo() == {"n": 1} and h.undo() == {"n": 0} and h.at_saved and h.undo() is None
    assert h.redo() == {"n": 1}
    h.record({"n": 9})                        # a new edit drops what was undone
    assert not h.can_redo and h.undo() == {"n": 1}
    h.redo()
    h.mark_saved()
    h.record({"n": 10})
    h.record({"n": 11})                       # over the limit: the oldest steps go
    assert len(h.snaps) == 3 and h.undo() == {"n": 10} and h.undo() == {"n": 9} and h.at_saved and not h.can_undo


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
