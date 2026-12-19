"""The one evaluator of values (nodegraph/values.py): what a node gives on the CPU as (kind, value), effect parameters and 繞線 as
ordinary values, and the conversion table at a socket of another kind."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import nodegraph as ng, render  # noqa: E402
from kiasecut.nodegraph import kinds as K, values  # noqa: E402

APP = QApplication.instance() or QApplication([])
N = "builtin:nodes/"


class ValuesTest(unittest.TestCase):
    def setUp(self):
        self.g = ng.new_graph(path=True)
        self.e = {"id": "e1", "graph": self.g, "params": {}, "sources": {}}
        self.r = render.Renderer()

    def add(self, name=None, **node):
        nid = ng.add_node(self.g, {"type": ng.FILTER, "ref": N + name} if name else node)
        self.e["params"].update({k: v for k, v in ng.default_params(self.g).items() if k not in self.e["params"]})
        return nid

    def set(self, nid, name, v):
        self.e["params"][ng.param_key(nid, name)] = v

    def link(self, src, dst, socket, out=None):
        self.g["links"] = [l for l in self.g["links"] if (l["to"], l["socket"]) != (dst, socket)]
        self.g["links"].append({"from": src, "to": dst, "socket": socket, **({"out": out} if out else {})})

    def expose(self, kind, value, items=()):
        name = f"p{len(ng.exposed(self.g)) + 1}"
        self.g.setdefault("exposed", []).append({"name": name, "label": name, "type": kind, "default": value, "lo": -1000, "hi": 1000,
                                                 "items": list(items)})
        self.e["params"][ng.expose_key(name)] = value
        return name

    def vals(self, t=0):
        return values.Values(self.r, self.e, ng.flatten(self.g), t, (1920, 1080), 30.0)

    # -- what the nodes give, with their kinds -------------------------------------------------------------------------------
    def test_constants_say_their_kind(self):
        v, i, b, c, vec = self.add("value"), self.add("integer"), self.add("boolean"), self.add("rgb"), self.add("vector")
        self.set(v, "value", 2.5), self.set(i, "value", 7), self.set(b, "value", True)
        self.set(c, "color", [1.0, 0.5, 0.0, 1.0]), self.set(vec, "vector", [1.0, 2.0, 3.0])
        x = self.vals()
        self.assertEqual(x.out(v), (K.FLOAT, 2.5))
        self.assertEqual(x.out(i), (K.INT, 7))
        self.assertEqual(x.out(b), (K.BOOL, True))
        self.assertEqual(x.out(c), (K.COLOR, [1.0, 0.5, 0.0, 1.0]))
        self.assertEqual(x.out(vec), (K.VEC3, [1.0, 2.0, 3.0]))

    def test_a_string_node_gives_a_string(self):
        s = self.add(type=ng.STRING, value="你好")
        self.assertEqual(self.vals().out(s), (K.STRING, "你好"))

    def test_a_picture_is_not_known_here(self):
        blur = ng.add_node(self.g, {"type": ng.FILTER, "ref": "builtin:blur"})
        m = self.add("math")
        self.link(blur, m, "src")
        x = self.vals()
        self.assertIsNone(x.out(blur))
        self.assertIsNone(x.number(m))                             # (a picture in: a picture out - not its own field's 0.5 + 0.5)
        move = self.add(type=ng.SOURCE, kind="vector", op="move")
        self.set(move, "offset", [7.0, 8.0])
        self.link(m, move, "param:offset")
        self.assertEqual(x.param(move, "offset"), [7.0, 8.0])      # (what asks for it keeps its own)

    # -- effect parameters and bends are ordinary values ---------------------------------------------------------------------
    def test_an_effect_parameter_is_an_output_of_its_kind(self):
        f, col, txt = self.expose("float", 4.0), self.expose("color", [0.0, 1.0, 0.0, 1.0]), self.expose("string", "abc")
        pin = self.add(type=ng.PARAMS)
        x = self.vals()
        self.assertEqual(x.out(pin, f), (K.FLOAT, 4.0))
        self.assertEqual(x.out(pin, col), (K.COLOR, [0.0, 1.0, 0.0, 1.0]))
        self.assertEqual(x.out(pin, txt), (K.STRING, "abc"))
        self.assertEqual(x.out("input", f), (K.FLOAT, 4.0))         # (the 輸入's named rows too)

    def test_many_copies_of_the_parameter_node_give_the_same(self):
        f = self.expose("float", 4.0)
        a, b = self.add(type=ng.PARAMS), self.add(type=ng.PARAMS)
        m = self.add("math")
        self.link(a, m, "src", f), self.link(b, m, "b", f)
        self.assertEqual(self.vals().number(m), 8.0)

    def test_a_parameter_through_bends_into_the_input_that_stands_for_a_field(self):
        f = self.expose("float", 4.0)
        pin, r1, r2, m = self.add(type=ng.PARAMS), self.add(type=ng.REROUTE), self.add(type=ng.REROUTE), self.add("math")
        self.link(pin, r1, "src", f), self.link(r1, r2, "src"), self.link(r2, m, "src")      # (數學's A, by the socket's own name)
        self.assertEqual(self.vals().number(m), 4.5)
        self.link(r2, m, "param:value")                                                         # (and B by its parameter's)
        self.assertEqual(self.vals().number(m), 8.0)

    def test_the_older_spelling_of_a_number_input_still_reads(self):
        f = self.expose("float", 4.0)
        pin, m = self.add(type=ng.PARAMS), self.add("math")
        self.link(pin, m, "param:value_a", f)
        self.assertEqual(self.vals().number(m), 4.5)

    def test_an_old_graph_is_brought_to_the_one_spelling_and_gives_the_same(self):
        f = self.expose("float", 4.0)
        pin, bend, m, m2 = self.add(type=ng.PARAMS), self.add(type=ng.REROUTE), self.add("math"), self.add("math")
        self.link(pin, m, "param:value_a", f)                          # (as an older KiaseCut stored a parameter into 數學's A)
        self.link(pin, bend, "src", f), self.link(bend, m2, "param:value")
        before = (self.vals().number(m), self.vals().number(m2))
        ng.migrate(self.g)
        self.assertIn({"from": pin, "to": m, "socket": "src", "out": f}, self.g["links"])
        self.assertIn({"from": bend, "to": m2, "socket": "b"}, self.g["links"])
        self.assertEqual((self.vals().number(m), self.vals().number(m2)), before)
        self.assertEqual(before, (4.5, 4.5))
        again = [dict(l) for l in self.g["links"]]
        ng.migrate(self.g)                                              # (and once more changes nothing)
        self.assertEqual(self.g["links"], again)
        self.assertEqual(ng.binds(self.g), {(m, "param:value_a"): f, (m2, "param:value"): f, (bend, "src"): f})     # (the view of it keeps the parameters' names)

    def test_connect_stores_one_spelling_and_disconnect_frees_either(self):
        f = self.expose("float", 4.0)
        pin, v, m = self.add(type=ng.PARAMS), self.add("value"), self.add("math")
        ng.connect(self.g, pin, m, "param:value_a", f)
        self.assertIn({"from": pin, "to": m, "socket": "src", "out": f}, self.g["links"])
        ng.connect(self.g, v, m, "src")                                 # (the same socket: the link is replaced)
        self.assertEqual([l for l in self.g["links"] if l["to"] == m], [{"from": v, "to": m, "socket": "src"}])
        self.g["links"].append({"from": pin, "to": m, "socket": "param:value", "out": f})     # (an old link, by the parameter's name)
        ng.disconnect(self.g, m, "b")
        self.assertEqual([l["socket"] for l in self.g["links"] if l["to"] == m], ["src"])

    # -- the table at a socket of another kind --------------------------------------------------------------------------------
    def test_a_number_fills_a_vector_and_a_vector_is_its_length(self):
        v, vec, move = self.add("value"), self.add("vector"), self.add(type=ng.SOURCE, kind="vector", op="move")
        self.set(v, "value", 30.0), self.set(vec, "vector", [3.0, 4.0, 0.0])
        self.link(v, move, "param:offset")
        self.assertEqual(self.vals().param(move, "offset", [0.0, 0.0]), [30.0, 30.0])
        m = self.add("math")
        self.link(vec, m, "src")
        self.assertEqual(self.vals().number(m), 5.5)

    def test_a_colour_is_its_luminance_and_fills_from_a_number(self):
        c, m = self.add("rgb"), self.add("math")
        self.set(c, "color", [1.0, 1.0, 1.0, 1.0])
        self.link(c, m, "src")
        self.assertAlmostEqual(self.vals().number(m), 1.5)
        v, line = self.add("value"), self.add(type=ng.SOURCE, kind="vector", op="line")
        self.set(v, "value", 0.5)
        self.link(v, line, "param:color")
        self.assertEqual(self.vals().param(line, "color"), [0.5, 0.5, 0.5, 1.0])

    def test_a_number_picks_a_menu_option_and_sets_a_tick(self):
        i, rot = self.add("integer"), self.add(type=ng.SOURCE, kind="vector", op="rotate")
        self.set(i, "value", 2)
        self.link(i, rot, "param:about")
        self.assertEqual(self.vals().param(rot, "about"), ng.ROTATE_ABOUT[2])
        conn = self.add(type=ng.SOURCE, kind="vector", op="connect")
        self.link(i, conn, "param:closed")
        self.assertIs(self.vals().param(conn, "closed"), True)

    def test_a_menu_parameter_into_a_number_is_its_index_and_into_a_string_its_name(self):
        name = self.expose("menu", "乙", ["甲", "乙", "丙"])
        pin, m = self.add(type=ng.PARAMS), self.add("math")
        self.link(pin, m, "src", name)
        x = self.vals()
        self.assertEqual(x.number(m), 1.5)
        self.assertEqual(x.converted(x.out(pin, name), (pin, name), K.STRING), "乙")

    def test_numbers_and_parameters_become_the_words_of_a_text(self):
        i, text = self.add("integer"), self.add(type=ng.SOURCE, kind="text")
        self.set(i, "value", 12)
        self.link(i, text, ng.TEXT_SOCKET)
        self.assertEqual(self.vals().words(text, ng.TEXT_SOCKET), "12")
        b = self.add("boolean")
        self.set(b, "value", True)
        self.link(b, text, ng.TEXT_SOCKET)
        self.assertEqual(self.vals().words(text, ng.TEXT_SOCKET), "1")
        s, bend = self.add(type=ng.STRING, value="字"), self.add(type=ng.REROUTE)
        self.link(s, bend, "src"), self.link(bend, text, ng.TEXT_SOCKET)
        self.assertEqual(self.vals().words(text, ng.TEXT_SOCKET), "字")
        self.g["links"] = [l for l in self.g["links"] if l["to"] != text]
        self.assertIsNone(self.vals().words(text, ng.TEXT_SOCKET))

    def test_a_string_parses_into_a_number_and_a_colour(self):
        s, m, line = self.add(type=ng.STRING, value="2.5"), self.add("math"), self.add(type=ng.SOURCE, kind="vector", op="line")
        self.link(s, m, "src")
        x = self.vals()
        self.assertEqual(x.number(m), 3.0)
        self.assertEqual(x.problems, [])
        self.link(s, line, "param:color")                                    # ("2.5": a grey, 0 - 255 as any number is above 1)
        y = self.vals()
        self.assertEqual(y.param(line, "color", [1, 1, 1, 1]), [2.5 / 255] * 3 + [1.0])
        self.assertEqual(y.problems, [])

    def test_a_loop_of_links_does_not_recurse_for_ever(self):
        a, b = self.add("math"), self.add("math")
        self.link(a, b, "src"), self.link(b, a, "src")
        self.assertIsNone(self.vals().number(a))

    def test_a_very_long_chain_does_not_crash(self):
        prev = self.add("value")
        self.set(prev, "value", 1.0)
        for _ in range(60):                                         # (followed all the way)
            m = self.add("math")
            self.link(prev, m, "src")
            prev = m
        self.assertEqual(self.vals().number(prev), 1.0 + 60 * 0.5)
        for _ in range(900):                                        # (too long to follow here: not known, no error)
            m = ng.add_node(self.g, {"type": ng.FILTER, "ref": N + "math"})
            self.link(prev, m, "src")
            prev = m
        got = self.vals().number(prev)
        self.assertTrue(got is None or got == 1.0 + 960 * 0.5)
        bends = prev
        for _ in range(3000):                                       # (bends cost nothing)
            b = ng.add_node(self.g, {"type": ng.REROUTE})
            self.g["links"].append({"from": bends, "to": b, "socket": "src"})
            bends = b
        self.assertEqual(self.vals().number(bends), got)

    def test_keyframed_values_are_read_at_the_time(self):
        v, m = self.add("value"), self.add("math")
        self.set(v, "value", {"keys": [[0, 0.0, 0, 0, 0, 0], [ng.US, 10.0, 0, 0, 0, 0]]})
        self.link(v, m, "src")
        self.assertAlmostEqual(self.vals(0).number(m), 0.5)
        self.assertAlmostEqual(self.vals(ng.US // 2).number(m), 5.5)
        self.assertAlmostEqual(self.vals(ng.US).number(m), 10.5)


if __name__ == "__main__":
    unittest.main()
