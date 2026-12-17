"""Vector inputs with their numbers on the input itself, as Blender's (向量數學 A / B / C, 向量旋轉, 分離 XYZ, 兩點, 曲線上的點,
限制, 向量曲線): no separate 「B 的向量」 row; the fields go while a link feeds the input; links an older graph made into the
field's own socket still feed it."""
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
PAIRS = {"vector_math": {"src": "vector_a", "b": "vector_b", "c": "vector_c"},
         "vector_rotate": {"src": "vec_vector", "center": "vec_center", "axis": "vec_axis", "angle": "angle", "rotation": "vec_rotation"},
         "separate_xyz": {"src": "vec_in"}, "two_points": {"src": "vector_a", "b": "vector_b"},
         "curve_point": {"src": "where", "a": "point_a", "b": "point_b", "c": "point_c", "d": "point_d"},
         "clamp": {"src": "value"}, "vector_curves": {"src": "vec_in"}}


class VectorFields(unittest.TestCase):
    def graph(self):
        e = fx.new_effect(fx.GRAPH, "e1")
        return e, e["graph"]

    def fill(self, e):
        e["params"].update({k: v for k, v in ng.default_params(e["graph"]).items() if k not in e["params"]})

    def at(self, e):
        return values.Values(render.Renderer(), e, ng.flatten(e["graph"]), 0, (1920, 1080), 30.0)

    def test_every_input_has_its_field(self):
        for name, pairs in PAIRS.items():
            d = fx.get(N + name)
            self.assertIsNone(d.error, name)
            self.assertEqual(d.input_param, pairs, name)

    def test_the_users_graph(self):
        e, g = self.graph()
        xyz, val, vm = (ng.add_node(g, {"type": "filter", "ref": N + n}) for n in ("combine_xyz", "value", "vector_math"))
        self.fill(e)
        e["params"].update({ng.param_key(xyz, "x"): 1920.0, ng.param_key(xyz, "y"): 1080.0, ng.param_key(val, "value"): 0.5,
                            ng.param_key(vm, "op"): "相乘"})
        ng.connect(g, xyz, vm, "src")
        ng.connect(g, val, vm, "b")
        self.assertEqual(validate.errors(g), [])
        self.assertEqual(self.at(e).out(vm, "vector"), (K.VEC3, [960.0, 540.0, 0.0]))

    def test_unlinked_inputs_use_their_fields(self):
        e, g = self.graph()
        vm = ng.add_node(g, {"type": "filter", "ref": N + "vector_math"})
        self.fill(e)
        e["params"].update({ng.param_key(vm, "vector_a"): [1.0, 2.0, 3.0], ng.param_key(vm, "vector_b"): [10.0, 20.0, 30.0]})
        self.assertEqual(self.at(e).out(vm, "vector"), (K.VEC3, [11.0, 22.0, 33.0]))

    def test_an_old_link_into_the_fields_socket_still_feeds_it(self):
        e, g = self.graph()
        vec, vm = (ng.add_node(g, {"type": "filter", "ref": N + n}) for n in ("vector", "vector_math"))
        self.fill(e)
        e["params"][ng.param_key(vec, "vector")] = [5.0, 5.0, 5.0]
        g["links"].append({"from": vec, "to": vm, "socket": "param:vector_b"})          # (as a graph saved before)
        self.assertEqual(validate.errors(g), [])
        self.assertEqual(self.at(e).out(vm, "vector"), (K.VEC3, [5.0, 5.0, 5.0]))

    def test_clamp_without_a_link(self):
        e, g = self.graph()
        c = ng.add_node(g, {"type": "filter", "ref": N + "clamp"})
        self.fill(e)
        e["params"][ng.param_key(c, "value")] = 3.0
        self.assertEqual(self.at(e).out(c), (K.FLOAT, 1.0))


    def test_map_range_without_a_link(self):
        e, g = self.graph()
        m = ng.add_node(g, {"type": "filter", "ref": N + "map_range"})
        self.fill(e)
        e["params"].update({ng.param_key(m, "value"): 0.25, ng.param_key(m, "to_max"): 10.0})
        self.assertEqual(self.at(e).out(m), (K.FLOAT, 2.5))
        self.assertEqual(fx.get(N + "map_range").input_param, {"src": "value"})

    def test_random_vector_is_a_vector(self):
        e, g = self.graph()
        r = ng.add_node(g, {"type": "filter", "ref": N + "random_value"})
        self.fill(e)
        e["params"][ng.param_key(r, "data_type")] = "向量"
        kind, vec = self.at(e).out(r)
        self.assertEqual(kind, K.VEC3)
        self.assertEqual(len(set(vec)), 3)                               # (each axis its own, as on the GPU)
        e["params"][ng.param_key(r, "data_type")] = "布林"
        self.assertEqual(self.at(e).out(r)[0], K.BOOL)
        e["params"][ng.param_key(r, "data_type")] = "整數"
        self.assertEqual(self.at(e).out(r)[0], K.INT)

    def test_rows_that_do_nothing_are_hidden(self):
        mix = fx.get(N + "mix")
        self.assertFalse(fx.shown(mix, "blend", {"data_type": "浮點"}))
        self.assertTrue(fx.shown(mix, "blend", {"data_type": "顏色"}))
        de = fx.get(N + "dilate_erode")
        self.assertFalse(fx.shown(de, "falloff", {"kind": "步驟"}))
        self.assertTrue(fx.shown(de, "falloff", {"kind": "羽化"}))


if __name__ == "__main__":
    unittest.main()
