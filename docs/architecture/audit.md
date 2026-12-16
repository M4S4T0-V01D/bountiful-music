# Repository audit (December 2026, baseline cc50385)

Static numbers come from `python3 -I tools/audit.py --json out.json`. The script parses the code without importing it,
so you can re-run it after each migration phase and compare the results.

| measure | value |
|---|---|
| product modules (bountiful/, renderer/, renderer/studio/) | 147, 45,943 lines |
| tests / tools / scripts | 31 files |
| `__main__` entry points | 68 |
| `sys.path` edits | 99 in 75 files |
| import cycles (module level) | 0 |
| function names defined in 2+ files | 234 |
| … with an identical body in 3+ files | 40 |
| modules the DAW reaches | 45 (tkinter through `midi_studio`) |
| modules reachable from tests | 79 / 147 |

## 1. Dependency relationships

The code runs as a flat module namespace. `bountiful/`, `renderer/` and `renderer/studio/` are put on `sys.path` (by
`daw/main.py`, `build.py`, `lmms_tracks.py` and 70+ scripts), so `import build` resolves to `bountiful/build.py` and
`from engine import render` resolves to `renderer/engine`. There is no `bountiful/__init__.py` and no pyproject.toml.

These are the most-imported modules, and they form the real core:

| module | importers | role |
|---|---|---|
| `paths` | 38 | code, data, config and engine locations; per-OS config dirs |
| `lmms_tracks` | 22 | `make(SPEC)`: the Abundant track-script pipeline |
| `synthesis.engine_api` | 18 | base API for the synthesis engines |
| `engine` (renderer) | 18 | the Intelligent Jungle engine: score, render, master, export |
| `electronium` | 15 | style/form/motif composer |
| `build` | 15 | Abundant skeleton → producer → instruments → render |
| `render_midi` | 14 | renders a MIDI file with an instruments.toml map |
| `producer` | 14 | arrangement and production on an Abundant skeleton |
| `electronium_song` | 14 | Electronium → track folder |

`paths.ENGINE` picks the renderer at run time. It reads `engine = …` from `~/.config/bountiful/config.toml`, or else
uses the bundled `renderer/`. On the development machine it points at the separate `intelligent-jungle` checkout,
while `renderer/` is a copy synced by `scripts/sync-renderer.sh`. **The renderer therefore has two sources of truth.**
*Resolved 2026-12-16: `renderer/` is the only source of truth; the config key is ignored and the sync script is
gone.*

External packages: numpy, scipy, soundfile, pyloudnorm, mido, mutagen, sounddevice, PySide6, py_mini_racer (Abundant's
JS composer), PIL and matplotlib (analysis scripts only). External programs called through subprocess: fluidsynth,
ffmpeg, lmms, git (updater), and the system Python (the Tk studio).

## 2. Circular imports

There are none at module level. The only candidate was `electronium_song ↔ operator_`, and it is not a real cycle:
`operator_.py:227` imports `electronium_song` inside its `if __name__ == "__main__"` block. Many modules import lazily
inside functions to avoid start-up cost (for example `skyport.render_lmms` → `lmms_sounds`), and those imports are
listed separately as `lazy_imports` in the JSON.

## 3. Duplicate functions

Most duplication comes from the one-off single scripts, each written as a self-contained copy of the previous one:
sonora, ninth_street, sapporo, paper_lanterns, lighthouse_late, midnight_mix, window_frost and skyport.

| helper | files / identical | what it is |
|---|---|---|
| `db` | 10 / 9 | dB → linear gain |
| `filt` | 10 / 6 | Butterworth SOS filter |
| `true_peak_db` | 8 / 7 | 4× oversampled peak |
| `vlq`, `chunk`, `smf`, `tempo_track`, `stem_track` | 7 / 7 | hand-rolled SMF writer |
| `render` | 23 / 6 | per-stem fluidsynth render (the 23 include unrelated `render`s) |
| `note`, `cc`, `bend`, `pedal`, `slide` | 7–21 / 6–7 | event builders into module globals |
| `duck`, `place`, `env`, `section_at`, `sec_time` | 8 / 6 | sidechain and timeline helpers |
| `room`, `tape`, `wow`, `vinyl`, `sos` | 6–7 | lo-fi colour FX |
| `load` | 20 / 6 | sample loader (mono, resampled, normalised) |
| `zyn`, `sub_stem`, `beat_stem`, `sub_pitch`, `sub_ride` | 6 | jazz-hop stem builders |

The bodies are identical, but nearly all of them read module globals (`SR`, `N`, `BPM`, `PPQ`, `rng`). So these helpers
can't simply be imported from one shared copy. Consolidation has to pass those values in as parameters and must keep
the order of random draws exactly the same, or the songs change.

The synthesis engines share a base API through `synthesis.engine_api` (`state`, `init_state`, `load_state`, `synth`,
`alive`). This is intentional polymorphism, not duplication.

## 4. Song-generation entry points

The three generator families have no shared interface. Each one writes a track folder in its own way.

| family | entry | how it is driven | output |
|---|---|---|---|
| Abundant Music (procedural) | `composer.py` (mini-racer + `vendor/abundant-music`), `build.py`, `lmms_tracks.make(SPEC)` | `genres/*.toml` + per-track scripts | track folder via `render_midi` |
| Electronium (style/form/motif) | `electronium.py`, `electronium_song.py`, `batch.py`, `live.py`, `gamemusic.py`, `operator_.py`, `intent.py` | `styles.py` + intent text | track folder via `render_midi` |
| Seeded makers (reproducible genre variation) | `skyport.py` | `--seed --title --dry --lmms`, argparse at import | own MIDI, own fluidsynth/LMMS render and master |
| Song Spec records | `songspec.py`, `songspec_beats.py` | `records/*.toml` | track folder; beats via a `RENDERERS` allow-list (`window_frost.mix`) |
| Jungle engine | `renderer/engine` (`Score`), `jungle174`, `jungle_song`, `jungle_soul`, `pixel_*`, `void_sting` | per-script | `engine.render` + `engine.master` |
| One-off singles | sonora, ninth_street, sapporo, paper_lanterns, lighthouse_late, midnight_mix, tidewater, undertow, ramparts, lobby_*, darkwave_ep, dirty_house, phonk_song, fusion_song, … | module-level script | own render and master |

The DAW (`daw/main.py`) loads any track folder through `daw/model.py` (`load(folder)`: MIDI + instruments.toml +
render_info.json + mixer.json). The track folder is the only contract that every generator honours today.

Thirty modules are leaf scripts: nothing imports them, and they exist to make one record. Each is a record of an
approved song.

## 5. Renderer interfaces

Four render paths exist, and each has its own gain staging:

1. **`render_midi.render(midi, cfg, base, out_dir, stem_dir, bars)`**, driven by instruments.toml. Each part goes to
   LMMS (`engine/lmms.py`), an engine pyvoice, or the native sampler/SF2 path (`engine/native.py`: `can_play`, `sf2`,
   `sampler`, `render_parts`). Abundant, Electronium, Song Spec and the DAW all use it.
2. **`engine.render.render(score, out_dir)` + `engine.master(premaster, cfg)`**, the Intelligent Jungle engine on its
   own `Score` (bpm, sections, notes, drum_hits, layer_hits, fx_events). The `Score` type is jungle-specific.
3. **Per-script fluidsynth CLI + numpy FX**: each stem is a one-track SMF rendered by `fluidsynth -F`, then a numpy
   mix and master. Skyport and the jazz-hop singles use this path.
4. **`songspec_beats.RENDERERS`**: an allow-list of named script mix functions.

Export helpers sit in `engine/export.py` (`write_audio`, `mp3`, `write_midi`, `write_lmms`, `analyse`). Skyport and
the singles call ffmpeg directly instead.

Loudness targets vary by path, and none of these differences are documented as intent:

| path | integrated | true peak |
|---|---|---|
| skyport | −11 LUFS | ≤ −1.0 dBTP |
| jazz-hop singles, window_frost | −14 | ≈ −1 |
| `genres/jp-fusion` | −11 | — |
| record moss-radio | −14 | −1 |
| record orange-mound-fog | −10 | — |
| jungle (jungle174 etc.) | ≈ −10 (ceiling keys) | — |

Known gain-staging defect: LMMS-rendered parts arrive 3–7.5 dB below pyvoice and native parts in `render_midi`.
Skyport hides the gap because it normalises every stem to a LUFS target (`LEVELS`) before mixing.

## 6. Legacy compatibility dependencies

- **tkinter in the shipped app.** `renderer/studio/midi_studio.py` imports tkinter at module level (lines 21–25). The
  DAW reaches it only because build, daw.lab, electronium_song, lineage, lmms_sounds, lmms_tracks and studio do
  `from midi_studio import to_toml`. `to_toml` (line 66) is a pure instruments.toml writer. `bountiful/app.py` (the
  old Tk front end) is used only by `tests/smoke_app.py`. AppImage and bundles keep tkinter for this reason alone
  (`scripts/appimage.sh:41`, `scripts/bundle.py:91`).
- **Launcher path.** `bountiful/daw/main.py` is hard-coded in `install.sh:77`, `scripts/appimage.sh:65`,
  `scripts/bundle.py:200,262` and `bountiful/updater.py:243`. Installs update with `git pull`, so that file must stay
  (at least as a shim) for as long as old installs exist.
- **Engine location.** The config key `engine = …` in `config.toml` points at an external checkout, so the bundled
  `renderer/` can drift from what the developer hears.
- **Track folder format.** `<slug>.mid`, `instruments.toml` ([meta]/[mix]/[master]/[sends.*]/[tracks.*] plus
  [[automation]]), `render_info.json`, `mixer.json`, `stems/`, `exports/`. It has no version field.
- **Sound packs.** `packs-v1` tag; `packs.py`/`setup_check.py`. Sample paths are resolved through `paths.SAMPLES` and
  `paths.LMMS_SAMPLES`.

## 7. Test coverage

The tests are plain scripts with their own runners (no pytest). CI runs `setup packs songspec record_desk native
composer export`, then `updater` and `app`. Baseline (all passing, 2026-12-16): intent 6, composer 4, variety 12,
songspec 22, record_desk 16, export 1, electronium 21, ecosystem 28, lmms_sounds 6, native 5, skyport 4,
synthesis_project 8, gamemusic 8, app 5, synths 10, synthesis 28, plus updater/packs/setup.

Static reach covers 79 of 147 modules. These are not reached:

- all of `daw.*` (test_app drives it in a subprocess, which the static scan cannot see)
- the synthesis engines beyond the shared API
- `synths.*`
- the jungle and pixel scripts
- every one-off single except skyport

There is no audio-level regression test anywhere. `test_skyport` pins only the MIDI md5 (`79ff9de4…`) and the
seed behaviour.

## 8. Packaging and distribution assumptions

- `install.sh` clones the repository, creates a venv at `~/.local/lib/bountiful/venv`, and writes a launcher that
  runs `daw/main.py`. Updates use `git pull` (`updater.py`).
- The AppImage and the Windows/macOS bundles (`scripts/appimage.sh`, `scripts/bundle.py`) contain `git archive HEAD`
  plus a uv-managed Python 3.13. The app is copied in, not pip-installed, so a package import needs either
  `sys.path` setup in the launcher or a `.pth` file.
- `paths.CODE` is the parent of `bountiful/`. Data, genres, records and vendor files are located relative to it.
- A top-level `synthesis/` directory (demos) has the same name as the `bountiful/synthesis` package. The package wins
  today only because of the order of entries on `sys.path`.
- Linux, Windows and macOS are all built in CI (`.github/workflows/build.yml`). The licence is GPL-3.0.
