"""移動路線 on the preview: the way the selected clips go round the playhead (使用習慣's trail_s seconds either side), a tick at every frame and a dot at
every keyframe of 位置. Nothing of it can be picked or dragged.

motiontrail.py works the places out, on a thread of its own, from the view the player draws; what was drawn last stays until the new places
are there. While a clip is dragged the way follows as fast as it can be worked out: each view has a Trails of its own, the ways the drag does
not touch are taken from the one before, and what is done is drawn though the mouse is further by then. No mouse move waits for it. It is drawn by the preview's paint_over hook, under the frames and handles, and only where they are drawn: not in
Preview.paint_editing, which is what 在 OBS 顯示編輯畫面 sends (kiaselive/follow.py)."""
import math
import traceback

import numpy as np
import shiboken6
from PySide6.QtCore import QLineF, QObject, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF

from .. import crashreport, liveedit, motiontrail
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
                if self.waiting is not None and not (trails.live and n in shown):     # (what is being changed is seen through:
                    return                                                              #  with a new one for each mouse move none would ever end)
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
        self.ids = frozenset()             # the clips selected
        self.late = None                   # Trails of a moment ago in a drag, worked out by now
        self.raw = None                    # what of the project the ways go by: (its stamp, the clips, motiontrail.GoesBy, {id: own_piece})
        self.asked = None                  # what the worker was asked for last
        self.pieces = {}                   # {(clip id, part number): (the places of the part, of the one before and after it, key times, Piece)}
        self.pieces_of = None              # ... and the canvas px per screen px they were made for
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
        """The view the places are worked out from: the player's newest; the one there is, when nothing better can be made of that."""
        worker = self.win.player.worker
        given = worker.new_view            # (read once: the player's thread takes it away)
        view = given[0] if given is not None else worker.view
        if view is not None and view.get("laying"):
            sync = self.win.sync
            if not sync.holds.values or sync.recording or any(n[0] == liveedit.RACK and not h.whole for n, h in sync.holds.values.items()):
                return self.trails.source if self.trails is not None else None       # (let go: the edit's view is on its way; ...)
        return view

    def _begin(self, view):
        """The Trails of view, for the clips self.ids."""
        holds = self.win.sync.holds
        if not view.get("laying") or all(h.whole for h in holds.values.values()):   # (a curve being changed: the view has all of it)
            trails = motiontrail.Trails(view)
            trails.stamp = None if view.get("laying") else self.win.project_stamp()
            return trails
        stamp = self.win.project_stamp()
        if self.raw is None or self.raw[:2] != (stamp, self.ids):                    # (once a drag: the project stays as it is)
            self.raw = stamp, self.ids, motiontrail.GoesBy(self.win.container()["tracks"], self.ids), {}
        _stamp, _ids, by, own = self.raw
        clips = by.clips
        held = {n[0] for n in holds.values}
        touched = {cid for cid, needs in by.needs.items() if not needs.isdisjoint(held)}
        over = {}
        for k in set().union(*(by.needs[cid] for cid in touched)):
            if k in held or motiontrail.follows(clips[k]):
                if k not in own:
                    own[k] = motiontrail.own_piece(clips[k])
                over[k] = self._as_held(k, clips[k], own[k]) if k in held else own[k]
        trails = motiontrail.Trails(view, over, by.ways)
        trails.stamp, trails.touched, trails.at_us = stamp, touched, self.win.playhead_us()
        trails.still = {cid for cid in self.ids if cid not in clips} | {cid for cid in touched if by.rests(cid, over)}
        trails.keys = {cid: motiontrail.key_times(over[cid]) for cid in touched if cid in over}
        was = self.trails
        if was is not None and was.stamp == stamp:                                   # (the others go as they went)
            same = self.ids - touched - was.touched
            trails.still |= same & was.still
            trails.scenes = {way: is_one for way, is_one in list(was.scenes.items()) if way == ()}       # (it goes through every clip of the level)
            trails.parts = {key: rows for key, rows in list(was.parts.items()) if key[0] in same}
        return trails

    def _as_held(self, cid, c, own):
        """own (own_piece of clip c) with the values being changed, as the edit will make them."""
        now = self.win.sync.holds.clip(dict(c, **own), self.win.clip_time(cid))
        pivot = self.win.group_pivot_control.shown(cid)
        if pivot is not None:
            now = dict(now, transform=pivot)
        return {**{k: v for k, v in now.items() if v is not c.get(k)}, **{k: now.get(k) for k in own}}

    def forget(self):
        self.trails, self.ids, self.asked, self.canvas, self.late, self.raw = None, frozenset(), None, None, None, None
        self.pieces, self.pieces_of, self.shapes, self.shapes_of = {}, None, {}, None
        self.picture = self.picture_of = None

    def _done(self, trails):
        if trails is self.trails:
            self.preview.update()
        elif trails.live and not trails.failed and self.trails is not None and self.trails.live:
            self.late = trails
            self.preview.update()

    def _follow(self):
        """Bring what is drawn up to date, or ask for what it needs."""
        pv = self.preview
        ids = pv.selected_ids
        view = self.view() if ids else None
        if view is None:
            self.forget()
            return
        if self.ids != ids:
            self.ids = frozenset(ids)
        if self.trails is None or self.trails.source is not view or self._elsewhere():
            self.trails = self._begin(view)
        trails = self.trails
        if not self.ids <= trails.keys.keys():
            holds = self.win.sync.holds if view.get("laying") else None        # (a curve being changed: with the keys it has now)
            for c in self.win.timeline.selected_clips():
                if c["id"] not in trails.keys:
                    trails.keys[c["id"]] = motiontrail.key_times(holds.clip(c, 0) if holds is not None and trails.over is None else c)
            trails.keys.update({cid: [] for cid in self.ids.difference(trails.keys)})
        lo, hi = trails.window(pv.t_us, habits.state["trail_s"])
        made_from = (trails, self.ids, lo, hi, pv._k())
        if self.shapes_of == made_from:            # (painted again for something else: a mouse move)
            return
        if trails.failed:                          # (what was drawn is of another view or time: none is better than a wrong one)
            self.shapes, self.shapes_of = {}, made_from
            return
        shown, ahead = trails.parts_of(lo, hi), trails.parts_of(hi + 1, min(hi + trails.step, trails.frames - 1))
        lacks = trails.missing(self.ids, shown)
        if lacks or trails.missing(self.ids, ahead):
            want = (trails, self.ids, shown, ahead)
            if self.asked != want:
                self.asked = want
                self.worker.submit(*want)
        if not lacks:
            self._show(trails, lo, hi, shown)
            self.shapes_of = made_from
            trails.trim(self.ids, (*shown, *ahead))
            return
        late, self.late = self.late, None
        if late is not None and not late.missing(self.ids, shown):
            self._show(late, lo, hi, shown)
            self.shapes_of = None
        elif self.canvas != (pv.W, pv.H):          # (not there yet: what was drawn stays, on the same canvas)
            self.shapes, self.shapes_of = {}, None

    def _elsewhere(self):
        """Whether the playhead went on while a value is held: it is a keyframe at another time then."""
        sync = self.win.sync
        return self.trails.over is not None and bool(sync.holds.values) and not sync.recording and self.trails.at_us != self.win.playhead_us()

    def _show(self, trails, lo, hi, shown):
        pv = self.preview
        at = trails.frame(pv.t_us)
        self.shapes = {cid: shape_of(pieces, shown[0] * trails.step, lo, hi) for cid, pieces in self._make_pieces(trails, shown, pv._k()).items()
                       if motiontrail.moves(trails.points(cid, lo, hi)) and not trails.in_scene(cid, at)}
        self.canvas = pv.W, pv.H

    def _make_pieces(self, trails, shown, k):
        """{clip id: the Pieces of the parts shown}: those made of the same places stay - as it plays only the part that comes in is made, and
        in a drag only the ways of what is dragged."""
        step, out, parts = trails.step, {}, trails.parts
        had = self.pieces if self.pieces_of == k else {}
        self.pieces, self.pieces_of = {}, k
        for cid in self.ids.difference(trails.still):
            for n in shown:
                rows, before, after = parts[cid, n], parts.get((cid, n - 1)), parts.get((cid, n + 1))      # (looked up once: the working
                times = trails.keys.get(cid, ())                                                           #  thread adds to them meanwhile)
                got = had.get((cid, n))
                if got is None or got[0] is not rows or got[1] is not before or got[2] is not after or got[3] != times:
                    at = n * step
                    got = rows, before, after, times, Piece(at, trails.points(cid, at, at + step - 1),
                                                            trails.points(cid, at - 1, at - 1) if before is not None else None,
                                                            trails.points(cid, at + step, at + step) if after is not None else None, times, k)
                self.pieces[cid, n] = got
                out.setdefault(cid, []).append(got[-1])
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
