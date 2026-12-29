"""A graphics card whose encoder does not take the job (out of memory, too many at once, a driver that changed) does not end an export: the CPU's
encoder makes it, through the renderer as through MLT, and the report names the one that did. The card is played by arguments ffmpeg cannot
open an encoder with, or by an ffmpeg that is ended half way. (Skipped without ffmpeg.)"""
import contextlib
import io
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

import tests  # noqa: E402,F401
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import test_unread_window as window  # noqa: E402
from kiasecut import formats, gpu, project, renderexport, unread  # noqa: E402
from kiasecut.build import find_ffmpeg, find_ffprobe  # noqa: E402
from kiasecut.ui import window_export  # noqa: E402

APP = QGuiApplication.instance() or QApplication([])
OPTS, REAL = {"crf": 20, "preset": "ultrafast"}, gpu.ffmpeg_video_args
REFUSED = ["-c:v", "libx264", "-x264-params", "level=nonsense:bitrate=-5", "-profile:v", "no such profile", "-pix_fmt", "yuv420p"]


def refusing(opts, size, card=True):
    return REFUSED if card else REAL(opts, size, False)


def coded(path):
    return subprocess.run([find_ffprobe(), "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=codec_name,nb_read_packets",
                           "-of", "csv=p=0", path], capture_output=True, text=True, timeout=60).stdout.strip()


class InTurn(unittest.TestCase):
    """gpu.card_first by itself."""

    def run_(self, card, fails, again=lambda exc: True, check=lambda: None, made=lambda: True):
        asked = []

        def encode(on_card):
            asked.append(on_card)
            if on_card in fails:
                raise RuntimeError(f"no: {on_card}")
            return "file"
        with contextlib.redirect_stderr(io.StringIO()) as said:
            try:
                got = gpu.card_first(card, encode, again, check, made)
            except RuntimeError as exc:
                got = str(exc)
        return got, asked, said.getvalue()

    def test_which_one_does_it(self):
        self.assertEqual(self.run_(False, ()), (("file", False), [False], ""))
        self.assertEqual(self.run_(True, ()), (("file", True), [True], ""))
        got, asked, said = self.run_(True, (True,))
        self.assertEqual((got, asked), (("file", False), [True, False]))
        self.assertIn("no: True", said)                      # (why the card's was given up is not lost)
        self.assertEqual(self.run_(True, (True, False))[:2], ("no: False", [True, False]))
        self.assertEqual(self.run_(True, (), made=lambda: False)[:2], (("file", False), [True, False]))

    def test_what_is_no_reason_to_try_the_other(self):
        self.assertEqual(self.run_(True, (True,), again=lambda exc: False)[:2], ("no: True", [True]))
        asked = []

        def cancelled():
            asked.append(1)
            if len(asked) > 1:
                raise RuntimeError("已取消")
        self.assertEqual(self.run_(True, (True,), check=cancelled)[:2], ("已取消", [True]))


@unittest.skipUnless(find_ffmpeg(), "needs ffmpeg")
class RendererTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.out = os.path.join(self.dir, "o.mp4")
        self.patch(gpu, "nvenc_for", lambda size, codec="h264": True)

    def patch(self, owner, name, new):
        p = mock.patch.object(owner, name, new)
        p.start()
        self.addCleanup(p.stop)

    def export(self, **more):
        p = project.new(64, 36, 25.0)
        p["tracks"][:] = [{"id": "t", "kind": "video", "name": "", "clips": [{"id": "a", "type": "text", "start_us": 0, "duration_us": 1_000_000, "text": {"text": "a"}}]}]
        project.refresh_duration(p)
        stages = []
        with contextlib.redirect_stderr(io.StringIO()):
            r = renderexport.export(project.link(p), self.out, (64, 36), 25.0, 0, 24, OPTS, cache_dir=self.dir, on_stage=stages.append, **more)
        return r, stages

    def test_refused_at_once(self):
        self.patch(gpu, "ffmpeg_video_args", refusing)
        r, stages = self.export()
        self.assertEqual((r["encoder"], coded(self.out)), ("x264 (CPU)", "h264,25"))
        self.assertIn("顯示卡編碼失敗，改用 x264 (CPU) 重新編碼", stages)

    def test_ended_half_way(self):
        """All the pictures are drawn again from the first one on."""
        made, real, drawn = [], subprocess.Popen, []

        def popen(cmd, **kw):
            proc = real(cmd, **kw)
            if "rawvideo" in cmd:                      # (the encoder: other programs are started too, to find OpenGL)
                made.append(proc)
            return proc

        def picture(i, _img):
            drawn.append(i)
            if len(drawn) == 10:
                made[-1].kill()
        self.patch(gpu, "ffmpeg_video_args", lambda opts, size, card=True: REAL(opts, size, False))
        with mock.patch.object(renderexport.subprocess, "Popen", popen):
            r, _stages = self.export(on_picture=picture)
        self.assertEqual((r["encoder"], coded(self.out)), ("x264 (CPU)", "h264,25"))
        self.assertEqual(drawn[-25:], list(range(25)))
        self.assertGreater(len(drawn), 25)

    def test_ended_without_a_word(self):
        """It took every picture, and then ended with nothing said: made again as well."""
        real, made = subprocess.Popen, []

        def popen(cmd, **kw):
            if "rawvideo" not in cmd:
                return real(cmd, **kw)
            made.append(cmd)
            return real([sys.executable, "-c", "import os, sys; sys.stdin.buffer.read(); os._exit(3)"] if len(made) == 1 else cmd, **kw)
        self.patch(gpu, "ffmpeg_video_args", lambda opts, size, card=True: REAL(opts, size, False))
        with mock.patch.object(renderexport.subprocess, "Popen", popen):
            r, _stages = self.export()
        self.assertEqual((r["encoder"], coded(self.out)), ("x264 (CPU)", "h264,25"))

    def test_a_full_disk(self):
        """... is as full for the CPU's encoder: it is not tried, and the disk is what is told of."""
        tried, says = [], renderexport.NotEncoded("ffmpeg：av_interleaved_write_frame(): No space left on device")
        self.patch(renderexport, "_pictures", lambda *a: tried.append(a[-1]) or (_ for _ in ()).throw(says))
        with self.assertRaisesRegex(RuntimeError, "No space left"):
            self.export()
        self.assertEqual(tried, [True])
        says, free = renderexport.NotEncoded("ffmpeg：Conversion failed!"), mock.Mock(free=1000)          # (it does not always say why)
        with mock.patch.object(renderexport.shutil, "disk_usage", return_value=free), self.assertRaises(renderexport.NotEncoded):
            self.export()
        self.assertEqual(tried, [True, True])

    def test_an_empty_file(self):
        """ffmpeg ended well with the card's encoder and left nothing."""
        real, tried = renderexport._pictures, []

        def pictures(*args):
            tried.append(args[-1])
            r = real(*args[:-1], False)
            if args[-1]:
                open(self.out, "wb").close()
            return r
        self.patch(renderexport, "_pictures", pictures)
        r, _stages = self.export()
        self.assertEqual((tried, r["encoder"], coded(self.out)), ([True, False], "x264 (CPU)", "h264,25"))

    def test_the_card_that_works_is_named(self):
        self.patch(gpu, "ffmpeg_video_args", lambda opts, size, card=True: REAL(opts, size, False))
        self.assertEqual(self.export()[0]["encoder"], "NVENC (GPU)")

    def test_both_fail(self):
        self.patch(gpu, "ffmpeg_video_args", lambda opts, size, card=True: REFUSED)
        with self.assertRaisesRegex(RuntimeError, "ffmpeg"):
            self.export()

    def test_cancelled(self):
        """取消 is no reason to begin again."""
        tried = []
        self.patch(gpu, "ffmpeg_video_args", lambda opts, size, card=True: tried.append(card) or REAL(opts, size, False))
        with self.assertRaisesRegex(RuntimeError, "已取消"):
            self.export(cancelled=lambda: bool(tried))
        self.assertEqual(tried, [True])

    @unittest.skipUnless("libx265" in (formats.encoders() or ()), "this ffmpeg has no x265")
    def test_hevc(self):
        real = formats._video_args
        self.patch(formats, "_video_args", lambda fmt, opts, size, alpha, card=True: REFUSED if card else real(fmt, opts, size, alpha, False))
        self.assertEqual((self.export(spec={"format": "mp4_h265"})[0]["encoder"], coded(self.out)), ("x265 (CPU)", "hevc,25"))

    def test_hevc_where_only_the_card_has_it(self):
        self.patch(formats, "encoders", lambda: {"hevc_nvenc"})
        tried = []
        self.patch(formats, "_video_args", lambda fmt, opts, size, alpha, card=True: tried.append(card) or REFUSED)
        with self.assertRaises(renderexport.NotEncoded):
            self.export(spec={"format": "mp4_h265"})
        self.assertEqual(tried, [True])                      # (what is said is why the card's failed, not that there is no x265)


@unittest.skipUnless(find_ffmpeg() and window.mlt_works(), "no ffmpeg or MLT")
class WindowTests(window.Question):
    """The window's 匯出完成 names the encoder that made the file."""

    def told_of(self, own):
        self.patch(renderexport, "needs_renderer", lambda p, frames=None: False)
        self.patch(renderexport, "beyond_mlt", lambda p: own)
        with contextlib.redirect_stderr(io.StringIO()):
            self.export(window.project_of(window.track("主要", window.clip("a", self.good))), lambda box: None)
        (kind, title, text), = self.told
        self.assertEqual((kind, title), ("information", "匯出完成"), text)
        return text

    def test_through_the_renderer(self):
        self.patch(gpu, "nvenc_for", lambda size, codec="h264": True)
        self.patch(gpu, "ffmpeg_video_args", refusing)
        self.assertIn("x264 (CPU)", self.told_of(True))

    def test_through_mlt(self):
        self.patch(gpu, "mlt_video_opts", lambda opts, size: {"vcodec": "h264_nvenc"})
        real, tried = window_export.EngineClient.export, []

        def export(eng, *args, **opts):                       # ("out" is the last frame there, too)
            tried.append(opts.get("vcodec"))
            if tried[-1]:
                raise RuntimeError("engine exited")
            return real(eng, *args, **opts)
        self.patch(window_export.EngineClient, "export", export)
        self.assertIn("x264 (CPU)", self.told_of(False))
        self.assertEqual(tried, ["h264_nvenc", None])

    def test_through_mlt_a_file_nobody_can_read(self):
        """x264 would not read it either."""
        self.patch(gpu, "mlt_video_opts", lambda opts, size: {"vcodec": "h264_nvenc"})
        self.patch(window_export.EngineClient, "export", mock.Mock(side_effect=unread.Unread([self.bad])))
        self.patch(window_export.UnreadFiles, "run", lambda q, snapshot, export, *more: export([]))
        self.export(window.project_of(window.track("主要", window.clip("a", self.good))), lambda box: None)
        self.assertEqual((window_export.EngineClient.export.call_count, self.told[0][:2]), (1, ("critical", "匯出失敗")))


for _name in [n for n in dir(window.Question) if n.startswith("test_")]:          # (they are test_unread_window.py's)
    setattr(WindowTests, _name, None)

if __name__ == "__main__":
    unittest.main()
