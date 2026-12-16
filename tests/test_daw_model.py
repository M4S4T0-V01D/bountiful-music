#!/usr/bin/env python3
"""The DAW's track model: it opens MIDI files mido refuses (bank select CC0 = 128, as the singles write), and saving
note edits keeps everything else in the file (channels, programs, banks, controllers, pitch bend, tempo).
Run: BOUNTIFUL_ENGINE=$PWD/renderer python -I tests/test_daw_model.py"""
from __future__ import annotations

import dataclasses
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "bountiful")]

from bountiful.daw import model as M  # noqa: E402
from core import midi as cm  # noqa: E402
from paths import TRACKS  # noqa: E402

PPQ = 480
SINGLES = ["lighthouse-late", "ninth-street-blue", "paper-lanterns", "sapporo-3am", "sonora-at-midnight", "window-frost"]


def name(s: str) -> bytes:
    return b"\xff\x03" + cm.vlq(len(s)) + s.encode()


def write_fixture(folder: Path) -> Path:
    """a file like the singles': a bank select of 128, a program, pitch bend, two parts and a drum track"""
    conductor = cm.tempo_track(84.0, PPQ)
    piano = cm.track([(0, 0, name("piano")), (0, 0, bytes([0xB0, 0, 128])), (0, 0, bytes([0xC0, 0])),
                      (0, 0, bytes([0xB0, 7, 100])), (0, 2, bytes([0x90, 60, 90])), (480, 1, bytes([0x80, 60, 0])),
                      (480, 2, bytes([0x90, 64, 80])), (960, 1, bytes([0x80, 64, 0]))])
    bass = cm.track([(0, 0, name("bass")), (0, 0, bytes([0xC1, 32])), (240, 0, bytes([0xE1, 0, 72])),
                     (0, 2, bytes([0x91, 36, 100])), (960, 1, bytes([0x81, 36, 0]))])
    drums = cm.track([(0, 0, name("drums")), (0, 0, bytes([0xB9, 0, 128])), (0, 0, bytes([0xC9, 40])),
                      (0, 2, bytes([0x99, 36, 110])), (120, 1, bytes([0x89, 36, 0])),
                      (480, 2, bytes([0x9F, 2, 90])), (600, 1, bytes([0x8F, 2, 0]))])
    path = folder / f"{folder.name}.mid"
    path.write_bytes(cm.smf([conductor, piano, bass, drums], PPQ))
    return path


def non_notes(data: bytes) -> list:
    return [[(t, m) for t, m in tr if m[0] & 0xF0 not in (0x80, 0x90)] for tr in cm.read(data)["tracks"]]


def parts(tr: M.Track) -> dict:
    return {k: [dataclasses.astuple(n) for n in v] for k, v in tr.parts.items()}


def fixture() -> Path:
    folder = Path(tempfile.mkdtemp()) / "fixture-single"
    folder.mkdir()
    write_fixture(folder)
    return folder


def test_opens_a_file_mido_refuses():
    import mido
    folder = fixture()
    try:
        mido.MidiFile(str(folder / "fixture-single.mid"))
        raise AssertionError("mido opened it; the fixture no longer covers the bug")
    except (OSError, ValueError):
        pass
    tr = M.load(folder)
    assert tr.bpm == 84.0
    assert [(n.t, n.d, n.p, n.ch) for n in tr.parts["piano"]] == [(0, 1, 60, 0), (1, 1, 64, 0)]
    assert [(n.p, n.ch) for n in tr.parts["drums"]] == [(36, 9), (2, 15)]
    assert abs(tr.parts["bass"][0].v - 100 / 127) < 1e-12


def test_saving_unedited_keeps_everything():
    folder = fixture()
    before = (folder / "fixture-single.mid").read_bytes()
    tr = M.load(folder)
    tr.save_midi()
    after = (folder / "fixture-single.mid").read_bytes()
    assert non_notes(after) == non_notes(before)
    assert parts(M.load(folder)) == parts(tr)


def test_a_note_edit_keeps_bank_program_and_controllers():
    folder = fixture()
    before = (folder / "fixture-single.mid").read_bytes()
    tr = M.load(folder)
    tr.parts["piano"][1].p = 67                       # move a note
    tr.parts["piano"].append(M.Note(2, 0.5, 72, 0.5))  # draw one (no channel: the part's)
    tr.parts["drums"].pop(0)                           # delete one
    tr.save_midi()
    data = (folder / "fixture-single.mid").read_bytes()
    assert non_notes(data) == non_notes(before)
    back = M.load(folder)
    assert [(n.t, n.p, n.ch) for n in back.parts["piano"]] == [(0, 60, 0), (1, 67, 0), (2, 72, 0)]
    assert [(n.p, n.ch) for n in back.parts["drums"]] == [(2, 15)]


def test_a_part_added_in_the_daw_gets_its_own_track_and_channel():
    folder = fixture()
    tr = M.load(folder)
    tr.parts["pad"] = [M.Note(0, 4, 57, 0.6)]
    tr.save_midi()
    back = M.load(folder)
    assert [(n.p, n.ch) for n in back.parts["pad"]] == [(57, 4)]     # build.py's pad channel, free here
    assert len(cm.read((folder / "fixture-single.mid").read_bytes())["tracks"]) == 5


def test_a_new_track_is_still_written_like_build_py():
    folder = Path(tempfile.mkdtemp())
    t = M.Track(folder, "Smoke", 120.0, {"lead": [M.Note(0, 1, 60, 0.8)], "drums": [M.Note(0, 0.25, 36, 0.9)]})
    t.save_midi()
    back = M.load(folder)
    assert [(n.p, n.ch) for n in back.parts["lead"]] == [(60, 0)] and back.bpm == 120.0


def test_the_singles_open_and_survive_a_save():
    """the real singles, when this checkout has them (the music is not in git)"""
    have = [s for s in SINGLES if (TRACKS / s).is_dir()]
    for s in have:
        a = M.load(TRACKS / s)
        assert a.parts and a.mid, s
        tmp = Path(tempfile.mkdtemp()) / s
        tmp.mkdir()
        shutil.copy(a.mid, tmp / a.mid.name)
        t = M.load(tmp)
        t.save_midi()
        assert parts(M.load(tmp)) == parts(a), s
        assert non_notes((tmp / a.mid.name).read_bytes()) == non_notes(a.mid.read_bytes()), s
    print(f"      ({len(have)} of {len(SINGLES)} singles present)")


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
