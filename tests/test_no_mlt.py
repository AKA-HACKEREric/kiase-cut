"""KIASECUT_NO_MLT=1: the MLT engine is never started, whatever draws a video's picture or exports it - the preview, 匯出, the
layers' small pictures, `kiasecut render`, stills and SVGs, a project's thumbnail, 轉成路徑片段, KiaseLive's show.

The switch is read when kiasecut is imported, so it is on for this whole file (every file is run in a process of its own). Some of
these places swallow an error (a layer without its picture), so nothing here relies on one being raised: every process started is
looked at, and mltlib.refused, where whoever tried to start the engine is written down."""

import importlib.util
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
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["KIASECUT_NO_MLT"] = "1"

from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

from kiasecut import cli, client, edit, fx, mltlib, nodegraph as ng, project, renderexport, thumbnail, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402
from kiasecut.ui import main_window  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from kiaselive import show  # noqa: E402
from test_compound_mask import HAVE_GL  # noqa: E402

APP = QApplication.instance() or QApplication([])
HOME = tempfile.mkdtemp()
MainWindow.app_root = lambda self: HOME
MainWindow.default_library_root = lambda self: os.path.join(HOME, "Library")
MainWindow.show_project_manager = lambda self, *a, **k: None

S = 1_000_000
W, H, FPS = 320, 180, 10
RealPopen = subprocess.Popen


def pump(until, seconds=30.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        APP.processEvents()
        if until():
            return True
        time.sleep(0.01)
    return False


def grey(img):
    """The grey in the middle of a picture."""
    return img.pixelColor(img.width() // 2, img.height() // 2).red()


def grey_of(second):
    """... and of the video's at `second`: frame n (10 a second) has the luma 16 + 5n."""
    return round(5 * round(second * FPS) * 255 / 219)


@unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
class NoMltCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.dir, ignore_errors=True)
        cls.long = os.path.join(cls.dir, "long.mp4").replace("\\", "/")            # 3 s of pictures, all as bright, and 8 s of sound
        subprocess.run([find_ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=c=0x808080:s=320x180:r=10:d=3", "-f", "lavfi", "-i", "sine=440:d=8",
                        "-c:v", "libx264", "-preset", "ultrafast", "-g", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", cls.long], check=True, timeout=60)
        cls.video = os.path.join(cls.dir, "ramp.mp4").replace("\\", "/")
        subprocess.run([find_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                        "color=c=black:s=64x36:r=10:d=4,geq=lum='16+5*N':cb=128:cr=128,scale=320:180:flags=neighbor",
                        "-f", "lavfi", "-i", "sine=440:d=4", "-c:v", "libx264", "-preset", "ultrafast", "-g", "20", "-bf", "0",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", cls.video], check=True, timeout=60)

    def setUp(self):
        self.started = started = []

        class Popen(RealPopen):
            def __init__(self, cmd, *args, **kw):
                line = cmd if isinstance(cmd, str) else " ".join(map(str, cmd))
                if "kiasecut.engine" in line or "kiasecut-engine" in line or "melt" in os.path.basename(line.split(" ")[0]):
                    started.append(line)
                super().__init__(cmd, *args, **kw)

        patch = mock.patch.object(subprocess, "Popen", Popen)
        patch.start()
        self.addCleanup(patch.stop)
        self.folder = tempfile.mkdtemp(dir=self.dir)

    def tearDown(self):
        self.assertEqual(self.started, [], "the MLT engine was started")
        self.assertEqual(list(mltlib.refused), [], "something tried to start the MLT engine")

    def clip(self, cid, start, source, seconds=1.0):
        return {"id": cid, "type": "video", "name": cid, "start_us": round(start * S), "duration_us": round(seconds * S),
                "source_start_us": round(source * S), "volume": 1.0,
                "media": {"path": self.video, "width": W, "height": H, "duration_us": 4 * S, "has_audio": True},
                "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}

    def proj(self):
        """Two pieces of the video with a cut between: 0 - 1 s of it, then 2 - 3 s. Nothing but cuts: what MLT exports."""
        p = project.new(W, H, FPS)
        p["tracks"] = [{"id": "t1", "kind": "video", "name": "v", "clips": [self.clip("a", 0, 0), self.clip("b", 1, 2)]}]
        project.refresh_duration(p)
        return project.link(p)

    def longer(self):
        """The whole of a file whose sound goes on after its last picture, as a recording is imported."""
        p = project.new(W, H, FPS)
        c = self.clip("a", 0, 0, 8)
        c["media"] = dict(c["media"], path=self.long, duration_us=8 * S)
        p["tracks"] = [{"id": "t1", "kind": "video", "name": "v", "clips": [c]}]
        project.refresh_duration(p)
        return project.link(p)

    def saved(self):
        path = os.path.join(self.folder, "p.kiasecut.json")
        project.save(self.proj(), path)
        return path

    def frame(self, path, n):
        """Frame n of a video file, as a picture."""
        out = os.path.join(self.folder, f"f{n}.png")
        subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-i", path, "-vf", f"select=eq(n\\,{n})", "-frames:v", "1", out],
                       check=True, timeout=60)
        return QImage(out)


class WindowTests(NoMltCase):
    def setUp(self):
        super().setUp()
        self.win = win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        win.cache_dir = lambda: os.path.join(self.folder, "cache")
        win.resize(1200, 800)
        win.show()
        self.shown, self.failures, self.boxes = [], [], []
        self.worker = win.player.worker
        self.worker.frameReady.connect(lambda img, pos: self.shown.append((pos, img)))
        self.worker.failed.connect(self.failures.append)
        for name in ("information", "warning", "critical"):
            patch = mock.patch.object(QMessageBox, name, lambda *a, name=name: self.boxes.append((name, a[2])))
            patch.start()
            self.addCleanup(patch.stop)
        win.set_project(self.proj())
        self.assertTrue(pump(lambda: self.shown))

    def test_preview_jumps_and_plays(self):
        for pos in (15, 3, 18, 7, 11):
            del self.shown[:]
            self.worker.request_seek(pos)
            self.assertTrue(pump(lambda: any(p == pos for p, _ in self.shown)), pos)
            pump(lambda: False, 0.5)                                      # (at rest: the sharp picture, streams started ahead)
        self.worker.request_seek(5)
        pump(lambda: False, 0.3)
        self.worker.set_volume(0)
        self.worker.set_playing(True)                                     # over the cut
        self.assertTrue(pump(lambda: self.worker.pos >= 15))
        self.worker.set_playing(False)
        pump(lambda: False, 0.3)
        self.assertEqual(self.failures, [])

    def test_a_jump_shows_the_right_frame(self):
        for pos, second in ((14, 2.4), (6, 0.6)):
            got = []
            job = lambda renderer: got.append(renderer.render(self.worker.view, pos, W, H))
            self.worker.queue_side("look", job)
            self.assertTrue(pump(lambda: got))
            self.assertAlmostEqual(grey(got[0]), grey_of(second), delta=4)
        self.assertEqual(self.failures, [])

    def test_the_preview_after_the_last_picture(self):
        """The file is fine: no message, and the last picture stays."""
        self.win.set_project(self.longer())
        pump(lambda: False, 0.5)
        for pos in (60, 30, 79, 12, 45):
            del self.shown[:]
            self.worker.request_seek(pos)
            self.assertTrue(pump(lambda: any(p == pos for p, _ in self.shown)), pos)
            got = []
            self.worker.queue_side("look", lambda renderer: got.append(renderer.render(self.worker.view, pos, W, H)))
            self.assertTrue(pump(lambda: got))
            self.assertAlmostEqual(grey(got[0]), 128, delta=4, msg=pos)
        self.assertEqual(self.failures, [])

    def test_a_plain_export_is_drawn_here(self):
        self.assertFalse(renderexport.needs_renderer(self.win.proj))       # (just cuts: MLT's, were it on)
        out = os.path.join(self.folder, "out.mp4")
        for name, fn in (("exec", lambda dlg: QDialog.Accepted),
                         ("result_options", lambda dlg: (out, 0.0, 2 * S, {"width": W, "height": H, "fps": FPS}, {"crf": 18, "preset": "ultrafast"})),
                         ("frames", lambda dlg: (0, 2 * FPS - 1)),
                         ("spec", lambda dlg: {"format": "mp4_h264", "audio": True})):
            patch = mock.patch.object(main_window.ExportDialog, name, fn)
            patch.start()
            self.addCleanup(patch.stop)
        with mock.patch.object(renderexport, "SidePicture", side_effect=AssertionError("the picture beside MLT's export")) as side:
            self.win.export()
            self.assertTrue(pump(lambda: self.win.export_panel is None, 60))
        side.assert_not_called()
        self.assertEqual([b[0] for b in self.boxes], ["information"], self.boxes)
        self.assertAlmostEqual(grey(self.frame(out, 4)), grey_of(0.4), delta=6)
        self.assertAlmostEqual(grey(self.frame(out, 13)), grey_of(2.3), delta=6)

    def test_a_layers_small_picture_shows_the_video(self):
        level, c = {"width": W, "height": H, "tracks": []}, self.clip("x", 0, 3)
        self.win.layer_thumb(c, level)
        self.assertTrue(pump(lambda: self.win.layer_videos.pictures))
        self.assertAlmostEqual(grey(self.win.layer_thumb(c, level).toImage()), grey_of(3.0), delta=6)

    def layered(self, n):
        """A project whose open level is a static compound of n layers, each the video at a time of its own."""
        p = project.new(W, H, FPS)
        clips = [self.clip(f"l{i}", 0, i * 0.3) for i in range(n)]
        p["compounds"]["s"] = {"id": "s", "name": "s", "static": True, "width": W, "height": H, "duration_us": S,
                               "tracks": [{"id": f"t{i}", "kind": "video", "name": "v", "clips": [c]} for i, c in enumerate(clips)]}
        return project.link(p)

    def small(self, cid):
        """What the panel shows of a layer: the grey in the middle of its small picture."""
        lst = self.win.layers.list
        row = next(lst.itemWidget(lst.item(i)) for i in range(lst.count()) if self.win.layers._entries[i][0]["id"] == cid)
        return grey(row.pic.pixmap().toImage())

    def test_the_layers_pictures_are_not_waited_for(self):
        """Reading them takes as long as it takes: the panel is there before, and each picture is put in when it has come."""
        gate, on_ui, real = threading.Event(), [], renderexport._Video.__call__

        def slow(video, *what):
            on_ui.append(threading.current_thread() is threading.main_thread())
            self.assertTrue(gate.wait(30))
            return real(video, *what)
        with mock.patch.object(renderexport._Video, "__call__", slow):
            self.win.set_project(self.layered(6))
            self.win.open_compound_entry("s")                                     # (it would wait for ever if it waited)
            pump(lambda: self.win.layers.list.count() == 6 and on_ui, 10)
            self.assertEqual(self.win.layers.list.count(), 6)
            self.assertEqual(len(on_ui), 1)                                 # (one at a time)
            gate.set()
            done = lambda: all(abs(self.small(f"l{i}") - grey_of(i * 0.3)) <= 6 for i in range(6))
            self.assertTrue(pump(done), [self.small(f"l{i}") for i in range(6)])
        self.assertFalse(any(on_ui))
        self.assertEqual(len(on_ui), 6)                                     # (each once)

    def test_a_layer_whose_file_is_broken_is_asked_for_once(self):
        bad = os.path.join(self.folder, "bad.mp4")
        with open(bad, "wb") as f:
            f.write(b"no video")
        level, c = {"width": W, "height": H, "tracks": []}, self.clip("x", 0, 0)
        c["media"] = dict(c["media"], path=bad)
        self.win.layer_thumb(c, level)
        self.assertTrue(pump(lambda: self.win.layer_videos.pictures))
        pix = self.win.layer_thumb(c, level)
        self.assertIs(self.win.layer_thumb(c, level), pix)                  # (kept: nothing more is to come)
        self.assertFalse(self.win.layer_videos.asked)

    def test_project_thumbnail(self):
        path = self.win.path = self.saved()
        view = thumbnail.compound_view(self.win.proj, self.win.proj["compounds"][self.win.proj["active_timeline"]])
        said = []
        self.win._thumbnail_drawn = lambda result: said.append(result)
        self.win.draw_thumbnail(view, 13, path)
        self.assertTrue(pump(lambda: said))
        self.assertIsNone(said[0][0])
        self.assertAlmostEqual(grey(thumbnail.load(path)), grey_of(2.3), delta=6)

    @unittest.skipUnless(HAVE_GL, "no OpenGL")
    def test_a_vector_node_made_into_paths(self):
        p = self.proj()
        level = project.timeline(p)
        eff = edit.add_effect(level, "a", fx.GRAPH)
        shape = edit.add_graph_node(level, "a", eff["id"], {"type": "source", "kind": "shape", "asset": {"key": "shape.rect", "colors": ("#ff8800", "#0000ff")}})
        node = edit.add_graph_node(level, "a", eff["id"], {"type": "source", "kind": "vector", "op": "round"})
        edit.connect_graph(level, "a", eff["id"], shape, node, "v1")
        edit.connect_graph(level, "a", eff["id"], node, "output", "src")
        self.win.set_project(p)
        pump(lambda: False, 0.5)
        self.win.timeline.selected_ids = {"a"}
        self.win.node_clip = lambda: "a"
        read = []
        real = self.win._thumb_video
        self.win._thumb_video = lambda *a: read.append(real(*a)) or read[-1]
        self.win.bake_vector_node(eff["id"], node)
        clips = list(project.walk_clips(self.win.container()["tracks"]))
        self.assertTrue([c for c in clips if (c.get("asset") or {}).get("family") == "path"])
        self.assertTrue(read and all(img is not None for img in read))     # (the clip it is on was drawn: a video)


class RenderTests(NoMltCase):
    def test_command_line(self):
        out = os.path.join(self.folder, "cli.mp4")
        self.assertEqual(cli.main(["render", self.saved(), "-o", out]), 0)
        self.assertAlmostEqual(grey(self.frame(out, 13)), grey_of(2.3), delta=6)

    def test_an_export_after_the_last_picture(self):
        """The same picture, wherever the export begins: it was black from 2 s after the last one on, or from its first frame."""
        for first, last in ((0, 79), (40, 60), (78, 79)):
            seen = []
            got = renderexport.export(self.longer(), os.path.join(self.folder, f"{first}.mp4"), (W, H), FPS, first, last, {"crf": 18, "preset": "ultrafast"},
                                      cache_dir=self.folder, on_picture=lambda i, img: seen.append(grey(img)))
            self.assertEqual(got["errors"], [])
            self.assertEqual(len(seen), last - first + 1)
            self.assertTrue(all(abs(v - 128) <= 4 for v in seen), seen)

    def test_an_export_stopped_half_way(self):
        """Among the pictures of a video: nothing goes on afterwards, and nothing keeps the file it was writing."""
        started, drawn, out = [], [], os.path.join(self.folder, "half.mp4")
        real = subprocess.Popen

        def popen(*a, **kw):
            started.append(real(*a, **kw))
            return started[-1]
        with mock.patch.object(subprocess, "Popen", popen), self.assertRaisesRegex(RuntimeError, "已取消"):
            renderexport.export(self.longer(), out, (W, H), FPS, 0, 79, {"crf": 18, "preset": "ultrafast"}, cache_dir=self.folder,
                                cancelled=lambda: len(drawn) >= 40, on_picture=lambda i, img: drawn.append(i))
        self.assertEqual(len(drawn), 40)
        self.assertTrue(started)
        self.assertEqual([p.args for p in started if p.poll() is None], [])
        if os.path.exists(out):
            os.remove(out)
        self.assertEqual([t.name for t in threading.enumerate() if t.name in ("export frames", "video-stream") and t.is_alive()], [])

    def test_still_and_svg(self):
        view = self.proj()
        png, svg = os.path.join(self.folder, "s.png"), os.path.join(self.folder, "s.svg")
        self.assertEqual(renderexport.still(view, round(1.3 * S), (W, H), png), [])
        self.assertAlmostEqual(grey(QImage(png)), grey_of(2.3), delta=4)
        self.assertEqual(renderexport.svg_still(view, round(1.3 * S), svg, cache_dir=self.folder)[0], [])
        with open(svg, encoding="utf-8") as fh:
            self.assertIn("data:image", fh.read())

    @unittest.skipUnless(HAVE_GL, "no OpenGL")
    def test_kiaselive(self):
        s = show.Show({"project": self.saved()}, W, H, float(FPS))
        try:
            for n, second in ((13, 2.3), (2, 0.2), (17, 2.7)):             # (OBS shows and hides it: any frame may be the next)
                s.draw(n)
                self.assertAlmostEqual(int(s.draw(n)[H // 2, W // 2, 0]), grey_of(second), delta=6)
            self.assertEqual(s.errors(), [])
        finally:
            s.close()

    def test_a_file_that_cannot_be_read_is_named(self):
        bad = os.path.join(self.folder, "bad.mp4")
        with open(bad, "wb") as fh:
            fh.write(b"not a video")
        video = renderexport._Video(FPS, W, H)
        self.addCleanup(video.close)
        with self.assertRaisesRegex(RuntimeError, "bad.mp4"):
            video(bad, 0, W, H)


class GuardTests(unittest.TestCase):
    """Whoever is missed is told apart from a file that cannot be read: refused, and written down."""
    def setUp(self):
        self.addCleanup(mltlib.refused.clear)

    def test_the_engine_is_refused_and_who_asked_is_kept(self):
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("started")), self.assertRaises(mltlib.Disabled):
            client.EngineClient(16, 16)
        self.assertEqual(len(mltlib.refused), 1)
        self.assertIn("test_the_engine_is_refused_and_who_asked_is_kept", mltlib.refused[0])

    def test_the_library_is_not_loaded(self):
        with mock.patch.object(mltlib, "locate", side_effect=AssertionError("looked for")), self.assertRaises(mltlib.Disabled):
            mltlib.Mlt()

    def test_android_has_none(self):
        """The same switch: a plain MP4 export and the layers' small pictures went to an engine Android does not have."""
        spec = importlib.util.spec_from_file_location("mltlib_on_android", mltlib.__file__)
        for platform, want in (("android", False), ("linux", True)):
            there = importlib.util.module_from_spec(spec)
            with mock.patch.dict(os.environ), mock.patch.object(sys, "platform", platform):
                os.environ.pop("KIASECUT_NO_MLT")
                spec.loader.exec_module(there)
            self.assertEqual(there.ENABLED, want, platform)

    def test_the_switch(self):
        code = "from kiasecut import mltlib, renderexport as r, videoreader as v; print(mltlib.ENABLED, v.ENGINE, r.uses_mlt({}))"
        for value, want in ((None, "True True True"), ("", "True True True"), ("0", "True True True"),
                            ("1", "False False False"), ("true", "False False False"), ("yes", "False False False")):
            env = {k: v for k, v in os.environ.items() if k != "KIASECUT_NO_MLT"}
            if value is not None:
                env["KIASECUT_NO_MLT"] = value
            r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, env=env,
                               cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            self.assertEqual(r.stdout.strip(), want, (value, r.stderr[-500:]))


if __name__ == "__main__":
    unittest.main()
