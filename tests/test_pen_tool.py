"""The pen tool: path assets (nodes stored across their box), drawing a path, editing its nodes."""
import copy
import math
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QMouseEvent  # noqa: E402

from kiasecut import assets, edit  # noqa: E402
from kiasecut.ui import pentool  # noqa: E402
from kiasecut.ui.preview import Box  # noqa: E402
from test_align_space import APP, scene  # noqa: E402,F401


def mouse(pv, kind, canvas_pt, button=Qt.LeftButton, mods=Qt.NoModifier):
    r = pv._rect()
    pt = QPointF(r.x() + canvas_pt[0] / pv.W * r.width(), r.y() + canvas_pt[1] / pv.H * r.height())
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease,
         "double": QEvent.MouseButtonDblClick}[kind]
    e = QMouseEvent(t, pt, pt, button, button if kind != "move" else Qt.NoButton, mods)
    {"press": pv.mousePressEvent, "move": pv.mouseMoveEvent, "release": pv.mouseReleaseEvent,
     "double": pv.mouseDoubleClickEvent}[kind](e)


def double_click(pv, canvas_pt, mods=Qt.NoModifier):
    """As Qt delivers one: a click, then the second press as a double click, then its release."""
    for kind in ("press", "release", "double", "release"):
        mouse(pv, kind, canvas_pt, mods=mods)


class PathAsset(unittest.TestCase):
    NODES = [[100, 100, 0, 0, 50, 0], [300, 200, -50, 0, 0, 0], [200, 300, 0, 0, 0, 0]]

    def test_params_and_outline(self):
        p, (cx, cy) = assets.path_params([{"nodes": [list(n) for n in self.NODES], "closed": False}])
        self.assertEqual(p["family"], "path")
        self.assertFalse(p["fill"])
        self.assertTrue(p["stroke_on"])
        self.assertAlmostEqual(p["w"], 200, delta=0.01)
        self.assertAlmostEqual(cx, 200, delta=0.01)
        q = assets.at(p, 0)
        d = assets.outline_d(q, q["w"], q["h"])
        self.assertTrue(d.startswith("M0 0 C") and " L" in d and not d.endswith("Z"))
        self.assertIn("<path", assets.svg(q))

    def test_closed_is_filled(self):
        p, _ = assets.path_params([{"nodes": [list(n) for n in self.NODES], "closed": True}])
        self.assertTrue(p["fill"] and p["paths"][0]["closed"] and not p["stroke_on"])
        self.assertTrue(assets.outline_d(assets.at(p, 0), p["w"], p["h"]).endswith("Z"))

    def test_several_parts_and_the_old_nodes_field(self):
        sq = lambda x: {"nodes": [[x, 0, 0, 0, 0, 0], [x + 50, 0, 0, 0, 0, 0], [x + 50, 50, 0, 0, 0, 0]], "closed": True}
        p, _ = assets.path_params([sq(0), sq(200)])
        self.assertEqual(assets.outline_d(assets.at(p, 0), p["w"], p["h"]).count("M"), 2)
        old = {"key": "path.pen", "family": "path", "nodes": [[0, 0, 0, 0, 0, 0], [1, 1, 0, 0, 0, 0]], "closed": False, "w": 10, "h": 10}
        self.assertEqual(len(assets.normalize(old)["paths"]), 1)

    def test_split_keeps_the_curve_and_smooth_toggles(self):
        nodes = [list(n) for n in self.NODES]
        a = assets.bezier_points(nodes[0], nodes[1], 8)[4]
        new, at = pentool.split(nodes, False, 0, 0.5)
        self.assertEqual(at, 1)
        self.assertAlmostEqual(new[1][0], a[0], delta=0.01)
        self.assertAlmostEqual(new[1][1], a[1], delta=0.01)
        self.assertTrue(pentool.is_smooth(new[1]))
        pentool.toggle_smooth(new, False, 1)
        self.assertEqual(new[1][2:], [0, 0, 0, 0])
        pentool.toggle_smooth(new, False, 1)
        self.assertTrue(pentool.is_smooth(new[1]))


class Draw(unittest.TestCase):
    def setUp(self):
        self.p, self.pv = scene((100, 100))
        self.pv.resize(1000, 600)
        self.done, self.toggles = [], []
        self.pv.penFinished.connect(lambda paths: self.done.append(paths))
        self.pv.penToggled.connect(self.toggles.append)

    def test_click_drag_and_finish(self):
        pv = self.pv
        self.assertTrue(pv.pen_begin())
        mouse(pv, "press", (300, 300))
        mouse(pv, "release", (300, 300))
        mouse(pv, "press", (900, 400))
        mouse(pv, "move", (1100, 400))
        mouse(pv, "release", (1100, 400))                # a smooth point: handles out of the click
        pv.pen_key(type("K", (), {"key": lambda s: Qt.Key_Return, "modifiers": lambda s: Qt.NoModifier})())()
        self.assertEqual(self.toggles, [True, False])
        self.assertEqual(len(self.done[0]), 1)
        nodes, closed = self.done[0][0]["nodes"], self.done[0][0]["closed"]
        self.assertFalse(closed)
        self.assertEqual(len(nodes), 2)
        self.assertEqual(nodes[0][2:], [0.0, 0.0, 0.0, 0.0])
        self.assertAlmostEqual(nodes[1][4], 200, delta=2)
        self.assertAlmostEqual(nodes[1][2], -200, delta=2)

    def test_alt_in_the_middle_of_a_handles_drag_leaves_the_other_one_where_it_was(self):
        pv = self.pv
        pv.pen_begin()
        for a, b in (((300, 300), (300, 300)), ((900, 400), (1100, 400))):
            mouse(pv, "press", a)
            mouse(pv, "move", b)
            mouse(pv, "release", b)
        n = pv.pen["paths"][0]["nodes"][1]
        was = list(n)
        pv.pen["cur"] = None
        mouse(pv, "press", (1100, 400))
        self.assertEqual(pv.pen["drag"]["kind"], "handle")
        mouse(pv, "move", (1050, 600), mods=Qt.ControlModifier)
        self.assertNotEqual(n[2:4], was[2:4])                    # (a smooth point: the other one turns with it)
        mouse(pv, "move", (1040, 610), mods=Qt.ControlModifier | Qt.AltModifier)
        self.assertEqual(n[2:4], was[2:4])
        self.assertNotEqual(n[4:6], was[4:6])

    def test_close_on_the_first_point(self):
        pv = self.pv
        pv.pen_begin()
        for pt in ((300, 300), (900, 300), (600, 800)):
            mouse(pv, "press", pt)
            mouse(pv, "release", pt)
        mouse(pv, "press", (300, 300))
        mouse(pv, "release", (300, 300))                 # (closed on release: a drag there pulls the start's handle)
        self.assertTrue(self.done[0][0]["closed"])
        self.assertEqual(len(self.done[0][0]["nodes"]), 3)

    def test_escape_keeps_the_path(self):
        pv = self.pv
        pv.pen_begin()
        for pt in ((300, 300), (900, 300)):
            mouse(pv, "press", pt)
            mouse(pv, "release", pt)
        pv.pen_key(type("K", (), {"key": lambda s: Qt.Key_Escape, "modifiers": lambda s: Qt.NoModifier})())()
        self.assertIsNone(pv.pen)
        self.assertEqual(len(self.done), 1)
        self.assertEqual(len(self.done[0][0]["nodes"]), 2)

    def test_escape_with_one_point_makes_nothing(self):
        pv = self.pv
        pv.pen_begin()
        mouse(pv, "press", (300, 300))
        mouse(pv, "release", (300, 300))
        pv.pen_key(type("K", (), {"key": lambda s: Qt.Key_Escape, "modifiers": lambda s: Qt.NoModifier})())()
        self.assertIsNone(pv.pen)
        self.assertEqual(self.done, [])


class EditPath(unittest.TestCase):
    def test_drag_a_node_keeps_the_others_where_they_are(self):
        params, (cx, cy) = assets.path_params([{"nodes": [[600, 300, 0, 0, 100, 0], [1000, 500, -100, 0, 0, 0], [800, 800, 0, 0, 0, 0]], "closed": False}])
        p, pv = scene((960, 540))
        c = edit.find(p, "k0")[1]
        c["asset"] = params
        c["transform"].update(scale=1.0, x=(cx - 960) / 960, y=(540 - cy) / 540)
        pv.resize(1000, 600)
        pv.set_scene(p, 0, "k0", {"k0"})
        before = [(n[0], n[1]) for n in pv_nodes(pv, p)]
        self.assertAlmostEqual(before[0][0], 600, delta=0.1)
        got = []
        pv.paramsCommitted.connect(lambda cid, g, v: got.append((cid, g, v)))
        self.assertTrue(pv.pen_can_edit())
        self.assertTrue(pv.pen_edit())
        mouse(pv, "press", (800, 800))
        mouse(pv, "move", (850, 850))
        mouse(pv, "release", (850, 850))
        self.assertEqual(got[0][1], "multi")
        for g, vals in got[0][2].items():
            for k, v in vals.items():
                edit.set_param(p, "k0", g, k, v)
        after = pv_nodes(pv, p)
        self.assertAlmostEqual(after[0][0], 600, delta=0.2)
        self.assertAlmostEqual(after[0][1], 300, delta=0.2)
        self.assertAlmostEqual(after[1][0], 1000, delta=0.2)
        self.assertAlmostEqual(after[2][0], 850, delta=0.5)
        self.assertAlmostEqual(after[2][1], 850, delta=0.5)


class MultiSelect(unittest.TestCase):
    def setUp(self):
        params, (cx, cy) = assets.path_params([{"nodes": [[400, 300, 0, 0, 0, 0], [800, 300, 0, 0, 0, 0], [800, 600, 0, 0, 0, 0],
                                                          [400, 600, 0, 0, 0, 0]], "closed": False}])
        self.p, self.pv = scene((960, 540))
        c = edit.find(self.p, "k0")[1]
        c["asset"] = params
        c["transform"].update(scale=1.0, x=(cx - 960) / 960, y=(540 - cy) / 540)
        self.pv.resize(1000, 600)
        self.pv.set_scene(self.p, 0, "k0", {"k0"})
        self.got = []
        self.pv.paramsCommitted.connect(lambda cid, g, v: self.got.append((g, v)))
        self.pv.pen_edit()

    def apply(self):
        for g, vals in self.got[-1][1].items():
            for k, v in vals.items():
                edit.set_param(self.p, "k0", g, k, v)
        self.pv.set_scene(self.p, 0, "k0", {"k0"})

    def test_marquee_selects_and_arrows_move_them_together(self):
        pv = self.pv
        mouse(pv, "press", (300, 200))
        mouse(pv, "move", (900, 450))
        mouse(pv, "release", (900, 450))
        self.assertEqual(pv.pen["sel"], {(0, 0), (0, 1)})
        pv.pen_key(type("K", (), {"key": lambda s: Qt.Key_Right, "modifiers": lambda s: Qt.ShiftModifier})())()
        self.apply()
        pts = [(n[0], n[1]) for n in pv_nodes(pv, self.p)]
        self.assertAlmostEqual(pts[0][0], 410, delta=0.3)
        self.assertAlmostEqual(pts[1][0], 810, delta=0.3)
        self.assertAlmostEqual(pts[2][0], 800, delta=0.3)

    def test_shift_drag_boxes_more_in(self):
        pv = self.pv
        mouse(pv, "press", (300, 200))
        mouse(pv, "move", (500, 400))
        mouse(pv, "release", (500, 400))
        self.assertEqual(pv.pen["sel"], {(0, 0)})
        mouse(pv, "press", (700, 500), mods=Qt.ShiftModifier)     # (Shift on empty space: a box, added - not a new part)
        mouse(pv, "move", (900, 700), mods=Qt.ShiftModifier)
        mouse(pv, "release", (900, 700), mods=Qt.ShiftModifier)
        self.assertEqual(pv.pen["sel"], {(0, 0), (0, 2)})
        self.assertIsNone(pv.pen["cur"])
        self.assertEqual(len(pv.pen["paths"]), 1)

    def key(self, k, mods=Qt.NoModifier):
        act = self.pv.pen_key(QKeyEvent(QEvent.KeyPress, k, mods))
        self.assertIsNotNone(act)
        act()

    def test_g_grabs_the_selected_points_until_a_click(self):
        pv = self.pv
        pv.pen["sel"] = {(0, 0), (0, 1)}
        self.key(Qt.Key_G)
        self.assertTrue(pv.pen["drag"]["modal"])
        mouse(pv, "move", (500, 100), button=Qt.NoButton)
        mouse(pv, "move", (560, 140), button=Qt.NoButton)
        a, b = (pv.pen["paths"][0]["nodes"][i][:2] for i in (0, 1))
        mouse(pv, "move", (600, 160), button=Qt.NoButton)          # (+40, +20 from the last one)
        self.assertAlmostEqual(pv.pen["paths"][0]["nodes"][0][0] - a[0], 40, delta=1)
        self.assertAlmostEqual(pv.pen["paths"][0]["nodes"][1][1] - b[1], 20, delta=1)
        self.assertEqual([round(v, 3) for v in pv.pen["paths"][0]["nodes"][2][:2]], [800, 600])     # (not selected: stays)
        n = len(self.got)
        mouse(pv, "press", (600, 160))
        mouse(pv, "release", (600, 160))
        self.assertIsNone(pv.pen["drag"])
        self.assertEqual(len(self.got), n + 1)                         # (one edit)

    def test_g_then_esc_or_the_right_button_puts_them_back(self):
        pv = self.pv
        pv.pen["sel"] = {(0, 0)}
        for end in ("esc", "right"):
            self.key(Qt.Key_G)
            mouse(pv, "move", (500, 100), button=Qt.NoButton)
            mouse(pv, "move", (700, 300), button=Qt.NoButton)
            if end == "esc":
                self.key(Qt.Key_Escape)
            else:
                mouse(pv, "press", (700, 300), button=Qt.RightButton)
            self.assertIsNone(pv.pen["drag"])
            self.assertEqual([round(v, 3) for v in pv.pen["paths"][0]["nodes"][0][:2]], [400, 300])
            self.assertIsNotNone(pv.pen)                               # (the tool stays on)

    def test_g_ends_when_another_clip_is_picked_elsewhere(self):
        """G, then another clip picked on the timeline: the points go back and the tool ends - the next click on the
        preview used to put the moved points into the clip left behind."""
        pv = self.pv
        pv.pen["sel"] = {(0, 0)}
        self.key(Qt.Key_G)
        mouse(pv, "move", (500, 100), button=Qt.NoButton)
        mouse(pv, "move", (700, 300), button=Qt.NoButton)
        n = len(self.got)
        pv.set_scene(pv.view, pv.t_us, None)
        self.assertIsNone(pv.pen)
        mouse(pv, "press", (700, 300))
        mouse(pv, "release", (700, 300))
        self.assertEqual(len(self.got), n)                             # (nothing written)

    def test_a_drag_of_many_points_updates_the_clip_at_most_every_few_frames(self):
        pv = self.pv
        live = []
        pv.paramsLive.connect(lambda *a: live.append(a))
        pv.pen["sel"] = {(0, i) for i in range(4)}
        mouse(pv, "press", (400, 300))
        for i in range(30):                                            # (30 moves at once, far quicker than LIVE_MS each)
            mouse(pv, "move", (402 + 3 * i, 300))
        self.assertLess(len(live), 5)
        n = len(self.got)
        mouse(pv, "release", (489, 300))
        self.assertEqual(len(self.got), n + 1)
        self.assertAlmostEqual(pv.pen["paths"][0]["nodes"][0][0], 489, delta=1)

    def test_delete_selected_and_click_empty_clears(self):
        pv = self.pv
        pv.pen["sel"] = {(0, 0)}
        pv._pen_delete_selected()
        self.apply()
        self.assertEqual(len(pv_nodes(pv, self.p)), 3)
        pv.pen["sel"] = {(0, 0)}
        mouse(pv, "press", (50, 50))
        mouse(pv, "release", (50, 50))
        self.assertEqual(pv.pen["sel"], set())
        self.assertIsNotNone(pv.pen)
        mouse(pv, "press", (50, 50))
        mouse(pv, "release", (50, 50))
        self.assertIsNone(pv.pen)

    def test_delete_keys_take_the_points_out_x_too(self):
        """X is 刪除 as Delete and Backspace are: with points picked it takes them out, not the whole path clip."""
        import copy
        pv = self.pv
        start = copy.deepcopy(pv.pen["paths"])
        for k in (Qt.Key_X, Qt.Key_Delete, Qt.Key_Backspace):
            with self.subTest(key=k):
                pv.pen["paths"] = copy.deepcopy(start)
                pv.pen["sel"] = {(0, 0)}
                self.key(k)
                self.assertEqual(len(pv.pen["paths"][0]["nodes"]), len(start[0]["nodes"]) - 1)

    def test_continue_from_an_end_and_shift_click_starts_a_part(self):
        pv = self.pv
        mouse(pv, "press", (400, 600), mods=Qt.ControlModifier)
        mouse(pv, "release", (400, 600))
        self.assertEqual(pv.pen["cur"], 0)
        mouse(pv, "press", (300, 700))
        mouse(pv, "release", (300, 700))
        pv._pen_finish()
        self.apply()
        self.assertEqual(len(pv_nodes(pv, self.p)), 5)
        pv.pen_edit()
        mouse(pv, "press", (1500, 200), mods=Qt.ShiftModifier)
        mouse(pv, "release", (1500, 200))
        mouse(pv, "press", (1700, 400))
        mouse(pv, "release", (1700, 400))
        pv._pen_finish()
        self.apply()
        self.assertEqual(len(edit.find(self.p, "k0")[1]["asset"]["paths"]), 2)

    def test_every_type_looks_and_drags_its_own_way(self):
        nodes = lambda: [[0, 0, 0, 0, 0, 0], [300, -300, 0, 0, 0, 0], [900, 0, 0, 0, 0, 0]]
        got = {}
        for kind, _tip in pentool.TYPES:
            for i in range(3):                                               # (an end of an open path too)
                ns = nodes()
                pentool.set_type(ns, False, i, kind)
                self.assertEqual(pentool.node_type(ns[i]), kind, (kind, i))
                got[kind, i] = tuple(round(v, 3) for v in ns[i][2:6])
                for other, _t in pentool.TYPES:                              # (from any to any)
                    ms = [list(n) for n in ns]
                    pentool.set_type(ms, False, i, other)
                    self.assertEqual(pentool.node_type(ms[i]), other, (kind, other, i))
        self.assertEqual(len({got[k, 1] for k, _t in pentool.TYPES}), 4)     # (four buttons, four pictures)
        for kind, want in (("mirrored", (-50, -20, 50, 20)), ("aligned", None), ("free", (-100, 100, 50, 20))):
            ns = nodes()
            pentool.set_type(ns, False, 1, kind)
            n, was = ns[1], math.hypot(*ns[1][2:4])
            pentool.set_handle(n, "out", 50, 20, pentool.node_type(n))
            if want is None:
                self.assertAlmostEqual(math.hypot(*n[2:4]), was)             # (turned, as long as it was)
                self.assertAlmostEqual(n[2] * 20 - n[3] * 50, 0)
            else:
                self.assertEqual(tuple(n[2:6]), want)
            self.assertEqual(pentool.node_type(n), kind)

    def test_a_point_changed_at_one_key_still_moves_between_them(self):
        from kiasecut import curves
        a = [{"nodes": [[0, 0, -9, 0, 9, 0], [100, 0, 0, 0, 0, 0]], "closed": False}]
        for mark in (pentool.FREE, pentool.UNEVEN):
            b = [{"nodes": [[10, 20, -9, 0, 9, 0, mark], [100, 0, 0, 0, 0, 0]], "closed": False}]
            self.assertEqual(curves.blend(a, b, 0.5)[0]["nodes"][0], [5, 10, -9, 0, 9, 0])
            self.assertEqual(curves.blend(b, a, 0.5)[0]["nodes"][0], [5, 10, -9, 0, 9, 0, mark])
            self.assertEqual(curves.blend(a, b, 1.0)[0]["nodes"][0], b[0]["nodes"][0])
            c = [{"nodes": [[0, 0, -9, 0, 9, 0, 3.0 - mark], [100, 0, 0, 0, 0, 0]], "closed": False}]
            self.assertEqual(curves.blend(b, c, 0.5)[0]["nodes"][0][6], mark)        # (never something in between)

    def test_types_at_the_odd_places(self):
        n = [0, 0, -100, 0, 60, 60]                                          # (free only by its angle, dragged into line: still free)
        pentool.set_handle(n, "out", 100, 0, pentool.node_type(n))
        self.assertEqual(pentool.node_type(n), "free")
        for kind in ("mirrored", "aligned"):                                 # (there and back to one place)
            ns = [[0, 0, 0, 0, 0, 0], [300, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0]]
            pentool.set_type(ns, False, 1, kind)
            self.assertEqual(pentool.node_type(ns[1]), kind)
            self.assertAlmostEqual(ns[1][2], 0)
        pv = self.pv
        pv.pen["paths"][1:] = [{"nodes": [[0, 0, 0, 0, 0, 0], [50, 0, 0, 0, 0, 0]], "closed": False}]
        pv.pen["paths"][0]["closed"] = True
        pv.pen["sel"] = {(0, 0), (1, 0)}
        self.assertEqual(pv.pen_state()[1:], (True, True))                   # (the line cannot be closed: it is about the other one)
        pv.pen["paths"][1:] = [{"nodes": [[0, 0, 0, 0, 0, 0]], "closed": False}]
        pv.pen["sel"] = {(1, 0)}
        self.assertEqual(pv.pen_state(), (set(), False, False))              # (a lone point)

    def test_closing_a_path_while_drawing_on_ends_the_drawing(self):
        pv = self.pv
        pv.pen["paths"][0]["closed"] = False
        pv.pen["sel"], pv.pen["cur"] = set(), 0
        pv.pen_toggle_closed()
        self.assertTrue(pv.pen["paths"][0]["closed"])
        self.assertIsNone(pv.pen["cur"])

    def test_the_bar_shows_what_the_points_are(self):
        pv = self.pv
        bar = pentool.PenBar(pv)
        lit = lambda: [k for k, b in bar.buttons.items() if b.isChecked()]
        pv.pen["sel"] = set()
        bar.refresh()
        self.assertEqual((lit(), bar.buttons["corner"].isEnabled()), ([], False))
        pv.pen["sel"] = {(0, 1)}
        bar.refresh()
        for kind, _tip in pentool.TYPES:
            bar.buttons[kind].click()
            self.assertEqual(lit(), [kind])
            bar.buttons[kind].click()                                        # (once more: it stays lit)
            self.assertEqual(lit(), [kind])
        pv.pen["sel"] = {(0, 0), (0, 1)}
        bar.refresh()
        self.assertEqual(lit(), [])                                          # (a straight one and a disconnected one)
        bar.toggle.click()
        self.assertEqual(lit(), ["closed"])
        bar.toggle.click()
        self.assertEqual(lit(), [])

    def test_types_and_open_close(self):
        pv = self.pv
        pv.pen["sel"] = {(0, 1)}
        pv.pen_set_type("mirrored")
        self.assertEqual(pentool.node_type(pv.pen["paths"][0]["nodes"][1]), "mirrored")
        pv.pen_set_type("free")
        n = pv.pen["paths"][0]["nodes"][1]
        self.assertFalse(pentool.is_smooth(n))
        self.assertEqual(n[6], 1.0)
        self.apply()
        self.assertEqual(len(edit.find(self.p, "k0")[1]["asset"]["paths"][0]["nodes"][1]), 7)        # (free survives the save)
        pv.pen["sel"] = {(0, 1)}
        pv.pen_set_type("aligned")
        n = pv.pen["paths"][0]["nodes"][1]
        self.assertEqual(pentool.node_type(n), "aligned")                    # (though its handles are equal)
        self.apply()
        self.assertEqual(pentool.node_type(pv.pen["paths"][0]["nodes"][1]), "aligned")
        pv.pen["sel"] = {(0, 1)}
        pv.pen_set_type("corner")
        self.assertEqual(pv.pen["paths"][0]["nodes"][1][2:], [0.0, 0.0, 0.0, 0.0])
        pv.pen_set_type("free")                                              # (handles on the lines to its neighbours: the shape stays)
        n = pv.pen["paths"][0]["nodes"][1]
        self.assertAlmostEqual(n[2], (400 - 800) / 3, delta=0.5)
        self.assertEqual(pentool.node_type(n), "free")
        pv.pen_toggle_closed()
        self.apply()
        self.assertTrue(edit.find(self.p, "k0")[1]["asset"]["paths"][0]["closed"])
        pv.pen_toggle_closed()
        self.apply()
        self.assertFalse(edit.find(self.p, "k0")[1]["asset"]["paths"][0]["closed"])


def smooth(nodes):
    return [any(abs(v) > 1e-6 for v in n[2:6]) for n in nodes]


class DoubleClickEditing(unittest.TestCase):
    """雙擊控制點: its handles off and on, as Alt+click; the points here are corners at first."""
    setUp, apply = MultiSelect.setUp, MultiSelect.apply

    def nodes(self):
        return [list(n) for sub in self.pv.pen["paths"] for n in sub["nodes"]]

    def test_on_and_off(self):
        pv = self.pv
        double_click(pv, (800, 300))
        self.assertEqual(smooth(self.nodes()), [False, True, False, False])
        self.assertEqual(len(self.got), 1)                       # one edit
        self.apply()
        double_click(pv, (800, 300))
        self.assertEqual(smooth(self.nodes()), [False] * 4)
        self.assertEqual(len(self.got), 2)
        self.assertEqual(len(self.nodes()), 4)
        self.assertIsNotNone(pv.pen)

    def test_all_selected_points_as_alt_click(self):
        pv = self.pv
        pv.pen["sel"] = {(0, 1), (0, 2)}
        double_click(pv, (800, 600))
        self.assertEqual(smooth(self.nodes()), [False, True, True, False])

    def test_alt_held_toggles_once(self):
        double_click(self.pv, (800, 300), Qt.AltModifier)
        self.assertEqual(smooth(self.nodes()), [False, True, False, False])

    def test_empty_space_ends_the_editing_as_a_click_does(self):
        double_click(self.pv, (1500, 900))
        self.assertIsNone(self.pv.pen)
        self.assertEqual(self.got, [])

    def test_a_segment_toggles_nothing(self):
        pv = self.pv
        double_click(pv, (600, 300))                             # a segment: a point is added (one click), no more
        self.assertEqual(len(self.nodes()), 5)
        self.assertEqual(len(self.got), 1)

    def test_a_short_handle_over_its_point_does_not_hide_it(self):
        pv = self.pv
        pv.pen["paths"][0]["nodes"][1][2:6] = [-3.0, 0.0, 3.0, 0.0]
        double_click(pv, (800, 300))
        self.assertEqual(smooth(self.nodes()), [False] * 4)

    def test_drawing_on_from_an_end_double_click_on_empty_ends_it(self):
        pv = self.pv
        mouse(pv, "press", (400, 600), mods=Qt.ControlModifier)
        mouse(pv, "release", (400, 600), mods=Qt.ControlModifier)
        self.assertEqual(pv.pen["cur"], 0)
        double_click(pv, (200, 800))
        self.assertIsNone(pv.pen["cur"])
        self.assertEqual(len(self.nodes()), 5)


class DoubleClickMask(unittest.TestCase):
    def test_a_path_masks_points_toggle_too(self):
        p, pv = scene((960, 540))
        pv.resize(1000, 600)
        pv.set_mask_mode(True)
        self.assertTrue(pv.pen_begin(mask_for="k0"))
        made = []
        pv.maskPathDrawn.connect(lambda cid, paths: made.append(paths))
        for at in ((700, 400), (1200, 400), (1200, 700)):
            mouse(pv, "press", at)
            mouse(pv, "release", at)
        double_click(pv, (1200, 400))                            # while drawing
        self.assertEqual(smooth(pv.pen["paths"][0]["nodes"]), [False, True, False])
        double_click(pv, (800, 800))                             # empty space: the mask's path is done
        self.assertIsNone(pv.pen)
        edit.set_mask_path(p, "k0", made[0])
        pv.set_scene(p, 0, "k0", {"k0"})
        got = []
        pv.paramsCommitted.connect(lambda cid, g, v: got.append((g, v)))
        self.assertTrue(pv.pen_edit_mask())
        before = smooth(pv.pen["paths"][0]["nodes"])
        double_click(pv, (700, 400))                             # while editing
        self.assertEqual(smooth(pv.pen["paths"][0]["nodes"])[0], not before[0])
        self.assertEqual(got[-1][0], "mask")


class DoubleClickDrawing(unittest.TestCase):
    def setUp(self):
        self.p, self.pv = scene((100, 100))
        self.pv.resize(1000, 600)
        self.done = []
        self.pv.penFinished.connect(lambda paths: self.done.append(paths))
        self.pv.pen_begin()
        for at in ((300, 300), (900, 300), (900, 700)):
            mouse(self.pv, "press", at)
            mouse(self.pv, "release", at)

    def test_on_empty_space_ends_the_path_with_a_point_there(self):
        double_click(self.pv, (300, 800))
        self.assertIsNone(self.pv.pen)
        self.assertEqual([(round(n[0]), round(n[1])) for n in self.done[0][0]["nodes"]],
                         [(300, 300), (900, 300), (900, 700), (300, 800)])

    def test_on_a_point_toggles_it_and_the_drawing_goes_on(self):
        double_click(self.pv, (900, 300))
        self.assertEqual(self.done, [])
        nodes = self.pv.pen["paths"][0]["nodes"]
        self.assertEqual(len(nodes), 3)                          # no point added on top of it
        self.assertEqual(smooth(nodes), [False, True, False])
        self.assertEqual(self.pv.pen["cur"], 0)
        double_click(self.pv, (900, 300))
        self.assertEqual(smooth(self.pv.pen["paths"][0]["nodes"]), [False] * 3)

    def test_on_the_last_point_toggles_it_too(self):
        double_click(self.pv, (900, 700))
        nodes = self.pv.pen["paths"][0]["nodes"]
        self.assertEqual((len(nodes), smooth(nodes)[2]), (3, True))

    def test_on_the_first_point_closes_as_a_click_does(self):
        double_click(self.pv, (300, 300))
        self.assertEqual(len(self.done), 1)
        self.assertTrue(self.done[0][0]["closed"])
        self.assertEqual(smooth(self.done[0][0]["nodes"]), [False] * 3)


class LiveWhileDragging(unittest.TestCase):
    """The clip itself follows a node drag (the window draws it so), the project only on release."""

    def setUp(self):
        from kiasecut import library, project, workspace
        from kiasecut.ui.main_window import MainWindow
        tmp = library.norm(tempfile.mkdtemp(prefix="penlive-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        file = tmp + "/one/one.kiasecut.json"
        os.makedirs(tmp + "/one")
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, file)
        sq = [{"nodes": [[x, y, 0, 0, 0, 0] for x, y in ((220, 80), (420, 80), (420, 280), (220, 280))], "closed": True}]
        params = assets.path_params(sq)[0]
        path = assets.store(workspace.media_dir(tmp + "/one"), params)
        c = library.place_item(p, assets.item(params, path), None, 0)
        c["asset"], self.cid = params, c["id"]
        workspace.save(p, file, backup=False)
        self.win = MainWindow()
        self.addCleanup(self.win.close)
        self.addCleanup(lambda: setattr(self.win, "dirty", False))
        self.assertTrue(self.win.open_path(file))
        self.wait()
        self.win.timeline.set_selection({self.cid}, self.cid)
        self.win.refresh_inspector()
        self.win.push_view()
        self.wait()
        self.win.preview.resize(1000, 600)
        self.assertTrue(self.win.preview.pen_edit())
        self.before = copy.deepcopy(self.asset(self.win.proj))

    def wait(self, s=0.4):
        end = time.monotonic() + s
        while time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.01)

    def asset(self, level):
        return edit.find(level, self.cid)[1]["asset"]

    def drag(self):
        pv = self.win.preview
        at = pv.pen["paths"][0]["nodes"][0][:2]
        mouse(pv, "press", at)
        mouse(pv, "move", (at[0] - 80, at[1]), mods=Qt.ControlModifier)
        self.wait(0.1)
        return at

    def test_v_is_the_select_tool(self):
        """V over the preview (快速鍵 preview.select, as the tool strip's 選取) ends the pen; the key is the user's."""
        from unittest import mock
        from kiasecut import shortcuts
        pv = self.win.preview
        self.assertIsNotNone(pv.pen)
        with mock.patch.object(pv, "underMouse", return_value=True), mock.patch.object(pv, "isVisible", return_value=True), \
                mock.patch.object(pv, "_typing", return_value=False):
            act = pv._view_key(QKeyEvent(QEvent.KeyPress, Qt.Key_V, Qt.NoModifier))
            self.assertIsNotNone(act)
            act()
            self.wait(0.1)
            self.assertIsNone(pv.pen)
            try:
                shortcuts.set_changes({"preview.select": ("Shift+F6",)})
                self.assertNotEqual(pv._view_key(QKeyEvent(QEvent.KeyPress, Qt.Key_V, Qt.NoModifier)), pv.selectToolRequested.emit)
            finally:
                shortcuts.set_changes({})

    def test_the_clip_follows_and_one_edit_is_made(self):
        w, pv, before = self.win, self.win.preview, self.before
        at = self.drag()
        self.assertAlmostEqual(self.asset(w.player.worker.view)["w"], before["w"] + 80, delta=1)
        self.assertEqual(self.asset(w.proj), before)                       # (not an edit yet)
        mouse(pv, "move", (at[0] - 120, at[1]), mods=Qt.ControlModifier)
        self.wait(0.1)
        self.assertAlmostEqual(self.asset(w.player.worker.view)["w"], before["w"] + 120, delta=1)
        mouse(pv, "release", (at[0] - 120, at[1]), mods=Qt.ControlModifier)
        self.wait()
        self.assertAlmostEqual(self.asset(w.proj)["w"], before["w"] + 120, delta=1)
        self.assertAlmostEqual(self.asset(w.player.worker.view)["w"], before["w"] + 120, delta=1)

    def test_ended_in_the_middle_of_a_drag(self):
        self.drag()
        self.win.preview.pen_end()
        self.wait()
        self.assertEqual(self.asset(self.win.proj), self.before)
        self.assertEqual(self.asset(self.win.player.worker.view)["w"], self.before["w"])


class TypeKeys(unittest.TestCase):
    def test_1_to_4_set_the_kind_of_the_selected_point(self):
        _p, pv = scene((100, 100))
        pv.resize(1000, 600)
        pv.pen_begin()
        for at in ((300, 300), (600, 500), (900, 300)):
            mouse(pv, "press", at)
            mouse(pv, "release", at)
        key = lambda k, mods=Qt.NoModifier: pv.pen_key(QKeyEvent(QEvent.KeyPress, k, mods))
        node = lambda: pv.pen["paths"][0]["nodes"][2]                      # (while drawing: the last point)
        key(Qt.Key_2)()
        self.assertEqual(pentool.node_type(node()), "mirrored")
        key(Qt.Key_3)()
        self.assertEqual(pentool.node_type(node()), "aligned")
        key(Qt.Key_4)()
        self.assertEqual(node()[6:], [1.0])
        key(Qt.Key_1)()
        self.assertEqual(node()[2:], [0, 0, 0, 0])
        self.assertIsNone(key(Qt.Key_5))
        self.assertIsNone(key(Qt.Key_1, Qt.KeypadModifier))               # (the numpad moves the view)


class Booleans(unittest.TestCase):
    def test_union_subtract_and_back_to_paths(self):
        sq = lambda x0, y0, x1, y1: {"nodes": [[x0, y0, 0, 0, 0, 0], [x1, y0, 0, 0, 0, 0], [x1, y1, 0, 0, 0, 0], [x0, y1, 0, 0, 0, 0]],
                                     "closed": True}
        a, b = pentool.qpath_of_paths([sq(0, 0, 100, 100)]), pentool.qpath_of_paths([sq(50, 0, 150, 100)])
        area = lambda q: sum(abs(s["nodes"][0][0]) * 0 for s in []) or q.boundingRect().width() * q.boundingRect().height()
        u = pentool.combine("union", [a, b])
        self.assertAlmostEqual(u.boundingRect().width(), 150, delta=0.01)
        d = pentool.combine("subtract", [a, b])
        self.assertAlmostEqual(d.boundingRect().width(), 50, delta=0.01)
        paths = pentool.paths_of_qpath(d)
        self.assertEqual(len(paths), 1)
        self.assertTrue(paths[0]["closed"])
        self.assertEqual(len(paths[0]["nodes"]), 4)
        self.assertEqual(pentool.paths_of_qpath(pentool.combine("intersect", [a, pentool.qpath_of_paths([sq(500, 500, 600, 600)])])), [])


class RightClick(unittest.TestCase):
    def test_right_click_asks_for_a_menu_over_a_clip_and_over_nothing(self):
        p, pv = scene((960, 540))
        pv.resize(1000, 600)
        got = []
        pv.contextRequested.connect(lambda pos, cid: got.append(cid))
        for pt in ((960, 540), (100, 100)):
            mouse(pv, "press", pt, button=Qt.RightButton)
            mouse(pv, "release", pt, button=Qt.RightButton)
        self.assertEqual(got, ["k0", None])


class PathMask(unittest.TestCase):
    def test_path_cuts_the_other_clips_and_only_the_path_is_hidden(self):
        from test_edit import S, clip
        from kiasecut import project
        p = project.new()
        a, b = clip("a", 0, S), clip("b", 0, S)
        b["asset"] = assets.path_params([{"nodes": [[0, 0, 0, 0, 0, 0], [100, 0, 0, 0, 0, 0], [50, 80, 0, 0, 0, 0]], "closed": True}])[0]
        p["tracks"] = [{"id": "t1", "kind": "video", "name": "v", "clips": [a]}, {"id": "t2", "kind": "video", "name": "v", "clips": [b]}]
        p = project.link(p)
        out = edit.mask_by_shape(p, "b", ["a", "b"], (1920, 1080))
        self.assertEqual([c["id"] for c in out], ["a"])
        self.assertEqual((a["mask"]["kind"], a["mask"]["track_id"], a["mask"]["clip_id"]), ("track", "t2", "b"))
        self.assertTrue(b["matte_only"])
        self.assertFalse(p["tracks"][1].get("reference"))             # (the track and the rest of it are left alone)
        edit.set_matte_only(p, "b", False)
        self.assertNotIn("matte_only", b)


def pv_nodes(pv, p):
    """The nodes of clip k0 in canvas px as the tool reads them."""
    box = Box(edit.find(p, "k0")[1], 1920, 1080, 0)
    keep, pv.pen = pv.pen, {"paths": [], "cur": None, "edit": "k0", "box": box, "sel": set(), "drag": None, "hover": None}
    pv._pen_load(box)
    out = [n for sub in pv.pen["paths"] for n in sub["nodes"]]
    pv.pen = keep
    return out


if __name__ == "__main__":
    unittest.main()
