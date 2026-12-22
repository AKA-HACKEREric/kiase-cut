"""The 關鍵幀 panel: the key sheet (rows, diamonds, buttons) and the curve editor behind its button."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut.ui import keysheet  # noqa: E402
from kiasecut.ui.keysheet import KeySheet, NAME_W, ROW_H, RULER_H  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000


def clip():
    return {"id": "c1", "type": "image", "start_us": 0, "duration_us": 4 * S,
            "transform": {"x": {"keys": [[0, 0.0, 0, 0, 0, 0], [S, 10.0, 0, 0, 0, 0], [3 * S, 40.0, 0, 0, 0, 0]]},
                          "y": 5.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}


def at(w, x, y):
    return QPoint(int(x), int(y))


class SheetTests(unittest.TestCase):
    def setUp(self):
        self.ks = KeySheet()
        self.ks.resize(900, 500)
        self.sh = self.ks.sheet
        self.got, self.seeks, self.adds = [], [], []
        self.ks.keysChanged.connect(lambda cid, ch, final: self.got.append((cid, ch, final)))
        self.ks.seekRequested.connect(self.seeks.append)
        self.ks.addAtPlayhead.connect(lambda cid, p: self.adds.append((cid, p)))
        self.ks.set_clip(clip(), S // 2, 30.0)

    def row_pos(self, label_key, i=None):
        ri = next(n for n, r in enumerate(self.sh.rows) if r["k"] == label_key)
        kp = self.sh.key_pos(ri, i) if i is not None else None
        n = next(n for n, it in enumerate(self.sh.items) if it == ("row", ri))
        return ri, n, kp

    def wheel(self, delta, mods=Qt.NoModifier, x=NAME_W + 200):
        from PySide6.QtGui import QWheelEvent
        at_ = QPointF(x, RULER_H + 10)
        vp = self.sh.viewport()
        ev = QWheelEvent(at_, vp.mapToGlobal(at_.toPoint()), QPoint(0, 0), QPoint(0, delta), Qt.NoButton, mods, Qt.NoScrollPhase, False)
        QApplication.sendEvent(vp, ev)

    def settle(self, seconds=1.0):
        from PySide6.QtCore import QEventLoop, QTimer
        loop = QEventLoop()
        QTimer.singleShot(int(seconds * 1000), loop.quit)
        loop.exec()

    def test_the_wheel_zoom_and_scroll_follow_the_inertia_setting(self):
        from kiasecut.ui import inertia
        saved = dict(inertia.state)
        self.addCleanup(inertia.state.update, saved)
        self.ks.show()
        for amount in (0, 100):
            inertia.state.update(separate=False, all=amount)
            self.sh.fit()
            span = self.sh.t1 - self.sh.t0
            self.wheel(120, Qt.ControlModifier)                                     # (zoom in a notch)
            if amount:
                self.assertAlmostEqual(self.sh.t1 - self.sh.t0, span, delta=span * 0.01)     # (glides: not there at once)
                self.settle()
            self.assertAlmostEqual(self.sh.t1 - self.sh.t0, span * 0.8, delta=span * 0.002)
            t0 = self.sh.t0
            self.wheel(-120, Qt.ShiftModifier)                                      # (later in time a tenth of the view)
            if amount:
                self.settle()
            self.assertAlmostEqual(self.sh.t0 - t0, span * 0.8 / 10, delta=span * 0.002)

    def test_the_view_goes_on_after_a_middle_drag(self):
        from kiasecut.ui import inertia
        saved = dict(inertia.state)
        self.addCleanup(inertia.state.update, saved)
        inertia.state.update(separate=False, all=100)
        self.ks.show()
        self.sh.fit()
        vp = self.sh.viewport()
        y = RULER_H + 40
        QTest.mousePress(vp, Qt.MiddleButton, Qt.NoModifier, QPoint(NAME_W + 400, y))
        for i in range(1, 8):
            QTest.mouseMove(vp, QPoint(NAME_W + 400 - 30 * i, y))
            QTest.qWait(10)
        QTest.mouseRelease(vp, Qt.MiddleButton, Qt.NoModifier, QPoint(NAME_W + 190, y))
        left = self.sh.t0
        self.settle(0.6)
        self.assertGreater(self.sh.t0, left)                                         # (it kept going the way it was dragged)

    def test_dragging_a_key_past_the_edge_goes_on_and_the_view_follows(self):
        from kiasecut.ui import wrapdrag
        self.ks.show()
        self.sh.fit()
        self.sh._zoom_by(3, NAME_W)                                              # (zoomed in: the last key is off to the right)
        ri, n, kp = self.row_pos("x", 1)
        vp = self.sh.viewport()
        t1 = self.sh.t1
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, at(vp, kp.x(), kp.y()))
        for x in range(int(kp.x()) + 40, vp.width() + 400, 40):                   # (on past the right edge)
            QTest.mouseMove(vp, QPoint(x, int(kp.y())))
        self.assertTrue(wrapdrag.hider().hidden)                                  # (the pointer hides while dragging)
        key_t = self.sh.rows[ri]["keys"][1][0]
        self.assertGreater(key_t, t1)                                             # (the key went past what was shown)
        self.assertGreater(self.sh.t1, t1)                                        # (and the view went with it)
        self.assertLessEqual(self.sh.x(key_t), NAME_W + self.sh.area_w() + 1)
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, QPoint(vp.width() + 360, int(kp.y())))
        self.assertFalse(wrapdrag.hider().hidden)
        self.assertTrue(self.got[-1][2])                                         # (one final edit on release)

    def test_scrubbing_the_ruler_past_the_edge_follows(self):
        self.ks.show()
        self.sh.fit()
        self.sh._zoom_by(3, NAME_W)
        vp = self.sh.viewport()
        t1 = self.sh.t1
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, QPoint(NAME_W + 20, RULER_H // 2))
        for x in range(NAME_W + 60, vp.width() + 300, 40):
            QTest.mouseMove(vp, QPoint(x, RULER_H // 2))
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, QPoint(vp.width() + 280, RULER_H // 2))
        self.assertGreater(self.seeks[-1], t1)
        self.assertGreater(self.sh.t1, t1)

    def test_only_the_animated_rows_show_by_default(self):
        rows = [it for it in self.sh.items if it[0] == "row"]
        self.assertEqual(len(rows), 1)
        self.sh.set_only_animated(False)
        self.assertGreater(len([it for it in self.sh.items if it[0] == "row"]), 3)

    def test_drag_moves_the_selected_key_in_whole_frames_and_commits_once(self):
        ri, n, kp = self.row_pos("x", 1)
        a = at(self.sh, kp.x(), kp.y())
        b = at(self.sh, kp.x() + 40, kp.y())
        vp = self.sh.viewport()
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, a)
        QTest.mouseMove(vp, b)
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, b)
        finals = [g for g in self.got if g[2]]
        self.assertEqual(len(finals), 1)
        keys = finals[0][1][0][2]
        self.assertGreater(keys[1][0], S)
        self.assertAlmostEqual(keys[1][0] / (S / 30), round(keys[1][0] / (S / 30)), places=3)
        self.assertEqual(keys[0][0], 0)

    def test_buttons_jump_toggle_and_reset(self):
        ri, n, _ = self.row_pos("x")
        b = self.sh._buttons(n)
        vp = self.sh.viewport()
        QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, b["next"].center().toPoint())
        self.assertEqual(self.seeks[-1], S)
        QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, b["prev"].center().toPoint())
        self.assertEqual(self.seeks[-1], 0)
        QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, b["key"].center().toPoint())           # no key at 0.5 s: add
        self.assertEqual(self.adds[-1], ("c1", [("transform", "x")]))
        self.ks.set_clip(clip(), S, 30.0)
        QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, b["key"].center().toPoint())           # a key at 1 s: remove it
        self.assertEqual([k[0] for k in self.got[-1][1][0][2]], [0, 3 * S])
        QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, b["reset"].center().toPoint())
        self.assertEqual(self.got[-1][1][0][2], [])

    def test_double_click_adds_a_key_with_the_curve_value(self):
        ri, n, _ = self.row_pos("x")
        x = self.sh.x(2 * S)
        y = self.sh.line_y(n) + ROW_H / 2
        QTest.mouseDClick(self.sh.viewport(), Qt.LeftButton, Qt.NoModifier, at(self.sh, x, y))
        keys = self.got[-1][1][0][2]
        self.assertEqual(len(keys), 4)
        self.assertAlmostEqual(keys[2][1], 25.0, places=3)

    def test_delete_and_box_select_and_ruler_seek(self):
        vp = self.sh.viewport()
        ri, n, _ = self.row_pos("x")
        y = self.sh.line_y(n) + ROW_H / 2
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, at(self.sh, self.sh.x(-0.05 * S), y - 10))
        QTest.mouseMove(vp, at(self.sh, self.sh.x(1.2 * S), y + 10))
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, at(self.sh, self.sh.x(1.2 * S), y + 10))
        self.assertEqual(self.sh.sel, {(ri, 0), (ri, 1)})
        self.sh.setFocus()
        QTest.keyClick(vp, Qt.Key_Delete)
        self.assertEqual([k[0] for k in self.got[-1][1][0][2]], [3 * S])
        QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, at(self.sh, self.sh.x(2 * S), RULER_H / 2))
        self.assertAlmostEqual(self.seeks[-1], 2 * S, delta=S / 20)

    def test_naming_a_row_picks_it_and_the_curve_view_shows_it(self):
        self.sh.set_only_animated(False)
        ri, n, _ = self.row_pos("y")
        QTest.mouseClick(self.sh.viewport(), Qt.LeftButton, Qt.NoModifier, at(self.sh, 80, self.sh.line_y(n) + ROW_H / 2))
        self.assertEqual(self.sh.pick, {("transform", "y")})
        self.ks.set_mode(True)
        self.assertTrue(self.ks.curve_mode)
        self.assertEqual([c["label"] for c in self.ks.editor.canvas.curves][0], self.sh.rows[ri]["label"])
        self.ks.set_mode(False)
        self.assertFalse(self.ks.curve_mode)

    def drag(self, ri, i, dx):
        kp = self.sh.key_pos(ri, i)
        vp = self.sh.viewport()
        a = at(self.sh, kp.x(), kp.y())
        b = at(self.sh, kp.x() + dx, kp.y())
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, a)
        QTest.mouseMove(vp, b)
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, b)

    def test_a_dragged_key_sticks_to_the_playhead(self):
        self.ks.set_clip(clip(), int(1.4 * S), 30.0)             # (not on a frame: only the snap can land here)
        ri, n, kp = self.row_pos("x", 1)
        dx = self.sh.x(1.4 * S) - kp.x() + 3                     # (3 px past it)
        self.drag(ri, 1, dx)
        keys = [g for g in self.got if g[2]][-1][1][0][2]
        self.assertEqual(keys[1][0], int(1.4 * S))

    def test_no_snap_when_switched_off(self):
        self.ks.set_clip(clip(), int(1.4 * S), 30.0)
        self.ks.magnet.setChecked(False)
        ri, n, kp = self.row_pos("x", 1)
        self.drag(ri, 1, self.sh.x(1.4 * S) - kp.x() + 3)
        keys = [g for g in self.got if g[2]][-1][1][0][2]
        self.assertNotEqual(keys[1][0], int(1.4 * S))

    def test_aligning_to_the_playhead_and_reversing(self):
        self.ks.set_clip(clip(), 2 * S, 30.0)
        ri, n, _ = self.row_pos("x")
        self.sh.sel = {(ri, 1), (ri, 2)}
        self.sh.align_playhead()
        keys = self.got[-1][1][0][2]
        self.assertEqual([k[0] for k in keys], [0, 2 * S, 4 * S])        # (1 s -> 2 s, 3 s -> 4 s: both move by one second)
        self.got.clear()
        self.ks.set_clip(clip(), 0, 30.0)
        self.sh.sel = {(ri, 0), (ri, 1), (ri, 2)}
        self.sh.reverse()
        self.assertEqual([k[1] for k in self.got[-1][1][0][2]], [40.0, 10.0, 0.0])

    def test_a_key_given_to_a_menu_command_does_it(self):
        """The commands of a keyframe's menu have no key of their own; one set in the settings works, before the panel's own
        keys (Ctrl+A), and is written in the menu."""
        from unittest import mock
        from PySide6.QtGui import QContextMenuEvent, QKeyEvent
        from kiasecut import shortcuts
        self.addCleanup(shortcuts.set_changes, shortcuts.changes())
        acts = self.sh.ACTIONS
        self.assertEqual({c.id for c in shortcuts.COMMANDS if c.scope == "keysheet"}, {cid for cid, _ in acts} | {"keysheet.scale"})
        ri = self.row_pos("x")[0]
        for cid, fn in acts:
            shortcuts.set_changes({})
            with mock.patch.object(self.sh, fn) as did:
                QTest.keyClick(self.sh, Qt.Key_A, Qt.ControlModifier)
                did.assert_not_called()                          # (Ctrl+A selects all)
                shortcuts.set_changes({cid: ("Ctrl+A",)})
                ev = QKeyEvent(QKeyEvent.ShortcutOverride, Qt.Key_A, Qt.ControlModifier)
                ev.ignore()
                with mock.patch.object(self.sh, "hasFocus", return_value=True):
                    self.assertTrue(self.sh.event(ev) and ev.isAccepted(), cid)
                QTest.keyClick(self.sh, Qt.Key_A, Qt.ControlModifier)
                did.assert_called_once_with()
                self.sh.drag = {"kind": "keys"}                  # (a key is being dragged: not now)
                QTest.keyClick(self.sh, Qt.Key_A, Qt.ControlModifier)
                self.sh.drag = None
                did.assert_called_once_with()
        shortcuts.set_changes({"keysheet.reverse": ("Alt+R",)})
        self.sh.sel = {(ri, 0), (ri, 1), (ri, 2)}
        QTest.keyClick(self.sh, Qt.Key_R, Qt.AltModifier)        # (for real)
        self.assertEqual([k[1] for k in self.got[-1][1][0][2]], [40.0, 10.0, 0.0])
        shown = []
        pos = self.row_pos("x", 1)[2]
        with mock.patch.object(keysheet.QMenu, "exec", lambda m, *a: shown.extend((x.text(), [k.toString() for k in x.shortcuts()]) for x in m.actions())):
            self.sh.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPointF(pos).toPoint(), QPoint(0, 0)))
        self.assertEqual([t for t in shown if t[1]], [("選取的關鍵幀時間反轉", ["Alt+R"])])

    def test_a_move_that_would_collide_is_refused(self):
        ri, n, _ = self.row_pos("x")
        self.ks.set_clip(clip(), 3 * S, 30.0)
        self.sh.sel = {(ri, 1)}
        self.sh.align_playhead()                                 # (onto the key at 3 s)
        self.assertFalse(self.got)

    def test_scale_around_the_playhead_confirmed_by_a_click_and_left_by_escape(self):
        self.ks.set_clip(clip(), S, 30.0)                        # pivot: the key at 1 s
        ri, n, _ = self.row_pos("x")
        self.sh.sel = {(ri, 1), (ri, 2)}
        self.sh.drag = None
        self.sh.start_scale()
        x0 = self.sh.drag["x0"]
        self.sh._scale_to(x0 + 75)                               # a bit further out
        self.assertEqual(self.sh.drag["times"][(ri, 1)], S)
        self.assertGreater(self.sh.drag["times"][(ri, 2)], 3 * S)
        QTest.keyClick(self.sh, Qt.Key_Escape)
        self.assertIsNone(self.sh.drag)
        self.assertFalse(self.got)
        self.sh.start_scale()
        self.sh._scale_to(self.sh.drag["x0"] - 150)              # half the distance: 3 s -> 2 s
        QTest.keyClick(self.sh, Qt.Key_Return)
        keys = self.got[-1][1][0][2]
        self.assertEqual([k[0] for k in keys], [0, S, 2 * S])

    def test_scale_past_the_clip_is_not_taken(self):
        self.ks.set_clip(clip(), S, 30.0)
        ri, n, _ = self.row_pos("x")
        self.sh.sel = {(ri, 1), (ri, 2)}
        self.sh.start_scale()
        self.sh._scale_to(self.sh.drag["x0"] + 600)              # 16 times: the 3 s key would go to 33 s
        self.assertEqual(self.sh.drag["times"], {})
        QTest.keyClick(self.sh, Qt.Key_Escape)

    def test_simplify_drops_the_keys_a_straight_line_does_without(self):
        c = clip()
        c["transform"]["x"] = {"keys": [[0, 0.0, 0, 0, 0, 0], [S, 10.0, 0, 0, 0, 0], [2 * S, 20.0, 0, 0, 0, 0],
                                        [3 * S, 30.0, 0, 0, 0, 0], [4 * S, 100.0, 0, 0, 0, 0]]}
        self.ks.set_clip(c, 0, 30.0)
        ri, n, _ = self.row_pos("x")
        self.sh.sel = {(ri, 0), (ri, 1), (ri, 2), (ri, 3)}
        self.sh.simplify()
        keys = self.got[-1][1][0][2]
        self.assertEqual([k[0] for k in keys], [0, 3 * S, 4 * S])
        self.assertEqual(keys[1][1], 30.0)

    def test_smooth_gives_the_middle_key_handles_along_its_neighbours(self):
        ri, n, _ = self.row_pos("x")
        self.sh.sel = {(ri, 1)}
        self.sh.smooth()
        k = self.got[-1][1][0][2][1]
        self.assertAlmostEqual(k[4], 2 * S / 3)
        self.assertAlmostEqual(k[5] / k[4], 40.0 / (3 * S))

    def open_graph(self):
        ri, n, _ = self.row_pos("x")
        QTest.mouseClick(self.sh.viewport(), Qt.LeftButton, Qt.NoModifier, self.sh._buttons(n)["graph"].center().toPoint())
        return ri, self.sh._gitem(ri)

    def test_the_graph_button_opens_a_graph_under_the_row(self):
        ri, gn = self.open_graph()
        self.assertIsNotNone(gn)
        self.assertEqual(self.sh.items[gn - 1], ("row", ri))
        self.assertEqual(self.sh.hts[gn], keysheet.GRAPH_H)
        self.sh.grab()
        self.open_graph()                                         # again: closed
        self.assertIsNone(self.sh._gitem(ri))

    def test_dragging_a_key_in_the_graph_moves_its_time_and_value(self):
        ri, gn = self.open_graph()
        kx, ky = self.sh.x(S), self.sh.gy(ri, gn, 10.0)
        vp = self.sh.viewport()
        a, b = at(self.sh, kx, ky), at(self.sh, kx + 30, ky - 20)
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, a)
        QTest.mouseMove(vp, b)
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, b)
        keys = [g for g in self.got if g[2]][-1][1][0][2]
        self.assertGreater(keys[1][0], S)
        self.assertGreater(keys[1][1], 10.0)
        self.assertEqual(keys[0][1], 0.0)

    def test_a_handle_in_the_graph_makes_the_segment_ease(self):
        ri, gn = self.open_graph()
        self.sh.sel = {(ri, 0)}
        side, dt, dv = self.sh._ghandles(ri, 0)[0]
        self.assertEqual(side, "r")
        self.assertAlmostEqual(dt, S / 3)                         # (the straight line's third, until dragged)
        hx, hy = self.sh.x(dt), self.sh.gy(ri, gn, dv)
        vp = self.sh.viewport()
        a = at(self.sh, hx, hy)
        b = at(self.sh, hx + 20, hy - 30)
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, a)
        QTest.mouseMove(vp, b)
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, b)
        k = [g for g in self.got if g[2]][-1][1][0][2][0]
        self.assertGreater(k[4], S / 3)
        self.assertGreater(k[5], 10.0 / 3)

    def test_dragging_a_handle_moves_the_handles_of_all_selected_keys(self):
        ri, gn = self.open_graph()
        self.sh.sel = {(ri, 0), (ri, 1)}
        side, dt, dv = self.sh._ghandles(ri, 0)[0]
        hx, hy = self.sh.x(dt), self.sh.gy(ri, gn, dv)
        vp = self.sh.viewport()
        a, b = at(self.sh, hx, hy), at(self.sh, hx + 20, hy - 30)
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, a)
        QTest.mouseMove(vp, b)
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, b)
        keys = [g for g in self.got if g[2]][-1][1][0][2]
        self.assertGreater(keys[0][4], S / 3)
        self.assertGreater(keys[1][4], 0)                          # (the second key's right handle went along)
        self.assertGreater(keys[1][5], 0)

    def test_the_graph_height_is_dragged_by_its_lower_edge_and_the_values_zoom(self):
        ri, gn = self.open_graph()
        y = self.sh.line_y(gn) + self.sh.hts[gn] - 2
        vp = self.sh.viewport()
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, at(self.sh, 100, y))
        QTest.mouseMove(vp, at(self.sh, 100, y + 80))
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, at(self.sh, 100, y + 80))
        self.assertEqual(self.sh.graph_h, keysheet.GRAPH_H + 80)
        self.assertEqual(self.sh.hts[gn], keysheet.GRAPH_H + 80)
        self.assertFalse(self.got)
        lo, hi = self.sh.gr[ri]
        self.sh.gzoom[ri] = (lo + 1, hi - 1)
        self.sh._layout()
        self.assertEqual(self.sh.gr[ri], (lo + 1, hi - 1))
        self.sh.fit()
        self.assertEqual(self.sh.gr[ri], (lo, hi))

    def test_the_bezier_input_shapes_the_segments_after_the_selected_keys(self):
        ri, n, _ = self.row_pos("x")
        self.sh.sel = {(ri, 0), (ri, 1)}
        self.ks.bezier.setText("0.42, 0, 0.58, 1")
        self.ks._apply_bezier()
        keys = self.got[-1][1][0][2]
        self.assertAlmostEqual(keys[0][4], 0.42 * S)
        self.assertAlmostEqual(keys[1][4], 0.42 * 2 * S)
        self.assertAlmostEqual(keys[2][2], -0.42 * 2 * S)
        self.sh.sel = {(ri, 2)}                                    # the last key: nothing after it
        self.got.clear()
        self.ks.set_bezier((0.1, 0.1, 0.9, 0.9))
        self.assertFalse(self.got)
        self.assertNotEqual(self.ks.hint.text(), "")
        self.ks.bezier.setText("1, 2")
        self.ks._apply_bezier()
        self.assertNotEqual(self.ks.hint.text(), "")

    def test_the_colours_follow_the_theme(self):
        from kiasecut import theme
        from PySide6.QtGui import QColor
        self.sh.set_only_animated(False)
        before = self.sh.viewport().grab().toImage()
        was = theme.current()
        try:
            theme.use({"panel": "#204060", "accent": "#ff00ff"})
            after = self.sh.viewport().grab().toImage()
            self.assertEqual(QColor(after.pixel(NAME_W + 5, 300)).name(), "#204060")
            self.assertNotEqual(QColor(before.pixel(NAME_W + 5, 300)).name(), "#204060")
        finally:
            theme.use(was if isinstance(was, dict) else {})

    def test_the_panel_remembers_its_options(self):
        mem = {}
        self.ks.use_store(lambda k, d: mem.get(k, d), mem.__setitem__)
        self.ks.only.setChecked(False)
        self.ks.magnet.setChecked(False)
        self.ks.editor.rows_btn.setChecked(True)
        self.ks.editor.speed_btn.setChecked(True)
        self.sh.graph_h = 222
        self.sh.graphResized.emit(222)
        other = KeySheet()
        other.use_store(lambda k, d: mem.get(k, d), mem.__setitem__)
        self.assertFalse(other.only.isChecked())
        self.assertFalse(other.sheet.snap_on)
        self.assertTrue(other.editor.canvas.lanes)
        self.assertTrue(other.editor.canvas.speed)
        self.assertEqual(other.sheet.graph_h, 222)
        mem["keysheet_snap"] = "false"                              # (QSettings gives strings back)
        mem["keysheet_graph_h"] = "bad"
        third = KeySheet()
        third.use_store(lambda k, d: mem.get(k, d), mem.__setitem__)
        self.assertFalse(third.magnet.isChecked())
        self.assertEqual(third.sheet.graph_h, keysheet.GRAPH_H)

    def test_paints_and_scrolls(self):
        self.sh.set_only_animated(False)
        self.sh.verticalScrollBar().setValue(self.sh.verticalScrollBar().maximum())
        self.sh.grab()


class SpeedRowTests(unittest.TestCase):
    """A clip's 曲線變速 as a row: its points move, come and go there, its ends stay."""

    def setUp(self):
        from kiasecut import edit, project
        self.edit, self.project = edit, project
        c = {"id": "v", "type": "video", "name": "x", "start_us": 0, "duration_us": 4 * S, "source_start_us": S,
             "media": {"path": "x.mp4", "duration_us": 40 * S, "width": 64, "height": 36},
             "transform": {"x": {"keys": [[0, 0.0, 0, 0, 0, 0], [S, 1.0, 0, 0, 0, 0]]}}, "volume": 1.0}
        self.p = project.new(64, 36, 30)
        self.p["tracks"][:] = [{"id": "t", "kind": "video", "name": "v", "clips": [c]}]
        project.link(self.p)
        self.c = edit.set_speed_curve(self.p, "v", [[0, 1], [0.5, 2], [1, 1]])
        self.ks = KeySheet()
        self.ks.resize(900, 700)
        self.sh = self.ks.sheet
        self.got, self.keys = [], []
        self.ks.speedCurveChanged.connect(lambda cid, pts: self.got.append(pts))
        self.ks.keysChanged.connect(lambda cid, ch, final: self.keys.append((ch, final)))
        self.show()

    def show(self, t=S // 2):
        self.ks.set_clip(self.c, t, 30.0)

    def drag(self, a, b, mods=Qt.NoModifier):
        vp = self.sh.viewport()
        QTest.mousePress(vp, Qt.LeftButton, mods, a.toPoint())
        QTest.mouseMove(vp, ((a + b) / 2).toPoint())
        QTest.mouseMove(vp, b.toPoint())
        QTest.mouseRelease(vp, Qt.LeftButton, mods, b.toPoint())

    def test_it_is_the_first_row(self):
        r = self.sh.rows[0]
        self.assertEqual((r["g"], r["k"]), keysheet.SPEED)
        self.assertEqual([k[1] for k in r["keys"]], [1, 2, 1])
        self.assertEqual(self.sh.items[:2], [("head", "speed", self.sh.items[0][2]), ("row", 0)])
        self.sh.grab()
        self.c = self.edit.set_speed(self.p, "v", 1.0)
        self.show()
        self.assertNotIn(keysheet.SPEED, {(r["g"], r["k"]) for r in self.sh.rows})

    def test_drag_a_point_along(self):
        self.ks.magnet.setChecked(False)
        a = self.sh.key_pos(0, 1)
        self.drag(a, a + QPointF(60, 0))
        self.assertEqual(len(self.got), 1)                                    # (one edit, when it is let go)
        self.assertEqual(self.keys, [])
        (pts,) = self.got
        self.assertGreater(pts[1][0], 0.55)
        self.assertEqual([pts[0], pts[2]], [[0.0, 1.0], [1.0, 1.0]])
        self.edit.set_speed_curve(self.p, "v", pts)
        self.show()
        self.assertEqual(self.project.curve_shown(self.c)[1][0], pts[1][0])

    def test_the_ends_stay(self):
        a = self.sh.key_pos(0, 0)
        self.drag(a, a + QPointF(80, 0))
        self.assertEqual(self.got, [])
        self.sh._set_sel({(0, 0), (0, 1), (0, 2)})
        self.sh.delete_selected()
        self.assertEqual(self.got, [[[0.0, 1.0], [1.0, 1.0]]])

    def test_up_and_down_in_the_graph(self):
        self.sh.expanded = {keysheet.SPEED}
        self.sh._layout()
        self.sh.grab()
        n = self.sh._gitem(0)
        k = self.sh.rows[0]["keys"][1]
        at_ = QPointF(self.sh.x(k[0]), self.sh.gy(0, n, k[1]))
        self.drag(at_, at_ + QPointF(0, -2000))
        self.assertEqual(self.got[0][1][1], self.project.CURVE_MAX)           # (no faster than a curve goes)
        self.show()
        self.drag(at_, at_ + QPointF(0, 2000))
        self.assertEqual(self.got[1][1][1], self.project.CURVE_MIN)

    def test_add_at_the_playhead_and_by_a_double_click(self):
        n = self.sh.items.index(("row", 0))
        QTest.mouseClick(self.sh.viewport(), Qt.LeftButton, Qt.NoModifier, self.sh._buttons(n)["key"].center().toPoint())
        self.assertEqual(len(self.got[0]), 4)
        self.assertAlmostEqual(self.got[0][1][1], self.project.curve_speed(self.c, S // 2), places=2)
        self.show()
        QTest.mouseDClick(self.sh.viewport(), Qt.LeftButton, Qt.NoModifier,
                          QPointF(self.sh.x(self.c["duration_us"] * 0.8), self.sh.line_y(n) + ROW_H / 2).toPoint())
        self.assertEqual(len(self.got[1]), 4)
        self.assertEqual(self.keys, [])

    def test_not_selected_with_keyframes(self):
        x = next(i for i, r in enumerate(self.sh.rows) if r["k"] == "x")
        QTest.keyClick(self.sh, Qt.Key_A, Qt.ControlModifier)
        self.assertEqual({ri for ri, _i in self.sh.sel}, {x})
        self.sh._set_sel(self.sh.sel | {(0, 1)}, (0, 1))
        self.assertEqual(self.sh.sel, {(0, 1)})

    def test_a_cut_clip_shows_its_part(self):
        right = self.edit.split(self.p, "v", self.c["duration_us"] // 2)
        self.c = right
        self.show()
        r = self.sh.rows[0]
        self.assertEqual([k[0] for k in r["keys"]], [0, right["duration_us"]])
        for t in (0, right["duration_us"] // 3, right["duration_us"]):
            self.assertAlmostEqual(self.sh._value(r, t), self.project.curve_speed(right, t))


if __name__ == "__main__":
    unittest.main()
