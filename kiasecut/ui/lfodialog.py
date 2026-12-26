"""LFO (lfo.py): the wave, how fast it goes (Hz or seconds a cycle), how far it swings and about what, where in the
cycle it starts, how long it takes to swing fully, how long the speed takes to grow from slow, repeating or mirrored - with a picture of the number over the first
few cycles. The wave can be a cubic-bezier or a curve of any number of points, drawn over one cycle.
What is being set shows at once in the main preview (`live`), which can play meanwhile (`transport`: the button, or Space), the
moment it is at marked on the picture (`now`)."""
import copy
import time

from PySide6.QtCore import QEvent, QPointF, QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QInputDialog,
                               QLabel, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from .. import theme
from .. import lfo, mapping
from ..i18n import N_, tr
from . import mapdialog
from . import closedwindows, icons, inertia, viewglide, wheel
from .curvefield import CurveField
from .mapdialog import spin
from .menukeys import Menu
from .tools import BezierField
from .wrapdrag import WrapDrag


my_presets = lambda: []                      # () -> [{name, lfo}]: the presets kept (toolsdata.load_lfos)
keep_presets = lambda presets: None          # keeps this list of them (both set by the main window)
copied = None                                # the LFO copied last: {"lfo", "span": how wide its number's range is or None, "at": (level, s) or None}


def copy_lfo(s, span=None, at=None):
    """複製 LFO, for 貼上 LFO on another number."""
    global copied
    copied = {"lfo": copy.deepcopy(s), "span": span, "at": at}


def paste_lfo(centre, span=None, clip=True, at=None, controls=True):
    """The LFO copied last as it is on a number with this centre and range (span), whose clock starts at `at`; None: none was."""
    if copied is None:
        return None
    a, b = copied["at"], at
    return lfo.pasted(copied["lfo"], centre, span / copied["span"] if span and copied["span"] else 1.0, clip,
                      b[1] - a[1] if a and b and a[0] == b[0] else None, controls)


class WavePreview(QWidget):
    """The number over time: seconds across, the number up; the dashed line is the offset. The time moves and zooms as the
    timeline's does (the same inertia settings): the wheel scrolls it, Ctrl + wheel, a pinch or Ctrl + the middle button zooms it
    about the pointer, the middle (or left) button drags it with a little glide after; a double click goes back to the first few cycles.
    end: the seconds the clip lasts (None: it has none, or it is not known): what comes after it is shaded, and an LFO that does
    something at its end - a fade-out, a hold - is shown whole at first. now: the seconds the playhead is at (None: not on it)."""
    MIN_SPAN, MAX_SPAN = 0.01, 36000.0
    WHEEL_CHANNEL = {"dx": "timeline_scroll", "zoom": "timeline_zoom"}      # (inertia.py: the timeline's settings)

    def __init__(self):
        super().__init__()
        self.s = lfo.make()
        self.end = self.now = None
        self.by = None                      # what the LFO reads of the global parameters (rack.Moments)
        self.kept = (None, [])              # the points drawn last and what they are of (the playhead moves over the same ones)
        self.clip = False                   # (a clip's number: it has an end, known or not)
        self.view = None                    # (first second, last second) once zoomed or moved, else the first few cycles
        self.drag = None
        self._wheel_queue = {}
        self._wheel_x = 0.0
        self._wheel_last = 0.0
        self._wheel_timer = QTimer(self, interval=8)
        self._wheel_timer.timeout.connect(self._wheel_step)
        self.glide = viewglide.ViewGlide(self, self._glide_pan)
        self.wrap = WrapDrag(self, lambda: QRectF(0, 0, self.width(), self.height()), axes="x")
        self.setMinimumSize(320, 190)
        self.setToolTip(tr("滾輪左右移動時間，Ctrl + 滾輪（或 Ctrl + 中鍵拖曳）縮放，中鍵拖曳移動，按兩下回到預設"))

    def set_spec(self, s):
        self.s = s
        self.update()

    def set_now(self, seconds):
        if seconds != self.now:
            self.now = seconds
            self.update()

    def clip_end(self):
        """The seconds the fade-outs count back from: the clip's, or - it is not known - where the first view ends."""
        return None if not self.clip else self.end if self.end is not None else self.auto_seconds()

    def auto_seconds(self):
        s = self.s
        h = lfo.hz(s) if lfo.check(s) is None else 0.0
        span = 3.0 / h if h > 0 else 4.0
        ramp = s.get("ramp", 0.0)
        if ramp > 0 and h > 0:                      # (a ramp from slow: its 3 cycles at full speed come after it)
            span = ramp + span
        tail = s.get("ramp_out", 0.0) + s.get("hold", 0.0)
        span += tail + s.get("predelay", 0.0)
        if self.end:
            return self.end if tail or s.get("fade_out", 0.0) else max(0.05, min(self.end, max(span, s.get("fade", 0.0) * 1.5)))
        return max(span, s.get("fade", 0.0) * 1.5, (s.get("fade_out", 0.0) + s.get("hold", 0.0)) * 1.5, 0.05)

    def window(self):
        """(first second, seconds shown)."""
        if self.view is None:
            return 0.0, self.auto_seconds()
        return self.view[0], self.view[1] - self.view[0]

    def area(self):
        return QRectF(46, 10, self.width() - 58, self.height() - 34)

    def _set_view(self, t0, span):
        span = min(max(span, self.MIN_SPAN), self.MAX_SPAN)
        t0 = max(0.0, t0)
        self.view = (t0, t0 + span)
        self.update()

    def pan(self, dt):
        t0, span = self.window()
        self._set_view(t0 + dt, span)

    def zoom(self, f, x):
        """Zoom time by f (below 1: in) about the pixel x."""
        t0, span = self.window()
        area = self.area()
        k = min(1.0, max(0.0, (x - area.left()) / max(1.0, area.width())))
        new = min(max(span * f, self.MIN_SPAN), self.MAX_SPAN)
        self._set_view(t0 + (span - new) * k, new)

    def _glide_pan(self, dx, _dy):
        self.pan(-dx / max(1.0, self.area().width()) * self.window()[1])

    def wheelEvent(self, e):
        """As the timeline's wheel: a notch scrolls a tenth of the view, Ctrl + a notch zooms 1.25 times about the pointer; the
        motion is queued and let out as the glide setting says (a touchpad's own motion is applied as it comes)."""
        if e.modifiers() & Qt.ControlModifier:
            part = {"zoom": wheel.notch(e)}
            self._wheel_x = e.position().x()
        else:
            dx, dy = wheel.pixels(e, self.width() / 10, self.width() / 10)
            part = {"dx": -(dx if abs(dx) > abs(dy) else dy)}
        glide = {k: v for k, v in part.items() if not wheel.touchpad(e) and inertia.percent(self.WHEEL_CHANNEL[k])}
        self._wheel_apply({k: v for k, v in part.items() if k not in glide})
        if glide:
            for k, v in glide.items():
                self._wheel_queue[k] = self._wheel_queue.get(k, 0.0) + v
            if not self._wheel_timer.isActive():
                self._wheel_last = time.monotonic()
                self._wheel_timer.start()
        e.accept()

    def _wheel_step(self):
        now = time.monotonic()
        dt = (now - self._wheel_last) * 1000.0
        self._wheel_last = now
        part = {}
        for key, left in list(self._wheel_queue.items()):
            k = 1.0 - 0.5 ** (dt / max(inertia.half_life_ms(self.WHEEL_CHANNEL[key]), 1.0))
            small = 0.5 if key == "dx" else 0.01
            take = left if abs(left) * (1 - k) < small else left * k
            part[key] = take
            if take == left:
                del self._wheel_queue[key]
            else:
                self._wheel_queue[key] = left - take
        if not self._wheel_queue:
            self._wheel_timer.stop()
        self._wheel_apply(part)

    def _wheel_apply(self, part):
        if "zoom" in part:
            self.zoom(1.25 ** -part["zoom"], self._wheel_x)
        if "dx" in part:
            self.pan(part["dx"] / max(1.0, self.area().width()) * self.window()[1])

    def event(self, e):
        f = wheel.pinch(e)
        if f is not None:
            self.zoom(1 / f, e.position().x())
            return True
        return super().event(e)

    def mousePressEvent(self, e):
        self.glide.stop()
        if e.button() in (Qt.MiddleButton, Qt.LeftButton):
            t0, span = self.window()
            zoom = e.button() == Qt.MiddleButton and bool(e.modifiers() & Qt.ControlModifier)
            self.drag = {"kind": "zoom" if zoom else "pan", "x0": e.position().x(), "t0": t0, "span": span, "x": e.position().x()}

    def mouseMoveEvent(self, e):
        d = self.drag
        if d is None:
            return
        if not d.get("wrap"):
            d["wrap"] = True
            self.wrap.start()
        x = self.wrap.pos(e).x()
        area = self.area()
        if d["kind"] == "pan":
            self._set_view(d["t0"] - (x - d["x0"]) / max(1.0, area.width()) * d["span"], d["span"])
            self.glide.sample(x, 0.0)
        else:                                                # about the press; right: in
            k = min(1.0, max(0.0, (d["x"] - area.left()) / max(1.0, area.width())))
            at = d["t0"] + d["span"] * k
            span = min(max(d["span"] * 2 ** (-(x - d["x0"]) / 200), self.MIN_SPAN), self.MAX_SPAN)
            self._set_view(at - span * k, span)

    def mouseReleaseEvent(self, _e):
        d, self.drag = self.drag, None
        if d is not None:
            self.wrap.stop()
            if d["kind"] == "pan":
                self.glide.release()

    def mouseDoubleClickEvent(self, _e):
        self.glide.stop()
        self._wheel_queue.clear()
        self.view = None
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#18181b"))
        area = self.area()
        p.fillRect(area, QColor("#202024"))
        s = self.s
        if lfo.check(s):
            p.setPen(QColor("#ff7a7a"))
            p.drawText(area, Qt.AlignCenter, tr("（這個 LFO 算不出來）"))
            return
        t0, span = self.window()
        want = (repr(s), t0, span, area.width(), self.clip_end())
        if self.kept[0] != want:
            self.kept = (want, lfo.points(s, span, max(240, min(4000, int(area.width() * 2))), t0, self.clip_end(), self.by))
        pts = self.kept[1]
        ys = [y for _x, y in pts] + [s["offset"]]
        y0, y1 = min(ys), max(ys)
        if y1 - y0 < 1e-9:
            y0, y1 = y0 - 0.5, y1 + 0.5
        pad = (y1 - y0) * 0.08
        y0, y1 = y0 - pad, y1 + pad

        def at(x, y):
            return QPointF(area.left() + (x - t0) / span * area.width(), area.bottom() - (y - y0) / (y1 - y0) * area.height())
        p.setPen(QPen(QColor("#2c2c31"), 1, Qt.DotLine))
        for f in (0.25, 0.5, 0.75):
            p.drawLine(QPointF(area.left() + f * area.width(), area.top()), QPointF(area.left() + f * area.width(), area.bottom()))
        p.setPen(QPen(theme.q("text_faint"), 1, Qt.DashLine))
        p.drawLine(at(t0, s["offset"]), at(t0 + span, s["offset"]))
        path = QPainterPath(at(*pts[0]))
        for x, y in pts[1:]:
            path.lineTo(at(x, y))
        p.setPen(QPen(theme.q("info"), 2.5))
        p.drawPath(path)
        if self.end is not None and self.end < t0 + span:                  # (past the end of the clip)
            x = max(area.left(), at(self.end, y0).x())
            p.fillRect(QRectF(x, area.top(), area.right() - x, area.height()), QColor(24, 24, 27, 200))
            p.setPen(QPen(theme.q("text_faint"), 1))
            p.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
        if self.now is not None and t0 <= self.now <= t0 + span:
            q = at(self.now, lfo.safe(s, self.now, 0.0, self.clip_end(), self.by))
            p.setPen(QPen(QColor("#ffb347"), 1))
            p.drawLine(QPointF(q.x(), area.top()), QPointF(q.x(), area.bottom()))
            p.setPen(QPen(QColor("#ffffff"), 1.5))
            p.setBrush(QColor("#ffb347"))
            p.drawEllipse(q, 4, 4)
            p.setBrush(Qt.NoBrush)
        p.setPen(theme.q("text_muted"))
        p.setFont(QFont(p.font().family(), 8))
        p.drawText(QRectF(0, area.top() - 6, 44, 14), Qt.AlignRight | Qt.AlignVCenter, f"{y1:.4g}")
        p.drawText(QRectF(0, area.bottom() - 8, 44, 14), Qt.AlignRight | Qt.AlignVCenter, f"{y0:.4g}")
        p.drawText(QRectF(area.left(), area.bottom() + 3, 80, 16), Qt.AlignLeft, tr("{t0:.3g} 秒").format(t0=t0))
        p.drawText(QRectF(area.right() - 80, area.bottom() + 3, 80, 16), Qt.AlignRight, tr("{v:.3g} 秒").format(v=t0 + span))


KEYS = ("wave", "unit", "rate", "bpm", "amp", "offset", "phase", "fade", "fade_out", "ramp", "ramp_out", "hold", "predelay", "ramp_from", "loop", "width", "seed", "bipolar", "rel", "bezier",
        "curve", "smooth", "amp_by", "rate_by")


BEATS = ((0.25, N_("1/4 拍")), (1 / 3, N_("1/3 拍（三連音）")), (0.5, N_("半拍")), (1.0, N_("1 拍")), (2.0, N_("2 拍")), (4.0, N_("4 拍")),
         (8.0, N_("8 拍")), (16.0, N_("16 拍")))


class MixSpin(QDoubleSpinBox):
    """A number showing "--" while the LFOs being edited do not agree on it (until it is typed or stepped)."""

    def __init__(self, value, decimals=3, key=None, owner=None):
        self.mixed, self.key, self.owner = False, key, owner
        self.short = decimals > 3                       # (a number that needs its decimals now and then: no zeros at its end)
        super().__init__()
        self.setRange(-1e9, 1e9)
        self.setDecimals(decimals)
        self.setSingleStep(0.1)
        self.setKeyboardTracking(False)
        self.setValue(value)
        self.lineEdit().textEdited.connect(self._touch)
        self.valueChanged.connect(self._touch)

    def show_mixed(self):
        self.mixed = True
        self.lineEdit().setText("--")

    def put(self, v):
        """setValue(v), shown also when it was the hidden value of a mixed one."""
        if self.mixed:
            self.mixed = False
            self.lineEdit().setText(self.textFromValue(v))
        self.setValue(v)

    def textFromValue(self, v):
        if self.mixed:
            return "--"
        text, point = super().textFromValue(v), self.locale().decimalPoint()
        return text.rstrip("0").rstrip(point) if self.short and point in text else text

    def _touch(self, *_a):
        self.mixed = False
        if self.owner is not None:
            self.owner.touch(self.key)


class LfoDialog(QDialog):
    """Edit one LFO. `clip`: it is for a clip's number (a 疊加在原本的值上 box is offered). specs: the LFOs of
    several clips - a field they do not agree on shows "--" and is only written to them once it is changed.
    live(specs): what is set so far, to be shown (each change that can be worked out). seconds: how long the clip lasts.
    beats(): [(name, BPM, [where its beat 0 is on each LFO's clock], clip id)] of the sounds an LFO can keep time with; follows: whether
    it then goes on doing so when the sound is changed (beat_of), or only takes its numbers now.
    controls: {"amp": [...], "rate": [...]}: the global parameters that can control the amplitude and the speed. by: what the first
    LFO reads of them, for its picture (rack.Moments).
    now(): the seconds the playhead is at on the LFO's own clock, or None. transport: the preview's playback - playing(), toggle()."""

    def __init__(self, parent, title, s, note="", clip=False, specs=None, live=None, seconds=None, now=None, transport=None, beats=None, controls=None, by=None, follows=True):
        super().__init__(parent)
        specs = self.given = [lfo.clean(sp) for sp in specs or [s]]
        self.beats, self.beat0s = beats, [sp.get("beat0") for sp in specs]
        self.follows, self.beat_of = follows, specs[0].get("beat_of") or "" if all(sp.get("beat_of") == specs[0].get("beat_of") for sp in specs) else ""
        self.beat_set = False                           # (which sound it keeps time with was changed here)
        self.live, self.now, self.transport, self.clip = live, now, transport, clip
        self.shown = None                               # (what live() was last given)
        self.touched = set()
        self.base = dict(specs[0])
        self.mixed = {k for k in KEYS if any(sp.get(k) != specs[0].get(k) for sp in specs[1:])}
        self.setWindowTitle(title)
        self.setMinimumWidth(480)
        s = lfo.clean(s)
        lay = QVBoxLayout(self)
        if note:
            head = QLabel(note)
            head.setWordWrap(True)
            lay.addWidget(head)
        self.form = QFormLayout()
        self.preset = QPushButton(tr("選一個預設…"))
        self.preset.setAutoDefault(False)
        self.preset.setToolTip(tr("預設只帶波形、速度、相位、漸入這些，振幅和偏移留著這個數字自己的"))
        self.preset.clicked.connect(lambda: self.preset_menu().exec(self.preset.mapToGlobal(self.preset.rect().bottomLeft())))
        self.form.addRow(tr("預設", "preset"), self.preset)
        self.wave = QComboBox()
        for k, name in lfo.WAVES:
            self.wave.addItem(tr(name), k)
        self.wave.setCurrentIndex(self.wave.findData(s["wave"]))
        self.form.addRow(tr("波形"), self.wave)
        self.loop = QComboBox()
        for k, name in lfo.LOOPS:
            self.loop.addItem(tr(name), k)
        self.loop.setCurrentIndex(self.loop.findData(s["loop"]))
        self.loop.setToolTip(tr("重複：每個週期都從波形的開頭再跑一次；鏡像：先正著跑一遍，再倒著跑回來"))
        self.form.addRow(tr("週期的接法"), self.loop)
        self.unit = QComboBox()
        for k, name in lfo.UNITS:
            self.unit.addItem(tr(name), k)
        self.unit.setCurrentIndex(self.unit.findData(s["unit"]))
        self.rate = self.mix("rate", s["rate"], 6)                      # (a third of a beat has to stay one)
        row = QWidget()
        hl = QHBoxLayout(row)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(self.unit, 1)
        hl.addWidget(self.rate, 1)
        self.lengths = QPushButton(tr("常用長度"))
        self.lengths.setAutoDefault(False)
        self.lengths_menu = Menu(self.lengths)
        for v, name in BEATS:
            self.lengths_menu.addAction(tr(name), lambda v=v: self.load({"rate": v}))
        self.lengths.clicked.connect(lambda: self.lengths_menu.exec(self.lengths.mapToGlobal(self.lengths.rect().bottomLeft())))
        hl.addWidget(self.lengths)
        self.form.addRow(tr("速度", "lfo"), row)
        self.bpm = self.mix("bpm", s["bpm"], 3)
        self.bpm.setSingleStep(1.0)
        self.take = QPushButton()
        self.take.setAutoDefault(False)
        self.take.setToolTip(tr("跟著一個開了 BPM 對齊的聲音片段：用它的速度，週期從它的拍子上開始。之後改了那段聲音的 BPM、移動或變速，都會自己更新；自己輸入 BPM 就不再跟")
                             if follows else tr("用一個開了 BPM 對齊的聲音片段的速度，並讓週期從它的拍子上開始（這裡只抄下現在的，之後不會跟著改）"))
        self.take.clicked.connect(self._take_menu)
        self.take.setVisible(beats is not None)
        self.on_beat = QLabel()
        beat_row = QWidget()
        hl = QHBoxLayout(beat_row)
        hl.setContentsMargins(0, 0, 0, 0)
        for w in (self.bpm, self.take, self.on_beat):
            hl.addWidget(w)
        hl.addStretch(1)
        self.form.addRow("BPM", beat_row)
        self.amp, self.offset = self.mix("amp", s["amp"]), self.mix("offset", s["offset"])
        self.form.addRow(tr("振幅（擺多遠）"), self.amp)
        self.form.addRow(tr("偏移（擺動的中心）"), self.offset)
        self.bipolar = QCheckBox(tr("雙極（在中心上下擺；取消則只往上擺 0 – 振幅）"))
        self.bipolar.setChecked(s["bipolar"])
        self.form.addRow("", self.bipolar)
        self.phase = self.mix("phase", s["phase"], 1)
        self.phase.setSuffix(" °")
        self.form.addRow(tr("相位（一開始在週期的哪裡）"), self.phase)
        def pair(label, a, label_b, b, tip_a, tip_b):
            """Two seconds fields of one kind on a row (the second only for a clip's number)."""
            row = QWidget()
            hl = QHBoxLayout(row)
            hl.setContentsMargins(0, 0, 0, 0)
            for w, tip in ((a, tip_a), (b, tip_b)):
                w.setSuffix(tr(" 秒"))
                w.setToolTip(tip)
            hl.addWidget(a)
            if clip:
                hl.addWidget(QLabel(label_b))
                hl.addWidget(b)
            else:
                b.hide()
            hl.addStretch(1)
            self.form.addRow(label, row)

        self.fade = self.mix("fade", s["fade"], 2)
        self.fade_out = self.mix("fade_out", s["fade_out"], 2)
        pair(tr("漸入"), self.fade, tr("淡出"), self.fade_out, tr("從開始起，擺動的幅度花這麼久慢慢長到完整（0：一開始就是完整的）"),
             tr("到片段結尾前，擺動的幅度花這麼久慢慢收到 0（0：不淡出）"))
        self.ramp = self.mix("ramp", s["ramp"], 2)
        self.ramp_out = self.mix("ramp_out", s["ramp_out"], 2)
        pair(tr("時間漸入（由慢到快）"), self.ramp, tr("時間淡出（由快到慢）"), self.ramp_out,
             tr("從開始起，速度花這麼久從慢慢加快到完整的速度（0：一開始就是完整的速度）"),
             tr("到片段結尾前，速度花這麼久從完整的速度慢慢降到起始速度（0：不減速）"))
        self.predelay = self.mix("predelay", s["predelay"], 2)
        self.hold = self.mix("hold", s["hold"], 2)
        pair(tr("開頭停頓"), self.predelay, tr("結尾停頓"), self.hold, tr("一開始先停住這麼久，才開始擺動（漸入、時間漸入都從那之後算）"),
             tr("片段結尾前這麼久，LFO 就停住不動（淡出和時間淡出在那之前就結束）"))
        self.ramp_from = self.mix("ramp_from", s["ramp_from"] * 100, 0)
        self.ramp_from.setRange(0, 100)
        self.ramp_from.setSingleStep(5)
        self.ramp_from.setSuffix(" %")
        self.ramp_from.setToolTip(tr("一開始的速度是完整速度的幾 %"))
        self.form.addRow(tr("　起始速度"), self.ramp_from)
        self.pulse = self.mix("width", s["width"], 2)
        self.pulse.setRange(0.0, 1.0)
        self.pulse.setSingleStep(0.05)
        self.form.addRow(tr("脈衝寬度（方波高的部分）"), self.pulse)
        self.smooth = self.mix("smooth", s["smooth"] * 100, 0)
        self.smooth.setRange(0, 100)
        self.smooth.setSingleStep(5)
        self.smooth.setSuffix(" %")
        self.smooth.setToolTip(tr("方波：兩個邊緣變成多寬的斜坡；隨機：用一個週期的多少時間滑到新的值（0：馬上跳過去）"))
        self.form.addRow(tr("平滑", "lfo"), self.smooth)
        self.seed = QSpinBox()
        self.seed.setRange(0, 99999)
        self.seed.setValue(s.get("seed", 0))
        self.seed.valueChanged.connect(lambda *_: self.touch("seed"))
        self.form.addRow(tr("種子（隨機、雜訊）"), self.seed)
        self.rel = QCheckBox(tr("疊加在數字原本的值上（關鍵幀照常，LFO 加在它上面）"))
        self.rel.setChecked(s["rel"])
        if clip:
            self.form.addRow("", self.rel)
        self.controls = {}
        control = QWidget()
        hl = QHBoxLayout(control)
        hl.setContentsMargins(0, 0, 0, 0)
        for key, label, tip in (("amp", tr("振幅 ×"), tr("振幅乘上這個全局參數現在的值：0 就不動，1 是原本的幅度")),
                                ("rate", tr("速度 ×"), tr("速度乘上這個全局參數的值，打了關鍵幀就會漸漸加快或變慢。只能選自己有數值或關鍵幀的參數（不能是表達式、LFO、聲音、追蹤做出來的）"))):
            box = self.controls[key + "_by"] = QComboBox()
            box.addItem(tr("（不用）"), "")
            have = s[key + "_by"]
            for name in dict.fromkeys([*((controls or {}).get(key) or ()), *([have] if have else [])]):
                box.addItem(name, name)
            box.setCurrentIndex(max(0, box.findData(have)))
            box.setToolTip(tip)
            hl.addWidget(QLabel(label))
            hl.addWidget(box, 1)
        self.controlled = controls is not None and any(box.count() > 1 for box in self.controls.values())
        self.form.addRow(tr("交給全局參數"), control)
        self.bz = [self.mix("bezier", v, 3) for v in s["bezier"]]
        box = QWidget()
        hl = QHBoxLayout(box)
        hl.setContentsMargins(0, 0, 0, 0)
        for b in self.bz:
            hl.addWidget(b)
        self.presets = QComboBox()
        self.presets.addItem(tr("預設曲線…"), None)
        for name, v in mapping.BEZIER_PRESETS:
            self.presets.addItem(tr(name), v)
        for c in mapdialog.saved_curves():
            self.presets.addItem(tr("我的：") + c["name"], tuple(c["value"]))
        self.form.addRow(tr("曲線預設"), self.presets)
        self.form.addRow("cubic-bezier (x1, y1, x2, y2)", box)
        self.rows = {"bpm": beat_row, "loop": self.loop, "width": self.pulse, "smooth": self.smooth, "control": control, "seed": self.seed, "presets": self.presets, "bezier": box}
        lay.addLayout(self.form)
        self.preview = WavePreview()
        self.preview.clip, self.preview.end, self.preview.by = clip, seconds, by
        self.field = BezierField()
        self.field.setMinimumSize(220, 200)
        self.field.set_value(s["bezier"])
        self.field.setToolTip(tr("拖曳兩個圓點調整一個週期的波形（y 可以超出 0 – 1）"))
        self.cfield = CurveField(compact=True)
        self.cfield.set_value(s["curve"])
        self.cfield.setMinimumWidth(220)
        self.cfield.setToolTip(tr("一個週期的波形：拖曳點調整曲線，點一下新增點，Delete 刪除（0 – 1 的高度）"))
        pic = QHBoxLayout()
        pic.addWidget(self.preview, 2)
        pic.addWidget(self.field, 1)
        pic.addWidget(self.cfield, 1)
        lay.addLayout(pic)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: #ff7a7a;")
        lay.addWidget(self.status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.play = None
        below = QHBoxLayout()
        if transport is not None:
            self.play = QPushButton()
            self.play.setToolTip(tr("播放 / 暫停（空白鍵）"))
            self.play.setFocusPolicy(Qt.NoFocus)
            self.play.setAutoDefault(False)
            self.play.clicked.connect(lambda _c=False: transport.toggle())
            below.addWidget(self.play)
            key = QShortcut(QKeySequence(Qt.Key_Space), self)   # (the window's own Space is off under a modal dialog)
            key.activated.connect(transport.toggle)
            for w in self.findChildren(QWidget):
                if isinstance(w, (QDoubleSpinBox, QSpinBox)):
                    w.installEventFilter(self)
        below.addStretch(1)
        below.addWidget(self.buttons)
        lay.addLayout(below)
        self.live_timer = QTimer(self, interval=15, singleShot=True)       # (a drag's ticks come faster than pictures)
        self.live_timer.timeout.connect(self._show_live)
        self.finished.connect(lambda _r: self.live_timer.stop())
        self.bpm.valueChanged.connect(self._bpm_changed)
        for w in (self.rate, self.bpm, self.amp, self.offset, self.phase, self.fade, self.fade_out, self.ramp, self.ramp_out, self.hold, self.predelay, self.ramp_from, self.pulse, self.smooth, self.seed, *self.bz):
            w.valueChanged.connect(self._changed)
        for w in (self.wave, self.loop, self.unit, *self.controls.values()):
            w.currentIndexChanged.connect(self._changed)
        for w in (self.bipolar, self.rel):
            w.toggled.connect(self._changed)
        self.unit.activated.connect(self._unit_picked)
        self.presets.activated.connect(self._preset)
        self.field.changed.connect(self._dragged)
        self.cfield.changed.connect(lambda *_: self.touch("curve"))
        self.cfield.changed.connect(self._changed)
        for key, w in (("wave", self.wave), ("loop", self.loop), ("unit", self.unit), *self.controls.items()):
            w.activated.connect(lambda *_, k=key: self.touch(k))
            if key in self.mixed:
                w.setCurrentIndex(-1)
        for key, w in (("bipolar", self.bipolar), ("rel", self.rel)):
            w.clicked.connect(lambda *_, k=key, w=w: (w.setTristate(False), self.touch(k)))
            if key in self.mixed:
                w.setTristate(True)
                w.setCheckState(Qt.PartiallyChecked)
        self._changed()
        if now is not None or transport is not None:
            self.follow()
            self.follow_timer = QTimer(self, interval=33)
            self.follow_timer.timeout.connect(self.follow)
            self.follow_timer.start()
            self.finished.connect(lambda _r: self.follow_timer.stop())

    # -- the main preview ------------------------------------------------------------------------------
    def follow(self):
        """The mark on the picture goes where playback is."""
        if self.now is not None:
            self.preview.set_now(self.now())
        if self.play is not None:
            playing = bool(self.transport.playing())
            if self.play.property("playing") != playing:
                self.play.setProperty("playing", playing)
                self.play.setIcon(icons.icon("pause" if playing else "play"))

    def eventFilter(self, obj, e):
        if e.type() == QEvent.ShortcutOverride and e.key() == Qt.Key_Space and not e.modifiers():
            e.ignore()                      # (a number box would keep Space to itself: it is no digit)
            return True
        return super().eventFilter(obj, e)

    def _show_live(self):
        specs = self.specs()
        if specs != self.shown and all(lfo.check(sp) is None for sp in specs):
            self.shown = specs
            self.live(specs)

    def specs(self):
        """One spec for each given: its own values but for the fields changed here."""
        if len(self.given) == 1:
            return [self.spec()]
        new, out = self.spec(), []
        for sp, beat0 in zip(self.given, self.beat0s):
            sp = dict(sp, beat0=beat0)                   # (each clip starts somewhere else in the music)
            if self.beat_set:
                sp["beat_of"] = self.beat_of
            for k in self.touched:
                sp[k] = copy.deepcopy(new[k])
            out.append(sp)
        return out

    # -- presets ---------------------------------------------------------------------------------------
    def preset_menu(self):
        menu = Menu(self)
        for name, shape in lfo.PRESETS:
            menu.addAction(tr(name, "lfo"), lambda shape=shape: self.load(lfo.shape_of(shape)))
        mine = my_presets()
        if mine:
            menu.addSeparator()
            for p in mine:
                menu.addAction(p["name"], lambda p=p: self.load(p["lfo"]))
        menu.addSeparator()
        menu.addAction(tr("存成我的預設…"), self._keep_preset)
        if mine:
            gone = menu.addMenu(tr("刪除我的預設"))
            for i, p in enumerate(mine):
                gone.addAction(p["name"], lambda i=i: keep_presets([q for j, q in enumerate(my_presets()) if j != i]))
        return menu

    def _keep_preset(self):
        name, ok = QInputDialog.getText(self, tr("存成我的預設"), tr("預設的名字（同名的會換掉）："))
        name = name.strip()
        if ok and name:
            keep_presets([p for p in my_presets() if p["name"] != name] + [{"name": name, "lfo": lfo.shape_of(self.spec())}])

    def load(self, fields):
        """Put these fields of a spec into the dialog, as if they had been set by hand."""
        spins = {"rate": self.rate, "bpm": self.bpm, "phase": self.phase, "fade": self.fade, "fade_out": self.fade_out, "ramp": self.ramp,
                 "ramp_out": self.ramp_out, "hold": self.hold, "predelay": self.predelay, "width": self.pulse, "seed": self.seed}
        if not self.clip:
            fields = {k: v for k, v in fields.items() if k not in ("fade_out", "ramp_out", "hold")}      # (it has no end)
        for k, v in fields.items():
            self.touch(k)
            if k in ("wave", "loop", "unit"):
                box = getattr(self, k)
                box.setCurrentIndex(box.findData(v))
            elif k == "bipolar":
                self.bipolar.setTristate(False)
                self.bipolar.setChecked(bool(v))
            elif k == "bezier":
                self._dragged(v)
            elif k == "curve":
                self.cfield.set_value(v)
            elif k in ("ramp_from", "smooth"):
                getattr(self, k).put(v * 100)
            elif k in spins:
                spins[k].put(v) if isinstance(spins[k], MixSpin) else spins[k].setValue(v)
        if "unit" in fields:
            self._unit_picked(0)
        self._changed()

    # -- keeping time with a sound ---------------------------------------------------------------------
    def _unit_picked(self, _i):
        """節拍 chosen for the first time: the sound that plays there, when there is one."""
        if self.unit.currentData() == "beat" and "bpm" not in self.touched and all(b is None for b in self.beat0s) and self.beats is not None:
            found = self.beats()
            if found:
                self._take(found[0])

    def _take_menu(self):
        menu = Menu(self)
        found = self.beats() if self.beats is not None else []
        for got in found:
            a = menu.addAction(tr("{name}（{bpm} BPM）").format(name=got[0], bpm=f"{got[1]:g}"), lambda got=got: self._take(got))
            if self.follows and got[3:] == (self.beat_of,):
                a.setCheckable(True)
                a.setChecked(True)
        if not found:
            menu.addAction(tr("（沒有開 BPM 對齊的聲音片段）")).setEnabled(False)
        if self.beat_of:
            menu.addSeparator()
            menu.addAction(tr("自己輸入（不再跟著聲音）"), self._own_beat)
        if any(b is not None for b in self.beat0s):
            menu.addSeparator()
            menu.addAction(tr("不對齊拍子（從頭開始算）"), self._untake)
        menu.exec(self.take.mapToGlobal(self.take.rect().bottomLeft()))

    def _take(self, got):
        _name, bpm, self.beat0s = got[:3]
        self.touch("bpm")
        self.bpm.setValue(bpm)
        self.beat_of, self.beat_set = got[3] if self.follows and len(got) > 3 else "", True      # (after: a BPM typed lets go of it)
        self._changed()

    def _bpm_changed(self, _v):
        """Typed (or stepped): the user's own."""
        if self.beat_of:
            self.beat_of, self.beat_set = "", True

    def _own_beat(self):
        """The BPM is the user's own from now on (as it is, until it is typed)."""
        self.beat_of, self.beat_set = "", True
        self._changed()

    def _untake(self):
        self.beat0s = [None] * len(self.given)
        self.beat_of, self.beat_set = "", True
        self._changed()

    def _followed_name(self):
        """What the sound it keeps time with is called, "" for none."""
        if not self.beat_of or self.beats is None:
            return ""
        return next((got[0] for got in self.beats() if got[3:] == (self.beat_of,)), "")

    def mix(self, key, value, decimals=3):
        sp = MixSpin(value, decimals, key, self)
        if key in self.mixed:
            sp.show_mixed()
        return sp

    def touch(self, key):
        """The user changed this field: it is written to every clip now."""
        if key == "bezier":
            for b in self.bz:
                b.mixed = False
                b.lineEdit().setText(b.textFromValue(b.value()))
        self.touched.add(key)

    def _preset(self, i):
        v = self.presets.itemData(i)
        if v is not None:
            self._dragged(v)

    def _dragged(self, v):
        self.touch("bezier")
        for b, x in zip(self.bz, v):
            b.blockSignals(True)
            b.setValue(x)
            b.blockSignals(False)
        self._changed()

    def spec(self):
        s = self._read()
        for k in self.mixed - self.touched:
            s[k] = self.base[k]
        return s

    def _read(self):
        return {"wave": self.wave.currentData(), "unit": self.unit.currentData(), "rate": self.rate.value(),
                "bpm": self.bpm.value(), "beat0": self.beat0s[0], "beat_of": self.beat_of,
                "amp": self.amp.value(), "offset": self.offset.value(), "phase": self.phase.value(),
                "fade": self.fade.value(), "fade_out": self.fade_out.value(), "ramp": self.ramp.value(), "ramp_out": self.ramp_out.value(), "hold": self.hold.value(), "predelay": self.predelay.value(), "ramp_from": self.ramp_from.value() / 100, "loop": self.loop.currentData(), "width": self.pulse.value(),
                "bezier": [b.value() for b in self.bz], "curve": [list(k) for k in self.cfield.keys],
                "bipolar": self.bipolar.isChecked(), "rel": self.rel.isChecked(), "seed": self.seed.value(),
                "smooth": self.smooth.value() / 100, **{k: w.currentData() or "" for k, w in self.controls.items()}}

    def _changed(self, *_a):
        s = self.spec()
        w = s["wave"]
        self.ramp_from.setEnabled(s["ramp"] > 0 or s["ramp_out"] > 0)
        self.lengths.setVisible(s["unit"] == "beat")
        self.on_beat.setText(tr("✓ 對齊拍子") if any(b is not None for b in self.beat0s) else "")
        name = self._followed_name()
        self.take.setText(tr("跟著「{name}」").format(name=name if len(name) < 16 else name[:15] + "…") if name else
                          tr("跟著聲音片段…") if self.follows else tr("從聲音片段…"))
        show = {"bpm": s["unit"] == "beat", "loop": w in lfo.MIRRORABLE, "width": w == "square", "seed": w in ("random", "noise"), "smooth": w in ("square", "random"),
                "control": self.controlled,
                "presets": w == "bezier", "bezier": w == "bezier"}
        for key, on in show.items():
            self.rows[key].setVisible(on)
            label = self.form.labelForField(self.rows[key])
            if label is not None:
                label.setVisible(on)
        self.field.setVisible(w == "bezier")
        self.cfield.setVisible(w == "curve")
        self.field.set_value(s["bezier"])
        why = lfo.check(s)
        self.preview.set_spec(s)
        self.status.setText("✗ " + why if why else "")
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(why is None)
        if self.live is not None and why is None:
            self.live_timer.start()
        self.layout().activate()
        self.resize(self.size().expandedTo(self.sizeHint()))


def ask_lfo_each(parent, title, specs, note="", clip=False, **around):
    """One LFO spec per given spec (the LFOs of several clips), or None when cancelled: each keeps its own values
    except the fields the user changed in the dialog. around: LfoDialog's live, seconds, now, transport, beats, controls, by."""
    d = LfoDialog(parent, title, specs[0], note, clip, specs, **around)
    d.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
    return closedwindows.answer(d, lambda d: d.specs())


def ask_lfo(parent, title, s=None, note="", clip=False, **around):
    """The LFO spec chosen, or None when cancelled."""
    out = ask_lfo_each(parent, title, [s or lfo.make()], note, clip, **around)
    return out[0] if out else None
