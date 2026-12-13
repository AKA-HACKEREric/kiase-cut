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
        pages(self.path)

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
