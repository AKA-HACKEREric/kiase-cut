"""Which picture a frame shows depends on the file alone, not on where the stream that reads it was started (videoreader.counted): two
exports of one project, the next clips' streams opened ahead or at the cut (short of memory), are the same to the last value. The files are
those that went wrong: an MKV's times (whole milliseconds) copied into an MP4, a variable rate, sound that begins before the picture.
(Skipped without ffmpeg; the exports without OpenGL.)"""
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402

from kiasecut import proxies, scrub, startsahead, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg, find_ffprobe  # noqa: E402
from tests import test_export_yuv as yuv  # noqa: E402

S, W, H = yuv.S, yuv.W, yuv.H
# pictures at a third of a 60th here and there, one shown for 17 frames, and a run at twice the rate
UNEVEN = "select='not(between(n,20,51))*if(lt(n,90),not(mod(n,2)),if(lt(n,120),1,not(mod(n,3))))'"


class Files(yuv.ExportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        run = lambda *a: subprocess.run([find_ffmpeg(), "-v", "error", "-y", *a], check=True, timeout=60)
        at = lambda name: os.path.join(cls.dir, name).replace("\\", "/")
        x264 = ["-c:v", "libx264", "-crf", "8", "-preset", "ultrafast", "-g", "15"]
        src = lambda rate, what="testsrc2": ["-f", "lavfi", "-i", f"{what}=size={W}x{H}:rate={rate}:duration=3"]
        look = f"scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{yuv.MARKED}"
        cls.files = {}
        for name, rate in (("remuxed", "30"), ("remuxed 29.97", "30000/1001")):
            run(*src(rate), "-vf", look, *x264, at("a.mkv"))
            cls.files[name] = at(name + ".mp4")
            run("-i", at("a.mkv"), "-c", "copy", cls.files[name])
        cls.files["variable"] = at("variable.mp4")
        run(*src("60"), "-vf", UNEVEN + "," + look, "-fps_mode", "vfr", *x264, "-bf", "2", cls.files["variable"])
        cls.files["variable, remuxed"] = at("variable2.mp4")
        run("-i", cls.files["variable"], "-c", "copy", at("b.mkv"))
        run("-i", at("b.mkv"), "-c", "copy", cls.files["variable, remuxed"])
        cls.files["begins at 1.234 s"] = at("begins.mkv")
        run("-i", cls.files["variable"], "-c", "copy", "-output_ts_offset", "1.234", cls.files["begins at 1.234 s"])
        cls.files["late"] = at("late.mp4")                       # (its picture begins 0.11 s after its sound)
        run("-f", "lavfi", "-i", "sine=duration=3", "-itsoffset", "0.11", "-i", cls.files["variable"], "-map", "1:v", "-map", "0:a", "-c:v", "copy", "-c:a", "aac",
            cls.files["late"])


def slower_later(folder):
    """An MKV of 80 pictures at 30 a second, then 14 a second."""
    path = os.path.join(folder, "slower.mkv").replace("\\", "/")
    subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size={W}x{H}:rate=30:duration=5", "-vf",
                    f"setpts='if(lt(N,80),N/30,80/30+(N-80)/14)/TB',scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{yuv.MARKED}", "-fps_mode", "vfr",
                    "-c:v", "libx264", "-crf", "8", "-preset", "ultrafast", "-g", "15", path], check=True, timeout=60)
    return path


def pictures(path):
    """[(the time it begins at, in seconds from the beginning of the file, its bytes)] of all the file's pictures, as NV12."""
    said = json.loads(subprocess.run([find_ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries", "frame=pts_time:format=start_time", "-of", "json", path],
                                     capture_output=True, text=True, check=True, timeout=60).stdout)
    raw = subprocess.run([find_ffmpeg(), "-v", "error", "-i", path, "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "nv12", "-"],
                         capture_output=True, check=True, timeout=60).stdout
    size = W * H * 3 // 2
    times = [float(f["pts_time"]) - float(said["format"]["start_time"]) for f in said["frames"]]
    assert len(times) * size == len(raw), (path, len(times), len(raw) / size)
    return [(t, raw[i * size:(i + 1) * size]) for i, t in enumerate(times)]


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL, "needs ffmpeg and OpenGL 3.3")
class StreamTests(Files):
    def shown(self, path):
        """[which of the file's pictures is on its frame k]: the last one that begins before the middle of that frame."""
        inf, all_ = videoreader.info(path), pictures(path)
        n = math.ceil(all_[-1][0] * inf["fps"]) + 1
        last = lambda k: max((i for i, (t, _b) in enumerate(all_) if t * inf["fps"] < k + 0.5 - 1e-3), default=0)
        return inf, [last(k) for k in range(n)], {b: i for i, (_t, b) in enumerate(all_)}

    def test_every_frame_from_every_place(self):
        """A stream started at any frame of the file gives, there and for the next ones, the pictures those frames have."""
        for name, path in self.files.items():
            inf, want, number = self.shown(path)
            fmt = videoreader.yuv_format(inf)
            for first in [*range(0, 60, 7), *range(8, 30), len(want) - 2]:
                s = videoreader.Stream(path, round((first + 0.5) * S / inf["fps"]), W, H, inf["fps"], None, inf["matrix"], None, inf["codec"], fmt)
                try:
                    got = [number.get(bytes(s.read_to(i).data)) for i in range(min(20, len(want) - first))]
                finally:
                    s.close()
                with self.subTest(name, first=first):
                    self.assertEqual(got, want[first:first + len(got)])

    def test_a_stream_opened_as_another_is_closed(self):
        """A stream closed while its thread is about to read: the next one, whose pipe gets the number the closed one had, still gets all of
        its pictures. (The thread that was still there read the beginning of them: every frame was a later one from then on, or two in one.)"""
        path = self.files["remuxed"]
        inf, want, number = self.shown(path)
        spawn, about, go = videoreader._spawn, threading.Event(), threading.Event()
        opened = lambda: videoreader.Stream(path, 0, W, H, inf["fps"], None, inf["matrix"], None, inf["codec"], videoreader.yuv_format(inf))

        class Pausing:
            """The pipe of the first stream: its first read stops where the system may stop any: it knows which number to read from, and
            has not begun to."""

            def __init__(self, file):
                self.file, self.close, self.number, self.paused = file, file.close, file.fileno(), False

            def readinto(self, into):
                if self.paused:
                    return self.file.readinto(into)
                self.paused = True
                about.set()
                go.wait(30)
                data = os.read(self.number, len(into))
                into[:len(data)] = data
                return len(data)

        class After:
            """The pipe of the second one, under the number the first had: not read before the first one's thread is through."""

            def __init__(self, file):
                if file.fileno() != old.out.number:
                    os.dup2(file.fileno(), old.out.number, inheritable=False)
                    file.close()
                    file = open(old.out.number, "rb", buffering=0)
                self.file, self.close = file, file.close

            def readinto(self, into):
                old.thread.join(30)
                return self.file.readinto(into)

        def through(pipe):
            def spawned(cmd, size):
                proc, out = spawn(cmd, size)
                return proc, pipe(out)
            return mock.patch.object(videoreader, "_spawn", spawned)

        self.addCleanup(go.set)
        with through(Pausing):
            old = opened()
        self.assertTrue(about.wait(30))
        join = old.thread.join
        old.thread.join = lambda timeout=None: (go.set(), join(timeout))      # (waited for, it reads on; if not, once the next stream is open)
        old.close()
        with through(After):
            new = opened()
        self.addCleanup(new.close)
        go.set()
        self.assertEqual([number.get(bytes(new.read_to(i).data)) for i in range(20)], want[:20])

    def test_the_files_are_what_they_are_to_be(self):
        """The times that went wrong are in them."""
        early = lambda name: [t for t, _b in pictures(self.files[name]) if 0 < math.ceil(t * 30) / 30 - t < 0.0006]
        self.assertGreater(len(early("remuxed")), 20)
        times = [t for t, _b in pictures(self.files["variable"])]
        self.assertGreater(max(b - a for a, b in zip(times, times[1:])), 0.5)
        self.assertGreater(pictures(self.files["late"])[0][0], 0.1)
        self.assertGreater(videoreader.info(self.files["begins at 1.234 s"])["start"], 1.1 * S)
        self.assertEqual({n for n, p in self.files.items() if videoreader.info(p)["uneven"]}, set(self.files) - {"remuxed", "remuxed 29.97"})


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL, "needs ffmpeg and OpenGL 3.3")
class ProxyTests(Files):
    """The preview reads a small copy of a big file (proxies.py), the export the file: the same moment shows the same picture."""

    def setUp(self):
        for name, value in (("MIN_LINES", 100), ("GOP_S", 0.1), ("CHUNK_S", 1.0), ("REST_S", 0.0), ("enabled", True)):       # (these small files too, in parts of 30 frames)
            p = mock.patch.object(proxies, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(proxies._wanted.clear)
        proxies._wanted.clear()

    def readers(self, folder=None):
        r = videoreader.Readers(folder, preview=True)
        r.yuv = True
        self.addCleanup(r.close)
        return r

    def folder(self, name):
        return os.path.join(self.dir, "proxies " + name)

    def differing(self, name, whole, W=W, H=H):
        """[(the frame, which of the file's pictures the proxy has there, which the file itself)] where they are not the same."""
        path = self.files[name]
        inf, all_ = videoreader.info(path), pictures(path)
        light = np.array([np.frombuffer(b, np.uint8)[:W * H:97] for _t, b in all_]).astype(np.int16)
        which = lambda img: int(np.abs(light - np.frombuffer(img.data, np.uint8)[:W * H:97]).mean(axis=1).argmin())
        small, itself, out = self.readers(self.folder(name)), self.readers(), []
        for k in range(math.floor(all_[-1][0] * inf["fps"]) + 1):
            us = round((k + 0.5) * S / inf["fps"])
            self.assertEqual(small.through_proxy(path, W, H, us)[1], True, k)
            got, own = small.get(path, us, W, H), itself.get(path, us, W, H)
            a, b = which(got), which(own)
            if a != b:
                out.append((k, a, b))
            self.assertEqual((got.width(), got.height()), (own.width(), own.height()))
            self.assertLess(np.abs(np.frombuffer(got.data, np.uint8).astype(np.int16) - np.frombuffer(own.data, np.uint8)).mean(), 6, f"{name}, frame {k}: not that way up")
        self.assertEqual(bool(small.proxied), whole)
        return out

    def made(self, name):
        path = self.files[name]
        proxies.request(self.folder(name), path, videoreader.info(path))
        self.assertTrue(wait_for(lambda: not proxies.busy()))

    def test_the_same_pictures_in_parts_and_whole(self):
        for name in self.files:
            with self.subTest(name):
                with mock.patch.object(proxies, "_join", lambda job: False):
                    self.made(name)
                    self.assertEqual(self.differing(name, whole=False), [])
                proxies._wanted.clear()
                self.made(name)
                self.assertEqual(self.differing(name, whole=True), [])

    def test_one_that_goes_slower_later(self):
        """Its first pictures are a constant rate's: the proxy made of it as such is not read, not even before all of its times are."""
        path = self.files["slower later"] = slower_later(self.dir)
        self.addCleanup(self.files.pop, "slower later")
        folder = self.folder("slower later")
        os.makedirs(folder)
        inf = videoreader.info(path)
        self.assertEqual((inf["uneven"], inf["sure"]), (False, False))
        old = proxies.proxy_path(folder, path)
        shutil.copy(self.files["remuxed"], old)
        r = self.readers(folder)
        self.assertEqual(r.through_proxy(path, W, H), (path, False, 0))
        self.assertTrue(wait_for(lambda: videoreader.settled(path, folder)))
        self.assertTrue(videoreader.info(path)["uneven"])
        self.assertNotEqual(r.through_proxy(path, W, H)[0], old)
        self.assertTrue(wait_for(lambda: not proxies.busy()))
        self.assertEqual(self.differing("slower later", whole=True), [])

    def test_turned_and_mirrored(self):
        """Files that say how their pictures are to be turned: their proxies are the right way up, with the same pictures."""
        for name, how in (("90", ["-display_rotation:v:0", "90"]), ("180", ["-display_rotation:v:0", "180"]), ("270", ["-display_rotation:v:0", "270"]),
                          ("mirrored", ["-display_hflip:v:0"]), ("90, mirrored", ["-display_rotation:v:0", "90", "-display_hflip:v:0"])):
            for of in ("remuxed", "variable"):
                name_ = f"{of}, {name}"
                self.files[name_] = os.path.join(self.dir, name_ + ".mp4").replace("\\", "/")
                self.addCleanup(self.files.pop, name_)
                subprocess.run([find_ffmpeg(), "-v", "error", "-y", *how, "-i", self.files[of], "-c", "copy", self.files[name_]], check=True, timeout=60)
                size = (H, W) if "90" in name or "270" in name else (W, H)
                with self.subTest(name_), mock.patch.object(proxies, "MAX_LINES", W):
                    self.assertEqual([videoreader.info(self.files[name_])[side] for side in "wh"], [*size])
                    self.made(name_)
                    self.assertEqual(self.differing(name_, True, *size), [])

    def test_those_made_before_are_told(self):
        """A proxy made of a file whose rate varies, before its frames were counted so, is made again; any other is read on."""
        for name, again in (("variable", True), ("variable, remuxed", True), ("remuxed", False), ("remuxed 29.97", False)):
            path, folder = self.files[name], self.folder("before " + name)
            os.makedirs(folder)
            st = os.stat(path)
            old = os.path.join(folder, "video-" + hashlib.sha1(f"{path}|{st.st_size}|{st.st_mtime_ns}".encode("utf-8")).hexdigest()[:16] + ".mp4")
            shutil.copy(self.files["remuxed"], old)
            with self.subTest(name), mock.patch.object(proxies, "_work", lambda: None):
                got = proxies.request(folder, path, videoreader.info(path))
                self.assertEqual(None if got is None else got[0], None if again else old)
                self.assertEqual(videoreader.info(path)["uneven"], again)
            proxies._running[0] = False
            proxies._queue.clear()


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL and yuv.mlt_works(), "no MLT")
class JumpTests(Files):
    """The preview shows the first picture after a jump from the MLT engine (it is quicker), and the next ones from a stream: the same frame is
    the same picture from both, whatever the project's rate - or the engine is not asked."""
    MLT = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for name, rate in (("24", "24"), ("23.976", "24000/1001"), ("25", "25"), ("50", "50"), ("29.97", "30000/1001")):
            cls.files[name] = os.path.join(cls.dir, name + ".mp4").replace("\\", "/")
            subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size={W}x{H}:rate={rate}:duration=3", "-vf",
                            f"scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{yuv.MARKED}", "-c:v", "libx264", "-crf", "8", "-preset", "ultrafast", "-g", "15",
                            cls.files[name]], check=True, timeout=60)
        cls.files["late, constant rate"] = os.path.join(cls.dir, "late25.mp4").replace("\\", "/")
        subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=duration=3", "-itsoffset", "0.13", "-i", cls.files["25"], "-map", "1:v", "-map", "0:a",
                        "-c:v", "copy", "-c:a", "aac", cls.files["late, constant rate"]], check=True, timeout=60)

        # whose container says one rate, and does not say of how many pictures: constant ones, and one that goes slower after 80 pictures
        for name, of in (("25, MKV", "25"), ("29.97, MKV", "29.97")):
            cls.files[name] = os.path.join(cls.dir, name.replace(", ", ".")).replace("\\", "/")
            subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-i", cls.files[of], "-c", "copy", cls.files[name]], check=True, timeout=60)
        cls.files["slower later"] = slower_later(cls.dir)

    def test_until_it_is_known(self):
        """While the times of an MKV are still being read, its jumps are a stream's; the engine is asked once they are known to be a constant
        rate's."""
        path = self.files["25, MKV"]
        for varied, engine in ((None, False), (True, False), (False, True)):
            videoreader._info.clear()
            r = videoreader.Readers(preview=True)
            r.yuv = True
            with self.subTest(varied), mock.patch.object(scrub, "varies", lambda *a: varied):
                self.assertEqual(r.get(path, S, W, H) is None, engine)
            r.close()
        videoreader._info.clear()

    def test_a_jump_and_a_stream(self):
        from kiasecut import client
        engine, asked = client.EngineClient(W, H), {}
        self.addCleanup(engine.close)
        for name, path in self.files.items():
            self.assertTrue(wait_for(lambda: videoreader.settled(path)))
            inf, all_ = videoreader.info(path), pictures(path)
            light = np.array([np.frombuffer(b, np.uint8)[:W * H:97] for _t, b in all_]).astype(np.float32)
            which = lambda y: int(np.abs(light - y.reshape(-1)[::97]).mean(axis=1).argmin())
            wrong, asked[name] = [], 0
            end = all_[-1][0]
            for i in range(30):                                     # (times of a timeline of 30 frames a second)
                us = round((i * 7 % 29) / 29 * end * 30) * S / 30
                k = math.floor(us * inf["fps"] / S + 1e-3)
                want = max((n for n, (t, _b) in enumerate(all_) if t * inf["fps"] < k + 0.5 - 1e-3), default=0)
                r = videoreader.Readers(preview=True)
                r.yuv = True
                img = r.get(path, us, W, H)
                r.close()
                if img is not None:
                    y = np.frombuffer(img.data, np.uint8)[:W * H].astype(np.float32)
                else:
                    asked[name] += 1
                    px, w, h = engine.media_frame(path, us, 30.0, W, H)
                    self.assertEqual((w, h), (W, H))
                    y = 16 + np.frombuffer(px, np.uint8).reshape(-1, 4)[:, :3].astype(np.float32) @ np.float32([0.2126, 0.7152, 0.0722]) * 219 / 255
                if which(y) != want:
                    wrong.append((round(us / S, 3), which(y), want))
            with self.subTest(name):
                self.assertEqual(wrong, [])
        self.assertEqual({n for n, times in asked.items() if times}, {n for n, p in self.files.items() if not videoreader.info(p)["uneven"]})
        self.assertEqual([bool(asked[n]) for n in ("25, MKV", "29.97, MKV", "slower later")], [True, True, False])


def wait_for(until, seconds=60):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        time.sleep(0.02)
    return until()


class Either:
    """The project exported with the next streams opened ahead, and opened at the cut."""

    def cuts(self, path, fps):
        """A cut into the file every 8 frames, each at another place in it and never where a stream can read on; speed and 補格 too."""
        at = [1.45, 0.3, 1.1, 0.42, 0.9, 0.55, 1.8, 0.2]
        more = [{}, {}, {}, {}, {"speed": 0.5}, {"speed": 2.0}, {"speed": 0.4, "frame_interp": "blend"}, {}]
        return self.project([dict(self.clip(i, path, 8 * i, 8, **more[i]), source_start_us=round(t * S)) for i, t in enumerate(at)])

    def test_the_same_export(self):
        for name, path in self.files.items():
            proj = self.cuts(path, 30)
            ahead = yuv.planes(self.export(proj, 64, "out-ahead.mp4")[0])
            with mock.patch.object(startsahead.StartsAhead, "look", lambda *a, **k: None):
                late = yuv.planes(self.export(proj, 64, "out-late.mp4")[0])
            self.assertEqual((len(ahead), len(late)), (64, 64))
            with self.subTest(name):
                self.assertEqual([i for i, (a, b) in enumerate(zip(ahead, late)) if not all(np.array_equal(x, y) for x, y in zip(a, b))], [])


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL, "needs ffmpeg and OpenGL 3.3")
class ExportTests(Either, Files):
    pass


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL and yuv.mlt_works(), "no MLT")
class WithMltTests(Either, Files):
    """With the engine there, which gave the first picture after each cut that no stream was opened for."""
    MLT = True


if __name__ == "__main__":
    unittest.main()
