"""下載管理: the files the program fetches when first needed (自動字幕's and AI 去背's models), downloaded in the background. One manager
for the whole program (manager()): a download goes on when the dialog that started it closes (在背景下載), 設定 ▸ 下載 shows
each one's progress and can start, stop or delete it, and the window says when one is done.

manager().items are what can be downloaded: key -> Item (its name, size, where it goes, and how it is fetched). A thread per download;
its progress reaches the window through queued signals."""
import os
import threading
import time

from PySide6.QtCore import QCoreApplication, QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QPushButton, QWidget

from .. import autosub, matting
from ..i18n import tr

RUNNING, DONE, FAILED, CANCELLED = "running", "done", "failed", "cancelled"


class Item:
    def __init__(self, key, name, size, path, fetch, present):
        self.key, self.name, self.size, self.path, self.fetch, self.present = key, name, size, path, fetch, present
        # (path(), fetch(progress(done, total), cancelled()), present(): whether it is downloaded)


def _items():
    out = {}
    for key, name, size, model in autosub.downloads():
        out[key] = Item(key, name, size, lambda m=model: autosub.model_path(m),
                        lambda progress, cancelled, m=model: autosub.download_model(m, progress, cancelled),
                        lambda m=model: autosub.has_model(m))
    for key, name, size in matting.downloads():
        out[matting_key(key)] = Item(matting_key(key), name, size, lambda k=key: matting.model_path(k),
                                     lambda progress, cancelled, k=key: matting.download_model(k, progress, cancelled),
                                     lambda k=key: matting.has_model(k))
    return out


class Job:
    def __init__(self, item):
        self.item = item
        self.done, self.total = 0, item.size
        self.state, self.error = RUNNING, ""
        self.stop = False
        self.thread = None

    def percent(self):
        return 100 * self.done // max(self.total, 1)


class Manager(QObject):
    changed = Signal(str)                            # key: its progress or state changed
    finished = Signal(str, str)                      # key, state (DONE / FAILED / CANCELLED)
    _progress = Signal(str, int, int)                # (from the download's thread)
    _ended = Signal(str, str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = _items()
        self.jobs = {}                               # key -> the last Job of it (running or ended)
        self._progress.connect(self._on_progress)
        self._ended.connect(self._on_ended)

    def job(self, key):
        return self.jobs.get(key)

    def running(self, key=None):
        if key is not None:
            j = self.jobs.get(key)
            return bool(j and j.state == RUNNING)
        return [k for k, j in self.jobs.items() if j.state == RUNNING]

    def start(self, key):
        """Start downloading key (already going: that one). Its Job."""
        j = self.jobs.get(key)
        if j and j.state == RUNNING:
            return j
        j = self.jobs[key] = Job(self.items[key])
        last = [0.0]

        def progress(done, total):
            now = time.monotonic()
            if now - last[0] > 0.1 or done >= total:
                last[0] = now
                self._progress.emit(key, done, total)

        def run():
            try:
                j.item.fetch(progress, lambda: j.stop)
                self._ended.emit(key, DONE, "")
            except autosub.Cancelled:
                self._ended.emit(key, CANCELLED, "")
            except Exception as exc:                 # (any failure is the download's, said on its row)
                self._ended.emit(key, CANCELLED if j.stop else FAILED, str(exc))

        j.thread = threading.Thread(target=run, name="download " + key, daemon=True)
        j.thread.start()
        self.changed.emit(key)
        return j

    def cancel(self, key):
        j = self.jobs.get(key)
        if j and j.state == RUNNING:
            j.stop = True

    def delete(self, key):
        """Remove the downloaded file."""
        self.cancel(key)
        path = self.items[key].path()
        if os.path.exists(path):
            os.remove(path)
        self.jobs.pop(key, None)
        self.changed.emit(key)

    def _on_progress(self, key, done, total):
        j = self.jobs.get(key)
        if j and j.state == RUNNING:
            j.done, j.total = done, total
            self.changed.emit(key)

    def _on_ended(self, key, state, error):
        j = self.jobs.get(key)
        if not j:
            return
        j.state, j.error = state, error
        if state == DONE:
            j.done = j.total
        self.changed.emit(key)
        self.finished.emit(key, state)


_manager = None


def manager():
    global _manager
    if _manager is None:
        _manager = Manager(QCoreApplication.instance())
    return _manager


def model_key(model):
    """The download key of an autosub model name ("small", "vad")."""
    return "whisper:" + model


def matting_key(model):
    """The download key of an AI 去背 model ("birefnet", "sam-encoder", "sam-decoder")."""
    return "matting:" + model


def _mb(n):
    return f"{n / 1_000_000:.0f} MB" if n >= 1_000_000 else f"{n / 1_000_000:.1f} MB"


class DownloadsPage(QWidget):
    """設定 ▸ 下載: every item, downloaded or not, with its progress and 下載 / 取消 / 刪除."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.m = manager()
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(2, 1)
        self.rows = {}
        for r, (key, item) in enumerate(self.m.items.items()):
            name = QLabel(item.name)
            size = QLabel(_mb(item.size))
            size.setStyleSheet("color: #9a9aa0;")
            state = QLabel()
            bar = QProgressBar()                     # (long, beside the state; its numbers are the state's text, not drawn on it)
            bar.setRange(0, 100)
            bar.setTextVisible(False)
            bar.setMinimumWidth(bar.fontMetrics().horizontalAdvance("M") * 12)
            state.setMinimumWidth(state.fontMetrics().horizontalAdvance("888 MB / 888 MB") + 4)   # (the bar stays put as the numbers change)
            cell = QWidget()
            line = QHBoxLayout(cell)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(8)
            line.addWidget(state)
            line.addWidget(bar, 1)
            line.addStretch(0)
            act = QPushButton()                      # (one button a row - 下載 / 取消 / 刪除 - so they line up)
            act.setMinimumWidth(act.fontMetrics().horizontalAdvance("M") * 7)
            act.clicked.connect(lambda _=False, k=key: self._act(k))
            for c, w in enumerate((name, size, cell, act)):
                grid.addWidget(w, r, c)
            self.rows[key] = (state, bar, act)
            self._show(key)
        folder = QPushButton(tr("開啟資料夾"))
        folder.clicked.connect(self._open_folder)
        grid.addWidget(folder, len(self.rows), 0, 1, 2, Qt.AlignLeft)
        self.m.changed.connect(self._show)

    def _show(self, key):
        if key not in self.rows:
            return
        state, bar, act = self.rows[key]
        item, j = self.m.items[key], self.m.job(key)
        running = bool(j and j.state == RUNNING)
        present = item.present()
        bar.setVisible(running)
        if running:
            bar.setValue(j.percent())
            state.setText(f"{_mb(j.done)} / {_mb(j.total)}")
        elif present:
            state.setText(tr("已下載", "download"))
        elif j and j.state == FAILED:
            state.setText(tr("下載失敗：{e}").format(e=j.error))
        else:
            state.setText(tr("未下載"))
        state.setToolTip(state.text())
        act.setText(tr("取消") if running else tr("刪除") if present else tr("下載", "action"))

    def _act(self, key):
        if self.m.running(key):
            self.m.cancel(key)
        elif self.m.items[key].present():
            self._delete(key)
        else:
            self.m.start(key)

    def _delete(self, key):
        item = self.m.items[key]
        if QMessageBox.question(self, tr("刪除"), tr("刪除已下載的「{name}」？要用時會再下載一次。").format(name=item.name)) == QMessageBox.Yes:
            try:
                self.m.delete(key)
            except OSError as exc:
                QMessageBox.warning(self, tr("刪除"), str(exc))

    def _open_folder(self):
        folder = os.path.dirname(autosub.data_dir())            # (the models of every feature lie in folders of their own beside each other)
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
