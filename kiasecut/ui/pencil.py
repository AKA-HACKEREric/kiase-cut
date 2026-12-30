"""The pencil tool (鉛筆工具): draw a path freehand on the preview.

Shift+P with the mouse over the preview (or the 鉛筆 button) turns it on; press and drag draws a line that is shown as it is
drawn, and on release it is fitted to a smooth cubic Bézier path (fit_path: Ramer-Douglas-Peucker finds the corners, Schneider's
curve fitting - the one of Graphics Gems - fits each stretch between them). The result is sent the way the pen's is
(pencilFinished / pencilFinishedIn: the parts [{"nodes": [[x, y, in dx, in dy, out dx, out dy]], "closed"}] in canvas px, the
second for a stroke drawn in an entered group) and the tool stays on for the next stroke. An end that comes within CLOSE_PX screen px of
the start closes the path (Alt on release: left open). Esc: during a stroke it is thrown away, else the tool ends. While a 路徑 node is selected in the node editor a
stroke becomes one more part of it instead (pentool.py). Nothing
snaps: a freehand line goes where the hand goes (the fit's tolerance is FIT_PX screen px, so it follows the zoom).
"""
import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF

from .pentool import PEN_COLOR, mapped

FIT_PX = 3.0                 # how far (screen px) the fitted curve may be from the hand's line
CLOSE_PX = 12.0              # an end this close (screen px) to the start closes the path
MIN_PX = 4.0                 # a stroke that never got this far (screen px) was a click: nothing
CORNER_DEG = 60.0            # a turn sharper than this (between the straight stretches round a point) is a corner


# -- geometry (points are (x, y) tuples) ---------------------------------------------------------------------------------------
def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1])


def _mul(a, s):
    return (a[0] * s, a[1] * s)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _len(a):
    return math.hypot(a[0], a[1])


def _unit(a):
    n = _len(a)
    return (a[0] / n, a[1] / n) if n > 1e-12 else (0.0, 0.0)


def _bez(c, t):
    u = 1 - t
    return (u ** 3 * c[0][0] + 3 * u * u * t * c[1][0] + 3 * u * t * t * c[2][0] + t ** 3 * c[3][0],
            u ** 3 * c[0][1] + 3 * u * u * t * c[1][1] + 3 * u * t * t * c[2][1] + t ** 3 * c[3][1])


def _bez1(c, t):
    u = 1 - t
    return tuple(3 * u * u * (c[1][i] - c[0][i]) + 6 * u * t * (c[2][i] - c[1][i]) + 3 * t * t * (c[3][i] - c[2][i]) for i in (0, 1))


def _bez2(c, t):
    u = 1 - t
    return tuple(6 * u * (c[2][i] - 2 * c[1][i] + c[0][i]) + 6 * t * (c[3][i] - 2 * c[2][i] + c[1][i]) for i in (0, 1))


def rdp(pts, tol):
    """Indices of the points Ramer-Douglas-Peucker keeps (the first and last always)."""
    keep = {0, len(pts) - 1}
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        pa, pb = pts[a], pts[b]
        d = _sub(pb, pa)
        n = _len(d)
        far, at = 0.0, -1
        for i in range(a + 1, b):
            q = _sub(pts[i], pa)
            dist = abs(q[0] * d[1] - q[1] * d[0]) / n if n > 1e-12 else _len(q)
            if dist > far:
                far, at = dist, i
        if at >= 0 and far > tol:
            keep.add(at)
            stack += [(a, at), (at, b)]
    return sorted(keep)


def corners(pts, tol):
    """Indices (inside the line) where the hand turned sharply: the RDP vertices whose straight stretches on both sides meet at an
    angle below CORNER_DEG of straightness - only stretches longer than 3 x tol count (a small wobble is not a corner)."""
    idx = rdp(pts, tol)
    out = []
    for j in range(1, len(idx) - 1):
        a, b, c = pts[idx[j - 1]], pts[idx[j]], pts[idx[j + 1]]
        u, v = _sub(b, a), _sub(c, b)
        if _len(u) < 3 * tol or _len(v) < 3 * tol:
            continue
        turn = math.degrees(math.acos(max(-1.0, min(1.0, _dot(_unit(u), _unit(v))))))
        if turn > CORNER_DEG:
            out.append(idx[j])
    return out


def _chord_params(pts):
    u = [0.0]
    for i in range(1, len(pts)):
        u.append(u[-1] + _len(_sub(pts[i], pts[i - 1])))
    return [x / u[-1] for x in u] if u[-1] > 1e-12 else [i / max(1, len(pts) - 1) for i in range(len(pts))]


def _generate(pts, u, t1, t2):
    """One Bézier through the ends of pts, with end tangents t1 (out of the first point) and t2 (out of the last, pointing back)."""
    p0, p3 = pts[0], pts[-1]
    c = [[0.0, 0.0], [0.0, 0.0]]
    x = [0.0, 0.0]
    for ui, p in zip(u, pts):
        b0, b1, b2, b3 = (1 - ui) ** 3, 3 * ui * (1 - ui) ** 2, 3 * ui * ui * (1 - ui), ui ** 3
        a1, a2 = _mul(t1, b1), _mul(t2, b2)
        c[0][0] += _dot(a1, a1)
        c[0][1] += _dot(a1, a2)
        c[1][1] += _dot(a2, a2)
        tmp = _sub(p, _add(_mul(p0, b0 + b1), _mul(p3, b2 + b3)))
        x[0] += _dot(a1, tmp)
        x[1] += _dot(a2, tmp)
    c[1][0] = c[0][1]
    det = c[0][0] * c[1][1] - c[1][0] * c[0][1]
    seg = _len(_sub(p3, p0))
    al = ar = 0.0
    if abs(det) > 1e-12:
        al = (x[0] * c[1][1] - x[1] * c[0][1]) / det
        ar = (c[0][0] * x[1] - c[1][0] * x[0]) / det
    if al < 1e-6 * seg or ar < 1e-6 * seg:          # (no sensible answer: a third of the chord each)
        al = ar = seg / 3
    return [p0, _add(p0, _mul(t1, al)), _add(p3, _mul(t2, ar)), p3]


def _reparam(curve, pts, u):
    out = []
    for p, t in zip(pts, u):
        d = _sub(_bez(curve, t), p)
        d1, d2 = _bez1(curve, t), _bez2(curve, t)
        num = _dot(d, d1)
        den = _dot(d1, d1) + _dot(d, d2)
        out.append(t - num / den if abs(den) > 1e-12 else t)
    return out


def _fit(pts, t1, t2, err, out, depth=0):
    if len(pts) == 2:
        dist = _len(_sub(pts[1], pts[0])) / 3
        out.append([pts[0], _add(pts[0], _mul(t1, dist)), _add(pts[1], _mul(t2, dist)), pts[1]])
        return
    u = _chord_params(pts)
    curve = _generate(pts, u, t1, t2)
    worst, split = 0.0, len(pts) // 2
    for _ in range(5):
        worst, split = 0.0, len(pts) // 2
        for i in range(1, len(pts) - 1):
            d = _len(_sub(_bez(curve, u[i]), pts[i]))
            if d >= worst:
                worst, split = d, i
        if worst < err:
            out.append(curve)
            return
        if worst > err * 4:
            break
        u = _reparam(curve, pts, u)
        curve = _generate(pts, u, t1, t2)
    split = min(max(split, 1), len(pts) - 2)
    centre = _unit(_sub(pts[split - 1], pts[split + 1]))       # (the tangent at the split: along the hand's line)
    _fit(pts[:split + 1], t1, centre, err, out, depth + 1)
    _fit(pts[split:], _mul(centre, -1), t2, err, out, depth + 1)


def _tangent(pts, i, way, reach):
    """The unit direction from pts[i] toward the point `reach` along the line away from it, way = +1 / -1."""
    total, j = 0.0, i
    while 0 <= j + way < len(pts) and total < reach:
        total += _len(_sub(pts[j + way], pts[j]))
        j += way
    return _unit(_sub(pts[j], pts[i]))


def fit_curves(pts, err):
    """The Bézier segments [p0, c1, c2, p3] that follow the hand's line pts (at most err away from it), corners kept."""
    cuts = [0] + corners(pts, err) + [len(pts) - 1]
    out = []
    for a, b in zip(cuts, cuts[1:]):
        part = pts[a:b + 1]
        if len(part) < 2:
            continue
        reach = max(err, 0.0) * 2
        _fit(part, _tangent(part, 0, 1, reach), _tangent(part, len(part) - 1, -1, reach), err, out)
    return out


def thin(pts, gap):
    """pts without the points closer than gap to the one before (the last point stays)."""
    out = [pts[0]]
    for p in pts[1:-1]:
        if _len(_sub(p, out[-1])) >= gap:
            out.append(p)
    if len(pts) > 1:
        out.append(pts[-1])
    return out


def fit_path(points, k, closing=True):
    """The path of the hand's line `points` (canvas px; k: canvas px per screen px): {"nodes", "closed"}, or None for a click.
    The tolerance and the distance that closes it are screen px (FIT_PX, CLOSE_PX), so they follow the zoom."""
    pts = [(float(x), float(y)) for x, y in points]
    if len(pts) < 2:
        return None
    reach = max(math.hypot(x - pts[0][0], y - pts[0][1]) for x, y in pts)
    if reach < MIN_PX * k:
        return None
    length = sum(_len(_sub(pts[i], pts[i - 1])) for i in range(1, len(pts)))
    closed = closing and length > CLOSE_PX * k * 3 and _len(_sub(pts[-1], pts[0])) <= CLOSE_PX * k
    pts = thin(pts, 0.75 * k)
    if len(pts) < 2:
        return None
    if closed:
        pts[-1] = pts[0]
    segs = fit_curves(pts, FIT_PX * k)
    if not segs:
        return None
    while closed and len(segs) < 3:                        # (a closed path needs three points: the longest stretch is halved)
        i = max(range(len(segs)), key=lambda j: _len(_sub(segs[j][3], segs[j][0])))
        segs[i:i + 1] = _halves(segs[i])
    nodes = [[s[0][0], s[0][1], 0.0, 0.0, s[1][0] - s[0][0], s[1][1] - s[0][1]] for s in segs]
    for i in range(1, len(segs)):                          # (the in handle of a point: the c2 of the stretch before it)
        nodes[i][2], nodes[i][3] = segs[i - 1][2][0] - segs[i][0][0], segs[i - 1][2][1] - segs[i][0][1]
    end = segs[-1][3]
    last = (segs[-1][2][0] - end[0], segs[-1][2][1] - end[1])
    if closed:                                             # (the end is the start: its handle goes to the first point)
        nodes[0][2], nodes[0][3] = last
        _smooth_start(nodes[0])
        return {"nodes": nodes, "closed": True}
    nodes.append([end[0], end[1], last[0], last[1], 0.0, 0.0])
    return {"nodes": nodes, "closed": False}


def _halves(c):
    """The Bézier c cut in two at t = 0.5 (de Casteljau)."""
    m = lambda a, b: ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)        # noqa: E731
    p01, p12, p23 = m(c[0], c[1]), m(c[1], c[2]), m(c[2], c[3])
    a, b = m(p01, p12), m(p12, p23)
    mid = m(a, b)
    return [[c[0], p01, a, mid], [mid, b, p23, c[3]]]


def _smooth_start(n):
    """The first point of a closed path: its two handles put in line (the way the hand went on through it) when it is not a corner."""
    i, o = (n[2], n[3]), (n[4], n[5])
    if _len(i) < 1e-9 or _len(o) < 1e-9:
        return
    d = _sub(_unit(o), _unit(i))                           # (the way through the point)
    if _len(d) < 1e-9:
        return
    d = _unit(d)
    if _dot(d, _unit(o)) < math.cos(math.radians(CORNER_DEG / 2)):
        return
    n[2], n[3] = -d[0] * _len(i), -d[1] * _len(i)
    n[4], n[5] = d[0] * _len(o), d[1] * _len(o)


# -- the tool ---------------------------------------------------------------------------------------------------------------
class PencilMixin:
    """The pencil tool's state and events; Preview calls these first while self.pencil is not None.
    self.pencil: {"pts": [canvas px] of the stroke being drawn (None: not drawing), "into": as the pen's}."""

    def pencil_begin(self):
        if not self.interactive or not self.view or self.pencil is not None or self.drag is not None or (
                self.mask_mode and not self.can_draw_node()):
            return False
        self.shape_end()
        self.pen_stop()
        self.pencil = {"pts": None, "into": self._pen_into(), "node": self.mask_group if self.mask_mode else None}
        self.setCursor(Qt.CrossCursor)
        self.pencilToggled.emit(True)
        self.update()
        return True

    def pencil_end(self):
        if self.pencil is None:
            return
        self.pencil = None
        self.unsetCursor()
        self.pencilToggled.emit(False)
        self.update()

    def pencil_press(self, e):
        pc = self.pencil
        if e.button() != Qt.LeftButton:
            return
        pc["pts"] = [tuple(self._to_canvas(e.position()))]
        pc["into"] = self._pen_into()
        if self.can_draw_node():                               # (picked since the tool was: the strokes go into it from here on)
            pc["node"] = self.mask_group
        self.update()

    def pencil_move(self, e):
        pts = self.pencil["pts"]
        if pts is None:
            return
        p = tuple(self._to_canvas(e.position()))
        if math.hypot(p[0] - pts[-1][0], p[1] - pts[-1][1]) >= 0.5 * self._k():
            pts.append(p)
            self.update()

    def pencil_release(self, e):
        pc = self.pencil
        pts, pc["pts"] = pc["pts"], None
        if pts is None or e.button() != Qt.LeftButton:
            return
        pts.append(tuple(self._to_canvas(e.position())))
        got = fit_path(pts, self._k(), closing=not e.modifiers() & Qt.AltModifier)
        self.update()
        if got is None:
            return
        paths, into = [got], pc.get("into")
        box = self.drawn_node_box() if pc.get("node") else None
        if box is not None:                                    # (a 路徑 node is selected: one more part of it)
            held = self.mask_of(box.clip)
            parts = self._across(paths, *self.mask_frame(box, held))
            if parts:
                self.paramsCommitted.emit(box.clip["id"], self.mask_group, {"paths": list(held.get("paths") or []) + parts})
        elif into is not None:                                   # drawn in an entered group: into it, in its canvas
            gid, xf = into
            inv, ok = xf.inverted() if xf is not None else (None, True)
            if ok:
                self.pencilFinishedIn.emit(mapped(paths, inv) if inv is not None else paths, gid)
        else:
            self.pencilFinished.emit(paths)

    def pencil_key(self, e):
        """The action of key e while the pencil is on (a function), or None."""
        if e.key() == Qt.Key_Escape:
            return self._pencil_cancel
        return None

    def _pencil_cancel(self):
        if self.pencil["pts"] is not None:
            self.pencil["pts"] = None
            self.update()
        else:
            self.pencil_end()

    def paint_pencil(self, p, k):
        pts = self.pencil["pts"]
        if not pts or len(pts) < 2:
            return
        poly = QPolygonF([QPointF(x, y) for x, y in pts])
        p.setBrush(Qt.NoBrush)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#111114"), 3 * k, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline(poly)
        p.setPen(QPen(QColor(PEN_COLOR), 1.5 * k, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline(poly)
