"""The gradient's handles on the canvas (Figma's / Lunacy's): while the colour picker shows a gradient, its shape is drawn over
what it paints and can be dragged there.

    ●───────■───────■───────○      from (●) and to (○): a linear gradient runs between them; a radial / diamond one has its centre
    ┊                               at from and the end of one axis at to, and the end of its other axis at side (┊ ◆); an angular
    ◆                               one turns round from, starting towards to. The stops (■) lie along from -> to in their
                                    colours: dragged along it they move, a double click on the line adds one.

Dragging the centre of a radial / diamond / angular gradient moves all of it; dragging to turns it and dragging side sizes it,
both axes together (its shape kept); with Shift held only that axis changes (to: side keeps its length, square to it). Every drag writes the gradient's shape out (*_ggeo,
assets.gradient_geo) and its stops - through the target's apply, the same undo step as the picker's edits.

The target (target()) is what DesignPanel.gradient_target gives: None when no gradient is being edited, else
{"pre", "paint" (assets.at parameters), "size" (w, h of the box the shape is in), "xf" (that box's 0 - 1 fractions -> widget
px), "apply" (fn({asset key: value})), "selected" (the picker's selected stop), "select" (fn(i))}.
"""
import math

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen

from kiasecut import assets

GRAB = 7            # how near (widget px) a handle is grabbed
DOT = 5             # a handle's radius
STOP = 6            # a stop's half size
INK = "#4c8dff"


def _q(c):
    return QColor.fromRgbF(*[min(1.0, max(0.0, float(v))) for v in assets.to_rgba(c)])


class GradientHandles(QObject):
    def __init__(self, canvas, target=lambda: None):
        super().__init__(canvas)
        self.canvas = canvas
        self.target = target
        self.drag = None                    # {"what": "from" / "to" / "side" / ("stop", i), "geo", "stops"}
        pv = canvas.preview
        pv.installEventFilter(self)         # (installed after the canvas's own filter: asked first)
        under = pv.paint_over
        pv.paint_over = lambda p: (under(p), self.paint(p))

    # -- where things are ------------------------------------------------------------------------------
    def state(self):
        """(target, gtype, geo, stops, {name: widget point}) or None."""
        t = self.target()
        if not t:
            return None
        gtype, geo, stops = assets.gradient_geo(t["paint"], t["pre"], *t["size"])
        if self.drag is not None:
            geo, stops = self.drag["geo"], self.drag["stops"]
        xf = t["xf"]
        pts = {"from": xf.map(QPointF(geo[0], geo[1])), "to": xf.map(QPointF(geo[2], geo[3]))}
        if gtype != "linear":
            pts["side"] = xf.map(QPointF(geo[4], geo[5]))
        return t, gtype, geo, stops, pts

    @staticmethod
    def _along(pts, x):
        a, b = pts["from"], pts["to"]
        return QPointF(a.x() + (b.x() - a.x()) * x, a.y() + (b.y() - a.y()) * x)

    def hit(self, pos):
        """What is under widget point pos: "from" / "to" / "side", ("stop", i), "line" or None."""
        st = self.state()
        if st is None:
            return None
        _t, _g, _geo, stops, pts = st
        near = lambda q: math.hypot(q.x() - pos.x(), q.y() - pos.y()) <= GRAB        # noqa: E731
        for i, (x, _c) in enumerate(stops):
            if near(self._along(pts, min(1.0, max(0.0, float(x))))) and 0.0 < float(x) < 1.0:
                return ("stop", i)
        for name in ("to", "side", "from"):
            if name in pts and near(pts[name]):
                return name
        for i, (x, _c) in enumerate(stops):                   # (a stop at an end: under the end's handle, grabbed after it)
            if near(self._along(pts, min(1.0, max(0.0, float(x))))):
                return ("stop", i)
        a, b = pts["from"], pts["to"]
        dx, dy = b.x() - a.x(), b.y() - a.y()
        n = dx * dx + dy * dy
        if n > 1e-9:
            u = ((pos.x() - a.x()) * dx + (pos.y() - a.y()) * dy) / n
            if 0.0 <= u <= 1.0 and abs((pos.x() - a.x()) * dy - (pos.y() - a.y()) * dx) / math.sqrt(n) <= GRAB:
                return "line"
        return None

    def _frac(self, t, pos):
        inv, ok = t["xf"].inverted()
        q = inv.map(QPointF(pos))
        return q.x(), q.y()

    def _u(self, pts, pos):
        a, b = pts["from"], pts["to"]
        dx, dy = b.x() - a.x(), b.y() - a.y()
        n = dx * dx + dy * dy or 1e-9
        return min(1.0, max(0.0, ((pos.x() - a.x()) * dx + (pos.y() - a.y()) * dy) / n))

    # -- painting --------------------------------------------------------------------------------------
    def paint(self, p):
        st = self.state()
        if st is None:
            return
        t, gtype, _geo, stops, pts = st
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        for pen in (QPen(QColor(0, 0, 0, 120), 3), QPen(QColor("#ffffff"), 1.5)):
            p.setPen(pen)
            p.drawLine(pts["from"], pts["to"])
            if "side" in pts:
                pen.setStyle(Qt.DashLine)
                p.setPen(pen)
                p.drawLine(pts["from"], pts["side"])
        sel = t.get("selected", -1)
        for i, (x, c) in enumerate(stops):
            q = self._along(pts, min(1.0, max(0.0, float(x))))
            p.setPen(QPen(QColor(INK) if i == sel else QColor("#ffffff"), 2))
            p.setBrush(_q(c))
            p.drawRect(QRectF(q.x() - STOP, q.y() - STOP, 2 * STOP, 2 * STOP))
        for name, q in pts.items():
            p.setPen(QPen(QColor(INK), 2))
            p.setBrush(QColor("#ffffff") if name != "to" else QColor(INK))
            if name == "side":
                p.drawRect(QRectF(q.x() - DOT + 1, q.y() - DOT + 1, 2 * DOT - 2, 2 * DOT - 2))
            else:
                p.drawEllipse(q, DOT, DOT)
        p.restore()

    # -- the mouse -------------------------------------------------------------------------------------
    def eventFilter(self, obj, e):
        et = e.type()
        if et in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick) and e.button() == Qt.LeftButton:
            what = self.hit(e.position())
            if what is None:
                return False
            t, gtype, geo, stops, pts = self.state()
            stops = [[float(x), assets.to_rgba(c)] for x, c in stops]
            if what == "line":
                if et != QEvent.MouseButtonDblClick:
                    return True                                   # (a single click on the line: nothing - not a pick under it)
                u = self._u(pts, e.position())
                stops.append([u, _colour_at(stops, u)])
                stops.sort(key=lambda s: s[0])
                i = min(range(len(stops)), key=lambda k: abs(stops[k][0] - u))
                self._write(t, geo, stops, gtype)
                t["select"](i)
                return True
            if isinstance(what, tuple):
                t["select"](what[1])
            self.drag = {"what": what, "geo": list(geo), "geo0": list(geo), "stops": stops, "gtype": gtype, "target": t,
                         "stop": stops[what[1]] if isinstance(what, tuple) else None}
            return True
        if et == QEvent.MouseMove and self.drag is not None:
            self._dragged(e.position(), bool(e.modifiers() & Qt.ShiftModifier))
            return True
        if et == QEvent.MouseMove:
            if self.target() is not None:
                self.canvas.preview.setCursor(Qt.PointingHandCursor if self.hit(e.position()) is not None else Qt.ArrowCursor)
            return False
        if et == QEvent.MouseButtonRelease and self.drag is not None:
            self.drag = None
            self.canvas.preview.update()
            return True
        return False

    def _dragged(self, pos, apart=False):
        """(apart - Shift held: a radial / diamond / angular gradient's to or side changes that axis alone; else both axes
        grow and shrink together, its shape kept)"""
        d = self.drag
        t, geo, gtype = d["target"], list(d["geo0"]), d["gtype"]        # (from where it was at the press, however it went since)
        w, h = t["size"]
        fx, fy = self._frac(t, pos)
        what = d["what"]
        if isinstance(what, tuple):
            st = self.state()
            u = self._u(st[4], pos)
            d["stop"][0] = round(u, 4)
            d["stops"].sort(key=lambda s: s[0])
            t["select"](next(i for i, s in enumerate(d["stops"]) if s is d["stop"]))
        elif what == "from":
            if gtype == "linear":
                geo[0], geo[1] = fx, fy
            else:
                dx, dy = fx - geo[0], fy - geo[1]
                geo[:] = [geo[0] + dx, geo[1] + dy, geo[2] + dx, geo[3] + dy, geo[4] + dx, geo[5] + dy]
        elif what == "to":
            if gtype == "linear":
                geo[2], geo[3] = fx, fy
            else:                                          # (turned: side square to it, as long as it was - or, both axes
                side = math.hypot((geo[4] - geo[0]) * w, (geo[5] - geo[1]) * h)          #  together, as much longer as to)
                ax, ay = (fx - geo[0]) * w, (fy - geo[1]) * h
                n = math.hypot(ax, ay) or 1e-9
                if not apart:
                    side *= n / (math.hypot((geo[2] - geo[0]) * w, (geo[3] - geo[1]) * h) or 1e-9)
                geo[2], geo[3] = fx, fy
                geo[4], geo[5] = geo[0] + (-ay / n) * side / w, geo[1] + (ax / n) * side / h
        else:                                              # side: only its length, along the square to `to`
            ax, ay = (geo[2] - geo[0]) * w, (geo[3] - geo[1]) * h
            n = math.hypot(ax, ay) or 1e-9
            px, py = -ay / n, ax / n
            k = max(1e-3, (fx - geo[0]) * w * px + (fy - geo[1]) * h * py)
            if not apart:                                  # (to as much longer as side: the shape kept)
                was = math.hypot((geo[4] - geo[0]) * w, (geo[5] - geo[1]) * h) or 1e-9
                geo[2], geo[3] = geo[0] + (geo[2] - geo[0]) * k / was, geo[1] + (geo[3] - geo[1]) * k / was
            geo[4], geo[5] = geo[0] + px * k / w, geo[1] + py * k / h
        if gtype == "linear":                              # (side kept square to the line: what turning it again needs)
            ax, ay = (geo[2] - geo[0]) * w, (geo[3] - geo[1]) * h
            geo[4], geo[5] = geo[0] - ay / w, geo[1] + ax / h
        d["geo"] = geo
        self._write(t, geo, d["stops"], gtype)
        self.canvas.preview.update()

    def _write(self, t, geo, stops, gtype):
        w, h = t["size"]
        st = [[round(float(x), 4), [round(v, 4) for v in c]] for x, c in stops]
        pre = t["pre"]
        t["apply"]({pre + "_ggeo": [round(v, 6) for v in geo], pre + "_angle": round(assets.geo_angle(geo, w, h), 4),
                    pre + "_stops": st, ("color" if pre == "fill" else "stroke_color"): st[0][1]})


def _colour_at(stops, x):
    if x <= stops[0][0]:
        return list(stops[0][1])
    for (x0, c0), (x1, c1) in zip(stops, stops[1:]):
        if x <= x1:
            k = (x - x0) / (x1 - x0) if x1 > x0 else 0.0
            return [a + (b - a) * k for a, b in zip(c0, c1)]
    return list(stops[-1][1])
