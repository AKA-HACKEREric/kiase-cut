"""路徑效果 as VFX Nodes: one path graph of the project that many shapes, texts and SVG pictures use, as node effects are shared."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401  (a home of its own: tests/apart.py)
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, edit, fx, nodegraph as ng, project, render, userlib, vfxtree  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000
WAVE = fx.PATHFX + ":wave"
VEC = lambda op: {"type": ng.SOURCE, "kind": ng.VECTOR, "op": op}


def clip(cid, start=0, **more):
    return {"id": cid, "type": "image", "name": cid, "start_us": start, "duration_us": 2 * S, "source_start_us": 0,
            "media": {"path": "/none.png", "width": 100, "height": 50},
            "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}, **more}


def shape(cid, start=0):
    a = dict(assets.make(assets.get("shape.rect"), "#ff8800", "", 640, 360), w=200, h=100)
    return clip(cid, start, asset=a, media={"path": "/none.svg", "width": 200, "height": 100})


def make():
    """Two shapes, a photo and a video on a timeline of 640 x 360."""
    p = project.new(640, 360, 30.0)
    video = clip("video", 6 * S, type="video", media={"path": "/none.mp4", "width": 100, "height": 50, "duration_us": 9 * S})
    p["tracks"][:] = [{"id": "t1", "kind": "video", "name": "V1", "clips": [shape("s1"), shape("s2", 2 * S), clip("photo", 4 * S), video]}]
    p["duration_us"] = 8 * S
    return project.link(p)


def fx_of(p, cid, i=-1):
    return edit.find(p, cid)[1]["effects"][i]


def shared():
    """(project, its history, the id of a path VFX Node two shapes use)."""
    p = make()
    h = edit.History(p)
    e = h.do("add", edit.add_effect, "s1", WAVE)
    vid = h.do("share", edit.vfx_from_effect, "s1", e["id"], "波")
    h.do("use", edit.add_vfx_effect, "s2", vid)
    return p, h, vid


class Shared(unittest.TestCase):
    def test_a_path_effect_becomes_a_vfx_node_that_other_shapes_use(self):
        p, h, vid = shared()
        a, b = fx_of(p, "s1"), fx_of(p, "s2")
        self.assertTrue(vfxtree.is_path(p["vfx_nodes"][vid]))
        self.assertEqual(b["filter"], fx.PATHFX)
        self.assertIs(a["graph"], b["graph"])
        self.assertTrue(ng.is_path_graph(b["graph"]))
        n = h.do("node", edit.add_graph_node, "s2", b["id"], VEC("round"))
        self.assertIn(n, fx_of(p, "s1")["graph"]["nodes"])
        self.assertEqual(len(project.vfx_uses(p)[vid]), 2)

    def test_each_use_has_values_of_its_own(self):
        p, h, vid = shared()
        key = ng.expose_key("amplitude")
        h.do("value", edit.set_param, "s1", "fx:" + fx_of(p, "s1")["id"], key, 33.0)
        self.assertEqual((fx_of(p, "s1")["params"][key], fx_of(p, "s2")["params"][key]), (33.0, 10.0))

    def test_undo_and_redo_keep_the_graph_one(self):
        p, h, vid = shared()
        n = h.do("node", edit.add_graph_node, "s2", fx_of(p, "s2")["id"], VEC("round"))
        for step, there in ((h.undo, False), (h.redo, True)):
            step()
            a, b = fx_of(p, "s1"), fx_of(p, "s2")
            self.assertEqual(n in a["graph"]["nodes"], there)
            self.assertIs(a["graph"], b["graph"])
            self.assertIs(a["graph"], p["vfx_nodes"][vid]["graph"])
        for _ in range(4):
            h.undo()
        self.assertEqual(p["vfx_nodes"], {})
        self.assertFalse(edit.find(p, "s1")[1].get("effects"))

    def test_a_new_one_starts_as_the_outline_going_straight_through(self):
        p = make()
        vid = edit.new_vfx_node(p, "新", path=True)
        e = edit.add_vfx_effect(p, "s1", vid)
        self.assertEqual((e["filter"], e["graph"]), (fx.PATHFX, ng.new_graph(path=True)))

    def test_own_copy_rename_duplicate_delete(self):
        p, h, vid = shared()
        h.do("name", edit.rename_vfx_node, vid, "浪")
        two = h.do("copy", edit.duplicate_vfx_node, vid)
        self.assertEqual(p["vfx_nodes"][two]["name"], "浪 副本")
        self.assertTrue(vfxtree.is_path(p["vfx_nodes"][two]))
        h.do("own", edit.unshare_vfx, "s2", fx_of(p, "s2")["id"])
        self.assertNotIn("vfx", fx_of(p, "s2"))
        self.assertIsNot(fx_of(p, "s1")["graph"], fx_of(p, "s2")["graph"])
        h.do("gone", edit.delete_vfx_node, vid)
        e = fx_of(p, "s1")
        self.assertNotIn("vfx", e)
        self.assertEqual(e["filter"], fx.PATHFX)
        self.assertTrue(ng.is_path_graph(e["graph"]))

    def test_only_what_has_an_outline_takes_one(self):
        p, h, vid = shared()
        before = json.loads(project.dumps(p))
        for cid in ("photo", "video"):
            with self.assertRaises(edit.EditError):
                h.do("no", edit.add_vfx_effect, cid, vid)
        with self.assertRaises(edit.EditError):
            h.do("no", edit.add_vfx_filter_clip, vid, 0)
        self.assertEqual(json.loads(project.dumps(p)), before)

    def test_picture_vfx_nodes_go_everywhere_as_before(self):
        p = make()
        vid = edit.new_vfx_node(p, "光")
        self.assertFalse(vfxtree.is_path(p["vfx_nodes"][vid]))
        for cid in ("s1", "photo", "video"):
            self.assertEqual(edit.add_vfx_effect(p, cid, vid)["filter"], fx.GRAPH)
        self.assertEqual(edit.add_vfx_filter_clip(p, vid, 0)["type"], "filter")


class Stored(unittest.TestCase):
    def test_saved_once_and_shared_again_when_opened(self):
        p, h, vid = shared()
        n = h.do("node", edit.add_graph_node, "s2", fx_of(p, "s2")["id"], VEC("round"))
        stored = json.loads(project.dumps(p))
        for c in stored["compounds"]["tl1"]["tracks"][0]["clips"][:2]:
            self.assertNotIn("graph", c["effects"][0])
        q = project.link(project.normalize(stored))
        self.assertIs(fx_of(q, "s1")["graph"], fx_of(q, "s2")["graph"])
        self.assertIn(n, fx_of(q, "s1")["graph"]["nodes"])
        self.assertTrue(vfxtree.is_path(q["vfx_nodes"][vid]))

    def test_through_a_preset_file(self):
        p, h, vid = shared()
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        file = userlib.save_preset(d, "波", [edit.vfx_as_effect(p, vid)])
        [e] = userlib.load_preset(file)
        self.assertEqual(e["filter"], fx.PATHFX)
        q = make()
        new = edit.new_vfx_node(q, "波", e["graph"], e.get("sources") or {}, e["params"])
        self.assertTrue(vfxtree.is_path(q["vfx_nodes"][new]))
        self.assertEqual(edit.add_vfx_effect(q, "s1", new)["params"], fx_of(p, "s1")["params"])

    def test_drawn_the_same_as_an_effect_of_its_own(self):
        p, h, vid = shared()
        h.do("one", edit.remove_effect, "s2", fx_of(p, "s2")["id"])
        r = render.Renderer()
        plain, ours = make(), r.render(p, 15, 320, 180)
        edit.put_effect(plain, "s1", {k: v for k, v in fx_of(p, "s1").items() if k != "vfx"})
        self.assertEqual(ours, r.render(plain, 15, 320, 180))
        self.assertNotEqual(ours, r.render(make(), 15, 320, 180))


class Groups(unittest.TestCase):
    """A group (Ctrl+G) is a VFX Node too: made in a 路徑效果 it is a path one."""

    def grouped(self):
        p, h, vid = shared()
        e = fx_of(p, "s1")
        [w] = [i for i, n in e["graph"]["nodes"].items() if ng.is_vecop(n)]
        gid = h.do("group", edit.group_graph_nodes, "s1", e["id"], [w])
        return p, h, fx_of(p, "s1")["graph"]["nodes"][gid]["vfx"]

    def test_one_made_in_a_path_graph_is_a_path_one_and_its_copy_too(self):
        p, h, tree = self.grouped()
        self.assertTrue(vfxtree.is_path(p["vfx_nodes"][tree]))
        two = h.do("copy", edit.duplicate_vfx_node, tree)
        self.assertTrue(vfxtree.is_path(p["vfx_nodes"][two]))
        self.assertTrue(vfxtree.is_path(project.normalize(json.loads(project.dumps(p)))["vfx_nodes"][two]))

    def test_on_a_clip_it_is_a_path_effect_round_the_group(self):
        p, h, tree = self.grouped()
        h.do("clear", edit.remove_effect, "s2", fx_of(p, "s2")["id"])
        e = h.do("use", edit.add_vfx_effect, "s2", tree)
        self.assertEqual(e["filter"], fx.PATHFX)
        self.assertTrue(ng.is_path_graph(e["graph"]))
        self.assertEqual(ng.validate.problems(e["graph"]), [])
        with self.assertRaises(edit.EditError):
            h.do("no", edit.add_vfx_effect, "photo", tree)

    def test_kept_in_a_preset_it_comes_with_its_nodes(self):
        p, h, tree = self.grouped()
        e = edit.vfx_as_effect(p, tree)
        self.assertEqual(e["filter"], fx.PATHFX)
        self.assertEqual(ng.validate.problems(e["graph"]), [])
        self.assertTrue(any(ng.is_vecop(n) for n in e["graph"]["nodes"].values()))

    def picture_group(self, p, node):
        e = edit.add_effect(p, "photo", fx.GRAPH)
        n = edit.add_graph_node(p, "photo", e["id"], node)
        gid = edit.group_graph_nodes(p, "photo", e["id"], [n], "圖")
        return e["graph"]["nodes"][gid]["vfx"]

    def test_which_groups_work_in_which_graph(self):
        p, h, tree = self.grouped()
        path, picture = ng.new_graph(path=True), ng.new_graph()
        blur = self.picture_group(p, {"type": ng.FILTER, "ref": "builtin:blur"})
        math = self.picture_group(p, {"type": ng.FILTER, "ref": "builtin:nodes/math"})
        works = lambda vid, g: vfxtree.works_in(p, vid, g)
        self.assertEqual([works(v, path) for v in (tree, blur, math)], [True, False, True])
        self.assertEqual([works(v, picture) for v in (tree, blur, math)], [True, True, True])      # (path nodes draw their outlines there)
        with self.assertRaises(edit.EditError):
            edit.add_vfx_group(p, "s1", fx_of(p, "s1")["id"], blur)

    def test_one_with_the_clip_itself_inside_stays_with_its_kind(self):
        p, h, vid = shared()
        e = fx_of(p, "s1")
        nodes = [i for i, n in e["graph"]["nodes"].items() if ng.is_vecop(n) or n["type"] == ng.INPUT]
        gid = edit.group_graph_nodes(p, "s1", e["id"], nodes)
        tree = e["graph"]["nodes"][gid]["vfx"]
        self.assertTrue(vfxtree.works_in(p, tree, ng.new_graph(path=True)))
        self.assertFalse(vfxtree.works_in(p, tree, ng.new_graph()))         # (its 輸入 would be the picture)

    def test_a_group_in_a_group_is_looked_into(self):
        p = make()
        e = edit.add_effect(p, "photo", fx.GRAPH)
        n = edit.add_graph_node(p, "photo", e["id"], {"type": ng.FILTER, "ref": "builtin:blur"})
        inner = edit.group_graph_nodes(p, "photo", e["id"], [n])
        outer = edit.group_graph_nodes(p, "photo", e["id"], [inner])
        self.assertFalse(vfxtree.works_in(p, fx_of(p, "photo")["graph"]["nodes"][outer]["vfx"], ng.new_graph(path=True)))

    def test_groups_of_projects_from_before_are_told_by_where_they_are_used(self):
        p, h, tree = self.grouped()
        math = self.picture_group(p, {"type": ng.FILTER, "ref": "builtin:nodes/math"})
        stored = json.loads(project.dumps(p))
        stored["version"] = 23
        stored["vfx_nodes"][tree].pop("path")
        q = project.normalize(stored)
        self.assertTrue(vfxtree.is_path(q["vfx_nodes"][tree]))
        self.assertFalse(vfxtree.is_path(q["vfx_nodes"][math]))


if __name__ == "__main__":
    unittest.main()
