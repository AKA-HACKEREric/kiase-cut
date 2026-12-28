"""An export from the window, answered as it opens (MP4 / H.264), of a project that is nothing but cuts into a file of test_unlisted_files.py
(.ts, .mpg). MLT makes that one, and searches such a file its own way: its pictures are other ones than the preview's. That is KNOWN and not
mended (test_cuts_alone); a project the program's own renderer makes, and an MP4 either way, have the right ones.
(Skipped without ffmpeg, OpenGL or MLT.)"""
import math
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from PySide6.QtWidgets import QDialog, QMessageBox  # noqa: E402

from kiasecut import gpu, renderexport  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402
from kiasecut.ui import main_window  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from tests import test_export_yuv as yuv, test_unlisted_files as files  # noqa: E402

S, W, H, FPS = yuv.S, yuv.W, yuv.H, yuv.FPS
AT = (0.5, 2.9, 1.7, 3.2)                       # seconds of the file: four cuts, not in order, of 5 frames
FRAMES = 5 * len(AT)


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL and yuv.mlt_works(), "needs ffmpeg, OpenGL 3.3 and MLT")
class WindowExportTests(files.Unlisted):
    MLT = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.home = tempfile.mkdtemp(dir=cls.dir)
        for name, value in (("app_root", lambda self: cls.home), ("default_library_root", lambda self: os.path.join(cls.home, "Library"))):
            p = mock.patch.object(MainWindow, name, value)
            p.start()
            cls.addClassCleanup(p.stop)
        cls.files["MP4"] = cls.video("thirty.mp4", ["-f", "lavfi", "-i", f"testsrc2=size={W}x{H}:rate={FPS}:duration=4"], "scale=out_color_matrix=bt709:out_range=tv,")
        cls.addClassCleanup(cls.files.pop, "MP4")

    def setUp(self):
        super().setUp()
        self.out, self.boxes = os.path.join(self.dir, "window.mp4"), []
        self.addCleanup(lambda: os.path.exists(self.out) and os.remove(self.out))
        answers = {"exec": lambda dlg: QDialog.Accepted, "frames": lambda dlg: (0, FRAMES - 1), "spec": lambda dlg: {"format": "mp4_h264", "audio": True},
                   "result_options": lambda dlg: (self.out, 0.0, FRAMES / FPS, {"width": W, "height": H, "fps": FPS}, {"crf": 12, "preset": "ultrafast"})}
        for of, name, value in ([(main_window.ExportDialog, n, v) for n, v in answers.items()] + [(gpu, "enabled", False)]
                                + [(QMessageBox, n, lambda *a, n=n: self.boxes.append((n, a[2]))) for n in ("information", "warning", "critical")]):
            p = mock.patch.object(of, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.win = MainWindow()
        self.addCleanup(self.win.close)
        self.addCleanup(setattr, self.win, "dirty", False)
        self.win.relink = lambda pr: True
        self.win.cache_dir = lambda: os.path.join(self.dir, "cache")
        self.win.show()

    def pump(self, until, seconds=60):
        end = time.monotonic() + seconds
        while not until() and time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.01)
        return until()

    def wrong(self, name, **more):
        """[(the frame, the picture the file has there, the one in the export)] where they are not the same; more: of each clip."""
        path, inf, want, light = self.of(name)
        proj = self.project([dict(self.clip(i, path, 5 * i, 5, **more), source_start_us=round(t * S)) for i, t in enumerate(AT)])
        self.assertEqual(renderexport.needs_renderer(proj), bool(more))
        self.win.set_project(proj)
        self.win.export()
        self.assertTrue(self.pump(lambda: self.win.export_panel is None and self.boxes))
        self.assertEqual([kind for kind, _text in self.boxes], ["information"], self.boxes)
        got = [self.nearest(y, light) for y, _c in yuv.planes(self.out)]
        right = [want[math.floor((round(t * S) + round(i * S / FPS)) * inf["fps"] / S + 1e-3)] for t in AT for i in range(5)]
        self.assertEqual(len(got), FRAMES)
        return [(i, a, b) for i, (a, b) in enumerate(zip(right, got)) if a != b]

    def test_an_mp4(self):
        """The same cuts into an MP4 are right, so what is wrong below is the file's kind."""
        self.assertEqual(self.wrong("MP4"), [])

    def test_with_an_effect(self):
        self.assertEqual(self.wrong("TS, 2.5 s between key frames", effects=[{"id": "e", "filter": "builtin:blur", "params": {"radius": 0.0}, "enabled": True}]), [])

    @unittest.expectedFailure
    def test_cuts_alone(self):
        """KNOWN: MLT's pictures of such a file are a frame late, or a later key frame's. An unexpected success: it is mended - take this mark
        away, and say so in CHANGELOG.md."""
        self.assertEqual(self.wrong("TS, 2.5 s between key frames"), [])


if __name__ == "__main__":
    unittest.main()
