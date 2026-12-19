"""The field typed in is kept above the on-screen keyboard: its scroll areas scroll up, a dialog moves up, and all goes
back when the keyboard is gone (ui/softkeyboard.py)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import (QApplication, QDialog, QLineEdit, QScrollArea, QSpinBox, QVBoxLayout,  # noqa: E402
                               QWidget)

APP = QApplication.instance() or QApplication([])

from kiasecut.ui import softkeyboard  # noqa: E402


def panel():
    """A window with a scroll area of 30 fields, 30 px each, 300 px tall."""
    win = QWidget()
    win.resize(400, 300)
    area = QScrollArea(win)
    area.setGeometry(0, 0, 400, 300)
    inner = QWidget()
    lay = QVBoxLayout(inner)
    fields = []
    for i in range(30):
        f = QSpinBox() if i == 8 else QLineEdit(str(i))
        f.setFixedHeight(30)
        lay.addWidget(f)
        fields.append(f)
    area.setWidget(inner)
    win.show()
    APP.processEvents()
    return win, area, fields


def bottom(widget):
    return widget.mapToGlobal(QPoint(0, widget.height())).y()


class SoftKeyboardTests(unittest.TestCase):
    def test_a_field_under_the_keyboard_is_scrolled_up_and_back(self):
        win, area, fields = panel()
        keeper = softkeyboard.Keeper()
        f = fields[8]
        top = win.mapToGlobal(QPoint(0, 150)).y()                  # (the keyboard over the window's lower half)
        self.assertGreater(bottom(f), top)
        keeper.reveal(top, f.findChild(QLineEdit))               # (a number box's own text field has the focus)
        self.assertLessEqual(bottom(f) + softkeyboard.MARGIN, top + 1)
        self.assertGreater(area.verticalScrollBar().value(), 0)
        keeper.hide()
        self.assertEqual(area.verticalScrollBar().value(), 0)
        win.close()

    def test_a_field_in_sight_is_left_alone(self):
        win, area, fields = panel()
        keeper = softkeyboard.Keeper()
        keeper.reveal(win.mapToGlobal(QPoint(0, 250)).y(), fields[0])
        self.assertEqual(area.verticalScrollBar().value(), 0)
        self.assertEqual(keeper.scrolled, {})
        win.close()

    def test_a_dialog_moves_up_and_back(self):
        dlg = QDialog()
        dlg.setGeometry(100, 400, 300, 120)
        lay = QVBoxLayout(dlg)
        edit = QLineEdit()
        lay.addStretch()
        lay.addWidget(edit)
        dlg.show()
        APP.processEvents()
        before = dlg.pos()
        keeper = softkeyboard.Keeper()
        top = bottom(edit) - 40
        keeper.reveal(top, edit)
        self.assertLessEqual(bottom(edit) + softkeyboard.MARGIN, top + 1)
        keeper.hide()
        self.assertEqual(dlg.pos(), before)
        dlg.close()

    def test_a_window_that_is_no_dialog_moves_up_and_back(self):
        """The main window: a field at its bottom (the node editor's) that nothing can scroll into sight."""
        win = QWidget()
        win.setGeometry(0, 0, 400, 300)
        lay = QVBoxLayout(win)
        edit = QLineEdit()
        lay.addStretch()
        lay.addWidget(edit)
        win.show()
        APP.processEvents()
        before = win.pos()
        keeper = softkeyboard.Keeper()
        top = bottom(edit) - 60
        keeper.reveal(top, edit)
        self.assertLessEqual(bottom(edit) + softkeyboard.MARGIN, top + 3)       # (the test window's frame counts for 2)
        self.assertLess(win.pos().y(), before.y())
        keeper.hide()
        self.assertEqual(win.pos(), before)
        win.close()

    def test_a_release_without_its_press_gets_one(self):
        """Android's first key after the keyboard comes up: only its release reaches Qt."""
        from PySide6.QtCore import QEvent, QObject, Qt
        from PySide6.QtGui import QKeyEvent
        win = QWidget()
        win.show()
        APP.processEvents()
        handle = win.windowHandle()
        got = []

        class Log(QObject):
            def eventFilter(self, _o, e):
                if e.type() in (QEvent.KeyPress, QEvent.KeyRelease):
                    got.append((e.type(), e.key(), e.text()))
                return False
        log = Log()
        handle.installEventFilter(log)
        lost = softkeyboard.LostPress()
        release = QKeyEvent(QEvent.KeyRelease, Qt.Key_4, Qt.NoModifier, "4")
        lost.see(handle, release)                                   # (no press before it)
        self.assertEqual(got, [(QEvent.KeyPress, Qt.Key_4, "4")])
        del got[:]
        lost.see(handle, QKeyEvent(QEvent.ShortcutOverride, Qt.Key_2, Qt.NoModifier, "2"))     # (a key that came whole)
        lost.see(handle, QKeyEvent(QEvent.KeyRelease, Qt.Key_2, Qt.NoModifier, "2"))
        self.assertEqual(got, [])
        lost.see(win, release)                                      # (only what comes to a window counts)
        self.assertEqual(got, [])
        win.close()

    def test_androids_keyboard_is_counted_in_the_widgets_pixels(self):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QGuiApplication
        ratio = QGuiApplication.primaryScreen().devicePixelRatio()
        self.assertEqual(softkeyboard.top_of(QRectF(0, 1200, 3200, 900), "android"), 1200 / ratio)
        self.assertEqual(softkeyboard.top_of(QRectF(0, 1200, 3200, 900), "linux"), 1200)

    def test_the_focus_moving_while_the_keyboard_is_up_reveals_the_new_field(self):
        win, area, fields = panel()
        keeper = softkeyboard.Keeper()
        top = win.mapToGlobal(QPoint(0, 150)).y()
        keeper.reveal(top, fields[1])
        keeper.focus_changed(fields[1], fields[20])
        self.assertLessEqual(bottom(fields[20]) + softkeyboard.MARGIN, top + 1)
        keeper.hide()
        keeper.focus_changed(fields[20], fields[29])             # (no keyboard: nothing moves)
        self.assertEqual(area.verticalScrollBar().value(), 0)
        win.close()

    def test_the_mode_is_set_on_android_only(self):
        self.assertFalse(softkeyboard.set_android_mode("resize"))
        with mock.patch.object(sys, "platform", "android"):
            self.assertFalse(softkeyboard.set_android_mode("sideways"))
        self.assertEqual(softkeyboard.MODES["resize"], 0x10)


if __name__ == "__main__":
    unittest.main()
