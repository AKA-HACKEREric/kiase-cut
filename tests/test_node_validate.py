"""Links are never refused for their kind (眾生平等): a link the conversion table has no row for is stored, nodegraph.validate says
why it is wrong, and the node effect it is in is not rendered while it is there (the other effects go on)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtGui import QPainterPath  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import nodegraph as ng, render, vector  # noqa: E402
from kiasecut.nodegraph import kinds as K, validate  # noqa: E402

APP = QApplication.instance() or QApplication([])
N = "builtin:nodes/"
TYPES = {K.INT: ("int", 3), K.FLOAT: ("float", 0.5), K.BOOL: ("bool", True), K.VEC2: ("vec2", [1.0, 2.0]), K.VEC3: ("vec3", [1.0, 2.0, 3.0]),
         K.COLOR: ("color", [1.0, 0.5, 0.0, 1.0]), K.STRING: ("string", "12"), K.FONT: ("font", "/x/a.ttf"), K.SOUND: ("sound", "")}


class Graph(unittest.TestCase):
    path = False

    def setUp(self):
        self.g = ng.new_graph(path=self.path)
        self.e = {"id": "e1", "graph": self.g, "params": {}, "sources": {}}

    def add(self, name=None, **node):
        nid = ng.add_node(self.g, {"type": ng.FILTER, "ref": N + name} if name else node)
        self.e["params"].update({k: v for k, v in ng.default_params(self.g).items() if k not in self.e["params"]})
        return nid

    def expose(self, kind, items=()):
        name = f"p{len(ng.exposed(self.g)) + 1}"
        typ, value = ("menu", items[0]) if kind == K.MENU else TYPES[kind]
        self.g.setdefault("exposed", []).append({"name": name, "label": name, "type": typ, "default": value, "lo": -1000, "hi": 1000, "items": list(items)})
        self.e["params"][ng.expose_key(name)] = value
        return name

    def why(self, src, dst, socket, out=""):
        return validate.why(self.g, src, dst, socket, out)


class TableTests(Graph):
    """An effect parameter of every kind into a socket of every kind: wrong exactly where the table has no row."""

    def sockets(self):
        text, line, rot, conn, move = (self.add(type=ng.SOURCE, kind="text"), self.add(type=ng.SOURCE, kind="vector", op="line"),
                                       self.add(type=ng.SOURCE, kind="vector", op="rotate"), self.add(type=ng.SOURCE, kind="vector", op="connect"),
                                       self.add(type=ng.SOURCE, kind="vector", op="move"))
        arr, sep, src = self.add(type=ng.SOURCE, kind="vector", op="array"), self.add("separate_xyz"), self.add(type=ng.SOUND_SOURCE)
        return {K.INT: (arr, "param:count"), K.FLOAT: (line, "param:length"), K.BOOL: (conn, "param:closed"), K.MENU: (rot, "param:about"),
                K.VEC2: (move, "param:offset"), K.VEC3: (sep, "param:vec_in"), K.COLOR: (line, "param:color"), K.STRING: (text, ng.TEXT_SOCKET),
                K.FONT: (text, ng.FONT_SOCKET), K.SOUND: (src, ng.SOUND_PICK)}

    def test_every_pair_follows_the_table(self):
        socks = self.sockets()
        pin = self.add(type=ng.PARAMS)
        names = {k: self.expose(k) for k in TYPES}
        names[K.MENU] = self.expose(K.MENU, ["甲", "乙"])
        for a, name in names.items():
            for b, (dst, socket) in socks.items():
                was = [dict(l) for l in self.g["links"]]
                ng.connect(self.g, pin, dst, socket, name)                  # (never refused)
                self.assertEqual(self.why(pin, dst, socket, name) is None, K.can_convert(a, b), (a, b, self.why(pin, dst, socket, name)))
                self.g["links"][:] = was

    def test_the_reason_names_the_two_kinds(self):
        pin, line = self.add(type=ng.PARAMS), self.add(type=ng.SOURCE, kind="vector", op="line")
        s = self.expose(K.STRING)
        ng.connect(self.g, pin, line, "param:color", s)
        self.assertEqual(self.why(pin, line, "param:color", s), "字串不能接到顏色")

    def test_through_bends_the_wrong_link_is_the_one_into_the_socket(self):
        pin, bend, line = self.add(type=ng.PARAMS), self.add(type=ng.REROUTE), self.add(type=ng.SOURCE, kind="vector", op="line")
        s = self.expose(K.STRING)
        ng.connect(self.g, pin, bend, "src", s)
        ng.connect(self.g, bend, line, "param:color")
        ng.connect(self.g, bend, line, "param:length")                      # (a string is read as a number: fine)
        self.assertIsNone(self.why(pin, bend, "src", s))
        self.assertIsNotNone(self.why(bend, line, "param:color"))
        self.assertIsNone(self.why(bend, line, "param:length"))

    def test_a_parameter_that_changes_its_kind_changes_what_is_wrong(self):
        pin, line = self.add(type=ng.PARAMS), self.add(type=ng.SOURCE, kind="vector", op="line")
        s = self.expose(K.STRING)
        ng.connect(self.g, pin, line, "param:color", s)
        self.assertEqual(len(validate.errors(self.g)), 1)
        self.g["exposed"][0]["type"] = "float"
        self.assertEqual(validate.errors(self.g), [])


class PictureTests(Graph):
    def test_pictures_numbers_and_outlines(self):
        blur, math, value, rgb = self.add(type=ng.FILTER, ref="builtin:blur"), self.add("math"), self.add("value"), self.add("rgb")
        line, move, text = (self.add(type=ng.SOURCE, kind="vector", op="line"), self.add(type=ng.SOURCE, kind="vector", op="move"),
                            self.add(type=ng.SOURCE, kind="text"))
        string, curve = self.add(type=ng.STRING), self.add("curve")
        fine = ((blur, math, "src"), (value, blur, "src"), (rgb, blur, "src"), (blur, math, "param:clamp_on"), (line, move, "v1"), (text, move, "v1"),
                (line, blur, "src"), (text, blur, "src"), (value, text, ng.TEXT_SOCKET), (string, text, ng.TEXT_SOCKET), (string, math, "src"),
                (move, "output", "src"))
        wrong = ((blur, move, "v1"), (value, move, "v1"), ("input", move, "v1"), (blur, text, ng.TEXT_SOCKET), (string, blur, "src"),
                 (string, "output", "src"), (string, text, ng.FONT_SOCKET), (curve, blur, "src"), (value, self.add("float_curve"), "param:curve"))
        for ok, links in ((True, fine), (False, wrong)):
            for a, b, socket in links:
                was = [dict(l) for l in self.g["links"]]
                ng.connect(self.g, a, b, socket)
                self.assertEqual(self.why(a, b, socket) is None, ok, (a, b, socket, self.why(a, b, socket)))
                self.g["links"][:] = was

    def test_a_switch_hands_on_outlines_when_that_is_what_it_is_given(self):
        sw, line, move, blur = (self.add("switch"), self.add(type=ng.SOURCE, kind="vector", op="line"),
                                self.add(type=ng.SOURCE, kind="vector", op="move"), self.add(type=ng.FILTER, ref="builtin:blur"))
        ng.connect(self.g, sw, move, "v1")
        self.assertIsNone(self.why(sw, move, "v1"))                          # (nothing into it yet: it may hand on anything)
        ng.connect(self.g, line, sw, "src")
        self.assertIsNone(self.why(sw, move, "v1"))
        ng.connect(self.g, blur, sw, "yes")
        self.assertIsNotNone(self.why(sw, move, "v1"))

    def test_a_group_socket_is_checked_at_what_is_behind_it(self):
        string, blur, text = self.add(type=ng.STRING), self.add(type=ng.FILTER, ref="builtin:blur"), self.add(type=ng.SOURCE, kind="text")
        gid = ng.make_group(self.g, [blur])
        name = ng.group_input(self.g, gid, blur, "src")
        ng.connect(self.g, string, gid, name)
        self.assertIsNotNone(self.why(string, gid, name))                    # (words into the picture input of the blur inside)
        ng.connect(self.g, "input", gid, name)
        self.assertEqual(validate.errors(self.g), [])
        self.assertIsNone(self.why(text, "output", "src"))


class WholeGraphTests(Graph):
    def test_a_new_graph_has_nothing_wrong(self):
        self.assertEqual(validate.errors(self.g), [])
        self.assertEqual(validate.errors(ng.new_graph(path=True)), [])

    def test_the_output_with_nothing_into_it_is_not_wrong(self):
        self.g["links"].clear()                                          # (it gives an empty picture; the 預覽 node goes on working)
        self.assertEqual(validate.errors(self.g), [])

    def test_a_node_goes_into_a_link_only_through_an_input_that_takes_it(self):
        text, blur, mix = self.add(type=ng.SOURCE, kind="text"), self.add("math"), self.add("mix")
        self.assertIsNone(ng.insert_socket(self.g, text, "input", "output", "src"))       # (its only input is words: no picture goes in)
        with self.assertRaises(ng.GraphError):
            ng.insert_on_link(self.g, text, "input", "output", "src", None)
        self.assertEqual([(l["from"], l["to"]) for l in self.g["links"]], [("input", "output")])
        self.assertEqual(ng.insert_socket(self.g, blur, "input", "output", "src"), "src")
        ng.insert_on_link(self.g, blur, "input", "output", "src", None)
        self.assertEqual(validate.errors(self.g), [])
        self.assertIsNone(ng.insert_socket(self.g, blur, "input", "output", "src"))       # (it has links now)
        string = self.add(type=ng.STRING, value="x")
        text2 = self.add(type=ng.SOURCE, kind="text")
        ng.connect(self.g, string, text2, ng.TEXT_SOCKET)
        self.assertIsNone(ng.insert_socket(self.g, mix, string, text2, ng.TEXT_SOCKET))   # (a picture node in a link of words)

    def test_a_value_node_goes_into_a_link_through_its_parameter_sockets(self):
        string = self.add(type=ng.STRING, value="x")
        text = self.add(type=ng.SOURCE, kind="text")
        ng.connect(self.g, string, text, ng.TEXT_SOCKET)
        rep = self.add("str_repeat")                                     # (重複字串: its inputs are all parameters)
        self.assertEqual(ng.insert_socket(self.g, rep, string, text, ng.TEXT_SOCKET), "param:text")
        ng.insert_on_link(self.g, rep, string, text, ng.TEXT_SOCKET, None)
        self.assertEqual(validate.errors(self.g), [])
        self.assertEqual(sorted((l["from"], l["to"]) for l in self.g["links"]), sorted([(string, rep), (rep, text), ("input", "output")]))
        value = self.add("value")                                        # (a constant takes nothing in: never put in a link)
        self.assertIsNone(ng.insert_socket(self.g, value, "input", "output", "src"))

    def test_a_dragged_link_knows_the_sockets_it_would_be_red_at(self):
        string = self.add(type=ng.STRING, value="x")
        text, blur, rep = self.add(type=ng.SOURCE, kind="text"), self.add("math"), self.add("str_repeat")
        fits = validate.fits_into(self.g, string)
        self.assertTrue(fits(text, ng.TEXT_SOCKET))
        self.assertTrue(fits(rep, "param:text"))
        fits = validate.fits_into(self.g, "input")                       # (a picture: not into words)
        self.assertFalse(fits(text, ng.TEXT_SOCKET))
        self.assertTrue(fits(blur, "src"))
        ng.connect(self.g, "input", blur, "src")
        ng.connect(self.g, blur, "output", "src")
        blur2 = self.add("math")
        ng.connect(self.g, blur, blur2, "src")
        self.assertFalse(validate.fits_into(self.g, blur2)(blur, "src"))   # (a loop)
        back = validate.fits_from(self.g, text, ng.TEXT_SOCKET)          # (dragged out of an input: which outputs give it)
        self.assertTrue(back(string, ""))
        self.assertFalse(back("input", ""))
        loop = validate.fits_from(self.g, blur, "src")                   # (an output after it would make a loop)
        self.assertTrue(loop("input", ""))
        lifted = validate.fits_into(self.g, "input", "", (blur, "src"))  # (a picked up link: its own old place is fine)
        self.assertTrue(lifted(blur, "src"))

    def test_a_loop_marks_its_links_and_its_nodes_only(self):
        a, b, c, d = self.add("math"), self.add("math"), self.add("math"), self.add("math")
        ng.connect(self.g, a, b, "src"), ng.connect(self.g, b, c, "src"), ng.connect(self.g, c, a, "src")
        ng.connect(self.g, c, d, "src")                                     # (out of the loop: not part of it)
        links, nodes = validate.bad_links(self.g)
        self.assertEqual(set(links), {(a, "", b, "src"), (b, "", c, "src"), (c, "", a, "src")})
        self.assertEqual(set(nodes), {a, b, c})

    def test_a_long_chain_is_checked_without_recursion(self):
        prev = "input"
        for _ in range(3000):
            n = self.add(type=ng.REROUTE)
            self.g["links"].append({"from": prev, "to": n, "socket": "src"})
            prev = n
        ng.connect(self.g, prev, "output", "src")
        self.assertEqual(validate.errors(self.g), [])

    def test_shapes_are_worked_out_from_what_is_linked(self):
        v, m, blur, m2 = self.add("value"), self.add("math"), self.add(type=ng.FILTER, ref="builtin:blur"), self.add("math")
        ng.connect(self.g, v, m, "src")
        ng.connect(self.g, blur, m2, "src")
        self.assertEqual(validate.output_shape(self.g, m), "single")          # (a number of numbers: one value)
        self.assertEqual(validate.output_shape(self.g, m2), "field")          # (of a picture: a value for every pixel)
        self.assertEqual(validate.output_shape(self.g, blur), "field")

    def test_what_is_kept_follows_the_graph(self):
        string = self.add(type=ng.STRING)
        self.assertEqual(validate.errors(self.g), [])
        ng.connect(self.g, string, "output", "src")
        self.assertEqual(len(validate.errors(self.g)), 1)
        ng.connect(self.g, "input", "output", "src")
        self.assertEqual(validate.errors(self.g), [])


class NotRenderedTests(Graph):
    path = True

    def square(self):
        p = QPainterPath()
        p.addRect(QRectF(0, 0, 100, 100))
        return vector.Layer(p, fill=(0.0, 1.0, 0.0, 1.0))

    def test_a_path_effect_with_a_wrong_link_passes_the_outlines_as_they_came(self):
        move = self.add(type=ng.SOURCE, kind="vector", op="move")
        self.e["params"][ng.param_key(move, "offset")] = [500.0, 0.0]
        ng.connect(self.g, "input", move, "v1")
        ng.connect(self.g, move, "output", "src")
        r = render.Renderer()
        left = lambda: round(vector.add([r.run_pathfx(self.e, [self.square()], 0, (1920, 1080))])[0].path.boundingRect().left())
        self.assertEqual(left(), 500)
        string = self.add(type=ng.STRING, value="x")
        ng.connect(self.g, string, move, "param:offset")                      # (a string is no vector)
        self.assertEqual(left(), 0)
        self.assertEqual(r.errors, ["節點效果：字串不能接到二維向量"])
        self.assertEqual(left(), 0)
        self.assertEqual(len(r.errors), 1)                                     # (said once)
        ng.disconnect(self.g, move, "param:offset")
        self.assertEqual(left(), 500)


class EditorTests(unittest.TestCase):
    """The node editor shows what is wrong: a red link with its reason, a red head, and an error of its own is not dropped silently."""

    def editor(self, build):
        os.environ.setdefault("KIASECUT_NODE_GL", "0")
        from kiasecut import fx
        from kiasecut.ui.node_editor import NodeEditor
        e = fx.new_effect(fx.GRAPH, "e1")
        build(e["graph"])
        e["params"] = ng.default_params(e["graph"])
        ed = NodeEditor()
        ed.resize(900, 600)
        ed.show_clip({"id": "c1", "type": "image", "effects": [e]})
        return ed, e["graph"]

    def test_a_wrong_link_is_red_with_its_reason_and_the_others_are_not(self):
        def build(g):
            blur = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:blur"}, 0, 0)
            s = ng.add_node(g, {"type": ng.STRING, "value": "x"}, -200, 100)
            ng.connect(g, "input", blur, "src"), ng.connect(g, blur, "output", "src")
            ng.connect(g, s, blur, "param:kind")                              # (a string into a menu)
            ng.connect(g, s, blur, "param:radius")                            # (a string into a number: read as one)
        ed, g = self.editor(build)
        said = {(a, b, sock): ln.problem for ln, a, b, sock, _o in ed.view.link_items}
        self.assertEqual(said[("string1", "builtin_blur1", "param:kind")], "字串不能接到選單")
        self.assertIsNone(said[("string1", "builtin_blur1", "param:radius")])
        self.assertIsNone(said[("input", "builtin_blur1", "src")])
        ng.disconnect(g, "builtin_blur1", "param:kind")
        ed.rebuild()
        self.assertEqual([ln.problem for ln, *_ in ed.view.link_items if ln.problem], [])

    def test_the_nodes_of_a_loop_have_a_red_head_that_says_why(self):
        def build(g):
            a = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 200)
            b = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 200, 200)
            ng.connect(g, a, b, "src"), ng.connect(g, b, a, "b")
        ed, g = self.editor(build)
        items = ed.view.items_by_id
        self.assertEqual((items["math1"].error, items["math2"].error), ("節點連成了迴圈", "節點連成了迴圈"))
        self.assertEqual(items["math1"].toolTip(), "節點連成了迴圈")
        self.assertIsNone(items["input"].error)
        ed.grab()                                                             # (it paints)

    def test_inside_a_group_the_line_from_its_socket_is_red_when_the_link_outside_is_wrong(self):
        made = {}

        def build(g):
            blur = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:blur"}, 0, 0)
            s = ng.add_node(g, {"type": ng.STRING, "value": "x"}, -200, 100)
            gid = ng.make_group(g, [blur])
            name = ng.group_input(g, gid, blur, "src")
            ng.connect(g, s, gid, name)                                   # (words into the picture input of the blur inside)
            made.update(gid=gid, blur=blur, s=s, name=name)
        ed, g = self.editor(build)
        outside = {(a, b): ln.problem for ln, a, b, _s, _o in ed.view.link_items}
        self.assertIsNotNone(outside[(made["s"], made["gid"])])
        ed.enter(made["gid"])
        inside = [ln.problem for ln, a, b, _s, _o in ed.view.link_items if b == made["blur"]]
        self.assertEqual(inside, [outside[(made["s"], made["gid"])]])

    def test_output_shapes_follow_what_is_linked(self):
        def build(g):
            v = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:nodes/value"}, -200, 200)
            m = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 200)
            m2 = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:nodes/math"}, 0, 400)
            ng.connect(g, v, m, "src"), ng.connect(g, "input", m2, "src")
        ed, g = self.editor(build)
        items = ed.view.items_by_id
        self.assertEqual((items["math1"].out_shape(), items["math2"].out_shape()), ("single", "field"))

    def test_many_parameter_nodes_and_one_that_lists_only_what_it_is_used_for(self):
        from kiasecut import edit, fx
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from test_edit import proj
        p = proj()
        e = edit.add_effect(p, "c1", fx.GRAPH)
        add = lambda node: edit.add_graph_node(p, "c1", e["id"], node)
        first, second, m = add({"type": ng.PARAMS}), add({"type": ng.PARAMS}), add({"type": "filter", "ref": N + "math"})
        g = e["graph"]
        self.assertFalse(ng.used_only(g["nodes"][first]))                     # (the first lists them all, another one what it is used for)
        self.assertTrue(ng.used_only(g["nodes"][second]))
        a = edit.expose_graph_param(p, "c1", e["id"], first, m, "param:value")
        b = edit.add_exposed_param(p, "c1", e["id"], "float")
        edit.connect_graph(p, "c1", e["id"], second, m, "src", b)
        from kiasecut.ui.node_editor import NodeEditor
        ed = NodeEditor()
        ed.show_clip(edit.find(p, "c1")[1])
        rows = lambda nid: [r["p"]["name"] for r in ed.view.items_by_id[nid].rows if r["kind"] == "expose"]
        self.assertEqual((rows(first), rows(second)), ([a, b], [b]))
        self.assertTrue(any(r["kind"] == "ghost" for r in ed.view.items_by_id[second].rows))      # (and the empty socket, to make more)
        said = []
        ed.usedOnlyRequested.connect(lambda *x: said.append(x))
        acts = dict(x for x in ed.node_menu_actions([second]) if x)
        acts["列出所有參數"]()
        self.assertEqual(said, [(e["id"], second, False)])
        edit.set_graph_node_used_only(p, "c1", e["id"], second, False)
        ed.show_clip(edit.find(p, "c1")[1])
        ed.rebuild()
        self.assertEqual(rows(second), [a, b])
        self.assertIn("只列出用到的參數", dict(x for x in ed.node_menu_actions([second]) if x))
        r = render.Renderer()
        e["params"][ng.expose_key(a)], e["params"][ng.expose_key(b)] = 2.0, 3.0
        self.assertEqual(r.number_of(e, g, m, 0, (1920, 1080), 30.0), 5.0)    # (both nodes give the effect's parameters)

    def test_an_error_in_an_event_handler_is_said_not_dropped(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        ed, g = self.editor(lambda g: None)
        said, hooked = [], []
        ed.failed.connect(said.append)
        old, sys.excepthook = sys.excepthook, lambda *a: hooked.append(a[0].__name__)
        boom = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("壞了"))
        ed.view.socket_at = boom
        ed.view.itemAt = boom
        try:
            QTest.mousePress(ed.view.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(50, 50))
            QTest.mouseRelease(ed.view.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(50, 50))
        finally:
            sys.excepthook = old
        self.assertTrue(said and "壞了" in said[0], said)
        self.assertIn("RuntimeError", hooked)


if __name__ == "__main__":
    unittest.main()
