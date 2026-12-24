"""文字節點 (textnodes.py): a text's words through a node graph of its own."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, fx, nodegraph as ng, nodemenu, project, render, renderexport, stillspans, textlayout, textnodes, textvars  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402
from kiasecut.nodegraph import kinds as K  # noqa: E402

APP = QApplication.instance() or QApplication([])
try:
    FFMPEG = find_ffmpeg()
except Exception:
    FFMPEG = None
N = "builtin:nodes/"
S = 1_000_000


class Case(unittest.TestCase):
    """A 5 s text at 30 fps with its nodes on: the words straight through."""
    CONTENT, VARS = "REC ", ()

    def setUp(self):
        self.p = project.new(640, 360, fps=30.0)
        self.c = edit.add_text(self.p, 0, self.CONTENT)
        self.c["duration_us"] = 5 * S
        self.tx = self.c["text"]
        if self.VARS:
            self.tx["vars"] = [dict(v) for v in self.VARS]
        self.tx["nodes"] = textnodes.new("e1")
        self.g = self.tx["nodes"]["graph"]

    def add(self, name=None, **node):
        nid = ng.add_node(self.g, {"type": ng.FILTER, "ref": N + name} if name else node)
        for k, v in ng.default_params(self.g).items():
            self.tx["nodes"]["params"].setdefault(k, v)
        return nid

    def set(self, nid, **values):
        for k, v in values.items():
            self.tx["nodes"]["params"][ng.param_key(nid, k)] = v

    def link(self, a, b, socket="src", out=None):
        if out and self.g["nodes"][a]["type"] == ng.PARAMS:
            self.g["exposed"] = textnodes.exposed_of(self.tx)
        ng.connect(self.g, a, b, socket, out)

    def shown(self, t=0, fps=30.0):
        return textvars.clip_spec(self.c, t, render.TEXT_FIELDS, fps)["content"]

    def why(self, t=0):
        return textnodes.result(self.tx, "x", t, 30.0, self.c["duration_us"])[1]

    def at_frames(self, *frames, fps=30.0):
        return [self.shown(int(f / fps * S), fps) for f in frames]


class WordsTests(Case):
    def test_straight_through_changes_nothing(self):
        spec = textvars.clip_spec(self.c, 0, render.TEXT_FIELDS)
        off = {k: v for k, v in self.tx.items() if k != "nodes"}
        self.assertEqual(spec, textvars.spec_at(off, 0, render.TEXT_FIELDS))

    def test_rec_and_the_time(self):
        t, f, j = self.add("time"), self.add("str_time"), self.add("str_join")
        self.set(f, style="自己打", shape="mm:ss")
        self.link(t, f, "param:seconds", "seconds")
        self.link("input", j)
        self.link(f, j, "i2")
        self.link(j, "output")
        self.assertEqual(self.at_frames(0, 29, 30, 60), ["REC 00:00", "REC 00:00", "REC 00:01", "REC 00:02"])
        self.tx["nodes"]["on"] = False
        self.assertEqual(self.at_frames(0, 60), ["REC ", "REC "])
        self.tx["nodes"]["on"] = True
        self.assertEqual(self.at_frames(60), ["REC 00:02"])

    def test_a_typewriter(self):
        self.tx["content"] = "一二三四五"
        t, cut = self.add("time"), self.add("str_slice")
        self.link("input", cut, "param:text")
        self.link(t, cut, "param:count", "frame")
        self.link(cut, "output")
        for fps in (30.0, 24000 / 1001, 60.0):
            self.assertEqual([len(w) for w in self.at_frames(*range(8), fps=fps)], [0, 1, 2, 3, 4, 5, 5, 5])

    def test_words_of_its_own_and_how_far_the_clip_is(self):
        t = self.add("time")
        self.link(t, "output", "src", "progress")
        self.assertEqual([self.shown(0), self.shown(2_500_000)], ["0", "0.5"])

    def test_words_being_typed_show_as_typed(self):
        up = self.add("str_case")
        self.link("input", up, "param:text")
        self.link(up, "output")
        self.tx["content"] = "abc"
        self.assertEqual(self.shown(), "ABC")
        self.tx["editing"] = {"caret": 1}
        self.assertEqual(self.shown(), "abc")

    def test_a_muted_node_lets_the_words_through(self):
        cut = self.add("str_slice")
        self.set(cut, count=1)
        self.link("input", cut, "param:text")
        self.link(cut, "output")
        self.assertEqual(self.shown(), "R")
        self.g["nodes"][cut]["mute"] = True
        self.assertEqual(self.shown(), "REC ")


class BrokenTests(Case):
    def test_nothing_on_the_output(self):
        self.assertEqual(self.why(), "")
        ng.disconnect(self.g, "output", "src")
        self.assertEqual((self.shown(), bool(self.why())), ("REC ", True))

    def test_a_picture_and_words_do_not_go_together(self):
        cc = self.add("str_case")
        blur = ng.add_node(self.g, {"type": ng.FILTER, "ref": "builtin:blur"})
        self.assertIn("模糊", self.why())                                          # (a pasted node that has no place here)
        self.assertEqual(self.shown(), "REC ")
        ng.remove_node(self.g, blur)
        self.link(cc, "output")
        self.assertEqual(self.why(), "")

    def test_a_loop_of_links(self):
        a, b = self.add("str_case"), self.add("str_trim")
        self.link(a, b, "param:text")
        self.link(b, a, "param:text")
        self.link(b, "output")
        self.assertEqual((self.shown(), bool(self.why())), ("REC ", True))

    def test_what_asks_the_clock_is_not_let_in(self):
        for name in ("time_now", "time_split", "names", "timeline_time", "rack_value"):
            self.assertFalse(textnodes.allows({"type": ng.FILTER, "ref": N + name}), name)
        for t in (ng.SOURCE, ng.GROUP, ng.SOUND_SOURCE, ng.SOUND_LEVEL):
            self.assertFalse(textnodes.allows({"type": t}), t)

    def test_all_that_is_offered_works_without_a_picture(self):
        from kiasecut.nodegraph import values, zones
        known = {N + k for k in values.FILTERS} | {ng.LOOP_IN, ng.LOOP_OUT, zones.INDEX, zones.RANDOM}
        self.assertEqual(textnodes.FILTERS - known, set())
        self.assertEqual({ng.INPUT, ng.PARAMS}, {it[2]["type"] for it in nodemenu.TEXT_ROOT[0][2] if it[0] == "node"} - {ng.STRING})


class VariableTests(Case):
    CONTENT = "{n}|{w}"
    VARS = ({"name": "n", "kind": "number", "value": {"keys": [[0, 0, 0, 0, 0, 0], [S, 10, 0, 0, 0, 0]]}}, {"name": "f", "kind": "float", "value": 0.25},
            {"name": "c", "kind": "color", "value": [1.0, 0.0, 0.0]}, {"name": "s", "kind": "time", "value": 90.0, "format": "mm:ss"},
            {"name": "w", "kind": "text", "value": "字"}, {"name": "e", "kind": "time", "value": 5.0, "source": "elapsed", "format": "mm:ss"},
            {"name": "k", "kind": "time", "value": 0.0, "source": "clock", "format": "HH:mm:ss"})

    def through(self, name):
        got = self.add(type=ng.PARAMS)
        self.link(got, "output", "src", name)
        return got

    def test_each_kind_by_its_own(self):
        want = {"n": "0", "f": "0.25", "c": "#ff0000", "s": "90", "w": "字", "e": "5"}
        got = {}
        for name in want:
            self.through(name)
            got[name] = self.shown(0)
        self.assertEqual(got, want)
        kinds = {s.name: s.kind for s in ng.nodetypes.outputs(textnodes.graph_of(self.tx), self.through("n"))}
        self.assertEqual(kinds, {"n": K.INT, "f": K.FLOAT, "c": K.COLOR, "s": K.FLOAT, "w": K.STRING, "e": K.FLOAT, "k": K.FLOAT})

    def test_keys_go_on(self):
        self.through("n")
        self.assertEqual([self.shown(0), self.shown(S // 2), self.shown(S)], ["0", "5", "10"])
        self.through("e")
        self.assertEqual(self.shown(2 * S), "7")

    def test_the_words_have_their_variables_in(self):
        self.assertEqual(self.shown(S), "10|字")

    def test_the_computers_clock_is_a_whole_moment(self):
        import datetime
        at = datetime.datetime(2026, 12, 24, 14, 5, 9).timestamp()
        p, f = self.add(type=ng.PARAMS), self.add("str_time")
        self.set(f, reads="當成日期時間")
        self.link(p, f, "param:seconds", "k")
        self.link(f, "output")
        with textvars.clock_at(at):
            self.assertEqual(self.shown(), "2026/12/24 14:05:09")


class DrawingTests(Case):
    def test_still_only_while_nothing_reads_the_time(self):
        still = lambda: stillspans._own_still(self.c)
        up = self.add("str_case")
        self.assertTrue(still())
        self.assertFalse(textvars.animated(self.tx))
        t = self.add("time")
        self.assertFalse(still())
        self.assertTrue(textvars.animated(self.tx))
        self.tx["nodes"]["on"] = False
        self.assertTrue(still())
        self.assertIsNotNone((up, t))

    def test_an_export_is_drawn_as_the_preview_is(self):
        self.assertTrue(renderexport.needs_renderer(self.p))
        self.tx["nodes"]["on"] = False
        self.assertFalse(renderexport.needs_renderer(self.p))

    def test_drawn_again_only_when_the_words_change(self):
        t, f = self.add("time"), self.add("str_time")
        self.set(f, style="自己打", shape="mm:ss")
        self.link(t, f, "param:seconds", "seconds")
        self.link(f, "output")
        drawn, was = [], textlayout.render

        def seen(spec, *a, **k):
            drawn.append(spec["content"])
            return was(spec, *a, **k)
        view, r = project.link(json.loads(project.dumps(self.p))), render.Renderer()
        textlayout.render = seen
        try:
            images = [r.render(view, f, 640, 360) for f in range(0, 62, 3)]
        finally:
            textlayout.render = was
        self.assertEqual(drawn, ["00:00", "00:01", "00:02"])
        self.assertEqual(images[0], images[1])
        self.assertNotEqual(images[0], images[-1])

    @unittest.skipUnless(FFMPEG, "no ffmpeg")
    def test_every_exported_frame_is_the_previews(self):
        """What the file holds is what the preview draws, frame by frame."""
        import shutil
        import tempfile
        from PySide6.QtGui import QImage
        from kiasecut import gpu
        t, f, j = self.add("time"), self.add("str_time"), self.add("str_join")
        self.set(f, style="自己打", shape="ss:ff")
        self.link(t, f, "param:seconds", "seconds")
        self.link("input", j)
        self.link(f, j, "i2")
        self.link(j, "output")
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        self.addCleanup(setattr, gpu, "enabled", gpu.enabled)
        gpu.enabled = False                                     # (the CPU renderer: the same on every computer)
        view = project.link(json.loads(project.dumps(self.p)))
        r = renderexport.export(self.p, os.path.join(folder, "s.png"), (320, 180), 30.0, 20, 39, {}, cache_dir=folder, spec={"format": "png_seq"})
        files = sorted(e.path for e in os.scandir(r.get("done") or renderexport.sequence_dir(os.path.join(folder, "s.png"))) if e.name.endswith(".png"))
        self.assertEqual(len(files), 20)
        same = lambda a: a.convertToFormat(QImage.Format_RGBA8888)
        preview = render.Renderer()
        shown = [same(preview.render(view, n, 320, 180)) for n in range(20, 40)]
        self.assertEqual([i for i, (a, b) in enumerate(zip(files, shown)) if same(QImage(a)) != b], [])
        self.assertTrue(all(a != b for a, b in zip(shown, shown[1:])))              # (the words did change at every frame)

    def test_a_text_without_nodes_loads_none_of_this(self):
        import subprocess
        code = ("import sys; from kiasecut import textvars; textvars.spec_at({'content': 'a'}, 0, ()); "
                "sys.exit('kiasecut.textnodes' in sys.modules)")
        self.assertEqual(subprocess.run([sys.executable, "-c", code], timeout=60, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))).returncode, 0)



class EditTests(unittest.TestCase):
    """The node editor's commands on a text's graph, and what else happens to a clip."""

    def setUp(self):
        self.p = project.new(640, 360, fps=30.0)
        self.c = edit.add_text(self.p, 0, "{a}")
        self.id = self.c["id"]
        edit.add_text_var(self.p, self.id, "time")
        edit.set_text_var(self.p, self.id, "value", new_name="a")
        self.e = edit.set_text_nodes(self.p, self.id, True)

    def do(self, fn, *a, **k):
        return fn(self.p, self.id, self.e["id"], *a, **k)

    def shown(self, c=None, t=0):
        return textvars.clip_spec(c or self.c, t, ())["content"]

    def linked_var(self):
        nid = self.do(edit.add_graph_node, {"type": ng.PARAMS})
        self.do(edit.connect_graph, nid, "output", "src", "a")
        return nid

    def test_off_and_on_again(self):
        self.linked_var()
        self.assertEqual(self.shown(), "0")
        edit.set_text_nodes(self.p, self.id, False)
        self.assertEqual(self.shown(), "00:00")
        self.assertIs(edit.set_text_nodes(self.p, self.id, True), self.e)
        self.assertEqual(self.shown(), "0")

    def test_a_variables_links_follow_it(self):
        self.linked_var()
        edit.set_text_var(self.p, self.id, "a", new_name="b")
        edit.set_param(self.p, self.id, "tvar:b", "value", 7.0)
        self.assertEqual((self.shown(), self.c["text"]["content"]), ("7", "{b}"))
        self.do(edit.connect_graph, "input", "output", "src")
        self.linked_b = self.do(edit.connect_graph, next(i for i, n in self.e["graph"]["nodes"].items() if n["type"] == ng.PARAMS), "output", "src", "b")
        edit.remove_text_var(self.p, self.id, "b")
        self.assertEqual(self.e["graph"]["links"], [])
        self.assertEqual(self.shown(), "{b}")

    def test_the_clock_into_a_time_format(self):
        edit.set_text_var(self.p, self.id, "a", source="clock")
        nid, f = self.do(edit.add_graph_node, {"type": ng.PARAMS}), self.do(edit.add_graph_node, {"type": ng.FILTER, "ref": N + "str_time"})
        key = ng.param_key(f, "reads")
        self.do(edit.connect_graph, nid, f, "param:seconds", "a")
        self.assertEqual(self.e["params"][key], "當成日期時間")
        edit.set_param(self.p, self.id, "fx:" + self.e["id"], key, "當成長度")
        self.do(edit.connect_graph, f, "output", "src")                         # (another link leaves what was picked by hand)
        self.assertEqual(self.e["params"][key], "當成長度")

    def test_what_has_no_place_here(self):
        for node in ({"type": ng.FILTER, "ref": "builtin:blur"}, {"type": ng.FILTER, "ref": N + "time_now"}, {"type": ng.SOURCE, "kind": "image"}):
            self.assertRaises(edit.EditError, self.do, edit.add_graph_node, node)
        self.assertRaises(edit.EditError, self.do, edit.group_graph_nodes, ["input"])
        self.assertRaises(edit.EditError, self.do, edit.add_exposed_param, "float")

    def test_nodes_pasted_from_an_effect(self):
        other = edit.add_effect(self.p, self.id, fx.GRAPH)
        a = edit.add_graph_node(self.p, self.id, other["id"], {"type": ng.FILTER, "ref": N + "str_pad"})
        other["params"][ng.param_key(a, "count")] = {"keys": [[0, 4, 0, 0, 0, 0], [S, 9, 0, 0, 0, 0]]}
        b = edit.add_graph_node(self.p, self.id, other["id"], {"type": ng.FILTER, "ref": "builtin:blur"})
        pack = lambda *ids: edit.pack_graph_nodes(self.p, self.id, other["id"], list(ids))
        got = self.do(edit.paste_graph_nodes, pack(a))
        self.assertEqual(self.e["params"][ng.param_key(got[0], "count")], 4)
        before = json.dumps(self.e)
        self.assertRaises(edit.EditError, self.do, edit.paste_graph_nodes, pack(a, b))
        self.assertEqual(json.dumps(self.e), before)

    def test_dissolved_the_words_go_on(self):
        cut = self.do(edit.add_graph_node, {"type": ng.FILTER, "ref": N + "str_slice"})
        self.do(edit.connect_graph, "input", cut, "param:text")
        self.do(edit.connect_graph, cut, "output", "src")
        edit.set_param(self.p, self.id, "fx:" + self.e["id"], ng.param_key(cut, "count"), 1)
        self.assertEqual(self.shown(), "0")
        self.do(edit.dissolve_graph_node, cut)
        self.assertEqual((self.shown(), len(self.e["graph"]["links"])), ("00:00", 1))

    def test_the_preview_node_is_the_editors_alone(self):
        up = self.do(edit.add_graph_node, {"type": ng.FILTER, "ref": N + "str_repeat"})
        self.do(edit.connect_graph, "input", up, "param:text")
        self.do(edit.connect_graph, up, "output", "src")
        self.assertEqual(self.shown(), "00:0000:00")
        self.do(edit.set_graph_viewer, "input")
        self.assertEqual(self.shown(), "00:0000:00")                             # (what an export draws)
        with textvars.viewing_as(True):
            self.assertEqual(self.shown(), "00:00")
        var = self.do(edit.add_graph_node, {"type": ng.PARAMS})
        self.do(edit.set_graph_viewer, var, "a")
        with textvars.viewing_as(True):
            self.assertEqual(self.shown(), "0")
        word = self.do(edit.add_graph_node, {"type": ng.STRING, "value": "常數"})
        self.do(edit.set_graph_viewer, word)
        with textvars.viewing_as(True):
            self.assertEqual(self.shown(), "常數")
        self.do(edit.set_graph_viewer, "input")
        view = project.link(json.loads(project.dumps(self.p)))
        r = render.Renderer()
        out, seen = r.render(view, 0, 640, 360), r.render(dict(view, editing=True), 0, 640, 360)
        self.assertNotEqual(out, seen)
        from kiasecut import canvasgeo
        with textvars.viewing_as(True):
            want = canvasgeo.base_size(self.c, 640, 360, 0)
        box = canvasgeo.Box(self.c, 640, 360, 0)
        self.assertEqual((box.bw, box.bh), want)                                 # (the box in the preview is round what it shows)
        self.assertIsNone(textvars.viewing())
        self.do(edit.set_graph_viewer, None)
        with textvars.viewing_as(True):
            self.assertEqual(self.shown(), "00:0000:00")

    def test_split_and_copies_have_graphs_of_their_own(self):
        t = self.do(edit.add_graph_node, {"type": ng.FILTER, "ref": N + "time"})
        self.do(edit.connect_graph, t, "output", "src", "frame")
        self.c["duration_us"] = 4 * S
        right = edit.split(self.p, self.id, S)
        self.assertEqual((self.shown(right, 0), self.shown(right, S)), ("0", "30"))
        edit.set_text_nodes(self.p, right["id"], False)
        self.assertTrue(textnodes.is_on(self.c["text"]))

    def test_saved_and_undone(self):
        self.linked_var()
        stored = project.stamp_version(json.loads(project.dumps(self.p)))
        self.assertEqual((stored["version"], stored["min_reader"]), (project.VERSION, project.TEXT_NODES_READER))
        back = project.link(stored)
        c = next(c for c in project.all_clips(back) if c["id"] == self.id)
        self.assertEqual((c["text"], self.shown(c)), (self.c["text"], "0"))
        edit.set_text_nodes(self.p, self.id, False)
        self.assertLess(project.stamp_version(json.loads(project.dumps(self.p)))["min_reader"], project.TEXT_NODES_READER)

        h = edit.History(self.p, 10)
        h.do("x", lambda lvl: edit.set_text_nodes(lvl, self.id, True))
        now = lambda: next(c for c in project.all_clips(h.proj) if c["id"] == self.id)
        self.assertEqual(self.shown(now()), "0")
        h.undo()
        self.assertEqual(self.shown(now()), "00:00")
        h.redo()
        self.assertEqual(self.shown(now()), "0")


if __name__ == "__main__":
    unittest.main()
