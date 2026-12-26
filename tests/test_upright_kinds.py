"""Files that say how they are turned in a way of their own (kiasecut/upright.py): pictures that are no JPEG, videos whose display matrix
mirrors them or turns them by an odd angle. MLT knows less of that than ffmpeg and Qt do: what it cannot do it is not asked for."""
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

import test_upright as files  # noqa: E402
from kiasecut import gpu, library, matting, mltlib, project, renderexport, tracking, upright, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402

S, UP, LOOK = files.S, files.UP, files.LOOK
UNDO = {90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_270}


def run(*args):
    subprocess.run([find_ffmpeg(), "-v", "error", "-y", *args], check=True, timeout=60, capture_output=True)


def mirrored(folder, turn):
    """A 1 s video that is the_picture() once it is mirrored left to right and then turned `turn` degrees clockwise, as its matrix says."""
    im = Image.fromarray(files.the_picture())
    im = (im.transpose(UNDO[turn]) if turn else im).transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    png, flat = os.path.join(folder, f"m{turn}.png"), os.path.join(folder, f"m{turn}-flat.mp4")
    path = os.path.join(folder, f"mirrored{turn}.mp4").replace("\\", "/")
    im.save(png)
    run("-loop", "1", "-framerate", "10", "-i", png, "-t", "1", "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-c:v", "libx264", "-g", "10",
        "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_range", "tv", flat)
    # (these flip after the turn: mirrored first and then turned clockwise is the same as turned the other way and then mirrored)
    run("-display_rotation:v:0", str(turn), "-display_hflip:v:0", "-i", flat, "-c", "copy", path)
    return path


def frames_of(path):
    """Every picture of a video file, as [h x w x 3]."""
    w, h = videoreader.info(path)["w"], videoreader.info(path)["h"]
    raw = subprocess.run([find_ffmpeg(), "-v", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=60).stdout
    return list(np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3))


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp().replace("\\", "/")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def still(self, view):
        out = os.path.join(self.tmp, "still.png")
        self.assertEqual(renderexport.still(view, 0, UP, out), [])
        return np.asarray(Image.open(out).convert("RGB"))

    def exported(self, view, n=5):
        """The pictures of the plain MP4 export, made the way the export window chooses."""
        out = os.path.join(self.tmp, "out.mp4")
        if renderexport.needs_renderer(view) or not mltlib.ENABLED:
            renderexport.export(view, out, UP, 10, 0, n, {"crf": 10, "preset": "veryfast"}, cache_dir=self.tmp)
        else:
            from kiasecut import build
            from kiasecut.client import EngineClient
            cache = os.path.join(self.tmp, "mlt")
            os.makedirs(cache, exist_ok=True)
            xml = build.build(view, cache, os.path.join(cache, "x.mlt"))
            eng = EngineClient(*UP)
            try:
                eng.export(xml, out, None, **{"in": 0, "out": n})
            finally:
                eng.close()
        videoreader._info.pop(out, None)
        return frames_of(out)


class Pictures(Case):
    def test_the_export_shows_what_the_preview_does(self):
        """Whatever a picture says and in whichever way a kind of file says it. (MLT turns a JPEG; whether it turns a TIFF depends on
        how new it is.)"""
        for ext in (".jpg", ".tif", ".png", ".webp"):
            for o in (1, 3, 5, 6):
                path = files.photo(self.tmp, o, ext)
                with self.subTest(ext=ext, orientation=o):
                    info = library.probe(path)
                    size = (info["width"], info["height"])
                    im = upright.load(path)
                    self.assertEqual((im.width(), im.height()), size)
                    view = files.view_of(path, "image", info=info)
                    seen = files.look(self.still(view))
                    if ext in (".jpg", ".tif"):                      # (PNG and WebP: shown as they are stored, everywhere)
                        self.assertEqual(size, UP)
                        self.assertEqual(seen, LOOK)
                    out = [files.look(x) for x in self.exported(view)]
                    # (once, on the CI, MLT 7.22's first picture of a TIFF was all white, which is what it gives where it could not read one)
                    self.assertEqual(out[0], seen, f"exported by {'the program' if renderexport.needs_renderer(view) else 'MLT'}, frame by frame: {out}")

    def test_one_that_mlt_can_do_is_left_to_it(self):
        for ext, o, own in ((".jpg", 6, False), (".tif", 1, False), (".tif", 6, True)):
            view = files.view_of(files.photo(self.tmp, o, ext), "image")
            self.assertEqual(renderexport.needs_renderer(view), own, (ext, o))


class Mirrored(Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.videos = {t: mirrored(cls.tmp, t) for t in (0, 90, 180, 270)}

    def test_what_the_file_says(self):
        for t, path in self.videos.items():
            info = library.probe(path)
            self.assertEqual((info["width"], info["height"], info["turn"]), (*UP, upright.MIRROR + t), t)
            self.assertEqual(files.look(frames_of(path)[0]), LOOK, "(what ffmpeg makes of it)")

    def test_jumped_to_and_played(self):
        """The same way round: a jump is not asked of MLT, which does not mirror."""
        for t, path in self.videos.items():
            r = videoreader.Readers()
            try:
                for us in (500_000, 600_000, 200_000):                  # (a jump, played on from there, a jump back)
                    img = r.get(path, us, *UP)
                    self.assertIsNotNone(img, f"{t} at {us}: left to the engine")
                    self.assertEqual(files.look(files.rgb(img)), LOOK, t)
            finally:
                r.close()

    def test_exports(self):
        """Every frame of it, the first as well."""
        for t, path in self.videos.items():
            got = [files.look(f) for f in self.exported(files.view_of(path, "video"))]
            self.assertEqual(got, [LOOK] * len(got), t)

    def test_what_reads_it_elsewhere(self):
        for t, path in self.videos.items():
            self.assertEqual(tracking.probe(path)[:2], UP)
            self.assertEqual(files.look(matting.read_frame(path)), LOOK, t)


class FirstFrame(Case):
    def test_as_the_later_ones(self):
        """(the first may come from another reader than the rest)"""
        for t in (90, 270):
            view = files.view_of(files.video(self.tmp, t), "video")
            out = os.path.join(self.tmp, "own.mp4")
            renderexport.export(view, out, UP, 10, 0, 6, {"crf": 10, "preset": "veryfast"}, cache_dir=self.tmp)
            videoreader._info.pop(out, None)
            got = [files.look(f) for f in frames_of(out)]
            self.assertEqual(got, [LOOK] * len(got), t)


class OddAngles(Case):
    def test_only_a_quarter_turn_is_one(self):
        """ffmpeg turns such a video inside the size it has; the size was swapped for one of 80 degrees."""
        flat = files.video(self.tmp, 0)
        for angle, turn in ((80, 0), (91, 0), (100, 0), (45, 0), (3, 0), (90, 90), (179, 0)):
            path = f"{self.tmp}/odd{angle}.mp4"
            run("-display_rotation:v:0", str(-angle), "-i", flat, "-c", "copy", path)
            png = subprocess.run([find_ffmpeg(), "-v", "error", "-i", path, "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True, timeout=60).stdout
            im = QImage.fromData(png)
            info = library.probe(path)
            self.assertEqual((info["turn"], info["width"], info["height"]), (turn, im.width(), im.height()), angle)

    def test_without_a_matrix(self):
        """What an older ffprobe says: the tag alone."""
        for tag, turn in (("90", 90), ("270", 270), ("-90", 270), ("80", 0), ("134", 0), ("x", 0), ("nan", 0)):
            self.assertEqual(upright.video_turn({"tags": {"rotate": tag}}), turn, tag)


class CardFilters(unittest.TestCase):
    """What a card's decoder is asked for (no card needed): its pictures are scaled lying as they are stored, brought back, then turned."""

    def test_the_order(self):
        for hw in ("cuda", "vaapi", "d3d11va", "qsv"):
            for turn, turned in ((0, None), (90, "transpose=clock"), (180, "hflip,vflip"), (270, "transpose=cclock")):
                for yuv in (None, {"full": False, "matrix": "bt709"}):
                    with mock.patch.object(videoreader, "info", lambda path: {"turn": turn}), \
                            mock.patch.object(gpu, "hw_input", lambda *a: ["-hwaccel", hw]):
                        cmd = videoreader.Stream.command("a.mp4", 0, 180, 320, 10.0, hw, yuv=yuv)
                    self.assertLess(cmd.index("-noautorotate"), cmd.index("-i"), "(ffmpeg does not turn it as well)")
                    vf = cmd[cmd.index("-vf") + 1]
                    w, h = upright.size(180, 320, turn)
                    self.assertRegex(vf.split("hwdownload")[0], rf"{w}\D+{h}\b", (hw, turn))
                    if turned:
                        self.assertEqual(vf.count(turned), 1, vf)
                        self.assertLess(vf.index("hwdownload"), vf.index(turned), vf)
                    else:
                        self.assertNotRegex(vf, "transpose|flip")
                    if yuv is None:
                        self.assertTrue(vf.endswith("format=rgba"), vf)

    def test_a_mirrored_one_is_not_the_cards(self):
        for turn in (0, 90, 180, 270):
            self.assertTrue(upright.on_card(turn))
            self.assertFalse(upright.on_card(upright.MIRROR + turn))


class Replaced(Case):
    """A file that is another one now, under the same name."""

    def test_turned_another_way(self):
        path = f"{self.tmp}/same.mp4"
        shutil.copy(files.video(self.tmp, 0), path)
        self.assertEqual(videoreader.info(path)["turn"], 0)
        lying = f"{self.tmp}/lying.mp4"
        run("-display_rotation:v:0", "-90", "-i", path, "-c", "copy", lying)
        shutil.copyfile(lying, path)
        with mock.patch.object(videoreader, "CHECK_S", 0.0):
            info = videoreader.info(path)
        self.assertEqual((info["w"], info["h"], info["turn"]), (UP[1], UP[0], 90))
        self.assertEqual((info["w"], info["h"]), (library.probe(path)["width"], library.probe(path)["height"]))

    def test_one_that_was_not_there(self):
        path = f"{self.tmp}/later.mp4"
        self.assertIsNone(videoreader.info(path))
        shutil.copy(files.video(self.tmp, 90), path)
        with mock.patch.object(videoreader, "CHECK_S", 0.0):
            self.assertEqual(videoreader.info(path)["turn"], 90)
            os.remove(path)
            self.assertEqual(videoreader.info(path)["turn"], 90, "gone again for a while: its proxy is still shown")

    def test_not_looked_at_for_every_frame(self):
        path = files.video(self.tmp, 0)
        videoreader.info(path)
        with mock.patch.object(videoreader, "CHECK_S", 60.0), mock.patch.object(videoreader.os, "stat", side_effect=AssertionError("asked again")):
            for _ in range(50):
                self.assertEqual(videoreader.info(path)["turn"], 0)


if __name__ == "__main__":
    unittest.main()
