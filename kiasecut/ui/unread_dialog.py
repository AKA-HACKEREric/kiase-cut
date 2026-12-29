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
                leave_out(view, exc.found or exc.paths)
                continue
            if without:
                r = dict(r, errors=list(r.get("errors") or ()) + self.told(without))
            return r

    def told(self, without):
        """What the end of the export says of the [Use] it went on without."""
        empty, idle = unread.parts(without)
        return ([tr("這幾段是空的，因為檔案讀不到：")] + self.lines(empty) if empty else []) + \
            ([tr("這幾段的調整效果沒有作用，混響沒有聲音，因為檔案讀不到：")] + self.lines(idle) if idle else [])

    def look(self, needed, stage):
        """For an export through KiaseCut's renderer, before it begins (MLT finds out by itself): unread.Unread when files of needed cannot be read.
        stage(text): shows how far it is."""
        found = unread.unreadable(needed, self.tick(stage))
        if found:
            raise unread.Unread(sorted({u.path for u in found}), found)

    def tick(self, stage):
        """What is asked all the while files are looked at, with (how many are done, of how many): shows that, and ends it at 取消."""
        shown = [-1]

        def tick(i, n):
            if self.cancelled():
                raise RuntimeError(tr("已取消"))
            if i * 100 // n != shown[0]:
                shown[0] = i * 100 // n
                stage(tr("檢查檔案 {i} / {n}").format(i=i + 1, n=n))
        return tick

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
        empty, idle = unread.parts(found)
        n = len({u.path for u in found})
        text = self.question(n) if empty else tr("這次匯出用到的檔案有 {n} 個讀不到。仍然匯出的話，下面這幾段的調整效果不會作用，混響會沒有聲音：").format(n=n)
        said = self.lines(empty or idle)
        if empty and idle:
            said += ["", tr("這幾段的調整效果不會作用，混響會沒有聲音：")] + self.lines(idle)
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

    def question(self, n):
        return tr("這次匯出用到的檔案有 {n} 個讀不到。仍然匯出的話，下面這幾段會是空的：").format(n=n)

    def take_back(self, _):
        if self.box is not None:
            self.box.reject()


class UnreadStills(UnreadFiles):
    """The same for pictures, one or many: asked once, before the first is made."""

    def __init__(self, window):
        super().__init__(window, 1.0, 0, 0, lambda: window.closing, lambda: None)

    def lines(self, found):
        return unread.lines(found)

    def question(self, n):
        return tr("這次匯出用到的檔案有 {n} 個讀不到。仍然匯出的話，圖片裡的這些片段會是空的：").format(n=n)

    def before(self, jobs):
        """What to say at the end of the files gone on without; None: 取消. jobs: [(its name - "" for a single one -, view, time in us, (w, h))]; the
        views are the export's own."""
        needed = []
        for name, view, t, size in jobs:
            f = round(t * view["fps"] / US)
            needed += [u._replace(track=f"{name} ▸ {u.track}") if name else u for u in unread.uses(view, view["fps"], f, f, True, False, size)]
        found = unread.unreadable(needed, lambda _i, _n: self.stopped(), gone=True)        # (a film asks about those first: 素材找不到)
        if not found:
            return []
        if not self.ask(found):
            return None
        for _name, view, _t, _size in jobs:
            unread.do_without(view, found)
        return self.told(found)

    def stopped(self):
        if self.cancelled():
            raise RuntimeError(tr("已取消"))
