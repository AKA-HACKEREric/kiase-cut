"""KiaseLive (kiaselive/): the memory shared with the OBS plugin, which frame is drawn next, and the pictures of the helper."""
import ctypes as C
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QPushButton  # noqa: E402

from kiasecut import edit, lfo, project  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from kiaselive import editor, scenes, show, wire  # noqa: E402
from test_compound_mask import HAVE_GL  # noqa: E402
from test_edit import clip  # noqa: E402
from tools import live_testscene as scene  # noqa: E402

APP = QApplication.instance() or QApplication([])
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class WireTests(unittest.TestCase):
    def test_the_c_header_says_the_same(self):
        with open(os.path.join(ROOT, "kiaselive", "plugin", "wire.h"), encoding="utf-8") as fh:
            text = fh.read()
        for name, value in (("VERSION", wire.VERSION), ("SLOTS", wire.SLOTS), ("LEAD", wire.LEAD), ("PIXELS", wire.PIXELS)):
            self.assertEqual(int(re.search(rf"#define KLV_{name} (\d+)", text)[1]), value, name)
        self.assertEqual(int(re.search(r"#define KLV_MAGIC (0x\w+)u", text)[1], 16), wire.MAGIC)
        found = re.findall(r"offsetof\(struct klv_header, (\w+)\) == (\d+)", text)       # (the compiler holds the C side to these)
        self.assertGreaterEqual(len(found), 5)
        for field, at in found:
            self.assertEqual(getattr(wire.Header, field).offset, int(at), field)
        self.assertGreaterEqual(wire.SLOTS, wire.LEAD + 2)

    def test_pictures_arrive_whole(self):
        w = wire.Wire(create=(8, 4, 60, 1))
        try:
            self.assertIsNone(w.newest(100))
            for f in range(10):
                w.publish(f, lambda out, f=f: C.memset(out, f, 8 * 4 * 4))
            slot, frame = w.newest(8)
            self.assertEqual(frame, 8)                                      # (9 is drawn already, but its time has not come)
            self.assertEqual(C.string_at(w.pixels(slot), 8 * 4 * 4), bytes([8]) * 128)
            w.head.slot[slot].seq += 1                                      # being written: the one before it is taken
            self.assertEqual(w.newest(8)[1], 7)
            w.publish(8, lambda out: None)                                  # (a helper that died there: the next one's number is even again)
            self.assertEqual(w.head.slot[slot].seq % 2, 0)
            w.head.start = 20                                               # it began again: nothing of the run before is shown
            self.assertIsNone(w.newest(100))
        finally:
            w.close(unlink=True)

    def test_which_frame_next(self):
        L = wire.LEAD
        self.assertIsNone(wire.next_frame(-1, -1, 0.3))                     # hidden
        self.assertIsNone(wire.next_frame(50, 50, 0.3))                     # all drawn
        self.assertEqual(wire.next_frame(50, 51, 0.3), 51)
        self.assertEqual(wire.next_frame(50, 50 + L - 1, 0.3), 51)          # a short hitch: none left out
        self.assertEqual(wire.next_frame(50, 90, 0.3), 90 - L + 1)          # a long one: on from now
        self.assertEqual(wire.next_frame(50, 90, 2.5), 90 - L + 3)          # too heavy: one that can be ready in time
        self.assertEqual(wire.next_frame(50, 90, 50), 90)


class SceneCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.path = os.path.join(cls.tmp.name, "live.kiasecut.json")
        project.save(scene.build(cls.tmp.name), cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


@unittest.skipUnless(HAVE_GL, "no OpenGL")
class ShowTests(SceneCase):
    def show(self, w=1920, h=1080, **ask):
        s = show.Show({"project": self.path, "compound": "直播測試", **ask}, w, h, 60.0)
        self.addCleanup(s.close)
        s.draw(0)                                        # (from its first picture on it has the content)
        return s

    def test_the_picture_is_kiasecuts_and_see_through(self):
        s = self.show()
        for n in (0, 100):
            img = s.renderer.render(s.content.view, n, s.content.w, s.content.h, alpha=True)
            want = np.frombuffer(img.constBits(), np.uint8).reshape(1080, 1920, 4)
            got = s.draw(n)
            self.assertTrue(np.array_equal(got, want))
        self.assertEqual(got[100, 100].tolist(), [0, 0, 0, 0])
        self.assertAlmostEqual(int(got[300, 400, 3]), 255 * scene.PANEL_ALPHA, delta=1)
        self.assertEqual(got[scene.ROW, scene.LEFT + scene.STEP * 100].tolist(), [255] * 4)

    def test_several_under_way_come_back_in_order(self):
        s = self.show()
        tickets = [(n, s.start(n)) for n in (10, 20, 30)]
        out = np.empty((1080, 1920, 4), np.uint8)
        for n, t in tickets:
            s.finish(t, out)
            self.assertEqual(int(out[scene.ROW, scene.LEFT + scene.STEP * n, 3]), 255)
            self.assertEqual(int(out[scene.ROW, scene.LEFT + scene.STEP * n + scene.BLOCK, 3]), 0)

    def test_another_shape_is_fitted_in_whole(self):
        a = self.show(1000, 1000).draw(0)
        self.assertEqual(int(a[:200].sum()), 0)
        self.assertGreater(int(a[219 + 156, 208, 3]), 100)                  # the panel (400, 300), at 1000 / 1920

    def test_it_loops_or_stays_at_its_end(self):
        self.assertEqual(self.show().frame_at(365), 5)
        self.assertEqual(self.show(loop=False).frame_at(365), 359)

    def test_an_unknown_name_says_which_there_are(self):
        self.assertIn("直播測試", self.show(compound="沒有這個").trouble)


@unittest.skipUnless(HAVE_GL, "no OpenGL")
class HelperTests(SceneCase):
    """The helper as a program, with this test in the plugin's place."""

    def start(self, **ask):
        w = wire.Wire(create=(640, 360, 60, 1))
        w.head.request = json.dumps({"project": self.path, "compound": "直播測試", **ask}).encode()
        cmd = [sys.executable, "-X", "utf8", "-m", "kiaselive.helper", "--map", w.mem.name, "--parent", str(os.getpid())]
        if sys.platform == "win32":
            k = C.WinDLL("kernel32")
            k.CreateEventW.restype = C.c_void_p
            k.CreateEventW.argtypes = [C.c_void_p, C.c_int, C.c_int, C.c_wchar_p]
            k.SetEvent.argtypes = k.CloseHandle.argtypes = [C.c_void_p]
            name = f"KiaseLive-test-{os.getpid()}-{id(w)}"
            event = k.CreateEventW(None, 0, 0, name)
            p = subprocess.Popen(cmd + ["--event", name], cwd=ROOT, stderr=subprocess.DEVNULL)
            poke, shut = (lambda: k.SetEvent(event)), (lambda: k.CloseHandle(event))
        else:                                                               # (a pipe as its input: plugin/plat.h)
            read, write = os.pipe()
            p = subprocess.Popen(cmd + ["--event", "stdin"], cwd=ROOT, stdin=read, stderr=subprocess.DEVNULL)
            os.close(read)
            self.gone = lambda: os.close(write)
            poke, shut = (lambda: os.write(write, b"1")), (lambda: None)

        def end():
            p.kill()
            p.wait()
            shut()
            w.close(unlink=True)
        self.addCleanup(end)
        return w, p, poke

    def until(self, true, seconds=60):
        end = time.time() + seconds
        while not true():
            self.assertLess(time.time(), end, "waited too long")
            time.sleep(0.01)

    def test_it_draws_what_is_wanted(self):
        w, p, poke = self.start()
        self.until(lambda: w.head.state != wire.STARTING)
        self.assertEqual(w.head.state, wire.READY, w.head.message.decode())
        w.head.start = w.head.want = 100                                    # (as the plugin begins: its lead ahead of what is on screen)
        poke()
        self.until(lambda: w.newest(200))
        w.head.want = 100 + 1
        poke()
        self.until(lambda: w.newest(200)[1] == 101)
        slot, _ = w.newest(100)
        a = np.frombuffer(C.string_at(w.pixels(slot), 640 * 360 * 4), np.uint8).reshape(360, 640, 4)
        self.assertEqual(int(a[scene.ROW // 3, scene.LEFT // 3, 3]), 255)    # frame 100 is the content's first
        self.assertIsNone(p.poll())

    def test_it_says_why_it_cannot_and_goes_on(self):
        w, p, _poke = self.start(compound="沒有這個")
        self.until(lambda: "沒有這個" in w.head.message.decode())
        self.until(lambda: w.head.state == wire.READY)                      # (the scene may still be made: it keeps looking)
        self.assertIsNone(p.poll())

    @unittest.skipIf(sys.platform == "win32", "there it waits for OBS's process")
    def test_it_ends_when_obs_is_gone(self):
        w, p, _poke = self.start()
        self.until(lambda: w.head.state == wire.READY)
        self.gone()
        self.assertEqual(p.wait(30), 0)
        self.assertTrue(os.path.exists("/dev/shm/" + w.mem.name), "the memory is the plugin's: the helper leaves it")


class LiveUpdateTests(unittest.TestCase):
    """The editor's window (not on the screen) and what a source shows of its project."""

    @classmethod
    def setUpClass(cls):
        from kiaselive.window import LiveWindow
        cls.dir = tempfile.mkdtemp()
        cls.path = os.path.join(cls.dir, "場景集合", "場景集合.kiasecut.json")
        cls.ask = {"project": cls.path, "scene": "live1", "name": "開台畫面", "width": 640, "height": 360, "fps": 60.0}
        cls.win = LiveWindow()

    @classmethod
    def tearDownClass(cls):
        cls.win.close()
        cls.win.deleteLater()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def pump(self, true, seconds=10):
        end = time.time() + seconds
        while not true():
            self.assertLess(time.time(), end, "waited too long")
            APP.processEvents()
            time.sleep(0.005)

    def alpha(self, s):
        """How much of the next frame is not see-through."""
        out = bytearray(640 * 360 * 4)
        s.finish(s.start(0), out)
        return sum(out[3::4])

    def test_a_scene_is_made_edited_and_shown(self):
        s = show.Show({"project": self.path, "compound": "live1"}, 640, 360, 60.0)      # (OBS may ask before the project is there)
        self.addCleanup(s.close)
        self.assertTrue(s.trouble)
        self.assertEqual(self.alpha(s), 0)
        w = self.win
        w.show_scene(self.ask)
        self.assertEqual((w.current_tab(), w.proj["width"], w.proj["fps"]), ("cmp:live1", 640, 60.0))
        self.assertTrue(s.look())
        self.assertEqual((s.trouble, self.alpha(s)), ("", 0))

        w.do_text()                                      # an edit is on its way by itself
        self.assertTrue(w.dirty)
        self.pump(lambda: not w.dirty)
        self.assertTrue(s.look())
        self.assertFalse(s.look())                       # (read once for each writing)
        self.assertGreater(self.alpha(s), 0)
        w.do_undo()
        self.pump(lambda: not w.dirty)
        s.look()
        self.assertEqual(self.alpha(s), 0)

        w.show_scene(dict(self.ask, scene="live2", name="第二個"))        # another source of the same collection
        self.assertEqual(w.current_tab(), "cmp:live2")
        self.pump(lambda: not w.dirty)
        with open(os.path.join(os.path.dirname(self.path), scenes.INDEX), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["scenes"], [{"id": "live1", "name": "開台畫面"}, {"id": "live2", "name": "第二個"}])

    def test_the_window_is_for_layers(self):
        w = self.win
        w.show_scene(self.ask)
        self.assertTrue(w.editing_static() and w.retouch_open)
        w.set_page(0)
        self.assertTrue(w.retouch_open)
        self.assertFalse(w.panels.docks["timeline"].isVisibleTo(w))
        self.assertTrue(w.panels.docks["layers"].isVisibleTo(w))
        self.assertNotIn("轉為元件", [b.text() for b in w.layers.findChildren(QPushButton)])

    def test_what_has_time_can_only_be_looked_at(self):
        w = self.win
        w.show_scene(self.ask)
        w.apply("新增文字", edit.add_text, 0)
        self.assertFalse(w.layers.read_only)
        plain = {"name": "plain", "width": 640, "height": 360, "duration_us": 1_000_000,
                 "tracks": [{"id": "pt", "kind": "video", "name": "", "clips": [clip("p1", 0, 1_000_000)]}]}
        w.apply_root("新增複合片段", lambda root: root["compounds"].update(timed=plain, timedcomp=dict(plain, name="c", component=True, params=[])))
        for ref in (w.proj["active_timeline"], "timed", "timedcomp"):          # (where Esc from a scene goes; a layer that is one, gone into)
            with self.subTest(ref=ref):
                w.open_in_tab(self.ask["scene"])
                w.leave_compound() if ref == w.proj["active_timeline"] else w.open_in_tab(ref)
                self.assertFalse(w.editing_static())
                self.assertTrue(w.layers.list.isVisibleTo(w))
                self.assertEqual(w.panels.docks["layers"].stack.currentIndex(), 0)       # (not the note)
                self.assertTrue(w.layers.read_only)
                self.assertEqual(w.layers.params_box.isVisibleTo(w), ref == "timedcomp")
                was = len(w.history.undo_stack)
                self.assertIsNone(w.apply("新增文字", edit.add_text, 0))
                self.assertEqual(len(w.history.undo_stack), was)
        w.show_scene(dict(self.ask, scene="live3", name="第三個"))              # (OBS asks for another scene from there)
        self.assertEqual(w.current_tab(), "cmp:live3")
        self.assertIsNotNone(w.apply("新增文字", edit.add_text, 0))

    def test_the_compound_list_has_scenes_only(self):
        w = self.win
        w.show_scene(self.ask)
        w.apply_root("新增複合片段", lambda root: root["compounds"].update(
            plain={"name": "plain", "width": 640, "height": 360, "duration_us": 1_000_000, "tracks": []}))
        listed = [it.data(0, Qt.UserRole)[1] for it in w.compounds._items()]
        self.assertIn(self.ask["scene"], listed)
        self.assertEqual([k for k in listed if not w.proj["compounds"][k].get("static")], [])
        menu = QMenu()
        w.compounds._create_actions(menu)
        self.assertEqual([a.text() for a in menu.actions()], ["新增靜態複合片段", "新增靜態元件"])

    def scene(self, name, layers, fps=60.0, **more):
        """A project of one scene with these clips, each on a track of its own."""
        path = os.path.join(self.dir, name, name + ".kiasecut.json")
        scenes.create(path, "live1", name, 640, 360, fps)
        p = project.load(path)
        p["compounds"]["live1"]["tracks"] = [{"id": f"t{i}", "kind": "video", "name": "", "clips": [c]} for i, c in enumerate(layers)]
        p["compounds"]["live1"].update(more)
        project.save(p, path)
        s = show.Show({"project": path, "compound": "live1"}, 640, 360, fps)
        self.addCleanup(s.close)
        return path, s

    def test_what_does_not_move_is_drawn_once(self):
        _path, s = self.scene("still", [clip("a", 0, 16667, type="image", media=self.picture())])
        first = s.draw(0)
        self.assertTrue(first[..., 3].any())
        s.renderer.gl_tracks = s.renderer.render = None      # (nothing is drawn any more)
        self.assertTrue(np.array_equal(first, s.draw(12345)))

    def test_an_lfo_moves_and_never_ends(self):
        c = clip("a", 0, 16667, type="image", media=self.picture())
        c["expr"] = {"transform.x": lfo.make(rate=0.5, amp=0.25)}
        _path, s = self.scene("moving", [c])
        at = lambda n: float(np.flatnonzero(s.draw(n)[180, :, 3]).mean())        # noqa: E731
        self.assertAlmostEqual(at(0), 320, delta=2)
        self.assertGreater(at(30), 380)                      # (a quarter of its two seconds)
        self.assertLess(at(90), 260)
        self.assertGreater(at(30 + 120 * 60 * 60 * 5), 380)  # (hours later: ten hours of it)

    def picture(self):
        path = os.path.join(self.dir, "p.png").replace("\\", "/")
        im = QImage(100, 100, QImage.Format_ARGB32_Premultiplied)
        im.fill(QColor("red"))
        im.save(path)
        return {"path": path, "width": 100, "height": 100}

    def test_a_clock_is_drawn_when_its_words_change(self):
        from kiasecut.nodegraph import valuenodes                    # noqa: F401
        path, s = self.scene("clock", [clip("a", 0, 16667, type="image", media=self.picture())])
        p = project.load(path)
        for source, y in (("clock", 0.35), ("elapsed", -0.35)):
            edit.add_time(p["compounds"]["live1"], 0, source)["transform"]["y"] = y
        project.save(p, path)
        s.look()
        noon = time.mktime((2026, 12, 23, 12, 0, 0, 0, 0, -1))
        drawn = []
        for name in ("gl_tracks", "render"):
            real = getattr(s.renderer, name, None)
            if real:
                setattr(s.renderer, name, lambda *a, real=real, **k: (drawn.append(1), real(*a, **k))[1])
        top, under = (lambda a: a[:120].copy()), (lambda a: a[240:].copy())
        first = s.draw(0, noon)
        self.assertTrue(top(first)[..., 3].any() and under(first)[..., 3].any())
        n = len(drawn)
        for f in range(1, 60):                               # (a second in which neither says anything else)
            self.assertTrue(np.array_equal(s.draw(f, noon + 0.01 * f), first))
        self.assertEqual(len(drawn), n)
        later = s.draw(59, noon + 1)                         # the clock's second
        self.assertFalse(np.array_equal(top(later), top(first)))
        self.assertTrue(np.array_equal(under(later), under(first)))
        more = s.draw(60, noon + 1.5)                        # the scene's
        self.assertTrue(np.array_equal(top(more), top(later)))
        self.assertFalse(np.array_equal(under(more), under(first)))
        self.assertEqual(s.content.said, ("12:00:01", "00:00:01"))
        self.assertTrue(np.array_equal(s.draw(0, noon), first))                # (begun again)

    def test_a_clock_taken_apart_by_a_node(self):
        from test_time_split import made
        layer = next(project.all_tracks(made()[0]["tracks"]))["clips"][0]
        _path, s = self.scene("split", [layer])
        noon = time.mktime((2026, 12, 23, 12, 0, 0, 0, 0, -1))
        first = s.draw(0, noon)
        self.assertTrue(first[..., 3].any())
        self.assertFalse(s.content.still)
        self.assertTrue(np.array_equal(s.draw(30, noon + 0.5), first))
        self.assertFalse(np.array_equal(s.draw(60, noon + 1), first))
        self.assertTrue(np.array_equal(s.draw(0, noon), first))

    def test_the_clock_of_a_frame_is_when_it_is_seen(self):
        at = show.SeenAt(100.0)
        with mock.patch.object(show.time, "time", side_effect=[1000.0, 1000.013, 1000.02, 1005.0]):
            a = at(50, 50)
            self.assertAlmostEqual(a, 1000.0 + wire.LEAD / 100)
            self.assertAlmostEqual(at(51, 51) - a, 0.01)     # (woken 3 ms late: as even as the frames)
            self.assertAlmostEqual(at(52, 52) - a, 0.02)
            self.assertAlmostEqual(at(53, 53), 1005.0 + wire.LEAD / 100)       # the computer's clock was set

    def test_a_time_in_the_editor(self):
        w = self.win
        w.show_scene(dict(self.ask, scene="time", name="時間"))
        w.inspector.set_mode("params") if hasattr(w.inspector, "set_mode") else None
        w.do_time("elapsed")
        cid = w.timeline.selected_id
        c = edit.find(w.container(), cid)[1]
        self.assertEqual((project.clip_name(c), c["text"]["content"]), ("持續時間", "{時間}"))
        v = w.snapshot()
        self.assertEqual((v["live"], v["live_fps"]), (True, 10.0))
        got = []
        for sig in (w.player.worker.frameReady, w.player.worker.textureReady):
            fn = lambda *_a: got.append(1)                   # noqa: E731
            sig.connect(fn)
            self.addCleanup(sig.disconnect, fn)
        end = time.time() + 1
        self.pump(lambda: time.time() > end)
        self.assertTrue(5 <= len(got) <= 14, len(got))
        src = w.inspector.widgets[("tvar:時間", "source")]
        self.assertEqual([src.itemData(i) for i in range(src.count())], ["", "elapsed", "clock"])
        src.setCurrentIndex(2)
        src.activated.emit(2)
        fmt = w.inspector.widgets[("tvar:時間", "format")]
        fmt.setCurrentIndex(1)
        fmt.activated.emit(1)
        held = edit.find(w.container(), cid)[1]["text"]["vars"][0]
        self.assertEqual((held["source"], held["format"]), ("clock", "HH:mm"))
        w.on_text_var([cid], "set", ("時間", {"fmt": "ss.S"}))
        self.assertIsNone(w.snapshot()["live_fps"])
        self.pump(lambda: not w.dirty)

    def test_another_scene_is_asked_for_while_it_runs(self):
        path, s = self.scene("two", [clip("a", 0, 16667, type="image", media=self.picture())])
        self.assertTrue(s.draw(0).any())
        p = project.load(path)
        scenes.ready(p, "live2", "b")
        project.save(p, path)
        s.look()
        s.ask({"project": path, "compound": "live2"})
        self.assertTrue(s.draw(1).any())                     # (until it has been read)
        s.look()
        self.assertFalse(s.draw(2).any())

    def test_the_editors_picture_runs_by_itself(self):
        w = self.win
        w.show_scene(self.ask)
        w.show()
        self.addCleanup(w.hide)
        got = []
        worker = w.player.worker
        for sig in (worker.frameReady, worker.textureReady):
            fn = lambda _f, pos: got.append((time.monotonic(), pos))        # noqa: E731
            sig.connect(fn)
            self.addCleanup(sig.disconnect, fn)
        w.do_text()
        self.pump(lambda: got and not w.dirty)
        self.assertNotIn("live", w.snapshot())               # nothing moves: drawn when something changes
        got.clear()
        end = time.time() + 0.4
        self.pump(lambda: time.time() > end)
        self.assertLessEqual(len(got), 1)
        cid = w.timeline.selected_id
        w.apply("效果", edit.put_effect, cid, "builtin:scroll")
        w.apply("效果", lambda lvl: edit.find(lvl, cid)[1]["effects"][0]["params"].update(speed_x=100.0))
        self.assertTrue(w.snapshot()["live"])
        self.pump(lambda: len(got) > 30)
        self.assertEqual({pos for _t, pos in got}, {0})      # (the playhead stays: what is edited is not a keyframe)
        self.assertEqual((w.pos, worker.playing), (0, False))
        self.assertGreater(29 / (got[-1][0] - got[-30][0]), 25)
        worker.set_live(False)                               # (as when the window is minimised)
        end = time.time() + 0.2
        self.pump(lambda: time.time() > end)
        got.clear()
        end = time.time() + 0.3
        self.pump(lambda: time.time() > end)
        self.assertEqual(got, [])
        worker.set_live(True)
        self.pump(lambda: len(got) > 3)
        w.do_undo()
        w.do_undo()
        w.do_undo()
        self.pump(lambda: not w.dirty)

    def test_a_timeline_scene_becomes_layers(self):
        a, b = (clip(k, 0, 3000000, type="image", media=self.picture()) for k in "ab")
        path, _s = self.scene("old", [a, b], fit=True, static=False, duration_us=3000000)
        p = project.load(path)
        edit.open_timeline(p, "live1")
        self.assertTrue(scenes.ready(p, "live1", "old"))
        comp = p["compounds"]["live1"]
        self.assertTrue(comp["static"] and "fit" not in comp and p["active_timeline"] != "live1")
        self.assertEqual([c["id"] for t in comp["tracks"] for c in t["clips"]], ["a", "b"])
        self.assertEqual(scenes.listed(p), [("live1", "old")])
        self.assertFalse(scenes.ready(p, "live1", "old"))
        later = scenes.new_scene("x", 640, 360)              # clips one after the other: nothing is thrown away
        later.update(fit=True, static=False, tracks=[{"id": "t0", "kind": "video", "name": "", "clips": [clip("c", 0, 1000000), clip("d", 1000000, 1000000)]}])
        p["compounds"]["x"] = later
        self.assertFalse(scenes.ready(p, "x", "x"))
        self.assertEqual(len(later["tracks"][0]["clips"]), 2)

    def test_a_file_that_cannot_be_read_leaves_the_picture(self):
        path = os.path.join(self.dir, "b.kiasecut.json")
        scenes.create(path, "live1", "a", 640, 360, 60.0)
        s = show.Show({"project": path, "compound": "live1"}, 640, 360, 60.0)
        self.addCleanup(s.close)
        self.alpha(s)
        kept = s.content
        with open(path, "w") as fh:
            fh.write("{")
        self.assertTrue(s.look())
        self.assertTrue(s.trouble)
        self.alpha(s)
        self.assertIs(s.content, kept)

    def test_kiasecuts_own_panels_are_left_alone(self):
        s, theirs = self.win.settings(), MainWindow.settings(self.win)
        before = theirs.value("layout"), theirs.value("recent")
        s.setValue("layout", "builtin:x")
        self.addCleanup(s.remove, "layout")
        self.win.remember("x")
        self.assertEqual((theirs.value("layout"), theirs.value("recent")), before)
        self.assertEqual(s.value("layout"), "builtin:x")
        s.setValue("language", "zh-TW")                  # (what is about the person, not the window, is the same in both)
        self.assertEqual(theirs.value("language"), "zh-TW")

    def test_one_editor_for_a_project(self):
        lock = editor.claim("somewhere.json")
        self.assertTrue(lock)
        self.assertIsNone(editor.claim("somewhere.json"))
        lock.close()
        editor.claim("somewhere.json").close()
        self.win.serve(self.path)
        said = []
        self.win.show_scene, keep = said.append, self.win.show_scene
        self.addCleanup(setattr, self.win, "show_scene", keep)
        got = []
        t = threading.Thread(target=lambda: got.append(editor.hand_over(dict(self.ask, scene="live2"))))
        t.start()
        self.pump(lambda: got and said)
        t.join()
        self.assertEqual((got, said[0]["scene"]), ([True], "live2"))
        self.assertFalse(editor.hand_over(dict(self.ask, project="nobody.json")))


if __name__ == "__main__":
    unittest.main()
