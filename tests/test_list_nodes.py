"""The 列表 kind (lists of numbers) and its nodes (nodegraph/valuenodes.py): worked out on the CPU in both kinds of graph, linked
with numbers, vectors and strings by the conversion table."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NODE_GL", "0")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import fx, nodegraph as ng, nodemenu, render  # noqa: E402
from kiasecut.nodegraph import kinds as K, validate, valuenodes, values  # noqa: E402

APP = QApplication.instance() or QApplication([])
N = "builtin:nodes/"


class ListNodeTests(unittest.TestCase):
    def setUp(self):
        self.g = ng.new_graph(path=True)
        self.e = {"id": "e1", "graph": self.g, "params": {}, "sources": {}}
        self.r = render.Renderer()

    def node(self, name, **settings):
        nid = ng.add_node(self.g, {"type": ng.FILTER, "ref": N + name})
        self.e["params"].update({k: v for k, v in ng.default_params(self.g).items() if k not in self.e["params"]})
        for k, v in settings.items():
            self.e["params"][ng.param_key(nid, k)] = v
        return nid

    def vals(self):
        return values.Values(self.r, self.e, ng.flatten(self.g), 0, (1920, 1080), 30.0)

    def got(self, name, **settings):
        return self.vals().out(self.node(name, **settings))

    def test_a_list_typed_in_and_a_range(self):
        self.assertEqual(self.got("list_value", items="5, 1, 9"), (K.LIST, [5.0, 1.0, 9.0]))
        self.assertEqual(self.got("list_value", items=""), (K.LIST, []))
        self.assertEqual(self.got("list_range", start=2.0, gap=0.5, count=4), (K.LIST, [2.0, 2.5, 3.0, 3.5]))
        self.assertEqual(self.got("list_range", count=-3), (K.LIST, []))

    def test_item_length_and_statistics(self):
        self.assertEqual(self.got("list_item", items="5, 1, 9", index=1), (K.FLOAT, 1.0))
        self.assertEqual(self.got("list_item", items="5, 1, 9", index=-1), (K.FLOAT, 9.0))
        self.assertEqual(self.got("list_item", items="5, 1, 9", index=4), (K.FLOAT, 0.0))
        self.assertEqual(self.got("list_item", items="5, 1, 9", index=4, wrap=True), (K.FLOAT, 1.0))
        self.assertEqual(self.got("list_item", items="", index=0, wrap=True), (K.FLOAT, 0.0))
        self.assertEqual(self.got("list_length", items="5, 1, 9"), (K.INT, 3))
        for how, want in (("總和", 15.0), ("平均", 5.0), ("最大", 9.0), ("最小", 1.0), ("中位數", 5.0)):
            self.assertEqual(self.got("list_stat", items="5, 1, 9", how=how), (K.FLOAT, want), how)
        self.assertEqual(self.got("list_stat", items="4, 1, 9, 2", how="中位數"), (K.FLOAT, 3.0))
        self.assertEqual(self.got("list_stat", items="", how="平均"), (K.FLOAT, 0.0))

    def test_sort_join_slice_reverse(self):
        self.assertEqual(self.got("list_sort", items="5, 1, 9"), (K.LIST, [1.0, 5.0, 9.0]))
        self.assertEqual(self.got("list_sort", items="5, 1, 9", reverse=True), (K.LIST, [9.0, 5.0, 1.0]))
        self.assertEqual(self.got("list_join", a="1, 2", b="3"), (K.LIST, [1.0, 2.0, 3.0]))
        self.assertEqual(self.got("list_slice", items="1, 2, 3, 4", start=1, count=2), (K.LIST, [2.0, 3.0]))
        self.assertEqual(self.got("list_slice", items="1, 2, 3, 4", start=-1, count=5), (K.LIST, [4.0]))
        self.assertEqual(self.got("list_reverse", items="1, 2, 3"), (K.LIST, [3.0, 2.0, 1.0]))

    def test_lists_meet_numbers_vectors_and_strings(self):
        lst, v, vec = self.node("list_value", items="5, 1, 9"), self.node("value", value=7.0), self.node("vector", vector=[1.0, 2.0, 3.0])
        join, stat, math, move, text = self.node("list_join"), self.node("list_stat"), self.node("math"), \
            ng.add_node(self.g, {"type": ng.SOURCE, "kind": "vector", "op": "move"}), ng.add_node(self.g, {"type": ng.SOURCE, "kind": "text"})
        ng.connect(self.g, v, join, "param:a")                           # (a number: a list of one)
        ng.connect(self.g, vec, join, "param:b")                         # (a vector: its three numbers)
        ng.connect(self.g, join, stat, "param:items")
        ng.connect(self.g, lst, math, "src")                             # (a list into a number: its first)
        ng.connect(self.g, lst, move, "param:offset")                    # (into a vector: its first two)
        ng.connect(self.g, lst, text, ng.TEXT_SOCKET)                    # (into words: written out)
        self.assertEqual(validate.errors(self.g), [])
        x = self.vals()
        self.assertEqual(x.out(join), (K.LIST, [7.0, 1.0, 2.0, 3.0]))
        self.assertEqual(x.out(stat), (K.FLOAT, 13.0))
        self.assertEqual(x.number(math), 5.5)
        self.assertEqual(x.param(move, "offset"), [5.0, 1.0])
        self.assertEqual(x.words(text, ng.TEXT_SOCKET), "5, 1, 9")
        split = self.node("str_split", sep=";", index=1)
        s = ng.add_node(self.g, {"type": ng.STRING, "value": "1, 2; 30, 40"})
        item = self.node("list_item", index=1)
        ng.connect(self.g, s, split, "param:text")
        ng.connect(self.g, split, item, "param:items", "piece")          # (a string that says numbers: a list)
        self.assertEqual(self.vals().out(item), (K.FLOAT, 40.0))

    def test_a_list_is_no_picture_and_no_colour(self):
        g = self.g = ng.new_graph()
        lst = self.node("list_value")
        blur, line = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:blur"}), ng.add_node(g, {"type": ng.SOURCE, "kind": "vector", "op": "line"})
        ng.connect(g, lst, blur, "src")
        ng.connect(g, lst, line, "param:color")
        ng.connect(g, lst, blur, "param:radius")                         # (a number of a filter: its first, as one value)
        self.assertEqual(validate.why(g, lst, blur, "src"), "列表不能接到圖像")
        self.assertEqual(validate.why(g, lst, line, "param:color"), "列表不能接到顏色")
        self.assertIsNone(validate.why(g, lst, blur, "param:radius"))

    def test_they_are_in_the_menus_and_have_a_colour_of_their_own(self):
        from kiasecut.ui import node_style
        for ref in valuenodes.LIST_REFS:
            self.assertIn(ref, nodemenu.placed(nodemenu.ROOT + nodemenu.AFTER), ref)
            self.assertIn(ref, nodemenu.placed(nodemenu.PATH_ROOT), ref)
            self.assertIsNone(fx.check(ref))
        self.assertNotIn(node_style.type_color("list"), {node_style.type_color(t) for t in ("float", "int", "string", "vector", "image", "other")})
        from kiasecut.ui.node_editor import NodeEditor
        e = fx.new_effect(fx.GRAPH, "e1")
        g = e["graph"]
        a, b = ng.add_node(g, {"type": ng.FILTER, "ref": N + "list_value"}, 0, 150), ng.add_node(g, {"type": ng.FILTER, "ref": N + "list_sort"}, 250, 150)
        ng.connect(g, a, b, "param:items")
        e["params"] = ng.default_params(g)
        ed = NodeEditor()
        ed.show_clip({"id": "c1", "type": "image", "effects": [e]})
        items = ed.view.items_by_id
        self.assertEqual(items[a].out_colour(""), node_style.SOCKET_COLORS["list"])
        self.assertEqual(items[b].in_colour("param:items"), node_style.SOCKET_COLORS["list"])
        ed.grab()


class TypedListTests(ListNodeTests):
    """A 列表 of things that are no numbers - words, colours, vectors, pictures, outlines: all of one kind, made by 組成列表 (every
    link into it an item, in the order they were linked)."""

    def make(self, *sources):
        """A 組成列表 with `sources` ((node, output) or a node id) linked in, in order."""
        m = self.node("list_make")
        for k, src in enumerate(sources):
            node, out = src if isinstance(src, tuple) else (src, None)
            sock = "src" if k == 0 else "i2" if k == 1 else ng.add_item(self.g, self.e["params"], m)
            ng.connect(self.g, node, m, sock, out)
        return m

    def words(self, *texts):
        return [ng.add_node(self.g, {"type": ng.STRING, "value": w}) for w in texts]

    def test_numbers_stay_a_plain_list(self):
        m = self.make(self.node("value", value=3.0), self.node("integer", value=7), self.node("list_value", items="1, 2"))
        self.assertEqual(self.vals().out(m), (K.LIST, [3.0, 7.0, 1.0, 2.0]))                 # (a list linked in: its items)
        self.assertNotIsInstance(self.vals().out(m)[1], K.Items)
        self.assertEqual(self.vals().out(self.node("list_make")), (K.LIST, []))             # (nothing linked: an empty list)

    def test_a_list_of_words(self):
        m = self.make(*self.words("紅", "綠", "藍"))
        kind, got = self.vals().out(m)
        self.assertEqual((kind, list(got), got.kind), (K.LIST, ["紅", "綠", "藍"], K.STRING))
        item, length, rev, text = self.node("list_item", index=1), self.node("list_length"), self.node("list_reverse"), \
            ng.add_node(self.g, {"type": ng.SOURCE, "kind": "text"})
        for n in (item, length, rev):
            ng.connect(self.g, m, n, "param:items")
        ng.connect(self.g, m, text, ng.TEXT_SOCKET)                                         # (where one string is taken: its first)
        x = self.vals()
        self.assertEqual(x.out(item), (K.STRING, "綠"))
        self.assertEqual(x.out(length), (K.INT, 3))
        self.assertEqual(list(x.out(rev)[1]), ["藍", "綠", "紅"])
        self.assertEqual(x.out(rev)[1].kind, K.STRING)
        self.assertEqual(x.words(text, ng.TEXT_SOCKET), "紅")
        self.assertEqual(validate.errors(self.g), [])
        self.e["params"][ng.param_key(item, "index")] = 9                                   # (no such item: nothing, not the number 0)
        self.assertIsNone(self.vals().out(item))
        rd = validate.reader(self.g)
        self.assertEqual(rd.items(m), (K.STRING, False))
        self.assertEqual(rd.source(item, "")[1].kind, K.STRING)                             # (取第幾項 gives what the list holds)

    def test_the_first_item_says_the_kind_and_the_rest_are_converted(self):
        w, = self.words("x")
        m = self.make(w, self.node("value", value=2.5), self.node("rgb", color=[1.0, 0.0, 0.0, 1.0]))
        self.assertEqual(list(self.vals().out(m)[1]), ["x", "2.5", "#ff0000"])
        self.assertEqual(validate.errors(self.g), [])
        font = ng.add_node(self.g, {"type": ng.FONT, "value": "/x/a.ttf"})
        c = self.make(self.node("rgb", color=[0.0, 1.0, 0.0, 1.0]), font)                   # (a font is no colour: that link is wrong)
        self.assertEqual([p.link[0] for p in validate.errors(self.g)], [font])
        self.assertEqual([list(x) for x in self.vals().out(c)[1]], [[0.0, 1.0, 0.0, 1.0]])

    def test_colours_and_vectors(self):
        m = self.make(self.node("rgb", color=[1.0, 0.0, 0.0, 1.0]), self.node("rgb", color=[0.0, 0.0, 1.0, 1.0]))
        item, line = self.node("list_item", index=1), ng.add_node(self.g, {"type": ng.SOURCE, "kind": "vector", "op": "line"})
        ng.connect(self.g, m, item, "param:items")
        ng.connect(self.g, item, line, "param:color")
        self.assertEqual(self.vals().out(item), (K.COLOR, [0.0, 0.0, 1.0, 1.0]))
        self.assertEqual(self.vals().param(line, "color"), [0.0, 0.0, 1.0, 1.0])
        ng.connect(self.g, m, line, "param:color")                                          # (the list itself: its first colour)
        self.assertEqual(self.vals().param(line, "color"), [1.0, 0.0, 0.0, 1.0])
        self.assertEqual(validate.errors(self.g), [])
        w, = self.words("x")
        ng.connect(self.g, w, line, "param:color")
        ng.connect(self.g, self.make(w), line, "param:color")                               # (words turn into a colour: "#ff0000", "red")
        self.assertEqual([p.message for p in validate.errors(self.g)], [])

    def test_sort_join_and_statistics_of_things(self):
        m = self.make(*self.words("b", "c", "a"))
        srt, join, stat = self.node("list_sort"), self.node("list_join"), self.node("list_stat", how="總和")
        ng.connect(self.g, m, srt, "param:items")
        ng.connect(self.g, m, join, "param:a")
        ng.connect(self.g, self.node("list_value", items="1, 2"), join, "param:b")          # (numbers after words: written out)
        ng.connect(self.g, self.make(*self.words("4", "x", "6")), stat, "param:items")      # (words reckoned as the numbers they say)
        x = self.vals()
        self.assertEqual(list(x.out(srt)[1]), ["a", "b", "c"])
        self.assertEqual(list(x.out(join)[1]), ["b", "c", "a", "1", "2"])
        self.assertEqual(x.out(join)[1].kind, K.STRING)
        self.assertEqual(x.out(stat), (K.FLOAT, 10.0))

    def test_a_list_of_outlines_gives_the_one_asked_for(self):
        vec = lambda op, **kw: ng.add_node(self.g, {"type": ng.SOURCE, "kind": "vector", "op": op, **kw})
        a, b, mv = vec("line"), vec("line"), vec("move")
        self.e["params"].update(ng.default_params(self.g))
        self.e["params"].update({ng.param_key(a, "length"): 100.0, ng.param_key(b, "length"): 300.0})
        m, item = self.make(a, b), self.node("list_item", index=1)
        ng.connect(self.g, m, item, "param:items")
        ng.connect(self.g, item, mv, "v1")
        self.assertEqual(validate.errors(self.g), [])
        rd = validate.reader(self.g)
        self.assertEqual(rd.items(m), (K.OUTLINE, True))
        self.assertEqual(rd.source(item, "")[1].kind, K.OUTLINE)
        got = self.vals().raw(m)[1]
        self.assertEqual((got.kind, [tuple(x) for x in got]), (K.OUTLINE, [(a, ""), (b, "")]))
        self.assertEqual(self.vals().picked((item, "")), (b, ""))
        width = lambda nid: round(sum(l.path.boundingRect().width() for l in self.r.vector_layers(self.e, self.g, nid, 0, (1920, 1080), 30)))
        self.assertEqual(width(mv), 300)                                                     # (the second line)
        ng.connect(self.g, m, mv, "v1")                                                      # (the list itself: its first)
        self.assertEqual(width(mv), 100)
        self.e["params"][ng.param_key(item, "index")] = 5
        ng.connect(self.g, item, mv, "v1")
        self.assertEqual(self.vals().picked((item, "")), values.EMPTY)                       # (no such item)
        self.assertEqual(width(mv), 0)                                                       # (no such item: nothing)

    def test_links_are_put_in_taken_out_and_moved(self):
        a, b, c = self.words("a", "b", "c")
        m = self.node("list_make")
        got = lambda: list(self.vals().out(m)[1])
        self.assertEqual(ng.list_insert(self.g, m, a), "src")
        self.assertEqual(ng.list_insert(self.g, m, b), "i2")
        ng.list_insert(self.g, m, c)                                                         # (the order they were linked in)
        self.assertEqual(got(), ["a", "b", "c"])
        ng.list_insert(self.g, m, a, at=1)                                                   # (let go on the second place: before what was there)
        self.assertEqual(got(), ["a", "a", "b", "c"])
        ng.disconnect(self.g, m, "i2")                                                       # (a link taken off: the rest close up at the next change)
        self.assertEqual(got(), ["a", "b", "c"])
        ng.list_place(self.g, m, "i4", 0)                                                    # (the last one dragged to the top)
        self.assertEqual(got(), ["c", "a", "b"])
        self.assertEqual([s for s, _a, _o in ng.list_links(self.g, m)], ["src", "i2", "i3"])
        text = ng.add_node(self.g, {"type": ng.SOURCE, "kind": "text"})
        ng.connect(self.g, a, text, ng.TEXT_SOCKET)
        ng.list_insert(self.g, m, a, old=(text, ng.TEXT_SOCKET))                             # (a link moved here from another socket)
        self.assertEqual(got(), ["c", "a", "b", "a"])
        self.assertFalse([l for l in self.g["links"] if l["to"] == text])
        with self.assertRaises(ng.GraphError):
            ng.list_insert(self.g, text, a)

    def test_the_editor_draws_one_long_socket(self):
        from PySide6.QtCore import QPointF
        from kiasecut.ui import node_style
        from kiasecut.ui.node_editor import NodeEditor
        e = fx.new_effect(fx.GRAPH, "e1")
        g = self.g = e["graph"]
        self.e = e
        a, b = (ng.add_node(g, {"type": ng.STRING, "value": w}, -300, 100 + 80 * k) for k, w in enumerate("ab"))
        m = ng.add_node(g, {"type": ng.FILTER, "ref": N + "list_make"}, 0, 150)
        item = ng.add_node(g, {"type": ng.FILTER, "ref": N + "list_item"}, 300, 150)
        ng.list_insert(g, m, a)
        ng.list_insert(g, m, b)
        ng.connect(g, m, item, "param:items")
        e["params"] = ng.default_params(g)
        ed = NodeEditor()
        ed.resize(900, 500)
        ed.show_clip({"id": "c1", "type": "image", "effects": [e]})
        asked = []
        ed.itemRequested.connect(lambda *x: asked.append(x[1:]))
        it = ed.view.items_by_id[m]
        self.assertEqual(it.pill, ["src", "i2"])
        self.assertEqual(sorted(sk for _l, _a, to, sk, _o in ed.view.link_items if to == m), ["i2", "src"])     # (both links are drawn)
        socks = dict(it.sockets())
        self.assertEqual(list(socks), ["src", "i2", node_style.GHOST_ITEM])                  # (a place for each link, one more for the next)
        self.assertLess(socks["src"].y(), socks["i2"].y())
        self.assertLess(socks["i2"].y(), socks[node_style.GHOST_ITEM].y())
        string = node_style.SOCKET_COLORS["string"]                                          # (the colour of what the list holds, a square)
        self.assertEqual([it.in_colour("src"), it.out_colour(""), ed.view.items_by_id[item].in_colour("param:items"),
                          ed.view.items_by_id[item].out_colour("")], [string] * 4)
        self.assertEqual([it.sock_shape_of(out=""), ed.view.items_by_id[item].sock_shape_of(sock="param:items"),
                          ed.view.items_by_id[item].sock_shape_of(out="")], ["list", "list", "single"])
        ed.drop_link(a, "", None, ("in", m, node_style.GHOST_ITEM), socks[node_style.GHOST_ITEM], None)       # (a new link: the last item)
        ed.drop_link(a, "", None, ("in", m, "i2"), socks["i2"], None)                                         # (let go on a link's place: before it)
        ed.drop_link(b, "", (m, "i2"), ("in", m, "src"), socks["src"], None)                                  # (its own link dragged to the top)
        ed.drop_link(b, "", (m, "i2"), ("in", m, "i2"), socks["i2"], None)                                    # (let go where it was: nothing)
        ed.drop_link(a, "", (item, "param:items"), ("in", m, node_style.GHOST_ITEM), socks[node_style.GHOST_ITEM], None)
        self.assertEqual(asked, [(m, "insert", "", "", a, ""), (m, "insert", "", "1", a, ""), (m, "place", "i2", "0", "", ""),
                                 (m, "insert", item + "\x1fparam:items", "", a, "")])
        ed.grab()


class PictureListTests(unittest.TestCase):
    """A 列表 of pictures in a node effect: the evaluator of pictures reads the item asked for (the others are not drawn)."""

    def run_graph(self, g, params, rgba=(200, 0, 0, 255)):
        import numpy as np
        try:
            eng = fx.Engine()
        except fx.FilterError as exc:
            raise unittest.SkipTest(str(exc))
        pool = ng.Pool(eng)
        with eng.ctx:
            src = eng.ctx.texture((8, 8), 4, np.tile(np.array(rgba, np.uint8), (8, 8, 1)).tobytes())
            errors = []
            tex, owner = ng.evaluate(eng, g, params, src, 8, 8, pool.alloc, pool.free, errors=errors)
            out = ng.read_rgba8(tex).copy()
            if owner is not None:
                pool.free(owner)
        self.assertEqual(errors, [])
        return tuple(int(x) for x in out[4, 4])

    def graph(self):
        g = ng.new_graph()
        g["links"] = []
        add = lambda name: ng.add_node(g, {"type": ng.FILTER, "ref": name})
        inv, m, item, bend = add("builtin:invert"), add(N + "list_make"), add(N + "list_item"), ng.add_node(g, {"type": ng.REROUTE})
        ng.connect(g, "input", inv, "src")
        ng.connect(g, "input", m, "src")                                 # (item 0: the clip's picture; item 1: it inverted)
        ng.connect(g, inv, m, "i2")
        ng.connect(g, m, item, "param:items")
        return g, m, item, bend, inv

    def test_the_item_asked_for_is_the_picture_drawn(self):
        g, m, item, bend, inv = self.graph()
        ng.connect(g, item, bend, "src")                                 # (through a bend)
        ng.connect(g, bend, "output", "src")
        params = ng.default_params(g)
        self.assertEqual(validate.errors(g), [])
        rd = validate.reader(g)
        self.assertEqual((rd.items(m)[0], rd.source(item, "")[1].kind), (K.IMAGE, K.IMAGE))
        first = self.run_graph(g, {**params, item + ".index": 0})
        second = self.run_graph(g, {**params, item + ".index": 1})
        self.assertEqual(first, (200, 0, 0, 255))
        self.assertNotEqual(second, first)
        self.assertGreater(second[1], 200)                               # (inverted: green and blue full)
        self.assertEqual(self.run_graph(g, {**params, item + ".index": 7})[3], 0)      # (no such item: an empty picture)
        self.assertEqual(self.run_graph(g, {**params, item + ".index": 7, item + ".wrap": True}), second)

    def test_the_list_itself_is_its_first_picture_and_a_number_reads_it(self):
        g, m, item, bend, inv = self.graph()
        rev = ng.add_node(g, {"type": ng.FILTER, "ref": N + "list_reverse"})
        ng.connect(g, m, rev, "param:items")
        ng.connect(g, rev, "output", "src")                              # (the reversed list: the inverted picture first)
        params = ng.default_params(g)
        self.assertEqual(validate.errors(g), [])
        self.assertGreater(self.run_graph(g, params)[1], 200)
        ng.connect(g, m, "output", "src")
        self.assertEqual(self.run_graph(g, params), (200, 0, 0, 255))
        w = ng.add_node(g, {"type": ng.STRING, "value": "x"})            # (words are no picture: a wrong link)
        words = ng.add_node(g, {"type": ng.FILTER, "ref": N + "list_make"})
        ng.connect(g, w, words, "src")
        ng.connect(g, words, "output", "src")
        self.assertEqual([p.message for p in validate.errors(g)], ["字串的列表不能接到圖像"])


if __name__ == "__main__":
    unittest.main()
