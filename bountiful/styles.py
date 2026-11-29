"""Style profiles: what makes an aero song not a lo-fi song, and the song forms they use.

A style fixes the vocabulary and the seed picks inside it: tempo range, mode, chord progressions (roman numerals
over the major scale, so "bVII" is borrowed in a major key and plain in a minor one), how extended the chords are
(maj9, m9, 7sus4, 6/9 ...), how fast they change (harmonic rhythm), the drum, bass, arp and keys patterns, the
tones, and the lead: its register, rhythm cells, steps and leaps, and how much it rests.

Forms are written in sections with a kind (intro, verse, prechorus, chorus, bridge, break, outro), a loop (V verse,
P pre, A chorus/hook, B bridge, F float) and flags: half (half-time drums), lift (a key change from here on),
double (the chorus twice, the second time with its octave doubling). `fit` stretches or squeezes a form to a target
number of bars, so a song can be asked for in seconds.

    styles.plan_style("aero", bounty, ...)   -> everything electronium_song.plan needs for a styled song
"""
from __future__ import annotations

import re

import numpy as np

MAJOR, MINOR = (0, 2, 4, 5, 7, 9, 11), (0, 2, 3, 5, 7, 8, 10)
QUAL = {"": (0, 4, 7), "m": (0, 3, 7), "dim": (0, 3, 6), "aug": (0, 4, 8), "7": (0, 4, 7, 10), "maj7": (0, 4, 7, 11),
        "m7": (0, 3, 7, 10), "m7b5": (0, 3, 6, 10), "maj9": (0, 4, 7, 11, 14), "m9": (0, 3, 7, 10, 14), "9": (0, 4, 7, 10, 14),
        "add9": (0, 4, 7, 14), "madd9": (0, 3, 7, 14), "sus4": (0, 5, 7), "sus2": (0, 2, 7), "7sus4": (0, 5, 7, 10),
        "6": (0, 4, 7, 9), "69": (0, 4, 7, 9, 14), "m6": (0, 3, 7, 9), "m11": (0, 3, 7, 10, 14, 17)}
SHOW = {"69": "6/9", "m7b5": "ø7"}
NAME_OF = {frozenset(i % 12 for i in v): k for k, v in reversed(list(QUAL.items()))}
ROMAN = {"I": 0, "II": 1, "III": 2, "IV": 3, "V": 4, "VI": 5, "VII": 6}
TOKEN = re.compile(r"^([b#]?)(VII|VI|IV|V|III|II|I|vii|vi|iv|v|iii|ii|i)(.*)$")
MINOR_OF = {"": "m", "7": "m7", "9": "m9", "add9": "madd9", "6": "m6", "o": "dim", "ø": "m7b5", "11": "m11"}

# -------------------------------------------------------------------------- chords

def parse_chord(tok: str, tonic: int) -> tuple[int, list[int], str]:
    """'IVmaj9' / 'bVII' / 'vi7' / 'V7sus4' -> (root pc, pcs root first, quality). Lower case is minor: vi7 = vim7."""
    m = TOKEN.match(tok)
    if not m:
        raise ValueError(f"not a chord: {tok!r}")
    acc, num, q = m.groups()
    root = (tonic + MAJOR[ROMAN[num.upper()]] + {"b": -1, "#": 1, "": 0}[acc]) % 12
    if num.islower():
        q = MINOR_OF.get(q, q if q.startswith("m") or q in QUAL else "m" + q)
    if q not in QUAL:
        raise ValueError(f"unknown chord quality {q!r} in {tok!r}")
    return root, [(root + i) % 12 for i in QUAL[q]], q


def chord_name(pcs, root: int, names: list[str]) -> str:
    q = NAME_OF.get(frozenset((p - root) % 12 for p in pcs))
    if q is None:
        third = (pcs[1] - root) % 12 if len(pcs) > 1 else 4
        q = ("m" if third == 3 else "") + ("7" if len(pcs) > 3 and (pcs[3] - root) % 12 == 10 else "maj7" if len(pcs) > 3 else "")
    return names[root] + SHOW.get(q, q)


def triad_type(tok: str) -> str:
    m = TOKEN.match(tok)
    acc, num, q = m.groups()
    if q:
        return "own"
    if num.islower():
        return "min"
    return "dom" if (num == "V" and not acc) or (num == "VII" and not acc) else "maj"


# -------------------------------------------------------------------------- the styles

GENERIC = {
    "major": {"V": ["I vi IV V", "I IV vi V", "I iii IV V", "vi IV I V", "I V vi iii"],
              "P": ["IV V iii vi", "ii iii IV V", "IV IV V V", "vi V IV V"],
              "A": ["I V vi IV", "IV V I vi", "vi IV I V", "I IV V IV", "IV V iii vi"],
              "B": ["vi iii IV I", "bVI bVII I I", "iii vi ii V", "IV iv I I"],
              "F": ["IV I IV I", "vi IV vi IV", "I IV I IV"]},
    "minor": {"V": ["i bVI bIII bVII", "i iv bVII bIII", "i bVII bVI bVII", "i v bVI iv"],
              "P": ["iv bVI bVII bVII", "iv v bVI bVII", "bVI bVII bVI V"],
              "A": ["bVI bVII i i", "i bVI bIII bVII", "bVI bIII bVII i", "iv bVI bVII i"],
              "B": ["bIII bVII iv V", "bVI iv bVII V", "iv i bVI V"],
              "F": ["i bVI i bVI", "iv i iv i", "bVI bVII bVI bVII"]},
}
KITS_POP = {"intro": [], "verse": ["kick", "hat", "rim"], "prechorus": ["kick", "snare", "hat"],
            "chorus": ["kick", "snare", "clap", "hat", "open"], "bridge": ["kick", "rim", "hat"], "break": ["hat"],
            "outro": ["kick", "hat"]}

STYLES: dict[str, dict] = {
    "aero": {
        "label": "Frutiger Aero: glossy, bubbly, sunlit city-pop", "bpm": (112, 128), "modes": {"major": 0.85, "minor": 0.15},
        "words": ["aero", "frutiger", "bubbly", "bubble", "glossy", "sunlit", "aqua", "water", "sky", "city pop", "citypop",
                  "y2k", "2000s", "console", "menu", "bright", "shiny", "optimistic"],
        "rows": {"major": {"A": ["IVmaj7 V7sus4 iii7 vi7", "IV V I vi", "I V vi IV", "IVmaj9 V iii vi"],
                           "V": ["Imaj9 iii7 IVmaj7 V7sus4", "IV iii ii I", "I vi ii V7sus4"],
                           "P": ["ii iii IV V7sus4", "IV V vi V"], "B": ["bVImaj7 bVII I I", "iii vi ii V"],
                           "F": ["IVmaj9 Imaj9 IVmaj9 Imaj9", "ii9 Imaj9 ii9 Imaj9"]}},
        "colour": {"maj": ["maj9", "add9", "69", "maj7", ""], "min": ["m9", "m7", "madd9"], "dom": ["7sus4", "9", "sus4", ""]},
        "colour_amount": 0.75, "hr": {"V": [4, 4, 8], "P": [4, 2], "A": [4, 4, 2], "B": [4], "F": [8]}, "push": 0.35,
        "forms": ["pop", "pop", "short-pop", "edm"],
        "drums": {"kick": ["c4", "c4 | c16+14", "c4 | (c16+10 & r3)"], "snare": ["c8+4"], "clap": ["c8+4", "c16+12"],
                  "hat": ["c2+1 | c4+2", "c1 & ~c4", "c2"], "open": ["c4+2", "c8+6"], "rim": ["c8+3 | c16+10", "r5 & ~c2"],
                  "shaker": ["c1", "c2 | c4+3"], "kick_h": ["c16 | c16+10"], "snare_h": ["c16+8"], "conga_hi": ["c8+3 | c8+6", "r3 & c2"]},
        "sounds": {"kick_h": "kick", "snare_h": "snare"},
        "kits": {"intro": ["shaker"], "verse": ["kick", "hat", "rim", "shaker"], "prechorus": ["kick", "snare", "hat", "shaker"],
                 "chorus": ["kick", "snare", "clap", "hat", "open", "conga_hi"], "bridge": ["kick", "rim", "shaker"],
                 "break": ["shaker"], "outro": ["kick", "hat"], "half": ["kick_h", "snare_h", "hat"]},
        "bass": ["c4+2 | c8", "c8 | c8+3 | c8+6 | c16+14", "c2 & ~c4", "c4 | c8+7"], "arp": ["c2", "c1 & r3", "c2 & ~r5"],
        "arp_len": (4, 7), "keys": ["c8+2 | c8+6 & r3", "c4+2", "c16 | c16+6"], "voices": [4, 4, 3],
        "tones": {"lead": {"base": "scott-lead", "wave": "square", "pwm": 0.1, "cutoff": 2600, "vibrato": 10, "glide": 0.03},
                  "arp": {"base": "ostinato-bell", "decay": 0.22, "cutoff": 8000}, "keys": {"base": "chord-organ", "wave": "triangle", "env": "pluck"},
                  "bass": {"base": "bass-sequencer", "cutoff": 600}},
        "lead": {"register": [67, 88], "cells": [[0, 3, 6, 8, 10], [0, 2, 3, 6, 10, 12], [2, 4, 6, 10], [0, 3, 6, 10, 12, 14],
                                                  [0, 4, 6, 8], [0, 2, 6, 8, 11]],
                 "legato": 0.8, "intervals": {0: 0.5, 1: 1.0, 2: 0.6, 3: 0.35, 4: 0.3, 5: 0.12, 7: 0.05}, "rest": 0.32},
    },
    "lofi": {
        "label": "lo-fi: dusty, lazy, jazzy chords", "bpm": (72, 90), "modes": {"major": 0.5, "minor": 0.5},
        "words": ["lofi", "lo-fi", "chill", "study", "dusty", "rain", "cozy", "sleepy", "lazy", "jazzy", "coffee", "late night", "mellow"],
        "rows": {"major": {"A": ["IVmaj7 iii7 vi7 Imaj7", "ii9 V9 Imaj9 vi7", "IVmaj9 V7sus4 iii7 vi9"],
                           "V": ["ii9 V9 Imaj9 Imaj9", "Imaj7 vi7 ii7 V7", "IVmaj7 iv6 Imaj7 vi7"]},
                 "minor": {"A": ["i9 iv9 bVIImaj7 bIIImaj7", "iv9 v7 i9 i9", "bVImaj7 v7 i9 iv9"],
                           "V": ["i9 iv9 i9 iv9", "i7 bVImaj7 iv7 v7"]}},
        "colour": {"maj": ["maj7", "maj9", "69"], "min": ["m9", "m7", "m11"], "dom": ["9", "7", "7sus4"]},
        "colour_amount": 1.0, "hr": {"V": [4, 8], "P": [4], "A": [4, 4, 8], "B": [4], "F": [8]}, "push": 0.2,
        "forms": ["aaba", "loop", "short-pop"],
        "drums": {"kick": ["c16 | c16+7 | c16+10", "c16 | c16+11", "c8 | c16+10"], "snare": ["c8+4"], "rim": ["c8+4", "c16+12 | c16+4"],
                  "hat": ["c2", "c2 & ~r7", "c2 | (r5 & c1)"], "open": ["c16+14"], "shaker": ["c2+1 & r3"],
                  "kick_h": ["c16"], "snare_h": ["c16+8"]},
        "sounds": {"kick_h": "kick", "snare_h": "snare"},
        "kits": {"intro": ["hat"], "verse": ["kick", "rim", "hat"], "prechorus": ["kick", "snare", "hat"],
                 "chorus": ["kick", "snare", "hat", "open"], "bridge": ["kick_h", "rim", "hat"], "break": ["hat", "shaker"],
                 "outro": ["hat"], "half": ["kick_h", "snare_h", "hat"]},
        "bass": ["c16 | c16+7 | c16+10", "c8 | c16+14", "c16 | c16+6 | c16+11"], "arp": ["c4+2", "c8+6 | c16+3"], "arp_len": (3, 5),
        "keys": ["c16 | c16+7 & r3", "c8+3 | c16", "c16 | c16+10"], "voices": [4, 5],
        "tones": {"lead": {"base": "counter-reed", "wave": "triangle", "cutoff": 1500, "vibrato": 6, "drift": 6, "bits": 10},
                  "keys": {"base": "chord-organ", "wave": "triangle", "env": "pluck", "tremolo": 0.2, "drift": 8, "cutoff": 1400},
                  "arp": {"base": "bloop", "cutoff": 3000}, "bass": {"base": "bass-sequencer", "wave": "sine", "cutoff": 400, "res": 0.8}},
        "lead": {"register": [62, 81], "cells": [[0, 6, 10], [2, 8, 11], [0, 3, 8], [4, 10, 12], [0, 7, 10, 14], [3, 6, 12]],
                 "legato": 0.9, "intervals": {0: 0.35, 1: 1.0, 2: 0.8, 3: 0.4, 4: 0.3, 5: 0.15, 7: 0.05}, "rest": 0.38},
    },
    "synthwave": {
        "label": "synthwave: night drive, big minor pads, gated toms", "bpm": (84, 108), "modes": {"major": 0.2, "minor": 0.8},
        "words": ["synthwave", "retrowave", "outrun", "80s", "eighties", "night drive", "neon", "drive", "cyber", "chrome", "noir", "dark"],
        "rows": {"minor": {"A": ["i bVI bIII bVII", "bVI bVII i i", "i bVII bVI bVII", "i v bVI bVII"],
                           "V": ["i i bVI bVII", "i bIII bVII bVI"], "B": ["bVI bIII bVII iv", "iv bVI bVII V"]}},
        "colour": {"maj": ["", "add9", "sus2"], "min": ["m", "madd9", "m7"], "dom": ["", "sus4"]},
        "colour_amount": 0.35, "hr": {"V": [8, 4], "P": [4], "A": [4, 8], "B": [4], "F": [8]}, "push": 0.0,
        "forms": ["pop", "edm"],
        "drums": {"kick": ["c4", "c8 | c8+3 | c4"], "snare": ["c8+4"], "clap": ["c8+4 & r3"], "hat": ["c2", "c2+1"],
                  "open": ["c8+6"], "syntom_hi": ["c16+12 | c16+13"], "syntom_lo": ["c16+14 | c16+15"], "kick_h": ["c8"], "snare_h": ["c16+8"]},
        "sounds": {"kick_h": "kick", "snare_h": "snare"},
        "kits": {"intro": ["hat"], "verse": ["kick", "snare", "hat"], "prechorus": ["kick", "snare", "hat", "open"],
                 "chorus": ["kick", "snare", "clap", "hat", "open"], "bridge": ["kick_h", "snare_h", "hat"], "break": [],
                 "outro": ["kick", "hat"], "half": ["kick_h", "snare_h", "hat"]},
        "bass": ["c2", "c1 & ~c4+3", "c2 | c4+3"], "arp": ["c1", "c2"], "arp_len": (3, 4),
        "keys": ["c16", "c8"], "voices": [3, 4],
        "tones": {"lead": {"base": "scott-lead", "wave": "saw", "detune": 12, "osc2": 0.5, "cutoff": 2200, "glide": 0.08, "vibrato": 14},
                  "keys": {"base": "chord-organ", "wave": "saw", "env": "swell", "cutoff": 1600, "detune": 14},
                  "bass": {"base": "bass-sequencer", "wave": "saw", "cutoff": 520, "res": 2.0}, "arp": {"base": "ostinato-bell", "wave": "saw", "cutoff": 3200}},
        "lead": {"register": [60, 82], "cells": [[0, 8], [0, 4, 8], [0, 6, 12], [0, 12], [4, 8, 12], [0, 3, 8]],
                 "legato": 0.95, "intervals": {0: 0.25, 1: 1.0, 2: 0.7, 3: 0.5, 4: 0.6, 5: 0.2, 7: 0.15}, "rest": 0.28},
    },
    "chip": {
        "label": "chiptune: square leads, fast arps, game energy", "bpm": (130, 160), "modes": {"major": 0.6, "minor": 0.4},
        "words": ["chip", "chiptune", "8-bit", "8bit", "nes", "gameboy", "game boy", "retro game", "pixel", "arcade", "boss", "level"],
        "rows": {"major": {"A": ["I IV V I", "I vi IV V", "vi IV V I", "IV V iii vi"], "V": ["I I IV V", "I V vi IV"]},
                 "minor": {"A": ["i bVII bVI V", "i iv V i", "i bVI bVII i"], "V": ["i i bVI bVII", "i iv i V"]}},
        "colour": {"maj": [""], "min": ["m"], "dom": ["", "7"]}, "colour_amount": 0.2,
        "hr": {"V": [4, 2], "P": [2], "A": [4, 2], "B": [4], "F": [4]}, "push": 0.15,
        "forms": ["loop", "short-pop", "pop"],
        "drums": {"kick": ["c4", "c8 | c8+6 | c8+10", "c8 | c8+3"], "snare": ["c8+4", "c8+4 | c16+15"], "hat": ["c2", "c1"],
                  "open": ["c8+6"], "rim": ["c4+2 & r3"], "kick_h": ["c8"], "snare_h": ["c16+8"]},
        "sounds": {"kick_h": "kick", "snare_h": "snare"},
        "kits": {"intro": ["hat"], "verse": ["kick", "snare", "hat"], "prechorus": ["kick", "snare", "hat", "rim"],
                 "chorus": ["kick", "snare", "hat", "open"], "bridge": ["kick_h", "snare_h", "hat"], "break": ["hat"],
                 "outro": ["kick", "snare"], "half": ["kick_h", "snare_h", "hat"]},
        "bass": ["c2", "c2 | c1 & r3", "c4 | c4+2"], "arp": ["c1"], "arp_len": (3, 4), "keys": ["c4+2", "c2+1"], "voices": [3],
        "tones": {"lead": {"base": "scott-lead", "wave": "pulse", "pw": 0.25, "pwm": 0.0, "cutoff": 9000, "env_amount": 0, "res": 0.7,
                           "vibrato": 18, "glide": 0.0, "bits": 6},
                  "arp": {"base": "bloop", "wave": "pulse", "pw": 0.125, "decay": 0.08, "bits": 6},
                  "bass": {"base": "bass-sequencer", "wave": "triangle", "cutoff": 4000, "env_amount": 0, "sub": 0.0},
                  "keys": {"base": "chord-organ", "wave": "pulse", "pw": 0.5, "env": "perc", "bits": 6}},
        "lead": {"register": [67, 91], "cells": [[0, 2, 4, 6, 8, 10, 12], [0, 2, 3, 4, 8, 12], [0, 4, 6, 8, 12, 14], [0, 1, 2, 4, 8, 10],
                                                  [0, 3, 6, 8, 10, 12, 14], [0, 2, 4, 8]],
                 "legato": 0.6, "intervals": {0: 0.4, 1: 1.0, 2: 0.9, 3: 0.5, 4: 0.6, 5: 0.25, 7: 0.3}, "rest": 0.26},
    },
    "ballad": {
        "label": "ballad: slow, open, piano-and-strings warmth", "bpm": (66, 84), "modes": {"major": 0.7, "minor": 0.3},
        "words": ["ballad", "tender", "sad", "slow", "lonely", "heartfelt", "piano", "warm", "nostalgic", "farewell", "gentle", "quiet"],
        "rows": {"major": {"A": ["I V vi IV", "IV I V vi", "vi IV I V", "IV V iii vi"],
                           "V": ["I iii IV iv", "I V vi iii", "IV I ii V"], "B": ["vi iii IV I", "ii iii IV V"]}},
        "colour": {"maj": ["", "add9", "maj7", "sus2", "6"], "min": ["m", "m7"], "dom": ["sus4", "", "7sus4"]},
        "colour_amount": 0.5, "hr": {"V": [4, 4, 8], "P": [4, 2], "A": [4, 2], "B": [4], "F": [8]}, "push": 0.25,
        "forms": ["ballad", "aaba"],
        "drums": {"kick": ["c16 | c16+10", "c8"], "snare": ["c16+8", "c8+4"], "rim": ["c16+8"], "hat": ["c4", "c2"],
                  "open": ["c16+14"], "kick_h": ["c16"], "snare_h": ["c16+8"]},
        "sounds": {"kick_h": "kick", "snare_h": "snare"},
        "kits": {"intro": [], "verse": ["rim", "hat"], "prechorus": ["kick", "rim", "hat"], "chorus": ["kick", "snare", "hat", "open"],
                 "bridge": ["kick_h", "hat"], "break": [], "outro": [], "half": ["kick_h", "snare_h"]},
        "bass": ["c16 | c16+8", "c16 | c16+10 | c16+14", "c8"], "arp": ["c2", "c4+2"], "arp_len": (4, 6),
        "keys": ["c4", "c16 | c8+6", "c2 & ~r3"], "voices": [4, 5],
        "tones": {"lead": {"base": "counter-reed", "wave": "triangle", "env": "swell", "cutoff": 2000, "vibrato": 9},
                  "keys": {"base": "chord-organ", "wave": "triangle", "env": "pluck", "cutoff": 2400, "drift": 2},
                  "arp": {"base": "ostinato-bell", "decay": 0.5}, "bass": {"base": "bass-sequencer", "wave": "sine", "cutoff": 380}},
        "lead": {"register": [60, 81], "cells": [[0, 8, 12], [0, 4, 6, 8], [0, 12], [0, 6, 8, 12], [4, 8, 10], [0, 4, 8]],
                 "legato": 0.95, "intervals": {0: 0.3, 1: 1.0, 2: 0.8, 3: 0.55, 4: 0.5, 5: 0.25, 7: 0.1}, "rest": 0.34},
    },
    "house": {
        "label": "house: four on the floor, offbeat stabs, two-chord vamps", "bpm": (118, 126), "modes": {"major": 0.35, "minor": 0.65},
        "words": ["house", "club", "dance", "disco", "groove", "garage", "deep", "funky", "party", "four on the floor"],
        "rows": {"minor": {"A": ["i7 iv9 i7 iv9", "i9 bVIImaj7 i9 bVIImaj7", "iv9 v7 i9 i9", "bVImaj7 bVII9 i9 i9"],
                           "V": ["i9 i9 iv9 iv9", "i7 bVII i7 bVII"]},
                 "major": {"A": ["IVmaj7 iii7 ii9 Imaj9", "ii9 V9 ii9 V9", "vi9 IVmaj9 vi9 IVmaj9"], "V": ["Imaj9 Imaj9 IVmaj9 IVmaj9"]}},
        "colour": {"maj": ["maj7", "maj9"], "min": ["m7", "m9"], "dom": ["7sus4", "9"]}, "colour_amount": 0.9,
        "hr": {"V": [8, 4], "P": [4], "A": [4, 8], "B": [8], "F": [8]}, "push": 0.0,
        "forms": ["edm", "edm", "loop"],
        "drums": {"kick": ["c4"], "clap": ["c8+4"], "snare": ["c16+12 & r3"], "hat": ["c4+2", "c4+2 | c16+15"], "open": ["c4+2"],
                  "shaker": ["c1 & ~c4", "c2+1"], "rim": ["c8+3 | c16+14", "c16+6 | c16+11"], "conga_hi": ["c8+3 | c16+10"],
                  "kick_h": ["c8"], "snare_h": ["c16+8"]},
        "sounds": {"kick_h": "kick", "snare_h": "clap"},
        "kits": {"intro": ["kick", "hat"], "verse": ["kick", "clap", "hat", "shaker"], "prechorus": ["clap", "hat", "shaker", "rim"],
                 "chorus": ["kick", "clap", "open", "shaker", "rim", "conga_hi"], "bridge": ["kick", "hat"], "break": ["shaker"],
                 "outro": ["kick", "hat"], "half": ["kick_h", "snare_h", "shaker"]},
        "bass": ["c4+2", "c4+2 | c16+15", "c8+3 | c8+6 | c16+14"], "arp": ["c2+1", "c1 & r3"], "arp_len": (3, 5),
        "keys": ["c4+2 & ~c8+6", "c8+3 | c8+6", "c16+6 | c16+14"], "voices": [4],
        "tones": {"lead": {"base": "scott-lead", "wave": "saw", "cutoff": 1800, "env": "pluck", "glide": 0.0, "vibrato": 0},
                  "keys": {"base": "chord-organ", "wave": "saw", "env": "pluck", "cutoff": 2400, "env_amount": 2400, "res": 1.4},
                  "bass": {"base": "bass-sequencer", "wave": "square", "cutoff": 380, "res": 1.8}, "arp": {"base": "bloop"}},
        "lead": {"register": [64, 84], "cells": [[2, 6, 10, 14], [3, 6, 10], [0, 3, 6, 10, 12], [2, 6, 8, 11], [0, 6, 12], [3, 10, 14]],
                 "legato": 0.55, "intervals": {0: 0.9, 1: 1.0, 2: 0.6, 3: 0.4, 4: 0.35, 5: 0.1, 7: 0.1}, "rest": 0.3},
    },
}

# -------------------------------------------------------------------------- forms

# (kind, loop, bars, flags); bars in 4-bar units are stretched or squeezed by fit()
FORMS = {
    "pop": [("intro", "F", 4, ""), ("verse", "V", 16, ""), ("prechorus", "P", 4, ""), ("chorus", "A", 8, ""),
            ("verse", "V", 8, ""), ("prechorus", "P", 4, ""), ("chorus", "A", 8, ""), ("break", "F", 8, "half"),
            ("chorus", "A", 16, "double lift"), ("outro", "A", 4, "")],
    "short-pop": [("intro", "F", 4, ""), ("verse", "V", 8, ""), ("chorus", "A", 8, ""), ("break", "F", 4, ""),
                  ("chorus", "A", 8, "double"), ("outro", "V", 4, "")],
    "aaba": [("intro", "F", 4, ""), ("verse", "A", 8, ""), ("verse", "A", 8, ""), ("bridge", "B", 8, ""),
             ("chorus", "A", 8, ""), ("break", "F", 8, "half"), ("bridge", "B", 8, ""), ("chorus", "A", 8, ""), ("outro", "F", 4, "")],
    "edm": [("intro", "F", 8, ""), ("verse", "V", 8, ""), ("prechorus", "P", 8, ""), ("chorus", "A", 16, ""),
            ("break", "F", 8, "half"), ("prechorus", "P", 8, ""), ("chorus", "A", 16, "double"), ("outro", "F", 8, "")],
    "ballad": [("intro", "F", 4, ""), ("verse", "V", 8, ""), ("verse", "V", 8, ""), ("chorus", "A", 8, ""),
               ("verse", "V", 8, ""), ("chorus", "A", 8, ""), ("bridge", "B", 8, "half"), ("chorus", "A", 16, "double lift"),
               ("outro", "F", 4, "")],
    "loop": [("verse", "V", 8, ""), ("chorus", "A", 8, ""), ("break", "F", 4, ""), ("chorus", "A", 8, "")],   # ends open
}
GROW = ["verse", "chorus", "break", "prechorus", "bridge", "intro", "outro"]      # which sections get longer first
SHRINK = ["outro", "intro", "break", "verse", "prechorus", "bridge", "chorus"]
MIN_BARS = {"intro": 2, "outro": 2, "break": 4, "prechorus": 4, "verse": 4, "chorus": 8, "bridge": 4}
MAX_BARS = {"intro": 8, "outro": 8, "break": 8, "prechorus": 8, "verse": 16, "chorus": 16, "bridge": 16}
LENGTH_SECONDS = {"short": 90, "normal": 170, "long": 230}
PARTS = {   # who plays in each kind of section
    "intro": ["arp", "keys"], "verse": ["lead", "bass", "keys"], "prechorus": ["lead", "sidekick", "bass", "keys", "arp"],
    "chorus": ["lead", "sidekick", "arp", "bass", "keys"], "bridge": ["lead", "counter", "bass", "keys"],
    "break": ["keys", "arp", "lead"], "outro": ["lead", "keys", "arp", "bass"]}
TITLES = {"intro": "Intro", "verse": "Verse", "prechorus": "Pre-chorus", "chorus": "Chorus", "bridge": "Bridge",
          "break": "Float", "outro": "Outro"}


def fit(form: list[tuple], bars: int) -> list[tuple]:
    """The form stretched or squeezed to `bars` (a multiple of 2): sections grow by 4 (or 2) bars in GROW order,
    shrink in SHRINK order; past that, a chorus is added or a middle section dropped."""
    secs = [list(s) for s in form]
    total = lambda: sum(s[2] for s in secs)
    guard = 0
    while total() != bars and guard < 200:
        guard += 1
        gap = bars - total()
        step = 4 if abs(gap) >= 4 else 2
        order = GROW if gap > 0 else SHRINK
        done = False
        for kind in order:
            cands = [s for s in secs if s[0] == kind]
            cands = cands if gap > 0 else cands[::-1]
            for s in sorted(cands, key=lambda s: s[2] if gap > 0 else -s[2]):
                nb = s[2] + (step if gap > 0 else -step)
                if MIN_BARS[kind] <= nb <= MAX_BARS[kind]:
                    s[2] = nb
                    done = True
                    break
            if done:
                break
        if not done:
            if gap > 0:     # everything is as long as it goes: one more chorus before the end
                at = max(i for i, s in enumerate(secs) if s[0] == "chorus")
                secs.insert(at + 1, ["chorus", "A", 8, ""])
                secs.insert(at + 1, ["break", "F", 4, ""])
            else:
                at = lambda *kinds: [i for i, s in enumerate(secs) if s[0] in kinds]
                # what goes first: breaks and bridges, second verses, extra choruses, then the intro, the outro, the verse
                drop = next((ix[-1:] for ix in (at("break", "bridge", "prechorus"), at("verse")[1:], at("chorus")[1:],
                                                at("intro"), at("outro"), at("verse")) if ix), []) if len(secs) > 1 else []
                if not drop:
                    secs[-1][2] = max(2, secs[-1][2] + gap)
                    break
                secs.pop(drop[0])
    return [tuple(s) for s in secs]


def sections_for(form: list[tuple], st: dict, loop_form: bool) -> list[dict]:
    """Section dicts as electronium_song uses them: name, kind, loop, start, bars, parts, drums, half, tr."""
    out, bar, count, lift = [], 1, {}, 0
    choruses = [i for i, s in enumerate(form) if s[0] == "chorus"]
    for i, (kind, loop, n, flags) in enumerate(form):
        count[kind] = count.get(kind, 0) + 1
        fl = set(flags.split())
        if "lift" in fl:
            lift = 2 if st["name"] in ("ballad", "aero") else 1
        parts = list(PARTS[kind])
        if kind == "chorus":
            if i == choruses[-1] and len(choruses) > 1:
                parts += ["counter", "lead_hi"]
            elif "double" in fl:
                parts += ["lead_hi"]
        if kind == "outro" and loop == "F":
            parts = ["keys", "arp", "lead"]
        name = TITLES[kind] + (f" {count[kind]}" if sum(1 for s in form if s[0] == kind) > 1 else "")
        drums = list(st["kits"]["half"] if "half" in fl else st["kits"].get(kind, []))
        out.append({"name": name, "kind": kind, "loop": loop, "start": bar, "bars": n, "parts": parts, "drums": drums,
                    "half": "half" in fl, "tr": lift, "double": "double" in fl})
        bar += n
    if loop_form:
        out[-1]["open"] = True
    return out


# -------------------------------------------------------------------------- progressions

def progression(r, style: dict, loop: str, tonic: int, mode: str, reharm: float) -> tuple[list[tuple], int]:
    """(chords as (beat, beats, pcs, root), harmonic rhythm in beats) for an 8-bar loop."""
    own = style["rows"].get(mode, {}).get(loop, [])
    gen = GENERIC[mode][loop]
    pool = own * 2 + gen if own else gen
    row = str(pool[int(r.integers(len(pool)))]).split()
    hr = int(r.choice(style["hr"].get(loop, [4])))
    if hr == 8:
        toks = row
    elif hr == 2:
        toks = row * 4
    else:
        alt = str(pool[int(r.integers(len(pool)))]).split()
        toks = row + (alt if loop in ("V", "B") and r.random() < 0.5 else row)
    if loop == "P":                                             # the pre-chorus lands on the dominant
        dom = "V" if mode == "major" else str(r.choice(["bVII", "V"]))
        toks[-1] = dom
        if hr == 4:
            toks[3] = dom
    if loop == "B" and TOKEN.match(toks[-1]).group(2) not in ("V", "IV", "bVII"):
        toks[-1] = "V"
    out, beat = [], 0
    for k, tok in enumerate(toks):
        tt = triad_type(tok)
        if tt != "own" and r.random() < style["colour_amount"]:
            q = str(r.choice(style["colour"].get(tt, [""])))
            m = TOKEN.match(tok)
            base_q = q if tt != "min" else ("" if q == "m" else q[1:] if q.startswith("m") and q[1:] in MINOR_OF else q)
            tok = m.group(1) + m.group(2) + base_q
        root, pcs, q = parse_chord(tok, tonic)
        d = float(hr)
        if q in ("sus4", "7sus4") and hr >= 4 and r.random() < 0.6:          # the suspension resolves
            out.append((beat, d / 2, pcs, root))
            res = parse_chord(TOKEN.match(tok).group(1) + TOKEN.match(tok).group(2) + ("7" if q == "7sus4" else ""), tonic)
            out.append((beat + d / 2, d / 2, res[1], res[0]))
        elif hr >= 4 and k + 1 < len(toks) and toks[k + 1] != tok and r.random() < style["push"] * reharm * 2.5:
            nroot = parse_chord(toks[k + 1], tonic)[0]                        # the V7 of the next chord on the last beats
            sd = (nroot + 7) % 12
            out += [(beat, d - 2, pcs, root), (beat + d - 2, 2.0, [sd, (sd + 4) % 12, (sd + 7) % 12, (sd + 10) % 12], sd)]
        else:
            out.append((beat, d, pcs, root))
        beat += hr
    return out, hr


# -------------------------------------------------------------------------- briefs and picking

def from_brief(brief: str) -> dict:
    """{"style", "mode", "energy"} the words of a brief suggest (missing keys: no opinion)."""
    w = (brief or "").lower()
    out = {}
    hits = {k: sum(1 for x in s["words"] if x in w) for k, s in STYLES.items()}
    best = max(hits, key=lambda k: hits[k])
    if hits[best]:
        out["style"] = best
    if any(x in w for x in ("sad", "dark", "lonely", "melanchol", "brooding", "minor", "night", "mysterious", "tense")):
        out["mode"] = "minor"
    elif any(x in w for x in ("happy", "bright", "bubbly", "cheer", "sunny", "sunlit", "hopeful", "major", "joy")):
        out["mode"] = "major"
    if any(x in w for x in ("calm", "gentle", "slow", "sleepy", "quiet", "soft")):
        out["energy"] = "low"
    elif any(x in w for x in ("fast", "energetic", "hype", "boss", "battle", "running", "speed", "action")):
        out["energy"] = "high"
    return out


def pick(bounty_int: int, brief: str = "") -> str:
    b = from_brief(brief)
    if "style" in b:
        return b["style"]
    return list(STYLES)[np.random.default_rng([bounty_int, 77]).integers(len(STYLES))]


def get(name: str) -> dict:
    if name not in STYLES:
        raise ValueError(f"unknown style {name!r}: one of {', '.join(STYLES)}")
    return dict(STYLES[name], name=name)
