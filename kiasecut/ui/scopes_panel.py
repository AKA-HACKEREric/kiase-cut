"""示波器 (colour scopes panel): 亮度波形 / RGB 分量 / 向量示波器 / 直方圖 of the picture the preview shows (scopes.py works them out).

The main window tells it a new picture is shown (frame_shown); it reads the picture (source(): a QImage, read back from the GPU
when the preview draws a texture) at most every INTERVAL_MS, and only while it is seen - a hidden panel costs nothing, and shows
the latest picture when it comes back. The kind chosen is kept in the settings (scopes/kind).
"""
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QVBoxLayout, QWidget

from .. import scopes, theme
from ..i18n import N_, tr
from .segtabs import SegTabs

KINDS = (("luma", N_("亮度波形")), ("parade", N_("RGB 分量")), ("vector", N_("向量示波器")), ("histogram", N_("直方圖")))
INTERVAL_MS = 80                     # at most this often (about 12 a second while playing)
CHANNELS = ((255, 80, 80), (80, 230, 110), (90, 150, 255))
PAD = 6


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


class ScopeView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.kind = "luma"
        self.data = None                       # what scopes.py gave for the kind shown, or None (no picture)
        self.setMinimumSize(160, 120)

    def set_data(self, kind, data):
        self.kind, self.data = kind, data
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#000000"))
        r = QRectF(self.rect()).adjusted(PAD + 22, PAD, -PAD, -PAD)
        if self.kind == "vector":
            self._vector(p, QRectF(self.rect()).adjusted(PAD, PAD, -PAD, -PAD))
        elif self.kind == "histogram":
            self._histogram(p, QRectF(self.rect()).adjusted(PAD, PAD, -PAD, -PAD))
        else:
            self._levels(p, r)
            if self.data is not None:
                if self.kind == "luma":
                    p.drawImage(r, glow_image(self.data, (235, 235, 235)))
                else:
                    w = (r.width() - 2 * PAD) / 3
                    for i, wave in enumerate(self.data):
                        p.drawImage(QRectF(r.left() + i * (w + PAD), r.top(), w, r.height()), glow_image(wave, CHANNELS[i]))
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
        if self.data is not None:
            glow, colour = self.data
            p.drawImage(sq, glow_image(glow, colour))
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
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        for v in (0.25, 0.5, 0.75):
            x = r.left() + r.width() * v
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        if self.data is None:
            return
        n = scopes.LEVELS

        def outline(vals):
            path = QPainterPath(QPointF(r.left(), r.bottom()))
            for i, v in enumerate(vals):
                path.lineTo(r.left() + r.width() * (i + 0.5) / n, r.bottom() - r.height() * float(v))
            path.lineTo(r.right(), r.bottom())
            path.closeSubpath()
            return path
        p.setCompositionMode(QPainter.CompositionMode_Plus)
        for i, k in enumerate("rgb"):
            col = QColor(*CHANNELS[i], 110)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawPath(outline(self.data[k]))
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(240, 240, 240, 220), 1.2))
        p.drawPath(outline(self.data["y"]))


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
        if img is None or img.isNull():
            self.view.set_data(kind, None)
            return
        self.view.set_data(kind, self.compute(kind, to_array(img)))

    @staticmethod
    def compute(kind, rgba):
        if kind == "luma":
            return scopes.luma_wave(rgba)
        if kind == "parade":
            return scopes.parade(rgba)
        if kind == "vector":
            return scopes.vectorscope(rgba)
        return scopes.histogram(rgba)
