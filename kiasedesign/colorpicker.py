"""The colour picker, Lunacy's: a popup from a swatch.

    [■ solid][▤ linear][◎ radial][◴ angular][◇ diamond][▣ image]        [💧][×]
    ┌──────── saturation / value ────────┐
    └────────────────────────────────────┘
    [滴管]  ═════ hue ═════
            ▒▒▒▒ opacity ▒▒▒▒
    [Hex ⌄] [ff8800      ] [100 %]
    [ 建立顏色變數 ]

KiaseCut's own picker (ui/colorpick.py ColorPopup) is a fixed layout (a row of preset colours, the recent ones, the square
with an upright hue strip, alpha, hex) with no fill types, and its hue strip only stands upright (_Field "h"), so this is a
popup of its own (inside the window: cards.Floating). It reuses colorpick._Field for the saturation / value square (it only asks pop.h / s / v / color()) and
colorpick._checker for the opacity slider's checkerboard (WALLS.md #16).

Fill types map onto a built-in asset's fill_type / fill_gtype (assets.PAINT_TYPES, GRADIENT_TYPES): solid, the four gradients
and image. 建立顏色變數 makes a colour of the 全局參數架 (edit.add_rack_param).

A gradient (paint= the target's parameters as assets.at gives them, pre= "fill" / "stroke") shows the 漸變編輯器 under the type
buttons: KiaseCut's colour-stop bar (ui/gradientbar.py: a click adds a stop, a drag moves it, Delete removes it), the selected
stop's place, 反轉, 旋轉 90° and the angle. The square, the sliders and the value field then edit the selected stop. Each change is
paintEdited({asset key: value}) - the stops always written out, the shape (*_ggeo) too once it is turned (assets.gradient_geo:
the plain look as a shape of its own). The canvas's handles (canvas.GradientHandles) move the same shape.
"""
import copy
import math

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QLineEdit, QPushButton, QSpinBox, QToolButton,
                               QVBoxLayout, QWidget)

from kiasecut import assets
from kiasecut.i18n import N_, tr
from kiasecut.ui.colorpick import _checker, _Field
from kiasecut.ui.gradientbar import GradientBar
from kiasecut.ui.inspector import SpinBox

from .cards import Floating, drawn_icon, glyph_icon

TYPES = (("solid", N_("純色"), True), ("linear", N_("線性漸變"), True), ("radial", N_("放射漸變"), True),
         ("angular", N_("角度漸變"), True), ("diamond", N_("菱形漸變"), True), ("image", N_("圖片"), True))
GRADIENTS = ("linear", "radial", "angular", "diamond")
FORMATS = ("Hex", "RGB", "HSL", "HSB")
WIDTH = 248                                     # (the square, the sliders' row and every other row: one width)
DROPPER = 26


class _Slider(QWidget):
    """A flat slider: hue (kind "h") or opacity ("a"), lying."""
    moved = Signal()

    def __init__(self, pop, kind):
        super().__init__()
        self.pop, self.kind = pop, kind
        self.setFixedHeight(12)
        self.setFixedWidth(WIDTH - DROPPER - 6)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, _e):
        p = QPainter(self)
        r = QRectF(self.rect())
        g = QLinearGradient(0, 0, self.width(), 0)
        if self.kind == "h":
            for k in range(7):
                g.setColorAt(k / 6, QColor.fromHsvF(min(k / 6, 0.9999), 1, 1))
            x = self.pop.h
        else:
            _checker(p, r, 4)
            c = self.pop.color()
            g.setColorAt(0, QColor(c.red(), c.green(), c.blue(), 0))
            g.setColorAt(1, QColor(c.red(), c.green(), c.blue(), 255))
            x = self.pop.a
        p.fillRect(r, g)
        p.setRenderHint(QPainter.Antialiasing)
        cx = 6 + x * (self.width() - 12)
        p.setPen(QPen(QColor("#000000"), 2.5))
        p.drawEllipse(QPointF(cx, self.height() / 2), 5, 5)
        p.setPen(QPen(QColor("#ffffff"), 1.5))
        p.drawEllipse(QPointF(cx, self.height() / 2), 5, 5)

    def _at(self, e):
        f = min(max((e.position().x() - 6) / max(1, self.width() - 12), 0.0), 1.0)
        if self.kind == "h":
            self.pop.h = min(f, 0.9999)
        else:
            self.pop.a = f
        self.moved.emit()

    def mousePressEvent(self, e):
        self._at(e)

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton:
            self._at(e)


class StopBar(GradientBar):
    """KiaseCut's colour-stop bar as the picker's: a double click selects a stop (the picker's own square edits it)."""

    def mouseDoubleClickEvent(self, e):
        i = self.marker_at(e.position())
        if i is not None:
            self.sel = i
            self.selected.emit()
            self.update()


def fill_type_of(paint, pre="fill"):
    """The picker's type key of paint parameters (assets.at): solid, linear, radial, angular, diamond or image."""
    kind = paint.get(pre + "_type", "solid")
    if kind == "gradient":
        g = paint.get(pre + "_gtype", "linear")
        return g if g in GRADIENTS else "linear"
    return kind if kind in ("solid", "image") else "solid"


class ColorPicker(Floating):
    """changed(QColor) as it is moved; typeChosen(str) for a fill type; variableRequested(QColor) for 建立顏色變數."""
    changed = Signal(QColor)
    typeChosen = Signal(str)
    variableRequested = Signal(QColor)
    paintEdited = Signal(dict)              # a gradient's parameters changed: {asset key: value}

    def __init__(self, color, anchor, alpha=True, fill_type="solid", types=True, paint=None, pre="fill", size=(100, 100)):
        super().__init__(anchor, "colorpicker")
        self.pre, self.box = pre, size
        self.paint = dict(paint or {})
        self.fill_type = fill_type
        c = QColor(color)
        self.h, self.s, self.v, self.a = max(0.0, c.hsvHueF()), c.hsvSaturationF(), c.valueF(), c.alphaF()
        self.alpha = alpha
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 10)
        self.setFixedWidth(WIDTH + 20 + 2)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(2)
        self.types = {}
        for key, name, works in TYPES:
            b = QToolButton()
            b.setIcon(drawn_icon(key))
            b.setAutoRaise(True)
            b.setCheckable(True)
            b.setChecked(key == fill_type)
            b.setToolTip(tr(name))
            b.setEnabled(works and types)
            b.clicked.connect(lambda _=False, k=key: self._type(k))
            top.addWidget(b)
            self.types[key] = b
        top.addStretch(1)
        drop = QToolButton()
        drop.setIcon(drawn_icon("drop"))
        drop.setAutoRaise(True)
        drop.setToolTip(tr("滴管：從畫面上取一個顏色"))
        drop.clicked.connect(self.start_dropper)
        top.addWidget(drop)
        close = QToolButton()
        close.setIcon(drawn_icon("close"))
        close.setAutoRaise(True)
        close.clicked.connect(self.close)
        top.addWidget(close)
        lay.addLayout(top)
        self.grad = self._gradient_rows()
        lay.addWidget(self.grad)
        self.sv = _Field(self, "sv", QSize(WIDTH, 150))
        self.sv.moved.connect(self._moved)
        lay.addWidget(self.sv)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.dropper = QToolButton()
        self.dropper.setFixedSize(DROPPER, DROPPER)
        self.dropper.setIcon(drawn_icon("drop"))
        self.dropper.setToolTip(tr("滴管"))
        self.dropper.clicked.connect(self.start_dropper)
        row.addWidget(self.dropper)
        bars = QVBoxLayout()
        bars.setSpacing(6)
        self.hue = _Slider(self, "h")
        self.hue.moved.connect(self._moved)
        bars.addWidget(self.hue)
        self.op = _Slider(self, "a")
        self.op.moved.connect(self._moved)
        self.op.setVisible(alpha)
        bars.addWidget(self.op)
        row.addLayout(bars, 1)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.format = QComboBox()
        for f in FORMATS:
            self.format.addItem(f)
        self.format.activated.connect(lambda _i: self._show())
        row.addWidget(self.format)
        self.value = QLineEdit()
        self.value.editingFinished.connect(self._typed)
        row.addWidget(self.value, 1)
        self.pct = QSpinBox()
        self.pct.setRange(0, 100)
        self.pct.setSuffix(" %")
        self.pct.setButtonSymbols(QSpinBox.NoButtons)
        self.pct.setVisible(alpha)
        self.pct.valueChanged.connect(self._pct)
        row.addWidget(self.pct)
        lay.addLayout(row)
        var = QPushButton(tr("建立顏色變數"))
        var.setToolTip(tr("把這個顏色存成全局參數架的顏色變數"))
        var.clicked.connect(lambda: self.variableRequested.emit(self.color()))
        self.variable = var
        lay.addWidget(var)
        self._picking = False
        self.sync(self.paint, fill_type)
        self._show()

    # -- the gradient ----------------------------------------------------------------------------------
    def _gradient_rows(self):
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.bar = StopBar()
        self.bar.setFixedWidth(WIDTH)
        self.bar.selected.connect(self._stop_selected)
        self.bar.changed.connect(lambda st: self._stops_edited(st))
        lay.addWidget(self.bar)
        row = QHBoxLayout()
        row.setSpacing(3)
        self.place = SpinBox()
        self.place.set_limits(0, 100)
        self.place.setDecimals(1)
        self.place.setSuffix(" %")
        self.place.setButtonSymbols(QSpinBox.NoButtons)
        self.place.setToolTip(tr("選取的色標的位置"))
        self.place.edited.connect(self._place_typed)
        row.addWidget(self.place)
        rm = QToolButton()
        rm.setIcon(drawn_icon("trash"))
        rm.setAutoRaise(True)
        rm.setToolTip(tr("刪除選取的色標"))
        rm.clicked.connect(self.bar.remove)
        row.addWidget(rm)
        row.addStretch(1)
        for name, tip, slot in (("⇄", N_("反轉漸變"), self.reverse), ("↻", N_("旋轉 90°"), lambda: self.turn(90))):
            b = QToolButton()
            b.setIcon(glyph_icon(name))
            b.setAutoRaise(True)
            b.setToolTip(tr(tip))
            b.clicked.connect(slot)
            row.addWidget(b)
        self.angle = SpinBox()
        self.angle.set_limits(-360, 360)
        self.angle.setDecimals(1)
        self.angle.setSuffix("°")
        self.angle.setButtonSymbols(QSpinBox.NoButtons)
        self.angle.setToolTip(tr("漸變的角度"))
        self.angle.edited.connect(lambda v: self.turn(v - self.current_angle()))
        row.addWidget(self.angle)
        lay.addLayout(row)
        return box

    def gradient_on(self):
        return self.fill_type in GRADIENTS

    def sync(self, paint, fill_type=None):
        """The target's parameters as they are now (after an edit, an undo, a drag of the canvas's handles)."""
        self.paint = dict(paint or {})
        if fill_type is not None:
            self.fill_type = fill_type
            for k, b in self.types.items():
                b.setChecked(k == fill_type)
        on = self.gradient_on()
        self.grad.setVisible(on)
        if not on:
            return
        _g, _geo, stops = self.gradient()
        self.bar.set_stops([[float(x), assets.to_rgba(c)] for x, c in stops])
        c = self.color()
        if any(abs(a - b) > 0.002 for a, b in zip(self.bar.stops[self.bar.sel][1], (c.redF(), c.greenF(), c.blueF(), c.alphaF()))):
            self._stop_selected()                        # (the selected stop is another colour than the square shows)
        elif not self.place.hasFocus():
            self.place.show_value(round(self.bar.stops[self.bar.sel][0] * 100, 1))
        if not self.angle.hasFocus():
            self.angle.show_value(round(self.current_angle(), 1))
        self.adjustSize()

    def gradient(self):
        """(type, shape, stops) of the gradient now (assets.gradient_geo)."""
        return assets.gradient_geo(self.paint, self.pre, *self.box)

    def current_angle(self):
        _g, geo, _st = self.gradient()
        return assets.geo_angle(geo, *self.box)

    def _stop_selected(self):
        if not self.gradient_on() or not self.bar.stops:
            return
        x, c = self.bar.stops[self.bar.sel]
        q = QColor.fromRgbF(*[min(1.0, max(0.0, v)) for v in c])
        self.h = q.hsvHueF() if q.hsvHueF() >= 0 else self.h          # (a grey keeps the hue it had)
        self.s, self.v, self.a = q.hsvSaturationF(), q.valueF(), q.alphaF()
        if not self.place.hasFocus():
            self.place.show_value(round(x * 100, 1))
        self.sv._img = None
        self._show()
        self.sv.update()
        self.hue.update()
        self.op.update()

    def _place_typed(self, v):
        if abs(self.bar.stops[self.bar.sel][0] * 100 - v) > 0.05:
            self.bar.move_selected(v)

    def _stops_edited(self, stops, more=None):
        st = [[round(float(x), 4), [round(v, 4) for v in c]] for x, c in stops]
        out = {self.pre + "_stops": st, ("color" if self.pre == "fill" else "stroke_color"): st[0][1]}
        out.update(more or {})
        self.paint.update(out)
        self.paintEdited.emit(out)

    def reverse(self):
        self.bar.reverse()

    def turn(self, by):
        """The gradient turned by `by` °: its shape written out (assets.turn_geo)."""
        gtype, geo, stops = self.gradient()
        new = assets.turn_geo(geo, assets.geo_angle(geo, *self.box) + by, *self.box, gtype)
        angle = round(assets.geo_angle(new, *self.box), 4)
        self._stops_edited([[x, assets.to_rgba(c)] for x, c in stops],
                           {self.pre + "_ggeo": [round(v, 6) for v in new], self.pre + "_angle": angle})
        if not self.angle.hasFocus():
            self.angle.show_value(round(angle, 1))

    # -- the colour ------------------------------------------------------------------------------------
    def color(self):
        c = QColor.fromHsvF(self.h, self.s, self.v)
        c.setAlphaF(self.a if self.alpha else 1.0)
        return c

    def set_color(self, c):
        c = QColor(c)
        self.h, self.s, self.v = max(0.0, c.hsvHueF()), c.hsvSaturationF(), c.valueF()
        if self.alpha:
            self.a = c.alphaF()
        self._moved()

    def _moved(self):
        self.sv._img = None if self.sv._img_h != self.h else self.sv._img
        self._show()
        self.sv.update()
        self.hue.update()
        self.op.update()
        if self.gradient_on():                           # (the selected stop's colour)
            c = self.color()
            self.bar.stops[self.bar.sel][1] = [c.redF(), c.greenF(), c.blueF(), c.alphaF()]
            self.bar.update()
            self._stops_edited(self.bar.stops)
            return
        self.changed.emit(self.color())

    def _show(self):
        c = self.color()
        f = self.format.currentText()
        text = {"Hex": c.name()[1:], "RGB": f"{c.red()}, {c.green()}, {c.blue()}",
                "HSL": f"{max(0, c.hslHue())}, {round(c.hslSaturationF() * 100)}%, {round(c.lightnessF() * 100)}%",
                "HSB": f"{max(0, c.hsvHue())}, {round(c.hsvSaturationF() * 100)}%, {round(c.valueF() * 100)}%"}[f]
        if not self.value.hasFocus():
            self.value.setText(text)
        self.pct.blockSignals(True)
        self.pct.setValue(round(self.a * 100))
        self.pct.blockSignals(False)

    def _typed(self):
        t = self.value.text().strip()
        f = self.format.currentText()
        try:
            if f == "Hex":
                c = QColor("#" + t.lstrip("#"))
            else:
                n = [float(x.strip().rstrip("%")) for x in t.split(",")]
                c = (QColor(*[round(v) for v in n[:3]]) if f == "RGB" else
                     QColor.fromHslF(n[0] / 360, n[1] / 100, n[2] / 100) if f == "HSL" else
                     QColor.fromHsvF(n[0] / 360, n[1] / 100, n[2] / 100))
        except (ValueError, IndexError):
            return
        if c.isValid():
            c.setAlphaF(self.a)
            self.set_color(c)

    def _pct(self, v):
        self.a = v / 100
        self._moved()

    def _type(self, key):
        for k, b in self.types.items():
            b.setChecked(k == key)
        self.fill_type = key
        self.typeChosen.emit(key)

    # -- 滴管 ------------------------------------------------------------------------------------------
    def start_dropper(self):
        """Take a colour from the window: the next click anywhere in it (Esc: none)."""
        win = self.parentWidget()
        self._shot = win.grab().toImage()
        self._win = win
        self._picking = self._paused = True
        self.hide()
        QApplication.setOverrideCursor(QCursor(Qt.CrossCursor))

    def pick_at(self, global_pos):
        """The colour under global_pos in the window's picture (the dropper's click)."""
        p = self._win.mapFromGlobal(global_pos)
        dpr = self._shot.devicePixelRatio()
        x, y = round(p.x() * dpr), round(p.y() * dpr)
        if 0 <= x < self._shot.width() and 0 <= y < self._shot.height():
            c = QColor(self._shot.pixel(x, y))
            c.setAlphaF(self.a)
            self.set_color(c)

    def _end_dropper(self):
        self._picking = self._paused = False
        QApplication.restoreOverrideCursor()
        self.show()

    def eventFilter(self, obj, e):
        if getattr(self, "_picking", False) and e.type() == QEvent.MouseButtonPress:
            if e.button() == Qt.LeftButton:
                self.pick_at(e.globalPosition().toPoint())
            self._end_dropper()
            return True
        if getattr(self, "_picking", False) and e.type() == QEvent.KeyPress and e.key() == Qt.Key_Escape:
            self._end_dropper()
            return True
        return super().eventFilter(obj, e)


def popup(anchor, color, beside=None, **kw):
    """A ColorPicker for the widget anchor (a swatch), shown; returns it. beside: a widget (the right panel) it opens to the
    left of, never over (Lunacy's way), its top level with the anchor's; it is kept inside the window (shifted up when it
    would run past the bottom, to the anchor's right when there is no room on the left)."""
    pick = ColorPicker(color, anchor, **kw)
    pick.adjustSize()
    pick.place_beside(anchor, beside)
    return pick
