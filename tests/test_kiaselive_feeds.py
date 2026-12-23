"""OBS 物件: OBS's own sources in KiaseLive's scenes (kiaselive/feeds.py, kiasecut/livepicture.py), with a stand-in for the plugin."""
import ctypes as C
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from multiprocessing import shared_memory

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from kiasecut import assets, edit, glrender, library, livepicture, project, render, renderexport, stillspans  # noqa: E402
from kiaselive import feeds, pack, share, show  # noqa: E402
from test_compound_mask import HAVE_GL  # noqa: E402

APP = QApplication.instance() or QApplication([])
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RED, GREEN = (255, 0, 0, 255), (0, 200, 0, 255)
CAM = {"uuid": "cam-uuid", "name": "鏡頭", "type": "視訊擷取裝置", "scene": False, "width": 320, "height": 180}
GAME = {"uuid": "game-uuid", "name": "A & B", "type": "遊戲擷取", "scene": False, "width": 640, "height": 360}
MAIN = {"uuid": "scene-uuid", "name": "場景", "type": "", "scene": True, "width": 640, "height": 360}


class FakeObs:
    """What plugin/feeds.c does, on a "process id" of its own."""
    count = 0

    def __init__(self, sources=()):
        FakeObs.count += 1
        self.pid = 0x40000000 + os.getpid() * 16 + FakeObs.count
        self.mem = shared_memory.SharedMemory(name=f"KiaseLive-{self.pid}-obs", create=True, size=C.sizeof(feeds.Board))
        self.board = feeds.Board.from_buffer(self.mem.buf)
        self.board.magic, self.board.version = feeds.MAGIC, feeds.VERSION
        self.made, self.serial = {}, 0
        self.tell(sources)

    def tell(self, sources):
        data = json.dumps({"sources": list(sources)}).encode()
        self.board.list = data
        self.board.list_bytes = len(data)

    def wanted(self):
        return [w.name.decode() for c in self.board.client if c.pid for w in c.want if w.name or w.uuid]

    def show(self, what, w=0, h=0, colour=(0, 0, 0, 0), card=None):
        """One picture of a source, all of one colour (w 0: it shows nothing). card: (handle, ring) of the texture it is in instead."""
        k = feeds.key(what)
        if k not in self.made:
            self.serial += 1
            size = 640 * 360 * 4
            mem = shared_memory.SharedMemory(name=f"KiaseLive-{self.pid}-feed-{self.serial}", create=True, size=feeds.PIXELS + feeds.SLOTS * size)
            head = feeds.Pictures.from_buffer(mem.buf)
            head.magic, head.version, head.slots, head.slot_bytes = feeds.MAGIC, feeds.VERSION, feeds.SLOTS, size
            self.made[k] = [mem, head, 0]
            e = self.board.feed[len(self.made) - 1]
            e.what.uuid, e.what.name, e.serial = *k, self.serial
        made = self.made[k]
        made[2] += 1
        n = made[2] % feeds.SLOTS
        s = made[1].slot[n]
        s.seq += 1
        s.width, s.height, s.frame, s.handle, s.ring, s.pixels = w, h, made[2], *(card or (0, 0)), int(not card)
        C.memmove(C.addressof(made[1]) + feeds.PIXELS + n * made[1].slot_bytes, bytes(colour) * (w * h), w * h * 4)
        s.seq += 1

    def close(self):
        for made in self.made.values():
            made[1] = None
            feeds._shut(made[0])
        self.board = None
        feeds._shut(self.mem)


def shared_texture(dev, context, w, h, colour):
    """(texture, handle) as OBS makes them, of one colour."""
    P, U = C.c_void_p, C.c_uint32
    RGBA8, TARGET_AND_SHADER, SHARED = 28, 0x28, 2
    tex, res, handle, data = P(), P(), P(), bytes(colour) * (w * h)
    share.method(dev, 5, P, P, P)(dev, (U * 11)(w, h, 1, 1, RGBA8, 1, 0, 0, TARGET_AND_SHADER, 0, SHARED), None, C.byref(tex))
    share.method(context, 48, P, U, P, C.c_char_p, U, U)(context, tex, 0, None, data, w * 4, 0)         # UpdateSubresource
    share.method(context, 111)(context)                                                                # Flush
    share.method(tex, 0, P, P)(tex, share._guid("035f3ab4-482e-4e50-b41f-8a7f8bd8960b"), C.byref(res))    # IDXGIResource
    share.method(res, 8, P)(res, C.byref(handle))
    share.release(res)
    return tex, handle.value


def at(im, x, y):
    c = im.pixelColor(x, y)
    return c.red(), c.green(), c.blue(), c.alpha()


class FeedTests(unittest.TestCase):
    def setUp(self):
        self.obs = FakeObs([CAM, MAIN])
        self.addCleanup(self.obs.close)

    def reader(self, **more):
        r = feeds.Reader(self.obs.pid, **more)
        self.addCleanup(r.close)
        return r

    def test_the_c_header_says_the_same(self):
        with open(os.path.join(ROOT, "kiaselive", "plugin", "feeds.h"), encoding="utf-8") as fh:
            text = fh.read()
        for name in ("VERSION", "CLIENTS", "WANTS", "FEEDS", "SLOTS", "LIST", "PIXELS"):
            self.assertEqual(int(re.search(rf"#define KLO_{name} (\d+)", text)[1]), getattr(feeds, name), name)
        self.assertEqual(int(re.search(r"#define KLO_MAGIC (0x\w+)u", text)[1], 16), feeds.MAGIC)
        kinds = {"klo_client": feeds.Client, "klo_feed": feeds.Feed, "klo_board": feeds.Board, "klo_pictures": feeds.Pictures, "klo_slot": feeds.Slot}
        sizes = re.findall(r"sizeof\(struct (\w+)\) == (\d+)", text)                     # (the compiler holds the C side to these)
        places = re.findall(r"offsetof\(struct (\w+), (\w+)\) == (\d+)", text)
        self.assertEqual((len(sizes), len(places)), (3, 3))
        for kind, n in sizes:
            self.assertEqual(C.sizeof(kinds[kind]), int(n), kind)
        for kind, field, n in places:
            self.assertEqual(getattr(kinds[kind], field).offset, int(n), field)
        self.assertLessEqual(C.sizeof(feeds.Pictures), feeds.PIXELS)

    def test_a_source_is_asked_for_and_its_pictures_come(self):
        r = self.reader(lists=True)
        self.assertTrue(r.there)
        self.assertEqual([s["name"] for s in r.listed()], ["鏡頭", "場景"])
        self.assertIsNone(r.picture(CAM))                                   # (not asked for)
        r.want([CAM, CAM])
        self.assertEqual(self.obs.wanted(), ["鏡頭"])
        self.assertIsNone(r.picture(CAM))                                   # (not there yet)
        self.obs.show(CAM, 32, 18, RED)
        im = r.picture(CAM)
        self.assertEqual((im.width(), im.height(), at(im, 5, 5)), (32, 18, RED))
        self.assertIs(r.picture(CAM), im)                                   # (the same one until there is another)
        self.obs.show(CAM, 16, 16, GREEN)
        self.assertEqual((r.picture(CAM).width(), at(r.picture(CAM), 0, 0), at(im, 0, 0)), (16, GREEN, RED))
        self.obs.show(CAM)
        self.assertIsNone(r.picture(CAM))
        r.want([])
        self.assertEqual(self.obs.wanted(), [])

    def test_one_being_written_is_not_taken(self):
        r = self.reader()
        r.want([CAM])
        self.obs.show(CAM, 8, 8, RED)
        self.assertEqual(at(r.picture(CAM), 0, 0), RED)
        self.obs.show(CAM, 8, 8, GREEN)
        self.obs.made[feeds.key(CAM)][1].slot[2].seq += 1
        self.assertEqual(at(r.picture(CAM), 0, 0), RED)

    def test_several_readers_and_the_dead(self):
        a, b = self.reader(), self.reader()
        a.want([CAM])
        b.want([GAME, CAM])
        self.assertEqual(self.obs.wanted(), ["鏡頭", "A & B", "鏡頭"])
        a.close()
        self.assertEqual(self.obs.wanted(), ["A & B", "鏡頭"])
        for c in self.obs.board.client:                                     # (all places taken by programs that are gone)
            c.pid = c.pid or 0x7FFFFFF0
        self.assertTrue(self.reader().there)

    def test_names_too_long_and_no_obs(self):
        long = {"uuid": "x" * 60, "name": "長" * 200}
        self.assertEqual([len(k) for k in feeds.key(long)], [39, 213])
        feeds.key(long)[1].decode("utf-8")
        r = feeds.Reader(0x7FFFFFF1)
        r.want([CAM])
        self.assertEqual((r.there, r.picture(CAM), r.listed()), (False, None, []))
        r.close()


class ClipTests(unittest.TestCase):
    def setUp(self):
        self.p = project.new(640, 360, 60)
        self.addCleanup(setattr, livepicture, "source", None)
        self.shown = {}
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.png = assets.viz_file(self.dir)

    def give(self, name, w, h, colour):
        im = QImage(w, h, QImage.Format_RGBA8888_Premultiplied)
        im.fill(QColor(*colour))
        self.shown[name] = im
        livepicture.source = lambda what, gl=None: self.shown.get(what["name"])

    def draw(self, kind):
        view = dict(self.p, tracks=self.p["tracks"], compounds=self.p["compounds"])
        r = kind(renderexport._Video(60, 640, 360))
        self.addCleanup(r.close)
        return lambda: r.render(view, 0, 640, 360)

    def test_sizes(self):
        c = edit.add_obs(self.p, CAM, self.png, 0)
        self.assertEqual((c["name"], c["media"]["width"], c["transform"]["scale"]), ("鏡頭", 320, 0.5))        # (px for px)
        big = edit.add_obs(self.p, dict(CAM, width=3840, height=2160), self.png, 0)
        self.assertEqual(big["transform"]["scale"], 1.0)
        c["transform"]["scale"] = 0.25                                     # 160 wide
        edit.set_obs(self.p, c["id"], dict(GAME, width=640, height=640))
        self.assertEqual((c["obs"], c["name"]), ({"uuid": "game-uuid", "name": "A & B"}, "A & B"))
        self.assertAlmostEqual(min(640 / 640, 360 / 640) * 640 * c["transform"]["scale"], 160)
        late = edit.add_obs(self.p, dict(CAM, width=0, height=0), self.png, 0)
        self.assertTrue(late["obs"]["unsized"])
        self.assertEqual((late["media"]["width"], late["media"]["height"]), (640, 360))
        edit.set_obs_size(self.p, late["id"], 320, 180)
        self.assertEqual((late["obs"], late["media"]["width"], late["transform"]["scale"]), ({"uuid": "cam-uuid", "name": "鏡頭"}, 320, 0.5))

    def test_both_renderers_show_the_newest(self):
        c = edit.add_obs(self.p, CAM, self.png, 0)
        self.assertEqual(c["transform"]["scale"], 0.5)
        for kind in (render.Renderer,) + ((glrender.make,) if HAVE_GL else ()):
            with self.subTest(kind):
                self.give("鏡頭", 32, 18, RED)
                draw = self.draw(kind)
                im = draw()
                self.assertEqual((at(im, 320, 180)[:3], at(im, 165, 95)[:3], at(im, 150, 85)[:3]), (RED[:3], RED[:3], (0, 0, 0)))
                self.give("鏡頭", 32, 18, GREEN)
                self.assertEqual(at(draw(), 320, 180)[:3], GREEN[:3])
                self.give("鏡頭", 18, 18, RED)                               # another shape: whole, in the middle of the frame
                im = draw()
                self.assertEqual((at(im, 320, 180)[:3], at(im, 180, 180)[:3]), (RED[:3], (0, 0, 0)))
                self.give("鏡頭", 1600, 900, GREEN)                          # much larger than it is shown
                self.assertEqual(at(draw(), 320, 180)[:3], GREEN[:3])

    @unittest.skipUnless(HAVE_GL and sys.platform == "win32", "no Direct3D 11 with OpenGL")
    def test_from_the_graphics_card(self):
        try:
            dev, context = share.device()
        except (share.Unshared, OSError) as exc:
            self.skipTest(str(exc))
        r = glrender.make(renderexport._Video(60, 640, 360))
        self.addCleanup(r.close)
        obs = FakeObs()
        self.addCleanup(obs.close)
        reader = feeds.Reader(obs.pid)
        self.addCleanup(reader.close)
        reader.want([CAM])
        livepicture.source = reader.picture
        edit.add_obs(self.p, CAM, self.png, 0)
        view = dict(self.p, tracks=self.p["tracks"], compounds=self.p["compounds"])
        made = []
        for ring, (w, h, colour) in enumerate(((32, 18, RED), (32, 18, GREEN), (320, 180, RED)), 1):
            made.append(shared_texture(dev, context, w, h, colour))
            obs.show(CAM, w, h, card=(made[-1][1], ring))
            im = r.render(view, 0, 640, 360)
            if reader.trouble:
                self.skipTest(reader.trouble)
            self.assertEqual((at(im, 320, 180)[:3], at(im, 20, 20)[:3]), (colour[:3], (0, 0, 0)))
        self.assertFalse(obs.board.client[0].pixels)
        obs.show(CAM, 32, 18, card=(0x7FFFFFF2, 9))                          # one that cannot be opened: through memory from then on
        r.render(view, 0, 640, 360)
        self.assertTrue(reader.trouble and obs.board.client[0].pixels)
        obs.show(CAM, 32, 18, GREEN)
        self.assertEqual(at(r.render(view, 0, 640, 360), 320, 180)[:3], GREEN[:3])
        for tex, _ in made:
            share.release(tex)

    def test_a_static_compound_with_one_is_drawn_again(self):
        edit.make_compound(self.p, self.p, [edit.add_obs(self.p, CAM, self.png, 0)["id"]], static=True)
        for kind in (render.Renderer,) + ((glrender.make,) if HAVE_GL else ()):
            with self.subTest(kind):
                self.give("鏡頭", 32, 18, RED)
                draw = self.draw(kind)
                self.assertEqual(at(draw(), 320, 180)[:3], RED[:3])
                self.give("鏡頭", 32, 18, GREEN)
                self.assertEqual(at(draw(), 320, 180)[:3], GREEN[:3])

    def test_without_obs_a_panel_with_its_name(self):
        edit.add_obs(self.p, CAM, self.png, 0)
        im = self.draw(render.Renderer)()
        self.assertEqual(QColor(im.pixelColor(170, 100)).name(), "#23262e")
        self.assertEqual(livepicture.panel("x", 7680, 4320).width(), 960)

    def test_what_it_is_not(self):
        c = edit.add_obs(self.p, CAM, self.png, 0)
        self.assertFalse(stillspans._own_still(c))
        self.assertTrue(stillspans.shows_clock(dict(self.p, tracks=self.p["tracks"])))
        self.assertTrue(renderexport.needs_renderer(self.p))
        library.add_from_project(self.p)
        self.assertEqual(library.lib(self.p)["items"], [])

    def test_who_is_asked_for(self):
        x = {"id": "x", "type": "image", "obs": {"uuid": "1", "name": "1"}}
        y = {"id": "y", "type": "image", "obs": {"uuid": "2", "name": "2"}}
        z = {"id": "z", "type": "image", "obs": {"uuid": "3", "name": "3"}}
        tracks = [{"clips": [{"id": "g", "type": "group", "tracks": [{"clips": [x]}]},
                             {"id": "m", "type": "image", "mask": {"compound_id": "k"}}]}, {"hidden": True, "clips": [z]}]
        self.assertEqual([o["name"] for o in livepicture.asked(tracks)], ["1"])
        self.assertEqual([o["name"] for o in livepicture.asked(tracks, {"k": {"tracks": [{"clips": [y]}]}})], ["1", "2"])


class SceneTests(unittest.TestCase):
    """The editor's window and what is on air."""

    @classmethod
    def setUpClass(cls):
        from kiaselive.window import LiveWindow
        cls.dir = tempfile.mkdtemp()
        cls.path = os.path.join(cls.dir, "集合", "集合.kiasecut.json")
        cls.obs = FakeObs([GAME, CAM, MAIN])
        cls.win = LiveWindow()
        cls.ask = {"project": cls.path, "scene": "live1", "name": "開台", "width": 640, "height": 360, "fps": 60.0, "obs": cls.obs.pid}
        cls.win.show_scene(cls.ask)

    @classmethod
    def tearDownClass(cls):
        cls.win.dirty = False
        cls.win.close()
        cls.win.deleteLater()
        cls.win.feeds.close()
        livepicture.source = livepicture.sources = None
        cls.obs.close()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def pump(self, true, seconds=10):
        end = time.time() + seconds
        while not true():
            self.assertLess(time.time(), end, "waited too long")
            APP.processEvents()
            time.sleep(0.005)

    def test_added_changed_and_on_air(self):
        w = self.win
        menu = QMenu()
        w._fill_obs(menu)
        self.assertEqual([a.text() for a in menu.actions()], ["A && B　遊戲擷取", "鏡頭　視訊擷取裝置", "", "場景　OBS 場景"])
        menu.actions()[1].trigger()
        cid = w.timeline.selected_id
        c = edit.find(w.container(), cid)[1]
        self.assertEqual((c["obs"], c["transform"]["scale"]), ({"uuid": "cam-uuid", "name": "鏡頭"}, 0.5))
        self.assertTrue(os.path.exists(c["media"]["path"]))
        self.assertTrue(w.snapshot()["live"])
        self.assertEqual(self.obs.wanted(), ["鏡頭"])
        self.obs.show(CAM, 32, 18, RED)
        self.assertEqual(at(livepicture.picture(c), 0, 0), RED)

        self.pump(lambda: not w.dirty)                                      # on air: a reader of its own
        air = feeds.Reader(self.obs.pid)
        self.addCleanup(air.close)
        s = show.Show({"project": self.path, "compound": "live1"}, 640, 360, 60.0, air)
        self.addCleanup(s.close)
        before, livepicture.source = livepicture.source, lambda what, gl=None: air.picture(what, gl) or livepicture.empty()
        self.addCleanup(setattr, livepicture, "source", before)
        self.assertEqual(s.trouble, "")
        self.assertEqual(self.obs.wanted(), ["鏡頭", "鏡頭"])
        self.assertEqual((list(s.draw(0)[180, 320]), list(s.draw(0)[20, 20])), (list(RED), [0, 0, 0, 0]))
        self.obs.show(CAM, 32, 18, GREEN)
        self.assertEqual(list(s.draw(1)[180, 320]), list(GREEN))
        self.obs.show(CAM)                                                  # nothing there: nothing on air, no panel
        self.assertEqual(int(s.draw(2).sum()), 0)

        box = w.inspector.widgets["obs"]                                    # another source, in 屬性
        self.assertEqual((box.count(), box.currentText()), (3, "鏡頭"))
        self.assertTrue(box.isEnabled())
        i = box.findText("A & B")
        box.setCurrentIndex(i)
        box.activated.emit(i)
        c = edit.find(w.container(), cid)[1]
        self.assertEqual((c["obs"]["name"], c["name"], c["media"]["width"]), ("A & B", "A & B", 640))
        w.do_undo()
        self.assertEqual(edit.find(w.container(), cid)[1]["obs"]["name"], "鏡頭")

        path = os.path.join(self.dir, "a.klive")                           # to another computer and back
        gathered, missing = pack.gather(w.proj, "live1")
        self.assertEqual(missing, [])
        pack.write(gathered, path)
        os.makedirs(os.path.join(self.dir, "there"))
        got = pack.read(path, os.path.join(self.dir, "there"))
        self.assertIn('"鏡頭"', json.dumps(got, ensure_ascii=False, default=str))

    def test_a_camera_that_was_off(self):
        w = self.win
        w.show_scene(dict(self.ask, scene="live2", name="第二個"))
        self.addCleanup(w.show_scene, self.ask)
        w.do_obs(dict(CAM, uuid="late", name="晚", width=0, height=0))
        cid = w.timeline.selected_id
        find = lambda: edit.find(w.container(), cid)[1]                     # noqa: E731
        w._size_obs()
        self.assertTrue(find()["obs"]["unsized"])
        self.obs.tell([GAME, CAM, MAIN, dict(CAM, uuid="late", name="晚")])
        self.addCleanup(self.obs.tell, [GAME, CAM, MAIN])
        w._size_obs()
        self.assertEqual((find()["media"]["width"], find()["transform"]["scale"]), (320, 0.5))
        w.do_undo()
        w._size_obs()
        self.assertTrue(find()["obs"]["unsized"])                           # (undone, it stays undone)

    def test_not_from_obs(self):
        w, before = self.win, livepicture.sources
        livepicture.sources = None
        self.addCleanup(setattr, livepicture, "sources", before)
        menu = QMenu()
        w._fill_obs(menu)
        self.assertEqual([a.isEnabled() for a in menu.actions()], [False])


if __name__ == "__main__":
    unittest.main()
