"""移動路線 on the preview: the way the selected clips go round the playhead (使用習慣's trail_s seconds either side), a tick at every frame and a dot at
every keyframe of 位置. Nothing of it can be picked or dragged.

motiontrail.py works the places out, on a thread of its own, from the view the player draws; what was drawn last stays until the new places
are there. It is drawn by the preview's paint_over hook, under the frames and handles, and only where they are drawn: not in
Preview.paint_editing, which is what 在 OBS 顯示編輯畫面 sends (kiaselive/follow.py)."""
import math
import traceback

import numpy as np
import shiboken6
from PySide6.QtCore import QLineF, QObject, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF

from .. import crashreport, motiontrail
from . import habits, touch
from .newestjob import NewestJob

TICK_PX = 3.0                   # how far a tick reaches to either side of the line, on the screen
ROUND_PX = 12                   # screen px kept round the lines in their picture (the ticks and the dots reach past them)


class Worker(NewestJob):
    """Works parts out on a thread of its own (what a job had not done when a newer one came is asked for again)."""
    NAME = "motion trail"
    done = Signal(object)                          # the Trails that have all that is shown of them, or that failed

    def work(self, trails, ids, shown, ahead):
        """ids: the clips; shown: the parts that are shown; ahead: those that come next."""
        try:
            for n in (*shown, *ahead):
                if self.waiting is not None:
                    return
                trails.fill(ids, n)
                if n == shown[-1]:
                    self._tell(trails)
        except Exception as exc:                   # (said, and not tried again for this view: the preview goes on without the line)
            traceback.print_exception(exc)
            crashreport.write_exception("a motion path that could not be worked out", type(exc), exc, exc.__traceback__)
            trails.failed = True
            self._tell(trails)

    def _tell(self, trails):
        if shiboken6.isValid(self):                # (the window may be gone by now)
            self.done.emit(trails)


class Piece:
    """The way of one clip over one part, ready to draw. k: canvas px per screen px."""

    def __init__(self, first, rows, before, after, times, k):
        """first: the number of its first frame; rows: its places (Trails.points); before, after: the row next to them on either side, or
        None when it is not known (the ticks at the ends go by them)."""
        n = len(rows)
        self.points = [None] * n                           # QPointF of each frame; None where the clip does not show
        self.across = [None] * n                           # its tick; None as well where it rests all along (its tick is the part's it stopped in)
        whole = np.concatenate([r for r in (before, rows, after) if r is not None])
        lead = 0 if before is None else 1
        gone = np.isnan(whole[:, 0])
        edges = [0, *(np.flatnonzero(np.diff(gone)) + 1).tolist(), len(whole)]
        for i, j in zip(edges, edges[1:]):
            if gone[i]:
                continue
            xy = whole[i:j, :2]
            across = motiontrail.ticks(xy)
            ends = None if across is None else ((xy - across * TICK_PX * k).tolist(), (xy + across * TICK_PX * k).tolist())
            for m, (x, y) in enumerate(xy.tolist()):
                at = i + m - lead
                if 0 <= at < n:
                    self.points[at] = QPointF(x, y)
                    if ends is not None:
                        self.across[at] = QLineF(*ends[0][m], *ends[1][m])
        self.dots = [(first + i, QPointF(x, y)) for i, x, y in motiontrail.key_places(whole[lead:], times) if i < n]


def shape_of(pieces, first, lo, hi):
    """([(the line, its ticks)], one for each stretch the clip shows in, [the dots]) of frames lo .. hi; pieces: one after another, from frame
    first."""
    points = [q for piece in pieces for q in piece.points][lo - first:hi - first + 1]
    across = [a for piece in pieces for a in piece.across][lo - first:hi - first + 1]
    out, i = [], 0
    while i < len(points):
        if points[i] is None:
            i += 1
            continue
        j = i
        while j < len(points) and points[j] is not None:
            j += 1
        out.append((QPolygonF(points[i:j]), [a for a in across[i:j] if a is not None]))
        i = j
    return out, [q for piece in pieces for at, q in piece.dots if lo <= at <= hi]


class MotionTrail(QObject):
    def __init__(self, win, preview):
        super().__init__(win)
        self.win, self.preview = win, preview
        self.trails = None                 # motiontrail.Trails of the view the places are of
        self.ids = ()                      # the clips selected when ...
        self.keys = {}                     # ... their keyframes were looked up: {clip id: [us from its start]}
        self.asked = None                  # what the worker was asked for last
        self.pieces = {}                   # {(clip id, part number, whether the part before / after it was there): Piece} of the parts shown
        self.pieces_of = None              # ... what they were made from, but for the parts: another view, selection or zoom makes them anew
        self.shapes = {}                   # what is drawn: {clip id: [(line, ticks)], [dots]}
        self.shapes_of = None              # ... and what it was made from
        self.canvas = None                 # ... and the size of its canvas
        self.picture = None                # shapes as they are drawn: (QImage, where it lies on the preview); painted again, it is only put down
        self.picture_of = None             # ... and what it was made from
        self.worker = Worker(self)
        self.worker.done.connect(self._done)
        preview.paint_over = self.paint

    # -- what it is of ---------------------------------------------------------------------------------------------------
    def view(self):
        """The view the places are worked out from: the player's newest. While a value is dragged its view has that value at every time
        (liveedit.Holds.apply), so a clip with keyframes would stand still: the one from before stays until it is let go."""
        worker = self.win.player.worker
        given = worker.new_view            # (read once: the player's thread takes it away)
        view = given[0] if given is not None else worker.view
        if view is not None and view.get("laying"):
            held = self.win.sync.holds.values.values()
            if not held or not all(h.whole for h in held):
                return self.trails.view if self.trails is not None else None
        return view

    def forget(self):
        self.trails, self.ids, self.keys, self.asked, self.canvas = None, (), {}, None, None
        self.pieces, self.pieces_of, self.shapes, self.shapes_of = {}, None, {}, None
        self.picture = self.picture_of = None

    def _done(self, trails):
        if trails is self.trails:
            self.preview.update()

    def _follow(self):
        """Bring what is drawn up to date, or ask for what it needs."""
        pv = self.preview
        ids = pv.selected_ids
        view = self.view() if ids else None
        if view is None:
            self.forget()
            return
        fresh = self.trails is None or self.trails.view is not view
        if fresh:
            self.trails = motiontrail.Trails(view)
        if fresh or self.ids != ids:
            self.ids = frozenset(ids)
            holds = self.win.sync.holds if view.get("laying") else None        # (a curve being changed: with the keys it has now)
            self.keys = {c["id"]: motiontrail.key_times(holds.clip(c, 0) if holds is not None else c)
                         for c in self.win.timeline.selected_clips()}
        trails = self.trails
        lo, hi = trails.window(pv.t_us, habits.state["trail_s"])
        made_from = (trails, self.ids, lo, hi, pv._k())
        if self.shapes_of == made_from:            # (painted again for something else: a mouse move)
            return
        if trails.failed:                          # (what was drawn is of another view or time: none is better than a wrong one)
            self.shapes, self.shapes_of = {}, made_from
            return
        shown, ahead = trails.parts_of(lo, hi), trails.parts_of(hi + 1, min(hi + trails.step, trails.frames - 1))
        lacks = trails.missing(self.ids, shown)
        if (lacks or trails.missing(self.ids, ahead)):
            want = (trails, self.ids, shown, ahead)
            if self.asked != want:
                self.asked = want
                self.worker.submit(*want)
        if lacks:                                  # (not there yet: what was drawn stays, on the same canvas)
            if self.canvas != (pv.W, pv.H):
                self.shapes, self.shapes_of = {}, None
            return
        self.shapes = {cid: shape_of(pieces, shown[0] * trails.step, lo, hi) for cid, pieces in self._make_pieces(shown, pv._k()).items()
                       if motiontrail.moves(trails.points(cid, lo, hi))}
        self.shapes_of, self.canvas = made_from, (pv.W, pv.H)
        trails.trim(self.ids, (*shown, *ahead))

    def _make_pieces(self, shown, k):
        """{clip id: the Pieces of the parts shown}: those there are stay, so that as it plays only the part that comes in is made."""
        trails, step, out = self.trails, self.trails.step, {}
        made_from = (trails, self.ids, k)
        had = self.pieces if self.pieces_of == made_from else {}
        self.pieces, self.pieces_of = {}, made_from
        for cid in self.ids.difference(trails.still):
            for n in shown:
                key = cid, n, (cid, n - 1) in trails.parts, (cid, n + 1) in trails.parts       # (the working thread adds to them meanwhile)
                piece = had.get(key)
                if piece is None:
                    at = n * step
                    piece = Piece(at, trails.points(cid, at, at + step - 1), trails.points(cid, at - 1, at - 1) if key[2] else None,
                                  trails.points(cid, at + step, at + step) if key[3] else None, self.keys.get(cid, ()), k)
                self.pieces[key] = piece
                out.setdefault(cid, []).append(piece)
        return out

    # -- drawing ---------------------------------------------------------------------------------------------------------
    def paint(self, p):
        """The preview's paint_over (p counts in widget px)."""
        pv = self.preview
        if not pv.interactive or not pv.show_guides or pv.pen is not None or pv.mask_mode:    # (no frame round the clip either)
            return
        self._follow()
        shown = tuple(cid for cid in self.shapes if cid in pv.selected_ids)
        if not shown:
            self.picture = self.picture_of = None
            return
        r, dpr = pv.canvas_rect(), pv.devicePixelRatioF()
        made_from = (self.shapes, shown, r, pv.size(), dpr, pv.multi(), touch.scale())
        if self.picture_of is None or self.picture_of[0] is not self.shapes or self.picture_of[1:] != made_from[1:]:
            self.picture, self.picture_of = self._draw([self.shapes[cid] for cid in shown], r, dpr), made_from
        if self.picture is not None:
            img, at = self.picture
            p.drawImage(at, img)

    def _draw(self, shapes, r, dpr):
        """(shapes drawn on a clear picture in the screen's own px, where on the preview it goes), as big as they and the preview have in
        common; None when they have nothing."""
        pv, k = self.preview, self.preview._k()
        x, y = r.width() / pv.W, r.height() / pv.H
        around = [line.boundingRect() for runs, _dots in shapes for line, _across in runs]
        l, t = min(q.left() for q in around) * x + r.x() - ROUND_PX, min(q.top() for q in around) * y + r.y() - ROUND_PX
        right, b = max(q.right() for q in around) * x + r.x() + ROUND_PX, max(q.bottom() for q in around) * y + r.y() + ROUND_PX
        seen = QRectF(QPointF(l, t), QPointF(right, b)).intersected(QRectF(pv.rect()))
        if seen.isEmpty():
            return None
        box = QRect(math.floor(seen.left() * dpr), math.floor(seen.top() * dpr), math.ceil(seen.width() * dpr) + 1, math.ceil(seen.height() * dpr) + 1)
        img = QImage(box.size(), QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(-box.x(), -box.y())
        p.scale(dpr, dpr)
        p.translate(r.x(), r.y())
        p.scale(x, y)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(pv.marks["multi" if pv.multi() else "frame"]), 1 * k))
        for runs, _dots in shapes:
            for line, across in runs:
                p.drawPolyline(line)
                p.drawLines(across)
        for _runs, dots in shapes:
            for q in dots:
                pv._handle(p, q, k, round_=True)
        p.end()
        img.setDevicePixelRatio(dpr)
        return img, QPointF(box.x() / dpr, box.y() / dpr)
