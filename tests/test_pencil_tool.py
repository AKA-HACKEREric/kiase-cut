"""The pencil tool: the fit (pure geometry), drawing on the preview, closing, groups, Esc, and its buttons / keys in both programs."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402

from test_align_space import APP, scene  # noqa: E402,F401
from test_group_canvas_edit import Scene  # noqa: E402
from test_pen_tool import mouse  # noqa: E402
from kiasecut import shortcuts  # noqa: E402
from kiasecut.ui import pencil  # noqa: E402
from kiasedesign.app import make_app  # noqa: E402

# KiaseDesign's look (style, palette, style sheet) once, before any window exists, as the program and the other kdesign tests do.
# Given in Design's setUp it changed the app's style under the windows of the tests before it (Cut's MainWindow: closed, not yet
# deleted, its player thread still running), and now and then that crashed in look.apply (a segmentation fault, CI run #254).
make_app()


def segs_of(path):
    """The Bézier segments [p0, c1, c2, p3] of a fitted path (closed: with the one back to the start)."""
    n = path["nodes"]
    pairs = list(zip(n, n[1:] + ([n[0]] if path["closed"] else [])))
    return [[(a[0], a[1]), (a[0] + a[4], a[1] + a[5]), (b[0] + b[2], b[1] + b[3]), (b[0], b[1])] for a, b in pairs]


def samples(path, per=40):
    return [pencil._bez(s, i / per) for s in segs_of(path) for i in range(per + 1)]


def farthest_from(points, path):
    """How far the farthest of points is from the fitted curve."""
    curve = samples(path, 80)
    return max(min(math.hypot(p[0] - q[0], p[1] - q[1]) for q in curve) for p in points)


def wavy(n=300):
    return [(100 + 800 * t, 400 + 150 * math.sin(t * 2 * math.pi * 1.5)) for t in (i / n for i in range(n + 1))]


def circle(n=200, r=200, cx=500, cy=500):
    return [(cx + r * math.cos(2 * math.pi * (i / n + 0.05)), cy + r * math.sin(2 * math.pi * (i / n + 0.05))) for i in range(n + 1)]


class Fit(unittest.TestCase):
    def test_a_wavy_line_becomes_few_smooth_nodes_that_follow_it(self):
        pts = wavy()
        got = pencil.fit_path(pts, 1.0)
        self.assertFalse(got["closed"])
        self.assertLessEqual(len(got["nodes"]), 14)
        self.assertGreaterEqual(len(got["nodes"]), 3)
        self.assertLess(farthest_from(pts, got), pencil.FIT_PX * 1.5)
        for n in got["nodes"]:
            self.assertEqual(len(n), 6)

    def test_a_straight_line_is_two_nodes(self):
        got = pencil.fit_path([(i * 5.0, 100 + i * 2.0) for i in range(100)], 1.0)
        self.assertEqual(len(got["nodes"]), 2)

    def test_a_corner_stays_a_corner(self):
        pts = [(i * 4.0, 0.0) for i in range(60)] + [(236.0, i * 4.0) for i in range(1, 60)]      # an L
        got = pencil.fit_path(pts, 1.0)
        self.assertFalse(got["closed"])
        corner = min(got["nodes"], key=lambda n: math.hypot(n[0] - 236, n[1]))
        self.assertLess(math.hypot(corner[0] - 236, corner[1]), 4)
        self.assertLess(farthest_from(pts, got), pencil.FIT_PX * 1.5)

    def test_tolerance_follows_the_zoom(self):
        pts = [(x, y + (3 if i % 2 else -3)) for i, (x, y) in enumerate(wavy(400))]            # a shaky hand
        near = pencil.fit_path(pts, 0.25)            # (zoomed in: the shake is much more than 3 screen px)
        far = pencil.fit_path(pts, 4.0)              # (zoomed out: it is less than a screen px)
        self.assertGreater(len(near["nodes"]), len(far["nodes"]))

    def test_a_click_is_nothing(self):
        self.assertIsNone(pencil.fit_path([(10, 10), (10.5, 10.2), (10, 10)], 1.0))
        self.assertIsNone(pencil.fit_path([(10, 10)], 1.0))

    def test_an_end_near_the_start_closes_it(self):
        got = pencil.fit_path(circle(), 1.0)
        self.assertTrue(got["closed"])
        self.assertGreaterEqual(len(got["nodes"]), 3)
        self.assertLess(farthest_from(circle(), got), pencil.FIT_PX * 2)
        for x, y in samples(got):                                   # (a circle: every sample about r from its centre)
            self.assertAlmostEqual(math.hypot(x - 500, y - 500), 200, delta=8)

    def test_an_end_far_from_the_start_stays_open(self):
        self.assertFalse(pencil.fit_path(circle(200)[:150], 1.0)["closed"])

    def test_closing_distance_is_screen_px(self):
        pts = circle()[:-1]                                           # (its end is ~6 canvas px from the start)
        self.assertTrue(pencil.fit_path(pts, 1.0)["closed"])           # (within 12 screen px)
        self.assertFalse(pencil.fit_path(pts, 0.1)["closed"])          # (zoomed in 10x: 60 screen px apart)

    def test_alt_leaves_it_open(self):
        self.assertFalse(pencil.fit_path(circle(), 1.0, closing=False)["closed"])

    def test_a_tiny_scribble_does_not_close(self):
        pts = [(100 + 3 * math.cos(i / 3), 100 + 3 * math.sin(i / 3)) for i in range(30)] + [(130, 130)]
        got = pencil.fit_path(pts, 1.0)
        self.assertTrue(got is None or not got["closed"])


class Drawing(unittest.TestCase):
    def setUp(self):
        self.p, self.pv = scene((100, 100))
        self.pv.resize(1000, 600)
        self.pv.show()
        self.done, self.into, self.toggles = [], [], []
        self.pv.pencilFinished.connect(self.done.append)
        self.pv.pencilFinishedIn.connect(lambda paths, gid: self.into.append((paths, gid)))
        self.pv.pencilToggled.connect(self.toggles.append)
        self.addCleanup(self.pv.close)

    def stroke(self, pts, mods=Qt.NoModifier):
        mouse(self.pv, "press", pts[0])
        for p in pts[1:-1]:
            mouse(self.pv, "move", p, mods=mods)
        mouse(self.pv, "release", pts[-1], mods=mods)

    def test_a_stroke_makes_a_smooth_path_and_the_tool_stays_on(self):
        self.assertTrue(self.pv.pencil_begin())
        self.assertEqual(self.toggles, [True])
        pts = wavy(100)
        self.stroke(pts)
        self.assertEqual(len(self.done), 1)
        path = self.done[0][0]
        self.assertLess(len(path["nodes"]), 12)
        self.assertLess(farthest_from(pts, path), 8 * self.pv._k())
        self.assertIsNotNone(self.pv.pencil)
        self.stroke([(200 + i * 5, 800) for i in range(30)])        # (and the next one)
        self.assertEqual(len(self.done), 2)

    def test_the_line_is_shown_while_it_is_drawn(self):
        self.pv.pencil_begin()
        pts = wavy(30)
        mouse(self.pv, "press", pts[0])
        for p in pts[1:15]:
            mouse(self.pv, "move", p)
        self.assertGreater(len(self.pv.pencil["pts"]), 10)
        self.assertEqual(self.done, [])
        self.assertFalse(self.pv.grab().isNull())                   # (it paints without trouble)
        mouse(self.pv, "release", pts[15])
        self.assertIsNone(self.pv.pencil["pts"])

    def test_a_loop_closes_and_alt_keeps_it_open(self):
        self.pv.pencil_begin()
        loop = circle(80, 200, 600, 700)
        self.stroke(loop)
        self.assertTrue(self.done[0][0]["closed"])
        self.stroke(loop[:-1] + [loop[-1]], Qt.AltModifier)
        self.assertFalse(self.done[1][0]["closed"])

    def test_a_click_draws_nothing(self):
        self.pv.pencil_begin()
        mouse(self.pv, "press", (500, 500))
        mouse(self.pv, "release", (500, 500))
        self.assertEqual(self.done, [])

    def test_nothing_snaps_with_or_without_ctrl(self):
        self.pv.pencil_begin()
        pts = [(300 + i * 4, 198 + 0.01 * i) for i in range(60)]     # (a line 4 px from another clip's edge: a pen point would snap)
        self.stroke(pts, Qt.ControlModifier)
        self.assertTrue(all(abs(n[1] - 198) < 1.5 for n in self.done[0][0]["nodes"]))
        self.stroke(pts)
        self.assertTrue(all(abs(n[1] - 198) < 1.5 for n in self.done[1][0]["nodes"]))

    def test_esc_throws_the_stroke_away_then_ends_the_tool(self):
        self.pv.pencil_begin()
        mouse(self.pv, "press", (300, 300))
        mouse(self.pv, "move", (400, 350))
        self.pv.pencil_key(QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))()
        self.assertIsNone(self.pv.pencil["pts"])
        mouse(self.pv, "release", (500, 400))                       # (the release after Esc draws nothing)
        self.assertEqual(self.done, [])
        self.pv.pencil_key(QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))()
        self.assertIsNone(self.pv.pencil)
        self.assertEqual(self.toggles, [True, False])

    def test_the_key_and_the_pen_giving_way_to_each_other(self):
        self.assertTrue(shortcuts.matches("preview.pencil", Qt.Key_P, Qt.ShiftModifier))
        self.assertFalse(shortcuts.matches("preview.pencil", Qt.Key_P, Qt.NoModifier))
        self.assertFalse(shortcuts.matches("preview.pen", Qt.Key_P, Qt.ShiftModifier))
        self.assertTrue(self.pv.pen_begin())
        self.assertTrue(self.pv.pencil_begin())
        self.assertIsNone(self.pv.pen)
        self.assertIsNotNone(self.pv.pencil)
        self.assertTrue(self.pv.pen_begin())
        self.assertIsNone(self.pv.pencil)
        self.pv.pen_end()

    def test_shape_tool_ends_the_pencil(self):
        self.pv.pencil_begin()
        self.pv.shape_begin("shape.rect")
        self.assertIsNone(self.pv.pencil)
        self.pv.shape_end()


class InGroup(Scene):
    def test_a_stroke_in_an_entered_group_goes_into_it(self):
        into, plain = [], []
        self.pv.resize(1000, 600)
        self.pv.pencilFinishedIn.connect(lambda paths, gid: into.append((paths, gid)))
        self.pv.pencilFinished.connect(plain.append)
        self.show("b")
        self.assertTrue(self.pv.pencil_begin())
        pts = [(600 + 3 * i, 400 + 120 * math.sin(i / 12)) for i in range(60)]
        mouse(self.pv, "press", pts[0])
        for p in pts[1:-1]:
            mouse(self.pv, "move", p)
        mouse(self.pv, "release", pts[-1])
        self.assertEqual(plain, [])
        paths, gid = into[0]
        self.assertEqual(gid, self.inner["id"])
        xf = self.pv._find_box("b")[1]                              # (the group's canvas -> the preview's)
        first = paths[0]["nodes"][0]
        got = xf.map(QPointF(first[0], first[1]))
        self.assertAlmostEqual(got.x(), pts[0][0], delta=0.5)
        self.assertAlmostEqual(got.y(), pts[0][1], delta=0.5)


class Design(unittest.TestCase):
    def setUp(self):
        from kiasedesign import document, shots
        from kiasedesign.window import DesignWindow
        self.shots = shots
        self.w = DesignWindow(*document.demo())
        self.w.show()
        shots.settle(10)
        self.w.fit_all()
        shots.settle()
        self.addCleanup(self.close)

    def close(self):
        self.w.shutdown()
        self.w.close()
        self.w.deleteLater()
        self.shots.settle()

    def layers(self):
        from kiasecut import project
        return len(list(project.walk_clips(self.w.session.level()["tracks"])))

    def test_the_card_has_the_pencil_with_its_key(self):
        from kiasedesign import prefs, toolcard
        self.assertTrue(toolcard.TOOLS["pencil"][4])
        self.assertEqual(toolcard.TOOLS["pencil"][2], "Shift+P")
        self.assertIn("design.tool.pencil", [c[0] for c in prefs.COMMANDS])
        self.assertEqual([k for c in prefs.COMMANDS for k in c[2]].count("Shift+P"), 1)

    def test_draw_a_path_layer_and_stay_on_the_pencil(self):
        w = self.w
        w.key_tool("pencil")
        self.assertEqual(w.tool, "pencil")
        self.assertIsNotNone(w.preview.pencil)
        before = self.layers()
        pv = w.preview
        pts = [(900 + 4 * i, 700 + 80 * math.sin(i / 8)) for i in range(60)]
        mouse(pv, "press", pts[0])
        for p in pts[1:-1]:
            mouse(pv, "move", p)
        mouse(pv, "release", pts[-1])
        self.shots.settle()
        self.assertEqual(self.layers(), before + 1)
        new = w.session.clip(w.session.primary)
        self.assertEqual(new["asset"]["family"], "path")
        self.assertEqual(w.tool, "pencil")
        w.set_tool("select")
        self.assertIsNone(pv.pencil)

    def draw_in_group(self, tool, begin):
        from kiasecut import edit, project
        w = self.w
        lvl = w.session.level()
        star = next(c for c in project.walk_clips(lvl["tracks"]) if project.clip_name(c) == "Star")
        group = edit.layer_parent(lvl, star["id"])
        self.assertIsNotNone(group)
        w.session.select({star["id"]}, star["id"])
        self.shots.settle()
        before = self.layers()
        begin()
        pv = w.preview
        if tool == "pencil":
            pts = [(900 + 4 * i, 700 + 80 * math.sin(i / 8)) for i in range(60)]
            mouse(pv, "press", pts[0])
            for p in pts[1:-1]:
                mouse(pv, "move", p)
            mouse(pv, "release", pts[-1])
        else:
            for p in ((900, 700), (1100, 720), (1000, 900)):
                mouse(pv, "press", p)
                mouse(pv, "release", p)
            pv.pen_key(QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier))()
        self.shots.settle()
        self.assertEqual(self.layers(), before + 1)
        new = w.session.clip(w.session.primary)
        self.assertEqual(new["asset"]["family"], "path")
        self.assertEqual(edit.layer_parent(w.session.level(), new["id"]), group)

    def test_the_pencil_in_an_entered_group_draws_into_it(self):
        self.draw_in_group("pencil", lambda: self.w.set_tool("pencil"))

    def test_the_pen_in_an_entered_group_draws_into_it(self):
        self.draw_in_group("pen", lambda: self.w.set_tool("pen"))

    def test_switching_tool_ends_the_pencil(self):
        w = self.w
        w.set_tool("pencil")
        w.set_tool("pen")
        self.assertIsNone(w.preview.pencil)
        self.assertIsNotNone(w.preview.pen)
        w.set_tool("pencil")
        self.assertIsNone(w.preview.pen)
        w.preview.pencil_end()
        self.assertEqual(w.tool, "select")


class Cut(unittest.TestCase):
    """KiaseCut's own window: the button, the tool strip and the clip a stroke makes."""

    def wait(self, sec=0.4):
        import time
        end = time.monotonic() + sec
        while time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.01)

    def test_button_strip_and_clip(self):
        import shutil
        import tempfile
        from PySide6.QtCore import QSettings
        QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tempfile.mkdtemp())
        QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp())
        from kiasecut import library, project, workspace
        from kiasecut.ui.main_window import MainWindow
        tmp = library.norm(tempfile.mkdtemp(prefix="pencil-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        file = tmp + "/one/one.kiasecut.json"
        os.makedirs(tmp + "/one")
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, file)
        workspace.save(p, file, backup=False)
        w = MainWindow()
        self.addCleanup(w.close)
        self.addCleanup(lambda: setattr(w, "dirty", False))
        self.assertTrue(w.open_path(file))
        self.wait()
        w.preview.resize(1000, 600)
        self.assertIn("pencil", w.tool_strip.buttons)
        w.pencil_btn.click()
        self.assertIsNotNone(w.preview.pencil)
        self.assertTrue(w.tool_strip.buttons["pencil"].isChecked())
        self.assertFalse(w.tool_strip.buttons["select"].isChecked())
        before = len(list(project.walk_clips(w.proj["tracks"])))
        pts = [(100 + 4 * i, 180 + 60 * math.sin(i / 8)) for i in range(60)]
        mouse(w.preview, "press", pts[0])
        for q in pts[1:-1]:
            mouse(w.preview, "move", q)
        mouse(w.preview, "release", pts[-1])
        self.wait()
        clips = list(project.walk_clips(w.proj["tracks"]))
        self.assertEqual(len(clips), before + 1)
        self.assertEqual(clips[-1]["asset"]["family"], "path")
        self.assertIsNotNone(w.preview.pencil)                      # (and the tool stays on)
        w.pen_btn.click()                                           # (the pen takes over)
        self.assertIsNone(w.preview.pencil)
        self.assertFalse(w.pencil_btn.isChecked())
        w.pencil_btn.click()
        self.assertFalse(w.pen_btn.isChecked())
        w.select_tool()
        self.assertIsNone(w.preview.pencil)
        self.assertFalse(w.pencil_btn.isChecked())


if __name__ == "__main__":
    unittest.main()
