"""文字節點 in the window (ui/text_nodes.py): the button and the switch in the inspector, the text's graph in the node editor."""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, fx, nodegraph as ng, project, textnodes, textvars  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402

APP = QApplication.instance() or QApplication([])
N = "builtin:nodes/"
S = 1_000_000


def wait(s=0.15):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.005)


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = w = MainWindow()
        w.resize(1500, 950)
        w.show()

    @classmethod
    def tearDownClass(cls):
        cls.win.dirty = False
        cls.win.close()

    def setUp(self):
        p = project.new(640, 360, fps=30.0)
        self.id = edit.add_text(p, 0, "REC ")["id"]
        self.other = edit.add_text(p, 0, "別的")["id"]
        edit.add_text_var(p, self.id, "number")
        self.win.dirty = False
        self.win.set_project(project.link(p))
        self.pick(self.id)

    def pick(self, *ids):
        self.win.timeline.set_selection(set(ids), ids[0])
        wait()
        self.win.show_selection_props()

    @property
    def row(self):
        return self.win.text_nodes

    @property
    def clip(self):
        return edit.find(self.win.container(), self.id)[1]

    def shown(self, t=0):
        return textvars.clip_spec(self.clip, t, (), 30.0)["content"]

    def add(self, **node):
        before = set(self.graph()["nodes"])
        self.win.nodes.addRequested.emit(self.win.nodes.eid, dict(node, drop=True), 0.0, 0.0)
        return next(iter(set(self.graph()["nodes"]) - before))

    def graph(self):
        return textnodes.of(self.clip["text"])["graph"]

    def link(self, a, b, socket="src", out=""):
        self.win.nodes.connectRequested.emit(self.win.nodes.eid, a, b, socket, out)

    def test_rec_with_the_time(self):
        self.assertFalse(self.row.button.isChecked() or self.row.switch.isChecked())
        self.row.button.click()
        wait()
        nd = self.win.nodes
        self.assertTrue(self.row.button.isChecked() and self.row.switch.isChecked() and nd.view.isVisibleTo(nd))
        self.assertEqual((nd.eid, self.shown()), (textnodes.of(self.clip["text"])["id"], "REC "))
        self.assertEqual([nd.view.items_by_id[i].title for i in ("input", "output")], ["原始內容", "輸出"])
        t, f = self.add(type=ng.FILTER, ref=N + "time"), self.add(type=ng.FILTER, ref=N + "str_time")
        j = self.add(type=ng.FILTER, ref=N + "str_join")
        nd.paramEdited.emit(nd.eid, f + ".style", "自己打")
        self.link(t, f, "param:seconds", "seconds")
        self.link("input", j)
        self.link(f, j, "i2")
        self.link(j, "output")
        self.assertEqual([self.shown(0), self.shown(S)], ["REC 00:00", "REC 00:01"])
        self.row.switch.click()
        wait()
        self.assertEqual((self.shown(S), self.row.button.isChecked()), ("REC ", False))
        self.assertEqual(edit.graph_effects(self.clip), [])
        self.row.button.click()
        wait()
        self.assertEqual((self.shown(S), len(self.graph()["nodes"])), ("REC 00:01", 5))
        for want in ("REC ", "REC 00:01"):                   # (each press one step to take back)
            self.win.do_undo()
            wait()
            self.assertEqual(self.shown(S), want)

    def test_a_press_while_they_are_on_only_opens(self):
        self.row.switch.click()
        steps = len(self.win.history.undo_stack)
        self.row.button.click()
        wait()
        self.assertEqual((len(self.win.history.undo_stack), self.row.button.isChecked()), (steps, True))
        self.assertEqual(self.win.nodes.eid, textnodes.of(self.clip["text"])["id"])

    def test_the_variables_are_a_node(self):
        self.row.button.click()
        wait()
        v = self.add(type=ng.PARAMS)
        wait()
        item = self.win.nodes.view.items_by_id[v]
        self.assertEqual((item.title, [r["shown"] for r in item.rows]), ("變數", ["value"]))       # (no row to make one here)
        self.link(v, "output", "src", "value")
        self.win.apply("x", lambda lvl: edit.set_text_var(lvl, self.id, "value", new_name="次數"))
        self.win.show_selection_props()
        self.assertEqual([r["shown"] for r in self.win.nodes.view.items_by_id[v].rows], ["次數"])
        self.assertEqual(self.shown(), "0")
        f = self.add(type=ng.FILTER, ref=N + "str_pad")
        self.win.nodes.addFeedingRequested.emit(self.win.nodes.eid, {"type": ng.PARAMS, "out": "次數"}, 0.0, 0.0, f, "param:text")
        self.assertTrue(any(l["to"] == f and l.get("out") == "次數" for l in self.graph()["links"]))

    def test_only_what_works_there_is_offered(self):
        self.row.button.click()
        wait()
        nd = self.win.nodes
        menu, box = nd._add_menu_build(lambda n: None)
        offered = [e[2] for e in box.entries]
        self.assertTrue(offered)
        self.assertGreater(len(menu.actions()), 5)
        self.assertTrue(all(textnodes.allows(n) for n in offered))
        self.assertFalse(any(b.isEnabled() for b in (nd.panel_btn, nd.save_btn, nd.group_btn, nd.thumb_btn)))
        self.assertFalse(nd.panel.isVisibleTo(nd))
        self.pick(self.other)
        self.win.add_effects_to([self.other], [fx.GRAPH])
        self.win.show_selection_props()
        self.assertTrue(nd.panel_btn.isEnabled())

    def test_the_line_says_what_the_frame_shows(self):
        line = lambda: (self.row.line.words, self.row.line.bad)
        self.assertFalse(self.row.line.isVisibleTo(self.win.inspector))
        self.row.button.click()
        wait()
        self.assertTrue(self.row.line.isVisibleTo(self.win.inspector))
        self.assertEqual(line(), ("REC ", False))
        t = self.add(type=ng.FILTER, ref=N + "time")
        self.link(t, "output", "src", "frame")
        for frame in (7, 31):
            self.win.seek(frame)
            wait(0.3)
            self.assertEqual(line(), (str(frame), False))
        self.win.nodes.disconnectRequested.emit(self.win.nodes.eid, "output", "src")
        wait()
        self.assertEqual(line(), ("輸出沒有接東西", True))
        self.assertEqual(self.shown(), "REC ")
        self.row.switch.click()
        wait()
        self.assertFalse(self.row.line.isVisibleTo(self.win.inspector))

    def test_a_node_in_the_preview(self):
        """Ctrl + Shift + click: the node's own words, the next output, then the text's again."""
        self.row.button.click()
        wait()
        nd = self.win.nodes
        t = self.add(type=ng.FILTER, ref=N + "time")
        self.win.seek(30)
        wait(0.3)
        for want in ("30", "1"):
            nd.view_node(t)
            wait()
            self.assertEqual(self.row.line.words, want)
        self.assertEqual(self.shown(S), "REC ")
        v = self.add(type=ng.PARAMS)
        nd.view_node(v)
        wait()
        self.assertEqual(self.row.line.words, "0")
        self.assertFalse(nd.grab().isNull())                                     # (the mark on the node is drawn)
        nd.view_node(v)
        wait()
        self.assertEqual(self.row.line.words, "REC ")

    def test_the_line_with_words_from_a_global_parameter(self):
        self.row.button.click()
        self.win.apply("x", lambda lvl: edit.find(lvl, self.id)[1].update(expr={"tvar:value.value": "7"}))
        v = self.add(type=ng.PARAMS)
        self.link(v, "output", "src", "value")
        wait()
        self.assertEqual(self.row.line.words, "7")

    def test_the_row_is_the_shown_text_s(self):
        """The inspector shows a form it made before: the row in it is the one that says how this text is."""
        self.row.switch.click()
        wait()
        first = self.row.button
        self.pick(self.other)                                   # (no variables: another form)
        self.assertFalse(self.row.button.isChecked())
        self.pick(self.id)
        self.assertTrue(self.row.button.isChecked() and self.row.button.isVisibleTo(self.win.inspector))
        self.assertIsNotNone(first)

    def test_several_texts(self):
        self.pick(self.id, self.other)
        self.assertFalse(self.row.button.isEnabled() or self.row.switch.isEnabled())
        self.pick(self.id)
        self.assertTrue(self.row.button.isEnabled())


if __name__ == "__main__":
    unittest.main()
