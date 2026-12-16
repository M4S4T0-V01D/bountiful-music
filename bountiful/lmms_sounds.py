"""LMMS sounds for Bountiful: the presets and synths of the LMMS on this computer, as voices for a song's parts.

    available()                    -> True when LMMS is installed (the binary and its share folder)
    catalog()                      -> [{id, group, name, voice, drum, character, preview}]: ZynAddSubFX banks, the
                                      .xpf presets, Mallets STK, Calf Organ / Monosynth / Wavetable, the built-in synths
    groups() / find(query, group)  -> the groups; the sounds matching every word of the query
    get(id_or_words)               -> one sound (an exact id, else the best match)
    tune([sounds])                 -> {id: transpose}: +12 for a preset that sounds an octave below its notes (cached)
    track_for(sound, old)          -> a [tracks.X] table: kind = "lmms", the voice, the old table's mix (gain, pan,
                                      sends, filters...) and its sound as the fallback when LMMS can't play
    set_part(folder, part, sound)  -> the track's instruments.toml with that part played by the LMMS sound
    restore_part(folder, part)     -> the part back on its engine sound (the fallback)
    audition(sound)                -> (stereo audio, sr) of the sound playing the atlas phrase

The catalog is the renderer's lmms_catalog.json; the LMMS atlas (intelligent-jungle docs/lmms-atlas), when present,
adds a preview of every sound and its character (bright / warm / dark, attack, tail) and drops the silent ones.

    python bountiful/lmms_sounds.py find "glass bell"
    python bountiful/lmms_sounds.py use tracks/my-song lead "Calf Organ (LV2)/Jazz"
"""
from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import paths  # noqa: E402

CATALOG = paths.BUNDLED / "engine" / "data" / "lmms_catalog.json"
BUILTINS = ("tripleoscillator", "organic", "monstro", "watsyn", "bitinvader", "lb302", "sid", "nes", "freeboy", "vibedstrings")
SILENT_GROUPS = ("LMMS OpulenZ",)       # needs a sound card emulator headless LMMS doesn't start
MIX = {"autopan", "chorus", "comp", "crush", "drive", "duck", "eq", "gain_db", "gate", "hp", "leslie", "lp", "mono", "pan",
       "sends", "tape", "width", "wow", "stems"}
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "bountiful" / "lmms-tuning.json"
SR = 44100
_cat: list[dict] | None = None


def available() -> bool:
    try:
        return bool(paths.find_lmms()) and CATALOG.exists()
    except Exception:
        return False


def atlas_dir() -> Path | None:
    for d in (os.environ.get("BOUNTIFUL_LMMS_ATLAS"), paths.DATA / "lmms-atlas", paths.ENGINE / "docs" / "lmms-atlas",
              paths.CODE.parent / "intelligent-jungle" / "docs" / "lmms-atlas"):
        if d and (Path(d) / "meta.json").exists():
            return Path(d)
    return None


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _entries(cat: dict) -> list[dict]:
    """The same sounds, names and ids as the atlas (intelligent-jungle scripts/lmms_atlas.py entries())."""
    out = []
    for bank, files in cat["instruments"]["zyn"].items():
        out += [{"group": f"ZynAddSubFX / {bank}", "name": re.sub(r"^\d+-", "", f[:-4]), "voice": {"zyn": f"{bank}/{f}"}} for f in files]
    for plug, files in cat["instruments"]["xpf"].items():
        if plug != "ZynAddSubFX":
            out += [{"group": f"LMMS {plug}", "name": f[:-4], "voice": {"xpf": f"{plug}/{f}"}, "drum": plug == "Kicker"} for f in files]
    for i, nm in enumerate(cat["instruments"]["malletsstk_presets"]):
        out.append({"group": "Mallets STK (physical models)", "name": nm, "voice": {"plugin": "malletsstk", "attrs": {"preset": i, "version": 1}}})
    seen = set()
    for p in cat["lv2_presets"]:
        plug = p["plugin"].rsplit("/", 1)[-1]
        key = (plug, tuple(sorted(p["values"].items())))
        if plug not in ("Organ", "Monosynth", "Wavetable") or key in seen or p["name"].startswith(plug.lower() + "_"):
            continue
        seen.add(key)
        out.append({"group": f"Calf {plug} (LV2)", "name": p["name"], "voice": {"lv2": f"calf:{plug}", "preset": p["name"]}})
    out += [{"group": "LMMS built-in (default patch)", "name": b, "voice": {"plugin": b}} for b in BUILTINS]
    for e in out:
        e["id"] = slug(e["group"] + "-" + e["name"])
        e.setdefault("drum", False)
    return out


def character(m: dict) -> str:
    if "brightness_hz" not in m:
        return ""
    b = m["brightness_hz"]
    return (f'{"bright" if b > 2500 else "warm" if b > 900 else "dark"} · attack {m["attack_ms"]} ms · '
            f'{"long tail" if m["tail_db"] > -12 else "short"}')


def catalog() -> list[dict]:
    global _cat
    if _cat is None:
        items = _entries(json.loads(CATALOG.read_text()))
        at = atlas_dir()
        meta = json.loads((at / "meta.json").read_text()) if at else {}
        _cat, seen = [], {}
        for e in items:
            m = meta.get(e["id"], {})
            if m.get("error") or e["group"] in SILENT_GROUPS:
                continue
            pv = at / "audio" / f"{e['id']}.ogg" if at else None
            seen[e["id"]] = n = seen.get(e["id"], 0) + 1
            if n > 1:                   # two presets of one name in a bank: the atlas preview is the other one's
                e, m, pv = dict(e, id=f"{e['id']}-{n}"), {}, None
            _cat.append(dict(e, character=character(m), preview=str(pv) if pv and pv.exists() else None,
                             brightness=m.get("brightness_hz"), attack_ms=m.get("attack_ms")))
    return _cat


def groups() -> list[str]:
    return list(dict.fromkeys(e["group"] for e in catalog()))


def find(query: str = "", group: str | None = None) -> list[dict]:
    words = query.lower().split()
    return [e for e in catalog() if (not group or e["group"] == group)
            and all(w in (e["group"] + " " + e["name"] + " " + e["character"]).lower() for w in words)]


def get(s: str | dict) -> dict:
    """A sound by id, by "group/name", or the first match of its words (name matches first)."""
    if isinstance(s, dict):
        return s
    cat = catalog()
    by_id = {e["id"]: e for e in cat}
    if s in by_id or slug(s) in by_id:
        return by_id.get(s) or by_id[slug(s)]
    hits = find(s.replace("/", " "))
    if not hits:
        raise KeyError(f"no LMMS sound matches {s!r}")
    words = s.lower().replace("/", " ").split()
    return max(hits, key=lambda e: (sum(w in e["name"].lower() for w in words), -len(e["name"])))


def voice(e: dict) -> dict:
    return dict(e["voice"], label=f"{e['name']} ({e['group']})")


# ---- octave check -----------------------------------------------------------------------------------------------

def _octave(x: np.ndarray, hz: float) -> int:
    """+12 when the energy sits an octave below the written note, -12 when an octave above (its fundamental is missing)."""
    m = x.mean(1) if x.ndim == 2 else x
    spec = np.abs(np.fft.rfft(m * np.hanning(len(m)))) ** 2
    f = np.fft.rfftfreq(len(m), 1 / SR)
    e = lambda h: float(spec[(f > h * 0.97) & (f < h * 1.03)].sum())
    lo, mid, hi = e(hz / 2), e(hz), e(hz * 2)
    if max(lo, mid, hi) < 1e-9 * spec.sum() or spec.sum() < 1e-9:
        return 0
    if lo > mid and lo > 0.3 * hi:
        return 12
    if mid + e(hz * 3) + e(hz * 5) < 0.05 * (hi + e(hz * 4)):    # no odd harmonics: the series starts at 2f
        return -12
    return 0


def tune(sounds: list, write=True) -> dict[str, int]:
    """{id: transpose} for the sounds (one LMMS run for the ones not yet measured; the result is cached)."""
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    es = [get(s) for s in sounds]
    todo = [e for e in es if e["id"] not in cache and not e["drum"]]
    if todo and available():
        LM = paths.bundled_engine("lmms")
        bpm, note = 120, 60                         # C4, two beats, in the renderer's LMMS key numbering (pitch - 12)
        parts = {e["id"]: (e["voice"], [(0, 2 * LM.TPB, note - 12, 100)]) for e in todo}
        try:
            got = LM.render_parts(parts, bpm, int(1.4 * SR), SR, timeout=900)
        except Exception:
            got = {}
        for e in todo:
            if e["id"] in got:
                x = got[e["id"]][int(0.05 * SR):int(1.0 * SR)]
                cache[e["id"]] = _octave(x, 440 * 2 ** ((note - 69) / 12))
        if write:
            CACHE.parent.mkdir(parents=True, exist_ok=True)
            CACHE.write_text(json.dumps(cache, indent=0, sort_keys=True))
    return {e["id"]: cache.get(e["id"], 0) for e in es}


# ---- instruments.toml -------------------------------------------------------------------------------------------

def track_for(sound, old: dict | None = None, transpose: int = 0) -> dict:
    """The part's table with the LMMS sound: its mix is kept; its old sound becomes the fallback."""
    e = get(sound)
    old = dict(old or {})
    mix = {k: v for k, v in old.items() if k in MIX}
    if old.get("kind") == "lmms":
        fb = old.get("fallback")
    else:
        fb = {k: v for k, v in old.items() if k not in MIX and k != "transpose"} or None
    t = {"kind": "lmms", "voice": voice(e), **mix}
    if old.get("transpose") and old.get("kind") != "lmms":
        transpose += old["transpose"]
    if transpose:
        t["transpose"] = transpose
    if fb:
        t["fallback"] = fb
    return t


def _to_toml(cfg: dict) -> str:
    sys.path.insert(0, str(paths.BUNDLED / "studio"))
    from core.instruments import to_toml
    return to_toml(cfg)


def _load(folder: Path) -> tuple[Path, dict]:
    f = Path(folder) / "instruments.toml"
    return f, tomllib.loads(f.read_text())


def parts(folder: Path) -> dict[str, dict]:
    """The track's [tracks.X] tables except the drums."""
    _, cfg = _load(folder)
    return {k: v for k, v in cfg.get("tracks", {}).items() if v.get("kind") != "drums" and k != "drums"}


def set_parts(folder: Path, choice: dict, tuned=True, log=print) -> dict:
    """choice {part: sound}: those parts played by LMMS sounds; returns the new tables."""
    f, cfg = _load(folder)
    tracks = cfg.setdefault("tracks", {})
    missing = [p for p in choice if p not in tracks]
    if missing:
        raise KeyError(f"no such part: {', '.join(missing)} (the parts are {', '.join(tracks)})")
    es = {p: get(s) for p, s in choice.items()}
    tr = tune(list(es.values())) if tuned else {}
    for p, e in es.items():
        tracks[p] = track_for(e, tracks[p], tr.get(e["id"], 0))
        log(f"  {p}: {e['name']} ({e['group']})" + (f", transposed {tr[e['id']]:+d}" if tr.get(e["id"]) else ""))
    f.write_text(_to_toml(cfg))
    return {p: tracks[p] for p in es}


def set_part(folder: Path, part: str, sound, tuned=True, log=print) -> dict:
    return set_parts(folder, {part: sound}, tuned, log)[part]


def restore_part(folder: Path, part: str) -> dict:
    f, cfg = _load(folder)
    t = cfg["tracks"][part]
    if t.get("kind") != "lmms":
        return t
    fb = t.get("fallback") or {"kind": "pad", "preset": "pad-night.json"}
    cfg["tracks"][part] = {**fb, **{k: v for k, v in t.items() if k in MIX}}
    f.write_text(_to_toml(cfg))
    return cfg["tracks"][part]


def current(table: dict) -> str:
    """A part's sound in words."""
    if table.get("kind") == "lmms":
        return "LMMS: " + table.get("voice", {}).get("label", json.dumps(table.get("voice")))
    return f"engine: {table.get('kind', '?')}" + (f" ({table['preset']})" if table.get("preset") else "")


# ---- audition ---------------------------------------------------------------------------------------------------

PHRASE = [(0, 0.5, 60), (0.5, 0.5, 64), (1, 0.5, 67), (1.5, 0.5, 72), (2, 2, 60), (2, 2, 64), (2, 2, 67), (4, 2, 43)]


def audition(sound, render_missing=True) -> tuple[np.ndarray, int] | None:
    """The sound playing an arpeggio, a chord and a low note: the atlas preview, else a short LMMS render."""
    import soundfile as sf
    e = get(sound)
    if e.get("preview"):
        x, sr = sf.read(e["preview"], dtype="float32", always_2d=True)
        return (x if x.shape[1] == 2 else np.repeat(x[:, :1], 2, 1)), sr
    if not (render_missing and available()):
        return None
    LM = paths.bundled_engine("lmms")
    tp = tune([e]).get(e["id"], 0)
    notes = [(int(b * LM.TPB), int(d * LM.TPB), p - 12 + tp, 100) for b, d, p in PHRASE]
    x = LM.render_parts({"a": (e["voice"], notes)}, 120, int(7.5 * SR), SR, timeout=300)["a"]
    pk = float(np.abs(x).max())
    return (x * (0.5 / pk) if pk > 1e-6 else x).astype(np.float32), SR


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("find", help="list the sounds matching some words")
    f.add_argument("words", nargs="*")
    f.add_argument("--group")
    sub.add_parser("groups")
    u = sub.add_parser("use", help="play a part of a track with an LMMS sound")
    u.add_argument("track", type=Path)
    u.add_argument("part")
    u.add_argument("sound")
    r = sub.add_parser("restore", help="a part back on its engine sound")
    r.add_argument("track", type=Path)
    r.add_argument("part")
    a = ap.parse_args()
    if a.cmd == "groups":
        for g in groups():
            print(f"{sum(e['group'] == g for e in catalog()):4d}  {g}")
    elif a.cmd == "find":
        for e in find(" ".join(a.words), a.group):
            print(f"{e['id']:60s} {e['character']}")
    elif a.cmd == "use":
        set_part(a.track, a.part, a.sound)
    else:
        print(current(restore_part(a.track, a.part)))


if __name__ == "__main__":
    main()
