"""Effects: the filters on the selected clip (or the filter of a filter clip).
With several clips selected (批量) the picture ones are edited together: when their effects are
the same filters in the same order the form is the main clip's and every change goes to all of
them (a value they do not share shows as --); when not, only 新增效果 is offered, and it (or a
filter dropped in the panel) replaces all their effects with the new one.

Each effect has its switch, name, order buttons, its 混合程度 (how much of its result shows over
the picture it was given, 0 - 100 %), its parameters (every value can be
keyframed with ◆, like the clip's own; on / off, menus and shapes hold until their next keyframe)
and an optional mask that limits where it works. Its ⠿ grip drags it: to another place in the
list, or onto a clip (timeline, layers) to copy it there with its settings, or onto an empty spot
of the timeline for a filter clip of it; filters of the VFX tab can be dropped in the list too.
Dropped onto an effect with Alt held, a filter (or an effect) takes that effect's place instead,
keeping its values when the parameters line up (edit.swap_filter): a filter whose file is gone
swapped for its built-in version, say.
The parameters come from the filter file's `// @param` lines (see filters/FORMAT.md), so
the form of a user's filter is built the same way as a built-in one.
A colour can come from a picture, a video or a compound instead (its source menu); a number
(float) has 使用遮罩: it is then that number times the source's brightness at each pixel. Either
source is placed on the clip as a mask is (編輯位置; 編輯區域 for a video's or a compound's time).

Selecting other clips whose effects make the same form keeps the form: its widgets are keyed by
the shown clip's effect ids again, and what its buttons hold (the ids of the clip it was built
for) is put through _real on its way in.
"""
import json
import os
import types

from shiboken6 import isValid
from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QDrag
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QMenu,
                               QPlainTextEdit, QPushButton, QToolButton, QVBoxLayout, QWidget)

from .. import theme
from .. import assets, components, curves, edit, fx, gizmos, menugroups, nodegraph, project, racklinks
from ..i18n import N_, tr
from .colorpick import pick_color, qcolor, rgba
from .inspector import (MASK_NAMES, PARAMS, ComboBox, Inspector, SpinBox, hard_limits, key_button, kind_tag, mark_bound,
                        section)
from .mediapick import pick_button
from .segtabs import SegTabs
from .curvefield import CurveField
from .gradientbar import GradientEditor
from .vfx_panel import FX_MIME, effect_mime
from . import icons, linkmark, look, searchbox, softdrag

DEBOUNCE_MS = 350
SOURCE_NAMES = ((N_("顏色"), None), (N_("圖片"), "image"), (N_("影片"), "video"), (N_("複合片段"), "compound"), (N_("軌道"), "track"))


def step_for(p):
    if getattr(p, "step", None):
        return p.step
    span = p.hi - p.lo
    if p.type == "int":
        return 1.0
    return 0.01 if span <= 10 else 0.1 if span <= 100 else 1.0


MIXED = object()                                # the clips' values are not the same


def show_sound(box, sounds, value):
    """Menu box showing the sound `value` (nodegraph.sound_value; MIXED) among `sounds`, [(level id, name,
    [(channel id, label)])] - filled again only when what it lists changes."""
    items = [(tr("（還沒選）"), "")] + [(f"{name} · {label}", nodegraph.sound_value(kid, cid))
                                  for kid, name, channels in sounds for cid, label in channels]
    if value is not MIXED and all(v != value for _t, v in items):
        items.append((tr("（已經不在）"), value))                 # (a track that was deleted, or another project's)
    box.blockSignals(True)
    if [(box.itemText(i), box.itemData(i)) for i in range(box.count())] != items:
        box.clear()
        for text, v in items:
            box.addItem(text, v)
    box.setCurrentIndex(-1 if value is MIXED else next(i for i, (_t, v) in enumerate(items) if v == value))
    box.blockSignals(False)


def alike(values):
    """The value every clip has (numbers within a hair), else MIXED."""
    def same(a, b):
        if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
            return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return abs(a - b) < 1e-9
        return a == b
    return values[0] if all(same(values[0], v) for v in values[1:]) else MIXED


def set_checks(cb, states):
    """A checkbox showing states of several clips: half checked when they are not the same
    (a click then turns them all on)."""
    mixed = len(set(states)) > 1
    cb.setTristate(mixed)
    cb.setCheckState(Qt.PartiallyChecked if mixed else Qt.Checked if states and states[0] else Qt.Unchecked)


class Grip(QLabel):
    """⠿ on an effect's title row: drags what mime() gives (the effect, its box as the picture)."""

    def __init__(self, mime):
        super().__init__("⠿")
        self.mime = mime
        self.press = None
        self.setCursor(Qt.OpenHandCursor)
        self.setStyleSheet(theme.sheet("font-size: 16px; padding: 0 2px; color: @text_muted;"))
        self.setToolTip(tr("拖曳：在清單裡調整順序；拖到時間軸或圖層上的片段＝把這個效果（連同設定）複製過去；"
                           "拖到時間軸的空白處＝做成效果片段"))

    def mousePressEvent(self, e):
        self.press = e.position().toPoint() if e.button() == Qt.LeftButton else None

    def mouseReleaseEvent(self, e):
        self.press = None

    def mouseMoveEvent(self, e):
        if self.press is None or (e.position().toPoint() - self.press).manhattanLength() < QApplication.startDragDistance():
            return
        self.press = None
        md = self.mime()
        if md is None:
            return
        drag = QDrag(self)
        drag.setMimeData(md)
        pic = self.parentWidget().grab()
        if pic.height() > 60:
            pic = pic.copy(0, 0, pic.width(), 40)
        drag.setPixmap(pic)
        drag.setHotSpot(self.mapTo(self.parentWidget(), e.position().toPoint()))
        softdrag.exec_drag(drag, Qt.CopyAction | Qt.MoveAction, Qt.CopyAction)


class EffectsPanel(QWidget):
    addRequested = Signal(list, str)                # clip ids, filter ref
    vfxRequested = Signal(list, str)                # clip ids, VFX Node id ("": a new one): a node effect that uses it
    pathVfxRequested = Signal(list)                 # clip ids: a 路徑效果 that uses a new VFX Node
    browseRequested = Signal(list)                  # clip ids: pick a filter file
    # the effect edits name the clips they apply to and the main clip's effect id (the others'
    # are the same filter at the same place)
    removeRequested = Signal(list, str)             # clip ids, effect id
    enabledChosen = Signal(list, str, bool)
    moveRequested = Signal(list, str, int)          # clip ids, effect id, -1 / +1
    maskKindChosen = Signal(list, str, object)      # clip ids, effect id, kind or None
    overscanChosen = Signal(list, str, object)      # clip ids, effect id, 延伸範圍 of a node effect ("auto" or % of the frame)
    linearChosen = Signal(list, str, bool)          # clip ids, effect id, 線性光 of a node effect on / off
    maskInvertChosen = Signal(list, str, bool)
    maskEditChanged = Signal()                      # 編輯遮罩 / 編輯位置 switched: self.mask_edit, self.source_edit
    ghostChosen = Signal(bool, float)               # 顯示被遮住的部分 (shared with the 遮罩 tab's): on, opacity 0 - 1
    sourceKindChosen = Signal(list, str, str, object)   # clip ids, effect id, colour param, "image" / "video" /
                                                        # "compound" or None (its own colour)
    sourceMediaChosen = Signal(list, str, str, str)     # clip ids, effect id, colour param, file / compound id ("": browse)
    sourceRegionChanged = Signal()                  # 編輯區域 of a colour source switched: self.source_region
    paramEdited = Signal(list, str, str, object)    # clip ids, group, key, value
    keyToggled = Signal(list, str, str)
    liveEdited = Signal(list, str, str, object)
    liveCancelled = Signal()                 # a colour being picked was given up: show what is there
    backdropChosen = Signal(list, object, object)   # clip ids, 套用至背景 (or None), 隱藏本體 (or None)
    shapeChosen = Signal(list, str, str, object, object)   # clip ids, effect id, shape node, shape id or None, colour or None
    nodesRequested = Signal(str)                    # effect id: open the node editor on this node effect
    presetUseRequested = Signal(list, str)          # clip ids, a Library 效果預設 file: its effects go on them (the path effect menu's 我的預設)
    presetRequested = Signal(str)                   # effect id: this effect goes to the Library's 效果預設 (a 路徑效果's 存成預設)
    vfxSaveRequested = Signal(str)                  # effect id: this clip's node effect becomes a VFX Node (shared by every clip that uses it)
    mergeRequested = Signal()                       # 合併成節點: the main clip's effects into one node effect (main_window asks which)
    docRequested = Signal()
    revealFilter = Signal(str)                      # filter ref: show its file
    effectDropped = Signal(list, str, int)          # clip ids, what FX_MIME carries, place in the chain
    effectsDropped = Signal(list, str)              # clip ids whose effects are not alike, what FX_MIME carries
    effectSwapped = Signal(list, str, str)          # clip ids, effect id, what FX_MIME carries (Alt-drop on it)

    def __init__(self, parent=None, sharing=True):
        """sharing: the window has the project's VFX Nodes, the Library's 效果預設 and effect files (KiaseDesign has none of them: nothing of
        them is offered)."""
        super().__init__(parent)
        self.sharing = sharing
        self.setMinimumWidth(300)
        self.user_filters = []                      # [(name, path)] from the user's Library
        self.vfx_nodes = []                         # [(id, name)] of the project's VFX Nodes
        self.path_vfx = frozenset()                 # the ids of those that are 路徑效果
        self.path_presets = []                      # [(name, path)] of the Library's 效果預設 that hold a 路徑效果
        self.clip_id = None
        self.clip = None                            # the main clip of the form as last shown (what a drag copies)
        self.clips = []                             # the clips the form edits, the main one first
        self.ids = []                               # the picture clips of the selection
        self.menu_extender = None                   # f(menu, clip ids, number prop): the binding entries of a number's menu
        self.boxes = []                             # the effects' boxes, in order
        self.mask_edit = None                       # effect id whose mask the preview edits (編輯遮罩)
        self.mask_ghost, self.ghost_opacity = True, 0.3     # 顯示被遮住的部分 (the window keeps it the 遮罩 tab's)
        self.gizmo_edit = None                      # effect id whose handles the preview shows (編輯控制點, gizmos.py)
        self.source_edit = None                     # (effect id, colour param) whose source the preview places (編輯位置)
        self.source_region = None                   # (effect id, colour param) whose 編輯區域 shows on the timeline
        self.media = {"image": [], "video": [], "compound": [], "track": []}    # [(path / id, name)] sources can show
        self.sounds = []                            # [(level id, name, [(channel id, label)])] a "sound" parameter can be
        self.shape = None
        self._last = ([], 0, 30)
        self.built = []                             # the effect ids the form was built with
        self.alias = {}                             # those -> the shown clip's effect ids
        self.widgets = {}
        self.pending = {}
        self.timer = QTimer(self, singleShot=True, interval=DEBOUNCE_MS)
        self.timer.timeout.connect(self._paused)
        self.held = lambda: False        # whether the mouse is still down on a change (the window says)
        self.collapsed = set()                      # effect ids folded to their head row (this session)
        self.panel_open = {}                        # (effect id, @panel name): open (this session)
        self.param_rows = {}                        # (effect id, param name): its row (greyed when @enable says)
        lay = QVBoxLayout(self)
        self.header = QWidget()                     # 效果 and 新增效果: kept above the scrolling form (main_window)
        hl = QVBoxLayout(self.header)
        hl.setContentsMargins(9, 9, 9, 0)
        hl.addWidget(section(tr("效果")))
        self.category = "visual"                    # which kind of effect the form lists and 新增效果 adds, of a clip that has two (a shape: 視覺 / 路徑)
        self.outline = False                        # whether every clip of the form is an outline (a shape or pen path): then there are two kinds
        self.cat_bar = QWidget()
        cl = QHBoxLayout(self.cat_bar)
        cl.setContentsMargins(0, 0, 0, 0)
        self.cat_seg = SegTabs([("visual", tr("視覺")), ("path", tr("路徑"))], self.category)
        self.cat_seg.changed.connect(self._set_category)
        cl.addWidget(self.cat_seg)
        self.cat_bar.hide()
        hl.addWidget(self.cat_bar)
        bar = QHBoxLayout()
        self.add_btn = QToolButton()
        self.add_btn.setText(tr("＋ 新增效果"))
        self.add_btn.setPopupMode(QToolButton.InstantPopup)
        self.add_btn.setMenu(QMenu(self.add_btn))
        self.add_btn.menu().aboutToShow.connect(self._fill_menu)
        doc = QPushButton(tr("效果寫法說明"))
        doc.setToolTip(tr("自己用 GLSL 寫效果的格式、參數與範例"))
        doc.clicked.connect(self.docRequested)
        bar.addWidget(self.add_btn)
        self.merge_btn = QPushButton(tr("合併成節點…"))
        self.merge_btn.setToolTip(tr("把這個片段的幾個效果合併成一個節點效果（會問你要合併哪些）"))
        self.merge_btn.clicked.connect(self.mergeRequested)
        bar.addWidget(self.merge_btn)
        bar.addStretch(1)
        bar.addWidget(doc)
        hl.addLayout(bar)
        self.body = QWidget()
        lay.addWidget(self.body)
        lay.addStretch(1)
        self.drop_line = QFrame(self)               # where a dragged effect would go
        self.drop_line.setStyleSheet(f"background: {theme.hex('info')};")
        self.drop_line.setFixedHeight(3)
        self.drop_line.hide()
        self.swap_frame = QFrame(self)              # the effect an Alt-drop would replace
        self.swap_frame.setStyleSheet(theme.sheet("border: 2px solid @info; background: transparent;"))
        self.swap_frame.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.swap_frame.hide()
        self.setAcceptDrops(True)
        self._build(None)

    # -- the menu of filters ----------------------------------------------------------------------
    def set_path_presets(self, presets):
        self.path_presets = list(presets)

    def set_user_filters(self, filters):
        self.user_filters = list(filters)

    def _set_category(self, key):
        if key != self.category:
            self.category = key
            self.show_clips(*self._last)

    def show_category(self, key):
        """視覺 or 路徑, of the clips shown or (the panel is hidden: it shows them later) about to be."""
        if self.outline:
            self._set_category(key)
        else:
            self.category = key                     # (show_clips takes it back when they have but one kind)

    def _shown(self, e):
        """Whether effect e is listed in the category the form shows (a clip with only one kind lists them all)."""
        return not self.outline or (e["filter"] == fx.PATHFX) == (self.category == "path")

    def _fill_menu(self):
        menu = self.add_btn.menu()
        menu.clear()
        if self.outline and self.category == "path":            # (the path effects: one so far, its nodes are the choices)
            menu.addAction(tr("路徑效果（用節點編輯器組合）"), lambda: self._add(fx.PATHFX)).setToolTip(fx.words(fx.PATHFX_DEF, fx.PATHFX_DEF.description))
            if self.sharing:
                self._vfx_menu(menu, tr("路徑效果（VFX Node）"), [n for n in self.vfx_nodes if n[0] in self.path_vfx],
                               lambda: self._to_targets(self.pathVfxRequested))
            menu.addSeparator()
            from .. import nodemenu
            box = searchbox.install(menu, self._add, tr("搜尋路徑效果…"))
            presets = menu.addMenu(tr("路徑預設"))
            for key, name, _chain in fx.PATH_PRESETS:
                ref = f"{fx.PATHFX}:@{key}"
                presets.addAction(tr(name), lambda _=False, ref=ref: self._add(ref))
                box.add(tr("路徑預設"), tr(name), ref, also=("路徑預設", name))
            if self.sharing:
                mine = menu.addMenu(tr("我的預設（Library）"))
                for name, path in self.path_presets:
                    mine.addAction(name, lambda _=False, path=path: self.targets() and (self.add_btn.menu().hide(), self.presetUseRequested.emit(self.targets(), path)))
                if not self.path_presets:
                    mine.addAction(tr("（用效果框的「存成預設…」存一個）")).setEnabled(False)
            menu.addSeparator()
            direct = [o for o in nodegraph.SINGLE_OPS if o not in ("measure", "iteration", "loop_in", "loop_out", "for_in", "for_out", "point_count", "vertices")] + ["tile"]     # (平鋪 does with the pattern alone)
            for entry in nodemenu.VECTOR:
                if not (isinstance(entry, tuple) and entry[0] == "menu"):
                    continue
                _kind, label, items = entry
                sub = menu.addMenu(tr(label))
                for it in items:
                    if not (isinstance(it, tuple) and it[0] == "node"):       # (a filter such as 隨機值: no path effect of its own)
                        continue
                    _k, name, spec = it
                    if spec.get("op") in direct:
                        ref = f"{fx.PATHFX}:{spec['op']}"
                        short = name.split("（")[0]
                        sub.addAction(tr(short), lambda _=False, ref=ref: self._add(ref))
                        box.add(tr(label), tr(short), ref, also=(label, short))
            searchbox.finish(box)
            return
        box = searchbox.install(menu, self._add, tr("搜尋效果…"))
        nodes = [n for n in self.vfx_nodes if n[0] not in self.path_vfx]
        if nodes and self.sharing:
            self._vfx_menu(menu, tr("節點效果（VFX Node）"), nodes, lambda: self._add_vfx(""))
        elif self.sharing:
            menu.addAction(tr("節點效果（用節點編輯器組合）"), lambda: self._add_vfx("")).setToolTip(fx.words(fx.GRAPH_DEF, fx.GRAPH_DEF.description))
        menu.addSeparator()
        cats = {}
        for ref in fx.builtin_refs():
            d = fx.get(ref)
            cats.setdefault(fx.library_category(d) or N_("其他"), []).append((d.name, ref))
        for cat, items in cats.items():
            shown = tr(cat, "filter")
            sub = menu.addMenu(shown)
            for name, ref in items:
                said = fx.words(fx.get(ref), name)
                sub.addAction(said, lambda _=False, ref=ref: self._add(ref))
                box.add(shown, said, ref, also=(cat, name))
        menu.addSeparator()
        mine = menu.addMenu(tr("我的效果（Library）"))
        for name, path in self.user_filters:
            mine.addAction(name, lambda _=False, path=path: self._add(path))
            box.add(tr("我的效果"), name, path, also=("我的效果", name))
        if not self.user_filters:
            mine.addAction(tr("（Library 的「效果」分頁還沒有檔案）")).setEnabled(False)
        if self.sharing:
            menu.addAction(tr("選擇效果檔案…"), lambda: self.targets() and self.browseRequested.emit(self.targets()))
        searchbox.finish(box)

    def _vfx_menu(self, menu, title, nodes, new):
        """The project's VFX Nodes of one kind: a use of one, or a new one."""
        mine = menu.addMenu(title)
        mine.addAction(tr("新增 VFX Node"), new)
        if nodes:
            mine.addSeparator()
        for vid, name in nodes:
            mine.addAction(name, lambda _=False, vid=vid: self._add_vfx(vid))

    def targets(self):
        """The clips 新增效果 adds to: each picture clip of the selection."""
        return list(self.ids)

    def _add(self, ref):
        if self.targets():
            self.add_btn.menu().hide()
            self.addRequested.emit(self.targets(), ref)

    def _to_targets(self, signal, *what):
        if self.targets():
            self.add_btn.menu().hide()
            signal.emit(self.targets(), *what)

    def _add_vfx(self, vid):
        self._to_targets(self.vfxRequested, vid)

    def set_vfx_nodes(self, nodes, path=()):
        """The project's VFX Nodes, [(id, name)] (path: the ids of those that are 路徑效果): the 新增效果 menu lists them, and a node effect that uses one says which."""
        self.vfx_nodes, self.path_vfx = list(nodes), frozenset(path)

    # -- the form ---------------------------------------------------------------------------------
    def _build(self, c, count=0):
        """The form of main clip c (and self.clips alike, 批量) of a selection of count clips;
        None: no form, just a note."""
        old = self.body
        self.body = QWidget()
        self.layout().replaceWidget(old, self.body)
        old.hide()
        old.deleteLater()
        self.widgets = {}
        self.boxes = []
        self.param_rows = {}
        self.built = [e["id"] for e in (c.get("effects") or [])] if c else []
        self.alias = {}
        self.many_note = None
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        self.add_btn.setEnabled(bool(self.ids))
        self.merge_btn.setEnabled(bool(c and c.get("effects")) and count == 1)
        n = len(self.ids)
        if not count:
            lay.addWidget(self._note(tr("在時間軸上選一個片段")))
            return
        if not n:
            lay.addWidget(self._note(tr("聲音片段不能加效果") if count == 1 else tr("選取的都是聲音片段，不能加效果")))
            return
        if c is None:
            lay.addWidget(self._note(tr("選了 {count} 個片段，它們的效果（或順序）不一樣：按「新增效果」或把效果拖到這裡，"
                                        "會清掉這 {n} 個畫面片段原本的效果，只留新加的這一個。").format(count=count, n=n)))
            return
        if count > 1:
            self.many_note = self._note("")
            self._many_text(count)
            lay.addWidget(self.many_note)
        effects = c.get("effects") or []
        if effects and fx.missing():
            err = QLabel("⚠ " + fx.missing())
            err.setWordWrap(True)
            err.setTextInteractionFlags(Qt.TextSelectableByMouse)
            err.setStyleSheet("color: #e0605a;")
            lay.addWidget(err)
        shown = [(i, e) for i, e in enumerate(effects) if self._shown(e)]
        if not shown:
            lay.addWidget(self._note(tr("沒有效果。按「新增效果」加一個；\n"
                                        "也可以在 Library 的「效果」頁雙擊，放成獨立的效果片段，"
                                        "它會作用在下面所有的軌道。") if c["type"] != "filter"
                                     else tr("這個效果片段沒有效果了，按「新增效果」加一個。")))
        if effects and any(k["type"] != "filter" for k in self.clips) and self.category == "visual":
            lay.addWidget(self._backdrop_row())
        for i, e in shown:
            box = self._effect_box(c, e, i, len(effects))
            self.boxes.append(box)
            lay.addWidget(box)

    def _many_text(self, count):
        n = len(self.ids)
        self.many_note.setText(tr("一起調整 {n} 個片段的效果").format(n=n) + (tr("（聲音片段除外）") if n < count else "")
                               + tr("；各片段不一樣的數值顯示為 --"))

    def _backdrop_row(self):
        """套用至背景 and 隱藏本體 (a built-in asset's choice; any other clip hides itself)."""
        clips = [k for k in self.clips if k["type"] != "filter"]
        bs = [k.get("backdrop") or {} for k in clips]
        own = all(k.get("asset") for k in clips)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 4)
        on = QCheckBox(tr("套用至背景"))
        set_checks(on, [curves.on(b.get("on")) for b in bs])
        on.setToolTip(tr("效果作用在片段下面的畫面上（只在片段的形狀範圍內），像毛玻璃；不一定要用模糊"))
        on.clicked.connect(lambda _=False: self._now(self.backdropChosen, on.checkState() == Qt.Checked, None))
        rl.addWidget(on)
        rl.addWidget(self._key_button("backdrop", "on"))
        hide = QCheckBox(tr("隱藏本體"))
        set_checks(hide, [bool(b.get("hide")) or not k.get("asset") for b, k in zip(bs, clips)])
        hide.setEnabled(own and all(b.get("on") for b in bs))
        hide.setToolTip(tr("不畫出片段本身，只留下背景的效果") if own else tr("圖片、影片、文字和複合片段套用至背景時一定會隱藏本體"))
        hide.clicked.connect(lambda _=False: self._now(self.backdropChosen, None, hide.checkState() == Qt.Checked))
        rl.addWidget(hide)
        hide_key = self._key_button("backdrop", "hide")
        rl.addWidget(hide_key)
        if not own:                                 # (always hidden: nothing to switch. Not setVisible(True): shown without a parent
            hide_key.hide()                         # it would be a window of its own for a moment and take the keys)
        rl.addStretch(1)
        self.widgets["backdrop"] = (on, hide)
        return row

    @staticmethod
    def _note(text):
        lab = QLabel(text)
        lab.setWordWrap(True)
        lab.setStyleSheet(theme.sheet("color: @text_muted;"))
        return lab

    def _effect_box(self, c, e, index, count):
        d = fx.def_of(e)
        box = QFrame()
        box.setFrameShape(QFrame.StyledPanel)
        lay = QVBoxLayout(box)
        head = QHBoxLayout()
        head.addWidget(Grip(lambda eid=e["id"]: self._drag_mime(eid)))
        fold = QToolButton()
        fold.setAutoRaise(True)
        fold.setArrowType(Qt.RightArrow if e["id"] in self.collapsed else Qt.DownArrow)
        fold.setToolTip(tr("摺疊／展開這個效果的屬性"))
        head.addWidget(fold)
        es = [k["effects"][index] for k in self.clips]           # this effect of each clip
        on = QCheckBox((tr(e["name"]) if e.get("name") and e["filter"] == fx.PATHFX and not e.get("vfx") else fx.words(d, d.name)) + (tr("：{name}").format(name=self._shared_as(e)) if e.get("vfx") else ""))
        set_checks(on, [project.effect_on(x) for x in es])
        on.setToolTip(fx.words(d, d.description) or tr("開／關這個效果"))
        on.clicked.connect(lambda _=False, eid=e["id"]: self._now(self.enabledChosen, eid, on.checkState() == Qt.Checked))
        self._check_menu(on, components.FX_ON + e["id"])
        self.widgets[("on", e["id"])] = on
        head.addWidget(on, 1)
        head.addWidget(self._key_button("fxon:" + e["id"], "on"))
        for text, tip, fn in (("↑", N_("往前（先套用）"), lambda _=False, eid=e["id"]: self._now(self.moveRequested, eid, -1)),
                              ("↓", N_("往後"), lambda _=False, eid=e["id"]: self._now(self.moveRequested, eid, 1)),
                              ("✕", N_("移除這個效果"), lambda _=False, eid=e["id"]: self._now(self.removeRequested, eid))):
            b = QPushButton(text)
            b.setFixedWidth(28)
            b.setToolTip(tr(tip))
            b.clicked.connect(fn)
            head.addWidget(b)
        b_up, b_down = head.itemAt(4).widget(), head.itemAt(5).widget()
        b_up.setEnabled(index > 0)
        b_down.setEnabled(index < count - 1)
        lay.addLayout(head)
        inner = QWidget()                                       # all but the head row: what folds away
        lay.addWidget(inner)
        inner.setVisible(e["id"] not in self.collapsed)         # (after it has a parent: a parentless widget shown is a window that flashes up)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 0, 0)

        def toggle(_=False, eid=e["id"]):
            self.collapsed.symmetric_difference_update({eid})
            inner.setVisible(eid not in self.collapsed)
            fold.setArrowType(Qt.RightArrow if eid in self.collapsed else Qt.DownArrow)
        fold.clicked.connect(toggle)
        if d.error:
            err = QLabel("⚠ " + d.error)
            err.setWordWrap(True)
            err.setStyleSheet("color: #e0605a;")
            lay.addWidget(err)
        if e["filter"] == fx.PATHFX:                            # (nothing but its nodes: no mix, no range)
            open_nodes = QPushButton(tr("開啟節點編輯器"))
            open_nodes.setToolTip(tr("在節點編輯器裡接路徑節點，改這個片段的輪廓"))
            open_nodes.clicked.connect(lambda _=False, eid=e["id"]: self.nodesRequested.emit(eid))
            lay.addWidget(open_nodes)
            self._share_button(lay, e)
            if self.sharing and len(self.clips) == 1:
                keep = QPushButton(tr("存成預設…"))
                keep.setToolTip(tr("存進 Library 的效果預設：別的專案、別的形狀也能直接套用"))
                keep.clicked.connect(lambda _=False, eid=e["id"]: self.presetRequested.emit(eid))
                lay.addWidget(keep)
            self._path_params(lay, e)
            return box
        if e["filter"] == fx.GRAPH:
            open_nodes = QPushButton(tr("開啟節點編輯器"))
            open_nodes.setToolTip(tr("在節點編輯器裡接這個效果的節點"))
            open_nodes.clicked.connect(lambda _=False, eid=e["id"]: self.nodesRequested.emit(eid))
            lay.addWidget(open_nodes)
            self._share_button(lay, e)
            orow = QHBoxLayout()
            orow.addWidget(QLabel(tr("延伸範圍")))
            over = ComboBox()
            over.setToolTip(tr("旋轉、變換、縮放、平移會把畫面轉到框外：節點圖在比畫面大的工作區裡算，最後裁回畫面，轉出去的部分還能轉回來。"
                               "自動：圖裡有這些節點才延伸 50%；越大越慢"))
            for label, v in ((tr("自動"), "auto"), (tr("關"), 0), ("25%", 25), ("50%", 50), ("100%", 100)):
                over.addItem(label, v)
            have = {x.get("overscan", "auto") for x in (k["effects"][index] for k in self.clips)}
            over.setCurrentIndex(max(0, over.findData(have.pop())) if len(have) == 1 else -1)
            over.activated.connect(lambda i, eid=e["id"], cb=over: self._now(self.overscanChosen, eid, cb.itemData(i)))
            orow.addWidget(over, 1)
            lay.addLayout(orow)
            lin = QCheckBox(tr("線性光"))
            lin.setToolTip(tr("像 Blender 的合成器：節點在線性光裡算（模糊、光暈、混合比較自然），算完再轉回來；顏色框的顏色也一起轉"))
            lin.setChecked(all(x.get("linear") for x in (k["effects"][index] for k in self.clips)))
            lin.clicked.connect(lambda v, eid=e["id"]: self._now(self.linearChosen, eid, bool(v)))
            lay.addWidget(lin)
        elif not e["filter"].startswith(fx.BUILTIN):
            where = QPushButton(tr("在檔案總管中顯示效果檔"))
            where.clicked.connect(lambda _=False, ref=e["filter"]: self.revealFilter.emit(ref))
            lay.addWidget(where)
        if gizmos.has_gizmo(e["filter"]) and len(self.clips) == 1:       # (the preview drags one clip's)
            hand = QPushButton(tr("編輯控制點"))
            hand.setCheckable(True)
            hand.setChecked(self.gizmo_edit == e["id"])
            hand.setToolTip(tr("在預覽畫面上拖曳這個效果的中心點、範圍、角度或位移"))
            hand.toggled.connect(lambda v, eid=e["id"]: self.set_gizmo_edit(eid if v else None))
            self.widgets[("gizmo_edit", e["id"])] = hand
            lay.addWidget(hand)
        lay.addLayout(self._number_row("fxmix:" + e["id"], "mix", tr("混合程度 %"), 0.0, 100.0, 1.0, 0, 100))
        group = "fx:" + e["id"]
        graph = e["filter"] == fx.GRAPH                         # (a node effect shows only its own parameters: what the nodes inside are set to stays inside)
        sections = {} if graph else {name: self._panel(e["id"], name, closed, fx.words(d, name)) for name, closed in d.panels}   # Blender's panels
        for p in sorted(d.params, key=lambda q: q.panel is not None):    # (the effect's own rows first)
            if graph and p.panel is not None:
                continue
            pl = sections[p.panel][1] if p.panel in sections else lay
            row = QWidget()
            rl = QVBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.addLayout(self._param_row(group, p, lambda text: fx.words(d, text)))
            kind = ((e.get("sources") or {}).get(p.name) or {}).get("kind")
            if p.type in fx.SOURCE_TYPES and kind:
                rl.addLayout(self._source_row(e["id"], p.name, kind))
                if p.type == "float":
                    rl.addLayout(self._range_row(e["id"], p))
            if p.enable:
                row.setToolTip(tr("這個選項現在用不上（看其他選項的設定）"))
                row.setGraphicsEffect(QGraphicsOpacityEffect(row))     # (a row that does nothing now: half faded, label too)
                row.graphicsEffect().setOpacity(1.0)
                self.param_rows[(e["id"], p.name)] = row
            pl.addWidget(row)
        for sec, _rows in sections.values():                    # (after the effect's own rows, in order)
            lay.addWidget(sec)
        if e["filter"] == fx.GRAPH:                             # a node graph: its picture / video / compound nodes
            for nid in nodegraph.ordered(e["graph"]):
                node = e["graph"]["nodes"][nid]
                if node["type"] == nodegraph.SOURCE and node.get("kind") not in (None, "text", "vector", nodegraph.SPECTRUM_DATA) and nid in (e.get("sources") or {}):    # (a text: its fields are in the node editor)
                    asset = nodegraph.is_asset(node) or nodegraph.is_soundpic(node)      # (a built-in shape, 波形, 頻譜: its fields are in a panel of their own)
                    sec, sl = self._panel(e["id"], tr("{name}的位置（{id}）").format(name=nodegraph.shown_title(node), id=nid) if asset else tr("{name}（{id}）").format(name=nodegraph.shown_title(node), id=nid), False)
                    sl.addLayout(self._source_row(e["id"], nid, node["kind"], asset))
                    lay.addWidget(sec)
        # where the effect works
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("範圍", "mask")))
        kind = ComboBox()
        kind.addItem(tr("整個畫面"), None)
        for name, k in MASK_NAMES:
            if k is not None and k != "path":           # (a 路徑 mask is drawn with the pen: the clip's own mask only)
                kind.addItem(tr("{kind}遮罩").format(kind=tr(name, "mask")), k)
        kinds = {kind_tag(x.get("mask")) for x in es}
        kind.setCurrentIndex(max(0, kind.findData(kinds.pop())) if len(kinds) == 1 else -1)
        kind.activated.connect(lambda i, eid=e["id"], cb=kind: self._kind_chosen(eid, cb.itemData(i)))
        row.addWidget(kind, 1)
        mgroup = "fxmask:" + e["id"]
        self.widgets[(mgroup, "kind")] = kind
        masked = all(x.get("mask") for x in es)                 # (the rows: when every clip has one)
        if masked and len(self.clips) == 1:                     # (the preview drags one clip's)
            ed = QPushButton(tr("編輯遮罩"))
            ed.setCheckable(True)
            ed.setChecked(self.mask_edit == e["id"])
            ed.setToolTip(tr("在預覽畫面上拖曳這個遮罩：移動、縮放、旋轉、羽化"))
            ed.toggled.connect(lambda v, eid=e["id"]: self.set_mask_edit(eid if v else None))
            self.widgets[("mask_edit", e["id"])] = ed
            row.addWidget(ed)
        if masked:
            row.addWidget(self._key_button(mgroup, "kind"))
        lay.addLayout(row)
        if masked:
            irow = QHBoxLayout()
            inv = QCheckBox(tr("反轉（效果作用在遮罩之外）"))
            inv.clicked.connect(lambda _=False, eid=e["id"]: self._now(self.maskInvertChosen, eid, inv.checkState() == Qt.Checked))
            self.widgets[(mgroup, "invert")] = inv
            irow.addWidget(inv, 1)
            irow.addWidget(self._key_button(mgroup, "invert"))
            lay.addLayout(irow)
            grow = QHBoxLayout()                                # (while its mask is edited: what the effect would do outside it, faint)
            ghost = QCheckBox(tr("顯示被遮住的部分"))
            ghost.setToolTip(tr("編輯這個遮罩時，在預覽上把效果在遮罩外會做的樣子淡淡地顯示出來（只在預覽，不會匯出）"))
            ghost.setChecked(self.mask_ghost)
            gop = SpinBox()
            gop.setRange(0, 100)
            gop.setDecimals(0)
            gop.setSuffix(" %")
            gop.setToolTip(tr("被遮住的部分顯示得多清楚"))
            gop.show_value(round(self.ghost_opacity * 100))
            gop.setEnabled(self.mask_ghost)
            ghost.toggled.connect(gop.setEnabled)
            ghost.toggled.connect(lambda on: self.ghostChosen.emit(on, self.ghost_opacity))
            gop.edited.connect(lambda v: self.ghostChosen.emit(self.mask_ghost, min(1.0, max(0.0, v / 100))))
            self.widgets[("ghost", e["id"])] = ghost
            grow.addWidget(ghost)
            grow.addStretch()
            grow.addWidget(QLabel(tr("不透明度")))
            grow.addWidget(gop)
            lay.addLayout(grow)
            for r in PARAMS["mask"]:
                if all(kind_tag(x["mask"]) == "line" for x in es) and r[0] in ("w", "h"):
                    continue
                lay.addLayout(self._number_row(mgroup, r[0], tr(r[1], "mask"), r[2], r[3], r[4], r[5], r[6]))
        return box

    def _shared_as(self, e):
        """The name of the VFX Node effect e uses, None when it is the clip's own."""
        return next((name for vid, name in self.vfx_nodes if vid == e["vfx"]), "") if e.get("vfx") else None

    @staticmethod
    def _path_rows(e):
        """What tells the rows of a 路徑效果 from another's (fx.def_of knows only that it is one)."""
        if e["filter"] != fx.PATHFX:
            return None
        return tuple((x["name"], x["type"], x.get("label"), json.dumps([x.get(k) for k in ("lo", "hi", "items")])) for x in nodegraph.exposed(e["graph"]))

    def _share_button(self, lay, e):
        """存成 VFX Node… of an effect made of nodes, when it is not one yet."""
        if not self.sharing or e.get("vfx") or len(self.clips) != 1:
            return
        keep = QPushButton(tr("存成 VFX Node…"))
        keep.setToolTip(tr("把這個節點效果變成專案的 VFX Node：之後可以從 VFX Node 面板拖到別的片段上共用"))
        keep.clicked.connect(lambda _=False, eid=e["id"]: self.vfxSaveRequested.emit(eid))
        lay.addWidget(keep)

    def _params_of(self, e, d):
        """The parameters whose rows effect e shows: its filter's own; of a 路徑效果 (like a node effect) only the ones its 參數輸入 gives."""
        if e["filter"] == fx.PATHFX:
            return nodegraph.exposed_params(e["graph"])
        return d.params

    def _path_params(self, lay, e):
        """The rows of a 路徑效果's own parameters (what the nodes inside are set to stays inside)."""
        for q in nodegraph.exposed_params(e["graph"]):
            row = QWidget()
            rl = QVBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.addLayout(self._param_row("fx:" + e["id"], q, lambda text: tr(text), masks=False))
            lay.addWidget(row)

    def _panel(self, eid, name, closed, shown=None):
        """A folding section of an effect's form (@panel): (the section, the layout its rows go
        in) - its title with an arrow; open or shut is remembered while the program runs."""
        sec = QWidget()
        sl = QVBoxLayout(sec)
        sl.setContentsMargins(0, 2, 0, 0)
        sl.setSpacing(2)
        head = QToolButton()
        head.setText(shown or name)
        head.setAutoRaise(True)
        head.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        head.setStyleSheet("QToolButton { font-weight: bold; color: #ffffff; }")
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(14, 0, 0, 0)
        sl.addWidget(head)
        sl.addWidget(body)
        key = (eid, name)

        def show():
            on = self.panel_open.get(key, not closed)
            body.setVisible(on)
            head.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        head.clicked.connect(lambda: (self.panel_open.__setitem__(key, not self.panel_open.get(key, not closed)), show()))
        show()
        return sec, bl

    def _number_row(self, group, key, label, lo, hi, step, dec, factor):
        row = QHBoxLayout()
        lab = QLabel(label)
        lab.setMinimumWidth(70)
        row.addWidget(lab)
        s = SpinBox()
        if group.startswith("fx:"):                  # a filter's own numbers: typing goes past its range
            s.set_limits(lo, hi)
        else:
            g = group.split(":", 1)[0] if group.startswith(("fxmask:", "fxmix:")) else group
            g = "mask" if g == "fxmask" else g
            s.set_limits(lo, hi, *[None if v is None else v * factor for v in hard_limits(g, key)])
        s.setSingleStep(step)
        s.setDecimals(dec)
        s.setKeyboardTracking(False)
        s.edited.connect(lambda v, g=group, k=key, f=factor: self._queue(g, k, v / f))
        if group.startswith(("fx:", "fxmix:", "fxmask:")):       # (a filter's number: 表達式 / 全局參數 / 元件參數)
            s.lineEdit().setContextMenuPolicy(Qt.CustomContextMenu)
            s.lineEdit().customContextMenuRequested.connect(lambda pos, s=s, g=group, k=key: self._number_menu(s, f"{g}.{k}", pos))
        self.widgets[(group, key)] = s
        row.addWidget(s, 1)
        row.addWidget(self._key_button(group, key))
        return row

    def _real_prop(self, prop):
        """A prop of a filter ("fx:<id>.<name>", "fxon:<id>", "fxp:<id>.<name>", ...) with the shown clip's effect id:
        the form may have been built for another clip alike it."""
        head, sep, rest = prop.partition(":")
        eid, dot, name = rest.partition(".")
        return head + sep + self.alias.get(eid, eid) + dot + name

    def _number_menu(self, spin, prop, pos):
        menu = spin.lineEdit().createStandardContextMenu()
        if self.ids and self.menu_extender is not None:
            self.menu_extender(menu, list(self.ids), self._real_prop(prop))
        menu.exec(spin.lineEdit().mapToGlobal(pos))
        if isValid(menu):                                # (the item chosen may have made the panel again: the field and its menu are gone)
            menu.deleteLater()

    def _check_menu(self, box, prop):
        """A check box's right-click menu: in a component, 設為元件參數 (a 勾選 parameter that switches it)."""
        box.setContextMenuPolicy(Qt.CustomContextMenu)
        box.customContextMenuRequested.connect(lambda pos, box=box, prop=prop: self._check_menu_at(box, prop, pos))

    def _check_menu_at(self, box, prop, pos):
        if not self.ids or self.menu_extender is None:
            return
        menu = box.createStandardContextMenu() if isinstance(box, QPlainTextEdit) else QMenu(self)
        self.menu_extender(menu, list(self.ids), self._real_prop(prop))
        if not menu.isEmpty():
            menu.exec(box.mapToGlobal(pos))
        if isValid(menu):
            menu.deleteLater()

    def _link_menu(self, field, group, name):
        """綁定全局參數 on the right-click of a filter's colour, menu, words or font."""
        if group.startswith("fx:"):
            self._check_menu(field, f"{racklinks.FXP}{group[3:]}.{name}")

    def _mark_links(self, c, count):
        """The fields of c's filters bound to a global parameter are outlined, and the numbers that follow an expression or an
        LFO (one clip selected)."""
        links = (c.get("links") or {}) if count == 1 else {}
        exprs = (c.get("expr") or {}) if count == 1 else {}
        for key, w in self.widgets.items():
            if len(key) == 2 and isinstance(w, SpinBox) and str(key[0]).startswith(("fx:", "fxmix:", "fxmask:")):
                text = exprs.get(self._real_prop(f"{key[0]}.{key[1]}"))
                if text or getattr(w, "bound_names", None) not in (None, (None, None)):
                    mark_bound(w, None, text)
        for e in c.get("effects") or []:
            group = "fx:" + e["id"]
            switch = self.widgets.get(("on", e["id"]))
            if switch is not None:
                linkmark.mark(switch, links.get(components.FX_ON + e["id"]))
            for p in fx.def_of(e).params:
                name = links.get(f"{racklinks.FXP}{e['id']}.{p.name}") or links.get(f"{components.FX_BOOL}{e['id']}.{p.name}")
                fields = [self.widgets.get((group, p.name))] if p.type not in ("vec2", "vec3") else \
                    [self.widgets.get((group, p.name, i)) for i in range(3)]
                if p.type not in ("float", "int"):
                    for field in fields:
                        if field is not None:
                            linkmark.mark(field, name)

    def _key_button(self, group, key):
        b = key_button(lambda: self._now(self.keyToggled, group, key))
        self.widgets[("key", group, key)] = b
        return b

    def _param_row(self, group, p, say=str, masks=True):
        """say: how the filter's words (the label and choices of p) are shown (fx.words)."""
        if p.type in ("float", "int"):
            dec = 0 if p.type == "int" else 2 if (p.hi - p.lo) <= 100 else 1
            row = self._number_row(group, p.name, say(p.label), p.lo, p.hi, step_for(p), dec, 1)
            if p.type == "float" and group.startswith("fx:") and masks:     # 使用遮罩: the number times a picture's brightness
                b = QPushButton(tr("使用遮罩"))
                b.setCheckable(True)
                b.setToolTip(tr("用圖片／影片／複合片段的明度決定這個數字：每個位置是 數字 × 明度"
                                "（白色是數字本身、黑色是 0；來源沒蓋到或透明的地方用數字本身）。再按一下取消"))
                b.clicked.connect(lambda _=False, g=group, k=p.name, b=b: self._number_source(g[3:], k, b))
                self.widgets[("source_btn", group, p.name)] = b
                row.addWidget(b)
            return row
        row = QHBoxLayout()
        lab = QLabel(say(p.label))
        lab.setMinimumWidth(70)
        row.addWidget(lab)
        if p.type == "bool":
            cb = QCheckBox()
            cb.clicked.connect(lambda _=False, g=group, k=p.name, cb=cb: (self._queue(g, k, cb.checkState() == Qt.Checked),
                                                                         self._flush()))
            self.widgets[(group, p.name)] = cb
            if group.startswith("fx:"):
                self._check_menu(cb, f"{components.FX_BOOL}{group[3:]}.{p.name}")
            row.addWidget(cb, 1)
            row.addWidget(self._key_button(group, p.name))
        elif p.type == "menu":
            box = ComboBox()
            box.addItems([say(c) for c in p.items])                  # (what is saved is p.items[index], never what is shown)
            for i, c in enumerate(p.items):                          # (箭頭端點: each end mark drawn beside its name)
                pic = icons.marker_choice_icon(p, c)
                if pic is not None:
                    box.setItemIcon(i, pic)
                    box.setIconSize(QSize(40, 16))
            for i, c in enumerate(p.items):
                box.setItemData(i, c, searchbox.ALSO_ROLE)           # (found by the choice's own word too: bigcombo)
            groups = menugroups.of(p.items)                          # (a long menu with groups opens them side by side: bigcombo)
            box.setProperty("kcGroups", groups and [(tr(title), [say(c) for c in group]) for title, group in groups])
            box.activated.connect(lambda i, g=group, k=p.name, items=p.items: (self._queue(g, k, items[i]), self._flush()))
            box.kcPreview = lambda i, g=group, k=p.name, items=p.items: self.clip_id and self.liveEdited.emit(list(self.ids), self._real(g), k, items[i])
            box.kcPreviewCancel = self.liveCancelled.emit      # (a long menu: the mouse or the keys on a choice show it; Esc puts it back)
            self.widgets[(group, p.name)] = box
            self._link_menu(box, group, p.name)
            row.addWidget(box, 1)
            row.addWidget(self._key_button(group, p.name))
        elif p.type == "sound":                                 # which sound a node effect's 聲音來源 hears (no keyframes: it is measured beforehand)
            box = ComboBox()
            box.setMaxVisibleItems(20)
            box.setMinimumWidth(60)
            box.setSizeAdjustPolicy(ComboBox.AdjustToMinimumContentsLengthWithIcon)
            show_sound(box, self.sounds, "")
            box.activated.connect(lambda i, g=group, k=p.name, cb=box: (self._queue(g, k, cb.itemData(i)), self._flush()))
            self.widgets[(group, p.name)] = box
            row.addWidget(box, 1)
        elif p.type == "string":                                # a node effect's own words
            words = QPlainTextEdit()
            words.setFixedHeight(64)
            words.setPlaceholderText("--")
            words.setTabChangesFocus(True)
            words.textChanged.connect(lambda g=group, k=p.name, w=words: self._queue(g, k, w.toPlainText()))
            self.widgets[(group, p.name)] = words
            self._link_menu(words, group, p.name)
            row.addWidget(words, 1)
            row.addWidget(self._key_button(group, p.name))
        elif p.type == "font":                                  # (and font)
            box = ComboBox()
            box.setPlaceholderText("--")
            box.setMaxVisibleItems(20)
            box.setMinimumWidth(60)
            box.setSizeAdjustPolicy(ComboBox.AdjustToMinimumContentsLengthWithIcon)
            self._fill_fonts(box)
            box.activated.connect(lambda i, g=group, k=p.name, cb=box: self._font_chosen(g, k, cb, i))
            self.widgets[(group, p.name)] = box
            self._link_menu(box, group, p.name)
            row.addWidget(box, 1)
            row.addWidget(self._key_button(group, p.name))
        elif p.type == "lut":                                   # a .cube file (lut.py): its name on the button, a click picks another
            btn = QPushButton()
            btn.setToolTip(tr("選擇 .cube 檔；右鍵清除"))
            btn.clicked.connect(lambda _=False, g=group, k=p.name: self._pick_lut(g, k))
            btn.setContextMenuPolicy(Qt.CustomContextMenu)
            btn.customContextMenuRequested.connect(lambda _pos, g=group, k=p.name: (self._queue(g, k, ""), self._flush()))
            self.widgets[(group, p.name)] = btn
            row.addWidget(btn, 1)
        elif p.type == "color":
            btn = QPushButton()
            btn.clicked.connect(lambda _=False, g=group, k=p.name: self._pick_color(g, k))
            self.widgets[(group, p.name)] = btn
            self._link_menu(btn, group, p.name)
            row.addWidget(btn, 1)
            row.addWidget(self._key_button(group, p.name))
            if group.startswith("fx:"):                 # the colour from a picture, a video or a compound
                src = ComboBox()
                for name, k in SOURCE_NAMES:
                    src.addItem(tr(name), k)
                src.setToolTip(tr("顏色從哪裡來：固定的顏色，或圖片／影片／複合片段在每個位置的顏色"
                                  "（來源沒蓋到或透明的地方用左邊的顏色）"))
                src.activated.connect(lambda i, g=group, k=p.name, cb=src: self._source_kind(g[3:], k, cb.itemData(i)))
                self.widgets[("source", group, p.name)] = src
                row.addWidget(src)
        elif p.type == "curve":                                 # keys with handles, as the keyframe curve editor
            field = CurveField()
            field.changed.connect(lambda v, g=group, k=p.name: self._queue(g, k, v))
            self.widgets[(group, p.name)] = field
            row.addWidget(field, 1)
        elif p.type == "gradient":                              # colour stops, as a gradient asset's
            ed = GradientEditor()
            ed.changed.connect(lambda st, g=group, k=p.name: self._queue(g, k, st))
            self.widgets[(group, p.name)] = ed
            row.addWidget(ed, 1)
        else:                                                   # vec2 / vec3
            n = 3 if p.type == "vec3" else 2
            for i in range(n):
                s = SpinBox()
                s.set_limits(p.lo, p.hi)
                s.setSingleStep(step_for(p))
                s.setDecimals(3)
                s.setKeyboardTracking(False)
                s.edited.connect(lambda v, g=group, k=p.name, i=i, n=n: self._queue_vec(g, k, i, v, n))
                self.widgets[(group, p.name, i)] = s
                if group.startswith("fx:"):                     # (綁定全局參數: the whole vector)
                    s.lineEdit().setContextMenuPolicy(Qt.CustomContextMenu)
                    s.lineEdit().customContextMenuRequested.connect(
                        lambda pos, s=s, prop=f"{racklinks.FXP}{group[3:]}.{p.name}": self._number_menu(s, prop, pos))
                row.addWidget(s, 1)
            row.addWidget(self._key_button(group, p.name))
        return row

    BROWSE = "__browse__"
    fonts = ()                                  # the installed fonts, [{"name", "path"}] (set_fonts)

    def set_fonts(self, fonts):
        """The installed fonts arrived (or changed): the form is built again with them."""
        self.fonts = list(fonts)
        self.shape = None

    def _fill_fonts(self, box):
        box.blockSignals(True)
        box.clear()
        for f in self.fonts:
            box.addItem(f["name"], f["path"])
        box.addItem(tr("瀏覽字型檔…"), self.BROWSE)
        box.setCurrentIndex(-1)
        box.blockSignals(False)

    @staticmethod
    def _show_font(box, path):
        """Font file path in box (one not among the installed ones is added to the list)."""
        box.blockSignals(True)
        i = box.findData(path) if path else -1
        if path and i < 0:
            box.insertItem(0, os.path.splitext(os.path.basename(path))[0], path)
            i = 0
        box.setCurrentIndex(i)
        box.blockSignals(False)
        box.setProperty("kcFont", path)

    def _pick_lut(self, group, key):
        path, _ = QFileDialog.getOpenFileName(self, tr("選擇 LUT 檔"), "", tr("LUT (*.cube)"))
        if path:
            self._queue(group, key, path.replace("\\", "/"))
            self._flush()

    def _font_chosen(self, group, key, box, i):
        path = box.itemData(i)
        if path == self.BROWSE:
            path, _ = QFileDialog.getOpenFileName(self, tr("選擇字型檔"), "", tr("字型 (*.ttf *.otf *.ttc *.otc)"))
            if not path:
                self._show_font(box, box.property("kcFont"))
                return
            path = path.replace("\\", "/")
        self._queue(group, key, path)
        self._flush()

    def _retarget(self, c):
        """The form kept for clip c (alike the one it was built for): its widgets keyed by c's
        effect ids, the ids its buttons hold mapped to them."""
        f = QApplication.focusWidget()
        if f is not None and self.body.isAncestorOf(f):
            f.clearFocus()                          # (a field typed in shows the new clips' value)
        now = [e["id"] for e in (c.get("effects") or [])] if c else []
        before = self.alias
        self.alias = {b: n for b, n in zip(self.built, now) if b != n}
        step = {before.get(b, b): self.alias.get(b, b) for b in self.built}    # shown before -> now

        def moved(x):
            head, sep, eid = x.rpartition(":")
            return head + sep + step.get(eid, eid)
        self.widgets = {tuple(moved(x) if isinstance(x, str) else x for x in key) if isinstance(key, tuple) else key: w
                        for key, w in self.widgets.items()}
        self._check_edits()

    def _real(self, x):
        """An effect id, or a group of one ("fx:<id>", "fxmix:<id>", "fxmask:<id>"), as the
        shown clip's: the form may have been built for another clip alike it."""
        if not self.alias or x is None:
            return x
        if x.startswith("fxsrc:"):                  # ("fxsrc:<effect id>:<colour param>")
            eid, _, name = x[6:].partition(":")
            return f"fxsrc:{self.alias.get(eid, eid)}:{name}"
        head, sep, eid = x.rpartition(":")
        return head + sep + self.alias.get(eid, eid)

    def set_sounds(self, sounds):
        """What a node effect's "sound" parameter can be chosen from (shown by the next show_clips)."""
        self.sounds = list(sounds)

    def set_media(self, images, videos, compounds, tracks=()):
        """What a colour source can show: the media library's pictures and videos, the compounds,
        the open level's tracks ([(path, compound id or track id, name)])."""
        media = {"image": list(images), "video": list(videos), "compound": list(compounds), "track": list(tracks)}
        if media != self.media:
            self.media = media
            self.shape = None                       # (the pickers are built with the form)

    def _source_row(self, eid, name, kind, asset=False):
        """A colour's or a number's (使用遮罩) source: which picture / video / compound, 編輯位置
        (one clip) and for a video or a compound 編輯區域."""
        row = QHBoxLayout()
        lab = QLabel("　" + tr(dict([(k, n) for n, k in SOURCE_NAMES + ((N_("形狀"), "shape"),)] + list(nodegraph.SOUND_PICTURE_NAMES.items()))[kind]))
        lab.setMinimumWidth(70)
        row.addWidget(lab)
        if asset:                                   # (a node that draws itself: only where it sits; the rest is its fields)
            row.addStretch(1)
            self._edit_buttons(row, eid, name, kind)
            return row
        if kind == "shape":                         # (drawn, no file: which shape, its colour, then where it sits)
            shape = ComboBox()
            for sid, label in nodegraph.SHAPES:
                shape.addItem(tr(label), sid)
            shape.activated.connect(lambda i, cb=shape: self._now(self.shapeChosen, eid, name, cb.itemData(i), None))
            self.widgets[("shape_pick", "fx:" + eid, name)] = shape
            row.addWidget(shape, 1)
            col = QPushButton(tr("顏色"))
            col.clicked.connect(lambda _=False: self._pick_shape_color(eid, name))
            self.widgets[("shape_color", "fx:" + eid, name)] = col
            row.addWidget(col)
            self._edit_buttons(row, eid, name, kind)
            return row
        pick = ComboBox()
        pick.setPlaceholderText(tr({"image": N_("選擇圖片…"), "video": N_("選擇影片…"), "compound": N_("選擇複合片段…"),
                                    "track": N_("選擇軌道…")}[kind]))
        for value, label in self.media.get(kind, []):
            pick.addItem(label, value)
        if kind in ("image", "video"):
            pick.addItem(tr("瀏覽圖片檔…") if kind == "image" else tr("瀏覽影片檔…"), "")
        pick.activated.connect(lambda i, cb=pick: self._now(self.sourceMediaChosen, eid, name, cb.itemData(i)))
        self.widgets[("source_media", "fx:" + eid, name)] = pick
        row.addWidget(pick, 1)
        if kind != "track":
            row.addWidget(pick_button((kind,), lambda value: self._now(self.sourceMediaChosen, eid, name, value)))
        self._edit_buttons(row, eid, name, kind)
        return row

    def _edit_buttons(self, row, eid, name, kind):
        """編輯位置 (and 編輯區域 for a video or a compound) of a source, for one clip."""
        if len(self.clips) == 1:                    # (the preview places one clip's)
            ed = QPushButton(tr("編輯位置"))
            ed.setCheckable(True)
            ed.setChecked(self.source_edit == (eid, name))
            ed.setToolTip(tr("在預覽畫面上拖曳來源：中間移動、方塊調大小、圓點旋轉"))
            ed.toggled.connect(lambda v: self.set_source_edit(eid, name if v else None))
            self.widgets[("source_edit", eid, name)] = ed
            row.addWidget(ed)
            if kind in ("video", "compound"):
                reg = QPushButton(tr("編輯區域"))
                reg.setCheckable(True)
                reg.setChecked(self.source_region == (eid, name))
                reg.setToolTip(tr("在時間線上，這個片段上面會出現來源的幽靈：左右拖曳它，決定用來源的哪一段"))
                reg.toggled.connect(lambda v: self._source_region(eid, name, v))
                self.widgets[("source_region", eid, name)] = reg
                row.addWidget(reg)

    def _pick_shape_color(self, eid, name):
        eid = self._real(eid)
        btn = self.widgets[("shape_color", "fx:" + eid, name)]
        ids = list(self.ids) if self.clip_id else []
        col = pick_color(self, qcolor(btn.property("hex") or "#ffffff"), tr("形狀顏色"), cancel=self.liveCancelled.emit, anchor=btn)
        if col is not None and ids:
            self._now(self.shapeChosen, eid, name, None, rgba(col))

    def _range_row(self, eid, p):
        """What a number's source gives for black and for white (最小值 / 最大值): 0 and the number itself
        until they are typed."""
        row = QHBoxLayout()
        group = f"fxsrc:{eid}:{p.name}"
        for key, label, tip in (("min", N_("　最小值"), N_("來源最黑的地方的數字（預設 0）")),
                                ("max", N_("最大值"), N_("來源最白的地方的數字（預設是上面的數字本身）"))):
            lab = QLabel(tr(label))
            lab.setMinimumWidth(70 if key == "min" else 0)
            row.addWidget(lab)
            sp = SpinBox()
            sp.set_limits(p.lo, p.hi)
            sp.setSingleStep(step_for(p))
            sp.setDecimals(2 if (p.hi - p.lo) <= 100 else 1)
            sp.setKeyboardTracking(False)
            sp.setToolTip(tr(tip))
            sp.edited.connect(lambda v, g=group, k=key: self._queue(g, k, v))
            self.widgets[(group, key)] = sp
            row.addWidget(sp, 1)
        return row

    def _number_source(self, eid, name, button):
        """使用遮罩 pressed: pick what the number reads (a menu), or stop reading it."""
        e = next((x for x in (self.clips[0].get("effects") or []) if x["id"] == self._real(eid)), None) if self.clips else None
        if e is not None and name in (e.get("sources") or {}):
            self._source_kind(eid, name, None)
            return
        button.setChecked(False)                    # (until a kind is picked; the form is rebuilt then)
        menu = QMenu(button)
        for label, k in SOURCE_NAMES[1:]:
            menu.addAction(tr("用{kind}的明度").format(kind=tr(label)), lambda k=k: self._source_kind(eid, name, k))
        menu.exec(button.mapToGlobal(QPoint(0, button.height())))

    def _source_kind(self, eid, name, kind):
        eid = self._real(eid)
        if kind is not None and len(self.clips) == 1:   # a new source: straight to placing it on the preview
            self.source_edit, self.mask_edit = (eid, name), None
        elif kind is None and self.source_edit == (eid, name):
            self.source_edit = None
        self._now(self.sourceKindChosen, eid, name, kind)

    def set_source_edit(self, eid, name):
        """Place the colour source of effect eid's parameter name on the preview (name None: none)."""
        want = None if name is None else (self._real(eid), name)
        if want == self.source_edit:
            return
        self.source_edit = want
        if want:
            self.mask_edit = None
        self._check_edits()
        self.maskEditChanged.emit()

    def _source_region(self, eid, name, on):
        self.source_region = (self._real(eid), name) if on else None
        self._check_edits()
        self.sourceRegionChanged.emit()

    def _check_edits(self):
        """The 編輯遮罩 / 編輯位置 / 編輯區域 buttons as the panel's state has them."""
        for key, b in self.widgets.items():
            if isinstance(key, tuple) and key[0] in ("mask_edit", "source_edit", "source_region", "gizmo_edit"):
                on = (key[1] == self.mask_edit if key[0] == "mask_edit" else key[1] == self.gizmo_edit if key[0] == "gizmo_edit" else
                      key[1:] == (self.source_edit if key[0] == "source_edit" else self.source_region))
                b.blockSignals(True)
                b.setChecked(on)
                b.blockSignals(False)

    # -- showing values ---------------------------------------------------------------------------
    def _kind_chosen(self, eid, kind):
        eid = self._real(eid)
        if kind is not None and len(self.clips) == 1:   # a new range: straight to dragging it on the preview
            self.mask_edit = eid
        self._now(self.maskKindChosen, eid, kind)

    def set_mask_edit(self, eid):
        """Edit the mask of effect eid on the preview (None: none)."""
        eid = self._real(eid)
        if eid == self.mask_edit:
            return
        self.mask_edit = eid
        if eid:
            self.source_edit = None
        self._check_edits()
        self.maskEditChanged.emit()

    def set_gizmo_edit(self, eid):
        """Show the handles of effect eid on the preview (None: none)."""
        eid = self._real(eid) if eid else None
        if eid == self.gizmo_edit:
            return
        self.gizmo_edit = eid
        self._check_edits()
        self.maskEditChanged.emit()

    def show_live(self, clip_id, group, values):
        """The numbers of an effect mask being dragged on the preview (not an edit yet)."""
        if clip_id != self.clip_id or not group.startswith("fxmask:"):
            return
        for r in PARAMS["mask"]:
            s = self.widgets.get((group, r[0]))
            if r[0] in values and s is not None and not s.hasFocus():
                s.show_value(round(values[r[0]] * r[6], r[5]))

    def _drag_mime(self, eid):
        """A drag of effect eid of the clip shown (its settings as they are now)."""
        eid = self._real(eid)
        self._flush()
        e = next((e for e in (self.clip or {}).get("effects") or [] if e["id"] == eid), None)
        return effect_mime(edit.effect_to_copy(self.clip, e), self.clip_id) if e is not None else None

    # -- dropping effects in the list -------------------------------------------------------------
    def _takes(self, e):
        return bool(self.ids) and e.mimeData().hasFormat(FX_MIME)

    def _drop_index(self, y):
        """(place in the chain, the line's y) for a drop at y (panel coordinates)."""
        tops = [(b.mapTo(self, QPoint(0, 0)).y(), b.height()) for b in self.boxes]
        for i, (top, h) in enumerate(tops):
            if y < top + h / 2:
                return i, top - 3
        if tops:
            return len(tops), tops[-1][0] + tops[-1][1] + 1
        return 0, self.body.mapTo(self, QPoint(0, 0)).y()

    def _swap_box(self, e):
        """With Alt held: the index of the effect box under the drop (one of the form's), else None."""
        if self.clip is None or not e.modifiers() & Qt.AltModifier:
            return None
        y = e.position().y()
        for i, b in enumerate(self.boxes):
            top = b.mapTo(self, QPoint(0, 0)).y()
            if top <= y < top + b.height():
                return i
        return None

    def _accept(self, e):
        e.setDropAction(Qt.CopyAction)           # (Alt may propose a link, which the drags do not offer)
        e.accept()

    def dragEnterEvent(self, e):
        if not self._takes(e):
            e.ignore()
            return
        self._accept(e)
        self.dragMoveEvent(e)

    def dragMoveEvent(self, e):
        if not self._takes(e):
            e.ignore()
            return
        k = self._swap_box(e)
        if k is not None:
            b = self.boxes[k]
            self.drop_line.hide()
            self.swap_frame.setGeometry(QRect(b.mapTo(self, QPoint(0, 0)), b.size()))
            self.swap_frame.show()
            self.swap_frame.raise_()
        else:
            _i, y = self._drop_index(e.position().y())
            self.swap_frame.hide()
            self.drop_line.setGeometry(self.body.mapTo(self, QPoint(0, 0)).x(), max(0, y), self.body.width(), 3)
            self.drop_line.show()
            self.drop_line.raise_()
        self._accept(e)

    def dragLeaveEvent(self, e):
        self.drop_line.hide()
        self.swap_frame.hide()

    def dropEvent(self, e):
        self.drop_line.hide()
        self.swap_frame.hide()
        if not self._takes(e):
            e.ignore()
            return
        i, _y = self._drop_index(e.position().y())
        k = self._swap_box(e)
        self._accept(e)
        self._flush()
        payload = bytes(e.mimeData().data(FX_MIME)).decode("utf-8")
        if k is not None:
            self.effectSwapped.emit(list(self.ids), self.clip["effects"][k]["id"], payload)
        elif self.clip is None:                       # clips with effects not alike: replacing them all
            self.effectsDropped.emit(list(self.ids), payload)
        else:
            self.effectDropped.emit(list(self.ids), payload, i)

    def _gone(self):
        """Whether a widget of the form was deleted under it (its parent went, as a dock or a tab is rebuilt): reading one
        raises 'Internal C++ object already deleted' on every frame that follows."""
        return any(not all(isValid(x) for x in (w if isinstance(w, (tuple, list)) else (w,))) for w in self.widgets.values())

    def at_work(self):
        """Whether something here goes on that another selection ends: a number typed, a mask, a handle or a picture's place being edited."""
        return bool(self.pending or self.mask_edit or self.gizmo_edit or self.source_edit or self.source_region)

    def show_clips(self, clips, t_us, fps):
        self._last = (clips, t_us, fps)
        if self.widgets and self._gone():
            self.shape = None                       # (the form is built again below)
        pics = [k for k in clips if k["type"] in edit.VISUAL]
        self.outline = bool(pics) and all(assets.has_outline(k) for k in pics)
        if not self.outline:
            self.category = "visual"
        self.cat_bar.setVisible(self.outline)
        self.cat_seg.set_current(self.category)
        chains = {tuple(e["filter"] for e in k.get("effects") or []) for k in pics}
        c = pics[0] if len(chains) == 1 else None               # alike (or one clip): a form
        # what the form is built from - not which clips, nor how many when it is the same form
        # (the switches show what the clips have, so which kinds of clip there are): it is kept
        if c is None:                               # for alike ones
            shape = (len(clips), len(pics), self.outline, self.category)
        else:
            shape = (self.outline, self.category, len(clips) > 1, len(pics) > 1, len(pics) < len(clips),
                     tuple((fx.def_of(e).key(), fx.def_of(e).error, self._shared_as(e), self._path_rows(e)) for e in c.get("effects") or []),
                     frozenset((k["type"] == "filter", bool(k.get("asset")),
                                tuple((e["filter"], bool(e.get("disabled")), kind_tag(e.get("mask")),
                                       tuple(sorted((n, s.get("kind")) for n, s in (e.get("sources") or {}).items())))
                                      for e in k.get("effects") or [])) for k in pics),
                     frozenset(json.dumps(k.get("backdrop"), sort_keys=True) for k in pics))
        ids = [k["id"] for k in pics]
        if shape != self.shape or ids != self.ids:
            self._flush()                           # (to the clips it was typed for)
        moved = ids != self.ids or (c or {}).get("id") != self.clip_id
        self.ids = ids
        self.clips = pics if c else []
        self.clip = c
        if shape != self.shape or moved:
            self.clip_id = c["id"] if c else None
            if self.mask_edit and (len(pics) > 1 or not any(e["id"] == self.mask_edit and e.get("mask")
                                                            for e in (c.get("effects") or [] if c else []))):
                self.mask_edit = None               # that effect or its mask is gone (or several clips)
            if self.gizmo_edit and (len(pics) > 1 or not any(e["id"] == self.gizmo_edit for e in (c.get("effects") or [] if c else []))):
                self.gizmo_edit = None              # that effect is gone (or several clips)
            for attr in ("source_edit", "source_region"):
                se = getattr(self, attr)
                if se and (len(pics) > 1 or not any(e["id"] == se[0] and se[1] in (e.get("sources") or {})
                                                    for e in (c.get("effects") or [] if c else []))):
                    setattr(self, attr, None)       # (that source is gone, or another clip)
        if shape != self.shape:
            self.shape = shape
            self._build(c, len(clips))
            self.maskEditChanged.emit()
        elif moved:
            self._retarget(c)
            if self.many_note is not None:
                self._many_text(len(clips))
            self.maskEditChanged.emit()
        if c is None:
            return
        ts = [edit.time_in(t_us, k["start_us"], fps) for k in pics]
        w = self.widgets
        if "backdrop" in w:                         # 套用至背景, 隱藏本體 (each clip's at its own time)
            at = [(k, t) for k, t in zip(pics, ts) if k["type"] != "filter"]
            for box, key in zip(w["backdrop"], ("on", "hide")):
                stored = [edit.switch_param(k, "backdrop", key) for k, _t in at]
                box.blockSignals(True)
                set_checks(box, [curves.on(v, t) or key == "hide" and not k.get("asset") for v, (k, t) in zip(stored, at)])
                box.blockSignals(False)
                Inspector._key_state(w[("key", "backdrop", key)], stored, *([list(x) for x in zip(*at)] or ([], [])))
        for i, e in enumerate(c.get("effects") or []):
            es = [k["effects"][i] for k in pics]
            if ("on", e["id"]) in w:
                stored = [edit.switch_param(k, "fxon:" + x["id"], "on") for k, x in zip(pics, es)]
                w[("on", e["id"])].blockSignals(True)
                set_checks(w[("on", e["id"])], [curves.on(v, t) for v, t in zip(stored, ts)])
                w[("on", e["id"])].blockSignals(False)
                Inspector._key_state(w[("key", "fxon:" + e["id"], "on")], stored, pics, ts)
            d = fx.def_of(e)
            xgroup = "fxmix:" + e["id"]
            stored = [x.get("mix", 1.0) for x in es]
            s = w.get((xgroup, "mix"))
            v = alike([curves.value(m, t) for m, t in zip(stored, ts)])
            if s is None or s.hasFocus() and ((xgroup, "mix") in self.pending or s.mixed and v is MIXED):
                pass                                # (being typed)
            elif v is MIXED:
                s.show_mixed()
            else:
                s.show_value(round(float(v) * 100))
            if ("key", xgroup, "mix") in w:
                Inspector._key_state(w[("key", xgroup, "mix")], stored, pics, ts)
            group = "fx:" + e["id"]
            plist = self._params_of(e, d)
            if len(plist) > 64:                     # (a node effect of a thousand nodes: only the parameters something here shows)
                named = {x for k in w if isinstance(k, tuple) for x in k if isinstance(x, str)}
                named.update(n for _eid, n in self.param_rows)
                shown = [p for p in plist if p.name in named or f"fxsrc:{e['id']}:{p.name}" in named]
            else:
                shown = plist
            now = fx.named(types.SimpleNamespace(params=plist), {p.name: curves.value(es[0]["params"].get(p.name, p.default), ts[0]) for p in plist})
            for p in shown:                                      # options that do nothing now: greyed
                row = self.param_rows.get((e["id"], p.name))
                if row is not None:
                    on = fx.enabled(p, now)
                    row.setEnabled(on)
                    row.graphicsEffect().setOpacity(1.0 if on else 0.5)
            for p in shown:
                stored = [x["params"].get(p.name, p.default) for x in es]
                self._show(group, p, alike([curves.value(v, t) for v, t in zip(stored, ts)]))
                kb = w.get(("key", group, p.name))
                if kb is not None:
                    Inspector._key_state(kb, stored, pics, ts)
                srcs = [(x.get("sources") or {}).get(p.name) or {} for x in es]
                for key, fallback in (("min", lambda x: 0.0), ("max", lambda x: x["params"].get(p.name, p.default))):
                    sp = w.get((f"fxsrc:{e['id']}:{p.name}", key))
                    if sp is not None and not (sp.hasFocus() and (f"fxsrc:{e['id']}:{p.name}", key) in self.pending):
                        vs = alike([curves.value(sv[key] if sv.get(key) is not None else curves.value(fallback(x), t), t)
                                    for sv, x, t in zip(srcs, es, ts)])
                        sp.show_mixed() if vs is MIXED else sp.show_value(round(float(vs), 3))
                sb = w.get(("source_btn", group, p.name))
                if sb is not None:
                    sb.setChecked(all(sv.get("kind") for sv in srcs))
                self._show_source(group, p.name, srcs)
            if e["filter"] == fx.GRAPH:                             # the pictures its source nodes show
                for nid in nodegraph.source_nodes(e["graph"]):
                    self._show_source(group, nid, [(x.get("sources") or {}).get(nid) or {} for x in es])
            mgroup = "fxmask:" + e["id"]
            if ("key", mgroup, "kind") not in w:
                continue                            # (not every clip has a range)
            for key, default in (("kind", "rectangle"), ("invert", False)):
                stored = [x["mask"].get(key, default) for x in es]
                v = alike([curves.value(m, t) for m, t in zip(stored, ts)])
                box = w[(mgroup, key)]
                box.blockSignals(True)
                if key == "kind":
                    box.setCurrentIndex(-1 if v is MIXED else max(0, box.findData(v)))
                else:
                    set_checks(box, [bool(curves.value(m, t)) for m, t in zip(stored, ts)])
                box.blockSignals(False)
                Inspector._key_state(w[("key", mgroup, key)], stored, pics, ts)
            for r in PARAMS["mask"]:
                s = w.get((mgroup, r[0]))
                if s is None:
                    continue
                stored = [x["mask"].get(r[0], r[7]) for x in es]
                v = alike([curves.value(m, t) for m, t in zip(stored, ts)])
                if s.hasFocus() and ((mgroup, r[0]) in self.pending or s.mixed and v is MIXED):
                    pass                            # (being typed)
                elif v is MIXED:
                    s.show_mixed()
                else:
                    s.show_value(round(v * r[6], r[5]))
                Inspector._key_state(w[("key", mgroup, r[0])], stored, pics, ts)
        self._mark_links(c, len(clips))

    def _show_source(self, group, name, srcs):
        """The source pickers of parameter (or source node) name as the sources srcs (one per clip) have them."""
        box = self.widgets.get(("shape_pick", group, name))
        if box is not None:
            shapes = {sv.get("shape") for sv in srcs}
            box.blockSignals(True)
            box.setCurrentIndex(box.findData(shapes.pop()) if len(shapes) == 1 else -1)
            box.blockSignals(False)
        btn = self.widgets.get(("shape_color", group, name))
        if btn is not None and srcs:
            r, g, b, *_ = [int(round(x * 255)) for x in (list(srcs[0].get("color") or [1, 1, 1, 1]) + [1])[:4]]
            btn.setProperty("hex", "#%02x%02x%02x" % (r, g, b))
            look.set_sheet(btn, f"background: rgb({r},{g},{b}); color: {'#000' if r + g + b > 380 else '#fff'};")
        for key, field in ((("source", group, name), "kind"), (("source_media", group, name), None)):
            box = self.widgets.get(key)
            if box is None:
                continue
            vals = {sv.get(field) if field else sv.get({"image": "image", "video": "video", "track": "track_id"}.get(
                sv.get("kind"), "compound_id")) for sv in srcs}
            v = vals.pop() if len(vals) == 1 else MIXED
            i = -1 if v is MIXED else box.findData(v)
            if i < 0 and v not in (MIXED, None) and field is None:      # (a file not in the media library)
                box.insertItem(0, os.path.basename(str(v)), v)
                i = 0
            box.blockSignals(True)
            box.setCurrentIndex(i)
            box.blockSignals(False)

    def _show(self, group, p, v):
        """Parameter p of effect group showing value v (MIXED: the clips' are not the same)."""
        w = self.widgets
        if p.type in ("float", "int"):
            s = w.get((group, p.name))
            if s is None or s.hasFocus() and ((group, p.name) in self.pending or s.mixed and v is MIXED):
                return
            s.show_mixed() if v is MIXED else s.show_value(round(float(v), 0 if p.type == "int" else 3))
        elif p.type == "bool":
            cb = w.get((group, p.name))
            if cb is not None:
                cb.blockSignals(True)
                set_checks(cb, [True, False] if v is MIXED else [bool(round(float(v)))])
                cb.blockSignals(False)
        elif p.type == "menu":
            box = w.get((group, p.name))
            if box is not None:
                box.blockSignals(True)
                box.setCurrentIndex(-1 if v is MIXED else fx.menu_index(p, v))
                box.blockSignals(False)
        elif p.type == "sound":
            box = w.get((group, p.name))
            if box is not None and not box.view().isVisible():
                show_sound(box, self.sounds, v if v is MIXED else str(v or ""))
        elif p.type == "string":
            words = w.get((group, p.name))
            if words is not None and not (words.hasFocus() and (group, p.name) in self.pending):
                text = "" if v is MIXED else str(v)
                if words.toPlainText() != text:                  # (set only when it differs: the caret stays where it is)
                    words.blockSignals(True)
                    words.setPlainText(text)
                    words.blockSignals(False)
        elif p.type == "font":
            box = w.get((group, p.name))
            if box is not None:
                self._show_font(box, None if v is MIXED else str(v))
        elif p.type == "lut":
            btn = w.get((group, p.name))
            if btn is not None:
                path = "" if v is MIXED else str(v or "")
                btn.setText("--" if v is MIXED else os.path.basename(path) if path else tr("選擇 .cube 檔…"))
                missing = bool(path) and not os.path.isfile(path)
                look.set_sheet(btn, f"color: {theme.hex('danger')};" if missing else "")
                btn.setToolTip(tr("找不到這個檔案：{path}").format(path=path) if missing else (path or tr("選擇 .cube 檔；右鍵清除")))
        elif p.type == "curve":
            field = w.get((group, p.name))
            if field is not None and v is not MIXED and field.drag is None and (group, p.name) not in self.pending:
                field.set_value(v)
        elif p.type == "gradient":
            ed = w.get((group, p.name))
            if ed is not None and v is not MIXED and not ed.drag and (group, p.name) not in self.pending:
                ed.set_stops(fx.gradient_stops(v))
        elif p.type == "color":
            btn = w.get((group, p.name))
            if btn is not None and v is MIXED:
                btn.setText("--")
                look.set_sheet(btn, "")
            elif btn is not None:
                r, g, b, a = (int(round(min(1, max(0, x)) * 255)) for x in (list(v) + [1.0] * 4)[:4])
                btn.setText(f"#{r:02x}{g:02x}{b:02x}" + (f"{a:02x}" if a < 255 else ""))
                look.set_sheet(btn, f"background: rgb({r},{g},{b}); color: {'#000' if r + g + b > 380 else '#fff'};")
        else:
            for i in range(3 if p.type == "vec3" else 2):
                s = w.get((group, p.name, i))
                if s is not None and not s.hasFocus():
                    s.show_mixed() if v is MIXED else s.show_value(round(float(v[i]), 3))

    # -- edits ------------------------------------------------------------------------------------
    def _queue(self, group, key, value):
        group = self._real(group)
        self.pending[(group, key)] = value
        self.timer.start()
        if self.clip_id:
            self.liveEdited.emit(list(self.ids), group, key, value)

    def _queue_vec(self, group, key, index, value, n=2):
        group = self._real(group)
        cur = self.pending.get((group, key))
        if cur is None:
            cur = [self.widgets[(group, key, i)].value() for i in range(n)]
        cur = list(cur)
        cur[index] = value
        self._queue(group, key, cur)

    def _pick_color(self, group, key):
        group = self._real(group)
        btn = self.widgets[(group, key)]
        ids = list(self.ids) if self.clip_id else []
        col = pick_color(self, qcolor(btn.text() if btn.text() != "--" else "#ffffff"), tr("顏色"),
                         live=lambda c: ids and self.liveEdited.emit(ids, group, key, rgba(c)),
                         cancel=self.liveCancelled.emit, anchor=btn)
        if col is not None:
            self._queue(group, key, rgba(col))
            self._flush()

    def _now(self, signal, *args):
        """signal for the clips of the form (◆: for the main one; the others alike follow it)."""
        if args and isinstance(args[0], str):
            args = (self._real(args[0]),) + args[1:]    # (an effect id or a group)
        self._flush()
        if self.clip_id:
            signal.emit([self.clip_id] if signal is self.keyToggled else list(self.ids), *args)

    def _paused(self):
        """No change for a moment: make the edit, unless the value is still held."""
        if self.held():
            self.timer.start()
        else:
            self._flush()

    def _flush(self):
        self.timer.stop()
        if not self.pending or not self.clip_id:
            self.pending.clear()
            return
        pending, self.pending = self.pending, {}
        for (g, k), v in pending.items():
            self.paramEdited.emit(list(self.ids), g, k, v)
