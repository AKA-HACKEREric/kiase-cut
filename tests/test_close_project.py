"""專案管理器's 關閉目前專案: the editor goes back to how it is before a project is opened (nothing of the closed one left
on the timeline, in the library or in the preview), unsaved changes are asked about, another project opens after it, and the
manager's cards move a little a notch of the wheel."""
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QCloseEvent, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

from kiasecut import assets, library, project, workspace  # noqa: E402

APP = QApplication.instance() or QApplication([])


def wait(s=0.4):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.01)


class Closing(unittest.TestCase):
    def setUp(self):
        from kiasecut.ui.main_window import MainWindow
        self.tmp = library.norm(tempfile.mkdtemp(prefix="close-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.file = self.tmp + "/one/one.kiasecut.json"
        os.makedirs(self.tmp + "/one")
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, self.file)
        params = assets.make(assets.get("solid.2"), "#808080", "#000000", 640, 360)
        path = assets.store(workspace.media_dir(self.tmp + "/one"), params)
        c = library.place_item(p, assets.item(params, path), None, 0)
        c["asset"] = params
        workspace.save(p, self.file, backup=False)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("KIASECUT_NO_MANAGER_ON_CLOSE", None)          # (these tests are about that)
        self.win = MainWindow()
        self.addCleanup(self.close_window)
        self.assertTrue(self.win.open_path(self.file))
        wait()

    def close_window(self):
        self.win.dirty = False
        if self.win.proj is not None:
            self.win.close_project()
        self.win.close()

    def test_a_manager_that_is_open_loses_its_close_button_when_the_window_is_closed_by_hand(self):
        from kiasecut.ui.project_manager import ProjectManager
        dlg = ProjectManager(self.win, self.tmp, [], current=self.file, close_current=self.win.close_project_from_manager)
        self.addCleanup(dlg.deleteLater)
        dlg.show()
        self.win._manager = dlg
        self.assertTrue(dlg.close_btn.isVisible())
        self.win.close()                                      # (not through the manager's own button)
        wait(0.1)
        self.assertIsNone(self.win.proj)
        self.assertFalse(dlg.close_btn.isVisible())
        self.assertIsNone(dlg.current)
        self.win._manager = None

    def test_nothing_of_the_project_is_left(self):
        w = self.win
        w.timeline.set_selection({w.proj["tracks"][0]["clips"][0]["id"]}, w.proj["tracks"][0]["clips"][0]["id"])
        w.refresh_inspector()
        failed = []
        w.player.worker.failed.connect(failed.append)
        w.player.worker.set_playing(True)
        wait(0.2)
        self.assertTrue(w.close_project())
        wait()
        self.assertEqual((w.proj, w.path, w.root, w.history), (None, None, None, None))
        self.assertEqual(w.windowTitle(), "KiaseCut")
        self.assertEqual((w.timeline.rows, w.timeline.selected, w.tl_tabs.count()), ([], None, 0))
        self.assertIsNone(w.preview.img)
        self.assertIsNone(w.preview.view)
        self.assertIsNone(w.player.worker.view)
        self.assertFalse(w.player.worker.playing)
        w.toggle_play()                                      # (the keys of an editor with nothing open do nothing)
        w.save_project()
        w.rebuild()
        w.recheck_missing()
        w._autosave()
        w.timeline.grab()
        w.preview.grab()
        wait()
        self.assertEqual(failed, [])
        self.assertTrue(w.close_project())                   # (with nothing open: nothing to do)
        self.assertTrue(w.open_path(self.file))              # (and another opens after it)
        wait()
        self.assertIsNotNone(w.player.worker.view)
        self.assertEqual(len(w.timeline.rows), len(w.proj["tracks"]))

    def test_unsaved_changes_are_asked_about(self):
        w = self.win
        w.dirty = True
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            self.assertFalse(w.close_project())
        self.assertIsNotNone(w.proj)
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
            self.assertTrue(w.close_project())
        self.assertIsNone(w.proj)

    def test_closing_the_editor_returns_to_the_manager_and_can_open_again(self):
        w = self.win
        w.show()
        wait()
        callbacks = []
        with mock.patch("kiasecut.ui.main_window.QTimer.singleShot",
                        side_effect=lambda _delay, fn: callbacks.append(fn)):
            event = QCloseEvent()
            w.closeEvent(event)
        self.assertFalse(event.isAccepted())
        self.assertIsNone(w.proj)
        self.assertFalse(w.isVisible())
        callbacks = [c for c in callbacks if c != w._send_render_width]      # (the preview's width update is its own business)
        self.assertEqual(callbacks, [w.show_project_manager])

        dlg = mock.Mock()
        dlg.exec.return_value = QDialog.Accepted
        dlg.choice = ("open", self.file)
        dlg.new_location = None
        dlg.moved = dlg.removed = []
        with mock.patch("kiasecut.ui.window_project.ProjectManager", return_value=dlg), \
             mock.patch("kiasecut.ui.main_window.splash.finish"):
            callbacks[0]()
        self.assertIsNotNone(w.proj)
        self.assertTrue(w.isVisible())

    def test_closing_the_manager_without_a_project_exits(self):
        from kiasecut.ui.main_window import MainWindow
        w = self.win
        self.assertTrue(w.close_project())
        dlg = mock.Mock()
        dlg.exec.return_value = QDialog.Rejected
        dlg.choice = dlg.new_location = None
        dlg.moved = dlg.removed = []
        with mock.patch("kiasecut.ui.window_project.ProjectManager", return_value=dlg), \
             mock.patch("kiasecut.ui.main_window.splash.finish"), \
             mock.patch.object(MainWindow, "close", return_value=True) as close, \
             mock.patch.object(QApplication, "quit") as quit_app:
            w.show_project_manager()
        close.assert_called_once_with()
        quit_app.assert_called_once_with()

    def test_the_managers_button_and_wheel(self):
        from kiasecut.ui.project_manager import WHEEL_STEP, ProjectManager
        w = self.win
        for i in range(30):
            os.makedirs(f"{self.tmp}/p{i}")
            shutil.copy(self.file, f"{self.tmp}/p{i}/p{i}.kiasecut.json")
        w.show()
        wait()
        dlg = ProjectManager(w, self.tmp, [self.file], current=w.path, close_current=w.close_project_from_manager)
        self.addCleanup(dlg.deleteLater)
        dlg.show()
        wait()
        self.assertTrue(dlg.close_btn.isVisible())
        self.assertTrue(dlg._is_open(self.file))
        bar = dlg.list.verticalScrollBar()
        self.assertEqual(bar.singleStep(), WHEEL_STEP)
        self.assertGreater(bar.maximum(), 300)
        at = QPointF(50, 50)
        APP.sendEvent(dlg.list.viewport(), QWheelEvent(at, dlg.list.viewport().mapToGlobal(at), QPoint(), QPoint(0, -120),
                                                       Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
        wait(0.8)                                            # (the glide comes to rest)
        self.assertTrue(0 < bar.value() <= WHEEL_STEP * QApplication.wheelScrollLines(), bar.value())
        dlg.close_btn.trigger()
        wait()
        self.assertIsNone(w.proj)
        self.assertFalse(w.isVisible())
        self.assertTrue(dlg.isVisible())                     # (the manager stays)
        self.assertFalse(dlg.close_btn.isVisible())
        self.assertFalse(dlg._is_open(self.file))
        self.assertEqual(dlg.list.verticalScrollBar().singleStep(), WHEEL_STEP)
        dlg.close()

    def test_not_opening_missing_media_returns_to_manager(self):
        from kiasecut.ui.relink_dialog import DONT_OPEN, RelinkDialog
        w = self.win
        self.assertTrue(w.close_project())
        w.hide()

        missing_file = self.tmp + "/missing/missing.kiasecut.json"
        os.makedirs(self.tmp + "/missing")
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, missing_file)
        library.place_item(p, {"id": "m1", "kind": "image", "name": "gone.png",
                               "path": self.tmp + "/missing/gone.png",
                               "width": 640, "height": 360, "duration_us": 0}, None, 0)
        workspace.save(p, missing_file, backup=False)

        first = mock.Mock()
        first.exec.return_value = QDialog.Accepted
        first.choice = ("open", missing_file)
        first.new_location = None
        first.moved = first.removed = []

        second = mock.Mock()
        second.exec.return_value = QDialog.Accepted
        second.choice = ("open", self.file)
        second.new_location = None
        second.moved = second.removed = []

        with mock.patch("kiasecut.ui.window_project.ProjectManager", side_effect=[first, second]) as pm, \
             mock.patch("kiasecut.ui.main_window.splash.finish"), \
             mock.patch.object(RelinkDialog, "exec", return_value=DONT_OPEN):
            w.show_project_manager()

        self.assertEqual(pm.call_count, 2)
        self.assertEqual(w.path, self.file)
        self.assertIsNotNone(w.proj)
        self.assertTrue(w.isVisible())


if __name__ == "__main__":
    unittest.main()
