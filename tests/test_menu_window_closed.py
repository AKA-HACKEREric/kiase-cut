"""The dialog a menu (winmenu) or a panel like one (dropdown.Dropdown) is open in is closed by its title bar's X or Alt+F4: the menu closes
with it. It went on as if open: the next click, anywhere, only closed it, and a menu run by exec() held up the dialog's own exec() until then."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QPushButton  # noqa: E402

from kiasecut.ui import dropdown, winmenu  # noqa: E402

APP = QApplication.instance() or QApplication([])


@unittest.skipUnless(winmenu.ENABLED, "the menus in the window are off")
class WindowClosedTest(unittest.TestCase):
    def setUp(self):
        self.button = QPushButton("elsewhere")               # (another window of the program)
        self.button.resize(200, 100)
        self.button.show()
        self.clicks = []
        self.button.clicked.connect(lambda: self.clicks.append(1))
        self.dialog = QDialog()
        self.dialog.resize(400, 300)
        self.dialog.show()
        self.dialog.activateWindow()
        QTest.qWait(50)
        self.addCleanup(self.finish)

    def finish(self):
        if winmenu._session is not None:
            winmenu._session.close(False)
        self.dialog.close()
        self.button.close()
        QTest.qWait(50)

    def menu(self):
        m = winmenu.Menu(self.dialog)
        m.addAction("one")
        return m

    def assert_a_click_elsewhere_works(self):
        QTest.mouseClick(self.button, Qt.LeftButton)
        self.assertEqual(self.clicks, [1])

    def test_a_menu_closes_with_its_window(self):
        m, hidden = self.menu(), []
        m.aboutToHide.connect(lambda: hidden.append(1))
        m.popup(self.dialog.mapToGlobal(QPoint(10, 10)))
        QTest.qWait(winmenu.DURATION_MS + 100)
        self.assertTrue(winmenu.is_open(m))
        self.dialog.close()
        self.assertFalse(winmenu.is_open(m))
        self.assertEqual(hidden, [1])
        self.assert_a_click_elsewhere_works()

    def test_a_dropdown_closes_with_its_window(self):
        d = dropdown.Dropdown(self.dialog)
        d.open(self.dialog.mapToGlobal(QPoint(10, 10)))
        QTest.qWait(dropdown.DURATION_MS + 100)
        self.dialog.close()
        self.assertTrue(d.closing)
        self.assert_a_click_elsewhere_works()

    def test_a_menu_run_by_exec_does_not_hold_up_the_dialog(self):
        m, late = self.menu(), []
        QTimer.singleShot(50, lambda: m.exec(self.dialog.mapToGlobal(QPoint(10, 10))))
        QTimer.singleShot(winmenu.DURATION_MS + 200, self.dialog.close)

        def click():                                         # (what used to be needed: without it a failing test never ends)
            late.append(1)
            if winmenu._session is not None:
                winmenu._session.close(False)
        timer = QTimer(singleShot=True, interval=2000)
        timer.timeout.connect(click)
        timer.start()
        self.dialog.exec()
        timer.stop()
        self.assertEqual(late, [], "the dialog's exec() waited for a click")

    def test_another_window_closed_leaves_the_menu_open(self):
        m = self.menu()
        m.popup(self.dialog.mapToGlobal(QPoint(10, 10)))
        QTest.qWait(50)
        self.button.close()
        self.assertTrue(winmenu.is_open(m))


if __name__ == "__main__":
    unittest.main()
