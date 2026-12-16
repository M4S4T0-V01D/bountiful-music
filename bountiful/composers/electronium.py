"""Electronium: a whole song from a Bounty. Style reasoning, form and motif (styles.py, motif.py), performed by the
Electronium machine under the operator's rules. The seed is the Bounty (a number or a word); the style is a style
from styles.py, "auto" (picked from the Bounty), or "legacy" (the original planner).

compose() calls electronium_song.song() as the CLI and the DAW do, into a temporary folder, and returns that track
as IR. Like the CLI, a styled song whose hook is too close to one under tracks/ is rewritten with a new salt; pass
novelty_max=1.0 to switch that off when a result must not depend on the library.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from . import ComposerError, register
from ._legacy import module, song_from_folder

DEFAULT_BOUNTY = "1969"   # electronium_song.py's default


class Electronium:
    identity = "electronium"
    description = "the Electronium: style, form and motif reasoning, performed by its machine from a Bounty"

    def styles(self) -> list[str]:
        return ["auto", "legacy"] + sorted(module("styles").STYLES)

    def compose(self, style: str, seed: int | str | None = None, title: str | None = None, *, key: str | None = None,
                bpm: float | None = None, length: str = "normal", reharm: float = 0.25, brief: str = "",
                seconds: float | None = None, form: str | None = None, motif: str | None = None, salt: int = 0,
                novelty_max: float = 0.85, log=None) -> dict:
        if style not in self.styles():
            raise ComposerError(f"the Electronium has no style {style!r} (have: {', '.join(self.styles())})")
        ES = module("electronium_song")
        bounty = DEFAULT_BOUNTY if seed is None else seed
        with tempfile.TemporaryDirectory() as td:
            try:
                track = ES.song(bounty, key, bpm, length, reharm, brief, title, out=Path(td) / "track",
                                log=log or (lambda *_: None), style=style, seconds=seconds, form=form, motif=motif,
                                salt=salt, novelty_max=novelty_max)
            except (ValueError, KeyError) as ex:
                raise ComposerError(f"the Electronium could not write Bounty {bounty} in {style}: {ex}") from ex
            src = json.loads((track / "source.json").read_text(encoding="utf-8"))
            # origin.style is the style the song was written in ("auto" resolves to one); the request is kept too
            song = song_from_folder(track, self.identity, src.get("style") or style, bounty, requested_style=style,
                                    **{k: src[k] for k in ("form", "salt") if src.get(k) is not None})
        return song


register(Electronium())
