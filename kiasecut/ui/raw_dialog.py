"""RAW 沖洗…: how a RAW photo is developed (raw.py) - white balance (the camera's or automatic, then warmer / cooler and greener /
more magenta), exposure, what is done with clipped highlights, noise reduction - with a picture that follows the settings
(developed at half size on a thread of its own, the newest settings only). OK gives the settings; the main window develops the
full picture and puts it on the clip.
"""
import threading

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QSlider, QVBoxLayout

from .. import raw
from ..i18n import N_, tr
from .inspector import ComboBox, SpinBox

PREVIEW_W = 900
DENOISE = (N_("關"), N_("弱"), N_("中"), N_("強"))


class _Developer(QObject):
    done = Signal(int, object, str)                   # job, QImage (or None), error

    def __init__(self, source):
        super().__init__()
        self.source = source
        self.lock = threading.Lock()
        self.waiting = None
        self.running = False

    def ask(self, job, settings):
        with self.lock:
            self.waiting = (job, dict(settings))
            if self.running:
                return
            self.running = True
        threading.Thread(target=self._run, daemon=True, name="raw-preview").start()

    def _run(self):
        while True:
            with self.lock:
                if self.waiting is None:
                    self.running = False
                    return
                job, s = self.waiting
                self.waiting = None
            try:
                img = raw.to_qimage(raw.develop(self.source, s, half=True))
                if img.width() > PREVIEW_W:
                    img = img.scaledToWidth(PREVIEW_W, Qt.SmoothTransformation)
                self.done.emit(job, img, "")
            except Exception as exc:                  # (said in the dialog, never a crash)
                self.done.emit(job, None, str(exc))


class RawDialog(QDialog):
    def __init__(self, source, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("RAW 沖洗"))
        self.source = source
        s = raw.clean(settings)
        lay = QVBoxLayout(self)
        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignCenter)
        self.picture.setMinimumSize(480, 320)
        lay.addWidget(self.picture, 1)
        self.note = QLabel()
        lay.addWidget(self.note)
        form = QFormLayout()
        self.wb = ComboBox()
        for w in raw.WB:
            self.wb.addItem(tr(w), w)
        self.wb.setCurrentIndex(raw.WB.index(s["wb"]))
        form.addRow(tr("白平衡"), self.wb)
        self.warmth = self._slider(s["warmth"])
        form.addRow(tr("冷 ↔ 暖"), self.warmth)
        self.tint = self._slider(s["tint"])
        form.addRow(tr("綠 ↔ 洋紅"), self.tint)
        self.exposure = SpinBox()
        self.exposure.setRange(*raw.LIMITS["exposure"])
        self.exposure.setDecimals(2)
        self.exposure.setSingleStep(0.1)
        self.exposure.setSuffix(tr(" 檔"))
        self.exposure.setValue(s["exposure"])
        form.addRow(tr("曝光"), self.exposure)
        self.highlights = ComboBox()
        said = {"裁切": tr("裁切", "raw"), "混合": tr("混合", "raw"), "重建": tr("重建", "raw")}     # (what each does to the highlights)
        for h in raw.HIGHLIGHTS:
            self.highlights.addItem(said[h], h)
        self.highlights.setCurrentIndex(raw.HIGHLIGHTS.index(s["highlights"]))
        form.addRow(tr("過曝的地方"), self.highlights)
        self.denoise = ComboBox()
        for i, name in enumerate(DENOISE):
            self.denoise.addItem(tr(name), i)
        self.denoise.setCurrentIndex(s["denoise"])
        form.addRow(tr("降噪"), self.denoise)
        lay.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.job = 0
        self.dev = _Developer(source)
        self.dev.done.connect(self._shown)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self._develop)
        for w in (self.wb, self.highlights, self.denoise):
            w.currentIndexChanged.connect(lambda _i: self.timer.start())
        for w in (self.warmth, self.tint):
            w.valueChanged.connect(lambda _v: self.timer.start())
        self.exposure.valueChanged.connect(lambda _v: self.timer.start())
        self._develop()

    @staticmethod
    def _slider(v):
        s = QSlider(Qt.Horizontal)
        s.setRange(-100, 100)
        s.setValue(int(round(v)))
        return s

    def settings(self):
        return raw.clean({"wb": self.wb.currentData(), "warmth": self.warmth.value(), "tint": self.tint.value(),
                          "exposure": self.exposure.value(), "highlights": self.highlights.currentData(),
                          "denoise": self.denoise.currentData()})

    def _develop(self):
        self.job += 1
        self.note.setText(tr("沖洗中…"))
        self.dev.ask(self.job, self.settings())

    def _shown(self, job, img, error):
        if job != self.job:
            return
        if img is None:
            self.note.setText(error)
            return
        self.note.setText("")
        pm = QPixmap.fromImage(img)
        self.picture.setPixmap(pm.scaled(self.picture.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
