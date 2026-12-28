"""沒複製完的檔案: copies that were cut off (kiasecut/unfinished.py) stay on the disk until the user deletes them. A button over the media
library's list says how many there are and how big (the project's own over 專案, the Library's over 我的 Library; none, no button) and opens
the list of them: what each was going to be, its size, date and place, and the way to it in the file manager. Nothing is deleted here."""
import datetime
import os
import sys

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from .. import unfinished, workspace
from ..i18n import tr
from .relink_dialog import DIM, PathLabel

PLATFORM = sys.platform
LATER_MS = 1500                  # after the library itself was read: a project that opens has other things to do first


def shows_files():
    """Whether there is a file manager to show a file in (Android has none a program may ask for a folder: the path can be copied)."""
    return PLATFORM != "android"


def show_file(win, path):
    """Show a cut off copy in the file manager: selected in Windows' Explorer; elsewhere its folder is opened. False: nothing took it."""
    if PLATFORM == "win32":
        win.reveal_path(path)
        return True
    return QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))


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

    def there(self):
        """The files, less those that are gone by now."""
        files = [f for f in self.files if os.path.lexists(f.path)]
        if files != self.files:
            self.show(files, self.looked)
        return files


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
        b.clicked.connect(lambda: self.open(self.places[key]))
        b.hide()
        return b

    def open(self, place):
        if place.there():
            UnfinishedDialog(self, place).exec()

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
            return {key: unfinished.find(folder, library=key == "mine") if folder else [] for key, folder in folders.items()}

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

class Row(QFrame):
    def __init__(self, dialog, file):
        super().__init__()
        self.file = file
        self.setFrameShape(QFrame.StyledPanel)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        mid = QVBoxLayout()
        mid.setSpacing(2)
        top = QHBoxLayout()
        name = PathLabel()
        name.setText(file.name or tr("不知道是什麼檔案"))
        name.setToolTip(tr("原檔：{path}").format(path=file.source) if file.source else "")
        if file.name:
            f = name.font()
            f.setBold(True)
            name.setFont(f)
        top.addWidget(name, 1)
        about = QLabel(f"{workspace.show_size(file.size)} · {datetime.datetime.fromtimestamp(file.at):%Y-%m-%d %H:%M}")
        top.addWidget(about)
        mid.addLayout(top)
        self.where = PathLabel()
        self.where.say(dialog.where(file.path), DIM, file.path)
        mid.addWidget(self.where)
        self.path = QLabel(file.path)                        # (instead of `where`, when it is all there is to go by)
        self.path.setTextFormat(Qt.PlainText)
        self.path.setWordWrap(True)
        self.path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        mid.addWidget(self.path)
        lay.addLayout(mid, 1)
        self.reveal = QPushButton(tr("在檔案總管中顯示"))
        if PLATFORM != "win32":
            self.reveal.setToolTip(tr("檔名開頭是「.」，檔案總管要開啟顯示隱藏檔才看得到"))
        self.reveal.clicked.connect(lambda: show_file(dialog.control.win, file.path) or self.path_only(True))
        self.copy = QPushButton(tr("複製路徑"))
        self.copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(file.path))
        for b in (self.reveal, self.copy):
            b.setAutoDefault(False)
            lay.addWidget(b)
        self.path_only(not shows_files())

    def path_only(self, on):
        """No file manager: the whole path, to be copied."""
        for w, shown in ((self.where, not on), (self.reveal, not on), (self.path, on), (self.copy, on)):
            w.setVisible(shown)


class UnfinishedDialog(QDialog):
    """The cut off copies of a place."""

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
        close = QPushButton(tr("關閉"))
        close.clicked.connect(self.reject)
        bottom.addWidget(close)
        lay.addLayout(bottom)
        self.resize(680, max(240, min(560, 100 + 66 * len(self.rows))))

    def where(self, path):
        """path from the place's own folder on: Media/訪談/.kc-….part."""
        return self.place.title + "/" + os.path.relpath(path, self.place.looked).replace("\\", "/")

    def changeEvent(self, e):
        """Back from the file manager: what the user took away there is not listed any more."""
        super().changeEvent(e)
        if e.type() == QEvent.ActivationChange and self.isActiveWindow():
            self.refresh()

    def refresh(self):
        self.place.there()
        for r in [r for r in self.rows if r.file not in self.place.files]:
            self.rows.remove(r)
            self.lines.removeWidget(r)
            r.deleteLater()
        if not self.rows:
            self.accept()
