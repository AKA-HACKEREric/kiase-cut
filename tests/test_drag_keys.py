"""Shift, Ctrl and Alt in a drag: what they do is worked out from where the drag began. A key pressed (or let go) half way gives what it
gives held all along (or never) - in the picture, the numbers and the edit - and it counts at once, not at the mouse's next move."""
import copy
import itertools
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from kiasecut import edit, project  # noqa: E402
from kiasecut.ui import dragkeys  # noqa: E402
from tests import test_layoutrun_window as laid  # noqa: E402
from tests.test_layoutrun import shape  # noqa: E402
from test_group_handles import mouse_at as mouse  # noqa: E402

NO, SHIFT, CTRL, ALT = Qt.NoModifier, Qt.ShiftModifier, Qt.ControlModifier, Qt.AltModifier
PLAIN = {"scale": 1.0, "scale_y": 1.0}


class CanvasTests(unittest.TestCase):
    setUpClass, tearDownClass = (classmethod(getattr(laid.WindowTests, n).__func__) for n in ("setUpClass", "tearDownClass"))
    plain, pick, clip = laid.SectionTests.plain, laid.SectionTests.pick, laid.SectionTests.clip

    def scene(self, group=False, **tf):
        ids = self.plain(lambda p: shape(p, 300, 200, x=-0.2, y=0.1), lambda p: shape(p, 100, 100, x=0.6, y=0.6))
        cid = ids[0]
        if group:
            self.win.make_group(ids)
            cid = edit.layer_parent(self.win.container(), cid)
        self.win.apply("x", lambda lvl: edit.find(lvl, cid)[1]["transform"].update(tf))
        self.pick(cid)
        return cid

    def shown(self, cid):
        """(clip cid as it is seen now, the copies drawn, the numbers in the panel)"""
        c = next(k for t in project.all_tracks(self.win.preview_view()["tracks"]) for k in t["clips"] if k["id"] == cid)
        numbers = {k: s.value() for k, s in self.win.inspector.widgets.items()
                   if k in (("transform", "x"), ("transform", "y"), ("transform", "scale"), ("transform", "scale_y"), ("transform", "rotation"))}
        return copy.deepcopy({k: c.get(k) for k in ("transform", "asset")}), copy.deepcopy(self.win.sync.holds.dups), numbers

    def drag(self, cid, at, by, keys):
        """Dragged from at by by, keys(i) held at each of its moves -> what is seen before it is let go, and the clips after."""
        pv = self.win.preview
        a = at(pv.selected_box())
        mouse(pv, "press", a)
        self.assertIsNotNone(pv.drag)
        for i in range(1, 7):
            mouse(pv, "move", a + QPointF(*by) * (i / 6), keys(i))
        seen = self.shown(cid)
        mouse(pv, "release", a + QPointF(*by), keys(6))
        left = [{k: copy.deepcopy(c.get(k)) for k in ("transform", "asset")} for t in project.all_tracks(self.win.container()["tracks"])
                for c in t["clips"]]
        self.assertFalse(self.win.sync.holds, "something is still held")
        self.win.do_undo()
        self.pick(cid)
        return seen, left

    def handles(self):
        return dict(self.HANDLES, turn=lambda b: b.rot_handle(self.win.preview._k()))

    HANDLES = {"move": lambda b: QPointF(b.cx + 20, b.cy + 10),
               "corner": lambda b: next(pt for sx, sy, pt in b.handles() if (sx, sy) == (1, 1)),
               "edge": lambda b: next(pt for sx, sy, pt in b.handles() if (sx, sy) == (1, 0))}

    def test_every_drag_with_every_key(self):
        kinds = (("a shape", False, PLAIN), ("an uneven shape", False, {"scale": 1.0, "scale_y": 0.5, "scale_link": False, "rotation": 20.0}),
                 ("a linked uneven shape", False, {"scale": 1.0, "scale_y": 0.5}), ("a group", True, {"scale": 0.8, "scale_y": 0.8}))
        for name, group, tf in kinds:
            cid = self.scene(group, **tf)
            for (what, at), key in itertools.product(self.handles().items(), (SHIFT, CTRL, ALT, SHIFT | ALT)):
                with self.subTest(what=what, of=name, key=str(key)):
                    all_along = self.drag(cid, at, (120, 47), lambda i: key)
                    self.assertEqual(self.drag(cid, at, (120, 47), lambda i: key if i > 3 else NO), all_along)
                    never = self.drag(cid, at, (120, 47), lambda i: NO)
                    self.assertEqual(self.drag(cid, at, (120, 47), lambda i: key if i in (2, 3, 4) else NO), never)

    def test_shift_keeps_a_move_to_one_direction(self):
        cid = self.scene(**PLAIN)
        x, y = (self.clip(cid)["transform"][k] for k in "xy")
        for by, still, moved in (((130, 40), "y", "x"), ((40, -130), "x", "y")):
            seen, _left = self.drag(cid, self.HANDLES["move"], by, lambda i: SHIFT if i > 4 else NO)
            tf = seen[0]["transform"]
            self.assertEqual(tf[still], {"x": x, "y": y}[still])                  # (just where it was before, not where Shift was pressed)
            self.assertNotAlmostEqual(tf[moved], {"x": x, "y": y}[moved], places=2)

    def test_linked_scales_keep_their_ratio_through_nothing(self):
        """The number of 縮放 dragged to 0 and back: the other one still keeps its ratio to it."""
        cid = self.scene(scale=1.0, scale_y=0.5)
        for v in (0.5, 0.0, 0.8):
            self.win.on_live_edit([cid], "transform", "scale", v)
        tf = self.shown(cid)[0]["transform"]
        self.assertAlmostEqual(tf["scale_y"], 0.4)
        self.win.cancel_live("panel")


    def test_recording_goes_on_through_a_key(self):
        """While playing: Alt touched in the middle of a drag does not lose what was recorded before it."""
        from kiasecut import curves
        cid, win = self.scene(**PLAIN), self.win
        win.apply("x", lambda lvl: edit.find(lvl, cid)[1]["transform"].update(x={"keys": [[0, 0.0, 0, 0, 0, 0], [2_000_000, 0.0, 0, 0, 0, 0]]}))
        self.pick(cid)
        got = []
        for alt in ((), (8, 9)):
            pv, at = win.preview, [0]
            with mock.patch.object(type(win), "clip_time", lambda _s, _c: at[0]), mock.patch.object(type(win), "held_down", lambda _s: True):
                win.playing = True
                try:
                    a = self.HANDLES["move"](pv.selected_box())
                    mouse(pv, "press", a)
                    for i in range(1, 17):
                        at[0] = i * 40_000
                        mouse(pv, "move", a + QPointF(6 * i, 0), CTRL | ALT if i in alt else CTRL)
                    win.sync.finish()
                finally:
                    win.playing = False
            keys = self.clip(cid)["transform"]["x"]
            got.append([round(curves.value(keys, i * 40_000), 3) for i in range(1, 17)])
            mouse(pv, "release", a, CTRL)
            win.cancel_live("preview")
            win.do_undo()
            self.pick(cid)
        self.assertGreater(got[0][7], got[0][1])
        for a, b in zip(*got):
            self.assertAlmostEqual(a, b, delta=0.01)

    def test_a_mask_on_a_turned_clip_goes_across_the_screen(self):
        from kiasecut import canvasgeo
        cid = self.scene(rotation=30.0, **PLAIN)
        self.win.apply("x", lambda lvl: edit.set_mask(lvl, cid, "circle"))
        self.pick(cid)
        self.win.mask_panel.set_mask_edit(True)
        self.addCleanup(self.win.mask_panel.set_mask_edit, False)
        pv = self.win.preview

        def middle():
            g = canvasgeo.MaskGeo(pv.mask_box(pv.selected_box()), pv.mask_of(self.clip(cid)))
            return g.cxf.map(QPointF(g.cx * g.dw / 2, -g.cy * g.dh / 2))
        a = middle()
        mouse(pv, "press", a)
        mouse(pv, "move", a + QPointF(30, 10))
        mouse(pv, "move", a + QPointF(60, 20), SHIFT)
        mouse(pv, "release", a + QPointF(60, 20), SHIFT)
        b = middle()
        self.assertAlmostEqual(b.x() - a.x(), 60, delta=0.5)
        self.assertAlmostEqual(b.y() - a.y(), 0, delta=0.5)


class AtOnceTests(unittest.TestCase):
    def test_a_number_box_and_after_a_drop(self):
        from PySide6.QtCore import QMimeData
        from PySide6.QtGui import QDragEnterEvent
        from PySide6.QtWidgets import QSpinBox
        from kiasecut.ui import spindrag
        app = QApplication.instance()
        dragkeys.install()
        spindrag.install()
        box = QSpinBox(maximum=100)
        self.addCleanup(box.deleteLater)
        box.setAcceptDrops(True)                                 # (a window has it in any case)
        box.show()
        le = box.lineEdit()

        def send(kind, y, buttons):
            p = QPointF(5, y)
            app.sendEvent(le, QMouseEvent(kind, p, le.mapToGlobal(p), Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton, buttons, NO))
        send(QEvent.MouseButtonPress, 8, Qt.LeftButton)
        send(QEvent.MouseMove, 0, Qt.LeftButton)
        send(QEvent.MouseMove, -32, Qt.LeftButton)
        plain = box.value()
        app.sendEvent(le, QKeyEvent(QEvent.KeyPress, Qt.Key_Control, NO))
        self.assertGreater(box.value(), plain)                   # (tens of steps, at once)
        app.sendEvent(le, QKeyEvent(QEvent.KeyRelease, Qt.Key_Control, CTRL))
        self.assertEqual(box.value(), plain)
        app.sendEvent(box, QDragEnterEvent(QPoint(1, 1), Qt.CopyAction, QMimeData(), Qt.LeftButton, NO))       # (Qt's own drag begins: no release comes)
        self.assertIsNone(dragkeys._last)
        send(QEvent.MouseButtonRelease, -32, Qt.NoButton)

    def test_a_key_counts_without_a_move(self):
        got = []

        class Pad(QWidget):
            def mouseMoveEvent(self, e):
                got.append((e.position().x(), e.buttons(), e.modifiers()))
        pad = Pad()
        pad.setMouseTracking(True)
        dragkeys.install()
        app = QApplication.instance()

        def move(x, buttons):
            app.sendEvent(pad, QMouseEvent(QEvent.MouseMove, QPointF(x, 5), QPointF(x, 5), Qt.NoButton, buttons, NO))

        def key(kind, k=Qt.Key_Shift, mods=NO):
            for _ in range(2):                                   # (the window has it first, then the widget with the focus)
                app.sendEvent(pad, QKeyEvent(kind, k, mods))
        move(3, Qt.LeftButton)
        key(QEvent.KeyPress)
        key(QEvent.KeyPress, Qt.Key_Alt)
        key(QEvent.KeyRelease)
        key(QEvent.KeyPress, Qt.Key_A)
        self.assertEqual(got, [(3, Qt.LeftButton, m) for m in (NO, SHIFT, SHIFT | ALT, ALT)])
        move(4, Qt.NoButton)                                     # let go: nothing is dragged
        key(QEvent.KeyPress)
        self.assertEqual(len(got), 5)


if __name__ == "__main__":
    unittest.main()
