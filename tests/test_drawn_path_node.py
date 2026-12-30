"""The 路徑 node: what the pen and the pencil draw on the preview goes into it while it is selected, and it draws and hands that on."""
import copy
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401
import numpy as np  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402

import test_bake_vector as B  # noqa: E402
from test_pen_tool import mouse  # noqa: E402
from test_slices import HAVE_GL, pixels  # noqa: E402
from kiasecut import edit, fx, glrender, nodegraph as ng, project, render  # noqa: E402

W, H = 480, 270
LINE = [{"nodes": [[0.25, 0.5, 0, 0, 0, 0], [0.75, 0.5, 0, 0, 0, 0]], "closed": False}]


def with_node(p, cid):
    """A node effect on clip cid whose 路徑 node goes straight to the output: (effect id, node id)."""
    eid = edit.add_effect(p, cid, fx.GRAPH)["id"]
    nid = edit.add_graph_node(p, cid, eid, {"type": ng.SOURCE, "kind": "shape", "asset": {"key": ng.DRAWN}})
    g = edit.graph_of(p, cid, eid)
    edit.connect_graph(p, cid, eid, nid, next(n for n, d in g["nodes"].items() if d["type"] == ng.OUTPUT), "src")
    return eid, nid


def picture(size=(W, H), color=0xFF204060):
    path = os.path.join(tempfile.mkdtemp(), "a.png")
    im = QImage(*size, QImage.Format_ARGB32)
    im.fill(color)
    im.save(path)
    return path


def scene(tf=None):
    p = project.new(W, H, 30)
    p["tracks"].append({"id": "t", "kind": "video", "name": "V", "clips": [
        {"id": "a", "type": "image", "name": "a", "start_us": 0, "duration_us": 4_000_000, "source_start_us": 0,
         "media": {"path": picture(), "width": W, "height": H},
         "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0, **(tf or {})}}]})
    return p


class DrawnTests(unittest.TestCase):
    def shots(self, p):
        for cls in (render.Renderer,) + ((glrender.GLRenderer,) if HAVE_GL else ()):
            r = cls()
            yield cls.__name__, r, pixels(r.render(p, 0, W, H)).astype(int)

    def lit(self, a):
        ys, xs = np.nonzero(a[..., :3].min(axis=2) > 128)
        return (xs.min(), ys.min(), xs.max(), ys.max()) if len(xs) else None

    def test_empty_draws_nothing(self):
        p = scene()
        with_node(p, "a")
        for name, r, a in self.shots(p):
            with self.subTest(name):
                self.assertIsNone(self.lit(a))
                self.assertEqual(r.errors, [])

    def test_the_line_is_where_it_was_drawn(self):
        p = scene()
        eid, nid = with_node(p, "a")
        edit.set_param(p, "a", f"fxsrc:{eid}:{nid}", "paths", LINE)
        for name, r, a in self.shots(p):
            with self.subTest(name):
                x0, y0, x1, y1 = self.lit(a)
                self.assertEqual(r.errors, [])
                self.assertAlmostEqual((y0 + y1) / 2, H / 2 - 0.5, delta=1)
                self.assertAlmostEqual(y1 - y0 + 1, 8, delta=1)
                self.assertAlmostEqual(x0, W * 0.25 - 4, delta=1.5)           # (a round end: half the line's width further)
                self.assertAlmostEqual(x1, W * 0.75 + 4, delta=1.5)
                q = copy.deepcopy(LINE)
                q[0]["nodes"][0][1] = q[0]["nodes"][1][1] = 0.8               # (the same renderer, the line moved)
                p2 = copy.deepcopy(p)
                edit.set_param(p2, "a", f"fxsrc:{eid}:{nid}", "paths", q)
                y0, y1 = (self.lit(pixels(r.render(p2, 0, W, H)).astype(int))[i] for i in (1, 3))
                self.assertAlmostEqual((y0 + y1) / 2, H * 0.8 - 0.5, delta=1)

    def test_very_many_points(self):
        import math
        p = scene()
        eid, nid = with_node(p, "a")
        many = [{"nodes": [[0.1 + 0.8 * i / 12000, 0.5 + 0.3 * math.sin(i / 300), 0, 0, 0, 0] for i in range(12000)], "closed": False},
                {"nodes": [], "closed": False}]
        edit.set_param(p, "a", f"fxsrc:{eid}:{nid}", "paths", many)
        for name, r, a in self.shots(p):
            with self.subTest(name):
                x0, y0, x1, y1 = self.lit(a)
                self.assertAlmostEqual(x0, W * 0.1 - 4, delta=2)
                self.assertAlmostEqual(y0, H * 0.2 - 4, delta=2)
                self.assertAlmostEqual(y1, H * 0.8 + 4, delta=2)
                with mock.patch.object(render.vector, "render", side_effect=AssertionError("drawn again")):
                    r.render(p, 100_000, W, H)
                self.assertEqual(r.errors, [])

    def test_through_a_path_node_it_is_the_same(self):
        """Its picture and its outline agree, moved and turned too."""
        bent = [{"nodes": [[0.3, 0.3, 0, 0, 0.2, 0.0], [0.6, 0.7, 0.0, -0.3, 0, 0], [0.2, 0.6, 0, 0, 0, 0]], "closed": False}]
        for place in ({}, {"cx": 0.2, "cy": -0.1, "rotation": 30.0}, {"w": 0.5, "h": 0.8, "anchor_x": 0.5, "rotation": -20.0}):
            p = scene()
            eid, nid = with_node(p, "a")
            for k, v in dict(place, paths=bent).items():
                edit.set_param(p, "a", f"fxsrc:{eid}:{nid}", k, v)
            direct = {n: a for n, _r, a in self.shots(p)}
            g = edit.graph_of(p, "a", eid)
            add = edit.add_graph_node(p, "a", eid, {"type": ng.SOURCE, "kind": "vector", "op": "add"})
            edit.connect_graph(p, "a", eid, nid, add, "v1")
            edit.connect_graph(p, "a", eid, add, next(n for n, d in g["nodes"].items() if d["type"] == ng.OUTPUT), "src")
            for name, _r, a in self.shots(p):
                with self.subTest(name, place=place):
                    self.assertIsNotNone(self.lit(a))
                    self.assertLess((np.abs(a - direct[name]).max(axis=2) > 90).mean(), 0.002)

    def test_it_is_a_line_for_the_pieces(self):
        g = {"nodes": {"a": {"type": ng.SOURCE, "kind": "shape", "asset": {"key": ng.DRAWN, "family": "path"}},
                       "b": {"type": ng.SOURCE, "kind": "vector", "op": "carry"}}, "links": []}
        g["links"].append({"from": "a", "to": "b", "socket": ng.vecop_sockets(g["nodes"]["b"])[1]})
        self.assertEqual(ng.carried_by(g), {})


class DrawingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from kiasecut.ui.main_window import MainWindow
        cls.win = MainWindow()
        cls.win.relink = lambda p: True
        cls.win.resize(1500, 950)
        cls.win.show()

    @classmethod
    def tearDownClass(cls):
        cls.win.dirty = False
        cls.win.close()

    def setUp(self):
        self.addCleanup(self.win.preview.pencil_end)
        self.addCleanup(lambda: self.win.preview.pen is None or self.win.preview.pen_end())

    def window(self, tf=None):
        win, self.pv = self.win, self.win.preview
        win.dirty = False
        p = scene(tf)
        self.eid, self.nid = with_node(p, "a")
        win.set_project(project.link(p))
        B.run_for(0.4)
        win.timeline.select(self.clip())
        win.open_node_editor(self.eid)
        B.run_for(0.3)
        win.on_node_selected(self.eid, self.nid)
        B.run_for(0.1)
        return win

    def clip(self):
        return next(c for c in project.walk_clips(self.win.container()["tracks"]) if c["id"] == "a")

    def parts(self):
        return self.clip()["effects"][0]["sources"][self.nid]["paths"]

    def clips(self):
        return len(list(project.walk_clips(self.win.container()["tracks"])))

    def stroke(self, a, b, n=20):
        at = lambda i: (a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)      # noqa: E731
        mouse(self.pv, "press", at(0))
        for i in range(1, n + 1):
            mouse(self.pv, "move", at(i))
        mouse(self.pv, "release", at(n))
        B.run_for(0.05)

    def click(self, pt):
        mouse(self.pv, "press", pt)
        mouse(self.pv, "release", pt)

    def test_pencil_strokes_all_go_into_the_node(self):
        win = self.window()
        self.assertTrue(self.pv.pencil_begin())
        self.stroke((100, 100), (300, 100))
        self.stroke((100, 200), (300, 220))
        self.assertEqual((len(self.parts()), self.clips()), (2, 1))
        first = self.parts()[0]["nodes"]
        self.assertAlmostEqual(first[0][0], 100 / W, delta=0.01)
        self.assertAlmostEqual(first[-1][1], 100 / H, delta=0.01)
        self.assertIsNotNone(self.pv.pencil)                                 # (the tool stays for the next stroke)
        win.do_undo()
        B.run_for(0.05)
        self.assertEqual(len(self.parts()), 1)

    def test_the_pen_draws_and_goes_on_drawing(self):
        self.window()
        self.assertTrue(self.pv.pen_begin())
        for pt in ((100, 100), (200, 60), (300, 100)):
            self.click(pt)
        self.pv._pen_finish()
        for pt in ((100, 200), (300, 200)):
            self.click(pt)
        self.pv._pen_finish()
        self.assertEqual([len(s["nodes"]) for s in self.parts()], [3, 2])
        self.assertEqual(self.clips(), 1)
        self.pv.pen_end()
        self.assertTrue(self.pv.pen_begin())                                 # (again: what it holds can be changed)
        self.assertEqual([len(s["nodes"]) for s in self.pv.pen["paths"]], [3, 2])
        mouse(self.pv, "press", (200, 60))
        mouse(self.pv, "move", (200, 30))
        mouse(self.pv, "release", (200, 30))
        self.assertAlmostEqual(self.parts()[0]["nodes"][1][1], 30 / H, delta=0.02)
        self.pv.pen["sel"] = {(p, n) for p, s in enumerate(self.pv.pen["paths"]) for n in range(len(s["nodes"]))}
        self.pv._pen_delete_selected()
        self.assertEqual(self.parts(), [])

    def test_a_moved_and_turned_clip(self):
        self.window({"scale": 0.5, "rotation": 90.0, "x": 0.2})
        self.assertTrue(self.pv.pencil_begin())
        self.stroke((200, 100), (330, 160))
        box = self.pv.selected_box()
        got = self.pv._parts_on_canvas(box, self.pv.mask_of(box.clip))[0]["nodes"]
        for n, want in ((got[0], (200, 100)), (got[-1], (330, 160))):
            self.assertAlmostEqual(n[0], want[0], delta=2)
            self.assertAlmostEqual(n[1], want[1], delta=2)

    def test_another_node_picked_keeps_what_was_being_drawn(self):
        win = self.window()
        self.pv.pen_begin()
        self.click((100, 100))
        self.click((300, 100))
        win.on_node_selected(self.eid, "")
        B.run_for(0.05)
        self.assertIsNone(self.pv.pen)
        self.assertEqual([len(s["nodes"]) for s in self.parts()], [2])
        self.assertTrue(self.pv.pencil_begin())                              # (no 路徑 node selected: a clip, as ever)
        self.stroke((100, 100), (300, 100))
        self.assertEqual(self.clips(), 2)

    def draw(self, *pts):
        for pt in pts:
            self.click(pt)

    def test_the_node_deleted_under_the_tools(self):
        win = self.window()
        self.pv.pen_begin()
        self.draw((100, 100), (300, 100))
        win.apply("x", lambda lvl: edit.remove_graph_node(lvl, "a", self.eid, self.nid))
        B.run_for(0.1)
        self.assertIsNone(self.pv.pen)
        self.click((200, 200))
        win.on_node_selected(self.eid, "")
        self.window()
        self.pv.pencil_begin()
        win.apply("x", lambda lvl: edit.remove_effect(lvl, "a", self.eid))
        B.run_for(0.1)
        self.assertIsNone(self.pv.pencil)

    def test_the_node_deleted_while_a_point_is_dragged(self):
        win = self.window()
        self.pv.pen_begin()
        self.draw((100, 100), (300, 100))
        self.pv._pen_finish()
        mouse(self.pv, "press", (300, 100))
        mouse(self.pv, "move", (300, 150))
        self.pv._pen_live_now()
        with mock.patch.object(self.pv, "pen_end", side_effect=self.pv.pen_end) as ended:
            win.apply("x", lambda lvl: edit.remove_graph_node(lvl, "a", self.eid, self.nid))
            B.run_for(0.1)
        self.assertLessEqual(ended.call_count, 1)
        self.assertIsNone(self.pv.pen)

    def test_the_lines_are_painted_once(self):
        from kiasecut.ui import pentool
        self.window()
        self.pv.pencil_begin()
        self.stroke((100, 100), (300, 100))
        self.pv.pencil_end()
        B.run_for(0.3)
        self.pv.grab()
        before = self.pv.grab().toImage()
        with mock.patch.object(pentool, "painter_path", side_effect=pentool.painter_path) as made:
            self.assertEqual(self.pv.grab().toImage(), before)
        self.assertEqual(made.call_count, 0)

    def test_the_playhead_moves_in_the_middle_of_a_part(self):
        win = self.window()
        win.apply("x", lambda lvl: edit.set_keys(lvl, "a", f"fxsrc:{self.eid}:{self.nid}", "cx", [[0, 0.0, 0, 0, 0, 0], [2_000_000, 0.5, 0, 0, 0, 0]]))
        self.pv.pen_begin()
        self.draw((100, 100), (200, 100))
        win.seek(60)
        B.run_for(0.3)
        moved = self.pv.pen["paths"][-1]["nodes"][0][0]
        self.assertAlmostEqual(moved, 100 + 0.25 * W, delta=2)
        self.draw((400, 100))
        self.pv._pen_finish()
        got = [n[0] * W for n in self.parts()[0]["nodes"]]
        for a, b in zip(got, (100, 200, 400 - 0.25 * W)):
            self.assertAlmostEqual(a, b, delta=2)

    def test_a_point_put_back_after_the_playhead_moved(self):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeyEvent
        win = self.window()
        win.apply("x", lambda lvl: edit.set_keys(lvl, "a", f"fxsrc:{self.eid}:{self.nid}", "cx", [[0, 0.0, 0, 0, 0, 0], [2_000_000, 0.5, 0, 0, 0, 0]]))
        self.pv.pen_begin()
        self.draw((100, 100), (200, 100), (300, 100))
        self.pv._pen_back()
        win.seek(60)
        B.run_for(0.3)
        self.pv._pen_forward()
        self.assertAlmostEqual(self.pv.pen["paths"][-1]["nodes"][2][0], 300 + 0.25 * W, delta=2)

    def test_the_lines_kept_go_with_the_node(self):
        win = self.window()
        self.pv.pencil_begin()
        self.stroke((100, 100), (300, 100))
        self.pv.grab()
        self.assertIsNotNone(self.pv._drawn_kept)
        win.on_node_selected(self.eid, "")
        self.assertIsNone(self.pv._drawn_kept)

    def test_the_pencil_ends_with_its_node(self):
        win = self.window()
        self.pv.pencil_begin()
        win.on_node_selected(self.eid, "")
        self.assertIsNone(self.pv.pencil)
        self.assertEqual(self.clips(), 1)

    def test_an_undo_while_a_part_is_drawn(self):
        win = self.window()
        self.pv.pen_begin()
        for y in (60, 120):
            self.draw((100, y), (300, y))
            self.pv._pen_finish()
        self.draw((100, 200))
        win.do_undo()
        B.run_for(0.05)
        self.assertEqual(len(self.parts()), 1)
        self.draw((300, 200))
        self.pv._pen_finish()
        self.assertEqual([round(s["nodes"][0][1] * H) for s in self.parts()], [60, 200])

    def test_with_a_number_linked_into_its_place(self):
        win = self.window()

        def fn(lvl):
            n = edit.add_graph_node(lvl, "a", self.eid, {"type": ng.FILTER, "ref": "builtin:nodes/value"})
            key = next(k for k in edit.find(lvl, "a")[1]["effects"][0]["params"] if k.startswith(n + "."))
            edit.set_param(lvl, "a", "fx:" + self.eid, key, 0.3)
            edit.connect_graph(lvl, "a", self.eid, n, self.nid, ng.PARAM + "cx")
        win.apply("x", fn)
        B.run_for(0.1)
        self.assertTrue(self.pv.pencil_begin())
        self.stroke((100, 100), (300, 100))
        self.assertAlmostEqual(self.parts()[0]["nodes"][0][0], (100 - 0.3 * W / 2) / W, delta=0.01)
        p = copy.deepcopy(self.win.container())
        a = pixels(render.Renderer().render(dict(self.win.proj, tracks=p["tracks"]), 0, W, H)).astype(int)
        xs = np.nonzero(a[..., :3].min(axis=2) > 128)[1]
        self.assertAlmostEqual(xs.min(), 96, delta=3)
        self.assertAlmostEqual(xs.max(), 304, delta=3)

    def test_the_drawing_keys(self):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeyEvent
        self.window()
        self.pv.grab()                                                       # (its words and lines are painted)
        for key, mods, tool in ((Qt.Key_P, Qt.NoModifier, "pen"), (Qt.Key_P, Qt.ShiftModifier, "pencil")):
            with mock.patch.object(self.pv, "underMouse", lambda: True), mock.patch.object(self.pv, "_typing", lambda: False):
                act = self.pv._view_key(QKeyEvent(QEvent.KeyPress, key, mods))
            act()
            self.assertIsNotNone(getattr(self.pv, tool))
            self.pv.grab()
            getattr(self.pv, tool + "_end")()


if __name__ == "__main__":
    unittest.main()
