"""Inspector: the selected clip's properties, with keyframes and masks (Jianying-style).

Every animatable value has a ◆ button: filled when the playhead sits on one of its
keyframes. Clicking it adds or removes a keyframe there. Changing a value that already
has keyframes edits the keyframe at the playhead, or adds one, as Jianying does. Choices
(font, blend mode, mask shape, invert) have ◆ too: their keyframes hold until the next one.
Edits are reported after a short pause so typing or spinning produces one rebuild.

Scale has an X and a Y value with a link button between them: linked (the default), changing
one changes the other in proportion and keyframes go on both. Built-in assets (assets.py)
add a 素材參數 section: size in canvas pixels, colours and the shape's own settings, each
with its ◆ like any other value. A text's 對齊 row has Lunacy's two sets: left / centre / right /
justified, then top / middle / bottom (in a 文字框 of a fixed height); 文字框 picks Lunacy's
自動寬度 / 自動高度 / 固定大小 (edit.set_text_box) and 框大小 types its width and height (0:
automatic). Text also has a fill toggle and an independently coloured, sized, aligned outline. A component's clip
(元件, components.py) adds 元件參數: the
component's parameters - words, colours, pictures, switches - as this clip's own values, each
with ◆ and ↺ (back to what the component itself has). A compound clip with 套用至背景 clips or
filter clips inside (project.backdrop_inside) gets 背景效果套用到片段下面 (效果穿透).

One class serves two tabs: part="main" (type, text, picture, sound) and part="mask" (the
mask: on / off, shape, invert and its values), each with its own keyframe controls. A
複合片段 mask also picks its compound (set_compounds gives the list), whether its alpha or
its brightness cuts, and 預覽複合片段: the compound shown over the clip (only while it is on),
at the 不透明度 typed beside it.

Pictures, texts and compound clips get Lunacy's align buttons at the top (left, centre,
right, top, middle, bottom: several clips line up with each other, one with the canvas) and,
with two or more, 平均間距 and the gap between them (typing one sets it; it may be negative).

With several clips selected the form shows what they have in common: a value they share
is shown, one that differs shows "--", and typing a value sets it on all of them.
"""
import shiboken6
from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QValidator
import os
import re

from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QSpinBox,
                               QHBoxLayout, QLabel, QLineEdit, QMenu, QPlainTextEdit, QPushButton, QToolButton, QVBoxLayout,
                               QWidget)

from .. import theme
from .. import soundfx
from .. import assets, camera, lights, livepicture, mesh, mesh3d, parenting, textures, build, components, curves, edit, layoutrun, lfo, mapping, menugroups, normalize, project, textanim, textlayout, textvars, viz
from .. import fonts as fontlib
from ..i18n import N_, tr
from ..numberinfo import ANIM_ROWS, HARD, PARAMS, PLACE_ROWS
from . import habits, icons, linkmark, look, motion, softkeyboard, typecaret
from .colorpick import pick_color, qcolor, rgba
from .library import PictureDrop
from . import ask
from .mediapick import pick_button
from .segtabs import SegTabs
from .gradientbar import GradientEditor
from .params import PARAM_MIME
from .speedcurve import SpeedCurveEditor
from .timeline import US, timecode
from .wrapdrag import WrapDrag

DEBOUNCE_MS = 350

# 文字沿路徑's menus: setting -> ((stored value, name), ...)
PATH_NAMES = {
    "path_style": (("rotate", N_("跟著路徑轉")), ("upright", N_("保持直立")), ("bend", N_("彎曲變形")),
                   ("skew", N_("傾斜（直筆畫垂直）")), ("radial", N_("朝向路徑中心"))),
    "path_fit": (("none", N_("照原本字距")), ("fit", N_("撐滿路徑")), ("repeat", N_("重複填滿"))),
    "path_overflow": (("extend", N_("直線延伸")), ("wrap", N_("循環繞回")), ("hide", N_("隱藏"))),
    "path_side": (("base", N_("字在線上方")), ("middle", N_("線穿過字中間")), ("below", N_("字在線下方"))),
}

BASED_NAMES = (("字元", "char"), ("字元（不含空白）", "nospace"), ("詞", "word"), ("行", "line"))      # (textanim.BASED / SHAPES)
SHAPE_NAMES = (("方形", "square"), ("上斜坡", "ramp_up"), ("下斜坡", "ramp_down"), ("三角形", "triangle"), ("圓形", "round"),
               ("平滑", "smooth"))
ADV_KEYS = ("word_spacing", "baseline", "scale_h", "scale_v", "indent", "space_before", "space_after", "reveal", "max_chars",
            "max_lines")                                    # (on the 文字進階 page)
ANIM_RE = re.compile(r"^an\d+_")
TEXT_PAINTS = (("純色", "solid"), ("漸變", "gradient"))     # (a text's fill / outline: textlayout draws these two)
GRAD_KEYS = ("fill_angle", "stroke_angle")                 # (in the 顏色 / 外框 rows' gradient part: _text_paint)
def hard_limits(group, key):
    """(lo, hi) a value of group / key can be typed to (None: unlimited)."""
    if group == "asset":
        from .. import assets
        return assets.hard_range(key)
    return HARD.get((group, key), (None, None))


def mark_bound(w, names, text):
    """Number field w outlined, and its tooltip saying what it follows: text (an expression, a 映射 or an LFO), names (the component
    parameters that set it)."""
    if (names, text) == getattr(w, "bound_names", None):
        return
    if getattr(w, "bound_names", None) is None:
        w.own_tip = w.toolTip()                          # (what the field itself says: shown again when it follows nothing)
    w.bound_names = (names, text)
    look.set_sheet(w, "QDoubleSpinBox { border: 1px solid #e0a030; }" if text else
                   "QDoubleSpinBox { border: 1px solid #b07cff; }" if names else "")
    said = "" if not text else lfo.label(text) if lfo.is_lfo(text) else \
        tr("映射：{src}　{what}").format(src=text.get("src", ""), what=mapping.label(text)) if mapping.is_mapping(text) else \
        tr("表達式：{text}").format(text=text) if isinstance(text, str) else ""           # (an LFO and a 映射 are dicts, not the words of an expression)
    w.setToolTip(said + ("\n" if said and names else "") +
                 (tr("元件參數：{names}").format(names=tr("、").join(names)) if names else "") or w.own_tip)


MASK_NAMES = (("無", None), ("線性", "line"), ("鏡面", "mirror"), ("圓形", "circle"), ("矩形", "rectangle"), ("路徑", "path"),
              ("複合片段", "compound"), ("圖片", "image"), ("影片", "video"), ("軌道", "track"))
MATTE_NAMES = (("Alpha（不透明度）", "alpha"), ("明度", "luma"))
ALIGN_NAMES = (("靠左", "left"), ("置中", "center"), ("靠右", "right"), ("齊頭尾（左右對齊）", "justify"))
VALIGN_NAMES = (("靠上（文字框固定高度時）", "top"), ("垂直置中（文字框固定高度時）", "middle"),
                ("靠下（文字框固定高度時）", "bottom"))
BOX_NAMES = (("自動寬度", "auto", "文字框跟著文字長大，不換行"),
             ("自動高度", "auto_h", "固定寬度，文字超過就換行，高度跟著文字"),
             ("固定大小", "fixed", "固定寬高：文字在框裡換行，靠上／置中／靠下"))
STROKE_ALIGN_NAMES = (("內邊框", "inside"), ("中邊框", "center"), ("外邊框", "outside"))
SCRIPT_NAMES = (("一般", "none"), ("上標", "super"), ("下標", "sub"))
# the check boxes of a text (key, label, what it does): after 逐行斜 / 大小寫 in the panel
TEXT_SWITCHES = (("bold", N_("粗體"), N_("字加粗（字體本身沒有粗體版時也行）。字體有粗體版的話，直接選那個字體會更好看")),
                 ("small_caps", N_("小型大寫"), N_("小寫字變成較小的大寫字")),
                 ("underline", N_("底線"), N_("每個字下面一條線，顏色同字")),
                 ("strike", N_("刪除線"), N_("每個字中間一條線，顏色同字")),
                 ("stroke_below", N_("外框在填色下面"), N_("外框畫在填色後面（預設在前面）")),
                 ("autofit", N_("自動縮字"), N_("文字超出固定寬高的文字框時，自動縮小字號到放得下")))
CASE_NAMES = (("原樣", "none"), ("全部大寫", "upper"), ("全部小寫", "lower"), ("每字首大寫", "title"))      # (textlayout.CASES)
DASH_NAMES = (("實線", "solid"), ("虛線", "dash"), ("點線", "dot"), ("點劃線", "dashdot"))       # (dashes.STYLES / CAPS)
CAP_NAMES = (("圓頭", "round"), ("平頭", "butt"))
JOIN_NAMES = (("圓轉角", "round"), ("尖轉角", "miter"), ("斜轉角", "bevel"))       # (textlayout.JOINS)
BOX_KEYS = ("box_w", "box_h")
# The boxes of the clips' keyframeable switches (edit.SWITCHES): widget name -> (group, key)
SWITCH_BOXES = {"camera_on": ("camera", "on"), "shade_cast": ("shade", "cast"), "shade_receive": ("shade", "receive"),
                "light_shadow": ("light", "shadow"), "solid_on": ("solid", "on"), "solid_advanced": ("solid", "advanced"),
                **{k: ("transform", k) for k in edit.SWITCHES["transform"]}, "fx_through": ("clip", "fx_through"),
                "group_matte": ("matte_keys", "on"), "group_show": ("matte_keys", "show"), "group_body": ("matte_keys", "body"),
                "group_invert": ("matte_keys", "invert"), "mask_on": ("mask", "enabled"), "mask_hair": ("mask", "hair_on")}
DECOR_ROWS = {"shadow": ("shadow_x", "shadow_y", "shadow_blur"),
              "bg": ("bg_pad_t", "bg_pad_b", "bg_pad_l", "bg_pad_r", "bg_radius")}
DECOR_KEYS = DECOR_ROWS["shadow"] + DECOR_ROWS["bg"]
EASING_NAMES = (("線性", "linear"), ("緩入", "ease_in"), ("緩出", "ease_out"), ("緩入緩出", "ease_in_out"))
BLEND_NAMES = (("正常", "normal"), ("正片疊底", "multiply"), ("濾色", "screen"), ("疊加", "overlay"),
               ("變暗", "darken"), ("變亮", "lighten"), ("顏色減淡", "color_dodge"), ("顏色加深", "color_burn"),
               ("強光", "hard_light"), ("柔光", "soft_light"), ("差值", "difference"), ("排除", "exclusion"),
               ("相加", "add"))
PASS_THROUGH = ("穿透", "pass_through")          # (groups only)
ANCHOR_POINTS = {(-1, -1): "左上角", (0, -1): "上邊中間", (1, -1): "右上角", (-1, 0): "左邊中間", (0, 0): "中心",
                 (1, 0): "右邊中間", (-1, 1): "左下角", (0, 1): "下邊中間", (1, 1): "右下角"}
KEY_ON, KEY_ANIMATED = "#ffb020", "#c9933a"      # a keyframe here; animated, none here


def key_button(clicked):
    """A ◆ button (its state set by Inspector._key_state)."""
    b = QPushButton()
    b.setFixedWidth(26)
    b.setIconSize(QSize(16, 16))
    b.setIcon(icons.key_icon("off"))
    b.setProperty("key", "off")
    b.setToolTip(tr("在播放頭新增／刪除關鍵幀"))
    b.clicked.connect(clicked)
    return b


class SpinBox(QDoubleSpinBox):
    """Number input that ignores the mouse wheel, so scrolling the panel never edits.

    Press and drag up / down to change the value (a step per 2 px - 設定 ▸ 使用習慣; Shift for tenths, Ctrl
    for tens of steps); the pointer hides and wraps at the window's top and bottom, so a drag
    never runs out of room, and comes back on the field (wrapdrag.py); a click without dragging
    starts typing. It can show "--" (values
    that differ across a selection); `edited` fires for the user's changes, including
    typing the very number that was hidden behind "--".

    Limits work like Blender's (set_limits): dragging stays inside the soft limits (or the
    value it started from, when that is already outside them); typing a number, or dragging
    with Alt held, goes up to the hard limits, which may be none at all."""
    edited = Signal(float)
    own_drag = True                  # (its drag is its own, not spindrag.py's)
    SCRUB_PX = 3
    UNBOUNDED = 1e9
    drag_axes = "y"                  # "xy": a drag to the right counts as up too (a field alone in a row, as the frame rate's)

    def __init__(self, *a):
        super().__init__(*a)
        self.mixed = False
        self.on_param_drop = None        # f(parameter id): a component's parameter dragged onto the number
        self.soft = None                 # (lo, hi) dragging keeps to; None: the hard range
        self._typed = False              # the user typed over "--" and has not finished yet
        self._scrub = None               # press position / value while dragging the number
        self._wrap = WrapDrag(self.lineEdit(), axes="y")
        self._hop = motion.Hop(self.lineEdit())          # (the number hops up as it grows, down as it shrinks)
        self.editing = False             # typing (after a click), until Enter / leaving
        self.valueChanged.connect(self._changed)
        self.lineEdit().textEdited.connect(self._typing)
        self.editingFinished.connect(self._finished)
        self.lineEdit().installEventFilter(self)
        self.lineEdit().setCursor(Qt.SizeVerCursor)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setButtonSymbols(QDoubleSpinBox.NoButtons)    # dragging replaces the arrows

    def eventFilter(self, obj, e):
        t = e.type()
        if obj is not self.lineEdit() or not self.isEnabled():
            return False
        if t in (QEvent.DragEnter, QEvent.DragMove, QEvent.Drop) and self.on_param_drop is not None \
                and e.mimeData().hasFormat(PARAM_MIME):
            e.acceptProposedAction()
            if t == QEvent.Drop:
                self.on_param_drop(bytes(e.mimeData().data(PARAM_MIME)).decode("utf-8"))
            return True
        if t == QEvent.FocusOut:
            self.editing = False
            return False
        if self.editing:                                 # typing: the field behaves normally
            return False
        if t == QEvent.MouseButtonPress and e.button() == Qt.LeftButton:
            self._scrub = {"y": e.position().y(), "x": e.position().x(), "at": e.position(), "v": self.value(), "moved": False}
            self._wrap.start(self.drag_axes)
            return True
        if t == QEvent.MouseMove and self._scrub is not None:
            at = self._wrap.pos(e)
            dy = self._scrub["y"] - at.y() + (at.x() - self._scrub["x"] if self.drag_axes == "xy" else 0)
            if not self._scrub["moved"] and abs(dy) < self.SCRUB_PX:
                return True
            self._scrub["moved"] = True
            k = 0.1 if e.modifiers() & Qt.ShiftModifier else 10 if e.modifiers() & Qt.ControlModifier else 1
            v = self._scrub["v"] + round(dy / habits.state["drag_px"]) * self.singleStep() * k
            lo, hi = self.minimum(), self.maximum()
            if self.soft and not e.modifiers() & Qt.AltModifier:      # Alt: past the soft limits
                lo = max(lo, min(self.soft[0], self._scrub["v"]))
                hi = min(hi, max(self.soft[1], self._scrub["v"]))
            v = min(max(v, lo), hi)
            if abs(v - self.value()) > 1e-12 or self.mixed:
                self._hop.kick(1 if v > self.value() else -1)
                self.mixed = False
                self.setValue(v)
            return True
        if t == QEvent.MouseButtonRelease and self._scrub is not None:
            moved, at, self._scrub = self._scrub["moved"], self._scrub["at"], None
            self._wrap.stop(at)                          # (the pointer back on the field, as in Blender)
            if not moved:                                # a click: edit the number
                self.editing = True
                self.lineEdit().setFocus(Qt.MouseFocusReason)
                QTimer.singleShot(0, self.lineEdit().selectAll)    # after Qt's own focus handling
                softkeyboard.show()                      # (Android: this release never reaches the field, which would ask for the keyboard)
            else:
                self.lineEdit().clearFocus()             # (Qt focused it on the press)
            return True
        return False

    def wheelEvent(self, e):
        e.ignore()

    def set_limits(self, lo, hi, hard_lo=None, hard_hi=None):
        """Soft limits lo..hi for dragging; hard ones (None: unlimited) for typing and Alt."""
        self.setRange(-self.UNBOUNDED if hard_lo is None else hard_lo,
                      self.UNBOUNDED if hard_hi is None else hard_hi)
        self.soft = (max(lo, self.minimum()), min(hi, self.maximum()))
        self.updateGeometry()

    def _hint(self, base):
        """Sized for the soft range (an unlimited one would make the field enormous)."""
        if not self.soft:
            return base
        fm = self.fontMetrics()
        text = lambda v: self.prefix() + QDoubleSpinBox.textFromValue(self, v) + self.suffix()
        w = max(fm.horizontalAdvance(text(v)) for v in self.soft)
        return QSize(min(base.width(), w + 16), base.height())

    def _number(self, text):
        """The number typed (prefix and suffix left out), or None."""
        body = text
        for part in (self.prefix(), self.suffix()):
            if part:
                body = body.replace(part, "")
        try:
            return float(body.strip().replace(",", "."))
        except ValueError:
            return None

    def validate(self, text, pos):
        """A number past the hard limits is taken too (and set to the limit), not refused."""
        out = super().validate(text, pos)
        if out[0] != QValidator.Acceptable and self._number(text) is not None:
            return QValidator.Acceptable, text, pos
        return out

    def valueFromText(self, text):
        v = self._number(text)
        if v is None:
            return super().valueFromText(text)
        return min(max(v, self.minimum()), self.maximum())

    def sizeHint(self):
        return self._hint(super().sizeHint())

    def minimumSizeHint(self):
        return self._hint(super().minimumSizeHint())

    def busy(self):
        """Whether the user is on the number right now: scrubbing it, or part way through typing one."""
        return bool(self._scrub and self._scrub["moved"]) or \
            self.editing and self.lineEdit().isModified()          # (leaving the field ends `editing`)

    def show_value(self, v):
        if self.busy():
            return                                       # (never written over from outside meanwhile)
        self.blockSignals(True)
        self.mixed = self._typed = False
        self.setValue(v)
        self.blockSignals(False)
        self.lineEdit().setText(self.textFromValue(self.value()))

    def show_mixed(self):
        if self.busy():
            return
        self.mixed, self._typed = True, False
        self.lineEdit().setText("--")

    def textFromValue(self, v):
        return "--" if self.mixed else super().textFromValue(v)

    def _typing(self, _text):
        if self.mixed:
            self.mixed, self._typed = False, True

    def _changed(self, v):
        self.mixed = self._typed = False
        if self._scrub is not None and self.isVisible():
            self.lineEdit().repaint()                    # the number is drawn before what reacts to it (a slow reaction, on a tablet,
                                                         #  would leave the old number up until the finger lifts)
        self.edited.emit(v)

    def _finished(self):
        self.editing = False
        self.lineEdit().setModified(False)               # (typing is over: values from outside show again)
        # typing the very number hidden behind "--" changes no value, so valueChanged is
        # silent: report it here
        if self._typed:
            self._typed = False
            self.edited.emit(self.value())

    def let_go(self):
        """The typing is over without being reported: the box is about to show something else's number."""
        self._typed = False
        self._finished()


FRAME_INTERP_NAMES = ((N_("最近幀"), "nearest"), (N_("混合"), "blend"), (N_("光流"), "flow"))      # 補格


class ComboBox(QComboBox):
    def wheelEvent(self, e):
        e.ignore()


class SectionLabel(QLabel):
    """A heading of the form (素材參數, 關鍵幀, ...): the rows under it fold away when it is clicked (once a CatForm has it:
    on_toggle). The words stay as they are; the little triangle is drawn in front of them."""

    def __init__(self, title):
        super().__init__(title)
        self.setObjectName("title")
        self.on_toggle = None
        self.folded = False
        self.separated = False                          # a line over it (every heading of a page but the first)

    def set_foldable(self, handler, separated=False):
        self.on_toggle = handler
        self.separated = separated
        self.setContentsMargins(14, 16 if separated else 2, 0, 6)       # (a separated one: 8 px over its line, 8 under)
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, e):
        if self.on_toggle is not None and e.button() == Qt.LeftButton:
            self.on_toggle()
        else:
            super().mousePressEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.on_toggle is None:
            return
        from PySide6.QtGui import QPainter, QPolygonF
        from PySide6.QtCore import QPointF
        p = QPainter(self)
        if self.separated:
            p.setPen(QColor("#888888"))
            p.drawLine(0, 8, self.width(), 8)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(self.palette().color(self.foregroundRole()))
        y = (self.height() + (16 if self.separated else 2) - 6) / 2
        if self.folded:
            p.drawPolygon(QPolygonF([QPointF(3, y - 4), QPointF(3, y + 4), QPointF(9, y)]))
        else:
            p.drawPolygon(QPolygonF([QPointF(2, y - 3), QPointF(10, y - 3), QPointF(6, y + 3)]))
        p.end()


def section(title):
    return SectionLabel(title)


# a clip's fields that no form is built by (Inspector._form_key): which one it is, where it lies, what is only shown in the form
FORM_FREE = {"id", "name", "start_us", "duration_us", "source_start_us", "effects", "expr", "links", "parent", "color", "markers", "opacity"}

CATEGORIES = (("params", N_("參數")), ("transform", N_("形變")), ("look", N_("外觀")), ("textadv", N_("文字進階")), ("time", N_("時間")), ("sound", N_("聲音")))


class CatForm:
    """What the builders get as `form`: a QFormLayout split into pages, one per category.
    `cat` says which page the next rows go to ("head" / "foot" are always shown, the others by the tab row)."""

    def __init__(self, enabled=True, folded=None):
        self.folded = folded if folded is not None else set()     # titles of the headings folded (kept by the Inspector)
        self.groups = []                           # [{"head": SectionLabel, "rows": [widget], "lay": QFormLayout}], page by page
        self.current = {}                          # category -> its last group
        self.wanted = {}                           # widget -> whether its row is meant to show (a folded group hides it for now)
        self.cat = "params"
        self.enabled = enabled                     # False: one page for everything (the layout before the categories)
        self.pages = {}                            # category -> (page widget, its QFormLayout)
        self.home = {}                             # widget -> the QFormLayout holding its row

    def layout_of(self, cat=None):
        cat = (cat or self.cat) if self.enabled or (cat or self.cat) in ("head", "foot") else "params"
        if cat not in self.pages:
            page = QWidget()
            lay = QFormLayout(page)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)       # every input fills its row
            self.pages[cat] = (page, lay)
        return self.pages[cat][1]

    def addRow(self, *args):
        lay = self.layout_of()
        lay.addRow(*args)
        for a in args:
            if isinstance(a, QWidget):
                self.home[a] = lay
        if len(args) == 1 and isinstance(args[0], SectionLabel):          # a heading: the rows after it are its group
            head = args[0]
            group = {"head": head, "rows": [], "lay": lay}
            self.groups.append(group)
            self.current[self.cat] = group
            head.folded = head.text() in self.folded
            head.set_foldable(lambda g=group: self.fold(g), separated=self.cat == "foot" or any(g["lay"] is lay for g in self.groups[:-1]))
            return
        group = self.current.get(self.cat)
        widgets = [a for a in args if isinstance(a, QWidget)]
        if group is not None and widgets:
            group["rows"].append(widgets[-1])
            if group["head"].folded:
                lay.setRowVisible(widgets[-1], False)

    def fold(self, group):
        """Fold the rows under a heading, or show them again (the ones that were hidden for another reason stay hidden)."""
        head = group["head"]
        head.folded = not head.folded
        (self.folded.add if head.folded else self.folded.discard)(head.text())
        for w in group["rows"]:
            group["lay"].setRowVisible(w, False if head.folded else self.wanted.get(w, True))
        head.update()

    def refold(self):
        """The headings folded as they are now (another form may have changed that while this one was put away)."""
        for group in self.groups:
            if group["head"].folded != (group["head"].text() in self.folded):
                self.fold(group)

    def setRowVisible(self, widget, on):
        self.wanted[widget] = on
        lay = self.home.get(widget) or self.layout_of()
        if on and any(widget in g["rows"] and g["head"].folded for g in self.groups):
            on = False
        lay.setRowVisible(widget, on)

    def isRowVisible(self, widget):
        return (self.home.get(widget) or self.layout_of()).isRowVisible(widget)

    def category_of(self, widget):
        """The category whose page holds the widget (None: not in a page)."""
        while widget is not None:
            for cat, (page, _lay) in self.pages.items():
                if page is widget:
                    return cat
            widget = widget.parentWidget()
        return None


OWN = "own"                              # (Inspector._form_key: the form is one clip's alone)


class Inspector(QWidget):
    pivot_units = None                              # (clip, clip time) -> (x, y): what shows a stored 中心點 in widths / heights
    pk, pk_text = {}, False
    scene_check = None                              # clip -> whether it is in a 攝影機 scene (its 3D fields show)
    parentChosen = Signal(list, object)             # clip ids, the clip to bind them to (None: unbind)
    parent_choices = []                             # [(clip id, name)] they can be bound to
    pk = {}
    # every edit names the clips it applies to (the whole selection)
    textEdited = Signal(list, dict)                 # clip ids, {field: value}
    typingChanged = Signal()                        # words typed in 內容: they, the caret or the selection changed
    words_caret = None                              # typecaret.Caret of the 內容 box (one text clip)
    paramEdited = Signal(list, str, str, object)    # clip ids, group, key, value (number or colour)
    keyToggled = Signal(list, str, str)             # clip ids, group, key
    easingChosen = Signal(list, str, list)          # clip ids, easing name, parameter groups
    maskKindChosen = Signal(list, object)           # clip ids, kind or None
    maskPathEdit = Signal()                         # 編輯路徑: the pen on the selected clip's 路徑 mask
    maskCutRequested = Signal()                     # AI 去背…: cut the selected picture / video clip out (matting_dialog.py)
    fontRescanRequested = Signal()                  # 重新掃描字體, from the font list
    maskInvertChosen = Signal(list, bool)           # clip ids, invert
    maskEnabledChosen = Signal(list, bool)          # clip ids, on
    maskHairChosen = Signal(list, bool)             # clip ids, show the 髮絲 of a 路徑 mask
    maskCompoundChosen = Signal(list, str)          # clip ids, compound id (a compound mask's)
    maskImageChosen = Signal(list, str)             # clip ids, picture file (an image mask's; "" : browse)
    maskVideoChosen = Signal(list, str)             # clip ids, video file (a video mask's; "" : browse)
    maskMediaPreviewed = Signal(list, str, str)     # clip ids, "image" / "video" / "compound", file (compound id): shown, not chosen yet (liveCancelled puts it back)
    maskTrackChosen = Signal(list, str)             # clip ids, track id (a 軌道 mask's: of the clip's level)
    matteRegionChosen = Signal(bool)                # 編輯區域: a compound mask's part, on the timeline
    maskMatteChosen = Signal(list, str)             # clip ids, "alpha" / "luma"
    mattePreviewChosen = Signal(bool)               # 預覽複合片段 or its opacity changed
    ghostChosen = Signal(bool, float)               # 顯示被遮住的部分 or its opacity changed (on, 0 - 1)
    keyJump = Signal(int)                           # -1 previous keyframe, +1 next
    placeEditChanged = Signal()                     # 編輯位置 of a component's picture switched: self.place_edit
    maskEditChanged = Signal()                      # 編輯遮罩 switched (the 遮罩 tab): self.mask_edit
    canvasChosen = Signal(list, bool)               # clip ids, 畫布: own size (True) or the level's (a group)
    liveEdited = Signal(list, str, str, object)     # clip ids, group, key, value: before the edit is made
    liveCancelled = Signal()                        # a live preview (a colour being picked) was given up
    pathFollowChosen = Signal(object)               # id of the shape / path clip the clips follow, or None
    lookAtChosen = Signal(object)                   # id of the clip a 相機 object looks at, or None
    pivotMiddleRequested = Signal(list)             # group ids: 中心點移到內容中央
    anchorGridRequested = Signal(int, int)          # the 錨點 9-grid: -1 / 0 / 1 along the clip's x, y (y down)
    alignRequested = Signal(str)                    # left / hcenter / right / top / vcenter / bottom
    speedChosen = Signal(list, float)               # clip ids, speed
    lengthChosen = Signal(list, float)              # clip ids, 目標長度 (us): the speed that makes them last that
    keepPitchChosen = Signal(list, bool)            # clip ids, 保持音高
    textAnimAction = Signal(list, str, object)      # clip ids, "add" / "remove" (its number): 文字動畫器
    textVarAction = Signal(list, str, object)       # clip ids, "add" (kind) / "remove" (name) / "set" ((name, fields))
    speedCurveChosen = Signal(list, object)         # clip ids, 曲線變速 points (None: turn it on, False: off; or {points, reverse})
    frameInterpChosen = Signal(list, str)           # clip ids, 補格 (project.FRAME_INTERPS)
    groupMatteChosen = Signal(list, dict)           # group ids, {on / show / invert / body: bool} that changed
    groupAnchorChosen = Signal(list, bool)          # group ids, 中心點跟隨最下層物件 on
    throughChosen = Signal(list, bool)              # compound clip ids, 效果穿透 on
    normalizeChosen = Signal(list, object)          # clip ids, 標準化's (level, mode "peak" / "lufs" or None: as it is) or None (off)
    channelsChosen = Signal(list, str)              # clip ids, 聲道 mode (soundfx.CHANNEL_MODES)
    shadowKindChosen = Signal(list, str)            # text clip ids, 陰影 of "text" (the words) or "clip" (edit.set_shadow_kind)
    eqChosen = Signal(list, dict)                   # clip ids, the EQ first in their chains: {"values": {..}, "enabled": bool, "reset": True}
    freezeChosen = Signal(list, bool, object)       # clip ids, frozen, frame (clip time us) or None: keep it
    spacingRequested = Signal(object)               # the gap between the selected clips (None: their average)
    paramReset = Signal(list, list)                 # clip ids, component parameter ids: back to the component's
    paramBindRequested = Signal(str, str, list)     # parameter id ("": a new one), number prop, clip ids: 設為參數
    paramUnbindRequested = Signal(list)             # [(clip id, prop)]: 解除參數
    exprRequested = Signal(list, str)               # clip ids, number prop: 表達式… (edit the expression of the number)
    exprCleared = Signal(list, str)                 # clip ids, number prop: 清除表達式
    exprChosen = Signal(list, str, str)             # clip ids, number prop, expression: 綁定到全局參數 (its name)
    obsPicked = Signal(list, dict)                  # clip ids, the source of OBS they show now ({"uuid", "name", "width", "height"}: livepicture.py)
    vizEdited = Signal(list, dict)                  # clip ids, {Audio Visualizer setting: value} (viz.py)
    audioStreamChosen = Signal(list, int)           # clip ids, which of the file's sound streams plays

    def __init__(self, parent=None, part="main"):
        super().__init__(parent)
        self.part = part
        self.groups = ["mask"] if part == "mask" else ["transform", "text", "clip", "asset", "params", "camera", "solid", "light"]
        self.setMinimumWidth(300)
        lay = QVBoxLayout(self)
        self.body = QWidget()
        lay.addWidget(self.body)
        lay.addStretch()
        self._last_font = None
        self.fonts = []                   # [{path, name}] installed fonts (fonts.py), for the picker
        self.compounds = []               # [(id, name)] compounds a compound mask can use here
        self.sound_tracks = []            # [(id, name)] tracks of the open level an Audio Visualizer can listen to
        self.images = []                  # [(path, name)] pictures an image mask can use
        self.videos = []                  # [(path, name)] videos a video mask can use
        self.tracks = []                  # [(id, name)] tracks of the open level a 軌道 mask can use
        self.picture_of = lambda md: None  # the picture a drag carries (dropped on an image picker)
        self.layout_control = None         # the 自動排版 sections (layout_control.py; set by the window)
        self.fields_control = None         # the 不去交錯 row of interlaced videos (fields_control.py; set by the window)
        self.pivot_control = None          # 中心點移到內容中央 (group_pivot_control.py; set by the window)
        self.text_nodes = None             # the 文字節點 row (text_nodes.py; set by the window)
        self.component_of = lambda: None   # the component being edited (its content), or None
        self.expr_texts = {}              # {number prop: its expression} of the primary clip (表達式)
        self.rack_names = lambda: []      # the names of the global parameters (全局參數架)
        self.link_marked = set()          # the props whose fields are outlined as bound to one
        self.menu_extender = None         # f(menu, clip ids, number prop): adds the binding entries to a number's menu
        self.matte_region = False         # 編輯區域 (kept while clips change)
        self.matte_preview = False        # 預覽複合片段 (kept while clips change)
        self.matte_opacity = 0.5          # how strongly it shows (0 - 1)
        self.mask_ghost = True            # 顯示被遮住的部分: while the mask is edited, the clip without it, faint, under it
        self.ghost_opacity = 0.3          # how strongly that shows (0 - 1)
        self.through_row = False          # the form has 效果穿透 (shape says when)
        self.clip_ids = []
        self.place_edit = None            # image parameter whose picture the preview places (編輯位置)
        self.mask_edit = False            # 編輯遮罩 (the 遮罩 tab): the preview edits the clip's mask - on only when asked
        self.fps = 60.0                   # the editor's frames per second (凍結幀 counts in them)
        self.playhead_t = 0               # the playhead in the primary clip's time
        self.shape = None                 # what the form was built for
        self.kept_forms = {}              # form key -> FORM_STATE of a form built before, hidden (_put_form)
        self.form_key = None              # the open form's key (None: it is not kept)
        self.stamp = None                 # () -> something else whenever what is in a clip may have changed (the window says)
        theme.on_change(self._rebuild)
        self.streams = []                 # the labels of the clips' file's sound streams (when several)
        self.curve_rows = False           # the form has 曲線變速's editor (every clip has a curve)
        self.widgets = {}
        self.cats, self.cat_tabs, self.cat_form, self.cat = [], {}, None, None
        self.pending = {}
        self.timer = QTimer(self, singleShot=True, interval=DEBOUNCE_MS)
        self.timer.timeout.connect(self._paused)
        self.held = lambda: False        # whether the mouse is still down on a change (the window says)
        self._build(None)

    # -- form -----------------------------------------------------------------------------------
    @property
    def clip_id(self):
        return self.clip_ids[0] if self.clip_ids else None

    transition = None                               # 轉場's panel (transition_panel.py), made when one is first picked

    def show_transition(self, j, comp, fps):
        """Show the transition of Join j (transitions.py; comp: its compound) in place of the clips' form, or (j None) the
        form again. Returns the panel (None when it was never needed)."""
        if j is None and self.transition is None:
            return None
        if self.transition is None:
            from .transition_panel import TransitionPanel
            self.transition = TransitionPanel()
            self.layout().insertWidget(0, self.transition)
        self.transition.show_join(j, comp, fps)
        self.body.setVisible(j is None)
        return self.transition

    # Building a form takes 60 - 150 ms, and a click on another kind of layer needs another form: those built last are kept,
    # hidden, and put back for a clip they fit (show_clips fills in the values, as it does when the form stays for an alike clip).
    KEEP_FORMS = 6
    # what the builders leave on the panel for the code that fills the form in (tests/test_inspector_kept_forms.py looks after this list)
    FORM_STATE = ("body", "widgets", "link_marked", "cats", "cat_tabs", "cat_form", "cat", "cat_row", "cat_key_now", "words_caret", "anim_text",
                  "_text_paint_rows", "_dash_rows", "_dash_form", "_group_rows", "_group_form", "_viz_form", "_asset_form", "_asset_rows",
                  "borders_list", "borders_now", "borders_shown", "_last_font")

    def _form_key(self, shape, clips, c):
        """What a form that is kept can be put back for, or None: this one is always built. Next to what tells the open form
        from the one needed (shape), all a builder asks a clip about: which fields it has. The form of a clip that is made of
        the clip's own content (a compound, a group, variables of a text, …) is for that clip alone, until the next edit."""
        if c is None:
            return None
        if c["type"] in ("compound", "group") or any(c.get(k) for k in ("viz", "camera", "light", "layout")) \
                or textvars.variables(c.get("text") or {}):
            return None if self.stamp is None else (OWN, self.stamp(), shape, tuple(k["id"] for k in clips), self.use_categories)
        return (shape, tuple(sorted(k for k, v in c.items() if v and k not in FORM_FREE)), bool((c.get("mask") or {}).get("hair")),
                len(clips) == 1 and curves.is_animated((c.get("text") or {}).get("content")), self.use_categories)

    def _switches(self):
        """The switches of the panel that a form shows without being told by show_clips."""
        return self.mask_edit, self.matte_region, self.matte_preview, self.matte_opacity, self.mask_ghost, self.ghost_opacity

    def _drop_forms(self):
        """The forms kept are not right any more (a list or a colour they were built with changed)."""
        for state in self.kept_forms.values():
            state["body"].deleteLater()
        self.kept_forms.clear()

    def _rebuild(self):
        """The form is built again the next time clips are shown, and none is put back."""
        self.shape = self.form_key = None
        self._drop_forms()

    def _put_form(self, key, c):
        """The form for c: one kept, or built. The one that was there is kept if it can be."""
        stays = self.form_key is not None and (self.form_key[0] != OWN or self.form_key[1] == self.stamp())
        was = {k: self.__dict__[k] for k in self.FORM_STATE if k in self.__dict__} if stays else None
        was_key = (self.form_key, self._switches())
        state = self.kept_forms.pop((key, self._switches()), None) if key is not None else None
        if state is None:
            self._build(c, keep_old=was is not None)
        else:
            old = self.body
            self.__dict__.update(state)
            self._swap_body(old, was is not None)
            self.body.setVisible(self.transition is None or not self.transition.clip_id)
            if self.cat_form is not None:
                self.cat_form.refold()
                want = self.cat_memory.get(self.cat_key_now)
                self.set_category(want if want in self.cats else self.cat, remember=False)
        if was is not None:
            if was_key in self.kept_forms:
                self.kept_forms.pop(was_key)["body"].deleteLater()
            self.kept_forms[was_key] = was
            while len(self.kept_forms) > self.KEEP_FORMS:                # (the one not used for longest)
                self.kept_forms.pop(next(iter(self.kept_forms)))["body"].deleteLater()
        self.form_key = key

    def _swap_body(self, old, keep_old):
        """self.body in old's place in the panel."""
        self.layout().replaceWidget(old, self.body)
        old.hide()                       # deleteLater waits for the event loop; never show both
        if not keep_old:
            old.deleteLater()

    def _build(self, c, keep_old=False):
        old = self.body
        self.body = QWidget()
        self._swap_body(old, keep_old)
        if self.transition is not None and self.transition.clip_id:     # (a transition's panel is showing in its place)
            self.body.hide()
        self.widgets = {}
        self.link_marked = set()
        self.cats, self.cat_tabs, self.cat_form = [], {}, None
        if c is None or self.part == "mask":
            form = QFormLayout(self.body)
            form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)   # every input fills its row
            if c is None:
                form.addRow(QLabel(tr("在時間軸上選一個片段")))
            else:
                self._build_mask(form, c)
            return
        form = CatForm(self.use_categories, self.folded_sections)
        self.cat_form = form
        form.cat = "transform"
        if c.get("transform") is not None and c["type"] != "filter":
            self._build_align(form)
        form.cat = "head"
        for key in (N_("類型"), N_("開始"), N_("長度")):
            self.widgets[key] = QLabel()
            form.addRow(tr(key), self.widgets[key])
        form.cat = "params"
        if c.get("text"):
            form.addRow(section(tr("文字")))
            edit_ = QPlainTextEdit()
            edit_.setFixedHeight(80)
            edit_.setPlaceholderText("--")
            edit_.textChanged.connect(lambda: self._queue("text", "content", edit_.toPlainText()))
            self.widgets["content"] = edit_
            self.words_caret = None
            if len(self.clip_ids) == 1 and not curves.is_animated(c["text"].get("content")):
                self.words_caret = typecaret.Caret(edit_)           # (shown in the picture as they are typed)
                self.words_caret.changed.connect(self._words_moved)
            self._inst_menu(edit_, "content")           # (綁定全局參數)
            form.addRow(tr("內容"), edit_)
            if self.text_nodes is not None:
                self.text_nodes.build(form)
            if len(self.clip_ids) == 1:                  # 文字變數 (one text at a time)
                self._build_vars(form, c["text"])
            font = ComboBox()
            font.setPlaceholderText("--")
            font.setMaxVisibleItems(20)
            font.activated.connect(self._font_chosen)
            font.kcPreview = self._font_preview                # (↑ ↓ in its list: the text shows that font; Esc puts it back)
            font.kcPreviewCancel = self.liveCancelled.emit
            self.widgets["font"] = font
            self._inst_menu(font, "font")
            self._fill_fonts()
            form.addRow(tr("字體"), self._with_key(font, "text", "font_path"))
            color = QPushButton()                       # (the fill colour: used often, so on the first page)
            color.clicked.connect(lambda: self._pick_color("color"))
            self.widgets["color"] = color
            self._inst_menu(color, "text_color")
            self._text_paint_rows = {}
            self._text_paint(form, "fill", tr("顏色"), color)
            row = QWidget()                              # 外框: on / off and its colour here too (its look is on the 外觀 page)
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            stroke_on = QCheckBox(tr("啟用"))
            stroke_on.clicked.connect(lambda on: self._emit_now(self.paramEdited, "text", "stroke_on", bool(on)))
            self.widgets["stroke_on"] = stroke_on
            lay.addWidget(stroke_on)
            lay.addWidget(self._key_button("text", "stroke_on"))
            stroke_color = QPushButton()
            stroke_color.clicked.connect(lambda: self._pick_color("stroke_color"))
            self.widgets["stroke_color"] = stroke_color
            self._inst_menu(stroke_color, "tc:stroke_color")
            self._text_paint(form, "stroke", tr("外框"), stroke_color, row)
            row = QWidget()
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(2)
            for name, k in ALIGN_NAMES:
                b = QPushButton()
                b.setObjectName("tool")
                b.setIcon(icons.icon("text_" + k, 18))
                b.setCheckable(True)
                b.setToolTip(tr(name, "inspector"))
                b.clicked.connect(lambda _=False, k=k: self._emit_now(self.paramEdited, "text", "align", k))
                self.widgets[("align", k)] = b
                lay.addWidget(b)
            lay.addStretch(1)
            lay.addWidget(self._key_button("text", "align"))
            form.addRow(tr("對齊", "inspector"), row)
            row = QWidget()
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(2)
            for name, k in VALIGN_NAMES:
                b = QPushButton()
                b.setObjectName("tool")
                b.setIcon(icons.icon("valign_" + k, 18))
                b.setCheckable(True)
                b.setToolTip(tr(name, "inspector"))
                b.clicked.connect(lambda _=False, k=k: self._emit_now(self.paramEdited, "text", "valign", k))
                self.widgets[("valign", k)] = b
                lay.addWidget(b)
            lay.addStretch(1)
            lay.addWidget(self._key_button("text", "valign"))
            form.addRow(tr("垂直對齊"), row)
            row = QWidget()
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(2)
            for name, k, tip in BOX_NAMES:
                b = QPushButton(tr(name, "inspector"))
                b.setCheckable(True)
                b.setToolTip(tr(tip, "inspector"))
                b.clicked.connect(lambda _=False, k=k: self._emit_now(self.paramEdited, "text", "box_mode", k))
                self.widgets[("box_mode", k)] = b
                lay.addWidget(b, 1)
            form.addRow(tr("文字框"), row)
            row = QWidget()
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(3)
            for r in PARAMS["text"]:
                if r[0] in BOX_KEYS:
                    tag = QLabel(tr(r[1], "inspector"))
                    tag.setStyleSheet(f"color: {theme.hex('text_muted')};")
                    lay.addWidget(tag)
                    spin = self._spin(("text", r[0]), *r[2:7])
                    spin.setToolTip(tr("文字框的{what}（1080 高畫面的 px，縮放 1）；0＝自動").format(what=tr(r[1], "inspector")))
                    lay.addWidget(spin, 1)
                    lay.addWidget(self._key_button("text", r[0]))
                    form.addRow(tr("框大小 px") if r[0] == BOX_KEYS[0] else "", row)       # (one row each: the ◇ of every row in the same column)
                    row = QWidget()
                    lay = QHBoxLayout(row)
                    lay.setContentsMargins(0, 0, 0, 0)
                    lay.setSpacing(3)
            form.cat = "look"
            form.addRow(section(tr("填色與外框")))
            row = QWidget()
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            fill = QCheckBox(tr("啟用"))
            fill.clicked.connect(lambda on: self._emit_now(self.paramEdited, "text", "fill", bool(on)))
            self.widgets["fill"] = fill
            lay.addWidget(fill)
            lay.addStretch(1)
            lay.addWidget(self._key_button("text", "fill"))
            form.addRow(tr("填充"), row)              # (its colour is the 顏色 row on the 參數 page)
            stroke = next(r for r in PARAMS["text"] if r[0] == "stroke")
            form.addRow(tr(stroke[1], "inspector"), self._param_row("text", *stroke))
            stroke_align = ComboBox()
            for name, value in STROKE_ALIGN_NAMES:
                stroke_align.addItem(tr(name, "inspector"), value)
            stroke_align.activated.connect(
                lambda i: self._emit_now(self.paramEdited, "text", "stroke_align", stroke_align.itemData(i)))
            self.widgets["stroke_align"] = stroke_align
            form.addRow(tr("外框位置"), self._with_key(stroke_align, "text", "stroke_align"))
            stroke_join = ComboBox()
            for name, value in JOIN_NAMES:
                stroke_join.addItem(tr(name, "inspector"), value)
            stroke_join.setToolTip(tr("外框轉角的樣子：圓角、尖角（轉角保持尖的）、斜角（轉角切掉）；虛線外框不受影響"))
            stroke_join.activated.connect(
                lambda i: self._emit_now(self.paramEdited, "text", "stroke_join", stroke_join.itemData(i)))
            self.widgets["stroke_join"] = stroke_join
            form.addRow(tr("外框轉角"), self._with_key(stroke_join, "text", "stroke_join"))
            feather = next(r for r in PARAMS["text"] if r[0] == "stroke_feather")
            form.addRow(tr(feather[1], "inspector"), self._param_row("text", *feather))
            self._dash_rows = []                     # (shown for a dashed outline only)
            for key, label, names in (("stroke_dash", N_("外框線型"), DASH_NAMES), ("stroke_cap", N_("虛線端點"), CAP_NAMES)):
                combo = ComboBox()
                for name, value in names:
                    combo.addItem(tr(name, "inspector"), value)
                combo.activated.connect(
                    lambda i, c=combo, k=key: self._emit_now(self.paramEdited, "text", k, c.itemData(i)))
                self.widgets[key] = combo
                row = self._with_key(combo, "text", key)
                form.addRow(tr(label, "inspector"), row)
                if key == "stroke_dash":
                    for r in PARAMS["text"]:
                        if r[0].startswith("stroke_dash_"):
                            w = self._param_row("text", *r)
                            form.addRow(tr(r[1], "inspector"), w)
                            self._dash_rows.append(w)
                else:
                    self._dash_rows.append(row)
            self._dash_form = form
            self._build_borders(form)
            for part, label, tip in (("shadow", N_("陰影"), N_("文字（和外框）的陰影：顏色可以有透明度")),
                                     ("bg", N_("背景"), N_("文字框後面的底色：內間隔可以是負數（比文字範圍小）"))):
                if part == "shadow":                     # (one section for the words' 陰影 and the whole clip's: project.shadow_kind)
                    form.addRow(section(tr("陰影")))
                    self._build_shadow_kind(form)
                    if self.shadow_shown == "clip":
                        self._build_shadow(form)
                        continue
                    if self.shadow_shown == "both":
                        form.addRow("", QLabel(tr("只有字")))
                else:
                    form.addRow(section(tr("文字背景")))
                row = QWidget()
                lay = QHBoxLayout(row)
                lay.setContentsMargins(0, 0, 0, 0)
                on = QCheckBox(tr("啟用"))
                on.setToolTip(tr(tip, "inspector"))
                on.clicked.connect(lambda v, k=part + "_on": self._emit_now(self.paramEdited, "text", k, bool(v)))
                self.widgets[part + "_on"] = on
                lay.addWidget(on)
                lay.addWidget(self._key_button("text", part + "_on"))
                col = QPushButton()
                col.clicked.connect(lambda _=False, k=part + "_color": self._pick_color(k))
                self.widgets[part + "_color"] = col
                self._inst_menu(col, f"tc:{part}_color")
                lay.addWidget(col, 1)
                lay.addWidget(self._key_button("text", part + "_color"))
                form.addRow(tr(label, "inspector"), row)
                if part == "bg":                         # 內間隔: all four sides at once, then each (上 | 下, 左 | 右)
                    every = SpinBox()
                    every.set_limits(-500.0, 500.0)
                    every.setDecimals(1)
                    every.setKeyboardTracking(False)
                    every.setToolTip(tr("四邊一起設定（px，1080 高的畫面、縮放 1；負的往文字裡縮）；下面可以分開設定"))
                    every.edited.connect(lambda v: [self._queue("text", f"bg_pad_{k}", v) for k in textlayout.PADS])
                    self.widgets["bg_pad_all"] = every
                    form.addRow(tr("背景內間隔 px"), every)
                    pads = [r for r in PARAMS["text"] if r[0].startswith("bg_pad_")]
                    self._rows(form, "text", pads, (("bg_pad_t", "bg_pad_b", N_("　上 | 下")), ("bg_pad_l", "bg_pad_r", N_("　左 | 右"))))
                for r in PARAMS["text"]:
                    if r[0] in DECOR_ROWS[part] and not r[0].startswith("bg_pad_"):
                        form.addRow(tr(r[1], "inspector"), self._param_row("text", *r))
                if part == "shadow" and self.shadow_shown == "both":
                    form.addRow("", QLabel(tr("整個片段（含背景）")))
                    self._build_shadow(form)
            form.cat = "params"
            for r in PARAMS["text"]:
                if r[0] == "italic_deg":
                    self._text_switch(form, "bold", *{k: (label, tip) for k, label, tip in TEXT_SWITCHES}["bold"])
                if r[0] not in BOX_KEYS and r[0] not in DECOR_KEYS and r[0] not in GRAD_KEYS and r[0] not in ("stroke", "stroke_feather") and not r[0].startswith(("path_", "stroke_dash_")) \
                        and not ANIM_RE.match(r[0]) and r[0] not in ADV_KEYS:
                    form.addRow(tr(r[1], "inspector"), self._param_row("text", *r))
                if r[0] == "italic_deg":
                    each = QCheckBox(tr("啟用"))
                    each.setToolTip(tr("開：每一行各自斜，行與行照原本對齊；關：整段文字當一塊一起斜"))
                    each.clicked.connect(lambda on: self._emit_now(self.paramEdited, "text", "italic_each", bool(on)))
                    self.widgets["italic_each"] = each
                    form.addRow(tr("逐行斜"), self._with_key(each, "text", "italic_each"))
            form.cat = "textadv"
            self.anim_text = c["text"]
            self._build_text_advanced(form)
            self._build_animators(form)
            form.cat = "params"
        if c.get("transform") is not None:
            if c["type"] == "filter":                     # a filter has no place of its own: only how strongly it works
                form.addRow(section(tr("效果")))
                rows = [("opacity", N_("強度 %")) + r[2:] for r in PARAMS["transform"] if r[0] == "opacity"]
                self._rows(form, "transform", rows, ())
            else:
                if c.get("asset"):
                    self._build_asset(form, c["asset"]["family"])
                if c.get("viz"):
                    self._build_viz(form, c["viz"])
                if c.get("obs"):
                    self._build_obs(form)
                if components.of_clip(c) is not None:
                    self._build_params(form, components.of_clip(c), c)
                form.cat = "transform"
                scene = bool(self.scene_check and self.scene_check(c))
                form.addRow(section(tr("位置與變形")))
                relative = self.shape is not None and self.shape[-1]        # (every one placed by an 自動排版)
                self._rows(form, "transform", [(r[0], N_("旋轉 Z °")) + r[2:] if scene and r[0] == "rotation" else r for r in PARAMS["transform"]
                                               if r[0] not in project.CORNERS and not r[0].startswith("path_") and not r[0].startswith("shadow_")
                                               and r[0] not in (("x", "y") if relative else ("lay_x", "lay_y")) and r[0] != "opacity" and (scene or r[0] not in ("z", "rot_x", "rot_y"))],
                           (("x", "y", N_("位置")), ("lay_x", "lay_y", N_("相對位置")), ("scale", "scale_y", N_("縮放")), ("anchor_x", "anchor_y", N_("錨點")),
                            ("pivot_x", "pivot_y", N_("中心點"))))
                self._build_anchor_grid(form)
                if c["type"] == "group":
                    self._build_pivot_middle(form)
                self._build_flip(form)
                if parenting.can_bind(c):
                    form.addRow(section(tr("父子關係")))
                    self._build_parent(form, c)
                form.cat = "look"
                form.addRow(section(tr("混合")))
                self._rows(form, "transform", [r for r in PARAMS["transform"] if r[0] == "opacity"], ())
                blend = ComboBox()
                blend.setPlaceholderText("--")
                for name, k in ((PASS_THROUGH,) if c["type"] == "group" else ()) + BLEND_NAMES:
                    blend.addItem(tr(name, "inspector"), k)
                groups = menugroups.of([n for n, _k in ((PASS_THROUGH,) if c["type"] == "group" else ()) + BLEND_NAMES])     # (side by side: bigcombo)
                blend.setProperty("kcGroups", groups and [(tr(title), [tr(n, "inspector") for n in group]) for title, group in groups])
                blend.setToolTip(tr("這個片段和下面的畫面怎麼混合") + (tr("。穿透：群組裡的片段直接和群組下面的畫面混合"
                                                              "（像 Photoshop 的群組；群組有特效時當作正常）")
                                                              if c["type"] == "group" else ""))
                blend.activated.connect(lambda i: self._emit_now(self.paramEdited, "clip", "blend", blend.itemData(i)))
                blend.kcPreview = lambda i: self.clip_ids and self.liveEdited.emit(list(self.clip_ids), "clip", "blend", blend.itemData(i))
                blend.kcPreviewCancel = self.liveCancelled.emit     # (the mouse on a mode shows it; Esc puts it back)
                self.widgets["blend"] = blend
                form.addRow(tr("混合模式"), self._with_key(blend, "clip", "blend"))
                if scene and mesh3d.can(c):
                    self._build_solid(form, c)
                if scene and c["type"] in edit.VISUAL and not c.get("camera") and not c.get("light"):
                    self._build_shade(form)
                form.cat = "transform"
                form.addRow(section(tr("沿路徑")))
                self._build_path_follow(form, c)
                form.cat = "look"
                if c["type"] in ("image", "video", "compound") and not c.get("asset"):
                    form.addRow(section(tr("圓角")))
                    self._build_corners(form)
                if not c.get("text"):                     # (a text's is with its words': above)
                    form.addRow(section(tr("陰影")))
                    self._build_shadow(form)
        form.cat = "params"
        if c["type"] in ("group", "compound") and not components.is_component(c.get("compound")):
            self._build_camera(form)
        elif camera.is_clip(c):
            self._build_camera(form, obj=c)
        elif lights.is_clip(c):
            self._build_light(form, c)
        comp = c.get("compound") or {}
        if c["type"] in ("group", "compound") and comp and not (comp.get("static") or comp.get("fit")
                                                                 or components.is_component(comp)):
            canvas = ComboBox()
            canvas.addItem(tr("跟外層同一個（群組）"), False)
            canvas.addItem(tr("自己的大小"), True)
            canvas.setCurrentIndex(0 if c["type"] == "group" else 1)
            canvas.setToolTip(tr("跟外層同一個：片段直接放在外面的畫布上，時間線上可以展開（Ctrl+G 建立的）\n"
                              "自己的大小：有自己的畫布，雙擊進去編輯（Alt+G 建立的）。用到同一個複合片段的片段會一起改"))
            canvas.activated.connect(lambda i: self._emit_now(self.canvasChosen, bool(canvas.itemData(i))))
            self.widgets["canvas"] = canvas
            form.addRow(tr("畫布"), canvas)
        if c["type"] == "group":
            self._build_group(form, c)
        if self.layout_control is not None:
            self.layout_control.build(form, section)
        if self.through_row or project.is_static(c):
            form.addRow(section(tr("複合片段")))
        if self.through_row:
            self._build_through(form)
        if project.is_static(c):
            live = QCheckBox(tr("讀取時間（動畫）"))
            live.setToolTip(tr("靜態片段平常只畫第一幀，像圖片一樣：裡面的 LFO 和讀取時間的效果（雜訊、閃爍……）不會動。\n"
                            "開啟後這個片段每一格都照自己的時間重畫（會比較吃效能），LFO 和那些效果就會動起來。"))
            live.clicked.connect(lambda v: self._emit_now(self.paramEdited, "clip", "static_live", bool(v)))
            self.widgets["static_live"] = live
            form.addRow("", live)
        form.cat = "time"
        if c.get("timed", c["type"] in edit.TIMED and not project.is_static(c)):
            self._build_time(form, c["type"] == "video")
        form.cat = "sound"
        if "volume" in c:
            if self.streams:
                box = ComboBox()
                box.setPlaceholderText("--")
                for n, label in enumerate(self.streams):
                    box.addItem(label, n)
                box.setToolTip(tr("這個檔案有好幾條音軌（例如遊戲、麥克風、音樂各一條）：選要播哪一條"))
                box.activated.connect(lambda i: self._emit_now(self.audioStreamChosen, box.itemData(i)))
                self.widgets["audio_stream"] = box
                form.addRow(tr("音軌"), box)
            form.addRow(tr(PARAMS["clip"][0][1], "inspector"), self._param_row("clip", *PARAMS["clip"][0]))
            row = QWidget()
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            on = QCheckBox(tr("啟用"))
            on.setToolTip(tr("把這個片段用到的那一段聲音調到目標（只看片段裡有的部分）：峰值是最大聲的地方，\n"
                          "響度是整段聽起來多大聲（LUFS，真峰值不超過 −1 dBTP）；音量照常調整，會乘在標準化之後"))
            how = ComboBox()
            for key, name in normalize.MODES:
                how.addItem(tr(name), key)
            level = SpinBox()
            level.set_limits(-60.0, 0.0)
            level.setDecimals(1)
            level.setSingleStep(0.5)
            level.setKeyboardTracking(False)
            presets = QToolButton()
            presets.setText("▾")
            presets.setToolTip(tr("響度的常用目標"))
            presets.setPopupMode(QToolButton.InstantPopup)
            menu = QMenu(presets)
            for name, lufs in normalize.PRESETS:
                menu.addAction(tr("{name}（{lufs:g} LUFS）").format(name=tr(name), lufs=lufs),
                               lambda lufs=lufs: self._emit_now(self.normalizeChosen, (lufs, "lufs")))
            presets.setMenu(menu)
            on.clicked.connect(lambda v: self._emit_now(self.normalizeChosen, (level.value(), how.currentData()) if v else None))
            level.edited.connect(lambda v: self._emit_now(self.normalizeChosen, (float(v), None)))
            how.activated.connect(lambda i: self._emit_now(self.normalizeChosen, (
                normalize.TARGET_LUFS if how.itemData(i) == "lufs" else normalize.TARGET_DB, how.itemData(i))))
            self.widgets["normalize_on"], self.widgets["normalize_db"] = on, level
            self.widgets["normalize_mode"], self.widgets["normalize_presets"] = how, presets
            lay.addWidget(on)
            lay.addWidget(how)
            lay.addWidget(level, 1)
            lay.addWidget(presets)
            form.addRow(tr("標準化"), row)
            chan = ComboBox()
            for key, label in soundfx.CHANNEL_MODES:
                chan.addItem(tr(label, "channel"), key)
            chan.activated.connect(lambda i: self._emit_now(self.channelsChosen, chan.itemData(i)))
            self.widgets["channels"] = chan
            form.addRow(tr("聲道"), chan)
            from .clip_eq import ClipEq
            eq = ClipEq()
            eq.changed.connect(lambda v: self._emit_now(self.eqChosen, {"values": v}))
            eq.toggled.connect(lambda on: self._emit_now(self.eqChosen, {"enabled": on}))
            eq.reset.connect(lambda: self._emit_now(self.eqChosen, {"reset": True}))
            self.widgets["clip_eq"] = eq
            form.addRow(tr("等化器 (EQ)"), eq)
        form.cat = "foot"
        self._key_section(form)
        self._finish_form(form, c)

    use_categories = True                           # False: every section on one page (the old long form)
    cat_memory = {}                                 # clip kind -> the category last chosen for it
    anim_text = None                                # (the text whose animators the form is built for)
    folded_sections = set()                         # the headings folded (kept when the panel is built again)

    @staticmethod
    def cat_key(c):
        """Clips of one kind share the chosen category."""
        return ":".join(str(x) for x in (c["type"], (c.get("asset") or {}).get("family"), (c.get("viz") or {}).get("kind"),
                                         "obs" if c.get("obs") else None, "camera" if c.get("camera") else None, "light" if c.get("light") else None) if x)

    def _finish_form(self, form, c):
        """Put the pages and the tab row in the body: 類型… on top, the tabs, the page of the chosen category, 曲線 at the end."""
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.cats = [k for k, _n in CATEGORIES if k in form.pages]
        self.cat_key_now = self.cat_key(c)
        want = self.cat_memory.get(self.cat_key_now)
        self.cat = want if want in self.cats else (self.cats[0] if self.cats else None)
        lay.addWidget(form.pages["head"][0])
        row = SegTabs([(k, tr(name)) for k, name in CATEGORIES if k in self.cats], self.cat)
        row.changed.connect(self.set_category)
        self.cat_tabs = row.buttons
        self.cat_row = row
        lay.addWidget(row)
        row.setVisible(len(self.cats) > 1)                # (after it has a parent: a lone widget shown is a window of its own)
        for k in self.cats:
            lay.addWidget(form.pages[k][0])
            form.pages[k][0].setVisible(k == self.cat or len(self.cats) <= 1)
        lay.addWidget(form.pages["foot"][0])

    def set_category(self, cat, remember=True):
        """Show the page of a category (the tab row's choice)."""
        if self.cat_form is None or cat not in self.cats:
            return
        self.cat = cat
        for k in self.cats:
            self.cat_form.pages[k][0].setVisible(k == cat)
        self.cat_row.set_current(cat)
        if remember:
            self.cat_memory[self.cat_key_now] = cat

    def reveal(self, key):
        """Switch to the page that has the widget self.widgets[key] (for code that jumps to a property); False if none."""
        w = self.widgets.get(key)
        cat = self.cat_form.category_of(w) if self.cat_form is not None and w is not None else None
        if cat in self.cats:
            self.set_category(cat)
            return True
        return False

    ALIGN_TIPS = (("left", "靠左對齊"), ("hcenter", "水平置中"), ("right", "靠右對齊"),
                  ("top", "靠上對齊"), ("vcenter", "垂直置中"), ("bottom", "靠下對齊"))

    def _build_align(self, form):
        """Align buttons; with several clips also 平均間距 and the gap."""
        many = len(self.clip_ids) > 1
        form.addRow(section(tr("對齊")))
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)
        for k, tip in self.ALIGN_TIPS:
            b = QPushButton()
            b.setObjectName("tool")
            b.setIcon(icons.icon("align_" + k, 18))
            b.setToolTip(tr(tip, "inspector") + (tr("（對齊選取範圍）") if many else tr("（對齊畫布；群組裡的片段對齊群組）")))
            b.clicked.connect(lambda _=False, k=k: self.alignRequested.emit(k))
            lay.addWidget(b)
            if k == "right":
                lay.addSpacing(8)
        lay.addStretch(1)
        form.addRow(row)
        if not many:
            return
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        even = QPushButton(tr(" 平均間距"))
        even.setIcon(icons.icon("spacing", 16))
        even.setToolTip(tr("讓相鄰片段之間的間距一樣（取目前間距的平均）"))
        even.clicked.connect(lambda: self.spacingRequested.emit(None))
        lay.addWidget(even)
        gap = SpinBox()
        gap.set_limits(-500, 500)
        gap.setDecimals(0)
        gap.setSuffix(" px")
        gap.setToolTip(tr("相鄰片段之間的間距（畫布像素）；不一樣時顯示 --，輸入一個數字就全部改成它，可以是負數（重疊）"))
        gap.edited.connect(lambda v: self.spacingRequested.emit(float(v)))
        self.widgets["gap"] = gap
        lay.addWidget(gap, 1)
        form.addRow(tr("間距"), row)

    def _build_group(self, form, c):
        """群組: its bottom track's clips as a mask for the rest, or the centre the rest count from."""
        form.addRow(section(tr("群組")))
        anchor = QCheckBox(tr("中心點跟隨最下層物件"))
        anchor.setToolTip(tr("上面的物件的位置從最下層物件的中心算起（0, 0 就是它的中心）：移動最下層物件，上面的物件跟著走"))
        anchor.clicked.connect(lambda v: self._emit_now(self.groupAnchorChosen, bool(v)))
        self.widgets["group_anchor"] = anchor
        form.addRow("", anchor)
        on = QCheckBox(tr("最下面的物件當遮罩"))
        on.setToolTip(tr("群組最下面那條軌道的片段裁切它上面的所有片段（照它們的不透明度）"))
        on.clicked.connect(lambda v: self._emit_now(self.groupMatteChosen, {"on": bool(v)}))
        self.widgets["group_matte"] = on
        form.addRow("", self._with_key(on, "matte_keys", "on"))
        self._group_rows = []
        # (these show once the mask is on)
        for key, field, text, tip in (
                ("group_show", "show", N_("顯示遮罩物件"), N_("遮罩物件本身也畫出來（關掉時只用它的形狀）")),
                ("group_body", "body", N_("顯示主體"), N_("畫出被遮罩裁切的片段（關掉時只看得到遮罩物件，方便調整遮罩）")),
                ("group_invert", "invert", N_("反轉遮罩"), N_("反過來：留下遮罩物件以外的部分，遮罩物件的形狀變成挖空"))):
            box = QCheckBox(tr(text, "inspector"))
            box.setToolTip(tr(tip, "inspector"))
            box.clicked.connect(lambda v, f=field: self._emit_now(self.groupMatteChosen, {f: bool(v)}))
            self.widgets[key] = box
            self._group_rows.append(self._with_key(box, "matte_keys", field))
            form.addRow("", self._group_rows[-1])
        self._group_form = form

    def _build_through(self, form):
        """效果穿透 (compound clips with clips inside that work on what is under them), under the 複合片段 section."""
        on = QCheckBox(tr("背景效果套用到片段下面"))
        on.setToolTip(tr("片段裡「套用至背景」的物件和效果片段，也作用在這個複合片段下面的畫面"
                      "（在片段的範圍內）；關掉時只作用在片段裡面的東西"))
        on.clicked.connect(lambda v: self._emit_now(self.throughChosen, bool(v)))
        self.widgets["fx_through"] = on
        form.addRow("", self._with_key(on, "clip", "fx_through"))

    def _build_time(self, form, video=False):
        """速度 and 凍結幀 (videos, sounds, compound clips); 補格 for videos."""
        sp = SpinBox()
        sp.set_limits(0.1, 10.0, edit.SPEED_MIN, edit.SPEED_MAX)
        sp.setDecimals(2)
        sp.setSingleStep(0.05)
        sp.setSuffix(" ×")
        sp.setToolTip(tr("播放速度：2 × 快一倍（片段變短），0.5 × 慢一倍（片段變長）；聲音的音高跟著變"))
        sp.edited.connect(lambda v: self._emit_now(self.speedChosen, float(v)))
        self.widgets["speed"] = sp
        length = SpinBox()
        length.set_limits(0.01, 36000.0, 0.001, None)
        length.setDecimals(2)
        length.setSingleStep(0.1)
        length.setSuffix(tr(" 秒"))
        length.setToolTip(tr("目標長度：要片段變成多長，速度自動算出來（播放的還是同一段素材）"))
        length.edited.connect(lambda v: self._emit_now(self.lengthChosen, float(v) * US))
        self.widgets["target_length"] = length
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel(tr("倍率")))
        lay.addWidget(sp, 1)
        lay.addWidget(QLabel(tr("目標長度")))
        lay.addWidget(length, 1)
        form.addRow(tr("速度", "inspector"), row)
        pitch = QCheckBox(tr("保持音高"))
        pitch.setToolTip(tr("變速時聲音保持原本的音高（不像錄音帶那樣變高變低）；預覽和匯出都是。\n"
                         "曲線變速也可以；倒著播和停住的地方，音高還是跟著速度"))
        pitch.clicked.connect(lambda v: self._emit_now(self.keepPitchChosen, bool(v)))
        self.widgets["keep_pitch"] = pitch
        curve = QCheckBox(tr("曲線變速"))
        curve.setToolTip(tr("速度沿著片段變化（像剪映的曲線變速）：在下面的曲線上拉點，這裡快、那裡慢；\n"
                         "播放的還是同一段素材，片段的長度跟著變；聲音的音高跟著速度，勾「保持音高」就不變"))
        curve.clicked.connect(lambda v: self._emit_now(self.speedCurveChosen, None if v else False))
        self.widgets["speed_curve_on"] = curve
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(pitch)
        lay.addWidget(curve)
        lay.addStretch(1)
        form.addRow("", row)
        if self.curve_rows:                               # (one clip, or alike ones, with a curve on)
            ed = SpeedCurveEditor()
            ed.curveChosen.connect(lambda pts: self._emit_now(self.speedCurveChosen, pts))
            self.widgets["speed_curve"] = ed
            form.addRow(ed)
        if video:
            interp = ComboBox()
            for name, value in FRAME_INTERP_NAMES:
                interp.addItem(tr(name, "inspector"), value)
            interp.setToolTip(tr("慢放（或素材幀數比專案低）時，兩格之間要顯示什麼：\n"
                                 "最近幀：停在最近的一格（一格一格跳）；混合：前後兩格交疊淡入淡出；\n"
                                 "光流：算出畫面的移動，把前後兩格推到中間的位置（最順，也最花時間）"))
            interp.activated.connect(lambda i: self._emit_now(self.frameInterpChosen, interp.itemData(i)))
            self.widgets["frame_interp"] = interp
            form.addRow(tr("補格", "inspector"), interp)
            if self.fields_control is not None:
                self.fields_control.build(form)
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        on = QCheckBox(tr("凍結幀"))
        on.setToolTip(tr("整個片段都停在同一格（不播放、沒有聲音），像一張圖片"))
        on.clicked.connect(lambda v: self._emit_now(self.freezeChosen, bool(v), None))
        self.widgets["freeze"] = on
        lay.addWidget(on)
        lay.addWidget(QLabel(tr("第")))
        at = SpinBox()
        at.set_limits(0, 600, 0, None)
        at.setDecimals(0)
        at.setSuffix(tr(" 格"))
        at.setToolTip(tr("停在片段的第幾格（從片段開頭算，照時間線精度）；拖曳或輸入來微調"))
        at.edited.connect(lambda v: self._emit_now(self.freezeChosen, True, v / max(self.fps, 1e-9) * US))
        self.widgets["freeze_at"] = at
        lay.addWidget(at, 1)
        here = QPushButton(tr("播放頭"))
        here.setToolTip(tr("凍結在播放頭所在的那一格"))
        here.clicked.connect(lambda: self._emit_now(self.freezeChosen, True, max(0.0, self.playhead_t)))
        self.widgets["freeze_here"] = here
        lay.addWidget(here)
        form.addRow("", row)

    def _show_time(self, clips, ts):
        w = self.widgets
        speeds = {round(project.speed(k), 4) for k in clips}
        self._set("speed", speeds.pop() if len(speeds) == 1 else None)
        lens = {round(k["duration_us"] / US, 3) for k in clips}
        self._set("target_length", lens.pop() if len(lens) == 1 else None)
        curved = {bool(k.get("speed_curve")) for k in clips}
        w["speed_curve_on"].blockSignals(True)
        w["speed_curve_on"].setTristate(len(curved) > 1)
        w["speed_curve_on"].setCheckState(Qt.PartiallyChecked if len(curved) > 1 else
                                          Qt.Checked if curved == {True} else Qt.Unchecked)
        w["speed_curve_on"].blockSignals(False)
        w["speed"].setEnabled(curved != {True})                 # (a curve has no one speed)
        if "speed_curve" in w:
            w["speed_curve"].show_clip(clips[0], ts[0])
        if "frame_interp" in w:
            modes = {project.frame_interp(k) for k in clips}
            box = w["frame_interp"]
            box.setCurrentIndex(box.findData(modes.pop()) if len(modes) == 1 else -1)
        pitches = {bool(k.get("keep_pitch")) for k in clips}
        w["keep_pitch"].blockSignals(True)
        w["keep_pitch"].setTristate(len(pitches) > 1)
        w["keep_pitch"].setCheckState(Qt.PartiallyChecked if len(pitches) > 1 else
                                      Qt.Checked if pitches.pop() else Qt.Unchecked)
        w["keep_pitch"].blockSignals(False)
        frozen = [project.frozen(k) for k in clips]
        on = {f is not None for f in frozen}
        w["freeze"].blockSignals(True)
        w["freeze"].setTristate(len(on) > 1)
        w["freeze"].setCheckState(Qt.PartiallyChecked if len(on) > 1 else Qt.Checked if on.pop() else Qt.Unchecked)
        w["freeze"].blockSignals(False)
        frames = {round((f - k.get("source_start_us", 0)) / project.speed(k) / US * self.fps)
                  for k, f in zip(clips, frozen) if f is not None}
        self._set("freeze_at", frames.pop() if len(frames) == 1 else None)
        self.playhead_t = ts[0] if ts else 0

    def show_spacing(self, gaps):
        """The gaps between the selected clips (None: fewer than two show)."""
        s = self.widgets.get("gap")
        if s is None or s.hasFocus():
            return
        s.setEnabled(bool(gaps))
        if gaps and max(gaps) - min(gaps) < 0.5:
            s.show_value(round(sum(gaps) / len(gaps)))
        else:
            s.show_mixed()

    BROWSE = "__browse__"
    RESCAN = "__rescan__"

    def set_fonts(self, fonts):
        """The installed fonts arrived (or changed)."""
        self.fonts = list(fonts)
        self._fill_fonts()
        self._rebuild()                   # rebuild shows the current clip's font in the list

    def _fill_fonts(self):
        box = self.widgets.get("font")
        if box is None:
            return
        box.blockSignals(True)
        box.clear()
        for f in self.fonts:
            box.addItem(f["name"], f["path"])
        box.addItem(tr("瀏覽字型檔…"), self.BROWSE)
        box.addItem(tr("重新掃描字體"), self.RESCAN)
        box.setCurrentIndex(-1)
        box.blockSignals(False)

    def _media_preview(self, pick, kind):
        """An image / video / compound mask's list shows the one the mouse rests on (or the keys step to); Esc puts it back. It opens the
        searchable list however few there are (bigcombo: kcBigAlways)."""
        pick.kcPreview = lambda i: pick.itemData(i) and self.clip_ids and self.maskMediaPreviewed.emit(list(self.clip_ids), kind, pick.itemData(i))
        pick.kcPreviewCancel = self.liveCancelled.emit
        pick.setProperty("kcBigAlways", True)

    def _font_preview(self, i):
        path = self.widgets["font"].itemData(i)
        if path and path not in (self.RESCAN, self.BROWSE) and self.clip_ids:
            self.liveEdited.emit(list(self.clip_ids), "text", "font_path", path)

    def _font_chosen(self, i):
        box = self.widgets["font"]
        path = box.itemData(i)
        if path == self.RESCAN:
            self._show_font(self._last_font)
            self.fontRescanRequested.emit()
            return
        if path == self.BROWSE:
            path, _ = QFileDialog.getOpenFileName(self, tr("選擇字型檔"), "", tr("字型 (*.ttf *.otf *.ttc *.otc)"))
            if not path:
                self._show_font(self._last_font)
                return
            path = path.replace("\\", "/")
        self._emit_now(self.paramEdited, "text", "font_path", path)      # keyframed fonts get a key here

    def set_images(self, items):
        """The pictures an image mask can cut with here: [(path, name)] (the media library's)."""
        if list(items) != self.images:
            self.images = list(items)
            self._rebuild()

    def set_videos(self, items):
        """The videos a video mask can play: [(path, name)] (the media library's)."""
        if list(items) != self.videos:
            self.videos = list(items)
            self._rebuild()

    def set_tracks(self, items):
        """The tracks of the open level a 軌道 mask can show: [(id, name)]."""
        if list(items) != self.tracks:
            self.tracks = list(items)
            self._rebuild()

    def set_sound_tracks(self, items):
        """The tracks an Audio Visualizer can listen to here: [(id, name)]."""
        if list(items) != self.sound_tracks:
            self.sound_tracks = list(items)
            self._rebuild()

    def set_compounds(self, items):
        """The compounds a compound mask can cut with here: [(id, name)]."""
        if list(items) != self.compounds:
            self.compounds = list(items)
            self._rebuild()               # (the list is built with the form)

    def _show_font(self, path):
        """Show the font of the clip(s): `path`, "--" when they differ."""
        box = self.widgets.get("font")
        if box is None:
            return
        self._last_font = path
        box.blockSignals(True)
        i = box.findData(path) if path != "--" else -1
        if i < 0 and path not in (None, "--"):          # a font that is not in the list: show its file name
            box.insertItem(0, os.path.splitext(os.path.basename(path))[0], path)
            i = 0
        box.setCurrentIndex(i)
        box.blockSignals(False)

    def _build_mask(self, form, c):
        if c["type"] not in edit.MASKABLE:
            note = QLabel(tr("聲音片段不能加遮罩"))
            note.setStyleSheet("color: #9a9aa0;")
            form.addRow(note)
            return
        on = QCheckBox(tr("啟用遮罩"))
        on.setToolTip(tr("關掉時保留遮罩的設定，只是不裁切"))
        on.toggled.connect(lambda v: self._emit_now(self.maskEnabledChosen, v))
        self.widgets["mask_on"] = on
        form.addRow(self._with_key(on, "mask", "enabled") if c.get("mask") else on)
        row = QHBoxLayout()
        kind = ComboBox()
        kind.setPlaceholderText(tr("選擇形狀…"))
        for name, k in MASK_NAMES:
            if k is not None:
                kind.addItem(tr(name, "mask"), k)
        kind.activated.connect(lambda i: self._mask_kind_chosen(kind.itemData(i)))
        self.widgets["mask_kind"] = kind
        row.addWidget(kind, 1)
        picture = kind_tag(c.get("mask")) in edit.PICTURE_MASKS
        compound = kind_tag(c.get("mask")) == "compound"
        video = kind_tag(c.get("mask")) == "video"
        if c.get("mask") and not picture:                 # (a picture mask cannot change by keyframes)
            row.addWidget(self._key_button("mask", "kind"))
        if c.get("mask"):
            drop = QPushButton(tr("移除"))
            drop.setToolTip(tr("刪除遮罩和它的設定"))
            drop.clicked.connect(lambda: self._emit_now(self.maskKindChosen, None))
            row.addWidget(drop)
        form.addRow(tr("形狀"), row)
        ed = QPushButton(tr("編輯遮罩"))
        ed.setCheckable(True)
        ed.setChecked(self.mask_edit)
        ed.setToolTip(tr("開著的時候，在預覽上拖曳是移動、縮放、旋轉遮罩（片段本身不動），按 P 畫路徑遮罩；Shift+M 也能開關。"
                      "換選別的片段時會自動關掉"))
        ed.toggled.connect(self.set_mask_edit)
        self.widgets["mask_edit"] = ed
        form.addRow("", ed)
        if c["type"] in ("image", "video") and c.get("media") and not c.get("asset") and not c.get("viz") and not c.get("obs"):
            cut = QPushButton(tr("AI 去背…"))
            cut.setToolTip(tr("用 AI 把這一格（或整段影片）的主體摳出來，變成路徑遮罩（路徑為主，髮絲另存一張很小的灰階圖）；之後可以點選、標記、筆刷微調，也可以用鋼筆改點"))
            cut.clicked.connect(self.maskCutRequested.emit)
            form.addRow("", cut)
        if not c.get("mask"):
            return
        if kind_tag(c.get("mask")) == "path":
            edit_path = QPushButton(tr("編輯路徑"))
            edit_path.setToolTip(tr("用鋼筆編輯遮罩的點（滑鼠在預覽上按 P 或 Enter 也可以）；在預覽上按 P 也能直接畫一個新的"))
            edit_path.clicked.connect(self.maskPathEdit.emit)
            form.addRow(tr("路徑"), self._with_key(edit_path, "mask", "paths"))
            if c["mask"].get("hair"):
                hair = QCheckBox(tr("髮絲"))
                hair.setToolTip(tr("AI 去背留下的、路徑旁邊半透明的細毛（一張很小的灰階圖）；關掉就只有路徑"))
                hair.toggled.connect(lambda v: self._emit_now(self.maskHairChosen, v))
                self.widgets["mask_hair"] = hair
                form.addRow("", self._with_key(hair, "mask", "hair_on"))
        if compound:
            pick = ComboBox()
            pick.setPlaceholderText(tr("選擇複合片段…"))
            for kid, name in self.compounds:
                pick.addItem(name, kid)
            pick.activated.connect(lambda i: self._emit_now(self.maskCompoundChosen, pick.itemData(i)))
            self._media_preview(pick, "compound")
            pick.setToolTip(tr("用這個複合片段的畫面裁切；一般的複合片段跟著片段的時間播放，靜態片段用它那一格"))
            self.widgets["mask_compound"] = pick
            form.addRow(tr("複合片段"), self._with_pick(pick, ("compound",),
                                                  lambda kid: self._emit_now(self.maskCompoundChosen, kid)))
            comp = next((n for k, n in self.compounds if k == c["mask"].get("compound_id")), "")
            if c["mask"].get("compound_id") and not comp.startswith("◧"):     # (a static one has no time)
                region = QCheckBox(tr("編輯區域"))
                region.setToolTip(tr("在時間線上，這個片段上面會出現複合片段的幽靈：左右拖曳它，決定用複合片段的哪一段時間來裁切"))
                region.setChecked(self.matte_region)
                region.toggled.connect(self._matte_region_toggled)
                self.widgets["matte_region"] = region
                form.addRow("", region)
        elif video:
            pick = ComboBox()
            pick.setPlaceholderText(tr("選擇影片…"))
            for path, name in self.videos:
                pick.addItem(name, path)
            pick.addItem(tr("瀏覽影片檔…"), "")
            pick.activated.connect(lambda i: self._emit_now(self.maskVideoChosen, pick.itemData(i)))
            self._media_preview(pick, "video")
            pick.setToolTip(tr("用這個影片的畫面裁切，跟著片段播放（專案素材裡的影片，或瀏覽一個影片檔）"))
            self.widgets["mask_video"] = pick
            form.addRow(tr("影片"), self._with_pick(pick, ("video",), lambda path: self._emit_now(self.maskVideoChosen, path)))
            if c["mask"].get("video"):
                region = QCheckBox(tr("編輯區域"))
                region.setToolTip(tr("在時間線上，這個片段上面會出現影片的幽靈：左右拖曳它，決定用影片的哪一段來裁切"))
                region.setChecked(self.matte_region)
                region.toggled.connect(self._matte_region_toggled)
                self.widgets["matte_region"] = region
                form.addRow("", region)
        elif kind_tag(c.get("mask")) == "track":
            pick = ComboBox()
            pick.setPlaceholderText(tr("選擇軌道…"))
            for tid, name in self.tracks:
                pick.addItem(name, tid)
            pick.activated.connect(lambda i: self._emit_now(self.maskTrackChosen, pick.itemData(i)))
            pick.setToolTip(tr("用這條軌道在同一時刻的畫面裁切（同一層的軌道）"))
            self.widgets["mask_track"] = pick
            form.addRow(tr("軌道"), pick)
        elif picture:
            pick = ComboBox()
            pick.setPlaceholderText(tr("選擇圖片…"))
            for path, name in self.images:
                pick.addItem(name, path)
            pick.addItem(tr("瀏覽圖片檔…"), "")
            pick.activated.connect(lambda i: self._emit_now(self.maskImageChosen, pick.itemData(i)))
            self._media_preview(pick, "image")
            pick.setToolTip(tr("用這張圖片裁切（專案素材裡的圖片，或瀏覽一個圖片檔；也可以把素材或圖片檔拖進來）"))
            PictureDrop(pick, lambda md: self.picture_of(md), lambda path: self._emit_now(self.maskImageChosen, path))
            self.widgets["mask_image"] = pick
            form.addRow(tr("圖片"), self._with_pick(pick, ("image",), lambda path: self._emit_now(self.maskImageChosen, path)))
        if picture:
            what = tr("複合片段", "what") if compound else tr("影片", "what") if video else \
                tr("軌道", "what") if kind_tag(c.get("mask")) == "track" else tr("圖片", "what")
            matte = ComboBox()
            for name, k in MATTE_NAMES:
                matte.addItem(tr(name, "inspector"), k)
            matte.setToolTip(tr("Alpha：{what}不透明的地方留下；明度：越亮的地方越留下").format(what=what))
            matte.activated.connect(lambda i: self._emit_now(self.maskMatteChosen, matte.itemData(i)))
            self.widgets["mask_matte"] = matte
            form.addRow(tr("類型"), self._with_key(matte, "mask", "matte"))
            show = QCheckBox(tr("預覽{what}").format(what=what))
            show.setToolTip(tr("在預覽上把{what}疊在片段上顯示，方便對位置（關掉時不顯示）").format(what=what))
            show.setChecked(self.matte_preview)
            show.toggled.connect(self._matte_preview_toggled)
            self.widgets["matte_preview"] = show
            op = SpinBox()
            op.setRange(0, 100)
            op.setDecimals(0)
            op.setSuffix(" %")
            op.setToolTip(tr("預覽的不透明度：{what}疊在上面顯示得多清楚").format(what=what))
            op.show_value(round(self.matte_opacity * 100))
            op.setEnabled(self.matte_preview)
            op.edited.connect(self._matte_opacity_changed)
            show.toggled.connect(op.setEnabled)
            self.widgets["matte_opacity"] = op
            row = QWidget()
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(show)
            lay.addStretch()
            lay.addWidget(QLabel(tr("不透明度")))
            lay.addWidget(op)
            form.addRow("", row)
        ghost = QCheckBox(tr("顯示被遮住的部分"))
        ghost.setToolTip(tr("編輯遮罩時，在預覽上把片段被遮掉的地方淡淡地顯示出來，看得到遮了什麼（只在預覽，不會匯出）"))
        ghost.setChecked(self.mask_ghost)
        ghost.toggled.connect(self._mask_ghost_toggled)
        self.widgets["mask_ghost"] = ghost
        gop = SpinBox()
        gop.setRange(0, 100)
        gop.setDecimals(0)
        gop.setSuffix(" %")
        gop.setToolTip(tr("被遮住的部分顯示得多清楚"))
        gop.show_value(round(self.ghost_opacity * 100))
        gop.setEnabled(self.mask_ghost)
        gop.edited.connect(self._ghost_opacity_changed)
        ghost.toggled.connect(gop.setEnabled)
        self.widgets["ghost_opacity"] = gop
        grow = QWidget()
        glay = QHBoxLayout(grow)
        glay.setContentsMargins(0, 0, 0, 0)
        glay.addWidget(ghost)
        glay.addStretch()
        glay.addWidget(QLabel(tr("不透明度")))
        glay.addWidget(gop)
        form.addRow("", grow)
        inv = QCheckBox(tr("反轉"))
        inv.setTristate(False)
        inv.toggled.connect(lambda v: self._emit_now(self.maskInvertChosen, v))
        self.widgets["mask_invert"] = inv
        form.addRow("", self._with_key(inv, "mask", "invert"))
        rows = [r for r in PARAMS["mask"] if not (kind_tag(c["mask"]) == "line" and r[0] in ("w", "h"))
                and not (picture and r[0] == "feather")]
        self._rows(form, "mask", rows, (("cx", "cy", N_("中心")), ("w", "h", N_("大小"))))
        self._key_section(form)

    def _matte_region_toggled(self, on):
        self.matte_region = on
        self.matteRegionChosen.emit(on)

    def _matte_preview_toggled(self, on):
        self.matte_preview = on
        self.mattePreviewChosen.emit(on)

    def _mask_ghost_toggled(self, on):
        self.mask_ghost = on
        self.ghostChosen.emit(on, self.ghost_opacity)

    def _ghost_opacity_changed(self, v):
        self.ghost_opacity = min(1.0, max(0.0, v / 100))
        self.ghostChosen.emit(self.mask_ghost, self.ghost_opacity)

    def _matte_opacity_changed(self, v):
        self.matte_opacity = min(1.0, max(0.0, v / 100))
        self.mattePreviewChosen.emit(self.matte_preview)

    def _key_section(self, form):
        form.addRow(section(tr("關鍵幀")))                  # (previous / next: in the curve editor)
        ease = ComboBox()
        ease.addItem("—", None)
        for name, k in EASING_NAMES:
            ease.addItem(tr(name, "inspector"), k)
        ease.addItem(tr("自訂"), "custom")
        ease.activated.connect(lambda i: ease.itemData(i) not in (None, "custom") and
                               self._emit_now(self.easingChosen, ease.itemData(i), list(self.groups)))
        ease.setToolTip(tr("從播放頭上的關鍵幀到下一個關鍵幀之間的速度曲線"))
        self.widgets["easing"] = ease
        form.addRow(tr("曲線"), ease)

    def _spin(self, key, lo, hi, step, dec, factor=1):
        s = SpinBox()
        hard = [None if v is None else v * factor for v in hard_limits(*key)]
        s.set_limits(lo, hi, *hard)
        s.setSingleStep(step)
        s.setDecimals(dec)
        s.setKeyboardTracking(False)
        s.edited.connect(lambda v: self._queue(key[0], key[1], v / (factor * self._sent_unit(key))))
        s.lineEdit().setContextMenuPolicy(Qt.CustomContextMenu)
        s.lineEdit().customContextMenuRequested.connect(lambda pos, s=s, key=key: self._spin_menu(s, key, pos))
        if self.part == "main" and key[0] in ("transform", "text", "mask", "clip", "asset", "camera", "light", "solid"):          # (drag a 參數 here)
            s.on_param_drop = lambda pid, key=key: self._bind_number(pid, key)
        self.widgets[key] = s
        return s

    def _number_prop(self, key):
        """The number prop of clip layers (components.py) that the (group, key) field is, or None."""
        g, k = key
        prop = f"{g}.{k}"
        if g in ("transform", "text", "mask", "clip", "camera", "light", "solid"):
            return prop if prop in components.NUMBERS else None
        if g == "asset":
            return prop if k in assets.FIELD_INFO and assets.FIELD_INFO[k][1] == "number" and k not in ("w", "h") else None
        if g == "params" or g.startswith(("tvar:", "place:")):
            return prop
        return None

    def _bind_number(self, pid, key):
        prop = self._number_prop(key)
        if prop and self.clip_ids and self.component_of() is not None:
            self.paramBindRequested.emit(pid, prop, list(self.clip_ids))

    def _spin_menu(self, spin, key, pos):
        """The field's usual menu, then (menu_extender) what binds it: 表達式, a global parameter, a component's."""
        menu = spin.lineEdit().createStandardContextMenu()
        prop = self._number_prop(key)
        if prop and self.clip_ids and self.menu_extender is not None:
            self.menu_extender(menu, list(self.clip_ids), prop)
        menu.exec(spin.lineEdit().mapToGlobal(pos))
        if shiboken6.isValid(menu):                      # (the item chosen may have made the panel again: the field and its menu are gone)
            menu.deleteLater()

    def _inst_menu(self, w, prop):
        """The right-click menu of a component parameter's field (text, colour, picture, check box): its usual one, then the
        binding entries - a parameter of the component this clip is in can set it (passed down)."""
        w.setContextMenuPolicy(Qt.CustomContextMenu)

        def show(pos):
            menu = w.createStandardContextMenu() if isinstance(w, QPlainTextEdit) else QMenu(self)       # (not the field's child: its style sheet - a colour button's background - would reach the menu)
            if self.clip_ids and self.menu_extender is not None:
                self.menu_extender(menu, list(self.clip_ids), prop)
            if not menu.isEmpty():
                menu.exec(w.mapToGlobal(pos))
            menu.deleteLater()
        w.customContextMenuRequested.connect(show)

    def _link_field(self, prop):
        """The field that shows prop (racklinks.py), or None."""
        if prop == "content":
            return self.widgets.get("content")
        if prop == "text_color":
            return self.widgets.get("color")
        if prop == "font":
            return self.widgets.get("font")
        if prop.startswith("tc:"):
            return self.widgets.get(prop[3:])
        if prop.startswith("ac:"):
            return self.widgets.get(("asset", prop[3:]))
        if components.is_inst_prop(prop):
            return self.widgets.get(("params", prop.split(":", 2)[2]))
        return None

    def _mark_links(self, clips):
        """Fields bound to a global parameter are outlined, and say which one (one clip selected)."""
        links = (clips[0].get("links") or {}) if len(clips) == 1 else {}
        for prop in self.link_marked - set(links):
            w = self._link_field(prop)
            if w is not None:
                linkmark.mark(w, None)
        for prop, name in links.items():
            w = self._link_field(prop)
            if w is not None:
                linkmark.mark(w, name)
        self.link_marked = set(links)

    def _mark_bound(self, clips):
        """Number fields a component's parameter sets are outlined, and say which one."""
        comp = self.component_of()
        bound = components.bound(comp) if comp is not None and len(clips) == 1 else {}
        sets = {}
        for p, prop in bound.get(clips[0]["id"], ()) if clips else ():
            sets.setdefault(prop, []).append(p["name"])
        exprs = (clips[0].get("expr") or {}) if len(clips) == 1 else {}
        self.expr_texts = dict(exprs)
        for key, w in self.widgets.items():
            if not (isinstance(key, tuple) and len(key) == 2 and isinstance(w, SpinBox) and key[0] != "params"):
                continue
            prop = f"{key[0]}.{key[1]}"
            names, text = sets.get(prop), exprs.get(prop)
            mark_bound(w, names, text)

    def _unit(self, key):
        """How many shown units one stored unit is: 中心點 is stored in half-canvas units and shown in widths /
        heights of the object (0 the centre, ±0.5 its edges), at the main clip's size (pivot_units)."""
        return self.pk.get(key[1], 1.0) if key[0] == "transform" else 1.0

    def _sent_unit(self, key):
        """_unit for values on their way in or out as edits, not as stored: a text clip's 中心點 / 錨點 go as shown
        (edit.pivot_value stores them)."""
        return 1.0 if self.pk_text and key[0] == "transform" else self._unit(key)

    def _rows(self, form, group, rows, pairs):
        """Form rows for PARAMS rows; each (a, b, label) of pairs shares one row (X | Y)."""
        by_key = {r[0]: r for r in rows}
        paired = {a: (b, lab) for a, b, lab in pairs if a in by_key and b in by_key}
        skip = {b for b, _ in paired.values()}
        for r in rows:
            if r[0] in skip:
                continue
            if r[0] in paired:
                b, lab = paired[r[0]]
                row = QWidget()
                lay = QHBoxLayout(row)
                lay.setContentsMargins(0, 0, 0, 0)
                lay.setSpacing(3)
                for rr in (r, by_key[b]):
                    if rr is not r and (group, r[0]) == ("transform", "scale"):
                        lay.addWidget(self._link_button())
                    elif rr is not r and (group, r[0]) == ("mask", "w"):
                        lay.addWidget(self._link_button("mask", "size_link"))
                    tag = QLabel(tr(rr[1], "inspector").split()[-1])                  # "位置 X" -> "X"
                    tag.setStyleSheet(f"color: {theme.hex('text_muted')};")
                    lay.addWidget(tag)
                    lay.addWidget(self._spin((group, rr[0]), *rr[2:7]), 1)
                    lay.addWidget(self._key_button(group, rr[0]))
                form.addRow(tr(lab, "inspector") if lab else "", row)
            else:
                form.addRow(tr(r[1], "inspector"), self._param_row(group, *r))

    VAR_TIP = N_("在內容裡寫 [名稱] 放進這個值；浮點數 [名稱:.2f] 指定小數位數、時間 [名稱:mm:ss.SS] 指定格式；"
                 "\\[ 是一個 [ 字元")                                  # (shown with braces: _var_tip)

    def _var_tip(self):
        return tr(self.VAR_TIP).replace("[", "{").replace("]", "}")

    def _build_vars(self, form, tx):
        """文字變數: one row each - its kind (not keyframed), its name, its value (keyframed) - and
        新增變數. A float's decimal places / a time's format on a row under it."""
        for v in textvars.variables(tx):
            name = v["name"]
            group = "tvar:" + name
            row = QWidget()
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(3)
            kind = ComboBox()
            for k, label in textvars.KINDS.items():
                kind.addItem(tr(label, "inspector"), k)
            kind.setCurrentIndex(kind.findData(v["kind"]))
            kind.setToolTip(tr("變數的類型（不能打關鍵幀）"))
            kind.activated.connect(lambda i, cb=kind, v=v: self._var_kind(v, cb))
            lay.addWidget(kind)
            nm = QLineEdit(name)
            nm.setFixedWidth(70)
            nm.setToolTip(self._var_tip())
            nm.editingFinished.connect(lambda nm=nm, n=name: nm.text().strip() != n and self._emit_now(
                self.textVarAction, "set", (n, {"new_name": nm.text().strip()})))
            lay.addWidget(nm)
            if v["kind"] in ("number", "float", "time"):
                val = SpinBox()
                val.set_limits(-1e9, 1e9)
                val.setDecimals({"number": 0, "float": int(v.get("decimals", 2)), "time": 3}[v["kind"]])
                if v["kind"] == "time":
                    val.setSuffix(tr(" 秒"))
                val.setKeyboardTracking(False)
                val.edited.connect(lambda x, g=group, k=v["kind"]: self._queue(g, "value", round(x) if k == "number" else x))
            else:
                val = QLineEdit()
                val.setPlaceholderText("#rrggbb" if v["kind"] == "color" else tr("文字"))
                val.editingFinished.connect(lambda val=val, g=group, k=v["kind"]: self._var_text(g, k, val.text()))
            self.widgets[(group, "value")] = val
            lay.addWidget(val, 1)
            lay.addWidget(self._key_button(group, "value"))
            rm = QPushButton("✕")
            rm.setFixedWidth(26)
            rm.setToolTip(tr("刪除這個變數"))
            rm.clicked.connect(lambda _=False, n=name: self._emit_now(self.textVarAction, "remove", n))
            lay.addWidget(rm)
            form.addRow(tr("變數"), row)
            if v["kind"] in ("float", "time"):
                opt = QWidget()
                ol = QHBoxLayout(opt)
                ol.setContentsMargins(0, 0, 0, 0)
                if v["kind"] == "float":
                    dec = QSpinBox()
                    dec.setRange(0, 10)
                    dec.setValue(int(v.get("decimals", 2)))
                    dec.setKeyboardTracking(False)
                    dec.valueChanged.connect(lambda x, n=name: self._emit_now(self.textVarAction, "set", (n, {"decimals": x})))
                    ol.addWidget(QLabel(tr("小數位數")))
                    ol.addWidget(dec)
                else:
                    now = v.get("source") or ""
                    src = ComboBox()
                    for k, label in textvars.SOURCES.items():
                        src.addItem(tr(label), k)
                    src.setCurrentIndex(src.findData(now))
                    src.setToolTip(tr("時間從哪裡來。持續時間：片段出現後過了多久；系統時間：電腦的時鐘（匯出時從開始匯出的那一刻起走）。上面的秒數會加上去"))
                    src.activated.connect(lambda _i, cb=src, n=name, now=now: cb.currentData() != now and self._emit_now(
                        self.textVarAction, "set", (n, {"source": cb.currentData()})))
                    self.widgets[(group, "source")] = src
                    ol.addWidget(src)
                    fmt = ComboBox()                          # (typed, or one of the usual ones)
                    fmt.setEditable(True)
                    fmt.setInsertPolicy(ComboBox.NoInsert)
                    fmt.addItems(list(textvars.FORMATS[now]))
                    shape = v.get("format") or "mm:ss"
                    fmt.setCurrentIndex(fmt.findText(shape, Qt.MatchExactly | Qt.MatchCaseSensitive))
                    fmt.setEditText(shape)
                    fmt.setToolTip(tr("yyyy MM dd：年月日，W：星期（一到日），ddd：星期（英文），HH mm ss：時分秒，h 加 tt 或 A：十二小時制（上午／下午或 AM / PM）")
                                   if now == "clock" else tr("hh mm ss：時分秒（兩位數；h m s 不補零），ff：格，SSS / SS / S：毫秒、百分之一、十分之一秒"))

                    def shaped(*_a, fmt=fmt, n=name, was=shape):
                        text = fmt.currentText().strip()
                        if text != was:
                            self._emit_now(self.textVarAction, "set", (n, {"fmt": text}))
                    fmt.activated.connect(shaped)
                    fmt.lineEdit().editingFinished.connect(shaped)
                    fmt.completer().setCaseSensitivity(Qt.CaseSensitive)
                    self.widgets[(group, "format")] = fmt
                    ol.addWidget(QLabel(tr("格式")))
                    ol.addWidget(fmt, 1)
                ol.addStretch(1)
                form.addRow("", opt)
        add = QPushButton(tr("＋ 新增變數"))
        add.setToolTip(tr("加一個可以打關鍵幀的值（數字、浮點數、顏色、時間、文字），") + self._var_tip())
        menu = QMenu(add)
        for k, label in textvars.KINDS.items():
            menu.addAction(tr(label, "inspector"), lambda k=k: self._emit_now(self.textVarAction, "add", k))
        add.setMenu(menu)
        form.addRow("", add)

    def _var_kind(self, v, box):
        kind = box.currentData()
        if kind == v["kind"]:
            return
        if curves.is_animated(v.get("value")) and not ask.question(
                self, "variable_kind", tr("變更變數類型"), tr("「{name}」有關鍵幀，換類型會把所有的關鍵幀清掉。要繼續嗎？").format(name=v["name"])):
            box.setCurrentIndex(box.findData(v["kind"]))     # (as it was)
            return
        self._emit_now(self.textVarAction, "set", (v["name"], {"kind": kind}))

    def _var_text(self, group, kind, text):
        if kind == "color":
            try:
                value = textvars.parse_hex(text)
            except ValueError:
                return
        else:
            value = text
        self._queue(group, "value", value)
        self._flush()

    def set_look_choices(self, choices):
        """[(id, name)] of the clips a 相機 object can look at."""
        self.look_choices = list(choices)

    def set_path_choices(self, choices):
        """[(id, name)] of the shapes / pen paths the clips of the open level can follow."""
        self.path_choices = list(choices)

    def set_parent_choices(self, choices):
        self.parent_choices = list(choices)

    def _fill_parents(self, box, clips):
        """The parents to pick from, the clips' own one chosen."""
        box.blockSignals(True)
        box.clear()
        box.addItem(tr("（無）"), None)
        held = {k.get("parent") for k in clips}
        for cid, name in self.parent_choices:
            box.addItem(name, cid)
        if len(held) > 1:
            box.setCurrentIndex(-1)
        else:
            now = held.pop()
            at = box.findData(now) if now else 0
            if at < 0:                                    # (bound to one that is not on this level any more)
                box.addItem(tr("（找不到）"), now)
                at = box.count() - 1
            box.setCurrentIndex(at)
        box.blockSignals(False)

    def _build_parent(self, form, c):
        """父子綁定: the clip goes where its parent goes (parenting.py)."""
        box = ComboBox()
        box.setToolTip(tr("父物件：這個片段跟著它移動、旋轉、縮放（不透明度不跟）。綁定時畫面位置不變，之後上面的位置、旋轉、縮放是相對父物件的值。\n"
                       "想用一個看不見的東西帶著一組片段走，加一個「空物體」當父物件；相機和燈光也能綁"))
        self._fill_parents(box, [c])
        box.activated.connect(lambda i: self.parentChosen.emit(list(self.clip_ids), box.itemData(i)))
        self.widgets["parent"] = box
        form.addRow(tr("父物件"), box)

    def _fill_paths(self, box):
        """The paths to pick from after the first item (none), if they are not those there: all but the clips themselves (the form
        stays for an alike clip, so they are not the ones it was built for)."""
        choices = [(cid, name) for cid, name in getattr(self, "path_choices", []) if cid not in self.clip_ids]
        if choices == [(box.itemData(i), box.itemText(i)) for i in range(1, box.count())]:
            return
        while box.count() > 1:
            box.removeItem(box.count() - 1)
        for cid, name in choices:
            box.addItem(name, cid)

    def _build_path_follow(self, form, c):
        """路徑跟隨: pick a shape or pen path clip to move along, and how far along it is (keyframes like any number). A text
        clip is set along it instead (路徑文字), from the start point given."""
        text = c["type"] == "text"
        box = ComboBox()
        box.addItem(tr("（不排列）") if text else tr("（不跟隨）"), None)
        self._fill_paths(box)
        box.setToolTip((tr("讓文字沿著一個形狀或鋼筆路徑片段排列：文字起點 0% 在路徑起點，可以打關鍵幀讓文字滑動。\n"
                         "位置 X / Y 變成離路徑中心的偏移；路徑片段本身可以設成參考軌道（R）不顯示。")) if text else
                        (tr("讓片段沿著一個形狀或鋼筆路徑片段移動：路徑進度 0% 在路徑起點，100% 在終點，可以打關鍵幀。\n"
                         "位置 X / Y 變成離路徑的偏移；路徑片段本身可以設成參考軌道（R）不顯示。")))
        box.activated.connect(lambda i: self.pathFollowChosen.emit(box.itemData(i)))
        self.widgets["path_id"] = box
        form.addRow(tr("文字沿路徑") if text else tr("路徑跟隨"), box)
        following = bool(((c.get("text") or {}).get("on_path")) if text else (c.get("transform") or {}).get("path_id"))
        if text:
            form.addRow(tr("文字起點"), self._param_row("text", *next(r for r in PARAMS["text"] if r[0] == "path_offset")))
            if following:
                self._build_text_path(form)
        else:
            form.addRow(tr("路徑進度"), self._param_row("transform", *next(r for r in PARAMS["transform"] if r[0] == "path_progress")))
            if following:
                form.addRow(tr("離路徑距離"), self._param_row("transform", *next(r for r in PARAMS["transform"] if r[0] == "path_shift")))
            def line():
                row = QWidget()
                lay = QHBoxLayout(row)
                lay.setContentsMargins(0, 0, 0, 0)
                form.addRow("", row)
                return lay
            lay = line()
            for key, label, tip in (
                    ("path_rotate", N_("↻ 跟隨旋轉"), N_("片段隨路徑的方向轉動（旋轉的數值變成再加上去的角度）；也可以直接在預覽上拖曳片段來決定路徑進度")),
                    ("path_loop", N_("循環繞回"), N_("路徑進度超過 100%（或小於 0%）時繞回另一端再走，不停在端點")),
                    ("path_reverse", N_("反向"), N_("沿著路徑倒著走：進度 0% 在路徑終點"))):
                b = QPushButton(tr(label))
                b.setCheckable(True)
                b.setToolTip(tr(tip))
                b.clicked.connect(lambda on, key=key: self._emit_now(self.paramEdited, "transform", key, bool(on)))
                self.widgets[key] = b
                lay.addWidget(b)
                lay.addWidget(self._key_button("transform", key))
                if key != "path_loop":                  # (↻ 跟隨旋轉 on its own, the other two share a row)
                    lay.addStretch(1)
                    if key == "path_rotate":
                        lay = line()

    def _build_text_path(self, form):
        """How the words sit on their path (textlayout.PATH): the glyphs' shape, spacing, what is past the ends, side and distance."""
        for key, label, tip in (
                ("path_style", N_("字的樣子"), N_("每個字在路徑上怎麼擺")),
                ("path_angle", None, None),
                ("path_fit", N_("排列"), N_("照原本的字距、調整字距讓文字剛好排滿路徑，或同一段文字一直重複鋪滿路徑")),
                ("path_margin_a", None, None), ("path_margin_b", None, None),
                ("path_overflow", N_("超出路徑"), N_("排到路徑兩端以外的字（重複填滿時不用）")),
                ("path_side", N_("貼線位置"), N_("路徑穿過文字的哪裡")),
                ("path_shift", None, None)):
            if label is None:
                r = next(r for r in PARAMS["text"] if r[0] == key)
                form.addRow(tr(r[1], "inspector"), self._param_row("text", *r))
                continue
            box = ComboBox()
            box.setToolTip(tr(tip))
            for value, name in PATH_NAMES[key]:
                box.addItem(tr(name, "inspector"), value)
            box.activated.connect(lambda i, key=key, box=box: self._emit_now(self.paramEdited, "text", key, box.itemData(i)))
            self.widgets[key] = box
            form.addRow(tr(label), self._with_key(box, "text", key))
        back = QCheckBox(tr("反向"))
        back.setToolTip(tr("文字沿路徑倒著排：從路徑終點往起點走，字也換到線的另一邊"))
        back.clicked.connect(lambda on: self._emit_now(self.paramEdited, "text", "path_reverse", bool(on)))
        self.widgets["path_reverse_text"] = back
        form.addRow("", self._with_key(back, "text", "path_reverse"))

    def _build_flip(self, form):
        """翻轉: the picture turned over across (水平) and / or down (垂直)."""
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        for key, text, tip in (("flip_h", tr("⇋ 水平"), tr("左右翻轉（Shift+H，滑鼠在預覽上）")), ("flip_v", tr("⇅ 垂直"), tr("上下翻轉（Shift+V，滑鼠在預覽上）"))):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setToolTip(tip)
            b.clicked.connect(lambda on, key=key: self._emit_now(self.paramEdited, "transform", key, bool(on)))
            self.widgets[key] = b
            lay.addWidget(b)
            lay.addWidget(self._key_button("transform", key))
        lay.addStretch(1)
        form.addRow(tr("翻轉"), row)

    def _build_anchor_grid(self, form):
        """錨點 9 宮格: one press puts the anchor at a corner, an edge middle or the centre of the clip; the clip stays put."""
        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(2)
        for gy in (-1, 0, 1):
            for gx in (-1, 0, 1):
                b = QPushButton("◆" if gx == gy == 0 else "·")
                b.setObjectName("tool")
                b.setFixedSize(22, 22)
                b.setToolTip(tr("把錨點移到{point}（片段不會動，位置 X / Y 會跟著換成這一點的位置）").format(point=tr(ANCHOR_POINTS[(gx, gy)], "inspector")))
                b.clicked.connect(lambda _=False, gx=gx, gy=gy: self.anchorGridRequested.emit(gx, gy))
                grid.addWidget(b, gy + 1, gx + 1)
        grid.setColumnStretch(3, 1)
        form.addRow(tr("錨點位置"), box)

    def _build_pivot_middle(self, form):
        """中心點移到內容中央 (groups): what it turns and scales about goes to the middle of what is in it (grouppivot.py)."""
        b = QPushButton(tr("中心點移到內容中央"))
        if self.pivot_control is not None:                # (its tooltip)
            b.installEventFilter(self.pivot_control)
        b.clicked.connect(lambda: self._emit_now(self.pivotMiddleRequested))
        self.widgets["pivot_middle"] = b
        form.addRow("", b)

    def _build_light(self, form, c):
        """燈光: how strong and what colour; where it is (點光源) or the way it shines (平行光) are its 位置 / 旋轉."""
        form.addRow(section(tr(lights.KINDS.get((c.get("light") or {}).get("kind"), N_("燈光")), "inspector")))
        kind = (c.get("light") or {}).get("kind")
        self._rows(form, "light", [r for r in PARAMS["light"] if r[0] == "power"], ())
        colour = QPushButton()
        colour.clicked.connect(self._pick_light_color)
        self.widgets["light_color"] = colour
        form.addRow(tr("顏色"), self._with_key(colour, "light", "color"))
        if kind != "ambient":                             # (light from all round casts none)
            shadow = QCheckBox(tr("投射陰影"))
            shadow.setToolTip(tr("這盞燈照到的東西會投下陰影：立體物件和圖片、影片、文字平面都能投射和接收（每個片段可以在自己的屬性關掉）。\n"
                              "最多四盞燈同時投射陰影"))
            shadow.clicked.connect(lambda v: self._emit_now(self.paramEdited, "light", "shadow", bool(v)))
            self.widgets["light_shadow"] = shadow
            form.addRow("", self._with_key(shadow, "light", "shadow"))
            self._rows(form, "light", [r for r in PARAMS["light"] if r[0] != "power"], ())

    def _build_shade(self, form):
        """3D 場景裡的陰影: whether the clip casts them and they fall on it (lights with 投射陰影 make them)."""
        form.addRow(section(tr("3D 陰影")))
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        for key, name in (("cast", N_("投射")), ("receive", N_("接收"))):
            box = QCheckBox(tr(name, "inspector"))
            box.setToolTip((tr("這個片段在別的東西上投下陰影") if key == "cast" else tr("別的東西的陰影會落在這個片段上"))
                           + tr("（要有開了「投射陰影」的燈光才看得到）"))
            box.clicked.connect(lambda v, key=key: self._emit_now(self.paramEdited, "shade", key, bool(v)))
            self.widgets["shade_" + key] = box
            lay.addWidget(box)
            lay.addWidget(self._key_button("shade", key))
        lay.addStretch(1)
        form.addRow("", row)

    def _pick_light_color(self):
        button = self.widgets["light_color"]
        ids = list(self.clip_ids)
        col = pick_color(self, QColor(button.text()) if button.text().startswith("#") else QColor("white"), tr("燈光顏色"), alpha=False,
                         live=lambda c: self.liveEdited.emit(ids, "light", "color", rgba(c)[:3]),
                         cancel=self.liveCancelled.emit, anchor=button)
        if col is not None:
            self._queue("light", "color", [col.redF(), col.greenF(), col.blueF()])
            self._flush()

    def _build_solid(self, form, c):
        """立體: in a scene a text's letters or a shape can be pushed out into solids, and 基礎物件 are solids; lit and mirroring the
        studio round the scene (mesh3d.py)."""
        form.addRow(section(tr("立體")))
        kind = mesh3d.primitive(c)
        if kind is None:                                  # (a basic solid is nothing else: it has no switch)
            on = QCheckBox(tr("啟用"))
            on.setToolTip(tr("拉出厚度，變成有光影和反射的立體物件（遮罩、效果、外框、陰影、背景在立體物件上不畫；"
                          "形狀的漸變和圖片填充只用第一個顏色）"))
            on.clicked.connect(lambda v: self._emit_now(self.paramEdited, "solid", "on", bool(v)))
            self.widgets["solid_on"] = on
            form.addRow("", self._with_key(on, "solid", "on"))
        advanced = QCheckBox(tr("進階光照"))
        advanced.setToolTip(tr("燈光、金屬和反射（金屬度、粗糙度要開這個才有作用）。不開：正面是物件的顏色，側面較暗，比較省效能"))
        advanced.clicked.connect(lambda v: self._emit_now(self.paramEdited, "solid", "advanced", bool(v)))
        self.widgets["solid_advanced"] = advanced
        form.addRow("", self._with_key(advanced, "solid", "advanced"))
        row = QWidget()                                   # 表面圖片: a picture or a video on the solid
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        choose = QPushButton()
        choose.setToolTip(tr("貼在物件表面的圖片或影片（影片跟著片段播，播完從頭再播）。\n立方體每一面各一張；球、圓柱、圓錐、圓環包一圈；"
                          "文字和形狀貼在正面和背面；模型照它的 UV，蓋掉原本的貼圖"))
        choose.clicked.connect(self._pick_surface)
        lay.addWidget(choose, 1)
        lay.addWidget(pick_button(("image", "video"), lambda path: self._emit_now(self.paramEdited, "solid", "surface", path)))
        clear = QPushButton("✕")
        clear.setFixedWidth(28)
        clear.setToolTip(tr("拿掉表面圖片"))
        clear.clicked.connect(lambda _on: self._emit_now(self.paramEdited, "solid", "surface", None))
        lay.addWidget(clear)
        self.widgets["solid_surface"] = choose
        self.widgets["solid_surface_clear"] = clear
        form.addRow(tr("表面圖片"), row)
        rows = PARAMS["solid"]
        if kind:                                          # (a basic solid's depth is a size of its own; only some have edges to round)
            rows = [(r[0], N_("管徑 px") if kind == "torus" else N_("深度 px"), r[2], 4000.0) + r[4:] if r[0] == "depth" else r
                    for r in rows if (r[0] != "bevel" or kind in mesh.BEVELLED)
                    and (r[0] not in ("metallic", "roughness") or kind != mesh3d.MODEL)]     # (a model has materials of its own)
        self._rows(form, "solid", list(rows), ())

    def _pick_surface(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("表面圖片或影片"), "",
                                              tr("圖片和影片 (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.svg *.tif *.tiff *.mp4 *.mov "
                                              "*.mkv *.webm *.avi *.m4v);;All files (*)"))
        if path:
            self._emit_now(self.paramEdited, "solid", "surface", path.replace("\\", "/"))

    def _build_camera(self, form, obj=None):
        """攝影機: with it on the clips inside are planes in space the camera looks at (camera.py): each gets 3D 位置 Z and 3D 旋轉."""
        if obj is not None:                           # (a 相機 object: where it stands is its 3D 位置; here what it looks at and the lens)
            form.addRow(section(tr("相機")))
            look = any(k in (obj.get("camera") or {}) for k in ("tx", "ty", "tz"))     # (turned like any object unless it looks at a target)
            aim = ComboBox()
            aim.addItem(tr("（不對準）"), None)
            for cid, name in getattr(self, "look_choices", []):
                if cid not in self.clip_ids:
                    aim.addItem(name, cid)
            want = (obj.get("camera") or {}).get("look_at")
            at = aim.findData(want)
            if want and at < 0:
                aim.addItem(tr("（找不到）"), want)
                at = aim.count() - 1
            aim.setCurrentIndex(max(0, at))
            aim.setToolTip(tr("相機一直看著這個物件，物件怎麼動都跟著轉（像 Blender 的 Track To）"))
            aim.activated.connect(lambda i: self.lookAtChosen.emit(aim.itemData(i)))
            self.widgets["look_at"] = aim
            form.addRow(tr("對準物件"), aim)
            self._rows(form, "camera", [r for r in PARAMS["camera"] if r[0] not in ("x", "y", "z")
                                        and ((look and not want) or r[0] not in ("tx", "ty", "tz"))],
                       (("tx", "ty", N_("目標")),))
            return
        form.addRow(section(tr("攝影機")))
        on = QCheckBox(tr("啟用"))
        on.setToolTip(tr("裡面的片段變成空間裡的平面：多出 Z 位置和 X／Y 旋轉，由近到遠疊起來，用透視看"))
        on.clicked.connect(lambda v: self._emit_now(self.paramEdited, "camera", "on", bool(v)))
        self.widgets["camera_on"] = on
        form.addRow("", self._with_key(on, "camera", "on"))
        self._rows(form, "camera", list(PARAMS["camera"]), (("x", "y", N_("位置")), ("tx", "ty", N_("目標"))))

    def _build_corners(self, form):
        """圓角: all four at once, then each (top left | top right, bottom left | bottom right)."""
        every = SpinBox()
        every.set_limits(0.0, 4000.0)
        every.setDecimals(1)
        every.setKeyboardTracking(False)
        every.setToolTip(tr("四個角一起設定（px，1080 高的畫面、縮放 1）；下面可以分開設定"))
        every.edited.connect(lambda v: [self._queue("transform", k, v) for k in project.CORNERS])
        self.widgets["radius_all"] = every
        form.addRow(tr("圓角", "inspector"), every)
        link = QCheckBox(tr("四個角關聯"))
        link.setToolTip(tr("開：改任何一個角（這裡或在預覽上拉圓點），四個角都跟著變成同一個值；關：各角分開"))
        link.clicked.connect(lambda on: self._emit_now(self.paramEdited, "transform", "radius_link", on))
        self.widgets["radius_link"] = link
        form.addRow("", link)
        rows = [r for r in PARAMS["transform"] if r[0] in project.CORNERS]
        self._rows(form, "transform", rows, (("radius_tl", "radius_tr", ""), ("radius_bl", "radius_br", "")))

    def _build_shadow_kind(self, form):
        """範圍 of a text's 陰影: the words alone, or the whole clip with its background."""
        box = ComboBox()
        for name, value in ((N_("只有字"), "text"), (N_("整個片段（含背景）"), "clip")):
            box.addItem(tr(name), value)
        box.setPlaceholderText(tr("兩種都有"))
        box.setCurrentIndex(box.findData(self.shadow_shown))
        box.setToolTip(tr("只有字：陰影在文字背景上面，跟著片段一起轉和縮放；整個片段：連文字背景一起投影，方向固定，多了「擴張」。\n"
                          "換的時候顏色、位移、模糊和關鍵幀會一起帶過去"))
        box.activated.connect(lambda i: self._emit_now(self.shadowKindChosen, box.itemData(i)))
        self.widgets["shadow_kind"] = box
        form.addRow(tr("範圍", "mask"), box)

    def _build_shadow(self, form):
        """陰影: on, colour (see-through too), then 不透明度, X, Y and 模糊 (project.shadow_effect)."""
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        on = QCheckBox(tr("啟用"))
        on.setToolTip(tr("片段後面的陰影：片段自己的樣子（包含透明的地方）模糊、位移、上色"))
        on.clicked.connect(lambda v: self._emit_now(self.paramEdited, "transform", "shadow_on", bool(v)))
        self.widgets["clip_shadow_on"] = on             # (not "shadow_on": that is a text's own shadow)
        lay.addWidget(on)
        lay.addWidget(self._key_button("transform", "shadow_on"))
        col = QPushButton()
        col.clicked.connect(lambda _=False: self._pick_shadow_color())
        self.widgets["clip_shadow_color"] = col
        lay.addWidget(col, 1)
        lay.addWidget(self._key_button("transform", "shadow_color"))
        form.addRow(tr("陰影", "inspector"), row)
        for r in PARAMS["transform"]:
            if r[0].startswith("shadow_"):
                form.addRow(tr(r[1], "inspector"), self._param_row("transform", *r))

    def _pick_shadow_color(self):
        text = self.widgets["clip_shadow_color"].text()
        cur = QColor("black") if text == "--" else QColor("#" + text[7:9] + text[1:7]) if len(text) == 9 else QColor(text)
        ids = list(self.clip_ids)
        col = pick_color(self, cur, tr("陰影顏色"), alpha=False,
                         live=lambda c: self.liveEdited.emit(ids, "transform", "shadow_color", rgba(c)[:3]),
                         cancel=self.liveCancelled.emit, anchor=self.widgets["clip_shadow_color"])
        if col is not None:
            self._queue("transform", "shadow_color", [col.redF(), col.greenF(), col.blueF()])
            self._flush()

    def _text_choice(self, form, key, label, names):
        combo = ComboBox()
        for name, value in names:
            combo.addItem(tr(name, "inspector"), value)
        combo.activated.connect(lambda i, c=combo: self._emit_now(self.paramEdited, "text", key, c.itemData(i)))
        self.widgets[key] = combo
        form.addRow(tr(label), self._with_key(combo, "text", key))

    def _text_switch(self, form, key, label, tip):
        box = QCheckBox(tr("啟用"))
        box.setToolTip(tr(tip))
        box.clicked.connect(lambda on: self._emit_now(self.paramEdited, "text", key, bool(on)))
        self.widgets[key] = box
        form.addRow(tr(label), self._with_key(box, "text", key))

    def _build_text_advanced(self, form):
        """The 文字進階 page: 大小寫、截斷、字元排版、段落、線條 (the animators follow: _build_animators)."""
        switches = {k: (label, tip) for k, label, tip in TEXT_SWITCHES}
        rows = {r[0]: r for r in PARAMS["text"]}

        def number(key):
            form.addRow(tr(rows[key][1], "inspector"), self._param_row("text", *rows[key]))

        def switch(key):
            self._text_switch(form, key, *switches[key])

        form.addRow(section(tr("顯示與截斷")))
        self._text_choice(form, "text_case", N_("大小寫"), CASE_NAMES)
        number("reveal")
        number("max_chars")
        number("max_lines")
        self._text_switch(form, "ellipsis", N_("截斷加「…」"), N_("截斷（最多字數／最多行數）的地方加「…」"))
        switch("autofit")
        form.addRow(section(tr("字元排版")))
        for key in ("word_spacing", "baseline", "scale_h", "scale_v"):
            number(key)
        self._text_choice(form, "script", N_("上下標"), SCRIPT_NAMES)
        switch("small_caps")
        form.addRow(section(tr("段落")))
        for key in ("indent", "space_before", "space_after"):
            number(key)
        form.addRow(section(tr("線條")))
        for key in ("underline", "strike", "stroke_below"):
            switch(key)

    def _build_animators(self, form):
        """文字動畫器 1 - 3: the 範圍選擇器 (which letters, how much) and what it does to them."""
        tx = self.anim_text or {}
        for slot in range(1, textanim.count(tx) + 1):
            form.addRow(section(tr("文字動畫器 {n}").format(n=slot)))
            on = QCheckBox(tr("啟用"))
            on.setToolTip(tr("每個字各自位移、縮放、旋轉、淡化、模糊：範圍選擇器決定哪些字、多少；範圍可以做關鍵幀"))
            k = textanim.key(slot, "on")
            on.clicked.connect(lambda v, k=k: self._emit_now(self.paramEdited, "text", k, bool(v)))
            self.widgets[k] = on
            row = self._with_key(on, "text", k)
            gone = QPushButton(tr("刪除動畫器"))
            gone.clicked.connect(lambda _=False, slot=slot: self._emit_now(self.textAnimAction, "remove", slot))
            row.layout().addWidget(gone)
            form.addRow(tr("動畫器"), row)
            for name, label, names in (("based", N_("範圍單位"), BASED_NAMES), ("shape", N_("範圍形狀"), SHAPE_NAMES)):
                combo = ComboBox()
                for n, value in names:
                    combo.addItem(tr(n, "inspector"), value)
                k = textanim.key(slot, name)
                combo.activated.connect(lambda i, c=combo, k=k: self._emit_now(self.paramEdited, "text", k, c.itemData(i)))
                self.widgets[k] = combo
                form.addRow(tr(label), self._with_key(combo, "text", k))
            rnd = QCheckBox(tr("啟用"))
            k = textanim.key(slot, "random")
            rnd.clicked.connect(lambda v, k=k: self._emit_now(self.paramEdited, "text", k, bool(v)))
            self.widgets[k] = rnd
            form.addRow(tr("隨機順序"), self._with_key(rnd, "text", k))
            for r in PARAMS["text"]:
                if r[0].startswith(f"an{slot}_"):
                    form.addRow(tr(r[1], "inspector"), self._param_row("text", *r))
        add = QPushButton(tr("新增動畫器"))
        add.setToolTip(tr("每個字各自位移、縮放、旋轉、淡化、模糊：範圍選擇器決定哪些字、多少；範圍可以做關鍵幀"))
        add.setEnabled(textanim.count(tx) < textanim.SLOTS)
        add.clicked.connect(lambda: self._emit_now(self.textAnimAction, "add", None))
        form.addRow(add)

    def _text_paint(self, form, pre, label, color, row=None):
        """A text's fill ("fill") / outline ("stroke") colour row (`color`, put in `row` when given) and under it how it is painted:
        純色 / 漸變, and for a gradient its stops, shape and angle (textlayout draws them across the text's frame)."""
        key = "color" if pre == "fill" else "stroke_color"
        if row is None:
            row = QWidget()
            QHBoxLayout(row).setContentsMargins(0, 0, 0, 0)
        lay = row.layout()
        kind = ComboBox()
        for name, v in TEXT_PAINTS:
            kind.addItem(tr(name, "node"), v)
        kind.setToolTip(tr("純色，或漸變（沿著文字框從一個顏色變到另一個）"))
        kind.activated.connect(lambda i, k=kind: self._emit_now(self.paramEdited, "text", pre + "_type", k.itemData(i)))
        self.widgets[pre + "_type"] = kind
        lay.addWidget(kind)
        lay.addWidget(color, 1)
        lay.addWidget(self._key_button("text", key))
        form.addRow(label, row)
        ed = GradientEditor()
        ed.changed.connect(lambda st: self._queue("text", pre + "_stops", st))
        self.widgets[pre + "_stops"] = ed
        form.addRow("", ed)
        gtype = ComboBox()
        for name, v in assets.GRADIENT_TYPES:
            gtype.addItem(tr(name, "node"), v)
        gtype.activated.connect(lambda i, k=gtype: self._emit_now(self.paramEdited, "text", pre + "_gtype", k.itemData(i)))
        self.widgets[pre + "_gtype"] = gtype
        gtype_row = self._with_key(gtype, "text", pre + "_gtype")
        form.addRow(tr("漸變類型", "node"), gtype_row)
        angle = next(r for r in PARAMS["text"] if r[0] == pre + "_angle")
        angle_row = self._param_row("text", *angle)
        form.addRow(tr(angle[1], "inspector"), angle_row)
        self._text_paint_rows[pre] = (color, ed, gtype_row, angle_row)

    def _show_text_paint(self, clips, ts):
        """The 純色 / 漸變 choices and gradient stops of a text's fill and outline; only what the choice uses is shown."""
        form = self.cat_form
        for pre, (color, ed, gtype_row, angle_row) in getattr(self, "_text_paint_rows", {}).items():
            specs = [{k: curves.value(v, t) for k, v in c["text"].items() if k.startswith((pre, "color"))} for c, t in zip(clips, ts)]
            kinds = {s.get(pre + "_type") or "solid" for s in specs}
            gtypes = {s.get(pre + "_gtype") or "linear" for s in specs}
            self._set_combo(self.widgets[pre + "_type"], kinds.pop() if len(kinds) == 1 else "--")
            kinds = {s.get(pre + "_type") or "solid" for s in specs}
            self._set_combo(self.widgets[pre + "_gtype"], next(iter(gtypes)) if len(gtypes) == 1 else "--")
            self._key_state(self.widgets[("key", "text", pre + "_gtype")], [c["text"].get(pre + "_gtype") for c in clips], clips, ts)
            grad = "gradient" in kinds
            if grad and not ed.drag and ("text", pre + "_stops") not in self.pending:
                first = next(s for s in specs if (s.get(pre + "_type") or "solid") == "gradient")
                first.setdefault(pre + "_color2", textlayout.DECOR[pre + "_color2"])
                ed.set_stops([[x, assets.to_rgba(c)] for x, c in assets.stops_of(first, pre)])
            color.setVisible(kinds != {"gradient"})          # (a gradient's colours are its stops)
            form.setRowVisible(ed, grad)
            form.setRowVisible(gtype_row, grad)
            form.setRowVisible(angle_row, grad and gtypes != {"radial"})

    def _param_row(self, group, key, _label, lo, hi, step, dec, factor, _default):
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._spin((group, key), lo, hi, step, dec, factor), 1)
        lay.addWidget(self._key_button(group, key))
        return row

    @staticmethod
    def _with_pick(widget, kinds, on_pick):
        """A row of a source picker and its ◎ (點選來源: click the picture, video or compound to use)."""
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(widget, 1)
        lay.addWidget(pick_button(kinds, on_pick))
        return row

    def _with_key(self, widget, group, key):
        """A row of widget and its ◆ button."""
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(widget, 1)
        lay.addWidget(self._key_button(group, key))
        return row

    def _link_button(self, group="transform", key="scale_link"):
        b = QPushButton()
        b.setIcon(icons.icon("link", 16, icons.DARK))
        b.setCheckable(True)
        b.setFixedWidth(26)
        b.setToolTip(tr("X / Y 縮放連動：開＝一起調整（保持比例），關＝分開調整") if key == "scale_link" else
                     tr("寬／高連動：開＝一起調整（保持比例），關＝分開調整"))
        b.clicked.connect(lambda on: self._emit_now(self.paramEdited, group, key, on))
        self.widgets[key if group == "transform" else (group, key)] = b
        return b

    # -- OBS 物件 (livepicture.py) ----------------------------------------------------------------------------
    def _build_obs(self, form):
        form.addRow(section(tr("OBS 物件")))
        box = ComboBox()
        box.setToolTip(tr("這個圖層顯示 OBS 裡的哪個來源。從 OBS 打開 KiaseLive 編輯器時才能換"))
        box.activated.connect(lambda i: self.clip_ids and box.itemData(i) and self.obsPicked.emit(list(self.clip_ids), box.itemData(i)))
        shown = box.showPopup

        def fresh():                                   # (OBS's sources as they are when it is opened)
            self._fill_obs(box)
            shown()
        box.showPopup = fresh
        self.widgets["obs"] = box
        form.addRow(tr("來源", "obs"), box)

    def _fill_obs(self, box):
        now = self._obs_now
        have = livepicture.sources() if livepicture.sources is not None else []
        box.blockSignals(True)
        box.clear()
        at = next((i for i, s in enumerate(have) if s["uuid"] == now.get("uuid")), None)
        if at is None:
            at = next((i for i, s in enumerate(have) if s["name"] == now.get("name")), None)
        if at is None:
            box.addItem(now.get("name") or tr("沒有選來源"), None)
            at = 0
            have = [None, *have]
        for s in have:
            if s is not None:
                box.addItem(s["name"], s)
        box.setCurrentIndex(at)
        box.setEnabled(box.count() > 1 or have != [None])
        box.blockSignals(False)

    # -- Audio Visualizer (viz.py) -------------------------------------------------------------------
    VIZ_ROWS = {        # field: (label, lo, hi, step, decimals)
        "attack": ("啟音 秒", 0.0, 2.0, 0.01, 2), "decay": ("釋音 秒", 0.0, 3.0, 0.05, 2),
        "bar_w": ("條寬 px", 1.0, 400.0, 1.0, 1), "gap": ("間距 px", 0.0, 400.0, 1.0, 1),
        "radius": ("圓角 px", 0.0, 400.0, 1.0, 1),
        "line_w": ("線寬 px", 0.5, 100.0, 0.5, 1), "cycles": ("顯示週期數", 0.5, 16.0, 0.5, 1),
        "time_ms": ("時間長度 ms", 1.0, 300.0, 1.0, 0), "span_s": ("顯示秒數", 0.5, 30.0, 0.5, 1),
        "gamma": ("對比", 0.3, 3.0, 0.1, 2),
        "gram_cols": ("時間解析度（欄）", 16.0, 4096.0, 32.0, 0), "gram_rows": ("頻率解析度（列）", 16.0, 2048.0, 32.0, 0),
        "inner": ("內徑 px", 10.0, 3000.0, 10.0, 0), "f_lo": ("頻率下限 Hz", 20.0, 20000.0, 10.0, 0),
        "f_hi": ("頻率上限 Hz", 40.0, 24000.0, 100.0, 0), "smooth": ("平滑", 0.0, 1.0, 0.05, 2),
        "log": ("對數↔線性頻率軸", 0.0, 1.0, 0.05, 2),
        "floor_db": ("音量下限 dB", -120.0, -12.0, 1.0, 0), "top_db": ("音量上限 dB", -60.0, 6.0, 1.0, 0)}
    VIZ_FIELDS = {
        "bars": ("channel", "attack", "decay", "bar_w", "gap", "size", "radius", "mirror", "radial", "inner", "f_lo", "f_hi",
                 "log", "floor_db", "top_db", "level_map", "smooth", "color"),
        "wave": ("channel", "attack", "decay", "size", "mirror", "radial", "inner", "smooth", "color"),
        "scope": ("channel", "auto_freq", "cycles", "time_ms", "size", "line_w", "radial", "inner", "smooth", "color"),
        "vector": ("decay", "size", "line_w", "grid", "auto_scale", "color"),
        "spectrogram": ("channel", "span_s", "gram_cols", "gram_rows", "fft", "gram_smooth", "size", "f_lo", "f_hi", "log", "floor_db", "top_db", "gamma", "palette"),
        "oscilloscope": ("channel", "xy", "auto_freq", "cycles", "time_ms", "decay", "size", "line_w", "grid", "smooth", "color")}
    VIZ_GRADIENT = ("bars", "wave")                     # (the kinds that can fill from one colour to another)
    VIZ_TOGGLES = {"auto_freq": "自動頻率", "mirror": "鏡像", "radial": "放射狀",
                   "grid": "顯示格線", "auto_scale": "自動縮放", "xy": "XY 模式", "gram_smooth": "柔化像素"}

    def _viz_edit(self, **fields):
        if self.clip_ids:
            self.vizEdited.emit(list(self.clip_ids), fields)

    def _build_viz(self, form, v):
        """Audio Visualizer: what it draws, the sound it listens to, and how it looks."""
        form.addRow(section("Audio Visualizer"))
        self._viz_form = form
        kind = ComboBox()
        for k, name in viz.KINDS.items():
            kind.addItem(name, k)
        kind.activated.connect(lambda i: self._viz_edit(kind=kind.itemData(i)))
        self.widgets[("viz", "kind")] = kind
        form.addRow(tr("種類"), kind)
        src = ComboBox()
        for k, name in (("track", N_("軌道")), ("compound", N_("複合片段")), ("file", N_("檔案"))):
            src.addItem(tr(name, "inspector"), k)
        src.activated.connect(lambda i: self._viz_source(src.itemData(i)))
        self.widgets[("viz", "source_type")] = src
        pick = ComboBox()
        pick.activated.connect(lambda i: self._viz_edit(source=self._viz_source_of(pick.itemData(i))))
        self.widgets[("viz", "source_pick")] = pick
        form.addRow(tr("聲音來源"), src)
        form.addRow("", pick)
        for f in self.VIZ_FIELDS[v["kind"]]:
            if f == "channel":
                box = ComboBox()
                for k, name in viz.CHANNELS:
                    box.addItem(tr(name, "inspector"), k)
                box.activated.connect(lambda i, box=box: self._viz_edit(channel=box.itemData(i)))
                self.widgets[("viz", f)] = box
                form.addRow(tr("聲道"), box)
            elif f == "size":                                # 大小: the object's width and height, as a shape's
                row = QWidget()
                lay = QHBoxLayout(row)
                lay.setContentsMargins(0, 0, 0, 0)
                lay.setSpacing(3)
                for fld, tag in (("w", N_("寬")), ("h", N_("高"))):
                    t = QLabel(tr(tag, "inspector"))
                    t.setStyleSheet(f"color: {theme.hex('text_muted')};")
                    lay.addWidget(t)
                    sp = SpinBox()
                    sp.set_limits(1.0, 4000.0, 1.0, 16384.0)
                    sp.setDecimals(0)
                    sp.setKeyboardTracking(False)
                    sp.edited.connect(lambda x, fld=fld: self._viz_edit(**{fld: x}))
                    self.widgets[("viz", fld)] = sp
                    lay.addWidget(sp, 1)
                form.addRow(tr("大小 px", "inspector"), row)
            elif f == "color":
                for fld, label in (("color", tr("顏色")), ("color2", tr("漸層顏色"))):
                    if fld == "color2" and v["kind"] not in self.VIZ_GRADIENT:
                        continue
                    b = QPushButton()
                    b.clicked.connect(lambda _=False, fld=fld, label=label: self._pick_viz_color(fld, label))
                    self.widgets[("viz", fld)] = b
                    form.addRow(label, b)
                    if fld == "color" and v["kind"] in self.VIZ_GRADIENT:
                        g = QCheckBox(tr("漸層", "inspector"))
                        g.clicked.connect(lambda on: self._viz_edit(gradient=bool(on)))
                        self.widgets[("viz", "gradient")] = g
                        form.addRow("", g)
            elif f == "fft":                                 # FFT 大小: bigger tells close pitches apart, smears time
                box = ComboBox()
                for n in viz.FFT_SIZES:
                    box.addItem(str(n), float(n))
                box.activated.connect(lambda i, box=box: self._viz_edit(fft=box.itemData(i)))
                self.widgets[("viz", f)] = box
                form.addRow(tr("FFT 大小"), box)
            elif f == "palette":                             # 色盤: presets, and the stops (editing them makes it 自訂)
                box = ComboBox()
                for name in viz.PALETTES:
                    box.addItem(tr(name, "inspector"), name)
                box.addItem(tr("自訂"), viz.CUSTOM)
                box.activated.connect(lambda i, box=box: self._viz_edit(palette=box.itemData(i)))
                self.widgets[("viz", f)] = box
                form.addRow(tr("色盤"), box)
                ed = GradientEditor()
                ed.changed.connect(lambda st: self._viz_edit(stops=st))
                self.widgets[("viz", "stops")] = ed
                form.addRow("", ed)
            elif f == "level_map":
                b = QPushButton()
                b.clicked.connect(self._pick_level_map)
                self.widgets[("viz", f)] = b
                form.addRow(tr("音量映射"), b)
            elif f in self.VIZ_TOGGLES:
                box = QCheckBox(tr(self.VIZ_TOGGLES[f], "inspector"))
                box.clicked.connect(lambda on, f=f: self._viz_edit(**{f: bool(on)}))
                self.widgets[("viz", f)] = box
                form.addRow("", box)
            else:
                label, lo, hi, step, dec = self.VIZ_ROWS[f]
                sp = SpinBox()
                sp.set_limits(lo, hi, lo, hi)
                sp.setSingleStep(step)
                sp.setDecimals(dec)
                sp.setKeyboardTracking(False)
                sp.edited.connect(lambda x, f=f: self._viz_edit(**{f: x}))
                self.widgets[("viz", f)] = sp
                form.addRow(tr(label, "inspector"), sp)

    def _viz_source_of(self, token):
        """The source dict a source picker's item stands for."""
        t = self.widgets[("viz", "source_type")].currentData()
        if token == "":                                  # (a file: ask)
            path, _ = QFileDialog.getOpenFileName(self, tr("選一個有聲音的檔案"), "", tr("聲音或影片 (*.wav *.mp3 *.flac *.m4a "
                                                  "*.aac *.ogg *.opus *.mp4 *.mov *.mkv *.webm *.avi);;所有檔案 (*)"))
            return {"type": "file", "path": path.replace("\\", "/")} if path else None
        return {"type": t, "id": token} if t != "file" else {"type": "file", "path": token}

    def _viz_source(self, typ):
        """The source type changed: take the first thing of that type (or ask for the file)."""
        if typ == "file":
            src = self._viz_source_of("")
        else:
            items = self.sound_tracks if typ == "track" else self.compounds
            src = {"type": typ, "id": items[0][0]} if items else None
        if src is None:                                  # (nothing to listen to there: show what is set again)
            self._show_viz(self._viz_clip)
            return
        self._viz_edit(source=src)

    def _pick_viz_color(self, fld, label):
        btn = self.widgets[("viz", fld)]
        ids = list(self.clip_ids)
        col = pick_color(self, qcolor(btn.text()), label, anchor=btn)
        if col is not None and ids:
            self.vizEdited.emit(ids, {fld: rgba(col)})

    def _pick_level_map(self):
        ids = list(self.clip_ids)
        if not ids:
            return
        from . import mapdialog                          # (here: it needs this module whole)
        m = viz.clean(self._viz_clip["viz"])["level_map"]
        out = mapdialog.ask_mapping(self, tr("音量映射"), m, tr("音量（0 = 音量下限，1 = 音量上限）"))
        if out is not None:
            self.vizEdited.emit(ids, {"level_map": out})

    def _show_viz(self, c):
        self._viz_clip = c
        v = viz.clean(c["viz"])
        w = self.widgets
        for k in range(w[("viz", "kind")].count()):
            if w[("viz", "kind")].itemData(k) == v["kind"]:
                w[("viz", "kind")].setCurrentIndex(k)
        typ = v["source"].get("type", "track")
        self._set_combo(w[("viz", "source_type")], typ)
        pick = w[("viz", "source_pick")]
        pick.blockSignals(True)
        pick.clear()
        if typ == "file":
            path = v["source"].get("path") or ""
            pick.addItem(os.path.basename(path) if path else tr("（還沒有檔案）"), path)
            pick.addItem(tr("選擇其他檔案…"), "")
        else:
            for ident, name in (self.sound_tracks if typ == "track" else self.compounds):
                pick.addItem(name, ident)
            i = pick.findData(v["source"].get("id"))
            if i < 0 and v["source"].get("id"):
                pick.addItem(tr("（找不到）"), v["source"]["id"])
                i = pick.count() - 1
            pick.setCurrentIndex(i)
        pick.blockSignals(False)
        for f in self.VIZ_FIELDS[v["kind"]] + ("gradient", "color2", "w", "h", "stops"):
            wid = w.get(("viz", f))
            if wid is None:
                continue
            if f in ("channel", "palette", "fft"):
                self._set_combo(wid, v[f])
            elif f == "stops":
                wid.set_stops(v[f])
            elif f == "level_map":
                wid.setText(mapping.label(v[f]))
            elif f in ("color", "color2"):
                hx = assets.hex_of(v[f])
                wid.setText(hx)
                look.set_sheet(wid, f"QPushButton {{ background: {hx[:7]}; color: {'#000' if QColor(hx[:7]).lightness() > 140 else '#fff'}; }}")
            elif isinstance(wid, QCheckBox):
                wid.blockSignals(True)
                wid.setChecked(bool(v[f]))
                wid.blockSignals(False)
            elif not wid.hasFocus():
                wid.show_value(v[f])
        for fld, shown in (("inner", v["radial"]), ("color2", v["gradient"]), ("gradient", True),
                           ("cycles", v["auto_freq"]), ("time_ms", not v["auto_freq"])):   # (only what does something)
            wid = w.get(("viz", fld))
            if wid is not None:
                self._viz_form.setRowVisible(wid, bool(shown))

    def _build_asset(self, form, family):
        """素材參數: size, colours and the family's own fields (assets.FIELDS), each with ◆."""
        form.addRow(section(tr("素材參數")))
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        for f in ("w", "h"):
            info = assets.FIELD_INFO[f]
            t = QLabel(tr(info[0], "node"))
            t.setStyleSheet(f"color: {theme.hex('text_muted')};")
            lay.addWidget(t)
            lay.addWidget(self._spin(("asset", f), *info[2:6]), 1)
            lay.addWidget(self._key_button("asset", f))
        form.addRow(tr("大小 px", "inspector"), row)
        fields = ("color",) + assets.FIELDS[family]
        if family == "particles":                         # (the particle system's settings, in groups: no colour of its own)
            fields = assets.FIELDS[family]
        if "fill" in fields:                              # the shape's own, then fill, then outline
            own = tuple(f for f in fields if f not in assets.STROKE and f not in assets.MARKER_FIELDS and f != "color")
            fields = (own + ("fill", "fill_type", "color") + tuple(f for f in assets.STROKE if f not in ("fill", "fill_type"))
                      + tuple(f for f in assets.MARKER_FIELDS if f in fields))
        self._asset_form, self._asset_rows = form, {}
        for f in fields:
            info = assets.FIELD_INFO[f]
            if info[1] in ("path", "geo"):                # (a pen path's nodes: edited on the canvas; an imported radial gradient's shape)
                continue
            if f in assets.SECTIONS:                      # (a group of the particle system's settings starts here)
                form.addRow(section(tr(assets.SECTIONS[f], "node")))
            if info[1] == "toggle":
                box = QCheckBox(tr(info[0], "node"))
                box.clicked.connect(lambda on, f=f: self._emit_now(self.paramEdited, "asset", f, bool(on)))
                self.widgets[("asset", f)] = box
                row = self._with_key(box, "asset", f)
                form.addRow("", row)
                self._asset_rows[f] = row
            elif info[1] == "stops":
                ed = GradientEditor()
                ed.changed.connect(lambda st, f=f: self._queue("asset", f, st))
                self.widgets[("asset", f)] = ed
                form.addRow(tr(info[0], "node"), ed)
                self._asset_rows[f] = ed
            elif info[1] == "image":
                b = QPushButton(tr("選擇圖片…"))
                b.clicked.connect(lambda _=False, f=f: self._asset_image(f, ""))
                self.widgets[("asset", f)] = b
                row = self._with_key(b, "asset", f)
                row.layout().insertWidget(1, pick_button(("image",), lambda path, f=f: self._asset_image(f, path)))
                form.addRow(tr(info[0], "node"), row)
                self._asset_rows[f] = row
            elif info[1] == "color":
                label = tr("填充顏色") if f == "color" and "fill" in fields else tr(info[0], "node")
                b = QPushButton()
                b.clicked.connect(lambda _=False, f=f: self._pick_asset_color(f))
                self.widgets[("asset", f)] = b
                self._inst_menu(b, "ac:" + f)
                row = self._with_key(b, "asset", f)
                form.addRow(label, row)
                self._asset_rows[f] = row
            elif info[1] == "choice":
                box = ComboBox()
                box.setPlaceholderText("--")
                marks = f in ("stroke_start", "stroke_end")          # (箭頭端點: each choice shows its mark)
                if marks:
                    box.setIconSize(QSize(40, 16))
                for i, (name, v) in enumerate(info[2]):
                    if marks:
                        box.addItem(icons.marker_icon(v, f == "stroke_start"), tr(name, "node"), i)
                    else:
                        box.addItem(tr(name, "node"), i)
                box.activated.connect(lambda i, f=f: self._emit_now(self.paramEdited, "asset", f,
                                                                    assets.FIELD_INFO[f][2][i][1]))
                self.widgets[("asset", f)] = box
                row = self._with_key(box, "asset", f)
                form.addRow(tr(info[0], "node"), row)
                self._asset_rows[f] = row
            else:
                row = self._param_row("asset", f, info[0], *info[2:6], 1, None)
                form.addRow(tr(info[0], "node"), row)
                self._asset_rows[f] = row

    def _show_asset(self, clips, ts, easings):
        """The asset fields at the playhead (each clip at its own time), their ◆ states;
        adds the easings of keys at the playhead to `easings`."""
        for (_g, f), wid in [(k, v) for k, v in self.widgets.items()
                                if isinstance(k, tuple) and len(k) == 2 and k[0] == "asset"]:
            ps = [k["asset"].get(f) for k in clips]
            kind = assets.FIELD_INFO[f][1]
            vals = []
            for p, t in zip(ps, ts):
                v = assets.clean(f, curves.value(p, t) if p is not None else None)
                vals.append(assets.hex_of(v) if kind == "color" else
                            round(v, assets.FIELD_INFO[f][5]) if kind == "number" else v)
                if edit.key_at(p, t) is not None:
                    easings.add(edit.easing_at(p, t))
            v = vals[0] if len(set(map(str, vals))) == 1 else None
            if kind == "toggle":
                wid.blockSignals(True)
                wid.setTristate(v is None)
                wid.setCheckState(Qt.PartiallyChecked if v is None else Qt.Checked if v else Qt.Unchecked)
                wid.blockSignals(False)
            elif kind == "color":
                if v is None:
                    wid.setText("--")
                    look.set_sheet(wid, "")
                else:
                    rgb = QColor(v[:7])
                    wid.setText(v)
                    look.set_sheet(wid, f"QPushButton {{ background: {v[:7]}; color: {'#000' if rgb.lightness() > 140 else '#fff'}; }}")
            elif kind == "choice":
                opts = [x for _n, x in assets.FIELD_INFO[f][2]]
                self._set_combo(wid, opts.index(v) if v in opts else "--")
            elif kind == "stops":
                if v is not None and not wid.drag and (("asset", f) not in self.pending):
                    pre = f[:-6] if f != "stops" else ""
                    wid.set_stops([[x, assets.to_rgba(c)] for x, c in assets.stops_of(
                        assets.at(clips[0]["asset"], ts[0]), pre.rstrip("_"))])
            elif kind == "image":
                wid.setText("--" if v is None else os.path.basename(v) if v else tr("選擇圖片…"))
                wid.setToolTip(v or "")
            else:
                self._set(("asset", f), v)
            if ("key", "asset", f) in self.widgets:
                self._key_state(self.widgets[("key", "asset", f)], ps, clips, ts)
        self._asset_paint_rows(clips, ts)
        self._asset_enabled_rows(clips, ts)

    def _asset_enabled_rows(self, clips, ts):
        """A particle object: show only the settings that do something with the others' values (the filter's @enable lines)."""
        form, rows = getattr(self, "_asset_form", None), getattr(self, "_asset_rows", {})
        if form is None or clips[0]["asset"].get("family") != "particles":
            return
        q = assets.at(clips[0]["asset"], ts[0])
        for f in assets.FIELDS["particles"]:
            if f in rows:
                form.setRowVisible(rows[f], assets.pt_enabled(f, q))

    def _asset_paint_rows(self, clips, ts):
        """Show only what the chosen fill / outline type uses (a gradient: colour 2, its shape and
        angle; a picture: the file instead of the colours)."""
        form, rows = getattr(self, "_asset_form", None), getattr(self, "_asset_rows", {})
        if form is not None and "stops" in rows:                 # a gradient asset: its stops take the two colours' place
            for f in ("color", "color2"):
                if f in rows:
                    form.setRowVisible(rows[f], False)
        if form is not None and "stroke_dash" in rows:
            dashed = any(assets.clean("stroke_dash", curves.value(k["asset"].get("stroke_dash"), t)) != "solid"
                         for k, t in zip(clips, ts))
            for f in ("stroke_dash_len", "stroke_dash_gap", "stroke_dash_offset", "stroke_cap"):
                if f in rows:
                    form.setRowVisible(rows[f], dashed)
            if "stroke_line_cap" in rows:                         # (dashes have ends of their own: 虛線端點)
                form.setRowVisible(rows["stroke_line_cap"], not dashed)
        if form is not None:                                      # (an end mark's size: only when there is one)
            for end in ("start", "end"):
                if f"stroke_{end}_size" in rows:
                    on = any(assets.clean(f"stroke_{end}", curves.value(k["asset"].get(f"stroke_{end}"), t)) != "none" for k, t in zip(clips, ts))
                    form.setRowVisible(rows[f"stroke_{end}_size"], on)
        for pre in ("fill", "stroke"):
            col = "color" if pre == "fill" else "stroke_color"
            kinds = {assets.clean(pre + "_type", curves.value(k["asset"].get(pre + "_type"), t)) for k, t in zip(clips, ts)}
            grad, pic = "gradient" in kinds, "image" in kinds
            if pre + "_stops" in rows and form is not None:
                form.setRowVisible(rows[pre + "_stops"], grad)
            tex = bool(kinds & set(textures.KINDS))
            only_pic = kinds == {"image"}
            for f, shown in ((col, not (only_pic or kinds == {"gradient"})), (pre + "_color2", tex), (pre + "_gtype", grad),
                             (pre + "_angle", grad and not all(assets.clean(pre + "_gtype", curves.value(
                                 k["asset"].get(pre + "_gtype"), t)) == "radial" for k, t in zip(clips, ts))),
                             (pre + "_image", pic), (pre + "_scale", tex), (pre + "_seed", tex), (pre + "_z", tex)):
                if f in rows and form is not None:
                    form.setRowVisible(rows[f], shown)

    def _asset_image(self, f, path):
        """A picture chosen for an asset's fill / outline ("": pick a file)."""
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, tr("選一張圖片"), "",
                                                  tr("圖片 (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff *.svg)"))
            if not path:
                return
        self._emit_now(self.paramEdited, "asset", f, path.replace("\\", "/"))

    def _pick_asset_color(self, f):
        cur = self.widgets[("asset", f)].text()
        ids = list(self.clip_ids)
        col = pick_color(self, qcolor(cur), tr(assets.FIELD_INFO[f][0], "node"),
                         live=lambda c: self.liveEdited.emit(ids, "asset", f, rgba(c)),
                         cancel=self.liveCancelled.emit, anchor=self.widgets[("asset", f)])
        if col is not None:
            self._queue("asset", f, rgba(col))
            self._flush()

    def _build_params(self, form, comp, clip=None):
        """元件參數: the component's parameters as this clip's own values, each with ◆ and ↺ - first 變體 when its component
        is a variant of a set (KiaseDesign's): which one it shows, keyframed like the others (held)."""
        form.addRow(section(tr("元件參數")))
        choices = components.variant_choices(clip) if clip is not None else []
        if choices:
            w = ComboBox()
            for name, kid in choices:
                w.addItem(name, kid)
            w.activated.connect(lambda i, w=w: self._emit_now(self.paramEdited, "params", components.VARIANT, w.itemData(i)))
            self.widgets[("params", components.VARIANT)] = w
            row = self._with_key(w, "params", components.VARIANT)
            reset = QPushButton("↺")
            reset.setFixedWidth(26)
            reset.setToolTip(tr("回到片段本身的元件（不再切換變體）"))
            reset.clicked.connect(lambda _=False: self._emit_now(self.paramReset, [components.VARIANT]))
            self.widgets[("reset", components.VARIANT)] = reset
            row.layout().addWidget(reset)
            form.addRow(tr("變體"), row)
        if not components.params(comp):
            return
        for p in components.params(comp):
            pid, kind = p["id"], p["kind"]
            if kind == "text":
                w = QPlainTextEdit()
                w.setFixedHeight(54)
                w.textChanged.connect(lambda w=w, pid=pid: self._queue("params", pid, w.toPlainText()))
            elif kind == "number":
                w = self._spin(("params", pid), -1000.0, 1000.0, 0.1, 3)
            elif kind == "color":
                w = QPushButton()
                w.clicked.connect(lambda _=False, p=p: self._pick_param_color(p))
            elif kind == "image":
                w = ComboBox()
                w.setPlaceholderText("--")
                for path, name in self.images:
                    w.addItem(name, path)
                w.addItem(tr("瀏覽…"), "")
                w.activated.connect(lambda i, w=w, pid=pid: self._param_image(pid, w.itemData(i)))
                w.setToolTip(tr("選一張圖片，或把素材或圖片檔拖進來"))
                PictureDrop(w, lambda md: self.picture_of(md), lambda path, pid=pid: self._param_image(pid, path))
            else:
                w = QCheckBox(tr("顯示"))
                w.clicked.connect(lambda on, pid=pid: self._emit_now(self.paramEdited, "params", pid, bool(on)))
            self.widgets[("params", pid)] = w
            if kind != "number":                         # (a number's menu is its field's: _spin_menu)
                self._inst_menu(w, f"{components.INST}{kind}:{pid}")
            row = self._with_key(w, "params", pid)
            if kind == "image":
                row.layout().insertWidget(1, pick_button(("image",), lambda path, pid=pid: self._param_image(pid, path)))
            reset = QPushButton("↺")
            reset.setFixedWidth(26)
            reset.setToolTip(tr("回到元件本身的值（這個片段不再自己設定）"))
            reset.clicked.connect(lambda _=False, pid=pid: self._emit_now(self.paramReset, [pid]))
            self.widgets[("reset", pid)] = reset
            row.layout().addWidget(reset)
            form.addRow(p["name"], row)
            if kind == "image":                          # where the picture sits in its layer
                self._rows(form, "place:" + pid, PLACE_ROWS, (("cx", "cy", N_("　位置")), ("w", "h", N_("　大小"))))
                place = QPushButton(tr("編輯位置"))
                place.setCheckable(True)
                place.setChecked(self.place_edit == pid)
                place.setToolTip(tr("在預覽畫面上拖曳這張圖片：中間移動、方塊調大小（Shift：不保持比例）"))
                place.toggled.connect(lambda on, pid=pid: self.set_place_edit(pid if on else None))
                self.widgets[("place_edit", pid)] = place
                form.addRow("", place)

    def _show_params(self, clips, ts, easings):
        """The parameters' values at the playhead (each clip at its own time), their ◆ and
        whether a clip sets them itself (↺ lit)."""
        wid = self.widgets.get(("params", components.VARIANT))
        if wid is not None:
            vals = []
            for k, t in zip(clips, ts):
                q = (k.get("params") or {}).get(components.VARIANT)
                if edit.key_at(q, t) is not None:
                    easings.add(edit.easing_at(q, t))
                vals.append(k.get("compound_id") if q is None else curves.value(q, t))
            wid.blockSignals(True)
            wid.setCurrentIndex(wid.findData(vals[0]) if len(set(vals)) == 1 else -1)
            wid.blockSignals(False)
            own = self.widgets.get(("reset", components.VARIANT))
            if own is not None:
                own.setEnabled(any(components.VARIANT in (k.get("params") or {}) for k in clips))
        for p in components.params(components.of_clip(clips[0])):
            wid = self.widgets.get(("params", p["id"]))
            if wid is None:
                continue
            ps = [(k.get("params") or {}).get(p["id"]) for k in clips]
            vals = [components.value(k, p, t) for k, t in zip(clips, ts)]
            for q, t in zip(ps, ts):
                if edit.key_at(q, t) is not None:
                    easings.add(edit.easing_at(q, t))
            v = vals[0] if len({repr(x) for x in vals}) == 1 else None
            kind = p["kind"]
            if kind == "number":
                self._set(("params", p["id"]), None if v is None else round(float(v), 3))
            elif kind == "text":
                wid.setPlaceholderText("--" if v is None else "")
                if wid.toPlainText() != (v or "") and not wid.hasFocus():
                    wid.blockSignals(True)
                    wid.setPlainText(v or "")
                    wid.blockSignals(False)
            elif kind == "color":
                if v is None:
                    wid.setText("--")
                    look.set_sheet(wid, "")
                else:
                    hx = assets.hex_of(v)
                    wid.setText(hx)
                    look.set_sheet(wid, f"QPushButton {{ background: {hx[:7]}; color: {'#000' if QColor(hx[:7]).lightness() > 140 else '#fff'}; }}")
            elif kind == "image":
                i = wid.findData(v) if v else -1
                if i < 0 and v:                          # a picture that is not in the media library
                    wid.insertItem(0, os.path.basename(v), v)
                    i = 0
                wid.blockSignals(True)
                wid.setCurrentIndex(i)
                wid.blockSignals(False)
            else:
                wid.blockSignals(True)
                wid.setTristate(v is None)
                wid.setCheckState(Qt.PartiallyChecked if v is None else Qt.Checked if v else Qt.Unchecked)
                wid.blockSignals(False)
            own = any(q is not None for q in ps)
            if kind == "image":
                g = "place:" + p["id"]
                for r in PLACE_ROWS:
                    stored = [((k.get("places") or {}).get(p["id"]) or {}).get(r[0]) for k in clips]
                    vals = {round(curves.value(q if q is not None else r[7], t), r[5]) for q, t in zip(stored, ts)}
                    self._set((g, r[0]), vals.pop() if len(vals) == 1 else None)
                    self._key_state(self.widgets[("key", g, r[0])], stored, clips, ts)
                    for q, t in zip(stored, ts):
                        if edit.key_at(q, t) is not None:
                            easings.add(edit.easing_at(q, t))
                own = own or any((k.get("places") or {}).get(p["id"]) for k in clips)
            reset = self.widgets[("reset", p["id"])]
            reset.setEnabled(own)
            look.set_sheet(reset, f"color: {theme.hex('info')};" if own else "")
            self._key_state(self.widgets[("key", "params", p["id"])], ps, clips, ts)

    def _mask_kind_chosen(self, kind):
        if kind is not None and len(self.clip_ids) == 1:  # a new mask: straight to placing it on the preview
            self.mask_edit = True
        elif kind is None:
            self.set_mask_edit(False)
        self._emit_now(self.maskKindChosen, kind)
        self.maskEditChanged.emit()

    def set_mask_edit(self, on):
        """編輯遮罩: the preview edits the clip's own mask (True) or the clip (False)."""
        on = bool(on)
        if on == self.mask_edit:
            return
        self.mask_edit = on
        b = self.widgets.get("mask_edit")
        if b is not None:
            b.blockSignals(True)
            b.setChecked(on)
            b.blockSignals(False)
        self.maskEditChanged.emit()

    def set_place_edit(self, pid):
        """Place the picture of image parameter pid on the preview (None: not)."""
        if pid == self.place_edit:
            return
        self.place_edit = pid
        for key, b in self.widgets.items():
            if isinstance(key, tuple) and key[0] == "place_edit":
                b.blockSignals(True)
                b.setChecked(key[1] == pid)
                b.blockSignals(False)
        self.placeEditChanged.emit()

    def _pick_param_color(self, p):
        cur = self.widgets[("params", p["id"])].text()
        ids, pid = list(self.clip_ids), p["id"]
        col = pick_color(self, qcolor(cur), p["name"],
                         live=lambda c: self.liveEdited.emit(ids, "params", pid, rgba(c)),
                         cancel=self.liveCancelled.emit, anchor=self.widgets[("params", p["id"])])
        if col is not None:
            self._queue("params", pid, rgba(col))
            self._flush()

    def _param_image(self, pid, path):
        """A picture chosen for an image parameter ("": pick a file)."""
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, tr("選一張圖片"), "",
                                                  tr("圖片 (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff *.svg)"))
            if not path:
                self._rebuild()                          # (the form shows what is set again)
                return
            path = path.replace("\\", "/")
        self._emit_now(self.paramEdited, "params", pid, path)

    def _key_button(self, group, key):
        b = key_button(lambda: self._emit_now(self.keyToggled, group, key))
        self.widgets[("key", group, key)] = b
        return b

    def _let_go(self):
        """The form is kept for other clips: a field being typed in lets go (as a new form's
        would), so it shows their values rather than keeping the text typed for the last ones."""
        f = QApplication.focusWidget()
        if f is not None and self.body.isAncestorOf(f):
            f.clearFocus()

    # -- refresh --------------------------------------------------------------------------------
    def show_clip(self, c, t_us, fps):
        self.show_clips([c] if c else [], t_us, fps)

    def show_clips(self, clips, t_us, fps, times=None):
        """Show the selected clips (the first is the primary one); t_us is the playhead time,
        times each clip's own time its values and ◆ are shown at (default: the playhead's
        place in it; 批量 gives clips the playhead is not over the main clip's)."""
        c = common(clips)
        self.fps = fps or self.fps
        streams = sound_streams(clips)
        # what the form is built from (not which clips: the form is kept for alike ones)
        shape = None if c is None else (len(clips) > 1, c["type"], bool(c.get("text")), c.get("transform") is not None,
                                         bool((c.get("text") or {}).get("on_path")), bool((c.get("transform") or {}).get("path_id")),
                                         textanim.count(c.get("text") or {}),
                                         bool(c.get("timed", c["type"] in edit.TIMED and not project.is_static(c))),
                                         tuple(streams), kind_tag(c.get("mask")), "volume" in c,
                                         all(k.get("speed_curve") for k in clips),
                                         tuple((v["name"], v["kind"], v.get("decimals"), v.get("format"), v.get("source"))
                                               for v in textvars.variables(c.get("text") or {})),
                                         (c.get("asset") or {}).get("family"), (c.get("viz") or {}).get("kind"), bool(c.get("obs")), mesh3d.primitive(c),
                                         (c.get("light") or {}).get("kind"),
                                         bool((c.get("camera") or {}).get("look_at")),          # (looking at an object: no target rows)
                                         (c.get("mask") or {}).get("compound_id"),
                                         bool((c.get("mask") or {}).get("video")),
                                         tuple((p["id"], p["kind"], p["name"]) for p in
                                               components.params(components.of_clip(c))))
        kinds = {project.shadow_kind(k) for k in clips if k.get("text")}
        self.shadow_shown = kinds.pop() if len(kinds) == 1 else "both"
        shape = shape and shape + (self.shadow_shown if c.get("text") else "",)
        # 效果穿透: compound clips with something inside that works on what is under it
        through = bool(clips) and all(k["type"] == "compound" for k in clips) and any(
            k.get("fx_through") or project.backdrop_inside(k.get("compound")) for k in clips)
        shape = shape and shape + (through, bool(c and self.scene_check and self.scene_check(c)),
                                   self.layout_control.shape(clips) if self.layout_control is not None else None,
                                   self.fields_control is not None and self.fields_control.shape(clips),
                                   bool(clips) and all(layoutrun.relative(k) for k in clips))          # (the last one: _build)
        ids = [k["id"] for k in clips]
        if shape != self.shape or ids != self.clip_ids:
            self._flush()                                # (to the clips it was typed for)
            if shape == self.shape:
                self._let_go()
            self.clip_ids = ids
        if shape != self.shape:
            self.shape = shape
            self.streams = streams
            self.curve_rows = bool(clips) and all(k.get("speed_curve") for k in clips)
            self.through_row = through
            self._put_form(self._form_key(shape, clips, c), c)
        if self.mask_edit and (len(clips) != 1 or c["type"] not in edit.MASKABLE or ids != getattr(self, "_mask_edit_ids", ids)):
            self.set_mask_edit(False)                    # (another clip picked, or several)
        self._mask_edit_ids = ids
        if self.place_edit and not (c is not None and components.of_clip(c) is not None and
                                    (components.param(components.of_clip(c), self.place_edit) or {}).get("kind") == "image"):
            self.set_place_edit(None)                    # (that picture is not in the selection now)
        if c is None:
            return
        w = self.widgets
        ts = list(times) if times else [edit.time_in(t_us, k["start_us"], self.fps) for k in clips]
        names = {"image": tr("圖片"), "video": tr("影片"), "audio": tr("音訊"), "text": tr("文字"), "compound": tr("複合片段"), "group": tr("群組"),
                 "filter": tr("效果片段")}
        kinds = sorted({(tr("靜態元件") if project.is_static(k) else tr("元件")) if components.of_clip(k) else
                        tr("靜態片段") if project.is_static(k) else
                        names.get(k["type"], k["type"]) for k in clips})
        same = lambda vals: len(set(vals)) == 1
        if "類型" in w:
            w["類型"].setText(kinds[0] if len(clips) == 1 else tr("{n} 個片段（{kinds}）").format(n=len(clips), kinds=tr("、").join(kinds)))
            starts = [timecode(k["start_us"], fps) for k in clips]
            w["開始"].setText(starts[0] if same(starts) else "--")
            lens = [tr("{s} 秒").format(s=f"{k['duration_us'] / US:.2f}") for k in clips]
            w["長度"].setText(lens[0] if same(lens) else "--")
        if "content" in w:
            contents = [k["text"]["content"] for k in clips]
            text = contents[0] if same(contents) else ""
            fonts = {fontlib.resolve(curves.value(k["text"].get("font_path"), t))   # (its stand-in here)
                     for k, t in zip(clips, ts)}
            self._show_font(fonts.pop() if len(fonts) == 1 else "--")
            self._key_state(w[("key", "text", "font_path")], [k["text"].get("font_path") for k in clips], clips, ts)
            aligns = {curves.value(k["text"].get("align", "center"), t) for k, t in zip(clips, ts)}
            for _n, a in ALIGN_NAMES:
                b = w[("align", a)]
                b.blockSignals(True)
                b.setChecked(aligns == {a})
                b.blockSignals(False)
            self._key_state(w[("key", "text", "align")], [k["text"].get("align", "center") for k in clips], clips, ts)
            valigns = {curves.value(k["text"].get("valign", "top"), t) for k, t in zip(clips, ts)}
            modes = {edit.text_box_mode(k["text"]) for k in clips}
            for name, a in [(n, ("valign", v)) for n, v in VALIGN_NAMES] + [(n, ("box_mode", v)) for n, v, _t in BOX_NAMES]:
                b = w[a]
                b.blockSignals(True)
                b.setChecked((valigns if a[0] == "valign" else modes) == {a[1]})
                b.blockSignals(False)
            self._key_state(w[("key", "text", "valign")], [k["text"].get("valign", "top") for k in clips], clips, ts)
            if self.text_nodes is not None:
                self.text_nodes.show(clips)
            if w["content"].toPlainText() != text and not w["content"].hasFocus():
                w["content"].blockSignals(True)
                w["content"].setPlainText(text)
                w["content"].blockSignals(False)
            self._show_text_color("color",
                                  [curves.value(k["text"].get("color", [1, 1, 1]), t) for k, t in zip(clips, ts)],
                                  clips, ts)
            for key, default in (("fill", True), ("italic_each", True), ("ellipsis", True), *[(k, False) for k, _l, _t in TEXT_SWITCHES], *[(textanim.key(n, f), False) for n in range(1, textanim.SLOTS + 1) for f in ("on", "random")], ("stroke_on", False), ("shadow_on", False), ("bg_on", False)):
                if key not in w:                                 # (an animator that is not made)
                    continue
                values = [curves.value(k["text"].get(key, default), t) for k, t in zip(clips, ts)]
                box = w[key]
                box.blockSignals(True)
                mixed = any(value != values[0] for value in values[1:])
                box.setTristate(mixed)
                box.setCheckState(Qt.PartiallyChecked if mixed else Qt.Checked if values[0] else Qt.Unchecked)
                box.blockSignals(False)
                self._key_state(w[("key", "text", key)], [k["text"].get(key, default) for k in clips], clips, ts)
            self._show_text_color("stroke_color",
                                  [curves.value(k["text"].get("stroke_color", [0, 0, 0]), t) for k, t in zip(clips, ts)],
                                  clips, ts)
            self._show_borders([k["text"].get("borders") for k in clips])
            self._show_text_paint(clips, ts)
            for key in [k for k in ("shadow_color", "bg_color") if k in w]:
                self._show_text_color(key, [curves.value(k["text"].get(key, textlayout.DECOR[key]), t)
                                            for k, t in zip(clips, ts)], clips, ts)
            stroke_aligns = {curves.value(k["text"].get("stroke_align", "inside"), t) for k, t in zip(clips, ts)}
            self._set_combo(w["stroke_align"], stroke_aligns.pop() if len(stroke_aligns) == 1 else "--")
            self._key_state(w[("key", "text", "stroke_align")],
                            [k["text"].get("stroke_align", "inside") for k in clips], clips, ts)
            dashed = False
            for key in ("stroke_dash", "stroke_cap", "stroke_join", "text_case", "script", *textanim.CHOICE_KEYS):
                if key not in w:
                    continue
                got = {curves.value(k["text"].get(key, textlayout.DECOR[key]), t) for k, t in zip(clips, ts)}
                dashed = dashed or (key == "stroke_dash" and got != {"solid"})
                self._set_combo(w[key], got.pop() if len(got) == 1 else "--")
                self._key_state(w[("key", "text", key)],
                                [k["text"].get(key, textlayout.DECOR[key]) for k in clips], clips, ts)
            for row in self._dash_rows:
                self._dash_form.setRowVisible(row, dashed)
        easings = set()
        self.pk = {}
        self.pk_text = bool(clips) and clips[0].get("type") == "text"
        if self.pivot_units is not None and c.get("transform") is not None:
            try:
                ux, uy = self.pivot_units(clips[0], ts[0])
                self.pk = {"pivot_x": ux, "pivot_y": uy, "anchor_x": ux, "anchor_y": uy}
            except Exception:
                self.pk = {}
        for name, (group, key) in SWITCH_BOXES.items():         # (each clip's at its own time)
            if name in w and ("key", group, key) in w:
                self._show_switch(w[name], group, key, clips, ts)
        if self.layout_control is not None:
            self.layout_control.show(clips)
        if self.fields_control is not None:
            self.fields_control.show(clips)
        if "parent" in w and not w["parent"].view().isVisible():
            self._fill_parents(w["parent"], clips)
        if "light_shadow" in w:
            for key in ("darkness", "softness"):
                if ("light", key) in w:
                    w[("light", key)].setEnabled(any(curves.on((k.get("light") or {}).get("shadow")) for k in clips))
        if "light_color" in w:
            stored = [(k.get("light") or {}).get("color") or [1.0, 1.0, 1.0] for k in clips]
            held = {QColor.fromRgbF(*(min(1.0, max(0.0, x)) for x in curves.value(v, t)[:3])).name() for v, t in zip(stored, ts)}
            self._key_state(w[("key", "light", "color")], stored, clips, ts)
            button = w["light_color"]
            button.setText(held.pop() if len(held) == 1 else "--")
            button.setStyleSheet(f"background: {button.text()}; color: #101010;" if button.text() != "--" else "")
        if "solid_surface" in w:
            held = {(k.get("solid") or {}).get("surface") or "" for k in clips}
            button = w["solid_surface"]
            only = held.pop() if len(held) == 1 else None
            button.setText("--" if only is None else os.path.basename(only) if only else tr("選擇圖片或影片…"))
            w["solid_surface_clear"].setEnabled(only != "")
        if "solid_advanced" in w:
            for key in ("metallic", "roughness"):                   # (only the advanced lighting has a material)
                if ("solid", key) in w:
                    w[("solid", key)].setEnabled(any(curves.on((k.get("solid") or {}).get("advanced")) for k in clips))
        for group, rows in PARAMS.items():
            if group not in self.groups or (c if group == "clip" else c.get(group)) is None and group not in ("camera", "solid", "light"):
                continue
            for key, _l, _lo, _hi, _st, dec, factor, default in rows:
                if (group, key) not in w:
                    continue
                hs = [k if group == "clip" else k.get(group) or {} if group in ("camera", "solid", "light") else k[group] for k in clips]
                if (group, key) == ("transform", "scale_y"):            # absent: follows X
                    ps = [h.get("scale_y", h.get("scale", default)) for h in hs]
                else:
                    ps = [h.get(key, default) for h in hs]
                vals = [round(curves.value(p, t) * factor * self._unit((group, key)), dec) for p, t in zip(ps, ts)]
                self._set((group, key), vals[0] if same(vals) else None)
                for p, t in zip(ps, ts):
                    if edit.key_at(p, t) is not None:
                        easings.add(edit.easing_at(p, t))
                self._key_state(w[("key", group, key)], ps, clips, ts)
        for v in textvars.variables((clips[0].get("text") or {}) if len(clips) == 1 else {}):
            box = w.get(("tvar:" + v["name"], "value"))          # 文字變數: each value at the playhead
            if box is None:
                continue
            val = curves.value(v.get("value", textvars.default_value(v["kind"])), ts[0])
            if isinstance(box, QLineEdit):
                if not box.hasFocus():
                    box.setText(textvars.hex_of(val) if v["kind"] == "color" else str(val))
            else:
                self._set(("tvar:" + v["name"], "value"), val)
            self._key_state(w[("key", "tvar:" + v["name"], "value")], [v.get("value")], clips[:1], ts[:1])
        if "bg_pad_all" in w:                                    # the four paddings, when they are alike
            vals = {round(curves.value(k["text"].get(f"bg_pad_{s}", textlayout.DECOR["bg_pad"]), t), 1)
                    for k, t in zip(clips, ts) for s in textlayout.PADS}
            self._set("bg_pad_all", vals.pop() if len(vals) == 1 else None)
        if "radius_all" in w:                                    # the four corners, when they are alike
            vals = {round(curves.value(k["transform"].get(r, 0.0), t), 1)
                    for k, t in zip(clips, ts) for r in project.CORNERS}
            self._set("radius_all", vals.pop() if len(vals) == 1 else None)
        if "radius_link" in w:
            w["radius_link"].blockSignals(True)
            w["radius_link"].setChecked(all(edit.radius_linked(k["transform"]) for k in clips))
            w["radius_link"].blockSignals(False)
        if "clip_shadow_on" in w:
            values = [curves.value(k["transform"].get("shadow_on", False), t) for k, t in zip(clips, ts)]
            box = w["clip_shadow_on"]
            box.blockSignals(True)
            mixed = any(v != values[0] for v in values[1:])
            box.setTristate(mixed)
            box.setCheckState(Qt.PartiallyChecked if mixed else Qt.Checked if values[0] else Qt.Unchecked)
            box.blockSignals(False)
            self._key_state(w[("key", "transform", "shadow_on")], [k["transform"].get("shadow_on", False) for k in clips], clips, ts)
            cols = [tuple(int(round(min(1, max(0, v)) * 255)) for v in curves.value(k["transform"].get("shadow_color", [0, 0, 0]), t)[:3])
                    for k, t in zip(clips, ts)]
            button = w["clip_shadow_color"]
            if all(c == cols[0] for c in cols[1:]):
                r, g, b = cols[0]
                button.setText(f"#{r:02x}{g:02x}{b:02x}")
                look.set_sheet(button, f"background: rgb({r},{g},{b}); color: {'#000' if r + g + b > 380 else '#fff'};")
            else:
                button.setText("--")
                look.set_sheet(button, "")
            self._key_state(w[("key", "transform", "shadow_color")], [k["transform"].get("shadow_color") for k in clips], clips, ts)
        if "path_style" in w:                                    # 文字沿路徑
            for key in PATH_NAMES:
                stored = [k["text"].get(key) or textlayout.PATH[key] for k in clips]
                values = {curves.value(v, t) for v, t in zip(stored, ts)}
                self._set_combo(w[key], values.pop() if len(values) == 1 else "--")
                self._key_state(w[("key", "text", key)], stored, clips, ts)
            self._show_switch(w["path_reverse_text"], "text", "path_reverse", clips, ts)
            styles = {curves.value(k["text"].get("path_style"), t) or "rotate" for k, t in zip(clips, ts)}
            fits = {curves.value(k["text"].get("path_fit"), t) or "none" for k, t in zip(clips, ts)}
            if ("text", "path_angle") in w:
                w[("text", "path_angle")].setEnabled(styles != {"bend"})
            for key in ("path_margin_a", "path_margin_b"):
                if ("text", key) in w:
                    w[("text", key)].setEnabled(fits != {"none"})
            w["path_overflow"].setEnabled(fits != {"repeat"})
        if "look_at" in w:
            aims = {(k.get("camera") or {}).get("look_at") for k in clips}
            box = w["look_at"]
            box.blockSignals(True)
            want = aims.pop() if len(aims) == 1 else None
            at = box.findData(want)
            if want and at < 0:
                box.addItem(tr("（找不到）"), want)
                at = box.count() - 1
            box.setCurrentIndex(max(0, at))
            box.blockSignals(False)
        if "path_id" in w:
            ids = {(k["text"].get("on_path") if k["type"] == "text" else (k["transform"] or {}).get("path_id")) for k in clips}
            box = w["path_id"]
            box.blockSignals(True)
            if not box.view().isVisible():
                self._fill_paths(box)
            want = ids.pop() if len(ids) == 1 else None
            at = box.findData(want)
            if want and at < 0:                                  # (a path that is no longer there)
                box.addItem(tr("（找不到）"), want)
                at = box.count() - 1
            box.setCurrentIndex(max(0, at))
            box.blockSignals(False)
        if ("mask", "size_link") in w:
            w[("mask", "size_link")].blockSignals(True)
            w[("mask", "size_link")].setChecked(all(edit.mask_linked(k.get("mask")) for k in clips))
            w[("mask", "size_link")].blockSignals(False)
        if "scale_link" in w:
            w["scale_link"].blockSignals(True)
            w["scale_link"].setChecked(all(edit.linked(k["transform"]) for k in clips))
            w["scale_link"].blockSignals(False)
        if ("asset", "w") in w:
            self._show_asset(clips, ts, easings)
        self._mark_bound(clips)
        self._mark_links(clips)
        if ("viz", "kind") in w and clips[0].get("viz"):
            self._show_viz(clips[0])
        if "obs" in w and clips[0].get("obs"):
            self._obs_now = clips[0]["obs"]
            if not w["obs"].view().isVisible():
                self._fill_obs(w["obs"])
        if any(isinstance(k, tuple) and k[0] == "reset" for k in w):
            self._show_params(clips, ts, easings)
        if "speed" in w:
            self._show_time(clips, ts)
        if "audio_stream" in w:
            now = {build.audio_stream(k) for k in clips}
            self._set_combo(w["audio_stream"], now.pop() if len(now) == 1 else "--")
        if "group_anchor" in w:
            vals = {project.group_anchor(k) for k in clips}
            w["group_anchor"].blockSignals(True)
            w["group_anchor"].setTristate(len(vals) > 1)
            w["group_anchor"].setCheckState(Qt.PartiallyChecked if len(vals) > 1 else Qt.Checked if vals.pop() else Qt.Unchecked)
            w["group_anchor"].blockSignals(False)
        if "group_matte" in w:
            on = any(project.group_matte(k).get("on") for k in clips)
            for row in self._group_rows:
                self._group_form.setRowVisible(row, on)
        if "mask_on" in w and ("key", "mask", "enabled") not in w:       # (no mask yet, in one of them at least)
            on = {bool(project.active_mask(k)) and curves.on(k["mask"].get("enabled", True), t) for k, t in zip(clips, ts)}
            self._set_check(w["mask_on"], on)
        if "normalize_on" in w:
            targets = {k.get("normalize") for k in clips}
            w["normalize_on"].setTristate(len({t is None for t in targets}) > 1)
            w["normalize_on"].setCheckState(Qt.PartiallyChecked if len({t is None for t in targets}) > 1 else
                                            Qt.Unchecked if None in targets else Qt.Checked)
            known = sorted(t for t in targets if t is not None)
            modes = {normalize.mode(k) for k in clips if k.get("normalize") is not None}
            lufs = modes == {"lufs"}
            w["normalize_db"].blockSignals(True)
            w["normalize_db"].setValue(known[0] if known else normalize.TARGET_DB)
            w["normalize_db"].setSuffix(" LUFS" if lufs else " dB")
            w["normalize_db"].setToolTip(tr("目標響度（LUFS）") if lufs else tr("目標峰值（dBFS）"))
            w["normalize_db"].blockSignals(False)
            w["normalize_db"].setEnabled(bool(known))
            w["normalize_mode"].blockSignals(True)
            w["normalize_mode"].setCurrentIndex(1 if lufs else 0)
            w["normalize_mode"].blockSignals(False)
            w["normalize_mode"].setEnabled(bool(known))
        if "channels" in w:
            now = {soundfx.channels_of(k) for k in clips}
            self._set_combo(w["channels"], now.pop() if len(now) == 1 else "--")
        if "clip_eq" in w:
            eqs = [soundfx.clip_eq(k) for k in clips]             # (as each is at the playhead)
            ons = {e is not None and curves.on(e.get("enabled", True), t) for e, t in zip(eqs, ts)}
            w["clip_eq"].set_state(ons.pop() if len(ons) == 1 else None,
                                   {k: curves.value(v, ts[0]) for k, v in ((eqs[0] or {}).get("params") or {}).items()})
        if "static_live" in w:
            w["static_live"].blockSignals(True)
            w["static_live"].setChecked(all(bool(k.get("static_live")) for k in clips))
            w["static_live"].blockSignals(False)
        if "blend" in w:
            modes = {curves.value(k.get("blend", "normal"), t) for k, t in zip(clips, ts)}
            self._set_combo(w["blend"], modes.pop() if len(modes) == 1 else "--")
            self._key_state(w[("key", "clip", "blend")], [k.get("blend", "normal") for k in clips], clips, ts)
        if "mask_kind" in w:
            kinds = {curves.value((k.get("mask") or {}).get("kind"), t) for k, t in zip(clips, ts)}
            self._set_combo(w["mask_kind"], kinds.pop() if len(kinds) == 1 else "--")
            if ("key", "mask", "kind") in w:
                self._key_state(w[("key", "mask", "kind")], [k["mask"].get("kind") for k in clips], clips, ts)
        for key, field in (("mask_compound", "compound_id"), ("mask_image", "image"), ("mask_video", "video"),
                           ("mask_track", "track_id")):
            if key in w:
                vals = {(k.get("mask") or {}).get(field) for k in clips}
                self._set_combo(w[key], vals.pop() if len(vals) == 1 else "--")
        if "mask_matte" in w:
            stored = [(k.get("mask") or {}).get("matte", "alpha") for k in clips]
            vals = {curves.value(v, t) for v, t in zip(stored, ts)}
            self._set_combo(w["mask_matte"], vals.pop() if len(vals) == 1 else "--")
            self._key_state(w[("key", "mask", "matte")], stored, clips, ts)
        if "mask_invert" in w:
            inv = {bool(curves.value(k["mask"].get("invert", False), t)) for k, t in zip(clips, ts)}
            w["mask_invert"].blockSignals(True)
            w["mask_invert"].setCheckState(Qt.PartiallyChecked if len(inv) > 1 else
                                           (Qt.Checked if inv.pop() else Qt.Unchecked))
            w["mask_invert"].blockSignals(False)
            self._key_state(w[("key", "mask", "invert")], [k["mask"].get("invert", False) for k in clips], clips, ts)
        easings.discard(None)
        if "easing" not in w:
            return
        ease = w["easing"]
        ease.setEnabled(bool(easings))
        self._set_combo(ease, easings.pop() if len(easings) == 1 else (None if not easings else "custom"))

    @staticmethod
    def _key_state(btn, ps, clips, ts):
        """A filled ◆ when every clip has a keyframe at the playhead, half filled when some do
        (amber), else one with ＋ (darker amber when the value is animated)."""
        on = [edit.key_at(p, t) is not None for p, t in zip(ps, ts)]
        state = "on" if all(on) else "some" if any(on) else "off"
        color = KEY_ON if any(on) else KEY_ANIMATED if any(curves.is_animated(p) for p in ps) else icons.INK
        btn.setIcon(icons.key_icon(state, color))
        btn.setProperty("key", state)
        btn.setEnabled(any(0 <= t <= k["duration_us"] for k, t in zip(clips, ts)))

    @staticmethod
    def _set_check(box, values):
        """A check box (or a pressed button) showing the set of what the clips have: half ticked when they are not alike."""
        box.blockSignals(True)
        if isinstance(box, QCheckBox):
            box.setTristate(len(values) > 1)
            box.setCheckState(Qt.PartiallyChecked if len(values) > 1 else Qt.Checked if all(values) else Qt.Unchecked)
        else:
            box.setChecked(all(values))
        box.blockSignals(False)

    def _show_switch(self, box, group, key, clips, ts):
        """Switch group / key of the clips (edit.SWITCHES, or a text's own) in its box, with its ◆."""
        stored = [k["text"].get(key, False) if group == "text" else edit.switch_param(k, group, key) for k in clips]
        self._set_check(box, {curves.on(v, t) for v, t in zip(stored, ts)})
        self._key_state(self.widgets[("key", group, key)], stored, clips, ts)

    @staticmethod
    def _set_combo(combo, data):
        combo.blockSignals(True)
        i = combo.findData(data)
        combo.setCurrentIndex(-1 if data == "--" or i < 0 else i)   # -1 shows the placeholder
        combo.blockSignals(False)

    def _set(self, key, value):
        s = self.widgets.get(key)
        if s is None or (s.hasFocus() and key in self.pending):
            return
        if s.hasFocus() and s.mixed and value is None:
            return                                       # the user may be typing over "--"
        s.show_mixed() if value is None else s.show_value(value)

    # -- edits ----------------------------------------------------------------------------------
    def _words_moved(self):
        if self.words_caret is not None and shiboken6.isValid(self.words_caret) and not self.words_caret.box.hasFocus() \
                and ("text", "content") in self.pending and QApplication.activePopupWidget() is None:
            self._flush()                                    # (left: the words are the clip's at once)
        self.typingChanged.emit()

    def typed_words(self):
        """(clip id, None, words, caret state) while words are typed in 內容, else None."""
        c = self.words_caret
        if c is None or not shiboken6.isValid(c) or len(self.clip_ids) != 1 or not c.box.hasFocus():
            return None
        return (self.clip_ids[0], None) + c.state()

    def _queue(self, group, key, value):
        self.pending[(group, key)] = value
        self.timer.start()
        if self.clip_ids and (group, key) != ("text", "content"):
            self.liveEdited.emit(list(self.clip_ids), group.rstrip("*"), key, value)   # shown in the preview now

    def show_live(self, clip_id, group, values):
        """The numbers of a drag on the canvas, while it goes on (not an edit yet)."""
        if group == "viz":                                 # (dragging an Audio Visualizer's size)
            for key, v in values.items():
                s = self.widgets.get(("viz", key))
                if self.clip_ids == [clip_id] and s is not None and not s.hasFocus():
                    s.show_value(round(v))
            return
        if self.clip_ids != [clip_id] or group not in self.groups and not group.startswith("place:"):
            return
        if group.startswith("place:"):
            rows = {r[0]: r for r in PLACE_ROWS}
        elif group == "asset":                             # (dragging an asset's size)
            rows = {f: (f, None, None, None, None, i[5], 1) for f, i in assets.FIELD_INFO.items() if i[1] == "number"}
        else:
            rows = {r[0]: r for r in PARAMS.get(group, ())}
        for key, v in values.items():
            r = rows.get(key)
            s = self.widgets.get((group, key))
            if r is not None and s is not None and not s.hasFocus():
                s.show_value(round(v * r[6] * self._sent_unit((group, key)), r[5]))

    def show_live_time(self, clip_id, start_us, duration_us, fps):
        """Start / length of a clip being dragged or trimmed on the timeline."""
        w = self.widgets
        if self.clip_ids == [clip_id] and "開始" in w:
            w["開始"].setText(timecode(start_us, fps))
            w["長度"].setText(tr("{s} 秒").format(s=f"{duration_us / US:.2f}"))

    def _emit_now(self, signal, *args):
        self._flush()
        if self.clip_ids:
            signal.emit(list(self.clip_ids), *args)

    # -- 更多外框: the outlines of a text after the first (textlayout.BORDER_DEFAULTS), each a block of its own ---------
    def _build_borders(self, form):
        form.addRow(section(tr("更多外框")))
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.borders_list = QVBoxLayout()
        self.borders_list.setSpacing(6)
        lay.addLayout(self.borders_list)
        add = QPushButton(tr("＋ 新增外框"))
        add.setToolTip(tr("在上面的外框後面再加一條外框（越上面的越在前面）"))
        add.clicked.connect(self._border_add)
        self.widgets["borders_add"] = add
        lay.addWidget(add)
        self.borders_now = []                    # (what the panel shows: the list of the selected texts when they all have the same one)
        self.borders_shown = None
        form.addRow(box)

    def _show_borders(self, values):
        vals = [textlayout.clean_borders(v) for v in values]
        mixed = any(v != vals[0] for v in vals[1:])
        shown = None if mixed else vals[0]
        key = "mixed" if mixed else repr(shown)
        self.widgets["borders_add"].setEnabled(not mixed and len(shown) < textlayout.MAX_BORDERS)
        if key == self.borders_shown:
            return
        self.borders_shown = key
        self.borders_now = shown or []
        while self.borders_list.count():
            item = self.borders_list.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        if mixed:
            note = QLabel(tr("選到的文字，更多外框不一樣"))
            note.setStyleSheet(f"color: {theme.hex('text_muted')};")
            self.borders_list.addWidget(note)
            return
        for i, b in enumerate(shown):
            self.borders_list.addWidget(self._border_block(i, b, len(shown)))

    def _border_block(self, i, b, n):
        block = QWidget()
        lay = QVBoxLayout(block)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        head = QHBoxLayout()
        on = QCheckBox(tr("外框 {n}").format(n=i + 2))
        on.setChecked(b["on"])
        on.clicked.connect(lambda v, i=i: self._border_set(i, "on", bool(v)))
        head.addWidget(on)
        col = QPushButton()
        self._paint_color(col, b["color"])
        col.clicked.connect(lambda _=False, i=i, col=col: self._border_color(i, col))
        head.addWidget(col, 1)
        for text, tip, step, enabled in (("↑", N_("往上移（更前面）"), -1, i > 0), ("↓", N_("往下移（更後面）"), 1, i < n - 1),
                                         ("×", N_("刪掉這條外框"), 0, True)):
            btn = QPushButton(text)
            btn.setFixedWidth(28)
            btn.setToolTip(tr(tip, "inspector"))
            btn.setEnabled(enabled)
            btn.clicked.connect(lambda _=False, i=i, step=step: self._border_move(i, step))
            head.addWidget(btn)
        lay.addLayout(head)
        grid = QFormLayout()
        grid.setContentsMargins(0, 0, 0, 0)

        def spin(key, lo, hi, step, label):
            sp = SpinBox()
            sp.set_limits(lo, hi, lo, None)
            sp.setSingleStep(step)
            sp.setDecimals(1)
            sp.setKeyboardTracking(False)
            sp.setValue(b[key])
            sp.edited.connect(lambda v, i=i, key=key: self._border_set(i, key, v))
            grid.addRow(tr(label, "inspector"), sp)
            return sp

        def combo(key, names, label):
            cb = ComboBox()
            for name, value in names:
                cb.addItem(tr(name, "inspector"), value)
            cb.setCurrentIndex(max(0, cb.findData(b[key])))
            cb.activated.connect(lambda k, i=i, key=key, cb=cb: self._border_set(i, key, cb.itemData(k)))
            grid.addRow(tr(label, "inspector"), cb)
            return cb
        spin("width", 0.0, 100.0, 0.1, N_("粗細 px"))
        combo("align", STROKE_ALIGN_NAMES, N_("位置"))
        combo("join", JOIN_NAMES, N_("轉角"))
        spin("feather", 0.0, 50.0, 0.1, N_("柔邊 px"))
        combo("dash", DASH_NAMES, N_("線型"))
        if b["dash"] != "solid":
            spin("dash_len", 0.0, 200.0, 0.5, N_("虛線長度 px"))
            spin("dash_gap", 0.0, 200.0, 0.5, N_("虛線間隔 px"))
        below = QCheckBox(tr("在填色下面"))
        below.setChecked(b["below"])
        below.clicked.connect(lambda v, i=i: self._border_set(i, "below", bool(v)))
        grid.addRow("", below)
        lay.addLayout(grid)
        return block

    @staticmethod
    def _paint_color(button, col):
        r, g, b, a = (int(round(min(1, max(0, v)) * 255)) for v in (list(col) + [1.0])[:4])
        button.setText(f"#{r:02x}{g:02x}{b:02x}" + (f"{a:02x}" if a < 255 else ""))
        look.set_sheet(button, f"background: rgb({r},{g},{b}); color: {'#000' if r + g + b > 380 else '#fff'};")

    def _border_color(self, i, button):
        cur = QColor.fromRgbF(*[min(1.0, max(0.0, v)) for v in self.borders_now[i]["color"]])
        col = pick_color(self, cur, tr("外框顏色"), alpha=True, anchor=button)
        if col is not None:
            self._border_set(i, "color", [col.redF(), col.greenF(), col.blueF(), col.alphaF()])

    def _border_set(self, i, key, value):
        if 0 <= i < len(self.borders_now):
            self._border_emit([{**b, key: value} if j == i else b for j, b in enumerate(self.borders_now)])

    def _border_emit(self, borders):
        self._emit_now(self.paramEdited, "text", "borders", [dict(b) for b in borders])

    def _border_add(self):
        last = self.borders_now[-1] if self.borders_now else None
        new = {**textlayout.BORDER_DEFAULTS, "width": (last["width"] if last else 2.0) + 2.0, "color": [1.0, 1.0, 1.0, 1.0]}
        self._border_emit([*self.borders_now, new])

    def _border_move(self, i, step):
        rows = list(self.borders_now)
        if step == 0:
            del rows[i]
        elif 0 <= i + step < len(rows):
            rows[i], rows[i + step] = rows[i + step], rows[i]
        self._border_emit(rows)

    def _show_text_color(self, key, values, clips, ts):
        cols = [tuple(int(round(min(1, max(0, v)) * 255)) for v in col[:4]) for col in values]
        button = self.widgets[key]
        if all(col == cols[0] for col in cols[1:]):
            r, g, b = cols[0][:3]
            a = f"{cols[0][3]:02x}" if len(cols[0]) > 3 and cols[0][3] < 255 else ""
            button.setText(f"#{r:02x}{g:02x}{b:02x}{a}")
            look.set_sheet(button, f"background: rgb({r},{g},{b}); color: {'#000' if r + g + b > 380 else '#fff'};")
        else:
            button.setText("--")
            look.set_sheet(button, "")
        self._key_state(self.widgets[("key", "text", key)],
                        [c["text"].get(key) for c in clips], clips, ts)

    def _pick_color(self, key="color"):
        text = self.widgets[key].text()
        cur = QColor("white") if text == "--" else QColor("#" + text[7:9] + text[1:7]) if len(text) == 9 else QColor(text)
        ids = list(self.clip_ids)
        label = {"stroke_color": tr("外框顏色"), "shadow_color": tr("陰影顏色"), "bg_color": tr("背景顏色", "inspector")}.get(key, tr("填充顏色"))
        n = 4                                                        # (all of them can be see-through)
        col = pick_color(self, cur, label, alpha=True,
                         live=lambda c: self.liveEdited.emit(ids, "text", key, rgba(c)[:n]),
                         cancel=self.liveCancelled.emit, anchor=self.widgets[key])
        if col is not None:
            self._queue("text*", key, [col.redF(), col.greenF(), col.blueF(), col.alphaF()][:n])
            self._flush()

    def _paused(self):
        """No change for a moment: make the edit, unless the value is still held."""
        if self.held():
            self.timer.start()
        else:
            self._flush()

    def _flush(self):
        self.timer.stop()
        if not self.pending or not self.clip_ids:
            self.pending.clear()
            return
        pending, self.pending = self.pending, {}
        ids = list(self.clip_ids)
        if ("text", "content") in pending:                 # the words themselves
            self.textEdited.emit(ids, {"content": pending.pop(("text", "content"))})
        for (g, k), v in pending.items():                    # everything else can animate
            self.paramEdited.emit(ids, g.rstrip("*"), k, v)


def kind_tag(mask):
    """A mask's shape for comparing forms: its kind, "keys" when the shape has keyframes,
    None without a mask."""
    if not mask:
        return None
    return "keys" if curves.is_animated(mask.get("kind")) else mask.get("kind")


def sound_streams(clips):
    """Labels of the sound streams of the clips' media file, when they are all video / audio
    clips of the same file and it has more than one; else []."""
    if not clips or any(k["type"] not in ("audio", "video") or not k.get("media") for k in clips):
        return []
    paths = {k["media"]["path"] for k in clips}
    streams = build.audio_streams(paths.pop()) if len(paths) == 1 else []
    return [build.stream_label(streams, n) for n in range(len(streams))] if len(streams) > 1 else []


def common(clips):
    """A clip-like dict holding only what every clip has (for the form layout), or None."""
    if not clips:
        return None
    if len(clips) == 1:
        return clips[0]
    first = clips[0]
    out = {"id": first["id"], "type": first["type"] if len({k["type"] for k in clips}) == 1 else "mixed"}
    if all(k.get("text") for k in clips):
        out["text"] = first["text"]
    if all(k.get("transform") is not None for k in clips):
        out["transform"] = first["transform"]
    if all(k["type"] in edit.MASKABLE for k in clips):
        out["type"] = out["type"] if out["type"] != "mixed" else "video"     # can take masks
        kinds = {kind_tag(k.get("mask")) for k in clips}
        if len(kinds) == 1 and None not in kinds:
            out["mask"] = first["mask"]
    if all("volume" in k for k in clips):
        out["volume"] = first["volume"]
    out["timed"] = all(k["type"] in edit.TIMED and not project.is_static(k) for k in clips)
    if all(k.get("asset") for k in clips) and len({k["asset"]["family"] for k in clips}) == 1:
        out["asset"] = first["asset"]
    if components.of_clip(first) is not None and len({k.get("compound_id") for k in clips}) == 1:
        out["compound"], out["compound_id"] = first["compound"], first["compound_id"]     # one component
    return out
