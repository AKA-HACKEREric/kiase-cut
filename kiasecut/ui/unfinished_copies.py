"""沒複製完的檔案: copies that were cut off (kiasecut/unfinished.py) stay on the disk until the user deletes them. A button over the media
library's list says how many there are and how big (the project's own over 專案, the Library's over 我的 Library; none, no button) and opens
the list of them, where the ones picked go to the recycle bin."""
import datetime
import os

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget

from .. import unfinished, workspace
from ..i18n import tr
from .relink_dialog import DIM, PathLabel

LATER_MS = 1500                  # after the library itself was read: a project that opens has other things to do first
NAMED = 20                       # so many names in the question itself; all of them under its 詳細


def called(file):
    """What the list and the questions call it."""
    return file.name or tr("不知道是什麼檔案（{name}）").format(name=os.path.basename(file.path))


class Place:
    """One of the two places, and what was found there. folder(): where it is now (None: nowhere)."""

    def __init__(self, title, folder, button):
        self.title, self.folder, self.button = title, folder, button
        self.looked = None                                   # the folder `files` were found in
        self.files = []

    def show(self, files, folder):
        self.files, self.looked = files, folder
        self.button.setText(tr("沒複製完的檔案（{n} 個，{size}）…").format(n=len(files), size=workspace.show_size(sum(f.size for f in files))))
        self.button.setVisible(bool(files))


class UnfinishedCopies(QObject):
    """win: MainWindow (its library panels and the timers that read them must be there already)."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.busy = False
        self.places = {
            "project": Place("Media", lambda: workspace.media_dir(win.root) if win.proj and win.root else None, self._button("project")),
            "mine": Place("Library", lambda: win.ulib.root if win.ulib else None, self._button("mine"))}
        lay = win.library.layout()
        lay.insertWidget(lay.indexOf(win.library.collect_btn) + 1, self.places["project"].button)
        row = QHBoxLayout()
        row.setContentsMargins(4, 0, 4, 0)
        row.addWidget(self.places["mine"].button)
        win.mine_pages["library"].layout().insertLayout(1, row)
        self.timer = QTimer(self, singleShot=True, interval=LATER_MS)
        self.timer.timeout.connect(self._look)
        for t in (win.sync_timer, win.ul_timer):             # (the folders are read again: one of them changed, or was just opened)
            t.timeout.connect(self.soon)

    def _button(self, key):
        b = QPushButton()
        b.clicked.connect(lambda: UnfinishedDialog(self, self.places[key]).exec())
        b.hide()
        return b

    def soon(self):
        self.timer.start()

    def opened(self):
        """Another project is shown: what was found in the last one's folder is not this one's."""
        place = self.places["project"]
        if place.looked != place.folder():
            place.show([], None)

    def _look(self):
        if self.win.closing:
            return
        if self.busy:
            self.soon()
            return
        self.busy = True
        folders = {key: place.folder() for key, place in self.places.items()}

        def work(_progress):
            unfinished.tidy()
            return {key: unfinished.find(folder) if folder else [] for key, folder in folders.items()}

        def done(found):
            self.busy = False
            for key, files in found.items():
                if self.places[key].folder() == folders[key]:
                    self.places[key].show(files, folders[key])
                else:
                    self.soon()

        def failed(msg):
            self.busy = False
            self.win.statusBar().showMessage(tr("整理素材庫失敗：{msg}").format(msg=msg), 6000)

        self.win.run_task(tr("整理素材庫"), work, done, failed)

    def delete(self, place, files, parent):
        """Put files in the recycle bin, after a yes; those that were written to since they were found are left. The ones that are gone."""
        names = [called(f) for f in files]
        box = QMessageBox(QMessageBox.Question, tr("刪除"), tr("要把這 {n} 個沒複製完的檔案移到資源回收筒嗎？").format(n=len(files))
                          + "\n\n" + "\n".join(names[:NAMED] + ["…"] * (len(names) > NAMED)), QMessageBox.Yes | QMessageBox.No, parent)
        box.setTextFormat(Qt.PlainText)
        box.setDefaultButton(QMessageBox.No)
        if len(names) > NAMED:
            box.setDetailedText("\n".join(names))
        if box.exec() != QMessageBox.Yes:
            return []
        gone, left = [], []
        for f, name in zip(files, names):
            if not os.path.lexists(f.path):                  # (the user was quicker, in the file manager)
                gone.append(f)
            elif not unfinished.unchanged(f):
                left.append(tr("{name}：找到之後又有變動").format(name=name))
            else:
                try:
                    self.win.trash(f.path)
                    gone.append(f)
                except OSError as exc:
                    left.append(f"{name}：{exc}")
        place.show([f for f in place.files if f not in gone], place.looked)
        if left:
            box = QMessageBox(QMessageBox.Warning, tr("刪除"), tr("沒有刪除：") + "\n\n" + "\n".join(left), QMessageBox.Ok, parent)
            box.setTextFormat(Qt.PlainText)
            box.exec()
        return gone


class Row(QFrame):
    def __init__(self, dialog, file):
        super().__init__()
        self.file = file
        self.setFrameShape(QFrame.StyledPanel)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        self.box = QCheckBox()
        self.box.toggled.connect(dialog.picked)
        lay.addWidget(self.box)
        mid = QVBoxLayout()
        mid.setSpacing(2)
        top = QHBoxLayout()
        name = PathLabel()
        name.setText(called(file))
        name.setToolTip(tr("原檔：{path}").format(path=file.source) if file.source else "")
        if file.name:
            f = name.font()
            f.setBold(True)
            name.setFont(f)
        top.addWidget(name, 1)
        about = QLabel(f"{workspace.show_size(file.size)} · {datetime.datetime.fromtimestamp(file.at):%Y-%m-%d %H:%M}")
        top.addWidget(about)
        mid.addLayout(top)
        where = PathLabel()
        where.say(dialog.where(file.path), DIM, file.path)
        mid.addWidget(where)
        lay.addLayout(mid, 1)
        self.reveal = QPushButton(tr("在檔案總管中顯示"))
        self.reveal.setAutoDefault(False)
        self.reveal.clicked.connect(lambda: dialog.control.win.reveal_path(file.path))
        lay.addWidget(self.reveal)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.box.toggle()


class UnfinishedDialog(QDialog):
    """The cut off copies of a place, the ones to delete ticked."""

    def __init__(self, control, place):
        super().__init__(control.win)
        self.control, self.place = control, place
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(tr("沒複製完的檔案"))
        lay = QVBoxLayout(self)
        body = QWidget()
        self.lines = QVBoxLayout(body)
        self.lines.setContentsMargins(0, 0, 0, 0)
        self.lines.setSpacing(4)
        self.rows = [Row(self, f) for f in place.files]
        for r in self.rows:
            self.lines.addWidget(r)
        self.lines.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setWidget(body)
        lay.addWidget(area, 1)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.delete = QPushButton(tr("刪除選取的"))
        self.delete.clicked.connect(self.delete_picked)
        close = QPushButton(tr("關閉"))
        close.clicked.connect(self.reject)
        for b in (self.delete, close):
            b.setAutoDefault(False)
            bottom.addWidget(b)
        lay.addLayout(bottom)
        self.resize(680, max(240, min(560, 100 + 66 * len(self.rows))))
        self.picked()

    def where(self, path):
        """The folder path is in, from the place's own on: Media/訪談."""
        rel = os.path.relpath(os.path.dirname(path), self.place.looked).replace("\\", "/")
        return self.place.title + ("" if rel == "." else "/" + rel)

    def picked(self, _on=False):
        self.delete.setEnabled(any(r.box.isChecked() for r in self.rows))

    def delete_picked(self):
        gone = self.control.delete(self.place, [r.file for r in self.rows if r.box.isChecked()], self)
        for r in [r for r in self.rows if r.file in gone]:
            self.rows.remove(r)
            self.lines.removeWidget(r)
            r.deleteLater()
        self.picked()
        if not self.rows:
            self.accept()
