"""Preview proxies (proxies.py): a long-GOP video gets a small short-GOP copy for the preview's jumps; exports read the file itself."""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402

from kiasecut import framecount, proxies, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402


@unittest.skipUnless(find_ffmpeg(), "needs ffmpeg")
class ProxyTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.src = os.path.join(self.dir, "long.mp4")
        subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25:duration=12",
                        "-c:v", "libx264", "-g", "100", "-pix_fmt", "yuv420p", self.src], check=True)       # a key frame every 4 s
        videoreader._info.clear()
        proxies._wanted.clear()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def wait(self):
        end = time.time() + 60
        while proxies.busy() and time.time() < end:
            time.sleep(0.1)

    def test_made_in_the_background_and_used_for_a_small_picture(self):
        readers = videoreader.Readers(os.path.join(self.dir, "proxy"))
        readers.get(self.src, 1_000_000, 640, 360)                      # asks for it
        self.wait()
        img = readers.get(self.src, 7_000_000, 640, 360)
        self.assertEqual((img.width(), img.height()), (960, 540))      # (the proxy's own size)
        made = os.listdir(os.path.join(self.dir, "proxy"))
        self.assertEqual(len(made), 1)
        self.assertTrue(made[0].endswith(".mp4"))
        self.assertTrue(any(s.path.endswith(made[0]) for s in readers.streams))
        gap = proxies.key_frame_gap(os.path.join(self.dir, "proxy", made[0]))
        self.assertLessEqual(gap, 0.5)

    def test_a_picture_bigger_than_the_proxy_reads_the_file(self):
        readers = videoreader.Readers(os.path.join(self.dir, "proxy"))
        readers.get(self.src, 1_000_000, 640, 360)
        self.wait()
        readers.get(self.src, 8_000_000, 1280, 720)
        self.assertTrue(all(s.path == self.src for s in readers.streams if s.w == 1280))

    def test_exports_read_without_proxies(self):
        readers = videoreader.Readers()
        readers.get(self.src, 1_000_000, 640, 360)
        self.assertEqual(proxies._queue, [])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "proxy")))

    def test_short_gop_files_and_the_switch(self):
        short = os.path.join(self.dir, "short.mp4")
        subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25:duration=4",
                        "-c:v", "libx264", "-g", "10", "-pix_fmt", "yuv420p", short], check=True)
        self.assertFalse(proxies.worth(videoreader.info(short), short))
        self.assertTrue(proxies.worth(videoreader.info(self.src), self.src))
        proxies.enabled = False
        try:
            self.assertIsNone(proxies.request(os.path.join(self.dir, "proxy"), self.src, videoreader.info(self.src)))
            self.assertFalse(proxies.busy())
        finally:
            proxies.enabled = True

    def test_turned_and_mirrored_files_get_one(self):
        """The right way up, each of its pictures the file's own (test_same_frame.py: every frame of them)."""
        for name, how in (("turned", ["-display_rotation:v:0", "90"]), ("mirrored", ["-display_hflip:v:0"])):
            path, folder = os.path.join(self.dir, name + ".mp4"), os.path.join(self.dir, "proxy " + name)
            subprocess.run([find_ffmpeg(), "-v", "error", "-y", *how, "-i", self.src, "-c", "copy", path], check=True)
            inf = videoreader.info(path)
            w, h = proxies._size(inf)[1]
            small, itself = videoreader.Readers(folder), videoreader.Readers()
            self.addCleanup(small.close)
            self.addCleanup(itself.close)
            itself.lean = True                           # (from a stream, at a jump too)
            small.get(path, 1_000_000, w, h)
            self.wait()
            with self.subTest(name):
                self.assertEqual(len(os.listdir(folder)), 1)
                for us in (0, 1_300_000, 7_000_000, 11_900_000):
                    got = small.get(path, us, w, h)
                    self.assertEqual((got.width(), got.height()), (w, h))
                    self.assertTrue(small.through_proxy(path, w, h, us)[1])
                    want = itself.get(path, us, w, h).scaled(w, h, mode=Qt.SmoothTransformation)
                    self.assertLess(np.abs(pixels(got) - pixels(want)).mean(), 6, us)

    def test_what_ffprobe_says_of_key_frames(self):
        """With a comma after the time (6.1, for a frame that has more to it) and without."""
        for said, gap in (("0.000000,\n4.000000\n8.000000\n", 4.0), ("0.000000,\n4.566667,\n", 4.566667), ("0.000000\r\n2.000000\r\n", 2.0),
                          ("0.000000,\nN/A,\n", None), ("", None)):
            with self.subTest(said), mock.patch.object(proxies.subprocess, "run", return_value=mock.Mock(stdout=said)):
                self.assertEqual(proxies.key_frame_gap("x.mp4"), gap)


def pixels(img):
    return np.frombuffer(bytes(img.constBits()), np.uint8).reshape(img.height(), img.width(), 4)[..., :3].astype(np.int16)


class OrderTests(unittest.TestCase):
    """Which part of a file is made next, and the commands of the ways a part is made."""

    INF = {"w": 3840, "h": 2160, "fps": 25.0, "codec": "hevc", "pix": "yuv420p10le", "matrix": "auto", "alpha": False}

    def job(self, count=8):
        j = proxies.Job("/x/a.mp4", "/p/video-k.mp4", self.INF, 540, (960, 540))
        j.count = count
        return j

    def made_in_order(self, j):
        order = []
        while (n := j.next()) is not None:
            order.append(n)
            j.done[n] = "cpu/libx264"
        return order

    def tearDown(self):
        proxies._used.clear()

    def test_near_the_playhead_then_what_the_timeline_uses_then_the_rest(self):
        j = self.job()
        self.assertEqual(self.made_in_order(j), list(range(8)))
        j = self.job()
        j.near = 5
        proxies._used["/x/a.mp4"] = [(0, 5_000_000)]                     # parts 0 and 1
        self.assertEqual(self.made_in_order(j), [5, 6, 4, 7, 0, 1, 2, 3])
        j = self.job()
        j.near = 2
        first = j.next()
        j.done[first] = "cpu/libx264"
        j.near = 6                                                       # the playhead moved: from there on
        self.assertEqual((first, j.next()), (2, 6))
        self.assertTrue(j.elsewhere(3))                                  # (an ffmpeg writing part 3 is stopped for it)
        self.assertFalse(j.elsewhere(5))                                 # (6 comes next anyway)
        self.assertFalse(j.elsewhere(6))
        j.near = None
        proxies._used["/x/a.mp4"] = [(24_000_000, 27_000_000)]           # part 6
        self.assertTrue(j.elsewhere(3))
        proxies._used.clear()
        self.assertFalse(j.elsewhere(3))

    def test_parts_are_whole_frames(self):
        self.assertEqual(proxies.Job("/x/a.mp4", "/p/video-k.mp4", dict(self.INF, fps=24.0), 540, (960, 540)).frames, 100)   # whole GOPs
        j = proxies.Job("/x/a.mp4", "/p/video-k.mp4", dict(self.INF, fps=30000 / 1001), 540, (960, 540))
        self.assertEqual(j.frames, 120)
        self.assertEqual(j.at(round(j.start(3) * 1e6)), 3)
        self.assertEqual(j.at(round(j.start(3) * 1e6) - 20_000), 2)
        self.assertEqual(j.part(3), "/p/video-k-3.mp4")

    def test_commands(self):
        cmd = proxies.command("a.mp4", "o.mp4", 25.0, 540, "auto")
        self.assertIn("libx264", cmd)
        self.assertNotIn("-ss", cmd)
        self.assertEqual(cmd[cmd.index("-g") + 1], "10")
        self.assertEqual(cmd[cmd.index("-bf") + 1], "0")
        part = proxies.command("a.mp4", "o.mp4", 25.0, 540, "auto", start=8.0, frames=100)
        self.assertEqual(part[part.index("-ss") + 1], "7.999998")
        self.assertTrue(part[part.index("-vf") + 1].startswith(framecount.counted(25.0, 200) + ",setpts=N,"))        # (frame 200, whatever comes before it)
        self.assertLess(part.index("-ss"), part.index("-i"))
        self.assertEqual(part[part.index("-frames:v") + 1], "100")
        parts = proxies.command("a.mp4", "o-%d.seg", 25.0, 540, "auto", 8.0, 200, parts=(100, 2, "o.list"))
        self.assertEqual(parts[parts.index("-f") + 1], "segment")
        self.assertEqual(parts[parts.index("-segment_time") + 1], "4.000000")
        self.assertEqual(parts[parts.index("-segment_start_number") + 1], "2")
        self.assertEqual(parts[parts.index("-force_key_frames") + 1], "expr:eq(mod(n,100),0)")
        self.assertEqual(parts[-1], "o-%d.seg")
        card = proxies.command("a.mp4", "o.mp4", 25.0, 540, "bt601", 8.0, 100, ("vaapi", "h264_vaapi"), (960, 540))
        vf = card[card.index("-vf") + 1]
        self.assertEqual(vf, framecount.counted(25.0, 200) + ",setpts=N,setparams=colorspace=smpte170m,scale_vaapi=w=960:h=540:format=nv12:out_color_matrix=bt709:out_range=tv")
        self.assertNotIn("-colorspace", card)                            # (would put a CPU filter in the card's pictures' way)
        self.assertIn("-bsf:v", card)
        self.assertIn("h264_vaapi", card)
        mixed = proxies.command("a.mp4", "o.mp4", 25.0, 540, "auto", 8.0, 100, ("d3d11va", "h264_amf"), (960, 540))
        vf = mixed[mixed.index("-vf") + 1]
        self.assertTrue(vf.startswith(framecount.counted(25.0, 200) + ",setpts=N,scale_d3d11=width=960:height=540:format=nv12,hwdownload,format=nv12,scale=in_color_matrix=auto"))
        self.assertTrue(vf.endswith("format=nv12"))
        self.assertIn("-colorspace", mixed)
        for enc in proxies.ENCODERS:
            c = proxies.command("a.mp4", "o.mp4", 25.0, 540, "auto", way=(None, enc))
            self.assertEqual(c[c.index("-c:v") + 1], enc)
            self.assertEqual((c[c.index("-g") + 1], c[c.index("-bf") + 1]), ("10", "0"))

    def test_ways(self):
        from unittest import mock
        from kiasecut import gpu
        with mock.patch.object(proxies, "encoder", lambda: "h264_vaapi"), mock.patch.object(gpu, "hwdecode", lambda: "vaapi"), \
                mock.patch.object(gpu, "cuda", lambda: False), mock.patch.object(gpu, "enabled", True):
            self.assertEqual(proxies.recipes(self.INF), [("vaapi", "h264_vaapi"), (None, "h264_vaapi"), (None, "libx264")])
            self.assertEqual(proxies.recipes(dict(self.INF, pix="yuv444p")), [(None, "h264_vaapi"), (None, "libx264")])
        with mock.patch.object(proxies, "encoder", lambda: "libx264"), mock.patch.object(gpu, "hwdecode", lambda: None), \
                mock.patch.object(gpu, "cuda", lambda: False):
            self.assertEqual(proxies.recipes(self.INF), [(None, "libx264")])
        with mock.patch.object(gpu, "enabled", False):
            self.assertEqual(proxies.encoder(), "libx264")


@unittest.skipUnless(find_ffmpeg(), "needs ffmpeg")
class PartTests(unittest.TestCase):
    """A proxy made in parts: read part by part while it is made, the same frames as the file's, then one file."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.src = os.path.join(cls.dir, "long.mp4")
        subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25:duration=11",
                        "-c:v", "libx264", "-g", "100", "-pix_fmt", "yuv420p", cls.src], check=True)       # 3 parts: 100, 100, 75 frames

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        self.proxy = tempfile.mkdtemp(dir=self.dir)
        videoreader._info.clear()
        proxies._wanted.clear()
        proxies._used.clear()
        proxies._active[0] = 0.0
        self.engine = videoreader.ENGINE
        videoreader.ENGINE = False

    def tearDown(self):
        videoreader.ENGINE = self.engine
        self.wait()

    def wait(self):
        end = time.time() + 90
        while proxies.busy() and time.time() < end:
            time.sleep(0.05)

    def source_frame(self, n):
        """Frame n of the file at the proxy's size, as ffmpeg reads it."""
        import numpy as np
        raw = subprocess.run([find_ffmpeg(), "-v", "error", "-ss", f"{(n - 0.1) / 25:.6f}", "-i", self.src, "-frames:v", "1", "-vf",
                              "scale=960:540:flags=bicubic,format=rgba", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint8).reshape(540, 960, 4)[..., :3].astype(np.int16)

    def test_parts_are_read_as_they_are_made_and_show_the_files_frames(self):
        import numpy as np
        from unittest import mock
        with mock.patch.object(proxies, "_join", lambda job: False):       # (left in parts, as while it is being made)
            readers = videoreader.Readers(self.proxy)
            try:
                self.assertIsNotNone(readers.get(self.src, 0, 640, 360))    # asks for it; the file itself for now
                self.wait()
                self.assertEqual(sorted(n for n in os.listdir(self.proxy) if n.endswith(".mp4")),
                                 sorted(os.path.basename(proxies._wanted[self.src].part(n)) for n in range(3)))
                for n in (100, 99, 0, 199, 200, 274, 137):                  # the first and last frames of the parts, and inside one
                    img = readers.get(self.src, round(n * 1e6 / 25), 640, 360)
                    self.assertEqual((img.width(), img.height()), (960, 540), n)
                    used = next(s.path for s in readers.streams if s.image is img)
                    self.assertTrue(used.endswith(f"-{n // 100}.mp4"), (n, used))
                    got = pixels(img)
                    same = np.abs(got - self.source_frame(n)).mean()
                    other = np.abs(got - self.source_frame(n + (1 if n < 274 else -1))).mean()
                    self.assertLess(same, 12, n)                            # (a small, strongly compressed copy)
                    self.assertLess(same * 1.2, other, n)                   # this frame, not the one beside it
            finally:
                readers.close()

    def test_playing_over_the_end_of_a_part_goes_on_in_the_next(self):
        from unittest import mock
        with mock.patch.object(proxies, "_join", lambda job: False):
            readers = videoreader.Readers(self.proxy)
            try:
                readers.get(self.src, 0, 640, 360)
                self.wait()
                first = readers.get(self.src, round(80 * 1e6 / 25), 640, 360)
                self.assertTrue(readers.streams[-1].path.endswith("-0.mp4"))
                for n in range(81, 96):
                    readers.get(self.src, round(n * 1e6 / 25), 640, 360)
                ahead = [s for s in readers.streams if s.path.endswith("-1.mp4")]
                self.assertEqual(len(ahead), 1)                            # started before it is needed
                self.assertEqual(ahead[0].index, -1)
                for n in range(96, 110):
                    img = readers.get(self.src, round(n * 1e6 / 25), 640, 360)
                self.assertEqual(len([s for s in readers.streams if s.path.endswith("-1.mp4")]), 1)
                self.assertIs(ahead[0].image, img)
                self.assertEqual(ahead[0].index, 9)
                self.assertIsNot(first, img)
            finally:
                readers.close()

    def test_put_together_into_the_one_file_an_older_run_would_have_made(self):
        readers = videoreader.Readers(self.proxy)
        try:
            readers.get(self.src, 9_000_000, 640, 360)                     # (the playhead is in the last part: made first)
            self.wait()
            made = os.listdir(self.proxy)
            self.assertEqual(made, [os.path.basename(proxies.proxy_path(self.proxy, self.src))])
            whole = os.path.join(self.proxy, made[0])
            r = subprocess.run([proxies._ffprobe(), "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                                "stream=nb_read_frames,width,height", "-of", "csv=p=0", whole], capture_output=True, text=True)
            self.assertEqual(r.stdout.strip(), "960,540,275")
            self.assertLessEqual(proxies.key_frame_gap(whole), 0.5)
            img = readers.get(self.src, round(137 * 1e6 / 25), 640, 360)
            self.assertEqual(readers.streams[-1].path, whole)
            import numpy as np
            got = pixels(img)
            self.assertLess(np.abs(got - self.source_frame(137)).mean() * 1.2, np.abs(got - self.source_frame(138)).mean())
        finally:
            readers.close()
        proxies._wanted.clear()                                             # another session: the file is there, nothing is made
        again = videoreader.Readers(self.proxy)
        try:
            again.get(self.src, 1_000_000, 640, 360)
            self.assertEqual(again.streams[-1].path, whole)
            self.assertFalse(proxies._queue)
        finally:
            again.close()

    def test_nothing_is_encoded_while_the_preview_plays(self):
        stop = threading.Event()

        def playing():
            while not stop.is_set():
                proxies.activity()
                time.sleep(0.02)

        th = threading.Thread(target=playing)
        th.start()
        try:
            readers = videoreader.Readers(self.proxy)
            readers.get(self.src, 0, 640, 360)
            readers.close()
            time.sleep(1.5)
            self.assertEqual([n for n in os.listdir(self.proxy) if n.endswith((".mp4", ".part"))], [])
            self.assertTrue(proxies.busy())
        finally:
            stop.set()
            th.join()
        self.wait()
        self.assertEqual(len([n for n in os.listdir(self.proxy) if n.endswith(".mp4")]), 1)

    def test_the_ffmpeg_at_work_is_stopped_and_goes_on(self):
        import sys
        proxies.activity()
        t = time.time()
        th = threading.Thread(target=lambda: [proxies.activity() or time.sleep(0.02) for _ in range(40)])     # 0.8 s of playing
        th.start()
        ok = proxies._run([sys.executable, "-c", "import time; time.sleep(0.3)"])
        took = time.time() - t
        th.join()
        self.assertTrue(ok)
        if sys.platform != "win32" or took > 1.0:        # (stopped for the 0.8 s and the second after it, then its own 0.3 s)
            self.assertGreater(took, 1.6)
        self.assertIsNone(proxies._child[0])

    def test_a_way_that_fails_gives_way_to_the_next(self):
        from unittest import mock
        from kiasecut import gpu
        broken = dict(gpu.HW_KINDS, broken=(["-hwaccel", "no-such-decoder", "-hwaccel_output_format", "vaapi"], "scale_vaapi=w={w}:h={h}"))
        with mock.patch.object(gpu, "HW_KINDS", broken), \
                mock.patch.object(proxies, "recipes", lambda inf: [("broken", "libx264"), (None, "libx264")]):
            readers = videoreader.Readers(self.proxy)
            readers.get(self.src, 0, 640, 360)
            readers.close()
            self.wait()
        self.assertEqual(os.listdir(self.proxy), [os.path.basename(proxies.proxy_path(self.proxy, self.src))])
        self.assertEqual(set(proxies._wanted[self.src].done.values()), {"cpu/libx264"})

    def test_what_the_timeline_uses_is_told(self):
        from kiasecut.ui import player
        view = {"tracks": [{"clips": [
            {"type": "video", "media": {"path": "/a.mp4"}, "start_us": 0, "duration_us": 2_000_000, "source_start_us": 5_000_000},
            {"type": "text", "duration_us": 1_000_000},
            {"type": "video", "media": {"path": "/a.mp4"}, "start_us": 2_000_000, "duration_us": 1_000_000, "source_start_us": 0}]}]}
        got = player.video_ranges(view)
        self.assertEqual(list(got), ["/a.mp4"])
        self.assertEqual(got["/a.mp4"][0], (5_000_000, 7_000_000))
        self.assertEqual(got["/a.mp4"][1], (0, 1_000_000))
        proxies.used(got)
        self.assertEqual(proxies._used, got)




if __name__ == "__main__":
    unittest.main()


class LengthAndHoldTests(unittest.TestCase):
    @unittest.skipUnless(find_ffmpeg(), "needs ffmpeg")
    def test_a_sound_longer_than_the_pictures_does_not_count(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        path = os.path.join(d, "short.mp4")
        subprocess.run([find_ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=64x36:r=30:d=1", "-f", "lavfi",
                        "-i", "sine=d=3", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", path],
                       check=True)
        self.assertAlmostEqual(proxies.duration(path), 1.0, delta=0.1)     # (the pictures': 1 s, not the sound's 3)

    def test_nothing_is_encoded_while_a_video_is_exported(self):
        self.addCleanup(proxies.hold, False)
        was = proxies._active[0]
        self.addCleanup(lambda: proxies._active.__setitem__(0, was))
        proxies._active[0] = 0.0
        self.assertTrue(proxies._resting())
        proxies.hold(True)
        proxies._active[0] = 0.0
        self.assertFalse(proxies._resting())
        proxies.hold(False)
        proxies._active[0] = 0.0
        self.assertTrue(proxies._resting())
