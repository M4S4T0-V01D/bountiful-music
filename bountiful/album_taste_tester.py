"""Moved to catalog/album_taste_tester.py; this keeps the old path working (as a script and as an import)."""
import importlib.util
import runpy
import sys
from pathlib import Path

_NEW = Path(__file__).resolve().parent.parent / "catalog" / "album_taste_tester.py"
if __name__ == "__main__":
    sys.argv[0] = str(_NEW)
    runpy.run_path(str(_NEW), run_name="__main__")
else:
    _spec = importlib.util.spec_from_file_location(__name__, _NEW)
    _mod = importlib.util.module_from_spec(_spec)
    sys.modules[__name__] = _mod
    _spec.loader.exec_module(_mod)
