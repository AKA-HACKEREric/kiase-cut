"""What a menu in the window (winmenu) borrowed for its rows - a search box and its list of matches - is the menu's again once it closes.
It was given to the window instead: laid out again while closed (a theme put in use, then anything that asks for its size: a screen reader),
the menu showed them there, over the menu bar - those of every search made so far, one on the other."""
import gc
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QWidget  # noqa: E402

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


@unittest.skipUnless(winmenu.ENABLED, "the menus in the window are off")
class ItemsTest(MenuCase):
    """No match of the list is kept as an item in Python. The list makes and deletes them itself, and PySide is not told: a kept one stands
    for its address for ever, and the program ended (now and then, long after) when a widget made there later was deleted."""

    def items(self):
        gc.collect()
        return [o for o in gc.get_objects() if isinstance(o, QListWidgetItem)]

    def test_a_search_keeps_no_item_of_its_list(self):
        before = len(self.items())
        _m, box = self.searched("m")
        self.assertEqual(box.results.count(), 3)
        self.assertEqual(len(self.items()), before)

    def test_a_match_is_chosen_by_a_click_and_by_enter(self):
        for how in ("click", "enter", "down, enter"):
            with self.subTest(how):
                _m, box = self.searched("m")
                picked = []
                box.pick = picked.append
                names = [box.results.item(i).text() for i in range(3)]
                if how == "click":
                    rect = box.results.visualItemRect(box.results.item(2))
                    QTest.mouseClick(box.results.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center())
                else:
                    if how == "down, enter":
                        QTest.keyClick(box.search, Qt.Key_Down)
                    QTest.keyClick(box.search, Qt.Key_Return)
                self.assertEqual(picked, [names[{"click": 2, "enter": 0, "down, enter": 1}[how]]])
                QTest.qWait(CLOSED_MS)

    def test_nothing_found_is_no_choice(self):
        _m, box = self.searched("zzz")
        box.pick = self.fail
        self.assertEqual(box.results.count(), 1)
        QTest.keyClick(box.search, Qt.Key_Return)


@unittest.skipUnless(winmenu.ENABLED, "the menus in the window are off")
class LeftoverTest(MenuCase):
    """Should a panel or a borrowed widget ever stay behind again: Esc, a click anywhere or the next menu takes it away, and it is logged."""

    def setUp(self):
        super().setUp()
        self.field = QLineEdit(self.win.centralWidget())
        self.field.setGeometry(10, 300, 100, 30)
        self.field.show()
        self.field.setFocus()
        self.said = []
        patch = mock.patch.object(winmenu, "note", self.said.append)
        patch.start()
        self.addCleanup(patch.stop)

    def lost_panel(self):
        self.lost = winmenu.Menu(self.win)
        self.lost.addAction("lost")
        p = winmenu.MenuPanel(self.win, self.lost, 0)
        p.fit(300)
        p.show()
        return p

    def left(self):
        return [t for t in self.said if t.startswith("left over")]

    def test_a_click_takes_a_lost_panel_away_and_is_still_a_click(self):
        self.lost_panel()
        clicks = []
        with mock.patch.object(QLineEdit, "mousePressEvent", lambda *_a: clicks.append(1)):
            field = QLineEdit(self.win.centralWidget())
            field.setGeometry(200, 300, 100, 30)
            field.show()
            QTest.mouseClick(field, Qt.LeftButton)
        self.assertEqual(self.on_the_window(), [])
        self.assertEqual(clicks, [1])
        self.assertEqual(len(self.left()), 1)

    def test_esc_takes_a_lost_panel_away_another_key_does_not(self):
        self.lost_panel()
        QTest.keyClick(self.field, Qt.Key_A)
        self.assertEqual(len(self.on_the_window()), 1)
        self.assertEqual(self.field.text(), "a")
        QTest.keyClick(self.field, Qt.Key_Escape)
        self.assertEqual(self.on_the_window(), [])

    def test_the_next_menu_takes_a_lost_panel_away(self):
        lost = self.lost_panel()
        self.searched("m")
        self.assertEqual(self.on_the_window(), [winmenu._session.panels[0]])
        self.assertIsNot(winmenu._session.panels[0], lost)

    def test_a_panel_whose_closing_stopped_half_way(self):
        self.searched("m")
        p = winmenu._session.panels[0]
        winmenu._session.close(True)
        p.anim.stop()
        QTest.mouseClick(self.field, Qt.LeftButton)
        self.assertEqual(self.on_the_window(), [p])          # (just closed: it may still be rolling up)
        p.closed_at -= 10
        QTest.mouseClick(self.field, Qt.LeftButton)
        self.assertEqual(self.on_the_window(), [])

    def test_a_search_box_shown_on_the_window(self):
        _m, box = self.searched("m")
        winmenu._session.close(True)
        QTest.qWait(CLOSED_MS)
        box.search.setParent(self.win)
        box.search.show()
        QTest.mouseClick(self.field, Qt.LeftButton)
        self.assertEqual(self.on_the_window(), [])
        self.assertEqual(len(self.left()), 1)

    def test_an_open_menu_and_one_rolling_up_are_let_be(self):
        _m, box = self.searched("m")
        p = winmenu._session.panels[0]
        QTest.mouseClick(box.search, Qt.LeftButton)
        self.assertEqual(self.on_the_window(), [p])
        self.assertTrue(box.search.isVisible())
        winmenu._session.close(True)
        QTest.mouseClick(self.field, Qt.LeftButton)
        self.assertEqual(self.on_the_window(), [p])
        QTest.qWait(CLOSED_MS)
        self.assertEqual(self.on_the_window(), [])
        self.assertEqual(self.left(), [])


if __name__ == "__main__":
    unittest.main()
