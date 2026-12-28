"""仍然匯出: the export window's question about files that cannot be read (unread_dialog.py). A real export through MLT, with a picture in
the project that is broken: what is asked, that 取消 is what Enter, Esc and closing it mean, and what the film has when it goes on."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401
import numpy as np  # noqa: E402
from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import test_upright as files  # noqa: E402
from kiasecut import build, gpu, renderexport  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402
from kiasecut.ui import window_export  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from test_mlt_fit import mlt_works  # noqa: E402
from test_mlt_unread import clip, project_of, track  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = files.S


@unittest.skipUnless(find_ffmpeg() and mlt_works(), "no ffmpeg or MLT")
class Question(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp().replace("\\", "/")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.good, self.bad, self.unseen = files.photo(self.tmp, 1, ".png"), f"{self.tmp}/bad.png", f"{self.tmp}/unseen.png"
        with open(self.good, "rb") as fh:
            head = fh.read(40)
        for path in (self.bad, self.unseen):
            with open(path, "wb") as fh:
                fh.write(head)
        self.win = win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        win.cache_dir = lambda: os.path.join(self.tmp, "cache")
        win.show()
        self.told, self.asked = [], []
        for name in ("information", "warning", "critical"):
            self.patch(QMessageBox, name, lambda *a, name=name: self.told.append((name, a[1], a[2])))
        self.patch(gpu, "mlt_video_opts", lambda *a: None)
        self.out = f"{self.tmp}/film.mp4"

    def patch(self, owner, name, new):
        p = mock.patch.object(owner, name, new)
        p.start()
        self.addCleanup(p.stop)

    def export(self, project, answer):
        """The export of all of project; answer(box): what is done with the question."""
        self.assertFalse(renderexport.needs_renderer(project))
        self.win.set_project(project)
        test, real = self, window_export.ExportDialog.exec

        def run(dlg):
            dlg.path.setText(test.out)
            QTimer.singleShot(0, dlg.accept)
            return real(dlg)
        self.patch(window_export.ExportDialog, "exec", run)

        def look():
            box = APP.activeModalWidget()
            if isinstance(box, QMessageBox) and box.isVisible() and not test.asked:
                test.asked.append((box.windowTitle(), box.text(), box.defaultButton().text(), [b.text() for b in box.buttons()]))
                answer(box)
        timer = QTimer()
        timer.timeout.connect(look)
        timer.start(50)
        self.addCleanup(timer.stop)
        self.win.export()
        end = time.monotonic() + 40
        while self.win.export_panel is not None and time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.005)
        APP.processEvents()
        self.assertIsNone(self.win.export_panel)

    def broken(self):
        """0 - 1 s the good picture, 1 - 2 s the broken one; one more broken on a hidden track."""
        return project_of(track("主要", clip("a", self.good), clip("b", self.bad, start=S)), track("藏起來", clip("c", self.unseen), hidden=True))

    def test_going_on(self):
        self.export(self.broken(), lambda box: next(b for b in box.buttons() if b.text() == "仍然匯出").click())
        (title, text, default, buttons), = self.asked
        self.assertEqual((title, default, sorted(buttons)), ("有檔案讀不到", "取消", sorted(["取消", "仍然匯出"])))
        self.assertIn(f"{self.bad}\n    軌道「主要」 00:01.00 – 00:02.00", text)
        self.assertNotIn("unseen", text)
        (kind, title, text), = self.told
        self.assertEqual((kind, title), ("information", "匯出完成"))
        self.assertIn(f"這幾段是空的，因為檔案讀不到：\n{self.bad}\n    軌道「主要」 00:01.00 – 00:02.00", text)
        raw = subprocess.run([find_ffmpeg(), "-v", "error", "-i", self.out, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=60).stdout
        got = np.frombuffer(raw, np.uint8).reshape(20, files.UP[1], files.UP[0], 3)
        self.assertEqual([files.look(f) for f in got[:10]], [files.LOOK] * 10)
        self.assertLess(int(got[10:].max()), 20, "black, not white and not the picture before")

    def test_a_picture_made_smaller_is_told(self):
        self.patch(build, "FFMPEG_MOST", 1000)
        self.patch(build, "BIG_PX", 144)
        self.export(project_of(track("主要", clip("a", self.good))), lambda box: None)
        self.assertEqual(self.asked, [])
        (kind, title, text), = self.told
        self.assertEqual((kind, title), ("information", "匯出完成"))
        w, h = files.UP
        k = (144 / (w * h)) ** 0.5
        self.assertIn(f"這些圖片太大，縮小後才匯出：\n{self.good}\n    {w}×{h} → {round(w * k)}×{round(h * k)}", text)

    def test_cancel_is_what_everything_else_means(self):
        with open(self.out, "wb") as fh:
            fh.write(b"the film before")
        self.patch(QMessageBox, "question", lambda *a: QMessageBox.Yes)          # (覆寫嗎)
        for name, answer in (("enter", lambda box: QTest.keyClick(box, Qt.Key_Return)), ("esc", lambda box: QTest.keyClick(box, Qt.Key_Escape)),
                             ("closed", lambda box: box.close())):
            with self.subTest(name):
                self.asked.clear()
                self.export(self.broken(), answer)
                self.assertEqual(len(self.asked), 1)
                self.assertEqual(self.told, [])
                with open(self.out, "rb") as fh:
                    self.assertEqual(fh.read(), b"the film before")
                self.assertEqual([f for f in os.listdir(self.tmp) if f.startswith(".kiasecut-render")], [])

    def test_stopped_while_it_asks(self):
        """(low memory stops an export by itself: the question goes too)"""
        self.export(self.broken(), lambda box: self.win.export_panel.cancel())
        self.assertEqual((len(self.asked), os.path.exists(self.out)), (1, False))
        self.assertIsNone(APP.activeModalWidget())

    def test_nothing_is_asked_about_what_is_not_drawn(self):
        self.export(project_of(track("主要", clip("a", self.good)), track("藏起來", clip("c", self.unseen), hidden=True)), lambda box: box.close())
        self.assertEqual(self.asked, [])
        self.assertEqual([t[:2] for t in self.told], [("information", "匯出完成")])
        self.assertNotIn("讀不到", self.told[0][2])


if __name__ == "__main__":
    unittest.main()
