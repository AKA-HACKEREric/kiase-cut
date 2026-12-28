"""An export through MLT that finds files it cannot read (unread.py): which and where, 取消 or 仍然匯出 - with nothing in their places."""
import threading

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from .. import unread
from ..i18n import tr
from .timeline import US, timecode

SHOWN = 24                       # lines of the list in the window; the rest under 詳細資料


class UnreadFiles:
    """One export's: run() on the export's thread, the question on the window's."""

    def __init__(self, window, fps, first, last, cancelled, stop):
        self.window, self.fps, self.first, self.last = window, fps, first, last
        self.cancelled, self.stop = cancelled, stop
        self.box = None
        self.go_on = False
        self.answered = threading.Event()

    def lines(self, found):
        return unread.lines(found, lambda f: timecode(f * US / self.fps, self.window.fps))

    def run(self, view, attempt):
        """attempt(the [Use] of view), without the files the user agreed to do without. view: the export's own copy of the project."""
        without = []
        while True:
            needed = unread.uses(view, self.fps, self.first, self.last)
            try:
                r = attempt(needed)
            except unread.Unread as exc:
                found = [u for u in needed if u.path in exc.paths]
                if not found:                                # (none of the user's own files)
                    raise
                if not self.ask(found):
                    self.stop()
                    raise RuntimeError(tr("已取消")) from None
                without += found
                unread.leave_out(view, exc.paths)
                continue
            if without:
                r = dict(r, errors=list(r.get("errors") or ()) + [tr("這幾段是空的，因為檔案讀不到：")] + self.lines(without))
            return r

    def ask(self, found):
        """Whether to go on without them; an export that is stopped meanwhile takes the question back."""
        self.go_on = False
        self.answered.clear()
        self.window.taskCall.emit(self.show, found)
        while not self.answered.wait(0.2):
            if self.cancelled():
                self.window.taskCall.emit(self.take_back, None)
                return False
        return self.go_on

    def show(self, found):
        said = self.lines(found)
        text = tr("這次匯出用到的檔案有 {n} 個讀不到。仍然匯出的話，下面這幾段會是空的：").format(n=len({u.path for u in found}))
        box = self.box = QMessageBox(QMessageBox.Warning, tr("有檔案讀不到"),
                                     text + "\n\n" + "\n".join(said[:SHOWN]) + ("\n…" if len(said) > SHOWN else ""), parent=self.window)
        box.setTextFormat(Qt.PlainText)
        if len(said) > SHOWN:
            box.setDetailedText("\n".join(said))
        cancel = box.addButton(tr("取消"), QMessageBox.RejectRole)
        anyway = box.addButton(tr("仍然匯出"), QMessageBox.DestructiveRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        try:
            box.exec()
            self.go_on = box.clickedButton() is anyway
        finally:
            self.box = None
            box.deleteLater()
            self.answered.set()

    def take_back(self, _):
        if self.box is not None:
            self.box.reject()
