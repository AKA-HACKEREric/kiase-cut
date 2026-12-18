"""A RAW photo developed into the project's own RAW/ folder is not a file from elsewhere."""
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
