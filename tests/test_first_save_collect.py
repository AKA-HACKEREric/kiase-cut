"""The first save of a project copies the media it uses from elsewhere into Media. The project file is written before the
copies are made, so it is saved once more when they are: the file names the copies, and the project is not left "changed"
after being saved. A RAW photo developed into the project's own RAW/ folder is not a file from elsewhere."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_MANAGER_ON_CLOSE", "1")

from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from kiasecut import library, project, raw, workspace  # noqa: E402

APP = QApplication.instance() or QApplication([])


def wait(until, s=10.0):
    end = time.monotonic() + s
    while time.monotonic() < end and not until():
        APP.processEvents()
        time.sleep(0.01)
    return until()


class FirstSave(unittest.TestCase):
    def setUp(self):
        from kiasecut.ui.main_window import MainWindow
        self.tmp = library.norm(tempfile.mkdtemp(prefix="firstsave-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.photo = self.tmp + "/elsewhere/photo.png"
        os.makedirs(os.path.dirname(self.photo))
        img = QImage(32, 18, QImage.Format_RGB32)
        img.fill(0xff336699)
        self.assertTrue(img.save(self.photo))
        self.win = MainWindow()
        self.addCleanup(self.close_window)
        proj = project.new(320, 180, 30)
        self.win.path = None
        self.assertTrue(self.win.set_project(proj))
        items = library.add_files(self.win.proj, [self.photo], None, {library.norm(self.photo): {"kind": "image", "width": 32, "height": 18}})
        library.place_item(self.win.proj, items[0], None, 0)
        self.win.dirty = True

    def close_window(self):
        self.win.dirty = False
        if self.win.proj is not None:
            self.win.close_project()
        self.win.close()

    def test_the_saved_file_names_the_copies_and_nothing_is_left_changed(self):
        w = self.win
        dlg = mock.Mock()
        dlg.exec.return_value = QDialog.Accepted
        dlg.values.return_value = (self.tmp + "/Projects", "First")
        with mock.patch("kiasecut.ui.window_project.NewProjectDialog", return_value=dlg):
            self.assertTrue(w.save_project())
        copy = workspace.media_dir(w.root) + "/photo.png"
        self.assertTrue(wait(lambda: os.path.isfile(copy) and not w.dirty and not w.tasks), "the project stayed changed after its first save")
        saved = json.dumps(json.load(open(w.path, encoding="utf-8")))
        self.assertIn('"Media/photo.png"', saved)                  # (paths in the project's folder are kept relative)
        self.assertNotIn(self.photo, saved)
        self.assertTrue(os.path.isfile(self.photo))                 # (the file itself is left where it was)


class DevelopedRaw(unittest.TestCase):
    def test_a_picture_in_the_projects_raw_folder_is_not_outside(self):
        tmp = library.norm(tempfile.mkdtemp(prefix="rawin-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        root = tmp + "/Proj"
        os.makedirs(library.mroot_of(root))
        os.makedirs(root + "/" + raw.FOLDER)
        developed, other = root + "/" + raw.FOLDER + "/a_0123456789.png", tmp + "/" + raw.FOLDER + "/b.png"
        os.makedirs(os.path.dirname(other))
        for p in (developed, other):
            open(p, "w").close()
        proj = project.new(320, 180, 30)
        library.lib(proj)["items"] = [{"id": "i1", "name": "a.dng", "kind": "image", "path": developed, "folder": None,
                                       "raw": {"source": tmp + "/a.dng", "settings": dict(raw.DEFAULT)}},
                                      {"id": "i2", "name": "b", "kind": "image", "path": other, "folder": None}]
        self.assertEqual(library.outside_items(proj, root), {"i2"})          # (a RAW folder somewhere else is still elsewhere)
        self.assertEqual(list(library.external_media(proj, root)), [other])


if __name__ == "__main__":
    unittest.main()
