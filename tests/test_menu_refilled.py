"""A menu in the window (winmenu) whose QMenu is cleared and filled again while it is up: the actions its rows were made from are deleted
at once, the rows are made again only later - or never, when the menu is already rolling up. What comes in between (a repaint, the
pointer, a click, a key, a new size, the wheel) must not touch the deleted actions."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shiboken6  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QWidget, QWidgetAction  # noqa: E402

from kiasecut.ui import winmenu  # noqa: E402

APP = QApplication.instance() or QApplication([])


@unittest.skipUnless(winmenu.ENABLED, "the menus in the window are off")
class RefilledMenuTest(unittest.TestCase):
    def setUp(self):
        self.paints = paints = []                    # of each paint: (the panel, how many of its rows have a deleted action, the error or None)
        original = winmenu.MenuPanel.paintEvent

        def paint(panel, e):
            dead = sum(1 for r in panel.rows if r.action is not None and not shiboken6.isValid(r.action))
            error = None
            try:
                original(panel, e)
            except RuntimeError as ex:               # (kept from Qt: a painter left open in the traceback ends the whole process)
                error = str(ex)
                ex.__traceback__.tb_next.tb_frame.clear()
            paints.append((panel, dead, error))
        winmenu.MenuPanel.paintEvent = paint
        self.addCleanup(setattr, winmenu.MenuPanel, "paintEvent", original)
        self.host = QWidget()
        self.host.resize(500, 400)
        self.host.show()
        self.menu = winmenu.Menu(self.host)
        self.chosen = []
        for name in ("one", "two", "three"):
            self.menu.addAction(name, lambda name=name: self.chosen.append(name))
        self.addCleanup(self.finish)
        self.panel = self.open()

    def finish(self):
        if winmenu._session is not None:
            winmenu._session.close(False)
        self.host.close()
        QTest.qWait(50)                              # (the closed menu is deleted later: before its window is)

    def open(self):
        self.menu.popup(self.host.mapToGlobal(QPoint(10, 10)))
        QTest.qWait(winmenu.DURATION_MS + 100)
        return winmenu._session.panels[0]

    def refill(self):
        self.menu.clear()
        self.menu.addAction("new")

    def assert_painted(self, panel):
        """panel was drawn while its actions were deleted, and nothing went wrong."""
        got = [(dead, error) for p, dead, error in self.paints if p is panel and dead]
        self.assertTrue(got, "never drawn with a deleted action: the test does not test it")
        self.assertEqual([error for _dead, error in got if error], [])

    # -- painting ------------------------------------------------------------------------------------------------------
    def test_a_repaint_before_the_rows_are_made_again(self):
        self.refill()
        self.assertTrue(self.panel.rebuild_queued)
        self.panel.repaint()
        self.assert_painted(self.panel)
        QTest.qWait(50)
        self.assertEqual([r.action.text() for r in self.panel.rows], ["new"])

    def test_a_deleted_item_keeps_its_text_and_is_off(self):
        self.refill()
        self.assertEqual([(r.text, r.selectable) for r in self.panel.rows], [("one", False), ("two", False), ("three", False)])

    def test_a_heading_deleted_is_drawn_too(self):
        self.menu.clear()
        self.menu.addSection("heading")
        QTest.qWait(50)
        self.assertEqual([r.kind for r in self.panel.rows], ["head"])
        self.refill()
        self.panel.repaint()
        self.assert_painted(self.panel)

    def test_refilled_while_it_rolls_up(self):
        """Opened again before the last one is gone: filled again on aboutToShow, and the rows of the closing one are never made again."""
        self.menu.aboutToShow.connect(self.refill)
        self.panel.set_hot(1)
        winmenu._session.close(True)
        self.panel.set_hot(-1)                       # (its item fades out: the closing menu is drawn again and again)
        self.menu.popup(self.host.mapToGlobal(QPoint(10, 10)))
        old = self.panel
        QTest.qWait(winmenu.CLOSE_MS + 100)
        self.assert_painted(old)

    def test_the_menu_deleted_before_the_rows_are_made_again(self):
        self.refill()
        shiboken6.delete(self.menu)
        QTest.qWait(50)
        self.panel.repaint()
        self.assert_painted(self.panel)

    # -- the mouse, the keys, the size ---------------------------------------------------------------------------------
    def mouse(self, kind, row, button=Qt.LeftButton):
        at = QPointF(40, self.panel.rows[row].y + 5)
        e = QMouseEvent(kind, at, QPointF(self.panel.mapToGlobal(at.toPoint())), button, button, Qt.NoModifier)
        {QEvent.MouseMove: self.panel.mouseMoveEvent, QEvent.MouseButtonPress: self.panel.mousePressEvent,
         QEvent.MouseButtonRelease: self.panel.mouseReleaseEvent}[kind](e)

    def test_the_pointer_over_a_deleted_item(self):
        self.refill()
        self.mouse(QEvent.MouseMove, 1, Qt.NoButton)
        self.panel._open_sub_now()
        self.assertIsNone(self.panel.sub)

    def test_a_click_on_a_deleted_item_does_nothing(self):
        self.refill()
        self.mouse(QEvent.MouseButtonPress, 1)
        self.mouse(QEvent.MouseButtonRelease, 1)
        self.assertIsNotNone(winmenu._session)       # (still open: there was nothing to choose)

    def test_an_item_deleted_between_the_press_and_the_release_is_not_chosen(self):
        self.mouse(QEvent.MouseButtonPress, 1)
        self.refill()
        self.mouse(QEvent.MouseButtonRelease, 1)
        self.assertIsNotNone(winmenu._session)
        self.assertIsNone(winmenu._session.chosen)
        self.assertEqual(self.chosen, [])

    def test_the_opening_press_let_go_over_a_deleted_item(self):
        s = winmenu._session
        self.refill()
        s.drag, s.t0 = True, s.t0 - 1.0              # (held, not a click)
        s._let_go(self.panel.mapToGlobal(QPoint(40, self.panel.rows[1].y + 5)))
        self.assertIsNone(s.chosen)
        self.assertFalse(s.done)

    def test_the_keys_on_a_deleted_item(self):
        self.panel.set_hot(1)
        self.refill()
        for k, text in ((Qt.Key_Down, ""), (Qt.Key_Up, ""), (Qt.Key_Home, ""), (Qt.Key_End, ""), (Qt.Key_Right, ""),
                        (Qt.Key_Return, "\r"), (Qt.Key_T, "t")):
            self.panel.hot = 1
            winmenu._session.key(QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier, text))
        self.assertIsNotNone(winmenu._session)
        self.assertEqual(self.chosen, [])

    def test_right_on_a_deleted_item_of_a_menu_of_the_bar(self):
        s, went = winmenu._session, []
        s.bar, s._neighbour = self.host, went.append
        self.panel.set_hot(1)
        self.refill()
        s.key(QKeyEvent(QEvent.KeyPress, Qt.Key_Right, Qt.NoModifier))
        s.bar = None
        self.assertEqual(went, [1])                  # (to the next menu, as from any item without a submenu)

    def test_the_size_and_the_scroll_with_a_deleted_widget_row(self):
        self.menu.clear()
        a = QWidgetAction(self.menu)
        a.setDefaultWidget(QLineEdit())
        self.menu.addAction(a)
        for i in range(8):
            self.menu.addAction(str(i))
        QTest.qWait(50)
        row = self.panel.rows[0]
        self.assertEqual(row.kind, "widget")
        self.refill()
        self.assertFalse(shiboken6.isValid(row.widget))              # (the widget goes with its action)
        self.panel.fit(80)
        self.panel.set_scroll(20)
        self.assertEqual(self.panel.shift, 20)

    # -- choosing ------------------------------------------------------------------------------------------------------
    def test_an_action_that_fills_its_own_menu_again(self):
        """(a list of sets: choosing one makes the list again, and the action chosen is deleted by its own handler)"""
        a = self.panel.rows[1].action
        a.triggered.connect(self.refill)
        winmenu._session.choose(a)
        self.assertFalse(shiboken6.isValid(a))
        self.assertEqual(self.chosen, ["two"])
        self.assertIsNone(winmenu._session)


if __name__ == "__main__":
    unittest.main()
