"""透視 (filters/nodes/corner_pin.glsl): pins the picture onto four corners and back (反向), in the node editor and the effect
library, with four handles on the preview that go while a link sets the corner."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import fx, gizmos, gpusync, nodegraph as ng, nodemenu  # noqa: E402

APP = QApplication.instance() or QApplication([])
REF = "builtin:nodes/corner_pin"
H, W = 90, 160
QUAD = {"p_ul": [0.2, 0.9], "p_ur": [0.9, 0.7], "p_ll": [0.1, 0.2], "p_lr": [0.7, 0.1]}


def picture():
    yy, xx = np.mgrid[0:H, 0:W]
    pic = np.zeros((H, W, 4), np.uint8)
    pic[..., 0], pic[..., 1], pic[..., 3] = xx * 255 // W, yy * 255 // H, 255
    return pic


class CornerPinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.eng = fx.Engine()
        except fx.FilterError:
            cls.eng = None

    def need_gl(self):
        if self.eng is None:
            self.skipTest("no OpenGL for filters")

    def values(self, **more):
        d = fx.get(REF)
        v = {p.name: fx.uniform_value(p, None, 0) for p in d.params}
        v.update(more)
        return d, v

    def test_it_is_in_the_node_menu_and_the_effect_library(self):
        self.assertIsNone(fx.get(REF).error)
        self.assertIn("nodes/corner_pin", nodemenu.TRANSFORM)
        self.assertIn(REF, fx.builtin_refs())

    def test_the_corners_as_they_come_change_nothing(self):
        self.need_gl()
        d, v = self.values()
        self.assertEqual(np.abs(self.eng.run(d, v, picture()).astype(int) - picture()).max(), 0)

    def test_the_picture_goes_onto_the_quad_and_back(self):
        self.need_gl()
        d, v = self.values(**QUAD)
        pinned = self.eng.run(d, v, picture())
        a = pinned[..., 3]
        cx = sum(p[0] for p in QUAD.values()) / 4
        cy = sum(p[1] for p in QUAD.values()) / 4
        self.assertEqual(a[int((1 - cy) * H), int(cx * W)], 255)
        self.assertEqual((a[0, :].max(), a[:, -1].max()), (0, 0))
        v["mode"] = 1
        back = self.eng.run(d, v, pinned)
        self.assertLess(np.abs(back[8:-8, 8:-8].astype(int) - picture()[8:-8, 8:-8]).mean(), 4.0)

    def evaluate(self, g, params, overscan=None):
        pool = ng.Pool(self.eng)
        with self.eng.ctx:
            src = self.eng.ctx.texture((W, H), 4, picture().tobytes())
            errors = []
            tex, owner = ng.evaluate(self.eng, g, params, src, W, H, pool.alloc, pool.free, errors=errors, overscan=overscan)
            self.assertEqual(errors, [])
            data = np.frombuffer(gpusync.read(tex), {"f4": np.float32, "f2": np.float16}[tex.dtype]).reshape(H, W, 4).astype(np.float32)
            if owner is not None:
                pool.free(owner)
        return data[..., 3]                                             # (its alpha; row 0 is the top)

    def test_one_picture_out(self):
        self.assertEqual(fx.get(REF).outputs, [])

    def test_a_vector_linked_into_a_corner(self):
        self.need_gl()
        g = ng.new_graph()
        n = ng.add_node(g, {"type": ng.FILTER, "ref": REF})
        vec = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:nodes/vector"})
        ng.connect(g, vec, n, ng.PARAM + "p_ul")
        ng.connect(g, "input", n, "src")
        ng.connect(g, n, "output", "src")
        params = ng.default_params(g)
        params[vec + ".vector"] = [0.5, 1.0, 0.0]                      # (the upper left corner half way along the top: the triangle at the top left is out)
        a = self.evaluate(g, params)
        self.assertEqual(float(a[2, W - 8]), 1.0)
        self.assertEqual(float(a[H - 3, W // 8]), 1.0)                  # (the bottom left: the edge goes from there to half way along the top)
        self.assertGreater(float(a[H // 2, W // 4 + 4]), 0.99)

    def test_what_the_picture_has_past_the_frame_comes_along(self):
        """A picture zoomed to twice its size has half of it past the frame (延伸範圍); pinned onto the middle half of the frame, that
        part fills the frame round it instead of being cut at the frame's edge."""
        self.need_gl()
        g = ng.new_graph()
        z = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:nodes/transform"})
        n = ng.add_node(g, {"type": ng.FILTER, "ref": REF})
        ng.connect(g, "input", z, "src")
        ng.connect(g, z, n, "src")
        ng.connect(g, n, "output", "src")
        params = ng.default_params(g)
        params.update({z + ".zoom": 2.0, n + ".p_ul": [0.25, 0.75], n + ".p_ur": [0.75, 0.75], n + ".p_ll": [0.25, 0.25], n + ".p_lr": [0.75, 0.25]})
        a = self.evaluate(g, params, "auto")
        self.assertGreater(float(a[H // 2, W // 2]), 0.99)
        self.assertGreater(float(a[H // 10, W // 10]), 0.99)            # (outside the quad: the picture's part past the frame)
        self.assertGreater(float(a[H - H // 10, W - W // 10]), 0.99)

    def test_four_handles_and_none_for_a_linked_corner(self):
        d, v = self.values()
        e = {"id": "e", "filter": REF, "params": dict(QUAD)}
        hs = gizmos.handles(e, 0.0, 200.0, 100.0)
        self.assertEqual([h["param"] for h in hs], ["p_ul", "p_ur", "p_ll", "p_lr", "position"])
        self.assertEqual(hs[0]["local"], ((0.2 - 0.5) * 200.0, (0.5 - 0.9) * 100.0))       # (Y up: the upper left is above the middle)
        moved = gizmos.dragged(hs[3], (50.0, 40.0), 200.0, 100.0, {})
        self.assertEqual(moved, {"p_lr": [0.75, 0.1]})
        g = ng.new_graph()
        n = ng.add_node(g, {"type": ng.FILTER, "ref": REF})
        vec = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:nodes/vector"})
        ng.connect(g, vec, n, ng.PARAM + "p_ur")
        eff = {"id": "e", "graph": g, "params": ng.default_params(g)}
        own = gizmos.node_effect(eff, n)
        self.assertEqual([h["param"] for h in gizmos.handles(own, 0.0, 200.0, 100.0)], ["p_ul", "p_ll", "p_lr"])      # (the 矢量 is 0,0,0: the plane folds over, no place handle)

    # 在平面上: the picture's place on the plane

    def test_a_place_on_a_flat_plane_is_a_move(self):
        """With the corners as they come the plane is the frame: 位置 moves the picture by that many px (Y up), as 變換 does."""
        self.need_gl()
        d, v = self.values(position=[20.0, 10.0])
        out = self.eng.run(d, v, picture()).astype(int)
        self.assertLessEqual(np.abs(out[20:60, 40:120] - picture()[30:70, 20:100]).max(), 2)
        self.assertEqual(out[H - 5, 5, 3], 0)                          # (the bottom left the picture left)

    def test_far_along_the_plane_is_small_and_never_cut(self):
        """A floor going away to a vanishing line above the frame: the picture moved far along it (much more than any 延伸範圍) is
        drawn small near the top, not cut away - only its own picture is read."""
        self.need_gl()
        floor = {"p_ll": [-1.0, 0.0], "p_lr": [2.0, 0.0], "p_ul": [0.4, 0.8], "p_ur": [0.6, 0.8]}
        d, v = self.values(**floor)
        near = self.eng.run(d, v, picture())[..., 3]
        v["position"] = [0.0, 1000.0]                                  # (ten frames up the floor)
        far = self.eng.run(d, v, picture())[..., 3]
        rows = np.nonzero(far.max(axis=1))[0]
        self.assertGreater(len(rows), 0)
        self.assertLess(np.count_nonzero(far), np.count_nonzero(near) // 10)
        self.assertLess(rows.max(), H * 0.25)                          # (high up, near the vanishing line at 0.8 + a bit)
        v["mode"] = 1
        self.assertEqual(np.abs(self.eng.run(d, v, picture()).astype(int)
                                - self.eng.run(d, dict(v, position=[0.0, 0.0]), picture())).max(), 0)    # (反向 has no place on the plane)

    def test_the_place_handle_rides_on_the_plane(self):
        e = {"id": "e", "filter": REF, "params": dict(QUAD, position=[30.0, -12.0])}
        h = next(h for h in gizmos.handles(e, 0.0, 200.0, 100.0) if h["param"] == "position")
        self.assertEqual(gizmos.dragged(h, h["local"], 200.0, 100.0, {}), {"position": [30.0, -12.0]})
        e["params"]["position"] = [0.0, 0.0]
        h = next(h for h in gizmos.handles(e, 0.0, 200.0, 100.0) if h["param"] == "position")
        m = gizmos.square_to_quad(QUAD["p_ll"], QUAD["p_lr"], QUAD["p_ur"], QUAD["p_ul"]) @ np.array([0.5, 0.5, 1.0])
        self.assertAlmostEqual(h["local"][0], (m[0] / m[2] - 0.5) * 200.0)
        self.assertAlmostEqual(h["local"][1], (0.5 - m[1] / m[2]) * 100.0)
        e["params"]["mode"] = "反向（拉平）"
        self.assertNotIn("position", [h["param"] for h in gizmos.handles(e, 0.0, 200.0, 100.0)])

    def test_the_place_handle_reads_corners_from_a_vector_node(self):
        g = ng.new_graph()
        n = ng.add_node(g, {"type": ng.FILTER, "ref": REF})
        vec = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:nodes/vector"})
        other = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:nodes/value"})
        ng.connect(g, vec, n, ng.PARAM + "p_ll")
        params = ng.default_params(g)
        params[vec + ".vector"] = [0.3, 0.2, 0.0]
        own = gizmos.node_effect({"id": "e", "graph": g, "params": params}, n)
        h = next(h for h in gizmos.handles(own, 0.0, 200.0, 100.0) if h["param"] == "position")
        m = gizmos.square_to_quad([0.3, 0.2], [1, 0], [1, 1], [0, 1]) @ np.array([0.5, 0.5, 1.0])
        self.assertAlmostEqual(h["local"][0], (m[0] / m[2] - 0.5) * 200.0)
        ng.connect(g, other, n, ng.PARAM + "p_ur")                                  # (a corner from something else: the plane is not known here)
        own = gizmos.node_effect({"id": "e", "graph": g, "params": ng.default_params(g)}, n)
        self.assertNotIn("position", [h["param"] for h in gizmos.handles(own, 0.0, 200.0, 100.0)])


    # a source node's frame on the plane (編輯位置 of a text through 透視)

    def test_pin_warp_is_where_the_shader_puts_a_point(self):
        self.need_gl()
        d = fx.get(REF)
        for (px, py), pos, ang, z in (((0, 0), [0, 0], 0, 1), ((30, -15), [20, 10], 30, 1.5), ((-50, 25), [-30, -5], -45, 0.7)):
            yy, xx = np.mgrid[0:H, 0:W]
            pic = np.zeros((H, W, 4), np.uint8)
            pic[(abs(xx - (W / 2 + px)) < 2) & (abs(yy - (H / 2 + py)) < 2)] = 255
            _, v = self.values(**QUAD, position=[float(pos[0]), float(pos[1])], angle=float(ang), zoom=float(z))
            a = self.eng.run(d, v, pic)[..., 3].astype(float)
            ys, xs = np.nonzero(a)
            w = a[ys, xs]
            got = ((xs * w).sum() / w.sum() + 0.5 - W / 2, (ys * w).sum() / w.sum() + 0.5 - H / 2)
            m = gizmos.pin_warp({"params": dict(QUAD, position=pos, angle=ang, zoom=z)}, d, 0.0, W, H) @ np.array([px, py, 1.0])
            self.assertAlmostEqual(got[0], m[0] / m[2], delta=0.6)
            self.assertAlmostEqual(got[1], m[1] / m[2], delta=0.6)

    def graph_with_text(self):
        g = ng.new_graph()
        g["links"] = [l for l in g["links"] if l["to"] != "output"]
        txt = ng.add_node(g, {"type": "source", "kind": "text"})
        pin = ng.add_node(g, {"type": ng.FILTER, "ref": REF})
        over = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:nodes/alpha_over"})
        ng.connect(g, txt, pin, "src")
        ng.connect(g, "input", over, "src")
        ng.connect(g, pin, over, "b")
        ng.connect(g, over, "output", "src")
        params = ng.default_params(g)
        params.update({pin + "." + k: v for k, v in QUAD.items()})
        return {"id": "e", "graph": g, "params": params}, txt, pin, over

    def test_a_source_through_one_pin_is_on_its_plane(self):
        e, txt, pin, _over = self.graph_with_text()
        w = gizmos.source_warp(e, txt, 0.0, 200.0, 100.0)
        own = gizmos.node_effect(e, pin)
        self.assertTrue(np.allclose(w, gizmos.pin_warp(own, fx.def_of(own), 0.0, 200.0, 100.0)))
        self.assertIsNone(gizmos.source_warp(e, "input", 0.0, 200.0, 100.0))           # (the input goes round the pin: flat)

    def test_no_plane_when_the_way_is_not_known(self):
        e, txt, pin, over = self.graph_with_text()
        e["params"][pin + ".mode"] = "反向（拉平）"
        self.assertIsNone(gizmos.source_warp(e, txt, 0.0, 200.0, 100.0))
        e, txt, pin, over = self.graph_with_text()
        rot = ng.add_node(e["graph"], {"type": ng.FILTER, "ref": "builtin:nodes/rotate"})
        e["params"].update(ng.default_params(e["graph"]))
        ng.connect(e["graph"], txt, rot, "src")                  # (a second way out of the text, turned: which of the two?)
        ng.connect(e["graph"], rot, over, "src")
        self.assertIsNone(gizmos.source_warp(e, txt, 0.0, 200.0, 100.0))


if __name__ == "__main__":
    unittest.main()
