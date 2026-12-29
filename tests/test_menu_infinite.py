"""A number worked out from the picture can come out infinite (指數 of a big one) or not be a number (infinite - infinite). Linked into a menu it
is the last choice, the first (minus infinite) or the menu's default, as any number past the ends is - the clip does not go."""
import json
import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, fx, glrender, nodegraph as ng, project, render  # noqa: E402
from test_compound_mask import HAVE_GL  # noqa: E402
from test_even_numbers import build  # noqa: E402
from test_svg_out import H, W, shape  # noqa: E402

APP = QApplication.instance() or QApplication([])
OWN = '// @filter own\n// @param m menu B "A|B|C" "m"\nvec4 effect(vec2 uv) { return vec4(vec3(0.2 + 0.3 * float(m)), 1.0); }\n'
CASES = (("inf", 2), ("minus", 0), ("nan", 1))            # (the node the menu is fed by, the place of the choice it is)
NUMBERS = {"big": "nodes/math", "inf": "nodes/math", "minus": "nodes/math", "nan": "nodes/math"}
LINKS = [("input", "big", "src"), ("big", "inf", "src"), ("inf", "minus", "src"), ("inf", "nan", "src"), ("inf", "nan", "b")]
SETTINGS = {"big__op": "相加", "big__value": 1000.0, "inf__op": "指數", "minus__op": "相乘", "minus__value": -1.0, "nan__op": "相減"}


class MenuInfinite(unittest.TestCase):
    def test_the_choice_of_a_number(self):
        p = fx.Param("m", "menu", "B", 0, 2, None, ["A", "B", "C"])
        for v, want in ((math.inf, 2), (-math.inf, 0), (math.nan, 1), (1e30, 2), (-1e30, 0), (-0.4, 0), (0.4, 0), (0.6, 1), (1.6, 2), (2.4, 2), (7, 2), (True, 1)):
            with self.subTest(v=v):
                got = fx.menu_index(p, v)
                self.assertEqual((got, type(got)), (want, int))

    def shown(self, graph, values, more=None):
        """The picture of a clip with that node effect in every renderer, and no renderer has anything to say. more(project, clip, effect):
        what is still to be done to the graph."""
        p = project.new(W, H, 30)
        c = shape(p, w=300, h=200)
        e = edit.add_effect(p, c["id"], fx.GRAPH)
        e["graph"] = graph
        e["params"].update(values)
        if more:
            more(p, c, e)
        view = project.link(json.loads(project.dumps(project.link(p))))
        out = []
        for make in (render.Renderer, glrender.GLRenderer) if HAVE_GL else (render.Renderer,):
            r = make()
            try:
                out.append(render.image_to_array(r.render(view, 0, W, H, alpha=True)).copy())
                self.assertEqual(r.errors, [], make.__name__)
            finally:
                r.close()
        return out

    def test_a_menu_of_a_filter(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            path = os.path.join(tmp, "own.glsl")
            with open(path, "w", encoding="utf-8") as f:
                f.write(OWN)
            for name, place in CASES:
                with self.subTest(fed_by=name):
                    g, values, _ids = build({**NUMBERS, "own": path}, LINKS + [(name, "own", ng.PARAM + "m"), ("own", "output", "src")], **SETTINGS)
                    for pic in self.shown(g, values):
                        px = pic[H // 2, W // 2].astype(int)
                        self.assertEqual(px[3], 255)
                        self.assertLessEqual(abs(px[:3] - (0.2 + 0.3 * place) * 255).max(), 1)

    def test_a_menu_of_a_node_that_is_drawn(self):
        """A gradient's 樣式 (its fields are read once, another way): the picture is the one of that choice picked by hand."""
        for name, _place in CASES:
            def gradient(linked):
                def more(p, c, e):
                    s = edit.add_graph_node(p, c["id"], e["id"], {"type": ng.SOURCE, "kind": "shape", "asset": {"key": "gradient.0"}})
                    q = next(q for q in ng.node_def(e["graph"]["nodes"][s]).params if q.name == "gtype")
                    self.assertNotEqual(q.items[-1], q.default)
                    ng.connect(e["graph"], s, ids["output"], "src")
                    if linked:
                        ng.connect(e["graph"], ids[name], s, ng.PARAM + "gtype")
                    else:
                        e["params"][ng.param_key(s, "gtype")] = {"inf": q.items[-1], "minus": q.items[0], "nan": q.default}[name]
                return more
            g, values, ids = build(NUMBERS, LINKS, **SETTINGS)
            pics = [self.shown(json.loads(json.dumps(g)), values, gradient(linked)) for linked in (True, False)]
            with self.subTest(fed_by=name):
                for a, b in zip(*pics):
                    self.assertTrue(b.any())
                    self.assertTrue((a == b).all())


if __name__ == "__main__":
    unittest.main()
