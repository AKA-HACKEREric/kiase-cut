"""A clip that an undo takes away does not stay selected: it did (only a clip on a track just locked was let go of), and 全選片段,
a drag on the canvas and the panels then asked for a clip that was not there - an EditError nobody caught. And after an edit
that is refused the timeline shows the project as the history put it back, not what the edit had made of it so far."""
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


def wait(s=0.2):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.01)


class UndoSelectionTests(unittest.TestCase):
    def setUp(self):
        from kiasecut.ui.main_window import MainWindow
        self.tmp = library.norm(tempfile.mkdtemp(prefix="undosel-"))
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
        w.resize(1400, 900)
        w.show()
        self.assertTrue(w.open_path(self.file))
        wait()
        self.first = w.proj["tracks"][0]["clips"][0]["id"]
        self.raised = []
        hook = sys.excepthook
        sys.excepthook = lambda *a: self.raised.append(a[1])
        self.addCleanup(setattr, sys, "excepthook", hook)

    def close_window(self):
        self.win.dirty = False
        if self.win.proj is not None:
            self.win.close_project()
        self.win.close()

    def ids(self):
        return {c["id"] for c in project.walk_clips(self.win.container()["tracks"])}

    def test_the_clip_an_undo_removes_is_no_longer_selected(self):
        w, tl = self.win, self.win.timeline
        w.seek(3)
        w.do_text()                                       # a new clip, selected
        wait(0.1)
        new = tl.selected_id
        self.assertIn(new, self.ids() - {self.first})
        w.do_undo()
        wait(0.1)
        self.assertNotIn(new, self.ids())
        self.assertIsNone(tl.selected_id)
        self.assertEqual(tl.selected_ids, set())
        tl.select_all()                                   # what raised: the panels asked for the clip that was gone
        w.refresh_inspector()
        w.live_params(new, "transform", {"x": 0.1})       # a drag still going on the clip as it is undone
        w.on_preview_params(new, "transform", {"x": 0.1})
        wait(0.1)
        self.assertEqual(self.raised, [])
        self.assertEqual(tl.selected_ids, {self.first})

    def test_of_several_selected_the_ones_still_there_stay_selected(self):
        w, tl = self.win, self.win.timeline
        w.seek(3)
        w.do_text()
        wait(0.1)
        new = tl.selected_id
        tl.set_selection({self.first, new}, new)
        w.do_undo()
        wait(0.1)
        self.assertEqual(tl.selected_ids, {self.first})
        self.assertEqual(tl.selected_id, self.first)
        w.do_redo()
        wait(0.1)
        self.assertIn(new, self.ids())
        self.assertEqual(self.raised, [])

    def test_a_refused_edit_leaves_the_timeline_showing_the_project(self):
        w, tl = self.win, self.win.timeline
        tl.set_selection({self.first}, self.first)

        def half(level):                                  # an edit that gets half way, then finds it cannot be done
            c = level["tracks"][0]["clips"][0]
            level["tracks"][0]["clips"].append(dict(c, id="half-made", start_us=c["start_us"] + c["duration_us"]))
            raise edit.EditError("做不到")
        self.assertIsNone(w.apply("試", half))
        wait(0.1)
        self.assertNotIn("half-made", self.ids())
        self.assertEqual({c["id"] for row in tl.rows for c in row["clips"]}, self.ids())
        self.assertEqual({c["id"] for c in tl.level_clips()}, self.ids())
        self.assertEqual(tl.selected_ids, {self.first})   # (what was selected, and is still there, stays selected)
        tl.select_all()
        w.refresh_inspector()
        self.assertEqual(self.raised, [])


if __name__ == "__main__":
    unittest.main()
