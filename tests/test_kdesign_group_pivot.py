"""群組的中心點 in KiaseDesign: a new group (群組, 加入自動排版, a boolean one) turns about the middle of its layers."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, Qt  # noqa: E402

from kiasecut import canvasgeo  # noqa: E402
from tests.test_kdesign_copy_paste import Base, document, edit, named  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_group_handles import mouse_at as mouse  # noqa: E402


class GroupPivot(Base):
    def middle(self, s, gid):
        b = next(b for b in document.boxes(s.level()) if b.clip["id"] == gid)
        l, t, r, bot = document.extents([b])
        return (l + r) / 2, (t + bot) / 2, b

    def check(self, s, g):
        x, y, b = self.middle(s, g["id"])
        self.assertAlmostEqual(b.pivot_pt().x(), x, delta=0.05)
        self.assertAlmostEqual(b.pivot_pt().y(), y, delta=0.05)
        W, H = s.level()["width"], s.level()["height"]
        self.assertGreater(abs(x - W / 2) + abs(y - H / 2), 20)
        s.apply("x", lambda lvl: edit.set_param(lvl, g["id"], "transform", "rotation", 180.0))
        x2, y2, _b = self.middle(s, g["id"])
        self.assertAlmostEqual(x2, x, delta=0.05)
        self.assertAlmostEqual(y2, y, delta=0.05)

    def test_grouped(self):
        w, s = self.demo()
        self.pick(s, "Rectangle", "Ellipse")
        n = len(s.history.undo_stack)
        w.layer_action("group")
        self.assertEqual(len(s.history.undo_stack), n + 1)
        self.check(s, s.selected_clips()[0])

    def test_laid_out(self):
        w, s = self.demo()
        self.pick(s, "Rectangle", "Ellipse")
        w.add_layout()
        g = s.selected_clips()[0]
        self.assertIn("auto_layout", g["compound"])
        self.check(s, g)

    def test_a_group_already_there_is_left_alone(self):
        w, s = self.demo()
        g = named(s.level(), "Group")
        s.apply("x", lambda lvl: edit.find(lvl, g["id"])[1]["transform"].update(pivot_x=0.0, pivot_y=0.0))
        s.select({g["id"]}, g["id"])
        w.add_layout()
        tf = named(s.level(), "Group")["transform"]
        self.assertEqual((tf["pivot_x"], tf["pivot_y"]), (0.0, 0.0))

    def test_boolean(self):
        w, s = self.demo()
        self.pick(s, "Rectangle", "Ellipse")
        w.boolean("union", "聯集")
        self.check(s, s.selected_clips()[0])

    def test_its_handles_and_its_ring(self):
        w, s = self.demo()
        self.pick(s, "Rectangle", "Ellipse")
        w.layer_action("group")
        gid = s.selected_clips()[0]["id"]
        s.apply("x", lambda lvl: edit.set_param(lvl, gid, "transform", "rotation", 30.0))
        pv = w.preview
        find = lambda: next(b for b in document.boxes(s.level()) if b.clip["id"] == gid)     # noqa: E731
        corners = lambda: [v for q in find().outline() for v in q.toTuple()]                 # noqa: E731
        was, ring, n = corners(), find().pivot_pt(), len(s.history.undo_stack)
        free = Qt.ControlModifier | Qt.ShiftModifier
        mouse(pv, "press", ring, free)
        self.assertEqual(pv.drag["kind"], "pivot")
        for i in (0.5, 1.0):
            mouse(pv, "move", ring + QPointF(60, 90) * i, free)
        live = next(c for tr in s.shown_view()["tracks"] for c in tr["clips"] if c["id"] == gid)
        got = [v for q in canvasgeo.layer_box(live, s.level()["width"], s.level()["height"], 0, 30.0).outline() for v in q.toTuple()]
        for a, b in zip(got, was):
            self.assertAlmostEqual(a, b, delta=0.1)
        mouse(pv, "release", ring + QPointF(60, 90), free)
        for a, b in zip(corners(), was):
            self.assertAlmostEqual(a, b, delta=0.1)
        self.assertAlmostEqual(find().pivot_pt().x(), ring.x() + 60, delta=0.5)
        self.assertEqual(len(s.history.undo_stack), n + 1)
        at = {(x, y): q for x, y, q in find().handles()}
        a, c = at[(-1, -1)], at[(1, 1)]
        mouse(pv, "press", c)
        for i in (0.8, 0.5):
            mouse(pv, "move", a + (c - a) * i, Qt.ControlModifier)
        mouse(pv, "release", a + (c - a) * 0.5, Qt.ControlModifier)
        g = edit.find(s.level(), gid)[1]
        self.assertAlmostEqual(g["transform"]["scale"], 0.5, 1)
        self.assertAlmostEqual({(x, y): q for x, y, q in find().handles()}[(-1, -1)].x(), a.x(), delta=0.5)


if __name__ == "__main__":
    unittest.main()
