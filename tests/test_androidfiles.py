"""ui/androidfiles.py: Qt's own file dialog in place of the system's chooser (which gives content:// addresses)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog  # noqa: E402

from kiasecut.ui import androidfiles  # noqa: E402

APP = QApplication.instance() or QApplication([])


class StartTest(unittest.TestCase):
    def test_folder_file_and_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(androidfiles._start(d), (d, ""))
            self.assertEqual(androidfiles._start(os.path.join(d, "out.mp4")), (d, "out.mp4"))
        folder, name = androidfiles._start("")
        self.assertTrue(os.path.isdir(folder))
        self.assertEqual(name, "")

    def test_dialog_is_not_the_native_one_and_takes_the_filter(self):
        with tempfile.TemporaryDirectory() as d:
            dlg = androidfiles._dialog(None, "匯入素材", d, "影片 (*.mp4 *.mov);;All files (*)", QFileDialog.ExistingFiles)
            self.assertEqual(dlg.testOption(QFileDialog.DontUseNativeDialog), sys.platform == "android")
            self.assertIn(os.path.expanduser("~").replace("\\", "/"), [u.toLocalFile() for u in dlg.sidebarUrls()])
            self.assertEqual(dlg.fileMode(), QFileDialog.ExistingFiles)
            self.assertEqual(dlg.nameFilters(), ["影片 (*.mp4 *.mov)", "All files (*)"])
            save = androidfiles._dialog(None, "匯出", os.path.join(d, "a.mp4"), "MP4 (*.mp4)", QFileDialog.AnyFile, save=True)
            self.assertEqual(save.acceptMode(), QFileDialog.AcceptSave)
            self.assertEqual(os.path.basename(save.selectedFiles()[0]), "a.mp4")

    def test_install_replaces_the_four_static_functions(self):
        saved = {n: getattr(QFileDialog, n) for n in ("getOpenFileName", "getOpenFileNames", "getSaveFileName", "getExistingDirectory")}
        try:
            androidfiles.install()
            self.assertIs(QFileDialog.getOpenFileNames.__func__ if hasattr(QFileDialog.getOpenFileNames, "__func__")
                          else QFileDialog.getOpenFileNames, androidfiles.open_files)
        finally:
            for n, f in saved.items():
                setattr(QFileDialog, n, f)


if __name__ == "__main__":
    unittest.main()


class PlacesTest(unittest.TestCase):
    def test_home_and_no_duplicates(self):
        p = androidfiles.places()
        self.assertEqual(p[0] if sys.platform != "android" else os.path.expanduser("~"), os.path.expanduser("~"))
        self.assertEqual(len(p), len(set(p)))


class RequestTest(unittest.TestCase):
    def test_nothing_opens_off_android(self):
        from kiasecut import androidfs
        if sys.platform != "android":
            self.assertFalse(androidfs.request_all_files())


class CanReadTest(unittest.TestCase):
    def test_system_answer_wins_over_listing(self):
        """Android 11+: DCIM can be listed without the permission, so the system's answer decides (a reinstall asks again)."""
        from unittest import mock
        from kiasecut import androidfs
        with mock.patch.object(androidfs, "_granted", False), mock.patch("os.listdir", return_value=["Camera"]):
            with mock.patch.object(androidfs, "_storage_manager", return_value=False):
                self.assertFalse(androidfs.can_read())
            with mock.patch.object(androidfs, "_storage_manager", return_value=True):
                self.assertTrue(androidfs.can_read())

    def test_listing_decides_without_the_system(self):
        from unittest import mock
        from kiasecut import androidfs
        with mock.patch.object(androidfs, "_granted", False), mock.patch.object(androidfs, "_storage_manager", return_value=None):
            with mock.patch("os.listdir", side_effect=PermissionError):
                self.assertFalse(androidfs.can_read())
            with mock.patch("os.listdir", return_value=[]):
                self.assertTrue(androidfs.can_read())
        if sys.platform != "android":
            self.assertIsNone(androidfs._storage_manager())
