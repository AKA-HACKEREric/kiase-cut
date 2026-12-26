"""An export goes on after its dialog was closed, and what ends it (done, failed, the progress) does not need the dialog: it may be gone
by then. On 2026-12-21 and 2026-12-26 the program crashed as an export ended, the film whole: closedwindows.py had deleted the dialog,
and done() asked it for the format. The real dialog is run here, and deleted while the export is under way."""
import os
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401
import shiboken6  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from kiasecut import assets, edit, library, project, renderexport  # noqa: E402
from kiasecut.ui import closedwindows, window_export  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000


def pump(until, secs=20.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        APP.processEvents()
        if until():
            return True
        time.sleep(0.005)
    return False


def touching(code, name="dlg", inside=False):
    """The functions inside a function (its callbacks) that use its variable `name`."""
    out = [code.co_name] if inside and name in code.co_freevars else []
    for c in code.co_consts:
        if isinstance(c, types.CodeType):
            out += touching(c, name, True)
    return out


class ExportDialogGoneTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.win = win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        win.cache_dir = lambda: os.path.join(self.dir, "cache")
        win.show()
        self.boxes, self.dialogs = [], []
        for name in ("information", "warning", "critical"):
            self.patch(QMessageBox, name, lambda *a, name=name: self.boxes.append((name, a[1], a[2])))
        p = project.new(320, 180, 10)
        a = assets.normalize({"family": "rect", "w": 60, "h": 40, "color": "#22cc44"})
        self.clip = library.clip_from(assets.item(a, ""), 0)
        self.clip.update(asset=a, id=edit.new_clip_id(), duration_us=1 * S)
        edit.add_track(p, "video")["clips"].append(self.clip)
        project.refresh_duration(p)
        win.set_project(p)
        self.go, self.begun = threading.Event(), threading.Event()
        self.addCleanup(self.go.set)

    def patch(self, owner, name, new):
        p = mock.patch.object(owner, name, new)
        p.start()
        self.addCleanup(p.stop)

    def answer(self, cls, path):
        """The dialogs of class cls are really run, given path and OK'd."""
        test, real = self, cls.exec

        def run(dlg):
            dlg.path.setText(path)
            test.dialogs.append(shiboken6.getCppPointer(dlg)[0])
            dlg.destroyed.connect(lambda *_: test.dialogs.append("gone"))
            QTimer.singleShot(0, dlg.accept)
            return real(dlg)
        self.patch(cls, "exec", run)

    def held(self, result):
        """What an export runs instead of drawing: it waits for self.go, then gives or raises result."""
        def run(*a, **k):
            self.begun.set()
            self.go.wait(20)
            if isinstance(result, Exception):
                raise result
            if k.get("write", True) and isinstance(result, dict):
                with open(a[1], "wb") as fh:
                    fh.write(b"film")
                a[7](1.0)
                return dict(result, done=a[1])
            return result
        return run

    def film(self, result, end):
        self.patch(renderexport, "uses_mlt", lambda _spec: False)
        self.patch(renderexport, "export", self.held(result))
        out = os.path.join(self.dir, "film.mp4")
        self.answer(window_export.ExportDialog, out)
        self.win.export()
        self.assertTrue(pump(self.begun.is_set))
        end()
        self.go.set()
        self.assertTrue(pump(lambda: self.win.export_panel is None and self.boxes))
        return out

    def delete(self):
        """The dialog, deleted as closedwindows.py deleted it."""
        dlg = next((d for d in APP.topLevelWidgets() if isinstance(d, (window_export.ExportDialog, window_export.StillDialog))), None)
        if dlg is not None:                       # (nothing holds it any more: gone by itself)
            dlg.deleteLater()
            del dlg
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(self.dialogs[-1], "gone")

    def test_done(self):
        out = self.film({"elapsed": 1.0, "encoder": "x264"}, self.delete)
        self.assertEqual([b[:2] for b in self.boxes], [("information", "匯出完成")])
        self.assertIn("320×180，10 fps，x264", self.boxes[0][2])
        self.assertTrue(os.path.isfile(out))

    def test_failed(self):
        self.film(RuntimeError("the disk is full"), self.delete)
        self.assertEqual([b[:2] for b in self.boxes], [("critical", "匯出失敗")])
        self.assertIn("the disk is full", self.boxes[0][2])

    def test_a_long_export_that_is_swept_over(self):
        """What happened: longer than closedwindows.SWEEP_MS."""
        def sweep():
            closedwindows.sweep()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.film({"elapsed": 30.0}, sweep)
        self.assertEqual([b[:2] for b in self.boxes], [("information", "匯出完成")])

    def test_stills(self):
        for result, kind in (([], None), (RuntimeError("no room"), "warning")):
            del self.boxes[:]
            self.go.clear()
            self.begun.clear()
            self.patch(renderexport, "still", self.held(result))
            self.answer(window_export.StillDialog, os.path.join(self.dir, "one.png"))
            self.win.export_still()
            self.assertTrue(pump(self.begun.is_set))
            self.delete()
            self.go.set()
            self.assertTrue(pump(lambda: not self.win.tasks))
            self.assertEqual([b[0] for b in self.boxes], [kind] if kind else [])

    def test_a_batch_of_stills(self):
        comp = {"name": "A", "width": 32, "height": 18, "tracks": [], "static": True, "duration_us": S}
        self.patch(renderexport, "static_view", lambda *a: ({"tracks": [], "fps": 10}, 0))
        self.patch(renderexport, "still", self.held(RuntimeError("no room")))
        self.answer(window_export.StillDialog, self.dir)
        self.win.export_stills([("A", comp, None)])
        self.assertTrue(pump(self.begun.is_set))
        self.delete()
        self.go.set()
        self.assertTrue(pump(lambda: self.boxes))
        self.assertEqual(self.boxes[0][:2], ("warning", "匯出靜態片段圖片"))
        self.assertIn("no room", self.boxes[0][2])

    def test_no_callback_uses_its_dialog(self):
        """Of every export: what they need of the dialog is asked before they start."""
        found = {name: touching(fn.__code__) for name, fn in vars(window_export.ExportWindow).items() if isinstance(fn, types.FunctionType)}
        self.assertEqual({k: v for k, v in found.items() if v}, {})

    def test_the_check_sees_one(self):
        def export():
            dlg = object()

            def done():
                return lambda: dlg
            return done
        self.assertTrue(touching(export.__code__))


if __name__ == "__main__":
    unittest.main()
