"""The pen tool (鋼筆工具): draw and edit Bézier paths on the preview.

P with the mouse over the preview (or the 鋼筆 button) starts a new path: a click puts a corner point, a click and drag a smooth
one (the drag pulls its out handle, the in handle mirrors it; Alt: only the out one; Space held: the point itself follows the
mouse), Shift keeps the next point to a 45° step from the last, points and handles settle on the other clips' edges and centres,
the canvas, reference lines, the grid and whole px (Ctrl: freely), Ctrl+Z / Backspace take the last point back (Ctrl+Y / Ctrl+Shift+Z
put it again), a click on the first point closes the path on release (a drag there pulls its handle; a fill), Enter / double click / the right button ends an open one (a
line), a double click on a point already there toggles it (corner / smooth) and the drawing goes on, Backspace takes the last point
back, Enter or Esc ends it and keeps it. It becomes a "path" built-in asset clip (assets.path_params) at the
playhead, which has the usual fill / outline / colour parameters.

A path clip is edited with a double click on it (or Enter with it selected). A clip has one or more paths (parts, holes show
where they overlap). Points: click selects one (Shift+click adds or takes out), a drag from empty space boxes some in (Shift: added - Shift+click without a drag starts a new part),
dragging a selected point moves all selected ones, arrow keys move them by a pixel (Shift: ten), Delete takes them out, Ctrl+A
selects all. Handles: drag one (a smooth point keeps its handles in line, Alt breaks that). A click on a segment (lit as the mouse is over it) adds a point, a drag on it bends it,
Alt+click or a double click on a point toggles corner / smooth (all selected ones). Ctrl+click on the end of an open path goes on drawing from it
(a click on the first point closes it, on the end of another open path joins the two); a plain click on an end of an open path goes on drawing from it too (from its first point the new points come in front), Shift+click on empty space starts a
new part. Enter / Esc end the drawing, then the tool; a click on another clip ends it and picks that clip. Every change is one
edit (paramsCommitted, group "multi": the paths, the frame they fill and where it sits); a drag shows live (paramsLive).

A 路徑 mask (masks.PATH) is drawn and edited the same way in mask mode (the 遮罩 tab open): P with a clip whose mask is not a
path draws a new one (maskPathDrawn: the parts across the clip, 0 - 1), P or Enter on one whose mask is a path edits its
nodes (pen["mask"]: paramsCommitted, group "mask", {"paths": the parts across the mask's frame, 0 - 1, y down}).
While a 路徑 node is selected in the node editor (drawn_node_box) both the pen and the pencil draw into it: the parts it has can be
changed and every click on nothing starts another (pen["node"]: as a mask's, its group the node's source, "fxsrc:<effect>:<node>").

A bar above the preview sets the kind of the selected points (the last one while drawing): 直角 (no handles), 對稱 (handles in line, as
long as each other), 不對稱 (in line, any lengths; a 7th value 2 on the node where they are equal all the same), 獨立 (each on its own; a 7th value 1) -
keys 1 - 4 in that order (not the numpad's, which move the view) - and 封閉 for their path. The one that is lit is what they are now.

Nodes here are [x, y, in dx, in dy, out dx, out dy] in canvas px (the handles as offsets from their point); a path is
{"nodes": [...], "closed": bool}. For a clip inside moved, scaled or turned groups (a lifted box, preview.lift) they are on
the preview's canvas too, where it shows (Box.cxf(): its frame through its groups' transforms - an affine map takes a
Bézier's points and handles to the mapped curve's, mapped()): they are picked, snapped and drawn there, and written back
through the inverse into the clip's own frame. With the selection inside a group, a new path goes into that group
(penFinishedIn: its parts in the group's canvas), as in Figma. combine() / paths_of_qpath() / qpath_of_paths() are the boolean operations of 路徑運算.
"""
import math

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from .. import assets, canvasgeo, curves, masks, nodegraph, shortcuts, vector
from ..i18n import N_, tr

PEN_COLOR = "#00eeff"
SEG_PICK_PX = 6
CLOSE_PICK_PX = 9
OPS = ((N_("聯集"), "union"), (N_("差集"), "subtract"), (N_("交集"), "intersect"), (N_("排除"), "xor"))


# -- geometry (nodes are lists, points tuples) -------------------------------------------------------------------------------
def pairs(nodes, closed):
    """[(i, j)] the segments from node i to node j."""
    n = len(nodes)
    return [(i, i + 1) for i in range(n - 1)] + ([(n - 1, 0)] if closed and n > 2 else [])


def painter_path(nodes, closed):
    path = QPainterPath()
    if not nodes:
        return path
    path.moveTo(nodes[0][0], nodes[0][1])
    for i, j in pairs(nodes, closed):
        a, b = nodes[i], nodes[j]
        if a[4] == a[5] == b[2] == b[3] == 0:
            path.lineTo(b[0], b[1])
        else:
            path.cubicTo(a[0] + a[4], a[1] + a[5], b[0] + b[2], b[1] + b[3], b[0], b[1])
    if closed and len(nodes) > 2:
        path.closeSubpath()
    return path


def nearest_on_segment(nodes, i, j, pt, steps=32):
    """(distance, t) of the point of the segment i -> j closest to pt (t: 0 - 1 along it, by sampling)."""
    pts = assets.bezier_points(nodes[i], nodes[j], steps)
    best = (math.inf, 0.0)
    for s, (p, q) in enumerate(zip(pts, pts[1:])):
        dx, dy = q[0] - p[0], q[1] - p[1]
        ln = dx * dx + dy * dy
        u = 0.0 if ln == 0 else min(1.0, max(0.0, ((pt[0] - p[0]) * dx + (pt[1] - p[1]) * dy) / ln))
        d = math.hypot(pt[0] - (p[0] + u * dx), pt[1] - (p[1] + u * dy))
        if d < best[0]:
            best = (d, (s + u) / steps)
    return best


def hit_segment(nodes, closed, pt, tol):
    """(segment index into pairs(), t) of the segment within tol of pt, else None."""
    best = None
    for n, (i, j) in enumerate(pairs(nodes, closed)):
        d, t = nearest_on_segment(nodes, i, j, pt)
        if d <= tol and (best is None or d < best[0]):
            best = (d, n, t)
    return None if best is None else (best[1], best[2])


def split(nodes, closed, seg, t):
    """The nodes with a new one on segment `seg` (of pairs()) at t, the curve kept as it is (de Casteljau); (nodes, its index)."""
    nodes = [list(n) for n in nodes]
    i, j = pairs(nodes, closed)[seg]
    a, b = nodes[i], nodes[j]
    p0, p1 = (a[0], a[1]), (a[0] + a[4], a[1] + a[5])
    p2, p3 = (b[0] + b[2], b[1] + b[3]), (b[0], b[1])
    lerp = lambda u, v: (u[0] + (v[0] - u[0]) * t, u[1] + (v[1] - u[1]) * t)
    q0, q1, q2 = lerp(p0, p1), lerp(p1, p2), lerp(p2, p3)
    r0, r1 = lerp(q0, q1), lerp(q1, q2)
    m = lerp(r0, r1)
    a[4], a[5] = q0[0] - p0[0], q0[1] - p0[1]
    b[2], b[3] = q2[0] - p3[0], q2[1] - p3[1]
    new = [m[0], m[1], r0[0] - m[0], r0[1] - m[1], r1[0] - m[0], r1[1] - m[1]]
    at = i + 1
    nodes.insert(at, new)
    return nodes, at


def mapped(paths, xf):
    """Paths through QTransform xf (an affine map takes a Bézier curve's points and handles to the mapped curve's: the
    handles go as the differences of their mapped ends)."""
    out = []
    for sub in paths:
        nodes = []
        for n in sub["nodes"]:
            c = xf.map(QPointF(n[0], n[1]))
            i = xf.map(QPointF(n[0] + n[2], n[1] + n[3])) - c
            o = xf.map(QPointF(n[0] + n[4], n[1] + n[5])) - c
            nodes.append([c.x(), c.y(), i.x(), i.y(), o.x(), o.y()] + list(n[6:]))
        out.append({"nodes": nodes, "closed": bool(sub["closed"])})
    return out


def is_smooth(n):
    """Whether the handles of node n are held in line (a 對稱 / 不對稱 point): in line, opposite ways, and not set 獨立."""
    if len(n) > 6 and n[6] == FREE:
        return False
    ix, iy, ox, oy = n[2:6]
    li, lo = math.hypot(ix, iy), math.hypot(ox, oy)
    return li > 1e-6 and lo > 1e-6 and abs(ix * oy - iy * ox) <= 1e-3 * li * lo and ix * ox + iy * oy < 0


def _neighbours(nodes, closed, i):
    cnt = len(nodes)
    prev = nodes[(i - 1) % cnt] if (i > 0 or closed) and cnt > 1 else None
    nxt = nodes[(i + 1) % cnt] if (i < cnt - 1 or closed) and cnt > 1 else None
    return prev, nxt


def auto_handles(nodes, closed, i):
    """Node i's handles along the line between its neighbours, a third of the way to each (an end: its one neighbour)."""
    n = nodes[i]
    prev, nxt = _neighbours(nodes, closed, i)
    a, b = prev or n, nxt or n
    tx, ty = b[0] - a[0], b[1] - a[1]
    ln = math.hypot(tx, ty)
    if ln < 1e-9:                                                # (both at one place, there and back: across the way there)
        tx, ty = n[1] - a[1], a[0] - n[0]
        ln = math.hypot(tx, ty)
        if ln < 1e-9:
            return
    tx, ty = tx / ln, ty / ln
    lin = math.hypot(n[0] - prev[0], n[1] - prev[1]) / 3 if prev else 0.0
    lout = math.hypot(nxt[0] - n[0], nxt[1] - n[1]) / 3 if nxt else 0.0
    n[2:6] = [-tx * lin, -ty * lin, tx * lout, ty * lout]


# what a point is (Lunacy's four), and the 7th value of a node that says what its handles do not
TYPES = (("corner", N_("直角：沒有把手")), ("mirrored", N_("對稱：兩邊把手成一直線、一樣長")),
         ("aligned", N_("不對稱：兩邊把手成一直線，各自可長可短")), ("free", N_("獨立：兩邊把手各自動")))
FREE, UNEVEN = 1.0, 2.0


def node_type(n):
    """Which of TYPES node n is: by its handles, but for one set 獨立 whose handles are in line and one set 不對稱 that has them equal."""
    if not any(n[2:6]):
        return "corner"
    if not is_smooth(n):
        return "free"
    li, lo = math.hypot(n[2], n[3]), math.hypot(n[4], n[5])
    return "mirrored" if abs(li - lo) <= 0.05 + 5e-3 * max(li, lo) and not (len(n) > 6 and n[6] == UNEVEN) else "aligned"


def set_type(nodes, closed, i, kind):
    """Node i made one of TYPES: the handles it has are kept where that can be, one without gets some that show what it is now."""
    n = nodes[i]
    prev, nxt = _neighbours(nodes, closed, i)
    del n[6:]
    if kind == "corner":
        n[2:6] = [0.0, 0.0, 0.0, 0.0]
        return
    if kind == "free":
        if not any(n[2:6]):                                     # (on the lines to its neighbours: nothing bends until one is dragged)
            n[2:6] = [(prev[0] - n[0]) / 3 if prev else 0.0, (prev[1] - n[1]) / 3 if prev else 0.0,
                      (nxt[0] - n[0]) / 3 if nxt else 0.0, (nxt[1] - n[1]) / 3 if nxt else 0.0]
        n.append(FREE)
        return
    if not any(n[2:6]):
        auto_handles(nodes, closed, i)
    li, lo = math.hypot(n[2], n[3]), math.hypot(n[4], n[5])
    if max(li, lo) < 1e-9:
        return                                                  # (nothing beside it to go by)
    ux, uy = (n[4] / lo, n[5] / lo) if lo >= li else (-n[2] / li, -n[3] / li)       # (the longer handle sets the line)
    li, lo = li if li > 1e-9 else lo, lo if lo > 1e-9 else li   # (an end of an open path has one: the other like it)
    if kind == "mirrored":
        li = lo = (li + lo) / 2
    else:
        n.append(UNEVEN)
    n[2:6] = [-ux * li, -uy * li, ux * lo, uy * lo]


def toggle_smooth(nodes, closed, i):
    """Alt+click on a point: one with handles becomes a corner (no handles), a corner a smooth one, its handles along the line between
    its neighbours, a third of the way to each."""
    n = nodes[i]
    if any(n[2:6]):
        set_type(nodes, closed, i, "corner")
    else:
        del n[6:]
        auto_handles(nodes, closed, i)


def set_handle(n, which, dx, dy, kind):
    """Handle `which` ("in" / "out") of node n, which was `kind` (node_type) when it was taken hold of, to offset (dx, dy): the other one turns
    to stay in line ("aligned": as long as it was, "mirrored": as long as this one), else it stays, and the point is 獨立 from then on, also
    when the two happen to be in line (None: Alt is held)."""
    a, b = (2, 4) if which == "in" else (4, 2)
    n[a], n[a + 1] = dx, dy
    if kind == "mirrored":
        n[b], n[b + 1] = -dx, -dy
    elif kind == "aligned":
        ln, own = math.hypot(n[b], n[b + 1]), math.hypot(dx, dy)
        if own > 1e-9:
            n[b], n[b + 1] = -dx / own * ln, -dy / own * ln
        n[6:] = [UNEVEN]
    elif kind in (None, "free"):
        n[6:] = [FREE]


def reversed_path(sub):
    """The path run the other way (in and out handles swap)."""
    return {"nodes": [[n[0], n[1], n[4], n[5], n[2], n[3]] + list(n[6:]) for n in reversed(sub["nodes"])], "closed": sub["closed"]}


def joined(a, b, a_end, b_end):
    """Open path a's end (a_end: "last" or "first") joined to open path b's end b_end, as one path."""
    a = a if a_end == "last" else reversed_path(a)
    b = b if b_end == "first" else reversed_path(b)
    nodes = [list(n) for n in a["nodes"]] + [list(n) for n in b["nodes"]]
    return {"nodes": nodes, "closed": False}


# -- boolean operations (路徑運算) -----------------------------------------------------------------------------------------------
def qpath_of_paths(paths):
    """One QPainterPath of subpaths (every one closed: an operation works on what a path encloses)."""
    out = QPainterPath()
    out.setFillRule(Qt.OddEvenFill)
    for sub in paths:
        if len(sub["nodes"]) > 1:
            q = painter_path(sub["nodes"], True)
            q.closeSubpath()
            out.addPath(q)
    return out


def hex_of(c):
    """"#rrggbbaa" of a vector layer's fill or stroke (an (r, g, b, a) tuple in 0 - 1, a brush's colour, or None: white)."""
    if c is None:
        return "#ffffffff"
    if not isinstance(c, (tuple, list)):
        q = c.color()
        c = (q.redF(), q.greenF(), q.blueF(), q.alphaF())
    return "#" + "".join("%02x" % max(0, min(255, round(float(x) * 255))) for x in c)


def look_of(lay):
    """The path clip parameters (assets.path_params's) that give a path the paint of vector.Layer lay."""
    if lay.alpha < 1:
        lay = lay.styled(lay.path)
        lay.fill, lay.stroke = (c and tuple(int(h[i:i + 2], 16) / 255 * (lay.alpha if i == 7 else 1) for i in (1, 3, 5, 7))
                                for c in (lay.fill, lay.stroke) for h in (hex_of(c),))
    out = {"color": hex_of(lay.fill), "fill": lay.fill is not None, "stroke_on": lay.stroke is not None and lay.width > 0}
    if out["stroke_on"]:
        out.update(stroke=max(1, round(lay.width)), stroke_color=hex_of(lay.stroke), join=lay.join if lay.join in ("miter", "round", "bevel") else "round",
                   stroke_align=lay.align if lay.align in ("center", "inside", "outside") else "center",
                   stroke_line_cap=lay.cap)
    return out


def paths_of_qpath(qp):
    """[{"nodes", "closed"}] of QPainterPath qp: its curves keep their handles, a subpath that comes back to its start is closed."""
    subs, cur = [], None
    n = qp.elementCount()
    i = 0
    while i < n:
        el = qp.elementAt(i)
        if el.type == QPainterPath.MoveToElement:
            cur = [[el.x, el.y, 0.0, 0.0, 0.0, 0.0]]
            subs.append(cur)
        elif el.type == QPainterPath.LineToElement and cur is not None:
            cur.append([el.x, el.y, 0.0, 0.0, 0.0, 0.0])
        elif el.type == QPainterPath.CurveToElement and cur is not None and i + 2 < n:
            c2, e = qp.elementAt(i + 1), qp.elementAt(i + 2)
            prev = cur[-1]
            prev[4], prev[5] = el.x - prev[0], el.y - prev[1]
            cur.append([e.x, e.y, c2.x - e.x, c2.y - e.y, 0.0, 0.0])
            i += 2
        i += 1
    out = []
    for nodes in subs:
        closed = len(nodes) > 2 and math.hypot(nodes[0][0] - nodes[-1][0], nodes[0][1] - nodes[-1][1]) < 1e-6
        if closed:
            last = nodes.pop()
            nodes[0][2], nodes[0][3] = last[2], last[3]
        # (points that sit on top of each other add nothing)
        clean = []
        for nd in nodes:
            if clean and math.hypot(nd[0] - clean[-1][0], nd[1] - clean[-1][1]) < 1e-6:
                clean[-1][4:] = nd[4:]
                continue
            clean.append(nd)
        if len(clean) > 1:
            out.append({"nodes": clean, "closed": closed and len(clean) > 2})
    return out


def combine(op, qpaths):
    """The QPainterPath of boolean operation op over qpaths (vector.combine_paths)."""
    return vector.combine_paths(op, qpaths)


# -- the tool, as part of the preview ----------------------------------------------------------------------------------------
class PenMixin:
    """The pen tool's state and events; Preview calls these first while self.pen is not None (see its mouse / key handlers).
    self.pen: {"paths", "cur" (the path being drawn into, or None), "edit" (clip id or None), "box" (its Box), "sel" ({(path, node)}),
    "drag", "hover"}."""

    def pen_begin(self, mask_for=None):
        """Start drawing a new path (mask_for: a clip id - the path becomes that clip's 路徑 mask; only in mask mode)."""
        if mask_for is None and self.pen_edit_node():
            return True
        if not self.interactive or not self.view or self.pen is not None or self.drag is not None or (self.mask_mode and not mask_for):
            return False
        self.shape_end()
        self.pencil_end()
        self.pen = {"paths": [{"nodes": [], "closed": False}], "cur": 0, "edit": None, "box": None, "sel": set(), "drag": None,
                    "hover": None, "mask_for": mask_for, "into": None if mask_for else self._pen_into()}
        self.setCursor(Qt.CrossCursor)
        self._show_penbar()
        self.penToggled.emit(True)
        self.update()
        return True

    def _pen_into(self):
        """(group id, its canvas -> the preview's: QTransform or None) of the group a new path goes into: the one the selected
        clip is in (entered, as in Figma - drawn there, it becomes one of its clips, a boolean group's an operand); None: the
        open level itself."""
        got = self._find_box(self.selected_id) if len(self.selected_ids) <= 1 else None
        if not got or not got[2]:
            return None
        return got[2][-1].clip["id"], got[1]

    def _show_penbar(self):
        if getattr(self, "penbar", None) is None:
            self.penbar = PenBar(self)
        self.penbar.show()
        self.place_penbar()

    def place_penbar(self):
        bar = getattr(self, "penbar", None)
        if bar is not None and bar.isVisible() and bar.parent() is self:      # (one in the header above the preview stays there)
            bar.adjustSize()
            bar.move(max(4, (self.width() - bar.width()) // 2), self.height() - bar.height() - 10)
            bar.raise_()

    def pen_can_edit(self):
        box = self.selected_box()
        return (box is not None and self.pen is None and not self.multi() and not getattr(box, "group", False)
                and not getattr(box, "locked", False) and (box.clip.get("asset") or {}).get("family") == "path"
                and not self.mask_mode and self.drag is None)

    def pen_edit(self, box=None):
        """Edit the paths of the selected path clip (box) on the canvas."""
        box = box or self.selected_box()
        if box is None or not self.interactive or self.pen is not None or (box.clip.get("asset") or {}).get("family") != "path":
            return False
        self.pen = {"paths": [], "cur": None, "edit": box.clip["id"], "box": box, "sel": set(), "drag": None, "hover": None}
        self._pen_load(box)
        self.setCursor(Qt.ArrowCursor)
        self._show_penbar()
        self.penToggled.emit(True)
        self.update()
        return True

    def pen_edit_mask(self, box=None):
        """Edit the nodes of the selected clip's 路徑 mask on the canvas (mask mode)."""
        box = box or self.selected_box()
        m = box.clip.get("mask") if box is not None else None
        if box is None or not self.interactive or self.pen is not None or not m or curves.value(m.get("kind"), box.t) != masks.PATH:
            return False
        self.pen = {"paths": [], "cur": None, "edit": box.clip["id"], "box": box, "sel": set(), "drag": None, "hover": None,
                    "mask": True}
        self._pen_load(box)
        self.setCursor(Qt.ArrowCursor)
        self._show_penbar()
        self.penToggled.emit(True)
        self.update()
        return True

    def drawn_node_box(self):
        """The selected clip's box while a 路徑 node of one of its node effects is what mask mode places, or None."""
        box = self.selected_box()
        if box is None or not self.mask_mode or self.multi() or not self.mask_group.startswith("fxsrc:") or getattr(box, "locked", False):
            return None
        node = self._source_node(box.clip)
        return box if node is not None and nodegraph.is_drawn_path(node) else None

    def can_draw_node(self):
        """Whether the 路徑 node that is selected can be drawn into: not on a turned or flipped clip with a 透視 after the node (where its
        frame is on the canvas is not known then)."""
        box = self.drawn_node_box()
        if box is None:
            return False
        xf = box.cxf()
        return self._source_warp(box.clip) is None or not (abs(xf.m12()) > 1e-6 or abs(xf.m21()) > 1e-6 or xf.m11() < 0 or xf.m22() < 0)

    def pen_edit_node(self):
        """The pen on the 路徑 node that is selected: what it holds, and more drawn into it."""
        box = self.drawn_node_box()
        if not self.can_draw_node() or not self.interactive or self.pen is not None or self.drag is not None:
            return False
        self.shape_end()
        self.pencil_end()
        self.pen = {"paths": [], "cur": None, "edit": box.clip["id"], "box": box, "sel": set(), "drag": None, "hover": None,
                    "mask": True, "node": self.mask_group}
        self._pen_load(box)
        self.setCursor(Qt.CrossCursor)
        self._show_penbar()
        self.penToggled.emit(True)
        self.update()
        return True

    def pen_stop(self):
        """The tool put away: a new path is kept (it becomes a clip), and so is one being drawn into a node."""
        pen = self.pen
        if pen is None:
            return
        if pen["edit"] is None:
            self._pen_finish()
            return
        if pen.get("node") and pen["cur"] is not None and pen["drag"] is None:
            self._pen_finish()
        self.pen_end()

    def pen_end(self):
        d = self.pen["drag"] if self.pen is not None else None
        self.pen = None                                 # (first: the scene that is shown again asks for the tool)
        if d is not None and d.get("live"):             # (ended in the middle of a drag: what it showed is put back)
            self.grabCancelled.emit()
        self.guides = []
        self.unsetCursor()
        if getattr(self, "penbar", None) is not None:
            self.penbar.hide()
        self.penToggled.emit(False)
        self.update()

    def _pen_load(self, box):
        """The clip's paths in canvas px (through its transform) into the tool."""
        if self.pen.get("mask"):
            self._pen_load_mask(box)
            return
        q = assets.at(box.clip["asset"], box.t)
        w, h = q["w"], q["h"]
        xf = box.cxf()                                  # (inside moved, scaled or turned groups: where it shows, so the nodes are)
        paths = []
        for sub in q["paths"]:
            nodes = []
            for n in sub["nodes"]:
                lx, ly = (n[0] - 0.5) * w, (n[1] - 0.5) * h
                c = xf.map(QPointF(lx, ly))
                i = xf.map(QPointF(lx + n[2] * w, ly + n[3] * h)) - c
                o = xf.map(QPointF(lx + n[4] * w, ly + n[5] * h)) - c
                nodes.append([c.x(), c.y(), i.x(), i.y(), o.x(), o.y()] + list(n[6:]))
            paths.append({"nodes": nodes, "closed": bool(sub["closed"])})
        pen = self.pen
        pen["paths"], pen["box"] = paths, box
        pen["sel"] = {(pi, ni) for pi, ni in pen["sel"] if pi < len(paths) and ni < len(paths[pi]["nodes"])}

    def _pen_load_mask(self, box):
        """A 路徑 mask's parts (across its frame, 0 - 1) in canvas px; a 路徑 node's."""
        pen = self.pen
        held = self.mask_of(box.clip) if pen.get("node") else box.clip["mask"]
        pen["paths"], pen["box"], pen["held"] = self._parts_on_canvas(box, held), box, held.get("paths")
        pen["frame"] = self.mask_frame(box, held)
        pen["sel"] = {(pi, ni) for pi, ni in pen["sel"] if pi < len(pen["paths"]) and ni < len(pen["paths"][pi]["nodes"])}

    def _parts_on_canvas(self, box, held):
        """The parts `held` (a 路徑 mask, a 路徑 node's source) has across its frame, in canvas px."""
        xf, fw, fh = self.mask_frame(box, held)
        paths = []
        for sub in nodegraph.drawn_parts({"paths": curves.value(held.get("paths"), box.t)}):
            nodes = []
            for n in sub["nodes"]:
                lx, ly = (n[0] - 0.5) * fw, (n[1] - 0.5) * fh
                c = xf.map(QPointF(lx, ly))
                i = xf.map(QPointF(lx + n[2] * fw, ly + n[3] * fh)) - c
                o = xf.map(QPointF(lx + n[4] * fw, ly + n[5] * fh)) - c
                nodes.append([c.x(), c.y(), i.x(), i.y(), o.x(), o.y()] + list(n[6:]))
            paths.append({"nodes": nodes, "closed": bool(sub.get("closed"))})
        return paths

    @staticmethod
    def _across(paths, xf, fw, fh):
        """Canvas-px parts through the inverse of xf (a frame fw x fh, centre origin) as 0 - 1 across it, y down; None when
        xf cannot be inverted."""
        inv, ok = xf.inverted()
        if not ok or fw <= 1e-9 or fh <= 1e-9:
            return None
        return [{"nodes": [[n[0] / fw + 0.5, n[1] / fh + 0.5, n[2] / fw, n[3] / fh, n[4] / fw, n[5] / fh] + list(n[6:])
                           for n in sub["nodes"]], "closed": sub["closed"]} for sub in mapped(paths, inv)]

    def pen_reload(self):
        """The scene changed (an edit was made): an edited path takes the clip's paths again, or the tool ends if it went."""
        if self.pencil is not None and self.pencil.get("node") and not self.can_draw_node():
            self.pencil_end()                            # (its node went)
        if self.pen is not None and self.pen.get("node") and self.pen["edit"] == self.selected_id and not self._pen_node_kept():
            return
        pen = self.pen
        if pen is not None and pen["edit"] is not None and pen["drag"] is not None and pen["drag"].get("modal") \
                and pen["edit"] != self.selected_id:
            self._pen_grab_end(False)                    # (G, then another clip picked on the timeline: the points go back -
                                                         #  the next click on the preview put them into the clip left behind)
        if pen is None or pen["edit"] is None or pen["drag"] is not None or pen["cur"] is not None:
            return
        box = next((b for b in self.visible_boxes() if b.clip["id"] == pen["edit"]), None)
        m = box.clip.get("mask") if box is not None else None
        if box is None or box.clip["id"] != self.selected_id or (
                pen["node"] != self.mask_group or self.drawn_node_box() is None if pen.get("node") else pen.get("mask") and not (m and curves.value(m.get("kind"), box.t) == masks.PATH)):       # (a mask undone or removed under the pen)
            self.pen_end()
            return
        self._pen_load(box)

    def _pen_node_kept(self):
        """pen_reload of a pen in a 路徑 node while a part is being drawn: whether there is more to do."""
        pen, box = self.pen, self.drawn_node_box()
        if not self.can_draw_node():                     # (the node, or its effect, went from under the pen; or the clip was turned)
            self.pen_end()
            return False
        if pen["cur"] is None or pen["drag"] is not None:
            return True
        held = self.mask_of(box.clip)
        now, frame = held.get("paths"), self.mask_frame(box, held)
        if now is not pen["held"] and now != pen["held"]:        # (an undo meanwhile: what is there now, and the part if it is a new one)
            part = None if pen.get("floor") else pen["paths"][pen["cur"]]
            pen["cur"], pen["flip"], pen["sel"] = None, None, set()
            self._pen_load(box)
            if part is not None:
                pen["paths"].append(part)
                pen["cur"] = len(pen["paths"]) - 1
            self.update()
        elif frame != pen["frame"]:                      # (the playhead moved, and with it the clip or the node: the points go along)
            old, inv = pen["frame"], pen["frame"][0].inverted()
            if inv[1] and old[1] > 1e-9 and old[2] > 1e-9:
                to = inv[0] * QTransform.fromScale(frame[1] / old[1], frame[2] / old[2]) * frame[0]
                pen["paths"], pen["box"], pen["frame"] = mapped(pen["paths"], to), box, frame
                pen["redo"] = [(cur, mapped([{"nodes": [n], "closed": False}], to)[0]["nodes"][0]) for cur, n in pen.get("redo") or []]
                self.update()
        return False

    # -- finishing ------------------------------------------------------------------------------------------------------
    def _pen_tidy(self):
        """Paths with a point twice in a row (a double click) or too short thrown out."""
        out = []
        for sub in self.pen["paths"]:
            nodes = [list(n) for n in sub["nodes"]]
            if len(nodes) > 1 and math.hypot(nodes[-1][0] - nodes[-2][0], nodes[-1][1] - nodes[-2][1]) < 1e-6:
                nodes.pop()
            if len(nodes) >= 2:
                out.append({"nodes": nodes, "closed": bool(sub["closed"]) and len(nodes) > 2})
        return out

    def _pen_finish(self):
        """Enter / double click / close: a new path becomes a clip; in an edited one the drawing stops and is kept."""
        pen = self.pen
        if pen["edit"] is not None:
            if pen["cur"] is not None:
                self._pen_unflip()
                pen["cur"] = None
                pen["paths"] = self._pen_tidy() or ([] if pen.get("node") else pen["paths"])
                if pen.get("node"):
                    pen["sel"] = set()
                self._pen_commit()
            self.update()
            return
        paths = self._pen_tidy()
        mask_for, box, into = self.pen.get("mask_for"), self.selected_box(), self.pen.get("into")
        self.pen_end()
        if paths and mask_for:                           # a new 路徑 mask: across the whole clip
            if box is not None and box.clip["id"] == mask_for:
                got = self._across(paths, box.cxf(), box.bw, box.bh)
                if got:
                    self.maskPathDrawn.emit(mask_for, got)
        elif paths and into is not None:                 # drawn in an entered group: into it, in its canvas
            gid, xf = into
            inv, ok = xf.inverted() if xf is not None else (None, True)
            if ok:
                self.penFinishedIn.emit(mapped(paths, inv) if inv is not None else paths, gid)
        elif paths:
            self.penFinished.emit(paths)

    def _pen_commit(self):
        """An edited path as one edit (see _pen_values)."""
        got = self._pen_values()
        if got:
            self.paramsCommitted.emit(self.pen["box"].clip["id"], *got)

    def _pen_values(self):
        """(group, values) of the path being edited: its paths in the clip's own frame, the frame they fill and where it sits
        (a 路徑 mask: its parts across the mask's frame); None when there is nothing to write."""
        pen = self.pen
        box = pen["box"]
        if pen.get("mask"):
            held = self.mask_of(box.clip) if pen.get("node") else None
            if pen.get("node") and held is None:         # (the node is not there any more)
                return None
            xf, fw, fh = self.mask_frame(box, held)
            got = self._across([s for s in pen["paths"] if len(s["nodes"]) >= 2], xf, fw, fh)
            if pen.get("node"):
                return (pen["node"], {"paths": got}) if got is not None else None
            return ("mask", {"paths": got}) if got else None
        inv, ok = box.cxf().inverted()                  # (the nodes are where it shows: back through its groups too)
        paths = [s for s in pen["paths"] if len(s["nodes"]) >= 2]
        if not ok or not paths:
            return None
        local = mapped(paths, inv)
        params, (cx, cy) = assets.path_params(local)
        centre = box.xf().map(QPointF(cx, cy))
        return "multi", {"asset": {"paths": params["paths"], "w": params["w"], "h": params["h"]},
                         "transform": {"x": box.x_at(centre.x()), "y": box.y_at(centre.y())}}

    # -- snapping -------------------------------------------------------------------------------------------------------
    def _pen_snap(self, pt, mods, skip=()):
        """pt (canvas px) settled on the canvas centre / edges, the other clips' centres and edges, reference lines, the grid and
        the other points' lines, on whole px where whole_px is on (Ctrl: freely; Shift with a point before it: a 45° step
        from it)."""
        self.guides = []
        pen = self.pen
        cur = pen["paths"][pen["cur"]]["nodes"] if pen["cur"] is not None else []
        last = cur[-1] if cur else None
        if mods & Qt.ShiftModifier and last is not None:
            return self._pen_whole(self._pen_step(pt, last[0], last[1]), mods)
        return self._pen_settle(pt, mods, skip)

    @staticmethod
    def _pen_step(pt, ox, oy):
        """pt at the nearest 45° step round (ox, oy)."""
        dx, dy = canvasgeo.step45(pt.x() - ox, pt.y() - oy)
        return QPointF(ox + dx, oy + dy)

    def _pen_whole(self, pt, mods):
        if self.whole_px and not mods & Qt.ControlModifier:
            return QPointF(round(pt.x()), round(pt.y()))
        return pt

    def _pen_settle(self, pt, mods, skip=()):
        """pt on the lines near it (see _pen_snap), no 45° step."""
        if mods & Qt.ControlModifier:
            return QPointF(pt)
        from .preview import SNAP_PX, _best_ordered, _ordered
        pen = self.pen
        if pen.get("others") is None:                   # (the other clips' extents, measured once: _snap_targets keeps their lines)
            mine = pen["edit"]
            pen["others"] = [b.extents() for b in self.visible_boxes() if b.clip["id"] != mine]
        others = pen["others"]
        ex, ey = self._extra_targets()

        def make():
            tx = [self.W / 2, 0, self.W] + [v for o in others for v in ((o[0] + o[1]) / 2, o[0], o[1])] + ex
            ty = [self.H / 2, 0, self.H] + [v for o in others for v in ((o[2] + o[3]) / 2, o[2], o[3])] + ey
            return _ordered(tx), _ordered(ty)
        tx, ty = self._snap_targets("pen", others, (self.W, self.H, tuple(ex), tuple(ey)), make)
        tol = SNAP_PX * self._k()
        x, y = pt.x(), pt.y()
        mine = [n for pi, sub in enumerate(pen["paths"]) for ni, n in enumerate(sub["nodes"]) if (pi, ni) not in skip]
        for axis, v, ordered, own in (("x", x, tx, [n[0] for n in mine]), ("y", y, ty, [n[1] for n in mine])):
            hit = _best_ordered([v], ordered, tol)
            hit2 = self._best([v], own, tol)
            if hit2 and (not hit or abs(hit2[0]) < abs(hit[0])):
                hit = hit2
            if hit:
                v = hit[1]
                self.guides.append((axis, v))
            if axis == "x":
                x = v
            else:
                y = v
        return self._pen_whole_free_axis(QPointF(x, y), mods)

    def _pen_whole_free_axis(self, pt, mods):
        """pt with the axis that has not settled on a line rounded to a whole px."""
        if not self.whole_px or mods & Qt.ControlModifier:
            return pt
        on = {g[0] for g in self.guides}
        return QPointF(pt.x() if "x" in on else round(pt.x()), pt.y() if "y" in on else round(pt.y()))

    # -- events ---------------------------------------------------------------------------------------------------------
    def _pen_hit(self, m, k):
        """What is under canvas point m: ("handle", path, node, "in" / "out"), ("node", path, node), ("seg", path, seg, t) or None."""
        paths = self.pen["paths"]
        for pi, sub in enumerate(paths):
            for ni, n in enumerate(sub["nodes"]):
                for which, a in (("in", 2), ("out", 4)):
                    if (n[a] or n[a + 1]) and self._near(QPointF(n[0] + n[a], n[1] + n[a + 1]), m, k):
                        return "handle", pi, ni, which
        for pi, sub in enumerate(paths):
            for ni, n in enumerate(sub["nodes"]):
                if self._near(QPointF(n[0], n[1]), m, k):
                    return "node", pi, ni
        for pi, sub in enumerate(paths):
            seg = hit_segment(sub["nodes"], sub["closed"], (m.x(), m.y()), SEG_PICK_PX * k)
            if seg:
                return ("seg", pi) + seg
        return None

    def _pen_point_at(self, m, k):
        """(path, node) of the point under canvas point m (whatever handles lie over it), or None."""
        return next(((pi, ni) for pi, sub in enumerate(self.pen["paths"]) for ni, n in enumerate(sub["nodes"])
                     if self._near(QPointF(n[0], n[1]), m, k)), None)

    def _pen_other_at(self, m):
        """The box of another clip under canvas point m (a click there ends the tool and picks it), or None. A group the edited
        clip is in is not another clip where that clip is what is under the point."""
        mine = None
        for b in self.visible_boxes():
            if b.clip["id"] == self.pen["edit"] or getattr(b, "locked", False) or not b.contains(m.x(), m.y()):
                continue
            if getattr(b, "group", False) and self.pen["edit"] is not None:
                if mine is None:
                    mine = any(h.clip["id"] == self.pen["edit"] for h, _xf in self._path_at(m.x(), m.y()))
                if mine:
                    continue
            return b
        return None

    @staticmethod
    def _is_end(sub, ni):
        return not sub["closed"] and ni in (0, len(sub["nodes"]) - 1)

    def _pen_continue(self, pi, ni):
        """Go on drawing from the end of open path pi (its first point: the path is turned round first)."""
        pen = self.pen
        sub = pen["paths"][pi]
        pen["flip"] = None
        if ni == 0 and len(sub["nodes"]) > 1:
            pen["paths"][pi] = reversed_path(sub)                   # (drawn on from its end; turned back when the drawing stops)
            pen["flip"] = pi
        pen["cur"] = pi
        pen["floor"] = len(pen["paths"][pi]["nodes"])               # (Ctrl+Z only takes back what was added since)
        pen["sel"] = set()

    def _pen_unflip(self):
        """A path continued from its first point is turned back to the way it ran (its new points come in front)."""
        pen = self.pen
        pi = pen.get("flip")
        pen["flip"] = None
        if pi is not None and pi < len(pen["paths"]):
            pen["paths"][pi] = reversed_path(pen["paths"][pi])

    def pen_press(self, e):
        pen = self.pen
        k = self._k()
        m = QPointF(*self._to_canvas(e.position()))
        mods = e.modifiers()
        if pen["drag"] is not None and pen["drag"].get("modal"):    # G: a click keeps where the points are, the right button puts them back
            if e.button() in (Qt.LeftButton, Qt.RightButton):
                self._pen_grab_end(e.button() == Qt.LeftButton)
            return
        if e.button() == Qt.RightButton:
            if pen["cur"] is not None:
                self._pen_finish()
            elif pen["edit"] is not None:
                self.pen_end()
            return
        if e.button() != Qt.LeftButton:
            return
        pen["first"] = None                                         # (what a double click that follows is about)
        paths = pen["paths"]
        if pen["cur"] is not None:                                  # drawing into a path
            sub = paths[pen["cur"]]
            nodes = sub["nodes"]
            if len(nodes) >= 3 and self._near(QPointF(nodes[0][0], nodes[0][1]), m, k * CLOSE_PICK_PX / 9):
                pen["drag"] = {"kind": "close", "p": pen["cur"], "i": 0, "m0": m, "moved": False}     # (closed on release: a drag pulls the start's handle)
                self.update()
                return
            if pen["edit"] is not None and nodes:                   # the end of another open path: the two are joined
                for pi, other in enumerate(paths):
                    if pi == pen["cur"] or other["closed"]:
                        continue
                    for ni in (0, len(other["nodes"]) - 1):
                        n = other["nodes"][ni]
                        if self._near(QPointF(n[0], n[1]), m, k):
                            ends = ("first" if ni == 0 else "last")
                            pen["flip"] = None
                            paths[pen["cur"]] = joined(sub, other, "last", ends)
                            del paths[pi]
                            pen["cur"] = None
                            self._pen_commit()
                            self.update()
                            return
            under = self._pen_point_at(m, k)
            pen["first"] = ("added", pen["cur"], len(nodes), under)
            p = self._pen_snap(m, mods)
            nodes.append([p.x(), p.y(), 0.0, 0.0, 0.0, 0.0])
            pen["redo"] = []
            pen["drag"] = {"kind": "new", "p": pen["cur"], "i": len(nodes) - 1, "m0": m, "moved": False}
            pen["sel"] = {(pen["cur"], len(nodes) - 1)}
            self.update()
            return
        hit = self._pen_hit(m, k)                                   # editing
        at = self._pen_point_at(m, k)
        if at is not None and not mods & (Qt.AltModifier | Qt.ControlModifier | Qt.ShiftModifier):
            pen["first"] = ("point",) + at
        if hit is None and pen.get("node") and not mods & Qt.ShiftModifier:      # (into a node: any click on nothing begins another part)
            p = self._pen_snap(m, mods)
            paths.append({"nodes": [[p.x(), p.y(), 0.0, 0.0, 0.0, 0.0]], "closed": False})
            pen.update(cur=len(paths) - 1, floor=0, flip=None, redo=[], sel={(len(paths) - 1, 0)})
            pen["drag"] = {"kind": "new", "p": len(paths) - 1, "i": 0, "m0": m, "moved": False}
            self.update()
            return
        if hit is None:
            # (Shift on empty space: a drag boxes points in, added to the selection; a click without a drag starts a new
            # part there - pen_release)
            other = None if mods & Qt.ShiftModifier else self._pen_other_at(m)
            if other is not None:                                   # another clip: the tool ends and the click picks it
                self.pen_end()
                self.mousePressEvent(e)
                return
            pen["drag"] = {"kind": "marquee", "m0": m, "rect": QRectF(m, m), "moved": False, "add": bool(mods & Qt.ShiftModifier),
                           "had": bool(pen["sel"])}
            return
        if hit[0] == "handle":
            _, pi, ni, which = hit
            pen["sel"] = {(pi, ni)}
            pen["drag"] = {"kind": "handle", "p": pi, "i": ni, "which": which, "moved": False, "m0": m,
                           "type": node_type(paths[pi]["nodes"][ni]), "n0": list(paths[pi]["nodes"][ni])}
        elif hit[0] == "node":
            _, pi, ni = hit
            sub = paths[pi]
            if mods & Qt.ControlModifier and self._is_end(sub, ni):
                self._pen_continue(pi, ni)
            elif mods & Qt.AltModifier:
                self._pen_toggle(pi, ni)
                self._pen_commit()
            elif mods & Qt.ShiftModifier:
                pen["sel"] ^= {(pi, ni)}
            else:
                if (pi, ni) not in pen["sel"]:
                    pen["sel"] = {(pi, ni)}
                pen["drag"] = {"kind": "node", "p": pi, "i": ni, "m0": m, "moved": False,
                               "cont": self._is_end(sub, ni) and pen["sel"] == {(pi, ni)},     # (a click on an end goes on from it)
                               "p0": {s: (paths[s[0]]["nodes"][s[1]][0], paths[s[0]]["nodes"][s[1]][1]) for s in pen["sel"]}}
        else:
            _, pi, seg, t = hit                                     # (a click adds a point there, a drag bends the segment)
            i, j = pairs(paths[pi]["nodes"], paths[pi]["closed"])[seg]
            pen["drag"] = {"kind": "seg", "p": pi, "i": i, "j": j, "seg": seg, "t": t, "m0": m, "moved": False,
                           "orig": [list(paths[pi]["nodes"][i]), list(paths[pi]["nodes"][j])]}
        self.update()

    def pen_move(self, e):
        pen = self.pen
        m = QPointF(*self._to_canvas(e.position()))
        d = pen["drag"]
        k = self._k()
        if d is None:
            pen["hover"] = self._pen_snap(m, e.modifiers()) if pen["cur"] is not None else m
            if pen["cur"] is None:
                hit = self._pen_hit(m, k)
                self.setCursor(Qt.PointingHandCursor if hit else Qt.ArrowCursor)
                seg = ((hit[1], hit[2], hit[3]) if hit and hit[0] == "seg" else None)
                if seg != pen.get("hover_seg"):
                    pen["hover_seg"] = seg
                self.update()
                return
            self.update()
            return
        if not d["moved"] and math.hypot(m.x() - d["m0"].x(), m.y() - d["m0"].y()) < 3 * k:
            return
        d["moved"] = True
        if d["kind"] == "marquee":
            d["rect"] = QRectF(d["m0"], m).normalized()
            self.update()
            return
        paths = pen["paths"]
        n = paths[d["p"]]["nodes"][d["i"]]
        alt = bool(e.modifiers() & Qt.AltModifier)
        if d["kind"] == "seg":
            self._pen_bend(d, m)
            if pen["edit"] is not None:
                self._pen_live()
            self.update()
            return
        if d["kind"] == "new" and d.get("space"):                   # (Space: the point moves, its handles with it)
            sm = d["space_m"]
            n[0] += m.x() - sm.x()
            n[1] += m.y() - sm.y()
            d["space_m"] = m
            self.update()
            return
        if d["kind"] == "new":                                      # pulling a smooth point's handles out of the click
            dx, dy = self._pen_handle_to(m, n, e.modifiers())
            n[4], n[5] = dx, dy
            n[2], n[3] = (0.0, 0.0) if alt else (-dx, -dy)
        elif d["kind"] == "close":                                  # closing on the first point, pulling its handle
            paths[d["p"]]["closed"] = True
            dx, dy = self._pen_handle_to(m, n, e.modifiers())
            n[2], n[3] = (-dx, -dy)
            if len(n) > 6:
                del n[6:]
        elif d["kind"] == "node":                                   # every selected point moves with the one dragged
            x0, y0 = d["p0"][(d["p"], d["i"])]
            p = self._pen_snap(QPointF(m.x() + x0 - d["m0"].x(), m.y() + y0 - d["m0"].y()), e.modifiers(), skip=set(d["p0"]))
            dx, dy = p.x() - x0, p.y() - y0
            for (sp, sn), (x0, y0) in d["p0"].items():
                node = paths[sp]["nodes"][sn]
                node[0], node[1] = x0 + dx, y0 + dy
        else:
            dx, dy = self._pen_handle_to(m, n, e.modifiers())
            n[2:] = d["n0"][2:]                                   # (the other one as it was before the drag: Alt leaves it there)
            set_handle(n, d["which"], dx, dy, None if alt else d["type"])
        if pen["edit"] is not None:                                 # the clip is drawn as it will be (not an edit yet)
            self._pen_live()
        self.update()

    def _pen_bend(self, d, m):
        """Segment d["seg"] pulled so that it passes through canvas point m at d["t"]: both handles take the same share of the
        move (a straight segment gets handles first), a smooth end keeps its handles in line."""
        nodes = self.pen["paths"][d["p"]]["nodes"]
        a, b = nodes[d["i"]], nodes[d["j"]]
        a0, b0 = d["orig"]
        kinds = (node_type(a0), node_type(b0))
        if not (a0[4] or a0[5] or b0[2] or b0[3]):
            a0, b0 = list(a0), list(b0)
            a0[4], a0[5] = (b0[0] - a0[0]) / 3, (b0[1] - a0[1]) / 3
            b0[2], b0[3] = (a0[0] - b0[0]) / 3, (a0[1] - b0[1]) / 3
        t = d["t"]
        w = 1 / (3 * max(0.1, min(0.9, t)) * (1 - max(0.1, min(0.9, t))))
        dx, dy = (m.x() - d["m0"].x()) * w, (m.y() - d["m0"].y()) * w
        a[2:6], b[2:6] = a0[2:6], b0[2:6]
        set_handle(a, "out", a0[4] + dx, a0[5] + dy, kinds[0])
        set_handle(b, "in", b0[2] + dx, b0[3] + dy, kinds[1])

    def _pen_handle_to(self, m, n, mods):
        """The offset from node n of the handle dragged to canvas point m: Shift keeps a 45° step, else it settles on the lines
        near it and on whole px as a point does (Ctrl: freely)."""
        self.guides = []
        if mods & Qt.ShiftModifier:
            p = self._pen_whole(self._pen_step(m, n[0], n[1]), mods)
        else:
            p = self._pen_settle(m, mods)
        return p.x() - n[0], p.y() - n[1]

    # (the points and their outline are drawn by the tool at every move; the clip itself follows at most every LIVE_MS:
    # with hundreds of points - a text made a path - working the clip out and drawing it at each move lagged the drag)
    LIVE_MS = 40

    def _pen_live(self):
        pen = self.pen
        if pen.get("live_timer") is None:
            pen["live_timer"] = t = QTimer(self, singleShot=True)
            t.timeout.connect(lambda: self._pen_live_due())
            pen["live_clock"] = QElapsedTimer()
        clock = pen["live_clock"]
        if not clock.isValid() or clock.elapsed() >= self.LIVE_MS:
            self._pen_live_now()
        elif not pen["live_timer"].isActive():
            pen["live_timer"].start(max(1, self.LIVE_MS - clock.elapsed()))

    def _pen_live_due(self):
        if self.pen is not None and self.pen["drag"] is not None:
            self._pen_live_now()

    def _pen_live_now(self):
        pen = self.pen
        pen["live_clock"].start()
        got = self._pen_values()
        if got and pen["drag"] is not None:
            pen["drag"]["live"] = True
            self.paramsLive.emit(pen["box"].clip["id"], *got)

    def _pen_live_stop(self):
        if self.pen is not None and self.pen.get("live_timer") is not None:
            self.pen["live_timer"].stop()
            self.pen["live_clock"].invalidate()

    # -- G: the selected points follow the mouse until a click (the right button / Esc: put back) ---------------------------
    def _pen_grab_begin(self):
        pen = self.pen
        paths = pen["paths"]
        m = QPointF(*self._to_canvas(QPointF(self.mapFromGlobal(QCursor.pos()))))
        pi, ni = min(pen["sel"])
        pen["drag"] = {"kind": "node", "p": pi, "i": ni, "m0": m, "moved": True, "modal": True,
                       "p0": {sel: (paths[sel[0]]["nodes"][sel[1]][0], paths[sel[0]]["nodes"][sel[1]][1]) for sel in pen["sel"]}}
        self.setCursor(Qt.SizeAllCursor)

    def _pen_grab_end(self, keep):
        pen = self.pen
        d, pen["drag"] = pen["drag"], None
        self.guides = []
        self._pen_live_stop()
        self.unsetCursor()
        if keep:
            self._pen_commit()
        else:
            for (sp, sn), (x0, y0) in d["p0"].items():
                node = pen["paths"][sp]["nodes"][sn]
                node[0], node[1] = x0, y0
            if d.get("live"):
                self.grabCancelled.emit()
        self.update()

    def pen_release(self, e):
        pen = self.pen
        if pen["drag"] is not None and pen["drag"].get("modal"):    # (G: the click that ends it ended it on the press)
            return
        self._pen_live_stop()
        d, pen["drag"] = pen["drag"], None
        self.guides = []
        pen["others"] = None
        if d is not None and d["kind"] == "node" and d.get("cont") and not d["moved"]:
            self._pen_continue(d["p"], d["i"])
            sub = pen["paths"][d["p"]]
            pen["first"] = ("continued", d["p"], len(sub["nodes"]) - 1)
            self.update()
            return
        if d is not None and d["kind"] == "seg" and not d["moved"]:      # a click on a segment: a point there
            sub = pen["paths"][d["p"]]
            sub["nodes"], at = split(sub["nodes"], sub["closed"], d["seg"], d["t"])
            pen["sel"] = {(d["p"], at)}
            pen["hover_seg"] = None
            self._pen_commit()
            self.update()
            return
        if d is not None and d["kind"] == "close":
            pen["paths"][d["p"]]["closed"] = True
            self._pen_finish()
            return
        if d is not None and d["kind"] == "marquee":
            if d["moved"]:
                r = d["rect"]
                hit = {(pi, ni) for pi, sub in enumerate(pen["paths"]) for ni, n in enumerate(sub["nodes"]) if r.contains(n[0], n[1])}
                pen["sel"] = (pen["sel"] | hit) if d["add"] else hit
            elif d["add"]:                                          # Shift+click on empty space: a new part there
                p = self._pen_snap(d["m0"], Qt.NoModifier)
                pen["paths"].append({"nodes": [[p.x(), p.y(), 0.0, 0.0, 0.0, 0.0]], "closed": False})
                pen["cur"] = len(pen["paths"]) - 1
                pen["floor"] = 0
                pen["sel"] = set()
            else:
                if d["had"]:
                    pen["sel"] = set()
                else:                                               # a click on nothing, with nothing selected: done
                    self.pen_end()
                    return
        elif d is not None and pen["edit"] is not None and d["moved"]:
            self._pen_commit()
        self.update()

    def _pen_toggle(self, pi, ni):
        """Corner / smooth of point (pi, ni), and with it of every selected one when it is selected."""
        pen = self.pen
        targets = pen["sel"] if (pi, ni) in pen["sel"] else {(pi, ni)}
        for tp, tn in targets:
            toggle_smooth(pen["paths"][tp]["nodes"], pen["paths"][tp]["closed"], tn)
        pen["sel"] = set(targets)

    def pen_double_click(self, e):
        """On a point: its handles off / on, as Alt+click. While drawing, anywhere else: the path ends. The first of the
        two clicks has been taken as any click (pen_press, which noted what it was on)."""
        pen = self.pen
        if e.button() != Qt.LeftButton:
            return
        first, pen["first"] = pen.get("first"), None
        plain = not e.modifiers() & (Qt.AltModifier | Qt.ControlModifier | Qt.ShiftModifier)    # (Alt: the click toggled)
        if pen["cur"] is None:
            if plain and first and first[0] == "point" and pen["edit"] is not None:
                self._pen_toggle(*first[1:])
                self._pen_commit()
                self.update()
        elif plain and first and first[0] == "continued":      # a double click on an end: its handles off / on, no drawing on
            self._pen_toggle(first[1], first[2])
            self._pen_unflip()
            pen["cur"] = None
            self._pen_commit()
            self.update()
        elif plain and first and first[0] == "added" and first[3] is not None:
            _, p, added, under = first
            del pen["paths"][p]["nodes"][added]                     # the point the first click put on top of it
            pen["sel"] = set()
            self._pen_toggle(*under)
            self.update()
        else:
            self._pen_finish()

    def pen_key(self, e):
        """The action of key e while the pen tool is on (a function), or None."""
        pen = self.pen
        k, mods = e.key(), e.modifiers()
        editing = pen["edit"] is not None
        if pen["drag"] is not None and pen["drag"].get("modal"):    # G going on: Enter keeps, Esc puts back
            if k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape):
                return lambda: self._pen_grab_end(k != Qt.Key_Escape)
            return lambda: None
        if (shortcuts.matches("preview.grab_move", k, mods) and editing and pen["sel"] and pen["cur"] is None
                and pen["drag"] is None):
            return self._pen_grab_begin
        if k == Qt.Key_Space and not mods and pen["drag"] is not None and pen["drag"]["kind"] == "new":
            return lambda: self._pen_space(True)
        if pen["cur"] is not None and pen["drag"] is None:      # one point back / forward at a time
            if shortcuts.matches("edit.undo", k, mods) or (k == Qt.Key_Backspace and not mods):
                return self._pen_back
            if shortcuts.matches("edit.redo", k, mods):
                return self._pen_forward
        if k in (Qt.Key_Return, Qt.Key_Enter):
            return self._pen_finish if pen["cur"] is not None else (self.pen_end if editing else self._pen_finish)
        if k == Qt.Key_Escape:
            if not editing:                                     # a new path: the drawing ends and is kept (as Enter)
                return self._pen_finish
            if pen["cur"] is not None:
                return self._pen_finish
            return self._pen_clear_or_end
        if k in (Qt.Key_Backspace, Qt.Key_Delete) or shortcuts.matches("edit.delete", k, mods) or shortcuts.matches("design.delete", k, mods):
            if editing and pen["sel"]:                          # (the delete keys the user has - X too: the points, not the whole path clip)
                return self._pen_delete_selected
            return None
        if k == Qt.Key_A and mods == Qt.ControlModifier and editing and pen["cur"] is None:
            def everything():
                pen["sel"] = {(pi, ni) for pi, sub in enumerate(pen["paths"]) for ni in range(len(sub["nodes"]))}
                self.update()
            return everything
        step = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}.get(k)
        if step and editing and pen["sel"] and pen["cur"] is None and not mods & (Qt.ControlModifier | Qt.AltModifier):
            n = 10 if mods & Qt.ShiftModifier else 1
            return lambda: self._pen_nudge(step[0] * n, step[1] * n)
        if Qt.Key_1 <= k < Qt.Key_1 + len(TYPES) and not mods and pen["drag"] is None and self.pen_state()[0]:
            kind = TYPES[k - Qt.Key_1][0]
            return lambda: self.pen_set_type(kind)
        if k == Qt.Key_P and not mods:
            return self.pen_end if not editing and not pen["paths"][0]["nodes"] else None
        return None

    def _pen_back(self):
        """Ctrl+Z / Backspace while drawing: the last point taken back (kept for a redo); in an edited path the one the drawing
        began with goes the path with it."""
        pen = self.pen
        nodes = pen["paths"][pen["cur"]]["nodes"]
        if len(nodes) > pen.get("floor", 0):
            pen.setdefault("redo", []).append((pen["cur"], nodes.pop()))
            pen["sel"] = {(pen["cur"], len(nodes) - 1)} if nodes else set()
        if not nodes and pen["edit"] is not None:
            del pen["paths"][pen["cur"]]
            pen["cur"] = None
        self.update()

    def _pen_forward(self):
        """Ctrl+Shift+Z while drawing: the point taken back, put again."""
        pen = self.pen
        redo = pen.get("redo")
        if redo and redo[-1][0] == pen["cur"]:
            nodes = pen["paths"][pen["cur"]]["nodes"]
            nodes.append(redo.pop()[1])
            pen["sel"] = {(pen["cur"], len(nodes) - 1)}
            self.update()

    def _pen_space(self, on):
        """Space held in the middle of putting a point (the mouse down): the point itself follows the mouse, the handles stay."""
        d = self.pen["drag"] if self.pen is not None else None
        if d is None or d["kind"] != "new":
            return
        d["space"] = on
        if on:
            d["space_m"] = QPointF(*self._to_canvas(QPointF(self.mapFromGlobal(QCursor.pos()))))

    def _pen_targets(self):
        """The points the toolbar is about: the selected ones, or the last one of the path being drawn."""
        pen = self.pen
        picked = pen["sel"] or ({(pen["cur"], len(pen["paths"][pen["cur"]]["nodes"]) - 1)} if pen["cur"] is not None else set())
        got = set()
        for pi, ni in picked:
            nodes = pen["paths"][pi]["nodes"] if pi < len(pen["paths"]) else []
            if 0 <= ni < len(nodes) and (len(nodes) > 1 or any(nodes[ni][2:6])):       # (a lone point without handles has no kind)
                got.add((pi, ni))
        return got

    def _pen_closable(self):
        """The paths the toolbar's 封閉 is about: those holding a selected point, the one being drawn, or the only one."""
        pen = self.pen
        idx = {pi for pi, _ in pen["sel"]} or ({pen["cur"]} if pen["cur"] is not None else set(range(len(pen["paths"])))
                                               if len(pen["paths"]) == 1 else set())
        subs = [pen["paths"][pi] for pi in idx if pi < len(pen["paths"])]
        return [sub for sub in subs if len(sub["nodes"]) > 2 or sub["closed"]]

    def pen_set_type(self, kind):
        """The toolbar's point types: the selected points (while drawing: the last one) become that kind."""
        pen, targets = self.pen, self._pen_targets()
        if not targets:
            return
        before = [list(pen["paths"][pi]["nodes"][ni]) for pi, ni in targets]
        for pi, ni in targets:
            sub = pen["paths"][pi]
            set_type(sub["nodes"], sub["closed"], ni, kind)
        if before == [pen["paths"][pi]["nodes"][ni] for pi, ni in targets]:
            return
        if pen["edit"] is not None and pen["cur"] is None:
            self._pen_commit()
        self.update()

    def pen_toggle_closed(self):
        """The toolbar's 封閉 / 開口: the paths holding a selected point (the only one, or the one being drawn) are closed or opened."""
        pen = self.pen
        subs = self._pen_closable()
        if not subs:
            return
        on = not all(sub["closed"] for sub in subs)
        for sub in subs:
            sub["closed"] = on
        if pen["edit"] is None:
            if on:
                self._pen_finish()
        else:
            pen["cur"] = None if on else pen["cur"]             # (closed: nothing more is drawn onto it)
            if pen["cur"] is None:
                self._pen_commit()
        self.update()

    def pen_state(self):
        """(the kinds of the points in question - the selected ones, the last one while drawing -, whether their path can be closed or
        opened, whether it is closed) for the toolbar."""
        pen = self.pen
        if pen is None:
            return set(), False, False
        kinds = {node_type(pen["paths"][pi]["nodes"][ni]) for pi, ni in self._pen_targets()}
        subs = self._pen_closable()
        return kinds, bool(subs), bool(subs) and all(sub["closed"] for sub in subs)

    def _pen_clear_or_end(self):
        if self.pen["sel"]:
            self.pen["sel"] = set()
            self.update()
        else:
            self.pen_end()

    def _pen_nudge(self, dx, dy):
        pen = self.pen
        for pi, ni in pen["sel"]:
            n = pen["paths"][pi]["nodes"][ni]
            n[0] += dx
            n[1] += dy
        self._pen_commit()
        self.update()

    def _pen_delete_selected(self):
        pen = self.pen
        keep = []
        for pi, sub in enumerate(pen["paths"]):
            nodes = [n for ni, n in enumerate(sub["nodes"]) if (pi, ni) not in pen["sel"]]
            if len(nodes) >= 2:
                keep.append({"nodes": nodes, "closed": sub["closed"] and len(nodes) > 2})
        if keep or pen.get("node"):
            pen["paths"] = keep
            pen["sel"] = set()
            self._pen_commit()
        self.update()

    # -- painting -------------------------------------------------------------------------------------------------------
    def paint_drawn_node(self, p, k):
        """What the selected 路徑 node holds, whether or not it is linked to anything yet; how to draw into it while it is empty."""
        box = self.drawn_node_box()
        if box is None:
            self._drawn_kept = None
            return
        held = self.mask_of(box.clip)
        parts = held.get("paths")
        if self.pen is None and parts:
            dev, dpr = p.device(), p.device().devicePixelRatioF()
            at = (self.mask_frame(box, held), p.transform(), dev.width(), dev.height(), dpr)
            if self._drawn_kept is None or self._drawn_kept[0] is not parts or self._drawn_kept[1] != at:
                pic = QPixmap(max(1, round(dev.width() * dpr)), max(1, round(dev.height() * dpr)))      # (kept: this is painted at every move of the mouse)
                pic.setDevicePixelRatio(dpr)
                pic.fill(Qt.transparent)
                lines = [painter_path(sub["nodes"], sub["closed"]) for sub in self._parts_on_canvas(box, held)]
                q = QPainter(pic)
                try:
                    q.setRenderHint(QPainter.Antialiasing)
                    q.setTransform(p.transform())
                    for color, width in (("#111114", 3), (PEN_COLOR, 1.5)):
                        q.setPen(QPen(QColor(color), width * k))
                        for line in lines:
                            q.drawPath(line)
                finally:
                    q.end()
                self._drawn_kept = parts, at, pic
            p.save()
            p.resetTransform()
            p.drawPixmap(0, 0, self._drawn_kept[2])
            p.restore()
        if not self.can_draw_node():
            says = tr("後面有「透視」，片段又轉過或翻過：不能在這裡畫")
        elif self.pen is not None or self.pencil is not None:
            says = tr("畫進「路徑」節點")
        elif not parts:
            says = tr("{pen} 用鋼筆、{pencil} 用鉛筆，直接在這裡畫").format(pen=shortcuts.text("preview.pen"), pencil=shortcuts.text("preview.pencil"))
        else:
            return
        f = p.font()
        f.setPixelSize(max(1, round(13 * k)))
        p.setFont(f)
        at = p.transform().inverted()[0].map(QPointF(self._ruler_inset() + 10, self._ruler_inset() + 10))
        r = QRectF(at.x(), at.y(), p.fontMetrics().horizontalAdvance(says) + 16 * k, 24 * k)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(28, 28, 32, 235))
        p.drawRoundedRect(r, 3 * k, 3 * k)
        p.setPen(QColor(PEN_COLOR))
        p.drawText(r, Qt.AlignCenter, says)
        p.setBrush(Qt.NoBrush)

    def paint_pen(self, p, k):
        pen = self.pen
        p.setBrush(Qt.NoBrush)
        for sub in pen["paths"]:
            if sub["nodes"]:
                path = painter_path(sub["nodes"], sub["closed"])
                p.setPen(QPen(QColor("#111114"), 3 * k))
                p.drawPath(path)
                p.setPen(QPen(QColor(PEN_COLOR), 1.5 * k))
                p.drawPath(path)
        hover = pen["hover"]
        cur = pen["paths"][pen["cur"]]["nodes"] if pen["cur"] is not None else []
        if cur and hover is not None and pen["drag"] is None:       # the next segment, as it will be
            a = cur[-1]
            q = QPainterPath(QPointF(a[0], a[1]))
            if a[4] or a[5]:
                q.cubicTo(a[0] + a[4], a[1] + a[5], hover.x(), hover.y(), hover.x(), hover.y())
            else:
                q.lineTo(hover)
            p.setPen(QPen(QColor(PEN_COLOR), 1.2 * k, Qt.DashLine))
            p.drawPath(q)
            if len(cur) >= 3 and self._near(QPointF(cur[0][0], cur[0][1]), hover, k):
                p.setPen(QPen(QColor("#ffffff"), 1.5 * k))
                p.drawEllipse(QPointF(cur[0][0], cur[0][1]), 8 * k, 8 * k)
        hs = pen.get("hover_seg") if pen["drag"] is None else None
        if hs is not None and hs[0] < len(pen["paths"]):             # a click there puts a point on it
            sub = pen["paths"][hs[0]]
            pr = pairs(sub["nodes"], sub["closed"])
            if hs[1] < len(pr):
                i, j = pr[hs[1]]
                a, b = sub["nodes"][i], sub["nodes"][j]
                q = QPainterPath(QPointF(a[0], a[1]))
                q.cubicTo(a[0] + a[4], a[1] + a[5], b[0] + b[2], b[1] + b[3], b[0], b[1])
                p.setPen(QPen(QColor("#ffffff"), 2.5 * k))
                p.drawPath(q)
                pt = QPointF(*assets.bezier_points(a, b, 64)[round(hs[2] * 64)])
                p.setBrush(QColor(PEN_COLOR))
                p.setPen(QPen(QColor("#111114"), 1 * k))
                p.drawEllipse(pt, 4 * k, 4 * k)
                p.setBrush(Qt.NoBrush)
        s = 4 * k
        for pi, sub in enumerate(pen["paths"]):
            for ni, n in enumerate(sub["nodes"]):
                sel = (pi, ni) in pen["sel"]
                for a in (2, 4):
                    if n[a] or n[a + 1]:
                        hp = QPointF(n[0] + n[a], n[1] + n[a + 1])
                        p.setPen(QPen(QColor(PEN_COLOR), 1 * k))
                        p.drawLine(QPointF(n[0], n[1]), hp)
                        p.setBrush(QColor("#ffffff"))
                        p.setPen(QPen(QColor("#111114"), 1 * k))
                        p.drawEllipse(hp, 3 * k, 3 * k)
                p.setPen(QPen(QColor("#111114"), 1 * k))
                p.setBrush(QColor(PEN_COLOR) if sel else QColor("#ffffff"))
                if pen["edit"] is not None and self._is_end(sub, ni) and pen["cur"] is None:
                    p.drawPolygon([QPointF(n[0], n[1] - 1.4 * s), QPointF(n[0] + 1.4 * s, n[1]), QPointF(n[0], n[1] + 1.4 * s),
                                   QPointF(n[0] - 1.4 * s, n[1])])      # (an end of an open path: a diamond, Ctrl+click goes on from it)
                else:
                    p.drawRect(QRectF(n[0] - s, n[1] - s, 2 * s, 2 * s))
        p.setBrush(Qt.NoBrush)
        d = pen["drag"]
        if d is not None and d["kind"] == "marquee" and d["moved"]:
            p.setPen(QPen(QColor("#e6e6e6"), 1 * k, Qt.DashLine))
            p.setBrush(QColor(255, 255, 255, 28))
            p.drawRect(d["rect"])
            p.setBrush(Qt.NoBrush)


# -- the toolbar over the preview while the tool is on ----------------------------------------------------------------------------
def _picture(kind, px, dpr, faded):
    """A point type (or "closed") drawn in px: the path in white, its handles in the pen's colour with round ends, the point a square."""
    pm = QPixmap(round(px * dpr), round(px * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(px / 24, px / 24)
    white, blue = QColor("#f0f0f3"), QColor(PEN_COLOR)
    line = QPainterPath()
    pt, ends = QPointF(12, 8), ()
    if kind == "corner":                            # (two straight lines)
        pt = QPointF(12, 5)
        line.moveTo(3, 20); line.lineTo(pt); line.lineTo(21, 20)
    elif kind == "mirrored":                        # (an arch, level handles as long as each other)
        line.moveTo(3, 21); line.cubicTo(3, 12, 6, 8, 12, 8); line.cubicTo(18, 8, 21, 12, 21, 21)
        ends = QPointF(3, 8), QPointF(21, 8)
    elif kind == "aligned":                         # (one short, one long, in line)
        pt = QPointF(9, 9)
        line.moveTo(3, 21); line.cubicTo(3, 15, 5, 11, 9, 9); line.cubicTo(15, 6, 21, 10, 21, 21)
        ends = QPointF(4, 11.5), QPointF(21, 3)
    elif kind == "free":                            # (a cusp, a handle each way)
        pt = QPointF(12, 14)
        line.moveTo(3, 21); line.cubicTo(3, 12, 7, 6, 12, 14); line.cubicTo(17, 6, 21, 12, 21, 21)
        ends = QPointF(5, 4), QPointF(19, 4)
    else:                                           # closed: a loop back to its first point
        pt = QPointF(5, 18)
        line.moveTo(5, 18); line.lineTo(8, 5); line.lineTo(20, 8); line.lineTo(18, 19); line.closeSubpath()
    p.setPen(QPen(white, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(line)
    for h in ends:
        p.setPen(QPen(blue, 1.2))
        p.drawLine(pt, h)
        p.setPen(Qt.NoPen)
        p.setBrush(blue)
        p.drawEllipse(h, 2.2, 2.2)
    p.setPen(QPen(QColor("#111114"), 0.8))
    p.setBrush(white)
    p.drawRect(QRectF(pt.x() - 2.6, pt.y() - 2.6, 5.2, 5.2))
    if faded:                                       # (as one picture: parts lying over each other do not show through)
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.fillRect(QRectF(0, 0, 24, 24), QColor(0, 0, 0, 75))
    p.end()
    return pm


def _icon(kind, px, dpr):
    icon = QIcon(_picture(kind, px, dpr, False))
    icon.addPixmap(_picture(kind, px, dpr, True), QIcon.Disabled)
    return icon


class PenBar(QWidget):
    """What the selected points are (TYPES) and whether their path is 封閉, the ones that hold lit, a click on another makes them that: in the
    bar above the preview (parent: the bar) or, without one, floating over the preview's bottom edge."""

    def __init__(self, preview, parent=None):
        super().__init__(parent or preview)
        self.pv = preview
        self.size_px = 28 if parent is not None else 34
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(("PenBar { background: rgba(28, 28, 32, 235); border: 1px solid #4a4a52; border-radius: 4px; }"
                            if parent is None else "PenBar { background: transparent; }") +
                           "QPushButton { background: transparent; border: 1px solid transparent; border-radius: 3px; padding: 0; }"
                           "QPushButton:hover { background: #3a3a42; } QPushButton:checked { background: #17474d; border-color: %s; }" % PEN_COLOR)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(5, 4, 5, 4) if parent is None else lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        self.buttons = {}
        for n, (kind, tip) in enumerate(TYPES, 1):
            tip = f"{tr(tip)} ({n})"                    # (its number key, see PenMixin.pen_key)
            self._add(lay, kind, tip, lambda _=False, k=kind: self._press(preview.pen_set_type, k))
        lay.addSpacing(8)
        self.toggle = self._add(lay, "closed", tr("封閉：終點接回起點"), lambda _=False: self._press(preview.pen_toggle_closed))
        self.setFocusPolicy(Qt.NoFocus)
        preview.update_penbar = self.refresh

    def _press(self, fn, *args):
        fn(*args)
        self.refresh()                                  # (a click has turned the button itself on or off: it shows what is)

    def _add(self, lay, kind, tip, fn):
        b = QPushButton()
        b.setCheckable(True)
        b.setFixedSize(self.size_px, self.size_px - 2)
        px = self.size_px - 6
        b.setIcon(_icon(kind, px, self.devicePixelRatioF()))
        b.setIconSize(QSize(px, px))
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.NoFocus)
        b.clicked.connect(fn)
        lay.addWidget(b)
        self.buttons[kind] = b
        return b

    def refresh(self):
        kinds, can, closed = self.pv.pen_state()
        for kind, _tip in TYPES:
            self.buttons[kind].setEnabled(bool(kinds))
            self.buttons[kind].setChecked(kinds == {kind})       # (points of several kinds: none)
        self.toggle.setEnabled(can)
        self.toggle.setChecked(closed)

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()
