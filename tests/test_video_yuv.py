"""Video pictures sent as they are decoded (NV12 / P010, videoreader.YuvImage) and made RGB by the GL renderer's shader:
the same picture as ffmpeg's RGBA of the frame (skipped without ffmpeg; the GL tests without OpenGL)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage  # noqa: E402

from kiasecut import fx, glrender, gpu, mltlib, render, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402

APP = QGuiApplication.instance() or QGuiApplication([])
S = 1_000_000
try:
    fx.make_context()
    HAVE_GL = True
except Exception:
    HAVE_GL = False


def pixels(img):
    return np.frombuffer(bytes(img.constBits()), np.uint8).reshape(img.height(), img.width(), 4).astype(np.int16)


class FormatTests(unittest.TestCase):
    INF = {"w": 1920, "h": 1080, "fps": 30.0, "codec": "h264", "pix": "yuv420p", "matrix": "auto", "space": "bt709", "full": False,
           "alpha": False}

    def test_which_files_are_sent_as_yuv(self):
        f = videoreader.yuv_format
        self.assertEqual(f(self.INF), {"matrix": "bt709", "full": False})
        self.assertEqual(f(dict(self.INF, pix="yuv420p10le", space="bt2020nc")), {"matrix": "bt2020", "full": False})
        self.assertEqual(f(dict(self.INF, pix="yuvj420p", space="smpte170m", full=True)), {"matrix": "bt601", "full": True})
        self.assertEqual(f(dict(self.INF, matrix="bt601", space="")), {"matrix": "bt601", "full": False})   # untagged, small
        self.assertIsNone(f(dict(self.INF, pix="yuv444p")))                 # (would lose colour detail)
        self.assertIsNone(f(dict(self.INF, pix="yuv422p10le")))
        self.assertIsNone(f(dict(self.INF, alpha=True)))
        self.assertIsNone(f(dict(self.INF, space="ycgco")))                 # a matrix the shader does not know

    def test_the_matrix(self):
        def rgb(yuv, *fmt):
            m, off = videoreader.yuv_to_rgb(*fmt)
            return (np.array(yuv) + np.array(off)) @ np.array(m).reshape(3, 3).T
        for matrix in ("bt601", "bt709", "bt2020"):
            np.testing.assert_allclose(rgb((235 / 255, 128 / 255, 128 / 255), matrix, False), (1, 1, 1), atol=1e-6)
            np.testing.assert_allclose(rgb((16 / 255, 128 / 255, 128 / 255), matrix, False), (0, 0, 0), atol=1e-6)
            np.testing.assert_allclose(rgb((0, 128 / 255, 128 / 255), matrix, True), (0, 0, 0), atol=1e-6)
            np.testing.assert_allclose(rgb((1, 128 / 255, 128 / 255), matrix, True), (1, 1, 1), atol=1e-6)
        # BT.709 red: Y 63, Cb 102, Cr 240
        np.testing.assert_allclose(rgb((63 / 255, 102 / 255, 240 / 255), "bt709", False), (1, 0, 0), atol=0.01)

    def test_commands(self):
        def vf(hw, yuv, **kw):
            c = videoreader.Stream.command("a.mp4", 0, 960, 540, 30.0, hw, yuv=yuv, **kw)
            return c[c.index("-vf") + 1], c[-2:]
        tv, pc = {"matrix": "bt709", "full": False}, {"matrix": "bt601", "full": True}
        self.assertEqual(vf(None, tv), ("scale=960:540:flags=bicubic:in_range=tv:out_range=tv,format=nv12", ["nv12", "-"]))
        self.assertEqual(vf(None, pc), ("scale=960:540:flags=bicubic:in_range=pc:out_range=pc,format=nv12", ["nv12", "-"]))
        self.assertEqual(vf("vaapi", tv), ("scale_vaapi=w=960:h=540:format=nv12,hwdownload,format=nv12", ["nv12", "-"]))
        self.assertEqual(vf("cuda", tv), ("scale_cuda=w=960:h=540:format=nv12,hwdownload,format=nv12", ["nv12", "-"]))
        self.assertEqual(vf(None, None)[1], ["rgba", "-"])                  # without it: RGBA, as before
        self.assertEqual(videoreader.YuvImage.size(960, 540), 960 * 540 * 3 // 2)


@unittest.skipUnless(find_ffmpeg(), "needs ffmpeg")
class PictureTests(unittest.TestCase):
    """The same frame read as YUV and as RGBA: at an 8-bit file's own size the two are the same but for a value that falls half way (1 of
    255; a whole-range file's within 3, ffmpeg makes its RGBA in coarser steps); a 10-bit file is made 8-bit first or last."""

    FILES = {      # name -> (ffmpeg's arguments after the source, size)
        "bt709": (["-c:v", "libx264", "-pix_fmt", "yuv420p", "-colorspace", "bt709"], (640, 360)),
        "full601": (["-c:v", "libx264", "-pix_fmt", "yuvj420p", "-color_range", "pc"], (320, 240)),
        "ten": (["-c:v", "libx265", "-x265-params", "log-level=none", "-pix_fmt", "yuv420p10le"], (640, 360)),
        "444": (["-c:v", "libx264", "-pix_fmt", "yuv444p"], (320, 240)),
    }

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.paths = {}
        for name, (args, (w, h)) in cls.FILES.items():
            path = os.path.join(cls.dir, name + ".mp4").replace("\\", "/")
            r = subprocess.run([find_ffmpeg(), "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate=30,noise=alls=6:allf=t",
                                "-t", "0.5", *args, path], capture_output=True)
            if r.returncode == 0:
                cls.paths[name] = path
        cls.engine, cls.gpu_on = videoreader.ENGINE, gpu.enabled
        videoreader.ENGINE = False                   # (a jump starts a stream)
        gpu.enabled = False                          # (the CPU's pictures: the card's scaler is not the subject)
        cls.gl = glrender.GLRenderer().gl if HAVE_GL else None

    @classmethod
    def tearDownClass(cls):
        videoreader.ENGINE, gpu.enabled = cls.engine, cls.gpu_on
        shutil.rmtree(cls.dir, ignore_errors=True)

    def both(self, name, at=5):
        """(the frame as the YUV readers give it, its RGBA picture as an array) at the file's own size."""
        if name not in self.paths:
            self.skipTest("ffmpeg cannot make this file here")
        w, h = self.FILES[name][1]
        a, b = videoreader.Readers(preview=True), videoreader.Readers(preview=True)
        a.yuv = True
        try:
            return a.get(self.paths[name], round(at * S / 30), w, h), pixels(b.get(self.paths[name], round(at * S / 30), w, h))
        finally:
            a.close()
            b.close()

    def drawn(self, pic):
        """The RGBA pixels the GL renderer makes of a YuvImage."""
        gl = self.gl
        with gl.ctx:
            gl.new_frame()
            tex, straight = gl.frame_texture(pic)
            self.assertTrue(straight)
            lay = gl.moving_yuv[(pic.w, pic.h, "yuv")][0][2]
            self.assertIs(lay.tex, tex)
            return np.frombuffer(lay.fbo.read(components=4), np.uint8).reshape(pic.h, pic.w, 4).astype(np.int16)

    def close(self, got, want, mean=1.0, most=3):
        d = np.abs(got[..., :3] - want[..., :3])
        self.assertLessEqual(d.mean(), mean)
        self.assertLessEqual(d.max(), most)
        self.assertTrue((got[..., 3] == 255).all())

    def test_readers_give_yuv_only_when_asked_and_only_for_420(self):
        pic, _rgba = self.both("bt709")
        self.assertIsInstance(pic, videoreader.YuvImage)
        self.assertEqual((pic.width(), pic.height(), pic.matrix, pic.full, pic.isNull()), (640, 360, "bt709", False, False))
        self.assertEqual(len(pic.data), 640 * 360 * 3 // 2)
        pic, _rgba = self.both("444")
        self.assertIsInstance(pic, QImage)
        r = videoreader.Readers()                    # an export's
        try:
            self.assertIsInstance(r.get(self.paths["bt709"], 0, 640, 360), QImage)
        finally:
            r.close()

    def test_a_stream_of_the_other_kind_is_not_taken_on(self):
        r = videoreader.Readers(preview=True)
        try:
            self.assertIsInstance(r.get(self.paths["bt709"], 0, 640, 360), QImage)
            r.yuv = True
            self.assertIsInstance(r.get(self.paths["bt709"], S // 30, 640, 360), videoreader.YuvImage)
            self.assertEqual(len(r.streams), 2)
        finally:
            r.close()

    def test_little_probing_gives_the_same_pictures(self):
        """ffmpeg looks at less of an H.264 file before it goes to the place asked for: every picture is as before, wherever it starts."""
        path = os.path.join(self.dir, "big.mp4").replace("\\", "/")
        subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=2,noise=alls=30:allf=t",
                        "-c:v", "libx264", "-preset", "ultrafast", "-bf", "3", "-g", "30", "-crf", "4", path], check=True, timeout=60)
        inf, frame = videoreader.info(path), videoreader.YuvImage.size(1280, 720)
        yuv = videoreader.yuv_format(inf) or {"matrix": "bt709", "full": False}
        for us in (0, S // 2, 3 * S // 2):
            cmd = videoreader.Stream.command(path, us, 1280, 720, inf["fps"], None, inf["matrix"], None, inf["codec"], yuv)
            at = cmd.index("-probesize")
            self.assertLess(at, cmd.index("-i"))
            got = [subprocess.run([*c[:-1], "-frames:v", "10", "-"], capture_output=True, timeout=60).stdout for c in (cmd, cmd[:at] + cmd[at + 2:])]
            with self.subTest(us=us):
                self.assertEqual(len(got[0]), 10 * frame)
                self.assertTrue(got[0] == got[1])

    def test_which_files_are_probed_little(self):
        little = lambda path, codec="h264": bool(videoreader.little_probing(path, codec))
        self.assertTrue(all(map(little, ("a.mp4", "b.MOV", "c.mkv", "d.m4v" + videoreader.upright.AS_STORED))))
        self.assertFalse(any(map(little, ("a.ts", "b.avi", "c.mpg", "d"))))        # (what is in them is found out by looking)
        self.assertFalse(little("a.mp4", "hevc"))

    def test_as_a_qimage(self):
        for name in ("bt709", "full601"):
            with self.subTest(name):
                pic, rgba = self.both(name)
                self.close(pixels(pic.toImage()), rgba)

    def test_the_painter_gets_a_qimage(self):
        pic, rgba = self.both("bt709")
        r = render.Renderer(lambda path, us, w, h: pic)
        got = r.video_image("x", 0, 640, 360)
        self.assertIsInstance(got, QImage)
        self.close(pixels(got), rgba)
        self.assertIsNone(render.Renderer(lambda *a: None).video_image("x", 0, 2, 2))
        self.assertIsNone(render.Renderer().video_image("x", 0, 2, 2))

    @unittest.skipUnless(HAVE_GL, "needs OpenGL 3.3")
    def test_the_shader_makes_ffmpegs_colours(self):
        for name in ("bt709", "full601"):
            with self.subTest(name):
                pic, rgba = self.both(name)
                self.close(self.drawn(pic), rgba, *((0.02, 1) if name == "bt709" else (1.0, 3)))
        pic, rgba = self.both("ten")                 # 10 bits: made 8-bit where it is decoded
        self.assertEqual(len(pic.data), 640 * 360 * 3 // 2)
        self.close(self.drawn(pic), rgba, mean=3.0, most=255)

    @unittest.skipUnless(HAVE_GL and mltlib.ENABLED, "needs OpenGL 3.3 and MLT")
    def test_played_and_jumped_to_look_the_same(self):
        """The picture of a jump is MLT's: the shader's, and ffmpeg's RGBA of a file the shader cannot take, are that to the value."""
        from kiasecut.client import EngineClient
        engine = EngineClient(1920, 1080)
        try:
            for name in ("bt709", "444"):
                with self.subTest(name):
                    pic, rgba = self.both(name)
                    w, h = self.FILES[name][1]
                    px, ew, eh = engine.media_frame(self.paths[name], round(5 * S / 30), 30.0, w, h)
                    self.assertEqual((ew, eh), (w, h))
                    want = np.frombuffer(px, np.uint8).reshape(h, w, 4).astype(np.int16)
                    self.close(rgba, want, mean=0.02, most=1)
                    if isinstance(pic, videoreader.YuvImage):
                        self.close(self.drawn(pic), want, mean=0.02, most=1)
        finally:
            engine.close()

    @unittest.skipUnless(HAVE_GL, "needs OpenGL 3.3")
    def test_two_pictures_of_a_frame_and_what_is_drawn_into_stays(self):
        pic, rgba = self.both("bt709")
        other, rgba2 = self.both("bt709", at=9)
        gl = self.gl
        with gl.ctx:
            gl.new_frame()
            lay = gl.layer(64, 64)
            lay.fbo.use()
            gl.ctx.viewport = (0, 0, 64, 64)
            a, _s = gl.frame_texture(pic)
            b, _s = gl.frame_texture(other)
            self.assertIsNot(a, b)
            self.assertIs(gl.ctx.fbo, lay.fbo)
            self.assertEqual(tuple(gl.ctx.viewport), (0, 0, 64, 64))
            first = gl.moving_yuv[(640, 360, "yuv")][0][2]
            second = gl.moving_yuv[(640, 360, "yuv")][1][2]
            got = [np.frombuffer(x.fbo.read(components=4), np.uint8).reshape(360, 640, 4).astype(np.int16) for x in (first, second)]
            gl.new_frame()
            self.assertIs(gl.frame_texture(other)[0], a)                 # the textures are used again in the next frame
        self.close(got[0], rgba)
        self.close(got[1], rgba2)

    @unittest.skipUnless(HAVE_GL, "needs OpenGL 3.3")
    def test_a_clip_drawn_from_yuv_looks_as_from_rgba(self):
        from kiasecut import project
        w, h = self.FILES["bt709"][1]
        clip = {"id": "c1", "type": "video", "name": "v", "start_us": 0, "duration_us": S // 2, "source_start_us": 0,
                "media": {"path": self.paths["bt709"], "width": w, "height": h, "duration_us": S // 2}, "volume": 0.0,
                "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
        p = project.new(w, h, 30.0)
        p["tracks"][:] = [{"id": "t1", "kind": "video", "name": "v", "clips": [clip]}]
        p["duration_us"] = S // 2
        path = os.path.join(self.dir, "p.kiasecut.json")
        project.save(p, path)
        view = project.load(path)
        shots = []
        for yuv in (True, False):
            readers = videoreader.Readers(preview=True)
            readers.yuv = yuv
            r = glrender.GLRenderer(lambda path, us, pw, ph, readers=readers: readers.get(path, us, pw, ph))
            try:
                shots.append(pixels(r.render(view, 5, w, h)))
                self.assertEqual(r.errors, [])
                self.assertEqual(bool(readers.streams[0].yuv), yuv)
            finally:
                readers.close()
        self.assertGreater(shots[1][..., :3].std(), 20)                    # (a picture, not an empty frame)
        self.close(shots[0], shots[1])


if __name__ == "__main__":
    unittest.main()
