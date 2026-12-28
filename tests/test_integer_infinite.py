"""An infinite number, or one that is not a number, linked into a whole-number parameter: its largest, its smallest, or its default - the clip does
not go. So is one too big for the shader's 32 bits (10 to the 30th). Any other number stays as it is, past the parameter's range too."""
import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import test_menu_infinite as menus  # noqa: E402
from kiasecut import edit, fx, nodegraph as ng  # noqa: E402
from test_even_numbers import build  # noqa: E402
from test_svg_out import H, W  # noqa: E402

OWN = '// @filter own\n// @param n int 2 -3 7 "n"\nvec4 effect(vec2 uv) { return vec4(vec3(0.1 * float(n + 3)), 1.0); }\n'
HUGE = {"huge": "nodes/math", "minus_huge": "nodes/math"}          # (of constants: worked out on the CPU, where nothing is infinite)
HUGE_SET = {"huge__op": "次方", "huge__value_a": 10.0, "huge__value": 30.0, "minus_huge__op": "相乘", "minus_huge__value": -1.0}
WANTED = {"inf": 7, "minus": -3, "nan": 2, "huge": 7, "minus_huge": -3}


class IntegerInfinite(unittest.TestCase):
    shown = menus.MenuInfinite.shown

    def test_the_whole_number_the_shader_gets(self):
        p = fx.Param("n", "int", 2, -3, 7)
        for v, want in ((math.inf, 7), (-math.inf, -3), (math.nan, 2), (1e30, 7), (-1e30, -3), (1e10, 7), (2 ** 31, 7), (-2 ** 31 - 1, -3),
                        (2 ** 31 - 1, 2 ** 31 - 1), (-2 ** 31, -2 ** 31), (50, 50), (-50.0, -50), (2.4, 2), (2.5, 2), (3.5, 4), (-0.5, 0), (True, 1)):
            with self.subTest(v=v):
                got = fx.uniform_value(p, v, 0)
                self.assertEqual((got, type(got)), (want, int))

    def test_a_range_the_shader_cannot_hold(self):
        """A user's own filter whose parameter goes to `inf` or past 32 bits: as far as the shader's whole numbers go."""
        most, least = 2 ** 31 - 1, -2 ** 31
        for said, hi, lo in (("2 -inf inf", most, least), ("2 -1e10 1e10", most, least), ("2 0 inf", most, 0), ("2 -inf 9", 9, least), ("2 nan nan", most, least)):
            d = fx.parse(OWN.replace("2 -3 7", said), "test:own")
            self.assertFalse(d.error)
            for v, want in ((math.inf, hi), (-math.inf, lo), (math.nan, 2), (1e30, hi), (-1e30, lo), (50, 50)):
                with self.subTest(range=said, v=v):
                    got = fx.uniform_value(d.params[0], v, 0)
                    self.assertEqual((got, type(got)), (want, int))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            path = os.path.join(tmp, "own.glsl")
            with open(path, "w", encoding="utf-8") as f:
                f.write(OWN.replace("2 -3 7", "2 -inf inf").replace("0.1 * float(n + 3)", f"n == {most} ? 0.9 : n < {-most} ? 0.6 : 0.3"))
            for name, grey in (("inf", 0.9), ("minus", 0.6), ("nan", 0.3), ("huge", 0.9), ("minus_huge", 0.6)):
                with self.subTest(fed_by=name):
                    for pic in self.shown(*self.fed(path, name)):
                        self.assertLessEqual(abs(pic[H // 2, W // 2, :3].astype(int) - grey * 255).max(), 1)

    def fed(self, path, name):
        """(graph, values): the number `name` of menus.NUMBERS or HUGE into parameter n of the filter at path."""
        g, values, _ids = build({**menus.NUMBERS, **HUGE, "own": path}, menus.LINKS + [
            ("huge", "minus_huge", "src"), (name, "own", ng.PARAM + "n"), ("own", "output", "src")], **menus.SETTINGS, **HUGE_SET)
        return g, values

    def test_a_filter(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            path = os.path.join(tmp, "own.glsl")
            with open(path, "w", encoding="utf-8") as f:
                f.write(OWN)
            for name, n in WANTED.items():
                with self.subTest(fed_by=name):
                    for pic in self.shown(*self.fed(path, name)):
                        px = pic[H // 2, W // 2].astype(int)
                        self.assertEqual(px[3], 255)
                        self.assertLessEqual(abs(px[:3] - 0.1 * (n + 3) * 255).max(), 1)

    def as_by_hand(self, param, made):
        """made(add, link) puts path nodes in the graph and returns (the one whose `param` is fed, the last one): the pictures are those of
        the number typed in."""
        pics = {}
        for name in ("inf", "minus", "nan"):
            for linked in (True, False):
                g, values, ids = build(menus.NUMBERS, menus.LINKS, **menus.SETTINGS)

                def more(p, c, e):
                    def add(node):
                        return edit.add_graph_node(p, c["id"], e["id"], {"type": ng.SOURCE, **node})
                    fed, last = made(add, lambda a, b, sock: edit.connect_graph(p, c["id"], e["id"], a, b, sock), e)
                    ng.connect(e["graph"], last, ids["output"], "src")
                    q = next(q for q in ng.node_def(e["graph"]["nodes"][fed]).params if q.name == param)
                    if linked:
                        ng.connect(e["graph"], ids[name], fed, ng.PARAM + param)
                    else:
                        e["params"][ng.param_key(fed, param)] = {"inf": q.hi, "minus": q.lo, "nan": q.default}[name]
                pics[name, linked] = self.shown(g, values, more)
            with self.subTest(fed_by=name):
                for a, b in zip(pics[name, True], pics[name, False]):
                    self.assertTrue((a == b).all())
        for a, b in (("inf", "minus"), ("inf", "nan"), ("minus", "nan")):          # (three numbers that can be told apart)
            self.assertFalse((pics[a, False][0] == pics[b, False][0]).all(), (a, b))

    def test_a_path_node(self):
        def made(add, link, e):
            s, z = add({"kind": "shape", "asset": {"key": "shape.rect"}}), add({"kind": "vector", "op": "zigzag"})
            link(s, z, "v1")
            return z, z
        self.as_by_hand("ridges", made)

    def test_the_rounds_of_a_loop_of_outlines(self):
        def made(add, link, e):
            s, a, m = add({"kind": "shape", "asset": {"key": "shape.rect"}}), add({"kind": "vector", "op": "loop_in"}), add({"kind": "vector", "op": "move"})
            e["params"][ng.param_key(m, "offset")] = [1.0, 0.0]
            end = e["graph"]["nodes"][a]["pair"]
            link(s, a, "v1")
            link(a, m, "v1")
            link(m, end, "v1")
            return a, end
        self.as_by_hand("count", made)


if __name__ == "__main__":
    unittest.main()
