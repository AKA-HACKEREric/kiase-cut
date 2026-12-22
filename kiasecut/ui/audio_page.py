"""The 聲音 page: the whole window given to the sound, with the mixer at its heart.

    [ transport                                                    ]
    [ timeline (waveforms)              | small preview            ]
    [                                   | the chain of what is     ]
    [                                   | selected, its settings   ]
    [ strip | strip | ... bus | ... + | Master | spectrum          ]

It lies over the editor's panels (they stay as they were underneath) and borrows the editor's
timeline while it is open. What it edits goes through the editor's undo history
(soundedit.py); a value being dragged is heard at once and written when it is let go.
"""
import json
import math
import os

import numpy as np
import shiboken6
from PySide6.QtCore import QEvent, QMimeData, QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QDrag, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QApplication, QColorDialog, QInputDialog, QMessageBox, QScrollArea, QSizePolicy, QSlider, QSplitter,
                               QDialog, QDialogButtonBox, QToolButton, QVBoxLayout, QWidget)

from .. import layouts, theme
from .. import curves, dsp, edit, project, rack, shortcuts, soundauto, soundedit, soundfx, soundnodes, soundnumbers, userlib
from ..i18n import N_, tr
from . import icons, inplace, linkmark, look, sound_follow
from .mixer_routing import BAND, Cables, Knob
from .sound_library import SFXLIB_MIME, SoundLibrary, entries_from
from .sound_node_editor import SoundNodeEditor
from .sound_visuals import BAND_COLORS, Dynamics, Response, Spectrum
from .inspector import SpinBox
from .docks import H, V, Group, Panels, Spec, Split
from .effects_panel import Grip
from .menukeys import Menu
from .screentick import ScreenTimer
from .meter import FADER_HI, FADER_LO, Bars, Fader, to_db
from .preview import paint_locked

US = 1_000_000
RATE = 48000
STRIP_W = 104
KIND_COLOR = {"track": "#3f8a5a", "bus": "#3f6fa8", "master": "#a8473f", "clip": "#b3702f"}
STRIP_COLORS = ((N_("紅"), "#b5433c"), (N_("橙"), "#c2762c"), (N_("黃"), "#c9b23a"), (N_("綠"), "#3f8a5a"), (N_("青"), "#2f8f95"),
                (N_("藍"), "#3f6fa8"), (N_("紫"), "#7255a8"), (N_("粉紅"), "#a84f83"), (N_("灰"), "#66666e"))
SLIDER_STEPS = 1000


def lin_db(g):
    return max(FADER_LO, min(FADER_HI, to_db(g)))


def db_lin(db):
    return 0.0 if db <= FADER_LO else 10 ** (db / 20)


def db_text(db):
    return "-∞" if db <= FADER_LO else f"{db:+.1f}"


def slider_pos(p, v):
    """Where value v of parameter p sits on its slider (0 ... SLIDER_STEPS)."""
    lo, hi = p["min"], p["max"]
    if p.get("log") and lo > 0:
        f = math.log(max(v, lo) / lo) / math.log(hi / lo)
    else:
        f = (v - lo) / (hi - lo)
    return round(min(1.0, max(0.0, f)) * SLIDER_STEPS)


def slider_value(p, pos):
    lo, hi, f = p["min"], p["max"], pos / SLIDER_STEPS
    if p.get("log") and lo > 0:
        return lo * (hi / lo) ** f
    return lo + (hi - lo) * f


def decimals(p):
    span = p["max"] - p["min"]
    return 0 if span >= 1000 else 1 if span >= 50 else 2


class ParamSlider(QSlider):
    """The wheel never moves it; a double click puts the default back."""

    def __init__(self, reset):
        super().__init__(Qt.Horizontal)
        self.reset = reset
        self.setFocusPolicy(Qt.NoFocus)

    def wheelEvent(self, e):
        e.ignore()

    def mouseDoubleClickEvent(self, e):
        self.reset()


def small_button(text, tip="", checkable=False, width=22):
    b = QPushButton(text)
    b.setToolTip(tip)
    b.setCheckable(checkable)
    b.setFocusPolicy(Qt.NoFocus)
    if width:
        b.setFixedWidth(width)
    b.setStyleSheet("QPushButton { padding: 1px 3px; }")
    return b


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def _moves(e):
    """Whether an effect's (or node's) numbers change with the playhead: keyframed, or following global parameters."""
    return bool(e.get("expr")) or any(curves.is_animated(v) for v in (e.get("params") or {}).values())


def effect_menu(parent, chosen):
    """新增效果's menu, by category; chosen(kind)."""
    menu = Menu(parent)
    menu.addAction(tr("{name}（用節點組合）").format(name=tr(soundfx.GRAPH_TITLE)), lambda: chosen(soundfx.GRAPH))
    menu.addSeparator()
    for title, kinds in soundfx.CATEGORIES:
        sub = menu.addMenu(tr(title))
        for kind in kinds:
            sub.addAction(tr(soundfx.EFFECTS[kind]["title"]), lambda kind=kind: chosen(kind))
    return menu


def effect_title(e):
    """What an effect is called on screen: a name the user gave it stays as written."""
    if e.get("effect") == soundfx.GRAPH and e.get("name"):
        return e["name"]
    return tr(soundfx.title(e))


# -- one effect in the chain panel ----------------------------------------------------------------
def file_text(path):
    """What a button that picks a sound effect's file says."""
    if not path:
        return tr("選擇檔案…")
    name = os.path.basename(path)
    return name if os.path.exists(path) else tr("{name}（找不到）").format(name=name)


def ask_sound_file(parent, was=""):
    """A sound file the user picks (a 捲積混響's impulse response), or ""."""
    from PySide6.QtWidgets import QFileDialog
    start = os.path.dirname(was) if was else ""
    path, _ = QFileDialog.getOpenFileName(parent, tr("選擇脈衝響應檔"), start,
                                          tr("聲音檔 (*.wav *.flac *.aif *.aiff *.mp3 *.ogg *.m4a *.opus);;所有檔案 (*)"))
    return path


class PanBar(QWidget):
    """聲像 to drag, under its number: from the middle to where it is. A double click puts it back in the middle."""
    live = Signal(float)                    # -100 ... 100, while dragging
    done = Signal(float)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(12)
        self.setCursor(Qt.SizeHorCursor)
        self.setToolTip(tr("左右拖曳調整聲像；按兩下回到中間"))
        self.value, self.held, self.was = 0.0, False, 0.0

    def show_value(self, v):
        if v != self.value and not self.held:
            self.value = v
            self.update()

    def _at(self, x):
        v = round(min(100.0, max(-100.0, (x - 4) / max(1, self.width() - 8) * 200 - 100)))
        return 0.0 if abs(v) <= 3 else float(v)          # (the middle holds on to it)

    def _go(self, v):
        if v != self.value:
            self.value = v
            self.update()
            self.live.emit(v)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.held, self.was = True, self.value
            self._go(self._at(e.position().x()))
        e.accept()

    def mouseMoveEvent(self, e):
        if self.held:
            self._go(self._at(e.position().x()))

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.held:
            self.held = False
            self.done.emit(self.value)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.held, self.value = False, 0.0
            self.update()
            self.done.emit(0.0)

    def paintEvent(self, _e):
        p = QPainter(self)
        w, mid = self.width() - 8, self.height() / 2
        p.fillRect(QRectF(4, mid - 1.5, w, 3), theme.q("raised"))
        x = 4 + (self.value + 100) / 200 * w
        centre = 4 + w / 2
        p.fillRect(QRectF(min(x, centre), mid - 1.5, abs(x - centre), 3), QColor("#7db4ff"))
        p.fillRect(QRectF(x - 2, mid - 5, 4, 10), theme.q("text"))


def key_mark(held, t):
    """What a ◆ button of a sound parameter reads at time t: a key there, keys elsewhere, none."""
    return "◇" if not curves.is_animated(held) else "◆" if edit.key_at(held, t) is not None else "◈"


class EffectBox(QFrame):
    def __init__(self, page, effect, index, count):
        super().__init__()
        self.page, self.eid, self.kind = page, effect["id"], effect["effect"]
        self.spec = soundfx.EFFECTS.get(self.kind)
        self.pid = self.eid                     # what its parameters are edited under ("<effect>/<node>" for a graph's own)
        if self.kind == soundfx.GRAPH:
            node_id = soundedit.params_node(effect.get("graph") or {})
            if node_id is not None:
                self.pid = f"{self.eid}/{node_id}"
                self.spec = {"params": page.visible_params(effect)}
        self.rows = {}                          # param name -> (spin, slider, key button)
        self.choices = {}                       # param name -> its check box or combo
        self.visual = None                      # what is drawn above the parameters
        self.setFrameShape(QFrame.StyledPanel)
        lay = QVBoxLayout(self)
        head = QHBoxLayout()
        grip = Grip(lambda: page.chain.drag_mime(self.eid))
        grip.setToolTip(tr("拖曳：在清單裡調整順序"))
        head.addWidget(grip)
        fold = QToolButton()
        fold.setAutoRaise(True)
        fold.setArrowType(Qt.RightArrow if self.eid in page.folded else Qt.DownArrow)
        fold.setToolTip(tr("摺疊／展開這個效果的屬性"))
        fold.clicked.connect(lambda: page.fold(self.eid))
        head.addWidget(fold)
        self.on = QCheckBox(effect_title(effect))
        self.on.setFocusPolicy(Qt.NoFocus)
        self.on.setToolTip(tr("開／關這個效果"))
        self.on.clicked.connect(lambda on: page.edit("啟用聲音效果" if on else "停用聲音效果",
                                                     soundedit.set_enabled, self.eid, on, page.time()))
        head.addWidget(self.on, 1)
        self.on_key = small_button("◇", tr("在播放頭加上 / 移除關鍵幀"))
        self.on_key.clicked.connect(self.toggle_switch)
        head.addWidget(self.on_key)
        for text, tip, to, ok in (("↑", N_("往前（先套用）"), index - 1, index > 0), ("↓", N_("往後"), index + 1, index < count - 1)):
            b = QPushButton(text)
            b.setFixedWidth(28)
            b.setToolTip(tr(tip))
            b.setFocusPolicy(Qt.NoFocus)
            b.setEnabled(ok)
            b.clicked.connect(lambda _c=False, to=to: page.edit("調整聲音效果順序", soundedit.move_effect, self.eid, to))
            head.addWidget(b)
        x = QPushButton("✕")
        x.setFixedWidth(28)
        x.setToolTip(tr("移除這個效果"))
        x.setFocusPolicy(Qt.NoFocus)
        x.clicked.connect(lambda: page.edit("移除聲音效果", soundedit.remove_effect, self.eid))
        head.addWidget(x)
        lay.addLayout(head)
        if self.kind == soundfx.GRAPH:
            if self.eid not in page.folded:
                b = QPushButton(tr("編輯節點圖"))
                b.setFocusPolicy(Qt.NoFocus)
                b.clicked.connect(lambda: page.open_graph(self.eid))
                lay.addWidget(b)
            if self.spec is None or self.eid in page.folded:
                return
        if self.spec is None:
            lay.addWidget(QLabel(tr("這個版本沒有這個效果")))
            return
        if self.eid in page.folded:
            return
        visual = self.spec.get("visual") if self.kind != soundfx.GRAPH else None
        if visual in ("eq", "response"):
            self.visual = Response(self.kind, 210 if visual == "eq" else 130)
            self.visual.band = page.bands.get(self.eid, 1)
            self.visual.live.connect(self.drawn_live)
            self.visual.done.connect(self.drawn_done)
            self.visual.bandPicked.connect(lambda i: page.pick_band(self.eid, i))
            lay.addWidget(self.visual)
        elif visual == "dynamics":
            self.visual = Dynamics(self.kind)
            self.visual.live.connect(self.drawn_live)
            self.visual.done.connect(self.drawn_done)
            lay.addWidget(self.visual)
        elif visual == "spectrum":
            self.visual = Spectrum(150)
            lay.addWidget(self.visual)
        if visual == "eq":
            bands = QHBoxLayout()
            bands.setSpacing(2)
            self.band_buttons = []
            for i in range(1, soundfx.EQ_BANDS + 1):
                b = small_button(str(i), tr("頻段 {n}").format(n=i), width=0)
                b.clicked.connect(lambda _c=False, i=i: page.pick_band(self.eid, i))
                bands.addWidget(b)
                self.band_buttons.append(b)
            lay.addLayout(bands)
        self.side = None
        if self.spec.get("side"):
            row = QHBoxLayout()
            row.addWidget(QLabel(tr("側鏈來源")))
            self.side = QComboBox()
            self.side.setFocusPolicy(Qt.NoFocus)
            self.side.setToolTip(tr("偵測哪裡的音量（例如：選人聲，讓這裡在人聲出現時壓低）"))
            self.side.activated.connect(lambda i: page.edit("側鏈來源", soundedit.set_side, self.eid,
                                                            self.side.itemData(i)))
            row.addWidget(self.side, 1)
            lay.addLayout(row)
        grid = QGridLayout()
        grid.setHorizontalSpacing(5)
        grid.setVerticalSpacing(2)
        for r, p in enumerate(page.visible_params(effect)):
            name = p["name"]
            label = QLabel(tr(p["label"]))
            grid.addWidget(label, r, 0)
            if p.get("choices"):
                if p["choices"] == ["關", "開"]:
                    box = QCheckBox()
                    box.clicked.connect(lambda on, name=name: self.choose(name, int(on)))
                else:
                    box = QComboBox()
                    box.addItems([tr(c) for c in p["choices"]])      # (the choice is stored as its number)
                    box.activated.connect(lambda i, name=name: self.choose(name, i))
                box.setFocusPolicy(Qt.NoFocus)
                grid.addWidget(box, r, 1, 1, 2)
                self.choices[name] = box
                continue
            slider = ParamSlider(lambda name=name: page.edit("重設參數", soundedit.reset_param, self.pid, name))
            slider.setRange(0, SLIDER_STEPS)
            slider.sliderMoved.connect(lambda v, p=p: self.dragged(p, slider_value(p, v)))
            slider.sliderReleased.connect(lambda p=p, s=slider: page.win.sound_auto.done() or self.write(p, slider_value(p, s.value())))
            grid.addWidget(slider, r, 1)
            spin = SpinBox()
            spin.setDecimals(decimals(p))
            spin.setSingleStep(10 ** -decimals(p) if decimals(p) else max(1.0, (p["max"] - p["min"]) / 1000))
            spin.set_limits(p["min"], p["max"], p["min"], p["max"])
            if p["unit"]:
                spin.setSuffix(" " + p["unit"])
            spin.setFixedWidth(92)
            spin.edited.connect(lambda v, p=p: self.write(p, v))
            grid.addWidget(spin, r, 2)
            key = small_button("◇", tr("在播放頭加上 / 移除關鍵幀"))
            key.clicked.connect(lambda _c=False, name=name: self.toggle_key(name))
            grid.addWidget(key, r, 3)
            self.rows[name] = (spin, slider, key)
            for w in (label, slider, spin, spin.lineEdit()):
                w.setContextMenuPolicy(Qt.CustomContextMenu)
                w.customContextMenuRequested.connect(lambda at, w=w, p=p: self.param_menu(p, w.mapToGlobal(at)))
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)
        path = soundfx.file_shown(effect)
        if path is not None:                        # (a 捲積混響's own impulse response)
            row = QHBoxLayout()
            row.addWidget(QLabel(tr("檔案")))
            pick = QPushButton(file_text(path))
            pick.setFocusPolicy(Qt.NoFocus)
            pick.setToolTip(path or tr("選擇聲音檔"))
            pick.clicked.connect(lambda: self.choose_file(path))
            row.addWidget(pick, 1)
            lay.addLayout(row)

    def toggle_switch(self):
        """The ◆ of 啟用."""
        page = self.page
        if page.time() is None:
            return
        lane, auto = (*page.target, "on:" + self.eid), page.win.sound_auto
        first = not auto.keyed(lane)
        page.edit("聲音效果開關關鍵幀", soundedit.toggle_enabled_key, self.eid, page.time())
        if first:
            auto.opened(lane)

    def choose_file(self, was):
        path = ask_sound_file(self, was)
        if path:
            self.page.edit("脈衝響應檔", soundedit.set_file, self.pid, path)

    def param_menu(self, p, at):
        menu = Menu(self)
        page = self.page
        menu.addAction(tr("重設為預設值"), lambda: page.edit("重設參數", soundedit.reset_param, self.pid, p["name"]))
        if page.time() is not None:
            menu.addAction(tr("加上 / 移除關鍵幀"), lambda: self.toggle_key(p["name"]))
        lane = page.lane(self.pid, p["name"])
        if lane is not None:
            menu.addAction(tr("在時間線顯示自動化線"), lambda: page.win.timeline.auto.show([lane]))
        sound_follow.add_items(menu, page, page.target, self.pid, p, page.time())
        menu.exec(at)

    def choose(self, name, value):
        self.page.edit("調整聲音效果", soundedit.set_param, self.pid, name, value, self.page.time())

    def spec_of(self, name):
        return next(p for p in self.spec["params"] if p["name"] == name)

    def toggle_key(self, name):
        t = self.page.time()
        if t is None:
            return
        lane, auto = self.page.lane(self.pid, name), self.page.win.sound_auto
        first = lane is not None and not auto.keyed(lane)
        self.page.edit("聲音參數關鍵幀", soundedit.toggle_key, self.pid, name, t)
        if first:
            auto.opened(lane)

    def drawn_live(self, values):
        """What is drawn over the parameters is dragged: {parameter: value}."""
        page = self.page
        if not page.feed_params(self.eid, values):
            page.live(soundedit.set_params, self.eid, values, page.time())

    def drawn_done(self, values):
        page = self.page
        if not page.win.sound_auto.done():
            page.edit("調整聲音效果", soundedit.set_params, self.eid, values, page.time())

    def dragged(self, p, v):
        spin = self.rows[p["name"]][0]
        spin.show_value(v)
        if self.page.feed_params(self.pid, {p["name"]: v}):
            return
        self.page.live(soundedit.set_param, self.pid, p["name"], v, self.page.time())

    def write(self, p, v):
        self.page.edit("調整聲音效果", soundedit.set_param, self.pid, p["name"], v, self.page.time(),
                       merge=("sfx", self.pid, p["name"]))

    def show_effect(self, effect):
        switch, now = effect.get("enabled", True), self.page.time() or 0
        self.on.setChecked(curves.on(switch, now))
        self.on_key.setText(key_mark(switch, now))
        if self.spec is None or any(slider.isSliderDown() for _, slider, _ in self.rows.values()):
            return
        graph = self.kind == soundfx.GRAPH
        if graph:                               # (a graph's own parameters are its 參數輸入 node's numbers)
            effect = effect["graph"]["nodes"][self.pid.partition("/")[2]]
        t = self.page.time()
        names = rack.values(self.page.win.view(), self.page.level_time()) if effect.get("expr") else None
        values = soundnumbers.own_values(effect, t or 0, names) if graph else \
            soundfx.values(effect, t or 0, names) if self.spec["params"] else {}
        if isinstance(self.visual, (Response, Dynamics)):
            self.visual.set_values(values)
        if getattr(self, "side", None) is not None:
            entries = [("", tr("自己"))] + soundedit.side_sources(self.page.level(), self.page.target)
            if [self.side.itemData(i) for i in range(self.side.count())] != [i for i, _ in entries] or \
                    [self.side.itemText(i) for i in range(self.side.count())] != [n for _, n in entries]:
                self.side.clear()
                for ident, name in entries:
                    self.side.addItem(name, ident)
            chosen = (effect.get("side") or {}).get("id") or ""
            self.side.setCurrentIndex(max(0, self.side.findData(chosen)))
        if self.spec.get("visual") == "eq" and self.eid not in self.page.folded:
            band = self.page.bands.get(self.eid, 1)
            for i, b in enumerate(self.band_buttons, 1):
                look.set_sheet(b, f"QPushButton {{ padding: 1px; border: 2px solid {'#ffffff' if i == band else 'transparent'}; "
                                f"background: {BAND_COLORS[i - 1] if values[f'o{i}'] > 0.5 else theme.hex('raised')}; "
                                f"color: {'#000000' if values[f'o{i}'] > 0.5 else theme.hex('text_muted')}; }}")
        for name, box in self.choices.items():
            if isinstance(box, QCheckBox):
                box.setChecked(values[name] > 0.5)
            else:
                box.setCurrentIndex(int(round(values[name])))
        for name, (spin, slider, key) in self.rows.items():
            p = self.spec_of(name)
            held = (effect.get("params") or {}).get(name, p["default"])
            v = curves.value(held, t or 0)
            if not spin.editing:
                spin.show_value(v)
            slider.blockSignals(True)
            slider.setValue(slider_pos(p, v))
            slider.blockSignals(False)
            bound = (effect.get("expr") or {}).get(name)
            linkmark.mark(spin, sound_follow.said(bound) if bound else "")
            key.setText(key_mark(held, t or 0))


# -- the chain of what is selected ----------------------------------------------------------------
class ChainPanel(QWidget):
    def __init__(self, page):
        super().__init__()
        self.setAcceptDrops(True)
        self.drop_line = QFrame(self)
        self.drop_line.setStyleSheet(theme.sheet("background: @accent;"))
        self.drop_line.hide()
        self.page = page
        self.boxes = {}
        self.shape = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(8, 4, 8, 4)
        self.title = QLabel("")
        self.title.setObjectName("crumb")
        head.addWidget(self.title, 1)
        self.add = QPushButton(tr("＋ 新增效果"))
        self.add.setFocusPolicy(Qt.NoFocus)
        self.add.clicked.connect(lambda: effect_menu(self, page.add_effect).exec(
            self.add.mapToGlobal(self.add.rect().bottomLeft())))
        self.presets = QPushButton(tr("預設", "preset"))
        self.presets.setFocusPolicy(Qt.NoFocus)
        self.presets.clicked.connect(lambda: page.preset_menu(self.presets.mapToGlobal(self.presets.rect().bottomLeft())))
        self.to_nodes = QPushButton(tr("合併成節點…"))
        self.to_nodes.setToolTip(tr("把這條的幾個效果合併成一個節點效果（會問你要合併哪些）"))
        self.to_nodes.setFocusPolicy(Qt.NoFocus)
        self.to_nodes.clicked.connect(page.chain_to_nodes)
        head.addWidget(self.to_nodes)
        head.addWidget(self.presets)
        head.addWidget(self.add)
        lay.addLayout(head)
        self.warning = QLabel("")
        self.warning.setWordWrap(True)
        self.warning.setStyleSheet("color: #e0a03a; padding: 2px 8px;")
        self.warning.hide()
        lay.addWidget(self.warning)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        self.list = QVBoxLayout(inner)
        self.list.setContentsMargins(6, 2, 6, 6)
        self.list.setSpacing(4)
        scroll.setWidget(inner)
        lay.addWidget(scroll, 1)

    def refresh(self):
        page = self.page
        target = page.target
        level = page.level()
        entries = soundedit.chain(level, target) if target else []
        self.add.setEnabled(target is not None)
        self.presets.setEnabled(target is not None)
        self.to_nodes.setVisible(any(e.get("effect") in soundfx.EFFECTS for e in entries))
        self.title.setText(page.target_name(target))
        why = dsp.error()
        self.warning.setVisible(bool(why))
        if why:
            self.warning.setText(tr("聲音效果函式庫無法使用，效果不會作用：{why}").format(why=why.splitlines()[0]))
        shape = (target, tuple((e["id"], e.get("effect"), e["id"] in page.folded,
                                tuple((p["name"], p["label"], p["min"], p["max"]) for p in page.visible_params(e)),
                                soundfx.file_shown(e))
                     for e in entries))
        dragging = any(getattr(b.visual, "drag", None) is not None for b in self.boxes.values())
        if shape != self.shape and not dragging:   # (rebuilt only when it changes shape: a value being dragged keeps its widget)
            self.shape = shape
            clear_layout(self.list)
            self.boxes = {}
            for i, e in enumerate(entries):
                self.boxes[e["id"]] = box = EffectBox(page, e, i, len(entries))
                self.list.addWidget(box)
            if target and not entries:
                note = QLabel(tr("沒有效果"))
                note.setObjectName("viewer")
                note.setAlignment(Qt.AlignCenter)
                self.list.addWidget(note)
            self.list.addStretch()
        for e in entries:
            if e["id"] in self.boxes:
                self.boxes[e["id"]].show_effect(e)

    def drag_mime(self, eid):
        """The effect as a drag: where it is (target kind | id | effect id) - the chain moves it, a mixer strip takes a copy."""
        md = QMimeData()
        kind, ident = self.page.target
        md.setData(SFX_MIME, f"{kind}|{ident}|{eid}".encode("utf-8"))
        return md

    def _drop_index(self, y):
        """(place in the chain, the line's y in panel coordinates) for a drop at y."""
        boxes = list(self.boxes.values())
        for i, b in enumerate(boxes):
            top = b.mapTo(self, QPoint(0, 0)).y()
            if y < top + b.height() / 2:
                return i, top - 3
        if boxes:
            last = boxes[-1]
            return len(boxes), last.mapTo(self, QPoint(0, 0)).y() + last.height() + 1
        return 0, 0

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(SFXLIB_MIME):
            e.acceptProposedAction()
        elif e.mimeData().hasFormat(SFX_MIME):
            e.acceptProposedAction()
            self.dragMoveEvent(e)
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(SFXLIB_MIME):
            e.acceptProposedAction()
            return
        if not e.mimeData().hasFormat(SFX_MIME):
            e.ignore()
            return
        _i, y = self._drop_index(e.position().y())
        self.drop_line.setGeometry(0, max(0, y), self.width(), 3)
        self.drop_line.show()
        self.drop_line.raise_()
        e.acceptProposedAction()

    def dragLeaveEvent(self, _e):
        self.drop_line.hide()

    def dropEvent(self, e):
        self.drop_line.hide()
        if e.mimeData().hasFormat(SFXLIB_MIME):             # from the 效果庫: added to the end
            e.acceptProposedAction()
            self.page.apply_entries(entries_from(e.mimeData()))
            return
        if not e.mimeData().hasFormat(SFX_MIME):
            e.ignore()
            return
        kind, ident, eid = bytes(e.mimeData().data(SFX_MIME)).decode("utf-8").split("|", 2)
        ids = list(self.boxes)
        if (kind, ident) != self.page.target or eid not in ids:      # (another strip's effect: copied here)
            if self.page.target is not None and (kind, ident) != self.page.target:
                e.acceptProposedAction()
                self.page.edit("複製聲音效果", soundedit.copy_effect, (kind, ident), eid,
                               self._drop_index(e.position().y())[0])
                return
            e.ignore()
            return
        i, _y = self._drop_index(e.position().y())
        e.acceptProposedAction()
        was = ids.index(eid)
        to = i - 1 if i > was else i                  # (the line is drawn before the box that is there now)
        if to != was:
            self.page.edit("調整聲音效果順序", soundedit.move_effect, eid, to)

    def drawn(self):
        """The boxes that draw their effect's sound: {effect id: widget}."""
        return {i: b.visual for i, b in self.boxes.items() if b.visual is not None}


# -- one channel of the mixer ------------------------------------------------------------------------
SFX_MIME = "application/x-kiasecut-sfx"       # an effect dragged to another place in its chain: its id (a strip's: target kind | id | effect id)


class SlotButton(QPushButton):
    """An effect's slot in a strip: a click picks it, a drag moves it in the strip (as the chain panel's ⠿)."""

    def __init__(self, text, mime):
        super().__init__(text)
        self.mime, self.press = mime, None

    def mousePressEvent(self, e):
        self.press = e.position().toPoint() if e.button() == Qt.LeftButton else None
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.press is not None and (e.position().toPoint() - self.press).manhattanLength() >= QApplication.startDragDistance():
            self.press = None
            self.setDown(False)
            drag = QDrag(self)
            drag.setMimeData(self.mime())
            drag.setPixmap(self.grab())
            drag.setHotSpot(e.position().toPoint())
            drag.exec(Qt.MoveAction)
            return
        super().mouseMoveEvent(e)


class SlotsBox(QWidget):
    """The slots of a strip, a place for them to be dropped in: moved(effect id, place) when one is."""

    def __init__(self, strip):
        super().__init__()
        self.strip = strip
        self.setAcceptDrops(True)
        self.line = QFrame(self)
        self.line.setStyleSheet(theme.sheet("background: @accent;"))
        self.line.hide()

    def _place(self, y):
        rows = [self.strip.slots.itemAt(i).widget() for i in range(self.strip.slots.count())]
        rows = [w for w in rows if w is not None and w.property("slot")]
        for i, w in enumerate(rows):
            if y < w.y() + w.height() / 2:
                return i, w.y() - 1
        return len(rows), (rows[-1].y() + rows[-1].height()) if rows else 0

    def _mine(self, e):
        return self.strip.takes_drop(e)

    def dragEnterEvent(self, e):
        if self._mine(e):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if not self._mine(e):
            e.ignore()
            return
        self.show_line(e.position().y())
        e.acceptProposedAction()

    def show_line(self, y):
        _i, at = self._place(y)
        self.line.setGeometry(0, max(0, at), self.width(), 2)
        self.line.show()
        self.line.raise_()

    def dragLeaveEvent(self, _e):
        self.line.hide()

    def dropEvent(self, e):
        self.line.hide()
        if not self._mine(e):
            e.ignore()
            return
        self.strip.drop_effect(e, self._place(e.position().y())[0])


class NameButton(QPushButton):
    """A strip's name: a click selects the strip (Ctrl, Shift: more of them), a drag moves it."""

    def __init__(self, strip):
        super().__init__("")
        self.strip = strip
        self.at = None
        self.dragging = False
        self.setFocusPolicy(Qt.NoFocus)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        self.at, self.dragging = e.globalPosition().toPoint(), False
        page, target = self.strip.page, self.strip.target
        self.later = target in page.picked and not e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier)
        if not self.later:                  # (one of several selected: they stay until it is clear it is no drag)
            page.pick(target, e.modifiers())

    def mouseMoveEvent(self, e):
        if self.at is None or self.strip.kind == "master":
            return
        if not self.dragging and abs(e.globalPosition().toPoint().x() - self.at.x()) < QApplication.startDragDistance():
            return
        self.dragging = True
        self.strip.page.drag_strips(self.strip.target, e.globalPosition().toPoint())

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self.at is None:
            return
        self.at = None
        if self.dragging:
            self.dragging = False
            self.strip.page.drop_strips(self.strip.target, e.globalPosition().toPoint())
        elif self.later:
            self.strip.page.pick(self.strip.target, Qt.NoModifier)


class Strip(QFrame):
    def __init__(self, page, target):
        super().__init__()
        self.page, self.target = page, target
        self.kind = target[0]
        self.channel = target[1] or soundfx.MASTER
        self.shape = None
        self.setFixedWidth(STRIP_W)
        self.setObjectName("strip")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(2)
        self.name = NameButton(self)
        self.name.setContextMenuPolicy(Qt.CustomContextMenu)
        self.name.customContextMenuRequested.connect(self.name_menu)
        lay.addWidget(self.name)
        slots = self.slots_box = SlotsBox(self)
        self.setAcceptDrops(True)                       # (an effect dropped anywhere on the strip is put on it)
        self.slots = QVBoxLayout(slots)
        self.slots.setContentsMargins(0, 0, 0, 0)
        self.slots.setSpacing(1)
        self.slots.setAlignment(Qt.AlignTop)
        area = QScrollArea()
        area.setWidget(slots)
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setFixedHeight(92)
        lay.addWidget(area)
        self.pan = None
        if self.kind != "master":
            self.pan = SpinBox()
            self.pan.setDecimals(0)
            self.pan.set_limits(-100, 100, -100, 100)
            self.pan.setPrefix(tr("聲像 "))
            self.pan.lineEdit().setTextMargins(4, 0, 0, 0)
            self.pan.edited.connect(self.pan_set)
            self.pan.lineEdit().setContextMenuPolicy(Qt.CustomContextMenu)
            self.pan.lineEdit().customContextMenuRequested.connect(lambda at: self.lane_menu(self.pan.lineEdit(), at, "pan"))
            row = QHBoxLayout()
            row.setSpacing(2)
            row.addWidget(self.pan, 1)
            self.pan_key = self.key_button("pan")
            row.addWidget(self.pan_key)
            lay.addLayout(row)
            self.pan_bar = PanBar()
            self.pan_bar.live.connect(self.pan_moved)
            self.pan_bar.done.connect(lambda v: page.win.sound_auto.done() or self.pan_set(v))
            lay.addWidget(self.pan_bar)
        row = QHBoxLayout()
        row.setSpacing(3)
        self.bars = Bars()
        self.bars.timer.stop()                          # (the page's own tick moves them, as often as it comes)
        self.fader = Fader(Qt.Vertical)
        self.fader.setRange(round(FADER_LO * 10), round(FADER_HI * 10))
        self.fader.setFocusPolicy(Qt.NoFocus)
        self.fader.setToolTip(tr("音量；按兩下回到 0 dB"))
        self.fader.valueChanged.connect(self.fader_moved)
        self.fader.sliderReleased.connect(lambda: self.fader_done())
        row.addWidget(self.bars, 1)
        row.addWidget(self.fader)
        lay.addLayout(row, 1)
        self.db = QLabel("")
        self.db.setAlignment(Qt.AlignCenter)
        self.db.setStyleSheet("font-family: Consolas, monospace;")
        row = QHBoxLayout()
        row.setSpacing(2)
        row.addWidget(self.db, 1)
        self.gain_key = self.key_button("gain")
        for w in (self.fader, self.db):
            w.setContextMenuPolicy(Qt.CustomContextMenu)
            w.customContextMenuRequested.connect(lambda at, w=w: self.lane_menu(w, at, "gain"))
        row.addWidget(self.gain_key)
        lay.addLayout(row)
        self.mute = self.solo = None
        if self.kind != "master":
            row = QHBoxLayout()
            row.setSpacing(3)
            self.mute = small_button("M", tr("靜音"), True, 0)
            self.solo = small_button("S", tr("獨奏"), True, 0)
            for b, flag, label, off, colour in ((self.mute, "muted", N_("靜音"), N_("取消靜音"), "#c0504a"),
                                                (self.solo, "solo", N_("獨奏"), N_("取消獨奏"), "#c9a63a")):
                b.setStyleSheet(theme.sheet("QPushButton { background: @raised; color: @text_muted; border: none; padding: 3px; }"
                                            f"QPushButton:checked {{ background: {colour}; color: #000000; }}"))
                b.clicked.connect(lambda on, flag=flag, label=label, off=off: self.flag_set(flag, on, label if on else off))
                row.addWidget(b)
            self.mute.setContextMenuPolicy(Qt.CustomContextMenu)
            self.mute.customContextMenuRequested.connect(self.mute_menu)
            lay.addLayout(row)
        # -- the line from what is selected to this one
        foot = QWidget()
        foot.setFixedHeight(26)
        row = QHBoxLayout(foot)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(3)
        row.addStretch()
        self.wire = QPushButton("▲")
        self.wire.setFocusPolicy(Qt.NoFocus)
        self.wire.setFixedSize(34, 22)
        self.wire.clicked.connect(lambda: page.toggle_wire(target))
        self.wire.setContextMenuPolicy(Qt.CustomContextMenu)
        self.wire.customContextMenuRequested.connect(lambda at: self.wire_menu(self.wire.mapToGlobal(at)))
        row.addWidget(self.wire)
        self.knob = Knob()
        self.knob.live.connect(lambda db: page.turn_wire(target, db, False))
        self.knob.done.connect(lambda db: page.turn_wire(target, db, True))
        self.knob.menu_asked.connect(self.wire_menu)
        row.addWidget(self.knob)
        row.addStretch()
        lay.addWidget(foot)
        self.wire.hide()
        self.knob.hide()

    def group(self):
        """The strips what is done to this one is done to: all that are selected, if it is."""
        picked = self.page.picked
        return list(picked) if self.target in picked else [self.target]

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.page.pick(self.target, e.modifiers())

    # -- the fader and pan: of all that are selected, each from where it is -----------------------------
    def key_button(self, what):
        """The ◇ of the strip's gain or pan."""
        b = small_button("◇", tr("在播放頭加上 / 移除關鍵幀"), width=20)
        b.clicked.connect(lambda: self.page.win.sound_auto.toggle((*self.target, what)))
        b.setContextMenuPolicy(Qt.CustomContextMenu)
        b.customContextMenuRequested.connect(lambda at: self.lane_menu(b, at, what))
        return b

    def lane_menu(self, widget, at, what):
        menu = Menu(self)
        lane = (*self.target, what)
        menu.addAction(tr("加上 / 移除關鍵幀"), lambda: self.page.win.sound_auto.toggle(lane))
        menu.addAction(tr("在時間線顯示自動化線"), lambda: self.page.win.timeline.auto.show([lane]))
        if soundauto.can_follow(lane):
            menu.addSeparator()
            sound_follow.add_lane_items(menu, self.page.win, lane)
        menu.exec(widget.mapToGlobal(at))

    def mute_menu(self, at):
        self.lane_menu(self.mute, at, "muted")

    def flag_set(self, flag, on, label):
        page, targets = self.page, self.group()
        if flag == "muted" and page.win.sound_auto.marks_mutes(targets):
            page.win.sound_auto.set_muted(targets, on)
            page.refresh()
        else:
            page.edit_many(targets, label, soundedit.set_flags, flag, on, page.level_time())

    def stored_db(self, target):
        return soundedit.gain_db(curves.value(soundedit.holder(self.page.level(), target).get("gain", 1.0), self.page.level_time()))

    def fader_moved(self, v):
        db = v / 10
        self.db.setText(db_text(db) + " dB")
        if self.kind == "master":
            self.page.win.on_master(db_lin(db), not self.fader.isSliderDown())
        elif self.fader.isSliderDown():
            delta = db - self.stored_db(self.target)
            targets = [t for t in self.group() if t[0] != "master"]
            for t in targets:
                other = self.page.strips.get(t)
                if other is not None and other is not self:
                    other.show_gain(soundedit.db_gain(self.stored_db(t) + delta))
            if not self.page.win.sound_auto.feed({(*t, "gain"): soundedit.db_gain(self.stored_db(t) + delta) for t in targets}):
                self.page.live_many(targets, soundedit.nudge_gain, delta, self.page.level_time())
        else:
            self.fader_done()

    def fader_done(self):
        db = self.fader.value() / 10
        if self.kind == "master":
            self.page.win.on_master(db_lin(db), True)
            return
        if self.page.win.sound_auto.done():
            return
        delta = db - self.stored_db(self.target)
        if abs(delta) > 1e-3:
            targets = self.group()
            self.page.edit_many(targets, "音量", soundedit.nudge_gain, delta, self.page.level_time(), merge=("fader", tuple(targets)))

    def stored_pan(self, target):
        return float(curves.value(soundedit.holder(self.page.level(), target).get("pan", 0.0), self.page.level_time()))

    def pan_moved(self, v):
        """The bar under the number is dragged."""
        self.pan.show_value(v)
        delta, targets = v / 100 - self.stored_pan(self.target), self.group()
        targets = [t for t in targets if t[0] != "master"]
        if not self.page.win.sound_auto.feed({(*t, "pan"): min(1.0, max(-1.0, self.stored_pan(t) + delta)) for t in targets}):
            self.page.live_many(targets, soundedit.nudge_pan, delta, self.page.level_time())

    def pan_set(self, v):
        delta = v / 100 - self.stored_pan(self.target)
        targets = self.group()
        if abs(delta) > 1e-6:
            self.page.edit_many(targets, "聲像", soundedit.nudge_pan, delta, self.page.level_time(), merge=("pan", tuple(targets)))

    def show_gain(self, gain):
        db = lin_db(gain)
        self.fader.blockSignals(True)
        self.fader.setValue(round(db * 10))
        self.fader.blockSignals(False)
        self.db.setText(db_text(db) + " dB")

    # -- menus ----------------------------------------------------------------------------------------
    def name_menu(self, at):
        page = self.page
        if self.target not in page.picked:
            page.select(self.target)
        group = self.group()
        buses = [t[1] for t in group if t[0] == "bus"]
        channels = [t for t in group if t[0] != "master"]
        menu = Menu(self)
        if self.kind != "master" and len(group) == 1:
            shortcuts.hint(menu.addAction(tr("重新命名…"), self.rename), "edit.rename")
        colours = menu.addMenu(tr("顏色", "mixer"))
        for label, colour in STRIP_COLORS:
            pix = QPixmap(14, 14)
            pix.fill(QColor(colour))
            colours.addAction(QIcon(pix), tr(label, "color"), lambda colour=colour: page.color_strips(group, colour))
        colours.addSeparator()
        colours.addAction(tr("自訂…"), lambda: page.ask_color(group))
        colours.addAction(tr("預設顏色"), lambda: page.color_strips(group, None))
        page.win.timeline.auto.fill_menu(menu.addMenu(tr("自動化線")), self.target)
        if channels:
            menu.addAction(tr("改送到新的 bus"), lambda: page.to_new_bus(channels))
        if buses:
            menu.addAction(tr("刪除 bus") if len(buses) == 1 else tr("刪除 {n} 條 bus").format(n=len(buses)), lambda: page.remove_buses(buses))
        menu.exec(self.name.mapToGlobal(at))

    def wire_menu(self, at):
        page = self.page
        dest = self.target[1] or soundfx.MASTER
        sources = page.sources()
        level = page.level()
        found = [(s, soundedit.route_to(level, s, dest)) for s in sources]
        found = [(s, r) for s, r in found if r is not None]
        menu = Menu(self)
        only = menu.addAction(tr("只接到這條"), lambda: page.edit_many(sources, "只接到這條", soundedit.route_only, dest))
        only.setEnabled(any(soundedit.can_route(level, s, dest) for s in sources))
        if found:
            first, route = found[0]
            pre = menu.addAction(tr("推桿前送出"), lambda: page.wire_each([s for s, _ in found], "送出位置",
                                                                  dest, None, not route.get("pre")))
            pre.setCheckable(True)
            pre.setChecked(bool(route.get("pre")))
            menu.addAction(tr("送出量回到 0 dB"), lambda: page.wire_each([s for s, _ in found], "送出量", dest, 0.0))
            keyed = curves.is_animated(route.get("gain"))
            here = keyed and edit.key_at(route["gain"], page.level_time()) is not None
            menu.addAction(tr("移除這裡的關鍵幀") if here else tr("在播放頭加關鍵幀"), lambda: page.edit_target(
                first, "送出量關鍵幀", soundedit.toggle_route_key, dest, page.level_time()))
            menu.addSeparator()
            sound_follow.add_lane_items(menu, page.win, (*first, "send:" + dest))
        menu.exec(at)

    def rename(self):
        old = self.name.toolTip()
        name, ok = inplace.ask_name(self, old, (self.name, self.name.rect()))
        if ok and name.strip() and name != old:
            if self.kind == "bus":
                self.page.win.apply("重新命名 bus", soundedit.rename_bus, self.target[1], name)
            else:
                self.page.win.apply("重新命名軌道", edit.rename_track, self.target[1], name)

    def takes_drop(self, e):
        return e.mimeData().hasFormat(SFX_MIME) or e.mimeData().hasFormat(SFXLIB_MIME)

    def drop_effect(self, e, place):
        """An effect dropped on the strip: its own, moved to place; one of another chain, copied there; one from the 效果庫, added."""
        if e.mimeData().hasFormat(SFXLIB_MIME):
            e.acceptProposedAction()
            self.page.edit_many([self.target], "套用聲音效果預設", soundedit.add_presets, entries_from(e.mimeData()))
            return
        kind, ident, eid = bytes(e.mimeData().data(SFX_MIME)).decode("utf-8").split("|", 2)
        e.acceptProposedAction()
        page = self.page
        if (kind, ident) == self.target:
            ids = [x["id"] for x in soundedit.chain(page.level(), self.target)]
            if eid in ids:
                was = ids.index(eid)
                to = place - 1 if place > was else place
                if to != was:
                    page.edit_target(self.target, "調整聲音效果順序", soundedit.move_effect, eid, to)
            return
        made = page.edit_target(self.target, "複製聲音效果", soundedit.copy_effect, (kind, ident), eid, place)
        if made is not None and page.target == self.target:
            page.refresh()

    def dragEnterEvent(self, e):
        if self.takes_drop(e):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if not self.takes_drop(e):
            e.ignore()
            return
        self.slots_box.show_line(self.mapTo(self.slots_box, e.position().toPoint()).y())
        e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self.slots_box.line.hide()

    def dropEvent(self, e):
        self.slots_box.line.hide()
        if self.takes_drop(e):
            self.drop_effect(e, self.slots_box._place(self.mapTo(self.slots_box, e.position().toPoint()).y())[0])
        else:
            e.ignore()

    def slot_mime(self, effect_id):
        md = QMimeData()
        md.setData(SFX_MIME, f"{self.target[0]}|{self.target[1]}|{effect_id}".encode("utf-8"))
        return md

    def slot_menu(self, widget, at, effect_id):
        menu = Menu(self)
        menu.addAction(tr("移除", "mixer"), lambda: self.page.edit_target(self.target, "移除聲音效果", soundedit.remove_effect, effect_id))
        menu.exec(widget.mapToGlobal(at))

    # -- showing --------------------------------------------------------------------------------------
    def show_channel(self, level):
        holder = soundedit.holder(level, self.target)
        if self.kind == "master":
            name = "Master"
        else:
            name = holder.get("name") or self.target[1]
        self.name.setText(self.name.fontMetrics().elidedText(name, Qt.ElideRight, STRIP_W - 18))
        self.name.setToolTip(name)
        self.show_selected()
        chain = holder.get("sound_effects") or []
        shown = self.page.nodes.eid if self.page.target == self.target and self.page.graph_shown else None
        shape = (shown, tuple((e["id"], e.get("effect"), curves.on(e.get("enabled", True), self.page.level_time())) for e in chain))
        if shape != self.shape:
            self.shape = shape
            self.build_slots(chain)
        self.show_moving(holder)
        if self.kind != "master":
            self.solo.setChecked(bool(holder.get("solo")))

    def moves(self):
        """Whether the fader, the pan or 靜音 follow the playhead."""
        holder = soundedit.holder(self.page.level(), self.target)
        return any(curves.is_animated(holder.get(k)) for k in ("gain", "pan", "muted"))

    def show_moving(self, holder):
        """What can have keyframes, as it is at the playhead."""
        auto, t = self.page.win.sound_auto, self.page.level_time()
        lane = lambda what: (*self.target, what)
        if self.kind != "master":
            pan = round(auto.shown(lane("pan")) * 100)
            said = self.pan.prefix() + self.pan.textFromValue(pan) + self.pan.suffix()
            if not self.pan.editing and (self.pan.value() != pan or self.pan.text() != said):
                self.pan.show_value(pan)        # (only when another: written again it is painted again, its strip too)
            self.pan_bar.show_value(float(pan))
            self.mark_key(self.pan_key, holder.get("pan"), t)
            self.mute.setChecked(bool(auto.shown(lane("muted"))))
        if not self.fader.isSliderDown():
            self.show_gain(auto.shown(lane("gain")))
        self.mark_key(self.gain_key, auto.param(lane("gain")), t)
        self.mark_followed(self.db, lane("gain"), "QLabel", "QLabel { font-family: Consolas, monospace; }")
        if self.kind != "master":
            self.mark_followed(self.pan, lane("pan"), "QDoubleSpinBox")

    def mark_followed(self, field, lane, kind, sheet=""):
        """The fader's number or 聲像 outlined, and saying so, while it follows something."""
        source = soundauto.followed(self.page.level(), lane)
        if source == getattr(field, "follows", None):
            return
        if not hasattr(field, "follows"):
            field.own_tip = field.toolTip()
        field.follows = source
        look.set_sheet(field, sheet + (f"{kind} {{ border: 1px solid #e0a030; }}" if source else ""))
        field.setToolTip(sound_follow.said(source) if source else field.own_tip)

    def mark_key(self, button, held, t):
        mark = key_mark(held, t)
        if button.text() != mark:
            button.setText(mark)

    def colour(self):
        return soundedit.holder(self.page.level(), self.target).get("mix_color") or KIND_COLOR[self.kind]

    def show_selected(self):
        page = self.page
        edge = "#ffffff" if page.target == self.target else "#8fb8ff" if self.target in page.picked else "transparent"
        colour = self.colour()
        ink = "#000000" if QColor(colour).lightnessF() > 0.62 else "#ffffff"
        look.set_sheet(self.name, f"QPushButton {{ background: {colour}; color: {ink}; padding: 3px; "
                                  f"border: 2px solid {edge}; }}")      # (only when another: shown again at every tick of a drag)
        picked = self.target in page.picked
        look.set_sheet(self, f"QFrame#strip {{ background: {theme.hex('border') if picked else theme.hex('bar')}; }}")

    def show_wire(self, level):
        """The button (and knob) for the line from the selected strips to this one."""
        dest = self.target[1] or soundfx.MASTER
        sources = self.page.sources()
        shown = bool(sources) and self.target not in sources
        found = [r for r in (soundedit.route_to(level, s, dest) for s in sources) if r is not None] if shown else []
        able = shown and (bool(found) or any(soundedit.can_route(level, s, dest) for s in sources))
        self.wire.setVisible(shown)
        self.knob.setVisible(bool(found))
        if not shown:
            return
        self.wire.setEnabled(able)
        colour = QColor(self.page.strip_colour(sources[0])).lighter(150).name()
        if found and len(found) == len(sources):
            style = f"background: {colour}; color: #000000; border: 1px solid {colour};"
        elif found:                                       # (only some of the selected are connected)
            style = f"background: {theme.hex('raised')}; color: {colour}; border: 1px dashed {colour};"
        else:
            style = "background: %s; color: %s; border: 1px solid %s;" % (theme.hex("raised"), theme.hex("text" if able else "text_faint"), theme.hex("border"))
        look.set_sheet(self.wire, f"QPushButton {{ {style} padding: 0; }}")
        self.wire.setToolTip((tr("拔掉接到這條的線") if found and len(found) == len(sources) else tr("接到這條"))
                             if able else tr("會接成迴圈"))
        if found:
            gain = found[0].get("gain", 0.0)
            self.knob.show_value(curves.value(gain, self.page.level_time()), curves.is_animated(gain))

    def build_slots(self, chain):
        clear_layout(self.slots)
        page = self.page
        for e in chain:
            eid, on = e["id"], curves.on(e.get("enabled", True), page.level_time())
            row = QWidget()
            row.setProperty("slot", True)
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(2)
            check = QCheckBox()                             # (as the effect's own box: on / off)
            check.setFocusPolicy(Qt.NoFocus)
            check.setChecked(on)
            check.setToolTip(tr("開／關這個效果"))
            check.clicked.connect(lambda v, eid=eid: page.edit_target(
                self.target, "啟用聲音效果" if v else "停用聲音效果", soundedit.set_enabled, eid, v, page.level_time()))
            rl.addWidget(check)
            mime = lambda eid=eid: self.slot_mime(eid)
            b = SlotButton(soundfx.short_title(e), mime)         # (a short English name: the slot is narrow)
            b.setToolTip(effect_title(e))
            b.setFocusPolicy(Qt.NoFocus)
            picked = page.target == self.target and page.nodes.eid == eid and page.graph_shown
            b.setStyleSheet(theme.sheet("QPushButton { padding: 1px 2px; background: @raised; text-align: left; %s%s}"
                                        % ("" if on else "color: @text_faint; ",
                                           "border: 1px solid #ffffff; " if picked else "")))
            b.setMinimumWidth(1)
            b.clicked.connect(lambda _c=False, eid=eid: self.page.select(self.target, eid))
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda at, b=b, eid=eid: self.slot_menu(b, at, eid))
            rl.addWidget(b, 1)
            self.slots.addWidget(row)
        plus = small_button(tr("＋"), tr("新增效果"), width=0)
        plus.clicked.connect(lambda: effect_menu(self, lambda kind: self.page.add_effect(kind, self.target)).exec(
            plus.mapToGlobal(plus.rect().bottomLeft())))
        self.slots.addWidget(plus)


class SmallPreview(QWidget):
    """The picture, fitted in. It paints it itself: a label given a new pixmap had the whole window laid out and
    painted again, for every picture played and every tick of a value dragged."""

    shape_changed = Signal()                # resized, shown or hidden: what the player draws for it changes

    def __init__(self):
        super().__init__()
        self.image = None
        self.fitted = None                  # the image at the size it is shown, made when it is first painted
        self.locked = False                 # 預覽鎖定: the picture is an old one, and says so
        self.setMinimumHeight(90)
        self.setAttribute(Qt.WA_OpaquePaintEvent)

    def show_image(self, img):
        self.image, self.fitted = img, None
        self.update()

    def set_locked(self, on):
        self.locked = bool(on)
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.shape_changed.emit()

    def showEvent(self, e):
        super().showEvent(e)
        self.shape_changed.emit()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.shape_changed.emit()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#000000"))
        if self.image is not None and not self.image.isNull() and self.width() > 4 and self.height() > 4:
            self._paint_picture(p)
        if self.locked:
            paint_locked(p, self.rect())

    def _paint_picture(self, p):
        if self.fitted is None or self.fitted[0] != self.size():
            self.fitted = (self.size(), self.image.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        shown = self.fitted[1]
        p.drawImage((self.width() - shown.width()) // 2, (self.height() - shown.height()) // 2, shown)

    def sizeHint(self):
        return QSize(320, 180)


# -- the page -----------------------------------------------------------------------------------------
def _arrange_audio(_ident):
    """The 聲音 page's panels, all open: the timeline (with the transport) and, beside it, the spectrum and the picture in tabs; the
    mixer (with the node graph in its tabs) and the chain below."""
    top = Split(H, [Group(["timeline"]), Group(["spectrum", "picture"], "picture")], [900, 420])
    bottom = Split(H, [Group(["mixer", "nodes"], "mixer"), Group(["chain", "library"], "chain")], [1000, 320])
    return Split(V, [top, bottom], [460, 400]), ()


AUDIO = Spec(("timeline", "picture", "chain", "library", "nodes", "mixer", "spectrum"),
             {"timeline": N_("時間線"), "picture": N_("預覽"), "chain": N_("效果"), "library": N_("效果庫"), "nodes": N_("節點圖"),
              "mixer": N_("混音台"), "spectrum": N_("頻譜")},
             {"nodes": N_("沒有開著的節點圖")}, (), (), _arrange_audio, beside={"nodes": ("mixer", "center")}, optional=("library",))


class AudioPage(QWidget):
    GRAPH_CHAIN = 120                           # the chain's height beside an opened graph

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.target = None                      # (kind, id) whose chain the panel shows
        self.picked = []                        # the mixer strips selected (target among them, when it is a strip)
        self.folded = set()                     # effect ids folded shut in the panel
        self.bands = {}                         # EQ effect id -> the band whose parameters show
        self.strips = {}                        # target -> Strip
        self._quiet = []                        # widgets under the page not painted while it is open (_quiet_under)
        self.setObjectName("audiopage")
        # (never WA_OpaquePaintEvent, though it hides the editor's panels altogether: it would spare painting them
        # under it, but then each that changes is painted over the page - Qt does not clip them to it)
        self.setAutoFillBackground(True)
        self.setAttribute(Qt.WA_StyledBackground)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        bar = QWidget()
        bar.setObjectName("bar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(8, 3, 8, 3)
        self.time_label = QLabel("")
        self.time_label.setObjectName("time")
        row.addWidget(self.time_label)
        row.addStretch()
        self.play_btn = None
        for name, tip, fn in (("start", tr("到開頭（Home）"), lambda: win.seek(0)), ("prev", tr("上一幀（←）"), lambda: win.step(-1)),
                              ("play", tr("播放 / 暫停（空白鍵）"), win.toggle_play), ("next", tr("下一幀（→）"), lambda: win.step(1)),
                              ("end", tr("到結尾（End）"), lambda: win.seek(win.length - 1))):
            b = win.tool(name, tip, fn)
            b.setFocusPolicy(Qt.NoFocus)
            row.addWidget(b)
            if name == "play":
                self.play_btn = b
        self.arm = small_button(tr("● 錄自動化"), tr("開著時，播放中拖曳任何推桿、聲像或效果的滑桿，動作都錄成關鍵幀，放開時整理成少量的點。\n"
                                                "關著時只有已經有關鍵幀的會錄"), True, 0)
        self.arm.setStyleSheet(theme.sheet("QPushButton { padding: 3px 8px; background: @raised; color: @text_muted; border: none; }"
                                           "QPushButton:checked { background: #b3363b; color: #ffffff; }"))
        self.arm.toggled.connect(lambda on: setattr(win.sound_auto, "armed", on))
        row.addWidget(self.arm)
        row.addStretch()

        slot = QWidget()
        self.timeline_slot = QVBoxLayout(slot)          # (the transport, and the editor's timeline while the page is open)
        self.timeline_slot.setContentsMargins(0, 0, 0, 0)
        self.timeline_slot.setSpacing(0)
        self.timeline_slot.addWidget(bar)
        self.picture = SmallPreview()
        self.picture.shape_changed.connect(win.sync_picture_size)
        self.chain = ChainPanel(self)
        self.library = SoundLibrary(self)               # 效果庫: every effect and preset, a double click puts it on what is selected
        self.nodes = SoundNodeEditor(self)              # a 聲音節點效果 opened: a panel of its own, put where the user wants
        self.graph_shown = False                        # a graph is opened in it
        self.probe = None                       # (target, effect id, node id, output) heard alone: 試聽

        self.mixer_box = mixer = QWidget()
        row = QHBoxLayout(mixer)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        strips = QWidget()
        self.strip_row = QHBoxLayout(strips)
        self.strip_row.setContentsMargins(4, 4, 4, BAND)
        self.strip_row.setSpacing(3)
        self.strip_row.setAlignment(Qt.AlignLeft)
        self.strip_area = QScrollArea()
        self.strip_area.setWidget(strips)
        self.strip_area.setWidgetResizable(True)
        row.addWidget(self.strip_area, 1)
        self.master_slot = QHBoxLayout()
        self.master_slot.setContentsMargins(3, 4, 3, BAND)
        row.addLayout(self.master_slot)
        self.wires = Cables(self, mixer)
        bar_ = self.strip_area.horizontalScrollBar()
        bar_.valueChanged.connect(lambda _v: self.wires.update())
        bar_.rangeChanged.connect(lambda *_a: QTimer.singleShot(0, self._level_master))
        mixer.setMinimumHeight(370)
        mixer.setMinimumWidth(320)
        self.spectrum = Spectrum()
        self.panels = Panels(self, {"timeline": slot, "picture": self.picture, "chain": self.chain, "library": self.library, "nodes": self.nodes,
                                    "mixer": mixer, "spectrum": self.spectrum}, AUDIO, host=lay)   # (the same panels as the editor's: tabs, windows, drag)
        self.panels.arrange("audio")
        saved = win.settings().value("audio/panels")
        if saved:
            try:
                self.panels.restore(*layouts.unpack(json.loads(saved)))
            except (ValueError, TypeError):
                pass
        self.panels.remember_lock(win.settings, "audio")       # (鎖定版面: the 聲音 page's own)
        self._pic_shown = self.panels.layout.group_of("picture") is not None
        self.panels.set_usable("nodes", False)          # (its note until a graph is opened)
        self.panels.changed.connect(self._panels_moved)
        self.setStyleSheet(theme.sheet("QWidget#audiopage { background: @chrome; }"))

        self.tick = ScreenTimer(self)                   # (at the screen's rate while playing: update_meters)
        self.tick.tick.connect(self.update_meters)
        win.installEventFilter(self)
        win.timeline.clipSelected.connect(self.clip_selected)
        self._strip_shape = None
        self.hide()

    # -- where it lies ----------------------------------------------------------------------------------
    def place(self):
        win = self.win
        top = win.menuBar().height() if win.menuBar().isVisible() else 0
        bottom = win.statusBar().height() if win.statusBar().isVisible() else 0
        if win.page_bar.isVisible():
            bottom += win.page_bar.height()                 # (the bar of pages above the status bar stays)
        self.setGeometry(0, top, win.width(), max(0, win.height() - top - bottom))

    def _quiet_under(self):
        """The editor's widgets under the page that fill themselves (the transport's times, a meter) are not painted
        while it is open: Qt painted each over the page whenever it changed."""
        win = self.win
        shown_beside = (win.menuBar(), win.statusBar(), win.page_bar)
        for w in win.findChildren(QWidget):
            if w.testAttribute(Qt.WA_OpaquePaintEvent) and w.updatesEnabled() and w.window() is win \
                    and w is not self and not self.isAncestorOf(w) \
                    and not any(w is bar or bar.isAncestorOf(w) for bar in shown_beside):
                w.setUpdatesEnabled(False)
                self._quiet.append(w)

    def _wake_under(self):
        quiet, self._quiet = self._quiet, []
        for w in quiet:
            if shiboken6.isValid(w):
                w.setUpdatesEnabled(True)           # (it paints itself again)

    def eventFilter(self, obj, e):
        if obj is self.win and e.type() == QEvent.Resize and self.isVisible():
            self.place()
        return False

    def open(self):
        self.place()
        self.show()
        self.raise_()
        self._quiet_under()
        self.tick.start()
        clip = self.win.timeline.selected
        if clip is not None and soundedit.sounding(clip):
            self.target, self.picked = ("clip", clip["id"]), []
        self.tick.set_live(bool(getattr(self.win, "playing", False)))
        for w in self.panels.windows.values():          # (panels floated out of the page come back with it)
            w.show()
        self.refresh()

    def close_page(self):
        for w in self.panels.windows.values():
            w.hide()
        self.set_probe(None)
        self.tick.stop()
        self.hide()
        self._wake_under()

    # -- what is edited ---------------------------------------------------------------------------------
    def level(self):
        """The open level, to read from (a project, or an open compound's content)."""
        return self.win.container()

    def tracks(self):
        """The level's tracks that can sound, in the timeline's order top to bottom for pictures
        and then the sound tracks."""
        ts = self.level()["tracks"]
        fed = soundedit.fed_channels(self.level())
        sounding = lambda t: t["kind"] == "audio" or t["id"] in fed or soundfx.routed(t) or \
            any(soundedit.sounding(c) for c in t["clips"])
        return [t for t in ts if t["kind"] == "audio" and sounding(t)] + \
            [t for t in ts if t["kind"] != "audio" and sounding(t)]

    def level_time(self):
        return int(self.win.playhead_us())

    def time(self):
        """The time the selected chain's keyframes are counted in."""
        if not self.target:
            return None
        if self.target[0] == "clip":
            return int(self.win.clip_time(self.target[1]))
        return self.level_time()

    def rename_current(self):
        """F2: rename the one mixer strip that is selected (a track or bus); False otherwise."""
        strip = self.strips.get(self.target) if len(self.picked) <= 1 else None
        if strip is None or strip.kind == "master":
            return False
        strip.rename()
        return True

    # -- the strips selected -------------------------------------------------------------------------
    def strip_order(self):
        """The strips' targets, left to right (the master last)."""
        return list(self.strips)

    def sources(self):
        """The selected strips that send sound on."""
        return [t for t in self.picked if t[0] != "master"]

    def pick(self, target, modifiers):
        """A click on a strip: Ctrl adds or takes away, Shift selects up to it."""
        picked = list(self.picked)
        if modifiers & Qt.ShiftModifier and picked and self.target in self.strips:
            order = self.strip_order()
            a, b = sorted((order.index(self.target), order.index(target)))
            picked += [t for t in order[a:b + 1] if t not in picked]
        elif modifiers & Qt.ControlModifier:
            if target in picked and len(picked) > 1:
                picked.remove(target)
                if self.target == target:
                    self.target = picked[-1]
                self.picked = picked
                self.refresh()
                return
            if target not in picked:
                picked.append(target)
        else:
            picked = [target]
        self.target, self.picked = target, picked
        self.refresh()

    def acting_on(self, target):
        """What adding an effect to target adds it to."""
        return list(self.picked) if target in self.picked and len(self.picked) > 1 else [target]

    # -- the lines -------------------------------------------------------------------------------------
    def strip_colour(self, target):
        strip = self.strips.get(target)
        try:
            return strip.colour() if strip is not None else KIND_COLOR[target[0]]
        except edit.EditError:
            return KIND_COLOR[target[0]]

    def cables(self):
        """(sources, [(source, destination)], {source: colour}) of the lines to be shown."""
        sources = [t for t in self.sources() if t in self.strips]
        if not sources or not self.win.proj:
            return [], [], {}
        level = self.level()
        kinds = {t[1]: t for t in self.strips if t[0] != "master"}
        kinds[soundfx.MASTER] = ("master", "")
        try:
            found = [(s, kinds[r["to"]]) for s in sources for r in soundedit.routes(level, s) if r["to"] in kinds]
        except edit.EditError:
            return [], [], {}
        return sources, found, {s: self.strip_colour(s) for s in sources}

    def toggle_wire(self, target):
        dest = target[1] or soundfx.MASTER
        sources = self.sources()
        level = self.level()
        on = not all(soundedit.route_to(level, s, dest) for s in sources)
        self.edit_many(sources, "接線" if on else "拔掉接線", soundedit.set_routes, dest, on)

    def turn_wire(self, target, db, final):
        """The knob of the lines to target: they move together, each from where it is."""
        dest = target[1] or soundfx.MASTER
        level, t = self.level(), self.level_time()
        wired = [s for s in self.sources() if soundedit.route_to(level, s, dest)]
        if not wired:
            return
        delta = db - float(curves.value(soundedit.route_to(level, wired[0], dest).get("gain", 0.0), t))
        if final:
            if self.win.sound_auto.done():
                return
            if len(wired) == 1:
                self.edit_target(wired[0], "送出量", soundedit.set_route_level, dest, db, None, t)
            else:
                self.edit_many(wired, "送出量", soundedit.nudge_route_level, dest, delta, t)
        elif not self.win.sound_auto.feed({(*s, "send:" + dest): float(curves.value(
                soundedit.route_to(level, s, dest).get("gain", 0.0), t)) + delta for s in wired}):
            self.live_many(wired, soundedit.nudge_route_level, dest, delta, t)

    def wire_each(self, sources, label, dest, gain=None, pre=None):
        def fn(level):
            for s in sources:
                soundedit.set_route_level(level, s, dest, gain, pre, self.level_time())
        self.win.apply(label, fn)

    def _level_master(self):
        """The master's strip ends where the others do (a scroll bar takes room under them)."""
        bar = self.strip_area.horizontalScrollBar()
        self.master_slot.setContentsMargins(3, 4, 3, BAND + (bar.sizeHint().height() if bar.maximum() > 0 else 0))
        QTimer.singleShot(0, self.wires.update)

    # -- order, colours, buses -----------------------------------------------------------------------
    def _drop_before(self, at):
        """(the strip id dragged ones would go before at global position at, the x of that place)."""
        strips = [(t, s) for t, s in self.strips.items() if t[0] != "master"]
        x = at.x()
        for t, s in strips:
            left = s.mapToGlobal(s.rect().topLeft()).x()
            if x < left + s.width() / 2:
                return t[1], self.wires.mapFromGlobal(s.mapToGlobal(s.rect().topLeft())).x() - 2
        last = strips[-1][1]
        return None, self.wires.mapFromGlobal(last.mapToGlobal(last.rect().topRight())).x() + 2

    def drag_strips(self, target, at):
        _, x = self._drop_before(at)
        self.wires.drop = x
        self.wires.update()

    def drop_strips(self, target, at):
        before, _ = self._drop_before(at)
        self.wires.drop = None
        self.wires.update()
        moving = [t[1] for t in (self.picked if target in self.picked else [target]) if t[0] != "master"]
        ids = [t[1] for t in self.strips if t[0] != "master"]
        trial = {"buses": [], "tracks": []}
        soundedit.move_strips(trial, ids, moving, before)
        if trial["mixer_order"] != ids:
            self.win.apply("調整混音台順序", soundedit.move_strips, ids, moving, before)

    def color_strips(self, targets, color):
        self.edit_many(targets, "混音台顏色", soundedit.set_color, color)

    def ask_color(self, targets):
        color = QColorDialog.getColor(QColor(self.strip_colour(targets[0])), self.win, tr("顏色", "mixer"))
        if color.isValid():
            self.color_strips(targets, color.name())

    def to_new_bus(self, targets):
        made = self.win.apply("改送到新的 bus", soundedit.to_new_bus, targets)
        if made:
            self.select(("bus", made))

    def remove_buses(self, ids):
        gone = {("bus", i) for i in ids}
        self.picked = [t for t in self.picked if t not in gone]
        if self.target in gone:
            self.target = self.picked[-1] if self.picked else None
        self.win.apply("刪除 bus", soundedit.remove_buses, ids)

    def target_name(self, target):
        if not target:
            return tr("選一個片段或混音台的一條")
        if target[0] == "master":
            return tr("Master 的效果")
        h = soundedit.holder(self.level(), target)
        kind = {"clip": N_("片段"), "track": N_("軌道"), "bus": "Bus"}[target[0]]
        more = len(self.picked) - 1 if target in self.picked else 0
        named = tr("{kind}：{name}").format(kind=tr(kind), name=h.get("name") or target[1])
        return named + (tr("　（共選 {n} 條）").format(n=more + 1) if more else "")

    def _valid(self, target):
        if not target:
            return False
        try:
            soundedit.holder(self.level(), target)
        except edit.EditError:
            return False
        return True

    def select(self, target, effect_id=None):
        """Show target's chain; a strip: selected alone."""
        self.target = target
        self.picked = [target] if target and target[0] != "clip" else []
        if effect_id:
            self.folded.discard(effect_id)
        self.refresh()
        if effect_id and any(e["id"] == effect_id and e.get("effect") == soundfx.GRAPH
                             for e in soundedit.chain(self.level(), target)):
            self.open_graph(effect_id)

    # -- a 聲音節點效果 opened -------------------------------------------------------------------------
    def open_graph(self, effect_id):
        # (what it shows first: a refresh arriving while it is laid out must find it set)
        self.nodes.target, self.nodes.eid = self.target, effect_id
        if not self.graph_shown:
            self.graph_shown = True
            self.panels.set_usable("nodes", True)
        self.panels.show("nodes")                           # (to the front of its tabs; a closed one opens in the mixer's tabs)
        self.nodes.eid = None
        self.nodes.open(self.target, effect_id)
        self._graph_buttons()
        QTimer.singleShot(0, lambda: self.nodes.eid == effect_id and effect_id not in self.nodes.views
                          and self.nodes.view.show_all())           # (once it is laid out)

    def probe_for_view(self):
        """(effect id, node id, output) heard alone from its chain while the node graph shows it, else None."""
        if self.probe is None or (not self.graph_shown) or self.nodes.target != self.probe[0] or self.nodes.eid != self.probe[1]:
            return None
        return self.probe[1:]

    def set_probe(self, probe):
        """probe: (target, effect id, node id, output) of the node to hear alone, or None for the whole chain."""
        if probe == self.probe:
            return
        self.probe = probe
        if self.nodes.isVisible():
            self.nodes.view.viewport().update()
        if self.win.proj is not None:
            self.win.push_view()

    def close_graph(self):
        if not self.graph_shown:
            return
        self.set_probe(None)
        self.panels.restore_fullscreen()
        self.nodes.keep_view()
        self.nodes.eid = self.nodes.target = None
        self.graph_shown = False
        if self.detached:
            self.panels.dock_back(self.panels.layout.group_of("nodes"))        # (its window goes: the panel is a tab of the mixer's again)
        self.panels.set_usable("nodes", False)

    @property
    def enlarged(self):
        """The node graph over the whole page."""
        return self.panels._maximized is not None and self.panels._maximized[0] == "nodes"

    @property
    def detached(self):
        """The node graph in a window of its own."""
        g = self.panels.layout.group_of("nodes")
        return g is not None and self.panels.layout.float_of(g) is not None

    def detach_graph(self):
        """The node graph in a window of its own (it can go to another screen), and back into the page."""
        self.panels.restore_fullscreen()
        g = self.panels.layout.group_of("nodes")
        if g is None:
            return
        if self.detached:
            self.panels.dock_back(g)
        else:
            self.panels.float_dock(self.panels["nodes"])

    def enlarge_graph(self):
        """The node graph over the whole page (below the transport), and back."""
        self.panels.toggle_fullscreen("nodes")

    def _graph_buttons(self):
        nodes = self.nodes
        nodes.big_btn.setText(tr("縮回") if self.enlarged else tr("放大", "sound"))
        nodes.big_btn.setEnabled(not self.detached)
        nodes.away_btn.setText(tr("併回") if self.detached else tr("分離", "sound"))
        nodes.away_btn.setEnabled(not self.enlarged)

    def _panels_moved(self):
        """A panel was moved, shown, closed or floated: what is saved, the buttons that say so, the picture's size."""
        self._graph_buttons()
        shown = self.panels.layout.group_of("picture") is not None
        if shown and not self._pic_shown and not self.panels.restoring and self.win.proj:
            self.win.seek(self.win.pos)                     # (the picture comes back with a frame)
        self._pic_shown = shown
        if self.graph_shown and self.panels.layout.group_of("nodes") is None and self.panels._maximized is None \
                and not self.panels.restoring:
            self.close_graph()                              # (its panel closed by its X: the graph is shut)
        if not self.panels.restoring:
            self.win.keep_setting("audio/panels", json.dumps(layouts.pack(self.panels.state(), self.panels.closed())))
        self.win.sync_picture_size()

    def clip_selected(self, clip):
        if not self.isVisible():
            return
        if clip is not None and soundedit.sounding(clip):
            self.select(("clip", clip["id"]))
        elif self.target and self.target[0] == "clip":
            self.select(None)

    def visible_params(self, effect):
        """The parameters of an effect that have a row now: of an equaliser those of the band
        picked (and the ones of no band), and only those that count with its settings. A graph's are the ones
        its 參數輸入 node gives."""
        if effect.get("effect") == soundfx.GRAPH:
            node = (effect.get("graph") or {}).get("nodes", {}).get(soundedit.params_node(effect.get("graph") or {}))
            return soundnumbers.specs(node) if node else []
        spec = soundfx.EFFECTS.get(effect.get("effect"))
        if spec is None:
            return []
        values = soundfx.values(effect, self.time() or 0)
        band = self.bands.get(effect["id"], 1)
        return [p for p in spec["params"]
                if p.get("band") in (None, band) and ("when" not in p or p["when"](values))]

    def pick_band(self, effect_id, band):
        self.bands[effect_id] = band
        box = self.chain.boxes.get(effect_id)
        if box is not None and isinstance(box.visual, Response):
            box.visual.band = band
            box.visual.update()
        QTimer.singleShot(0, self.chain.refresh)        # (not while the curve that asked is being pressed)

    def fold(self, effect_id):
        self.folded ^= {effect_id}
        self.chain.refresh()

    # -- edits ------------------------------------------------------------------------------------------
    def edit_target(self, target, label, fn, *args, merge=None):
        """fn(level, target, *args) as one undo step."""
        return self.win.apply(label, fn, target, *args, merge=merge)

    def edit_many(self, targets, label, fn, *args, merge=None):
        """fn(level, targets, *args) as one undo step."""
        return self.win.apply(label, fn, list(targets), *args, merge=merge)

    def live_many(self, targets, fn, *args):
        self.live_target(list(targets), fn, *args)

    def edit(self, label, fn, *args, merge=None):
        """The same on the selected target."""
        if self.target:
            return self.edit_target(self.target, label, fn, *args, merge=merge)

    def live_target(self, target, fn, *args):
        """Hear fn's change without making it yet (a value being dragged)."""
        view = self.win.snapshot()
        try:
            fn(view, target, *args)
        except edit.EditError:
            return
        self.win.player.worker.set_view(view, self.win.cache_dir())

    def lane(self, address, name):
        """The 自動化線 of a parameter of the selected target, or None (a choice has none)."""
        lane = (*self.target, f"fx:{address}:{name}") if self.target else None
        return lane if lane is not None and soundauto.spec(self.level(), lane) is not None else None

    def feed_params(self, address, values):
        """{parameter: value} of effect (or node) address is being dragged: True when it is recorded (邊播邊錄)."""
        lanes = {self.lane(address, name): v for name, v in values.items()} if self.win.playing else {}
        return bool(lanes) and None not in lanes and self.win.sound_auto.feed(lanes)

    def live(self, fn, *args):
        if self.target:
            self.live_target(self.target, fn, *args)

    def add_effect(self, kind, target=None):
        """Add an effect to target (the one shown) - and, one each, to the others selected with it."""
        target = target or self.target
        if not target:
            return
        targets = self.acting_on(target)
        if target not in self.picked:
            self.target, self.picked = target, [] if target[0] == "clip" else [target]
        else:
            self.target = target
        made = self.edit_many(targets, "新增聲音效果", soundedit.add_effects, kind)
        if made and kind == soundfx.GRAPH:
            self.refresh()
            self.open_graph(made[target])

    def ask_merge(self, entries):
        """合併成節點: ask which of the chain's effects become one node graph, as the editor's does; their ids (None: cancelled)."""
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("合併成節點效果"))
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(tr("選要合併的效果：照它們現在的順序接成一個節點效果（輸入 → … → 輸出），放在第一個被選的效果的位置。")))
        boxes = []
        for e in entries:
            plain = e.get("effect") in soundfx.EFFECTS
            box = QCheckBox(effect_title(e) + ("" if plain else tr("　（已經是節點圖）")))
            box.setEnabled(plain)
            box.setChecked(plain)
            lay.addWidget(box)
            boxes.append((box, e["id"]))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if dlg.exec() != QDialog.Accepted:
            return None
        return [eid for box, eid in boxes if box.isChecked()]

    def chain_to_nodes(self):
        """The effects the user picks become one node graph, which opens."""
        if not self.target:
            return
        ids = self.ask_merge(soundedit.chain(self.level(), self.target))
        if not ids:
            return
        made = self.edit("合併成節點效果", soundedit.chain_to_graph, ids)
        if made:
            self.refresh()
            self.open_graph(made)

    # -- presets of a whole chain (in the Library) -------------------------------------------------------
    def preset_menu(self, at):
        menu = Menu(self)
        root = self.library_root()
        saved = userlib.sound_presets(root)
        for name, path in saved:
            menu.addAction(name, lambda path=path: self.apply_preset(path))
        if saved:
            menu.addSeparator()
        save = menu.addAction(tr("把這條效果鏈存成預設…"), lambda: self.save_preset(root))
        save.setEnabled(bool(self.target and soundedit.chain(self.level(), self.target)))
        if saved:
            gone = menu.addMenu(tr("刪除預設"))
            for name, path in saved:
                gone.addAction(name, lambda name=name, path=path: self.delete_preset(name, path))
        menu.exec(at)

    def library_root(self):
        return self.win.ulib.root if self.win.ulib else self.win.library_root()

    def apply_preset(self, path):
        try:
            saved = userlib.load_sound_preset(path)
        except (OSError, ValueError) as exc:
            self.win.statusBar().showMessage(tr("讀不了這個預設：{why}").format(why=exc), 6000)
            return
        self.apply_entries(saved)

    def apply_entries(self, saved):
        """A chain made up already (a preset's effects) is added to what is selected."""
        if self.target:
            self.edit_many(self.acting_on(self.target), "套用聲音效果預設", soundedit.add_presets, saved)

    def save_preset_here(self):
        if not (self.target and soundedit.chain(self.level(), self.target)):
            self.win.statusBar().showMessage(tr("先選一條有效果的軌道或片段"), 5000)
            return
        self.save_preset(self.library_root())

    def save_preset(self, root, name=None):
        if name is None:
            name, ok = QInputDialog.getText(self.win, tr("存成預設"), tr("名稱："))
            if not ok or not name.strip():
                return
        name = name.strip()
        try:
            if os.path.exists(userlib.sound_preset_path(root, name)) and QMessageBox.question(
                    self.win, tr("存成預設"), tr("已經有「{name}」，要取代它嗎？").format(name=name)) != QMessageBox.Yes:
                return
            userlib.save_sound_preset(root, name, soundedit.preset_entries(soundedit.chain(self.level(), self.target)))
        except (OSError, ValueError) as exc:
            self.win.statusBar().showMessage(tr("存不了預設：{why}").format(why=exc), 6000)
            return
        self.win.refresh_sound_presets(changed=True)

    def delete_preset(self, name, path):
        if QMessageBox.question(self.win, tr("刪除預設"), tr("刪除「{name}」？").format(name=name)) == QMessageBox.Yes:
            try:
                os.remove(path)
            except OSError as exc:
                self.win.statusBar().showMessage(tr("刪不掉：{why}").format(why=exc), 6000)
            self.win.refresh_sound_presets(changed=True)

    def add_bus(self):
        self.win.apply("新增 bus", soundedit.add_bus)

    # -- showing ------------------------------------------------------------------------------------------
    def refresh(self):
        """After an edit, an undo, a level change or a new project."""
        if not self.isVisible():
            return
        if not self.win.proj:
            self.target, self.picked = None, []
            self.close_graph()
            self._build_strips([])
            self.chain.shape = None
            clear_layout(self.chain.list)
            self.chain.add.setEnabled(False)
            return
        level = self.level()
        self.picked = [t for t in self.picked if self._valid(t)]
        if not self._valid(self.target):
            self.target = self.picked[-1] if self.picked else None
        found = {t["id"]: ("track", t["id"]) for t in self.tracks()}
        found.update({b["id"]: ("bus", b["id"]) for b in soundedit.buses(level)})
        targets = [found[i] for i in soundedit.ordered(level, list(found))]
        self._build_strips(targets)
        for strip in self.strips.values():
            strip.show_channel(level)
        for strip in self.strips.values():                    # (after every strip knows its colour)
            strip.show_wire(level)
        self.wires.raise_()
        QTimer.singleShot(0, self.wires.update_if_changed)    # (once the strips are where they will be)
        self.chain.refresh()
        if self.graph_shown and (self.nodes.target != self.target or not self.nodes.refresh()):
            self.close_graph()
        self.show_time()

    def _build_strips(self, targets):
        shape = (tuple(targets), bool(self.win.proj), self.win.level_key() if self.win.proj else None)
        if shape == self._strip_shape:
            return
        self._strip_shape = shape
        self._quiet_under()                             # (another project or level: the editor may have made new ones)
        clear_layout(self.strip_row)
        clear_layout(self.master_slot)
        self.strips = {}
        if not self.win.proj:
            return
        for t in targets:
            self.strips[t] = Strip(self, t)
            self.strip_row.addWidget(self.strips[t])
        add = QPushButton("＋")
        add.setStyleSheet("QPushButton { font-size: 24px; padding: 0; }")
        add.setFocusPolicy(Qt.NoFocus)
        add.setFixedWidth(44)
        add.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        add.setToolTip(tr("新增一條 bus"))
        add.clicked.connect(lambda: self.add_bus())
        self.strip_row.addWidget(add)
        self.strip_row.addStretch()
        master = ("master", "")
        self.strips[master] = Strip(self, master)
        self.master_slot.addWidget(self.strips[master])

    def heard_us(self):
        """The time whose sound is heard now: between two pictures it goes on, as the sound does."""
        return self.win.heard_us()

    def show_time(self):
        self.time_label.setText(self.win.time_lbl.text())

    def set_playing(self, playing):
        self.tick.set_live(playing)
        self.play_btn.setIcon(icons.icon("pause" if playing else "play"))

    def wants_picture(self):
        return self.isVisible() and self.picture.isVisible()

    def picture_width(self):
        """The width in device pixels the picture is shown at, 0 when it does not show (hidden, dragged shut, under
        the enlarged node graph)."""
        pic = self.picture
        if not self.wants_picture() or self.enlarged or pic.width() <= 4 or pic.height() <= 4:
            return 0
        proj = self.win.proj
        aspect = proj["width"] / proj["height"] if proj else 16 / 9
        w = min(pic.width(), pic.height() * aspect) * pic.devicePixelRatioF()
        return math.ceil(w / 16) * 16                      # (in steps: a splitter dragged does not ask for every width)

    def after_frame(self, img):
        """The player showed a frame."""
        self.show_time()
        if img is not None and self.wants_picture():
            self.picture.show_image(img)
        if self.graph_shown and self._graph_moves():
            self.nodes.refresh()
        if self.isVisible() and self.win.proj:
            level = self.level()
            for target, strip in self.strips.items():       # (a fader, a pan or a 靜音 with keyframes follow the playhead)
                if self._valid(target) and strip.moves():
                    strip.show_moving(soundedit.holder(level, target))
        if self.target:
            level = self.level()
            if self._valid(self.target) and any(_moves(e) for e in soundedit.chain(level, self.target)):
                self.chain.refresh()                # (keyframed and bound values follow the playhead)

    def _graph_moves(self):
        try:
            return any(_moves(n) or n["type"] in ("level", "envelope", "scenetime", "lfo") for n in self.nodes.graph()["nodes"].values())
        except (edit.EditError, KeyError):
            return False

    def heard(self, name):
        """What a 電平 → 數值 node ("<effect id>/<node id>") reads at the playhead, or None (not playing)."""
        player = getattr(self.win, "player", None)
        mixer = player.worker.mixer if player else None
        if mixer is None or mixer.engine is None or not getattr(self.win, "playing", False):
            return None
        got = mixer.engine.meters_at(name, int(self.heard_us() * RATE / US))
        return None if got is None else float(got[0])

    def update_meters(self):
        player = getattr(self.win, "player", None)
        mixer = player.worker.mixer if player else None
        engine = mixer.engine if mixer is not None else None
        playing = bool(getattr(self.win, "playing", False))
        if self.win.sound_auto.tracks:
            self.win.sound_auto.sample()                    # (a control being held goes on being recorded)
        sample = int(self.heard_us() * RATE / US) if self.win.proj else 0
        self.tick.set_live(playing)
        for (kind, ident), strip in self.strips.items():
            if engine is not None and playing:
                left, right = engine.level_at(ident or soundfx.MASTER, sample)
                if kind == "master":
                    left, right = left * mixer.master, right * mixer.master
                strip.bars.feed(left, right)
            strip.bars.fall()
        if playing and self.graph_shown:
            self.nodes.show_heard()                         # (電平 → 數值: what they read, between pictures too)
        n = Spectrum.N
        quiet = np.zeros(n, np.float32)
        self.spectrum.feed(engine.output_before(sample + n // 2, n) * mixer.master
                           if engine is not None and playing else quiet)
        drawn = self.chain.drawn()
        if self.graph_shown:
            drawn.update(self.nodes.drawn())
        if engine is not None:
            engine.watched = frozenset(i for i, w in drawn.items() if not isinstance(w, Dynamics))     # (what the next blocks keep)
        for effect_id, widget in drawn.items():
            if isinstance(widget, Dynamics):
                widget.feed_meters(engine.meters_at(effect_id, sample) if engine is not None and playing else None)
                continue
            widget.feed(engine.output_before(sample + n // 2, n, effect_id) if engine is not None and playing else quiet)
