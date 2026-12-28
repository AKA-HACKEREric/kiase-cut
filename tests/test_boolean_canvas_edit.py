"""布林群組（路徑運算群組）on the canvas, as any group (test_group_canvas_edit): a click picks the boolean group, a
double-click goes in, its operands are moved / turned / sized where they show however the groups are moved, turned,
scaled or nested - and the combined outline follows; an operand that the operation hides (a subtracted shape) is still
picked (its own box, not the drawn result); Ctrl+click picks the deepest, Esc the group around; one drag is one edit
(one undo step, also on the 修圖 page of the main window)."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QEventLoop, QPointF, Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, project, render  # noqa: E402
from kiasecut.ui.preview import Preview, unlift  # noqa: E402
from test_boolean_group import shape  # noqa: E402
from test_group_canvas_edit import CTRL, click, double_click, drag, near  # noqa: E402

APP = QApplication.instance() or QApplication([])
RW, RH = 480, 270                    # (the picture rendered to see the combined outline: a quarter of the canvas)


def boolean_scene():
    """a, b, c: rectangles 300 x 200 px. inner = b minus c (c sits in b's right part: cut out, not drawn); outer = a
    united with inner. Both boolean groups are moved, turned and scaled (outer unevenly)."""
    p = project.new()
    p.update(width=1920, height=1080, fps=30, duration_us=2_000_000)
    p["tracks"] = []
    for i, (cid, col, x, y) in enumerate((("a", "#00ff00", -0.3, 0.25), ("b", "#ff0000", 0.15, -0.15),
                                          ("c", "#0000ff", 0.22, -0.15))):
        c = shape(cid, col, 300, 200, x)
        c["transform"]["y"] = y
        p["tracks"].append({"id": f"t{i}", "kind": "video", "name": "v", "clips": [c]})
    project.refresh_duration(p)
    p = project.link(p)
    inner = edit.make_group(p, p, ["b", "c"])
    edit.set_group_boolean(p, inner["id"], "subtract")
    outer = edit.make_group(p, p, [inner["id"], "a"])
    edit.set_group_boolean(p, outer["id"], "union")
    inner["transform"].update(rotation=15.0, scale=1.2)
    outer["transform"].update(x=0.05, y=-0.04, rotation=25.0, scale=0.9, scale_y=1.05, scale_link=False)
    return p, inner, outer


def apply(p, last):
    """An edit the preview reported, made in the project as the main window does (a sized shape: "multi")."""
    if last[0] == "moves":
        for cid, vals in last[1].items():
            for k, v in vals.items():
                edit.set_param(p, cid, "transform", k, v)
        return
    cid, g, vals = last
    for group, part in (vals.items() if g == "multi" else [(g, vals)]):
        for k, v in part.items():
            edit.set_param(p, cid, group, k, v)


class BooleanOnCanvas(unittest.TestCase):
    def setUp(self):
        self.p, self.inner, self.outer = boolean_scene()
        self.pv = Preview()
        self.pv.resize(960, 540)
        self.got = []
        self.pv.paramsCommitted.connect(lambda cid, g, vals: self.got.append((cid, g, dict(vals))))
        self.pv.movesCommitted.connect(lambda moves: self.got.append(("moves", moves)))
        self.show(None)

    def show(self, sel, ids=None):
        self.pv.set_scene(self.p, 0, sel, ids)

    def lifted(self, cid):
        self.show(cid)
        b = self.pv.selected_box()
        self.assertIsNotNone(b)
        return b

    def centre(self, cid):
        b = self.lifted(cid)
        return b.cmap(QPointF(b.cx, b.cy))

    def painted(self, pt):
        """Whether the rendered picture has something (not black) at canvas point pt."""
        img = render.Renderer().render(self.p, 0, RW, RH)
        c = img.pixelColor(round(pt.x() * RW / 1920), round(pt.y() * RH / 1080))
        return max(c.red(), c.green(), c.blue()) > 100

    # -- picking ---------------------------------------------------------------------------------------------------
    def test_click_picks_the_boolean_group(self):
        at = self.centre("a")
        self.show(None)
        click(self.pv, at)
        self.assertEqual(self.pv.selected_id, self.outer["id"])
        self.assertTrue(getattr(self.pv.selected_box(), "group", False))

    def test_double_click_goes_in(self):
        at = self.point_in("b", -1 / 3)                                   # (b's left part: c's box is over its right)
        self.show(None)
        double_click(self.pv, at)
        self.assertEqual(self.pv.selected_id, self.inner["id"])           # (the nested boolean group)
        double_click(self.pv, at)
        self.assertEqual(self.pv.selected_id, "b")

    def test_a_subtracted_operand_is_still_picked(self):
        """c is cut out of b (nothing of it is drawn), but it is there to be picked: by its box, inside the group."""
        for at in (self.centre("c"), self.point_in("c", 0.4)):       # (in b: cut out of it; past b: not drawn at all)
            self.assertFalse(self.painted(at))
            self.show(None)
            click(self.pv, at, CTRL)                                      # Ctrl+click: the deepest
            self.assertEqual(self.pv.selected_ids, {"c"})
        self.show("a")
        click(self.pv, at)                                                # in the entered groups: the nested boolean
        self.assertEqual(self.pv.selected_id, self.inner["id"])
        self.show("b")
        click(self.pv, at)                                                # among b's: c at once
        self.assertEqual(self.pv.selected_id, "c")

    def test_esc_goes_up(self):
        self.show("c")
        self.assertTrue(self.pv.select_parent())
        self.assertEqual(self.pv.selected_id, self.inner["id"])
        self.assertTrue(self.pv.select_parent())
        self.assertEqual(self.pv.selected_id, self.outer["id"])
        self.assertFalse(self.pv.select_parent())

    # -- dragging ------------------------------------------------------------------------------------------------
    def test_moved_operand_follows_and_the_outline_with_it(self):
        for cid in ("a", "b"):
            b = self.lifted(cid)
            self.assertIsNotNone(b.pxf)
            c0 = b.cmap(QPointF(b.cx, b.cy))
            left = self.point_in(cid, -1 / 3) - c0              # (to its left part: c, to b's right, cuts none of it)
            to = c0 + left * (230 / math.hypot(left.x(), left.y()))     # (away from c, along the operand's own x)
            self.assertFalse(self.painted(to + left), cid)        # (nothing there yet)
            n = len(self.got)
            drag(self.pv, c0, to)
            self.assertEqual(len(self.got), n + 1)                # one drag, one edit
            self.assertEqual(self.got[-1][:2], (cid, "transform"))
            apply(self.p, self.got[-1])
            near(self, self.centre(cid), to)
            self.assertTrue(self.painted(to + left), cid)         # the combined outline went along

    def point_in(self, cid, fx, fy=0.0):
        """The canvas point of operand cid at fx, fy of its width / height from its centre (it selects cid)."""
        b = self.lifted(cid)
        lb = unlift(b)
        return b.cmap(lb.xf().map(QPointF(fx * lb.bw, fy * lb.bh)))

    def test_rotate_an_operand_of_the_nested_boolean(self):
        b = self.lifted("b")
        k = self.pv._k()
        lb = unlift(b)
        rh, pv0 = b.cmap(lb.rot_handle(b.local_k(k))), b.cmap(lb.pivot_pt())
        ang = math.atan2(rh.y() - pv0.y(), rh.x() - pv0.x()) - math.radians(52)
        to = pv0 + QPointF(math.cos(ang), math.sin(ang)) * 260
        drag(self.pv, rh, to, mods=Qt.NoModifier)
        self.assertEqual(self.got[-1][:2], ("b", "transform"))
        self.assertEqual(len(self.got), 1)
        apply(self.p, self.got[-1])
        b = self.lifted("b")
        lb = unlift(b)
        rh, pv1 = b.cmap(lb.rot_handle(b.local_k(k))), b.cmap(lb.pivot_pt())
        near(self, pv1, pv0)
        self.assertAlmostEqual(math.degrees(math.atan2(rh.y() - pv1.y(), rh.x() - pv1.x())),
                               math.degrees(math.atan2(to.y() - pv1.y(), to.x() - pv1.x())), delta=0.2)

    def test_size_an_operand_by_its_corner(self):
        """A shape operand is sized (its 寬 / 高), not scaled: the corner still lands where the mouse went."""
        b = self.lifted("a")
        pts = b.corners()
        corner, opposite = pts[2], pts[0]
        to = opposite + (corner - opposite) * 1.3
        drag(self.pv, corner, to)
        self.assertEqual(self.got[-1][:2], ("a", "multi"))
        self.assertEqual(len(self.got), 1)
        apply(self.p, self.got[-1])
        pts = self.lifted("a").corners()
        near(self, pts[2], to)
        near(self, pts[0], opposite)

    def test_operand_handles_on_the_operand(self):
        b = self.lifted("c")
        pts = b.corners()
        hs = {(sx, sy): b.cmap(pt) for sx, sy, pt in unlift(b).handles()}
        near(self, hs[(0, 1)], (pts[2] + pts[3]) / 2, 0.01)
        near(self, hs[(1, 1)], pts[2], 0.01)


def screen_drag(pv, a, b, steps=6):
    """As a real mouse: the screen points of canvas points a and b are taken once, at the press (the view may follow the
    drag after that), with their places on the screen (the preview is not at its top left in the window); Ctrl held while
    moving: no snapping."""
    from PySide6.QtGui import QMouseEvent
    r = pv._rect()
    w = lambda pt: QPointF(r.x() + pt.x() / pv.W * r.width(), r.y() + pt.y() / pv.H * r.height())    # noqa: E731
    g = lambda q: QPointF(pv.mapToGlobal(q))                         # noqa: E731  (the endless drag reads the screen's)
    wa, wb = w(a), w(b)
    pv.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, wa, g(wa), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    for i in range(1, steps + 1):
        q = wa + (wb - wa) * (i / steps)
        pv.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, q, g(q), Qt.NoButton, Qt.LeftButton, CTRL))
    pv.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, wb, g(wb), Qt.LeftButton, Qt.NoButton, CTRL))


def run_for(seconds):
    loop = QEventLoop()
    QTimer.singleShot(round(seconds * 1000), loop.quit)
    loop.exec()


class RetouchPage(unittest.TestCase):
    def test_boolean_operand_dragged_on_the_retouch_page_is_one_undo_step(self):
        """The 修圖 page (main window): click, double-click into the boolean groups, drag an operand: it follows the mouse,
        and one 復原 puts it back."""
        from kiasecut.ui.main_window import MainWindow
        win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        win.resize(1500, 950)
        win.show()
        p, inner, outer = boolean_scene()
        # (in a picture: what has time can only be looked at on that page)
        p["compounds"]["pic"] = {"name": "pic", "width": p["width"], "height": p["height"], "duration_us": 1, "static": True, "tracks": p["tracks"][:]}
        p["tracks"][:] = [{"id": "empty", "kind": "video", "name": "", "clips": []}]
        win.set_project(project.link(p))
        win.set_retouch_page(True)
        win.open_in_tab("pic")
        run_for(0.3)
        pv = win.preview
        pv.set_scene(win.view(), win.pos, "a")
        b = pv.selected_box()
        start = b.cmap(QPointF(b.cx, b.cy))
        x0 = edit.find(win.container(), "a")[1]["transform"]["x"]
        pv.set_scene(win.view(), win.pos, None)
        click(pv, start)
        run_for(0.1)
        self.assertEqual(pv.selected_id, edit.find(win.container(), outer["id"])[1]["id"])
        double_click(pv, start)                                         # (a is right in outer: one level in)
        run_for(0.1)
        self.assertEqual(pv.selected_id, "a")
        to = start + QPointF(90.0, -70.0)
        screen_drag(pv, start, to)
        run_for(0.2)
        b = next(bx for bx in pv.visible_boxes() if bx.clip["id"] == "a")
        near(self, b.cmap(QPointF(b.cx, b.cy)), to)                       # (canvas px: where the mouse went on it)
        win.do_undo()
        run_for(0.1)
        self.assertAlmostEqual(edit.find(win.container(), "a")[1]["transform"]["x"], x0)
        self.assertTrue(win.retouch_open)


if __name__ == "__main__":
    unittest.main()
