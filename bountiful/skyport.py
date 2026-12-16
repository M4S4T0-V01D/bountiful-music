"""Skyport '97 - M4S4T0. A single for Ao Hatsuyuki '97, pilot of the Aqua Runner AR-97 (vroid-project), and the
seeded song maker built on it.

Frutiger Aero: sunlit, glossy, wet. Bubbly house-pop at 120 bpm in E major, the kind of thing a 2000s console
menu or a glass-and-sky screensaver would play: marimba riffs, a DX electric piano pumping on the off-beats,
glockenspiel and steel pan sparkle, a choir for the sky, and bubbles, water drops and a glassy boot chime made
here. It grows out of her 30 s idle loop "Aqua Runner" (atmos-jungle/songs/ao_aero_loop.py): the verse is that
loop's IV-iii-ii-V changes and its flute hook comes back note for note in the second half of the verse.
The last chorus climbs a semitone (E -> F), and the song ends in F.

  intro   1-8    boot chime, glass arp, bubbles; the kit fades in through a lowpass from bar 5
  verse   9-24   marimba riff, EP, synth bass; vibes answer, then the Aqua Runner flute hook (17-22)
  pre     25-32  half-time, strings swell, snare roll
  chorus  33-48  the hook: flute + square lead + glockenspiel, steel pan off-beats, choir
  float   49-56  drums out, kalimba and a stream of bubbles, a soft kick back from 53
  verse2  57-64  steel pan counter-melody
  chorus2 65-80  chorus again, up a semitone from bar 72 (E7 becomes F7 -> Bbmaj7)
  outro   81-86  the first chorus phrase on flute, the kit falls away, Fmaj9 rings out

86 bars at 120 bpm = 172.0 s = 2:52.
Instruments: GeneralUser GS through fluidsynth, the flute through the University of Iowa samples, drums from
samples/drummachines (909, 808, latin), atmosphere synthesized.
With --lmms the same song is played by LMMS instead of the soundfont (LMMS_VOICES: a DX Rhodes, the STK marimba
and vibraphone, ZynAddSubFX steel drums, bells, choir, strings, pad and bass, a TripleOscillator square lead), in
one headless LMMS run; a stem LMMS can't play falls back to fluidsynth.

--seed N writes a new song with the same band, arrangement, mix and length (about 2:50), and everything that
makes it a song of its own drawn from the seed: the key and tempo, the swing, the form (a 4 or 8 bar pre, an 8 or
16 bar second verse), the chords (intro, verse, pre, chorus and float progressions, each chord with its own
colour), the hook, the chorus tune, the steel pan line and the float melody (Skyport's rhythm cells, every long
note on a chord tone), the marimba riff, bass line, EP comp and kalimba arpeggio, the kit, the sounds (EP, glock,
choir, strings, pad, lead; the tune on flute or alto sax), and a key lift of one or two semitones.
Without --seed it is Skyport '97, note for note.

Run: .venv/bin/python bountiful/skyport.py [--lmms] [--seed N [--title "Name"]] [--dry]
Out: tracks/skyport-97/ (or tracks/skyport-97-lmms/); a seeded song in tracks/<title>/ (or tracks/<title>-lmms/):
     {<name>.mid, stems/, exports/, render_info.json, plan.md for a seeded song}
     --dry renders nothing: it prints the plan, the chord check and the MIDI's md5 as JSON
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy import ndimage, signal

import iowa_lead
import paths
from core import ir

ap = argparse.ArgumentParser(description="Skyport '97, or a new song from a seed")
ap.add_argument("--lmms", action="store_true", help="play the song with LMMS sounds")
ap.add_argument("--seed", type=int, help="write a new song from this seed")
ap.add_argument("--title", help="the seeded song's title (default: one made from the seed)")
ap.add_argument("--dry", action="store_true", help="print the plan as JSON, render nothing")
ap.add_argument("--ir", type=Path, metavar="PATH", help="write the song as Song IR JSON to PATH, render nothing")
ARGS = ap.parse_args()
if ARGS.title and ARGS.seed is None:
    ap.error("--title needs --seed")
SEED = ARGS.seed
gen = np.random.default_rng([SEED, 1997]) if SEED is not None else None


def pick(xs):
    return xs[int(gen.integers(len(xs)))]


ROOT = Path(__file__).resolve().parent.parent
SF2 = paths.SAMPLES / "sf2" / "GeneralUser-GS.sf2"
KIT = paths.SAMPLES / "drummachines"
LMMS = ARGS.lmms
ARTIST = "M4S4T0"
if SEED is None:
    TITLE, SLUG, MIDNAME = "Skyport '97", "skyport-97", "skyport.mid"
else:
    TITLE = " ".join([pick(["Clearwater", "Glass", "Aqua", "Cloud", "Bubble", "Sunlit", "Crystal", "Lagoon",
                            "Horizon", "Breeze", "Skylight", "Coral"]),
                      pick(["Login", "Lobby", "Terminal", "Harbor", "Garden", "Drive", "Screen", "Atrium",
                            "Station", "Concourse", "Desktop", "Shuttle"])])
    TITLE = ARGS.title or TITLE                # drawn either way, so a title doesn't change the song
    SLUG = re.sub(r"[^a-z0-9]+", "-", TITLE.lower()).strip("-")
    MIDNAME = f"{SLUG}.mid"
OUT = ROOT / "tracks" / (SLUG + ("-lmms" if LMMS else ""))
LMMS_VOICES = {  # --lmms: the sound each stem gets (lmms_sounds ids); the flute stays on the Iowa samples
    "ep": "zynaddsubfx-rhodes-dx-rhodes-2", "marimba": "mallets-stk-physical-models-marimba",
    "glock": "zynaddsubfx-laba170bank-pianobell","vibes": "mallets-stk-physical-models-vibraphone",
    "steel": "zynaddsubfx-olivers-100-steel-drums", "kalimba": "zynaddsubfx-plucked-plucked-1",
    "choir": "zynaddsubfx-choirandvoice-ahh-choir-1", "strings": "zynaddsubfx-collection-slow-strings",
    "pad": "zynaddsubfx-pads-soft-pad", "bass": "zynaddsubfx-bass-bass-3-analog",
    "lead": "lmms-tripleoscillator-square",
}
LMMS_HALL = 0.12
LMMS_LOWPASS = {"marimba": 4500}   # the STK marimba rings at ~8.8 kHz on every hit
# (the STK bars - uniform/tuned bar, glass - don't fit the glock's register: their pitch doesn't read as the notes)

SR = 44100
PPQ = 480
TARGET_LUFS = -11.0
rng = np.random.default_rng(97 if SEED is None else SEED)    # the playing: timing and velocity

# the song's shape: section lengths in bars, the key (semitones from E), the lift into the last chorus
if SEED is None:
    PRE_LEN, V2_LEN, KEY, LIFT, SW = 8, 8, 0, 1, 0.03
else:
    PRE_LEN, V2_LEN = pick([(8, 8), (8, 8), (4, 8), (4, 16), (8, 16)])
    LIFT = pick([1, 1, 2])
    KEY = pick([-4, -3, -2, -1, 1, 2, 3, 4, 5])
    SW = pick([0.0, 0.02, 0.03, 0.045])
LENS = [("intro", 8), ("verse", 16), ("pre", PRE_LEN), ("chorus", 16), ("float", 8), ("verse2", V2_LEN),
        ("chorus2", 16), ("outro", 6)]
BARS = sum(n for _s, n in LENS)
BPM = 120 if SEED is None else int(np.clip(round(BARS * 240 / (172 + gen.uniform(-4, 4))), 112, 128))
SPB = 60.0 / BPM
LENGTH_S = BARS * 4 * SPB                      # 172.0 for Skyport
N = int(round(LENGTH_S * SR))
# SW: beats the odd 16ths sit late

SECTIONS, _a = [], 1
for _s, _n in LENS:
    SECTIONS.append((_s, _a, _a + _n - 1))
    _a += _n
VS, PS, CS1, FS, V2S, CS2, OS = (a for _s, a, _b in SECTIONS[1:])   # the section starts (Skyport: 9 25 33 49 57 65 81)
END = OS + 4                                   # the last chord (85)
LIFT_BAR = CS2 + 7                             # the key lift (72)


def section(bar: int) -> str:
    return next(s for s, a, b in SECTIONS if a <= bar <= b)


def shift(bar: int) -> int:
    """the key: E major (moved by KEY), up LIFT semitones from the last chorus's I7 (the truck-driver lift)"""
    return KEY + (LIFT if bar >= LIFT_BAR else 0)


def B(bar: int, pos: float = 0.0) -> float:
    """bar (1-based) and beat -> beats from the top"""
    return 4 * (bar - 1) + pos


def sec_t(bar: float) -> float:
    return B(bar) * SPB if isinstance(bar, int) else 4 * (bar - 1) * SPB


# ------------------------------------------------------------------ harmony
# everything is written in E major and moved to the song's key by shift()
# name: (root pc, chord tone pcs, mid voicing)
CH = {
    "Emaj9":  (4, {4, 8, 11, 3, 6}, (56, 59, 63, 66)),
    "G#m7":   (8, {8, 11, 3, 6}, (59, 63, 66, 68)),
    "C#m9":   (1, {1, 4, 8, 11, 3}, (52, 56, 59, 63)),
    "B6/9":   (11, {11, 3, 6, 8, 1}, (56, 61, 63, 66)),
    "Amaj9":  (9, {9, 1, 4, 8, 11}, (56, 59, 61, 64)),
    "F#m9":   (6, {6, 9, 1, 4, 8}, (56, 57, 61, 64)),
    "B7sus4": (11, {11, 4, 6, 9}, (57, 59, 64, 66)),
    "B7":     (11, {11, 3, 6, 9}, (57, 59, 63, 66)),
    "Amaj7":  (9, {9, 1, 4, 8}, (57, 61, 64, 68)),
    "B6":     (11, {11, 3, 6, 8}, (56, 59, 63, 66)),
    "C#m7":   (1, {1, 4, 8, 11}, (56, 59, 61, 64)),
    "E7":     (4, {4, 8, 11, 2}, (56, 59, 62, 64)),
    "E6/9":   (4, {4, 8, 1, 6}, (56, 61, 64, 66)),
}


def auto_voicing(root: int, pcs: set[int]) -> tuple[int, ...]:
    """four notes between G3 and F#4: the root goes first, then the fifth, when there are more than four tones"""
    keep = set(pcs)
    for drop in (root, (root + 7) % 12):
        if len(keep) > 4 and drop in keep:
            keep.discard(drop)
    return tuple(sorted(55 + (pc - 55) % 12 for pc in keep))


for _name, (_r, _pcs) in {  # the colours the seeded songs add
        "Emaj7": (4, {4, 8, 11, 3}), "Eadd9": (4, {4, 8, 11, 6}), "E9": (4, {4, 8, 11, 2, 6}),
        "F#m7": (6, {6, 9, 1, 4}), "F#m11": (6, {6, 9, 1, 4, 11}), "A6/9": (9, {9, 1, 4, 6, 11}),
        "Badd9": (11, {11, 3, 6, 1}), "C#m11": (1, {1, 4, 8, 11, 6})}.items():
    CH[_name] = (_r, _pcs, auto_voicing(_r, _pcs))
E_MAJOR = {4, 6, 8, 9, 11, 1, 3}
COLOURS = {"I": ["Emaj9", "Emaj7", "E6/9", "Eadd9"], "ii": ["F#m9", "F#m7", "F#m11"], "iii": ["G#m7"],
           "IV": ["Amaj9", "Amaj7", "A6/9"], "V": ["B6/9", "B6", "Badd9"], "vi": ["C#m9", "C#m7", "C#m11"],
           "I7": ["E7", "E9"], "Vsus": ["B7sus4"]}
# progressions by degree; every section ends on V7sus4, the chorus turns on I - I7 (the lift happens there)
VERSES = [["I", "iii", "vi", "V", "IV", "iii", "ii", "Vsus"], ["I", "V", "vi", "iii", "IV", "I", "ii", "Vsus"],
          ["I", "vi", "IV", "V", "I", "vi", "ii", "Vsus"], ["IV", "V", "iii", "vi", "ii", "V", "I", "Vsus"],
          ["I", "ii", "iii", "IV", "vi", "V", "ii", "Vsus"], ["vi", "IV", "I", "V", "vi", "IV", "ii", "Vsus"]]
PRES = {8: [["IV", "V", "iii", "vi", "ii", "iii", "IV", "Vsus"], ["ii", "iii", "IV", "V", "vi", "V", "IV", "Vsus"],
            ["vi", "V", "IV", "iii", "ii", "I", "IV", "Vsus"]],
        4: [["IV", "V", "vi", "Vsus"], ["ii", "iii", "IV", "Vsus"], ["IV", "iii", "ii", "Vsus"]]}
CHORUS_HEADS = [["IV", "V", "iii", "vi", "ii"], ["IV", "I", "V", "vi", "ii"], ["vi", "IV", "I", "V", "ii"],
                ["ii", "iii", "IV", "V", "vi"], ["IV", "V", "vi", "iii", "ii"], ["vi", "V", "IV", "iii", "ii"]]
INTROS = [["I", "IV", "ii", "Vsus"], ["I", "vi", "IV", "Vsus"], ["IV", "I", "ii", "Vsus"], ["I", "iii", "IV", "Vsus"]]
FLOATS = [["I", "vi", "IV", "V"], ["IV", "I", "ii", "V"], ["vi", "IV", "I", "V"], ["I", "iii", "IV", "V"]]


def colour() -> dict[str, str]:
    return {d: pick(c) for d, c in COLOURS.items()}


if SEED is None:
    INTRO = ["Emaj9", "Amaj9", "F#m9", "B7sus4"]
    VERSE = ["Emaj9", "G#m7", "C#m9", "B6/9", "Amaj9", "G#m7", "F#m9", "B7sus4"]     # the Aqua Runner changes
    PRE = ["Amaj9", "B6/9", "G#m7", "C#m9", "F#m9", "G#m7", "Amaj9", "B7sus4"]
    CHORUS = ["Amaj7", "B6", "G#m7", "C#m7", "F#m9", "B7sus4", "Emaj9", "E7",
              "Amaj7", "B6", "G#m7", "C#m7", "F#m9", "B7sus4", "E6/9", "B7sus4"]
    FLOAT = [(0, "Emaj9"), (2, "C#m9"), (4, "Amaj9"), (6, "B6/9"), (7, "B7sus4")]
    VERSE2 = [(0, "Emaj9"), (2, "G#m7"), (4, "C#m9"), (6, "B6/9"), (7, "B7sus4")]
    OUTRO = [(0, "Amaj9"), (1, "B6/9"), (2, "G#m7"), (3, "C#m9"), (4, "Emaj9")]
else:
    INTRO = [colour()[d] for d in pick(INTROS)]
    VERSE = [colour()[d] for d in pick(VERSES)]
    PRE = [colour()[d] for d in pick(PRES[PRE_LEN])]
    _c, _head = colour(), pick(CHORUS_HEADS)
    _i2 = pick([n for n in COLOURS["I"] if n != _c["I"]])
    CHORUS = [_c[d] for d in _head] + ["B7sus4", _c["I"], _c["I7"]] + [_c[d] for d in _head] + ["B7sus4", _i2, "B7sus4"]
    _f = colour()
    FLOAT = [(2 * i, _f[d]) for i, d in enumerate(pick(FLOATS))] + [(7, "B7sus4")]
    VERSE2 = [(2 * i, c) for i, c in enumerate(VERSE[:4])] + [(7, "B7sus4")] if V2_LEN == 8 else \
             [(2 * i, c) for i, c in enumerate(VERSE)]
    OUTRO = [(i, c) for i, c in enumerate(CHORUS[:4])] + [(4, pick(COLOURS["I"]))]

CHORDS: list[tuple[float, str]] = []


def put(bar: int, name: str, beat: float = 0.0) -> None:
    CHORDS.append((B(bar, beat), name))


for i, c in enumerate(INTRO):
    put(1 + 2 * i, c)
for i, c in enumerate(VERSE):
    put(VS + 2 * i, c)
for i, c in enumerate(PRE):
    put(PS + i, c)
put(CS1 - 1, "B7", 2)
for start in (CS1, CS2):
    for i, c in enumerate(CHORUS):
        put(start + i, c)
    put(start + 5, "B7", 2)
for start, part in ((FS, FLOAT), (V2S, VERSE2), (OS, OUTRO)):
    for off, c in part:
        put(start + off, c)
CHORDS.sort()
CH_START = np.array([b for b, _ in CHORDS])


def chord_at(beat: float) -> tuple[str, int]:
    """(chord name, key shift) sounding at a beat"""
    i = int(np.searchsorted(CH_START, beat + 1e-6, side="right")) - 1
    b0, name = CHORDS[max(i, 0)]
    return name, shift(int(b0 // 4) + 1)


def voicing(beat: float, up: int = 0) -> list[int]:
    name, k = chord_at(beat)
    return [p + k + up for p in CH[name][2]]


def tones(beat: float, lo: int, hi: int) -> list[int]:
    name, k = chord_at(beat)
    pcs = {(p + k) % 12 for p in CH[name][1]}
    return [m for m in range(lo, hi + 1) if m % 12 in pcs]


def bass_root(beat: float) -> int:
    name, k = chord_at(beat)
    return 36 + (CH[name][0] + k - 36) % 12


KEYS = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
FLATS = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
SHARPS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def key_name(k: int) -> str:
    return KEYS[(4 + k) % 12] + " major"


def real_name(name: str, k: int) -> str:
    """a chord's name in the song's key (CH names are in E)"""
    root = name[:2] if name[1:2] == "#" else name[:1]
    flat = KEYS[(4 + k) % 12] in ("F", "Bb", "Eb", "Ab", "Db")
    return (FLATS if flat else SHARPS)[(CH[name][0] + k) % 12] + name[len(root):]


# ------------------------------------------------------------------ notes
STEMS = {  # name: (program, channel, reverb send)
    "ep":      (5, 0, 40),      # DX tine electric piano
    "marimba": (12, 1, 34),
    "glock":   (9, 2, 60),
    "vibes":   (11, 3, 62),
    "steel":   (114, 4, 48),
    "kalimba": (108, 5, 64),
    "choir":   (52, 6, 96),
    "strings": (50, 7, 84),
    "pad":     (89, 8, 100),
    "bass":    (38, 10, 6),
    "lead":    (80, 11, 50),
    "flute":   (73, 12, 60),
}
LEAD_INST, LEAD_UP = "flute", 0                 # the Iowa instrument that plays the flute stem, and its octave
KIT_FILES = {"kick": "tr909/tr909_kick.wav", "clap": "tr808/handclap.wav", "snare": "tr909/snare.wav",
             "hat": "tr909/hat-c.wav", "open": "tr909/hat-o.wav", "shaker": "latin/shaker_1.wav",
             "bongo_h": "latin/bongo_h.wav", "bongo_l": "latin/bongo_l.wav", "rim": "tr808/rimshot.wav",
             "tamb": "latin/tamb_shk.wav", "clave": "tr808/clave.wav", "tri": "latin/triangle.wav"}
if SEED is not None:
    for _stem, _progs in {"ep": [5, 4], "glock": [9, 10, 8], "choir": [52, 53, 54], "strings": [50, 49],
                          "pad": [89, 88, 94], "bass": [38, 39], "lead": [80, 82]}.items():
        STEMS[_stem] = (pick(_progs),) + STEMS[_stem][1:]
    if gen.random() < 0.4:                      # alto sax an octave down (its samples stop at G#5)
        LEAD_INST, LEAD_UP = "alto", -12
        STEMS["flute"] = (65,) + STEMS["flute"][1:]
    for _stem, _ids in {"glock": ["zynaddsubfx-laba170bank-pianobell", "zynaddsubfx-the-mysterious-bank-2-musicbox"],
                        "choir": ["zynaddsubfx-choirandvoice-ahh-choir-1", "zynaddsubfx-choirandvoice-voice-ooh"],
                        "strings": ["zynaddsubfx-collection-slow-strings", "zynaddsubfx-collection-full-strings"]}.items():
        LMMS_VOICES[_stem] = pick(_ids)
    KIT_FILES.update(kick=pick(["tr909/tr909_kick.wav", "tr909/kick_2.wav"]),
                     clap=pick(["tr808/handclap.wav", "tr909/clap.wav", "r_n_b/popclap.wav"]),
                     hat=pick(["tr909/hat-c.wav", "tr808/hat_c.wav"]),
                     shaker=pick(["latin/shaker_1.wav", "latin/shaker_2.wav", "latin/maracas.wav"]),
                     bongo_h=pick(["latin/bongo_h.wav", "cr8000/conga_m.wav"]),
                     bongo_l=pick(["latin/bongo_l.wav", "cr8000/conga_l.wav"]))
NOTES: dict[str, list[tuple[float, float, int, int]]] = {k: [] for k in STEMS}
CTRL: dict[str, list[tuple[float, bytes]]] = {k: [] for k in STEMS}
MELODY: list[tuple[float, float, int]] = []    # (beat, dur, midi) of every lead line, for the fit check


def sw(beat: float) -> float:
    return beat + SW if abs(beat % 0.5 - 0.25) < 1e-6 else beat


def note(stem: str, beat: float, dur: float, pitch: int, vel: int, jitter: float = 0.006) -> None:
    s = max(sw(beat) + rng.normal(0, jitter), 0.0)
    v = int(np.clip(vel + rng.normal(0, 4), 1, 127))
    NOTES[stem].append((s, max(dur - 0.03, 0.06), pitch, v))


def cc(stem: str, beat: float, num: int, val: int) -> None:
    CTRL[stem].append((max(beat, 0.0), bytes([0xB0, num, int(np.clip(val, 0, 127))])))


def line(stem: str, bar: int, phrase, vel: int, up: int = 0, lead: bool = False) -> None:
    """phrase = [(bar offset, beat, dur, midi in E)], transposed with the key of the bar it starts in"""
    if stem == "flute":
        up += LEAD_UP
    for off, pos, dur, m in phrase:
        bb = bar + off
        p = m + shift(bb) + up
        note(stem, B(bb, pos), dur, p, vel + (6 if pos == 0 else 0))
        if lead:
            MELODY.append((B(bb, pos), dur, p - up))


def bars_of(phrase_bars: list[list[tuple[float, float, int]]]):
    return [(i, pos, dur, m) for i, bar in enumerate(phrase_bars) for pos, dur, m in bar]


# the Aqua Runner hook, from the loop: (16th step from its first bar, steps, midi)
HOOK = [(0, 6, 83), (6, 2, 85), (8, 8, 88), (16, 6, 85), (22, 2, 83), (24, 8, 80), (32, 6, 83), (38, 2, 80),
        (40, 8, 78), (48, 4, 80), (52, 4, 83), (56, 8, 78), (64, 20, 85)]
HOOK_P = [(s // 16, (s % 16) / 4, n / 4, m) for s, n, m in HOOK]

CHORUS_MEL = bars_of([
    [(0, 1.5, 85), (1.5, .5, 83), (2, 1, 85), (3, 1, 88)],                       # Amaj7
    [(0, 1.5, 87), (1.5, .5, 85), (2, 2, 83)],                                   # B6
    [(0, 1, 80), (1, .5, 83), (1.5, 1, 87), (2.5, .5, 85), (3, 1, 83)],          # G#m7
    [(0, 3, 80), (3, .5, 83), (3.5, .5, 85)],                                    # C#m7
    [(0, 1.5, 88), (1.5, .5, 85), (2, 1, 81), (3, 1, 80)],                       # F#m9
    [(0, 1.5, 78), (1.5, .5, 80), (2, 1, 81), (3, .5, 83), (3.5, .5, 85)],       # B7sus4 B7
    [(0, 2, 88), (2, .5, 87), (2.5, .5, 85), (3, 1, 83)],                        # Emaj9
    [(0, 1, 80), (1, 1, 83), (2, 1, 86), (3, 1, 85)],                            # E7
    [(0, 1.5, 85), (1.5, .5, 83), (2, 1, 85), (3, 1, 88)],
    [(0, 1.5, 87), (1.5, .5, 85), (2, 2, 83)],
    [(0, 1, 80), (1, .5, 83), (1.5, 1, 87), (2.5, .5, 85), (3, 1, 83)],
    [(0, 3, 80), (3, .5, 83), (3.5, .5, 85)],
    [(0, 1.5, 88), (1.5, .5, 85), (2, 1, 81), (3, 1, 80)],
    [(0, 2, 85), (2, 2, 83)],                                                    # B7sus4
    [(0, 4, 88)],                                                                # E6/9
    [(2, .5, 80), (2.5, .5, 83), (3, 1, 85)],                                    # B7sus4, pickup
])
STEEL_MEL = bars_of([  # verse 2, over Emaj9 | G#m7 | C#m9 | B6/9 B7sus4
    [(0, .75, 83), (.75, .75, 80), (1.5, .5, 78), (2, 2, 80)],
    [(0, .5, 76), (.5, .5, 78), (1, .5, 80), (1.5, .5, 83), (2, 1.5, 87), (3.5, .5, 85)],
    [(0, 1.5, 83), (1.5, .5, 80), (2, 1, 78), (3, 1, 75)],
    [(0, 2, 78), (2, .5, 80), (2.5, .5, 83), (3, 1, 85)],
    [(0, 1.5, 87), (1.5, .5, 85), (2, 1, 83), (3, 1, 80)],
    [(0, 2, 76), (2, .5, 78), (2.5, .5, 80), (3, 1, 83)],
    [(0, 1.5, 85), (1.5, .5, 83), (2, 1, 80), (3, .5, 78), (3.5, .5, 80)],
    [(0, 3, 81), (3, .5, 83), (3.5, .5, 85)],
])
VIBES_ANS = [(1, 0, .5, 0), (1, .5, .5, 1), (1, 1, 1.5, 2)]                      # three rising chord tones
VIBES_LINE = [(0, 0, .5, 76), (0, .5, .5, 78), (0, 1, 1, 81), (0, 2.5, .5, 83), (0, 3, 1, 85),
              (1, 0, 2, 88), (1, 2.5, .5, 83), (1, 3, 1, 85)]                    # into the pre
FLOAT_MEL = [(0, 0, 7, 88), (2, 0, 7, 87), (4, 0, 7, 85), (6, 0, 3.5, 83), (7, 0, 2, 81), (7, 2, 1, 83),
             (7, 3, 1, 85)]
OUTRO_END = 88                                  # the outro's last flute note, on the tonic chord
SKYPORT_TUNE = ([m for *_x, m in HOOK_P], [m for *_x, m in CHORUS_MEL])
# the patterns: marimba riff (chord-tone index, beat), bass (beat, length, interval), EP comp (beat, length, vel),
# kalimba arpeggio (chord-tone index per 8th)
MARIMBA = ([0, 2, 1, 3, 2, 4, 3, 1], [0, .75, 1.5, 2, 2.75, 3.25, 3.5, 3.75])
BASS_VER = [(0, .75, 0), (.75, .25, 12), (1.5, .5, 0), (2, .5, 12), (2.75, .5, 0), (3.5, .5, 7)]
BASS_CHO = [(0, .5, 0), (.5, .25, 12), (1, .5, 0), (1.5, .5, 12), (2, .5, 0), (2.5, .25, 12),
            (3, .5, 0), (3.5, .5, 12)]
EP_COMP = [(0, .75, 78), (1.5, .25, 62), (2.75, .5, 70), (3.5, .25, 58)]
KALIMBA = [0, 2, 4, 3, 1, 3, 5, 2]

# ------------------------------------------------------------------ the seeded tunes
CELLS = [  # one bar of rhythm, (beat, length): Skyport's own, and a few more like them
    [(0, 1.5), (1.5, .5), (2, 1), (3, 1)], [(0, 1.5), (1.5, .5), (2, 2)], [(0, 1), (1, .5), (1.5, 1), (2.5, .5), (3, 1)],
    [(0, 1.5), (1.5, .5), (2, 1), (3, .5), (3.5, .5)], [(0, 2), (2, .5), (2.5, .5), (3, 1)],
    [(0, 1), (1, 1), (2, 1), (3, 1)], [(0, .75), (.75, .75), (1.5, .5), (2, 2)],
    [(0, .5), (.5, .5), (1, .5), (1.5, .5), (2, 1.5), (3.5, .5)], [(.5, .5), (1, 1), (2, .5), (2.5, 1.5)],
    [(0, .75), (.75, .75), (1.5, 1), (2.5, .5), (3, 1)], [(0, .5), (.5, 1), (1.5, .5), (2, 1), (3, 1)],
]
LONG_CELLS = [[(0, 3), (3, .5), (3.5, .5)], [(0, 2), (2, 2)], [(0, 2.5), (2.5, .5), (3, 1)], [(0, 1.5), (1.5, .5), (2, 2)]]


def nearest(cands: list[int], x: float, avoid: int | None = None) -> int:
    pool = [c for c in cands if c != avoid] or cands
    return min(pool, key=lambda c: (abs(c - x), c))


R = -KEY                                       # the tunes sit where Skyport's do, whatever the key


def compose(bar0: int, cells, lo: int, hi: int, arc, prev: int | None = None):
    """a tune over bars bar0.. (in E): a rhythm cell a bar; downbeats, half bars and notes of a beat or more land on
    chord tones (moving by a skip more often than a step, seldom repeating), the rest walk the scale toward the
    next one; arc(t) is where the line wants to be t bars in"""
    lo, hi = lo + R, hi + R
    out = []
    sc = [m for m in range(lo, hi + 1) if m % 12 in E_MAJOR]
    for i, cell in enumerate(cells):
        for pos, dur in cell:
            name = chord_at(B(bar0 + i, pos))[0]
            ct = [m for m in range(lo, hi + 1) if m % 12 in CH[name][1]]
            want = arc(i + pos / 4) + R
            if prev is None:
                p = nearest(ct, want)
            elif dur >= 1 or pos in (0, 2):
                close = [c for c in ct if 0 < abs(c - prev) <= 7] or ct
                w = np.array([np.exp(-abs(c - want) / 2.5) * (1.6 if 3 <= abs(c - prev) <= 5 else 1) for c in close])
                p = close[int(gen.choice(len(close), p=w / w.sum()))]
                if prev in ct and gen.random() < 0.08:
                    p = prev
            else:
                j = sc.index(nearest(sc, prev))
                d = 1 if want > prev + 1 else -1 if want < prev - 1 else int(gen.choice([-1, 1]))
                if gen.random() < 0.15:
                    d = -d
                p = sc[int(np.clip(j + d * (2 if gen.random() < 0.25 else 1), 0, len(sc) - 1))]
            out.append((i, pos, dur, p))
            prev = p
    return out


def sequence(notes, bar0: int, bars: int, steps: int, lo: int, hi: int):
    """notes moved `bars` later and `steps` scale steps, the long and strong ones snapped back onto their chords"""
    lo, hi = lo + R, hi + R
    sc = [m for m in range(lo - 12, hi + 13) if m % 12 in E_MAJOR]
    out = []
    for off, pos, dur, m in notes:
        p = sc[int(np.clip(sc.index(nearest(sc, m)) + steps, 0, len(sc) - 1))]
        if dur >= 1 or pos in (0, 2):
            name = chord_at(B(bar0 + off + bars, pos))[0]
            p = nearest([c for c in range(lo, hi + 1) if c % 12 in CH[name][1]], p)
        out.append((off + bars, pos, dur, int(np.clip(p, lo, hi))))
    return out


def arc_of(lo: float, hi: float, bars: float, shape: str):
    """a contour over `bars`: rise, fall, an arch, or two arches (the second higher)"""
    pts = {"rise": [lo, (lo + hi) / 2, hi], "fall": [hi, (lo + hi) / 2, lo], "arch": [lo + 2, hi, lo],
           "twice": [lo + 2, hi - 2, lo, hi, lo + 1]}[shape]
    pts = [x + gen.normal(0, 1) for x in pts]
    return lambda t: float(np.interp(t, np.linspace(0, bars, len(pts)), pts))


def tunes() -> None:
    """the seed's hook, chorus, steel pan line, float melody and vibes run"""
    global HOOK_P, CHORUS_MEL, STEEL_MEL, VIBES_ANS, VIBES_LINE, FLOAT_MEL, OUTRO_END
    # hook: a two-bar phrase over the second half of the verse, sequenced twice, the last one held
    a, b = pick(CELLS), pick(CELLS + LONG_CELLS)
    ph1 = compose(VS + 8, [a, b], 76, 88, arc_of(79, 87, 2, pick(["rise", "arch", "fall"])))
    ph2 = sequence(ph1, VS + 8, 2, pick([-2, -1, 1, 2]), 76, 88)
    ph3 = sequence(ph1[:len([n for n in ph1 if n[0] == 0])], VS + 8, 4, pick([-1, 1, 0]), 76, 88)
    last = ph3[-1][3]
    end = nearest([m for m in range(76 + R, 89 + R) if m % 12 in CH[chord_at(B(VS + 13))[0]][1]], last + gen.normal(0, 2),
                  avoid=last)
    HOOK_P = ph1 + ph2 + ph3 + [(5, 0, 3.5, end)]
    # chorus: eight bars (the bar-0 rhythm comes back in bar 2), its first five again, a cadence and a pickup
    r = [pick(CELLS) for _ in range(8)]
    if gen.random() < 0.7:
        r[2] = r[0]
    if gen.random() < 0.4:
        r[4] = r[0]
    r[6] = pick(LONG_CELLS)
    first = compose(CS1, r, 76, 89, arc_of(78, 88, 8, pick(["twice", "arch"])))
    head = [n for n in first if n[0] < 5]
    cad = compose(CS1 + 13, [[(0, 2), (2, 2)], [(0, 4)]], 76, 89, lambda t: 86 - 3 * t / 2, prev=first[-1][3])
    pickup = compose(CS1 + 15, [[(2, .5), (2.5, .5), (3, 1)]], 76, 89, lambda t: head[0][3] - R, prev=cad[-1][3])
    CHORUS_MEL = first + [(o + 8, p, d, m) for o, p, d, m in head] + \
                 [(o + 13, p, d, m) for o, p, d, m in cad] + [(o + 15, p, d, m) for o, p, d, m in pickup]
    # verse 2: the steel pan's own tune
    rs = [pick(CELLS) for _ in range(8)]
    rs[4] = rs[0]
    rs[7] = [(0, 3), (3, .5), (3.5, .5)]
    STEEL_MEL = compose(V2S, rs, 75, 88, arc_of(77, 86, 8, pick(["twice", "arch", "fall"])))
    # float: long notes stepping down the chords, then a turn up into verse 2
    FLOAT_MEL, prev = [], None
    for off, pos, dur in [(0, 0, 7), (2, 0, 7), (4, 0, 7), (6, 0, 3.5), (7, 0, 2), (7, 2, 1), (7, 3, 1)]:
        ct = [m for m in range(76 + R, 90 + R) if m % 12 in CH[chord_at(B(FS + off, pos))[0]][1]]
        if prev is None:
            p = nearest(ct, pick([85, 87, 88]) + R)
        elif (off, pos) == (7, 0) or off < 7:
            p = max([c for c in ct if c < prev] or ct[:1])
        else:
            p = min([c for c in ct if c > prev] or ct[-1:])
        FLOAT_MEL.append((off, pos, dur, p))
        prev = p
    VIBES_ANS = pick([VIBES_ANS, [(1, 0, .5, 2), (1, .5, .5, 1), (1, 1, 1.5, 0)],
                      [(0, 3, .5, 0), (0, 3.5, .5, 1), (1, 0, 2, 2)]])
    VIBES_LINE = compose(VS + 14, [[(0, .5), (.5, .5), (1, 1), (2.5, .5), (3, 1)], [(0, 2), (2.5, .5), (3, 1)]],
                         74, 90, lambda t: 76 + 6 * t)
    OUTRO_END = nearest([m for m in range(80 + R, 90 + R) if m % 12 in CH[OUTRO[-1][1]][1]], head[-1][3])


if SEED is not None:
    tunes()
    MARIMBA = pick([MARIMBA, ([0, 1, 2, 1, 3, 2, 4, 2], [0, .5, .75, 1.5, 2, 2.5, 2.75, 3.5]),
                    ([2, 0, 3, 1, 4, 2, 3, 0], [0, .75, 1.5, 2.25, 2.5, 3, 3.25, 3.75]),
                    ([0, 2, 4, 2, 1, 3, 5, 3], [0, .25, .75, 1.5, 2, 2.75, 3, 3.5])])
    BASS_VER = pick([BASS_VER, [(0, .5, 0), (.75, .25, 0), (1.5, .5, 12), (2, .75, 0), (2.75, .25, 7), (3, .5, 0),
                                (3.5, .5, 12)],
                     [(0, 1, 0), (1.5, .5, 7), (2, .5, 12), (2.5, .5, 0), (3.25, .25, 0), (3.5, .5, 12)]])
    BASS_CHO = pick([BASS_CHO, [(0, .25, 0), (.5, .5, 0), (1.5, .5, 12), (2, .25, 0), (2.5, .5, 0), (3, .25, 7),
                                (3.5, .5, 12)]])
    EP_COMP = pick([EP_COMP, [(.5, .25, 72), (1.5, .25, 64), (2.5, .25, 72), (3.5, .25, 62)],
                    [(0, .5, 76), (.75, .25, 60), (1.5, .5, 68), (2.5, .25, 62), (3, .5, 66)]])
    KALIMBA = pick([KALIMBA, [0, 1, 2, 4, 3, 2, 5, 1], [4, 2, 0, 2, 3, 1, 5, 3]])


def write_keys() -> None:
    for bar in range(1, BARS + 1):
        s = section(bar)
        b0 = B(bar)
        if s in ("intro", "float") or bar >= END:                  # held chords, soft
            if bar % 2 == 1 or bar in (FS + 7, END):
                ln = 8 if bar not in (FS + 6, FS + 7) and bar < END else 4 + 4 * (bar == END)
                for p in voicing(b0):
                    note("ep", b0, ln, p, 52)
            continue
        if bar in (OS + 2, OS + 3):
            pat = [(0, 1.5, 70), (2, 1.5, 60)]
        elif s == "pre":
            pat = [(0, .5, 74), (1, .5, 58), (2, .5, 70), (3, .5, 58)] if bar < CS1 - 2 else \
                  [(q / 2, .25, 56 + 3 * q) for q in range(8)]
        else:                                                      # the off-beat house comp
            pat = EP_COMP
        for pos, ln, v in pat:
            for p in voicing(b0 + pos):
                note("ep", b0 + pos, ln, p, v)


def write_marimba() -> None:
    idx, pos = MARIMBA
    for bar in range(1, BARS + 1):
        s = section(bar)
        if s not in ("verse", "pre", "chorus", "chorus2", "outro") and not (5 <= bar <= 8):
            continue
        if bar >= END:
            continue
        b0 = B(bar)
        if s in ("chorus", "chorus2"):
            pp = [.5, 1.5, 2.5, 3.5]                               # off-beat pairs under the hook
            for q in pp:
                t = tones(b0 + q, 71, 84)
                for m in t[-2:]:
                    note("marimba", b0 + q, .25, m, 62)
            continue
        if s == "pre":
            for q in range(8):
                t = tones(b0 + q / 2, 72, 88)
                note("marimba", b0 + q / 2, .5, t[(q + bar) % len(t)], 70 + 3 * (bar - PS) * 8 // PRE_LEN)
            continue
        t = tones(b0, 71, 88)
        vel = 58 if bar <= 8 else 76
        for k, (q, i) in enumerate(zip(pos, idx)):
            if bar % 2 == 0 and k == 7:
                i = 5
            note("marimba", b0 + q, .3, t[i % len(t)], vel + (10 if q == int(q) else 0))


def write_bass() -> None:
    for bar in range(1, BARS + 1):
        s = section(bar)
        b0 = B(bar)
        if s == "intro" or bar >= END or (s == "float" and bar < FS + 4):
            if bar == END:
                note("bass", b0, 8, bass_root(b0), 80)
            continue
        if s == "float":
            if bar in (FS + 4, FS + 6):
                note("bass", b0, 7.5, bass_root(b0), 76)
            continue
        if s == "pre" and bar < CS1 - 2:
            pat = [(0, 1.5, 0), (2, 1.5, 0), (3.5, .5, 12)]
        else:
            pat = BASS_CHO if s in ("chorus", "chorus2") or bar in (CS1 - 2, CS1 - 1) else BASS_VER
        for pos, ln, iv in pat:
            r = bass_root(b0 + pos)
            note("bass", b0 + pos, ln, r + iv, 96 if pos == 0 else 82)


def write_leads() -> None:
    # verse: vibes answer the marimba, then the Aqua Runner hook on flute (doubled by glock an octave up)
    for bar in (VS, VS + 2, VS + 4, VS + 6):
        t = tones(B(bar + 1), 76, 92)
        line("vibes", bar, [(o, p, d, t[1 + i]) for o, p, d, i in VIBES_ANS], 70)
    line("flute", VS + 8, HOOK_P, 84, lead=True)
    line("glock", VS + 8, HOOK_P, 46, up=12)
    line("vibes", VS + 14, VIBES_LINE, 72)
    # pre: the strings climb under a swelling CC11
    last = CS1 - 1
    for bar in range(PS, CS1):
        b0 = B(bar)
        for p in voicing(b0, 12):
            note("strings", b0, 4 if bar != last else 2, p, 70)
        if bar == last:
            for p in voicing(B(last, 2), 12):
                note("strings", B(last, 2), 2, p, 76)
    for k in range(4 * PRE_LEN + 1):
        cc("strings", B(PS) + k, 11, 50 + int(77 * k / (4 * PRE_LEN)))
    cc("strings", B(CS1), 11, 96)
    # choruses
    for start in (CS1, CS2):
        line("flute", start, CHORUS_MEL, 92, lead=True)
        line("lead", start, CHORUS_MEL, 60)
        line("glock", start, CHORUS_MEL, 56, up=12)
        for bar in range(start, start + 16):
            b0 = B(bar)
            for q in (.5, 1.5, 2.5, 3.5):
                for p in voicing(b0 + q, 24)[-2:]:
                    note("steel", b0 + q, .25, p, 58)
            if bar % 2 == 1 or bar == start + 5:
                for p in voicing(b0, 12):
                    note("choir", b0, 8 if bar != start + 5 else 4, p, 64)
            if bar == start + 5:
                for p in voicing(B(bar, 2), 12):
                    note("choir", B(bar, 2), 2, p, 64)
            for p in voicing(b0, 12)[1:]:
                note("strings", b0, 4, p, 56)
    # float: kalimba arpeggios, long flute notes, choir
    for bar in range(FS, FS + 8):
        b0 = B(bar)
        t = tones(b0, 76, 91)
        for q in range(8):
            if q in (3, 7) and bar % 2 == 0:
                continue
            note("kalimba", b0 + q / 2 + (.25 if q == 5 else 0), .5, t[KALIMBA[q] % len(t)],
                 70 if q % 4 == 0 else 56)
        if bar % 2 == 1:
            for p in voicing(b0, 12):
                note("choir", b0, 8 if bar < FS + 6 else 4, p, 56)
        if bar == FS + 7:
            for p in voicing(b0, 12):
                note("choir", b0, 4, p, 60)
    line("flute", FS, FLOAT_MEL, 70, lead=True)
    # verse 2: steel pan takes the tune, kalimba sprinkles the gaps (a long verse 2 brings the hook back after it)
    line("steel", V2S, STEEL_MEL, 84, lead=True)
    line("kalimba", V2S, STEEL_MEL, 46, up=12)
    if V2_LEN == 16:
        line("flute", V2S + 8, HOOK_P, 80, lead=True)
        line("glock", V2S + 8, HOOK_P, 44, up=12)
    # outro: the first chorus phrase on flute, landing on the tonic (in the lifted key by now)
    head = [n for n in CHORUS_MEL if n[0] < 4]
    line("flute", OS, head + [(4, 0, 7.5, OUTRO_END)], 84, lead=True)
    line("glock", OS, head + [(4, 0, 4, OUTRO_END)], 48, up=12)
    for bar in range(OS, BARS + 1):
        b0 = B(bar)
        if bar <= END:
            for p in voicing(b0, 12):
                note("choir", b0, 4 if bar < END else 8, p, 58)
        if bar >= OS + 2:
            t = tones(b0, 76, 91)
            for q in range(8):
                note("kalimba", b0 + q / 2, .5, t[KALIMBA[q] % len(t)], 56 - 4 * (bar - OS - 2))
    # the pad under everything except the choruses, which have the choir
    for bar in range(1, END + 1, 2):
        if section(bar) in ("chorus", "chorus2"):
            continue
        b0 = B(bar)
        for p in voicing(b0):
            note("pad", b0, 8, p, 60)

# ------------------------------------------------------------------ midi + fluidsynth
def vlq(n: int) -> bytes:
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


def chunk(ev: list[tuple[int, int, bytes]]) -> bytes:
    ev.sort(key=lambda e: (e[0], e[1]))
    body, last = b"", 0
    for tick, _o, msg in ev:
        body += vlq(tick - last) + msg
        last = tick
    body += vlq(0) + b"\xff\x2f\x00"
    return b"MTrk" + struct.pack(">I", len(body)) + body


def tempo_track() -> bytes:
    return chunk([(0, 0, b"\xff\x51\x03" + int(60e6 / BPM).to_bytes(3, "big")),
                  (0, 0, bytes([0xFF, 0x58, 4, 4, 2, 24, 8]))])


def stem_track(name: str) -> bytes:
    prog, ch, rev = STEMS[name]
    ev = [(0, 0, bytes([0xFF, 0x03, len(name)]) + name.encode()),
          (0, 0, bytes([0xB0 | ch, 0, 0])), (0, 0, bytes([0xC0 | ch, prog])),
          (0, 0, bytes([0xB0 | ch, 7, 100])), (0, 0, bytes([0xB0 | ch, 91, rev])), (0, 0, bytes([0xB0 | ch, 93, 0]))]
    for beat, msg in CTRL[name]:
        ev.append((int(beat * PPQ), 0, bytes([msg[0] | ch]) + msg[1:]))
    for start, dur, p, vel in NOTES[name]:
        ev.append((int(start * PPQ), 2, bytes([0x90 | ch, p, vel])))
        ev.append((int((start + dur) * PPQ), 1, bytes([0x80 | ch, p, 0])))
    return chunk(ev)


def smf(tracks: list[bytes]) -> bytes:
    return b"MThd" + struct.pack(">IHHH", 6, 1, len(tracks), PPQ) + b"".join(tracks)


def render(name: str, tmp: Path) -> np.ndarray:
    mid, wav = tmp / f"{name}.mid", tmp / f"{name}.wav"
    mid.write_bytes(smf([tempo_track(), stem_track(name)]))
    subprocess.run(["fluidsynth", "-ni", "-q", "-a", "null", "-r", str(SR), "-g", "0.7",
                    "-o", "synth.reverb.active=1", "-o", "synth.reverb.room-size=0.8",
                    "-o", "synth.reverb.damp=0.3", "-o", "synth.reverb.width=1.0",
                    "-o", "synth.reverb.level=0.8", "-o", "synth.chorus.active=1",
                    "-F", str(wav), str(SF2), str(mid)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    x, sr = sf.read(wav, dtype="float32", always_2d=True)
    assert sr == SR
    out = np.zeros((N, 2), np.float32)
    n = min(N, len(x))
    out[:n] = x[:n, :2]
    if name == "flute":
        out = iowa_lead.sampled_stem(LEAD_INST, NOTES[name], CTRL[name], SPB, out, STEMS[name][2])
    return out


def expression(name: str) -> np.ndarray:
    """the stem's CC11 as a gain curve (GM expression: amplitude goes with (value/127)^2)"""
    pts = [(0.0, 1.0)] + [(b * SPB, (m[2] / 127) ** 2) for b, m in CTRL[name] if m[1] == 11]
    pts = sorted(pts)
    return env(pts + [(LENGTH_S, pts[-1][1])])


def render_lmms(names: list[str]) -> dict[str, np.ndarray]:
    """the stems in LMMS_VOICES, in one headless LMMS run; any LMMS can't play is left out (fluidsynth plays it)"""
    import lmms_sounds as LS
    eng = paths.bundled_engine("lmms")
    es = {n: LS.get(LMMS_VOICES[n]) for n in names}
    up = LS.tune(list(es.values()))
    parts = {n: (LS.voice(e), [(int(round(b * eng.TPB)), max(int(round(d * eng.TPB)), 1), p - 12 + up[e["id"]],
                                int(40 + 120 * v / 127)) for b, d, p, v in NOTES[n]]) for n, e in es.items()}
    try:
        out = eng.render_parts(parts, BPM, N, SR)
    except Exception as ex:
        print(f"LMMS failed, fluidsynth plays everything: {ex}", flush=True)
        return {}
    for n in list(out):
        if np.abs(out[n]).max() < 1e-4:
            print(f"LMMS left {n} silent, fluidsynth plays it", flush=True)
            del out[n]
            continue
        if CTRL[n]:
            out[n] = out[n] * expression(n)[:, None]
        if n in LMMS_LOWPASS:
            out[n] = filt(out[n], "lowpass", LMMS_LOWPASS[n], 4)
    return out


# ------------------------------------------------------------------ dsp
def db(x: float) -> float:
    return 10 ** (x / 20)


def filt(x, kind, f, order=2):
    return signal.sosfilt(signal.butter(order, f, kind, fs=SR, output="sos"), x, axis=0).astype(np.float32)


def sweep(x: np.ndarray, pts: list[tuple[float, float]], block: int = 512) -> np.ndarray:
    """a lowpass whose cutoff follows (seconds, Hz) points, blockwise with the filter state carried"""
    ts, fs = zip(*pts)
    out = np.empty_like(x)
    zi = np.zeros((1, 2, 2))
    for a in range(0, len(x), block):
        fc = float(np.interp(a / SR, ts, fs))
        if fc >= 19000:
            out[a:a + block] = x[a:a + block]
            zi[:] = 0
            continue
        sos = signal.butter(2, fc, "lowpass", fs=SR, output="sos")
        out[a:a + block], zi = signal.sosfilt(sos, x[a:a + block], axis=0, zi=zi)
    return out


def env(pts: list[tuple[float, float]]) -> np.ndarray:
    ts, vs = zip(*pts)
    return np.interp(np.arange(N) / SR, ts, vs).astype(np.float32)


def loud(x: np.ndarray) -> float:
    return pyln.Meter(SR).integrated_loudness(x)


def level(x: np.ndarray, lufs: float) -> np.ndarray:
    have = loud(x)
    return (x * db(lufs - have)).astype(np.float32) if np.isfinite(have) else x


def true_peak_db(x: np.ndarray) -> float:
    return 20 * np.log10(np.max(np.abs(signal.resample_poly(x, 4, 1, axis=0))) + 1e-12)


def pan(x: np.ndarray, p: float) -> np.ndarray:
    """mono -> stereo, p in -1..1"""
    return np.stack([x * np.sqrt((1 - p) / 2), x * np.sqrt((1 + p) / 2)], 1).astype(np.float32)


def reverb(x: np.ndarray, rt60: float, seed: int, lp: float = 7000) -> np.ndarray:
    r = np.random.default_rng(seed)
    n = int(rt60 * SR)
    t = np.arange(n) / SR
    ir = r.standard_normal((n, 2)) * np.exp(-6.9 * t / rt60)[:, None]
    ir[: int(0.012 * SR)] = 0
    ir = filt(ir, "lowpass", lp)
    ir /= np.sqrt(np.sum(ir ** 2, axis=0))
    return np.stack([signal.fftconvolve(x[:, c], ir[:, c])[:N] for c in range(2)], 1).astype(np.float32)


def echo(x: np.ndarray, beats: float, fb: float = 0.35, taps: int = 6) -> np.ndarray:
    d = int(beats * SPB * SR)
    out = np.zeros_like(x)
    for k in range(1, taps + 1):
        g = fb ** k
        sl = x[:N - d * k] * g
        if k % 2:
            sl = sl[:, ::-1]                                   # ping-pong
        out[d * k:] += sl
    return filt(filt(out, "highpass", 400), "lowpass", 6000)


def duck(times: list[float], depth_db: float, release: float = 0.16) -> np.ndarray:
    g = np.ones(N, np.float32)
    n = int(release * 3 * SR)
    shape = 1 - (1 - db(-depth_db)) * np.exp(-np.arange(n) / (release * SR))
    for t in times:
        a = int(t * SR)
        m = min(n, N - a)
        if m > 0:
            g[a:a + m] = np.minimum(g[a:a + m], shape[:m])
    return g[:, None]


def place(out: np.ndarray, x: np.ndarray, beat: float, gain: float, p: float = 0.0) -> None:
    a = int(round(sw(beat) * SPB * SR + rng.normal(0, 0.0015) * SR))
    a = max(a, 0)
    m = min(len(x), N - a)
    if m > 0:
        out[a:a + m] += pan(x[:m] * gain, p)


def load(rel: str) -> np.ndarray:
    x, sr = sf.read(KIT / rel, dtype="float32", always_2d=True)
    x = x.mean(axis=1)
    if sr != SR:
        x = signal.resample_poly(x, SR, sr).astype(np.float32)
    return x / (np.abs(x).max() + 1e-9)


# ------------------------------------------------------------------ drums
def drums() -> tuple[dict[str, np.ndarray], list[float]]:
    k = {n: load(f) for n, f in KIT_FILES.items()}
    st = {n: np.zeros((N, 2), np.float32) for n in ("kick", "clap", "hats", "perc")}
    kicks: list[float] = []
    for bar in range(1, BARS + 1):
        s = section(bar)
        b0 = B(bar)
        full = s in ("verse", "chorus", "verse2", "chorus2") or bar in (OS, OS + 1)
        if bar <= 4 or bar >= END or (s == "float" and bar < FS + 4):
            continue
        # kick
        if s == "pre" and bar < CS1 - 2:
            kq = [0, 2]
        elif s == "float" or bar in (OS + 2, OS + 3):
            kq = [0, 1, 2, 3] if bar not in (OS + 2, OS + 3) else []
        else:
            kq = [0, 1, 2, 3]
        for q in kq:
            place(st["kick"], k["kick"], b0 + q, 1.0 if s != "float" else 0.6)
            kicks.append(sw(b0 + q) * SPB)
        if bar == CS1 - 1:
            for q in (2.5, 3, 3.25, 3.5, 3.75):
                place(st["kick"], k["kick"], b0 + q, 0.8)
        # backbeat
        if full or (5 <= bar <= 8):
            for q in (1, 3):
                place(st["clap"], k["clap"], b0 + q, 0.9, 0.05)
            if s in ("chorus", "chorus2"):
                place(st["clap"], k["snare"], b0 + 3, 0.35)
        elif s == "pre" and bar < CS1 - 2:
            place(st["clap"], k["clap"], b0 + 2, 0.9)
        if bar in (CS1 - 2, CS1 - 1) or bar in (CS1 + 14, CS1 + 15, FS + 7, CS2 - 1, CS2 + 14):   # the roll / fills
            steps = 16 if bar in (CS1 - 1, FS + 7, CS2 - 1) else 8
            start = 0 if bar in (CS1 - 2, CS1 - 1, FS + 7) else 2
            for j in range(int((4 - start) * steps / 4)):
                q = start + j * 4 / steps
                v = 0.25 + 0.65 * (q / 4) ** 1.5
                place(st["clap"], k["snare"], b0 + q, v, rng.uniform(-0.2, 0.2))
        # hats
        for j in range(16):
            q = j / 4
            if s in ("pre",) and bar < CS1 - 2 and j % 2:
                continue
            if s == "float" and j % 2:
                continue
            v = [0.75, 0.3, 0.5, 0.35][j % 4]
            if bar <= 8:
                v *= 0.7
            place(st["hats"], k["hat"] if j % 4 != 2 or not full else k["open"], b0 + q,
                  v * (0.55 if (j % 4 == 2 and full) else 1), 0.25)
            place(st["perc"], k["shaker"], b0 + q, 0.35 * [1, 0.5, 0.8, 0.5][j % 4], -0.35)
        if s in ("chorus", "chorus2"):
            for j in range(16):
                place(st["perc"], k["tamb"], b0 + j / 4, 0.3 * [0.6, 0.4, 1, 0.4][j % 4], 0.45)
        if full and s != "outro":
            for q, nm, v, p in [(0.75, "bongo_h", .5, .5), (1.5, "bongo_l", .55, .4), (2.25, "bongo_h", .4, .5),
                                (3.5, "bongo_h", .5, .5), (3.75, "bongo_l", .45, .4)]:
                place(st["perc"], k[nm], b0 + q, v, p)
            for q in ((0.75, 2.5) if bar % 2 else (1.75, 3.25)):
                place(st["perc"], k["rim"], b0 + q, 0.35, -0.5)
            if bar % 4 == 1:
                place(st["perc"], k["tri"], b0, 0.3, 0.6)
        if s == "verse2" or bar in (5, 6, 7, 8):
            for q in (0, 1.5, 3):
                place(st["perc"], k["clave"], b0 + q, 0.4, -0.55)
    return st, kicks


# ------------------------------------------------------------------ synthesized atmosphere
def fm_bell(f: float, dur: float, idx: float = 2.2, ratio: float = 3.5, tau: float = 0.9) -> np.ndarray:
    t = np.arange(int(dur * SR)) / SR
    I = idx * np.exp(-t / (tau * 0.35))
    return (np.sin(2 * np.pi * f * t + I * np.sin(2 * np.pi * f * ratio * t)) * np.exp(-t / tau)
            * np.minimum(t / 0.002, 1)).astype(np.float32)


def mtof(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def glass(out: np.ndarray, beat: float, m: int, gain: float, p: float, tau: float = 0.9) -> None:
    x = fm_bell(mtof(m), tau * 4, tau=tau)
    a = int(beat * SPB * SR)
    n = min(len(x), N - a)
    if n > 0:
        out[a:a + n] += pan(x[:n] * gain, p)


def chimes() -> np.ndarray:
    """the boot chime (bar 1), the glass arpeggio (intro, float, outro) and the closing chime"""
    out = np.zeros((N, 2), np.float32)
    for i, m in enumerate([64, 71, 76, 80, 83, 88]):              # E major, rising like a desktop starting up
        glass(out, 0.3 * i, m + 12 * (m < 70) + KEY, 0.9 - 0.08 * i, -0.6 + 0.24 * i, tau=2.4)
    for bar in list(range(1, 9)) + list(range(FS, FS + 8)) + list(range(OS, OS + 4)):
        b0 = B(bar)
        t = tones(b0, 84, 99)
        for j in range(8):
            if bar <= 2 and j < 4:
                continue
            glass(out, b0 + j / 2, t[(j * 2 + j // 4 + bar) % len(t)], 0.28 if j % 2 else 0.4,
                  0.6 * np.sin(j * 1.3 + bar), tau=0.5)
    for i, m in enumerate([94, 87, 83, 80, 76]):                  # closing chime, falling in the lifted key
        glass(out, B(END) + 0.35 * i, m + KEY + LIFT, 0.7, 0.5 - 0.25 * i, tau=2.6)
    return out


PENT = [76, 78, 80, 83, 85, 88, 90, 92, 95]                       # E major pentatonic


def bubbles() -> np.ndarray:
    """rising bubbles in key; a stream while floating and at the ends"""
    out = np.zeros((N, 2), np.float32)
    dens = {"intro": 10, "verse": 3, "pre": 5, "chorus": 3, "float": 18, "verse2": 4, "chorus2": 3, "outro": 12}
    for bar in range(1, BARS + 1):
        r = np.random.default_rng(1000 + bar)
        for _ in range(dens[section(bar)] if bar < BARS else 6):
            a = int(sec_t(bar) * SR + r.uniform(0, 4 * SPB * SR))
            dur = r.uniform(0.03, 0.1)
            n = min(int(dur * SR), N - a)
            if n <= 0:
                continue
            t = np.arange(n) / SR
            f0 = mtof(r.choice(PENT) + shift(bar))
            ph = 2 * np.pi * np.cumsum(f0 * (1 + 2.4 * t / dur)) / SR
            x = np.sin(ph) * np.sin(np.pi * t / dur) ** 2 * r.uniform(0.35, 1)
            out[a:a + n] += pan(x, r.uniform(-0.8, 0.8))
    return out


def drops() -> np.ndarray:
    """water drops: a fast upward blip with a little splash, mostly in the quiet parts"""
    out = np.zeros((N, 2), np.float32)
    r = np.random.default_rng(55)
    for bar in range(1, BARS + 1):
        cnt = {"intro": 4, "float": 5, "outro": 3}.get(section(bar), 1 if bar % 2 else 0)
        for _ in range(cnt):
            a = int(sec_t(bar) * SR + r.uniform(0, 4 * SPB * SR))
            n = min(int(0.12 * SR), N - a)
            if n <= 0:
                continue
            t = np.arange(n) / SR
            f = r.uniform(900, 1700) * (1 + 1.8 * (1 - np.exp(-t / 0.012)))
            x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.025)
            out[a:a + n] += pan(x, r.uniform(-0.9, 0.9))
    return out


def air() -> np.ndarray:
    """sunlit air: bright filtered noise, breathing every 4 bars"""
    r = np.random.default_rng(72)
    x = filt(filt(r.standard_normal((N, 2)).astype(np.float32), "highpass", 6500), "lowpass", 14000)
    t = np.arange(N) / SR
    return (x * (0.6 + 0.4 * np.sin(2 * np.pi * t / (16 * SPB)))[:, None]).astype(np.float32)


def whooshes() -> np.ndarray:
    """noise risers into the choruses, verse 2 and the outro, a crash-like splash on each downbeat"""
    out = np.zeros((N, 2), np.float32)
    r = np.random.default_rng(31)
    for bar, ln in [(CS1, 4), (V2S, 2), (CS2, 4), (OS, 2), (VS, 2)]:
        a, b = int(sec_t(bar - ln) * SR), int(sec_t(bar) * SR)
        n = b - a
        nz = r.standard_normal((n, 2)).astype(np.float32)
        ramp = np.linspace(0, 1, n) ** 2.2
        y = np.zeros_like(nz)
        for i, (lo, hi) in enumerate([(0, .5), (.5, .8), (.8, 1.0)]):  # brighten in three steps
            s0, s1 = int(lo * n), int(hi * n)
            y[s0:s1] = filt(nz, "bandpass", [600 + 2500 * i, 3000 + 4500 * i])[s0:s1]
        out[a:b] += y * ramp[:, None]
        m = min(int(2.2 * SR), N - b)
        t = np.arange(m) / SR
        crash = filt(r.standard_normal((m, 2)).astype(np.float32), "highpass", 4500) * np.exp(-t / 0.55)[:, None]
        out[b:b + m] += crash * 0.9
    return out


# ------------------------------------------------------------------ mix
LEVELS = {  # integrated LUFS of each stem before the master
    "kick": -20.0, "clap": -27.0, "hats": -31.0, "perc": -30.5,
    "bass": -21.5, "ep": -25.5, "marimba": -25.5, "glock": -32.0, "vibes": -27.5, "steel": -28.0,
    "kalimba": -28.0, "choir": -30.0, "strings": -30.0, "pad": -31.0, "lead": -34.0, "flute": -22.5,
    "chimes": -28.0, "bubbles": -32.5, "drops": -35.0, "air": -45.0, "fx": -31.0,
}
SENDS = {  # (hall, echo) amounts
    "clap": (.25, 0), "perc": (.15, 0), "hats": (.05, 0), "ep": (.2, .12), "marimba": (.2, .18),
    "glock": (.3, .3), "vibes": (.3, .25), "steel": (.25, .2), "kalimba": (.35, .3), "choir": (.4, 0),
    "strings": (.3, 0), "pad": (.4, 0), "flute": (.3, .22), "lead": (.2, .25), "chimes": (.45, .35),
    "bubbles": (.3, .3), "drops": (.35, .25), "fx": (.3, 0),
}
GROUP = {"kick": "drums", "clap": "drums", "hats": "drums", "perc": "drums", "bass": "bass",
         "chimes": "atmos", "bubbles": "atmos", "drops": "atmos", "air": "atmos", "fx": "atmos"}


def section_lufs(y: np.ndarray) -> dict[str, float]:
    return {s: round(loud(y[int(sec_t(a) * SR):int(sec_t(b + 1) * SR)]), 2) for s, a, b in SECTIONS}


def fits() -> list[tuple[float, int, str]]:
    """lead notes of a quarter or longer that clash with their chord: outside the key, or a semitone above a
    chord tone (b9 rub)"""
    bad = []
    for beat, dur, p in MELODY:
        if dur < 1:
            continue
        name, k = chord_at(beat)
        ct = {(c + k) % 12 for c in CH[name][1]}
        scale = {(c + k) % 12 for c in E_MAJOR} | ct
        pc = p % 12
        if pc not in scale or (pc not in ct and (pc - 1) % 12 in ct):
            bad.append((beat, p, name))
    return bad


def plan() -> dict:
    """what the seed chose"""
    bars = lambda part, start: [(start + off, real_name(c, shift(start + off))) for off, c in part]
    prog = lambda names, start, step=1: bars([(i * step, c) for i, c in enumerate(names)], start)
    return {
        "title": TITLE, "seed": SEED, "bpm": BPM, "swing": SW, "length_s": round(LENGTH_S, 3), "bars": BARS,
        "key": key_name(KEY) + f" -> {key_name(KEY + LIFT)} (bar {LIFT_BAR})", "sections": SECTIONS,
        "chords": {"intro": prog(INTRO, 1, 2), "verse": prog(VERSE, VS, 2), "pre": prog(PRE, PS),
                   "chorus": prog(CHORUS, CS1), "float": bars(FLOAT, FS), "verse2": bars(VERSE2, V2S),
                   "outro": bars(OUTRO, OS)},
        "sounds": {"programs": {n: STEMS[n][0] for n in STEMS}, "tune": LEAD_INST,
                   "lmms": {n: LMMS_VOICES[n] for n in ("glock", "choir", "strings")},
                   "kit": {n: KIT_FILES[n] for n in ("kick", "clap", "hat", "shaker", "bongo_h")}},
        "hook": [m + KEY for *_x, m in HOOK_P], "chorus_tune": [m + KEY for *_x, m in CHORUS_MEL],
    }


def write_plan(info: dict) -> None:
    pl = info["plan"]
    lines = [f"# {TITLE}", "", f"Seed {SEED} of bountiful/skyport.py (the band, arrangement and mix of Skyport '97).",
             "", f"- {pl['bpm']} bpm, swing {pl['swing']}, {pl['bars']} bars, "
             f"{int(LENGTH_S // 60)}:{LENGTH_S % 60:05.2f}", f"- {pl['key']}",
             f"- the tune on {LEAD_INST}; programs {pl['sounds']['programs']}", "", "| section | bars | chords |",
             "|---|---|---|"]
    for s, a, b in SECTIONS:
        ch = " ".join(c for _b, c in pl["chords"].get(s, pl["chords"]["chorus"] if s == "chorus2" else []))
        lines.append(f"| {s} | {a}-{b} | {ch} |")
    lines += ["", f"Exports: {', '.join(info['exports'])}", ""]
    (OUT / "plan.md").write_text("\n".join(lines))


def song_ir() -> dict:
    """The composed song as Song IR. The parts are the MIDI stems in ticks, written exactly as stem_track writes
    them, so ir.to_midi gives the same file. The drums and the atmosphere are made as audio at render time; they
    are listed as layers that the composer (skyport, this seed) makes again."""
    song = ir.new(TITLE, PPQ, BPM)
    song["meta"].update(artist=ARTIST, genre="Electronic", length_s=round(LENGTH_S, 3),
                        key=f"{key_name(KEY)} -> {key_name(KEY + LIFT)} (bar {LIFT_BAR})")
    song["origin"] = {"composer": "skyport", "seed": SEED, "lmms": LMMS, "midi": MIDNAME}
    song["timing"]["swing"] = SW
    song["sections"] = [{"name": s, "start": a, "bars": b - a + 1} for s, a, b in SECTIONS]
    for name, (prog, ch, rev) in STEMS.items():
        notes = [[int(s * PPQ), int((s + d) * PPQ), p, v] for s, d, p, v in NOTES[name]]
        ctrl = [[int(b * PPQ), list(m)] for b, m in CTRL[name]]
        song["parts"].append(ir.part(name, ch, prog, notes, ctrl, reverb=rev, role=GROUP.get(name, "music")))
    song["layers"] = [{"name": "kit", "kind": "samples", "stems": ["kick", "clap", "hats", "perc"],
                       "files": dict(KIT_FILES)}] + \
        [{"name": n, "kind": "procedural", "generator": f"skyport.{fn}"}
         for n, fn in (("chimes", "chimes"), ("bubbles", "bubbles"), ("drops", "drops"), ("air", "air"),
                       ("fx", "whooshes"))]
    song["mix"] = {"levels_lufs": dict(LEVELS), "sends": {n: list(v) for n, v in SENDS.items()},
                   "groups": dict(GROUP), "lmms": {n: LMMS_VOICES[n] for n in STEMS if n in LMMS_VOICES} if LMMS else {}}
    song["master"] = {"profile": "skyport", "target_lufs": TARGET_LUFS, "true_peak_db": -1.0}
    song["instruments"] = {"soundfont": SF2.name, "lead": {"stem": "flute", "iowa": LEAD_INST, "octave": LEAD_UP}}
    song["extra"] = {"plan": plan()}
    return ir.check(song)


def main() -> int:
    write_keys()
    write_marimba()
    write_bass()
    write_leads()
    midi = smf([tempo_track()] + [stem_track(n) for n in STEMS])
    if ARGS.ir:
        ir.save(song_ir(), ARGS.ir)
        return 0
    if ARGS.dry:
        print(json.dumps({"plan": plan(), "fits": fits(), "midi_md5": hashlib.md5(midi).hexdigest(),
                          "out": str(OUT.relative_to(ROOT))}, default=float))
        return 0
    for d in ("stems", "exports"):
        (OUT / d).mkdir(parents=True, exist_ok=True)
    (OUT / MIDNAME).write_bytes(midi)

    print("render", flush=True)
    st = render_lmms([n for n in STEMS if n in LMMS_VOICES]) if LMMS else {}
    by_lmms = sorted(st)
    with tempfile.TemporaryDirectory() as td:
        st.update({n: render(n, Path(td)) for n in STEMS if n not in st})
    st = {n: st[n] for n in STEMS}
    kit, kicks = drums()
    st.update(kit)
    st["chimes"], st["bubbles"], st["drops"], st["air"], st["fx"] = chimes(), bubbles(), drops(), air(), whooshes()

    # tone
    st["kick"] = filt(st["kick"], "highpass", 35)
    st["hats"] = filt(st["hats"], "highpass", 6000)
    st["bass"] = filt(filt(st["bass"], "highpass", 35), "lowpass", 5000)
    st["ep"] = filt(st["ep"], "highpass", 150)
    st["marimba"] = filt(st["marimba"], "highpass", 250)
    st["pad"] = filt(filt(st["pad"], "highpass", 180), "lowpass", 5000)
    st["strings"] = filt(st["strings"], "highpass", 220)
    st["choir"] = filt(st["choir"], "highpass", 250)
    st["lead"] = filt(filt(st["lead"], "highpass", 400), "lowpass", 6000)
    st["chimes"] = filt(st["chimes"], "highpass", 300)
    # the kit comes in through a lowpass over bars 5-8; the pre opens up toward the chorus
    st["kick"] = sweep(st["kick"], [(0, 300), (sec_t(VS) - 1, 300), (sec_t(VS), 20000)])
    for n in ("clap", "hats", "perc"):
        st[n] = sweep(st[n], [(0, 500), (sec_t(VS) - 0.2, 6000), (sec_t(VS), 20000)])
    for n in ("ep", "marimba", "bass"):
        st[n] = sweep(st[n], [(0, 20000), (sec_t(PS), 20000), (sec_t(PS) + .01, 1800), (sec_t(CS1 - 1), 9000),
                              (sec_t(CS1) - .01, 9000), (sec_t(CS1), 20000)])
    # off-beat pump
    pump = duck(kicks, 4.5)
    for n in ("bass", "ep", "pad", "strings", "choir", "marimba"):
        st[n] = st[n] * (pump if n != "bass" else duck(kicks, 7.0, 0.11))

    measured, groups = {}, {g: np.zeros((N, 2), np.float32) for g in ("drums", "bass", "music", "atmos")}
    hall_in, echo_in = np.zeros((N, 2), np.float32), np.zeros((N, 2), np.float32)
    for n, x in st.items():
        x = level(x, LEVELS[n])
        measured[n] = round(loud(x), 2)
        sf.write(OUT / "stems" / f"{n}.wav", x, SR, subtype="PCM_24")
        h, e = SENDS.get(n, (0, 0))
        if n in by_lmms:            # LMMS plays dry; fluidsynth's own reverb was part of the GS sound
            h += LMMS_HALL
        hall_in += x * h
        echo_in += x * e
        groups[GROUP.get(n, "music")] += x
    ret = reverb(hall_in, 2.6, 7) * 0.7 + echo(echo_in, 0.75) * 0.6
    # the drums sit a touch lower in the float; the whole mix closes at the end
    groups["drums"] *= env([(0, 1), (sec_t(FS), 1), (sec_t(FS) + .1, 0.7), (sec_t(V2S) - .1, 0.7),
                            (sec_t(V2S), 1), (LENGTH_S, 1)])[:, None]
    mix = sum(groups.values()) + ret
    mix = filt(mix, "highpass", 38)
    mix = mix + 0.4 * filt(mix, "bandpass", [2000, 5500]) + 0.45 * filt(mix, "highpass", 4500) + 0.25 * filt(mix, "highpass", 9000)   # glossy air shelf

    # master: glue, gentle saturation, brickwall
    meter = pyln.Meter(SR)
    mix *= db(TARGET_LUFS - 1.5 - meter.integrated_loudness(mix))
    mix = np.tanh(mix * 1.15) / 1.15
    mix = mix.astype(np.float32)
    end = env([(0, 0), (0.05, 1), (LENGTH_S - 2.2, 1), (LENGTH_S, 0)])
    mix *= end[:, None]

    def limit(y: np.ndarray, ceil_db: float) -> np.ndarray:
        c = db(ceil_db)
        pk = np.abs(signal.resample_poly(y, 4, 1, axis=0)).max(axis=1).reshape(-1, 4).max(axis=1)[:len(y)]
        g = np.minimum(1.0, c / np.maximum(pk, 1e-9))
        g = ndimage.minimum_filter1d(g, int(0.003 * SR), origin=0)
        rel = np.exp(-1 / (0.08 * SR))
        g = signal.lfilter([1 - rel], [1, -rel], g[::-1])[::-1]           # attack before the peak
        g = np.minimum(g, ndimage.minimum_filter1d(np.minimum(1.0, c / np.maximum(pk, 1e-9)), 32))
        return (y * g[:, None]).astype(np.float32)

    for _ in range(4):
        mix *= db(TARGET_LUFS - meter.integrated_loudness(mix))
        mix = limit(mix, -1.2)
    tp = true_peak_db(mix)
    if tp > -1.0:
        mix *= db(-1.0 - tp)
    mix = mix.astype(np.float32)

    base = OUT / "exports" / f"{TITLE.replace("'", "")} - {ARTIST}"
    wav = base.with_suffix(".wav")
    sf.write(wav, mix, SR, subtype="PCM_24")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-c:a", "libmp3lame", "-b:a", "320k",
                    "-metadata", f"title={TITLE}", "-metadata", f"artist={ARTIST}", "-metadata", "genre=Electronic",
                    "-metadata", "date=2026", str(base.with_suffix(".mp3"))], check=True)

    lufs, tp, dur = meter.integrated_loudness(mix), true_peak_db(mix), len(mix) / SR
    secs = section_lufs(mix)
    bad = fits()
    pre_end = int((sec_t(5) - 0.05) * SR)
    checks = {
        f"length {int(LENGTH_S // 60)}:{LENGTH_S % 60:06.3f}": abs(dur - LENGTH_S) < 0.001,
        "loudness -11 +/- 0.5 LUFS": abs(lufs - TARGET_LUFS) <= 0.5,
        "true peak <= -1.0 dBTP": tp <= -0.95,
        "every stem has audio": all(np.abs(x).max() > 1e-4 for x in st.values()),
        "no drums before bar 5": max(np.abs(st[n][:pre_end]).max() for n in ("kick", "clap", "hats", "perc")) < 1e-4,
        "float >= 3 LU under the choruses": min(secs["chorus"], secs["chorus2"]) - secs["float"] >= 3,
        "every lead note fits its chord": not bad,
        f"ends in {key_name(KEY + LIFT)} (key lift held)": chord_at(B(END))[1] == KEY + LIFT,
    }
    tune = ([m for *_x, m in HOOK_P], [m for *_x, m in CHORUS_MEL])
    if SEED is None:
        checks["Aqua Runner hook kept note for note"] = tune[0] == [m for *_x, m in HOOK]
    else:
        checks["a tune of its own (not Skyport's hook or chorus)"] = tune[0] != SKYPORT_TUNE[0] and \
            tune[1] != SKYPORT_TUNE[1]
    for k, ok in checks.items():
        print(f"{'ok  ' if ok else 'FAIL'} {k}")
    if bad:
        print("clashes:", bad[:12])
    print("sections", secs)
    print(f"{sum(checks.values())}/{len(checks)} checks, {lufs:.2f} LUFS, TP {tp:.2f} dBTP, "
          f"{int(dur // 60)}:{dur % 60:05.2f}")
    info = {"title": TITLE, "artist": ARTIST, "bpm": BPM, "key": f"{key_name(KEY)} -> {key_name(KEY + LIFT)} (bar {LIFT_BAR})", "bars": BARS,
            "sections": SECTIONS, "lmms": {n: LMMS_VOICES[n] for n in by_lmms}, "levels_lufs": measured, "sections_lufs": secs,
            "checks": {"lufs": round(lufs, 2), "true_peak_db": round(tp, 2), "length_s": dur, "pass": checks},
            "exports": [str(base.with_suffix(e).relative_to(ROOT)) for e in (".wav", ".mp3")]}
    if SEED is not None:
        info["seed"], info["plan"] = SEED, plan()
        write_plan(info)
    (OUT / "render_info.json").write_text(json.dumps(info, indent=1, default=float))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
