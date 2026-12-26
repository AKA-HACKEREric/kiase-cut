"""Waiting for work on threads that was told to stop, when a project closes and when the program ends.

It stops within a few tenths of a second as a rule. But a thread that waits for a program which does not answer (an ffmpeg or ffprobe
that hangs on a file, a drive that is gone) hears nothing until that does: the window stood still for 15 s, once for the project and once
more for the program, and said nothing. wait() says after QUIET_S what it waits for, the window goes on being drawn, and 不等了 ends the
waiting.

What was not waited for goes on by itself, and must not be let go of: Qt ends the whole program (abort, a crash to the user) when a QThread
that runs is destroyed. park() holds it until it has ended, and when the program ends before that, leave() ends the process itself."""
import atexit
import gc
import logging
import os
import sys
import time

import shiboken6
from PySide6 import QtCore
from PySide6.QtCore import Qt, QThread, QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout

from ..i18n import tr

QUIET_S = 0.4                    # so long nothing is said: most have ended by then
LOOK_MS = 50
PARKED_MS = 1000
_parked = []                     # [(whether it runs, what to do once it has ended, whatever is held)]
_timer = None


class WaitDialog(QDialog):
    """What is waited for, until all of it has ended (accepted) or 不等了 (rejected)."""

    def __init__(self, win, works):
        super().__init__(win)
        self.works = works
        self.setWindowTitle(tr("等待背景工作結束"))
        self.setModal(True)
        self.what = QLabel()
        busy = QProgressBar()
        busy.setRange(0, 0)
        self.go = QPushButton(tr("不等了"))
        self.go.setAutoDefault(False)                    # (Enter, pressed for the question before this one, does not answer this)
        self.go.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.go)
        lay = QVBoxLayout(self)
        lay.addWidget(self.what)
        lay.addWidget(busy)
        lay.addLayout(row)
        self.setMinimumWidth(340)
        self.timer = QTimer(self, interval=LOOK_MS)
        self.timer.timeout.connect(self.look)
        self.timer.start()
        self.look()

    def look(self):
        left = list(dict.fromkeys(what for what, runs in self.works if runs()))
        if not left:
            self.accept()
            return
        self.what.setText(tr("正在停止：{what}").format(what=tr("、").join(left)))


def wait(win, works):
    """Wait for works, [(what the user knows it by, a function: whether it still runs)], which were told to stop. -> those that run yet:
    the user did not want to wait."""
    works = list(works)
    end = time.monotonic() + QUIET_S
    while any(runs() for _what, runs in works) and time.monotonic() < end:
        time.sleep(0.01)
    if any(runs() for _what, runs in works):
        dlg = WaitDialog(win, works)
        dlg.setWindowModality(Qt.ApplicationModal)
        dlg.exec()
        dlg.deleteLater()
    return [w for w in works if w[1]()]


def park(runs, then, held=None):
    """Work that goes on though nobody waits for it: held until it has ended; then() is called after that."""
    global _timer
    _parked.append((runs, then, held))
    if _timer is None:
        _timer = QTimer(interval=PARKED_MS)
        _timer.timeout.connect(_look)
    _timer.start()


def end(win, works, held=None):
    """Wait for works (wait()) that were told to stop; what the user does not wait for is parked, with held, and not asked about again."""
    works = [w for w in works if not any(p[0] == w[1] for p in _parked)]
    for _what, runs in wait(win, works):
        park(runs, lambda: None, held)


def _look():
    ended = [p for p in _parked if not p[0]()]
    _parked[:] = [p for p in _parked if p not in ended]
    if not _parked and _timer is not None:
        _timer.stop()
    for _runs, then, _held in ended:
        then()


def _threads():
    """The QThreads that run, whoever started them (but the one this is called on)."""
    here = QThread.currentThread()
    return [o for o in gc.get_objects() if isinstance(o, QThread) and shiboken6.isValid(o) and o != here and o.isRunning()]


def leave(code):
    """The program's event loop has ended with code, which is given back. When a thread runs yet - one that was not waited for, or one
    nobody thought of - the process ends here: what is to be done at the end is done (atexit), but nothing is taken apart."""
    global _timer
    if any(runs() for runs, _then, _held in _parked) or _threads():
        atexit.unregister(getattr(QtCore, "__moduleShutdown", None))       # (PySide's: it destroys every QObject, the thread's too)
        atexit._run_exitfuncs()
        logging.shutdown()
        for f in (sys.stdout, sys.stderr):
            try:
                f and f.flush()
            except (OSError, ValueError):                # (a window's program has none, or it is closed)
                pass
        os._exit(code)
    _timer = None
    return code
