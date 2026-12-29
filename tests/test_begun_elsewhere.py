"""Files are imported behind the window: what is opened, closed or edited meanwhile is not what they were dropped on. In a real window; only
when the work behind it is done is up to the test (Held)."""
import contextlib
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401  (a home of its own: tests/apart.py)
from PySide6.QtCore import QEvent, QEventLoop, QPointF, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QImage, QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QLineEdit  # noqa: E402

from kiasecut import curves, edit, project, soundauto  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from kiasecut.ui.window_sound import MASTER_LANE  # noqa: E402
from test_page_panels import HOME, S, WindowTest, make, setUpModule, tearDownModule, until  # noqa: E402,F401


class Held(WindowTest):
    def begin(self, opened="plain", proj=None):
        """The window on the 剪輯 page with compound opened. What it is asked to do behind it waits for finish()."""
        win = self.window(proj)
        if opened:
            win.open_in_tab(opened)
        self.held = threading.Event()
        self.addCleanup(self.held.set)
        real = MainWindow.run_task

        def run_task(w, what, fn, *more):
            return real(w, what, lambda progress, held=self.held: (held.wait(60), fn(progress))[1], *more)
        p = mock.patch.object(MainWindow, "run_task", run_task)
        p.start()
        self.addCleanup(p.stop)
        return win

    def finish(self):
        self.held.set()
        self.assertTrue(until(lambda: not WindowTest.win.tasks))

    def picture(self, name="a.png"):
        path = os.path.join(tempfile.mkdtemp(dir=HOME), name)
        im = QImage(20, 10, QImage.Format_ARGB32)
        im.fill(QColor("red"))
        self.assertTrue(im.save(path, "PNG"))
        return path

    def new(self, win, level, was):
        return [c for c in project.walk_clips(level["tracks"]) if c["id"] not in was]

    def on(self, level):
        return [(c["id"], c["start_us"]) for t in level["tracks"] for c in t["clips"]]

    def ids(self, level):
        return {c["id"] for c in project.walk_clips(level["tracks"])}


class DropTests(Held):
    """Something dropped on one level, and an edit of another before its files are read."""

    def drop(self, win, kind):
        path = self.picture()
        if kind == "picture":
            win.preview_drop([], [path], 0.5, 0.25, "")
        elif kind == "group":
            win.group_drop([], [path], *self.group, 0)
        else:
            win.layer_drop([], [path], 1, (0.5, 0.25))

    def begin(self, opened="plain", proj=None):
        p = make()
        p["compounds"]["still2"] = dict(json.loads(json.dumps(p["compounds"]["still"], default=str)), name="still2")
        for t in p["compounds"]["still2"]["tracks"]:
            t["id"] += "x"
            for c in t["clips"]:
                c["id"] += "x"
        p = project.link(p)
        level = p["compounds"]["plain"]
        g = edit.make_group(p, level, ["a2"])
        self.group = g["id"], g["tracks"][0]["id"]
        return super().begin(opened, p)

    def test_an_edit_of_another_level_moves_nothing(self):
        for kind, on, other, named in (("picture", "plain", None, "still2"), ("group", "plain", None, "still2"), ("layers", "still", "still2", "comp")):
            with self.subTest(kind=kind):
                win = self.begin(on)
                self.drop(win, kind)
                win.open_in_tab(other or win.proj["active_timeline"])
                was = json.dumps(win.container()["tracks"], default=str)
                win.apply_root("重新命名", lambda root: root["compounds"][named].update(name="other"))
                self.assertEqual(json.dumps(win.container()["tracks"], default=str), was)
                self.finish()

    def test_what_was_dropped_goes_where_it_was_dropped(self):
        for kind, on in (("picture", "plain"), ("group", "plain"), ("layers", "still")):
            for away in (False, True):
                with self.subTest(kind=kind, away=away):
                    win = self.begin(on)
                    level = lambda: win.proj["compounds"][on]
                    was = self.ids(level())
                    self.drop(win, kind)
                    if away:
                        win.open_in_tab(win.proj["active_timeline"])
                        win.apply_root("重新命名", lambda root: root["compounds"]["comp"].update(name="other"))
                    self.finish()
                    made, = self.new(win, level(), was)
                    tf = made["transform"]
                    if kind == "group":
                        self.assertIn(made["id"], self.ids(edit.find(level(), self.group[0])[1]))
                    else:
                        self.assertEqual((tf["x"], tf["y"]), (0.5, 0.25))
                    if kind == "layers":
                        self.assertEqual([c["id"] for c in edit.layers(level())][1], made["id"])

    def places(self, win):
        return json.dumps([(c["id"], c["start_us"], c.get("transform")) for t in win.proj["tracks"] for c in t["clips"]])

    def test_the_level_dropped_on_is_undone(self):
        win = self.begin(None)
        win.apply_root("新增", lambda root: root["compounds"].update(fresh=dict(json.loads(json.dumps(root["compounds"]["comp"], default=str)), name="fresh")))
        win.open_in_tab("fresh")
        self.drop(win, "picture")
        was = self.places(win)
        win.do_undo()
        self.finish()
        self.assertEqual((win.path_ids, self.places(win)), ([], was))

    def test_another_project_has_none_of_it(self):
        win = self.begin(None)                                                 # (on the timeline: the other project's has the same id)
        win.apply_root("重新命名", lambda root: root["compounds"]["comp"].update(name="other"))
        self.drop(win, "picture")
        win.dirty = False
        other = make()
        for c in (c for tr in other["tracks"] for c in tr["clips"]):
            c["id"] += "b"
        win.set_project(other)
        was = json.dumps(win.proj["tracks"], default=str)
        win.apply_root("重新命名", lambda root: root["compounds"]["still2" if "still2" in root["compounds"] else "stillcomp"].update(folder=None))
        self.assertEqual([c["transform"]["x"] for t in win.proj["tracks"] for c in t["clips"] if "transform" in c], [0.0] * 4, was)

    def test_something_else_landing_first_does_not_take_the_place(self):
        win = self.begin("still")
        path = os.path.join(tempfile.mkdtemp(dir=HOME), "a.dng")
        shutil.copy(self.picture(), path)
        edit.find(win.container(), "b1")[1].update(type="image", media={"path": path, "width": 20, "height": 10, "raw": {"source": path, "settings": {}}})
        level = lambda: win.proj["compounds"]["still"]
        was, files = self.ids(level()), self.held
        self.drop(win, "layers")
        self.held = threading.Event()                                          # (the photo is let go by itself, first)
        new = {"path": path + "2", "width": 20, "height": 10, "raw": {"source": path, "settings": {"exposure": 1}}}
        with mock.patch("kiasecut.raw.available", return_value=True), mock.patch("kiasecut.raw.media_of", return_value=new), \
                mock.patch("kiasecut.ui.raw_dialog.RawDialog"), mock.patch("kiasecut.ui.closedwindows.answer", return_value={"exposure": 1}):
            win.develop_raw("b1")
            win.open_in_tab(win.proj["active_timeline"])
            bar = win.statusBar()
            with mock.patch.object(bar, "showMessage", wraps=bar.showMessage) as said:
                self.held.set()
                self.assertTrue(until(lambda: edit.find(level(), "b1")[1]["media"]["path"] == path + "2"))
            self.assertTrue([c for c in said.call_args_list if c.args[0].startswith("RAW") and "still" in c.args[0]], said.call_args_list)
            files.set()
            self.finish()
        made, = self.new(win, level(), was)
        self.assertEqual((made["transform"]["x"], made["transform"]["y"]), (0.5, 0.25))


class MeanwhileTests(Held):
    """What the user is in the middle of, on the level that is open, as files land in another one."""

    def record(self, win, lane, path=()):
        """A control of the sound being dragged while it plays: 邊播邊錄 has these points and is not done."""
        auto = win.sound_auto
        auto.path = list(path)
        auto.values = {lane: 0.5}
        auto.tracks = {lane: [(0, 1.0), (S, 0.5), (2 * S, 0.2)]}

    def sound(self, win, level, lane):
        return soundauto.get(win.proj, level, lane)

    def test_an_automation_being_recorded_stays_where_it_is_recorded(self):
        for lane in (MASTER_LANE, ("track", "t0", "gain")):
            for gone in (False, True):
                with self.subTest(lane=lane, gone=gone):
                    win = self.begin("plain")
                    win.drop_files([self.picture()], None, ("", 0, False))
                    win.open_in_tab(win.proj["active_timeline"])
                    if gone:
                        win.apply_root("刪除", lambda root: edit.delete_compound(root, "plain", force=True))
                    self.record(win, lane)
                    with mock.patch.object(win.sound_auto, "sample"):          # (the control is held on: nothing but the files ends it)
                        self.finish()
                    self.assertEqual(win.sound_auto.tracks, {})
                    self.assertTrue(curves.is_animated(self.sound(win, win.proj, lane)))
                    if not gone:
                        level = win.proj["compounds"]["plain"]
                        self.assertEqual(len(level["tracks"]), 4)              # (and the picture went where it was dropped)
                        self.assertNotIn("keys", json.dumps({k: v for k, v in level.items() if k != "tracks"}, default=str))
                        win.do_undo()                                          # (a step of its own: the recording is not taken back with the files)
                        self.assertTrue(curves.is_animated(self.sound(win, win.proj, lane)))
                    win.do_undo()
                    self.assertFalse(curves.is_animated(self.sound(win, win.proj, lane)))

    def test_keyframes_being_recorded_stay_where_they_are_recorded(self):
        for gone in (False, True):
            with self.subTest(gone=gone):
                win = self.begin("plain")
                win.drop_files([self.picture()], None, ("", 0, False))
                win.open_in_tab(win.proj["active_timeline"])
                if gone:
                    win.apply_root("刪除", lambda root: edit.delete_compound(root, "plain", force=True))
                win.apply("關鍵幀", lambda level: edit.set_param(level, "u2", "transform", "x", {"keys": [[0, 0.0, 0, 0, 0, 0], [S, 0.1, 0, 0, 0, 0]]}))
                name = ("u2", "transform", "x")
                sync = win.sync
                sync.holds.set(name, 0.5, "test")
                sync.recording, sync.session, sync.path = True, {name}, []
                sync.tracks = {name: [[0, 0.3], [S, 0.4], [2 * S, 0.5]]}
                self.finish()
                self.assertFalse(sync.recording)
                x = edit.find(win.proj, "u2")[1]["transform"]["x"]
                self.assertAlmostEqual(curves.value(x, 2 * S), 0.5, places=3)

    def test_the_window_never_leaves_the_open_level(self):
        """What is shown, picked, typed and dragged there goes on; the undo steps are one each."""
        win = self.begin("plain")
        win.drop_files([self.picture()], None, ("", 0, False))
        win.open_in_tab(win.proj["active_timeline"])
        self.go_to(win, 60)
        win.timeline.set_selection({"u1", "u2"}, "u2")
        tl = win.timeline
        r = tl.clip_rect("u2")
        at = QPointF(r.center())
        QTest.mousePress(tl, Qt.LeftButton, Qt.NoModifier, at.toPoint())
        move = QPointF(at.x() + 40, at.y())
        tl.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, move, tl.mapToGlobal(move), Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        self.assertIsNotNone(tl.drag)
        box = QLineEdit(win.inspector)
        self.addCleanup(box.deleteLater)
        box.show()
        box.setText("half ty")
        seen, steps = [], len(win.history.undo_stack)
        look = lambda *_a, **_k: seen.append((list(win.path_ids), win.level_key()))
        with contextlib.ExitStack() as stack:
            for name in ("after_edit", "rebuild", "refresh_inspector", "_show_as_it_is"):
                real = getattr(win, name)
                stack.enter_context(mock.patch.object(win, name, side_effect=lambda *a, real=real, **k: (look(), real(*a, **k))[1]))
            self.finish()
        self.assertTrue(seen)
        self.assertEqual([x for x in seen if x != ([], win.proj["active_timeline"])], [])
        self.assertEqual((win.pos, tl.selected_id, tl.selected_ids, box.text()), (60, "u2", {"u1", "u2"}, "half ty"))
        self.assertEqual({c["id"] for c in tl.level_clips()} & {"a1", "u2"}, {"u2"})       # (the timeline shows its own)
        self.assertEqual(len(win.history.undo_stack), steps + 1)
        self.assertIsNotNone(tl.drag)
        QTest.mouseRelease(tl, Qt.LeftButton, Qt.NoModifier, move.toPoint())
        self.assertNotEqual(edit.find(win.proj, "u2")[1]["start_us"], 5 * S)               # (what was dragged is put down there)

    def test_an_edit_while_the_end_shows_a_message(self):
        """部分檔案無法匯入 waits for a click: what is edited meanwhile - by a timer, another job - is no part of the files' own."""
        bad = os.path.join(tempfile.mkdtemp(dir=HOME), "bad.png")
        with open(bad, "w") as fh:
            fh.write("no picture")
        for page, files in ((0, [bad]), (0, [bad, None]), (2, [bad])):
            with self.subTest(page=page, files=len(files)):
                win = self.begin("plain")
                win.drop_files([f or self.picture() for f in files], None, ("", 0, False))
                win.open_in_tab(win.proj["active_timeline"])
                win.set_page(page)
                was = len(win.proj["compounds"]["plain"]["tracks"])
                def warning(*_a):
                    loop = QEventLoop()
                    QTimer.singleShot(0, lambda: (win.apply("新增標記", edit.add_marker, S), loop.quit()))
                    loop.exec()
                with mock.patch("kiasecut.ui.window_media.QMessageBox.warning", side_effect=warning) as asked, \
                        mock.patch.object(win.page_rules, "say_refused") as refused:
                    self.finish()
                asked.assert_called_once()
                self.assertEqual(len(win.proj["compounds"]["plain"].get("markers") or []), 0)
                self.assertEqual(len(edit.markers_of(win.proj)), 0 if page else 1)
                self.assertEqual(refused.called, bool(page))
                self.assertEqual(len(win.proj["compounds"]["plain"]["tracks"]), was + len(files) - 1)

    def test_work_for_the_whole_project_is_of_no_level(self):
        """整理素材庫 ends with an edit of every clip (照檔案方向轉正): not refused for the level that was open as it began."""
        win = self.begin("plain")
        def done(_r):
            with win.page_rules.allowed():
                win.apply_root("改名", lambda root: root["compounds"]["comp"].update(name="turned"))
        win.run_task("整理素材庫", lambda _p: 1, done, self.fail)
        win.open_in_tab(win.proj["active_timeline"])
        win.apply_root("刪除", lambda root: edit.delete_compound(root, "plain", force=True))
        with mock.patch.object(win.statusBar(), "showMessage", wraps=win.statusBar().showMessage) as said:
            self.finish()
        self.assertEqual(win.proj["compounds"]["comp"]["name"], "turned")
        self.assertFalse([c for c in said.call_args_list if "放在" in c.args[0]])

    def test_a_level_takes_what_lands_in_it_as_when_it_is_open(self):
        for kid, long in (("plain", True), ("still", False)):
            with self.subTest(kid=kid):
                win = self.begin(kid)
                had = self.ids(win.container())
                win.drop_files([self.picture()], None, ("", 2 * S if long else 0, False))
                win.open_in_tab(win.proj["active_timeline"])
                win.timeline.set_selection({"u2"}, "u2")
                self.finish()
                level = win.proj["compounds"][kid]
                made, = self.new(win, level, had)
                if long:                                                       # (it ends after what was the end)
                    self.assertGreater(made["start_us"] + made["duration_us"], 4 * S)
                    self.assertEqual(level["duration_us"], made["start_us"] + made["duration_us"])
                else:                                                          # (one frame, as all of a picture)
                    self.assertEqual((made["start_us"], made["duration_us"]), (0, level["duration_us"]))
                    self.assertLess(level["duration_us"], S / 20)
                self.assertEqual((win.timeline.selected_id, win.timeline.selected_ids), ("u2", {"u2"}))


class ProjectTests(Held):
    """Work that was begun in a project (or a level of it) that is not open any more when it is done."""

    def model(self):
        path = os.path.join(tempfile.mkdtemp(dir=HOME), "m.obj")
        with open(path, "w") as fh:
            fh.write("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        return path

    def raw(self, win):
        path = self.picture("a.dng")
        edit.find(win.container(), "b1")[1].update(type="image", media={"path": path, "width": 20, "height": 10, "raw": {"source": path, "settings": {}}})
        return path

    def start(self, win, kind):
        """-> the file the user gave"""
        if kind == "files":
            path = self.picture()
            win.drop_files([path], None, ("", 0, False))
        elif kind == "a model":
            path = self.model()
            win.import_models([path], "", 0)
        else:
            path = self.raw(win)
            new = {"path": path + "2", "width": 20, "height": 10, "raw": {"source": path, "settings": {"exposure": 1}}}
            for p in (mock.patch("kiasecut.raw.available", return_value=True), mock.patch("kiasecut.raw.media_of", return_value=new),
                      mock.patch("kiasecut.ui.raw_dialog.RawDialog"), mock.patch("kiasecut.ui.closedwindows.answer", return_value={"exposure": 1})):
                p.start()
                self.addCleanup(p.stop)
            win.develop_raw("b1")
        return path

    def content(self, win):
        return json.dumps([win.proj[k] for k in ("tracks", "compounds", "library")], default=str, sort_keys=True)

    def said(self, win):
        return mock.patch.object(win.statusBar(), "showMessage", wraps=win.statusBar().showMessage)

    def test_another_project_gets_none_of_it(self):
        for kind in ("files", "a model", "a RAW photo"):
            for page in (0, 2):
                for then in ("new", "opened"):                                 # (opened: the same one again, whose clips have the same ids)
                    with self.subTest(kind=kind, page=page, then=then):
                        win = self.begin("still")
                        path = self.start(win, kind)
                        win.dirty = False
                        win.set_project(project.new(640, 360, 30.0) if then == "new" else make())
                        win.set_page(page)
                        was = self.content(win)
                        with self.said(win) as said:
                            self.finish()
                        self.assertEqual((self.content(win), win.dirty, win.history.undo_stack), (was, False, []))
                        self.assertTrue(os.path.exists(path))
                        self.assertTrue(any(os.path.dirname(path).replace("\\", "/") in c.args[0] for c in said.call_args_list), said.call_args_list)

    def test_no_project_is_open_any_more(self):
        for kind in ("files", "a model", "a RAW photo"):
            with self.subTest(kind=kind):
                win = self.begin("still")
                path = self.start(win, kind)
                win.dirty = False
                self.assertTrue(win.close_project())
                with self.said(win) as said:
                    self.finish()
                self.assertIsNone(win.proj)
                self.assertTrue(os.path.exists(path))
                self.assertTrue(any(os.path.dirname(path).replace("\\", "/") in c.args[0] for c in said.call_args_list), said.call_args_list)

    def test_saved_meanwhile_it_is_the_same_project(self):
        win = self.begin("plain")
        had = self.ids(win.container())
        self.start(win, "files")
        win.root = tempfile.mkdtemp(dir=HOME)                                  # (儲存: the project has a folder now)
        self.addCleanup(setattr, win, "root", None)
        self.finish()
        self.assertEqual(len(self.new(win, win.container(), had)), 1)

    def test_the_tab_was_closed(self):
        for kind in ("files", "a model"):
            with self.subTest(kind=kind):
                win = self.begin("plain")
                level = lambda: win.proj["compounds"]["plain"]
                had = self.ids(level())
                self.start(win, kind)
                win.close_timeline(win.current_tab())
                self.assertNotEqual(win.level_key(), "plain")
                was = self.on(win.proj)
                with self.said(win) as said:
                    self.finish()
                self.assertEqual(len(self.new(win, level(), had)), 1)
                self.assertEqual(self.on(win.proj), was)
                self.assertIn("plain", said.call_args.args[0])                 # (said where it went, last)

    def test_the_level_is_gone(self):
        for kind in ("files", "a model"):
            for gone in ("deleted", "undone"):
                with self.subTest(kind=kind, gone=gone):
                    win = self.begin(None)
                    win.apply_root("新增", lambda root: root["compounds"].update(
                        fresh=dict(json.loads(json.dumps(root["compounds"]["comp"], default=str)), name="fresh", component=False)))
                    win.open_in_tab("fresh")
                    path = self.start(win, kind)
                    if gone == "undone":
                        win.do_undo()
                    else:
                        win.apply_root("刪除", lambda root: edit.delete_compound(root, "fresh", force=True))
                    self.assertNotIn("fresh", win.proj["compounds"])
                    was = json.dumps([win.proj["tracks"], win.proj["compounds"]], default=str, sort_keys=True)
                    with self.said(win) as said:
                        self.finish()
                    self.assertEqual(json.dumps([win.proj["tracks"], win.proj["compounds"]], default=str, sort_keys=True), was)
                    self.assertTrue(os.path.exists(path))
                    self.assertIn("已經不在了", said.call_args.args[0])

    def test_a_recording_of_another_project(self):
        win = self.begin("plain")
        path = self.picture("r.wav")
        r = win.record
        r.proj, r.loop = win.proj, None
        win.dirty = False
        win.set_project(project.new(640, 360, 30.0))
        was = self.content(win)
        with mock.patch.object(r.rec, "stop", return_value=[("t1", path, 2 * S)]), self.said(win) as said:
            r.stop()
        self.assertEqual((self.content(win), win.dirty), (was, False))
        self.assertTrue(os.path.exists(path))
        self.assertIn(os.path.dirname(path).replace("\\", "/"), said.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
