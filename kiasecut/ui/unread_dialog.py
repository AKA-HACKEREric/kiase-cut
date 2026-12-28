"""An export that finds files it cannot read (unread.py), through MLT or KiaseCut's renderer: which and where, 取消 or 仍然匯出 - with nothing in
their places."""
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

    def run(self, view, attempt, leave_out=unread.leave_out, has=(True, True)):
        """attempt(the [Use] of view), without the files the user agreed to do without: leave_out (or unread.do_without, for KiaseCut's renderer)
        takes them out of view, the export's own copy of the project. has: whether it has a picture, a sound (renderexport.has), and its size (unread.uses)."""
        without = []
        while True:
            needed = unread.uses(view, self.fps, self.first, self.last, *has)
            try:
                r = attempt(needed)
            except unread.Unread as exc:
                found = exc.found or [u for u in needed if u.path in exc.paths]
                if not found:                                # (none of the user's own files)
                    raise
                if not self.ask(found):
                    self.stop()
                    raise RuntimeError(tr("已取消")) from None
                without += found
                leave_out(view, exc.paths)
                continue
            if without:
                empty, wrong = unread.parts(without)
                r = dict(r, errors=list(r.get("errors") or ()) + ([tr("這幾段是空的，因為檔案讀不到：")] + self.lines(empty) if empty else [])
                         + ([tr("這幾段的遮罩、效果或填色少了檔案，因為讀不到：")] + self.lines(wrong) if wrong else []))
            return r

    def look(self, needed, stage):
        """For an export through KiaseCut's renderer, before it begins (MLT finds out by itself): unread.Unread when files of needed cannot be read.
        stage(text): shows how far it is."""
        shown = [-1]

        def tick(i, n):
            if self.cancelled():
                raise RuntimeError(tr("已取消"))
            if i * 100 // n != shown[0]:
                shown[0] = i * 100 // n
                stage(tr("檢查檔案 {i} / {n}").format(i=i + 1, n=n))
        found = unread.unreadable(needed, tick)
        if found:
            raise unread.Unread(sorted({u.path for u in found}), found)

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
        empty, wrong = unread.parts(found)
        n = len({u.path for u in found})
        text = (tr("這次匯出用到的檔案有 {n} 個讀不到。仍然匯出的話，下面這幾段會是空的：") if empty else
                tr("這次匯出用到的檔案有 {n} 個讀不到。仍然匯出的話，下面這幾段的遮罩、效果或填色會少了檔案，結果會不對：")).format(n=n)
        said = self.lines(empty or wrong)
        if empty and wrong:
            said += ["", tr("這幾段的遮罩、效果或填色會少了檔案，結果會不對：")] + self.lines(wrong)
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
