"""Nodes that show what their settings use, as Blender's (the user's asks, 2026-12-18): 隨機值 has an output for each 資料型態;
分離／合併色彩 and 座標轉換 call their sockets by the mode (@label); 混合's A and B have a box of the 資料型態 (several boxes for
one input: @input name "label" p1 p2 p3); words convert into a tick, a vector, a colour."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import fx, nodegraph as ng, render  # noqa: E402
from kiasecut.nodegraph import kinds as K, validate, values  # noqa: E402

APP = QApplication.instance() or QApplication([])
N = "builtin:nodes/"


def graph(*refs):
    e = fx.new_effect(fx.GRAPH, "e1")
    ids = [ng.add_node(e["graph"], {"type": "filter", "ref": N + r}) for r in refs]
    e["params"].update({k: v for k, v in ng.default_params(e["graph"]).items() if k not in e["params"]})
    return e, ids


def at(e):
    return values.Values(render.Renderer(), e, ng.flatten(e["graph"]), 0, (1920, 1080), 30.0)


class Words(unittest.TestCase):
    def test_into_a_tick_a_vector_a_colour(self):
        c = K.convert
        self.assertEqual([c(w, K.STRING, K.BOOL) for w in ("是", "true", "1", "否", "off", "0", "", "字")], [True, True, True, False, False, False, False, True])
        self.assertEqual(c("1, 2, 3", K.STRING, K.VEC3), [1.0, 2.0, 3.0])
        self.assertEqual(c("4 5", K.STRING, K.VEC2), [4.0, 5.0])
        self.assertEqual(c("7", K.STRING, K.VEC3), [7.0, 0.0, 0.0])
        self.assertEqual(c("#ff0000", K.STRING, K.COLOR), [1.0, 0.0, 0.0, 1.0])
        self.assertEqual(c("#0f08", K.STRING, K.COLOR)[:3], [0.0, 1.0, 0.0])
        self.assertEqual(c("255, 0, 0", K.STRING, K.COLOR), [1.0, 0.0, 0.0, 1.0])
        self.assertEqual(c("0.5", K.STRING, K.COLOR), [0.5, 0.5, 0.5, 1.0])
        self.assertEqual(c("255", K.STRING, K.COLOR), [1.0, 1.0, 1.0, 1.0])            # (a grey, not #255)

    def test_a_string_node_into_a_vector_is_no_red_link(self):
        e = fx.new_effect(fx.GRAPH, "e1")
        g = e["graph"]
        s = ng.add_node(g, {"type": ng.STRING, "value": "1, 2, 3"})
        vm = ng.add_node(g, {"type": "filter", "ref": N + "vector_math"})
        e["params"].update({k: v for k, v in ng.default_params(g).items() if k not in e["params"]})
        ng.connect(g, s, vm, "b")
        self.assertEqual(validate.errors(g), [])
        self.assertEqual(at(e).out(vm, "vector"), (K.VEC3, [1.0, 2.0, 3.0]))


class RandomOutputs(unittest.TestCase):
    def test_an_output_for_each_type(self):
        d = fx.get(N + "random_value")
        for kind, out in ng.RANDOM_OUTS.items():
            self.assertEqual([o for o, _l in d.outputs if fx.shown(d, o, {"data_type": kind})], [out])
        e, (r,) = graph("random_value")
        e["params"][ng.param_key(r, "data_type")] = "向量"
        self.assertEqual(at(e).out(r, "vector")[0], K.VEC3)

    def test_an_old_link_goes_to_the_output_of_its_type(self):
        e, (r, m) = graph("random_value", "vector_math")
        e["params"][ng.param_key(r, "data_type")] = "向量"
        e["graph"]["links"].append({"from": r, "to": m, "socket": "src"})          # (before: one unnamed output)
        ng.migrate(e["graph"], e["params"])
        self.assertEqual(e["graph"]["links"][-1]["out"], "vector")
        e2, (r2, m2) = graph("random_value", "math")
        e2["graph"]["links"].append({"from": r2, "to": m2, "socket": "src"})
        ng.migrate(e2["graph"])
        self.assertNotIn("out", e2["graph"]["links"][-1])                             # (a number: the unnamed output, as before)


class Labels(unittest.TestCase):
    def test_by_the_mode(self):
        sc, cb, co, mx = (fx.get(N + n) for n in ("separate_color", "combine", "coords", "mix"))
        self.assertEqual([fx.label_of(sc, o, "?", {"mode": "HSV"}) for o in ("c1", "c2", "c3")], ["色相", "飽和度", "明度"])
        self.assertEqual([fx.label_of(cb, i, "?", {"mode": "YUV"}) for i in ("src", "g", "b")], ["Y", "U", "V"])
        self.assertEqual(fx.label_of(co, "first", "?", {"way": "極座標→直角"}), "X")
        self.assertFalse(fx.shown(co, "second", {"way": "方向→角度"}))
        self.assertEqual(fx.label_of(mx, "", "圖像", {"data_type": "浮點"}), "數值")
        self.assertEqual(fx.label_of(mx, "", "圖像", {"data_type": "顏色"}), "圖像")

    def test_a_bad_label_line_is_said(self):
        d = fx.parse('// @filter x\n// @param m menu A "A|B" "m"\n// @label src m "oops"\nvec4 effect(vec2 uv) { return src(uv); }', "x")
        self.assertIn("@label", d.error)


class MixBoxes(unittest.TestCase):
    def test_the_box_of_the_data_type(self):
        d = fx.get(N + "mix")
        self.assertIsNone(d.error)
        self.assertEqual([fx.pair_of(d, "src", {"data_type": t}) for t in ("顏色", "浮點", "向量")], ["a_c", "a_f", "a_v"])
        self.assertEqual(fx.pair_of(d, "b", {"data_type": "浮點"}), "b_f")

    def test_unlinked_a_and_b_use_their_boxes(self):
        e, (m,) = graph("mix")
        p = lambda k, v: e["params"].__setitem__(ng.param_key(m, k), v)
        p("data_type", "浮點"), p("a_f", 2.0), p("b_f", 4.0), p("fac", 0.5)
        self.assertEqual(at(e).out(m), (K.FLOAT, 3.0))
        p("data_type", "向量"), p("a_v", [0.0, 0.0, 0.0]), p("b_v", [2.0, 4.0, 6.0])
        self.assertEqual(at(e).out(m), (K.VEC3, [1.0, 2.0, 3.0]))

    def test_a_number_linked_into_a_feeds_every_box(self):
        e, (v, m) = graph("value", "mix")
        e["params"][ng.param_key(v, "value")] = 8.0
        e["params"][ng.param_key(m, "data_type")] = "浮點"
        e["params"][ng.param_key(m, "fac")] = 0.5
        ng.connect(e["graph"], v, m, "src")
        self.assertEqual(validate.errors(e["graph"]), [])
        self.assertEqual(at(e).out(m), (K.FLOAT, 4.0))        # (8 half way to B's box, 0)


if __name__ == "__main__":
    unittest.main()
