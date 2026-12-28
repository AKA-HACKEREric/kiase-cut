"""Files are imported behind the window: what is opened, closed or edited meanwhile is not what they were dropped on. In a real window; only
when the work behind it is done is up to the test (Held)."""
import json
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401  (a home of its own: tests/apart.py)
from PySide6.QtGui import QColor, QImage  # noqa: E402

from kiasecut import edit, project  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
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

    def test_the_level_dropped_on_is_undone(self):
        win = self.begin(None)
        win.apply_root("新增", lambda root: root["compounds"].update(fresh=dict(json.loads(json.dumps(root["compounds"]["comp"], default=str)), name="fresh")))
        win.open_in_tab("fresh")
        self.drop(win, "picture")
        win.do_undo()
        was = json.dumps(win.proj["tracks"], default=str)
        self.finish()
        self.assertEqual((win.path_ids, json.dumps(win.proj["tracks"], default=str)), ([], was))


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
