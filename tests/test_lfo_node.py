"""The LFO node (nodegraph.LFO): a number swinging along lfo.py's wave, worked out on the CPU like the other number nodes; its
時間 input takes the seconds (unlinked: the clip's time). Edited with the LFO dialog from the node editor."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, fx, lfo, nodegraph as ng, nodemenu, render  # noqa: E402
from test_edit import proj  # noqa: E402

APP = QApplication.instance() or QApplication([])


def flat(items):
    for it in items:
        if isinstance(it, tuple) and it[0] == "menu":
            yield from flat(it[2])
        else:
            yield it


class LfoNodeTests(unittest.TestCase):
    def setUp(self):
        self.p = proj()
        self.eff = edit.add_effect(self.p, "c1", fx.GRAPH)
        self.nid = edit.add_graph_node(self.p, "c1", self.eff["id"], {"type": ng.LFO})
        self.r = render.Renderer.__new__(render.Renderer)

    def number(self, t_us):
        return self.r.number_of(self.eff, self.eff["graph"], self.nid, t_us, (100, 100), 30)

    def test_a_new_lfo_is_a_number_node_with_a_time_input(self):
        node = self.eff["graph"]["nodes"][self.nid]
        self.assertEqual(node["lfo"], lfo.make())
        self.assertTrue(ng.is_number_node(node))
        self.assertEqual((ng.sockets(node), ng.outputs(node)), ([(ng.LFO_TIME, "時間")], [("", "數值")]))
        self.assertEqual(ng.socket_kind(self.eff["graph"], self.nid, ng.LFO_TIME), "float")
        self.assertEqual(ng.output_shape(self.eff["graph"], self.nid), "single")

    def test_it_swings_with_the_clip_time(self):
        edit.set_graph_lfo(self.p, "c1", self.eff["id"], self.nid, lfo.make(rate=1.0, amp=2.0, offset=1.0))
        self.assertAlmostEqual(self.number(0), 1.0)
        self.assertAlmostEqual(self.number(250_000), 3.0)
        self.assertAlmostEqual(self.number(750_000), -1.0)

    def test_a_number_linked_into_time_is_the_seconds(self):
        v = edit.add_graph_node(self.p, "c1", self.eff["id"], {"type": ng.FILTER, "ref": "builtin:nodes/value"})
        self.eff["params"][ng.param_key(v, "value")] = 0.25
        edit.connect_graph(self.p, "c1", self.eff["id"], v, self.nid, ng.LFO_TIME)
        self.assertAlmostEqual(self.number(0), 1.0)                  # (a quarter of a 1 Hz sine, at any clip time)
        self.assertAlmostEqual(self.number(500_000), 1.0)

    def test_scene_time_frames_or_seconds(self):
        st = edit.add_graph_node(self.p, "c1", self.eff["id"], {"type": ng.FILTER, "ref": "builtin:nodes/time"})
        edit.connect_graph(self.p, "c1", self.eff["id"], st, self.nid, ng.LFO_TIME, "seconds")
        self.assertAlmostEqual(self.number(250_000), 1.0)
        edit.connect_graph(self.p, "c1", self.eff["id"], st, self.nid, ng.LFO_TIME, "frame")
        self.assertAlmostEqual(self.number(250_000 / 30), 1.0)         # (frame 0.25 at 30 fps is a quarter second read as 0.25)

    def test_scene_time_clip_progress(self):
        """片段進度 is the number the wave is read at, where the clip's length is known (it used to give the seconds)."""
        st = edit.add_graph_node(self.p, "c1", self.eff["id"], {"type": ng.FILTER, "ref": "builtin:nodes/time"})
        edit.connect_graph(self.p, "c1", self.eff["id"], st, self.nid, ng.LFO_TIME, "progress")
        with self.r.clip_lasting(2_000_000):
            self.assertAlmostEqual(self.number(500_000), 1.0)         # (a quarter of the way: a quarter of a 1 Hz sine)

    def test_it_feeds_the_picture_graph_as_a_constant(self):
        edit.set_graph_lfo(self.p, "c1", self.eff["id"], self.nid, lfo.make(rate=1.0))
        hear = self.r.hearing(self.eff, 250_000, (100, 100), 30)
        params = dict(self.eff["params"])
        g = ng.graph._measured(self.eff["graph"], params, hear, None)
        self.assertEqual(g["nodes"][self.nid]["ref"], ng.CONSTANTS["float"])
        self.assertAlmostEqual(params[ng.param_key(self.nid, "value")], 1.0)

    def test_a_wrong_wave_is_refused_and_only_an_lfo_takes_one(self):
        with self.assertRaises(edit.EditError):
            edit.set_graph_lfo(self.p, "c1", self.eff["id"], self.nid, dict(lfo.make(), wave="nope"))
        v = edit.add_graph_node(self.p, "c1", self.eff["id"], {"type": ng.FILTER, "ref": "builtin:nodes/value"})
        with self.assertRaises(edit.EditError):
            edit.set_graph_lfo(self.p, "c1", self.eff["id"], v, lfo.make())

    def test_the_add_menus_have_it(self):
        for root in (nodemenu.ROOT, nodemenu.PATH_ROOT):
            self.assertTrue(any(isinstance(it, tuple) and it[0] == "node" and it[2].get("type") == ng.LFO for it in flat(root)))


class LfoNodeEditorTests(unittest.TestCase):
    def test_the_box_draws_its_wave_and_the_dialog_edits_it(self):
        from test_node_editor import clip_with
        from kiasecut.ui.node_editor import NodeEditor

        def build(e):
            ng.add_node(e["graph"], {"type": ng.LFO, "lfo": lfo.make()}, 0, 0)
        ed = NodeEditor()
        ed.resize(600, 400)
        ed.show()
        ed.show_clip(clip_with(build))
        APP.processEvents()
        it = ed.view.items_by_id["lfo1"]
        self.assertEqual([r["kind"] for r in it.rows], ["out", "image", "lfowave"])
        self.assertIn("編輯 LFO…", [a[0] for a in ed.node_menu_actions(["lfo1"]) if a])
        got = []
        ed.lfoEdited.connect(lambda *a: got.append(a))
        with mock.patch("kiasecut.ui.lfodialog.ask_lfo", return_value=lfo.make(wave="square")):
            ed.edit_lfo("lfo1")
        self.assertEqual(got, [("e1", "lfo1", lfo.make(wave="square"))])
        ed.close()


if __name__ == "__main__":
    unittest.main()
