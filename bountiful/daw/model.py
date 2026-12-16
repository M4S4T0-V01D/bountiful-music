"""A track folder as the DAW sees it: the MIDI parts (notes in beats), sections, stems and exports."""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field
from pathlib import Path

import build as B
from core import ir
from core import midi as cmidi
from paths import DATA

COLORS = {"lead": "#ffb347", "lead_hi": "#ffd27a", "sidekick": "#7ad7ff", "arp": "#b48cff", "comp": "#7affb0", "keys": "#7affb0",
          "stab": "#ff7ab8", "vox": "#ff9ec9", "pad": "#6fa8ff", "choir": "#9fb8ff", "bass": "#ff6b5a", "bass2": "#e0584a",
          "counter": "#e6f07a", "drums": "#c8c8c8"}
PALETTE = ["#ffb347", "#7ad7ff", "#b48cff", "#7affb0", "#ff7ab8", "#6fa8ff", "#ff6b5a", "#e6f07a"]


def color(name: str) -> str:
    return COLORS.get(name) or PALETTE[sum(map(ord, name)) % len(PALETTE)]


@dataclass
class Note:
    t: float          # beats
    d: float
    p: int
    v: float          # 0..1
    ch: int | None = None   # the MIDI channel it was read from; None: the part's channel


@dataclass
class Track:
    folder: Path
    title: str = ""
    bpm: float = 120.0
    parts: dict[str, list[Note]] = field(default_factory=dict)
    sections: list[dict] = field(default_factory=list)     # {"name", "start" (bar, 1-based), "bars"}
    source: dict = field(default_factory=dict)
    dirty: bool = False
    # the file as read (core.midi.read) plus {part: (track index, channel)}, so save_midi can keep all but the notes
    layout: dict = field(default_factory=dict, repr=False)

    @property
    def name(self) -> str:
        return self.folder.name

    @property
    def mid(self) -> Path | None:
        return next(iter(sorted(self.folder.glob("*.mid"))), None)

    @property
    def beats(self) -> float:
        end = max((n.t + n.d for ns in self.parts.values() for n in ns), default=16.0)
        return max(16.0, end)

    @property
    def bars(self) -> int:
        return int(-(-self.beats // 4))

    def stems(self) -> dict[str, Path]:
        d = self.folder / "stems"
        return {p.stem: p for p in sorted(d.glob("*.wav"))} if d.exists() else {}

    def master(self) -> Path | None:
        ex = self.folder / "exports"
        for cand in (ex / f"{self.name}.wav", *sorted(ex.glob("*.wav"))):
            if cand.exists() and "premaster" not in cand.name and "preview" not in cand.name:
                return cand
        return None

    def preview(self) -> Path | None:
        p = self.folder / "exports" / "preview.wav"
        return p if p.exists() else None

    def render_info(self) -> dict:
        try:
            return json.loads((self.folder / "exports" / "render_info.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return {}

    def makeup(self) -> float:
        """Stems → roughly the master's loudness. The stems sum to the premaster; the master chain makes it louder,
        so the gain is the master/premaster level ratio, measured over a few slices."""
        ex = self.folder / "exports"
        pre, mas = ex / f"{self.name}_premaster.wav", self.master()
        if not (pre.exists() and mas):
            g = (self.render_info().get("master") or {}).get("gain_db", 0.0)
            return float(10 ** (g / 20) * 0.65)
        import numpy as np
        import soundfile as sf
        n = sf.info(str(pre)).frames
        num = den = 0.0
        for k in (0.25, 0.5, 0.75):
            a = int(n * k)
            num += float((sf.read(str(mas), start=a, frames=44100 * 4, dtype="float32")[0] ** 2).mean())
            den += float((sf.read(str(pre), start=a, frames=44100 * 4, dtype="float32")[0] ** 2).mean())
        return float(np.sqrt(num / den)) if den > 0 else 1.0

    def notes_text(self) -> str:
        try:
            return (self.folder / "notes.txt").read_text(encoding="utf-8")
        except FileNotFoundError:
            return ""

    def save_midi(self):
        """Write the parts back to the .mid. A file that was loaded keeps everything but its notes (tracks, channels,
        programs, banks, controllers, pitch bend, tempo, meta), so a file made by a script loses nothing; a track
        with no file yet is written the way build.py writes one."""
        mid = self.mid or self.folder / f"{self.name}.mid"
        if self.layout and self.layout["path"] == mid and mid.exists():
            mid.write_bytes(self._patched_midi())
        else:
            conv = lambda ns: [(n.t, n.d, n.p, n.v, 0.0) for n in ns]  # noqa: E731
            parts = {k: [] for k in B.PART_ORDER}
            parts.update({k: conv(v) for k, v in self.parts.items() if k != "drums"})
            B.write_midi(mid, self.title, self.bpm, parts, conv(self.parts.get("drums", [])))
        self.dirty = False
        return mid

    def snapshot(self) -> dict:
        """The notes as they are now, as a Song IR document (what undo and redo go back to)."""
        if self.layout:
            data = self._patched_midi()
        else:
            import tempfile
            with tempfile.TemporaryDirectory() as td:
                tmp = Track(Path(td), self.title, self.bpm, self.parts)
                data = tmp.save_midi().read_bytes()
        return ir.from_midi(data)

    def restore(self, song: dict):
        """Put the notes of a snapshot back. Nothing is written to disk until save_midi."""
        path = self.layout["path"] if self.layout else self.mid or self.folder / f"{self.name}.mid"
        read_midi(self, ir.to_midi(song), path)
        self.sections = sections_for(self)

    def _patched_midi(self) -> bytes:
        src, owners = self.layout["midi"], self.layout["parts"]
        ppq, rs = src["ppq"], src["running_status"]
        by_track = {i: (name, ch) for name, (i, ch) in owners.items()}
        chunks = []
        for i, evs in enumerate(src["tracks"]):
            if i not in by_track:
                chunks.append(cmidi.track([(t, 0, m) for t, m in evs], rs, src["ends"][i]))
                continue
            name, ch = by_track[i]
            keep = [(t, 0, m) for t, m in evs if m[0] & 0xF0 not in (0x80, 0x90)]
            notes = _note_events(self.parts.get(name, []), ppq, ch, name == "drums")
            chunks.append(cmidi.track(keep + notes, rs, max([src["ends"][i]] + [e[0] for e in notes])))
        used = {ch for _, ch in owners.values()} | {9}
        for name in [k for k in self.parts if k not in owners and self.parts[k]]:   # parts added in the DAW
            ch, prog = (9, 0) if name == "drums" else B.CHANNEL.get(name, (None, 81))
            if ch is None or (ch in used and ch != 9):
                ch = next((c for c in (*B.EXTRA_CH, *range(16)) if c not in used), 0)
            used.add(ch)
            head = [(0, 0, b"\xff\x03" + cmidi.vlq(len(name.encode("latin-1"))) + name.encode("latin-1"))]
            if ch != 9:
                head.append((0, 0, bytes([0xC0 | ch, prog])))
            notes = _note_events(self.parts[name], ppq, ch, name == "drums")
            chunks.append(cmidi.track(head + notes, rs))
        return b"MThd" + struct.pack(">IHHH", 6, max(1, src["format"]) if len(chunks) > 1 else src["format"],
                                     len(chunks), ppq) + b"".join(chunks)


def _note_events(notes: list[Note], ppq: int, ch: int, drums: bool) -> list[cmidi.Event]:
    """note-on/off events as build.write_midi times them; a drum note above 127 goes on DRUM_HI_CH as note - 128"""
    out = []
    for n in notes:
        c, p = (n.ch if n.ch is not None else ch), n.p
        if drums and 127 < p < 256:
            c, p = B.DRUM_HI_CH, p - 128
        p = min(127, max(0, int(p)))
        on = max(0, round(n.t * ppq))
        off = max(on + 1, round((n.t + n.d) * ppq))
        vel = min(127, max(1, round(n.v * 127)))
        out += [(on, 2, bytes([0x90 | c, p, vel])), (off, 1, bytes([0x80 | c, p, 0]))]
    return out


def _meta_data(m: bytes) -> bytes:
    """the payload of a meta event (FF type length data)"""
    i, n = 2, 0
    while True:
        b, i = m[i], i + 1
        n = (n << 7) | (b & 0x7F)
        if not b & 0x80:
            return m[i:i + n]


def load(folder: Path) -> Track:
    folder = Path(folder)
    tr = Track(folder, title=folder.name.replace("-", " ").title())
    try:
        tr.source = json.loads((folder / "source.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        tr.source = {}
    tr.title = tr.source.get("title") or tr.title
    mid = tr.mid
    if mid:
        read_midi(tr, mid.read_bytes(), mid)
    tr.sections = sections_for(tr)
    return tr


def read_midi(tr: Track, data: bytes, path: Path):
    """Set the track's tempo, parts and layout from a MIDI file's bytes (path: where save_midi writes them)."""
    # core.midi.read rather than mido: mido rejects data bytes above 127 (e.g. the singles' bank select CC0 = 128)
    mf = cmidi.read(data)
    ppq = mf["ppq"]
    owners = {}
    tr.parts = {}
    for i, t in enumerate(mf["tracks"]):
        name, on, notes = None, {}, []
        for now, m in t:
            kind = m[0] & 0xF0
            if m[0] == 0xFF and m[1] == 0x03 and name is None:
                name = _meta_data(m).decode("latin-1")
            elif m[0] == 0xFF and m[1] == 0x51:
                tr.bpm = round(60_000_000 / int.from_bytes(_meta_data(m), "big"), 3)
            elif kind == 0x90 and m[2] > 0:
                on.setdefault((m[0] & 0x0F, m[1]), []).append((now, m[2]))
            elif kind in (0x80, 0x90):
                st = on.get((m[0] & 0x0F, m[1]))
                if st:
                    t0, v = st.pop(0)
                    notes.append(Note(t0 / ppq, max(1, now - t0) / ppq, m[1], v / 127, m[0] & 0x0F))
        if notes and name:
            if name == tr.title and not tr.parts and name not in B.PART_ORDER:
                name = "melody"
            tr.parts[name] = sorted(notes, key=lambda n: (n.t, n.p))
            chs = [n.ch for n in notes]
            owners[name] = (i, max(set(chs), key=chs.count))   # a later track of the same name wins, as above
    tr.layout = {"path": path, "midi": mf, "parts": owners}


def sections_for(tr: Track) -> list[dict]:
    s = tr.source
    if s.get("sections"):
        return s["sections"]
    if s.get("kind") == "electronium-song":
        try:
            import electronium_song as ES
            pl = ES.plan_from_source(s)
            return [{"name": x["name"], "start": x["start"], "bars": x["bars"], "kind": x["kind"]} for x in pl["sections"]]
        except Exception:
            return []
    return []


def library() -> dict[str, list[Path]]:
    """Track folders, newest first, grouped: tracks, album folders, sessions."""
    out: dict[str, list[Path]] = {}
    tracks = DATA / "tracks"
    if tracks.exists():
        out["Tracks"] = sorted((p for p in tracks.iterdir() if p.is_dir() and not p.name.startswith(("_", ".")) and any(p.glob("*.mid"))),
                               key=lambda p: -p.stat().st_mtime)
    for kind in ("albums", "sessions"):
        base = DATA / kind
        if base.exists():
            for d in sorted(base.iterdir(), key=lambda p: -p.stat().st_mtime):
                if d.is_dir() and not d.name.startswith(("_", ".")):
                    found = sorted(p.parent for p in d.glob("*/*.mid"))
                    if found:
                        out[f"{kind[:-1].title()}: {d.name}"] = found
    return out
