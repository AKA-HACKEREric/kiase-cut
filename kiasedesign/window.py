"""KiaseDesign's window: a shell assembled from KiaseCut's UI kit, laid out as Lunacy v15 is.

    ┌ menu │ ⌂ │ document tabs  + ───────────────────────────── ▷  ⋯  100% ▾  ◑ ┐
    │╭──╮╭─────────╮╭─╮          ╭ context tool bar ╮               ╭──────────╮│
    ││☰ ││ 圖層    ││▸│                                              │ 設計 匯出 ││
    ││❖ ││ (open   ││▢│          畫板 1 1280×840                     │          ││
    ││◐ ││  or not)││T│          ┌──────────────┐                    │          ││
    │╰──╯╰─────────╯╰─╯          │   artboard   │                    ╰──────────╯│
    └──────────────────────────── canvas: the whole window ─────────────────────────┘
    node editor: a window of its own (dockable back into the window)

The canvas (KiaseCut's Preview) fills the window; the icon rail, the side panel, the tool bar, the context tool bar and the
right panel are cards over it (cards.py). The window's panels are still KiaseCut's docks (ui/docks.py: the stage is one
panel, the node editor another, floating), so the node editor floats and docks back as KiaseCut's panels do; the cards over
the canvas are not docks - the dock system cannot put a panel over another (WALLS.md #1).

Each document tab has its own session (document, undo history, selection) and its own canvas; the panels show the tab in front.
A tab is a .kdesign file (kdesign.py) or a document not saved yet; the home tab (home.py: ⌂, the recent files) is what the
program starts on and what is left when the last tab closes.
"""
import collections
import os
import pickle
import sys
import uuid

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QCursor, QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QApplication, QFileDialog, QLabel, QLineEdit, QMainWindow, QMessageBox,
                               QPlainTextEdit, QStackedWidget, QTextEdit, QWidget)

from kiasecut import assets, edit, fonts, fx, gpu, library, project, recovery, shortcuts, theme
from kiasecut.i18n import N_, tr
from kiasecut.ui import look, pentool
from kiasecut.ui.docks import Panels, Spec
from kiasecut.ui.dockmodel import Group, Split
from kiasecut.ui.layers import THUMB_H
from kiasecut.ui.node_editor import NodeEditor

from . import autosave, clipboard, document, freefile, kdesign, options, pastein, prefs, sysclip
from kiasecut.ui.canvas import Navigation, Tools

from .canvas import PIXEL_GRID, Canvas
from .cards import GAP
from .context import ContextBar
from .home import Home
from .props import DesignPanel
from .rail import IconRail, SidePanel
from .session import DesignSession
from .toolcard import GROUPS, SHAPE_KEYS, TOOLS, ToolCard
from .topbar import TopBar

THUMBS_KEPT = 5000         # layer thumbnails kept (a few KB each)
BOARD_THUMB_MS = 300       # an artboard's row picture is drawn again once the document has not changed for this long

# -- the window's docks: the stage (canvas + cards) and the node editor -----------------------------------------------
DESIGN = Spec(("canvas", "nodes"), {"canvas": N_("畫布"), "nodes": N_("節點")}, {"nodes": N_("選取有節點效果的物件")},
              arrange=lambda ident: (Group(["canvas"]), ()))
RAIL_W, SIDE_W, RIGHT_W = 64, 260, 300

LIGHT = {"window": "#e9e9ec", "panel": "#ffffff", "panel_alt": "#f3f3f5", "bar": "#f0f0f2", "chrome": "#f7f7f8",
         "raised": "#ffffff", "line": "#d0d0d4", "border": "#d9d9de", "frame": "#b9b9c0", "groove": "#c8c8ce",
         "handle": "#8a8a92", "text": "#1d1d22", "text_muted": "#5f5f68", "text_faint": "#8b8b93", "ne_canvas": "#f2f2f4",
         "ne_body": "#ffffff", "ne_head": "#e6e6ea", "ne_field": "#f6f6f8", "ne_link": "#55555c", "pv_surround": "#e4e4e8",
         "pv_edge": "#b0b0b8", "tl_ruler": "#f0f0f2", "tl_header": "#ececef", "tl_header_sel": "#d6d6de"}


AB = "@ab:"                # in the layer list: the row of an artboard is AB + its compound id (its layers under it)
ABT = "@abt:"              # ... on a track of its own, ABT + its compound id
FRAME_US = 10 ** 9


EXPORT_PX = 200_000_000          # a PNG / JPG / WEBP export bigger than this (pixels) is not made (told: 太大)


def _file_name(name):
    """name fit for a file's name on every system: no folder in it, nothing Windows refuses."""
    out = "".join("_" if ch in '\\/:*?"<>|' or ord(ch) < 32 else ch for ch in str(name)).strip().rstrip(".")
    return out or "untitled"


def _alone(tracks, c):
    """tracks with clip c alone shown - in the groups it is in, as it is placed - and every other clip only 只當遮罩: not drawn, but
    there for c's mask when it is one of them (copies of what changes); None when c is not there."""
    for tr_ in tracks:
        for k in tr_.get("clips") or []:
            if k is c or k.get("id") == c.get("id"):
                got = [k]
            elif project.is_group(k) and (inner := _alone(k.get("tracks") or [], c)) is not None:
                got = [dict(k, tracks=inner)]
            else:
                continue
            return [dict(t, clips=[*got, *(dict(x, matte_only=True) for x in t["clips"] if x is not k)] if t is tr_ else
                         [dict(x, matte_only=True) for x in t.get("clips") or []]) for t in tracks]
    return None


UNSAVED = " ●"             # after a tab's name: the document has changes its file does not


class Document:
    """One tab: a session and its canvas; the file it is (path; None: not saved yet, called `untitled`) and what that file
    held that this program does not know (kept: kdesign.Kept, written back by a save)."""

    def __init__(self, root, kid, untitled="", path=None, kept=None, free=None):
        self.session = DesignSession(root, kid)
        if self.session.history is not None:
            from kiasecut.ui import habits
            self.session.history.set_limit(habits.state["undo_limit"])     # (偏好設定 > 使用習慣: 復原步數上限)
        self.canvas = Canvas(self.session)
        self.untitled, self.path, self.kept = untitled, path, kept
        self.free = free                # (a Lunacy file it was opened from: freefile.Source - what is written back of it)
        self.save_kind = None           # (a .free: "free" / "kdesign" once asked, at its first save)
        self.losses_seen = None         # (what saving it as a .free loses, as the user last agreed to)
        self.uid = uuid.uuid4().hex     # (tells this document from another: what was copied here, pasted here)
        self.dup = None                 # (再製 last made: DesignWindow._dup_offset)
        self.autosaved = None           # (the history when it was last autosaved, and that file: DesignWindow.autosave_now)
        self.mark_saved()

    @property
    def title(self):
        return kdesign.name_of(self.path) if self.path else self.untitled

    def mark_unsaved(self):
        """The document is not what its file holds (brought back from an autosave)."""
        self._saved = (-1, None, None)
        self._dirty = None

    def mark_saved(self):
        """The document as it is now is what its file holds (or, never saved, what it began as)."""
        h = self.session.history
        self._saved = (len(h.undo_stack), h.undo_stack[-1] if h.undo_stack else None, h.snap())
        self._dirty = None

    def dirty(self, exact=False, guess=False):
        """Whether the document differs from what was last saved (an edit undone again does not count). The answer is
        kept until the history or the document changes (each tab and title update wrote the whole document out: 20 ms
        of 2000 layers); exact: worked out again all the same (before closing it); guess: not worked out when it is not
        known (True: the history is off what was saved - dirty_known() says whether it was a guess)."""
        h = self.session.history
        n, top, snap = self._saved
        last = h.undo_stack[-1] if h.undo_stack else None
        if len(h.undo_stack) == n and last is top:
            return False
        key = (len(h.undo_stack), len(h.redo_stack), self.canvas.stamp)
        got = self._dirty
        if not exact and got is not None and got[0] == key and got[1] is last:
            return got[2]
        if guess:
            return True
        out = h.snap() != snap
        self._dirty = (key, last, out)
        return out

    def dirty_known(self):
        """Whether dirty(guess=True) gives what dirty() would (not a guess)."""
        h = self.session.history
        n, top, _snap = self._saved
        last = h.undo_stack[-1] if h.undo_stack else None
        got = self._dirty
        return (len(h.undo_stack) == n and last is top) or (
            got is not None and got[0] == (len(h.undo_stack), len(h.redo_stack), self.canvas.stamp) and got[1] is last)


class Stage(QWidget):
    """The canvases (one per document, in a stack filling it) and the cards over them, placed by hand (relayout)."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.canvases = QStackedWidget(self)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.canvases.setGeometry(self.rect())
        self.win.home.setGeometry(self.rect())
        self.win.relayout()


class DesignWindow(QMainWindow):
    def __init__(self, root=None, kid=None):
        """root, kid: a document to start with (document.demo(): the tests, the screenshots); none: the home tab."""
        super().__init__()
        self.setWindowTitle("KiaseDesign")
        self.docs = []
        self.at_home = True                                # the home tab is in front (always, with no document open)
        self.doc_actions = []                              # the actions that need a document in front (off on the home tab)
        self._untitled = 0
        self._going = False                                # shutdown() was called: closing asks nothing more
        self.autosave_dir = None                           # (start_autosave: where the unsaved tabs are written)
        self.style_clipboard = None                        # the style last copied here (the system clipboard may hold other things since)
        self._thumbs = collections.OrderedDict()           # the layers' small pictures (layer_thumb), the least recently used going first
        self._boards_due = set()                           # artboard rows whose picture is to be drawn again (_board_thumb)
        self._boards_whole = False                         # (_boards_again: they are drawn whole now)
        self._board_timer = QTimer(self, singleShot=True, interval=BOARD_THUMB_MS)
        self._board_timer.timeout.connect(self._boards_again)
        self._dirty_timer = QTimer(self, singleShot=True, interval=BOARD_THUMB_MS)     # (update_tab: a guess worked out)
        self._dirty_timer.timeout.connect(self._dirty_again)
        self.current = -1
        # the tool in use and the way round the canvas: the library's canvas interaction layer (WALLS.md #8)
        self.canvas_tools = Tools(lambda: self.preview, SHAPE_KEYS, [[t[0] for t in tools] for _g, tools in GROUPS],
                                  works=lambda tool: TOOLS[tool][4], parent=self)
        self.rail_page = None                              # the side panel shown (None: closed; 圖層 to begin with)
        self.previewing = False                            # 預覽 (▷): only the picture, nothing to edit
        self.side_w = SIDE_W
        self.platform = "網頁"
        self.workspace = (theme.hex("pv_surround"), 100.0)
        if options.get("workspace_color"):                 # (偏好設定 > 新文件: 工作區顏色)
            self.workspace, self._workspace_set = (options.get("workspace_color"), 100.0), True
        self.nav = Navigation(self.canvas_tools, self)
        self.nav.textAt.connect(lambda x, y: self.add_text((x, y)))

        # -- the stage and its cards -------------------------------------------------------------------
        self.stage = Stage(self)
        st = self.stage
        self.rail = IconRail(st)
        self.rail.toggled.connect(self.toggle_rail)
        self.side = SidePanel(st)
        self.side.hide()
        self.side.widthDragged.connect(self._side_dragged)
        self.side.heightDragged.connect(self._side_height_dragged)
        self.side_h = None                                 # (None: as tall as what it shows, up to the window)
        self.layers_page = self.side.layers
        self.layers = lp = self.layers_page.panel
        self.tools = ToolCard(st)
        self.tools.toolChosen.connect(self.set_tool)
        self.canvas_tools.changed.connect(self.tools.sync)      # (the card shows the tool in use)
        self.context = ContextBar(self, st)
        self.context.hide()
        self.design = DesignPanel(self, st)
        self.design.heightChanged.connect(self.relayout)
        from . import fontlist
        fontlist.get().changed.connect(lambda: self.doc is not None and self.design.refresh())     # (the 文字 card's fonts)
        fontlist.get().start()
        self._wire_effects(self.design.effects)
        self.toast_label = QLabel(st)
        self.toast_label.setStyleSheet(theme.sheet("background: @raised; border: 1px solid @border; border-radius: 0; padding: 4px 10px;"))
        self.toast_label.hide()
        self.toast_timer = QTimer(self, singleShot=True, interval=4000)
        self.toast_timer.timeout.connect(self.toast_label.hide)
        self.home = Home(st)
        self.home.newRequested.connect(self.new_document)
        self.home.openRequested.connect(lambda: self.open_file())
        self.home.fileChosen.connect(self.open_file)

        # -- layers (KiaseCut's LayerPanel inside the 圖層 page) ---------------------------------------
        lp.thumb = self.layer_thumb
        lp.selectionPicked.connect(self.layers_picked)
        lp.orderChanged.connect(self.restack)
        lp.movedInto.connect(self.layers_moved_into)
        lp.movedOut.connect(self.layers_moved_out)
        lp.list.nested = True                                    # (Lunacy's drop: a line where the rows go, left = an outer level)
        lp.list.top_only = lambda cid: cid.startswith(AB)        # (an artboard's row stays among the artboards)
        lp.list.setDropIndicatorShown(False)                     # (Qt's line knows nothing of groups: the list draws its own)
        lp.dropped.connect(self.layers_dropped)
        lp.flagToggled.connect(lambda tid, flag, on: self.set_flags([tid], flag, on))
        lp.flagsToggled.connect(self.set_flags)
        lp.actionRequested.connect(self.layer_action)
        lp.renameRequested.connect(self.rename_row)
        lp.paramBind.connect(self.param_bind)
        lp.paramUnbind.connect(lambda binds: self._comp_edit("解除參數", edit.unbind_param, binds))
        lp.paramAction.connect(self.param_action)
        lp.paramAdd.connect(self.param_add)
        cp = self.side.pages["components"]
        cp.placeRequested.connect(lambda kid: self.place_component(kid))
        cp.editRequested.connect(lambda kid: self.session.edit_component(kid))
        cp.renameRequested.connect(self.rename_component)
        cp.deleteRequested.connect(self.delete_component)
        cp.variantRequested.connect(self.add_variant)
        cp.combineRequested.connect(self.combine_variants)
        cp.renameSetRequested.connect(self.rename_set)
        cp.in_set = lambda kid: self.doc is not None and document.set_of(self.session.root, kid) is not None
        self.layers_page.pageChosen.connect(lambda pid: self.session.set_page(pid))
        self.layers_page.pageAdded.connect(lambda: self.session.add_page())
        self.layers_page.pageDuplicated.connect(lambda: self.session.duplicate_page())

        # -- node editor (KiaseCut's; its own window, dockable back) ------------------------------------
        self.nodes = nd = NodeEditor()
        nd.moveRequested.connect(lambda eid, pos: self.node_edit("移動節點", edit.move_graph_nodes, eid, pos))
        nd.connectRequested.connect(lambda eid, a, b, sock, out: self.node_edit("連接節點", edit.connect_graph, eid, a, b, sock, out))
        nd.disconnectRequested.connect(lambda eid, b, sock: self.node_edit("中斷連接", edit.disconnect_graph, eid, b, sock))
        nd.removeRequested.connect(lambda eid, ids: self.node_edit("刪除節點", lambda lvl, cid, e: [
            edit.remove_graph_node(lvl, cid, e, n) for n in ids if n in edit.graph_of(lvl, cid, e)["nodes"]], eid))
        nd.addRequested.connect(lambda eid, node, x, y: self.node_edit("新增節點", edit.add_graph_node, eid, node, x, y))
        nd.paramEdited.connect(lambda eid, key, v: self.node_edit("調整效果", lambda lvl, cid, e: edit.set_param(
            lvl, cid, "fx:" + e, key, v, self.session.frame_us), eid))

        # -- the top bar, the documents, the docks ------------------------------------------------------
        self.topbar = None
        prefs.load()                                       # (the user's 使用習慣 / 快速鍵 / 按鍵行為, before any key is bound)
        if root is not None:
            self._add_doc(Document(root, kid, tr("範例設計")))
        self.topbar = TopBar(self)
        self.setMenuWidget(self.topbar)
        for d in self.docs:
            self.topbar.add_tab(d.title)
        self.topbar.tabChosen.connect(self.switch)
        self.topbar.tabs.tabBarClicked.connect(self.switch)       # (the tab in front clicked while the home tab shows)
        self.topbar.tabs.tabMoved.connect(self._tab_moved)
        self.topbar.tabClosed.connect(self.close_document)
        self.topbar.newRequested.connect(self.new_document)
        self.topbar.homeRequested.connect(self.show_home)
        self.resize(1600, 960)
        self.panels = Panels(self, {"canvas": self.stage, "nodes": nd}, DESIGN)
        self.panels.arrange("design")
        self.panels.set_usable("nodes", False)
        self.panels.close("nodes")                              # (no window till a layer with a node effect is picked: _nodes_follow;
        self._nodes_for = None                                  #  a hidden window of its own still took the mouse on Windows)
        self.panels.changed.connect(self._canvas_title)
        self._canvas_title()
        self._place_floats()

        # -- keys: KiaseDesign's commands in KiaseCut's registry (prefs.py: Lunacy's keys, the user's 快速鍵 set on top) ------
        for key in ("layers", "components", "styles"):
            self.command("design.panel." + key, lambda k=key: self.toggle_rail(k))
        for tool, (_g, _n, k, _i, works) in TOOLS.items():
            if k and works:
                self.command("design.tool." + tool, lambda t=tool: self.key_tool(t))
        self.command("design.next_tab", lambda: self.cycle_tab(1), doc=False)
        self.command("design.prev_tab", lambda: self.cycle_tab(-1), doc=False)
        QApplication.instance().installEventFilter(self)          # (Space held: the hand)
        for b in self.findChildren(QAbstractButton):               # (no button keeps the keyboard: Space is the hand's, the pen's)
            b.setFocusPolicy(Qt.NoFocus)
        self.toggle_rail("layers")                                 # (the layer list open to begin with)
        self.switch(0) if self.docs else self.show_home()

    def command(self, cid, slot, doc=True):
        """A window action for command cid (its keys: shortcuts.keys(cid), kept in step with the user's set).
        doc: it works on the document in front (off while the home tab shows)."""
        a = QAction(self)
        a.setShortcutContext(Qt.WindowShortcut)
        a.triggered.connect(lambda _checked=False, f=slot: f())
        shortcuts.bind(cid, a)
        self.addAction(a)
        if doc:
            self.doc_actions.append(a)
        return a

    def open_settings(self):
        """偏好設定: KiaseCut's 使用習慣, 快速鍵 and 按鍵行為 pages (prefs.py)."""
        prefs.run_dialog(self)

    # -- documents -----------------------------------------------------------------------------------
    def _add_doc(self, doc):
        self.docs.append(doc)
        s = doc.session
        s.changed.connect(lambda d=doc: d is self.doc and (self.canvas_first(), self.refresh()))
        s.changed.connect(lambda d=doc: self.update_tab(d))
        s.selectionChanged.connect(lambda d=doc: setattr(d.canvas, "picked_slice", None))      # (a layer / artboard picked: no slice)
        s.selectionChanged.connect(lambda d=doc: d is self.doc and (self.canvas_first(), self.refresh()))
        pv = doc.canvas.preview
        self.stage.canvases.addWidget(pv)
        self.nav.watch(pv)
        pv.shapeDrawn.connect(lambda key, rect: self.add_shape(key, rect))
        self.canvas_tools.watch(pv)                      # (a shape / a path done, V over the canvas: back to 選取)
        pv.surround = self._surround()
        pv.pixel_grid = self.pixel_grid_from() if self.pixel_grid_on() else 0.0
        pv.whole_px = True                               # (a drag ends on whole px; Ctrl: free, with the fractions shown)
        options.apply(pv)                                # (偏好設定: 微調與吸附, 格線與參考線 - whole_px is 吸附到像素)
        doc.canvas.show_grids = self.layout_grids_on()
        s.new_fill = options.get("new_fill")             # (偏好設定 > 新文件: a new artboard's fill)
        if options.get("remember_view"):                 # (尺規 / 格線 as they were last left)
            pv.show_rulers, pv.show_grid = options.get("show_rulers"), options.get("show_grid")
        pv.grab_keys = self._grab_free                   # (G / S grab as in KiaseCut; R is 矩形 here: never a key a KiaseDesign command has)
        pv.penFinished.connect(self.on_pen_finished)
        pv.pencilFinished.connect(lambda parts: self.on_pen_finished(parts, "鉛筆"))
        pv.penFinishedIn.connect(lambda parts, gid: self.on_pen_finished_in(parts, gid))
        pv.pencilFinishedIn.connect(lambda parts, gid: self.on_pen_finished_in(parts, gid, "鉛筆"))
        doc.canvas.componentDropped.connect(lambda kid, x, y, d=doc: d is self.doc and self.place_component(kid, (x, y)))
        pv.regionChanged.connect(lambda _r, d=doc: d is self.doc and self.place_label())          # (the view moved or zoomed)
        doc.canvas.tools = self.canvas_tools
        doc.canvas.toolClicked.connect(lambda tool, pos, d=doc: d is self.doc and self.on_tool_click(tool, pos))
        doc.canvas.sliceDrawn.connect(lambda x, y, w, h, d=doc: d is self.doc and self.add_slice((x, y, w, h)))
        doc.canvas.slicePicked.connect(lambda kid, sid, d=doc: d is self.doc and self.pick_slice(kid, sid))
        doc.canvas.show_slices = self.slices_on()
        doc.canvas.pageShown.connect(lambda d=doc: d is self.doc and self.fit_all())
        from .gradienthandles import GradientHandles
        doc.canvas.gradient = GradientHandles(doc.canvas, lambda d=doc: self.design.gradient_target() if d is self.doc else None)

    @property
    def doc(self):
        return self.docs[self.current] if 0 <= self.current < len(self.docs) else None

    @property
    def session(self):
        return self.doc.session

    @property
    def canvas(self):
        return self.doc.canvas

    @property
    def preview(self):
        return self.doc.canvas.preview

    def new_document(self):
        """+ / 新增: a new, empty document in a tab of its own, in front."""
        self._untitled += 1
        root, kid = document.new_empty()                   # (no artboard: the user makes them - the artboard tool, 新增畫板)
        return self._show_new(Document(root, kid, tr("未命名 {n}").format(n=self._untitled)))

    @staticmethod
    def _first_level(root):
        """The level a document opens at: its first artboard, else its first page's pasteboard (made when it has none; a
        document with no page gets an empty one)."""
        edit.ROOTS.append(root)
        try:
            kid = document.first_level(root, make=True)
            if kid is None:
                kid = document.add_page(root, empty=True)["pasteboard"]
        finally:
            edit.ROOTS.pop()
        return kid

    def _show_new(self, doc):
        self._add_doc(doc)
        i = self.topbar.add_tab(doc.title)
        self.topbar.tabs.setCurrentIndex(i)
        self.switch(i)                                       # (the first tab is in front already: no currentChanged)
        self.update_tab(doc)
        return doc

    def open_file(self, path=None):
        """開啟: the .kdesign (or Lunacy .free) file path (None: asked for) in a tab of its own, in front; the tab it is open
        in already.
        The Document, or None (nothing chosen, or it cannot be opened: the user is told why)."""
        path = path or self.pick_open()
        if not path:
            return None
        path = os.path.abspath(path).replace("\\", "/")
        for i, d in enumerate(self.docs):
            if d.path and os.path.normcase(d.path) == os.path.normcase(path):
                self.switch(i)
                return d
        name = os.path.basename(path)
        if freefile.is_free(path):
            return self._open_free(path)
        try:
            root, kept = kdesign.read(path)
        except kdesign.TooNew as exc:
            self.warn(str(exc))
            return None
        except kdesign.Damaged as exc:
            self.warn(tr("無法開啟「{name}」：檔案已損壞，或不是 KiaseDesign 檔案。").format(name=name), str(exc))
            return None
        except OSError as exc:
            self.warn(tr("無法開啟「{name}」：{why}").format(name=name, why=exc.strerror or exc))
            return None
        except Exception as exc:                             # (a file no rule above foresaw: told, never a crash)
            self.failed(tr("無法開啟「{name}」").format(name=name), exc)
            return None
        kid = self._first_level(root)
        if recovery.lies_in(self.autosave_dir or autosave.folder(), path):      # (None: a file named on the command line)
            doc = Document(root, kid, untitled=kdesign.name_of(path), kept=kept)       # an autosave is unsaved work: saved where it
            doc.mark_unsaved()                               # lies, it would be removed later as an old autosave (autosave.prune)
            return self._show_new(doc)
        prefs.add_recent(path)
        return self._show_new(Document(root, kid, path=path, kept=kept))

    def _open_free(self, path):
        """A Lunacy file (.free) opened in a tab of its own (what KiaseDesign cannot draw of it is told, and kept)."""
        name = os.path.basename(path)
        try:
            root, src = freefile.read(path)
        except freefile.Damaged as exc:
            self.warn(tr("無法開啟「{name}」：檔案已損壞，或不是 Lunacy 檔案。").format(name=name), str(exc))
            return None
        except Exception as exc:
            self.failed(tr("無法開啟「{name}」").format(name=name), exc)
            return None
        kid = self._first_level(root)
        prefs.add_recent(path)
        doc = self._show_new(Document(root, kid, path=path, free=src))
        if src.warnings:
            self.warn(tr("「{name}」有些內容 KiaseDesign 畫不出來。").format(name=name), "\n".join(src.warnings))
        return doc

    def save(self, doc=None):
        """儲存: the document (the one in front) into its file; one never saved is asked a name (另存新檔). A Lunacy file is
        asked, its first time, whether it is saved back as one or as a .kdesign. Whether it was."""
        doc = doc or self.doc
        if doc is None:
            return False
        if not doc.path:
            return self.save_as(doc)
        if freefile.is_free(doc.path):
            kind = doc.save_kind or self.ask_save_kind(doc)
            if kind == "kdesign":
                return self.save_as(doc, kind="kdesign")
            if kind != "free":
                return False
            return self._write_free(doc, doc.path)
        return self._write(doc, doc.path)

    def save_as(self, doc=None, path=None, kind=None):
        """另存新檔: into path (None: asked for - a .kdesign, or a Lunacy .free; kind: only that one offered), which the tab is
        from then on."""
        doc = doc or self.doc
        if doc is None:
            return False
        path = path or (self.pick_save(doc, kind) if kind else self.pick_save(doc))
        if not path:
            return False
        path = os.path.abspath(path).replace("\\", "/")
        if not freefile.is_free(path) and not path.lower().endswith(kdesign.EXT):
            path += kdesign.EXT
        other = next((d for d in self.docs if d is not doc and d.path
                      and os.path.normcase(os.path.realpath(d.path)) == os.path.normcase(os.path.realpath(path))), None)
        if other is not None:
            self.warn(tr("「{name}」已經在另一個分頁開著，不能存成它。").format(name=os.path.basename(path)))
            return False
        if freefile.is_free(path):
            return self._write_free(doc, path)
        if doc.path and freefile.is_free(doc.path):
            doc.save_kind = "kdesign"
        return self._write(doc, path)

    def _write_free(self, doc, path):
        """Save doc as the Lunacy file path: what it loses (freefile) told first - unless the user agreed to just that
        before - with 存成 .kdesign instead offered."""
        root = doc.session.root
        w = freefile.prepare(root, doc.free)
        if w.losses and w.losses != doc.losses_seen:
            ans = self.ask_losses(doc, w.losses)
            if ans == "kdesign":
                return self.save_as(doc, kind="kdesign")
            if ans != "free":
                return False
        try:
            freefile.save(path, root, w)
        except OSError as exc:
            self.warn(tr("無法儲存「{name}」：{why}").format(name=os.path.basename(path), why=exc.strerror or exc))
            return False
        except Exception as exc:
            self.failed(tr("無法儲存「{name}」").format(name=os.path.basename(path)), exc)
            return False
        doc.losses_seen = w.losses
        doc.save_kind = "free"
        doc.path = path
        if doc is self.doc:
            project.shown_name = doc.title
        doc.mark_saved()
        prefs.add_recent(path)
        self.update_tab(doc)
        doc.autosaved = None                                 # (what was autosaved is older than its file from here on)
        try:
            self._note_autosaved()
        except OSError as exc:                               # (the file is saved all the same)
            self.toast(tr("自動存檔失敗：{why}").format(why=exc))
        return True

    def _write(self, doc, path):
        missing = []
        try:
            kdesign.write(path, doc.session.root, doc.kept, missing=missing)
        except OSError as exc:
            self.warn(tr("無法儲存「{name}」：{why}").format(name=os.path.basename(path), why=exc.strerror or exc))
            return False
        except Exception as exc:
            self.failed(tr("無法儲存「{name}」").format(name=os.path.basename(path)), exc)
            return False
        if missing:
            self.warn(tr("「{name}」已儲存，但有 {n} 張圖片找不到，沒有存進檔案。").format(name=os.path.basename(path), n=len(missing)),
                      "\n".join(missing))
        doc.path = path
        if doc is self.doc:
            project.shown_name = doc.title
        doc.mark_saved()
        prefs.add_recent(path)
        self.update_tab(doc)
        doc.autosaved = None                                 # (what was autosaved is older than its file from here on)
        try:
            self._note_autosaved()
        except OSError as exc:                               # (the file is saved all the same)
            self.toast(tr("自動存檔失敗：{why}").format(why=exc))
        return True

    # (the questions a test answers by replacing them)
    def pick_open(self):
        return QFileDialog.getOpenFileName(self, tr("開啟"), prefs.last_dir(),
                                           tr("設計檔 (*.kdesign *.free);;KiaseDesign 檔案 (*.kdesign);;Lunacy 檔案 (*.free)"))[0]

    def pick_save(self, doc, kind=None):
        """A path to save doc in (kind "kdesign": only a .kdesign offered), with its extension; "" when none was chosen."""
        kd, fr = tr("KiaseDesign 檔案 (*.kdesign)"), tr("Lunacy 檔案 (*.free)")
        ext = freefile.EXT if kind != "kdesign" and doc.path and freefile.is_free(doc.path) and doc.save_kind != "kdesign" \
            else kdesign.EXT
        start = os.path.join(os.path.dirname(doc.path) if doc.path else prefs.last_dir(), doc.title + ext)
        filters = kd if kind == "kdesign" else ";;".join((fr, kd) if ext == freefile.EXT else (kd, fr))
        path, chosen = QFileDialog.getSaveFileName(self, tr("另存新檔"), start, filters)
        if path and chosen == fr and not freefile.is_free(path):
            path += freefile.EXT
        return path

    def ask_save_kind(self, doc):
        """A Lunacy file's first save: "free" (saved back as one), "kdesign" or "cancel"."""
        box = QMessageBox(QMessageBox.Question, "KiaseDesign", tr("「{name}」是 Lunacy 檔案，要存成哪一種？").format(name=doc.title),
                          parent=self)
        box.setObjectName("ask_save_kind")
        buttons = {box.addButton(tr("存回 .free"), QMessageBox.AcceptRole): "free",
                   box.addButton(tr("存成 .kdesign"), QMessageBox.AcceptRole): "kdesign",
                   box.addButton(tr("取消"), QMessageBox.RejectRole): "cancel"}
        box.setDefaultButton(next(iter(buttons)))
        box.setStyleSheet("QPushButton { border-radius: 0; }")
        box.exec()
        return buttons.get(box.clickedButton(), "cancel")

    def ask_losses(self, doc, losses):
        """Before a save as a .free that loses something (losses: {what: [layer names]}): "free", "kdesign" or "cancel"."""
        lines = []
        for why, names in losses.items():
            shown = "、".join(names[:6]) + ("…" if len(names) > 6 else "")
            lines.append(f"・{why}：{shown}")
        box = QMessageBox(QMessageBox.Warning, "KiaseDesign", tr("存成 .free 會失去這些：") + "\n\n" + "\n".join(lines),
                          parent=self)
        box.setObjectName("ask_losses")
        buttons = {box.addButton(tr("存回 .free"), QMessageBox.AcceptRole): "free",
                   box.addButton(tr("存成 .kdesign"), QMessageBox.AcceptRole): "kdesign",
                   box.addButton(tr("取消"), QMessageBox.RejectRole): "cancel"}
        box.setDefaultButton(list(buttons)[1])
        box.setStyleSheet("QPushButton { border-radius: 0; }")
        box.exec()
        return buttons.get(box.clickedButton(), "cancel")

    def ask_unsaved(self, doc):
        """Before a document with unsaved changes closes: "save", "discard" or "cancel"."""
        box = QMessageBox(QMessageBox.Question, "KiaseDesign", tr("「{name}」有尚未儲存的變更。").format(name=doc.title), parent=self)
        box.setObjectName("ask_unsaved")
        buttons = {box.addButton(tr("儲存"), QMessageBox.AcceptRole): "save",
                   box.addButton(tr("不儲存"), QMessageBox.DestructiveRole): "discard",
                   box.addButton(tr("取消"), QMessageBox.RejectRole): "cancel"}
        box.setDefaultButton(next(iter(buttons)))
        box.setStyleSheet("QPushButton { border-radius: 0; }")
        box.exec()
        return buttons.get(box.clickedButton(), "cancel")

    def failed(self, text, exc):
        """Something that should not have failed did: told (its kind and message, the stack as the details), and kept as a
        crash report (crashreport.py: when one is being kept)."""
        import traceback
        from kiasecut import crashreport
        crashreport.write_exception(text, type(exc), exc, exc.__traceback__)
        self.warn(f"{text}：{type(exc).__name__}: {exc}", "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))

    def warn(self, text, detail=""):
        box = QMessageBox(QMessageBox.Warning, "KiaseDesign", text, QMessageBox.Ok, self)
        box.setStyleSheet("QPushButton { border-radius: 0; }")
        if detail:
            box.setDetailedText(detail)
        box.exec()

    def may_close(self, doc):
        """A document about to close: unsaved changes are asked about (儲存 / 不儲存 / 取消). False: it stays open."""
        if not doc.dirty(exact=True):
            return True
        if doc in self.docs and not self.at_home:
            self.switch(self.docs.index(doc))                # (the one the question is about, in front)
        answer = self.ask_unsaved(doc)
        return answer == "discard" or (answer == "save" and self.save(doc))

    def close_document(self, i, ask=True):
        """Tab i closed (ask: its unsaved changes asked about first). With no tab left the home tab shows. Whether it closed."""
        if not 0 <= i < len(self.docs):
            return False
        doc = self.docs[i]
        if ask and not self.may_close(doc):
            return False
        i = self.docs.index(doc)
        home = self.at_home
        self.docs.pop(i)
        self.current = -1
        self.topbar.tabs.removeTab(i)                        # (currentChanged: switch() to the tab now in front)
        self.stage.canvases.removeWidget(doc.canvas.preview)
        pv = doc.canvas.preview
        doc.canvas.stop()                                    # (a picture it still meant to draw: its canvas is going)
        pv.paint_under = pv.paint_over = None
        pv.deleteLater()
        if home or not self.docs:
            self.current = self.topbar.tabs.currentIndex()
            self.show_home()
        else:
            self.switch(self.topbar.tabs.currentIndex())
        return True

    def _tab_moved(self, a, b):
        """A tab dragged along the bar: the documents keep the tabs' order."""
        front = self.doc
        self.docs.insert(b, self.docs.pop(a))
        if front is not None:
            self.current = self.docs.index(front)

    def update_tab(self, doc):
        """The tab's text: the file's name (or 未命名 n) and the unsaved mark; the window's title for the one in front."""
        if self.topbar is None or doc not in self.docs:
            return
        i = self.docs.index(doc)
        text = doc.title + (UNSAVED if doc.dirty(guess=True) else "")
        if not doc.dirty_known():
            self._dirty_timer.start()                    # (worked out once the document rests: an edit of 5000 layers wrote them all out, 60 ms)
        if self.topbar.tabs.tabText(i) != text:
            self.topbar.tabs.setTabText(i, text)
        self.topbar.tabs.setTabToolTip(i, doc.path or "")
        self._window_title()

    def _dirty_again(self):
        """The tabs whose unsaved mark was a guess (update_tab): worked out now."""
        for doc in list(self.docs):
            if not doc.dirty_known():
                doc.dirty()
                self.update_tab(doc)

    def _window_title(self):
        doc = None if self.at_home else self.doc
        self.setWindowTitle("KiaseDesign" if doc is None else f"{doc.title}{UNSAVED if doc.dirty(guess=True) else ''} - KiaseDesign")

    def show_home(self):
        """⌂: the home tab in front (the recent files); the documents stay open behind it."""
        if self.doc is not None and not self.at_home:
            self.set_tool("select")
        self.at_home = True
        self.home.refresh()
        self.home.setGeometry(self.stage.rect())
        self.home.show()
        self.home.raise_()
        self._sync_home()

    def _sync_home(self):
        """What follows the home tab being in front or not: the actions that need a document, the top bar."""
        if self.at_home and self.previewing:
            self.set_previewing(False)
        view = set(a for a in (self.topbar.zoom_actions if self.topbar is not None else []) if a is not None)
        for a in self.doc_actions:
            a.setEnabled(not self.at_home and (not self.previewing or a in view))
        if self.topbar is not None:
            self.topbar.sync_home(self.at_home)
        self._window_title()

    def switch(self, i):
        """Tab i in front: its canvas, and the panels show its session (each keeps its own selection and history)."""
        if not 0 <= i < len(self.docs):
            return
        if self.doc is not None and i != self.current and not self.at_home:
            self.set_tool("select")
        self.current = i
        self.at_home = False
        self.home.hide()
        project.shown_name = self.doc.title               # (名稱 nodes: the file in front)
        if self.topbar is not None and self.topbar.tabs.currentIndex() != i:
            self.topbar.tabs.setCurrentIndex(i)
        self.stage.canvases.setCurrentWidget(self.preview)
        if self.topbar is not None:                         # (尺規 / 格線: this tab's)
            for act, on in ((self.topbar.rulers, self.preview.show_rulers), (self.topbar.grid, self.preview.show_grid)):
                act.blockSignals(True)
                act.setChecked(bool(on))
                act.blockSignals(False)
        self.layers.opened = set()
        self.doc.boards_seen = set()
        self._sync_home()
        self.refresh()
        QTimer.singleShot(0, self.fit_all) if not getattr(self.doc, "fitted", False) else None
        self.doc.fitted = True

    def cycle_tab(self, step):
        if self.docs:
            self.switch((self.current + step) % len(self.docs) if not self.at_home else max(0, self.current))

    # -- the docks -----------------------------------------------------------------------------------
    def _canvas_title(self):
        """The stage's group shows no title bar (Lunacy's canvas has none); docks.GroupWidget always has one (WALLS.md #1)."""
        for g, gw in self.panels.groupw.items():
            if g.panels == ["canvas"]:
                gw.title.hide()

    def _place_floats(self):
        for f, w in self.panels.windows.items():
            g = self.geometry()
            w.setGeometry(g.x() + 360, g.y() + g.height() - 440, 800, 400)
            f.geom = [w.x(), w.y(), w.width(), w.height()]

    def dock_nodes(self):
        """The node editor back into the window (what dragging its window onto the window does)."""
        self._nodes_up()
        g = self.panels.layout.group_of("nodes")
        if g is not None and self.panels.layout.float_of(g) is not None:
            self.panels.dock_back(g)
            root = self.panels.layout.root
            if isinstance(root, Split) and len(root.children) == 2:       # (docks.dock_back puts it at the edge, narrow:
                root.sizes = [0.6, 0.4]                                 #  its tool bar wants room)
                self.panels.rebuild()
            self._canvas_title()

    def open_nodes(self, eid=None):
        """The node editor on effect eid of the selected layer, its window shown."""
        clips = self.session.selected_clips()
        if clips:
            self.nodes.show_clip(clips[0], want=eid)
        self._nodes_up()
        for w in self._node_windows():
            w.show()
            w.raise_()

    def _node_windows(self):
        return [w for f, w in self.panels.windows.items() if "nodes" in (f.group.panels if f.group is not None else ())]

    def _nodes_up(self):
        """The node editor open: back in a window of its own when it was closed (as it starts)."""
        lay = self.panels.layout
        if lay.group_of("nodes") is not None:
            return
        self.panels.show("nodes")
        g = lay.group_of("nodes")
        if g is not None and lay.float_of(g) is None:
            self.panels.float_dock(self.panels["nodes"])
            geom = getattr(self, "_nodes_geom", None)             # (where the user last had it)
            for f, w in self.panels.windows.items():
                if "nodes" in f.group.panels:
                    if geom is not None:
                        w.setGeometry(geom)
                        f.geom = [geom.x(), geom.y(), geom.width(), geom.height()]
                    else:
                        g0 = self.geometry()
                        w.setGeometry(g0.x() + 360, g0.y() + g0.height() - 440, 800, 400)
                        f.geom = [w.x(), w.y(), w.width(), w.height()]

    def _nodes_follow(self, clip, graph):
        """The selection changed: the node editor up for a layer with a node effect newly picked; its window closed when none
        is (a window closed - not merely hidden - takes no mouse); docked in the window, it stays (its note shows).
        One the user closed stays closed for that layer."""
        cid = clip["id"] if graph and clip is not None else None
        if cid == self._nodes_for or self._going:
            return
        self._nodes_for = cid
        lay = self.panels.layout
        g = lay.group_of("nodes")
        if cid is not None:
            self._nodes_up()
        elif g is not None and lay.float_of(g) is not None and len(g.panels) == 1:
            for w in self._node_windows():
                self._nodes_geom = w.geometry()
            self.panels.close("nodes")

    def closeEvent(self, e):
        for doc in [] if self._going else list(self.docs):   # (every document with unsaved changes is asked about)
            try:
                stays = not self.may_close(doc)
            except Exception:                                # (it stays open: nothing unsaved goes with it)
                e.ignore()
                raise
            if stays:
                e.ignore()
                return
        if not self._going:                                  # (the tabs open now: open again next time)
            saved = [d for d in self.docs if d.path]
            cur = saved.index(self.doc) if self.doc in saved and not self.at_home else -1
            prefs.set_open_tabs([d.path for d in saved], cur)
        self.shutdown()
        if self.autosave_dir:                                # (closed as it should: nothing to bring back)
            autosave.end(self.autosave_dir)
            self.autosave_dir = None
        super().closeEvent(e)

    # -- autosave (autosave.py) ---------------------------------------------------------------------
    def start_autosave(self, where=None):
        """This program's session in the autosave folder (where: autosave.folder()), its crash report, and the timer that
        writes the tabs with unsaved changes there every few minutes."""
        try:
            where = where or autosave.folder()
            autosave.begin(where)
        except OSError:
            return
        self.autosave_dir = where
        self._autosave_timer = QTimer(self, interval=autosave.minutes() * 60 * 1000)
        self._autosave_timer.timeout.connect(self.autosave_now)
        if options.get("autosave_on"):                       # (偏好設定 > 儲存與匯出; off: the crash report all the same)
            self._autosave_timer.start()

    def autosave_now(self):
        """The tabs with unsaved changes written to the autosave folder (each once per change: what it was last written as
        stays), listed in the session file; the older files past the limit removed."""
        if not self.autosave_dir:
            return
        for doc in self.docs:
            if not doc.dirty():
                doc.autosaved = None
                continue
            h = doc.session.history
            mark = (len(h.undo_stack), h.undo_stack[-1] if h.undo_stack else None, len(h.redo_stack), doc.canvas.stamp)
            if doc.autosaved is None or doc.autosaved[0] != mark or not os.path.isfile(doc.autosaved[1]):
                try:
                    path = autosave.write(self.autosave_dir, doc)
                except Exception as exc:                     # (an autosave that fails is told, never in the way)
                    self.toast(tr("自動存檔失敗：{why}").format(why=exc))
                    continue
                old = doc.autosaved[1] if doc.autosaved else None
                doc.autosaved = (mark, path)
                if old and old != path:
                    try:
                        os.remove(old)
                    except OSError:
                        pass
        try:
            self._note_autosaved()
            autosave.prune(self.autosave_dir, autosave.limit())
        except OSError:
            pass

    def _note_autosaved(self):
        """The autosaved tabs listed in the session file: those offered back should this program end unexpectedly."""
        if not self.autosave_dir:
            return
        autosave.note(self.autosave_dir, [
            {"title": doc.title, "path": doc.path, "free": doc.free is not None, "autosave": doc.autosaved[1]}
            for doc in self.docs if doc.autosaved is not None])

    def offer_recovery(self):
        """At start: a KiaseDesign that ended unexpectedly left tabs with unsaved changes; offered back (each in a tab, with
        its unsaved changes: its file is not touched until it is saved). Whether they were opened."""
        if not self.autosave_dir:
            return False
        found = autosave.crashed(self.autosave_dir)
        if not found:
            return False
        session, tabs = found[0]                             # (others are offered at the next start)
        answer = self.ask_recover(tabs)
        recovery.forget(session)
        if not answer:
            return False                                     # (the files stay in the folder, within the limit)
        for t in tabs:
            try:
                root, kept = kdesign.read(t["autosave"])
            except Exception as exc:
                self.failed(tr("無法開啟自動存檔「{name}」").format(name=os.path.basename(t["autosave"])), exc)
                continue
            path = t.get("path") if not t.get("free") else None      # (a Lunacy file's: what it kept of the file is gone)
            if path and any(d.path and os.path.normcase(d.path) == os.path.normcase(path) for d in self.docs):
                path = None                                          # (open already, as saved: this one beside it)
            if path and os.path.isfile(path) and os.path.getmtime(path) > os.path.getmtime(t["autosave"]):
                path = None                                          # (saved since: a save of this one must not replace it)
            title = t.get("title") or tr("未命名")
            kid = self._first_level(root)
            doc = Document(root, kid, untitled=title if path else tr("{name}（復原）").format(name=title), path=path,
                           kept=kept if path else None)
            doc.mark_unsaved()
            self._show_new(doc)
        return True

    def ask_recover(self, tabs):
        """Whether the tabs a KiaseDesign that ended unexpectedly left are opened again."""
        names = "\n".join("・" + (t.get("title") or tr("未命名")) for t in tabs)
        box = QMessageBox(QMessageBox.Warning, tr("回復自動存檔"),
                          tr("KiaseDesign 上次沒有正常結束，留下了尚未儲存的修改：\n\n{names}\n\n要打開自動存檔的內容嗎？打開後記得儲存（Ctrl+S）。").format(
                              names=names), parent=self)
        box.setObjectName("ask_recover")
        yes = box.addButton(tr("回復"), QMessageBox.AcceptRole)
        box.addButton(tr("不要"), QMessageBox.RejectRole)
        box.setDefaultButton(yes)
        box.setStyleSheet("QPushButton { border-radius: 0; }")
        box.exec()
        return box.clickedButton() is yes

    def shutdown(self):
        """Before the window goes: the docks' visibility signals must not reach Panels while Qt takes them apart (WALLS.md #13).
        A window shut down closes without asking about unsaved changes (a test's, a screenshot run's)."""
        self._going = True
        sysclip.release()                                 # (PySide crashes at exit while the clipboard holds what was copied here)
        QApplication.instance().removeEventFilter(self)
        self.panels.restoring = True
        for w in self.panels.windows.values():
            w.hide()

    # -- placing the cards ---------------------------------------------------------------------------
    def restore_tabs(self):
        """The files open in tabs when the window last closed, opened again (those no longer there left out), the one that
        was in front in front."""
        paths, cur = prefs.open_tabs()
        opened = []
        for p in paths:
            if os.path.isfile(p):
                try:
                    d = self.open_file(p)
                except Exception:                            # (open_file tells; a tab never stops the start)
                    d = None
                if d is not None:
                    opened.append(d)
            else:
                opened.append(None)
        want = opened[cur] if 0 <= cur < len(opened) else None
        if want is not None and want in self.docs:
            self.switch(self.docs.index(want))
        elif cur < 0 and self.docs:
            self.show_home()

    def set_previewing(self, on):
        """預覽 (▷): the picture alone - no cards, no outlines or handles, nothing picked, nothing to edit (the view still
        moves and zooms); off again: as it was."""
        on = bool(on)
        if self.topbar is not None and self.topbar.preview_btn.isChecked() != on:
            self.topbar.preview_btn.setChecked(on)               # (its toggled comes back here)
            return
        self.previewing = on
        if on and self.doc is not None:
            self.set_tool("select")
            self.session.select(())
        for d in self.docs:
            d.canvas.preview.set_show_guides(not on)
        view = set(a for a in (self.topbar.zoom_actions if self.topbar is not None else []) if a is not None)
        for a in self.doc_actions:
            a.setEnabled(not self.at_home and (not on or a in view))
        for w in (self.rail, self.tools, self.design):
            w.setVisible(not on)
        self.side.setVisible(not on and self.rail_page is not None)
        if on:
            self.context.hide()
        else:
            self.refresh()
        self.relayout()

    def relayout(self):
        if self.doc is None:                                 # (only the home tab: the cards are behind it, showing nothing)
            self.home.raise_()
            return
        st = self.stage
        W, H = st.width(), st.height()
        x = GAP
        rail_h = min(self.rail.sizeHint().height(), H - 2 * GAP)
        self.rail.setGeometry(x, GAP, RAIL_W, rail_h)            # (only as tall as its icons)
        x += RAIL_W + GAP
        if self.rail_page is not None:
            want = self.side_h if self.side_h is not None else self.side.content_height(H)
            self.side.setGeometry(x, GAP, self.side_w, max(rail_h, min(want, H - 2 * GAP)))
            x += self.side_w + GAP
        th = self.tools.sizeHint().height()
        self.tools.setGeometry(x, GAP, self.tools.sizeHint().width(), min(th, H - 2 * GAP))
        left = x + self.tools.sizeHint().width() + GAP
        rw = min(self.design.wanted_width(RIGHT_W), W // 3)
        self.design.setGeometry(W - GAP - rw, GAP, rw, min(self.design.content_height(), H - 2 * GAP))
        right = W - 2 * GAP - rw
        cw = self.context.sizeHint().width()
        self.context.setGeometry(round(left + (right - left - cw) / 2), GAP, cw, 40)
        self.toast_label.adjustSize()
        self.toast_label.move(round(left + (right - left - self.toast_label.width()) / 2), H - GAP - self.toast_label.height())
        for w in (self.rail, self.side, self.tools, self.context, self.design, self.toast_label):
            w.raise_()
        self.place_label()
        if self.at_home:
            self.home.raise_()

    def visible_rect(self):
        """The part of the canvas no card covers (where the artboard is fitted: the Preview's own fit is the whole widget)."""
        left = self.tools.geometry().right() + GAP
        right = self.design.geometry().left() - GAP
        return QRectF(left, GAP + 48, max(50, right - left), max(50, self.stage.height() - 2 * GAP - 48))

    def place_label(self):
        """The zoom % in the top bar (the artboards' names and sizes are the canvas's own: canvas.py)."""
        if self.doc is None or self.at_home:
            return
        if self.topbar is not None:
            self.topbar.zoom.setText(f"{self.zoom_percent_now():.0f}%")

    def toast(self, text):
        self.toast_label.setText(text)
        self.toast_label.show()
        self.relayout()
        self.toast_timer.start()

    # -- the icon rail -------------------------------------------------------------------------------
    def open_rail(self, page):
        """That side panel open (left open when it is)."""
        if self.rail_page != page:
            self.toggle_rail(page)

    def toggle_rail(self, page):
        """Alt+1 / 2 / 3, or its icon: that panel open beside the rail, or closed when it is the one open."""
        self.rail_page = None if self.rail_page == page else page
        self.rail.sync(self.rail_page)
        self.side.setVisible(self.rail_page is not None)
        if self.rail_page is not None:
            self.side.show_page(self.rail_page)
        if self.rail_page == "components" and self.doc is not None:
            self.side.pages["components"].set_components(self.session.root, self.session.editing())
        self.relayout()

    def _side_dragged(self, dx):
        self.side_w = max(200, min(600, self.side_w + dx))
        self.relayout()

    def _side_height_dragged(self, dy):
        """The side panel's bottom edge dragged: no shorter than the rail, no taller than the window."""
        h = (self.side_h if self.side_h is not None else self.side.height()) + dy
        self.side_h = max(self.rail.height(), min(self.stage.height() - 2 * GAP, h))
        self.relayout()

    # -- the session to the panels -------------------------------------------------------------------
    def canvas_first(self):
        """The canvas on the screen as the document is now, before the panels are filled in (refresh): what was edited or
        picked is seen at once, the panels' 60 - 300 ms (500 layers) come after it instead of before. (The canvas already
        took the change: its session hooks were connected first; its picture was to be drawn when the event loop came round.)"""
        pv, src = self.preview, self.canvas.source
        if not pv.isVisible() or pv.testAttribute(Qt.WA_WState_InPaintEvent) or getattr(self, "_canvas_first", False):
            return
        self._canvas_first = True
        try:
            if src.timer.isActive():
                src.draw()
            pv.repaint()
        finally:
            self._canvas_first = False

    def refresh(self):
        if self.doc is None:
            return
        s = self.session
        level = s.level()
        for cid in s.selected_ids:                               # a layer picked inside groups: its groups open in the list
            g = edit.layer_parent(level, cid)
            while g:
                self.layers.opened.add(g)
                g = edit.layer_parent(level, g)
        seen = getattr(self.doc, "boards_seen", None)
        if seen is None:
            seen = self.doc.boards_seen = set()
        for kid in s.boards():                                   # (an artboard shows its layers until it is folded)
            if kid not in seen:
                seen.add(kid)
                self.layers.opened.add(AB + kid)
        if s.selected_ids and not s.on_pasteboard():
            self.layers.opened.add(AB + s.kid)
        self.layers_page.set_pages(s.pages(), (s.page or {}).get("id"))
        if self.rail_page == "components":
            self.side.pages["components"].set_components(s.root, s.editing())
        picked = set(s.selected_ids) | {AB + k for k in s.picked_boards()}
        self.layers_page.set_layers(self.page_level(), picked, AB + s.kid if s.artboard_selected else s.primary)
        clips = s.selected_clips()
        self.design.refresh()
        self.context.sync(clips)
        sel = clips[0] if clips else None
        graph = len(clips) == 1 and any(e.get("filter") in fx.GRAPHS for e in sel.get("effects") or [])
        if getattr(self, "panels", None) is not None:
            self.panels.set_usable("nodes", bool(graph))
            self._nodes_follow(sel, graph)
        self.nodes.show_clip(sel if graph else None, t=s.frame_us - sel["start_us"] if graph else 0)
        self.relayout()

    # -- the layer list: the page's artboards with their layers under them, then the pasteboard's layers ----------------
    def page_level(self):
        """The page as one level for KiaseCut's LayerPanel (which lists one level and its groups): each artboard a group-like
        row (AB + its id) holding its own tracks, over the pasteboard's tracks. A track's id is "<level id>/<its id>": the
        levels number their tracks alike."""
        s = self.session
        root = s.root
        comps = root["compounds"]
        self._home = {}                                          # layer id -> the level it is in
        self._levels = s.levels()

        def own(kid):
            for c in project.walk_clips(comps[kid]["tracks"]):
                self._home[c["id"]] = kid
            return [dict(t, id=f"{kid}/{t['id']}") for t in comps[kid]["tracks"]]
        tracks = []
        for kid in self._levels:
            if document.is_pasteboard(root, kid):
                tracks += own(kid)
            else:
                lvl = comps[kid]
                row = {"id": AB + kid, "type": "group", "name": lvl.get("name", ""), "start_us": 0, "duration_us": FRAME_US,
                       "source_start_us": 0, "transform": {}, "tracks": own(kid), "size": [lvl["width"], lvl["height"]],
                       "fill": lvl.get("design_fill", "#ffffff") if lvl.get("design_fill_on", True) else None}
                tracks.append({"id": ABT + kid, "kind": "video", "name": row["name"], "clips": [row]})
        out = {"width": 1, "height": 1, "static": True, "tracks": tracks}
        comp = comps.get(s.editing()) if s.editing() else None
        if comp is not None:                                     # (a component being edited: its 參數 in the list)
            out.update(component=True, params=comp.get("params") or [])
        return out

    def level_of(self, cid):
        """The id of the level of the page shown that layer cid is in (the list's rows), or None."""
        return document.level_of(self.session.root, self.session.page, cid)

    def layers_picked(self, ids, primary):
        """Rows picked in the list: an artboard's own row picks the artboard; layers are picked in their level, which is
        open then (layers of one level at a time: the primary one's)."""
        s = self.session
        if primary and primary.startswith(AB) or (ids and all(i.startswith(AB) for i in ids)):
            first = (primary if primary and primary.startswith(AB) else next(iter(ids)))[len(AB):]
            boards = [i[len(AB):] for i in ids if i.startswith(AB)]
            if len(boards) > 1:
                s.pick_boards(boards, first)
            else:
                s.select_artboard(first)
            return
        ids = {i for i in ids if not i.startswith(AB)}
        if not ids:
            s.select(())
            return
        primary = primary if primary in ids else next(iter(sorted(ids)))
        home = self.level_of(primary)
        if home is None:
            return
        if home != s.kid:
            s.set_level(home)
        here = {c["id"] for c in s.level_clips()}
        s.select(ids & here, primary)

    def set_flags(self, tids, flag, on):
        """顯示 / 鎖定 of the tracks tids of the list ("<level id>/<track id>"; a group's own tracks: the open level's)."""
        s = self.session
        todo = []
        for tid in tids:
            kid, _, own = tid.rpartition("/")
            if not tid.startswith(ABT):
                todo.append((kid or s.kid, own))

        def fn(root):
            for kid, tid in todo:
                edit.set_track_flag(root["compounds"][kid], tid, flag, on)
        if todo:
            s.root_edit(flag, fn)

    def restack(self, orders):
        """The list's rows dragged into another order: the artboards among themselves, the layers within their level or
        their group."""
        s = self.session
        root, pid = s.root, s.page["id"]
        pb = document.pasteboard(root, s.page, make=False)

        def fn(root):
            pg = next(g for g in document.pages(root) if g["id"] == pid)
            comps = root["compounds"]
            for parent, ids in orders.items():
                if not parent:
                    boards = [i[len(AB):] for i in ids if i.startswith(AB)]
                    rest = [i for i in ids if not i.startswith(AB)]
                    if boards != list(reversed(document.artboard_ids(root, pg))):
                        document.order_artboards(root, pg, boards)
                    if rest and pb:
                        edit.set_layer_order(comps[pb], rest)
                elif parent.startswith(AB):
                    edit.set_layer_order(comps[parent[len(AB):]], ids)
                else:
                    home = document.level_of(root, pg, parent)
                    if home:
                        edit.set_layer_order(comps[home], ids, parent)
        s.root_edit("圖層順序", fn)
        self.refresh()                                           # (a refused order: the list back as the document is)

    def layers_moved_into(self, ids, gid, order):
        """Rows dropped into an artboard's rows (the layers go to that artboard, in place on the page) or into a group of
        their own level."""
        s = self.session
        root, pid = s.root, s.page["id"]
        ids = [i for i in ids if not i.startswith(AB)]
        if not ids:
            self.refresh()
            return

        def fn(root):
            pg = next(g for g in document.pages(root) if g["id"] == pid)
            comps = root["compounds"]
            if gid.startswith(AB):
                dst = gid[len(AB):]
                for cid in ids:
                    src = document.level_of(root, pg, cid)
                    if src and src != dst and edit.layer_parent(comps[src], cid) is None:
                        document.move_layers(root, pg, src, [cid], dst)
                now = [c["id"] for c in edit.layers(comps[dst])]
                if set(order) == set(now):
                    edit.set_layer_order(comps[dst], order)
                s._moved_to = dst
            else:
                home = document.level_of(root, pg, gid)
                if home and all(document.level_of(root, pg, cid) == home for cid in ids):
                    edit.move_into_group(root, comps[home], ids, gid)
                    edit.flatten_static(comps[home], root["fps"])
        s.root_edit("移動圖層", fn)
        self.refresh()

    def layers_moved_out(self, ids, order):
        """Rows dragged out of an artboard's rows to the list's own level: its layers go to the pasteboard, in place."""
        s = self.session
        root, pid = s.root, s.page["id"]
        ids = [i for i in ids if not i.startswith(AB)]

        def fn(root):
            pg = next(g for g in document.pages(root) if g["id"] == pid)
            comps = root["compounds"]
            dst = None
            for cid in ids:
                src = document.level_of(root, pg, cid)
                if src and not document.is_pasteboard(root, src) and edit.layer_parent(comps[src], cid) is None:
                    dst = document.move_layers(root, pg, src, [cid], None)
            if dst:
                s._moved_to = dst
        if ids:
            s.root_edit("移動圖層", fn)
        self.refresh()

    def layers_dropped(self, ids, parent, order):
        """Rows dragged in the list and dropped where its line showed: parent is an artboard's row (AB + its id), a group
        or "" (the list's own level: the artboards' order, and the pasteboard's layers); order is parent's rows then, top
        first. A layer goes out of its group, to another artboard (in place on the page), into a group, as it must to get
        there, then takes its place in order - one undo step. Artboards' rows only go among the artboards."""
        s = self.session
        if any(i.startswith(AB) for i in ids):
            if not parent:
                self.restack({"": order})
            else:
                self.refresh()
            return
        pid = s.page["id"]

        def fn(root):
            pg = next(g for g in document.pages(root) if g["id"] == pid)
            comps = root["compounds"]
            if not parent:
                dst, gid = document.pasteboard(root, pg), None
            elif parent.startswith(AB):
                dst, gid = parent[len(AB):], None
            else:
                dst, gid = document.level_of(root, pg, parent), parent
            if dst is None:
                raise edit.EditError("no level")
            for cid in ids:
                src = document.level_of(root, pg, cid)
                if src is None:
                    continue
                was = edit.layer_parent(comps[src], cid)
                if was is not None and was != gid and (src != dst or gid is None):
                    edit.move_out_of_group(root, comps[src], [cid])
                    edit.flatten_static(comps[src], root["fps"])
                if src != dst:
                    document.move_layers(root, pg, src, [cid], dst)
            lvl = comps[dst]
            if gid is not None:
                need = [cid for cid in ids if edit.layer_parent(lvl, cid) != gid]
                if need:
                    edit.move_into_group(root, lvl, need, gid)
            holder = edit.find(lvl, gid)[1] if gid else lvl
            have = [c["id"] for c in edit.layers(holder)]
            want = [i for i in order if i in have]
            want += [i for i in have if i not in want]
            if want != have:
                edit.set_layer_order(lvl, want, gid)
            edit.flatten_static(lvl, root["fps"])
            if dst != s.kid:
                s._moved_to = dst
        s.root_edit("移動圖層", fn)
        self.refresh()                                           # (refused: the list back as the document is)

    GRABS = {"move": "preview.grab_move", "rotate": "preview.grab_rotate", "gscale": "preview.grab_scale"}

    def _grab_free(self, grab):
        """Whether the grab's key (KiaseCut's: G move, R rotate, S scale) starts it here: not when a KiaseDesign command has
        that key too (R: 矩形工具) - its command wins, as Lunacy's keys do (prefs.COMMANDS)."""
        mine = set(shortcuts.keys(self.GRABS[grab]))
        return bool(mine) and not any(mine & set(shortcuts.keys(cid)) for cid, _l, _k in prefs.COMMANDS)

    def rename_selected(self):
        """重新命名 (F2): the one picked layer's name typed in over its row (or the picked artboard's)."""
        s = self.session
        if s.artboard_selected and not s.selected_ids:
            self.open_rail("layers")
            return self.rename_row(AB + s.kid)
        ids = list(s.selected_ids)
        if len(ids) != 1:
            return None
        self.open_rail("layers")                         # (the name is typed in over its row)
        return self.rename_row(ids[0])

    def rename_row(self, cid):
        """A row double-clicked (F2): its name typed in over it - an artboard's, a layer's."""
        from kiasecut.ui.layers import ROLE
        lst = self.layers.list
        it = next((lst.item(i) for i in range(lst.count()) if lst.item(i).data(ROLE) == cid), None)
        if it is not None:
            lst.scrollToItem(it)
        row = self.layers.row_of(it) if it is not None else None
        if row is None:
            return None
        ed = QLineEdit(getattr(row, "full_name", row.name.text()), row)
        ed.setObjectName("layer_name")
        ed.setStyleSheet(theme.sheet("QLineEdit { background: @raised; color: @text; border: 1px solid @border; border-radius: 0; padding: 0 2px; }"))
        ed.setGeometry(row.name.geometry().adjusted(-2, 0, 0, 0))
        done = []

        def finish(keep=True):
            if done:
                return
            done.append(1)
            name = ed.text().strip()
            ed.hide()
            ed.deleteLater()
            if keep and name:
                self.rename(cid, name)
        ed.editingFinished.connect(finish)
        ed.cancel = lambda: finish(False)
        ed.show()
        ed.selectAll()
        ed.setFocus()
        self.row_editor = ed
        return ed

    def rename(self, cid, name):
        """Row cid of the list (AB + an artboard's id, or a layer's id) called name."""
        s = self.session
        if cid.startswith(AB):
            return s.rename_artboard(cid[len(AB):], name)
        home = self.level_of(cid)
        if home is None:
            return False
        return s.root_edit("重新命名", lambda root: edit.rename_clip(root["compounds"][home], cid, name) or True) is not None

    def layer_thumb(self, c, level):
        """A layer's small picture (MainWindow.layer_thumb, without its thread), kept until the layer, the artboard's size
        or the fonts change (as MainWindow's: a thousand layers drew a thousand of them at every refresh)."""
        comps = self.session.root["compounds"]
        if c["id"].startswith(AB):                           # (an artboard's row: the artboard)
            return self._board_thumb(c, comps[c["id"][len(AB):]])
        else:                                                # (the list's level is the page: the layer's own is the one it is in)
            level = comps.get(getattr(self, "_home", {}).get(c["id"]), level)
        try:
            key = pickle.dumps((c, level["width"], level["height"], self.session.root["fps"], fonts.map_key()),
                               pickle.HIGHEST_PROTOCOL)
        except (pickle.PicklingError, TypeError, ValueError, RecursionError):
            key = None
        if key is not None and key in self._thumbs:
            self._thumbs.move_to_end(key)
            return self._thumbs[key]
        pix = self._draw_thumb(c, level)
        if key is not None and pix is not None:
            self._thumbs[key] = pix
            while len(self._thumbs) > THUMBS_KEPT:
                self._thumbs.popitem(last=False)
        return pix

    def _board_thumb(self, c, level):
        """An artboard row's picture, from its layers' pictures as the canvas has them. One that is out of date stays until
        the document has rested BOARD_THUMB_MS (at each edit it took 50 ms of 5000 layers); one drawn before its layers all
        have pictures (just opened: drawing them for it took 1.5 s) is drawn again once they have."""
        doc = self.doc
        kept = doc.__dict__.setdefault("board_thumbs", {})
        key = (doc.canvas.stamp, c.get("fill"), fonts.map_key())
        got = kept.get(c["id"])
        if got is not None and got[0] == key:
            return got[1]
        if got is None:
            pix, whole = self._draw_thumb(c, level, budget=None if self._boards_whole else 0.0)
            kept[c["id"]] = got = (key if whole else None, pix)
            if whole:
                return pix
        self._boards_due.add(c["id"])
        self._board_timer.start()
        return got[1]

    def _boards_again(self):
        """The artboard rows whose picture is out of date drawn again (_board_thumb) - once the canvas has drawn its layers."""
        doc = self.doc
        if doc is None or not self._boards_due:
            return
        src = doc.canvas.source
        if src.timer.isActive() or src.layered.pending or doc.canvas.worker.isActive() or doc.canvas.painting() \
                or src.view_moving(BOARD_THUMB_MS):
            self._board_timer.start()
            return
        due, self._boards_due = self._boards_due, set()
        kept = doc.__dict__.setdefault("board_thumbs", {})
        comps = self.session.root["compounds"]
        self._boards_whole = True
        try:
            for cid in due:
                kept.pop(cid, None)
                if cid[len(AB):] in comps:
                    self.layers.remake_row(cid)             # (asks layer_thumb: drawn now, whole)
        finally:
            self._boards_whole = False

    def _draw_thumb(self, c, level, budget=None):
        """(an artboard's: (the picture, whether all its layers are in it); budget: Layered.render's)"""
        bw, bh = round(THUMB_H * 16 / 9), THUMB_H
        k = min(bw / level["width"], bh / level["height"])
        w, h = max(2, round(level["width"] * k)), max(2, round(level["height"] * k))
        view = {"width": level["width"], "height": level["height"], "fps": self.session.root["fps"], "duration_us": 1,
                "tracks": level["tracks"] if c["id"].startswith(AB) else [{"id": "_", "kind": "video", "clips": [c]}],
                "compounds": self.session.root.get("compounds", {})}
        gpu.ui_lock.acquire()                                # (the artboards' thread takes turns: canvas.Painter)
        was = gpu.enabled
        gpu.enabled = False
        try:
            img = None
            board = c["id"].startswith(AB)
            if board:                                        # (an artboard: from its layers' pictures as the canvas has them)
                img = self.canvas.source.small(document.artboard_view(self.session.root, c["id"][len(AB):]), w, h, budget)
                whole = img is None or not self.canvas.source.layered.pending
            if img is None:
                img = self.canvas.renderer.render(view, 0, w, h, alpha=True)
        except Exception:
            return (None, True) if c["id"].startswith(AB) else None
        finally:
            gpu.enabled = was
            gpu.ui_lock.release()
        pix = QPixmap(w, h)
        pix.fill(Qt.white)
        p = QPainter(pix)
        for y in range(0, h, 5):
            for x in range(0, w, 5):
                if (x // 5 + y // 5) % 2:
                    p.fillRect(x, y, 5, 5, Qt.lightGray)
        if c.get("fill"):                                    # (an artboard's row: on its fill)
            p.fillRect(0, 0, w, h, QColor(c["fill"]))
        p.drawImage(0, 0, img)
        p.end()
        return (pix, whole) if board else pix

    # -- view ----------------------------------------------------------------------------------------
    def zoom_percent_now(self):
        return self.preview.zoom_percent()

    def fit_rect(self, l, r, t, b, margin=0.92):
        """Canvas rectangle (left, right, top, bottom) fitted in the part of the canvas no card covers."""
        self.preview.fit_canvas_rect(l, r, t, b, self.visible_rect(), margin)

    def page_rect(self, layers=True):
        """(left, right, top, bottom) round the page shown - its artboards and what lies on its pasteboard - in the canvas px
        of the open level (what the Preview's view calls take)."""
        s = self.session
        b = document.page_bounds(s.root, s.page, layers) or (0, 0, self.preview.W, self.preview.H)
        x, y = s.origin()
        return b[0] - x, b[2] - x, b[1] - y, b[3] - y

    def fit_all(self):
        """符合: every artboard of the page (and what the pasteboard holds) in view."""
        if self.doc is not None:
            self.fit_rect(*self.page_rect())

    def fit_selection(self):
        r = self.preview.selection_rect()
        if r:
            self.fit_rect(*r)

    def fit_side(self, side):
        pv = self.preview
        vis = self.visible_rect()
        l, r, t, b = self.page_rect(False)
        s = vis.width() * 0.95 / max(1, r - l) if side == "w" else vis.height() * 0.95 / max(1, b - t)
        pv.set_zoom_percent(s * 100, vis)
        pv.centre_on((l + r) / 2, (t + b) / 2, vis.center())

    def zoom_percent(self, p):
        self.preview.set_zoom_percent(p, self.visible_rect())

    def zoom_by(self, k):
        self.preview.zoom_to(self.preview.zoom * k, self.visible_rect().center())

    def pixel_grid_on(self):
        return getattr(self, "_pixel_grid", True)

    def set_pixel_grid(self, on):
        """像素格線: a line along every artboard px from PIXEL_GRID % on, on every tab's canvas."""
        self._pixel_grid = bool(on)
        for d in self.docs:
            d.canvas.preview.pixel_grid = self.pixel_grid_from() if on else 0.0
            d.canvas.preview.update()

    @staticmethod
    def pixel_grid_from():
        """The zoom % the pixel grid shows from (偏好設定 > 格線與參考線)."""
        return float(options.get("pixel_grid_from") or PIXEL_GRID)

    def use_options(self):
        """偏好設定 changed (its 確定 / 套用): every tab's canvas, the workspace colour, the artboard tool's size."""
        v = options.values()
        for d in self.docs:
            pv = d.canvas.preview
            options.apply(pv, v)
            pv.pixel_grid = self.pixel_grid_from() if self.pixel_grid_on() else 0.0
        if v["workspace_color"]:
            self.set_workspace(v["workspace_color"], 100.0)
        elif self.workspace_custom():
            self.set_workspace(None, 100.0)
        self.design.new_size = (v["new_width"], v["new_height"])
        timer = getattr(self, "_autosave_timer", None)
        if timer is not None:                              # (自動存檔: on or off, how often)
            if timer.interval() != autosave.minutes() * 60 * 1000:
                timer.setInterval(autosave.minutes() * 60 * 1000)
            if v["autosave_on"] != timer.isActive():
                timer.start() if v["autosave_on"] else timer.stop()
        from kiasecut.ui import habits
        for d in self.docs:
            d.session.new_fill = v["new_fill"]
            if d.session.history is not None:
                d.session.history.set_limit(habits.state["undo_limit"])
        self.refresh()

    def offer_restart(self):
        """語言 / 介面縮放 only take hold as the program starts: offer to start it again now, with the files that are open.
        Whether it was started again."""
        ans = QMessageBox.question(self, tr("介面"), tr("要現在重新開啟 KiaseDesign，讓語言和介面縮放生效嗎？\n"
                                   "（未儲存的修改會先問你要不要儲存，開著的檔案會再開起來。）"))
        if ans != QMessageBox.Yes:
            return False
        files = [d.path for d in self.docs if d.path and os.path.exists(d.path)]
        if not self.close():                               # (a document it was asked about stays open: not now)
            return False
        from kiasecut import winjob
        winjob.start_detached(sys.executable, ["-m", "kiasedesign"] + ([] if options.get("reopen_tabs") else files))
        return True

    def set_view(self, what, on):
        pv = self.preview
        if what == "rulers":
            pv.show_rulers = on
        else:
            pv.show_grid = on
        if options.get("remember_view"):
            options.put("show_rulers" if what == "rulers" else "show_grid", bool(on))
        pv.view_changed()

    def set_light(self, on):
        """淺色 / 深色: a theme of the whole program (theme.use is global: every window, KiaseCut's too; WALLS.md #9)."""
        theme.use(LIGHT if on else {}, "kiasedesign:light" if on else theme.BUILTIN)
        look.restyle(QApplication.instance())
        self.tools.sync(self.tool)
        if not self.workspace_custom():
            self.workspace = (theme.hex("pv_surround"), 100.0)
        for d in self.docs:                                  # (a chosen colour less than opaque is mixed with the new window colour)
            d.canvas.preview.surround = self._surround()
        self.refresh()

    def workspace_custom(self):
        return getattr(self, "_workspace_set", False)

    def set_workspace(self, colour, opacity):
        """工作區: the colour round the artboard - each canvas's own (Preview.surround); the theme's when it was never
        chosen (it then follows a theme change)."""
        self._workspace_set = colour is not None
        colour = colour or theme.hex("pv_surround")
        self.workspace = (colour, float(opacity))
        for d in self.docs:
            d.canvas.preview.surround = self._surround()
            d.canvas.preview.update()
        self.design.refresh()

    def _surround(self):
        """The colour the canvases show round the artboard (None: the theme's)."""
        from PySide6.QtGui import QColor
        colour, opacity = self.workspace
        if not self.workspace_custom() and opacity >= 100:
            return None
        c, under = QColor(colour), theme.q("window")
        k = max(0.0, min(1.0, opacity / 100))
        return QColor.fromRgbF(*(a * k + b * (1 - k) for a, b in zip(c.getRgbF()[:3], under.getRgbF()[:3]))).name()

    def set_platform(self, p):
        self.platform = p

    # -- tools ---------------------------------------------------------------------------------------
    @property
    def tool(self):
        return self.canvas_tools.tool

    def key_tool(self, tool):
        """A tool's key: that tool; pressed again while it is in use, the next one of its group."""
        self.set_tool(self.canvas_tools.next_in_group(tool) if self.tool == tool else tool)

    def set_tool(self, tool):
        if not TOOLS[tool][4]:
            self.toast(tr("{name}：尚未實作").format(name=tr(TOOLS[tool][1])))
            return
        if tool == "image" and not self.choose_images():
            return                                           # (no picture chosen: the tool stays as it was)
        was = self.tool
        self.canvas_tools.set(tool)
        if tool in ("artboard", "image", "eyedropper", "slice"):
            self.preview.setCursor(Qt.CrossCursor)
        if "artboard" in (was, tool) and was != tool:
            self.design.refresh()                            # (the artboard tool's sizes show while it is in use)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and not self.at_home and self.canvas.cancel_drag():
            return
        if e.key() == Qt.Key_Escape and not self.at_home and self.tool != "select":
            self.set_tool("select")
            return
        if e.key() == Qt.Key_Escape and not self.at_home and self.session.editing() and not self.session.selected_ids:
            self.session.leave_component()                # (a component being edited, nothing picked in it: back out)
            return
        super().keyPressEvent(e)

    def eventFilter(self, obj, e):
        if self.previewing and e.type() == QEvent.KeyPress and e.key() == Qt.Key_Escape and self.isActiveWindow():
            self.set_previewing(False)                        # (Esc: out of 預覽)
            return True
        """Space held (not while typing): the hand, as Lunacy's."""
        t = e.type()
        if (t in (QEvent.KeyPress, QEvent.KeyRelease) and e.key() == Qt.Key_Space and not e.isAutoRepeat() and not self.at_home
                and self.isActiveWindow()):
            f = QApplication.focusWidget()
            if not isinstance(f, (QLineEdit, QAbstractSpinBox, QPlainTextEdit, QTextEdit)):
                self.nav.space = t == QEvent.KeyPress
                self.preview.setCursor(Qt.OpenHandCursor) if self.nav.space else self.preview.unsetCursor()
                if isinstance(f, QAbstractButton):            # (a button that kept the focus must not take it: 首頁 pressed by the hand)
                    return True
        return False

    # -- edits ---------------------------------------------------------------------------------------
    def undo(self):
        self.session.undo()

    def redo(self):
        self.session.redo()

    def node_edit(self, label, fn, eid, *args):
        """An edit of node effect eid of the one selected layer (MainWindow.node_clip + on_node_*)."""
        clips = self.session.selected_clips()
        if len(clips) == 1:
            cid = clips[0]["id"]
            self.session.apply(label, lambda lvl: fn(lvl, cid, eid, *args))

    # -- 佈局指南 (the open artboard's layout grids: document.grids) ---------------------------------------------------
    def _grids_edit(self, fn, merge=None):
        s = self.session
        if s.on_pasteboard():
            return

        def edit_(level):
            gs = [dict(g) for g in document.grids(level)]
            fn(gs)
            level["design_grids"] = gs
            return True
        s.apply("佈局指南", edit_, merge=merge)

    def add_grid(self):
        self._grids_edit(lambda gs: gs.append(document.new_grid("columns" if not gs else "grid" if gs[-1]["type"] == "rows" else
                                                                 "rows" if gs[-1]["type"] == "columns" else "columns")))

    def remove_grid(self, i):
        self._grids_edit(lambda gs: 0 <= i < len(gs) and gs.pop(i))

    def set_grid(self, i, key, v, merge=False):
        """Layout grid i's key (type, visible, color, size, count, gutter, align, margin, offset, width) set to v."""
        def fn(gs):
            if not 0 <= i < len(gs):
                return
            g = gs[i]
            if key == "type" and v != g["type"]:
                keep = {k: g[k] for k in ("visible",) if k in g}
                gs[i] = dict(document.new_grid(v), **keep)
            elif key in ("count", "size"):
                g[key] = max(1, int(round(v)))
            elif key in ("gutter", "margin", "offset", "width"):
                g[key] = round(float(v), 2)
            else:
                g[key] = v
        self._grids_edit(fn, merge=("grid", i, key) if merge or key not in ("type", "visible", "align") else None)

    def set_layout_grids(self, on):
        """版面格線 (更多選項): the layout grids drawn - and settled on - on every tab's canvas."""
        self._grids_shown = bool(on)
        for d in self.docs:
            d.canvas.show_grids = bool(on)
            d.canvas.preview.update()

    def layout_grids_on(self):
        return getattr(self, "_grids_shown", True)

    # -- 切圖 (slices: document.slices) ---------------------------------------------------------------------------------
    def picked_slice(self):
        """(artboard id, the slice) picked, or None."""
        got = self.canvas.picked_slice if self.doc is not None else None
        if got is None or got[0] not in self.session.boards():
            return None
        sl = next((x for x in document.slices(self.session.root["compounds"][got[0]]) if x["id"] == got[1]), None)
        return (got[0], sl) if sl is not None else None

    def pick_slice(self, kid, sid):
        """Slice sid of artboard kid picked ("" : none)."""
        s = self.session
        if not kid:
            self.canvas.picked_slice = None
            self.preview.update()
            self.refresh()
            return
        s.set_level(kid)
        s.select(())
        s.artboard_selected = False
        self.canvas.picked_slice = (kid, sid)
        self.preview.update()
        self.refresh()

    def add_slice(self, rect):
        """切圖工具: a slice of page rect (x, y, w, h) on the artboard under its middle (the open one when it is on none), then 選取."""
        s = self.session
        x, y, w, h = rect
        kid = document.artboard_at(s.root, s.page, x + w / 2, y + h / 2) or (None if s.on_pasteboard() else s.kid)
        if kid is None:
            self.toast(tr("切圖要畫在畫板上"))
            return None
        ox, oy = document.origin(s.root, kid)
        made = s.root_edit("切圖", lambda root: document.new_slice(root["compounds"][kid], (x - ox, y - oy, w, h)))
        if self.tool == "slice":
            self.set_tool("select")
        if made:
            self.pick_slice(kid, made["id"])
        return made

    def set_slice(self, key, v):
        """The picked slice's name / x / y / w / h."""
        got = self.picked_slice()
        if got is None:
            return
        kid, sl = got
        sid = sl["id"]

        def fn(root):
            for x in document.slices(root["compounds"][kid]):
                if x["id"] == sid:
                    x[key] = str(v).strip() or x[key] if key == "name" else max(1 if key in ("w", "h") else -10 ** 6, int(round(v)))
            return True
        self.session.root_edit("切圖", fn, merge=("slice", kid, sid, key))

    def remove_slice(self):
        got = self.picked_slice()
        if got is None:
            return
        kid, sl = got
        self.canvas.picked_slice = None
        self.session.root_edit("刪除切圖", lambda root: root["compounds"][kid].update(
            design_slices=[x for x in document.slices(root["compounds"][kid]) if x["id"] != sl["id"]]) or True)
        self.refresh()

    def set_slices_shown(self, on):
        """切圖 (更多選項): the slices drawn and picked on every tab's canvas."""
        self._slices_shown = bool(on)
        for d in self.docs:
            d.canvas.show_slices = bool(on)
            if not on:
                d.canvas.picked_slice = None
            d.canvas.preview.update()
        self.refresh()

    def slices_on(self):
        return getattr(self, "_slices_shown", True)

    def fit_artboard_to_content(self):
        """符合內容: the open artboard as big as what its layers cover, where they cover it; they stay where they are on the
        page (one undo step). Nothing when it holds none."""
        s = self.session
        if s.on_pasteboard():
            return False
        ext = document.extents(document.boxes(s.level(), s.frame_us))
        if ext is None:
            self.toast(tr("畫板裡沒有圖層"))
            return False
        import math
        l, t, r, b = math.floor(ext[0] + 1e-6), math.floor(ext[1] + 1e-6), math.ceil(ext[2] - 1e-6), math.ceil(ext[3] - 1e-6)
        x0, y0 = s.origin()
        lvl = s.level()
        if (l, t, r - l, b - t) == (0, 0, lvl["width"], lvl["height"]):
            return False
        return s.resize_artboard(s.kid, (max(1, r - l), max(1, b - t)), (x0 + l, y0 + t))

    def _board_rects(self):
        """{kid: (x, y, w, h)} of the artboards picked, when two or more are (else {})."""
        s = self.session
        boards = s.picked_boards()
        return {k: document.rect_of(s.root, k) for k in boards} if len(boards) >= 2 else {}

    def align(self, how):
        """靠左 … 靠下 (the 位置 card's buttons, 圖層 > 對齊, Alt+A / D / W / S / H / V): the layers picked to the box around
        them (one alone: to its artboard), or the artboards picked to the box around them."""
        rects = self._board_rects()
        if rects:
            places = document.align_places(rects, how)
            if places:
                self.session.move_artboards([(k, x, y) for k, (x, y) in places.items()])
            return
        moves = self.preview.align_moves(how)
        if moves:
            self.canvas.on_moves(moves)

    def spacing(self, axis=None):
        """(axis, average gap) between the layers - or artboards - picked along axis (None: the way they spread most), or None."""
        rects = self._board_rects()
        sp = document.spacing_of(rects, axis) if rects else self.preview.spacing(axis)
        if sp is None:
            return None
        return sp[0], sum(sp[1]) / len(sp[1])

    def distribute(self, axis=None, gap=None):
        """平均分佈 along axis ("x" 水平 / "y" 垂直; None: the way they spread most): the same gap between every two
        neighbours - gap px, or (None) their average. The first stays where it is."""
        rects = self._board_rects()
        if rects:
            places = document.space_places(rects, axis, gap)
            if places:
                self.session.move_artboards([(k, x, y) for k, (x, y) in places.items()])
            return
        moves = self.preview.space_moves(gap, axis)
        if moves:
            self.canvas.on_moves(moves)

    def layer_action(self, action):
        s = self.session
        ids = [c["id"] for c in s.selected_clips()]
        if action.startswith("bool:"):
            op = action[5:]
            self.boolean(op, next(n for n, o in pentool.OPS if o == op))
        elif action == "text":
            self.add_text()
        elif action == "delete" and self.picked_slice() is not None:
            self.remove_slice()
        elif s.artboard_selected and action in ("delete", "copy", "up", "down"):
            self.artboard_action(action)
        elif action == "copy" and ids:
            self.duplicate_layers(ids)
        elif action == "group" and ids:
            g = s.apply_root("群組", lambda root, lvl: edit.make_group(root, lvl, ids))
            if g:
                s.select({g["id"]}, g["id"])
        elif action == "delete" and ids:
            s.apply("刪除", edit.delete_many, ids)
        elif action in ("up", "down") and ids:
            level = s.level()
            orders = {}
            step = -1 if action == "up" else 1
            for cid in ids:
                parent = edit.layer_parent(level, cid) or ""
                holder = edit.find(level, parent)[1] if parent else level
                orders.setdefault(parent, [c["id"] for c in edit.layers(holder)])
            for order in orders.values():
                for cid in [k for k in (order if step < 0 else reversed(order)) if k in ids]:
                    i = order.index(cid)
                    j = i + step
                    if 0 <= j < len(order) and order[j] not in ids:
                        order[i], order[j] = order[j], order[i]
            self.restack(orders)

    # -- 複製 / 剪下 / 貼上, 全選, 解散群組, 移到最上 / 最下層, 隱藏 / 鎖定 (KiaseCut's edit.* keys, for layers) -----------------------
    @staticmethod
    def _typing():
        """The text field being typed in, if any (a number field's own line): copy, paste and select all are its own then."""
        fw = QApplication.focusWidget()
        if isinstance(fw, QAbstractSpinBox):
            return fw.lineEdit()
        return fw if isinstance(fw, QLineEdit) or fw is not None and hasattr(fw, "toPlainText") else None

    @property
    def clipboard(self):
        """What was copied last, when it is layers, artboards or a style of KiaseDesign's (sysclip.py: the system
        clipboard holds it, so another program's copy takes its place); else None."""
        return sysclip.get()

    @clipboard.setter
    def clipboard(self, payload):
        sysclip.put(payload)

    def copy_layers(self, cut=False):
        """Ctrl+C / Ctrl+X: the selected layers - or the artboards picked, whole - kept to be pasted (in any tab, on any
        page); cut takes them away (a page keeps one artboard, as when they are deleted)."""
        fw = self._typing()
        if fw is not None:
            fw.cut() if cut else fw.copy()
            return
        s = self.session
        boards = s.picked_boards()
        if boards:
            self.clipboard = clipboard.copy_artboards(s.root, boards, self.doc.uid)
            if cut:
                self.artboard_action("delete")
            return
        got = clipboard.copy_layers(s.root, s.kid, [c["id"] for c in s.selected_clips()], self.doc.uid)
        if got is None:
            return
        self.clipboard = got
        if cut:
            s.apply("剪下", edit.delete_many, clipboard.ordered(s.level(), s.selected_ids))

    def mouse_page(self):
        """The page point under the mouse, or None when it is not over the canvas."""
        pv = self.preview
        pos = pv.mapFromGlobal(QCursor.pos())
        if not pv.isVisible() or not pv.rect().contains(pos):
            return None
        return self.canvas.to_page(pos)

    def paste_layers(self, here=False, at=None):
        """Ctrl+V: copies of what was copied, picked. Layers go where they were in their artboard (clipboard.paste_layers) -
        into the group picked, right above the layer picked, else on top of the open level. here (Ctrl+Shift+V, 貼在滑鼠位置)
        or at (a page point): their middle there, on top of the artboard under it (the pasteboard outside them all); with
        the mouse off the canvas, as Ctrl+V. Artboards go right of the page's others."""
        fw = self._typing()
        if fw is not None:
            fw.paste()
            return None
        md = QGuiApplication.clipboard().mimeData()
        clip = sysclip.get(md)
        outside = clip is None                           # (another program's: a picture, an SVG, words, files - pastein.py)
        left, skipped = 0, []
        if clip is not None and clip.get("source") == sysclip.KIASECUT and clip["kind"] == "layers":
            clip, left = sysclip.for_design(clip)        # (KiaseCut's clips: a still picture has no use for videos and sounds)
        clips = pastein.read(md, skipped) if outside else [clip] if clip is not None and clip["kind"] != "style" else []
        if skipped:
            left = len(skipped)                          # (told the same way: so many were left out)
        if not clips:
            self.toast(tr("略過 {n} 個不能貼上的檔案").format(n=left) if skipped else
                       tr("略過 {n} 個 KiaseDesign 用不到的片段").format(n=left) if left else tr("沒有複製的圖層"))
            return None
        if clips[0]["kind"] == "artboards":
            return self._paste_artboards(clips[0])
        if here and at is None:
            at = self.mouse_page()
        elif at is None and not outside and options.get("paste_at") != "same":     # (偏好設定 > 使用習慣: 貼上圖層的位置)
            at = self.mouse_page() if options.get("paste_at") == "mouse" else None
            if at is None:
                at = self.canvas.to_page(self.visible_rect().center())
        made = self._put_layers(clips, at, outside, "貼上")
        if made:
            if left:
                self.toast(tr("略過 {n} 個不能貼上的檔案").format(n=left) if skipped else
                           tr("略過 {n} 個 KiaseDesign 用不到的片段").format(n=left))
        else:
            self.toast(tr("沒辦法貼在這裡"))
        return made

    def _put_layers(self, clips, at, outside, label):
        """The layers of payloads clips put in and picked (paste_layers' placing): at a page point (on top of the artboard
        under it), else into the group picked / above the layer picked (outside: another program's - in the middle of what
        is seen). The layers made."""
        s = self.session
        pid = s.page["id"]
        mid = self.canvas.to_page(self.visible_rect().center()) if outside else None
        if at is not None and not s.editing():
            kid, into, above = document.artboard_at(s.root, s.page, *at), None, None
        else:
            kid = s.kid
            into, above = (None, None) if at is not None else clipboard.target_of(s.level(), s.selected_clips())

        def fn(root):
            pg = next(g for g in document.pages(root) if g["id"] == pid)
            home = document.pasteboard(root, pg) if kid is None else kid
            ox, oy, w, h = document.rect_of(root, home)
            made = []
            for clip in clips:
                point = at
                if point is None and outside:            # (it was nowhere here: the middle of what is seen, or of its artboard)
                    seen = document.is_pasteboard(root, home) or (ox <= mid[0] < ox + w and oy <= mid[1] < oy + h)
                    point = mid if seen else (ox + w / 2, oy + h / 2)
                made += clipboard.paste_layers(root, clip, home, into, above, None if point is None else (point[0] - ox, point[1] - oy),
                                               same=clip.get("doc") == self.doc.uid and clip.get("level") == home)
            s._moved_to = home
            return made
        made = s.root_edit(label, fn)
        if made:
            s.select({c["id"] for c in made}, made[0]["id"])
        return made

    # -- 圖片工具 (M) and 滴管 (I) ---------------------------------------------------------------------------------
    def choose_images(self):
        """圖片工具: pictures (or SVGs) chosen; the next click on the canvas places them there (Esc: not). Whether any were."""
        paths, _f = QFileDialog.getOpenFileNames(self, tr("放入圖片"), prefs.last_dir(),
                                                 tr("圖片") + " (" + " ".join("*" + e for e in sorted(set(pastein.IMAGE_EXT) | {".svg"})) + ")")
        self.pending_images = list(paths)
        return bool(paths)

    def place_images(self, paths, at=None):
        """The pictures files paths as layers, their middle at page point at (None: the middle of what is seen); picked.
        A picture bigger than the artboard it lands on is made to fit in it. The layers made."""
        clips, bad = [], 0
        for path in paths:
            try:
                p = pastein.from_file(path)
            except (edit.EditError, OSError, ValueError):
                p = None
            if p:
                clips.append(p)
            else:
                bad += 1
        if bad:
            self.toast(tr("略過 {n} 個不能放入的檔案").format(n=bad))
        if not clips:
            return []
        made = self._put_layers(clips, at, True, "放入圖片")
        s = self.session
        lvl = s.level()
        W, H = lvl["width"], lvl["height"]
        fits = []
        for c in made or ():
            b = self.design.box_of(c)
            k = min(1.0, W / max(1e-6, b.w), H / max(1e-6, b.h))
            if k < 0.999:
                fits.append((c["id"], (c.get("transform") or {}).get("scale", 1.0) * k))
        if fits:
            s.apply("放入圖片", lambda level: [edit.set_param(level, cid, "transform", "scale", v, 0) for cid, v in fits],
                    merge=("place_images",))
        return made

    def on_tool_click(self, tool, pos):
        """A click on the canvas with 圖片 (the chosen pictures placed there) or 滴管 (the colour there taken)."""
        if tool == "image":
            paths, self.pending_images = getattr(self, "pending_images", []), []
            if paths:
                self.place_images(paths, self.canvas.to_page(pos))
            self.set_tool("select")
        elif tool == "eyedropper":
            img = self.preview.grab(QRect(round(pos.x()), round(pos.y()), 1, 1)).toImage()
            if not img.isNull():
                self.apply_picked_colour(img.pixelColor(0, 0).name())
            self.set_tool("select")

    def apply_picked_colour(self, hexcol):
        """滴管: colour hexcol is the fill of the shapes and texts picked (the artboard's, when it is picked); it is copied
        either way (its hex on the clipboard). What it was put on: a count."""
        s = self.session
        QGuiApplication.clipboard().setText(hexcol.upper())
        if s.artboard_selected and not s.selected_ids:
            self.design.set_value("color", hexcol)
            self.toast(tr("已取色 {c}").format(c=hexcol.upper()))
            return 1
        rgb = [round(x, 4) for x in QColor(hexcol).getRgbF()[:3]]
        ids = []
        for c in s.selected_clips():
            a = c.get("asset")
            if isinstance(a, dict) and "color" in a or c.get("text"):
                ids.append((c["id"], isinstance(a, dict) and "color" in a))

        def fn(level):
            for cid, shape in ids:
                if shape:
                    edit.set_param(level, cid, "asset", "fill_type", "solid", 0)
                    edit.set_param(level, cid, "asset", "fill", True, 0)
                    edit.set_param(level, cid, "asset", "color", hexcol, 0)
                else:
                    edit.set_param(level, cid, "text", "color", rgb, 0)
        if ids:
            s.apply("滴管", fn)
        self.toast(tr("已取色 {c}").format(c=hexcol.upper()))
        return len(ids)

    def _paste_artboards(self, clip):
        s = self.session
        if s.editing():
            self.toast(tr("沒辦法貼在這裡"))
            return None
        pid = s.page["id"]
        same = clip.get("doc") == self.doc.uid and clip.get("page") == pid
        made = s.root_edit("貼上畫板", lambda root: clipboard.paste_artboards(
            root, next(g for g in document.pages(root) if g["id"] == pid), clip, same))
        if made:
            s.pick_boards(made, made[0])
            if not all(self.visible_rect().intersects(self.canvas.board_rect(k)) for k in made):
                self.fit_all()
        return made

    # -- 複製樣式 / 貼上樣式 (Ctrl+Alt+C / Ctrl+Alt+V, Lunacy's) ---------------------------------------------------------------
    def copy_style(self):
        clips = self.session.selected_clips()
        if clips:
            self.style_clipboard = clipboard.copy_style(clips[0])
            sysclip.put(self.style_clipboard)             # (another tab, another window of the program can paste it)

    def paste_style(self):
        """The style copied on every layer picked (what each has a place for), one undo step."""
        s = self.session
        ids = [c["id"] for c in s.selected_clips()]
        got = sysclip.get()
        st = got if got and got.get("kind") == "style" else self.style_clipboard
        if not st or not ids:
            return
        s.apply_root("貼上樣式", lambda root, lvl: [clipboard.paste_style(root, lvl, cid, st) for cid in ids])

    # -- 複製為 CSS / SVG: words on the clipboard ------------------------------------------------------------------------------
    def copy_as(self, what):
        """複製為 ▸ CSS: what the 匯出 tab's CSS card says of the layers picked (of the artboard with none); SVG: their SVG
        source - the document Ctrl+C offers other programs as image/svg+xml."""
        s = self.session
        if what == "css":
            text = self.design.css_text(s.selected_clips())
        else:
            ids = [c["id"] for c in s.selected_clips()]
            boards = s.boards()
            if not ids and not boards:
                return None
            payload = clipboard.copy_layers(s.root, s.kid, ids) if ids else \
                clipboard.copy_artboards(s.root, [s.kid if s.kid in boards else boards[0]])
            text = sysclip.svg(payload)
        sysclip.put_text(text)
        return text

    # -- 再製 (Ctrl+D), Figma's: a copy moved, then 再製 again, puts the next one as far again -------------------------------
    DUP_MOVES = ("移動位置", "移動畫板")

    def _dup_offset(self, kind, ids):
        """(dx, dy) page px the copies 再製 last made (they are what is picked: ids) were moved from what they are copies of -
        only moved, nothing else edited since - or None."""
        mem, h = self.doc.dup, self.session.history
        if not mem or mem["kind"] != kind or set(mem["made"]) != set(ids) or len(h.undo_stack) < mem["n"] \
                or h.undo_stack[mem["n"] - 1] is not mem["top"]:
            return None
        for label, _before, merge, _t in h.undo_stack[mem["n"]:]:
            moved = label in self.DUP_MOVES or (isinstance(merge, tuple) and merge and merge[0] in ("panel", "artboard")
                                                and merge[-1] in ("X", "Y"))
            if not moved:
                return None
        now = self._dup_place(kind, mem["made"][0])
        if now is None:
            return None
        dx, dy = round(now[0] - mem["from"][0]), round(now[1] - mem["from"][1])
        return (dx, dy) if dx or dy else None

    def _dup_place(self, kind, one):
        """Where artboard one (its corner) or layer one of the open level (its middle) is on the page; None: a layer in a group."""
        s = self.session
        if kind == "boards":
            return s.origin(one)
        ext = document.extents(document.boxes(s.level(), s.frame_us, only={one}))
        if ext is None:
            return None
        ox, oy = s.origin()
        return ox + (ext[0] + ext[2]) / 2, oy + (ext[1] + ext[3]) / 2

    def _dup_made(self, kind, made, was):
        h = self.session.history
        self.doc.dup = {"kind": kind, "made": list(made), "from": was, "n": len(h.undo_stack), "top": h.undo_stack[-1]} \
            if made and was is not None and h.undo_stack else None

    def duplicate_layers(self, ids):
        s = self.session
        off = self._dup_offset("layers", ids)
        if off is None and (options.get("dup_dx") or options.get("dup_dy")):
            off = (options.get("dup_dx"), options.get("dup_dy"))       # (偏好設定 > 使用習慣: 再製的偏移; 0, 0: in place)
        was = self._dup_place("layers", ids[0])

        def fn(root):
            lvl = s.container(root)
            made = edit.duplicate_clips(root, lvl, ids, own=True)
            if off:
                edit.flatten_static(lvl, root["fps"])
                document.shift_layers(made, off[0], off[1], lvl["width"], lvl["height"])
                s.rehome(root, [c["id"] for c in made])
            return made
        made = s.root_edit("複製", fn)
        if made:
            s.select({c["id"] for c in made}, made[0]["id"])
            self._dup_made("layers", [c["id"] for c in made], was)
        return made

    def duplicate_boards(self, picked):
        s = self.session
        off = self._dup_offset("boards", picked)
        was = s.origin(picked[0])
        if off:
            if s.editing():
                return []
            made = s.root_edit("複製畫板", lambda root: [document.duplicate_artboard(
                root, k, at=(document.origin(root, k)[0] + off[0], document.origin(root, k)[1] + off[1])) for k in picked]) or []
            if made:
                s.pick_boards(made, made[0])
        elif len(picked) > 1:
            made = s.duplicate_artboards(picked)
        else:
            made = [k for k in [s.duplicate_artboard()] if k]
        self._dup_made("boards", made, was)
        return made

    def select_all(self):
        """Ctrl+A: every layer of the open level that can be picked (not locked)."""
        fw = self._typing()
        if fw is not None:
            fw.selectAll()
            return
        s = self.session
        lvl = s.level()
        ids = [c["id"] for c in edit.layers(lvl) if not project.locked(edit.find(lvl, c["id"])[0])]
        if ids:
            s.select(set(ids), ids[0])

    def ungroup(self):
        """Ctrl+Shift+G: the selected groups taken apart, their layers picked."""
        s = self.session
        ids = [c["id"] for c in s.selected_clips() if project.is_group(c)]
        if not ids:
            return
        out = s.apply_root("解散群組", lambda root, lvl: edit.ungroup_many(root, lvl, ids))
        if out:
            s.select({c["id"] for c in out}, out[0]["id"])

    def to_end(self, top):
        """Ctrl+Shift+] / [: the selected layers to the top (or the bottom) of their level or group, in their own order."""
        s = self.session
        ids = {c["id"] for c in s.selected_clips()}
        if not ids:
            return

        def fn(lvl):
            by = {}
            for cid in ids:
                by.setdefault(edit.layer_parent(lvl, cid) or "", []).append(cid)
            for parent in by:
                order = [c["id"] for c in edit.layers(edit.find(lvl, parent)[1] if parent else lvl)]
                picked = [i for i in order if i in ids]
                rest = [i for i in order if i not in ids]
                edit.set_layer_order(lvl, picked + rest if top else rest + picked, parent or None)
        s.apply("移到最上層" if top else "移到最下層", fn)

    def toggle_layers(self, flag):
        """Ctrl+Shift+H / L: the selected layers hidden (locked), or shown (unlocked) when they all are."""
        s = self.session
        lvl = s.level()
        tracks = [edit.find(lvl, c["id"])[0] for c in s.selected_clips()]
        if not tracks:
            return
        on = not all(t.get(flag) for t in tracks)
        tids = list(dict.fromkeys(t["id"] for t in tracks))
        s.apply(("隱藏" if on else "顯示") if flag == "hidden" else ("鎖定" if on else "解鎖"),
                lambda lvl: [edit.set_track_flag(lvl, tid, flag, on) for tid in tids])
        if on:
            s.select(())                                  # (what is hidden or locked is not picked)

    # -- 元件: made from the selection, placed from the 元件 list, edited on a page of its own; 參數 bound in it --------------------
    def create_component(self):
        """建立元件 (Ctrl+Alt+K): the selected layers of the open level become a component, an instance in their place, picked."""
        s = self.session
        lvl = s.level()
        ids = [c["id"] for c in edit.layers(lvl) if c["id"] in s.selected_ids]
        if not ids:
            self.toast(tr("建立元件：先選這個畫板上的圖層"))
            return None
        kid = s.kid
        s.select(())                                     # (they go inside the component: nothing of it stays picked)
        got = s.root_edit("建立元件", lambda root: document.make_component(root, kid, ids))
        if got:
            s.select({got[1]["id"]}, got[1]["id"])
            return got[0]
        return None

    def place_component(self, comp_kid, at=None):
        """An instance of component comp_kid at page point at (None: the middle of what the canvas shows), picked."""
        if at is None:
            r = self.visible_rect()
            at = self.canvas.to_page(r.center())
        made = self.add_layer("放入元件", at, lambda lvl, x, y: document.add_instance(self.session.root, lvl, comp_kid, x, y))
        if made is None:
            self.toast(tr("元件不能放進自己裡面"))
        return made

    def rename_component(self, comp_kid):
        """重新命名: a component's name, a variant's variant name."""
        from kiasecut.ui import inplace
        root = self.session.root
        comp = root["compounds"].get(comp_kid)
        if comp is None:
            return
        variant = document.set_of(root, comp_kid) is not None
        name, ok = inplace.ask_name(self, document.variant_name(root, comp_kid) if variant else comp.get("name") or "")
        if ok and name.strip():
            def fn(root):
                c = root["compounds"][comp_kid]
                if variant:
                    c["variant"]["name"] = name.strip()
                else:
                    c["name"] = name.strip()
                pg = document.component_page(root, comp_kid)
                if pg is not None:
                    pg["name"] = document.label_of(root, comp_kid)
                return True
            self.session.root_edit("重新命名元件", fn)

    def rename_set(self, comp_kid):
        from kiasecut.ui import inplace
        root = self.session.root
        sid = document.set_of(root, comp_kid)
        if sid is None:
            return
        name, ok = inplace.ask_name(self, root["component_sets"][sid].get("name") or "")
        if ok and name.strip():
            self.session.root_edit("重新命名元件組", lambda root: root["component_sets"][sid].update(name=name.strip()) or True)

    def add_variant(self, comp_kid):
        """加入變體: a copy of the component as another variant of its set, opened to be edited."""
        new = self.session.root_edit("加入變體", lambda root: document.add_variant(root, comp_kid))
        if new:
            self.session.edit_component(new)
        return new

    def combine_variants(self, kids):
        """合併成變體: the components picked in the list become one set's variants."""
        return self.session.root_edit("合併成變體", lambda root: document.combine_variants(root, kids))

    def swap_instance(self, comp_kid):
        """The picked instance shows another component (a variant of its set, or any other)."""
        clips = self.session.selected_clips()
        if len(clips) != 1 or clips[0].get("type") != "compound":
            return
        cid = clips[0]["id"]
        s = self.session
        if s.apply("替換元件", lambda lvl: document.swap_instance(s.root, lvl, cid, comp_kid)) is None:
            self.toast(tr("元件不能放進自己裡面"))

    def delete_component(self, comp_kid):
        s = self.session
        if document.instances(s.root, comp_kid):
            self.toast(tr("這個元件還有實例在用"))
            return
        if s.editing() == comp_kid:
            s.leave_component()
        s.root_edit("刪除元件", lambda root: document.delete_component(root, comp_kid) or True)

    def edit_instance_component(self):
        """編輯元件 of the one instance picked."""
        clips = self.session.selected_clips()
        if len(clips) == 1 and clips[0].get("type") == "compound":
            self.session.edit_component(clips[0].get("compound_id"))

    def _comp_edit(self, label, fn, *args):
        """fn(root, the component being edited's id, *args) as one undo step."""
        kid = self.session.editing()
        if kid:
            return self.session.root_edit(label, lambda root: fn(root, kid, *args) or True)
        return None

    def param_bind(self, pid, prop, ids):
        """設為參數 (a layer's right-click in a component being edited): prop of layers ids set by parameter pid, or ("") a new one."""
        from PySide6.QtWidgets import QInputDialog

        from kiasecut import components
        from kiasecut.ui.params import clip_name
        kid = self.session.editing()
        if not kid:
            return
        comp = self.session.root["compounds"][kid]
        binds = [[cid, prop] for cid in ids]
        if pid:
            self._comp_edit("設為參數", edit.bind_param, pid, binds)
            return
        c = edit.find(comp, ids[0])[1]
        label = components.prop_label(c, prop)
        name, ok = QInputDialog.getText(self, tr("新參數"), tr("參數名稱："), text=label if len(ids) > 1 else f"{clip_name(c)} {label}")
        if ok:
            self._comp_edit("新增參數", lambda root, k: edit.add_param(root, k, components.prop_kind(prop), name, binds))

    def param_add(self, kind):
        from PySide6.QtWidgets import QInputDialog

        from kiasecut import components
        name, ok = QInputDialog.getText(self, tr("新參數"), tr("參數名稱："), text=tr(components.KINDS[kind]))
        if ok:
            self._comp_edit("新增參數", lambda root, k: edit.add_param(root, k, kind, name, []))

    def param_action(self, action, pid):
        """The 參數 list's rename, restack, kind, delete (a parameter's default: its layers' own values, edited in the component)."""
        from kiasecut import components
        from kiasecut.ui import inplace
        kid = self.session.editing()
        p = components.param(self.session.root["compounds"].get(kid), pid) if kid else None
        if p is None:
            return
        if action.startswith("kind:"):
            self._comp_edit("改參數種類", edit.set_param_kind, pid, action[5:])
        elif action == "rename":
            name, ok = inplace.ask_name(self, p["name"])
            if ok:
                self._comp_edit("重新命名參數", edit.rename_param, pid, name)
        elif action in ("up", "down"):
            self._comp_edit("參數順序", edit.move_param, pid, -1 if action == "up" else 1)
        elif action == "delete":
            self._comp_edit("刪除參數", edit.delete_param, pid)

    def set_instance_param(self, pid, value):
        """The picked instance's own value of parameter pid (None: back to the component's)."""
        clips = self.session.selected_clips()
        if len(clips) != 1:
            return
        cid = clips[0]["id"]

        def fn(lvl):
            c = edit.find(lvl, cid)[1]
            if value is None:
                (c.get("params") or {}).pop(pid, None)
                if "params" in c and not c["params"]:
                    del c["params"]
                return c
            return edit.set_param(lvl, cid, "params", pid, value)
        self.session.apply("元件參數", fn, merge=f"inst:{cid}:{pid}")     # (a colour picked, a number spun: one step)

    # -- 文字 card and 段落樣式 ------------------------------------------------------------------------------------------
    def set_text(self, key, v):
        """A 文字 card field changed (props._build_text): every text picked, one undo step (a number spun: one)."""
        from kiasecut import curves, textlayout
        s = self.session
        ids = [c["id"] for c in s.selected_clips() if c.get("text")]
        if not ids:
            return
        H = s.level()["height"]

        def changes(spec):
            """[(text key, value)] for one text."""
            if key == "size_px":
                return [("size", max(0.01, float(v)) / (11.13 * H / 1080))]
            if key in ("line_spacing", "letter_spacing"):
                return [(key, float(v) / 100)]
            if key == "space_after":
                return [(key, max(0.0, float(v)) * 1080 / H)]
            if key == "sizing":
                w, h = textlayout.box_size({k: curves.value(x, 0) for k, x in spec.items()}, H)
                bw, bh = round(w * 1080 / H, 2), round(h * 1080 / H, 2)
                return [("box_w", 0.0 if v == "auto" else bw), ("box_h", bh if v == "fixed" else 0.0)]
            if key in ("feature", "set"):
                feats = [x for x in spec.get("ot_features") or ()]
                if key == "feature":
                    tag, on = v
                    feats = [x for x in feats if x != tag] + ([tag] if on else [])
                else:
                    feats = [x for x in feats if not x.startswith("ss")] + ([v] if v else [])
                return [("ot_features", feats)]
            return [(key, v)]

        def fn(lvl):
            for cid in ids:
                spec = edit.find(lvl, cid)[1]["text"]
                for k, val in changes(spec):
                    edit.set_param(lvl, cid, "text", k, val, 0)
        s.apply("文字", fn, merge=f"text:{key}:{','.join(ids)}")

    def text_style(self, action, sid=None):
        """段落樣式: "apply" sid, "create", "update", "reset", "detach", "rename", "delete" - for the texts picked."""
        from kiasecut.ui import inplace

        from . import textstyles
        s = self.session
        ids = [c["id"] for c in s.selected_clips() if c.get("text")]
        if not ids:
            return None
        first = s.selected_clips()[0]["text"]
        if action == "create":
            name, ok = inplace.ask_name(self, tr("樣式 {n}").format(n=len(textstyles.styles(s.root)) + 1))
            if not ok:
                return None

            def fn(root, lvl):
                made = textstyles.create(root, name, edit.find(lvl, ids[0])[1]["text"])
                for cid in ids[1:]:
                    textstyles.apply(root, edit.find(lvl, cid)[1]["text"], made)
                return made
            return s.apply_root("建立樣式", fn)
        if action in ("rename", "delete"):
            sid = sid or first.get("style_id")
            if not sid:
                return None
            if action == "rename":
                name, ok = inplace.ask_name(self, textstyles.styles(s.root)[sid]["name"])
                return s.apply_root("重新命名樣式", lambda root, _l: textstyles.rename(root, sid, name) or True) if ok else None
            return s.apply_root("刪除樣式", lambda root, _l: textstyles.delete(root, sid) or True)
        if action == "update":
            return s.apply_root("更新樣式", lambda root, lvl: textstyles.update(root, edit.find(lvl, ids[0])[1]["text"]) + 1)
        each = {"apply": lambda root, t: textstyles.apply(root, t, sid), "reset": textstyles.reset,
                "detach": lambda _root, t: textstyles.detach(t)}[action]
        label = {"apply": "套用樣式", "reset": "還原成樣式", "detach": "解除樣式"}[action]
        return s.apply_root(label, lambda root, lvl: [each(root, edit.find(lvl, cid)[1]["text"]) for cid in ids] or True)

    # -- 自動排版 (kiasecut/autolayout.py): on a group, or on the artboard; a layer's own way in it ---------------------------
    def layout_holder(self):
        """(what the auto layout is on - a group clip's compound or the open level -, the group clip or None) of the
        selection: one group picked, or the artboard; (None, None) otherwise."""
        s = self.session
        clips = s.selected_clips()
        if s.artboard_selected and not clips:
            return s.level(), None
        if len(clips) == 1 and project.is_group(clips[0]) and not (clips[0].get("matte") or {}).get("boolean"):
            return clips[0].get("compound"), clips[0]
        return None, None

    def add_layout(self):
        """Shift+A 加入自動排版: on the group picked (or the artboard); layers picked are put in a new group first. The
        frame starts where its layers are."""
        s = self.session
        holder, g = self.layout_holder()
        if holder is None:
            ids = [c["id"] for c in edit.layers(s.level()) if c["id"] in s.selected_ids]
            if not ids:
                self.toast(tr("自動排版：先選圖層、一個群組或畫板"))
                return None
            g = s.apply_root("群組", lambda root, lvl: edit.make_group(root, lvl, ids))
            if not g:
                return None
            s.select({g["id"]}, g["id"])
        holder, g = self.layout_holder()
        if holder is None or isinstance(holder.get("auto_layout"), dict):
            return holder
        gid = g["id"] if g is not None else None

        def fn(lvl):
            target = edit.find(lvl, gid)[1]["compound"] if gid else lvl
            st = {"dir": "row", "gap": 10.0, "pad": [0.0, 0.0, 0.0, 0.0], "align": ["start", "start"],
                  "size": ["hug", "hug"] if gid or s.editing() else ["fixed", "fixed"]}       # (an artboard keeps its size)
            if gid:
                ext = document.extents(document.boxes({"width": lvl["width"], "height": lvl["height"],
                                                       "tracks": target["tracks"]}))
                st.update(x=round(ext[0], 3), y=round(ext[1], 3)) if ext else st.update(x=0.0, y=0.0)
            target["auto_layout"] = st
            return True
        return s.apply("加入自動排版", fn)

    def remove_layout(self):
        holder, g = self.layout_holder()
        if holder is None or "auto_layout" not in holder:
            return None
        gid = g["id"] if g is not None else None
        return self.session.apply("移除自動排版", lambda lvl: (edit.find(lvl, gid)[1]["compound"] if gid else lvl)
                                  .pop("auto_layout", None) is not None)

    def set_layout(self, key, v):
        """A setting of the auto layout picked (dir, gap, spread, pad i, align i, size i)."""
        holder, g = self.layout_holder()
        if holder is None or not isinstance(holder.get("auto_layout"), dict):
            return None
        gid = g["id"] if g is not None else None

        def fn(lvl):
            st = (edit.find(lvl, gid)[1]["compound"] if gid else lvl)["auto_layout"]
            if key.startswith(("pad:", "align:", "size:")):
                name, i = key.split(":")
                base = {"pad": [0.0, 0.0, 0.0, 0.0], "align": ["start", "start"], "size": ["hug", "hug"]}[name]
                arr = list(st.get(name) or base)
                arr[int(i)] = v
                st[name] = arr
            else:
                st[key] = v
            if key.startswith("size:") and v == "fixed":
                st.setdefault("w", 100.0)
                st.setdefault("h", 100.0)
            return True
        return self.session.apply("自動排版", fn, merge=f"layout:{gid}:{key}")

    def layout_parent(self):
        """The group (clip) with an auto layout that the one layer picked is in, or None."""
        s = self.session
        clips = s.selected_clips()
        if len(clips) != 1:
            return None
        pid = edit.layer_parent(s.level(), clips[0]["id"])
        if not pid:
            return None
        g = edit.find(s.level(), pid)[1]
        return g if isinstance((g.get("compound") or {}).get("auto_layout"), dict) else None

    def set_child_layout(self, key, v):
        """The picked layer's own way in its group's auto layout: w / h ("fixed" / "fill"), absolute."""
        clips = self.session.selected_clips()
        if len(clips) != 1:
            return None
        cid = clips[0]["id"]

        def fn(lvl):
            c = edit.find(lvl, cid)[1]
            own = c.setdefault("layout", {})
            own[key] = v
            if not any(own.values()) or own == {"w": "fixed", "h": "fixed"}:
                c.pop("layout", None)
            return True
        return self.session.apply("自動排版", fn)

    # -- 扁平化: shapes, texts and boolean groups become paths (MainWindow.to_path / flatten_booleans, copied) -----------------
    def _outline_of(self, box):
        """(QPainterPath in its canvas's px, colour) of a shape's or a text's outline as drawn, or None (MainWindow._outline_of)."""
        from kiasecut import render, textvars, vector
        c = box.clip
        if c.get("asset") and c["asset"].get("family") not in project.BOOLEAN_NOT:
            q = assets.at(c["asset"], box.t)
            qp = vector.parse_d(assets.outline_d(q, q["w"], q["h"]))
            qp.translate(-q["w"] / 2, -q["h"] / 2)
            return box.xf().map(qp), q.get("color") or "#ffffff"
        if c["type"] == "text":
            spec = textvars.clip_spec(c, box.t, render.TEXT_FIELDS)
            layers = vector.text_layers(spec, box.H)
            if layers:
                return box.xf().map(layers[0].path), assets.hex_of(layers[0].fill) if layers[0].fill else "#ffffff"
        return None

    def flatten(self):
        """Ctrl+Shift+F 扁平化: each selected shape, text or boolean group becomes a 路徑 layer of what it draws now - in its place
        among the layers (inside its group too), with its name, mask, effects, blend and opacity - one undo step."""
        import copy

        from kiasecut import render
        s, pv = self.session, self.preview
        ids = set(s.selected_ids)
        lvl = s.level()
        W, H, fps = lvl["width"], lvl["height"], s.root["fps"]
        todo = []
        for b in reversed(pv.visible_boxes()):
            c = b.clip
            if c["id"] not in ids:
                continue
            if project.is_group(c) and (c.get("matte") or {}).get("boolean"):
                t = min(max(s.frame_us - c["start_us"], 0), c["duration_us"])
                got = render.boolean_path(render.group_content(c, W, H), project.source_time(c, t), W, H, fps)
                got = got and (render.clip_world(c, t, W, H).map(got[0].translated(-W / 2, -H / 2)), got[1])
            elif getattr(b, "group", False):
                continue
            else:
                got = self._outline_of(b)
            paths = pentool.paths_of_qpath(got[0]) if got else None
            if not paths:
                continue
            p, centre = assets.path_params(paths, got[1])
            todo.append((c["id"], p, centre, assets.store(document.media_dir(), p)))
        if not todo:
            self.toast(tr("扁平化：選形狀、文字或布林運算群組"))
            return

        def fn(lvl):
            made = []
            for cid, p, (cx, cy), path in todo:
                t, old = edit.find(lvl, cid)
                at = t["clips"].index(old)
                c = library.clip_from(assets.item(p, path), old["start_us"])
                c["asset"] = p
                for k in ("mask", "effects", "start_us", "duration_us", "name", "blend"):
                    if old.get(k) is not None:
                        c[k] = copy.deepcopy(old[k])
                tf = c.setdefault("transform", {})
                tf["x"], tf["y"] = round((cx - W / 2) / (W / 2), 5), round((H / 2 - cy) / (H / 2), 5)
                if (old.get("transform") or {}).get("opacity") is not None:
                    tf["opacity"] = old["transform"]["opacity"]
                edit.delete_many(lvl, [cid])
                t["clips"].insert(min(at, len(t["clips"])), c)
                if not any(t is x for x in project.all_tracks(lvl["tracks"])):
                    raise edit.EditError("the layer's track went with it")
                made.append(c)
            return made
        made = s.apply("扁平化", fn)
        if made:
            s.select({c["id"] for c in made}, made[-1]["id"])

    def artboard_action(self, action):
        """刪除 / 複製 / 上移 / 下移 of the picked artboard."""
        s = self.session
        picked = s.picked_boards()
        if action == "delete":
            if len(picked) > 1:
                if len(picked) >= len(s.boards()):
                    self.toast(tr("頁面至少要有一個畫板"))
                s.delete_artboards(picked)
            elif not s.delete_artboard():
                self.toast(tr("頁面至少要有一個畫板"))
        elif action == "copy":
            self.duplicate_boards(picked or [s.kid])
        else:
            order = list(reversed(s.boards()))                   # (top first)
            i = order.index(s.kid)
            j = i + (-1 if action == "up" else 1)
            if 0 <= j < len(order):
                order[i], order[j] = order[j], order[i]
                s.order_artboards(order)

    def new_artboard(self, size):
        """An artboard of size (width, height) where it covers no other (the page's first: in the middle of what is seen),
        picked and in view."""
        at = None
        if not self.session.boards():
            cx, cy = self.canvas.to_page(self.visible_rect().center())
            at = (round(cx - size[0] / 2), round(cy - size[1] / 2))
        kid = self.session.add_artboard(size, at)
        if kid:
            if self.tool == "artboard":
                self.set_tool("select")
            r = self.canvas.board_rect(kid)
            if not self.visible_rect().contains(r):
                self.fit_all()
        return kid

    def boolean(self, op, name):
        """MainWindow.path_boolean, copied: a selected boolean group changes its operation, two or more shapes become one."""
        s = self.session
        clips = s.selected_clips()
        done = [c for c in clips if project.is_group(c) and (c.get("matte") or {}).get("boolean")]
        if done and len(done) == len(clips):
            s.apply("路徑運算", lambda lvl: [edit.set_group_boolean(lvl, g["id"], op) for g in done])
            return
        ids = [c["id"] for c in clips if project.boolean_operand(c)]
        if len(ids) < 2:
            self.toast(tr("路徑運算：先選兩個以上的形狀或文字（Ctrl+點）"))
            return

        def fn(root, lvl):
            g = edit.make_group(root, lvl, ids)
            edit.set_group_boolean(lvl, g["id"], op)
            g["name"] = tr("路徑運算：{name}").format(name=tr(name))
            return g
        g = s.apply_root("路徑運算", fn)
        if g:
            s.select({g["id"]}, g["id"])

    def add_layer(self, label, at, make):
        """A new layer, one undo step, on the artboard page point at is on (outside them all: the pasteboard, made when the
        page has none; at None: the open level, in its middle): make(level, x, y) gives it, (x, y) that point in the
        level's px. Its level is open then, the layer picked."""
        s = self.session
        pid, kid = s.page["id"], s.kid
        if at is not None:
            kid = document.artboard_at(s.root, s.page, *at)

        def fn(root):
            pg = next(g for g in document.pages(root) if g["id"] == pid)
            home = document.pasteboard(root, pg) if kid is None else kid
            lvl = root["compounds"][home]
            ox, oy = document.origin(root, home)
            c = make(lvl, *((at[0] - ox, at[1] - oy) if at is not None else (lvl["width"] / 2, lvl["height"] / 2)))
            edit.flatten_static(lvl, root["fps"])
            s._moved_to = home
            return c
        c = s.root_edit(label, fn)
        if c:
            s.select({c["id"]}, c["id"])
        return c

    def on_page(self, x, y):
        """Canvas point (x, y) of the open level as a point of the page."""
        ox, oy = self.session.origin()
        return x + ox, y + oy

    def add_shape(self, key, rect=None):
        """A shape layer (MainWindow.on_shape_drawn / place_asset glue: an asset's SVG stored, placed, given its parameters),
        on the artboard (or the pasteboard) its middle is on."""
        def make(level, x, y):
            W, H = level["width"], level["height"]
            p = options.shape_style(assets.make(assets.get(key), options.get("shape_fill"), "#000000", W, H))    # (偏好設定 > 新圖層)
            if rect is not None:
                p.update(w=max(1, round(rect.width())), h=max(1, round(rect.height())))
            c = library.place_item(level, assets.item(p, assets.store(document.media_dir(), p)), None, 0)
            c["asset"] = p
            if rect is not None:
                c["transform"]["x"] = round((x - W / 2) / (W / 2), 5)
                c["transform"]["y"] = round((H / 2 - y) / (H / 2), 5)
            return c
        return self.add_layer("加入形狀", self.on_page(rect.center().x(), rect.center().y()) if rect is not None else None, make)

    def add_text(self, at=None):
        """A text layer (at: canvas px of the open level where the text tool was clicked), then back to 選取."""
        def make(level, x, y):
            W, H = level["width"], level["height"]
            c = edit.add_text(level, 0, "Text", style=options.text_style(H))    # (偏好設定 > 新圖層: font, colour, size)
            if at is not None:
                c["transform"]["x"] = round((x - W / 2) / (W / 2), 5)
                c["transform"]["y"] = round((H / 2 - y) / (H / 2), 5)
            return c
        c = self.add_layer("加入文字", self.on_page(*at) if at is not None else None, make)
        if self.tool == "text":
            self.set_tool("select")
        return c

    def add_effect(self, ref):
        clips = self.session.selected_clips()
        if clips:
            self.session.apply("加入效果", edit.add_effect, clips[0]["id"], ref)

    def edit_path(self):
        if not self.preview.pen_edit():
            self.toast(tr("編輯路徑：這個形狀還不能直接改點（要先轉成路徑）"))

    def on_pen_finished(self, parts, name="鋼筆"):
        """A path drawn with the pen: a 路徑 layer (MainWindow.add_path_clips, copied), on the artboard its middle is on."""
        p, (cx, cy) = assets.path_params(parts, options.get("shape_fill"))
        options.shape_style(p)

        def make(level, x, y):
            W, H = level["width"], level["height"]
            c = library.place_item(level, assets.item(p, assets.store(document.media_dir(), p)), None, 0)
            c["asset"] = p
            c["transform"]["x"], c["transform"]["y"] = (x - W / 2) / (W / 2), (H / 2 - y) / (H / 2)
            return c
        return self.add_layer(name, self.on_page(cx, cy), make)

    def on_pen_finished_in(self, parts, gid, name="鋼筆"):
        """A path drawn in an entered group (the pen's or the pencil's): a 路徑 layer in that group, its parts in the group's canvas."""
        p, (cx, cy) = assets.path_params(parts, options.get("shape_fill"))
        options.shape_style(p)

        def make(level, _x, _y):
            W, H = level["width"], level["height"]
            try:
                holder = edit.find(level, gid)[1]
            except edit.EditError:
                return None
            c = library.place_item(holder, assets.item(p, assets.store(document.media_dir(), p)), None, 0)
            c["asset"] = p
            c["transform"]["x"], c["transform"]["y"] = round((cx - W / 2) / (W / 2), 5), round((H / 2 - cy) / (H / 2), 5)
            return c
        return self.add_layer(name, None, make)

    def export_png(self, path, k=1):
        v = self.session.view()
        was = gpu.enabled
        gpu.enabled = False
        try:
            from kiasecut import render
            render.Renderer().render(v, 0, v["width"] * k, v["height"] * k, alpha=True).save(path)
        finally:
            gpu.enabled = was

    # -- effects: KiaseCut's 效果 panel in the 效果 card (MainWindow's ef.* connections, cut down) ----------------------
    def _wire_effects(self, ef):
        s = lambda: self.session                                   # noqa: E731  (the tab in front)

        from .props import ARTBOARD, on_board

        def each(label, ids, fn):
            def run(lvl):
                for cid in ids:
                    try:
                        on_board(lvl, fn) if cid == ARTBOARD else fn(lvl, cid)     # (the artboard's own effects)
                    except edit.EditError:
                        pass                                  # (a clip of the selection without that effect)
            s().apply(label, run)
        ef.addRequested.connect(lambda ids, ref: each("新增效果", ids, lambda lvl, cid: edit.put_effect(lvl, cid, ref)))
        ef.removeRequested.connect(lambda ids, eid: each("移除效果", ids, lambda lvl, cid: edit.remove_effect(lvl, cid, eid)))
        ef.enabledChosen.connect(lambda ids, eid, on: each("啟用效果" if on else "停用效果", ids,
                                                           lambda lvl, cid: edit.set_effect_enabled(lvl, cid, eid, on)))
        ef.moveRequested.connect(lambda ids, eid, d: each("調整效果順序", ids, lambda lvl, cid: edit.move_effect(lvl, cid, eid, d)))
        ef.overscanChosen.connect(lambda ids, eid, v: each("延伸範圍", ids, lambda lvl, cid: edit.set_effect_overscan(lvl, cid, eid, v)))
        ef.maskKindChosen.connect(lambda ids, eid, kind: each("效果範圍", ids, lambda lvl, cid: edit.set_effect_mask(lvl, cid, eid, kind, 0)))
        ef.maskInvertChosen.connect(lambda ids, eid, on: each("反轉效果範圍", ids,
                                                              lambda lvl, cid: edit.set_effect_mask_invert(lvl, cid, eid, on, 0)))
        ef.sourceKindChosen.connect(lambda ids, eid, name, kind: each("效果來源", ids,
                                                                      lambda lvl, cid: edit.set_effect_source(lvl, cid, eid, name, kind)))
        ef.shapeChosen.connect(lambda ids, eid, nid, shape, col: each("形狀", ids,
                                                                      lambda lvl, cid: edit.set_effect_shape(lvl, cid, eid, nid, shape, col)))
        ef.paramEdited.connect(lambda ids, group, key, value: each("調整效果", ids,
                                                                   lambda lvl, cid: edit.set_param(lvl, cid, group, key, value, 0)))
        ef.keyToggled.connect(lambda *_a: self.toast(tr("KiaseDesign 是靜態的：沒有關鍵幀")))
        ef.liveEdited.connect(lambda ids, group, key, value: ids and ids[0] != ARTBOARD and s().set_live((ids[0], group, {key: value})))
        ef.liveCancelled.connect(lambda: s().set_live(None))
        ef.backdropChosen.connect(self.on_backdrop)
        ef.nodesRequested.connect(self.open_nodes)

    def on_backdrop(self, ids, on, hide):
        """套用至背景 / 隱藏本體 (MainWindow.on_backdrop_chosen): edit.set_backdrop on the picture layers of ids."""
        s = self.session
        ids = [cid for cid in ids if (s.clip(cid) or {}).get("type") != "filter"]
        label = tr("套用至背景") if on else tr("取消套用至背景") if on is not None else tr("隱藏本體")
        s.apply(label, lambda lvl: [edit.set_backdrop(lvl, cid, on, hide) for cid in ids])

    # -- 匯出 / colour variables ---------------------------------------------------------------------------
    def export_targets(self, every=False):
        """[(name, view, crop rect in canvas px or None, clip or None, the artboard's level or None)]: each selected layer
        alone, or the artboard that is open (on the pasteboard: the page's first); every: each artboard of the page. What
        lies on the pasteboard is never one of them. Two of a name: the later ones get -2, -3 ..."""
        s = self.session
        root = s.root
        comps = root["compounds"]
        clips = [] if every else s.selected_clips()
        out, names = [], {}

        def named(name):
            n = names[name] = names.get(name, 0) + 1
            return name if n == 1 else f"{name}-{n}"
        picked = None if every else self.picked_slice()
        if every == "slices" or picked is not None:          # (切圖: the part of its artboard, on the artboard's fill)
            for kid, sl in ([picked] if picked is not None else document.slices_of_page(root, s.page)):
                out.append((named(sl.get("name") or sl["id"]), document.artboard_view(root, kid),
                            QRectF(sl["x"], sl["y"], sl["w"], sl["h"]), None, comps[kid]))
            return out
        if not clips:
            boards = s.boards()
            for kid in (boards if every else [s.kid if s.kid in boards else boards[0]] if boards else []):
                out.append((named(comps[kid].get("name") or "artboard"), document.artboard_view(root, kid), None, None, comps[kid]))
            return out
        lvl = s.level()
        base = {"width": lvl["width"], "height": lvl["height"], "fps": root["fps"], "duration_us": 1, "compounds": comps}
        for c in clips:
            tracks = _alone(lvl["tracks"], c)                    # (in its groups, as it is placed: the rest hidden)
            if tracks is None:
                continue
            b = self.design.box_of(c)
            pts = b.corners() if hasattr(b, "corners") else []
            if pts:
                xs, ys = [p.x() for p in pts], [p.y() for p in pts]
                crop = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
            else:
                crop = QRectF(b.cx - b.w / 2, b.cy - b.h / 2, b.w, b.h)
            out.append((named(c.get("name") or c["id"]), dict(base, tracks=tracks), crop, c, None))
        return out

    def _vector_plan(self, c, board, dpi, draw=True):
        """(vectorout.Plan, crop) of an export target: an artboard (on its fill) or one layer of the open level."""
        from . import vectorout
        s = self.session
        if board is not None:
            return vectorout.plan(s.root, board, None, s.frame_us, board, dpi, draw), None
        lvl = s.level()
        return vectorout.plan(s.root, dict(lvl, tracks=_alone(lvl["tracks"], c) or []), None, s.frame_us, None, dpi, draw), None

    def ask_rasters(self, rasters):
        """SVG / PDF with layers that cannot stay vectors: they are listed (a double-click picks one and stops), with the dpi
        they are drawn at. The dpi, or None (not exported)."""
        from .rasterdialog import RasterDialog
        dlg = RasterDialog(rasters, self)
        dlg.picked.connect(lambda cid: self.pick_layer(cid))
        return dlg.dpi() if dlg.exec() else None

    def pick_layer(self, cid):
        """Select layer cid wherever it is on the page (its level opened)."""
        s = self.session
        kid = document.level_of(s.root, s.page, cid)
        if kid:
            s.set_level(kid)
            s.select({cid}, cid)

    def ask_overwrite(self, paths):
        """Whether files that are there already (paths) are replaced by the export."""
        names = "\n".join("・" + os.path.basename(p) for p in paths[:8]) + ("\n…" if len(paths) > 8 else "")
        box = QMessageBox(QMessageBox.Question, "KiaseDesign", tr("這些檔案已經存在，要取代嗎？") + "\n\n" + names, parent=self)
        yes = box.addButton(tr("取代"), QMessageBox.AcceptRole)
        box.addButton(tr("取消"), QMessageBox.RejectRole)
        box.setDefaultButton(yes)
        box.setStyleSheet("QPushButton { border-radius: 0; }")
        box.exec()
        return box.clickedButton() is yes

    def export_files(self, folder, rows, every=False, failed=None):
        """Every target (export_targets) in every row's scale / suffix / format into folder; the paths written. SVG and PDF
        stay vectors (vectorout: the layers that cannot are pictures - asked about first, ask_rasters: None stops it). An
        artboard is on its own fill; a see-through one is a see-through PNG / WEBP (a JPG has no see-through: white).
        Names a file cannot have (a "/" in a layer's name...) are made fit; two rows making one file get -2, -3...; files
        there already are asked about first (ask_overwrite: no stops it). failed: a list given what could not be written
        (its name and why) - the others are written all the same."""
        from kiasecut import render

        from . import vectorout
        written = []
        failed = [] if failed is None else failed
        targets = self.export_targets(every)
        jobs, taken = [], set()
        for target in targets:
            for r in rows:
                fmt = r["format"].lower()
                stem = _file_name(f"{target[0]}{r['suffix']}")
                path, n = os.path.join(folder, f"{stem}.{fmt}"), 2
                while os.path.normcase(path) in taken:
                    path, n = os.path.join(folder, f"{stem}-{n}.{fmt}"), n + 1
                taken.add(os.path.normcase(path))
                jobs.append((target, r, fmt, path))
        there = [p for *_x, p in jobs if os.path.exists(p)]
        if there and not self.ask_overwrite(there):
            return written
        dpi = 144
        if any(r["format"].lower() in ("svg", "pdf") for r in rows):
            rasters = [x for _n, _v, _crop, c, board in targets for x in self._vector_plan(c, board, 0, draw=False)[0].rasters]
            if rasters:
                dpi = self.ask_rasters(rasters)
                if dpi is None:
                    return written
        plans = {}
        for (name, view, crop, c, board), r, fmt, path in jobs:
            if fmt in ("svg", "pdf"):
                key = id(c) if board is None else id(board)
                try:
                    if key not in plans:
                        plans[key] = self._vector_plan(c, board, dpi)[0]
                    (vectorout.write_svg if fmt == "svg" else vectorout.write_pdf)(path, plans[key], crop)
                except OSError as exc:
                    failed.append((os.path.basename(path), exc.strerror or str(exc)))
                    continue
                written.append(path)
                continue
            k = float(r["scale"])
            if view["width"] * k * view["height"] * k > EXPORT_PX or max(view["width"], view["height"]) * k > 16384:
                failed.append((os.path.basename(path), tr("太大")))
                continue
            was = gpu.enabled
            gpu.enabled = False
            try:
                img = render.Renderer().render(view, 0, round(view["width"] * k), round(view["height"] * k), alpha=True)
            finally:
                gpu.enabled = was
            if board is not None:
                from . import boardpaint
                img = boardpaint.picture(board, img)
            if fmt == "jpg":
                from PySide6.QtGui import QImage
                under = QImage(img.size(), QImage.Format_ARGB32_Premultiplied)
                under.fill(Qt.white)
                p = QPainter(under)
                p.drawImage(0, 0, img)
                p.end()
                img = under
            if crop is not None:
                img = img.copy(round(crop.x() * k), round(crop.y() * k), max(1, round(crop.width() * k)),
                               max(1, round(crop.height() * k)))
            if img.save(path):
                written.append(path)
            else:
                failed.append((os.path.basename(path), tr("無法寫入")))
        return written

    def export_selected(self, rows, every=False):
        from PySide6.QtWidgets import QFileDialog
        folder = QFileDialog.getExistingDirectory(self, tr("匯出到"), options.export_folder())    # (偏好設定 > 儲存與匯出)
        if folder:
            options.exported_to(folder)
            failed = []
            done = self.export_files(folder, rows, every, failed)
            if failed:
                self.warn(tr("已匯出 {n} 個檔案，{m} 個沒有匯出。").format(n=len(done), m=len(failed)),
                          "\n".join(f"{name}：{why}" for name, why in failed))
            else:
                self.toast(tr("已匯出 {n} 個檔案").format(n=len(done)))

    def add_colour_variable(self, col):
        """建立顏色變數: a colour of the 全局參數架 (KiaseCut's global parameters, the nearest thing to Lunacy's variables). Its
        name must be an expression name (letters, digits, _): color1, color2 ... (WALLS.md #16)."""
        rgba = [round(x, 4) for x in col.getRgbF()]
        from kiasecut import rack
        n = 1
        while rack.by_name(self.session.root, f"color{n}") is not None:
            n += 1
        name = f"color{n}"
        made = self.session.apply_root(tr("建立顏色變數"), lambda root, _lvl: edit.add_rack_param(root, name, rgba, "color"))
        self.toast(tr("已建立顏色變數 {name}（全局參數架）").format(name=name) if made else tr("無法建立顏色變數"))
        return made

    def pick(self, name):
        """Select the layer called name (for the screenshots and tests)."""
        s = self.session
        comps = s.root["compounds"]
        for kid in [s.kid] + [k for k in s.levels() if k != s.kid]:       # (the open level first, then the page's others)
            c = next((c for c in project.walk_clips(comps[kid]["tracks"]) if c.get("name") == name), None)
            if c is not None:
                s.set_level(kid)
                s.select({c["id"]}, c["id"])
                return c
        s.select(set(), None)
        return None


