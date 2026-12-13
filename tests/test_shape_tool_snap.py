"""形狀工具: dragging a new shape out snaps its corners as a moved clip snaps - to the canvas's centre lines and edges and to
the other clips' centres and edges, with the guides shown while it lasts; Ctrl draws it freely; KiaseDesign's ends on
whole px."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasedesign import document, shots  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402


class ShapeToolSnap(unittest.TestCase):
    def setUp(self):
        w = self.w = DesignWindow(*document.demo())
        w.resize(1400, 900)
        w.show()
        shots.settle(3)
        self.addCleanup(lambda: (w.shutdown(), w.close(), w.deleteLater(), shots.settle()))
        self.pv = w.preview
        self.drawn = []
        self.pv.shapeDrawn.connect(lambda _k, r: self.drawn.append(r))
        w.set_tool("rect")
        shots.settle(1)

    def at(self, x, y):
        p = self.pv.canvas_to_widget(x, y)
        return QPoint(round(p.x()), round(p.y()))

    def drag(self, a, b, mods=Qt.NoModifier):
        QTest.mousePress(self.pv, Qt.LeftButton, mods, self.at(*a))
        QTest.mouseMove(self.pv, self.at(*b))
        guides = list(self.pv.guides)
        QTest.mouseRelease(self.pv, Qt.LeftButton, mods, self.at(*b))
        shots.settle(1)
        return guides, self.drawn[-1]

    def test_the_corners_snap_with_guides(self):
        cx, cy = self.pv.W / 2, self.pv.H / 2
        guides, r = self.drag((cx + 2, cy + 3), (cx + 200.4, self.pv.H - 2))
        self.assertEqual((r.left(), r.top()), (cx, cy))                 # (the start: on the canvas's centre)
        self.assertEqual(r.bottom(), self.pv.H)                          # (the corner: on its bottom edge)
        self.assertIn(("y", self.pv.H), guides)
        self.assertEqual(r.right(), round(r.right()))                    # (KiaseDesign: whole px)
        self.assertEqual(self.pv.guides, [])                             # (gone once it is drawn)

    def test_ctrl_draws_it_freely(self):
        cx, cy = self.pv.W / 2, self.pv.H / 2
        _guides, r = self.drag((cx + 2, cy + 3), (cx + 200, self.pv.H - 2), Qt.ControlModifier)
        self.assertNotEqual((r.left(), r.top()), (cx, cy))              # (pressed and let go with Ctrl: neither corner snapped)
        self.assertNotEqual(r.bottom(), self.pv.H)


if __name__ == "__main__":
    unittest.main()
