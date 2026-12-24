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

from kiasecut import canvasgeo, edit, project  # noqa: E402
from tests import test_layoutrun_window as laid  # noqa: E402
from tests.test_layoutrun import H, W, shape  # noqa: E402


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
