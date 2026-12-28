"""預覽 on a 曲線 constant shows its value halfway - in both renderers, on every driver. A shader that reads only a part of a curve or of a
gradient's stops may be given a shorter array than it declares (Mesa keeps 65 of the 128 numbers here): the whole clip went, "invalid uniform size"."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, fx, glrender, nodegraph as ng, project, render  # noqa: E402
from test_compound_mask import HAVE_GL  # noqa: E402
from test_svg_out import H, W, shape  # noqa: E402

APP = QApplication.instance() or QApplication([])
CURVE = [0.0, 0.9, 0.1, 1.0]                             # (a cubic-bezier: far from a straight line's 0.5 halfway)


def halfway(v):
    s = fx.curve_samples(v)
    return (s[63] + s[64]) / 2


class CurveViewed(unittest.TestCase):
    def test_the_viewer_on_a_curve_constant(self):
        p = project.new(W, H, 30)
        c = shape(p, w=300, h=200)
        e = edit.add_effect(p, c["id"], fx.GRAPH)
        g = e["graph"] = ng.new_graph()
        curve, view = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:nodes/curve"}), ng.add_node(g, {"type": ng.VIEWER})
        ng.connect(g, curve, view, "src")
        e["params"].update(ng.default_params(g))
        for value in ([0.0, 0.0, 1.0, 1.0], CURVE):
            e["params"][ng.param_key(curve, "curve")] = value
            shown = project.link(p)
            shown["editing"] = True
            for make in (render.Renderer, glrender.GLRenderer) if HAVE_GL else (render.Renderer,):
                with self.subTest(renderer=make.__name__, value=value):
                    r = make()
                    try:
                        px = render.image_to_array(r.render(shown, 0, W, H, alpha=True))[H // 2, W // 2].astype(int)
                        self.assertEqual(r.errors, [])
                    finally:
                        r.close()
                    self.assertEqual(px[3], 255)
                    self.assertLessEqual(abs(px[:3] - halfway(value) * 255).max(), 2)

    def test_a_filter_that_reads_a_part_of_its_curve_or_gradient(self):
        """(a user's own: the first or a middle number of the arrays, a different one after it, and all of them)"""
        try:
            eng = fx.Engine()
        except fx.FilterError as exc:
            raise unittest.SkipTest(str(exc))
        stops = [[0.0, [0.2, 0.4, 0.6, 1.0]], [0.5, [0.8, 0.1, 0.3, 1.0]], [1.0, [0.0, 1.0, 0.0, 1.0]]]
        samples = fx.curve_samples(CURVE)
        for code, want in (("k[0]", [samples[0]] * 3), ("k[40]", [samples[40]] * 3), ("curve_ease(k, 1.0)", [samples[127]] * 3),
                           ("g_c[0].rgb", stops[0][1][:3]), ("g_c[1].rgb", stops[1][1][:3]), ("g_p[1]", [0.5] * 3), ("g_c[31].rgb", stops[2][1][:3]),
                           ("gradient_eval(g_p, g_c, g_n, 0.5, 2, 0, 0).rgb", stops[1][1][:3])):
            with self.subTest(code=code), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                path = os.path.join(tmp, "own.glsl")
                with open(path, "w", encoding="utf-8") as f:
                    f.write('// @filter own\n// @param k curve 0,0,1,1 "k"\n// @param g gradient 0:#000000,1:#ffffff "g"\n'
                            f"vec4 effect(vec2 uv) {{ return vec4(vec3({code}), 1.0); }}\n")
                d = fx.get(path)
                self.assertFalse(d.error)
                values = {"k": fx.uniform_value(d.params[0], CURVE, 0), "g": fx.uniform_value(d.params[1], stops, 0)}
                got = eng.run(d, values, np.zeros((4, 4, 4), np.uint8))[2, 2].astype(int)
                self.assertLessEqual(abs(got[:3] - np.array(want) * 255).max(), 1)


if __name__ == "__main__":
    unittest.main()
