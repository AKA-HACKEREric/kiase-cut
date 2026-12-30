"""路徑效果 as VFX Nodes: one path graph of the project that many shapes, texts and SVG pictures use, as node effects are shared."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401  (a home of its own: tests/apart.py)
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from kiasecut import assets, edit, fx, nodegraph as ng, project, render, userlib, vfxtree  # noqa: E402
from kiasecut.ui.effects_panel import EffectsPanel  # noqa: E402
from kiasecut.ui.node_editor import NodeEditor  # noqa: E402
from kiasecut.ui.vfxnodes import VfxNodePanel  # noqa: E402
from test_page_panels import DRAW, EDIT, WindowTest, run_for, setUpModule, tearDownModule  # noqa: E402,F401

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

    def test_one_an_older_program_made_in_a_new_file_is_told_too(self):
        p, h, tree = self.grouped()
        math = self.picture_group(p, {"type": ng.FILTER, "ref": "builtin:nodes/math"})
        stored = json.loads(project.dumps(p))                            # (it writes the number of the newer program and says no kind)
        self.assertEqual(stored["version"], project.VERSION)
        stored["vfx_nodes"][tree].pop("path")
        q = project.normalize(stored)
        self.assertTrue(vfxtree.is_path(q["vfx_nodes"][tree]))
        # (one that said it is a picture's stays one, wherever it is used)
        edit.remove_effect(q, "photo", fx_of(q, "photo")["id"])
        edit.add_vfx_group(q, "s1", fx_of(q, "s1")["id"], math)
        self.assertFalse(vfxtree.is_path(project.normalize(json.loads(project.dumps(q)))["vfx_nodes"][math]))

    def test_groups_of_projects_from_before_are_told_by_where_they_are_used(self):
        p, h, tree = self.grouped()
        math = self.picture_group(p, {"type": ng.FILTER, "ref": "builtin:nodes/math"})
        stored = json.loads(project.dumps(p))
        stored["version"] = 23
        stored["vfx_nodes"][tree].pop("path")
        q = project.normalize(stored)
        self.assertTrue(vfxtree.is_path(q["vfx_nodes"][tree]))
        self.assertFalse(vfxtree.is_path(q["vfx_nodes"][math]))


def texts(panel):
    """What the list shows: [name, ...], what is in a folder as [folder, [what is in it]]."""
    def of(it):
        inside = [of(it.child(i)) for i in range(it.childCount())]
        return [it.text(0), inside] if inside else it.text(0)
    return [of(panel.list.topLevelItem(i)) for i in range(panel.list.topLevelItemCount())]


class ListTests(unittest.TestCase):
    def test_a_tab_for_each_kind(self):
        p, h, vid = shared()
        edit.new_vfx_node(p, "光")
        panel = VfxNodePanel()
        panel.set_project(p, project.vfx_uses(p))
        self.assertEqual([b.text() for b in panel.tabs.buttons.values()], ["視覺", "路徑"])
        self.assertEqual(texts(panel), ["光  ×0"])
        panel.tabs.buttons["path"].click()
        self.assertEqual(texts(panel), ["波  ×2"])
        self.assertNotIn("效果片段", panel.list.topLevelItem(0).toolTip(0))

    def test_the_tab_is_remembered(self):
        kept = {}
        store = (kept.get, kept.__setitem__)
        VfxNodePanel(store).tabs.buttons["path"].click()
        self.assertEqual(VfxNodePanel(store).tabs.current, "path")
        kept["vfx_kind"] = "gone"
        self.assertEqual(VfxNodePanel(store).tabs.current, "visual")

    def test_a_folder_is_on_the_tab_of_what_it_holds_and_an_empty_one_on_both(self):
        p, h, vid = shared()
        light = edit.new_vfx_node(p, "光")
        lines, lights, both, empty = (edit.add_vfx_folder(p, n) for n in ("a線", "b光", "c都有", "d空"))
        deep = edit.add_vfx_folder(p, "深", both)
        edit.add_vfx_folder(p, "裡面空", lights)
        edit.move_to_vfx_folder(p, vid, lines)
        edit.move_to_vfx_folder(p, light, lights)
        edit.move_to_vfx_folder(p, edit.duplicate_vfx_node(p, vid), deep)
        edit.move_to_vfx_folder(p, edit.duplicate_vfx_node(p, light), both)
        panel = VfxNodePanel()
        panel.set_project(p, project.vfx_uses(p))
        self.assertEqual(texts(panel), [["📁 b光", ["📁 裡面空", "光  ×0"]], ["📁 c都有", ["光 副本  ×0"]], "📁 d空"])
        panel.show_kind("path")
        self.assertEqual(texts(panel), [["📁 a線", ["波  ×2"]], ["📁 c都有", [["📁 深", ["波 副本  ×0"]]]], "📁 d空"])

    def test_folders_stay_open_over_a_look_at_the_other_tab(self):
        p, h, vid = shared()
        f = edit.add_vfx_folder(p, "線")
        edit.move_to_vfx_folder(p, vid, f)
        panel = VfxNodePanel()
        panel.set_project(p, {})
        panel.show_kind("path")
        panel.list.topLevelItem(0).setExpanded(True)
        panel.show_kind("visual")
        self.assertEqual(texts(panel), [])
        panel.show_kind("path")
        self.assertTrue(panel.list.topLevelItem(0).isExpanded())


    def test_each_tab_keeps_what_was_picked(self):
        p, h, vid = shared()
        light, other = edit.new_vfx_node(p, "光"), edit.new_vfx_node(p, "霧")
        panel = VfxNodePanel()
        panel.set_project(p, {})
        panel.show_node(other)
        self.assertEqual((panel.tabs.current, panel.current()), ("visual", other))
        panel.show_node(vid)
        self.assertEqual((panel.tabs.current, panel.current()), ("path", vid))
        panel.tabs.buttons["visual"].click()
        self.assertEqual(panel.current(), other)
        panel.tabs.buttons["path"].click()
        self.assertEqual(panel.current(), vid)
        panel.set_project(p, {})                                         # (made again after an edit)
        self.assertEqual(panel.current(), vid)
        edit.delete_vfx_node(p, other)
        panel.set_project(p, {})
        panel.show_kind("visual")
        self.assertIsNone(panel.current())

    def test_one_in_a_closed_folder_is_shown(self):
        p, h, vid = shared()
        edit.move_to_vfx_folder(p, vid, edit.add_vfx_folder(p, "線"))
        panel = VfxNodePanel()
        panel.set_project(p, {})
        panel.show_node(vid)
        self.assertEqual(panel.current(), vid)
        self.assertTrue(panel.list.topLevelItem(0).isExpanded())


def submenu(panel, start):
    panel._fill_menu()
    return next(a.menu() for a in panel.add_btn.menu().actions() if a.menu() and a.text().startswith(start))


class EffectsPanelTests(unittest.TestCase):
    def panel(self, p, cid="s1"):
        panel = EffectsPanel()
        panel.set_vfx_nodes([(v, m["name"]) for v, m in p["vfx_nodes"].items()], {v for v, m in p["vfx_nodes"].items() if vfxtree.is_path(m)})
        panel.show_clips([edit.find(p, cid)[1]], 0, 30)
        return panel

    def test_each_tab_offers_the_vfx_nodes_of_its_kind(self):
        p, h, vid = shared()
        light = edit.new_vfx_node(p, "光")
        panel = self.panel(p)
        got = []
        panel.vfxRequested.connect(lambda ids, v: got.append((ids, v)))
        panel.pathVfxRequested.connect(lambda ids: got.append((ids, "new path")))
        sub = submenu(panel, "節點效果")
        self.assertEqual([a.text() for a in sub.actions() if a.text()], ["新增 VFX Node", "光"])
        sub.actions()[-1].trigger()
        panel._set_category("path")
        sub = submenu(panel, "路徑效果")
        self.assertEqual([a.text() for a in sub.actions() if a.text()], ["新增 VFX Node", "波"])
        sub.actions()[-1].trigger()
        sub.actions()[0].trigger()
        self.assertEqual(got, [(["s1"], light), (["s1"], vid), (["s1"], "new path")])

    def test_only_path_ones_leave_the_visual_menu_as_without_any(self):
        p, h, vid = shared()
        panel = self.panel(p)
        panel._fill_menu()
        self.assertIsNone(next(a for a in panel.add_btn.menu().actions() if a.text().startswith("節點效果")).menu())

    def buttons(self, panel):
        return [b.text() for b in panel.boxes[0].findChildren(QPushButton)]

    def test_the_card_can_be_kept_as_a_vfx_node_and_then_says_which_it_is(self):
        p = make()
        h = edit.History(p)
        e = h.do("add", edit.add_effect, "s1", WAVE)
        panel = self.panel(p)
        panel._set_category("path")
        self.assertIn("存成 VFX Node…", self.buttons(panel))
        got = []
        panel.vfxSaveRequested.connect(got.append)
        next(b for b in panel.boxes[0].findChildren(QPushButton) if b.text() == "存成 VFX Node…").click()
        self.assertEqual(got, [e["id"]])
        vid = h.do("share", edit.vfx_from_effect, "s1", e["id"], "波")
        panel.set_vfx_nodes([(vid, "波")], {vid})
        panel.show_clips([edit.find(p, "s1")[1]], 0, 30)
        self.assertNotIn("存成 VFX Node…", self.buttons(panel))
        self.assertEqual(panel.widgets[("on", e["id"])].text(), "路徑效果：波")

    def test_the_rows_follow_the_shared_graph(self):
        """Another clip whose path effect is another graph, or a parameter more in the one shared: other rows."""
        p, h, vid = shared()
        h.do("other", edit.remove_effect, "s2", fx_of(p, "s2")["id"])
        h.do("other", edit.add_effect, "s2", fx.PATHFX + ":round")
        panel = self.panel(p)
        panel._set_category("path")
        rows = lambda: {k[1] for k in panel.widgets if isinstance(k, tuple) and str(k[1]).startswith("expose.")}
        self.assertIn("expose.amplitude", rows())
        panel.show_clips([edit.find(p, "s2")[1]], 0, 30)
        self.assertIn("expose.radius", rows())
        self.assertNotIn("expose.amplitude", rows())


class NodeMenuTests(unittest.TestCase):
    def offered(self, p, cid):
        ed = NodeEditor()
        self.addCleanup(ed.deleteLater)
        ed.vfx_trees = p["vfx_nodes"]
        ed.show_clip(edit.find(p, cid)[1], fx_of(p, cid)["id"])
        menu, box = ed._add_menu_build(lambda node: None)
        sub = next((a.menu() for a in menu.actions() if a.menu() and a.text() == "VFX Node"), None)
        menu_names = [a.text() for a in sub.actions()] if sub else []
        drops = [m["name"] for v, m in p["vfx_nodes"].items() if ed.node_of_fx(json.dumps({"vfx": v}))]
        self.assertEqual(sorted(drops), sorted(menu_names))              # (dragged in: the same ones)
        return menu_names

    def test_a_graph_is_offered_the_groups_that_work_in_it(self):
        p, h, vid = shared()
        e = fx_of(p, "s1")
        [w] = [i for i, n in e["graph"]["nodes"].items() if ng.is_vecop(n)]
        edit.group_graph_nodes(p, "s1", e["id"], [w], "波組")
        e = edit.add_effect(p, "photo", fx.GRAPH)
        for ref, name in (("builtin:blur", "糊"), ("builtin:nodes/math", "算")):
            n = edit.add_graph_node(p, "photo", e["id"], {"type": ng.FILTER, "ref": ref})
            edit.group_graph_nodes(p, "photo", e["id"], [n], name)
        self.assertEqual(sorted(self.offered(p, "photo")), sorted(["波組", "糊", "算"]))
        self.assertEqual(sorted(self.offered(p, "s1")), sorted(["波組", "算"]))


class InTheWindow(WindowTest):
    def open(self):
        w = self.window(make())
        self.shown = []
        bar = w.statusBar()
        bar.messageChanged.connect(self.shown.append)
        self.addCleanup(bar.messageChanged.disconnect, self.shown.append)
        return w

    def select(self, w, *ids):
        w.timeline.set_selection(set(ids), ids[0])
        run_for()

    def named(self, name):
        return mock.patch("PySide6.QtWidgets.QInputDialog.getText", return_value=(name, True))

    def effects(self, w, cid):
        return edit.find(w.proj, cid)[1].get("effects") or []

    def node(self, w):
        """A path VFX Node made of the first shape's effect, as its card does it."""
        self.select(w, "s1")
        w.add_effects_to(["s1"], [WAVE])
        with self.named("波"):
            w.effects.vfxSaveRequested.emit(self.effects(w, "s1")[0]["id"])
        [vid] = w.proj["vfx_nodes"]
        return vid

    WHY = "路徑效果只能用在形狀、文字和 SVG 圖片上"

    def test_saved_from_the_card_listed_and_used_by_another(self):
        w = self.open()
        vid = self.node(w)
        w.vfxnodes.tabs.buttons["path"].click()
        self.assertEqual(texts(w.vfxnodes), ["波  ×1"])
        w.on_filter_dropped(json.dumps({"vfx": vid}), "s2", "", 0)
        self.assertEqual(texts(w.vfxnodes), ["波  ×2"])
        self.assertIs(self.effects(w, "s1")[0]["graph"], self.effects(w, "s2")[0]["graph"])
        w.do_undo()
        self.assertEqual(texts(w.vfxnodes), ["波  ×1"])
        w.do_redo()
        self.assertEqual(texts(w.vfxnodes), ["波  ×2"])
        self.assertIs(self.effects(w, "s1")[0]["graph"], self.effects(w, "s2")[0]["graph"])
        w.vfxnodes.list.itemDoubleClicked.emit(w.vfxnodes.list.topLevelItem(0), 0)
        self.assertEqual(w.timeline.selected_id, "s1")
        self.assertEqual(w.nodes.tab_key, "vfx:" + vid)
        self.assertTrue(ng.is_path_graph(w.nodes.graph))

    def test_one_just_saved_is_picked_in_the_list(self):
        w = self.open()
        w.vfxnodes.show_kind("visual")
        vid = self.node(w)
        self.assertEqual((w.vfxnodes.tabs.current, w.vfxnodes.current()), ("path", vid))

    def test_the_effects_panel_shows_what_was_added(self):
        w = self.open()
        vid = self.node(w)
        self.select(w, "s2")
        w.effects._set_category("visual")
        w.apply_vfx_to_selected(vid)
        self.assertEqual(w.effects.category, "path")
        self.assertEqual(len(w.effects.boxes), 1)

    def test_two_that_share_one_show_their_graph(self):
        w = self.open()
        vid = self.node(w)
        w.add_vfx_to(["s2"], vid)
        self.select(w, "s1", "s2")
        self.assertEqual(w.node_clip(), "s1")

    def test_copied_here_and_pasted_in_another_project(self):
        w = self.open()
        self.node(w)
        want = render.Renderer().render(w.proj, 15, 320, 180)
        self.select(w, "s1")
        w.do_copy()
        other = make()
        other["tracks"][0]["clips"][:] = []
        edit.new_vfx_node(other, "別的")
        w = self.window(other)
        w.seek(0)
        w.do_paste()
        [c] = w.proj["tracks"][-1]["clips"]
        self.assertEqual(c["start_us"], 0)
        self.assertEqual([m["name"] for m in w.proj["vfx_nodes"].values()], ["別的", "波"])
        self.assertEqual(render.Renderer().render(w.proj, 15, 320, 180), want)

    def test_a_photo_a_video_and_an_empty_place_say_why_not(self):
        w = self.open()
        vid = self.node(w)
        before = json.loads(project.dumps(w.proj))
        for cid in ("photo", "video", ""):
            w.statusBar().clearMessage()
            self.shown.clear()
            w.on_filter_dropped(json.dumps({"vfx": vid}), cid, "", 0)
            self.assertIn(self.WHY, self.shown, cid)
        self.assertEqual(json.loads(project.dumps(w.proj)), before)

    def test_the_card_of_a_path_effect_is_refused_where_its_vfx_node_is(self):
        w = self.open()
        self.node(w)
        w.add_effects_to(["s2"], [WAVE])
        for source in ("s1", "s2"):                                      # (one that is shared, one that is not)
            card = lambda: json.dumps({"effect": self.effects(w, source)[0], "clip": source})
            before = json.loads(project.dumps(w.proj))
            for cid in ("photo", "video", ""):
                w.statusBar().clearMessage()
                self.shown.clear()
                w.on_filter_dropped(card(), cid, "", 0)
                self.assertIn(self.WHY, self.shown, (source, cid))
            w.layer_fx_drop(card(), "", 0)
            self.assertEqual(json.loads(project.dumps(w.proj)), before)
        self.select(w, "s1", "photo")
        w.on_filter_dropped(json.dumps({"effect": self.effects(w, "s2")[0], "clip": "s2"}), "photo", "", 0)
        self.assertEqual([len(self.effects(w, c)) for c in ("s1", "photo")], [2, 0])
        self.assertIn(self.WHY + "：另外 1 個片段沒有加上", self.shown)

    def test_of_several_those_that_can_get_it_and_the_rest_are_told(self):
        w = self.open()
        vid = self.node(w)
        self.select(w, "s2", "photo", "video")
        self.shown.clear()
        w.vfxnodes.applyRequested.emit(vid)
        self.assertEqual([len(self.effects(w, c)) for c in ("s2", "photo", "video")], [1, 0, 0])
        self.assertIn(self.WHY + "：另外 2 個片段沒有加上", self.shown)

    def test_a_new_one_from_the_menu(self):
        w = self.open()
        self.select(w, "s1", "s2")
        w.panels.show("effects")
        run_for()
        w.effects._set_category("path")
        with self.named("新"):
            submenu(w.effects, "路徑效果").actions()[0].trigger()
        [(vid, m)] = w.proj["vfx_nodes"].items()
        self.assertTrue(vfxtree.is_path(m))
        self.assertEqual([self.effects(w, c)[0]["vfx"] for c in ("s1", "s2")], [vid, vid])

    def test_to_the_library_and_back(self):
        w = self.open()
        vid = self.node(w)
        kept = []
        with self.named("波"), mock.patch.object(userlib, "save_preset", side_effect=lambda f, n, effects, root=None: kept.append(real(f, n, effects, root))):
            w.save_vfx_to_library(vid)
        w.vfxnodes.show_kind("visual")
        w._import_vfx({"name": os.path.basename(kept[0]), "path": kept[0]})
        new = next(v for v in w.proj["vfx_nodes"] if v != vid)
        self.assertEqual(w.proj["vfx_nodes"][new]["graph"], w.proj["vfx_nodes"][vid]["graph"])
        self.assertEqual(w.vfxnodes.tabs.current, "path")

    def test_a_card_let_go_in_the_effects_panel_is_held_to_the_same(self):
        w = self.open()
        self.node(w)
        w.add_effects_to(["photo"], ["builtin:invert"])
        [mine] = self.effects(w, "photo")
        card = json.dumps({"effect": self.effects(w, "s1")[0], "clip": "s1"})
        before = json.loads(project.dumps(w.proj))
        for drop in (lambda: w.effect_dropped(["photo"], card, 0), lambda: w.effect_swapped(["photo"], mine["id"], card),
                     lambda: w.effects_dropped(["photo", "s2"], card)):
            w.statusBar().clearMessage()
            self.shown.clear()
            drop()
            self.assertIn(self.WHY, self.shown)
        self.assertEqual(json.loads(project.dumps(w.proj)), before)
        w.effect_dropped(["s2"], card, 0)
        self.assertEqual(self.filters(w, "s2"), [fx.PATHFX])

    def preset(self, *refs):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        return userlib.save_preset(d, "p", [fx.new_effect(r, "") for r in refs])

    def filters(self, w, cid):
        return [e["filter"] for e in self.effects(w, cid)]

    def test_a_preset_leaves_its_path_effects_out_where_they_cannot_be(self):
        w = self.open()
        mixed, path = self.preset(WAVE, "builtin:invert"), self.preset(WAVE)
        self.select(w, "photo")
        w.use_effect_preset(mixed, "", None, clip_ids=True)
        self.assertEqual(self.filters(w, "photo"), ["builtin:invert"])
        self.assertIn(self.WHY, self.shown)
        w.do_undo()
        self.select(w, "s1", "photo", "video")
        w.use_effect_preset(mixed, "", None)
        self.assertEqual([self.filters(w, c) for c in ("s1", "photo", "video")], [[fx.PATHFX, "builtin:invert"], ["builtin:invert"], ["builtin:invert"]])
        w.do_undo()
        self.assertEqual([self.filters(w, c) for c in ("s1", "photo", "video")], [[], [], []])        # (one step)
        self.shown.clear()
        w.use_effect_preset(path, "", None)
        self.assertEqual([self.filters(w, c) for c in ("s1", "photo", "video")], [[fx.PATHFX], [], []])
        self.assertIn(self.WHY + "：另外 2 個片段沒有加上", self.shown)
        w.statusBar().clearMessage()
        self.select(w, "s2")
        self.shown.clear()
        w.use_effect_preset(mixed, "", None)
        self.assertEqual(self.filters(w, "s2"), [fx.PATHFX, "builtin:invert"])
        self.assertFalse([m for m in self.shown if self.WHY in m])

    def test_a_preset_of_path_effects_alone_adds_nothing_there(self):
        w = self.open()
        path, mixed = self.preset(WAVE, fx.PATHFX), self.preset(WAVE, "builtin:invert", "builtin:blur")
        def held():
            return {k: v for k, v in json.loads(project.dumps(w.proj)).items() if k != "info"}      # (not how long it has been open)
        before = held()
        self.select(w, "photo")
        for use in (lambda: w.use_effect_preset(path, "", None), lambda: w.use_effect_preset(path, "t1", 10 * S),
                    lambda: w.use_effect_preset(path, "", 0, clip_ids=False), lambda: w.use_preset_on(["photo"], path)):
            w.statusBar().clearMessage()
            self.shown.clear()
            use()
            self.assertIn(self.WHY, self.shown)
        self.assertEqual(held(), before)
        w.statusBar().clearMessage()
        self.shown.clear()
        w.use_effect_preset(mixed, "", 0, clip_ids=False)
        [c] = [c for c in project.walk_clips(w.proj["tracks"]) if c["type"] == "filter"]
        self.assertEqual([e["filter"] for e in c["effects"]], ["builtin:invert", "builtin:blur"])
        self.assertIn(self.WHY, self.shown)

    def test_a_page_to_look_at_only_changes_nothing(self):
        w = self.open()
        vid = self.node(w)
        w.set_page(DRAW)
        self.assertTrue(w.page_rules.protects())
        before = json.loads(project.dumps(w.proj))
        with mock.patch("PySide6.QtWidgets.QInputDialog.getText", side_effect=AssertionError("a name was asked for")):
            w.path_vfx.add_new(["s2"])
        w.add_vfx_to(["s2"], vid)
        w.add_vfx_to(["photo"], vid)
        w.add_vfx_filter_clip(vid)
        with self.named("別的"):
            w.save_effect_as_vfx(self.effects(w, "s1")[0]["id"])
        self.assertEqual(json.loads(project.dumps(w.proj)), before)
        w.set_page(EDIT)


real = userlib.save_preset


if __name__ == "__main__":
    unittest.main()
