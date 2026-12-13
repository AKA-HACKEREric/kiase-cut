"""KiaseDesign: Space is the hand's (and the pen's); a button that has the keyboard focus must not take it."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QApplication  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app()

from kiasedesign import document, shots  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402


class SpaceVsButtons(unittest.TestCase):
    def setUp(self):
        self.w = DesignWindow(*document.demo())
        self.w.show()
        shots.settle(10)
        self.addCleanup(self.close)

    def close(self):
        self.w.shutdown()
        self.w.close()
        self.w.deleteLater()
        shots.settle()

    def test_no_button_takes_the_keyboard(self):
        for b in self.w.topbar.findChildren(QAbstractButton) + self.w.context.findChildren(QAbstractButton):
            self.assertEqual(b.focusPolicy(), Qt.NoFocus, b.toolTip() or b.text())

    def test_space_with_the_home_button_focused_does_not_go_home(self):
        w = self.w
        self.assertFalse(w.at_home)
        w.topbar.home.setFocusPolicy(Qt.StrongFocus)          # (as if it had kept the focus after a click)
        w.topbar.home.setFocus()
        shots.settle(3)
        self.assertIs(QApplication.focusWidget(), w.topbar.home)
        QTest.keyClick(w.topbar.home, Qt.Key_Space)
        shots.settle(3)
        self.assertFalse(w.at_home)
        self.assertFalse(w.nav.space)                         # (the hand is let go again with the key)


if __name__ == "__main__":
    unittest.main()
