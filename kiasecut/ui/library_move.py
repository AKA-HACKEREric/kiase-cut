"""設定 → Library 位置: the Library becomes another folder, its files copied there first when the user wants that (librarymove.py). What the
new folder has under the same names is listed before anything is written (ClashDialog): it stays as it is, or the Library does not move.
No file of either folder is replaced or removed; the old folder keeps all of its own.

The settings name the new folder only once the Library is there: whatever ends the move before that - the user's 取消, a full disk, the
program closed meanwhile - leaves them as they were, and the folders of 設定 that were changed along with it (根資料夾) too.
"""
import datetime
import os

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QHeaderView, QLabel, QMessageBox, QProgressDialog, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout)

from .. import library, relink, workspace
from ..i18n import tr
from ..librarymove import CannotMove, Move, Stopped, measured, used
from . import closedwindows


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
        self.moving = None                                   # the folder it is on its way to
        self.folders = None                                  # (根資料夾, 新專案預設位置) to be written with it

    def apply(self, v):
        """The folders of the settings' values v: those of a Library that moves wait for it. (While one is on its way: nothing, its
        progress window keeps the settings from being used.)"""
        if self.moving is not None:
            return
        win, folders = self.win, (v["root"], v["project_dir"])
        if v["library"] != library.norm(win.ulib.root if win.ulib else win.library_root()):
            self.start(v["library"], v["copy_library"], folders)
            return
        self._write(folders, v["library"])
        if win.ulib is None:                                 # (its folder was not there when the program started)
            self.start(v["library"], False)

    def _write(self, folders, root):
        """folders into the settings; root: the Library, which stays there whatever the root folder is."""
        win, s = self.win, self.win.settings()
        base, projects = folders
        if base and base != win.app_root():
            if not s.value("library_dir") and library.norm(os.path.join(base, "Library")) != library.norm(root):
                s.setValue("library_dir", root)
            s.setValue("root_dir", base)
        if projects != str(s.value("project_dir") or ""):
            s.setValue("project_dir_chosen", True)
        s.setValue("project_dir", projects)

    def start(self, new, copy, folders=None):
        """Folder new becomes the Library; copy: with the files of the one there is. folders: see _write."""
        old = self.win.ulib.root if self.win.ulib else None
        self.moving, self.folders = new, folders
        move = Move(old, new)
        if copy and old and os.path.isdir(old):
            self._check(move)
        else:
            self._behind(tr("檢查新位置…"), move.fits, lambda _r: self._measure(move, False))

    def _check(self, move):
        def work():
            try:
                return move.check()
            except Stopped:
                return None

        def then(clashes):
            if move.stop or clashes and not self._agreed(clashes, False):
                self._stay()
                return
            move.keep(clashes)
            self._behind(tr("複製 Library…"), move.copy, lambda late: self._copied(move, late))
        self._behind(tr("檢查新位置…"), work, then, lambda: setattr(move, "stop", True))      # (files are read whole: that may take a while)

    def _copied(self, move, late):
        if late and not self._agreed(late, True):
            self._stay(copied=True)
            return
        move.keep(late)
        self._measure(move, True)

    def _measure(self, move, copied):
        """The clips that will show another file from now on - one that was in the new folder already - take its size and length, as with
        重新連結: the files are read before the Library changes."""
        win = self.win
        rels = set()
        if win.proj and move.old and (move.kept or not copied):
            rels = used(win.proj, win.history.texts() if win.history else [], move.old)
            if copied:                                       # (the others are copies of the old ones)
                kept = {relink.key(rel) for rel in move.kept}
                rels = {rel for rel in rels if relink.key(rel) in kept}
        if not rels:
            self._moved(move, copied, {}, [])
            return
        self._behind(tr("讀取新位置的素材…"), lambda: measured(move.new, rels), lambda got: self._moved(move, copied, *got))

    def _agreed(self, clashes, late):
        return closedwindows.answer(ClashDialog(QApplication.activeModalWidget() or self.win, clashes, late), lambda _dlg: True) or False

    def _behind(self, words, work, then, stop=None):
        """work() on a thread, words shown meanwhile (with a 取消 that calls stop); then(its result), or the user is told
        why the Library cannot be moved there."""
        prog = QProgressDialog(words, tr("取消") if stop else None, 0, 0, self.win)
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(0)
        if stop:
            prog.canceled.connect(stop)
        prog.show()                                          # (at once: by itself it comes after seconds, and 設定 could be used until then)

        def over():
            if stop:
                prog.canceled.disconnect(stop)               # (closing it says canceled too)
            prog.close()

        def attempt(_progress):
            try:
                return work()
            except CannotMove as exc:
                return exc

        def done(result):
            over()
            if isinstance(result, CannotMove):
                self._stay()
                QMessageBox.warning(QApplication.activeModalWidget() or self.win, "Library", str(result))
            else:
                then(result)

        def failed(msg):
            over()
            self._failed(msg)
        self.win.run_task(tr("複製 Library"), attempt, done, failed)

    def _moved(self, move, copied, infos, unread):
        win, was, folders = self.win, move.old, self.folders
        self.moving = self.folders = None
        if not win.apply_library_root(move.new):
            self._stay(copied, move.new)
            return
        new = win.ulib.root                                  # (the folder 選擇其他目錄… chose, if the one asked for was not there)
        win.settings().setValue("library_dir", new)
        if folders:
            self._write(folders, new)
        if was and win.proj:                                 # clips that use Library files follow it
            if infos and library.norm(new) == library.norm(move.new):
                found = {was + path[len(library.slash(move.new)):]: path for path in infos}
                relink.apply(win.proj, found, infos)
                if win.history:
                    win.history.rewrite(lambda text: relink.apply_text(text, found, infos))
                win.uprights.found()
            library.retarget(win.proj, was, new, True)
            win.paths_changed([(was, new, True)], "變更 Library 位置")
        said = tr("Library 已改為 {new}").format(new=new)
        if unread:
            said += tr("；{n} 個檔案讀不出大小和長度，用到它們的片段照原本的（{name}）").format(n=len(unread), name=os.path.basename(unread[0]))
        win.statusBar().showMessage(said, 12000 if unread else 5000)

    def _stay(self, copied=False, asked=None):
        """The Library stays where it is (asked: the folder it was to be, when it is on its way no more). copied: files were copied already."""
        asked = asked or self.moving
        self.moving = self.folders = None
        root = library.norm(self.win.ulib.root if self.win.ulib else self.win.library_root())
        if library.norm(asked) != root:                      # (else its own folder was tried again)
            self.stayed.emit(asked, root)
        if copied:
            self.win.statusBar().showMessage(tr("Library 沒有搬；已經複製的檔案留在新位置"), 8000)

    def _failed(self, msg):
        self._stay()
        QMessageBox.critical(self.win, tr("無法複製 Library"), msg)


class ClashDialog(QDialog):
    """The files that are in the way, and what becomes of them. late: they turned up while the others were copied, which is done."""

    def __init__(self, parent, clashes, late=False):
        super().__init__(parent)
        self.setWindowTitle(tr("複製 Library"))
        self.resize(780, 460)
        lay = QVBoxLayout(self)
        head = tr("複製的時候，新位置多了 {n} 個同名的檔案") if late else tr("新位置已經有 {n} 個同名、內容不同的檔案")
        self.words = [head.format(n=len(clashes)),
                      tr("程式不會動新位置的這些檔案，目前 Library 的同名檔案也不會複製過去。想換掉的話，先自己把新位置的檔案移走，再搬一次。"),
                      tr("用到這些檔案的片段會改用新位置的那一份，內容可能不同。")]
        if any(clash.ours is None or clash.theirs is None for clash in clashes):
            self.words.append(tr("一邊是檔案、一邊是資料夾的，目前 Library 的那一個（連同裡面的檔案）不會複製過去，用到它的片段會找不到檔案。"))
        if late:
            self.words.append(tr("其他檔案已經複製好了；不搬的話，它們會留在新位置。"))
        self.list = QTreeWidget()
        self.list.setHeaderLabels([tr("檔案"), tr("目前的 Library"), tr("新位置")])
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setTextElideMode(Qt.ElideMiddle)
        self.list.header().setStretchLastSection(False)
        self.list.header().setSectionResizeMode(0, QHeaderView.Stretch)
        rows = [QTreeWidgetItem([clash.rel, about(clash.ours), about(clash.theirs)]) for clash in clashes]
        for it in rows:
            it.setToolTip(0, it.text(0))
        self.list.addTopLevelItems(rows)
        for column in (1, 2):
            self.list.resizeColumnToContents(column)
        labels = [QLabel(words, wordWrap=True) for words in self.words]
        lay.addWidget(labels[0])
        lay.addWidget(self.list, 1)
        for label in labels[1:]:
            lay.addWidget(label)
        self.buttons = QDialogButtonBox()
        self.go = self.buttons.addButton(tr("搬到新位置") if late else tr("保留新位置的，複製其他檔案"), QDialogButtonBox.AcceptRole)
        self.no = self.buttons.addButton(tr("不搬") if late else tr("取消"), QDialogButtonBox.RejectRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
