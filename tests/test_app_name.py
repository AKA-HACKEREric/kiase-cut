"""The application's name (main_window.name_application): the data folder is "kiasecut" however the program was started, and
the models downloaded into the folder used before are taken along."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401
from PySide6.QtCore import QStandardPaths  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut.ui import main_window  # noqa: E402

APP = QApplication.instance() or QApplication([])


class AdoptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old, self.new = os.path.join(self.tmp.name, "python"), os.path.join(self.tmp.name, "kiasecut")

    def put(self, *parts, text="x"):
        path = os.path.join(*parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return path

    def test_the_models_move_and_nothing_else(self):
        self.put(self.old, "matting", "a.onnx")
        self.put(self.old, "whisper", "ggml.bin")
        pasted = self.put(self.old, "pasted", "p.png")             # (projects name these by their paths: they stay)
        self.assertEqual(main_window.adopt_data(self.old, self.new), ["matting", "whisper"])
        self.assertTrue(os.path.exists(os.path.join(self.new, "matting", "a.onnx")))
        self.assertTrue(os.path.exists(os.path.join(self.new, "whisper", "ggml.bin")))
        self.assertFalse(os.path.exists(os.path.join(self.old, "matting")))
        self.assertTrue(os.path.exists(pasted))

    def test_what_is_there_already_is_kept(self):
        self.put(self.old, "matting", "a.onnx", text="old")
        mine = self.put(self.new, "matting", "a.onnx", text="new")
        self.assertEqual(main_window.adopt_data(self.old, self.new), [])
        with open(mine) as f:
            self.assertEqual(f.read(), "new")
        self.assertTrue(os.path.exists(os.path.join(self.old, "matting", "a.onnx")))

    def test_the_same_folder_or_none_is_left_alone(self):
        self.put(self.old, "matting", "a.onnx")
        self.assertEqual(main_window.adopt_data(self.old, self.old), [])
        self.assertEqual(main_window.adopt_data("", self.new), [])
        self.assertTrue(os.path.exists(os.path.join(self.old, "matting", "a.onnx")))

    def test_the_name_is_given_and_the_data_folder_ends_in_it(self):
        was = APP.applicationName()
        self.addCleanup(APP.setApplicationName, was)
        real, seen = main_window.adopt_data, []
        main_window.adopt_data = lambda old, new, *a: seen.append((old, new)) or []      # (the real folders are not touched here)
        self.addCleanup(setattr, main_window, "adopt_data", real)
        main_window.name_application(APP)
        self.assertEqual(APP.applicationName(), "kiasecut")
        where = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
        self.assertEqual(os.path.basename(os.path.normpath(where)), "kiasecut")
        self.assertEqual(seen[0][1], where)


if __name__ == "__main__":
    unittest.main()
