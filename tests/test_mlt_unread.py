"""Files MLT cannot read, in its export. In the place of one it draws white, for as long as the clip lasts, and says nothing: a finished
file with a white picture in it.

A picture its Qt has no reader for (TIFF and WebP where qt5-image-formats-plugins is not installed, as on Ubuntu) went to its reader of
videos, which has a file of one frame decoded only when that frame is asked for before the others. Several threads ask at once: now
and then every frame was white. So MLT is given only the kinds its Qt always reads, and the engine looks at who reads each file."""
import os
import re
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import test_upright as files  # noqa: E402
from kiasecut import build, project, upright  # noqa: E402
from kiasecut.client import EngineClient  # noqa: E402
from test_mlt_fit import mlt_works  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp().replace("\\", "/")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def built(self, view):
        """(the MLT project's path, the files it has MLT read as pictures)"""
        xml = build.build(view, os.path.join(self.tmp, "cache"), os.path.join(self.tmp, "x.mlt"))
        with open(xml, encoding="utf-8") as fh:
            return xml, re.findall(r'<property name="mlt_service">qimage</property><property name="resource">([^<]*)<', fh.read())


class Given(Case):
    """What MLT is given for a picture."""

    def test_a_kind_its_qt_may_not_read_is_a_png(self):
        for ext in (".tif", ".webp", ".bmp", ".gif"):
            with self.subTest(ext):
                path = f"{self.tmp}/p{ext}"
                Image.fromarray(files.the_picture()).save(path)
                _, (given,) = self.built(files.view_of(path, "image"))
                with Image.open(given) as im:
                    self.assertEqual(im.format, "PNG")
                    self.assertEqual(files.look(np.asarray(im.convert("RGB"))), files.LOOK)

    def test_a_png_or_a_jpeg_is_itself(self):
        for ext in (".png", ".jpg"):
            path = files.photo(self.tmp, 1, ext)
            self.assertEqual(self.built(files.view_of(path, "image"))[1], [path])

    def test_by_what_is_in_it_not_by_its_name(self):
        path = f"{self.tmp}/named.png"
        Image.fromarray(files.the_picture()).save(path, format="TIFF")
        _, (given,) = self.built(files.view_of(path, "image"))
        with Image.open(given) as im:
            self.assertEqual(im.format, "PNG")

    def test_a_see_through_one_stays_so(self):
        a = np.zeros((40, 40, 4), np.uint8)
        a[:, :20] = (200, 100, 50, 128)
        Image.fromarray(a).save(f"{self.tmp}/a.tif")
        _, (given,) = self.built(files.view_of(f"{self.tmp}/a.tif", "image"))
        with Image.open(given) as im:
            self.assertEqual((im.mode, im.getpixel((5, 5))[3], im.getpixel((30, 5))[3]), ("RGBA", 128, 0))

    def test_made_anew_when_the_file_is_another(self):
        path = f"{self.tmp}/p.tif"
        Image.new("RGB", (40, 40), (255, 0, 0)).save(path)
        view = files.view_of(path, "image")
        _, (first,) = self.built(view)
        Image.new("RGB", (40, 40), (0, 0, 255)).save(path)
        os.utime(path, (1, 1))
        _, (second,) = self.built(view)
        self.assertNotEqual(first, second)
        with Image.open(second) as im:
            self.assertEqual(im.convert("RGB").getpixel((5, 5)), (0, 0, 255))


@unittest.skipUnless(build.find_ffmpeg() and mlt_works(), "no ffmpeg or MLT")
class Exported(Case):
    """The engine does not export what MLT did not read."""

    def export(self, xml):
        out = os.path.join(self.tmp, "out.mp4")
        eng = EngineClient(16, 16)
        try:
            eng.export(xml, out, None, **{"in": 0, "out": 3})
        finally:
            eng.close()
        return out

    def refused(self, xml, path):
        with self.assertRaisesRegex(RuntimeError, re.escape(os.path.basename(path))):
            self.export(xml)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "out.mp4")))

    def test_whole_files_are_exported(self):
        sound = f"{self.tmp}/s.wav"
        build.subprocess.run([build.find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=d=1", sound], check=True, timeout=60)
        for path, kind in ((files.photo(self.tmp, 1, ".tif"), "image"), (files.photo(self.tmp, 1, ".jpg"), "image"), (files.video(self.tmp, 0), "video"),
                           (sound, "audio")):
            with self.subTest(path):
                self.assertGreater(os.path.getsize(self.export(self.built(files.view_of(path, kind))[0])), 0)

    def test_a_picture_it_cannot_read(self):
        """(cut off after its first bytes, which are still those of its kind; something else altogether; not there)"""
        for ext in (".png", ".jpg", ".tif"):
            for left in (40, 0, None):
                with self.subTest(ext=ext, left=left):
                    path = files.photo(self.tmp, 1, ext)
                    view = files.view_of(path, "image")
                    if left is None:
                        os.remove(path)
                    else:
                        with open(path, "r+b") as fh:
                            fh.truncate(left)
                            fh.write(b"" if left else b"x" * 100)
                    self.refused(self.built(view)[0], path)

    def test_a_video_it_cannot_read(self):
        path = files.video(self.tmp, 0)
        xml, _ = self.built(files.view_of(path, "video"))
        with open(path, "wb") as fh:
            fh.write(b"x" * 100)
        self.refused(xml, path)

    def test_one_inside_a_compound(self):
        path = files.photo(self.tmp, 1, ".png")
        p = files.view_of(path, "image")
        inner = {"width": p["width"], "height": p["height"], "tracks": p["tracks"]}
        clip = {"id": "k", "type": "compound", "name": "k", "start_us": 0, "duration_us": p["duration_us"], "source_start_us": 0, "compound": inner,
                "transform": dict(upright.PLAIN_TRANSFORM, x=0.0, y=0.0, rotation=0.0, opacity=1.0)}
        p = dict(p, tracks=[{"id": "t9", "kind": "video", "name": "k", "clips": [clip]}])
        project.refresh_duration(p)
        xml, _ = self.built(p)
        self.assertGreater(os.path.getsize(self.export(xml)), 0)
        os.remove(os.path.join(self.tmp, "out.mp4"))
        os.remove(path)
        self.refused(xml, path)

    def test_a_picture_read_by_its_reader_of_videos(self):
        """That one gives white now and then: a project that has it read a picture is refused, not left to chance."""
        path = files.photo(self.tmp, 1, ".png")
        xml, _ = self.built(files.view_of(path, "image"))
        with open(xml, encoding="utf-8") as fh:
            text = fh.read()
        # (a picture only ffmpeg reads: what MLT's Qt does with a TIFF where it has no reader for it)
        subject = f"{self.tmp}/p.dpx"
        build.subprocess.run([build.find_ffmpeg(), "-v", "error", "-y", "-i", path, subject], check=True, timeout=60)
        with open(xml, "w", encoding="utf-8") as fh:
            fh.write(text.replace(path, subject))
        self.refused(xml, subject)


if __name__ == "__main__":
    unittest.main()
