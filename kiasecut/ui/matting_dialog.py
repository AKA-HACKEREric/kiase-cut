"""AI 去背…: cuts the subject out of the selected picture or video clip (matting.py) and hands it back as a 路徑 mask - pen paths, no
bitmap is kept. The frame at the playhead is cut first and shown with the result; it is then adjusted here:

- a left click on a thing says "keep this" (what was missed is added), a right click (or Alt + click) says "take this away"
  (MobileSAM finds the thing under the click); 復原 / 重做 step through the clicks,
- 精細度, 門檻, 擴張／收縮, 去除小區塊 and 羽化 change how the outline is drawn (it is traced again at once),
- for a video, 整個片段 cuts a frame every so often and follows the outline from frame to frame: path keyframes.

What it makes comes back as cutReady({"mode": "frame", "paths", "t_us", "feather"}) or ({"mode": "video", "frames": [(clip time, paths)],
"feather"}); the main window puts it in the clip's mask and opens the path for editing with the pen. The models are downloaded by the
download manager (downloads.py) when first needed: with a progress bar here, and 在背景下載 to close the window meanwhile."""
import numpy as np
from PySide6.QtCore import QPointF, QRectF, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSlider, QSpinBox,
                               QVBoxLayout, QWidget)

from .. import masks, matting, theme
from ..i18n import N_, tr
from . import downloads
from .inspector import ComboBox

VIEWS = (("dim", N_("遮住背景")), ("checker", N_("棋盤格")), ("outline", N_("只看輪廓")))
TOO_BIG = 0.6                    # a click whose thing is more than this of the picture is the background: not taken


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
    The wheel zooms (at the pointer), a drag of any button pans, Ctrl + 0 fits the picture again."""
    clicked = Signal(float, float, bool)
    ZOOM_MAX = 40.0
    DRAG_PX = 4                                      # (a press that moves this far is a pan, not a click)

    def __init__(self):
        super().__init__()
        self.image, self.path, self.mode, self.note = None, QPainterPath(), "dim", ""
        self.zoom, self.pan = 1.0, QPointF(0, 0)     # (zoom: times the fitted size; pan: screen pixels from the centred place)
        self.press = None                            # (the button, where it went down, the pan then, dragging yet)
        self.setMinimumSize(520, 320)
        self.setCursor(Qt.CrossCursor)
        fit = QShortcut(QKeySequence("Ctrl+0"), self)
        fit.setContext(Qt.WidgetWithChildrenShortcut)
        fit.activated.connect(self.fit)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setToolTip(tr("左鍵：這個東西要留下來；右鍵（或 Alt + 左鍵）：這個東西要去掉"))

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
        d = e.angleDelta().y() or e.angleDelta().x()
        if d:
            self.zoom_to(self.zoom * 1.25 ** (d / 120), e.position())
        e.accept()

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
        else:
            p.drawImage(0, 0, self.image)
            if self.mode == "dim":
                whole = QPainterPath()
                whole.addRect(0, 0, w, h)
                p.fillPath(whole.subtracted(self.path), QColor(0, 0, 0, 165))
        pen = QPen(theme.q("accent"), 1.5)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(self.path)
        p.restore()
        if self.note:
            p.setPen(QColor("white"))
            p.fillRect(QRectF(8, self.height() - 30, self.fontMetrics().horizontalAdvance(self.note) + 16, 24), QColor(0, 0, 0, 170))
            p.drawText(16, self.height() - 13, self.note)

    def mousePressEvent(self, e):
        if self.image is None or e.button() not in (Qt.LeftButton, Qt.RightButton, Qt.MiddleButton):
            return
        self.setFocus()
        self.press = [e.button(), e.position(), QPointF(self.pan), False, bool(e.modifiers() & Qt.AltModifier)]

    def mouseMoveEvent(self, e):
        if self.press is None:
            return
        d = e.position() - self.press[1]
        if not self.press[3] and abs(d.x()) + abs(d.y()) >= self.DRAG_PX:
            self.press[3] = True
            self.setCursor(Qt.ClosedHandCursor)
        if self.press[3]:
            self.pan = self.press[2] + d
            self.limit_pan()
            self.update()

    def mouseReleaseEvent(self, e):
        press, self.press = self.press, None
        if press is None or e.button() != press[0]:
            return
        self.setCursor(Qt.CrossCursor)
        if press[3] or press[0] == Qt.MiddleButton:
            return
        s, ox, oy = self.where()
        x, y = (press[1].x() - ox) / s, (press[1].y() - oy) / s
        if 0 <= x < self.image.width() and 0 <= y < self.image.height():
            self.clicked.emit(x, y, press[0] == Qt.LeftButton and not press[4])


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
        self.task, self.token, self.working, self.cutting = None, 0, False, False
        self.waiting, self.own, self.then, self.behind = [], [], None, False
        self.setWindowTitle(tr("AI 去背"))
        self.setModal(True)
        self.resize(1040, 660)
        root = QHBoxLayout(self)
        self.view = CutView()
        self.view.clicked.connect(self.on_click)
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
        self.precision = self.slider(form, tr("精細度"), 0, 100, 60, tr("越高，路徑的點越多、越貼著邊；越低越平滑簡單"))
        self.threshold = self.slider(form, tr("門檻"), 10, 90, 50, tr("AI 覺得「這裡是主體」到幾成才算：高一點邊會縮進去，低一點會胖一點"))
        self.grow = QSpinBox()
        self.grow.setRange(-60, 60)
        self.grow.setSuffix(" px")
        self.grow.setToolTip(tr("把輪廓往外擴張（正數）或往內收縮（負數），以一張 1000 像素寬的圖計"))
        self.grow.valueChanged.connect(self.later)
        form.addRow(tr("擴張／收縮"), self.grow)
        self.clean = self.slider(form, tr("去除小區塊"), 0, 100, 20, tr("比這個小的獨立小塊和小洞會被丟掉"))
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
        self.undo = QPushButton(tr("復原點選"))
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
        self.retimer = QTimer(self, singleShot=True, interval=90)       # (a slider is dragged: traced again when it rests)
        self.retimer.timeout.connect(self.retrace)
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
        self.retrace()
        self.say(tr("左鍵點一個東西：留下；右鍵：去掉。調整好按「套用」。"))

    def later(self, *_):
        if self.base is not None:
            self.retimer.start()

    def current(self):
        """The soft picture with the clicks put in: a thing to keep is added, a thing to take away is cut off."""
        p = self.base
        for keep, region in self.edits:
            p = np.maximum(p, region) if keep else np.minimum(p, 1.0 - region)
        return p

    def retrace(self):
        if self.base is None:
            return
        opts = self.options()
        self.loops, self.trace_wh = matting.loops_of(self.current(), opts)
        self.paths = matting.paths_of(self.loops, self.trace_wh, opts)
        self.view.set_paths(self.paths)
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
        self.cutReady.emit({"mode": "frame", "paths": self.paths, "t_us": self.t, "feather": self.feather_value()})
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
            for i, t in enumerate(times):
                if task.stop:
                    raise matting.Cancelled()
                task.step.emit(tr("整個片段去背 {i} / {n}…").format(i=i + 1, n=len(times)), i, len(times))
                prob = shown if t == self.t else matting.engine().segment(matting.clip_frame(self.clip, t))
                loops, size = matting.loops_of(prob, opts)
                tracker = tracker or matting.Tracker(size, opts)
                tracker.add(loops)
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
        super().done(code)

    def reject(self):
        if self.cutting:
            self.task.stop = True                        # (停止: the whole-clip cut stops, the dialog stays)
            return
        super().reject()
