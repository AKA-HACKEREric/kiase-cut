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
