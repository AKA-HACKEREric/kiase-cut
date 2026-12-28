"""KiaseDesign files in KiaseCut's window (importers/kdesign.py does the work): putting a .kdesign in (ArtboardPicker when
it has several artboards), keeping the linked compounds in step with their files - when the project is opened, when the
window comes back to the front and while it is open (a file watcher) - and 在 KiaseDesign 中編輯 / 重新連結 / 中斷連結.

The window makes a DesignLinks only once its project holds a link (MainWindow.design_links): a project without one never
gets here.

The watcher looks at the files' folders, not the files: KiaseDesign saves by putting a new file in the old one's place
(kdesign.write), which a watch on the file itself would lose. Changes are gathered for DEBOUNCE ms, then every linked file
that is not what its link last read is read again and merged - all of them as one undo step. A file's content is dealt
with once (handled): undoing an update does not bring it straight back; the next change of the file, or opening the
project again, does. A file that is missing or cannot be read leaves its compound as it is and is said once (told).
"""
import os

from PySide6.QtCore import QFileSystemWatcher, QObject, QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QListWidget, QListWidgetItem, QMessageBox,
                               QVBoxLayout)

from .. import edit
from ..i18n import tr
from ..importers import kdesign
from . import ask, closedwindows

DEBOUNCE = 400                         # ms a changed file is waited on before it is read (a save writes, then renames)
THUMB = 160                            # the picker's pictures, their longer side in px
FILTER = "KiaseDesign (*.kdesign)"


class ArtboardPicker(QDialog):
    """Which artboards of a file to bring in: each with its picture, name and size, all ticked at first.
    one: pick exactly one (重新連結 to a file that has not got the artboard)."""

    def __init__(self, parent, doc, one=False):
        super().__init__(parent)
        self.setWindowTitle(os.path.basename(doc.path))
        self.one = one
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(THUMB, THUMB))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setSpacing(8)
        self.list.setWordWrap(True)
        for a in kdesign.artboards(doc):
            it = QListWidgetItem("{name}\n{w} × {h}".format(name=a["name"], w=round(a["width"]), h=round(a["height"])))
            try:
                it.setIcon(QIcon(QPixmap.fromImage(kdesign.picture(doc, a["id"], THUMB))))
            except Exception:                              # (a picture that cannot be drawn does not stop the import)
                pass
            it.setData(Qt.UserRole, a["id"])
            if one:
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            else:
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked)
            self.list.addItem(it)
        if one and self.list.count():
            self.list.setCurrentRow(0)
            self.list.itemDoubleClicked.connect(lambda _it: self.accept())
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.list.itemChanged.connect(lambda _it: self._settle())
        lay = QVBoxLayout(self)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.buttons)
        self.resize(640, 420)

    def _settle(self):
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(bool(self.chosen()))

    def chosen(self):
        """The ids of the chosen artboards, in the file's order."""
        items = [self.list.item(i) for i in range(self.list.count())]
        if self.one:
            return [it.data(Qt.UserRole) for it in items if it is self.list.currentItem()]
        return [it.data(Qt.UserRole) for it in items if it.checkState() == Qt.Checked]


def pick_artboards(parent, doc, one=False):
    """The artboards the user picks of file doc ([] when they back out)."""
    return closedwindows.answer(ArtboardPicker(parent, doc, one), lambda d: d.chosen()) or []


class DesignLinks(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(lambda _p: self.schedule())
        self.watcher.fileChanged.connect(lambda _p: self.schedule())
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.check)
        self.hashes = {}               # (path, mtime, size) -> the file's hash (kdesign.state)
        self.handled = {}              # compound id -> the hash of its file dealt with last
        self.told = {}                 # compound id -> the trouble with its file said last
        self.busy = False

    # -- which files -------------------------------------------------------------------------------------------------
    def folder(self):
        return self.win.root or None

    def reset(self):
        """Another project: nothing of the last one is remembered."""
        self.hashes.clear()
        self.handled.clear()
        self.told.clear()
        self.watch()

    def watch(self):
        """The watcher looks at the folders of the project's linked files (and at the files, where the system only tells of those)."""
        proj = self.win.proj
        files = [kdesign.file_of(link, self.folder()) for _kid, link in kdesign.links(proj)] if proj else []
        want = {p for f in files for p in (os.path.dirname(os.path.abspath(f)), os.path.abspath(f)) if os.path.exists(p)}
        have = set(self.watcher.directories()) | set(self.watcher.files())
        if have - want:
            self.watcher.removePaths(sorted(have - want))
        if want - have:
            self.watcher.addPaths(sorted(want - have))

    def schedule(self, ms=DEBOUNCE):
        self.timer.start(ms)

    # -- staying in step -----------------------------------------------------------------------------------------------
    def say(self, kid, kind, path):
        """The trouble with a linked file, once."""
        if self.told.get(kid) == (kind, path):
            return
        self.told[kid] = (kind, path)
        name = (self.win.proj["compounds"].get(kid) or {}).get("name") or ""
        text = {"missing": tr("找不到「{name}」的 KiaseDesign 設計檔：{path}"),
                "too_new": tr("「{name}」的 KiaseDesign 設計檔需要較新的版本才能讀取：{path}"),
                "damaged": tr("「{name}」的 KiaseDesign 設計檔損壞，讀不到：{path}"),
                "gone": tr("畫板「{name}」已經不在 {path} 裡了")}[kind]
        self.win.statusBar().showMessage(text.format(name=name, path=path), 8000)

    def check(self, only=None, force=False):
        """Every linked compound (only: these ids) whose file is not what it last read is brought up to it, all in one undo
        step. force: also one whose file's content was dealt with before (the user asks for it: 重新連結). How many were."""
        win = self.win
        if self.busy or not win.proj or not win.history or not kdesign.has_links(win.proj):
            return 0
        self.busy = True
        try:
            self.watch()
            todo, docs = [], {}
            for kid, link in kdesign.links(win.proj):
                if only is not None and kid not in only:
                    continue
                path = kdesign.file_of(link, self.folder())
                what, digest = kdesign.state(link, self.folder(), self.hashes)
                if what == "missing":
                    self.say(kid, "missing", path)
                    continue
                if what == "same" or (not force and self.handled.get(kid) == digest):
                    self.told.pop(kid, None)
                    continue
                self.handled[kid] = digest
                try:
                    doc = docs.get(path) or kdesign.read(path)
                    docs[path] = doc
                    worked = kdesign.doomed(win.proj, kid, doc)
                except kdesign.Unreadable as exc:
                    self.say(kid, exc.kind, path)
                    continue
                self.handled[kid] = doc.hash
                self.told.pop(kid, None)
                todo.append((kid, doc, worked))
            if not todo:
                return 0
            keep = self.ask_keep([w for _kid, _doc, worked in todo for w in worked])
            media = win.asset_media_dir()

            def fn(root):
                return [kdesign.merge(root, kid, doc, media, keep) for kid, doc, _w in todo if kid in root["compounds"]]
            with win.page_rules.allowed():               # (its file changed: nobody edits what is open)
                reports = win.apply_root("更新 KiaseDesign 設計檔", fn)
            if reports is None:
                return 0
            names = "、".join(win.proj["compounds"][kid].get("name") or "" for kid, _d, _w in todo if kid in win.proj["compounds"])
            win.statusBar().showMessage(tr("已跟著 KiaseDesign 更新：{names}").format(names=names), 6000)
            return len(todo)
        finally:
            self.busy = False

    def ask_keep(self, worked):
        """The layer ids to keep of those the files no longer have and that were changed here (asked; the answer can be remembered)."""
        if not worked:
            return set()
        lines = "\n".join("· {name}（{made}）".format(name=w["name"], made="、".join(tr(m) for m in w["made"])) for w in worked[:12])
        if len(worked) > 12:
            lines += "\n…"
        text = tr("這些圖層在 KiaseDesign 裡刪掉了，但在這裡有改動：\n{layers}\n\n要保留它們嗎？").format(layers=lines)
        return {w["id"] for w in worked} if ask.question(self.win, "kdesign_keep_layers", tr("KiaseDesign 設計檔已更新"), text) else set()

    # -- putting files in -----------------------------------------------------------------------------------------------
    def import_files(self, paths, place=None):
        """.kdesign files into the project: each chosen artboard a linked static compound (and, with place = (track id,
        start us, across), a clip of it on the open level). The compound ids."""
        win = self.win
        if not win.ensure_project():
            return []
        chosen = []
        for path in paths:
            try:
                doc = kdesign.read(path)
            except kdesign.Unreadable as exc:
                QMessageBox.critical(win, tr("匯入失敗"), f"{path}\n{exc}")
                continue
            boards = [a["id"] for a in kdesign.artboards(doc)]
            if len(boards) > 1:
                boards = pick_artboards(win, doc)
            if boards:
                chosen.append((doc, boards))
        if not chosen:
            return []
        media, folder = win.asset_media_dir(), self.folder()

        def fn(root):
            ids = [kid for doc, boards in chosen for kid in kdesign.import_artboards(root, doc, boards, media, folder)]
            if place is not None:
                at = place[1]
                for kid in ids:
                    c = edit.place_compound(root, win.container(root), kid, place[0] or None, at)
                    at = edit.end(c) if place[2] else at
            return ids
        ids = win.apply_root("匯入 KiaseDesign 設計檔", fn) or []
        for kid in ids:
            link = kdesign.link_of(win.proj, kid)
            if link:
                self.handled[kid] = link.get("hash")
        self.watch()
        if ids:
            win.statusBar().showMessage(tr("已匯入 {n} 個畫板").format(n=len(ids)), 4000)
        return ids

    def import_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self.win, tr("匯入 KiaseDesign 設計檔"), "", FILTER)
        return self.import_files(files) if files else []

    # -- a linked compound's own commands -------------------------------------------------------------------------------
    def edit_in_design(self, kid):
        """在 KiaseDesign 中編輯: KiaseDesign started on the compound's file (saving there comes back through the watcher)."""
        link = kdesign.link_of(self.win.proj, kid)
        if not link:
            return
        path = kdesign.file_of(link, self.folder())
        if not os.path.isfile(path):
            self.told.pop(kid, None)
            self.say(kid, "missing", path)
            return
        try:
            kdesign.launch(path)
        except OSError as exc:
            self.win.statusBar().showMessage(tr("無法啟動 KiaseDesign：{exc}").format(exc=exc), 6000)
            return
        self.watch()

    def relink(self, kid):
        """重新連結: the compound follows another file (the same artboard of it; picked when that file has not got it)."""
        win = self.win
        link = kdesign.link_of(win.proj, kid)
        if not link:
            return
        was = kdesign.file_of(link, self.folder())
        path, _ = QFileDialog.getOpenFileName(win, tr("重新連結"), os.path.dirname(was), FILTER)
        if not path:
            return
        try:
            doc = kdesign.read(path)
        except kdesign.Unreadable as exc:
            QMessageBox.critical(win, tr("重新連結"), f"{path}\n{exc}")
            return
        boards = [a["id"] for a in kdesign.artboards(doc)]
        board = link.get("artboard")
        if board not in boards:
            picked = boards if len(boards) == 1 else pick_artboards(win, doc, one=True)
            if not picked:
                return
            board = picked[0]
        try:
            worked = kdesign.doomed(win.proj, kid, doc, board)
        except kdesign.Unreadable as exc:
            self.say(kid, exc.kind, path)
            return
        keep = self.ask_keep(worked)
        media, folder = win.asset_media_dir(), self.folder()

        def fn(root):
            kdesign.relink(root, kid, path, folder, board)
            return kdesign.merge(root, kid, doc, media, keep)
        if win.apply_root("重新連結 KiaseDesign 設計檔", fn) is not None:
            self.handled[kid] = doc.hash
            self.told.pop(kid, None)
        self.watch()

    def restore(self, kid):
        """還原已刪除的圖層: the file's layers deleted here come back (read from the file again now)."""
        n = self.win.apply_root("還原已刪除的圖層", kdesign.restore_deleted, kid)
        if n:
            self.handled.pop(kid, None)
            self.check(only={kid}, force=True)
        self.win.statusBar().showMessage(tr("還原了 {n} 個圖層").format(n=n or 0), 4000)

    def export(self, kid):
        """匯出成 KiaseDesign 設計檔: the static compound as a .kdesign; asked whether its pictures go into the file."""
        win = self.win
        comp = win.proj["compounds"][kid]
        path, _ = QFileDialog.getSaveFileName(win, tr("匯出成 KiaseDesign 設計檔"), (comp.get("name") or "design") + ".kdesign", FILTER)
        if not path:
            return None
        if not path.lower().endswith(".kdesign"):
            path += ".kdesign"
        embed = self.ask_embed()
        if embed is None:
            return None
        try:
            kdesign.export(win.proj, [kid], path, embed=embed)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(win, tr("匯出失敗"), f"{path}\n{exc}")
            return None
        win.statusBar().showMessage(tr("已匯出：{path}").format(path=path), 5000)
        return path

    def ask_embed(self):
        """Whether the pictures go into the file (True), are linked (False), or None (cancelled)."""
        box = QMessageBox(QMessageBox.Question, tr("匯出成 KiaseDesign 設計檔"), tr("要把圖片也封裝進檔案嗎？"), QMessageBox.NoButton, self.win)
        yes = box.addButton(tr("封裝圖片"), QMessageBox.AcceptRole)
        no = box.addButton(tr("只記路徑"), QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(yes)
        box.exec()
        got = box.clickedButton()
        return True if got is yes else False if got is no else None

    def unlink(self, kid):
        """中斷連結: an ordinary compound from now on."""
        if kdesign.link_of(self.win.proj, kid):
            self.win.apply_root("中斷 KiaseDesign 連結", kdesign.unlink, kid)
            self.handled.pop(kid, None)
            self.told.pop(kid, None)
            self.watch()
