"""不去交錯 in the inspector of the main window: an interlaced video is shown without the comb that its two fields leave (framecount.UNCOMB),
which makes one that only says it is interlaced a little soft. With this on the clip shows the file's pictures as they are. It is there
only while every clip picked is a video whose file is interlaced, or has pictures that are (fieldflags.py).

What a file is takes a question to ffprobe (30 - 60 ms, more on a slow disk), which the interface does not wait for: a file nobody has looked
at yet is looked at on a thread, and the row comes when that is known. (A whole recording may have to be looked through for it, once.)"""
import os
import threading
import time

import shiboken6
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QCheckBox, QLineEdit

from .. import edit, upright, videoreader
from ..i18n import N_, tr
from . import escapekey

ON, OFF = N_("不去交錯"), N_("取消不去交錯")
AGAIN_S = 5.0                                    # a file that could not be read is looked at again after so long
ASK_S = 0.1                                      # whether the file that is being looked through is done is asked so often
LATER_MS = 200                                   # the row waits while something is being typed: it is asked so often whether that is over


def in_hand():
    """Whether the user is part way through typing something, or drags it: a form drawn anew would take it out of their hands."""
    if QApplication.mouseButtons() != Qt.NoButton:
        return True
    w = escapekey.typed_in()
    if isinstance(w, QAbstractSpinBox):
        w = w.findChild(QLineEdit)
    return w is not None and (not isinstance(w, QLineEdit) or w.isModified())


class FieldsControl(QObject):
    chosen = Signal(list, bool)                  # clip ids, on
    _looked = Signal(set)                        # (the thread to the window's: files looked at)

    def __init__(self, win, inspector):
        super().__init__(win)
        self.win, self.inspector = win, inspector
        self.shown = False                       # the form that is needed now has the row
        self.asked = {}                          # file -> when it was asked about last (time.monotonic)
        self.looking = set()                     # the files a thread is looking at
        self.later = QTimer(self, singleShot=True, interval=LATER_MS)
        self.later.timeout.connect(self._redraw)
        inspector.fields_control = self
        self.chosen.connect(lambda ids, on: win.apply_each(ON if on else OFF, edit.set_keep_fields, ids, on))
        self._looked.connect(self._came)

    @staticmethod
    def _known(clips):
        """{file: what is known of it} of the clips when all of them are videos, else {}."""
        if not all(c["type"] == "video" and (c.get("media") or {}).get("path") for c in clips):
            return {}
        return {path: videoreader.known_info(path) for path in {c["media"]["path"] for c in clips}}

    @staticmethod
    def _row(known):
        return bool(known) and all(inf and (inf.get("interlaced") or inf.get("flagged")) for inf in known.values())

    def shape(self, clips):
        """Whether the inspector's form for these clips has the row."""
        known = self._known(clips)
        self._look({path for path, inf in known.items() if inf is None or (inf.get("mixed") and "flagged" not in inf)})
        self.shown = self._row(known)
        return self.shown

    def _look(self, files):
        now = time.monotonic()
        files = {path for path in files if path not in self.looking and now - self.asked.get(path, -AGAIN_S) >= AGAIN_S}
        if files:
            self.asked.update(dict.fromkeys(files, now))
            self.looking |= files
            folder = os.path.join(self.win.cache_dir(), "proxy")                 # (the player's: what it found out is kept there)
            threading.Thread(target=self._work, args=(files, folder), name="interlaced or not", daemon=True).start()

    def _work(self, files, folder):
        left = set(files)
        while left and shiboken6.isValid(self):
            done = {path for path in left if not (videoreader.info(path) or {}).get("mixed") or videoreader.settled(path, folder) is not None
                    or upright.stamp(path) is None}              # (gone: it is asked about again when it is picked again)
            left -= done
            try:
                if done:
                    self._looked.emit(done)
            except RuntimeError:                 # (the window is gone)
                return
            if left:
                time.sleep(ASK_S)

    def _came(self, files):
        self.looking -= files
        self._redraw()

    def _redraw(self):
        """The form is made again when it has the row and should not, or the other way round: once nothing is being typed."""
        if self.win.proj is None or self.later.isActive() or self._row(self._known(self.win.timeline.selected_clips())) == self.shown:
            return
        if in_hand():
            self.later.start()
        else:
            self.win.show_selection_props()

    def build(self, form):
        if self.shown:
            box = QCheckBox(tr(ON))
            box.clicked.connect(lambda v: self.inspector._emit_now(self.chosen, bool(v)))
            self.inspector.widgets["keep_fields"] = box
            form.addRow("", box)

    def show(self, clips):
        box = self.inspector.widgets.get("keep_fields")
        if box is not None:
            on = {bool(c["media"].get("keep_fields")) for c in clips}
            box.blockSignals(True)
            box.setTristate(len(on) > 1)
            box.setCheckState(Qt.PartiallyChecked if len(on) > 1 else Qt.Checked if on.pop() else Qt.Unchecked)
            box.blockSignals(False)
