"""KiaseDesign's 對齊 / 分佈: 水平 and 垂直平均分佈 each move along their own way only; artboards picked together line up
and spread as layers do (one undo step); the 間距 fields put a typed gap between every two; the keys are Lunacy's
(Alt+A / D / W / S / H / V, Alt+Shift+H / V) and the 圖層 menu has them."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_kdesign_artboards import Base  # noqa: E402  (the window with three artboards)

from kiasecut import shortcuts  # noqa: E402
from kiasedesign import document, prefs, shots  # noqa: E402


class ModelTests(unittest.TestCase):
    def test_align_and_space_places(self):
        rects = {"a": (0, 0, 100, 50), "b": (300, 40, 50, 50), "c": (150, 90, 10, 10)}
        self.assertEqual(document.align_places(rects, "top"), {"b": (300, 0), "c": (150, 0)})
        self.assertEqual(document.align_places(rects, "right"), {"a": (250, 0), "c": (340, 90)})
        self.assertEqual(document.align_places({"a": rects["a"]}, "left"), {})
        axis, gaps = document.spacing_of(rects, "x")
        self.assertEqual((axis, gaps), ("x", [50, 140]))
        places = document.space_places(rects, "x", 20)
        self.assertEqual(places, {"c": (120, 90), "b": (150, 40)})
        places = document.space_places(rects, "y")          # (only y moves)
        self.assertTrue(all(places[k][0] == rects[k][0] for k in places))


class WindowTests(Base):
    def two_layers(self):
        lvl = self.s.level()
        ids = [b.clip["id"] for b in self.w.preview.visible_boxes() if not b.locked][-2:]
        self.assertEqual(len(ids), 2)
        self.s.select(set(ids), ids[0])
        shots.settle()
        return ids, lvl

    def test_distribute_moves_along_its_own_way_only(self):
        ids, _ = self.two_layers()
        pv = self.w.preview
        before = {b.clip["id"]: b.extents() for b in pv._picked_boxes()}
        self.w.distribute("y", 30)
        shots.settle()
        after = {b.clip["id"]: b.extents() for b in pv._picked_boxes()}
        for cid in ids:
            self.assertAlmostEqual(before[cid][0], after[cid][0], delta=0.01)       # (x stays)
        axis, gap = self.w.spacing("y")
        self.assertEqual(axis, "y")
        self.assertAlmostEqual(gap, 30, delta=0.6)
        self.w.design.set_value("gap_x", 12)
        shots.settle()
        self.assertAlmostEqual(self.w.spacing("x")[1], 12, delta=0.6)

    def test_artboards_line_up_and_spread_in_one_step(self):
        s = self.s
        s.pick_boards([self.a, self.b, self.c], self.a)
        shots.settle()
        was = {k: document.rect_of(self.root, k) for k in (self.a, self.b, self.c)}
        s.move_artboard(self.b, was[self.b][0], was[self.b][1] + 200)
        s.pick_boards([self.a, self.b, self.c], self.a)
        self.w.align("top")
        tops = {document.rect_of(self.root, k)[1] for k in (self.a, self.b, self.c)}
        self.assertEqual(len(tops), 1)
        self.w.distribute("x", 40)
        r = sorted((document.rect_of(self.root, k) for k in (self.a, self.b, self.c)), key=lambda r: r[0])
        self.assertEqual([n[0] - (p[0] + p[2]) for p, n in zip(r, r[1:])], [40, 40])
        s.undo()
        s.undo()
        self.assertNotEqual(len({document.rect_of(self.root, k)[1] for k in (self.a, self.b, self.c)}), 1)

    def test_the_panel_offers_artboards_alignment_when_several_are_picked(self):
        self.s.pick_boards([self.a, self.b], self.a)
        shots.settle()
        self.w.design.refresh()
        f = self.w.design.fields
        self.assertTrue(f["dist_h"].isEnabled())
        self.assertIn("gap_x", f)


class ArtboardSnapTests(Base):
    def test_the_artboard_tool_and_a_moved_artboard_settle_on_the_others(self):
        from PySide6.QtCore import QPointF, Qt
        from test_kdesign_artboards import drag
        w, s = self.w, self.s
        k = w.canvas.scale()
        ax, ay, aw, ah = document.rect_of(self.root, self.a)
        w.set_tool("artboard")
        start = w.canvas.to_widget(ax, ay + ah + 300)
        end = w.canvas.to_widget(ax + aw + 2.5 / k * 0 + 3 / k, ay + ah + 600)     # (3 screen px past its right edge)
        drag(w.preview, start, end)
        shots.settle()
        new = s.boards()[-1]
        x, y, nw, nh = document.rect_of(self.root, new)
        self.assertEqual((x, x + nw), (ax, ax + aw))                            # (both edges on the first artboard's)
        w.set_tool("artboard")
        drag(w.preview, w.canvas.to_widget(ax, ay + ah + 700), end + QPointF(0, 400), Qt.ControlModifier)
        x, _y, nw, _h = document.rect_of(self.root, s.boards()[-1])
        self.assertNotEqual(x + nw, ax + aw)                                    # (Ctrl: free)


class KeyTests(unittest.TestCase):
    def test_lunacy_align_keys(self):
        prefs.register()
        keys = {cid: ks for cid, _l, ks in prefs.COMMANDS}
        self.assertEqual(keys["design.align.right"], ("Alt+D",))
        self.assertNotIn("Alt+D", keys["design.duplicate"])
        for cid in ("design.align.left", "design.distribute.h", "design.distribute.v"):
            self.assertIn(cid, shortcuts.BY_ID)


if __name__ == "__main__":
    unittest.main()
