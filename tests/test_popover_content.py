"""A Popover's content (ui/popover.py: 播放設定's panel) is given back to where it came from when the popover closes - not to
the window the popover was in: under a button in a floating panel that window goes away (the panel is put back, the layout
changes), and the content went with it; the next J / L read a 播放速度 box that was gone and the program ended."""
import gc
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shiboken6  # noqa: E402
from PySide6.QtCore import QEvent, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QPushButton, QVBoxLayout, QWidget  # noqa: E402

from kiasecut.ui import popover  # noqa: E402

APP = QApplication.instance() or QApplication([])


def settle():
    gc.collect()
    APP.processEvents()
    APP.sendPostedEvents(None, QEvent.DeferredDelete)
    APP.processEvents()


class PopoverContentTests(unittest.TestCase):
    def panel(self, parent=None):
        panel = QWidget(parent)
        box = QComboBox()
        box.addItems(["0.5×", "1×", "2×"])
        QVBoxLayout(panel).addWidget(box)
        return panel, box

    def opened_and_closed(self, button, panel, focus):
        pop = popover.Popover(button, content=panel)
        pop.place(button, button.rect())
        QTimer.singleShot(0, lambda: pop.finish(False))
        pop.run(focus)
        settle()

    def test_the_content_outlives_the_window_the_popover_was_in(self):
        floating = QWidget()                              # (a panel floating in a window of its own)
        button = QPushButton("播放設定", floating)
        floating.show()
        panel, box = self.panel()
        for _ in range(2):                                # (opened more than once: it is the same panel each time)
            self.opened_and_closed(button, panel, box)
            self.assertIsNone(panel.parentWidget())
            self.assertFalse(panel.isVisible())
        floating.deleteLater()                            # the panel is put back / the layout changes
        del button
        settle()
        self.assertTrue(shiboken6.isValid(panel) and shiboken6.isValid(box))
        self.assertEqual(box.count(), 3)
        home = QWidget()                                  # and it opens again, somewhere else
        again = QPushButton("播放設定", home)
        home.show()
        self.opened_and_closed(again, panel, box)
        self.assertEqual(box.currentText(), "0.5×")

    def test_content_that_had_a_parent_goes_back_to_it(self):
        window = QWidget()
        button = QPushButton("時基", window)
        holder = QWidget(window)
        panel, box = self.panel(holder)
        window.show()
        self.opened_and_closed(button, panel, box)
        self.assertIs(panel.parentWidget(), holder)
        self.assertFalse(panel.isVisible())


if __name__ == "__main__":
    unittest.main()
