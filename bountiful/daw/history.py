"""Undo and redo for note edits: a line of Song IR snapshots, one per finished edit, and where the file on disk is."""
from __future__ import annotations


class History:
    def __init__(self, limit: int = 200):
        self.limit = limit
        self.reset(None)

    def reset(self, snap: dict | None):
        """a new line starting at snap, which is what the file on disk holds"""
        self.snaps = [snap] if snap is not None else []
        self.i = len(self.snaps) - 1
        self.saved = self.i

    def record(self, snap: dict):
        """an edit was made: snap is the song after it. Anything that was undone can't be redone any more."""
        if self.snaps and snap == self.snaps[self.i]:
            return
        del self.snaps[self.i + 1:]
        self.snaps.append(snap)
        if len(self.snaps) > self.limit:
            drop = len(self.snaps) - self.limit
            del self.snaps[:drop]
            self.saved -= drop          # below 0: the saved state is no longer in the line
        self.i = len(self.snaps) - 1

    def mark_saved(self):
        self.saved = self.i

    @property
    def can_undo(self) -> bool:
        return self.i > 0

    @property
    def can_redo(self) -> bool:
        return self.i < len(self.snaps) - 1

    @property
    def at_saved(self) -> bool:
        return self.i == self.saved

    def undo(self) -> dict | None:
        if not self.can_undo:
            return None
        self.i -= 1
        return self.snaps[self.i]

    def redo(self) -> dict | None:
        if not self.can_redo:
            return None
        self.i += 1
        return self.snaps[self.i]
