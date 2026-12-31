"""Main window (Jianying-like): media library, preview, inspector, timeline.

Editing can happen on the main timeline or inside a compound clip (double-click it);
`path_ids` is the chain of compound clips that are open. Its first entry can instead be
"cmp:<compound id>": that compound opened by itself, from the compound list, so one that no
clip shows (a _thumbnail, a mask's) can be edited too. Every edit runs through one undo
history on the whole project, applied to whichever level is open.

The window's methods are in several files, one for each part of the program; each is a base class of MainWindow with no state of its
own (what they all keep is made in MainWindow.__init__):

    window_project      the project as a file          window_media        media and the Media folder
    window_library      the user's Library             window_compounds    compounds, components, groups
    window_layers       the layers panel               window_paths        drawn paths and shapes
    window_nodes        effects, VFX Nodes, nodes      window_numbers      rack, expressions, LFOs, links
    window_keys         keyframes                      window_masks        masks
    window_sound        sound and beats                window_text         fonts, text styles, subtitles
    window_transitions  transitions                    window_play         playing, timebase, preview size
    window_export       export                         window_layouts      layouts
    window_settings     folders and caches             window_common       what several of them use

Here: the window itself, its menus and tabs, the open level, undo, and the editing commands. A test that replaces a name a method
reads (mock.patch) has to do it in the file the method is in.
"""
import atexit
import copy
import hashlib
import json
import shiboken6
import math
import os
import pickle
import shutil
import subprocess
import sys
import time
import weakref

from PySide6.QtCore import (QEvent, QFileSystemWatcher, QMimeData, QObject, QPointF, QRect, QSettings, QSize, QStandardPaths, Qt, QProcess,
                            QProcessEnvironment, QThread, QTimer, QUrl, Signal, Slot)
from PySide6.QtGui import QAction, QColor, QCursor, QDesktopServices, QDrag, QGuiApplication, QIcon
from PySide6.QtWidgets import (QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QFileDialog, QGraphicsView,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenuBar, QPlainTextEdit, QMessageBox,
                               QProgressDialog, QSpinBox, QMenu, QToolButton, QPushButton, QScrollArea, QSizePolicy, QSlider, QSplitter, QStackedWidget,
                               QTabBar, QTextEdit, QToolBar, QVBoxLayout, QWidget)

from .. import (androidfs, assets, build, soundmeter, camera, components, curves, edit, fonts, fx, gpu, i18n, layoutrun, layouts, library, parenting, prewarm, project,
                recovery, mapping, nodegraph, rack, relink, render, textlayout, textvars, thumbnail, toolsdata, userlib, viz, waveform, workspace)
from .. import features, keysets, liveedit, mousemap, shortcuts, theme, transitions
from ..session import OPEN_PREFIX, Session, container_of, is_static_level, level_view, open_kid_of, walk_path  # noqa: F401  (re-exported)
from ..i18n import N_, tr
from .. import interchange
from ..importers import kdesign, svg as svgfile
from .clip_sound import ClipSound, EffectsHost
from .assets_panel import AssetsPanel
from .autosub_control import AutoSubtitles
from . import colorpick, winmenu
from .toolbarscroll import ToolbarScroll
from .colorpick import pick_color
from . import ask as questions
from .compounds import CompoundPanel
from .docks import Dock, Panels
from .drops import PendingDrops
from .curve_editor import CurveEditor
from .keysheet import KeySheet
from .scopes_panel import ScopesPanel
from .. import scopes
from .group_pivot_control import GroupPivotControl
from .group_sound_control import GroupSoundControl
from .fields_control import FieldsControl
from .layout_control import LayoutControl
from .text_nodes import TextNodes
from .track_control import TrackControl
from .unfinished_copies import UnfinishedCopies
from .uprights import UprightControl
from .recorder import RecordControl, inputs as recorder_inputs
from .track_panel import TrackPanel
from .beat_panel import BeatPanel
from .effects_panel import EffectsPanel
from . import node_editor, node_style
from .. import clipstore, gpuselect, proxies, sharedgl, vfxtree
from . import backtoclip, closedwindows, inputstate, pentool, qtlang, sound_follow, splash, statusbar, systempaste, waitend
from .. import cachelimit, pathfollow, upright
from .. import vector
from .node_editor import NodeEditor
from .export_dialog import ExportDialog
from .inspector import Inspector
from .library import LibraryPanel
from .library_move import LibraryMove
from .layers import LayerPanel
from .page_rules import PageRules, Refused
from .path_vfx import PathVfx
from .latefill import LateFill
from .layervideos import LayerVideos
from .toolstrip import ToolStrip
from .params import ParamList
from .player import PLAY_SCALES, RATES, Player
from .project_dialogs import ProjectInfoDialog, default_format
from .settings_dialog import SettingsDialog
from .stabilize_control import Stabilizing
from .subtitle_panel import SubtitlePanel
from .subtitle_list import SubtitleList
from .userlib_panel import UserLibraryPanel
from .browsers import LazyPage, MinePage, SourceBrowser
from .vfx_panel import VfxPanel
from .vfxnodes import VfxNodePanel
from .window_common import BLANK_PREFIX, many, OVERFLOW, RETOUCH, same_group
from .window_nodes import NodesWindow
from .window_compounds import CompoundsWindow
from .window_layers import LayersWindow
from .window_paths import PathsWindow
from .window_media import MediaWindow
from .window_library import LibraryWindow
from .window_numbers import NumbersWindow
from .window_keys import KeysWindow
from .window_project import ProjectWindow
from .window_export import ExportWindow
from .window_sound import SoundWindow
from .window_text import TextWindow
from .window_transitions import TransitionsWindow
from .window_layouts import LayoutsWindow
from .window_masks import MasksWindow
from .window_settings import SettingsWindow
from .window_play import PlayWindow
from . import (androidbar, androidfiles, appevents, matting_dialog, glcurrent, dialogframe, escapekey, fontkeep, habits, icons, inertia, inplace, lfodialog,
               look, mapdialog, menuanim, menubartap, menudebug, middledrag, mousebind, previewlock, sashtouch, softdrag, softkeyboard, symbolfont, touch,
               typecaret, wheelkeys)
from .livesync import LiveSync
from .soundrec import SoundAuto
from .rack_panel import RackPanel
from .steadylabel import SteadyLabel
from .meter import MeterPanel
from .screentick import ScreenTimer
from .meter_worker import MeterWorker
from .motion_trail import MotionTrail
from .pentool import PenBar
from .preview import GL_DEFAULT as PREVIEW_GL_DEFAULT, Preview
from .preview import base_size as preview_base_size
from .timebase import button_text
from .timeline import GL_DEFAULT as TIMELINE_GL_DEFAULT, MEDIA_MIME, US, Timeline, timebase_of
from .menukeys import Menu, keyed


APP_NAME = "kiasecut"                # (the packaged program's own name: its data folder is the same one)
MOVED_DATA = ("matting", "whisper")  # the folders of downloaded models: taken along from the data folder used before


def adopt_data(old, new, names=MOVED_DATA):
    """Move the models downloaded into the data folder `old` to `new` (those not there yet); the names moved."""
    moved = []
    if not old or not new or os.path.normcase(os.path.abspath(old)) == os.path.normcase(os.path.abspath(new)):
        return moved
    for name in names:
        src, dst = os.path.join(old, name), os.path.join(new, name)
        if os.path.isdir(src) and not os.path.exists(dst):
            try:
                os.makedirs(new, exist_ok=True)
                shutil.move(src, dst)
                moved.append(name)
            except OSError:                            # (in use, or not ours to move: they are downloaded again when asked for)
                pass
    return moved


def name_application(app):
    """Give the application its name. Without one Qt names the data folder after the program that runs it: started from
    source that is Python's (%APPDATA%\\python, ~/.local/share/python), the packaged program's is kiasecut - two folders
    on one computer, each with its own downloaded models (AI 去背, 自動字幕: hundreds of MB), font list and pasted pictures.
    The models already in the folder used until now are moved to the named one."""
    old = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
    app.setApplicationName(APP_NAME)
    adopt_data(old, QStandardPaths.writableLocation(QStandardPaths.AppDataLocation))


def _end_threads(ref):
    """The program is ending and this window was never closed for good (closeEvent with no project): a quit that did not
    pass there, or a test's window. Its threads are let to end first - Qt stops the whole program (on Windows with
    0xC0000409, as a crash) when a QThread that still runs is destroyed, and the font list read at start takes a few
    seconds on Windows."""
    win = ref()
    if win is None or not shiboken6.isValid(win) or win.closing:
        return
    win.closing = True                                   # (the font reading stops at this)
    try:
        win.player.shutdown()
        for th, _task in list(win.tasks):
            th.quit()
            th.wait(8000)
    except RuntimeError:                                 # (a part of it is gone already)
        pass


class Task(QObject):
    """Run a blocking function in a thread; report finished(result) or failed(message)."""
    finished = Signal(object)
    failed = Signal(str)
    progress = Signal(float)

    def __init__(self, fn, what):
        super().__init__()
        self.fn, self.what = fn, what

    @Slot()
    def run(self):
        try:
            self.finished.emit(self.fn(self.progress.emit))
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


QUALITIES = (("1×", 1.0), ("1/2×", 0.5), ("1/4×", 0.25), (N_("自動"), None))       # 預覽畫質
PLAYING_PROPS_MS = 100         # while playing, the selection's panels show its values this often
COMPILE_GRACE = 1.5           # seconds after the shaders window opened from which a picture that compiled nothing closes it


class TimelineTabs(QTabBar):
    """Timeline tabs; dragging a tab onto the timeline nests that timeline (as in Resolve).
    A tab opens when the button is let go over it, not when it is pressed, so a tab can be
    dragged down without the timeline below changing first. A compound (or timeline) dragged
    from the compound list onto the tabs opens in a tab of its own (tabRequested)."""
    tabRequested = Signal(str)                     # compound or timeline id dropped on the tabs

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)

    def _dropped_id(self, e):
        md = e.mimeData()
        if not md.hasFormat(MEDIA_MIME):
            return None
        first = bytes(md.data(MEDIA_MIME)).decode("utf-8", "replace").split(",")[0]
        return first[len("cmp:"):] if first.startswith("cmp:") else None

    def dragEnterEvent(self, e):
        if self._dropped_id(e) and e.source() is not self:
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        self.dragEnterEvent(e)

    def dropEvent(self, e):
        kid = self._dropped_id(e)
        if kid:
            e.acceptProposedAction()
            self.tabRequested.emit(kid)

    def mousePressEvent(self, e):
        self._press = (e.position(), self.tabAt(e.position().toPoint())) if e.button() == Qt.LeftButton else None
        if self._press and self._press[1] >= 0:
            e.accept()                                     # (QTabBar would switch right away)
            return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        press = getattr(self, "_press", None)
        self._press = None
        if press and press[1] >= 0 and e.button() == Qt.LeftButton:
            if self.tabAt(e.position().toPoint()) == press[1]:
                self.setCurrentIndex(press[1])
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def mouseMoveEvent(self, e):
        press = getattr(self, "_press", None)
        if press and press[1] >= 0 and (e.buttons() & Qt.LeftButton) and                 (e.position() - press[0]).manhattanLength() > QApplication.startDragDistance() * 2:
            self._press = None
            md = QMimeData()
            md.setData(MEDIA_MIME, f"cmp:{self.tabData(press[1])}".encode())
            drag = QDrag(self)
            drag.setMimeData(md)
            softdrag.exec_drag(drag, Qt.CopyAction)
            return
        super().mouseMoveEvent(e)


class Slider(QSlider):
    """A slider the mouse wheel does not move (the wheel scrolls what is under it)."""

    def wheelEvent(self, e):
        e.ignore()


def edit_rate(proj):
    """The editor's frames per second (時間線精度, saved with the view): the project's frame
    rate unless the user picked another."""
    v = proj.get("view") if isinstance(proj.get("view"), dict) else {}
    try:
        r = float(v.get("edit_fps") or 0)
    except (TypeError, ValueError):
        r = 0
    return r if 1 <= r <= 1000 else proj["fps"]


LAYER_THUMB_WAIT_MS = 200


LINKED = ("scale", "scale_y") + project.CORNERS          # keep a ratio (or are one): worked out from what the project has, not from a drag


class MainWindow(NodesWindow, CompoundsWindow, LayersWindow, PathsWindow, MediaWindow, LibraryWindow, NumbersWindow,
                 KeysWindow, ProjectWindow, ExportWindow, SoundWindow, TextWindow, TransitionsWindow, LayoutsWindow,
                 MasksWindow, SettingsWindow, PlayWindow, QMainWindow):
    taskCall = Signal(object, object)          # (function, argument): run on the UI thread
    shaderCompile = Signal(str, bool)          # (filter name, finished): a node's shader is being compiled (by the player's thread)
    prewarm = None                             # the shaders compiled ahead (prewarm.py): only in the program itself (run), not in tests
    # the project, its undo history and the open level are the editing session's (kiasecut/session.py)
    proj = property(lambda self: self.session.proj, lambda self, proj: setattr(self.session, "proj", proj))
    history = property(lambda self: self.session.history, lambda self, h: setattr(self.session, "history", h))
    path_ids = property(lambda self: self.session.path_ids, lambda self, path: setattr(self.session, "path_ids", path))
    LAYER_FLAG_UNDO = {("hidden", True): N_("隱藏圖層"), ("hidden", False): N_("取消隱藏"),
                       ("locked", True): N_("鎖定圖層"), ("locked", False): N_("取消鎖定")}
    TRACK_FLAG_UNDO = {("muted", True): N_("靜音軌道"), ("muted", False): N_("取消靜音軌道"),
                       ("solo", True): N_("獨奏軌道"), ("solo", False): N_("取消獨奏軌道"),
                       ("hidden", True): N_("隱藏軌道"), ("hidden", False): N_("取消隱藏軌道"),
                       ("locked", True): N_("鎖定軌道"), ("locked", False): N_("取消鎖定軌道")}
    MATTE_UNDO = {("on", True): N_("群組遮罩"), ("on", False): N_("取消群組遮罩"),
                  ("invert", True): N_("反轉遮罩"), ("invert", False): N_("取消反轉遮罩")}
    GLOBAL_KEYS = ("儲存專案", "復原", "重做", "全螢幕預覽", "離線維基")     # menu items whose keys work everywhere in the program
    PARAM_LABELS = {("transform", "x"): N_("位置"), ("transform", "y"): N_("位置"), ("transform", "lay_x"): N_("相對位置"), ("transform", "lay_y"): N_("相對位置"),
                    ("transform", "scale"): N_("縮放"),
                    ("transform", "scale_y"): N_("縮放"), ("transform", "scale_link"): N_("縮放連動"), ("mask", "size_link"): N_("遮罩大小連動"), ("transform", "radius_link"): N_("圓角關聯"), ("transform", "shadow_on"): N_("陰影"), ("transform", "shadow_color"): N_("陰影顏色"),
                    ("transform", "shadow_opacity"): N_("陰影"), ("transform", "shadow_x"): N_("陰影"), ("transform", "shadow_y"): N_("陰影"), ("transform", "shadow_blur"): N_("陰影"), ("transform", "shadow_spread"): N_("陰影"), ("transform", "flip_h"): N_("水平翻轉"), ("transform", "flip_v"): N_("垂直翻轉"),
                    ("transform", "rotation"): N_("旋轉"), ("transform", "opacity"): N_("不透明度"),
                    ("transform", "z"): N_("3D 位置"), ("transform", "rot_x"): N_("3D 旋轉"), ("transform", "rot_y"): N_("3D 旋轉"), ("camera", "on"): N_("攝影機"),
                    ("light", "power"): N_("燈光強度"), ("light", "color"): N_("燈光顏色"), ("solid", "on"): N_("立體"), ("solid", "advanced"): N_("進階光照"), ("solid", "depth"): N_("立體厚度"), ("solid", "bevel"): N_("立體倒角"), ("solid", "metallic"): N_("金屬度"), ("solid", "roughness"): N_("粗糙度"), ("solid", "surface"): N_("表面圖片"),
                    ("shade", "cast"): N_("投射陰影"), ("shade", "receive"): N_("接收陰影"), ("light", "shadow"): N_("燈光陰影"), ("light", "darkness"): N_("陰影濃度"), ("light", "softness"): N_("陰影柔和"),
                    ("camera", "fov"): N_("攝影機視角"), ("camera", "x"): N_("攝影機位置"), ("camera", "y"): N_("攝影機位置"), ("camera", "z"): N_("攝影機位置"),
                    ("camera", "aperture"): N_("景深"), ("camera", "focus"): N_("景深"), ("camera", "tx"): N_("攝影機目標"), ("camera", "ty"): N_("攝影機目標"), ("camera", "tz"): N_("攝影機目標"),
                    ("transform", "pivot_x"): N_("中心點"), ("transform", "pivot_y"): N_("中心點"),
                    ("transform", "anchor_x"): N_("錨點"), ("transform", "anchor_y"): N_("錨點"),
                    ("clip", "volume"): N_("音量"), ("text", "size"): N_("字號"), ("text", "color"): N_("文字顏色"),
                    ("text", "fill"): N_("文字填充"), ("text", "stroke_on"): N_("文字外框"),
                    ("text", "stroke_color"): N_("外框顏色"), ("text", "stroke"): N_("外框粗細"),
                    ("text", "stroke_align"): N_("外框位置"),
                    ("text", "stroke_dash"): N_("外框線型"), ("text", "stroke_cap"): N_("虛線端點"), ("text", "stroke_join"): N_("外框轉角"), ("text", "stroke_feather"): N_("外框柔邊"), ("text", "borders"): N_("更多外框"),
                    **{("text", k): N_("虛線外框") for k in ("stroke_dash_len", "stroke_dash_gap", "stroke_dash_offset")},
                    ("text", "letter_spacing"): N_("字距"), ("text", "line_spacing"): N_("行距"),
                    ("text", "italic_deg"): N_("斜體"), ("text", "italic_each"): N_("逐行斜"),
                    **{("text", k): N_("文字沿路徑") for k in textlayout.PATH}, ("text", "path_offset"): N_("文字起點"),
                    **{("transform", k): N_("路徑跟隨") for k in ("path_progress", "path_shift", "path_rotate", "path_loop", "path_reverse")}, ("text", "font_path"): N_("字體"), ("text", "align"): N_("對齊"), ("text", "valign"): N_("垂直對齊"),
                    ("text", "box_mode"): N_("文字框"), ("text", "box_w"): N_("文字框"), ("text", "box_h"): N_("文字框"), ("clip", "blend"): N_("混合模式"), ("clip", "static_live"): N_("讀取時間"),
                    ("mask", "kind"): N_("遮罩形狀"), ("mask", "invert"): N_("反轉遮罩")}

    HAS_PAGES = True                     # 剪輯 / 聲音 / 製圖 (a window of layers alone, KiaseLive's, has none: page_rules.py)

    def __init__(self):
        super().__init__()
        theme.load_active(theme.folder_in(self.app_root()), self.settings())     # (主題: the colours in use, before the widgets take any)
        self.resize(1600, 940)
        QTimer.singleShot(6000, self.make_wiki_demos)
        self.session = Session()         # the project, its history, the open level, the selection (session.py)
        self.page_rules = PageRules(self)        # what each page shows of what is open (page_rules.py)
        self.path_vfx = PathVfx(self)            # the VFX Nodes that are 路徑效果 (path_vfx.py)
        self.page_rules.watch_beginnings()       # (before any of them is connected to anything)
        self.sync = LiveSync(self)       # the values being changed right now (livesync.py)
        self.proj = None
        self.history = None
        self._snapshots, self._follows = 0, None        # (preview_view: how many snapshots were made; what it found playing)
        self.path = None
        self.root = None                # the project folder (the folder of the project file)
        self.dirty = False
        self.fs_epoch = 0               # counts changes made to the Media folder from here
        self.ulib = None                # the user's Library (userlib.UserLibrary)
        self.ul_epoch = 0               # counts changes made to the Library folder from here
        self.ul_busy = False
        self.ul_prober = None
        self.fonts = []                 # installed fonts for the text font picker
        self.font_files = None          # the font files that list was made from (fonts.font_files)
        self.font_reading = False       # being read in the background
        self.font_check = None          # 字體對應 waiting for the font list (auto or not), or None
        self.font_dlg = None            # the 字體對應 window while it is open
        self.closing = False
        self.centre_drop = None         # media dropped on the picture of a timeline: (clips before, (x, y), when)
        self.seek_when_loaded = None    # a frame to go to once the player has the project as just edited (after_added)
        self.added_watch = None         # clips are being added and the playhead goes to their end after (加入片段後播放頭): (clips before, when)
        self.layer_drop_at = None       # media dropped on the layer list: (layers above, layers before, when, where, group)
        self.group_drop_at = None       # media dropped on a group's lane: (group, its track, start, clips before, when)
        self.drops = PendingDrops(self)  # (these four, of each level)
        self.autosave_dir = None        # recovery: the autosave folder once this program's session began
        self._autosaved = None          # the project as last autosaved (not written again unchanged)
        self.sync_busy = False
        self.sync_retries = 0
        self._last_tick = time.monotonic()
        self.path_ids = []              # open compound clips, outermost first
        self.tl_views = {}              # playhead / scroll / zoom of each timeline while another is open
        self.level_zoom = {}            # (tab, compound path) -> time scroll / zoom as that level was left
        self._level_key = None          # the level the timeline shows now
        self.clipboard = None           # clips copied with 複製 / 剪下 (edit.copy_clips)
        self.open_tls = None            # timelines with a tab (None: all, until the first tab update)
        self.blank_tab = None           # currently shown blank tab key ("new:...") or None
        self.xml = None                 # truthy once the preview has a project
        self.length = 0
        self.fps = 60.0
        self.pos = 0
        self.playing = False
        self.matte_group = "mask"       # what 編輯區域 on the timeline sets: the mask's t_off, or "fxsrc:..."
        self.follow = True              # the timeline scrolls to the playhead after this seek
        self.tasks = []
        atexit.register(_end_threads, weakref.ref(self))    # (see there)
        self.building = False            # kept for tools: previews no longer build anything
        self.pending_seek = None
        self.fullscreen = None
        self.export_panel = None                         # the ExportProgress of the export going on
        self.gone = set()                                # the project's files that are not there (relink.py)
        self._gone_now = None                            # (project, its missing files) as relink() just found them
        self._rebuilds = 0                               # how many times rebuild() ran
        self._looked = None                              # project_stamp() when rebuild() last looked through the whole project
        self._kept = (None, {})                          # (what the project was, {name: answer}): kept()
        self._relinked = None                            # (what relink() found for the project being opened)
        self.taskCall.connect(self._task_call)
        self.compile_dialog = None
        self.shaderCompile.connect(self.on_shader_compile)
        fx.compile_listeners.append(self._tell_compile)
        self.setAcceptDrops(True)       # files dragged in from the file manager go to the library

        # library | preview | inspector
        splash.step(10, "Loading the panels")
        self.library = LibraryPanel()
        lb = self.library
        lb.importRequested.connect(self.import_media)
        lb.newFolderRequested.connect(self.new_folder)
        lb.renameRequested.connect(self.rename_library)
        lb.deleteRequested.connect(self.delete_library)
        lb.link_only = lambda ids: self.library_link_only(ids)
        lb.moveRequested.connect(self.move_library)
        lb.revealRequested.connect(self.reveal)
        lb.relinkRequested.connect(lambda ident: self.relink_media(item=ident))
        lb.addRequested.connect(lambda iid: self.place_media(iid, *self.add_spot()))
        lb.filesDropped.connect(lambda paths, folder: self.drop_files(paths, folder))
        lb.collectRequested.connect(lambda: self.collect_external(ask=False))

        store = (lambda k, d: self.settings().value(k, d), lambda k, v: self.settings().setValue(k, v))
        self.vfxnodes = VfxNodePanel(store)
        self.vfxnodes.applyRequested.connect(self.apply_vfx_to_selected)
        self.vfxnodes.selectRequested.connect(self.select_vfx_use)
        self.vfxnodes.renameRequested.connect(self.rename_vfx)
        self.vfxnodes.copyRequested.connect(lambda vid: self.apply_root("複製 VFX Node", edit.duplicate_vfx_node, vid))
        self.vfxnodes.deleteRequested.connect(self.delete_vfx)
        self.vfxnodes.libraryRequested.connect(self.save_vfx_to_library)
        self.vfxnodes.importRequested.connect(self.import_vfx_from_library)
        self.vfxnodes.newFolderRequested.connect(self.new_vfx_folder)
        self.vfxnodes.moveRequested.connect(lambda ident, to: self.apply_root("移到資料夾", edit.move_to_vfx_folder, ident, to))
        self.vfxnodes.folderRenameRequested.connect(self.rename_vfx_folder)
        self.vfxnodes.folderDeleteRequested.connect(self.delete_vfx_folder)
        self.compounds = CompoundPanel()
        self.page_rules.page_changed()
        self.compounds.showRequested.connect(self.show_compound)
        self.compounds.openRequested.connect(self.open_compound_path)
        self.compounds.renameRequested.connect(self.rename_compound)
        self.compounds.timelineRequested.connect(self.switch_timeline)
        self.compounds.deleteRequested.connect(self.delete_compound_item)
        self.compounds.newFolderRequested.connect(self.new_compound_folder)
        self.compounds.moveRequested.connect(self.move_compound_item)
        self.compounds.useDeleteRequested.connect(self.delete_use)
        self.compounds.createRequested.connect(self.create_from_panel)
        self.compounds.componentRequested.connect(self.component_kind)
        self.compounds.sizeRequested.connect(self.resize_compound)
        self.compounds.staticRequested.connect(self.compound_to_static)
        self.compounds.entryRequested.connect(self.open_compound_entry)
        self.compounds.tabRequested.connect(self.open_in_tab)
        self.compounds.libraryRequested.connect(self.save_compound_to_library)
        self.compounds.cloneRequested.connect(self.clone_compound_item)
        self.compounds.thumbnailRequested.connect(lambda _kid: self.apply_thumbnail_compound())
        self.compounds.exportRequested.connect(self.export_compound_stills)
        self.compounds.designRequested.connect(self.design_link_action)
        self._design_links = None                      # (designlink.DesignLinks, made once the project holds a .kdesign link)
        self.ulpanel = UserLibraryPanel()
        self.ulpanel.settingsRequested.connect(self.open_settings)
        self.ulpanel.saveShapeRequested.connect(self.save_selected_shape)
        self.ulpanel.newFilterRequested.connect(self.new_filter_file)
        self.ulpanel.saveStyleRequested.connect(self.save_text_style)
        self.ulpanel.saveCompoundRequested.connect(self.save_selected_compound)
        self.ulpanel.savePresetRequested.connect(self.save_effect_preset)
        self.ulpanel.saveSoundRequested.connect(lambda: self.clip_sound.save_preset_here())
        self.ulpanel.docRequested.connect(self.show_filter_doc)
        self.ulpanel.checkRequested.connect(self.check_filters)
        for key, panel in self.ulpanel.panels.items():
            panel.importRequested.connect(lambda folder, k=key: self.ul_import(k, folder))
            panel.newFolderRequested.connect(lambda parent, k=key: self.ul_new_folder(k, parent))
            panel.renameRequested.connect(lambda ident, k=key: self.ul_rename(k, ident))
            panel.deleteRequested.connect(lambda idents, k=key: self.ul_delete(k, idents))
            panel.moveRequested.connect(lambda ident, to, k=key: self.ul_move(k, ident, to))
            panel.revealRequested.connect(lambda ident, k=key: self.ul_reveal(k, ident))
            panel.addRequested.connect(lambda ident: self.place_media(ident, *self.add_spot()))
            panel.filesDropped.connect(lambda paths, folder, k=key: self.ul_drop(k, paths, folder))
            panel.extra_menu = lambda menu, ident, k=key: self.ul_menu(k, menu, ident)
        splash.step(30, "Loading filters and built-in assets")
        self._user_filters = None                       # (the user's filters, for the VFX page when it is made)
        self.vfx_page = LazyPage(self._make_vfx)        # (self.vfx and self.assets make them when first asked for)
        self.assets_page = LazyPage(self._make_assets)
        self.transitions_page = LazyPage(self._make_transitions)     # 轉場: the built-in ones (transition_library.py)
        self.project_transitions_page = LazyPage(self._make_project_transitions)     # 轉場 ▸ 本專案: the project's own
        self.library_transitions_page = LazyPage(self._make_library_transitions)     # 轉場 ▸ 我的 Library: saved in the Library
        # the browser panels by kind (問17): each with 本專案 / 我的 Library / 內建, the Library's categories spread among them
        ul, cats = self.ulpanel.panels, dict(userlib.CATEGORIES)

        def mine(keys):
            return MinePage([(k, (cats[k], ul[k])) for k in keys], self.open_settings)
        self.mine_pages = {"library": mine(("videos", "images", "sounds", "soundpresets")), "assets": mine(("textstyles", "shapes")),
                           "vfx": mine(("filters", "presets")), "compounds": mine(("compounds",))}
        self.browsers = {
            "library": SourceBrowser("library", {"project": self.library, "mine": self.mine_pages["library"]}, store, "project"),
            "assets": SourceBrowser("assets", {"mine": self.mine_pages["assets"], "builtin": self.assets_page}, store, "builtin"),
            "vfx": SourceBrowser("vfx", {"project": self.vfxnodes, "mine": self.mine_pages["vfx"], "builtin": self.vfx_page}, store,
                                 "builtin"),
            "compounds": SourceBrowser("compounds", {"project": self.compounds, "mine": self.mine_pages["compounds"]}, store,
                                       "project"),
            "transitions": SourceBrowser("transitions", {"project": self.project_transitions_page, "mine": self.library_transitions_page,
                                                         "builtin": self.transitions_page}, store, "builtin")}

        splash.step(60, "Building the preview and properties")
        self.preview = Preview()
        # (the boxes round what shows are measured once per project state, time and selection: an edit asked for them three
        #  times - the panels, the handles, the paint - and a level of groups measures everything in them)
        self.preview.boxes_stamp = lambda: (self.project_stamp(), fonts.map_key())
        self.preview.track_digest = lambda tr: None      # (no digest per track kept here: only the whole answer is)
        self.preview.clipPicked.connect(lambda c: self.timeline.select(c))
        self.preview.groupPicked.connect(self.pick_in_group)
        self.preview.selectToolRequested.connect(self.select_tool)
        self.preview.paramsCommitted.connect(self.on_preview_params)
        self.preview.paramsLive.connect(self.live_params)
        self.preview.view3dChanged.connect(self.redraw_3d_view)
        self.preview.sceneCameraEdited.connect(self.on_scene_camera_edited)
        self.preview.follow_progress = self.follow_progress
        self.preview.selectionPicked.connect(lambda ids, primary: self.timeline.set_selection(ids, primary))
        self.preview.movesCommitted.connect(self.on_preview_moves)
        self.preview.guidesCommitted.connect(self.on_guides)
        drawn = self.page_rules.drawn                    # (a path is only begun where it can be put in: may_draw)
        self.preview.may_draw = self.page_rules.drawing_begins
        self.preview.penFinished.connect(drawn(self.on_pen_finished))
        self.preview.penFinishedIn.connect(drawn(lambda paths, gid: self.add_path_clip(paths, "鋼筆路徑", into=gid)))
        self.preview.maskPathDrawn.connect(drawn(lambda cid, paths: self.apply("畫遮罩路徑", lambda lvl: edit.set_mask_path(lvl, cid, paths))))
        self.preview.contextRequested.connect(self.preview_menu)
        self.preview.penToggled.connect(self.on_pen_toggled)
        self.preview.pencilToggled.connect(self.on_pencil_toggled)
        self.preview.pencilFinished.connect(drawn(lambda paths: self.add_path_clip(paths, "鉛筆路徑")))
        self.preview.pencilFinishedIn.connect(drawn(lambda paths, gid: self.add_path_clip(paths, "鉛筆路徑", into=gid)))
        self.preview.shapeDrawn.connect(drawn(self.on_shape_drawn))
        self.preview.movesLive.connect(self.live_moves)
        self.preview.dupLive.connect(self.live_dup)
        self.preview.grabCancelled.connect(lambda: self.cancel_live("preview"))
        self.preview.dupCommitted.connect(self.on_preview_dup)
        self.preview.typingChanged.connect(self.on_typing)
        self.preview.textEdited.connect(lambda cid, words: self.on_text_edited([cid], {"content": words}))
        self.preview.sourceTextEdited.connect(lambda cid, eid, nid, words: self.fx_each(
            "文字", [cid], eid, lambda lvl, c, e: edit.set_effect_text(lvl, c, e, nid, words)))
        self.render_w = {"main": 0, "full": 0, "nodes": 0}       # width each view shows frames at; the player draws the largest
        self._render_w_due = False
        self._render_shrink = QTimer(self, singleShot=True, interval=300)
        self._render_shrink.timeout.connect(self._send_smaller_width)
        self.preview.renderWidth.connect(lambda w: self.set_render_width("main", w))
        self.preview.regionChanged.connect(lambda r: self.player.worker.set_region(r) if hasattr(self, "player") else None)
        self.preview.mediaDropped.connect(self.preview_drop)
        self.preview.replaceDropped.connect(self.replace_source)

        self.inspector = Inspector()
        ins = self.inspector
        ins.pivot_units = self.pivot_units
        ins.scene_check = self.in_scene
        ins.textEdited.connect(self.on_text_edited)
        ins.typingChanged.connect(self.on_typing)
        ins.paramEdited.connect(self.on_param_edited)
        ins.parentChosen.connect(self.bind_clips)
        ins.picture_of = self.dropped_picture
        ins.component_of = self.open_component
        ins.paramBindRequested.connect(self.layer_param_bind)
        ins.paramUnbindRequested.connect(self.unbind_params)
        ins.exprRequested.connect(self.ask_prop_expr)
        ins.menu_extender = self.number_menu
        ins.obsPicked.connect(lambda ids, what: self.apply_each("換 OBS 來源", lambda lvl, cid: edit.set_obs(lvl, cid, what), ids))
        ins.vizEdited.connect(lambda ids, fields: self.apply_each("Audio Visualizer", lambda lvl, cid: edit.set_viz(lvl, cid, **fields), ids,
                                                                   merge=("viz", tuple(ids), tuple(sorted(fields)))))
        ins.exprChosen.connect(lambda ids, prop, text: self.set_prop_exprs("綁定全局參數", ids, prop, text))
        ins.rack_names = lambda: [p["name"] for p in rack.params(self.proj)] if self.proj else []
        ins.exprCleared.connect(lambda ids, prop: self.set_prop_exprs("清除表達式", ids, prop, ""))
        ins.keyToggled.connect(self.on_key_toggled)
        ins.easingChosen.connect(self.on_easing)
        ins.paramReset.connect(lambda ids, pids: self.apply_each(
            "重設元件參數", lambda lvl, cid: edit.reset_params(lvl, cid, pids), ids))
        self.mask_panel = Inspector(part="mask")
        mp = self.mask_panel
        mp.paramEdited.connect(self.on_param_edited)
        mp.menu_extender = self.number_menu
        mp.component_of = self.open_component
        mp.paramBindRequested.connect(self.layer_param_bind)
        mp.picture_of = self.dropped_picture
        mp.keyToggled.connect(self.on_key_toggled)
        mp.easingChosen.connect(self.on_easing)
        mp.maskKindChosen.connect(self.on_mask_kind)
        ins.canvasChosen.connect(self.on_canvas)
        mp.maskPathEdit.connect(lambda: (mp.set_mask_edit(True), self.preview.pen_edit_mask()))
        mp.maskCutRequested.connect(self.do_ai_cut)
        mp.maskInvertChosen.connect(lambda ids, on: self.apply_each_timed("反轉遮罩", edit.set_mask_invert, ids, on))
        mp.maskEnabledChosen.connect(
            lambda ids, on: self.apply_each_timed("啟用遮罩" if on else "停用遮罩", edit.set_mask_enabled, ids, on))
        mp.maskHairChosen.connect(lambda ids, on: self.apply_each_timed("髮絲", edit.set_mask_hair, ids, on))
        mp.maskCompoundChosen.connect(lambda ids, kid: (self._release_mask_media(ids), self.apply_each(
            "遮罩複合片段", lambda lvl, cid: edit.set_mask_compound(lvl, cid, kid, self.proj["compounds"].get(kid)), ids)))
        mp.maskMatteChosen.connect(lambda ids, matte: self.apply_each_timed(
            "遮罩類型", lambda lvl, cid, t: edit.set_mask_compound(lvl, cid, matte=matte, t=t), ids))
        mp.mattePreviewChosen.connect(lambda _on: self._matte_preview_changed(force=True))
        mp.ghostChosen.connect(self.set_mask_ghost)
        mp.maskImageChosen.connect(self.on_mask_image)
        mp.maskVideoChosen.connect(self.on_mask_video)
        mp.maskMediaPreviewed.connect(self.preview_mask_media)
        mp.maskTrackChosen.connect(lambda ids, tid: self.apply_each(
            "遮罩軌道", lambda lvl, cid: edit.set_mask_track(lvl, cid, tid, self.level_size()), ids))
        mp.matteRegionChosen.connect(lambda _on: self._update_matte_region())
        mp.keyJump.connect(self.jump_key)
        mask_scroll = QScrollArea()
        mask_scroll.setWidget(mp)
        mask_scroll.setWidgetResizable(True)
        ins.keyJump.connect(self.jump_key)
        ins.fontRescanRequested.connect(self.rescan_fonts)
        ins.liveEdited.connect(self.on_live_edit)
        ins.liveCancelled.connect(lambda: self.cancel_live("panel"))
        ins.speedChosen.connect(lambda ids, v: self.apply_each("速度", edit.set_speed, ids, v))
        ins.lengthChosen.connect(lambda ids, us: self.apply_each("目標長度", edit.set_duration_by_speed, ids, us))
        ins.speedCurveChosen.connect(lambda ids, pts: self.apply_each(
            "取消曲線變速" if pts is False else "曲線變速", edit.set_speed_curve, ids, pts))
        ins.frameInterpChosen.connect(lambda ids, mode: self.apply_each("補格", edit.set_frame_interp, ids, mode))
        ins.textVarAction.connect(self.on_text_var)
        ins.textAnimAction.connect(self.on_text_anim)
        ins.keepPitchChosen.connect(lambda ids, on: self.apply_each("保持音高" if on else "取消保持音高",
                                                                    edit.set_keep_pitch, ids, on))
        ins.freezeChosen.connect(self.on_freeze)
        ins.normalizeChosen.connect(lambda ids, v: self.apply_each("標準化" if v is not None else "取消標準化",
                                                                   edit.set_normalize, ids,
                                                                   *(v if isinstance(v, tuple) else (v,))))
        ins.channelsChosen.connect(lambda ids, m: self.apply_each("聲道", edit.set_channels, ids, m))
        ins.shadowKindChosen.connect(lambda ids, kind: self.apply_each_timed(
            "陰影範圍", lambda lvl, cid, t: edit.set_shadow_kind(lvl, cid, kind, t), ids))
        ins.eqChosen.connect(lambda ids, d: self.apply_each_timed("等化器", lambda lvl, cid, t: edit.set_eq(lvl, cid, t=t, **d), ids))
        ins.audioStreamChosen.connect(lambda ids, n: self.apply_each("音軌", edit.set_audio_stream, ids, n))
        ins.groupMatteChosen.connect(lambda ids, fields: self.apply_each_timed(
            "群組遮罩", lambda lvl, cid, t: edit.set_group_matte(lvl, cid, **fields, t=t), ids))
        ins.groupAnchorChosen.connect(lambda ids, on: self.apply_each(
            "中心點跟隨最下層物件", lambda lvl, cid: edit.set_group_anchor(lvl, cid, on), ids))
        ins.throughChosen.connect(lambda ids, on: self.apply_each_timed("效果穿透", edit.set_fx_through, ids, on))
        ins.anchorGridRequested.connect(self.preview.anchor_grid)
        ins.pathFollowChosen.connect(self.on_path_follow)
        ins.lookAtChosen.connect(self.on_look_at)
        ins.alignRequested.connect(lambda how: self.align_or_space("對齊", self.preview.align_moves(how)))
        ins.spacingRequested.connect(lambda gap: self.align_or_space("間距", self.preview.space_moves(gap)))
        mp.liveEdited.connect(self.on_live_edit)
        mp.liveCancelled.connect(lambda: self.cancel_live("panel"))
        scroll = QScrollArea()
        scroll.setWidget(self.inspector)
        scroll.setWidgetResizable(True)
        self.curves = CurveEditor()
        cv = self.curves
        cv.saved_curves = lambda: toolsdata.load_curves(self.app_root())      # (工具 > cubic-bezier 編輯器)
        mapdialog.saved_curves = cv.saved_curves                              # (the 映射 window offers them too)
        mapdialog.save_curve = lambda name, value: toolsdata.save_curves(
            self.app_root(), toolsdata.load_curves(self.app_root()) + [{"name": name, "value": value}])
        lfodialog.my_presets = lambda: toolsdata.load_lfos(self.app_root())
        lfodialog.keep_presets = lambda presets: toolsdata.save_lfos(self.app_root(), presets)
        colorpick.cards = lambda: toolsdata.load_cards(self.app_root())       # (工具 > 調色盤)
        cv.keysChanged.connect(self.on_curve_keys)
        cv.seekRequested.connect(self.seek_clip_time)
        cv.addAtPlayhead.connect(self.add_key_at_playhead)
        cv.keyJump.connect(self.jump_key)
        self.keysheet = KeySheet()                      # 關鍵幀 (keysheet.py): the key sheet, the curve editor behind a button
        ks = self.keysheet
        ks.keysChanged.connect(lambda cid, changes, final: self.on_curve_keys(cid, changes, final, ks))
        ks.speedCurveChanged.connect(lambda cid, pts: self.apply_each("曲線變速", edit.set_speed_curve, [cid], pts))
        ks.seekRequested.connect(self.seek_clip_time)
        ks.addAtPlayhead.connect(self.add_key_at_playhead)
        ks.keyJump.connect(self.jump_key)
        ks.bakeRequested.connect(self.on_bake_expr)
        ks.sheet.menu_extender = self.number_menu
        ks.extrapChanged.connect(lambda cid, g, k, mode: self.on_extrap(cid, g, k, mode, ks))
        ks.editor.saved_curves = cv.saved_curves
        ks.use_store(lambda k, d: self.settings().value(k, d), lambda k, v: self.settings().setValue(k, v))
        curve_scroll = QScrollArea()                # (as the mask panel's: a low window, a tablet's, still has room for the status bar)
        curve_scroll.setWidget(cv)
        curve_scroll.setWidgetResizable(True)
        self.effects = EffectsPanel()
        ef = self.effects
        self.nodes = NodeEditor()                       # 節點 (nodegraph.py)
        nd = self.nodes
        nd.rack_source = lambda: [(p["name"], rack.kind_of(p)) for p in rack.params(self.proj)] if self.proj else []
        nd.rackChosen.connect(self.on_node_rack)
        nd.canvas_source = self.node_canvases
        nd.canvasChosen.connect(self.on_node_canvas)
        nd.addRequested.connect(self.on_node_add)
        nd.tabRequested.connect(self.node_tab_requested)
        nd.tabAddRequested.connect(self.node_tab_menu)
        nd.tabRenameRequested.connect(self.rename_vfx_tab)
        nd.removeRequested.connect(self.on_node_remove)
        nd.connectRequested.connect(self.on_node_connect)
        nd.failed.connect(lambda why: self.statusBar().showMessage(tr("節點編輯器出錯了（已記錄）：{why}").format(why=why), 10000))
        nd.relinkRequested.connect(self.on_node_relink)
        nd.exportRequested.connect(self.export_node_graph)
        nd.exposeRequested.connect(self.on_node_expose)
        nd.itemRequested.connect(self.on_node_item)
        nd.bakeRequested.connect(self.bake_vector_node)
        nd.addExposedRequested.connect(self.on_node_add_exposed)
        nd.removeExposedRequested.connect(self.on_node_remove_exposed)
        nd.exposedEdited.connect(self.on_node_exposed_edited)
        nd.exposedMoved.connect(self.on_node_exposed_moved)
        nd.disconnectManyRequested.connect(self.on_node_cut)
        nd.insertRequested.connect(self.on_node_insert)
        nd.addLinkedRequested.connect(self.on_node_add_linked)
        nd.addFeedingRequested.connect(self.on_node_add_feeding)
        nd.duplicateRequested.connect(self.on_node_duplicate)
        nd.rerouteRequested.connect(self.on_node_reroute)
        nd.mediaDropped.connect(self.on_node_media)
        nd.frameEdited.connect(self.on_node_frame)
        nd.widthEdited.connect(self.on_node_width)
        nd.usedOnlyRequested.connect(self.on_node_used_only)
        nd.linesEdited.connect(self.on_node_lines)
        nd.pasteRequested.connect(self.on_node_paste)
        nd.viewerRequested.connect(self.on_node_viewer)
        nd.groupRequested.connect(self.on_node_group)
        nd.ungroupRequested.connect(self.on_node_ungroup)
        nd.groupRenamed.connect(self.on_node_group_renamed)
        nd.nodeRenamed.connect(self.on_node_renamed)
        nd.groupPortRequested.connect(self.on_node_group_port)
        nd.groupUnplugRequested.connect(self.on_node_group_unplug)
        nd.thumbsToggled.connect(lambda _on: self.proj is not None and self.rebuild(changed=False))
        nd.dissolveRequested.connect(self.on_node_dissolve)
        nd.disconnectRequested.connect(self.on_node_disconnect)
        nd.moveRequested.connect(self.on_node_move)
        nd.muteRequested.connect(self.on_node_mute)
        nd.nodeSelected.connect(self.on_node_selected)
        nd.saveRequested.connect(self.save_node_preset)
        nd.paramEdited.connect(lambda eid, key, v: self.node_clip() and self.on_fx_param_edited([self.node_clip()], "fx:" + eid, key, v))
        nd.liveCancelled.connect(lambda: self.cancel_live("panel"))
        nd.synced = True                       # (the clips it is shown carry the values being changed)
        nd.paramLive.connect(lambda eid, group, key, v: self.node_clip() and self.on_fx_live_edit([self.node_clip()], group, key, v))
        nd.placeEdited.connect(lambda eid, nid, key, v: self.node_clip() and self.on_fx_param_edited(
            [self.node_clip()], f"fxsrc:{eid}:{nid}", key, v))
        nd.soundChosen.connect(self.on_node_sound)
        nd.meterEdited.connect(self.on_node_meter)
        nd.lfoEdited.connect(self.on_node_lfo)
        nd.transport = self.dialog_transport()
        nd.beats = lambda: self.lfo_beats([self.node_clip()]) if self.node_clip() else []
        nd.groupSocketEdited.connect(lambda eid, gid, kind, name, f: self.on_node_group_socket(N_("修改群組插槽"), edit.edit_group_socket, eid, gid, kind, name, f))
        nd.groupSocketMoved.connect(lambda eid, gid, kind, name, d: self.on_node_group_socket(N_("移動群組插槽"), edit.move_group_socket, eid, gid, kind, name, d))
        nd.groupSocketRemoved.connect(lambda eid, gid, kind, name: self.on_node_group_socket(N_("刪除群組插槽"), edit.remove_group_socket, eid, gid, kind, name))
        nd.mediaChosen.connect(lambda eid, nid, value: self.node_clip() and self.on_fx_source_media([self.node_clip()], eid, nid, value))
        nd.liveToggled.connect(lambda eid, nid, on: self.node_clip() and self.fx_each(
            "讀取時間", [self.node_clip()], eid, lambda lvl, cid, e: edit.set_effect_source_live(lvl, cid, e, nid, on)))
        nd.shapeEdited.connect(lambda eid, nid, shape, col: self.node_clip() and self.fx_each(
            "形狀", [self.node_clip()], eid, lambda lvl, cid, e: edit.set_effect_shape(lvl, cid, e, nid, shape, col)))
        nd.textEdited.connect(lambda eid, nid, content, font: self.node_clip() and self.fx_each(
            "文字", [self.node_clip()], eid, lambda lvl, cid, e: edit.set_effect_text(lvl, cid, e, nid, content, font)))
        nd.stringEdited.connect(lambda eid, nid, value: self.node_clip() and self.fx_each(
            "字串", [self.node_clip()], eid, lambda lvl, cid, e: edit.set_graph_string(lvl, cid, e, nid, value)))
        nd.fontEdited.connect(lambda eid, nid, path: self.node_clip() and self.fx_each(
            "字體", [self.node_clip()], eid, lambda lvl, cid, e: edit.set_graph_font(lvl, cid, e, nid, path)))
        ef.nodesRequested.connect(self.open_node_editor)
        ef.mergeRequested.connect(self.merge_effects_dialog)
        ef.vfxSaveRequested.connect(self.save_effect_as_vfx)
        ef.presetRequested.connect(self.save_node_preset)
        ef.presetUseRequested.connect(lambda ids, path: self.use_preset_on(ids, path))
        ef.addRequested.connect(lambda ids, ref: self.add_effects_to(ids, [ref]))
        ef.vfxRequested.connect(self.add_vfx_to)
        ef.pathVfxRequested.connect(self.path_vfx.add_new)
        nd.renameVfxRequested.connect(self.rename_vfx)
        nd.singleUserRequested.connect(lambda eid, gid: self.node_clip() and self.apply(
            "設為獨立", lambda lvl: edit.single_user_group(lvl, self.node_clip(), eid, gid)))
        nd.unshareRequested.connect(lambda eid: self.node_clip() and self.apply(
            "取消共用", lambda lvl: edit.unshare_vfx(lvl, self.node_clip(), eid)))
        ef.browseRequested.connect(self.browse_effect)
        ef.removeRequested.connect(lambda ids, eid: self.fx_each(
            "移除效果", ids, eid, lambda lvl, cid, e: edit.remove_effect(lvl, cid, e, drop_empty=self.editing_static())))
        ef.enabledChosen.connect(lambda ids, eid, on: self.fx_each(
            "啟用效果" if on else "停用效果", ids, eid, lambda lvl, cid, e: edit.set_effect_enabled(lvl, cid, e, on, self.clip_time(cid))))
        ef.moveRequested.connect(lambda ids, eid, d: self.fx_each(
            "調整效果順序", ids, eid, lambda lvl, cid, e: edit.move_effect(lvl, cid, e, d)))
        ef.effectDropped.connect(self.effect_dropped)
        ef.effectsDropped.connect(self.effects_dropped)
        ef.effectSwapped.connect(self.effect_swapped)
        ef.overscanChosen.connect(lambda ids, eid, v: self.fx_each("延伸範圍", ids, eid, lambda lvl, cid, e: edit.set_effect_overscan(lvl, cid, e, v)))
        ef.linearChosen.connect(lambda ids, eid, v: self.fx_each("線性光", ids, eid, lambda lvl, cid, e: edit.set_effect_linear(lvl, cid, e, v)))
        ef.maskKindChosen.connect(lambda ids, eid, kind: self.fx_each(
            "效果範圍" if kind else "移除效果範圍", ids, eid,
            lambda lvl, cid, e: edit.set_effect_mask(lvl, cid, e, kind, self.clip_time(cid))))
        ef.maskInvertChosen.connect(lambda ids, eid, on: self.fx_each(
            "反轉效果範圍", ids, eid, lambda lvl, cid, e: edit.set_effect_mask_invert(lvl, cid, e, on, self.clip_time(cid))))
        ef.sourceKindChosen.connect(lambda ids, eid, name, kind: self.fx_each(
            "效果來源" if kind else "移除效果來源", ids, eid,
            lambda lvl, cid, e: edit.set_effect_source(lvl, cid, e, name, kind)))
        ef.sourceMediaChosen.connect(self.on_fx_source_media)
        ef.shapeChosen.connect(lambda ids, eid, nid, shape, col: self.fx_each(
            "形狀", ids, eid, lambda lvl, cid, e: edit.set_effect_shape(lvl, cid, e, nid, shape, col)))
        ef.sourceRegionChanged.connect(self._update_matte_region)
        ef.paramEdited.connect(self.on_fx_param_edited)
        ef.menu_extender = self.number_menu
        ef.keyToggled.connect(self.on_key_toggled)
        ef.liveEdited.connect(self.on_fx_live_edit)
        ef.liveCancelled.connect(lambda: self.cancel_live("panel"))
        ef.backdropChosen.connect(self.on_backdrop_chosen)
        ef.docRequested.connect(self.show_filter_doc)
        ef.revealFilter.connect(self.reveal_path)
        fx_scroll = QScrollArea()
        fx_scroll.setWidget(ef)
        fx_scroll.setWidgetResizable(True)
        fx_dock = QWidget()                             # 新增效果 stays put above the effects as they scroll
        fl = QVBoxLayout(fx_dock)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(0)
        fl.addWidget(ef.header)
        fl.addWidget(fx_scroll, 1)
        self.beats = BeatPanel()
        self.beats.beatEdited.connect(self.on_beat_edited)
        self.beats.resetRequested.connect(lambda cid: self.apply("重置 BPM 對齊", edit.clear_beat, cid))
        self.beats.advancedRequested.connect(self.open_beat_editor)
        beat_scroll = QScrollArea()
        beat_scroll.setWidget(self.beats)
        beat_scroll.setWidgetResizable(True)
        self.subtitles = SubtitlePanel()
        self.subtitles.textsEdited.connect(lambda contents: self.apply("批量修改文字", edit.set_texts, contents))
        self.scopes = ScopesPanel(self.settings)        # 示波器 (scopes_panel.py): the preview's picture as waveforms, vectorscope, histogram
        self.scopes.source = lambda: self.preview.small_image(scopes.READ_W)
        self.track_panel = TrackPanel()                 # 追蹤 (track_panel.py, track_control.py): 動態追蹤 of the selected video clip
        self.subtitle_list = SubtitleList()             # 字幕列表 (subtitle_list.py): cut and join the lines of a track
        self.subtitle_list.run = lambda label, fn, *a: self.apply(label, fn, *a)
        self.subtitle_list.tracks_source = lambda: self.container()["tracks"] if self.proj else []
        self.subtitle_list.seekRequested.connect(lambda us: self.seek(round(us / US * self.fps)))
        self.subtitle_list.clipPicked.connect(self.pick_subtitle_clip)

        def tool(name, tip, fn, checkable=False):
            b = QPushButton()
            b.setObjectName("tool")
            b.setIcon(icons.icon(name))
            b.setIconSize(QSize(18, 18))
            b.setToolTip(tip)
            b.setCheckable(checkable)
            b.clicked.connect(fn)
            return b
        self.tool = tool

        self.play_btn = tool("play", tr("播放 / 暫停（空白鍵）"), self.toggle_play)
        self.play_btn.setIconSize(QSize(22, 22))
        full_btn = tool("fullscreen", tr("全螢幕（F）"), self.toggle_fullscreen)
        self.guides_btn = tool("guides", tr("顯示 / 隱藏預覽上的外框和控制點（只看畫面）"), self.toggle_guides, True)
        self.guides_btn.setChecked(str(self.settings().value("show_guides", "true")).lower() not in ("false", "0"))
        self.preview.set_show_guides(self.guides_btn.isChecked())
        self.pen_btn = tool("pen", tr("鋼筆工具（P，滑鼠在預覽上）：畫貝茲曲線路徑，變成一個可以改填色 / 外框的片段；雙擊路徑片段編輯節點"), self.toggle_pen, True)
        self.pencil_btn = tool("pencil", tr("鉛筆工具（Shift+P，滑鼠在預覽上）：按住拖曳手繪，放開變成平滑的路徑片段；終點靠近起點會封閉（放開時按住 Alt 不封閉）；Esc 結束"), self.toggle_pencil, True)
        self.view3d_btn = QPushButton("3D")
        self.view3d_btn.setObjectName("tool")
        self.view3d_btn.setCheckable(True)
        self.view3d_btn.setToolTip(tr("3D 視角（只在開了攝影機的 3D 場景裡）：像 Blender 的 3D 視窗從外面看場景。中鍵環繞、Shift+中鍵平移、Ctrl+中鍵或滾輪推拉；"
                                   "小鍵盤 1 / 3 / 7 正面 / 右側 / 上方（Ctrl 反面，會變正交），5 切換正交／透視，0 看攝影機，Home 看全部，小鍵盤 . 對準選取的片段"))
        self.view3d_btn.clicked.connect(self.on_view3d_btn)
        self.view3d_btn.hide()
        self.overflow_btn = tool("outside", tr("顯示 / 隱藏畫布外的畫面（開：超出畫布的內容也畫出來，畫布外的部分壓暗；只影響預覽，不影響匯出）"),
                                 self.toggle_overflow, True)
        self.overflow_btn.setChecked(str(self.settings().value("show_outside", "false")).lower() in ("true", "1"))
        self.time_lbl = SteadyLabel("00:00.00", "bar")       # (they change with every picture played: steadylabel.py)
        self.time_lbl.setObjectName("time")
        self.dur_lbl = SteadyLabel("", "bar")
        self.dur_lbl.setObjectName("viewer")
        self.viewer_lbl = QLabel("")
        self.viewer_lbl.setObjectName("viewer")
        bar = QHBoxLayout()
        bar.setContentsMargins(6, 2, 6, 2)
        bar.addWidget(self.dur_lbl)
        bar.addStretch()
        self.transport = []                             # (hidden while a static compound, one picture, is open)
        for name, tip, fn in (("start", tr("到開頭（Home）"), lambda: self.seek(0)),
                              ("prev", tr("上一幀（←）"), lambda: self.step(-1))):
            self.transport.append(tool(name, tip, fn))
        self.transport.append(self.play_btn)
        for name, tip, fn in (("next", tr("下一幀（→）"), lambda: self.step(1)),
                              ("end", tr("到結尾（End）"), lambda: self.seek(self.length - 1))):
            self.transport.append(tool(name, tip, fn))
        for b in self.transport:
            bar.addWidget(b)
        bar.addStretch()
        self.rate_box = QComboBox()                     # 播放速度
        for r in RATES:
            self.rate_box.addItem(f"{r:g}×", r)
        self.rate_box.setToolTip(tr("播放速度：預覽播放得比原本慢或快（音高：旁邊的「保持音高」）。\n"
                                 "只影響預覽，不影響匯出。"))
        self.rate_box.setFocusPolicy(Qt.NoFocus)        # (空白鍵 stays play / pause)
        try:
            rate = float(self.settings().value("play_rate", 1.0))
        except (TypeError, ValueError):
            rate = 1.0
        self.rate_box.setCurrentIndex(max(0, self.rate_box.findData(rate if rate in RATES else 1.0)))
        self.rate_box.currentIndexChanged.connect(lambda _i: self.set_play_rate(self.rate_box.currentData()))
        self.pitch_btn = QPushButton(tr("保持音高"))
        self.pitch_btn.setCheckable(True)
        self.pitch_btn.setFocusPolicy(Qt.NoFocus)
        self.pitch_btn.setToolTip(tr("不是 1× 時，聲音保持原本的音高（開）\n或音高跟著速度變，像錄音帶（關）"))
        self.pitch_btn.setChecked(str(self.settings().value("keep_pitch", "true")).lower() not in ("false", "0"))
        self.pitch_btn.toggled.connect(self.set_keep_pitch)
        self.vol_slider = QSlider(Qt.Horizontal)        # 預覽音量: the preview's own, apart from the 輸出 fader (the project's, heard in the export too)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setFocusPolicy(Qt.NoFocus)
        self.vol_slider.setToolTip(tr("預覽音量：只影響預覽聽到的聲音，不影響匯出（匯出的音量看右邊的「輸出」）；按兩下回到 100%"))
        self.vol_lbl = QLabel("100%")
        self.vol_lbl.setMinimumWidth(36)
        try:
            vol = int(float(self.settings().value("preview_volume", 100)))
        except (TypeError, ValueError):
            vol = 100
        self.vol_slider.setValue(max(0, min(100, vol)))
        self.vol_lbl.setText(f"{self.vol_slider.value()}%")
        self.vol_slider.valueChanged.connect(self.set_preview_volume)
        self.vol_slider.mouseDoubleClickEvent = lambda e: self.vol_slider.setValue(100)
        panel = QWidget()
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(10, 8, 10, 8)
        for text, *ws in ((tr("預覽音量"), self.vol_slider, self.vol_lbl), (tr("播放速度"), self.rate_box, self.pitch_btn)):
            row = QHBoxLayout()
            lbl = QLabel(text)
            lbl.setMinimumWidth(60)
            row.addWidget(lbl)
            for w in ws:
                row.addWidget(w, 1 if w is self.vol_slider else 0)
            pl.addLayout(row)
        self.play_panel = panel                          # (opened in a Popover under the button, given back when it closes)
        self.play_btn_menu = QToolButton()               # 播放設定: preview-only (volume, speed, pitch)
        self.play_btn_menu.setText(tr("播放設定"))
        self.play_btn_menu.clicked.connect(self.open_play_settings)
        self.play_btn_menu.setFocusPolicy(Qt.NoFocus)
        self.play_btn_menu.setToolTip(tr("預覽的播放設定：預覽音量、播放速度（保持音高）。只影響預覽，不影響匯出。"))
        self._refresh_play_menu()
        self.rate_box.currentIndexChanged.connect(lambda _i: self._refresh_play_menu())
        self.quality_box = QComboBox()                  # 預覽畫質: the size frames are drawn at, as other editors' 1/1 1/2 1/4
        for label, q in QUALITIES:
            self.quality_box.addItem(tr(label), q)
        self.quality_box.setToolTip(tr("預覽畫質：預覽畫面畫成專案解析度的幾分之幾。\n1× 是完整解析度，1/2×、1/4× 比較不吃力；自動依預覽視窗的大小。\n")
                                    + (tr("自動時，播放或拖曳中來不及畫的畫面先畫成一半大小，停下來再畫清楚。\n") if len(PLAY_SCALES) > 1 else "")
                                    + tr("只影響預覽，不影響匯出。"))
        self.quality_box.setFocusPolicy(Qt.NoFocus)
        try:
            q = float(self.settings().value("preview_quality", 0.0 if sys.platform == "android" else 1.0))     # (a tablet draws the frame the size of the preview, not the project: a 1080p graph keeps hundreds of MB of the system's memory)
        except (TypeError, ValueError):
            q = 1.0
        self.quality_box.setCurrentIndex(max(0, self.quality_box.findData(q or None)))
        self.quality_box.currentIndexChanged.connect(lambda _i: self.set_preview_quality(self.quality_box.currentData()))
        bar.addWidget(self.quality_box)
        bar.addWidget(self.play_btn_menu)
        self.transport.append(self.play_btn_menu)
        head_w = QWidget()
        head = QHBoxLayout()                            # (the preview's own tools sit above it, so the transport row stays short)
        head.setContentsMargins(8, 3, 8, 3)
        head.addWidget(self.viewer_lbl)
        head.addStretch()
        self.preview.penbar = PenBar(self.preview, head_w)           # (point types, 封閉 / 開口: only while the pen tool is on)
        self.preview.penbar.hide()
        head.addWidget(self.preview.penbar)
        head.addSpacing(10)
        for b in (self.pen_btn, self.pencil_btn, self.view3d_btn, self.guides_btn, self.overflow_btn, full_btn):
            head.addWidget(b)
        head.addSpacing(10)
        head.addWidget(self.time_lbl)
        center = QWidget()
        cl = QVBoxLayout(center)
        cl.setContentsMargins(4, 4, 4, 4)
        head_w.setObjectName("bar")
        head_w.setLayout(head)
        bar_w = ToolbarScroll(bar, "bar")               # (the transport row scrolls sideways when the panel is narrower than it)
        cl.addWidget(head_w)
        cl.addWidget(self.preview, 1)
        cl.addWidget(bar_w)


        splash.step(65, "Building the timeline")
        # timeline with its toolbar and the compound breadcrumb
        self.timeline = Timeline(selection=self.session.selection)    # (its selection is the session's)
        self.timeline.level_stamp = self.project_stamp
        self.timeline.stacks = self.editing_static
        tl = self.timeline
        tl.seekRequested.connect(lambda f: self.seek(f, follow=False))     # the user is looking there
        tl.viewMovedByHand.connect(lambda: self.playing and self.follow_btn.setChecked(False))   # (no longer followed)
        tl.clipSelected.connect(lambda c: self.refresh_inspector())
        tl.moveRequested.connect(lambda cid, start, tid: self.apply("移動", edit.move, cid, start, tid))
        tl.trimRequested.connect(
            lambda cid, e, t: self.apply("裁切", edit.trim_start if e == "start" else edit.trim_end, cid, t))
        tl.trimManyRequested.connect(lambda ids, e, dt: self.apply("裁切", edit.trim_many, ids, e, dt))
        tl.groupMoveRequested.connect(lambda ids, dt, dr: self.apply("移動", edit.move_many, ids, dt, dr))
        tl.matteOffsetLive.connect(lambda cid, off: self.on_live_edit([cid], self.matte_group, "t_off", off))
        tl.matteOffsetEdited.connect(self.on_matte_offset)
        tl.dupMoveRequested.connect(lambda ids, dt, dr: self._select_new(self.apply_root(
            "複製並移動", lambda root: edit.duplicate_moved(
                root, self.container(root), ids, dt, dr, own=self.editing_static()))))
        tl.marksChanged.connect(self.marks_changed)
        tl.markerAdd.connect(self.add_marker)
        tl.markerMoved.connect(lambda mid, t: self.apply("移動標記", edit.move_marker, mid, t))
        tl.markerAction.connect(self.on_marker_action)
        tl.clipDragging.connect(lambda cid, start, dur: self.inspector.show_live_time(cid, start, dur, self.fps))
        tl.grabCancelled.connect(lambda: self.refresh_inspector())
        tl.volumeEdited.connect(self.on_volume_line)
        tl.speedCurveEdited.connect(lambda cid, pts: self.apply_each("曲線變速", edit.set_speed_curve, [cid], pts))
        tl.keyMoveRequested.connect(lambda cid, a, b: self.apply("移動關鍵幀", edit.move_keys_at, cid, a, b))
        tl.trackAction.connect(self.on_track_action)
        tl.trackPaint.connect(self.set_track_flags)
        tl.clipAction.connect(self.on_clip_action)
        tl.paramBind.connect(self.layer_param_bind)
        self.sound_auto = SoundAuto(self)                    # 自動化線's edits, 邊播邊錄
        self.timeline.auto.follow_items = lambda menu, lane: sound_follow.add_lane_items(menu, self, lane)
        self.timeline.auto.said = sound_follow.said
        tl.paramUnbind.connect(self.unbind_params)
        tl.mediaDropped.connect(self.place_media)
        tl.mediaManyDropped.connect(self.place_media_many)
        tl.assetDropped.connect(self.place_asset)
        tl.compoundDropped.connect(self.place_compound)
        tl.replaceDropped.connect(self.replace_source)
        tl.filterDropped.connect(self.on_filter_dropped)
        tl.transitionDropped.connect(self.on_transition_dropped)
        tl.transitionAction.connect(self.on_transition_action)
        tl.transitionPicked.connect(lambda _cid: self.refresh_inspector())
        tl.soundFxDropped.connect(self.on_sound_fx_dropped)
        tl.filesDropped.connect(lambda paths, tid, start, across: self.drop_files(
            paths, self.library.current_folder(), (tid, start, across)))
        tl.intoGroupRequested.connect(lambda ids, gid, tid, start: self.move_into_group(ids, gid, tid, start))
        tl.groupDropped.connect(self.group_drop)
        tl.tracksReordered.connect(lambda order: self.apply("移動軌道", edit.set_track_order, order))
        tl.newTrackRequested.connect(
            lambda cid, start, top: self.apply("移到新軌道", edit.move_to_new_track, cid, start, top))
        tl.besideRequested.connect(lambda cid, start, tid: self.apply("移到新軌道", edit.move_beside, cid, start, tid))
        tl.fixedRequested.connect(lambda a, b, on: self.apply("固定長度", edit.set_transition_fixed, a, b, on))
        tl.overlapRequested.connect(lambda cid, start, tid: self.apply("疊成轉場", edit.overlap_move, cid, start, tid))
        # timelines (as in DaVinci Resolve: several per project, one open), as tabs
        tabs_row = QHBoxLayout()
        tabs_row.setContentsMargins(6, 2, 6, 0)
        tabs_row.setSpacing(2)
        self.tl_tabs = TimelineTabs()
        self.tl_tabs.setObjectName("timelines")
        self.tl_tabs.setExpanding(False)
        self.tl_tabs.setDrawBase(False)
        self.tl_tabs.setTabsClosable(False)         # our own X buttons (see _update_timeline_tabs)
        self.tl_tabs.currentChanged.connect(self._tab_switched)
        self.tl_tabs.tabRequested.connect(self.open_in_tab)
        self.tl_tabs.tabBarDoubleClicked.connect(lambda i: self.timeline_action("rename", i))
        self.tl_tabs.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tl_tabs.customContextMenuRequested.connect(self._timeline_menu)
        add_tl = tool("plus", tr("新增分頁"), self.add_blank_tab)
        for w in (self.tl_tabs, add_tl):
            w.setProperty("touchBig", True)                # (Android: as big as at first, the user's choice; touchsize.BIG)
        tl_icon = QLabel()
        tl_icon.setPixmap(icons.icon("timeline").pixmap(16, 16))
        tabs_row.addWidget(tl_icon)
        tabs_row.addWidget(self.tl_tabs)
        tabs_row.addWidget(add_tl)
        tabs_row.addStretch()
        self._tabs_updating = False

        tools = QHBoxLayout()
        tools.setContentsMargins(6, 2, 6, 2)
        self.back_btn = QPushButton(tr(" 返回上一層"))
        self.back_btn.setIcon(icons.icon("back"))
        self.back_btn.clicked.connect(self.leave_compound)
        self.crumb = QLabel()
        self.crumb.setObjectName("crumb")
        # 轉為靜態複合片段: shown while the open compound's content is steady (edit.steady)
        self.static_btn = QPushButton(tr("轉為靜態複合片段"))
        self.static_btn.setToolTip(tr("裡面的東西全部從頭開始、長度一樣：變成靜態片段，像圖片一樣使用（只顯示第一幀，長度隨意），"
                                   "用圖層編輯"))
        self.static_btn.clicked.connect(lambda: self.open_kid() and self.compound_to_static(self.open_kid()))
        self.static_btn.setVisible(False)
        tools.addWidget(self.back_btn)
        tools.addWidget(self.crumb)
        tools.addWidget(self.static_btn)
        self.buttons = {}
        for key, ic, tip in (("undo", "undo", tr("復原（Ctrl+Z）")), ("redo", "redo", tr("重做（Ctrl+Y）")),
                             (None, None, None),
                             ("split", "blade", tr("在播放頭分割（Ctrl+B）")), ("delete", "trash", tr("刪除（Delete）")),
                             ("text", "text", tr("新增文字（Ctrl+T）"))):
            if key is None:
                tools.addSpacing(10)
                continue
            b = tool(ic, tip, getattr(self, "do_" + key))
            b.setProperty("touchBig", True)
            tools.addWidget(b)
            self.buttons[key] = b
        tools.addSpacing(28)                             # (the edit buttons, then the settings: a wider gap between the two groups)
        self.time_tools = []                            # what is about time (播放 / 精度 / 時基): a picture (a static compound) has none of it

        def caption(text):
            lb = QLabel(text)
            lb.setStyleSheet(theme.sheet("color: @text_muted; padding-right: 8px;"))
            self.time_tools.append(lb)
            return lb
        tools.addWidget(caption(tr("播放")))
        self.play_mode = QComboBox()
        self.play_mode.addItem(tr("停在暫停處"), "stay")
        self.play_mode.addItem(tr("回到開始處"), "return")
        self.play_mode.setToolTip(tr("按空白鍵停止播放時：停在當下的位置，或回到這次開始播放的位置"))
        i = self.play_mode.findData(str(self.settings().value("play_mode", "stay")))
        self.play_mode.setCurrentIndex(max(0, i))
        self.play_mode.currentIndexChanged.connect(
            lambda _i: self.settings().setValue("play_mode", self.play_mode.currentData()))
        tools.addWidget(self.play_mode)
        tools.addSpacing(18)
        tools.addWidget(caption(tr("精度")))
        self.edit_fps_box = QSpinBox()
        self.edit_fps_box.setRange(0, 1000)
        self.edit_fps_box.setSpecialValueText(tr("跟專案"))
        self.edit_fps_box.setSuffix(tr(" 格/秒"))
        self.edit_fps_box.setKeyboardTracking(False)
        self.edit_fps_box.setToolTip(tr("時間線每秒幾格（時基 BPM：每拍幾格，BPM 改了也維持）：播放頭、關鍵幀、分割、"
                                     "步進（←/→）的最小單位。\n"
                                     "只影響剪輯，不影響輸出：匯出照專案（或匯出設定）的幀率。"))
        self.edit_fps_box.valueChanged.connect(self.on_edit_fps_box)
        tools.addWidget(self.edit_fps_box)
        tools.addSpacing(18)
        tools.addWidget(caption(tr("時基")))
        self.timebase = timebase_of(None)
        self.timebases = {}                             # 時基 of each timeline / compound (level_key) that has one
        self.tb_key = None                              # whose self.timebase is
        self.timebase_btn = QPushButton(button_text(self.timebase))
        self.timebase_btn.setToolTip(tr("時間尺和播放時間怎麼數：時間（分:秒.格）或 BPM（小節.拍.格，含細分、拍號、偏移）。\n"
                                     "只是顯示，不會吸附。"))
        self.timebase_btn.clicked.connect(self.edit_timebase)
        tools.addWidget(self.timebase_btn)
        self.time_tools += [self.play_mode, self.edit_fps_box, self.timebase_btn]
        self.edit_fps_box.setFixedWidth(112)
        tools.addStretch()
        self.snap_btn = tool("magnet", tr("自動吸附（N）：移動、裁切時對齊播放頭和其他片段的邊緣"),
                             lambda: None, checkable=True)
        self.snap_btn.setChecked(self.snap_default())
        self.timeline.snapping = self.snap_btn.isChecked()
        self.snap_btn.toggled.connect(self.set_snapping)
        tools.addWidget(self.snap_btn)
        self.follow_btn = tool("follow", tr("跟隨播放頭：播放時時間線連續捲動，播放頭停在畫面左邊約三成處。\n播放中拖動或左右捲動時間線會自動關掉"),
                               lambda: None, checkable=True)
        habits.load(self.settings())                     # (also loaded with the rest below; 跟隨's start is needed now)
        self.follow_btn.setChecked(bool(habits.state["follow"]))
        self.timeline.follow_play = self.follow_btn.isChecked()
        self.follow_btn.toggled.connect(self.set_follow_play)
        tools.addWidget(self.follow_btn)
        tools.addSpacing(10)
        hl = QLabel()
        hl.setPixmap(icons.icon("height").pixmap(16, 16))
        hl.setToolTip(tr("軌道高度"))
        tools.addWidget(hl)
        self.vzoom = Slider(Qt.Horizontal)
        self.vzoom.setRange(65, 400)
        self.vzoom.setValue(100)
        self.vzoom.setFixedWidth(120)
        self.vzoom.setToolTip(tr("也可以在時間軸上 Alt+滾輪；拖曳軌道名稱下方的線調整單一軌道"))
        self.vzoom.valueChanged.connect(lambda v: abs(tl.vzoom * 100 - v) > 0.5 and tl.set_vzoom(v / 100))
        tl.vzoomChanged.connect(lambda z: self.vzoom.setValue(round(z * 100)))
        tools.addWidget(self.vzoom)
        lower = QWidget()
        ll = QVBoxLayout(lower)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        ll.addLayout(tabs_row)
        ll.addLayout(tools)
        tl_row = QHBoxLayout()
        tl_row.setContentsMargins(0, 0, 0, 0)
        tl_row.setSpacing(0)
        self.tl_split = QSplitter(Qt.Horizontal)        # the timeline | a live component's parameters
        self.tl_split.setChildrenCollapsible(False)
        self.tl_split.addWidget(tl)
        tl_row.addWidget(self.tl_split, 1)
        # a live component's parameters, beside its timeline (a static one's are under its layers)
        self.tl_params = ParamList("")
        self.tl_params.setMinimumWidth(160)
        self.tl_params.setVisible(False)
        self.tl_params.selectionPicked.connect(lambda ids, primary: self.timeline.set_selection(ids, primary))
        self.tl_params.paramUnbind.connect(self.page_rules.allow(self.unbind_params))
        self.tl_params.paramAction.connect(self.page_rules.allow(self.layer_param_action))
        self.tl_params.defaultDropped.connect(self.page_rules.allow(self.param_default_dropped))
        self.tl_params.paramExpr.connect(self.page_rules.allow(self.layer_param_expr))
        self.tl_params.paramAdd.connect(self.page_rules.allow(self.layer_param_add))
        self.tl_params.picture_of = self.page_rules.allow(self.dropped_picture)
        self.tl_split.addWidget(self.tl_params)
        self.tl_split.setStretchFactor(0, 1)
        self.tl_split.setStretchFactor(1, 0)
        self.tl_split.setSizes([1300, 270])
        self.meter = MeterPanel()
        self.meter.masterChanged.connect(self.on_master)
        tl_row.addWidget(self.meter)
        # a static compound (a picture) is edited as layers, as in Photoshop, not on a timeline
        self.layers = LayerPanel()
        lp = self.layers
        lp.selectionPicked.connect(lambda ids, primary: self.timeline.set_selection(ids, primary))
        lp.orderChanged.connect(self.restack_layers)
        lp.thumb = self.layer_thumb
        self.layer_thumb_timer = QTimer(self)                # (a changed layer's small picture: drawn LAYER_THUMB_WAIT_MS after the last edit)
        self.layer_thumb_timer.setSingleShot(True)
        self.layer_thumb_timer.setInterval(LAYER_THUMB_WAIT_MS)
        self.layer_thumb_timer.timeout.connect(self.draw_due_layer_thumbs)
        self._layer_thumbs_due = set()                       # the ids of those layers
        self.layer_videos = LayerVideos(self)                # (the videos of those pictures, read in the background)
        lp.flagToggled.connect(lambda tid, flag, on: self.apply(
            self.LAYER_FLAG_UNDO[flag, bool(on)], edit.set_track_flag, tid, flag, on))
        lp.flagsToggled.connect(lambda tids, flag, on: self.apply(
            self.LAYER_FLAG_UNDO[flag, bool(on)],
            lambda lvl: [edit.set_track_flag(lvl, tid, flag, on) for tid in tids]))
        lp.mediaDropped.connect(lambda ids, paths, above, g: self.layer_drop(ids, paths, above, None, g or None))
        lp.movedInto.connect(self.layers_into_group)
        lp.movedOut.connect(self.layers_out_of_group)
        lp.list.nested = True                    # (Lunacy's / Figma's drop: a line where the rows go, left = an outer level)
        lp.list.setDropIndicatorShown(False)     # (Qt's line knows nothing of groups: the list draws its own)
        lp.dropped.connect(self.layers_dropped)
        lp.fxDropped.connect(self.layer_fx_drop)
        lp.replaceDropped.connect(self.replace_source)
        lp.renameRequested.connect(lambda cid: self.on_clip_action("rename", cid))
        lp.actionRequested.connect(self.layer_action)
        lp.expands_svg = lp.lays_out = True
        lp.paramBind.connect(self.layer_param_bind)
        let = self.page_rules.allow                  # (a component's parameters can be changed where its layers cannot)
        lp.paramUnbind.connect(let(self.unbind_params))
        lp.paramAction.connect(let(self.layer_param_action))
        lp.defaultDropped.connect(let(self.param_default_dropped))
        lp.paramExpr.connect(let(self.layer_param_expr))
        lp.paramAdd.connect(let(self.layer_param_add))
        lp.refused.connect(self.page_rules.refuse)
        lp.params_box.picture_of = let(self.dropped_picture)
        lp.shapeRequested.connect(lambda key: self.place_asset(assets.ident(key, *self.assets.colors), "", 0))
        tl_page = QWidget()
        tl_page.setLayout(tl_row)
        self.blank_page = QWidget()
        bp_lay = QVBoxLayout(self.blank_page)
        bp_lay.setContentsMargins(24, 18, 24, 18)
        bp_lay.setSpacing(8)
        bp_title = QLabel(tr("選擇要在此分頁開啟的時間線或複合片段"))
        bp_title.setStyleSheet("color: #bbb; font-weight: bold;")
        bp_lay.addWidget(bp_title)
        self.blank_list = QListWidget()
        self.blank_list.setStyleSheet("QListWidget { background: #141414; border: 1px solid #2b2b2b; }"
                                      "QListWidget::item { padding: 6px 10px; }"
                                      "QListWidget::item:hover { background: #262626; }")
        self.blank_list.itemClicked.connect(lambda it: it.data(Qt.UserRole) and self.open_in_tab(it.data(Qt.UserRole)))
        self.blank_list.itemActivated.connect(lambda it: it.data(Qt.UserRole) and self.open_in_tab(it.data(Qt.UserRole)))
        bp_lay.addWidget(self.blank_list, 1)
        self.layers_dock = QWidget()                                # (where the layers are on the 製圖 page)
        QVBoxLayout(self.layers_dock).setContentsMargins(0, 0, 0, 0)
        self.lower_stack = QStackedWidget()
        self.lower_stack.addWidget(tl_page)
        self.layers_slot = QWidget()                                # (the picture's layers take the timeline's place: the 剪輯 page; the 製圖 page has them as a panel)
        QVBoxLayout(self.layers_slot).setContentsMargins(0, 0, 0, 0)
        self.layers_slot.layout().addWidget(self.layers)
        self.lower_stack.addWidget(self.layers_slot)
        self.lower_stack.addWidget(self.blank_page)
        ll.addWidget(self.lower_stack, 1)

        self.rack_panel = RackPanel()                  # 全局參數架 (rack.py)
        rp = self.rack_panel
        rp.action.connect(self.page_rules.allow(self.on_rack_action))      # (the project's, not what is open: its names are followed everywhere)
        rp.addRequested.connect(self.add_rack_param)
        rp.set_fonts(getattr(self, "fonts", None) or [])
        rp.importRequested.connect(self.page_rules.allow(self.import_rack))
        rp.exportRequested.connect(self.export_rack)
        # every panel is a dock: moved, put in tabs, split, floated freely (docks.py); a layout
        # (佈局) is one arrangement of them (layouts.py)
        self.clip_sound = ClipSound(self)               # 聲音效果: the selected clip's own sound effects (clip_sound.py)
        self.effects_host = EffectsHost(fx_dock, self.clip_sound.widget)    # (the one 效果 panel: picture or sound by what is selected)
        self.panels = Panels(self, {
            "library": self.browsers["library"], "assets": self.browsers["assets"], "vfx": self.browsers["vfx"],
            "compounds": self.browsers["compounds"], "transitions": self.browsers["transitions"], "preview": center, "inspector": scroll, "effects": self.effects_host, "soundlib": self.clip_sound.library,
            "mask": mask_scroll, "beats": beat_scroll, "subtitles": self.subtitles, "curves": curve_scroll, "rack": self.rack_panel,
            "nodes": self.nodes, "keysheet": self.keysheet, "subtitle_list": self.subtitle_list, "scopes": self.scopes, "track": self.track_panel, "timeline": lower, "layers": self.layers_dock,
            "tools": ToolStrip(self)})
        self.tool_strip = self.panels["tools"].widget()
        self.panels.set_usable("layers", False)
        self.panels.remember_lock(self.settings, "main")     # (鎖定版面: each window's own, kept in the settings)
        nd.fullscreenRequested.connect(lambda: self.panels.toggle_fullscreen("nodes"))
        nd.view.backdropWidth.connect(lambda w: self.set_render_width("nodes", w))
        nd.view.gizmo_source = lambda: self.preview.gizmo_frame()       # (編輯控制點 on the backdrop too)
        nd.view.source_source = lambda: (self.preview, b) if (b := self.preview.source_frame()) is not None else None     # (the frame of a shape / picture node, edited through the preview)
        nd.view.gizmoLive.connect(self.live_params)
        nd.view.gizmoCommitted.connect(self.on_preview_params)
        self.panels.maximizedChanged.connect(
            lambda key, on: nd.set_fullscreen_mode(on) if key == "nodes" else None)
        self.panels["rack"].visibilityChanged.connect(lambda on: on and self.show_rack())
        self.panels["subtitle_list"].visibilityChanged.connect(lambda on: on and self.refresh_subtitle_list())
        self.track_control = TrackControl(self, self.track_panel, self.preview)
        self.motion_trail = MotionTrail(self, self.preview)
        self.uprights = UprightControl(self)
        self.auto_subtitles = AutoSubtitles(self)
        self.stabilizing = Stabilizing(self)
        self.text_nodes = TextNodes(self, self.inspector)
        self.layout_control = LayoutControl(self, self.inspector)
        self.fields_control = FieldsControl(self, self.inspector)
        self.group_pivot_control = GroupPivotControl(self, self.inspector)
        self.group_sound = GroupSoundControl(self)
        self.record = RecordControl(self)
        self.library_move = LibraryMove(self)
        self.effects_fill = LateFill(self, self.panels["effects"], self.effects.at_work)
        self.inspector.stamp = self.content_stamp
        self.panels["track"].visibilityChanged.connect(lambda _on: self.track_control.refresh())
        for key in ("curves", "keysheet"):
            self.panels[key].visibilityChanged.connect(lambda on, k=key: on and self.fill_key_panels(k))
        for key, split in (("split/curves", cv.split), ("split/component", self.tl_split),
                           ("split/layers", self.layers.split)):     # where their lines were dragged to
            state = self.settings().value(key)
            if state is not None:
                split.restoreState(state)
            split.splitterMoved.connect(lambda *_a, k=key, sp=split: self.settings().setValue(k, sp.saveState()))
        # 編輯遮罩 switched on in the 遮罩 panel (or 編輯遮罩 of an effect in the 效果 one) turns the preview into the mask
        # editor - the panel being open or in use alone does not (it ends when another clip is picked or the panel closes)
        def mask_mode():
            pn = self.panels
            if self.mask_panel.mask_edit and pn.docks["mask"].isVisible():
                self.preview.set_mask_mode(True, "mask")
            elif pn.is_active("effects") and ef.mask_edit:
                self.preview.set_mask_mode(True, "fxmask:" + ef.mask_edit)
            elif pn.is_active("effects") and ef.source_edit:
                self.preview.set_mask_mode(True, "fxsrc:{}:{}".format(*ef.source_edit))
            elif pn.is_active("nodes") and self.node_source:
                self.preview.set_mask_mode(True, "fxsrc:{}:{}".format(*self.node_source))
            elif pn.is_active("inspector") and ins.place_edit:
                self.preview.set_mask_mode(True, "place:" + ins.place_edit)
            else:
                self.preview.set_mask_mode(False)
            if pn.is_active("nodes") and self.node_gizmo:
                self.preview.set_gizmo(*self.node_gizmo)
            else:
                self.preview.set_gizmo(ef.gizmo_edit if pn.is_active("effects") else None)
            nd.view.viewport().update()                 # (the handles over the node editor's backdrop are its foreground: it repaints only what changed)
            self._matte_preview_changed()
            self._update_matte_region()
        self.node_gizmo = None          # (effect id, node id) of the filter node selected in the node editor that has handles (gizmos.py)
        self.node_source = None         # (effect id, node id) of the picture node selected in the node editor
        self.node_mask_mode = mask_mode
        self.panels.activeChanged.connect(lambda _k: mask_mode())
        ef.maskEditChanged.connect(lambda: (ef.mask_edit or ef.source_edit) and self.mask_panel.set_mask_edit(False))
        ef.maskEditChanged.connect(mask_mode)
        ef.ghostChosen.connect(self.set_mask_ghost)
        self.mask_panel.maskEditChanged.connect(lambda: self.mask_panel.mask_edit and ef.set_mask_edit(None))
        self.mask_panel.maskEditChanged.connect(mask_mode)
        self.panels["mask"].visibilityChanged.connect(lambda on: on or self.mask_panel.set_mask_edit(False))
        ins.placeEditChanged.connect(mask_mode)
        self.layout_key = None          # the layout the panels are in (layouts.py key)

        splash.step(68, "Starting the player")
        self.player = Player(self)
        self._thumb_engine = None                          # reads the videos of _thumb_video, once one is needed
        self.sound_meter = MeterWorker(lambda: self.proj, self.cache_dir, self)     # (聲音轉數值, measured behind the editing)
        self.sound_meter.changed.connect(self.on_sound_measured)
        self.thumb_waiting = {}                          # project file -> hand its thumbnail over to be drawn (draw_thumbnail)
        self.sound_meter.busy.connect(lambda on: on or QTimer.singleShot(0, self, self._thumbnails_ready))   # (a moment later: it may start again at once)
        self.sound_meter.busy.connect(lambda on: on and self.statusBar().showMessage(tr("分析聲音中…"), 4000))
        self.player.worker.set_render_width(max(self.render_w.values()))     # (what the preview reported while the window was built)
        self.player.worker.set_rate(self.rate_box.currentData())     # (the 播放速度 used last time)
        self.player.worker.set_keep_pitch(self.pitch_btn.isChecked())
        self.player.worker.set_volume(self.vol_slider.value() / 100)     # (the 預覽音量 as it was left)
        self.player.worker.set_overflow(OVERFLOW if self.overflow_btn.isChecked() else 0.0)       # (the 畫布外 button as it was left)
        self.player.worker.set_quality(self.quality_box.currentData())
        self.player.worker.set_region(self.preview._region)
        w = self.player.worker
        w.frameReady.connect(self.on_frame)
        w.textureReady.connect(self.on_texture)
        self.preview.textureFailed.connect(self.texture_failed)
        self.nodes.view.backdropToggled.connect(lambda: self.nodes.view.set_backdrop(self.preview.image()))
        w.thumbsReady.connect(self.nodes.set_thumbs)
        w.loaded.connect(self.on_loaded)
        w.failed.connect(self.on_preview_failed)
        w.stateChanged.connect(self.on_state)
        w.levels.connect(self.meter.bars.feed)
        w.cacheChanged.connect(self.timeline.set_cached)
        w.skipped.connect(self.on_skipped)
        self.apply_ram_cache()
        cachelimit.limit_bytes = self.cache_limit_gb() << 30
        cachelimit.say = lambda text: self.taskCall.emit(lambda t: self.statusBar().showMessage(t, 15000), text)
        self.preview_lock = previewlock.PreviewLock(self)            # (CapsLock: no new preview picture is computed)
        self.preview_lock.changed.connect(self.on_preview_lock)
        for panel in (self.inspector, self.mask_panel, self.effects):    # (no edit while the mouse is still down)
            panel.held = lambda: self.held_down()
        self.props_timer = QTimer(self)             # while playing: the selection's panels a few times a second
        self.props_timer.setSingleShot(True)
        self.props_timer.setInterval(PLAYING_PROPS_MS)
        self.props_timer.timeout.connect(self._playing_props)
        self.hear_timer = ScreenTimer(self)             # while playing: the node editor's sound spectra (_hear_nodes)
        self.hear_timer.set_live(True)
        self.hear_timer.tick.connect(self._hear_nodes)
        # the library follows the Media folder: look again when something in it changes, when
        # this window comes back to the front, and after our own file operations
        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(lambda _p: self.request_sync(700))
        self.ul_watcher = QFileSystemWatcher(self)         # the same for the user's Library folder
        self.ul_watcher.directoryChanged.connect(lambda _p: self.request_ul_sync(700))
        self.ul_timer = QTimer(self, singleShot=True)
        self.ul_timer.timeout.connect(self.sync_userlib)
        self.sync_timer = QTimer(self, singleShot=True)
        self.sync_timer.timeout.connect(self.sync_library)
        self.unfinished = UnfinishedCopies(self)
        self.clock = QTimer(self, interval=5000)        # time spent on the project; autosave
        self.clock.timeout.connect(self._tick)
        self.clock.start()
        gpu.enabled = str(self.settings().value("gpu", True)).lower() not in ("false", "0")
        node_style.GL_VIEW = node_style.GL_VIEW and str(self.settings().value("node_gl", True)).lower() not in ("false", "0")   # (the node editor's GPU drawing)
        inertia.load(self.settings())
        habits.load(self.settings())
        self.cache_base = self.cache_base_of(self.cache_mode(), self.cache_custom())
        self.autosave_timer = QTimer(self, interval=self.autosave_min() * 60 * 1000)
        self.autosave_timer.timeout.connect(self._autosave)
        self.autosave_timer.start()
        self.apply_library_root(self.library_root())
        self.start_font_scan()
        splash.step(70, "Building the menus and layout")
        keysets.load_active(keysets.folder_in(self.app_root()), self.settings())          # (快速鍵: the set in use, before the menus read it)
        mousemap.load_active(mousemap.folder_in(self.app_root()), self.settings())        # (按鍵行為: the set in use)
        self._menus()
        self._global_menu()
        look.finish()                   # the style sheet (run), now the widgets are built: before the layout is measured
        self.start_layout()
        self._update_title()
        self._update_crumb()
        self._update_buttons()
        self.status = statusbar.StatusBar(self)         # (the cells at the right of the status bar; messages as before)
        self.preview_lock.start()                       # (a light already on counts)
        self.statusBar().showMessage(tr("檔案 > 新專案…（或開啟最近的專案、匯入剪映草稿）"))

    # -- menus ------------------------------------------------------------------------------------
    def _global_menu(self):
        """The same menus in the desktop's global menu bar too (KDE's at the top of the screen), as well as in the window:
        a second menu bar of the window's, made native, with the actions of the first. Where the platform has no
        global menu it is not native, and is not kept."""
        self.menuBar().setNativeMenuBar(False)                    # (the one in the window stays here, and animated)
        self.global_bar = None
        if sys.platform == "android":
            return
        bar = QMenuBar(self)
        bar.setNativeMenuBar(True)
        if not bar.isNativeMenuBar():
            bar.deleteLater()
            return
        for a in self.menuBar().actions():
            bar.addAction(a)
        self.global_bar = bar

    def _menus(self):
        def add(menu, text, fn):
            a = QAction(tr(text), self)          # (text as written: GLOBAL_KEYS knows an item by it)
            if shortcuts.id_of(text):                    # its keys are the registry's (快速鍵 in 設定)
                shortcuts.bind(shortcuts.id_of(text), a)
            if text in self.GLOBAL_KEYS:                 # 全域: from any window of the program (a floating panel, the fullscreen preview) and any widget
                a.setShortcutContext(Qt.ApplicationShortcut)
                a.triggered.connect(lambda *_a, fn=fn: QApplication.activeModalWidget() is None and fn())
            else:
                a.triggered.connect(fn)
            menu.addAction(a)

        self.menuBar().setNativeMenuBar(False)           # (before the corner is set: a native bar shows none)
        m = keyed(self.menuBar().addMenu(tr("檔案(&F)")))
        add(m, N_("專案管理器…"), self.show_project_manager)
        add(m, N_("新專案…"), self.new_project)
        add(m, N_("開啟專案…"), self.open_project)
        self.recent_menu = m.addMenu(tr("最近的專案"))
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        add(m, N_("儲存專案"), self.save_project)
        add(m, N_("另存新檔…"), lambda: self.save_project(True))
        m.addSeparator()
        add(m, N_("專案資訊…"), self.show_project_info)
        add(m, N_("把目前畫面設為專案縮圖"), self.thumbnail_from_frame)
        add(m, N_("自己做縮圖"), self.make_thumbnail)
        add(m, N_("開啟專案資料夾"), lambda: self.reveal(None))
        add(m, N_("整理素材到專案資料夾"), self.collect_external)
        add(m, N_("清除專案緩存…"), self.clear_project_cache)
        m.addSeparator()
        add(m, N_("設定…"), self.open_settings)
        m.addSeparator()
        add(m, N_("匯入剪映草稿…"), self.import_draft)
        add(m, N_("匯入 Lunacy 設計檔…"), self.import_lunacy)
        if features.has_design():
            add(m, N_("匯入 KiaseDesign 設計檔…"), lambda: self.design_links().import_dialog())
        add(m, N_("匯入素材…"), lambda: self.import_media(self.library.current_folder()))
        add(m, N_("匯出影片…"), self.export)
        add(m, N_("匯出目前畫面…"), self.export_still)
        sub = m.addMenu(tr("交換專案"))                    # (other editors' timeline files, both ways: interchange/)
        for way, fn in ((N_("匯入 {name}…"), self.import_interchange), (N_("匯出 {name}…"), self.export_interchange)):
            for key, name, *_ in interchange.FORMATS:
                a = QAction(tr(way).format(name=name), self)
                a.triggered.connect(lambda *_a, k=key, fn=fn: fn(k))
                sub.addAction(a)
            if fn == self.import_interchange:
                sub.addSeparator()
        sub = m.addMenu(tr("匯出"))
        a = QAction(tr("節點圖…"), self)
        shortcuts.bind("file.export_nodes", a)           # (its key: 匯出節點圖… in 快速鍵, none at first)
        a.triggered.connect(self.export_node_graph)
        sub.addAction(a)
        m = keyed(self.menuBar().addMenu(tr("編輯(&E)")))
        add(m, N_("復原"), self.do_undo)
        add(m, N_("重做"), self.do_redo)
        touch.on_tap(2, self.do_undo)                  # (two fingers tap a view: undo; three: redo)
        touch.on_tap(3, self.do_redo)
        m.addSeparator()
        add(m, N_("複製"), self.do_copy)
        add(m, N_("剪下"), lambda: self.do_copy(cut=True))
        add(m, N_("貼上"), self.do_paste)
        add(m, N_("關聯貼上"), lambda: self.do_paste(linked=True))
        add(m, N_("貼上向量"), lambda: self.paste_svg_as(True))
        add(m, N_("貼上為文字"), lambda: self.paste_svg_as(False))
        add(m, N_("建立副本"), self.do_duplicate)
        add(m, N_("用路徑／形狀當遮罩"), self.mask_by_shape)
        add(m, N_("用形狀切開"), self.cut_by_shapes)
        sub = m.addMenu(tr("路徑運算"))
        for name, op in pentool.OPS:
            add(sub, name, lambda _=False, op=op, name=name: self.path_boolean(op, name))
        m.addSeparator()
        add(m, N_("分割"), self.do_split)
        add(m, N_("波紋向左裁剪（後面的片段補上）"), lambda: self.do_trim_to_playhead("start", True))
        add(m, N_("波紋向右裁剪（後面的片段補上）"), lambda: self.do_trim_to_playhead("end", True))
        add(m, N_("向左裁剪（刪掉播放頭之前）"), lambda: self.do_trim_to_playhead("start"))
        add(m, N_("向右裁剪（刪掉播放頭之後）"), lambda: self.do_trim_to_playhead("end"))
        add(m, N_("頭尾對齊拍子"), self.do_snap_beats)
        add(m, N_("切換 BPM 對齊"), self.do_toggle_beat)
        add(m, N_("進階對齊編輯器…"), self.do_open_beat_editor)
        add(m, N_("打亂順序"), self.do_shuffle)
        add(m, N_("反轉排序（上下顛倒）"), self.do_reverse_rows)
        add(m, N_("刪除"), self.do_delete)
        add(m, N_("波紋刪除（後面的片段補上空隙）"), self.do_ripple_delete)
        self._delete_actions = m.actions()[-2:]
        self.label_delete_actions()
        add(m, N_("移到上面的軌道"), lambda: self.do_move_rows(-1))
        add(m, N_("移到下面的軌道"), lambda: self.do_move_rows(1))
        add(m, N_("編輯遮罩（開／關）"), self.toggle_mask_edit)
        add(m, N_("全選片段"), lambda: self.timeline.select_all())
        add(m, N_("取消選取"), self.do_deselect)
        add(m, N_("新增文字"), self.do_text)
        add(m, N_("自動字幕…"), self.do_auto_subtitles)
        viz_menu = m.addMenu(tr("新增 Audio Visualizer"))
        for kind, name in viz.KINDS.items():
            add(viz_menu, name, lambda _=False, k=kind: self.add_visualizer(k))
        add(m, N_("重新命名"), self.do_rename)
        add(m, N_("清除空軌道"), self.clear_empty_tracks)
        m.addSeparator()
        add(m, N_("建立群組"), lambda: self.make_group())
        add(m, N_("解散群組"), lambda: self.ungroup())
        add(m, N_("建立複合片段"), self.do_make_compound)
        add(m, N_("展開複合片段到時間線"), lambda: self.expand_compound())
        m.addSeparator()
        add(m, N_("重新連結素材…"), lambda: self.relink_media())
        add(m, N_("沒轉正的片段…"), self.uprights.show_kept)
        kept = m.actions()[-1]
        m.aboutToShow.connect(lambda: kept.setVisible(bool(self.proj and upright.kept(self.proj))))
        add(m, N_("字體對應…"), lambda: self.check_fonts(auto=False))
        add(m, N_("重新掃描字體"), self.rescan_fonts)
        m = keyed(self.menuBar().addMenu(tr("效果(&T)")))
        self.filter_menu = m.addMenu(tr("新增效果片段（在播放頭）"))
        self.filter_menu.aboutToShow.connect(lambda: self._fill_filter_menu(self.filter_menu, self.add_filter_clip))
        self.apply_menu = m.addMenu(tr("套用到選取的片段"))
        self.apply_menu.aboutToShow.connect(lambda: self._fill_filter_menu(self.apply_menu, self.apply_filter_to_selected))
        m.addSeparator()
        add(m, N_("新增自訂效果檔…"), lambda: self.new_filter_file(None))
        add(m, N_("效果寫法說明…"), self.show_filter_doc)
        add(m, N_("檢查所有效果"), self.check_filters)
        m = keyed(self.menuBar().addMenu(tr("工具(&O)")))          # built in, each opened when wanted (ui/tools.py)
        add(m, N_("cubic-bezier 編輯器"), lambda: self.open_tool("bezier"))
        add(m, N_("調色盤"), lambda: self.open_tool("palette"))
        add(m, N_("全局參數架"), self.open_rack)
        add(m, N_("批量裁切圖片"), lambda: self.open_tool("batchcrop"))
        m = keyed(self.menuBar().addMenu(tr("視窗(&W)")))
        self.layout_menu = m.addMenu(tr("佈局", "window"))
        self.layout_menu.aboutToShow.connect(self._fill_layout_menu)
        add(m, N_("儲存目前佈局"), self.save_layout)
        add(m, N_("另存為新佈局…"), self.save_layout_as)
        add(m, N_("重設目前佈局"), lambda: self.reset_layout(self.layout_key))
        add(m, N_("開啟佈局資料夾"), self.reveal_layouts)
        add(m, N_("下一個佈局"), lambda: self.step_layout(1))
        add(m, N_("上一個佈局"), lambda: self.step_layout(-1))
        self.lock_action = a = QAction(tr("鎖定版面"), self)          # (the page's own panels: the 聲音 page has its lock)
        a.setCheckable(True)
        shortcuts.bind(shortcuts.id_of("鎖定版面"), a)
        a.triggered.connect(lambda *_a: self.page_panels().toggle_locked())
        m.addAction(a)
        add(m, N_("關閉目前分頁"), lambda: self.close_timeline(self.current_tab()) if self.proj else None)
        add(m, N_("最大化／還原面板"), lambda: self.page_panels().toggle_maximized())
        m.addSeparator()
        self.panel_menu = m
        self.panel_actions = []
        m.aboutToShow.connect(self._fill_panel_actions)
        # the layouts' tabs (and the ＋ that saves one): no longer shown at the right of the menu bar - the 剪輯 page has one built-in layout
        # now (製圖 is a page of its own), and 視窗 has 另存為新佈局, 重設目前佈局 and 下一個 / 上一個佈局; the bar is kept hidden for the code
        # that fills it (the user's layouts, their menu)
        corner = QWidget()
        row = QHBoxLayout(corner)
        row.setContentsMargins(0, 0, 6, 0)
        row.setSpacing(2)
        self.layout_tabs = QTabBar()
        self.layout_tabs.setObjectName("layouts")
        self.layout_tabs.setDrawBase(False)
        self.layout_tabs.setExpanding(False)
        self.layout_tabs.setFocusPolicy(Qt.NoFocus)
        self.layout_tabs.setToolTip(tr("佈局：面板的排法（右鍵：重設、覆寫、重新命名、刪除）"))
        self.layout_tabs.currentChanged.connect(self._layout_tab_switched)
        self.layout_tabs.setContextMenuPolicy(Qt.CustomContextMenu)
        self.layout_tabs.customContextMenuRequested.connect(self._layout_tab_menu)
        self.page_tabs = QTabBar()                     # 剪輯 | 聲音: the whole window's page (audio_page.py)
        self.page_tabs.setObjectName("pages")
        self.page_tabs.setDrawBase(False)
        self.page_tabs.setExpanding(False)
        self.page_tabs.setFocusPolicy(Qt.NoFocus)
        self.page_tabs.addTab(tr("剪輯"))
        self.page_tabs.addTab(tr("聲音"))
        self.page_tabs.addTab(tr("製圖"))
        self.page_tabs.currentChanged.connect(self.set_page)
        # (the pages along the bottom, in the middle, as DaVinci Resolve's: a bar of its own above the status bar)
        self.page_bar = QToolBar("pages")
        self.page_bar.setObjectName("pagebar")
        self.page_bar.setMovable(False)
        self.page_bar.setFloatable(False)
        self.page_bar.setContextMenuPolicy(Qt.PreventContextMenu)
        self.lock_btn = lock = self.tool("lock", tr("鎖定版面"), lambda *_a: self.page_panels().toggle_locked(), True)
        lock.setIconSize(QSize(14, 14))
        lock.setFocusPolicy(Qt.NoFocus)
        for part in ("left", self.page_tabs, "right", lock):     # (the lock at the bar's right end, out of the pages' way)
            if isinstance(part, str):
                gap = QWidget()
                gap.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
                self.page_bar.addWidget(gap)
            else:
                self.page_bar.addWidget(part)
        self.panels.lockedChanged.connect(lambda _on: self._show_lock())
        self._show_lock()
        self.addToolBar(Qt.BottomToolBarArea, self.page_bar)
        row.addWidget(self.layout_tabs)
        self.layout_plus = plus = self.tool("plus", tr("把目前的排法存成新佈局（存在 KiaseCut/preset/layout）"), self.save_layout_as)
        plus.setIconSize(QSize(14, 14))
        row.addWidget(plus)
        self.layout_corner = corner                      # (PySide would delete it with this function's locals)
        corner.hide()
        m = keyed(self.menuBar().addMenu(tr("檢視(&V)")))
        self.view_actions = {}

        def toggle(key, text, fn, default):
            a = QAction(tr(text), self)
            a.setCheckable(True)
            a.setChecked(str(self.settings().value(key, "true" if default else "false")).lower() in ("true", "1"))
            shortcuts.bind(shortcuts.id_of(text), a)
            a.toggled.connect(lambda on: (self.settings().setValue(key, "true" if on else "false"), fn(on)))
            m.addAction(a)
            self.view_actions[key] = a
        toggle("show_rulers", N_("標尺"), self.preview.set_rulers, False)
        toggle("show_grid", N_("格線"), lambda on: self.preview.set_grid(show=on), False)
        toggle("snap_grid", N_("吸附到格線"), lambda on: self.preview.set_grid(snap=on), False)
        toggle("snap_guides", N_("吸附到參考線"), lambda on: self.preview.set_grid(snap_guides=on), True)
        add(m, N_("格線間距…"), self.ask_grid_size)
        add(m, N_("清除所有參考線"), lambda: self.on_guides({"x": [], "y": []}))
        grid = int(self.settings().value("grid_size", 50) or 50)
        self.preview.set_grid(show=self.view_actions["show_grid"].isChecked(), size=grid,
                              snap=self.view_actions["snap_grid"].isChecked(), snap_guides=self.view_actions["snap_guides"].isChecked())
        self.preview.set_rulers(self.view_actions["show_rulers"].isChecked())
        m = keyed(self.menuBar().addMenu(tr("播放(&P)")))
        add(m, N_("標記入點"), lambda: self.set_mark("in"))
        add(m, N_("標記出點"), lambda: self.set_mark("out"))
        add(m, N_("清除入出點"), lambda: self.set_mark(None))
        add(m, N_("新增時間線標記（選了軌道時：靜音）"), self.marker_or_mute)
        add(m, N_("自動吸附"), lambda: self.snap_btn.toggle())
        add(m, N_("跟隨播放頭"), lambda: self.follow_btn.toggle())
        add(m, N_("設定 / 取消為參考軌道"), self.toggle_reference)
        add(m, N_("隱藏 / 顯示軌道"), lambda: self.toggle_track_switch("hidden"))
        add(m, N_("鎖定 / 解除鎖定軌道"), lambda: self.toggle_track_switch("locked"))
        m.addSeparator()
        add(m, N_("上一個剪輯點"), lambda: self.jump_edit(-1))
        add(m, N_("下一個剪輯點"), lambda: self.jump_edit(1))
        add(m, N_("後退一秒"), lambda: self.step(-round(self.fps)))
        add(m, N_("前進一秒"), lambda: self.step(round(self.fps)))
        add(m, N_("上一個關鍵幀"), lambda: self.jump_key(-1))
        add(m, N_("下一個關鍵幀"), lambda: self.jump_key(1))
        m.addSeparator()
        add(m, N_("播放入出點區段"), self.play_mark_range)
        add(m, N_("錄音"), lambda: self.record.toggle())
        m.addSeparator()
        add(m, N_("時間軸放大"), lambda: self.timeline.zoom_by(1.25, self.pos / self.fps))
        add(m, N_("時間軸縮小"), lambda: self.timeline.zoom_by(0.8, self.pos / self.fps))
        add(m, N_("時間軸縮放至適合"), lambda: self.timeline.zoom_fit())
        add(m, N_("時間軸縮放至整個專案"), lambda: self.timeline.zoom_fit())
        m.addSeparator()
        add(m, N_("全螢幕預覽"), self.toggle_fullscreen)
        add(m, N_("返回上一層"), self.leave_compound)
        m = keyed(self.menuBar().addMenu(tr("說明(&H)")))
        add(m, N_("離線維基"), self.open_wiki)
        add(m, N_("效果寫法說明…"), self.show_filter_doc)
        # the keys that have no menu item (play / step / jump / J K L): the window's own actions, their keys the registry's
        for cid, fn, app_wide, careful in (
                ("play.toggle", self.toggle_play, True, False), ("play.back", lambda: self.step(-1), False, None),
                ("play.forward", lambda: self.step(1), False, None), ("play.start", lambda: self.seek(0), False, None),
                ("play.end", lambda: self.seek(self.length - 1), False, None),
                ("play.slower", lambda: self.cycle_play_rate(-1), False, True), ("play.pause", self.pause_playback, False, True),
                ("play.faster", lambda: self.cycle_play_rate(1), False, True)):
            a = QAction(self)
            shortcuts.bind(cid, a)
            a.setShortcutContext(Qt.ApplicationShortcut if app_wide else Qt.WindowShortcut)
            if careful is None:
                a.triggered.connect(fn)
            elif careful:                                # (not while a number is typed: a field takes the letter)
                a.triggered.connect(lambda *_a, fn=fn: not self._editing_shortcut_field() and QApplication.activeModalWidget() is None and fn())
            else:
                a.triggered.connect(lambda *_a, fn=fn: QApplication.activeModalWidget() is None and fn())
            self.addAction(a)
        appevents.watch(self, (QEvent.ShortcutOverride,), self.eventFilter)
        appevents.watch(self, (QEvent.ShortcutOverride,), self._global_undo_keys, first=True)
        appevents.watch(self, (QEvent.ShortcutOverride,), self._clip_keys_guard)
        appevents.watch(self, (QEvent.Enter,), self._hover_focus)
        appevents.watch(self, (QEvent.MouseButtonPress,), self._click_out_of_field)
        appevents.watch(self, (QEvent.KeyPress,), self._esc_out_of_field)
        appevents.watch(self, (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseMove, QEvent.Wheel,
                               QEvent.KeyPress, QEvent.TouchBegin, QEvent.TouchUpdate), self._note_input, first=True)
        appevents.watch(self, (QEvent.ShortcutOverride, QEvent.KeyPress), self._tab_key)

    def _tab_key(self, obj, e):
        """Tab over the timeline or the preview (as the node editor's, and Blender's): into the selected compound, a group
        opens or folds, else back to the level above. Not while words or numbers are typed, nor in another window."""
        if e.key() != Qt.Key_Tab or e.modifiers() & ~Qt.KeypadModifier or not isinstance(obj, QWidget) \
                or obj.window() is not self or not self.proj or QApplication.mouseButtons():
            return False
        if not (self.timeline.underMouse() or self.preview.underMouse()) or self.preview.text_box is not None:
            return False
        if escapekey.typing() is not None:
            return False
        if e.type() == QEvent.KeyPress:
            self.tab_level()
        e.accept()
        return True

    def tab_level(self):
        tl = self.timeline
        c = tl.selected if len(tl.selected_ids) == 1 else None
        if c is not None and project.is_group(c):
            tl.toggle_group(c)
        elif c is not None and c["type"] == "compound":
            self.on_clip_action("enter", c["id"])
        elif self.path_ids:
            self.leave_compound()

    def _note_input(self, _obj, e):
        """The user is at work: the RAM preview's drawing ahead waits (player.Worker.user_input). A mouse only moving
        over the window is not that."""
        if e.type() != QEvent.MouseMove or e.buttons() != Qt.NoButton:
            self.player.worker.user_input()
        return False

    def _hover_focus(self, obj, e):
        """The panel under the mouse has the keyboard focus (as Hyprland's focus follows mouse, and Blender's areas) - except
        while words or a number are being typed: the field keeps it wherever the pointer goes, until Esc or a click outside."""
        if not isinstance(obj, QWidget) or not obj.isVisible() or QApplication.mouseButtons() or QApplication.activePopupWidget()                 or QApplication.activeModalWidget() is not None or escapekey.typing() is not None:
            return False
        self._focus_panel(obj)
        return False

    def _focus_panel(self, obj):
        """The focus to the panel obj is in, when it is not there yet: the preview, timeline and node editor themselves, any
        other panel by its own first widget that takes focus, else nobody holds it and the keys are the window's."""
        dock = obj
        while dock is not None and not isinstance(dock, Dock):
            dock = dock.parentWidget()
        if dock is None or obj.window() is not QApplication.activeWindow():
            return
        w = QApplication.focusWidget()
        if w is not None and (w is dock or dock.isAncestorOf(w)):
            return                                          # (it is in this panel already)
        if w is not None:
            w.clearFocus()
        inner = dock.widget()
        target = next((x for x in (self.preview, self.timeline, self.nodes) if x is inner or inner is not None and inner.isAncestorOf(x)),
                      None)
        if target is None and inner is not None and inner.focusPolicy() != Qt.NoFocus:
            target = inner
        if target is not None:
            if target.focusPolicy() == Qt.NoFocus:
                target.setFocusPolicy(Qt.ClickFocus)
            target.setFocus(Qt.MouseFocusReason)

    def _click_out_of_field(self, obj, e):
        """A click outside the field being typed in leaves it - on something that takes no focus too (the preview's bars, a
        panel's empty space, a label). The menus and the Android bar keep it: their copy / paste are for the field."""
        if not isinstance(obj, QWidget) or QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
            return False
        w = escapekey.typing()                              # (Qt has moved the focus already when what is clicked takes it)
        if w is not None and getattr(w, "keeps_click", lambda *_a: False)(obj, e):
            return False                                    # (the words typed on the preview, clicked in the picture)
        if w is None or obj is w or w.isAncestorOf(obj)                 or obj.window() is w.window() and w.rect().contains(w.mapFromGlobal(e.globalPosition().toPoint())):
            return False
        if self._on_proxied_field(w, obj, e):
            return False
        o = obj
        while o is not None:
            if isinstance(o, (QMenuBar, QMenu, androidbar.AndroidBar)):
                return False
            o = o.parentWidget()
        w.clearFocus()
        self._focus_panel(obj)
        return False

    @staticmethod
    def _on_proxied_field(w, obj, _e):
        """Whether obj is inside a widget shown through a proxy in view w's scene (a node's words box: escapekey.typing() gives the
        view for it, and a click in the box reaches the box's own widgets, which are no children of the view)."""
        if not isinstance(w, QGraphicsView) or w.scene() is None:
            return False
        o = obj
        while o is not None:
            proxy = o.graphicsProxyWidget()
            if proxy is not None:
                return proxy.scene() is w.scene()
            o = o.parentWidget()
        return False

    def _esc_out_of_field(self, _obj, e):
        """After Esc has left a field (escapekey) the panel under the mouse takes the focus, without the mouse having to leave
        it and come back."""
        if e.key() == Qt.Key_Escape and not e.modifiers() and escapekey.typing() is not None:
            QTimer.singleShot(20, self._focus_under_mouse)          # (after the field was left)
        return False

    def _focus_under_mouse(self):
        under = QApplication.widgetAt(QCursor.pos())
        if under is None or escapekey.typing() is not None or QApplication.mouseButtons() or QApplication.activePopupWidget()                 or QApplication.activeModalWidget() is not None:
            return
        self.panels.eventFilter(under, QEvent(QEvent.Enter))        # (that panel is the one in use again too)
        self._focus_panel(under)

    def _global_undo_keys(self, obj, e):
        """復原 / 重做 are global: a field takes Ctrl+Z / Ctrl+Y only while it has something of its own to undo / redo (the words being
        typed in it); otherwise - a number box that was just set, a list, a button, another window - they are the project's."""
        key, mods = e.key(), e.modifiers()
        if not mods & Qt.ControlModifier or key not in (Qt.Key_Z, Qt.Key_Y) or QApplication.activeModalWidget() is not None:
            return False
        w = escapekey.typed_in() or QApplication.focusWidget()          # (a node's words: the field inside the node editor's view)
        if isinstance(w, QAbstractSpinBox):
            w = w.lineEdit()
        redo = key == Qt.Key_Y or bool(mods & Qt.ShiftModifier)
        if isinstance(w, QLineEdit):
            own = w.isRedoAvailable() if redo else w.isUndoAvailable()
        elif isinstance(w, (QPlainTextEdit, QTextEdit)):
            own = w.document().isRedoAvailable() if redo else w.document().isUndoAvailable()
        else:
            return False
        return not own           # (taken, not accepted: the key goes on to the shortcut)

    CLIP_REMOVING = ("edit.delete", "edit.ripple_delete", "edit.cut")

    def clip_keys_here(self):
        """Whether the keys that remove clips (刪除, 波紋刪除, 剪下) belong to the timeline now: the focus is on the timeline,
        the preview (not while words are typed on it), the layer panel, or on nothing that has keys of its own. A node editor,
        a curve, a field, a library list... keep them for themselves."""
        w = QApplication.focusWidget()
        if w is None:
            return True
        if self.preview.text_box is not None and (w is self.preview or self.preview.isAncestorOf(w)):
            return False
        for ok in (self.timeline, self.preview, self.layers):
            if w is ok or ok.isAncestorOf(w):
                return not isinstance(w, (QLineEdit, QAbstractSpinBox, QPlainTextEdit, QTextEdit, QComboBox))
        o = w
        while o is not None and o is not self:           # (a panel of a dock keeps its keys; the window's own widgets do not)
            if isinstance(o, Dock):
                return False
            o = o.parentWidget()
        return not isinstance(w, (QLineEdit, QAbstractSpinBox, QPlainTextEdit, QTextEdit, QComboBox))

    def _clip_keys_guard(self, obj, e):
        """The window's delete / cut shortcuts do not fire from another editor: its widget gets the key as it is."""
        w = QApplication.focusWidget()
        if e.type() != QEvent.ShortcutOverride or QApplication.activeModalWidget() is not None \
                or w is None or w.window() is not self:  # (not another window's keys: a floating panel, another editor window)
            return False
        if not any(shortcuts.matches(cid, e.key(), e.modifiers()) for cid in self.CLIP_REMOVING):
            return False
        if not self.clip_keys_here():
            e.accept()                                   # (the focus widget takes it as a key press, the action does not fire)
        return False

    def eventFilter(self, obj, e):
        # ↑ / ↓ (剪輯點) stay with a focused widget that steps with them: a number field, a
        # menu box, a slider, a list
        if (e.type() == QEvent.ShortcutOverride and e.key() in (Qt.Key_Up, Qt.Key_Down)
                and not e.modifiers() & ~Qt.KeypadModifier
                and isinstance(QApplication.focusWidget(), (QAbstractSpinBox, QComboBox, QAbstractSlider, QAbstractItemView))):
            e.accept()
        return False

    def _update_title(self):
        name = (workspace.title_of(self.proj, self.path) or tr("未儲存的新專案")) if self.proj else ""
        self.setWindowTitle("KiaseCut" + (f" — {name}" if name else "") + (" *" if self.dirty else ""))
        self.library.set_origin("", self.root or "")

    def _update_buttons(self):
        h = self.history
        self.buttons["undo"].setEnabled(bool(h and h.undo_stack))
        self.buttons["redo"].setEnabled(bool(h and h.redo_stack))
        has = self.proj is not None
        for k in ("split", "text"):
            self.buttons[k].setEnabled(has)
        self.buttons["delete"].setEnabled(has and self.timeline.selected is not None)
        if getattr(self, "android_bar", None):
            self.android_bar.refresh()

    def current_tab(self):
        """The tab the editor shows: "new:<n>" for a blank tab, "cmp:<id>" for a compound
        open in a tab of its own, else the open timeline's id."""
        if self.blank_tab and self.blank_tab in (self.open_tls or []):
            return self.blank_tab
        if self.path_ids and self.path_ids[0].startswith(OPEN_PREFIX) and self.path_ids[0] in (self.open_tls or []):
            return self.path_ids[0]
        return self.proj["active_timeline"]

    @staticmethod
    def _is_tl_tab(key):
        return not key.startswith(OPEN_PREFIX) and not key.startswith(BLANK_PREFIX)

    def add_blank_tab(self):
        """Open a new blank tab where the user can pick a timeline or compound to open."""
        if not self.proj:
            return
        if self.open_tls is None:
            self.open_tls = [k for k, _ in project.timelines(self.proj)]
        self._blank_seq = getattr(self, "_blank_seq", 0) + 1
        key = f"{BLANK_PREFIX}{self._blank_seq}"
        self.open_tls.append(key)
        self.open_tab(key)

    def _refresh_blank_page(self):
        """Fill the blank tab's picker with the project's timelines and compounds."""
        self.blank_list.clear()
        if not self.proj:
            return
        still = self.page_rules.drawing()                # (the 製圖 page: only pictures are opened there)
        for k, tl in () if still else project.timelines(self.proj):
            it = QListWidgetItem("🎬 " + (tl.get("name") or tr("時間線")))
            it.setData(Qt.UserRole, k)
            self.blank_list.addItem(it)
        hidden = project.group_compounds(self.proj)
        comps = sorted(((k, v) for k, v in (self.proj.get("compounds") or {}).items()
                        if k not in hidden and not v.get("fit") and (v.get("static") or not still)),
                       key=lambda kv: kv[1].get("name") or "")
        for k, comp in comps:
            prefix = components.ICON + " " if components.is_component(comp) else "◧ " if comp.get("static") else "▣ "
            it = QListWidgetItem(prefix + (comp.get("name") or tr("複合片段")))
            it.setData(Qt.UserRole, k)
            self.blank_list.addItem(it)

    def _update_timeline_tabs(self):
        """One tab per open timeline, compound, or blank tab - each with an X (closing hides
        the tab, the timeline or compound stays in the project and in the compound list).
        The open timeline always has a tab."""
        self._tabs_updating = True
        while self.tl_tabs.count():
            self.tl_tabs.removeTab(0)
        if self.proj:
            ids = [k for k, _ in project.timelines(self.proj)]
            comps = self.proj.get("compounds", {})
            if self.open_tls is None:
                self.open_tls = list(ids)
            self.open_tls = [t for t in self.open_tls if t in ids or
                             (t.startswith(OPEN_PREFIX) and t[len(OPEN_PREFIX):] in comps) or
                             t.startswith(BLANK_PREFIX)]
            if self.proj["active_timeline"] not in self.open_tls:
                self.open_tls.append(self.proj["active_timeline"])
            many = len(self.open_tls) > 1
            current = self.current_tab()
            shown = self.open_tls
            if self.retouch_open:                        # (the 製圖 page: only pictures, i.e. static compounds)
                shown = [t for t in shown if t.startswith(OPEN_PREFIX) and comps[t[len(OPEN_PREFIX):]].get("static")]
            many = len(shown) > 1
            for key in shown:
                if key.startswith(BLANK_PREFIX):
                    name, tip = tr("新分頁"), tr("關閉這個分頁")
                elif key.startswith(OPEN_PREFIX):
                    comp = comps[key[len(OPEN_PREFIX):]]
                    name = ("◧ " if comp.get("static") else "⧉ ") + (comp.get("name") or tr("複合片段"))
                    tip = tr("關閉這個分頁（複合片段保留）")
                else:
                    name, tip = project.timeline(self.proj, key)["name"], tr("關閉這個分頁（內容保留，可從「複合片段」重新打開）")
                i = self.tl_tabs.addTab(name)
                self.tl_tabs.setTabData(i, key)
                close = self.tool("close", tip, lambda _=False, t=key: self.close_timeline(t))
                close.setIconSize(QSize(12, 12))
                close.setFixedSize(18, 18)
                self.tl_tabs.setTabButton(i, QTabBar.RightSide, close)
                close.setVisible(many)                    # (setTabButton shows it)
                if key == current:
                    self.tl_tabs.setCurrentIndex(i)
        self._tabs_updating = False

    def close_timeline(self, tid):
        """Close a tab (a timeline's, a compound's, or a blank tab); the one before / after it
        opens if it was the one shown."""
        if not self.proj or self.open_tls is None or len(self.open_tls) < 2 or tid not in self.open_tls:
            return
        shown = self.current_tab() == tid
        i = self.open_tls.index(tid)
        rest = [t for t in self.open_tls if t != tid]
        if self._is_tl_tab(tid) and not any(self._is_tl_tab(t) for t in rest):
            return                                       # a timeline must keep a tab
        if shown:                                        # show the tab before it first
            self.open_tab(rest[max(0, i - 1)])
        if tid == self.proj["active_timeline"]:          # (a compound/blank tab is shown: its timeline goes)
            edit.open_timeline(self.proj, next(t for t in rest if self._is_tl_tab(t)))
            self.dirty = True
        self.open_tls = rest
        self._update_timeline_tabs()
        if self.audio_page_open():                       # (the tab beside it may be a picture's)
            self.page_rules.leave_picture()
            self.page_rules.forget()                     # (nobody was looking at it)

    def _tab_switched(self, i):
        if not self._tabs_updating and i >= 0:
            self.open_tab(self.tl_tabs.tabData(i))

    def open_in_tab(self, ref):
        """Open a compound (or timeline) in a tab of its own (added when it has none, or
        replacing the current blank tab)."""
        if not self.proj:
            return
        key = ref if self.is_fit(ref) else OPEN_PREFIX + ref
        if key.startswith(OPEN_PREFIX) and ref not in self.proj.get("compounds", {}):
            return
        if self.open_tls is None:
            self.open_tls = [k for k, _ in project.timelines(self.proj)]
        was_blank = self.blank_tab if (self.blank_tab and self.blank_tab in self.open_tls) else None
        if was_blank:
            self.blank_tab = None
            if key in self.open_tls:
                self.open_tls.remove(was_blank)
            else:
                self.open_tls[self.open_tls.index(was_blank)] = key
        elif key not in self.open_tls:
            self.open_tls.append(key)
        self.open_tab(key, force=bool(was_blank))
        self.page_rules.picture_opened()

    def open_tab(self, key, force=False):
        """Show a tab: a timeline (as it was left), a compound opened by itself, or a blank tab."""
        if not self.proj:
            return
        cur = self.current_tab()
        if key == cur and not force:
            self._update_timeline_tabs()
            return
        self.settle()                                    # (... and of the level it was typed in)
        self.page_rules.leaving()
        self.page_rules.forget()
        if not cur.startswith(BLANK_PREFIX) and not force:
            self.tl_views[cur] = self.level_view()
        if key.startswith(BLANK_PREFIX):
            self.blank_tab = key
            self.player.worker.set_playing(False)
            self._refresh_blank_page()
            self.lower_stack.setCurrentIndex(2)
            self.static_btn.setVisible(False)
            self.tl_params.setVisible(False)
            self._update_crumb()
            self._update_title()
            return
        self.blank_tab = None
        if key.startswith(OPEN_PREFIX):
            v = self.tl_views.get(key) or {}
            self.path_ids = [key]
            try:
                pos = max(0, int(v.get("pos", 0)))
            except (TypeError, ValueError):
                pos = 0
            self._switch_level(pos)
            if v.get("px_per_s"):
                self.timeline.set_view_state(v)
                self.follow = False
        else:
            if key != self.proj["active_timeline"]:
                edit.open_timeline(self.proj, key)
                self.dirty = True
            self.path_ids = []
            self.open_view(self.tl_views.get(key, {}))
        self._update_title()

    def is_fit(self, kid):
        """Whether compound kid is a fit one (what a timeline was): it opens as the root, in a tab of its own."""
        return bool(self.proj and ((self.proj.get("compounds") or {}).get(kid) or {}).get("fit"))

    def switch_timeline(self, tl_id):
        """Open another timeline of the project (not an edit: undo does not step through it)."""
        if not self.proj or (tl_id == self.proj["active_timeline"] and self.current_tab() == tl_id):
            return
        self.open_in_tab(tl_id)

    def level_view(self):
        """Where the open timeline is looked at: playhead, open compounds, scroll, zoom,
        track heights."""
        v = dict(self.timeline.view_state(), pos=self.pos)
        if self.path_ids:
            v["path"] = list(self.path_ids)
        return v

    def view_state(self):
        """Every timeline's level_view, stored in the project file when it is saved."""
        tls = dict(self.tl_views)
        cur = self.current_tab()
        if not cur.startswith(BLANK_PREFIX):
            tls[cur] = self.level_view()
        out = {"vzoom": round(self.timeline.vzoom, 4), "timelines": tls}
        tabs = [t for t in (self.open_tls or []) if not t.startswith(BLANK_PREFIX)]
        if tabs:
            out["tabs"] = tabs
        if cur.startswith(OPEN_PREFIX):                  # (a compound edited in a tab of its own: the one to come back to)
            out["current"] = cur
        if self.fps != self.proj["fps"]:
            out["edit_fps"] = self.fps
        tbs = {k: dict(tb) for k, tb in self.timebases.items() if tb != timebase_of(None)}
        if tbs:
            out["timebases"] = tbs
        out["workspace"] = self.workspace_state()
        return out

    def workspace_state(self):
        """The workspace (工作區): the layout and where its panels are, the selected clips, how the node editor
        is looked at - stored with the project, put back when it is opened."""
        ws = {"nodes": self.nodes.view_state()}
        design = layouts.builtin_key(RETOUCH)
        if self.retouch_open:        # (on the 製圖 page: the 剪輯 page's layout is what it left when it came here, the page itself is stored apart)
            edit_key = getattr(self, "_edit_layout", None) or layouts.builtin_key("edit")
            kept = self._live_layout(edit_key)
            ws["layout"] = edit_key
            if kept is not None:
                ws["panels"] = layouts.pack(*kept)
            ws["retouch"] = layouts.pack(self.panels.state(), self.panels.closed())
            ws["page"] = "retouch"
        else:
            if self.layout_key:
                ws["layout"] = self.layout_key
            ws["panels"] = layouts.pack(self.panels.state(), self.panels.closed())
            kept = self._live_layout(design)
            if kept is not None:
                ws["retouch"] = layouts.pack(*kept)
        if self.audio_page_open():
            ws["page"] = "audio"
        full = self.panels.maximized_key()
        if full:
            ws["maximized"] = full                       # (the panel filling the window, e.g. the node editor)
        ids = [c["id"] for c in self.timeline.selected_clips_primary_first()]
        if ids:
            ws["selected"] = ids
        return ws

    def restore_workspace(self, ws):
        """Put the workspace back as workspace_state() left it (what is gone is left out)."""
        if not isinstance(ws, dict):
            return
        self.set_page(0)                                 # (this project's own page is put back below)
        self.panels.restore_fullscreen()
        key = ws.get("layout")
        if isinstance(key, str) and key in self.layout_keys() and key != self.layout_key:
            self.use_layout(key)
        if isinstance(ws.get("panels"), dict):
            try:
                got = layouts.unpack(ws["panels"])
                if self.page_rules.fits(*got):           # (not the 製圖 page's panels, from when 製圖 was a layout of the 剪輯 page: that keeps the one it has)
                    self.panels.restore(*self.page_rules.layout_here(*got))
            except ValueError:
                pass
        if isinstance(ws.get("retouch"), dict):          # the 製圖 page's panels, as this project left them
            try:
                layouts.unpack(ws["retouch"])
                self.settings().setValue("layout_live/" + layouts.builtin_key(RETOUCH), json.dumps(ws["retouch"]))
            except ValueError:
                pass
        if ws.get("page") == "retouch":
            self.page_tabs.setCurrentIndex(2)
        elif ws.get("page") == "audio":
            self.set_page(1)
        full = ws.get("maximized")
        if isinstance(full, str) and full in self.panels.docks and full not in self.panels.spec.bars \
                and (full != "layers" or self.page_rules.drawing()):
            self.panels.toggle_fullscreen(full)
        ids = ws.get("selected")
        if isinstance(ids, list) and ids:
            self.timeline.set_selection({str(i) for i in ids}, str(ids[0]))
        self.nodes.set_view_state(ws.get("nodes"))

    def open_view(self, v):
        """Open the active timeline as level_view() left it (a compound that is gone opens
        the timeline itself)."""
        path = v.get("path") if isinstance(v.get("path"), list) else []
        try:
            walk_path(self.proj, path)
        except (edit.EditError, KeyError, TypeError, AttributeError):
            path = []
        self.path_ids = list(path)
        try:
            pos = max(0, int(v.get("pos", 0)))
        except (TypeError, ValueError):
            pos = 0
        self._switch_level(pos)
        if v.get("px_per_s"):
            self.timeline.set_view_state(v)
            self.follow = False                          # (the saved scroll, not one around the playhead)

    def _timeline_menu(self, pos):
        i = self.tl_tabs.tabAt(pos)
        if i < 0:
            return
        tid = self.tl_tabs.tabData(i)
        menu = Menu(self)
        close_key = "window.close_tab" if tid == self.current_tab() else None      # (the key closes the tab in front)
        if tid.startswith(BLANK_PREFIX):
            a = shortcuts.hint(menu.addAction(tr("關閉分頁"), lambda: self.close_timeline(tid)), close_key)
            a.setEnabled(self.tl_tabs.count() > 1)
            menu.exec(self.tl_tabs.mapToGlobal(pos))
            return
        menu.addAction(tr("重新命名…"), lambda: self.timeline_action("rename", i))
        menu.addAction(tr("建立副本"), lambda: self.timeline_action("duplicate", i))
        if tid.startswith(OPEN_PREFIX):
            a = shortcuts.hint(menu.addAction(tr("關閉分頁"), lambda: self.close_timeline(tid)), close_key)
            a.setEnabled(self.tl_tabs.count() > 1)
        else:
            tl_count = len(project.timelines(self.proj)) if self.proj else 1
            a = shortcuts.hint(menu.addAction(tr("關閉時間線"), lambda: self.close_timeline(tid)), close_key)
            a.setEnabled(self.tl_tabs.count() > 1 and tl_count > 1)
            menu.addSeparator()
            a = menu.addAction(tr("刪除時間線"), lambda: self.timeline_action("delete", i))
            a.setEnabled(tl_count > 1)
        menu.exec(self.tl_tabs.mapToGlobal(pos))

    def timeline_action(self, action, i):
        if i >= 0:
            self.timeline_do(action, self.tl_tabs.tabData(i))

    def timeline_do(self, action, tid):
        if not self.proj or tid.startswith(BLANK_PREFIX):
            return
        if tid.startswith(OPEN_PREFIX):
            kid = tid[len(OPEN_PREFIX):]
            if action == "rename":
                self.rename_compound(kid)
            elif action == "duplicate":
                self.clone_compound_item(kid)
            return
        tl = project.timeline(self.proj, tid)
        if action == "rename":
            i = next((k for k in range(self.tl_tabs.count()) if self.tl_tabs.tabData(k) == tid), -1)
            name, ok = inplace.ask_name(self, tl["name"], (self.tl_tabs, self.tl_tabs.tabRect(i)) if i >= 0 else None)
            if ok:
                self.apply_root("重新命名時間線", edit.rename_timeline, tid, name)
        elif action == "duplicate":
            self.apply_root("複製時間線", lambda root: edit.add_timeline(root, copy_of=tid))
        elif action == "delete":
            if questions.question(self, "delete_timeline", tr("刪除時間線"), tr("刪除「{name}」和上面的片段？").format(name=tl['name'])):
                self.apply_root("刪除時間線", edit.delete_timeline, tid)

    def _update_crumb(self):
        self._update_timeline_tabs()
        if self.blank_tab:
            self.viewer_lbl.setText(tr("新分頁"))
            self.crumb.setText("")
            self.compounds.set_project(self.proj, [])
            self._update_library_tabs()
            self.back_btn.setVisible(False)
            return
        self.viewer_lbl.setText(project.timeline(self.proj)["name"] if self.proj else "")
        names = [project.timeline(self.proj)["name"] if self.proj else tr("主時間軸")]
        for c, node, _ref in walk_path(self.proj, self.path_ids) if self.proj else []:
            if c is None:                                # a compound opened by itself: no timeline around it
                names = [tr("複合片段：") + (node.get("name") or tr("複合片段"))]
                self.viewer_lbl.setText(names[0])
            else:
                names.append(c.get("name") or tr("複合片段"))
        self.crumb.setText(" › ".join(names) if self.path_ids else "")
        self.compounds.set_project(self.proj, self.path_ids)
        if self.project_transitions_page.widget is not None:
            self.project_transitions_page.widget.set_project(self.proj)
        self._update_library_tabs()
        self.back_btn.setVisible(bool(self.path_ids) and not (len(self.path_ids) == 1 and self.path_ids[0].startswith(OPEN_PREFIX)))
        key = self.level_key()
        if key != self.tb_key:                           # 時基 goes with the level shown
            self.tb_key = key
            self.set_timebase(self.timebases.get(key) or timebase_of(None), edited=False)

    def level_key(self):
        """The open level's id: the open compound's (or nested timeline's), else the open
        timeline's - what its 時基 is kept under."""
        if not self.proj:
            return None
        return self.open_kid() or self.proj["active_timeline"]

    # -- levels (main timeline / compound clips) ------------------------------------------------
    def container(self, root=None):
        """The tracks owner that is open: the project or a compound's content."""
        return container_of(self.proj if root is None else root, self.path_ids)

    def view(self):
        """Project-like dict for the open level, for the timeline and the preview build."""
        return level_view(self.proj, self.path_ids, self.container() if self.path_ids else None)

    def in_scene(self, c):
        """Whether clip c of the open level is drawn by a 攝影機: the level's own, or a group's that holds it (camera.py)."""
        v = self.view()
        if camera.on(v.get("camera")) or camera.on(self.proj.get("camera")) and not self.path_ids or camera.has_clips(v["tracks"]):
            return True
        return any(camera.on(g.get("camera")) and any(k is c or k.get("id") == c.get("id") for k in project.walk_clips(g["tracks"]))
                   for g in project.walk_clips(v["tracks"]) if project.is_group(g) and g.get("camera"))

    def enter_scene(self, c):
        """Go into group / compound clip c as a level of the path (its camera is that level's), at the time the playhead shows in it."""
        if project.is_static(c):
            inner = 0.0
        else:
            inner = c.get("source_start_us", 0) + (self.playhead_us() - c["start_us"]) * project.speed(c)
        self.page_rules.leaving()
        self.path_ids = list(self.path_ids) + [c["id"]]
        self._switch_level(max(0, round(inner / US * self.fps)))
        self.page_rules.picture_opened()

    def on_view3d_btn(self, on):
        """The 3D button: in a level that is not a scene but holds a group with its camera on, go into that group first (Esc comes back)."""
        if on and not self.preview.view3d.available():
            c = self.scene_group()
            if c is not None:
                self.enter_scene(c)
        self.view3d_btn.setChecked(self.preview.set_view3d(on))

    def _switch_level(self, pos, select=None):
        self.player.worker.set_playing(False)
        self.timeline.mark_in = self.timeline.mark_out = None      # selections belong to a level
        self.marks_changed()
        if self._level_key is not None and self.timeline.proj is not None:      # back to a level: as it was left
            self.level_zoom[self._level_key] = {k: v for k, v in self.timeline.view_state().items()
                                                if k in ("scroll_s", "px_per_s")}
        self._level_key = (self.current_tab(), tuple(self.path_ids))
        self.drops.follow()
        self.timeline.set_project(self.view())
        if self._level_key in self.level_zoom:
            self.timeline.set_view_state(self.level_zoom[self._level_key])
        if select is not None:
            self.timeline.select(select)
        self.pos = pos
        self.pending_seek = pos
        self._update_crumb()
        self.refresh_inspector()
        self.rebuild(changed=False)                      # (another level of the same project)

    # -- project ----------------------------------------------------------------------------------
    def cache_dir(self):
        if self.root:
            base = self.cache_base
            return workspace.cache_dir(self.root, base, workspace.cache_id(self.proj, self.root) if base else None)
        base = QStandardPaths.writableLocation(QStandardPaths.CacheLocation)
        key = hashlib.sha1(str(id(self.proj)).encode()).hexdigest()[:10]
        return os.path.join(base, "unsaved", key)

    def keep_workspace(self):
        """Closing a project with nothing unsaved: the workspace (page, layout, maximized panel, node editor view…)
        still goes into its file, so it opens as it was left. Only the view is new; no backup copy, last_saved stays."""
        if self.dirty or not self.proj or not self.path or not os.path.exists(self.path):
            return
        try:
            view = self.view_state()
        except Exception:                                # (never let this stop the project closing)
            return
        if view == self.proj.get("view"):
            return
        self.proj["view"] = view
        try:
            project.save(self.proj, self.path)
        except OSError as exc:
            self.statusBar().showMessage(tr("工作區沒存到專案檔：{exc}").format(exc=exc), 6000)

    # recent projects and settings live in the user's profile, not in a project
    SETTINGS = ("KiaseCut", "KiaseCut")
    OLD_SETTINGS = ("tesetoa", "tesetoa")           # the program's earlier name: carried over once

    def keep_setting(self, key, value):
        """settings().setValue(key, value) when it is another value: each write rewrites the whole settings file (~5 ms),
        and switching a page wrote the same panels several times."""
        s = self.settings()
        if s.value(key) != value:
            s.setValue(key, value)

    @property
    def vfx(self):
        """The built-in VFX page (made the first time it is shown or asked for)."""
        return self.vfx_page.get()

    @property
    def assets(self):
        """The built-in 素材 page (made the first time it is shown or asked for)."""
        return self.assets_page.get()

    def _make_vfx(self):
        panel = VfxPanel()
        panel.addClipRequested.connect(lambda ref: self.add_filter_clip(ref))
        panel.applyRequested.connect(self.apply_filter_to_selected)
        panel.docRequested.connect(self.show_filter_doc)
        if self._user_filters is not None:
            panel.set_user_filters(self._user_filters)
        return panel

    def _make_transitions(self):
        from .transition_library import TransitionLibrary
        panel = TransitionLibrary()
        panel.chosen.connect(self.use_transition)
        panel.editRequested.connect(self.edit_transition)
        return panel

    def _make_project_transitions(self):
        from .transition_library import ProjectTransitions
        panel = ProjectTransitions()
        panel.chosen.connect(self.use_transition)
        panel.editRequested.connect(self.edit_transition)
        panel.newRequested.connect(self.new_transition)
        panel.duplicateRequested.connect(lambda kid: self.apply_root("建立副本", edit.clone_compound, kid))
        panel.renameRequested.connect(self.rename_transition)
        panel.deleteRequested.connect(self.delete_transition)
        panel.saveRequested.connect(self.save_transition_to_library)
        panel.set_project(self.proj)
        return panel

    def _make_library_transitions(self):
        from .transition_library import LibraryTransitions
        panel = LibraryTransitions()
        panel.chosen.connect(self.use_transition)
        panel.editRequested.connect(self.edit_transition)
        panel.renameRequested.connect(self.rename_library_transition)
        panel.deleteRequested.connect(self.delete_library_transition)
        panel.folderRequested.connect(lambda: self.ulib and self.reveal_path(userlib.transitions_dir(self.ulib.root)))
        panel.set_root(self.ulib.root if self.ulib else None)
        return panel

    def _make_assets(self):
        panel = AssetsPanel()
        panel.addRequested.connect(lambda ident: self.place_asset(ident, *self.add_spot()))
        return panel

    def settings(self):
        s = QSettings(*self.SETTINGS)
        if not s.allKeys():
            old = QSettings(*self.OLD_SETTINGS)
            for k in old.allKeys():
                s.setValue(k, old.value(k))
            s.sync()
        return s

    def thumbnail_from_frame(self):
        """The frame the preview shows becomes the project's thumbnail: drawn afresh, whole and
        without what is there for editing; while the preview is locked (nothing is computed then),
        the picture it is frozen on, as it is."""
        if not self.proj or not self.path:
            QMessageBox.information(self, tr("專案縮圖"), tr("先儲存專案，才能替它做縮圖。"))
            return
        if project.thumbnail_compound(self.proj) is not None:
            QMessageBox.information(self, tr("專案縮圖"), tr("這個專案有「{THUMBNAIL}」靜態複合片段，縮圖會用它的畫面。\n要改用目前的畫面，先把它改名或刪掉。").format(THUMBNAIL=project.THUMBNAIL))
            return
        said = tr("已把目前的畫面設為專案縮圖")
        if self.preview_lock.on:
            try:
                thumbnail.save_image(self.preview.canvas_image(), self.path)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, tr("專案縮圖"), str(exc))
                return
            self.statusBar().showMessage(said, 4000)
            return
        view = self.snapshot(typing=False, ghost=False, shared=True)
        view["selected"] = []                          # (空物體 show only while selected)
        view.pop("matte_preview", None)
        view.pop("thumbs", None)
        if self.player.worker.playing:
            self.statusBar().showMessage(tr("停止播放後存成縮圖"), 4000)
        self.draw_thumbnail(view, self.pos, self.path, said)

    def open_tool(self, kind):
        """工具: the cubic-bezier editor, the palette or the batch cropper, in a window of its own (one of each)."""
        tools = self.__dict__.setdefault("_tools", {})
        w = tools.get(kind)
        if w is None:
            from .batchcrop import BatchCropTool
            from .tools import BezierTool, PaletteTool
            w = tools[kind] = {"bezier": BezierTool, "palette": PaletteTool, "batchcrop": BatchCropTool}[kind](self.app_root)
        else:
            w.fill()
        if sys.platform == "android" or os.environ.get("KIASECUT_TOOL_COVER"):      # (fullscreen: over the window, not a window of its own)
            from .tools import ToolCover
            covers = self.__dict__.setdefault("_tool_covers", {})
            cover = covers.get(kind)
            if cover is None:
                cover = covers[kind] = ToolCover(self, w)
            cover.present()
            return
        w.show()
        w.raise_()
        w.activateWindow()

    def make_wiki_demos(self):
        """The wiki's 示範圖 are drawn by the program itself (not kept in the repo): at the first start, and again when a filter or a sample
        picture changed, in a process of its own (wikibuild) so the window does not wait; the open wiki page is shown again when they are done."""
        from .. import wikidemo
        if sys.platform == "android" or os.environ.get("KIASECUT_NO_WIKI_DEMOS") or wikidemo.current() or self.__dict__.get("_demo_proc"):
            return
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONPATH", os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) + os.pathsep + env.value("PYTHONPATH"))
        proc = self._demo_proc = QProcess(self)
        proc.setProcessEnvironment(env)
        proc.setProcessChannelMode(QProcess.MergedChannels)

        def done(*_):
            self._demo_proc = None
            proc.deleteLater()
            w = self.__dict__.get("_wiki")
            if w is not None:
                w.show_page(w.page, remember=False)
        proc.finished.connect(done)
        proc.errorOccurred.connect(done)
        proc.start(sys.executable, ["-m", "kiasecut.wikibuild"])

    def offer_start_guide(self):
        """The first start only: 要不要看入門？ (the wiki's first level). Asked once, whatever the answer (設定 keeps it)."""
        s = self.settings()
        if str(s.value("asked_start_guide", "")).lower() in ("true", "1"):
            return
        s.setValue("asked_start_guide", "true")
        box = QMessageBox(QMessageBox.Question, tr("第一次使用 KiaseCut"),
                          tr("要不要先看「入門」？從來沒剪過片也看得懂：剪片是什麼、畫面上有什麼，一步步做出第一支影片。\n\n之後隨時可以按 F1（說明 ▸ 離線維基）再打開。"),
                          parent=self)
        yes = box.addButton(tr("看入門"), QMessageBox.AcceptRole)
        box.addButton(tr("不用"), QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is yes:
            self.open_wiki("sec:start")

    def open_wiki(self, page=None):
        """說明: the wiki window (one), or over the whole window on Android as the tools are; page: the page it shows (a wiki page id)."""
        w = self.__dict__.get("_wiki")
        if w is None:
            from .wiki_window import WikiWindow
            w = self._wiki = WikiWindow(self.settings, open_settings=lambda page, field: self.open_settings(self._wiki, page, field))
        if page:
            w.show_page(page)
        if sys.platform == "android" or os.environ.get("KIASECUT_TOOL_COVER"):
            from .tools import ToolCover
            cover = self.__dict__.get("_wiki_cover")
            if cover is None:
                cover = self._wiki_cover = ToolCover(self, w)
            cover.present()
            return
        w.show()
        w.raise_()
        w.activateWindow()

    def prewarm_busy(self):
        """Whether prewarming is to wait (asked from its thread: plain values only are read)."""
        return bool(self.closing or self.player.worker.at_work() or self.status.compiling)

    # the shaders of the project's node effects are compiled by the first picture; a bar tells what is going on ------------
    def show_compile_progress(self, proj):
        """A progress window while the node effects' shaders (which no engine has compiled yet) are compiled; it closes once
        the picture that needed them is shown."""
        self.close_compile_progress()
        try:
            todo = {k: n for k, n in nodegraph.programs_needed(proj).items() if k not in fx.compiled}
        except Exception:
            return
        if not todo:
            return
        dlg = QProgressDialog(tr("正在編譯節點的 shader…"), None, 0, len(todo), self)
        dlg.setWindowTitle(tr("開啟專案"))
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setValue(0)
        self.compile_dialog = dlg
        self.compile_todo = set(todo)
        self.compile_done = 0
        self.compile_seen = 0                                 # (compiles since it opened: a picture of the project before shows nothing of them)
        self.compile_busy = False                             # (a compile is going on now)
        self.compile_since = time.monotonic()                 # (the last thing that happened to the compiles)
        QTimer.singleShot(500, lambda dlg=dlg: self.compile_idle(dlg))
        dlg.show()
        QApplication.processEvents()                          # (painted before the project's own opening keeps the thread busy)
        QTimer.singleShot(180_000, self.close_compile_progress)       # (a driver that never answers does not keep the window)

    def _tell_compile(self, name, finished):
        try:
            self.shaderCompile.emit(name, finished)
        except RuntimeError:                                  # (this window is gone)
            if self._tell_compile in fx.compile_listeners:
                fx.compile_listeners.remove(self._tell_compile)

    def on_shader_compile(self, name, finished):
        dlg = self.compile_dialog
        if dlg is None:
            return
        self.compile_seen += finished
        self.compile_busy = not finished
        self.compile_since = time.monotonic()
        if finished:
            self.compile_done = min(dlg.maximum(), self.compile_done + 1)
            dlg.setValue(self.compile_done)
        else:
            dlg.setLabelText(tr("正在編譯節點的 shader…（{compile_done}／{v}）\n{name}").format(compile_done=self.compile_done, v=dlg.maximum(), name=name))

    def compile_idle(self, dlg):
        """The window waits for the picture that needs the shaders; the picture at the playhead may need none of the project's
        (it is shown at once, and no compile comes after it): nothing compiling and nothing happened for COMPILE_GRACE closes it."""
        if dlg is not self.compile_dialog:
            return
        if not self.compile_busy and time.monotonic() - self.compile_since > COMPILE_GRACE:
            self.close_compile_progress()
        else:
            QTimer.singleShot(500, lambda: self.compile_idle(dlg))

    def close_compile_progress(self):
        dlg, self.compile_dialog = self.compile_dialog, None
        if dlg is not None:
            dlg.close()
            dlg.deleteLater()

    def set_project(self, proj):
        """Whether it was opened (False: the user chose not to, over its missing media)."""
        root = workspace.root_of(self.path) if self.path else None
        if root:                            # built-in assets are drawn again rather than looked for
            assets.move_models(proj, workspace.media_dir(root))
            assets.restore_project(proj, workspace.media_dir(root))
        if not self.relink(proj):
            return False
        turned = self.uprights.opening(proj, self.path)
        self.root = root
        if self.prewarm is not None:
            self.prewarm.project(proj)                     # (what this project uses is compiled first)
        workspace.ensure_info(proj, self.path)
        if self.root:
            workspace.ensure_layout(self.root)
        if not library.lib(proj)["items"]:
            library.add_from_project(proj)         # media already used, e.g. after a draft import
        self.sync.clear()
        self.sound_auto.clear()
        closedwindows.stop(self)                       # (what still goes on for the project that was open)
        for panel in (self.inspector, self.mask_panel, self.effects):
            panel.timer.stop()
            panel.pending.clear()
        self.proj = proj
        fonts.use_map(self.font_map_here())          # before anything draws its texts
        layoutrun.settle(proj)                          # (自動排版: words may be another size here - a font this computer has not got)
        self.history = edit.History(proj, habits.state["undo_limit"])
        self.sound_meter.forget()
        self.dirty = turned
        self._session(autosave=None)
        self.path_ids = []
        self.drops.forget()
        self.page_rules.level_gone()
        self.open_tls = None
        self.page_rules.forget()
        self.nodes.reset_tabs()
        self.blank_tab = None
        self.tl_views = {}
        self.level_zoom, self._level_key = {}, (self.proj["active_timeline"], ())
        self._thumb_renderer = None                    # (layer thumbnails: the last project's pictures go)
        self._layer_thumbs_due = set()
        self.layer_videos.forget()
        self.fps = edit_rate(proj)
        textvars.set_rate(proj["fps"])
        self.show_master()
        self.timeline.edit_fps = self.fps if self.fps != proj["fps"] else None
        self.timeline.clip_fps = proj["fps"]
        view = proj.get("view") if isinstance(proj.get("view"), dict) else {}
        tbs = view.get("timebases") if isinstance(view.get("timebases"), dict) else {}
        self.timebases = {k: timebase_of(v) for k, v in tbs.items()}
        if "timebase" in view and not tbs:             # (saved before each level had its own)
            self.timebases[proj["active_timeline"]] = timebase_of(view["timebase"])
        self.tb_key = None
        self.set_timebase(timebase_of(None), edited=False)      # (_update_crumb shows the level's)
        self.timeline.mark_in = self.timeline.mark_out = None
        self.player.worker.set_loop(None)
        self.timeline.set_peaks(waveform.Peaks(self.cache_dir(), on_ready=self.timeline.peaksReady.emit))
        self.timeline.set_project(proj)
        self.refresh_library()
        self._update_title()
        self._update_crumb()
        self._update_buttons()
        self.refresh_inspector()
        self.rebuild()
        self.sound_meter.request(now=True)
        saved = proj.get("view") if isinstance(proj.get("view"), dict) else {}
        if saved.get("vzoom"):
            self.timeline.set_vzoom(float(saved["vzoom"]))
        views = saved.get("timelines") if isinstance(saved.get("timelines"), dict) else {}
        self.tl_views = {k: v for k, v in views.items() if isinstance(v, dict) and k != proj["active_timeline"]}
        if isinstance(saved.get("tabs"), list):          # the tabs that were open (compounds' too)
            self.open_tls = [str(t) for t in saved["tabs"]]
            self._update_timeline_tabs()
        if isinstance(views.get(proj["active_timeline"]), dict):
            self.open_view(views[proj["active_timeline"]])
        cur_tab = saved.get("current")
        if isinstance(cur_tab, str) and cur_tab.startswith(OPEN_PREFIX) and cur_tab in (self.open_tls or []):
            self.open_tab(cur_tab)                       # (the compound that was being edited)
        self.restore_workspace(saved.get("workspace"))
        if self.audio_page_open():                       # (a project without a page of its own, opened on the 聲音 page)
            self.page_rules.leave_picture()
        self._last_tick = time.monotonic()
        self.watch_media()
        self.unfinished.opened()
        self.request_sync(0)
        self.check_fonts(auto=True)
        if self._design_links is not None:
            self._design_links.reset()
        if kdesign.has_links(proj):                      # (linked .kdesign files that changed while it was closed)
            self.design_links().schedule(0)
        relinked, self._relinked = self._relinked, None
        if relinked:
            self.finish_relink(*relinked)
        self.uprights.changed()
        self.uprights.say(tr("已重新連結 {fixed} 個素材").format(fixed=len(relinked[0])) if relinked else "")
        redo, self._raw_redo = getattr(self, "_raw_redo", []), []
        if redo:
            self.redevelop_raw(redo)
        clipstore.keep(collect=True)                     # (the project before this one is gone: what is here now stays)
        return True

    def redevelop_raw(self, jobs):
        """RAW photos whose developed picture is not there (a project moved without its RAW/ folder) are developed again from
        their RAW files, on a thread; everything that named the old picture names the new one (as a relink: the undo history
        too)."""
        from .. import raw
        proj, folder = self.proj, self.root or self.cache_dir()
        job = object()
        self.status.task(job, tr("重新沖洗 RAW"), 0.0)

        def done(mapping):
            self.status.task_done(job)
            if self.proj is not proj:
                return
            moved = {old: new for old, new in mapping.items() if old != new}
            if moved:
                relink.apply(self.proj, moved)
                if self.history:
                    self.history.rewrite(lambda text: relink.apply_text(text, moved))
                self.dirty = True
            self.fs_epoch += 1
            self.refresh_library()
            self.rebuild()
            left = len(jobs) - len(mapping)
            self.statusBar().showMessage(tr("重新沖洗了 {n} 張 RAW 照片").format(n=len(mapping))
                                         + (tr("（{left} 張沒有成功）").format(left=left) if left else ""), 6000)

        def failed(m):
            self.status.task_done(job)
            self.statusBar().showMessage(m, 8000)

        def progressed(p):
            if job in self.status.tasks:
                self.status.task(job, tr("重新沖洗 RAW"), p)
        self.run_task(tr("沖洗 RAW"), lambda progress: raw.redevelop(jobs, folder, progress), done, failed, progressed)

    # -- project folder: info, time spent, backups -----------------------------------------------

    def reveal(self, ident):
        """Show a library entry (None: the Media folder) in the file manager."""
        if not self.root:
            return
        target = workspace.media_dir(self.root)
        select = False
        if ident:
            if ident.startswith("f"):
                target = library.folder_dir(self.proj, self.root, ident)
            else:
                target, select = library.item(self.proj, ident)["path"], True
        if not os.path.exists(target):
            target = workspace.media_dir(self.root)
            select = False
        if select and sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", target.replace("/", "\\")])
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(target) if select else target))

    # -- media folder <-> library -----------------------------------------------------------------

    def changeEvent(self, e):
        if e.type() == QEvent.ActivationChange and self.isActiveWindow():
            self.request_sync(300)
            self.request_ul_sync(300)
            if getattr(self, "proj", None) and kdesign.has_links(self.proj):     # (linked .kdesign files changed meanwhile)
                self.design_links().schedule(300)
            if getattr(self, "history", None) and not self.root:     # (with a folder, the sync looks)
                self.recheck_missing()
        super().changeEvent(e)

    # -- editing ----------------------------------------------------------------------------------
    def apply(self, label, fn, *args, merge=None, select=None):
        """Run fn(open level, *args) through the undo history; refresh views and preview."""
        if self.page_rules.refuse():
            return None
        return self._do(label, lambda root, *a: fn(self.container(root), *a), args, merge, select)

    def apply_root(self, label, fn, *args, merge=None, select=None):
        """Same, for edits of the whole project (the media library)."""
        return self._do(label, fn, args, merge, select)

    def edit_failed(self, label, exc):
        """An edit that raised something else than an EditError (History has put the project back as it was). A file that
        cannot be read is said as it is; anything else is a fault of the program: said as one in the status bar - what it was,
        and that the project did not change - with its stack on stderr and in a crash report (crashreport.py)."""
        name = tr(label, "undo")
        if isinstance(exc, OSError):
            self.statusBar().showMessage(tr("{label}失敗：{exc}").format(label=name, exc=exc), 6000)
            return
        import traceback
        from .. import crashreport
        traceback.print_exception(type(exc), exc, exc.__traceback__)
        crashreport.write_exception("an edit that failed", type(exc), exc, exc.__traceback__, label)
        self.statusBar().showMessage(tr("{label}失敗（程式錯誤，專案沒有改變）：{kind}: {exc}").format(
            label=name, kind=type(exc).__name__, exc=exc), 12000)

    def _do(self, label, fn, args, merge, select):
        with self.page_rules.aside():
            self.sync.finish()                           # (a recording is a step of its own, before this one)
            self.sound_auto.finish()
        if not self.history:
            return None
        # (nothing has touched the project since rebuild() last looked through it: the history need not read every clip again)
        self.history.vouched = self._looked is not None and self._looked == self.content_stamp()
        try:                                             # (a static level is flattened; a compound may grow: session.run)
            with layoutrun.playhead(self.playhead_us()):
                result = self.session.run(label, self.page_rules.guarded(fn), args, merge, at=self.page_rules.elsewhere())
        except Refused:
            self.page_rules.say_refused()
            return None
        except edit.EditError as exc:
            self.statusBar().showMessage(tr("{label}：{exc}").format(label=tr(label, "undo"), exc=exc), 4000)
            self._show_as_it_is()
            self.rebuild()                              # (a live value let go for this edit is no longer drawn)
            return None
        except Exception as exc:                       # a file that cannot be read, say - or a fault of the edit itself
            self.edit_failed(label, exc)
            self._show_as_it_is()
            self.rebuild()
            return None
        if select is not None and self.page_rules.elsewhere() is None:
            self.timeline.selected_id = select(result)
        self.after_edit(label)
        return result

    def _show_as_it_is(self):
        """After an edit that was refused: the timeline shows the project again. The history put the project back as it was, but
        the timeline still had the tracks the edit had been working on - a group half made by a 聯集 that could not be done,
        the halves of a 分割 - until the next edit; picked, they were clips the project did not have."""
        tl = self.timeline
        if not self.proj:
            return
        sel, ids, drag = tl.selected_id, set(tl.selected_ids), tl.drag
        tl.set_project(self.view(), keep_view=True)
        tl.drag = drag                                   # (a drag that goes on past a refused step is not let go of here)
        there = {c["id"] for c in tl.level_clips()}
        if sel and sel not in there:
            sel = next(iter(sorted(ids & there)), None)
        tl.selected_id = sel
        if sel:
            tl.selected_ids = (ids & there) | {sel}
        tl.update()

    def after_edit(self, label):
        self.edits_done = getattr(self, "edits_done", 0) + 1
        self.dirty = True
        self.session.keep_level()                        # (an undo, or a delete, may have removed an open compound)
        self.drops.follow()
        self._place_dropped_layers()
        self._centre_dropped()
        self.after_added()
        self._place_into_group()
        self.show_master()
        sel, ids, drag = self.timeline.selected_id, set(self.timeline.selected_ids), self.timeline.drag
        self.timeline.set_project(self.view(), keep_view=True)
        if self.page_rules.elsewhere() is not None:      # (files landed in another level: what is dragged here goes on)
            self.timeline.drag = drag
        there = {c["id"] for c in self.timeline.level_clips()}          # (those inside groups too)
        alive = there - self.timeline.locked_ids()
        if sel and sel not in alive:                     # a track just locked lets go of its clips; an undo (or an edit) took
            sel = next(iter(sorted(ids & alive)), None)  # the clip away: it stayed selected, and 全選, a drag on the canvas or
                                                         # the panels then asked for a clip that was not there (EditError)
        self.timeline.selected_id = sel
        if sel:                                          # keep a multiple selection too
            self.timeline.selected_ids = (ids & alive) | {sel}
        self.timeline.update()
        self.refresh_library()
        self._update_title()
        self._update_crumb()
        self._update_buttons()
        self.refresh_inspector()
        self.show_rack()
        self.uprights.changed()
        if self.audio_page_open():
            self.audio_page.refresh()
        if getattr(self, "beat_editor", None) is not None and not self.beat_editor.show_clip(self.container()):
            self.beat_editor.close()                               # (its clip is gone)
        self.statusBar().showMessage(tr(label, "undo"), 2000)      # (a name as written, or already put together)
        shown = getattr(self, "_props_shown", None)
        self.rebuild(changed=False)
        self._props_shown = shown                       # (refresh_inspector above filled the panels for just this)
        self.sound_meter.request()
        self.page_rules.list_again()
        self.page_rules.level_gone()
        if self.audio_page_open():                       # (an undo can turn the open compound into a picture)
            self.page_rules.leave_picture()

    def do_undo(self):
        self.settle()                                   # (what is still being typed is what is taken back)
        if label := self.session.undo():
            self.after_edit(tr("已復原：{label}").format(label=tr(label, "undo")))

    def do_redo(self):
        self.settle()                                   # (what is still being typed is what is taken back)
        if label := self.session.redo():
            self.after_edit(tr("已重做：{label}").format(label=tr(label, "undo")))

    def playhead_us(self):
        return self.pos / self.fps * US

    def heard_us(self):
        """The time whose sound is heard now: while playing it goes on between two pictures (player.heard_frame);
        else the playhead's."""
        at = self.player.worker.heard_frame() if self.playing else None
        return self.playhead_us() if at is None else at / self.fps * US

    def _hear_nodes(self):
        """While playing, at the screen's rate: the spectra of the node editor's 電平 → 數值 nodes."""
        clip = self.nodes.clip
        if clip is None or not self.nodes.isVisible() or not self.nodes.listening():
            return
        try:
            start = edit.abs_start(self.container(), clip["id"])
        except edit.EditError:
            return
        self.nodes.hear_at(self.heard_us() - start)

    def edge_us(self):
        """The playhead on the project's frames: where a clip edge made there goes (cuts, Q / W, things put at the
        playhead) - with a finer 時間線精度 the playhead can be between two of them; keyframes keep playhead_us."""
        f = US / self.proj["fps"] if self.proj else US / self.fps
        return round(self.playhead_us() / f) * f

    def add_spot(self):
        """(track id, time) where a clip added from a list goes (a double click, 加到播放頭): the playhead, on a track of its
        own ("" lets the placing make one) - or, with 使用習慣's 接在軌道最後面, after the last clip of the selected clip's track,
        else of the bottom picture track (a sound goes on a sound track of its own at that time)."""
        if habits.state["add_at"] != "end" or not self.proj:
            return "", self.edge_us()
        level = self.container()
        sel = self.timeline.selected_clips_primary_first()
        track = None
        if sel:
            try:
                track = edit.find(level, sel[0]["id"])[0]
            except edit.EditError:
                pass
        if track is None:
            track = next((t for t in level["tracks"] if t["kind"] != "audio"), None)
        if track is None:
            return "", 0
        return track["id"], max((edit.end(c) for c in track["clips"]), default=0)

    def do_split(self):
        if not self.proj:
            return
        t = self.edge_us()
        sel = self.timeline.selected_clips()
        targets = [k for k in (sel and [self.placed(k) for k in sel] or [k for track in self.container()["tracks"]
                                                                       for k in track["clips"]])
                   if k["start_us"] < t < k["start_us"] + k["duration_us"]]
        if not targets:
            self.statusBar().showMessage(tr("播放頭下沒有片段"), 3000)
            return
        ids = [k["id"] for k in targets]

        def split_all(level):
            for cid in ids:
                edit.split(level, cid, t)

        self.apply("分割", split_all)

    def do_trim_to_playhead(self, side, ripple=False):
        """Q / W ripple the selected clips - or, with no selection, every clip under the playhead -
        close up the later clips of their tracks. Shift+Q / W trim normally without closing gaps."""
        if not self.proj:
            return
        ids = [c["id"] for c in self.timeline.selected_clips()] or [
            k["id"] for track in self.container()["tracks"] if not project.locked(track) for k in track["clips"]]
        if side == "start":
            label = tr("波紋向左裁剪") if ripple else tr("向左裁剪")
        else:
            label = tr("波紋向右裁剪") if ripple else tr("向右裁剪")
        done = self.apply(label, edit.trim_to, ids, self.edge_us(), side, ripple)
        if done and ripple and side == "start":
            starts = edit.abs_starts(self.container())
            ends_at = [starts[c["id"]] for c in done if c["id"] in starts]
            if ends_at:
                self.seek(round(max(ends_at) / US * self.fps))

    def do_rename(self):
        """F2: rename what has the keyboard focus (an item of a panel's list), else the selected
        clip, else the one track picked by its header."""
        w = QApplication.focusWidget()
        while w is not None and not hasattr(w, "rename_current"):
            w = w.parentWidget()
        if w is not None and w.rename_current():
            return
        tabs = getattr(self, "layout_tabs", None)
        if tabs is not None and tabs.isVisible() and tabs.underMouse() and tabs.tabData(tabs.currentIndex()) and str(tabs.tabData(tabs.currentIndex())).startswith("user:"):
            self.rename_layout(tabs.tabData(tabs.currentIndex()))          # (the mouse is over the layout tabs)
            return
        if not self.proj:
            return
        tl = self.timeline
        if tl.selected is not None:
            self.on_clip_action("rename", tl.selected["id"])
        elif len(tl.selected_tracks) == 1:
            self.on_track_action("rename", next(iter(tl.selected_tracks)))
        else:
            self.statusBar().showMessage(tr("先選取要重新命名的片段或軌道"), 3000)

    def do_delete(self):
        """Delete: the selected clips go, leaving their places empty - or, with 使用習慣's 後面的片段補上空隙, as Shift+Delete
        (which then leaves the places empty)."""
        self._delete(habits.state["delete"] == "close")

    def do_ripple_delete(self):
        """Shift+Delete: the selected clips go and the later clips of their tracks close up (or the other way: do_delete)."""
        self._delete(habits.state["delete"] != "close")

    def label_delete_actions(self):
        """The 編輯 menu's 刪除 and 波紋刪除 say what they do with 使用習慣's choice for Delete (it swaps them)."""
        swapped = habits.state["delete"] == "close"
        texts = ((N_("刪除（後面的片段補上空隙）"), N_("刪除（留下空隙）")) if swapped
                 else (N_("刪除"), N_("波紋刪除（後面的片段補上空隙）")))
        for a, text in zip(getattr(self, "_delete_actions", ()), texts):
            a.setText(tr(text))

    def _delete(self, ripple, kept=False):
        """kept: they are on the clipboard (edit.delete_many)."""
        if self.timeline.auto.delete_selected():             # 自動化線: the points picked
            return
        if self.timeline.picked_transition:                  # 轉場: its block is picked - it goes, the clips stay
            self.apply("移除轉場", edit.remove_transition, self.timeline.picked_transition)
            return
        if self.timeline.selected_clips() and self.page_rules.refuse():      # (before they are let go of)
            return
        if ripple and self.timeline.selected_clips():
            ids = [c["id"] for c in self.timeline.selected_clips()]
            self.timeline.selected_id = None
            self.apply("波紋刪除", edit.ripple_delete, ids, kept)
            return
        if self.timeline.selected_tracks and not self.editing_static():     # tracks picked by their headers
            self.delete_tracks([t["id"] for t in self.timeline.rows if t["id"] in self.timeline.selected_tracks])
            return
        ids = [c["id"] for c in self.timeline.selected_clips()]
        if ids:
            self.timeline.selected_id = None
            self.apply("刪除" if len(ids) == 1 else tr("刪除 {n} 個片段").format(n=len(ids)), edit.delete_many, ids, kept)

    def do_move_rows(self, d_rows):
        """Ctrl+Up / Ctrl+Down: the selected clips one track up (-1) or down (+1) the screen, at
        the same time; nothing moves when a clip would land on another one."""
        if self._typing_widget() is not None:
            return
        ids = [c["id"] for c in self.timeline.selected_clips()]
        if not ids:
            self.statusBar().showMessage(tr("先在時間軸上選取片段"), 3000)
            return
        where = tr("上面") if d_rows < 0 else tr("下面")

        def move(level):
            try:
                return edit.move_many(level, ids, 0, d_rows)
            except edit.EditError as exc:                # say why in words the user reads
                why = tr("被其他片段擋住了") if str(exc) == "no room there" else tr("{where}沒有同類的軌道").format(where=where)
                raise edit.EditError(why) from exc

        self.apply(tr("移到{where}的軌道").format(where=where), move)

    def _typing_widget(self):
        """The text field with the keyboard focus, if any: copy / paste then belong to it."""
        fw = escapekey.typed_in()                        # (a node's words too, inside the node editor's view)
        return fw if isinstance(fw, (QLineEdit, QPlainTextEdit, QTextEdit)) else None

    def do_copy(self, cut=False):
        fw = self._typing_widget()
        if fw is not None:
            (fw.cut if cut else fw.copy)()
            return
        if self.timeline.auto.copy():                        # 自動化線: the points picked
            if cut:
                self.timeline.auto.delete_selected()
            return
        ids = [c["id"] for c in self.timeline.selected_clips()]
        if not self.proj or not ids:
            self.statusBar().showMessage(tr("先在時間軸上選取片段"), 3000)
            return
        self.clipboard = edit.copy_clips(self.container(), ids, self.proj)
        systempaste.mark_clips(self._layers_for_design(self.clipboard) if features.has_design() else None)
        self.statusBar().showMessage((tr("已剪下 {n} 個片段") if cut else tr("已複製 {n} 個片段")).format(n=len(ids)), 3000)
        if cut:
            self._delete(habits.state["delete"] == "close", kept=True)

    def _layers_for_design(self, payload):
        """What KiaseDesign pastes of the clips just copied (payload: edit.copy_clips), as a function that makes it when
        KiaseDesign asks: this program's own paste never needs it."""
        level, proj = self.container(), self.proj
        size = (level.get("width") or proj["width"], level.get("height") or proj["height"])
        sets = copy.deepcopy(proj.get("component_sets") or {})
        tracks = [t["id"] for t in level["tracks"]]

        def make():
            from kiasedesign import sysclip              # (both programs ship together: importers/kdesign.py)
            return sysclip.from_kiasecut(payload, size, sets, tracks)
        return make

    def paste_design(self, payload):
        """Ctrl+V of what was copied in KiaseDesign: each artboard - or the copied layers together - as one 靜態複合片段 at
        the playhead, on a new track on top (kiasedesign/sysclip.into_kiasecut). Not linked to any .kdesign file."""
        if not self.ensure_project():
            return
        from kiasedesign import sysclip
        at, media = self.edge_us(), self.asset_media_dir()
        self._select_new(self.apply_root("貼上", lambda root: sysclip.into_kiasecut(root, self.container(root), payload, at, media)))

    def do_paste(self, linked=False):
        """Ctrl+V. In the static compound editor a pasted group gets content of its own; linked (Ctrl+Shift+V, 關聯貼上): it
        goes on sharing the original's, as on the timeline."""
        fw = self._typing_widget()
        if fw is not None:
            fw.paste()
            return
        md = QGuiApplication.clipboard().mimeData()
        if self.proj is not None and md is not None and md.hasFormat(systempaste.POINTS_MIME):
            if not self.timeline.auto.paste():
                self.statusBar().showMessage(tr("先點要貼上的自動化線"), 3000)
            return
        if features.has_design() and md is not None and md.hasFormat(systempaste.LAYERS_MIME) and not md.hasFormat(systempaste.CLIPS_MIME):
            from kiasedesign import sysclip              # (copied in KiaseDesign: layers or artboards)
            payload = sysclip.get(md)
            if payload is not None and payload.get("kind") in ("layers", "artboards"):
                self.paste_design(payload)
                return
            if payload is not None:                      # (a style: KiaseDesign's 貼上樣式 takes it - not the clips copied before)
                self.statusBar().showMessage(tr("KiaseDesign 複製的樣式只能在 KiaseDesign 貼上"), 3000)
                return
        kind, got = systempaste.read(md)
        if kind != "files":
            svg = systempaste.svg_of(md)
            if svg:                                      # a vector drawing: as words or as a picture
                self.paste_svg(svg, kind, got, linked)
                return
        if kind is not None:                             # something copied elsewhere since the clips were
            self.paste_outside(kind, got)
            return
        if not self.proj or not self.clipboard:
            self.statusBar().showMessage(tr("沒有複製的片段"), 3000)
            return
        own = not linked and self.editing_static()
        self._select_new(self.apply_root("關聯貼上" if linked else "貼上", lambda root: edit.paste_clips(
            root, self.container(root), self.clipboard, self.edge_us(), own)))
        self.uprights.pasted()

    def ask_paste_svg(self):
        """("vector" / "text", ticked 不再詢問) asked of the user, or (None, False) when the dialog is closed."""
        box = QMessageBox(QMessageBox.Question, tr("貼上"), tr("貼上為純文字，還是向量圖？"), QMessageBox.NoButton, self)
        vector = box.addButton(tr("向量圖 (SVG)"), QMessageBox.AcceptRole)
        text = box.addButton(tr("純文字"), QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(vector)
        box.setEscapeButton(box.button(QMessageBox.Cancel))
        again = QCheckBox(tr("不再詢問"))
        box.setCheckBox(again)
        box.exec()
        got = box.clickedButton()
        return ("vector" if got is vector else "text" if got is text else None), again.isChecked()

    def paste_svg(self, svg, kind, words, linked=False):
        """Ctrl+V of an SVG drawing (copied from a drawing program or a browser, or its source copied as words). Words and
        picture are two ways to paste it: asked each time until 不再詢問 is ticked (the choice made then is kept as the
        default, settings 詢問); with a default Ctrl+V pastes it and Ctrl+Shift+V (linked) pastes the other kind. Only
        a drawing with no words of its own (kind is not "text") can be nothing but a picture."""
        if kind != "text":
            self.paste_vector(svg)
            return
        default = questions.remembered("paste_svg")            # "yes": the picture, "no": the words
        if default:
            vector = (default == "yes") != bool(linked)
            (self.paste_vector if vector else lambda t: self.paste_outside("text", words))(svg)
            n = int(QSettings(*questions.SETTINGS).value("hints/paste_svg", 0) or 0)
            if n < 3 and not linked:                     # teach the other key a few times
                QSettings(*questions.SETTINGS).setValue("hints/paste_svg", n + 1)
                key = shortcuts.text("edit.paste_linked") or tr("貼上為文字" if vector else "貼上向量")
                self.statusBar().showMessage((tr("已貼上向量；要貼成文字請按 {key}") if vector
                                              else tr("已貼上文字；要貼成向量請按 {key}")).format(key=key), 8000)
            return
        choice, again = self.ask_paste_svg()
        if choice is None:
            return
        if again:
            questions.remember("paste_svg", "yes" if choice == "vector" else "no")
        if choice == "vector":
            self.paste_vector(svg)
        else:
            self.paste_outside("text", words)

    def paste_vector(self, svg):
        """An SVG drawing as a picture at the playhead: the same as importing an .svg file (an image clip, drawn sharp at
        any size), the file written among the project's media first."""
        if not self.ensure_project():
            return
        try:
            folder = self.library.current_folder()
            where = library.folder_dir(self.proj, self.root, folder) if self.root else systempaste.unsaved_dir()
            path = systempaste.save_svg(svg, where)
        except OSError as exc:
            QMessageBox.warning(self, tr("貼上向量"), tr("無法儲存剪貼簿的向量圖：{exc}").format(exc=exc))
            return
        self.fs_epoch += 1
        self.import_files([path], folder, (None, self.edge_us(), True), label="貼上向量")

    def paste_svg_as(self, vector):
        """編輯 > 貼上向量 / 貼上為文字: the clipboard's SVG pasted as the one kind, without asking."""
        if self._typing_widget() is not None:
            self._typing_widget().paste()
            return
        md = QGuiApplication.clipboard().mimeData()
        svg = systempaste.svg_of(md)
        if not svg:
            self.statusBar().showMessage(tr("剪貼簿裡沒有 SVG 向量圖"), 3000)
        elif vector:
            self.paste_vector(svg)
        else:
            kind, words = systempaste.read(md)
            if kind == "text":
                self.paste_outside("text", words)
            else:
                self.statusBar().showMessage(tr("剪貼簿裡的 SVG 沒有文字可以貼"), 3000)

    def paste_outside(self, kind, got):
        """Ctrl+V of what another program put on the clipboard, at the playhead: words as a text clip, files imported
        (one after another), a picture saved as a PNG among the project's media and imported."""
        if not self.ensure_project():
            return
        at, folder = self.edge_us(), self.library.current_folder()
        if kind == "text":
            self.apply("貼上文字", edit.add_text, at, got, select=lambda c: c["id"])
        elif kind == "files":
            self.drop_files(got, folder, (None, at, True))
        else:
            try:
                where = library.folder_dir(self.proj, self.root, folder) if self.root else systempaste.unsaved_dir()
                path = systempaste.save_image(got, where)
            except OSError as exc:
                QMessageBox.warning(self, tr("貼上圖片"), tr("無法儲存剪貼簿的圖片：{exc}").format(exc=exc))
                return
            self.fs_epoch += 1
            self.import_files([path], folder, (None, at, True))

    def do_duplicate(self):
        ids = [c["id"] for c in self.timeline.selected_clips()]
        if not self.proj or not ids:
            self.statusBar().showMessage(tr("先在時間軸上選取片段"), 3000)
            return
        own = self.editing_static()
        self._select_new(self.apply_root("建立副本", lambda root: edit.duplicate_clips(
            root, self.container(root), ids, own)))

    def do_shuffle(self):
        """Alt+R: the selected clips in a random order (each track's run of them)."""
        ids = [c["id"] for c in self.timeline.selected_clips()]
        if not self.proj or len(ids) < 2:
            self.statusBar().showMessage(tr("先在時間軸上選取兩個以上的片段"), 3000)
            return
        self.apply("打亂順序", edit.shuffle_clips, ids)

    def do_reverse_rows(self):
        """反轉排序: the selected clips' tracks the other way up (edit.reverse_rows)."""
        ids = [c["id"] for c in self.timeline.selected_clips()]
        if not self.proj or not edit.can_reverse_rows(self.container(), ids):
            self.statusBar().showMessage(tr("先選取上下疊在一起（兩條以上軌道）的片段"), 3000)
            return
        self.apply("反轉排序", edit.reverse_rows, ids)

    def _select_new(self, clips):
        if clips and self.page_rules.elsewhere() is None:
            self.timeline.set_selection({c["id"] for c in clips}, clips[-1]["id"])

    def develop_raw(self, cid):
        """RAW 沖洗…: the clip's RAW photo developed again with the settings of the dialog (raw_dialog.py) - a new picture in the
        project's RAW/ folder, put on the clip as one undo step; the RAW file itself is never changed."""
        from .. import raw
        from .raw_dialog import RawDialog
        try:
            c = edit.find(self.container(), cid)[1]
        except edit.EditError:
            return
        info = (c.get("media") or {}).get("raw")
        if not info:
            return
        if not raw.available():
            self.statusBar().showMessage(raw.missing_text(), 8000)
            return
        if not os.path.isfile(info["source"]):
            self.statusBar().showMessage(tr("找不到原本的 RAW 檔：{path}").format(path=info["source"]), 8000)
            return
        dlg = RawDialog(info["source"], info.get("settings"), self)
        settings = closedwindows.answer(dlg, lambda d: d.settings())
        if settings is None:
            return
        proj, folder = self.proj, self.root or self.cache_dir()
        job = object()
        self.status.task(job, tr("沖洗 RAW"), 0.0)

        def done(media):
            self.status.task_done(job)
            if self.proj is not proj:
                backtoclip.say_other_project(self, [info["source"]])
                return
            self.apply("RAW 沖洗", raw.set_raw, cid, media)

        def failed(m):
            self.status.task_done(job)
            self.statusBar().showMessage(m, 8000)
        self.run_task(tr("沖洗 RAW"), lambda _progress: raw.media_of(info["source"], settings, folder), done, failed, lambda _p: None)

    def export_lut(self, cid):
        """匯出調色為 LUT…: the clip's colour effects (at the playhead) as a .cube - lut.grade_rows; effects that are no colour
        grade (a blur, a glow…) cannot be in a LUT and are left out, said in the status bar."""
        from .. import lut, render
        try:
            c = edit.find(self.container(), cid)[1]
        except edit.EditError:
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("匯出調色為 LUT"), os.path.join(self.app_root(), (c.get("name") or "grade") + ".cube"),
                                              tr("LUT (*.cube)"))
        if not path:
            return
        if not path.lower().endswith(".cube"):
            path += ".cube"
        r = render.Renderer()
        try:
            rows, left = lut.grade_rows(r, c.get("effects") or [], self.clip_time(cid))
            lut.write_cube(path, rows, lut.EXPORT_SIZE, c.get("name") or "KiaseCut")
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(tr("匯出 LUT 失敗：{exc}").format(exc=exc), 8000)
            return
        said = tr("LUT 存好了：{path}").format(path=path)
        if left:
            said += tr("（沒有放進去：{names}，它們不只改顏色）").format(names="、".join(tr(n) for n in left))
        self.statusBar().showMessage(said, 10000)

    def do_stabilize(self, cid):
        """防手震…: stabilize_control.py."""
        self.stabilizing.open(cid)

    def do_ai_cut(self):
        """AI 去背…: the selected picture or video clip's subject cut out (matting.py) and put in as the clip's 路徑 mask (one frame: the
        playhead's; or the whole clip as path keyframes); the path is then open for the pen, to be adjusted by hand."""
        clip = next((c for c in self.timeline.selected_clips_primary_first()
                     if c["type"] in ("image", "video") and c.get("media") and not c.get("asset") and not c.get("viz") and not c.get("obs")), None)
        if not self.proj or clip is None:
            self.statusBar().showMessage(tr("先在時間軸上選取一個圖片或影片片段"), 3000)
            return
        if self.page_rules.refuse():
            return
        self.watch_downloads()
        cid = clip["id"]
        at = min(max(self.clip_time(cid), 0), max(clip["duration_us"] - 1, 0))
        dlg = matting_dialog.MattingDialog(copy.deepcopy(clip), at, self.fps, self)
        proj, level = self.proj, list(self.path_ids)

        def cut(result):
            if self.proj is not proj or list(self.path_ids) != level:
                self.statusBar().showMessage(tr("AI 去背做好了，但已經不在原本的時間線上，沒有放進去"), 10000)
                return
            if result["mode"] == "frame":
                done = self.apply("AI 去背", edit.set_mask_cut, cid, result["paths"], result["t_us"], result["feather"],
                                  result.get("hair"))
            else:
                done = self.apply("AI 去背", edit.set_mask_cut_keys, cid, result["frames"], result["feather"])
            if done is not None:                                       # (the path is open for the pen: adjusting it by hand is next)
                self.timeline.selected_id = cid
                QTimer.singleShot(0, lambda: (self.mask_panel.set_mask_edit(True), self.preview.pen_edit_mask()))
        dlg.cutReady.connect(self.page_rules.allow(cut))     # (it can be done long after: 在背景下載)
        dlg.note.connect(lambda text: self.statusBar().showMessage(text, 8000))
        dlg.exec()
        if not dlg.behind:                                             # (在背景下載: it deletes itself once that is done)
            dlg.deleteLater()

    def watch_downloads(self):
        """The status bar says when a download (downloads.py, 在背景下載 or 設定 ▸ 下載) ends."""
        if getattr(self, "_watching_downloads", False):
            return
        self._watching_downloads = True
        from . import downloads
        m = downloads.manager()

        def ended(key, state):
            name, job = m.items[key].name, m.job(key)
            if state == downloads.DONE:
                self.statusBar().showMessage(tr("「{name}」下載好了").format(name=name), 8000)
            elif state == downloads.FAILED and job:
                self.statusBar().showMessage(tr("「{name}」下載失敗：{e}").format(name=name, e=job.error), 10000)
        m.finished.connect(ended)

    def show_selection_props(self):
        if self.proj:
            self.inspector.set_path_choices(self.kept("paths", lambda: pathfollow.candidates(self.container()["tracks"])))
            self.inspector.set_look_choices(self.kept("looks", lambda: pathfollow.look_candidates(self.container()["tracks"])))
            self.inspector.set_parent_choices(self.parent_choices(self.timeline.selected_ids, self.timeline.selected_id))
        picked, t = self.timeline.selected_clips_primary_first(), self.playhead_us()
        times = self.key_times([c["id"] for c in picked])
        clips = [self.placed(self.sync.holds.clip(c, times[c["id"]])) for c in picked]
        if self.proj is not None:                            # (the lists the panels choose from, made once for all of them)
            images, videos, comps, tracks = self.mask_images(), self.mask_videos(), self.mask_compounds(), self.mask_tracks()
        if self.proj is not None and any(c.get("viz") for c in clips):       # (what an Audio Visualizer can listen to)
            self.inspector.set_sound_tracks([(track["id"], track.get("name") or track["id"])
                                             for track in reversed(self.container()["tracks"]) if self.sound_track(track)])
            self.inspector.set_compounds(comps)
        self.inspector.show_clips(clips, t, self.fps, [times[c["id"]] for c in clips])
        if self.proj is not None:
            self.nodes.set_media(images, videos, comps, tracks)
            self.nodes.set_transition(transitions.is_transition(self.container()))
        if self.proj is not None:
            sounds = self.node_sounds()
            self.nodes.set_sounds(sounds)

        def effects(there=self.proj is not None):
            if there:
                self.effects.set_media(images, videos, comps, tracks)
                self.effects.set_sounds(sounds)
            self.effects.show_clips(clips, t, self.fps)
        self.effects_fill.put(effects)
        self.clip_sound.show_clips(clips)
        if self.proj is not None:
            self.mask_panel.set_compounds(comps)
            self.mask_panel.set_images(images)
            self.mask_panel.set_videos(videos)
            self.mask_panel.set_tracks(tracks)
            self.inspector.set_images(images)                      # (a component's picture parameters)
        self.mask_panel.show_clips(clips, t, self.fps)
        kept = self._nodes_kept(clips)
        if kept is not None:
            kept = self.sync.holds.clip(kept, self.clip_time(kept["id"]))
        shown = self._nodes_shared(clips)
        at = clips[0] if shown else kept
        self.nodes.sound_start = edit.find(self.view(), at["id"])[1]["start_us"] if at else 0     # (on its own level's timeline)
        self.nodes.show_clip(at, t=times[clips[0]["id"]] if shown else 0)
        self.beats.show_clips(clips)
        self.subtitles.show_selection(self.timeline.rows, self.timeline.selected_ids)
        self._update_side_tabs(clips)
        self._props_shown = self._props_stamp()

    def _props_stamp(self):
        """What show_selection_props showed depends on: the playhead, the edits, the selection (None while values are held live:
        they change without an edit)."""
        if self.sync.holds:
            return None
        return (self.pos, getattr(self, "edits_done", 0), id(self.proj), self.timeline.selected_id, frozenset(self.timeline.selected_ids))

    @staticmethod
    def _nodes_shared(clips):
        """Whether the node editor shows clips[0]: it is the only one selected, or every selected clip uses the same VFX Node
        (one graph for all of them: what it shows is theirs too)."""
        if len(clips) == 1:
            return True
        if not clips:
            return False
        vfx = {e.get("vfx") for e in clips[0].get("effects") or [] if e.get("filter") in fx.GRAPHS and e.get("vfx")}
        return bool(vfx) and all(vfx & {e.get("vfx") for e in c.get("effects") or [] if e.get("filter") in fx.GRAPHS} for c in clips[1:])

    def _nodes_kept(self, clips):
        """The clip the node editor keeps showing when nothing is selected (a click on empty preview must not
        send it away): the clip it showed, if it is still there and still has the node effect."""
        c = self.nodes.clip if self.proj and not clips else None
        if c is None:
            return None
        try:
            c = edit.find(self.container(), c["id"])[1]
        except (KeyError, StopIteration, edit.EditError):
            return None
        return c if edit.graph_effects(c) else None

    def _update_side_tabs(self, clips):
        """The side panels a selection has use for (屬性 always): 效果 for pictures, texts and
        filters, 遮罩 for what takes a mask, 節拍 for one clip with sound, 字幕 for texts,
        關鍵幀曲線 for any clip. One in tabs leaves them (they go on to another one), one on
        its own says it has nothing to show (docks.Panels.set_usable)."""
        visual = bool(clips) and all(c["type"] in edit.VISUAL for c in clips)
        self.effects_host.set_kinds(visual, self.clip_sound.usable(clips))
        show = {"fx": visual or self.clip_sound.usable(clips),
                "soundlib": True,                       # (always: it is where sound effects are dragged from onto the clips)
                "mask": bool(clips) and all(c["type"] in edit.MASKABLE for c in clips),
                "beat": len(clips) == 1 and edit.has_sound(clips[0]),
                "subtitle": any(c["type"] == "text" for c in clips),
                "curves": bool(clips),
                "keysheet": bool(clips),
                "nodes": self._nodes_shared(clips) and bool(edit.graph_effects(clips[0]))
                         or self._nodes_kept(clips) is not None}
        for key, dock in (("nodes", "nodes"), ("fx", "effects"), ("soundlib", "soundlib"), ("mask", "mask"), ("beat", "beats"), ("subtitle", "subtitles"),
                          ("curves", "curves"), ("keysheet", "keysheet")):
            self.panels.set_usable(dock, show[key])
        self._update_library_tabs()

    def _update_library_tabs(self):
        """The project's VFX Nodes and compounds: the VFX Node tab is there only while the project has some (appearing when the
        first is made, going when the last is deleted - docks.Panels.set_usable), the compound tab while a project is open, and
        the panels that name VFX Nodes know them."""
        p = self.proj
        nodes = [(vid, m["name"]) for vid, m in (p.get("vfx_nodes") or {}).items()] if p else []
        users = self.kept("vfx users", lambda: vfxtree.users(p)) if p else {}     # (each goes through every clip: once per change)
        uses = dict(self.kept("vfx uses", lambda: project.vfx_uses(p))) if p else {}
        for vid, n in users.items():                                      # (a VFX Node of the group kind is used by group nodes)
            uses[vid] = list(uses.get(vid, ())) + [None] * n
        self.vfxnodes.set_project(p, uses)
        self.effects.set_vfx_nodes(nodes, {vid for vid, m in p["vfx_nodes"].items() if vfxtree.is_path(m)} if nodes else ())
        self.nodes.vfx_names = dict(nodes)
        self.nodes.vfx_users = dict(users)
        self.nodes.vfx_trees = (p.get("vfx_nodes") or {}) if p else {}
        self._update_node_tabs(p, dict(nodes))
        panels = getattr(self, "panels", None)
        if panels is not None:
            panels.set_usable("compounds", bool(p))      # (always there while a project is open: 時間線 are listed in it too)

    def _update_node_tabs(self, p, vfx_names):
        """Tell the node editor which of its tabs' graphs exist (a VFX Node some clip uses, a clip's own node effect) and what
        they are called now."""
        wanted = set(self.nodes.tabs)
        names = {}
        if p and wanted:
            for c in project.all_clips(p):
                for e in edit.graph_effects(c):
                    k = node_editor.tab_key(c, e)
                    if k in wanted and k not in names:
                        names[k] = node_editor.tab_label(c, e, vfx_names)
        self.nodes.set_tab_names(names)

    def jump_edit(self, d):
        """↑ / ↓ (as in Jianying): the playhead to the clip start or end before / after it, of
        any clip of the open level."""
        if not self.proj:
            return
        pts = {0}
        for c in self.timeline.level_clips():
            s = self.placed(c)["start_us"]
            pts |= {round(s / US * self.fps), round((s + c["duration_us"]) / US * self.fps)}
        pts = {min(f, max(0, self.length - 1)) for f in pts}
        cands = [f for f in pts if (f > self.pos if d > 0 else f < self.pos)]
        if not cands:
            self.statusBar().showMessage(tr("沒有更多剪輯點"), 2000)
            return
        self.seek(min(cands) if d > 0 else max(cands))

    def on_preview_params(self, cid, group, values):
        """A drag of the clip or its mask on the canvas: one edit (keyframed values get or
        edit their keyframe at the playhead)."""
        try:
            if self.group_pivot_control.takes(cid, group, values):
                self.group_pivot_control.dropped(cid, values)
                return
            t = self.clip_time(cid)
            items = self.canvas_items(cid, group, values)
        except edit.EditError:                           # (the clip is gone - undone, deleted by a key - while it was dragged)
            return
        if self.take_commit(items, "preview"):
            return
        if group == "mask" or group.startswith("fxmask:"):
            label = tr("遮罩路徑") if "paths" in values else tr("遮罩")
        elif group.startswith("place:"):
            label = tr("圖片位置")
        elif group.startswith("fxsrc:"):
            label = tr("編輯路徑") if "paths" in values else tr("效果來源位置")
        elif group == "multi":                          # a built-in asset or a 文字框 resized: size and place
            label = tr("編輯路徑") if "paths" in (values.get("asset") or {}) else tr("調整大小")
        elif group.startswith("fx:"):
            label = tr("效果控制點")
        elif group == "asset":                          # a particle object's handles, or a shape's own (shapehandles.py)
            label = tr("粒子控制點") if any(k.startswith(assets.PT) for k in values) else tr("形狀控制點")
        elif group == "camera":
            label = tr("攝影機")
        else:
            label = tr("路徑進度") if "path_progress" in values else tr("翻轉") if "flip_h" in values or "flip_v" in values else \
                tr("縮放和旋轉") if "rotation" in values and "scale" in values else \
                tr("旋轉") if "rotation" in values else tr("縮放") if "scale" in values else \
                tr("中心點") if "pivot_x" in values else tr("錨點") if "anchor_x" in values else tr("移動位置")

        def set_all(level):
            for g, vals in (values.items() if group == "multi" else [(group, values)]):
                if g == "transform":
                    vals = self.own_numbers(level, cid, t, vals)
                for key, v in vals.items():
                    edit.set_param(level, cid, g, key, edit.pivot_value(level, cid, g, key, v, t), t)

        self.apply(label, set_all)

    def level_names(self, level, cid):
        """T -> the names expressions read at time T of the level (the parameter rack), for 父子綁定."""
        c = edit.find(level, cid)[1]
        return rack.values(self.view(), c["start_us"] + self.clip_time(cid))

    def own_numbers(self, level, cid, t, vals):
        """What to set on clip cid for it to be seen with `vals` (what was dragged on the canvas): the same, unless it is bound to a
        parent, whose space its own numbers are in."""
        c = edit.find(level, cid)[1]
        if layoutrun.relative(c):                        # (自動排版: from where it has the clip)
            return self.layout_control.own_numbers(level, cid, vals)
        if not c.get("parent"):
            return vals
        W, H = level.get("width") or self.proj["width"], level.get("height") or self.proj["height"]
        return parenting.to_local(level["tracks"], cid, t, vals, W, H, self.level_names(level, cid))

    def select_tool(self):
        """選取 (the tool strip's button, V over the preview): the shape tool, the pen and mask editing end."""
        self.preview.shape_end()
        if self.pen_btn.isChecked():
            self.pen_btn.setChecked(False)
            self.toggle_pen()
        self.preview.pencil_end()
        if self.mask_panel.mask_edit:
            self.mask_panel.set_mask_edit(False)
        if getattr(self, "tool_strip", None) is not None:
            self.tool_strip.sync()

    def ask_grid_size(self):
        n, ok = QInputDialog.getInt(self, tr("格線間距"), tr("格線間距（畫布像素）："), self.preview.grid_size, 1, 2000)
        if ok:
            self.settings().setValue("grid_size", n)
            self.preview.set_grid(size=n)

    def on_guides(self, g):
        """The reference lines of the open canvas after one was made, moved or taken away ({"x": [px], "y": [px]})."""
        if not self.proj:
            return

        def set_guides(level, g):
            if g.get("x") or g.get("y"):
                level["guides"] = {"x": list(g.get("x") or ()), "y": list(g.get("y") or ())}
            else:
                level.pop("guides", None)
        self.apply("參考線", set_guides, g)

    def on_preview_moves(self, moves):
        """Several clips dragged together on the canvas ({clip id: {x, y}}): one edit."""
        self.sync.cancel("preview", but=moves)              # (dragged with them, but an 自動排版 places them: back to where it has them)
        times = self.clip_times(moves)
        if self.take_commit(self.move_items(moves), "preview"):
            return

        def set_all(level):
            by = {c["id"]: c for track in project.all_tracks(level["tracks"]) for c in track["clips"]}
            for cid, vals in sorted(moves.items(), key=lambda kv: len(parenting.chain(by[kv[0]], by)) if kv[0] in by else 0):    # (parents first)
                vals = self.own_numbers(level, cid, times[cid], vals)
                for key, v in vals.items():
                    edit.set_param(level, cid, "transform", key, v, times[cid])

        self.apply("隨機變形" if any("rotation" in v for v in moves.values()) else "移動位置", set_all)

    def pick_in_group(self, c):
        """A clip inside a group picked on the canvas: its groups open on the timeline, it is selected."""
        level = self.container()
        try:
            t, _ = edit.find(level, c["id"])
            g = edit.group_of(level, t)
            while g is not None:
                self.timeline.open_groups.add(g["id"])
                g = edit.group_of(level, edit.find(level, g["id"])[0])
        except edit.EditError:
            return
        self.timeline._layout()
        self.timeline.select(c)

    def pivot_across(self, main_id, c, times, key, value):
        """中心點 / 錨點 typed for the main clip of a selection -> the same for clip c. The interface's units: widths /
        heights of its own box for a text clip (each text gets the same: -0.5 is every one's own left edge), half-canvas
        units for any other (between the two kinds: the same distance, measured on the text's box)."""
        main = edit.find(self.container(), main_id)[1]
        if main["type"] == c["type"] == "text":
            return value
        def half(k):                                       # (half-canvas units in one of the interface's)
            if k["type"] != "text":
                return 1.0
            return project.pivot_size(k, times[k["id"]], self.preview.W, self.preview.H)[0 if key.endswith("x") else 1]
        return value * half(main) / half(c)

    def pivot_units(self, c, t):
        """(x, y): what the inspector multiplies clip c's stored 中心點 / 錨點 by to show them in widths / heights of its
        picture (at scale 1, clip time t): 0 the centre, ±0.5 the edges. A text clip with pivot_rel stores them so."""
        W, H = self.preview.W, self.preview.H
        if c["type"] == "text" and c.get("transform", {}).get("pivot_rel"):
            return 1.0, 1.0
        bw, bh = preview_base_size(c, W, H, t)
        return (W / 2) / max(bw, 1e-6), (H / 2) / max(bh, 1e-6)

    def editing_static(self):
        """Whether the open level is a static compound (edited as layers)."""
        return is_static_level(self.proj, self.path_ids)

    def open_kid(self):
        """The id of the open compound (None: a timeline is open)."""
        return open_kid_of(self.proj, self.path_ids)

    def while_live(self, source, ask):
        """ask(live)'s answer, a dialog's: live([(clip id, group, key, whole value)]) shows what is set in it so far. What was
        shown is let go before the answer is given - the edit (or nothing, given up) comes after it."""
        def live(items):
            self.sync.hold_whole(items, source)
            self.push_view()
            self.show_held()

        try:
            return ask(live)
        finally:
            if self.proj and any(h.source == source for h in self.sync.holds.values.values()):
                self.cancel_live(source)

    # -- the parameter rack (全局參數架) ---------------------------------------------------------

    def toggle_group_matte(self, ids, field="on"):
        """最下面的物件當遮罩 (field "on") or 反轉遮罩 ("invert") from a menu: on for the groups when
        any is off, else off."""
        groups = [c for c in (edit.find(self.container(), k)[1] for k in ids) if project.is_group(c)]
        if not groups:
            return
        times = self.key_times([g["id"] for g in groups])
        on = not all(project.group_matte(g, times[g["id"]]).get(field) for g in groups)
        self.apply(MainWindow.MATTE_UNDO[field, bool(on)],
                   lambda lvl: [edit.set_group_matte(lvl, g["id"], **{field: on}, t=times[g["id"]]) for g in groups])

    def toggle_group_anchor(self, ids):
        """中心點跟隨最下層物件 from a menu: on for the groups when any is off, else off."""
        groups = [c for c in (edit.find(self.container(), k)[1] for k in ids) if project.is_group(c)]
        if not groups:
            return
        on = not all(project.group_anchor(g) for g in groups)
        self.apply("中心點跟隨最下層物件" if on else "取消中心點跟隨最下層物件",
                   lambda lvl: [edit.set_group_anchor(lvl, g["id"], on) for g in groups])

    def align_or_space(self, label, moves):
        """The align / spacing buttons: the selected clips go to moves (one edit)."""
        if not moves:
            return
        times = self.clip_times(moves)
        clips = {c["id"]: c for t in project.all_tracks(self.container()["tracks"]) for c in t["clips"]}
        moves = {cid: v for cid, v in moves.items() if any(
            abs(curves.value(clips[cid]["transform"].get(k, 0.0), times[cid]) - x) > 1e-6
            for k, x in v.items())}
        if moves:
            self.apply(label, lambda level: [edit.set_param(level, cid, "transform", k, x, times[cid])
                                            for cid, vals in moves.items() for k, x in (
                                                self.own_numbers(level, cid, times[cid], vals) if layoutrun.relative(clips[cid]) else vals).items()])

    def on_preview_dup(self, moves):
        """Alt+drag on the canvas: copies of the clips, put where they were dragged (one edit)."""
        self.sync.holds.dups = {}
        new = self.apply_root("複製並移動", lambda root: edit.duplicate_moved(
            root, self.container(root), list(moves), moves=moves, t_of=self.clip_time, own=self.editing_static()))
        self._select_new(new)

    def track_anchor(self, tid, name=False):
        """Where on the timeline a track's header (its name: name) is, for inplace."""
        r = self.timeline.track_name_rect(tid)
        if r is not None and not name:
            r = QRect(0, r.top(), self.timeline.header_w, r.height())
        return (self.timeline, r) if r is not None else None

    def clip_anchor(self, cid):
        """Where on the timeline a clip's label is, for inplace (None when it is out of view)."""
        r = self.timeline.clip_rect(cid)
        return (self.timeline, r) if r is not None else None

    def pick_live(self, initial, title, holders, anchor=None):
        """A colour for tracks or clips (holders), shown on the timeline while it is picked
        (opening at anchor: inplace.anchor_of); what they had comes back before the edit is
        made (or when it is cancelled)."""
        old = [(h, h.get("color")) for h in holders]

        def show(col):
            for h, _ in old:
                h["color"] = col.name()
            self.timeline.content_changed()              # (the clips' colours, which the GPU timeline keeps)

        col = pick_color(self, initial, title, alpha=False, live=show, anchor=anchor)
        for h, was in old:
            if was is None:
                h.pop("color", None)
            else:
                h["color"] = was
        self.timeline.content_changed()
        return col

    def preview_menu(self, pos, cid):
        """The right-click menu of the preview."""
        if not self.proj:
            return
        pv = self.preview
        ids = set(self.timeline.selected_ids)
        boxes = [b for b in reversed(pv.visible_boxes()) if not getattr(b, "group", False) and b.clip["id"] in ids]
        shapes = [b for b in boxes if self._outline_of(b) is not None]
        m = Menu(self)
        if cid is not None:
            if pv.pen_can_edit():
                shortcuts.hint(m.addAction(tr("編輯路徑")), "Enter").triggered.connect(lambda: pv.pen_edit())
            if shapes:
                m.addAction(tr("轉成路徑") + (tr("（{n} 個）").format(n=len(shapes)) if len(shapes) > 1 else "")).triggered.connect(
                    lambda: self.to_path(shapes))
            paths = [b for b in boxes if b.clip.get("asset") and b.clip["asset"].get("family") not in self.SHAPE_FAMILIES_NOT]
            booleans = self.selected_clips_of(lambda c: project.is_group(c) and (c.get("matte") or {}).get("boolean"))
            if booleans:
                m.addAction(tr("轉成路徑") + (tr("（{n} 個）").format(n=len(booleans)) if len(booleans) > 1 else "")).triggered.connect(
                    lambda _=False, g=booleans: self.flatten_booleans(g))
            if self.selected_clips_of(svgfile.can_expand):
                m.addAction(tr("展開 SVG")).triggered.connect(lambda: self.expand_svg())
            if len(self.selected_clips_of(project.boolean_operand)) >= 2 or booleans:
                sub = m.addMenu(tr("路徑運算"))
                for name, op in pentool.OPS:
                    sub.addAction(tr(name)).triggered.connect(lambda _=False, op=op, name=name: self.path_boolean(op, name))
            if paths and len(boxes) >= 2:
                shortcuts.hint(m.addAction(tr("用路徑／形狀當遮罩")), "edit.mask_by_shape").triggered.connect(self.mask_by_shape)
                m.addAction(tr("用形狀切開")).triggered.connect(self.cut_by_shapes)
            hidden = [b.clip["id"] for b in boxes if b.clip.get("matte_only")]
            if hidden:
                m.addAction(tr("顯示這個片段（不再只當遮罩）")).triggered.connect(
                    lambda: self.apply_each("顯示遮罩形狀", edit.set_matte_only, hidden, False))
            m.addSeparator()
            for key, text in (("flip_h", tr("水平翻轉", "preview")), ("flip_v", tr("垂直翻轉", "preview"))):
                shortcuts.hint(m.addAction(text), "preview." + key).triggered.connect(lambda _=False, key=key: pv.flip(key))
            m.addSeparator()
        shortcuts.hint(m.addAction(tr("鋼筆工具")), "preview.pen").triggered.connect(lambda: self.pen_btn.setChecked(True) or self.toggle_pen())
        for key, text, cid in (("show_rulers", tr("標尺"), "view.rulers"), ("show_grid", tr("格線"), "view.grid"),
                               ("snap_grid", tr("吸附到格線"), "view.snap_grid")):
            a = shortcuts.hint(m.addAction(text), cid)
            a.setCheckable(True)
            a.setChecked(self.view_actions[key].isChecked())
            a.triggered.connect(lambda on, key=key: self.view_actions[key].setChecked(bool(on)))
        if (self.container().get("guides") or {}).get("x") or (self.container().get("guides") or {}).get("y"):
            shortcuts.hint(m.addAction(tr("清除所有參考線")), "view.clear_guides").triggered.connect(lambda: self.on_guides({"x": [], "y": []}))
        m.exec(pos)

    def selected_clips_of(self, keep):
        """The selected clips of the open level (inside groups too) that keep(clip) accepts."""
        ids = set(self.timeline.selected_ids)
        return [c for c in project.walk_clips(self.container()["tracks"]) if c["id"] in ids and keep(c)]

    def picked_tracks(self):
        """Ids of the tracks a track key works on: those picked, else those of the selected clips."""
        tl = self.timeline
        return set(tl.selected_tracks) or {t["id"] for t in tl.rows for c in project.walk_clips([t])
                                           if c["id"] in tl.selected_ids}

    def toggle_track_switch(self, flag):
        """H / L (and M with tracks picked): hide, lock or mute the picked tracks, or undo that
        when they all are."""
        if self.proj is None:
            return
        tl = self.timeline
        ids = self.picked_tracks()
        if not ids:
            self.statusBar().showMessage(tr("先點軌道標頭（或選片段），再按 H / L"), 4000)
            return
        on, tids = tl.switch_to(flag, ids)
        if not tids:
            return
        if flag == "locked":                  # (locking lets go of the clips: the tracks stay picked, so L opens them again)
            tl.select_tracks(ids)
        self.set_track_flags(flag, tids, on)

    def marker_or_mute(self):
        """M: with tracks picked by their headers, mute them; else a 時間線標記."""
        if self.timeline.selected_tracks:
            self.toggle_track_switch("muted")
        else:
            self.add_marker()

    def toggle_reference(self):
        """R: the selected tracks (else the tracks of the selected clips) become 參考 tracks, or stop being."""
        tl = self.timeline
        ids = self.picked_tracks()
        tracks = [t for t in tl.rows if t["id"] in ids]
        if not tracks:
            return
        on = not all(t.get("reference") for t in tracks)
        tids = [t["id"] for t in tracks]
        self.apply((tr("設為參考軌道") if on else tr("取消參考軌道")) + (tr("（{n} 條）").format(n=len(tids)) if len(tids) > 1 else ""),
                   lambda lvl: [edit.set_track_flag(lvl, i, "reference", on) for i in tids])

    def set_track_flags(self, flag, tids, on, merge=None, count=None):
        """Set or clear a switch of several tracks as one step. A drag over the header buttons
        gives its undo key and how many tracks it has set so far."""
        n = count or len(tids)
        label = tr(MainWindow.TRACK_FLAG_UNDO[flag, bool(on)]) + (tr("（{n} 條）").format(n=n) if n > 1 else "")
        targets = [("track", i) for i in tids]
        if flag == "muted" and self.sound_auto.marks_mutes(targets):
            self.sound_auto.set_muted(targets, on, label, merge)
            return
        self.apply(label, lambda lvl: [edit.set_track_flag(lvl, i, flag, on) for i in tids], merge=merge)

    def on_track_action(self, action, tid):
        if not tid:                                     # (the timeline's empty space: no track of its own)
            if action.startswith("add:") and self.proj is not None:
                self.apply("新增軌道", edit.add_track, action.split(":", 1)[1])
            return
        t = edit.track_by_id(self.container(), tid)
        if action == "rename":
            name, ok = inplace.ask_name(self, t.get("name") or t["kind"], self.track_anchor(tid, name=True))
            if ok:
                self.apply("重新命名軌道", edit.rename_track, tid, name)
        elif action == "color":
            col = self.pick_live(QColor(t.get("color") or "#888888"), tr("軌道顏色"), [t], self.track_anchor(tid))
            if col is not None:
                self.apply("軌道顏色", edit.set_track_color, tid, col.name())
        elif action == "nocolor":
            self.apply("軌道顏色", edit.set_track_color, tid, None)
        elif action == "clips:track":                   # the track's colour onto all its clips
            self.apply("片段顏色", edit.set_track_clip_colors, tid, t.get("color"))
        elif action == "clips:pick":
            first = next((c.get("color") for c in t["clips"] if c.get("color")), None)
            col = self.pick_live(QColor(first or t.get("color") or "#888888"), tr("所有片段的顏色"), t["clips"],
                                 self.track_anchor(tid))
            if col is not None:
                self.apply("片段顏色", edit.set_track_clip_colors, tid, col.name())
        elif action == "clips:none":
            self.apply("片段顏色", edit.set_track_clip_colors, tid, None)
        elif action.startswith("toggle:"):
            flag = action.split(":", 1)[1]
            if flag == "reference":                     # (the selected tracks together)
                sel = self.timeline.selected_tracks
                tids, on = sorted(sel) if tid in sel else [tid], not t.get(flag)
                self.apply((tr("設為參考軌道") if on else tr("取消參考軌道")) + (tr("（{n} 條）").format(n=len(tids)) if len(tids) > 1 else ""),
                           lambda lvl: [edit.set_track_flag(lvl, i, flag, on) for i in tids])
                return
            self.set_track_flags(flag, [tid], not self.timeline.flag_on(t, flag))
        elif action.startswith("flag:"):                # the header menu's switches
            _, scope, flag, on = action.split(":")
            sel = self.timeline.selected_tracks
            tids = self.timeline.tracks_to_set(flag, on == "1", None if scope == "all" else (sel or {tid}))
            if tids:
                self.set_track_flags(flag, tids, on == "1")
        elif action.startswith("rec_input:"):          # 錄音輸入: the microphone it records from
            ident = action.split(":", 1)[1]
            name = next((n for i, n in recorder_inputs() if i == ident), "")
            self.apply("錄音輸入", lambda lvl: edit.track_by_id(lvl, tid).update(rec_input={"id": ident, "name": name})
                       if ident else edit.track_by_id(lvl, tid).pop("rec_input", None))
            self.record.arm()
        elif action == "gain":
            lane = ("track", tid, "gain")
            g = self.sound_auto.value(lane)
            db, ok = QInputDialog.getDouble(self, tr("軌道音量"), tr("音量（dB，-60 以下為靜音）"),
                                            20 * math.log10(g) if g > 0 else -60.0, -60.0, 12.0, 1)
            if ok:
                self.sound_auto.set_values("軌道音量", {lane: 0.0 if db <= -60 else 10 ** (db / 20)})
        elif action in ("up", "down"):
            self.apply("移動軌道", edit.move_track, tid, action == "up")
        elif action.startswith("add:"):
            self.apply("新增軌道", edit.add_track, action.split(":", 1)[1], tid)
        elif action == "delete":
            sel = self.timeline.selected_tracks
            self.delete_tracks(sorted(sel) if tid in sel else [tid])
        elif action == "clear_empty":
            self.clear_empty_tracks()

    def delete_tracks(self, tids):
        """Delete tracks of the open level (asking first when clips are on them), one undo step."""
        level = self.container()
        n = sum(len(edit.track_by_id(level, tid)["clips"]) for tid in tids)
        what = tr("軌道上") if len(tids) == 1 else tr("這 {n} 條軌道上").format(n=len(tids))
        if n and not questions.question(self, "delete_tracks", tr("刪除軌道"), tr("{what}有 {n} 個片段，一起刪除嗎？").format(what=what, n=n)):
            return
        self.timeline.selected_tracks = set()
        self.apply("刪除軌道" if len(tids) == 1 else tr("刪除 {n} 條軌道").format(n=len(tids)), edit.delete_tracks, tids)

    def clear_empty_tracks(self):
        if self.proj is None:
            return
        if not any(not t["clips"] for t in self.container()["tracks"]):
            self.statusBar().showMessage(tr("沒有空軌道"), 3000)
            return
        self.apply("清除空軌道", edit.remove_empty_tracks)

    def on_clip_action(self, action, cid):
        if action.startswith("into:"):                       # 移入群組 (the selection, or the clip)
            sel = [c["id"] for c in self.timeline.selected_clips() if c["type"] != "audio"]
            gid, *inside = action[5:].split("<")             # (the groups it was picked in, on their lanes: timeline._menu)
            self.move_into_group(sel if cid in sel else [cid], gid, inside=inside)
            return
        if action.startswith("audio_stream:"):              # 音軌 (the selection's sound clips, or the clip)
            sel = [c["id"] for c in self.timeline.selected_clips() if c["type"] in ("audio", "video")]
            self.apply_each("音軌", edit.set_audio_stream, sel if cid in sel else [cid], int(action[13:]))
            return
        if action == "relink":
            self.relink_media(clip=cid)
            return
        if action == "upright":                              # 照原檔方向修正 (the selection, or the clip)
            sel = [c["id"] for c in self.timeline.selected_clips()]
            self.uprights.fix(sel if cid in sel else [cid])
            return
        if action == "edit_design":
            self.design_link_action(edit.find(self.container(), cid)[1].get("compound_id"), "edit")
            return
        if action == "paste":
            self.do_paste()
            return
        if action == "export_stills":
            sel = self.timeline.selected_clips()
            if cid not in {c["id"] for c in sel}:
                sel = [edit.find(self.container(), cid)[1]]
            self.export_stills([(c.get("name") or c["compound"].get("name"), c["compound"], c)
                                for c in sorted(sel, key=lambda c: c["start_us"]) if project.is_static(c)])
            return
        if action.startswith("summon:"):                   # 轉場's own tab: A / B back (召回)
            self.apply("召回 A／B", edit.restore_slot, action[7:], self.transition_look())
            return
        if action == "slot_preview":                        # 轉場's A / B: a picture or a video to look at while it is made
            fn, _ = QFileDialog.getOpenFileName(self, tr("預覽用的畫面"), self.root or "",
                                                tr("圖片或影片") + " (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.mp4 *.mov *.mkv *.webm *.avi)")
            if fn:
                try:
                    info = library.probe(fn)
                except edit.EditError as exc:
                    self.statusBar().showMessage(str(exc), 5000)
                    return
                self.apply("預覽用的畫面", edit.set_slot_preview, cid, dict(info, path=fn))
            return
        if action == "slot_preview_clear":
            self.apply("預覽用的畫面", edit.set_slot_preview, cid, None)
            return
        if action == "show_matte":                          # 只當遮罩 off (the selection's, or the clip's)
            sel = [c["id"] for c in self.timeline.selected_clips() if c.get("matte_only")]
            self.apply_each("顯示遮罩形狀", edit.set_matte_only, sel if cid in sel else [cid], False)
            return
        if action in ("copy", "cut", "duplicate", "snap_beats", "shuffle", "reverse_rows"):
            {"copy": self.do_copy, "cut": lambda: self.do_copy(cut=True), "duplicate": self.do_duplicate,
             "snap_beats": self.do_snap_beats, "shuffle": self.do_shuffle,
             "reverse_rows": self.do_reverse_rows}[action]()
            return
        if action in ("new_static", "new_component"):         # (cid is the track's id here)
            at, comp = self.edge_us(), action == "new_component"
            self.apply_root("新增靜態元件" if comp else "新增靜態片段",
                            lambda root: edit.new_compound(root, self.container(root), at, cid, True, comp),
                            select=lambda c: c["id"])
            return
        if action in ("make_static", "make_static_component", "make_compound", "make_component"):
            sel = self.timeline.selected_ids
            ids = sorted(sel) if cid in sel else [cid]
            comp, at = action.endswith("component"), self.edge_us()
            static = action.startswith("make_static")
            mode = self.ask_lfo_kept([edit.find(self.container(), i)[1] for i in ids]) if static else "keep"
            if mode is None:
                return
            gone = []                                          # (what does not show at the playhead is not in the picture)
            made = self.apply_root(tr("建立{kind}").format(kind=tr(edit.kind_name(static, comp))),
                                   lambda root: edit.make_compound(root, self.container(root), ids, at, static, comp, mode, gone),
                                   select=lambda c: c["id"])
            if made and gone:
                self.statusBar().showMessage(tr("播放頭那一刻沒有顯示的 {n} 個片段沒有放進圖片裡，已經拿掉（可以復原）").format(n=len(gone)), 8000)
            return
        if action == "make_scene":
            sel = self.timeline.selected_ids
            ids = sorted(sel) if cid in sel else [cid]
            self.apply_root("建立 3D 場景", lambda root: edit.make_scene(root, self.container(root), ids), select=lambda c: c["id"])
            return
        if action in ("to_component", "from_component"):
            self.component_kind(edit.find(self.container(), cid)[1]["compound_id"], action == "to_component")
            return
        if action == "to_static":
            self.compound_to_static(edit.find(self.container(), cid)[1]["compound_id"])
            return
        if action == "auto_layout":
            sel = self.timeline.selected_ids
            self.layout_control.add(sorted(sel) if cid in sel else [cid])
            return
        if action == "group":
            sel = self.timeline.selected_ids
            self.make_group(sorted(sel) if cid in sel else [cid])
            return
        _, c = edit.find(self.container(), cid)
        if action == "fold":
            self.timeline.toggle_group(c)
        elif action == "ungroup":
            self.ungroup(cid)
        elif action == "expand":
            self.expand_compound(cid)
        elif action == "expand_svg":
            self.expand_svg(cid)
        elif action == "group_matte":
            self.toggle_group_matte([cid])
        elif action == "group_anchor":
            self.toggle_group_anchor([cid])
        elif action == "group_unmute":
            self.group_sound.unmute(cid)
        elif action == "group_invert":
            self.toggle_group_matte([cid], "invert")
        elif action == "enter":
            self.enter_compound(cid)
        elif action == "open_tab":
            self.open_in_tab(project.ref_of(c))
        elif action == "save_library":
            self.save_compound_to_library(c.get("compound_id"), clip=c)
        elif action == "rename":                             # a multi-selection: all get the one name
            sel = self.timeline.selected_ids
            ids = sorted(sel) if cid in sel else [cid]
            name, ok = inplace.ask_name(self, self.timeline.clip_label(c), self.clip_anchor(cid))
            if ok:
                self.apply_each("重新命名片段", edit.rename_clip, ids, name)
        elif action in ("color", "nocolor"):
            sel = self.timeline.selected_ids                  # a multi-selection is coloured together
            ids = sorted(sel) if cid in sel else [cid]
            if action == "nocolor":
                self.apply_each("片段顏色", edit.set_clip_color, ids, None)
            else:
                level = self.container()
                col = self.pick_live(QColor(c.get("color") or "#888888"), tr("片段顏色"),
                                     [edit.find(level, i)[1] for i in ids], self.clip_anchor(cid))
                if col is not None:
                    self.apply_each("片段顏色", edit.set_clip_color, ids, col.name())
        elif action == "unique":
            self.apply_root("設為獨立", lambda root: edit.make_unique(root, self.container(root), cid))
        elif action == "clone":
            sel = self.timeline.selected_ids
            ids = sorted(sel) if cid in sel else [cid]
            self._select_new(self.apply_root("建立獨立副本", lambda root: edit.clone_clips(
                root, self.container(root), ids)))
        elif action == "detach_audio":
            self.apply("分離音訊", edit.detach_audio, cid)
        elif action == "track_motion":                    # (the clip right-clicked is the one tracked, shown at the playhead)
            self.timeline.select(c)
            self.panels.show("track")
            start = edit.abs_start(self.container(), cid)
            if not start <= self.playhead_us() < start + c["duration_us"]:
                self.seek(int(math.ceil(start / US * self.fps - 1e-6)))
            self.track_control.refresh()
        elif action == "stabilize":
            self.do_stabilize(cid)
        elif action == "export_lut":
            self.export_lut(cid)
        elif action == "develop_raw":
            self.develop_raw(cid)
        elif action == "detach_all_audio":
            self.apply("分離所有音軌", edit.detach_audio, cid,
                       list(range(len(build.audio_streams(c["media"]["path"])))))
        elif action == "split":
            self.do_split()
        elif action == "delete":
            self.do_delete()

    # -- inspector / preview overlay --------------------------------------------------------------
    def on_look_at(self, target):
        """The inspector's 對準物件: each selected 相機 object looks at clip target (None: stops)."""
        ids = [c["id"] for c in self.timeline.selected_clips() if camera.is_clip(c) and c["id"] != target]
        self.apply("對準物件" if target else "取消對準", lambda level: [edit.set_camera_look_at(level, i, target) for i in ids])

    def on_path_follow(self, pid):
        """The inspector's 路徑跟隨 / 文字沿路徑: each selected clip follows (a text is set along) the path clip pid, or stops."""
        clips = {c["id"]: c for c in project.walk_clips(self.container()["tracks"])}
        ids = [i for i in sorted(self.timeline.selected_ids) if i in clips and i != pid]

        def each(level):
            for i in ids:
                (edit.set_text_path if clips[i]["type"] == "text" else edit.set_path_follow)(level, i, pid)
        self.apply("路徑跟隨" if pid else "取消路徑跟隨", each)

    def follow_progress(self, cid, pt):
        """Dragging a clip that follows a path: the progress (0 - 1) at which its centre, now at canvas point pt (px), is nearest
        the path - its own x / y offset from the path left out; None when the clip follows nothing."""
        try:
            level = self.container()
            c = edit.find(level, cid)[1]
            tf = c.get("transform") or {}
            pid = tf.get("path_id")
            if not pid:
                return None
            path = edit.find(level, pid)[1]
            starts = edit.abs_starts(level)
            root = self.view()
            W, H = root["width"], root["height"]
            t = self.playhead_us() - starts.get(pid, path["start_us"])
            ct = self.clip_time(cid)
            ox = curves.value(tf.get("x", 0.0), ct) * W / 2
            oy = -curves.value(tf.get("y", 0.0), ct) * H / 2
            got = pathfollow.progress_near(path, QPointF(pt.x() - ox, pt.y() - oy), t, W, H)
            if got is None:
                return None
            if curves.on(tf.get("path_reverse"), ct):
                got = 1.0 - got
            if curves.on(tf.get("path_loop"), ct):                           # (it stays on the lap it is on, or goes into the next)
                now = curves.value(tf.get("path_progress", 0.0), ct)
                got += round(now - got)
            return got
        except (edit.EditError, KeyError):
            return None

    def on_scene_camera_edited(self, values):
        """The camera of the 3D 場景 that is open, moved in the 3D view: an edit of the camera of the clip showing it (keyframed values get
        or edit their keyframe at the playhead)."""
        obj = self.preview.view3d.active_object()
        if obj is not None:                                # (a 相機 object's: its own fields, at its own time)
            oid = obj["id"]

            def fn_obj(root):
                level = self.container(root)
                c = edit.find(level, oid)[1]
                t = min(max(self.playhead_us() - c["start_us"], 0), c["duration_us"])
                for key, v in values.items():
                    edit.set_param(level, oid, "camera", key, v, t)
            self.apply_root("相機", fn_obj)
            return
        if not self.path_ids:
            return
        cid = walk_path(self.proj, self.path_ids)[-1][0]
        if cid is None:
            return
        cid = cid["id"]

        def fn(root):
            steps = walk_path(root, self.path_ids[:-1])
            level = steps[-1][1] if steps else root
            c = edit.find(level, cid)[1]
            t = min(max(self.playhead_us(), 0), c["duration_us"])
            for key, v in values.items():
                edit.set_param(level, cid, "camera", key, v, t)
        self.apply_root("攝影機", fn)

    def redraw_3d_view(self):
        """The 3D view was switched or moved: draw the picture again from its camera."""
        on = self.preview.view3d_on
        self.view3d_btn.setChecked(on)
        self.player.worker.set_overflow(OVERFLOW if on or self.overflow_btn.isChecked() else 0.0)   # (the 3D view has no frame: all of it is drawn)
        view = self.snapshot(resolve=False, shared=True)
        pathfollow.resolve(view)
        self.player.worker.set_view(view, self.cache_dir())

    def preview_view(self):
        """The open level for the preview: the clips that follow a path placed on it, and the
        values being changed where they are (so its handles are on what is drawn)."""
        if not self.proj:
            return None
        view = plain = self.view()
        if self.sync.holds.values:
            tracks = self.sync.holds.tracks(view["tracks"], self.clip_time)
            if tracks is not view["tracks"]:
                view = dict(view, tracks=tracks)
            view = self.sync.holds.rack_root(view, self.playhead_us())
        follows = None
        if not self.playing and view is plain:
            # (the project itself: whether anything follows is looked up once per change - it goes through every clip)
            follows = self.kept("follows", lambda: pathfollow.has_followers(view))
        if self.playing:              # (asked for every frame shown: whether anything follows, looked up once while playing -
            memo = self._follows      #  it went through every clip, 13 ms a frame with 30 000 of them - until an edit)
            if memo is not None and memo[0] is view["tracks"] and memo[1] is view.get("compounds") and memo[2] == self._snapshots:
                follows = memo[3]
            else:
                follows = pathfollow.has_followers(view)
                self._follows = (view["tracks"], view.get("compounds"), self._snapshots, follows)
        return pathfollow.resolved(view, follows)

    # -- 轉場 (transitions.py) ---------------------------------------------------------------------

    def refresh_inspector(self):
        sel = self.timeline.selected
        self.refresh_subtitle_list()
        if getattr(self, "track_control", None) is not None:
            self.track_control.refresh()
        shown = frozenset(c["id"] for c in self.timeline.selected_clips() if (c.get("asset") or {}).get("family") == "empty") \
            if self.proj else frozenset()
        if shown != getattr(self, "_empties_shown", frozenset()):     # 空物體 show while they are selected: draw again
            self._empties_shown = shown
            self.rebuild(changed=False)
        self.show_selection_props()
        self.show_transition_props()
        shown_sel = self.sync.holds.clip(sel, self.clip_time(sel["id"])) if sel else None
        self._key_panels = ((shown_sel, self.clip_time(sel["id"]) if sel else 0, self.fps), sel)
        self._key_panels_stale = {"curves", "keysheet"}
        self.fill_key_panels()
        self.preview.set_scene(self.preview_view(), self.playhead_us(),
                               sel["id"] if sel else None, self.timeline.selected_ids)
        self.view3d_btn.setVisible(bool(self.proj) and (self.preview.view3d.available() or self.scene_group() is not None))
        sp = self.preview.spacing() if self.proj else None
        self.inspector.show_spacing(sp[1] if sp else None)
        self._matte_preview_changed()
        self._update_matte_region()
        self._update_layers()
        self._update_buttons()

    # -- preview ----------------------------------------------------------------------------------
    # -- the 聲音 page ------------------------------------------------------------------------------
    retouch_open = False                                  # the 製圖 page is showing

    def set_page(self, i):
        """The page tabs: 0 剪輯, 1 聲音, 2 製圖."""
        if i != 2:
            self.set_retouch_page(False, i)
        self.set_audio_page(i == 1)
        if i == 2:
            self.set_retouch_page(True)

    def set_retouch_page(self, on, tab=0):
        """The 製圖 page: the editor's panels as the 製圖 layout has them (tools, the picture big, layers, properties, nodes), each time as
        last left; leaving it puts back the layout the 剪輯 page had. `tab`: the page tab to show then."""
        if on == self.retouch_open:
            return
        if self.proj is not None:
            self.settle()                                # (a value just typed is an edit made on the page it was typed on)
        if on and self.audio_page_open():
            self.set_audio_page(False)
        self.retouch_open = on
        if self.page_tabs.currentIndex() != (2 if on else tab):
            self.page_tabs.blockSignals(True)
            self.page_tabs.setCurrentIndex(2 if on else tab)
            self.page_tabs.blockSignals(False)
        back = self.layout_key
        if on:
            self._edit_layout = back
            self.use_layout(layouts.builtin_key(RETOUCH))
        else:
            self.use_layout(getattr(self, "_edit_layout", None) or layouts.builtin_key("edit"))
            back = self.layout_key
        self.keep_setting("layout", self.layout_key if not on else back)
        self.layout_tabs.setVisible(not on)
        self.layout_plus.setVisible(not on)
        self._layers_shown = False
        self.page_rules.page_changed()
        self._update_timeline_tabs()
        self._update_layers()                            # (the layers: a panel here, the timeline's place on the 剪輯 page)

    def sync_picture_size(self):
        """On the 聲音 page the picture is drawn for its small view alone, or not at all while that is hidden
        (Worker.set_small); fullscreen and the editor get theirs as ever."""
        if getattr(self, "player", None) is None:
            return
        small = self.audio_page.picture_width() if self.audio_page_open() and not self.fullscreen else None
        self.player.worker.set_small(small)

    def snapshot(self, resolve=True, typing=True, ghost=True, shared=False, known=False):
        """A private copy of the open level for the renderer thread, counted in the editor's
        frames (時間線精度) and played at the project's frame rate.
        Its 參考 tracks show and sound (editing): an export's copy leaves them out.
        shared: the caller only reads the copy (or writes at its top: v["selected"]) - the clips that did not change are
        then the very copies handed out last time (History.private_copy), not made again: copying every clip took 0.8 s of
        a project with 14 000 clips, at every edit and every tick of a drag. Without it every clip is the caller's own, to
        write into. known: the project has not changed since the last copy but through the undo history (a value held
        live, words being typed): it is not looked through again."""
        self._snapshots += 1                             # (an edit reached the preview: preview_view looks again)
        words = self.typed_words() if typing else None
        v = self._private_view(shared, known, words)
        v["play_fps"], v["fps"], v["editing"] = self.proj["fps"], self.fps, True
        v["clear_under"] = self.inside_a_layer()
        if self.gone:                                    # (the preview says so where such a picture would be)
            v["missing"] = sorted(self.gone)
        self.sync.holds.apply(v)                        # (what is being changed: every view has it)
        v["laying"] = bool(self.sync.holds.values) or words is not None       # (自動排版 follows what is being changed: layoutrun.forcing)
        if self.sync.holds.dups:
            self._add_dups(v, self.sync.holds.dups)
        v["meter_generation"] = soundmeter.generation()       # (new numbers: the RAM preview's frames are old)
        if self.audio_page_open():
            v["meter_channels"] = True
            probe = self.audio_page.probe_for_view()
            if probe:
                v["sound_probe"] = probe
        if resolve:                                     # (a live edit changes the numbers first, then places the followers)
            pathfollow.resolve(v)
        v["selected"] = sorted(self.timeline.selected_ids)              # (空物體 show only while selected)
        free = self.preview.render_camera()
        if free is not None:                               # (3D 視角: drawn from the view's own camera, not the scene's)
            v["camera"] = free
        shown = self._matte_shown = self.matte_target()
        if shown:
            v["matte_preview"] = shown
        ghost = self._ghost_shown = self.ghost_target() if ghost else None
        if ghost:
            add_mask_ghost(v, ghost["clip"], ghost["opacity"], ghost["effect"])
        if self.nodes.show_thumbs:                       # the node effects of the selected clip: send each node's picture
            sel = self.timeline.selected
            v["thumbs"] = [e["id"] for e in (sel or {}).get("effects") or [] if e.get("filter") == fx.GRAPH]
        if words is not None:
            typecaret.apply(v, *words, self.clip_time(words[0]))                  # (words being typed: as they are now, with the caret and the selection)
        return v

    def content_stamp(self):
        """Changes whenever the project may have: an edit, an undo, a rebuild() after something else changed it, another
        timeline made the open one."""
        p = self.proj or {}
        return (id(self.proj), id(self.history), self.history.version if self.history else 0, getattr(self, "edits_done", 0),
                self._rebuilds, p.get("active_timeline"), id(p.get("tracks")))

    def project_stamp(self):
        """content_stamp() and the open level."""
        return self.content_stamp() + (tuple(self.path_ids),)

    def kept(self, name, fn):
        """fn()'s answer, worked out once and kept while the project is as it is: until an edit, an undo, a new copy handed to
        the preview (rebuild: whatever else changed the project), another level opened. For what goes through every clip
        and was asked for again at each selection (14 000 clips: a second of them)."""
        stamp = self.project_stamp()
        if self._kept[0] != stamp:
            self._kept = (stamp, {})
        got = self._kept[1]
        if name not in got:
            got[name] = fn()
        return got[name]

    def _private_view(self, shared, known, words):
        """snapshot()'s copy of the open level, before anything is put into it. words: typed_words(), whose clip is written into."""
        if not shared or self.history is None or self.history.proj is not self.proj or os.environ.get("KIASECUT_SNAPSHOT") == "pickle":
            # every clip copied. Pickled rather than through JSON: it keeps what clips share shared (a compound's content,
            # written out again for each of its clips by JSON)
            return pickle.loads(pickle.dumps(self.view(), pickle.HIGHEST_PROTOCOL))
        own = set(self.sync.holds.by_clip())             # (the values held live are written into their clips: Holds.apply)
        if words is not None:
            own.add(words[0])
        proj = self.history.private_copy(known, own)
        v = level_view(proj, self.path_ids, container_of(proj, self.path_ids) if self.path_ids else None)
        v["shared_copy"] = True                          # (framecache: its clips are never written into)
        return v

    def typed_words(self):
        """(clip id, text node's (effect id, node id) or None, words, caret state) of the words being typed that the preview
        shows as they are - on the picture or in the properties - else None."""
        tb = self.preview.text_box
        if tb is not None:
            return (tb.clip_id, tb.source) + tb.caret.state() if tb.inline else None
        return self.inspector.typed_words()

    def on_typing(self):
        if self.proj is not None:
            self.push_view()

    def inside_a_layer(self):
        """Whether the open level is shown as a clear layer where it is used: a compound or a group, not a timeline -
        unless a clip on the way to it has 效果穿透 (what is in it then works on the picture under that clip)."""
        if not self.path_ids:
            return False
        return not any(c is not None and project.passes_through(c) for c, _node, _id in walk_path(self.proj, self.path_ids))

    def level_size(self):
        """(width, height) of the open level's canvas."""
        lvl = self.container()
        return lvl.get("width") or self.proj["width"], lvl.get("height") or self.proj["height"]

    def rebuild(self, changed=True):
        """Hand the current project state to the live renderer: it shows on the next frame.
        (No MLT document is built for the preview; exports build one.)
        changed False: the caller has not changed the project itself (another level opened, another selection, new sound
        measurements, or an edit made through the undo history, which counts its own): what is kept per project state
        (kept(), the preview's boxes) stays, and when nothing at all changed since the project was last read through, it
        is not read again (0.6 s of 23 000 clips, at each compound opened)."""
        self._props_shown = None                         # (what changed may show in the panels: they are filled again after the frame)
        if changed:
            self._rebuilds += 1
        if self.proj is None:
            return
        w = self.player.worker
        if self.pending_seek is not None:
            w.pos, self.pending_seek = self.pending_seek, None
        read = self.history._now if self.history else None
        known = not changed and self._looked is not None and self._looked == self.content_stamp()
        w.set_view(self.snapshot(shared=True, known=known), self.cache_dir())
        # (the project as the undo history has just read it, all of it: _do)
        if not known:
            self._looked = self.content_stamp() if self.history and self.history._now is not read else None
        self.xml = True

    # -- values being changed (livesync.py): every source goes through here ------------------------
    def held_down(self):
        """Whether the change being made is still held: the mouse button, or a G / R / S grab."""
        preview = getattr(self, "preview", None)
        return bool(QApplication.mouseButtons() & Qt.LeftButton) or \
            bool(preview is not None and (preview.drag or {}).get("modal"))

    def push_view(self):
        """The renderer draws the project with the values being changed."""
        self.player.worker.set_view(self.snapshot(shared=True, known=True), self.cache_dir())

    def show_held(self):
        """The canvas handles follow at once; the panels a moment later (a drag's ticks come
        faster than all of them can be shown again)."""
        sel = self.timeline.selected
        self.preview.set_scene(self.preview_view(), self.playhead_us(),
                               sel["id"] if sel else None, self.timeline.selected_ids)
        if not self.props_timer.isActive():
            self.props_timer.start()

    def take_commit(self, items, source):
        """A source is about to make its edit of items: True when a recording takes it. Else
        they are let go, for the caller to write them."""
        if self.sync.commit(items, source):
            self.push_view()
            self.show_held()
            return True
        self.sync.release([i[:3] for i in items])
        return False

    def cancel_live(self, source):
        """A change given up (Esc in a colour picker, a grab put back): as the project has it."""
        self.sync.cancel(source)
        if source == "preview":
            self.sync.holds.dups = {}
        self.rebuild()
        self.refresh_inspector()
        self.show_rack()

    def flush_live_panels(self):
        """The edits the panels still hold back for a pause are made now."""
        for panel in (self.inspector, self.mask_panel, self.effects):
            panel._flush()

    def settle(self):
        """Whatever is being changed becomes an edit now (before an undo, a save, a jump)."""
        self.flush_live_panels()
        self.sync.cut()
        self.sound_auto.cut()
        self.sync.done = {}                      # (nothing is on its way any more)

    def write_recording(self, path, got):
        """What was recorded while playing (LiveSync.finish), as one undo step."""
        times = self.key_times([n[0] for n in got if n[0] != liveedit.RACK])
        now = self.playhead_us()

        def write(root):
            steps = walk_path(root, path)
            self.sync.write(root, steps[-1][1] if steps else root, got, times, now)

        self.apply_root("錄製關鍵幀", write)

    def live_items(self, ids, group, key, value):
        """[(clip id, group, key, value)] of a value changed in a panel for clips ids, with what
        圓角 and scale linking change along with it."""
        level, times, out = self.container(), self.key_times(ids), []
        for cid in ids:
            try:
                c = edit.find(level, cid)[1]
            except edit.EditError:
                continue
            if group == "asset" and not c.get("asset"):
                continue
            vals = {key: value}
            if group == "transform" and key in project.PIVOT_KEYS and cid != ids[0] and isinstance(value, (int, float)):
                vals = {key: self.pivot_across(ids[0], c, times, key, value)}
            if group == "transform" and key in ("scale", "scale_y") + project.CORNERS:
                holder = self.sync.holds.clip(c, times[cid], LINKED).get("transform") or {}
                vals = edit.with_linked_radius(holder, edit.with_linked_scale(holder, vals, times[cid]))
            out += [(cid, group, k, v) for k, v in vals.items()]
        return out

    def canvas_items(self, cid, group, values):
        """The same of a drag on the canvas: {key: value} of clip cid's group ("multi": of
        several groups), as the clip's own numbers."""
        level, t, out = self.container(), self.clip_time(cid), []
        c = self.sync.holds.clip(edit.find(level, cid)[1], t, LINKED)
        for g, vals in (values.items() if group == "multi" else [(group, values)]):
            if self.group_pivot_control.takes(cid, g, vals):
                vals = self.group_pivot_control.numbers(cid, vals)
            elif g == "transform":
                vals = self.own_numbers(level, cid, t, vals)
                holder = c.get("transform") or {}
                vals = edit.with_linked_radius(holder, edit.with_linked_scale(holder, vals, t))
            out += [(cid, g, k, v) for k, v in vals.items()]
        return out

    def move_items(self, moves):
        """The same of several clips dragged together ({clip id: {x, y}}): a parent first, so
        its bound children are placed against where it is being put."""
        level, times = self.container(), self.clip_times(moves)
        by = {c["id"]: c for track in project.all_tracks(level["tracks"]) for c in track["clips"]}
        holds, out = liveedit.Holds(), []
        holds.values.update(self.sync.holds.values)
        for cid, vals in sorted(moves.items(), key=lambda kv: len(parenting.chain(by[kv[0]], by)) if kv[0] in by else 0):
            if cid not in by:
                continue
            if by[cid].get("parent") or layoutrun.relative(by[cid]):
                shown = dict(level, tracks=holds.tracks(level["tracks"], self.clip_time))
                vals = self.own_numbers(shown, cid, times[cid], vals)
            for k, v in vals.items():
                holds.set((cid, "transform", k), v, "preview")
                out.append((cid, "transform", k, v))
        return out

    def live_params(self, cid, group, values):
        """While a clip or its mask is dragged on the canvas: draw it so without editing yet."""
        try:
            items = self.canvas_items(cid, group, values)
        except edit.EditError:                           # (the clip is gone - undone, deleted by a key - while it was dragged)
            return
        self.sync.holds.dups = {}
        back = self.sync.only(items, "preview")
        self.sync.change(items, "preview")
        self.push_view()
        parts = {}
        for g, k, v in [(g, k, self.sync.now((c, g, k))) for c, g, k in back if c == cid] + [i[1:] for i in items]:
            if v is not None:
                parts.setdefault(g, {})[k] = v
        for panel in (self.inspector, self.mask_panel, self.effects):   # the numbers follow the drag
            for g, vals in parts.items():
                panel.show_live(cid, g, vals)
        self.show_held()

    def live_moves(self, moves):
        """While several clips are dragged on the canvas: draw them there without editing yet."""
        items = self.move_items(moves)
        self.sync.holds.dups = {}
        back = self.sync.only(items, "preview")
        self.sync.change(items, "preview")
        self.push_view()
        parts = {}
        for cid, k, v in [(c, k, self.sync.now((c, g, k))) for c, g, k in back if g == "transform"] + [(i[0], *i[2:]) for i in items]:
            if v is not None:
                parts.setdefault(cid, {})[k] = v
        for cid, vals in parts.items():
            self.inspector.show_live(cid, "transform", vals)
        self.show_held()

    def live_dup(self, moves):
        """While copies are Alt-dragged on the canvas: the clips stay, their copies are drawn
        moved, on top of everything (not an edit yet)."""
        back = self.sync.only((), "preview")               # (dragged without Alt until now: they go back to where they were)
        self.sync.holds.dups = dict(moves)
        self.push_view()
        if back:
            for cid, g, k in back:
                self.inspector.show_live(cid, g, {k: v for v in [self.sync.now((cid, g, k))] if v is not None})
            self.show_held()

    _add_dups = staticmethod(liveedit.add_dups)

    def on_live_edit(self, ids, group, key, value):
        """A value being typed or scrubbed in the inspector: the preview shows it at once
        (the edit itself follows after a short pause)."""
        if key in ("scale_link", "flip_h", "flip_v", "radius_link", "size_link"):
            return                                  # (drawn when the edit is made)
        self.sync.change(self.live_items(ids, group, key, value), "panel")
        self.push_view()
        self.show_held()

    @Slot(object, object)
    def _task_call(self, fn, arg):
        fn(arg)

    def run_task(self, what, fn, done, failed, progress=None):
        """fn(progress) on a thread of its own; then done(its result) or failed(why). what: what the user knows it by - leaving waits for it."""
        if self.closing:                                 # (closed: nothing would take the result, and a thread
            return                                       # still running as the window goes takes the program down)
        done = self.page_rules.goes_back(done)
        th, task = QThread(self), Task(fn, what)
        task.moveToThread(th)
        th.started.connect(task.run)
        # the results are handled on the UI thread: a plain function connected to a signal would
        # run on the worker thread (and touch widgets from there), so each goes through a
        # signal of the window, which Qt queues across threads
        task.finished.connect(lambda r: self.taskCall.emit(done, r))
        task.failed.connect(lambda m: self.taskCall.emit(failed, m))
        if progress:
            task.progress.connect(lambda v: self.taskCall.emit(progress, v))
        for sig in (task.finished, task.failed):
            sig.connect(th.quit)
        th.finished.connect(lambda: self.taskCall.emit(lambda _: self.tasks.remove((th, task)), None))
        self.tasks.append((th, task))
        th.start()

    # -- range and export -------------------------------------------------------------------------

    def set_snapping(self, on):
        self.timeline.snapping = on
        self.statusBar().showMessage(tr("自動吸附：開") if on else tr("自動吸附：關"), 2000)

    def marks_changed(self):
        """The time selection: playback loops inside it."""
        tl = self.timeline
        if tl.mark_in is None and tl.mark_out is None:
            self.player.worker.set_loop(None)
        else:
            a = tl.mark_in or 0
            b = tl.mark_out if tl.mark_out is not None else max(a, self.length - 1)
            self.player.worker.set_loop((a, b))

    def add_marker(self, t_us=None):
        """M: a 時間線標記 at the playhead (or at t_us)."""
        if self.proj:
            self.apply("新增標記", edit.add_marker, round(self.pos / self.fps * US) if t_us is None else t_us)

    def on_marker_action(self, action, mid):
        """The timeline's marker menu: rename, colour (a preset "color:#rrggbb", or picked),
        delete ("" : all of them)."""
        if action == "delete":
            self.apply("刪除標記" if mid else "刪除所有標記", edit.delete_marker, mid or None)
            return
        m = next((m for m in edit.markers_of(self.view()) if m["id"] == mid), None)
        if m is None:
            return
        anchor = self.timeline.marker_rect(mid)
        anchor = (self.timeline, anchor) if anchor is not None else None
        if action == "rename":
            name, ok = inplace.ask_name(self, m["name"], anchor)
            if ok:
                self.apply("重新命名標記", edit.rename_marker, mid, name)
        elif action.startswith("color:"):
            self.apply("標記顏色", edit.set_marker_color, mid, action[len("color:"):])
        elif action == "color":
            col = self.pick_live(QColor(m.get("color") or "#4c8dff"), tr("標記顏色"), [m], anchor)
            if col is not None:
                self.apply("標記顏色", edit.set_marker_color, mid, col.name())

    def on_canvas(self, ids, own):
        """畫布 of the compounds the clips ids show: their own (the level's size to start with) or the level's (a group)."""
        level = self.container()
        kids = list(dict.fromkeys(edit.find(level, cid)[1].get("compound_id") for cid in ids))
        kids = [k for k in kids if k]
        if not kids:
            return
        size = self.level_size()
        fn = lambda root: [edit.set_canvas(root, k, own, size) for k in kids]
        if own:
            self.layout_control.convert(N_("畫布：自己的大小"), kids, fn)
        else:
            self.layout_control.convert(N_("畫布：跟外層同一個"), kids, fn, leave=False)

    def do_deselect(self):
        """Ctrl+D: the clips (and tracks) picked on the timeline let go; with nothing picked, the in / out range (入出點) goes."""
        tl = self.timeline
        if tl.auto.sel:
            tl.auto.clear_sel()
        elif tl.selected_ids or tl.selected_id or tl.selected_tracks:
            tl.select(None)
            tl.selected_tracks = set()
            tl.update()
        elif tl.mark_in is not None or tl.mark_out is not None:
            self.set_mark(None)

    def set_mark(self, which):
        tl = self.timeline
        if which is None:
            tl.mark_in = tl.mark_out = None
        elif which == "in":
            tl.mark_in = self.pos
            if tl.mark_out is not None and tl.mark_out < self.pos:
                tl.mark_out = None
        else:
            tl.mark_out = self.pos
            if tl.mark_in is not None and tl.mark_in > self.pos:
                tl.mark_in = None
        tl.update()
        self.marks_changed()

    # -- settings ---------------------------------------------------------------------------------

    def open_settings(self, over=None, page=None, field=""):
        """The settings; over: the window to open them over (the project manager, the wiki), else this one; page / field: the page to
        open at and the setting to point at (the wiki's [[set:page/field|..]] links)."""
        dlg = SettingsDialog(over if isinstance(over, QWidget) else self, self.ulib.root if self.ulib else self.library_root(), self.default_library_root(),
                             self.default_location(), self.autosave_min(), gpu.enabled, self.autosave_limit(),
                             self.autosave_dir or self.autosave_folder(),
                             self.cache_mode(), self.cache_custom(), self.default_cache_base(),
                             root_dir=self.app_root(), autosave_custom=str(self.settings().value("autosave_dir") or ""),
                             ui_scale=ui_scale(), node_gl=str(self.settings().value("node_gl", True)).lower() not in ("false", "0"),
                             preview_gl=str(self.settings().value("preview_gl", PREVIEW_GL_DEFAULT)).lower() not in ("false", "0"),
                             timeline_gl=str(self.settings().value("timeline_gl", TIMELINE_GL_DEFAULT)).lower() not in ("false", "0"),
                             preview_direct=str(self.settings().value("preview_direct", True)).lower() not in ("false", "0"),
                             menu_anim=menuanim.enabled, splash_extra=splash.extra_seconds(), preview_proxy=proxies.enabled,
                             language=str(self.settings().value("language", i18n.SOURCE)), new_size=default_format()[:2],
                             new_fps=default_format()[2], export_dir=self.default_export_dir(), snap_on=self.snap_default(),
                             cache_limit=self.cache_limit_gb(), **self.ram_cache_settings())
        if page:
            QTimer.singleShot(0, dlg, lambda: dlg.show_setting(page, field))
        self.watch_downloads()
        rescale = []                                     # (界面縮放 changed: the offer to restart waits for the dialog to close)
        dlg.applied.connect(lambda v: rescale.append(self.apply_settings(v, offer_restart=False)))   # (確定, and 套用 with the dialog still open)
        self.library_move.stayed.connect(dlg.library_stays)
        self.library_move.elsewhere.connect(dlg.library_elsewhere)
        dlg.exec()
        dlg.deleteLater()
        if any(rescale):
            self.restart_for_scale()

    def apply_settings(self, v, offer_restart=True):
        """Use the settings dialog's values v (SettingsDialog.values()): write them and put them in effect. Whether 界面縮放
        changed (offer_restart: then offer to restart now)."""
        s = self.settings()
        s.setValue("autosave_dir", v["autosave_dir"])
        s.setValue("autosave_min", v["autosave_min"])
        s.setValue("autosave_limit", v["autosave_limit"])
        s.setValue("gpu", v["gpu"])
        s.setValue("node_gl", v["node_gl"])
        s.setValue("preview_gl", v["preview_gl"])
        s.setValue("timeline_gl", v["timeline_gl"])
        s.setValue("preview_direct", v["preview_direct"])
        s.setValue("menu_anim", v["menu_anim"])
        s.setValue(splash.SETTING, v["splash_extra"])
        menuanim.enabled = v["menu_anim"]
        s.setValue("preview_proxy", v["preview_proxy"])
        proxies.enabled = v["preview_proxy"]
        for k in ("ram_cache", "ram_idle", "ram_share", "disk_cache"):
            s.setValue(k, v[k])
        self.apply_ram_cache()
        s.setValue("cache_limit", v["cache_limit"])
        self.apply_cache_limit()
        s.setValue("language", v["language"])
        s.setValue("new_width", v["new_size"][0])
        s.setValue("new_height", v["new_size"][1])
        s.setValue("new_fps", v["new_fps"])
        s.setValue("export_dir", v["export_dir"])
        s.setValue("snap_default", v["snap_on"])
        scale_changed = v["ui_scale"] != ui_scale()
        s.setValue("ui_scale", v["ui_scale"])
        inertia.state.update(v["inertia"])
        inertia.save(s)
        habits.state.update(v["habits"])
        habits.save(s)
        habits.apply()
        if self.history:
            self.history.set_limit(habits.state["undo_limit"])
        if self.proj:                                    # (時間顯示格式)
            self.show_time()
            self.refresh_inspector()
        self.timeline.update()
        self.label_delete_actions()
        self.timeline.update_hbar()
        s.setValue("cache_mode", v["cache_mode"])
        s.setValue("cache_custom_dir", v["cache_custom"])
        self.set_cache_base(self.cache_base_of(v["cache_mode"], v["cache_custom"]))
        gpu.enabled = v["gpu"]
        self.autosave_timer.setInterval(v["autosave_min"] * 60 * 1000)
        if self.autosave_dir:
            recovery.prune(self.autosave_dir, v["autosave_limit"])
        self.library_move.apply(v)                       # (根資料夾, 新專案預設位置 and Library 位置)
        if scale_changed and offer_restart:
            self.restart_for_scale()
        return scale_changed

    # -- layouts (佈局) -----------------------------------------------------------------------------

    def _show_lock(self):
        """The 鎖定版面 button and menu item as the lock of the page's panels is."""
        on = self.page_panels().locked
        for w in (getattr(self, "lock_btn", None), getattr(self, "lock_action", None)):
            if w is not None and w.isChecked() != on:
                w.setChecked(on)

    def _fill_panel_actions(self):
        """The 視窗 menu's panels: checked while open (not closed on purpose; while the layout is locked an open one is not closed here)."""
        panels = self.page_panels()                      # (the page's own: the 聲音 page has its panels)
        self._show_lock()
        for a in self.panel_actions:
            self.panel_menu.removeAction(a)
        self.panel_actions = []
        for key in panels.spec.order:
            if key == "layers" and panels is self.panels and not self.retouch_open:      # (a picture's layers take the timeline's place on the 剪輯 page)
                continue
            a = self.panel_menu.addAction(tr(panels.spec.titles[key]))
            a.setCheckable(True)
            a.setChecked(not panels[key].user_closed)
            a.setEnabled(not (panels.locked and a.isChecked()))
            a.toggled.connect(lambda on, k=key, ps=panels: ps.show(k) if on else ps.close(k))
            self.panel_actions.append(a)

    def closeEvent(self, e):
        self.record.shutdown()
        if self.proj is not None:
            if not self.close_project():
                e.ignore()
                return
            e.ignore()
            self.hide()
            if not os.environ.get("KIASECUT_NO_MANAGER_ON_CLOSE"):       # (the tests: a window closed in one test must not open a dialog nobody answers in the next)
                QTimer.singleShot(0, self.show_project_manager)
            return
        if not self.maybe_save():
            e.ignore()
            return
        self.closing = True
        self.panels.restore_fullscreen()
        self.keep_layout()
        if self.autosave_dir:                            # closed normally: nothing to bring back
            recovery.end(self.autosave_dir)
        if self.fullscreen:
            self.fullscreen.close()
        for t in (self.sync_timer, self.ul_timer, self.clock):   # no new background work once closed
            t.stop()
        self.sound_meter.cancel()
        if self.prewarm is not None:
            self.prewarm.stop()
        self.status.close()
        self.preview_lock.stop()
        self.player.stop()
        if self._thumb_engine is not None:
            self._thumb_engine.close()
        closedwindows.stop(self)
        self.layer_videos.stop()
        tasks = list(self.tasks)                         # background work still running: let it end (nothing tells it to stop)
        for th, _task in tasks:
            th.quit()
        waitend.end(self, [(tr("預覽"), self.player.thread.isRunning), (tr("圖層的縮圖"), self.layer_videos.runs)],
                    [(task.what, th.isRunning) for th, task in tasks], (self, tasks))
        super().closeEvent(e)


def ui_scale():
    """界面縮放 in percent, as saved in the settings (100 without one)."""
    try:
        return max(50, min(300, int(QSettings(*MainWindow.SETTINGS).value("ui_scale", 100))))
    except (TypeError, ValueError):
        return 100


def ui_language():
    """The interface's language (i18n.py), as saved in the settings; KIASECUT_LANG overrides it."""
    return os.environ.get("KIASECUT_LANG") or str(QSettings(*MainWindow.SETTINGS).value("language", i18n.SOURCE))


def add_mask_ghost(view, cid, opacity, effect=None):
    """Into view (a private copy: changed in place): clip cid as it is without its mask, at opacity times its own, on a track
    of its own just under the clip's - 顯示被遮住的部分 (ghost_target). effect: an effect's mask instead - the clip with that
    effect working all over, faint, just OVER it (what the effect would do outside its mask). Nothing when the clip is not
    there."""
    def look(tracks):
        for i, t in enumerate(tracks):
            for c in t.get("clips") or ():
                if c.get("id") == cid:
                    ghost = copy.deepcopy(c)
                    ghost["id"] = cid + "~ghost"
                    for k in (("transition", "matte_only") if effect else ("mask", "transition", "matte_only")):
                        ghost.pop(k, None)
                    for e in ghost.get("effects") or () if effect else ():
                        if e.get("id") == effect:
                            e.pop("mask", None)
                    tf = ghost.setdefault("transform", {})
                    op = tf.get("opacity", 1.0)
                    if curves.is_animated(op):
                        for key in op["keys"]:
                            key[1] *= opacity
                            key[3] *= opacity
                            key[5] *= opacity
                    else:
                        tf["opacity"] = float(op if isinstance(op, (int, float)) else 1.0) * opacity
                    tracks.insert(i + 1 if effect else i, {"id": "~ghost", "kind": t.get("kind", "video"), "name": "", "clips": [ghost]})
                    return True
                if c.get("tracks") and look(c["tracks"]):
                    return True
        return False
    look(view["tracks"])


def run(argv, window=None):
    """The program. window: another program's own window class made of this one (KiaseLive's editor), which opens what it is to show
    itself, in start(argv): no start-up picture, project manager or recovery then."""
    i18n.set_language(ui_language())                # (before any widget gets its text)
    if sys.platform.startswith("linux"):
        # Qt 6.12's own PipeWire sound output crashed the program as playing started (in
        # pw_stream_connect); its PulseAudio one (PipeWire serves it too) does not.
        # QT_AUDIO_BACKEND=pipewire in the environment still picks the former.
        os.environ.setdefault("QT_AUDIO_BACKEND", "pulseaudio")
    scale = ui_scale()
    if scale != 100:
        os.environ.setdefault("QT_SCALE_FACTOR", f"{scale / 100:g}")   # 界面縮放 (設定): the whole interface, at start
    if sys.platform == "android":
        QApplication.setAttribute(Qt.AA_DontUseNativeMenuBar)       # the menus in the window, not behind the system's "..."
    direct = False
    gpuselect.apply_saved(str(QSettings(*MainWindow.SETTINGS).value(gpuselect.SETTING, "") or ""))     # 顯卡 (設定): before any GL context
    proxies.enabled = str(QSettings(*MainWindow.SETTINGS).value("preview_proxy", True)).lower() not in ("false", "0")     # 預覽代理檔 (設定)
    menuanim.enabled = str(QSettings(*MainWindow.SETTINGS).value("menu_anim", True)).lower() not in ("false", "0")     # 選單動畫 (設定)
    if sys.platform != "android":                               # 預覽直接用 GPU 貼圖 (sharedgl.py): Qt's GL contexts share one group
        st = QSettings(*MainWindow.SETTINGS)
        on = lambda key: str(st.value(key, True)).lower() not in ("false", "0")
        if on("preview_gl") and on("preview_direct") and sharedgl.wanted():
            sharedgl.configure_application()
            direct = True
    if sys.platform == "win32":                      # the task bar groups KiaseCut's windows as its own, with its logo (before the first window), not as python.exe's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(window.APP_ID if window else "KiaseCut.KiaseCut")
        except Exception:
            pass
    app = QApplication(argv)
    name_application(app)                            # its data folder is "kiasecut" however the program was started
    glcurrent.install(app)                           # Qt's current GL context stays known after the program's own GL work (glcurrent.py)
    qtlang.install(app)                              # Qt's own texts (OK / Cancel / Yes…) in the interface's language
    if window is None:
        splash.show()                                # 啟動畫面 (splash.py)
    splash.step(0, "Starting")
    if direct:
        try:
            sharedgl.prepare()
            sharedgl.ENABLED = True
        except Exception:
            sharedgl.ENABLED = False
    if sys.platform in ("android", "linux"):
        androidfiles.install()                      # the folders on the left of the file dialog (Android: also Qt's own dialog)
    if sys.platform == "android":
        dialogframe.install()                       # a title bar, a ✕ and an outline on every dialog (the system gives none)
        touch.install_scrolling()                   # one finger scrolls every list and panel; a hold first, then it drags
    look.apply(app, sheet=False)                    # the same on every platform; MainWindow puts the style sheet on
    symbolfont.install()                            # ▸ ✎ ✕ ⌫ …: the program's own symbol font (Android drew empty boxes)
    softkeyboard.install()                          # the field typed in stays above the on-screen keyboard (Android)
    middledrag.install()                            # 中鍵拖拽 on every scroll area
    fontkeep.install()                              # the fonts painters are given stay loaded
    escapekey.install()                             # Esc leaves a field; on Android the Back key is Esc
    menudebug.install()                             # (a log of the menus' events, for the tablet)
    menubartap.install()                            # a finger from one title of the menu bar to the next swaps the menus (Android)
    sashtouch.install()                             # the lines between panels are let go by a hold, with a finger (Android)
    softdrag.install()                              # a finger's drags (the library to the timeline) are made by the program on Android
    menuanim.install()                              # menus open from big and blurred to what they are
    winmenu.install()                               # menus are drawn in the window (winmenu.py): the bar's titles, the system's own menus
    mousebind.install()                             # 按鍵行為: side buttons as other buttons, commands on buttons (mousemap.py); last: first in line
    # the logo (logo.py: icon/app-icon/kiase-cut/ beside the package) on every window;
    # Wayland desktops take the icon from kiasecut.desktop instead, found by this name
    app.setDesktopFileName("kiasecut")
    from .. import logo
    if logo.path("kiase-cut"):
        app.setWindowIcon(QIcon(logo.path("kiase-cut")))
    startup_window = len(argv) > 1
    win = (window or MainWindow)()
    inputstate.install(win)                          # Ctrl+Alt+Shift+R: lets go of what holds the mouse (inputstate.py)
    closedwindows.install(win)                       # closed dialogs and context menus nothing holds any more are deleted (closedwindows.py)
    if sys.platform == "android":
        wheelkeys.install()                          # Ctrl / Shift + a mouse's wheel: Qt's events come without the keys
        androidbar.install(win)                      # our own status bar; Android's are hidden (fullscreen) until a swipe from an edge
        if startup_window:
            win.showFullScreen()
    else:
        splash.step(85, "Opening the window")
    if sys.platform == "android" and not androidfs.can_read():
        splash.finish(win)                           # (the picture stays on top: it would hide the message)
        if not androidfs.request_all_files():        # (the settings page opens by itself; by hand only when it cannot)
            QMessageBox.information(win, tr("需要權限"), tr(androidfs.HOW_TO_ALLOW))

    if window is not None:
        win.start(argv)
        return waitend.leave(app.exec())

    def go():                                        # (with 多欣賞幾秒 the window waits for the start-up picture)
        if startup_window:
            if sys.platform != "android":
                win.show()
            splash.finish(win)
        win.begin_session()
        win.start_prewarm()                          # (it waits a few seconds, and while the program is at work)
        if win.offer_recovery():
            if sys.platform == "android":
                win.showFullScreen()
            else:
                win.show()
            splash.finish(win)
        elif startup_window:
            a = argv[1]
            if a.endswith(workspace.EXTS):
                win.open_path(os.path.abspath(a))
            else:
                win.import_draft_file(a)
        else:                                        # no project: pick one first (or the last one, 開啟程式時)
            QTimer.singleShot(0, win.start_without_file)
        QTimer.singleShot(0, win.offer_start_guide)      # (the first start only: 要不要看入門？)

    splash.after(go)
    return waitend.leave(app.exec())
