"""The pen tool's feel: snapping, closing with a drag, Space, bending a segment, undo point by point."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402

from test_align_space import APP, scene  # noqa: E402,F401
import test_pen_tool as tpt  # noqa: E402
from test_pen_tool import mouse, pv_nodes  # noqa: E402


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


class SpaceAndUndo(unittest.TestCase):
    def setUp(self):
        self.p, self.pv = scene((100, 100))
        self.pv.resize(1000, 600)
        self.pv.pen_begin()

    def nodes(self):
        return self.pv.pen["paths"][0]["nodes"]

    def test_space_moves_the_point_being_put(self):
        pv = self.pv
        mouse(pv, "press", (500, 500))
        mouse(pv, "move", (700, 500))                       # (the handle: 200 out)
        press_key(pv, Qt.Key_Space)
        pv.pen["drag"]["space_m"] = QPointF(700, 500)       # (where the mouse was when it went down: not the offscreen cursor)
        mouse(pv, "move", (750, 540))                       # (the point goes with the mouse, the handle stays as it is)
        n = self.nodes()[0]
        self.assertAlmostEqual(n[0], 550, delta=0.5)
        self.assertAlmostEqual(n[1], 540, delta=0.5)
        self.assertAlmostEqual(n[4], 200, delta=0.5)
        pv._pen_space(False)
        mouse(pv, "move", (850, 540))                       # (then the handle follows again: from the new place)
        n = self.nodes()[0]
        self.assertAlmostEqual(n[4], 300, delta=0.5)
        mouse(pv, "release", (850, 540))

    def test_undo_and_redo_one_point_at_a_time(self):
        pv = self.pv
        for pt in ((300, 300), (600, 300), (600, 600)):
            mouse(pv, "press", pt)
            mouse(pv, "release", pt)
        press_key(pv, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(len(self.nodes()), 2)
        press_key(pv, Qt.Key_Backspace)
        self.assertEqual(len(self.nodes()), 1)
        press_key(pv, Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
        self.assertEqual(len(self.nodes()), 2)
        self.assertEqual([round(v) for v in self.nodes()[1][:2]], [600, 300])
        mouse(pv, "press", (900, 900))                      # (a new point: nothing left to redo)
        mouse(pv, "release", (900, 900))
        press_key(pv, Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
        self.assertEqual(len(self.nodes()), 3)


class Segments(unittest.TestCase):
    """An open path 400,300 - 800,300 - 800,600 - 400,600 in edit mode."""

    def setUp(self):
        tpt.MultiSelect.setUp(self)

    def apply(self):
        from kiasecut import edit
        for g, vals in self.got[-1][1].items():
            for k, v in vals.items():
                edit.set_param(self.p, "k0", g, k, v)
        self.pv.set_scene(self.p, 0, "k0", {"k0"})

    def test_hover_marks_the_segment(self):
        mouse(self.pv, "move", (600, 301))
        self.assertEqual(self.pv.pen["hover_seg"][:2], (0, 0))
        self.assertAlmostEqual(self.pv.pen["hover_seg"][2], 0.5, delta=0.02)
        mouse(self.pv, "move", (600, 450))
        self.assertIsNone(self.pv.pen["hover_seg"])

    def test_a_click_puts_a_point_on_the_segment(self):
        mouse(self.pv, "press", (600, 300))
        self.assertEqual(self.got, [])                     # (not yet: a drag bends it instead)
        mouse(self.pv, "release", (600, 300))
        self.assertEqual(len(self.pv.pen["paths"][0]["nodes"]), 5)
        self.assertEqual(self.pv.pen["sel"], {(0, 1)})
        self.apply()
        self.assertEqual(len(pv_nodes(self.pv, self.p)), 5)

    def test_a_drag_bends_the_segment_through_the_mouse(self):
        mouse(self.pv, "press", (600, 300))
        mouse(self.pv, "move", (600, 340))
        mouse(self.pv, "move", (600, 400))
        mouse(self.pv, "release", (600, 400))
        self.assertEqual(len(self.pv.pen["paths"][0]["nodes"]), 4)       # (no point added)
        a, b = self.pv.pen["paths"][0]["nodes"][:2]
        self.assertEqual((a[0], a[1], b[0], b[1]), (400, 300, 800, 300))
        mid_y = 0.125 * 300 + 0.375 * (300 + a[5]) + 0.375 * (300 + b[3]) + 0.125 * 300
        self.assertAlmostEqual(mid_y, 400, delta=1)
        self.apply()
        nodes = pv_nodes(self.pv, self.p)
        self.assertAlmostEqual(nodes[0][5], a[5], delta=0.5)


class Continue(unittest.TestCase):
    """The open path 400,300 - 800,300 - 800,600 - 400,600 in edit mode: a click on an end goes on drawing from it."""

    def setUp(self):
        tpt.MultiSelect.setUp(self)

    def finish(self):
        from kiasecut import edit
        press_key(self.pv, Qt.Key_Return)
        for g, vals in self.got[-1][1].items():
            for k, v in vals.items():
                edit.set_param(self.p, "k0", g, k, v)
        self.pv.set_scene(self.p, 0, "k0", {"k0"})
        return [[round(v) for v in n[:2]] for n in pv_nodes(self.pv, self.p)]

    def test_a_click_on_the_last_point_goes_on_after_it(self):
        pv = self.pv
        mouse(pv, "press", (400, 600))
        mouse(pv, "release", (400, 600))
        self.assertEqual(pv.pen["cur"], 0)
        mouse(pv, "press", (400, 900))
        mouse(pv, "release", (400, 900))
        self.assertEqual(self.finish(), [[400, 300], [800, 300], [800, 600], [400, 600], [400, 900]])

    def test_a_click_on_the_first_point_puts_the_new_point_in_front(self):
        pv = self.pv
        mouse(pv, "press", (400, 300))
        mouse(pv, "release", (400, 300))
        self.assertEqual(pv.pen["cur"], 0)
        mouse(pv, "press", (200, 300))
        mouse(pv, "release", (200, 300))
        self.assertEqual(self.finish(), [[200, 300], [400, 300], [800, 300], [800, 600], [400, 600]])

    def test_dragging_an_end_still_moves_it(self):
        pv = self.pv
        mouse(pv, "press", (400, 600))
        mouse(pv, "move", (450, 650))
        mouse(pv, "move", (500, 700))
        mouse(pv, "release", (500, 700))
        self.assertIsNone(pv.pen["cur"])
        self.assertEqual([round(v) for v in pv.pen["paths"][0]["nodes"][3][:2]], [500, 700])

    def test_undo_does_not_eat_the_old_points(self):
        pv = self.pv
        mouse(pv, "press", (400, 300))
        mouse(pv, "release", (400, 300))
        press_key(pv, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(len(pv.pen["paths"][0]["nodes"]), 4)

    def test_a_double_click_on_an_end_toggles_it_and_does_not_go_on(self):
        pv = self.pv
        mouse(pv, "press", (400, 600))
        mouse(pv, "release", (400, 600))
        mouse(pv, "double", (400, 600))
        self.assertIsNone(pv.pen["cur"])
        self.assertTrue(any(pv.pen["paths"][0]["nodes"][3][2:6]))      # (smooth now)


if __name__ == "__main__":
    unittest.main()
