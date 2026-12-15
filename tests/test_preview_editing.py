"""On the preview: an effect's 範圍 mask dragged like the clip's own (編輯遮罩 in the 效果 tab),
and a text clip's words typed in by double-clicking it."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, nodegraph  # noqa: E402
from kiasecut.ui.effects_panel import EffectsPanel  # noqa: E402
from kiasecut.ui.preview import Preview  # noqa: E402
from test_edit import S, clip, proj  # noqa: E402

APP = QApplication.instance() or QApplication([])
NONE = Qt.KeyboardModifier.NoModifier


def preview(p, selected, t=S // 2):
    pv = Preview()
    pv.resize(960, 540)                              # the 1920 x 1080 canvas at half size
    pv.set_scene(p, t, selected)
    return pv


class DragWhileViewMoves(unittest.TestCase):
    """The left button holds a clip and drags it; the wheel zooms (or the middle button moves) the view meanwhile: the clip stays
    with the pointer - it is not thrown off by the new view."""

    def setUp(self):
        from PySide6.QtCore import QEvent, QPointF
        self.QPointF, self.QEvent = QPointF, QEvent
        self.pv = preview(proj(), "c1")
        self.pv.show()
        APP.processEvents()

    def send(self, kind, pos, button, buttons):
        from PySide6.QtGui import QMouseEvent
        pos = self.QPointF(pos)
        APP.sendEvent(self.pv, QMouseEvent(kind, pos, self.QPointF(self.pv.mapToGlobal(pos.toPoint())), button, buttons, NONE))
        APP.processEvents()

    def wheel(self, pos, delta):
        import time
        from PySide6.QtGui import QWheelEvent
        pos = self.QPointF(pos)
        APP.sendEvent(self.pv, QWheelEvent(pos, self.QPointF(self.pv.mapToGlobal(pos.toPoint())), QPoint(0, 0), QPoint(0, delta),
                                           Qt.LeftButton, NONE, Qt.NoScrollPhase, False))
        end = time.monotonic() + 0.6                                   # (the zoom glides)
        while time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.01)

    def held_x(self):
        return self.pv.live[1]["x"]

    def start_drag(self):
        E, L = self.QEvent, Qt.LeftButton
        a = self.QPointF(480, 270)
        self.send(E.MouseButtonPress, a, L, L)
        self.send(E.MouseMove, a + self.QPointF(30, 10), Qt.NoButton, L)
        p = a + self.QPointF(60, 20)
        self.send(E.MouseMove, p, Qt.NoButton, L)
        return p

    def test_zooming_meanwhile_keeps_the_clip_with_the_pointer(self):
        E, L = self.QEvent, Qt.LeftButton
        p = self.start_drag()
        x0 = self.held_x()
        self.wheel(p, 120)
        self.wheel(p, 120)
        self.assertAlmostEqual(self.held_x(), x0, places=4)                         # (zooming under the pointer moves nothing)
        self.assertGreater(self.pv.zoom, 1.4)
        self.send(E.MouseMove, p + self.QPointF(40, 0), Qt.NoButton, L)
        k = 40 / (self.pv.zoom * 960 / 1920 * 960)                                   # (40 screen px at this zoom, in the unit of x)
        self.assertAlmostEqual(self.held_x() - x0, k, delta=0.003)
        self.send(E.MouseButtonRelease, p + self.QPointF(40, 0), L, Qt.NoButton)

    def test_the_middle_button_moving_the_view_meanwhile_keeps_the_clip_where_it_is(self):
        E, L, Mi = self.QEvent, Qt.LeftButton, Qt.MiddleButton
        p = self.start_drag()
        x0, y0 = self.held_x(), self.pv.live[1]["y"]
        self.send(E.MouseButtonPress, p, Mi, L | Mi)
        for k in range(1, 4):
            self.send(E.MouseMove, p + self.QPointF(25 * k, 12 * k), Qt.NoButton, L | Mi)
        self.assertNotEqual(self.pv.pan, self.QPointF(0, 0))
        self.assertAlmostEqual(self.held_x(), x0, places=4)
        self.assertAlmostEqual(self.pv.live[1]["y"], y0, places=4)
        self.send(E.MouseButtonRelease, p + self.QPointF(75, 36), Mi, L)
        self.assertIsNotNone(self.pv.drag)                                           # (the left button still holds it)
        self.send(E.MouseMove, p + self.QPointF(95, 36), Qt.NoButton, L)
        self.assertAlmostEqual(self.held_x() - x0, 20 / (960 * self.pv.zoom * 0.5), delta=0.003)
        self.send(E.MouseButtonRelease, p + self.QPointF(95, 36), L, Qt.NoButton)
        self.assertIsNone(self.pv.drag)


class EffectMaskTests(unittest.TestCase):
    def setUp(self):
        self.p = proj()
        self.e = edit.add_effect(self.p, "c1", "builtin:blur")
        edit.set_effect_mask(self.p, "c1", self.e["id"], "rectangle")

    def drag(self, pv, a, b):
        got = []
        pv.paramsCommitted.connect(lambda *args: got.append(args))
        QTest.mousePress(pv, Qt.LeftButton, NONE, a)
        QTest.mouseMove(pv, (a + b) / 2)
        QTest.mouseMove(pv, b)
        QTest.mouseRelease(pv, Qt.LeftButton, NONE, b)
        return got

    def test_drag_moves_the_effects_mask(self):
        pv = preview(self.p, "c1")
        pv.set_mask_mode(True, "fxmask:" + self.e["id"])
        got = self.drag(pv, QPoint(480, 270), QPoint(580, 270))
        self.assertEqual(len(got), 1)
        cid, group, vals = got[0]
        self.assertEqual((cid, group), ("c1", "fxmask:" + self.e["id"]))
        self.assertGreater(vals["cx"], 0.1)
        edit.set_param(self.p, cid, group, "cx", vals["cx"], 0)          # and it is a valid edit
        self.assertEqual(self.e["mask"]["cx"], vals["cx"])

    def test_clip_without_that_mask_is_left_alone(self):
        pv = preview(self.p, "c1")
        pv.set_mask_mode(True, "mask")                                  # c1 has no mask of its own
        self.assertFalse(pv.masking(pv.selected_box()))
        self.assertEqual(self.drag(pv, QPoint(480, 270), QPoint(580, 270)), [])
        self.assertEqual(edit.find(self.p, "c1")[1]["transform"]["x"], 0.0)

    def test_panel_toggle(self):
        panel = EffectsPanel()
        c1 = edit.find(self.p, "c1")[1]
        changes = []
        panel.maskEditChanged.connect(lambda: changes.append(panel.mask_edit))
        panel.show_clips([c1], 0, 30)
        btn = panel.widgets[("mask_edit", self.e["id"])]
        btn.click()
        self.assertEqual(panel.mask_edit, self.e["id"])
        edit.set_effect_mask(self.p, "c1", self.e["id"], None)          # the range removed
        panel.show_clips([c1], 0, 30)
        self.assertIsNone(panel.mask_edit)
        self.assertEqual(changes[-1], None)
        panel._kind_chosen(self.e["id"], "circle")                      # picking a shape switches it on
        self.assertEqual(panel.mask_edit, self.e["id"])


class SpacingSnapTests(unittest.TestCase):
    def test_centred_between_neighbours(self):
        pv = Preview()
        others = [(100, 300, 400, 600), (900, 1100, 400, 600)]
        dx, dy, guides = pv._snap((495, 695, 400, 600), 0, 0, others, 7)
        self.assertEqual(dx, 5)                                         # 200 px on each side
        self.assertEqual([g[0] for g in guides if g[0] == "gap"], ["gap", "gap"])

    def test_as_far_as_two_other_clips(self):
        pv = Preview()
        others = [(100, 300, 400, 600), (400, 600, 400, 600)]           # 100 px apart
        dx, _, guides = pv._snap((703, 903, 400, 600), 0, 0, others, 7)
        self.assertEqual(dx, -3)
        self.assertIn("gap", [g[0] for g in guides])
        _, dy, _ = pv._snap((400, 600, 704, 904), 0, 0, [(400, 600, 100, 300), (400, 600, 400, 600)], 7)
        self.assertEqual(dy, -4)                                        # the same up and down

    def test_not_side_by_side(self):
        pv = Preview()
        others = [(100, 300, 0, 100), (400, 600, 0, 100)]               # far above it
        dx, _, _ = pv._snap((703, 903, 400, 600), 0, 0, others, 7)
        self.assertEqual(dx, 0)


class MultiSelectTests(unittest.TestCase):
    def setUp(self):
        self.p = proj()
        c1 = edit.find(self.p, "c1")[1]
        c1["transform"].update(scale=0.2, x=-0.5)                       # on screen around (240, 270)
        c4 = clip("c4", 0, 2 * S)
        c4["transform"].update(scale=0.2, x=0.5)                        # around (720, 270)
        self.p["tracks"][1]["clips"].append(c4)
        self.pv = preview(self.p, "c1")
        self.picked = []
        self.pv.selectionPicked.connect(lambda ids, primary: self.picked.append((ids, primary)))

    def drag(self, a, b, mods=NONE):
        QTest.mousePress(self.pv, Qt.LeftButton, mods, a)
        QTest.mouseMove(self.pv, (a + b) / 2)
        QTest.mouseMove(self.pv, b)
        QTest.mouseRelease(self.pv, Qt.LeftButton, mods, b)

    def test_shift_click_adds_and_removes(self):
        QTest.mouseClick(self.pv, Qt.LeftButton, Qt.ShiftModifier, QPoint(720, 270))
        self.assertEqual(self.picked[-1], ({"c1", "c4"}, "c4"))
        QTest.mouseClick(self.pv, Qt.LeftButton, Qt.ControlModifier, QPoint(240, 270))
        self.assertEqual(self.picked[-1], ({"c4"}, "c4"))

    def test_selected_clips_move_together(self):
        self.pv.set_scene(self.p, S // 2, "c1", {"c1", "c4"})
        got = []
        self.pv.movesCommitted.connect(got.append)
        self.drag(QPoint(240, 270), QPoint(290, 300))
        self.assertEqual(len(got), 1)
        moves = got[0]
        self.assertEqual(set(moves), {"c1", "c4"})
        self.assertAlmostEqual(moves["c1"]["x"] + 0.5, moves["c4"]["x"] - 0.5, 5)
        self.assertAlmostEqual(moves["c1"]["y"], moves["c4"]["y"], 5)
        self.assertGreater(moves["c1"]["x"], -0.5)

    def test_box_selects_what_it_touches(self):
        self.drag(QPoint(480, 30), QPoint(700, 300))
        self.assertEqual(self.picked[-1], ({"c4"}, "c4"))
        self.drag(QPoint(480, 30), QPoint(100, 300), Qt.ShiftModifier)     # added
        self.assertEqual(self.picked[-1][0], {"c1", "c4"})

    def test_click_on_nothing_selects_nothing(self):
        QTest.mouseClick(self.pv, Qt.LeftButton, NONE, QPoint(480, 30))
        self.assertEqual(self.picked[-1], (set(), None))


class GapHandleTests(unittest.TestCase):
    def setUp(self):
        self.p = proj()
        edit.find(self.p, "c1")[1]["transform"].update(scale=0.1, x=-0.6)      # 192 px wide
        for cid, x in (("c4", 0.0), ("c5", 0.4)):                              # gaps 384 and 192 px
            c = clip(cid, 0, 2 * S)
            c["transform"].update(scale=0.1, x=x)
            self.p["tracks"][1]["clips"].append(c)
        self.pv = preview(self.p, "c1")
        self.pv.set_scene(self.p, S // 2, "c1", {"c1", "c4", "c5"})

    def gaps(self):
        return self.pv._gaps(self.pv._live_boxes(), self.pv._k())

    def drag_bar(self, bar, by):
        got = []
        self.pv.movesCommitted.connect(got.append)
        mid = (bar[0] + bar[1]) / 2
        a = QPoint(round(mid.x() / 2), round(mid.y() / 2))                     # canvas -> widget (half size)
        QTest.mousePress(self.pv, Qt.LeftButton, NONE, a)
        QTest.mouseMove(self.pv, a + by / 2)
        QTest.mouseMove(self.pv, a + by)
        QTest.mouseRelease(self.pv, Qt.LeftButton, NONE, a + by)
        return got[0]

    def test_a_bar_in_each_gap(self):
        gaps = self.gaps()
        self.assertEqual([(g[0], round(g[4])) for g in gaps], [("x", 384), ("x", 192)])
        self.assertEqual(self.pv._gap_at(gaps[0][2][0][0], self.pv._k())[:2], ("x", 0))

    def test_dragging_a_bar_evens_the_gaps(self):
        moves = self.drag_bar(self.gaps()[1][2][0], QPoint(24, 0))            # the second gap, +48 canvas px
        self.assertEqual(set(moves["c1"]), {"x"})                              # only along the row
        self.assertAlmostEqual(moves["c1"]["x"], -0.6, 5)                      # the first stays
        # 240 px apart: c1 ends at 480, so c4 spans 720..912 and c5 1152..1344
        self.assertAlmostEqual(moves["c4"]["x"], (816 - 960) / 960, 4)
        self.assertAlmostEqual(moves["c5"]["x"], (1248 - 960) / 960, 4)

    def test_overlapping_clips_have_no_bars(self):
        for cid, x in (("c1", -0.05), ("c5", 0.05)):                           # all on top of each other
            edit.find(self.p, cid)[1]["transform"]["x"] = x
        self.pv.set_scene(self.p, S // 2, "c1", {"c1", "c4", "c5"})
        self.assertEqual(self.gaps(), [])

    def test_grid(self):
        # 2 x 2: c1 c4 on top, c5 c6 below (192 x 108 each, 192 px between columns, 108 between rows)
        for cid, x, y in (("c1", -0.2, 0.2), ("c4", 0.2, 0.2), ("c5", -0.2, -0.2), ("c6", 0.2, -0.2)):
            if cid == "c6":
                c = clip("c6", 0, 2 * S)
                c["transform"]["scale"] = 0.1
                self.p["tracks"][1]["clips"].append(c)
            edit.find(self.p, cid)[1]["transform"].update(x=x, y=y)
        self.pv.set_scene(self.p, S // 2, "c1", {"c1", "c4", "c5", "c6"})
        gaps = self.gaps()
        self.assertEqual([(g[0], round(g[4]), len(g[2])) for g in gaps], [("x", 192, 1), ("y", 108, 2)])
        moves = self.drag_bar(gaps[1][2][1], QPoint(0, 20))                    # a row bar, +40 canvas px
        self.assertEqual({cid: set(v) for cid, v in moves.items()}, {c: {"y"} for c in ("c1", "c4", "c5", "c6")})
        self.assertAlmostEqual(moves["c1"]["y"], 0.2, 5)                       # the top row stays
        self.assertAlmostEqual(moves["c6"]["y"], moves["c5"]["y"], 5)
        self.assertAlmostEqual(moves["c5"]["y"], -0.2 - 40 / 540, 4)          # 148 px below it


class TextNodeOnPreviewTests(unittest.TestCase):
    """A text node of a node effect is edited on the canvas as a text clip is: a frame of what its words take up, its
    sides setting the 文字框, a double click to type the words."""

    def setUp(self):
        from kiasecut import fx
        self.p = proj()
        self.e = edit.add_effect(self.p, "c1", fx.GRAPH)
        self.nid = edit.add_graph_node(self.p, "c1", self.e["id"], {"type": "source", "kind": "text"}, 0, 0)
        self.group = f"fxsrc:{self.e['id']}:{self.nid}"
        self.pv = preview(self.p, "c1")
        self.pv.set_mask_mode(True, self.group)
        self.pv.resize(960, 540)
        self.pv.show()
        self.addCleanup(self.pv.close)

    def geo(self):
        from kiasecut.ui.preview import MaskGeo
        box = self.pv.selected_box()
        return MaskGeo(box, self.pv.mask_of(box.clip))

    def drag(self, a, b):
        got = []
        self.pv.paramsCommitted.connect(lambda *args: got.append(args))
        QTest.mousePress(self.pv, Qt.LeftButton, NONE, a)
        QTest.mouseMove(self.pv, (a + b) / 2)
        QTest.mouseMove(self.pv, b)
        QTest.mouseRelease(self.pv, Qt.LeftButton, NONE, b)
        return got

    def test_frame_is_what_the_words_take_up_with_the_clip_boxs_handles(self):
        from kiasecut.ui.preview import text_frame, text_node
        g = self.geo()
        w, h = text_frame(text_node(self.pv.selected_box().clip, self.group, 0)[3], 1080)
        self.assertAlmostEqual(2 * g.hw, w, delta=1)
        self.assertAlmostEqual(2 * g.hh, h, delta=1)
        self.assertTrue(g.is_picture())
        names = [n for n, _ in g.handles(1.0)]
        self.assertEqual(names.count("w") + names.count("h") + names.count("wh"), 8)
        self.assertNotIn("feather", names)

    def test_a_side_sets_the_box_and_a_corner_with_no_box_sets_the_size(self):
        g = self.geo()
        centre = g.centre()
        edge = next(pt for n, pt in g.handles(1.0) if n == "w")
        px = lambda pt: QPoint(round(pt.x() / 2), round(pt.y() / 2))               # (the canvas at half size)
        corner = next(pt for n, pt in g.handles(1.0) if n == "wh")
        got = self.drag(px(corner), px(corner + (corner - centre)))
        group, vals = got[-1][1], got[-1][2]
        self.assertEqual(group, "multi")
        (fx_group, change), = vals.items()
        self.assertEqual(fx_group, "fx:" + self.e["id"])
        self.assertEqual(list(change), [f"{self.nid}.size"])                      # (no 文字框: the words get bigger)
        self.assertGreater(change[f"{self.nid}.size"], 7.95 * 1.5)
        edit.set_param(self.p, "c1", fx_group, f"{self.nid}.box_w", 600.0, 0)     # a box now
        self.pv.set_scene(self.p, S // 2, "c1")
        self.pv.set_mask_mode(True, self.group)
        g = self.geo()
        self.assertAlmostEqual(2 * g.hw, 600.0, delta=1)                          # (the frame is the box)
        edge = next(pt for n, pt in g.handles(1.0) if n == "w")
        got = self.drag(px(edge), px(edge + (edge - g.centre()) * 0.5))
        (fx_group, change), = got[-1][2].items()
        self.assertEqual(list(change), [f"{self.nid}.box_w"])                     # (an edge: its own side only)
        self.assertGreater(change[f"{self.nid}.box_w"], 600.0)

    def test_dragging_inside_moves_it_and_double_click_types_the_words(self):
        got = self.drag(QPoint(480, 270), QPoint(580, 270))
        self.assertEqual(got[-1][1], self.group)
        self.assertGreater(got[-1][2]["cx"], 0.1)
        typed = []
        self.pv.sourceTextEdited.connect(lambda *a: typed.append(a))
        QTest.mouseDClick(self.pv, Qt.LeftButton, NONE, QPoint(480, 270))
        tb = self.pv.text_box
        self.assertIsNotNone(tb)
        tb.setPlainText("新的字")
        QTest.keyClick(tb, Qt.Key_Return, Qt.ControlModifier)
        self.assertIsNone(self.pv.text_box)
        self.assertEqual(typed, [("c1", self.e["id"], self.nid, "新的字")])
        edit.set_effect_text(self.p, "c1", self.e["id"], self.nid, "新的字")

    def test_the_typing_box_is_aligned_as_the_node_is(self):
        edit.set_param(self.p, "c1", "fx:" + self.e["id"], f"{self.nid}.align", nodegraph.text_value("align", "right"), 0)
        self.pv.set_scene(self.p, S // 2, "c1")
        self.pv.set_mask_mode(True, self.group)
        QTest.mouseDClick(self.pv, Qt.LeftButton, NONE, QPoint(480, 270))
        tb = self.pv.text_box
        self.addCleanup(tb.finished.emit)
        self.assertEqual(tb.document().defaultTextOption().alignment(), Qt.AlignRight)


class TextOnPreviewTests(unittest.TestCase):
    def setUp(self):
        self.p = proj()
        self.t = edit.add_text(self.p, 0, "hello")
        self.pv = preview(self.p, self.t["id"])
        self.pv.show()
        self.got = []
        self.pv.textEdited.connect(lambda cid, words: self.got.append((cid, words)))
        QTest.mouseDClick(self.pv, Qt.LeftButton, NONE, QPoint(480, 270))   # the text is centred

    def finish_typing(self):
        if self.pv.text_box is not None:
            self.pv.text_box.finished.emit()                     # (an open box left behind takes a later one's focus)

    def typing(self, align):
        """The typing box of the text set to `align`, with a long and a short line."""
        self.finish_typing()
        c = edit.find(self.p, self.t["id"])[1]
        c["text"].update(content="mmmmmmmm\nii", align=align)
        c["solid"] = {"on": True}                                # (a 立體 text keeps its box to be seen: the others type in the picture)
        self.pv.set_scene(self.p, 0, c["id"])
        self.pv.edit_text(self.pv.selected_box())
        self.addCleanup(self.finish_typing)
        QApplication.processEvents()
        return self.pv.text_box

    def line_ends(self, tb, n):
        """(start, end) x of line n as the box draws it."""
        cur = QTextCursor(tb.document().findBlockByNumber(n))
        a = tb.cursorRect(cur).x()
        cur.movePosition(QTextCursor.EndOfBlock)
        return a, tb.cursorRect(cur).x()

    def test_the_typing_box_is_aligned_as_the_text_is(self):
        for align in ("left", "center", "right", "justify"):
            tb = self.typing(align)
            long, short = self.line_ends(tb, 0), self.line_ends(tb, 1)
            self.assertGreater(long[1] - long[0], short[1] - short[0] + 20)
            if align in ("left", "justify"):                          # (Qt spreads wrapped lines only)
                self.assertAlmostEqual(short[0], long[0], delta=1, msg=align)
            elif align == "right":
                self.assertAlmostEqual(short[1], long[1], delta=1, msg=align)
            else:
                self.assertAlmostEqual(sum(short), sum(long), delta=3, msg=align)

    def test_the_typing_box_grows_away_from_the_aligned_side(self):
        sr = None
        for align in ("left", "center", "right"):
            tb = self.typing(align)
            sr = self.pv._screen_rect(self.pv.selected_box())
            g = tb.geometry()
            if align == "left":
                self.assertAlmostEqual(g.x(), max(sr.left() - 12, 4), delta=1)
            elif align == "right":
                self.assertAlmostEqual(g.x() + g.width(), min(sr.right() + 12, self.pv.width() - 4), delta=1)
            else:
                self.assertAlmostEqual(g.x() + g.width() / 2, sr.center().x(), delta=1)

    def test_double_click_opens_a_box_with_the_words(self):
        tb = self.pv.text_box
        self.assertIsNotNone(tb)
        self.assertEqual(tb.toPlainText(), "hello")
        tb.setPlainText("你好\n世界")
        QTest.keyClick(tb, Qt.Key_Return, Qt.ControlModifier)
        self.assertIsNone(self.pv.text_box)
        self.assertEqual(self.got, [(self.t["id"], "你好\n世界")])

    def test_esc_finishes_keeping_the_words(self):
        tb = self.pv.text_box
        tb.setPlainText("kept")
        QTest.keyClick(tb, Qt.Key_Escape)
        self.assertIsNone(self.pv.text_box)
        self.assertEqual(self.got[-1], (self.t["id"], "kept"))

    def test_a_click_elsewhere_finishes(self):
        tb = self.pv.text_box
        tb.setPlainText("bye")
        QTest.mouseClick(tb.viewport(), Qt.LeftButton, NONE, QPoint(5, 5))      # inside: still typing
        self.assertIs(self.pv.text_box, tb)
        QTest.mouseClick(self.pv, Qt.LeftButton, NONE, QPoint(5, 5))           # the preview never takes the focus
        self.assertIsNone(self.pv.text_box)
        self.assertEqual(self.got, [(self.t["id"], "bye")])

    def test_a_click_on_another_part_finishes(self):
        from PySide6.QtWidgets import QPushButton
        other = QPushButton("x")
        other.setFocusPolicy(Qt.NoFocus)                                         # (as the timeline's tools)
        other.show()
        self.addCleanup(other.close)
        self.pv.text_box.setPlainText("done")
        QTest.mouseClick(other, Qt.LeftButton)
        self.assertIsNone(self.pv.text_box)
        self.assertEqual(self.got, [(self.t["id"], "done")])

    def test_double_click_elsewhere_does_nothing(self):
        self.pv.close_text_box()
        self.pv.set_scene(self.p, S // 2, "c1")
        QTest.mouseDClick(self.pv, Qt.LeftButton, NONE, QPoint(150, 400))  # on the picture c1, no text there
        # (not at its corner: a double click on a 圓角 handle there asks for the radius in a dialog)
        self.assertIsNone(self.pv.text_box)


if __name__ == "__main__":
    unittest.main()
