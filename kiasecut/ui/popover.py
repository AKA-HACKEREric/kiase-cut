"""Popover (彈出面板): the small panel that opens under a button (時基's settings, 播放設定) - one component, so the way they look and
the way they come in is one thing.

A child widget of the button's window (inplace.Overlay: no window of its own, a click outside closes it, Esc closes it). It comes in
as CSS has it:   translate: 0 25px -> 0 0;  opacity: 0 -> 1;  .3s cubic-bezier(0, 0, 0, 1)

    pop = Popover(button)                  # or Popover(button, content=widget): the widget is laid in it, and given back when it closes
    pop.layout_in(QFormLayout)             # (or lay content out in it yourself: it is a QFrame)
    pop.place(button, button.rect())
    pop.run(focus_widget)                  # until it is closed
"""
import shiboken6
from PySide6.QtCore import QEasingCurve, QPointF, QVariantAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect, QVBoxLayout

from .. import theme
from . import inplace

SLIDE = 25                                 # px it comes up from
DURATION_MS = 300


def curve():
    """cubic-bezier(0, 0, 0, 1)."""
    c = QEasingCurve(QEasingCurve.BezierSpline)
    c.addCubicBezierSegment(QPointF(0, 0), QPointF(0, 1), QPointF(1, 1))
    return c


class Popover(inplace.Overlay):
    def __init__(self, widget, content=None):
        super().__init__(widget)
        self.setObjectName("popover")
        self.setStyleSheet(theme.sheet("QFrame#popover { background: @raised; border: 1px solid @frame; border-radius: 0; }"))
        self.content = content
        self._home = content.parentWidget() if content is not None else None     # (where it is given back to)
        self._anim = None
        self._base = None
        if content is not None:
            lay = QVBoxLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(content)
            content.show()

    def place(self, widget, rect):
        """Just under rect of widget (its coordinates), inside the window (above it when there is no room below)."""
        win = self.window()
        self.adjustSize()
        r = inplace.window_rect(widget, rect)
        w, h = self.sizeHint().width(), self.sizeHint().height()
        y = r.bottom() + 2 if r.bottom() + 2 + h <= win.height() else max(0, r.top() - h - 2)
        self.setGeometry(max(0, min(r.left(), win.width() - w)), y, w, h)
        self._base = self.pos()

    def showEvent(self, e):
        super().showEvent(e)
        if self._anim is not None or self._base is None:
            return
        fx = QGraphicsOpacityEffect(self)
        fx.setOpacity(0.0)
        self.setGraphicsEffect(fx)
        self.move(self._base.x(), self._base.y() + SLIDE)
        a = self._anim = QVariantAnimation(self)
        a.setStartValue(0.0)
        a.setEndValue(1.0)
        a.setDuration(DURATION_MS)
        a.setEasingCurve(curve())
        a.valueChanged.connect(self._step)
        a.finished.connect(self._landed)
        a.start()

    def _step(self, v):
        t = float(v)
        fx = self.graphicsEffect()
        if fx is not None:
            fx.setOpacity(t)
        self.move(self._base.x(), round(self._base.y() + SLIDE * (1.0 - t)))

    def _landed(self):
        self.move(self._base)
        self.setGraphicsEffect(None)           # (the effect would draw it through a picture for as long as it is up)

    def about_to_finish(self, ok):
        if self._anim is not None:
            self._anim.stop()
        c = self.content
        if c is not None and shiboken6.isValid(c):
            c.hide()
            # given back (it is made once and opened many times) to where it came from - not to this popover's window: under a
            # button in a floating panel that window is the floating one, and the content was deleted with it when the panel was
            # put back or the layout changed; the next J / L (播放速度) then read a box that was gone, and the program ended
            home = self._home if self._home is not None and shiboken6.isValid(self._home) else None
            c.setParent(home)
