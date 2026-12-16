"""The instruments.toml writer (instrument map of a track folder), without the Tk studio.

Output is identical to renderer/studio/midi_studio.py's to_toml, which stays in the synced renderer copy for the
Tk studio itself; tests/test_core_baseline.py keeps the two equal.
"""
from __future__ import annotations

import json
import re


def _val(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(round(v, 4)) if isinstance(v, float) else str(v)
    if isinstance(v, str):
        return json.dumps(v)
    if isinstance(v, list):
        return "[" + ", ".join(_val(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{_key(k)} = {_val(x)}" for k, x in v.items()) + " }"
    raise TypeError(type(v))


def _key(k: str) -> str:
    return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else json.dumps(k)


def to_toml(cfg: dict) -> str:
    """Top-level values, then tables: [meta], [mix], [master], [sends.X], [tracks.X] (with the drum
    kit's [tracks.X.map] / .sounds / .stems as their own tables), then [[automation]]. Everything
    deeper is written inline."""
    out = ["# Instrument map (MIDI Studio / render_midi.py)"]
    is_tables = lambda v: isinstance(v, list) and v and all(isinstance(x, dict) for x in v)
    for k, v in cfg.items():
        if not isinstance(v, dict) and not is_tables(v):
            out.append(f"{_key(k)} = {_val(v)}")

    def table(path, d, subs=()):
        out.extend(["", "[" + ".".join(_key(p) for p in path) + "]"])
        later = []
        for k, v in d.items():
            if k in subs and isinstance(v, dict):
                later.append((k, v))
            else:
                out.append(f"{_key(k)} = {_val(v)}")
        for k, v in later:
            table(path + [k], v)

    for k, v in cfg.items():
        if isinstance(v, dict):
            if k in ("tracks", "sends"):
                for name, t in v.items():
                    table([k, name], t, ("map", "sounds", "stems") if k == "tracks" else ())
            else:
                table([k], v)
    for k, v in cfg.items():
        if is_tables(v):
            for item in v:
                out.extend(["", f"[[{_key(k)}]]"] + [f"{_key(kk)} = {_val(vv)}" for kk, vv in item.items()])
    return "\n".join(out) + "\n"
