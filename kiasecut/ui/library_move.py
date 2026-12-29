"""設定 → Library 位置: the Library becomes another folder, its files copied there first when the user wants that (librarymove.py). What the
new folder has under the same names is listed before anything is written (ClashDialog): it stays as it is, or the Library does not move.
No file of either folder is replaced or removed; the old folder keeps all of its own.

The settings name the new folder only once the Library is there: whatever ends the move before that - the user's 取消, a full disk, the
program closed meanwhile - leaves them as they were, and the folders of 設定 that were changed along with it (根資料夾) too. What had been
copied by then stays in the new folder, and the user is told what it is (_tell).

When the files are copied and the new folder cannot be used after all (a drive that was unplugged), the one 選擇其他目錄… chooses gets a move
of its own, with its question and its copies. What was copied to the first one is told at the end, with what became of the Library
(earlier). A Library that cannot be read any more (it was on that drive too) is not moved when its files were to be copied.
"""
import datetime
import errno
import os
import sys

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QHeaderView, QLabel, QMessageBox, QProgressDialog, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout)

from .. import library, relink, userlib, workspace
from ..i18n import N_, tr
from ..librarymove import CannotMove, Move, Stopped, measured, touches, used
from . import closedwindows, missing_folder


def about(stamp):
    """The size and date of a file as the list shows them (None: a folder)."""
    if stamp is None:
        return tr("資料夾")
    size, ns = stamp
    return f"{workspace.show_size(size)}　{datetime.datetime.fromtimestamp(ns / 1e9):%Y-%m-%d %H:%M}"


WHY = {errno.ENOSPC: N_("磁碟空間不夠"), errno.EACCES: N_("沒有權限"), errno.EPERM: N_("沒有權限"), errno.EROFS: N_("這個磁碟是唯讀的"),
       errno.ENOENT: N_("檔案已經不在了"), errno.ENAMETOOLONG: N_("路徑太長")}


def reason(exc):
    """What went wrong with a file, for the user: in words where it is one of the usual things, and as the system says it."""
    why = WHY.get(exc.errno)
    return f"{tr(why)}（{exc}）" if why else str(exc)


class LibraryMove(QObject):
    stayed = Signal(str, str)                                # (the folder asked for, the Library) it did not become the Library after all
    elsewhere = Signal(str, str)                             # (the folder asked for, the Library) another folder did, chosen in its place

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.moving = None                                   # the folder it is on its way to
        self.asked = None                                    # the one the user asked for (moving is another when that could not be used)
        self.earlier = []                                    # the Moves of this one whose folder could not be used after the copying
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
            if projects:
                try:
                    os.makedirs(projects, exist_ok=True)         # (default_location passes over one that is not there)
                except OSError as exc:
                    print(f"projects folder {projects}: {exc}", file=sys.stderr)
                    win.statusBar().showMessage(tr("無法建立新專案的資料夾：{folder}").format(folder=projects), 10000)
        s.setValue("project_dir", projects)

    def start(self, new, copy, folders=None):
        """Folder new becomes the Library; copy: with the files of the one there is. folders: see _write."""
        self.asked, self.folders, self.earlier = new, folders, []
        self._go(new, copy)

    def _go(self, new, copy):
        old = self.win.ulib.root if self.win.ulib else None
        self.moving = new
        move = Move(old, new)
        if copy and old and not (userlib.readable(old) if self.earlier else os.path.isdir(old)):
            self._stay(move, tr("目前的 Library 現在讀不到，沒辦法複製它的檔案。"))
        elif copy and old:
            self._check(move)
        else:
            self._behind(move, tr("檢查新位置…"), move.fits, lambda _r: self._measure(move, False))

    def _check(self, move):
        def work():
            try:
                return move.check()
            except Stopped:
                return None

        def then(clashes):
            if move.stop or (clashes or move.dead) and not self._agreed(ClashDialog(self._over(), clashes, dead=sorted(move.dead))):
                self._stay(move)
                return
            move.keep(clashes)
            self._behind(move, tr("複製 Library…"), move.copy, lambda late: self._copied(move, late))
        self._behind(move, tr("檢查新位置…"), work, then, lambda: setattr(move, "stop", True))      # (files are read whole: that may take a while)

    def _copied(self, move, late):
        if late and not self._agreed(ClashDialog(self._over(), late, late=True)):
            self._stay(move)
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
        self._behind(move, tr("讀取新位置的素材…"), lambda: measured(move.new, rels), lambda got: self._moved(move, copied, *got))

    def _over(self):
        return QApplication.activeModalWidget() or self.win

    def _agreed(self, dlg):
        return closedwindows.answer(dlg, lambda _dlg: True) or False

    def _behind(self, move, words, work, then, stop=None):
        """work() of move on a thread, words shown meanwhile (with a 取消 that calls stop); then(its result), or the user is told
        why the Library is not moved."""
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
            except (CannotMove, OSError) as exc:
                return exc

        def done(result):
            over()
            if isinstance(result, CannotMove) and self.earlier:
                move.at = ""                                 # (it is about the folder, not a file)
                self._stay(move, str(result))
            elif isinstance(result, CannotMove):
                self._stay(move)
                QMessageBox.warning(self._over(), "Library", str(result))
            elif isinstance(result, OSError):
                self._stay(move, reason(result))
            else:
                then(result)

        def failed(msg):
            over()
            self._stay(move, msg)
        self.win.run_task(tr("複製 Library"), attempt, done, failed)

    def _moved(self, move, copied, infos, unread):
        win, was, folders, asked = self.win, move.old, self.folders, self.asked
        if copied:
            here = library.norm(move.new)                    # (another folder is not made a Library yet: it may have files of its own)
            place = missing_folder.settle(win, "Library", here, lambda folder: userlib.make(folder) if folder == here else None)
            if place is not None and library.norm(place) != here:
                self.earlier.append(move)                    # (it gets the files too, and its own question)
                self._go(library.norm(place), True)
                return
            there = place is not None and win.apply_library_root(here, ready=True)
        else:
            there = win.apply_library_root(move.new)
        if not there:
            self._stay(move)
            return
        self.moving = self.folders = None
        new = win.ulib.root                                  # (the folder 選擇其他目錄… chose, if the one asked for was not there)
        win.settings().setValue("library_dir", new)
        if folders:
            self._write(folders, new)
        if library.norm(new) != library.norm(asked):
            self.elsewhere.emit(asked, new)
        if was and win.proj and not touches(win.proj, win.history.texts() if win.history else [], was):
            win.refresh_library()                            # (nothing of the project changes; what is in the new folder is in the Library now)
        elif was and win.proj:                               # clips that use Library files follow it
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
        if move.left:
            names = sorted(move.left)
            said += tr("；{n} 個沒複製完的檔案留在 {old}（{names}）").format(n=len(names), old=was, names=tr("、").join(names[:3]) + ("…" if names[3:] else ""))
        win.statusBar().showMessage(said, 12000 if unread or move.left else 5000)
        self.earlier = [m for m in self.earlier if library.norm(m.new) != library.norm(new)]      # (one that was chosen again, and works now)
        if self.earlier:
            self._say([tr("Library 已改為 {new}").format(new=new)])

    def _stay(self, move, why=""):
        """The Library stays where it is. why: what went wrong (nothing: the user let it be)."""
        win, folders = self.win, self.folders
        self.moving = self.folders = None
        root = library.norm(win.ulib.root if win.ulib else win.library_root())
        if library.norm(self.asked) != root:                 # (else its own folder was tried again)
            self.stayed.emit(self.asked, root)
        if why or move.copied or move.made or self.earlier:
            self._tell(move, why, root)
        elif folders:
            base, projects = folders
            changed = [tr("根資料夾")] if base and base != win.app_root() else []
            if projects != str(win.settings().value("project_dir") or ""):
                changed.append(tr("新專案預設位置"))
            if changed:
                win.statusBar().showMessage(tr("Library 沒有搬，一起改的設定也沒有變：{names}").format(names=tr("、").join(changed)), 12000)

    def _tell(self, move, why, root):
        """What went wrong and what became of the files: those copied stay in the new folder, for the user to see to."""
        words = []
        if why:
            words.append(tr("處理「{name}」時出錯：\n{why}").format(name=move.at, why=why) if move.at else why)
        if move.copied:
            words.append(tr("Library 沒有搬。已經複製的 {n} 個檔案留在新位置（按下面的按鈕看是哪些）：\n{new}").format(n=len(move.copied), new=move.new))
        elif move.made:
            words.append(tr("Library 沒有搬。沒有複製任何檔案，但新位置多了空的資料夾（按下面的按鈕看是哪些）：\n{new}").format(new=move.new))
        else:
            words.append(tr("Library 沒有搬。") if self.earlier else tr("Library 沒有搬，沒有複製任何檔案。"))
        words.append((tr("設定沒有變，舊位置的檔案都還在：\n{old}") if userlib.readable(root) else tr("設定沒有變，Library 的位置仍然是：\n{old}"))
                     .format(old=root))
        if move.copied:
            words.append(tr("再搬一次到同一個位置時，已經複製好的不會重複複製。"))
        self._say(words, move, bool(why))

    def _say(self, words, move=None, wrong=False):
        """words, and what was copied to the folders that could not be used (earlier); the names of that and of what move copied are
        behind a button."""
        names = [*move.copied, *(f"{rel}/" for rel in move.made)] if move else []
        for m in self.earlier:
            if m.copied:
                words.append(tr("已經複製到這裡的 {n} 個檔案留著（按下面的按鈕看是哪些）：\n{new}").format(n=len(m.copied), new=m.new))
            elif m.made:
                words.append(tr("這裡多了空的資料夾（按下面的按鈕看是哪些）：\n{new}").format(new=m.new))
            names += [f"{m.new}/{rel}" for rel in m.copied] + [f"{m.new}/{rel}/" for rel in m.made]
        box = QMessageBox(QMessageBox.Warning if wrong else QMessageBox.Information, tr("複製 Library"), "", QMessageBox.Ok, self._over())
        box.setTextFormat(Qt.PlainText)                      # (names of files are in it)
        box.setText("\n\n".join(words))
        if names:
            box.setDetailedText("\n".join(names))
        closedwindows.answer(box, lambda _box: None)


class ClashDialog(QDialog):
    """The files that are in the way, and what becomes of them. late: they turned up while the others were copied, which is done.
    dead: the links of the Library that lead nowhere, which are not copied either."""

    def __init__(self, parent, clashes, late=False, dead=()):
        super().__init__(parent)
        self.setWindowTitle(tr("複製 Library"))
        self.resize(780, 460)
        lay = QVBoxLayout(self)
        self.words = []
        if clashes:
            head = tr("複製的時候，新位置多了 {n} 個同名的檔案") if late else tr("新位置已經有 {n} 個同名、內容不同的檔案")
            self.words += [head.format(n=len(clashes)),
                           tr("程式不會動新位置的這些檔案，目前 Library 的同名檔案也不會複製過去。想換掉的話，先自己把新位置的檔案移走，再搬一次。"),
                           tr("用到這些檔案的片段會改用新位置的那一份，內容可能不同。")]
        if any(clash.ours is None or clash.theirs is None for clash in clashes):
            self.words.append(tr("一邊是檔案、一邊是資料夾的，目前 Library 的那一個（連同裡面的檔案）不會複製過去，用到它的片段會找不到檔案。"))
        if late:
            self.words.append(tr("其他檔案已經複製好了；不搬的話，它們會留在新位置。"))
        if dead:
            self.words.append(tr("Library 裡有 {n} 個失效的連結（連到的檔案或資料夾已經不在），沒辦法複製，會略過。").format(n=len(dead)))
        self.list = QTreeWidget()
        self.list.setHeaderLabels([tr("檔案"), tr("目前的 Library"), tr("新位置")])
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setTextElideMode(Qt.ElideMiddle)
        self.list.header().setStretchLastSection(False)
        self.list.header().setSectionResizeMode(0, QHeaderView.Stretch)
        rows = [QTreeWidgetItem([clash.rel, about(clash.ours), about(clash.theirs)]) for clash in clashes]
        rows += [QTreeWidgetItem([rel, tr("失效的連結"), ""]) for rel in dead]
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
        go = tr("搬到新位置") if late else tr("保留新位置的，複製其他檔案") if clashes else tr("略過它們，複製其他檔案")
        self.go = self.buttons.addButton(go, QDialogButtonBox.AcceptRole)
        self.no = self.buttons.addButton(tr("不搬") if late else tr("取消"), QDialogButtonBox.RejectRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
