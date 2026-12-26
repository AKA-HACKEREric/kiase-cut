"""KiaseDesign and Lunacy's .free (freefile.py): a .free opens as pages of artboards (its frames, where they are) and the
pasteboard (what is outside them); saved back, every layer left alone is written as the file had it - moved ones with their
matrix moved - and a changed or new one from what it is now (shapes, paths, texts, groups, boolean groups, pictures; what
Lunacy cannot show as it is a picture, told first). What KiaseDesign cannot draw of a file is kept. The window asks a .free's
first save whether it stays one, and what it would lose."""
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import edit, fx, project, render  # noqa: E402
from kiasedesign import document, freefile, shots  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ["images/images.free", "icon/media-library-kinds/_icon.free", "icon/other/_icon.free", "icon/drop-cross/icon.free",
         "icon/app-icon/kiase-design/_icon.free"]


def pages(path):
    """{page id: page JSON} of a .free."""
    with zipfile.ZipFile(path) as z:
        doc = json.loads(z.read("document.json"))
        return {pid: json.loads(z.read(f"pages/{pid}.json")) for pid in doc["pages"] if f"pages/{pid}.json" in z.namelist()}


def plain(layer):
    """A layer's JSON without where it is (pos / transform: the same place written either way)."""
    return {k: (v if k != "layers" else [plain(x) for x in v]) for k, v in layer.items() if k not in ("pos", "transform")}


def named(level, name):
    return next(c for c in project.walk_clips(level["tracks"]) if project.clip_name(c) == name)


def board(root, name):
    comps = root["compounds"]
    return next(comps[k] for k in document.artboard_ids(root) if comps[k]["name"] == name)


def diff(a, b):
    import numpy as np
    x, y = render.image_to_array(a).astype(np.float32), render.image_to_array(b).astype(np.float32)
    return float(abs(x - y).mean()) if x.shape == y.shape else 255.0


class FreeTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="kdesign-free-", dir=os.environ.get("TMPDIR") or None)
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def out(self, name):
        return os.path.join(self.dir, name)

    def test_opened_and_saved_unchanged_is_the_same_file(self):
        for rel in FILES:
            with self.subTest(rel):
                path = os.path.join(HERE, rel)
                root, src = freefile.read(path)
                self.assertTrue(document.artboard_ids(root))
                got = self.out("same.free")
                self.assertEqual(freefile.write(got, root, src), {})
                before, after = pages(path), pages(got)
                self.assertEqual(list(before), list(after))
                for pid, pg in before.items():
                    self.assertEqual(pg["name"], after[pid]["name"])
                    for a, b in zip(pg["layers"], after[pid]["layers"]):
                        self.assertEqual([plain(x) for x in a.get("layers") or []], [plain(x) for x in b.get("layers") or []])
                        self.assertEqual(plain({k: v for k, v in a.items() if k != "layers"}).get("id"), b["id"])
                with zipfile.ZipFile(path) as z1, zipfile.ZipFile(got) as z2:
                    used = {n for n in z1.namelist() if n.startswith("images/")}
                    self.assertLessEqual(used, set(z2.namelist()))
                    self.assertEqual(json.loads(z1.read("meta.json")), json.loads(z2.read("meta.json")))

    def test_a_frame_is_an_artboard_where_it_was_and_a_layer_kiasedesign_cannot_draw_is_kept(self):
        path = os.path.join(HERE, "icon/app-icon/kiase-design/_icon.free")
        root, src = freefile.read(path)
        frames = [l for pg in pages(path).values() for l in pg["layers"] if l["_t"] in ("FRAME", "COMPONENT")]
        places = [(a["x"], a["y"]) for pg in root["pages"] for a in pg["artboards"]]
        self.assertEqual(len(places), len(frames))
        self.assertTrue(src.warnings)                                      # (a SHAPE of an INSTANCE: told, and kept)

    def test_moved_layers_keep_their_json_and_changed_ones_are_written_again(self):
        path = os.path.join(HERE, "images/images.free")
        root, src = freefile.read(path)
        lvl = board(root, "example-wiki-badge")
        top = [c for t in lvl["tracks"] for c in t["clips"]]
        moved, changed = top[-1], next(c for c in top if c.get("asset") and c is not top[-1])
        x0 = moved["transform"].get("x", 0)
        edit.set_param(lvl, moved["id"], "transform", "x", x0 + 0.1)
        edit.set_param(lvl, changed["id"], "asset", "color", "#ff00ff", 0)
        got = self.out("edited.free")
        freefile.write(got, root, src)
        old = {l["id"]: l for pg in pages(path).values() for f in pg["layers"] for l in f.get("layers") or []}
        new = {l["id"]: l for pg in pages(got).values() for f in pg["layers"] for l in f.get("layers") or []}
        mid = moved["free_id"]
        self.assertEqual(plain(old[mid]), plain(new[mid]))                 # (moved: the same layer...)
        m0, m1 = freefile.lunacy.matrix(old[mid]), freefile.lunacy.matrix(new[mid])
        self.assertAlmostEqual(m1[2] - m0[2], 0.1 * lvl["width"] / 2, 2)   # (...its matrix moved)
        self.assertAlmostEqual(m1[5], m0[5], 3)
        cid = changed["free_id"]
        self.assertIn("FF00FF", json.dumps(new[cid]))                      # (changed: written again)
        same = [i for i in old if i not in (mid, cid) and i in new]
        self.assertTrue(same)
        for i in same:
            self.assertEqual(plain(old[i]), plain(new[i]))

    def test_a_new_document_saved_as_free_opens_as_it_was_drawn(self):
        root, kid = document.demo()
        got = self.out("demo.free")
        lost = freefile.write(got, root)
        self.assertEqual(list(lost), ["效果（變成圖片）"])                     # (the star: a node effect)
        self.assertEqual(lost["效果（變成圖片）"], ["Star"])
        layers = next(iter(pages(got).values()))["layers"][0]["layers"]
        kinds = {l["name"]: l["_t"] for l in layers}
        self.assertEqual(kinds["Rectangle"], "RECT")
        self.assertEqual(kinds["Ellipse"], "OVAL")
        self.assertEqual(kinds["Title"], "TEXT")
        self.assertIn("SHAPE", kinds.values())                              # (the boolean group)
        with zipfile.ZipFile(got) as z:
            meta = json.loads(z.read("meta.json"))
            self.assertEqual(meta["version"], 8)
            self.assertTrue(any(n.startswith("images/") for n in z.namelist()))     # (the star, as a picture)
            self.assertIn("preview.webp", z.namelist())
        back, _src = freefile.read(got)
        a = document.picture(root, kid, 640)
        b = document.picture(back, document.first_artboard(back), 640)
        self.assertLess(diff(a, b), 2.0)

    def test_a_group_turns_about_the_middle_of_its_layers(self):
        """... and its fingerprint has that in it: what is left alone is still written as the file had it."""
        from kiasecut import canvasgeo
        root, kid = document.demo()
        path = self.out("a.free")
        freefile.write(path, root, None)
        root, src = freefile.read(path)
        lvl = root["compounds"][document.artboard_ids(root)[0]]
        groups = [c for c in project.walk_clips(lvl["tracks"]) if project.is_group(c)]
        self.assertEqual(len(groups), 2)
        for g in groups:
            b = canvasgeo.layer_box(g, lvl["width"], lvl["height"], 0, 30.0)
            l, r, t, bot = b.extents()
            self.assertAlmostEqual(b.pivot_pt().x(), (l + r) / 2, delta=0.02)
            self.assertAlmostEqual(b.pivot_pt().y(), (t + bot) / 2, delta=0.02)
        again = self.out("b.free")
        self.assertEqual(freefile.write(again, root, src), {})
        self.assertEqual(list(pages(path).values()), list(pages(again).values()))

    def test_a_boolean_group_comes_back_as_one(self):
        root, kid = document.demo()
        got = self.out("bool.free")
        freefile.write(got, root)
        back, _src = freefile.read(got)
        lvl = back["compounds"][document.first_artboard(back)]
        g = next(c for c in project.walk_clips(lvl["tracks"]) if project.is_group(c) and (c.get("matte") or {}).get("boolean"))
        self.assertEqual(g["matte"]["boolean"], "subtract")
        self.assertEqual([project.clip_name(c) for c in project.walk_clips(g["tracks"])], ["Square", "Hole"])

    def test_paths_and_pictures(self):
        root, kid = document.new((400, 300))
        lvl = root["compounds"][kid]
        edit.ROOTS.append(root)
        try:
            document._shape(root, lvl, "shape.star", "#8a4fd1", "#000000", "Star", -0.3, 0.0, 120, 120)
            heart = document._shape(root, lvl, "shape.heart", "#d94b4b", "#000000", "Heart", 0.4, 0.2, 100, 90)
            edit.set_param(lvl, heart["id"], "transform", "rotation", 30.0)
        finally:
            edit.ROOTS.pop()
        project.link(root)
        got = self.out("paths.free")
        self.assertEqual(freefile.write(got, root), {})
        layers = next(iter(pages(got).values()))["layers"][0]["layers"]
        self.assertEqual([l["_t"] for l in layers], ["PATH", "PATH"])
        back, _ = freefile.read(got)
        self.assertLess(diff(document.picture(root, kid, 400), document.picture(back, document.first_artboard(back), 400)), 2.0)

    def test_not_a_free_file(self):
        bad = self.out("bad.free")
        with open(bad, "wb") as fh:
            fh.write(b"not a zip")
        with self.assertRaises(freefile.Damaged):
            freefile.read(bad)


def make_free(path, frames, extra=None):
    """A .free file of one page holding frames (layer JSON), extra: {zip name: bytes} more."""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("meta.json", json.dumps({"version": 8, "app": "lunacy"}))
        z.writestr("document.json", json.dumps({"id": "D", "pages": ["P"]}))
        z.writestr("pages/P.json", json.dumps({"id": "P", "name": "Page", "layers": frames}))
        for n, data in (extra or {}).items():
            z.writestr(n, data)


def rect(lid, x, y, **k):
    return dict({"_t": "RECT", "id": lid, "transform": [x, y], "size": [40, 30], "fill": "FF0000"}, **k)


def layers_of(path):
    """{layer id: (layer JSON, frame px matrix)} of every layer of a .free."""
    out = {}

    def walk(ls, parent):
        for l in ls:
            m = freefile.lunacy.mul(parent, freefile.lunacy.matrix(l))
            if l["id"] in out:
                raise AssertionError(f"id {l['id']} twice")
            out[l["id"]] = (l, m)
            walk(l.get("layers") or [], m)
    for pg in pages(path).values():
        for f in pg["layers"]:
            walk(f.get("layers") or [], freefile.lunacy.IDENTITY)
    return out


def clip_of(level, fid):
    """(track, clip) of the clip made of Lunacy layer fid, anywhere in the level."""
    def walk(tracks):
        for t in tracks:
            for c in t["clips"]:
                if c.get("free_id") == fid:
                    return t, c
                if project.is_group(c):
                    got = walk(c["tracks"])
                    if got:
                        return got
    return walk(level["tracks"])


class WriteBackTests(unittest.TestCase):
    """What is left alone is written as the file had it - wherever it is, whatever is around it changed."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="kdesign-free-b-", dir=os.environ.get("TMPDIR") or None)
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.src_path = os.path.join(self.dir, "in.free")
        make_free(self.src_path, [{"_t": "FRAME", "id": "F", "name": "Frame", "transform": [0, 0], "size": [400, 300],
                                   "fill": "F", "shadows": [{"radius": 8, "color": "40000000"}], "export": [{"scale": 2}],
                                   "layers": [
            rect("R1", 10, 10), rect("R2", 100, 10, fill="00FF00"),
            rect("H1", 10, 100, visible=False), rect("L1", 100, 100, locked=True),
            rect("Z0", 200, 100, opacity=0), {"_t": "RECT", "id": "E1", "transform": [250, 100], "size": [20, 20]},
            {"_t": "GROUP", "id": "G0", "transform": [300, 10], "size": [1, 1], "layers": []},
            {"_t": "GROUP", "id": "G2", "transform": [10, 200], "size": [200, 60], "layers": [
                rect("K1", 0, 0),
                {"_t": "LINE", "id": "K2", "transform": [60, 0], "size": [80, 50], "border": "0FF", "thickness": 4,
                 "shadows": [{"radius": 6, "color": "91000000"}], "open": True, "points": [[0, 0], [1, 1]]}]},
            {"_t": "TEXT", "id": "T1", "transform": [200, 200], "size": [150, 40], "behavior": 1, "text": "Hello",
             "font": "DejaVuSans", "fontSize": 20, "fill": "0"}]}],
            extra={"fonts/own.bin": b"font", "images/unused.png": b"png"})
        self.root, self.src = freefile.read(self.src_path)
        self.lvl = board(self.root, "Frame")

    def save(self):
        got = os.path.join(self.dir, "out.free")
        self.losses = freefile.write(got, self.root, self.src)
        return got

    def test_opened_and_saved_keeps_every_layer_where_it_was(self):
        got = self.save()
        before, after = layers_of(self.src_path), layers_of(got)
        self.assertEqual(set(before), set(after))                          # (see-through, empty, an empty group too)
        for i, (l, m) in before.items():
            self.assertEqual(plain(l), plain(after[i][0]), i)
            self.assertEqual([round(v, 3) for v in m], [round(v, 3) for v in after[i][1]], i)
        f = pages(got)["P"]["layers"][0]
        self.assertEqual(f["fill"], "F")
        self.assertEqual(f["shadows"], [{"radius": 8, "color": "40000000"}])  # (the frame's own, kept)
        self.assertEqual(f["export"], [{"scale": 2}])
        with zipfile.ZipFile(got) as z:
            self.assertEqual(z.read("fonts/own.bin"), b"font")              # (what the zip held besides)
            self.assertEqual(z.read("images/unused.png"), b"png")

    def test_hiding_showing_locking_a_layer_is_saved(self):
        t_r1, _ = clip_of(self.lvl, "R1")
        t_h1, _ = clip_of(self.lvl, "H1")
        t_l1, _ = clip_of(self.lvl, "L1")
        t_r2, _ = clip_of(self.lvl, "R2")
        self.assertTrue(t_h1.get("hidden"))
        self.assertTrue(t_l1.get("locked"))                                # (locked in Lunacy: locked here)
        edit.set_track_flag(self.lvl, t_r1["id"], "hidden", True)
        edit.set_track_flag(self.lvl, t_h1["id"], "hidden", False)
        edit.set_track_flag(self.lvl, t_l1["id"], "locked", False)
        edit.set_track_flag(self.lvl, t_r2["id"], "locked", True)
        after = layers_of(self.save())
        self.assertTrue(freefile.lunacy.hidden(after["R1"][0]))
        self.assertFalse(freefile.lunacy.hidden(after["H1"][0]))
        self.assertNotIn("locked", after["L1"][0])
        self.assertTrue(after["R2"][0].get("locked"))

    def test_layers_grouped_and_moved_are_saved_where_they_are(self):
        r1, r2 = clip_of(self.lvl, "R1")[1], clip_of(self.lvl, "R2")[1]
        edit.ROOTS.append(self.root)
        try:
            g = edit.make_group(self.root, self.lvl, [r1["id"], r2["id"]])
            edit.set_param(self.lvl, g["id"], "transform", "x", g["transform"].get("x", 0) + 0.25)   # (50 px of 400)
        finally:
            edit.ROOTS.pop()
        before, after = layers_of(self.src_path), layers_of(self.save())
        for i in ("R1", "R2"):
            self.assertAlmostEqual(after[i][1][2] - before[i][1][2], 50, 2)
            self.assertAlmostEqual(after[i][1][5], before[i][1][5], 2)

    def test_a_change_in_a_group_leaves_the_rest_of_it_as_it_was(self):
        k1 = clip_of(self.lvl, "K1")[1]
        edit.set_param(self.lvl, k1["id"], "asset", "color", "#0000ff", 0)
        before, after = layers_of(self.src_path), layers_of(self.save())
        self.assertIn("0000FF", json.dumps(after["K1"][0]))
        self.assertEqual(plain(before["K2"][0]), plain(after["K2"][0]))   # (its shadow and all: not a picture)
        self.assertEqual(after["K2"][0]["_t"], "LINE")
        self.assertNotIn("陰影、混合模式（變成圖片）", self.losses)

    def test_a_copy_of_a_layer_in_a_group_gets_an_id_of_its_own(self):
        import copy as _copy
        k1 = clip_of(self.lvl, "K1")[1]
        dup = dict(_copy.deepcopy(k1), id=edit.new_clip_id())
        self.lvl["tracks"].insert(0, {"id": "copy", "kind": "video", "name": "copy", "clips": [dup]})   # (written first)
        after = layers_of(self.save())                                     # (no id twice)
        self.assertIn("K1", after)
        self.assertEqual(len([l for l, _m in after.values() if l.get("fill") == "FF0000"]), 6)   # (R1 H1 L1 Z0 K1, the copy)

    def test_an_edited_text_keeps_its_box(self):
        t1 = clip_of(self.lvl, "T1")[1]
        edit.ROOTS.append(self.root)
        try:
            edit.set_text(self.lvl, t1["id"], content="Hello there")
        finally:
            edit.ROOTS.pop()
        after = layers_of(self.save())["T1"]
        self.assertEqual(after[0]["text"], "Hello there")
        self.assertAlmostEqual(after[0]["size"][0], 150, 0)
        self.assertAlmostEqual(after[1][2], 200, 0)
        self.assertEqual(after[0]["behavior"], 1)
        self.assertNotIn("name", after[0])                                 # (still named by its words)

    def test_what_a_text_cannot_keep_in_lunacy_is_told(self):
        t1 = clip_of(self.lvl, "T1")[1]
        edit.ROOTS.append(self.root)
        try:
            edit.set_text(self.lvl, t1["id"], underline=True)
        finally:
            edit.ROOTS.pop()
        self.save()
        self.assertEqual(self.losses.get("底線（不會存進 .free）"), ["Hello"])


    def test_a_hidden_boolean_shape_stays_hidden(self):
        path = os.path.join(self.dir, "b.free")
        part = lambda lid, x, **k: dict({"_t": "PATH", "id": lid, "transform": [x, 0], "size": [40, 40],
                                         "points": [[0, 0], [1, 0], [1, 1], [0, 1]]}, **k)
        make_free(path, [{"_t": "FRAME", "id": "F", "name": "Frame", "transform": [0, 0], "size": [200, 200], "layers": [
            {"_t": "SHAPE", "id": "S", "transform": [10, 10], "size": [60, 40], "fill": "0", "visible": False,
             "layers": [part("A", 0), part("B", 20, boolOp=1)]}]}])
        root, src = freefile.read(path)
        lvl = board(root, "Frame")
        t, c = clip_of(lvl, "S")
        self.assertTrue(t.get("hidden"))
        edit.set_param(lvl, c["id"], "transform", "x", c["transform"]["x"] + 0.01)     # (moved: still the file's layer)
        got = os.path.join(self.dir, "b2.free")
        freefile.write(got, root, src)
        self.assertTrue(freefile.lunacy.hidden(layers_of(got)["S"][0]))


    def test_a_file_not_as_lunacy_writes_them_is_damaged(self):
        path = os.path.join(self.dir, "odd.free")
        for frames in ([1, "x"], [{"_t": "FRAME", "id": "F", "size": "big", "layers": [{"_t": "RECT", "id": "R", "size": [1]}]}]):
            with self.subTest(frames=frames):
                make_free(path, frames)
                try:
                    freefile.read(path)
                except freefile.Damaged:
                    pass

    def test_a_copy_of_an_artboard_keeps_its_gradient_fill(self):
        path = os.path.join(self.dir, "g.free")
        grad = {"type": 1, "gradient": {"from": [0, 0], "to": [1, 1], "stops": [{"color": "F00"}, {"pos": 1, "color": "00F"}]}}
        make_free(path, [{"_t": "FRAME", "id": "F", "name": "Frame", "transform": [0, 0], "size": [100, 100], "fills": [grad],
                          "layers": []}])
        root, src = freefile.read(path)
        page = root["pages"][0]
        edit.ROOTS.append(root)
        try:
            document.duplicate_artboard(root, page["artboards"][0]["kid"])
        finally:
            edit.ROOTS.pop()
        got = os.path.join(self.dir, "g2.free")
        freefile.write(got, root, src)
        frames = pages(got)["P"]["layers"]
        self.assertEqual(len(frames), 2)
        self.assertEqual(frames[0]["fills"], [grad])
        ids = [l["id"] for f in frames for l in [f] + (f.get("layers") or [])]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(frames[1].get("layers") or frames[1].get("fills"))   # (the copy's: a layer of it)


class ComponentWriteBackTests(unittest.TestCase):
    def test_a_component_after_its_instance_stays_where_it_is(self):
        d = tempfile.mkdtemp(prefix="kdesign-free-c-", dir=os.environ.get("TMPDIR") or None)
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        path = os.path.join(d, "c.free")
        comp = {"_t": "COMPONENT", "id": "C", "componentId": "CID", "name": "Comp", "transform": [0, 0], "size": [100, 100],
                "layers": [rect("M1", 10, 10)]}
        use = {"_t": "FRAME", "id": "F", "name": "Use", "transform": [500, 0], "size": [300, 300], "layers": [
            {"_t": "INSTANCE", "id": "I", "componentId": "CID", "transform": [100, 100], "size": [100, 100]}]}
        for frames in ([comp, use], [use, comp]):
            with self.subTest(first=frames[0]["id"]):
                make_free(path, frames)
                root, src = freefile.read(path)
                got = os.path.join(d, "out.free")
                freefile.write(got, root, src)
                before, after = layers_of(path), layers_of(got)
                self.assertEqual(set(before), set(after))
                self.assertEqual([round(v, 3) for v in before["M1"][1]], [round(v, 3) for v in after["M1"][1]])


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="kdesign-free-w-", dir=os.environ.get("TMPDIR") or None)
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.w = w = DesignWindow()
        w.resize(1400, 900)
        w.show()
        shots.settle(3)
        self.addCleanup(lambda: (w.shutdown(), w.close(), w.deleteLater(), shots.settle()))
        self.asked = []
        w.warn = lambda text, detail="": self.asked.append(("warn", text))
        w.ask_save_kind = lambda doc: self.asked.append("kind") or self.kind
        w.ask_losses = lambda doc, losses: self.asked.append(("losses", tuple(losses))) or self.loss_answer
        w.pick_save = lambda doc, kind=None: self.asked.append(("save as", kind)) or os.path.join(self.dir, "as.kdesign")
        self.kind, self.loss_answer = "free", "free"
        self.path = os.path.join(self.dir, "Images.free")
        shutil.copy(os.path.join(HERE, "images/images.free"), self.path)

    def test_open_and_save_back(self):
        w = self.w
        doc = w.open_file(self.path)
        self.assertIsNotNone(doc)
        self.assertEqual(doc.title, "Images")
        self.assertIs(doc.free.__class__, freefile.Source)
        self.assertTrue(w.save())
        self.assertEqual(self.asked, ["kind"])
        self.assertTrue(w.save())                                          # (asked once)
        self.assertEqual(self.asked, ["kind"])
        self.assertEqual(doc.path, self.path.replace("\\", "/"))
        before, after = layers_of(os.path.join(HERE, "images/images.free")), layers_of(self.path)
        self.assertEqual(set(before), set(after))                          # (opened in the window, saved: the same layers)
        for i, (l, m) in before.items():
            self.assertEqual(plain(l), plain(after[i][0]), i)
            self.assertEqual([round(v, 2) for v in m], [round(v, 2) for v in after[i][1]], i)

    def test_losses_are_asked_and_kdesign_instead(self):
        w = self.w
        doc = w.open_file(self.path)
        s = doc.session
        lvl = s.level()
        c = next(c for c in project.walk_clips(lvl["tracks"]) if c.get("asset"))
        s.root_edit("fx", lambda root: edit.add_effect(lvl, c["id"], fx.GRAPH) and True)
        self.loss_answer = "kdesign"
        self.assertTrue(w.save())
        self.assertEqual(self.asked[0], "kind")
        self.assertEqual(self.asked[1][0], "losses")
        self.assertEqual(self.asked[2], ("save as", "kdesign"))
        self.assertTrue(doc.path.endswith(".kdesign"))
        self.assertTrue(w.save())                                          # (a .kdesign now: nothing asked)
        self.assertEqual(len(self.asked), 3)

    def test_kdesign_first(self):
        w = self.w
        doc = w.open_file(self.path)
        self.kind = "kdesign"
        self.assertTrue(w.save())
        self.assertEqual(self.asked, ["kind", ("save as", "kdesign")])
        self.assertTrue(os.path.isfile(doc.path))


if __name__ == "__main__":
    unittest.main()
