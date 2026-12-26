"""KiaseDesign files in a KiaseCut project (kiasecut/importers/kdesign.py, kiasecut/ui/designlink.py): an artboard comes in as
a static compound whose layers are clips marked with their layer ids (every kind of layer the demo document has, a picture,
groups), one artboard or several (the picker), never the pasteboard; the file changed is merged three-way, value by value -
what was changed in KiaseCut stays, the rest follows the file, layers are added in their place and removed (asked about
when they were changed here), inside groups too; a missing, damaged, too new file or a deleted artboard leaves the compound
alone and is said once; 重新連結, 中斷連結, 在 KiaseDesign 中編輯 (the launch stubbed); saved and opened again the link, the
snapshots and the user's changes are intact, also with the file gone; and a project without a link never reaches any of it."""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tests  # noqa: E402,F401  (its home comes first: the folders set below are this file's own)
TMP = tempfile.mkdtemp(prefix="kdlink-")
os.environ["XDG_CACHE_HOME"] = os.path.join(TMP, "cache")          # (KiaseDesign's cache: never the user's)

import numpy as np  # noqa: E402
from PySide6.QtCore import QEvent, QSettings, Qt  # noqa: E402
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, os.path.join(TMP, "settings"))
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, os.path.join(TMP, "settings"))
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu  # noqa: E402

APP = QApplication.instance() or QApplication([])

from kiasecut import curves, edit, fx, library, project, workspace  # noqa: E402
from kiasecut.importers import kdesign as link  # noqa: E402
from kiasedesign import document, kdesign  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
US = 1_000_000


def pixels(img):
    img = img.convertToFormat(QImage.Format_RGBA8888)
    return np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.width(), 4).astype(int)


def png(path, colour, size=(60, 40)):
    img = QImage(*size, QImage.Format_ARGB32)
    img.fill(QColor(colour))
    for x in range(0, size[0], 7):
        img.setPixelColor(x, x % size[1], QColor("#000000"))
    img.save(path)
    return path.replace("\\", "/")


def make_design(path, pic):
    """A .kdesign with two artboards and a pasteboard: the demo document (shapes, a text, a group with a node effect, a
    boolean group) plus a picture; "Second" (transparent, one square); a circle on the pasteboard. Its (root, first artboard)."""
    root, kid = document.demo()
    edit.ROOTS.append(root)
    try:
        level = root["compounds"][kid]
        c = library.place_item(level, dict(library.probe(pic), path=pic, name="Photo"), None, 0)
        edit.rename_clip(level, c["id"], "Photo")
        edit.flatten_static(level, root["fps"])
        pg = document.pages(root)[0]
        second = document.add_artboard(root, pg, (400, 300), "Second")
        root["compounds"][second]["design_fill_on"] = False
        document._shape(root, root["compounds"][second], "shape.rect", "#ff0000", "#000000", "Red", 0, 0, 100, 100)
        edit.flatten_static(root["compounds"][second], root["fps"])
        pb = document.pasteboard(root, pg)
        document._shape(root, root["compounds"][pb], "shape.circle", "#00ff00", "#000000", "Scrap", 0, 0, 50, 50)
        edit.flatten_static(root["compounds"][pb], root["fps"])
    finally:
        edit.ROOTS.pop()
    kdesign.write(path, root, preview=False)
    return root, kid


def change_file(path, fn):
    """What KiaseDesign does: the file opened, fn(root, {layer name: (level, clip)}, first artboard) run, saved in its place."""
    root, kept = kdesign.read(path)
    edit.ROOTS.append(root)
    try:
        board = document.first_artboard(root)
        fn(root, layers_of(root), root["compounds"][board])
        for kid in document.artboard_ids(root):
            edit.flatten_static(root["compounds"][kid], root["fps"])
    finally:
        edit.ROOTS.pop()
    project.link(root)
    kdesign.write(path, root, kept, preview=False)


def layers_of(root):
    """{clip name: (the compound it is in, clip)} of every clip of every compound."""
    out = {}
    for comp in root["compounds"].values():
        for t in comp["tracks"]:
            for c in t["clips"]:
                out.setdefault(project.clip_name(c), (comp, c))
    return out


def keyframes(level, cid, key, a, b):
    """Two keyframes on a clip's transform value (as the user makes them)."""
    edit.set_param(level, cid, "transform", key, a)
    edit.toggle_key(level, cid, "transform", key, 0)
    edit.set_param(level, cid, "transform", key, b, t=20000)


def names(comp):
    """The compound's layer names, the bottom one first."""
    return [project.clip_name(c) for t in comp["tracks"] for c in t["clips"]]


def stored(p):
    return json.loads(project.dumps(p))


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="case-", dir=TMP).replace("\\", "/")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.folder = self.dir + "/proj"
        self.media = self.folder + "/Media"
        os.makedirs(self.media)
        self.pic = png(self.dir + "/photo.png", "#3355ff")
        self.file = self.folder + "/design.kdesign"
        self.doc_root, self.board = make_design(self.file, self.pic)

    def imported(self, boards=None, size=(1920, 1080)):
        """(project, [compound ids]) with the file's artboards (all, or the ones named) brought in."""
        p = project.new(*size, 30)
        doc = link.read(self.file)
        ids = [a["id"] for a in link.artboards(doc) if boards is None or a["name"] in boards]
        return p, link.import_artboards(p, doc, ids, self.media, self.folder)

    def update(self, p, kid, keep=()):
        return link.merge(p, kid, link.read(self.file), self.media, keep)


class ImportTests(Base):
    def test_one_artboard_every_layer_a_clip(self):
        p, (kid,) = self.imported(["畫板 1"])
        comp = p["compounds"][kid]
        self.assertEqual((comp["name"], comp["width"], comp["height"], comp["static"]), ("畫板 1", 1280, 840, True))
        self.assertEqual((comp["design_fill_on"], comp["design_fill"], comp["design_clip"]), (True, "#ffffff", True))
        self.assertNotIn(kid, project.group_compounds(p))                # (in the compound list)
        self.assertEqual(names(comp), ["自訂純色", "Background", "Rectangle", "Ellipse", "Boolean", "Title", "Group", "Photo"])
        self.assertEqual({t: len(t["clips"]) for t in ()}, {})
        self.assertTrue(all(len(t["clips"]) == 1 for t in comp["tracks"]))        # (a layer a track)
        # every layer of the file, inside its groups too, is a clip marked with its id there; the clips' own ids are new
        src = self.doc_root["compounds"]
        want = {c["id"] for k in link._deps(src, self.board) for t in src[k]["tracks"] for c in t["clips"]} | {link.FILL_ID}
        got = {c[link.MARK]["id"]: c for c in project.all_clips(p) if link.MARK in c}
        self.assertEqual(set(got), want)
        self.assertEqual(len({c["id"] for c in project.all_clips(p)}), len(list(project.all_clips(p))))
        self.assertFalse({c["id"] for c in got.values()} & want)
        kinds = {project.clip_name(c): c["type"] for c in got.values()}
        self.assertEqual((kinds["Title"], kinds["Group"], kinds["Boolean"], kinds["Photo"], kinds["Star"]), ("text", "group", "group", "image", "image"))
        inside = layers_of(p)
        self.assertEqual(names(inside["Square"][0]), ["Square", "Hole"])
        self.assertEqual(inside["Square"][0]["matte"].get("boolean"), "subtract")
        self.assertTrue(any(e.get("graph") for e in inside["Star"][1].get("effects") or []))
        self.assertIs(inside["Boolean"][1]["tracks"], inside["Square"][0]["tracks"])       # (linked: a group shows its content)
        # the link: which file (relative: it is in the project folder), which artboard, what the file was
        l = comp[link.KEY]
        self.assertEqual((l["file"], l["artboard"], l["frame"]), ("design.kdesign", self.board, 0))
        self.assertEqual(l["hash"], kdesign.file_hash(self.file))
        self.assertEqual((l["mtime"], l["size"]), (os.stat(self.file).st_mtime_ns, os.path.getsize(self.file)))
        self.assertEqual(set(l["layers"]), want)
        # the pictures are in the project's Media folder; nothing points into KiaseDesign's cache
        photo = inside["Photo"][1]["media"]["path"]
        self.assertEqual(os.path.dirname(photo), self.media + "/" + link.FOLDER)
        self.assertTrue(os.path.isfile(photo))
        paths = []
        library.map_paths(p, lambda path, _r, _c: paths.append(path) or path)
        self.assertTrue(paths)
        self.assertFalse([x for x in paths if x.startswith(os.environ["XDG_CACHE_HOME"])])
        self.assertTrue(all(os.path.isfile(x) for x in paths if x.startswith(self.folder)), paths)
        # the pasteboard never comes in
        self.assertNotIn("Scrap", layers_of(p))
        # nothing counts as changed here; an update with the same file changes nothing
        self.assertEqual(link.doomed(p, kid, link.read(self.file)), [])
        before = stored(p)
        r = self.update(p, kid)
        self.assertEqual((r.added, r.removed, r.kept, r.changed), ([], [], [], 0))
        self.assertEqual(stored(p), before)

    def test_it_draws_what_kiasedesign_draws(self):
        p, (kid,) = self.imported(["畫板 1"])
        want = pixels(document.picture(link.read(self.file).root, self.board))          # (over its fill)
        got = pixels(document.picture(p, kid, fill=False))                              # (the fill is a layer here)
        self.assertEqual(got.shape, want.shape)
        self.assertLessEqual(np.abs(got - want).max(), 2)
        self.assertGreater(len(np.unique(got.reshape(-1, 4), axis=0)), 5)

    def test_several_artboards(self):
        doc = link.read(self.file)
        self.assertEqual([(a["name"], a["width"], a["height"], a["page"]) for a in link.artboards(doc)],
                         [("畫板 1", 1280, 840, "頁面 1"), ("Second", 400, 300, "頁面 1")])
        self.assertEqual(link.picture(doc, link.artboards(doc)[1]["id"], 80).width(), 80)
        p, (kid,) = self.imported(["Second"])                             # (the one chosen)
        comp = p["compounds"][kid]
        self.assertEqual((comp["name"], comp["width"], comp["height"]), ("Second", 400, 300))
        self.assertEqual(names(comp), ["Red"])                             # (transparent: no fill layer)
        self.assertEqual(len(link.links(p)), 1)
        both = link.import_artboards(p, doc, [a["id"] for a in link.artboards(doc)], self.media, self.folder)
        self.assertEqual(both[1], kid)                                     # (linked already: used again)
        self.assertEqual(len(link.links(p)), 2)
        self.assertEqual(p["compounds"][both[0]]["name"], "畫板 1")
        self.assertEqual(len({c["id"] for c in project.all_clips(p)}), len(list(project.all_clips(p))))
        # each follows its own artboard
        change_file(self.file, lambda root, L, board: edit.set_param(L["Red"][0], L["Red"][1]["id"], "transform", "x", 0.4))
        self.update(p, both[0])
        self.update(p, kid)
        self.assertEqual(layers_of(p)["Red"][1]["transform"]["x"], 0.4)

    def test_a_file_outside_the_project_folder_is_named_whole(self):
        other = self.dir + "/elsewhere.kdesign"
        shutil.copy(self.file, other)
        p = project.new(640, 360, 30)
        doc = link.read(other)
        (kid,) = link.import_artboards(p, doc, [self.board], self.media, self.folder)
        self.assertEqual(p["compounds"][kid][link.KEY]["file"], other)
        self.assertEqual(link.file_of(p["compounds"][kid][link.KEY], self.folder), other)
        self.assertEqual(link.file_of({"file": "design.kdesign"}, self.folder), self.file)

    def test_reading_a_design_leaves_the_project_s_name(self):
        project.shown_name = "我的專案"
        link.read(self.file)
        self.assertEqual(project.shown_name, "我的專案")


class MergeTests(Base):
    def setUp(self):
        super().setUp()
        self.p, (self.kid,) = self.imported(["畫板 1"])
        self.comp = self.p["compounds"][self.kid]

    def clip(self, name):
        return layers_of(self.p)[name]

    def test_the_look_follows_the_file(self):
        was = {n: c["id"] for n, (_l, c) in layers_of(self.p).items()}

        def there(root, L, board):
            lvl, c = L["Rectangle"]
            edit.set_param(lvl, c["id"], "transform", "x", 0.3)
            c["asset"]["color"] = [1.0, 0.0, 0.0, 1.0]
            c["asset"]["w"] = 500
            edit.rename_clip(lvl, c["id"], "Box")
            L["Title"][1]["text"]["content"] = "Hello"
            edit.set_param(L["Star"][0], L["Star"][1]["id"], "transform", "rotation", 45.0)       # (inside a group)
        change_file(self.file, there)
        r = self.update(self.p, self.kid)
        self.assertGreaterEqual(r.changed, 3)
        lvl, c = self.clip("Box")
        self.assertEqual(c["id"], was["Rectangle"])                       # (the same clip: found by its layer id, not its name)
        self.assertEqual((c["transform"]["x"], c["asset"]["color"], c["asset"]["w"]), (0.3, [1.0, 0.0, 0.0, 1.0], 500))
        self.assertTrue(os.path.isfile(c["media"]["path"]))
        self.assertEqual(c["media"]["width"], 500)
        self.assertEqual(self.clip("Title")[1]["text"]["content"], "Hello")
        self.assertEqual(self.clip("Star")[1]["transform"]["rotation"], 45.0)
        self.assertEqual({n: k["id"] for n, (_l, k) in layers_of(self.p).items() if n != "Box"},
                         {n: i for n, i in was.items() if n != "Rectangle"})
        want = pixels(document.picture(link.read(self.file).root, self.board))
        self.assertLessEqual(np.abs(pixels(document.picture(self.p, self.kid, fill=False)) - want).max(), 2)
        self.assertEqual(self.comp[link.KEY]["hash"], kdesign.file_hash(self.file))

    def test_what_was_made_here_stays_value_by_value(self):
        lvl, c = self.clip("Rectangle")
        cid = c["id"]
        edit.ROOTS.append(self.p)
        try:
            keyframes(lvl, cid, "x", -0.9, 0.9)
            edit.set_param(lvl, cid, "transform", "opacity", 0.5)
            edit.add_effect(lvl, cid, fx.GRAPH)
            c["expr"] = {"transform.rotation": "time * 10"}
        finally:
            edit.ROOTS.pop()
        project.link(self.p)
        mine_x = copy.deepcopy(c["transform"]["x"])
        self.assertTrue(curves.is_animated(mine_x))

        def there(root, L, board):
            lvl2, k = L["Rectangle"]
            edit.set_param(lvl2, k["id"], "transform", "x", 0.1)           # (animated here: KiaseCut's stays)
            edit.set_param(lvl2, k["id"], "transform", "y", -0.2)          # (not touched here: follows)
            edit.set_param(lvl2, k["id"], "transform", "opacity", 0.8)     # (changed in both: KiaseCut's stays)
            k["asset"]["color"] = [0.0, 1.0, 0.0, 1.0]
            edit.add_effect(lvl2, k["id"], fx.GRAPH)                       # (an effect of the file's)
        change_file(self.file, there)
        self.update(self.p, self.kid)
        _lvl, c = self.clip("Rectangle")
        self.assertEqual(c["id"], cid)
        self.assertEqual(c["transform"]["x"], mine_x)
        self.assertEqual(c["transform"]["y"], -0.2)
        self.assertEqual(c["transform"]["opacity"], 0.5)
        self.assertEqual(c["asset"]["color"], [0.0, 1.0, 0.0, 1.0])
        self.assertEqual(c["expr"], {"transform.rotation": "time * 10"})
        self.assertEqual(len(c["effects"]), 2)                            # (the one made here and the file's)
        # the next change of the file meets the same clip: what was merged is the new snapshot
        change_file(self.file, lambda root, L, board: edit.set_param(L["Rectangle"][0], L["Rectangle"][1]["id"], "transform", "y", 0.6))
        self.update(self.p, self.kid)
        _lvl, c = self.clip("Rectangle")
        self.assertEqual((c["transform"]["y"], c["transform"]["x"], c["transform"]["opacity"], len(c["effects"])), (0.6, mine_x, 0.5, 2))
        # an effect the file drops goes; the one made here stays
        change_file(self.file, lambda root, L, board: L["Rectangle"][1].pop("effects"))
        self.update(self.p, self.kid)
        self.assertEqual(len(self.clip("Rectangle")[1]["effects"]), 1)

    def test_an_effect_s_parameters_merge_one_by_one(self):
        def blur(root, L, board):
            edit.add_effect(L["Ellipse"][0], L["Ellipse"][1]["id"], "builtin:blur")
        change_file(self.file, blur)
        self.update(self.p, self.kid)
        _lvl, c = self.clip("Ellipse")
        e = c["effects"][0]
        keys = [k for k, v in e["params"].items() if isinstance(v, (int, float)) and not isinstance(v, bool)]
        self.assertGreaterEqual(len(keys), 2, e["params"])
        a, b = keys[:2]
        e["params"][a] = 7.0                                              # (here)

        def there(root, L, board):
            L["Ellipse"][1]["effects"][0]["params"][b] = 3.0              # (there)
        change_file(self.file, there)
        self.update(self.p, self.kid)
        e = self.clip("Ellipse")[1]["effects"][0]
        self.assertEqual((e["params"][a], e["params"][b]), (7.0, 3.0))

    def test_new_layers_come_in_at_their_place(self):
        def there(root, L, board):
            c = document._shape(root, board, "shape.rect", "#00ffff", "#000000", "New", 0, 0, 80, 80)
            t = edit.find(board, c["id"])[0]
            board["tracks"].remove(t)
            at = next(i for i, x in enumerate(board["tracks"]) if x["clips"] and x["clips"][0]["name"] == "Ellipse")
            board["tracks"].insert(at + 1, t)                             # (right above the ellipse)
            grp = L["Star"][0]
            k = document._shape(root, board, "shape.circle", "#ff00ff", "#000000", "Dot", 0, 0, 30, 30)
            t2 = edit.find(board, k["id"])[0]
            board["tracks"].remove(t2)
            grp["tracks"].insert(1, t2)                                   # (inside the group, between its two)
        change_file(self.file, there)
        user = edit.add_text(self.comp, 0, "mine")                        # (a layer made here, on top)
        edit.rename_clip(self.comp, user["id"], "Mine")
        r = self.update(self.p, self.kid)
        self.assertEqual(sorted(r.added), ["Dot", "New"])
        self.assertEqual(names(self.comp), ["自訂純色", "Background", "Rectangle", "Ellipse", "New", "Boolean", "Title", "Group", "Photo", "Mine"])
        self.assertEqual(names(self.clip("Star")[0]), ["Star", "Dot", "Badge"])
        new = self.clip("New")[1]
        self.assertIn(link.MARK, new)
        self.assertNotIn(link.MARK, self.clip("Mine")[1])
        self.assertTrue(os.path.isfile(new["media"]["path"]))
        self.assertTrue(new["media"]["path"].startswith(self.media))
        self.assertEqual((new["start_us"], new["duration_us"]), (0, self.comp["duration_us"]))
        self.assertEqual(len({c["id"] for c in project.all_clips(self.p)}), len(list(project.all_clips(self.p))))

    def test_a_new_group_comes_with_its_content(self):
        def there(root, L, board):
            a = document._shape(root, board, "shape.rect", "#111111", "#000000", "A", 0.1, 0.1, 40, 40)
            b = document._shape(root, board, "shape.rect", "#222222", "#000000", "B", 0.2, 0.2, 40, 40)
            g = edit.make_group(root, board, [a["id"], b["id"]])
            edit.rename_clip(board, g["id"], "Pair")
        change_file(self.file, there)
        n = len(self.p["compounds"])
        r = self.update(self.p, self.kid)
        self.assertEqual(sorted(r.added), ["A", "B", "Pair"])
        self.assertEqual(len(self.p["compounds"]), n + 1)
        lvl, g = self.clip("Pair")
        self.assertIs(lvl, self.comp)
        self.assertEqual(names(self.clip("A")[0]), ["A", "B"])
        self.assertIs(g["tracks"], self.clip("A")[0]["tracks"])
        self.assertEqual(self.clip("A")[0].get("canvas"), "parent")
        # ... and the file taking the group away again takes its compound with it
        change_file(self.file, lambda root, L, board: edit.delete(board, L["Pair"][1]["id"]))
        self.assertEqual(link.doomed(self.p, self.kid, link.read(self.file)), [])
        r = self.update(self.p, self.kid)
        self.assertEqual(sorted(r.removed), ["A", "B", "Pair"])
        self.assertEqual(len(self.p["compounds"]), n)

    def test_removed_layers_go_and_the_ones_changed_here_are_asked_about(self):
        _lvl, ell = self.clip("Ellipse")
        lvl, star = self.clip("Star")
        edit.ROOTS.append(self.p)
        try:
            keyframes(self.comp, ell["id"], "y", 0.0, 0.5)
            edit.add_effect(lvl, star["id"], "builtin:blur")
            star["expr"] = {"transform.x": "time"}
        finally:
            edit.ROOTS.pop()

        def there(root, L, board):
            for name in ("Ellipse", "Rectangle", "Group"):                # (the group: its Star and Badge go with it)
                edit.delete(board, L[name][1]["id"])
        change_file(self.file, there)
        doc = link.read(self.file)
        asked = link.doomed(self.p, self.kid, doc)
        self.assertEqual({a["name"]: a["made"] for a in asked}, {"Ellipse": ["關鍵幀"], "Star": ["效果", "表達式"]})
        self.assertEqual({a["clip"] for a in asked}, {ell["id"], star["id"]})

        gone = copy.deepcopy(stored(self.p))
        p2 = project.link(copy.deepcopy(gone))                            # (answered no: all go)
        r = link.merge(p2, self.kid, doc, self.media)
        self.assertEqual(sorted(r.removed), ["Badge", "Ellipse", "Group", "Rectangle", "Star"])
        self.assertEqual(names(p2["compounds"][self.kid]), ["自訂純色", "Background", "Boolean", "Title", "Photo"])
        self.assertNotIn("Star", layers_of(p2))

        r = link.merge(self.p, self.kid, doc, self.media, keep={a["id"] for a in asked})         # (answered yes)
        self.assertEqual(sorted(r.removed), ["Badge", "Rectangle"])
        self.assertEqual(sorted(r.kept), ["Ellipse", "Group", "Star"])    # (the group the kept star is in stays with it)
        self.assertEqual(names(self.comp), ["自訂純色", "Background", "Ellipse", "Boolean", "Title", "Group", "Photo"])
        self.assertEqual(names(self.clip("Star")[0]), ["Star"])
        for name in ("Ellipse", "Star", "Group"):                         # ordinary clips now: with what was made here
            self.assertNotIn(link.MARK, self.clip(name)[1])
        self.assertTrue(curves.is_animated(self.clip("Ellipse")[1]["transform"]["y"]))
        self.assertEqual(len(self.clip("Star")[1]["effects"]), 2)
        self.assertNotIn(ell[link.MARK]["id"] if link.MARK in ell else "x", self.comp[link.KEY]["layers"])
        # the next update leaves them alone
        change_file(self.file, lambda root, L, board: edit.set_param(L["Title"][0], L["Title"][1]["id"], "transform", "x", 0.0))
        r = self.update(self.p, self.kid)
        self.assertEqual((r.removed, r.kept), ([], []))
        self.assertIn("Ellipse", names(self.comp))

    def test_a_layer_deleted_here_stays_deleted(self):
        edit.delete(self.comp, self.clip("Ellipse")[1]["id"])
        change_file(self.file, lambda root, L, board: edit.set_param(L["Ellipse"][0], L["Ellipse"][1]["id"], "transform", "x", 0.9))
        r = self.update(self.p, self.kid)
        self.assertEqual(r.added, [])
        self.assertNotIn("Ellipse", layers_of(self.p))

    def test_a_copy_made_here_is_kiasecut_s_own(self):
        edit.ROOTS.append(self.p)
        try:
            (dup,) = edit.duplicate_clips(self.p, self.comp, [self.clip("Ellipse")[1]["id"]], own=True)
            edit.flatten_static(self.comp, self.p["fps"])
            edit.set_param(self.comp, dup["id"], "transform", "x", -0.7)
        finally:
            edit.ROOTS.pop()
        change_file(self.file, lambda root, L, board: edit.delete(board, L["Ellipse"][1]["id"]))
        self.assertEqual(link.doomed(self.p, self.kid, link.read(self.file)), [])
        r = self.update(self.p, self.kid)
        self.assertEqual(r.removed, ["Ellipse"])
        left = [c for t in self.comp["tracks"] for c in t["clips"] if project.clip_name(c) == "Ellipse"]
        self.assertEqual([c["id"] for c in left], [dup["id"]])
        self.assertEqual(left[0]["transform"]["x"], -0.7)

    def test_the_order_and_a_move_into_a_group_follow(self):
        def there(root, L, board):
            tracks = board["tracks"]
            i = next(n for n, t in enumerate(tracks) if t["clips"] and t["clips"][0]["name"] == "Rectangle")
            j = next(n for n, t in enumerate(tracks) if t["clips"] and t["clips"][0]["name"] == "Title")
            tracks[i], tracks[j] = tracks[j], tracks[i]                    # (the title under, the rectangle over)
            k = next(t for t in tracks if t["clips"] and t["clips"][0]["name"] == "Ellipse")
            tracks.remove(k)
            L["Star"][0]["tracks"].append(k)                               # (the ellipse into the group, on top)
        change_file(self.file, there)
        was = self.clip("Ellipse")[1]["id"]
        self.update(self.p, self.kid)
        self.assertEqual(names(self.comp), ["自訂純色", "Background", "Title", "Boolean", "Rectangle", "Group", "Photo"])
        self.assertEqual(names(self.clip("Star")[0]), ["Star", "Badge", "Ellipse"])
        self.assertEqual(self.clip("Ellipse")[1]["id"], was)

    def test_an_order_changed_here_stays(self):
        tracks = self.comp["tracks"]
        tracks[2], tracks[3] = tracks[3], tracks[2]                       # (here: the ellipse under the rectangle)

        def there(root, L, board):
            t = board["tracks"]
            i = next(n for n, x in enumerate(t) if x["clips"] and x["clips"][0]["name"] == "Title")
            t.insert(0, t.pop(i))
        change_file(self.file, there)
        self.update(self.p, self.kid)
        self.assertEqual(names(self.comp), ["自訂純色", "Background", "Ellipse", "Rectangle", "Boolean", "Title", "Group", "Photo"])

    def test_the_artboard_s_own_values(self):
        def there(root, L, board):
            board.update(name="Poster", width=1000, height=500, design_fill="#102030", design_clip=False)
            document.set_frame(root, 12)
        change_file(self.file, there)
        self.update(self.p, self.kid)
        c = self.comp
        self.assertEqual((c["name"], c["width"], c["height"], c["design_fill"], c["design_clip"]), ("Poster", 1000, 500, "#102030", False))
        self.assertEqual(c[link.KEY]["frame"], 12)
        fill = self.clip("自訂純色")[1]
        self.assertEqual(fill[link.MARK]["id"], link.FILL_ID)
        self.assertEqual((fill["asset"]["w"], fill["asset"]["h"]), (1000, 500))
        self.assertEqual([round(v, 3) for v in fill["asset"]["color"][:3]], [round(0x10 / 255, 3), round(0x20 / 255, 3), round(0x30 / 255, 3)])
        # a name given here stays; the fill switched off takes its layer away
        c["name"] = "My poster"
        change_file(self.file, lambda root, L, board: board.update(name="Poster 2", design_fill_on=False))
        self.update(self.p, self.kid)
        self.assertEqual((c["name"], c["design_fill_on"]), ("My poster", False))
        self.assertEqual(names(c)[0], "Background")

    def test_a_group_s_own_values(self):
        change_file(self.file, lambda root, L, board: L["Square"][0]["matte"].update(boolean="intersect"))
        self.update(self.p, self.kid)
        lvl, g = self.clip("Boolean")
        self.assertEqual(self.clip("Square")[0]["matte"]["boolean"], "intersect")
        self.assertIs(g["matte"], self.clip("Square")[0]["matte"])

    def test_a_non_static_compound_keeps_its_timing(self):
        self.comp.pop("static")
        self.comp["duration_us"] = 4 * US
        for t in self.comp["tracks"]:
            for c in t["clips"]:
                c["duration_us"] = 4 * US
        rect = self.clip("Rectangle")[1]
        rect["start_us"], rect["duration_us"] = US, 2 * US

        def there(root, L, board):
            edit.set_param(L["Rectangle"][0], L["Rectangle"][1]["id"], "transform", "x", 0.3)
            document._shape(root, board, "shape.rect", "#00ffff", "#000000", "New", 0, 0, 80, 80)
        change_file(self.file, there)
        self.update(self.p, self.kid)
        rect = self.clip("Rectangle")[1]
        self.assertEqual((rect["start_us"], rect["duration_us"], rect["transform"]["x"]), (US, 2 * US, 0.3))
        self.assertEqual((self.clip("New")[1]["start_us"], self.clip("New")[1]["duration_us"]), (0, 4 * US))
        self.assertNotIn("static", self.comp)

    def test_animation_in_the_file_is_the_file_s_value(self):
        """A .kdesign may carry animation (one exported from KiaseCut): a keyframed value, an expression, an LFO, a layer's
        own time and what this program does not know come whole; nothing is flattened or left out."""
        from kiasecut import lfo
        _lvl, ell = self.clip("Ellipse")
        edit.set_param(self.comp, ell["id"], "transform", "opacity", 0.4)          # (changed here)
        spec = lfo.make()
        seen = {}

        def there(root, L, board):
            lvl, r = L["Rectangle"]
            keyframes(lvl, r["id"], "x", -0.5, 0.5)
            r["expr"] = {"transform.rotation": "time * 30", "transform.scale": spec}
            r.update(start_us=40000, duration_us=3 * US, fade_in_us=10000, future_thing={"keep": [1, 2, 3]})
            keyframes(L["Ellipse"][0], L["Ellipse"][1]["id"], "opacity", 0.0, 1.0)  # (changed here too: KiaseCut's stays)
            keyframes(L["Ellipse"][0], L["Ellipse"][1]["id"], "y", 0.0, 0.3)
            n = document._shape(root, board, "shape.rect", "#00ffff", "#000000", "Timed", 0, 0, 80, 80)
            keyframes(board, n["id"], "rotation", 0.0, 90.0)
            board["future_board_thing"] = "kept"
            seen.update(x=copy.deepcopy(r["transform"]["x"]), y=copy.deepcopy(L["Ellipse"][1]["transform"]["y"]),
                        rot=copy.deepcopy(n["transform"]["rotation"]))
        root, kept = kdesign.read(self.file)                                # (not change_file: nothing re-timed on the way)
        edit.ROOTS.append(root)
        try:
            there(root, layers_of(root), root["compounds"][document.first_artboard(root)])
            timed = layers_of(root)["Timed"][1]
            timed.update(start_us=20000, duration_us=2 * US)
        finally:
            edit.ROOTS.pop()
        kdesign.write(self.file, root, kept, preview=False)
        self.assertEqual(link.doomed(self.p, self.kid, link.read(self.file)), [])
        self.update(self.p, self.kid)
        r = self.clip("Rectangle")[1]
        self.assertTrue(curves.is_animated(seen["x"]))
        self.assertEqual(r["transform"]["x"], seen["x"])
        self.assertEqual(r["expr"], {"transform.rotation": "time * 30", "transform.scale": spec})
        self.assertEqual((r["start_us"], r["duration_us"], r["fade_in_us"], r["future_thing"]), (40000, 3 * US, 10000, {"keep": [1, 2, 3]}))
        e = self.clip("Ellipse")[1]
        self.assertEqual((e["transform"]["opacity"], e["transform"]["y"]), (0.4, seen["y"]))
        t = self.clip("Timed")[1]
        self.assertEqual((t["transform"]["rotation"], t["start_us"], t["duration_us"]), (seen["rot"], 20000, 2 * US))
        self.assertEqual(self.comp["future_board_thing"], "kept")
        # ... and it is the new snapshot: nothing counts as made here, the same file again changes nothing
        self.assertEqual(link.made_here(link._Mine(self.p, self.kid).twin[r["id"]], self.comp[link.KEY]["layers"][r[link.MARK]["id"]]["clip"]), [])
        before = stored(self.p)
        self.update(self.p, self.kid)
        self.assertEqual(stored(self.p), before)
        # the file's animation changed again follows; what was then changed here stays
        edit.set_param(self.comp, t["id"], "transform", "x", 0.77)

        def again(root, L, board):
            L["Rectangle"][1]["expr"] = {"transform.rotation": "time * 60"}
            L["Timed"][1]["transform"]["rotation"] = 15.0
        root, kept = kdesign.read(self.file)
        again(root, layers_of(root), None)
        kdesign.write(self.file, root, kept, preview=False)
        self.update(self.p, self.kid)
        self.assertEqual(self.clip("Rectangle")[1]["expr"], {"transform.rotation": "time * 60"})
        self.assertEqual((self.clip("Timed")[1]["transform"]["rotation"], self.clip("Timed")[1]["transform"]["x"]), (15.0, 0.77))
        self.assertEqual(self.clip("Rectangle")[1]["start_us"], 40000)

    def test_a_static_compound_re_timed_here_is_not_work_of_the_user_s(self):
        edit.flatten_static(self.comp, 60.0)                               # (what any edit inside a static compound does)
        self.assertNotEqual(self.clip("Ellipse")[1]["duration_us"], self.comp[link.KEY]["layers"][self.clip("Ellipse")[1][link.MARK]["id"]]["clip"]["duration_us"])
        change_file(self.file, lambda root, L, board: edit.delete(board, L["Ellipse"][1]["id"]))
        self.assertEqual(link.doomed(self.p, self.kid, link.read(self.file)), [])
        self.assertEqual(self.update(self.p, self.kid).removed, ["Ellipse"])

    def test_a_shared_vfx_node_used_here_stays_shared(self):
        lvl, c = self.clip("Ellipse")
        edit.ROOTS.append(self.p)
        try:
            e = edit.add_effect(lvl, c["id"], fx.GRAPH)
            edit.vfx_from_effect(self.p, c["id"], e["id"], level=lvl)
        finally:
            edit.ROOTS.pop()
        project.link(self.p)
        vid = self.clip("Ellipse")[1]["effects"][0]["vfx"]
        change_file(self.file, lambda root, L, board: edit.set_param(L["Ellipse"][0], L["Ellipse"][1]["id"], "transform", "x", 0.5))
        self.update(self.p, self.kid)
        c = self.clip("Ellipse")[1]
        self.assertEqual(c["transform"]["x"], 0.5)
        self.assertEqual([x.get("vfx") for x in c["effects"]], [vid])
        self.assertIs(c["effects"][0]["graph"], self.p["vfx_nodes"][vid]["graph"])


class TroubleTests(Base):
    def setUp(self):
        super().setUp()
        self.p, (self.kid,) = self.imported(["畫板 1"])
        self.before = stored(self.p)

    def unreadable(self, kind):
        with self.assertRaises(link.Unreadable) as got:
            self.update(self.p, self.kid)
        self.assertEqual(got.exception.kind, kind)
        self.assertEqual(stored(self.p), self.before)                     # (the compound as it was)

    def test_missing(self):
        os.remove(self.file)
        self.assertEqual(link.state(self.p["compounds"][self.kid][link.KEY], self.folder), ("missing", None))
        self.unreadable("missing")

    def test_damaged(self):
        with open(self.file, "wb") as fh:
            fh.write(b"not a zip at all")
        self.assertEqual(link.state(self.p["compounds"][self.kid][link.KEY], self.folder)[0], "changed")
        self.unreadable("damaged")

    def test_too_new(self):
        import zipfile
        with zipfile.ZipFile(self.file) as z:
            files = {i.filename: z.read(i) for i in z.infolist()}
        m = json.loads(files["manifest.json"])
        m.update(version=kdesign.VERSION + 7, min_reader=kdesign.VERSION + 7)
        files["manifest.json"] = json.dumps(m).encode()
        with zipfile.ZipFile(self.file, "w") as z:
            for name, data in files.items():
                z.writestr(name, data)
        self.unreadable("too_new")

    def test_the_artboard_deleted_from_the_file(self):
        def there(root, L, board):
            pg = document.pages(root)[0]
            kid = pg["artboards"].pop(0)["kid"]
            del root["compounds"][kid]
        change_file(self.file, there)
        doc = link.read(self.file)
        with self.assertRaises(link.Unreadable) as got:
            link.doomed(self.p, self.kid, doc)
        self.assertEqual(got.exception.kind, "gone")
        self.unreadable("gone")

    def test_state(self):
        l = self.p["compounds"][self.kid][link.KEY]
        hashes = {}
        self.assertEqual(link.state(l, self.folder, hashes), ("same", l["hash"]))
        self.assertEqual(hashes, {})                                      # (same time and size: not even hashed)
        os.utime(self.file, ns=(1, 1))                                    # (touched, the same content)
        self.assertEqual(link.state(l, self.folder, hashes), ("same", l["hash"]))
        self.assertEqual(len(hashes), 1)
        change_file(self.file, lambda root, L, board: board.update(name="x"))
        self.assertEqual(link.state(l, self.folder, hashes), ("changed", kdesign.file_hash(self.file)))


class RelinkTests(Base):
    def test_relink_follows_another_file(self):
        p, (kid,) = self.imported(["畫板 1"])
        other = self.dir + "/moved/design 2.kdesign"
        os.makedirs(os.path.dirname(other))
        shutil.move(self.file, other)
        change_file(other, lambda root, L, board: edit.set_param(L["Title"][0], L["Title"][1]["id"], "transform", "x", -0.3))
        was = layers_of(p)["Title"][1]["id"]
        link.relink(p, kid, other, self.folder)
        l = p["compounds"][kid][link.KEY]
        self.assertEqual((l["file"], l["artboard"], l.get("hash")), (other, self.board, None))
        self.assertEqual(link.state(l, self.folder)[0], "changed")
        link.merge(p, kid, link.read(other), self.media)
        self.assertEqual((layers_of(p)["Title"][1]["id"], layers_of(p)["Title"][1]["transform"]["x"]), (was, -0.3))
        self.assertEqual(link.state(l, self.folder)[0], "same")

    def test_relink_to_another_artboard(self):
        p, (kid,) = self.imported(["畫板 1"])
        doc = link.read(self.file)
        second = link.artboards(doc)[1]["id"]
        self.assertEqual(link.doomed(p, kid, doc, second), [])
        link.relink(p, kid, self.file, self.folder, second)
        link.merge(p, kid, doc, self.media)
        self.assertEqual(names(p["compounds"][kid]), ["Red"])
        self.assertEqual(p["compounds"][kid][link.KEY]["artboard"], second)

    def test_cut_link_leaves_an_ordinary_compound(self):
        p, (kid,) = self.imported(["畫板 1"])
        look = pixels(document.picture(p, kid, fill=False))
        shape = names(p["compounds"][kid])
        link.unlink(p, kid)
        self.assertFalse(link.has_links(p))
        self.assertIsNone(link.link_of(p, kid))
        self.assertEqual([c for c in project.all_clips(p) if link.MARK in c], [])
        self.assertNotIn("kdesign", project.dumps(p))
        self.assertEqual(names(p["compounds"][kid]), shape)
        self.assertEqual(np.abs(pixels(document.picture(p, kid, fill=False)) - look).max(), 0)


class SaveTests(Base):
    def test_saved_and_opened_again(self):
        p, (kid,) = self.imported(["畫板 1"])
        lvl, c = layers_of(p)["Rectangle"]
        edit.ROOTS.append(p)
        try:
            keyframes(lvl, c["id"], "x", -0.9, 0.9)
            edit.add_effect(lvl, c["id"], "builtin:blur")
            edit.place_compound(p, p, kid, None, 0)
        finally:
            edit.ROOTS.pop()
        project.refresh_duration(p)
        path = self.folder + "/proj.kiasecut.json"
        project.save(p, path)
        with open(path, encoding="utf-8") as fh:
            first = fh.read()
        raw = json.loads(first)
        self.assertEqual(raw["version"], project.VERSION)
        self.assertEqual(raw["min_reader"], project.MIN_READER)            # (optional data: an older KiaseCut still opens it)
        self.assertEqual(raw["compounds"][kid][link.KEY]["file"], "design.kdesign")
        loaded = project.load(path)
        self.assertEqual(stored(loaded), stored(p))
        project.save(loaded, path)
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), first)                             # (saved again: the very same file)
        self.assertEqual(loaded["compounds"][kid][link.KEY], p["compounds"][kid][link.KEY])
        self.assertEqual(np.abs(pixels(document.picture(loaded, kid, fill=False)) - pixels(document.picture(p, kid, fill=False))).max(), 0)
        # the opened project still follows the file: the same clips, what was made here kept
        change_file(self.file, lambda root, L, board: edit.set_param(L["Rectangle"][0], L["Rectangle"][1]["id"], "transform", "y", 0.4))
        self.assertEqual(link.state(loaded["compounds"][kid][link.KEY], self.folder)[0], "changed")
        self.update(loaded, kid)
        _l, k = layers_of(loaded)["Rectangle"]
        self.assertEqual((k["id"], k["transform"]["y"], len(k["effects"])), (c["id"], 0.4, 1))
        self.assertTrue(curves.is_animated(k["transform"]["x"]))

    def test_opened_where_the_file_is_gone(self):
        p, (kid,) = self.imported(["畫板 1"])
        look = pixels(document.picture(p, kid, fill=False))
        path = self.folder + "/proj.kiasecut.json"
        project.save(p, path)
        os.remove(self.file)
        shutil.rmtree(os.environ["XDG_CACHE_HOME"], ignore_errors=True)   # (KiaseDesign's cache too: another computer)
        moved = self.dir + "/moved"
        shutil.move(self.folder, moved)
        loaded = project.load(moved + "/proj.kiasecut.json")
        self.assertEqual(link.state(loaded["compounds"][kid][link.KEY], moved)[0], "missing")
        self.assertEqual(names(loaded["compounds"][kid]), names(p["compounds"][kid]))
        self.assertEqual(np.abs(pixels(document.picture(loaded, kid, fill=False)) - look).max(), 0)


class LaunchTests(unittest.TestCase):
    def test_the_command(self):
        self.assertEqual(link.launch_command("/a/b.kdesign"), [sys.executable, "-m", "kiasedesign", "/a/b.kdesign"])
        self.assertIsNone(link.packaged_launcher())
        with mock.patch.object(sys, "frozen", True, create=True):
            exe = link.packaged_launcher()
            self.assertEqual(os.path.dirname(exe), os.path.dirname(sys.executable))
            self.assertEqual(link.launch_command("/a/b.kdesign"), [exe, "/a/b.kdesign"])
            with mock.patch.object(subprocess, "Popen") as popen, self.assertRaises(OSError):
                link.launch("/a/b.kdesign")                                # (no KiaseDesign beside this program yet)
            popen.assert_not_called()

    def test_launch_starts_a_process_of_its_own(self):
        with mock.patch.object(subprocess, "Popen") as popen:
            link.launch("/a/b.kdesign")
        (cmd,), kw = popen.call_args
        self.assertEqual(cmd, [sys.executable, "-m", "kiasedesign", "/a/b.kdesign"])
        self.assertTrue(kw["env"]["PYTHONPATH"].startswith(ROOT))


class NoLinkTests(unittest.TestCase):
    """A project that holds no .kdesign link: none of the new code is reached (has_links is the one question asked)."""

    SCRIPT = r'''
import json, os, sys, tempfile
sys.path.insert(0, {root!r})
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import tests     # (a home of its own; on Windows the settings are the registry, which setPath below does not move)
from PySide6.QtCore import QEvent, QSettings
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, {tmp!r} + "/s")
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, {tmp!r} + "/s")
from PySide6.QtWidgets import QApplication
app = QApplication([])
from kiasecut import edit, project, workspace
from kiasecut.importers import kdesign
from kiasecut.ui import designlink
from kiasecut.ui.main_window import MainWindow
MainWindow.app_root = lambda self: {tmp!r}
MainWindow.default_library_root = lambda self: {tmp!r} + "/Library"
MainWindow.show_project_manager = lambda self, *a, **k: None

asked = []
real = kdesign.has_links
def boom(*a, **k):
    raise AssertionError("the KiaseDesign link was reached")
for name in dir(kdesign):
    if callable(getattr(kdesign, name)) and not name.startswith("__") and getattr(getattr(kdesign, name), "__module__", "") == kdesign.__name__:
        setattr(kdesign, name, boom)
kdesign.has_links = lambda proj: asked.append(1) or real(proj)
designlink.DesignLinks = boom
designlink.ArtboardPicker = boom

file = {tmp!r} + "/p/p.kiasecut.json"
os.makedirs(os.path.dirname(file))
p = project.new(640, 360, 30)
workspace.ensure_info(p, file)
edit.add_text(p, 0, "hello")
kid = edit.new_compound(p, p, 0, static=True)["compound_id"]
project.refresh_duration(p)
workspace.save(p, file, backup=False)
with open(file, encoding="utf-8") as fh:
    before = json.load(fh)

win = MainWindow()
errors = []
sys.excepthook = lambda *a: errors.append(a[1])
assert win.open_path(file)
app.processEvents()
win.apply("加入文字", edit.add_text, 0, "more")
win.do_undo(); win.do_redo(); win.do_undo()
win.isActiveWindow = lambda: True
win.changeEvent(QEvent(QEvent.ActivationChange))
from PySide6.QtWidgets import QMenu
m = QMenu()
win.compounds._item_actions(m, ("def", kid))
assert not [a for a in m.actions() if "KiaseDesign" in a.text() and "匯出" not in a.text()], [a.text() for a in m.actions()]
for _ in range(60):
    app.processEvents()
win.save_project()
app.processEvents()
sys.excepthook = sys.__excepthook__
assert not errors, errors
assert win._design_links is None
assert asked, "has_links was never asked: the test proves nothing"
assert not [m for m in sys.modules if m == "kiasedesign" or m.startswith("kiasedesign.")], "kiasedesign was imported"
with open(file, encoding="utf-8") as fh:
    after = json.load(fh)
keep = lambda d: {{k: v for k, v in d.items() if k not in ("info", "view", "library")}}
diff = {{k: (before["compounds"].get(k), after["compounds"].get(k)) for k in set(before["compounds"]) | set(after["compounds"]) if before["compounds"].get(k) != after["compounds"].get(k)}}
assert keep(after) == keep(before), "the saved project changed: " + json.dumps(diff, ensure_ascii=False)[:1500]
assert "kdesign" not in json.dumps(keep(after)) and '"design"' not in json.dumps(keep(after))
win.dirty = False
print("NOLINK-OK", len(asked))
sys.stdout.flush()
os._exit(0)
'''

    def test_none_of_it_is_reached(self):
        tmp = tempfile.mkdtemp(prefix="nolink-", dir=TMP).replace("\\", "/")
        self.addCleanup(shutil.rmtree, tmp, True)
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", XDG_CACHE_HOME=tmp + "/cache", XDG_CONFIG_HOME=tmp + "/config")
        out = subprocess.run([sys.executable, "-c", self.SCRIPT.format(root=ROOT, tmp=tmp)], capture_output=True, text=True,
                             timeout=240, env=env, cwd=tmp)
        self.assertIn("NOLINK-OK", out.stdout, out.stdout[-2000:] + out.stderr[-4000:])

    def test_the_core_importer_loads_no_kiasedesign_and_no_widgets(self):
        code = ("import sys; sys.path.insert(0, %r); import kiasecut.importers.kdesign as k; "
                "bad = [m for m in sys.modules if m.startswith('kiasedesign') or m.endswith('QtWidgets') or m.startswith('kiasecut.ui')]; "
                "assert not bad, bad; print('CORE-OK')") % ROOT
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                             env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
        self.assertIn("CORE-OK", out.stdout, out.stderr[-3000:])


# -- the window ---------------------------------------------------------------------------------------------------------
def wait(cond=None, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        APP.processEvents()
        if cond is not None and cond():
            return True
        time.sleep(0.01)
    return cond is None


class WindowTests(Base):
    @classmethod
    def setUpClass(cls):
        from kiasecut.ui import designlink
        from kiasecut.ui.main_window import MainWindow
        cls.designlink, cls.MainWindow = designlink, MainWindow
        home = os.path.join(TMP, "home")
        MainWindow.app_root = lambda self: home
        MainWindow.default_library_root = lambda self: os.path.join(home, "Library")
        MainWindow.show_project_manager = lambda self, *a, **k: None

    def setUp(self):
        super().setUp()
        self.path = self.folder + "/proj.kiasecut.json"
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, self.path)
        workspace.save(p, self.path, backup=False)
        self.started = []
        patch = mock.patch.object(link, "launch", lambda path: self.started.append(path))       # (KiaseDesign is never started)
        patch.start()
        self.addCleanup(patch.stop)
        self.win = self.MainWindow()
        self.addCleanup(self.close_window)
        self.assertTrue(self.win.open_path(self.path))
        wait(seconds=0.2)

    def close_window(self):
        wait(seconds=0.2)
        self.win.dirty = False
        if self.win.proj is not None:
            self.win.close_project()
        self.win.close()

    def bring_in(self, boards=("畫板 1",)):
        with mock.patch.object(self.designlink, "pick_artboards",
                               lambda parent, doc, one=False: [a["id"] for a in link.artboards(doc) if a["name"] in boards]):
            return self.win.design_links().import_files([self.file])

    def linked(self):
        return {self.win.proj["compounds"][kid]["name"]: kid for kid, _l in link.links(self.win.proj)}

    def steps(self):
        return len(self.win.history.undo_stack)

    def test_dropped_on_the_library_one_undo_step(self):
        w = self.win
        single = self.dir + "/one.kdesign"
        root, _kid = document.new((300, 200))
        kdesign.write(single, root, preview=False)
        n = self.steps()
        with mock.patch.object(self.designlink, "pick_artboards", side_effect=AssertionError("one artboard: no picker")):
            w.drop_files([single], None)
        self.assertEqual(self.steps(), n + 1)
        (kid,) = self.linked().values()
        comp = w.proj["compounds"][kid]
        self.assertEqual((comp["name"], comp["width"], comp["height"], comp.get("static")), ("畫板 1", 300, 200, True))
        self.assertEqual(comp[link.KEY]["file"], single)                  # (outside the project folder)
        self.assertIn("1", w.statusBar().currentMessage())
        self.assertEqual([it for it in library.lib(w.proj)["items"] if str(it.get("path", "")).endswith(".kdesign")], [])
        w.do_undo()
        self.assertFalse(link.has_links(w.proj))
        w.do_redo()
        self.assertTrue(link.has_links(w.proj))

    def test_several_artboards_ask_which(self):
        w = self.win
        asked = []

        def pick(parent, doc, one=False):
            asked.append([a["name"] for a in link.artboards(doc)])
            return [link.artboards(doc)[1]["id"]]
        with mock.patch.object(self.designlink, "pick_artboards", pick):
            w.drop_files([self.file], None)
        self.assertEqual(asked, [["畫板 1", "Second"]])
        self.assertEqual(list(self.linked()), ["Second"])
        with mock.patch.object(self.designlink, "pick_artboards", lambda *a, **k: []):          # (backed out: nothing comes in)
            n = self.steps()
            w.drop_files([self.file], None)
        self.assertEqual((self.steps(), list(self.linked())), (n, ["Second"]))

    def test_the_picker(self):
        doc = link.read(self.file)
        dlg = self.designlink.ArtboardPicker(self.win, doc)
        self.addCleanup(dlg.deleteLater)
        items = [dlg.list.item(i) for i in range(dlg.list.count())]
        self.assertEqual([it.text() for it in items], ["畫板 1\n1280 × 840", "Second\n400 × 300"])
        self.assertTrue(all(not it.icon().isNull() for it in items))
        self.assertEqual(dlg.chosen(), [a["id"] for a in link.artboards(doc)])
        items[0].setCheckState(Qt.Unchecked)
        self.assertEqual(dlg.chosen(), [link.artboards(doc)[1]["id"]])
        items[1].setCheckState(Qt.Unchecked)
        from PySide6.QtWidgets import QDialogButtonBox
        self.assertFalse(dlg.buttons.button(QDialogButtonBox.Ok).isEnabled())
        one = self.designlink.ArtboardPicker(self.win, doc, one=True)
        self.addCleanup(one.deleteLater)
        one.list.setCurrentRow(1)
        self.assertEqual(one.chosen(), [link.artboards(doc)[1]["id"]])

    def test_dropped_on_the_timeline_places_a_clip(self):
        w = self.win
        with mock.patch.object(self.designlink, "pick_artboards", lambda parent, doc, one=False: [link.artboards(doc)[0]["id"]]):
            w.drop_files([self.file], None, (None, 2 * US, False))
        kid = self.linked()["畫板 1"]
        clips = [c for c in project.walk_clips(w.proj["tracks"]) if c.get("compound_id") == kid]
        self.assertEqual([c["start_us"] for c in clips], [2 * US])

    def test_the_file_menu_imports(self):
        w = self.win
        acts = [a for m in w.menuBar().actions() if m.menu() for a in m.menu().actions() if a.text().startswith("匯入 KiaseDesign 設計檔")]
        self.assertEqual(len(acts), 1)
        with mock.patch.object(QFileDialog, "getOpenFileNames", return_value=([self.file], "")), \
                mock.patch.object(self.designlink, "pick_artboards", lambda parent, doc, one=False: [a["id"] for a in link.artboards(doc)]):
            acts[0].trigger()
        self.assertEqual(sorted(self.linked()), ["Second", "畫板 1"])

    def test_a_changed_file_is_merged_as_one_undo_step(self):
        w = self.win
        self.bring_in()
        kid = self.linked()["畫板 1"]
        links = w.design_links()
        self.assertEqual(links.check(), 0)                                # (nothing changed)
        n = self.steps()
        change_file(self.file, lambda root, L, board: edit.set_param(L["Title"][0], L["Title"][1]["id"], "transform", "x", -0.5))
        self.assertEqual(links.check(), 1)
        self.assertEqual(self.steps(), n + 1)
        self.assertEqual(layers_of(w.proj)["Title"][1]["transform"]["x"], -0.5)
        self.assertIn("畫板 1", w.statusBar().currentMessage())
        self.assertTrue(w.dirty)
        w.do_undo()
        self.assertEqual(layers_of(w.proj)["Title"][1]["transform"]["x"], 0.12)
        self.assertEqual(links.check(), 0)                                # (undone: the same content is not merged again)
        self.assertEqual(layers_of(w.proj)["Title"][1]["transform"]["x"], 0.12)
        change_file(self.file, lambda root, L, board: edit.set_param(L["Title"][0], L["Title"][1]["id"], "transform", "x", 0.25))
        self.assertEqual(links.check(), 1)
        self.assertEqual(layers_of(w.proj)["Title"][1]["transform"]["x"], 0.25)
        self.assertEqual(w.proj["compounds"][kid][link.KEY]["hash"], kdesign.file_hash(self.file))

    def test_two_artboards_of_one_file_update_in_one_step(self):
        w = self.win
        self.bring_in(("畫板 1", "Second"))
        n = self.steps()

        def there(root, L, board):
            edit.set_param(L["Title"][0], L["Title"][1]["id"], "transform", "x", -0.5)
            edit.set_param(L["Red"][0], L["Red"][1]["id"], "transform", "x", 0.5)
        change_file(self.file, there)
        with mock.patch.object(link, "read", wraps=link.read) as read:
            self.assertEqual(w.design_links().check(), 2)
        self.assertEqual(read.call_count, 1)                              # (the file read once for both)
        self.assertEqual(self.steps(), n + 1)
        L = layers_of(w.proj)
        self.assertEqual((L["Title"][1]["transform"]["x"], L["Red"][1]["transform"]["x"]), (-0.5, 0.5))

    def test_the_watcher_sees_a_save(self):
        w = self.win
        self.bring_in()
        links = w.design_links()
        self.assertIn(self.folder, [p.replace("\\", "/") for p in links.watcher.directories()])
        wait(seconds=0.3)
        change_file(self.file, lambda root, L, board: edit.set_param(L["Title"][0], L["Title"][1]["id"], "transform", "y", 0.11))
        self.assertTrue(wait(lambda: layers_of(w.proj)["Title"][1]["transform"]["y"] == 0.11, 10))

    def test_coming_back_to_the_window_looks(self):
        w = self.win
        self.bring_in()
        links = w.design_links()
        links.watcher.blockSignals(True)                                  # (only the window's own look)
        change_file(self.file, lambda root, L, board: edit.set_param(L["Title"][0], L["Title"][1]["id"], "transform", "y", 0.22))
        with mock.patch.object(w, "isActiveWindow", lambda: True):
            w.changeEvent(QEvent(QEvent.ActivationChange))
        self.assertTrue(wait(lambda: layers_of(w.proj)["Title"][1]["transform"]["y"] == 0.22, 10))

    def test_opening_the_project_looks(self):
        w = self.win
        self.bring_in()
        w.save_project()
        wait(seconds=0.4)                                                  # (the player has loaded: nothing of it comes after the close)
        w.close_project()
        change_file(self.file, lambda root, L, board: edit.set_param(L["Title"][0], L["Title"][1]["id"], "transform", "y", 0.33))
        self.assertTrue(w.open_path(self.path))
        self.assertTrue(wait(lambda: layers_of(w.proj)["Title"][1]["transform"]["y"] == 0.33, 10))
        self.assertEqual(self.steps(), 1)
        self.assertIn(self.folder, [p.replace("\\", "/") for p in w.design_links().watcher.directories()])

    def test_the_question_about_layers_changed_here(self):
        w = self.win
        self.bring_in()
        kid = self.linked()["畫板 1"]
        ell = layers_of(w.proj)["Ellipse"][1]["id"]
        w.apply_root("關鍵幀", lambda root: keyframes(root["compounds"][kid], ell, "y", 0.0, 0.5))
        snap = w.history.snap()
        change_file(self.file, lambda root, L, board: (edit.delete(board, L["Ellipse"][1]["id"]), edit.delete(board, L["Rectangle"][1]["id"])))
        asked = []

        def answer(yes):
            def question(parent, key, title, text):
                asked.append((key, text))
                return yes
            return question
        with mock.patch.object(self.designlink.ask, "question", answer(True)):
            self.assertEqual(w.design_links().check(), 1)
        self.assertEqual(len(asked), 1)
        self.assertEqual(asked[0][0], "kdesign_keep_layers")
        self.assertIn("Ellipse（關鍵幀）", asked[0][1])
        self.assertNotIn("Rectangle", asked[0][1])                         # (not changed here: it just goes)
        L = layers_of(w.proj)
        self.assertIn("Ellipse", L)
        self.assertNotIn("Rectangle", L)
        self.assertNotIn(link.MARK, L["Ellipse"][1])
        w.do_undo()                                                        # (one step: both back)
        self.assertEqual(w.history.snap(), snap)
        with mock.patch.object(self.designlink.ask, "question", answer(False)):
            self.assertEqual(w.design_links().check(force=True), 1)
        self.assertNotIn("Ellipse", layers_of(w.proj))
        from kiasecut.ui import ask
        self.assertIn("kdesign_keep_layers", ask.QUESTIONS)

    def test_a_missing_file_is_said_once(self):
        w = self.win
        self.bring_in()
        kid = self.linked()["畫板 1"]
        before = w.history.snap()
        os.remove(self.file)
        links = w.design_links()
        self.assertEqual(links.check(), 0)
        self.assertIn("design.kdesign", w.statusBar().currentMessage())
        self.assertIn("畫板 1", w.statusBar().currentMessage())
        w.statusBar().clearMessage()
        self.assertEqual(links.check(), 0)
        self.assertEqual(w.statusBar().currentMessage(), "")              # (once)
        self.assertEqual(w.history.snap(), before)
        # damaged: the same - left alone, said once
        with open(self.file, "wb") as fh:
            fh.write(b"garbage")
        self.assertEqual(links.check(), 0)
        self.assertIn("損壞", w.statusBar().currentMessage())
        w.statusBar().clearMessage()
        self.assertEqual(links.check(), 0)
        self.assertEqual(w.statusBar().currentMessage(), "")
        self.assertEqual(w.history.snap(), before)
        self.assertIn(kid, w.proj["compounds"])
        # the file back: followed again
        make_design(self.file, self.pic)
        self.assertEqual(links.check(), 1)

    def test_the_artboard_deleted_from_the_file_is_said_once(self):
        w = self.win
        self.bring_in()
        before = names(w.proj["compounds"][self.linked()["畫板 1"]])

        def there(root, L, board):
            kid = document.pages(root)[0]["artboards"].pop(0)["kid"]
            del root["compounds"][kid]
        change_file(self.file, there)
        self.assertEqual(w.design_links().check(), 0)
        self.assertIn("已經不在", w.statusBar().currentMessage())
        self.assertEqual(names(w.proj["compounds"][self.linked()["畫板 1"]]), before)
        w.statusBar().clearMessage()
        self.assertEqual(w.design_links().check(), 0)
        self.assertEqual(w.statusBar().currentMessage(), "")

    def test_edit_in_kiasedesign(self):
        w = self.win
        self.bring_in()
        kid = self.linked()["畫板 1"]
        w.compounds.designRequested.emit(kid, "edit")
        self.assertEqual(self.started, [self.file])
        clip = w.apply_root("加入複合片段", lambda root: edit.place_compound(root, root, kid, None, 0))
        w.on_clip_action("edit_design", clip["id"])                        # (the clip's right-click menu)
        self.assertEqual(self.started, [self.file, self.file])
        os.remove(self.file)
        w.compounds.designRequested.emit(kid, "edit")
        self.assertEqual(len(self.started), 2)                             # (no file: nothing started, and said)
        self.assertIn("design.kdesign", w.statusBar().currentMessage())

    def test_the_menus(self):
        w = self.win
        self.bring_in()
        kid = self.linked()["畫板 1"]
        plain = w.apply_root("新增", lambda root: edit.add_compound(root, static=True))
        w.compounds.set_project(w.proj, [])
        m = QMenu()
        w.compounds._item_actions(m, ("def", kid))
        texts = [a.text() for a in m.actions()]
        self.assertEqual(texts[:3], ["在 KiaseDesign 中編輯", "重新連結…", "中斷連結"])
        m2 = QMenu()
        w.compounds._item_actions(m2, ("def", plain))
        self.assertFalse({"在 KiaseDesign 中編輯", "重新連結…", "中斷連結"} & {a.text() for a in m2.actions()})
        got = []
        w.compounds.designRequested.connect(lambda k, what: got.append((k, what)))
        with mock.patch.object(w, "design_link_action", lambda *a: None):
            pass
        m.actions()[0].trigger()
        self.assertEqual(got, [(kid, "edit")])
        self.assertEqual(self.started, [self.file])

    def test_relink_and_cut_link(self):
        w = self.win
        self.bring_in()
        kid = self.linked()["畫板 1"]
        other = self.dir + "/elsewhere/new name.kdesign"
        os.makedirs(os.path.dirname(other))
        shutil.move(self.file, other)
        change_file(other, lambda root, L, board: edit.set_param(L["Title"][0], L["Title"][1]["id"], "transform", "x", -0.4))
        n = self.steps()
        with mock.patch.object(QFileDialog, "getOpenFileName", return_value=(other, "")):
            w.compounds.designRequested.emit(kid, "relink")
        self.assertEqual(self.steps(), n + 1)
        self.assertEqual(w.proj["compounds"][kid][link.KEY]["file"], other)
        self.assertEqual(layers_of(w.proj)["Title"][1]["transform"]["x"], -0.4)
        self.assertIn(os.path.dirname(other), [p.replace("\\", "/") for p in w.design_links().watcher.directories()])
        self.assertEqual(w.design_links().check(), 0)
        w.compounds.designRequested.emit(kid, "unlink")
        self.assertEqual(self.steps(), n + 2)
        self.assertFalse(link.has_links(w.proj))
        self.assertEqual(w.design_links().watcher.directories(), [])
        change_file(other, lambda root, L, board: edit.set_param(L["Title"][0], L["Title"][1]["id"], "transform", "x", 0.9))
        self.assertEqual(w.design_links().check(), 0)
        self.assertEqual(layers_of(w.proj)["Title"][1]["transform"]["x"], -0.4)      # (an ordinary compound now)
        w.do_undo()
        self.assertTrue(link.has_links(w.proj))                            # (the link comes back with the undo)

    def test_saved_by_the_window_and_opened_again(self):
        w = self.win
        self.bring_in()
        kid = self.linked()["畫板 1"]
        w.save_project()
        with open(self.path, encoding="utf-8") as fh:
            raw = json.load(fh)
        self.assertEqual(raw["compounds"][kid][link.KEY]["file"], "design.kdesign")
        self.assertEqual(raw["version"], project.VERSION)
        was = stored(w.proj)["compounds"]
        wait(seconds=0.4)
        w.close_project()
        self.assertTrue(w.open_path(self.path))
        wait(seconds=0.5)
        self.assertEqual(stored(w.proj)["compounds"], was)
        self.assertEqual(self.steps(), 0)                                  # (nothing to merge: the file is what it was)


class ExportFromKiaseCutTests(Base):
    """KiaseCut's 匯出成 KiaseDesign 設計檔 (link.export) and 還原已刪除的圖層 (link.restore_deleted)."""

    def test_a_static_compound_goes_out_with_its_animation_and_pictures(self):
        p, (kid,) = self.imported([link.artboards(link.read(self.file))[0]["name"]])
        comp = p["compounds"][kid]
        rect = next(c for t in comp["tracks"] for c in t["clips"] if project.clip_name(c) == "Rectangle")
        keyframes(comp, rect["id"], "x", -0.5, 0.5)
        out = self.dir + "/out.kdesign"
        link.export(p, [kid], out)
        root, kept = kdesign.read(out)
        self.assertEqual(document.artboard_ids(root), [kid])
        board = root["compounds"][kid]
        self.assertEqual(names(board), names(comp))
        moved = next(c for t in board["tracks"] for c in t["clips"] if project.clip_name(c) == "Rectangle")
        self.assertTrue(curves.is_animated(moved["transform"]["x"]))           # (KiaseDesign shows a frame, keeps the rest)
        self.assertNotIn(link.KEY, board)
        self.assertFalse(any(link.MARK in c for c in project.all_clips(root)))
        self.assertTrue(any(e["file"].startswith("assets/") for e in kept.manifest.get("embedded") or []))
        self.assertNotIn("linked", kept.manifest)

    def test_pictures_can_be_linked_instead(self):
        p, (kid,) = self.imported([link.artboards(link.read(self.file))[0]["name"]])
        out = self.dir + "/linked.kdesign"
        link.export(p, [kid], out, embed=False)
        root, kept = kdesign.read(out)
        self.assertTrue(kept.manifest.get("linked"))
        photo = next(c for c in project.walk_clips(root["compounds"][kid]["tracks"]) if project.clip_name(c) == "Photo")
        self.assertTrue(os.path.isfile(photo["media"]["path"]))
        self.assertIn(photo["media"]["path"].replace("\\", "/"), kept.manifest["linked"])

    def test_components_their_variants_and_styles_go_out_with_it(self):
        root, kid = document.demo()
        lvl = root["compounds"][kid]
        edit.ROOTS.append(root)
        try:
            rect = next(c for c in project.walk_clips(lvl["tracks"]) if project.clip_name(c) == "Rectangle")
            a, _inst = document.make_component(root, kid, [rect["id"]])
            b = document.add_variant(root, a)
        finally:
            edit.ROOTS.pop()
        root["text_styles"] = {"s1": {"name": "標題", "size": 40}}
        project.link(root)
        out = self.dir + "/comps.kdesign"
        link.export(root, [kid], out)
        back, _kept = kdesign.read(out)
        self.assertEqual(set(document.components(back)), {a, b})           # (listed in 元件, each on its page)
        self.assertEqual(set(back.get("component_sets") or {}), set(root["component_sets"]))
        self.assertEqual(back.get("text_styles"), root["text_styles"])

    def test_only_a_static_compound(self):
        p = project.new(1920, 1080, 30)
        kid = edit.add_compound(p)
        with self.assertRaises(ValueError):
            link.export(p, [kid], self.dir + "/no.kdesign")

    def test_deleted_layers_come_back_when_asked(self):
        p, (kid,) = self.imported([link.artboards(link.read(self.file))[0]["name"]])
        comp = p["compounds"][kid]
        rect = next(c for t in comp["tracks"] for c in t["clips"] if project.clip_name(c) == "Rectangle")
        edit.delete_many(comp, [rect["id"]])
        change_file(self.file, lambda root, layers, board: edit.rename_clip(layers["Ellipse"][0], layers["Ellipse"][1]["id"], "Ball"))
        self.update(p, kid)
        self.assertNotIn("Rectangle", names(comp))                            # (deleted here: it stays deleted)
        self.assertEqual(link.restore_deleted(p, kid), 1)
        self.update(p, kid)
        self.assertIn("Rectangle", names(comp))
        self.assertEqual(link.restore_deleted(p, kid), 0)


if __name__ == "__main__":
    unittest.main()
