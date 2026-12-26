"""AI 去背…: cuts the subject out of the selected picture or video clip (matting.py) and hands it back as a 路徑 mask - pen paths, no
bitmap is kept. The frame at the playhead is cut first and shown with the result; it is then adjusted here:

- a left click on a thing says "keep this" (what was missed is added), a right click (or Alt + click) says "take this away"
  (MobileSAM finds the thing under the click); 復原 / 重做 step through the clicks,
- 精細度, 門檻, 擴張／收縮, 去除小區塊 and 羽化 change how the outline is drawn (it is traced again at once),
- for a video, 整個片段 cuts a frame every so often and follows the outline from frame to frame: path keyframes.

What it makes comes back as cutReady({"mode": "frame", "paths", "t_us", "feather"}) or ({"mode": "video", "frames": [(clip time, paths)],
"feather"}); the main window puts it in the clip's mask and opens the path for editing with the pen. The models are downloaded by the
download manager (downloads.py) when first needed: with a progress bar here, and 在背景下載 to close the window meanwhile."""
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (QCheckBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSlider, QSpinBox,
                               QVBoxLayout, QWidget)

from .. import masks, matting, theme
from ..i18n import N_, tr
from . import closedwindows, downloads, touch, wheel
from .inspector import ComboBox

VIEWS = (("dim", N_("遮住背景")), ("checker", N_("棋盤格")), ("outline", N_("只看輪廓")))
TOOLS = (("click", N_("點選"), N_("點一下：AI 找出點到的整個東西。左鍵留下，右鍵（或 Alt + 左鍵）去掉")),
         ("mark", N_("標記"), N_("畫一條線圈出要留（左鍵）或要去掉（右鍵）的地方：AI 會找出線經過的整個東西，線蓋到的地方一定算")),
         ("brush", N_("筆刷"), N_("直接畫上去修邊：左鍵畫的地方留下，右鍵（或 Alt + 左鍵）畫的地方去掉。按住中鍵或空白鍵拖曳可平移")))
TOO_BIG = 0.6                    # a click whose thing is more than this of the picture is the background: not taken


_late = []                                       # threads that had not ended when their dialog was done: Qt must not lose one that runs


class Task(QThread):
    """fn(task) in a thread: done(its result), or failed(message; "" when it was stopped)."""
    done = Signal(object)
    failed = Signal(str)
    step = Signal(str, int, int)                 # what it is doing, how far (done, total)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.stop = False

    def run(self):
        try:
            self.done.emit(self.fn(self))
        except matting.Cancelled:
            self.failed.emit("")
        except Exception as exc:                 # (whatever went wrong is said in the dialog)
            self.failed.emit(str(exc) or type(exc).__name__)


class CutView(QWidget):
    """The frame with what is cut out of it: the rest dimmed, or on a chessboard, or only the outline drawn. A click says keep
    (left button) or take away (right button, or Alt + left) at that place of the picture (clicked(x, y, keep), picture pixels).
    The tool 標記 / 筆刷 draws with the same buttons: a stroke (stroked(points, radius, keep), picture pixels) instead of a click.
    The wheel zooms (at the pointer), a drag pans (with a stroke tool: the middle button, or Space + drag), Ctrl + 0 fits the picture again.
    With fingers: a tap keeps, a held one lifted takes away, two of them zoom and pan; `take` turns the left button (a tap, a stroke) into
    take away, as a finger has no right button to paint with."""
    clicked = Signal(float, float, bool)
    stroked = Signal(list, float, bool)
    ZOOM_MAX = 40.0
    DRAG_PX = 4                                      # (a press that moves this far is a pan, not a click)

    def __init__(self):
        super().__init__()
        self.image, self.path, self.mode, self.note = None, QPainterPath(), "dim", ""
        self.zoom, self.pan = 1.0, QPointF(0, 0)     # (zoom: times the fitted size; pan: screen pixels from the centred place)
        self.press = None                            # (the button, where it went down, the pan then, dragging yet, Alt, panning)
        self.tool, self.radius = "click", 12.0       # (radius: of the stroke tools, picture pixels)
        self.stroke = None                           # (the stroke being drawn: [points in picture pixels, keep])
        self.hair, self.hover, self.space = None, None, False
        self.take = False
        touch.enable(self)
        self.setMouseTracking(True)
        self.setMinimumSize(520, 320)
        self.setCursor(Qt.CrossCursor)
        fit = QShortcut(QKeySequence("Ctrl+0"), self)
        fit.setContext(Qt.WidgetWithChildrenShortcut)
        fit.activated.connect(self.fit)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolTip(tr("左鍵：這個東西要留下來；右鍵（或 Alt + 左鍵）：這個東西要去掉"))

    def clear(self):
        """The picture and what is drawn over it are let go of."""
        self.image = self.hair = None
        self.path = QPainterPath()
        self.update()

    def set_image(self, rgb):
        h, w = rgb.shape[:2]
        new = self.image is None or (self.image.width(), self.image.height()) != (w, h)
        self.image = QImage(np.ascontiguousarray(rgb).data, w, h, 3 * w, QImage.Format_RGB888).copy()
        if new:
            self.fit()
        self.update()

    def fit(self):
        self.zoom, self.pan = 1.0, QPointF(0, 0)
        self.update()

    def set_tool(self, tool, radius):
        self.tool, self.radius = tool, float(radius)
        self.setCursor(Qt.CrossCursor if tool == "click" else Qt.BlankCursor)
        self.update()

    def set_hair(self, hair):
        """The 髮絲 (uint8 h x w, as long as the picture) drawn over the cut, or None."""
        if hair is None or self.image is None:
            self.hair = None
        else:
            rgb = np.ndarray((self.image.height(), self.image.width(), 3), np.uint8,
                             buffer=self.image.constBits(), strides=(self.image.bytesPerLine(), 3, 1))
            a = hair.astype(np.uint16)
            out = np.empty((hair.shape[0], hair.shape[1], 4), np.uint8)            # (premultiplied ARGB32: B G R A in memory)
            for i in range(3):
                out[..., i] = (rgb[..., 2 - i].astype(np.uint16) * a // 255).astype(np.uint8)
            out[..., 3] = hair
            self.hair = QImage(out.data, out.shape[1], out.shape[0], 4 * out.shape[1], QImage.Format_ARGB32_Premultiplied).copy()
        self.update()

    def set_paths(self, paths):
        self.path = masks.qpath(paths, self.image.width(), self.image.height()) if self.image is not None and paths else QPainterPath()
        self.update()

    def set_mode(self, mode):
        self.mode = mode
        self.update()

    def set_note(self, text):
        self.note = text
        self.update()

    def where(self):
        """(scale, x, y) of the picture inside the widget."""
        s = min((self.width() - 16) / self.image.width(), (self.height() - 16) / self.image.height()) * self.zoom
        return (s, (self.width() - self.image.width() * s) / 2 + self.pan.x(),
                (self.height() - self.image.height() * s) / 2 + self.pan.y())

    def zoom_to(self, zoom, at):
        """Zoom to `zoom` (times the fitted size) keeping the picture point under `at` (widget pixels) where it is."""
        zoom = max(1.0, min(self.ZOOM_MAX, zoom))
        if zoom == self.zoom:
            return
        s, ox, oy = self.where()
        x, y = (at.x() - ox) / s, (at.y() - oy) / s
        self.zoom = zoom
        s2, ox2, oy2 = self.where()
        self.pan += QPointF(at.x() - (ox2 + x * s2), at.y() - (oy2 + y * s2))
        self.limit_pan()
        self.update()

    def limit_pan(self):
        """Keep some of the picture on the screen: it can not be pushed out of the widget."""
        if self.zoom <= 1.0:
            self.pan = QPointF(0, 0)
            return
        s = self.where()[0]
        w, h = self.image.width() * s, self.image.height() * s
        mx, my = max(0.0, (w - self.width()) / 2 + 40), max(0.0, (h - self.height()) / 2 + 40)
        self.pan = QPointF(min(max(self.pan.x(), -mx), mx), min(max(self.pan.y(), -my), my))

    def wheelEvent(self, e):
        if self.image is None:
            return
        if touch.scale() > 1 and wheel.touchpad(e):                    # (two fingers on the screen move the picture)
            self.pan += QPointF(e.pixelDelta())
            self.limit_pan()
            self.update()
            e.accept()
            return
        d = e.angleDelta().y() or e.angleDelta().x()
        if d:
            self.zoom_to(self.zoom * 1.25 ** (d / 120), e.position())
        e.accept()

    def event(self, e):
        k = wheel.pinch(e)
        if k is not None:
            if self.image is not None:
                self.zoom_to(self.zoom * k, e.position())
            return True
        return super().event(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), theme.q("pv_surround"))
        if self.image is None:
            p.setPen(theme.q("text_muted"))
            p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, self.note)
            return
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        s, ox, oy = self.where()
        p.save()
        p.translate(ox, oy)
        p.scale(s, s)
        w, h = self.image.width(), self.image.height()
        if self.mode == "checker":
            size = 16 / s
            for y in range(int(h / size) + 1):
                for x in range(int(w / size) + 1):
                    p.fillRect(QRectF(x * size, y * size, size, size).intersected(QRectF(0, 0, w, h)),
                               QColor("#555555") if (x + y) % 2 else QColor("#3a3a3a"))
            p.save()
            p.setClipPath(self.path)
            p.drawImage(0, 0, self.image)
            p.restore()
            if self.hair is not None:
                p.drawImage(QRectF(0, 0, w, h), self.hair)
        else:
            p.drawImage(0, 0, self.image)
            if self.mode == "dim":
                whole = QPainterPath()
                whole.addRect(0, 0, w, h)
                p.fillPath(whole.subtracted(self.path), QColor(0, 0, 0, 165))
                if self.hair is not None:
                    p.drawImage(QRectF(0, 0, w, h), self.hair)
        pen = QPen(theme.q("accent"), 1.5)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(self.path)
        if self.stroke:
            pts, keep = self.stroke
            col = QColor(60, 200, 90, 150) if keep else QColor(230, 60, 60, 150)
            brush_pen = QPen(col, self.radius * 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            p.setPen(brush_pen)
            p.drawPolyline([QPointF(x, y) for x, y in pts] if len(pts) > 1 else [QPointF(*pts[0]), QPointF(pts[0][0] + 0.01, pts[0][1])])
        p.restore()
        if self.hover is not None and self.tool != "click":
            ring = QPen(QColor("white"), 1)
            p.setPen(ring)
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(self.hover, self.radius * s, self.radius * s)
        if self.note:
            p.setPen(QColor("white"))
            p.fillRect(QRectF(8, self.height() - 30, self.fontMetrics().horizontalAdvance(self.note) + 16, 24), QColor(0, 0, 0, 170))
            p.drawText(16, self.height() - 13, self.note)

    def picture_point(self, pos):
        s, ox, oy = self.where()
        return (pos.x() - ox) / s, (pos.y() - oy) / s

    def inside(self, x, y):
        return 0 <= x < self.image.width() and 0 <= y < self.image.height()

    def mousePressEvent(self, e):
        if self.image is None or e.button() not in (Qt.LeftButton, Qt.RightButton, Qt.MiddleButton):
            return
        self.setFocus()
        alt = bool(e.modifiers() & Qt.AltModifier)
        pans = self.tool == "click" or e.button() == Qt.MiddleButton or self.space
        self.press = [e.button(), e.position(), QPointF(self.pan), False, alt, pans]
        if not pans:
            x, y = self.picture_point(e.position())
            self.stroke = [[(x, y)], e.button() == Qt.LeftButton and not alt and not self.take]
            self.update()

    def mouseMoveEvent(self, e):
        self.hover = e.position()
        if self.press is None:
            if self.tool != "click":
                self.update()
            return
        if not self.press[5]:
            self.stroke[0].append(self.picture_point(e.position()))
            self.update()
            return
        d = e.position() - self.press[1]
        if not self.press[3] and abs(d.x()) + abs(d.y()) >= self.DRAG_PX:
            self.press[3] = True
            self.setCursor(Qt.ClosedHandCursor)
        if self.press[3]:
            self.pan = self.press[2] + d
            self.limit_pan()
            self.update()

    def leaveEvent(self, _e):
        self.hover = None
        self.update()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self.space = True
            return
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self.space = False
            return
        super().keyReleaseEvent(e)

    def mouseReleaseEvent(self, e):
        press, self.press = self.press, None
        if press is None or e.button() != press[0]:
            return
        self.setCursor(Qt.CrossCursor if self.tool == "click" else Qt.BlankCursor)
        if not press[5]:
            pts, keep = self.stroke
            self.stroke = None
            self.update()
            if not touch.taken_back() and any(self.inside(x, y) for x, y in pts):
                self.stroked.emit(pts, self.radius, keep)
            return
        if press[3] or press[0] == Qt.MiddleButton or touch.taken_back():
            return
        x, y = self.picture_point(press[1])
        if self.inside(x, y):
            self.clicked.emit(x, y, press[0] == Qt.LeftButton and not press[4] and not self.take)


class MattingDialog(QDialog):
    cutReady = Signal(dict)
    note = Signal(str)                               # (behind: what it is doing, for the status bar)

    def __init__(self, clip, t_us, fps, parent=None):
        """clip: the picture or video clip; t_us: the playhead's time in it (clip time); fps: the project's."""
        super().__init__(parent)
        self.clip, self.t, self.fps = clip, int(t_us), float(fps)
        self.video = clip["type"] == "video"
        self.rgb = self.base = self.embed = None
        self.edits, self.undone = [], []             # clicks: [(keep, soft picture of the thing)]
        self.paths, self.loops, self.trace_wh = [], [], (1, 1)
        self.hair, self.hair_key, self.hair_task = None, None, None      # (髮絲 of what is shown; what it was made from; the thread making it)
        self.hair_tasks = []                                              # (every thread still going: Qt must not lose one that runs)
        self.task, self.token, self.working, self.cutting = None, 0, False, False
        self.waiting, self.own, self.then, self.behind = [], [], None, False
        self.setWindowTitle(tr("AI 去背"))
        self.setModal(True)
        self.resize(1040, 660)
        root = QHBoxLayout(self)
        self.view = CutView()
        self.view.clicked.connect(self.on_click)
        self.view.stroked.connect(self.on_stroke)
        root.addWidget(self.view, 1)
        side = QVBoxLayout()
        root.addLayout(side)
        form = self.form = QFormLayout()
        side.addLayout(form)
        self.show_as = ComboBox()
        for key, name in VIEWS:
            self.show_as.addItem(tr(name), key)
        self.show_as.currentIndexChanged.connect(lambda _i: self.view.set_mode(self.show_as.currentData()))
        form.addRow(tr("顯示"), self.show_as)
        self.tool = ComboBox()
        for key, name, tip in TOOLS:
            self.tool.addItem(tr(name), key)
            self.tool.setItemData(self.tool.count() - 1, tr(tip), Qt.ToolTipRole)
        self.tool.currentIndexChanged.connect(self.tool_changed)
        form.addRow(tr("工具"), self.tool)
        self.take = QPushButton(tr("點到、畫到的要去掉"))
        self.take.setCheckable(True)
        self.take.setToolTip(tr("按下時：點到、畫到的東西是要去掉的；沒按下：要留下的"))
        self.take.toggled.connect(lambda on: setattr(self.view, "take", on))
        form.addRow("", self.take)
        form.setRowVisible(self.take, sys.platform == "android")         # (a mouse has its right button)
        self.brush = self.slider(form, tr("筆刷大小"), 2, 200, 30, tr("標記、筆刷的粗細（以一張 1000 像素寬的圖計）"), live=False)
        self.brush.valueChanged.connect(self.tool_changed)
        self.precision = self.slider(form, tr("精細度"), 0, 100, 60, tr("越高，路徑的點越多、越貼著邊；越低越平滑簡單"))
        self.threshold = self.slider(form, tr("門檻"), 10, 90, 50, tr("AI 覺得「這裡是主體」到幾成才算：高一點邊會縮進去，低一點會胖一點"))
        self.grow = QSpinBox()
        self.grow.setRange(-60, 60)
        self.grow.setSuffix(" px")
        self.grow.setToolTip(tr("把輪廓往外擴張（正數）或往內收縮（負數），以一張 1000 像素寬的圖計"))
        self.grow.valueChanged.connect(self.later)
        form.addRow(tr("擴張／收縮"), self.grow)
        self.clean = self.slider(form, tr("去除小區塊"), 0, 100, 20, tr("比這個小的獨立小塊和小洞會被丟掉"))
        self.store = ComboBox()
        self.store.addItem(tr("向量圖（體積小）"), "vector")
        self.store.addItem(tr("點陣圖（體積大）"), "bitmap")
        self.store.setToolTip(tr("向量圖：只存路徑，體積很小，適合邊界單純的東西。點陣圖：路徑之外另存一張灰階圖，留住邊緣半透明的毛髮，體積比較大"))
        self.store.currentIndexChanged.connect(self.hair_toggled)
        form.addRow(tr("儲存方式"), self.store)
        self.feather = QDoubleSpinBox()
        self.feather.setRange(0, 30)
        self.feather.setDecimals(1)
        self.feather.setSingleStep(0.5)
        self.feather.setSuffix(" %")
        self.feather.setToolTip(tr("遮罩邊緣的羽化（套用到遮罩上，之後可以在遮罩分頁再改）"))
        form.addRow(tr("羽化"), self.feather)
        self.scope = ComboBox()
        self.interval = QDoubleSpinBox()
        self.smoothing = None
        if self.video:
            self.scope.addItem(tr("只做這一格"), "frame")
            self.scope.addItem(tr("整個片段"), "clip")
            self.scope.setToolTip(tr("整個片段：每隔一段時間去背一格，把輪廓一格一格追下去，存成路徑的關鍵幀；中間靠補間"))
            self.scope.currentIndexChanged.connect(self.scope_changed)
            form.addRow(tr("範圍"), self.scope)
            self.interval.setRange(0.04, 5.0)
            self.interval.setDecimals(2)
            self.interval.setSingleStep(0.05)
            self.interval.setValue(0.1)
            self.interval.setSuffix(tr(" 秒"))
            self.interval.setToolTip(tr("每隔多久去背一格：越短越準、越慢（一格大約要幾秒）"))
            form.addRow(tr("取樣間隔"), self.interval)
            self.smoothing = self.slider(form, tr("跨格平滑"), 0, 100, 60, tr("把一格一格之間的抖動抹平"), live=False)
            self.scope_changed()
        row = QHBoxLayout()
        self.undo = QPushButton(tr("復原上一步"))
        self.undo.clicked.connect(self.undo_click)
        self.redo = QPushButton(tr("重做"))
        self.redo.clicked.connect(self.redo_click)
        row.addWidget(self.undo)
        row.addWidget(self.redo)
        side.addLayout(row)
        self.count = QLabel()
        self.count.setStyleSheet("color: #9a9aa0;")
        side.addWidget(self.count)
        side.addStretch(1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setMinimumWidth(300)
        side.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.hide()
        side.addWidget(self.bar)
        buttons = QHBoxLayout()
        self.background = QPushButton(tr("在背景下載"))
        self.background.setToolTip(tr("關掉這個視窗，下載好之後狀態列會告訴你；進度在「設定 ▸ 下載」"))
        self.background.clicked.connect(self.to_background)
        self.background.hide()
        buttons.addWidget(self.background)
        buttons.addStretch(1)
        self.cancel = QPushButton(tr("取消"))
        self.cancel.clicked.connect(self.reject)
        self.go = QPushButton(tr("套用"))
        self.go.setDefault(True)
        self.go.clicked.connect(self.apply)
        buttons.addWidget(self.cancel)
        buttons.addWidget(self.go)
        side.addLayout(buttons)
        self.hair_timer = QTimer(self, singleShot=True, interval=350)
        self.hair_timer.timeout.connect(self.start_hair)
        self.retimer = QTimer(self, singleShot=True, interval=90)       # (a slider is dragged: traced again when it rests)
        self.retimer.timeout.connect(self.retrace)
        self.tool_changed()
        self.enable()
        QTimer.singleShot(0, self.begin)

    def slider(self, form, label, lo, hi, value, tip, live=True):
        box = QWidget()
        line = QHBoxLayout(box)
        line.setContentsMargins(0, 0, 0, 0)
        s = QSlider(Qt.Horizontal)
        s.setRange(lo, hi)
        s.setValue(value)
        num = QLabel(str(value))
        num.setMinimumWidth(28)
        s.valueChanged.connect(lambda v: num.setText(str(v)))
        if live:
            s.valueChanged.connect(self.later)
        line.addWidget(s, 1)
        line.addWidget(num)
        box.setToolTip(tip)
        form.addRow(label, box)
        s.row = box
        return s

    def options(self):
        return matting.Options(self.precision.value(), self.threshold.value() / 100.0, self.grow.value(), self.clean.value())

    # ----- what is going on: busy, and what it says

    def say(self, text):
        self.status.setText(text)
        if self.behind and text:
            self.note.emit(text)

    def running(self):
        return self.working

    def enable(self):
        busy = self.running() or bool(self.waiting)
        ready = self.rgb is not None
        self.go.setEnabled(ready and not busy and bool(self.paths))
        self.undo.setEnabled(bool(self.edits) and not busy)
        self.redo.setEnabled(bool(self.undone) and not busy)
        if not busy:
            self.bar.hide()

    def scope_changed(self):
        whole = self.scope.currentData() == "clip"
        self.form.setRowVisible(self.interval, whole)
        self.form.setRowVisible(self.smoothing.row, whole)
        self.form.setRowVisible(self.store, not whole)
        self.make_hair()

    def run_task(self, fn, done):
        """fn(task) in a thread, then done(result) here (unless the dialog has moved on since)."""
        self.token += 1
        token = self.token
        task = self.task = Task(fn)
        self.working = True

        def finish(result):
            if token == self.token:
                self.working = self.cutting = False
                self.enable()
                done(result)

        def fail(msg):
            if token == self.token:
                self.working = self.cutting = False
                self.failed(msg)
        task.done.connect(finish)
        task.failed.connect(fail)
        task.step.connect(self.progress)
        task.start()
        self.enable()

    def progress(self, text, done, total):
        self.say(text)
        self.bar.setVisible(total > 0)
        self.bar.setRange(0, max(total, 1))
        self.bar.setValue(done)

    def failed(self, msg):
        self.cancel.setText(tr("取消"))
        self.enable()
        self.say(msg or tr("已取消"))

    # ----- the models: fetched when first needed

    def ensure(self, keys, then, background=False):
        """Run then() once the models `keys` are downloaded (downloading them first, with a bar here)."""
        missing = [k for k in keys if not matting.has_model(k)]
        if not missing:
            then()
            return
        m = downloads.manager()
        self.waiting, self.then = [downloads.matting_key(k) for k in missing], then
        self.own = [k for k in self.waiting if not m.running(k)]
        m.changed.connect(self.download_progress)
        m.finished.connect(self.download_ended)
        for key in self.waiting:
            m.start(key)
        self.background.setVisible(background)
        self.enable()
        self.download_progress()

    def download_progress(self, *_):
        m = downloads.manager()
        jobs = [m.job(k) for k in self.waiting if m.job(k)]
        if jobs:
            done, total = sum(j.done for j in jobs), sum(j.total for j in jobs)
            self.progress(tr("下載模型… {p}%").format(p=100 * done // max(total, 1)), done, total)

    def stop_watching(self):
        m = downloads.manager()
        for sig, slot in ((m.changed, self.download_progress), (m.finished, self.download_ended)):
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self.background.hide()

    def download_ended(self, key, state):
        if key not in self.waiting:
            return
        m = downloads.manager()
        if state == downloads.DONE:
            self.waiting.remove(key)
            if self.waiting:
                return
            self.stop_watching()
            if self.behind:
                self.note.emit(tr("AI 去背的模型下載好了，再按一次「AI 去背」就能用"))
                self.deleteLater()
                return
            self.enable()
            self.then()
            return
        for k in self.own:
            m.cancel(k)
        self.waiting = []
        self.stop_watching()
        self.enable()
        error = m.job(key).error if state == downloads.FAILED and m.job(key) else ""
        if self.behind:
            self.note.emit(tr("AI 去背的模型下載失敗：{e}").format(e=error) if error else "")
            self.deleteLater()
        else:
            self.say(error or tr("已取消"))

    def to_background(self):
        """在背景下載: the dialog is hidden (its exec() returns) and the download goes on; the status bar says when it is done."""
        self.behind = True
        closedwindows.keep(self)
        self.background.hide()
        self.hide()

    # ----- cutting the frame

    def begin(self):
        if not matting.available():
            self.say(tr("需要 onnxruntime（這個系統沒有）"))
            return
        self.ensure(matting.CUT, self.load, background=True)

    def load(self):
        self.say(tr("去背中…（第一次要載入模型，大約要幾秒）"))
        self.bar.setRange(0, 0)
        self.bar.show()

        def work(_task):
            rgb = matting.clip_frame(self.clip, self.t)
            return rgb, matting.engine().segment(rgb)
        self.run_task(work, self.loaded)

    def loaded(self, result):
        self.rgb, self.base = result
        self.view.set_image(self.rgb)
        self.tool_changed()
        self.retrace()
        if sys.platform == "android":
            self.say(tr("點一下東西：留下；長按再放開：去掉。調整好按「套用」。"))
        else:
            self.say(tr("左鍵點一個東西：留下；右鍵：去掉。調整好按「套用」。"))

    def later(self, *_):
        if self.base is not None:
            self.retimer.start()

    def current(self):
        """The soft picture with the clicks put in: a thing to keep is added, a thing to take away is cut off."""
        p = self.base
        for keep, region in self.edits:
            if region.dtype == np.uint8:                  # (a stroke: kept small)
                region = region.astype(np.float32) / 255.0
            p = np.maximum(p, region) if keep else np.minimum(p, 1.0 - region)
        return p

    def retrace(self):
        if self.base is None:
            return
        opts = self.options()
        self.loops, self.trace_wh = matting.loops_of(self.current(), opts)
        self.paths = matting.paths_of(self.loops, self.trace_wh, opts)
        self.view.set_paths(self.paths)
        self.make_hair()
        self.count.setText(tr("{n} 條路徑，{k} 個點").format(n=len(self.paths), k=sum(len(s["nodes"]) for s in self.paths)))
        self.enable()

    # ----- clicks

    def on_click(self, x, y, keep):
        if self.rgb is None or self.running() or self.waiting:
            return
        self.ensure(matting.CLICK, lambda: self.refine(x, y, keep))

    def refine(self, x, y, keep):
        self.say(tr("找出點到的東西…"))

        def work(_task):
            if self.embed is None:                    # (the picture is read once; every click after it costs a fraction of a second)
                self.embed = matting.engine().embed(self.rgb)
            return matting.engine().refine(self.embed, [(x, y)], [1])
        self.run_task(work, lambda region: self.refined(region, keep))

    def refined(self, region, keep):
        if float((region > 0.5).mean()) > TOO_BIG:
            self.say(tr("點到的範圍太大（像是整個背景），沒有改；換個點，或是點在東西的中間"))
            return
        self.edits.append((keep, region))
        self.undone.clear()
        self.retrace()
        self.say(tr("留下了這個東西") if keep else tr("去掉了這個東西"))

    def undo_click(self):
        if self.edits:
            self.undone.append(self.edits.pop())
            self.retrace()

    def redo_click(self):
        if self.undone:
            self.edits.append(self.undone.pop())
            self.retrace()

    # ----- strokes: 標記 (the thing the line goes through is found) and 筆刷 (what is painted is it)

    def tool_changed(self, *_):
        tool = self.tool.currentData()
        self.form.setRowVisible(self.brush.row, tool != "click")
        self.view.set_tool(tool, self.brush_radius())

    def brush_radius(self):
        if self.rgb is None:
            return float(self.brush.value())
        return self.brush.value() * max(self.rgb.shape[:2]) / 1000.0

    def stroke_region(self, pts, radius):
        """What a stroke covers: uint8 h x w (255 inside the round brush's track, soft at the edge)."""
        h, w = self.base.shape
        im = QImage(w, h, QImage.Format_Grayscale8)
        im.fill(0)
        p = QPainter(im)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(255, 255, 255), radius * 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if len(pts) == 1:
            pts = [pts[0], (pts[0][0] + 0.01, pts[0][1])]
        p.drawPolyline([QPointF(x, y) for x, y in pts])
        p.end()
        return np.ndarray((h, w), np.uint8, buffer=im.constBits(), strides=(im.bytesPerLine(), 1)).copy()

    @staticmethod
    def along(pts, n=6):
        """At most n points spread along the line (by its length): what the AI is told is on the thing."""
        if len(pts) <= n:
            return list(pts)
        a = np.asarray(pts, np.float64)
        d = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(a, axis=0), axis=1))])
        if d[-1] <= 0:
            return [tuple(a[0])]
        at = np.linspace(0, d[-1], n)
        return [(float(np.interp(v, d, a[:, 0])), float(np.interp(v, d, a[:, 1]))) for v in at]

    def on_stroke(self, pts, radius, keep):
        if self.rgb is None or self.running() or self.waiting:
            return
        stroke = self.stroke_region(pts, radius)
        if self.tool.currentData() == "brush":
            self.edits.append((keep, stroke))
            self.undone.clear()
            self.retrace()
            return
        marks = self.along(pts)
        self.ensure(matting.CLICK, lambda: self.mark(marks, stroke, keep))

    def mark(self, marks, stroke, keep):
        self.say(tr("找出線經過的東西…"))

        def work(_task):
            if self.embed is None:
                self.embed = matting.engine().embed(self.rgb)
            return matting.engine().refine(self.embed, marks, [1] * len(marks))
        self.run_task(work, lambda region: self.marked(region, stroke, keep))

    def marked(self, region, stroke, keep):
        if float((region > 0.5).mean()) > TOO_BIG:
            self.say(tr("線圈到的範圍太大（像是整個背景），只留線蓋到的地方"))
            region = np.zeros_like(region)
        self.edits.append((keep, np.maximum(region, stroke.astype(np.float32) / 255.0)))
        self.undone.clear()
        self.retrace()
        self.say(tr("留下了標記的地方") if keep else tr("去掉了標記的地方"))

    # ----- 髮絲: worked out in a thread once what is cut rests, shown over the cut

    def hair_wanted(self):
        return self.store.currentData() == "bitmap" and not (self.video and self.scope.currentData() == "clip")

    def hair_toggled(self, *_):
        self.make_hair()

    def make_hair(self):
        """The 髮絲 is looked at again once what is cut has rested for a moment."""
        if not self.hair_wanted() or self.base is None:
            self.hair, self.hair_key = None, None
            self.view.set_hair(None)
            return
        self.hair_timer.start()

    def start_hair(self):
        if not self.hair_wanted() or self.base is None:
            return
        key = (len(self.edits), id(self.edits[-1][1]) if self.edits else 0, self.threshold.value())
        if key == self.hair_key:
            return
        self.hair_key = key
        soft, rgb, thr = self.current(), self.rgb, self.threshold.value() / 100.0
        task = self.hair_task = Task(lambda _t: matting.hair_matte(rgb, soft, thr, matting.BITMAP_REACH))

        def got(hair):
            if task is self.hair_task and key == self.hair_key:
                self.hair = hair
                self.view.set_hair(hair)
        task.done.connect(got)
        self.hair_tasks = [t for t in self.hair_tasks if t.isRunning()] + [task]
        task.start()

    def hair_now(self):
        """The 髮絲 for the cut as it is (made now when it is not there yet)."""
        if not self.hair_wanted():
            return None
        if self.hair is None or self.hair_key != (len(self.edits), id(self.edits[-1][1]) if self.edits else 0, self.threshold.value()):
            self.hair_task = None
            self.hair = matting.hair_matte(self.rgb, self.current(), self.threshold.value() / 100.0, matting.BITMAP_REACH)
        return matting.hair_png(self.hair) if self.hair is not None else None

    # ----- done

    def feather_value(self):
        return self.feather.value() / 100.0

    def apply(self):
        if self.rgb is None or not self.paths:
            self.say(tr("沒有找到主體：調低門檻，或是點一下想留下的東西"))
            return
        if self.video and self.scope.currentData() == "clip":
            self.cut_clip()
            return
        self.cutReady.emit({"mode": "frame", "paths": self.paths, "t_us": self.t, "feather": self.feather_value(),
                            "hair": self.hair_now()})
        self.accept()

    def sample_times(self):
        """Clip times (us) of the frames to cut: every interval, the last frame, and the one on the screen now."""
        frame = round(1_000_000 / self.fps)
        last = max(0, self.clip["duration_us"] - frame)
        step = max(frame, round(self.interval.value() * 1_000_000))
        times = []
        for t in sorted({*range(0, last + 1, step), last}):
            if abs(t - self.t) >= frame // 2 + 1:        # (the playhead's own frame is cut with the clicks in: it takes the place of a near one)
                times.append(t)
        return sorted(times + [self.t])

    def cut_clip(self):
        times, opts, shown = self.sample_times(), self.options(), self.current()
        smoothing = self.smoothing.value() / 100.0

        def work(task):
            tracker = None
            pool = ThreadPoolExecutor(1)                 # (the next frame is read while this one is cut: ffmpeg's seek + decode hide behind the network)
            read = lambda t: None if t == self.t else matting.clip_frame(self.clip, t)
            try:
                ahead = pool.submit(read, times[0])
                for i, t in enumerate(times):
                    if task.stop:
                        raise matting.Cancelled()
                    task.step.emit(tr("整個片段去背 {i} / {n}…").format(i=i + 1, n=len(times)), i, len(times))
                    rgb = ahead.result()
                    if i + 1 < len(times):
                        ahead = pool.submit(read, times[i + 1])
                    prob = shown if rgb is None else matting.engine().segment(rgb)
                    loops, size = matting.loops_of(prob, opts)
                    tracker = tracker or matting.Tracker(size, opts)
                    tracker.add(loops)
            finally:
                pool.shutdown(wait=True, cancel_futures=True)
            return [(t, paths or matting.hide_path()) for t, paths in zip(times, tracker.paths(smoothing))]
        self.run_task(work, self.clip_cut)
        self.cutting = True
        self.cancel.setText(tr("停止"))

    def clip_cut(self, frames):
        self.cutReady.emit({"mode": "video", "frames": frames, "feather": self.feather_value()})
        if self.behind:
            self.deleteLater()
        else:
            self.accept()

    def done(self, code):
        self.token += 1                                  # (what a thread says after this is not heard)
        self.hair_timer.stop()
        self.hair_task = None
        for t in self.hair_tasks:
            t.wait(15000)
        if self.task and self.task.isRunning():
            self.task.stop = True
            self.task.wait(15000)
        if self.waiting:
            m = downloads.manager()
            for k in self.own:
                m.cancel(k)
            self.waiting = []
            self.stop_watching()
        matting.release()                                # (the networks hold about 2 GB)
        late = [t for t in [*self.hair_tasks, self.task] if t is not None and t.isRunning()]
        _late[:] = [t for t in _late if t.isRunning()] + late
        self.task, self.hair_tasks = None, []            # (each has the pictures it was given)
        self.rgb = self.base = self.embed = self.hair = self.hair_key = None
        self.edits, self.undone = [], []
        self.view.clear()                                # (some 58 MB for a 4K frame, whoever has the dialog yet)
        super().done(code)

    def stop_behind(self):
        """See closedwindows.stop. (Behind it there is only a download, and that goes on: the model is this computer's.)"""
        self.waiting = []
        self.stop_watching()
        self.deleteLater()

    def reject(self):
        if self.cutting:
            self.task.stop = True                        # (停止: the whole-clip cut stops, the dialog stays)
            return
        super().reject()
