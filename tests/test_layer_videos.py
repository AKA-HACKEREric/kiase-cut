"""The layers' small pictures with the MLT engine there (as most have it; test_no_mlt has them without it): the window waits neither for
ffprobe, which looks at each file first, nor for the engine. Forty videos took 0.7 s to open, and 1.8 - 2.8 s once each file's turn was
asked for on the way."""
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

from kiasecut import client, gpu, mltlib, project, renderexport, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402
from kiasecut.ui import layervideos  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402

APP = QApplication.instance() or QApplication([])                      # (before test_export_yuv, which makes one without widgets)
from tests.test_export_yuv import mlt_works  # noqa: E402

MainWindow.show_project_manager = lambda self, *a, **k: None
S = 1_000_000
W, H, FPS, N = 320, 180, 10, 6


def pump(until, seconds=30.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        APP.processEvents()
        if until():
            return True
        time.sleep(0.01)
    return False


@unittest.skipUnless(find_ffmpeg() and mltlib.ENABLED and mlt_works(), "needs ffmpeg and MLT")
class LayerVideosTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.dir, ignore_errors=True)
        first = os.path.join(cls.dir, "v0.mp4").replace("\\", "/")
        subprocess.run([find_ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=64x36:r=10:d=4,geq=lum='16+5*N':cb=128:cr=128,scale=320:180:flags=neighbor",
                        "-c:v", "libx264", "-preset", "ultrafast", "-g", "20", "-bf", "0", "-pix_fmt", "yuv420p", first], check=True, timeout=60)
        cls.files = [first]
        for i in range(1, N):
            cls.files.append(os.path.join(cls.dir, f"v{i}.mp4").replace("\\", "/"))
            shutil.copy(first, cls.files[-1])

    def setUp(self):
        with videoreader._info_lock:
            videoreader._info.clear()                     # (no file was looked at yet)
        self.win = win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        win.cache_dir = lambda: os.path.join(self.dir, "cache")
        win.resize(1200, 800)
        win.show()

    def layered(self, files=None, **known):
        """The open level of it is a static compound of N layers, each a video of its own. known: what else their media say of them."""
        p = project.new(W, H, FPS)
        clips = [{"id": f"l{i}", "type": "video", "name": f"l{i}", "start_us": 0, "duration_us": S, "source_start_us": round(i * 0.5 * S), "volume": 0.0,
                  "media": {"path": path, "width": W, "height": H, "duration_us": 4 * S, **known}, "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
                 for i, path in enumerate(files or self.files)]
        p["compounds"]["s"] = {"id": "s", "name": "s", "static": True, "width": W, "height": H, "duration_us": S,
                               "tracks": [{"id": f"t{i}", "kind": "video", "name": "v", "clips": [c]} for i, c in enumerate(clips)]}
        return project.link(p)

    def small(self, i):
        """The grey in the middle of layer i's small picture, as the panel shows it."""
        lst = self.win.layers.list
        row = next(lst.itemWidget(lst.item(k)) for k in range(lst.count()) if self.win.layers._entries[k][0]["id"] == f"l{i}")
        img = row.pic.pixmap().toImage()
        return img.pixelColor(img.width() // 2, img.height() // 2).red()

    def right(self):
        return all(abs(self.small(i) - round(25 * i * 255 / 219)) <= 6 for i in range(N))

    def test_the_window_waits_for_nothing(self):
        """The files cannot be looked at for now, and then no engine starts: the panel is there all the same, and the pictures come when they can.
        Both are held, whoever asks, until the window's thread lets them go: if it waited for one of them, itself or through another thread,
        it would never get there, and what is held gives up."""
        own = tempfile.mkdtemp(dir=self.dir)             # (files that nobody has looked at, neither a test before this one nor its window)
        files = [shutil.copy(path, own).replace("\\", "/") for path in self.files]
        look, start, looking, starting, engines, gave_up = threading.Event(), threading.Event(), set(), set(), [], []
        real, real_engine = videoreader._probe, client.EngineClient.__init__

        def hold(gate, names):
            name = threading.current_thread().name
            names.add(name)
            if not gate.wait(60):                        # (longer than the window's thread may take below)
                gave_up.append(name)
                look.set()
                start.set()

        def probe(path):
            hold(look, looking)
            return real(path)

        def engine(*a, **k):
            engines.append(threading.current_thread().name)
            hold(start, starting)
            real_engine(*a, **k)
        self.addCleanup(start.set)                       # (whatever fails: the window waits for its threads when it is closed)
        self.addCleanup(look.set)
        with mock.patch.object(videoreader, "_probe", probe), mock.patch.object(client.EngineClient, "__init__", engine):
            self.win.set_project(self.layered(files, turn=0))      # (known, as in a saved project: of others it is asked as they are opened)
            self.win.open_compound_entry("s")
            self.assertEqual(self.win.layers.list.count(), N)
            self.assertTrue(pump(lambda: "layer videos" in looking), looking)
            self.assertFalse(self.right())
            look.set()
            self.assertTrue(pump(lambda: "layer videos" in starting), starting)
            self.assertFalse(self.right())
            self.assertEqual(gave_up, [])
            start.set()
            self.assertTrue(pump(self.right), [self.small(i) for i in range(N)])
        self.assertEqual(engines.count("layer videos"), 1)                            # (one for all of them)
        self.assertFalse([t for t in (*looking, *engines) if t == "MainThread" or "thumbnails" in t])

    def test_the_window_does_not_wait_for_the_preview(self):
        """The preview draws a frame that takes long (all those videos on top of each other): the pictures come after it."""
        go, held, waited, real = threading.Event(), threading.Event(), [], layervideos.LayerVideos.take_turn

        def preview():
            with gpu.ui_lock:
                held.set()
                go.wait(20)

        def take_turn(videos):
            waited.append(real(videos))
            return waited[-1]
        self.win.set_project(self.layered())
        self.win.open_compound_entry("s")
        th = threading.Thread(target=preview, daemon=True)
        with mock.patch.object(layervideos.LayerVideos, "take_turn", take_turn):
            th.start()
            self.assertTrue(held.wait(20))
            try:
                self.assertTrue(pump(lambda: waited.count(False) >= 2, 15))
                self.assertFalse(self.right())
            finally:
                go.set()
            self.assertTrue(pump(self.right))
        self.assertTrue(waited[-1])
        with self.assertRaises(RuntimeError):            # (given back: this thread does not hold it. The preview may, it draws again)
            gpu.ui_lock.release()

    def test_big_pictures_are_kept_small(self):
        """The engine gives them at the file's size: with room for less than one of those all of them are kept, and none is read twice."""
        read, real = [], renderexport._Video.__call__

        def one(video, *what):
            if threading.current_thread().name == "layer videos":
                read.append(what)
            return real(video, *what)
        with mock.patch.object(layervideos, "KEEP_BYTES", W * H * 4), mock.patch.object(renderexport._Video, "__call__", one):
            self.win.set_project(self.layered())
            self.win.open_compound_entry("s")
            self.assertTrue(pump(self.right), [self.small(i) for i in range(N)])
            pump(lambda: False, 0.5)
        self.assertEqual(len(read), N)

    def test_pictures_that_do_not_fit_together(self):
        """Layers so big that each picture is kept at the file's size, with room for one: each is read once, not one in turn with the others
        for as long as the panel is open."""
        read, real = [], renderexport._Video.__call__

        def one(video, *what):
            if threading.current_thread().name == "layer videos":
                read.append(what)
            return real(video, *what)
        p = self.layered()
        for t in p["compounds"]["s"]["tracks"]:
            t["clips"][0]["transform"]["scale"] = 20.0
        with mock.patch.object(layervideos, "KEEP_BYTES", W * H * 4), mock.patch.object(renderexport._Video, "__call__", one):
            self.win.set_project(p)
            self.win.open_compound_entry("s")
            self.assertTrue(pump(self.right), [self.small(i) for i in range(N)])
            pump(lambda: False, 1.0)
            self.assertEqual(len(read), N)
            self.assertLessEqual(self.win.layer_videos.bytes, 2 * W * H * 4)

    def test_a_file_that_comes_back(self):
        """A drive that was not there, a file still being copied: once the layer is drawn again its picture is."""
        level, away = {"width": W, "height": H, "tracks": []}, self.files[3] + ".away"
        p = self.layered()
        self.win.set_project(p)
        clip = p["compounds"]["s"]["tracks"][3]["clips"][0]
        grey = lambda pix: (lambda i: i.pixelColor(i.width() // 2, i.height() // 2).red())(pix.toImage())
        os.rename(self.files[3], away)
        try:
            self.win.layer_thumb(clip, level)
            self.assertTrue(pump(lambda: self.win.layer_videos.pictures))
            self.assertLess(grey(self.win.layer_thumb(clip, level)), 60)
        finally:
            os.rename(away, self.files[3])
        videoreader._info.clear()                                                      # (a second goes by)
        clip["transform"]["opacity"] = 0.999
        self.win._layer_thumbs_now = True                                              # (the timer's turn)
        self.win.layer_thumb(clip, level)
        self.assertTrue(pump(lambda: any(self.win.layer_videos.pictures.values())))
        self.assertAlmostEqual(grey(self.win.layer_thumb(clip, level)), round(75 * 255 / 219), delta=6)

    def test_the_engine_does_not_stay(self):
        """It has the files open: they could not be moved or deleted."""
        closed, real = [], renderexport._Video.close

        def close(video):
            closed.append(video.engine is not None)
            real(video)
        with mock.patch.object(layervideos, "IDLE_S", 0.3), mock.patch.object(renderexport._Video, "close", close):
            self.win.set_project(self.layered())
            self.win.open_compound_entry("s")
            self.assertTrue(pump(self.right))
            self.assertTrue(pump(lambda: True in closed, 5))
            self.win.layer_videos.pictures.clear()                                     # (and it is there again when it is needed)
            self.win._layer_thumbs.clear()
            self.win.layer_thumb(project.link(self.layered())["compounds"]["s"]["tracks"][3]["clips"][0], {"width": W, "height": H, "tracks": []})
            self.assertTrue(pump(lambda: self.win.layer_videos.pictures))


if __name__ == "__main__":
    unittest.main()
