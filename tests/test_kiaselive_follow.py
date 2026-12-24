"""What is being changed in KiaseLive's editor shows in OBS while it is changed (kiaselive/follow.py)."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, project  # noqa: E402
from kiaselive import follow, scenes, show  # noqa: E402

APP = QApplication.instance() or QApplication([])


class FollowTests(unittest.TestCase):
    """An editor's window (not on the screen) and a source's Show, joined as the two programs are."""

    @classmethod
    def setUpClass(cls):
        from kiaselive.window import LiveWindow
        cls.dir = tempfile.mkdtemp()
        cls.path = os.path.join(cls.dir, "集合", "集合.kiasecut.json")
        cls.win = LiveWindow()
        cls.win.serve(cls.path)
        cls.win.show_scene({"project": cls.path, "scene": "live1", "name": "一", "width": 640, "height": 360, "fps": 60.0})

    @classmethod
    def tearDownClass(cls):
        cls.win.close()
        cls.win.deleteLater()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        w = self.win
        w.do_text()
        self.cid = w.timeline.selected_id
        self.pump(lambda: not w.dirty)
        self.s = show.Show({"project": self.path, "compound": "live1"}, 640, 360, 60.0)
        self.addCleanup(self.s.close)
        self.s.follow()
        self.pump(lambda: w.teller.watchers and self.middle() is not None)

    def tearDown(self):
        w = self.win
        w.cancel_live("preview")
        w.apply("刪除", edit.delete, self.cid)
        self.pump(lambda: not w.dirty)

    def pump(self, true, seconds=10):
        end = time.time() + seconds
        while not true():
            self.assertLess(time.time(), end, "waited too long")
            APP.processEvents()
            time.sleep(0.002)

    def middle(self):
        """The middle (x) of what the source shows, None when it shows nothing."""
        at = np.flatnonzero(self.s.draw(0)[..., 3].any(axis=0))
        return float(at.mean()) if len(at) else None

    def near(self, x):
        got = self.middle()
        return got is not None and abs(got - x) < 3

    def test_a_drag_shows_before_it_is_an_edit(self):
        w = self.win
        with open(self.path, "rb") as fh:
            file = fh.read()
        for x in (0.1, 0.25, 0.5):
            w.live_params(self.cid, "transform", {"x": x})
            self.pump(lambda x=x: self.near(320 + 320 * x))
        with open(self.path, "rb") as fh:
            self.assertEqual(fh.read(), file)                # (it did not come by the file)
        self.assertFalse(w.dirty)

        w.on_preview_params(self.cid, "transform", {"x": 0.5})        # let go: it never goes back on its way through the file
        self.assertTrue(w.dirty)
        self.assertLess(max(abs(x - 480) for x in self.steady()), 3)
        w.do_undo()
        self.pump(lambda: self.near(320))

    def test_a_drag_given_up_goes_back(self):
        w = self.win
        w.live_params(self.cid, "transform", {"x": 0.5})
        self.pump(lambda: self.near(480))
        w.cancel_live("preview")
        self.pump(lambda: self.near(320), 2)
        self.assertFalse(w.dirty)

    def test_several_at_once_and_copies(self):
        w = self.win
        w.live_moves({self.cid: {"x": -0.5, "y": 0.0}})
        self.pump(lambda: self.near(160))
        w.cancel_live("preview")
        self.pump(lambda: self.near(320))
        w.live_dup({self.cid: {"x": 0.5, "y": 0.0}})
        self.pump(lambda: self.near(400))                    # (the text and its copy)
        w.on_preview_dup({self.cid: {"x": 0.5, "y": 0.0}})
        seen = []
        end = time.time() + 1.0
        self.pump(lambda: seen.append(self.middle()) or time.time() > end)
        self.assertLess(max(abs(x - seen[0]) for x in seen), 3)
        w.do_undo()
        self.pump(lambda: self.near(320))

    def test_steps_without_a_drag_show_at_once(self):
        """The arrow keys: every step is an edit of its own, and the file is written only once they stop."""
        w = self.win
        for i in range(1, 6):
            w.on_preview_moves({self.cid: {"x": 0.1 * i, "y": 0.0}})
        self.assertTrue(w.dirty)
        w._writer.stop()                                     # (not written: it has to come the other way)
        self.pump(lambda: self.near(480))
        w._writer.start()
        self.pump(lambda: not w.dirty)
        w.apply("移動位置", edit.set_param, self.cid, "transform", "x", 0.0, 0)
        self.pump(lambda: self.near(320))

    def steady(self, seconds=1.0):
        """What the source shows ([middle]) until the file has everything and nothing is put over it any more."""
        seen, end = [], time.time() + seconds
        self.pump(lambda: seen.append(self.middle()) or time.time() > end)
        self.assertFalse(self.win.dirty)
        self.assertEqual(self.s.over, [])
        return seen

    def test_the_mouse_on_the_canvas(self):
        w, pv = self.win, self.win.preview
        w.resize(1400, 900)
        w.show()
        self.addCleanup(w.hide)
        w.timeline.set_selection({self.cid}, self.cid)
        w.refresh_inspector()
        end = time.time() + 0.3
        self.pump(lambda: time.time() > end)
        a = pv.canvas_rect().center()                        # (where the text is)
        a = QPoint(round(a.x()), round(a.y()))

        def mouse(kind, pos, button, buttons):
            APP.sendEvent(pv, QMouseEvent(kind, QPointF(pos), QPointF(pv.mapToGlobal(pos)), button, buttons, Qt.NoModifier))
        mouse(QEvent.MouseButtonPress, a, Qt.LeftButton, Qt.LeftButton)
        for i in range(1, 9):
            mouse(QEvent.MouseMove, a + QPoint(10 * i, 0), Qt.NoButton, Qt.LeftButton)
        self.pump(lambda: self.middle() > 340)
        self.assertFalse(w.dirty)
        end = time.time() + 0.3
        self.pump(lambda: time.time() > end)
        at = self.middle()
        mouse(QEvent.MouseButtonRelease, a + QPoint(80, 0), Qt.LeftButton, Qt.NoButton)
        self.assertTrue(w.dirty)
        self.assertLess(max(abs(x - at) for x in self.steady()), 3)

    def test_typing_on_the_canvas(self):
        w, pv = self.win, self.win.preview
        w.resize(1400, 900)
        w.show()
        w.activateWindow()
        self.addCleanup(w.hide)
        w.timeline.set_selection({self.cid}, self.cid)
        w.refresh_inspector()
        end = time.time() + 0.3
        self.pump(lambda: time.time() > end)

        def width():
            return int(self.s.draw(0)[..., 3].any(axis=0).sum())
        was = width()
        pv.edit_text(next(b for b in pv.visible_boxes() if b.clip["id"] == self.cid))
        self.pump(lambda: pv.text_box is not None)
        QTest.keyClick(pv.text_box, Qt.Key_End, Qt.ControlModifier)
        QTest.keyClicks(pv.text_box, "WWWW")
        self.pump(lambda: width() > was * 1.3)
        self.assertFalse(w.dirty)
        now = width()
        QTest.keyClick(pv.text_box, Qt.Key_Escape)
        seen, end = [], time.time() + 1.0
        self.pump(lambda: seen.append(width()) or time.time() > end)
        self.assertFalse(w.dirty)
        self.assertLessEqual(max(abs(x - now) for x in seen), 2)       # (it never says the old words again)

    def test_a_layer_of_a_compound_in_the_scene(self):
        w = self.win
        w.apply_root("靜態複合片段", lambda root: edit.make_compound(root, w.container(root), [self.cid], static=True))
        kid = next(c["compound_id"] for t in w.container()["tracks"] for c in t["clips"] if c.get("compound_id"))
        w.open_in_tab(kid)
        self.pump(lambda: not w.dirty)
        w.live_params(self.cid, "transform", {"x": 0.5})
        self.pump(lambda: self.near(480))
        w.on_preview_params(self.cid, "transform", {"x": 0.5})
        self.assertLess(max(abs(x - 480) for x in self.steady()), 3)
        w.open_in_tab("live1")
        w.do_undo()
        w.do_undo()
        self.pump(lambda: not w.dirty)
        self.pump(lambda: self.near(320))

    def test_the_editor_closing_in_a_drag(self):
        w = self.win
        w.live_params(self.cid, "transform", {"x": 0.5})
        self.pump(lambda: self.near(480))
        for sock in list(w.teller.watchers):
            sock.abort()
        self.pump(lambda: self.near(320), 5)                 # (what the project has, not a drag nobody will end)
        self.pump(lambda: w.teller.watchers and self.near(480))       # (and it finds the editor again)


class OverTests(unittest.TestCase):
    """What is put over a reading of the project."""

    def project(self):
        p = project.new(640, 360, 60.0)
        for k in ("a", "b"):
            p["compounds"][k] = scenes.new_scene(k, 640, 360)
        project.link(p)
        c = edit.add_text(p["compounds"]["a"], 0)
        return p, c

    def test_a_value_the_file_has_is_not_put_over_it(self):
        batches = [{"level": "a", "file": None}, {"level": "a", "file": 5}, {"level": "a", "file": 9}]
        self.assertEqual([b["file"] for b in follow.fresh(batches, 5)], [None, 9])
        self.assertEqual([b["file"] for b in follow.fresh(batches, 4)], [None, 5, 9])
        self.assertEqual([b["file"] for b in follow.fresh(batches, 12)], [None])

    def test_words_being_typed(self):
        p, c = self.project()
        batch = {"level": "a", "canvas": [640, 360], "values": [], "file": None, "words": [c["id"], None, "你好"]}
        follow.put_over(p, json.loads(json.dumps([batch])))
        self.assertEqual(c["text"]["content"], "你好")
        self.assertNotIn("editing", c["text"])               # (no caret in OBS)

    def test_what_is_gone_is_left_out(self):
        p, c = self.project()
        was = json.dumps(c, sort_keys=True)
        gone = {"canvas": [640, 360], "file": None, "values": [["nobody", "transform", "x", 1.0, False], [c["id"], "fx:nothing", "x", 1.0, False]],
                "words": ["nobody", None, "x"], "dups": {"nobody": {"x": 0.0}}}
        follow.put_over(p, [dict(gone, level="a"), dict(gone, level="no such level")])
        self.assertEqual(json.dumps(c, sort_keys=True), was)

    def test_unfinished_words_of_the_input_method_are_not_shown(self):
        self.assertEqual(follow.finished("你ㄏㄠ好", {"compose": (1, 3)}), "你好")
        self.assertEqual(follow.finished("你好", {"compose": (0, 0)}), "你好")


if __name__ == "__main__":
    unittest.main()
