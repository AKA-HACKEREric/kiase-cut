"""KiaseDesign, as the user asked after trying it (2026-12-13): no light / dark switch; the tabs look as KiaseCut's and the
ones open come back next time; 預覽 shows the picture alone and edits nothing; the layer list open to begin with; the node
editor's window only up for a layer with a node effect; a drag ends on whole px (Ctrl: free, and the fields show the
fractions)."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton, QTabBar  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import canvasgeo, edit, fx, project  # noqa: E402
from kiasedesign import __main__ as entry  # noqa: E402
from kiasedesign import document, kdesign, prefs, shots  # noqa: E402
from kiasedesign.props import TrimSpin  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402


def mouse(pv, kind, pos, mods=Qt.NoModifier):
    pos = QPointF(pos)
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
    e = QMouseEvent(t, pos, pv.mapToGlobal(pos), Qt.NoButton if kind == "move" else Qt.LeftButton,
                    Qt.NoButton if kind == "release" else Qt.LeftButton, mods)
    QApplication.sendEvent(pv, e)


def drag(pv, a, b, mods=Qt.NoModifier, steps=5):
    mouse(pv, "press", a)
    for i in range(1, steps + 1):
        mouse(pv, "move", a + (b - a) * (i / steps), mods)
    mouse(pv, "release", b, mods)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="kdesign-fixes-", dir=os.environ.get("TMPDIR") or None)
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def window(self, *args, win=None):
        w = win or DesignWindow(*args)
        w.warn = lambda text, detail="": None
        w.resize(1400, 900)
        w.show()
        shots.settle(5)
        self.addCleanup(lambda: (w.shutdown(), w.close(), w.deleteLater(), shots.settle()))
        return w


class WindowTests(Base):
    def test_no_theme_switch_and_kiasecut_tabs(self):
        w = self.window(*document.demo())
        self.assertFalse(hasattr(w.topbar, "theme_btn"))
        bar = w.topbar.tabs
        self.assertEqual(bar.objectName(), "timelines")
        self.assertFalse(bar.tabsClosable())
        close = bar.tabButton(0, QTabBar.RightSide)
        self.assertIsInstance(close, QPushButton)
        w.new_document()
        n = len(w.docs)
        bar.tabButton(1, QTabBar.RightSide).click()
        shots.settle()
        self.assertEqual(len(w.docs), n - 1)

    def test_the_layer_list_is_open_to_begin_with_and_has_no_make_component_button(self):
        w = self.window(*document.demo())
        self.assertEqual(w.rail_page, "layers")
        self.assertTrue(w.side.isVisible())
        lp = w.layers_page.panel
        for _ in range(2):
            lp.set_layers(w.session.level(), set(), None)          # (KiaseCut's list shows 轉為元件 for a static compound)
            w.refresh()
            shots.settle()
            self.assertFalse(lp.to_component.isVisible())

    def test_preview_shows_the_picture_alone_and_edits_nothing(self):
        w = self.window(*document.demo())
        s = w.session
        rect = next(c for c in project.walk_clips(s.level()["tracks"]) if project.clip_name(c) == "Rectangle")
        s.select({rect["id"]}, rect["id"])
        w.topbar.preview_btn.click()
        shots.settle()
        self.assertTrue(w.previewing)
        self.assertEqual(s.selected_ids, set())
        self.assertFalse(w.preview.show_guides)
        for card in (w.rail, w.side, w.tools, w.design, w.context):
            self.assertFalse(card.isVisible())
        before = project.dumps(s.root)
        pv = w.preview
        c = pv.rect().center()
        drag(pv, QPointF(c), QPointF(c) + QPointF(80, 40))
        shots.settle()
        self.assertEqual(s.selected_ids, set())
        self.assertEqual(project.dumps(s.root), before)
        undo = next(a for a in w.doc_actions if a.shortcut().matches(Qt.CTRL | Qt.Key_Z))
        self.assertFalse(undo.isEnabled())
        w.set_previewing(False)
        shots.settle()
        self.assertTrue(w.preview.show_guides and w.rail.isVisible() and w.design.isVisible() and w.side.isVisible())
        self.assertTrue(undo.isEnabled())

    def test_the_node_editor_window_only_with_a_node_effect(self):
        w = self.window(*document.demo())
        s = w.session
        self.assertEqual(w._node_windows(), [], "no window at all: a hidden one still took the mouse")
        star = next(c for c in project.walk_clips(s.level()["tracks"]) if project.clip_name(c) == "Star")
        s.select({star["id"]}, star["id"])
        shots.settle()
        self.assertTrue(any(x.isVisible() for x in w._node_windows()))
        s.select(())
        shots.settle()
        self.assertEqual(w._node_windows(), [])

    def test_open_tabs_come_back(self):
        w = self.window()
        w.new_document()
        w.add_shape("shape.rect", QRectF(10, 10, 50, 50))
        a = os.path.join(self.dir, "a.kdesign").replace("\\", "/")
        b = os.path.join(self.dir, "b.kdesign").replace("\\", "/")
        w.save_as(path=a)
        w.new_document()
        w.save_as(path=b)
        w.switch(0)
        w.close()                                               # (the user closing it: the tabs are kept)
        shots.settle()
        self.assertEqual(prefs.open_tabs(), ([a, b], 0))
        again = self.window(win=entry.start(["kiasedesign"]))
        self.assertEqual([d.path for d in again.docs], [a, b])
        self.assertEqual(again.current, 0)
        self.assertFalse(again.at_home)
        prefs.set_open_tabs([], -1)


class WholePxTests(Base):
    def test_a_drag_ends_on_whole_px_and_ctrl_is_free(self):
        w = self.window(*document.demo())
        s, pv = w.session, w.preview
        lvl = s.level()
        rect = next(c for c in project.walk_clips(lvl["tracks"]) if project.clip_name(c) == "Rectangle")
        s.select({rect["id"]}, rect["id"])
        shots.settle()
        k = w.canvas.scale()
        box = lambda: canvasgeo.Box(edit.find(s.level(), rect["id"])[1], lvl["width"], lvl["height"], 0)
        b = box()
        o = w.canvas.to_widget(*s.origin())
        ox, oy = o.x(), o.y()
        mid = QPointF(ox + b.cx * k, oy + b.cy * k)
        drag(pv, mid, mid + QPointF(33.37, 21.61))
        shots.settle()
        b = box()
        l, t = b.cx - b.w / 2, b.cy - b.h / 2
        self.assertAlmostEqual(l, round(l), delta=0.01)         # (x / y are kept to 5 decimals of half the canvas)
        self.assertAlmostEqual(t, round(t), delta=0.01)
        self.assertNotIn(".", w.design.fields["X"].text())
        mid = QPointF(ox + b.cx * k, oy + b.cy * k)
        drag(pv, mid, mid + QPointF(13.37, 0), Qt.ControlModifier)
        shots.settle()
        b = box()
        l = b.cx - b.w / 2
        self.assertGreater(abs(l - round(l)), 0.05)
        self.assertIn(".", w.design.fields["X"].text())

    def test_fields_write_decimals_only_where_there_are_some(self):
        sp = TrimSpin()
        sp.setDecimals(2)
        sp.set_limits(-1000, 1000)
        self.assertEqual(sp.textFromValue(138.0), "138")
        self.assertEqual(sp.textFromValue(138.5), "138.5")
        self.assertEqual(sp.textFromValue(138.25), "138.25")


class CanvasFirstTests(Base):
    """A pick or an edit is on the canvas before the panels are filled in (DesignWindow.canvas_first)."""

    def test_the_canvas_is_painted_before_the_panels_refresh(self):
        from kiasecut.ui import preview as pvmod
        order = []
        real_paint, real_refresh = pvmod.Preview.paintEvent, DesignWindow.refresh
        pvmod.Preview.paintEvent = lambda pv, e: (order.append("canvas"), real_paint(pv, e))[1]     # (before the window is made)
        DesignWindow.refresh = lambda win: (order.append("panels"), real_refresh(win))[1]
        self.addCleanup(lambda: (setattr(pvmod.Preview, "paintEvent", real_paint), setattr(DesignWindow, "refresh", real_refresh)))
        w = self.window(*document.demo())
        s = w.session
        c = s.level()["tracks"][-1]["clips"][0]
        shots.settle(5)
        del order[:]
        s.select({c["id"]}, c["id"])
        self.assertEqual(order[:2], ["canvas", "panels"])
        self.assertEqual(w.preview.selected_ids, {c["id"]})                   # (what was painted: the pick)
        del order[:]
        s.apply("移動", lambda lvl: edit.set_param(lvl, c["id"], "transform", "x", 0.3))
        self.assertEqual(order[:2], ["canvas", "panels"])
        self.assertFalse(w.canvas.source.timer.isActive())                    # (its picture was drawn for that paint, not later)

class LayerRowTests(Base):
    def test_folding_a_group_keeps_the_rows_icons(self):
        from kiasedesign.window import AB
        w = self.window(*document.demo())
        lst = w.layers.list

        def plain():                                            # (rows as LayerRow writes them: ● · ▾, not KiaseDesign's icons)
            rows = [lst.itemWidget(lst.item(i)) for i in range(lst.count())]
            return [r for r in rows if r is not None and (not getattr(r, "fixed", False) or r.eye.text() or r.lock.text())]
        self.assertEqual(plain(), [])
        for _ in range(2):                                      # (folded, opened again)
            w.layers.toggle_group(AB + w.session.kid)
            shots.settle(3)
            self.assertGreater(lst.count(), 0)
            self.assertEqual(plain(), [])

class OtherArtboardTests(Base):
    def test_no_artboard_is_drawn_for_a_size_the_view_is_leaving(self):
        w = self.window(*document.demo())
        w.new_artboard((400, 300))
        shots.settle(5)
        cv = w.canvas
        other = next(k for k in w.session.boards() if k != w.session.kid)
        cv.settle.stop()
        cv.worker.stop()
        n = cv.pictures.drawn
        cv.pictures.pics.pop(other, None)
        cv.todo = [other]
        cv.settle.start()                                       # (the view moved again: the wheel between two pictures)
        cv._draw_next()
        self.assertEqual((cv.pictures.drawn, cv.todo), (n, []))
        cv.settle.stop()
        cv.queue()                                              # (once it rests: all of them)
        self.assertEqual(cv.todo, [other])
        cv._draw_next()
        self.assertEqual(cv.pictures.drawn, n + 1)

class BackgroundTests(Base):
    """The other artboards' pictures drawn on a thread of their own (canvas.BACKGROUND, the program's way)."""

    def setUp(self):
        super().setUp()
        from kiasedesign import canvas
        self.canvas = canvas
        canvas.BACKGROUND = True
        self.addCleanup(lambda: (setattr(canvas, "BACKGROUND", False), canvas.stop_painter()))

    def wait(self, cv, limit=20.0):
        import time
        end = time.monotonic() + limit
        while (cv.painting() or cv.settle.isActive() or cv.worker.isActive() or cv.source.timer.isActive()
               or cv.source.settle.isActive()) and time.monotonic() < end:
            QApplication.processEvents()
        self.assertFalse(cv.painting(), "the thread's pictures came")

    def two(self):
        w = self.window(*document.demo())
        first = w.session.kid
        w.new_artboard((400, 300))
        w.add_shape("shape.star", QRectF(40, 40, 200, 160))
        w.add_text((60, 220))
        shots.settle(5)
        self.assertNotEqual(w.session.kid, first)               # (the new artboard is open: the demo's is the other one)
        return w, first

    def test_the_threads_picture_is_the_one_drawn_here(self):
        import numpy as np
        from kiasecut import render
        w, other = self.two()
        cv = w.canvas
        pv = w.preview
        for k in (1.0, 1.6, 0.5):
            pv.zoom_to(pv.zoom * k, QPointF(pv.width() / 2, pv.height() / 2))
            self.wait(cv)
            got = cv.pictures.pics.get(other)
            self.assertIsNotNone(got, k)
            plan = cv.pictures.plan(other)
            self.assertEqual(got["key"], cv.pictures.key(other, plan), "for the size shown now")
            mine = render.image_to_array(got["img"]).astype(int)
            del cv.pictures.pics[other]
            here = render.image_to_array(cv.pictures.picture(other)).astype(int)     # (drawn here, as a test's is)
            self.assertEqual(mine.shape, here.shape)
            self.assertLessEqual(int(np.abs(mine - here).max()), 1, k)
            self.assertGreater(int(mine[..., 3].sum()), 0)

    def test_a_level_changed_is_drawn_again_from_what_it_is_now(self):
        w, other = self.two()
        cv = w.canvas
        self.wait(cv)
        before = cv.pictures.pics[other]["key"]
        lvl = w.session.root["compounds"][other]
        c = next(c for t in lvl["tracks"] for c in t["clips"] if c.get("asset"))
        w.session.root_edit("顏色", lambda root: edit.set_param(root["compounds"][other], c["id"], "asset", "color", "#00ff00") or True)
        shots.settle(3)
        cv.queue()
        self.wait(cv)
        after = cv.pictures.pics[other]["key"]
        self.assertNotEqual(after[0], before[0])                # (its picture is of the level as it is now)
        self.assertEqual(after, cv.pictures.key(other, cv.pictures.plan(other)))

    def test_what_was_asked_for_a_size_left_is_not_drawn(self):
        w, other = self.two()
        cv = w.canvas
        self.wait(cv)
        cv.pictures.pics.pop(other)
        drawn = []
        real = self.canvas.draw_level
        self.canvas.draw_level = lambda *a: drawn.append(1) or real(*a)
        self.addCleanup(setattr, self.canvas, "draw_level", real)
        with canvas_lock():                                     # (the thread kept waiting: it has not begun)
            cv.queue()
            self.assertTrue(cv.painting())
            cv._view_moved()                                    # (the wheel turned again)
            self.assertFalse(cv.painting())
            cv.settle.stop()                                    # (and goes on turning: not at rest yet)
        self.canvas.painter().pool.submit(lambda: None).result()    # (the thread has gone through what it was asked)
        self.assertEqual(drawn, [])
        cv.queue()                                              # (at rest: asked again, drawn)
        self.wait(cv)
        self.assertTrue(drawn)
        self.assertIn(other, cv.pictures.pics)


def canvas_lock():
    from kiasecut import gpu
    return gpu.ui_lock


if __name__ == "__main__":
    unittest.main()
