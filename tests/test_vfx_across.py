"""What uses VFX Nodes taken to another project: ids are counted up in each (vn1 ...), so the same id there is another VFX Node. Whatever way it
goes, it has to look as it did where it came from, and what the other project had stays as it was."""
import copy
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

from kiasecut import edit, fx, nodegraph as ng, project, render, userlib, vfxtree  # noqa: E402
from test_path_vfx import WAVE, clip, shape  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000
INVERT = {"type": ng.FILTER, "ref": "builtin:invert"}
KINDS = ("path", "visual", "path group", "visual group")


def empty(*clips):
    p = project.new(640, 360, 30.0)
    p["tracks"][:] = [{"id": f"t{i}", "kind": "video", "name": f"V{i}", "clips": [c]} for i, c in enumerate(clips)]
    p["duration_us"] = 2 * S
    return project.link(p)


def through(p, cid, e, node):
    """`node` put between the Input and the Output of effect e."""
    n = edit.add_graph_node(p, cid, e["id"], node)
    edit.connect_graph(p, cid, e["id"], "input", n, ng.vecop_sockets(node)[0] if ng.is_vecop(node) else "src")
    edit.connect_graph(p, cid, e["id"], n, "output", "src")
    return n


def fill(h, kind, cid, other=None):
    """The first effect of clip cid made of a VFX Node of that kind (vn1), other: a clip that uses it too."""
    def fn(p):
        path = kind.startswith("path")
        e = edit.add_effect(p, cid, WAVE if path else fx.GRAPH)
        n = next(i for i, x in e["graph"]["nodes"].items() if ng.is_vecop(x)) if path else through(p, cid, e, dict(INVERT))
        if path:
            e["params"][ng.expose_key("amplitude")] = 40.0
        if kind.endswith("group"):
            gid = edit.group_graph_nodes(p, cid, e["id"], [n], "甲的")
            vid = e["graph"]["nodes"][gid]["vfx"]
        else:
            vid = edit.vfx_from_effect(p, cid, e["id"], "甲的")
        if other:
            edit.put_effect(p, other, e)
        return vid
    return h.do("fill", fn)


def source(kind):
    """(project, history, VFX Node id): two shapes, one in the middle and one aside, that use one VFX Node."""
    a, b = shape("s1"), shape("s2")
    b["transform"].update(x=0.6, y=0.5)
    p = empty(a, b)
    h = edit.History(p)
    vid = fill(h, kind, "s1", "s2")
    assert vid == "vn1", vid
    return p, h, vid


def target(kind):
    """A project whose vn1 is another VFX Node of that kind, used by a shape that is off the picture: (project, history, vn1 as it was)."""
    c = shape("mine", 3 * S)
    p = empty(c)
    h = edit.History(p)

    def fn(p):
        path = kind.startswith("path")
        e = edit.add_effect(p, "mine", fx.PATHFX if path else fx.GRAPH)
        n = through(p, "mine", e, {"type": ng.SOURCE, "kind": ng.VECTOR, "op": "twist"} if path else {"type": ng.FILTER, "ref": "builtin:pixelate"})
        if kind.endswith("group"):
            edit.group_graph_nodes(p, "mine", e["id"], [n], "乙的")
        else:
            edit.vfx_from_effect(p, "mine", e["id"], "乙的")
    h.do("own", fn)
    assert list(p["vfx_nodes"]) == ["vn1"]
    return p, h, copy.deepcopy(p["vfx_nodes"]["vn1"])


def picture(p, tracks=None):
    """The first frame (all a static compound has); there is something in it."""
    im = render.Renderer().render(p if tracks is None else dict(p, tracks=tracks), 0, 320, 180)
    assert len({im.pixel(x, y) for x in range(0, 320, 4) for y in range(0, 180, 4)}) > 1, "nothing to see"
    return im


def far_off(a, b):
    """How many pixels of two pictures differ by more than rounding does."""
    return sum(max(abs(m - n) for m, n in zip(a.pixelColor(x, y).getRgb(), b.pixelColor(x, y).getRgb())) > 2
               for x in range(a.width()) for y in range(a.height()))


def reopened(p):
    return project.normalize(json.loads(project.dumps(p)))


def users(p):
    """{VFX Node id: how many use it}, those nobody uses left out."""
    n = {k: len(v) for k, v in project.vfx_uses(p).items()}
    for k, v in vfxtree.users(p).items():
        n[k] = n.get(k, 0) + v
    return {k: v for k, v in n.items() if v}


class Across(unittest.TestCase):
    def check(self, a, b, was):
        """b looks like a - now, and opened again - and its own VFX Node is what it was."""
        want = picture(a)
        self.assertNotEqual(want, picture(empty(*[dict(copy.deepcopy(c), effects=[]) for c in project.walk_clips(a["tracks"]) if c["id"] in ("s1", "s2")])),
                            "the effect shows nothing")
        self.assertEqual(picture(b), want)
        self.assertEqual(picture(reopened(b)), want)
        self.assertEqual(b["vfx_nodes"]["vn1"], was)

    def each(self, fn):
        """fn((project, history, id) of source, (project, history, its vn1) of target), for every two kinds."""
        for kind in KINDS:
            for theirs in KINDS:
                with self.subTest(brought=kind, there=theirs):
                    fn(source(kind), target(theirs))


class ClipsPasted(Across):
    def test_clips(self):
        def go(one, two):
            (a, _h, _v), (b, hb, was) = one, two
            hb.do("paste", lambda r: edit.paste_clips(r, r, edit.copy_clips(a, ["s1", "s2"], a), 0))
            self.check(a, b, was)
            self.assertEqual(sorted(users(b).values()), [1, 2])                # (both still use the one brought)
            hb.undo()
            self.assertEqual(list(b["vfx_nodes"]), ["vn1"])
            hb.redo()
            self.check(a, b, was)
        self.each(go)

    def test_the_same_again_uses_what_came_the_first_time(self):
        def go(one, two):
            (a, _h, _v), (b, hb, was) = one, two
            for at in (0, 5 * S):
                hb.do("paste", lambda r: edit.paste_clips(r, r, edit.copy_clips(a, ["s1", "s2"], a), at))
            self.assertEqual(sorted(users(b).values()), [1, 4])
            self.assertEqual(len(b["vfx_nodes"]), 2)
        self.each(go)

    def test_changed_there_in_between_it_comes_as_it_is_now(self):
        a, ha, vid = source("path")
        b, hb, was = target("path")
        paste = lambda at: hb.do("paste", lambda r: edit.paste_clips(r, r, edit.copy_clips(a, ["s1", "s2"], a), at))
        paste(5 * S)
        e = edit.find(a, "s1")[1]["effects"][0]
        ha.do("straight through", edit.connect_graph, "s1", e["id"], "input", "output", "src")
        paste(0)
        self.assertEqual(sorted(users(b).values()), [1, 2, 2])
        self.assertEqual(picture(b), picture(a))

    def test_a_group_clip_brings_what_its_clips_use(self):
        def go(one, two):
            (a, ha, _v), (b, hb, was) = one, two
            g = ha.do("group", lambda r: edit.make_group(r, r, ["s1", "s2"]))
            hb.do("paste", lambda r: edit.paste_clips(r, r, edit.copy_clips(a, [g["id"]], a), 0))
            self.assertEqual(picture(b), picture(a))
            self.assertEqual(picture(reopened(b)), picture(a))
            self.assertEqual(b["vfx_nodes"]["vn1"], was)
            self.assertEqual(sorted(users(b).values()), [1, 2])
        self.each(go)

    def test_groups_inside_a_shared_one_and_inside_each_other(self):
        for shared in (False, True):
            with self.subTest(shared=shared):
                a, ha, _v = source("visual group")

                def deeper(r):
                    for c in ("s2",):
                        edit.remove_effect(r, c, edit.find(r, c)[1]["effects"][0]["id"])
                    e = edit.find(r, "s1")[1]["effects"][0]
                    edit.group_graph_nodes(r, "s1", e["id"], [i for i, n in e["graph"]["nodes"].items() if n["type"] == ng.GROUP], "外")
                    if shared:
                        edit.vfx_from_effect(r, "s1", e["id"], "全")
                    edit.put_effect(r, "s2", e)
                ha.do("deeper", deeper)
                b, hb, was = target("visual group")
                hb.do("more", lambda r: edit.new_vfx_node(r, "二"))
                hb.do("more", lambda r: edit.new_vfx_node(r, "三"))
                hb.do("paste", lambda r: edit.paste_clips(r, r, edit.copy_clips(a, ["s1", "s2"], a), 0))
                self.check(a, b, was)
                self.assertEqual(len(b["vfx_nodes"]), 3 + len(a["vfx_nodes"]))

    def test_a_path_group_used_in_a_picture_graph_stays_a_path_one(self):
        a, ha, vid = source("path group")

        def fn(r):
            e = edit.add_effect(r, "s1", fx.GRAPH)
            edit.add_vfx_group(r, "s1", e["id"], vid)
            edit.remove_effect(r, "s1", edit.find(r, "s1")[1]["effects"][0]["id"])
        ha.do("in a picture's", fn)
        b, hb, _was = target("visual")
        hb.do("paste", lambda r: edit.paste_clips(r, r, edit.copy_clips(a, ["s1"], a), 0))
        self.assertEqual([vfxtree.is_path(m) for m in b["vfx_nodes"].values()], [False, True])


class SameProject(unittest.TestCase):
    def test_a_copy_is_one_more_user_changed_since_or_not(self):
        a, h, vid = source("path")
        payload = edit.copy_clips(a, ["s1"], a)
        n = h.do("node", edit.add_graph_node, "s2", edit.find(a, "s2")[1]["effects"][0]["id"], {"type": ng.SOURCE, "kind": ng.VECTOR, "op": "round"})
        [c] = h.do("paste", lambda r: edit.paste_clips(r, r, payload, 5 * S))
        self.assertEqual(users(a), {vid: 3})
        self.assertIn(n, c["effects"][0]["graph"]["nodes"])

    def test_deleted_since_it_comes_back(self):
        a, h, vid = source("path")
        want = picture(a)
        payload = edit.copy_clips(a, ["s1", "s2"], a)
        h.do("gone", edit.delete_many, ["s1", "s2"])
        h.do("gone", edit.delete_vfx_node, vid)
        h.do("paste", lambda r: edit.paste_clips(r, r, payload, 0))
        self.assertEqual(picture(a), want)
        self.assertEqual([m["name"] for m in a["vfx_nodes"].values()], ["甲的"])


class Presets(Across):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)

    def put(self, h, effects):
        def fn(r):
            for cid in ("s1", "s2"):
                for e in effects:
                    edit.put_effect(r, cid, e)
        h.do("preset", fn)

    def test_a_shared_effect_kept_as_a_preset_is_one_of_its_own(self):
        def go(one, two):
            (a, _h, _v), (b, hb, was) = one, two
            file = userlib.save_preset(self.dir, "x", [edit.find(a, "s1")[1]["effects"][0]])
            with open(file, encoding="utf-8") as fh:
                self.assertNotIn("vfx", json.load(fh)["effects"][0])
            hb.do("shapes", lambda r: r["tracks"].extend({"id": "x" + c["id"], "kind": "video", "name": "", "clips": [dict(copy.deepcopy(c), effects=[])]}
                                                       for c in project.walk_clips(a["tracks"])))
            self.put(hb, userlib.load_preset(file))
            self.check(a, b, was)
        self.each(go)

    def test_a_file_from_before_that_still_says_which(self):
        a, _h, vid = source("path")
        file = os.path.join(self.dir, "old.kcfx")
        with open(file, "w", encoding="utf-8") as fh:
            json.dump({"format": "kiasecut-preset", "version": 24, "effects": [edit.find(a, "s1")[1]["effects"][0]]}, fh)
        [e] = userlib.load_preset(file)
        self.assertNotIn("vfx", e)
        self.assertTrue(e["graph"]["nodes"])


class GroupsKept(unittest.TestCase):
    """存到 Library of a VFX Node that is a group: the file holds a whole node graph."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)

    def put(self, effect):
        p = empty(shape("s1"))
        h = edit.History(p)
        vid = h.do("import", edit.new_vfx_node, "x", effect["graph"], effect.get("sources") or {}, effect["params"])
        h.do("use", edit.add_vfx_effect, "s1", vid)
        return p

    def test_saved_brought_in_and_used_it_draws(self):
        for kind in ("visual group", "path group"):
            with self.subTest(kind):
                a, h, vid = source(kind)
                h.do("one", edit.delete_many, ["s2"])
                plain = picture(empty(shape("s1")))
                [e] = userlib.load_preset(userlib.save_preset(self.dir, kind, [edit.vfx_as_effect(a, vid)]))
                self.assertEqual(ng.validate.problems(e["graph"]), [])
                got = picture(self.put(e))
                self.assertNotEqual(got, plain)
                if kind == "visual group":
                    self.assertEqual(got, picture(a))

    def broken(self, *nodes, links=()):
        """The file such a group was saved as before: the nodes inside it alone."""
        graph = {"nodes": {f"n{i}": dict(n, x=0.0, y=0.0) for i, n in enumerate(nodes)},
                 "links": [{"from": a, "to": b, "socket": s} for a, b, s in links]}
        file = os.path.join(self.dir, "old.kcfx")
        with open(file, "w", encoding="utf-8") as fh:
            json.dump({"format": "kiasecut-preset", "version": 23, "effects": [{"filter": fx.GRAPH, "params": ng.default_params(graph), "graph": graph}]}, fh)
        return file

    def test_a_file_saved_broken_is_put_right_when_there_is_one_way(self):
        invert, pixelate = INVERT, {"type": ng.FILTER, "ref": "builtin:pixelate"}
        whole = empty(shape("s1"))
        e = edit.add_effect(whole, "s1", fx.GRAPH)
        through(whole, "s1", e, dict(INVERT))
        [one] = userlib.load_preset(self.broken(invert))
        self.assertEqual(picture(self.put(one)), picture(whole))
        [two] = userlib.load_preset(self.broken(invert, pixelate, links=[("n0", "n1", "src")]))
        self.assertEqual({(l["from"], l["to"]) for l in two["graph"]["links"]}, {("input", "n0"), ("n0", "n1"), ("n1", "output")})
        [made] = userlib.load_preset(self.broken({"type": ng.SOURCE, "kind": ng.VECTOR, "op": "line"}))      # (it takes nothing)
        self.assertEqual({(l["from"], l["to"]) for l in made["graph"]["links"]}, {("n0", "output")})

    def test_a_path_group_saved_broken_is_a_path_effect_again(self):
        """(The program that saved it knew no path VFX Nodes: the file says it is a picture's.)"""
        wave = {"type": ng.SOURCE, "kind": ng.VECTOR, "op": "wave"}
        whole = empty(shape("s1"))
        e = edit.add_effect(whole, "s1", fx.PATHFX)
        through(whole, "s1", e, dict(wave))
        [got] = userlib.load_preset(self.broken(wave))
        self.assertEqual(got["filter"], fx.PATHFX)
        self.assertEqual(ng.validate.problems(got["graph"]), [])
        p = self.put(got)
        self.assertEqual(picture(p), picture(whole))
        self.assertNotEqual(picture(p), picture(empty(shape("s1"))))
        self.assertTrue(vfxtree.is_path(p["vfx_nodes"]["vn1"]))

    def test_what_is_put_back_wrong_is_said_too(self):
        wave = {"type": ng.SOURCE, "kind": ng.VECTOR, "op": "wave"}
        with self.assertRaisesRegex(ValueError, "重新存"):                 # (outlines in, a picture out: neither kind of graph)
            userlib.load_preset(self.broken(wave, INVERT, links=[("n0", "n1", "src")]))

    def test_one_that_cannot_be_is_said(self):
        for nodes in ((INVERT, INVERT), ({"type": ng.FILTER, "ref": "builtin:nodes/mix"},),
                      ({"type": ng.GROUP, "vfx": "vn1", "label": "g", "inputs": [{"name": "in1", "label": ""}], "outputs": [{"name": "out1", "label": ""}]},)):
            with self.assertRaisesRegex(ValueError, "重新存"):
                userlib.load_preset(self.broken(*nodes))


class Packed(Across):
    """Ways that keep no VFX Nodes: what uses one comes as effects of their own; only the groups are VFX Nodes again."""

    def test_a_compound_through_the_library(self):
        def go(one, two):
            (a, ha, _v), (b, hb, was) = one, two
            g = ha.do("group", lambda r: edit.make_group(r, r, ["s1", "s2"]))
            d = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, d, True)
            pack = userlib.load_compound(userlib.save_compound(d, d, "x", a, g["compound_id"]))
            hb.do("place", lambda r: edit.place_library_compound(r, r, pack, None, 0))
            self.assertEqual(picture(b), picture(a))
            self.assertEqual(picture(reopened(b)), picture(a))
            self.assertEqual(b["vfx_nodes"]["vn1"], was)
            self.assertLessEqual(len(b["vfx_nodes"]), 2)              # (a group two of its clips use is one VFX Node)
        self.each(go)

    def test_groups_in_groups_through_the_library(self):
        a, ha, _v = source("visual group")

        def deeper(r):
            e = edit.find(r, "s1")[1]["effects"][0]
            edit.group_graph_nodes(r, "s1", e["id"], [i for i, n in e["graph"]["nodes"].items() if n["type"] == ng.GROUP], "外")
        ha.do("deeper", deeper)
        g = ha.do("group", lambda r: edit.make_group(r, r, ["s1", "s2"]))
        b, hb, was = target("visual group")
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        pack = userlib.load_compound(userlib.save_compound(d, d, "x", a, g["compound_id"]))
        hb.do("place", lambda r: edit.place_library_compound(r, r, pack, None, 0))
        self.assertEqual(picture(b), picture(a))
        self.assertEqual(picture(reopened(b)), picture(a))
        self.assertEqual(b["vfx_nodes"]["vn1"], was)

    def test_a_scene_file_of_kiaselive(self):
        from kiaselive import pack
        def go(one, two):
            (a, ha, _v), (b, hb, was) = one, two
            g = ha.do("group", lambda r: edit.make_group(r, r, ["s1", "s2"]))
            got, kid = reopened(a), g["compound_id"]
            got["compounds"][kid]["static"] = True
            new = hb.do("merge", lambda r: pack.merge(r, got, kid))
            self.assertEqual(picture(b, b["compounds"][new]["tracks"]), picture(a, a["compounds"][kid]["tracks"]))
            self.assertEqual(b["vfx_nodes"]["vn1"], was)
        self.each(go)


class Design(Across):
    """KiaseDesign's documents hold VFX Nodes too: the groups of its node editor, and what is pasted from KiaseCut."""

    def document(self, kind, cid, mine=False):
        from kiasedesign import document
        root, kid = document.new((640, 360))
        lvl = root["compounds"][kid]
        clips = [shape(cid)] if mine else [shape("s1"), shape("s2")]
        for i, c in enumerate(clips):
            c["transform"].update(x=0.6 * i, y=0.5 * i)
            lvl["tracks"].append({"id": f"{cid}{i}", "kind": "video", "name": "", "clips": [c]})
        project.link(root)
        edit.flatten_static(lvl, root["fps"])
        made = target(kind)[0] if mine else source(kind)[0]
        root["vfx_nodes"] = copy.deepcopy(made["vfx_nodes"])
        for c in project.walk_clips(lvl["tracks"]):
            c["effects"] = copy.deepcopy(edit.find(made, c["id"])[1]["effects"])
        project.link(root)
        if mine:
            lvl["tracks"].clear()                                       # (nothing of its own to see: only its VFX Node)
        return root, kid

    def look(self, root, kid):
        from kiasedesign import document
        im = document.picture(root, kid, None)
        assert len({im.pixel(x, y) for x in range(0, 640, 8) for y in range(0, 360, 8)}) > 1, "nothing to see"
        return im

    def test_layers_artboards_and_the_system_clipboard(self):
        from kiasedesign import clipboard, document, sysclip
        for kind in KINDS:
            for theirs in KINDS:
                for how in ("layers", "artboard", "json"):
                    with self.subTest(brought=kind, there=theirs, how=how):
                        a, ka = self.document(kind, "a")
                        b, kb = self.document(theirs, "mine", mine=True)
                        was = copy.deepcopy(b["vfx_nodes"]["vn1"])
                        payload = (clipboard.copy_artboards(a, [ka]) if how == "artboard" else clipboard.copy_layers(a, ka, ["s1", "s2"]))
                        if how == "json":
                            payload = sysclip.from_json(sysclip.to_json(payload))
                        edit.ROOTS.append(b)
                        try:
                            if how == "artboard":
                                [kb] = clipboard.paste_artboards(b, document.page_of(b, kb), payload)
                            else:
                                clipboard.paste_layers(b, payload, kb)
                        finally:
                            edit.ROOTS.pop()
                        self.assertEqual(self.look(b, kb), self.look(a, ka))
                        self.assertEqual(b["vfx_nodes"]["vn1"], was)
                        self.assertEqual(list(users(b).values()), [2])

    def test_into_kiasecut_and_from_it(self):
        from kiasedesign import clipboard, sysclip
        for kind in KINDS:
            for theirs in KINDS:
                with self.subTest(brought=kind, there=theirs):
                    a, ka = self.document(kind, "a")
                    b, hb, was = target(theirs)
                    d = tempfile.mkdtemp()
                    self.addCleanup(shutil.rmtree, d, True)
                    payload = sysclip.from_json(sysclip.to_json(clipboard.copy_artboards(a, [ka])))
                    [c] = hb.do("paste", lambda r: sysclip.into_kiasecut(r, r, payload, 0, d))
                    self.assertEqual(b["vfx_nodes"]["vn1"], was)
                    tracks = [t for t in c["compound"]["tracks"] if t["name"] not in ("背景", "邊框")]
                    self.assertEqual(picture(b, tracks), picture(a, a["compounds"][ka]["tracks"]))

                    p, _h, _v = source(kind)
                    doc, kd = self.document(theirs, "mine", mine=True)
                    was = copy.deepcopy(doc["vfx_nodes"]["vn1"])
                    got = sysclip.from_json(sysclip.from_kiasecut(edit.copy_clips(p, ["s1", "s2"], p), (640, 360)))
                    edit.ROOTS.append(doc)
                    try:
                        clipboard.paste_layers(doc, sysclip.for_design(got)[0], kd)
                    finally:
                        edit.ROOTS.pop()
                    self.assertEqual(doc["vfx_nodes"]["vn1"], was)
                    self.assertEqual(far_off(picture(doc, doc["compounds"][kd]["tracks"]), picture(p)), 0)      # (its place is rounded)

    def test_a_component_and_a_style(self):
        from kiasedesign import clipboard, sysclip
        for kind in KINDS:
            with self.subTest(kind):
                a, ka = self.document(kind, "a")
                b, kb = self.document(kind, "mine", mine=True)
                was = copy.deepcopy(b["vfx_nodes"]["vn1"])
                style = json.loads(json.dumps(sysclip.from_json(sysclip.to_json(clipboard.copy_style(edit.find(a["compounds"][ka], "s1")[1], a)))))
                b["compounds"][kb]["tracks"].append({"id": "n", "kind": "video", "name": "", "clips": [shape("s1")]})
                edit.ROOTS.append(b)
                try:
                    clipboard.paste_style(b, b["compounds"][kb], "s1", style)
                finally:
                    edit.ROOTS.pop()
                project.link(b)
                self.assertEqual(b["vfx_nodes"]["vn1"], was)
                one = [t for t in a["compounds"][ka]["tracks"] if t["clips"] and t["clips"][0]["id"] == "s1"]
                self.assertEqual(picture(b, b["compounds"][kb]["tracks"]), picture(a, one))

    def test_masters_bring_theirs(self):
        from kiasedesign import clipboard, sysclip
        a, ha, _v = source("path")
        g = ha.do("group", lambda r: edit.make_group(r, r, ["s1", "s2"]))
        a["compounds"][g["compound_id"]]["params"] = []
        named = {g["compound_id"]: "元件"}
        clips = edit.copy_clips(a, [g["id"]], a)
        masters = {"compounds": clips["compounds"], "components": named, "sets": {}, "vfx_nodes": clips["vfx_nodes"]}
        b, _hb, was = target("visual")
        (p,) = clipboard.bring_masters(b, [sysclip._stored_clips(clips)], masters, pages=False)
        edit.paste_clips(b, b, p, 0)
        self.assertEqual(picture(b), picture(a))
        self.assertEqual(b["vfx_nodes"]["vn1"], was)


if __name__ == "__main__":
    unittest.main()
