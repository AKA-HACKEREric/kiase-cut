"""The right panel, Lunacy v15's: not one tall card but small cards stacked with gaps - the tabs 設計 / 匯出 in a card of their
own at the top, then one card a section. The stack is as tall as what it holds and scrolls only when that is taller than
the window.

設計
  nothing selected   平台 (the dropdown on the right, a small icon) · 工作區 (swatch, hex, opacity %, reset)
  the artboard       align / distribute · 自訂尺寸 ⌄ presets (+ portrait / landscape / fit) · X Y with flips · W H with the
                     aspect lock · rotation, corner radius, individual / smooth corners · 剪輯內容 — then the cards 自動佈局,
                     圖層 (opacity and blend mode in its title row), 填色, 邊框, 選取範圍, 效果, 佈局指南
  a layer            the same without the presets and 剪輯內容, and a folded 約束條件 card
匯出                 the layer (type, name, colour format; width / height / left / top; colour) · 匯出 rows (scale, suffix,
                     format, delete; + adds one) and 匯出已選擇的 · CSS (copy, expand)

KiaseCut's Inspector cannot be shaped like this (WALLS.md #5): this is a thin panel of its own, reusing the kit's pieces -
inspector.SpinBox (number fields you drag), canvasgeo.Box (X / Y / W / H), fx / edit, and the whole of KiaseCut's 效果 panel
(ui/effects_panel.py EffectsPanel: every built-in effect, node effects, 套用至背景 / 隱藏本體) inside the 效果 card.
"""
import json
import os

from PySide6.QtCore import QPointF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                               QMenu, QScrollArea, QSizePolicy, QTabBar, QToolButton, QVBoxLayout, QWidget)

from kiasecut import assets, components, edit, project, theme
from kiasecut.i18n import N_, tr
from kiasecut.ui.effects_panel import EffectsPanel
from kiasecut.ui.inspector import SpinBox
from kiasecut.canvasgeo import Box

from . import boardpaint, document, fontlist, options
from .cards import GAP, Card, drawn_icon

BLENDS = [(m, m.replace("_", " ").title()) for m in edit.BLEND_MODES]
ALIGN_H = (("left", N_("靠左")), ("hcenter", N_("水平置中")), ("right", N_("靠右")))
ALIGN_V = (("top", N_("靠上")), ("vcenter", N_("垂直置中")), ("bottom", N_("靠下")))
PLATFORMS = (N_("網頁"), "iOS", "Android")
# the common sizes an artboard is offered (name, width, height): the size presets of a picked artboard, the artboard tool's card
SIZES = (("iPhone 15", 393, 852), ("Android", 360, 800), ("iPad", 834, 1194), ("Desktop", 1440, 1024), ("MacBook", 1512, 982),
         ("Full HD", 1920, 1080), ("A4", 595, 842), (N_("Instagram 貼文"), 1080, 1080), (N_("Instagram 限時動態"), 1080, 1920),
         (N_("YouTube 縮圖"), 1280, 720))
EXPORT_FORMATS = options.EXPORT_FORMATS
SLICES = ((1.0, ""), (2.0, "@2x"), (3.0, "@3x"))        # 1x 2x 3x: the three sizes a screen design is handed over in
COLOR_FORMATS = ("HEX", "RGB", "HSL")
ARTBOARD = "@artboard"                          # (the selection when the artboard itself is picked)
PAINT_NAMES = {"linear": N_("線性漸變"), "radial": N_("放射漸變"), "angular": N_("角度漸變"), "diamond": N_("菱形漸變"),
               "image": N_("圖片")}
COLOUR_PRE = {"color": "fill", "stroke_color": "stroke"}       # (a paint row's colour key -> its asset prefix)


def all_sizes():
    """The sizes an artboard is offered: the user's own presets (options.user_sizes), then the common ones (SIZES)."""
    return list(options.user_sizes()) + list(SIZES)


def hexof(v):
    """A colour as #rrggbb: a built-in asset's are strings, a text's [r, g, b] 0 - 1 (WALLS.md #6)."""
    if isinstance(v, str):
        return v if v.startswith("#") else "#" + v
    try:
        return QColor.fromRgbF(*[float(x) for x in v[:3]]).name()
    except (TypeError, ValueError):
        return "#ffffff"


def rgba_hex(col):
    """#rrggbb, or #rrggbbaa when it is see-through (a built-in asset's colours: assets.clean_color)."""
    c = QColor(col)
    return c.name() if c.alpha() == 255 else c.name() + f"{c.alpha():02x}"


def qcolour(text):
    """A colour from #rrggbb / #rrggbbaa (alpha last, as assets.py writes it)."""
    t = str(text)
    if len(t) == 9 and t.startswith("#"):
        c = QColor(t[:7])
        c.setAlpha(int(t[7:], 16))
        return c
    return QColor(t)


def fmt_colour(col, f):
    c = QColor(col)
    return {"HEX": c.name().upper(), "RGB": f"rgb({c.red()}, {c.green()}, {c.blue()})",
            "HSL": f"hsl({max(0, c.hslHue())}, {round(c.hslSaturationF() * 100)}%, {round(c.lightnessF() * 100)}%)"}[f]


def is_boolean(c):
    return project.is_group(c) and bool((c.get("matte") or {}).get("boolean"))


def icon_button(name, tip="", slot=None, enabled=True, checkable=False, text=None):
    b = QToolButton()
    if text is not None:
        b.setText(text)
    else:
        b.setIcon(drawn_icon(name))
    b.setAutoRaise(True)
    b.setToolTip(tip)
    b.setEnabled(enabled)
    b.setCheckable(checkable)
    b.setFixedSize(max(24, b.fontMetrics().horizontalAdvance(text) + 10) if text else 24, 24)
    if slot is not None:
        (b.toggled if checkable else b.clicked).connect(slot)
    return b


class TrimSpin(SpinBox):
    """A number field that writes its decimals only where the value has them: 138, 138.5 (a layer moved with Ctrl is off
    the whole px, and it shows)."""

    def textFromValue(self, v):
        text = f"{v:.{self.decimals()}f}"
        return text.rstrip("0").rstrip(".") if "." in text else text

class Section(Card):
    """One card: a title row (its words, then what sits at its right) and a body. folded: the body starts closed, the title
    row has a chevron."""

    def __init__(self, title, right=(), folded=None, parent=None):
        super().__init__("section", parent)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 8, 8)
        lay.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(2)
        self.title = QLabel(title)
        self.title.setStyleSheet(theme.sheet("font-weight: bold;"))
        head.addWidget(self.title)
        head.addStretch(1)
        for w in right:
            head.addWidget(w)
        self.fold = None
        if folded is not None:
            self.fold = icon_button("chevron", tr("展開 / 收起"), checkable=True)
            self.fold.setChecked(not folded)
            head.addWidget(self.fold)
        lay.addLayout(head)
        self.body = QWidget()
        self.form = QVBoxLayout(self.body)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setSpacing(4)
        lay.addWidget(self.body)
        if self.fold is not None:
            self.body.setVisible(self.fold.isChecked())
            self.fold.toggled.connect(self.body.setVisible)
        self.head = head


def board_clip(lvl):
    """An artboard as a clip of its own effects (design_effects), what the 效果 panel and edit's effect functions work on."""
    return {"id": ARTBOARD, "type": "compound", "name": lvl.get("name") or "", "start_us": 0,
            "duration_us": int(lvl.get("duration_us") or 1), "source_start_us": 0, "transform": {},
            "effects": lvl.get("design_effects") or []}


def on_board(level, fn):
    """fn(a level holding only the artboard as a clip - board_clip -, ARTBOARD): an edit of KiaseCut's that finds a clip in a
    level, done to the artboard's own effects; they are written back to it (design_effects)."""
    c = board_clip(level)
    c["effects"] = json.loads(json.dumps(c["effects"]))
    fake = {"width": level["width"], "height": level["height"], "duration_us": c["duration_us"], "static": True,
            "tracks": [{"id": "t", "kind": "video", "name": "", "clips": [c]}]}
    out = fn(fake, ARTBOARD)
    if c.get("effects"):
        level["design_effects"] = c["effects"]
    else:
        level.pop("design_effects", None)
    return out


def set_board_paint(level, changes):
    """{asset key: value} on an artboard's own paint (boardpaint): its colour and fill switch as ever (design_fill,
    design_fill_on), the rest in design_paint - each value as a 矩形 keeps it (assets.clean)."""
    paint = dict(level.get("design_paint") or {})
    for k, v in changes.items():
        if k == "color":
            level["design_fill"] = assets.hex_of(assets.to_rgba(v))
        elif k == "fill":
            level["design_fill_on"] = bool(v)
        elif k in boardpaint.KEYS:
            paint[k] = assets.clean(k, v)
        else:
            raise edit.EditError(f"an artboard has no {k}")
    level["design_paint"] = paint


class Swatch(QPushButton):
    """A colour square: a click opens the colour picker (DesignPanel.pick)."""

    def __init__(self, colour="#ffffff"):
        super().__init__()
        self.setFixedSize(22, 22)
        self.set(colour)

    def set(self, colour):
        self.colour = colour
        c = qcolour(colour)
        self.setStyleSheet(f"background: rgba({c.red()}, {c.green()}, {c.blue()}, {c.alpha()}); border: 1px solid #555;")

    def set_gradient(self, stops):
        """The swatch showing a gradient's stops [(position, colour)] from left to right."""
        self.colour = assets.hex_of(stops[0][1])
        parts = []
        for x, col in stops:
            r, g, b, a = (round(min(1.0, max(0.0, v)) * 255) for v in assets.to_rgba(col))
            parts.append(f"stop:{min(1.0, max(0.0, float(x))):.4f} rgba({r}, {g}, {b}, {a})")
        self.setStyleSheet("background: qlineargradient(x1:0, y1:0, x2:1, y2:0, " + ", ".join(parts) + "); border: 1px solid #555;")


class DesignPanel(QWidget):
    """The stack of cards (a widget with no look of its own: the cards are what show)."""
    heightChanged = Signal()

    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        self.clip_ids = []
        self.kind = None                         # "none" / "artboard" / "layer"
        self._key = None
        self.fields = {}
        self.aspect_locked = False
        self.show_all_colours = False
        self.colour_format = "HEX"
        self.export_rows = [{"scale": options.get("export_scale"), "suffix": "", "format": options.get("export_format")}]    # (偏好設定 > 儲存與匯出)
        self.new_size = (options.get("new_width"), options.get("new_height"))     # the size typed for a new artboard (the artboard tool's card; 偏好設定 > 新文件)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(GAP)
        self.tab_card = Card("tabs")
        tl = QHBoxLayout(self.tab_card)
        tl.setContentsMargins(6, 4, 6, 4)
        self.tabs = QTabBar()
        self.tabs.setExpanding(True)
        self.tabs.setDrawBase(False)
        for name in (tr("設計"), tr("匯出")):
            self.tabs.addTab(name)
        self.tabs.currentChanged.connect(lambda _i: (setattr(self, "_key", None), self.refresh()))
        tl.addWidget(self.tabs)
        lay.addWidget(self.tab_card)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; } QScrollArea > QWidget > QWidget { background: transparent; }")
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay.addWidget(self.scroll, 1)
        # KiaseCut's 效果 panel, made once and moved into each new 效果 card
        self.effects = EffectsPanel()
        self.effects.setMinimumWidth(0)                     # (it asks for KiaseCut's side panel's width)
        self.effects.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.column = None

    # -- how tall it wants to be -----------------------------------------------------------------------
    def content_height(self):
        """The tabs' card and every card under it, at the width they have (words wrap): what the stack wants."""
        col = 0
        if self.column is not None:
            lay = self.column.layout()
            w = self.scroll.viewport().width() or self.width() or 284
            col = lay.heightForWidth(w) if lay.hasHeightForWidth() else lay.sizeHint().height()
        return self.tab_card.sizeHint().height() + GAP + col + 4

    def wanted_width(self, base):
        """base, or wider while the 效果 card holds effects: KiaseCut's effect form needs ~350 px (its labels, number fields,
        ◆ and 使用遮罩 in one row) and clips its fields when squeezed (WALLS.md #5)."""
        clips = self.win.session.selected_clips()
        if self.kind == "artboard":
            clips = [self.board_clip()]
        if self.tabs.currentIndex() != 0 or self.kind not in ("layer", "artboard") or not any(c.get("effects") for c in clips):
            return base
        bar = self.scroll.verticalScrollBar().sizeHint().width()
        return max(base, self.effects.minimumSizeHint().width() + 20 + bar)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if e.size().width() != e.oldSize().width():
            self.heightChanged.emit()

    # -- the selection ---------------------------------------------------------------------------------
    def refresh(self):
        s = self.win.session
        clips = s.selected_clips()
        art = getattr(s, "artboard_selected", False)
        sl = self.win.picked_slice()
        self.kind = "tool" if self.win.tool == "artboard" else "slice" if sl else "artboard" if art else "layer" if clips else "none"
        c = clips[0] if clips else None
        a = (c or {}).get("asset") or {}
        # (the 設計 tab is laid out the same for any layer of a kind - picking another one fills it in, 60 ms of widgets
        #  spared; the 匯出 tab names the layers)
        texts = bool(clips) and all(k.get("text") for k in clips)
        holder, _g = self.win.layout_holder() if self.tabs.currentIndex() == 0 else (None, None)
        laid = (holder is not None, isinstance((holder or {}).get("auto_layout"), dict), self.win.layout_parent() is not None)
        which = tuple(k["id"] for k in clips) if self.tabs.currentIndex() == 1 else \
            (len(clips) >= 2, bool(a) or bool((c or {}).get("text")), texts,
             tuple((sid, st.get("name")) for sid, st in (s.root.get("text_styles") or {}).items()) if texts else (),
             len(fontlist.get().fonts) if texts else 0)
        comp = components.of_clip(c) if c is not None and len(clips) == 1 else None
        inst = (c["compound_id"], tuple((p["id"], p["kind"], p["name"]) for p in components.params(comp)),
                tuple((k, document.label_of(s.root, k)) for k in document.components(s.root))) if comp else None
        key = (self.kind, self.tabs.currentIndex(), which, laid, c and c["type"], s.kid, self.show_all_colours,
               len(self.export_rows), len(s.boards()) > 1, inst, len(s.picked_boards()) >= 2,
               tuple((g["type"], g.get("align", "stretch")) for g in document.grids(s.level())) if art else (),
               (sl[0], sl[1]["id"]) if sl else None, bool(document.slices_of_page(s.root, s.page)))
        self.clip_ids = [k["id"] for k in clips]
        if key != self._key:
            self._key = key
            self._rebuild()
        self._fill()
        if self.kind == "layer" and self.tabs.currentIndex() == 0:
            self.effects.show_clips(clips, s.frame_us, s.root["fps"])
        elif self.kind == "artboard" and self.tabs.currentIndex() == 0:
            self.effects.show_clips([self.board_clip()], s.frame_us, s.root["fps"])
        QTimer.singleShot(0, self.heightChanged.emit)          # (measured again once the cards have laid out)

    def _rebuild(self):
        self.fields = {}
        for w in (self.effects, self.effects.add_btn, self.effects.cat_bar):
            if w.parent() is not None:
                w.setParent(None)                            # (kept: they go into the new 效果 card)
        col = QWidget()
        col.setAttribute(Qt.WA_TranslucentBackground)
        self.form = QVBoxLayout(col)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setSpacing(GAP)
        s = self.win.session
        clips = s.selected_clips()
        if self.tabs.currentIndex() == 1:
            self._build_export(clips)
        elif self.kind == "none":
            self._build_nothing()
        elif self.kind == "tool":
            self._build_sizes()
        elif self.kind == "slice":
            self._build_slice()
        else:
            self._build_layer(clips)
        self.form.addStretch(1)
        for box in col.findChildren(QComboBox):             # (a combo's longest item must not set the column's width)
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(4)
        self.scroll.setWidget(col)
        self.column = col
        self.heightChanged.emit()

    def add(self, section):
        self.form.addWidget(section)
        return section

    def number(self, key, label, lo, hi, step=1.0, decimals=0, suffix="", enabled=True, tip=None):
        """A labelled number field (inspector.SpinBox): self.fields[key]; edited -> self.set_value(key, value). decimals
        shown only where the value has them (12, 12.5)."""
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        if label:
            tag = QLabel(label)
            tag.setStyleSheet(theme.sheet("color: @text_muted;"))
            tag.setFixedWidth(14)
            lay.addWidget(tag)
        sp = TrimSpin()
        sp.set_limits(lo, hi)
        sp.setDecimals(decimals)
        sp.setSingleStep(step)
        sp.setSuffix(suffix)
        sp.setButtonSymbols(SpinBox.NoButtons)
        sp.edited.connect(lambda v, k=key: self.set_value(k, v))
        sp.setEnabled(enabled)
        lay.addWidget(sp, 1)
        self.fields[key] = sp
        if tip:
            box.setToolTip(tip)
        return box

    def swatch(self, key):
        sw = Swatch()
        sw.clicked.connect(lambda _=False, k=key, b=sw: self.pick(k, b))
        self.fields[key] = sw
        return sw

    # -- nothing selected ------------------------------------------------------------------------------
    def _build_nothing(self):
        sec = self.add(Section(tr("平台"), [icon_button("settings", tr("平台的尺寸預設"), enabled=False)]))
        plat = QComboBox()
        for p in PLATFORMS:
            plat.addItem(tr(p), p)
        plat.activated.connect(lambda i: self.win.set_platform(plat.itemData(i)))
        self.fields["platform"] = plat
        sec.head.insertWidget(2, plat)
        sec.body.hide()
        sec = self.add(Section(tr("工作區"), [icon_button("styles", tr("工作區的顏色"), enabled=False)]))
        row = QHBoxLayout()
        row.addWidget(self.swatch("workspace"))
        self.fields["workspace_hex"] = QLabel()
        row.addWidget(self.fields["workspace_hex"], 1)
        row.addWidget(self.number("workspace_opacity", "", 0, 100, 1, 0, "%"))
        row.addWidget(icon_button("reset", tr("回到預設"), lambda: self.win.set_workspace(None, 100)))
        sec.form.addLayout(row)

    # -- the artboard tool: the sizes a new artboard can be given (it is put where it covers no other) -----------------
    def _build_sizes(self):
        sec = self.add(Section(tr("畫板")))
        self.fields["sizes"] = []
        for name, w, h in all_sizes():
            b = QPushButton(f"{tr(name)}  {w} × {h}")
            b.setStyleSheet("QPushButton { text-align: left; padding: 3px 8px; border-radius: 0; }")
            b.clicked.connect(lambda _=False, size=(w, h): self.win.new_artboard(size))
            sec.form.addWidget(b)
            self.fields["sizes"].append(b)
        row = QHBoxLayout()
        row.addWidget(self.number("new_w", "W", 1, 16384), 1)
        row.addWidget(self.number("new_h", "H", 1, 16384), 1)
        add = icon_button("plus", tr("新增畫板"), lambda: self.win.new_artboard(self.new_size))
        self.fields["new_add"] = add
        row.addWidget(add)
        sec.form.addLayout(row)

    # -- the artboard or a layer -----------------------------------------------------------------------
    def _build_layer(self, clips):
        art = self.kind == "artboard"
        c = clips[0] if clips else None
        a = (c or {}).get("asset") or {}
        if not art and len(clips) == 1 and components.of_clip(c):
            self._build_instance(c)
        pos = self.add(Section(tr("畫板") if art else tr("位置")))
        pos.title.hide()
        row = QHBoxLayout()
        row.setSpacing(1)
        many = len(self.win.session.picked_boards()) >= 2 if art else len(clips) >= 2
        for how, name in ALIGN_H:
            row.addWidget(icon_button("align_" + how, tr(name), lambda _=False, h=how: self.win.align(h), enabled=many or not art))
        dist = icon_button("dist_h", tr("水平平均分佈（選兩個以上）"), lambda: self.win.distribute("x"), enabled=many)
        self.fields["dist_h"] = dist
        row.addWidget(dist)
        row.addSpacing(6)
        for how, name in ALIGN_V:
            row.addWidget(icon_button("align_" + how, tr(name), lambda _=False, h=how: self.win.align(h), enabled=many or not art))
        dist = icon_button("dist_v", tr("垂直平均分佈（選兩個以上）"), lambda: self.win.distribute("y"), enabled=many)
        self.fields["dist_v"] = dist
        row.addWidget(dist)
        row.addStretch(1)
        pos.form.addLayout(row)
        if many:                                               # 間距: the same gap between every two, typed (Figma's tidy up)
            row = QHBoxLayout()
            gap_h = self.number("gap_x", "↔", -1e5, 1e5, decimals=2)
            gap_h.setToolTip(tr("水平間距：每兩個之間都是這個距離"))
            gap_v = self.number("gap_y", "↕", -1e5, 1e5, decimals=2)
            gap_v.setToolTip(tr("垂直間距：每兩個之間都是這個距離"))
            row.addWidget(gap_h, 1)
            row.addWidget(gap_v, 1)
            row.addSpacing(30)
            pos.form.addLayout(row)
        if art:
            row = QHBoxLayout()
            preset = QComboBox()
            preset.addItem(tr("自訂尺寸"), None)
            for name, w, h in all_sizes():
                preset.addItem(f"{tr(name)}  {w} × {h}", (w, h))
            preset.activated.connect(lambda i: preset.itemData(i) and self.set_value("preset", preset.itemData(i)))
            self.fields["preset"] = preset
            row.addWidget(preset, 1)
            keep = icon_button("plus", tr("把這個尺寸存成預設"), lambda: self.toggle_size_preset())
            self.fields["save_size"] = keep
            row.addWidget(keep)
            row.addWidget(icon_button("portrait", tr("直向"), lambda: self.set_value("portrait", True)))
            row.addWidget(icon_button("landscape", tr("橫向"), lambda: self.set_value("landscape", True)))
            row.addWidget(icon_button("fit", tr("符合內容：畫板縮放到剛好包住裡面的圖層"), self.win.fit_artboard_to_content))
            pos.form.addLayout(row)
        g = QGridLayout()
        g.setHorizontalSpacing(6)
        g.addWidget(self.number("X", "X", -1e6, 1e6, decimals=2), 0, 0)           # (an artboard's: where it is on the page)
        g.addWidget(self.number("Y", "Y", -1e6, 1e6, decimals=2), 0, 1)
        flips = QHBoxLayout()
        flips.setSpacing(0)
        flips.addWidget(icon_button("flip_h", tr("水平翻轉"), lambda: self.flip("flip_h"), enabled=not art))
        flips.addWidget(icon_button("flip_v", tr("垂直翻轉"), lambda: self.flip("flip_v"), enabled=not art))
        g.addLayout(flips, 0, 2)
        g.addWidget(self.number("W", "W", 0, 1e5, decimals=2), 1, 0)
        g.addWidget(self.number("H", "H", 0, 1e5, decimals=2), 1, 1)
        lock = icon_button("link" if self.aspect_locked else "unlink", tr("鎖定長寬比"), checkable=True)
        lock.setChecked(self.aspect_locked)

        def locked(on, b=lock):
            self.aspect_locked = on
            b.setIcon(drawn_icon("link" if on else "unlink"))
        lock.toggled.connect(locked)
        self.fields["aspect"] = lock
        g.addWidget(lock, 1, 2)
        g.addWidget(self.number("rotation", "∠", -3600, 3600, 1, 1, "°", enabled=not art), 2, 0)
        g.addWidget(self.number("radius", "◜", 0, 8192, enabled=art or "radius" in a), 2, 1)
        corners = QHBoxLayout()
        corners.setSpacing(0)
        corners.addWidget(icon_button("corners", tr("個別圓角（KiaseCut 的形狀只有一個圓角）"), enabled=False))
        corners.addWidget(icon_button("smooth", tr("平滑圓角（尚未實作）"), enabled=False))
        g.addLayout(corners, 2, 2)
        g.setColumnStretch(0, 1)
        g.setColumnStretch(1, 1)
        pos.form.addLayout(g)
        if art:
            clip = QCheckBox(tr("剪輯內容"))
            clip.clicked.connect(lambda on: self.set_value("clip_content", bool(on)))
            self.fields["clip_content"] = clip
            pos.form.addWidget(clip)
        else:
            sec = self.add(Section(tr("約束條件"), folded=True))
            sec.form.addWidget(self._note(tr("KiaseCut 的模型沒有約束條件（WALLS.md #10）")))
        self._build_layout()
        opacity = self.number("opacity", "", 0, 100, 1, 0, "%")
        opacity.setFixedWidth(64)
        blend = QComboBox()
        for m, name in BLENDS:
            blend.addItem(name, m)
        blend.activated.connect(lambda i: self.set_value("blend", blend.itemData(i)))
        self.fields["blend"] = blend
        self.add(Section(tr("圖層"), [opacity, blend]))
        if not art and clips and all(k.get("text") for k in clips):
            self._build_text()
        paint = art or bool(a) or bool((c or {}).get("text"))
        fill = self.add(Section(tr("填色"), [icon_button("styles", tr("顏色樣式（尚未實作）"), enabled=False),
                                             icon_button("plus", tr("加入填色（只能有一個：WALLS.md #6）"),
                                                         lambda: self.set_value("fill", True), enabled=paint)]))
        if paint:
            fill.form.addLayout(self._paint_row("color", "fill", paint))
        else:
            fill.form.addWidget(self._note(tr("群組沒有自己的填色：選它裡面的圖層（KiaseCut 的群組只是容器）")))
        stroke = self.add(Section(tr("邊框"), [icon_button("plus", tr("加入邊框"), lambda: self.set_value("stroke_on", True),
                                                           enabled=paint)]))
        if paint:
            row = self._paint_row("stroke_color", "stroke_on", paint)
            row.insertWidget(2, self.number("stroke", "", 0, 1000, 1, 1))
            stroke.form.addLayout(row)
        elif not art:
            stroke.form.addWidget(self._note(tr("群組沒有自己的邊框")))
        used = self.add(Section(tr("選取範圍")))
        more = QLabel(f"<a href='#'>{tr('收起') if self.show_all_colours else tr('顯示全部')}</a>")
        more.linkActivated.connect(lambda _l: self.toggle_colours())
        used.head.insertWidget(2, more)
        self.fields["used"] = used
        self.fields["used_more"] = more
        ef = self.effects
        ef.add_btn.setText("")                               # (its ＋ 新增效果: the card's ＋; the menu is KiaseCut's, every built-in effect)
        ef.add_btn.setIcon(drawn_icon("plus"))
        ef.add_btn.setAutoRaise(True)
        ef.add_btn.setToolTip(tr("新增效果（KiaseCut 的全部內建效果、節點效果、路徑效果）"))
        ef.add_btn.setEnabled(True)
        fx = self.add(Section(tr("效果"), [ef.add_btn]))
        fx.form.addWidget(ef.cat_bar)                          # (視覺 / 路徑: shown by EffectsPanel for an outline)
        fx.form.addWidget(ef)
        ef.show()
        if art:
            self._build_grids()

    # -- 佈局指南: the artboard's layout grids (document.grids), each a row or two ----------------------------------------
    GRID_NAMES = (("grid", N_("方格")), ("columns", N_("欄")), ("rows", N_("列")))
    GRID_ALIGNS = {"columns": (("stretch", N_("延展")), ("start", N_("靠左")), ("center", N_("置中")), ("end", N_("靠右"))),
                   "rows": (("stretch", N_("延展")), ("start", N_("靠上")), ("center", N_("置中")), ("end", N_("靠下")))}

    def _build_slice(self):
        """A slice picked: its name and where it is on its artboard (px), and a way to delete it."""
        win = self.win
        sec = self.add(Section(tr("切圖"), [icon_button("trash", tr("刪除切圖"), win.remove_slice)]))
        name = QLineEdit()
        name.editingFinished.connect(lambda e=name: win.set_slice("name", e.text()))
        self.fields["sl:name"] = name
        sec.form.addWidget(name)
        g = QGridLayout()
        g.setHorizontalSpacing(6)
        g.addWidget(self.number("sl:x", "X", -1e6, 1e6), 0, 0)
        g.addWidget(self.number("sl:y", "Y", -1e6, 1e6), 0, 1)
        g.addWidget(self.number("sl:w", "W", 1, 1e5), 1, 0)
        g.addWidget(self.number("sl:h", "H", 1, 1e5), 1, 1)
        sec.form.addLayout(g)
        sec.form.addWidget(self._note(tr("在「匯出」分頁匯出這一塊。")))

    def toggle_size_preset(self, name=None):
        """The + beside the size presets: the artboard's size kept as a preset of the user's (name: asked when None), or -
        when it is one of theirs already - taken out of them."""
        lvl = self.win.session.level()
        size = (lvl["width"], lvl["height"])
        mine = options.user_sizes()
        if any((w, h) == size for _n, w, h in mine):
            options.set_user_sizes([x for x in mine if (x[1], x[2]) != size])
        else:
            if name is None:
                from PySide6.QtWidgets import QInputDialog
                name, ok = QInputDialog.getText(self, tr("存成預設"), tr("名稱"), text=lvl.get("name") or f"{size[0]} × {size[1]}")
                if not ok:
                    return
            name = str(name).strip() or f"{size[0]} × {size[1]}"
            options.set_user_sizes(mine + [(name, *size)])
        self._key = None                                     # (the presets' list made again)
        self.refresh()

    def _build_grids(self):
        win = self.win
        sec = self.add(Section(tr("佈局指南"), [icon_button("plus", tr("新增佈局指南"), win.add_grid)]))
        self.fields["grid_section"] = sec
        for i, g in enumerate(document.grids(win.session.level())):
            row = QHBoxLayout()
            row.setSpacing(4)
            eye = icon_button("eye", tr("顯示 / 隱藏"), checkable=True)
            eye.toggled.connect(lambda on, i=i: win.set_grid(i, "visible", on))
            self.fields[f"grid{i}:visible"] = eye
            row.addWidget(eye)
            kind = QComboBox()
            for key, name in self.GRID_NAMES:
                kind.addItem(tr(name), key)
            kind.activated.connect(lambda j, i=i, b=kind: win.set_grid(i, "type", b.itemData(j)))
            self.fields[f"grid{i}:type"] = kind
            row.addWidget(kind, 1)
            if g["type"] == "grid":
                row.addWidget(self.number(f"grid{i}:size", "▦", 1, 4096, tip=tr("格子大小")), 1)
            else:
                row.addWidget(self.number(f"grid{i}:count", "#", 1, 1000, tip=tr("數量")), 1)
            sw = self.swatch(f"grid{i}:color")
            row.addWidget(sw)
            row.addWidget(icon_button("trash", tr("刪除這個佈局指南"), lambda _=False, i=i: win.remove_grid(i)))
            sec.form.addLayout(row)
            if g["type"] == "grid":
                continue
            row = QHBoxLayout()
            row.setSpacing(4)
            how = QComboBox()
            for key, name in self.GRID_ALIGNS[g["type"]]:
                how.addItem(tr(name), key)
            how.activated.connect(lambda j, i=i, b=how: win.set_grid(i, "align", b.itemData(j)))
            self.fields[f"grid{i}:align"] = how
            row.addWidget(how, 1)
            if g.get("align", "stretch") == "stretch":
                row.addWidget(self.number(f"grid{i}:margin", "⇤", -1e4, 1e4, tip=tr("邊距")), 1)
            else:
                row.addWidget(self.number(f"grid{i}:width", "W" if g["type"] == "columns" else "H", 0, 1e5, tip=tr("每一欄／列的寬度")), 1)
                row.addWidget(self.number(f"grid{i}:offset", "⇤", -1e4, 1e4, tip=tr("偏移")), 1)
            row.addWidget(self.number(f"grid{i}:gutter", "⇿", 0, 1e4, tip=tr("間距")), 1)
            sec.form.addLayout(row)

    def _fill_grids(self):
        for i, g in enumerate(document.grids(self.win.session.level())):
            f = self.fields
            eye = f.get(f"grid{i}:visible")
            if eye is None:
                continue
            on = bool(g.get("visible", True))
            eye.blockSignals(True)
            eye.setChecked(on)
            eye.setIcon(drawn_icon("eye" if on else "eye_off"))
            eye.blockSignals(False)
            for key in ("type", "align"):
                box = f.get(f"grid{i}:{key}")
                if box is not None:
                    box.setCurrentIndex(max(0, box.findData(g.get(key, "stretch"))))
            for key in ("size", "count", "margin", "width", "offset", "gutter"):
                sp = f.get(f"grid{i}:{key}")
                if sp is not None and not sp.hasFocus():
                    sp.show_value(float(g.get(key, 0) or 0))
            sw = f.get(f"grid{i}:color")
            if sw is not None:
                sw.set(g.get("color") or document.GRID_COLOURS[g["type"]])

    # -- 文字: the font and its 樣式, size, spacing, alignment, how the box is sized, OpenType; 段落樣式 --------------------
    TEXT_UNIT = 11.13                                    # (textlayout.PX_PER_FONT_UNIT: a size of 1 is this many px of a 1080-high canvas)

    def _build_text(self):
        f = self.fields
        sec = self.add(Section(tr("文字"), [self._style_button()]))
        f["text_section"] = sec
        f["text_style"] = QLabel()
        f["text_style"].setStyleSheet(theme.sheet("color: @text_muted;"))
        sec.form.addWidget(f["text_style"])
        family = QComboBox()
        family.setMaxVisibleItems(20)
        for name in fontlist.get().families():
            family.addItem(name, name)
        family.activated.connect(lambda i: self._family_chosen(family.itemData(i)))
        f["txt_family"] = family
        sec.form.addWidget(family)
        row = QHBoxLayout()
        style = QComboBox()
        style.activated.connect(lambda i: self.set_value("txt:font_path", style.itemData(i)))
        f["txt_style"] = style
        row.addWidget(style, 1)
        row.addWidget(self.number("txt:size_px", "", 0.5, 4000, 1, 1, " px"))
        sec.form.addLayout(row)
        g = QGridLayout()
        g.setHorizontalSpacing(6)
        g.addWidget(self.number("txt:line_spacing", "↕", -100, 1000, 5, 0, "%"), 0, 0)
        g.addWidget(self.number("txt:letter_spacing", "↔", -100, 1000, 1, 1, "%"), 0, 1)
        g.addWidget(self.number("txt:space_after", "¶", 0, 10000, 1, 0, " px"), 0, 2)
        sec.form.addLayout(g)
        row = QHBoxLayout()
        row.setSpacing(1)
        for how, glyph, tip in (("left", "⇤", tr("靠左")), ("center", "⇔", tr("置中")), ("right", "⇥", tr("靠右")),
                                ("justify", "☰", tr("左右對齊"))):
            b = icon_button("", tip, lambda _=False, h=how: self.set_value("txt:align", h), checkable=False, text=glyph)
            f["txt_align_" + how] = b
            row.addWidget(b)
        row.addStretch(1)
        sizing = QComboBox()
        for key, name in (("auto", tr("自動寬度")), ("height", tr("自動高度")), ("fixed", tr("固定大小"))):
            sizing.addItem(name, key)
        sizing.activated.connect(lambda i: self.set_value("txt:sizing", sizing.itemData(i)))
        f["txt_sizing"] = sizing
        row.addWidget(sizing)
        sec.form.addLayout(row)
        ot = self.add(Section("OpenType", folded=True))
        f["ot_section"] = ot
        grid = QGridLayout()
        for i, (tag, name) in enumerate((("tnum", tr("等寬數字")), ("onum", tr("舊式數字")), ("smcp", tr("小型大寫")),
                                         ("c2sc", tr("大寫也小型")), ("zero", tr("斜線零")), ("case", tr("大寫用符號")))):
            box = QCheckBox(name)
            box.clicked.connect(lambda on, t=tag: self.set_value("txt:feature", (t, bool(on))))
            f["ot_" + tag] = box
            grid.addWidget(box, i // 2, i % 2)
        ot.form.addLayout(grid)
        row = QHBoxLayout()
        sets = QComboBox()
        sets.addItem(tr("風格組：無"), "")
        for i in range(1, 21):
            sets.addItem(f"ss{i:02d}", f"ss{i:02d}")
        sets.activated.connect(lambda i: self.set_value("txt:set", sets.itemData(i)))
        f["ot_set"] = sets
        row.addWidget(sets, 1)
        kern = QCheckBox(tr("字距調整"))
        kern.clicked.connect(lambda on: self.set_value("txt:kerning", bool(on)))
        f["ot_kerning"] = kern
        row.addWidget(kern)
        ot.form.addLayout(row)

    def _style_button(self):
        """段落樣式 ▾: the document's styles to follow, and 建立 / 更新 / 還原 / 解除 / 重新命名 / 刪除."""
        b = QToolButton()
        b.setIcon(drawn_icon("styles"))
        b.setAutoRaise(True)
        b.setToolTip(tr("段落樣式"))
        b.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(b)
        menu.aboutToShow.connect(lambda m=menu: self._fill_style_menu(m))
        b.setMenu(menu)
        self.fields["text_style_button"] = b
        return b

    def _fill_style_menu(self, m):
        from . import textstyles
        m.clear()
        root = self.win.session.root
        clips = self.win.session.selected_clips()
        spec = clips[0]["text"] if clips else {}
        sid, st = textstyles.style_of(root, spec)
        for k, style in textstyles.styles(root).items():
            a = m.addAction(style["name"], lambda k=k: self.win.text_style("apply", k))
            a.setCheckable(True)
            a.setChecked(k == sid)
        if textstyles.styles(root):
            m.addSeparator()
        m.addAction(tr("建立樣式…"), lambda: self.win.text_style("create"))
        if st is not None:
            over = bool(textstyles.overrides(root, spec))
            m.addAction(tr("更新樣式"), lambda: self.win.text_style("update")).setEnabled(over)
            m.addAction(tr("還原成樣式"), lambda: self.win.text_style("reset")).setEnabled(over)
            m.addAction(tr("解除樣式"), lambda: self.win.text_style("detach"))
            m.addSeparator()
            m.addAction(tr("重新命名樣式…"), lambda: self.win.text_style("rename"))
            m.addAction(tr("刪除樣式"), lambda: self.win.text_style("delete"))

    def _family_chosen(self, family):
        """A font family picked: its regular face (else its first)."""
        styles = fontlist.get().styles(family)
        if styles:
            path = next((p for st, p in styles if st.lower() in ("regular", "normal", "book")), styles[0][1])
            self.set_value("txt:font_path", path)

    def _fill_text(self, clips, lvl):
        from . import textstyles
        f = self.fields
        t = clips[0]["text"]
        H = lvl["height"]
        same = lambda key, d=None: t.get(key, d) if all(k["text"].get(key, d) == t.get(key, d) for k in clips) else None
        root = self.win.session.root
        _sid, st = textstyles.style_of(root, t)
        over = textstyles.overrides(root, t) if st is not None else []
        f["text_style"].setText((st["name"] + (" *" if over else "")) if st is not None else "")
        f["text_style"].setVisible(st is not None)
        path = same("font_path")
        family, style = fontlist.get().of_path(path)
        for box in (f["txt_family"], f["txt_style"]):
            box.blockSignals(True)
        fam = f["txt_family"]
        fam.setCurrentIndex(fam.findData(family) if family else -1)
        sty = f["txt_style"]
        sty.clear()
        for name, p in fontlist.get().styles(family) if family else ():
            sty.addItem(name, p)
        sty.setCurrentIndex(sty.findData((path or "").replace("\\", "/")))
        for box in (f["txt_family"], f["txt_style"]):
            box.blockSignals(False)
        num = lambda v: v if isinstance(v, (int, float)) else None
        size = num(same("size", 5.0))
        vals = {"txt:size_px": None if size is None else size * self.TEXT_UNIT * H / 1080,
                "txt:line_spacing": None if num(same("line_spacing", 0.0)) is None else same("line_spacing", 0.0) * 100,
                "txt:letter_spacing": None if num(same("letter_spacing", 0.0)) is None else same("letter_spacing", 0.0) * 100,
                "txt:space_after": None if num(same("space_after", 0.0)) is None else same("space_after", 0.0) * H / 1080}
        for k, v in vals.items():
            if not f[k].hasFocus():
                f[k].show_value(round(v, 1)) if v is not None else f[k].show_mixed()
        align = same("align", "center")
        for how in ("left", "center", "right", "justify"):
            f["txt_align_" + how].setStyleSheet(theme.sheet("background: @raised;") if how == align else "")
        bw, bh = same("box_w", 0.0), same("box_h", 0.0)
        sizing = "auto" if not bw else "height" if not bh else "fixed"
        f["txt_sizing"].setCurrentIndex(f["txt_sizing"].findData(sizing) if bw is not None and bh is not None else -1)
        feats = set(t.get("ot_features") or ())
        for tag in ("tnum", "onum", "smcp", "c2sc", "zero", "case"):
            box = f["ot_" + tag]
            box.blockSignals(True)
            box.setChecked(tag in feats)
            box.blockSignals(False)
        sset = next((x for x in feats if x.startswith("ss")), "")
        f["ot_set"].setCurrentIndex(max(0, f["ot_set"].findData(sset)))
        f["ot_kerning"].setChecked(bool(t.get("kerning")))

    # -- 自動排版: the group picked (or the artboard), and the picked layer's own way in its group's ----------------------
    LAYOUT_DIRS = (("row", N_("橫排")), ("column", N_("直排")), ("wrap", N_("換行")))
    LAYOUT_ALIGNS = (("start", N_("靠前")), ("center", N_("置中")), ("end", N_("靠後")))

    def _combo(self, key, items, slot):
        box = QComboBox()
        for v, name in items:
            box.addItem(tr(name), v)
        box.activated.connect(lambda i, b=box: slot(b.itemData(i)))
        self.fields[key] = box
        return box

    def _build_layout(self):
        f = self.fields
        win = self.win
        holder, _g = win.layout_holder()
        on = isinstance((holder or {}).get("auto_layout"), dict)
        right = [icon_button("trash", tr("移除自動排版"), win.remove_layout)] if on else \
            [icon_button("plus", tr("加入自動排版（Shift+A）"), win.add_layout)]
        sec = self.add(Section(tr("自動佈局"), right))
        f["layout_section"] = sec
        if on:
            row = QHBoxLayout()
            row.addWidget(self._combo("layout_dir", self.LAYOUT_DIRS, lambda v: win.set_layout("dir", v)), 1)
            spread = QCheckBox(tr("平均分配"))
            spread.clicked.connect(lambda v: win.set_layout("spread", bool(v)))
            f["layout_spread"] = spread
            row.addWidget(spread)
            sec.form.addLayout(row)
            g = QGridLayout()
            g.setHorizontalSpacing(6)
            g.addWidget(self.number("lay:gap", "↔", -10000, 10000, 1, 0, " px"), 0, 0, 1, 2)
            for i, label in enumerate(("↑", "→", "↓", "←")):
                g.addWidget(self.number(f"lay:pad:{i}", label, 0, 10000, 1, 0), 1 + i // 2, i % 2)
            sec.form.addLayout(g)
            row = QHBoxLayout()
            row.addWidget(self._combo("layout_align0", self.LAYOUT_ALIGNS, lambda v: win.set_layout("align:0", v)), 1)
            row.addWidget(self._combo("layout_align1", self.LAYOUT_ALIGNS, lambda v: win.set_layout("align:1", v)), 1)
            sec.form.addLayout(row)
            if holder is not win.session.level() or win.session.editing():    # (a group's frame, a component's: hugs or not)
                for i, axis in enumerate(("W", "H")):
                    row = QHBoxLayout()
                    row.addWidget(QLabel(axis))
                    row.addWidget(self._combo(f"layout_size{i}", (("hug", N_("跟內容")), ("fixed", N_("固定"))),
                                              lambda v, i=i: win.set_layout(f"size:{i}", v)), 1)
                    row.addWidget(self.number(f"lay:{'wh'[i]}", "", 0, 100000, 1, 0, " px"), 1)
                    sec.form.addLayout(row)
        if win.layout_parent() is not None:
            child = self.add(Section(tr("在自動佈局裡")))
            row = QHBoxLayout()
            for i, axis in enumerate(("w", "h")):
                row.addWidget(QLabel(axis.upper()))
                row.addWidget(self._combo(f"layout_child_{axis}", (("fixed", N_("固定")), ("fill", N_("填滿"))),
                                          lambda v, a=axis: win.set_child_layout(a, v)), 1)
            child.form.addLayout(row)
            absolute = QCheckBox(tr("絕對位置"))
            absolute.clicked.connect(lambda v: win.set_child_layout("absolute", bool(v)))
            f["layout_absolute"] = absolute
            child.form.addWidget(absolute)

    def _fill_layout(self):
        f = self.fields
        holder, _g = self.win.layout_holder()
        st = (holder or {}).get("auto_layout")
        if isinstance(st, dict) and "layout_dir" in f:
            from kiasecut import autolayout
            full = dict(autolayout.DEFAULT, **st)
            f["layout_dir"].setCurrentIndex(max(0, f["layout_dir"].findData(full["dir"])))
            f["layout_spread"].setChecked(bool(full.get("spread")))
            vals = {"lay:gap": full["gap"], **{f"lay:pad:{i}": v for i, v in enumerate((list(full["pad"]) + [0] * 4)[:4])}}
            if "lay:w" in f:
                vals.update({"lay:w": full.get("w", 0.0), "lay:h": full.get("h", 0.0)})
                for i in range(2):
                    f[f"layout_size{i}"].setCurrentIndex(max(0, f[f"layout_size{i}"].findData(full["size"][i])))
                group = holder is not self.win.session.level()           # (a component's own size is its canvas's)
                f["lay:w"].setEnabled(group and full["size"][0] == "fixed")
                f["lay:h"].setEnabled(group and full["size"][1] == "fixed")
            for k, v in vals.items():
                if not f[k].hasFocus():
                    f[k].show_value(round(float(v), 1))
            for i in range(2):
                f[f"layout_align{i}"].setCurrentIndex(max(0, f[f"layout_align{i}"].findData(full["align"][i])))
        if "layout_absolute" in f:
            clips = self.win.session.selected_clips()
            own = (clips[0].get("layout") or {}) if clips else {}
            for axis in ("w", "h"):
                f[f"layout_child_{axis}"].setCurrentIndex(1 if own.get(axis) == "fill" else 0)
            f["layout_absolute"].setChecked(bool(own.get("absolute")))

    def _build_instance(self, c):
        """An instance of a component: its name, 編輯元件, and a field for each of its parameters (the instance's own value;
        ↺ gives it back the component's)."""
        comp = components.of_clip(c)
        root = self.win.session.root
        sec = self.add(Section("❖ " + (document.label_of(root, c["compound_id"]) or tr("元件")),
                               [icon_button("expand", tr("編輯元件"), self.win.edit_instance_component)]))
        self.fields["inst_section"] = sec
        sid = document.set_of(root, c["compound_id"])
        pairs = [(tr("變體"), [(document.variant_name(root, k), k) for k in document.variants(root, sid)])] if sid else []
        pairs.append((tr("元件"), [(document.label_of(root, k), k) for k in document.components(root)]))
        for label, items in pairs:                       # 變體 (of its set) and 元件 (any): 替換
            row = QHBoxLayout()
            lab = QLabel(label)
            lab.setMinimumWidth(60)
            row.addWidget(lab)
            box = QComboBox()
            for text, k in items:
                box.addItem(text, k)
            box.setCurrentIndex(max(0, box.findData(c["compound_id"])))
            box.activated.connect(lambda i, b=box: b.itemData(i) != c["compound_id"] and self.win.swap_instance(b.itemData(i)))
            row.addWidget(box, 1)
            sec.form.addLayout(row)
            self.fields["inst_variant" if label == tr("變體") else "inst_swap"] = box
        for p in components.params(comp):
            key = "inst:" + p["id"]
            row = QHBoxLayout()
            row.setSpacing(4)
            lab = QLabel(p["name"])
            lab.setMinimumWidth(60)
            row.addWidget(lab)
            kind = p["kind"]
            if kind == "text":
                ed = QLineEdit()
                ed.editingFinished.connect(lambda k=key, e=ed: self.set_value(k, e.text()))
                self.fields[key] = ed
                row.addWidget(ed, 1)
            elif kind == "color":
                row.addWidget(self.swatch(key))
                row.addStretch(1)
            elif kind == "visible":
                box = QCheckBox()
                box.clicked.connect(lambda on, k=key: self.set_value(k, bool(on)))
                self.fields[key] = box
                row.addWidget(box)
                row.addStretch(1)
            elif kind == "number":
                row.addWidget(self.number(key, "", -1e6, 1e6, 1.0, 2), 1)
            elif kind == "image":
                b = QPushButton(tr("選擇圖片…"))
                b.clicked.connect(lambda _=False, k=key: self._pick_image(k))
                self.fields[key] = b
                row.addWidget(b, 1)
            back = icon_button("reset", tr("回到元件的值"), lambda _=False, pid=p["id"]: self.win.set_instance_param(pid, None))
            self.fields[key + ":reset"] = back
            row.addWidget(back)
            sec.form.addLayout(row)

    def _pick_image(self, key):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, tr("圖片"), "", tr("圖片 (*.png *.jpg *.jpeg *.webp *.bmp *.svg)"))
        if path:
            self.set_value(key, path)

    def _fill_instance(self, c):
        comp = components.of_clip(c)
        own = c.get("params") or {}
        for p in components.params(comp):
            key = "inst:" + p["id"]
            w = self.fields.get(key)
            if w is None:
                continue
            v = components.value(c, p, 0)
            w.blockSignals(True)
            if p["kind"] == "text" and not w.hasFocus():
                w.setText(str(v))
            elif p["kind"] == "color":
                w.set(hexof(v))
            elif p["kind"] == "visible":
                w.setChecked(bool(v))
            elif p["kind"] == "number" and not w.hasFocus():
                w.show_value(round(float(v), 2))
            elif p["kind"] == "image":
                w.setText(os.path.basename(str(v)) if v else tr("選擇圖片…"))
                w.setToolTip(str(v or ""))
            w.blockSignals(False)
            self.fields[key + ":reset"].setEnabled(p["id"] in own)

    @staticmethod
    def _note(text):
        lab = QLabel(text)
        lab.setWordWrap(True)
        lab.setStyleSheet(theme.sheet("color: @text_muted;"))
        return lab

    def _paint_row(self, colour_key, on_key, enabled):
        """A fill / stroke row: swatch, its name (hex), eye, trash."""
        row = QHBoxLayout()
        row.setSpacing(4)
        sw = self.swatch(colour_key)
        sw.setEnabled(enabled)
        row.addWidget(sw)
        name = QLabel()
        self.fields[colour_key + "_name"] = name
        row.addWidget(name, 1)
        eye = icon_button("eye", tr("顯示 / 隱藏"), checkable=True)
        eye.toggled.connect(lambda on, k=on_key: self.set_value(k, bool(on)))
        eye.setEnabled(enabled)
        self.fields[on_key] = eye
        row.addWidget(eye)
        row.addWidget(icon_button("trash", tr("移除"), lambda _=False, k=on_key: self.set_value(k, False), enabled=enabled))
        return row

    def toggle_colours(self):
        self.show_all_colours = not self.show_all_colours
        self.refresh()

    # -- 匯出 ------------------------------------------------------------------------------------------
    def _build_export(self, clips):
        c = clips[0] if clips else None
        top = self.add(Section(""))
        head = top.head
        kind = QLabel("▢" if c is None else "T" if c.get("text") else "▣" if project.is_group(c) else "◆")
        head.insertWidget(0, kind)
        sl = self.win.picked_slice()
        top.title.setText(c.get("name", "") if c else sl[1].get("name", "") if sl else self.export_board().get("name", ""))
        fmt = QComboBox()
        for f in COLOR_FORMATS:
            fmt.addItem(f)
        fmt.setCurrentText(self.colour_format)
        fmt.activated.connect(lambda _i: (setattr(self, "colour_format", fmt.currentText()), self._fill()))
        head.addWidget(fmt)
        g = QGridLayout()
        for i, (k, name) in enumerate((("ew", "Width"), ("eh", "Height"), ("ex", "Left"), ("ey", "Top"))):
            lab = QLabel(name)
            lab.setStyleSheet(theme.sheet("color: @text_muted;"))
            g.addWidget(lab, i // 2, (i % 2) * 2)
            v = QLabel()
            self.fields[k] = v
            g.addWidget(v, i // 2, (i % 2) * 2 + 1)
        top.form.addLayout(g)
        row = QHBoxLayout()
        sw = Swatch()
        sw.setEnabled(False)
        self.fields["export_colour"] = sw
        row.addWidget(sw)
        self.fields["export_colour_text"] = QLabel()
        self.fields["export_colour_text"].setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self.fields["export_colour_text"], 1)
        top.form.addLayout(row)
        exp = self.add(Section(tr("匯出"), [icon_button("", tr("@1x、@2x、@3x 三個大小"), self.slices, text="1·2·3x"),
                                             icon_button("plus", tr("新增一列"), self.add_export_row)]))
        self.fields["export_rows"] = []
        for i, r in enumerate(self.export_rows):
            row = QHBoxLayout()
            scale = QComboBox()
            for k in options.EXPORT_SCALES:
                scale.addItem(f"{k:g}x", float(k))
            scale.setCurrentIndex(max(0, scale.findData(float(r["scale"]))))
            scale.activated.connect(lambda _j, i=i, b=scale: self.export_rows[i].update(scale=b.currentData()))
            suffix = QLineEdit(r["suffix"])
            suffix.setPlaceholderText(tr("後綴"))
            suffix.textChanged.connect(lambda t, i=i: self.export_rows[i].update(suffix=t))
            form = QComboBox()
            for f in EXPORT_FORMATS:
                form.addItem(f)
            form.setCurrentText(r["format"])
            form.activated.connect(lambda _j, i=i, b=form: self.export_rows[i].update(format=b.currentText()))
            row.addWidget(scale)
            row.addWidget(suffix, 1)
            row.addWidget(form)
            row.addWidget(icon_button("trash", tr("刪除這一列"), lambda _=False, i=i: self.remove_export_row(i)))
            exp.form.addLayout(row)
            self.fields["export_rows"].append((scale, suffix, form))
        go = QPushButton(tr("匯出已選擇的") if clips else tr("匯出切圖") if sl else tr("匯出畫板"))
        go.clicked.connect(lambda: self.win.export_selected(self.export_rows))
        go.setEnabled(bool(clips or sl or self.win.session.boards()))       # (a page with no artboard: nothing to export)
        self.fields["export_go"] = go
        exp.form.addWidget(go)
        if len(self.win.session.boards()) > 1:               # (several artboards: each as a file of its own)
            every = QPushButton(tr("匯出全部畫板"))
            every.clicked.connect(lambda: self.win.export_selected(self.export_rows, True))
            self.fields["export_all"] = every
            exp.form.addWidget(every)
        if document.slices_of_page(self.win.session.root, self.win.session.page):     # (the page has slices: all of them at once)
            cuts = QPushButton(tr("匯出全部切圖"))
            cuts.clicked.connect(lambda: self.win.export_selected(self.export_rows, "slices"))
            self.fields["export_slices"] = cuts
            exp.form.addWidget(cuts)
        css = self.add(Section("CSS", [icon_button("copy", tr("複製"), self.copy_css),
                                       icon_button("expand", tr("展開"), lambda: self._expand_css())], folded=False))
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setFixedHeight(110)
        self.fields["css"] = text
        css.form.addWidget(text)

    def export_board(self):
        """The artboard 匯出畫板 writes: the open one (on the pasteboard: the page's first)."""
        s = self.win.session
        boards = s.boards()
        return s.root["compounds"][s.kid if s.kid in boards or not boards else boards[0]]

    def slices(self):
        """The rows become @1x, @2x and @3x of the first row's format."""
        fmt = self.export_rows[0]["format"] if self.export_rows else "PNG"
        self.export_rows[:] = [{"scale": k, "suffix": sfx, "format": fmt} for k, sfx in SLICES]
        self.refresh()

    def add_export_row(self):
        self.export_rows.append({"scale": 2.0, "suffix": "@2x", "format": "PNG"})
        self.refresh()

    def remove_export_row(self, i):
        if 0 <= i < len(self.export_rows):
            del self.export_rows[i]
        self.refresh()

    def _expand_css(self):
        t = self.fields["css"]
        t.setFixedHeight(110 if t.height() > 110 else 260)
        self.heightChanged.emit()

    def copy_css(self):
        QGuiApplication.clipboard().setText(self.fields["css"].toPlainText())
        self.win.toast(tr("CSS 已複製"))

    # -- values ----------------------------------------------------------------------------------------
    def box_of(self, c):
        """The layer's box on the canvas (the preview's, a group's included), or one made for it."""
        pv = self.win.preview
        b = next((b for b in pv.visible_boxes() if b.clip["id"] == c["id"]), None)
        if b is None:
            lvl = self.win.session.level()
            b = Box(c, lvl["width"], lvl["height"], 0)
        return b

    def colours_used(self, clips):
        """[(colour hex, share %)] of the fills, strokes and texts of clips (the whole artboard when it is the selection)."""
        count = {}
        for c in clips:
            for k in project.walk_clips([{"clips": [c]}]) if project.is_group(c) else [c]:
                a, t = k.get("asset") or {}, k.get("text") or {}
                for paint, on, key in ((a, "fill", "color"), (a, "stroke_on", "stroke_color"), (t, "fill", "color")):
                    if paint and paint.get(on, on == "fill") and key in paint and not isinstance(paint[key], dict):
                        col = hexof(paint[key]).lower()
                        count[col] = count.get(col, 0) + 1
        total = sum(count.values()) or 1
        return sorted(((c, round(100 * n / total)) for c, n in count.items()), key=lambda x: -x[1])

    def _fill(self):
        f = self.fields
        s = self.win.session
        clips = s.selected_clips()
        lvl = s.level()
        if self.tabs.currentIndex() == 1:
            self._fill_export(clips, lvl)
            return
        if self.kind == "tool":
            f["new_w"].show_value(self.new_size[0])
            f["new_h"].show_value(self.new_size[1])
            return
        if self.kind == "slice":
            got = self.win.picked_slice()
            if got is not None:
                sl = got[1]
                if not f["sl:name"].hasFocus():
                    f["sl:name"].setText(sl.get("name", ""))
                for k in ("x", "y", "w", "h"):
                    if not f["sl:" + k].hasFocus():
                        f["sl:" + k].show_value(sl[k])
            return
        if self.kind == "none":
            if "workspace" in f:
                col, op = self.win.workspace
                f["workspace"].set(col)
                f["workspace_hex"].setText(col.upper())
                f["workspace_opacity"].show_value(op)
                f["platform"].setCurrentIndex(max(0, f["platform"].findData(self.win.platform)))
            return
        if self.kind == "artboard":
            ox, oy = s.origin()
            paint = boardpaint.params(lvl)
            vals = {"X": ox, "Y": oy, "W": lvl["width"], "H": lvl["height"], "rotation": 0, "radius": paint.get("radius", 0),
                    "opacity": 100 * boardpaint.opacity(lvl)}
            f["blend"].setCurrentIndex(max(0, f["blend"].findData(lvl.get("design_blend", "normal"))))
            f["clip_content"].setChecked(lvl.get("design_clip", True))
            sizes = (lvl["width"], lvl["height"])           # (findData does not find a tuple: Qt hands it back as a list)
            box = f["preset"]
            box.setCurrentIndex(next((i for i in range(box.count()) if tuple(box.itemData(i) or ()) == sizes), 0))
            mine = any((w, h) == sizes for _n, w, h in options.user_sizes())
            keep = f["save_size"]
            keep.setIcon(drawn_icon("trash" if mine else "plus"))
            keep.setToolTip(tr("從預設移除這個尺寸") if mine else tr("把這個尺寸存成預設"))
            used = self.colours_used(project.walk_clips(lvl["tracks"]))
        else:
            c = clips[0]
            if "inst_section" in f and components.of_clip(c):
                self._fill_instance(c)
            if "text_section" in f and all(k.get("text") for k in clips):
                self._fill_text(clips, lvl)
            b = self.box_of(c)
            tf = c.get("transform") or {}
            vals = {"X": b.cx - b.w / 2, "Y": b.cy - b.h / 2, "W": b.w, "H": b.h, "rotation": tf.get("rotation", 0.0),
                    "radius": (c.get("asset") or {}).get("radius", 0), "opacity": 100 * tf.get("opacity", 1.0)}
            paint = c.get("asset") or c.get("text") or {}
            f["blend"].setCurrentIndex(max(0, f["blend"].findData(c.get("blend", "normal"))))
            used = self.colours_used(clips)
        for axis in ("x", "y"):                         # (間距: their average gap now along that way)
            if "gap_" + axis in f and not f["gap_" + axis].hasFocus():
                sp = self.win.spacing(axis)
                if sp is not None:
                    f["gap_" + axis].show_value(round(sp[1], 2))
        if "layout_section" in f:
            self._fill_layout()
        if "grid_section" in f:
            self._fill_grids()
        if "radius" in f:
            f["radius"].setEnabled(self.kind == "artboard" or "radius" in (clips[0].get("asset") or {}))
        for k, v in vals.items():
            if k in f and not f[k].hasFocus() and not isinstance(v, (list, dict)):
                f[k].show_value(round(float(v), 2))
        for colour_key, on_key in (("color", "fill"), ("stroke_color", "stroke_on")):
            if colour_key in f:
                col = hexof(paint.get(colour_key, "#ffffff"))
                pre = COLOUR_PRE[colour_key]
                kind = paint.get(pre + "_type", "solid")
                q, size = self.paint_params() if kind == "gradient" else (None, None)
                if q is not None:
                    _g, _geo, stops = assets.gradient_geo(q, pre, *size)
                    f[colour_key].set_gradient(stops)
                    f[colour_key + "_name"].setText(tr(PAINT_NAMES.get(q.get(pre + "_gtype"), PAINT_NAMES["linear"])))
                elif kind == "image":
                    f[colour_key].set(col)
                    f[colour_key + "_name"].setText(tr(PAINT_NAMES["image"]))
                else:
                    f[colour_key].set(col)
                    f[colour_key + "_name"].setText(col.upper())
                on = bool(paint.get(on_key, on_key == "fill"))
                eye = f[on_key]
                eye.blockSignals(True)
                eye.setChecked(on)
                eye.setIcon(drawn_icon("eye" if on else "eye_off"))
                eye.blockSignals(False)
        if "stroke" in f and not isinstance(paint.get("stroke", 0), (list, dict)):
            f["stroke"].show_value(float(paint.get("stroke", 0)))
        sec = f["used"]
        while sec.form.count():
            it = sec.form.takeAt(0)
            if it.layout() is not None:
                while it.layout().count():
                    w = it.layout().takeAt(0).widget()
                    if w is not None:
                        w.deleteLater()
        shown = used if self.show_all_colours else used[:3]
        for col, pct in shown:
            row = QHBoxLayout()
            sw = Swatch(col)
            sw.setEnabled(False)
            row.addWidget(sw)
            row.addWidget(QLabel(col.upper()), 1)
            row.addWidget(QLabel(f"{pct}%"))
            sec.form.addLayout(row)
        f["used_more"].setVisible(len(used) > 3)
        self.fields["used_count"] = len(shown)
        self._sync_picker()

    def _fill_export(self, clips, lvl):
        f = self.fields
        if clips:
            b = self.box_of(clips[0])
            w, h, x, y = b.w, b.h, b.cx - b.w / 2, b.cy - b.h / 2
            paint = clips[0].get("asset") or clips[0].get("text") or {}
            col = hexof(paint.get("color", "#ffffff"))
            radius = (clips[0].get("asset") or {}).get("radius", 0)
            opacity = (clips[0].get("transform") or {}).get("opacity", 1.0)
        elif self.win.picked_slice() is not None:
            kid, sl = self.win.picked_slice()
            lvl = self.win.session.root["compounds"][kid]
            w, h, x, y = sl["w"], sl["h"], sl["x"], sl["y"]
            col, radius, opacity = lvl.get("design_fill", "#ffffff"), 0, 1.0
        else:
            lvl = self.export_board()
            w, h, x, y = lvl["width"], lvl["height"], 0, 0
            col, radius, opacity = lvl.get("design_fill", "#ffffff"), 0, 1.0
        for k, v in (("ew", w), ("eh", h), ("ex", x), ("ey", y)):
            f[k].setText(f"{round(v)} px")
        f["export_colour"].set(col)
        f["export_colour_text"].setText(fmt_colour(col, self.colour_format))
        f["css"].setPlainText(self.css_of(clips[0] if clips else None))

    def css_of(self, c=None):
        """The CSS of layer c (None: of the artboard the 匯出 tab shows) - what the CSS card says."""
        if c is not None:
            b = self.box_of(c)
            w, h, x, y = b.w, b.h, b.cx - b.w / 2, b.cy - b.h / 2
            paint = c.get("asset") or c.get("text") or {}
            col = hexof(paint.get("color", "#ffffff"))
            radius = (c.get("asset") or {}).get("radius", 0)
            opacity = (c.get("transform") or {}).get("opacity", 1.0)
        else:
            lvl = self.export_board()
            w, h, x, y = lvl["width"], lvl["height"], 0, 0
            col, radius, opacity = lvl.get("design_fill", "#ffffff"), 0, 1.0
        css = [f"width: {round(w)}px;", f"height: {round(h)}px;", f"left: {round(x)}px;", f"top: {round(y)}px;",
               f"background: {fmt_colour(col, self.colour_format).lower() if self.colour_format != 'HEX' else col.lower()};"]
        if radius:
            css.append(f"border-radius: {round(radius)}px;")
        if opacity != 1.0:
            css.append(f"opacity: {opacity:g};")
        return "\n".join(css)

    def css_text(self, clips):
        """複製為 CSS: one layer's CSS as the card has it; several: each under a comment with its name."""
        if len(clips) < 2:
            return self.css_of(clips[0] if clips else None)
        return "\n\n".join("/* {name} */\n{css}".format(name=str(c.get("name") or "").replace("*/", "* /"), css=self.css_of(c))
                           for c in clips)

    # -- edits -----------------------------------------------------------------------------------------
    def set_value(self, key, v):
        """A field changed: the edit (one undo step; a number typed again soon after joins it)."""
        s = self.win.session
        if key == "workspace_opacity":
            self.win.set_workspace(self.win.workspace[0], v)
            return
        if key in ("new_w", "new_h"):
            self.new_size = (round(v), self.new_size[1]) if key == "new_w" else (self.new_size[0], round(v))
            return
        if key.startswith("sl:"):                        # (a slice's x / y / w / h)
            self.win.set_slice(key[3:], v)
            return
        if key.startswith("grid") and ":" in key:        # (佈局指南's numbers: grid<i>:<key>)
            i, k = key[4:].split(":", 1)
            self.win.set_grid(int(i), k, float(v))
            return
        if key in ("gap_x", "gap_y"):                    # (間距: the layers or artboards picked spread with this gap)
            self.win.distribute(key[-1], float(v))
            return
        if key.startswith("lay:"):                       # (the 自動佈局 card's numbers)
            k = key[4:]
            self.win.set_layout(k, float(v))
            return
        if key.startswith("txt:"):                       # (the 文字 card: every text picked)
            self.win.set_text(key[4:], v)
            return
        if key.startswith("inst:"):                      # (an instance's parameter)
            if isinstance(v, str) and v.startswith("#"):
                q = qcolour(v)
                v = [round(x, 4) for x in q.getRgbF()]
            self.win.set_instance_param(key[5:], v)
            return
        if self.kind == "artboard":
            self._set_artboard(key, v)
            return
        clips = s.selected_clips()
        if not clips:
            return
        c = clips[0]
        cid = c["id"]
        b = self.box_of(c)
        a = c.get("asset") or {}
        changes = []                                     # [(group, key, value)]
        if key == "X":
            changes.append(("transform", "x", b.x_at(v + b.w / 2)))
        elif key == "Y":
            changes.append(("transform", "y", b.y_at(v + b.h / 2)))
        elif key in ("W", "H"):
            k = v / max(1e-6, b.w if key == "W" else b.h)
            if a and "w" in a:
                sc = (c.get("transform") or {}).get("scale", 1.0) or 1.0
                changes.append(("asset", key.lower(), v / sc))
                if self.aspect_locked:
                    other = "h" if key == "W" else "w"
                    changes.append(("asset", other, a.get(other, 0) * k))
            else:
                changes.append(("transform", "scale", (c.get("transform") or {}).get("scale", 1.0) * k))
        elif key == "rotation":
            changes.append(("transform", "rotation", v))
        elif key == "radius":
            changes.append(("asset", "radius", v))
        elif key == "opacity":
            changes.append(("transform", "opacity", v / 100))
        elif key == "blend":
            changes.append(("clip", "blend", v))
        elif key in ("fill", "stroke_on", "stroke"):
            changes.append(("asset" if a else "text", key, v))
        elif key in ("color", "stroke_color"):
            val = v if a else [round(x, 4) for x in qcolour(v).getRgbF()[:3]]
            changes.append(("asset" if a else "text", key, val))
        if not changes:
            return
        ids = [k["id"] for k in clips] if key in ("opacity", "blend", "fill", "stroke_on") else [cid]

        def fn(level):
            for i in ids:
                for g, k, val in changes:
                    edit.set_param(level, i, g, k, val, 0)
        s.apply(tr("調整"), fn, merge=("panel", tuple(ids), key), rehome=ids if key in ("X", "Y") else None)

    def _set_artboard(self, key, v):
        """The artboard's own values: where it is on the page, its size (its layers stay where they are: the right and the
        bottom edge move), fill, 剪輯內容 (design_* are KiaseDesign's keys on the compound)."""
        s = self.win.session
        lvl = s.level()
        w, h = lvl["width"], lvl["height"]
        size, new = None, {}
        if key in ("X", "Y"):
            ox, oy = s.origin()
            s.move_artboard(s.kid, v if key == "X" else ox, v if key == "Y" else oy, merge=("artboard", s.kid, key))
        elif key == "W":
            size = (round(v), round(h * v / w) if self.aspect_locked else h)
        elif key == "H":
            size = (round(w * v / h) if self.aspect_locked else w, round(v))
        elif key == "preset":
            size = v
        elif key == "portrait" and w > h or key == "landscape" and h > w:
            size = (h, w)
        elif key in ("fill", "color", "stroke_on", "stroke", "stroke_color", "radius"):
            self.apply_paint("stroke" if key.startswith("stroke") else "fill", {key: v}, tr("畫板"))
            return
        elif key == "clip_content":
            new = {"design_clip": bool(v)}
        elif key == "opacity":
            new = {"design_opacity": round(min(100.0, max(0.0, float(v))) / 100, 4)}
        elif key == "blend":
            new = {"design_blend": v if v in edit.BLEND_MODES else "normal"}
        if size:
            s.resize_artboard(s.kid, size, merge=("artboard", s.kid, key))
        elif new:
            s.apply(tr("畫板"), lambda level: level.update(new), merge=("artboard", key))

    def flip(self, key):
        c = self.win.session.selected_clips()[0]
        on = not (c.get("transform") or {}).get(key)
        self.win.session.apply(tr("翻轉"), lambda lvl: edit.set_param(lvl, c["id"], "transform", key, on, 0))

    def pick(self, key, button):
        """The colour picker under a swatch: every colour tried is set at once (one undo step while it is open)."""
        from .colorpicker import popup
        s = self.win.session
        if key.startswith("grid") and key.endswith(":color"):      # (a layout grid's colour, see-through)
            i = int(key[4:].split(":", 1)[0])
            pick = popup(button, qcolour(button.colour), beside=self, alpha=True, types=False)
            pick.changed.connect(lambda col, i=i: self.win.set_grid(i, "color", rgba_hex(col), merge=True))
            self.picker = pick
            return pick
        if key == "workspace":
            pick = popup(button, self.win.workspace[0], beside=self, alpha=False, types=False)
            pick.changed.connect(lambda col: self.win.set_workspace(col.name(), self.win.workspace[1]))
            self.picker = pick
            return pick
        pre = COLOUR_PRE.get(key)
        paint, size = self.paint_params()
        from .colorpicker import fill_type_of
        kw = {}
        if paint is not None and pre:
            kw = dict(paint=paint, pre=pre, size=size, fill_type=fill_type_of(paint, pre))
        pick = popup(button, qcolour(button.colour), beside=self, alpha=paint is not None, types=paint is not None and bool(pre), **kw)
        if paint is not None and "family" not in paint:
            pick.types["image"].setEnabled(False)      # (a text's letters: a colour or a gradient)
        pick.changed.connect(lambda col, k=key: self.set_value(k, rgba_hex(col)))
        pick.typeChosen.connect(lambda t, p=pre: self.paint_type(p, t))
        pick.paintEdited.connect(lambda ch, p=pre: self.apply_paint(p, ch))
        pick.variableRequested.connect(self.win.add_colour_variable)
        pv = self.win.preview                            # (the canvas's gradient handles come and go with it; a click on one keeps it)
        handles = getattr(self.win.canvas, "gradient", None)
        if handles is not None:
            pick.keep = lambda at, h=handles, v=pv: v.isVisible() and h.hit(QPointF(v.mapFromGlobal(at))) is not None
        for sig in (pick.closed, pick.typeChosen, pick.bar.selected):
            sig.connect(lambda *_a, v=pv: v.update())
        self.picker = pick
        pv.update()
        return pick

    # -- paint: the fill / outline of what is picked (a shape's built-in asset parameters) -------------------------------
    def board_clip(self):
        """The open artboard as a clip for KiaseCut's 效果 panel: id ARTBOARD, its effects (design_effects)."""
        lvl = self.win.session.level()
        return board_clip(lvl)

    def paint_ids(self):
        """The picked layers whose fill / outline the paint rows edit (built-in assets); [ARTBOARD] for the artboard."""
        if self.kind == "artboard":
            return [ARTBOARD]
        return [c["id"] for c in self.win.session.selected_clips() if c.get("asset") or c.get("text")]

    def paint_params(self):
        """(parameters of the first picked paint target as assets.at gives them, (w, h) of its box), or (None, None). The
        artboard's: as one 矩形 its size (boardpaint.params)."""
        s = self.win.session
        if self.kind == "artboard":
            lvl = s.level()
            return boardpaint.params(lvl), (lvl["width"], lvl["height"])
        for c in s.selected_clips():
            if c.get("asset"):
                q = assets.at(c["asset"], 0)
                return q, (q.get("w", 100), q.get("h", 100))
            if c.get("text"):                            # (a text's: its letters' fill / outline across its frame)
                from kiasecut import render, textlayout, textvars
                spec = textvars.spec_at(c["text"], 0, render.TEXT_FIELDS)
                q = dict(textlayout.gradient_params(spec, "fill"), **textlayout.gradient_params(spec, "stroke"))
                q.update(fill=spec.get("fill", True), stroke_on=spec.get("stroke_on", False), stroke=spec.get("stroke", 2.0))
                q["color"], q["stroke_color"] = assets.hex_of(q["color"]), assets.hex_of(q["stroke_color"])
                b = self.box_of(c)
                return q, (max(1.0, b.bw), max(1.0, b.bh))
        return None, None

    def apply_paint(self, pre, changes, label=None):
        """{asset key: value} on every picked paint target: one undo step while the picker is open."""
        ids = self.paint_ids()
        if not ids or not changes:
            return

        clips = {c["id"]: c for c in self.win.session.selected_clips()}

        def fn(level):
            if ids == [ARTBOARD]:
                set_board_paint(level, changes)
                return
            for i in ids:
                text = not (clips.get(i) or {}).get("asset")
                for k, v in changes.items():
                    if text:                             # (a text's colours are [r, g, b]; its shape a list)
                        v = assets.to_rgba(v)[:3] if k in ("color", "stroke_color") else v if v is not None else []
                    edit.set_param(level, i, "text" if text else "asset", k, v, 0)
        self.win.session.apply(label or tr("調整"), fn, merge=("paint", tuple(ids), pre))

    def paint_type(self, pre, kind):
        """The picker's type: solid, a gradient (its stops written out the first time: the colour, then it see-through) or a
        picture (a file asked for)."""
        paint, _size = self.paint_params()
        if paint is None or pre is None:
            return
        col = "color" if pre == "fill" else "stroke_color"
        if kind == "image":
            from PySide6.QtWidgets import QFileDialog
            path, _ = QFileDialog.getOpenFileName(self, tr("填充圖片"), "", tr("圖片 (*.png *.jpg *.jpeg *.webp *.bmp)"))
            if not path:
                return
            changes = {pre + "_type": "image", pre + "_image": path}
        elif kind == "solid":
            changes = {pre + "_type": "solid"}
        else:
            changes = {pre + "_type": "gradient", pre + "_gtype": kind}
            if paint.get(pre + "_type") != "gradient" and not paint.get(pre + "_stops"):
                c = assets.to_rgba(paint.get(col, "#000000"))
                changes[pre + "_stops"] = [[0.0, c], [1.0, c[:3] + [0.0]]]
        self.apply_paint(pre, changes, tr("填色類型"))

    def gradient_target(self):
        """What the canvas's gradient handles edit (gradienthandles): the open picker's gradient on the first picked paint
        target, or None."""
        pick = getattr(self, "picker", None)
        try:
            if pick is None or not hasattr(pick, "gradient_on") or not pick.isVisible() or not pick.gradient_on():
                return None
        except RuntimeError:                              # (the picker was closed and deleted)
            return None
        paint, size = self.paint_params()
        if paint is None or paint.get(pick.pre + "_type") != "gradient":
            return None
        xf = self.paint_frame()
        if xf is None:
            return None

        def select(i):
            pick.bar.sel = max(0, min(i, len(pick.bar.stops) - 1))
            pick.bar.selected.emit()
            pick.bar.update()
        return {"pre": pick.pre, "paint": paint, "size": size, "xf": xf, "selected": pick.bar.sel, "select": select,
                "apply": lambda ch, p=pick.pre: self.apply_paint(p, ch)}

    def paint_frame(self):
        """QTransform: the first picked paint target's box, as 0 - 1 fractions -> the canvas widget's px."""
        from PySide6.QtGui import QTransform
        s = self.win.session
        if self.kind == "artboard":
            r = self.win.canvas.board_rect(s.kid)
            return QTransform(r.width(), 0, 0, r.height(), r.x(), r.y())
        c = next((k for k in s.selected_clips() if k.get("asset") or k.get("text")), None)
        if c is None:
            return None
        pv = self.win.preview
        b = self.box_of(c)
        lvl = s.level()
        r = pv.canvas_rect()
        frac = QTransform(b.bw, 0, 0, b.bh, -b.bw / 2, -b.bh / 2)
        view = QTransform(r.width() / lvl["width"], 0, 0, r.height() / lvl["height"], r.x(), r.y())
        return frac * b.cxf() * view

    def _sync_picker(self):
        """An open picker of a paint row follows what the target is now (an undo, the canvas's handles)."""
        pick = getattr(self, "picker", None)
        if pick is None or not hasattr(pick, "sync") or not pick.isVisible() or getattr(pick, "_picking", False):
            return
        paint, size = self.paint_params()
        if paint is None:
            return
        from .colorpicker import fill_type_of
        pick.box = size
        pick.sync(paint, fill_type_of(paint, pick.pre))

    def sizeHint(self):
        return QSize(300, self.content_height())
