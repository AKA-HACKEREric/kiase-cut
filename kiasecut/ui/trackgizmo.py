"""The 追蹤 points on the preview (動態追蹤, tracking.py): while the 追蹤 panel is open on a video clip, each point shows as two
boxes round a cross - the pattern it looks for (inner) and how far it looks (outer) - over the clip, through its transform. Drag a
point (anywhere inside its inner box) to put it there at this frame; tracking starts from where the points are. A click anywhere
else on the preview does what it always does. The four points of a plane are joined by lines, numbered 1 - 4 (upper left,
upper right, lower right, lower left).

The window sets track_view (TrackControl): {"clip_id", "points": [[u, v]] (0 - 1 across the clip's picture, y down), "size",
"search" (fractions of the picture's width), "n", "busy" (tracking now: nothing is dragged)} or None. A drag ends in
trackPointsMoved([[u, v], ...]).
"""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen, QPolygonF

from . import touch


COLOURS = ("#ffd34d", "#4fc3f7", "#ff7ab6", "#8cf27a")


class TrackMixin:
    track_view = None
    track_drag = None

    def set_track_view(self, view):
        self.track_view = view
        if view is None:
            self.track_drag = None
        self.update()

    def _track_frame(self):
        """(the clip's box, its frame -> the preview's canvas) when the tracked clip is the selected one showing now, else None."""
        tv = self.track_view
        if not tv:
            return None
        box = self.selected_box()
        if box is None or box.clip["id"] != tv["clip_id"]:
            return None
        return box, box.cxf()

    def _track_pt(self, box, xf, u, v):
        return xf.map(QPointF((u - 0.5) * box.dw, (v - 0.5) * box.dh))

    def _track_poly(self, box, xf, u, v, frac):
        """A box `frac` of the picture's width across round (u, v), as it shows (a polygon: the clip may be turned)."""
        hw = frac * box.dw / 2
        c = QPointF((u - 0.5) * box.dw, (v - 0.5) * box.dh)
        return QPolygonF([xf.map(c + QPointF(dx, dy)) for dx, dy in ((-hw, -hw), (hw, -hw), (hw, hw), (-hw, hw))])

    def paint_track(self, p, k):
        got = self._track_frame()
        if got is None:
            return
        box, xf = got
        tv = self.track_view
        pts = tv["points"]
        if self.track_drag is not None:
            pts = self.track_drag["points"]
        p.save()
        p.setBrush(Qt.NoBrush)
        if tv["n"] == 4 and len(pts) == 4:
            p.setPen(QPen(QColor(255, 255, 255, 110), 1 * k, Qt.DashLine))
            p.drawPolygon(QPolygonF([self._track_pt(box, xf, u, v) for u, v in pts]))
        f = p.font()
        f.setPixelSize(max(1, round(12 * k)))
        p.setFont(f)
        for i, (u, v) in enumerate(pts):
            col = QColor(COLOURS[i % len(COLOURS)])
            c = self._track_pt(box, xf, u, v)
            p.setPen(QPen(col, 1.5 * k))
            p.drawPolygon(self._track_poly(box, xf, u, v, tv["size"]))
            p.setPen(QPen(col, 1 * k, Qt.DashLine))
            p.drawPolygon(self._track_poly(box, xf, u, v, tv["search"]))
            p.setPen(QPen(col, 1.2 * k))
            r = 5 * k
            p.drawLine(c - QPointF(r, 0), c + QPointF(r, 0))
            p.drawLine(c - QPointF(0, r), c + QPointF(0, r))
            if len(pts) > 1:
                p.setPen(col)
                p.drawText(QRectF(c.x() + 6 * k, c.y() - 18 * k, 30 * k, 14 * k), Qt.AlignLeft | Qt.AlignVCenter, str(i + 1))
        p.restore()

    def _track_hit(self, pos):
        """The number of the point whose inner box holds the screen point pos, or None."""
        got = self._track_frame()
        if got is None or self.track_view.get("busy"):
            return None
        box, xf = got
        x, y = self._to_canvas(pos)
        q = QPointF(x, y)
        tv = self.track_view
        for i in reversed(range(len(tv["points"]))):
            u, v = tv["points"][i]
            poly = self._track_poly(box, xf, u, v, max(tv["size"], 14 * touch.scale() * self._k() / max(box.dw, 1.0)))
            if poly.containsPoint(q, Qt.OddEvenFill):
                return i
        return None

    def track_press(self, e):
        """A press on a point starts dragging it (True: taken)."""
        if e.button() != Qt.LeftButton:
            return False
        i = self._track_hit(e.position())
        if i is None:
            return False
        box, xf = self._track_frame()
        inv, ok = xf.inverted()
        if not ok:
            return False
        x, y = self._to_canvas(e.position())
        q = inv.map(QPointF(x, y))
        u, v = self.track_view["points"][i]
        self.track_drag = {"i": i, "inv": inv, "box": box, "points": [list(p) for p in self.track_view["points"]],
                           "grab": (u - (q.x() / box.dw + 0.5), v - (q.y() / box.dh + 0.5))}
        self.setCursor(Qt.ClosedHandCursor)
        return True

    def track_move(self, e):
        d = self.track_drag
        x, y = self._to_canvas(e.position())
        q = d["inv"].map(QPointF(x, y))
        b = d["box"]
        d["points"][d["i"]] = [round(q.x() / b.dw + 0.5 + d["grab"][0], 6), round(q.y() / b.dh + 0.5 + d["grab"][1], 6)]
        self.update()

    def track_release(self, _e):
        d, self.track_drag = self.track_drag, None
        self.unsetCursor()
        if d is not None and d["points"] != self.track_view["points"]:
            self.track_view = dict(self.track_view, points=d["points"])
            self.trackPointsMoved.emit(d["points"])
        self.update()

    def track_hover(self, pos):
        """The open hand over a point (True: the cursor was set)."""
        if self._track_hit(pos) is not None:
            self.setCursor(Qt.OpenHandCursor)
            return True
        return False
