"""Shift, Ctrl or Alt pressed or let go in the middle of a drag counts at once, not at the mouse's next move: the drag is told again where
the pointer is, with the keys as they are now. One watcher on the application (appevents.py), for every widget that is dragged in."""
import shiboken6
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QWidget

from . import appevents

KEYS = {Qt.Key_Shift: Qt.ShiftModifier, Qt.Key_Control: Qt.ControlModifier, Qt.Key_Alt: Qt.AltModifier}

ENDS = (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.DragEnter, QEvent.DragMove, QEvent.DragLeave, QEvent.Drop)

_last = None                 # (widget, where in it, where on the screen, the buttons, the keys held) of the drag's last move
_again = False               # that move is being told again


def _event(obj, e):
    global _last, _again
    t = e.type()
    if t == QEvent.MouseMove:
        if not _again and isinstance(obj, QWidget):          # (one that nobody took goes on to the parent: the last one has it)
            _last = (obj, QPointF(e.position()), QPointF(e.globalPosition()), e.buttons(), e.modifiers()) if e.buttons() else None
        return False
    if t in ENDS:                                            # (Qt's own drag and drop keeps the release to itself: it ends this drag as it enters the window it began in)
        _last = None
        return False
    bit = KEYS.get(e.key())
    if bit is None or _last is None or _again or e.isAutoRepeat():
        return False
    widget, at, screen, buttons, was = _last
    mods = was | bit if t == QEvent.KeyPress else was & ~bit
    if mods == was:                                          # (the same key comes to the window, then to the widget with the focus)
        return False
    if not shiboken6.isValid(widget):
        _last = None
        return False
    _last = (widget, at, screen, buttons, mods)
    _again = True
    try:
        QApplication.sendEvent(widget, QMouseEvent(QEvent.MouseMove, at, screen, Qt.NoButton, buttons, mods))
    finally:
        _again = False
    return False


_installed = False


def install():
    global _installed
    if not _installed:
        _installed = True
        appevents.watch(QApplication.instance(), [QEvent.MouseMove, *ENDS, QEvent.KeyPress, QEvent.KeyRelease], _event,
                        first=True)                          # (a number box's drag takes its moves: spindrag.py)
