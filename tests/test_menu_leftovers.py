"""What a menu in the window (winmenu) borrowed for its rows - a search box and its list of matches - is the menu's again once it closes.
It was given to the window instead: laid out again while closed (a theme put in use, then anything that asks for its size: a screen reader),
the menu showed them there, over the menu bar - those of every search made so far, one on the other."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QListWidget, QMainWindow, QWidget  # noqa: E402

from kiasecut.ui import searchbox, winmenu  # noqa: E402

APP = QApplication.instance() or QApplication([])
CLOSED_MS = winmenu.CLOSE_MS + 100


class MenuCase(unittest.TestCase):
    def setUp(self):
        winmenu.install()
        self.win = QMainWindow()
        self.win.setCentralWidget(QWidget())
        self.win.resize(700, 500)
        self.win.show()
        self.win.activateWindow()
        QTest.qWait(50)
        self.addCleanup(self.finish)

    def finish(self):
        if winmenu._session is not None:
            winmenu._session.close(False)
        self.win.close()
        QTest.qWait(50)

    def searched(self, text):
        """A menu with a search box, open, with text typed."""
        m = winmenu.Menu(self.win)
        box = searchbox.SearchBox(m, lambda _p: None)
        for name in ("mix", "multiply", "math"):
            box.add("", name, name)
        box.groups.append(m.addAction("category"))
        self.open(m)
        box.search.setText(text)
        QTest.qWait(50)
        return m, box

    def open(self, m):
        m.popup(self.win.mapToGlobal(QPoint(200, 200)))
        QTest.qWait(50)

    def on_the_window(self):
        return [w for w in self.win.children() if isinstance(w, (QLineEdit, QListWidget, winmenu.MenuPanel)) and w.isVisible()]


@unittest.skipUnless(winmenu.ENABLED, "the menus in the window are off")
class GivenBackTest(MenuCase):
    def test_closed_menus_laid_out_again_show_nothing_on_the_window(self):
        menus = []
        for text in ("m", "", "mi"):
            menus.append(self.searched(text)[0])
            winmenu._session.close(True)
            QTest.qWait(CLOSED_MS)
        for m in menus:
            m.actions()[-1].setText("other")         # (as a new style does: to be laid out again)
            m.sizeHint()
        self.assertEqual(self.on_the_window(), [])

    def test_a_menu_opened_again_has_its_search_box_in_it_again(self):
        m, box = self.searched("m")
        winmenu._session.close(True)
        QTest.qWait(CLOSED_MS)
        self.assertFalse(box.search.isVisible())
        self.open(m)
        self.assertIs(box.search.parentWidget(), winmenu._session.panels[0])
        self.assertTrue(box.search.isVisible())


if __name__ == "__main__":
    unittest.main()
