"""The EQ of a sound clip in the properties - the 參數等化器 that is first in its chain of 聲音效果 (soundfx.clip_eq), the very one the effect
panel shows: the response curve (dots to drag, as in the sound page), and the picked band's type, frequency, gain and Q below it."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import soundfx
from ..i18n import tr
from .sound_visuals import Response


def defaults():
    return {p["name"]: p["default"] for p in soundfx.EFFECTS["eq"]["params"]}


class ClipEq(QWidget):
    """changed({name: value}) when one is set, toggled(on), reset()."""
    changed = Signal(dict)
    toggled = Signal(bool)
    reset = Signal()

    def __init__(self):
        super().__init__()
        from .inspector import SpinBox
        self.values = defaults()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        self.on = QCheckBox(tr("啟用"))
        self.on.clicked.connect(self.toggled)
        head.addWidget(self.on)
        head.addStretch(1)
        b = QPushButton(tr("重設"))
        b.clicked.connect(self.reset)
        head.addWidget(b)
        lay.addLayout(head)
        self.view = Response("eq", 150)
        self.view.done.connect(self.changed)
        self.view.bandPicked.connect(lambda _i: self._show_band())
        lay.addWidget(self.view)
        row = QHBoxLayout()
        self.band = QComboBox()
        self.band.addItems([str(i) for i in range(1, soundfx.EQ_BANDS + 1)])
        self.band.activated.connect(lambda i: self.view.pick(i + 1))
        self.use = QCheckBox()
        self.use.clicked.connect(lambda on: self.changed.emit({f"o{self.n()}": int(on)}))
        self.type = QComboBox()
        self.type.addItems([tr(t) for t in soundfx.EQ_TYPES])
        self.type.activated.connect(lambda i: self.changed.emit({f"t{self.n()}": i}))
        for w in (QLabel(tr("頻段")), self.band, self.use, self.type):
            row.addWidget(w)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.spins = {}
        for key, unit, lo, hi, dec in (("f", "Hz", 20.0, 20000.0, 1), ("g", "dB", -24.0, 24.0, 2), ("q", "", 0.1, 18.0, 2)):
            s = SpinBox()
            s.setDecimals(dec)
            s.set_limits(lo, hi, lo, hi)
            if unit:
                s.setSuffix(" " + unit)
            s.setKeyboardTracking(False)
            s.edited.connect(lambda v, key=key: self.changed.emit({f"{key}{self.n()}": float(v)}))
            self.spins[key] = s
            row.addWidget(QLabel({"f": tr("頻率"), "g": tr("增益"), "q": "Q"}[key]))
            row.addWidget(s, 1)
        lay.addLayout(row)

    def n(self):
        return self.view.band

    def set_state(self, enabled, params):
        """Show a clip's EQ: enabled (True / False / None: clips differ), params {name: number} it holds."""
        self.on.blockSignals(True)
        self.on.setTristate(enabled is None)
        self.on.setCheckState(Qt_partial() if enabled is None else Qt_checked(enabled))
        self.on.blockSignals(False)
        self.values = {**defaults(), **(params or {})}
        self.view.set_values(self.values)
        self._show_band()

    def _show_band(self):
        i, v = self.n(), self.values
        for w in (self.band, self.use, self.type, *self.spins.values()):
            w.blockSignals(True)
        self.band.setCurrentIndex(i - 1)
        self.use.setChecked(v[f"o{i}"] > 0.5)
        self.type.setCurrentIndex(round(v[f"t{i}"]))
        t = round(v[f"t{i}"])
        for key, kinds in (("f", None), ("g", soundfx.EQ_GAIN_TYPES), ("q", soundfx.EQ_Q_TYPES)):
            self.spins[key].setValue(v[f"{key}{i}"])
            self.spins[key].setEnabled(kinds is None or t in kinds)
        for w in (self.band, self.use, self.type, *self.spins.values()):
            w.blockSignals(False)


def Qt_checked(on):
    from PySide6.QtCore import Qt
    return Qt.Checked if on else Qt.Unchecked


def Qt_partial():
    from PySide6.QtCore import Qt
    return Qt.PartiallyChecked
