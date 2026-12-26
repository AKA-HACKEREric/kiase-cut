"""群組的中心點 in the windows: Ctrl+G and 加入自動排版 give a new group its pivot in the same undo step, the inspector's
中心點移到內容中央 (groups only) is one step too, and the right-click menu ticks 中心點跟隨最下層物件."""
import copy
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QHelpEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QToolTip  # noqa: E402

from kiasecut import canvasgeo, edit, layoutrun, project  # noqa: E402
from tests import test_layoutrun_window as laid  # noqa: E402
from tests.test_layoutrun import H, W, shape  # noqa: E402
from tests.test_layoutrun_window import wait  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_group_handles import mouse_at as mouse  # noqa: E402


class PivotTests(unittest.TestCase):
    setUpClass, tearDownClass = (classmethod(getattr(laid.WindowTests, n).__func__) for n in ("setUpClass", "tearDownClass"))
    plain, pick, clip = laid.SectionTests.plain, laid.SectionTests.pick, laid.SectionTests.clip

    def corner(self):
        return self.plain(lambda p: shape(p, 200, 100, x=-0.8, y=0.7), lambda p: shape(p, 100, 100, x=-0.5, y=0.5))

    def box(self, gid):
        return [round(v, 2) for v in canvasgeo.layer_box(self.clip(gid), W, H, 0, 30.0).extents()]

    def pivot(self, gid):
        tf = self.clip(gid)["transform"]
        return tf.get("pivot_x", 0.0) * W / 2 + W / 2, H / 2 - tf.get("pivot_y", 0.0) * H / 2

    def middle(self, gid):
        l, r, t, b = self.box(gid)
        return (l + r) / 2, (t + b) / 2

    def at_middle(self, gid):
        for a, b in zip(self.pivot(gid), self.middle(gid)):
            self.assertAlmostEqual(a, b, delta=0.02)

    def ids(self):
        return [c["id"] for tr in self.win.container()["tracks"] for c in tr["clips"]]

    def test_ctrl_g_is_one_step(self):
        ids = self.corner()
        n = len(self.win.history.undo_stack)
        self.win.make_group(ids)
        gid = edit.layer_parent(self.win.container(), ids[0])
        self.at_middle(gid)
        self.assertEqual(len(self.win.history.undo_stack), n + 1)
        self.win.do_undo()
        self.assertEqual(self.ids(), ids)
        self.win.do_redo()
        self.at_middle(edit.layer_parent(self.win.container(), ids[0]))

    def test_the_button_is_one_step_and_the_picture_stays(self):
        ids = self.corner()
        self.win.make_group(ids)
        gid = edit.layer_parent(self.win.container(), ids[0])
        self.win.apply("x", lambda lvl: edit.find(lvl, gid)[1]["transform"].update(pivot_x=0.0, pivot_y=0.0, rotation=30.0, scale=1.5))
        self.pick(gid)
        was, tf = self.box(gid), copy.deepcopy(self.clip(gid)["transform"])
        n = len(self.win.history.undo_stack)
        self.win.inspector.widgets["pivot_middle"].click()
        self.assertEqual(len(self.win.history.undo_stack), n + 1)
        now = self.clip(gid)["transform"]
        self.assertNotEqual((now["pivot_x"], now["x"]), (tf["pivot_x"], tf["x"]))
        for a, b in zip(self.box(gid), was):
            self.assertAlmostEqual(a, b, delta=0.02)
        self.win.do_undo()
        self.assertEqual(self.clip(gid)["transform"], tf)

    def test_refused_says_why_and_changes_nothing(self):
        ids = self.corner()
        self.win.make_group(ids)
        gid = edit.layer_parent(self.win.container(), ids[0])

        def fn(lvl):
            g = edit.find(lvl, gid)[1]
            g["transform"].update(pivot_x=0.0, rotation=30.0)
            g["expr"] = {"transform.x": "value + 1"}
        self.win.apply("x", fn)
        self.pick(gid)
        tf, n = copy.deepcopy(self.clip(gid)["transform"]), len(self.win.history.undo_stack)
        self.win.inspector.widgets["pivot_middle"].click()
        self.assertEqual((self.clip(gid)["transform"], len(self.win.history.undo_stack)), (tf, n))
        self.assertIn("表達式", self.win.statusBar().currentMessage())

    def test_the_button_says_when_the_other_frames_will_move(self):
        gid, _ = self.made(rotation=30.0)

        def says():
            b = self.win.inspector.widgets["pivot_middle"]
            QApplication.sendEvent(b, QHelpEvent(QEvent.ToolTip, QPoint(2, 2), b.mapToGlobal(QPoint(2, 2))))
            QToolTip.hideText()
            return b.toolTip()
        self.assertIn("播放頭這一格不會動", says())
        self.assertNotIn("其他時間", says())
        turn = {"keys": [[0, 0.0, 0, 0, 0, 0], [1_000_000, 90.0, 0, 0, 0, 0]]}
        self.win.apply("x", lambda lvl: edit.find(lvl, gid)[1]["transform"].update(rotation=turn))
        self.assertIn("其他時間的位置會改變", says())
        self.win.apply("x", lambda lvl: edit.find(lvl, gid)[1]["transform"].update(rotation=0.0))
        self.assertNotIn("其他時間", says())

    def test_only_a_group_has_the_button(self):
        ids = self.corner()
        self.pick(ids[0])
        self.assertNotIn("pivot_middle", self.win.inspector.widgets)
        self.win.make_group(ids)
        self.pick(edit.layer_parent(self.win.container(), ids[0]))
        self.assertIn("pivot_middle", self.win.inspector.widgets)

    def test_a_new_group_laid_out(self):
        ids = self.corner()
        n = len(self.win.history.undo_stack)
        g = self.win.layout_control.add(ids)
        self.assertEqual(len(self.win.history.undo_stack), n + 1)
        self.at_middle(g["id"])

    def test_a_group_there_keeps_its_own_when_it_is_laid_out(self):
        ids = self.corner()
        self.win.make_group(ids)
        gid = edit.layer_parent(self.win.container(), ids[0])
        self.win.apply("x", lambda lvl: edit.find(lvl, gid)[1]["transform"].update(pivot_x=0.25, pivot_y=0.0))
        self.win.layout_control.add([gid])
        self.assertEqual(self.clip(gid)["transform"]["pivot_x"], 0.25)

    # -- on the canvas -----------------------------------------------------------------------------------------------------
    def made(self, more=(), **tf):
        """A group of the two in the corner (and `more` clips beside it), its transform changed by tf, picked."""
        ids = self.plain(lambda p: shape(p, 200, 100, x=-0.8, y=0.7), lambda p: shape(p, 100, 100, x=-0.5, y=0.5), *more)
        self.win.make_group(ids[:2])
        gid = edit.layer_parent(self.win.container(), ids[0])
        self.win.apply("x", lambda lvl: edit.find(lvl, gid)[1]["transform"].update(tf))
        self.pick(gid)
        return gid, ids[2:]

    def seen(self, gid):
        """Group gid's outline in what the preview is given to show now (what is being dragged in it)."""
        view, t = self.win.preview_view(), self.win.playhead_us()
        with layoutrun.forcing(True):
            def find(g, xf):
                b = canvasgeo.layer_box(g, W, H, t, 30.0)
                if g["id"] == gid:
                    return [q for c in b.outline() for q in (xf.map(c) if xf is not None else c).toTuple()]
                return next((r for k in b.kids if getattr(k, "group", False) and (r := find(k.clip, canvasgeo.inner_xf(b, xf)))), None)
            return next(r for tr in view["tracks"] for c in tr["clips"] if project.is_group(c) and (r := find(c, None)))

    def drag_ring(self, gid, dx, dy, held=None):
        """The ring dragged by dx, dy canvas px; held() is asked while it is."""
        pv = self.win.preview
        b = pv.selected_box()
        self.assertEqual(b.clip["id"], gid)
        a = b.cmap(canvasgeo.unlift(b).pivot_pt())
        mods = Qt.ControlModifier | Qt.ShiftModifier
        mouse(pv, "press", a, mods)
        self.assertEqual(pv.drag["kind"], "pivot")
        for i in (0.4, 0.7, 1.0):
            mouse(pv, "move", a + QPointF(dx, dy) * i, mods)
        if held is not None:
            held()
        mouse(pv, "release", a + QPointF(dx, dy), mods)
        wait()
        return a + QPointF(dx, dy)

    def stays(self, gid, tol=0.1):
        was, n = self.seen(gid), len(self.win.history.undo_stack)
        before = copy.deepcopy(self.clip(gid)["transform"])

        def held():
            self.assertTrue(self.win.sync.holds.values)
            self.close_to(self.seen(gid), was, tol)
        to = self.drag_ring(gid, 90, 140, held)
        self.assertFalse(self.win.sync.holds.values)
        self.close_to(self.seen(gid), was, tol)
        b = self.win.preview.selected_box()
        self.close_to(b.cmap(canvasgeo.unlift(b).pivot_pt()).toTuple(), to.toTuple(), 0.5)
        self.assertEqual(len(self.win.history.undo_stack), n + 1)
        after = copy.deepcopy(self.clip(gid)["transform"])
        self.win.do_undo()
        self.assertEqual(self.clip(gid)["transform"], before)
        self.win.do_redo()
        return after

    def close_to(self, a, b, tol):
        self.assertLess(max(abs(x - y) for x, y in zip(a, b)), tol, f"{a} {b}")

    def test_the_ring_dragged_leaves_the_picture_where_it_is(self):
        gid, _ = self.made(rotation=30.0, scale=1.5)
        self.stays(gid)

    def test_the_ring_with_a_keyframed_position(self):
        gid, _ = self.made(rotation=30.0, x={"keys": [[0, 0.0, 0, 0, 0, 0], [2_000_000, 0.4, 0, 0, 0, 0]]})
        self.win.seek(round(self.win.fps * 0.5))
        wait()
        self.assertEqual(len(self.stays(gid)["x"]["keys"]), 2)                    # (moved as a whole: no key where the playhead is)

    def test_the_ring_of_a_group_bound_to_a_clip(self):
        gid, (up,) = self.made((lambda p: shape(p, 50, 50, x=0.2, rotation=40.0, scale=1.4),), rotation=20.0)
        self.win.apply("x", lambda lvl: edit.set_parent(lvl, gid, up, 0))
        self.pick(gid)
        self.stays(gid)

    def test_the_ring_of_a_layer_of_a_layout(self):
        gid, (other,) = self.made((lambda p: shape(p, 50, 50, x=0.2),), rotation=30.0, scale=1.5)
        self.win.layout_control.add([gid, other])
        self.pick(gid)
        self.assertTrue(self.stays(gid).get("lay_x"))

    def test_the_ring_that_cannot_be_moved(self):
        gid, _ = self.made(rotation=30.0)
        self.win.apply("x", lambda lvl: edit.find(lvl, gid)[1].update(expr={"transform.x": "value + 0"}))
        self.pick(gid)
        was, tf, n = self.seen(gid), copy.deepcopy(self.clip(gid)["transform"]), len(self.win.history.undo_stack)
        self.drag_ring(gid, 90, 140, lambda: self.close_to(self.seen(gid), was, 0.01))
        self.assertEqual((self.clip(gid)["transform"], len(self.win.history.undo_stack)), (tf, n))
        self.assertIn("表達式", self.win.statusBar().currentMessage())
        self.assertFalse(self.win.sync.holds.values)

    def test_a_corner_dragged_is_one_step_of_the_group_alone(self):
        gid, _ = self.made(rotation=20.0)
        kids = [copy.deepcopy(c["transform"]) for t in self.clip(gid)["tracks"] for c in t["clips"]]
        pv, n = self.win.preview, len(self.win.history.undo_stack)
        b = pv.selected_box()
        at = {(x, y): q for x, y, q in b.handles()}
        a, c = at[(-1, -1)], at[(1, 1)]
        mouse(pv, "press", c)
        for i in (1.2, 1.5):
            mouse(pv, "move", a + (c - a) * i, Qt.ControlModifier)
        mouse(pv, "release", a + (c - a) * 1.5, Qt.ControlModifier)
        wait()
        self.assertAlmostEqual(self.clip(gid)["transform"]["scale"], 1.5, 2)
        self.assertEqual([c["transform"] for t in self.clip(gid)["tracks"] for c in t["clips"]], kids)
        self.assertEqual(len(self.win.history.undo_stack), n + 1)
        at = {(x, y): q for x, y, q in pv.selected_box().handles()}
        self.close_to(at[(-1, -1)].toTuple(), a.toTuple(), 0.5)

    def test_a_group_in_a_layout_is_scaled_where_it_is(self):
        """As any layer of one: the layout goes by how big it counts, so the ones beside it stay."""
        gid, (other,) = self.made((lambda p: shape(p, 50, 50, x=0.2),))
        self.win.layout_control.add([gid, other])
        self.pick(gid)
        pv = self.win.preview
        beside = lambda: canvasgeo.Box(self.clip(other), W, H, 0).extents()     # noqa: E731
        lifted = pv.selected_box()
        ring = lambda: (lambda b: b.cmap(canvasgeo.unlift(b).pivot_pt()).toTuple())(pv.selected_box())     # noqa: E731
        was, there = beside(), ring()
        at = {(x, y): lifted.cmap(q) for x, y, q in canvasgeo.unlift(lifted).handles()}
        a, c = at[(-1, -1)], at[(1, 1)]
        mouse(pv, "press", c)
        for i in (1.2, 1.5):
            mouse(pv, "move", a + (c - a) * i, Qt.ControlModifier)
        mouse(pv, "release", a + (c - a) * 1.5, Qt.ControlModifier)
        wait()
        self.assertAlmostEqual(self.clip(gid)["transform"]["scale"], 1.5, 2)
        self.close_to(beside(), was, 0.01)
        self.close_to(ring(), there, 0.1)

    def menu(self, gid):
        """The words of the timeline's right-click menu of clip gid."""
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QMenu
        from kiasecut.ui import timeline
        tl, seen = self.win.timeline, []
        row = next(i for i, r in enumerate(tl.rows) if any(c["id"] == gid for c in r["clips"]))
        at = QPoint(int(tl.header_w + 12), int(tl.tops[row] + 8))

        class Quiet(QMenu):
            def exec(self, *_a):
                seen.extend(x.text() for x in self.actions())
        with mock.patch.object(timeline, "Menu", Quiet):
            tl._menu(at, QPoint(5, 5))
        return seen

    def test_the_menu_ticks_what_is_on(self):
        ids = self.corner()
        self.win.make_group(ids)
        gid = edit.layer_parent(self.win.container(), ids[0])
        self.assertIn("中心點跟隨最下層物件", self.menu(gid))
        self.win.toggle_group_anchor([gid])
        self.assertTrue(project.group_anchor(self.clip(gid)))
        self.assertIn("✓ 中心點跟隨最下層物件", self.menu(gid))
        self.win.toggle_group_anchor([gid])
        self.assertIn("中心點跟隨最下層物件", self.menu(gid))


if __name__ == "__main__":
    unittest.main()
