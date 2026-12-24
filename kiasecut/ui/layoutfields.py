"""The fields of an 自動排版 (autolayout.py's settings), for the properties of KiaseDesign (its 自動佈局 card) and of KiaseCut (the
inspector's section): what they are and what they show. What a change does is the program's: changed(key, value), the
keys autolayout.change / change_layer take. The numbers are the program's own fields: spin(key, label, lo, hi, suffix) makes one
and gives (what goes into the row, the inspector.SpinBox in it); it says itself what is typed into it."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .. import autolayout
from ..i18n import tr


def dirs():
    return ("row", tr("橫排")), ("column", tr("直排")), ("wrap", tr("換行", "autolayout"))


def aligns():
    return ("start", tr("靠前")), ("center", tr("置中", "autolayout")), ("end", tr("靠後"))


def sizes():
    return ("hug", tr("跟內容")), ("fixed", tr("固定", "autolayout"))


def ways():
    return ("fixed", tr("固定", "autolayout")), ("fill", tr("填滿", "autolayout"))


class _Fields(QWidget):
    changed = Signal(str, object)

    def __init__(self, combo=QComboBox, spacing=4):
        super().__init__()
        self.make_combo = combo
        self.fields = {}
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(spacing)

    def combo(self, key, items):
        box = self.make_combo()
        for v, name in items:
            box.addItem(name, v)
        box.activated.connect(lambda i: self.changed.emit(key, box.itemData(i)))
        self.fields[key] = box
        return box

    def check(self, key, text):
        box = QCheckBox(text)
        box.clicked.connect(lambda on: self.changed.emit(key, bool(on)))
        self.fields[key] = box
        return box

    def pick(self, key, v):
        box = self.fields[key]
        box.setCurrentIndex(max(0, box.findData(v)))


class LayoutFields(_Fields):
    """The settings of a layout. frame: how big its frame is too (not for one that is as big as an artboard)."""

    def __init__(self, spin, frame=True, **kw):
        super().__init__(**kw)

        def number(key, label, lo, hi, suffix=""):
            box, self.fields[key] = spin(key, label, lo, hi, suffix)
            return box
        row = QHBoxLayout()
        row.addWidget(self.combo("dir", dirs()), 1)
        row.addWidget(self.check("spread", tr("平均分配")))
        self.lay.addLayout(row)
        g = QGridLayout()
        g.setHorizontalSpacing(6)
        g.addWidget(number("gap", "↔", -10000, 10000, " px"), 0, 0, 1, 2)
        for i, label in enumerate(("↑", "→", "↓", "←")):
            g.addWidget(number(f"pad:{i}", label, 0, 10000), 1 + i // 2, i % 2)
        self.lay.addLayout(g)
        row = QHBoxLayout()
        for i in range(2):
            row.addWidget(self.combo(f"align:{i}", aligns()), 1)
        self.lay.addLayout(row)
        for i, axis in enumerate(("W", "H")) if frame else ():
            row = QHBoxLayout()
            row.addWidget(QLabel(axis))
            row.addWidget(self.combo(f"size:{i}", sizes()), 1)
            row.addWidget(number("wh"[i], "", 0, 100000, " px"), 1)
            self.lay.addLayout(row)

    def fill(self, s, sized=True):
        """Show settings s. sized: a fixed width or height is typed here (False: it is the canvas's)."""
        full = dict(autolayout.DEFAULT, **s)
        self.pick("dir", full["dir"])
        self.fields["spread"].setChecked(bool(full.get("spread")))
        vals = {"gap": full["gap"], **{f"pad:{i}": v for i, v in enumerate((list(full["pad"]) + [0] * 4)[:4])}}
        for i in range(2):
            self.pick(f"align:{i}", full["align"][i])
            if f"size:{i}" in self.fields:
                self.pick(f"size:{i}", full["size"][i])
                vals["wh"[i]] = full.get("wh"[i], 0.0)
                self.fields["wh"[i]].setEnabled(sized and full["size"][i] == "fixed")
        for k, v in vals.items():
            if not self.fields[k].hasFocus():
                self.fields[k].show_value(round(float(v), 1))


class LayerFields(_Fields):
    """A layer's own way in the layout it is in."""

    def __init__(self, **kw):
        super().__init__(**kw)
        row = QHBoxLayout()
        for axis in ("w", "h"):
            row.addWidget(QLabel(axis.upper()))
            row.addWidget(self.combo(axis, ways()), 1)
        self.lay.addLayout(row)
        self.lay.addWidget(self.check("absolute", tr("絕對位置")))

    def fill(self, own):
        for axis in ("w", "h"):
            self.pick(axis, "fill" if own.get(axis) == "fill" else "fixed")
        self.fields["absolute"].setChecked(bool(own.get("absolute")))
