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


if __name__ == "__main__":
    unittest.main()
