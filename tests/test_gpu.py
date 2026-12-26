"""Streaming video reader and GPU switches (skipped without ffmpeg)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication  # noqa: E402

from kiasecut import gpu, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402

APP = QGuiApplication.instance() or QGuiApplication([])
S = 1_000_000


class SizeTests(unittest.TestCase):
    def test_stream_size_halves(self):
        self.assertEqual(videoreader.stream_size(3840, 2160, 960, 540), (960, 540))
        self.assertEqual(videoreader.stream_size(3840, 2160, 961, 540), (1920, 1080))
        self.assertEqual(videoreader.stream_size(3840, 2160, 5000, 3000), (3840, 2160))   # never above the source
        self.assertEqual(videoreader.stream_size(1080, 1920, 300, 500), (540, 960))

    def test_encoder_choice(self):
        was = gpu.enabled
        try:
            gpu.enabled = False
            self.assertIn("libx264", gpu.ffmpeg_video_args({"crf": 20}, (1920, 1080)))
            self.assertIsNone(gpu.mlt_video_opts({"crf": 20}, (1920, 1080)))
            gpu.enabled = True
            if gpu.nvenc():
                self.assertIn("h264_nvenc", gpu.ffmpeg_video_args({"crf": 20}, (1920, 1080)))
                self.assertEqual(gpu.mlt_video_opts({"crf": 20}, (1920, 1080))["cq"], 22)
            self.assertIn("libx264", gpu.ffmpeg_video_args({"crf": 20}, (7680, 4320)))     # past NVENC's limit
        finally:
            gpu.enabled = was


@unittest.skipUnless(find_ffmpeg(), "needs ffmpeg")
class ReaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.path = os.path.join(cls.dir, "count.mp4").replace("\\", "/")
        # every frame a different grey: frame n has video level 16 + 8n, which shows as 8n * 255 / 219
        subprocess.run([find_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                        "color=c=black:s=64x36:r=30:d=1,geq=lum='16+8*N':cb=128:cr=128", "-c:v", "libx264",
                        "-qp", "0", "-pix_fmt", "yuv444p", cls.path], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def level(self, img):
        return img.pixelColor(img.width() // 2, img.height() // 2).red()

    def test_info(self):
        inf = videoreader.info(self.path)
        self.assertEqual((inf["w"], inf["h"], round(inf["fps"])), (64, 36, 30))

    def test_stream_gives_what_ffmpeg_sends_to_the_end(self):
        """Pictures far bigger than a pipe's usual room, byte for byte, and the last one held at the end of the file."""
        w, h = 640, 360
        inf = videoreader.info(self.path)
        want = subprocess.run([find_ffmpeg(), "-v", "error", "-ss", "0", "-i", self.path, "-vf",
                               f"scale={w}:{h}:flags=bicubic:in_color_matrix={inf['matrix']},format=rgba", "-fps_mode", "cfr",
                               "-r", f"{inf['fps']:.6f}", "-f", "rawvideo", "-pix_fmt", "rgba", "-"],
                              capture_output=True, check=True).stdout
        n = len(want) // (w * h * 4)
        s = videoreader.Stream(self.path, 0, w, h, inf["fps"], False, inf["matrix"])
        try:
            for i in range(n):
                self.assertEqual(bytes(s.read_to(i).constBits()), want[i * w * h * 4:(i + 1) * w * h * 4], i)
            self.assertEqual(bytes(s.read_to(n + 5).constBits()), want[-w * h * 4:])
            self.assertEqual(s.index, n - 1)
        finally:
            s.close()

    def test_follows_on_and_jumps(self):
        r = videoreader.Readers()
        try:
            self.assertIsNone(r.get(self.path, 0, 64, 36))           # a first picture: the engine's job
            levels = [self.level(r.get(self.path, n * S / 30, 64, 36)) for n in range(1, 12)]
            self.assertEqual(len(r.streams), 1)
            for n, lv in enumerate(levels, 1):                      # frame n, read in order
                self.assertLessEqual(abs(lv - 8 * n * 255 / 219), 3, (n, levels))
            self.assertLessEqual(abs(self.level(r.get(self.path, 15 * S / 30, 64, 36)) - 120 * 255 / 219), 3)   # skips on
            self.assertEqual(len(r.streams), 1)
            self.assertIsNone(r.get(self.path, 2 * S / 30, 64, 36))  # backwards: a jump
        finally:
            r.close()


class HardwareDecodeTests(unittest.TestCase):
    """Which videos the card's own decoder gets (gpu.decode_on_gpu), and the ffmpeg commands for each kind."""

    INF = {"w": 3840, "h": 2160, "fps": 60.0, "codec": "hevc", "pix": "yuv420p10le", "matrix": "auto", "alpha": False}

    def choose(self, kind, cuda=False):
        from unittest import mock
        return mock.patch.multiple(gpu, hwdecode=lambda: kind, cuda=lambda: cuda)

    def test_only_the_preview_and_only_scaled_down(self):
        with self.choose("vaapi"):
            self.assertEqual(gpu.decode_on_gpu("hevc", self.INF, True), "vaapi")
            self.assertIsNone(gpu.decode_on_gpu("hevc"))                         # an export: the CPU, as before
            self.assertIsNone(gpu.decode_on_gpu("hevc", self.INF, False))        # at the file's size the CPU is quicker
            self.assertIsNone(gpu.decode_on_gpu("hevc", dict(self.INF, pix="yuv422p10le"), True))
            h264 = dict(self.INF, codec="h264", pix="yuv420p")
            self.assertIsNone(gpu.decode_on_gpu("h264", dict(h264, w=1280, h=720), True))
            self.assertEqual(gpu.decode_on_gpu("h264", dict(h264, w=1920, h=1080), True), "vaapi")
            self.assertEqual(gpu.decode_on_gpu("h264", dict(h264, w=1920, h=800), True), "vaapi")     # (a wide 1080p picture)
            self.assertEqual(gpu.decode_on_gpu("h264", dict(h264, w=1080, h=1920), True), "vaapi")
            self.assertIsNone(gpu.decode_on_gpu("prores", dict(self.INF, codec="prores"), True))
        with self.choose(None):
            self.assertIsNone(gpu.decode_on_gpu("hevc", self.INF, True))

    def test_an_nvidia_card_comes_first_and_keeps_its_rule(self):
        with self.choose("vaapi", cuda=True):
            self.assertEqual(gpu.decode_on_gpu("hevc", self.INF, True), "cuda")
            self.assertEqual(gpu.decode_on_gpu("hevc"), "cuda")                  # exports too, as before
            self.assertIsNone(gpu.decode_on_gpu("h264"))

    def test_the_switch_turns_it_off(self):
        was = gpu.enabled
        try:
            gpu.enabled = False
            self.assertIsNone(gpu.hwdecode())
            self.assertIsNone(gpu.decode_on_gpu("hevc", self.INF, True))
        finally:
            gpu.enabled = was

    def test_commands(self):
        def cmd(hw, **kw):
            return videoreader.Stream.command("a.mp4", 2 * S, 960, 540, 30.0, hw, **kw)
        soft = cmd(None)
        self.assertNotIn("-hwaccel", soft)
        self.assertIn(f"scale=960:540:flags=bicubic,scale={videoreader.TO_RGB}:in_color_matrix=auto,format=rgba", soft)
        va = cmd("vaapi")
        self.assertEqual(va[va.index("-threads"):va.index("-probesize")], ["-threads", "1", "-hwaccel", "vaapi", "-hwaccel_output_format", "vaapi"])
        self.assertEqual(va[va.index("-vf") + 1],
                         f"scale_vaapi=w=960:h=540:format=nv12,hwdownload,format=nv12,scale={videoreader.TO_RGB}:in_color_matrix=auto,format=rgba")
        self.assertEqual(va[va.index("-ss"):], soft[soft.index("-ss"):soft.index("-vf") + 1] + va[va.index("-vf") + 1:])
        self.assertEqual(va[va.index("-vf") + 2:], soft[soft.index("-vf") + 2:])            # the same frames and times
        d3d = cmd("d3d11va")
        self.assertIn("d3d11", d3d)
        self.assertTrue(d3d[d3d.index("-vf") + 1].startswith("scale_d3d11=width=960:height=540:format=nv12,hwdownload,"))
        qsv = cmd("qsv", codec="hevc")
        self.assertEqual(qsv[qsv.index("-c:v") + 1], "hevc_qsv")
        self.assertTrue(qsv[qsv.index("-vf") + 1].startswith("scale_qsv=w=960:h=540:format=nv12,hwdownload,"))
        cuda = cmd("cuda")
        self.assertEqual(cuda, cmd(True))
        self.assertTrue(cuda[cuda.index("-vf") + 1].startswith("scale_cuda=w=960:h=540:format=nv12,hwdownload,"))

    def test_describe_names_the_decoder(self):
        from unittest import mock
        was = gpu.enabled
        gpu.enabled = True
        try:
            with mock.patch.multiple(gpu, hwdecode=lambda: "vaapi", cuda=lambda: False, nvenc=lambda codec="h264": False):
                self.assertIn("VA-API", gpu.describe())
            with mock.patch.multiple(gpu, hwdecode=lambda: None, cuda=lambda: False, nvenc=lambda codec="h264": False):
                self.assertNotIn("VA-API", gpu.describe())
        finally:
            gpu.enabled = was


@unittest.skipUnless(find_ffmpeg(), "needs ffmpeg")
class HardwareReaderTests(unittest.TestCase):
    """The preview's readers with the card's decoder: the same frames as the CPU's, and the CPU when the card fails."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.path = os.path.join(cls.dir, "count1080.mp4").replace("\\", "/")
        # frame n is the grey 16 + 8n (as ReaderTests' file), 1080 lines, one key frame: a jump decodes from the start
        subprocess.run([find_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                        "color=c=black:s=64x36:r=30:d=0.8,geq=lum='16+8*N':cb=128:cr=128,scale=1920:1080:flags=neighbor", "-c:v", "libx264",
                        "-preset", "ultrafast", "-g", "300", "-pix_fmt", "yuv420p", cls.path], check=True)
        cls.engine = videoreader.ENGINE
        videoreader.ENGINE = False                   # (a jump starts a stream)

    @classmethod
    def tearDownClass(cls):
        videoreader.ENGINE = cls.engine
        shutil.rmtree(cls.dir, ignore_errors=True)

    def level(self, img):
        return img.pixelColor(img.width() // 2, img.height() // 2).red()

    def check(self, r, hw):
        for n in (0, 1, 2, 9, 17, 5):                # from the start, on, a jump ahead, a jump back
            img = r.get(self.path, round(n * S / 30), 960, 540)
            self.assertEqual((img.width(), img.height()), (960, 540))
            self.assertLessEqual(abs(self.level(img) - 8 * n * 255 / 219), 3, n)
            self.assertEqual(r.streams[-1].hw, hw)

    def test_an_export_reads_on_the_cpu(self):
        r = videoreader.Readers()
        try:
            self.check(r, "cuda" if gpu.decode_on_gpu("h264") else None)
        finally:
            r.close()

    def test_the_preview_reads_the_same_frames_with_the_card(self):
        kind = gpu.decode_on_gpu("h264", videoreader.info(self.path), True)
        if not kind:
            self.skipTest("no hardware decoder here")
        r = videoreader.Readers(preview=True)
        try:
            self.check(r, kind)
            img = r.get(self.path, 0, 1920, 1080)    # at the file's own size: the CPU
            self.assertIsNone(r.streams[-1].hw)
            self.assertLessEqual(self.level(img), 3)
        finally:
            r.close()

    def test_a_card_that_fails_leaves_the_file_to_the_cpu(self):
        from unittest import mock
        broken = dict(gpu.HW_KINDS, broken=(["-hwaccel", "no-such-decoder", "-hwaccel_output_format", "vaapi"], "scale_vaapi=w={w}:h={h}"))
        r = videoreader.Readers(preview=True)
        try:
            with mock.patch.object(gpu, "HW_KINDS", broken), mock.patch.object(gpu, "decode_on_gpu", lambda *a: "broken"):
                img = r.get(self.path, round(3 * S / 30), 960, 540)
            self.assertLessEqual(abs(self.level(img) - 24 * 255 / 219), 3)
            self.assertIn(self.path, r.no_gpu)
            self.assertIsNone(r.streams[-1].hw)
        finally:
            r.close()


class RenderCardTests(unittest.TestCase):
    """The preview draws on the stronger card: Qt's contexts are on the one the screen is on (a laptop's Intel one built
    in), a context of its own may get the NVIDIA one - then its frames are read back instead of shared."""

    def test_rank(self):
        from kiasecut.glrender import gpu_rank
        self.assertEqual([gpu_rank(n) for n in ("llvmpipe (LLVM 17.0.6, 256 bits)", "Mesa Intel(R) UHD Graphics (ADL-S GT1)",
                                                "AMD Radeon RX 7600 (radeonsi, navi33)", "NVIDIA RTX A3000 12GB Laptop GPU/PCIe/SSE2")],
                         [0, 1, 2, 3])

    def test_shared_only_when_no_stronger_card(self):
        from unittest import mock
        from kiasecut import glrender

        class Fake:
            def __init__(self, video_frame=None, cache_limit=600, shared=False, card="Mesa Intel(R) UHD Graphics"):
                self.shared = shared
                self.gl = mock.Mock()
                self.gl.ctx.info = {"GL_RENDERER": card if shared else "other"}
        with mock.patch.object(glrender, "GLRenderer", Fake):
            for alone, shared in (("NVIDIA RTX A3000 12GB Laptop GPU", False), ("Mesa Intel(R) UHD Graphics", True), (None, True),
                                  ("llvmpipe (LLVM 17)", True)):
                with mock.patch.object(glrender, "alone_card", return_value=alone):
                    self.assertEqual(glrender.make(shared=True).shared, shared, alone)


if __name__ == "__main__":
    unittest.main()
