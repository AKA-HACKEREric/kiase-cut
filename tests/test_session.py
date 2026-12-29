"""The editing session layer (kiasecut/session.py): the project, its history, the open level and the selection without a
window - and that KiaseCut's window and Timeline are its clients (their state is the session's)."""
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasecut import edit, project, session  # noqa: E402
from kiasecut.session import OPEN_PREFIX, Selection, Session  # noqa: E402
from test_edit import S, proj  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class SelectionTests(unittest.TestCase):
    def test_set_tells_once_and_only_on_a_change(self):
        s, told = Selection(), []
        s.changed.connect(lambda: told.append(1))
        self.assertTrue(s.set({"b", "a"}))
        self.assertEqual((s.ids, s.primary, len(told)), ({"a", "b"}, "a", 1))
        self.assertFalse(s.set({"a", "b"}, "a"))
        self.assertEqual(len(told), 1)
        s.set({"a", "b"}, "b")
        self.assertEqual((s.primary, len(told)), ("b", 2))
        s.clear()
        self.assertEqual((s.ids, s.primary, len(told)), (set(), None, 3))

    def test_fields_as_a_view_sets_them(self):
        s, told = Selection(), []
        s.changed.connect(lambda: told.append(1))
        ids = s.ids
        ids.add("x")                              # (changed in place, then given again: watchers are told)
        s.ids = ids
        s.primary = "x"
        self.assertEqual(len(told), 2)
        s.ids = {"x"}                             # (an equal set: nothing new)
        self.assertEqual(len(told), 2)

    def test_prune(self):
        s = Selection()
        s.set({"a", "b", "c"}, "c")
        self.assertFalse(s.prune({"a", "b", "c", "d"}))
        self.assertTrue(s.prune({"a", "b"}))
        self.assertEqual((s.ids, s.primary), ({"a", "b"}, "a"))


class SessionTests(unittest.TestCase):
    def test_edit_undo_redo_tell_the_views(self):
        p = proj()
        s, told = Session(p), []
        s.edited.connect(told.append)
        s.apply("移動", lambda lvl: edit.set_param(lvl, "c1", "transform", "x", 0.5, 0))
        self.assertEqual(edit.find(p, "c1")[1]["transform"]["x"], 0.5)
        self.assertEqual(s.undo(), "移動")
        self.assertEqual(edit.find(p, "c1")[1]["transform"]["x"], 0.0)
        self.assertEqual(s.redo(), "移動")
        self.assertIsNone(Session().undo())                       # (no project: nothing)
        self.assertEqual(told, ["移動", "移動", "移動"])

    def test_levels(self):
        p = proj()
        kid = edit.add_compound(p, static=True, size=(640, 360))
        s, told = Session(p), []
        s.levelChanged.connect(lambda: told.append(1))
        self.assertIs(s.view(), p)
        self.assertIs(s.container(), p)
        self.assertFalse(s.editing_static())
        self.assertIsNone(s.open_kid())
        s.path_ids = [OPEN_PREFIX + kid]
        self.assertEqual(len(told), 1)
        self.assertIs(s.container(), p["compounds"][kid])
        v = s.view()
        self.assertEqual((v["width"], v["height"], v["tracks"]), (640, 360, p["compounds"][kid]["tracks"]))
        self.assertTrue(s.editing_static())
        self.assertEqual(s.open_kid(), kid)
        s.path_ids = [OPEN_PREFIX + "gone"]
        self.assertTrue(s.keep_level())
        self.assertEqual(s.path_ids, [])

    def test_a_static_level_is_flattened(self):
        p = proj()
        kid = edit.add_compound(p, static=True, size=(640, 360))
        s = Session(p, [OPEN_PREFIX + kid])
        c = s.apply("文字", lambda lvl: edit.add_text(lvl, 3 * S, "hi", duration_us=5 * S))
        got = next(project.walk_clips(p["compounds"][kid]["tracks"]))
        self.assertEqual(got["id"], c["id"])
        self.assertEqual(got["start_us"], 0)                       # (a static compound is one frame)

    def test_a_compound_grows_with_its_content(self):
        p = proj()
        kid = edit.add_compound(p)
        s = Session(p, [OPEN_PREFIX + kid])
        s.apply("文字", lambda lvl: edit.add_text(lvl, 30 * S, "hi", duration_us=5 * S))
        self.assertGreaterEqual(p["compounds"][kid]["duration_us"], 35 * S)

    def test_an_edit_that_removes_the_open_compound_is_an_edit_done(self):
        """The compound open in its own tab deleted from the list: the step is made and the level goes back up - a KeyError
        from looking for the compound afterwards read 刪除複合片段失敗（專案沒有改變） with the compound gone."""
        p = proj()
        kid = edit.add_compound(p)
        s, told = Session(p, [OPEN_PREFIX + kid]), []
        s.edited.connect(told.append)
        s.run("刪除複合片段", lambda root: edit.delete_compound(root, kid, True))
        self.assertNotIn(kid, p["compounds"])
        self.assertEqual(told, ["刪除複合片段"])
        self.assertTrue(s.keep_level())
        self.assertEqual(s.path_ids, [])

    def test_an_edit_that_removes_the_open_picture_is_an_edit_done(self):
        p = proj()
        p["compounds"]["pic"] = {"name": "pic", "width": 640, "height": 360, "duration_us": 1, "static": True, "tracks": []}
        s = Session(p, [OPEN_PREFIX + "pic"])
        self.assertTrue(s.editing_static())
        s.run("刪除", lambda root: root["compounds"].pop("pic"))
        self.assertNotIn("pic", p["compounds"])
        self.assertTrue(s.keep_level())
        self.assertEqual(s.path_ids, [])

    def test_selected_clips_primary_first_and_prune(self):
        p = proj()
        s = Session(p)
        s.selection.set({"c1", "c2"}, "c2")
        self.assertEqual([c["id"] for c in s.selected_clips()], ["c2", "c1"])
        s.apply("刪除", lambda lvl: edit.delete_many(lvl, ["c2"]))
        self.assertTrue(s.prune_selection())
        self.assertEqual((s.selection.ids, s.selection.primary), ({"c1"}, "c1"))

    def test_main_window_helpers_still_answer(self):
        """kiasecut.ui.main_window re-exports the level helpers it moved here (tests and tools import them from there)."""
        from kiasecut.ui import main_window
        self.assertIs(main_window.walk_path, session.walk_path)
        self.assertEqual(main_window.OPEN_PREFIX, OPEN_PREFIX)


class TimelineSharesTheSelection(unittest.TestCase):
    def test_timeline_fields_are_the_models(self):
        from PySide6.QtWidgets import QApplication
        from kiasecut.ui.timeline import Timeline
        QApplication.instance() or QApplication([])
        sel = Selection()
        tl = Timeline(selection=sel)
        tl.set_project(proj())
        told = []
        sel.changed.connect(lambda: told.append(1))
        tl.set_selection({"c1", "c2"}, "c2")
        self.assertEqual((sel.ids, sel.primary), ({"c1", "c2"}, "c2"))
        self.assertTrue(told)
        sel.set({"c1"}, "c1")                                      # (set elsewhere: the timeline shows it)
        self.assertEqual((tl.selected_id, tl.selected_ids), ("c1", {"c1"}))
        self.assertEqual([c["id"] for c in tl.selected_clips_primary_first()], ["c1"])
        tl.selected_id = None
        self.assertEqual((sel.ids, sel.primary), (set(), None))
        self.assertIsInstance(Timeline().selection, Selection)    # (a timeline of its own keeps one of its own)


class CoreOnly(unittest.TestCase):
    def test_no_widgets_loaded(self):
        """The session layer is core (LIB.md): importing it loads no widget module."""
        code = ("import sys; import kiasecut.session; "
                "bad = [m for m in sys.modules if m.startswith('kiasecut.ui') or m.endswith('Widgets')]; "
                "print(bad); sys.exit(1 if bad else 0)")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
                           env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
