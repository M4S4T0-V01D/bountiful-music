"""The seeded makers: one approved reference song per style, and new songs drawn from a seed in its band,
arrangement and mix.

Each maker is a script that keeps its state in module globals and parses its arguments at import, so it runs in a
subprocess with --ir and its output is read back. This adapter passes the song through unchanged; it never edits a
note.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from ..core import ir
from . import ComposerError, register

HERE = Path(__file__).resolve().parent.parent

MAKERS = {  # style: (script, what it makes)
    "skyport": ("skyport.py", "Skyport '97 (no seed), or a new song in its band, arrangement and mix"),
}


class Seeded:
    identity = "seeded"
    description = "seeded song makers: a reference song per style, and reproducible variations of it"

    def styles(self) -> list[str]:
        return sorted(MAKERS)

    def compose(self, style: str, seed: int | None = None, title: str | None = None, *, lmms: bool = False,
                python: str | None = None, timeout: float = 600) -> dict:
        if style not in MAKERS:
            raise ComposerError(f"the seeded composer has no style {style!r} (have: {', '.join(self.styles())})")
        script = HERE / MAKERS[style][0]
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "song.json"
            cmd = [python or sys.executable, str(script), "--ir", str(out)]
            if seed is not None:
                cmd += ["--seed", str(int(seed))]
            if title:
                cmd += ["--title", title]
            if lmms:
                cmd.append("--lmms")
            # the maker runs from its own folder so its neighbour modules (iowa_lead, paths) import
            r = subprocess.run(cmd, cwd=script.parent, capture_output=True, text=True, timeout=timeout)
            if r.returncode != 0 or not out.exists():
                raise ComposerError(f"{script.name} failed ({r.returncode}): {(r.stderr or r.stdout).strip()[-800:]}")
            try:
                song = ir.load(out)
            except ValueError as ex:
                raise ComposerError(f"{script.name} wrote an invalid song: {ex}") from None
        song["origin"]["style"] = style
        return song


register(Seeded())
