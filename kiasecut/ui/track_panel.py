"""追蹤 (the motion tracking panel, tracking.py): the selected video clip's tracking points and what to do with them.

    點數                1 / 2 / 4 points (changing it starts again: the points found so far go)
    追蹤框 / 搜尋範圍    the pattern box and how far to look, as % of the picture's width
    ◀◀  ◀  ▶  ▶▶       track backwards to the clip's start, one frame back, one frame on, on to its end; 停止 while it runs
    清除                drop the points found (where they were put stays)
    套用到 / 方式 / 套用  write the points' motion as keyframes onto a clip (TrackControl lists the ones overlapping in time)

The points themselves are dragged on the preview (trackgizmo.py). The panel only says what was asked: TrackControl
(track_control.py) does it.
"""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFormLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import tracking
from ..i18n import N_, tr
from .inspector import ComboBox, SpinBox, section
from .segtabs import SegTabs

WHAT_NAMES = {"position": N_("位置"), "transform": N_("位置、旋轉、縮放"), "mask": N_("遮罩"), "corners": N_("透視的四個角")}
WHATS_FOR = {1: ("position", "mask"), 2: ("position", "transform", "mask"), 4: ("corners", "position", "transform", "mask")}


class TrackPanel(QWidget):
    countChanged = Signal(int)                 # 1 / 2 / 4
    sizesChanged = Signal(dict)                # {"size" / "search": fraction of the width}
    trackRequested = Signal(int, bool)         # direction (1: on, -1: back), only one frame
    stopRequested = Signal()
    clearRequested = Signal()
    applyRequested = Signal(str, str)          # target clip id, what (tracking.WHATS)
    rackRequested = Signal()                   # 建立全局參數: the tracking as values of the global parameter rack

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        self.note = QLabel()
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.body = QWidget()
        b = QVBoxLayout(self.body)
        b.setContentsMargins(0, 0, 0, 0)
        b.addWidget(section(tr("追蹤點")))
        self.count = SegTabs([("1", tr("1 點")), ("2", tr("2 點")), ("4", tr("4 點"))], current="1")
        self.count.changed.connect(lambda k: self.countChanged.emit(int(k)))
        b.addWidget(self.count)
        form = QFormLayout()
        form.setContentsMargins(0, 4, 0, 0)
        self.box_size = self._percent(1, 40)
        self.box_size.edited.connect(lambda v: self.sizesChanged.emit({"size": v / 100}))
        form.addRow(tr("追蹤框"), self.box_size)
        self.search = self._percent(2, 80)
        self.search.edited.connect(lambda v: self.sizesChanged.emit({"search": v / 100}))
        form.addRow(tr("搜尋範圍"), self.search)
        b.addLayout(form)
        row = QHBoxLayout()
        self.buttons = {}
        for key, text, tip, d, one in (("back", "◀◀", N_("往前追到片段開頭"), -1, False), ("back1", "◀", N_("往前追一格"), -1, True),
                                       ("on1", "▶", N_("往後追一格"), 1, True), ("on", "▶▶", N_("往後追到片段結尾"), 1, False)):
            btn = QPushButton(text)
            btn.setToolTip(tr(tip))
            btn.clicked.connect(lambda _=False, d=d, one=one: self.trackRequested.emit(d, one))
            row.addWidget(btn)
            self.buttons[key] = btn
        b.addLayout(row)
        row = QHBoxLayout()
        self.stop = QPushButton(tr("停止"))
        self.stop.clicked.connect(self.stopRequested)
        self.clear = QPushButton(tr("清除追蹤"))
        self.clear.clicked.connect(self.clearRequested)
        row.addWidget(self.stop)
        row.addWidget(self.clear)
        b.addLayout(row)
        self.status = QLabel()
        self.status.setWordWrap(True)
        b.addWidget(self.status)
        b.addWidget(section(tr("套用")))
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        self.target = ComboBox()
        form.addRow(tr("套用到"), self.target)
        self.what = ComboBox()
        form.addRow(tr("跟著動的"), self.what)
        b.addLayout(form)
        self.apply = QPushButton(tr("套用"))
        self.apply.setToolTip(tr("以播放頭這一格為準：目標在這一格不動，其他格跟著追蹤點動，每一格寫一個關鍵幀"))
        self.apply.clicked.connect(self._apply)
        b.addWidget(self.apply)
        self.rack = QPushButton(tr("建立全局參數"))
        self.rack.setToolTip(tr("把追蹤的偏移、位置（兩個點以上還有旋轉、縮放）放進全局參數架，表達式、綁定、節點都能用"))
        self.rack.clicked.connect(self.rackRequested)
        b.addWidget(self.rack)
        lay.addWidget(self.body)
        lay.addStretch(1)
        self.set_busy(False)
        self.show_track(None)

    @staticmethod
    def _percent(lo, hi):
        s = SpinBox()
        s.setRange(lo, hi)
        s.setDecimals(1)
        s.setSingleStep(0.5)
        s.setSuffix(" %")
        return s

    def show_track(self, track, note=None, targets=(), samples=0):
        """track: the clip's tracking (tracking.new_track's form) or None (note says why there is none); targets: [(clip id, name)]."""
        self.note.setText(note or "")
        self.note.setVisible(bool(note))
        self.body.setVisible(track is not None)
        if track is None:
            return
        n = int(track.get("n", 1))
        self.count.set_current(str(n))
        self.box_size.setValue(track.get("size", tracking.DEFAULT["size"]) * 100)
        self.search.setValue(track.get("search", tracking.DEFAULT["search"]) * 100)
        keep_t, keep_w = self.target.currentData(), self.what.currentData()
        self.target.blockSignals(True)
        self.target.clear()
        for cid, name in targets:
            self.target.addItem(name, cid)
        i = self.target.findData(keep_t)
        self.target.setCurrentIndex(max(0, i))
        self.target.blockSignals(False)
        self.what.blockSignals(True)
        self.what.clear()
        for w in WHATS_FOR.get(n, ("position",)):
            self.what.addItem(tr(WHAT_NAMES[w]), w)
        i = self.what.findData(keep_w)
        self.what.setCurrentIndex(max(0, i))
        self.what.blockSignals(False)
        self.clear.setEnabled(samples > 0)
        self.apply.setEnabled(samples > 0 and bool(targets))
        self.rack.setEnabled(samples > 0)
        if not self.busy:
            self.status.setText(tr("追蹤了 {n} 格").format(n=samples) if samples else "")

    def set_busy(self, busy, text=""):
        self.busy = busy
        for btn in self.buttons.values():
            btn.setEnabled(not busy)
        self.count.setEnabled(not busy)
        self.box_size.setEnabled(not busy)
        self.search.setEnabled(not busy)
        self.stop.setVisible(busy)
        self.clear.setVisible(not busy)
        if text or busy:
            self.status.setText(text)

    def _apply(self):
        cid, what = self.target.currentData(), self.what.currentData()
        if cid and what:
            self.applyRequested.emit(cid, what)
