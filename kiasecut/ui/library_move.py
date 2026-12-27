"""設定 → Library 位置: the Library becomes another folder, its files copied there first when the user wants that (librarymove.py). What the
new folder has under the same names is listed and asked about before anything is written (ClashDialog), and so is what turns up there while
the files are being copied; a file that is replaced goes to the 資源回收筒. 取消 leaves the Library where it is.
"""
import datetime
import os

from PySide6.QtCore import QFile, QObject, Qt, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QMenu, QMessageBox, QProgressDialog, QPushButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from .. import library, workspace
from ..i18n import N_, tr
from ..librarymove import KEEP, REPLACE, Move
from . import closedwindows

WORDS = {REPLACE: N_("取代"), KEEP: N_("保留新位置的")}
UNSAID = N_("選擇…")
WHAT = 3                                                     # the column of what is done with a file


def trash(path):
    """Into the 資源回收筒, never deleted for good. On the thread that copies: nothing is asked here."""
    if not QFile.moveToTrash(path):
        raise OSError(tr("無法移到資源回收筒，沒有取代：\n{path}").format(path=path))


def about(stamp):
    """The size and date of a file as the list shows them (None: a folder)."""
    if stamp is None:
        return tr("資料夾")
    size, ns = stamp
    return f"{workspace.show_size(size)}　{datetime.datetime.fromtimestamp(ns / 1e9):%Y-%m-%d %H:%M}"


class LibraryMove(QObject):
    stayed = Signal(str, str)                                # (the folder asked for, the Library) it did not become the Library after all

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.moving = None                                   # the folder it is on its way to (a second 套用 meanwhile does not start it again)

    def start(self, new, copy):
        """Folder new becomes the Library; copy: with the files of the one there is."""
        old = self.win.ulib.root if self.win.ulib else None
        self.moving = new
        if copy and old and library.within(new, old):
            QMessageBox.warning(self.win, "Library", tr("新的位置不能放在目前的 Library 資料夾裡面。"))
            self._stay()
        elif copy and old and os.path.isdir(old):
            move = Move(old, new, trash)
            self._behind(tr("檢查新位置…"), move.check, lambda clashes: self._go_on(move, clashes, False))
        else:
            self.win.run_task(tr("複製 Library"), lambda _progress: None, lambda _r: self._moved(new), self._failed)

    def _behind(self, words, work, then):
        """work() on a thread, words shown meanwhile; then(its result)."""
        prog = QProgressDialog(words, None, 0, 0, self.win)
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(0)

        def done(result):
            prog.close()
            then(result)

        def failed(msg):
            prog.close()
            self._failed(msg)
        self.win.run_task(tr("複製 Library"), lambda _progress: work(), done, failed)

    def _go_on(self, move, clashes, copied):
        """clashes: what is in the way; copied: the rest is there already."""
        if clashes:
            dlg = ClashDialog(QApplication.activeModalWidget() or self.win, clashes, copied)
            answers = closedwindows.answer(dlg, ClashDialog.answers)
            if answers is None:
                self._stay()
                if copied:
                    self.win.statusBar().showMessage(tr("Library 沒有搬；已經複製的檔案留在新位置"), 8000)
                return
            move.answer(answers)
        elif copied:
            self._moved(move.new)
            return
        self._behind(tr("複製 Library…"), move.copy, lambda more: self._go_on(move, more, True))

    def _moved(self, new):
        win, self.moving = self.win, None
        win.settings().setValue("library_dir", new)
        was = win.ulib.root if win.ulib else None
        if not win.apply_library_root(new):
            return
        new = win.ulib.root                                  # (the folder 選擇其他目錄… chose, if the one asked for was not there)
        if was and win.proj:                                 # clips that use Library files follow it
            library.retarget(win.proj, was, new, True)
            win.paths_changed([(was, new, True)], "變更 Library 位置")
        win.statusBar().showMessage(tr("Library 已改為 {new}").format(new=new), 5000)

    def _stay(self):
        asked, self.moving = self.moving, None
        self.stayed.emit(asked, self.win.ulib.root if self.win.ulib else self.win.library_root())

    def _failed(self, msg):
        self._stay()
        QMessageBox.critical(self.win, tr("無法複製 Library"), msg)


class ClashDialog(QDialog):
    """The files that are in the way, each with what is to be done with it: nothing is chosen beforehand, and 開始複製 waits until every one
    has its answer (全部取代 / 全部保留 give it to all of them)."""

    def __init__(self, parent, clashes, late=False):
        super().__init__(parent)
        self.setWindowTitle(tr("複製 Library"))
        self.resize(860, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel((tr("複製的時候，新位置多了 {n} 個同名的檔案") if late else tr("新位置已經有 {n} 個同名的檔案")).format(n=len(clashes))))
        self.list = QTreeWidget()
        self.list.setHeaderLabels([tr("檔案"), tr("目前的 Library"), tr("新位置"), tr("處理")])
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setTextElideMode(Qt.ElideMiddle)
        head = self.list.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        self.rows = []
        for clash in clashes:
            it = QTreeWidgetItem([clash.rel, about(clash.ours), about(clash.theirs), ""])
            it.setToolTip(0, clash.rel)
            self.rows.append((clash, it))
            self._say(it, None)
            if not clash.replaceable:
                self._say(it, KEEP)
                it.setText(WHAT, tr(WORDS[KEEP]))            # (nothing to choose)
                it.setToolTip(WHAT, tr("一邊是檔案、一邊是資料夾，不能取代；目前 Library 的這一個不會複製過去"))
        self.list.addTopLevelItems([it for _clash, it in self.rows])
        for column in (1, 2):
            self.list.resizeColumnToContents(column)
        self.list.setColumnWidth(WHAT, 24 + max(self.fontMetrics().horizontalAdvance(tr(w) + " ▾") for w in (*WORDS.values(), UNSAID)))
        self.list.itemClicked.connect(lambda it, column: self._ask(it) if column == WHAT else None)
        self.list.itemActivated.connect(lambda it, _column: self._ask(it))
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        for words, what in ((tr("全部取代"), REPLACE), (tr("全部保留新位置的"), KEEP)):
            b = QPushButton(words)
            b.setAutoDefault(False)
            b.setEnabled(any(clash.replaceable for clash in clashes))
            b.clicked.connect(lambda _on=False, what=what: self.say_all(what))
            row.addWidget(b)
        row.addStretch(1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Cancel).setText(tr("取消"))
        self.go = self.buttons.addButton(tr("開始複製"), QDialogButtonBox.AcceptRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        row.addWidget(self.buttons)
        lay.addLayout(row)
        self._ready()

    def _say(self, it, what):
        it.setData(WHAT, Qt.UserRole, what)
        it.setText(WHAT, tr(WORDS.get(what, UNSAID)) + " ▾")

    def _ready(self):
        self.go.setEnabled(all(it.data(WHAT, Qt.UserRole) for _clash, it in self.rows))

    def say(self, it, what):
        self._say(it, what)
        self._ready()

    def say_all(self, what):
        for clash, it in self.rows:
            if clash.replaceable:
                self._say(it, what)
        self._ready()

    def _ask(self, it):
        if not next(clash for clash, i in self.rows if i is it).replaceable:
            return
        menu = QMenu(self)
        for what, words in WORDS.items():
            menu.addAction(tr(words), lambda what=what: self.say(it, what))
        cell = self.list.visualRect(self.list.indexFromItem(it, WHAT))
        menu.exec(self.list.viewport().mapToGlobal(cell.bottomLeft()))

    def answers(self):
        """[(clash, REPLACE or KEEP)]"""
        return [(clash, it.data(WHAT, Qt.UserRole)) for clash, it in self.rows]
