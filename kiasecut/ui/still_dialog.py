"""截取並匯出當下幀: the frame at the playhead as a picture file - its format (PNG, JPEG, WebP,
TIFF, BMP), its size (a multiple of the project's resolution, as the video export), and a
transparent background where the format keeps one, or a background colour - or as an SVG, a drawing whose shapes and texts stay
vectors (svgout.py; 大小 is then only that of the pictures in it, and 文字轉外框 says what the texts become). Also 批量匯出靜態片段
(batch): the same choices, with a folder the pictures go in instead of a file."""
import os

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QSlider, QVBoxLayout, QWidget)
from PySide6.QtCore import Qt

from ..renderexport import STILL_FORMATS, SVG
from ..i18n import tr
from .colorpick import hex_of, pick_color, qcolor
from .export_dialog import SCALE_CHOICES


class StillDialog(QDialog):
    def __init__(self, parent, default_path, width, height, settings=None, batch=None):
        """settings: what was used last time {format, scale, alpha, background, quality}.
        batch: the file names (no extension) of a batch - default_path is then the folder, and width / height
        the size all of them have (0 when they differ)."""
        super().__init__(parent)
        self.batch = batch
        self.title = tr("匯出目前畫面") if batch is None else tr("匯出靜態片段圖片")
        self.setWindowTitle(self.title)
        st = dict({"format": ".png", "scale": 1, "alpha": True, "background": "#000000", "quality": 92, "outlines": True},
                  **(settings or {}))
        self.W, self.H = width, height
        lay = QVBoxLayout(self)
        form = QFormLayout()
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        self.path = QLineEdit(os.path.splitext(default_path)[0] + st["format"] if batch is None else default_path)
        browse = QPushButton(tr("瀏覽…"))
        browse.clicked.connect(self._browse)
        rl.addWidget(self.path, 1)
        rl.addWidget(browse)
        form.addRow(tr("檔案") if batch is None else tr("資料夾"), row)
        self.fmt = QComboBox()
        for name, ext, _a in STILL_FORMATS:
            self.fmt.addItem(name, ext)
        self.fmt.addItem(tr("SVG（向量）"), SVG)
        self.fmt.setCurrentIndex(max(0, self.fmt.findData(st["format"])))
        self.fmt.currentIndexChanged.connect(self._format_changed)
        form.addRow(tr("格式"), self.fmt)
        self.scale = QComboBox()
        for k in SCALE_CHOICES:
            self.scale.addItem(tr("{k:g}×（{v} × {v2}）").format(k=k, v=round(width * k), v2=round(height * k)) if width
                               else f"{k:g}×", k)
        self.scale.setCurrentIndex(max(0, self.scale.findData(st["scale"])))
        form.addRow(tr("大小", "inspector"), self.scale)
        self.alpha = QCheckBox(tr("透明背景"))
        self.alpha.setChecked(bool(st["alpha"]))
        self.alpha.toggled.connect(self._update)
        form.addRow("", self.alpha)
        self.outlines = QCheckBox(tr("文字轉外框"))
        self.outlines.setToolTip(tr("打開：文字變成字形的輪廓，在任何電腦看起來都一樣，但不能再改字。\n關閉：保留成文字，在別的程式裡還能改；那台電腦沒有這個字型時會變樣。"))
        self.outlines.setChecked(bool(st["outlines"]))
        form.addRow("", self.outlines)
        self.bg = qcolor(st["background"], "black")
        self.bg_btn = QPushButton()
        self.bg_btn.clicked.connect(self._pick_bg)
        form.addRow(tr("背景顏色", "still"), self.bg_btn)
        self.quality = QSlider(Qt.Horizontal)
        self.quality.setRange(10, 100)
        self.quality.setValue(int(st["quality"]))
        self.q_lbl = QLabel()
        self.quality.valueChanged.connect(lambda v: self.q_lbl.setText(str(v)))
        qrow = QWidget()
        ql = QHBoxLayout(qrow)
        ql.setContentsMargins(0, 0, 0, 0)
        ql.addWidget(self.quality, 1)
        ql.addWidget(self.q_lbl)
        form.addRow(tr("品質"), qrow)
        lay.addLayout(form)
        if batch is not None:
            some = tr("、").join(batch[:5]) + ("…" if len(batch) > 5 else "")
            names = QLabel(tr("共 {n} 張，檔名跟隨片段名稱：{names}").format(n=len(batch), names=some))
            names.setTextFormat(Qt.PlainText)
            names.setWordWrap(True)
            lay.addWidget(names)
        self.note = QLabel()
        self.note.setStyleSheet("color: #8a8a90")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("匯出"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.q_lbl.setText(str(self.quality.value()))
        self._update()

    def is_svg(self):
        return self.fmt.currentData() == SVG

    def _can_alpha(self):
        return self.is_svg() or next(a for _n, e, a in STILL_FORMATS if e == self.fmt.currentData())

    def _format_changed(self, _i):
        if self.batch is None:
            self.path.setText(os.path.splitext(self.path.text())[0] + self.fmt.currentData())
        self._update()

    def _update(self):
        can = self._can_alpha()
        self.alpha.setEnabled(can)
        transparent = can and self.alpha.isChecked()
        self.bg_btn.setEnabled(not transparent)
        name = hex_of(self.bg)
        self.bg_btn.setText(name)
        self.bg_btn.setStyleSheet(f"background: {name[:7]}; color: {'#000' if self.bg.lightness() > 140 else '#fff'};")
        lossy = self.fmt.currentData() in (".jpg", ".webp")
        self.quality.setEnabled(lossy)
        self.outlines.setVisible(self.is_svg())
        self.note.setText(tr("形狀和文字保持向量，放大不會糊。SVG 畫不出來的圖層（照片、影片、效果……）會變成圖片嵌在裡面，「大小」只影響這些圖片。")
                          if self.is_svg() else "" if can else tr("{v} 不能存透明，空白的地方會填上背景顏色。").format(v=self.fmt.currentText()))

    def _pick_bg(self):
        col = pick_color(self, self.bg, tr("背景顏色", "still"), alpha=False, anchor=self.bg_btn)
        if col is not None:
            self.bg = col
            self._update()

    def _browse(self):
        if self.batch is not None:
            path = QFileDialog.getExistingDirectory(self, self.title, self.path.text())
            if path:
                self.path.setText(path)
            return
        ext = self.fmt.currentData()
        path, _ = QFileDialog.getSaveFileName(self, self.title, self.path.text(), f"{self.fmt.currentText()} (*{ext})")
        if path:
            if not os.path.splitext(path)[1]:
                path += ext
            self.path.setText(path)

    def options(self):
        """(path, (w, h), alpha, background QColor, quality, settings to remember)."""
        k = self.scale.currentData()
        size = (max(1, round(self.W * k)), max(1, round(self.H * k)))
        alpha = self._can_alpha() and self.alpha.isChecked()
        st = {"format": self.fmt.currentData(), "scale": k, "alpha": self.alpha.isChecked(),
              "background": hex_of(self.bg), "quality": self.quality.value(), "outlines": self.outlines.isChecked()}
        return self.path.text().strip(), size, alpha, QColor(self.bg), self.quality.value(), st
