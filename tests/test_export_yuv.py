"""An export takes the videos' pictures as they are decoded (4:2:0, videoreader.YuvImage) where the renderer draws them: every frame
is the one it was when ffmpeg made RGBA of them, no colour is off, and only as many streams are open as the frame needs
(skipped without ffmpeg or OpenGL)."""
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage  # noqa: E402

from kiasecut import fx, glrender, gpu, project, renderexport, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402

APP = QGuiApplication.instance() or QGuiApplication([])
S, FPS, W, H = 1_000_000, 30, 640, 360
try:
    fx.make_context()
    HAVE_GL = True
except Exception:
    HAVE_GL = False
MARKED = "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv"      # (as output options ffmpeg converts once more: 1 darker)
LOSSLESS = {"crf": 0, "preset": "ultrafast"}


def planes(path, frames=None):
    """[(Y, UV)] of the file's frames, as they are in it."""
    raw = subprocess.run([find_ffmpeg(), "-v", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "nv12", "-"], capture_output=True, timeout=60).stdout
    a = np.frombuffer(raw, np.uint8).reshape(-1, W * H * 3 // 2).astype(np.int16)
    return [(f[:W * H].reshape(H, W), f[W * H:].reshape(H // 2, W // 2, 2)) for f in a]


@unittest.skipUnless(find_ffmpeg() and HAVE_GL, "needs ffmpeg and OpenGL 3.3")
class ExportCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.dir, ignore_errors=True)
        for target, name, value in ((videoreader, "ENGINE", False), (renderexport.mltlib, "ENABLED", False), (gpu, "nvenc_for", lambda *a, **k: False)):
            p = mock.patch.object(target, name, value)
            p.start()
            cls.addClassCleanup(p.stop)
        cls.colour = cls.video("colour.mp4", ["-f", "lavfi", "-i", f"testsrc2=size={W}x{H}:rate={FPS}:duration=3"], "gblur=sigma=1,scale=out_color_matrix=bt709:out_range=tv,")
        cls.other = cls.video("other.mp4", ["-f", "lavfi", "-i", f"mandelbrot=size={W}x{H}:rate={FPS}", "-t", "3"], "scale=out_color_matrix=bt709:out_range=tv,")

    @classmethod
    def video(cls, name, source, filters="", stdin=None):
        path = os.path.join(cls.dir, name).replace("\\", "/")
        subprocess.run([find_ffmpeg(), "-v", "error", "-y", *source, "-vf", f"{filters}format=yuv420p,{MARKED}", "-c:v", "libx264", "-crf", "8",
                        "-preset", "ultrafast", "-g", "15", path], input=stdin, check=True, timeout=60)
        return path

    def clip(self, i, path, start, frames, source=0, **more):
        return {"id": f"c{i}", "type": "video", "name": f"c{i}", "start_us": round(start * S / FPS), "duration_us": round(frames * S / FPS),
                "source_start_us": round(source * S / FPS), "volume": 0.0,
                "media": {"path": path, "width": W, "height": H, "duration_us": 3 * S},
                "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}, **more}

    def project(self, *tracks):
        p = project.new(W, H, float(FPS))
        p["tracks"][:] = [{"id": f"t{i}", "kind": "video", "name": f"t{i}", "clips": list(clips)} for i, clips in enumerate(tracks)]
        project.refresh_duration(p)
        return project.link(p)

    def export(self, proj, frames, name="out.mp4", yuv=True, spec=None):
        """(the file, what the readers handed over); yuv False: as it was, RGBA made by ffmpeg."""
        out, kinds, real = os.path.join(self.dir, name).replace("\\", "/"), set(), videoreader.Readers.get

        def get(readers, *a):
            img = real(readers, *a)
            kinds.add(type(img))
            return img
        with mock.patch.object(videoreader.Readers, "get", get), mock.patch.object(glrender, "draws_yuv", glrender.draws_yuv if yuv else lambda r: False):
            done = renderexport.export(proj, out, (W, H), FPS, 0, frames - 1, LOSSLESS, spec=dict({"audio": False}, **(spec or {})))
        self.assertFalse(done.get("errors"), done)
        return out, kinds


class SamePicturesTests(ExportCase):
    """Each export both ways, frame by frame: ffmpeg's RGBA and the shader's are 1 apart at most (a value that falls half way), and the
    average, of the difference and of the colour, does not move. A layer made smaller is sharpened on the way, which takes that 1 further in
    a few places: there it is 2 pixels in 1000 that may be more than 2 apart."""

    def same(self, a, b, layers=False, off=0.03):
        """a, b: arrays of one frame; layers: some are made smaller; off: how much brighter or more coloured one may be."""
        d = a.astype(np.float32) - b
        if layers:
            self.assertLessEqual(float((np.abs(d) > 2).mean()), 0.002)
            self.assertLessEqual(float(np.abs(d).max()), 12)
        else:
            self.assertLessEqual(float(np.abs(d).max()), 1)
        self.assertLessEqual(float(np.abs(d).mean()), 0.1 if layers else 0.02)
        for channel in range(d.shape[-1]):
            self.assertLessEqual(abs(float(d[..., channel].mean())), off, f"channel {channel}")

    def compare(self, proj, frames, layers=False):
        (new, kinds), (old, before) = self.export(proj, frames, "new.mp4"), self.export(proj, frames, "old.mp4", yuv=False)
        self.assertEqual((kinds, before), ({videoreader.YuvImage}, {QImage}))
        a, b = planes(new), planes(old)
        self.assertEqual((len(a), len(b)), (frames, frames))
        for i, ((y, c), (y2, c2)) in enumerate(zip(a, b)):
            with self.subTest(frame=i):
                self.same(y[..., None], y2[..., None], layers)
                self.same(c, c2, layers)
        self.assertGreater(a[frames // 2][0].std(), 20)                    # (pictures, not empty frames)

    def test_nothing_but_cuts(self):
        self.compare(self.project([self.clip(0, self.colour, 0, 12, 5), self.clip(1, self.other, 12, 12, 40), self.clip(2, self.colour, 24, 12, 50)]), 36)

    def test_effects_and_layers(self):
        small = dict(transform={"x": 0.2, "y": -0.1, "scale": 0.5, "rotation": 20.0, "opacity": 0.8})
        fx_clip = self.clip(0, self.colour, 0, 24, 5, effects=[{"id": "e1", "filter": "builtin:blur", "params": {}, "enabled": True}])
        self.compare(self.project([fx_clip], [self.clip(1, self.other, 4, 20, 3, **small)]), 24, layers=True)

    def test_transparent(self):
        """A transparent PNG sequence: the alpha to the very value, the colours by as much as is seen of them (a file holds them divided
        by the alpha, and what is 1 apart at a hardly visible edge is many apart there)."""
        proj = self.project([self.clip(0, self.colour, 0, 10, 5, transform={"x": 0.1, "y": 0.0, "scale": 0.6, "rotation": 15.0, "opacity": 0.7})])
        shots = []
        for name, yuv in (("new", True), ("old", False)):
            out, kinds = self.export(proj, 10, name + ".png", yuv, {"format": "png_seq", "alpha": True})
            files = sorted(glob.glob(os.path.join(renderexport.sequence_dir(out), "*.png")))
            self.assertEqual((len(files), kinds), (10, {videoreader.YuvImage if yuv else QImage}))
            shots.append([np.frombuffer(bytes(q.constBits()), np.uint8).reshape(H, W, 4).astype(np.int16)
                          for q in (QImage(f).convertToFormat(QImage.Format_RGBA8888) for f in files)])
        for i, (a, b) in enumerate(zip(*shots)):
            with self.subTest(frame=i):
                np.testing.assert_array_equal(a[..., 3], b[..., 3])
                self.assertTrue(0 < (a[..., 3] > 0).mean() < 0.9)
                seen = a[..., 3:] / 255
                self.same(a[..., :3] * seen, b[..., :3] * seen, layers=True)

    def test_a_picture_sequence(self):
        proj = self.project([self.clip(0, self.colour, 0, 8, 5), self.clip(1, self.other, 8, 8, 20)])
        shots = []
        for name, yuv in (("snew", True), ("sold", False)):
            out, _kinds = self.export(proj, 16, name + ".png", yuv, {"format": "png_seq"})
            files = sorted(glob.glob(os.path.join(renderexport.sequence_dir(out), "*.png")))
            self.assertEqual(len(files), 16)
            shots.append([np.frombuffer(bytes(q.constBits()), np.uint8).reshape(H, W, 4)[..., :3].astype(np.int16)
                          for q in (QImage(f).convertToFormat(QImage.Format_RGBA8888) for f in files)])
        for i, (a, b) in enumerate(zip(*shots)):
            with self.subTest(frame=i):
                self.same(a, b)


class GreyTests(ExportCase):
    def test_known_greys_come_out_as_they_went_in(self):
        """Every brightness from 16 to 235, to the value: RGB cut to a whole value instead of rounded made 4 in 10 of them 1 darker."""
        want = 16 + (np.arange(W) // 2) % 220
        frame = np.tile(want.astype(np.uint8), (H, 1)).tobytes() + bytes([128]) * (W * H // 2)
        path = os.path.join(self.dir, "greys.mp4").replace("\\", "/")
        subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                        "-vf", MARKED, "-c:v", "libx264", "-crf", "0", "-preset", "ultrafast", path], input=frame * 12, check=True, timeout=60)
        np.testing.assert_array_equal(planes(path)[5][0][H // 2], want)      # (the clip itself is right)
        for yuv in (True, False):
            with self.subTest(yuv=yuv):
                out, _kinds = self.export(self.project([self.clip(0, path, 0, 10)]), 10, yuv=yuv)
                for y, c in planes(out):
                    np.testing.assert_array_equal(y[H // 2], want)
                    self.assertTrue((c == 128).all())


class StreamTests(ExportCase):
    def streams(self, proj, frames):
        """(the open streams after each frame, how many were started)."""
        counts, started, last, real_next, real_init = [], [], [], videoreader.Readers.next_frame, videoreader.Stream.__init__

        def next_frame(readers):
            if last:
                counts.append(len(readers.streams))
            last[:] = [readers]
            real_next(readers)

        def init(stream, *a, **k):
            started.append(a[0])
            real_init(stream, *a, **k)
        with mock.patch.object(videoreader.Readers, "next_frame", next_frame), mock.patch.object(videoreader.Stream, "__init__", init):
            self.export(proj, frames)
        return counts, len(started)

    def test_as_many_as_there_are_layers(self):
        """Nine videos on top of each other: nine streams, each started once (six was the most: each frame started all of them again)."""
        n = 9
        tr = lambda i: {"x": (i % 3 - 1) * 0.3, "y": (i // 3 - 1) * 0.3, "scale": 0.3, "rotation": 0.0, "opacity": 1.0}
        tracks = [[self.clip(i, self.colour if i % 2 else self.other, 0, 8, 6 * i, transform=tr(i))] for i in range(n)]
        self.assertGreater(n, videoreader.MAX_STREAMS)
        counts, started = self.streams(self.project(*tracks), 8)
        self.assertEqual((set(counts), started), ({n}, n))

    def test_those_no_longer_read_are_closed(self):
        """Cut after cut: the clip that is over keeps its stream for a moment only."""
        clips = [self.clip(i, self.colour if i % 2 else self.other, 20 * i, 20, (i * 37) % 60) for i in range(5)]
        counts, started = self.streams(self.project(clips), 100)
        self.assertEqual((max(counts), started), (2, 5))
        self.assertEqual(counts[19 + videoreader.IDLE_FRAMES + 1], 1)

    def test_taking_turns_starts_nothing_again(self):
        """Three videos shown in turn, 2 frames each, all running on: each keeps its stream."""
        files = (self.colour, self.other, self.video("third.mp4", ["-f", "lavfi", "-i", f"testsrc=size={W}x{H}:rate={FPS}:duration=3"]))
        clips = [self.clip(i, files[i % 3], 2 * i, 2, 2 * i) for i in range(12)]
        self.assertEqual(self.streams(self.project(clips), 24)[1], 3)


if __name__ == "__main__":
    unittest.main()
