"""自動排版 in KiaseCut's window: an edit stores it, what is dragged is followed at once, and what the canvas picks is where the
layers are drawn at the playhead."""
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

import shiboken6  # noqa: E402
from PySide6.QtCore import QEvent, QEventLoop, QPointF, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from kiasecut import canvasgeo, edit, layoutrun, project, render, userlib  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from tests.test_layoutrun import FPS, S, H, W, shape, words  # noqa: E402


def wait(s=0.15):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.005)


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = w = MainWindow()
        w.resize(1500, 950)
        w.show()

    @classmethod
    def tearDownClass(cls):
        cls.win.dirty = False
        cls.win.close()

    def open(self, text, **var):
        p = project.new(W, H, fps=FPS)
        back, tx = shape(p, 50, 50), words(p, text)
        back["layout"] = {"absolute": True, "w": "fill", "h": "fill"}
        if var:
            tx["text"]["vars"] = [dict({"name": "T", "kind": "time", "source": "elapsed", "value": 598.0, "format": "m:ss"})]
        g = edit.make_group(p, p, [back["id"], tx["id"]])
        g["compound"]["auto_layout"] = {"basis": "own", "dir": "row", "gap": 10.0, "at": [100.0, 200.0], "pad": [10, 20, 10, 20]}
        self.back, self.tx, self.gid = back["id"], tx["id"], g["id"]
        self.win.dirty = False
        self.win.set_project(project.link(p))
        self.win.apply("x", lambda lvl: None)
        self.win.timeline.set_selection({self.tx}, self.tx)
        wait()

    def drawn(self, view, frame=0):
        """{id: width} of the group's layers in what the renderer is given."""
        g = edit.find(view, self.gid)[1]
        t = round(frame / view["fps"] * S)
        from kiasecut import layoutrun
        with layoutrun.forcing(view.get("laying")):
            tracks = render.group_content(g, W, H, t, view["fps"])["tracks"]
        return {c["id"]: canvasgeo.Box(c, W, H, t).w for tr in tracks for c in tr["clips"]}

    def boxes(self):
        g = next(b for b in self.win.preview.visible_boxes() if b.clip["id"] == self.gid)
        return {k.clip["id"]: k for k in g.kids}

    def test_words_changed_and_a_value_dragged(self):
        self.open("one")
        a = self.boxes()
        self.assertAlmostEqual(a[self.back].w, a[self.tx].w + 40, delta=0.2)
        self.win.apply("x", lambda lvl: edit.set_param(lvl, self.tx, "text", "content", "one and more"))
        wait()
        b = self.boxes()
        self.assertGreater(b[self.back].w, a[self.back].w + 50)
        self.assertAlmostEqual(b[self.back].w, b[self.tx].w + 40, delta=0.2)
        self.win.live_params(self.tx, "text", {"size": 15.0})
        self.assertTrue(self.win.sync.holds.values)
        live, view = self.boxes(), self.win.snapshot(shared=True)
        self.assertGreater(live[self.back].w, b[self.back].w + 50)       # (the box goes with the drag, before it is an edit)
        self.assertAlmostEqual(live[self.back].w, live[self.tx].w + 40, delta=0.2)
        self.assertAlmostEqual(self.drawn(view)[self.back], live[self.back].w, delta=0.2)
        self.win.sync.holds.clear()

    def test_the_canvas_picks_a_running_box_where_it_is(self):
        self.open("{T}", clock=True)
        wide = {}
        for f in (59, 60):
            self.win.seek(round(f * self.win.fps / FPS))
            end = time.monotonic() + 20                                      # (the preview gets there when the frame is drawn)
            while abs(self.win.preview.t_us - f / FPS * S) > 0.5 / FPS * S and time.monotonic() < end:
                wait(0.02)
            self.assertAlmostEqual(self.win.preview.t_us, f / FPS * S, delta=0.5 / FPS * S)
            b = self.boxes()
            wide[f] = b[self.back].w
            self.assertAlmostEqual(b[self.back].w, b[self.tx].w + 40, delta=0.2)
        self.assertGreater(wide[60], wide[59] + 10)


class SectionTests(WindowTests):
    """The inspector's section and the menus' 加入自動排版."""
    test_words_changed_and_a_value_dragged = test_the_canvas_picks_a_running_box_where_it_is = None

    def plain(self, *made):
        p = project.new(W, H, fps=FPS)
        ids = [fn(p)["id"] for fn in made]
        self.win.dirty = False
        self.win.set_project(project.link(p))
        self.win.apply("x", lambda lvl: None)
        return ids

    def pick(self, *ids):
        self.win.timeline.set_selection(set(ids), ids[0])
        wait()
        self.win.show_selection_props()

    def clip(self, cid):
        return edit.find(self.win.container(), cid)[1]

    @property
    def rows(self):
        return self.win.layout_control

    def ext(self, cid):
        g = self.clip(edit.layer_parent(self.win.container(), cid))
        c = next(k for tr in render.group_content(g, W, H, 0, FPS)["tracks"] for k in tr["clips"] if k["id"] == cid)
        return [round(v, 1) for v in canvasgeo.Box(c, W, H, 0).extents()]

    def test_a_rectangle_round_words_becomes_their_box(self):
        back, tx = self.plain(lambda p: shape(p, 600, 200), lambda p: words(p, "one"))
        before = self.ext_of_level(tx), self.ext_of_level(back)
        self.pick(tx, back)
        g = self.win.layout_control.add([back, tx])                 # (the right-click menu's: a group is made of them)
        self.assertTrue(project.is_group(g))
        self.assertEqual(self.clip(back)["layout"]["absolute"], True)
        for was, now in zip(before, (self.ext(tx), self.ext(back))):
            for a, b in zip(was, now):
                self.assertAlmostEqual(a, b, delta=0.2)                  # (nothing moves as it is added)
        left = self.ext(back)
        self.win.apply("x", lambda lvl: edit.set_param(lvl, tx, "text", "content", "one and more"))
        self.assertGreater(self.ext(back)[1], left[1] + 50)
        self.assertAlmostEqual(self.ext(back)[1] - self.ext(tx)[1], left[1] - before[0][1], delta=0.2)
        self.win.do_undo()
        self.win.do_undo()
        self.assertEqual([c["id"] for tr in self.win.container()["tracks"] for c in tr["clips"]], [back, tx])

    def ext_of_level(self, cid):
        return [round(v, 1) for v in canvasgeo.Box(self.clip(cid), W, H, 0).extents()]

    def three(self):
        ids = self.plain(*[lambda p, w=w: shape(p, w, 50, x=w / 200) for w in (100, 80, 60)])
        self.win.make_group(ids)
        gid = edit.layer_parent(self.win.container(), ids[0])
        self.pick(gid)
        return gid, ids

    def test_the_fields_are_those_of_the_form_that_is_shown(self):
        """The inspector keeps the forms it made and puts one back for a clip like the one before. The fields of a layout stayed those of
        the group's form, which was gone by then: the next click crashed (2026-12-24)."""
        gid, ids = self.three()
        self.win.inspector.widgets["layout_button"].click()
        self.win.timeline.select(None)
        one, two = self.beside(20, 30)

        def click(cid):
            self.win.timeline.select(self.clip(cid))
            loop = QEventLoop()                      # (a real one: what is deleted later is deleted)
            QTimer.singleShot(60, loop.quit)
            loop.exec()
            here = self.win.inspector.body
            fields = [f for f in (self.rows.own, self.rows.layer, *self.rows.room.values(), *self.rows.slide.values()) if f is not None]
            for f in fields:
                self.assertTrue(shiboken6.isValid(f) and here.isAncestorOf(f), "of the form that is shown")
            return self.rows.own is not None, self.rows.layer is not None

        for cid, want in ((one, (False, False)), (gid, (True, False)), (one, (False, False)), (two, (False, False)), (ids[0], (False, True)),
                          (one, (False, False)), (ids[1], (False, True)), (gid, (True, False)), (ids[0], (False, True)), (two, (False, False))):
            self.assertEqual(click(cid), want)
        click(gid)
        self.rows.own.changed.emit("gap", 25.0)
        self.assertEqual(self.clip(gid)["compound"]["auto_layout"]["gap"], 25.0)

    def beside(self, *widths):
        """More rectangles, in no layout, on tracks of their own. Their ids."""
        ids = []
        for w in widths:
            other = project.new(W, H, fps=FPS)
            c = shape(other, w, 30)

            def put(lvl, c=c):
                edit.add_track(lvl, "video")["clips"].append(c)
            self.win.apply("x", put)
            ids.append(c["id"])
        return ids

    def test_the_section_of_a_group(self):
        gid, ids = self.three()
        self.assertIsNone(self.rows.own)
        self.win.inspector.widgets["layout_button"].click()
        wait()
        self.win.show_selection_props()
        f = self.rows.own.fields
        self.assertEqual((f["dir"].currentData(), f["gap"].value(), f["size:0"].currentData(), f["w"].isEnabled()), ("row", 10.0, "hug", False))
        lefts = lambda: [self.ext(cid)[0] for cid in reversed(ids)]
        a = lefts()
        self.assertEqual([round(v - a[0]) for v in a], [0, 70, 160])
        f["gap"].edited.emit(30.0)
        self.assertEqual([round(v - a[0]) for v in lefts()], [0, 90, 200])
        self.rows.own.changed.emit("dir", "column")
        self.assertEqual([round(v - a[0]) for v in lefts()], [0, 0, 0])
        at = self.ext(ids[0])
        self.rows.own.changed.emit("align:1", "center")                  # (the frame stays where it is)
        self.assertEqual(self.ext(ids[0]), at)
        self.rows.own.changed.emit("size:0", "fixed")
        self.assertEqual(self.clip(gid)["compound"]["auto_layout"]["w"], 100.0)
        self.assertEqual(self.ext(ids[0]), at)
        self.pick(gid)
        self.assertTrue(self.rows.own.fields["w"].isEnabled())
        there = [self.ext(cid) for cid in ids]
        self.win.inspector.widgets["layout_button"].click()
        self.assertNotIn("auto_layout", self.clip(gid)["compound"])
        self.assertEqual([self.ext(cid) for cid in ids], there)
        self.assertFalse(any("layout" in self.clip(cid) for cid in ids))

    def test_a_layer_in_it(self):
        gid, ids = self.three()
        self.rows.add([gid])
        self.pick(ids[1])
        self.assertIsNotNone(self.rows.layer)
        self.assertFalse(self.rows.room)                                   # (a shape: its size is its own numbers)
        was = self.ext(ids[1]), self.ext(ids[0])
        self.rows.layer.changed.emit("absolute", True)
        self.assertEqual(self.ext(ids[1]), was[0])                          # (it stays, the next one closes up)
        self.assertEqual(round(was[1][0] - self.ext(ids[0])[0]), 90)
        self.rows.layer.changed.emit("absolute", False)
        self.assertEqual((self.ext(ids[1]), self.ext(ids[0])), was)

    def drag(self, cid, dx, dy, to=None):
        """Drag layer cid on the canvas from its middle by dx, dy canvas px (to: onto that layer's middle)."""
        pv = self.win.preview
        self.pick(cid)
        self.assertEqual(pv.selected_id, cid)
        mid = lambda i: (lambda r: QPointF((r[0] + r[1]) / 2, (r[2] + r[3]) / 2))(self.ext(i))
        a = mid(cid)
        b = mid(to) if to else a + QPointF(dx, dy)
        r = pv._rect()
        at = lambda q: QPointF(r.x() + q.x() / W * r.width(), r.y() + q.y() / H * r.height())
        send = lambda kind, q, held: QApplication.sendEvent(pv, QMouseEvent(kind, at(q), pv.mapToGlobal(at(q)), Qt.LeftButton, held, Qt.NoModifier))
        send(QEvent.MouseButtonPress, a, Qt.LeftButton)
        for k in (0.3, 0.7, 1.0):
            send(QEvent.MouseMove, a + (b - a) * k, Qt.LeftButton)
        held = self.boxes_of(cid)
        send(QEvent.MouseButtonRelease, b, Qt.NoButton)
        wait()
        return held

    def boxes_of(self, cid):
        return next(b for b in self.win.preview.visible_boxes() if b.clip["id"] == cid)

    def test_dragged_onto_another_it_goes_there(self):
        gid, ids = self.three()
        self.rows.add([gid])
        order = lambda: sorted(ids, key=lambda cid: self.ext(cid)[0])
        first, second, third = order()
        x = self.ext(first)[0]
        held = self.drag(first, 0, 0, to=third)
        self.assertGreater(held.cx, self.ext(third)[0] - 40)                      # (it went along with the pointer)
        self.assertEqual(order(), [second, third, first])
        self.assertEqual(self.ext(second)[0], x)
        self.assertFalse(any(self.clip(cid)["transform"].get("lay_x") for cid in ids))
        self.win.do_undo()
        self.assertEqual(order(), [first, second, third])

    def test_dragged_off_it_goes_back(self):
        gid, ids = self.three()
        self.rows.add([gid])
        was, n = [self.ext(cid) for cid in ids], len(self.win.history.undo_stack)
        self.drag(ids[0], 0, 300)
        self.assertEqual([self.ext(cid) for cid in ids], was)
        self.assertEqual(len(self.win.history.undo_stack), n)
        self.assertFalse(self.win.sync.holds.values)

    def test_dragged_together_with_a_layer_outside(self):
        """Let go, the one the layout places is drawn in its place again, not where it was dragged to."""
        ids = self.plain(*[lambda p, w=w: shape(p, w, 50, x=w / 200) for w in (100, 80, 60)], lambda p: shape(p, 90, 50, x=-0.4, y=-0.5))
        free = ids.pop()
        self.win.make_group(ids)
        gid = edit.layer_parent(self.win.container(), ids[0])
        self.pick(gid)
        self.rows.add([gid])
        was, other = self.ext(ids[1]), self.ext_of_level(free)
        pv = self.win.preview
        self.pick(ids[1], free)
        r = pv._rect()
        at = lambda q: QPointF(r.x() + q.x() / W * r.width(), r.y() + q.y() / H * r.height())
        send = lambda kind, q, held: QApplication.sendEvent(pv, QMouseEvent(kind, at(q), pv.mapToGlobal(at(q)), Qt.LeftButton, held, Qt.NoModifier))
        a = QPointF((was[0] + was[1]) / 2, (was[2] + was[3]) / 2)
        send(QEvent.MouseButtonPress, a, Qt.LeftButton)
        for dx in (60, 140, 200):
            send(QEvent.MouseMove, a + QPointF(dx, 0), Qt.LeftButton)
        self.assertAlmostEqual(self.boxes_of(ids[1]).cx, a.x() + 200, delta=1.5)            # (it goes along while it is dragged)
        send(QEvent.MouseButtonRelease, a + QPointF(200, 0), Qt.NoButton)
        wait()
        self.assertFalse(self.win.sync.holds.values)
        self.assertFalse(self.win.snapshot(shared=True).get("laying"))
        self.assertEqual(self.ext(ids[1]), was)
        self.assertAlmostEqual(self.boxes_of(ids[1]).cx, a.x(), delta=0.1)
        self.assertAlmostEqual(self.ext_of_level(free)[0], other[0] + 200, delta=1.5)       # (the one outside stays where it was put)
        n = len(self.win.history.undo_stack)
        self.win.do_undo()                                                                  # (one step)
        self.assertEqual((self.ext_of_level(free), len(self.win.history.undo_stack)), (other, n - 1))

    def test_turned_into_something_else_it_is_taken_away(self):
        """畫布：自己的大小, 轉回複合片段, a group put back from the Library: each says so, and its layers can be moved again."""
        said = "自動排版已移除，圖層留在原來的位置（可以復原）"
        bar = self.win.statusBar()

        def moves(cid):
            self.win.enter_compound(cid)
            k = [c["id"] for tr in self.win.container()["tracks"] for c in tr["clips"]][0]
            self.pick(k)
            self.assertIn(("transform", "x"), self.win.inspector.widgets)
            self.assertNotIn(("transform", "lay_x"), self.win.inspector.widgets)
        gid, ids = self.three()
        self.rows.add([gid])
        self.win.apply("x", lambda lvl: edit.set_param(lvl, ids[1], "transform", "lay_x", 0.1))
        kid = self.clip(gid)["compound_id"]
        with tempfile.TemporaryDirectory() as d:
            path = userlib.save_compound(d, os.path.join(d, "compounds"), "g", self.win.proj, kid)
            bar.clearMessage()
            self.win.place_library_compound(path, "", 0)
            self.assertEqual(bar.currentMessage(), said)
            self.assertTrue(layoutrun.on(self.clip(gid)["compound"]))
            self.win.do_undo()
            bar.clearMessage()
            self.win.on_canvas([gid], True)
            self.assertEqual(bar.currentMessage(), said)
            self.assertFalse(layoutrun.on(self.clip(gid)["compound"]))
            n = len(self.win.history.undo_stack)
            self.win.do_undo()                                   # (one step)
            self.assertEqual(len(self.win.history.undo_stack), n - 1)
            self.assertTrue(layoutrun.on(self.clip(gid)["compound"]) and project.is_group(self.clip(gid)))
            self.win.do_redo()
            moves(gid)

        self.three()
        ids = [c["id"] for tr in self.win.container()["tracks"] for c in tr["clips"]]
        c = self.win.apply_root("x", lambda root: edit.make_compound(root, self.win.container(root), ids, component=True))
        self.pick(c["id"])
        self.rows.add([c["id"]])
        bar.clearMessage()
        self.win.component_kind(c["compound_id"], False)
        self.assertEqual(bar.currentMessage(), said)
        self.assertFalse(layoutrun.on(self.clip(c["id"])["compound"]))
        moves(c["id"])

        ids = self.plain(lambda p: shape(p, 80, 50), lambda p: shape(p, 60, 50))      # (none that is laid out: nothing to say)
        self.win.make_group(ids)
        bar.clearMessage()
        self.win.on_canvas([edit.layer_parent(self.win.container(), ids[0])], True)
        self.assertNotEqual(bar.currentMessage(), said)

    SAME = "自動排版已移除，圖層留在原來的位置（可以復原）"
    AT_THE_PLAYHEAD = "自動排版已移除，圖層留在播放頭這一格的位置（可以復原）"
    AS_IT_BEGINS = "自動排版已移除，圖層留在剛出現時的位置（可以復原）"
    MOVED = "自動排版已移除，圖層的位置有改變（可以復原）"

    def nested(self, inner=True, outer=True, **own):
        """Layers of 100 and 80 px in a group, a third of 48 px beside it in another: (the inner group, the three). inner, outer: laid out."""
        ids = self.plain(lambda p: shape(p, 100, 100, x=-0.4, y=0.3), lambda p: shape(p, 80, 80, x=-0.2, y=0.4), lambda p: shape(p, 48, 120))
        if inner:
            gid = self.rows.add(ids[:2])["id"]
        else:
            self.win.make_group(ids[:2])
            gid = edit.layer_parent(self.win.container(), ids[0])
        if own:
            self.win.apply("x", lambda lvl: edit.find(lvl, gid)[1]["transform"].update(own))
        if outer:
            self.rows.add([gid, ids[2]])
        else:
            self.win.make_group([gid, ids[2]])
        self.pick(gid)
        return gid, ids

    def come_late(self, cid, start):
        """Layer cid begins `start` seconds later, and ends when it did."""
        def fn(lvl):
            c = edit.find(lvl, cid)[1]
            c["start_us"] += int(start * S)
            c["duration_us"] -= int(start * S)
        self.win.apply("x", fn)

    def where(self, t=None):
        """{layer id: its corners on the canvas} at the playhead (or t us), whatever it is in."""
        got = layoutrun.spots(self.win.proj, self.win.container(), self.win.playhead_us() if t is None else t)
        return {path[-1]: [round(v, 1) for q in quad for v in q] for path, quad in got.items()}

    def near(self, a, b, delta=0.2):
        self.assertEqual(set(a), set(b))
        for k in a:
            for x, y in zip(a[k], b[k]):
                self.assertAlmostEqual(x, y, delta=delta, msg=f"{k}: {a[k]} {b[k]}")

    def test_a_group_in_a_layout_given_a_canvas_of_its_own(self):
        """It takes the room it took, not a whole canvas's: nothing moves, and nothing does when it is a group again."""
        bar = self.win.statusBar()
        for inner in (True, False):
            for own in ({}, {"scale": 1.5, "rotation": 30.0}, {"pivot_x": 0.2, "pivot_y": -0.1, "scale": 0.7}):
                with self.subTest((inner, own)):
                    gid, ids = self.nested(inner, **own)
                    was, n = self.where(), len(self.win.history.undo_stack)
                    self.assertEqual(set(was), set(ids))
                    bar.clearMessage()
                    self.win.on_canvas([gid], True)
                    self.assertEqual((self.clip(gid)["type"], self.clip(gid)["compound"]["width"]), ("compound", W))
                    self.near(self.where(), was)
                    self.assertEqual(bar.currentMessage() == self.SAME, inner)
                    self.assertEqual(len(self.win.history.undo_stack), n + 1)
                    self.win.apply("x", lambda lvl: edit.set_param(lvl, ids[2], "transform", "lay_x", 0.0))       # (as it is after another edit)
                    self.near(self.where(), was)
                    self.win.on_canvas([gid], False)
                    self.assertTrue(project.is_group(self.clip(gid)))
                    self.near(self.where(), was)

    def test_what_is_said_is_what_happened(self):
        bar = self.win.statusBar()

        for outer in (True, False):                                 # (one comes later: the others would have made room for it)
            gid, ids = self.nested(outer=outer)
            self.come_late(ids[1], 0.5)
            was = self.where()
            bar.clearMessage()
            self.win.on_canvas([gid], True)
            self.near(self.where(), was)
            self.assertEqual(bar.currentMessage(), self.AT_THE_PLAYHEAD)
        gid, ids = self.nested()                                    # (its 相對位置 is an expression's: it cannot make up for the canvas's middle)
        self.win.apply("x", lambda lvl: edit.find(lvl, gid)[1].update(expr={"transform.lay_x": "0"}))
        was = self.where()
        bar.clearMessage()
        self.win.on_canvas([gid], True)
        same = all(abs(a - b) < 0.5 for k in was for a, b in zip(was[k], self.where()[k]))
        self.assertEqual((same, bar.currentMessage()), (False, self.MOVED))

    def test_what_is_said_of_one_from_the_library(self):
        bar = self.win.statusBar()
        for start, said in ((0.0, self.SAME), (0.5, self.AS_IT_BEGINS)):
            gid, ids = self.nested(outer=False)
            self.come_late(ids[1], start)
            with tempfile.TemporaryDirectory() as d:
                path = userlib.save_compound(d, os.path.join(d, "compounds"), "g", self.win.proj, self.clip(gid)["compound_id"])
                bar.clearMessage()
                self.win.place_library_compound(path, "", 0)
            self.assertEqual(bar.currentMessage(), said)

    def test_opened_where_the_words_are_another_size(self):
        """Stored on a computer with another font: laid out by the words as they are here."""
        self.open("one")
        want = self.boxes()[self.back].w
        p = json.loads(project.dumps(self.win.proj))
        for comp in p["compounds"].values():
            for c in (c for t in comp["tracks"] for c in t["clips"] if c["id"] == self.back):
                c["asset"]["w"] = 33.0
        self.win.dirty = False
        self.win.set_project(project.link(p))
        wait()
        self.assertAlmostEqual(self.boxes()[self.back].w, want, delta=0.1)

    def test_the_slide(self):
        gid, _ids = self.three()
        self.rows.add([gid])
        self.pick(gid)
        s = lambda: self.clip(gid)["compound"]["auto_layout"]
        f = self.rows.slide
        self.assertEqual((f["slide_us"].value(), f["early"].currentData()), (0.3, True))
        f["slide_us"].edited.emit(0.5)
        f["early"].activated.emit(1)
        keys = [[0.0, 0.0, 0.0, 0.0, 0.0, 0.0], [1.0, 1.0, 0.0, 0.0, 0.0, 0.0]]
        n = len(self.win.history.undo_stack)
        f["slide_curve"].changed.emit(keys)
        f["slide_curve"].changed.emit([keys[0], [0.5, 0.9, 0.0, 0.0, 0.0, 0.0], keys[1]])
        self.assertEqual(len(self.win.history.undo_stack), n + 1)                # (a drag of it: one step)
        self.assertEqual((s()["slide_us"], s()["early"], len(s()["slide_curve"])), (500_000, False, 3))
        path = os.path.join(tempfile.mkdtemp(), "a.kiasecut.json")
        project.save(self.win.proj, path)
        self.assertEqual(edit.find(project.load(path), gid)[1]["compound"]["auto_layout"], s())
        self.win.timeline.set_selection({gid}, gid)
        self.win.do_copy()
        self.win.do_paste()
        copies = [c for t in self.win.container()["tracks"] for c in t["clips"] if project.is_group(c)]
        self.assertEqual([c["compound"]["auto_layout"] for c in copies], [s(), s()])

    def test_its_position_is_shown_from_its_place(self):
        gid, ids = self.three()
        w = self.win.inspector.widgets
        self.pick(ids[1])
        self.assertIn(("transform", "x"), self.win.inspector.widgets)
        self.rows.add([gid])
        self.pick(ids[1])
        w = self.win.inspector.widgets
        self.assertNotIn(("transform", "x"), w)
        self.assertEqual(w[("transform", "lay_x")].value(), 0.0)
        was, other = self.ext(ids[1]), self.ext(ids[0])
        w[("transform", "lay_x")].edited.emit(0.1)
        wait(0.5)
        self.win.settle()
        self.assertEqual((self.ext(ids[1])[0], self.ext(ids[0])), (was[0] + 96, other))
        self.rows.layer.changed.emit("absolute", True)
        self.pick(ids[1])
        self.assertEqual(self.ext(ids[1])[0], was[0] + 96)
        self.assertNotIn(("transform", "lay_x"), self.win.inspector.widgets)
        self.assertIn(("transform", "x"), self.win.inspector.widgets)

    def test_how_big_words_count(self):
        tx, sh = self.plain(lambda p: words(p, "one"), lambda p: shape(p, 100, 50))
        self.win.apply("x", lambda lvl: edit.set_param(lvl, tx, "transform", "scale", 2.0))
        big = self.ext_of_level(tx)
        self.rows.add([tx, sh])
        self.assertAlmostEqual(self.ext(tx)[1] - self.ext(tx)[0], big[1] - big[0], delta=0.2)
        self.assertAlmostEqual(self.ext(tx)[0], self.ext(sh)[1] + 10, delta=0.2)       # (as big as it was seen, it counts)
        self.pick(tx)
        self.assertAlmostEqual(self.rows.room["w"].value(), big[1] - big[0], delta=0.2)
        self.rows.room["w"].edited.emit((big[1] - big[0]) / 2)
        self.assertAlmostEqual(self.clip(tx)["transform"]["scale"], 1.0, delta=0.001)
        self.assertAlmostEqual(self.ext(tx)[0], self.ext(sh)[1] + 10, delta=0.2)

    def test_a_component(self):
        back, tx = self.plain(lambda p: shape(p, 600, 200, x=0.25, y=0.1), lambda p: words(p, "one"))
        self.win.apply("x", lambda lvl: edit.set_param(lvl, tx, "transform", "x", 0.25))
        self.win.apply("x", lambda lvl: edit.set_param(lvl, tx, "transform", "y", 0.1))
        seen = self.ext_of_level(back)
        c = self.win.apply_root("x", lambda root: edit.make_compound(root, self.win.container(root), [back, tx], component=True))
        self.pick(c["id"])
        self.win.inspector.widgets["layout_button"].click()
        wait()
        c = self.clip(c["id"])
        self.assertEqual((c["compound"]["width"], c["compound"]["height"]), (600, 200))
        for a, b in zip(seen, canvasgeo.Box(c, W, H, 0).extents()):
            self.assertAlmostEqual(a, b, delta=0.5)                          # (its canvas is its box now, and nothing moved)

    def test_one_made_in_kiasedesign(self):
        gid, ids = self.three()
        self.win.apply("x", lambda lvl: edit.find(lvl, gid)[1]["compound"].update(
            auto_layout={"dir": "row", "gap": 10.0, "x": 300.0, "y": 400.0, "w": 260.0, "h": 50.0}))
        was = [self.ext(cid) for cid in ids]
        self.win.apply("x", lambda lvl: None)
        self.assertEqual([self.ext(cid) for cid in ids], was)               # (as it came, until it is changed here)
        self.pick(gid)
        self.rows.own.changed.emit("gap", 20.0)
        self.assertEqual([self.ext(cid)[0] for cid in reversed(ids)], [300.0, 380.0, 480.0])


if __name__ == "__main__":
    unittest.main()
