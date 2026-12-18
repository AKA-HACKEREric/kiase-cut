from PySide6.QtCore import QTimer, QPoint, Qt
from PySide6.QtWidgets import (QApplication, QAbstractButton, QMenu, QTabBar, QLineEdit, QComboBox, QLabel, QDialog, QDockWidget,
                               QAbstractSpinBox, QMessageBox, QWidget)
import os, sys, time, traceback
def tops():
    return [w for w in QApplication.topLevelWidgets() if w.isVisible()]
def dpr():
    return QApplication.primaryScreen().devicePixelRatio()
def at(w):
    """centre of widget w in half-size screenshot coordinates"""
    p = w.mapToGlobal(w.rect().center()); k = dpr() / 2
    return int(p.x() * k), int(p.y() * k)
def ui(root=None, kinds=(QAbstractButton, QTabBar, QLineEdit, QComboBox, QAbstractSpinBox), limit=80, labels=False):
    """what can be tapped in the top window (or root): kind, text, centre (half-size screenshot px)"""
    root = root or (QApplication.activeModalWidget() or QApplication.activePopupWidget() or tops()[-1])
    print("ROOT", type(root).__name__, root.windowTitle(), root.geometry().getRect())
    n = 0
    for w in root.findChildren(QWidget):
        if not w.isVisible() or n >= limit: continue
        if isinstance(w, QTabBar):
            for i in range(w.count()):
                c = w.mapToGlobal(w.tabRect(i).center()); k = dpr() / 2
                print("tab", repr(w.tabText(i)), (int(c.x() * k), int(c.y() * k)), "*" if i == w.currentIndex() else ""); n += 1
        elif isinstance(w, kinds) or (labels and isinstance(w, QLabel) and w.text()):
            t = w.text() if hasattr(w, "text") else (w.currentText() if hasattr(w, "currentText") else "")
            print(type(w).__name__, repr((t or w.toolTip() or w.objectName())[:40]), at(w), "" if w.isEnabled() else "(off)"); n += 1
def menu_tree(menu=None, depth=0, maxdepth=2):
    bar = win.menuBar() if menu is None else menu
    for a in bar.actions():
        if a.isSeparator(): continue
        print("  " * depth + a.text() + ("" if a.isEnabled() else " (off)") + (" >" if a.menu() else ""))
        if a.menu() and depth < maxdepth:
            a.menu().aboutToShow.emit()
            menu_tree(a.menu(), depth + 1, maxdepth)
def find_action(*path):
    bar = win.menuBar()
    a = None
    for part in path:
        bar.aboutToShow.emit() if isinstance(bar, QMenu) else None
        a = next((x for x in bar.actions() if part in x.text()), None)
        if a is None: raise KeyError(part + " not in " + str([x.text() for x in bar.actions()]))
        bar = a.menu() or bar
    return a
def trig(*path):
    a = find_action(*path)
    print("trigger", a.text(), a.isEnabled())
    QTimer.singleShot(0, a.trigger)
def later(fn, ms=0):
    QTimer.singleShot(ms, fn)
def errors():
    p = os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])) if False else "/data/data/io.github.kiasenolo.kiasecut/files/app", "errors.txt")
    print(open(p).read()[-3000:] if os.path.exists(p) else "no errors")
def clips():
    out = []
    for t in win.proj.get("tracks", []):
        for c in t.get("clips", []):
            out.append((t["id"], c["id"], c.get("type"), c.get("name"), c.get("start_us"), c.get("duration_us"), [e.get("filter") for e in c.get("effects", [])]))
    return out
print("helpers ok")
def menu_at(text):
    """centre (half-size screenshot px) of the item of the open menu whose text holds `text`"""
    p = QApplication.activePopupWidget()
    a = next(x for x in p.actions() if text in x.text())
    c = p.mapToGlobal(p.actionGeometry(a).center()); k = dpr() / 2
    print("AT", int(c.x() * k), int(c.y() * k))
print("helpers ok")
import re as _re
def _clean(t): return _re.sub(r"\(&.\)|&|…", "", t)
def find_action(*path):
    bar = win.menuBar(); a = None
    for part in path:
        if isinstance(bar, QMenu): bar.aboutToShow.emit()
        acts_ = [x for x in bar.actions() if not x.isSeparator()]
        a = next((x for x in acts_ if _clean(x.text()) == part), None) or next((x for x in acts_ if part in x.text()), None)
        if a is None: raise KeyError(part)
        bar = a.menu() or bar
    return a
print("helpers ok")
