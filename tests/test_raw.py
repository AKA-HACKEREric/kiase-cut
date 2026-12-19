"""RAW photos (raw.py): settings kept in range, the developed picture's name says the file and the settings, and - with rawpy
and a RAW file to try (KIASECUT_RAW_SAMPLE: a path; no RAW file is kept in the tests) - developing, the white balance moving
the colours the right way, the picture written once, and the clip developed anew as one edit."""
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, library, project, raw  # noqa: E402

APP = QApplication.instance() or QApplication([])
SAMPLE = os.environ.get("KIASECUT_RAW_SAMPLE", "")


class Settings(unittest.TestCase):
    def test_clean(self):
        s = raw.clean({"wb": "??", "warmth": 500, "exposure": -9, "denoise": 2.6, "other": 1})
        self.assertEqual((s["wb"], s["warmth"], s["exposure"], s["denoise"]), ("相機", 100.0, -4.0, 3))
        self.assertNotIn("other", s)

    def test_names(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "IMG_1.dng")
            open(src, "wb").close()
            a = raw.developed_path(d, src, {})
            self.assertTrue(a.endswith(".png") and "/RAW/IMG_1_" in a)
            self.assertEqual(a, raw.developed_path(d, src, raw.DEFAULT))           # (the defaults written out: the same)
            self.assertNotEqual(a, raw.developed_path(d, src, {"exposure": 1}))

    def test_found_among_dropped_files(self):
        with tempfile.TemporaryDirectory() as d:
            for n in ("a.DNG", "b.nef", "c.txt"):
                open(os.path.join(d, n), "wb").close()
            got = sorted(os.path.basename(p) for p in library.media_files([d]))
            self.assertEqual(got, ["a.DNG", "b.nef"] if raw.available() else [])


@unittest.skipUnless(raw.available() and os.path.isfile(SAMPLE), "needs rawpy and KIASECUT_RAW_SAMPLE")
class Developing(unittest.TestCase):
    def test_develop_and_white_balance(self):
        base = raw.develop(SAMPLE, {}, half=True).astype(np.float64)
        warm = raw.develop(SAMPLE, {"warmth": 60}, half=True).astype(np.float64)
        self.assertEqual(base.dtype if False else base.shape[2], 3)
        r0, b0 = base[..., 0].mean(), base[..., 2].mean()
        r1, b1 = warm[..., 0].mean(), warm[..., 2].mean()
        self.assertGreater(r1 / max(b1, 1), r0 / max(b0, 1))                   # (warmer: more red against blue)
        bright = raw.develop(SAMPLE, {"exposure": 1}, half=True).astype(np.float64)
        self.assertGreater(bright.mean(), base.mean() * 1.4)

    def test_written_once_and_put_on_a_clip(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        m = raw.media_of(SAMPLE, {}, d)
        self.assertTrue(os.path.isfile(m["path"]))
        stamp = os.stat(m["path"]).st_mtime_ns
        self.assertEqual(raw.media_of(SAMPLE, {}, d)["path"], m["path"])
        self.assertEqual(os.stat(m["path"]).st_mtime_ns, stamp)                # (already there: not made again)
        p = project.new()
        it = library.add_files(p, [m["path"]], probes={m["path"]: {"kind": "image", "width": m["width"], "height": m["height"]}})[0]
        it["raw"] = m["raw"]
        c = library.place_item(p, it, None, 0)
        self.assertEqual(c["media"]["raw"]["source"], m["raw"]["source"])
        m2 = raw.media_of(SAMPLE, {"exposure": 0.5}, d)
        raw.set_raw(p, c["id"], m2)
        self.assertEqual(edit.find(p, c["id"])[1]["media"]["path"], m2["path"])
        self.assertEqual(edit.find(p, c["id"])[1]["media"]["raw"]["settings"]["exposure"], 0.5)


    def test_to_redevelop_finds_the_gone_pictures(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        m = raw.media_of(SAMPLE, {"exposure": 0.25}, d)
        p = project.new()
        it = library.add_files(p, [m["path"]], probes={m["path"]: {"kind": "image", "width": m["width"], "height": m["height"]}})[0]
        it["raw"] = m["raw"]
        library.place_item(p, it, None, 0)
        self.assertEqual(raw.to_redevelop(p), [])
        os.remove(m["path"])
        (job,) = raw.to_redevelop(p)                                        # (the clip and the item name the same picture: once)
        self.assertEqual(job[0], m["path"])
        other = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, other, True)
        moved = raw.redevelop([job], other)
        self.assertTrue(moved[m["path"]].startswith(other) and os.path.isfile(moved[m["path"]]))


@unittest.skipUnless(raw.available() and os.path.isfile(SAMPLE), "needs rawpy and KIASECUT_RAW_SAMPLE")
class OpeningAMovedProject(unittest.TestCase):
    def test_developed_again_where_the_project_is_now(self):
        import time
        from kiasecut import workspace
        from kiasecut.ui.main_window import MainWindow
        base = library.norm(tempfile.mkdtemp(prefix="raw-"))
        self.addCleanup(shutil.rmtree, base, True)
        os.makedirs(base + "/one")
        f = base + "/one/one.kiasecut.json"
        p = project.new(1920, 1080, 30)
        workspace.ensure_info(p, f)
        m = raw.media_of(SAMPLE, {}, base + "/one")
        it = library.add_files(p, [m["path"]], probes={m["path"]: {"kind": "image", "width": m["width"], "height": m["height"]}})[0]
        it["raw"] = m["raw"]
        library.place_item(p, it, None, 0)
        workspace.save(p, f, backup=False)
        shutil.copytree(base + "/one", base + "/two", ignore=shutil.ignore_patterns("RAW"))      # (moved without its RAW/ folder)
        os.rename(base + "/two/one.kiasecut.json", base + "/two/two.kiasecut.json")
        w = MainWindow()
        w.show()
        self.assertTrue(w.open_path(base + "/two/two.kiasecut.json"))
        end = time.monotonic() + 60
        clip = lambda: next(c for t in w.container()["tracks"] for c in t["clips"])
        while time.monotonic() < end and not os.path.isfile(clip()["media"]["path"]):         # (paths in the project folder move with it:
                                                                                                # the picture is made again where it is named)
            APP.processEvents()
            time.sleep(0.02)
        path = clip()["media"]["path"]
        self.assertTrue(path.startswith(base + "/two/RAW/") and os.path.isfile(path), path)
        self.assertEqual(library.lib(w.proj)["items"][0]["path"], path)
        w.dirty = False
        w.close_project()
        w.close()


if __name__ == "__main__":
    unittest.main()
