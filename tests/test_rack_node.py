"""全局參數 node (valuenodes.py): a value of the global parameter rack in a node graph - numbers, vectors (and their X, Y), colours,
words; an LFO's or a 動態追蹤's value as the renderer works it out for the frame; the add menu lists the project's parameters."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, fx, lfo, nodegraph as ng, nodemenu, rack, render  # noqa: E402
from kiasecut.nodegraph import kinds as K, validate, valuenodes, values  # noqa: E402

APP = QApplication.instance() or QApplication([])
N = fx.BUILTIN + "nodes/"


class RackNode(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from test_edit import proj
        self.p = p = proj()
        edit.add_rack_param(p, "speed", 2.5)
        edit.add_rack_param(p, "where", [10.0, -20.0], "vec2")
        edit.add_rack_param(p, "tint", [1.0, 0.5, 0.0, 1.0], "color")
        edit.add_rack_param(p, "label", "嗨", "text")
        wob = edit.add_rack_param(p, "wobble", 0.0)
        edit.set_rack_lfo(p, wob["id"], lfo.make(offset=1.0))
        self.e = edit.add_effect(p, "c1", fx.GRAPH)

    def node(self, name, kind=None):
        node = {"type": "filter", "ref": N + "rack_value"}
        if name is not None:
            node.update(value=name, kind=kind or rack.kind_of(rack.by_name(self.p, name) or {}))
        return edit.add_graph_node(self.p, "c1", self.e["id"], node)

    def at(self, t_us):
        r = render.Renderer()
        r.root = self.p
        r.names = rack.values(self.p, t_us)
        return values.Values(r, self.e, ng.flatten(self.e["graph"]), t_us, (1920, 1080), 30.0)

    def outs(self, nid):
        return [o for o, _l in ng.outputs(self.e["graph"]["nodes"][nid])]

    def test_only_the_kind_of_the_parameter_shows(self):
        n, v, c, s, blank = self.node("speed"), self.node("where"), self.node("tint"), self.node("label"), self.node(None)
        self.assertEqual([self.outs(x) for x in (n, v, c, s, blank)], [[""], ["", "x", "y"], [""], [""], [""]])
        g = self.e["graph"]
        from kiasecut.nodegraph import nodetypes
        kind = lambda nid, out="": nodetypes.output_socket(g, nid, out).kind
        self.assertEqual([kind(v), kind(v, "x"), kind(c), kind(s), kind(blank)], [K.VEC2, K.FLOAT, K.COLOR, K.STRING, K.FLOAT])
        self.assertEqual(validate.errors(g), [])

    def test_values(self):
        n, v, c, s, blank = self.node("speed"), self.node("where"), self.node("tint"), self.node("label"), self.node(None)
        x = self.at(0)
        self.assertEqual(x.out(n), (K.FLOAT, 2.5))
        self.assertEqual(x.out(v), (K.VEC2, [10.0, -20.0]))
        self.assertEqual((x.out(v, "x"), x.out(v, "y")), ((K.FLOAT, 10.0), (K.FLOAT, -20.0)))
        self.assertEqual(x.out(c), (K.COLOR, [1.0, 0.5, 0.0, 1.0]))
        self.assertEqual(x.out(s), (K.STRING, "嗨"))
        self.assertEqual(x.out(blank), (K.FLOAT, 0.0))
        gone = self.node("nothing", "vec2")
        self.assertEqual(self.at(0).out(gone), (K.VEC2, [0.0, 0.0]))

    def test_it_moves_with_the_frame(self):
        w = self.node("wobble")
        got = {self.at(t).out(w)[1] for t in (0, 250_000, 500_000, 750_000)}
        self.assertGreater(len(got), 1)

    def test_nothing_drawing_it_gives_nothing(self):
        n = self.node("speed")
        x = values.Values(None, self.e, ng.flatten(self.e["graph"]), 0, (1920, 1080), 30.0)
        self.assertEqual(x.out(n), (K.FLOAT, 0.0))

    def test_choosing_another_parameter_drops_links_of_outputs_gone(self):
        v = self.node("where")
        m = edit.add_graph_node(self.p, "c1", self.e["id"], {"type": "filter", "ref": N + "math"})
        edit.connect_graph(self.p, "c1", self.e["id"], v, m, "src", "y")
        self.assertEqual(len([l for l in self.e["graph"]["links"] if l["from"] == v]), 1)
        edit.set_graph_rack(self.p, "c1", self.e["id"], v, "speed", "number")
        self.assertEqual(self.outs(v), [""])
        self.assertEqual([l for l in self.e["graph"]["links"] if l["from"] == v], [])
        with self.assertRaises(edit.EditError):
            edit.set_graph_rack(self.p, "c1", self.e["id"], m, "speed", "number")

    def test_renaming_the_parameter_follows(self):
        v = self.node("where")
        edit.rename_rack_param(self.p, rack.by_name(self.p, "where")["id"], "there")
        self.assertEqual(self.e["graph"]["nodes"][v]["value"], "there")
        self.assertEqual(self.at(0).out(v), (K.VEC2, [10.0, -20.0]))

    def test_in_the_menus(self):
        self.assertIn(valuenodes.RACK_REF, nodemenu.placed(nodemenu.ROOT + nodemenu.AFTER))
        self.assertIn(valuenodes.RACK_REF, nodemenu.placed(nodemenu.PATH_ROOT))
        self.assertIn(N + "time", nodemenu.placed(nodemenu.PATH_ROOT))         # (the 場景 menu stays in a 路徑效果's)

    def test_the_add_menu_lists_the_parameters(self):
        from kiasecut.ui.node_editor import NodeEditor
        ed = NodeEditor()
        ed.rack_source = lambda: [("speed", "number"), ("where", "vec2")]
        picked = []
        menu, box = ed._add_menu_build(lambda node: picked.append(node))

        def every(m):
            for a in m.actions():
                yield a
                if a.menu() is not None:
                    yield from every(a.menu())
        found = [a for a in every(menu) if a.text() == "where"]
        self.assertTrue(found)
        found[0].trigger()
        self.assertEqual(picked[-1], {"type": "filter", "ref": valuenodes.RACK_REF, "value": "where", "kind": "vec2"})


class StillSpans(unittest.TestCase):
    def test_a_node_effect_reading_the_rack_or_the_time_moves(self):
        from kiasecut import stillspans
        for ref in valuenodes.TIMED_REFS:
            e = {"id": "e1", "filter": fx.GRAPH, "params": {}, "graph": {"nodes": {"n1": {"type": "filter", "ref": ref}}, "links": []}}
            self.assertFalse(stillspans._effect_still(e), ref)


if __name__ == "__main__":
    unittest.main()
