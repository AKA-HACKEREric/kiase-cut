"""來源解析度, 畫布解析度 and 範圍轉換 (nodegraph/valuenodes.py): worked out on the CPU from what the project says (render.Renderer.world_size)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NODE_GL", "0")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, fx, nodegraph as ng, nodemenu, render  # noqa: E402
from kiasecut.nodegraph import kinds as K, validate, valuenodes, values  # noqa: E402

APP = QApplication.instance() or QApplication([])
N = "builtin:nodes/"


class Resolution(unittest.TestCase):
    def setUp(self):
        from test_edit import proj
        self.p = p = proj()
        p["width"], p["height"] = 1280, 720
        p["compounds"]["k1"] = {"name": "小畫面", "tracks": [], "width": 640, "height": 360, "duration_us": 0}
        p["compounds"]["k2"] = {"name": "直的", "tracks": [], "width": 1080, "height": 1920, "duration_us": 0,
                                "kind": "composition"}
        self.e = edit.add_effect(p, "c1", fx.GRAPH)
        self.g = self.e["graph"]

    def add(self, name=None, **node):
        return edit.add_graph_node(self.p, "c1", self.e["id"], {"type": "filter", "ref": N + name} if name else node)

    def at(self, t=0):
        r = render.Renderer()
        r.root = self.p
        return values.Values(r, self.e, ng.flatten(self.g), t, (1920, 1080), 30.0)

    def test_the_canvas_is_the_clips_own_by_default(self):
        n = self.add("canvas_resolution")
        x = self.at()
        self.assertEqual([x.out(n, o) for o in ("width", "height", "size")],
                         [(K.FLOAT, 1280.0), (K.FLOAT, 720.0), (K.VEC3, [1280.0, 720.0, 0.0])])
        self.assertEqual(x.out(n), (K.FLOAT, 1280.0))

    def test_a_clip_inside_a_compound_reads_that_compounds_canvas(self):
        import copy
        clip = copy.deepcopy(edit.find(self.p, "c1")[1])
        self.p["compounds"]["k1"]["tracks"] = [{"id": "ti", "kind": "video", "name": "in", "clips": [clip]}]
        self.p["tracks"] = []
        r = render.Renderer()
        r.root = self.p
        e = {"id": "x", "graph": self.g, "params": {}}
        clip.setdefault("effects", []).append(e)
        self.assertEqual(r.world_size(e, "canvas", "", 0), (640.0, 360.0))
        self.assertEqual(r.world_size(e, "canvas", "@project", 0), None)        # ("@project" is the node's word: the renderer is asked "project")
        self.assertEqual(r.world_size(e, "canvas", "project", 0), (1280.0, 720.0))

    def test_choosing_a_canvas(self):
        n = self.add("canvas_resolution")
        edit.set_graph_canvas(self.p, "c1", self.e["id"], n, valuenodes.PROJECT_CANVAS)
        self.assertEqual(self.at().out(n, "width"), (K.FLOAT, 1280.0))
        edit.set_graph_canvas(self.p, "c1", self.e["id"], n, "k2")
        x = self.at()
        self.assertEqual((x.out(n, "width"), x.out(n, "height")), ((K.FLOAT, 1080.0), (K.FLOAT, 1920.0)))
        edit.set_graph_canvas(self.p, "c1", self.e["id"], n, "")
        self.assertNotIn("canvas", self.g["nodes"][n])
        with self.assertRaises(edit.EditError):
            edit.set_graph_canvas(self.p, "c1", self.e["id"], n, "nope")
        with self.assertRaises(edit.EditError):
            edit.set_graph_canvas(self.p, "c1", self.e["id"], self.add("math"), "k1")

    def test_a_canvas_that_is_gone_falls_back_on_the_effects_own_size(self):
        n = self.add("canvas_resolution")
        self.g["nodes"][n]["canvas"] = "deleted"
        self.assertEqual(self.at().out(n, "width"), (K.FLOAT, 1920.0))

    def test_the_source_of_a_clip_without_a_link(self):
        n = self.add("source_resolution")
        self.assertEqual([self.at().out(n, o) for o in ("width", "height", "size")],
                         [(K.FLOAT, 1920.0), (K.FLOAT, 1080.0), (K.VEC3, [1920.0, 1080.0, 0.0])])
        edit.find(self.p, "c1")[1]["media"].update(width=800, height=600)
        self.assertEqual(self.at().out(n, "size"), (K.VEC3, [800.0, 600.0, 0.0]))

    def test_the_source_of_a_linked_picture(self):
        pic = self.add(type=ng.SOURCE, kind="image")
        self.e["sources"][pic].update(kind="image", image="a.png", img_w=300, img_h=200)
        n = self.add("source_resolution")
        ng.connect(self.g, pic, n, "pic")
        self.assertEqual(validate.errors(self.g), [])
        self.assertEqual(self.at().out(n, "width"), (K.FLOAT, 300.0))
        self.assertEqual(self.at().out(n, "height"), (K.FLOAT, 200.0))
        # through other nodes: a picture that was blurred is the picture it was
        gamma = self.add("gamma")
        ng.connect(self.g, pic, gamma, "src")
        ng.disconnect(self.g, n, "pic")
        ng.connect(self.g, gamma, n, "pic")
        self.assertEqual(self.at().out(n, "width"), (K.FLOAT, 300.0))
        # a compound shows its own canvas
        comp = self.add(type=ng.SOURCE, kind="compound")
        self.e["sources"][comp].update(kind="compound", compound_id="k2")
        ng.disconnect(self.g, n, "pic")
        ng.connect(self.g, comp, n, "pic")
        self.assertEqual(self.at().out(n, "size"), (K.VEC3, [1080.0, 1920.0, 0.0]))

    def test_the_clips_own_picture_linked_in(self):
        n = self.add("source_resolution")
        ng.connect(self.g, "input", n, "pic")
        self.assertEqual(self.at().out(n, "width"), (K.FLOAT, 1920.0))

    def test_nothing_is_known_without_a_clip(self):
        n = self.add("canvas_resolution")
        s = self.add("source_resolution")
        x = values.Values(None, self.e, ng.flatten(self.g), 0, (800, 450), 30.0)
        self.assertEqual((x.out(n, "width"), x.out(s, "height")), ((K.FLOAT, 800.0), (K.FLOAT, 450.0)))        # (the effect's own size)
        y = values.Values(None, self.e, ng.flatten(self.g), 0, (800, 450), 30.0, world=lambda what, arg: (10.0, 20.0))   # (what the evaluator of pictures is told)
        self.assertEqual((y.out(n, "width"), y.out(s, "height")), ((K.FLOAT, 10.0), (K.FLOAT, 20.0)))

    def test_they_feed_a_number_and_the_range_convert(self):
        n = self.add("canvas_resolution")
        c = self.add("range_convert")
        ng.connect(self.g, n, c, "param:value", "width")
        self.e["params"].update({ng.param_key(c, "from_min"): 0.0, ng.param_key(c, "from_max"): 1280.0,
                                 ng.param_key(c, "to_min"): -1.0, ng.param_key(c, "to_max"): 1.0})
        self.assertEqual(validate.errors(self.g), [])
        self.assertEqual(self.at().out(c), (K.FLOAT, 1.0))

    def test_range_convert(self):
        c = self.add("range_convert")
        put = lambda **kw: self.e["params"].update({ng.param_key(c, k): v for k, v in kw.items()})
        put(value=5, from_min=0, from_max=10, to_min=100, to_max=200)
        self.assertEqual(self.at().out(c), (K.FLOAT, 150.0))
        put(value=20)                                                     # (beyond the range: carries on, not held back)
        self.assertEqual(self.at().out(c), (K.FLOAT, 300.0))
        put(value=3, from_min=10, from_max=0, to_min=0, to_max=1)         # (a range the other way round)
        self.assertAlmostEqual(self.at().out(c)[1], 0.7)
        put(from_min=4, from_max=4)                                       # (no span: the target's minimum, not a division by zero)
        self.assertEqual(self.at().out(c), (K.FLOAT, 0.0))

    def test_in_the_menus(self):
        for ref in valuenodes.SIZE_REFS + (N + "range_convert",):
            self.assertIn(ref, nodemenu.placed(nodemenu.ROOT + nodemenu.AFTER), ref)


class OnTheGpu(unittest.TestCase):
    def test_the_evaluator_of_pictures_is_told_the_sizes(self):
        """What the evaluator gets as world() reaches the nodes: a vector node scales the canvas's (w, h, 0) into a colour."""
        g = ng.new_graph()
        c = ng.add_node(g, {"type": ng.FILTER, "ref": N + "canvas_resolution"})
        m = ng.add_node(g, {"type": ng.FILTER, "ref": N + "vector_math"})
        ng.connect(g, c, m, "src", "size")
        ng.connect(g, m, "output", "src")
        self.assertEqual(validate.errors(g), [])
        from test_nodegraph import engine
        eng = engine()
        pool = ng.Pool(eng)
        asked = []
        with eng.ctx:
            src = eng.ctx.texture((4, 4), 4, bytes(64))
            params = {m + ".op": "縮放", m + ".vec_scale": 0.005}
            tex, owner = ng.evaluate(eng, g, params, src, 4, 4, pool.alloc, pool.free, world=lambda what, arg: asked.append((what, arg)) or (100.0, 40.0))
            out = ng.read_rgba8(tex).copy()
            if owner is not None:
                pool.free(owner)
        self.assertEqual(asked[0], ("canvas", ""))
        self.assertEqual(tuple(int(x) for x in out[0, 0]), (128, 51, 0, 255))


class Editor(unittest.TestCase):
    def test_the_canvas_is_picked_from_a_menu(self):
        from kiasecut.ui.node_editor import NodeEditor
        ed = NodeEditor()
        ed.canvas_source = lambda: [("k1", "小畫面")]
        self.assertEqual([ed.canvas_name(c) for c in ("", "@project", "k1", "k9")],
                         ["這個片段所在的畫布", "專案的畫布", "小畫面", "k9（已經不在）"])


if __name__ == "__main__":
    unittest.main()
