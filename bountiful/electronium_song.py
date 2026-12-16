#!/usr/bin/env python3
"""A whole song from a Bounty: the Electronium writes everything, no composer needed.

From the Bounty (and an optional key, tempo and length) it decides the key and tempo, writes a chord progression
for each section (functional harmony: tonic, subdominant, dominant; phrases that end open, then closed), lays out
the song (intro, verses, choruses, a bridge, an outro), sets up six channels (lead, sidekick, bass, arp, keys,
counter) with its own percussion, lets the operator (operator_.py: the rules, and your brief read by intent.py) play the knobs,
and performs and writes the track folder: .mid, instruments.toml, electronium.toml, notes.txt, source.json.

  reharm 0-1    how far the harmony strays: sevenths, secondary dominants before chord changes, borrowed and
                relative chords (0 = plain triads)

    $PY bountiful/electronium_song.py --bounty 1969 [--key "D minor"] [--bpm 112] [--length short|normal|long]
                                      [--reharm 0.3] [--brief "..."] [--render]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build as B  # noqa: E402
import electronium as EL  # noqa: E402
import operator_ as OP  # noqa: E402
import producer as PR  # noqa: E402
import styles as STY  # noqa: E402
from paths import DATA  # noqa: E402

MAJOR, MINOR = (0, 2, 4, 5, 7, 9, 11), (0, 2, 3, 5, 7, 8, 10)
NAMES = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
FUNC = {0: "T", 1: "S", 2: "T", 3: "S", 4: "D", 5: "S", 6: "D"}       # scale degree -> function (vi/VI and iii/III as tonic or subdominant)
NEXT = {"T": {"T": 0.2, "S": 0.55, "D": 0.25}, "S": {"T": 0.15, "S": 0.25, "D": 0.6}, "D": {"T": 0.75, "S": 0.15, "D": 0.1}}
WORDS_A = ["Clockwork", "Copper", "Bounty", "Circuit", "Lab", "Signal", "Relay", "Oscillator", "Vacuum", "Punchcard", "Bakelite",
           "Manhattan", "Tape", "Filter", "Lattice", "Silver", "Neon", "Ferrite", "Quartz", "Telefunken"]
WORDS_B = ["Waltz", "Machine", "Lullaby", "Parade", "Garden", "Cascade", "Workshop", "Errand", "Daydream", "Commute",
           "Promenade", "Carousel", "Shuffle", "Ballet", "Picnic", "Factory", "Weather", "Holiday", "Circus", "Hymn"]
LAYOUTS = {   # (name, kind, loop, bars, parts, drum layers)
    "short": [("Intro", "intro", "V", 4, ["arp", "bass"], ["hat", "rim"]),
              ("Verse", "verse", "V", 8, ["lead", "sidekick", "arp", "bass"], ["kick", "hat", "rim"]),
              ("Chorus", "chorus", "A", 8, ["lead", "lead_hi", "sidekick", "arp", "bass", "keys"], ["kick", "snare", "hat", "open", "clap"]),
              ("Bridge", "bridge", "B", 8, ["lead", "counter", "bass", "keys"], ["kick", "rim", "syntom_hi", "syntom_lo"]),
              ("Last chorus", "chorus", "A", 8, ["lead", "lead_hi", "sidekick", "arp", "bass", "keys", "counter"], ["kick", "snare", "hat", "open", "clap"]),
              ("Outro", "outro", "V", 4, ["lead", "arp", "bass"], ["hat", "rim"])],
    "normal": [("Intro", "intro", "V", 8, ["arp", "bass"], ["hat", "rim"]),
               ("Verse 1", "verse", "V", 16, ["lead", "sidekick", "arp", "bass"], ["kick", "hat", "rim"]),
               ("Chorus 1", "chorus", "A", 16, ["lead", "lead_hi", "sidekick", "arp", "bass", "keys"], ["kick", "snare", "hat", "open", "clap"]),
               ("Verse 2", "verse", "V", 8, ["lead", "sidekick", "arp", "bass", "counter"], ["kick", "snare", "hat", "rim"]),
               ("Bridge", "bridge", "B", 8, ["lead", "counter", "bass", "keys"], ["kick", "rim", "syntom_hi", "syntom_lo"]),
               ("Last chorus", "chorus", "A", 16, ["lead", "lead_hi", "sidekick", "arp", "bass", "keys", "counter"], ["kick", "snare", "hat", "open", "clap"]),
               ("Outro", "outro", "A", 8, ["lead", "arp", "bass", "keys"], ["hat", "rim"])],
}
LAYOUTS["long"] = LAYOUTS["normal"][:4] + [("Chorus 2", "chorus", "A", 8, ["lead", "lead_hi", "sidekick", "arp", "bass", "keys"],
                                            ["kick", "snare", "hat", "open", "clap"])] + LAYOUTS["normal"][4:]


def parse_key(s: str) -> tuple[int, str]:
    parts = s.replace("-", " ").split()
    tonic = EL.note_pc(parts[0])
    mode = "minor" if len(parts) > 1 and parts[1].lower().startswith("m") and not parts[1].lower().startswith("maj") else \
        "minor" if parts[0].endswith("m") and len(parts) == 1 else "major"
    return tonic, mode


def chord(tonic: int, mode: str, deg: int, seventh: bool = False) -> tuple[int, list[int]]:
    sc = MINOR if mode == "minor" else MAJOR
    pc = lambda k: (tonic + sc[(deg + k) % 7]) % 12
    root, tones = pc(0), [pc(0), pc(2), pc(4)] + ([pc(6)] if seventh else [])
    if mode == "minor" and deg == 4:                           # the dominant borrows the leading tone
        tones = [(root + 4) % 12 if t == pc(2) else t for t in tones]
        if seventh:
            tones[-1] = (root + 10) % 12
    return root, tones


def progression(rng, tonic: int, mode: str, kind: str, bars: int, reharm: float) -> list[tuple]:
    """Chords as (beat in loop, beats, pcs, root): two 4-bar phrases, the first ending open (on the dominant),
    the second closed (dominant to tonic); bridges start away from home and end on the dominant."""
    by_func = {f: [d for d, g in FUNC.items() if g == f] for f in "TSD"}
    degs = []
    for ph in range(max(1, bars // 4)):
        last = ph == bars // 4 - 1
        start = (0 if kind != "bridge" else int(rng.choice([3, 5, 1]))) if ph == 0 else int(rng.choice([0, 5, 3] if kind != "bridge" else [3, 5]))
        row = [start]
        for _ in range(3):
            f = FUNC[row[-1]]
            nf = rng.choice(list(NEXT[f]), p=list(NEXT[f].values()))
            cand = [d for d in by_func[nf] if d != row[-1] and not (mode == "minor" and d == 6 and nf == "D")] or by_func[nf]
            row.append(int(rng.choice(cand)))
        if kind == "bridge" or not last:
            row[-1] = 4                                         # open: on the dominant
        else:
            row[-1] = 0                                         # closed: home, the dominant (usually) before it
            if FUNC[row[-2]] != "D" and rng.random() < 0.7:
                row[-2] = 4
        degs += row
    degs = (degs + [0] * bars)[:bars]
    if len(degs) >= 4:                                          # no chord held across more than two bars
        for i in range(2, len(degs)):
            if degs[i] == degs[i - 1] == degs[i - 2]:
                degs[i] = 5 if degs[i] != 5 else 3
    out = []
    for i, d in enumerate(degs):
        sev = rng.random() < reharm * 0.8
        if reharm and rng.random() < reharm * 0.3 and d in (0, 3):     # relative substitution: I -> vi, IV -> ii
            d = {0: 5, 3: 1}[d] if not (i == len(degs) - 1) else d
        root, pcs = chord(tonic, mode, d, sev)
        nxt = degs[i + 1] if i + 1 < len(degs) else degs[0]
        dim = (1 if mode == "minor" else 6)                     # no dominant aims at the diminished chord
        if reharm and nxt not in (d, 0, dim) and rng.random() < reharm * 0.6:    # V7 of the next chord on beats 3-4
            nroot, _ = chord(tonic, mode, nxt)
            sd = (nroot + 7) % 12
            out += [(i * 4, 2.0, pcs, root), (i * 4 + 2, 2.0, [sd, (sd + 4) % 12, (sd + 7) % 12, (sd + 10) % 12], sd)]
        else:
            out.append((i * 4, 4.0, pcs, root))
    return out


def title_for(bounty) -> str:
    r = np.random.default_rng([EL.bounty_int(bounty), 404])
    return f"{WORDS_A[int(r.integers(len(WORDS_A)))]} {WORDS_B[int(r.integers(len(WORDS_B)))]}"


def plan(bounty, key: str | None = None, bpm: float | None = None, length: str = "normal", reharm: float = 0.25,
         style: str = "legacy", seconds: float | None = None, form: str | None = None, motif=None, brief: str = "",
         salt: int = 0) -> dict:
    """Everything decided before a note is played: key, tempo, sections, chords per loop, the patch.
    style "legacy" is the original planner (one layout, functional triads, the Electronium's own melody); any style of
    styles.py (or "auto": the brief's words, else the Bounty) plans with that style's chords, form, drums, tones and
    the motif writer. seconds sets the length (to the bar, and to the second when the tempo is free)."""
    if style and style != "legacy":
        return plan_styled(bounty, key, bpm, length, reharm, style, seconds, form, motif, brief, salt)
    bi = EL.bounty_int(bounty)
    r = np.random.default_rng([bi, 2026])
    if key:
        tonic, mode = parse_key(key)
    else:
        tonic, mode = int(r.integers(12)), ("minor" if r.random() < 0.6 else "major")
    bpm = float(bpm or int(r.choice([92, 98, 104, 108, 112, 116, 120, 126])))
    loops = {k: progression(np.random.default_rng([bi, EL._crc("chords:" + k)]), tonic, mode, kind, 8, reharm)
             for k, kind in (("V", "verse"), ("A", "chorus"), ("B", "bridge"))}
    sections, bar = [], 1
    for (name, kind, loop, n, parts, drums) in LAYOUTS[length]:
        sections.append({"name": name, "kind": kind, "loop": loop, "start": bar, "bars": n, "parts": parts, "drums": drums})
        bar += n
    side = str(r.choice(["third_below", "sixth_below", "fifth_below"]))
    channels = [
        {"name": "lead", "role": "melody"},
        {"name": "sidekick", "role": "harmony", "follow": "lead", "interval": side, "register": [50, 72]},
        {"name": "bass", "role": "bass", "gate": str(r.choice(["p5 | (r7 & c2 & ~c4)", "c8 | c8+3 | c8+6", "p2 | c16+14", "c4 | (r5 & c2)"]))},
        {"name": "arp", "role": "ostinato", "length": int(r.integers(3, 8)), "gate": str(r.choice(["c2", "p6", "c2 & ~r5", "p3"]))},
        {"name": "keys", "role": "chords", "voices": int(r.choice([3, 3, 4]))},
        {"name": "counter", "role": "counter"},
    ]
    phrase = [["theme", "theme", "answer", "free", "theme", "develop", "free", "cadence"],
              ["theme", "answer", "theme", "answer", "develop", "augment", "free", "cadence"],
              ["theme", "theme", "mirror", "answer", "theme", "develop", "answer", "cadence"]][int(r.integers(3))]
    p = EL.patch({"bounty": bounty, "density": round(float(r.uniform(0.62, 0.8)), 2), "mutation": round(float(r.uniform(0.1, 0.25)), 2),
                  "register": [62, 84], "channels": channels, "phrase": phrase, "think": 200, "keep": 3})
    p["_bpm"] = bpm
    return {"bounty": bounty, "tonic": tonic, "mode": mode, "key": f"{NAMES[tonic]} {mode}", "bpm": bpm, "length": length,
            "reharm": reharm, "loops": loops, "sections": sections, "patch": p, "title": title_for(bounty)}


def plan_styled(bounty, key, bpm, length, reharm, style, seconds, form, motif, brief, salt) -> dict:
    bi = EL.bounty_int(bounty)
    style = STY.pick(bi, brief) if style == "auto" else style
    r = np.random.default_rng([bi, 2027, EL._crc(style)])
    st = STY.get(style)
    hint = STY.from_brief(brief)
    given = motif if isinstance(motif, list) else (__import__("motif").parse_text(motif) if motif else None)
    if key:
        tonic, mode = parse_key(key)
    elif given:
        tonic, mode = __import__("motif").guess_key(given)
    else:
        tonic = int(r.integers(12))
        mode = hint.get("mode") or str(r.choice(list(st["modes"]), p=np.array(list(st["modes"].values())) / sum(st["modes"].values())))
    lo, hi = st["bpm"]
    if hint.get("energy") == "low":
        hi = lo + (hi - lo) / 2
    elif hint.get("energy") == "high":
        lo = lo + (hi - lo) / 2
    seconds = float(seconds) if seconds else None
    want = seconds or STY.LENGTH_SECONDS.get(length, 170)
    if bpm:
        bpm = float(bpm)
        bars = max(8, int(round(want * bpm / 240 / 2)) * 2)
    else:
        mid = float(r.uniform(lo, hi))
        fits, wide = [], 0.0
        while seconds and not fits and wide <= 0.2:         # a narrow tempo range bends a little to land on the second
            fits = [n for n in range(8, 400, 2) if lo * (1 - wide) <= n * 240 / want <= hi * (1 + wide)]
            wide += 0.02
        if seconds and fits:                                        # the tempo bends so the song lasts exactly that long
            bars = min(fits, key=lambda n: abs(n * 240 / want - mid))
            bpm = round(bars * 240 / want, 3)
        else:
            bpm = float(round(mid))
            bars = max(8, int(round(want * bpm / 240 / 2)) * 2)
    form = form or str(r.choice(st["forms"]))
    if form not in STY.FORMS:
        raise ValueError(f"unknown form {form!r}: one of {', '.join(STY.FORMS)}")
    loop_form = form == "loop"
    sections = STY.sections_for(STY.fit(STY.FORMS[form], bars), st, loop_form)
    used = sorted({s["loop"] for s in sections})
    loops, hr = {}, {}
    for k in used:
        loops[k], hr[k] = STY.progression(np.random.default_rng([bi, EL._crc("chords:" + k)]), st, k, tonic, mode, reharm)
    lead = st["lead"]
    llo, lhi = lead["register"]
    pickr = lambda xs: xs[int(r.integers(len(xs)))]
    # a deeper velocity response than the legacy tones, so the quiet sections (DYNAMICS) are quieter, not only softer
    tones = {k: {**(t if isinstance(t, dict) else {"base": t}), "vel_depth": 0.95} for k, t in st["tones"].items()}
    channels = [
        {"name": "lead", "role": "melody", "register": [llo, lhi], "tone": tones["lead"]},
        {"name": "sidekick", "role": "harmony", "follow": "lead", "interval": str(r.choice(["third_below", "sixth_below"])),
         "register": [llo - 14, llo + 8]},
        {"name": "bass", "role": "bass", "gate": pickr(st["bass"]), "tone": tones["bass"]},
        {"name": "arp", "role": "ostinato", "length": int(r.integers(st["arp_len"][0], st["arp_len"][1] + 1)), "gate": pickr(st["arp"]),
         "tone": tones["arp"]},
        {"name": "keys", "role": "chords", "voices": int(pickr(st["voices"])), "gate": pickr(st["keys"]), "tone": tones["keys"]},
        {"name": "counter", "role": "counter"},
    ]
    vel = {"hat": 0.5, "shaker": 0.38, "conga_hi": 0.5, "rim": 0.5, "open": 0.55, "kick_h": 0.85, "snare_h": 0.8}
    dens = {"kick": 1.0, "snare": 1.0, "clap": 0.95, "kick_h": 1.0, "snare_h": 1.0, "hat": 0.85, "shaker": 0.8}
    drums = {}
    for layer, gates in st["drums"].items():
        d = {"gate": pickr(gates), "density": dens.get(layer, 0.75)}
        if layer in vel:
            d["vel"] = vel[layer]
        if layer in st.get("sounds", {}):
            d["sound"] = st["sounds"][layer]
        drums[layer] = d
    p = EL.patch({"bounty": bounty, "density": 0.75, "mutation": 0.15, "register": [llo, lhi], "channels": channels,
                  "think": 0, "keep": 0, "legato": lead["legato"], "ending": "open" if loop_form else "home", "drums": drums,
                  "writer": "motif", "motif": {"style": style, "salt": int(salt), "given": given or [], "form": form}})
    p["_bpm"] = bpm
    secs = bars * 240 / bpm
    return {"bounty": bounty, "tonic": tonic, "mode": mode, "key": f"{NAMES[tonic]} {mode}", "bpm": bpm, "length": length,
            "reharm": reharm, "loops": loops, "hr": hr, "sections": sections, "patch": p, "title": title_for(bounty),
            "style": style, "form": form, "seconds": round(secs, 2), "salt": int(salt), "loop_form": loop_form,
            "motif": given}


# the renderer plays most voices at 0.4 + 0.6 * velocity, so about -3 LU for a verse takes velocities near half the chorus's
DYNAMICS = {"intro": 0.5, "verse": 0.52, "prechorus": 0.78, "chorus": 1.0, "bridge": 0.56, "break": 0.46, "outro": 0.52}


def chord_text(ch, tonic: int = 0, mode: str = "minor") -> str:
    import skeleton as SK
    SK.spell_for(tonic, mode)
    NAMES = SK._spell["names"]
    out = []
    for (t, d, pcs, root) in ch:
        out.append(STY.chord_name(pcs, root, NAMES) + ("" if d == 4 else f"({d / 4:g})"))
    return " ".join(out)


def timeline_for(pl: dict) -> list[dict]:
    key_pcs = sorted((pl["tonic"] + i) % 12 for i in (MINOR if pl["mode"] == "minor" else MAJOR))
    tl = []
    for s in pl["sections"]:
        L = pl["loops"][s["loop"]]
        for i in range(s["bars"]):
            b = s["start"] - 1 + i
            lb = i % 8
            tl.append({"bar": b, "tr": s.get("tr", 0), "act": 1.0, "kime": False, "loop": s["loop"], "parts": list(s["parts"]),
                       "restart": i == 0, "lead": "lead" in s["parts"], "sidekick": "sidekick" in s["parts"],
                       "tonic": pl["tonic"], "key_pcs": key_pcs, "section": s["name"], "kind": s["kind"],
                       "sec_bar": i, "sec_bars": s["bars"], "half": s.get("half", False),
                       "chords": [(max(0.0, c[0] - lb * 4), min(c[0] + c[1], lb * 4 + 4) - max(c[0], lb * 4), c[2], c[3])
                                  for c in L if c[0] < lb * 4 + 4 and c[0] + c[1] > lb * 4]})
    return tl


def perform(pl: dict, operator: dict | None = None) -> dict:
    """The performance: {"parts", "drums", "machine", "timeline", "operator"}."""
    p = EL.patch(pl["patch"])
    op = operator or OP.operate(pl["sections"], p, bpm=pl["bpm"])
    p["moves"] = [{k: v for k, v in m.items() if k != "why"} for m in op["moves"]]
    p["freeze"] = op["freezes"]
    bars = sum(s["bars"] for s in pl["sections"])
    m = EL.Machine(p, bars, 0.52, pl["bpm"], 3.0)
    tl = timeline_for(pl)
    res = m.perform(tl)
    parts = {k: [] for k in B.PART_ORDER}
    parts.update(res["parts"])
    hi_bars = {c["bar"] for c in tl if "lead_hi" in c["parts"]}
    parts["lead_hi"] = [(t, d, q + 12, v * 0.55, o) for (t, d, q, v, o) in res["parts"].get("lead", []) if int(t // 4) in hi_bars]
    drums = []
    import intent as IN
    styled = pl.get("style", "legacy") != "legacy"
    secs = IN.apply_drums(pl["sections"], op.get("drums", []))
    for si, s in enumerate(secs):                                         # the brief's drum layers, if any
        nxt = secs[si + 1]["kind"] if si + 1 < len(secs) else None
        for i in range(s["bars"]):
            b = s["start"] - 1 + i
            layers = set(s["drums"])
            if i == s["bars"] - 1 and s["kind"] in ("verse", "prechorus", "bridge") and (not styled or nxt == "chorus"):
                layers |= {"syntom_hi", "syntom_lo"}           # a fill into what comes next
            for (st, snd, v) in m.drum_steps(layers, b):
                drums.append((b * 4 + st / 4, 0.2, PR.GM[snd], v, m._off(b * 16 + st)))
            if i == 0 and s["kind"] == "chorus":
                drums.append((b * 4, 0.5, PR.GM["crash"], 0.75, 0.0))
    last = sum(s["bars"] for s in pl["sections"])
    if pl["sections"][-1]["kind"] == "outro":
        drums.append((last * 4 - 4, 0.5, PR.GM["crash"], 0.6, 0.0))
    if styled:                                                            # quieter verses and breaks, the choruses in front
        kind_at = {c["bar"]: c["kind"] for c in tl}
        dyn = lambda t: DYNAMICS.get(kind_at.get(int(t // 4), "chorus"), 1.0)
        parts = {k: [(t, d, q, v * dyn(t), *rest) for (t, d, q, v, *rest) in v] for k, v in parts.items()}
        drums = [(t, d, q, v * dyn(t), *rest) for (t, d, q, v, *rest) in drums]
    return {"parts": parts, "drums": drums, "machine": m, "timeline": tl, "operator": op, "patch": p}


def genre_for(pl: dict, p: dict) -> dict:
    g = B.genres().get("electronium-69", {"name": "Electronium", "master": {}})
    g = dict(g, bpm=pl["bpm"], sounds={}, drums="electronium", electronium=p, melody={"writer": "electronium"})
    import electronium_drums
    g["_kit"] = electronium_drums.kit()
    g["name"] = "Electronium (whole song)"
    if pl.get("style"):                                   # styled songs: a true-peak limiter, so checks.json's -1 dBTP holds
        g["master"] = {**g.get("master", {}), "true_peak": -1.2}
    return g


def song(bounty, key=None, bpm=None, length="normal", reharm=0.25, brief="", title=None, out: Path | None = None,
         operator: dict | None = None, log=print, style="auto", seconds=None, form=None, motif=None,
         motif_midi: Path | None = None, salt=0, novelty_max=0.85, sounds: dict | None = None) -> Path:
    """Plan, perform and write a song folder. With a style (not "legacy") the hook is checked against every song
    under tracks/ and rewritten with a new salt (up to 5 times) while its longest shared run is over novelty_max.
    sounds {part: LMMS sound}: those parts played by LMMS presets (lmms_sounds.get: an id or a few words); their
    engine sound stays as the fallback."""
    import motif as MO
    if motif_midi:
        motif = MO.from_midi_clip(Path(motif_midi))
    pl = plan(bounty, key, bpm, length, reharm, style, seconds, form, motif, brief, salt)
    title = title or pl["title"]
    name = B.slug(title)
    out = out or DATA / "tracks" / name
    out.mkdir(parents=True, exist_ok=True)
    op = operator or OP.operate(pl["sections"], EL.patch(pl["patch"]), brief, log=log, bpm=pl["bpm"])
    perf = perform(pl, op)
    styled = pl.get("style", "legacy") != "legacy"
    nov = None
    if styled:
        lib = MO.library(DATA / "tracks", exclude=out)
        nov = MO.novelty(pl, perf, lib)
        for _ in range(5):
            if nov <= novelty_max:
                break
            salt += 1
            log(f"the hook is {nov:.0%} like a song in the library: rewriting it (salt {salt})")
            pl = plan(bounty, key, bpm, length, reharm, style, seconds, form, motif, brief, salt)
            perf = perform(pl, op)
            nov = MO.novelty(pl, perf, lib)
    p = perf["patch"]
    g = genre_for(pl, p)
    mid = out / f"{name}.mid"
    B.write_midi(mid, title, pl["bpm"], perf["parts"], perf["drums"])
    from core.instruments import to_toml
    (out / "instruments.toml").write_text(to_toml(B.instrument_map(g, title, name, EL.bounty_int(bounty) % 100000)),
                                          encoding="utf-8")
    if sounds:
        import lmms_sounds as LS
        log("LMMS sounds:")
        LS.set_parts(out, sounds, tuned=LS.available(), log=log)
    (out / "electronium.toml").write_text(EL.dump({k: v for k, v in p.items() if not k.startswith("_")}), encoding="utf-8")
    bars = sum(s["bars"] for s in pl["sections"])
    secs = bars * 4 * 60 / pl["bpm"]
    how = f", style {pl['style']}, form {pl['form']}" if styled else ""
    lines = [f"{title} — the Electronium, a whole song from Bounty {bounty}: {pl['key']}, {pl['bpm']:g} bpm, {bars} bars "
             f"({int(secs // 60)}:{secs % 60:04.1f}), reharm {reharm}{how}", "", "Chords:"]
    lines += [f"  {k}: {chord_text(v, pl['tonic'], pl['mode'])}" for k, v in pl["loops"].items()]
    lines += ["", "Sections:"] + [f"  {s['start']:3d}-{s['start'] + s['bars'] - 1:3d}  {s['name']:12s} loop {s['loop']}  "
                                  f"parts: {', '.join(s['parts']):48s} drums: {', '.join(s['drums'])}" for s in pl["sections"]]
    lines += ["", OP.text(op), ""] + perf["machine"].summary()
    lines += ["", "tracks: " + ", ".join(f"{k} {len(v)} notes" for k, v in perf["parts"].items() if v) + f", drums {len(perf['drums'])} hits"]
    ch = MO.analyse(pl, perf)
    if nov is not None:
        ch["novelty"] = round(nov, 3)
    lines += [""] + MO.report(ch)
    (out / "checks.json").write_text(json.dumps(ch, indent=1))
    (out / "notes.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    src = {"kind": "electronium-song", "bounty": bounty, "key": pl["key"], "bpm": pl["bpm"],
           "length": length, "reharm": reharm, "title": title, "operator": op["by"],
           "brief": brief or op.get("brief", ""), "intents": [it for it in op.get("intents", [])]}
    if styled:
        src.update(style=pl["style"], seconds=seconds, form=pl["form"], salt=salt, motif=motif)
    (out / "source.json").write_text(json.dumps(src, indent=1))
    log("\n".join(lines))
    return out


def plan_from_source(src: dict) -> dict:
    """The plan a source.json was made from (one without a style is the legacy planner's)."""
    return plan(src["bounty"], src.get("key"), src.get("bpm"), src.get("length", "normal"), src.get("reharm", 0.25),
                src.get("style", "legacy"), src.get("seconds"), src.get("form"), src.get("motif"), src.get("brief", ""),
                src.get("salt", 0))


def check_audio(out: Path, log=print) -> dict | None:
    """After a render: loudness, true peak and the quiet sections against the choruses, added to checks.json and notes.txt."""
    import motif as MO
    wav = next((w for w in sorted((out / "exports").glob("*.wav")) if "preview" not in w.name), None)
    if not wav:
        return None
    try:
        au = MO.audio_checks(wav, plan_from_source(json.loads((out / "source.json").read_text())))
    except Exception as e:      # a check never costs the render
        log(f"audio checks skipped: {e}")
        return None
    try:
        ch = json.loads((out / "checks.json").read_text())
    except (OSError, ValueError):
        ch = None
    if ch:
        ch["audio"] = au
        (out / "checks.json").write_text(json.dumps(ch, indent=1))
        lines = (out / "notes.txt").read_text().split("\n")
        i = lines.index("Checks:") if "Checks:" in lines else len(lines)
        lines = lines[:i] + MO.report(ch, au) + [""]
        (out / "notes.txt").write_text("\n".join(lines), encoding="utf-8")
        log("\n".join(MO.report(ch, au)))
    return au


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--bounty", default="1969")
    ap.add_argument("--key")
    ap.add_argument("--bpm", type=float)
    ap.add_argument("--length", default="normal", choices=sorted(set(LAYOUTS) | set(STY.LENGTH_SECONDS)))
    ap.add_argument("--reharm", type=float, default=0.25)
    ap.add_argument("--brief", default="", help='plain words for the operator, e.g. "make the bridge more restless"')
    ap.add_argument("--title")
    ap.add_argument("--out", type=Path, help="the track folder (default: tracks/<title>)")
    ap.add_argument("--style", default="auto", choices=["auto", "legacy"] + list(STY.STYLES),
                    help="auto: from the brief's words, else the Bounty; legacy: the original planner")
    ap.add_argument("--seconds", type=float, help="exact length (for video): bars to fit, tempo to the second when --bpm is free")
    ap.add_argument("--form", choices=list(STY.FORMS))
    ap.add_argument("--motif", help='a theme to build on, e.g. "E5:2 G#5:2 B5:4 r:2" (note:sixteenths, r = rest)')
    ap.add_argument("--motif-midi", type=Path, help="a MIDI clip whose first two bars are the theme")
    ap.add_argument("--salt", type=int, default=0, help="another take of the same Bounty")
    ap.add_argument("--lmms", action="append", default=[], metavar="PART=SOUND",
                    help='play a part with an LMMS sound, e.g. --lmms lead="soft flute" (lmms_sounds.py find lists them)')
    ap.add_argument("--render", action="store_true")
    ap.add_argument("--check", action="store_true", help="after --render: loudness, true peak and dynamics checks")
    a = ap.parse_args()
    out = song(a.bounty, a.key, a.bpm, a.length, a.reharm, a.brief, a.title, a.out, style=a.style, seconds=a.seconds,
               form=a.form, motif=a.motif, motif_midi=a.motif_midi, salt=a.salt,
               sounds=dict(x.split("=", 1) for x in a.lmms))
    if a.render:
        B.render(out)
        if a.check:
            check_audio(out)


if __name__ == "__main__":
    main()
