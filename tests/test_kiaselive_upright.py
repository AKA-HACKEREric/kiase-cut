"""KiaseLive's editor writes the project by itself, which OBS shows. One of before photos were looked at for their turn is not to be
written over like that: opened for a new scene, its clips were put upright, and its file was the new one before anybody had seen it."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401
from PySide6.QtWidgets import QMessageBox  # noqa: E402

import test_upright as files  # noqa: E402
from kiasecut import library, project  # noqa: E402
from kiaselive.window import WRITE_MS, LiveWindow  # noqa: E402

APP = files.APP


def wait(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.005)


class OldProjectTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp().replace("\\", "/")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.win = LiveWindow()
        self.addCleanup(self.win.close)
        self.addCleanup(setattr, self.win, "_dirty", False)

    def old(self, orientation, stored):
        p, _c = files.level_with(files.photo(self.dir, orientation), "image", stored)
        library.add_from_project(p)
        return files.old_file(project.link(p), self.dir, f"live{orientation}")

    def show(self, path, scene="s1"):
        self.win.show_scene({"project": path, "scene": scene, "name": "場景", "width": 320, "height": 180, "fps": 60.0})
        self.assertEqual(self.win.current_tab(), "cmp:" + scene)
        self.assertTrue(self.win.proj["compounds"][scene]["static"])

    @staticmethod
    def read(path):
        with open(path, "rb") as fh:
            return fh.read()

    def test_it_is_written_once_it_is_saved(self):
        path = self.old(6, (files.UP[1], files.UP[0]))
        before = self.read(path)
        self.show(path)
        said = self.win.statusBar().currentMessage()
        self.assertIn("1 個直拍片段已轉正", said)
        self.assertIn("存檔", said)
        self.win.do_text()                                       # (an edit, too, waits)
        wait(4 * WRITE_MS / 1000)
        self.assertEqual(self.read(path), before)
        self.assertTrue(self.win.dirty)
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Discard) as asked:
            self.assertTrue(self.win.maybe_save())               # (closing asks: it is not written for having been looked at)
        asked.assert_called_once()
        self.assertEqual(self.read(path), before)
        self.show(path, "s2")                                    # (another source of it, while it is open)
        wait(2 * WRITE_MS / 1000)
        self.assertEqual(self.read(path), before)
        self.assertTrue(self.win.save_project())
        now = json.loads(self.read(path))
        self.assertEqual((now["min_reader"], sorted(set(now["compounds"]) & {"s1", "s2"})), (project.UPRIGHT_READER, ["s1", "s2"]))
        self.win.do_text()                                       # ... and from now on by itself again
        self.assertTrue(self.win.dirty)
        wait(4 * WRITE_MS / 1000)
        self.assertFalse(self.win.dirty)

    def test_one_without_any_is_written_by_itself(self):
        """As ever: OBS shows what is there."""
        path = self.old(1, files.UP)
        self.show(path)
        self.assertIn("s1", json.loads(self.read(path))["compounds"])
        self.win.do_text()
        wait(4 * WRITE_MS / 1000)
        self.assertFalse(self.win.dirty)


if __name__ == "__main__":
    unittest.main()
