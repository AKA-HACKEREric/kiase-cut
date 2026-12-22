"""曲線變速's own editor (not the keyframe curves): the clip from its start (left) to its end
(right), the speed up the side in log scale (0.1x - 10x, 1x in the middle). Drag a point (the
first and last only up and down), double-click to add one, right-click one to take it away;
the clip's new length shows under it as the points move, and the edit is made on release. With 可倒放 the side runs
from -10x (bottom) through 0 (the middle: the picture holds) to 10x, each half in log scale but for a narrow linear band
round 0 (y_of); the timeline's speed line (timeline.py) uses the same scale."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import theme
from .. import project
from ..i18n import tr

LO, HI = math.log(project.CURVE_MIN), math.log(project.CURVE_MAX)
GRID = (0.1, 0.2, 0.5, 1.0, 2.0, 5.0, 10.0)
GRID_SIGNED = (10.0, 1.0, 0.0, -1.0, -10.0)
BAND = 0.08                                     # 可倒放: the share of each half that is linear, round 0 (|speed| under 0.1)


def y_of(s, signed=False):
    """Where speed s is up the side, 0 (bottom) - 1 (top)."""
    if not signed:
        return (math.log(min(project.CURVE_MAX, max(project.CURVE_MIN, s))) - LO) / (HI - LO)
    a = min(project.CURVE_MAX, abs(s))
    h = a / project.CURVE_MIN * BAND if a <= project.CURVE_MIN else BAND + (1 - BAND) * (math.log(a) - LO) / (HI - LO)
    return 0.5 + math.copysign(h, s) / 2


def s_of(y, signed=False):
    """The speed at y (0 - 1) up the side (y_of's inverse); 1x (and with signed -1x and 0) snap."""
    y = min(1.0, max(0.0, y))
    if not signed:
        s = math.exp(LO + y * (HI - LO))
        return 1.0 if abs(math.log(s)) < 0.04 else s
    h = abs(y - 0.5) * 2
    a = h / BAND * project.CURVE_MIN if h <= BAND else math.exp(LO + (h - BAND) / (1 - BAND) * (HI - LO))
    if h < 0.012:
        return 0.0
    if abs(math.log(max(a, 1e-9))) < 0.04:
        a = 1.0
    return a if y >= 0.5 else -a


class CurveField(QWidget):
    moved = Signal(list)                        # points while dragging
    committed = Signal(list)                    # points: the edit

    def __init__(self):
        super().__init__()
        self.points = [[0.0, 1.0], [1.0, 1.0]]
        self.shape = None                        # u -> speed: the clip's own curve, while its points are as they are in it
        self.drag = None
        self.playhead = None                     # 0 - 1 along the clip, or None
        self.signed = False                      # 可倒放: the side goes down to -10x
        self.setMinimumHeight(150)
        self.setMouseTracking(True)

    def area(self):
        return QRectF(34, 8, max(10, self.width() - 44), max(10, self.height() - 22))

    def to_px(self, u, s):
        r = self.area()
        return QPointF(r.left() + u * r.width(), r.bottom() - y_of(s, self.signed) * r.height())

    def from_px(self, p):
        r = self.area()
        u = min(1.0, max(0.0, (p.x() - r.left()) / r.width()))
        return u, s_of((r.bottom() - p.y()) / r.height(), self.signed)

    def speed_at(self, u):
        return self.shape(u) if self.shape is not None else project.curve_speed_at(self.points, u)

    def set_points(self, points, shape=None):
        if self.drag is None:
            self.points = [list(p) for p in points]
            self.shape = shape
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), theme.q("bar"))
        r = self.area()
        p.fillRect(r, theme.q("raised"))
        for s in GRID_SIGNED if self.signed else GRID:
            y = self.to_px(0, s).y()
            main = s == 1.0 or self.signed and s == 0.0
            p.setPen(QPen(theme.q("frame" if main else "border"), 1, Qt.SolidLine if main else Qt.DotLine))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(theme.q("text_muted"))
            p.drawText(QRectF(0, y - 8, 30, 16), Qt.AlignRight | Qt.AlignVCenter, f"{s:g}x")
        path = QPainterPath()
        for k in range(201):
            u = k / 200
            q = self.to_px(u, self.speed_at(u))
            path.moveTo(q) if k == 0 else path.lineTo(q)
        p.setPen(QPen(theme.q("info"), 2.5))
        p.drawPath(path)
        if self.playhead is not None:
            x = r.left() + self.playhead * r.width()
            p.setPen(QPen(QColor("#e5484d"), 1))
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        for i, (u, s) in enumerate(self.points):
            q = self.to_px(u, s)
            p.setPen(QPen(QColor("#ffffff"), 1.5))
            p.setBrush(QColor("#ffb347" if i == self.drag else "#6fb3ff"))
            p.drawEllipse(q, 6, 6)

    def _hit(self, pos):
        best = min(range(len(self.points)), key=lambda i: (self.to_px(*self.points[i]) - pos).manhattanLength())
        return best if (self.to_px(*self.points[best]) - pos).manhattanLength() <= 12 else None

    def mousePressEvent(self, e):
        i = self._hit(e.position())
        if e.button() == Qt.RightButton:
            if i is not None and 0 < i < len(self.points) - 1:
                del self.points[i]
                self.shape = None
                self.update()
                self.committed.emit([list(p) for p in self.points])
            return
        if e.button() == Qt.LeftButton and i is not None:
            self.drag = i
            self.update()

    def mouseDoubleClickEvent(self, e):
        if e.button() != Qt.LeftButton or self._hit(e.position()) is not None:
            return
        u, _s = self.from_px(e.position())
        if 0.0 < u < 1.0:
            self.points.append([round(u, 4), round(self.speed_at(u), 4)])
            self.points.sort()
            self.shape = None
            self.update()
            self.committed.emit([list(p) for p in self.points])

    def mouseMoveEvent(self, e):
        if self.drag is None:
            i = self._hit(e.position())
            self.setCursor(Qt.SizeAllCursor if i is not None else Qt.ArrowCursor)
            self.setToolTip(f"{self.points[i][1]:.2f}x" if i is not None else "")
            return
        u, s = self.from_px(e.position())
        i = self.drag
        if i == 0 or i == len(self.points) - 1:
            u = self.points[i][0]                          # (the ends stay at the clip's start and end)
        else:
            u = min(self.points[i + 1][0] - 0.01, max(self.points[i - 1][0] + 0.01, u))
        self.points[i] = [round(u, 4), round(s, 4)]
        self.shape = None
        self.update()
        self.moved.emit([list(p) for p in self.points])

    def mouseReleaseEvent(self, _e):
        if self.drag is not None:
            self.drag = None
            self.update()
            self.committed.emit([list(p) for p in self.points])


class SpeedCurveEditor(QWidget):
    """The field, the length it gives, 可倒放 and 重設 (flat at 1x)."""
    curveChosen = Signal(object)                 # points, or {points (None: as they are), reverse}

    def __init__(self):
        super().__init__()
        self.field = CurveField()
        self.span_us = 0.0                               # the part of the source the clip plays
        self.mean = 1.0
        self.length = QLabel()
        self.length.setStyleSheet(theme.sheet("color: @text_muted;"))
        self.reverse = QCheckBox(tr("可倒放"))
        self.reverse.setToolTip(tr("速度可以拉到 0 以下：0 是畫面停住，負的是倒著播（聲音也倒著）"))
        self.reverse.clicked.connect(lambda v: self.curveChosen.emit({"points": None, "reverse": bool(v)}))
        reset = QPushButton(tr("重設"))
        reset.setToolTip(tr("全部回到 1x"))
        reset.clicked.connect(lambda: self.curveChosen.emit([[u, 1.0] for u, _s in self.field.points]))
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.length, 1)
        row.addWidget(self.reverse)
        row.addWidget(reset)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.field)
        lay.addLayout(row)
        self.field.moved.connect(self._show_length)
        self.field.committed.connect(lambda pts: self.curveChosen.emit(pts))

    def show_clip(self, c, t_us):
        sc = c.get("speed_curve") or {}
        # (of a clip that was cut: the part of the curve it plays)
        self.field.set_points(project.curve_shown(c) if sc.get("points") else [[0.0, 1.0], [1.0, 1.0]],
                              (lambda u, c=c: project.curve_speed(c, u * c["duration_us"])) if sc.get("window") else None)
        self.field.signed = bool(sc.get("reverse"))
        self.reverse.setChecked(self.field.signed)
        self.mean = project.speed(c)
        self.span_us = c["duration_us"] * self.mean
        self.field.playhead = min(1.0, max(0.0, t_us / max(c["duration_us"], 1)))
        self.field.update()
        self._show_length(self.field.points)

    def _show_length(self, points):
        mean = project.curve_mean(points) if self.field.shape is None else self.mean
        if self.field.signed:
            self.length.setText(tr("長度 {v:.2f} 秒").format(v=self.span_us / mean / 1_000_000))
        else:
            self.length.setText(tr("長度 {v:.2f} 秒（平均 {v2:.2f}x）").format(v=self.span_us / mean / 1_000_000, v2=mean))
