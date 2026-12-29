"""Ctrl + the wheel over a value changes it, everywhere, and nothing else does (the wheel over a number box, a menu, a slider
or a check box, Qt's own or ours, scrolls what is under it instead: the event goes on to the box's parent):
a number goes up / down by 0.01 a notch (a whole number by one), a slider by its step, a check box is ticked by up and cleared by
down, a menu goes to the previous / next choice. A number box being typed in (it has the focus) takes the wheel without Ctrl too. The node editor's own fields (drawn, not widgets) do the same through NodeEditor.ctrl_wheel."""
import shiboken6
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (QAbstractScrollArea, QAbstractSlider, QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QDoubleSpinBox,
                               QScrollBar, QSpinBox)

from . import appevents, mousebind, wheel

STEP = 0.01                                        # a notch of a decimal number


def target(w):
    """The value widget `w` is (or is part of): a number box, a slider, a check box or a combo box; else None."""
    for _ in range(4):
        if w is None:
            return None
        if isinstance(w, (QScrollBar, QAbstractScrollArea)):     # (a list or view - an open combo box's drop-down too: it scrolls itself)
            return None
        if isinstance(w, (QAbstractSpinBox, QCheckBox, QComboBox, QAbstractSlider)):
            return w
        w = w.parentWidget()
    return None


def step_of(spin):
    own = getattr(spin, "wheel_step", None)                 # (a box that says its own: the frame rate's, a whole fps)
    if own:
        return float(own)
    if isinstance(spin, QDoubleSpinBox):
        return max(STEP, 10.0 ** -spin.decimals()) if spin.decimals() > 0 else 1.0
    return float(spin.singleStep()) if isinstance(spin, QSpinBox) else 1.0


def change(w, steps):
    """Move the value of widget w by `steps` notches (up positive)."""
    if isinstance(w, QCheckBox):
        if w.isChecked() != (steps > 0) and w.isEnabled():
            w.click()
    elif isinstance(w, QComboBox):
        i = w.currentIndex()
        direction = -1 if steps > 0 else 1                  # (up: the one before, as Qt's own wheel on a combo box)
        model = w.model()
        for _ in range(abs(steps)):
            j = i + direction
            while 0 <= j < w.count() and not model.flags(model.index(j, 0)) & Qt.ItemIsEnabled:
                j += direction
            if not 0 <= j < w.count():
                break
            i = j
        if i != w.currentIndex():
            w.setCurrentIndex(i)
            text = w.itemText(i)                             # (before: what listens to `activated` may make the panel again, this box with it)
            w.activated.emit(i)
            if shiboken6.isValid(w):
                w.textActivated.emit(text)
    elif isinstance(w, QAbstractSlider):
        w.setValue(w.value() + steps * max(1, w.singleStep()))
    elif isinstance(w, QAbstractSpinBox):
        step = step_of(w)
        lo, hi = w.minimum(), w.maximum()
        soft = getattr(w, "soft", None)                     # (as dragging: inside the soft limits, or where it is when already past them)
        v = w.value()
        if soft:
            lo, hi = max(lo, min(soft[0], v)), min(hi, max(soft[1], v))
        new = min(max(v + steps * step, lo), hi)
        if isinstance(w, QDoubleSpinBox):
            new = round(new, max(w.decimals(), 2))
        if getattr(w, "mixed", False):
            w.mixed = False
        if new != v:
            from . import motion
            motion.hop_of(w).kick(1 if new > v else -1)
        w.setValue(type(v)(new))


def focused(w):
    """Whether number box w is the one being typed in (the wheel alone changes it then)."""
    f = QApplication.focusWidget()
    return isinstance(w, (QSpinBox, QDoubleSpinBox)) and f is not None and (f is w or f is w.lineEdit())


def _pass_on(w, obj, e):
    """The wheel is not for the value widget w: the widget around it (a scroll area) gets it."""
    parent = w.parentWidget()
    up = parent
    while up is not None:                                    # (the view of the nearest scroll area around it, else its parent)
        area = up.parentWidget()
        if isinstance(area, QAbstractScrollArea) and up is area.viewport():
            parent = up
            break
        up = area
    if parent is None:
        return
    pos = obj.mapTo(parent, e.position().toPoint()) if obj is not parent else e.position().toPoint()
    again = QWheelEvent(pos, e.globalPosition(), e.pixelDelta(), e.angleDelta(), e.buttons(), e.modifiers(), e.phase(),
                        e.inverted())
    QApplication.sendEvent(parent, again)


def _wheel(obj, e):
    w = target(obj if hasattr(obj, "parentWidget") else None)
    if w is None:
        return False
    if not mousebind.value_wheel(e.modifiers()) and not (e.modifiers() == Qt.NoModifier and focused(w)):
        # (按鍵行為's 數值欄位: Ctrl alone changes the value - and the wheel alone a focused number box;
        # any other wheel does not)
        _pass_on(w, obj, e)
        return True
    if not w.isEnabled():
        return False
    steps = wheel.whole_notches(e, w)
    if steps:
        change(w, steps)
    return True


_installed = False


def install():
    global _installed
    if not _installed:
        _installed = True
        appevents.watch(QApplication.instance(), [QEvent.Wheel], _wheel, first=True)
