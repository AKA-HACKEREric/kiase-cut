"""示波器 (colour scopes panel): 亮度波形 / RGB 分量 / 向量示波器 / 直方圖 of the picture the preview shows (scopes.py works them out).

The main window tells it a new picture is shown (frame_shown); it reads the picture at most every INTERVAL_MS, and only while it is
seen - a hidden panel costs nothing, and shows the latest picture when it comes back. The picture is asked for small
(source(): the preview makes a frame in a texture small on the GPU and reads back only that - Preview.small_image), and what the
scope draws (its pictures, the histogram's curves too) is worked out on a thread of its own (one job at a time; a picture that comes
while one is being worked on waits, and only the newest): the window only paints finished pictures, so playing is not held up. The
kind chosen is kept in the settings (scopes/kind).
"""
import threading

import numpy as np
from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QVBoxLayout, QWidget

from .. import scopes, theme
from ..i18n import N_, tr
from .segtabs import SegTabs

KINDS = (("luma", N_("亮度波形")), ("parade", N_("RGB 分量")), ("vector", N_("向量示波器")), ("histogram", N_("直方圖")))
INTERVAL_MS = 80                     # at most this often (about 12 a second while playing)
CHANNELS = ((255, 80, 80), (80, 230, 110), (90, 150, 255))
PAD = 6
HIST_W, HIST_H = 512, 256            # the histogram's picture (2 px a level)


def to_array(img):
    """QImage -> H x W x 4 uint8 RGBA, read at most scopes.READ_W wide."""
    if img.width() > scopes.READ_W:
        img = img.scaledToWidth(scopes.READ_W, Qt.FastTransformation)
    img = img.convertToFormat(QImage.Format_RGBA8888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    a = np.frombuffer(img.constBits(), np.uint8, bpl * h).reshape(h, bpl)[:, :w * 4]
    return a.reshape(h, w, 4).copy()


def glow_image(glow, rgb):
    """A brightness array (0-1) as a QImage of one colour (rgb: a tuple, or an H x W x 3 array), light where it is bright."""
    h, w = glow.shape
    out = np.empty((h, w, 4), np.uint8)
    out[..., :3] = rgb
    out[..., 3] = (glow * 255).astype(np.uint8)
    return QImage(out.data, w, h, w * 4, QImage.Format_RGBA8888).copy()


def histogram_image(h):
    """The histogram's picture (HIST_W x HIST_H, transparent black): red, green, blue filled and added up, luma a white line."""
    n = scopes.LEVELS
    cols = (np.arange(HIST_W) * n // HIST_W)
    rows = np.arange(HIST_H)[:, None]
    out = np.zeros((HIST_H, HIST_W, 3), np.float32)
    for i, k in enumerate("rgb"):
        top = HIST_H - np.rint(h[k][cols] * (HIST_H - 1))
        out[rows >= top[None, :]] += np.array(CHANNELS[i], np.float32) * (110 / 255)
    a = (out.max(axis=2) > 0) * 255.0
    ytop = (HIST_H - 1 - np.rint(h["y"][cols] * (HIST_H - 1))).astype(np.int64)
    line = (np.abs(rows - ytop[None, :]) <= 1)
    out[line] = 240.0
    a = np.where(line, 230.0, a)
    rgba = np.empty((HIST_H, HIST_W, 4), np.uint8)
    rgba[..., :3] = np.clip(out, 0, 255).astype(np.uint8)
    rgba[..., 3] = a.astype(np.uint8)
    return QImage(rgba.data, HIST_W, HIST_H, HIST_W * 4, QImage.Format_RGBA8888).copy()


def pictures(kind, data):
    """What ScopeView paints of scopes.py's data for the kind: [QImage] (a parade: three)."""
    if kind == "luma":
        return [glow_image(data, (235, 235, 235))]
    if kind == "parade":
        return [glow_image(wave, CHANNELS[i]) for i, wave in enumerate(data)]
    if kind == "vector":
        return [glow_image(*data)]
    return [histogram_image(data)]


def compute(kind, rgba):
    if kind == "luma":
        return scopes.luma_wave(rgba)
    if kind == "parade":
        return scopes.parade(rgba)
    if kind == "vector":
        return scopes.vectorscope(rgba)
    return scopes.histogram(rgba)


class ScopeView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.kind = "luma"
        self.data = None                       # what scopes.py gave for the kind shown, or None (no picture)
        self.pictures = []                     # what is painted of it (pictures(): made on the scopes' thread)
        self.setMinimumSize(160, 120)

    def set_data(self, kind, data, pics=None):
        self.kind, self.data = kind, data
        self.pictures = (pics if pics is not None else pictures(kind, data)) if data is not None else []
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#000000"))
        r = QRectF(self.rect()).adjusted(PAD + 22, PAD, -PAD, -PAD)
        pics = self.pictures
        if self.kind == "vector":
            self._vector(p, QRectF(self.rect()).adjusted(PAD, PAD, -PAD, -PAD))
        elif self.kind == "histogram":
            self._histogram(p, QRectF(self.rect()).adjusted(PAD, PAD, -PAD, -PAD))
        else:
            self._levels(p, r)
            if pics:
                if len(pics) == 1:
                    p.drawImage(r, pics[0])
                else:
                    w = (r.width() - 2 * PAD) / 3
                    for i, pic in enumerate(pics):
                        p.drawImage(QRectF(r.left() + i * (w + PAD), r.top(), w, r.height()), pic)
        p.end()

    def _levels(self, p, r):
        """The 0 / 25 / 50 / 75 / 100 lines of a waveform, their numbers on the left."""
        faint = theme.q("text_faint")
        f = p.font()
        f.setPointSizeF(max(6.0, f.pointSizeF() * 0.8))
        p.setFont(f)
        for v in (0, 25, 50, 75, 100):
            y = r.bottom() - r.height() * v / 100
            p.setPen(QPen(QColor(255, 255, 255, 40), 1))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(faint)
            p.drawText(QRectF(0, y - 8, r.left() - 3, 16), Qt.AlignRight | Qt.AlignVCenter, str(v))

    def _vector(self, p, area):
        side = min(area.width(), area.height())
        sq = QRectF(area.center().x() - side / 2, area.center().y() - side / 2, side, side)
        c = sq.center()

        def at(cb, cr):
            return QPointF(c.x() + cb * side, c.y() - cr * side)
        if self.pictures:
            p.drawImage(sq, self.pictures[0])
        line = QPen(QColor(255, 255, 255, 50), 1)
        p.setPen(line)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(c, side / 2, side / 2)
        p.drawLine(at(-0.5, 0), at(0.5, 0))
        p.drawLine(at(0, -0.5), at(0, 0.5))
        p.setPen(QPen(QColor(255, 190, 150, 110), 1, Qt.DashLine))
        p.drawLine(c, at(*scopes.skin_line()))
        f = p.font()
        f.setPointSizeF(max(6.0, f.pointSizeF() * 0.8))
        p.setFont(f)
        box = max(5.0, side * 0.035)
        for name, cb, cr in scopes.target_points():
            pt = at(cb, cr)
            p.setPen(QPen(QColor(255, 255, 255, 120), 1))
            p.drawRect(QRectF(pt.x() - box / 2, pt.y() - box / 2, box, box))
            p.setPen(theme.q("text_faint"))
            off = QPointF(cb, -cr) * (box * 2.6 / max(1e-6, (cb * cb + cr * cr) ** 0.5))
            p.drawText(QRectF(pt.x() + off.x() - 12, pt.y() + off.y() - 8, 24, 16), Qt.AlignCenter, name)

    def _histogram(self, p, r):
        if self.pictures:
            p.drawImage(r, self.pictures[0])
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        for v in (0.25, 0.5, 0.75):
            x = r.left() + r.width() * v
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))


class Worker(QObject):
    """Works the scope out on a thread of its own: one job at a time, the newest one waiting (older waiting ones are dropped)."""
    done = Signal(int, str, object, object)        # job number, kind, data, pictures

    def __init__(self):
        super().__init__()
        self.lock = threading.Condition()
        self.waiting = None                        # (job number, kind, rgba) to work out next
        self.busy = False
        self.runner = None                         # (not self.thread: that hides QObject.thread())

    def submit(self, job, kind, rgba):
        with self.lock:
            self.waiting = (job, kind, rgba)
            if self.runner is None or not self.runner.is_alive():
                self.runner = threading.Thread(target=self._run, name="scopes", daemon=True)
                self.runner.start()
            self.lock.notify()

    def _run(self):
        while True:
            with self.lock:
                if self.waiting is None:
                    self.lock.wait(timeout=5.0)
                    if self.waiting is None:
                        self.runner = None if self.runner is threading.current_thread() else self.runner
                        return
                job, kind, rgba = self.waiting
                self.waiting = None
                self.busy = True
            try:
                data = compute(kind, rgba)
                pics = pictures(kind, data)
            except Exception:                      # (never a crash for a scope)
                data, pics = None, []
            self.done.emit(job, kind, data, pics)
            with self.lock:
                self.busy = False

    def idle(self):
        with self.lock:
            return self.waiting is None and not self.busy


class ScopesPanel(QWidget):
    def __init__(self, settings=None, parent=None):
        super().__init__(parent)
        self.settings = settings                # () -> QSettings, or None
        self.source = lambda: None               # () -> the picture shown (QImage) or None
        kind = str(settings().value("scopes/kind", "luma")) if settings else "luma"
        if kind not in dict(KINDS):
            kind = "luma"
        self.tabs = SegTabs([(k, tr(t)) for k, t in KINDS], current=kind)
        self.view = ScopeView()
        self.view.kind = kind
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.tabs)
        lay.addWidget(self.view, 1)
        self.tabs.changed.connect(self._kind)
        self.stale = True
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.refresh)
        self.job = 0
        self.worker = Worker()
        self.worker.done.connect(self._done)            # (queued: it is emitted on the scopes' thread)

    def _kind(self, kind):
        if self.settings:
            self.settings().setValue("scopes/kind", kind)
        self.view.kind = kind
        self.frame_shown()
        self.refresh()

    def frame_shown(self):
        """A new picture is in the preview: read it soon (at most every INTERVAL_MS), if the panel is seen."""
        self.stale = True
        if self.isVisible() and not self.timer.isActive():
            self.timer.start(INTERVAL_MS)

    def showEvent(self, e):
        super().showEvent(e)
        if self.stale:
            self.timer.start(0)

    def refresh(self):
        if not self.isVisible():
            return
        self.stale = False
        kind = self.view.kind
        img = self.source()
        self.job += 1
        if img is None or img.isNull():
            self.view.set_data(kind, None)
            return
        self.worker.submit(self.job, kind, to_array(img))

    def _done(self, job, kind, data, pics):
        if job == self.job and kind == self.view.kind:      # (only the newest: one for a kind switched from goes)
            self.view.set_data(kind, data, pics)

    def settle(self, seconds=5.0):
        """Wait for the job in hand and show it (tests)."""
        import time
        from PySide6.QtWidgets import QApplication
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            QApplication.processEvents()
            if self.worker.idle():
                QApplication.processEvents()
                return

    @staticmethod
    def compute(kind, rgba):
        return compute(kind, rgba)
