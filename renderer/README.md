# renderer

Bountiful's renderer: `engine/` (score, native sf2/sample playback, LMMS, mastering, export), `studio/render_midi.py`
(renders a track folder), `studio/midi_studio.py` (instrument maps), `presets/` and `profiles/`.

It began as a copy of the intelligent-jungle project's renderer and has been developed here since (native playback,
zero-install export, cross-platform paths). This folder is the source of truth: change it here, with tests. Nothing
copies into it any more. paths.py always uses it; `BOUNTIFUL_ENGINE` points at another copy for development only.
