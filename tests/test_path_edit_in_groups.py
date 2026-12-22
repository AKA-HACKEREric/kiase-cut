"""Paths edited on the canvas inside groups, as in Figma / Lunacy - however the groups are moved, turned, scaled (unevenly,
so a turned clip in them is sheared) or nested, boolean groups (路徑運算) included:

- the pen draws a new path into the group the selection is in, its points where the mouse put them;
- a path clip's points and handles follow the mouse (within 1 px on the screen), points are added on a segment, taken out
  (Delete) and made corner / smooth (Alt+click); its paths are stored in the clip's own frame; one drag is one edit;
- an operand of a boolean group drawn while its points are dragged: the combined result goes along;
- 轉成路徑 of a clip inside such groups looks the same (and stays where it was among the group's clips);
- a 路徑 mask is drawn on such a clip where it shows; the words of a text clip inside them are typed where they show."""
import copy
import math
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_PREVIEW_GL", "0")

from PySide6.QtCore import QSettings  # noqa: E402
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tempfile.mkdtemp())      # (the window's settings: not the user's)
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp())

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, curves, edit, masks, project, render  # noqa: E402
from kiasecut.ui import pentool  # noqa: E402
from kiasecut.ui.preview import Preview  # noqa: E402
from test_boolean_group import shape  # noqa: E402
from test_edit import S, clip  # noqa: E402
from test_group_canvas_edit import CTRL, Scene, click, double_click, near  # noqa: E402

APP = QApplication.instance() or QApplication([])
W, H = 1920, 1080
RW, RH = 960, 540                    # (the picture rendered to look at what is drawn: half the canvas)
ALT = Qt.AltModifier

# a closed path of 4 points (one with handles, smooth), 360 x 300 px, its own coordinates
PATH = [{"nodes": [[0, 0, 0, 0, 0, 0], [360, 0, 0, 0, 0, 0], [360, 300, 0, 0, 0, 0], [0, 300, 0, -110, 0, 110]],
         "closed": True}]


def path_clip(cid, color, x, y, paths=PATH):
    c = clip(cid, 0, 2 * S)
    params = assets.path_params(copy.deepcopy(paths), color)[0]
    c["asset"], c["media"] = params, {"path": "/none.svg", "width": params["w"], "height": params["h"]}
    c["transform"].update(x=x, y=y)
    return c


def scene():
    """p (a path), c (a rectangle over p's right edge, cut out of it): inner = p minus c, turned and scaled; outer = inner
    united with a (a rectangle), moved, turned and scaled unevenly - p is sheared on the screen."""
    pr = project.new()
    pr.update(width=W, height=H, fps=30, duration_us=2 * S)
    c = shape("c", "#0000ff", 160, 160, 0.17)
    c["transform"]["y"] = -0.05
    a = shape("a", "#00ff00", 300, 200, -0.45)
    a["transform"]["y"] = 0.3
    pr["tracks"] = [{"id": "t0", "kind": "video", "name": "v", "clips": [path_clip("p", "#ff0000", 0.0, -0.05)]},
                    {"id": "t1", "kind": "video", "name": "v", "clips": [c]},
                    {"id": "t2", "kind": "video", "name": "v", "clips": [a]}]
    project.refresh_duration(pr)
    pr = project.link(pr)
    inner = edit.make_group(pr, pr, ["p", "c"])
    edit.set_group_boolean(pr, inner["id"], "subtract")
    outer = edit.make_group(pr, pr, [inner["id"], "a"])
    edit.set_group_boolean(pr, outer["id"], "union")
    inner["transform"].update(rotation=18.0, scale=1.15)
    outer["transform"].update(x=0.06, y=-0.03, rotation=27.0, scale=0.85, scale_y=1.2, scale_link=False)
    return pr, inner, outer


def apply(pr, last):
    """An edit the preview reported, made in the project as the main window does."""
    cid, g, vals = last
    for group, part in (vals.items() if g == "multi" else [(g, vals)]):
        for k, v in part.items():
            edit.set_param(pr, cid, group, k, v)


def mouse(pv, kind, pt, mods=Qt.NoModifier, button=Qt.LeftButton):
    """A mouse event at canvas point pt, with its place on the screen (mapToGlobal: what a wrapping drag reads)."""
    r = pv._rect()
    w = QPointF(r.x() + pt.x() / pv.W * r.width(), r.y() + pt.y() / pv.H * r.height())
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease,
         "double": QEvent.MouseButtonDblClick}[kind]
    e = QMouseEvent(t, w, QPointF(pv.mapToGlobal(w)), Qt.NoButton if kind == "move" else button,
                    Qt.NoButton if kind == "release" else button, mods)
    {"press": pv.mousePressEvent, "move": pv.mouseMoveEvent, "release": pv.mouseReleaseEvent,
     "double": pv.mouseDoubleClickEvent}[kind](e)


def drag(pv, a, b, steps=6, press=Qt.NoModifier):
    """Press at a, move to b in steps (Ctrl held while moving: no snapping), let go there."""
    mouse(pv, "press", a, press)
    for i in range(1, steps + 1):
        mouse(pv, "move", a + (b - a) * (i / steps), CTRL)
    mouse(pv, "release", b, CTRL)


def key(pv, k, mods=Qt.NoModifier):
    """Key k while the pen tool is on (what the preview's keys do then: pen_key)."""
    act = pv.pen_key(QKeyEvent(QEvent.KeyPress, k, mods))
    assert act is not None, k
    act()


def painted(pr, pt, colour=None):
    """Whether the CPU-rendered picture has something (not black) at canvas point pt (colour: that channel, "r" / "g" / "b")."""
    img = render.Renderer().render(pr, 0, RW, RH)
    c = img.pixelColor(round(pt.x() * RW / W), round(pt.y() * RH / H))
    if colour is not None:
        return {"r": c.red(), "g": c.green(), "b": c.blue()}[colour] > 100
    return max(c.red(), c.green(), c.blue()) > 100


class InGroups(unittest.TestCase):
    def setUp(self):
        self.p, self.inner, self.outer = scene()
        self.pv = Preview()
        self.pv.resize(960, 540)
        self.pv.show()
        self.got, self.live, self.drawn = [], [], []
        self.pv.paramsCommitted.connect(lambda cid, g, vals: self.got.append((cid, g, copy.deepcopy(vals))))
        self.pv.paramsLive.connect(lambda cid, g, vals: self.live.append((cid, g, copy.deepcopy(vals))))
        self.pv.penFinishedIn.connect(lambda paths, gid: self.drawn.append((paths, gid)))
        self.pv.penFinished.connect(lambda paths: self.drawn.append((paths, None)))
        self.show(None)

    def tearDown(self):
        self.pv.close()

    def show(self, sel, ids=None):
        self.pv.set_scene(self.p, 0, sel, ids)

    def box(self, cid):
        self.show(cid)
        b = self.pv.selected_box()
        self.assertIsNotNone(b)
        return b

    def nodes(self, cid="p"):
        """[(point, in handle's end, out handle's end)] of clip cid's nodes on the canvas (where they show), from the project."""
        b = self.box(cid)
        q = assets.at(b.clip["asset"], b.t)
        w, h = q["w"], q["h"]
        to = lambda x, y: b.cmap(b.xf().map(QPointF((x - 0.5) * w, (y - 0.5) * h)))       # noqa: E731 (#3's own mapping)
        return [(to(n[0], n[1]), to(n[0] + n[2], n[1] + n[3]), to(n[0] + n[4], n[1] + n[5]))
                for sub in q["paths"] for n in sub["nodes"]]

    def edit_path(self, cid="p"):
        """Double-click on the path clip (selected inside the groups): its nodes open on the canvas."""
        pts = [n[0] for n in self.nodes(cid)]
        inside = (pts[0] * 3 + pts[1] + pts[2] * 3 + pts[3] * 3) / 10           # (on the path, left of c's cut)
        self.show(cid)
        for kind in ("press", "release", "double", "release"):
            mouse(self.pv, kind, inside)
        self.assertIsNotNone(self.pv.pen)
        self.assertEqual(self.pv.pen["edit"], cid)
        self.got.clear()

    def commit(self):
        self.assertEqual(len(self.got), 1)                                       # one drag / click: one edit (one undo step)
        self.assertEqual(self.got[-1][:2], ("p", "multi"))
        apply(self.p, self.got[-1])
        self.got.clear()

    # -- the scene ---------------------------------------------------------------------------------------------------
    def test_the_path_is_sheared_on_the_screen(self):
        b = self.box("p")
        self.assertIsNotNone(b.pxf)
        pts = [n[0] for n in self.nodes()]
        e1, e2 = pts[1] - pts[0], pts[3] - pts[0]
        cos = (e1.x() * e2.x() + e1.y() * e2.y()) / math.hypot(e1.x(), e1.y()) / math.hypot(e2.x(), e2.y())
        self.assertGreater(abs(cos), 0.05)                                       # (its corners no longer square)

    # -- nodes and handles ---------------------------------------------------------------------------------------
    def test_the_nodes_are_where_the_path_shows(self):
        self.edit_path()
        shown = [QPointF(n[0], n[1]) for sub in self.pv.pen["paths"] for n in sub["nodes"]]
        for got, want in zip(shown, self.nodes()):
            near(self, got, want[0], 0.01)
        n = self.pv.pen["paths"][0]["nodes"][3]
        near(self, QPointF(n[0] + n[4], n[1] + n[5]), self.nodes()[3][2], 0.01)      # (a handle: drawn at its end on the screen)

    def test_drag_a_point(self):
        self.edit_path()
        for i, by in ((0, QPointF(-70.0, -40.0)), (2, QPointF(55.0, 80.0))):
            p0 = self.nodes()[i][0]
            self.show("p")
            drag(self.pv, p0, p0 + by)
            self.commit()
            got = self.nodes()
            near(self, got[i][0], p0 + by)
            self.assertEqual(len(got), 4)

    def test_drag_a_handle_and_its_twin_stays_in_line(self):
        self.edit_path()
        _pt, _hin, hout = self.nodes()[3]
        to = hout + QPointF(90.0, -35.0)
        self.show("p")
        drag(self.pv, hout, to)
        self.commit()
        pt, hin, hout = self.nodes()[3]
        near(self, hout, to)
        a, b = hout - pt, hin - pt                                              # (smooth: the other handle in line, on the screen)
        self.assertLess(abs(a.x() * b.y() - a.y() * b.x()) / math.hypot(a.x(), a.y()) / math.hypot(b.x(), b.y()), 1e-3)
        self.assertLess(a.x() * b.x() + a.y() * b.y(), 0)

    def test_stored_in_the_clip_own_frame(self):
        """After a drag the stored nodes are 0 - 1 across the clip's own frame and the frame fits them."""
        self.edit_path()
        p0 = self.nodes()[1][0]
        self.show("p")
        drag(self.pv, p0, p0 + QPointF(120.0, -60.0))
        vals = self.got[-1][2]
        self.commit()
        sub = vals["asset"]["paths"][0]
        ns = sub["nodes"]
        pts = [q for i, j in pentool.pairs(ns, sub["closed"]) for q in assets.bezier_points(ns[i], ns[j])]
        self.assertAlmostEqual(min(q[0] for q in pts), 0.0, delta=0.02)
        self.assertAlmostEqual(max(q[0] for q in pts), 1.0, delta=0.02)
        self.assertAlmostEqual(min(q[1] for q in pts), 0.0, delta=0.02)
        self.assertAlmostEqual(max(q[1] for q in pts), 1.0, delta=0.02)
        # (its frame is a's own: unturned, unscaled by its groups - as wide as the path is along its own x)
        tf = edit.find(self.p, "p")[1]["transform"]
        self.assertEqual((tf.get("rotation", 0.0), tf.get("scale", 1.0)), (0.0, 1.0))

    def test_add_a_point_on_a_segment(self):
        self.edit_path()
        before = self.nodes()
        a, b = before[0][0], before[1][0]                                        # (the straight top edge)
        at = a + (b - a) * 0.3
        self.show("p")
        click(self.pv, at)
        self.commit()
        after = self.nodes()
        self.assertEqual(len(after), 5)
        near(self, after[1][0], at)
        for i, j in ((0, 0), (1, 2), (2, 3), (3, 4)):                           # (the others stay where they were)
            near(self, after[j][0], before[i][0], 0.05)

    def test_delete_a_point(self):
        self.edit_path()
        before = self.nodes()
        self.show("p")
        click(self.pv, before[1][0])
        self.assertEqual(self.pv.pen["sel"], {(0, 1)})
        self.assertEqual(self.got, [])
        key(self.pv, Qt.Key_Delete)
        self.commit()
        after = self.nodes()
        self.assertEqual(len(after), 3)
        for i, j in ((0, 0), (2, 1), (3, 2)):
            near(self, after[j][0], before[i][0])

    def test_corner_and_smooth(self):
        self.edit_path()
        pt = self.nodes()[3][0]
        self.show("p")
        click(self.pv, pt, ALT)                                                  # smooth -> corner
        self.commit()
        self.assertEqual(edit.find(self.p, "p")[1]["asset"]["paths"][0]["nodes"][3][2:6], [0, 0, 0, 0])
        self.show("p")
        click(self.pv, self.nodes()[1][0], ALT)                                  # corner -> smooth (自動)
        self.commit()
        n = edit.find(self.p, "p")[1]["asset"]["paths"][0]["nodes"][1]
        self.assertTrue(pentool.is_smooth(n))
        near(self, self.nodes()[3][0], pt)

    def test_a_press_on_the_path_itself_is_not_on_another_clip(self):
        """Its groups are under the mouse too (by this clip): they are not another clip to pick. A click there is a
        click on nothing, as on a path of no group (the tool ends, the path stays selected)."""
        self.edit_path()
        pts = [n[0] for n in self.nodes()]
        inside = (pts[0] * 3 + pts[1] + pts[2] * 3 + pts[3] * 3) / 10
        self.show("p")
        self.assertIsNone(self.pv._pen_other_at(inside))
        click(self.pv, inside)
        self.assertEqual(self.pv.selected_id, "p")
        a = self.box("a")
        self.edit_path()
        self.show("p")
        click(self.pv, a.cmap(QPointF(a.cx, a.cy)))
        self.assertIsNone(self.pv.pen)                                           # (a: another clip, picked)
        self.assertEqual(self.pv.selected_id, "a")

    def test_live_boolean_result(self):
        """While a point of p is dragged out past where anything is drawn, the combined outline (p minus c, with a)
        follows: the live values drawn (CPU) paint there; the project is not changed until the release."""
        self.edit_path()
        p0 = self.nodes()[0][0]
        far = p0 + (p0 - self.nodes()[2][0]) * 0.25
        self.assertFalse(painted(self.p, far))
        before = copy.deepcopy(edit.find(self.p, "p")[1]["asset"])
        self.show("p")
        mouse(self.pv, "press", p0)
        for i in range(1, 7):
            mouse(self.pv, "move", p0 + (far - p0) * (i / 6), CTRL)
        end = time.monotonic() + 0.2                    # (the clip follows a drag at most every LIVE_MS: the last move's comes then)
        while time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.01)
        self.assertTrue(self.live)
        shown = copy.deepcopy(self.p)
        apply(shown, self.live[-1])
        self.assertEqual(edit.find(self.p, "p")[1]["asset"], before)          # (not an edit yet)
        mid = p0 + (far - p0) * 0.85
        self.assertTrue(painted(shown, mid, "r"))
        got = render.boolean_path(render.group_content(edit.find(shown, self.outer["id"])[1], W, H), 0, W, H)
        self.assertIsNotNone(got)                                                # (what the GPU path draws: the same path)
        mouse(self.pv, "release", far, CTRL)
        self.commit()
        self.assertTrue(painted(self.p, mid, "r"))

    def test_c_cut_follows_a_drag_of_the_cut_edge(self):
        """The right edge of p is under c (cut away); dragged left past c's cut, p shows less."""
        self.edit_path()
        pts = self.nodes()
        mid = (pts[1][0] + pts[2][0]) / 2
        self.assertFalse(painted(self.p, mid))                                   # (c cuts it out)
        inward = (pts[0][0] + pts[3][0]) / 2 - mid
        probe = mid + inward * 0.35                                             # (left of c)
        was = painted(self.p, probe, "r")
        for i in (1, 2):
            self.show("p")
            p0 = self.nodes()[i][0]
            drag(self.pv, p0, p0 + inward * 0.6)
            self.commit()
        self.assertTrue(was)
        self.assertFalse(painted(self.p, probe, "r"))                           # (p's edge went in past it)

    # -- the pen: a new path -----------------------------------------------------------------------------------
    def draw(self, pts):
        self.assertTrue(self.pv.pen_begin())
        for at in pts:
            click(self.pv, at, CTRL)         # (Ctrl: not settled on the other clips' lines)
        click(self.pv, pts[0])                                                   # (on the first point: closed)
        self.assertIsNone(self.pv.pen)
        self.assertEqual(len(self.drawn), 1)
        return self.drawn[-1]

    def test_pen_draws_into_the_nested_boolean(self):
        """With p selected (inside inner, inside outer) the pen's new path goes into inner, in its canvas: put there,
        its points are where they were clicked."""
        pts = [QPointF(600.0, 300.0), QPointF(780.0, 330.0), QPointF(700.0, 480.0)]
        self.show("p")
        paths, gid = self.draw(pts)
        self.assertEqual(gid, self.inner["id"])
        params, (cx, cy) = assets.path_params(paths)
        new = clip("n", 0, 2 * S)
        new["asset"], new["media"] = params, {"path": "/none.svg", "width": params["w"], "height": params["h"]}
        new["transform"].update(x=(cx - W / 2) / (W / 2), y=(H / 2 - cy) / (H / 2))
        g = edit.find(self.p, self.inner["id"])[1]
        g["tracks"].append({"id": "tn", "kind": "video", "name": "v", "clips": [new]})
        got = [n[0] for n in self.nodes("n")]
        self.assertEqual(len(got), 3)
        for a, b in zip(got, pts):
            near(self, a, b)

    def test_pen_on_the_level_still_goes_on_the_level(self):
        pts = [QPointF(100.0, 100.0), QPointF(300.0, 120.0), QPointF(200.0, 260.0)]
        self.show(None)
        paths, gid = self.draw(pts)
        self.assertIsNone(gid)
        for n, b in zip(paths[0]["nodes"], pts):
            near(self, QPointF(n[0], n[1]), b, 1e-6)

    def test_pen_adds_points_to_the_path_from_its_end(self):
        """Shift+click on empty space starts a new part of the edited path: its points land where they were clicked."""
        self.edit_path()
        pts = [QPointF(250.0, 150.0), QPointF(330.0, 120.0), QPointF(300.0, 230.0)]
        self.show("p")
        click(self.pv, pts[0], Qt.ShiftModifier)
        for at in pts[1:]:
            click(self.pv, at)
        self.got.clear()
        key(self.pv, Qt.Key_Return)
        self.commit()
        got = [n[0] for n in self.nodes()]
        self.assertEqual(len(got), 7)
        for a, b in zip(got[4:], pts):
            near(self, a, b)

    # -- a 路徑 mask --------------------------------------------------------------------------------------------
    def test_path_mask_drawn_where_the_clip_shows(self):
        got = []
        self.pv.maskPathDrawn.connect(lambda cid, paths: got.append((cid, paths)))
        self.show("a")
        self.pv.set_mask_mode(True, "mask") if hasattr(self.pv, "set_mask_mode") else setattr(self.pv, "mask_mode", True)
        self.pv.mask_group = "mask"
        box = self.pv._path_mask_box()
        self.assertIsNotNone(box)
        corners = box.corners()                                                  # (where a shows)
        pts = [corners[0] + (corners[2] - corners[0]) * f for f in (0.25, 0.5)] + [corners[1] + (corners[3] - corners[1]) * 0.25]
        self.assertTrue(self.pv.pen_begin(mask_for="a"))
        for at in pts:
            click(self.pv, at)
        click(self.pv, pts[0])
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][0], "a")
        across = [(n[0], n[1]) for n in got[0][1][0]["nodes"]]                   # (0 - 1 across the clip, y down)
        self.assertEqual(len(across), 3)
        for (u, v), want in zip(across, ((0.25, 0.25), (0.5, 0.5), (0.75, 0.25))):
            self.assertAlmostEqual(u, want[0], delta=0.01)
            self.assertAlmostEqual(v, want[1], delta=0.01)

    # -- typing -----------------------------------------------------------------------------------------------------
    def test_typing_caret_where_the_text_shows(self):
        tmp = project.new(W, H, 30)
        made = edit.add_text(tmp, 0, "ABCDEFGH")
        t = made if isinstance(made, dict) else edit.find(tmp, made)[1]
        t["id"] = "w"
        g = edit.find(self.p, self.outer["id"])[1]
        g["tracks"].append({"id": "tw", "kind": "video", "name": "v", "clips": [t]})
        b = self.box("w")
        self.assertIsNotNone(b.pxf)
        self.pv.edit_text(b)
        self.assertIsNotNone(self.pv.text_box)
        words, state, lines, xf = self.pv._words_geo()
        stops = [s for line in lines for s in line]
        r = self.pv._rect()
        to_widget = lambda q: QPointF(r.x() + q.x() / W * r.width(), r.y() + q.y() / H * r.height())    # noqa: E731
        for s in (stops[0], stops[-1]):                                          # (the caret's stops: along the text as it shows)
            want = to_widget(b.cmap(b.xf().map(QPointF(*s[1]))))
            near(self, xf.map(QPointF(*s[1])), want, 0.01)
        # a click between D and E puts the caret there
        mid = lambda s: QPointF((s[1][0] + s[2][0]) / 2, (s[1][1] + s[2][1]) / 2)     # noqa: E731
        s4 = next(s for s in stops if s[0] == 4)
        at = xf.map(mid(s4))
        self.assertTrue(self.pv.over_typing(at))
        self.assertEqual(self.pv._index_at(at), 4)
        self.pv.close_text_box()


class PlainGroups(Scene):
    """test_group_canvas_edit's groups (moved, turned, scaled unevenly, nested; no boolean): the pen draws into them."""

    def test_pen_draws_into_a_moved_turned_unevenly_scaled_group(self):
        drawn = []
        self.pv.penFinishedIn.connect(lambda paths, gid: drawn.append((paths, gid)))
        for sel, gid in (("a", self.outer["id"]), ("b", self.inner["id"])):
            self.show(sel)
            pts = [QPointF(700.0, 600.0), QPointF(900.0, 640.0), QPointF(820.0, 820.0)]
            self.assertTrue(self.pv.pen_begin())
            for at in pts:
                click(self.pv, at, CTRL)         # (Ctrl: not settled on the other clips' lines)
            mouse(self.pv, "press", pts[-1] + QPointF(40.0, 0.0))                 # (a click and drag: a smooth point)
            mouse(self.pv, "move", pts[-1] + QPointF(40.0, 60.0), CTRL)
            mouse(self.pv, "release", pts[-1] + QPointF(40.0, 60.0), CTRL)
            key(self.pv, Qt.Key_Return)
            paths, got = drawn[-1]
            self.assertEqual(got, gid)
            xf = self.pv._find_box(sel)[1]                                        # (the group's canvas -> the preview's)
            nodes = paths[0]["nodes"]
            self.assertEqual(len(nodes), 4)
            for n, want in zip(nodes, pts + [pts[-1] + QPointF(40.0, 0.0)]):
                near(self, xf.map(QPointF(n[0], n[1])), want)
            n = nodes[-1]                                                         # (its handle: where the mouse pulled it)
            near(self, xf.map(QPointF(n[0] + n[4], n[1] + n[5])), pts[-1] + QPointF(40.0, 60.0))


def run_for(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.01)


class InTheWindow(unittest.TestCase):
    """The main window: what the preview reports made into the project (one undo step each)."""

    def setUp(self):
        from kiasecut.ui.main_window import MainWindow
        self.tmp = tempfile.mkdtemp(prefix="pathgroups-")
        for name, fn in (("app_root", lambda w: self.tmp), ("default_library_root", lambda w: os.path.join(self.tmp, "Library")),
                         ("show_project_manager", lambda w, *a, **k: None)):
            patch = mock.patch.object(MainWindow, name, fn)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.win = win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        win.cache_dir = lambda: self.tmp
        win.resize(1500, 950)
        win.show()
        self.p, self.inner, self.outer = scene()
        win.set_project(self.p)
        run_for(0.3)
        self.pv = win.preview

    def level(self):
        return self.win.container()

    def select(self, cid):
        """Clip cid picked on the canvas as a user does: a click, then double-clicks into its groups."""
        self.pv.set_scene(self.level(), self.win.pos, cid)
        b = self.pv.selected_box()
        at = b.cmap(b.xf().map(QPointF(-0.3 * b.bw, 0.1 * b.bh)))                # (left of c on p)
        self.pv.set_scene(self.level(), self.win.pos, None)
        click(self.pv, at)
        run_for(0.05)
        for _ in range(4):
            if self.pv.selected_id == cid:
                break
            double_click(self.pv, at)
            run_for(0.05)
        self.assertEqual(self.pv.selected_id, cid)
        return at

    def picture(self):
        return render.Renderer().render(self.level(), 0, RW, RH)

    def test_pen_path_goes_into_the_boolean_group_one_undo_step(self):
        self.select("p")
        pts = [QPointF(640.0, 330.0), QPointF(800.0, 360.0), QPointF(720.0, 500.0)]
        n0 = len(edit.find(self.level(), self.inner["id"])[1]["tracks"])
        self.assertTrue(self.pv.pen_begin())
        for at in pts:
            click(self.pv, at, CTRL)         # (Ctrl: not settled on the other clips' lines)
        click(self.pv, pts[0])
        run_for(0.2)
        g = edit.find(self.level(), self.inner["id"])[1]
        self.assertEqual(len(g["tracks"]), n0 + 1)
        new = g["tracks"][-1]["clips"][0]                                         # (on top of the group's clips)
        self.assertEqual(new["asset"]["family"], "path")
        self.pv.set_scene(self.level(), self.win.pos, new["id"])
        b = self.pv.selected_box()
        q = assets.at(b.clip["asset"], b.t)
        got = [b.cmap(b.xf().map(QPointF((n[0] - 0.5) * q["w"], (n[1] - 0.5) * q["h"]))) for n in q["paths"][0]["nodes"]]
        for a, want in zip(got, pts):
            near(self, a, want)
        self.win.do_undo()
        run_for(0.1)
        self.assertEqual(len(edit.find(self.level(), self.inner["id"])[1]["tracks"]), n0)

    def test_point_drag_is_one_undo_step_and_the_boolean_follows_live(self):
        at = self.select("p")
        double_click(self.pv, at)                                                 # (on the selected path: its nodes)
        run_for(0.05)
        self.assertIsNotNone(self.pv.pen)
        before = copy.deepcopy(edit.find(self.level(), "p")[1]["asset"])
        n = self.pv.pen["paths"][0]["nodes"][0]
        p0 = QPointF(n[0], n[1])
        o = self.pv.pen["paths"][0]["nodes"][2]
        far = p0 + (p0 - QPointF(o[0], o[1])) * 0.25
        self.assertFalse(painted(self.level(), far))
        mouse(self.pv, "press", p0)
        for i in range(1, 7):
            mouse(self.pv, "move", p0 + (far - p0) * (i / 6), CTRL)
        run_for(0.1)
        mid = p0 + (far - p0) * 0.85
        self.assertTrue(painted(self.win.player.worker.view, mid, "r"))          # (drawn as it is dragged: the held values)
        self.assertEqual(edit.find(self.level(), "p")[1]["asset"], before)
        mouse(self.pv, "release", far, CTRL)
        run_for(0.2)
        self.assertTrue(painted(self.level(), mid, "r"))
        self.win.do_undo()
        run_for(0.1)
        self.assertEqual(edit.find(self.level(), "p")[1]["asset"], before)        # (one undo: all of the drag)

    def test_to_path_looks_the_same_and_stays_in_its_group(self):
        for cid in ("c", "p"):
            self.select(cid)
            before = self.picture()
            t0, _ = edit.find(self.level(), cid)
            track, at = t0["id"], t0["clips"].index(edit.find(self.level(), cid)[1])
            box = next(b for b in self.pv.visible_boxes() if b.clip["id"] == cid)
            self.win.to_path([box])
            run_for(0.2)
            self.assertRaises(edit.EditError, edit.find, self.level(), cid)
            t1 = next(t for t in project.all_tracks(self.level()["tracks"]) if t["id"] == track)
            new = t1["clips"][at]                                                 # (in its place among the group's clips)
            self.assertEqual(new["asset"]["family"], "path")
            after = self.picture()
            diff = sum(1 for y in range(0, RH, 2) for x in range(0, RW, 2)
                       if max(abs(a - b) for a, b in zip(before.pixelColor(x, y).getRgb(), after.pixelColor(x, y).getRgb())) > 60)
            self.assertLess(diff, RW * RH / 4 * 0.003, cid)                      # (the same picture, but for its anti-aliased edge)
            self.win.do_undo()
            run_for(0.1)
            edit.find(self.level(), cid)                                         # (one undo: it is back)


if __name__ == "__main__":
    unittest.main()
