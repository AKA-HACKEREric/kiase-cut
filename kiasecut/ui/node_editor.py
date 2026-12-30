"""The node editor (節點): the graph of a node effect (nodegraph.py) drawn as Blender's compositor draws it -
boxes with sockets, links between them. It only shows and asks: every change is a signal the main window
makes an edit of (and an undo step), and the graph it gets back is drawn again.

Left drag on a socket makes a link (dropped on a socket of another node: linked; a linked input picked up and
dropped on nothing: unlinked; a free input dragged out and let go on nothing asks for a node to feed it, as Blender's
link drag search does - a constant (數值, 顏色...) starts at the value the input held, and what only the effect's own
parameters can feed gets a 參數輸入 node that makes the value a parameter), on a node moves it, on the empty part selects with a box. Wheel zooms, the
middle button drags the view (middledrag.py), Shift+A (or the right button) adds a node where the pointer
is, X / Delete removes the selected ones, M mutes them (the picture goes through unchanged), Home shows
everything, Ctrl+Space makes the editor full screen and toggles back. The preview is a backdrop behind the graph: Alt + middle-drag moves it, V zooms it out and Alt + V zooms it in. Every parameter of a node has its field in the node as in Blender's compositor (drag a number to
change it, click it to type, click a tick, a menu or a colour); a number or colour parameter also has a socket:
link a picture to it and the field gives way to the link. Selecting a picture / video / compound / track node shows it on the preview to place it, as a
mask is (the main window follows nodeSelected).
"""
import json
import numpy as np
import os
import sys

import shiboken6
from PySide6.QtCore import QEvent, QPointF, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QKeySequence
from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit, QHBoxLayout, QLabel, QDoubleSpinBox, QMenu, QPushButton, QSplitter, QTabBar, QVBoxLayout, QWidget

from .. import assets, curves, dynamic, edit, fx, i18n, liveedit, menugroups, nodegraph as ng, nodemenu, shortcuts, soundmeter, svgimage, vfxtree
from .. import theme
from ..nodegraph.valuenodes import RACK_REF
from ..project import PLACE_FILTERS
from ..i18n import N_, tr
from . import escapekey
from . import appevents, icons, softkeyboard
from .groupmenu import GroupMenu
from .searchbox import SearchBox
from .toolbarscroll import ToolbarScroll
from .node_style import *  # noqa: F401,F403  (what node_editor always had)
from .node_style import GL_VIEW  # noqa: F401
from .node_items import *  # noqa: F401,F403
from .node_view import *  # noqa: F401,F403
from .node_panel import *  # noqa: F401,F403
from .node_picker import NodePicker
from .node_items import _ScreenMove  # noqa: F401
from .node_panel import _RenameKeys  # noqa: F401

theme.bind(__name__, CANVAS="ne_canvas", NODE_BODY="ne_body", NODE_HEAD="ne_head", FIELD_BG="ne_field", LINK_COLOR="ne_link",
           FIELD_LINE="groove", FIELD_HOT="handle", LABEL="text", INK="text", DASH="handle", SELECT="text")


CLIPBOARD = {"pack": None}                      # nodes copied (Ctrl+C), for any node effect to paste


def tab_key(clip, e):
    """What a node editor tab is called: a VFX Node ("vfx:<id>": the same graph whichever clip shows it), else the clip's own
    node effect ("fx:<clip id>:<effect id>")."""
    return "vfx:" + e["vfx"] if e.get("vfx") else f"fx:{clip['id']}:{e['id']}"


def tab_label(clip, e, vfx_names):
    if e.get("vfx"):
        return vfx_names.get(e["vfx"]) or "VFX Node"
    es = [x for x in clip.get("effects") or [] if x.get("filter") == e.get("filter")]
    n = next((i for i, x in enumerate(es) if x["id"] == e["id"]), 0) + 1
    if e.get("filter") == fx.TEXTFX:
        return tr("{clip}：文字節點").format(clip=clip.get("name") or tr("片段"))
    if e.get("filter") == fx.PATHFX:
        return tr("{clip}：路徑效果 {n}").format(clip=clip.get("name") or tr("片段"), n=n)
    return tr("{clip}：節點效果 {n}").format(clip=clip.get("name") or tr("片段"), n=n)


class NodeEditor(QWidget):
    fullscreenRequested = Signal()                       # toggle this node editor's dock to fullscreen
    addRequested = Signal(str, dict, float, float)          # effect id, node ({"type", "ref" / "kind"}), x, y
    removeRequested = Signal(str, list)                     # effect id, node ids
    relinkRequested = Signal(str, str, str, str, str, str, str)   # effect id, from node, to node, socket, the output, and the (node, socket) it was picked up from: moved, not copied
    connectRequested = Signal(str, str, str, str, str)      # effect id, from node, to node, socket, the output (a parameter's name; "": picture)
    failed = Signal(str)                                    # something in the editor went wrong handling the mouse or a key (node_view.guarded): what
    exposeRequested = Signal(str, str, str, str)            # effect id, 參數輸入 node, to node, socket: make a parameter of it
    disconnectManyRequested = Signal(str, list)             # effect id, [(to node, socket)]: links cut with Ctrl + right drag
    insertRequested = Signal(str, str, float, float, str, str, str, str)   # effect id, node, x, y, then the link it was dropped on
    addLinkedRequested = Signal(str, dict, float, float, str, str)         # effect id, node, x, y, node and output to link into it
    addFeedingRequested = Signal(str, dict, float, float, str, str)        # effect id, node, x, y, node and input its output goes into
    rerouteRequested = Signal(str, list)                    # effect id, [(x, y, from, to, socket, output)]: bends to put in links
    mediaDropped = Signal(str, list, list, float, float)    # effect id, library item ids, file paths, x, y: dragged in as source nodes
    thumbsToggled = Signal(bool)                            # the 縮圖 button: the preview sends every node's picture
    groupRequested = Signal(str, list)                      # effect id, node ids: box them up (Ctrl+G)
    ungroupRequested = Signal(str, str)                     # effect id, group id: take it apart
    nodeRenamed = Signal(str, str, str)                     # effect id, node id, its new name ("": its own name again)
    groupRenamed = Signal(str, str, str)                    # effect id, group id, the new name
    groupPortRequested = Signal(str, str, str, str, object, str, str, str)   # effect id, group, member, socket, member output (None: an input), socket name ("": new), old member, old socket
    groupUnplugRequested = Signal(str, str, str, str, object)  # effect id, group, member, socket, group output name (None: an input)
    viewerRequested = Signal(str, str, str)                 # effect id, node, output ("" node: the effect's output again)
    pasteRequested = Signal(str, dict, float, float)        # effect id, nodegraph.pack, x, y: nodes pasted
    widthEdited = Signal(str, str, float)                   # effect id, node id, its new width
    usedOnlyRequested = Signal(str, str, bool)              # effect id, 參數輸入 node, whether it lists only the parameters it is linked from
    linesEdited = Signal(str, str, int)                     # effect id, node id, how many lines tall its words box is
    frameEdited = Signal(str, str, dict)                    # effect id, frame id, what changed (label / text / color / w / h)
    duplicateRequested = Signal(str, list)                  # effect id, node ids
    dissolveRequested = Signal(str, list)                   # effect id, node ids: delete but keep the picture going through
    addExposedRequested = Signal(str, str)                  # effect id, type: a parameter made by hand
    removeExposedRequested = Signal(str, str)               # effect id, parameter name
    groupSocketEdited = Signal(str, str, str, str, dict)    # effect id, group, "input" / "output", its name, what changed (label / lo / hi / default)
    groupSocketMoved = Signal(str, str, str, str, int)      # effect id, group, kind, name, -1 up / 1 down
    groupSocketRemoved = Signal(str, str, str, str)         # effect id, group, kind, name
    exposedEdited = Signal(str, str, dict)                  # effect id, parameter name, what changed (label / type / lo / hi / default)
    exposedMoved = Signal(str, str, int)                    # effect id, parameter name, -1 up / 1 down
    disconnectRequested = Signal(str, str, str)             # effect id, to node, socket
    bakeRequested = Signal(str, str)                        # effect id, vector node id: make what it draws a 路徑 clip
    itemRequested = Signal(str, str, str, str, str, str, str)   # effect id, node, action (add / rename / remove / up / down), option socket, name, node to link into the new option, its output
    moveRequested = Signal(str, dict)                       # effect id, {node id: (x, y)}
    muteRequested = Signal(str, list, bool)                 # effect id, node ids, on
    nodeSelected = Signal(str, str)                         # effect id, the one node selected ("" none)
    effectChosen = Signal(str)                              # effect id: another node effect of the clip
    saveRequested = Signal(str)                             # effect id: keep it as a 效果預設 (a custom effect)
    tabRequested = Signal(str)                              # tab key: show that graph (the main window selects a clip that has it)
    tabAddRequested = Signal()                              # the + beside the tabs
    tabRenameRequested = Signal(str)                        # tab key of a VFX Node: rename it
    renameVfxRequested = Signal(str)                        # VFX Node id: rename the data-block a group node points at (for every user)
    singleUserRequested = Signal(str, str)                  # effect id, group node id: 設為獨立 - the group node gets a copy of its VFX Node
    unshareRequested = Signal(str)                          # effect id: this clip's use of a VFX Node becomes a copy of its own
    paramEdited = Signal(str, str, object)                  # effect id, "<node>.<parameter>", value
    paramLive = Signal(str, str, str, object)               # effect id, group ("fx:<id>" / "fxsrc:<id>:<node>"), key, value: still being changed
    liveCancelled = Signal()                                # a colour being picked was given up
    transport = None                                        # the preview's playback, for the LFO dialog (set by the window)
    beats = None                                            # () -> the sounds it can keep time with (likewise)
    placeEdited = Signal(str, str, str, object)             # effect id, node id, where it sits (cx / cy / w / h / rotation), value
    soundChosen = Signal(str, str, str, str)                # effect id, 聲音來源 node, level (timeline / compound) id, channel id
    rackChosen = Signal(str, str, str, str)                 # effect id, 全局參數 node, the parameter's name, its kind
    canvasChosen = Signal(str, str, str)                    # effect id, 畫布解析度 node, the canvas ("": the clip's own, "@project", or a compound's id)
    lfoEdited = Signal(str, str, dict)                      # effect id, LFO node, its new spec (lfo.py)
    meterEdited = Signal(str, str, dict)                    # effect id, 電平 → 數值 node, {some of soundmeter.DEFAULTS' keys: value}
    mediaChosen = Signal(str, str, str)                     # effect id, picture / video / compound / track node, file or id ("": browse)
    liveToggled = Signal(str, str, bool)                    # effect id, compound node, 讀取時間 on or off
    shapeEdited = Signal(str, str, object, object)          # effect id, shape node, shape id or None, colour or None
    exportRequested = Signal()                              # 匯出節點圖… (the right-click menu of the empty canvas)
    stringEdited = Signal(str, str, str)                    # effect id, string node, its new words
    fontEdited = Signal(str, str, str)                      # effect id, font node, its new font file
    textEdited = Signal(str, str, object, object)           # effect id, text node, its words or None, its font file or None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.eid = None
        self.graph = {"nodes": {}, "links": []}
        self.effects = []                                   # [(effect id, name)]
        self.vfx_names = {}                                 # VFX Node id -> its name
        self.vfx_users = {}                                 # VFX Node id -> how many group nodes use it (vfxtree.users)
        self.vfx_trees = {}                                 # the project's VFX Nodes (what copying a group node takes along)
        self.user_filters = []
        self.rack_source = lambda: []                       # () -> [(name, kind)] of the project's global parameters (全局參數 ▸ each one)
        self.canvas_source = lambda: []                     # () -> [(id, name)] of the canvases 畫布解析度 can read after the clip's own and the project's: the compounds
        self._sig = None
        self._hidden = {}                                   # node id -> the rows its settings hide (@show), as shown_sig last found them
        self._gsig, self._placed = (None, None), None        # (the graph shown as text and that without the nodes' places; the text the boxes were last put by)
        self._carried = {}                                  # (ng.carried_by of the graph shown)
        self._showers_of, self._showers = None, []          # (the nodes with @show rows: shown_sig)
        self._selected = ""
        self.params, self.sources, self.t = {}, {}, 0         # what the fields show: the effect's, at clip time t
        self.heard_t = None                                  # while playing: the clip time whose sound is heard (hear_at)
        self._scrub = None                                   # the field being scrubbed: (node, row, cell, value)
        self.synced = False                                  # the clips shown carry the values being changed (the main window's: livesync.py)
        self.edit_finish = None                              # ends the number box being typed in: finish(keep)
        self.edit_proxy = None                                # the text box of a number being typed
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        bar = QHBoxLayout()
        self.combo = QComboBox()
        self.combo.activated.connect(lambda i: self.effectChosen.emit(self.combo.itemData(i)))
        bar.addWidget(self.combo)
        side = QPushButton(tr("參數面板 (N)"))
        side.setCheckable(True)
        side.setToolTip(tr("右邊的參數面板：這個效果的參數（名字、種類、最小、最大、預設）可以改、排序、刪除；滑鼠在節點編輯器上按 N 也行"))
        side.toggled.connect(self.set_panel)
        self.panel_btn = side
        bar.addWidget(side)
        pick = QPushButton(tr("節點選擇器"))
        pick.setCheckable(True)
        pick.setToolTip(tr("右邊的節點選擇器：所有節點照新增選單的分類排好，拖到節點圖上就新增；雙擊加在畫面中間。不取代 Shift + A"))
        pick.toggled.connect(self.set_picker)
        self.picker_btn = pick
        bar.addWidget(pick)
        add = QPushButton(tr("新增節點 (Shift+A)"))
        add.clicked.connect(lambda: self.add_menu(self.view.mapToScene(self.view.viewport().rect().center()),
                                                  add.mapToGlobal(add.rect().bottomLeft())))
        bar.addWidget(add)
        fit = QPushButton(tr("全部顯示 (Home)"))
        fit.clicked.connect(lambda: self.view.fit())
        bar.addWidget(fit)
        self.fullscreen_btn = QPushButton(tr("全螢幕 (Ctrl+Space)"))
        self.fullscreen_btn.setToolTip(tr("全螢幕顯示節點編輯器；再按一次或按 Ctrl+Space 返回原本版面"))
        self.fullscreen_btn.clicked.connect(self.fullscreenRequested.emit)
        bar.addWidget(self.fullscreen_btn)
        backdrop = QPushButton(tr("背景預覽"))
        backdrop.setCheckable(True)
        backdrop.setChecked(False)
        backdrop.setToolTip(tr("顯示或隱藏節點編輯器背景中的預覽影像"))
        backdrop.toggled.connect(lambda on: self.view.set_backdrop_visible(on))
        self.backdrop_btn = backdrop
        bar.addWidget(backdrop)
        pan = DragButton(tr("位移預覽"), lambda dx, dy: self.view.pan_backdrop(dx, dy),
                         tr("按住這個按鈕再拖曳：移動背景預覽（等於 Alt + 中鍵拖曳）"))
        zoom = DragButton(tr("縮放預覽"), lambda dx, dy: self.view.zoom_backdrop(1.01 ** (-dy)),
                          tr("按住這個按鈕再上下拖曳：往上放大、往下縮小背景預覽（縮小 V、放大 Alt + V）"))
        self.backdrop_pan_btn, self.backdrop_zoom_btn = pan, zoom
        for b in (pan, zoom):
            b.setEnabled(False)
            bar.addWidget(b)
        backdrop.toggled.connect(pan.setEnabled)
        backdrop.toggled.connect(zoom.setEnabled)
        delete = QPushButton(tr("刪除節點 (X)"))
        delete.setToolTip(tr("刪除選取的節點（Ctrl + X：刪除但保留連線）"))
        delete.clicked.connect(self.remove_selected)
        self.delete_btn = delete
        bar.addWidget(delete)
        own = QPushButton(tr("取消共用"))
        own.setToolTip(tr("這個效果現在是共用的 VFX Node（改它會改到所有用它的片段）；按這裡讓這個片段改用自己的一份副本"))
        own.clicked.connect(lambda: self.eid and self.unshareRequested.emit(self.eid))
        own.hide()
        self.unshare_btn = own
        bar.addWidget(own)
        save = QPushButton(tr("存成自定效果"))
        save.setToolTip(tr("把這個節點效果（節點、設定、圖片）存進 Library 的「效果預設」，之後可以套用到別的片段"))
        save.clicked.connect(lambda: self.eid and self.saveRequested.emit(self.eid))
        self.save_btn = save
        bar.addWidget(save)
        self.clip = None
        self.media = {"image": [], "video": [], "compound": [], "track": []}     # [(path / id, name)] a source node can show
        self.level = ""                                     # the group being looked into ("": the effect's own level)
        self.in_transition = False                          # the open level is a transition (轉場): its A and B can be source nodes
        self.sounds = []                                    # [(level id, name, [(channel id, label)])] a 聲音來源 node can hear
        self.sound_problems = {}                            # soundmeter.node_key -> why it cannot be measured
        self.sound_start = 0                                # where the clip begins on its own level's timeline
        self._meter_draft = {}                              # node id -> a box or a time being dragged
        self.pseudo = {}                                    # the 群組輸入 / 群組輸出 boxes shown inside a group
        self.here = QLabel("")
        bar.addWidget(self.here)
        leave = QPushButton(tr("離開群組 (Tab)"))
        leave.clicked.connect(lambda: self.leave())
        leave.hide()
        self.leave_btn = leave
        bar.addWidget(leave)
        group = QPushButton(tr("群組 (Ctrl+G)"))
        group.setToolTip(tr("把選取的節點包成一個群組節點；雙擊群組（或選取後按 Tab）進去看，Ctrl+Alt+G 拆開"))
        group.clicked.connect(self.group_selected)
        self.group_btn = group
        bar.addWidget(group)
        self.show_thumbs = False
        self.thumbs = {}                                    # {node id: {output: QImage}} of the last frame drawn
        self.exporting = None                               # while 匯出節點圖 draws the graph: its options (node_export.py)
        thumb = QPushButton(tr("縮圖"))
        thumb.setCheckable(True)
        thumb.setToolTip(tr("每個節點下面顯示它輸出的圖（預覽目前這一格的結果）"))
        thumb.toggled.connect(self.set_show_thumbs)
        self.thumb_btn = thumb
        bar.addWidget(thumb)
        snap = QPushButton(tr("吸附"))
        snap.setCheckable(True)
        snap.setChecked(True)
        snap.setToolTip(tr("拖動節點時對齊網格（按住 Ctrl 暫時反過來）"))
        snap.toggled.connect(lambda on: setattr(self.view, "snap", on))
        bar.addWidget(snap)
        tidy = QPushButton(tr("整理 ▾"))
        tidy.setToolTip(tr("對齊、均分、自動排列選取的節點"))
        tidy.clicked.connect(lambda: self.tidy_menu(tidy.mapToGlobal(tidy.rect().bottomLeft())))
        bar.addWidget(tidy)
        bar.addStretch()
        self.tabs = []                                      # the graphs with a tab (keys, see tab_key), in order
        self.tab_key = None                                 # the key of the graph shown
        self.tab_names = {}                                 # key -> its label, of every graph that exists (set_tab_names)
        self.tab_views = {}                                 # key -> how it was looked at when another tab took over (_tab_view)
        self._tabs_sig = None
        self._tabs_updating = False
        self.tab_bar = QTabBar()
        self.tab_bar.setObjectName("timelines")             # (looks as the timeline's)
        self.tab_bar.setExpanding(False)
        self.tab_bar.setDrawBase(False)
        self.tab_bar.setTabsClosable(False)                 # our own X buttons (refresh_tabs)
        self.tab_bar.currentChanged.connect(self._tab_clicked)
        self.tab_bar.tabBarDoubleClicked.connect(lambda i: self._tab_rename(i))
        self.tab_bar.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tab_bar.customContextMenuRequested.connect(self._tab_menu)
        self.tab_add = QPushButton()
        self.tab_add.setObjectName("tool")
        self.tab_add.setIcon(icons.icon("plus"))
        self.tab_add.setToolTip(tr("新增分頁"))
        self.tab_add.clicked.connect(self.tabAddRequested)
        tabs_row = QHBoxLayout()
        tabs_row.setContentsMargins(0, 0, 0, 0)
        tabs_row.addWidget(self.tab_bar)
        tabs_row.addWidget(self.tab_add)
        tabs_row.addStretch(1)
        lay.addLayout(tabs_row)
        lay.addWidget(ToolbarScroll(bar))                  # (narrower than its buttons: scrolled sideways, not a wider window)
        self.note = QLabel(tr("選取有節點效果的片段（效果面板 → 新增效果 → 節點效果）"))
        self.note.setAlignment(Qt.AlignCenter)
        self.view = GraphView(self)
        lay.addWidget(self.note)
        self.split = QSplitter(Qt.Horizontal)                # (the line between the graph and the 參數 panel is dragged to size it)
        self.split.setChildrenCollapsible(False)
        self.panel = ParamPanel()
        self.panel.edited.connect(lambda name, f: self.eid and (self.groupSocketEdited.emit(self.eid, self.level, *name.split(":", 1), f)
                                                                 if self.panel.group else self.exposedEdited.emit(self.eid, name, f)))
        self.panel.moved.connect(lambda name, d: self.eid and (self.groupSocketMoved.emit(self.eid, self.level, *name.split(":", 1), d)
                                                               if self.panel.group else self.exposedMoved.emit(self.eid, name, d)))
        self.panel.removed.connect(lambda name: self.eid and (self.groupSocketRemoved.emit(self.eid, self.level, *name.split(":", 1))
                                                              if self.panel.group else self.removeExposedRequested.emit(self.eid, name)))
        self.panel.added.connect(lambda kind: self.eid and self.addExposedRequested.emit(self.eid, kind))
        self.panel.hide()
        self.picker = NodePicker()
        self.picker.picked.connect(lambda node: self.add_here(node))
        self.picker.hide()
        self._picker_sig = None
        self.split.addWidget(self.picker)                    # (the node list, the graph, the 參數 panel: in this order)
        self.split.addWidget(self.view)
        self.split.addWidget(self.panel)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 0)
        self.split.setSizes([260, 900, 300])
        lay.addWidget(self.split, 1)
        self.panel_btn.setChecked(self._side_open())         # (as it was left)
        self.picker_btn.setChecked(self._picker_open())
        self.view.hide()
        self.setFocusProxy(self.view)
        appevents.watch(self, (QEvent.ShortcutOverride, QEvent.KeyPress), self._panel_key)

    def _panel_key(self, obj, e):
        """N toggles the 參數 panel while the mouse is over the node editor (whatever has the focus, unless a field is being typed in)."""
        if (e.key() != Qt.Key_N or e.modifiers() & ~Qt.KeypadModifier or self.eid is None or not self.isVisible()
                or not self.underMouse() or not isinstance(obj, QWidget) or obj.window() is not self.window()):
            return False
        if escapekey.typing() is not None:               # (a node's own words too: N is a letter there)
            return False
        if e.type() == QEvent.KeyPress:
            self.set_panel(not self.panel_btn.isChecked())
        e.accept()
        return True

    @staticmethod
    def _side_open():
        try:
            return str(QSettings("KiaseCut", "KiaseCut").value("node_param_panel", True)).lower() not in ("false", "0")
        except Exception:
            return True

    def panel_opened(self, nid, name, default):
        """Whether the panel `name` of node nid is open: as the user left it (kept in the node, so it is saved with the project)."""
        return bool(((self.graph["nodes"].get(nid) or {}).get("open") or {}).get(name, default))

    def set_panel_opened(self, nid, name, on):
        node = self.graph["nodes"].get(nid)            # (written into the project's node itself: saved with it, not an undo step)
        if node is not None:
            node.setdefault("open", {})[name] = bool(on)

    @staticmethod
    def _picker_open():
        try:
            return str(QSettings("KiaseCut", "KiaseCut").value("node_picker_panel", False)).lower() in ("true", "1")
        except Exception:
            return False

    def set_picker(self, on):
        """Show or hide the 節點選擇器 (off to begin with; kept as it was left)."""
        self.picker.setVisible(bool(on) and self.eid is not None)
        try:
            QSettings("KiaseCut", "KiaseCut").setValue("node_picker_panel", "true" if on else "false")
        except Exception:
            pass
        if on:
            self.fill_picker()

    def fill_picker(self):
        """The picker's list again when what the Add menu offers changed (a path graph's nodes, the project's VFX Nodes, the user's effects, the language)."""
        if not self.picker.isVisible():
            return
        sig = (ng.is_path_graph(self.graph), ng.is_words_graph(self.graph), tuple(self._groups_here()), tuple(self.user_filters), i18n.language(),
               self.in_transition)
        if sig == self._picker_sig:
            return
        self._picker_sig = sig
        menu, box = self._add_menu_build(lambda _node: None)
        self.picker.fill(box)
        menu.deleteLater()

    def _groups_here(self):
        """[(name, id)] of the project's VFX Nodes of the group kind that work in the graph shown."""
        return sorted((m["name"], vid) for vid, m in self.vfx_trees.items()
                      if vfxtree.is_tree(m) and vfxtree.works_in({"vfx_nodes": self.vfx_trees}, vid, self.graph))

    def node_of_fx(self, payload):
        """The node a drag of the effects' format (FX_MIME) becomes in this graph, or None: a filter of the VFX tab (its
        settings too when it is an effect dragged off a clip), or a VFX Node of the group kind."""
        try:
            if payload.startswith('{"vfx"'):
                vid = json.loads(payload)["vfx"]
                m = self.vfx_trees.get(vid)
                return {"type": ng.GROUP, "vfx": vid} if vfxtree.is_tree(m) and vfxtree.works_in({"vfx_nodes": self.vfx_trees}, vid, self.graph) else None
            if payload.startswith("{"):
                d = json.loads(payload)
                ref, values = d["effect"]["filter"], dict(d["effect"].get("params") or {})
            else:
                ref, values = payload, {}
        except (ValueError, KeyError, TypeError, AttributeError):
            return None
        if ng.is_path_graph(self.graph) or ref in fx.GRAPHS or ref == ng.PICTURE or ref in PLACE_FILTERS:
            return None                                   # (動態模糊, 時間降噪...: the program draws the clip for them - nothing for a node)
        known = set(fx.builtin_refs(nodes=True)) | set(node_refs()) | {path for _name, path in self.user_filters}
        if ref not in known:
            return None
        node = {"type": ng.FILTER, "ref": ref}
        values = {k: v for k, v in values.items() if isinstance(k, str) and "." not in k}
        if values:
            node["set"] = values
        return node

    def add_here(self, node):
        """A node of the picker double-clicked: added in the middle of the view, where it is put down at once."""
        if self.eid:
            at = self.view.mapToScene(self.view.viewport().rect().center())
            self.add_dropped(node, at)

    def add_dropped(self, node, at):
        """A node of the picker put down (dragged onto the graph, or double-clicked) at scene point `at`: its middle is there, on the grid as a dragged node."""
        if not self.eid:
            return
        x, y = at.x() - WIDTH / 2, at.y() - HEAD / 2
        if self.view.snap:
            x, y = round(x / GRID) * GRID, round(y / GRID) * GRID
        node = dict(node, drop=True)
        if self.level:
            node["group"] = self.level
        self.addRequested.emit(self.eid, node, x, y)

    def add_dragged(self, node, at):
        """A node of the picker dragged onto the graph: made at once, stuck to the pointer as a pasted one is (so it is seen as it
        is - its panel and sockets - and the link it would go into is lit); the drop puts it down, leaving takes it back."""
        if not self.eid:
            return
        x, y = at.x() - WIDTH / 2, at.y() - HEAD / 2
        if self.view.snap:
            x, y = round(x / GRID) * GRID, round(y / GRID) * GRID
        node = dict(node)
        if self.level:
            node["group"] = self.level
        self.addRequested.emit(self.eid, node, x, y)

    def set_panel(self, on):
        """Show or hide the 參數 panel (N)."""
        self.panel_btn.blockSignals(True)
        self.panel_btn.setChecked(on)
        self.panel_btn.blockSignals(False)
        self.panel.setVisible(bool(on) and self.eid is not None and not ng.is_words_graph(self.graph))
        try:
            QSettings("KiaseCut", "KiaseCut").setValue("node_param_panel", "true" if on else "false")
        except Exception:
            pass
        if on:
            self.fill_panel()

    def fill_panel(self):
        self.panel.fonts, self.panel.sounds = self.fonts, self.sounds
        g = self.graph["nodes"].get(self.level) if self.eid and self.level else None
        if g is not None and g.get("type") == ng.GROUP:      # (inside a group: its interface, as Blender's Group panel)
            self.panel.fill_group(self.group_interface(self.level))
        else:
            self.panel.fill(ng.exposed(self.graph) if self.eid else [])

    def group_interface(self, gid):
        """The inputs and outputs of group gid as the panel lists them: a number input with its range and default."""
        node = self.graph["nodes"][gid]
        out = []
        for i in node.get("inputs") or []:
            q = ng.group_input_param(self.graph, gid, i["name"])
            x = {"name": "input:" + i["name"], "label": i.get("label") or i["name"], "type": "input"}
            if q is not None:
                x.update(type=q.type, lo=q.lo, hi=q.hi, default=q.default)
            out.append(x)
        return out + [{"name": "output:" + o["name"], "label": o.get("label") or o["name"], "type": "output"}
                      for o in node.get("outputs") or []]

    def set_fullscreen_mode(self, on):
        """Update the full-screen toggle to show the action it will take."""
        self.fullscreen_btn.setText(tr("返回原本版面 (Ctrl+Space)") if on else tr("全螢幕 (Ctrl+Space)"))

    # -- what it shows ---------------------------------------------------------------------------------
    def set_user_filters(self, filters):
        self.user_filters = list(filters)
        self.fill_picker()

    def set_transition(self, on):
        """Whether the open level is a transition: its Add menu then has 轉場 ▸ A / B."""
        if bool(on) != self.in_transition:
            self.in_transition = bool(on)
            self.fill_picker()

    def canvas_name(self, canvas):
        """What a 畫布解析度 node says it reads: "" the canvas the clip is on, "@project", or a compound's name."""
        if not canvas:
            return tr("這個片段所在的畫布")
        if canvas == "@project":
            return tr("專案的畫布")
        return next((name for cid, name in self.canvas_source() if cid == canvas), tr("{name}（已經不在）").format(name=canvas))

    def set_media(self, images, videos, compounds, tracks=()):
        """What the picture / video / compound / track nodes can show (as the effects panel's source menus have)."""
        media = {"image": list(images), "video": list(videos), "compound": list(compounds), "track": list(tracks)}
        if media != self.media:
            self.media = media
            self.view.viewport().update()

    def media_name(self, kind, src):
        """The name of what source src (a node's) shows, "" when nothing is chosen."""
        key = {"image": "image", "video": "video", "compound": "compound_id", "track": "track_id"}[kind]
        value = src.get(key)
        if not value:
            return ""
        return next((label for v, label in self.media.get(kind, []) if v == value), os.path.basename(str(value)) if kind in ("image", "video") else str(value))

    # -- the sound nodes ---------------------------------------------------------------------------------
    def set_sounds(self, sounds):
        sounds = [(k, n, list(ch)) for k, n, ch in sounds]
        if sounds != self.sounds:
            self.sounds = sounds
            if self.eid and self.panel.isVisible():
                self.fill_panel()
            self.view.viewport().update()

    def sound_name(self, nid, field):
        """What a 聲音來源 node shows in its 時間線 / 來源 row, "" when nothing is chosen."""
        src = self.sources.get(nid) or {}
        if not src.get(field):
            return ""
        level = next((x for x in self.sounds if x[0] == src.get("level")), None)
        if level is None:
            return tr("（已經不在）")
        if field == "level":
            return level[1]
        return next((label for k, label in level[2] if k == src.get("channel")), tr("（已經不在）"))

    def sound_menu(self, nid, field, global_pos):
        src = self.sources.get(nid) or {}
        menu = QMenu(self)
        choose = lambda level, channel: self.soundChosen.emit(self.eid, nid, level, channel)

        def channels(target, kid, items):
            for cid, label in items:
                target.addAction(label, lambda _=False, kid=kid, cid=cid: choose(kid, cid))
        mine = next((x for x in self.sounds if x[0] == src.get("level")), None)
        if field == "level":
            for kid, name, items in self.sounds:                   # (the channel stays when the new one has it)
                kept = src.get("channel") if any(c == src.get("channel") for c, _ in items) else "master"
                menu.addAction(name, lambda _=False, kid=kid, kept=kept: choose(kid, kept))
        elif mine is not None:
            channels(menu, mine[0], mine[2])
        else:
            for kid, name, items in self.sounds:
                channels(menu.addMenu(name), kid, items)
        if menu.isEmpty():
            menu.addAction(tr("（沒有可選的）")).setEnabled(False)
        self.popup(menu, global_pos)

    def meter_values(self, nid):
        node = self.graph["nodes"].get(nid) or {}
        return {**soundmeter.DEFAULTS, **(node.get("meter") or {}), **self._meter_draft.get(nid, {})}

    def meter_live(self, nid, values):
        """A box or a time of a 電平 → 數值 node is being dragged: the node shows it (the number follows once it is let go)."""
        self._meter_draft.setdefault(nid, {}).update(values)
        self.view.viewport().update()

    def meter_done(self, nid, values):
        """A box or a time is let go: the edit is asked for once the mouse event is over. It lays the nodes out again,
        which deletes the spectrum (and the node) the event is still being handled by - a crash."""
        self._meter_draft.setdefault(nid, {}).update(values)       # (shown until then)
        eid = self.eid

        def ask(values=dict(values)):
            self._meter_draft.pop(nid, None)
            node = (self.graph["nodes"].get(nid) if self.eid == eid else None) or {}
            have = {**soundmeter.DEFAULTS, **(node.get("meter") or {})}
            if eid and node and any(abs(have[k] - v) > 1e-9 for k, v in values.items()):
                self.meterEdited.emit(eid, nid, values)
            item = self.view.items_by_id.get(nid)
            if item is not None:
                item.refresh_spectrum()
        QTimer.singleShot(0, self, ask)

    def _meter_spec(self, nid):
        return soundmeter.node_spec(self.graph, self.sources, nid, self.params)

    def sound_time(self):
        """The time, on the clip's level, the 電平 → 數值 nodes show: the playhead's, and while playing the heard one's,
        which moves between two pictures too."""
        return self.sound_start + (self.t if self.heard_t is None else self.heard_t)

    def listening(self):
        """Whether a node shows a sound (a 電平 → 數值 node is in the graph looked at)."""
        return any(getattr(it, "spectrum", None) is not None for it in self.view.items_by_id.values())

    def hear_at(self, t):
        """While playing: the 電平 → 數值 nodes show the sound at clip time t; None: at the fields' time again."""
        if t is None and self.heard_t is None:
            return
        self.heard_t = t
        for item in self.view.items_by_id.values():
            if getattr(item, "spectrum", None) is None:
                continue
            item.refresh_spectrum()
            said = f"{self.meter_number(item.nid):.2f}"           # (the number by its output: painted with the node)
            if said != getattr(item, "said_number", None):
                item.said_number = said
                item.update()

    def meter_number(self, nid):
        return soundmeter.heard((self.eid, nid), self._meter_spec(nid), self.sound_time())

    def fill_spectrum(self, nid, widget):
        widget.set_values(self.meter_values(nid))
        spec = self._meter_spec(nid)
        sound = None if spec is None else soundmeter.node_sound(spec)
        if sound is not None:
            at = int(self.sound_time() * soundmeter.RATE / ng.US) - soundmeter.N // 2
            piece = np.zeros(soundmeter.N, np.float32)
            lo, hi = max(at, 0), min(at + soundmeter.N, len(sound))
            if hi > lo:
                piece[lo - at:hi - at] = sound[lo:hi]
            widget.say("" if len(sound) else tr("這裡沒有聲音"))
            widget.feed(piece)
            return
        if spec is None:
            src = ng.sound_source(ng.flatten(self.graph), nid)
            why = tr("接一個「聲音來源」") if src is None else \
                "" if ng.sound_choice(self.graph, self.sources, self.params, src)[1] else \
                tr("在「效果」面板選聲音來源") if (src, ng.SOUND_PICK) in ng.binds(self.graph) else tr("在「聲音來源」節點選來源")
        else:
            why = self.sound_problems.get(soundmeter.node_key(spec)) or tr("分析聲音中…")
        widget.say(why)
        widget.clear_sound()

    def view_state(self):
        """How the editor is looked at, to save with the project: the effect, the group looked into, the zoom and
        the centre of the graph, and the 參數 panel."""
        out = {"panel": self.panel_btn.isChecked()}
        if self.panel.isVisible():
            out["panel_w"] = self.panel.width()
        if self.eid is not None:
            v = self.view
            c = v.mapToScene(v.viewport().rect().center())
            out.update(effect=self.eid, level=self.level, zoom=round(v.transform().m11(), 4),
                       cx=round(c.x(), 1), cy=round(c.y(), 1))
        if len(self.tabs) > 1 or self.tab_views:
            views = dict(self.tab_views)
            if self.tab_key is not None and self.eid is not None:
                views[self.tab_key] = self._tab_view()
            out.update(tabs=list(self.tabs), tab_views={k: d for k, d in views.items() if k in self.tabs})
        return out

    def set_view_state(self, d):
        """Put the editor back as view_state() left it (what is gone is left out)."""
        if not isinstance(d, dict):
            return
        self.set_panel(bool(d.get("panel", True)))
        w = d.get("panel_w")
        if isinstance(w, (int, float)) and self.panel.isVisible():
            total = max(self.split.width(), 1000)
            side = self.picker.width() if self.picker.isVisible() else 0
            self.split.setSizes([side, max(100, total - side - int(w)), int(w)])
        tabs = d.get("tabs")
        if isinstance(tabs, list):
            self.tabs = [k for k in tabs if isinstance(k, str) and k in self.tab_names]
            self.tab_views = {k: v for k, v in (d.get("tab_views") or {}).items() if k in self.tabs and isinstance(v, dict)} \
                if isinstance(d.get("tab_views"), dict) else {}
            self._tabs_sig = None
            self.refresh_tabs()
        if self.eid is None or d.get("effect") not in {eid for eid, _ in self.effects}:
            return
        if d["effect"] != self.eid:
            self.show_clip(self.clip, d["effect"], self.t)
        level = d.get("level") or ""
        if level != self.level and (self.graph["nodes"].get(level) or {}).get("type") == ng.GROUP:
            self.level = level
            self.rebuild(False)
        try:
            zoom, cx, cy = float(d["zoom"]), float(d["cx"]), float(d["cy"])
        except (KeyError, TypeError, ValueError):
            return
        v = self.view
        v.resetTransform()
        v.scale(min(8.0, max(ZOOM_MIN, zoom)), min(8.0, max(ZOOM_MIN, zoom)))
        v.centerOn(cx, cy)

    def show_clip(self, clip, want=None, t=0):
        """Show a node effect of clip (None: nothing): want, else the one shown before, else the first; its
        fields at clip time t."""
        was = (self.clip or {}).get("id"), self.eid
        self.clip = clip
        es = edit.graph_effects(clip, t) if clip else []
        names = [(e["id"], tr("VFX：{name}").format(name=self.vfx_names.get(e["vfx"], "")) if e.get("vfx")
                  else tr("文字節點") if e["filter"] == fx.TEXTFX
                  else (tr("路徑效果 {n}") if e["filter"] == fx.PATHFX else tr("節點效果 {n}")).format(n=i + 1))
                 for i, e in enumerate(x for x in es if x["filter"] != fx.TEXTFX)]
        if len(names) < len(es):                             # (a text's own first, not counted among its effects)
            names.insert(0, (es[0]["id"], tr("文字節點")))
        if names != self.effects:
            self.effects = names
            self.combo.blockSignals(True)
            self.combo.clear()
            for eid, name in names:
                self.combo.addItem(name, eid)
            self.combo.blockSignals(False)
        e = next((x for x in es if x["id"] == (want or self.eid)), es[0] if es else None)
        if e is None:
            self.eid, self._sig, self._placed = None, None, None
            self.note.show()
            self.unshare_btn.hide()
            self.panel.hide()
            self.picker.hide()
            self.view.hide()
            self.view.scene().clear()
            self.view.items_by_id, self.view.link_items, self.view.links_of = {}, [], {}
            self.view.keeper.clear()
            return
        self.combo.blockSignals(True)
        self.combo.setCurrentIndex(max(0, self.combo.findData(e["id"])))
        self.combo.blockSignals(False)
        self.unshare_btn.setVisible(bool(e.get("vfx")))
        self.note.hide()
        self.view.show()
        words = e["filter"] == fx.TEXTFX                    # (a text's: its parameters are the variables of the inspector, nothing in it is a picture)
        for b in (self.panel_btn, self.save_btn, self.group_btn, self.thumb_btn):
            b.setEnabled(not words)
        self.panel.setVisible(self.panel_btn.isChecked() and not words)
        self.picker.setVisible(self.picker_btn.isChecked())
        self.fill_picker()
        key = tab_key(clip, e)
        arriving = key != self.tab_key                      # (another tab's graph: its own view and selection come back)
        if arriving:
            self._leave_tab()
            self.tab_key = key
            self.view.scene().clearSelection()
        self.tab_names[key] = tab_label(clip, e, self.vfx_names)
        if key not in self.tabs:
            self.tabs.append(key)
        self.refresh_tabs()
        first = self.eid != e["id"]
        if first:
            self.level = ""
        self.eid = e["id"]
        self.t = t
        # The editor's own copies: a field dragged or typed in is written here so it shows at once, and reaches the project
        # through the signals - written into the project's own, the undo history's "before" would already hold the new value.
        # (While a field is held, the same effect shown again keeps what the drag has put there.)
        if self._scrub is None or self.synced or was != (clip.get("id"), e["id"]):
            self.params = dict(e["params"])
            self.sources = {k: dict(v) for k, v in (e.get("sources") or {}).items()}
        gsig = json.dumps(e["graph"])
        if gsig != self._gsig[0]:                           # (the graph without where its nodes sit: worked out only when the graph changed)
            g = e["graph"]
            self._gsig = (gsig, json.dumps(dict(g, nodes={nid: {k: v for k, v in n.items() if k not in ("x", "y")}
                                                           for nid, n in g["nodes"].items()})))
        sig = self._gsig[1] + self.shown_sig(e, gsig)
        if sig != self._sig or (gsig != self._placed and (self.level or first)):
            self._sig, self._placed = sig, gsig
            self.graph = e["graph"]
            self.rebuild(first)
            if self.panel.isVisible():
                self.fill_panel()
        elif gsig != self._placed:                          # (nodes were only moved: they are put there, nothing is built again)
            self._placed = gsig
            self.graph = e["graph"]
            self.place_nodes()
        else:
            for it in self.view.items_by_id.values():
                if getattr(it, "inline", None) or getattr(it, "spectrum", None) is not None:
                    it.refresh_inline()
            if self._redrawn():                             # (the values only)
                self.view.viewport().update()
        if arriving and key in self.tab_views:
            self._put_view(self.tab_views[key])

    def _redrawn(self):
        """Whether the nodes, the graph being the same, look other than they were drawn last. The clip is shown again with every picture of
        the preview and every step of a drag, mostly with nothing new here: drawing the nodes each time took 20 - 50 ms of it."""
        if self.view.backdrop_visible or any(n["type"] in SOUND_NODES for n in self.graph["nodes"].values()):
            return True                                     # (the clip's handles over the picture behind the nodes; what is heard now)
        return self.view.keeper.drawn_from() != self.view.keeper.stamp

    # -- the tabs: one per graph opened for editing (a VFX Node, or a clip's own node effect), as the timeline's -----
    def _tab_view(self):
        """How the graph shown is looked at: the group looked into, zoom, centre and the selected nodes."""
        v = self.view
        c = v.mapToScene(v.viewport().rect().center())
        return {"level": self.level, "zoom": round(v.transform().m11(), 4), "cx": round(c.x(), 1), "cy": round(c.y(), 1),
                "sel": sorted(self.selected())}

    def _leave_tab(self):
        if self.tab_key is not None and self.eid is not None:
            self.tab_views[self.tab_key] = self._tab_view()

    def _put_view(self, d):
        """Look at the graph as _tab_view() left it (what is gone is left out)."""
        level = d.get("level") or ""
        if level != self.level and (self.graph["nodes"].get(level) or {}).get("type") == ng.GROUP or (level == "" and self.level):
            self.level = level
            self.rebuild(False)
        try:
            zoom, cx, cy = float(d["zoom"]), float(d["cx"]), float(d["cy"])
        except (KeyError, TypeError, ValueError):
            return
        v = self.view
        v.resetTransform()
        v.scale(min(8.0, max(ZOOM_MIN, zoom)), min(8.0, max(ZOOM_MIN, zoom)))
        v.centerOn(cx, cy)
        sel = set(d.get("sel") or ())
        for i, it in v.items_by_id.items():
            it.setSelected(i in sel)
        self.selection_changed()

    def set_tab_names(self, names):
        """The graphs that exist, {tab key: label} (the main window knows the project): a tab of one that is gone is dropped."""
        self.tab_names = dict(names)
        self.restore_tab()

    def reset_tabs(self):
        """Another project: no tabs."""
        self.tabs, self.tab_key, self.tab_names, self.tab_views = [], None, {}, {}
        self.refresh_tabs()

    def refresh_tabs(self):
        """One tab per graph opened - each with an X (closing hides the tab, the graph stays); the graph shown always has one."""
        self.tabs = [k for k in self.tabs if k in self.tab_names]
        sig = (tuple((k, self.tab_names[k]) for k in self.tabs), self.tab_key)
        if sig == self._tabs_sig:
            return
        self._tabs_sig = sig
        self._tabs_updating = True
        while self.tab_bar.count():
            self.tab_bar.removeTab(0)
        many = len(self.tabs) > 1
        for k in self.tabs:
            i = self.tab_bar.addTab(self.tab_names[k])
            self.tab_bar.setTabData(i, k)
            close = QPushButton()
            close.setObjectName("tool")
            close.setIcon(icons.icon("close"))
            close.setIconSize(QSize(12, 12))
            close.setFixedSize(18, 18)
            close.setToolTip(tr("關閉這個分頁（節點圖保留）"))
            close.clicked.connect(lambda _=False, k=k: self.close_tab(k))
            self.tab_bar.setTabButton(i, QTabBar.RightSide, close)
            close.setVisible(many)                          # (setTabButton shows it)
            if k == self.tab_key:
                self.tab_bar.setCurrentIndex(i)
        self._tabs_updating = False

    def restore_tab(self):
        """The graph shown has a tab (a tab was closed, but no other graph could be shown instead)."""
        if self.tab_key in self.tab_names and self.tab_key not in self.tabs:
            self.tabs.append(self.tab_key)
        self.refresh_tabs()

    def close_tab(self, key):
        """Hide a tab; when it was the one shown, the one after it (else before) takes over."""
        if len(self.tabs) < 2 or key not in self.tabs:
            return
        i = self.tabs.index(key)
        self.tabs.remove(key)
        self.tab_views.pop(key, None)
        after = self.tabs[min(i, len(self.tabs) - 1)]
        self._tabs_sig = None
        self.refresh_tabs()
        if key == self.tab_key:
            self.tabRequested.emit(after)

    def _tab_clicked(self, i):
        if not self._tabs_updating and i >= 0 and self.tab_bar.tabData(i) != self.tab_key:
            self.tabRequested.emit(self.tab_bar.tabData(i))

    def _tab_rename(self, i):
        key = self.tab_bar.tabData(i) if i >= 0 else None
        if key and key.startswith("vfx:"):
            self.tabRenameRequested.emit(key)

    def tab_anchor(self, key):
        """(widget, rect) of a tab, where its rename box opens (inplace.ask_name)."""
        i = next((k for k in range(self.tab_bar.count()) if self.tab_bar.tabData(k) == key), -1)
        return (self.tab_bar, self.tab_bar.tabRect(i)) if i >= 0 else self.tab_bar

    def _tab_menu(self, pos):
        i = self.tab_bar.tabAt(pos)
        if i < 0:
            return
        key = self.tab_bar.tabData(i)
        menu = QMenu(self)
        if key.startswith("vfx:"):
            menu.addAction(tr("重新命名…"), lambda: self.tabRenameRequested.emit(key))
        menu.addAction(tr("關閉分頁"), lambda: self.close_tab(key)).setEnabled(len(self.tabs) > 1)
        menu.exec(self.tab_bar.mapToGlobal(pos))

    def curve_live(self, nid, q, keys):
        """A key of a curve in a node is being dragged: the node's picture and the preview follow at once."""
        key = ng.param_key(nid, q.name)
        if not curves.is_animated(self.params.get(key)):
            self.params[key] = keys
        self.view.viewport().update()
        self.paramLive.emit(self.eid, "fx:" + self.eid, key, keys)

    def curve_done(self, nid, q, keys):
        self.paramEdited.emit(self.eid, ng.param_key(nid, q.name), keys)

    def shown_sig(self, e, gsig):
        """Which rows of the nodes (@show) the settings hide: when it changes, the boxes are laid out again. Only the
        nodes whose filter has an @show are looked at (found once per graph: gsig is the graph as text), not every node on
        every tick of the playhead."""
        svgs = frozenset(i for i, s in (e.get("sources") or {}).items() if svgimage.is_svg(s.get("image")))
        if self._showers_of != (e["id"], gsig, svgs):
            self._showers_of = (e["id"], gsig, svgs)
            self._showers = []
            self._carried = ng.carried_by(e["graph"], svgs)
            for nid, node in e["graph"]["nodes"].items():
                if node.get("type") == ng.FILTER or ng.is_soundpic(node) or ng.is_vecop(node):
                    d = ng.node_def(node)
                    if d.input_show or any(p.show for p in d.params) or getattr(d, "labels", None):
                        self._showers.append((nid, d))
        out = []
        for nid, d in self._showers:
            named = fx.named(d, {p.name: curves.value(e["params"].get(ng.param_key(nid, p.name), p.default), self.t) for p in d.params})
            named = ng.as_used(named, self._carried.get(nid))
            out.append((nid, [n for n in [x for x, _ in d.inputs] + [o for o, _ in d.outputs] + ["src"] + [p.name for p in d.params] if not fx.shown(d, n, named)]
                        + [f"@{n}={fx.label_of(d, n, '', named)}" for n in getattr(d, "labels", {})]))       # (@label: a box whose names change is built again)
        self._hidden = {nid: tuple(names) for nid, names in out}
        return json.dumps(out)

    def _box_sig(self, nid, node, ins):
        """(what the box of node nid is built from, as something to compare; its filter's definition) - None for a node whose
        box is always built again: one that shows something of the rest of the graph (the effect's parameters, a group's
        sockets, the options of the menu it is linked into) or of the sound."""
        t = node["type"]
        if t in (ng.PARAMS, ng.INPUT, ng.GROUP, ng.SOUND_SOURCE, ng.SOUND_LEVEL, ng.LFO) or ng.is_menu_constant(node):
            return None
        d = fx.for_node(node) if t == ng.FILTER else None
        return (json.dumps({k: v for k, v in node.items() if k not in ("x", "y")}, sort_keys=True, default=str), tuple(ins),
                self.show_thumbs, ng.is_path_graph(self.graph), self._hidden.get(nid), self.eid, self.level), d

    def place_nodes(self):
        """The graph's nodes are somewhere else and nothing more (a drag let go, its undo, 整理): each box goes there."""
        v = self.view
        nodes = self.graph["nodes"]
        for nid, it in v.items_by_id.items():
            node = nodes.get(nid)
            if node is None:
                continue
            it.node = node
            at = QPointF(node.get("x", 0.0), node.get("y", 0.0))
            if it.pos() != at:
                it.setPos(at)
        r = v.scene().itemsBoundingRect()
        v.scene().setSceneRect(SCENE_EXTENT.united(r.adjusted(-1500, -1500, 1500, 1500)))
        v.viewport().update()

    def rebuild(self, fit=False):
        self.finish_rename(False)
        v = self.view
        keep = {i for i, it in v.items_by_id.items() if it.isSelected()}
        sc = v.scene()
        was, was_links = v.items_by_id, v.link_items
        self.edit_proxy = None
        v.items_by_id, v.link_items, v.links_of = {}, [], {}
        v.over = v.grabbed = None                          # (they pointed at items that go now)
        self.viewed = ng.viewed(self.graph)                # (the node a 預覽 node shows: the graph's, so it changes only here)
        hold = v.carrying
        nodes = self.graph["nodes"]
        if self.level and (nodes.get(self.level) or {}).get("type") != ng.GROUP:
            self.level = ""
        here = {nid: node for nid, node in nodes.items() if (node.get("group") or "") == self.level}
        links = [(l["from"], l["to"], l["socket"], l.get("out") or "") for l in self.graph["links"]
                 if l["from"] in here and l["to"] in here]
        self.pseudo = {}
        if self.level:                                      # inside a group: its own sockets at the sides
            g = nodes[self.level]
            xs = [n.get("x", 0.0) for n in here.values()] or [0.0]
            ys = [n.get("y", 0.0) for n in here.values()] or [0.0]
            self.pseudo = {PORT_IN: {"type": "groupin", "x": min(xs) - 300, "y": min(ys),
                                     "items": [{"name": i["name"], "label": i["label"]} for i in g.get("inputs") or []]},
                           PORT_OUT: {"type": "groupout", "x": max(xs) + 340, "y": min(ys),
                                      "items": [{"name": o["name"], "label": o["label"]} for o in g.get("outputs") or []]}}
            links += [(PORT_IN, m, sk, i["name"]) for i in g.get("inputs") or [] for m, sk in i.get("to") or [] if m in here]
            links += [(o["from"], PORT_OUT, o["name"], o.get("out") or "") for o in g.get("outputs") or [] if o["from"] in here]
        v.pseudo_links = [l for l in links if PORT_IN in l[:1] or PORT_OUT in l[1:2]]
        # A box whose node, links in and rows are what they were is kept as it is - with its picture (NodeItem._paint_kept):
        # one link made or one node added used to build and draw every box of the graph again.
        ins = {}
        for l in self.graph["links"]:
            ins.setdefault(l["to"], []).append((l["socket"], l["from"], l.get("out") or ""))
        sigs = {nid: self._box_sig(nid, node, ins.get(nid, ())) for nid, node in here.items()}
        same = {nid: it for nid, it in was.items() if nid in sigs and sigs[nid] is not None and shiboken6.isValid(it)
                and getattr(it, "box_sig", None) == sigs[nid][0] and getattr(it, "box_def", None) is sigs[nid][1]}
        reuse = {}                                          # a link between two kept boxes is kept too (a graph of a thousand links)
        if same:
            wanted = set(links)
            lifted = {id(l) for l in v.lifted}
            for ln, a, b, sock, out in was_links:
                key = (a, b, sock, out)
                if a in same and b in same and key in wanted and key not in reuse and id(ln) not in lifted and shiboken6.isValid(ln):
                    reuse[key] = ln
        if same:
            stay = {id(it) for it in same.values()} | {id(ln) for ln in reuse.values()}
            stay |= {id(x[0]) for x in (v.rubber, v.reverse, v.cut) if x} | {id(v.snap_ring)}      # (a link being dragged goes on)
            for item in sc.items():
                if item.parentItem() is None and id(item) not in stay:
                    sc.removeItem(item)
            v.keeper.forget(stay)
        else:
            sc.clear()
            v.keeper.clear()
        for nid, node in list(here.items()) + list(self.pseudo.items()):
            it = same.get(nid)
            if it is not None:
                it.node = node
                at = QPointF(node.get("x", 0.0), node.get("y", 0.0))
                if it.pos() != at:
                    it.setPos(at)
                if isinstance(it, NodeItem):
                    it.typing = None                        # (the box typed in went with the rest)
                    if it.inline or it.spectrum is not None:
                        it.refresh_inline()
            else:
                it = {ng.REROUTE: RerouteItem, ng.FRAME: FrameItem}.get(node["type"], NodeItem)(nid, node, self)
                if sigs.get(nid) is not None:
                    it.box_sig, it.box_def = sigs[nid]
                sc.addItem(it)
            v.items_by_id[nid] = it
            it.setSelected(nid in keep)
        for a_id, b_id, socket, out in links:
            a, b = v.items_by_id.get(a_id), v.items_by_id.get(b_id)
            if a is None or b is None or b.row_of(socket) is None or out not in [o for o, _ in a.outputs()]:
                continue
            ln = reuse.pop((a_id, b_id, socket, out), None)
            if ln is None:
                ln = Link()
                ln.route(a.output_pos(out), b.input_pos(socket))
                sc.addItem(ln)
            else:
                ends = (a.output_pos(out), b.input_pos(socket))
                if ends != ln.ends:
                    ln.route(*ends)
                if ln.lit:
                    ln.normal()
            v.link_items.append((ln, a_id, b_id, socket, out))
        for ln in reuse.values():                           # (kept for a link that is not drawn after all)
            sc.removeItem(ln)
        v.index_links()
        v.colour_links()
        flat = {"nodes": here, "links": [l for l in self.graph["links"] if l["from"] in here and l["to"] in here]}
        v.zones = sorted(((ng.zone_role(here[a])[0], [a, b, *ng.body(flat, a, b)]) for a, b in ng.zone_pairs(flat)), key=lambda z: -len(z[1]))     # (outer zones under inner ones)
        self.here.setText((tr("位置：根 › ") + (nodes[self.level].get("label") or tr("群組"))) if self.level else "")
        self.leave_btn.setVisible(bool(self.level))
        r = sc.itemsBoundingRect()
        sc.setSceneRect(SCENE_EXTENT.united(r.adjusted(-1500, -1500, 1500, 1500)))      # (a huge fixed canvas, so the view can be dragged far out as in Blender)
        if fit:
            v.fit()
        if hold:                                            # (nodes held by the pointer stay held)
            v.carry([i for i in hold["ids"]], hold["remove"], hold.get("grab", False))
            if v.carrying:
                v.carrying["start"] = {i: p for i, p in hold["start"].items() if i in v.items_by_id}
                if hold.get("grab"):                        # (a grab goes on from where the pointer is, wraps included)
                    v.carrying["off"], v.carrying["pos"] = hold["off"], hold.get("pos")

    # -- the fields of the nodes -------------------------------------------------------------------------
    class Values:
        """What a node's fields show now."""

        def __init__(self, vals, d, shape, color):
            self.vals, self.d, self.shape, self.color = vals, d, shape, color
            self.named = fx.named(d, vals) if d is not None else {}

        def get(self, name):
            return self.vals.get(name)

        def enabled(self, p):
            return fx.enabled(p, self.named)

    def field_key(self, nid, q):
        """The key in the effect's params a field of node nid edits: a group node's number input holds its own value (group_value_key)."""
        if (self.graph["nodes"].get(nid) or {}).get("type") == ng.GROUP:
            return ng.group_value_key(nid, q.name)
        return ng.param_key(nid, q.name)

    def node_values(self, nid):
        node = self.graph["nodes"].get(nid) or {}
        src = self.sources.get(nid) or {}
        if node.get("type") == ng.GROUP:                    # (its number inputs: the value each holds)
            vals = {}
            for name, _label in ng.sockets(node):
                v = ng.group_value(self.graph, self.params, nid, name)
                if v is not None:
                    vals[name] = curves.value(v, self.t)
            return self.Values(vals, None, "", [1.0, 1.0, 1.0, 1.0])
        if node.get("type") == ng.SOUND_LEVEL:
            return self.Values(self.meter_values(nid), None, "", [1.0, 1.0, 1.0, 1.0])
        if node.get("type") != ng.FILTER and not ng.is_drawn(node):
            return self.Values({}, None, src.get("shape", "rectangle"), src.get("color") or [1.0, 1.0, 1.0, 1.0])
        d = ng.node_def(node)
        vals = {p.name: curves.value(self.params.get(ng.param_key(nid, p.name), p.default), self.t) for p in d.params}
        if not ng.is_vecop(node) and ng.is_drawn(node):         # (where it sits: the source's own fields)
            vals.update({p.name: curves.value(src.get(p.name, p.default), self.t) for p in ng.node_place_params(node)})
        got = self.Values(vals, d, "", [1.0, 1.0, 1.0, 1.0])
        got.named = ng.as_used(got.named, self._carried.get(nid))
        return got

    def field_number(self, nid, row, cell):
        """The number a field holds (None: it holds none)."""
        if row["kind"] != "param":
            return None
        q, v = row["p"], self.node_values(nid).get(row["p"].name)
        if q.type in ("float", "int"):
            return float(v)
        if q.type in ("vec2", "vec3"):
            return float((list(v) + [0.0] * 3)[cell])
        return None

    def limits(self, nid, q, soft):
        """(lo, hi) a number may take (None: no limit): dragging keeps to the soft range of the field, typing reaches
        the hard one (as the number boxes of the panels: Blender's soft and hard limits)."""
        if soft:
            return q.lo, q.hi
        if getattr(q, "place", False):
            return {"w": (0.01, None), "h": (0.01, None), "fit": (0.0, None)}.get(q.name, (None, None))
        if ng.is_asset(self.graph["nodes"].get(nid) or {}) and q.name in assets.FIELD_INFO:
            return assets.hard_range(q.name)
        return None, None

    def set_number(self, nid, row, cell, value, final=True):
        """A number field scrubbed or typed: clamped, asked for, and shown at once. final False: while it is still being
        scrubbed - only the preview follows (paramLive); the edit (an undo step) comes with the last value (commit_scrub)."""
        q = row["p"]
        lo, hi = self.limits(nid, q, soft=not final)
        value = min(max(value, lo if lo is not None else -UNBOUNDED), hi if hi is not None else UNBOUNDED)
        key = self.field_key(nid, q)
        if (self.graph["nodes"].get(nid) or {}).get("type") == ng.SOUND_LEVEL:     # (kept in the node, not the effect's params)
            lo, hi = soundmeter.RANGES[q.name]
            value = round(min(max(value, lo), hi), 4)
            self.meter_live(nid, {q.name: value})
            item = self.view.items_by_id.get(nid)
            if item is not None:
                item.refresh_spectrum()
            if final:
                self._scrub = None
                self.meter_done(nid, {q.name: value})
            else:
                self._scrub = (nid, row, cell, value)
            return
        if q.type == "int":
            new = int(round(value))
        elif q.type == "float":
            new = round(value, 4)
        else:
            cur = list(self.node_values(nid).get(q.name))
            cur[cell] = round(value, 4)
            new = cur
        place = getattr(q, "place", False)
        if place:
            src = self.sources.get(nid)
            if src is not None:
                src[q.name] = liveedit.with_value(src.get(q.name), self.t, new)
        else:
            self.params[key] = liveedit.with_value(self.params.get(key), self.t, new)
        self.view.viewport().update()
        if not final:
            self._scrub = (nid, row, cell, new[cell] if isinstance(new, list) else new)   # (a vector's one cell, not the whole list)
            self.paramLive.emit(self.eid, f"fxsrc:{self.eid}:{nid}" if place else "fx:" + self.eid, q.name if place else key, new)
            return
        self._scrub = None
        if place:
            self.placeEdited.emit(self.eid, nid, q.name, new)
        else:
            self.paramEdited.emit(self.eid, key, new)

    def commit_scrub(self):
        """The mouse is let go after scrubbing a field: the value it ended on is the edit."""
        if self._scrub is not None:
            nid, row, cell, value = self._scrub
            self.set_number(nid, row, cell, value)

    def ctrl_wheel(self, view, e):
        """Ctrl + the wheel over a field of a node: a number goes up / down 0.01 a notch (a whole number one), a tick is set by up and
        cleared by down, a menu goes to the previous / next choice. True when the event was for a field."""
        from . import wheel
        item = view.itemAt(e.position().toPoint())
        while item is not None and not isinstance(item, NodeItem):
            item = item.parentItem()
        if item is None or not self.eid:
            return False
        hit = item.field_at(item.mapFromScene(view.mapToScene(e.position().toPoint())))
        if hit is None or hit[0]["kind"] != "param":
            return False
        row, cell = hit
        q, nid = row["p"], item.nid
        key = self.field_key(nid, q)
        v = self.node_values(nid).get(q.name)
        steps = wheel.whole_notches(e, (nid, q.name, cell))
        if q.type not in ("bool", "menu", "float", "int", "vec2", "vec3"):
            return False
        if not steps:
            return True
        if q.type == "bool":
            if bool(v) != (steps > 0):
                self.paramEdited.emit(self.eid, key, steps > 0)
        elif q.type == "menu" and q.items:
            now = fx.menu_index(q, v)
            new = min(max(now - steps, 0), len(q.items) - 1)
            if new != now:
                self.paramEdited.emit(self.eid, key, q.items[new])
        elif q.type in ("float", "int", "vec2", "vec3"):
            cur = self.field_number(nid, row, cell)
            if cur is not None:
                self.set_number(nid, row, cell, cur + steps * (1 if q.type == "int" else 0.01))
                after = self.field_number(nid, row, cell)
                if after is not None and after != cur:
                    item.hop(row, cell).kick(1 if after > cur else -1)
        return True

    def field_clicked(self, item, row, cell, global_pos):
        """A field pressed and let go without dragging: a tick turns over, a menu / colour / text box opens."""
        nid, kind = item.nid, row["kind"]
        gp = global_pos.toPoint() if hasattr(global_pos, "toPoint") else global_pos
        if kind == "panel":
            self.set_panel_opened(nid, row["label"], not row["panel"])
            QTimer.singleShot(0, self.rebuild)
            return
        if kind == "shape":
            menu = QMenu(self)
            for sid, name in ng.SHAPES:
                menu.addAction(tr(name), lambda sid=sid: self.shapeEdited.emit(self.eid, nid, sid, None))
            self.popup(menu, gp)
            return
        if kind == "live":
            self.liveToggled.emit(self.eid, nid, not bool((self.sources.get(nid) or {}).get("static_live")))
            return
        if kind in SOUND_FIELDS:
            self.sound_menu(nid, SOUND_FIELDS[kind], gp)
            return
        if kind == "canvaspick":
            menu = QMenu(self)
            now = str(self.graph["nodes"][nid].get("canvas") or "")
            choices = [("", self.canvas_name(""))] + [("@project", self.canvas_name("@project"))] + [(cid, name) for cid, name in self.canvas_source()]
            for cid, name in choices:
                act = menu.addAction(name, lambda _=False, cid=cid: self.canvasChosen.emit(self.eid, nid, cid))
                act.setCheckable(True)
                act.setChecked(cid == now)
            self.popup(menu, gp)
            return
        if kind == "rackpick":
            menu = QMenu(self)
            for rname, rkind in self.rack_source():
                menu.addAction(rname, lambda _=False, rn=rname, rk=rkind: self.rackChosen.emit(self.eid, nid, rn, rk))
            if menu.isEmpty():
                menu.addAction(tr("（全局參數架是空的）")).setEnabled(False)
            self.popup(menu, gp)
            return
        if kind == "media":
            node_kind = self.graph["nodes"][nid]["kind"]
            menu = QMenu(self)
            svg = bool(self.graph["nodes"][nid].get("svg"))              # (an SVG picture: only SVG files are offered)
            for value, label in self.media.get(node_kind, []):
                if not svg or str(value).lower().endswith(".svg"):
                    menu.addAction(label, lambda value=value: self.mediaChosen.emit(self.eid, nid, value))
            if node_kind in ("image", "video"):
                menu.addSeparator()
                menu.addAction(tr("瀏覽 SVG 檔…") if svg else tr("瀏覽圖片檔…") if node_kind == "image" else tr("瀏覽影片檔…"), lambda: self.mediaChosen.emit(self.eid, nid, ""))
            if menu.isEmpty():
                menu.addAction(tr("（沒有可選的）")).setEnabled(False)
            self.popup(menu, gp)
            return
        if kind == "shapecolor":
            self._pick(nid, self.node_values(nid).color, lambda c: self.shapeEdited.emit(self.eid, nid, None, c), item, row)
            return
        if kind == "text":
            old = (self.sources.get(nid) or {}).get("content", ng.TEXT_CONTENT)
            self._type_words(item, row, old, lambda got: self.textEdited.emit(self.eid, nid, got, None))
            return
        if kind == "font":
            self._choose_font(item, row, (self.sources.get(nid) or {}).get("font_path"), lambda path: self.textEdited.emit(self.eid, nid, None, path),
                              live=lambda path: self.paramLive.emit(self.eid, f"fxsrc:{self.eid}:{nid}", "font_path", path))
            return
        if kind == "fontvalue":
            self._choose_font(item, row, self.graph["nodes"][nid].get("value"), lambda path: self.fontEdited.emit(self.eid, nid, path),
                              live=lambda path: self.paramLive.emit(self.eid, f"fxnode:{self.eid}:{nid}", "value", path))
            return
        if kind == "string":
            old = str(self.graph["nodes"][nid].get("value", ""))
            self._type_words(item, row, old, lambda got: self.stringEdited.emit(self.eid, nid, got))
            return
        q = row["p"]
        key = self.field_key(nid, q)
        v = self.node_values(nid).get(q.name)
        if q.type == "string":                              # (a value node's words: typed in right in the node, as a 字串 node's)
            self._type_words(item, row, str(v if v is not None else ""), lambda got: self.paramEdited.emit(self.eid, key, got))
        elif q.type == "bool":
            self.paramEdited.emit(self.eid, key, not bool(v))
        elif q.type == "menu":
            groups = menugroups.of(q.items)
            if groups:                                          # (a Math node's 運算, a Mix node's 混合模式: groups side by side)
                said = {c: item.say_choice(q, c) for c in q.items}
                back = {shown: c for c, shown in said.items()}      # (the menu gives back what it showed)
                live = self.synced and (lambda name: self.paramLive.emit(self.eid, "fx:" + self.eid, key, back[name]))   # (the mouse on one shows it)
                self.group_menu = GroupMenu(self, [(tr(title), [said[c] for c in group]) for title, group in groups],
                                            said[q.items[fx.menu_index(q, v)]] if q.items else None,
                                            lambda name: self.paramEdited.emit(self.eid, key, back[name]),
                                            live or None, self.liveCancelled.emit if live else None)
                self.group_menu.show_at(gp)
                return
            menu = QMenu(self)
            for name in q.items:
                act = menu.addAction(item.say_choice(q, name), lambda name=name: self.paramEdited.emit(self.eid, key, name))
                pic = icons.marker_choice_icon(q, name)           # (箭頭端點: each end mark drawn beside its name)
                if pic is not None:
                    act.setIcon(pic)
            self.popup(menu, gp)
        elif q.type == "color":
            self._pick(nid, v, lambda c: self.paramEdited.emit(self.eid, key, c), item, row,
                       live=lambda c: self.paramLive.emit(self.eid, "fx:" + self.eid, key, c))
        elif q.type == "lut":                               # (a .cube file: picked from the files, or cleared)
            menu = QMenu(self)
            menu.addAction(tr("選擇 .cube 檔…"), lambda: self._pick_lut(key, str(v or "")))
            if v:
                menu.addAction(tr("清除"), lambda: self.paramEdited.emit(self.eid, key, ""))
            self.popup(menu, gp)
        elif q.type in ("float", "int", "vec2", "vec3"):
            self._type_number(item, row, cell)

    def _pick_lut(self, key, old):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, tr("選擇 LUT 檔"), os.path.dirname(old) if old else "", tr("LUT (*.cube)"))
        if path:
            self.paramEdited.emit(self.eid, key, path.replace("\\", "/"))

    def _pick(self, nid, colour, done, item, row, live=None):
        from .colorpick import pick_color, qcolor, rgba
        c = list(colour) + [1.0] * 4
        start = qcolor("#%02x%02x%02x" % tuple(int(round(max(0, min(1, x)) * 255)) for x in c[:3]))
        start.setAlphaF(max(0.0, min(1.0, c[3])))
        col = pick_color(self, start, tr("顏色"), live=(lambda c: live(rgba(c))) if live else None,
                         cancel=self.liveCancelled.emit if live else None)
        if col is not None:
            done(rgba(col))

    def _type_number(self, item, row, cell):
        """A text box over the number's field: Enter keeps what was typed, Esc or leaving it does not."""
        q = row["p"]
        n = 3 if q.type == "vec3" else 2 if q.type == "vec2" else 1
        box = item.field_rect(row, cell, n)
        le = QLineEdit(number_text(q, self.field_number(item.nid, row, cell)))
        le.setFrame(False)
        le.setAlignment(Qt.AlignCenter)                  # (where the number is drawn: the box looks the same, now with a caret)
        self._field_look(le)
        # numbers only, and no input method: with a 注音 / 拼音 one on, the digit keys were taken as letters (the box showed nothing typed);
        # a spin box says the same to the system by itself, a plain line edit over the graph does not
        le.setInputMethodHints(Qt.ImhFormattedNumbersOnly | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase)
        if sys.platform != "android":                    # (Android: the input method is the keyboard itself - without it there is none to type with)
            le.setAttribute(Qt.WA_InputMethodEnabled, False)
        proxy = self.view.scene().addWidget(le)
        proxy.setZValue(10)
        proxy.setPos(item.mapToScene(box.topLeft()))
        proxy.resize(box.width(), box.height())
        le.selectAll()
        le.setFocus()
        softkeyboard.show()
        self.edit_proxy = proxy
        self._typing(item, (row["y"], cell))

        def finish(keep):
            if self.edit_proxy is not proxy:
                return
            self.edit_proxy = None
            self._typing(item, None)
            softkeyboard.put_away()
            text = le.text()
            QTimer.singleShot(0, lambda: drop_proxy(proxy))
            if keep:
                try:
                    value = float(text)
                except ValueError:
                    return
                nid = item.nid
                QTimer.singleShot(0, lambda: self.set_number(nid, row, cell, value))      # (a turn later: the edit rebuilds the nodes, and this box with them, while its key is still being handled)
        le.returnPressed.connect(lambda: finish(True))
        le.editingFinished.connect(lambda: finish(False))
        self.edit_finish = finish

    # -- asking for edits ------------------------------------------------------------------------------
    def selected(self):
        return [i for i, it in self.view.items_by_id.items() if it.isSelected()]

    def selection_changed(self):
        sel = self.selected()
        one = sel[0] if len(sel) == 1 else ""
        if one != self._selected:
            self._selected = one
            self.nodeSelected.emit(self.eid or "", one)

    def carry(self, ids, remove=True):
        """Nodes made now (ids) are stuck to the pointer till a click."""
        self.view.carry(list(ids), remove)
        self.selection_changed()

    def grab_selected(self):
        """G: the selected nodes follow the pointer till a click or Enter (Esc puts them back)."""
        ids = [i for i in self.selected() if i not in (PORT_IN, PORT_OUT)]
        if ids and self.eid:
            self.view.carry(ids, False, True)

    def select(self, nid):
        for i, it in self.view.items_by_id.items():
            it.setSelected(i == nid)
        self.selection_changed()

    def remove_selected(self):
        ids = [i for i in self.selected() if self.graph["nodes"][i]["type"] != ng.OUTPUT]
        if ids and self.eid:
            self.removeRequested.emit(self.eid, ids)

    def mute_selected(self):
        ids = [i for i in self.selected() if self.graph["nodes"][i]["type"] == ng.FILTER]
        if ids and self.eid:
            self.muteRequested.emit(self.eid, ids, not all(self.graph["nodes"][i].get("mute") for i in ids))

    def collapse_selected(self):
        """H: fold the selected nodes (or unfold them): only their outputs, main inputs and linked inputs stay. Kept in the node, saved with
        the project, not an undo step (as an open panel)."""
        self._fold(self.selected())

    def fold_node(self, nid):
        """The triangle of node nid's head was clicked."""
        if self.graph:
            self._fold([nid])

    def _fold(self, ids):
        nodes = self.graph["nodes"]
        ids = [i for i in ids if i in nodes and ng.collapsible(nodes[i])]
        if not ids:
            return
        on = not all(nodes[i].get("collapsed") for i in ids)
        for i in ids:
            if on:
                nodes[i]["collapsed"] = True
            else:
                nodes[i].pop("collapsed", None)
        self.rebuild()

    def option_menu(self, nid, sock, pos):
        """Right click on an option of a Menu Switch: rename, delete, move."""
        node = self.graph["nodes"][nid]
        items = ng.vecop_items(node) if ng.is_vecop(node) else [i for i in node.get("items") or []]
        at = next((k for k, i in enumerate(items) if i["sock"] == sock), None)
        if at is None or not self.eid:
            return
        menu = QMenu(self)
        if not ng.is_vecop(node) and dynamic.renamable(fx.get(node["ref"]).dynamic):
            menu.addAction(tr("重新命名選項…"), lambda: self._rename_option(nid, sock, items[at]["name"]))
        up = menu.addAction(tr("往上移"), lambda: self.itemRequested.emit(self.eid, nid, "up", sock, "", "", ""))
        up.setEnabled(at > 0)
        down = menu.addAction(tr("往下移"), lambda: self.itemRequested.emit(self.eid, nid, "down", sock, "", "", ""))
        down.setEnabled(at < len(items) - 1)
        menu.addSeparator()
        rm = menu.addAction(tr("刪除選項"), lambda: self.itemRequested.emit(self.eid, nid, "remove", sock, "", "", ""))
        rm.setEnabled(len(items) > 2)
        self.popup(menu, pos)

    def _rename_option(self, nid, sock, old):
        got = self.ask_text(tr("選項名稱"), old)
        if got is not None and got.strip() and got != old:
            self.itemRequested.emit(self.eid, nid, "rename", sock, got, "", "")

    def popup(self, menu, pos):
        menu.exec(pos)

    fonts = ()                                                # the installed fonts, [{"name", "path"}] (the main window's list)

    def font_name(self, path):
        """The name a font file goes by in the list (its file name when it is not in it)."""
        hit = next((f["name"] for f in self.fonts if f["path"] == path), None)
        return hit or (os.path.splitext(os.path.basename(path or ""))[0] or tr("（預設字體）"))

    def _field_look(self, widget):
        """An edit box over a node's field looks like the field itself: no frame or background of its own (the field's box is
        drawn under it), the node's font and ink, no scroll bars."""
        from . import node_style
        widget.setFont(self.view.viewport().font())
        widget.setProperty("kcField", "node")              # (motion.py's outline: the node draws the field's box itself)
        widget.setAttribute(Qt.WA_TranslucentBackground, True)
        name = "QTextEdit" if hasattr(widget, "viewport") else "QLineEdit"
        widget.setStyleSheet(f"{name} {{ background: transparent; border: none; padding: 0; margin: 0; color: {QColor(node_style.INK).name()}; }}")
        if hasattr(widget, "viewport"):
            widget.viewport().setAutoFillBackground(False)
            widget.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            widget.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def _typing(self, item, key):
        """The field (row y, cell) of item being typed in (None: none): it draws its box but not its words."""
        if shiboken6.isValid(item):
            item.typing = key
            item.update()

    def _inline(self, item, row, widget):
        """Put `widget` over the field of `row` of item, in the node editor itself: returns the proxy and a finish(keep) that
        takes it away again (a press anywhere else keeps what is typed, as for a number)."""
        box = item.field_rect(row)
        extra = getattr(widget, "extra_h", 0)                 # (room under the field's box: a words box's last line is a whole ROW)
        widget.setFixedSize(round(box.width()), round(box.height()) + extra)        # (as big as the field it covers)
        proxy = self.view.scene().addWidget(widget)
        proxy.setZValue(10)
        proxy.setPos(item.mapToScene(box.topLeft()))
        self.edit_proxy = proxy
        self._typing(item, (row["y"], 0))

        def finish(keep, then=None):
            if self.edit_proxy is not proxy:
                return
            self.edit_proxy = None
            self._typing(item, None)
            softkeyboard.put_away()
            QTimer.singleShot(0, lambda: drop_proxy(proxy))
            if keep and then is not None:
                then()
        self.edit_finish = finish
        return proxy, finish

    def _type_words(self, item, row, old, done):
        """The words of a string or a text typed in right in the node: Enter keeps them (Shift+Enter makes a new line), so does a
        press anywhere outside the box (in the editor or elsewhere); Esc puts them back. A press inside the box only moves the cursor."""
        from PySide6.QtWidgets import QPlainTextEdit
        from .node_panel import FieldWords
        ed = FieldWords(ROW)
        self._field_look(ed)
        ed.setPlainText(old)
        proxy, finish = self._inline(item, row, ed)

        def keep(on):
            got = ed.toPlainText()
            finish(on, lambda: done(got) if got != old else None)
        ed.confirmed.connect(lambda: keep(True))
        ed.cancelled.connect(lambda: keep(False))
        ed.lost.connect(lambda: keep(True))
        self.edit_finish = keep
        ed.selectAll()
        ed.setFocus()
        softkeyboard.show()

    def _choose_font(self, item, row, path, done, live=None):
        """A font, picked from a list opened under the node's field: a search box on top, the installed fonts below (as tall as the
        node editor leaves room for), and a font file to browse; done(path) hears the choice, live(path) each font the keys step to
        (shown, not chosen yet: put back with liveCancelled when the list closes without a choice)."""
        from PySide6.QtCore import QRect
        from PySide6.QtWidgets import QFileDialog
        from . import bigcombo
        browse = tr("瀏覽字型檔…")
        combo = QComboBox(self)                                 # (only holds the names for the list; it is never shown)
        combo.hide()
        combo.addItems([f["name"] for f in self.fonts] + [browse])
        combo.setCurrentIndex(next((i for i, f in enumerate(self.fonts) if f["path"] == path), 0))
        field = item.field_rect(row)
        scene_box = item.mapRectToScene(field).toRect()
        top_left = self.view.viewport().mapToGlobal(self.view.mapFromScene(scene_box.topLeft()))
        bottom_right = self.view.viewport().mapToGlobal(self.view.mapFromScene(scene_box.bottomRight()))
        anchor = QRect(top_left, bottom_right)
        view = self.view.viewport()
        bounds = QRect(view.mapToGlobal(view.rect().topLeft()), view.mapToGlobal(view.rect().bottomRight()))

        def chosen(name):
            if name == browse:
                got, _ = QFileDialog.getOpenFileName(self, tr("選擇字型檔"), "", tr("字型 (*.ttf *.otf *.ttc *.otc)"))
                if got:
                    done(got.replace("\\", "/"))
            else:
                hit = next((f["path"] for f in self.fonts if f["name"] == name), None)
                if hit is not None:
                    done(hit)
        combo.textActivated.connect(chosen)
        if live is not None and self.synced:
            combo.kcPreview = lambda i: i < len(self.fonts) and live(self.fonts[i]["path"])
            combo.kcPreviewCancel = self.liveCancelled.emit
        self.font_popup = bigcombo.Popup(combo, anchor, bounds)

    def ask_text(self, title, text, multi=False):
        from PySide6.QtWidgets import QInputDialog
        if multi:
            got, ok = QInputDialog.getMultiLineText(self, title, title, text)
        else:
            got, ok = QInputDialog.getText(self, title, title, text=text)
        return got if ok else None

    def frame_menu(self, item, pos):
        """Double click on a frame: its label, its note, its colour."""
        menu = QMenu(self)
        node = item.node

        def ask(key, title, multi):
            got = self.ask_text(title, node.get(key, ""), multi)
            if got is not None and got != node.get(key):
                self.frameEdited.emit(self.eid, item.nid, {key: got})
        menu.addAction(tr("改標籤…"), lambda: ask("label", tr("標籤"), False))
        menu.addAction(tr("改文字…"), lambda: ask("text", tr("文字"), True))
        colors = menu.addMenu(tr("顏色"))
        names = {"gray": N_("灰"), "red": N_("紅"), "orange": N_("橘"), "green": N_("綠"), "blue": N_("藍"), "purple": N_("紫")}
        for key in ng.FRAME_COLORS:
            colors.addAction(tr(names[key]), lambda _=False, k=key: self.frameEdited.emit(self.eid, item.nid, {"color": k}))
        self.popup(menu, pos.toPoint() if hasattr(pos, "toPoint") else pos)

    # -- groups ---------------------------------------------------------------------------------------
    def node_of(self, nid):
        return self.graph["nodes"].get(nid) or self.pseudo[nid]

    def link_at(self, nid, socket):
        """The link into socket of nid, as {"from", "out"} (None: there is none) - one from the group's own input too."""
        for l in self.graph["links"]:
            if l["to"] == nid and l["socket"] == socket and l["from"] in self.view.items_by_id:
                return l
        for a, b, sk, out in self.view.pseudo_links:
            if b == nid and sk == socket and a == PORT_IN:
                return {"from": a, "out": out}
        return None

    def drop_link(self, src, out, old, hit, pos, gpos):
        """A link dragged from output out of src let go at hit (None: in the empty); old: (node, socket) it was
        picked up from."""
        gid = self.level
        into = hit if hit and hit[0] == "in" and hit[1] != src else None
        if src == PORT_IN:                                  # from a group input: onto a member's socket
            name = "" if out == GHOST else out
            if into and into[1] != PORT_OUT:
                self.groupPortRequested.emit(self.eid, gid, into[1], into[2], None, name, *(old or ("", "")))
            elif hit is None and old:
                self.unplug(old[0], old[1], None)
            return
        if into and ng.is_list_maker(self.node_of(into[1])):  # onto the long socket of a 組成列表: one more item, at the place it is let go
            it = self.view.items_by_id.get(into[1])
            held = list(it.pill or ()) if it is not None else []
            at = held.index(into[2]) if into[2] in held else len(held)
            if old and old[0] == into[1]:                   # (one of its own links, dragged to another place)
                at = it.slot_at(pos) if it is not None else at
                if old[1] in held and min(at, len(held) - 1) != held.index(old[1]):
                    self.itemRequested.emit(self.eid, into[1], "place", old[1], str(min(at, len(held) - 1)), "", "")
            elif src != into[1]:
                moved = "\x1f".join(old) if old and old[0] != PORT_OUT else ""
                self.itemRequested.emit(self.eid, into[1], "insert", moved, "" if into[2] == GHOST_ITEM else str(at), src, out)
            return
        if into and into[2] == GHOST_ITEM:                  # onto the empty socket of a Menu Switch: a new option with the link in it
            if src != into[1] and not (self.node_of(src)["type"] in (ng.PARAMS,) or ng.gives_params(self.node_of(src), out)):
                self.itemRequested.emit(self.eid, into[1], "add", "", "", src, out)
            return
        if into and into[1] == PORT_OUT:                    # onto a group output
            name = "" if into[2] == GHOST_IN else into[2]
            self.groupPortRequested.emit(self.eid, gid, src, "", out, name, "", "")
            return
        if old and old[0] == PORT_OUT:                      # a group output picked up and let go elsewhere
            if hit is None:
                self.unplug("", "", old[1])
            return
        if into and ng.gives_params(self.node_of(src), out):       # (onto a number input of a node: its parameter takes it)
            it = self.view.items_by_id.get(into[1])
            r = it.row_of(into[2]) if it is not None else None
            if r is not None and r.get("kind") == "param" and r.get("p") is not None and not r["socket"].startswith(ng.PARAM):
                into = (into[0], into[1], ng.PARAM + r["p"].name)
        if into:
            if out == GHOST:
                self.exposeRequested.emit(self.eid, src, into[1], into[2])
            elif old and old != (into[1], into[2]) and old[0] != PORT_OUT:   # (a picked up link moves: its old place is freed in the same step)
                self.relinkRequested.emit(self.eid, src, into[1], into[2], out, old[0], old[1])
            elif old != (into[1], into[2]):
                self.connectRequested.emit(self.eid, src, into[1], into[2], out)
        elif hit is None and old:
            self.disconnectRequested.emit(self.eid, old[0], old[1])
        elif hit is None and not ng.gives_params(self.node_of(src), out) and self.node_of(src)["type"] not in (ng.PARAMS, "groupin") + tuple(ng.WORDS):   # a link let go in the empty: add a node there to take it
            if self.view.colour_up(src, out) == SOCKET_COLORS["sound"]:
                self.sound_link_menu(pos, gpos, (src, out))
            else:
                self.add_menu(pos, gpos, (src, out))

    def sound_link_menu(self, scene_pos, global_pos, link=None, feed=None):
        """What takes a sound (link: let go in the empty) or gives one (feed: dragged out of a sound input)."""
        menu = QMenu(self)
        takers = [(N_("聲音來源"), {"type": ng.SOUND_SOURCE})] if feed else [(N_("電平 → 數值"), {"type": ng.SOUND_LEVEL})] + [
            (ng.SOUND_PICTURE_NAMES[k], {"type": ng.SOURCE, "kind": k}) for k in ng.SOUND_PICTURES]
        for name, what in takers + [(N_("繞線點"), {"type": ng.REROUTE})]:
            def ask(_=False, what=what):
                node = {**what, **({"group": self.level} if self.level else {})}
                if feed:
                    self.addFeedingRequested.emit(self.eid, node, scene_pos.x(), scene_pos.y(), feed[0], feed[1])
                else:
                    self.addLinkedRequested.emit(self.eid, node, scene_pos.x(), scene_pos.y(), link[0], link[1])
            menu.addAction(tr(name), ask)
        self.popup(menu, global_pos)

    def unplug(self, member, socket, output):
        if self.level and self.eid:
            self.groupUnplugRequested.emit(self.eid, self.level, member, socket, output)

    def enter(self, gid):
        if (self.graph["nodes"].get(gid) or {}).get("type") == ng.GROUP:
            self.level = gid
            self.rebuild(True)
            if self.panel.isVisible():
                self.fill_panel()

    def leave(self):
        if self.level:
            parent = self.graph["nodes"][self.level].get("group") or ""
            self.level = parent
            self.rebuild(True)
            if self.panel.isVisible():
                self.fill_panel()

    def group_selected(self):
        ids = [i for i in self.selected() if self.graph["nodes"][i]["type"] not in (ng.OUTPUT, ng.FRAME)]
        if ids and self.eid:
            self.groupRequested.emit(self.eid, ids)

    def ungroup_selected(self):
        for i in self.selected():
            if self.graph["nodes"][i]["type"] == ng.GROUP:
                self.ungroupRequested.emit(self.eid, i)

    def tab(self):
        """Tab: into the selected group, else out of the one looked into."""
        one = [i for i in self.selected() if self.graph["nodes"][i]["type"] == ng.GROUP]
        if len(one) == 1:
            self.enter(one[0])
        else:
            self.leave()

    def rename_group(self, gid):
        node = self.graph["nodes"].get(gid)
        got = self.ask_text(tr("群組名稱"), node.get("label", "")) if node else None
        if got and got != node.get("label"):
            self.groupRenamed.emit(self.eid, gid, got)

    # -- naming nodes ---------------------------------------------------------------------------------
    def rename_selected(self):
        """F2: the selected node's name (the one when exactly one is selected)."""
        sel = self.selected()
        if len(sel) == 1:
            self.rename_node(sel[0])
        elif not sel and str(self.tab_key or "").startswith("vfx:"):      # (nothing picked: the VFX Node's own tab)
            self.tabRenameRequested.emit(self.tab_key)

    def edit_lfo(self, nid):
        """The LFO dialog for LFO node nid; what it gives goes out as lfoEdited."""
        from .lfodialog import ask_lfo
        node = self.graph["nodes"].get(nid) or {}
        if node.get("type") != ng.LFO or self.eid is None:
            return
        eid = self.eid
        linked = any(l.get("to") == nid and l.get("socket") == ng.LFO_TIME for l in self.graph.get("links") or ())
        spec = ask_lfo(self, tr("LFO：{name}").format(name=node.get("label") or "LFO"), node.get("lfo"),
                       tr("沒有接「時間」時用片段的時間（秒）；接了就用接進來的數字當秒數"),
                       live=lambda got: self.paramLive.emit(eid, f"fxnode:{eid}:{nid}", "lfo", got[0]),
                       now=None if linked else lambda: self.t / ng.US, transport=self.transport,
                       beats=None if linked else self.beats, follows=not str(self.tab_key or "").startswith("vfx:"))
        self.liveCancelled.emit()                                # (what was shown while it was set)
        if spec is not None:
            self.lfoEdited.emit(eid, nid, spec)

    def lfo_number(self, nid):
        """What LFO node nid gives at the playhead (its 時間 unlinked: the clip's time)."""
        from .. import lfo
        node = self.graph["nodes"].get(nid) or {}
        return lfo.safe(node.get("lfo") or lfo.make(), self.t / ng.US)

    def rename_node(self, nid):
        """A line edit over the head of node nid: Enter keeps the name, Esc (or leaving it) puts it back."""
        item = self.view.items_by_id.get(nid)
        node = self.graph["nodes"].get(nid)
        if item is None or node is None or not self.eid or node["type"] == ng.REROUTE:
            return
        self.finish_rename(False)
        view = self.view
        box = view.mapFromScene(item.mapToScene(item.title_rect())).boundingRect()
        edit = QLineEdit(item.title, view.viewport())
        edit.setGeometry(box.adjusted(0, 0, 0, 4))
        edit.setFont(QFont(edit.font().family(), max(6, int(edit.font().pointSizeF() * min(1.6, max(0.8, view.transform().m11()))))))
        edit.setObjectName("nodeRename")
        done = []

        def end(keep):
            if done:
                return
            done.append(1)
            if self.rename_box is not None and self.rename_box[0] is edit:
                self.rename_box = None
            text = edit.text().strip()
            edit.hide()
            edit.setParent(None)
            edit.deleteLater()
            view.setFocus()
            if keep and text != item.title:
                self.nodeRenamed.emit(self.eid, nid, text)
        self.rename_box = (edit, end)
        edit.returnPressed.connect(lambda: end(True))
        edit.installEventFilter(_RenameKeys(edit, end))
        edit.show()
        edit.setFocus()
        edit.selectAll()

    rename_box = None

    def finish_rename(self, keep):
        """Close the name box being typed in (keep: its text is the name)."""
        box, self.rename_box = self.rename_box, None
        if box is not None and shiboken6.isValid(box[0]):
            box[1](keep)

    # -- the menu of a node ---------------------------------------------------------------------------
    def node_menu_actions(self, ids):
        """[(text, callback)] or [(text, callback, the command of its key)] the menu of nodes ids offers (None: a line between).
        A later feature (設為獨立 ...) adds its entry here."""
        nodes = self.graph["nodes"]
        kinds = {nodes[i]["type"] for i in ids}
        one = ids[0] if len(ids) == 1 else None
        acts = []
        if one is not None:
            acts.append((tr("重新命名…"), lambda: self.rename_node(one), "node.rename"))
        if kinds == {ng.GROUP} and one is not None:
            acts.append((tr("進入群組"), lambda: self.enter(one), "node.tab"))
        if one is not None and nodes[one].get("type") == ng.LFO:
            from .. import lfo
            from . import lfodialog
            acts.append((tr("編輯 LFO…"), lambda: self.edit_lfo(one)))
            spec = nodes[one].get("lfo") or lfo.make()
            acts.append((tr("複製 LFO"), lambda: lfodialog.copy_lfo(spec)))
            if lfodialog.copied is not None:
                acts.append((tr("貼上 LFO"), lambda: self.lfoEdited.emit(self.eid, one, lfodialog.paste_lfo(spec["offset"], None, False, None, False))))
        if one is not None and nodes[one].get("type") == ng.PARAMS:        # (Blender's hide unused sockets, for a Group Input)
            on = ng.used_only(nodes[one])
            acts.append((tr("列出所有參數") if on else tr("只列出用到的參數"), lambda: self.usedOnlyRequested.emit(self.eid, one, not on)))
        if one is not None and nodes[one].get("type") == ng.GROUP and nodes[one].get("vfx") in self.vfx_trees:
            acts.append((tr("重新命名 VFX Node…"), lambda: self.renameVfxRequested.emit(nodes[one]["vfx"])))
        shared = [i for i in ids if nodes[i].get("type") == ng.GROUP and nodes[i].get("vfx") and self.vfx_users.get(nodes[i]["vfx"], 0) > 1]
        if shared:                                          # (Blender's Make Single User: this node gets a copy of the VFX Node)
            acts.append((tr("設為獨立（不再共用）"), lambda: [self.singleUserRequested.emit(self.eid, i) for i in shared]))
        if one is not None and ng.is_vecop(nodes[one]) and not ng.is_number_node(nodes[one]):
            acts.append((tr("轉成路徑片段（固定在目前這格）"), lambda: self.bakeRequested.emit(self.eid, one)))
        acts.append((tr("移動"), self.grab_selected, "node.grab"))
        if kinds - {ng.OUTPUT, ng.GROUP}:
            acts.append((tr("建立副本"), self.duplicate_selected, "node.duplicate"))
            acts.append((tr("複製"), self.copy_selected, "node.copy"))
        filters = [i for i in ids if nodes[i]["type"] == ng.FILTER]
        if filters:
            off = all(nodes[i].get("mute") for i in filters)
            acts.append((tr("取消停用") if off else tr("停用"), self.mute_selected, "node.mute"))
        folding = [i for i in ids if ng.collapsible(nodes[i])]
        if folding:
            acts.append((tr("展開") if all(nodes[i].get("collapsed") for i in folding) else tr("摺疊"), self.collapse_selected, "node.collapse"))
        acts.append(None)
        if kinds - {ng.OUTPUT, ng.FRAME}:
            acts.append((tr("建立群組"), self.group_selected, "node.group"))
        if ng.GROUP in kinds:
            acts.append((tr("解散群組"), self.ungroup_selected, "node.ungroup"))
        if kinds - {ng.FRAME}:
            acts.append((tr("加入框架"), self.frame_selected, "node.frame"))
        acts.append(None)
        if kinds - {ng.OUTPUT}:
            acts.append((tr("刪除"), self.remove_selected, "node.delete"))
            acts.append((tr("刪除並保留連線"), self.dissolve_selected, "node.dissolve"))
        return acts

    def node_menu(self, nid, global_pos):
        """Right click on node nid: the menu for it, or for the selection when it is part of it."""
        if not self.eid or nid not in self.graph["nodes"]:
            return
        if nid not in self.selected():
            self.select(nid)
        ids = [i for i in self.selected() if i in self.graph["nodes"]]
        menu = QMenu(self)
        for a in self.node_menu_actions(ids):
            if a is None:
                if menu.actions() and not menu.actions()[-1].isSeparator():
                    menu.addSeparator()
            else:
                shortcuts.hint(menu.addAction(a[0], a[1]), a[2] if len(a) > 2 else None)
        if menu.actions() and menu.actions()[-1].isSeparator():
            menu.removeAction(menu.actions()[-1])
        self.popup(menu, global_pos)

    def set_show_thumbs(self, on):
        self.show_thumbs = bool(on)
        self.thumbsToggled.emit(self.show_thumbs)
        self.rebuild()

    def set_thumbs(self, data):
        """{effect id: {node id: {output: (w, h, RGBA bytes)}}} from the preview: what the thumbnails show."""
        from PySide6.QtGui import QImage
        mine = data.get(self.eid) or {}
        self.thumbs = {nid: {o: QImage(b, w, h, w * 4, QImage.Format_RGBA8888_Premultiplied).copy()
                             for o, (w, h, b) in outs.items()} for nid, outs in mine.items()}
        if self.show_thumbs:
            self.view.viewport().update()

    def thumb_image(self, nid, out):
        return (self.thumbs.get(nid) or {}).get(out)

    def view_node(self, nid):
        """Ctrl + Shift + click on node nid: step the preview along nid's outputs (then off)."""
        node = self.graph["nodes"][nid]
        if node["type"] in (ng.OUTPUT, ng.VIEWER, ng.SOUND_SOURCE) or node["type"] == ng.PARAMS and not ng.is_words_graph(self.graph) or not self.eid:
            return
        names = [s.name for s in ng.nodetypes.outputs(self.graph, nid)]
        if not names:                                       # (a 變數 node of a text that has none)
            return
        now = ng.viewed(self.graph)
        if now and now[0] == nid:
            k = names.index(now[1]) + 1 if now[1] in names else 0
        else:
            k = 0
        if k >= len(names):
            self.viewerRequested.emit(self.eid, "", "")
        else:
            self.viewerRequested.emit(self.eid, nid, names[k])

    def copy_selected(self):
        ids = self.selected()
        pack = vfxtree.pack({"vfx_nodes": self.vfx_trees}, {"graph": self.graph, "params": self.params, "sources": self.sources}, ids)
        if pack["nodes"]:
            CLIPBOARD["pack"] = pack

    def paste_here(self, at=None):
        pack = CLIPBOARD["pack"]
        if not (pack and self.eid):
            return
        if at is None:
            at = self.view.mapToScene(self.view.mapFromGlobal(self.view.cursor().pos()))
            if not self.view.viewport().rect().contains(self.view.mapFromGlobal(self.view.cursor().pos())):
                at = self.view.mapToScene(self.view.viewport().rect().center())
        self.pasteRequested.emit(self.eid, pack, at.x(), at.y())

    def _moves(self, new):
        """Ask for the positions new {node id: (x, y)} (those that changed)."""
        new = {i: p for i, p in new.items() if (round(p[0], 3), round(p[1], 3)) != (round(self.graph["nodes"][i].get("x", 0.0), 3), round(self.graph["nodes"][i].get("y", 0.0), 3))}
        if new and self.eid:
            self.moveRequested.emit(self.eid, new)

    def align(self, how):
        """how: left / right / top / bottom / hcenter / vcenter / hspread / vspread of the selected nodes."""
        its = {i: self.view.items_by_id[i] for i in self.selected() if self.graph["nodes"][i]["type"] != ng.FRAME}
        if len(its) < 2:
            return
        box = {i: it.sceneBoundingRect() for i, it in its.items()}
        new = {}
        left, right = min(r.left() for r in box.values()), max(r.right() for r in box.values())
        top, bottom = min(r.top() for r in box.values()), max(r.bottom() for r in box.values())
        for i, r in box.items():
            p = its[i].pos()
            dx = dy = 0.0
            if how == "left":
                dx = left - r.left()
            elif how == "right":
                dx = right - r.right()
            elif how == "top":
                dy = top - r.top()
            elif how == "bottom":
                dy = bottom - r.bottom()
            elif how == "hcenter":
                dx = (left + right) / 2 - r.center().x()
            elif how == "vcenter":
                dy = (top + bottom) / 2 - r.center().y()
            new[i] = (p.x() + dx, p.y() + dy)
        if how in ("hspread", "vspread"):
            h = how == "hspread"
            order = sorted(box, key=lambda i: box[i].left() if h else box[i].top())
            total = sum(box[i].width() if h else box[i].height() for i in order)
            gap = ((right - left) if h else (bottom - top)) - total
            gap /= len(order) - 1
            at = left if h else top
            for i in order:
                r, p = box[i], its[i].pos()
                new[i] = (p.x() + (at - r.left()), p.y()) if h else (p.x(), p.y() + (at - r.top()))
                at += (r.width() if h else r.height()) + gap
        self._moves(new)

    def arrange(self):
        """Every node in a column by how far it is from the start, left to right, tidy rows in each."""
        cols = {}
        for i, d in ng.depths(self.graph).items():
            if self.graph["nodes"][i]["type"] != ng.FRAME and i in self.view.items_by_id:
                cols.setdefault(d, []).append(i)
        new, x = {}, 0.0
        for d in sorted(cols):
            y, width = 0.0, 0.0
            for i in sorted(cols[d], key=lambda i: (self.graph["nodes"][i].get("y", 0.0), i)):
                r = self.view.items_by_id[i].sceneBoundingRect()
                new[i] = (x + (self.view.items_by_id[i].pos().x() - r.left()), y + (self.view.items_by_id[i].pos().y() - r.top()))
                y += r.height() + 30
                width = max(width, r.width())
            x += width + 80
        self._moves(new)

    def tidy_menu(self, pos):
        menu = QMenu(self)
        for key, text in (("left", N_("靠左對齊")), ("right", N_("靠右對齊")), ("top", N_("靠上對齊")), ("bottom", N_("靠下對齊")),
                          ("hcenter", N_("水平置中")), ("vcenter", N_("垂直置中")), ("hspread", N_("水平均分")), ("vspread", N_("垂直均分"))):
            menu.addAction(tr(text), lambda _=False, k=key: self.align(k))
        menu.addSeparator()
        menu.addAction(tr("自動排列（全部）"), self.arrange)
        self.popup(menu, pos)

    def frame_selected(self):
        """Ctrl+J: a frame around the selected nodes."""
        items = [self.view.items_by_id[i] for i in self.selected() if self.graph["nodes"][i]["type"] != ng.FRAME]
        if not items or not self.eid:
            return
        r = items[0].sceneBoundingRect()
        for it in items[1:]:
            r = r.united(it.sceneBoundingRect())
        r = r.adjusted(-24, -FrameItem.BAR - 16, 24, 24)
        self.addRequested.emit(self.eid, {"type": ng.FRAME, "w": r.width(), "h": r.height(), **({"group": self.level} if self.level else {})}, r.x(), r.y())

    def duplicate_selected(self):
        ids = [i for i in self.selected() if self.graph["nodes"][i]["type"] != ng.OUTPUT]
        if ids and self.eid:
            self.duplicateRequested.emit(self.eid, ids)

    def dissolve_selected(self):
        ids = [i for i in self.selected() if self.graph["nodes"][i]["type"] != ng.OUTPUT]
        if ids and self.eid:
            self.dissolveRequested.emit(self.eid, ids)

    def parameter_menu(self, nid, name, global_pos):
        menu = QMenu(self)
        menu.addAction(tr("刪除這個參數"), lambda: self.removeExposedRequested.emit(self.eid, name))
        self.popup(menu, global_pos)

    def feed_menu(self, nid, sock, scene_pos, global_pos):
        """A link dragged out of input `sock` of node nid was let go in the empty: the nodes that can feed it, as Blender's link
        drag search - a constant starts at the value the input held. What only the effect's own parameters feed (a shape's
        or a text's values) offers just 參數輸入, which makes that value a parameter."""
        node = self.graph["nodes"].get(nid)
        if not self.eid or node is None or nid in (PORT_IN, PORT_OUT) or sock in (GHOST, GHOST_ITEM, GHOST_IN):
            return
        if ng.socket_kind(self.graph, nid, sock) == "sound":
            self.sound_link_menu(scene_pos, global_pos, feed=(nid, sock))
            return
        if ng.takes_picture(self.graph, nid, sock) and sock not in ng.WORDS.values():
            self.add_menu(scene_pos, global_pos, feed=(nid, sock))
            return
        if sock in ng.WORDS.values():
            kind = next(t for t, s_ in ng.WORDS.items() if s_ == sock)
            options = [(N_("字串") if kind == ng.STRING else N_("字體"), {"type": kind}), (N_("參數輸入（效果自己的參數）"), {"type": ng.PARAMS})]
        elif ng.param_of(self.graph, nid, sock) is not None or node["type"] == ng.SOUND_SOURCE or node["type"] in ng.WORDS:
            options = [(N_("參數輸入（效果自己的參數）"), {"type": ng.PARAMS})]
        else:
            return
        if ng.is_words_graph(self.graph):                      # (a text's: its words, a constant, each of its variables)
            options = [(tr("原始內容"), {"type": ng.INPUT}), (tr("字串"), {"type": ng.STRING})] + \
                      [(tr("變數 {name}").format(name=x["name"]), {"type": ng.PARAMS, "out": x["name"]}) for x in ng.exposed(self.graph)]
        else:
            options = [(tr(name), n) for name, n in options]
        menu = QMenu(self)
        for name, n in options:
            menu.addAction(name, lambda _=False, n=n: self.addFeedingRequested.emit(
                self.eid, dict(n, **({"group": self.level} if self.level else {})), scene_pos.x(), scene_pos.y(), nid, sock))
        self.popup(menu, global_pos)

    def add_menu(self, scene_pos, global_pos, link=None, feed=None, canvas=False):
        """The menu of nodes to add at scene_pos; link (node id, output): a link let go in the empty - the new
        node takes it; feed (node id, input): a link dragged out of that input - the new node's output goes into it.
        canvas: right-clicked on the empty canvas (匯出節點圖… at its end)."""
        if not self.eid:
            return

        def ask(node):
            if self.level:
                node = dict(node, group=self.level)
            if feed:
                self.addFeedingRequested.emit(self.eid, node, scene_pos.x(), scene_pos.y(), feed[0], feed[1])
            elif link:
                self.addLinkedRequested.emit(self.eid, node, scene_pos.x(), scene_pos.y(), link[0], link[1])
            else:
                self.addRequested.emit(self.eid, node, scene_pos.x(), scene_pos.y())
        menu, box = self._add_menu_build(ask, link, feed, canvas)
        menu.search, menu.results = box.search, box.results       # (for the tests)
        menu.setActiveAction(box.box)
        QTimer.singleShot(0, box.search.setFocus)
        self.popup(menu, global_pos)

    def _add_menu_build(self, ask, link=None, feed=None, canvas=False):
        """(the menu of nodes, its SearchBox): every node the editor offers, in the layout of Blender's Add menu. ask(node) is what choosing
        one does. The 節點選擇器 reads the box's entries for its tree."""
        menu = QMenu(self)
        box = SearchBox(menu, lambda node: ask(dict(node)), tr("搜尋節點…"))
        entries, groups = box, box.groups                 # (entries.add(path, name, node): what the search looks through)
        constant = ng.CONSTANTS.get(ng.socket_kind(self.graph, feed[0], feed[1])) if feed else None
        if constant:                                      # (a feeding link: the one constant that fits the input, with the value it holds)
            menu.addAction(tr("常數（保留目前的值）"), lambda: ask({"type": ng.FILTER, "ref": constant}))
            menu.addSeparator()
        known = set(fx.builtin_refs(nodes=True)) | set(node_refs())

        def fill(target, items, path, top=False, zh=""):
            """The items of nodemenu (Blender's Add menu, in its order) into the menu `target`. path: where it is, as
            shown; zh: as written, so the search finds the Chinese too."""
            for it in items:
                if it == nodemenu.SEP:
                    act = target.addSeparator()
                    if top:
                        groups.append(act)
                elif it == nodemenu.SHAPES:
                    sub = target.addMenu(tr("形狀"))
                    for a in assets.ASSETS:               # the built-in shapes, with all their parameters
                        if a.cat == "shape":
                            n = {"type": ng.SOURCE, "kind": "shape", "asset": {"key": a.key}}
                            sub.addAction(tr(a.name), lambda _=False, n=n: ask(n))
                            entries.add(path + " ▸ " + tr("形狀"), tr(a.name), n, also=(zh + " ▸ 形狀", a.name))
                elif it == nodemenu.PARTICLES:
                    sub = target.addMenu(tr("粒子"))
                    for a in assets.ASSETS:               # a 粒子系統 node that starts with the setting (all its parameters are the node's)
                        if a.cat == "particle":
                            n = ng.particle_node(a.key)
                            sub.addAction(tr(a.name), lambda _=False, n=n: ask(n))
                            entries.add(path + " ▸ " + tr("粒子"), tr(a.name), n, also=(zh + " ▸ 粒子", a.name))
                elif isinstance(it, str):
                    ref = nodemenu.ref_of(it)
                    if ref not in known:
                        continue
                    n = {"type": ng.FILTER, "ref": ref}
                    d = fx.get(ref)
                    written = ng.short_name(d.name)
                    name = ng.short_name(fx.words(d, d.name))
                    target.addAction(name, lambda _=False, n=n: ask(n))
                    entries.add(path, name, n, also=(zh, written))
                    if ref == RACK_REF and not feed:            # (a node for each of the project's global parameters, its name filled in)
                        names = self.rack_source()
                        if names:
                            sub = target.addMenu(tr("全局參數（選一個）"))
                            for rname, rkind in names:
                                rn = {**n, "value": rname, "kind": rkind}
                                sub.addAction(rname, lambda _=False, rn=rn: ask(rn))
                                entries.add(path + " ▸ " + name, rname, rn, also=(zh, f"{written} {rname}"))
                    key = ref[len("builtin:"):]
                    if key in nodemenu.PRESETS:                 # (the search also lists each choice of its menu, as Blender's: 數學 ▸ 向下取整)
                        param, english = nodemenu.PRESETS[key]
                        q = next(q for q in fx.get(ref).params if q.name == param)
                        for choice, eng in zip(q.items, english.split("|")):
                            said = fx.words(d, choice)
                            entries.add(path, f"{name} ▸ {said}", {**n, "set": {param: choice}}, f"{choice} {said.lower()} {eng}")
                elif it[0] == "node":
                    if feed and it[2].get("type") in (ng.VIEWER, ng.PARAMS, ng.STRING, ng.FONT, ng.SOUND_SOURCE):
                        continue                              # (these feed nothing a picture input takes)
                    if link and (it[2].get("type") in SOUND_NODES or ng.is_soundpic(it[2])):
                        continue                              # (a picture's link goes into neither)
                    target.addAction(tr(it[1]), lambda _=False, n=it[2]: ask(dict(n)))
                    entries.add(path, tr(it[1]), it[2], also=(zh, it[1]))
                else:
                    sub = target.addMenu(tr(it[1], "node"))             # (node|: 變形 here is Deform, not the Transform of the filters)
                    if top:
                        groups.append(sub.menuAction())
                    fill(sub, it[2], (path + " ▸ " if path else "") + tr(it[1], "node"), zh=(zh + " ▸ " if zh else "") + it[1])
                    if sub.isEmpty():                           # (nothing in it takes the link dropped)
                        sub.menuAction().setVisible(False)
        def export_item():
            if canvas:
                groups.append(menu.addSeparator())
                groups.append(shortcuts.hint(menu.addAction(tr("匯出節點圖…"), self.exportRequested.emit), "file.export_nodes"))

        def group_items():
            groups_of = self._groups_here()
            if groups_of:                                 # (the project's VFX Nodes of the group kind: one more user of one)
                vmenu = menu.addMenu(tr("VFX Node"))
                groups.append(vmenu.menuAction())
                for name, vid in groups_of:
                    node = {"type": ng.GROUP, "vfx": vid}
                    vmenu.addAction(name, lambda _=False, n=node: ask(n))
                    entries.add(tr("VFX Node"), name, node, also=("VFX Node", name))
        if ng.is_path_graph(self.graph):                  # (a 路徑效果: only the nodes that work on outlines)
            fill(menu, nodemenu.PATH_ROOT, "", True)
            group_items()
            export_item()
            return menu, box
        if ng.is_words_graph(self.graph):                 # (a text's: what gives and takes words and numbers)
            fill(menu, nodemenu.TEXT_ROOT, "", True)
            export_item()
            return menu, box
        fill(menu, nodemenu.ROOT, "", True)
        if self.in_transition and not link:             # 轉場: its two clips, as pictures
            sub = menu.addMenu(tr("轉場"))
            groups.append(sub.menuAction())
            for slot, label in (("a", N_("A（前一個片段）")), ("b", N_("B（後一個片段）"))):
                node = {"type": ng.SOURCE, "kind": "track", "slot": slot}
                sub.addAction(tr(label), lambda _=False, n=node: ask(dict(n)))
                entries.add(tr("轉場"), tr(label), node, also=("轉場", label))
        placed = nodemenu.placed()
        effects = menu.addMenu(tr("KiaseCut 效果"))           # what Blender has no place for: the other effects of the 效果 list, as nodes
        groups.append(effects.menuAction())
        cats = {}
        for ref in sorted(known):
            if ref not in placed and ref != ng.PICTURE:
                d = fx.get(ref)
                cats.setdefault(d.category or N_("其他"), []).append((ng.short_name(d.name), ref))
        for cat in sorted(cats):
            sub = effects.addMenu(tr(cat, "filter"))
            for name, ref in cats[cat]:
                node = {"type": ng.FILTER, "ref": ref}
                said = ng.short_name(fx.words(fx.get(ref), fx.get(ref).name))
                sub.addAction(said, lambda _=False, n=node: ask(n))
                entries.add(tr("KiaseCut 效果") + " ▸ " + tr(cat, "filter"), said, node, also=("KiaseCut 效果 ▸ " + cat, name))
        group_items()
        if self.user_filters:
            mine = menu.addMenu(tr("我的效果（Library）"))
            groups.append(mine.menuAction())
            for name, path in self.user_filters:
                node = {"type": ng.FILTER, "ref": path}
                mine.addAction(name, lambda _=False, n=node: ask(n))
                entries.add(tr("我的效果"), name, node, also=("我的效果", name))
        menu.addSeparator()
        fill(menu, nodemenu.AFTER, "", True)
        export_item()
        return menu, box
