"""Shared plumbing for the composers that wrap a legacy generator: importing its flat modules and reading the track
folder it writes back as a Song IR document. The generators themselves are not changed.
"""
from __future__ import annotations

import importlib
import json
import sys
import tomllib
from pathlib import Path

from ..core import ir

HERE = Path(__file__).resolve().parent.parent


def module(name: str):
    """A legacy module (build, electronium_song, ...). They import their neighbours by flat name, so the bountiful
    folder must be on sys.path; it is added when missing (until the modules move to package imports)."""
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    return importlib.import_module(name)


def song_from_folder(folder: Path, identity: str, style: str, seed, **origin) -> dict:
    """The track folder a legacy generator wrote, as IR: its MIDI, instruments, source and the generator's own
    files (kept under extra, so nothing it wrote is lost when the folder goes away)."""
    song = ir.from_track_folder(folder)
    song["origin"].pop("folder", None)
    song["origin"].update(composer=identity, style=style, seed=seed, **origin)
    extra = song.setdefault("extra", {})
    for name, key, read in (("electronium.toml", "electronium", lambda p: tomllib.loads(p.read_text(encoding="utf-8"))),
                            ("checks.json", "checks", lambda p: json.loads(p.read_text(encoding="utf-8"))),
                            ("notes.txt", "notes", lambda p: p.read_text(encoding="utf-8"))):
        p = folder / name
        if p.exists():
            extra[key] = read(p)
    return song
