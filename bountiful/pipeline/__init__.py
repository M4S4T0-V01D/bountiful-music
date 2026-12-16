"""The production pipeline shared by the composers: mix (bus, sends, groups, tone) and master (loudness profiles,
limiter, true-peak ceiling). Pure functions; sample rate and length are passed in, never read from module globals.

Profiles keep the sound of the songs made with them. `master.skyport` is Skyport's own chain, and
tests/test_pipeline.py proves Skyport renders the same bytes through it (BOUNTIFUL_SLOW=1 for the full render).
"""
