"""Context menus (and dialogs shown without exec()) that were closed are thrown away.

`menu = QMenu(self)` ... `menu.exec(pos)`: when the function ends nothing in the program has the menu any more, but Qt keeps it
for as long as its parent (the main window, the timeline) lives - every right click left one more hidden menu behind: its
actions, its memory (about 190 KB as a window of its own) and, on Windows, two of the system's GDI and USER objects (a process
has 10 000 of each: a long day of right clicks is thousands). A dialog run by exec() is not kept so - PySide gives it back to
Python there, and it goes with its last name - but one opened by show() or open() with a parent is.
(So one run by exec() is not looked at here at all. It has one reference less than one its parent holds, and one that a closure
alone still held - what an export calls when it is done - looked like one nobody holds: it was deleted, and using it crashed.)

Every SWEEP_MS, sweep() deletes the hidden ones that nothing can use again:
- a QMenu or a QDialog that is a window, hidden, with a parent (one without is Python's own and goes with its last name, and so
  does one that exec() gave back to Python);
- that was open once: a menu that was run by exec() (winmenu.Menu.exec marks it - a menu a button or another menu's action opens
  is never run that way, and one that still belongs to a button, a menu bar or a menu is left alone), a dialog that was shown;
- and that Python does not hold: its wrapper has only the references every parented widget has (measured with a menu made for it,
  so a change in PySide's bookkeeping moves both). A menu in a variable, an attribute, a closure: one reference more, and it stays.
"""
import sys

import shiboken6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QMenu

SWEEP_MS = 20_000
RAN = "kcRan"                   # the property of a menu that was run by exec()
PROBE = "kcProbe"               # the name of the menu a sweep measures with


def candidates():
    """The hidden menus that were run and dialogs that were shown, with a parent (the sweep's probe among them)."""
    out = []
    for w in QApplication.topLevelWidgets():
        if not isinstance(w, (QDialog, QMenu)) or w.isVisible() or w.parent() is None or shiboken6.ownedByPython(w):
            continue
        if isinstance(w, QMenu):
            if not w.property(RAN) or w.menuAction().associatedObjects():
                continue
        elif not w.testAttribute(Qt.WA_WState_ExplicitShowHide):     # (never shown: somebody means to open it yet)
            continue
        out.append(w)
    return out


def sweep():
    """Delete what can be deleted (see the top); how many."""
    app = QApplication.instance()
    if app is None or app.activePopupWidget() is not None:
        return 0
    parent = next((w for w in app.topLevelWidgets() if w.isVisible() and not isinstance(w, (QDialog, QMenu))), None)
    if parent is None:
        return 0
    probe = QMenu(parent)                                # a menu nothing holds, found and counted as the others are: what
    probe.setObjectName(PROBE)                           # its count is, is what "nothing holds it" looks like here
    probe.setProperty(RAN, True)
    del probe
    counted = [(w, sys.getrefcount(w)) for w in candidates()]
    base = min((n for w, n in counted if w.objectName() == PROBE), default=None)
    gone = 0
    for w, n in counted:
        if w.objectName() == PROBE:
            w.deleteLater()
        elif base is not None and n <= base and shiboken6.isValid(w):
            w.deleteLater()
            gone += 1
    return gone


def install(win):
    """Sweep every SWEEP_MS for as long as win lives."""
    timer = QTimer(win, interval=SWEEP_MS)
    timer.timeout.connect(sweep)
    timer.start()
    return timer
