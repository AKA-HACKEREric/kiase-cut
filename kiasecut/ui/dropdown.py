"""Dropdown: what opens from a widget inside the window - the unrolling animation every in-window menu has, and the panel (a combo box's
groups, a long list with a search box) built on it. winmenu.py (menus) uses the same."""
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QThread, QTimer, QVariantAnimation
from PySide6.QtGui import QPainter, QPen, QRegion
from PySide6.QtWidgets import QApplication, QFrame, QWidget

import shiboken6

from .. import theme
from . import inplace, motion

DURATION_MS = 300                        # opening
CLOSE_MS = 100                           # closing (rolled up)


def curve():
    """cubic-bezier(0, .5, 0, 1): most of the change at once, a long soft end."""
    return motion.out_curve()


def global_pos(obj, e):
    """Where a mouse event is, on the screen: from its place in the widget it went to (the event's own global point is not always right)."""
    return obj.mapToGlobal(e.position().toPoint()) if isinstance(obj, QWidget) else e.globalPosition().toPoint()


class Unroll(QObject):
    """The widget shown from its top down to `t` of its height (0: nothing, 1: all of it): a mask on the widget, as clip-path is on a box.
    (A graphics effect did this by drawing the widget into a picture, and laid out the widgets inside it again every time.)"""

    def __init__(self, widget):
        super().__init__(widget)
        self.widget = widget
        self._t = 1.0

    @property
    def t(self):
        return self._t

    @t.setter
    def t(self, value):
        self._t = value
        w = self.widget
        if not shiboken6.isValid(w):
            return
        if value >= 1.0:
            w.clearMask()
        else:
            w.setMask(QRegion(0, 0, w.width(), max(1, round(w.height() * max(0.0, value)))))

    def update(self):
        pass

    def finish(self):
        if shiboken6.isValid(self.widget):
            self.widget.clearMask()


def loop_level():
    """How many event loops run inside one another here (a dialog's exec() is one more; before the program's own has begun it counts as begun).
    A handler that calls processEvents() by itself is not one: it must not do so for longer than the closing takes."""
    return max(1, QThread.currentThread().loopLevel())


def delete_back_at(widget, level):
    """widget.deleteLater(), but not before the program is back at that many event loops: what closed the widget may be a choice made in it
    that opened a dialog. Deleted in the dialog's loop, it was gone when the dialog closed and its own mouse event went on: the program ended."""
    if not shiboken6.isValid(widget):
        return
    if loop_level() > level:
        QTimer.singleShot(100, lambda: delete_back_at(widget, level))
    else:
        widget.deleteLater()


def host_for(menu, pos=None):
    """The window a menu opens in, or None (then the system's own menu does it)."""
    w = QApplication.activeModalWidget() or QApplication.activeWindow()
    if w is None or w.windowType() == Qt.Popup:
        parent = menu.parentWidget()
        w = parent.window() if parent is not None else None
    if w is None:
        return None
    w = inplace.real_window(w)
    if w.windowType() == Qt.Popup or not w.isVisible():
        return None
    return w


class Dropdown(QFrame):
    """A panel that opens from a widget, in the window (the groups of a combo box, a long list with a search box): the same unrolling as a
    menu, rolled up again on close(); a click outside or Esc closes it. Subclasses fill it and call open(global_point)."""

    def __init__(self, anchor):
        host = host_for(anchor) if anchor is not None else None
        super().__init__(host if host is not None else (anchor.window() if anchor is not None else None))
        self.fx, self.anim, self.closing = None, None, False
        self.level = 0                                         # (loop_level when it was closed)
        self.setFocusPolicy(Qt.NoFocus)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), theme.q("raised"))
        p.setPen(QPen(theme.q("frame"), 1))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        p.end()
        super().paintEvent(e)

    @property
    def host(self):
        """The window it is in: asked of Qt, not kept (winmenu.MenuPanel.host says why)."""
        return self.parentWidget()

    def bounds(self):
        """The window, in global coordinates."""
        return QRect(self.host.mapToGlobal(QPoint(0, 0)), self.host.size())

    def open(self, pos):
        """Show it with its top left corner at the global point pos, kept inside the window."""
        self.adjustSize()
        p = self.host.mapFromGlobal(pos)
        self.move(max(0, min(p.x(), self.host.width() - self.width())), max(0, min(p.y(), self.host.height() - self.height())))
        self.show()
        self.raise_()
        QApplication.instance().installEventFilter(self)
        self.fx = Unroll(self)
        self.fx.t = 0.0
        self._run(lambda s: curve().valueForProgress(s), self._opened)

    def _opened(self):
        if self.fx is not None:
            self.fx.finish()
        self.fx = None

    def _run(self, shape, done, ms=DURATION_MS):
        if self.anim is not None:
            self.anim.stop()
        anim = self.anim = QVariantAnimation(self)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(ms)

        def step(v):
            if self.fx is not None and shiboken6.isValid(self.fx):
                self.fx.t = shape(float(v))
                self.fx.update()
        anim.valueChanged.connect(step)
        anim.finished.connect(done)
        step(0.0)
        anim.start()

    def close(self):
        if self.closing or not shiboken6.isValid(self):
            return True
        self.closing, self.level = True, loop_level()
        QApplication.instance().removeEventFilter(self)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        t0 = self.fx.t if self.fx is not None and shiboken6.isValid(self.fx) else 1.0
        if self.isVisible() and t0 > 0.0:
            if self.fx is None:
                self.fx = Unroll(self)
            self._run(lambda s: t0 * curve().valueForProgress(1.0 - s), self._gone, CLOSE_MS)
        else:
            self._gone()
        return True

    def _gone(self):
        if shiboken6.isValid(self):
            self.hide()
            delete_back_at(self, self.level)

    def eventFilter(self, obj, e):
        t = e.type()
        if self.closing:
            return False
        if t in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            if not QRect(self.mapToGlobal(QPoint(0, 0)), self.size()).contains(global_pos(obj, e)):
                self.close()
                return True                                    # (the click only closes it)
        elif t == QEvent.ShortcutOverride and e.key() == Qt.Key_Escape:
            e.accept()                                         # (Esc is the open panel's: not the window's 返回上一層 shortcut)
        elif t == QEvent.KeyPress and e.key() == Qt.Key_Escape:
            self.close()
            return True
        elif t == QEvent.ApplicationDeactivate or t == QEvent.Hide and obj is self.host:     # (its window closed by the title bar's X)
            self.close()
        return False
