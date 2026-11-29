"""The motif writer: a song's lead written the way songwriters write one, from a short idea that comes back.

Each loop of the song (V verse, P pre-chorus, A chorus, B bridge, F float) gets a two-bar motif: a rhythm built from
the style's one-bar cells, a contour walked over scale degrees, the best of about forty candidates as judged by the
critic (`score`: a 5-10 semitone range, one peak, mostly steps with a leap, a long last note, a little syncopation,
chord tones on the strong beats, the second bar echoing the first, and room to breathe). The chorus motif is the hook.
The pre-chorus borrows the hook's rhythm, the float is the hook's first bar at half speed.

Every 8 bars are four 2-bar slots, each an operation on the motif:
    M motif   V varied ending   S sequenced (moved up or down the scale)   F fragment (its first bar twice)
    C cadence (lands home, held)   R answer (ends open, off the tonic)   N a new contour on its rhythm
    H its first bar alone   - rest
A chorus is "M V M R" when another 8 bars of it follow and "M V M C" when it ends, so it comes back the same every time;
the realization is deterministic per loop and position, and a key change only moves it.

    write(machine, timeline, channel)   the lead line, for electronium.Machine._melody (patch "writer" = "motif")
    analyse(pl, perf)                   chord fit, hook return, rest share, hook strength: the MIDI checks
    audio_checks(wav, pl)               integrated LUFS, true peak, quiet sections against the choruses
    novelty(perf, library)              the longest run of the hook found in earlier songs, 0-1
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

import styles as STY

VERSE_PLANS = ["M V S C", "M R M C", "M V F C", "M S M C"]
PLANS = {"chorus": ("M V M R", "M V M C"), "prechorus": ("M S S R", "M S S R"), "bridge": ("M V N R", "M V N C"),
         "break": ("- H - H", "- H - H"), "outro": ("M C - -", "M C - -"), "intro": ("- - - -", "- - - -")}
TAGS = {"M": "Mo", "V": "Va", "S": "Sq", "F": "Fr", "C": "Ca", "R": "An", "N": "Nw", "H": "Fr", "-": "·"}
NAMES = {"Mo": "motif", "Va": "motif, new ending", "Sq": "motif sequenced", "Fr": "motif fragment", "Ca": "motif to a cadence",
         "An": "motif answered (open)", "Nw": "new contour on the motif's rhythm"}
CANDIDATES = 40


def _rng(m, *tags) -> np.random.Generator:
    import electronium as EL
    return np.random.default_rng([m.bounty, EL._crc(":".join(str(t) for t in tags))])


# ------------------------------------------------------------------ making motifs

def _rhythm(r, cells: list, legato: float, rest: float, bar1: list | None = None) -> list[tuple]:
    """(onset, duration) in 16ths over two bars; the second bar closes on a long note with a breath after it."""
    a = list(bar1) if bar1 is not None else sorted(cells[int(r.integers(len(cells)))])
    if bar1 is None and r.random() < 0.5 and len(a) > 3:            # a cell with one onset moved or dropped
        k = int(r.integers(1, len(a)))
        if r.random() < 0.5:
            a.pop(k)
        else:
            a[k] = int(np.clip(a[k] + r.choice([-1, 1]), a[k - 1] + 1, 15))
            a = sorted(set(a))
    b = sorted(cells[int(r.integers(len(cells)))]) if r.random() < 0.6 else list(a)
    b = [x for x in b if x < int(r.choice([8, 10, 12]))] or [0]
    ons = a + [16 + x for x in b]
    out = []
    for i, on in enumerate(ons):
        if i + 1 < len(ons):
            gap = ons[i + 1] - on
            d = max(1, int(round(gap * legato)) - (1 if gap > 2 and r.random() < rest else 0))
        else:
            d = max(3, min(8, 30 - on))
        out.append((on, d))
    return out


def song_cells(r, cells: list) -> list[list[int]]:
    """This song's own rhythm cells: three of the style's, each nudged (an onset moved, added or dropped), and one
    new cell of about the same density, so songs in one style share a feel but not their rhythms."""
    pick = [sorted(cells[int(i)]) for i in r.choice(len(cells), size=min(3, len(cells)), replace=False)]
    out = []
    for c in pick:
        c = list(c)
        if r.random() < 0.75 and len(c) > 1:
            k = int(r.integers(1, len(c)))
            c[k] = int(np.clip(c[k] + r.choice([-1, 1, 2]), 1, 15))
        if r.random() < 0.4:
            free = [x for x in range(1, 16) if x not in c]
            c.append(int(r.choice(free)))
        if r.random() < 0.3 and len(c) > 3:
            c.pop(int(r.integers(1, len(c))))
        out.append(sorted(set(c)))
    n = int(np.clip(round(np.mean([len(c) for c in cells]) + r.normal(0, 0.8)), 2, 8))
    grid = int(r.choice([1, 2, 2]))
    new = sorted(set([0 if r.random() < 0.7 else int(r.choice([2, 3]))] + [int(x) for x in r.choice(range(grid, 16, grid), size=n - 1, replace=False)]))
    return out + [new]


def _contour(r, n: int, weights: dict, start: int | None = None) -> list[int]:
    """Scale degrees: up to one peak, then down, closing on a chord tone of the frame (0, 2, 4)."""
    ks = sorted(weights)
    w = np.array([weights[k] for k in ks], float)
    w /= w.sum()
    peak = int(r.integers(max(1, n // 3), max(2, n - 1)))
    d = [int(r.choice([0, 2, 4, 2])) if start is None else start]
    for i in range(1, n):
        k = ks[int(r.choice(len(ks), p=w))]
        up = (i <= peak) != (r.random() < 0.22)
        d.append(d[-1] + (k if up else -k))
    if n > 2:
        d[-1] = min((0, 2, 4, -3, -5, 7), key=lambda t: (abs(t - d[-2]), abs(t)))
    return d


def score(notes: list[tuple], rest_target: float) -> float:
    """The critic, 0-1: how strong a two-bar motif is as a hook. notes: (onset16, dur16, degree)."""
    if len(notes) < 3:
        return 0.0
    degs = [n[2] for n in notes]
    span = max(degs) - min(degs)
    s = {}
    s["range"] = 1.0 if 3 <= span <= 6 else 0.5 if span in (2, 7) else 0.0
    n1 = sum(1 for n in notes if n[0] < 16)
    n2 = len(notes) - n1
    s["count"] = (1.0 if 3 <= n1 <= 7 else 0.3) * 0.5 + (1.0 if 2 <= n2 <= 6 else 0.3) * 0.5
    tops = sum(1 for x in degs if x == max(degs))
    s["peak"] = 1.0 if tops == 1 else 0.5 if tops == 2 else 0.0
    s["ending"] = 1.0 if notes[-1][1] >= 3 and notes[-1][1] >= max(n[1] for n in notes[:-1]) else 0.3
    sync = sum(1 for n in notes if n[0] % 4 and n[1] >= 2)
    s["syncopation"] = 1.0 if 1 <= sync <= 3 else 0.5 if sync == 4 else 0.2
    moves = [abs(b - a) for a, b in zip(degs, degs[1:])]
    steps = sum(1 for x in moves if x <= 1) / len(moves)
    leaps = sum(1 for x in moves if x >= 3)
    s["steps"] = min(1.0, steps / 0.6) * (1.0 if 1 <= leaps <= 2 else 0.6 if leaps == 0 else 0.2)
    same = sum(1 for x in moves if x == 0) / len(moves)
    s["steps"] *= 1.0 if same <= 0.3 else max(0.0, 1 - (same - 0.3) * 2.5)
    strong = [n for n in notes if n[0] % 8 == 0]
    s["chord"] = sum(1 for n in strong if n[2] % 7 in (0, 2, 4)) / len(strong) if strong else 0.5
    r1, r2 = {n[0] for n in notes if n[0] < 16}, {n[0] - 16 for n in notes if n[0] >= 16}
    j = len(r1 & r2) / max(1, len(r1 | r2))
    s["echo"] = 1.0 if 0.3 <= j <= 0.8 else 0.5
    covered = sum(min(n[1], 32 - n[0]) for n in notes)
    s["air"] = max(0.0, 1 - abs((1 - covered / 32) - rest_target) * 4)
    wt = {"range": 1.0, "count": 0.8, "peak": 1.0, "ending": 0.8, "syncopation": 0.7, "steps": 1.2, "chord": 1.0,
          "echo": 0.8, "air": 0.9}
    return float(sum(s[k] * wt[k] for k in wt) / sum(wt.values()))


def breathe(rh: list[tuple], rest: float) -> list[tuple]:
    """Note lengths fitted so the two bars are silent about `rest` of the time (the gaps between onsets stay)."""
    want = 32 * (1 - rest)
    ons = [on for on, _ in rh] + [32]
    room = [ons[i + 1] - on for i, (on, _) in enumerate(rh)]
    cur = sum(min(d, g) for (_, d), g in zip(rh, room))
    if not cur:
        return rh
    f = want / cur
    out = []
    for i, ((on, d), g) in enumerate(zip(rh, room)):
        last = i == len(rh) - 1
        nd = int(round(d * f))
        nd = max(3 if last else 1, min(nd, g - (0 if g <= 2 else 1) if not last else min(8, g)))
        out.append((on, nd))
    return out


def best(r, lead: dict, n: int = CANDIDATES, bar1: list | None = None, start: int | None = None) -> tuple[list, float]:
    cands = []
    for _ in range(n):
        rh = _rhythm(r, lead["cells"], lead.get("legato", 0.85), lead.get("rest", 0.3), bar1)
        rh = breathe(rh, max(0.15, lead.get("rest", 0.3) - 0.06))
        dg = _contour(r, len(rh), lead["intervals"], start)
        notes = [(on, d, g, "") for (on, d), g in zip(rh, dg)]
        cands.append((score(notes, lead.get("rest", 0.3)), notes))
    sc, notes = max(cands, key=lambda c: c[0])
    return notes, sc


def from_given(given: list, scale: list[int], R: int) -> list[tuple]:
    """A motif someone wrote, [[onset16, dur16, pitch]], as degrees over R. One bar is answered by a second."""
    import electronium as EL
    g = sorted((int(a), max(1, int(b)), int(c)) for a, b, c in given if int(a) < 32)
    ri = scale.index(EL.Machine.snap(scale, R))
    notes = [(on, d, scale.index(EL.Machine.snap(scale, q)) - ri, "fixed") for on, d, q in g]
    if notes and max(n[0] for n in notes) < 16:
        tail = [(on + 16, d, deg, "") for on, d, deg, _ in notes]
        tail[-1] = (tail[-1][0], max(3, min(8, 30 - tail[-1][0])), min((0, 2, 4), key=lambda t: abs(t - tail[-1][2])), "")
        notes += tail
    return notes


def parse_text(s: str) -> list[list[int]]:
    """'E5:2 G#5:2 r:2 B5:4' (note:16ths, r for a rest) -> [[onset16, dur16, pitch]]."""
    import electronium as EL
    out, t = [], 0
    for tok in s.replace(",", " ").split():
        name, _, d = tok.partition(":")
        d = int(d or 2)
        if name.lower() not in ("r", "rest", "-"):
            octv = int("".join(ch for ch in name if ch.isdigit() or ch == "-")[-1] if any(ch.isdigit() for ch in name) else 5)
            pc = EL.note_pc(name.rstrip("0123456789-"))
            out.append([t, d, 12 * (octv + 1) + pc])
        t += d
    return out


def from_midi_clip(path: Path, bars: int = 2) -> list[list[int]]:
    """The first `bars` bars of a MIDI file's lead (a track named lead, melody or flute, else the highest one), as a motif."""
    import features as F
    song = F.from_midi(Path(path))
    tracks = {k: v for k, v in song["parts"].items() if v}
    if not tracks:
        raise ValueError(f"{path}: no notes")
    named = [v for k, v in tracks.items() if k.lower() in ("lead", "melody", "flute")]
    lead = named[0] if named else max(tracks.values(), key=lambda v: np.mean([n[2] for n in v]))
    q = sorted((int(round(n[0] * 4)), max(1, int(round(n[1] * 4))), int(n[2])) for n in lead)   # to the sixteenth
    t0 = q[0][0] // 16 * 16
    return [[on - t0, d, p] for on, d, p in q if on - t0 < bars * 16]


def guess_key(given: list) -> tuple[int, str]:
    """The key a motif most likely sits in: pitch classes weighted by length, the last note counted twice."""
    w = np.zeros(12)
    for i, (on, d, q) in enumerate(given):
        w[q % 12] += d * (2 if i == len(given) - 1 else 1) * (1.5 if on % 16 == 0 else 1)
    best_, bk = (0, "major"), -1e9
    for t in range(12):
        for mode, sc in (("major", STY.MAJOR), ("minor", STY.MINOR)):
            fit = sum(w[(t + i) % 12] for i in sc) + 0.6 * w[t] + 0.3 * w[(t + 7) % 12] - 2 * sum(w[(t + i) % 12] for i in range(12) if i not in sc)
            if fit > bk:
                best_, bk = (t, mode), fit
    return best_


# ------------------------------------------------------------------ operations on a motif

def op(notes: list[tuple], what: str, r, k: int = 1, alt: list | None = None) -> list[tuple]:
    if what in ("M", "-"):
        return list(notes) if what == "M" else []
    if what == "V":                                                  # a new ending
        out = list(notes)
        i = len(out) - 1
        on, d, g, _ = out[i]
        out[i] = (on, d, g + int(r.choice([1, -1, 2])), "")
        if len(out) > 3 and r.random() < 0.6:
            on, d, g, _ = out[i - 1]
            out[i - 1] = (on, d, g + int(r.choice([1, -1])), "")
        return out
    if what == "S":
        return [(on, d, g + k, "") for on, d, g, _ in notes]
    if what in ("F", "H"):
        head = [n for n in notes if n[0] < 16]
        out = list(head) if what == "H" else head + [(on + 16, d, g + k if what == "F" else g, "") for on, d, g, _ in head]
        on, d, g, mk = out[-1]
        out[-1] = (on, max(d, min(6, (16 if what == "H" else 32) - 2 - on)), g, mk)
        return out
    if what == "C":
        out = [n for n in notes if n[0] <= 24] or list(notes)
        on, d, g, _ = out[-1]
        out[-1] = (on, 31 - on, g, "home")
        return out
    if what == "R":
        out = list(notes)
        on, d, g, _ = out[-1]
        out[-1] = (on, d, g, "open")
        return out
    if what == "N":
        src = alt or notes
        return [(on, d, g, "") for (on, d, _, _), g in zip(notes, [n[2] for n in src] + [0] * len(notes))]
    raise ValueError(what)


def plan_for(kind: str, loop_plan: str, half: int, bars: int) -> list[str]:
    """The slot operations for one pass (up to 8 bars) of a section."""
    if kind == "verse":
        ops = loop_plan.split()
        if half == 0 and ops[-1] == "C":
            ops[-1] = "R"
    else:
        ops = PLANS.get(kind, PLANS["chorus"])[half].split()
    slots = max(1, bars // 2)
    if slots >= 4:
        return ops
    return ops[:slots - 1] + [ops[-1]]


# ------------------------------------------------------------------ the writer

def _sections(tl: list[dict]) -> list[list[dict]]:
    out = []
    for c in tl:
        if not out or c.get("restart") or c.get("section") != out[-1][0].get("section") or c.get("loop") != out[-1][0].get("loop"):
            out.append([])
        out[-1].append(c)
    return out


def write(m, timeline: list[dict], ch: dict) -> list[tuple]:
    import electronium as EL
    p = m.p
    cfg = p.get("motif", {}) or {}
    st = STY.get(cfg.get("style", "aero"))
    salt = int(cfg.get("salt", 0))
    lead = dict(st["lead"], cells=song_cells(_rng(m, "cells", salt), st["lead"]["cells"]))
    tl = [c for c in timeline if c["bar"] < m.bars]
    secs = _sections(tl)
    first_of = {}
    for s in secs:
        first_of.setdefault(s[0].get("loop", "A"), s[0])
    lo0, hi0 = (m.at(0, ch)["register"])

    # one motif per loop, the hook first
    motifs, info = {}, {"loops": {}}
    for loop in ["A"] + [k for k in first_of if k != "A"]:
        ctx0 = first_of.get(loop) or tl[0]
        ctx0 = {**ctx0, "tr": 0}
        scale = m.bar_scale(ctx0)
        _, root = m.chord_at(ctx0, 0)
        r = _rng(m, "motif", loop, salt)
        if loop == "A" and cfg.get("given"):
            gp = [int(x[2]) for x in cfg["given"]]
            centre = (min(gp) + max(gp)) / 2
            R = min((q for q in range(lo0 - 24, hi0 + 13) if q % 12 == root and q <= min(gp) + 2), key=lambda q: abs(q - centre + 3))
            notes, sc = from_given(cfg["given"], scale, R), None
            sc = score([n[:3] + ("",) for n in notes], lead.get("rest", 0.3))
        else:
            if loop == "P" and "A" in motifs:
                notes, sc = best(r, lead, 20, bar1=[n[0] for n in motifs["A"]["notes"] if n[0] < 16])
            elif loop == "F" and "A" in motifs:
                head = [n for n in motifs["A"]["notes"] if n[0] < 16]
                notes = [(on * 2, max(2, d * 2), g, "") for on, d, g, _ in head]
                sc = score(notes, lead.get("rest", 0.3))
            elif loop == "V" and cfg.get("given") and "A" in motifs:   # a given hook: the verse keeps its rhythm, a new line
                alt = best(r, lead, 20)[0]
                notes = op(motifs["A"]["notes"], "N", r, alt=alt)
                sc = score(notes, lead.get("rest", 0.3))
            else:
                notes, sc = best(r, lead)
            lift = {"A": 0.62, "V": 0.42, "P": 0.5, "B": 0.5, "F": 0.55}.get(loop, 0.5)
            target = lo0 + (hi0 - lo0) * lift
            degs = [n[2] for n in notes]
            mid = (min(degs) + max(degs)) / 2 * 1.75
            R = min((q for q in range(lo0 - 12, hi0 + 1) if q % 12 == root), key=lambda q: abs(q + mid - target))
        alt, _ = best(_rng(m, "motif-new", loop, salt), lead, 12, bar1=None)
        motifs[loop] = {"notes": notes, "score": sc, "R": R, "alt": alt, "scale": scale,
                        "verse": VERSE_PLANS[int(r.integers(len(VERSE_PLANS)))], "seq": int(r.choice([1, -1, 2]))}
        info["loops"][loop] = {"score": round(float(sc), 3), "motif": [list(n[:3]) for n in notes],
                               "text": text(notes, scale, R)}
    info["hook"] = info["loops"]["A"]["score"]
    m.motif_info = info

    line = []
    last = max((c["bar"] for c in tl if c.get("lead", True) and not c.get("kime")), default=-1)
    home_pc = (tl[0]["tonic"] if p["root"] == "key" else EL.note_pc(p["root"])) % 12
    for sec in secs:
        loop = sec[0].get("loop", "A")
        kind = sec[0].get("kind") or ("chorus" if loop == "A" else "verse")
        mo = motifs.get(loop) or motifs["A"]
        n = len(sec)
        for pas in range(0, n, 8):
            bars = sec[pas:pas + 8]
            half = 0 if pas + 8 < n and n - (pas + 8) >= 4 else 1
            ops = plan_for(kind, mo["verse"], half, len(bars))
            for k, what in enumerate(ops):
                slot = bars[2 * k:2 * k + 2]
                if not slot:
                    continue
                if 2 * k + 2 >= len(bars) and len(bars) % 2 and k == len(ops) - 1:
                    slot = bars[2 * k:]
                rs = _rng(m, "slot", loop, kind, half, k, what, salt)
                kk = mo["seq"] * (k if kind == "prechorus" else 1)
                notes = op(mo["notes"], what, rs, kk, alt=mo["alt"])
                if what != "M" and loop == "A" and cfg.get("given"):
                    notes = [nn[:3] + ("" if nn[3] == "fixed" else nn[3],) for nn in notes]
                rel = realize(m, ch, notes, slot, mo, home_pc, rs)
                for j, c in enumerate(slot):
                    b = c["bar"]
                    cp = m.at(b, ch)
                    lo, hi = cp["register"]
                    scale = m.bar_scale(c)
                    bar_notes = [(t - j * 4, d, q + c.get("tr", 0), v) for (t, d, q, v) in rel if j * 4 <= t < j * 4 + 4]
                    tr = int(cp.get("transpose", 0))
                    bar_notes = [(t, d, m.fold(m.steps_from(scale, q, tr) if tr else q, lo - 12, hi + 12) + 12 * int(cp.get("octave", 0)), v)
                                 for (t, d, q, v) in bar_notes]
                    tag = TAGS[what] if bar_notes else "·"
                    if b == last and p.get("ending", "home") == "home":
                        home = (home_pc + c.get("tr", 0)) % 12
                        ref = bar_notes[-1][2] if bar_notes else (lo + hi) // 2
                        q = min((x for x in range(lo - 5, hi + 1) if x % 12 == home), key=lambda x: abs(x - ref), default=ref)
                        t0 = bar_notes[-1][0] if bar_notes and bar_notes[-1][0] <= 2.5 else min(3.0, (bar_notes[-1][0] + bar_notes[-1][1]) if bar_notes else 0.0)
                        bar_notes = [x for x in bar_notes if x[0] < t0] + [(t0, 3.95 - t0, q, 0.85)]
                        tag = "E"
                    for (t, d, q, v) in bar_notes:
                        line.append((b * 4 + t, d, q, v, int(round((b * 4 + t) * 4))))
                    m.log.append(tag)
            # bars a short plan did not cover
            covered = sum(len(bars[2 * k:2 * k + 2]) for k in range(len(ops)))
            for c in bars[covered:]:
                m.log.append("·")
    return line


def realize(m, ch: dict, notes: list[tuple], slot: list[dict], mo: dict, home_pc: int, r) -> list[tuple]:
    """A slot's notes as (beat in slot, beats, pitch at tr 0, vel): degrees over the loop's root, strong beats and long
    notes on chord tones, cadences home, answers open, all inside the lead's register."""
    scale, R = mo["scale"], mo["R"]
    lo, hi = m.at(slot[0]["bar"], ch)["register"]
    out, prev = [], None
    peak = max((n[2] for n in notes), default=0)
    for (on, d, g, mark) in notes:
        bi = on // 16
        if bi >= len(slot):
            continue
        ctx = {**slot[bi], "tr": 0}
        beat = (on % 16) / 4
        pcs, root = m.chord_at(ctx, beat)
        q = m.steps_from(scale, R, g)
        if mark == "home":
            q = min((x for x in range(q - 7, q + 8) if x % 12 == home_pc), key=lambda x: (abs(x - q), x))
        elif mark == "open":
            want = (home_pc + 7) % 12
            tones = [x for x in range(q - 5, q + 6) if x % 12 in pcs and x % 12 != home_pc]
            tones = [x for x in tones if x % 12 == want] or tones
            q = min(tones, key=lambda x: (abs(x - q), x)) if tones else q
        elif mark != "fixed" and (on % 8 == 0 or d >= 4) and q % 12 not in pcs:
            cands = [x for x in range(q - 4, q + 5) if x % 12 in pcs]
            if cands:
                up = prev is None or q >= prev
                q = min(cands, key=lambda x: (abs(x - q), (x < q) if up else (x > q)))
        while q > hi:
            q -= 12
        while q < lo - 2:
            q += 12
        v = 0.74 + (0.1 if on % 16 == 0 else 0.05 if on % 4 == 0 else 0.0) + (0.06 if g == peak else 0.0) + float(r.normal(0, 0.025))
        out.append((on / 4, max(0.2, d / 4 - 0.02), int(q), float(np.clip(v, 0.3, 1.0))))
        prev = q
    return out


def text(notes: list[tuple], scale: list[int], R: int) -> str:
    import electronium as EL
    import skeleton as SK
    pcs = sorted({q % 12 for q in scale})
    names = min((SK.FLAT, SK.SHARP), key=lambda nm: (-len({nm[x][0] for x in pcs}), sum(len(nm[x]) for x in pcs)))
    out, t = [], 0
    for on, d, g, _ in notes:
        if on > t:
            out.append(f"r:{on - t}")
        q = EL.Machine.steps_from(scale, R, g)
        out.append(f"{names[q % 12]}{q // 12 - 1}:{d}")
        t = on + d
    return " ".join(out)


# ------------------------------------------------------------------ measures

def onset_hist(notes) -> np.ndarray:
    h = np.zeros(16)
    for n in notes:
        h[int(round(n[0] * 4)) % 16] += 1
    return h


def interval_hist(notes) -> np.ndarray:
    h = np.zeros(13)
    ps = [n[2] for n in sorted(notes)]
    for a, b in zip(ps, ps[1:]):
        h[min(12, abs(b - a))] += 1
    return h


def cos(a, b) -> float:
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    return float(a @ b / (na * nb)) if na and nb else 0.0


def rest_share(notes, bars: set) -> float:
    """The share of 16ths, over the bars the lead plays in, with no lead note sounding."""
    if not bars:
        return 0.0
    on = np.zeros((max(bars) + 2) * 16, bool)
    for t, d, *_ in notes:
        a, b = int(round(t * 4)), int(round((t + d) * 4))
        on[a:max(a + 1, b)] = True
    steps = [b * 16 + i for b in bars for i in range(16)]
    return float(1 - on[steps].mean())


def _set(notes, t0, t1, tr) -> set:
    return {(round((n[0] - t0) * 4), n[2] - tr) for n in notes if t0 <= n[0] < t1}


def hook_return(pl: dict, notes) -> float:
    """How much of the first chorus (the first A section when there are not two choruses)'s first 8 bars comes back in the last chorus (the best-matching 8 bars of it)."""
    a = [s for s in pl["sections"] if s["loop"] == "A" and s["kind"] == "chorus"]
    if len(a) < 2:
        a = [s for s in pl["sections"] if s["loop"] == "A" and s["kind"] in ("chorus", "verse")]
    if len(a) < 2:
        return 1.0
    f, l = a[0], a[-1]
    t0 = (f["start"] - 1) * 4
    ref = _set(notes, t0, t0 + min(8, f["bars"]) * 4, f.get("tr", 0))
    if not ref:
        return 0.0
    best_ = 0.0
    for k in range(0, l["bars"] - min(8, f["bars"]) + 1, 8):
        u0 = (l["start"] - 1 + k) * 4
        got = _set(notes, u0, u0 + min(8, f["bars"]) * 4, l.get("tr", 0))
        best_ = max(best_, len(ref & got) / max(len(ref), len(got)))
    return best_


def chord_fit(notes, timeline) -> float:
    """The share of the lead's strong-beat and long notes that are tones of the chord under them."""
    import electronium as EL
    by_bar = {c["bar"]: c for c in timeline}
    hit = tot = 0
    for t, d, q, *_ in notes:
        if not (abs(t - round(t)) < 1e-6 and round(t) % 2 == 0) and d < 1.0:
            continue
        c = by_bar.get(int(t // 4))
        if not c or not c.get("chords"):
            continue
        pcs, _ = EL.Machine.chord_at(c, t % 4)
        tot += 1
        hit += (q % 12) in pcs
    return hit / tot if tot else 1.0


def analyse(pl: dict, perf: dict) -> dict:
    notes = perf["parts"].get("lead", [])
    tl = perf["timeline"]
    bars = {c["bar"] for c in tl if c.get("lead")}
    info = getattr(perf.get("machine"), "motif_info", None) or {}
    out = {"chord_fit": round(chord_fit(notes, tl), 3), "hook_return": round(hook_return(pl, notes), 3),
           "rest_share": round(rest_share(notes, bars), 3), "lead_notes": len(notes)}
    if info:
        out["hook_strength"] = info.get("hook")
        out["hook"] = info["loops"]["A"]["text"]
    out["pass"] = {"chord_fit": out["chord_fit"] >= 0.75, "hook_return": out["hook_return"] >= 0.8,
                   "rest_share": 0.25 <= out["rest_share"] <= 0.4}
    if (pl.get("patch", {}).get("motif") or {}).get("given"):
        out["given"] = True
        out["pass"]["rest_share"] = True
    return out


def audio_checks(wav: Path, pl: dict) -> dict:
    """Integrated loudness, true peak (4x oversampled) and each section's loudness against the choruses."""
    import pyloudnorm as pyln
    import soundfile as sf
    from scipy.signal import resample_poly
    y, sr = sf.read(str(wav), always_2d=True)
    meter = pyln.Meter(sr)
    lufs = float(meter.integrated_loudness(y))
    tp = 20 * np.log10(max(1e-9, float(np.max(np.abs(resample_poly(y, 4, 1, axis=0))))))
    spb = 60 / pl["bpm"] * sr
    secs = []
    for s in pl["sections"]:
        a, b = int((s["start"] - 1) * 4 * spb), int((s["start"] - 1 + s["bars"]) * 4 * spb)
        seg = y[a:min(b, len(y))]
        l = float(meter.integrated_loudness(seg)) if len(seg) > sr * 0.5 else float("nan")
        secs.append({"name": s["name"], "kind": s["kind"], "lufs": round(l, 1)})
    ch = [x["lufs"] for x in secs if x["kind"] == "chorus" and np.isfinite(x["lufs"])]
    quiet = [x["lufs"] for x in secs if x["kind"] in ("verse", "break", "bridge") and np.isfinite(x["lufs"])]
    gap = round(float(np.mean(quiet) - np.mean(ch)), 1) if ch and quiet else None
    out = {"lufs": round(lufs, 1), "true_peak_db": round(tp, 2), "sections": secs}
    if gap is not None:
        out["quiet_vs_chorus_lu"] = gap
    out["pass"] = {"true_peak": bool(tp <= -1.0), "quiet_vs_chorus": bool(gap is None or -6.0 <= gap <= -1.5)}
    return out


def report(ch: dict, audio: dict | None = None) -> list[str]:
    ok = lambda b: "ok" if b else "CHECK"
    out = ["Checks:",
           f"  melody fits the chords   {ch['chord_fit']:.0%} of strong and long notes are chord tones   [{ok(ch['pass']['chord_fit'])}]",
           f"  the hook returns         {ch['hook_return']:.0%} of the first chorus comes back in the last   [{ok(ch['pass']['hook_return'])}]",
           f"  the lead breathes        rests {ch['rest_share']:.0%} of its bars ("]
    out[-1] += ("your theme's own)   [ok]" if ch.get("given") else f"25-40%)   [{ok(ch['pass']['rest_share'])}]")
    if "hook_strength" in ch:
        out.append(f"  hook strength            {ch['hook_strength']:.2f} (the critic, 0-1): {ch['hook']}")
    if "novelty" in ch:
        out.append(f"  novelty                  {1 - ch['novelty']:.0%} new against the library (longest shared run {ch['novelty']:.0%})")
    if audio:
        out.append(f"  loudness                 {audio['lufs']:.1f} LUFS, true peak {audio['true_peak_db']:.1f} dBTP   [{ok(audio['pass']['true_peak'])}]")
        if "quiet_vs_chorus_lu" in audio:
            out.append(f"  dynamics                 quiet sections {audio['quiet_vs_chorus_lu']:+.1f} LU against the choruses (about -3)"
                       f"   [{ok(audio['pass']['quiet_vs_chorus'])}]")
    return out


# ------------------------------------------------------------------ the novelty guard

def tokens(notes) -> list[tuple]:
    ns = sorted((n[0], n[2]) for n in notes)
    return [(b[1] - a[1], int(round((b[0] - a[0]) * 4))) for a, b in zip(ns, ns[1:])]


def hook_tokens(pl: dict, notes) -> list[tuple]:
    a = next((s for s in pl["sections"] if s["loop"] == "A"), None)
    if not a:
        return []
    t0 = (a["start"] - 1) * 4
    return tokens([n for n in notes if t0 <= n[0] < t0 + 8])


def longest_run(a: list, b: list) -> int:
    if not a or not b:
        return 0
    best_, prev = 0, [0] * (len(b) + 1)
    for x in a:
        cur = [0] * (len(b) + 1)
        for j, y in enumerate(b):
            if x == y:
                cur[j + 1] = prev[j] + 1
                best_ = max(best_, cur[j + 1])
        prev = cur
    return best_


def library(root: Path, exclude: Path | None = None, cache: Path | None = None) -> list[list[tuple]]:
    """The lead lines of every song under root/*/*.mid as tokens (cached by modification time)."""
    import mido
    cache = cache or root.parent / ".cache" / "novelty.json"
    try:
        memo = json.loads(cache.read_text())
    except (OSError, ValueError):
        memo = {}
    out, changed = [], False
    for mid in sorted(root.glob("*/*.mid")):
        if exclude and mid.parent.resolve() == Path(exclude).resolve():
            continue
        key, mt = str(mid), mid.stat().st_mtime
        if key in memo and memo[key][0] == mt:
            out.append([tuple(t) for t in memo[key][1]])
            continue
        try:
            mf = mido.MidiFile(str(mid))
        except Exception:
            continue
        notes = []
        for tr in mf.tracks:
            name = next((x.name for x in tr if x.type == "track_name"), "").lower()
            if name not in ("lead", "melody", "flute"):
                continue
            tick = 0
            for x in tr:
                tick += x.time
                if x.type == "note_on" and x.velocity > 0:
                    notes.append((tick / mf.ticks_per_beat, 0, x.note))
        toks = tokens(notes)
        memo[key] = [mt, toks]
        changed = True
        out.append(toks)
    if changed:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(memo))
        except OSError:
            pass
    return out


def novelty(pl: dict, perf: dict, lib: list[list[tuple]]) -> float:
    """The longest run of the hook (interval, gap) found in any library lead, as a share of the hook: 0 new, 1 copied."""
    h = hook_tokens(pl, perf["parts"].get("lead", []))
    if len(h) < 3:
        return 0.0
    return max((longest_run(h, t) for t in lib), default=0) / len(h)
