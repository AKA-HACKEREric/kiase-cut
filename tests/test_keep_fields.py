"""不去交錯: a clip of an interlaced file (test_interlaced.py) with that on shows the file's pictures as they are, comb and all, wherever they come
from - played, jumped to, dragged, opened ahead, from a preview proxy, exported by the program's own renderer, by the command line or by MLT -
and another clip of the same file beside it, without it, none of that comb. In the window it is offered for interlaced videos alone.
(What is drawn is skipped without ffmpeg or OpenGL.)"""
import json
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

from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

import numpy as np  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from kiasecut import build, client, cli, edit, fieldflags, gpu, proxies, project, relink, renderexport, scrub, startsahead, upright, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402
from kiasecut.ui import fields_control, player  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from tests import test_export_yuv as yuv, test_interlaced as woven, test_same_frame as same  # noqa: E402

S, W, H = yuv.S, yuv.W, yuv.H
Interlaced, comb = woven.ReadTests.__bases__[0], woven.comb
kept = lambda path: upright.named(path, fields=True)


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL, "needs ffmpeg and OpenGL 3.3")
class Files(Interlaced):
    raw = {}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.raw = {}

    def setUp(self):
        super().setUp()
        videoreader._fields.clear()

    def itself(self, name):
        """The bytes of every picture as the file has it."""
        if name not in self.raw:
            path = self.files[name]
            nv12 = videoreader.yuv_format(videoreader.info(path))
            to = "format=nv12" if nv12 else f"scale={videoreader.TO_RGB}:in_color_matrix=auto,format=rgba"
            got = subprocess.run([find_ffmpeg(), "-v", "error", "-i", path, "-an", "-vf", to, "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
                                 capture_output=True, check=True, timeout=120).stdout
            size = W * H * (3 if nv12 else 8) // 2
            self.raw[name] = [got[i:i + size] for i in range(0, len(got), size)]
            self.assertEqual(len(self.raw[name]), 75)
        return self.raw[name]

    def differ(self, name, got):
        """The frames {k: picture} that are not the file's own to the last value."""
        return [k for k, img in got.items() if self.bytes_of(img) != self.itself(name)[k]]


class ReadTests(Files):
    def test_from_the_front(self):
        for name in woven.KINDS:
            with self.subTest(name):
                r = self.readers()
                self.assertEqual(self.differ(name, {k: r.get(kept(self.files[name]), self.at(k), W, H) for k in range(75)}), [])

    def test_a_jump(self):
        """... and the picture after it. The MLT engine, which would take the comb away, is not asked."""
        for name in woven.KINDS:
            with self.subTest(name), mock.patch.object(videoreader, "ENGINE", True):
                for k in (1, 14, 15, 16, 29, 37, 61, 73):
                    r = self.readers()
                    self.assertEqual(self.differ(name, {j: r.get(kept(self.files[name]), self.at(j), W, H) for j in (k, k + 1)}), [], k)
                    r.close()

    def test_both_at_once(self):
        """Two clips of one file, one of each kind, read by turns and kept for dragging: neither gets the other's pictures."""
        for name in ("MP4", "TS", "VOB"):
            with self.subTest(name):
                r, path = self.readers(), self.files[name]
                r.kept.set_limit(256 << 20)
                plain, own = {}, {}
                for k in range(20, 40):
                    r.next_frame()
                    for into, who in ((plain, path), (own, kept(path))):
                        into[k] = r.get(who, self.at(k), W, H)
                        r.keep(who, self.at(k), W, H, into[k])
                self.assertEqual((self.wrong(name, plain), self.differ(name, own)), ([], []))
                self.assertEqual(len(r.streams), 2)
                self.assertEqual(self.wrong(name, {k: r.kept_at(path, self.at(k), W, H) for k in plain}), [])
                self.assertEqual(self.differ(name, {k: r.kept_at(kept(path), self.at(k), W, H) for k in own}), [])

    def test_dragging(self):
        """The key frame that stands in is the file's own too."""
        for name in woven.KINDS:
            path = self.files[name]
            scrub.times(path)
            self.assertTrue(same.wait_for(lambda: not scrub.busy()))
            key = round((scrub.before(path, self.at(40)) - videoreader.info(path)["late"]) * 25 / S)
            for alone in (False, True):
                with self.subTest(name, alone=alone):
                    r = self.readers()
                    r.kept.set_limit(64 << 20)
                    with mock.patch.object(r, "_key", return_value=None) if alone else mock.patch.object(r, "keys", None):
                        img, exact = r.scrub(kept(path), self.at(40), W, H)
                    self.assertFalse(exact)
                    self.assertEqual(self.differ(name, {key: img}), [])

    def test_opened_ahead(self):
        for name in ("MP4", "VOB"):
            for who, right in ((kept(self.files[name]), self.differ), (self.files[name], self.wrong)):
                with self.subTest(name, who=who):
                    r = self.readers()
                    r.next_frame()
                    r.expect([(who, self.at(33), W, H)])
                    self.assertTrue(same.wait_for(lambda: all(j.done.is_set() for j in r.opening.values())))
                    r.next_frame()
                    with mock.patch.object(r, "_start", side_effect=AssertionError("another stream")):
                        self.assertEqual(right(name, {k: r.get(who, self.at(k), W, H) for k in (33, 34, 35)}), [])

    def test_no_card(self):
        """Its scaler may take such a picture for two."""
        with mock.patch.object(gpu, "decode_on_gpu", return_value="cuda"), mock.patch.object(gpu, "cuda", return_value=True):
            path = kept(self.files["MP4"])
            self.assertFalse(self.readers()._card(path, videoreader.info(path), W // 2))
            self.assertTrue(all(kind is None for kind, _enc in proxies.recipes(videoreader.info(path))))

    def test_a_file_that_is_not_interlaced(self):
        """There is nothing to keep: the same is known of it, the same is asked of ffmpeg."""
        self.assertIs(videoreader.info(kept(self.colour)), videoreader.info(self.colour))
        ask = lambda path: videoreader.Stream.command(path, 2 * S - 1, W, H, 25.0, first=50)
        self.assertEqual(ask(kept(self.colour)), ask(self.colour))

    def test_the_name(self):
        for stored in (False, True):
            for fields in (False, True):
                self.assertEqual(upright.path_of(upright.named("a.mp4", stored, fields)), "a.mp4")
        path = kept(self.files["MP4"])
        self.assertIs(videoreader.info(path), videoreader.info(path), "the readers know a file that was replaced by that")
        both = upright.named(self.files["MP4"], True, True)          # (one whose turn nobody could look at)
        self.assertTrue(videoreader.info(both)["fields"])


class ProxyTests(Files):
    folder = same.ProxyTests.folder

    def setUp(self):
        super().setUp()
        same.ProxyTests.setUp(self)

    def made(self, path, folder):
        proxies.request(folder, path, videoreader.info(path))
        self.assertTrue(same.wait_for(lambda: not proxies.busy()))

    def near(self, r, name, path, want):
        """Whether what is read of the file's proxy is want ([bytes]), as near as a proxy comes."""
        for k in range(2, 73, 5):
            self.assertTrue(r.through_proxy(path, W, H, self.at(k))[1], k)
            got = np.frombuffer(r.get(path, self.at(k), W, H).data, np.uint8).astype(np.int16)
            off = [np.abs(got - np.frombuffer(want[j], np.uint8)).mean() for j in (k - 1, k, k + 1)]
            self.assertEqual(off.index(min(off)), 1, (name, k, off))
            self.assertLess(off[1], 8)
            light = got[:W * H].reshape(H, W)
            yield comb(light)

    def test_each_has_its_own(self):
        for name in ("MP4", "TS"):
            path, folder = self.files[name], self.folder("own " + name)
            self.assertTrue(same.wait_for(lambda: videoreader.settled(path)))
            with self.subTest(name):
                self.made(path, folder)
                files = lambda: sorted(f for f in os.listdir(folder) if f.endswith(".mp4"))
                one = files()
                self.assertEqual(len(one), 1, "nobody asked for another")
                r = self.readers(folder)
                self.assertTrue(r.through_proxy(path, W, H, self.at(30))[1])
                with mock.patch.object(proxies, "_work", lambda: None):          # 不去交錯 is turned on: until its own proxy is there, the file is read
                    self.assertEqual(r.through_proxy(kept(path), W, H, self.at(30))[:2], (kept(path), False))
                    self.assertEqual(self.differ(name, {30: r.get(kept(path), self.at(30), W, H)}), [])
                proxies._running[0] = False
                self.made(kept(path), folder)
                self.assertEqual(len(files()), 2)
                self.assertIn(one[0], files(), "the other clips' proxy stays")
                self.assertGreater(min(self.near(r, name, kept(path), self.itself(name))), 0.01)
                self.assertLess(max(self.near(r, name, path, self.want(name))), 0.004)

    def test_a_short_file(self):
        """Its proxy is made in one go, not in parts."""
        path, folder = self.files["MP4"], self.folder("short")
        with mock.patch.object(proxies, "CHUNK_S", 10.0), mock.patch.object(proxies, "_make_parts", side_effect=AssertionError("in parts")):
            for who in (kept(path), path):
                self.made(who, folder)
        r = self.readers(folder)
        self.assertGreater(min(self.near(r, "MP4", kept(path), self.itself("MP4"))), 0.01)
        self.assertLess(max(self.near(r, "MP4", path, self.want("MP4"))), 0.004)

    def test_the_name_of_each(self):
        """... is another than that of the other, and than that of what was made before anybody looked whether a file is interlaced."""
        path = self.files["MP4"]
        with mock.patch.object(proxies, "_work", lambda: None):
            outs = [proxies._ask(self.dir, who, videoreader.info(who))[1].out for who in (path, kept(path))]
        proxies._running[0] = False
        proxies._queue.clear()
        self.assertEqual(outs[0], proxies.proxy_path(self.dir, path, interlaced=True))
        self.assertEqual(len({*outs, proxies.proxy_path(self.dir, path)}), 3)

    def test_one_that_cannot_be_made(self):
        """It is not tried again, and the other is made all the same."""
        path = self.files["MP4"]
        with mock.patch.object(proxies, "worth", return_value=False):
            self.made(kept(path), self.folder("failed"))
        self.assertEqual(proxies._wanted, {kept(path): False})
        self.made(path, self.folder("failed"))
        self.assertTrue(self.readers(self.folder("failed")).through_proxy(path, W, H, self.at(30))[1])

    def test_not_interlaced(self):
        """One proxy for both names, made once."""
        with mock.patch.object(proxies, "_work", lambda: None):
            for path in (self.colour, kept(self.colour)):
                proxies.lookup(self.dir, path, videoreader.info(path), 0)
        self.assertEqual((len(proxies._queue), list(proxies._wanted)), (1, [self.colour]))
        proxies._running[0] = False
        proxies._queue.clear()

    def test_what_the_timeline_shows_is_made_first(self):
        path = self.files["MP4"]
        clips = [self.clip(0, path, 0, 10)]
        clips[0]["media"]["keep_fields"] = True
        ranges = player.video_ranges({"tracks": [{"id": "t", "kind": "video", "clips": clips}]})
        self.assertEqual(list(ranges), [kept(path)])
        proxies.used({kept(path): [(2 * S, 3 * S)]})
        self.addCleanup(proxies._used.clear)
        job = proxies.Job(kept(path), "x.mp4", videoreader.info(kept(path)), H, (W, H))
        job.count = 9
        self.assertEqual((job.path, job.next()), (path, job.at(2 * S)))


class ExportTests(Files):
    def cuts(self, name):
        """A project of the file on and off by turns: [(first frame of the file, on)], 4 frames each."""
        at = [(30, True), (30, False), (7, True), (45, False), (61, True), (0, True), (16, False)]
        clips = []
        for i, (k, on) in enumerate(at):
            c = dict(self.clip(i, self.files[name], 0, 1), start_us=round(i * 4 * S / 25), duration_us=round(4 * S / 25), source_start_us=round(k * S / 25))
            c["media"].update({"keep_fields": True} if on else {})
            clips.append(c)
        proj = self.project(clips)
        proj["fps"] = 25.0
        return proj, at

    def check(self, name, at, got, off=2.5, both=True):
        self.assertEqual(len(got), 4 * len(at))
        for i, (y, _c) in enumerate(got):
            k, on = at[i // 4]
            k += i % 4
            if not on and not both:
                self.assertLess(comb(y.reshape(H, W)), 0.004, (name, i))
                continue
            own, other = (self.itself(name), self.want(name)) if on else (self.want(name), self.itself(name))
            far = [np.abs(np.frombuffer(b, np.uint8)[:W * H].astype(np.int16) - y.reshape(-1)).mean() for b in (own[k], other[k], *own[max(0, k - 1):k], *own[k + 1:k + 2])]
            self.assertEqual(far.index(min(far)), 0, (name, i, k, on, far))
            self.assertLess(far[0], off, (name, i, k, on))
            (self.assertGreater if on else self.assertLess)(comb(y.reshape(H, W)), 0.02 if on else 0.004, (name, i, k, on))

    def test_cuts(self):
        """The program's own renderer; the next clip opened ahead, or at the cut."""
        for name in ("MP4", "TS", "VOB"):
            for look in (startsahead.StartsAhead.look, lambda *a, **k: None):
                with self.subTest(name), mock.patch.object(startsahead.StartsAhead, "look", look), mock.patch.object(yuv, "FPS", 25):
                    proj, at = self.cuts(name)
                    self.check(name, at, yuv.planes(self.export(proj, 28)[0]))

    def test_beside_each_other(self):
        """At the same moment, one on top of the other: half of the canvas each."""
        path = self.files["MP4"]
        half = dict(transform={"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0},
                    mask={"kind": "rectangle", "cx": -0.5, "cy": 0.0, "w": 0.5, "h": 2.0, "rotation": 0.0, "feather": 0.0, "invert": False})
        clips = [dict(self.clip(i, path, 0, 1, **(half if i else {})), start_us=0, duration_us=round(6 * S / 25), source_start_us=round(30 * S / 25)) for i in (0, 1)]
        clips[1]["media"]["keep_fields"] = True
        proj = self.project(clips[:1], clips[1:])
        proj["fps"] = 25.0
        with mock.patch.object(yuv, "FPS", 25):
            got = yuv.planes(self.export(proj, 6)[0])
        sides = [sorted((comb(y.reshape(H, W)[:, :W // 2 - 8]), comb(y.reshape(H, W)[:, W // 2 + 8:]))) for y, _c in got]
        self.assertTrue(all(a < 0.004 and b > 0.02 for a, b in sides), sides)

    def test_the_command_line(self):
        proj, at = self.cuts("MP4")
        path, out = (os.path.join(self.dir, name).replace("\\", "/") for name in ("cli.kiasecut.json", "cli.mp4"))
        project.save(proj, path)
        r = subprocess.run([sys.executable, "-m", "kiasecut", "render", path, "-o", out], capture_output=True, text=True, timeout=180,
                           cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.assertTrue(os.path.exists(out), r.stderr[-2000:] + r.stdout[-2000:])
        self.check("MP4", at, yuv.planes(out)[:28], off=4)

    @unittest.skipUnless(yuv.mlt_works(), "needs MLT")
    def test_by_mlt(self):
        """MLT makes a project of nothing but cuts, and is told: the pictures are the renderer's. (Those without 不去交錯 it makes its own way,
        with no comb.)"""
        for name in ("MP4", "MKV", "ProRes"):
            with self.subTest(name):
                proj, at = self.cuts(name)
                self.assertFalse(renderexport.needs_renderer(proj))
                out = os.path.join(self.dir, "mlt.mp4").replace("\\", "/")
                with mock.patch.object(client.mltlib, "ENABLED", True):
                    xml = os.path.join(self.dir, "mlt.mlt")
                    build.build(proj, os.path.join(self.dir, "cache"), xml)
                    engine = client.EngineClient(64, 36)
                    try:
                        engine.export(xml, out, crf=8, preset="ultrafast", **{"in": 0, "out": 27})
                    finally:
                        engine.close()
                self.check("MP4", at, yuv.planes(out), off=3, both=False)          # (the pictures are the MP4's: all are made of the same ones)

    def test_what_mlt_is_told(self):
        """... only of a clip that has it, and of the file by a producer of its own."""
        def told(on):
            clips = [self.clip(i, self.files["MP4"], 10 * i, 10) for i in range(2)]
            clips[1]["media"].update({"keep_fields": True} if on else {})
            xml = os.path.join(self.dir, "told.mlt")
            build.build(self.project(clips), os.path.join(self.dir, "cache"), xml)
            with open(xml, encoding="utf-8") as fh:
                text = fh.read()
            return text.count("force_progressive"), text.count('mlt_service">avformat')
        self.assertEqual((told(False), told(True)), ((0, 1), (1, 2)))


class ClipTests(unittest.TestCase):
    """The clip's own: edits, files."""

    def setUp(self):
        self.p = project.new(320, 180, 25.0)
        track = edit.add_track(self.p, "video")
        track["clips"].append({"id": "a", "type": "video", "name": "a", "start_us": 0, "duration_us": 4 * S, "source_start_us": 0, "volume": 1.0,
                               "media": {"path": "/x/a.mp4", "width": 320, "height": 180, "duration_us": 9 * S},
                               "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}})
        self.clips = lambda: list(project.all_clips(self.p))
        self.on = lambda: [bool(c["media"].get("keep_fields")) for c in self.clips()]

    def test_split_and_copied(self):
        edit.set_keep_fields(self.p, "a", True)
        right = edit.split(self.p, "a", 2 * S)
        self.assertEqual(self.on(), [True, True])
        edit.set_keep_fields(self.p, right["id"], False)
        self.assertEqual(sorted(self.on()), [False, True], "each its own")
        edit.duplicate_clips(self.p, self.p, ["a"])
        self.assertEqual(sum(self.on()), 2)

    def test_off_leaves_nothing(self):
        before = json.dumps(self.p, sort_keys=True, default=str)
        edit.set_keep_fields(self.p, "a", True)
        edit.set_keep_fields(self.p, "a", False)
        self.assertEqual(json.dumps(self.p, sort_keys=True, default=str), before)

    def test_another_file(self):
        """Dropped on it with Alt it is a new file's clip, as with a photo that kept its look; found again elsewhere it is the same one."""
        edit.set_keep_fields(self.p, "a", True)
        relink._measure(self.p, {"/x/a.mp4": {"width": 640, "height": 360, "duration_us": 9 * S}})
        self.assertEqual(self.on(), [True])
        edit.replace_media(self.p, "a", {"kind": "video", "path": "/x/b.mp4", "name": "b", "width": 320, "height": 180, "duration_us": 9 * S, "turn": 0})
        self.assertEqual(self.on(), [False])

    def test_only_videos(self):
        self.clips()[0]["type"] = "image"
        self.assertRaises(edit.EditError, edit.set_keep_fields, self.p, "a", True)

    def test_saved_and_loaded(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        path = os.path.join(folder, "p.kiasecut.json")
        for on in (False, True):
            edit.set_keep_fields(self.p, "a", on)
            project.save(self.p, path)
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            self.assertEqual("keep_fields" in text, on)                 # (a project without it is the one an older program writes: it is off)
            self.assertGreaterEqual(json.loads(text)["version"], 23)
            self.assertLessEqual(json.loads(text)["min_reader"], 22)                    # (an older program can leave it alone)
            got = next(project.all_clips(project.load(path)))["media"]
            self.assertEqual(got.get("keep_fields", False), on)


HOME = tempfile.mkdtemp()


def tearDownModule():
    shutil.rmtree(HOME, ignore_errors=True)


@unittest.skipUnless(find_ffmpeg(), "needs ffmpeg")
class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp().replace("\\", "/")
        cls.addClassCleanup(shutil.rmtree, cls.dir, ignore_errors=True)
        cls.files = {}
        for name, flags in (("woven", ["-flags", "+ildct+ilme", "-x264-params", "tff=1"]), ("woven too", ["-flags", "+ildct+ilme", "-x264-params", "bff=1"]), ("plain", [])):
            cls.files[name] = f"{cls.dir}/{name}.mp4"
            subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25:duration=2", "-vf",
                            "setfield=tff,format=yuv420p" if flags else "format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast", *flags, cls.files[name]],
                           check=True, timeout=60)
        # a recording that is interlaced from its middle on, one that is nowhere
        ends = [f"{cls.dir}/{name}.ts" for name in ("plain", "woven")]
        for of, end in zip(("plain", "woven"), ends):
            subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-i", cls.files[of], "-c", "copy", end], check=True, timeout=60)
        cls.files["recording"], cls.files["plain recording"] = f"{cls.dir}/both.ts", ends[0]
        subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-i", "concat:" + "|".join(ends), "-c", "copy", cls.files["recording"]], check=True, timeout=60)
        for name, value in (("app_root", lambda self: HOME), ("default_library_root", lambda self: os.path.join(HOME, "Library")),
                            ("show_project_manager", lambda self, *a, **k: None)):
            p = mock.patch.object(MainWindow, name, value)
            p.start()
            cls.addClassCleanup(p.stop)

    def setUp(self):
        videoreader._info.clear()
        self.win = MainWindow()
        self.addCleanup(self.win.close)
        self.addCleanup(lambda: setattr(self.win, "dirty", False))
        self.win.relink = lambda pr: True
        self.win.cache_dir = lambda: os.path.join(self.dir, "cache")
        self.win.show()

    def pump(self, until, seconds=15):
        end = time.monotonic() + seconds
        while not until() and time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.01)
        return until()

    def open(self, *names):
        """A project with a clip of each file, one after the other: c0, c1, ..."""
        p = project.new(320, 180, 25.0)
        track = edit.add_track(p, "video")
        for i, name in enumerate(names):
            track["clips"].append({"id": f"c{i}", "type": "video", "name": f"c{i}", "start_us": i * S, "duration_us": S, "source_start_us": 0, "volume": 1.0,
                                   "media": {"path": self.files[name], "width": 320, "height": 180, "duration_us": 2 * S, "turn": 0},
                                   "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}})
        project.refresh_duration(p)
        self.win.set_project(project.link(p))

    def pick(self, *ids):
        self.win.timeline.set_selection(list(ids))
        self.pump(lambda: not any(t.name == "interlaced or not" for t in threading.enumerate()))
        for _ in range(5):
            APP.processEvents()

    @property
    def box(self):
        return self.win.inspector.widgets.get("keep_fields")

    def on(self):
        return [bool(c["media"].get("keep_fields")) for c in sorted(project.all_clips(self.win.proj), key=lambda c: c["id"])]

    def test_only_where_the_file_is_interlaced(self):
        self.open("woven", "plain", "woven too")
        for ids, there in ((["c0"], True), (["c1"], False), (["c2"], True), (["c0", "c1"], False), (["c0", "c2"], True), ([], False)):
            self.pick(*ids)
            self.assertEqual(self.box is not None, there, ids)

    def test_a_file_that_is_interlaced_in_part(self):
        """The option comes when such a picture was found, and not for a recording that has none; what was found is kept for the preview."""
        self.open("recording", "plain recording", "woven")
        kept_in = os.path.join(self.win.cache_dir(), "proxy")
        for ids, there in ((["c0"], True), (["c1"], False), (["c0", "c1"], False), (["c0", "c2"], True)):
            self.pick(*ids)
            self.assertEqual(self.box is not None, there, ids)
        self.assertEqual(len([n for n in os.listdir(kept_in) if n.startswith("fields-")]), 2)
        self.pick("c0")
        self.box.click()
        self.assertEqual(self.on(), [True, False, False])

    def test_one_thread_looks_through_a_file(self):
        """... however often it is picked meanwhile, and the interface goes on."""
        self.open("recording")
        control, clips = self.win.fields_control, list(project.all_clips(self.win.proj))
        self.pump(lambda: not control.looking)
        videoreader._info.clear()
        fieldflags._known.clear()
        go = threading.Event()
        self.addCleanup(go.set)
        with mock.patch.object(fieldflags, "_load", return_value=None), mock.patch.object(fieldflags, "look", lambda *a: go.wait(30)):
            for _ in range(3):
                control.asked.clear()
                self.assertFalse(control.shape(clips))
            self.assertEqual(sum(t.name == "interlaced or not" for t in threading.enumerate()), 1)
            go.set()
            self.assertTrue(self.pump(lambda: not control.looking))
        self.assertTrue(control.shape(clips))

    def held(self, *names):
        """The window with a project of these files, none of which is known; how each comes out waits for .set() of the event."""
        self.open(*names)
        self.pump(lambda: not self.win.fields_control.looking)
        self.pick()
        videoreader._info.clear()
        fieldflags._known.clear()
        self.win.fields_control.asked.clear()
        go, real = threading.Event(), fieldflags.look
        self.addCleanup(go.set)
        for name, value in (("_load", lambda keep: None), ("look", lambda *a: go.wait(60) and real(*a))):
            p = mock.patch.object(fieldflags, name, value)
            p.start()
            self.addCleanup(p.stop)
        return go

    def numbers(self):
        """The numbers of the form that can be typed in now."""
        return [w for w in self.win.inspector.widgets.values() if hasattr(w, "busy") and hasattr(w, "editing") and w.isVisible() and w.isEnabled()]

    def type(self, words):
        """Words are typed into the first number of the form, and not finished."""
        self.win.activateWindow()
        self.assertTrue(self.pump(self.numbers))
        spin = self.numbers()[0]
        QTest.mouseClick(spin.lineEdit(), Qt.LeftButton)
        self.assertTrue(self.pump(lambda: spin.editing and spin.hasFocus()))
        spin.lineEdit().selectAll()
        QTest.keyClicks(spin.lineEdit(), words)
        self.assertTrue(spin.busy())
        return spin

    def test_what_is_being_typed_stays(self):
        """A file found to have none changes nothing in the panel; the row of one that has some comes when the number is finished."""
        self.typed_meanwhile("recording", True)

    def test_what_is_being_typed_stays_where_there_is_no_row(self):
        self.typed_meanwhile("plain recording", False)

    def typed_meanwhile(self, name, there):
        go = self.held(name)
        self.win.timeline.set_selection(["c0"])
        spin, drawn = self.type("12"), []
        real = self.win.show_selection_props
        with mock.patch.object(self.win, "show_selection_props", lambda: drawn.append(1) or real()):
            go.set()
            self.assertTrue(self.pump(lambda: not self.win.fields_control.looking))
            for _ in range(3):                                       # (it is looked at again whether the number is finished)
                time.sleep(fields_control.LATER_MS / 1000)
                APP.processEvents()
            self.assertEqual((spin.lineEdit().text(), spin.busy(), drawn, self.box), ("12", True, [], None))
            QTest.keyClick(spin.lineEdit(), Qt.Key_Return)
            self.assertTrue(self.pump(lambda: self.box is not None or not there))
        self.assertEqual(self.box is not None, there)

    def test_one_file_does_not_keep_the_others_waiting(self):
        """... that is still being written, or is gone."""
        path = f"{self.dir}/growing.ts"
        shutil.copy(self.files["plain recording"], path)
        self.files["growing"] = path
        self.addCleanup(self.files.pop, "growing")
        self.held("growing", "recording").set()
        control, real = self.win.fields_control, videoreader.settled
        with mock.patch.object(videoreader, "settled", lambda p, folder=None: None if p == path else real(p, folder)):
            self.win.timeline.set_selection(["c0", "c1"])
            self.assertTrue(self.pump(lambda: control.looking == {path}))
            os.remove(path)
            self.assertTrue(self.pump(lambda: not control.looking))

    def test_the_interface_does_not_wait_for_ffprobe(self):
        self.open("woven")
        real, by = videoreader._probe, []
        with mock.patch.object(videoreader, "_probe", lambda path: (by.append(threading.current_thread() is threading.main_thread()), real(path))[1]):
            videoreader._info.clear()
            self.win.fields_control.asked.clear()
            self.win.fields_control.shape(list(project.all_clips(self.win.proj)))
            self.assertTrue(self.pump(lambda: videoreader.known_info(self.files["woven"])))
        self.assertNotIn(True, by)

    def test_turned_on_undone_and_off(self):
        self.open("woven", "woven")
        self.pick("c0")
        self.assertEqual((self.box.text(), self.box.checkState()), ("不去交錯", Qt.Unchecked))
        self.box.click()
        self.assertEqual((self.on(), self.box.isChecked()), ([True, False], True))
        self.win.do_undo()
        self.assertEqual((self.on(), self.box.isChecked()), ([False, False], False))
        self.win.do_redo()
        self.assertEqual(self.on(), [True, False])
        self.pick("c1")
        self.assertFalse(self.box.isChecked())

    def test_several(self):
        self.open("woven", "woven too")
        self.pick("c0")
        self.box.click()
        self.pick("c0", "c1")
        self.assertEqual(self.box.checkState(), Qt.PartiallyChecked)
        self.box.click()
        self.assertEqual((self.on(), self.box.checkState()), ([True, True], Qt.Checked))
        self.win.do_undo()
        self.assertEqual(self.on(), [True, False], "one step")

    def test_a_project_of_the_version_before(self):
        """It opens with the option off and nothing to save. Its file is kept in Backup, as at every new version: once."""
        self.open("woven")
        folder = os.path.join(self.dir, "before")
        os.makedirs(folder)
        path = os.path.join(folder, "p.kiasecut.json").replace("\\", "/")
        project.save(self.win.proj, path)
        with open(path, encoding="utf-8") as fh:
            data = dict(json.load(fh), version=22)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        with open(path, "rb") as fh:
            before = fh.read()
        for _ in range(2):
            self.win.dirty = False
            self.assertTrue(self.win.open_path(path))
            self.assertEqual((self.on(), self.win.dirty), ([False], False))
            self.assertEqual(os.listdir(os.path.join(folder, "Backup")), ["p.v22.kiasecut.json"])
        for name in (path, os.path.join(folder, "Backup", "p.v22.kiasecut.json")):
            with open(name, "rb") as fh:
                self.assertEqual(fh.read(), before)

    def test_pictures_the_interface_waits_for(self):
        """轉成路徑片段 draws the clip as the preview does, whoever draws it."""
        self.open("woven")
        path, asked = self.files["woven"], []
        with mock.patch.object(renderexport._Video, "__call__", lambda v, *a: asked.append(a[0])):
            self.win._thumb_video(kept(path), S, 320, 180)
        self.assertEqual(asked, [kept(path)])


del Interlaced, Files
if __name__ == "__main__":
    unittest.main()
