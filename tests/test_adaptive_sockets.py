"""Sockets that take the kind of what is linked in (the user's choices, 2026-12-16): 切換 / 索引切換 / 選單切換 take anything into
each input and keep each one's own kind (the output: the one picked); a 迴圈區域's two ends follow what goes into either; 數學 and
多輸入統計 take a picture's colour when one is linked; 取第幾項 with no list is an item of anything; a 混合's 資料型態 follows what is
linked into A or B. With nothing linked, such a socket has the colour of one that takes anything (格式化字串's)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NODE_GL", "0")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, fx, nodegraph as ng, project, render  # noqa: E402
from kiasecut.nodegraph import kinds as K, validate, values  # noqa: E402
from kiasecut.ui.node_editor import NodeEditor  # noqa: E402
from kiasecut.ui.node_style import SOCKET_COLORS  # noqa: E402

APP = QApplication.instance() or QApplication([])
N = "builtin:nodes/"
ANYTHING = SOCKET_COLORS["other"]


def editor(build):
    e = fx.new_effect(fx.GRAPH, "e1")
    made = build(e)
    e["params"].update({k: v for k, v in ng.default_params(e["graph"]).items() if k not in e["params"]})
    ed = NodeEditor()
    ed.resize(900, 500)
    ed.show()
    ed.show_clip({"id": "c1", "type": "image", "effects": [e]})
    APP.processEvents()
    return ed, e, made


class SwitchTests(unittest.TestCase):
    def test_each_input_keeps_its_own_kind_and_the_output_is_the_one_picked(self):
        def build(e):
            g = e["graph"]
            return {"sw": ng.add_node(g, {"type": ng.FILTER, "ref": N + "switch"}, 0, 0),
                    "s": ng.add_node(g, {"type": ng.STRING, "value": "真的"}, -300, 0),
                    "v": ng.add_node(g, {"type": ng.FILTER, "ref": N + "value"}, -300, 200)}
        ed, e, m = editor(build)
        it = ed.view.items_by_id[m["sw"]]
        self.assertEqual([it.in_colour("src"), it.in_colour("yes"), it.out_colour("")], [ANYTHING] * 3)
        ng.connect(ed.graph, m["v"], m["sw"], "src")
        ng.connect(ed.graph, m["s"], m["sw"], "yes")
        ed.view.colour_links()
        self.assertEqual([it.in_colour("src"), it.in_colour("yes")], [SOCKET_COLORS["float"], SOCKET_COLORS["string"]])
        self.assertEqual(it.out_colour(""), SOCKET_COLORS["float"])              # (開關 off: 假)
        ed.params[ng.param_key(m["sw"], "use_true")] = True
        self.assertEqual(it.out_colour(""), SOCKET_COLORS["string"])             # (on: 真)
        self.assertEqual(ed.view.items_by_id[m["sw"]].in_colour("param:use_true"), SOCKET_COLORS["bool"])   # (its own setting stays what it is)

    def test_a_switchs_output_is_called_output(self):
        for ref in ng.SWITCH_REFS:
            node = {"type": ng.FILTER, "ref": ref}
            outs = [s for s in ng.nodetypes.of(node).outputs(node) if not s.name.startswith("sel_")]
            self.assertEqual([s.label for s in outs], ["輸出"], ref)

    def test_words_go_through_a_switch_into_a_text(self):
        g = ng.new_graph()
        e = {"id": "e1", "graph": g, "params": {}, "sources": {}}
        sw = ng.add_node(g, {"type": ng.FILTER, "ref": N + "switch"})
        s = ng.add_node(g, {"type": ng.STRING, "value": "哈囉"})
        text = ng.add_node(g, {"type": ng.SOURCE, "kind": "text"})
        e["params"].update(ng.default_params(g))
        e["params"][ng.param_key(sw, "use_true")] = True
        ng.connect(g, s, sw, "yes")
        ng.connect(g, sw, text, ng.TEXT_SOCKET)
        self.assertEqual(validate.errors(g), [])
        got = values.Values(render.Renderer(), e, ng.flatten(g), 0, (1920, 1080), 30.0).out(sw, "")
        self.assertEqual(got, (K.STRING, "哈囉"))

    def test_inputs_of_different_kinds_are_checked_each_where_the_output_goes(self):
        g = ng.new_graph()
        sw = ng.add_node(g, {"type": ng.FILTER, "ref": N + "switch"})
        s, v = ng.add_node(g, {"type": ng.STRING, "value": "x"}), ng.add_node(g, {"type": ng.FILTER, "ref": N + "value"})
        text = ng.add_node(g, {"type": ng.SOURCE, "kind": "text"})
        ng.connect(g, v, sw, "src")
        ng.connect(g, s, sw, "yes")
        ng.connect(g, sw, text, ng.TEXT_SOCKET)
        self.assertIsNone(validate.why(g, sw, text, ng.TEXT_SOCKET))           # (a number and words both go into words)
        ng.connect(g, "input", sw, "src")
        self.assertIsNotNone(validate.why(g, sw, text, ng.TEXT_SOCKET))        # (a picture does not)


class OtherNodeTests(unittest.TestCase):
    def test_a_loop_zone_follows_what_goes_into_either_end(self):
        def build(e):
            g = e["graph"]
            a, b = ng.add_zone(g, {"type": ng.FILTER, "ref": ng.LOOP_IN}, 0, 200)
            return {"a": a, "b": b, "s": ng.add_node(g, {"type": ng.STRING, "value": "x"}, -200, 200)}
        ed, e, m = editor(build)
        a, b = ed.view.items_by_id[m["a"]], ed.view.items_by_id[m["b"]]
        ng.connect(ed.graph, m["s"], m["b"], "src")                             # (into the output's 結果 only)
        ed.view.colour_links()
        self.assertEqual([a.in_colour("src"), a.out_colour("prev"), b.out_colour("")], [SOCKET_COLORS["string"]] * 3)

    def test_math_and_stats_take_a_pictures_colour(self):
        def build(e):
            g = e["graph"]
            return {"m": ng.add_node(g, {"type": ng.FILTER, "ref": N + "math"}, 0, 0),
                    "st": ng.add_node(g, {"type": ng.FILTER, "ref": N + "stats"}, 0, 300)}
        ed, e, m = editor(build)
        mi, si = ed.view.items_by_id[m["m"]], ed.view.items_by_id[m["st"]]
        self.assertEqual([mi.in_colour("src"), mi.out_colour("")], [SOCKET_COLORS["float"]] * 2)
        ng.connect(ed.graph, "input", m["m"], "src")
        ng.connect(ed.graph, "input", m["st"], "src")
        ed.view.colour_links()
        self.assertEqual([mi.in_colour("src"), mi.out_colour(""), si.in_colour("src"), si.out_colour("")], [SOCKET_COLORS["image"]] * 4)

    def test_an_item_of_no_list_is_an_item_of_anything(self):
        def build(e):
            return {"i": ng.add_node(e["graph"], {"type": ng.FILTER, "ref": N + "list_item"}, 0, 0)}
        ed, e, m = editor(build)
        self.assertEqual(ed.view.items_by_id[m["i"]].out_colour(""), ANYTHING)

    def test_a_mix_takes_the_type_of_what_is_linked_in(self):
        p = project.new(320, 180, 30)
        p["tracks"].append({"id": "vid", "kind": "video", "name": "V", "clips": [
            {"id": "pic", "type": "image", "name": "g", "start_us": 0, "duration_us": 1_000_000, "source_start_us": 0,
             "media": {"path": "g.png", "width": 320, "height": 180},
             "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}]})
        eid = edit.add_effect(p, "pic", fx.GRAPH)["id"]
        mix = edit.add_graph_node(p, "pic", eid, {"type": ng.FILTER, "ref": N + "mix"})
        vec = edit.add_graph_node(p, "pic", eid, {"type": ng.FILTER, "ref": N + "vector"})
        num = edit.add_graph_node(p, "pic", eid, {"type": ng.FILTER, "ref": N + "value"})
        e = edit.find(p, "pic")[1]["effects"][0]
        key = ng.param_key(mix, "data_type")
        edit.connect_graph(p, "pic", eid, vec, mix, "src")
        self.assertEqual(e["params"][key], "向量")
        edit.connect_graph(p, "pic", eid, num, mix, "b")
        self.assertEqual(e["params"][key], "浮點")
        edit.connect_graph(p, "pic", eid, "input", mix, "src")
        self.assertEqual(e["params"][key], "顏色")
        edit.connect_graph(p, "pic", eid, num, mix, "param:fac")                 # (the factor decides nothing)
        self.assertEqual(e["params"][key], "顏色")


if __name__ == "__main__":
    unittest.main()
