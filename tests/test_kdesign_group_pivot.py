"""群組的中心點 in KiaseDesign: a new group (群組, 加入自動排版, a boolean one) turns about the middle of its layers."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, Qt  # noqa: E402

from kiasecut import canvasgeo  # noqa: E402
from tests.test_kdesign_copy_paste import Base, document, edit, named, shots  # noqa: E402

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

    def test_a_plain_drag_from_the_middle_moves_it_once_a_layer_of_it_was_moved(self):
        w, s = self.demo()
        self.pick(s, "Rectangle", "Ellipse")
        w.layer_action("group")
        gid = s.selected_clips()[0]["id"]
        kid = edit.find(s.level(), gid)[1]["tracks"][0]["clips"][0]["id"]
        s.apply("x", lambda lvl: edit.set_param(lvl, kid, "transform", "x", edit.find(lvl, kid)[1]["transform"]["x"] + 0.02))
        x, y, _b = self.middle(s, gid)
        mouse(w.preview, "press", QPointF(x, y))
        self.assertEqual(w.preview.drag["kind"], "move")
        mouse(w.preview, "release", QPointF(x, y))

    def test_alt_at_the_corner_the_pivot_is_on(self):
        w, s = self.demo()
        self.pick(s, "Rectangle", "Ellipse")
        w.layer_action("group")
        gid = s.selected_clips()[0]["id"]
        b = self.middle(s, gid)[2]
        spot, W, H = b.spot(1, 1), s.level()["width"], s.level()["height"]
        s.apply("x", lambda lvl: edit.find(lvl, gid)[1]["transform"].update(pivot_x=spot.x() / (W / 2), pivot_y=-spot.y() / (H / 2)))
        a = next(q for x, y, q in self.middle(s, gid)[2].handles() if (x, y) == (1, 1))
        mods = Qt.AltModifier | Qt.ControlModifier
        mouse(w.preview, "press", a, Qt.AltModifier)
        for i in (0.5, 1.0):
            mouse(w.preview, "move", a + QPointF(30, 16) * i, mods)
        mouse(w.preview, "release", a + QPointF(30, 16), mods)
        self.assertTrue(1.0 < edit.find(s.level(), gid)[1]["transform"]["scale"] < 1.3)

    # -- X / Y / W / H of the right panel ------------------------------------------------------------------------------------
    def numbers(self, w):
        shots.settle(3)
        return [round(w.design.fields[k].value(), 2) for k in "XYWH"]

    def frame(self, s, gid):
        """(left, top, width, height) of the group's frame as it is when not turned, about its middle."""
        b = next(b for b in document.boxes(s.level()) if b.clip["id"] == gid)
        a, c, d, e = b.outline()
        w, h = (c - a), (e - a)
        w, h = math.hypot(w.x(), w.y()), math.hypot(h.x(), h.y())
        m = (a + d) / 2
        return [m.x() - w / 2, m.y() - h / 2, w, h]

    def near(self, a, b, delta=0.05):
        for x, y in zip(a, b):
            self.assertAlmostEqual(x, y, delta=delta, msg=f"{a} {b}")

    def grouped(self):
        w, s = self.demo()
        self.pick(s, "Rectangle", "Ellipse")
        w.layer_action("group")
        return w, s, s.selected_clips()[0]["id"]

    def test_the_panel_shows_what_is_in_it(self):
        w, s, gid = self.grouped()
        l, t, r, b = document.extents([next(b for b in document.boxes(s.level()) if b.clip["id"] == gid)])
        at = [l, t, r - l, b - t]
        self.near(self.numbers(w), at)
        for deg in (90.0, 45.0, 180.0):                                  # (turned about its middle: it is where it was, as big)
            s.apply("x", lambda lvl: edit.set_param(lvl, gid, "transform", "rotation", deg))
            self.near(self.numbers(w), at)
        s.apply("x", lambda lvl: (edit.set_param(lvl, gid, "transform", "rotation", 0.0), edit.set_param(lvl, gid, "transform", "scale", 1.5)))
        self.near(self.numbers(w), [l - at[2] / 4, t - at[3] / 4, at[2] * 1.5, at[3] * 1.5])
        css = w.design.css_of(s.selected_clips()[0])
        self.assertIn(f"width: {round(at[2] * 1.5)}px;", css)
        self.assertIn(f"left: {round(l - at[2] / 4)}px;", css)

    def test_a_number_typed_is_where_and_how_big_it_is(self):
        for tf in ({}, {"rotation": 30.0, "scale": 0.8}, {"rotation": -70.0, "pivot_x": 0.0, "pivot_y": 0.0, "flip_h": True}):
            with self.subTest(tf):
                w, s, gid = self.grouped()
                s.apply("x", lambda lvl: edit.find(lvl, gid)[1]["transform"].update(tf))
                shots.settle(3)
                x, y, wide, high = self.frame(s, gid)
                n = len(s.history.undo_stack)
                w.design.set_value("X", 300)
                self.near(self.frame(s, gid), [300, y, wide, high])
                w.design.set_value("Y", 150)
                self.near(self.frame(s, gid), [300, 150, wide, high])
                w.design.set_value("W", wide * 0.5)                      # (its proportions kept, its middle where it is)
                self.near(self.frame(s, gid), [300 + wide / 4, 150 + high / 4, wide / 2, high / 2])
                w.design.set_value("H", high)
                self.near(self.frame(s, gid), [300, 150, wide, high], 0.1)
                self.near(self.numbers(w), [300, 150, wide, high], 0.1)
                self.assertEqual(len(s.history.undo_stack), n + 4)

    def test_a_hidden_one_too(self):
        w, s, gid = self.grouped()
        was = self.numbers(w)
        s.apply("x", lambda lvl: edit.find(lvl, gid)[0].update(hidden=True))
        s.select({gid}, gid)
        self.near(self.numbers(w), was)

    def test_after_a_corner_was_dragged(self):
        """(which writes both scales, still tied)"""
        w, s, gid = self.grouped()
        s.apply("x", lambda lvl: edit.find(lvl, gid)[1]["transform"].update(scale=1.2, scale_y=1.2))
        x, y, wide, high = self.frame(s, gid)
        w.design.set_value("W", wide / 2)
        self.near(self.frame(s, gid)[2:], [wide / 2, high / 2])

    def test_a_group_in_a_group(self):
        w, s, gid = self.grouped()
        out = s.apply_root("x", lambda root, lvl: edit.make_group(root, lvl, [gid, named(lvl, "Title")["id"]]))
        s.select({gid}, gid)
        was = self.numbers(w)
        w.design.set_value("X", was[0] + 40)
        self.near(self.numbers(w), [was[0] + 40] + was[1:])
        self.assertIsNotNone(out)

    def test_a_layer_has_the_numbers_it_had(self):
        w, s = self.demo()
        (rid,) = self.pick(s, "Rectangle")
        s.apply("x", lambda lvl: edit.set_param(lvl, rid, "transform", "rotation", 30.0))
        b = next(b for b in document.boxes(s.level()) if b.clip["id"] == rid)
        self.near(self.numbers(w), [b.cx - b.w / 2, b.cy - b.h / 2, b.w, b.h])
        w.design.set_value("X", 77)
        self.near(self.numbers(w)[:1], [77])


if __name__ == "__main__":
    unittest.main()
