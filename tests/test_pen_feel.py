"""The pen tool's feel: snapping, closing with a drag, Space, bending a segment, undo point by point."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402

from test_align_space import APP, scene  # noqa: E402,F401
from test_pen_tool import mouse  # noqa: E402


def press_key(pv, k, mods=Qt.NoModifier):
    act = pv.pen_key(QKeyEvent(QEvent.KeyPress, k, mods))
    assert act is not None
    act()


class Snap(unittest.TestCase):
    def setUp(self):
        self.p, self.pv = scene((100, 100))                 # (a clip spanning x 4 - 196, y 46 - 154)
        self.pv.resize(1000, 600)
        self.pv.pen_begin()

    def first(self):
        return self.pv.pen["paths"][0]["nodes"][0]

    def test_point_settles_on_another_clips_edge(self):
        mouse(self.pv, "press", (1000, 600))               # (nowhere near: stays)
        mouse(self.pv, "release", (1000, 600))
        mouse(self.pv, "press", (198.5, 700))
        mouse(self.pv, "release", (198.5, 700))
        self.assertAlmostEqual(self.pv.pen["paths"][0]["nodes"][1][0], 196, delta=0.01)

    def test_whole_px_and_ctrl_frees(self):
        self.pv.whole_px = True
        mouse(self.pv, "press", (500.4, 300.6))
        mouse(self.pv, "release", (500.4, 300.6))
        mouse(self.pv, "press", (800.4, 400.6), mods=Qt.ControlModifier)
        mouse(self.pv, "release", (800.4, 400.6), mods=Qt.ControlModifier)
        a, b = self.pv.pen["paths"][0]["nodes"][:2]
        self.assertEqual((a[0], a[1]), (500, 301))
        self.assertAlmostEqual(b[0], 800.4, delta=0.01)

    def test_handle_snaps_to_a_line(self):
        mouse(self.pv, "press", (500, 300))
        mouse(self.pv, "move", (900, 300))
        mouse(self.pv, "move", (1000, 300))               # (the canvas edge: 1920 / 2 is 960, a handle at 960 - 500 = 460)
        n = self.first()
        mouse(self.pv, "move", (960 + 1.5, 305))
        n = self.first()
        self.assertAlmostEqual(n[0] + n[4], 960, delta=0.01)
        self.assertAlmostEqual(n[0] + n[2], 2 * 500 - 960, delta=0.01)
        mouse(self.pv, "release", (961.5, 305))


class Close(unittest.TestCase):
    def setUp(self):
        self.p, self.pv = scene((100, 100))
        self.pv.resize(1000, 600)
        self.done = []
        self.pv.penFinished.connect(self.done.append)
        self.pv.pen_begin()
        for pt in ((500, 500), (1200, 500), (900, 900)):
            mouse(self.pv, "press", pt)
            mouse(self.pv, "release", pt)

    def test_a_click_on_the_start_closes_on_release(self):
        mouse(self.pv, "press", (500, 500))
        self.assertEqual(self.done, [])                     # (not yet: a drag may pull its handle)
        mouse(self.pv, "release", (500, 500))
        self.assertTrue(self.done[0][0]["closed"])
        self.assertEqual(self.done[0][0]["nodes"][0][2:], [0.0, 0.0, 0.0, 0.0])

    def test_dragging_on_the_start_pulls_its_handle(self):
        mouse(self.pv, "press", (500, 500))
        mouse(self.pv, "move", (600, 500))
        self.assertTrue(self.pv.pen["paths"][0]["closed"])  # (shown closed while it is pulled)
        mouse(self.pv, "move", (700, 520))
        mouse(self.pv, "release", (700, 520))
        n = self.done[0][0]["nodes"][0]
        self.assertTrue(self.done[0][0]["closed"])
        self.assertAlmostEqual(n[2], -200, delta=2)         # (the handle that comes in is the drag turned round)
        self.assertAlmostEqual(n[3], -20, delta=2)


if __name__ == "__main__":
    unittest.main()
