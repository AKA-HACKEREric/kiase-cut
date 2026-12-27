"""防手震…'s progress window: stabilize.analyse on a thread, with 停止. It does not hold the program: the user goes on working beside it.
analysed(path or None, why there is none) comes once, unless the project is closed first (stop_behind)."""
from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QProgressDialog

from .. import stabilize
from ..i18n import tr
from . import closedwindows


class Job(QThread):
    moved = Signal(int, int)
    ended = Signal(object, str)

    def __init__(self, clip, fps):
        super().__init__()
        self.clip, self.fps = clip, fps
        self.frames = None                               # (what reads the file)

    def _reading(self, frames):
        self.frames = frames
        if self.isInterruptionRequested():               # (told to stop just before)
            frames.abort()

    def stop(self):
        """Told to stop from the window's thread: also when it waits for an ffmpeg that does not answer."""
        self.requestInterruption()
        if self.frames is not None:
            self.frames.abort()

    def run(self):
        try:
            path = stabilize.analyse(self.clip, self.fps, progress=self.moved.emit, cancelled=self.isInterruptionRequested, reading=self._reading)
        except Exception as exc:                         # (said, never a crash: a file gone, ffmpeg missing, stopped)
            self.ended.emit(None, str(exc))
            return
        self.ended.emit(path, "")


class StabilizeDialog(QProgressDialog):
    analysed = Signal(object, str)

    def __init__(self, clip, fps, parent):
        """clip: a copy of the clip (it is read on the thread)."""
        super().__init__(tr("分析畫面的晃動…"), tr("停止"), 0, 100, parent)
        self.setWindowTitle(tr("防手震"))
        self.setMinimumDuration(0)
        self.stopped = False                             # (stop_behind: what the thread said before that may still be on its way here)
        self.job = Job(clip, fps)
        self.job.moved.connect(self._moved)
        self.job.ended.connect(self._ended)
        self.canceled.connect(self.job.stop)

    def start(self):
        closedwindows.keep(self)
        self.setValue(0)
        self.job.start()

    def _moved(self, n, total):
        if not self.wasCanceled() and not self.stopped:
            self.setValue(int(100 * n / max(total, 1)))

    def _ended(self, path, error):
        if self.stopped:
            return
        self.reset()
        self.job.wait()
        self.analysed.emit(path, error)
        self.deleteLater()

    def stop_behind(self):
        """See closedwindows.stop."""
        self.stopped = True
        self.reset()
        self.job.stop()
        return tr("防手震的分析"), self.job.isRunning
