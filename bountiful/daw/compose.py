"""The Compose tab: a new song from any composer (composer, style, seed, loudness), then preview, render and export
it. The work is done by create.py; this is only the form."""
from __future__ import annotations

import random

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout,
                               QWidget)

from bountiful import composers
from bountiful.pipeline.master import PROFILES

from . import create as CR

SONGS = "(the song's)"


def seed_arg(s: str):
    """empty: None (the style's reference song, or a random seed where there is none); digits: an int; else text"""
    s = s.strip()
    if not s:
        return None
    return int(s) if s.lstrip("-").isdigit() else s


class ComposePanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.jobs = win, win.jobs
        self.all = composers.available()
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.composer = QComboBox()
        for name, c in sorted(self.all.items()):
            self.composer.addItem(name)
            self.composer.setItemData(self.composer.count() - 1, c.description, Qt.ToolTipRole)
        self.style = QComboBox()
        self.style.setMinimumContentsLength(24)
        self.seed = QLineEdit()
        self.seed.setPlaceholderText("(the style's reference song, or a random one)")
        self.seed.setToolTip("the same composer, style and seed always give the same song")
        dice = QPushButton("🎲")
        dice.setToolTip("any seed")
        dice.clicked.connect(lambda: self.seed.setText(str(random.randrange(1, 1_000_000))))
        row = QHBoxLayout()
        row.addWidget(self.seed, 1)
        row.addWidget(dice)
        self.title = QLineEdit()
        self.title.setPlaceholderText("(the composer's)")
        self.title.setToolTip("names the song; it never changes the music")
        self.loud = QComboBox()
        self.loud.addItems([SONGS] + [f"{k}  ({v:g} LUFS)" for k, v in PROFILES.items() if k != "skyport"])
        self.loud.setToolTip("how loud the master is: streaming for services that turn loud songs down, club and "
                             "loud for playing out")
        form.addRow("Composer", self.composer)
        form.addRow("Style", self.style)
        form.addRow("Seed", row)
        form.addRow("Title", self.title)
        form.addRow("Loudness", self.loud)
        lay.addLayout(form)
        btns = QHBoxLayout()
        self.b_make = QPushButton("Compose")
        self.b_make.setToolTip("write the song into a new folder in tracks/ and open it; nothing is ever written over")
        self.b_make.clicked.connect(self.make)
        b_prev = QPushButton("Preview 8 bars")
        b_prev.clicked.connect(win.preview)
        b_render = QPushButton("Render")
        b_render.clicked.connect(win.render)
        b_export = QPushButton("Export")
        b_export.setToolTip("the open song as Song IR (exports/<name>.song.json), with your note edits")
        b_export.clicked.connect(win.export_song)
        for b in (self.b_make, b_prev, b_render, b_export):
            btns.addWidget(b)
        btns.addStretch(1)
        lay.addLayout(btns)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        lay.addStretch(1)
        self.composer.currentTextChanged.connect(self._composer)
        self.composer.setCurrentText("abundant" if "abundant" in self.all else self.composer.currentText())
        self._composer(self.composer.currentText())

    def _composer(self, name: str):
        c = self.all.get(name)
        self.style.clear()
        if c is None:
            return
        try:
            self.style.addItems(c.styles())
        except Exception as e:
            self.info.setText(f"{name} has no styles: {e}")
        seeded = name == "seeded"
        self.loud.setEnabled(not seeded)
        if seeded:
            self.loud.setCurrentIndex(0)
        self.info.setText(c.description)

    def options(self) -> dict:
        loud = self.loud.currentText()
        return {"identity": self.composer.currentText(), "style": self.style.currentText(),
                "seed": seed_arg(self.seed.text()), "title": self.title.text().strip() or None,
                "profile": None if loud == SONGS else loud.split()[0]}

    def make(self):
        o = self.options()
        if not o["style"]:
            self.win.log("pick a style first")
            return
        self.b_make.setEnabled(False)
        self.win.log(f"composing {o['identity']}/{o['style']} …")

        def go():
            song = CR.compose(**o)
            return CR.place(song), CR.describe(song)

        def done(r):
            self.b_make.setEnabled(True)
            folder, what = r
            self.info.setText(f"{what}\n{folder}")
            self.win.log(f"composed {what} → {folder}; render it to hear it")
            self.win.open_track(folder)
        self.jobs.run(f"composing {o['style']}", go, done, fail=lambda e: (self.b_make.setEnabled(True),
                                                                           self.info.setText(f"failed: {e}")))
