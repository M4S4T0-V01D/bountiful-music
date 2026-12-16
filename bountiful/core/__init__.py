"""Shared building blocks for every composer and renderer: MIDI writing, DSP helpers and instrument maps.

Nothing in here keeps module state. Sample rate, PPQ and tempo are always passed in, so the same functions serve
the seeded makers, the one-off singles and the pipeline. Each function reproduces the script copies it replaces
exactly; tests/test_core_baseline.py checks that against the copies themselves.
"""
