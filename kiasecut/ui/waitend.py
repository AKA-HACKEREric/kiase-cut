"""Waiting for work on threads when a project closes and when the program ends: for what was told to stop, and for what is not stopped but let
finish (files being copied, a picture being written).

It stops within a few tenths of a second as a rule. But a thread that waits for a program which does not answer (an ffmpeg or ffprobe
that hangs on a file, a drive that is gone) hears nothing until that does: the window stood still for 15 s, once for the project and once
more for the program, and said nothing. wait() says after QUIET_S what it waits for, the window goes on being drawn, and 不等了 ends the
waiting.

What was not waited for goes on by itself, and must not be let go of: Qt ends the whole program (abort, a crash to the user) when a QThread
that runs is destroyed. park() holds it until it has ended, and when the program ends before that, leave() ends the process itself, and the
ffmpegs it started with it."""
import atexit
import gc
import logging
import os
import signal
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
NAMELESS_S = 0.5                 # a program just started has no name yet (/proc/PID/cmdline is empty: 23 ms were seen on a busy computer): asked again so long
_parked = []                     # [(whether it runs, what to do once it has ended, whatever is held)]
_timer = None


class WaitDialog(QDialog):
    """What is waited for, until all of it has ended (accepted) or 不等了 (rejected)."""

    def __init__(self, win, works, finishing=()):
        super().__init__(win)
        self.works, self.finishing = works, finishing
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
        left = [tr("、").join(dict.fromkeys(what for what, runs in works if runs())) for works in (self.works, self.finishing)]
        if not any(left):
            self.accept()
            return
        said = [tr("正在停止：{what}").format(what=left[0])] if left[0] else []
        if left[1]:
            said.append(tr("等它做完：{what}（按「不等了」會中斷）").format(what=left[1]))
        self.what.setText("\n".join(said))


def wait(win, works, finishing=()):
    """Wait for works, [(what the user knows it by, a function: whether it still runs)], which were told to stop, and for finishing, the same
    of what was not. -> those that run yet: the user did not want to wait."""
    works, finishing = list(works), list(finishing)
    end = time.monotonic() + QUIET_S
    while any(runs() for _what, runs in works + finishing) and time.monotonic() < end:
        time.sleep(0.01)
    if any(runs() for _what, runs in works + finishing):
        dlg = WaitDialog(win, works, finishing)
        dlg.setWindowModality(Qt.ApplicationModal)
        dlg.exec()
        dlg.deleteLater()
    return [w for w in works + finishing if w[1]()]


def park(runs, then, held=None):
    """Work that goes on though nobody waits for it: held until it has ended; then() is called after that."""
    global _timer
    _parked.append((runs, then, held))
    if _timer is None:
        _timer = QTimer(interval=PARKED_MS)
        _timer.timeout.connect(_look)
    _timer.start()


def end(win, works, finishing=(), held=None):
    """Wait for works that were told to stop, and for finishing, which were not (wait()); what the user does not wait for is parked, with
    held, and not asked about again."""
    works, finishing = ([w for w in ws if not any(p[0] == w[1] for p in _parked)] for ws in (works, finishing))
    for _what, runs in wait(win, works, finishing):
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


def _end_ffmpegs():
    """The ffmpegs and ffprobes this program started and nobody ended: one that does not answer stayed for good. (On Windows they go with the
    program by themselves: winjob.py. No other program it started is touched: the file manager, KiaseDesign.)"""
    if not sys.platform.startswith(("linux", "android")):
        return
    from ..build import find_ffmpeg, find_ffprobe         # (not needed before: a window closes without them)
    names = {os.path.basename(p) for p in (find_ffmpeg(), find_ffprobe()) if p}
    end = time.monotonic() + NAMELESS_S
    left = list(filter(str.isdigit, os.listdir("/proc")))
    while left:
        nameless = []
        for pid in left:
            try:
                with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
                    state, parent = f.read().rpartition(")")[2].split()[:2]
                if int(parent) != os.getpid() or state == "Z":
                    continue
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    name = os.path.basename(os.fsdecode(f.read().split(b"\0")[0]))
                if name in names:
                    os.kill(int(pid), signal.SIGKILL)
                elif not name:
                    nameless.append(pid)
            except (OSError, ValueError):                # (it has ended meanwhile)
                pass
        left = nameless if time.monotonic() < end else []
        if left:
            time.sleep(0.005)


def leave(code):
    """The program's event loop has ended with code, which is given back. When a thread runs yet - one that was not waited for, or one
    nobody thought of - the process ends here: what is to be done at the end is done (atexit), but nothing is taken apart."""
    global _timer
    if "kiasecut.fieldflags" in sys.modules:              # (that its ffmpeg is ended now says nothing about the file)
        sys.modules["kiasecut.fieldflags"].close()
    _end_ffmpegs()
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
