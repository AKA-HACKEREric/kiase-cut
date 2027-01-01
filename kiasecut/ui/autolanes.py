"""自動化線: the lanes under the timeline's tracks that show and edit the keyframes of the sound (soundauto.py).

Each lane is one parameter - a track's 音量, 聲像, 靜音, a line to a bus, a number or the 啟用 of any effect, of the clip's effects
too - drawn along the time of the clips above it. A track's lanes lie under it (and under the lanes of its open groups), a
clip's under its track, only as long as the clip; the buses and Master have a line of their own below the last track, and
their lanes under that. On the 聲音 page every channel has its 自動化 button (its lanes open or shut); elsewhere the lanes
that are open show.

A double-click adds a point (on a point: takes it away). Points are dragged along the time (onto frames, clips' edges, the
playhead ...: Ctrl free of them) and up and down (Shift: one of the two); a drag over empty space selects points, Ctrl / Shift
adds to them, Delete removes them. The line between two points is dragged up and down with both of them, with Alt it is bent;
bent points show their handles while selected (Alt: one side alone, Shift: across or up and down alone). A lane with no points is one flat line: the
parameter's plain value. The right button's menu has the curve's shapes, a number to type and copying.

The timeline hands its mouse to press / move / release here while the pointer is in a lane, and asks for the room the lanes
take (extra_h, layout). What was changed goes out as `edited` (and, while it is being dragged, `live`): the window does it.
"""
import bisect
import copy
import math
import time

from PySide6.QtCore import QObject, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QInputDialog

from .. import curves, edit, project, soundauto, soundedit, theme
from ..i18n import N_, tr
from . import systempaste, touch
from .menukeys import Menu

US = 1_000_000
LANE_H, LANE_MIN, LANE_MAX, HEAD_H = 58, 26, 240, 24         # px: a lane, a bus's or Master's own line
PAD = 6                                                     # px kept free over the lane's highest value and under its lowest
POINT, HIT, LINE_HIT = 3.5, 7, 5                              # px
BTN = 18
DRAG_PX = 3
TEXT_MS = 0.1                                               # s: while playing the numbers in the headers change this often
LINE = {"gain": "#e8e8ec", "pan": "#7db4ff", "muted": "#e07a72", "send": "#7fd0a0", "on": "#c9a0f0", "fx": "#f0b060"}
HEAD = {"bus": "#3f6fa8", "master": "#a8473f"}
REC = "#e5484d"


def lane_of(x):
    """A lane as it is kept with the project's view (a list of three strings), or None."""
    return tuple(x) if isinstance(x, (list, tuple)) and len(x) == 3 and all(isinstance(s, str) for s in x) else None


class Shown:
    """A lane that shows now."""

    def __init__(self, lane, spec, param):
        self.lane, self.spec, self.param = lane, spec, param
        self.start = 0                      # where its time 0 is on the timeline (a clip's start), us
        self.length = None                  # how long it is (a clip's), None: without end
        self.row = None                     # the id of the track it lies under, None: at the bottom
        self.locked = False
        self.y, self.h = 0.0, 0.0


class AutoLanes(QObject):
    edited = Signal(str, list)              # the undo step's name, [(lane, plain value or {"keys": ...})]
    live = Signal(list)                     # the same while it is dragged ([]: given up)
    keyAsked = Signal(object)               # lane: a point at the playhead, or the one there away
    shownChanged = Signal()                 # lanes opened or shut

    def __init__(self, timeline):
        super().__init__(timeline)
        self.tl = timeline
        self.lanes = []                     # the lanes opened, in order (kept with the view)
        self.folded = set()                 # targets whose lanes are shut for now
        self.heights = {}                   # lane -> px, set by dragging its edge
        self.found = []                     # [Shown] of those that show now
        self.heads = []                     # [(target, name, y)] of the lines of the buses and Master
        self.extra = {}                     # track id -> px its lanes take
        self.sel = set()                    # {(lane, time)} of the points selected
        self.recording = {}                 # lane -> [(time, value)] being recorded
        self.copied = None                  # [(time after the first, height, value, handles, parameter)]: the points copied last
        self.last = None                    # the lane clicked last: Ctrl+V pastes into it
        self.mutes = {}                     # track id -> 靜音 at the playhead, of those with keyframes
        self.texts, self.told = {}, 0.0     # lane -> the number in its header
        self.follow_items = None            # f(menu, lane): adds what its number can follow (the window's: sound_follow.add_lane_items)
        self.said = str                     # what a number follows, in words

    # -- what shows ---------------------------------------------------------------------------------
    @property
    def proj(self):
        return self.tl.proj

    def view_state(self):
        return {"lanes": [list(x) for x in self.lanes], "folded": [list(x) for x in sorted(self.folded)],
                "heights": [[*k, v] for k, v in self.heights.items()]}

    def set_view_state(self, v):
        if not isinstance(v, dict):
            return
        got = [lane_of(x) for x in v.get("lanes") or ()]
        self.lanes = list(dict.fromkeys(x for x in got if x))
        self.folded = {tuple(x) for x in v.get("folded") or () if isinstance(x, list) and len(x) == 2}
        self.heights = {tuple(x[:3]): min(LANE_MAX, max(LANE_MIN, int(x[3]))) for x in v.get("heights") or ()
                        if isinstance(x, list) and len(x) == 4 and isinstance(x[3], (int, float))}
        self.refresh()

    def refresh(self):
        """The project changed, or which lanes are open: what each one shows is looked up again."""
        proj = self.proj
        self.found, self.extra, self.texts = [], {}, {}
        if proj is None:
            self.heads, self.sel = [], set()
            return
        rows = {t["id"]: t for t in self.tl.rows}
        homes = {}                          # clip id -> the track (of the level) it is on or in
        if any(x[0] == "clip" for x in self.lanes):
            wanted = {x[1] for x in self.lanes if x[0] == "clip"}
            homes = {c["id"]: t for t in self.tl.rows for c in project.walk_clips([t]) if c["id"] in wanted}
        for lane in self.lanes:
            kind, ident, _what = lane
            home = rows.get(ident) if kind == "track" else homes.get(ident) if kind == "clip" else None
            if kind in ("track", "clip") and home is None or (kind, ident) in self.folded:
                continue
            sp = soundauto.spec(proj, lane)
            if sp is None:
                continue                    # (kept: an undo brings the effect back, its lane too)
            one = Shown(lane, sp, soundauto.get(proj, proj, lane))
            if home is not None:
                one.row, one.locked = home["id"], project.locked(home)
            if kind == "clip":
                c = edit.find(proj, ident)[1]
                one.start, one.length = edit.abs_start(proj, ident), c["duration_us"]
            self.found.append(one)
        there = {(s.lane, k[0]) for s in self.found if curves.is_animated(s.param) for k in s.param["keys"]}
        self.sel &= there
        for s in self.found:
            if s.row is not None:
                self.extra[s.row] = self.extra.get(s.row, 0) + self.height_of(s.lane)

    def height_of(self, lane):
        h = self.heights.get(lane)
        return h if h is not None else int(min(LANE_MAX, max(LANE_MIN, round(LANE_H * max(0.7, self.tl.vzoom)))))

    def extra_h(self, track_id):
        return self.extra.get(track_id, 0)

    def _bottom_targets(self):
        """[(target, name)] of the lines under the last track: every bus and Master on the 聲音 page, else those with lanes."""
        if self.proj is None:
            return []
        out = [(("bus", b["id"]), b.get("name") or "Bus") for b in soundedit.buses(self.proj)] + [(("master", ""), "Master")]
        opened = {x[:2] for x in self.lanes}
        return out if self.tl.audio_mode else [(t, n) for t, n in out if t in opened]

    def bottom_h(self):
        targets = self._bottom_targets()
        return HEAD_H * len(targets) + sum(self.height_of(s.lane) for s in self.found if s.row is None)

    def layout(self):
        """Where every lane is on screen, after the timeline knows where its rows are."""
        tl = self.tl
        at = {}
        for i, t in enumerate(tl.rows):
            if t["id"] in self.extra:
                at[t["id"]] = tl.tops[i] + tl.row_h(i) - self.extra[t["id"]]
        y = tl.rows_end
        self.heads = []
        for target, name in self._bottom_targets():
            self.heads.append((target, name, y))
            y += HEAD_H
            for s in self.found:
                if s.lane[:2] == target:
                    s.y, s.h = y, self.height_of(s.lane)
                    y += s.h
        for s in self.found:
            if s.row is not None:
                s.y, s.h = at[s.row], self.height_of(s.lane)
                at[s.row] += s.h

    # -- opening and shutting ------------------------------------------------------------------------
    def _changed(self):
        self.refresh()
        self.tl._layout()
        self.tl.update()
        self.shownChanged.emit()

    def show(self, lanes, on=True):
        """Open these lanes (or shut them)."""
        lanes = [tuple(x) for x in lanes]
        if on:
            self.folded -= {x[:2] for x in lanes}
            self.lanes += [x for x in lanes if x not in self.lanes]
        else:
            self.lanes = [x for x in self.lanes if x not in lanes]
        self._changed()

    def open_of(self, target):
        """The lanes open of a target (shut by its button or not) that there is something to show in."""
        return [x for x in self.lanes if x[:2] == tuple(target) and soundauto.spec(self.proj, x) is not None]

    def toggle(self, target):
        """The 自動化 button: the target's lanes open or shut; with none chosen yet, those that have keyframes, else 音量."""
        target = tuple(target)
        if not self.open_of(target):
            self.show(soundauto.keyed_lanes(self.proj, target) or [(*target, "gain")])
            return
        self.folded ^= {target}
        self._changed()

    def fill_menu(self, menu, target):
        """Every parameter of target as an item that opens or shuts its lane; the ones with keyframes are marked."""
        target = tuple(target)
        shown = set() if target in self.folded else set(self.lanes)
        keyed = soundauto.keyed_lanes(self.proj, target)
        if keyed:
            menu.addAction(tr("顯示所有有關鍵幀的（{n}）").format(n=len(keyed)), lambda: self.show(keyed))
        if any(x[:2] == target for x in shown):
            menu.addAction(tr("全部收起"), lambda: self.show([x for x in self.lanes if x[:2] == target], False))
        if menu.actions():
            menu.addSeparator()
        for title, lanes in soundauto.lanes_of(self.proj, target):
            sub = menu.addMenu(title + (" ◆" if set(lanes) & set(keyed) else "")) if title else menu
            for lane in lanes:
                sp = soundauto.spec(self.proj, lane)
                if sp is None:
                    continue
                a = sub.addAction(sp.label + (" ◆" if lane in keyed else ""))
                a.setCheckable(True)
                a.setChecked(lane in shown)
                a.triggered.connect(lambda on, lane=lane: self.show([lane], on))

    # -- geometry ------------------------------------------------------------------------------------
    def button_rect(self, i):
        """The 自動化 button in the header of row i (QRectF), or None (no room, no sound)."""
        tl = self.tl
        t = tl.rows[i]
        if not tl.audio_mode or tl.base_h(i) < 62:
            return None
        return QRectF(8, tl.tops[i] + 41, 66, 17)

    def _close_rect(self, s):
        return QRectF(self.tl.header_w - 6 - BTN, s.y + 3, BTN, BTN)

    def _key_rect(self, s):
        if s.h >= 42:
            return QRectF(self.tl.header_w - 6 - BTN, s.y + 22, BTN, BTN)
        return QRectF(self.tl.header_w - 8 - 2 * BTN, s.y + 3, BTN, BTN)

    def _x(self, s, t):
        return self.tl._x((s.start + t) / US)

    def _t(self, s, x):
        return self.tl._sec(x) * US - s.start

    def _y(self, s, v):
        return s.y + s.h - 1 - PAD - s.spec.unit_of(v) * max(1.0, s.h - 1 - 2 * PAD)

    def _unit(self, s, y):
        return (s.y + s.h - 1 - PAD - y) / max(1.0, s.h - 1 - 2 * PAD)

    def _span(self, s):
        """(left, right) of the lane on screen: a clip's effect only has the clip's time."""
        lo = self.tl.header_w
        hi = self.tl.width()
        if s.length is not None:
            lo, hi = max(lo, self._x(s, 0)), min(hi, self._x(s, s.length))
        return lo, hi

    def param(self, s):
        """What the lane shows: as it is being dragged, else as the project has it."""
        d = self.tl.drag
        if d and d.get("params") and s.lane in d["params"]:
            return d["params"][s.lane]
        return s.param

    def at(self, y):
        """The Shown at height y, or None."""
        if y < self.tl.RULER:
            return None
        return next((s for s in self.found if s.y <= y < s.y + s.h), None)

    def head_at(self, y):
        if y < self.tl.RULER:
            return None
        return next((t for t, _n, top in self.heads if top <= y < top + HEAD_H), None)

    def covers(self, pos):
        """Whether pos is in a lane or in the line of a bus or Master."""
        return self.at(pos.y()) is not None or self.head_at(pos.y()) is not None

    def hit(self, pos, alt=False):
        """(what, Shown or target, more) under pos: "head", "button" (target); "close", "key", "edge", "name" (a lane's header);
        "handle" (index, side), "point" (index), "line" (index of the point before it, None: before the first or no points),
        "empty", or None."""
        tl, x, y = self.tl, pos.x(), pos.y()
        k = touch.scale()
        if x < tl.header_w:
            for i, t in enumerate(tl.rows):
                if tl.tops[i] <= y < tl.tops[i] + tl.base_h(i) and y >= tl.RULER:
                    r = self.button_rect(i)
                    if r is not None and r.adjusted(-2, -3 * k, 4 * k, 3 * k).contains(pos):
                        return "button", ("track", t["id"]), None
                    return None
        head = self.head_at(y)
        if head is not None:
            return "head", head, None
        s = self.at(y)
        if s is None:
            return None
        if x < tl.header_w:
            if y >= s.y + s.h - 4:
                return "edge", s, None
            if self._close_rect(s).adjusted(-2 * k, -2 * k, 4, 2).contains(pos):
                return "close", s, None
            if self._key_rect(s).adjusted(-2 * k, -2, 4, 2 * k).contains(pos):
                return "key", s, None
            return "name", s, None
        lo, hi = self._span(s)
        if s.locked or not lo - HIT <= x <= hi + HIT:
            return "empty", s, None
        p = self.param(s)
        keys = p["keys"] if curves.is_animated(p) else []
        reach = HIT * k
        best = None
        a, b = self._near(s, keys, x - reach, x + reach)
        for i in range(a, b):                       # (the last of two on one spot: it lies on top)
            dist = math.hypot(self._x(s, keys[i][0]) - x, self._y(s, keys[i][1]) - y)
            if dist <= reach and (best is None or dist <= best[0]):
                best = (dist, i)
        for i, side in self._handles(s, keys):
            hx, hy = self._handle_xy(s, keys[i], side)
            dist = math.hypot(hx - x, hy - y)
            if dist <= reach and (best is None or dist < best[0]):
                return "handle", s, (i, side)
        if best is not None:
            return "point", s, best[1]
        t = self._t(s, x)
        if lo <= x <= hi and not (s.spec.switch and keys):
            slack = LINE_HIT * k * (2 if alt else 1)
            ys = [self._y(s, curves.value(p, self._t(s, x + dx))) for dx in (-3, 0, 3)]      # (a steep stretch: beside it too)
            if min(ys) - slack <= y <= max(ys) + slack:
                i = bisect.bisect_right([q[0] for q in keys], t) - 1 if keys else -1
                return "line", s, i if i >= 0 else None
        return "empty", s, None

    def _near(self, s, keys, x0, x1):
        """(a, b): keys[a:b] are those between screen x0 and x1."""
        return (bisect.bisect_left(keys, self._t(s, x0), key=lambda q: q[0]),
                bisect.bisect_right(keys, self._t(s, x1), key=lambda q: q[0]))

    def _handles(self, s, keys):
        """[(index, side)] of the handles that show: those of the selected points that are bent (side 2: before it, 4: after)."""
        if s.spec.switch or not self.sel:
            return []
        return [(i, side) for i, q in enumerate(keys) if (s.lane, q[0]) in self.sel
                for side in (2, 4) if q[side] and (i > 0 if side == 2 else i + 1 < len(keys))]

    def _handle_xy(self, s, q, side):
        return self._x(s, q[0] + q[side]), self._y(s, q[1] + q[side + 1])

    # -- the mouse -------------------------------------------------------------------------------------
    def clear_sel(self):
        if self.sel:
            self.sel = set()
            self.tl.update()

    def press(self, pos, mods):
        """The left button went down at pos: True when a lane has it."""
        tl = self.tl
        alt = bool(mods & Qt.AltModifier)
        got = self.hit(pos, alt)
        if got is None:
            self.clear_sel()
            return False
        what, s, more = got
        tl.drag = None
        if what in ("head", "button"):
            self.toggle(s)
            return True
        if what == "close":
            self.show([s.lane], False)
            return True
        if what == "key":
            if not s.locked:
                self.keyAsked.emit(s.lane)
            return True
        if what == "name":
            self._lane_menu(s, tl.mapToGlobal(QPointF(8, s.y + 20).toPoint()))
            return True
        if what == "edge":
            tl.drag = {"clip": None, "mode": "auto_height", "moved": False, "lane": s.lane, "y0": pos.y(), "h0": s.h}
            return True
        self.last = s.lane
        adding = bool(mods & (Qt.ControlModifier | Qt.ShiftModifier))
        d = {"clip": None, "moved": False, "x0": pos.x(), "y0": pos.y(), "lane": s.lane}
        if what == "empty" or s.locked:
            tl.drag = dict(d, mode="auto_band", base=set(self.sel) if adding else set())
            return True
        param = copy.deepcopy(s.param)
        if what == "handle":
            tl.drag = dict(d, mode="auto_handle", i=more[0], side=more[1], params={s.lane: param}, orig={s.lane: s.param})
        elif what == "point":
            name = (s.lane, param["keys"][more][0])
            was = name in self.sel
            if not was:
                self.sel = self.sel | {name} if adding else {name}
            # (let go without having moved: one of several selected is alone then; with Ctrl / Shift it is no longer one of them)
            tl.drag = dict(self._points_drag(d, name, self.sel), click="off" if was and adding else "" if adding else "alone")
        elif not curves.is_animated(param):
            tl.drag = dict(d, mode="auto_value", params={s.lane: param}, orig={s.lane: s.param})
        elif alt:
            keys = param["keys"]
            if more is not None and more + 1 < len(keys) and keys[more][1] != keys[more + 1][1]:
                tl.drag = dict(d, mode="auto_bend", i=more, params={s.lane: param}, orig={s.lane: s.param})
        else:
            keys = param["keys"]
            ends = [i for i in ((0,) if more is None else (more, more + 1)) if i < len(keys)]
            names = {(s.lane, keys[i][0]) for i in ends}
            tl.drag = self._points_drag(d, (s.lane, keys[ends[0]][0]), names, updown=True)
        tl.update()
        return True

    def _points_drag(self, d, name, names, updown=False):
        moving = {}
        for s in self.found:
            idx = [i for i, q in enumerate(s.param["keys"]) if (s.lane, q[0]) in names] if curves.is_animated(s.param) else []
            if idx and not s.locked:
                moving[s.lane] = idx
        return dict(d, mode="auto_points", name=name, moving=moving, updown=updown, orig={x: self._of(x).param for x in moving},
                    params={x: copy.deepcopy(self._of(x).param) for x in moving})

    def _of(self, lane):
        return next((s for s in self.found if s.lane == lane), None)

    def move(self, pos, mods):
        """The mouse moved with one of this module's drags going on."""
        tl, d = self.tl, self.tl.drag
        if d["mode"] == "auto_height":
            d["moved"] = True
            self.heights[d["lane"]] = int(min(LANE_MAX, max(LANE_MIN, d["h0"] + pos.y() - d["y0"])))
            self.refresh()
            tl._layout()
            tl.update()
            return
        if not d["moved"] and abs(pos.x() - d["x0"]) + abs(pos.y() - d["y0"]) < DRAG_PX:
            return
        d["moved"] = True
        if d["mode"] == "auto_band":
            self._band(pos)
            return
        s = self._of(d["lane"])
        if s is None:
            tl.drag = None
            return
        getattr(self, "_move_" + d["mode"][5:])(d, s, pos, mods)
        self.live.emit([(lane, copy.deepcopy(p)) for lane, p in d["params"].items()])
        tl.update()

    def _band(self, pos):
        tl, d = self.tl, self.tl.drag
        r = QRectF(QPointF(d["x0"], d["y0"]), QPointF(max(pos.x(), tl.header_w), max(pos.y(), tl.RULER))).normalized()
        tl.band = r
        picked = set()
        for s in self.found:
            if s.locked or not curves.is_animated(s.param) or s.y + s.h < r.top() or s.y > r.bottom():
                continue
            a, b = self._near(s, s.param["keys"], r.left() - POINT, r.right() + POINT)
            picked |= {(s.lane, q[0]) for q in s.param["keys"][a:b] if r.top() - POINT <= self._y(s, q[1]) <= r.bottom() + POINT}
        self.sel = d["base"] | picked
        tl.update()

    def _move_value(self, d, s, pos, _mods):
        v = d["orig"][s.lane]
        up = (d["y0"] - pos.y()) / max(1.0, s.h - 1 - 2 * PAD)
        d["params"][s.lane] = s.spec.clean(pos.y() < s.y + s.h / 2 if s.spec.switch else s.spec.value_at(s.spec.unit_of(v) + up))
        d["shown"] = d["params"][s.lane]

    def _move_bend(self, d, s, pos, _mods):
        keys = copy.deepcopy(d["orig"][s.lane]["keys"])
        a, b = keys[d["i"]], keys[d["i"] + 1]
        half = curves.value(d["orig"][s.lane], (a[0] + b[0]) / 2)
        up = (d["y0"] - pos.y()) / max(1.0, s.h - 1 - 2 * PAD)
        v = s.spec.value_at(s.spec.unit_of(half) + up)
        soundauto.bend(a, b, (v - a[1]) / (b[1] - a[1]))
        d["params"][s.lane] = {"keys": keys}

    def _move_handle(self, d, s, pos, mods):
        keys = copy.deepcopy(d["orig"][s.lane]["keys"])
        i, side = d["i"], d["side"]
        q, other = keys[i], 6 - side
        was = (q[side + 1] / q[side], q[other + 1] / q[other] if q[other] else None)
        dt = self._t(s, pos.x()) - q[0]
        if side == 4:
            dt = min(max(dt, 1.0), keys[i + 1][0] - q[0])
        else:
            dt = max(min(dt, -1.0), keys[i - 1][0] - q[0])
        dv = s.spec.value_at(self._unit(s, pos.y())) - q[1]
        if mods & Qt.ShiftModifier:                              # (one direction only, whichever way it has gone further: the other as it was)
            if abs(pos.x() - d["x0"]) >= abs(pos.y() - d["y0"]):
                dv = q[side + 1]
            else:
                dt = q[side]
        q[side], q[side + 1] = dt, dv
        if was[1] is not None and abs(was[0] - was[1]) <= 1e-3 * max(abs(was[0]), abs(was[1]), 1e-12) and not mods & Qt.AltModifier:
            q[other + 1] = dv / dt * q[other]                    # (a smooth point stays smooth)
        d["params"][s.lane] = {"keys": keys}

    def _move_points(self, d, s, pos, mods):
        tl = self.tl
        frame = US / tl.fps
        name_lane, name_t = d["name"]
        dx, up = pos.x() - d["x0"], (d["y0"] - pos.y()) / max(1.0, s.h - 1 - 2 * PAD)
        if d["updown"]:
            dx = 0.0
        elif mods & Qt.ShiftModifier:                               # (the way it has gone further)
            dx, up = (dx, 0.0) if abs(dx) >= abs(pos.y() - d["y0"]) else (0.0, up)
        dt = dx / tl.px_per_s * US
        if dt:
            g = s.start + name_t + dt
            snapped = g if mods & Qt.ControlModifier else tl._snap(g, None)
            g = snapped if snapped != g or mods & Qt.ControlModifier else round(g / frame) * frame
            dt = g - s.start - name_t
        for lane, idx in d["moving"].items():                       # (never over a point that stays, nor out of the time there is)
            keys, own, gap = d["orig"][lane]["keys"], set(idx), min(frame, 1000.0)
            one = self._of(lane)
            for i in idx:
                before = next((keys[j][0] for j in range(i - 1, -1, -1) if j not in own), None)
                after = next((keys[j][0] for j in range(i + 1, len(keys)) if j not in own), None)
                dt = max(dt, before + gap - keys[i][0] if before is not None else -keys[i][0])
                if after is not None:
                    dt = min(dt, after - gap - keys[i][0])
                elif one is not None and one.length is not None:
                    dt = min(dt, one.length - keys[i][0])
        dt = int(round(dt))
        names = set()
        for lane, idx in d["moving"].items():
            one, keys = self._of(lane), copy.deepcopy(d["orig"][lane]["keys"])
            for i in idx:
                q = keys[i]
                q[0] += dt
                if up:
                    q[1] = one.spec.clean((pos.y() < one.y + one.h / 2 if len(idx) == 1 else q[1]) if one.spec.switch
                                          else one.spec.value_at(one.spec.unit_of(q[1]) + up))
                names.add((lane, q[0]))
                if lane == name_lane and d["orig"][lane]["keys"][i][0] == name_t:
                    d["shown"], d["at"] = q[1], q[0]
            d["params"][lane] = {"keys": keys}
        if not d["updown"]:
            self.sel = names

    def release(self, d):
        """The button went up after drag d of this module's (the timeline has let go of it). True: it was a click on empty
        space, for the timeline to go there."""
        tl = self.tl
        tl.band = None
        if d["mode"] == "auto_height":
            return False
        if d["mode"] == "auto_band":
            if not d["moved"]:
                self.sel = d["base"]
            tl.update()
            return not d["moved"] and not d["base"]
        if d["mode"] == "auto_points" and not d["moved"]:
            if not d["updown"]:
                self.sel = self.sel - {d["name"]} if d["click"] == "off" else {d["name"]} if d["click"] else self.sel
            tl.update()
            return False
        if d["moved"] and any(d["params"][x] != d["orig"][x] for x in d["params"]):
            label = {"auto_value": N_("調整自動化線的數值"), "auto_bend": N_("自動化線的弧度"), "auto_handle": N_("自動化線的弧度")}.get(
                d["mode"], N_("移動自動化點"))
            self.edited.emit(label, list(d["params"].items()))
        elif d["moved"]:
            self.live.emit([])
        tl.update()
        return False

    def double(self, pos):
        """A double click: a new point there, or the point under it away. True when a lane has it."""
        got = self.hit(pos)
        if got is None:
            return False
        what, s, more = got
        self.tl.drag = None
        if what == "edge":
            self.heights.pop(s.lane, None)
            self.refresh()
            self.tl._layout()
            self.tl.update()
        elif what in ("head", "button", "close", "key"):
            self.press(pos, Qt.NoModifier)                         # (a second quick click on a button counts too)
        elif what == "point" and not s.locked:
            self.remove({(s.lane, s.param["keys"][more][0])})
        elif what in ("line", "empty") and not s.locked:
            lo, hi = self._span(s)
            if lo <= pos.x() <= hi:
                self.add_at(s, pos, on_line=what == "line")
        return True

    def add_at(self, s, pos, on_line=False):
        """A point where the pointer is (on_line: on the line, whose shape stays)."""
        frame = US / self.tl.fps
        g = s.start + self._t(s, pos.x())
        snapped = self.tl._snap(g, None)
        t = max(0, round((snapped if snapped != g else round(g / frame) * frame) - s.start))
        if s.length is not None:
            t = min(t, s.length)
        param = copy.deepcopy(s.param)
        keyed = curves.is_animated(param)
        keys = param["keys"] if keyed else []
        if s.spec.switch:
            v = not curves.value(param, t) if on_line or not keyed else pos.y() < s.y + s.h / 2
            if not keyed and t > 0:                                 # (a switch's first point: what it was goes on until there)
                keys.append([0, bool(param), 0.0, 0.0, 0.0, 0.0])
        else:
            v = curves.value(param, t) if on_line else s.spec.value_at(self._unit(s, pos.y()))
        soundauto.add_point(keys, t, s.spec.clean(v))
        self.sel = {(s.lane, t)}
        self.edited.emit(N_("新增自動化點"), [(s.lane, {"keys": keys})])

    def remove(self, names):
        """Take points away; a lane that has lost them all keeps the last one's value."""
        out = []
        for s in self.found:
            gone = {t for lane, t in names if lane == s.lane}
            if not gone or s.locked or not curves.is_animated(s.param):
                continue
            keys = [copy.deepcopy(q) for q in s.param["keys"] if q[0] not in gone]
            out.append((s.lane, {"keys": keys, "value": s.param["keys"][-1][1]}))
        if out:
            self.sel -= names
            self.edited.emit(N_("刪除自動化點"), out)
        return bool(out)

    def delete_selected(self):
        """Delete: the selected points. Whether there were any."""
        return bool(self.sel) and self.remove(set(self.sel))

    def cursor(self, pos, mods):
        """The cursor's shape over a lane, or None (not on one)."""
        got = self.hit(pos, bool(mods & Qt.AltModifier))
        if got is None:
            return None
        what, s, more = got
        if what in ("head", "button", "close", "key", "name"):
            return Qt.PointingHandCursor
        if what == "edge":
            return Qt.SizeVerCursor
        if what in ("point", "handle"):
            return Qt.SizeAllCursor
        return Qt.SizeVerCursor if what == "line" else Qt.ArrowCursor

    # -- menus ----------------------------------------------------------------------------------------
    def _lane_menu(self, s, at):
        menu = Menu(self.tl)
        self.fill_menu(menu, s.lane[:2])
        menu.exec(at)

    def menu(self, pos, at):
        """The right button's menu. True when a lane has it."""
        got = self.hit(pos)
        if got is None:
            return False
        what, s, more = got
        menu = Menu(self.tl)
        if what in ("head", "button"):
            self.fill_menu(menu, s)
            menu.exec(at)
            return True
        keys = s.param["keys"] if curves.is_animated(s.param) else []
        if pos.x() >= self.tl.header_w and not s.locked:
            if what == "point":
                name = (s.lane, keys[more][0])
                if name not in self.sel:
                    self.sel = {name}
                    self.tl.update()
                if not s.spec.switch:
                    menu.addAction(tr("輸入數值…"), lambda: self.ask_value(s, more))
                    self._shape_items(menu)
                menu.addAction(tr("複製點"), self.copy)
                menu.addAction(tr("刪除點") if len(self.sel) == 1 else tr("刪除 {n} 個點").format(n=len(self.sel)), self.delete_selected)
            else:
                lo, hi = self._span(s)
                if lo <= pos.x() <= hi:
                    menu.addAction(tr("在這裡加一個點"), lambda: self.add_at(s, pos, on_line=what == "line"))
                if what == "line" and more is not None and more + 1 < len(keys):
                    self._shape_items(menu, {(s.lane, keys[more][0])})
                if not keys and not s.spec.switch:
                    menu.addAction(tr("輸入數值…"), lambda: self.ask_value(s, None))
                if self.copied is not None:
                    menu.addAction(tr("在播放頭貼上點"), lambda: self.paste(s))
            if keys:
                menu.addSeparator()
                menu.addAction(tr("選取這條線的所有點"), lambda: self.select_lane(s))
                menu.addAction(tr("清除這條線的關鍵幀"), lambda: self.clear(s))
            if self.follow_items is not None and soundauto.can_follow(s.lane):
                menu.addSeparator()
                self.follow_items(menu, s.lane)
            menu.addSeparator()
        sub = menu.addMenu(tr("自動化線")) if menu.actions() else menu
        self.fill_menu(sub, s.lane[:2])
        menu.exec(at)
        return True

    def select_lane(self, s):
        self.sel = {(s.lane, q[0]) for q in s.param["keys"]}
        self.tl.update()

    def clear(self, s):
        """No more points: the value at the playhead stays."""
        self.edited.emit(N_("清除自動化線的關鍵幀"), [(s.lane, curves.value(s.param, self.now(s)))])

    def now(self, s):
        """The playhead in the lane's time."""
        return self.tl.pos / self.tl.fps * US - s.start

    def _shape_items(self, menu, names=None):
        """The shapes of the stretches after points names (None: the selected ones)."""
        sub = menu.addMenu(tr("到下一個點的形狀"))
        for label, bez in soundauto.SHAPES:
            sub.addAction(tr(label), lambda bez=bez: self.shape(bez, names))
        sub.addAction(tr("保持（到下一個點才變）"), lambda: self.shape(None, names))

    def shape(self, bez, names=None):
        """The stretch after each point as a cubic-bezier (None: it holds until the next point)."""
        out = []
        for s in self.found:
            times = {t for lane, t in (self.sel if names is None else names) if lane == s.lane}
            if not times or s.spec.switch or s.locked or not curves.is_animated(s.param):
                continue
            keys = copy.deepcopy(s.param["keys"])
            for i in range(len(keys) - 2, -1, -1):
                if keys[i][0] not in times:
                    continue
                if bez is None:
                    soundauto.hold(keys, i, min(US / self.tl.fps, (keys[i + 1][0] - keys[i][0]) / 2))
                else:
                    curves.apply_bezier(keys[i], keys[i + 1], *bez)
            if keys != s.param["keys"]:
                out.append((s.lane, {"keys": keys}))
        if out:
            self.edited.emit(N_("自動化線的形狀"), out)

    def ask_value(self, s, i):
        """A number typed for point i - and the selected ones of its lane - or for a lane with no points."""
        sp = s.spec
        now = s.param["keys"][i][1] if i is not None else s.param
        lo, hi = sp.limits()
        label = f"{sp.title}（dB）" if sp.scale == "db" else f"{sp.title}（{sp.unit}）" if sp.unit and sp.unit != "pan" else sp.title
        x, ok = QInputDialog.getDouble(self.tl, tr("輸入數值"), label, sp.shown(now), lo, hi, 2 if sp.scale == "db" or hi - lo < 1000 else 1)
        if not ok:
            return
        v = sp.clean(sp.stored(x))
        if i is None:
            self.edited.emit(N_("調整自動化線的數值"), [(s.lane, v)])
            return
        keys = copy.deepcopy(s.param["keys"])
        times = {t for lane, t in self.sel if lane == s.lane} | {keys[i][0]}
        for q in keys:
            if q[0] in times:
                q[1] = v
        self.edited.emit(N_("調整自動化線的數值"), [(s.lane, {"keys": keys})])

    def copy(self):
        """The selected points of the first lane that has some, from the first of them on."""
        s = next((s for s in self.found if any(lane == s.lane for lane, _t in self.sel)), None)
        if s is None:
            return False
        keys = [q for q in s.param["keys"] if (s.lane, q[0]) in self.sel]
        self.copied = [(q[0] - keys[0][0], s.spec.unit_of(q[1]), q[1], list(q[2:6]), s.lane[2]) for q in keys]
        self.last = s.lane
        systempaste.mark_points()
        return True

    def paste(self, s=None):
        """The copied points at the playhead, in place of what is there; into another parameter at the same heights. s None:
        into the lane clicked last. Whether there was one to paste into."""
        s = s or self._of(self.last)
        if s is None or not self.copied or s.locked:
            return False
        at = max(0, round(self.now(s)))
        new = []
        for dt, unit, v, hs, what in self.copied:
            same = what == s.lane[2]
            new.append([at + dt, s.spec.clean(v if same else s.spec.value_at(unit)), *(hs if same else (0.0, 0.0, 0.0, 0.0))])
        if s.length is not None:
            new = [q for q in new if q[0] <= s.length]
        if not new:
            return False
        keys = copy.deepcopy(s.param["keys"]) if curves.is_animated(s.param) else []
        keys = [q for q in keys if not new[0][0] <= q[0] <= new[-1][0]] + new
        self.sel = {(s.lane, q[0]) for q in new}
        self.edited.emit(N_("貼上自動化點"), [(s.lane, {"keys": sorted(keys, key=lambda q: q[0])})])
        return True

    # -- while playing -----------------------------------------------------------------------------------
    def playhead_moved(self, playing):
        """The numbers in the headers follow the playhead (on the GPU the rest of the timeline is not painted for it)."""
        for i, t in enumerate(self.tl.rows):                       # (a header's 靜音 button)
            if curves.is_animated(t.get("muted")):
                on = self.tl.flag_on(t, "muted")
                if self.mutes.get(t["id"]) != on:
                    self.mutes[t["id"]] = on
                    self.tl.update(QRect(0, int(self.tl.tops[i]), int(self.tl.header_w), int(self.tl.base_h(i)) + 1))
        if not self.found:
            return
        now = time.monotonic()
        if playing and now - self.told < TEXT_MS:
            return
        self.told = now
        for s in self.found:
            if s.y + s.h < self.tl.RULER or s.y > self.tl.height() or not (curves.is_animated(s.param) or s.lane in self.recording):
                continue
            if self.texts.get(s.lane) != self._head_text(s):
                self.tl.update(QRect(0, int(s.y), int(self.tl.header_w), int(s.h) + 1))

    def set_recording(self, tracks):
        """{lane: [(time, value)]} being recorded: drawn over the lanes ({}: none any more)."""
        was, self.recording = self.recording, tracks
        for s in self.found:
            if s.lane in tracks and tracks[s.lane]:
                got = tracks[s.lane]
                x = self._x(s, got[max(0, len(got) - 12)][0])
                self.tl.update(QRect(int(x) - 4, int(s.y), int(self._x(s, got[-1][0]) - x) + 12, int(s.h) + 1))
        if was and not tracks:
            self.tl.update()

    def _value_now(self, s):
        got = self.recording.get(s.lane)
        return got[-1][1] if got else curves.value(self.param(s), self.now(s))

    def _head_text(self, s):
        d = self.tl.drag
        if d and "shown" in d and d.get("lane") == s.lane:
            return s.spec.text(d["shown"])
        source = soundauto.followed(self.proj, s.lane)            # (what makes another number of it: said beside its own)
        return s.spec.text(self._value_now(s)) + (f"　← {self.said(source)}" if source else "")

    # -- painting ----------------------------------------------------------------------------------------
    def _seen(self, y, h):
        r = self.tl.paint_rect or self.tl.rect()
        return y < self.tl.height() and y + h > self.tl.RULER and y <= r.bottom() + 1 and y + h >= r.top() - 1

    def paint_row(self, p, i):
        """The lanes of row i, and its 自動化 button."""
        tl = self.tl
        tid = tl.rows[i]["id"]
        r = self.button_rect(i)
        if r is not None and tl.paint_span[0] < tl.header_w:
            opened = any(x[:2] == ("track", tid) for x in self.lanes) and ("track", tid) not in self.folded
            self._button(p, r, tr("自動化"), opened)
        if tid in self.extra:
            for s in self.found:
                if s.row == tid and self._seen(s.y, s.h):
                    self._paint(p, s)

    def paint_bottom(self, p):
        """The buses and Master, below the last track."""
        tl = self.tl
        w = tl.width()
        for target, name, y in self.heads:
            if not self._seen(y, HEAD_H):
                continue
            p.fillRect(QRectF(0, y, w, HEAD_H - 1), theme.q("tl_header"))
            p.fillRect(QRectF(0, y, 3, HEAD_H - 1), QColor(HEAD[target[0]]))
            opened = any(x[:2] == target for x in self.lanes) and target not in self.folded
            self._arrow(p, QRectF(8, y, 12, HEAD_H - 1), opened)
            p.setPen(theme.q("text"))
            p.drawText(QRectF(24, y, tl.header_w - 30, HEAD_H - 1), Qt.AlignVCenter,
                       p.fontMetrics().elidedText(name, Qt.ElideRight, int(tl.header_w - 30)))
        for s in self.found:
            if s.row is None and self._seen(s.y, s.h):
                self._paint(p, s)

    def _arrow(self, p, r, opened):
        c = r.center()
        p.setPen(Qt.NoPen)
        p.setBrush(theme.q("text_muted"))
        k = 3.5
        p.drawPolygon(QPolygonF([QPointF(c.x() - k, c.y() - k / 2), QPointF(c.x() + k, c.y() - k / 2), QPointF(c.x(), c.y() + k * 0.8)] if opened
                                else [QPointF(c.x() - k / 2, c.y() - k), QPointF(c.x() + k * 0.8, c.y()), QPointF(c.x() - k / 2, c.y() + k)]))

    def _button(self, p, r, text, lit):
        p.setPen(Qt.NoPen)
        p.setBrush(theme.q("raised"))
        p.drawRoundedRect(r, 3, 3)
        self._arrow(p, QRectF(r.x() + 2, r.y(), 12, r.height()), lit)
        p.setPen(theme.q("text" if lit else "text_muted"))
        p.drawText(r.adjusted(16, 0, -2, 0), Qt.AlignVCenter, text)

    def _paint(self, p, s):
        tl, w = self.tl, self.tl.width()
        if tl.paint_span[0] < tl.header_w:
            self._paint_header(p, s)
        x0, x1 = self._span(s)
        p.fillRect(QRectF(tl.header_w, s.y, w - tl.header_w, s.h - 1), theme.q("tl_ruler"))
        p.fillRect(QRectF(tl.header_w, s.y + s.h - 1, w - tl.header_w, 1), QColor(0, 0, 0, 120))
        if s.length is not None and x1 > x0:                      # (a clip's: only where the clip is)
            p.fillRect(QRectF(x0, s.y, x1 - x0, s.h - 1), QColor(255, 255, 255, 12))
        lo, hi = max(x0, tl.paint_span[0] - 8), min(x1, tl.paint_span[1] + 8)
        if hi <= lo:
            return
        p.save()
        p.setClipRect(QRectF(max(tl.header_w, x0 - 6), max(s.y, tl.RULER), min(w, x1 + 6) - max(tl.header_w, x0 - 6),
                             s.y + s.h - max(s.y, tl.RULER)))
        colour = QColor(LINE[s.lane[2].partition(":")[0]])
        param = self.param(s)
        keyed = curves.is_animated(param)
        if not s.spec.switch:                                     # (where the value a new one has is)
            y = self._y(s, s.spec.default)
            p.setPen(QPen(QColor(255, 255, 255, 34), 1, Qt.DotLine))
            p.drawLine(QPointF(lo, y), QPointF(hi, y))
        if s.locked:
            colour.setAlpha(110)
        elif not keyed:
            colour.setAlpha(170)
        p.setBrush(Qt.NoBrush)
        if s.spec.switch:
            self._paint_switch(p, s, param, colour, lo, hi)
        else:
            p.setPen(QPen(colour, 1.6))
            p.drawPath(self._path(s, param, lo, hi))
        if keyed:
            self._paint_points(p, s, param["keys"], colour, lo, hi)
        elif s.h >= 34:
            p.setPen(theme.q("text_faint"))
            p.drawText(QRectF(max(x0, tl.header_w) + 8, s.y + s.h - 19, 400, 15), Qt.AlignVCenter, tr("按兩下加點；上下拖曳線改整條的數值")
                       if not s.spec.switch else tr("按兩下加點"))
        got = self.recording.get(s.lane)
        if got:
            a = bisect.bisect_left(got, self._t(s, lo) - US, key=lambda q: q[0])
            b = bisect.bisect_right(got, self._t(s, hi) + US, key=lambda q: q[0])
            p.setPen(QPen(QColor(REC), 2))
            p.drawPolyline(QPolygonF([QPointF(self._x(s, t), self._y(s, v)) for t, v in got[a:b]]))
        d = tl.drag
        if d and d.get("moved") and "shown" in d and d.get("lane") == s.lane:
            text = s.spec.text(d["shown"])
            x = self._x(s, d["at"]) if "at" in d else d["x0"]
            y = self._y(s, d["shown"])
            width = p.fontMetrics().horizontalAdvance(text) + 8
            box = QRectF(min(x + 8, w - width - 4), min(max(y - 18, s.y + 1), s.y + s.h - 17), width, 15)
            p.fillRect(box, QColor(0, 0, 0, 170))
            p.setPen(theme.q("text"))
            p.drawText(box, Qt.AlignCenter, text)
        p.restore()

    def _path(self, s, param, lo, hi):
        """The curve between screen x lo and hi."""
        path = QPainterPath()
        if not curves.is_animated(param):
            y = self._y(s, param)
            path.moveTo(lo, y)
            path.lineTo(hi, y)
            return path
        keys = param["keys"]
        a, b = self._near(s, keys, lo, hi)
        a, b = max(0, a - 1), min(len(keys), b + 1)
        first = keys[a]
        x, y = self._x(s, first[0]), self._y(s, first[1])
        path.moveTo(min(lo, x), y)
        path.lineTo(x, y)
        for i in range(a, b - 1):
            q, r = keys[i], keys[i + 1]
            x1, y1 = self._x(s, r[0]), self._y(s, r[1])
            flat = not (q[4] or q[5] or r[2] or r[3])
            if x1 - x < 2 or flat and (s.spec.straight or q[1] == r[1]):
                path.lineTo(x1, y1)
            elif s.spec.straight and 0 <= s.spec.unit_of(q[1] + q[5]) <= 1 and self._inside(s, q[1] + q[5]) and self._inside(s, r[1] + r[3]):
                path.cubicTo(self._x(s, q[0] + q[4]), self._y(s, q[1] + q[5]), self._x(s, r[0] + r[2]), self._y(s, r[1] + r[3]), x1, y1)
            else:                                                 # (dB, Hz: the curve of the values is another one on screen)
                n = int(min(48, max(6, (min(x1, hi) - max(x, lo)) / 5)))
                xs = (q[0], q[0] + q[4], r[0] + r[2], r[0])
                vs = (q[1], q[1] + q[5], r[1] + r[3], r[1])
                for j in range(1, n + 1):
                    # (closer together towards both ends, where a scale in dB bends the most)
                    u = (1 - math.cos(math.pi * j / n)) / 2
                    c = ((1 - u) ** 3, 3 * (1 - u) ** 2 * u, 3 * (1 - u) * u * u, u ** 3)
                    path.lineTo(self._x(s, sum(k * t for k, t in zip(c, xs))), self._y(s, sum(k * v for k, v in zip(c, vs))))
            x, y = x1, y1
        path.lineTo(max(hi, x), y)
        return path

    def _inside(self, s, v):
        return s.spec.lo <= v <= s.spec.hi

    def _paint_switch(self, p, s, param, colour, lo, hi):
        """開 / 關: a step line, filled where it is on."""
        keys = param["keys"] if curves.is_animated(param) else [[0, param]]
        a, b = self._near(s, keys, lo, hi) if len(keys) > 1 else (0, 1)
        a, b = max(0, a - 1), min(len(keys), b + 1)
        fill = QColor(colour)
        fill.setAlpha(50)
        foot = self._y(s, False)
        pts = []
        for i in range(a, b):
            x0 = lo if i == 0 else max(lo, self._x(s, keys[i][0]))
            x1 = hi if i + 1 == len(keys) else min(hi, self._x(s, keys[i + 1][0]))
            y = self._y(s, keys[i][1])
            if x1 < x0:
                continue
            if keys[i][1]:
                p.fillRect(QRectF(x0, y, x1 - x0, foot - y), fill)
            pts += [QPointF(x0, y), QPointF(x1, y)]
        p.setPen(QPen(colour, 1.6))
        p.drawPolyline(QPolygonF(pts))

    def _paint_points(self, p, s, keys, colour, lo, hi):
        a, b = self._near(s, keys, lo, hi)
        ink = QPen(QColor("#111114"), 1)
        for i, side in self._handles(s, keys):
            q = keys[i]
            hx, hy = self._handle_xy(s, q, side)
            p.setPen(QPen(QColor(255, 255, 255, 130), 1))
            p.drawLine(QPointF(self._x(s, q[0]), self._y(s, q[1])), QPointF(hx, hy))
            p.setPen(ink)
            p.setBrush(theme.q("text_muted"))
            p.drawRect(QRectF(hx - 2.5, hy - 2.5, 5, 5))
        last = -1e9
        for i in range(a, b):
            q = keys[i]
            x, picked = self._x(s, q[0]), (s.lane, q[0]) in self.sel
            if not picked and x - last < 4:                       # (closer than they can be told apart)
                continue
            last = x
            p.setPen(ink)
            p.setBrush(QColor("#ffffff") if picked else colour)
            k = POINT + 1.5 if picked else POINT
            p.drawEllipse(QPointF(x, self._y(s, q[1])), k, k)

    def _paint_header(self, p, s):
        tl = self.tl
        hw = tl.header_w
        p.fillRect(QRectF(0, s.y, hw, s.h), theme.q("tl_ruler"))
        p.fillRect(QRectF(0, s.y + s.h - 1, hw, 1), QColor(0, 0, 0, 120))
        p.fillRect(QRectF(hw - 1, s.y, 1, s.h), QColor("#000000"))
        p.fillRect(QRectF(0, s.y, 3, s.h - 1), QColor(LINE[s.lane[2].partition(":")[0]]))
        close, key = self._close_rect(s), self._key_rect(s)
        name = s.spec.title
        if s.lane[0] == "clip":
            name = tr("片段·{name}").format(name=name)
        p.setPen(theme.q("text"))
        room = min(close.left(), key.left() if key.top() == close.top() else close.left()) - 14
        p.drawText(QRectF(10, s.y + 3, room, BTN), Qt.AlignVCenter, p.fontMetrics().elidedText(name, Qt.ElideRight, int(room)))
        p.setPen(theme.q("text_muted"))
        p.drawText(close, Qt.AlignCenter, "✕")
        text = self._head_text(s)
        self.texts[s.lane] = text
        if s.h >= 42:
            if "←" in text:
                p.setPen(theme.q("info"))
            p.drawText(QRectF(10, s.y + 22, key.left() - 14, BTN), Qt.AlignVCenter,
                       p.fontMetrics().elidedText(text, Qt.ElideRight, int(key.left() - 14)))
        here = edit.key_at(s.param, self.now(s)) is not None if curves.is_animated(s.param) else False
        c = key.center()
        k = 4.5
        p.setPen(QPen(theme.q("warning") if curves.is_animated(s.param) else theme.q("text_muted"), 1.2))
        p.setBrush(theme.q("warning") if here else Qt.NoBrush)
        p.drawPolygon(QPolygonF([QPointF(c.x(), c.y() - k), QPointF(c.x() + k, c.y()), QPointF(c.x(), c.y() + k), QPointF(c.x() - k, c.y())]))
        p.setBrush(Qt.NoBrush)

    def tip(self, pos):
        """What a tooltip over pos says, or None."""
        got = self.hit(pos)
        if got is None:
            return None
        what, s, _more = got
        source = soundauto.followed(self.proj, s.lane) if what == "name" else None
        return {"button": tr("在軌道下面顯示／收起自動化線；右鍵選要顯示的參數"), "head": tr("顯示／收起自動化線；右鍵選要顯示的參數"),
                "close": tr("收起這條自動化線（關鍵幀還在）"), "key": tr("在播放頭加上 / 移除關鍵幀"),
                "name": tr("{name}\n按一下選要顯示的參數").format(name=s.spec.title + (f"\n{self.said(source)}" if source else ""))
                if what == "name" else ""}.get(what)
