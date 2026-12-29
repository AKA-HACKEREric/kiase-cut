"""The project's thumbnail is drawn by the preview's renderer: what the preview shows (node effects over pictures came out
black from the CPU renderer), only once everything of it could be drawn, on the preview's render thread."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from PySide6.QtCore import QSettings  # noqa: E402
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tempfile.mkdtemp())
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp())
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, glrender, project, soundmeter, thumbnail, workspace  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from test_edit import S, clip, proj  # noqa: E402

APP = QApplication.instance() or QApplication([])
HOME = tempfile.mkdtemp()                       # (never the user's own Library and root folder)
MainWindow.app_root = lambda self: HOME
MainWindow.default_library_root = lambda self: os.path.join(HOME, "Library")


def picture_clip(colour="#ff0000", ident="r"):
    path = os.path.join(tempfile.mkdtemp(), ident + ".png")
    im = QImage(64, 36, QImage.Format_RGB32)
    im.fill(QColor(colour))
    im.save(path)
    return clip(ident, 0, S, media={"path": path, "width": 64, "height": 36})


def with_compound(*clips):
    p = proj()
    p["tracks"] = [{"id": "t0", "kind": "video", "name": "v", "clips": list(clips)}]
    project.link(p)
    st = edit.make_compound(p, p, [c["id"] for c in clips], 0, static=True)
    edit.rename_compound(p, st["compound_id"], "_thumbnail")
    return p


def middle(img):
    return img.pixelColor(img.width() // 2, img.height() // 2).name()


def a_renderer():
    r = glrender.make(None)
    if not isinstance(r, glrender.GLRenderer):
        raise unittest.SkipTest("no OpenGL here")
    return r


class Draw(unittest.TestCase):
    def test_a_node_effect_over_a_picture_is_not_black(self):
        p = with_compound(picture_clip())
        comp = project.thumbnail_compound(p)
        inner = comp["tracks"][0]["clips"][0]
        edit.add_effect(comp, inner["id"], "nodes:graph")
        img = thumbnail.draw(a_renderer(), thumbnail.compound_view(p, comp))
        self.assertEqual(img.width(), min(thumbnail.DRAW_W, comp["width"]))
        self.assertEqual(middle(img), "#ff0000")

    def test_the_compounds_camera_and_the_global_parameters_are_in_the_view(self):
        p = with_compound(picture_clip())
        comp = project.thumbnail_compound(p)
        comp["camera"] = {"on": False}
        p["rack"] = [{"id": "p1", "name": "a", "kind": "number", "value": 1.0}]
        view = thumbnail.compound_view(p, comp)
        self.assertEqual((view["camera"], view["rack"]), (comp["camera"], p["rack"]))
        self.assertIsNot(view["tracks"], comp["tracks"])                     # a copy of its own

    def test_not_kept_when_something_is_missing(self):
        renderer = a_renderer()
        video = clip("v", 0, S, type="video", media={"path": "/nowhere/gone.mp4", "width": 64, "height": 36,
                                                       "duration_us": S, "has_audio": False})
        p = with_compound(video)
        before = renderer.video_frame, renderer.cache_dir
        with self.assertRaisesRegex(thumbnail.Incomplete, "gone.mp4"):
            thumbnail.draw(renderer, thumbnail.compound_view(p, project.thumbnail_compound(p)), 0, lambda *a: None, "/tmp")
        self.assertEqual((renderer.video_frame, renderer.cache_dir), before)   # left as it was
        self.assertEqual(renderer.errors, [])

        renderer.errors.append("預覽自己的")
        p = with_compound(picture_clip())
        comp = project.thumbnail_compound(p)
        edit.add_effect(comp, comp["tracks"][0]["clips"][0]["id"], "builtin:blur")
        with mock.patch.object(type(renderer), "render", lambda self, *a, **k: self.errors.append("效果壞了") or QImage(4, 4, QImage.Format_RGBA8888)):
            with self.assertRaisesRegex(thumbnail.Incomplete, "效果壞了"):
                thumbnail.draw(renderer, thumbnail.compound_view(p, comp))
        self.assertEqual(renderer.errors, ["預覽自己的"])


class Saved(unittest.TestCase):
    def test_nothing_is_left_beside_the_project_when_it_cannot_be_saved(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "p.kcut")
            img = QImage(8, 8, QImage.Format_RGB32)
            img.fill(QColor("red"))
            thumbnail.save_image(img, path)
            out = workspace.thumbnail_file(path)
            with open(out, "rb") as f:
                before, there = f.read(), os.listdir(os.path.dirname(out))

            def half(part, _kind):
                with open(part, "wb") as f:
                    f.write(b"half")
                return False
            for what in (mock.patch.object(QImage, "save", side_effect=half), mock.patch.object(thumbnail.os, "replace", side_effect=PermissionError)):
                with self.subTest(what=str(what)), what, self.assertRaises(OSError):
                    thumbnail.save_image(img, path)
                self.assertEqual(os.listdir(os.path.dirname(out)), there)
                with open(out, "rb") as f:
                    self.assertEqual(f.read(), before)


class InTheWindow(unittest.TestCase):
    def setUp(self):
        self.win = win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        self.dir = tempfile.mkdtemp()
        self.path = workspace.project_file(self.dir, "A")

    def wait(self, cond, seconds=30):
        end = time.time() + seconds
        while time.time() < end and not cond():
            APP.processEvents()
            time.sleep(0.01)
        self.assertTrue(cond(), self.win.statusBar().currentMessage())

    def open(self, p):
        self.win.set_project(p)
        self.win.path = self.path
        workspace.save(self.win.proj, self.path)

    def thumb(self):
        return thumbnail.load(self.path)

    def test_saving_draws_it_on_the_render_thread(self):
        p = with_compound(picture_clip("#0000ff"))
        self.open(p)
        import threading
        drawn_on = []
        real = thumbnail.draw

        def draw(*a, **k):
            drawn_on.append(threading.current_thread() is threading.main_thread())
            return real(*a, **k)

        with mock.patch.object(thumbnail, "draw", draw):
            self.assertTrue(self.win.save_project())
            self.wait(lambda: self.thumb() is not None)
        self.assertEqual(drawn_on, [False])
        self.assertEqual(middle(self.thumb()), "#0000ff")

    def test_a_save_just_before_closing_still_draws_it(self):
        self.open(with_compound(picture_clip("#00ff00")))
        self.win.save_project()
        self.win.close()
        self.wait(lambda: self.thumb() is not None, 10)
        self.assertEqual(middle(self.thumb()), "#00ff00")

    def test_locked_preview_does_not_stop_a_saves_thumbnail(self):
        self.open(with_compound(picture_clip("#ff00ff")))
        self.win.player.worker.set_locked(True)
        self.win.save_project()
        self.wait(lambda: self.thumb() is not None)
        self.assertEqual(middle(self.thumb()), "#ff00ff")

    def test_the_current_frame_is_drawn_whole(self):
        p = proj()
        p["tracks"] = [{"id": "t0", "kind": "video", "name": "v", "clips": [picture_clip("#ffff00")]}]
        self.open(p)
        self.win.preview.show_image(None)                    # (nothing shown yet: it does not matter)
        self.win.thumbnail_from_frame()
        self.wait(lambda: self.thumb() is not None)
        got = self.thumb()
        self.assertEqual(got.width(), thumbnail.WIDTH)
        for x, y in ((2, 2), (got.width() - 3, got.height() - 3), (got.width() // 2, got.height() // 2)):
            self.assertEqual(got.pixelColor(x, y).name(), "#ffff00")         # no margin round the canvas

    def test_locked_the_picture_shown_is_saved_cut_to_the_canvas(self):
        p = proj()
        self.open(p)
        shown = QImage(120, 72, QImage.Format_RGBA8888)          # the canvas 100 x 60 with a margin of 0.1 round it
        shown.fill(QColor("#000000"))
        for y in range(6, 66):
            for x in range(10, 110):
                shown.setPixelColor(x, y, QColor("#00ffff"))
        shown.setText("margin", "0.1")
        self.win.preview.show_image(shown)
        with mock.patch.object(self.win.preview_lock, "on", True), mock.patch.object(thumbnail, "draw") as draw:
            self.win.thumbnail_from_frame()
        draw.assert_not_called()                                  # nothing is computed while locked
        got = self.thumb()
        self.assertEqual((got.width(), got.height()), (100, 60))
        self.assertEqual(got.pixelColor(0, 0).name(), "#00ffff")

    def test_a_video_frame_is_in_it(self):
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            self.skipTest("no ffmpeg")
        movie = os.path.join(self.dir, "m.mp4")
        subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=c=0x00c800:s=64x36:r=30:d=1", "-pix_fmt", "yuv420p", movie],
                       check=True, timeout=60)
        self.open(with_compound(clip("v", 0, S, type="video", media={"path": movie, "width": 64, "height": 36,
                                                                     "duration_us": S, "has_audio": False})))
        self.win.save_project()
        self.wait(lambda: self.thumb() is not None)
        c = self.thumb().pixelColor(240, 100)
        self.assertTrue(c.green() > 150 and c.red() < 40 and c.blue() < 40, c.name())

    def test_it_waits_while_a_sound_is_measured(self):
        self.open(with_compound(picture_clip("#808000")))
        meter = self.win.sound_meter
        with mock.patch.object(soundmeter, "wanted", lambda root: True), mock.patch.object(self.win.player.worker, "queue_side") as queue:
            meter.running = ("thread", mock.Mock(), mock.Mock())
            self.win.update_thumbnail()
            queue.assert_not_called()
            self.win._thumbnails_ready()
            queue.assert_not_called()
            meter.running = None
            meter.busy.emit(False)
            self.wait(lambda: queue.called, 5)
        self.assertEqual(queue.call_args[0][0], ("thumbnail", self.path))

    def test_the_old_one_stays_when_the_new_one_is_not_whole(self):
        old = QImage(16, 9, QImage.Format_RGB32)
        old.fill(QColor("#123456"))
        p = with_compound(clip("v", 0, S, type="video", media={"path": "/nowhere/gone.mp4", "width": 64, "height": 36,
                                                              "duration_us": S, "has_audio": False}))
        self.open(p)
        thumbnail.save_image(old, self.path)
        self.win.save_project()
        self.wait(lambda: "縮圖沒有更新" in self.win.statusBar().currentMessage())
        self.assertEqual(middle(self.thumb()), "#123456")


if __name__ == "__main__":
    unittest.main()
