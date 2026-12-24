"""A menu (winmenu) or a panel like one (dropdown.Dropdown) open in a dialog that is closed by its title bar's X, then a click elsewhere:
the panel must not be what keeps the dialog alive. It was the last to hold it, so deleting the panel deleted the dialog, which deleted the
panel again: the program ended there. Each case runs in a process of its own, whose exit code tells."""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SCRIPT = """
import sys, weakref
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMainWindow
from kiasecut.ui import dropdown, winmenu

app = QApplication([])
winmenu.install()
main = QMainWindow()
main.resize(700, 500)
main.show()


def run():
    d = QDialog(main)
    d.resize(400, 300)
    if sys.argv[1] == "menu":
        m = winmenu.Menu(d)
        m.addAction("one")
        QTimer.singleShot(50, lambda m=m: m.popup(QPoint(20, 20)))
    else:
        QTimer.singleShot(50, lambda d=weakref.ref(d): dropdown.Dropdown(d()).open(QPoint(20, 20)))
    ref = weakref.ref(d)
    QTimer.singleShot(winmenu.DURATION_MS + 200, lambda: ref().close())
    d.exec()
    return ref


ref = run()
QTest.mouseClick(main, Qt.LeftButton, Qt.NoModifier, QPoint(600, 400))
QTest.qWait(200)
print("done, dialog gone:", ref() is None, flush=True)
"""


class WindowGoneTest(unittest.TestCase):
    def ends_well(self, kind):
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=ROOT)
        r = subprocess.run([sys.executable, "-c", SCRIPT, kind], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertIn("done, dialog gone: True", r.stdout)

    def test_a_menu(self):
        self.ends_well("menu")

    def test_a_dropdown(self):
        self.ends_well("dropdown")


if __name__ == "__main__":
    unittest.main()
