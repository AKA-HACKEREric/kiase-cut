"""關鍵幀 panel: the selected clip's parameters in rows with their keyframes on one time ruler (the key sheet of
DaVinci Resolve's Keyframes tab), and the curve editor behind a button.

Left of every row its name with ◀ ◆ ▶ (the previous key, add / remove a key at the playhead, the next key) and ↺ (no
keys, the default value); right of it the keys as diamonds. Click a key to select it, Ctrl / Shift + click adds or
removes, dragging on empty space draws a selection box, dragging a selected key moves the selection (to whole frames),
Delete removes it, double-click on a row adds a key there. A click on the ruler (or empty space) moves the playhead.
The wheel scrolls the rows, Ctrl+wheel zooms time around the mouse, Shift+wheel and the middle button move the view.
Click a row's name to pick it: the curve view shows the picked rows (all of them while none is picked).

A clip with a 曲線變速 has it as a row of its own (SPEED), first: its points are the curve's, the first and the last stay at the
clip's ends, and as in its own editor the clip's length follows when a change is let go (speedCurveChanged: clip id, points).
Its points and the keyframes of the other rows are not selected together: one is where the clip plays its source, the others
move with the clip.

Its other edits are the curve editor's (keysChanged: clip id, [(group, key, keys, value if none are left)], final), so
the window handles both alike.
"""
import bisect
import copy
import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QAbstractScrollArea, QCheckBox, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import components, curves, project, shortcuts, theme
from ..i18n import tr
from . import mousebind, viewglide, wheel, zoomglide
from .wrapdrag import WrapDrag
from .curve_editor import CURVE_COLORS, EASE_SIDES, EASES, PRESETS, CurveEditor, holder, param_rows
from .toolbarscroll import ToolbarScroll

US = 1_000_000
NAME_W = 250
ROW_H = 26
GRAPH_H = 130                             # a row opened with ∿ gets a graph of its values this high under it
RULER_H = 24
BTN = 20                                  # the ◀ ◆ ▶ ↺ buttons of a row
PICK = 8
SNAP_PX = 7                              # how near (px) a dragged key must come to the playhead or another key to stick to it
EXTRAP_MARK = {"loop": " ↻", "pingpong": " ⇄", "linear": " ↗"}       # (after a row's name: it goes on by itself)
GROUPS = {"transform": "變形", "asset": "素材", "text": "文字", "mask": "遮罩", "clip": "片段", "camera": "攝影機", "light": "燈光",
          "solid": "立體", "params": "元件參數"}
SPEED = ("speed", "curve")               # the row of a clip's 曲線變速 (group, key: no parameter of edit.set_param's)


def is_speed(r):
    return (r["g"], r["k"]) == SPEED


def group_title(g, label):
    if g == SPEED[0]:
        return tr("速度", "inspector")
    if g in GROUPS:
        return tr(GROUPS[g])
    if g.startswith("tvar:"):
        return tr("變數")
    return label.split("·")[0] if "·" in label else tr("其他")


class SheetCanvas(QAbstractScrollArea):
    mouse_area = "keysheet"                                  # (按鍵行為: mousemap.py)
    keysChanged = Signal(str, list, bool)
    speedCurveChanged = Signal(str, list)   # clip id, the points of its 曲線變速
    seekRequested = Signal(float)           # clip time, us
    addAtPlayhead = Signal(str, list)
    keyJump = Signal(int)
    extrapChanged = Signal(str, str, str, object)      # clip id, group, key, "loop" / "pingpong" / "linear" / None
    bakeRequested = Signal(str, str, str)              # clip id, group, key: its expression / LFO as keyframes
    graphResized = Signal(int)              # the height of the graphs, when a drag of their edge is let go
    picked = Signal()                       # the picked rows changed
    openCurve = Signal()                    # double-click on a name

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)
        self.verticalScrollBar().valueChanged.connect(lambda _v: self.viewport().update())
        self.clip, self.fps, self.t = None, 60.0, 0
        self.duration = 1
        self.rows = []            # [{g, k, label, factor, default, keys, color}]
        self.items = []           # [("head", g, title) | ("row", index) | ("graph", index of its row)]
        self.expanded = set()     # {(g, k)} rows opened as a graph
        self.offs, self.hts = [], []
        self.gr = {}              # {row index: (lo, hi)} values its graph shows
        self.gzoom = {}           # {row index: (lo, hi)} the range its graph was zoomed to (Alt+wheel), else it fits the curve
        self.graph_h = GRAPH_H    # height of the graphs: drag the lower edge of one
        self.collapsed = set()
        self.only_animated = True
        self.sel = set()          # {(row index, key index)}
        self.pick = set()         # {(g, k)} rows picked by a click on the name
        self.t0, self.t1 = -1.0, 1.0
        self.drag = None
        # 慣性 (inertia.py), as the timeline: the wheel's zoom and scrolling glide, and the view goes on after a middle-button drag
        self.glide = viewglide.ViewGlide(self, self._glide_pan)
        self.zoom_glide = zoomglide.ZoomGlide(self, self._zoom_by, "timeline_zoom")
        self.time_glide = zoomglide.ZoomGlide(self, self._scroll_time, "timeline_scroll")
        self.row_glide = zoomglide.ZoomGlide(self, self._scroll_rows, "scroll")
        self._row_rest = 0.0      # (the fraction of a pixel the rows' glide has not moved the bar by yet)
        # drags along time are endless (無邊界, wrapdrag.py), as the timeline's: the pointer wraps at the left and right edges of
        # the keys' area and hides while dragging; the view follows a dragged key or the playhead
        self.wrap = WrapDrag(self.viewport(), lambda: QRectF(NAME_W, 0, self.area_w(), self.viewport().height()), "x")
        self.band = None
        self.snap_on = True       # 吸附: dragged keys stick to the playhead, other keys and the clip's ends (Alt: not now)
        self.guide = None         # the time a dragged key has stuck to
        self.menu_extender = None  # f(menu, clip ids, number prop): what a row's number can follow (main_window.number_menu)
        self.linked = {}          # {(g, k): {key index: other clips with an alike key}} (批量)

    # -- state ------------------------------------------------------------------------------------
    def set_clip(self, c, t, fps):
        same = c is not None and self.clip is not None and c["id"] == self.clip["id"]
        if self.drag is not None and same:
            self.t = t
            self.viewport().update()
            return
        self.clip, self.fps, self.t = c, fps, t
        old = {(r["g"], r["k"]): r for r in self.rows}
        keep = {(self.rows[ri]["g"], self.rows[ri]["k"], i) for ri, i in self.sel}
        self.rows = []
        if c is not None and c.get("speed_curve"):
            dur = max(int(c["duration_us"]), 1)
            keys = [[int(round(u * dur)), s, 0.0, 0.0, 0.0, 0.0] for u, s in project.curve_shown(c)]
            self.rows.append({"g": SPEED[0], "k": SPEED[1], "label": tr("速度曲線 ×"), "factor": 1, "default": 1.0, "keys": keys,
                              "extrap": None, "color": False, "made": copy.deepcopy(keys)})
        for g, k, label, factor, default in (param_rows(c, choices=True) if c else []):
            p = holder(c, g).get(k)
            keys = copy.deepcopy(p["keys"]) if curves.is_animated(p) else []
            self.rows.append({"g": g, "k": k, "label": label, "factor": factor, "default": default, "keys": keys,
                              "extrap": p.get("extrap") if keys else None,
                              "color": bool(keys and isinstance(keys[0][1], list)) or isinstance(default, list)})
        names = {(r["g"], r["k"]) for r in self.rows}
        self.pick &= names
        if not same:
            self.sel = set()
            self.duration = max(int(c["duration_us"]), 1) if c else 1
            self.fit()
        else:
            if max(int(c["duration_us"]), 1) != self.duration:
                self.duration = max(int(c["duration_us"]), 1)
                self.fit()
            idx = {(r["g"], r["k"]): n for n, r in enumerate(self.rows)}
            self.sel = {(idx[g, k], i) for g, k, i in keep if (g, k) in idx and i < len(self.rows[idx[g, k]]["keys"])}
        del old
        self._layout()
        self.viewport().update()

    def set_time(self, t):
        self.t = t
        self.viewport().update()

    WRAP_KINDS = ("pan", "seek", "keys")

    def _follow_x(self, x):
        """Move the view so x (where a drag is, in the view as it is now) is inside the keys' area."""
        w = self.area_w()
        dx = min(0.0, x - NAME_W) + max(0.0, x - (NAME_W + w))
        if dx:
            k = dx / w * (self.t1 - self.t0)
            self.t0, self.t1 = self.t0 + k, self.t1 + k

    def stop_glides(self):
        """Something else takes the view over: no glide goes on moving it."""
        self.glide.stop()
        for g in (self.zoom_glide, self.time_glide, self.row_glide):
            g.left = 0.0
            g.timer.stop()
        self._row_rest = 0.0

    def _glide_pan(self, dx, _dy):
        """The view goes on after a middle-button drag by the pixels the pointer would have moved it (time only, as the drag)."""
        dt = dx / self.area_w() * (self.t1 - self.t0)
        self.t0, self.t1 = self.t0 - dt, self.t1 - dt
        self.viewport().update()

    def _zoom_by(self, notches, x):
        """Zoom time by (a fraction of) wheel notches around x."""
        f = 0.8 ** notches
        a = self.t_of(x)
        span = min(max((self.t1 - self.t0) * f, 4 * US / self.fps), max(self.duration, US) * 20)
        k = (a - self.t0) / max(self.t1 - self.t0, 1)
        self.t0, self.t1 = a - span * k, a - span * k + span
        self.viewport().update()

    def _scroll_time(self, px, _anchor=None):
        """Move the time by px pixels (positive: to earlier, as the wheel up / left)."""
        dt = -px / self.area_w() * (self.t1 - self.t0)
        self.t0, self.t1 = self.t0 + dt, self.t1 + dt
        self.viewport().update()

    def _scroll_rows(self, px, _anchor=None):
        """Scroll the rows by px pixels (positive: up)."""
        bar = self.verticalScrollBar()
        self._row_rest += px
        whole = int(self._row_rest)
        self._row_rest -= whole
        if whole:
            bar.setValue(bar.value() - whole)
        self.viewport().update()

    def fit(self):
        self.stop_glides()
        pad = self.duration * 0.02
        self.t0, self.t1 = -pad, self.duration + pad
        if self.gzoom:
            self.gzoom = {}
            self._layout()

    def _layout(self):
        """The visible lines: a heading per group and its rows (those with keys only, if so asked)."""
        self.items = []
        seen = {}
        first = {}
        for r in self.rows:
            first.setdefault(r["g"], len(first))
        for n in sorted(range(len(self.rows)), key=lambda n: first[self.rows[n]["g"]]):       # (a group's rows together, the choices with their numbers)
            r = self.rows[n]
            if self.only_animated and not r["keys"]:
                continue
            if r["g"] not in seen:
                seen[r["g"]] = True
                self.items.append(("head", r["g"], group_title(r["g"], r["label"])))
            if r["g"] not in self.collapsed:
                self.items.append(("row", n))
                if (r["g"], r["k"]) in self.expanded and self._graphable(r):
                    self.items.append(("graph", n))
        self.hts = [self.graph_h if it[0] == "graph" else ROW_H for it in self.items]
        self.offs = [sum(self.hts[:i]) for i in range(len(self.items))]
        self.gr = {it[1]: self._range(it[1]) for it in self.items if it[0] == "graph"}
        view = max(0, self.viewport().height() - RULER_H)
        total = sum(self.hts)
        bar = self.verticalScrollBar()
        bar.setRange(0, max(0, total - view))
        bar.setPageStep(view)
        bar.setSingleStep(ROW_H)

    @staticmethod
    def _graphable(r):
        return bool(r["keys"]) and not r["color"] and all(isinstance(k[1], (int, float)) and not isinstance(k[1], bool)
                                                           for k in r["keys"])

    def _value(self, r, t):
        """What row r's keys give at clip time t."""
        if not is_speed(r):
            return curves.value({"keys": r["keys"], "extrap": r["extrap"]}, t)
        if r["keys"] == r["made"]:                       # (as the clip has it: of a cut one, the very part of the curve it plays)
            return project.curve_speed(self.clip, t)
        return project.curve_speed_at(self._points(r["keys"]), t / self.duration)

    def _points(self, keys):
        """A speed row's keys as points of the curve."""
        return [[round(k[0] / self.duration, 4), round(k[1], 4)] for k in keys]

    def _speed_limits(self):
        return (-project.CURVE_MAX if project.curve_reverses(self.clip) else project.CURVE_MIN), project.CURVE_MAX

    def _fixed(self, ri, i):
        """Whether key i of row ri stays where it is in time: the ends of a speed curve."""
        return is_speed(self.rows[ri]) and i in (0, len(self.rows[ri]["keys"]) - 1)

    def _range(self, ri):
        """(lo, hi) the values of row ri's graph run through, with room for its handles."""
        if ri in self.gzoom:
            return self.gzoom[ri]
        r = self.rows[ri]
        vals = [self._value(r, self.duration * i / 60) for i in range(61)]
        vals += [k[1] + k[5] for k in r["keys"]] + [k[1] + k[3] for k in r["keys"]] + [k[1] for k in r["keys"]]
        lo, hi = min(vals), max(vals)
        if hi - lo < 1e-9:
            m = max(abs(lo), 1e-3)
            lo, hi = lo - m / 2, hi + m / 2
        pad = (hi - lo) * 0.12
        return lo - pad, hi + pad

    def gy(self, ri, n, v):
        lo, hi = self.gr[ri]
        top = self.line_y(n) + 6
        return top + (hi - v) / (hi - lo) * (self.graph_h - 12)

    def gv(self, ri, n, y, rng=None):
        lo, hi = rng or self.gr[ri]
        return hi - (y - self.line_y(n) - 6) / (self.graph_h - 12) * (hi - lo)

    def _gitem(self, ri):
        return next((n for n, it in enumerate(self.items) if it == ("graph", ri)), None)

    def _ghandles(self, ri, i):
        """[(side, dt, dv)] of key i's handles in the graph; one of no length stands a third of the way to the next key."""
        keys, k = self.rows[ri]["keys"], self.rows[ri]["keys"][i]
        out = []
        if is_speed(self.rows[ri]):                       # (it eases by itself)
            return out
        if i + 1 < len(keys):
            out.append(("r", k[4], k[5]) if k[4] or k[5] else ("r", (keys[i + 1][0] - k[0]) / 3, (keys[i + 1][1] - k[1]) / 3))
        if i > 0:
            out.append(("l", k[2], k[3]) if k[2] or k[3] else ("l", (keys[i - 1][0] - k[0]) / 3, (keys[i - 1][1] - k[1]) / 3))
        return out

    def set_only_animated(self, on):
        self.only_animated = on
        self._layout()
        self.viewport().update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._layout()

    # -- geometry ---------------------------------------------------------------------------------
    def area_w(self):
        return max(1, self.viewport().width() - NAME_W - 6)

    def x(self, t):
        return NAME_W + (t - self.t0) / max(self.t1 - self.t0, 1) * self.area_w()

    def t_of(self, x):
        return self.t0 + (x - NAME_W) / self.area_w() * (self.t1 - self.t0)

    def snap_t(self, t):
        step = US / self.fps
        return round(t / step) * step

    def line_y(self, n):
        return RULER_H + self.offs[n] - self.verticalScrollBar().value()

    def line_at(self, y):
        if y < RULER_H:
            return None
        pos = y - RULER_H + self.verticalScrollBar().value()
        n = bisect.bisect_right(self.offs, pos) - 1
        return n if 0 <= n < len(self.items) and pos < self.offs[n] + self.hts[n] else None

    def key_pos(self, ri, i):
        n = next((n for n, it in enumerate(self.items) if it == ("row", ri)), None)
        if n is None:
            return None
        return QPointF(self.x(self.rows[ri]["keys"][i][0]), self.line_y(n) + ROW_H / 2)

    def _buttons(self, n):
        """{name: rect} of the buttons of line n, from the right: ↺ ▶ ◆ ◀."""
        y = self.line_y(n) + (ROW_H - BTN) / 2
        x = NAME_W - 6 - BTN
        out = {}
        for name in ("reset", "next", "key", "prev", "graph"):
            out[name] = QRectF(x, y, BTN, BTN)
            x -= BTN + 2
        return out

    # -- painting ---------------------------------------------------------------------------------
    def paintEvent(self, _):
        p = QPainter(self.viewport())
        w, h = self.viewport().width(), self.viewport().height()
        p.fillRect(self.viewport().rect(), theme.q("panel"))
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(QFont("Segoe UI", 9))
        area = QRectF(NAME_W, RULER_H, w - NAME_W, h - RULER_H)
        # outside the clip
        for a, b in ((self.t0, 0), (self.duration, self.t1)):
            if b > a:
                xa, xb = max(self.x(a), NAME_W), min(self.x(b), w)
                if xb > xa:
                    p.fillRect(QRectF(xa, RULER_H, xb - xa, h - RULER_H), theme.q("window"))
        p.save()
        p.setClipRect(QRectF(0, RULER_H, w, h - RULER_H))
        for n, it in enumerate(self.items):
            y = self.line_y(n)
            if y + self.hts[n] < RULER_H or y > h:
                continue
            if it[0] == "graph":
                self._paint_graph(p, n, y, w)
                continue
            if it[0] == "head":
                p.fillRect(QRectF(0, y, w, ROW_H), theme.q("tl_header"))
                p.setPen(theme.q("text"))
                p.drawText(QRectF(10, y, NAME_W - 14, ROW_H), Qt.AlignLeft | Qt.AlignVCenter,
                           ("▸ " if it[1] in self.collapsed else "▾ ") + it[2])
                continue
            ri = it[1]
            r = self.rows[ri]
            on = (r["g"], r["k"]) in self.pick
            p.fillRect(QRectF(0, y, w, ROW_H), theme.q("tl_header_sel") if on else (theme.q("panel_alt") if n % 2 else theme.q("panel")))
            p.setPen(theme.q("border"))
            p.drawLine(QPointF(0, y + ROW_H - 0.5), QPointF(w, y + ROW_H - 0.5))
            col = QColor(CURVE_COLORS[ri % len(CURVE_COLORS)])
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawEllipse(QPointF(16, y + ROW_H / 2), 4.5, 4.5)
            p.setPen(theme.q("text") if r["keys"] else theme.q("text_muted"))
            names = self._buttons(n)
            p.drawText(QRectF(28, y, names["graph"].left() - 32, ROW_H), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(r["label"] + EXTRAP_MARK.get(r["extrap"], ""), Qt.ElideRight,
                                                  int(names["graph"].left() - 34)))
            for name, text in (("graph", "∿"), ("prev", "◀"), ("key", "◆"), ("next", "▶"), ("reset", "↺")):
                lit = name == "key" and self._key_here(r) is not None or name == "graph" and (r["g"], r["k"]) in self.expanded
                p.setPen(theme.q("accent") if lit else theme.q("text_muted"))
                p.drawText(names[name], Qt.AlignCenter, text)
        # keys
        p.setClipRect(QRectF(NAME_W, RULER_H, w - NAME_W, h - RULER_H))
        rr = 6
        for n, it in enumerate(self.items):
            if it[0] != "row":
                continue
            y = self.line_y(n)
            if y + ROW_H < RULER_H or y > h:
                continue
            ri = it[1]
            r = self.rows[ri]
            for i in range(len(r["keys"])):
                pt = QPointF(self.x(r["keys"][i][0]), y + ROW_H / 2)
                if pt.x() < NAME_W - rr or pt.x() > w + rr:
                    continue
                on = (ri, i) in self.sel
                p.setPen(QPen(theme.q("text") if on else theme.q("text_muted"), 1.5))
                p.setBrush(theme.q("accent") if on else theme.q("tl_header_sel"))
                p.drawPolygon(QPolygonF([pt + QPointF(0, -rr), pt + QPointF(rr, 0), pt + QPointF(0, rr), pt + QPointF(-rr, 0)]))
                if i in self.linked.get((r["g"], r["k"]), ()):              # changes with other clips' keys (批量)
                    q = rr + 4
                    p.setPen(QPen(theme.q("info"), 1.5))
                    p.setBrush(Qt.NoBrush)
                    p.drawPolygon(QPolygonF([pt + QPointF(0, -q), pt + QPointF(q, 0), pt + QPointF(0, q), pt + QPointF(-q, 0)]))
        if self.drag is not None and self.drag["kind"] == "scale":
            d = self.drag
            p.setPen(QPen(theme.q("marker"), 1, Qt.DashLine))
            p.drawLine(QPointF(self.x(d["pivot"]), RULER_H), QPointF(self.x(d["pivot"]), h))
            p.setBrush(Qt.NoBrush)
            for (ri, i), t in (d["times"] or d["orig"]).items():
                kp = self.key_pos(ri, i)
                if kp is None:
                    continue
                pt = QPointF(self.x(t), kp.y())
                p.setPen(QPen(theme.q("accent"), 1.5))
                p.drawPolygon(QPolygonF([pt + QPointF(0, -rr), pt + QPointF(rr, 0), pt + QPointF(0, rr), pt + QPointF(-rr, 0)]))
        if self.guide is not None:
            p.setPen(QPen(theme.q("marker"), 1, Qt.DashLine))
            p.drawLine(QPointF(self.x(self.guide), RULER_H), QPointF(self.x(self.guide), h))
        if self.band is not None:
            p.setPen(QPen(theme.q("tl_guide"), 1, Qt.DashLine))
            p.setBrush(QColor(255, 255, 255, 35))
            p.drawRect(self.band)
        p.restore()
        # ruler and playhead
        p.fillRect(QRectF(0, 0, w, RULER_H), theme.q("tl_ruler"))
        span = (self.t1 - self.t0) / US
        ts = next((s for s in (1 / 60, 1 / 30, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 300) if span / s <= 8), 600)
        t = math.ceil(self.t0 / US / ts) * ts
        while t * US <= self.t1:
            xx = self.x(t * US)
            if xx >= NAME_W:
                p.setPen(theme.q("border"))
                p.drawLine(QPointF(xx, RULER_H), QPointF(xx, h))
                p.setPen(theme.q("text_muted"))
                p.drawText(QPointF(xx + 3, RULER_H - 8), f"{t:.3g}s")
            t += ts
        p.fillRect(QRectF(0, 0, NAME_W, RULER_H), theme.q("tl_ruler"))
        if self.t0 <= self.t <= self.t1:
            xx = self.x(self.t)
            if xx >= NAME_W:
                p.setPen(QPen(theme.q("danger"), 1.5))
                p.drawLine(QPointF(xx, 0), QPointF(xx, h))
        if not self.items:
            p.setPen(theme.q("text_muted"))
            p.drawText(QRectF(0, RULER_H, w, h - RULER_H), Qt.AlignCenter | Qt.TextWordWrap,
                       tr("選取一個片段") if self.clip is None else tr("沒有關鍵幀"))

    def _paint_graph(self, p, n, y, w):
        """The graph of a row's values under it: the curve, its keys on it and the handles of the selected keys."""
        ri = self.items[n][1]
        r = self.rows[ri]
        lo, hi = self.gr[ri]
        p.fillRect(QRectF(0, y, w, self.graph_h), theme.q("ne_canvas"))
        p.setPen(theme.q("border"))
        p.drawLine(QPointF(0, y + self.graph_h - 0.5), QPointF(w, y + self.graph_h - 0.5))
        p.setPen(theme.q("text_muted"))
        for v, al in ((hi, Qt.AlignTop), (lo, Qt.AlignBottom)):
            p.drawText(QRectF(0, y + 4, NAME_W - 8, self.graph_h - 8), Qt.AlignRight | al, f"{v * r['factor']:.4g}")
        p.save()
        p.setClipRect(QRectF(NAME_W, max(y, RULER_H), w - NAME_W, self.graph_h))
        col = QColor(CURVE_COLORS[ri % len(CURVE_COLORS)])
        path = QPainterPath()
        a, b = max(0.0, self.t0), min(float(self.duration), self.t1)
        steps = max(2, int((self.x(b) - self.x(a)) / 2)) if b > a else 0
        for i in range(steps + 1):
            t = a + (b - a) * i / steps
            pt = QPointF(self.x(t), self.gy(ri, n, self._value(r, t)))
            path.moveTo(pt) if i == 0 else path.lineTo(pt)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(col, 2))
        p.drawPath(path)
        rr = 5
        for i in range(len(r["keys"])):
            kp = QPointF(self.x(r["keys"][i][0]), self.gy(ri, n, r["keys"][i][1]))
            if (ri, i) in self.sel:
                for _side, dt, dv in self._ghandles(ri, i):
                    hp = QPointF(self.x(r["keys"][i][0] + dt), self.gy(ri, n, r["keys"][i][1] + dv))
                    p.setPen(QPen(theme.q("accent"), 1))
                    p.drawLine(kp, hp)
                    p.setBrush(theme.q("accent"))
                    p.drawEllipse(hp, 4.5, 4.5)
        for i in range(len(r["keys"])):
            kp = QPointF(self.x(r["keys"][i][0]), self.gy(ri, n, r["keys"][i][1]))
            on = (ri, i) in self.sel
            p.setPen(QPen(theme.q("text") if on else col, 1.5))
            p.setBrush(theme.q("accent") if on else theme.q("raised"))
            p.drawPolygon(QPolygonF([kp + QPointF(0, -rr), kp + QPointF(rr, 0), kp + QPointF(0, rr), kp + QPointF(-rr, 0)]))
        p.restore()

    def _ghit(self, pos):
        """("handle", row, key, side) or ("key", row, key) of a graph under pos."""
        n = self.line_at(pos.y())
        if n is None or self.items[n][0] != "graph":
            return None
        ri = self.items[n][1]
        keys = self.rows[ri]["keys"]
        near = lambda x, y: math.hypot(pos.x() - x, pos.y() - y) <= PICK
        for i in range(len(keys)):
            if (ri, i) in self.sel:
                for side, dt, dv in self._ghandles(ri, i):
                    if near(self.x(keys[i][0] + dt), self.gy(ri, n, keys[i][1] + dv)):
                        return "handle", ri, i, side
        for i in range(len(keys)):
            if near(self.x(keys[i][0]), self.gy(ri, n, keys[i][1])):
                return "key", ri, i
        return None

    # -- keys -------------------------------------------------------------------------------------
    def _key_here(self, r):
        """Index of the key of row r at the playhead."""
        tol = US / self.fps / 2
        return next((i for i, k in enumerate(r["keys"]) if abs(k[0] - self.t) <= tol), None)

    def _keep(self, r):
        return r["keys"][0][1] if r["keys"] else r["default"]

    def _emit(self, rows, final):
        """rows: {row index: keys} -> keysChanged."""
        if self.clip is None:
            return
        out = []
        for ri in sorted(rows):
            r = self.rows[ri]
            if is_speed(r):
                if final and rows[ri] != r["made"]:
                    self.speedCurveChanged.emit(self.clip["id"], self._points(rows[ri]))
                self.viewport().update()
                continue
            keep = self._keep(r)
            out.append((r["g"], r["k"], rows[ri], keep))
        if out:
            self.keysChanged.emit(self.clip["id"], out, final)

    def _hit(self, pos):
        n = self.line_at(pos.y())
        if n is None:
            return None
        for ri in {self.items[m][1] for m in (n - 1, n, n + 1) if 0 <= m < len(self.items) and self.items[m][0] == "row"}:
            for i in range(len(self.rows[ri]["keys"])):
                kp = self.key_pos(ri, i)
                if kp is not None and math.hypot(pos.x() - kp.x(), pos.y() - kp.y()) <= PICK:
                    return ri, i
        return None

    def _bounds(self):
        frame = US / self.fps
        lo, hi = -math.inf, math.inf
        moves = {(ri, i) for ri, i in self.sel if not self._fixed(ri, i)}
        for ri, i in moves:
            keys = self.rows[ri]["keys"]
            t = keys[i][0]
            if i == 0:
                lo = max(lo, -t)
            elif (ri, i - 1) not in moves:
                lo = max(lo, keys[i - 1][0] + frame - t)
            if i + 1 == len(keys):
                hi = min(hi, self.duration - t)
            elif (ri, i + 1) not in moves:
                hi = min(hi, keys[i + 1][0] - frame - t)
        return (lo, hi) if moves else (0.0, 0.0)

    def _set_sel(self, sel, ref=None):
        """ref: the key pressed. Points of the speed curve and keyframes are not selected together: those of ref's kind stay
        (without one, the keyframes)."""
        sel = set(sel)
        speed = {s for s in sel if is_speed(self.rows[s[0]])}
        if speed and speed != sel:
            sel = speed if ref is not None and is_speed(self.rows[ref[0]]) else sel - speed
        self.sel = sel
        self.viewport().update()

    def _on_edge(self, pos):
        """Whether pos is on the lower edge of a graph (where its height is dragged)."""
        n = self.line_at(pos.y())
        return n is not None and self.items[n][0] == "graph" and pos.y() >= self.line_y(n) + self.hts[n] - 5

    def _line_button(self, pos):
        n = self.line_at(pos.y())
        if n is None or pos.x() >= NAME_W:
            return None, None
        for name, rect in self._buttons(n).items():
            if rect.contains(pos) and self.items[n][0] == "row":
                return n, name
        return n, None

    def _press_button(self, n, name):
        r = self.rows[self.items[n][1]]
        ri = self.items[n][1]
        if name in ("prev", "next"):
            times = [k[0] for k in r["keys"]]
            tol = US / self.fps / 2
            cands = [x for x in times if (x > self.t + tol if name == "next" else x < self.t - tol)]
            if cands:
                self.seekRequested.emit(min(cands) if name == "next" else max(cands))
        elif name == "key":
            i = self._key_here(r)
            if is_speed(r) and i is None:
                self._add_speed_key(ri, int(min(max(self.snap_t(self.t), 0), self.duration)))
            elif i is None:
                self.addAtPlayhead.emit(self.clip["id"], [(r["g"], r["k"])])
            elif not self._fixed(ri, i):
                self._emit({ri: [k for j, k in enumerate(r["keys"]) if j != i]}, True)
        elif name == "graph":
            self.expanded ^= {(r["g"], r["k"])}
            self._layout()
            self.viewport().update()
        elif name == "reset" and is_speed(r):               # (its editor's 重設: 1x all along)
            self._emit({ri: [[k[0], 1.0, 0.0, 0.0, 0.0, 0.0] for k in r["keys"]]}, True)
        elif name == "reset" and r["keys"]:
            self._emit({ri: []}, True)

    def _add_speed_key(self, ri, t):
        """A point on the speed curve at clip time t (none next to another), selected."""
        r = self.rows[ri]
        if any(abs(k[0] - t) < US / self.fps for k in r["keys"]):
            return
        keys = sorted(copy.deepcopy(r["keys"]) + [[t, self._value(r, t), 0.0, 0.0, 0.0, 0.0]], key=lambda k: k[0])
        r["keys"] = keys
        self.sel = {(ri, next(i for i, k in enumerate(keys) if k[0] == t))}
        self._emit({ri: keys}, True)

    # -- mouse ------------------------------------------------------------------------------------
    def mousePressEvent(self, e):
        pos = e.position()
        self.setFocus()
        self.glide.stop()
        if self.drag is not None and self.drag["kind"] == "scale":
            self._end_scale(e.button() == Qt.LeftButton)
            return
        if mousebind.pick(self.mouse_area, e, ("pan",)) == "pan":     # (按鍵行為: the middle button)
            self.drag = {"kind": "pan", "pos": pos, "t0": self.t0, "t1": self.t1}
            return
        if e.button() != Qt.LeftButton or self.clip is None:
            return
        if self._on_edge(pos):
            self.drag = {"kind": "gsize", "y": pos.y(), "h": self.graph_h}
            return
        if pos.y() < RULER_H:
            if pos.x() >= NAME_W:
                self.drag = {"kind": "seek"}
                self.seekRequested.emit(min(max(self.t_of(pos.x()), 0), self.duration))
            return
        if pos.x() < NAME_W:
            n, name = self._line_button(pos)
            if n is None:
                return
            if name:
                self._press_button(n, name)
            elif self.items[n][0] == "head":
                g = self.items[n][1]
                self.collapsed ^= {g}
                self._layout()
                self.viewport().update()
            else:
                r = self.rows[self.items[n][1]]
                key = (r["g"], r["k"])
                self.pick = (self.pick ^ {key}) if e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier) else {key}
                self.picked.emit()
                self.viewport().update()
            return
        adding = bool(e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier))
        gh = self._ghit(pos)
        if gh is not None and gh[0] == "handle":
            _k, ri, i, side = gh
            if (ri, i) not in self.sel:
                self._set_sel({(ri, i)})
            horig = {}                                             # (the same side's handle of every selected key)
            for rj, j in self.sel:
                for sd, dt, dv in self._ghandles(rj, j):
                    if sd == side:
                        horig[rj, j] = (dt, dv)
            self.drag = {"kind": "ghandle", "ref": (ri, i), "side": side, "moved": False, "horig": horig,
                         "n": self._gitem(ri), "range": self.gr[ri], "ranges": {rj: self.gr.get(rj) or self._range(rj) for rj, _ in horig},
                         "orig": {rj: copy.deepcopy(self.rows[rj]["keys"]) for rj, _ in horig}}
            return
        ref = (gh[1], gh[2]) if gh is not None else self._hit(pos)
        if ref is not None:
            if adding:
                self._set_sel(self.sel ^ {ref}, ref)
                if ref not in self.sel:
                    return
            elif ref not in self.sel:
                self._set_sel({ref})
            self.drag = {"kind": "keys", "pos": pos, "moved": False, "bounds": self._bounds(),
                         "orig": {ri: copy.deepcopy(self.rows[ri]["keys"]) for ri, _ in self.sel}, "sel": set(self.sel), "ref": ref}
            if gh is not None:                                  # (in a graph the values move as well)
                self.drag.update({"gri": ref[0], "range": self.gr[ref[0]], "n": self._gitem(ref[0])})
            return
        self.drag = {"kind": "band", "pos": pos, "moved": False, "base": set(self.sel) if adding else set()}

    def mouseMoveEvent(self, e):
        d = self.drag
        pos = e.position()
        if d is not None and d["kind"] in self.WRAP_KINDS:
            if not d.get("wrap"):                           # (this drag's first move)
                d["wrap"] = True
                d["view"] = (self.t0, self.t1)              # (the view the drag counts on: it may follow the drag since)
                self.wrap.start()
            pos = self.wrap.pos(e)
        if d is None:
            self.setCursor(Qt.SizeVerCursor if self._on_edge(pos) else
                           Qt.SizeAllCursor if pos.x() >= NAME_W and (self._hit(pos) or self._ghit(pos)) else Qt.ArrowCursor)
            return
        if d["kind"] == "scale":
            self._scale_to(pos.x())
            return
        if d["kind"] == "gsize":
            self.graph_h = int(min(max(d["h"] + pos.y() - d["y"], 70), 900))
            self._layout()
            self.viewport().update()
            return
        if d["kind"] == "pan":
            dt = (pos.x() - d["pos"].x()) / self.area_w() * (d["t1"] - d["t0"])
            self.t0, self.t1 = d["t0"] - dt, d["t1"] - dt
            self.glide.sample(pos.x(), pos.y())
            self.viewport().update()
        elif d["kind"] == "seek":
            t0, t1 = d.get("view") or (self.t0, self.t1)
            t = min(max(t0 + (pos.x() - NAME_W) / self.area_w() * (t1 - t0), 0), self.duration)
            self._follow_x(self.x(t))
            self.seekRequested.emit(t)
            self.viewport().update()
        elif d["kind"] == "band":
            if not d["moved"] and (pos - d["pos"]).manhattanLength() < 4:
                return
            d["moved"] = True
            self.band = QRectF(d["pos"], pos).normalized()
            hit = {(ri, i) for ri, r in enumerate(self.rows) for i in range(len(r["keys"]))
                   if (kp := self.key_pos(ri, i)) is not None and self.band.contains(kp)}
            self._set_sel(d["base"] | hit)
        elif d["kind"] == "ghandle":
            ri, i = d["ref"]
            k = self.rows[ri]["keys"][i]
            t = min(max(self.t_of(pos.x()), 0), self.duration)
            v = self.gv(ri, d["n"], pos.y(), d["range"])
            o_dt, o_dv = d["horig"][ri, i]
            ddt, ddv = (t - k[0]) - o_dt, (v - k[1]) - o_dv             # how far the pressed handle has gone ...
            px = ddv / (d["range"][1] - d["range"][0]) * (self.graph_h - 12)
            for (rj, j), (hdt, hdv) in d["horig"].items():                # ... and every selected key's goes as far
                keys = self.rows[rj]["keys"]
                kk = keys[j]
                lo, hi = d["ranges"][rj]
                new_dv = hdv + px / (self.graph_h - 12) * (hi - lo)
                if d["side"] == "r":
                    kk[4] = min(max(hdt + ddt, 0), keys[j + 1][0] - kk[0])
                    kk[5] = new_dv
                else:
                    kk[2] = max(min(hdt + ddt, 0), -(kk[0] - keys[j - 1][0]))
                    kk[3] = new_dv
            d["moved"] = True
            self.viewport().update()
            self._emit({rj: copy.deepcopy(self.rows[rj]["keys"]) for rj in d["orig"]}, False)
        elif d["kind"] == "keys":
            if not d["moved"] and (pos - d["pos"]).manhattanLength() < 3:
                return
            d["moved"] = True
            frame = US / self.fps
            raw = self.t_of(pos.x()) - self.t_of(d["pos"].x())
            dt = round(raw / frame) * frame
            self.guide = None
            if self.snap_on and not e.modifiers() & Qt.AltModifier:
                dt = self._snapped(d, raw, dt)
            lo, hi = d["bounds"]
            dt = min(max(dt, lo), hi)
            dv = 0.0
            if d.get("gri") is not None:
                lo, hi = d["range"]
                dv = -(pos.y() - d["pos"].y()) / (self.graph_h - 12) * (hi - lo)
            for ri, i in self.sel:
                if not self._fixed(ri, i):
                    self.rows[ri]["keys"][i][0] = int(round(d["orig"][ri][i][0] + dt))
                if ri == d.get("gri"):
                    v = d["orig"][ri][i][1] + dv
                    if is_speed(self.rows[ri]):
                        v = min(max(v, self._speed_limits()[0]), self._speed_limits()[1])
                    self.rows[ri]["keys"][i][1] = v
            ri, i = d["ref"]
            self._follow_x(self.x(self.rows[ri]["keys"][i][0]))      # (the pressed key stays in view)
            self.viewport().update()
            self._emit({ri: copy.deepcopy(self.rows[ri]["keys"]) for ri in d["orig"]}, False)

    def _snapped(self, d, raw, dt):
        """dt, or the move that brings a dragged key onto the playhead, another key or an end of the clip when one is near."""
        goals = [self.t, 0, self.duration] + [k[0] for ri, r in enumerate(self.rows) for i, k in enumerate(r["keys"])
                                              if (ri, i) not in d["sel"]]
        tol = SNAP_PX / self.area_w() * (self.t1 - self.t0)
        best = None
        for ri, i in d["sel"]:
            if self._fixed(ri, i):
                continue
            o = d["orig"][ri][i][0]
            for g in goals:
                gap = g - (o + raw)
                if abs(gap) <= tol and (best is None or abs(gap) < abs(best[0])):
                    best = (gap, g)
        if best is None:
            return dt
        self.guide = best[1]
        return raw + best[0]

    def mouseReleaseEvent(self, e):
        if self.drag is not None and self.drag["kind"] == "scale":
            return
        d, self.drag = self.drag, None
        self.guide = None
        if d is not None and d.get("wrap"):
            back = None
            if d["kind"] == "keys":
                ri, i = d["ref"]
                back = QPointF(self.x(self.rows[ri]["keys"][i][0]), d["pos"].y())
            elif d["kind"] == "seek":
                back = QPointF(self.x(self.t), RULER_H / 2)
            self.wrap.stop(back)
        if d is None:
            return
        if d["kind"] == "gsize":
            self.graphResized.emit(self.graph_h)
            return
        if d["kind"] == "pan":
            self.glide.release()
            return
        if d["kind"] == "band":
            self.band = None
            if not d["moved"]:
                if not d["base"]:
                    self._set_sel(set())
                self.seekRequested.emit(min(max(self.t_of(e.position().x()), 0), self.duration))
            self.viewport().update()
        elif d["kind"] == "ghandle":
            if d["moved"]:
                self._emit({rj: copy.deepcopy(self.rows[rj]["keys"]) for rj in d["orig"]}, True)
        elif d["kind"] == "keys" and d["moved"]:
            self._emit({ri: copy.deepcopy(self.rows[ri]["keys"]) for ri in d["orig"]}, True)
        elif d["kind"] == "keys" and not (e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier)):
            self._set_sel({d["ref"]})

    def mouseDoubleClickEvent(self, e):
        pos = e.position()
        if e.button() != Qt.LeftButton or self.clip is None:
            return
        n = self.line_at(pos.y())
        if n is None:
            return
        if pos.x() < NAME_W:
            if self.items[n][0] == "row" and self._line_button(pos)[1] is None:
                r = self.rows[self.items[n][1]]
                self.pick = {(r["g"], r["k"])}
                if is_speed(r):                              # (the curve editor has no such row: its graph here)
                    self.pick = set()
                    self.expanded |= {SPEED}
                    self._layout()
                    self.viewport().update()
                    return
                self.picked.emit()
                self.openCurve.emit()
            return
        if self.items[n][0] not in ("row", "graph") or self._hit(pos) is not None or self._ghit(pos) is not None:
            return
        ri = self.items[n][1]
        r = self.rows[ri]
        t = int(self.snap_t(min(max(self.t_of(pos.x()), 0), self.duration)))
        if any(abs(k[0] - t) < US / self.fps for k in r["keys"]):
            return
        if is_speed(r):
            self._add_speed_key(ri, t)
            return
        cur = holder(self.clip, r["g"]).get(r["k"])
        v = curves.value({"keys": r["keys"]} if r["keys"] else (cur if cur is not None else r["default"]), t)
        keys = copy.deepcopy(r["keys"]) + [[t, v, 0.0, 0.0, 0.0, 0.0]]
        keys.sort(key=lambda k: k[0])
        r["keys"] = keys
        self.sel = {(ri, next(i for i, k in enumerate(keys) if k[0] == t))}
        self._emit({ri: keys}, True)

    def wheelEvent(self, e):
        pos = e.position()
        mods = e.modifiers()
        pad = wheel.touchpad(e)
        n = self.line_at(pos.y())
        graph = n is not None and self.items[n][0] == "graph"
        act = mousebind.pick(self.mouse_area, e, ("zoom_v", "zoom", "scroll", "hscroll") if graph else ("zoom", "scroll", "hscroll"))
        if act == "zoom_v":                                  # (按鍵行為: Alt) the values of that graph: zoom, Shift: move
            ri = self.items[n][1]
            lo, hi = self.gr[ri]
            if mods & Qt.ShiftModifier:
                dv = wheel.notch(e) * (hi - lo) / 10
                self.gzoom[ri] = (lo + dv, hi + dv)
            else:
                a = self.gv(ri, n, pos.y())
                f = 0.8 ** wheel.notch(e)
                self.gzoom[ri] = (a - (a - lo) * f, a + (hi - a) * f)
            self._layout()
        elif act == "zoom":
            self.glide.stop()
            if pad:                                          # (a touchpad is smooth already: at once)
                self._zoom_by(wheel.notch(e), pos.x())
            else:
                self.zoom_glide.add(wheel.notch(e), pos.x())
        elif act == "hscroll":
            self.glide.stop()
            dx, dy = wheel.pixels(e, self.area_w() / 10, self.area_w() / 10)
            dx = dy if abs(dy) >= abs(dx) else dx
            (self._scroll_time if pad else self.time_glide.add)(dx, None)
        elif act == "scroll":
            self.glide.stop()
            dx, dy = wheel.pixels(e, 0, ROW_H)
            if dy:
                (self._scroll_rows if pad else self.row_glide.add)(dy, None)
            if dx:
                (self._scroll_time if pad else self.time_glide.add)(dx, None)
        self.viewport().update()
        e.accept()

    def keyPressEvent(self, e):
        if self.drag is not None and self.drag["kind"] == "scale":
            if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape):
                self._end_scale(e.key() != Qt.Key_Escape)
            e.accept()
        elif shortcuts.matches("keysheet.scale", e.key(), e.modifiers()):
            self.start_scale()
            e.accept()
        elif self._command(e) is not None:
            if self.drag is None:                            # (not under a key that is being dragged)
                getattr(self, self._command(e))()
            e.accept()
        elif e.key() in (Qt.Key_Delete, Qt.Key_Backspace, Qt.Key_X) and not e.modifiers() & ~Qt.ShiftModifier:
            self.delete_selected()
            e.accept()
        elif e.key() == Qt.Key_A and e.modifiers() & Qt.ControlModifier:
            self._set_sel({(ri, i) for ri, r in enumerate(self.rows) for i in range(len(r["keys"]))})
            e.accept()
        elif e.key() == Qt.Key_D and e.modifiers() & Qt.ControlModifier:
            self._set_sel(set())
            e.accept()
        else:
            super().keyPressEvent(e)

    # what the menu of a key does, each a command that can be given a key (shortcuts.py): (command, method)
    ACTIONS = (("keysheet.align_playhead", "align_playhead"), ("keysheet.align_first", "align_first"),
               ("keysheet.distribute", "distribute"), ("keysheet.reverse", "reverse"),
               ("keysheet.simplify", "simplify"), ("keysheet.smooth", "smooth"))

    def _command(self, e):
        """The method of the ACTIONS the key event is a key of, or None."""
        return next((fn for cid, fn in self.ACTIONS if shortcuts.matches(cid, e.key(), e.modifiers())), None)

    def event(self, e):
        if e.type() == e.Type.ShortcutOverride and self.hasFocus():       # (these keys are the window's otherwise)
            k = e.key()
            if shortcuts.matches("keysheet.scale", k, e.modifiers()) or self._command(e) is not None or self.drag is not None and self.drag["kind"] == "scale":
                e.accept()
                return True
            if k in (Qt.Key_Delete, Qt.Key_Backspace, Qt.Key_X) and not e.modifiers() & ~Qt.ShiftModifier or \
                    e.modifiers() & Qt.ControlModifier and k in (Qt.Key_A, Qt.Key_D):
                e.accept()
                return True
        return super().event(e)

    # -- aligning ---------------------------------------------------------------------------------
    def _extrap_menu(self, e, n):
        """Right-click on a row's name: what the parameter does after its last key and before its first."""
        r = self.rows[self.items[n][1]]
        if is_speed(r):
            return
        prop = f"{r['g']}.{r['k']}"
        baked = prop in (self.clip.get("expr") or {})
        menu = QMenu(self)
        if self.menu_extender is not None and prop in components.number_props_of(self.clip) + components.instance_props(self.clip):
            self.menu_extender(menu, [self.clip["id"]], prop)     # (what it can follow: as its field's menu)
            menu.addSeparator()
        if not baked and len(r["keys"]) < 2:
            if not menu.isEmpty():
                menu.exec(e.globalPos())
            return
        if baked:                                           # (an expression, 映射 or LFO drives it)
            menu.addAction(tr("烘焙成關鍵幀")).triggered.connect(
                lambda _=False: self.bakeRequested.emit(self.clip["id"], r["g"], r["k"]))
            if len(r["keys"]) < 2:
                menu.exec(e.globalPos())
                return
            menu.addSeparator()
        for mode, text in ((None, tr("保持")), ("loop", tr("循環")), ("pingpong", tr("乒乓")), ("linear", tr("線性延伸"))):
            act = menu.addAction(text)
            act.setCheckable(True)
            act.setChecked(r["extrap"] == mode)
            act.triggered.connect(lambda _=False, m=mode: self.extrapChanged.emit(self.clip["id"], r["g"], r["k"], m))
        menu.exec(e.globalPos())

    def contextMenuEvent(self, e):
        pos = e.pos()
        if pos.x() < NAME_W and self.clip is not None:
            n = self.line_at(pos.y())
            if n is not None and self.items[n][0] == "row" and self._line_button(QPointF(pos))[1] is None:
                self._extrap_menu(e, n)
            return
        if pos.y() < RULER_H:
            return
        ref = self._hit(QPointF(pos))
        if ref is None:
            return
        if ref not in self.sel:
            self._set_sel({ref})
        menu = QMenu(self)
        for cid, fn in self.ACTIONS:
            act = shortcuts.hint(menu.addAction(tr(shortcuts.BY_ID[cid].label)), cid)
            act.triggered.connect(lambda _=False, f=getattr(self, fn): f())
        menu.exec(e.globalPos())

    def _plan(self, times):
        """({row: keys}, selection) for selected keys at new times {(row, key index): us}, or None. Rows are put in time
        order again; a result that puts two keys less than half a frame apart, or a key outside the clip, is refused. (The ends
        of a speed curve stay where they are.)"""
        times = {(ri, i): t for (ri, i), t in times.items() if not self._fixed(ri, i)}
        if not times:
            return None
        gap = US / self.fps / 2
        rows, sel = {}, set(self.sel)
        for ri in {ri for ri, _ in times}:
            r = self.rows[ri]
            keys = [copy.deepcopy(k) for k in r["keys"]]
            for (rj, i), t in times.items():
                if rj == ri:
                    keys[i][0] = int(round(t))
            if min(k[0] for k in keys) < 0 or max(k[0] for k in keys) > self.duration:
                return None
            order = sorted(range(len(keys)), key=lambda i: (keys[i][0], (ri, i) not in times))
            keys = [keys[i] for i in order]
            if any(b[0] - a[0] < gap for a, b in zip(keys, keys[1:])):
                return None
            for n, k in enumerate(keys):                   # (a handle does not reach past its neighbour)
                if n + 1 < len(keys):
                    k[4] = min(k[4], keys[n + 1][0] - k[0])
                if n:
                    k[2] = max(k[2], -(k[0] - keys[n - 1][0]))
            rows[ri] = keys
            sel = {s for s in sel if s[0] != ri} | {(ri, order.index(i)) for (rj, i) in times if rj == ri}
        return rows, sel

    def _set_times(self, times):
        plan = self._plan(times)
        if plan is None:
            return False
        rows, self.sel = plan
        for ri, keys in rows.items():
            self.rows[ri]["keys"] = keys
        self._emit(rows, True)
        return True

    # -- scaling ----------------------------------------------------------------------------------
    def start_scale(self):
        """S: the selected keys' distances from the playhead grow and shrink with the pointer (to the right: more); a click
        sets them, Esc or the right button leaves them."""
        if not self.sel or self.clip is None or self.drag is not None:
            return
        x0 = self.viewport().mapFromGlobal(self.cursor().pos()).x()
        self.drag = {"kind": "scale", "x0": x0, "pivot": int(self.snap_t(self.t)), "times": {}, "f": 1.0,
                     "orig": {(ri, i): self.rows[ri]["keys"][i][0] for ri, i in self.sel}}
        self.grabMouse()
        self.viewport().update()

    def _scale_to(self, x):
        d = self.drag
        d["f"] = f = 2 ** ((x - d["x0"]) / 150)
        frame = US / self.fps
        times = {k: d["pivot"] + round((o - d["pivot"]) * f / frame) * frame for k, o in d["orig"].items()}
        if self._plan(times) is not None:
            d["times"] = times
        self.viewport().update()

    def _end_scale(self, ok):
        d, self.drag = self.drag, None
        self.releaseMouse()
        if ok and d["times"] and d["times"] != d["orig"]:
            self._set_times(d["times"])
        self.viewport().update()

    def _per_row(self):
        out = {}
        for ri, i in sorted(self.sel):
            out.setdefault(ri, []).append(i)
        return out

    def align_playhead(self):
        """Every selected row's keys move together so its first selected key is at the playhead."""
        t = int(self.snap_t(self.t))
        times = {}
        for ri, idx in self._per_row().items():
            first = self.rows[ri]["keys"][idx[0]][0]
            times.update({(ri, i): self.rows[ri]["keys"][i][0] + t - first for i in idx})
        self._set_times(times)

    def align_first(self):
        """The same, to the earliest selected key of all."""
        per = self._per_row()
        if not per:
            return
        t = min(self.rows[ri]["keys"][idx[0]][0] for ri, idx in per.items())
        times = {}
        for ri, idx in per.items():
            first = self.rows[ri]["keys"][idx[0]][0]
            times.update({(ri, i): self.rows[ri]["keys"][i][0] + t - first for i in idx})
        self._set_times(times)

    def distribute(self):
        """In every row the selected keys spread evenly between its first and last of them (to whole frames)."""
        frame = US / self.fps
        times = {}
        for ri, idx in self._per_row().items():
            if len(idx) < 3:
                continue
            a, b = self.rows[ri]["keys"][idx[0]][0], self.rows[ri]["keys"][idx[-1]][0]
            for n, i in enumerate(idx):
                times[(ri, i)] = round((a + (b - a) * n / (len(idx) - 1)) / frame) * frame
        self._set_times(times)

    def reverse(self):
        """In every row the selected keys' values turn round in time (the first takes the last one's, ...); their handles go flat."""
        out = {}
        for ri, idx in self._per_row().items():
            if len(idx) < 2:
                continue
            ks = copy.deepcopy(self.rows[ri]["keys"])
            for i, v in zip(idx, reversed([ks[i][1] for i in idx])):
                ks[i][1] = v
                ks[i][2:6] = [0.0, 0.0, 0.0, 0.0]
            out[ri] = ks
        if out:
            for ri, ks in out.items():
                self.rows[ri]["keys"] = ks
            self._emit(out, True)

    def apply_bezier(self, spec):
        """The segment after every selected key shaped like the CSS cubic-bezier spec (x1, y1, x2, y2); False if no selected
        key has a key after it."""
        rows = {}
        for ri, i in sorted(s for s in self.sel if not is_speed(self.rows[s[0]])):
            keys = rows.setdefault(ri, copy.deepcopy(self.rows[ri]["keys"]))
            if i + 1 < len(keys):
                curves.apply_bezier(keys[i], keys[i + 1], *spec)
        rows = {ri: ks for ri, ks in rows.items() if ks != self.rows[ri]["keys"]}
        if not rows:
            return False
        for ri, ks in rows.items():
            self.rows[ri]["keys"] = ks
        self._emit(rows, True)
        return True

    def simplify(self):
        """In every row the span from its first to its last selected key is read frame by frame and kept as the fewest
        straight pieces that stay within half a percent of the range it moves through (curves.simplify): the keys
        between them go, the ends stay (a row with two selected keys at least: the keys between them are what is gone)."""
        step = US / self.fps
        out = {}
        for ri, idx in self._per_row().items():
            keys = self.rows[ri]["keys"]
            a, b = keys[idx[0]][0], keys[idx[-1]][0]
            if len(idx) < 2 or b - a < 2 * step or is_speed(self.rows[ri]):
                continue
            step_ = step * max(1, math.ceil((b - a) / step / 20000))             # (a long span is read more coarsely)
            samples, t = [], a
            while t < b:
                samples.append((int(round(t)), curves.value({"keys": keys}, t)))
                t += step_
            samples.append((b, curves.value({"keys": keys}, b)))
            new = [[t, copy.deepcopy(v), 0.0, 0.0, 0.0, 0.0] for t, v in curves.simplify(samples)]
            head = [copy.deepcopy(k) for k in keys if k[0] < a]
            rest = [copy.deepcopy(k) for k in keys if k[0] > b]
            if head:
                head[-1][4] = head[-1][5] = 0.0
            if rest:
                rest[0][2] = rest[0][3] = 0.0
            merged = head + new + rest
            if len(merged) < len(keys):
                out[ri] = merged
        if out:
            self.sel = set()
            for ri, ks in out.items():
                self.rows[ri]["keys"] = ks
            self._emit(out, True)

    def smooth(self):
        """The selected keys' handles run along the line through their neighbours (the ends of a row flat)."""
        out = {}
        for ri, idx in self._per_row().items():
            r = self.rows[ri]
            if r["color"] or is_speed(r):
                continue
            keys = copy.deepcopy(r["keys"])
            for i in idx:
                k = keys[i]
                if curves.discrete(k[1]) or isinstance(k[1], list):
                    continue
                prev = keys[i - 1] if i else None
                nxt = keys[i + 1] if i + 1 < len(keys) else None
                slope = (nxt[1] - prev[1]) / max(nxt[0] - prev[0], 1) if prev and nxt else 0.0
                k[2:6] = [0.0, 0.0, 0.0, 0.0]
                if prev:
                    k[2] = (prev[0] - k[0]) / 3
                    k[3] = slope * k[2]
                if nxt:
                    k[4] = (nxt[0] - k[0]) / 3
                    k[5] = slope * k[4]
            if keys != r["keys"]:
                out[ri] = keys
        if out:
            for ri, ks in out.items():
                self.rows[ri]["keys"] = ks
            self._emit(out, True)

    def delete_selected(self):
        if not self.sel:
            return
        rows = {}
        for ri in {ri for ri, _ in self.sel}:
            gone = {i for rj, i in self.sel if rj == ri and not self._fixed(rj, i)}
            rows[ri] = [copy.deepcopy(k) for i, k in enumerate(self.rows[ri]["keys"]) if i not in gone]
        self._set_sel(set())
        self._emit(rows, True)


class KeySheet(QWidget):
    """The panel: the key sheet and, on its button, the curve editor (curve_editor.py) showing the picked rows."""
    keysChanged = Signal(str, list, bool)
    speedCurveChanged = Signal(str, list)
    seekRequested = Signal(float)
    addAtPlayhead = Signal(str, list)
    keyJump = Signal(int)
    extrapChanged = Signal(str, str, str, object)
    bakeRequested = Signal(str, str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        top = QHBoxLayout()
        self.sheet_btn = QPushButton(tr("關鍵幀"))
        self.curve_btn = QPushButton(tr("曲線", "curve"))
        for b in (self.sheet_btn, self.curve_btn):
            b.setCheckable(True)
            top.addWidget(b)
        self.sheet_btn.setChecked(True)
        self.sheet_btn.clicked.connect(lambda: self.set_mode(False))
        self.curve_btn.clicked.connect(lambda: self.set_mode(True))
        self.only = QCheckBox(tr("只看有關鍵幀的"))
        self.only.setChecked(True)
        self.magnet = QCheckBox(tr("吸附", "curve"))
        self.magnet.setChecked(True)
        self.magnet.setToolTip(tr("拖動時貼齊播放頭、其他關鍵幀和片段兩端（按住 Alt 暫時不貼）"))
        self.magnet.toggled.connect(lambda on: setattr(self.sheet, "snap_on", on))
        top.addSpacing(10)
        top.addWidget(self.only)
        top.addWidget(self.magnet)
        self.batch = QCheckBox()
        self.batch.setStyleSheet(theme.sheet("QCheckBox { color: @info; }"))
        self.batch.hide()
        top.addWidget(self.batch)
        top.addStretch()
        fit = QPushButton(tr("全部顯示"))
        top.addWidget(fit)
        outer.addWidget(ToolbarScroll(top))
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.bezier_bar = QWidget()                 # (the curve editor has its own)
        bb = QVBoxLayout(self.bezier_bar)
        bb.setContentsMargins(0, 0, 0, 0)
        bb.setSpacing(3)
        brow = QHBoxLayout()
        self.bezier = QLineEdit()
        self.bezier.setPlaceholderText(tr("cubic-bezier，例：0.42, 0, 0.58, 1"))
        self.bezier.returnPressed.connect(self._apply_bezier)
        apply = QPushButton(tr("套用"))
        apply.clicked.connect(self._apply_bezier)
        brow.addWidget(QLabel(tr("曲線", "curve")))
        brow.addWidget(self.bezier, 1)
        brow.addWidget(apply)
        bb.addLayout(brow)
        prow = QHBoxLayout()
        for name, spec in PRESETS:
            b = QPushButton(tr(name))
            b.clicked.connect(lambda _=False, sp=spec: self.set_bezier(sp))
            prow.addWidget(b)
        eases = QPushButton(tr("緩動"))
        eases.setMenu(QMenu(eases))
        eases.menu().aboutToShow.connect(lambda: self._fill_eases(eases.menu()))
        mine = QPushButton(tr("我的曲線"))
        mine.setMenu(QMenu(mine))
        mine.menu().aboutToShow.connect(lambda: self.editor._fill_mine_into(mine.menu(), self.set_bezier))
        prow.addWidget(eases)
        prow.addWidget(mine)
        bb.addWidget(ToolbarScroll(prow))
        self.hint = QLabel("")
        self.hint.setStyleSheet(theme.sheet("color: @text_muted;"))
        bb.addWidget(self.hint)
        outer.addWidget(self.bezier_bar)
        self.sheet = SheetCanvas()
        self.editor = CurveEditor()
        self.stack.addWidget(self.sheet)
        self.stack.addWidget(self.editor)
        self.only.toggled.connect(self.sheet.set_only_animated)
        fit.clicked.connect(self._fit)
        for src in (self.sheet, self.editor):
            src.keysChanged.connect(self.keysChanged)
            src.seekRequested.connect(self.seekRequested)
            src.addAtPlayhead.connect(self.addAtPlayhead)
            src.keyJump.connect(self.keyJump)
        self.sheet.extrapChanged.connect(self.extrapChanged)
        self.sheet.speedCurveChanged.connect(self.speedCurveChanged)
        self.store = None                              # (get(key, default), set(key, value)) of what the panel remembers: use_store()
        self.only.toggled.connect(lambda on: self._remember("keysheet_only", on))
        self.magnet.toggled.connect(lambda on: self._remember("keysheet_snap", on))
        self.editor.rows_btn.toggled.connect(lambda on: self._remember("curves_rows", on))
        self.editor.speed_btn.toggled.connect(lambda on: self._remember("curves_speed", on))
        self.sheet.graphResized.connect(lambda h: self._remember("keysheet_graph_h", h))
        self.sheet.bakeRequested.connect(self.bakeRequested)
        self.sheet.openCurve.connect(lambda: self.set_mode(True))
        self.batch.setChecked(True)                    # (one 一起修改 for both views: the curve editor's)
        self.batch.toggled.connect(self.editor.batch.setChecked)
        self.editor.batch.toggled.connect(self.batch.setChecked)
        self.batch.toggled.connect(lambda _on: self._links_shown())
        self.clip = None

    def _remember(self, key, value):
        if self.store is not None:
            self.store[1](key, value)

    def use_store(self, get, put):
        """What the panel keeps between runs: 只看有關鍵幀的, 吸附, the height of the graphs, 分行 and 速度 of the curve view."""
        def flag(key, default):
            return str(get(key, default)).lower() not in ("false", "0")

        self.store = None                              # (not while it is set)
        self.only.setChecked(flag("keysheet_only", True))
        self.magnet.setChecked(flag("keysheet_snap", True))
        try:
            h = int(float(get("keysheet_graph_h", self.sheet.graph_h)))
        except (TypeError, ValueError):
            h = self.sheet.graph_h
        self.sheet.graph_h = min(max(h, 70), 900)
        self.sheet._layout()
        self.editor.rows_btn.setChecked(flag("curves_rows", False))
        self.editor.speed_btn.setChecked(flag("curves_speed", False))
        self.store = (get, put)

    def _fit(self):
        if self.stack.currentWidget() is self.sheet:
            self.sheet.fit()
            self.sheet.viewport().update()
        else:
            self.editor.canvas.fit()

    @property
    def curve_mode(self):
        return self.stack.currentWidget() is self.editor

    def _fill_eases(self, menu):
        menu.clear()
        for name, trio in EASES:
            sub = menu.addMenu(name)
            for side, n in EASE_SIDES:
                sub.addAction(CurveEditor.ease_icon(trio[n]), tr(side), lambda sp=trio[n]: self.set_bezier(sp))

    def set_bezier(self, spec):
        if self.sheet.apply_bezier(spec):
            self.hint.setText("")
        else:
            self.hint.setText(tr("先選一個後面還有關鍵幀的關鍵幀"))

    def _apply_bezier(self):
        try:
            self.set_bezier(curves.parse_bezier(self.bezier.text()))
        except ValueError as exc:
            self.hint.setText(str(exc))

    def set_mode(self, curve):
        self.bezier_bar.setVisible(not curve)
        self.sheet_btn.setChecked(not curve)
        self.curve_btn.setChecked(curve)
        if curve:
            self.editor.show_only(self.sheet.pick - {SPEED})
        self.stack.setCurrentWidget(self.editor if curve else self.sheet)

    # -- the window's side: the same calls as the curve editor ------------------------------------
    def set_clip(self, c, t, fps):
        self.clip = c
        self.sheet.set_clip(c, t, fps)
        self.editor.set_clip(c, t, fps)

    def set_time(self, c, t):
        self.sheet.set_time(t)
        self.editor.set_time(c, t)

    def set_links(self, others, linked, links):
        self.editor.set_links(others, linked, links)
        self._links = (others, linked, links)
        self._links_shown()

    def _links_shown(self):
        others, linked, links = getattr(self, "_links", (0, 0, {}))
        self.batch.setVisible(others > 0)
        self.batch.setEnabled(linked > 0)
        self.batch.setText(self.editor.batch.text())
        self.batch.setToolTip(self.editor.batch.toolTip())
        self.sheet.linked = links if linked > 0 and self.batch.isChecked() else {}
        self.sheet.viewport().update()

    def batch_on(self):
        return self.editor.batch_on()

    @property
    def typing(self):
        return self.editor.typing
