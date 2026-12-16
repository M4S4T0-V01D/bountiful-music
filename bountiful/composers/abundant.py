"""Abundant: the procedural composer (Abundant Music, in an embedded V8 or under Node) followed by Bountiful's
producer, which turns the composed skeleton into a track for the genre. The style is the genre id.

compose() runs the same two steps as `build.py compose --seed S` and `build.py produce` (arrangement seed 1, as the
app uses), in a temporary folder, and returns the produced track as IR. The composer's raw song (.am.json) is kept
under extra["abundant"], so it can still be pinned and rerolled.
"""
from __future__ import annotations

import json
import random
import tempfile
from pathlib import Path

from . import ComposerError, register
from ._legacy import module, song_from_folder


class Abundant:
    identity = "abundant"
    description = "procedural composition (Abundant Music), produced for a genre by Bountiful's producer"

    def styles(self) -> list[str]:
        return sorted(module("build").genres())

    def compose(self, style: str, seed: int | None = None, title: str | None = None, *, arrangement_seed: int = 1,
                log=None) -> dict:
        """seed: the composer's seed; None draws one (written to origin.seed, so the song can be made again)."""
        B = module("build")
        genres = B.genres()
        if style not in genres:
            raise ComposerError(f"Abundant has no genre {style!r} (have: {', '.join(sorted(genres))})")
        g = genres[style]
        seed = random.randint(1, 2**31 - 2) if seed is None else int(seed)
        quiet = log or (lambda *_: None)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            try:
                files = B.compose(g, 0, [seed], out=td / "songs", log=quiet)
            except Exception as ex:   # the composer's own failure, reported as such
                raise ComposerError(f"Abundant could not compose {style} seed {seed}: {ex}") from ex
            if len(files) != 1 or not Path(files[0]).exists():
                raise ComposerError(f"Abundant composed {len(files)} songs for seed {seed}, expected one")
            am = Path(files[0])
            track = B.produce(am, g, title, out=td / "track", seed=arrangement_seed, log=quiet)
            song = song_from_folder(track, self.identity, style, seed, arrangement_seed=arrangement_seed)
            song["extra"]["abundant"] = json.loads(am.read_text(encoding="utf-8"))
        song["extra"].get("source", {}).pop("song", None)   # a temporary path; the song itself is in extra
        return song


register(Abundant())
