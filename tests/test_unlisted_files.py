"""MPEG-TS and MPEG-PS files (.ts, .m2ts, .mpg, .vob), whose container has no list of its key frames: every way a picture is read - a stream
from any place, a drag, a preview proxy, and (test_unlisted_routes.py) a jump, a stream opened ahead, an export, with the MLT engine and without -
gives the picture the file has at that time. ffmpeg, sent to a place inside such a file, begins with the key frame after it, and counts its
times from another beginning (framecount.unlisted). What is right is worked out here from ffprobe's times and all of the file's pictures.
(Skipped without ffmpeg or OpenGL; a kind ffmpeg cannot write here is skipped and named.)"""
import contextlib
import hashlib
import io
import json
import math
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

from kiasecut import framecount, proxies, scrub, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg, find_ffprobe  # noqa: E402
from tests import test_export_yuv as yuv, test_same_frame as same  # noqa: E402

S, W, H = yuv.S, yuv.W, yuv.H
X264 = ["-c:v", "libx264", "-crf", "8", "-preset", "ultrafast", "-sc_threshold", "0", "-bf", "2"]
X265 = ["-c:v", "libx265", "-crf", "12", "-preset", "ultrafast", "-x265-params", "keyint=30:min-keyint=30:bframes=3:log-level=none"]
MPEG = lambda n, gop: ["-c:v", f"mpeg{n}video", "-q:v", "3", "-g", str(gop), "-bf", "2"]
# name -> (the file's name, pictures a second, how they are coded, how the sound is, more). Sound begins before the picture in all but one
KINDS = {"TS": ("a.ts", "30", [*X264, "-g", "15"], "aac"),
         "TS, 2.5 s between key frames": ("long.ts", "30", [*X264, "-g", "75"], "aac"),
         "TS, no sound": ("silent.ts", "30", [*X264, "-g", "30"], None),
         "TS, open GOP": ("open.ts", "30", [*X264, "-g", "30", "-x264-params", "open-gop=1"], "aac"),
         "TS, HEVC": ("hevc.ts", "30", X265, "aac"),
         "TS, 10 a second": ("slow.ts", "10", [*X264, "-g", "10"], "aac"),
         "TS, its times begin again at 0 on the way": ("wrap.ts", "30", [*X264, "-g", "30"], "aac", "-output_ts_offset", "95441"),       # (33 bits of 90000ths: at 95443.7 s)
         "TS, MPEG-2": ("mpeg2.ts", "25", MPEG(2, 12), "mp2"),
         "M2TS": ("a.m2ts", "30", [*X264, "-g", "30"], "ac3"),
         "MPG": ("a.mpg", "25", MPEG(2, 12), "mp2"),
         "MPG, 60 a second, 1.3 s between key frames": ("long.mpg", "60", MPEG(2, 80), "mp2"),
         "MPG, MPEG-1": ("mpeg1.mpg", "25", MPEG(1, 12), "mp2"),
         "VOB": ("a.vob", "25", MPEG(2, 12), "ac3", "-f", "vob")}


def pictures(path):
    """same.pictures, also of a file that gives its last pictures no time (MPEG-PS): each comes as long after the one before as that did."""
    said = json.loads(subprocess.run([find_ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries", "frame=best_effort_timestamp_time:format=start_time",
                                      "-of", "json", path], capture_output=True, text=True, check=True, timeout=60).stdout)
    raw = subprocess.run([find_ffmpeg(), "-v", "error", "-i", path, "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "nv12", "-"],
                         capture_output=True, check=True, timeout=60).stdout
    size, times = W * H * 3 // 2, []
    for f in said["frames"]:
        t = f.get("best_effort_timestamp_time")
        times.append(2 * times[-1] - times[-2] if t is None else float(t) - float(said["format"]["start_time"]))
    assert len(times) * size == len(raw), (path, len(times), len(raw) / size)
    return [(t, raw[i * size:(i + 1) * size]) for i, t in enumerate(times)]


class Unlisted(yuv.ExportCase):
    files, known, times = {}, {}, {}             # (written once for all of a test file's classes; what is right for each: of())
    readers = same.ProxyTests.readers

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        p = mock.patch.object(same, "pictures", pictures)
        p.start()
        cls.addClassCleanup(p.stop)
        if not Unlisted.files:
            Unlisted.write()

    @classmethod
    def write(cls):
        folder = tempfile.mkdtemp()
        unittest.addModuleCleanup(shutil.rmtree, folder, ignore_errors=True)
        for name, (file, rate, coded, sound, *more) in KINDS.items():
            path = os.path.join(folder, file).replace("\\", "/")
            r = subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size={W}x{H}:rate={rate}:duration=4",
                                *(["-f", "lavfi", "-i", "sine=duration=4", "-c:a", sound] if sound else []),
                                "-vf", f"scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{yuv.MARKED}", *coded, *more, path], capture_output=True, timeout=60)
            if r.returncode == 0:
                cls.files[name] = path

    def setUp(self):
        self.addCleanup(self.forget)
        self.forget()

    def forget(self):
        """As in a program just started."""
        self.assertTrue(same.wait_for(lambda: not scrub.busy()))
        for known in (scrub._begins, scrub._late, scrub._times, scrub._varies, videoreader._ends, videoreader._info):
            known.clear()

    def read(self, path):
        """All of the file's key frames are known from now on."""
        scrub.times(path)
        self.assertTrue(same.wait_for(lambda: not scrub.busy()))

    def of(self, name):
        """(the file of that kind, its info, the picture each of its frames has, its pictures' brightness here and there, in their order). The
        test of a kind that is not there is skipped, by name."""
        if name not in self.files:
            self.assertIn("HEVC", name, "ffmpeg could not write it")             # (only x265 may be missing)
            self.skipTest(f"not checked, this ffmpeg cannot write it: {name}")
        path = self.files[name]
        inf = videoreader.info(path)
        if name not in self.known:
            all_ = pictures(path)
            n = math.ceil(all_[-1][0] * inf["fps"]) + 1
            want = [max((i for i, (t, _b) in enumerate(all_) if t * inf["fps"] < k + 0.5 - 1e-3), default=0) for k in range(n)]
            self.times[name] = [t for t, _b in all_]
            self.known[name] = want, np.array([self.light(b) for _t, b in all_]), {hashlib.md5(b).digest(): i for i, (_t, b) in enumerate(all_)}
        self.number = self.known[name][2]
        return path, inf, *self.known[name][:2]

    @staticmethod
    def light(nv12):
        return np.frombuffer(nv12, np.uint8)[:W * H:97].astype(np.float32)

    def which(self, img):
        """Which of the pictures of the file last asked for (of()) a stream gave, to the last value; None: none of them, or nothing came."""
        return None if img is None else self.number.get(hashlib.md5(img.data).digest())

    @staticmethod
    def nearest(y, light):
        """... an encoded one is."""
        return int(np.abs(light - y.reshape(-1)[::97]).mean(axis=1).argmin())

    @staticmethod
    def places(path, inf, n):
        """Frames of the file (it has n) to begin at: all over it, and those round key frames."""
        keys = [math.floor(t * inf["fps"] / S) + d for t in scrub.read(path)[0] for d in (-1, 0, 1)]
        return sorted({k for k in [*range(0, n, max(7, n // 4)), *keys[3:6], n - 1] if 0 <= k < n})

    @staticmethod
    def at(k, inf):
        return round((k + 0.5) * S / inf["fps"])


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL, "needs ffmpeg and OpenGL 3.3")
class ReadTests(Unlisted):
    def test_the_files_are_what_they_are_to_be(self):
        for name in KINDS:
            with self.subTest(name):
                path, inf, want, light = self.of(name)
                self.assertTrue(inf["unlisted"], name)
                self.assertEqual(len(self.number), len(set(want)))
                if "begin again" in name:                            # (ffmpeg takes 2^33 off those before)
                    self.assertLess(inf["start"], 0)
                else:
                    self.assertGreater(inf["start"], 0.4 * S)
        late = {name for name, path in self.files.items() if (inf := videoreader.info(path))["late"] * inf["fps"] > 0.5 * S}
        self.assertLessEqual({"TS", "MPG, 60 a second, 1.3 s between key frames"}, late)       # (there the frames go by where the sound begins)
        self.assertFalse(videoreader.info(self.colour)["unlisted"])
        for path in (os.path.join(self.dir, "a.mkv"), os.path.join(self.dir, "a.mov")):
            subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-i", self.colour, "-c", "copy", path], check=True, timeout=60)
            self.assertFalse(videoreader.info(path)["unlisted"], path)

    def test_a_stream_from_every_place(self):
        """Begun at any frame, it gives that one's picture and the next ones': before the file's key frames are known, and then."""
        for name in KINDS:
            with self.subTest(name):
                path, inf, want, light = self.of(name)
                for known in (False, True):
                    self.forget()
                    if known:
                        self.read(path)
                    wrong = []
                    for first in self.places(path, inf, len(want) - 1):            # (one begun after the last picture has none: Readers sees to that)
                        s = videoreader.Stream(path, self.at(first, inf), W, H, inf["fps"], None, inf["matrix"], None, inf["codec"], videoreader.yuv_format(inf))
                        try:
                            got = [self.which(s.read_to(i)) for i in range(min(12, len(want) - first))]
                        finally:
                            s.close()
                        if got != want[first:first + len(got)]:
                            wrong.append((first, got, want[first:first + len(got)]))
                    self.assertEqual(wrong, [], (name, known))

    def test_looked_for_once(self):
        """Where the key frame before a place is, is asked of ffprobe once, and not at all once the file has been read."""
        path = self.files["TS, 2.5 s between key frames"]
        start, asked, run = videoreader.info(path)["start"], [], subprocess.run
        with mock.patch.object(scrub.subprocess, "run", lambda *a, **k: asked.append(a) or run(*a, **k)):
            at = [scrub.begin(path, us, start) for us in (3 * S, 3 * S, round(2.7 * S), round(2.9 * S))]
            self.assertEqual((len(asked), len(set(at))), (1, 1))
            self.assertTrue(2.3 * S < at[0] < 2.6 * S, at)
            self.assertEqual(scrub.begin(path, 2 * S, start), scrub.begin(path, 0, start))        # (the first key frame's: from the beginning)
        self.read(path)
        with mock.patch.object(scrub, "_packets", side_effect=AssertionError("asked again")):
            self.assertEqual([scrub.begin(path, us, start) for us in (3 * S, 2 * S)], [at[0], scrub.begin(path, S, start)])

    def joined(self):
        """Two recordings put one after the other: the times go back on the way."""
        path = os.path.join(self.dir, "joined.ts")
        with open(path, "wb") as f:
            for name in ("TS", "TS, 2.5 s between key frames"):
                with open(self.files[name], "rb") as part:
                    f.write(part.read())
        return path

    def another_run(self, path, folder):
        """(what is said, how many programs are started) while a program just started reads what is to be known of the file."""
        self.forget()
        videoreader.info(path)
        said, ran, run = io.StringIO(), [], subprocess.run
        with contextlib.redirect_stderr(said), mock.patch.object(scrub.subprocess, "run", lambda *a, **k: ran.append(a) or run(*a, **k)):
            scrub.times(path, folder, True)
            self.assertTrue(same.wait_for(lambda: not scrub.busy()))
        return said.getvalue(), len(ran)

    def test_recordings_put_one_after_the_other(self):
        """A place cannot be searched for in them. Once that is known it is said, and the file is read from the beginning for every place; the
        next run knows it too."""
        path, folder = self.joined(), tempfile.mkdtemp(dir=self.dir)
        for reads in (1, 0):
            said, ran = self.another_run(path, folder)
            self.assertIn(path, said)
            self.assertEqual((ran, scrub.begin(path, 3 * S, videoreader.info(path)["start"])), (reads, 0))

    def test_what_an_older_version_kept(self):
        """It kept the key frames' times alone, which do not say that they go back, nor where a stream is to begin: the file is read again. What
        it kept of the others is still read."""
        path, folder = self.joined(), tempfile.mkdtemp(dir=self.dir)
        old = os.path.join(folder, f"keys-{proxies.key(path)}.json")
        kept = {"keys": scrub.read(path)[0], "varies": False}
        for older in (kept, kept["keys"]):
            with open(old, "w", encoding="utf-8") as f:
                json.dump(older, f)
            for reads in (1, 0):                     # (once)
                said, ran = self.another_run(path, folder)
                self.assertIn(path, said)
                self.assertEqual((ran, scrub.begin(path, 3 * S, videoreader.info(path)["start"])), (reads, 0))
        with open(os.path.join(folder, f"keys-{proxies.key(self.colour)}.json"), "w", encoding="utf-8") as f:
            json.dump(kept, f)
        self.forget()
        with mock.patch.object(scrub.subprocess, "run", side_effect=AssertionError("read again")):
            self.assertIsNone(scrub.times(self.colour, folder))
            self.assertTrue(same.wait_for(lambda: not scrub.busy()))
            self.assertEqual(scrub.times(self.colour, folder), kept["keys"])

    def test_the_next_run_asks_nothing(self):
        """What was read of a file is kept: jumps in it start no ffprobe in the next run of the program, and begin where they did."""
        for name in ("TS, 2.5 s between key frames", "MPG", "TS, its times begin again at 0 on the way"):
            path, folder, places = self.files[name], tempfile.mkdtemp(dir=self.dir), [round(t * S) for t in (0.7, 1.9, 2.6, 3.3, 3.9)]
            got = []
            for reads in (1, 0):
                self.assertEqual(self.another_run(path, folder), ("", reads))
                start = videoreader.info(path)["start"]
                with self.subTest(name, reads=reads), mock.patch.object(scrub.subprocess, "run", side_effect=AssertionError("asked again")):
                    got.append([scrub.begin(path, us, start) for us in places])
            self.assertEqual(got[0], got[1])
            self.assertGreater(len(set(got[0])), 1)

    def test_a_jump_has_the_file_read(self):
        """The preview's first jump into such a file has all of its key frames read in the background; an export does not."""
        path = self.files["TS"]
        for preview in (False, True):
            self.forget()
            r = videoreader.Readers(preview=preview)
            self.addCleanup(r.close)
            with mock.patch.object(scrub, "times", wraps=scrub.times) as asked:
                self.assertIsNotNone(r.get(path, 2 * S, W, H))
            self.assertEqual(asked.called, preview)

    def test_another_file_of_that_name(self):
        """What was known of the one before does not count, however it was found out; nor what was read while it changed."""
        path, a, b = os.path.join(self.dir, "changing.ts"), self.files["TS"], self.files["TS, 2.5 s between key frames"]
        start = videoreader.info(b)["start"]
        right = scrub.begin(b, 2 * S, start)
        for whole in (False, True):
            shutil.copy(a, path)
            self.forget()
            if whole:
                self.read(path)
            self.assertNotEqual(scrub.begin(path, 2 * S, start), right)
            shutil.copy(b, path)
            self.assertEqual(scrub.begin(path, 2 * S, start), right)
        shutil.copy(a, path)
        self.forget()
        real = scrub._packets

        def meanwhile(*args, **kw):
            got = real(*args, **kw)
            shutil.copy(b, path)
            return got
        with mock.patch.object(scrub, "_packets", meanwhile):
            self.read(path)
        self.assertEqual(scrub.begin(path, 2 * S, start), right)

    def test_no_further_back_than_it_has_to(self):
        """A frame whose picture is a key frame that begins after the frame does (but before its middle) is read from that one on, once it is
        known that the file has no interlaced pictures (one of these needs the picture before it: test_flagged_interlace.py)."""
        path, inf, want, light = self.of("MPG")
        self.read(path)
        self.assertTrue(same.wait_for(lambda: videoreader.settled(path)))
        k = 24
        key, dts = next((t, d) for t, d in scrub._begins[path][1][0][2] if want[k] == round(t * inf["fps"] / S - 0.27))
        self.assertGreater(key, k * S / inf["fps"])
        cmd = videoreader.Stream.command(path, round(k * S / inf["fps"]), W, H, inf["fps"], first=k)
        self.assertEqual(float(cmd[cmd.index("-ss") + 1]), dts / S)


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL, "needs ffmpeg and OpenGL 3.3")
class DragTests(Unlisted):
    @staticmethod
    def together(r, name):
        return contextlib.nullcontext() if "open GOP" in name else mock.patch.object(r, "_one", side_effect=AssertionError("one by one"))

    def test_the_key_frame_before(self):
        """Dragged over, the picture of the key frame before the place is shown - decoded with those round it, or alone. (Told to decode key
        frames only, ffmpeg leaves out those of an open GOP, in an MP4 too: they come alone.)"""
        for name in KINDS:
            with self.subTest(name):
                path, inf, want, light = self.of(name)
                times = self.times[name]
                self.read(path)
                for alone in (False, True):
                    wrong = []
                    for k in self.places(path, inf, len(want))[::2]:
                        r, us = self.readers(), self.at(k, inf)
                        r.kept.set_limit(64 << 20)
                        with mock.patch.object(r, "_key", return_value=None) if alone else self.together(r, name):
                            img, exact = r.scrub(path, us, W, H)
                        key = scrub.before(path, us)
                        right = min(range(len(times)), key=lambda i: abs(times[i] * S - key))
                        self.assertLess(abs(times[right] * S - key), 100)
                        got = self.which(img)
                        r.close()
                        if (got, exact) != (right, False):
                            wrong.append((k, got, right, exact))
                    self.assertEqual(wrong, [], (name, alone))


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL, "needs ffmpeg and OpenGL 3.3")
class ProxyTests(Unlisted):
    folder, differing, made = same.ProxyTests.folder, same.ProxyTests.differing, same.ProxyTests.made

    def setUp(self):
        super().setUp()
        same.ProxyTests.setUp(self)

    def test_the_same_pictures_in_parts_and_whole(self):
        for name in KINDS:
            with self.subTest(name):
                path, inf, want, light = self.of(name)
                self.assertTrue(same.wait_for(lambda: videoreader.settled(path)))
                with mock.patch.object(proxies, "_join", lambda job: False):
                    self.made(name)
                    self.assertEqual(self.differing(name, whole=False), [], name)
                    r = self.readers(self.folder(name))              # (a clip as long as the file has a frame after the last picture)
                    self.assertIsNotNone(r.get(path, self.at(len(want), inf), W, H), name)
                proxies._wanted.clear()
                self.made(name)
                self.assertEqual(self.differing(name, whole=True), [], name)

    def test_a_short_one_made_in_one_go(self):
        with mock.patch.object(proxies, "CHUNK_S", 100.0), mock.patch.object(proxies, "_make_parts", side_effect=AssertionError("in parts")):
            for name in ("TS", "MPG"):
                self.assertTrue(same.wait_for(lambda: videoreader.settled(self.files[name])))
                self.made(name)
                self.assertEqual(self.differing(name, whole=True), [], name)
                shutil.rmtree(self.folder(name))

    def test_those_made_before_are_not_read(self):
        """A proxy made of such a file before this was looked at shows other pictures: it is made again."""
        path = self.files["TS"]
        inf, folder = videoreader.info(path), self.folder("before")
        os.makedirs(folder)
        shutil.copy(self.colour, proxies.proxy_path(folder, path, inf["turn"], inf["uneven"]))
        with mock.patch.object(proxies, "_work", lambda: None):
            self.assertIsNone(proxies.request(folder, path, inf))
        proxies._running[0] = False
        proxies._queue.clear()

    def test_a_part_made_on_its_own(self):
        """The part the playhead is in is made first: from the middle of the file."""
        for name in KINDS:
            with self.subTest(name):
                path, inf, want, light = self.of(name)
                out = os.path.join(self.dir, "part.mp4")
                first = round(2.4 * inf["fps"])
                subprocess.run(proxies.command(path, out, inf["fps"], H, inf["matrix"], first / inf["fps"], 5, unlisted=inf["start"]), check=True, timeout=60)
                got = [self.nearest(y, light) for y, _c in yuv.planes(out)]
                self.assertEqual(got, want[first:first + 5], name)


class RuleTests(unittest.TestCase):
    """(ffprobe is made up: a key frame every second, decoded a tenth before.)"""

    def setUp(self):
        self.asked, self.meanwhile = [], lambda: None
        for known in (scrub._begins, scrub._late):
            known.clear()
            self.addCleanup(known.clear)
        for name, value in (("_packets", self.packets), ("_stamp", lambda path: 1)):
            p = mock.patch.object(scrub, name, value)
            p.start()
            self.addCleanup(p.stop)

    def packets(self, path, span=None, idle=False, wait=600):
        self.asked.append(wait)
        self.meanwhile()
        a, b = span or (0, 600)
        return [(t * S, "K__", t * S - S // 10) for t in range(math.ceil(a), math.floor(b) + 1)], "mpegts"

    def test_how_much_is_kept(self):
        """So many places of a file, and so many bytes of all files. That the times of one go back is never let go."""
        for n in range(200):
            self.assertEqual(scrub.begin("a.ts", (3 * n + 2) * S), (3 * n + 2) * S - S // 10)
        self.assertEqual((len(self.asked), len(scrub._begins["a.ts"][1])), (200, scrub.SPANS))
        scrub._know("joined.ts", 1, 0, math.inf, [])
        with mock.patch.object(scrub, "BEGINS_BYTES", 1500 * scrub.KEY_BYTES):
            for name in "bcdef":
                scrub._read(name + ".ts")            # (601 key frames each)
        self.assertEqual(list(scrub._begins), ["joined.ts", "e.ts", "f.ts"])

    def test_read_whole_while_a_place_is_looked_for(self):
        """What the look finds does not take the place of what the whole file says."""
        self.meanwhile = lambda: scrub._know("a.ts", 1, 0, math.inf, [(S, 1), (5 * S, 5)])
        scrub.begin("a.ts", 5 * S)
        self.assertEqual((len(self.asked), scrub.begin("a.ts", 9 * S), scrub.begin("a.ts", 2 * S), len(self.asked)), (1, 5, 1, 1))

    def test_an_ffprobe_that_does_not_answer(self):
        """A picture is waited for: it is not waited for long, once, and it is said. The file is read from the beginning then."""
        said = io.StringIO()
        with mock.patch.object(scrub, "_packets", lambda path, span, wait: self.asked.append(wait) or (None, "")), contextlib.redirect_stderr(said):
            self.assertEqual(scrub.begin("a.ts", 500 * S), 0)
        self.assertEqual(self.asked, [scrub.LOOK_WAIT_S])
        self.assertLess(scrub.LOOK_WAIT_S, videoreader.STALL_S)
        self.assertIn("a.ts", said.getvalue())

    def test_one_that_did_not_answer_is_not_asked_at_every_cut(self):
        """Each place would wait as long again. After a while, and when it is another file, it is asked again."""
        now, stamp = [1000.0], [1]
        with mock.patch.object(scrub, "_packets", lambda path, span, wait: self.asked.append(path) or (None, "")), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.object(scrub.time, "monotonic", lambda: now[0]), mock.patch.object(scrub, "_stamp", lambda path: stamp[0]):
            self.assertEqual([scrub.begin("a.ts", t * S) for t in (500, 20, 300)], [0, 0, 0])
            self.assertEqual(self.asked, ["a.ts"])
            scrub.begin("b.ts", 20 * S)
            stamp[0] = 2
            scrub.begin("a.ts", 20 * S)
            now[0] += scrub.LATE_S + 1
            scrub.begin("a.ts", 20 * S)
        self.assertEqual(self.asked, ["a.ts", "b.ts", "a.ts", "a.ts"])

    def test_the_file_being_played_is_not_the_one_let_go(self):
        """What is known of a file is used again and again without being found out anew: it is the last to go all the same."""
        with mock.patch.object(scrub, "BEGINS_BYTES", 1500 * scrub.KEY_BYTES):
            for name in "abcd":
                scrub._read(name + ".ts")                    # (601 key frames each: room for two)
                scrub.begin("a.ts", 300 * S)
            self.assertEqual(sorted(scrub._begins), ["a.ts", "d.ts"])

    def test_a_kept_list_with_an_infinity_in_it(self):
        """It is read again, like any other that is damaged: the thread that reads them must not end over it."""
        with tempfile.TemporaryDirectory() as folder:
            keep = os.path.join(folder, "keys.json")
            for text in ('{"keys": [Infinity], "varies": false, "begins": []}', '{"keys": [0], "varies": false, "begins": [[Infinity, 0]]}'):
                with open(keep, "w", encoding="utf-8") as f:
                    f.write(text)
                self.assertEqual(scrub._load(keep, True), (None, None, None))

    def test_which_containers(self):
        """By what ffprobe says the file is, not by its name; all others are read as before."""
        self.assertEqual([framecount.unlisted(n) for n in ("mpegts", "mpeg", "mov,mp4,m4a,3gp,3g2,mj2", "matroska,webm", "avi", "", None)], [True, True] + [False] * 5)
        cmd = videoreader.Stream.command("a.mp4", 2 * S, W, H, 30.0, first=60)
        self.assertEqual(cmd[4:cmd.index("-an")], ["-noaccurate_seek", "-copyts", "-start_at_zero", "-probesize", str(videoreader.PROBE_BYTES), "-ss", "2.000000", "-i", "a.mp4"])


if __name__ == "__main__":
    unittest.main()
