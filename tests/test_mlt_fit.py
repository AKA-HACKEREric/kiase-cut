"""The MLT export of a picture or a video that is not of the canvas' shape: fitted into the canvas, as the preview draws it -
not stretched over all of it (a square picture in a 16:9 project came out 16:9; a phone's upright video filled the frame)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402

from kiasecut import build, project, renderexport  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402
from kiasecut.client import EngineClient  # noqa: E402

APP = QGuiApplication.instance() or QGuiApplication([])
S = 1_000_000
W, H, FPS = 160, 90, 10


def mlt_works():
    try:
        from kiasecut.mltlib import Mlt
        Mlt()
        return True
    except Exception:
        return False


def tf(**kw):
    return dict({"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}, **kw)


@unittest.skipUnless(find_ffmpeg() and mlt_works(), "no ffmpeg or MLT")
class MltFitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        for name, w, h, colour in (("blue.png", W, H, "#0000ff"), ("red.png", 40, 40, "#ff0000"), ("wide.png", 160, 40, "#ff0000")):
            img = QImage(w, h, QImage.Format_RGB32)
            img.fill(QColor(colour))
            img.save(os.path.join(cls.dir, name))
        cls.tall = os.path.join(cls.dir, "tall.mp4")
        subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=90x160:r=10:d=1",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", cls.tall], check=True)
        cls.engine = EngineClient(W, H)

    @classmethod
    def tearDownClass(cls):
        cls.engine.close()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def picture(self, clip, size=(W, H)):
        """MLT's picture of clip over a blue background, in a project of size: pixel(x, y) -> (r, g, b)."""
        w, h = size
        p = project.new(w, h, FPS)
        bg = {"id": "bg", "type": "image", "name": "bg", "start_us": 0, "duration_us": S, "source_start_us": 0,
              "media": {"path": os.path.join(self.dir, "blue.png"), "width": w, "height": h}, "transform": tf()}
        clip = dict({"id": "c", "name": "c", "start_us": 0, "duration_us": S, "source_start_us": 0, "transform": tf()}, **clip)
        p["tracks"] = [{"id": "t0", "kind": "video", "name": "bg", "clips": [bg]},
                       {"id": "t1", "kind": "video", "name": "fg", "clips": [clip]}]
        project.refresh_duration(p)
        p = project.link(p)
        self.assertFalse(renderexport.needs_renderer(p))                 # (the editor's export takes MLT for it)
        xml = build.build(json.loads(json.dumps(p)), os.path.join(self.dir, "cache"), os.path.join(self.dir, "fit.mlt"))
        self.engine.load(xml)
        px, pw, ph, _ = self.engine.frame(5, w, h)
        self.assertEqual((pw, ph), (w, h))
        return lambda x, y: tuple(px[(y * pw + x) * 4: (y * pw + x) * 4 + 3])

    def red(self, c):
        return c[0] > 200 and c[2] < 60

    def blue(self, c):
        return c[2] > 200 and c[0] < 60

    def image(self, name, w, h, **kw):
        return dict({"type": "image", "media": {"path": os.path.join(self.dir, name), "width": w, "height": h}}, **kw)

    def test_a_square_picture_stays_square(self):
        at = self.picture(self.image("red.png", 40, 40))                 # fitted: 90 x 90 in the middle (x 35 .. 125)
        self.assertTrue(self.red(at(80, 45)) and self.red(at(40, 45)) and self.red(at(120, 45)) and self.red(at(80, 3)))
        self.assertTrue(self.blue(at(28, 45)) and self.blue(at(132, 45)), (at(28, 45), at(132, 45)))

    def test_a_wide_picture_on_an_upright_canvas(self):
        at = self.picture(self.image("wide.png", 160, 40), size=(90, 160))     # fitted: 90 x 22.5 in the middle (y 69 .. 91)
        self.assertTrue(self.red(at(45, 80)) and self.red(at(3, 80)))
        self.assertTrue(self.blue(at(45, 60)) and self.blue(at(45, 100)), (at(45, 60), at(45, 100)))

    def test_scaled_and_moved(self):
        # half the size (45 x 45), a quarter of the canvas to the right of the middle: x 97.5 .. 142.5, y 22.5 .. 67.5
        at = self.picture(self.image("red.png", 40, 40, transform=tf(scale=0.5, x=0.5)))
        self.assertTrue(self.red(at(120, 45)) and self.red(at(102, 26)) and self.red(at(138, 64)))
        self.assertTrue(self.blue(at(92, 45)) and self.blue(at(148, 45)) and self.blue(at(120, 16)) and self.blue(at(120, 74)))

    def test_an_upright_video_is_not_spread_over_the_canvas(self):
        at = self.picture({"type": "video", "volume": 1.0,                # fitted: 50.6 x 90 in the middle (x 55 .. 105)
                           "media": {"path": self.tall, "width": 90, "height": 160, "duration_us": S}})
        self.assertTrue(self.red(at(80, 45)) and self.red(at(60, 5)) and self.red(at(100, 85)))
        self.assertTrue(self.blue(at(48, 45)) and self.blue(at(112, 45)), (at(48, 45), at(112, 45)))


if __name__ == "__main__":
    unittest.main()
