"""批量裁切 (ui/batchcrop.py): a file that is already where a cropped picture goes is not written over unasked - least of
all the picture being cropped itself (the output folder chosen is the pictures' own)."""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shiboken6  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from kiasecut.ui import batchcrop  # noqa: E402

APP = QApplication.instance() or QApplication([])


class OutputFolderTests(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.photos = os.path.join(self.dir, "Photos")
        self.paths = [self.picture("a.jpg"), self.picture("sub/b.jpg")]
        self.tool = batchcrop.BatchCropTool()
        self.addCleanup(shiboken6.delete, self.tool)
        self.tool._add(self.paths)
        self.assertEqual(len(self.tool.items), 2)
        self.started = []
        worker = mock.patch.object(batchcrop, "Worker", lambda jobs: self.started.append(jobs) or mock.MagicMock())
        worker.start()
        self.addCleanup(worker.stop)

    def picture(self, name, folder=None):
        path = os.path.join(folder or self.photos, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Image.new("RGB", (64, 48), "red").save(path)
        return path

    def start(self, outdir, answer):
        self.tool.mode.setCurrentIndex(0)                     # 輸出到其他資料夾
        self.tool.outdir.setText(outdir)
        asked = []
        with mock.patch.object(QMessageBox, "question", lambda *a: asked.append(a[2]) or answer), \
                mock.patch.object(QMessageBox, "warning", lambda *a: None):
            self.tool._start()
        return asked

    def test_the_pictures_own_folder_is_asked_about(self):
        asked = self.start(self.photos, QMessageBox.No)
        self.assertEqual(len(asked), 1)
        self.assertIn("2", asked[0])
        self.assertEqual(self.started, [])                    # (no: nothing is cropped)
        self.start(self.photos + os.sep, QMessageBox.Yes)
        self.assertEqual(len(self.started), 1)

    def test_files_already_in_the_output_folder_are_asked_about(self):
        out = os.path.join(self.dir, "out")
        self.picture("a.jpg", out)
        asked = self.start(out, QMessageBox.No)
        self.assertEqual(len(asked), 1)
        self.assertIn("1", asked[0])
        self.assertEqual(self.started, [])

    def test_an_empty_output_folder_is_not_asked_about(self):
        asked = self.start(os.path.join(self.dir, "new"), QMessageBox.No)
        self.assertEqual(asked, [])
        self.assertEqual(len(self.started), 1)
        self.assertEqual([dst for _src, dst, _a in self.started[0]],
                         [os.path.join(self.dir, "new", "a.jpg"), os.path.join(self.dir, "new", "sub", "b.jpg")])


if __name__ == "__main__":
    unittest.main()
