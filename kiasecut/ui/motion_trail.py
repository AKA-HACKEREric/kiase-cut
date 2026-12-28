"""移動路線 on the preview: the way the selected clips go round the playhead (使用習慣's trail_s seconds either side), a tick at every frame and a dot at
every keyframe of 位置. Nothing of it can be picked or dragged.

motiontrail.py works the places out, on a thread of its own, from the view the player draws; what was drawn last stays until the new places
are there. It is drawn by the preview's paint_over hook, under the frames and handles, and only where they are drawn: not in
Preview.paint_editing, which is what 在 OBS 顯示編輯畫面 sends (kiaselive/follow.py)."""
import sys
import threading
import traceback

import numpy as np
from PySide6.QtCore import QLineF, QObject, QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF

from .. import motiontrail
from . import habits

TICK_PX = 3.0                   # how far a tick reaches to either side of the line, on the screen


class Worker(QObject):
    """Works parts out on a thread of its own: the newest request only (what an older one had not done is asked for again)."""
    done = Signal(object)                          # the Trails that have all that is shown of them

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lock = threading.Condition()
        self.waiting = None                        # (trails, clip ids, the parts shown, the parts that come next)
        self.busy = False
        self.runner = None

    def submit(self, *job):
        with self.lock:
            self.waiting = job
            if self.runner is None or not self.runner.is_alive():
                self.runner = threading.Thread(target=self._run, name="motion trail", daemon=True)
                self.runner.start()
            self.lock.notify()

    def _run(self):
        while True:
            with self.lock:
                self.busy = False
                if self.waiting is None:
                    self.lock.wait(timeout=5.0)
                    if self.waiting is None:
                        self.runner = None
                        return
                job, self.waiting = self.waiting, None
                self.busy = True
            try:
                self._work(*job)
            except Exception:                      # (said, and not tried again for this view: the preview goes on without the line)
                traceback.print_exc(file=sys.stderr)
                job[0].failed = True
            job = None                             # (the view is not kept while nothing is asked for)

    def _work(self, trails, ids, shown, ahead):
        for n in (*shown, *ahead):
            if self.waiting is not None:
                return
            trails.fill(ids, n)
            if n == shown[-1]:
                self.done.emit(trails)
        trails.trim(set(ids), (*shown, *ahead))

    def idle(self):
        with self.lock:
            return self.waiting is None and not self.busy


class Strip:
    """The way of one clip over some parts, ready to draw a window of. k: canvas px per screen px."""

    def __init__(self, first, rows, times, k):
        self.first, self.rows = first, rows                # (the frame of the first row)
        self.runs = []                                     # [(first frame, [points], [ticks])], one for each stretch the clip shows in
        gone = np.isnan(rows[:, 0])
        edges = [0, *(np.flatnonzero(np.diff(gone)) + 1).tolist(), len(rows)]
        for i, j in zip(edges, edges[1:]):
            if not gone[i]:
                xy = rows[i:j, :2]
                across = motiontrail.ticks(xy) * TICK_PX * k
                self.runs.append((first + i, [QPointF(x, y) for x, y in xy.tolist()],
                                  [QLineF(*a, *b) for a, b in zip((xy - across).tolist(), (xy + across).tolist())]))
        self.dots = [(first + i, QPointF(x, y)) for i, x, y in motiontrail.key_places(rows, times)]

    def moves(self, lo, hi):
        return motiontrail.moves(self.rows[lo - self.first:hi - self.first + 1])

    def shape(self, lo, hi):
        """([(the line, its ticks)], [the dots]) of frames lo .. hi."""
        out = []
        for at, points, across in self.runs:
            i, j = max(0, lo - at), max(0, hi - at + 1)
            if points[i:j]:
                out.append((QPolygonF(points[i:j]), across[i:j]))
        return out, [q for i, q in self.dots if lo <= i <= hi]


class MotionTrail(QObject):
    def __init__(self, win, preview):
        super().__init__(win)
        self.win, self.preview = win, preview
        self.trails = None                 # motiontrail.Trails of the view the places are of
        self.ids = ()                      # the clips selected when ...
        self.keys = {}                     # ... their keyframes were looked up: {clip id: [us from its start]}
        self.asked = None                  # what the worker was asked for last
        self.strips = {}                   # {clip id: Strip} of the parts that are shown: as it plays, the window only slides along them
        self.strips_of = None              # ... what they were made from
        self.shapes = {}                   # what is drawn: {clip id: [(line, ticks)], [dots]}
        self.shapes_of = None              # ... and what it was made from
        self.canvas = None                 # ... and the size of its canvas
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
        self.strips, self.strips_of, self.shapes, self.shapes_of = {}, None, {}, None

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
        shown, ahead = trails.parts_of(lo, hi), trails.parts_of(hi + 1, min(hi + trails.step, trails.frames - 1))
        lacks = trails.missing(self.ids, shown)
        if (lacks or trails.missing(self.ids, ahead)) and not trails.failed:
            want = (trails, self.ids, shown, ahead)
            if self.asked != want:
                self.asked = want
                self.worker.submit(*want)
        if lacks:                                  # (not there yet: what was drawn stays, on the same canvas)
            if self.canvas != (pv.W, pv.H):
                self.shapes, self.shapes_of = {}, None
            return
        strips_of = (trails, self.ids, shown, pv._k())
        if self.strips_of != strips_of:
            self.strips_of = strips_of
            first, last = shown[0] * trails.step, (shown[-1] + 1) * trails.step - 1
            self.strips = {cid: Strip(first, trails.points(cid, first, last), self.keys.get(cid, ()), pv._k())
                           for cid in self.ids.difference(trails.still)}
        self.shapes_of, self.canvas = made_from, (pv.W, pv.H)
        self.shapes = {cid: s.shape(lo, hi) for cid, s in self.strips.items() if s.moves(lo, hi)}

    # -- drawing ---------------------------------------------------------------------------------------------------------
    def paint(self, p):
        """The preview's paint_over (p counts in widget px)."""
        pv = self.preview
        if not pv.interactive or not pv.show_guides or pv.pen is not None or pv.mask_mode:    # (no frame round the clip either)
            return
        self._follow()
        shapes = [self.shapes[cid] for cid in self.shapes if cid in pv.selected_ids]
        if not shapes:
            return
        r, k = pv.canvas_rect(), pv._k()
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(r.x(), r.y())
        p.scale(r.width() / pv.W, r.height() / pv.H)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(pv.marks["multi" if pv.multi() else "frame"]), 1 * k))
        for runs, _dots in shapes:
            for line, across in runs:
                p.drawPolyline(line)
                p.drawLines(across)
        for _runs, dots in shapes:
            for q in dots:
                pv._handle(p, q, k, round_=True)
