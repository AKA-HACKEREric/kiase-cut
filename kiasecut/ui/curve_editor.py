"""Keyframe curve editor: the selected clip's parameter curves over its time.

Any number of parameters can be shown at once (tick them in the list); each gets its own
colour. "正規化" stretches every curve to the same height so position, scale and rotation
can be compared; without it they share one axis in the inspector's units.

Click a keyframe to select it; Ctrl / Shift + click adds or removes keyframes, dragging on
empty space draws a selection box, Ctrl+A selects all. Dragging a selected keyframe moves
the whole selection (time snaps to frames; hold Shift to move along the time only, Alt along the values
only; a handle with Shift goes in steps of 45 degrees round its keyframe). The round
handles shape the ease of a selected keyframe. Double-click adds a keyframe to the nearest
curve, Delete removes the selection, Ctrl+D clears it. The wheel moves the view up and
down, Shift+wheel left and right, Ctrl+wheel zooms time around the mouse, Alt+wheel zooms
values (a touchpad's two-finger scroll moves both ways at once, its pinch zooms time), the middle button drags the view and Ctrl+middle-drag zooms it around where the drag
started (as in Blender's graph editor: sideways zooms time, up and down values; right / up:
in); "全部顯示" fits everything again. Those drags and keyframe drags are endless (無邊界,
wrapdrag.py): the pointer wraps at the plot's edges, and dragged keyframes keep the view
following them; the pointer hides while dragging. A click on the time ruler (or empty space) moves the
playhead.

The segment after each selected keyframe takes a typed CSS cubic-bezier or a preset. Edits
show live in the preview while dragging and become one undo step on release.

批量: with more clips selected, the keyframes of theirs at the shown clip's times (keybatch.py,
whatever their values) are ringed and change with them while "一起修改" is ticked: dragged
by as much (each keeps its own value), a typed value set on them all.
"""
import copy
import math
import re

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QCheckBox, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QSplitter,
                               QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget)

from .. import shortcuts, theme
from .. import assets, canvasgeo, components, curves, edit, fx, layoutrun, project, soundfx, textanim, textvars
from ..i18n import N_, tr
from . import mousebind, touch, viewglide, wheel
from .inspector import PARAMS, PLACE_ROWS, SpinBox
from .toolbarscroll import ToolbarScroll
from .wrapdrag import WrapDrag

NUDGES = (("curve.left", -1, 0), ("curve.right", 1, 0), ("curve.left10", -10, 0), ("curve.right10", 10, 0),
          ("curve.up", 0, 1), ("curve.down", 0, -1), ("curve.up10", 0, 10), ("curve.down10", 0, -10))   # (command, frames, steps of a hundredth of the shown values)
US = 1_000_000
CLIPBOARD = []                    # [(label, [keys, times from the first copied key])] of 複製關鍵幀, kept from clip to clip
PICK_PX = 8
CHANNEL_COLORS = ("#ff5a5a", "#5ad65a", "#5a8cff")
CURVE_COLORS = ("#2fd6c8", "#ff9f43", "#c38bff", "#7bd65a", "#ff6b9a", "#f4d35e", "#5aa9ff", "#e0e0e0")
PRESETS = (("線性", (0.0, 0.0, 1.0, 1.0)), ("緩入", (0.42, 0.0, 1.0, 1.0)), ("緩出", (0.0, 0.0, 0.58, 1.0)),
           ("緩入緩出", (0.42, 0.0, 0.58, 1.0)), ("回彈", (0.34, 1.56, 0.64, 1.0)))
LANE_MIN = 96                     # least height (px) of one parameter's row in the split view (分行)
EASES = (("Sine", ((0.12, 0, 0.39, 0), (0.61, 1, 0.88, 1), (0.37, 0, 0.63, 1))),
         ("Quad", ((0.11, 0, 0.5, 0), (0.5, 1, 0.89, 1), (0.45, 0, 0.55, 1))),
         ("Cubic", ((0.32, 0, 0.67, 0), (0.33, 1, 0.68, 1), (0.65, 0, 0.35, 1))),
         ("Quart", ((0.5, 0, 0.75, 0), (0.25, 1, 0.5, 1), (0.76, 0, 0.24, 1))),
         ("Quint", ((0.64, 0, 0.78, 0), (0.22, 1, 0.36, 1), (0.83, 0, 0.17, 1))),
         ("Expo", ((0.7, 0, 0.84, 0), (0.16, 1, 0.3, 1), (0.87, 0, 0.13, 1))),
         ("Circ", ((0.55, 0, 1, 0.45), (0, 0.55, 0.45, 1), (0.85, 0, 0.15, 1))),
         ("Back", ((0.36, 0, 0.66, -0.56), (0.34, 1.56, 0.64, 1), (0.68, -0.6, 0.32, 1.6))))   # easings.net: in, out, in-out
EASE_SIDES = (("緩入", 0), ("緩出", 1), ("緩入緩出", 2))
MAX_HANDLES = 16                  # handles are drawn for at most this many selected keys


TEXT_CHOICE_LABELS = {          # the choices, switches and colours of a text that keyframe (they hold until the next key)
    "fill": N_("填充 開關"), "stroke_on": N_("外框 開關"), "stroke_color": N_("外框顏色"), "stroke_align": N_("外框位置"),
    "italic_each": N_("逐行斜"), "font_path": N_("字體"), "align": N_("水平對齊"), "valign": N_("垂直對齊"),
    "path_style": N_("路徑文字 樣式"), "path_fit": N_("路徑文字 貼合"), "path_overflow": N_("路徑文字 超出"),
    "path_side": N_("路徑文字 側邊"), "path_reverse": N_("路徑文字 反向"), "shadow_on": N_("陰影 開關"),
    "shadow_color": N_("陰影顏色"), "bg_on": N_("背景 開關"), "bg_color": N_("背景顏色"), "stroke_dash": N_("外框線型"),
    "stroke_join": N_("外框轉角"), "stroke_cap": N_("虛線端點"), "small_caps": N_("小型大寫"), "script": N_("上下標"), "bold": N_("粗體"), "underline": N_("底線"),
    "strike": N_("刪除線"), "stroke_below": N_("外框在填色下面"), "autofit": N_("自動縮字"), "text_case": N_("大小寫"),
    "ellipsis": N_("截斷加「…」"), "fill_gtype": N_("填充漸變形狀"), "stroke_gtype": N_("外框漸變形狀")}
ANIMATOR_CHOICE_LABELS = {"on": N_("啟用"), "based": N_("範圍單位"), "shape": N_("範圍形狀"), "random": N_("隨機順序")}
OTHER_CHOICE_LABELS = {("mask", "kind"): N_("遮罩種類"), ("mask", "invert"): N_("遮罩反轉"), ("mask", "paths"): N_("遮罩路徑"),
                       ("clip", "blend"): N_("混合模式")}
SWITCH_LABELS = {("transform", "flip_h"): N_("水平翻轉"), ("transform", "flip_v"): N_("垂直翻轉"),
                 ("transform", "path_rotate"): N_("路徑跟隨 跟隨旋轉"), ("transform", "path_loop"): N_("路徑跟隨 循環繞回"),
                 ("transform", "path_reverse"): N_("路徑跟隨 反向"),
                 ("mask", "enabled"): N_("遮罩啟用"), ("mask", "hair_on"): N_("遮罩髮絲"), ("mask", "matte"): N_("遮罩類型"),
                 ("backdrop", "on"): N_("套用至背景"), ("backdrop", "hide"): N_("隱藏本體"), ("clip", "fx_through"): N_("效果穿透"),
                 ("matte_keys", "on"): N_("最下面的物件當遮罩"), ("matte_keys", "show"): N_("顯示遮罩物件"),
                 ("matte_keys", "body"): N_("顯示主體"), ("matte_keys", "invert"): N_("反轉遮罩"),
                 ("camera", "on"): N_("攝影機啟用"), ("light", "shadow"): N_("燈光投射陰影"),
                 ("solid", "on"): N_("立體啟用"), ("solid", "advanced"): N_("進階光照"),
                 ("shade", "cast"): N_("投射 3D 陰影"), ("shade", "receive"): N_("接收 3D 陰影")}


def _switch_rows(c):
    """The rows of the clip's keyframeable switches (edit.SWITCHES) that something in it makes use of, or that have keys."""
    uses = {"transform": True, "matte_keys": True, "backdrop": bool(c.get("effects") or c.get("backdrop")),
            "light": (c.get("light") or {}).get("kind") != "ambient",
            "clip": bool(c.get("fx_through") or project.backdrop_inside(c.get("compound")))}
    out = []
    for (g, k), label in SWITCH_LABELS.items():
        if not edit.has_param(c, g, k) or not uses.get(g, bool(c.get(g))):
            continue
        out.append((g, k, tr(label), 1, edit.switch_of(c, g, k)))
    return out


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def choice_rows(c):
    """(group, key, label, 1, default) of what of clip c keyframes without being a number: the switches, choices and colours
    of its text, mask, asset, filters and component - they hold until the next key instead of blending, so the 關鍵幀
    panel shows them as keys only. Whatever has keys but is not listed here is added by stray_rows."""
    out = []
    if c.get("text"):
        for k, label in TEXT_CHOICE_LABELS.items():
            if edit.has_param(c, "text", k):
                out.append(("text", k, tr(label), 1, edit.DISCRETE_DEFAULTS.get(k, [0.0, 0.0, 0.0])))
        for slot in (1, 2, 3):
            out += [("text", f"an{slot}_{k}", tr("動畫器 {n}：{name}").format(n=slot, name=tr(label)), 1,
                     edit.DISCRETE_DEFAULTS.get(f"an{slot}_{k}", False)) for k, label in ANIMATOR_CHOICE_LABELS.items()
                    if edit.has_param(c, "text", f"an{slot}_{k}")]
    if c.get("transform") is not None:                     # the clip's 陰影: its switch and colour
        out += [("transform", k, tr(label), 1, edit.SHADOW_DEFAULTS[k]) for k, label in (("shadow_on", N_("陰影 開關")), ("shadow_color", N_("陰影顏色")))]
    for (g, k), label in OTHER_CHOICE_LABELS.items():
        if edit.has_param(c, g, k) and (g != "clip" or c["type"] in edit.VISUAL) and (g == "clip" or c.get(g)):
            out.append((g, k, tr(label), 1, edit.DISCRETE_DEFAULTS.get(k, [])))
    out += _switch_rows(c)
    if c.get("light"):
        out.append(("light", "color", tr("燈光顏色"), 1, [1.0, 1.0, 1.0]))
    if c.get("asset"):
        out += [("asset", f, tr("素材{name}").format(name=tr(assets.FIELD_INFO[f][0], "node")), 1, assets.clean(f, None))
                for f in assets.fields_of(c["asset"].get("family")) if assets.FIELD_INFO[f][1] not in ("number", "stops", "geo")]
    for e in c.get("effects") or []:
        d = fx.def_of(e)
        name = fx.words(d, d.name)
        name = name if len(c["effects"]) == 1 else f"{name} #{c['effects'].index(e) + 1}"
        out.append(("fxon:" + e["id"], "on", f"{name}·{tr('啟用')}", 1, edit.switch_of(c, "fxon:" + e["id"], "on")))
        out += [("fx:" + e["id"], p.name, f"{name}·{fx.words(d, p.label)}", 1, p.default)
                for p in d.params if p.type in ("bool", "menu", "string", "font", "color", "vec2", "vec3")]
    for p in components.params(components.of_clip(c)):
        if p["kind"] not in ("number", "image"):
            out.append(("params", p["id"], p["name"], 1, components.default(c["compound"], p)))
    return out + soundfx.clip_rows(c.get("sound_effects"), switches=True)


def stray_rows(c, rows):
    """Rows of every parameter of clip c that has keyframes yet is in none of `rows`, labelled by where it is: the net
    under param_rows, so that nothing animated is ever left out of the panel."""
    have = {r[:2] for r in rows}
    out = []
    for g, k, p in edit.animated_slots(c):
        if (g, k) not in have:
            out.append((g, k, f"{g.split(':')[0]}·{k}", 1, p["keys"][0][1]))
    return out


def param_rows(c, choices=False):
    """(group, key, label, factor, default) of every parameter clip c can animate. choices=True: the ones that are not
    numbers too (switches, choices, colours; see choice_rows), and any that has keys yet has no row of its own."""
    rows = _number_rows(c)
    if choices:
        rows += choice_rows(c)
        rows += stray_rows(c, rows)
    return rows


def _number_rows(c):
    out = []
    if c.get("transform") is not None:
        other = ("x", "y") if layoutrun.relative(c) else ("lay_x", "lay_y")
        out += [("transform", r[0], tr(r[1], "inspector"), r[6], r[7]) for r in PARAMS["transform"]
                if r[0] not in other and (r[0] != "scale_y" or "scale_y" in c["transform"])]       # (absent: Y follows X)
    if c.get("asset"):                                  # a built-in asset's numbers (assets.py)
        out += [("asset", f, tr("素材{name}").format(name=tr(assets.FIELD_INFO[f][0], "node")), 1, assets.clean(f, None))
                for f in assets.fields_of(c["asset"].get("family")) if assets.FIELD_INFO[f][1] == "number"]
    if c.get("text"):
        shown = textanim.count(c["text"])           # (the animators made)
        for r in PARAMS["text"]:
            m = re.match(r"^an(\d+)_", r[0])
            if m and int(m.group(1)) > shown:
                continue
            out.append(("text", r[0], tr("動畫器 {n}：{name}").format(n=m.group(1), name=tr(r[1], "inspector")) if m
                        else tr(r[1], "inspector"), r[6], r[7]))
        out.append(("text", "color", tr("文字顏色"), 1, [1.0, 1.0, 1.0]))
        out += [("tvar:" + v["name"], "value", tr("變數 {name}").format(name=v["name"]), 1, textvars.default_value(v["kind"]))
                for v in textvars.variables(c["text"]) if v["kind"] in ("number", "float", "time", "color")]
    if c.get("mask"):
        out += [("mask", r[0], tr("遮罩{name}").format(name=tr(r[1], "mask")), r[6], r[7]) for r in PARAMS["mask"]]
    if "volume" in c:
        out.append(("clip", "volume", tr("音量 %"), 100, 1.0))
    for e in c.get("effects") or []:                    # the numbers of the clip's filters and their masks
        d = fx.def_of(e)
        said = fx.words(d, d.name)
        name = said if len(c["effects"]) == 1 else f"{said} #{c['effects'].index(e) + 1}"
        out.append(("fxmix:" + e["id"], "mix", tr("{name}·混合程度 %").format(name=name), 100, 1.0))
        for p in d.params:
            if p.type in ("float", "int"):
                out.append(("fx:" + e["id"], p.name, f"{name}·{fx.words(d, p.label)}", 1, p.default))
        if e.get("mask"):
            out += [("fxmask:" + e["id"], r[0], tr("{name}·遮罩{what}").format(name=name, what=tr(r[1], "mask")), r[6], r[7])
                    for r in PARAMS["mask"]]
        for n in e.get("sources") or {}:               # where its colours' pictures sit
            label = next((fx.words(d, p.label) for p in d.params if p.name == n), n)
            out += [(f"fxsrc:{e['id']}:{n}", r[0], tr("{name}·{label}來源{what}").format(name=name, label=label, what=tr(r[1], "mask")),
                     r[6], r[7]) for r in PARAMS["mask"]
                    if r[0] in edit.SOURCE_FIELDS]
            if e.get("filter") == fx.GRAPH:            # (a node's anchor, 錨點)
                out += [(f"fxsrc:{e['id']}:{n}", k, tr("{name}·{label}來源錨點 {axis}").format(name=name, label=label, axis=k[-1].upper()),
                         1, 0.0) for k in ("anchor_x", "anchor_y")]
    for g in ("camera", "light", "solid"):               # a camera's, light's and solid's numbers
        if c.get(g) is not None:
            out += [(g, r[0], tr({"camera": "攝影機", "light": "燈光", "solid": "立體"}[g]) + "·" + tr(r[1], "inspector"), r[6], r[7])
                    for r in PARAMS[g] if edit.has_param(c, g, r[0])]
    for p in components.params(components.of_clip(c)):  # where a component's pictures sit (元件參數)
        if p["kind"] == "number":
            out.append(("params", p["id"], p["name"], 1, components.default(c["compound"], p)))
        if p["kind"] == "image":
            out += [("place:" + p["id"], r[0], f"{p['name']}·{tr('位置', 'inspector') if r[0] in ('cx', 'cy') else tr('大小', 'inspector')} {tr(r[1], 'inspector')}",
                     r[6], r[7]) for r in PLACE_ROWS]
    out += soundfx.clip_rows(c.get("sound_effects"))
    return out


def holder(c, group):
    if group.startswith("place:"):
        return (c.get("places") or {}).get(group[6:]) or {}
    if group.startswith(("fx:", "fxon:", "fxmask:", "fxmix:", "fxsrc:", "tvar:", "sfx:", "sfxon:")):
        try:
            return edit.holder(c, group)
        except edit.EditError:
            return {}
    return c if group == "clip" else (c.get(group) or {})


class CurveCanvas(QWidget):
    mouse_area = "curve"                                     # (按鍵行為: mousemap.py)
    keysLive = Signal(list)          # [(curve index, keys)] while dragging
    keysCommitted = Signal(list)     # the same on release / delete / add
    seekRequested = Signal(float)    # clip time, us
    selectionChanged = Signal()

    L, R, T, B = 52, 12, 10, 22
    keys_clipboard = True            # 複製 / 貼上關鍵幀 (off for the unit curve of a field)
    wrapping = True                  # drags are endless (wrapdrag.py); off for a canvas shown inside a node (scaled by the view)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(220)
        self.setMouseTracking(True)
        touch.enable(self)
        self.glide = viewglide.ViewGlide(self, self._glide_pan)         # (the view goes on a little after a middle-button drag)
        self.setFocusPolicy(Qt.ClickFocus)
        self.curves = []             # [{label, factor, color(bool), keys, static, pen}]
        self.duration = 1
        self.fps = 60.0
        self.t = 0
        self.sel = set()             # {(curve index, key index)}
        self.drag = None
        self.band = None
        self.normalize = True
        self.lanes = False           # 分行: every curve in a row of its own, as in Premiere's effect controls
        self.speed = False           # 速度: a speed graph under each row (lanes only)
        self.lane_scroll = 0.0
        self._sfix = {}              # {curve index: (lo, hi)} speed range kept still while a speed handle is dragged
        self._sr = {}                # the speed range each curve's speed row shows now
        self._norm_saved = True
        self.t0, self.t1 = 0.0, 1.0  # visible time (us)
        self.vrange = (0.0, 1.0)     # visible plot values
        self.ranges = []             # per curve (lo, hi) for normalising
        self._paths = None           # cached curve paths for the current view
        self.linked = {}             # {curve index: {key index: other clips with an alike key}} (批量)
        self.wrap = WrapDrag(self, lambda: QRectF(self.L, self.T, self.width() - self.L - self.R,
                                                  self.height() - self.T - self.B))

    def x_label(self, t):
        """The ruler's text at t seconds."""
        return f"{t:.3g}s"

    # -- state ------------------------------------------------------------------------------------
    def set_curves(self, specs, duration, fps, t, keep_view=False):
        """specs: [{label, factor, keys, static}] in display order."""
        if self.drag:
            self.t = t
            self.update()
            return
        old = [(c["label"], len(c["keys"])) for c in self.curves]
        self.curves = []
        for i, s in enumerate(specs):
            keys = copy.deepcopy(s["keys"])
            sample = keys[0][1] if keys else s["static"]
            hold = not _number(sample) if not isinstance(sample, list) else not all(_number(x) for x in sample)
            color = hold or isinstance(s["static"], list) or bool(keys and isinstance(keys[0][1], list))
            self.curves.append({"label": s["label"], "factor": s["factor"], "keys": keys,
                                "static": s["static"], "color": color, "hold": hold,       # hold: a switch or choice (a line, keys on it)
                                "pen": CURVE_COLORS[s.get("slot", i) % len(CURVE_COLORS)]})
        if [(c["label"], len(c["keys"])) for c in self.curves] != old:
            self.sel = {(ci, i) for ci, i in self.sel
                        if ci < len(self.curves) and i < len(self.curves[ci]["keys"])} if keep_view else set()
        self.duration, self.fps, self.t = max(duration, 1), fps, t
        if keep_view and len(self.ranges) == len(self.curves):
            self._paths = None
        else:
            self.fit()
        self.update()

    def value_at(self, ci, t):
        c = self.curves[ci]
        return curves.value({"keys": c["keys"]} if c["keys"] else c["static"], t)

    def _samples(self, ci, n=200):
        return [self.value_at(ci, self.duration * i / n) for i in range(n + 1)]

    def fit(self):
        """Show the whole clip and every curve."""
        pad = self.duration * 0.02                   # keys at the very ends stay whole
        self.t0, self.t1 = -pad, self.duration + pad
        self.ranges = []
        for ci, c in enumerate(self.curves):
            if c["color"]:
                self.ranges.append((0.0, 1.0))
                continue
            vals = self._samples(ci)
            vals += [k[1] + k[5] for k in c["keys"]] + [k[1] + k[3] for k in c["keys"]]
            lo, hi = min(vals), max(vals)
            if hi - lo < 1e-9:
                s = max(abs(lo), 1.0 / c["factor"], 1e-3)
                lo, hi = lo - s / 2, hi + s / 2
            self.ranges.append((lo, hi))
        if self.normalize or not self.curves:
            self.vrange = (-0.12, 1.12)
        else:
            vals = [self.pv(ci, v) for ci in range(len(self.curves)) for v in self.ranges[ci]]
            lo, hi = min(vals), max(vals)
            pad = (hi - lo) * 0.12 or 0.5
            self.vrange = (lo - pad, hi + pad)
        self._paths = None
        self.update()

    def set_normalize(self, on):
        self.normalize = on
        self.fit()

    # -- value <-> plot ---------------------------------------------------------------------------
    def pv(self, ci, v):
        """Plot value of curve ci's value v."""
        if self.normalize:
            lo, hi = self.ranges[ci]
            return (v - lo) / (hi - lo)
        return v * self.curves[ci]["factor"]

    def vv(self, ci, p):
        if self.normalize:
            lo, hi = self.ranges[ci]
            return lo + p * (hi - lo)
        return p / self.curves[ci]["factor"]

    # -- geometry ---------------------------------------------------------------------------------
    def x(self, t):
        return self.L + (t - self.t0) / max(self.t1 - self.t0, 1) * (self.width() - self.L - self.R)

    def t_of(self, x):
        return self.t0 + (x - self.L) / max(1, self.width() - self.L - self.R) * (self.t1 - self.t0)

    def _block(self):
        """Height of one parameter's row in the split view, and the part of it the value graph takes."""
        n = max(1, len(self.curves))
        bh = max(LANE_MIN * (1.5 if self.speed else 1.0), (self.height() - self.T - self.B) / n)
        return bh, bh * (0.6 if self.speed else 1.0)

    def vrect(self, ci):
        """(top, height) of curve ci's value graph: the whole plot unless the view is split into rows."""
        if not self.lanes:
            return self.T, self.height() - self.T - self.B
        bh, vh = self._block()
        return self.T + ci * bh - self.lane_scroll, vh

    def srect(self, ci):
        bh, vh = self._block()
        return self.T + ci * bh - self.lane_scroll + vh, bh - vh

    def lane_at(self, y):
        """The curve whose row holds height y (the nearest one outside)."""
        bh, _ = self._block()
        return min(max(int((y - self.T + self.lane_scroll) // bh), 0), max(0, len(self.curves) - 1))

    def clamp_scroll(self):
        bh, _ = self._block()
        self.lane_scroll = min(max(self.lane_scroll, 0.0),
                               max(0.0, len(self.curves) * bh - (self.height() - self.T - self.B)))

    def set_lanes(self, on):
        if on == self.lanes:
            return
        if on:
            self._norm_saved = self.normalize           # (every row has its own axis: curves are normalised)
            self.normalize = True
        else:
            self.normalize = self._norm_saved
            self.speed = False
        self.lanes = on
        self.lane_scroll = 0.0
        self.fit()

    def set_speed(self, on):
        self.speed = on and self.lanes
        self.clamp_scroll()
        self._paths = None
        self.update()

    def y(self, p, ci=0):
        lo, hi = self.vrange
        top, h = self.vrect(ci)
        return top + (hi - p) / (hi - lo) * h

    def p_of(self, y, ci=0):
        lo, hi = self.vrange
        top, h = self.vrect(ci)
        return hi - (y - top) / max(1, h) * (hi - lo)

    def snap_t(self, t):
        step = US / self.fps
        return round(t / step) * step

    def _kv(self, k):
        """Value used to place a key vertically (colours sit on their brightness)."""
        if not (isinstance(k[1], list) and all(_number(x) for x in k[1]) or _number(k[1])):
            return 0.5                                          # (a switch or choice: on the middle line)
        return sum(k[1]) / 3 if isinstance(k[1], list) else k[1]

    def key_point(self, ci, i):
        k = self.curves[ci]["keys"][i]
        return QPointF(self.x(k[0]), self.y(self.pv(ci, self._kv(k)), ci))

    def _handle_points(self, ci, i):
        """[(side, point)] for key i of curve ci: 'r' towards the next key, 'l' the previous."""
        c = self.curves[ci]
        keys, k = c["keys"], c["keys"][i]
        out = []
        dv = (lambda d: 0) if c["color"] else (lambda d: d)
        base = self._kv(k)
        if i + 1 < len(keys) and (k[4] or dv(k[5])):            # zero-length handles: linear, not shown
            out.append(("r", QPointF(self.x(k[0] + k[4]), self.y(self.pv(ci, base + dv(k[5])), ci))))
        if i > 0 and (k[2] or dv(k[3])):
            out.append(("l", QPointF(self.x(k[0] + k[2]), self.y(self.pv(ci, base + dv(k[3])), ci))))
        return out

    def _speed_handles(self, ci, i):
        """[(side, speed, dt)] of key i's two handles as the speed row shows them: the speed (units a second) the
        handle gives and its length in us; a handle of no length stands for a third of the way along a straight line."""
        c = self.curves[ci]
        keys, k = c["keys"], c["keys"][i]
        if c["color"] or curves.discrete(k[1]) or isinstance(k[1], list):
            return []
        f, out = c["factor"], []
        for side, j, dt, dv in (("r", i + 1, k[4], k[5]), ("l", i - 1, k[2], k[3])):
            if not 0 <= j < len(keys) or curves.discrete(keys[j][1]) or isinstance(keys[j][1], list):
                continue
            gap = keys[j][0] - k[0]
            if dt == 0 and dv == 0:
                if gap:
                    out.append((side, (keys[j][1] - k[1]) / gap * US * f, gap / 3))
            else:
                out.append((side, dv / dt * US * f if dt else 0.0, dt))
        return out

    def _speed_y(self, ci, sp):
        lo, hi = self._sr[ci]
        top, h = self.srect(ci)
        return top + (hi - sp) / (hi - lo) * h

    def _speed_of(self, ci, y):
        lo, hi = self._sr[ci]
        top, h = self.srect(ci)
        return hi - (y - top) / max(1, h) * (hi - lo)

    def _speed_points(self):
        """[(ci, i, side, key x, handle point)] of the selected keys' handles in the speed rows."""
        if not (self.lanes and self.speed):
            return []
        self._curve_paths()
        out = []
        for ci, i in self._shown_handles():
            if ci not in self._sr:
                continue
            k = self.curves[ci]["keys"][i]
            for side, sp, dt in self._speed_handles(ci, i):
                y = self._speed_y(ci, sp)
                out.append((ci, i, side, self.x(k[0]), QPointF(self.x(k[0] + dt), y)))
        return out

    def _shown_handles(self):
        return sorted(self.sel)[:MAX_HANDLES]

    # -- painting ---------------------------------------------------------------------------------
    def _curve_paths(self):
        if self._paths is not None:
            return self._paths
        area_w = max(2, self.width() - self.L - self.R)
        a = max(0.0, self.t0)
        b = min(float(self.duration), self.t1)
        n = max(2, int((self.x(b) - self.x(a)) / 2)) if b > a else 0
        out = []
        for ci, c in enumerate(self.curves):
            paths = []
            if n:
                vals = [self.value_at(ci, a + (b - a) * i / n) for i in range(n + 1)]
                xs = [self.x(a + (b - a) * i / n) for i in range(n + 1)]
                chans = range(3) if c["color"] and not c["hold"] else [None]
                for ch in chans:
                    path = QPainterPath()
                    for i, (xx, val) in enumerate(zip(xs, vals)):
                        pt = QPointF(xx, self.y(self.pv(ci, self._kv([0, val]) if c["hold"] else val[ch] if ch is not None else val), ci))
                        path.moveTo(pt) if i == 0 else path.lineTo(pt)
                    paths.append((ch, path))
            out.append(paths)
        speeds = []
        if self.lanes and self.speed:
            for ci, c in enumerate(self.curves):
                speeds.append(self._speed_path(ci, a, b, n) if n and not c["color"] else None)
        self._paths = (area_w, self.height(), out, speeds)
        return self._paths

    def _speed_path(self, ci, a, b, n):
        """(path, lo, hi) of curve ci's speed (its units per second) over a..b in n steps, drawn in its speed row."""
        f = self.curves[ci]["factor"]
        step = (b - a) / n
        try:
            v = [float(self.value_at(ci, a + step * i)) * f for i in range(-1, n + 2)]
        except (TypeError, ValueError):
            return None
        sp = [(v[i + 2] - v[i]) / (2 * step / US) for i in range(n + 1)]
        if ci in self._sfix:
            lo, hi = self._sfix[ci]
        else:
            ex = [h[1] for i in {i for c2, i in self.sel if c2 == ci} for h in self._speed_handles(ci, i)]
            lo, hi = min(sp + ex + [0.0]), max(sp + ex + [0.0])
            if hi - lo < 1e-9:
                hi = lo + 1.0
            pad = (hi - lo) * 0.1
            lo, hi = lo - pad, hi + pad
        self._sr[ci] = (lo, hi)
        top, h = self.srect(ci)
        path = QPainterPath()
        for i, x in enumerate(sp):
            pt = QPointF(self.x(a + step * i), top + (hi - x) / (hi - lo) * h)
            path.moveTo(pt) if i == 0 else path.lineTo(pt)
        return path, lo, hi, top + hi / (hi - lo) * h

    def resizeEvent(self, e):
        self._paths = None
        self.clamp_scroll()
        super().resizeEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), theme.q("window"))
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.setFont(QFont("Segoe UI", 8))
        area = QRectF(self.L, self.T, w - self.L - self.R, h - self.T - self.B)
        p.fillRect(area, theme.q("panel"))
        # outside the clip
        for a, b in ((self.t0, 0), (self.duration, self.t1)):
            if b > a:
                xa, xb = max(self.x(a), self.L), min(self.x(b), w - self.R)
                if xb > xa:
                    p.fillRect(QRectF(xa, self.T, xb - xa, area.height()), theme.q("ne_canvas"))
        # value grid
        lo, hi = self.vrange
        if self.lanes:
            self._paint_lanes(p, area)
            grid = []
        elif self.normalize:
            grid = [(v / 4, f"{v * 25}%") for v in range(-1, 6)]
        else:
            step = 10 ** math.floor(math.log10(max((hi - lo) / 4, 1e-9)))
            for m in (1, 2, 5, 10):
                if (hi - lo) / (step * m) <= 6:
                    step *= m
                    break
            v0 = math.floor(lo / step) * step
            grid = [(v0 + i * step, f"{v0 + i * step:g}") for i in range(int((hi - lo) / step) + 2)]
        for v, label in grid:
            yy = self.y(v)
            if self.T <= yy <= h - self.B:
                p.setPen(theme.q("border"))
                p.drawLine(QPointF(self.L, yy), QPointF(w - self.R, yy))
                p.setPen(theme.q("text_muted"))
                p.drawText(QRectF(0, yy - 8, self.L - 6, 16), Qt.AlignRight | Qt.AlignVCenter, label)
        # time ruler
        span = (self.t1 - self.t0) / US
        ts = next((s for s in (1 / 60, 1 / 30, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 300)
                   if span / s <= 8), 600)
        t = math.ceil(self.t0 / US / ts) * ts
        while t * US <= self.t1:
            xx = self.x(t * US)
            p.setPen(theme.q("border"))
            p.drawLine(QPointF(xx, self.T), QPointF(xx, h - self.B))
            p.setPen(theme.q("text_muted"))
            p.drawText(QPointF(xx + 2, h - 6), self.x_label(t))
            t += ts
        p.save()
        p.setClipRect(area)
        if self.lanes:
            for ci in range(len(self.curves)):
                top, vh = self.vrect(ci)
                if top + vh < self.T or top > h - self.B:
                    continue
                p.setClipRect(area.intersected(QRectF(self.L, top, area.width(), vh)))
                self._paint_curves(p, ci)
            p.setClipRect(area)
            if self.speed:
                self._paint_speeds(p, area)
        else:
            self._paint_curves(p, None)
        if self.band is not None:
            p.setPen(QPen(theme.q("tl_guide"), 1, Qt.DashLine))
            p.setBrush(QColor(255, 255, 255, 35))
            p.drawRect(self.band)
        # playhead
        if self.t0 <= self.t <= self.t1:
            p.setPen(QPen(theme.q("danger"), 1.5))
            p.drawLine(QPointF(self.x(self.t), self.T), QPointF(self.x(self.t), h - self.B))
        p.restore()
        if not self.curves:
            p.setPen(theme.q("text_muted"))
            p.drawText(area, Qt.AlignCenter | Qt.TextWordWrap, tr("在上方勾選要顯示的參數"))
        elif not any(c["keys"] for c in self.curves):
            p.setPen(theme.q("text_muted"))
            p.drawText(area, Qt.AlignCenter | Qt.TextWordWrap, tr("沒有關鍵幀：在曲線區雙擊，或按「在播放頭新增」"))

    def _paint_curves(self, p, only):
        """The curves, the handles of selected keys and the keys of curve `only` (all of them if None)."""
        paths = self._curve_paths()[2]
        for ci, cps in enumerate(paths):
            if only is not None and ci != only:
                continue
            for ch, path in cps:
                col = CHANNEL_COLORS[ch] if ch is not None else self.curves[ci]["pen"]
                p.setPen(QPen(QColor(col), 2 if ch is None else 1.5))
                p.drawPath(path)
        for ci, i in self._shown_handles():
            if only is not None and ci != only:
                continue
            kp = self.key_point(ci, i)
            for _side, hp in self._handle_points(ci, i):
                p.setPen(QPen(theme.q("accent"), 1))
                p.drawLine(kp, hp)
                p.setBrush(theme.q("accent"))
                p.drawEllipse(hp, 4.5, 4.5)
        r = 6
        for ci, c in enumerate(self.curves):
            if only is not None and ci != only:
                continue
            if c["keys"] and not c["color"] and 0 <= self.t <= self.duration:        # where the playhead meets the curve
                try:
                    pt = QPointF(self.x(self.t), self.y(self.pv(ci, float(self.value_at(ci, self.t))), ci))
                except (TypeError, ValueError):
                    pt = None
                if pt is not None:
                    p.setPen(QPen(theme.q("danger"), 1.5))
                    p.setBrush(Qt.NoBrush)
                    p.drawEllipse(pt, 3.5, 3.5)
            for i in range(len(c["keys"])):
                pt = self.key_point(ci, i)
                on = (ci, i) in self.sel
                p.setPen(QPen(theme.q("text") if on else QColor(c["pen"]), 1.5))
                p.setBrush(theme.q("accent") if on else theme.q("raised"))
                p.drawPolygon(QPolygonF([pt + QPointF(0, -r), pt + QPointF(r, 0), pt + QPointF(0, r), pt + QPointF(-r, 0)]))
                if i in self.linked.get(ci, ()):            # changes with other clips' keys (批量)
                    q = r + 4
                    p.setPen(QPen(theme.q("info"), 1.5))
                    p.setBrush(Qt.NoBrush)
                    p.drawPolygon(QPolygonF([pt + QPointF(0, -q), pt + QPointF(q, 0), pt + QPointF(0, q),
                                             pt + QPointF(-q, 0)]))

    def _paint_lanes(self, p, area):
        """The rows of the split view: a background, 0 / 100 % lines and the real values at its ends, the name."""
        w = self.width()
        for ci, c in enumerate(self.curves):
            top, vh = self.vrect(ci)
            bh, _ = self._block()
            if top + bh < self.T or top > self.height() - self.B:
                continue
            p.save()
            p.setClipRect(area)
            p.fillRect(QRectF(self.L, top, area.width(), vh), theme.q("panel"))
            lo, hi = self.ranges[ci] if ci < len(self.ranges) else (0.0, 1.0)
            for frac in (0.0, 1.0):
                yy = self.y(frac, ci)
                p.setPen(theme.q("border"))
                p.drawLine(QPointF(self.L, yy), QPointF(w - self.R, yy))
                if not c["color"] and top - 4 <= yy <= top + vh + 4:
                    p.setPen(theme.q("text_muted"))
                    p.drawText(QRectF(0, yy - 8, self.L - 6, 16), Qt.AlignRight | Qt.AlignVCenter,
                               f"{(lo + frac * (hi - lo)) * c['factor']:.4g}")
            p.setPen(QColor(c["pen"]))
            p.drawText(QRectF(self.L + 6, top + 2, area.width() - 12, 16), Qt.AlignLeft | Qt.AlignVCenter, c["label"])
            p.setPen(QPen(theme.q("frame"), 1))
            p.drawLine(QPointF(self.L, top + bh - 0.5), QPointF(w - self.R, top + bh - 0.5))
            p.restore()

    def _paint_speeds(self, p, area):
        w = self.width()
        speeds = self._curve_paths()[3]
        for ci, sp in enumerate(speeds):
            top, sh = self.srect(ci)
            if top + sh < self.T or top > self.height() - self.B:
                continue
            p.save()
            p.setClipRect(area.intersected(QRectF(self.L, top, area.width(), sh)))
            p.fillRect(QRectF(self.L, top, area.width(), sh), theme.q("panel_alt"))
            if sp is not None:
                path, lo, hi, zero = sp
                p.setPen(theme.q("frame"))
                p.drawLine(QPointF(self.L, zero), QPointF(w - self.R, zero))
                p.setPen(QPen(theme.q("accent"), 1.5))
                p.drawPath(path)
                p.setPen(theme.q("text_muted"))
                p.drawText(QRectF(0, top, self.L - 6, 16), Qt.AlignRight | Qt.AlignVCenter, f"{hi:.3g}")
                p.drawText(QRectF(0, top + sh - 16, self.L - 6, 16), Qt.AlignRight | Qt.AlignVCenter, f"{lo:.3g}")
            for hci, _i, _side, kx, hp in self._speed_points():
                if hci == ci:
                    p.setPen(QPen(theme.q("accent"), 1))
                    p.drawLine(QPointF(kx, hp.y()), hp)
                    p.setBrush(theme.q("accent"))
                    p.drawEllipse(hp, 4.5, 4.5)
            p.restore()

    # -- mouse ------------------------------------------------------------------------------------
    def _hit(self, pos):
        # keys first: a handle with no length sits on its key and must not steal the drag
        for ci in reversed(range(len(self.curves))):
            for i in range(len(self.curves[ci]["keys"])):
                kp = self.key_point(ci, i)
                if math.hypot(pos.x() - kp.x(), pos.y() - kp.y()) <= PICK_PX * touch.scale():
                    return "key", (ci, i), None
        for ci, i in self._shown_handles():
            for side, hp in self._handle_points(ci, i):
                if math.hypot(pos.x() - hp.x(), pos.y() - hp.y()) <= PICK_PX * touch.scale():
                    return "handle", (ci, i), side
        for ci, i, side, _kx, hp in self._speed_points():
            if math.hypot(pos.x() - hp.x(), pos.y() - hp.y()) <= PICK_PX * touch.scale():
                return "shandle", (ci, i), side
        return None, None, None

    def _set_sel(self, sel):
        self.sel = set(sel)
        self.selectionChanged.emit()
        self.update()

    def _bounds(self):
        """How far (us) the selection may move without passing an unselected key or the clip."""
        frame = US / self.fps
        lo, hi = -math.inf, math.inf
        for ci, i in self.sel:
            keys = self.curves[ci]["keys"]
            t = keys[i][0]
            if i == 0:
                lo = max(lo, -t)
            elif (ci, i - 1) not in self.sel:
                lo = max(lo, keys[i - 1][0] + frame - t)
            if i + 1 == len(keys):
                hi = min(hi, self.duration - t)
            elif (ci, i + 1) not in self.sel:
                hi = min(hi, keys[i + 1][0] - frame - t)
        return lo, hi

    def _ph(self):
        """Pixels the visible value range spans (one row in the split view)."""
        return max(1, self.vrect(0)[1])

    def _glide_pan(self, dx, dy):
        """The view goes on after a middle-button drag by the pixels the pointer would have moved it."""
        dt = dx / max(1, self.width() - self.L - self.R) * (self.t1 - self.t0)
        lo, hi = self.vrange
        dv = dy / self._ph() * (hi - lo)
        self.t0, self.t1 = self.t0 - dt, self.t1 - dt
        self.vrange = (lo + dv, hi + dv)
        self._paths = None
        self.update()

    def mousePressEvent(self, e):
        pos = e.position()
        self.glide.stop()
        nav = mousebind.pick(self.mouse_area, e, ("pan", "zoom"))     # (按鍵行為) the middle button: Ctrl: zoom, else move the view
        if nav is not None:
            zoom = nav == "zoom"
            self.drag = {"kind": "zoom" if zoom else "pan", "pos": pos, "t0": self.t0, "t1": self.t1,
                         "v": self.vrange, "at": (self.t_of(pos.x()), self.p_of(pos.y(), self.lane_at(pos.y())))}
            return
        if e.button() != Qt.LeftButton:
            return
        adding = bool(e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier))
        kind, ref, side = self._hit(pos)
        if kind == "shandle":                               # a handle in the speed row: across = its length, up and down = the speed
            self._sfix = {ref[0]: self._sr[ref[0]]}
            _s, os_, odt = next(h for h in self._speed_handles(*ref) if h[0] == side)
            self._sdrag = (os_, odt)
        if kind in ("handle", "shandle"):
            k = self.curves[ref[0]]["keys"][ref[1]]
            self.drag = {"kind": "handle", "speed": kind == "shandle", "os": getattr(self, "_sdrag", (0, 0))[0], "odt": getattr(self, "_sdrag", (0, 0))[1], "ref": ref, "side": side, "moved": False, "pos": pos,
                         "o": (k[4], k[5]) if side == "r" else (k[2], k[3])}       # (where it was: Shift keeps one of the two)
            return
        if kind == "key":
            if adding:
                self._set_sel(self.sel ^ {ref})
                if ref not in self.sel:
                    return
            elif ref not in self.sel:
                self._set_sel({ref})
            self.drag = {"kind": "keys", "pos": pos, "moved": False, "bounds": self._bounds(),
                         "orig": {ci: copy.deepcopy(self.curves[ci]["keys"]) for ci, _ in self.sel},
                         "sel": set(self.sel), "ref": ref,
                         "t_press": self.t_of(pos.x()), "p_press": self.p_of(pos.y(), ref[0])}     # (where it was pressed, in time and value: the wheel may zoom meanwhile)
            return
        if pos.y() > self.height() - self.B:               # the time ruler: scrub
            self.drag = {"kind": "seek"}
            self.seekRequested.emit(min(max(self.t_of(pos.x()), 0), self.duration))
            return
        self.drag = {"kind": "band", "pos": pos, "moved": False, "base": set(self.sel) if adding else set()}

    def _follow(self, p):
        """Move the view so point p (a dragged keyframe) is inside the plot."""
        w, h = max(1, self.width() - self.L - self.R), max(1, self.height() - self.T - self.B)
        dx = min(0.0, p.x() - self.L) + max(0.0, p.x() - (self.L + w))
        dy = min(0.0, p.y() - self.T) + max(0.0, p.y() - (self.T + h))
        if dx:
            k = dx / w * (self.t1 - self.t0)
            self.t0, self.t1 = self.t0 + k, self.t1 + k
        if dy and not self.lanes:
            lo, hi = self.vrange
            k = dy / h * (hi - lo)
            self.vrange = (lo - k, hi - k)
        if dx or (dy and not self.lanes):
            self._paths = None

    def mouseMoveEvent(self, e):
        d = self.drag
        pos = e.position()
        if d is not None and d["kind"] in ("pan", "zoom", "keys") and self.wrapping:
            if not d.get("wrap"):                       # (this drag's first move)
                d["wrap"] = True
                self.wrap.start()
            pos = self.wrap.pos(e)
        if d is None:
            kind, _, _ = self._hit(pos)
            self.setCursor(Qt.SizeAllCursor if kind else Qt.ArrowCursor)
            return
        if d["kind"] == "pan":
            dt = (pos.x() - d["pos"].x()) / max(1, self.width() - self.L - self.R) * (d["t1"] - d["t0"])
            lo, hi = d["v"]
            dv = (pos.y() - d["pos"].y()) / self._ph() * (hi - lo)
            self.t0, self.t1 = d["t0"] - dt, d["t1"] - dt
            self.vrange = (lo + dv, hi + dv)
            self._paths = None
            self.glide.sample(pos.x(), pos.y())
            self.update()
            return
        if d["kind"] == "zoom":                              # around the press; right / up: in
            a, b = d["at"]
            span = (d["t1"] - d["t0"]) * 2 ** (-(pos.x() - d["pos"].x()) / 200)
            span = min(max(span, 4 * US / self.fps), max(self.duration, US) * 20)
            k = (a - d["t0"]) / max(d["t1"] - d["t0"], 1)
            self.t0, self.t1 = a - span * k, a - span * k + span
            f = 2 ** ((pos.y() - d["pos"].y()) / 200)
            lo, hi = d["v"]
            self.vrange = (b - (b - lo) * f, b + (hi - b) * f)
            self._paths = None
            self.update()
            return
        if d["kind"] == "seek":
            self.seekRequested.emit(min(max(self.t_of(pos.x()), 0), self.duration))
            return
        if d["kind"] == "band":
            if not d["moved"] and (pos - d["pos"]).manhattanLength() < 4:
                return
            d["moved"] = True
            self.band = QRectF(d["pos"], pos).normalized()
            hit = {(ci, i) for ci, c in enumerate(self.curves) for i in range(len(c["keys"]))
                   if self.band.contains(self.key_point(ci, i))}
            self._set_sel(d["base"] | hit)
            return
        if d["kind"] == "keys":
            if not d["moved"] and (pos - d["pos"]).manhattanLength() < 3:
                return
            d["moved"] = True
            frame = US / self.fps
            dt = round((self.t_of(pos.x()) - self.t_of(d["pos"].x())) / frame) * frame
            lo, hi = d["bounds"]
            dt = min(max(dt, lo), hi)
            rc = d["ref"][0]
            dp = self.p_of(pos.y(), rc) - self.p_of(d["pos"].y(), rc)
            if e.modifiers() & Qt.ShiftModifier:           # Shift: along the time only (the values stay)
                dp = 0.0
            elif e.modifiers() & Qt.AltModifier:           # Alt: along the values only (the times stay)
                dt = 0
            self._move_keys(d, dt, dp)
            self._follow(self.key_point(*d["ref"]))
            self._paths = None
            self.keysLive.emit(self._changes(d["orig"].keys()))
            self.update()
            return
        if d["kind"] == "handle":
            ci, i = d["ref"]
            c = self.curves[ci]
            keys, k = c["keys"], c["keys"][d["ref"][1]]
            t = min(max(self.t_of(pos.x()), 0), self.duration)
            right = d["side"] == "r"
            if d.get("speed"):
                dt = t - k[0]
                sp = self._speed_of(ci, pos.y())
                if e.modifiers() & Qt.ShiftModifier:        # Shift: across keeps the speed, up and down keeps the length
                    if abs(pos.x() - d["pos"].x()) >= abs(pos.y() - d["pos"].y()):
                        sp = d["os"]
                    else:
                        dt = d["odt"]
                dt = min(max(dt, 0), keys[i + 1][0] - k[0]) if right else max(min(dt, 0), -(k[0] - keys[i - 1][0]))
                dv = sp / US / c["factor"] * dt
            else:
                v = self.vv(ci, self.p_of(pos.y(), ci))
                dt, dv = t - k[0], v - k[1]
            if e.modifiers() & Qt.ShiftModifier and not d.get("speed") and not c["color"]:      # Shift: 45 degree steps round its key, as the pen's
                at, side = self.key_point(ci, i), 1 if right else -1
                ux, uy = canvasgeo.step45(side * max(0.0, side * (pos.x() - at.x())), pos.y() - at.y(),
                                          abs(self.x(keys[i + side][0]) - at.x()))
                dt = self.t_of(at.x() + ux) - k[0] if ux else 0.0
                dv = self.vv(ci, self.p_of(at.y() + uy, ci)) - k[1] if uy else 0.0
            if right:
                k[4] = min(max(dt, 0), keys[i + 1][0] - k[0])
                k[5] = 0.0 if c["color"] else dv
            else:
                k[2] = max(min(dt, 0), -(k[0] - keys[i - 1][0]))
                k[3] = 0.0 if c["color"] else dv
            d["moved"] = True
            self._paths = None
            self.keysLive.emit(self._changes([ci]))
            self.update()

    def _move_keys(self, d, dt, dp):
        """The selection of the drag d moved by dt (us) and dp (plot values) from where the press found it."""
        for ci, i in self.sel:
            o = d["orig"][ci][i]
            k = self.curves[ci]["keys"][i]
            k[0] = int(round(o[0] + dt))
            if not self.curves[ci]["color"]:
                k[1] = self.vv(ci, self.pv(ci, o[1]) + dp)

    def _changes(self, cis):
        return [(ci, copy.deepcopy(self.curves[ci]["keys"])) for ci in sorted(set(cis))]

    def mouseReleaseEvent(self, e):
        d, self.drag = self.drag, None
        if self._sfix:
            self._sfix = {}
            self._paths = None
        if self.wrapping:
            self.wrap.stop(self.key_point(*d["ref"]) if d and d["kind"] == "keys" else None)
        if d is None:
            return
        if d["kind"] == "band":
            self.band = None
            if not d["moved"]:
                if not d["base"]:
                    self._set_sel(set())
                self.seekRequested.emit(min(max(self.t_of(e.position().x()), 0), self.duration))
            self.update()
        elif d["kind"] == "pan":
            self.glide.release()
        elif d["kind"] == "keys" and d["moved"]:
            self.keysCommitted.emit(self._changes(d["orig"].keys()))
        elif d["kind"] == "keys":
            if not (e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier)):
                self._set_sel({d["ref"]})                  # a plain click picks one of a selection
        elif d["kind"] == "handle" and d["moved"]:
            self.keysCommitted.emit(self._changes([d["ref"][0]]))

    def mouseDoubleClickEvent(self, e):
        if not self.curves or e.button() != Qt.LeftButton:
            return
        pos = e.position()
        t = int(self.snap_t(min(max(self.t_of(pos.x()), 0), self.duration)))
        # the curve passing closest to the click
        ci = self.lane_at(pos.y()) if self.lanes else min(
            range(len(self.curves)),
            key=lambda j: abs(self.y(self.pv(j, self._kv([0, self.value_at(j, t)]))) - pos.y()))
        c = self.curves[ci]
        if any(abs(k[0] - t) < US / self.fps for k in c["keys"]):
            return
        v = self.value_at(ci, t) if c["color"] else self.vv(ci, self.p_of(pos.y(), ci))
        keys = copy.deepcopy(c["keys"])
        keys.append([t, v, 0.0, 0.0, 0.0, 0.0])
        keys.sort(key=lambda k: k[0])
        c["keys"] = keys
        self.sel = {(ci, next(i for i, k in enumerate(keys) if k[0] == t))}
        self.selectionChanged.emit()
        self.keysCommitted.emit(self._changes([ci]))

    def wheelEvent(self, e):
        pos = e.position()
        act = mousebind.pick(self.mouse_area, e, ("zoom_v", "zoom", "scroll", "hscroll"))     # (按鍵行為: Alt, Ctrl, Shift)
        if act is None:
            e.accept()
            return
        if act in ("zoom_v", "zoom"):
            f = 0.8 ** wheel.notch(e)
            if act == "zoom_v":                              # zoom values around the mouse
                a = self.p_of(pos.y(), self.lane_at(pos.y()))
                lo, hi = self.vrange
                self.vrange = (a - (a - lo) * f, a + (hi - a) * f)
            else:                                            # Ctrl: zoom time around the mouse
                self.zoom_time(f, pos.x())
        else:                                                # a notch: a tenth of the view
            pw, ph = max(1, self.width() - self.L - self.R), self._ph()
            shift = act == "hscroll"
            dx, dy = wheel.pixels(e, pw / 10, (pw if shift else ph) / 10)
            if shift:                                        # left / right
                dx, dy = dy if abs(dy) >= abs(dx) else dx, 0.0
            dt = -dx / pw * (self.t1 - self.t0)              # (a touchpad moves both ways at once)
            self.t0, self.t1 = self.t0 + dt, self.t1 + dt
            if self.lanes:                                   # the rows scroll, the values stay
                self.lane_scroll -= dy
                self.clamp_scroll()
            else:
                lo, hi = self.vrange
                dv = dy / ph * (hi - lo)
                self.vrange = (lo + dv, hi + dv)
        self._reanchor_drag()
        self._paths = None
        self.update()
        e.accept()

    def _reanchor_drag(self):
        """The view was zoomed or scrolled by the wheel while a key is dragged: where the key was pressed is where it is in the view now
        (the drag counts the pointer's way from there), so the key stays with the pointer."""
        d = self.drag
        if d is not None and d["kind"] == "keys" and "t_press" in d:
            d["pos"] = QPointF(self.x(d["t_press"]), self.y(d["p_press"], d["ref"][0]))

    def zoom_time(self, f, x):
        """Zoom time by f (below 1: in) around x."""
        a = self.t_of(x)
        span = min(max((self.t1 - self.t0) * f, 4 * US / self.fps), max(self.duration, US) * 20)
        k = (a - self.t0) / max(self.t1 - self.t0, 1)
        self.t0, self.t1 = a - span * k, a - span * k + span

    def event(self, e):
        f = wheel.pinch(e)
        if f is not None:                                    # a touchpad's pinch zooms time
            self.zoom_time(1 / f, e.position().x())
            self._reanchor_drag()
            self._paths = None
            self.update()
            return True
        # claim Delete / X (even with nothing selected: they must not reach the timeline's clips) and Ctrl+A before the window's shortcuts see them
        if e.type() == QEvent.ShortcutOverride:
            if self._is_delete(e):
                e.accept()
                return True
            if e.modifiers() & Qt.ControlModifier and (e.key() == Qt.Key_A or e.key() == Qt.Key_D and self.sel):
                e.accept()
                return True
            if self.sel and self._nudge_of(e):
                e.accept()
                return True
            if self.keys_clipboard and (self.sel and shortcuts.matches("curve.copy", e.key(), e.modifiers())
                                        or CLIPBOARD and self.curves and shortcuts.matches("curve.paste", e.key(), e.modifiers())):
                e.accept()
                return True
        return super().event(e)

    @staticmethod
    def _is_delete(e):
        return e.key() in (Qt.Key_Delete, Qt.Key_Backspace, Qt.Key_X) and not e.modifiers() & ~Qt.ShiftModifier

    @staticmethod
    def _nudge_of(e):
        for cid, df, dv in NUDGES:
            if shortcuts.matches(cid, e.key(), e.modifiers()):
                return df, dv
        return None

    def nudge(self, frames, steps):
        """The selected keys moved by whole frames and by steps of a hundredth of the values shown (one undo step)."""
        if not self.sel:
            return
        lo, hi = self.vrange
        d = {"orig": {ci: copy.deepcopy(self.curves[ci]["keys"]) for ci, _ in self.sel}}
        blo, bhi = self._bounds()
        dt = min(max(frames * US / self.fps, blo), bhi)
        self._move_keys(d, dt, steps * (hi - lo) / 100)
        self._paths = None
        self.keysCommitted.emit(self._changes(d["orig"].keys()))
        self.update()

    def keyPressEvent(self, e):
        n = self._nudge_of(e) if self.sel else None
        if n:
            self.nudge(*n)
            e.accept()
        elif self.keys_clipboard and shortcuts.matches("curve.copy", e.key(), e.modifiers()):
            self.copy_keys()
            e.accept()
        elif self.keys_clipboard and shortcuts.matches("curve.paste", e.key(), e.modifiers()):
            self.paste_keys()
            e.accept()
        elif self._is_delete(e):
            self.delete_selected()
            e.accept()
        elif e.key() == Qt.Key_D and e.modifiers() & Qt.ControlModifier:
            self._set_sel(set())
            e.accept()
        elif e.key() == Qt.Key_A and e.modifiers() & Qt.ControlModifier:
            self._set_sel({(ci, i) for ci, c in enumerate(self.curves) for i in range(len(c["keys"]))})
            e.accept()
        else:
            super().keyPressEvent(e)

    def copy_keys(self):
        """The selected keys, kept with their times from the first one."""
        if not self.sel:
            return
        first = min(self.curves[ci]["keys"][i][0] for ci, i in self.sel)
        CLIPBOARD[:] = []
        for ci in sorted({ci for ci, _ in self.sel}):
            ks = [copy.deepcopy(self.curves[ci]["keys"][i]) for i in sorted(i for cj, i in self.sel if cj == ci)]
            for k in ks:
                k[0] -= first
            CLIPBOARD.append((self.curves[ci]["label"], ks))

    def paste_keys(self):
        """The copied keys at the playhead: onto the curve of the same name, else (one curve copied) the curve of the
        selected key or the first one, else the curves in order. Keys already at those times are replaced."""
        if not CLIPBOARD or not self.curves:
            return
        t0 = int(self.snap_t(self.t))
        names = {c["label"]: ci for ci, c in enumerate(self.curves)}
        free = [ci for ci in range(len(self.curves)) if ci not in {names.get(lab) for lab, _ in CLIPBOARD}]
        targets = []
        for lab, ks in CLIPBOARD:
            ci = names.get(lab)
            if ci is None and free:
                ci = min((ci for ci, _ in self.sel), default=free[0]) if len(CLIPBOARD) == 1 else free[0]
                if ci in free:
                    free.remove(ci)
            if ci is not None:
                targets.append((ci, ks))
        changes, new_sel = {}, set()
        for ci, ks in targets:
            c = self.curves[ci]
            old = c["keys"]
            ref = old[0][1] if old else c["static"]
            add = [copy.deepcopy(k) for k in ks if t0 + k[0] <= self.duration
                   and isinstance(k[1], list) == isinstance(ref, list) and curves.discrete(k[1]) == curves.discrete(ref)]
            for k in add:
                k[0] += t0
            if not add:
                continue
            times = {k[0] for k in add}
            keys = sorted([copy.deepcopy(k) for k in old if k[0] not in times] + add, key=lambda k: k[0])
            for n, k in enumerate(keys):                   # (a handle does not reach past its neighbour)
                if n + 1 < len(keys):
                    k[4] = min(k[4], keys[n + 1][0] - k[0])
                if n:
                    k[2] = max(k[2], -(k[0] - keys[n - 1][0]))
            changes[ci] = keys
            new_sel |= {(ci, n) for n, k in enumerate(keys) if k[0] in times}
        if not changes:
            return
        for ci, keys in changes.items():
            self.curves[ci]["keys"] = keys
        self._paths = None
        self.sel = new_sel
        self.selectionChanged.emit()
        self.keysCommitted.emit(self._changes(changes))
        self.update()

    def contextMenuEvent(self, e):
        kind, ref, _ = self._hit(e.pos())
        if kind != "key":
            return
        if ref not in self.sel:
            self._set_sel({ref})
        menu = QMenu(self)
        for text, how in ((tr("線性"), "linear"), (tr("自動貝茲"), "auto"), (tr("水平把手"), "flat")):
            menu.addAction(text).triggered.connect(lambda _=False, h=how: self.set_interpolation(h))
        menu.exec(e.globalPos())

    def set_interpolation(self, how):
        """The handles of the selected keys: 線性 none, 自動貝茲 along the line through the neighbours (the ends flat), 水平把手 flat."""
        changes = {}
        for ci, i in sorted(self.sel):
            c = self.curves[ci]
            keys = changes.setdefault(ci, copy.deepcopy(c["keys"]))
            k = keys[i]
            if curves.discrete(k[1]):
                continue
            prev = keys[i - 1] if i > 0 else None
            nxt = keys[i + 1] if i + 1 < len(keys) else None
            if how == "linear":
                k[2:6] = [0.0, 0.0, 0.0, 0.0]
                continue
            slope = 0.0
            if how == "auto" and prev and nxt and not c["color"] and not isinstance(k[1], list):
                slope = (nxt[1] - prev[1]) / max(nxt[0] - prev[0], 1)
            k[2:6] = [0.0, 0.0, 0.0, 0.0]
            if prev:
                dt = (prev[0] - k[0]) / 3
                k[2], k[3] = dt, (0.0 if c["color"] else slope * dt)
            if nxt:
                dt = (nxt[0] - k[0]) / 3
                k[4], k[5] = dt, (0.0 if c["color"] else slope * dt)
        old = {ci: self.curves[ci]["keys"] for ci in changes}
        if all(changes[ci] == old[ci] for ci in changes):
            return
        for ci, keys in changes.items():
            self.curves[ci]["keys"] = keys
        self._paths = None
        self.keysCommitted.emit(self._changes(changes))
        self.update()

    def delete_selected(self):
        if not self.sel:
            return
        touched = {ci for ci, _ in self.sel}
        changes = []
        for ci in sorted(touched):
            gone = {i for cj, i in self.sel if cj == ci}
            changes.append((ci, [copy.deepcopy(k) for i, k in enumerate(self.curves[ci]["keys"]) if i not in gone]))
        self._set_sel(set())
        self.keysCommitted.emit(changes)               # an empty list means "no keyframes"


class CurveEditor(QWidget):
    keysChanged = Signal(str, list, bool)          # clip id, [(group, key, keys, value if none)], final
    seekRequested = Signal(float)                  # clip time, us
    addAtPlayhead = Signal(str, list)              # clip id, [(group, key)]
    keyJump = Signal(int)                          # -1 previous keyframe, +1 next (playhead)

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        self.split = QSplitter(Qt.Vertical)             # the parameters | the curves: drag the line between
        self.split.setChildrenCollapsible(False)
        outer.addWidget(self.split)
        self.params = QListWidget()
        self.params.setMinimumHeight(40)
        self.params.itemChanged.connect(self._ticked)
        self.split.addWidget(self.params)
        rest = QWidget()
        self.split.addWidget(rest)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([118, 600])
        lay = QVBoxLayout(rest)
        lay.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.norm = QCheckBox(tr("正規化"))
        self.norm.setToolTip(tr("每條曲線拉到同樣高度；取消則共用一個數值軸"))
        self.norm.setChecked(True)
        self.norm.toggled.connect(lambda on: self.canvas.set_normalize(on))
        only = QPushButton(tr("只看有關鍵幀的"))
        only.clicked.connect(self._only_animated)
        fit = QPushButton(tr("全部顯示"))
        fit.clicked.connect(lambda: self.canvas.fit())
        self.rows_btn = QPushButton(tr("分行"))
        self.rows_btn.setCheckable(True)
        self.rows_btn.setToolTip(tr("每個參數一行、各有自己的軸（像 Premiere 的效果控制）；取消則全疊在一起"))
        self.speed_btn = QPushButton(tr("速度", "curve"))
        self.speed_btn.setCheckable(True)
        self.speed_btn.setEnabled(False)
        self.rows_btn.toggled.connect(self._lanes_toggled)
        self.speed_btn.toggled.connect(lambda on: self.canvas.set_speed(on))
        top.addWidget(self.rows_btn)
        top.addWidget(self.speed_btn)
        top.addWidget(self.norm)
        self.typing = False                 # a value is being typed (set, not moved, on 批量's keys)
        self.batch = QCheckBox(tr("一起修改"))
        self.batch.setChecked(True)
        self.batch.setStyleSheet(theme.sheet("QCheckBox { color: @info; }"))
        self.batch.toggled.connect(lambda _on: self._show_links())
        self.batch.hide()
        top.addWidget(self.batch)
        top.addStretch()
        top.addWidget(only)
        top.addWidget(fit)
        lay.addWidget(ToolbarScroll(top))               # (the rows of buttons scroll sideways in a narrow panel)
        self.canvas = CurveCanvas()
        self.canvas.keysLive.connect(lambda ch: self._emit(ch, False))
        self.canvas.keysCommitted.connect(lambda ch: self._emit(ch, True))
        self.canvas.seekRequested.connect(self.seekRequested)
        self.canvas.selectionChanged.connect(self._show_key)
        lay.addWidget(self.canvas, 1)

        form = QFormLayout()
        row = QHBoxLayout()
        self.time = SpinBox()
        self.time.setDecimals(3)
        self.time.setSuffix(" s")
        self.time.setRange(0, 1e6)
        self.time.setSingleStep(1 / 60)
        self.value = SpinBox()
        self.value.setDecimals(3)
        self.value.setRange(-1e6, 1e6)
        for s in (self.time, self.value):
            s.setKeyboardTracking(False)
        self.time.edited.connect(self._time_typed)
        self.value.edited.connect(self._value_typed)
        row.addWidget(self.time)
        row.addWidget(QLabel(tr("數值", "curve")))
        row.addWidget(self.value)
        form.addRow(tr("時間", "curve"), row)
        brow = QHBoxLayout()
        self.bezier = QLineEdit()
        self.bezier.setPlaceholderText(tr("cubic-bezier，例：0.42, 0, 0.58, 1"))
        self.bezier.returnPressed.connect(self._apply_bezier)
        apply = QPushButton(tr("套用"))
        apply.clicked.connect(self._apply_bezier)
        brow.addWidget(self.bezier, 1)
        brow.addWidget(apply)
        form.addRow(tr("曲線", "curve"), brow)
        grid = QGridLayout()
        for i, (name, spec) in enumerate(PRESETS):
            b = QPushButton(tr(name))
            b.clicked.connect(lambda _=False, s=spec: self._set_bezier(s))
            grid.addWidget(b, 0, i)
        mine = QPushButton(tr("我的曲線"))
        mine.setToolTip(tr("在「工具 > cubic-bezier 編輯器」存的曲線"))
        mine.setMenu(QMenu(mine))
        mine.menu().aboutToShow.connect(lambda: self._fill_mine(mine.menu()))
        grid.addWidget(mine, 0, len(PRESETS))
        eases = QPushButton(tr("緩動"))
        eases.setMenu(QMenu(eases))
        eases.menu().aboutToShow.connect(lambda: self._fill_eases(eases.menu()))      # (the pictures take the theme's colour of the day)
        grid.addWidget(eases, 0, len(PRESETS) + 1)
        form.addRow("", ToolbarScroll(grid))
        lay.addLayout(form)
        acts = QHBoxLayout()
        for text, d, tip in (("◀", -1, tr("上一個關鍵幀")), ("▶", 1, tr("下一個關鍵幀"))):
            b = QPushButton(text)
            b.setFixedWidth(30)
            b.setToolTip(tip + tr("（播放頭跳過去）"))
            b.clicked.connect(lambda _=False, d=d: self.keyJump.emit(d))
            acts.addWidget(b)
        add = QPushButton(tr("在播放頭新增"))
        add.setToolTip(tr("替勾選的每個參數在播放頭加一個關鍵幀"))
        add.clicked.connect(lambda: self.clip and self.addAtPlayhead.emit(
            self.clip["id"], [(g, k) for g, k, *_ in self.shown]))
        delete = QPushButton(tr("刪除選取的關鍵幀"))
        delete.clicked.connect(self.canvas.delete_selected)
        acts.addWidget(add)
        acts.addWidget(delete)
        lay.addWidget(ToolbarScroll(acts))
        self.hint = QLabel("")
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet(theme.sheet("color: @text_muted;"))
        lay.addWidget(self.hint)
        self.clip = None
        self.fps = 60.0
        self.t = 0
        self.rows = []               # every parameter of the clip
        self.checked = set()         # (group, key) ticked; kept from clip to clip
        self.shown = []              # rows ticked, in list order
        self.links = (0, 0, {})      # (other clips selected, those with alike keys, {(group, key): {key index: n}})
        self.set_clip(None, 0, 60.0)

    def _lanes_toggled(self, on):
        self.canvas.set_lanes(on)
        self.norm.setEnabled(not on)               # (every row is normalised on its own)
        self.speed_btn.setEnabled(on)
        if not on:
            self.speed_btn.setChecked(False)

    # -- state ------------------------------------------------------------------------------------
    def set_clip(self, c, t, fps):
        """Show clip c (or nothing) at clip time t."""
        same = c is not None and self.clip is not None and c["id"] == self.clip["id"]
        self.clip, self.fps, self.t = c, fps, t
        self.setEnabled(c is not None)
        rows = param_rows(c, choices=True) if c else []
        if [r[:2] for r in rows] != [r[:2] for r in self.rows] or not same:
            self.rows = rows
            names = {r[:2] for r in rows}
            if not same and not (self.checked & names):
                animated = {(g, k) for g, k, *_ in rows if curves.is_animated(holder(c, g).get(k))}
                self.checked |= animated or ({rows[0][:2]} if rows else set())
            self._fill_list()
            self._refresh(fit=True)
            return
        self._label_list()
        self._refresh(fit=False)

    def set_time(self, c, t):
        """Playhead moved: only the red line moves unless the clip changed."""
        if c is None or self.clip is None or c["id"] != self.clip["id"]:
            self.set_clip(c, t, self.fps)
            return
        self.t = t
        self.canvas.t = t
        self.canvas.update()

    def _fill_list(self):
        self.params.blockSignals(True)
        self.params.clear()
        for g, k, lab, *_ in self.rows:
            it = QListWidgetItem(lab)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if (g, k) in self.checked else Qt.Unchecked)
            it.setData(Qt.UserRole, (g, k))
            self.params.addItem(it)
        self.params.blockSignals(False)
        self._label_list()

    def _label_list(self):
        """● marks animated parameters; ticked ones take their curve's colour."""
        self.params.blockSignals(True)
        slot = 0
        for i, (g, k, lab, *_) in enumerate(self.rows):
            it = self.params.item(i)
            anim = curves.is_animated(holder(self.clip, g).get(k)) if self.clip else False
            it.setText(("● " if anim else "    ") + lab)
            if (g, k) in self.checked:
                it.setForeground(QColor(CURVE_COLORS[slot % len(CURVE_COLORS)]))
                slot += 1
            else:
                it.setForeground(theme.q("text"))
        self.params.blockSignals(False)

    def _ticked(self, it):
        gk = tuple(it.data(Qt.UserRole))
        if it.checkState() == Qt.Checked:
            self.checked.add(gk)
        else:
            self.checked.discard(gk)
        self._label_list()
        self._refresh(fit=True)

    def _only_animated(self):
        if not self.clip:
            return
        anim = {(g, k) for g, k, *_ in self.rows if curves.is_animated(holder(self.clip, g).get(k))}
        if not anim:
            self.hint.setText(tr("這個片段沒有關鍵幀"))
            return
        self.checked -= {r[:2] for r in self.rows}
        self.checked |= anim
        self._fill_list()
        self._refresh(fit=True)

    def show_only(self, picked):
        """Show the curves of these (group, key) parameters - every animated one when none is named."""
        names = {r[:2] for r in self.rows} & set(picked)
        if not names:
            self._only_animated()
            return
        self.checked -= {r[:2] for r in self.rows}
        self.checked |= names
        self._fill_list()
        self._refresh(fit=True)

    def _refresh(self, fit):
        c = self.clip
        self.shown = [r for r in self.rows if r[:2] in self.checked] if c else []
        specs = []
        for slot, (g, k, lab, factor, default) in enumerate(self.shown):
            p = holder(c, g).get(k, default)
            keys = p["keys"] if curves.is_animated(p) else []
            specs.append({"label": lab, "factor": factor, "keys": keys, "slot": slot,
                          "static": p if not keys else default})
        self.canvas.set_curves(specs, c["duration_us"] if c else 1, self.fps, self.t, keep_view=not fit)
        self._show_links()
        self._show_key()

    def set_links(self, others, linked, links):
        """批量: others other clips are selected, linked of them have keyframes alike this
        clip's; links {(group, key): {key index: how many clips}} (keybatch.match)."""
        self.links = (others, linked, links)
        self._show_links()

    def batch_on(self):
        return self.links[1] > 0 and self.batch.isChecked()

    def _show_links(self):
        others, linked, links = self.links
        self.batch.setVisible(others > 0)
        self.batch.setEnabled(linked > 0)
        self.batch.setText(tr("一起修改另外 {n} 個片段").format(n=linked) if linked else tr("其他選取的片段沒有同時間的關鍵幀"))
        self.batch.setToolTip(tr("多選時，其他片段在同一參數、相差一幀內的關鍵幀（藍框，數值不同也算）會跟著一起改："
                              "移動、改曲線、刪除、新增；拖曳數值時各自加減一樣多，輸入數值時全部設成那個數值"))
        on = linked > 0 and self.batch.isChecked()
        self.canvas.linked = {ci: links.get(r[:2], {}) for ci, r in enumerate(self.shown)} if on else {}
        self.canvas.update()

    def _single(self):
        cv = self.canvas
        if len(cv.sel) != 1:
            return None
        ci, i = next(iter(cv.sel))
        return ci, i

    def _show_key(self):
        """Time / value fields: a selection's shared value, or "--" where they differ (typing
        sets every selected keyframe)."""
        cv = self.canvas
        sel = sorted(cv.sel)
        one = self._single()
        keys = [cv.curves[ci]["keys"][i] for ci, i in sel]
        numeric = [(ci, i) for ci, i in sel if not cv.curves[ci]["color"]]
        one_per_curve = len({ci for ci, _ in sel}) == len(sel)
        self.time.setEnabled(bool(sel) and one_per_curve)
        self.value.setEnabled(bool(numeric))
        if sel:
            times = {round(k[0] / US, 3) for k in keys}
            self.time.show_value(times.pop()) if len(times) == 1 else self.time.show_mixed()
            vals = {round(cv.curves[ci]["keys"][i][1] * cv.curves[ci]["factor"], 3) for ci, i in numeric}
            if vals:
                self.value.show_value(vals.pop()) if len(vals) == 1 else self.value.show_mixed()
        if one is not None:
            ci, i = one
            ks = cv.curves[ci]["keys"]
            if i + 1 < len(ks):
                x1, y1, x2, y2 = curves.segment_bezier(ks[i], ks[i + 1])
                self.bezier.setText(f"{x1:.3g}, {y1:.3g}, {x2:.3g}, {y2:.3g}")
                self.hint.setText("")
            else:
                self.bezier.clear()
                self.hint.setText(tr("{name}：最後一個關鍵幀之後沒有曲線").format(name=cv.curves[ci]["label"]))
        elif sel:
            segs = {curves.segment_bezier(cv.curves[ci]["keys"][i], cv.curves[ci]["keys"][i + 1])
                    for ci, i in sel if i + 1 < len(cv.curves[ci]["keys"])}
            if len(segs) == 1:
                x1, y1, x2, y2 = segs.pop()
                self.bezier.setText(f"{x1:.3g}, {y1:.3g}, {x2:.3g}, {y2:.3g}")
            else:
                self.bezier.setText("--" if segs else "")
            self.hint.setText("")
        else:
            self.bezier.clear()
            self.hint.setText("")

    def select_param(self, group, key):
        """Show this parameter's curve too (e.g. after its ◆ was clicked in the inspector)."""
        if (group, key) in self.checked or (group, key) not in {r[:2] for r in self.rows}:
            return
        self.checked.add((group, key))
        self._fill_list()
        self._refresh(fit=True)

    # -- edits ------------------------------------------------------------------------------------
    def _emit(self, changes, final):
        """changes: [(curve index, keys)] from the canvas."""
        if not self.clip:
            return
        out = []
        for ci, keys in changes:
            g, k = self.shown[ci][:2]
            old = self.canvas.curves[ci]
            keep = old["keys"][0][1] if old["keys"] else old["static"]
            if not keys and final:
                # the value the last keyframe had, so deleting it does not jump
                cur = holder(self.clip, g).get(k)
                keep = cur["keys"][0][1] if curves.is_animated(cur) else keep
            out.append((g, k, keys, keep))
        self.keysChanged.emit(self.clip["id"], out, final)
        if final:
            self._show_key()

    def _typed(self, change):
        """Apply change(curve, key) to every selected keyframe, as one edit."""
        cv = self.canvas
        if not cv.sel:
            return
        changed = {}
        for ci, i in sorted(cv.sel):
            keys = changed.setdefault(ci, copy.deepcopy(cv.curves[ci]["keys"]))
            change(cv.curves[ci], keys[i])
        self._emit(sorted(changed.items()), True)

    def _time_typed(self, v):
        t = int(self.canvas.snap_t(v * US))
        self._typed(lambda c, k: k.__setitem__(0, t))

    def _value_typed(self, v):
        self.typing = True                  # (批量: the other clips' keyframes are set to it too)
        try:
            self._typed(lambda c, k: None if c["color"] else k.__setitem__(1, v / c["factor"]))
        finally:
            self.typing = False

    saved_curves = staticmethod(lambda: [])          # () -> [{name, value}] (toolsdata, set by the window)

    @staticmethod
    def ease_icon(spec, size=36):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        m = 5
        w = size - 2 * m
        path = QPainterPath(QPointF(m, m + w))
        path.cubicTo(m + spec[0] * w, m + (1 - spec[1]) * w, m + spec[2] * w, m + (1 - spec[3]) * w, m + w, m)
        p.setPen(QPen(theme.q("text_muted"), 1))
        p.drawRect(QRectF(m, m, w, w))
        p.setPen(QPen(theme.q("accent"), 2))
        p.drawPath(path)
        p.end()
        return QIcon(pm)

    def _fill_eases(self, menu):
        """緩動: the easings of easings.net (Sine to Back) as in, out and in-out, each with a picture of its curve."""
        menu.clear()
        for name, trio in EASES:
            sub = menu.addMenu(name)
            for side, n in EASE_SIDES:
                sub.addAction(self.ease_icon(trio[n]), tr(side), lambda s=trio[n]: self._set_bezier(s))

    def _fill_mine(self, menu):
        self._fill_mine_into(menu, self._set_bezier)

    def _fill_mine_into(self, menu, apply):
        """The curves saved in 工具 > cubic-bezier 編輯器 as menu items that call apply(spec)."""
        menu.clear()
        for c in self.saved_curves():
            menu.addAction(c["name"], lambda v=c["value"]: apply(tuple(v)))
        if menu.isEmpty():
            menu.addAction(tr("（還沒有：在 工具 > cubic-bezier 編輯器 存）")).setEnabled(False)

    def _set_bezier(self, spec):
        cv = self.canvas
        targets = [(ci, i) for ci, i in sorted(cv.sel) if i + 1 < len(cv.curves[ci]["keys"])]
        if not targets:
            self.hint.setText(tr("先選一個後面還有關鍵幀的關鍵幀"))
            return
        changed = {}
        for ci, i in targets:
            keys = changed.setdefault(ci, copy.deepcopy(cv.curves[ci]["keys"]))
            curves.apply_bezier(keys[i], keys[i + 1], *spec)
        self._emit(sorted(changed.items()), True)

    def _apply_bezier(self):
        if self.bezier.text().strip() == "--":
            return
        try:
            self._set_bezier(curves.parse_bezier(self.bezier.text()))
        except ValueError as exc:
            self.hint.setText(str(exc))
