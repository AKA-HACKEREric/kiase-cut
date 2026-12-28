"""Dragging over a long-GOP video (scrub.py, videoreader.Readers.scrub): key frame times, the key frame shown in place of a
frame, the pictures kept (skipped without ffmpeg)."""
import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication, QImage  # noqa: E402

from kiasecut import gpu, proxies, scrub, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402

APP = QGuiApplication.instance() or QGuiApplication([])
S = 1_000_000


class KeptTests(unittest.TestCase):
    def pic(self, w=10, h=10):
        img = QImage(w, h, QImage.Format_RGBA8888)
        img.fill(0)
        return img

    def test_least_recently_used_goes_first(self):
        k = scrub.Kept(3 * 400)
        a, b, c, d = (self.pic() for _ in range(4))
        for n, img in enumerate((a, b, c)):
            k.put("g", n * 10, img)
        self.assertEqual(k.bytes, 1200)
        self.assertIs(k.get("g", 0), a)              # (used: b is now the oldest)
        k.put("g", 30, d)
        self.assertIsNone(k.get("g", 10))
        self.assertIs(k.get("g", 0), a)
        self.assertEqual(k.frames["g"], [0, 20, 30])
        self.assertEqual(k.bytes, 1200)

    def test_nearest_since_a_key_frame(self):
        k = scrub.Kept(10_000)
        a, b = self.pic(), self.pic()
        k.put("g", 100, a)
        k.put("g", 130, b)
        self.assertEqual(k.nearest("g", 100, 150), (130, b))
        self.assertEqual(k.nearest("g", 100, 129), (100, a))
        self.assertIsNone(k.nearest("g", 101, 129))  # (before the key frame: another GOP's picture)
        self.assertIsNone(k.nearest("g", 0, 99))
        self.assertIsNone(k.nearest("other", 0, 500))

    def test_limits(self):
        k = scrub.Kept(0)
        k.put("g", 1, self.pic())                    # nothing is kept without a limit (an export's readers)
        self.assertEqual((k.bytes, len(k.pictures)), (0, 0))
        k.set_limit(1000)
        k.put("g", 1, self.pic())
        k.put("g", 2, self.pic())
        k.put("g", 1, self.pic())                    # (again: counted once)
        self.assertEqual(k.bytes, 800)
        k.set_limit(400)
        self.assertEqual((k.bytes, list(k.frames["g"])), (400, [1]))
        k.clear()
        self.assertEqual((k.bytes, k.frames), (0, {}))
        y = videoreader.YuvImage(4, 4, "bt709", False)
        self.assertEqual(scrub.Kept.size_of(y), 24)


@unittest.skipUnless(find_ffmpeg(), "needs ffmpeg")
class ScrubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.path = os.path.join(cls.dir, "count.mp4").replace("\\", "/")
        # frame n is the grey 16 + 2n; 90 frames at 30 fps, a key frame every 30 (frames 0, 30, 60)
        subprocess.run([find_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                        "color=c=black:s=64x36:r=30:d=3,geq=lum='16+2*N':cb=128:cr=128,scale=640:360:flags=neighbor", "-c:v", "libx264",
                        "-preset", "ultrafast", "-g", "30", "-keyint_min", "30", "-sc_threshold", "0", "-bf", "0", "-pix_fmt", "yuv420p",
                        cls.path], check=True)
        cls.engine, cls.gpu_on = videoreader.ENGINE, gpu.enabled
        gpu.enabled = False

    @classmethod
    def tearDownClass(cls):
        videoreader.ENGINE, gpu.enabled = cls.engine, cls.gpu_on
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        scrub._times.clear()
        scrub._varies.clear()
        scrub._pending.clear()
        videoreader.ENGINE = True

    def keys(self, folder=None):
        end = time.time() + 30
        while scrub.times(self.path, folder) is None and time.time() < end:
            time.sleep(0.02)
        return scrub.times(self.path, folder)

    def frame_of(self, img):
        """Which frame a picture is, from its grey."""
        if isinstance(img, videoreader.YuvImage):
            img = img.toImage()
        return round((img.pixelColor(img.width() // 2, img.height() // 2).red() * 219 / 255) / 2)

    def readers(self, yuv=False):
        r = videoreader.Readers(preview=True)
        r.kept.set_limit(64 << 20)
        r.yuv = yuv
        self.addCleanup(r.close)
        return r

    def test_key_frame_times_are_read_in_the_background_and_kept_on_disk(self):
        folder = os.path.join(self.dir, "keys")
        self.assertIsNone(scrub.before(self.path, 1_500_000, folder))      # not known yet: asked for
        self.assertEqual(self.keys(folder), [0, 1_000_000, 2_000_000])
        self.assertEqual(scrub.before(self.path, 1_500_000), 1_000_000)
        self.assertEqual(scrub.before(self.path, 1_000_000), 1_000_000)
        self.assertEqual(scrub.before(self.path, 999_999), 0)
        self.assertEqual(scrub.before(self.path, 9_000_000), 2_000_000)
        kept = [n for n in os.listdir(folder) if n.startswith("keys-")]
        self.assertEqual(kept, [f"keys-{proxies.key(self.path)}.json"])
        scrub._times.clear()                         # another run: read from the folder, not from the file
        with mock.patch.object(scrub, "read", side_effect=AssertionError("read again")):
            self.assertEqual(self.keys(folder), [0, 1_000_000, 2_000_000])

    def test_whether_the_rate_varies_is_kept_with_them(self):
        """Read once for both, also where only the times were kept before; a file that cannot be read may vary."""
        folder = os.path.join(self.dir, "rates")
        kept, rate = os.path.join(folder, f"keys-{proxies.key(self.path)}.json"), videoreader.info(self.path)["fps"]

        def asked(path=self.path):
            end = time.time() + 30
            while scrub.varies(path, rate, folder) is None and time.time() < end:
                time.sleep(0.02)
            return scrub.varies(path, rate, folder)

        self.keys(folder)
        with open(kept, encoding="utf-8") as f:
            self.assertEqual(json.load(f), [0, 1_000_000, 2_000_000])
        self.assertIs(asked(), False)
        with open(kept, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"keys": [0, 1_000_000, 2_000_000], "varies": False})
        scrub._times.clear()                         # another run
        scrub._varies.clear()
        with mock.patch.object(scrub, "read", side_effect=AssertionError("read again")):
            self.assertIs(asked(), False)
            self.assertEqual(self.keys(folder), [0, 1_000_000, 2_000_000])
        self.assertIs(asked(os.path.join(self.dir, "not there.mkv")), True)

    def asked_of(self, path, folder):
        """What is known of the file, asked about its key frames and its rate, once it has been read."""
        for ask in (lambda: scrub.times(path, folder), lambda: scrub.varies(path, 25.0, folder)):
            ask()
            end = time.time() + 30
            while scrub.busy() and time.time() < end:
                time.sleep(0.02)
        return scrub.times(path, folder), scrub.varies(path, 25.0, folder)

    def long_file(self):
        """An MKV of a constant rate whose list of packets is long enough to come in pieces."""
        path = os.path.join(self.dir, "long.mkv")
        if not os.path.exists(path):
            subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=64x36:rate=25:duration=400", "-c:v", "libx264", "-preset", "ultrafast",
                            "-g", "50", "-pix_fmt", "yuv420p", path], check=True, timeout=60)
        return path

    def test_an_ffprobe_that_is_ended_half_way(self):
        """What it said until then is not taken for the whole file (its unit of time comes last: the times were a thousand times too long), and
        not kept: the next run of the program reads the file."""
        path, folder, said = self.long_file(), os.path.join(self.dir, "half"), []

        def ended(cmd, **_kw):
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            said.append(p.stdout.read(60_000).decode())
            p.kill()
            p.communicate()
            return subprocess.CompletedProcess(cmd, p.returncode, said[-1], "")

        with mock.patch.object(scrub, "subprocess", mock.Mock(run=ended, SubprocessError=subprocess.SubprocessError)):
            self.assertEqual(self.asked_of(path, folder), (None, True))
        self.assertTrue(said and all(s.count("packet,") > 1000 and "stream," not in s for s in said))
        self.assertFalse(os.path.isdir(folder) and os.listdir(folder))
        scrub._times.clear()                         # another run
        scrub._varies.clear()
        self.assertEqual(self.asked_of(path, folder), (list(range(0, 400_000_000, 2_000_000)), False))

    @unittest.skipUnless(sys.platform.startswith("linux"), "on Windows an ffprobe goes with the program, not before it")
    def test_the_program_is_left_while_a_file_is_read(self):
        """The same as it happens: leaving the program ends the ffprobe that reads (waitend), before the thread that waits for it."""
        from kiasecut.ui import waitend
        with open(self.long_file(), "rb") as f:
            data = f.read()
        path, folder, got, sent, go = os.path.join(self.dir, "slow.mkv"), os.path.join(self.dir, "left"), [], threading.Event(), threading.Event()
        os.mkfifo(path)

        def slowly():
            with contextlib.suppress(BrokenPipeError), open(path, "wb") as f:
                f.write(data[:len(data) * 3 // 4])
                f.flush()
                sent.set()
                go.wait(30)

        def run(*a, **kw):
            got.append(subprocess.run(*a, **kw))
            return got[-1]

        writer = threading.Thread(target=slowly, daemon=True)
        writer.start()
        self.addCleanup(go.set)
        with mock.patch.object(scrub, "subprocess", mock.Mock(run=run, SubprocessError=subprocess.SubprocessError)):
            scrub.varies(path, 25.0, folder)
            self.assertTrue(sent.wait(30))
            time.sleep(0.5)                          # (what it was sent last is on its way through it)
            waitend._end_ffmpegs()
            end = time.time() + 30
            while scrub.busy() and time.time() < end:
                time.sleep(0.02)
        self.assertFalse(scrub.busy())
        self.assertEqual((len(got), got[0].returncode), (1, -signal.SIGKILL))
        self.assertIn("packet,", got[0].stdout)
        self.assertNotIn("stream,", got[0].stdout)
        self.assertFalse(os.path.isdir(folder) and os.listdir(folder))
        self.assertIsNone(scrub.times(path, folder))

    def test_a_file_without_all_of_its_times(self):
        """MPEG-PS gives a time only to some packets: they are not taken for all of its pictures."""
        said = "".join(f"packet,{'N/A' if i % 3 else i * 3600},{i * 3600},{'K__' if i % 12 == 0 else '___'}\n" for i in range(40)) + "stream,1/90000\nformat,0.000000\n"
        with mock.patch.object(scrub.subprocess, "run", return_value=mock.Mock(stdout=said)):
            self.assertEqual(scrub.read("x.mpg", 25.0), ([0, 480_000, 960_000, 1_440_000], False))

    def test_the_times_of_a_turned_file(self):
        """ffprobe 6.1 puts a comma after the time base of a stream that has more to it (how it is turned)."""
        for comma in ("", ","):
            said = f"packet,0,-1024,K__{comma}\npacket,1024,0,___{comma}\npacket,30720,29696,K__{comma}\nstream,1/15360{comma}\nformat,0.000000\n"
            with self.subTest(comma), mock.patch.object(scrub.subprocess, "run", return_value=mock.Mock(stdout=said)):
                self.assertEqual(scrub.read("x.mp4")[0], [0, 2_000_000])

    def test_a_drag_shows_the_key_frame_before_and_keeps_it(self):
        self.keys()
        for yuv in (False, True):
            with self.subTest(yuv=yuv):
                r = self.readers(yuv)
                img, exact = r.scrub(self.path, round(47 * S / 30), 640, 360)
                self.assertEqual((self.frame_of(img), exact), (30, False))
                self.assertIsInstance(img, videoreader.YuvImage if yuv else QImage)
                self.assertEqual(r.streams, [])                              # one picture, no stream left running
                again, exact = r.scrub(self.path, round(52 * S / 30), 640, 360)
                self.assertIs(again, img)                                    # the same GOP: nothing decoded
                self.assertFalse(exact)
                on_it, exact = r.scrub(self.path, round(30 * S / 30), 640, 360)
                self.assertIs(on_it, img)
                self.assertFalse(exact)                                      # (the frame comes from where frames come from, once it rests)
                self.assertIsNone(r.kept_at(self.path, round(30 * S / 30), 640, 360))
                other, exact = r.scrub(self.path, round(75 * S / 30), 640, 360)
                self.assertEqual((self.frame_of(other), exact), (60, False))

    def test_a_frame_shown_when_the_drag_rested_is_there_on_the_way_back(self):
        self.keys()
        r = self.readers()
        us = round(47 * S / 30)
        self.assertIsNone(r.kept_at(self.path, us, 640, 360))
        exact = QImage(640, 360, QImage.Format_RGBA8888)                    # (what the engine gave for the stopped playhead)
        r.keep(self.path, us, 640, 360, exact)
        self.assertIs(r.kept_at(self.path, us, 640, 360), exact)
        self.assertEqual(r.scrub(self.path, us, 640, 360), (exact, True))
        got, is_frame = r.scrub(self.path, round(50 * S / 30), 640, 360)     # past it in the same GOP: the nearest kept before
        self.assertIs(got, exact)
        self.assertFalse(is_frame)
        got, is_frame = r.scrub(self.path, round(40 * S / 30), 640, 360)     # before it: the key frame
        self.assertEqual((self.frame_of(got), is_frame), (30, False))
        self.assertIsNone(r.kept_at(self.path, us, 320, 180))                # another size: another picture

    def test_before_the_key_frames_are_known_the_frame_is_read_as_for_a_jump(self):
        r = self.readers()
        with mock.patch.object(scrub, "before", lambda *a: None):
            self.assertIsNone(r.scrub(self.path, round(47 * S / 30), 640, 360))
        self.assertEqual(len(r.kept.pictures), 0)

    def test_key_frames_at_times_that_are_not_whole_microseconds(self):
        """23.976 fps, a key frame every 24 frames, B frames: the key frame's own picture each time (a time a hair under the key
        frame's would decode the GOP before it, one over it would give the next frame)."""
        path = os.path.join(self.dir, "c24.mp4").replace("\\", "/")
        subprocess.run([find_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                        "color=c=black:s=64x36:r=24000/1001:d=4,geq=lum='16+2*N':cb=128:cr=128,scale=640:360:flags=neighbor", "-c:v", "libx264",
                        "-preset", "ultrafast", "-g", "24", "-keyint_min", "24", "-sc_threshold", "0", "-bf", "2", "-pix_fmt", "yuv420p",
                        path], check=True)
        keys = scrub.read(path)[0]
        self.assertEqual(len(keys), 4)
        fps = 24000 / 1001
        self.assertEqual([round(t * fps / S) for t in keys], [0, 24, 48, 72])
        inf = videoreader.info(path)
        r = self.readers()
        for n, t in zip((0, 24, 48, 72), keys):
            self.assertEqual(self.frame_of(r._one(path, t, 640, 360, inf, None)), n)
        for yuv in (False, True):                    # the same from one ffmpeg, those after it and then those before it
            r = self.readers(yuv)
            with mock.patch.object(scrub, "times", lambda *a: keys), mock.patch.object(r, "_one", side_effect=AssertionError("one by one")):
                got = r.scrub(path, keys[2] + 5, 640, 360)
                self.assertEqual((self.frame_of(got[0]), got[1]), (48, False))
                self.finish(r)
                run = r.keys
                for n, t in zip((0, 24, 48, 72), keys):
                    self.assertEqual(self.frame_of(r.scrub(path, t + 5, 640, 360)[0]), n)
                self.assertIs(r.keys, run)               # (all of them were there: no other ffmpeg)

    def finish(self, r):
        end = time.time() + 30
        while not r.keys.ended and time.time() < end:
            time.sleep(0.01)

    def test_key_frames_there_already_are_not_decoded_again(self):
        self.keys()
        r = self.readers()
        r.scrub(self.path, round(75 * S / 30), 640, 360)
        self.finish(r)
        first = r.keys
        r._take_keys()
        self.assertEqual(sorted(k for _g, k in r.kept.pictures), [0, 30, 60])
        r.scrub(self.path, round(5 * S / 30), 640, 360)
        self.assertIs(r.keys, first)
        r.kept.pictures.clear(), r.kept.frames.clear()
        r.scrub(self.path, round(35 * S / 30), 640, 360)
        self.assertIsNot(r.keys, first)

    def test_a_run_that_gives_nothing_leaves_it_to_one_picture(self):
        self.keys()
        r = self.readers()
        with mock.patch.object(videoreader.KeyRun, "command", staticmethod(lambda *a: [find_ffmpeg(), "-v", "quiet", "-i", "no such file"])):
            img, exact = r.scrub(self.path, round(47 * S / 30), 640, 360)
        self.assertEqual((self.frame_of(img), exact), (30, False))

    # ffmpeg, with far more to say of every picture than a pipe holds, before it hands the picture over (x265 writes its settings into
    # each key frame, and showinfo prints them)
    CHATTY = """
import subprocess, sys
size, cmd = int(sys.argv[1]), sys.argv[2:]
p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
while True:
    data = p.stdout.read(size)
    if len(data) < size:
        break
    for line in p.stderr:
        if b"pts_time" in line:
            break
    sys.stderr.buffer.write(b"User Data=" + b"78" * 200000 + b"\\n" + line)
    sys.stderr.buffer.flush()
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
"""

    def test_a_file_ffmpeg_has_a_lot_to_say_of(self):
        """Nobody read its words while the picture was waited for, and it waited for somebody to read them: 20 s for each place dragged to."""
        self.keys()
        times, inf, real = scrub.times(self.path), videoreader.info(self.path), videoreader.KeyRun.command
        told = lambda *a: [sys.executable, "-c", self.CHATTY, str(640 * 360 * 4), *real(*a)]
        with mock.patch.object(videoreader.KeyRun, "command", staticmethod(told)):
            run = videoreader.KeyRun(self.path, times, [(1, len(times)), (0, 1)], 640, 360, inf, None)
            self.addCleanup(run.close)
            end = time.monotonic() + 15
            while not run.ended and time.monotonic() < end:
                time.sleep(0.02)
        got = dict(run.take())
        self.assertEqual(sorted(got), sorted(times))
        for us, img in got.items():
            self.assertEqual(self.frame_of(img), round(us * 30 / S))

    def test_a_run_that_stalls_is_not_tried_again(self):
        """Each picture by itself from then on, for that file: the wait is not to come at every place."""
        self.keys()
        r, begun = self.readers(), []
        still = lambda *a: begun.append(1) or [sys.executable, "-c", "import time; time.sleep(60)"]
        with mock.patch.object(videoreader.KeyRun, "command", staticmethod(still)), mock.patch.object(videoreader, "STALL_S", 0.5):
            for frame, key in ((47, 30), (17, 0), (77, 60)):
                img, exact = r.scrub(self.path, round(frame * S / 30), 640, 360)
                self.assertEqual((self.frame_of(img), exact), (key, False))
        self.assertEqual(len(begun), 1)
        self.assertTrue(r.keys is None or r.keys.closed)

    def test_a_stream_at_the_frame_reads_on(self):
        self.keys()
        videoreader.ENGINE = False
        r = self.readers()
        r.get(self.path, round(40 * S / 30), 640, 360)
        img, exact = r.scrub(self.path, round(43 * S / 30), 640, 360)
        self.assertEqual((self.frame_of(img), exact), (43, True))
        self.assertEqual(len(r.streams), 1)

    def test_readers_without_a_limit_keep_nothing(self):
        self.keys()
        r = videoreader.Readers()                    # an export's
        self.addCleanup(r.close)
        r.keep(self.path, 0, 640, 360, QImage(640, 360, QImage.Format_RGBA8888))
        self.assertIsNone(r.kept_at(self.path, 0, 640, 360))
        self.assertEqual(r.kept.bytes, 0)


    def test_a_card_that_gives_up_part_way_hands_the_file_to_the_processor(self):
        r = videoreader.Readers()
        inf = videoreader.info(self.path)
        sw, sh = videoreader.stream_size(inf["w"], inf["h"], 640, 360)
        old = QImage(sw, sh, QImage.Format_RGBA8888)

        class Dead:
            path, w, h, yuv, fps, hw, index, read_in, used, image = self.path, sw, sh, None, 30.0, "vaapi", 5, -1, 0, old
            closed, job = False, None

            def index_of(self, us):
                return round(us * self.fps / S)

            def read_to(self, i):
                return self.image                        # (nothing more came: it stopped)

            def died(self):
                return True

            def close(self):
                self.closed = True
        dead = Dead()
        r.streams.append(dead)
        r.recent[self.path] = [5 * S // 30]
        img = r.get(self.path, 20 * S // 30, 640, 360)
        self.assertTrue(dead.closed)
        self.assertIn(self.path, r.no_gpu)              # (the processor for this file from now on)
        self.assertIsNot(img, old)
        self.assertAlmostEqual(self.frame_of(img), 20, delta=1)
        r.close()


class PlayerVideoTests(unittest.TestCase):
    """Where the player's worker takes a video picture from: a drag's pictures at once, the frame itself otherwise."""

    def worker(self, **kw):
        from types import SimpleNamespace
        from kiasecut.ui import player
        readers = mock.Mock()
        readers.get.return_value = None
        readers.kept_at.return_value = None
        engine = mock.Mock()
        engine.media_frame.return_value = (bytes(4 * 4 * 4), 4, 4)
        w = SimpleNamespace(playing=False, asked=[], readers=readers, renderer=None, in_still=True, dragging=False, approx=False,
                            engine=engine, view={"fps": 30.0}, failed=mock.Mock())
        w.__dict__.update(kw)
        return w, lambda *a: player.Worker._video(w, *a)

    def test_a_drag_takes_what_is_there_and_marks_the_picture(self):
        w, video = self.worker(dragging=True)
        key = QImage(4, 4, QImage.Format_RGBA8888)
        w.readers.scrub.return_value = (key, False)
        self.assertIs(video("a.mp4", 1000, 4, 4), key)
        self.assertTrue(w.approx)                    # (drawn again with the frame once the drag rests)
        w.readers.get.assert_not_called()
        w.engine.media_frame.assert_not_called()
        w.approx = False
        w.readers.scrub.return_value = (key, True)   # the frame itself was there
        video("a.mp4", 1000, 4, 4)
        self.assertFalse(w.approx)

    def test_a_drag_with_nothing_at_hand_reads_the_frame(self):
        w, video = self.worker(dragging=True)
        w.readers.scrub.return_value = None
        img = video("a.mp4", 1000, 4, 4)
        self.assertIsInstance(img, QImage)
        w.engine.media_frame.assert_called_once()
        w.readers.keep.assert_called_once_with("a.mp4", 1000, 4, 4, img)
        self.assertFalse(w.approx)

    def test_a_stopped_playhead_gets_the_frame_and_keeps_it(self):
        w, video = self.worker()
        img = video("a.mp4", 1000, 4, 4)
        w.readers.scrub.assert_not_called()
        w.readers.keep.assert_called_once_with("a.mp4", 1000, 4, 4, img)
        kept = QImage(4, 4, QImage.Format_RGBA8888)
        w.readers.kept_at.return_value = kept        # back on it: nothing is decoded
        w.engine.media_frame.reset_mock()
        self.assertIs(video("a.mp4", 1000, 4, 4), kept)
        w.engine.media_frame.assert_not_called()

    def test_playing_and_drawing_ahead_keep_nothing(self):
        w, video = self.worker(in_still=False, playing=True)
        stream = QImage(4, 4, QImage.Format_RGBA8888)
        w.readers.get.return_value = stream
        self.assertIs(video("a.mp4", 1000, 4, 4), stream)
        w.readers.scrub.assert_not_called()
        w.readers.kept_at.assert_not_called()
        w.readers.keep.assert_not_called()


    def test_holding_a_key_steps_frame_by_frame_and_a_jump_is_a_drag(self):
        from types import SimpleNamespace
        from kiasecut.ui import player
        w = SimpleNamespace(pos=40, last_still=time.monotonic(), last_still_pos=41, quality=0, still_took=0.0, rough=False,
                            approx=False, in_still=False, dragging=None)
        seen = []
        w._show = lambda pos: seen.append(w.dragging)
        player.Worker._show_still(w)                     # (← held: one frame back, 0.1 s later)
        w.pos = 20
        player.Worker._show_still(w)                     # (dragged: twenty frames at once)
        self.assertEqual(seen, [False, True])


class PlayerShareTests(unittest.TestCase):
    def test_the_kept_pictures_come_out_of_the_ram_previews_share(self):
        from kiasecut.ui import player
        self.assertEqual(player.kept_share(1000), 200)
        self.assertEqual(player.kept_share(100 << 30, on=False), player.KEPT_OFF)     # (RAM 預覽 off: a little only)
        self.assertEqual(player.kept_share(100 << 30), player.KEPT_MOST)
        self.assertLess(player.kept_share(player.cache_limit()), player.cache_limit())

    def test_short_of_memory_half_of_them_go(self):
        k = scrub.Kept(10 ** 6)
        short = [False]
        k.low_memory = lambda: short[0]
        img = QImage(10, 10, QImage.Format_RGBA8888)
        for n in range(16):
            k.put("g", n, img)
        self.assertEqual(len(k.pictures), 16)
        short[0] = True
        for n in range(16, 32):
            k.put("g", n, img)
        self.assertLessEqual(len(k.pictures), 16)


if __name__ == "__main__":
    unittest.main()
