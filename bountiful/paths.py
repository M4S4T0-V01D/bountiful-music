"""Where things live. The code (this repo, or its installed clone in ~/.local/lib/bountiful/app) is separate from the
music: tracks, songs, albums, sessions, samples, friends and taste live in the data folder, so updating the app never
touches them.

  ~/.config/bountiful/config.toml   (Windows: %APPDATA%\\Bountiful, macOS: ~/Library/Application Support/Bountiful)
    data   = "~/Documents/Projects/bountiful-music"     # the music (default: the repo itself when run from source)
The environment variable BOUNTIFUL_DATA overrides the file. The renderer is Bountiful's own, in renderer/;
BOUNTIFUL_ENGINE points at another copy for development. An `engine` key in older config files is ignored (with a
warning), because it named the intelligent-jungle project the renderer used to be copied from. PY runs the
renderer: the engine's own .venv when it has one, else the Python running the app.
"""
from __future__ import annotations

import os
import sys
import tomllib
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
REPO = "M4S4T0-V01D/bountiful-music"   # GitHub: releases of the app and the sound packs
APPIMAGE = os.environ.get("APPIMAGE")   # set by the AppImage runtime: this copy runs from a read-only image
if sys.platform == "win32":
    CONFIG_DIR = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Bountiful"
elif sys.platform == "darwin":
    CONFIG_DIR = Path.home() / "Library" / "Application Support" / "Bountiful"
else:
    CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "bountiful"
CONFIG_FILE = CONFIG_DIR / "config.toml"


def config() -> dict:
    try:
        return tomllib.loads(CONFIG_FILE.read_text())
    except (FileNotFoundError, tomllib.TOMLDecodeError):
        return {}


def _p(s) -> Path:
    return Path(os.path.expanduser(str(s)))


def _data() -> Path:
    c = config()
    if os.environ.get("BOUNTIFUL_DATA"):
        return _p(os.environ["BOUNTIFUL_DATA"])
    if c.get("data"):
        return _p(c["data"])
    if (CODE / "tracks").exists():
        return CODE
    return Path.home() / "Music" / "Bountiful"


BUNDLED = CODE / "renderer"


def _engine() -> Path:
    old = config().get("engine")
    if old and _p(old).resolve() != BUNDLED.resolve():
        print(f"bountiful: ignoring engine = {old!r} in {CONFIG_FILE}: the renderer is Bountiful's own "
              f"({BUNDLED}); set BOUNTIFUL_ENGINE to use another copy", file=sys.stderr)
    dev = os.environ.get("BOUNTIFUL_ENGINE")
    if dev:
        if not (_p(dev) / "studio" / "render_midi.py").exists():
            raise SystemExit(f"BOUNTIFUL_ENGINE={dev} has no studio/render_midi.py")
        return _p(dev)
    return BUNDLED


def _python(engine: Path) -> Path:
    venv = engine / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    return venv if venv.exists() else Path(sys.executable)


DATA = _data()
ENGINE = _engine()
PY = _python(ENGINE)
TRACKS, SONGS, SESSIONS = DATA / "tracks", DATA / "songs", DATA / "sessions"
SAMPLES = DATA / "samples" if (DATA / "samples").is_dir() else CODE / "samples"   # not in git: it lives with the data


def _load_share():   # the bundled renderer's LMMS lookup (per platform), so the app and the renderer agree
    import importlib.util
    spec = importlib.util.spec_from_file_location("_bountiful_lmms_share", BUNDLED / "engine" / "share.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def bundled_engine(module: str):
    """engine.<module> from the bundled renderer, under its own package name, so it can't clash with a configured
    engine already imported as `engine`"""
    import importlib
    import importlib.util
    name = "_bountiful_engine"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, BUNDLED / "engine" / "__init__.py",
                                                      submodule_search_locations=[str(BUNDLED / "engine")])
        pkg = importlib.util.module_from_spec(spec)
        sys.modules[name] = pkg
        spec.loader.exec_module(pkg)
    return importlib.import_module(f"{name}.{module}")


_share = _load_share()
find_lmms = _share.find_lmms
find_libfluidsynth = _share.find_libfluidsynth
LMMS_SAMPLES = _share.SAMPLES
FONT_DIRS = ("/usr/share/fonts", "/usr/local/share/fonts", "~/.local/share/fonts", "~/.fonts", "/Library/Fonts",
             "/System/Library/Fonts", "~/Library/Fonts", os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts"))


def font(name: str, size: int):
    """A PIL font by file name (e.g. "DejaVuSans-Bold.ttf") from the system font folders, else PIL's default."""
    from PIL import ImageFont
    for d in FONT_DIRS:
        hit = next(_p(d).rglob(name), None) if _p(d).is_dir() else None
        if hit:
            return ImageFont.truetype(str(hit), size)
    return ImageFont.load_default(size)


def _toml_val(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def save_config(**changes):
    """Merge changes into the config file (one level of tables, e.g. lab={"last": ...})."""
    c = config()
    for k, v in changes.items():
        c[k] = {**c.get(k, {}), **v} if isinstance(v, dict) else v
    lines = [f"{k} = {_toml_val(v)}" for k, v in c.items() if not isinstance(v, dict)]
    for k, v in c.items():
        if isinstance(v, dict):
            lines += ["", f"[{k}]"] + [f"{a} = {_toml_val(b)}" for a, b in v.items()]
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text("\n".join(lines) + "\n")
