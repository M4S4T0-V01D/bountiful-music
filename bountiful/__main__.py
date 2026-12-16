"""python -m bountiful: start the app, the same as bountiful/daw/main.py (which stays the launcher's entry point)."""
import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).resolve().parent / "daw" / "main.py"), run_name="__main__")
