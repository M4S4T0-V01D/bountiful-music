"""Song IR: one versioned description of a song that every composer emits and the production pipeline consumes.

A song is a plain JSON-compatible dict:

    ir_version   CURRENT
    meta         title, artist, key, genre, length_s, ... (free-form strings and numbers)
    origin       who made it: composer ("seeded", "abundant", "electronium", "legacy"), maker, style, seed
    timing       ppq, tempo_map [[tick, microseconds per beat]], meters [[tick, num, den(, clocks, 32nds)]],
                 swing, conductor [[tick, [raw meta bytes]]] (other events of the tempo track),
                 running_status (how the file was encoded), end_tick (of the tempo track, if past its last event)
    sections     [{"name", "start" (bar, 1-based), "bars", ...}], the same shape the DAW uses
    parts        [{"name", "channel", "program", "bank", "volume", "reverb", "chorus", "role", "sound",
                   "notes": [[on tick, off tick, pitch, velocity(, channel)]],
                   "controllers": [[tick, [status without channel, data...](, channel)]], "end_tick"?}]
                 in MIDI track order; a header value of None means the file never set it
    layers       audio that is not MIDI (sampled drums, synthesized textures): [{"name", "kind", "source", ...}]
    mix          levels_lufs, sends, groups; gain_stage_lufs (opt-in: every instrument levelled to it before the mix)
    master       profile (pipeline.master.PROFILES: streaming, club, loud, skyport), target_lufs (wins over the
                 profile, so legacy songs keep their value), true_peak_db
    instruments  the track folder's instruments.toml as a dict, verbatim (None if there is none)
    extra        anything else worth keeping (source.json, render_info.json, mixer.json for imported folders)

Times are integer ticks, so a song read from MIDI writes back the same bytes. Meta, controller and sysex events
in a part are kept raw (status >= 0xF0).
"""
from __future__ import annotations

import heapq
import json
import locale
import re
import tomllib
from collections.abc import Callable
from pathlib import Path

from . import midi

CURRENT = 1
HEADER_CC = {0: "bank", 7: "volume", 91: "reverb", 93: "chorus"}

# migrations[v] turns a version-v document into version v + 1; each one needs a test in tests/test_ir.py
MIGRATIONS: dict[int, Callable[[dict], dict]] = {}


def new(title: str = "", ppq: int = 480, bpm: float = 120.0, meter: tuple[int, int] = (4, 4)) -> dict:
    return {"ir_version": CURRENT, "meta": {"title": title}, "origin": {},
            "timing": {"ppq": ppq, "tempo_map": [[0, int(60e6 / bpm)]], "meters": [[0, *meter]], "swing": 0.0,
                       "conductor": []},
            "sections": [], "parts": [], "layers": [], "mix": {}, "master": {}, "instruments": None, "extra": {}}


def part(name: str, channel: int, program: int, notes=(), controllers=(), bank: int = 0, volume: int = 100,
         reverb: int = 0, chorus: int = 0, **more) -> dict:
    return {"name": name, "channel": channel, "program": program, "bank": bank, "volume": volume,
            "reverb": reverb, "chorus": chorus, "notes": [list(n) for n in notes],
            "controllers": [[t, list(m), *rest] for t, m, *rest in controllers], **more}


def bpm(song: dict) -> float:
    """the opening tempo in beats per minute"""
    return 60e6 / song["timing"]["tempo_map"][0][1]


# --- MIDI ----------------------------------------------------------------------------------------------------

def to_midi(song: dict) -> bytes:
    """the song's MIDI parts as a format-1 file: the conductor track, then one track per part"""
    t = song["timing"]
    rs = bool(t.get("running_status"))
    tracks = [midi.tempo_track_ticks(t["tempo_map"], t["meters"],
                                     [(tick, msg) for tick, msg in t.get("conductor", [])],
                                     running_status=rs, end=t.get("end_tick"))]
    for p in song["parts"]:
        tracks.append(midi.part_track_ticks(p.get("name"), p["channel"], p.get("program"), p["notes"],
                                            p.get("controllers", []), p.get("bank"), p.get("volume"),
                                            p.get("reverb"), p.get("chorus"), running_status=rs,
                                            end=p.get("end_tick")))
    return midi.smf(tracks, t["ppq"])


def _ordered(notes: list[dict]) -> list[dict]:
    """Notes in an order that writes back the same bytes. The writer sorts stably by (tick, priority), so notes
    that start on the same tick must keep their note-on order and notes that end on the same tick their note-off
    order. Both chains are satisfied by a topological sort, preferring note-on order."""
    after: dict[int, list[int]] = {i: [] for i in range(len(notes))}
    need = [0] * len(notes)
    for key, pos in (("on", "on_pos"), ("off", "off_pos")):
        groups: dict[int, list[int]] = {}
        for i, n in enumerate(notes):
            groups.setdefault(n[key], []).append(i)
        for idx in groups.values():
            idx.sort(key=lambda i: notes[i][pos])
            for a, b in zip(idx, idx[1:]):
                after[a].append(b)
                need[b] += 1
    ready = [(notes[i]["on_pos"], i) for i in range(len(notes)) if not need[i]]
    heapq.heapify(ready)
    out = []
    while ready:
        _, i = heapq.heappop(ready)
        out.append(notes[i])
        for j in after[i]:
            need[j] -= 1
            if not need[j]:
                heapq.heappush(ready, (notes[j]["on_pos"], j))
    if len(out) != len(notes):        # cannot happen for a file one of the writers made; keep note-on order
        return notes
    return out


def _part_from_events(events: list[tuple[int, bytes]], index: int, end: int) -> dict:
    chans = [m[0] & 0x0F for _t, m in events if m[0] < 0xF0]
    ch = chans[0] if chans else 0
    p: dict = {"name": None, "channel": ch, "program": None, "bank": None, "volume": None, "reverb": None,
               "chorus": None}
    taken: set = set()
    pending: dict[tuple[int, int], list[tuple[int, int, int]]] = {}
    orphans: dict[tuple[int, int], list[tuple[int, int]]] = {}
    notes: list[dict] = []
    ctrl: list[list] = []
    last = 0
    for pos, (tick, m) in enumerate(events):
        last = max(last, tick)
        st = m[0]
        if st == 0xFF and m[1] == 0x03 and tick == 0 and "name" not in taken:
            ln, j = midi._read_vlq(m, 2)
            p["name"] = m[j:j + ln].decode("utf-8", "replace")
            taken.add("name")
            continue
        if st >= 0xF0:
            ctrl.append([tick, list(m)])
            continue
        kind, c = st & 0xF0, st & 0x0F
        if c == ch and tick == 0:
            field = "program" if kind == 0xC0 else HEADER_CC.get(m[1]) if kind == 0xB0 else None
            if field and field not in taken:
                p[field] = m[2] if kind == 0xB0 else m[1]
                taken.add(field)
                continue
        if kind == 0x90 and m[2] > 0:
            key = (c, m[1])
            orph = orphans.get(key)
            if orph and orph[-1][0] == tick:          # a zero-length note: its off was written first
                _t, opos = orph.pop()
                notes.append({"on": tick, "off": tick, "p": m[1], "v": m[2], "c": c, "on_pos": pos, "off_pos": opos})
            else:
                pending.setdefault(key, []).append((tick, m[2], pos))
            continue
        if kind in (0x80, 0x90):
            key = (c, m[1])
            if pending.get(key):
                on, v, opos = pending[key].pop(0)
                notes.append({"on": on, "off": tick, "p": m[1], "v": v, "c": c, "on_pos": opos, "off_pos": pos})
            else:
                orphans.setdefault(key, []).append((tick, pos))
            continue
        msg = [kind, *m[1:]]
        ctrl.append([tick, msg] if c == ch else [tick, msg, c])
    for key, ons in pending.items():                   # never released: end them at the track's last event
        for on, v, opos in ons:
            notes.append({"on": on, "off": max(last, on), "p": key[1], "v": v, "c": key[0], "on_pos": opos,
                          "off_pos": len(events)})
    notes.sort(key=lambda n: n["on_pos"])
    p["notes"] = [[n["on"], n["off"], n["p"], n["v"]] + ([n["c"]] if n["c"] != ch else []) for n in _ordered(notes)]
    p["controllers"] = ctrl
    if p["name"] is None:
        p["label"] = f"track {index}"
    ticks = [n[1] for n in p["notes"]] + [c[0] for c in ctrl]
    if end > max(ticks, default=0):
        p["end_tick"] = end
    return p


def from_midi(data: bytes) -> dict:
    """A song from a MIDI file. Tempo and meter events go to the timing (from any track); the first track's other
    events go to the conductor when it has no channel events; every other track becomes a part."""
    f = midi.read(data)
    song = new()
    t = song["timing"]
    t["ppq"], t["tempo_map"], t["meters"] = f["ppq"], [], []
    if f["running_status"]:
        t["running_status"] = True
    for i, (events, end) in enumerate(zip(f["tracks"], f["ends"])):
        rest = []
        for tick, m in events:
            if m[:2] == b"\xff\x51":
                t["tempo_map"].append([tick, int.from_bytes(m[3:6], "big")])
            elif m[:2] == b"\xff\x58":
                num, den, cc, bb = m[3], 1 << m[4], m[5], m[6]
                t["meters"].append([tick, num, den] + ([] if (cc, bb) == (24, 8) else [cc, bb]))
            else:
                rest.append((tick, m))
        if i == 0 and all(m[0] >= 0xF0 for _t, m in rest):
            t["conductor"] = [[tick, list(m)] for tick, m in rest]
            if end > max((tick for tick, _m in events), default=0):
                t["end_tick"] = end
        else:
            song["parts"].append(_part_from_events(rest, i, end))
    if not t["tempo_map"]:
        t["tempo_map"] = [[0, 500000]]
    return song


# --- legacy track folders ------------------------------------------------------------------------------------

def read_text(path: Path | str) -> str:
    """A text file from a track folder. Songs are written as UTF-8; older Windows builds wrote them in the system
    code page, so a file that is not UTF-8 is read in that."""
    data = Path(path).read_bytes()
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode(locale.getpreferredencoding(False), errors="replace")


def _json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def from_track_folder(folder: Path | str) -> dict:
    """A song from a legacy track folder (<name>.mid, instruments.toml, source.json, render_info.json, mixer.json).
    The MIDI is the one the DAW opens (the first *.mid by name); the folder itself is not touched."""
    folder = Path(folder)
    mid = next(iter(sorted(folder.glob("*.mid"))), None)
    if mid is None:
        raise FileNotFoundError(f"no MIDI file in {folder}")
    song = from_midi(mid.read_bytes())
    source = _json(folder / "source.json") or {}
    info = _json(folder / "exports" / "render_info.json") or _json(folder / "render_info.json") or {}
    mixer = _json(folder / "mixer.json")
    try:
        inst = tomllib.loads(read_text(folder / "instruments.toml"))
    except FileNotFoundError:
        inst = None

    meta = song["meta"]
    imeta = (inst or {}).get("meta", {})
    meta["title"] = source.get("title") or imeta.get("title") or folder.name.replace("-", " ").title()
    for k in ("artist", "album", "genre", "key", "year"):
        v = imeta.get(k, source.get(k))
        if v is not None:
            meta[k] = v
    if info.get("seconds") is not None:
        meta["length_s"] = info["seconds"]
    song["origin"] = {"composer": "legacy", "folder": folder.name, "midi": mid.name}
    for k in ("kind", "seed", "style", "genre"):
        if source.get(k) is not None:
            song["origin"][k] = source[k]
    if isinstance(source.get("sections"), list):
        song["sections"] = source["sections"]
    master = (inst or {}).get("master", {})
    if master.get("target_lufs") is not None:
        song["master"]["target_lufs"] = master["target_lufs"]
    if ((inst or {}).get("mix") or {}).get("gain_stage_lufs") is not None:
        song["mix"]["gain_stage_lufs"] = inst["mix"]["gain_stage_lufs"]
    song["instruments"] = inst
    song["extra"] = {k: v for k, v in (("source", source or None), ("render_info", info or None),
                                       ("mixer", mixer)) if v is not None}
    return song


def to_track_folder(song: dict, folder: Path | str, instruments_toml: bool = True) -> Path:
    """Write a song as a track folder the DAW and the renderer open: song.json (the song itself), the MIDI (named
    origin.midi when the composer gave one), instruments.toml, source.json (title, origin, sections), mixer.json
    and notes.txt. The folder must be new or empty: nothing is ever overwritten.
    instruments_toml=False keeps the instruments in song.json only, for songs whose composer renders them itself
    (their instruments are not a render_midi configuration)."""
    from .instruments import to_toml
    check(song)
    folder = Path(folder)
    if folder.exists() and any(folder.iterdir()):
        raise FileExistsError(f"{folder} is not empty; a song is never written over another")
    folder.mkdir(parents=True, exist_ok=True)
    mid = song["origin"].get("midi") or f"{folder.name}.mid"
    if Path(mid).name != mid or not mid.endswith(".mid"):
        raise ValueError(f"origin.midi must be a plain .mid file name, not {mid!r}")
    (folder / mid).write_bytes(to_midi(song))
    if instruments_toml and song.get("instruments") is not None:
        (folder / "instruments.toml").write_text(to_toml(song["instruments"]), encoding="utf-8")
    extra = song.get("extra") or {}
    source = dict(extra.get("source") or {})
    source.setdefault("title", song["meta"].get("title") or folder.name)
    for k in ("composer", "style", "seed"):
        if song["origin"].get(k) is not None:
            source.setdefault(k, song["origin"][k])
    if song["sections"]:
        source.setdefault("sections", song["sections"])
    (folder / "source.json").write_text(json.dumps(source, indent=1), encoding="utf-8")
    if extra.get("mixer") is not None:
        (folder / "mixer.json").write_text(json.dumps(extra["mixer"], indent=1), encoding="utf-8")
    if isinstance(extra.get("notes"), str):
        (folder / "notes.txt").write_text(extra["notes"], encoding="utf-8")
    save(song, folder / "song.json")
    return folder


# --- versions, checks, files ---------------------------------------------------------------------------------

def migrate(doc: dict) -> dict:
    """a document of any known version brought up to CURRENT (a new dict; the input is not changed)"""
    v = doc.get("ir_version")
    if not isinstance(v, int):
        raise ValueError("not a Song IR document (no ir_version); import legacy folders with from_track_folder")
    if v > CURRENT:
        raise ValueError(f"Song IR version {v} is newer than this program understands ({CURRENT})")
    doc = json.loads(json.dumps(doc))
    while v < CURRENT:
        if v not in MIGRATIONS:
            raise ValueError(f"no migration from Song IR version {v}")
        doc = MIGRATIONS[v](doc)
        v += 1
        doc["ir_version"] = v
    return doc


def validate(song: dict) -> list[str]:
    """problems with a song, as messages (empty when it is valid)"""
    err = []
    for k in ("ir_version", "meta", "origin", "timing", "sections", "parts", "layers", "mix", "master"):
        if k not in song:
            err.append(f"missing {k}")
    if err:
        return err
    if song["ir_version"] != CURRENT:
        err.append(f"ir_version {song['ir_version']} (migrate it first)")
    t = song["timing"]
    if not (isinstance(t.get("ppq"), int) and 0 < t["ppq"] < 0x8000):
        err.append("timing.ppq must be an integer in 1..32767")
    tm = t.get("tempo_map") or []
    if not tm or tm[0][0] != 0:
        err.append("timing.tempo_map must start at tick 0")
    if any(not 0 < us < 1 << 24 for _t, us in tm):
        err.append("timing.tempo_map: microseconds per beat out of range")
    if [x[0] for x in tm] != sorted(x[0] for x in tm):
        err.append("timing.tempo_map is not in tick order")
    for m in t.get("meters", []):
        if m[2] < 1 or m[2] & (m[2] - 1):
            err.append(f"timing.meters: denominator {m[2]} is not a power of two")
    seven = lambda v: v is None or (isinstance(v, int) and 0 <= v < 128)  # noqa: E731
    for i, p in enumerate(song["parts"]):
        name = p.get("name") or p.get("label") or f"part {i}"
        if not (isinstance(p.get("channel"), int) and 0 <= p["channel"] < 16):
            err.append(f"{name}: channel must be 0..15")
        for k in ("program", "volume", "reverb", "chorus"):
            if not seven(p.get(k)):
                err.append(f"{name}: {k} must be 0..127")
        # the jazz-hop singles select FluidSynth's percussion bank with CC0 = 128; their files keep that byte
        if not (p.get("bank") is None or (isinstance(p["bank"], int) and 0 <= p["bank"] <= 128)):
            err.append(f"{name}: bank must be 0..128")
        for n in p.get("notes", []):
            if not (len(n) in (4, 5) and 0 <= n[0] <= n[1] and seven(n[2]) and seven(n[3])):
                err.append(f"{name}: bad note {n}")
                break
        for c in p.get("controllers", []):
            if not (len(c) in (2, 3) and c[0] >= 0 and c[1] and all(0 <= b < 256 for b in c[1])):
                err.append(f"{name}: bad controller {c}")
                break
    for layer in song["layers"]:
        if not (layer.get("name") and layer.get("kind")):
            err.append(f"layer without a name or kind: {layer}")
    return err


def check(song: dict) -> dict:
    err = validate(song)
    if err:
        raise ValueError("invalid Song IR: " + "; ".join(err[:5]))
    return song


def dumps(song: dict) -> str:
    """JSON with one note or controller per line, so songs diff well. Only arrays that json.dumps spread over
    several lines are joined; strings never hold a raw newline, so their text is never touched."""
    s = json.dumps(song, indent=1, ensure_ascii=False)
    flat = lambda m: re.sub(r"\s+", "", m.group(0))  # noqa: E731
    s = re.sub(r"\[\n[-\d.,\s]*\]", flat, s)                                     # [on, off, pitch, vel], [bytes]
    s = re.sub(r"\[\n\s*\d+,\n\s*\[[-\d,]*\](?:,\n\s*\d+)?\n\s*\]", flat, s)     # [tick, [bytes](, channel)]
    return s + "\n"


def save(song: dict, path: Path | str) -> Path:
    path = Path(path)
    path.write_text(dumps(check(song)), encoding="utf-8")
    return path


def load(path: Path | str) -> dict:
    return check(migrate(json.loads(Path(path).read_text(encoding="utf-8"))))
