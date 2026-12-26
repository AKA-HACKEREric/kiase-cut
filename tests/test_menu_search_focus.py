"""A menu with a search box (the node editor's Shift+A), opened in the window (winmenu): the box has the keys from the start and keeps
them while typing - the matches appearing lay the menu out again, which must not take the focus out of it; what is typed goes into the
search even when the focus went elsewhere or a submenu was opened by the pointer (not to the letters that choose items); with the box
empty the arrows and Enter go through the categories."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit  # noqa: E402

from kiasecut import fx  # noqa: E402
from kiasecut.ui import winmenu  # noqa: E402
from kiasecut.ui.node_editor import NodeEditor  # noqa: E402

APP = QApplication.instance() or QApplication([])


def typed(text):
    for ch in text:
        w = QApplication.focusWidget() or QApplication.activeWindow()
        k = getattr(Qt, "Key_" + ch.upper()) if ch.isalnum() else Qt.Key_Space
        for t in (QEvent.KeyPress, QEvent.KeyRelease):
            QApplication.sendEvent(w, QKeyEvent(t, k, Qt.NoModifier, ch))
        QTest.qWait(30)


def pressed(key):
    QTest.keyClick(QApplication.focusWidget() or QApplication.activeWindow(), key)
    QTest.qWait(30)


@unittest.skipUnless(winmenu.ENABLED, "the menus in the window are off")
class SearchMenuFocusTest(unittest.TestCase):
    def setUp(self):
        self.ed = ed = NodeEditor()
        ed.resize(900, 700)
        ed.show()
        ed.activateWindow()
        ed.show_clip({"id": "c1", "type": "image", "effects": [fx.new_effect(fx.GRAPH, "e1")]})
        QTest.qWait(100)
        self.menus = []
        ed.popup = lambda m, pos: (self.menus.append(m), m.popup(pos))       # (not exec: the test goes on while it is open)
        self.added = []
        ed.addRequested.connect(lambda *a: self.added.append(a[1]))
        ed.add_menu(QPointF(0, 0), ed.mapToGlobal(QPoint(100, 100)))
        QTest.qWait(300)
        self.menu = self.menus[0]
        self.root = winmenu._session.panels[0]

        def done():
            if winmenu._session is not None:
                winmenu._session.close(False)
            ed.close()
        self.addCleanup(done)

    def panels(self):
        return [p for p in winmenu._session.panels if not p.closing] if winmenu._session else []

    def hover_category(self):
        i = next(i for i, r in enumerate(self.root.rows) if r.kind == "item" and r.action.menu() is not None)
        QTest.mouseMove(self.root, QPoint(40, self.root.rows[i].y + 5))
        QTest.qWait(winmenu.SUB_DELAY_MS + 250)

    def test_the_box_has_the_focus_when_it_opens(self):
        self.assertIs(QApplication.focusWidget(), self.menu.search)

    def test_typing_on_keeps_the_focus_in_the_box(self):
        typed("blur")
        self.assertEqual(self.menu.search.text(), "blur")
        self.assertIs(QApplication.focusWidget(), self.menu.search)
        for _ in range(4):
            pressed(Qt.Key_Backspace)
        self.assertEqual(self.menu.search.text(), "")
        typed("mix")
        self.assertEqual(self.menu.search.text(), "mix")
        self.assertIs(QApplication.focusWidget(), self.menu.search)

    def test_typing_with_a_submenu_open_searches_and_closes_it(self):
        self.hover_category()
        self.assertEqual(len(self.panels()), 2)
        typed("bl")
        self.assertEqual(self.menu.search.text(), "bl")
        self.assertEqual(len(self.panels()), 1)

    def test_typing_after_the_focus_went_elsewhere_still_searches(self):
        typed("m")
        self.ed.view.setFocus()
        QTest.qWait(30)
        typed("a ")
        self.assertEqual(self.menu.search.text(), "ma ")
        self.assertIsInstance(QApplication.focusWidget(), QLineEdit)

    def test_a_key_is_typed_once_when_the_box_cannot_take_the_focus(self):
        """(it went round and round between the menu and the box, until Python gave up)"""
        s, seen, key = winmenu._session, [], winmenu.Session.key

        def counted(session, e):
            seen.append(1)
            return True if len(seen) > 20 else key(session, e)
        self.ed.view.setFocus()
        with mock.patch.object(winmenu.Session, "key", counted), mock.patch.object(self.menu.search, "setFocus", lambda *_a: None):
            QApplication.sendEvent(self.ed.view, QKeyEvent(QEvent.KeyPress, Qt.Key_M, Qt.NoModifier, "m"))
        self.assertLess(len(seen), 5)
        self.assertEqual(self.menu.search.text(), "m")
        self.assertIs(winmenu._session, s)

    def test_with_the_box_empty_the_arrows_go_through_the_categories_and_letters_search_again(self):
        pressed(Qt.Key_Down)
        self.assertGreaterEqual(self.root.hot, 0)
        pressed(Qt.Key_Right)
        QTest.qWait(250)
        self.assertEqual(len(self.panels()), 2)
        typed("c")
        self.assertEqual(self.menu.search.text(), "c")
        self.assertEqual(len(self.panels()), 1)

    def test_enter_adds_the_first_match(self):
        typed("color ramp")
        pressed(Qt.Key_Return)
        QTest.qWait(100)
        self.assertEqual(self.added[-1]["ref"], "builtin:blender_color_ramp")
        self.assertIsNone(winmenu._session)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(winmenu.ENABLED, "the menus in the window are off")
class ToolButtonMenuTest(unittest.TestCase):
    """The effects panel's 新增效果 button: its menu is opened by the system first (on the press), then put away and opened in the
    window. The button may keep the mouse - the moves over the menu go to it - and the put-away popup may become the active window late."""

    def setUp(self):
        from PySide6.QtWidgets import QMainWindow
        from kiasecut.ui.effects_panel import EffectsPanel
        winmenu.install()
        self.win = QMainWindow()
        self.panel = EffectsPanel()
        self.win.setCentralWidget(self.panel)
        self.win.resize(500, 800)
        self.win.show()
        self.win.activateWindow()
        QTest.qWait(150)
        self.panel.show_clips([{"id": "c1", "type": "image", "effects": [], "start_us": 0, "in_us": 0, "out_us": 1000000}], 0, 30)

        def done():
            if winmenu._session is not None:
                winmenu._session.close(False)
            self.win.close()
        self.addCleanup(done)

    def open_then(self, check):
        """Click the button; check() runs while the menu is open (the swap waits in an event loop of its own)."""
        from PySide6.QtCore import QTimer
        got = []

        def run():
            try:
                got.append(check())
            finally:
                if winmenu._session is not None:
                    winmenu._session.close(False)
        QTimer.singleShot(500, run)
        QTest.mouseClick(self.panel.add_btn, Qt.LeftButton)
        QTest.qWait(900)
        self.assertEqual(len(got), 1, "the menu did not open")
        return got[0]

    def test_moves_over_the_menu_that_went_to_the_button_light_it_and_open_its_submenus(self):
        from PySide6.QtGui import QMouseEvent
        b = self.panel.add_btn

        def check():
            root = winmenu._session.panels[0]
            i = next(i for i, r in enumerate(root.rows) if r.kind == "item" and r.action.menu() is not None)
            gp = root.mapToGlobal(QPoint(60, root.rows[i].y + 8))
            QApplication.sendEvent(b, QMouseEvent(QEvent.MouseMove, QPointF(b.mapFromGlobal(gp)), QPointF(gp),
                                                  Qt.NoButton, Qt.NoButton, Qt.NoModifier))
            QTest.qWait(winmenu.SUB_DELAY_MS + 200)
            return root.hot == i and root.sub is not None and root.sub_row == i
        self.assertTrue(self.open_then(check))

    def test_the_search_box_has_the_focus_every_time_it_opens(self):
        for _ in range(3):
            self.assertIsInstance(self.open_then(lambda: QApplication.focusWidget()), QLineEdit)
