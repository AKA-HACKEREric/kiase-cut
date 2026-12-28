"""What is being changed in KiaseLive's editor shows in OBS while it is changed (kiaselive/follow.py)."""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QImage, QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, project  # noqa: E402
from kiaselive import editor, follow, scenes, show  # noqa: E402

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
        self.addCleanup(lambda: [sock.abort() for sock in list(w.teller.watchers)])      # (after it is closed: the next test waits for its own)
        self.addCleanup(self.s.close)
        w.teller.show(False)                                 # (the picture alone: EditingTests are about the frame and the handles.
        #                                                      Not by the menu: that is kept in the settings of whoever runs this)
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

    def test_files_landing_in_another_scene_are_not_what_is_followed(self):
        w = self.win
        w.apply_root("新增", scenes.ready, "live2", "二")
        path = os.path.join(self.dir, "p.png")
        QImage(20, 10, QImage.Format_RGB32).save(path)
        held, real = threading.Event(), type(w).run_task
        self.addCleanup(held.set)
        with mock.patch.object(type(w), "run_task", lambda win, what, fn, *more: real(win, what, lambda p: (held.wait(60), fn(p))[1], *more)):
            w.open_in_tab("live2")
            w.drop_files([path], None, ("", 0, False))
        w.open_in_tab("live1")
        w.sync.holds.set((self.cid, "transform", "x"), 0.5, "test")
        lines = []
        with mock.patch.object(w.teller, "_level", side_effect=lambda real=w.teller._level: lines.append(real()) or lines[-1]):
            held.set()
            self.pump(lambda: not w.tasks)
        self.assertEqual(len([c for t in w.proj["compounds"]["live2"]["tracks"] for c in t["clips"]]), 1)
        self.assertEqual({x["level"] for x in lines}, {"live1"})
        now, = w.teller.now
        self.assertEqual((now["level"], [v[:4] for v in now["values"]]), ("live1", [[self.cid, "transform", "x", 0.5]]))
        w.sync.holds.clear()                                                   # (given up)
        w.teller.tell()
        w.apply_root("刪除", lambda root: edit.delete_compound(root, "live2", force=True))

    def test_a_path_half_drawn_is_in_what_closing_writes(self):
        w = self.win
        pv = w.preview
        self.assertTrue(pv.pen_begin())
        pv.pen["paths"][0]["nodes"] = [[100, 100, 0, 0, 0, 0], [300, 100, 0, 0, 0, 0]]
        self.assertTrue(w.maybe_save())
        self.assertIsNone(pv.pen)
        with open(self.path, encoding="utf-8") as fh:
            self.assertIn('"family": "path"', json.dumps(json.load(fh)))
        w.do_undo()                                                            # (the other tests look at the middle of the picture)

    def test_a_drag_given_up_goes_back(self):
        w = self.win
        w.live_params(self.cid, "transform", {"x": 0.5})
        self.pump(lambda: self.near(480))
        w.cancel_live("preview")
        self.pump(lambda: self.near(320))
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
        seen = self.steady()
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
        return self.while_written(self.middle, seconds)

    def while_written(self, look, seconds=1.0):
        """[look()] all the way from now until the file has everything and it has been read, and for some seconds at least."""
        seen, end = [], time.time() + seconds
        self.pump(lambda: seen.append(look()) or time.time() > end and not self.win.dirty and not self.s.over, 30)
        return seen + [look()]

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
        seen = self.while_written(width)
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

    def test_a_helper_from_before_an_update(self):
        w, got = self.win, []
        before = set(w.teller.watchers)

        def old():
            with editor.reach(editor.server_name(self.path)) as f:
                f.write(b'{"watch": true}\n')
                try:
                    got.append(f.read(100))
                except OSError:                              # (how Windows says that the other side is gone)
                    got.append(b"")
        t = threading.Thread(target=old)
        t.start()
        self.pump(lambda: got)
        t.join()
        self.assertEqual(got, [b""])                         # (told nothing it could not read)
        self.assertFalse(set(w.teller.watchers) - before)

    def test_another_source_connects_in_a_drag(self):
        t = follow.Teller(self.win)
        one, two = (mock.Mock(bytesToWrite=lambda: 0) for _ in range(2))
        t.add(one)
        self.win.live_params(self.cid, "transform", {"x": 0.5})
        t.tell()                                             # (to be said in a moment)
        t.add(two)
        t.say()
        self.assertIn(b"0.5", two.write.call_args[0][0])
        self.assertEqual(one.write.call_args, two.write.call_args)

    def laid_out(self, component):
        """The text and a rectangle behind it, laid out by 自動排版: as wide while the words are changed as they are afterwards."""
        from test_layoutrun import shape                     # (here: it makes an application of its own when there is none)
        w = self.win

        def framed(root):
            level = w.container(root)
            back = shape(level, 50, 50, long=edit.find(level, self.cid)[1]["duration_us"])
            back["layout"] = {"absolute": True, "w": "fill", "h": "fill"}
            ids = [back["id"], self.cid]
            c = edit.make_compound(root, level, ids, static=True, component=True) if component else edit.make_group(root, level, ids)
            c["compound"]["auto_layout"] = {"basis": "own", "dir": "row", "gap": 10.0, "at": [100.0, 100.0], "pad": [10, 20, 10, 20],
                                            "size": ["hug", "hug"]}
            return c["compound_id"]

        def wide():
            return int(self.s.draw(0)[..., 3].any(axis=0).sum())
        kid = w.apply_root("群組", framed)
        if component:
            w.open_in_tab(kid)
        self.steady()
        before = wide()
        size = edit.find(w.container(), self.cid)[1]["text"].get("size") or 6.0
        w.on_live_edit([self.cid], "text", "size", size * 2)
        self.pump(lambda: self.s.over)
        live = wide()
        w.on_param_edited([self.cid], "text", "size", size * 2)
        self.steady()
        after = wide()
        w.open_in_tab("live1")
        w.do_undo()
        w.do_undo()
        self.assertGreater(after, before * 1.3)
        self.assertLessEqual(abs(after - live), 2)

    def test_a_group_laid_out_follows_its_words(self):
        self.laid_out(False)

    def test_a_component_laid_out_follows_its_words(self):
        self.laid_out(True)

    def test_the_editor_closing_in_a_drag(self):
        w = self.win
        w.live_params(self.cid, "transform", {"x": 0.5})
        self.pump(lambda: self.near(480))
        for sock in list(w.teller.watchers):
            sock.abort()
        self.pump(lambda: self.near(320))                    # (what the project has, not a drag nobody will end)
        self.pump(lambda: w.teller.watchers and self.near(480))       # (and it finds the editor again)


class EditingTests(FollowTests):
    """在 OBS 顯示編輯畫面: the frame and handles of what is selected, the caret and the selection of words being typed."""

    def setUp(self):
        super().setUp()
        self.win.teller.show(True)
        self.win.timeline.set_selection({self.cid}, self.cid)
        self.win.refresh_inspector()
        self.win.rebuild()

    def tearDown(self):
        self.win.teller.show(False)
        super().tearDown()

    def corners(self):
        box = next(b for b in self.win.preview.visible_boxes() if b.clip["id"] == self.cid)
        return [(round(q.x()), round(q.y())) for q in box.corners()]

    def framed(self):
        """Whether what the source shows has the frame at every corner of the text's box."""
        return self.marked(self.s.draw(0), self.corners())

    @staticmethod
    def marked(a, points):
        """Whether something is drawn at each of points, or beside it (a handle is a few px, fewer the bigger the preview is)."""
        return all(a[y - 1:y + 2, x - 1:x + 2, 3].max() > 128 for x, y in points)

    def test_the_frame_goes_along(self):
        w = self.win
        self.pump(self.framed)
        first = self.corners()
        w.live_params(self.cid, "transform", {"x": 0.25})
        self.pump(lambda: self.corners() != first and self.framed())
        self.assertFalse(self.marked(self.s.draw(0), first[:1]))      # (not where it was as well)
        w.on_preview_params(self.cid, "transform", {"x": 0.25})
        self.pump(lambda: not w.dirty and self.framed())

        self.steady(0.5)
        kept = self.s.content
        w.timeline.set_selection(set(), None)                # nothing selected: only the picture
        w.preview.set_scene(w.preview_view(), 0, None, set())
        w.teller.look()
        self.pump(lambda: not self.framed())
        self.assertIs(self.s.content, kept)                  # (a frame is no reason to make the scene again)
        w.timeline.set_selection({self.cid}, self.cid)
        w.rebuild()
        self.pump(self.framed)
        w.teller.show(False)
        self.pump(lambda: not self.framed())

    def test_the_menu(self):
        w, kept = self.win, {}
        with mock.patch.object(w, "settings", lambda: mock.Mock(setValue=kept.__setitem__)):
            w.editing_action.setChecked(True)
            w.editing_action.setChecked(False)
            self.assertEqual((w.teller.shows, kept), (False, {"show_editing": "false"}))
            w.editing_action.setChecked(True)
            self.assertEqual((w.teller.shows, kept), (True, {"show_editing": "true"}))

    def test_not_in_another_scene(self):
        other = show.Show({"project": self.path, "compound": "live1"}, 640, 360, 60.0)
        self.addCleanup(other.close)
        self.pump(self.framed)
        other.hear(dict(self.s.said, editing=dict(self.s.said["editing"], level="live2")))
        self.assertTrue(other.relay())
        x, y = self.corners()[0]
        self.assertFalse(self.marked(other.draw(0), [(x, y)]))
        other.hear(self.s.said)
        self.assertTrue(other.relay())
        self.assertTrue(self.marked(other.draw(0), [(x, y)]))

    def test_a_source_of_another_size(self):
        big = show.Show({"project": self.path, "compound": "live1"}, 1280, 1000, 60.0)       # (the scene is 1280 x 720 in it, 140 px down)
        self.addCleanup(big.close)
        self.pump(self.framed)
        big.hear(self.s.said)
        self.assertTrue(big.relay())
        self.assertTrue(self.marked(big.draw(0), [(x * 2, y * 2 + 140) for x, y in self.corners()]))

    def test_the_caret_and_the_selection(self):
        w, pv = self.win, self.win.preview
        w.resize(1400, 900)
        w.show()
        w.activateWindow()
        self.addCleanup(w.hide)
        end = time.time() + 0.3
        self.pump(lambda: time.time() > end)
        pv.edit_text(next(b for b in pv.visible_boxes() if b.clip["id"] == self.cid))
        self.pump(lambda: pv.text_box is not None)

        def blue():
            a = self.s.draw(0).astype(int)
            return int(((a[..., 2] > a[..., 0] + 40) & (a[..., 3] > 60)).sum())
        QTest.keyClick(pv.text_box, Qt.Key_Home, Qt.ControlModifier)
        self.pump(lambda: blue() < 40)
        QTest.keyClick(pv.text_box, Qt.Key_End, Qt.ControlModifier | Qt.ShiftModifier)
        self.pump(lambda: blue() > 200)
        w.teller.show(False)
        self.pump(lambda: blue() < 40)
        w.teller.show(True)
        self.pump(lambda: blue() > 200)
        QTest.keyClick(pv.text_box, Qt.Key_Escape)
        self.pump(lambda: blue() < 40)


for name in [n for n in dir(FollowTests) if n.startswith("test_")]:
    setattr(EditingTests, name, None)                        # (run there)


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
        batch = {"level": "a", "canvas": [640, 360], "values": [], "file": None, "words": [c["id"], None, "你好", None]}
        follow.put_over(p, json.loads(json.dumps([batch])))
        self.assertEqual(c["text"]["content"], "你好")
        self.assertNotIn("editing", c["text"])               # (no caret)
        batch["words"][3] = {"caret": 1, "anchor": 0, "compose": [0, 0], "on": True}
        follow.put_over(p, json.loads(json.dumps([batch])))
        self.assertEqual(c["text"]["editing"]["caret"], 1)

    def test_what_is_gone_is_left_out(self):
        p, c = self.project()
        was = json.dumps(c, sort_keys=True)
        gone = {"canvas": [640, 360], "file": None, "values": [["nobody", "transform", "x", 1.0, False], [c["id"], "fx:nothing", "x", 1.0, False]],
                "words": ["nobody", None, "x", None], "dups": {"nobody": {"x": 0.0}}}
        follow.put_over(p, [dict(gone, level="a"), dict(gone, level="no such level")])
        self.assertEqual(json.dumps(c, sort_keys=True), was)

    def test_unfinished_words_of_the_input_method_are_not_shown(self):
        self.assertEqual(follow.finished("你ㄏㄠ好", {"compose": (1, 3)}), "你好")
        self.assertEqual(follow.finished("你好", {"compose": (0, 0)}), "你好")


if __name__ == "__main__":
    unittest.main()
