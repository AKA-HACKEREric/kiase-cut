"""形狀工具: choose a shape on the tool bar (right-click picks which, its icon shows it), then drag on the picture to draw it - Shift
square, Alt from the centre, a click alone a default-sized one."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QPointF, QSettings, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tempfile.mkdtemp())
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp())

from kiasecut import project  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from test_soundedit import make  # noqa: E402

APP = QApplication.instance() or QApplication([])
HOME = tempfile.mkdtemp()
MainWindow.app_root = lambda self: HOME
MainWindow.default_library_root = lambda self: os.path.join(HOME, "Library")
MainWindow.show_project_manager = lambda self, *a, **k: None


def run_for(seconds):
    loop = QEventLoop()
    QTimer.singleShot(round(seconds * 1000), loop.quit)
    loop.exec()


def mouse(kind, pos, button=Qt.LeftButton, mods=Qt.NoModifier):
    return QMouseEvent(kind, QPointF(pos), QPointF(pos), button, button, mods)


class ShapeToolTests(unittest.TestCase):
    def setUp(self):
        self.win = MainWindow()
        self.addCleanup(self.win.close)
        self.addCleanup(setattr, self.win, "dirty", False)
        self.win.relink = lambda pr: True
        self.win.resize(1500, 950)
        self.win.show()
        p = make()
        p["compounds"]["pic"] = {"name": "pic", "width": p["width"], "height": p["height"], "duration_us": 1, "static": True,
                                 "tracks": [{"id": "i0", "kind": "video", "name": "v", "clips": []}]}
        self.win.set_project(p)
        self.win.page_tabs.setCurrentIndex(2)
        self.win.open_in_tab("pic")                              # (what has time can only be looked at on that page)
        run_for(0.4)
        self.pv, self.strip = self.win.preview, self.win.tool_strip

    def shapes(self):
        return [c for c in project.walk_clips(self.win.container()["tracks"]) if (c.get("asset") or {}).get("family") not in (None, "solid", "gradient")]

    def draw(self, a, b, mods=Qt.NoModifier):
        """Drag from canvas point a to b by the preview's own handlers (a canvas point stands in for the mouse position)."""
        self.pv._to_canvas = lambda pos: (pos.x(), pos.y())
        self.pv.shape_press(mouse(QMouseEvent.MouseButtonPress, QPointF(*a), mods=mods))
        self.pv.shape_move(mouse(QMouseEvent.MouseMove, QPointF(*b), mods=mods))
        self.pv.shape_release(mouse(QMouseEvent.MouseButtonRelease, QPointF(*b), mods=mods))
        run_for(0.2)

    def test_click_the_tool_then_drag(self):
        self.strip.buttons["shape"].click()
        self.assertIsNotNone(self.pv.shape_tool)
        self.assertTrue(self.strip.buttons["shape"].isChecked())
        self.assertFalse(self.strip.buttons["select"].isChecked())
        self.draw((100, 100), (500, 300))
        self.assertIsNone(self.pv.shape_tool)                                   # (one shape, then back to selecting)
        self.assertTrue(self.strip.buttons["select"].isChecked())
        c = self.shapes()[-1]
        self.assertEqual((c["asset"]["key"], c["asset"]["w"], c["asset"]["h"]), ("shape.rect", 400, 200))
        W, H = self.win.proj["width"], self.win.proj["height"]
        self.assertAlmostEqual(c["transform"]["x"], (300 - W / 2) / (W / 2), places=3)
        self.assertAlmostEqual(c["transform"]["y"], (H / 2 - 200) / (H / 2), places=3)

    def test_shift_alt_and_a_click(self):
        self.strip.buttons["shape"].click()
        self.draw((100, 100), (500, 300), Qt.ShiftModifier)
        c = self.shapes()[-1]
        self.assertEqual((c["asset"]["w"], c["asset"]["h"]), (400, 400))
        self.strip.buttons["shape"].click()
        self.draw((600, 400), (700, 450), Qt.AltModifier)
        c = self.shapes()[-1]
        self.assertEqual((c["asset"]["w"], c["asset"]["h"]), (200, 100))
        self.assertAlmostEqual(c["transform"]["x"], (600 - self.win.proj["width"] / 2) / (self.win.proj["width"] / 2), places=3)
        self.strip.buttons["shape"].click()
        self.draw((300, 300), (301, 301))
        c = self.shapes()[-1]
        self.assertEqual((c["asset"]["w"], c["asset"]["h"]), (160, 160))

    def test_the_right_button_chooses_the_shape(self):
        self.strip.choose("star")
        self.assertEqual(self.pv.shape_tool["key"], "shape.star")
        self.assertEqual(str(self.win.settings().value("shape_tool")), "star")
        self.draw((100, 100), (300, 300))
        self.assertEqual(self.shapes()[-1]["asset"]["family"], "star")
        self.strip.buttons["shape"].click()                                      # (the button keeps the chosen one)
        self.assertEqual(self.pv.shape_tool["key"], "shape.star")
        self.strip.buttons["shape"].click()                                      # (and a second click puts the tool away)
        self.assertIsNone(self.pv.shape_tool)

    def test_a_press_dragged_down_opens_the_choice(self):
        b = self.strip.buttons["shape"]
        asked = []
        self.strip.shape_menu = lambda pos: None                 # (the menu itself is not opened: it would open a moment later, in the
        b.menuRequested.connect(lambda: asked.append(1))         #  next test, and wait there for a choice - on Windows for ever)
        b.mousePressEvent(mouse(QMouseEvent.MouseButtonPress, QPointF(18, 10)))
        b.mouseMoveEvent(mouse(QMouseEvent.MouseMove, QPointF(18, 14)))
        self.assertEqual(asked, [])                                              # (a small move is still a click)
        b.mouseMoveEvent(mouse(QMouseEvent.MouseMove, QPointF(18, 24)))
        self.assertEqual(asked, [1])
        b.mouseReleaseEvent(mouse(QMouseEvent.MouseButtonRelease, QPointF(18, 24)))
        self.assertIsNone(self.pv.shape_tool)                                    # (the release is not a click: the tool stays off)

    def test_the_pen_and_the_shape_tool_take_turns(self):
        self.strip.buttons["shape"].click()
        self.assertTrue(self.pv.pen_begin())
        self.assertIsNone(self.pv.shape_tool)
        self.strip.buttons["shape"].click()
        self.assertIsNone(self.pv.pen)


if __name__ == "__main__":
    unittest.main()
