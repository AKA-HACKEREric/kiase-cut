"""壓力測試 - 奇怪的檔案: project files cut short at random places (seeded), garbage, the wrong JSON, JSON nested 100000 deep,
absurd version numbers (with min_reader), unknown keys everywhere, missing media of every kind, a 20000 x 20000 picture
(synthesized: a real PNG of a few hundred KB, and one cut short after its header). Expected: no crash, no hang, an error the
open dialog can show (project.load raises; the main window shows any exception), nothing written over or added beside the
file, and what opens draws and saves."""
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

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, library, project, render  # noqa: E402
import stresskit as sk  # noqa: E402

APP = QApplication.instance() or QApplication([])

try:
    from kiasecut import glrender
    _probe = glrender.GLRenderer()
    _probe.render(sk.project_of([sk.shape("probe")]), 0, 8, 8)
    GL = _probe if not _probe.errors else None
except Exception:
    GL = None


def a_project():
    """A small project with a bit of everything: a shape, a text, a path in a boolean group, a picture, a sound."""
    p = sk.project_of([sk.shape("a"), sk.text_clip("b", "字 AV"), sk.path_clip("c", sk.random_paths(__import__("random").Random(4), "holes")),
                       sk.base("pic", media={"path": "/nowhere/圖.png", "width": 640, "height": 480})])
    g = edit.make_group(p, p, ["a", "c"])
    edit.set_group_boolean(p, g["id"], "subtract")
    p["tracks"].append({"id": "ta", "kind": "audio", "name": "a", "clips": [
        {"id": "snd", "type": "audio", "name": "s", "start_us": 0, "duration_us": 2 * sk.S, "source_start_us": 0,
         "media": {"path": "/nowhere/聲.mp3", "duration_us": 10 * sk.S}, "volume": 1.0}]})
    project.link(p)
    return p


class WeirdFiles(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "怪.kiasecut.json")
        self.good = project.stamp_version(json.loads(project.dumps(a_project())))

    def listing(self):
        return sorted(os.path.relpath(os.path.join(r, f), self.dir) for r, _, fs in os.walk(self.dir) for f in fs)

    def try_open(self, data, backup_ok=False):
        """Write data (bytes) as the project file and open it: an exception or a project, never a crash; the file is as
        it was, and nothing is added next to it (but Backup/, for an older file). What opens is drawn and saved again."""
        with open(self.path, "wb") as fh:
            fh.write(data)
        keep = lambda names: [f for f in names if not (backup_ok and f.startswith("Backup" + os.sep))]
        before = keep(self.listing())
        with sk.watchdog(60):
            try:
                p = project.load(self.path)
            except Exception as exc:
                p, err = None, exc
        with open(self.path, "rb") as fh:
            self.assertEqual(fh.read(), data, "opening it changed the file")
        self.assertEqual(keep(self.listing()), before, "opening it wrote files")
        if p is None:
            self.assertTrue(str(err) or type(err).__name__)
            return err
        for r in [render.Renderer()] + ([GL] if GL else []):
            r.errors.clear()
            with sk.watchdog(60):
                try:
                    r.render(p, 0, 64, 36)
                except Exception:
                    pass
        out = os.path.join(self.dir, "again.kiasecut.json")
        try:
            project.save(p, out)
        except Exception:
            return p
        project.load(out)                                  # (what it saved opens)
        os.remove(out)
        return p

    def test_cut_short_anywhere(self):
        rng, seed = sk.seeded("truncated")
        data = json.dumps(self.good, ensure_ascii=False, indent=1).encode("utf-8")
        cuts = sorted({0, 1, len(data) - 1} | {rng.randrange(len(data)) for _ in range(40)})
        for n in cuts:
            with self.subTest(cut=n, seed=seed):
                got = self.try_open(data[:n])
                self.assertIsInstance(got, Exception, "a file cut short opened")

    def test_flipped_bytes(self):
        rng, seed = sk.seeded("flipped")
        data = json.dumps(self.good, ensure_ascii=False).encode("utf-8")
        for _ in range(30):
            b = bytearray(data)
            for _ in range(rng.randint(1, 8)):
                b[rng.randrange(len(b))] = rng.randrange(256)
            with self.subTest(seed=seed):
                self.try_open(bytes(b))

    def test_a_clip_that_fails_to_draw_leaves_no_painter_on(self):
        """A clip whose drawing raises (weird values) is skipped; no painter may stay on the pictures drawn for it - Qt crashes
        when such a picture goes (CI: "Cannot destroy paint device that is being painted", then a segmentation fault, as
        the error unwound out of a group's layer)."""
        made = []

        class Watched(render.QPainter):
            def __init__(self, *a):
                super().__init__(*a)
                made.append(self)
        p = sk.project_of([sk.shape("a"), sk.shape("b"), sk.shape("c")])
        edit.make_group(p, p, ["a", "b"])
        project.link(p)

        def boom(*_a, **_k):
            raise ValueError("weird data")
        r = render.Renderer()
        with mock.patch.object(render, "QPainter", Watched), mock.patch.object(render.Renderer, "draw_content", boom):
            r.render(p, 0, 64, 36)
        self.assertTrue(r.errors)                                  # (the group was skipped, the rest drawn)
        self.assertGreater(len(made), 1)
        self.assertEqual([q for q in made if q.isActive()], [])

    def test_not_a_project(self):
        cases = {"empty": b"", "garbage": bytes(range(256)) * 20, "a list": b"[]", "null": b"null", "a number": b"3",
                 "a string": b'"x"', "UTF-16": json.dumps(self.good).encode("utf-16"),
                 "BOM": b"\xef\xbb\xbf" + json.dumps(self.good).encode(),
                 "nested 100000 deep": b"[" * 100000 + b"]" * 100000, "objects 50000 deep": b'{"a":' * 50000 + b"1" + b"}" * 50000,
                 "big empty object": b"{" + b'"k": 1,' * 200000 + b'"z": 0}', "a PNG": b"\x89PNG\r\n\x1a\n" + bytes(100)}
        for label, data in cases.items():
            with self.subTest(case=label):
                self.assertIsInstance(self.try_open(data), Exception, f"{label} opened as a project")

    def test_broken_structure(self):
        def tl(d):
            return d["compounds"][d["active_timeline"]]

        def first(d):
            return next(t for t in tl(d)["tracks"] if t.get("clips"))
        cases = {"no compounds": lambda d: d.pop("compounds"), "active timeline missing": lambda d: d.update(active_timeline="nope"),
                 "tracks a string": lambda d: tl(d).update(tracks="x"), "junk clips": lambda d: first(d).update(clips=[None, 3]),
                 "clip without id": lambda d: first(d)["clips"][0].pop("id"),
                 "two clips one id": lambda d: first(d)["clips"].append(dict(first(d)["clips"][0])),
                 "group pointing nowhere": lambda d: d["compounds"].clear() or d["compounds"].update(tl1={"tracks": [{"id": "t", "kind": "video", "clips": [
                     {"id": "g", "type": "group", "compound_id": "missing", "start_us": 0, "duration_us": 1}]}]}),
                 "compound in itself": lambda d: tl(d)["tracks"][0]["clips"].append(
                     {"id": "self", "type": "compound", "compound_id": d["active_timeline"], "start_us": 0, "duration_us": 10 ** 6,
                      "source_start_us": 0, "transform": sk.tf()})}
        for label, mutate in cases.items():
            with self.subTest(case=label):
                d = json.loads(json.dumps(self.good))
                mutate(d)
                self.try_open(json.dumps(d).encode())

    def test_absurd_versions(self):
        for key in ("version", "min_reader"):
            for v in ("abc", None, -1, 0, 10 ** 100, 1e308, True, [], {}, "99", project.VERSION + 1):
                with self.subTest(key=key, value=v):
                    d = json.loads(json.dumps(self.good))
                    d[key] = v
                    got = self.try_open(json.dumps(d).encode(), backup_ok=True)
                    if key == "min_reader" and isinstance(v, (int, float)) and not isinstance(v, bool) and v > project.VERSION:
                        self.assertIsInstance(got, project.TooNew)

    def test_absurd_versions_give_a_clear_error(self):
        """version "abc" / None / "99" / [] stopped project.load with a bare TypeError ("'<' not supported between instances
        of 'str' and 'int'"), and a few broken structures with TypeError / AttributeError, which the open dialog showed
        (found by these tests). Now: a ValueError that says the file is damaged, or the project opened (as min_reader "abc" is)."""
        def tl(d):
            return d["compounds"][d["active_timeline"]]
        cases = {"version 'abc'": lambda d: d.update(version="abc"), "version None": lambda d: d.update(version=None),
                 "version '99'": lambda d: d.update(version="99"), "tracks a string": lambda d: tl(d).update(tracks="x"),
                 "junk clips": lambda d: next(t for t in tl(d)["tracks"] if t.get("clips")).update(clips=[None, 3])}
        for label, mutate in cases.items():
            with self.subTest(case=label):
                d = json.loads(json.dumps(self.good))
                mutate(d)
                got = self.try_open(json.dumps(d).encode(), backup_ok=True)
                if isinstance(got, Exception):
                    self.assertIsInstance(got, ValueError, f"{label}: {type(got).__name__}: {got}")

    def test_unknown_keys_everywhere_survive(self):
        rng, seed = sk.seeded("unknown keys")
        d = json.loads(json.dumps(self.good))
        planted = []

        def plant(node, where):
            if isinstance(node, dict):
                for k in list(node):
                    plant(node[k], where + [k])
                if rng.random() < 0.5 and where and where[-1] not in ("keys", "compounds"):   # (compounds: a table of ids, an entry is a compound)
                    k = f"future_{len(planted)}"
                    node[k] = {"n": len(planted), "s": "未來"}
                    planted.append(k)
            elif isinstance(node, list):
                for i, v in enumerate(node):
                    plant(v, where + [i])
        plant(d, [])
        d.update(version=project.VERSION + 5, min_reader=project.VERSION)
        p = self.try_open(json.dumps(d, ensure_ascii=False).encode())
        self.assertNotIsInstance(p, Exception, f"seed {seed}")
        out = os.path.join(self.dir, "kept.kiasecut.json")
        project.save(p, out)
        text = open(out, encoding="utf-8").read()
        lost = [k for k in planted if f'"{k}"' not in text]
        self.assertEqual(lost, [], f"seed {seed}: unknown keys lost in a save")

    def test_missing_media_of_every_kind(self):
        p = a_project()
        for c in [sk.base("vid", type="video", media={"path": "/nowhere/片.mp4", "width": 1920, "height": 1080, "duration_us": 10 ** 7}),
                  sk.base("svg", media={"path": "/nowhere/向量.svg", "width": 100, "height": 100}),
                  sk.base("empty", media={"path": "", "width": 0, "height": 0}),
                  sk.base("dir", media={"path": self.dir, "width": 10, "height": 10})]:
            p["tracks"].insert(0, {"id": "t" + c["id"], "kind": "video", "name": "v", "clips": [c]})
        project.link(p)
        project.save(p, self.path)
        q = project.load(self.path)
        for r in [render.Renderer()] + ([GL] if GL else []):
            with sk.watchdog(60):
                img = r.render(q, 0, 96, 54)
            self.assertEqual((img.width(), img.height()), (96, 54))


class HugePicture(unittest.TestCase):
    """A 20000 x 20000 picture (1.6 GB once decoded): importing it is refused with an error the import shows, a clip of it
    is drawn as the missing-picture mark - without decoding it, so memory stays low."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.whole = sk.huge_png(os.path.join(cls.dir, "huge.png"))
        cls.cut = sk.huge_png(os.path.join(cls.dir, "cut.png"), complete=False)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, True)

    def test_probe_refuses_or_reads_the_size(self):
        for f in (self.whole, self.cut):
            with self.subTest(file=os.path.basename(f)):
                before = open(f, "rb").read()
                try:
                    info = library.probe(f)
                except Exception:                        # (the import catches any: "could not import")
                    info = None
                if info:
                    self.assertEqual((info["width"], info["height"]), (20000, 20000))
                self.assertEqual(open(f, "rb").read(), before)

    def test_a_clip_of_it_draws_quickly_and_small(self):
        for f in (self.whole, self.cut):
            for r in [render.Renderer()] + ([GL] if GL else []):
                with self.subTest(file=os.path.basename(f), renderer=type(r).__name__):
                    m0 = sk.rss_mb()
                    c = sk.base("big", media={"path": f, "width": 20000, "height": 20000})
                    with sk.Timer() as t, sk.watchdog(60):
                        img = r.render(sk.project_of([c]), 0, 192, 108)
                    self.assertEqual((img.width(), img.height()), (192, 108))
                    self.assertLess(t.secs, 20)
                    self.assertLess(sk.rss_mb() - m0, 1200, "drawing a clip of a huge picture kept too much memory")


if __name__ == "__main__":
    unittest.main()
