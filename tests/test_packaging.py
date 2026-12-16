#!/usr/bin/env python3
"""Packaging: pyproject.toml lists the same dependencies as requirements.txt (which the installers use), and
bountiful.core imports both as a package and flat, the way the scripts import it.
Run: python -I tests/test_packaging.py"""
from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_dependencies_match_requirements():
    proj = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    declared = set(proj["dependencies"]) | {d for ds in proj["optional-dependencies"].values() for d in ds}
    reqs = {ln.strip() for ln in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.startswith("#")}
    assert declared == reqs, (declared ^ reqs)
    assert proj["license"] == "GPL-3.0-or-later" and proj["requires-python"] == ">=3.11"


def test_core_imports_as_package_and_flat():
    code = ("import sys; sys.path[:0] = [{root!r}, {root!r} + '/bountiful']\n"
            "from bountiful.core import ir as a, midi\n"
            "from core import ir as b\n"
            "assert a.to_midi(a.new('x')) == b.to_midi(b.new('x'))\n"
            "assert 'tkinter' not in sys.modules and 'PySide6' not in sys.modules\n")
    subprocess.run([sys.executable, "-I", "-c", code.format(root=str(ROOT))], check=True)


def test_synthesis_is_always_the_package():
    # the repository root holds a synthesis/ data folder (the Lab's demos); the app puts the root on sys.path ahead
    # of bountiful/, and the regular package must still win over that namespace folder
    code = (f"import sys; sys.path[:0] = [{str(ROOT)!r}, {str(ROOT / 'bountiful')!r}]\n"
            "import synthesis; print(synthesis.__file__)\n")
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == str(ROOT / "bountiful" / "synthesis" / "__init__.py"), out


def test_engines_stays_a_function_after_an_engine_is_imported():
    # build.genres imports synthesis.engines.breakforge; that must not turn synthesis.engines into the subpackage
    code = (f"import sys; sys.path[:0] = [{str(ROOT)!r}, {str(ROOT / 'bountiful')!r}]\n"
            "import synthesis as S\n"
            "from synthesis.engines import breakforge\n"
            "assert callable(S.engines) and len(S.engines()) == 11, S.engines\n")
    subprocess.run([sys.executable, "-I", "-c", code], check=True)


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
