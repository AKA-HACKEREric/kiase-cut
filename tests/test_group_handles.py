"""A group's handles on the canvas: the ones of any clip, round what is in it - it is scaled and turned there, itself and not the
clips in it - and its 中心點, dragged without the picture moving (grouppivot.py), unlike a clip's, which swings."""
import copy
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402

from kiasecut import canvasgeo, edit, project  # noqa: E402
from kiasecut.canvasgeo import unlift  # noqa: E402
from test_align_space import scene  # noqa: E402
from test_group_canvas_edit import click, drag, mouse, near  # noqa: E402

W, H = 1920, 1080


def mouse_at(pv, kind, pt, mods=Qt.NoModifier):
    """test_group_canvas_edit's mouse() for a preview that is somewhere in a window: the event says where on the screen it is too."""
    r = pv._rect()
    w = QPointF(r.x() + pt.x() / pv.W * r.width(), r.y() + pt.y() / pv.H * r.height())
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
    e = QMouseEvent(t, w, pv.mapToGlobal(w), Qt.NoButton if kind == "move" else Qt.LeftButton,
                    Qt.NoButton if kind == "release" else Qt.LeftButton, mods)
    {"press": pv.mousePressEvent, "move": pv.mouseMoveEvent, "release": pv.mouseReleaseEvent}[kind](e)


FREE = Qt.ControlModifier


class Case(unittest.TestCase):
    """k0 and k1 (192 x 108 px) in a group: from (404, 296) to (796, 504), its middle (600, 400); k2 beside it."""

    def setUp(self):
        self.p, self.pv = scene((500, 350), (700, 450), (1500, 900))
        self.pv.resize(960, 540)
        self.g = edit.make_group(self.p, self.p, ["k0", "k1"])
        self.gid = self.g["id"]
        self.got = []
        self.pv.paramsCommitted.connect(lambda cid, g, v: self.got.append((cid, g, dict(v))))
        self.pv.movesCommitted.connect(lambda m: self.got.append(m))
        self.kids = self.inside()

    def inside(self):
        return [copy.deepcopy(edit.find(self.p, k)[1]["transform"]) for k in ("k0", "k1")]

    def box(self, cid=None):
        cid = cid or self.gid
        self.pv.set_scene(self.p, 0, cid, {cid})
        return self.pv.selected_box()

    def at(self, sx, sy, cid=None):
        """The canvas point of the handle at that side of the frame."""
        b = self.box(cid)
        return next(b.cmap(q) for x, y, q in unlift(b).handles() if (x, y) == (sx, sy))

    def ring(self, cid=None):
        b = self.box(cid)
        return b.cmap(unlift(b).pivot_pt())

    def turn_pt(self, cid=None):
        b = self.box(cid)
        return b.cmap(unlift(b).rot_handle(b.local_k(self.pv._k())))

    def apply(self):
        """The one edit the drag asked for, of the group itself."""
        self.assertEqual(len(self.got), 1, self.got)
        cid, group, vals = self.got.pop()
        self.assertEqual(group, "transform")
        for k, v in vals.items():
            edit.set_param(self.p, cid, group, k, v, 0)
        self.assertEqual(self.inside(), self.kids)                      # (nothing in it is changed)
        return vals


class Frame(Case):
    def test_the_handles_are_round_the_content(self):
        near(self, self.at(-1, -1), QPointF(404, 296), 0.01)
        near(self, self.at(1, 1), QPointF(796, 504), 0.01)
        near(self, self.at(0, -1), QPointF(600, 296), 0.01)
        near(self, self.ring(), QPointF(600, 400), 0.01)

    def test_the_frame_turns_with_it(self):
        for tf in ({"rotation": 30.0}, {"rotation": 30.0, "scale": 1.5, "scale_y": 0.5, "flip_h": True, "x": 0.1}):
            self.g["transform"].update(tf)
            b = self.box()
            xf = canvasgeo.group_xf(self.g, W, H, 0)
            want = [xf.map(QPointF(x, y)) for x, y in ((404, 296), (796, 296), (796, 504), (404, 504))]
            for q in b.outline():
                self.assertLess(min(math.dist(q.toTuple(), r.toTuple()) for r in want), 0.05)
            for sx, sy, q in b.handles()[:4]:
                self.assertLess(min(math.dist(q.toTuple(), r.toTuple()) for r in want), 0.05)

    def test_a_clip_has_its_own_as_ever(self):
        c = edit.find(self.p, "k2")[1]
        c["transform"].update(rotation=20.0, pivot_x=0.05, flip_h=True)
        b = self.box("k2")
        self.assertEqual([q.toTuple() for q in b.outline()], [q.toTuple() for q in b.corners()])
        self.assertEqual({q.toTuple() for _x, _y, q in b.handles()[:4]}, {q.toTuple() for q in b.corners()})

    def test_a_group_of_sounds_in_it_does_not_stretch_it(self):
        p = self.p
        p["tracks"].append({"id": "ta", "kind": "audio", "name": "a", "clips": [
            {"id": "a", "type": "audio", "name": "a", "start_us": 0, "duration_us": 1_000_000, "source_start_us": 0,
             "media": {"path": "a.mp3", "duration_us": 1_000_000}, "volume": 1.0}]})
        self.p = p = project.link(p)
        outer = edit.make_group(p, p, [self.gid, edit.make_group(p, p, ["a"])["id"]])
        near(self, self.at(1, 1, outer["id"]), QPointF(796, 504), 0.01)

    def test_nothing_to_hold_where_it_shows_nothing(self):
        for k in ("k0", "k1"):
            edit.find(self.p, k)[1]["start_us"] = 500_000
        b = self.box()
        self.assertTrue(getattr(b, "empty", None))
        mouse(self.pv, "press", QPointF(960, 540))
        self.assertNotIn((self.pv.drag or {}).get("kind"), ("scale", "rotate", "pivot", "anchor"))
        self.pv.drag = None
        self.pv.grab()                                                   # (drawn without a complaint)


class ScaleAndTurn(Case):
    def test_a_corner_with_the_opposite_one_staying(self):
        a, b = self.at(-1, -1), self.at(1, 1)
        drag(self.pv, b, a + (b - a) * 1.5)
        vals = self.apply()
        self.assertAlmostEqual(vals["scale"], 1.5, 2)
        near(self, self.at(-1, -1), a, 0.3)
        near(self, self.at(1, 1), a + (b - a) * 1.5, 1.0)

    def test_turned_flipped_and_its_pivot_anywhere(self):
        for tf in ({"rotation": 25.0}, {"rotation": 200.0, "flip_h": True, "scale": 0.7}, {"rotation": -40.0, "pivot_x": 0.3, "x": 0.1}):
            with self.subTest(tf):
                self.g["transform"].update({"rotation": 0.0, "scale": 1.0, "flip_h": False, "x": 0.0, "y": 0.0}, **tf)
                a, b = self.at(-1, 1), self.at(1, -1)
                drag(self.pv, b, a + (b - a) * 1.4)
                self.apply()
                near(self, self.at(-1, 1), a, 0.5)
                near(self, self.at(1, -1), a + (b - a) * 1.4, 1.5)

    def test_an_edge_when_the_two_are_not_tied(self):
        self.g["transform"].update(scale_y=1.0, scale_link=False)
        left, right = self.at(-1, 0), self.at(1, 0)
        drag(self.pv, right, right + QPointF(196, 0))
        vals = self.apply()
        self.assertAlmostEqual(vals["scale"], 1.5, 2)
        self.assertAlmostEqual(vals["scale_y"], 1.0, 3)
        near(self, self.at(-1, 0), left, 0.3)

    def test_alt_keeps_the_pivot(self):
        for pv in (None, 0.2):
            with self.subTest(pv):
                if pv is not None:
                    self.g["transform"].update(scale=1.0, scale_y=1.0, pivot_x=pv)
                ring, b = self.ring(), self.at(1, 1)
                self.pv.set_scene(self.p, 0, self.gid, {self.gid})
                drag(self.pv, b, ring + (b - ring) * 1.3, Qt.AltModifier | Qt.ControlModifier)
                vals = self.apply()
                self.assertEqual(set(vals), {"scale", "scale_y"})
                near(self, self.ring(), ring, 0.1)
                self.assertAlmostEqual(vals["scale"], 1.3, 2)

    def pivot_near(self, x, y, off):
        """The pivot off px inside the corner (or edge middle) x, y of the frame."""
        self.g["transform"].update(scale=1.0, x=0.0, y=0.0)
        self.g["transform"].pop("scale_y", None)
        s = self.box().spot(x, y)
        self.g["transform"].update(pivot_x=(s.x() - x * off) / 960, pivot_y=-(s.y() - y * off) / 540)

    def scaled(self, a, d, mods):
        self.box()
        mouse(self.pv, "press", a, mods & Qt.AltModifier)
        self.assertEqual(self.pv.drag["kind"], "scale")
        for i in (0.5, 1.0):
            mouse(self.pv, "move", a + d * i, mods)
        mouse(self.pv, "release", a + d, mods)
        return self.got.pop()[2]

    def test_alt_at_a_handle_the_pivot_is_on(self):
        """There is nothing to measure the scale by from there: the other side stays, as without Alt."""
        for tied in (True, False):
            for side in ((1, 1), (-1, 1), (1, 0), (0, -1)):
                for off in (0, 0.6, 1.0, 3, 10):
                    with self.subTest((tied, side, off)):
                        self.pivot_near(*side, off)
                        self.g["transform"].update({} if tied else {"scale_y": 1.0, "scale_link": False})
                        a, d = self.at(*side), QPointF(30, 16)
                        alt, plain = (self.scaled(a, d, m | Qt.ControlModifier) for m in (Qt.AltModifier, Qt.NoModifier))
                        self.assertEqual(alt, plain)
                        self.assertTrue(0.8 < alt["scale"] < 1.2 and 0.8 < alt["scale_y"] < 1.2, alt)
                        self.g["transform"].pop("scale_link", None)

    def test_alt_with_the_pivot_on_the_edge_beside_the_corner(self):
        """Not tied, the way there is nothing to measure by is left alone."""
        self.pivot_near(1, 0, 3)
        self.g["transform"].update(scale_y=1.0, scale_link=False)
        vals = self.scaled(self.at(1, 1), QPointF(30, 52), Qt.AltModifier | Qt.ControlModifier)
        self.assertEqual((vals["scale"], vals["scale_y"]), (1.0, 1.5))

    def test_alt_on_a_tiny_group_is_still_about_its_pivot(self):
        self.g["transform"].update(scale=0.02)
        ring, b = self.ring(), self.at(1, 1)
        self.scaled(b, (b - ring) * 4, Qt.AltModifier | Qt.ControlModifier)
        vals = self.scaled(b, (b - ring) * 4, Qt.AltModifier | Qt.ControlModifier)
        self.assertEqual(vals, {"scale": 0.1, "scale_y": 0.1})

    def test_an_edge_by_the_pivot_does_not_snap_far(self):
        """Alt, the corner across from the pivot dragged by a little: the edge the pivot is on is 8 px from a line, and to get there it
        would have to be many times as big."""
        edit.find(self.p, "k2")[1]["transform"].update(x=(796 + 96 + 8 - 960) / 960, y=0.0)
        for off in (0.6, 3, 12, 30):
            with self.subTest(off):
                self.pivot_near(1, 1, off)
                vals = self.scaled(self.at(-1, -1), QPointF(-15, -8), Qt.AltModifier)
                self.assertTrue(1.0 < vals["scale"] < 1.1, vals)

    def test_the_edge_dragged_snaps_to_another_clip(self):
        edit.find(self.p, "k2")[1]["transform"].update(x=(1300 - 960) / 960, y=0.8)       # (its left edge: 1204)
        b = self.at(1, 1)
        drag(self.pv, b, QPointF(1200, 296 + 796 * 208 / 392), Qt.NoModifier)
        self.apply()
        self.assertAlmostEqual(self.at(1, 1).x(), 1204, delta=0.3)

    def test_the_round_handle_turns_it_about_its_pivot(self):
        c, h = self.ring(), self.turn_pt()
        r = math.dist(c.toTuple(), h.toTuple())
        drag(self.pv, h, c + QPointF(r, 0))
        self.assertEqual(self.apply(), {"rotation": 90.0})
        near(self, self.ring(), c, 0.1)
        l, rt, t, b = self.box().extents()
        near(self, QPointF((l + rt) / 2, (t + b) / 2), c, 0.1)

    def test_in_a_group_that_is_turned_and_scaled(self):
        outer = edit.make_group(self.p, self.p, [self.gid, "k2"])
        outer["transform"].update(rotation=30.0, scale=0.8, scale_y=1.2, scale_link=False)
        before = copy.deepcopy(outer["transform"])
        a, b = self.at(-1, -1), self.at(1, 1)
        drag(self.pv, b, a + (b - a) * 1.5)
        self.assertAlmostEqual(self.apply()["scale"], 1.5, 2)
        near(self, self.at(-1, -1), a, 0.5)
        c, h = self.ring(), self.turn_pt()
        drag(self.pv, h, c + QPointF(150, 0))
        self.assertEqual(set(self.apply()), {"rotation"})
        near(self, self.ring(), c, 0.1)
        self.assertEqual(outer["transform"], before)

    def test_r_and_s(self):
        self.box()
        self.assertTrue(self.pv._can_grab("rotate") and self.pv._can_grab("gscale") and self.pv._can_grab("scale"))

    def test_inside_the_frame_it_is_moved(self):
        self.box()
        drag(self.pv, QPointF(600, 400), QPointF(700, 450))               # (the ring is right there: it takes Ctrl to hold it)
        self.assertEqual(set(self.apply()), {"x", "y"})


class Pivot(Case):
    def ctrl_drag(self, a, b, mods=FREE):
        mouse(self.pv, "press", a, mods)
        for i in (0.5, 1.0):
            mouse(self.pv, "move", a + (b - a) * i, mods)
        mouse(self.pv, "release", b, mods)

    def test_the_picture_stays_and_the_ring_goes(self):
        for tf in ({}, {"rotation": 30.0, "scale": 1.5}, {"rotation": 120.0, "flip_v": True, "x": -0.1}):
            with self.subTest(tf):
                self.g["transform"].update(tf)
                was, ring = self.box().extents(), self.ring()
                self.ctrl_drag(ring, ring + QPointF(70, 130), FREE | Qt.ShiftModifier)
                vals = self.apply()
                self.assertEqual(set(vals), {"pivot_x", "pivot_y", "x", "y"})
                near(self, self.ring(), ring + QPointF(70, 130), 0.3)
                for a, b in zip(self.box().extents(), was):
                    self.assertAlmostEqual(a, b, delta=0.1)
                self.g["transform"].update(pivot_x=(600 - 960) / 960, pivot_y=(540 - 400) / 540, x=0.0, y=0.0, rotation=0.0)

    def test_off_the_middle_a_plain_drag_takes_it(self):
        self.g["transform"].update(pivot_x=0.0, pivot_y=0.0)
        near(self, self.ring(), QPointF(960, 540), 0.01)
        drag(self.pv, QPointF(960, 540), QPointF(797, 503), Qt.NoModifier)       # (it settles on the corner of the frame)
        self.apply()
        near(self, self.ring(), QPointF(796, 504), 0.05)

    def moved_from_the_middle(self, t=0):
        """The group is taken hold of in the middle of its frame at t, without Ctrl, and dragged by (80, 40): it goes along."""
        self.pv.set_scene(self.p, t, self.gid, {self.gid})
        l, r, top, bot = self.pv.selected_box().extents()
        a = QPointF((l + r) / 2, (top + bot) / 2)
        mouse(self.pv, "press", a)
        self.assertEqual(self.pv.drag["kind"], "move", (t, a))
        for i in (0.5, 1.0):
            mouse(self.pv, "move", a + QPointF(80, 40) * i, FREE)
        mouse(self.pv, "release", a + QPointF(80, 40), FREE)
        self.assertEqual(self.got.pop()[2].keys(), {"x", "y"})
        self.assertEqual(self.got, [])

    def test_a_plain_drag_from_the_middle_moves_it_whatever_was_changed_in_it(self):
        self.moved_from_the_middle()
        k1 = edit.find(self.p, "k1")[1]["transform"]
        x = k1["x"]
        for px in (1, 2, 5, 20):
            k1["x"] = x + px / 960
            self.moved_from_the_middle()
        k1["x"] = {"keys": [[0, x, 0, 0, 0, 0], [1_000_000, x + 0.3, 0, 0, 0, 0]]}
        for f in range(4):
            self.moved_from_the_middle(round(f * 1_000_000 / 30))

    def test_a_plain_drag_from_the_middle_moves_a_group_made_before(self):
        """Its pivot is the middle of the canvas, what is in it is nearly there."""
        for k, x in (("k0", 863), ("k1", 1063)):
            edit.find(self.p, k)[1]["transform"].update(x=(x - 960) / 960, y=0.0)
        self.g["transform"].update(pivot_x=0.0, pivot_y=0.0)
        for tf in ({}, {"rotation": 30.0, "scale": 1.5, "flip_h": True}):
            self.g["transform"].update(tf)
            self.moved_from_the_middle()

    def test_the_ring_on_the_frame_leaves_its_handles_free(self):
        for x, y, kind in ((796, 504, "scale"), (600, 296, "scale"), (798, 506, "scale"), (830, 504, "pivot")):
            self.g["transform"].update(pivot_x=(x - 960) / 960, pivot_y=(540 - y) / 540)
            self.box()
            mouse(self.pv, "press", QPointF(x, y))
            self.assertEqual(self.pv.drag["kind"], kind, (x, y))
            mouse(self.pv, "release", QPointF(x, y))
            mouse(self.pv, "press", QPointF(x, y), FREE)
            self.assertEqual(self.pv.drag["kind"], "pivot", (x, y))
            mouse(self.pv, "release", QPointF(x, y), FREE)

    def test_a_clip_is_as_it_was(self):
        c = edit.find(self.p, "k2")[1]
        for x, mods, kind in ((0.0, Qt.NoModifier, "move"), (0.0, FREE, "pivot"), (0.001, Qt.NoModifier, "pivot"), (0.03, Qt.NoModifier, "pivot")):
            c["transform"]["pivot_x"] = x
            mouse(self.pv, "press", self.ring("k2"), mods)
            self.assertEqual(self.pv.drag["kind"], kind, (x, mods))
            self.pv.drag = None

    def test_a_ctrl_click_there_picks_the_clip_under_it(self):
        edit.find(self.p, "k1")[1]["transform"].update(x=(600 - 960) / 960, y=(540 - 400) / 540)
        self.g["transform"].update(pivot_x=(600 - 960) / 960, pivot_y=(540 - 380) / 540)
        edit.find(self.p, "k0")[1]["transform"].update(x=(600 - 960) / 960, y=(540 - 360) / 540)
        self.box()
        click(self.pv, QPointF(600, 380), FREE)
        self.assertIn(self.pv.selected_id, ("k0", "k1"))
        self.assertEqual(self.got, [])

    def test_the_anchor_only_once_it_was_moved(self):
        self.box()
        b = self.pv.selected_box()
        self.assertFalse(self.pv._grabs_anchor(b, QPointF(960, 540), self.pv._k(), Qt.AltModifier))
        self.g["transform"].update(anchor_x=0.1, x=0.1)
        b = self.box()
        self.assertTrue(self.pv._grabs_anchor(b, b.anchor_pt(), self.pv._k(), Qt.NoModifier))


if __name__ == "__main__":
    unittest.main()
