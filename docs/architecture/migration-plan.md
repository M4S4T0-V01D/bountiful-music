# Migration plan

Goal: one platform where a user picks a genre, a composition style (composer) and a seed, then generates, edits,
renders, masters and exports a record. Every song already made remains reproducible.

The three generator families keep their own algorithms and share the infrastructure around them:

| composer identity | approach | today |
|---|---|---|
| `abundant` | procedural / algorithmic | composer.py + build.py + producer.py |
| `electronium` | style reasoning, form, motif | electronium.py + electronium_song.py |
| `seeded` | controlled, reproducible genre variation | skyport.py (the reference) |

The shared parts are a Song IR, a composer registry, the render/mix/master pipeline, MIDI and audio utilities, the
loudness rules and packaging.

## Rules for every phase

- Before any code is consolidated, a test pins its current behaviour: MIDI md5, plan JSON, DSP output hashes, or an
  audio null test.
- When a phase ends, the app starts, the DAW opens a track, and at least one composer produces a rendered song.
- No engine is substituted silently. When a sound, instrument or level changes, a versioned migration and a test
  come with it.
- Songs, scripts and exports are moved or wrapped, never deleted or overwritten.
- `bountiful/daw/main.py` stays the launcher path.

## Progress

| phase | state |
|---|---|
| P0 | done; the slow render fingerprint landed with P3 (`tests/fingerprints/skyport-97.json`) |
| P1 | done: `bountiful.core` (midi, dsp, instruments, ir), `pyproject.toml`; 75 of 76 local songs round-trip byte for byte through the IR, and the remaining one (kosmodrom) keeps every note and tick |
| renderer | `renderer/` is Bountiful's own (2026-12-16): no sync from intelligent-jungle, config `engine` ignored |
| P2 | done: `bountiful.composers` with the seeded composer; Skyport `--ir`; tests/test_composers.py |
| P3 | done: `bountiful.pipeline` (mix, master), loudness profiles, opt-in gain staging; Skyport renders byte-identical through it |
| P4 | done: `abundant` and `electronium` composers (genre id / Electronium style; seed / Bounty); both give MIDI byte-identical to their legacy paths (tests/test_composers.py) |
| P5 | done: 32 one-off song, album and tool scripts in `catalog/`, stubs at their old paths (tests/test_catalog.py) |
| P6 | done: the app writes instruments.toml with `core.instruments.to_toml`; nothing it ships imports tkinter (tests/test_app.py) |
| P7 | done, narrowed (see Decisions): dead `sys.path` edits removed, `python -m bountiful`, the `synthesis` name guarded by a test |
| P8 | done: a Compose tab (any composer, style, seed, loudness) and Edit → Undo/Redo over IR snapshots; render goes to the engine that made the song (tests/test_create.py) |
| P9 | done except the tag: CI runs the new tests (`build.yml`), CHANGELOG.md has 0.4.0; tag `v0.4.0` waits for the owner |

## Phases

### P0: characterisation tests

- `tests/test_core_baseline.py` pins the duplicated helpers (`vlq`/`chunk`/`smf`, `db`, `filt`, `true_peak_db`,
  `env`, `duck`) against their existing copies in skyport and the singles, using fixed inputs and hashed outputs.
- `test_skyport` adds md5s for seeds 1, 5, 17 and 24 alongside the unseeded md5.
- An opt-in slow test (`BOUNTIFUL_SLOW=1`) renders Skyport and stores LUFS, true peak and per-section LUFS as a
  fingerprint.

### P1: package skeleton, core utilities, Song IR v1

- `pyproject.toml` (GPL-3.0, Python ≥ 3.11, existing dependencies) and `bountiful/__init__.py`.
- `bountiful/core/`: pure functions with no module globals. Sample rate, PPQ and similar values are passed in.
  - `core.midi`: an SMF writer that is byte-compatible with the script writers.
  - `core.dsp`: db, filt, env, duck, true peak, loudness and level.
  - `core.instruments`: a copy of midi_studio's `to_toml`; `test_core_baseline` keeps the two outputs equal. (It was
    a copy because `scripts/sync-renderer.sh` overwrote `renderer/`. Since `renderer/` became Bountiful's own,
    midi_studio may delegate to it.)
- `core.ir` (`bountiful/core/ir.py`): Song IR v1. It lives inside `core` so it can import `core.midi` relatively under
  both the flat and the package import. A versioned JSON document holding meta, timing, sections, parts (notes and
  controllers in integer ticks), non-MIDI layers, instrument assignment, mix and master. It also provides `to_midi`
  (byte-identical to Skyport's writer), `from_midi`, a `from_track_folder` importer for legacy folders, and a
  `migrate()` chain keyed on `ir_version`. Times are ticks, not beats, so import → export is exact.

### P2: composer interface; Skyport is the first seeded maker

- `bountiful/composers/`: the `Composer` protocol (`identity`, `styles()`, `compose(style, seed, title) -> Song`) and a
  registry.
- Skyport gains `--ir out.json`. The seeded composer runs it in a subprocess, because Skyport's state lives in module
  globals. The composer adapter must not change a note. Proof: `ir.to_midi(song)` gives the same md5 as
  `skyport --dry` for the unseeded song and for several seeds.

### P3: shared render, mix and master pipeline

- `bountiful/pipeline/`: render (fluidsynth, LMMS, native), mix (levels, sends, groups) and master (loudness target,
  limiter, true-peak ceiling), all driven by the IR.
- Skyport's mix and master move here as the `skyport` master profile. Proof: a null test against Skyport's own render
  (opt-in, slow).
- Gain staging: stems are levelled to target LUFS before the mix, which closes the LMMS 3–7.5 dB gap. This is opt-in
  per song through an IR field, so existing renders keep sounding the same.
- Loudness targets become named profiles (`streaming -14`, `club -11`, `loud -10`). Each song states its profile, and
  legacy songs keep their current values.

### P4: Abundant and Electronium adapters

- Both are registered as composers that emit IR (through the legacy track folder → IR importer). Their algorithms are
  unchanged. The existing determinism tests remain the guard.

### P5: one-off scripts go to `catalog/`

- Each single gets a fingerprint test (MIDI md5, or plan) before it moves. The move is `git mv`, plus a stub at the
  old path that runs the new location.
- The duplicated helpers are replaced with `core` calls one script at a time, only where the fingerprint stays equal.

### P6: tkinter leaves the shipped DAW path

- The DAW imports `core.instruments.to_toml`. midi_studio stays as an optional Tk tool. AppImage and bundles drop
  tkinter once nothing on the DAW path needs it.

### P7: package imports

- Modules move to `bountiful.*` imports, and the `sys.path` edits are removed group by group. `daw/main.py` stays as
  a shim. Bundles get a `.pth` file. The top-level `synthesis/` demos directory is renamed to remove the name
  collision.

### P8: DAW create flow

- New Song: Composer → Style → Seed → preview → render → master → export, all through the registry and pipeline.
  Undo/redo for edits, using IR snapshots.

### P9: release

- CI runs the new tests. Changelog, version bump, then tag and push once the owner approves.

## Decisions

- 2026-12-16: `renderer/` is Bountiful's own renderer and the only source of truth. intelligent-jungle no longer
  feeds it.
- 2026-12-16: the DAW reads MIDI with `core.midi.read` (the singles' bank select CC0 = 128 made mido refuse them), and
  Save rewrites only the notes of a loaded file, keeping channels, programs, banks and controllers
  (`tests/test_daw_model.py`).
- 2026-12-16: loudness targets are named profiles (`streaming -14`, `club -11`, `loud -10`, `skyport -11`) in
  `pipeline.master`. A song's own `master.target_lufs` wins; an unknown profile name is an error, never a fallback.
- 2026-12-16: gain staging is opt-in per song (`[mix] gain_stage_lufs` in instruments.toml, `mix.gain_stage_lufs` in
  the IR). `render_midi` levels each non-drum stem before its effects, so `gain_db` and `stem_trim_db` still apply.
  Songs without the field render exactly as before.
- 2026-12-16: Skyport mixes and masters through `bountiful.pipeline`. A null test rendered all 23 stems, the master,
  the MIDI and the mp3 byte-identical to the previous code. `skyport.py --out DIR` renders into a scratch folder so
  checks never overwrite `tracks/`.
- 2026-12-16: the Abundant and Electronium composers run their legacy code in-process (`composers/_legacy.py` puts
  the flat modules on `sys.path` until P7) into a temporary folder and return it as IR; nothing is written under
  `tracks/`. What the folder held beyond the IR is kept in `extra`: the composer's raw `.am.json` (for pin/reroll),
  `electronium.toml`, `checks.json`, `notes.txt`. Abundant with no seed draws one and records it in `origin.seed`;
  Electronium with no seed uses the CLI's Bounty 1969. Electronium keeps its novelty guard (which reads the library);
  `novelty_max=1.0` makes a result independent of it.
- 2026-12-16: P5 moves the scripts without rendering them. They have no dry mode and write straight into `tracks/`,
  so a before/after render would overwrite songs. The proof is static: each moved file differs from its original
  by exactly a three-line prelude that puts `bountiful/` on `sys.path`. `catalog/` is top level, so
  `Path(__file__).parent.parent` still resolves to the repository root. tests/test_catalog.py checks that every
  script imports from its new place, that the old `bountiful/<name>.py` stub gives the moved module as an import
  and runs it as a script, and that a read-only tool prints the same output both ways. Scripts the app or a
  record still imports stay in `bountiful/`: window_frost, moss_radio, orange_mound, tr808_voice, iowa_lead,
  album_mezzanine(_v2), house_song, jungle174 and break_maker. Folding their duplicated helpers into `core` is
  deferred until they can be rendered into a scratch folder.
- 2026-12-16: P6 keeps tkinter in the AppImage and bundles. The DAW's "Open in MIDI Studio" starts the Tk MIDI
  Studio with the bundled Python, so removing Tk would remove that feature. The app itself no longer imports
  tkinter: its eight `from midi_studio import to_toml` imports now use `core.instruments.to_toml`, which writes
  the same bytes for every library song (test_core_baseline). If a Python has no Tk, the menu item says so
  instead of starting a process that would fail. tests/test_app.py runs the window with tkinter made
  unimportable. `bountiful/app.py`, the old Tk front end, is still there for anyone who launches it.
- 2026-12-16: P7 is narrower than planned. Done: the seven function-local `sys.path` inserts that only served
  `midi_studio.to_toml` are gone; every module that imports `render_midi` still reaches it (checked per module).
  `python -m bountiful` starts the app, and `daw/main.py` stays the launcher's entry point. Not done:
  - Converting every flat import to `bountiful.*`. It would touch nearly every module and break every documented
    `python bountiful/<name>.py` command and the DAW's script subprocesses, and users would get nothing new.
    What remains is mostly each module making its own folder importable, which is harmless. `composers/_legacy.py`
    stays the one bridge from the package to the flat modules.
  - Renaming the top-level `synthesis/` folder. It is the dev data folder (`paths.DATA / "synthesis"`: Lab
    projects, presets, demos), so a rename would mean migrating user data. There is no actual clash: it has no
    `__init__.py`, so the regular package `bountiful/synthesis` always wins, and tests/test_packaging.py checks that.
  - A `.pth` file for the bundles. Their launcher runs `daw/main.py`, which sets the paths itself.
  - Adding `bountiful.composers` to the pyproject packages. It needs the flat modules, which are not packaged.
- 2026-12-16: P8. The Compose tab writes each new song into a new folder (`create.place`: `<slug>`, `<slug>-2`, …),
  with a `song.json` next to the MIDI. `ir.to_track_folder` refuses any folder that isn't empty. Render dispatches
  on that `song.json`. A seeded maker's song (skyport) is rendered by the maker from its seed (`--out` the folder),
  and only while the MIDI is unedited; the maker would write its own notes over the edits, so the render is
  refused instead. A seeded maker has no preview. Every other folder, including every folder made before
  `song.json`, renders through `build.render` exactly as before. The loudness choice sets `master.profile` and
  `[master] target_lufs`, never the notes, and seeded songs keep their own. The New song tab (Electronium,
  with brief and operator) stays as it was.
- 2026-12-16: undo/redo keeps one Song IR snapshot per finished edit (`daw/history.py`, 200 steps). A snapshot
  is the file Save would write (`Track.snapshot`), so restoring it can't lose channels, programs or controllers.
- 2026-12-16: fixed `synthesis.engines` turning into the subpackage once anything imported an engine module
  directly (`build.genres` imports breakforge), which broke the Sound lab after an Abundant song. The package now
  loads the subpackage before defining `engines()` (tests/test_packaging.py).
