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
        im.save(path)
        return path

    def new(self, win, level, was):
        return [c for c in project.walk_clips(level["tracks"]) if c["id"] not in was]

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


if __name__ == "__main__":
    unittest.main()
