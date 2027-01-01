"""預覽存到硬碟 (framestore.py): the frames that were slow to draw are found again when the project is opened again, never for another
picture, and the frame the playhead rests on is drawn exactly."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter  # noqa: E402

from kiasecut import cachelimit, framecache, framestore, sysmem, upright  # noqa: E402
from test_framecache import S, shape, view  # noqa: E402

APP = QGuiApplication.instance() or QGuiApplication([])
KEY = (320, 180, 0.0, False)


def picture(w=320, h=180, clear=False):
    img = QImage(w, h, QImage.Format_RGBA8888_Premultiplied)
    img.fill(QColor(0, 0, 0, 0 if clear else 255))
    p = QPainter(img)
    g = QLinearGradient(0, 0, w, h)
    g.setColorAt(0, QColor(240, 30, 90))
    g.setColorAt(1, QColor(20, 90, 230))
    p.fillRect(w // 4, h // 4, w // 2, h // 2, g)
    p.end()
    return img


def pixels(img):
    im = img.convertToFormat(QImage.Format_RGBA8888_Premultiplied)
    return np.frombuffer(bytes(im.constBits()), np.uint8).reshape(im.height(), im.width(), 4).astype(int)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.cache_dir = os.path.join(self.dir, "0123456789abcdef")

    def store(self, v, generation=0):
        """A FrameStore of a program just started, showing v."""
        s, c = framestore.FrameStore(), framecache.FrameCache(1 << 30)
        s.on = True
        self.addCleanup(s.close)
        self.show(s, c, v, generation)
        return s, c

    def show(self, s, c, v, generation=0):
        c.set_view(v, generation)
        s.follow(v, c, self.cache_dir)

    def full(self, v):
        s, c = self.store(v)
        for p in range(0, 100):
            self.assertTrue(s.put(p, KEY, picture(), 0.1, 0.0))
        return s, c


class Files(Base):
    def test_a_picture_comes_back_nearly_the_same(self):
        for clear in (False, True):
            img = picture(clear=clear)
            got = framestore.unpack(framestore.pack(img, 0.25, 0.1))
            self.assertLessEqual(abs(pixels(got) - pixels(img)).max(), 12)
            self.assertTrue((pixels(got)[..., 3] == pixels(img)[..., 3]).all())
            self.assertEqual((got.format(), got.text("took"), got.text("margin")), (img.format(), "0.25", "0.1"))
            self.assertTrue(framestore.is_lossy(got))
            self.assertFalse(framestore.is_lossy(img))

    def test_a_picture_and_what_the_disk_gives_for_it_are_alike(self):
        noise = np.random.default_rng(1).integers(0, 256, (180, 320, 4), np.uint8)
        noise[..., 3] = 255
        full = QImage(noise.tobytes(), 320, 180, 1280, QImage.Format_RGBA8888_Premultiplied).copy()
        for img in (full, picture(), picture(clear=True)):
            kept = framestore.unpack(framestore.pack(img, 0.1, 0.0))
            for _ in range(50):                                      # (it read memory let go of already: another answer now and then)
                self.assertTrue(framestore.alike(img, kept))
        marked = picture()
        p = QPainter(marked)
        p.fillRect(150, 60, 12, 8, QColor(0, 255, 0))
        p.end()
        self.assertFalse(framestore.alike(marked, picture()))
        self.assertFalse(framestore.alike(picture(), picture(160, 90)))

    def test_a_damaged_file_is_no_picture(self):
        data = framestore.pack(picture(clear=True), 0.25, 0.0)
        for bad in (b"", data[:3], data[:40], data[:-1], b"XXXX" + data[4:], data[:8] + b"\0" * (len(data) - 8), data + b"1"):
            self.assertIsNone(framestore.unpack(bad))
        def headed(head, n=None):
            head = head if isinstance(head, bytes) else json.dumps(head).encode()
            return b"KCF1" + (len(head) if n is None else n).to_bytes(4, "little") + head + data[8 + int.from_bytes(data[4:8], "little"):]
        good = json.loads(data[8:8 + int.from_bytes(data[4:8], "little")])
        self.assertIsNotNone(framestore.unpack(headed(good)))
        for bad in ({k: v for k, v in good.items() if k != "margin"}, dict(good, w=float("inf")), dict(good, took=float("nan")), dict(good, w=0),
                    dict(good, margin=None), dict(good, format="x"), b"[" * 4000, [1], b"[" * 100000):
            self.assertIsNone(framestore.unpack(headed(bad)), str(bad)[:60])
        self.assertIsNone(framestore.unpack(headed(good, 1 << 31)))
        self.assertIsNotNone(framestore.unpack(data, (320, 180, 0.0, False)))
        self.assertIsNone(framestore.unpack(data, (160, 90, 0.0, False)))          # (bigger than any drawn so)
        s, _c = self.full(view())
        name = next(n for n in os.listdir(s.folder) if n.endswith("-7.frame"))
        with open(os.path.join(s.folder, name), "wb") as fh:
            fh.write(b"KCF1")
        self.assertIsNone(s.get(7, KEY))
        self.assertTrue(s.wants(7, KEY, 0.1))                        # (drawn and written again)
        self.assertNotIn(name, os.listdir(s.folder))

    def test_no_colour_beyond_its_opacity(self):
        img = QImage(320, 180, QImage.Format_RGBA8888_Premultiplied)
        img.fill(0)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor(255, 255, 255))
        p.drawEllipse(60, 20, 140, 140)
        p.end()
        a = pixels(framestore.unpack(framestore.pack(img, 0.1, 0.0)))
        self.assertTrue((a[..., :3] <= a[..., 3:]).all())

    def test_what_a_program_that_ended_left_unfinished(self):
        s, c = self.full(view())
        name = os.path.join(s.folder, sorted(os.listdir(s.folder))[0])
        for path, age in ((name + ".part", 9999), (name.replace("-0.", "-200.") + ".part", 5), (os.path.join(s.folder, "mine.part"), 9999)):
            shutil.copyfile(name, path)
            os.utime(path, (time.time() - age,) * 2)
        self.store(view())
        self.assertEqual(sorted(n for n in os.listdir(s.folder) if n.endswith(".part")),
                         sorted([os.path.basename(name).replace("-0.", "-200.") + ".part", "mine.part"]))


class Found(Base):
    def kept_after(self, change, v=None):
        v = v or view()
        self.full(v)
        w = json.loads(json.dumps(v))                                # (as saved and opened again)
        change(w)
        s, _c = self.store(w)
        return set(s.positions(KEY))

    def test_the_project_opened_again_has_them(self):
        self.assertEqual(self.kept_after(lambda w: None), set(range(100)))
        self.assertEqual(self.kept_after(lambda w: w.update(info={"time_spent": 7}, markers=[1])), set(range(100)))

    def test_in_another_run_of_the_program_they_have_the_same_names(self):
        import subprocess
        code = ("import sys, json; sys.path[:0] = %r\nimport tests\nfrom PySide6.QtGui import QGuiApplication; a = QGuiApplication([])\n"
                "from test_framecache import view\nfrom kiasecut import framecache, framestore\n"
                "c = framecache.FrameCache(1); v = view(); c.set_view(v, 5); s = framestore.FrameStore(); s.follow(v, c, '/nowhere/x')\n"
                "print(json.dumps(s.stretches))" % [sys.path[0], sys.path[1]])
        runs = [subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                               env=dict(os.environ, PYTHONHASHSEED=seed)) for seed in ("1", "2")]
        self.assertEqual(runs[0].returncode, 0, runs[0].stderr)
        self.assertEqual(runs[0].stdout, runs[1].stdout)
        self.assertGreater(len(json.loads(runs[0].stdout.splitlines()[-1])), 3)

    def test_a_changed_clip_has_none_of_its_frames(self):
        def move(w):
            w["tracks"][0]["clips"][1]["transform"]["x"] = 0.3       # b: frames 50 - 80
        self.assertEqual(self.kept_after(move), set(range(49)) | set(range(81, 100)))

    def test_another_canvas_order_or_effect_file_has_none(self):
        self.assertEqual(self.kept_after(lambda w: w.update(width=640)), set())
        shutil.rmtree(self.cache_dir)
        got = self.kept_after(lambda w: w["tracks"].reverse())
        self.assertFalse(got & set(range(0, 40)))
        s, c = self.store(view())
        with mock.patch.object(framestore, "_program", lambda: b"another"):
            other, _c = self.store(view())
            self.assertEqual(other.positions(KEY), [])

    def test_an_undo_has_them_again(self):
        s, c = self.full(view())
        w = view()
        w["tracks"][2]["clips"][0]["transform"]["x"] = 0.3
        self.show(s, c, w)
        self.assertEqual(s.positions(KEY), [])
        self.show(s, c, view())
        self.assertEqual(len(s.positions(KEY)), 100)

    def test_another_size_or_renderer_is_another_picture(self):
        s, _c = self.full(view())
        self.assertIsNotNone(s.get(5, KEY))
        for other in ((640, 360, 0.0, False), (320, 180, 0.2, False), (320, 180, 0.0, True)):
            self.assertIsNone(s.get(5, other))

    def with_file(self):
        path = os.path.join(self.dir, "photo.png")
        picture().save(path)
        v = view()
        v["tracks"][0]["clips"][0]["media"]["path"] = path           # a: frames 0 - 40
        return path, v

    def test_a_file_replaced_by_another(self):
        path, v = self.with_file()
        s, c = self.full(v)
        os.utime(path, ns=(5, 5))
        again, _c = self.store(v)
        self.assertEqual(set(again.positions(KEY)), set(range(41, 100)))
        self.assertTrue(again.wants(5, KEY, 0.1))
        self.show(s, c, v)                                           # while it runs: what is in memory may be of the old one
        self.assertFalse(s.wants(5, KEY, 0.1))
        self.assertFalse(s.put(5, KEY, picture(), 0.1, 0.0))

    def test_a_file_replaced_after_it_was_looked_up(self):
        path, v = self.with_file()
        s, _c = self.store(v)
        os.utime(path, ns=(5, 5))
        self.assertFalse(s.put(5, KEY, picture(), 0.1, 0.0))
        self.assertTrue(s.put(60, KEY, picture(), 0.1, 0.0))

    def test_a_file_that_could_not_be_read(self):
        """(a network drive away for a moment: a magenta picture stands in for it, and nothing is said)"""
        path, v = self.with_file()
        s, _c = self.store(v)
        self.addCleanup(upright.unread.discard, path)
        upright.got(path, None)
        self.assertFalse(s.put(5, KEY, picture(), 0.1, 0.0))
        self.assertTrue(s.put(60, KEY, picture(), 0.1, 0.0))

    def test_an_svg_that_shows_other_files(self):
        path, v = self.with_file()
        v["tracks"][0]["clips"][0]["media"]["path"] = svg = os.path.join(self.dir, "a.svg")
        for inside, good in (('<use href="#a"/><image href="data:x"/>', True), ('<image xlink:href="inner.png"/>', False),
                             ("<style>a{fill:url( #g )}</style>", True), ("<style>a{fill:url('#g')}</style>", True),
                             ('<a style="fill:url(&quot;#g&quot;)"/>', True), ('<image href="b.png"/>\0', False), ("<style>a{fill:url('b.png')}</style>", False)):
            with open(svg, "w") as fh:
                fh.write(f"<svg>{inside}</svg>")
            s, _c = self.store(v)
            self.assertEqual(s.wants(5, KEY, 1.0), good, inside)

    def test_a_file_inside_compounds(self):
        path, v = self.with_file()
        inner = v["tracks"][0]["clips"].pop(0)
        v["compounds"] = {"k1": {"name": "", "tracks": [{"id": "x", "kind": "video", "clips": [{"id": "in", "type": "compound", "compound_id": "k2",
                                                         "start_us": 0, "duration_us": 4 * S}]}]},
                          "k2": {"name": "", "tracks": [{"id": "y", "kind": "video", "clips": [inner]}]}}
        v["tracks"][0]["clips"].insert(0, {"id": "a", "type": "compound", "compound_id": "k1", "start_us": 0, "duration_us": 4 * S, "transform": {}})
        self.full(v)
        os.utime(path, ns=(5, 5))
        s, _c = self.store(v)
        self.assertEqual(min(s.positions(KEY)), 41)

    def test_a_clip_that_follows_others_depends_on_all_of_them(self):
        v = view()
        v["tracks"][0]["clips"][0]["expr"] = {"x": "1"}
        self.assertEqual(self.kept_after(lambda w: w["tracks"][0]["clips"][1].update(name="other"), v),
                         set(range(41, 49)) | set(range(81, 100)))

    def test_what_hears_a_sound_is_not_kept(self):
        v = view()
        v["tracks"][0]["clips"][0]["effects"] = [{"graph": {"nodes": {"1": {"type": "soundlevel"}}}}]
        s, _c = self.store(v)
        self.assertFalse(s.wants(5, KEY, 1.0))
        self.assertTrue(s.wants(60, KEY, 1.0))
        v["tracks"][0]["clips"][0]["effects"] = [{"graph": {"nodes": {"1": {"type": "soundsrc"}}}}]           # (straight into a number)
        s, _c = self.store(v)
        self.assertFalse(s.wants(5, KEY, 1.0))
        v["tracks"][0]["clips"][0]["effects"] = [{"graph": {"nodes": {}, "exposed": [{"name": "s", "type": "sound"}]}}]
        s, _c = self.store(v)
        self.assertFalse(s.wants(5, KEY, 1.0))
        for p in ({"id": "p", "sound": {"id": "x"}}, {"id": "p", "track": {"clip": "b"}}):       # (what a clip's tracking gives is told nowhere)
            v["rack"] = [p]
            s, _c = self.store(v)
            self.assertFalse(s.wants(60, KEY, 1.0))
        v = view()
        v["tracks"][0]["clips"][0]["effects"] = [{"graph": {"nodes": {"1": {"type": "filter", "ref": "builtin:nodes/names"}}}}]
        s, _c = self.store(v)
        self.assertFalse(s.wants(5, KEY, 1.0))                       # (the project's name is not in it)

        v["tracks"][0]["clips"][0]["effects"] = []                   # (words in a file's name are no nodes)
        v["tracks"][0]["clips"][0].update(name="spectrum chart.png", media={"path": os.path.join(self.dir, "viz", "waveform.png"), "width": 9, "height": 9})
        s, _c = self.store(v)
        self.assertTrue(s.wants(5, KEY, 1.0))

    def test_a_project_not_saved_yet(self):
        self.cache_dir = os.path.join(self.dir, "unsaved", "0123456789")
        s, _c = self.store(view())
        self.assertFalse(s.wants(5, KEY, 1.0))

    def test_one_frame_stands_for_a_still_stretch(self):
        v = view()
        for t in v["tracks"]:
            for c in t["clips"]:
                c["transform"]["opacity"] = 1.0
        s, c = self.store(v)
        span = c._span(85)
        s.put(85, KEY, picture(), 0.1, 0.0)
        self.assertTrue(s.has(90, KEY, span))
        self.assertIsNotNone(s.get(90, KEY, span))
        self.assertFalse(s.wants(90, KEY, 0.1, span))
        self.assertLessEqual({85, 90}, set(s.positions(KEY, c.still)))
        self.assertFalse(s.has(60, KEY, c._span(60)))


class Room(Base):
    def test_only_slow_frames_and_only_when_on(self):
        s, _c = self.store(view())
        self.assertFalse(s.wants(5, KEY, framestore.SLOW_S / 2))
        self.assertFalse(s.wants(5, KEY, None))
        self.assertTrue(s.wants(5, KEY, framestore.SLOW_S))
        s.on = False
        self.assertFalse(s.wants(5, KEY, 1.0))
        self.assertIsNone(s.get(5, KEY))

    def test_frames_of_other_states_go_for_new_ones_then_nothing_more_is_written(self):
        one = len(framestore.pack(picture(), 0.1, 0.0))
        s, c = self.store(view())
        with mock.patch.object(cachelimit, "limit_bytes", round(one * 10.5 / framestore.SHARE)):
            for p in range(8):
                self.assertTrue(s.put(p, KEY, picture(), 0.1, 0.0))
            w = view()
            w["width"] = 640
            self.show(s, c, w)
            for p in range(10):
                self.assertTrue(s.put(p, KEY, picture(), 0.1, 0.0))
            self.assertFalse(s.put(10, KEY, picture(), 0.1, 0.0))
            self.assertEqual((s.error, s.stopped), ("full", True))
            s.error = None
            w = view()
            w["width"] = 960                                         # (another state: what was kept can go)
            self.show(s, c, w)
            for p in range(10):
                self.assertTrue(s.put(p, KEY, picture(), 0.1, 0.0))
            self.assertFalse(s.put(10, KEY, picture(), 0.1, 0.0))
            self.assertIsNone(s.error)                               # (said once)
        self.assertEqual(sorted(s.positions(KEY)), list(range(10)))
        names = [n for n in os.listdir(s.folder)]
        self.assertEqual(s.bytes, sum(os.path.getsize(os.path.join(s.folder, n)) for n in names))

    def test_clear_deletes_its_own_files_alone(self):
        s, _c = self.full(view())
        mine = os.path.join(s.folder, "holiday-5.frame")
        with open(mine, "w") as fh:
            fh.write("x")
        s.clear()
        self.assertEqual(os.listdir(s.folder), ["holiday-5.frame"])
        self.assertEqual((s.index, s.bytes), ({}, 0))

    def test_a_folder_that_cannot_be_written_is_said_once(self):
        with open(self.cache_dir, "w") as fh:                        # (a file where the folder should be)
            fh.write("x")
        s, _c = self.store(view())
        self.assertFalse(s.put(5, KEY, picture(), 0.1, 0.0))
        self.assertIsInstance(s.error, OSError)
        self.assertFalse(s.wants(5, KEY, 1.0))

    def test_counted_in_the_limit_of_the_caches(self):
        s, _c = self.full(view())
        self.assertIn(framestore.KIND, cachelimit.KINDS)
        self.assertEqual(cachelimit.total(self.dir), s.bytes)

    def test_read_ahead(self):
        s, _c = self.full(view())
        s.ahead([(6, None), (7, None)], KEY)
        self.assertEqual(len(s._reading), 2)
        self.assertIsNotNone(s.get(6, KEY))
        s.ahead([(7, None), (8, None)], KEY)
        self.assertEqual(len(s._reading), 2)
        s.ahead([], KEY)
        self.assertEqual(len(s._reading), 0)


class Player(Base):
    """The player's worker: what it drew is on disk; opened again it shows that at once and then draws the frame it rests on."""

    def run_worker(self, v, seek, until, disk=True, act=None):
        from kiasecut import gpu
        from kiasecut.ui import player
        self.shown, self.bars, errs = [], [], []
        w, th = player.Worker(), player.QThread()
        w.moveToThread(th)
        th.started.connect(w.run)
        w.cacheChanged.connect(self.bars.append, player.Qt.DirectConnection)
        w.frameReady.connect(lambda img, pos: self.shown.append((pos, framestore.is_lossy(img), pixels(img))), player.Qt.DirectConnection)
        w.failed.connect(errs.append, player.Qt.DirectConnection)
        w.set_render_width(160)
        w.set_cache(True, True, 0.05, disk)
        w.set_view(v, self.cache_dir)
        w.request_seek(seek)
        with mock.patch.object(sysmem, "available", lambda: (64 << 30, 128 << 30)), mock.patch.object(gpu, "enabled", False), \
                mock.patch.object(framestore, "SLOW_S", 0.0):
            th.start()
            try:
                self.wait(until, lambda: (self.bars[-3:], [s[:2] for s in self.shown], errs))
                if act:
                    act(w)
            finally:
                w.stop()
                th.quit()
                self.assertTrue(th.wait(10000))
        self.assertEqual(errs, [])
        return w

    def wait(self, until, what):
        end = time.monotonic() + 40
        while not until():
            if time.monotonic() > end:
                self.fail(f"waited in vain: {what()}")
            time.sleep(0.01)

    def files(self):
        folder = os.path.join(self.cache_dir, framestore.KIND)
        return os.listdir(folder) if os.path.isdir(folder) else []

    def test_opened_again(self):
        self.run_worker(view(), 80, lambda: self.bars and self.bars[-1] == [(80, 100)] and len(self.files()) == 20)
        exact = self.shown[-1]
        self.assertFalse(exact[1])
        self.assertFalse([n for n in self.files() if n.endswith(".part")])
        # opened again: what is on disk is green and shown at once, then the frame itself
        self.run_worker(view(), 80, lambda: len(self.shown) >= 2)
        self.assertIn([(80, 100)], self.bars)
        self.assertEqual([s[:2] for s in self.shown[:2]], [(80, True), (80, False)])
        self.assertTrue((self.shown[1][2] == exact[2]).all())

    def test_a_still_stretch_is_drawn_exactly_once(self):
        v = view()
        for t in v["tracks"]:
            for c in t["clips"]:
                c["transform"]["opacity"] = 1.0
        self.run_worker(v, 85, lambda: len(self.files()) >= 1)

        def seek(w):
            w.request_seek(95)
            self.wait(lambda: self.shown[-1][0] == 95, lambda: [s[:2] for s in self.shown])
        self.run_worker(v, 88, lambda: len(self.shown) >= 2, act=seek)
        self.assertEqual([s[:2] for s in self.shown], [(88, True), (88, False), (95, False)])

    def test_played_from_the_disk_and_stopped(self):
        self.run_worker(view(), 80, lambda: len(self.files()) == 20)

        def play(w):
            w.set_playing(True)
            self.wait(lambda: self.shown[-1][0] >= 90, lambda: [s[:2] for s in self.shown])
            w.set_playing(False)
            self.wait(lambda: not self.shown[-1][1], lambda: [s[:2] for s in self.shown])
        self.run_worker(view(), 80, lambda: len(self.shown) >= 2, act=play)
        self.assertTrue(any(s[1] for s in self.shown[2:-1]))
        self.assertEqual(self.shown[-1][0], self.shown[-2][0])       # (where it stopped, itself)

    def test_a_wrong_picture_on_the_disk_goes_with_those_drawn_with_it(self):
        self.run_worker(view(), 80, lambda: len(self.files()) == 20)
        folder = os.path.join(self.cache_dir, framestore.KIND)
        for n in self.files():
            with open(os.path.join(folder, n), "rb") as fh:
                img = framestore.unpack(fh.read())
            img.fill(QColor(0, 255, 0))
            with open(os.path.join(folder, n), "wb") as fh:
                fh.write(framestore.pack(img, 0.1, 0.0))
        self.run_worker(view(), 80, lambda: len(self.shown) >= 2 and len(self.files()) == 20 and self.bars and self.bars[-1] == [(80, 100)]
                        and not any(self.green(n) for n in self.files()))
        self.assertEqual([s[:2] for s in self.shown], [(80, True), (80, False)])

    def green(self, name):
        try:
            with open(os.path.join(self.cache_dir, framestore.KIND, name), "rb") as fh:
                img = framestore.unpack(fh.read())
        except FileNotFoundError:
            return True
        return img is None or (pixels(img)[..., 1] > 200).all()

    def test_cleared(self):
        self.run_worker(view(), 80, lambda: len(self.files()) == 20)
        self.assertEqual(len(self.files()), 20)

        def clear(w):
            with mock.patch.object(w.store, "put", return_value=False):
                w.clear_cache()
                self.wait(lambda: not self.files(), self.files)
        self.run_worker(view(), 80, lambda: len(self.shown) >= 2, act=clear)

    def test_off(self):
        self.run_worker(view(), 80, lambda: self.bars and self.bars[-1] == [(80, 100)], disk=False)
        self.assertEqual(self.files(), [])


if __name__ == "__main__":
    unittest.main()
