"""While a video is exported: the RAM preview is off and emptied and the preview draws nothing; the export's progress
covers the preview, with the picture of the frame it has reached and its number (with the preview locked, only the
number and the bar); nothing else can be worked; and done, stopped or failed, everything is as it was."""
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QSettings, Qt  # noqa: E402
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tempfile.mkdtemp())
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp())
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

from kiasecut import formats, gpu, project, renderexport  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402
from kiasecut.ui import main_window  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402

APP = QApplication.instance() or QApplication([])
HOME = tempfile.mkdtemp()                       # (never the user's own Library and root folder)
MainWindow.app_root = lambda self: HOME
MainWindow.default_library_root = lambda self: os.path.join(HOME, "Library")

S = 1_000_000
W, H, FPS = 160, 90, 10
SECONDS = 3
FRAMES = SECONDS * FPS


def mlt_works():
    try:
        from kiasecut.mltlib import Mlt
        Mlt()
        return True
    except Exception:
        return False


def pump(until, seconds=30.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        APP.processEvents()
        if until():
            return True
        time.sleep(0.01)
    return False


def rest(seconds=0.4):
    pump(lambda: False, seconds)


@unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
class ExportPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.picture = os.path.join(cls.dir, "red.png")
        img = QImage(W, H, QImage.Format_RGB32)
        img.fill(QColor("#d01010"))
        img.save(cls.picture)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def proj(self, blend):
        """A picture moving across; with blend, one only KiaseCut's renderer exports (else MLT does)."""
        p = project.new(W, H, FPS)
        clip = {"id": "c1", "type": "image", "name": "red", "start_us": 0, "duration_us": SECONDS * S, "source_start_us": 0,
                "media": {"path": self.picture, "width": W, "height": H},
                "transform": {"x": {"keys": [[0, -0.5, 0, 0, 0, 0], [SECONDS * S, 0.5, 0, 0, 0, 0]]}, "y": 0.0,
                              "scale": 0.5, "rotation": 0.0, "opacity": 1.0}}
        if blend:
            clip["blend"] = "screen"
        p["tracks"] = [{"id": "t1", "kind": "video", "name": "v", "clips": [clip]}]
        project.refresh_duration(p)
        return project.link(p)

    def setUp(self):
        was = gpu.enabled
        self.addCleanup(setattr, gpu, "enabled", was)
        self.win = win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        gpu.enabled = False
        win.relink = lambda pr: True
        win.cache_dir = lambda: os.path.join(self.dir, "cache")
        win.resize(1200, 800)
        win.show()
        self.worker = win.player.worker
        self.boxes = []
        for name in ("information", "warning", "critical"):
            patch = mock.patch.object(QMessageBox, name, lambda *a, name=name: self.boxes.append((name, a[2])))
            patch.start()
            self.addCleanup(patch.stop)
        self.out = os.path.join(self.dir, f"{self.id().rsplit('.', 1)[-1]}.mp4")
        self.addCleanup(lambda: os.path.exists(self.out) and os.remove(self.out))
        # the export dialog, answered: the whole film at the project's size
        for name, fn in (("exec", lambda dlg: QDialog.Accepted),
                         ("result_options", lambda dlg: (self.out, 0.0, SECONDS * S, {"width": W, "height": H, "fps": FPS},
                                                         {"crf": 28, "preset": "ultrafast"})),
                         ("frames", lambda dlg: (0, FRAMES - 1)),
                         ("spec", lambda dlg: {"format": "mp4_h264", "audio": True})):
            patch = mock.patch.object(main_window.ExportDialog, name, fn)
            patch.start()
            self.addCleanup(patch.stop)
        # the export waits half way through till it is let go
        self.halfway, self.go = threading.Event(), threading.Event()
        self.addCleanup(self.go.set)
        self.shown = []
        self.worker.frameReady.connect(lambda _img, pos: self.shown.append(pos))

    def open(self, blend=True):
        self.win.set_project(self.proj(blend))
        self.assertTrue(pump(lambda: self.shown))
        self.worker.set_cache(True, True, 0.25)
        self.assertTrue(pump(lambda: self.worker.cache.bytes > 0 and self.worker.filling is None))
        rest()

    def held_export(self, fail=None):
        """renderexport.export that stops after half the frames until self.go; fail: it then fails with that. One that
        stops has begun its file (or its first picture), whether ffmpeg got as far or not."""
        real = renderexport._pictures

        def pictures(*a):
            a = list(a)
            on_picture = a[14]

            def held(i, img):
                on_picture(i, img)
                if i == FRAMES // 2:
                    self.halfway.set()
                    self.go.wait(60)
                    if fail:
                        raise RuntimeError(fail)

            a[14] = held
            try:
                return real(*a)
            except RuntimeError:
                begun = self.shot(os.path.splitext(a[1])[0], 0) if a[2].kind == "sequence" else a[1]
                with open(begun, "ab") as fh:
                    fh.write(b"half a film")
                raise

        patch = mock.patch.object(renderexport, "_pictures", pictures)
        patch.start()
        self.addCleanup(patch.stop)

    def check_exporting(self):
        win, worker = self.win, self.worker
        panel = win.export_panel
        self.assertTrue(worker.exporting)
        self.assertTrue(pump(lambda: worker.cache.bytes == 0 and worker.bar_sent == []))       # (emptied)
        self.assertEqual(worker.cache.positions(worker._cache_key(*worker._geometry())), [])
        self.assertIs(panel.parentWidget(), win.preview)
        self.assertEqual(panel.geometry(), win.preview.rect())
        self.assertTrue(panel.isVisible())
        del self.shown[:]
        win.rebuild()                                        # (a measurement that came in, say)
        worker.request_seek(5)
        worker.set_cache(True, True, 0.25)
        rest(0.8)
        self.assertEqual(self.shown, [])                     # (nothing drawn)
        self.assertEqual(worker.cache.bytes, 0)              # (nothing kept, nothing drawn ahead)
        win.status.refresh()
        self.assertEqual(win.status.strip.text("cache"), "快取 匯出中停用")
        self.assertIn("匯出中", win.status.strip.text("jobs"))

    def check_restored(self):
        win, worker = self.win, self.worker
        self.assertTrue(pump(lambda: win.export_panel is None))
        self.assertFalse(worker.exporting)
        self.assertTrue(pump(lambda: self.shown))                    # (the frame at the playhead again)
        self.assertTrue(pump(lambda: worker.cache.bytes > 0))        # (the RAM preview works again)
        self.assertTrue(all(a.isEnabled() for a in win.menuBar().actions()))
        self.assertNotIn("export", win.status.tasks)
        QTest.keyClick(win.timeline, Qt.Key_Right)
        self.assertTrue(pump(lambda: win.pos != 0, 3), "keys work again")

    def test_done(self):
        self.open()
        self.held_export()
        win = self.win
        win.export()
        self.assertTrue(pump(self.halfway.is_set))
        panel = win.export_panel
        self.check_exporting()
        self.assertTrue(pump(lambda: panel.picture.image is not None and panel.done_frames() > 0))
        img = panel.picture.image
        self.assertGreater(max(QColor(img.pixel(x, H // 2)).red() for x in range(img.width())), 100)   # (the exported picture)
        self.assertRegex(panel.frames_lbl.text(), rf"^第 \d+ / {FRAMES} 格$")
        self.go.set()
        self.check_restored()
        self.assertEqual([b[0] for b in self.boxes], ["information"])
        self.assertTrue(os.path.getsize(self.out) > 0)

    def test_cancel(self):
        self.open()
        self.held_export()
        self.win.export()
        self.assertTrue(pump(self.halfway.is_set))
        self.win.export_panel.cancel_btn.click()
        self.go.set()
        self.check_restored()
        self.assertEqual(self.boxes, [])
        self.assertFalse(os.path.exists(self.out))

    def answer(self, button):
        """The 要覆蓋嗎 question, answered with button; the questions asked."""
        asked = []
        patch = mock.patch.object(QMessageBox, "question", lambda *a: asked.append(a[2]) or button)
        patch.start()
        self.addCleanup(patch.stop)
        return asked

    def old_file(self):
        with open(self.out, "wb") as fh:
            fh.write(b"the export made before")

    def left_behind(self):
        return [n for n in os.listdir(self.dir) if n.startswith(".kiasecut-render-")]

    def test_a_file_that_is_there_is_asked_about(self):
        self.open()
        self.old_file()
        asked = self.answer(QMessageBox.No)
        self.win.export()
        self.assertEqual(len(asked), 1)
        self.assertIn(os.path.basename(self.out), asked[0])
        self.assertIsNone(self.win.export_panel)
        with open(self.out, "rb") as fh:
            self.assertEqual(fh.read(), b"the export made before")

    def test_cancel_leaves_the_file_that_was_there(self):
        self.open()
        self.held_export()
        self.old_file()
        self.answer(QMessageBox.Yes)
        self.win.export()
        self.assertTrue(pump(self.halfway.is_set))
        with open(self.out, "rb") as fh:
            self.assertEqual(fh.read(), b"the export made before")       # (whole until the new one is)
        self.win.export_panel.cancel_btn.click()
        self.go.set()
        self.check_restored()
        with open(self.out, "rb") as fh:
            self.assertEqual(fh.read(), b"the export made before")
        self.assertEqual(self.left_behind(), [])

    def test_failure_leaves_the_file_that_was_there(self):
        self.open()
        self.held_export(fail="壞掉了")
        self.old_file()
        self.answer(QMessageBox.Yes)
        self.win.export()
        self.assertTrue(pump(self.halfway.is_set))
        self.go.set()
        self.check_restored()
        self.assertEqual(self.boxes[0][0], "critical")
        with open(self.out, "rb") as fh:
            self.assertEqual(fh.read(), b"the export made before")
        self.assertEqual(self.left_behind(), [])

    def test_done_takes_the_place_of_the_file_that_was_there(self):
        self.open()
        self.old_file()
        self.answer(QMessageBox.Yes)
        self.win.export()
        self.check_restored()
        self.assertEqual([b[0] for b in self.boxes], ["information"])
        self.assertGreater(os.path.getsize(self.out), 1000)
        self.assertEqual(self.left_behind(), [])

    def test_not_over_a_file_the_project_uses(self):
        self.open()
        asked = self.answer(QMessageBox.Yes)
        before = os.path.getsize(self.picture)
        with mock.patch.object(main_window.ExportDialog, "result_options",
                               lambda dlg: (self.picture, 0.0, SECONDS * S, {"width": W, "height": H, "fps": FPS}, {})):
            self.win.export()
        self.assertIsNone(self.win.export_panel)
        self.assertEqual((asked, [b[0] for b in self.boxes]), ([], ["warning"]))
        self.assertEqual(os.path.getsize(self.picture), before)

    def sequence(self, old):
        """The export dialog answered with a picture sequence, its folder holding the first `old` pictures of an export made before;
        the folder."""
        folder = os.path.splitext(self.out)[0]
        self.addCleanup(shutil.rmtree, folder, True)
        os.makedirs(folder)
        for i in range(old):
            with open(self.shot(folder, i), "wb") as fh:
                fh.write(b"old")
        for name, fn in (("spec", lambda dlg: {"format": "png_seq", "audio": False}),
                         ("format", lambda dlg: formats.get("png_seq"))):
            patch = mock.patch.object(main_window.ExportDialog, name, fn)
            patch.start()
            self.addCleanup(patch.stop)
        return folder

    def shot(self, folder, i):
        return os.path.join(folder, f"{os.path.basename(folder)}_{i:05d}.png")

    def old_shots(self, folder):
        """The numbers of the pictures that are still those of the export made before."""
        out = []
        for i in range(100):
            if os.path.exists(self.shot(folder, i)):
                with open(self.shot(folder, i), "rb") as fh:
                    if fh.read() == b"old":
                        out.append(i)
        return out

    def test_a_sequence_asks_about_pictures_that_are_there(self):
        self.open()
        folder = self.sequence(FRAMES + 5)
        asked = self.answer(QMessageBox.No)
        self.win.export()
        self.assertEqual(len(asked), 1)
        self.assertIn(f" {FRAMES} ", asked[0])                               # (those it would write over)
        self.assertIn(" 5 ", asked[0])                                       # (and those that would stay)
        self.assertIsNone(self.win.export_panel)
        self.assertEqual(self.old_shots(folder), list(range(FRAMES + 5)))

    def test_a_sequence_cancelled_leaves_the_pictures_that_were_there(self):
        self.open()
        self.held_export()
        folder = self.sequence(FRAMES)
        self.answer(QMessageBox.Yes)
        self.win.export()
        self.assertTrue(pump(self.halfway.is_set))
        self.win.export_panel.cancel_btn.click()
        self.go.set()
        self.check_restored()
        self.assertEqual(self.old_shots(folder), list(range(FRAMES)))
        self.assertEqual(self.left_behind(), [])

    def test_a_sequence_that_fails_leaves_the_pictures_that_were_there(self):
        self.open()
        self.held_export(fail="壞掉了")
        folder = self.sequence(FRAMES)
        self.answer(QMessageBox.Yes)
        self.win.export()
        self.assertTrue(pump(self.halfway.is_set))
        self.go.set()
        self.check_restored()
        self.assertEqual(self.boxes[0][0], "critical")
        self.assertEqual(self.old_shots(folder), list(range(FRAMES)))
        self.assertEqual(self.left_behind(), [])

    def test_a_sequence_done_takes_the_place_of_its_own_pictures_only(self):
        self.open()
        folder = self.sequence(FRAMES + 5)
        with open(os.path.join(folder, "notes.txt"), "wb") as fh:
            fh.write(b"mine")
        self.answer(QMessageBox.Yes)
        self.win.export()
        self.check_restored()
        self.assertEqual([b[0] for b in self.boxes], ["information"])
        self.assertIn(folder.replace("\\", "/"), self.boxes[0][1].replace("\\", "/"))
        self.assertEqual(self.old_shots(folder), list(range(FRAMES, FRAMES + 5)))
        self.assertEqual(len(os.listdir(folder)), FRAMES + 5 + 1)
        self.assertFalse(QImage(self.shot(folder, FRAMES - 1)).isNull())
        self.assertEqual(self.left_behind(), [])

    def test_a_sequence_in_a_new_folder_asks_nothing(self):
        self.open()
        folder = self.sequence(0)
        os.rmdir(folder)
        asked = self.answer(QMessageBox.No)
        self.win.export()
        self.check_restored()
        self.assertEqual(asked, [])
        self.assertEqual(sorted(os.listdir(folder)), [os.path.basename(self.shot(folder, i)) for i in range(FRAMES)])

    def test_a_sequence_not_over_a_picture_the_project_uses(self):
        folder = self.sequence(0)
        with mock.patch.object(self, "picture", self.shot(folder, 3)):
            shutil.copy(type(self).picture, self.picture)
            self.open()
            asked = self.answer(QMessageBox.Yes)
            before = os.path.getsize(self.picture)
            self.win.export()
            self.assertIsNone(self.win.export_panel)
            self.assertEqual((asked, [b[0] for b in self.boxes]), ([], ["warning"]))
            self.assertIn(os.path.basename(self.picture), self.boxes[0][1])
            self.assertEqual((os.listdir(folder), os.path.getsize(self.picture)), ([os.path.basename(self.picture)], before))

    def test_failure(self):
        self.open()
        self.held_export(fail="壞掉了")
        self.win.export()
        self.assertTrue(pump(self.halfway.is_set))
        self.check_exporting()
        self.go.set()
        self.check_restored()
        self.assertEqual(self.boxes[0][0], "critical")
        self.assertIn("壞掉了", self.boxes[0][1])

    def test_nothing_else_can_be_worked(self):
        self.open()
        self.held_export()
        win = self.win
        win.export()
        self.assertTrue(pump(self.halfway.is_set))
        pos, playing = win.pos, []
        self.worker.stateChanged.connect(playing.append)
        for target in (win.timeline, win.preview, win):
            for key in (Qt.Key_Space, Qt.Key_Right, Qt.Key_Delete, Qt.Key_Escape):
                QTest.keyClick(target, key)
        QTest.mouseClick(win.buttons["delete"], Qt.LeftButton)
        QTest.mouseClick(win.timeline, Qt.LeftButton, Qt.NoModifier, QPoint(win.timeline.width() // 2, 10))
        rest()
        self.assertEqual((win.pos, playing), (pos, []))
        self.assertEqual(len(win.proj["tracks"][0]["clips"]), 1)
        self.assertFalse(any(a.isEnabled() for a in win.menuBar().actions()))
        self.assertFalse(win.export_panel.cancelling)
        again = win.export_panel
        win.export()                                          # (no second one)
        self.assertIs(win.export_panel, again)
        self.assertFalse(win.close())                         # (closing asks the export to stop first)
        self.assertTrue(again.cancelling)
        self.assertTrue(win.isVisible())
        self.go.set()
        self.assertTrue(pump(lambda: win.export_panel is None))

    def test_locked_only_the_number_goes_on(self):
        self.open()
        self.held_export()
        win = self.win
        win.preview_lock.set(True)
        win.export()
        panel = win.export_panel
        self.assertTrue(panel.picture.locked)
        self.assertTrue(pump(self.halfway.is_set))
        self.assertTrue(pump(lambda: panel.done_frames() > 0))
        rest()
        self.assertIsNone(panel.picture.image)
        self.assertGreater(panel.bar.value(), 0)
        win.preview_lock.set(False)                            # (unlocked during the export: pictures again)
        self.assertFalse(panel.picture.locked)
        del self.shown[:]
        rest()
        self.assertEqual(self.shown, [])                       # (the preview itself still draws nothing)
        self.go.set()
        self.assertTrue(pump(lambda: win.export_panel is None))
        self.assertTrue(pump(lambda: self.shown))

    def test_still_locked_after_the_export(self):
        self.open()
        win = self.win
        win.preview_lock.set(True)
        rest()
        del self.shown[:]
        win.export()
        self.assertTrue(pump(lambda: win.export_panel is None))
        rest()
        self.assertEqual(self.shown, [])
        self.assertTrue(win.preview.locked)
        win.preview_lock.set(False)
        self.assertTrue(pump(lambda: self.shown))

    @unittest.skipUnless(mlt_works(), "no MLT")
    def test_mlt_export_gets_a_picture_drawn_beside_it(self):
        self.open(blend=False)
        self.assertFalse(renderexport.needs_renderer(self.win.proj))
        from kiasecut.client import EngineClient
        real = EngineClient.export
        pictured = []

        def export(engine, *a, **kw):
            end = time.monotonic() + 30                        # (held till the picture is up, then really encoded)
            while not pictured and time.monotonic() < end:
                time.sleep(0.05)
            return real(engine, *a, **kw)

        with mock.patch.object(EngineClient, "export", export):
            self.win.export()
            panel = self.win.export_panel
            self.assertTrue(pump(lambda: panel.picture.image is not None))
            self.assertEqual((panel.picture.image.width(), panel.picture.image.height()), (W, H))
            self.assertEqual(self.worker.cache.bytes, 0)
            pictured.append(True)
            self.check_restored()
        self.assertEqual([b[0] for b in self.boxes], ["information"])
        self.assertFalse([t for t in threading.enumerate() if t.name == "export picture"])


if __name__ == "__main__":
    unittest.main()
