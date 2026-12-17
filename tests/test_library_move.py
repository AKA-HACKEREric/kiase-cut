"""設定 → Library 位置: MainWindow.change_library_root moves the Library (its done() once read a name it set only later: UnboundLocalError)."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QSettings, QTimer  # noqa: E402
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tempfile.mkdtemp())
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp())
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import library  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402

APP = QApplication.instance() or QApplication([])
HOME = tempfile.mkdtemp()
MainWindow.app_root = lambda self: HOME
MainWindow.default_library_root = lambda self: os.path.join(HOME, "Library")
MainWindow.show_project_manager = lambda self, *a, **k: None


def run_until(cond, seconds=10.0):
    loop = QEventLoop()
    end = [seconds * 1000]

    def tick():
        end[0] -= 50
        if cond() or end[0] <= 0:
            loop.quit()
        else:
            QTimer.singleShot(50, tick)
    QTimer.singleShot(0, tick)
    loop.exec()


class LibraryMoveTests(unittest.TestCase):
    def tearDown(self):
        shutil.rmtree(os.path.join(HOME, "Moved"), ignore_errors=True)

    def check(self, copy):
        win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        errors = []
        old_hook = sys.excepthook
        sys.excepthook = lambda *a: errors.append(a[1])
        self.addCleanup(setattr, sys, "excepthook", old_hook)
        new = os.path.join(HOME, "Moved", "copy" if copy else "plain")
        win.change_library_root(new, copy)
        run_until(lambda: errors or win.ulib and library.norm(win.ulib.root) == library.norm(new))
        self.assertEqual(errors, [])
        self.assertEqual(library.norm(win.ulib.root), library.norm(new))
        self.assertIn(library.norm(new), win.statusBar().currentMessage())

    def test_move_without_copying(self):
        self.check(False)

    def test_move_with_copying(self):
        self.check(True)


if __name__ == "__main__":
    unittest.main()
