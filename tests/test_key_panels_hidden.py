"""The curve editor and the 關鍵幀 panel are filled after an edit only while they can be seen (a node effect of a thousand nodes
gives them thousands of rows: filled after every edit while hidden, they took most of the edit's time); one coming into view
shows the clip as it is then."""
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

from kiasecut import assets, edit, library, project, workspace  # noqa: E402

APP = QApplication.instance() or QApplication([])


def wait(s=0.3):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.01)


class KeyPanelsHidden(unittest.TestCase):
    def setUp(self):
        from kiasecut.ui.main_window import MainWindow
        self.tmp = library.norm(tempfile.mkdtemp(prefix="keypanels-"))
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
        self.win = w = MainWindow()
        self.addCleanup(self.close_window)
        w.resize(1200, 800)
        w.show()
        self.assertTrue(w.open_path(self.file))
        wait()
        self.cid = w.proj["tracks"][0]["clips"][0]["id"]
        w.timeline.select(w.proj["tracks"][0]["clips"][0])
        wait()

    def close_window(self):
        self.win.dirty = False
        if self.win.proj is not None:
            self.win.close_project()
        self.win.close()

    def keys_shown(self):
        rows = {(r["g"], r["k"]): r for r in self.win.keysheet.sheet.rows}
        return len(rows[("transform", "x")]["keys"]) if ("transform", "x") in rows else None

    def test_a_hidden_key_sheet_is_filled_when_it_is_shown(self):
        w = self.win
        w.panels.show("keysheet")
        wait()
        self.assertTrue(w.panels["keysheet"].isVisible())
        self.assertEqual(self.keys_shown(), 0)
        w.panels.show("timeline")                              # (the same tabs: the key sheet goes out of view)
        wait()
        self.assertFalse(w.panels["keysheet"].isVisible())
        w.apply("關鍵幀", lambda lvl: edit.toggle_key(lvl, self.cid, "transform", "x", 0))
        wait()
        self.assertEqual(self.keys_shown(), 0)                 # (not filled while hidden)
        w.panels.show("keysheet")
        wait()
        self.assertEqual(self.keys_shown(), 1)                 # (filled as it comes into view)
        w.apply("關鍵幀", lambda lvl: edit.toggle_key(lvl, self.cid, "transform", "x", 500_000))
        wait()
        self.assertEqual(self.keys_shown(), 2)                 # (and after every edit while it is seen)


if __name__ == "__main__":
    unittest.main()
