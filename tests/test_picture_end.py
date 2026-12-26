"""A video whose sound is longer than its picture (many recordings: a clip is as long as the file): after the last picture the
last one stays - jumped to, played to, dragged to, wherever an export begins - as MLT shows it."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication, QImage  # noqa: E402

from kiasecut import gpu, mltlib, scrub, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402

APP = QGuiApplication.instance() or QGuiApplication([])
S = 1_000_000
W, H = 320, 180


def mlt_works():
    try:
        mltlib.Mlt()
        return True
    except Exception:
        return False


def make(path, fps, pictures, sound, *codec):
    """A video of so many pictures (picture n has the luma 16 + 20 (n % 11): no two near each other alike) and `sound` seconds of sound."""
    subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=black:s=64x36:r={fps}:d={pictures / fps},"
                    f"geq=lum='16+20*mod(N,11)':cb=128:cr=128,scale={W}:{H}:flags=neighbor", "-f", "lavfi", "-i", f"sine=440:d={sound}",
                    *(codec or ("-c:v", "libx264", "-preset", "ultrafast", "-bf", "2", "-c:a", "aac")), "-g", "20", "-pix_fmt", "yuv420p", path],
                   check=True, timeout=60)


def grey(img):
    return img.pixelColor(W // 2, H // 2).red()


def grey_of(n):
    return round(20 * (n % 11) * 255 / 219)


@unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
class PictureEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.dir, ignore_errors=True)
        cls.long = cls.file("long.mp4", 10, 30, 8)             # 3 s of pictures, 8 s of sound
        cls.hair = cls.file("hair.mp4", 30, 90, 3.02)

    @classmethod
    def file(cls, name, *how):
        path = os.path.join(cls.dir, name).replace("\\", "/")
        make(path, *how)
        return path

    def setUp(self):
        patch = mock.patch.object(videoreader, "ENGINE", False)
        patch.start()
        self.addCleanup(patch.stop)
        self.streams, real = [], videoreader.Stream
        patch = mock.patch.object(videoreader, "Stream", side_effect=lambda *a: self.streams.append(real(*a)) or self.streams[-1])
        patch.start().command = real.command
        self.addCleanup(patch.stop)

    def readers(self):
        r = videoreader.Readers()
        self.addCleanup(r.close)
        return r

    def shows(self, img, n, where=""):
        self.assertIsNotNone(img, where)
        self.assertAlmostEqual(grey(img), grey_of(n), delta=2, msg=str(where))

    def test_a_jump_after_the_last_picture(self):
        for path, last, seconds in ((self.long, 29, (2.9, 3.0, 3.1, 4.9, 5.1, 7.9, 8.0, 20.0)), (self.hair, 89, (89 / 30, 3.0, 3.01, 3.02))):
            for s in seconds:
                self.shows(self.readers().get(path, round(s * S), W, H), last, (path, s))

    def test_other_files(self):
        """Where the last picture is found by other ways: no list of the pictures in the file (MPEG-TS), a tag for each stream (Matroska).
        (Inside an MPEG-TS ffmpeg does not start at the place asked for, each version in its own way: only the end is looked at there.)"""
        x264 = ("-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac")
        for name in ("long.ts", "long.mkv", "long.mov"):
            path = self.file(name, 10, 30, 30, *x264)
            for s in (3.0, 6.0, 29.0) if name.endswith(".ts") else (2.8, 3.0, 6.0, 29.0):
                r = self.readers()
                self.shows(r.get(path, round(s * S), W, H), min(29, round(s * 10)), (name, s))
                began = len(self.streams)
                self.shows(r.get(path, round((s + 0.5) * S), W, H), 29, (name, s, "and on"))
                self.assertEqual(len(self.streams), began)

    def test_played_to_the_end_the_stream_stays(self):
        r = self.readers()
        for n in range(80):
            r.next_frame()
            self.shows(r.get(self.long, n * S // 10, W, H), min(n, 29), n)
        self.assertEqual(len(self.streams), 1)

    def test_and_back_again(self):
        r = self.readers()
        for n in (70, 71, 12, 60, 29, 28, 79):
            self.shows(r.get(self.long, n * S // 10, W, H), min(n, 29), n)

    def test_looked_for_once(self):
        r = self.readers()
        r.get(self.long, 6 * S, W, H)
        with mock.patch.object(scrub, "last", side_effect=AssertionError("looked for again")):
            for path_reader in (r, self.readers()):
                for s in (7, 4, 5):
                    self.shows(path_reader.get(self.long, s * S, W, H), 29, s)

    def test_another_file_of_that_name(self):
        path = os.path.join(self.dir, "changing.mp4").replace("\\", "/")
        shutil.copy(self.long, path)
        self.shows(self.readers().get(path, 6 * S, W, H), 29)
        make(path, 10, 70, 8)
        self.shows(self.readers().get(path, 6 * S, W, H), 60)
        self.shows(self.readers().get(path, round(7.5 * S), W, H), 69)

    def test_the_card_is_not_blamed(self):
        """Nothing came because there is nothing there: the file was read by the CPU from then on."""
        r = self.readers()
        started = videoreader.Stream.side_effect
        videoreader.Stream.side_effect = lambda path, us, w, h, fps, hw, *a: started(path, us, w, h, fps, None, *a)
        with mock.patch.object(r, "_card", lambda path, *a: path not in r.no_gpu and "cuda"):
            self.shows(r.get(self.long, 6 * S, W, H), 29)
        self.assertEqual(r.no_gpu, set())

    def test_a_file_that_cannot_be_read_still_says_so(self):
        """Its pictures cannot be decoded: nothing is made up."""
        path = os.path.join(self.dir, "broken.mp4").replace("\\", "/")
        with open(self.long, "rb") as f:
            data = bytearray(f.read())
        at = data.index(b"mdat") + 4
        end = data.find(b"moov", at)
        for i in range(at, (end if end > 0 else len(data)) - 4):
            data[i] = 0
        with open(path, "wb") as f:
            f.write(data)
        self.assertIsNone(self.readers().get(path, 1 * S, W, H))
        self.assertIsNone(self.readers().get(path, 6 * S, W, H))

    def test_dragged_and_kept(self):
        scrub.times(self.long)
        end = time.monotonic() + 30
        while scrub.busy() and time.monotonic() < end:
            time.sleep(0.02)
        r = self.readers()
        r.kept.set_limit(64 << 20)
        self.assertIsNotNone(r.scrub(self.long, 6 * S, W, H))
        img = r.get(self.long, 6 * S, W, H)                          # (at rest)
        r.keep(self.long, 6 * S, W, H, img)
        self.shows(r.kept_at(self.long, 7 * S, W, H), 29)
        img, exact = r.scrub(self.long, 5 * S, W, H)
        self.shows(img, 29)
        self.assertTrue(exact)

    def test_ready_to_play_there(self):
        r = self.readers()
        r.prefetch(self.long, 6 * S, W, H)
        began = len(self.streams)
        for n in range(60, 80):
            self.shows(r.get(self.long, n * S // 10, W, H), 29, n)
        self.assertEqual(len(self.streams), began)

    @unittest.skipUnless(mlt_works(), "no MLT")
    def test_as_mlt_shows_it(self):
        from kiasecut.client import EngineClient
        # (MLT keeps the last picture it decoded, which is some pictures before the file's last one when it did not come through that -
        #  so that is asked for first; and no B-frames: it does not get at the last two pictures of a file that has them)
        x264 = ("-c:v", "libx264", "-preset", "ultrafast", "-bf", "0", "-c:a", "aac")
        long, hair = self.file("long0.mp4", 10, 30, 8, *x264), self.file("hair0.mp4", 30, 90, 3.02, *x264)
        engine = EngineClient(1920, 1080)
        self.addCleanup(engine.close)
        for path, fps, seconds in ((long, 10, (0, 1.2, 2.8, 2.9, 3.0, 4.0, 5.5, 7.9, 9.0)), (hair, 30, (89 / 30, 3.0, 3.02))):
            for s in seconds:
                px, w, h = engine.media_frame(path, round(s * S), fps, W, H)
                want = grey(QImage(px, w, h, w * 4, QImage.Format_RGBA8888).copy())
                self.assertAlmostEqual(grey(self.readers().get(path, round(s * S), W, H)), want, delta=2, msg=(path, s))


if __name__ == "__main__":
    unittest.main()
