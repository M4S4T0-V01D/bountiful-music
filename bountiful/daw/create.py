"""The DAW's create flow without Qt: compose a song through the composer registry, place it in a new track folder,
render it with the engine that made it, and export it.

Rendering never swaps engines. A folder whose song.json comes from a seeded maker is rendered by that maker; every
other folder, including all folders made before song.json existed, is rendered by build.render as before.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import build as B
from bountiful import composers
from bountiful.composers import seeded
from bountiful.core import ir
from bountiful.pipeline.master import PROFILES
from paths import DATA


class CreateError(RuntimeError):
    pass


def song_of(folder: Path) -> dict | None:
    """the folder's song.json, or None for a folder made without one"""
    p = Path(folder) / "song.json"
    if not p.exists():
        return None
    return ir.load(p)


def is_seeded(song: dict | None) -> bool:
    return bool(song) and song["origin"].get("composer") in seeded.MAKERS


def compose(identity: str, style: str, seed: int | None = None, title: str | None = None,
            profile: str | None = None) -> dict:
    """A new song from the registry. profile (streaming, club, loud) sets the loudness it masters to; None keeps
    the composer's own."""
    song = composers.get(identity).compose(style, seed, title or None)
    if profile:
        if profile not in PROFILES:
            raise CreateError(f"unknown loudness profile {profile!r} (known: {', '.join(PROFILES)})")
        if is_seeded(song):
            raise CreateError(f"{song['origin']['composer']} masters its own songs; leave the loudness as the song's")
        song["master"]["profile"] = profile
        song["master"].pop("target_lufs", None)
        if song.get("instruments") is not None:
            song["instruments"].setdefault("master", {})["target_lufs"] = PROFILES[profile]
    return song


def place(song: dict, root: Path | None = None) -> Path:
    """Write the song into a new folder under root (default: the tracks folder), named after its title; an
    existing folder is never reused, the name gets -2, -3, ... instead."""
    root = Path(root) if root else DATA / "tracks"
    base = B.slug(song["meta"].get("title") or "song")
    folder, n = root / base, 1
    while folder.exists():
        n += 1
        folder = root / f"{base}-{n}"
    # a seeded maker renders from its own settings; an instruments.toml would suggest otherwise
    return ir.to_track_folder(song, folder, instruments_toml=not is_seeded(song))


def render(folder: Path, bars: str | None = None, log=print) -> int:
    folder = Path(folder)
    song = song_of(folder)
    if not is_seeded(song):
        return B.render(folder, bars=bars, log=log)
    o = song["origin"]
    if bars:
        log(f"{o['composer']} renders whole songs only; use Render")
        return 1
    mid = folder / o["midi"]
    if mid.exists() and mid.read_bytes() != ir.to_midi(song):
        # the maker would write its own notes over the edited ones
        log(f"{mid.name} was edited since {o['composer']} made it; {o['composer']} renders from its seed and would "
            "replace the edits, so nothing was rendered")
        return 1
    script = seeded.HERE / seeded.MAKERS[o["composer"]][0]
    cmd = [sys.executable, "-u", str(script), "--out", str(folder)]
    if o.get("seed") is not None:
        cmd += ["--seed", str(int(o["seed"]))]
        if song["meta"].get("title"):
            cmd += ["--title", song["meta"]["title"]]
    if o.get("lmms"):
        cmd.append("--lmms")
    log(" ".join(cmd))
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}           # the log is read as UTF-8 on every platform
    p = subprocess.Popen(cmd, cwd=script.parent, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", env=env)
    for line in p.stdout:
        log(line.rstrip())
    return p.wait()


def export(folder: Path, song: dict | None = None) -> Path:
    """exports/<name>.song.json: the song as it is now (song, e.g. with the DAW's unsaved edits), else its
    song.json, else the folder read as IR"""
    folder = Path(folder)
    if song is None:
        song = song_of(folder) or ir.from_track_folder(folder)
    out = folder / "exports" / f"{folder.name}.song.json"
    out.parent.mkdir(exist_ok=True)
    tmp = out.with_suffix(".tmp")
    ir.save(song, tmp)
    shutil.move(tmp, out)
    return out


def describe(song: dict) -> str:
    o = song["origin"]
    bits = [song["meta"].get("title") or "untitled", f"{o.get('composer')}/{o.get('style')}"]
    if o.get("seed") is not None:
        bits.append(f"seed {o['seed']}")
    lufs = song["master"].get("target_lufs")
    if song["master"].get("profile") or lufs is not None:
        bits.append(f"{song['master'].get('profile') or ''} {'' if lufs is None else f'{lufs:g} LUFS'}".strip())
    return " · ".join(bits)


if __name__ == "__main__":
    print(json.dumps({k: c.styles() for k, c in composers.available().items()}, indent=1))
