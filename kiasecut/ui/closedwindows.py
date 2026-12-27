"""Context menus (and dialogs shown without exec()) that were closed are thrown away.

`menu = QMenu(self)` ... `menu.exec(pos)`: when the function ends nothing in the program has the menu any more, but Qt keeps it
for as long as its parent (the main window, the timeline) lives - every right click left one more hidden menu behind: its
actions, its memory (about 190 KB as a window of its own) and, on Windows, two of the system's GDI and USER objects (a process
has 10 000 of each: a long day of right clicks is thousands). A dialog run by exec() is not kept so - PySide gives it back to
Python there, and it goes with its last name - but one opened by show() or open() with a parent is.

Every SWEEP_MS, sweep() looks for the hidden ones that nothing can use again:
- a QMenu or a QDialog that is a window, hidden, with a parent (one without is Python's own and goes with its last name, and so
  does one that exec() gave back to Python: those are not looked at);
- that was open once: a menu that was run by exec() (winmenu.Menu.exec marks it - a menu a button or another menu's action opens
  is never run that way, and one that still belongs to a button, a menu bar or a menu is left alone), a dialog that was shown;
- and that Python seems not to hold: its wrapper has only the references every parented widget has (measured with a menu made for
  it, so a change in PySide's bookkeeping moves both). A menu in a variable, an attribute, a closure: one reference more.

Such a one is not deleted. It is given back to Python (setParent(None)), as exec() does: it goes there and then when nothing has it,
and with its last name when something has it after all. So a count that is wrong costs a window its parent, never the window: it used
to be deleted, and the end of an export, which had the only reference to a dialog exec() had given back, crashed on it.

One that exec() gave back goes with its last name only when it does not hold itself - and one that connects a lambda with itself in it
does: PySide has the lambda, the lambda the dialog. So who runs a dialog of the program's own by exec() deletes it: answer().

What goes on by itself behind a closed dialog says so with keep(): a signal connected to a method of the dialog does not hold it.
Closing the project (or the program) ends that: stop() has each of them stop its threads and waits for them for as long as the user will
(waitend.py) - Qt ends the program when a thread that still runs is let go of.
What is IN a window (a button of a dialog, an action or a submenu of a menu) goes with it: hold the window, not that alone.
"""
import sys
import weakref

import shiboken6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QMenu

from . import waitend

SWEEP_MS = 20_000
RAN = "kcRan"                   # the property of a menu that was run by exec()
PROBE = "kcProbe"               # the name of the menu a sweep measures with
_kept = {}                      # keep()'s: {id: the window}
_left = set()                   # the ids of those that were told to stop and not waited for
_others = weakref.WeakSet()     # also()'s


def answer(dlg, read):
    """Run dlg by exec() for its answer: read(dlg) when it was accepted, None when not. The dialog is deleted after that."""
    try:
        return read(dlg) if dlg.exec() == QDialog.Accepted else None
    finally:
        dlg.deleteLater()


def keep(w):
    """Window w stays until it is deleted (deleteLater), whoever else has it: it is closed or hidden, and not done yet. Its
    stop_behind() tells what it does to stop, and gives back (what the user knows that by, a function: whether it still runs), or None
    when nothing runs on a thread."""
    key = id(w)
    if key not in _kept:
        _kept[key] = w
        w.destroyed.connect(lambda *_: _kept.pop(key, None))


def also(o):
    """Something of a window (its parent) that works behind it without a window of its own: its stop_behind() is asked as keep()'s are, and it
    stays, for the next project."""
    _others.add(o)


def stop(win):
    """The project of window win closes, or the program: what goes on behind win was for that project. All of it is told first, then
    waited for."""
    end(win, [w for w in _kept.values() if shiboken6.isValid(w) and w.parent() is win and id(w) not in _left],
        [o.stop_behind() for o in _others if shiboken6.isValid(o) and o.parent() is win])


def end(win, windows, others=(), **more):
    """windows (keep()'s) stop what they do - more: for their stop_behind() - and are deleted. One whose thread the user did not wait for is
    hidden, and goes when that has ended. others: what else was told to stop (stop_behind()'s answers)."""
    works = {work: None for work in others if work is not None}
    for w in windows:
        work = w.stop_behind(**more)
        if work is None:
            w.deleteLater()
        else:
            works[work] = w
    left = waitend.wait(win, works)
    for work, w in works.items():
        if w is None:
            if work in left:
                waitend.park(work[1], lambda: None, work)
            continue
        if work not in left:
            w.deleteLater()
            continue
        _left.add(id(w))
        w.hide()
        waitend.park(work[1], lambda w=w: (_left.discard(id(w)), shiboken6.isValid(w) and w.deleteLater()), w)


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
    """Give back what nothing holds (see the top); how many."""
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
        if not shiboken6.isValid(w):                     # (it went with one it was in)
            continue
        if w.objectName() == PROBE:
            w.setParent(None)
        elif base is not None and n <= base:
            w.setParent(None)
            gone += 1
    return gone


def install(win):
    """Sweep every SWEEP_MS for as long as win lives."""
    timer = QTimer(win, interval=SWEEP_MS)
    timer.timeout.connect(sweep)
    timer.start()
    return timer
