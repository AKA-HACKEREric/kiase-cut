"""Pictures and videos that are stored turned - a phone held upright stores a landscape picture and says "turn it" beside it - are
read the way up they are meant: their size when they are imported, and their pixels in the preview, the exports, the proxies, the
thumbnails. Every check looks at drawn pictures: a red left half, a blue right half and a white bar on top say which way up it is."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import gpu, library, project, proxies, render, renderexport, tracking, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000
UP = (180, 320)                             # the size of everything here when it is the right way up
LOOK = {"top": "W", "left": "R", "right": "B"}


def name_of(p):
    r, g, b = (int(x) for x in p[:3])
    return "W" if min(r, g, b) > 150 else "R" if r > 130 and b < 110 else "B" if b > 130 and r < 110 else "k" if max(r, g, b) < 60 else "?"


def rgb(img):
    img = img.convertToFormat(QImage.Format_RGBA8888)
    return np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)[:, :img.width(), :3].copy()


def look(a):
    """What is seen at the top, the left and the right (below the bar) of picture a (h x w x 3)."""
    h, w = a.shape[:2]
    at = lambda x, y: name_of(a[int(y * (h - 1)), int(x * (w - 1))])
    return {"top": at(0.5, 0.06), "left": at(0.1, 0.6), "right": at(0.9, 0.6)}


def upright():
    a = np.zeros((UP[1], UP[0], 3), np.uint8)
    a[:, :UP[0] // 2] = (230, 0, 0)
    a[:, UP[0] // 2:] = (0, 0, 230)
    a[:UP[1] // 5] = 240
    return a


def photo(folder, orientation, ext=".jpg"):
    """A picture file that is upright() once it is turned as its EXIF orientation says."""
    im = Image.fromarray(upright())
    undo = {2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180, 4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE,
            6: Image.Transpose.ROTATE_90, 7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_270}.get(orientation)
    if undo is not None:
        im = im.transpose(undo)
    path = os.path.join(folder, f"p{orientation}{ext}").replace("\\", "/")
    exif = im.getexif()
    if orientation != 1:
        exif[0x0112] = orientation
    im.save(path, exif=exif, quality=95)
    return path


def video(folder, turn, codec="libx264"):
    """A 3 s video that is upright() once it is turned `turn` degrees clockwise, as its display matrix says."""
    path = os.path.join(folder, f"{codec}{turn}.mp4").replace("\\", "/")
    png, flat = os.path.join(folder, f"v{turn}.png"), os.path.join(folder, f"flat-{codec}{turn}.mp4")
    im = Image.fromarray(upright())
    if turn:
        im = im.transpose({90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_270}[turn])
    im.save(png)
    extra = ["-tag:v", "hvc1", "-x265-params", "log-level=error"] if codec == "libx265" else []
    run = lambda *a: subprocess.run([find_ffmpeg(), "-v", "error", "-y", *a], check=True, timeout=60, capture_output=True)
    run("-loop", "1", "-framerate", "10", "-i", png, "-t", "3", "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-c:v", codec, *extra, "-g", "10",
        "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_range", "tv", flat)
    run("-display_rotation:v:0", str(-turn), "-i", flat, "-c", "copy", path)
    return path


def view_of(path, kind, size=(180, 320), info=None):
    """A project showing the file, placed as an import places it, on a canvas of `size`."""
    info = info or library.probe(path)
    p = project.new(*size, 10)
    it = {"name": "m", "path": path, "folder": None, **info, "kind": kind}
    c = library.place_item(p, it, None, 0)
    c["duration_us"] = 1 * S
    project.refresh_duration(p)
    return project.link(p)


class Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp().replace("\\", "/")
        cls.photos = {o: photo(cls.tmp, o) for o in range(1, 9)}
        cls.videos = {t: video(cls.tmp, t) for t in (0, 90, 180, 270)}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def drawn(self, view, size=(180, 320), t_us=0):
        out = os.path.join(self.tmp, "still.png")
        self.assertEqual(renderexport.still(view, t_us, size, out), [])
        return np.asarray(Image.open(out).convert("RGB"))


class Reading(Files):
    def test_imported_the_right_way_up(self):
        for o, path in self.photos.items():
            info = library.probe(path)
            self.assertEqual((info["width"], info["height"]), UP, f"photo, orientation {o}")
        for t, path in self.videos.items():
            info = library.probe(path)
            self.assertEqual((info["width"], info["height"]), UP, f"video, {t} degrees")
            self.assertEqual((videoreader.info(path)["w"], videoreader.info(path)["h"]), UP)
            self.assertEqual(tracking.probe(path)[:2], UP)

    def test_drawn_the_right_way_up(self):
        for what, files in (("image", self.photos), ("video", self.videos)):
            for key, path in files.items():
                for on in (True, False):
                    with mock.patch.object(gpu, "enabled", on):
                        a = self.drawn(view_of(path, what))
                    self.assertEqual(look(a), LOOK, f"{what} {key}, {'GPU' if on else 'CPU'} renderer")

    def test_photo_drawn_small(self):
        """(a JPEG is decoded at a fraction of its size, on its side: the levels are upright too)"""
        for o, path in self.photos.items():
            m = render.Mips(path)
            self.assertEqual(m.sizes[0], UP)
            im = m.at(40, 70)
            self.assertEqual((im.width(), im.height()), (45, 80))
            self.assertEqual(look(rgb(im)), LOOK, f"orientation {o}")

    def test_every_decoder(self):
        """The CPU's, and the card's where there is one: the same picture (the card's does not turn it by itself)."""
        ways = [None] + (["cuda"] if gpu.cuda() else []) + ([gpu.hwdecode()] if gpu.hwdecode() else [])
        files = dict(self.videos)
        for t in (90, 270):
            files[f"hevc {t}"] = video(self.tmp, t, "libx265")
        for key, path in files.items():
            for hw in ways:
                for yuv in (False, True):
                    r = videoreader.Readers(preview=True)
                    r.yuv = yuv
                    with mock.patch.object(gpu, "decode_on_gpu", lambda *a, **k: hw):
                        img = r.get(path, 1 * S, *UP) or r.get(path, 1 * S, *UP)
                        if img is None:                         # (the engine is asked for a jump: a stream is what is looked at here)
                            r.recent[path] = [1 * S - 100_000]
                            img = r.get(path, 1 * S, *UP)
                    self.assertFalse(r.no_gpu, f"{key}: the card gave it up ({hw})")
                    pic = img.toImage() if hasattr(img, "toImage") else img
                    self.assertEqual((pic.width(), pic.height()), UP)
                    self.assertEqual(look(rgb(pic)), LOOK, f"{key}, {hw or 'CPU'}, {'YUV' if yuv else 'RGBA'}")
                    r.close()

    def test_proxies(self):
        """A proxy is upright whichever way it is made, and is used for the file."""
        path = self.videos[90]
        inf = videoreader.info(path)
        with mock.patch.object(proxies, "MIN_LINES", 0):
            lines, size = proxies._size(inf)
            self.assertLess(size[0], size[1])
            self.assertEqual({way[0] for way in proxies.recipes(inf)}, {None})
            for way in proxies.recipes(inf):
                out = os.path.join(self.tmp, "proxy.mp4")
                r = subprocess.run(proxies.command(path, out, inf["fps"], lines, inf["matrix"], way=way, size=size, codec=inf["codec"]),
                                   capture_output=True, timeout=60)
                self.assertEqual(r.returncode, 0, r.stderr)
                got = subprocess.run([find_ffmpeg(), "-v", "error", "-i", out, "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True,
                                     timeout=60).stdout
                pic = QImage.fromData(got)
                self.assertEqual((pic.width(), pic.height()), size, str(way))
                self.assertEqual(look(rgb(pic)), LOOK, str(way))

    def test_exports(self):
        """KiaseCut's own export and MLT's."""
        for path, kind in ((self.videos[90], "video"), (self.videos[270], "video"), (self.photos[6], "image")):
            view = view_of(path, kind)
            out = os.path.join(self.tmp, "own.mp4")
            renderexport.export(view, out, (180, 320), 10, 0, 5, {"crf": 10, "preset": "veryfast"}, cache_dir=self.tmp)
            self.assertEqual(look(self.first(out)), LOOK, "its own")
            from kiasecut import mltlib
            if not mltlib.ENABLED:
                continue
            from kiasecut import build
            from kiasecut.client import EngineClient
            cache = os.path.join(self.tmp, "mlt")
            os.makedirs(cache, exist_ok=True)
            xml, out = build.build(view, cache, os.path.join(cache, "x.mlt")), os.path.join(self.tmp, "mlt.mp4")
            eng = EngineClient(180, 320)
            try:
                eng.export(xml, out, None, **{"in": 0, "out": 5})
            finally:
                eng.close()
            self.assertEqual(look(self.first(out)), LOOK, "MLT's")

    def first(self, path):
        got = subprocess.run([find_ffmpeg(), "-v", "error", "-i", path, "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True,
                             timeout=60).stdout
        return rgb(QImage.fromData(got))

    def test_thumbnails(self):
        from kiasecut.ui.library import thumb_image
        for o, path in self.photos.items():
            im = thumb_image(path)
            self.assertGreater(im.height(), im.width())
            self.assertEqual(look(rgb(im)), LOOK, f"orientation {o}")


if __name__ == "__main__":
    unittest.main()
