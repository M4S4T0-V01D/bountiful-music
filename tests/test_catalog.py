#!/usr/bin/env python3
"""The catalog: the one-off song, album and tool scripts moved out of bountiful/ into catalog/. Each still imports,
still finds the repository root where it did, and the old bountiful/<name>.py path still works as an import and as a
script. Run: BOUNTIFUL_ENGINE=$PWD/renderer python -I tests/test_catalog.py"""
from __future__ import annotations

import ast
import importlib.util
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG, PACKAGE = ROOT / "catalog", ROOT / "bountiful"
PRELUDE = '_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "bountiful"))'
OPTIONAL = {"jazzhop_cover": "PIL"}   # scripts needing an optional dependency
# what the product and the records still import stays in bountiful/
KEPT = {"window_frost", "moss_radio", "orange_mound", "tr808_voice", "iowa_lead", "album_mezzanine", "album_mezzanine_v2",
        "house_song", "jungle174", "break_maker", "gamemusic", "timbre", "skyport"}


def names() -> list[str]:
    return sorted(p.stem for p in CATALOG.glob("*.py"))


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def run(code: str) -> str:
    return subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True,
                          cwd="/").stdout


def test_every_moved_script_has_a_stub_and_the_prelude():
    assert len(names()) >= 30
    for n in names():
        assert PRELUDE in (CATALOG / f"{n}.py").read_text(), n
        stub = (PACKAGE / f"{n}.py").read_text()
        assert f'"catalog" / "{n}.py"' in stub and len(stub.splitlines()) < 20, n
    assert not KEPT & set(names()), KEPT & set(names())


def test_the_prelude_sits_after_the_docstring_and_future_import():
    for n in names():
        body = ast.parse((CATALOG / f"{n}.py").read_text()).body
        i = next(k for k, node in enumerate(body) if isinstance(node, ast.Import) and node.names[0].asname == "_sys")
        assert all(isinstance(node, ast.Expr) or (isinstance(node, ast.ImportFrom) and node.module == "__future__")
                   for node in body[:i]), n


def test_each_script_imports_from_its_new_place_and_resolves_the_same_root():
    out = run(f"""
import importlib, sys
sys.path.insert(0, {str(CATALOG)!r})
for n in {names()!r}:
    try:
        m = importlib.import_module(n)
    except ModuleNotFoundError as ex:
        print(n, "missing", ex.name); continue
    print(n, getattr(m, "ROOT", None))
""")
    for line in out.splitlines():
        n, root = line.split(" ", 1)
        if root.startswith("missing"):
            assert OPTIONAL.get(n) == root.split()[-1], line
        else:
            assert root in ("None", str(ROOT)), line


def test_the_old_import_path_gives_the_moved_module():
    out = run(f"""
import sys
sys.path.insert(0, {str(PACKAGE)!r})
import sonora, night_signal, tidewater
print(sonora.__file__); print(tidewater.NS is night_signal if hasattr(tidewater, "NS") else "-")
print(sys.modules["sonora"] is sonora, callable(getattr(sonora, "smf", None)))
""").split("\n")
    assert out[0] == str(CATALOG / "sonora.py"), out
    assert out[2] == "True True", out


def test_the_old_script_path_still_runs_the_script():
    # melody_metrics is a read-only tool: run through the stub, it must print the same table as from catalog/
    import mido
    with tempfile.TemporaryDirectory() as td:
        mid, f = Path(td) / "line.mid", mido.MidiFile(ticks_per_beat=480)
        t = mido.MidiTrack(); f.tracks.append(t)
        for p in (60, 62, 64, 67, 65, 64, 62, 60) * 4:
            t += [mido.Message("note_on", note=p, velocity=90, time=0), mido.Message("note_off", note=p, time=240)]
        f.save(mid)
        outs = [subprocess.run([sys.executable, "-I", str(d / "melody_metrics.py"), str(mid)], capture_output=True,
                               text=True, cwd="/") for d in (PACKAGE, CATALOG)]
    assert all(r.returncode == 0 for r in outs), [r.stderr[-300:] for r in outs]
    assert outs[0].stdout == outs[1].stdout and "score" in outs[0].stdout


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok    {name}")
            except Exception as ex:
                fails += 1
                import traceback
                traceback.print_exc()
                print(f"FAIL  {name}: {ex}")
    sys.exit(1 if fails else 0)
