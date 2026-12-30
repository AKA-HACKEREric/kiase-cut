"""設定: the two-pane dialog keeps every setting; values() is the contract MainWindow.open_settings reads."""
import gc
import os
import sys
import tempfile
import threading
import unittest
import weakref

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from unittest import mock  # noqa: E402

import shiboken6  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import library  # noqa: E402
from kiasecut.ui import inertia, settings_dialog  # noqa: E402
from kiasecut.ui.settings_dialog import SettingsDialog  # noqa: E402

APP = QApplication.instance() or QApplication([])


class Dialog(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ini = os.path.join(tmp.name, "s.ini")
        patch = mock.patch.object(settings_dialog, "_store", lambda: QSettings(ini, QSettings.IniFormat))
        patch.start()
        self.addCleanup(patch.stop)

    def make(self):
        d = tempfile.mkdtemp()
        dlg = SettingsDialog(None, d, d, d, 7, use_gpu=False, autosave_limit=12, autosave_dir=d, cache_mode="project",
                             root_dir=d, ui_scale=120, node_gl=False, preview_gl=True, timeline_gl=False, preview_direct=False,
                             menu_anim=False, preview_proxy=False, ram_cache=True, ram_idle=False, ram_share=40,
                             language="en", new_size=(1080, 1920), new_fps=30, export_dir=d, snap_on=False)
        self.addCleanup(shiboken6.delete, dlg)
        return dlg, library.norm(d)

    def test_values_are_unchanged(self):
        dlg, d = self.make()
        v = dlg.values()
        self.assertEqual({k: v[k] for k in v if k not in ("inertia", "habits")},
                         {"root": d, "autosave_dir": "", "library": d, "copy_library": False, "project_dir": d,
                          "autosave_min": 7, "autosave_limit": 12, "ui_scale": 120, "language": "en", "gpu": False,
                          "node_gl": False, "preview_gl": True, "timeline_gl": False, "preview_direct": False, "menu_anim": False,
                          "preview_proxy": False, "ram_cache": True, "ram_idle": False, "ram_share": 40, "disk_cache": True, "cache_limit": 10,
                          "cache_mode": "project", "cache_custom": "", "new_size": (1080, 1920), "new_fps": 30,
                          "export_dir": d, "snap_on": False, "splash_extra": 0})
        self.assertEqual(set(v["inertia"]), {"separate", "all", *dict(inertia.CHANNELS)})

    def test_graphics_card_choice(self):
        from kiasecut import gpuselect
        cards = [{"id": "intel:0000:00:02.0", "name": "Intel Iris Xe", "vendor": "intel", "slot": "0000:00:02.0"},
                 {"id": "nvidia:0000:01:00.0", "name": "NVIDIA RTX", "vendor": "nvidia", "slot": "0000:01:00.0"}]
        with mock.patch.object(settings_dialog.gpuselect, "list_adapters", return_value=cards), \
                mock.patch.object(settings_dialog.gpuselect, "unsupported_reason", lambda a=None: "" if a is None or len(a) > 1 else "x"):
            dlg, _ = self.make()
            dlg._adapters_found(cards)
            self.assertTrue(dlg.adapter.isEnabled())
            self.assertEqual(dlg.adapter.currentData(), "")                       # 自動 first
            self.assertEqual(dlg.adapter.count(), 3)
            dlg.adapter.setCurrentIndex(2)
            dlg._accept()
            self.assertEqual(str(settings_dialog._store().value(gpuselect.SETTING)), "nvidia:0000:01:00.0")
            self.assertNotIn("gpu_adapter", dlg.values())                         # (values() is unchanged)

    def test_graphics_card_unsupported_is_disabled_with_a_reason(self):
        dlg, _ = self.make()
        dlg._adapters_found([])
        self.assertFalse(dlg.adapter.isEnabled())
        self.assertTrue(dlg.adapter_note.text())

    def test_every_category_opens(self):
        dlg, _ = self.make()
        dlg.show()
        before = dlg.values()
        self.assertGreaterEqual(dlg.categories.count(), 3)
        for row in range(dlg.categories.count()):
            dlg.categories.setCurrentRow(row)
            self.assertEqual(dlg.stack.currentIndex(), row)
        self.assertEqual(dlg.values(), before)

    def test_library_copy_follows_the_field_from_any_page(self):
        dlg, _ = self.make()
        dlg.library.setText(tempfile.mkdtemp())
        dlg.categories.setCurrentRow(2)                  # (the Library field is on another page)
        self.assertTrue(dlg.values()["copy_library"])
        dlg.copy.setChecked(False)
        self.assertFalse(dlg.values()["copy_library"])

    def test_custom_size_and_the_new_project_dialog_follow_it(self):
        dlg, _ = self.make()
        dlg.new_preset.setCurrentIndex(dlg.new_preset.count() - 1)
        self.assertFalse(dlg.new_custom.isHidden())
        dlg.new_width.setValue(1000)
        dlg.new_height.setValue(500)
        self.assertEqual(dlg.values()["new_size"], (1000, 500))

    def test_new_project_dialog_starts_from_the_defaults(self):
        from kiasecut.ui import project_dialogs
        for size, fps, custom in (((1080, 1920), 30, False), ((1000, 500), 24, True)):
            with mock.patch.object(project_dialogs, "default_format", lambda: (*size, fps)):
                dlg = project_dialogs.NewProjectDialog(None, tempfile.mkdtemp())
            self.addCleanup(shiboken6.delete, dlg)
            self.assertEqual(dlg.values()[2:], (*size, fps))
            self.assertEqual(dlg.custom.isHidden(), not custom)

    def test_questions_are_kept_on_ok_only(self):
        from kiasecut.ui import ask
        dlg, _ = self.make()
        key = next(iter(ask.QUESTIONS))
        with mock.patch.object(ask, "remember") as remember:
            dlg.question_boxes[key].setCurrentIndex(1)
            dlg.reject()
            remember.assert_not_called()
            dlg.accept = lambda: None
            dlg._accept()
            remember.assert_any_call(key, "yes")

    def test_closed_while_the_graphics_cards_are_still_being_read(self):
        """The thread that reads them does not keep the dialog: its editors' settings were written when that ended - from that
        thread, into a folder being removed (Directory not empty, on CI)."""
        asked, go = threading.Event(), threading.Event()

        def slow():
            asked.set()
            go.wait(20)
            return []
        with mock.patch.object(settings_dialog.gpuselect, "list_adapters", slow), \
                mock.patch.object(settings_dialog.gpuselect, "unsupported_reason", lambda a=None: ""):
            dlg, _ = self.make()
            dlg.question_boxes                               # (every page made)
            self.assertTrue(asked.wait(5))
            gone = weakref.ref(dlg)
            try:
                self.doCleanups()                            # (the dialog deleted, then the folder)
                del dlg
                gc.collect()
                self.assertIsNone(gone())
            finally:
                go.set()

    def test_remembers_the_category_and_size(self):
        dlg, _ = self.make()
        dlg.show()
        dlg.categories.setCurrentRow(1)
        dlg.resize(640, 450)
        dlg.reject()
        again, _ = self.make()
        self.assertEqual(again.categories.currentRow(), 1)
        self.assertEqual((again.width(), again.height()), (640, 450))


if __name__ == "__main__":
    unittest.main()
