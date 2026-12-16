# Changelog

Versions come from the `vX.Y.Z` tags. Notes for 0.3.0 and earlier are on the GitHub releases page.

## 0.4.0 (unreleased)

Bountiful now has one shared core under all of its composers. Existing songs, seeds and renders stay as they were.

### New

- **Compose tab.** Write a new song with any composer (Abundant, Electronium or the seeded makers). Pick a style, a
  seed and a loudness, then preview, render and export it. Each song goes into a new folder; nothing is ever written
  over an existing one.
- **Undo and redo** for note edits (Edit menu, Ctrl+Z / Ctrl+Shift+Z).
- **Export song** (File menu) writes the open song, including unsaved note edits, as Song IR:
  `exports/<name>.song.json`.
- **Loudness profiles**: streaming (-14 LUFS), club (-11) and loud (-10). A song that sets its own target keeps it.
- **Seeded songs**: `skyport.py --seed N` writes new songs in Skyport '97's band, arrangement and mix. Without a
  seed it stays Skyport '97, note for note.
- **LMMS sounds tab**: browse and hear the LMMS presets and synths, and give one to a part.
- **Styles, forms and a motif writer** for Electronium songs.
- `python -m bountiful` starts the app.

### Changed

- `renderer/` is Bountiful's own renderer. The `engine` config key is ignored and nothing syncs it from another
  project.
- Abundant, Electronium and Skyport share one MIDI, instrument and mix/master core (`bountiful.core`,
  `bountiful.pipeline`) and one composer interface (`bountiful.composers`). Their songs are byte-identical to
  before.
- Gain staging is opt-in per song (`[mix] gain_stage_lufs`). Songs without it render exactly as before.
- One-off song, album and tool scripts moved to `catalog/`. Stubs at the old paths still run them.
- The app no longer needs Tkinter. The old Tk front end (`bountiful/app.py`) is still in the source tree.
- New songs get a `song.json` (Song IR v1) next to their MIDI.

### Fixed

- The DAW opens the jazz-hop singles: MIDI is read with the built-in reader, which accepts bank select 128. Saving
  note edits keeps every channel, program, bank and controller.
- The Sound lab no longer breaks after an Abundant song has been made in the same session.
- A seeded song whose MIDI was edited is not re-rendered from its seed, which would replace the edits; the render
  says so instead.
- On Windows, song text files (notes, instrument maps) are written as UTF-8 like on Linux and macOS. Files from
  earlier Windows builds still open.
