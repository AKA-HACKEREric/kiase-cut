"""Before an SVG / PDF export: the layers that cannot stay vectors (vectorout.Plan.rasters) are listed with why - a double-click
on one picks it on the canvas and stops the export - and the dpi they are drawn at is chosen. A group with an effect becomes
a picture as a whole; a text that becomes a picture cannot be selected in the file (the spec's two reminders)."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QSpinBox,
                               QVBoxLayout)

from kiasecut.i18n import tr

DPI = 144                        # what they are drawn at unless another is chosen (twice a screen's)


class RasterDialog(QDialog):
    picked = Signal(str)                         # a layer's id: double-clicked in the list

    def __init__(self, rasters, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("這些圖層會轉成點陣圖"))
        lay = QVBoxLayout(self)
        self.list = QListWidget()
        for cid, name, why, _kind in rasters:
            it = QListWidgetItem(f"{name}　（{why}）")
            it.setData(Qt.UserRole, cid)
            self.list.addItem(it)
        self.list.itemDoubleClicked.connect(self._pick)
        lay.addWidget(self.list, 1)
        notes = []
        if any(kind == "group" for *_r, kind in rasters):
            notes.append(tr("群組套了效果時，整個群組都會轉成點陣圖。"))
        if any(kind == "text" for *_r, kind in rasters):
            notes.append(tr("轉成點陣圖的文字，輸出後不能選取。"))
        if notes:
            lab = QLabel("\n".join(notes))
            lab.setWordWrap(True)
            lay.addWidget(lab)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("解析度 (DPI)")))
        self.spin = QSpinBox()
        self.spin.setRange(36, 1200)
        self.spin.setValue(DPI)
        row.addWidget(self.spin)
        row.addStretch(1)
        lay.addLayout(row)
        buttons = QDialogButtonBox()
        buttons.addButton(tr("匯出"), QDialogButtonBox.AcceptRole)
        buttons.addButton(tr("取消"), QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.resize(420, 320)

    def _pick(self, it):
        self.picked.emit(it.data(Qt.UserRole))
        self.reject()

    def dpi(self):
        return self.spin.value()
