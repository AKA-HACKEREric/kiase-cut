"""A project whose stored length is out of date (saved by an older version, imported, written by hand) has its real length as
soon as it is opened, and a seek is never cut to a length the player had before the newest view reached it."""
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, library, project, workspace  # noqa: E402

APP = QApplication.instance() or QApplication([])


def wait(s, until=None):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.01)
    return until() if until else True


class StaleLength(unittest.TestCase):
    def test_normalize_measures_the_timeline(self):
        p = project.new(640, 360, 30)
        c = {"id": "c1", "type": "image", "name": "x", "start_us": 0, "duration_us": 5_000_000, "source_start_us": 0,
             "media": {"path": "/x"}, "transform": {}}
        p["tracks"].append({"id": "t1", "kind": "video", "name": "v", "clips": [c]})
        p["duration_us"] = 0
        project.normalize(p)
        self.assertEqual(p["duration_us"], 5_000_000)

    def test_a_seek_right_after_opening_lands(self):
        from kiasecut.ui.main_window import MainWindow
        tmp = library.norm(tempfile.mkdtemp(prefix="seeklen-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        os.makedirs(tmp + "/one")
        f = tmp + "/one/one.kiasecut.json"
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, f)
        params = assets.make(assets.get("solid.2"), "#808080", "#000000", 640, 360)
        path = assets.store(workspace.media_dir(tmp + "/one"), params)
        c = library.place_item(p, assets.item(params, path), None, 0)
        c["asset"] = params
        workspace.save(p, f, backup=False)                 # (its stored length still 0: never updated)
        w = MainWindow()
        w.show()
        self.assertTrue(w.open_path(f))
        w.seek(60)
        self.assertTrue(wait(5, lambda: w.pos == 60), w.pos)
        w.dirty = False
        w.close_project()
        w.close()


if __name__ == "__main__":
    unittest.main()
