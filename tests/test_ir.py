#!/usr/bin/env python3
"""Song IR (bountiful/core/ir.py): MIDI written by the core writer reads into the IR and writes back byte for byte,
legacy track folders import without being touched, the JSON form round-trips, and migrate() refuses what it
cannot read. With a local tracks/ folder, every track there is imported and checked against mido as well.
Run: python -I tests/test_ir.py"""
from __future__ import annotations

import collections
import hashlib
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bountiful"))

from core import instruments, ir, midi  # noqa: E402

PPQ = 480
SKYPORT_MD5 = "79ff9de430f0099579cc47fb5bb0dca4"
# two simultaneous note-offs whose order the stable (tick, priority) writer cannot express; same notes and ticks
REORDERED = {"kosmodrom"}


def sample_parts():
    """touching notes, chords, a zero-length note, notes out of time order, CC11, pitch bends, a marker and an
    event on another channel"""
    lead = [(0, 1, 60, 90), (1, 0.5, 62, 80), (1, 0.5, 65, 80), (1.5, 0.0001, 67, 70), (4, 1, 64, 100),
            (2, 2, 60, 60), (2, 2, 55, 61), (3.5, 0.5, 60, 99)]
    ctrl = [(0, (0xB0, 11, 100)), (0.5, (0xE0, 0, 72)), (0.5, (0xB0, 11, 90)), (3, (0xE0, 0, 64))]
    return [("lead", 2, 81, lead, ctrl), ("keys", 3, 4, [(0, 4, 48, 70), (0, 4, 52, 70), (4, 4, 50, 70)], [])]


def core_file(meters=((0.0, 4),), bank=0) -> bytes:
    tracks = [midi.tempo_track(117, PPQ, meters)]
    for name, ch, prog, notes, ctrl in sample_parts():
        tracks.append(midi.part_track(name, ch, prog, PPQ, notes, ctrl, bank=bank, reverb=40))
    return midi.smf(tracks, PPQ)


def test_core_written_midi_round_trips():
    for meters in (((0.0, 4),), ((0.0, 4), (8.0, 3), (11.0, 3), (14.0, 4))):
        data = core_file(meters)
        song = ir.from_midi(data)
        assert not ir.validate(song), ir.validate(song)
        assert ir.to_midi(song) == data
        assert round(ir.bpm(song), 3) == round(60e6 / int(60e6 / 117), 3)
        assert [p["name"] for p in song["parts"]] == ["lead", "keys"]
        lead = song["parts"][0]
        assert (lead["channel"], lead["program"], lead["bank"], lead["reverb"]) == (2, 81, 0, 40)
        assert [720, 720, 67, 70] in lead["notes"]                          # the zero-length note survives


def test_ir_writer_matches_beat_writer():
    """a song built in the IR directly (ticks from midi.to_ticks) writes what the beat-based writer writes"""
    song = ir.new("t", PPQ, 117)
    for name, ch, prog, notes, ctrl in sample_parts():
        song["parts"].append(ir.part(name, ch, prog, midi.to_ticks(notes, PPQ),
                                     [(int(b * PPQ), m) for b, m in ctrl], reverb=40))
    assert ir.to_midi(song) == core_file()


def test_other_channels_and_meta_are_kept():
    ev = [(0, 0, b"\xff\x03\x04solo"), (0, 0, b"\xc5\x10"), (0, 0, b"\xb5\x07\x64"), (10, 0, b"\xff\x06\x03hey"),
          (20, 0, b"\xb9\x0b\x20"), (30, 2, b"\x99\x24\x70"), (60, 1, b"\x89\x24\x00"), (30, 2, b"\x95\x3c\x50"),
          (90, 1, b"\x85\x3c\x00")]
    data = midi.smf([midi.tempo_track_ticks([[0, 500000]]), midi.track(ev)], PPQ)
    song = ir.from_midi(data)
    p = song["parts"][0]
    assert (p["channel"], p["program"], p["volume"], p["bank"]) == (5, 0x10, 100, None)
    assert [10, list(b"\xff\x06\x03hey")] in p["controllers"] and [20, [0xB0, 11, 32], 9] in p["controllers"]
    assert [30, 60, 0x24, 0x70, 9] in p["notes"] and [30, 90, 0x3C, 0x50] in p["notes"]
    assert ir.to_midi(song) == data


def test_running_status_and_late_end_of_track_are_kept():
    """files written by mido (build.py) use running status, and some end their tracks after the last event"""
    ev = [(0, 0, b"\xff\x03\x04bass"), (0, 0, b"\xc1\x21"), (0, 2, b"\x91\x28\x64"), (240, 1, b"\x81\x28\x00"),
          (240, 2, b"\x91\x2b\x64"), (480, 1, b"\x81\x2b\x00"), (0, 2, b"\x91\x34\x64"), (480, 1, b"\x81\x34\x00")]
    data = midi.smf([midi.track([(0, 0, b"\xff\x03\x05Title"), (0, 0, b"\xff\x51\x03\x07\xa1\x20")],
                                running_status=True),
                     midi.track(ev, running_status=True, end=960)], PPQ)
    assert len(midi.track(ev, running_status=True)) == len(midi.track(ev)) - 2   # off after off, on after on
    f = midi.read(data)
    assert f["running_status"] and f["ends"] == [0, 960]
    song = ir.from_midi(data)
    assert song["timing"]["conductor"] == [[0, list(b"\xff\x03\x05Title")]]
    assert song["parts"][0]["end_tick"] == 960
    assert ir.to_midi(song) == data


def test_percussion_bank_128_of_the_singles_is_kept():
    data = core_file(bank=128)                    # CC0 = 128: not valid MIDI (mido refuses it), but FluidSynth reads it
    song = ir.from_midi(data)
    assert song["parts"][0]["bank"] == 128 and not ir.validate(song)
    assert ir.to_midi(song) == data


def test_json_round_trip():
    song = ir.from_midi(core_file(((0.0, 4), (8.0, 3))))
    song["meta"].update(title="Brackets [1, 2]", note="line one\nline two")
    song["layers"].append({"name": "kit", "kind": "samples", "source": "skyport"})
    with tempfile.TemporaryDirectory() as d:
        path = ir.save(song, Path(d) / "song.json")
        text = path.read_text()
        assert "[0,480,60,90]" in text and text.count("\n") < 200        # one note per line, not one number
        back = ir.load(path)
    assert back == song and ir.to_midi(back) == ir.to_midi(song)
    assert back["meta"]["title"] == "Brackets [1, 2]"


def make_legacy_folder(d: Path) -> dict[str, str]:
    """a track folder as Abundant / build.py leaves it"""
    tracks = [midi.track([(0, 0, b"\xff\x03\x08Old Song"), (0, 0, b"\xff\x51\x03\x07\xa1\x20"),
                          (0, 0, bytes([0xFF, 0x58, 4, 4, 2, 24, 8]))], running_status=True)]
    for name, ch, prog, notes, ctrl in sample_parts():
        tracks.append(midi.part_track_ticks(name, ch, prog, midi.to_ticks(notes, PPQ), [], running_status=True))
    (d / "old-song.mid").write_bytes(midi.smf(tracks, PPQ))
    cfg = {"seed": 7, "meta": {"title": "Old Song", "artist": "M4S4T0", "genre": "synthwave"},
           "master": {"target_lufs": -12.0, "ceiling": -1.0}, "tracks": {"lead": {"preset": "x", "gain_db": -2.0}}}
    (d / "instruments.toml").write_text(instruments.to_toml(cfg))
    (d / "source.json").write_text(json.dumps({"title": "Old Song", "song": "old", "genre": "synthwave", "seed": 7}))
    (d / "exports").mkdir()
    (d / "exports" / "render_info.json").write_text(json.dumps({"bpm": 120, "seconds": 12.5, "master": {}}))
    (d / "mixer.json").write_text(json.dumps({"lead": {"fader": -3}}))
    return {p.name: hashlib.md5(p.read_bytes()).hexdigest() for p in sorted(d.rglob("*")) if p.is_file()}


def test_legacy_folder_migrates_to_ir_without_touching_it():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "old-song"
        d.mkdir()
        before = make_legacy_folder(d)
        song = ir.from_track_folder(d)
        after = {p.name: hashlib.md5(p.read_bytes()).hexdigest() for p in sorted(d.rglob("*")) if p.is_file()}
        assert before == after
        assert not ir.validate(song), ir.validate(song)
        assert ir.to_midi(song) == (d / "old-song.mid").read_bytes()
        assert song["meta"] == {"title": "Old Song", "artist": "M4S4T0", "genre": "synthwave", "length_s": 12.5}
        assert song["origin"] == {"composer": "legacy", "folder": "old-song", "midi": "old-song.mid", "seed": 7,
                                  "genre": "synthwave"}
        assert song["master"] == {"target_lufs": -12.0}
        assert song["instruments"]["tracks"]["lead"] == {"preset": "x", "gain_db": -2.0}
        assert instruments.to_toml(song["instruments"]) == (d / "instruments.toml").read_text()
        assert song["extra"]["mixer"] == {"lead": {"fader": -3}} and song["extra"]["render_info"]["seconds"] == 12.5


def test_migrate():
    song = ir.from_midi(core_file())
    out = ir.migrate(song)
    assert out == song and out is not song
    for bad, why in (({"meta": {}}, "no ir_version"), ({**song, "ir_version": ir.CURRENT + 1}, "newer")):
        try:
            ir.migrate(bad)
        except ValueError as ex:
            assert why in str(ex), ex
        else:
            raise AssertionError(why)
    # the chain itself: a version-0 document goes through each registered step
    ir.MIGRATIONS[0] = lambda doc: {**doc, "meta": {**doc["meta"], "migrated": True}}
    try:
        old = {**song, "ir_version": 0}
        new = ir.migrate(old)
        assert new["ir_version"] == ir.CURRENT and new["meta"]["migrated"] and "migrated" not in old["meta"]
    finally:
        del ir.MIGRATIONS[0]


def test_validate_names_the_problem():
    song = ir.from_midi(core_file())
    assert ir.validate(song) == []
    song["parts"][0]["channel"] = 16
    song["parts"][1]["notes"].append([100, 50, 60, 90])
    song["timing"]["meters"].append([0, 7, 6])
    err = ir.validate(song)
    assert any("lead: channel" in e for e in err) and any("keys: bad note" in e for e in err)
    assert any("power of two" in e for e in err)
    try:
        ir.check(song)
    except ValueError:
        pass
    else:
        raise AssertionError("check() accepted an invalid song")


def test_local_track_folders():
    """every local track folder (tracks/ is not in git; skipped without it) imports, validates, holds the notes
    mido reads, and writes its MIDI back byte for byte"""
    folders = sorted(p for p in (ROOT / "tracks").glob("*") if p.is_dir() and any(p.glob("*.mid")))
    if not folders:
        print("      (no local tracks/, skipped)")
        return
    import mido
    for d in folders:
        song = ir.from_track_folder(d)
        assert not ir.validate(song), (d.name, ir.validate(song))
        data = (d / song["origin"]["midi"]).read_bytes()
        out = ir.to_midi(song)
        if d.name in REORDERED:
            assert ir.to_midi(ir.from_midi(out)) == out and len(out) == len(data), d.name
        else:
            assert out == data, d.name
        try:
            mf = mido.MidiFile(str(d / song["origin"]["midi"]))
        except (OSError, ValueError):
            continue                                                       # the CC0 = 128 singles
        want = collections.Counter((m.channel, m.note, t, m.velocity) for tr in mf.tracks
                                   for t, m in zip(_ticks(tr), tr) if m.type == "note_on" and m.velocity)
        got = collections.Counter((n[4] if len(n) > 4 else p["channel"], n[2], n[0], n[3])
                                  for p in song["parts"] for n in p["notes"])
        assert want == got, d.name
    sky = ROOT / "tracks" / "skyport-97" / "skyport.mid"
    if sky.exists() and hashlib.md5(sky.read_bytes()).hexdigest() == SKYPORT_MD5:
        assert hashlib.md5(ir.to_midi(ir.from_track_folder(sky.parent))).hexdigest() == SKYPORT_MD5


def _ticks(tr):
    now = 0
    for m in tr:
        now += m.time
        yield now


def test_read_text_takes_utf8_and_older_windows_files():
    with tempfile.TemporaryDirectory() as td:
        new, old = Path(td) / "new.txt", Path(td) / "old.txt"
        new.write_bytes("Moss \u2014 radio\n".encode("utf-8"))
        old.write_bytes("Moss \u2014 radio\n".encode("cp1252"))     # what Windows builds before 0.4 wrote
        assert ir.read_text(new) == "Moss \u2014 radio\n"
        assert ir.read_text(old).startswith("Moss ") and ir.read_text(old).endswith(" radio\n")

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
