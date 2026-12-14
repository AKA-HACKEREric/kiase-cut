"""KiaseDesign's own 偏好設定 (kept in its own settings, prefs.own(): KiaseCut's stay as they are), the pages they are edited on
in the settings dialog (KiaseCut's SettingsDialog, given them as extra_pages: page_specs) and how they are put to use
on a canvas (apply).

  微調與吸附   the arrow keys' step (and with Shift); settling on other layers and the artboard / on whole px / on reference
               lines / on the grid; how near is near; whether the lines and equal gaps a drag settles on are drawn
  格線與參考線  the grid's size and colour; the reference lines' colour; the snap lines' colour; from what zoom % the pixel grid shows
  新文件       a new document's artboard size, its fill and the workspace colour; rulers / grid kept as they were last left
  新圖層       what a new shape / path looks like (its fill; an outline or none, its colour and width) and a new text (its
               font, colour and size)
  儲存與匯出   autosave: on or off, how often, how many files are kept (the last two KiaseCut's own until set here: FOLLOWS);
               the 匯出 card's format and size to begin with, the folder 匯出 opens at (none: the one last exported to)
  使用習慣     how far 再製 (Ctrl+D) moves its copy; where Ctrl+V puts layers (where they were, the middle of what is seen, at
               the mouse); and the two of KiaseCut's 使用習慣 that mean something here (how far a number is dragged for a step, how many undo
               steps are kept) - KiaseCut's own settings, shared with it (HABITS); its page of timeline habits is not shown
  介面         language, interface scale (both at the next start) and whether the files open when it last closed open again
"""
import os

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QSizePolicy, QSpinBox, QWidget)

from kiasecut import i18n
from kiasecut.i18n import N_, tr

from . import prefs

# key -> its value when it was never set
DEFAULTS = {
    "nudge": 1.0, "nudge_big": 10.0,
    "snap_objects": True, "snap_pixels": True, "snap_guides": True, "snap_grid": False, "snap_px": 7,
    "smart_guides": True,
    "grid_size": 10, "grid_color": "#80808040", "guide_color": "", "snap_color": "#ff2d6f", "pixel_grid_from": 500,
    "new_width": 1280, "new_height": 840, "new_fill": "#ffffff", "workspace_color": "", "text_font": "",
    "remember_view": True, "show_rulers": False, "show_grid": False,
    "language": "", "ui_scale": 100, "reopen_tabs": True,
    "shape_fill": "#7a7aff", "shape_stroke_on": False, "shape_stroke_color": "#000000", "shape_stroke": 1,
    "text_color": "#1a1a1f", "text_size": 0.0,
    "dup_dx": 0, "dup_dy": 0, "paste_at": "same",
    "autosave_on": True, "autosave_min": 5, "autosave_keep": 30,
    "export_format": "PNG", "export_scale": 1.0, "export_dir": "",
}
EXPORT_FORMATS = ("PNG", "JPG", "WEBP", "SVG", "PDF")
EXPORT_SCALES = (0.5, 1.0, 1.5, 2.0, 3.0, 4.0)
FOLLOWS = {"autosave_min": "autosave_min", "autosave_keep": "autosave_limit"}    # never set here: KiaseCut's setting of this name
PREFIX = "design/"
LAST_EXPORT = PREFIX + "last_export_dir"        # (the folder last exported to)
PAGES = (("design_snap", N_("微調與吸附")), ("design_grid", N_("格線與參考線")), ("design_new", N_("新文件")),
         ("design_layer", N_("新圖層")),
         ("design_files", N_("儲存與匯出")), ("design_edit", N_("使用習慣")), ("design_ui", N_("介面")))
PASTE_AT = (("same", N_("原本的位置")), ("view", N_("畫面中間")), ("mouse", N_("滑鼠的位置")))
HABITS = ("drag_px", "undo_limit")       # KiaseCut's 使用習慣 (habits.NUMBERS) that KiaseDesign has a use for: shared with it


def get(key):
    """The setting's value (DEFAULTS' type: a stored "true" is True, "12" is 12)."""
    d = DEFAULTS[key]
    v = prefs.own().value(PREFIX + key)
    if v is None and key in FOLLOWS:
        from PySide6.QtCore import QSettings
        v = QSettings(*prefs.SETTINGS).value(FOLLOWS[key])
    if v is None:
        return d
    try:
        if isinstance(d, bool):
            return str(v).lower() in ("true", "1")
        if isinstance(d, int):
            return int(float(v))
        if isinstance(d, float):
            return float(v)
    except (TypeError, ValueError):
        return d
    return str(v)


def put(key, v):
    prefs.own().setValue(PREFIX + key, v)


SIZES_KEY = PREFIX + "size_presets"


def user_sizes():
    """The artboard sizes the user kept (把這個尺寸存成預設): [(name, width, height)], the latest last."""
    import json
    try:
        got = json.loads(str(prefs.own().value(SIZES_KEY) or "[]"))
    except ValueError:
        return []
    return [(str(n), int(w), int(h)) for n, w, h in got if int(w) > 0 and int(h) > 0] if isinstance(got, list) else []


def set_user_sizes(sizes):
    import json
    prefs.own().setValue(SIZES_KEY, json.dumps([[n, int(w), int(h)] for n, w, h in sizes], ensure_ascii=False))


def values():
    return {k: get(k) for k in DEFAULTS}


def apply(pv, vals=None):
    """The settings on canvas pv (a Preview)."""
    v = vals or values()
    pv.nudge_steps = (v["nudge"], v["nudge_big"])
    pv.snap_objects = v["snap_objects"]
    pv.whole_px = v["snap_pixels"]
    pv.snap_px = max(1, v["snap_px"])
    pv.show_snap_lines = v["smart_guides"]
    pv.set_grid(size=v["grid_size"], snap=v["snap_grid"], snap_guides=v["snap_guides"])
    pv.grid_color = v["grid_color"] or None
    pv.marks.update(guide=v["snap_color"], gap=v["snap_color"], gap_fill=v["snap_color"][:7] + "26")
    pv.guide_color = v["guide_color"] or None
    pv.update()


def shape_style(p):
    """A new shape's / path's parameters p (kiasecut.assets) with the outline of 新圖層, where it is on and p has one."""
    if get("shape_stroke_on") and "stroke_on" in p:
        p.update(stroke_on=True, stroke=get("shape_stroke"), stroke_color=get("shape_stroke_color"))
    return p


def text_style(height):
    """A new text's style (edit.add_text's) on a canvas this high: 新圖層's colour, font and size (px; 0: KiaseCut's own)."""
    from kiasecut import textlayout
    c = qcolour(get("text_color"))
    style = {"color": [round(c.redF(), 4), round(c.greenF(), 4), round(c.blueF(), 4)]}
    path = font_path()
    if path:
        style["font_path"] = path
    if get("text_size") > 0:
        style["size"] = round(get("text_size") / (textlayout.PX_PER_FONT_UNIT * height / 1080), 4)
    return style


def export_folder():
    """The folder 匯出 opens at: the one set, else the one last exported to, else where a file was last opened or saved."""
    for d in (get("export_dir"), str(prefs.own().value(LAST_EXPORT) or "")):
        if d and os.path.isdir(d):
            return d
    return prefs.last_dir()


def exported_to(folder):
    prefs.own().setValue(LAST_EXPORT, folder)


def font_path():
    """The text tool's font file (its family's regular face), or None (KiaseCut's default)."""
    fam = get("text_font")
    if not fam:
        return None
    from . import fontlist
    styles = fontlist.get().styles(fam)
    if not styles:
        return None
    return next((p for st, p in styles if st.lower() in ("regular", "normal", "book")), styles[0][1])


def start_language():
    """The language KiaseDesign starts in: its own (介面), else KiaseCut's (KIASECUT_LANG / its settings), else the source."""
    code = get("language")
    return code if code in i18n.LANGUAGES else ""


# -- the pages -----------------------------------------------------------------------------------------------------------
class ColourButton(QPushButton):
    """A swatch that opens a colour dialog (with alpha): .colour is "#rrggbb" or "#rrggbbaa", or "" (empty_text given: no
    colour of its own - 透明, 跟著主題; .clear is the button that empties it, shown while it holds one)."""

    def __init__(self, colour, empty_text=None):
        super().__init__()
        self.empty_text = empty_text
        self.value_field = QLineEdit(self)                # (hidden: what the settings dialog reads to see a change)
        self.value_field.hide()
        self.setFixedHeight(24)
        self.setMinimumWidth(90)
        self.clicked.connect(self.choose)
        self.clear = QPushButton(empty_text or "")
        self.clear.setFixedHeight(24)
        self.clear.clicked.connect(lambda: self.set(""))
        self.set(colour)

    def set(self, colour):
        self.colour = colour or ""
        self.value_field.setText(self.colour)
        self.clear.setVisible(bool(self.colour) and self.empty_text is not None)
        if not self.colour:
            self.setText(self.empty_text or "")
            self.setStyleSheet("")
            return
        c = qcolour(self.colour)
        self.setText(self.colour.upper())
        ink = "#000000" if c.lightnessF() > 0.55 or c.alphaF() < 0.4 else "#ffffff"
        self.setStyleSheet(f"QPushButton {{ background: {c.name(QColor.HexArgb)}; color: {ink}; }}")

    def choose(self):
        c = QColorDialog.getColor(qcolour(self.colour or "#ffffff"), self, tr("選擇顏色"), QColorDialog.ShowAlphaChannel)
        if c.isValid():
            self.set(c.name() + ("" if c.alpha() == 255 else f"{c.alpha():02x}"))

    def row(self):
        """The swatch, and beside it the button that empties it (where it may be empty)."""
        if self.empty_text is None:
            return self
        holder = QWidget()
        lay = QHBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self)
        lay.addWidget(self.clear)
        lay.addStretch(1)
        return holder


def qcolour(spec):
    """#rrggbb or #rrggbbaa (alpha last) as a QColor."""
    if isinstance(spec, str) and len(spec) == 9:
        c = QColor(spec[:7])
        c.setAlpha(int(spec[7:], 16))
        return c
    return QColor(spec)


def _form(_dlg):
    from kiasecut.ui.settings_dialog import _form as form
    return form()


def _note(text):
    from kiasecut.ui.settings_dialog import _note as note
    return note(text)


def _box(dlg, key, text):
    b = QCheckBox(tr(text))
    b.setChecked(bool(dlg.design_init[key]))
    dlg.design_fields[key] = b
    return b


def _num(dlg, key, lo, hi, suffix="", decimals=0, step=1):
    b = QDoubleSpinBox() if decimals else QSpinBox()
    if decimals:
        b.setDecimals(decimals)
    b.setRange(lo, hi)
    b.setSingleStep(step)
    b.setSuffix(suffix)
    b.setValue(dlg.design_init[key])
    dlg.design_fields[key] = b
    return b


def _choice(dlg, key, choices):
    """A 選單 of (value, words), the default marked."""
    b = QComboBox()
    for value, text in choices:
        b.addItem(tr(text) + (tr("（預設）") if value == DEFAULTS[key] else ""), value)
    b.setCurrentIndex(max(0, b.findData(dlg.design_init[key])))
    dlg.design_fields[key] = b
    return b


def _folder(dlg, key, title, empty=""):
    """A folder's path typed, or chosen with 瀏覽…."""
    from PySide6.QtWidgets import QFileDialog
    edit = QLineEdit(dlg.design_init[key])
    edit.setPlaceholderText(empty)
    dlg.design_fields[key] = edit

    def browse():
        got = QFileDialog.getExistingDirectory(dlg, title, edit.text().strip() or prefs.last_dir())
        if got:
            edit.setText(got)
    button = QPushButton(tr("瀏覽…"))
    button.clicked.connect(browse)
    holder = QWidget()
    lay = QHBoxLayout(holder)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(edit, 1)
    lay.addWidget(button)
    return holder


def _colour(dlg, key, empty=None):
    b = ColourButton(dlg.design_init[key], empty)
    dlg.design_fields[key] = b
    return b.row()


def _snap_page(dlg):
    form = _form(dlg)
    form.addRow(tr("方向鍵移動"), _num(dlg, "nudge", 0.01, 1000, " px", 2, 0.5))
    form.addRow(tr("Shift＋方向鍵"), _num(dlg, "nudge_big", 0.01, 10000, " px", 2, 1))
    form.addRow("", _box(dlg, "snap_objects", N_("吸附到物件（其他圖層、畫板的邊和中線）")))
    form.addRow("", _box(dlg, "snap_pixels", N_("吸附到像素（拖曳放開時停在整數 px）")))
    form.addRow("", _box(dlg, "snap_guides", N_("吸附到參考線")))
    form.addRow("", _box(dlg, "snap_grid", N_("吸附到格線")))
    form.addRow(tr("吸附距離"), _num(dlg, "snap_px", 1, 50, tr(" 螢幕 px")))
    form.addRow("", _box(dlg, "smart_guides", N_("顯示智慧參考線（拖曳時對齊的線和相等的間距）")))
    form.addRow("", _note(tr("拖曳時按住 Ctrl 一律不吸附。")))
    return form


def _grid_page(dlg):
    form = _form(dlg)
    form.addRow(tr("格線間距"), _num(dlg, "grid_size", 1, 1000, " px"))
    form.addRow(tr("格線顏色"), _colour(dlg, "grid_color"))
    form.addRow(tr("參考線顏色"), _colour(dlg, "guide_color", tr("跟著主題")))
    form.addRow(tr("智慧參考線顏色"), _colour(dlg, "snap_color"))
    form.addRow(tr("像素格線從"), _num(dlg, "pixel_grid_from", 100, 25600, " %"))
    return form


def _new_page(dlg):
    form = _form(dlg)
    row = QHBoxLayout()
    row.addWidget(_num(dlg, "new_width", 1, 16384, " px"))
    row.addWidget(QLabel("×"))
    row.addWidget(_num(dlg, "new_height", 1, 16384, " px"))
    row.addStretch(1)
    holder = QWidget()
    holder.setLayout(row)
    row.setContentsMargins(0, 0, 0, 0)
    form.addRow(tr("新畫板尺寸"), holder)
    form.addRow(tr("新畫板填色"), _colour(dlg, "new_fill", tr("透明")))
    form.addRow(tr("工作區顏色"), _colour(dlg, "workspace_color", tr("跟著主題")))
    form.addRow("", _box(dlg, "remember_view", N_("記住尺規和格線的開關")))
    return form


def _layer_page(dlg):
    form = _form(dlg)
    form.addRow(tr("形狀填色"), _colour(dlg, "shape_fill"))
    form.addRow("", _box(dlg, "shape_stroke_on", N_("形狀有筆畫")))
    form.addRow(tr("筆畫顏色"), _colour(dlg, "shape_stroke_color"))
    form.addRow(tr("筆畫粗細"), _num(dlg, "shape_stroke", 1, 500, " px"))
    font = QComboBox()
    font.setEditable(True)
    font.addItem(tr("（預設）"), "")
    from . import fontlist
    for fam in sorted(fontlist.get().families(), key=str.lower):
        font.addItem(fam, fam)
    i = font.findData(dlg.design_init["text_font"])
    if i < 0 and dlg.design_init["text_font"]:
        font.addItem(dlg.design_init["text_font"], dlg.design_init["text_font"])
        i = font.count() - 1
    font.setCurrentIndex(max(0, i))
    dlg.design_fields["text_font"] = font
    form.addRow(tr("文字工具的字型"), font)
    form.addRow(tr("文字顏色"), _colour(dlg, "text_color"))
    size = _num(dlg, "text_size", 0, 4000, " px", 1, 1)
    size.setSpecialValueText(tr("（預設）"))
    form.addRow(tr("文字大小"), size)
    return form


def _files_page(dlg):
    form = _form(dlg)
    form.addRow("", _box(dlg, "autosave_on", N_("自動存檔（當掉後找得回還沒儲存的修改）")))
    form.addRow(tr("自動存檔間隔"), _num(dlg, "autosave_min", 1, 120, tr(" 分鐘")))
    form.addRow(tr("自動存檔上限"), _num(dlg, "autosave_keep", 1, 999, tr(" 份")))
    form.addRow(tr("匯出格式"), _choice(dlg, "export_format", [(f, f) for f in EXPORT_FORMATS]))
    form.addRow(tr("匯出倍率"), _choice(dlg, "export_scale", [(k, f"{k:g}x") for k in EXPORT_SCALES]))
    form.addRow(tr("匯出資料夾"), _folder(dlg, "export_dir", tr("匯出到"), tr("上次匯出的資料夾")))
    return form


def _habit(dlg, key, suffix=""):
    """A number box of one of KiaseCut's habits (HABITS), kept in dlg.design_habits."""
    from kiasecut.ui import habits
    _default, lo, hi = habits.NUMBERS[key]
    b = QSpinBox()
    b.setRange(lo, hi)
    b.setSuffix(suffix)
    b.setValue(habits.state[key])
    dlg.design_habits[key] = b
    return b


def _edit_page(dlg):
    form = _form(dlg)
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.addWidget(QLabel("X"))
    row.addWidget(_num(dlg, "dup_dx", -10000, 10000, " px"))
    row.addWidget(QLabel("Y"))
    row.addWidget(_num(dlg, "dup_dy", -10000, 10000, " px"))
    row.addStretch(1)
    holder = QWidget()
    holder.setLayout(row)
    form.addRow(tr("再製的偏移"), holder)
    form.addRow(tr("貼上圖層的位置"), _choice(dlg, "paste_at", PASTE_AT))
    form.addRow(tr("拖曳數字改一格要移動"), _habit(dlg, "drag_px", tr(" 像素")))
    form.addRow(tr("復原步數上限"), _habit(dlg, "undo_limit", tr(" 步")))
    form.addRow("", _note(tr("後面兩項和 KiaseCut 共用。")))
    return form


def _ui_page(dlg):
    form = _form(dlg)
    lang = QComboBox()
    lang.addItem(tr("跟 KiaseCut 一樣"), "")
    for code, name in i18n.LANGUAGES.items():
        lang.addItem(name, code)
    lang.setCurrentIndex(max(0, lang.findData(dlg.design_init["language"])))
    dlg.design_fields["language"] = lang
    form.addRow("語言 / Language", lang)
    form.addRow(tr("介面縮放"), _num(dlg, "ui_scale", 50, 300, " %", step=10))
    form.addRow("", _note(tr("語言和介面縮放在重新開啟 KiaseDesign 後生效。")))
    form.addRow("", _box(dlg, "reopen_tabs", N_("開啟時打開上次關閉時開著的檔案")))
    return form


BUILDERS = {"design_snap": _snap_page, "design_grid": _grid_page, "design_new": _new_page, "design_layer": _layer_page, "design_files": _files_page,
            "design_edit": _edit_page,
            "design_ui": _ui_page}


def page_specs():
    """KiaseDesign's pages as SettingsDialog's extra_pages: (key, title, icon, builder), shown before KiaseCut's."""
    return [(key, title, None, _builder(key)) for key, title in PAGES]


def _builder(key):
    def build(dlg):
        if "design_fields" not in dlg.__dict__:
            dlg.design_fields, dlg.design_init, dlg.design_habits, dlg.design_resets = {}, values(), {}, {}
        had = set(dlg.design_fields) | set(dlg.design_habits)
        form = BUILDERS[key](dlg)
        mine = [k for k in list(dlg.design_fields) + list(dlg.design_habits) if k not in had]
        if mine:                                          # (回到預設: this page's fields; kept on 確定 / 套用 like any change)
            back = QPushButton(tr("回到預設"))
            back.clicked.connect(lambda: reset(dlg, mine))
            back.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            dlg.design_resets[key] = back
            form.addRow("", back)
        return form
    return build


def reset(dlg, keys):
    """The dialog's fields of these settings back to what they are when never set."""
    from kiasecut.ui import habits
    for k in keys:
        if k in dlg.design_habits:
            dlg.design_habits[k].setValue(habits.NUMBERS[k][0])
        else:
            show(dlg.design_fields[k], DEFAULTS[k])


def show(w, v):
    """Field w showing value v."""
    if isinstance(w, QCheckBox):
        w.setChecked(bool(v))
    elif isinstance(w, (QSpinBox, QDoubleSpinBox)):
        w.setValue(v)
    elif isinstance(w, ColourButton):
        w.set(v)
    elif isinstance(w, QLineEdit):
        w.setText(str(v))
    elif isinstance(w, QComboBox):
        w.setCurrentIndex(max(0, w.findData(v)))


def read(dlg):
    """{key: value} the dialog's KiaseDesign fields hold (those of the pages made)."""
    out = {}
    for k, w in getattr(dlg, "design_fields", {}).items():
        if isinstance(w, QCheckBox):
            out[k] = w.isChecked()
        elif isinstance(w, (QSpinBox, QDoubleSpinBox)):
            out[k] = w.value()
        elif isinstance(w, ColourButton):
            out[k] = w.colour
        elif isinstance(w, QLineEdit):
            out[k] = w.text().strip()
        elif isinstance(w, QComboBox):
            out[k] = w.currentData() if w.currentIndex() >= 0 and w.currentText() == w.itemText(w.currentIndex()) \
                else w.currentText().strip()
            out[k] = out[k] or ""
    return out


def read_habits(dlg):
    """{key: value} of KiaseCut's habits the dialog's KiaseDesign pages hold (HABITS; none when their page was not made)."""
    return {k: w.value() for k, w in getattr(dlg, "design_habits", {}).items()}


def save(vals):
    for k, v in vals.items():
        if k in DEFAULTS:
            put(k, v)

