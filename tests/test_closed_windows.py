"""Closed context menus and dialogs (ui/closedwindows.py): one nothing holds any more is deleted, one still held - by a name,
an attribute, a closure - stays, and so does a menu that belongs to a button, and a dialog that was never opened."""
import functools
import gc
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shiboken6  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMainWindow, QMenu, QPushButton  # noqa: E402

from kiasecut.ui import closedwindows, searchbox, winmenu  # noqa: E402

APP = QApplication.instance() or QApplication([])


class Dialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.title = "t"
        self.label = QLabel("x", self)
        self.ok = QPushButton("ok", self)
        self.ok.clicked.connect(self.accept)


def settle():
    gc.collect()
    APP.processEvents()
    APP.sendPostedEvents(None, QEvent.DeferredDelete)
    APP.processEvents()


def names(win):
    return sorted(w.objectName() for w in win.findChildren(QDialog) + win.findChildren(QMenu) if w.objectName())


class ClosedWindowsTests(unittest.TestCase):
    def setUp(self):
        self.win = QMainWindow()
        self.win.show()
        self.addCleanup(self.win.close)

    def opened(self, name, cls=Dialog):
        """A dialog that was opened by show() and closed again (one run by exec() PySide deletes by itself)."""
        d = cls(self.win)
        d.setObjectName(name)
        d.show()
        APP.processEvents()
        d.reject()
        return d

    def ran(self, name):
        """A context menu that was run and closed again."""
        m = winmenu.Menu(self.win)
        m.setObjectName(name)
        m.addAction("a").triggered.connect(lambda: None)
        m.addMenu("sub").addAction("b")
        QTimer.singleShot(0, m.close)
        m.exec(QPoint(5, 5))
        return m

    def test_a_dialog_nothing_holds_is_deleted(self):
        self.opened("dropped")
        self.kept = self.opened("attribute")
        local = self.opened("local")
        closure = self.opened("closure")
        self.later = lambda: closure.title
        settle()
        self.assertEqual(closedwindows.sweep(), 1)
        settle()
        self.assertEqual(names(self.win), ["attribute", "closure", "local"])
        self.assertEqual((local.title, self.later(), self.kept.label.text()), ("t", "t", "x"))
        del local, closure, self.later, self.kept
        settle()
        self.assertEqual(closedwindows.sweep(), 3)
        settle()
        self.assertEqual(names(self.win), [])

    def test_a_dialog_run_by_exec_needs_no_sweep(self):
        d = Dialog(self.win)
        d.setObjectName("exec")
        QTimer.singleShot(0, d.reject)
        d.exec()
        del d
        settle()
        self.assertEqual(names(self.win), [])
        self.assertEqual(closedwindows.sweep(), 0)

    def test_a_dialog_run_by_exec_that_is_held_stays(self):
        """exec() gives it back to Python, so it has one reference less than one its parent holds: held by a closure alone (what an
        export does once it is done), it counted as held by nobody, and was deleted under it."""
        def run():
            d = Dialog(self.win)
            d.setObjectName("held")
            QTimer.singleShot(0, d.accept)
            d.exec()
            return lambda: d
        held = run()
        settle()
        self.assertEqual(closedwindows.sweep(), 0)
        settle()
        self.assertTrue(shiboken6.isValid(held()))
        self.assertEqual(held().label.text(), "x")
        del held
        settle()
        self.assertEqual(names(self.win), [])

    def test_whatever_holds_a_window_it_stays(self):
        """However it was opened, and however it is held: the sweep never takes it. (What it is held by here has to come back whole.)"""
        def opened(how):
            d = Dialog(self.win)
            for way in how.split("+"):
                if way == "exec":
                    QTimer.singleShot(0, d.accept)
                    d.exec()
                else:
                    getattr(d, way)()
                    APP.processEvents()
                    d.close()
            return d
        box = types.SimpleNamespace()
        ways = {"a closure": lambda d: lambda: d, "a method of it": lambda d: (lambda m: lambda: m.__self__)(d.accept),
                "a partial": lambda d: (lambda f: lambda: f.args[0])(functools.partial(print, d)), "a list": lambda d: (lambda x: lambda: x[0])([d]),
                "an attribute": lambda d: setattr(box, "w", d) or (lambda: box.w), "two of them": lambda d: (lambda a, b: lambda: a or b)(d, d)}
        for how in ("exec", "show", "open", "exec+show", "show+exec"):
            for name, hold in ways.items():
                with self.subTest(opened=how, held=name):
                    held = hold(opened(how))
                    for _ in range(3):
                        closedwindows.sweep()
                        settle()
                    self.assertTrue(shiboken6.isValid(held()))
                    self.assertEqual(held().label.text(), "x")
                    del held
                    box.__dict__.clear()

    def test_a_count_that_is_wrong_deletes_nothing(self):
        """Should PySide count otherwise one day: what is held is still there, and goes with its last name."""
        d = self.opened("held")
        m = self.ran("menu")
        with mock.patch.object(closedwindows.sys, "getrefcount", lambda _w: 1):
            self.assertEqual(closedwindows.sweep(), 2)
        settle()
        self.assertEqual((d.label.text(), len(m.actions())), ("x", 2))
        gone = []
        d.destroyed.connect(lambda *_: gone.append("d"))
        m.destroyed.connect(lambda *_: gone.append("m"))
        del d, m
        settle()
        self.assertEqual(sorted(gone), ["d", "m"])

    def test_kept_until_it_is_done(self):
        """keep(): what goes on by itself behind a closed dialog. A signal connected to its method does not hold it."""
        for keep in (False, True):
            d = Dialog(self.win)
            d.setObjectName("behind")
            QTimer.singleShot(0, d.hide)
            d.exec()
            if keep:
                closedwindows.keep(d)
            del d
            settle()
            closedwindows.sweep()
            settle()
            self.assertEqual(names(self.win), ["behind"] if keep else [])
        self.win.findChildren(QDialog)[0].deleteLater()
        settle()
        self.assertEqual((names(self.win), closedwindows._kept), ([], {}))

    def test_a_dialog_never_opened_or_still_open_stays(self):
        d = Dialog(self.win)
        d.setObjectName("never opened")
        del d
        shown = Dialog(self.win)
        shown.setObjectName("open")
        shown.show()
        del shown
        settle()
        self.assertEqual(closedwindows.sweep(), 0)
        settle()
        self.assertEqual(names(self.win), ["never opened", "open"])

    def test_a_context_menu_is_deleted_with_its_submenus_a_button_s_menu_is_not(self):
        self.ran("context")
        self.kept = self.ran("attribute")
        button = QPushButton(self.win)
        menu = QMenu(button)
        menu.setObjectName("button")
        menu.addAction("a")
        button.setMenu(menu)
        built = QMenu(self.win)                      # (made, filled, never run: some other code opens it)
        built.setObjectName("not run")
        del menu, built
        settle()
        self.assertEqual(closedwindows.sweep(), 1)
        settle()
        self.assertEqual(names(self.win), ["attribute", "button", "not run"])
        self.assertEqual(len(self.kept.actions()), 2)

    def test_a_context_menu_with_a_search_box_is_deleted(self):
        def run():
            m = winmenu.Menu(self.win)
            m.setObjectName("search")
            box = searchbox.SearchBox(m, lambda _p: None)
            box.add("", "mix", "mix")
            box.groups.append(m.addAction("category"))
            QTimer.singleShot(0, lambda: box.search.setText("m"))
            QTimer.singleShot(50, m.close)
            m.exec(QPoint(5, 5))
        run()
        settle()
        self.assertEqual(closedwindows.sweep(), 1)
        settle()
        self.assertEqual(names(self.win), [])

    def test_a_dialog_s_own_children_go_with_it_and_a_sweep_with_nothing_to_do_is_harmless(self):
        d = self.opened("with child")
        inner = Dialog(d)
        inner.setObjectName("inner")
        del d, inner
        settle()
        self.assertEqual(closedwindows.sweep(), 1)
        settle()
        self.assertEqual(names(self.win), [])
        for _ in range(3):
            self.assertEqual(closedwindows.sweep(), 0)
            settle()


if __name__ == "__main__":
    unittest.main()
