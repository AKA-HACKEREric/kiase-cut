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
        ng.connect(g, vec, n, "ul")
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
        self.assertEqual([h["param"] for h in hs], ["p_ul", "p_ur", "p_ll", "p_lr"])
        self.assertEqual(hs[0]["local"], ((0.2 - 0.5) * 200.0, (0.5 - 0.9) * 100.0))       # (Y up: the upper left is above the middle)
        moved = gizmos.dragged(hs[3], (50.0, 40.0), 200.0, 100.0, {})
        self.assertEqual(moved, {"p_lr": [0.75, 0.1]})
        g = ng.new_graph()
        n = ng.add_node(g, {"type": ng.FILTER, "ref": REF})
        vec = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:nodes/vector"})
        ng.connect(g, vec, n, "ur")
        eff = {"id": "e", "graph": g, "params": ng.default_params(g)}
        own = gizmos.node_effect(eff, n)
        self.assertEqual([h["param"] for h in gizmos.handles(own, 0.0, 200.0, 100.0)], ["p_ul", "p_ll", "p_lr"])


if __name__ == "__main__":
    unittest.main()
