"""The LMMS sounds page: browse and hear the presets and synths of the LMMS on this computer, give one to a part of
the open song, render. (lmms_sounds.py does the work; this is its window.)"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSplitter, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

import lmms_sounds as LS

from bountiful.daw.gamemusic import help_label

ALL = "All groups"


class SoundsPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.track = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 0)
        lay.addWidget(help_label(
            "The sounds of LMMS: ZynAddSubFX banks, LMMS presets, Mallets STK, Calf organs and synths. Find one, hear "
            "it play a short phrase, then give it to a part of the open song and render. The part keeps its mix; its "
            "old sound stays as a fallback, used when LMMS can't play."))
        row = QHBoxLayout()
        self.q = QLineEdit()
        self.q.setPlaceholderText("search: marimba, glass bell, warm pad, choir, bright …")
        self.group = QComboBox()
        self.count = QLabel("")
        row.addWidget(self.q, 3)
        row.addWidget(self.group, 2)
        row.addWidget(self.count)
        lay.addLayout(row)

        split = QSplitter(Qt.Horizontal)
        self.list = QTreeWidget()
        self.list.setHeaderLabels(["Sound", "Group", "Character"])
        self.list.setRootIsDecorated(False)
        self.list.setColumnWidth(0, 230)
        self.list.setColumnWidth(1, 250)
        self.list.itemDoubleClicked.connect(lambda *_: self.preview())
        split.addWidget(self.list)
        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        self.b_prev = QPushButton("▶ Hear this sound")
        self.b_prev.clicked.connect(self.preview)
        sl.addWidget(self.b_prev)
        sl.addWidget(QLabel("Parts of the open song"))
        self.parts = QTreeWidget()
        self.parts.setHeaderLabels(["Part", "Plays"])
        self.parts.setRootIsDecorated(False)
        self.parts.setColumnWidth(0, 90)
        sl.addWidget(self.parts, 1)
        self.b_use = QPushButton("Use the sound for this part")
        self.b_use.setObjectName("primary")
        self.b_use.clicked.connect(self.use)
        self.b_back = QPushButton("Back to its engine sound")
        self.b_back.clicked.connect(self.restore)
        self.b_render = QPushButton("Render the song")
        self.b_render.clicked.connect(lambda: self.win.render())
        for b in (self.b_use, self.b_back, self.b_render):
            sl.addWidget(b)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: #8c87a3")
        sl.addWidget(self.status)
        split.addWidget(side)
        split.setSizes([900, 380])
        lay.addWidget(split, 1)

        self.ok = LS.available()
        self.sounds = LS.catalog() if self.ok else []
        self.group.addItems([ALL] + (LS.groups() if self.ok else []))
        self.q.textChanged.connect(self.fill)
        self.group.currentTextChanged.connect(self.fill)
        self.fill()
        if not self.ok:
            self.status.setText("LMMS isn't installed on this computer: install it (lmms) to use its sounds.")

    def fill(self):
        g = self.group.currentText()
        hits = LS.find(self.q.text(), None if g == ALL else g) if self.ok else []
        self.list.clear()
        for e in hits:
            it = QTreeWidgetItem([e["name"], e["group"], e["character"]])
            it.setData(0, Qt.UserRole, e["id"])
            self.list.addTopLevelItem(it)
        self.count.setText(f"{len(hits)} sounds")
        if hits:
            self.list.setCurrentItem(self.list.topLevelItem(0))

    def selected(self) -> dict | None:
        it = self.list.currentItem()
        return LS.get(it.data(0, Qt.UserRole)) if it else None

    def part(self) -> str | None:
        it = self.parts.currentItem()
        return it.text(0) if it else None

    def set_track(self, tr):
        self.track = tr
        keep = self.part()
        self.parts.clear()
        if not tr:
            return
        try:
            ps = LS.parts(tr.folder)
        except Exception as e:
            self.status.setText(f"can't read the song's instruments: {e}")
            return
        for name, t in ps.items():
            it = QTreeWidgetItem([name, LS.current(t)])
            self.parts.addTopLevelItem(it)
            if name == keep:
                self.parts.setCurrentItem(it)

    def preview(self):
        e = self.selected()
        if not e:
            return
        if e.get("preview"):
            x, sr = LS.audition(e)
            self.win.play_array(x, f"{e['name']} ({e['group']})", sr)
            return
        self.win.jobs.run(f"rendering {e['name']}", lambda: LS.audition(e),
                          lambda r: r and self.win.play_array(r[0], e["name"], r[1]))

    def use(self):
        e, p = self.selected(), self.part()
        if not (e and p and self.track):
            self.status.setText("open a song, pick a part on the right and a sound on the left")
            return
        folder = self.track.folder
        self.status.setText(f"giving {p} the sound {e['name']} (checking its octave) …")

        def done(t):
            self.status.setText(f"{p} now plays {e['name']}. Render the song to hear it in the mix.")
            self.set_track(self.track)
        self.win.jobs.run(f"LMMS sound for {p}", lambda: LS.set_part(folder, p, e, log=self.win.jobs.log), done)

    def restore(self):
        p = self.part()
        if p and self.track:
            t = LS.restore_part(self.track.folder, p)
            self.status.setText(f"{p} is back on {LS.current(t)}")
            self.set_track(self.track)
