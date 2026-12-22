"""Main window (Jianying-like): media library, preview, inspector, timeline.

Editing can happen on the main timeline or inside a compound clip (double-click it);
`path_ids` is the chain of compound clips that are open. Its first entry can instead be
"cmp:<compound id>": that compound opened by itself, from the compound list, so one that no
clip shows (a _thumbnail, a mask's) can be edited too. Every edit runs through one undo
history on the whole project, applied to whichever level is open.
"""
import atexit
import copy
import functools
import hashlib
import json
import shiboken6
import math
import os
import pickle
import re
import shutil
import subprocess
import zipfile
import sys
import threading
import time
import weakref

from PySide6.QtCore import (QEvent, QFile, QFileSystemWatcher, QMimeData, QObject, QPointF, QRect, QSettings, QSize,
                            QStandardPaths, Qt, QProcess, QProcessEnvironment,
                            QThread, QTimer, QUrl, Signal, Slot)
from PySide6.QtGui import (QAction, QColor, QCursor, QDesktopServices, QDrag, QGuiApplication, QIcon, QImage, QKeySequence,
                           QPainter, QPixmap)
from PySide6.QtWidgets import (QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QDialog, QDockWidget, QDialogButtonBox, QFileDialog, QGraphicsView, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenuBar, QPlainTextEdit, QMessageBox, QProgressDialog, QSpinBox, QTextBrowser, QMenu, QToolButton, QWidgetAction,
                               QPushButton, QScrollArea, QSizePolicy, QSlider, QSplitter, QStackedWidget, QTabBar, QTextEdit, QToolBar,
                               QVBoxLayout,
                               QWidget)

from .. import (androidfs, assets, build, soundmeter, tracking, camera, components, curves, edit, fonts, fx, gizmos, gpu, i18n, keybatch, layouts, lfo, library, lights, mesh, models, parenting, prewarm, project, recovery, winjob,
               mapping, nodegraph, rack, racklinks, relink, render, renderexport, sysmem, textlayout, textpresets, thumbnail, toolsdata, userlib, viz, waveform, workspace)
from .. import features, keysets, liveedit, mousemap, shortcuts, theme, transitions
from ..client import EngineClient
from ..session import OPEN_PREFIX, Session, container_of, is_static_level, level_view, open_kid_of, walk_path  # noqa: F401  (re-exported)
from ..i18n import N_, tr
from .. import interchange
from ..importers import jianying, kdesign, lunacy
from .audio_page import AudioPage
from .clip_sound import ClipSound, EffectsHost
from .assets_panel import AssetsPanel
from . import colorpick, popover, winmenu
from .toolbarscroll import ToolbarScroll
from .colorpick import pick_color, qcolor, rgba
from .font_dialog import FontMapDialog
from . import missing_folder
from .relink_dialog import DONT_OPEN, RelinkDialog
from . import ask as questions
from .compounds import PREFIX as COMPOUND_PREFIX, CompoundPanel
from .docks import Dock, Panels
from .curve_editor import CurveEditor, param_rows as curve_param_rows
from .keysheet import KeySheet
from .scopes_panel import ScopesPanel
from .. import scopes
from .track_control import TrackControl
from .recorder import RecordControl, inputs as recorder_inputs
from .track_panel import TrackPanel
from .beat_panel import BeatPanel
from .effects_panel import EffectsPanel
from . import node_editor, node_style, searchbox
from .. import clipstore, gpuselect, proxies, sharedgl, vfxtree
from . import closedwindows, followmenu, inputstate, pentool, qtlang, sound_follow, splash, statusbar, systempaste
from .. import cachelimit, pathfollow
from .. import textvars, vector, soundedit
from .node_editor import NodeEditor
from .export_dialog import QUALITY, ExportDialog, ExportProgress, InputLock
from .inspector import Inspector
from .library import LibraryPanel, dropped_paths
from .layers import LayerPanel
from .toolstrip import ToolStrip
from .params import ParamList, clip_name
from .player import PLAY_SCALES, RATES, Player
from .project_dialogs import CompoundSizeDialog, NewProjectDialog, ProjectInfoDialog, default_format
from .project_manager import ProjectManager
from .settings_dialog import SettingsDialog
from .still_dialog import StillDialog
from .subtitle_panel import SubtitlePanel
from .subtitle_list import SubtitleList
from .userlib_panel import UserLibraryPanel
from .browsers import CATEGORY_BROWSER as BROWSER_OF, LazyPage, MinePage, SourceBrowser
from .vfx_panel import VfxPanel, dropped_fx
from .vfxnodes import dropped_vfx
from .vfxnodes import VfxNodePanel
from . import androidbar, androidfiles, appevents, autosub_dialog, matting_dialog, glcurrent, beat_dialog, dialogframe, exprdialog, escapekey, fontkeep, sounddialog, habits, icons, inertia, inplace, lfodialog, look, mapdialog, menuanim, menubartap, menudebug, middledrag, mousebind, previewlock, sashtouch, softdrag, softkeyboard, symbolfont, touch, typecaret, wheel, wheelkeys
from .livesync import LiveSync
from .soundrec import SoundAuto
from ..soundauto import MASTER_LANE
from .rack_panel import RackPanel
from .steadylabel import SteadyLabel
from .meter import MeterPanel
from .screentick import ScreenTimer
from .meter_worker import MeterWorker
from .pentool import PenBar
from .preview import GL_DEFAULT as PREVIEW_GL_DEFAULT, FullscreenPreview, Preview
from .preview import base_size as preview_base_size
from .timebase import button_text, edit_timebase
from .timeline import GL_DEFAULT as TIMELINE_GL_DEFAULT, MEDIA_MIME, US, Timeline, clock_code, time_text, timebase_of, timecode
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

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    @Slot()
    def run(self):
        try:
            self.finished.emit(self.fn(self.progress.emit))
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


QUALITIES = (("1×", 1.0), ("1/2×", 0.5), ("1/4×", 0.25), (N_("自動"), None))       # 預覽畫質
OVERFLOW = 0.5                 # 顯示畫布外: how much round the canvas is drawn too, as a fraction of the canvas on each side
RETOUCH = "design"              # the built-in layout the 製圖 page shows (layouts.BUILTIN)
PLAYING_PROPS_MS = 100         # while playing, the selection's panels show its values this often
COMPILE_GRACE = 1.5           # seconds after the shaders window opened from which a picture that compiled nothing closes it
EXPORT_PICTURE_S = 0.25        # an export drawn here shows its picture at most this often (a scaled copy: ~1.5 ms each)
BLANK_PREFIX = "new:"           # blank tab id ("new:1", ...) for picking a timeline or compound to open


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


def same_group(c, other, group):
    """The group of clip other that matches group of clip c: itself, or for a filter's
    parameters (fx:<effect id>, fxmask:, fxmix:) the same filter at the same place among other's
    filters of that kind; None when other has none."""
    if not group.startswith(("fx:", "fxon:", "fxmask:", "fxmix:", "fxsrc:", "fxnode:")):
        return group
    kind, eid = group.split(":", 1)
    eid, colon, name = eid.partition(":")                 # (fxsrc:<effect id>:<colour param>, fxnode:<effect id>:<node id>)
    mine = c.get("effects") or []
    e = next((e for e in mine if e["id"] == eid), None)
    if e is None:
        return None
    n = [x["id"] for x in mine if x["filter"] == e["filter"]].index(eid)
    theirs = [x for x in other.get("effects") or [] if x["filter"] == e["filter"]]
    return f"{kind}:{theirs[n]['id']}{colon}{name}" if n < len(theirs) else None


def many(clips):
    """"（N 個片段）" for an undo label of an edit of several clips."""
    return tr("（{n} 個片段）").format(n=len(clips)) if len(clips) > 1 else ""


def group_holder(c, group, create=False):
    """The dict of clip c that holds the parameters of `group` ("transform", "mask", "clip", ...,
    or "fx:<effect id>" / "fxmask:<effect id>" / "fxmix:<effect id>" for a filter's own,
    "place:<param id>" for where a component's picture sits)."""
    if group.startswith("place:") and not create:
        return (c.get("places") or {}).get(group[6:]) or {}
    if group.startswith(("fx:", "fxon:", "fxmask:", "fxmix:", "fxsrc:", "fxnode:", "place:", "tvar:", "sfx:", "sfxon:")):
        try:
            return edit.holder(c, group)
        except edit.EditError:
            return {}
    if group == "clip":
        return c
    return c.setdefault(group, {}) if create else (c.get(group) or {})


LAYER_THUMB_WAIT_MS = 200


def unplaced(c):
    """Clip c as far as its picture goes: its node effects without where each node sits in the editor (a node moved there
    changed nothing of the picture, and drawing the layer's small picture again made letting go of a node take half a second)."""
    es = c.get("effects")
    if not es or not any(isinstance(e.get("graph"), dict) for e in es):
        return c
    return dict(c, effects=[dict(e, graph=dict(e["graph"], nodes={
        nid: {k: v for k, v in n.items() if k not in ("x", "y")} for nid, n in e["graph"]["nodes"].items()}))
        if isinstance(e.get("graph"), dict) and isinstance(e["graph"].get("nodes"), dict) else e for e in es])


def static_label(comp):
    """轉為靜態複合片段, or 轉為靜態元件 for a component."""
    return tr("轉為靜態元件") if components.is_component(comp) else tr("轉為靜態複合片段")


class _Transport:
    """The preview's playback, for a dialog that lets it go on (sounddialog.py)."""

    def __init__(self, win):
        self.win = win

    def playing(self):
        return self.win.player.worker.playing

    def time_us(self):
        return self.win.playhead_us()

    def toggle(self):
        w = self.win.player.worker
        if w.playing:                   # (where it is, whatever 播放模式 says: it is being looked at)
            w.set_playing(False)
        else:
            self.win.toggle_play()

    def seek(self, us):
        w = self.win.player.worker
        w.request_seek(round(us / US * self.win.fps))      # (not MainWindow.seek, which stops playing)

    def alone(self, samples):
        self.win.player.worker.set_alone(samples)


def _adds_clips(fn):
    """A MainWindow method that adds clips at once (from a list, a drop): with 加入片段後播放頭 移到新片段的結尾 the playhead goes
    to their end (MainWindow.watch_added); nothing is waited for after it returns."""
    @functools.wraps(fn)
    def run(self, *a, **k):
        watch = getattr(self, "watch_added", None)      # (tests run these methods on stand-ins of the window)
        if watch is not None:
            watch()
        try:
            return fn(self, *a, **k)
        finally:
            if watch is not None:
                self.added_watch = None
    return run


def too_new_box(parent, path, exc):
    """A project file this KiaseCut cannot read (project.TooNew): it needs a newer one."""
    who = tr("儲存它的是 {who}。").format(who=exc.written_by) if exc.written_by else ""
    QMessageBox.warning(parent, tr("需要更新 KiaseCut"),
                        tr("這個專案需要較新版本的 KiaseCut 才能開啟，請先更新 KiaseCut。{who}\n\n{path}\n（專案格式 {v}，至少要能讀格式 {need}；這個 KiaseCut 能讀到格式 {mine}）")
                        .format(who=who, path=path, v=exc.version, need=exc.min_reader, mine=project.VERSION))


def newer_note(parent, proj):
    """Once, as a project saved by a newer KiaseCut opens: it is edited here, what this one does not know is kept."""
    if not project.newer(proj):
        return
    who = proj.get("written_by")
    QMessageBox.information(parent, tr("較新版本的專案"),
                            (tr("這個專案是用較新版本的 KiaseCut（{who}）儲存的。").format(who=who) if who else
                             tr("這個專案是用較新版本的 KiaseCut 儲存的。"))
                            + tr("\n\n可以照常開啟和編輯，但新版加入的部分內容在這裡可能不會顯示。儲存時這些內容會原樣保留。"))


def repaired_note(parent, path):
    """Once, as a project opens whose canvas size or frame rate could not be used (project.repair_canvas): what was put in
    their place (saved so when the project is saved)."""
    if not project.repaired:
        return
    lines = "\n".join(tr("{field}：{was} → {now}").format(field=field, was=was, now=now) for field, was, now in project.repaired)
    QMessageBox.warning(parent, tr("專案檔已修正"),
                        tr("這個專案檔的畫布大小或影格速率不能用（檔案可能被手動改過或已損壞），已經換成可以用的值：\n\n{lines}\n\n{path}\n\n儲存專案時會存成新的值。")
                        .format(lines=lines, path=path))


class _ClipNumber(followmenu.Follower):
    """Number prop of clips ids of the open level, for the menu of what it can follow."""

    def __init__(self, win, ids, prop, have):
        self.win, self.ids, self.prop, self.have = win, ids, prop, have

    def put(self, what, label="綁定全局參數"):
        self.win.set_prop_exprs(label, self.ids, self.prop, what)

    def bind(self, name):
        self.win.bind_rack(self.ids, self.prop, name)

    def bind_new(self):
        self.win.new_rack_and_bind(self.ids, self.prop)

    def ask_expression(self):
        self.win.ask_prop_expr(self.ids, self.prop)

    def ask_lfo(self):
        self.win.ask_prop_lfo(self.ids, self.prop)

    def copy_lfo(self):
        self.win.copy_prop_lfo(self.ids[0], self.prop)

    def paste_lfo(self):
        self.win.paste_prop_lfo(self.ids, self.prop)


class MainWindow(QMainWindow):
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
    PARAM_LABELS = {("transform", "x"): N_("位置"), ("transform", "y"): N_("位置"), ("transform", "scale"): N_("縮放"),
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

    def __init__(self):
        super().__init__()
        theme.load_active(theme.folder_in(self.app_root()), self.settings())     # (主題: the colours in use, before the widgets take any)
        self.resize(1600, 940)
        QTimer.singleShot(6000, self.make_wiki_demos)
        self.session = Session()         # the project, its history, the open level, the selection (session.py)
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

        self.vfxnodes = VfxNodePanel()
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
        store = (lambda k, d: self.settings().value(k, d), lambda k, v: self.settings().setValue(k, v))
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
        self.preview.penFinished.connect(self.on_pen_finished)
        self.preview.penFinishedIn.connect(lambda paths, gid: self.add_path_clip(paths, "鋼筆路徑", into=gid))
        self.preview.maskPathDrawn.connect(lambda cid, paths: self.apply("畫遮罩路徑", lambda lvl: edit.set_mask_path(lvl, cid, paths)))
        self.preview.contextRequested.connect(self.preview_menu)
        self.preview.penToggled.connect(self.on_pen_toggled)
        self.preview.pencilToggled.connect(self.on_pencil_toggled)
        self.preview.pencilFinished.connect(lambda paths: self.add_path_clip(paths, "鉛筆路徑"))
        self.preview.pencilFinishedIn.connect(lambda paths, gid: self.add_path_clip(paths, "鉛筆路徑", into=gid))
        self.preview.shapeDrawn.connect(self.on_shape_drawn)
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
        self.tl_params.paramUnbind.connect(self.unbind_params)
        self.tl_params.paramAction.connect(self.layer_param_action)
        self.tl_params.defaultDropped.connect(self.param_default_dropped)
        self.tl_params.paramExpr.connect(self.layer_param_expr)
        self.tl_params.paramAdd.connect(self.layer_param_add)
        self.tl_params.picture_of = self.dropped_picture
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
        lp.paramBind.connect(self.layer_param_bind)
        lp.paramUnbind.connect(self.unbind_params)
        lp.paramAction.connect(self.layer_param_action)
        lp.defaultDropped.connect(self.param_default_dropped)
        lp.paramExpr.connect(self.layer_param_expr)
        lp.paramAdd.connect(self.layer_param_add)
        lp.params_box.picture_of = self.dropped_picture
        lp.componentRequested.connect(lambda: self.open_kid() and self.component_kind(self.open_kid(), True))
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
        rp.action.connect(self.on_rack_action)
        rp.addRequested.connect(self.add_rack_param)
        rp.set_fonts(getattr(self, "fonts", None) or [])
        rp.importRequested.connect(self.import_rack)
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
        self.record = RecordControl(self)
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
            add(sub, name, lambda op=op, name=name: self.path_boolean(op, name))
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
        for k, tl in project.timelines(self.proj):
            it = QListWidgetItem("🎬 " + (tl.get("name") or tr("時間線")))
            it.setData(Qt.UserRole, k)
            self.blank_list.addItem(it)
        hidden = project.group_compounds(self.proj)
        comps = sorted(((k, v) for k, v in (self.proj.get("compounds") or {}).items()
                        if k not in hidden and not v.get("fit")),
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

    def open_tab(self, key, force=False):
        """Show a tab: a timeline (as it was left), a compound opened by itself, or a blank tab."""
        if not self.proj:
            return
        cur = self.current_tab()
        if key == cur and not force:
            self._update_timeline_tabs()
            return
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
                self.panels.restore(*layouts.unpack(ws["panels"]))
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
        if isinstance(full, str) and full in self.panels.docks and full not in self.panels.spec.bars:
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

    def show_compound(self, tl_id, parent_path, cid):
        """From the compound list: open the tab holding the clip, select it, seek to it."""
        try:
            node, parent_clip = self.proj, None
            for pid in parent_path:
                parent_clip = edit.find(node, pid)[1]
                node = parent_clip["compound"]
            _, c = edit.find(node, cid)
        except edit.EditError:
            return
        if parent_clip is not None:
            ref = project.ref_of(parent_clip)
            if ref:
                self.open_in_tab(ref)
        elif tl_id:
            self.open_in_tab(tl_id)
        self._switch_level(round(c["start_us"] / US * self.fps), select=c)

    def open_compound_path(self, tl_id, path):
        """From the compound list: open that compound in a tab of its own."""
        try:
            node, c = self.proj, None
            for pid in path:
                c = edit.find(node, pid)[1]
                node = c["compound"]
        except edit.EditError:
            return
        ref = project.ref_of(c) if c else None
        if ref:
            self.open_in_tab(ref)

    def open_compound_entry(self, kid):
        """From the compound list: open compound kid in a tab of its own."""
        if not self.proj or kid not in self.proj.get("compounds", {}):
            return
        self.open_in_tab(kid)

    def enter_compound(self, cid):
        _, c = edit.find(self.container(), cid)
        ref = project.ref_of(c)
        if ref:
            self.open_in_tab(ref)

    def scene_group(self):
        """A group or compound of the open level whose own camera is on, to open the 3D 視角 in: the selected one, else the only one under
        the playhead. None when there is none (or the open level is a scene itself)."""
        if self.preview.view3d.available() or not self.proj:
            return None
        has = lambda c: c is not None and c.get("compound_id") and camera.on(c.get("camera"))
        sel = self.timeline.selected if len(self.timeline.selected_ids) == 1 else None
        if has(sel):
            return sel
        t = self.playhead_us()
        here = [c for tr in self.view()["tracks"] if tr["kind"] != "audio" for c in tr["clips"]
                if has(c) and c["start_us"] <= t < c["start_us"] + c["duration_us"]]
        return here[0] if len(here) == 1 else None

    def enter_scene(self, c):
        """Go into group / compound clip c as a level of the path (its camera is that level's), at the time the playhead shows in it."""
        if project.is_static(c):
            inner = 0.0
        else:
            inner = c.get("source_start_us", 0) + (self.playhead_us() - c["start_us"]) * project.speed(c)
        self.path_ids = list(self.path_ids) + [c["id"]]
        self._switch_level(max(0, round(inner / US * self.fps)))

    def on_view3d_btn(self, on):
        """The 3D button: in a level that is not a scene but holds a group with its camera on, go into that group first (Esc comes back)."""
        if on and not self.preview.view3d.available():
            c = self.scene_group()
            if c is not None:
                self.enter_scene(c)
        self.view3d_btn.setChecked(self.preview.set_view3d(on))

    def leave_compound(self):
        if not self.path_ids:
            if self.fullscreen:
                self.fullscreen.close()
            return
        cid = self.path_ids.pop()
        if cid.startswith(OPEN_PREFIX):                  # a compound opened by itself: back where it was opened
            self.path_ids = [p for p in getattr(self, "_return_path", []) if not p.startswith(OPEN_PREFIX)]
            try:
                self.container()
            except (edit.EditError, KeyError):
                self.path_ids = []
            self._switch_level(getattr(self, "return_pos", 0) if not self.path_ids else 0)
            return
        _, c = edit.find(self.container(), cid)
        if project.is_static(c):                         # (its time does not map onto the outer one)
            outer = round(c["start_us"] / US * self.fps)
        else:
            k = project.speed(c)                         # inner time back to outer time
            outer = round((c["start_us"] + (self.pos / self.fps * US - c.get("source_start_us", 0)) / k)
                          / US * self.fps)
        self._switch_level(max(0, outer), select=c)

    def _switch_level(self, pos, select=None):
        self.player.worker.set_playing(False)
        self.timeline.mark_in = self.timeline.mark_out = None      # selections belong to a level
        self.marks_changed()
        if self._level_key is not None and self.timeline.proj is not None:      # back to a level: as it was left
            self.level_zoom[self._level_key] = {k: v for k, v in self.timeline.view_state().items()
                                                if k in ("scroll_s", "px_per_s")}
        self._level_key = (self.current_tab(), tuple(self.path_ids))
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

    def maybe_save(self):
        if not self.dirty:
            return True
        ans = QMessageBox.question(self, tr("尚未儲存"), tr("專案有未儲存的修改，要先儲存嗎？"),
                                   QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if ans == QMessageBox.Save:
            return self.save_project()
        return ans == QMessageBox.Discard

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

    def default_location(self):
        s = self.settings().value("project_dir")
        if s and self.app_only(str(s)):                     # (remembered before the app might use the shared storage)
            s = os.path.join(self.app_root(), "Projects").replace("\\", "/")
        if s and os.path.isdir(str(s)):
            return self.projects_root(str(s))
        docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or os.path.expanduser("~")
        old = os.path.join(docs, "tesetoa")                 # the program's earlier name
        if os.path.isdir(old) and not os.path.isdir(os.path.join(docs, "KiaseCut")) and \
                not self.settings().value("root_dir"):
            return old.replace("\\", "/")
        root = self.app_root()
        try:
            os.makedirs(root, exist_ok=True)                # (a fresh install has no Documents/KiaseCut yet: the manager and file dialogs need it)
            if not workspace.find_projects(root):           # (none beside the root folder's own: projects go in Projects, remembered, so it stays so)
                projects = os.path.join(root, "Projects").replace("\\", "/")
                os.makedirs(projects, exist_ok=True)
                self.settings().setValue("project_dir", projects)
                return projects
        except OSError:
            pass
        return root

    def app_only(self, folder):
        """Android: whether folder is a projects folder in the app's own storage (what was at hand before the user allowed
        "all files access"; Android deletes it along with the app) that the shared Documents can take the place of: it is
        empty, and the user did not choose it."""
        if sys.platform != "android" or not androidfs.documents() or \
                self.settings().value("project_dir_chosen") in (True, "true"):
            return False
        own = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
        folder = os.path.abspath(folder)
        if not own or not folder.startswith(os.path.abspath(own) + os.sep):
            return False
        return not os.path.isdir(folder) or not os.listdir(folder)

    def projects_root(self, folder):
        """The projects folder: what 設定 or the manager's ✎ chose. A folder left behind by the old way (every opened project made its folder
        the projects folder, so it drifted deeper) goes back up to its top folder under the root folder."""
        if self.settings().value("project_dir_chosen") in (True, "true"):
            return folder
        root = os.path.abspath(self.app_root())
        a = os.path.abspath(folder)
        if a.startswith(root.rstrip(os.sep) + os.sep):
            top = a[len(root.rstrip(os.sep)) + 1:].split(os.sep)[0]
            return os.path.join(root, top).replace("\\", "/")
        return folder

    def recent(self):
        v = self.settings().value("recent", [])
        v = v if isinstance(v, list) else ([v] if v else [])
        return [str(p) for p in v]

    def remember(self, path):
        s = self.settings()
        s.setValue("recent", [path] + [p for p in self.recent() if p != path][:9])

    def _fill_recent(self):
        m = self.recent_menu
        m.clear()
        have = [p for p in self.recent() if os.path.exists(p)]
        for p in have:
            m.addAction(f"{workspace.project_name(p)}    {workspace.root_of(p)}", lambda p=p: self.open_recent(p))
        if not have:
            m.addAction(tr("（沒有）")).setEnabled(False)
        else:
            m.addSeparator()
            m.addAction(tr("清除清單"), lambda: self.settings().setValue("recent", []))

    def open_recent(self, path):
        if self.maybe_save():
            return self.open_path(path)
        return False

    def start_without_file(self):
        """The program started with no project given: 開啟程式時 (設定 ▸ 一般) opens the project manager, or the last project
        of 最近 - the manager when that one is gone or does not open."""
        last = next(iter(self.recent()), "")
        if habits.state["start"] == "last" and last and os.path.isfile(last):
            if sys.platform == "android":
                self.showFullScreen()
            else:
                self.show()
            splash.finish(self)
            if self.open_recent(last):
                return
            self.hide()
        self.show_project_manager()

    def show_project_manager(self):
        """Every project with its thumbnail; open one, or start / find another. One manager at a time: while it is open, asking for
        it again (the editor window closed by hand) brings that one forward."""
        if getattr(self, "_manager", None) is not None and shiboken6.isValid(self._manager):
            self._manager.show()
            self._manager.raise_()
            self._manager.activateWindow()
            return
        # The editor window is hidden while there is no project, so the manager closing is Qt's "last window closed": the quit it
        # asks for ends the program as soon as the next loop runs - the system's file dialog of 開啟其他專案… (no Qt window) never
        # showed. Held until the editor window is shown; giving up in the manager quits by itself (below).
        quits = QApplication.quitOnLastWindowClosed()
        QApplication.setQuitOnLastWindowClosed(False)
        try:
            self._project_manager_loop()
        finally:
            QApplication.setQuitOnLastWindowClosed(quits)

    def _project_manager_loop(self):
        """show_project_manager's: the manager until a project is open, or the program is left."""
        while True:
            # (the editor window hidden - started without a project, or closed by hand - the manager is a window of its
            # own: on Windows a dialog owned by a hidden window gets no button on the task bar)
            owner = self if self.isVisible() or sys.platform == "android" else None
            dlg = ProjectManager(owner, self.default_location(), self.recent(), current=self.path,
                                 close_current=self.close_project_from_manager if self.proj else None,
                                 open_settings=self.open_settings)
            self._manager = dlg
            dlg.show()
            splash.finish(dlg)
            try:
                accepted = dlg.exec() == QDialog.Accepted
            finally:
                self._manager = None
            if dlg.new_location:                             # ✎: the projects folder changed there
                self.settings().setValue("project_dir", dlg.new_location)
                self.settings().setValue("project_dir_chosen", True)
            if dlg.moved or dlg.removed:                     # projects moved, renamed or deleted there
                moved = dict(dlg.moved)
                rec = [moved.get(p, p) for p in self.recent() if p not in dlg.removed]
                self.settings().setValue("recent", rec)
            selected = accepted and bool(dlg.choice)
            if selected:
                what = dlg.choice[0]
                if what == "open":
                    ok = self.open_recent(dlg.choice[1])
                elif what == "new":
                    ok = self.new_project(dlg.choice[1])
                else:
                    ok = self.open_project()
                if not ok and self.proj is None:
                    continue
            elif self.proj is None:
                if self.close():
                    QApplication.quit()
                return
            break
        if sys.platform == "android":
            self.showFullScreen()
        else:
            self.show()

    def close_project(self):
        """關閉專案: the editor is again as before one is opened. Whether it closed (False: the user chose to keep it,
        over unsaved changes)."""
        if self.proj is None:
            return True
        self.player.worker.set_playing(False)
        self.keep_workspace()
        if not self.maybe_save():
            return False
        self.sync.clear()
        self.sound_auto.clear()
        self.sync_timer.stop()
        for panel in (self.inspector, self.mask_panel, self.effects):
            panel.timer.stop()
            panel.pending.clear()
        if self.fullscreen:
            self.fullscreen.close()
        self.close_compile_progress()
        if self.font_dlg is not None:
            self.font_dlg.close()
        self.font_check = None
        self.player.worker.set_loop(None)
        self.player.worker.set_view(None, None)
        self.proj = self.history = self.path = self.root = None
        self.dirty = False
        self._session(autosave=None)
        self._autosaved = self.new_location = self.pending_seek = None
        self.path_ids, self.open_tls, self.tl_views = [], None, {}
        self.nodes.reset_tabs()
        self.blank_tab = None
        self.level_zoom, self._level_key, self.timebases, self.tb_key = {}, None, {}, None
        self._thumb_renderer = None
        self.sound_meter.forget()
        self.pos = self.length = 0
        self.time_lbl.setText(timecode(0, 30))
        self.dur_lbl.setText("")
        self.timeline.mark_in = self.timeline.mark_out = None
        self.timeline.set_project(None)
        self.watch_media()
        self.refresh_library()
        self._update_title()
        self._update_crumb()
        self._update_buttons()
        self.refresh_inspector()
        self.preview.show_image(None)
        manager = getattr(self, "_manager", None)
        if manager is not None and shiboken6.isValid(manager):       # (a project manager open meanwhile: its 關閉目前專案 has nothing to close)
            manager.project_closed()
        return True

    def close_project_from_manager(self):
        """Close the current project and hide the editor while its manager remains open."""
        if not self.close_project():
            return False
        self.hide()
        return True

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

    def on_text_anim(self, ids, action, arg):
        """文字動畫器: 新增 or 刪除 (arg: its number)."""
        if action == "add":
            self.apply_each("新增動畫器", edit.add_animator, ids)
        else:
            self.apply_each("刪除動畫器", edit.remove_animator, ids, arg)

    def on_text_var(self, ids, action, arg):
        """文字變數: 新增 (arg: its kind), 刪除 (its name) or a change (name, {new_name, kind, decimals, fmt})."""
        if action == "add":
            self.apply_each("新增變數", edit.add_text_var, ids, arg)
        elif action == "remove":
            self.apply_each("刪除變數", edit.remove_text_var, ids, arg)
        else:
            name, fields = arg
            self.apply_each("變數", lambda lvl, cid: edit.set_text_var(lvl, cid, name, **fields), ids)

    def make_thumbnail(self):
        """自己做縮圖: the _thumbnail static compound (made now, the canvas's size, when there is
        none) opened to be drawn; every save draws it into the thumbnail."""
        if not self.proj:
            return
        comp = project.thumbnail_compound(self.proj)
        if comp is None:
            if any(c.get("name") == project.THUMBNAIL for c in self.proj.get("compounds", {}).values()):
                QMessageBox.information(self, tr("自己做縮圖"), tr("已經有一個叫「{THUMBNAIL}」的複合片段，但它不是靜態的。\n把它改名，或轉為靜態複合片段。").format(THUMBNAIL=project.THUMBNAIL))
                return

            def make(root):
                kid = edit.add_compound(root, static=True)
                root["compounds"][kid]["name"] = project.THUMBNAIL
                return kid
            kid = self.apply_root("自己做縮圖", make)
        else:
            kid = next(k for k, c in self.proj["compounds"].items() if c is comp)
        if self.path:
            thumbnail.turn_on(self.path)
        if kid:
            self.open_compound_entry(kid)
            self.statusBar().showMessage(tr("在「{THUMBNAIL}」裡做縮圖：每次儲存都會用它的畫面更新縮圖").format(THUMBNAIL=project.THUMBNAIL), 6000)

    def apply_thumbnail_compound(self):
        """套用縮圖: the _thumbnail compound is the thumbnail again (after the project manager's 拿掉縮圖)."""
        if not self.path:
            QMessageBox.information(self, tr("專案縮圖"), tr("先儲存專案，才能替它做縮圖。"))
            return
        thumbnail.turn_on(self.path)
        self.update_thumbnail(said=tr("已用「{THUMBNAIL}」的畫面當專案縮圖").format(THUMBNAIL=project.THUMBNAIL))

    def update_thumbnail(self, said=None):
        """After a save: draw the _thumbnail static compound (if any) into the thumbnail."""
        try:
            what = thumbnail.wanted(self.proj, self.path)
            if what == "compound":
                self.draw_thumbnail(thumbnail.compound_view(self.proj, project.thumbnail_compound(self.proj)), 0,
                                    self.path, said, compound=True)
        except Exception as exc:                          # a thumbnail must never spoil a save
            self.statusBar().showMessage(tr("縮圖沒有更新：{exc}").format(exc=exc), 6000)
            return
        if what == "not static":
            self.statusBar().showMessage(tr("「{THUMBNAIL}」不是靜態複合片段，沒有拿來做縮圖").format(THUMBNAIL=project.THUMBNAIL), 6000)

    def draw_thumbnail(self, view, frame, path, said=None, compound=False):
        """Have frame `frame` of view drawn into the thumbnail of the project file path, on the
        preview's render thread; said: the status bar's words once it is saved. What follows a
        sound is waited for while it is being measured."""
        cache, worker = self.cache_dir(), self.player.worker

        def job(renderer):
            video = renderexport._Video(view["fps"], *thumbnail.draw_size(view))
            why = None
            try:
                img = thumbnail.draw(renderer, view, frame, video, cache)
                if compound and thumbnail.is_off(path):
                    return                             # (taken away while it was waiting)
                thumbnail.save_image(img, path)
            except Exception as exc:
                why = str(exc)
            finally:
                video.close()
            try:
                self.taskCall.emit(self._thumbnail_drawn, (why, said))
            except RuntimeError:                       # (the window is gone)
                pass

        self.thumb_waiting[path] = lambda: worker.queue_side(("thumbnail", path), job)
        meter = self.sound_meter
        if soundmeter.wanted(self.proj) and not meter.running and (meter.timer.isActive() or soundmeter.plan(self.proj).stale()):
            meter.timer.stop()
            meter.look()                               # (now, rather than once the edits have rested)
        self._thumbnails_ready()

    def _thumbnails_ready(self):
        """Hand over the thumbnails that were waiting for a sound to be measured, once none is."""
        if self.sound_meter.running and soundmeter.wanted(self.proj or {}):
            return
        waiting, self.thumb_waiting = self.thumb_waiting, {}
        for path, submit in waiting.items():
            if path == self.path:                      # (another project's sound is no longer measured)
                submit()

    def _thumbnail_drawn(self, result):
        why, said = result
        if why is not None:
            self.statusBar().showMessage(tr("縮圖沒有更新：{why}").format(why=why), 8000)
        elif said:
            self.statusBar().showMessage(said, 4000)

    def _thumb_video(self, path, us, w, h):
        """Video pictures for drawing a layer thumbnail (from the media engine)."""
        try:
            if getattr(self, "_thumb_engine", None) is None:
                self._thumb_engine = EngineClient(1920, 1080)
            k = min(1.0, (1920 * 1080 / max(1, w * h)) ** 0.5)
            px, rw, rh = self._thumb_engine.media_frame(path, us, self.proj["fps"], max(1, int(w * k)), max(1, int(h * k)))
            return QImage(px, rw, rh, rw * 4, QImage.Format_RGBA8888).copy()
        except Exception:
            return None

    def ensure_project(self):
        """Media goes into a project folder, so there has to be a project first."""
        return bool(self.proj) or self.new_project()

    def new_project(self, location=None):
        if not self.maybe_save():
            return False
        dlg = NewProjectDialog(self, location or self.default_location(), place=False)
        if dlg.exec() != QDialog.Accepted:
            return False
        _, _, w, h, fps = dlg.values()
        was, self.path = self.path, None                # nothing is written until 儲存 (Ctrl+S) asks where
        if not self.set_project(project.new(w, h, fps)):
            self.path = was
            return False
        self.new_location = location                    # (the first save offers it)
        return True

    def open_loaded(self, proj, path):
        """Whether it was opened (the user may back out when its media are missing)."""
        was, self.path = self.path, path
        if not self.set_project(proj):
            self.path = was
            return False
        self.remember(path)
        return True

    def import_draft(self):
        if not self.maybe_save():
            return
        fn, _ = QFileDialog.getOpenFileName(self, tr("匯入剪映草稿（已解密的 draft_content）"), "",
                                            "Jianying draft (*.json)")
        if fn:
            self.import_draft_file(fn)

    def import_draft_file(self, fn):
        try:
            proj, warnings = jianying.import_draft(fn)
        except Exception as exc:
            QMessageBox.critical(self, tr("匯入失敗"), str(exc))
            return
        guess = os.path.basename(os.path.dirname(os.path.abspath(fn))) or tr("剪映草稿")
        dlg = NewProjectDialog(self, self.default_location(), guess, (proj["width"], proj["height"], proj["fps"]),
                               tr("匯入剪映草稿"))
        if dlg.exec() != QDialog.Accepted:
            return
        location, name = dlg.values()[:2]
        location = missing_folder.settle(self, tr("無法建立專案"), location, lambda d: os.makedirs(d, exist_ok=True)) or location
        try:
            os.makedirs(location, exist_ok=True)
            path = workspace.adopt(proj, location, name)
        except Exception as exc:
            QMessageBox.critical(self, tr("無法建立專案"), str(exc))
            return
        # pictures exported from a Lunacy design beside the draft become its frames' 靜態元件
        n, more = lunacy.swap_pictures(proj, workspace.media_dir(workspace.root_of(path)),
                                       jianying.lunacy_roots(os.path.dirname(os.path.abspath(fn))))
        warnings = list(warnings) + more
        if n:
            workspace.save(proj, path, backup=False)
        if not self.open_loaded(proj, path):
            return
        if warnings:
            QMessageBox.information(self, tr("匯入完成"), tr("部分內容無法匯入：\n") + "\n".join(sorted(set(warnings))))
        # the draft's media stay where they are: the library's copy button brings them in

    EDL_RATES = ("23.976", "24", "25", "29.97", "30", "50", "59.94", "60")

    def import_interchange(self, key):
        """交換專案 ▸ 匯入 …: another editor's timeline file (interchange.FORMATS) as a new project, made as 匯入剪映草稿 makes
        one (name and place asked, the media left where they are)."""
        if not self.maybe_save():
            return
        _, name, filt, _ext, _mod = interchange.BY_KEY[key]
        fn, _ = QFileDialog.getOpenFileName(self, tr("匯入 {name}…").format(name=name), "", filt)
        if not fn:
            return
        fps = None
        if key == "edl" and interchange.edl.stated_fps(fn) is None:      # (an EDL does not say its frame rate)
            rate, ok = QInputDialog.getItem(self, tr("EDL 的幀率"), tr("這個 EDL 是用幾 fps 剪的？"), self.EDL_RATES,
                                            self.EDL_RATES.index("30"), False)
            if not ok:
                return
            fps = float(rate)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            proj, warnings = interchange.import_file(fn, key, fps=fps)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, tr("匯入失敗"), str(exc))
            return
        QApplication.restoreOverrideCursor()
        guess = os.path.splitext(os.path.basename(fn))[0] or name
        dlg = NewProjectDialog(self, self.default_location(), guess, (proj["width"], proj["height"], proj["fps"]),
                               tr("匯入 {name}…").format(name=name))
        if dlg.exec() != QDialog.Accepted:
            return
        location, pname = dlg.values()[:2]
        location = missing_folder.settle(self, tr("無法建立專案"), location, lambda d: os.makedirs(d, exist_ok=True)) or location
        try:
            os.makedirs(location, exist_ok=True)
            path = workspace.adopt(proj, location, pname)
        except Exception as exc:
            QMessageBox.critical(self, tr("無法建立專案"), str(exc))
            return
        if not self.open_loaded(proj, path):
            return
        if warnings:
            QMessageBox.information(self, tr("匯入完成"), tr("部分內容無法匯入：\n") + "\n".join(warnings))

    def export_interchange(self, key):
        """交換專案 ▸ 匯出 …: the tab shown (the timeline, or a compound open in a tab of its own) as another editor's
        timeline file; what that file cannot hold is listed afterwards."""
        if not self.proj:
            return
        _, name, filt, ext, _mod = interchange.BY_KEY[key]
        tab = self.current_tab()
        kid = tab[len(OPEN_PREFIX):] if tab.startswith(OPEN_PREFIX) else None
        comp = self.proj["compounds"].get(kid) if kid else None
        level_id = kid if comp is not None and not comp.get("static") else None
        base = workspace.project_name(self.path) if self.path else "KiaseCut"
        if level_id or len(project.timelines(self.proj)) > 1:
            base += f" - {project.timeline(self.proj, level_id).get('name') or tr('複合片段')}"
        folder = (self.default_export_dir() or workspace.exports_dir(self.root)) if self.root else os.path.expanduser("~")
        fn, _ = QFileDialog.getSaveFileName(self, tr("匯出 {name}…").format(name=name),
                                            os.path.join(folder, re.sub(r'[\\/:*?"<>|\n]+', "_", base) + ext), filt)
        if not fn:
            return
        if not os.path.splitext(fn)[1]:
            fn += ext
        try:
            left = interchange.export(self.proj, fn, key, level_id)
        except Exception as exc:
            QMessageBox.critical(self, tr("匯出失敗"), str(exc))
            return
        self.statusBar().showMessage(tr("已匯出 {path}").format(path=fn), 4000)
        if left:
            QMessageBox.information(self, tr("匯出完成"), tr("這些沒有帶過去：\n") + "\n".join(left))

    def import_lunacy(self):
        """匯入 Lunacy 設計檔: every frame of a .free file as a 靜態元件 of the project (the 複合片段 tab lists them)."""
        fn, _ = QFileDialog.getOpenFileName(self, tr("匯入 Lunacy 設計檔"), "", "Lunacy (*.free)")
        if not fn:
            return
        try:
            doc = lunacy.read(fn)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            QMessageBox.critical(self, tr("匯入失敗"), str(exc))
            return
        media = self.asset_media_dir()
        got = self.apply_root("匯入 Lunacy 設計檔", lambda root: lunacy.import_file(root, doc, media))
        ids, warnings = got or ([], [])
        self.statusBar().showMessage(tr("已匯入 {n} 個靜態元件").format(n=len(ids)), 4000)
        if warnings:
            QMessageBox.information(self, tr("匯入完成"), tr("部分內容無法匯入：\n") + "\n".join(sorted(set(warnings))))

    def design_links(self):
        """The window's link to KiaseDesign files (designlink.DesignLinks), made when first needed."""
        if self._design_links is None:
            from .designlink import DesignLinks
            self._design_links = DesignLinks(self)
        return self._design_links

    def design_link_action(self, kid, action):
        """A linked compound's 在 KiaseDesign 中編輯 ("edit"), 重新連結 ("relink"), 中斷連結 ("unlink") or 還原已刪除的圖層
        ("restore"); a static compound's 匯出成 KiaseDesign 設計檔 ("export")."""
        links = self.design_links()
        {"edit": links.edit_in_design, "relink": links.relink, "unlink": links.unlink, "restore": links.restore,
         "export": links.export}[action](kid)

    def open_project(self):
        if not self.maybe_save():
            return False
        fn, _ = QFileDialog.getOpenFileName(self, tr("開啟專案"), self.default_location(),
                                            tr("KiaseCut 專案 (*.kiasecut.json *.tesetoa.json)"))
        if fn:
            return self.open_path(fn)
        return False

    def open_path(self, fn):
        try:
            proj = project.load(fn)
        except project.TooNew as exc:
            too_new_box(self, fn, exc)
            return False
        except Exception as exc:
            QMessageBox.critical(self, tr("無法開啟專案"), f"{fn}\n{exc}")
            return False
        old_format = "info" not in proj
        workspace.opened(proj, fn)
        self.show_compile_progress(proj)
        if not self.open_loaded(proj, fn):
            self.close_compile_progress()
            return False
        newer_note(self, proj)
        repaired_note(self, fn)
        if old_format and library.external_media(proj, self.root):
            self.collect_external(ask=True)
        return True

    # the filters' shaders are compiled ahead by a process of their own (prewarm.py) ------------------------------------
    def start_prewarm(self):
        if not prewarm.allowed():
            return
        self.prewarm = prewarm.Prewarm(busy=self.prewarm_busy, card=lambda: self.player.worker.card)
        if self.proj is not None:
            self.prewarm.project(self.proj)
        if self.ulib:
            self.prewarm.user_filters([it["path"] for it in self.ulib.lib("filters")["items"]])
        self.prewarm.builtins()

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

    def save_project(self, save_as=False):
        if not self.proj:
            return False
        self.settle()
        if not self.path:
            if not self.new_location_for_unsaved():
                return False
        elif save_as:
            old = workspace.project_name(self.path)
            name, ok = QInputDialog.getText(self, tr("另存新檔"), tr("專案檔名稱"),
                                            text=old + " 2")
            name = workspace.safe_name(name, "")
            if not ok or not name:
                return False
            fn = workspace.project_file(self.root, name)
            if os.path.exists(fn) and not questions.question(self, "overwrite_project", tr("覆蓋"), tr("「{name}」已經存在，要覆蓋嗎？").format(name=name)):
                return False
            self.path = fn
        self.proj["view"] = self.view_state()
        try:
            workspace.save(self.proj, self.path)
        except OSError as exc:
            QMessageBox.critical(self, tr("儲存失敗"), str(exc))
            return False
        self.dirty = False
        self._session(autosave=None)
        self.remember(self.path)
        self._update_title()
        self.statusBar().showMessage(tr("已儲存"), 3000)
        self.update_thumbnail()
        return True

    def new_location_for_unsaved(self):
        """A project without a folder (made by a tool): ask where its folder goes."""
        dlg = NewProjectDialog(self, getattr(self, "new_location", None) or self.default_location(), tr("新專案", "name"),
                               (self.proj["width"], self.proj["height"], self.proj["fps"]), tr("儲存專案"), imported=False)
        if dlg.exec() != QDialog.Accepted:
            return False
        location, name = dlg.values()[:2]
        location = missing_folder.settle(self, tr("無法建立專案"), location, lambda d: os.makedirs(d, exist_ok=True)) or location
        try:
            os.makedirs(location, exist_ok=True)
            self.path = workspace.adopt(self.proj, location, name)
        except Exception as exc:
            QMessageBox.critical(self, tr("無法建立專案"), str(exc))
            return False
        self.root = workspace.root_of(self.path)
        self.collect_external(ask=False, resave=True)
        self.watch_media()
        return True

    def set_project(self, proj):
        """Whether it was opened (False: the user chose not to, over its missing media)."""
        root = workspace.root_of(self.path) if self.path else None
        if root:                            # built-in assets are drawn again rather than looked for
            assets.move_models(proj, workspace.media_dir(root))
            assets.restore_project(proj, workspace.media_dir(root))
        if not self.relink(proj):
            return False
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
        for panel in (self.inspector, self.mask_panel, self.effects):
            panel.timer.stop()
            panel.pending.clear()
        self.proj = proj
        fonts.use_map(self.font_map_here())          # before anything draws its texts
        self.history = edit.History(proj, habits.state["undo_limit"])
        self.sound_meter.forget()
        self.dirty = False
        self._session(autosave=None)
        self.path_ids = []
        self.open_tls = None
        self.nodes.reset_tabs()
        self.blank_tab = None
        self.tl_views = {}
        self.level_zoom, self._level_key = {}, (self.proj["active_timeline"], ())
        self._thumb_renderer = None                    # (layer thumbnails: the last project's pictures go)
        self.fps = edit_rate(proj)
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
        self._last_tick = time.monotonic()
        self.watch_media()
        self.request_sync(0)
        self.check_fonts(auto=True)
        if self._design_links is not None:
            self._design_links.reset()
        if kdesign.has_links(proj):                      # (linked .kdesign files that changed while it was closed)
            self.design_links().schedule(0)
        relinked, self._relinked = self._relinked, None
        if relinked:
            self.finish_relink(*relinked)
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
        self.run_task(lambda progress: raw.redevelop(jobs, folder, progress), done, failed, progressed)

    # -- project folder: info, time spent, backups -----------------------------------------------
    def show_project_info(self):
        if not self.proj:
            return
        self._tick()
        mroot = workspace.media_dir(self.root) if self.root else None
        items = library.lib(self.proj)["items"]
        n_clips = sum(1 for _ in project.all_clips(self.proj))
        size = workspace.show_size(workspace.folder_size(mroot)) if mroot and os.path.isdir(mroot) else "—"
        stats = (tr("{n} 個複合片段，{n_clips} 個片段\n素材庫 {n2} 個檔案（Media 資料夾 {size}）\n長度 {v}").format(n=len(self.proj.get('compounds') or {}), n_clips=n_clips, n2=len(items), size=size, v=timecode(self.proj['duration_us'], self.proj['fps'])))
        dlg = ProjectInfoDialog(self, self.proj, self.path, stats)
        dlg.openFolder.connect(lambda: self.reveal(None))
        dlg.exec()                                       # (closed with Esc too: the text is kept)
        info = workspace.info(self.proj)
        new = dlg.values()
        if any(info.get(k) != v for k, v in new.items()):
            info.update(new)
            self.dirty = True
            self._update_title()

    def _tick(self):
        """Every few seconds: add the time the window was in use to the project's time spent."""
        now = time.monotonic()
        dt, self._last_tick = min(now - self._last_tick, 30.0), now
        if self.proj and self.isActiveWindow():
            info = workspace.info(self.proj)
            info["time_spent_s"] = round(float(info.get("time_spent_s", 0)) + dt, 1)

    def _session(self, **fields):
        """Tell this program's session file (recovery.py) which project is open and its newest
        autosave (None: nothing unsaved to bring back)."""
        if self.autosave_dir:
            recovery.note(self.autosave_dir, project=self.path, **fields)

    def _autosave(self):
        """Every few minutes: unsaved changes go to the autosave folder (recovery.py), from
        where the next start offers them back if this program ends unexpectedly."""
        if not (self.autosave_dir and self.proj and self.dirty):
            return
        self.proj["view"] = self.view_state()
        state = project.dumps(self.proj)
        if state == self._autosaved:
            return
        try:
            recovery.autosave(self.autosave_dir, self.proj, self.path, self.autosave_limit())
            self._autosaved = state
        except OSError as exc:
            self.statusBar().showMessage(tr("自動存檔失敗：{exc}").format(exc=exc), 6000)

    def begin_session(self):
        """At start: this program's session in the autosave folder (~/Documents/KiaseCut/auto-save)."""
        self.autosave_dir = self.autosave_folder()
        try:
            recovery.begin(self.autosave_dir)
        except OSError:
            self.autosave_dir = None

    def offer_recovery(self):
        """At start: a program that ended unexpectedly left unsaved changes in an autosave;
        offer to open them (as unsaved changes of their project). Whether it was opened."""
        if not self.autosave_dir:
            return False
        found = recovery.crashed(self.autosave_dir)
        if not found:
            return False
        session, data = found[0]                         # (others are offered at the next start)
        save, path = data["autosave"], data.get("project")
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(save)))
        box = QMessageBox(QMessageBox.Warning, tr("回復自動存檔"),
                          tr("KiaseCut 上次沒有正常結束，留下了尚未儲存的修改。\n\n專案：{v}\n自動存檔時間：{when}\n\n要打開自動存檔的內容嗎？打開後記得儲存（Ctrl+S）。").format(v=recovery.stem(path), when=when), parent=self)
        yes = box.addButton(tr("回復"), QMessageBox.AcceptRole)
        box.addButton(tr("不要"), QMessageBox.RejectRole)
        box.setDefaultButton(yes)
        box.exec()
        recovery.forget(session)
        if box.clickedButton() is not yes:
            return False                                 # (the file stays in the folder, within the limit)
        try:
            proj = project.load(save, keep_original=False)   # (an autosave: its project file is what Backup/ keeps)
        except project.TooNew as exc:
            too_new_box(self, save, exc)
            return False
        except Exception as exc:
            QMessageBox.critical(self, tr("無法回復"), f"{save}\n{exc}")
            return False
        if path and os.path.exists(path):
            if not self.open_loaded(proj, path):
                return False
        else:                                            # its folder is gone: an unsaved project
            was, self.path = self.path, None
            if not self.set_project(proj):
                self.path = was
                return False
        self.dirty = True
        self._session(autosave=save)                     # (still unsaved: kept for another time)
        self._update_title()
        self.statusBar().showMessage(tr("已從自動存檔回復（{when}）：記得儲存").format(when=when), 10000)
        newer_note(self, proj)
        return True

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
    def watch_media(self):
        old = self.watcher.directories()
        if old:
            self.watcher.removePaths(old)
        mroot = workspace.media_dir(self.root) if self.root else None
        if mroot and os.path.isdir(mroot):
            dirs = []
            for d, subs, _ in os.walk(mroot):
                subs[:] = [s for s in subs if not s.startswith(".")]     # (hidden ones are not gone into: .內建素材 may hold thousands of files)
                dirs.append(d)
            self.watcher.addPaths(dirs)

    def request_sync(self, delay=500):
        if self.root:
            self.sync_timer.start(delay)

    def sync_library(self):
        """Read the Media folder (off the UI thread: new files are probed) and make the
        library match it."""
        if not self.proj or not self.root:
            return
        if self.sync_busy:
            self.request_sync(300)
            return
        self.sync_busy, root, epoch = True, self.root, self.fs_epoch
        known = library.known_paths(self.proj)

        def done(res):
            self.sync_busy = False
            if not self.proj or self.root != root:
                return
            if epoch != self.fs_epoch:                    # our own file operation came in between
                self.request_sync(100)
                return
            if library.apply_scan(self.proj, root, res):
                self.refresh_library()
                self.rebuild()
            else:
                self.recheck_missing()
            self.watch_media()
            if res["failed"] and self.sync_retries < 4:   # a file still being written: look again
                self.sync_retries += 1
                self.request_sync(3000)
            else:
                if res["failed"]:
                    self.statusBar().showMessage(tr("無法讀取：{v}").format(v=os.path.basename(res['failed'][0])), 6000)
                self.sync_retries = 0

        def failed(msg):
            self.sync_busy = False
            self.statusBar().showMessage(tr("整理素材庫失敗：{msg}").format(msg=msg), 6000)

        self.run_task(lambda _p: library.scan(root, known), done, failed)

    def changeEvent(self, e):
        if e.type() == QEvent.ActivationChange and self.isActiveWindow():
            self.request_sync(300)
            self.request_ul_sync(300)
            if getattr(self, "proj", None) and kdesign.has_links(self.proj):     # (linked .kdesign files changed meanwhile)
                self.design_links().schedule(300)
            if getattr(self, "history", None) and not self.root:     # (with a folder, the sync looks)
                self.recheck_missing()
        super().changeEvent(e)

    def refresh_library(self):
        """Show the project's library, and the copy button while some media sit outside Media."""
        known, self._gone_now = self._gone_now, None
        if known is not None and known[0] is self.proj:
            self.gone = known[1]
        else:
            self.gone = relink.missing(self.proj) if self.proj else set()
        if any(assets.FOLDER in p for p in self.gone):    # (.內建素材 deleted while the project is open)
            self.redraw_builtin()
            self.gone = relink.missing(self.proj)
        self.library.set_library(library.lib(self.proj) if self.proj else {}, self.gone,
                                 library.outside_items(self.proj, self.root) if self.proj and self.root else ())
        self.timeline.set_missing(*relink.broken(self.proj, self.gone) if self.gone else (set(), set()))
        self.library.set_external(library.external_count(self.proj, self.root) if self.proj and self.root else 0)

    def redraw_builtin(self):
        """Make the lost files of .內建素材 again; the undo history follows a path that changed."""
        try:
            moved = assets.restore_project(self.proj, self.asset_media_dir())
        except OSError:
            return                                       # (they stay 找不到)
        moved = {old: new for old, new in moved.items() if old and old != new}
        if moved and self.history:
            self.history.rewrite(lambda text: relink.apply_text(text, moved))
        self.fs_epoch += 1

    def paths_changed(self, pairs, label):
        """Files were renamed / moved: the undo history follows them, and the views refresh."""
        if pairs and self.history:
            def fix(text):
                for old, new, is_dir in pairs:
                    text = library.retarget_text(text, old, new, is_dir)
                return text
            self.history.rewrite(fix)
        self.fs_epoch += 1
        self.after_edit(label)
        self.request_sync(300)

    def collect_external(self, ask=True, resave=False):
        """Copy the media that sit outside the project folder into Media. resave (the first save of a project, which is what
        asked for this): the project is saved once more when the copies are made - the file just written still named the
        files where they were, and the project stayed "changed" after being saved."""
        if not self.proj or not self.root:
            return
        plan = library.external_media(self.proj, self.root)
        if not plan:
            if not resave:
                self.statusBar().showMessage(tr("所有素材都已經在專案資料夾裡了"), 4000)
            return
        if ask and not questions.question(
                self, "collect_media", tr("整理素材"),
                tr("有 {n} 個素材在專案資料夾外面。\n要把它們複製到專案的 Media 資料夾嗎？\n（原檔不會被動到）").format(n=len(plan))):
            return
        self.copy_into_media(plan, "已整理素材", resave)

    def copy_into_media(self, plan, label, resave=False):
        """Copy the files of plan {file: where its copy goes} off the UI thread, then point the
        project at the copies; label names that in the status bar. resave: and save the project then."""
        if not plan:
            return
        prog = QProgressDialog(tr("複製素材到專案資料夾…"), None, 0, 1000, self)
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(0)
        root = self.root

        def done(copied):
            prog.close()
            if self.root != root:
                return
            pairs = []
            for src, dst in copied.items():
                library.retarget(self.proj, src, dst)
                pairs.append((src, dst, False))
            self.paths_changed(pairs, label)
            if len(copied) < len(plan):
                QMessageBox.warning(self, tr("部分素材找不到"),
                                    tr("{v} 個素材的檔案不存在，沒有複製（片段保留原路徑）。").format(v=len(plan) - len(copied)))
            self.dirty = True
            if resave and self.path:
                self.save_project()

        self.run_task(lambda progress: library.collect(plan, progress), done,
                      lambda m: (prog.close(), QMessageBox.critical(self, tr("複製失敗"), m)),
                      lambda p: prog.setValue(int(p * 1000)))

    def relink(self, proj):
        """素材找不到: when files the project being opened needs are not there, ask where they
        are (set_project goes on from there). False when the user would rather not open it."""
        self._relinked = None
        from .. import raw
        self._raw_redo = raw.to_redevelop(proj) if raw.available() else []
        every = relink.missing(proj)
        gone = every - {old for old, _src, _s in self._raw_redo}    # (RAW photos whose picture is gone: developed again, not asked for)
        if not gone:
            self._gone_now = (proj, every)               # (refresh_library, in a moment, does not look at every file again)
            return True
        waiting = self.compile_dialog                    # (the shaders' progress waits behind the question)
        if waiting is not None:
            waiting.hide()
        root = workspace.root_of(self.path) if self.path else None
        result, (found, infos, copy) = self.ask_relink(proj, gone, opening=True, can_copy=bool(root))
        if result == DONT_OPEN:
            return False
        if waiting is not None and waiting is self.compile_dialog:
            waiting.show()
        if result == QDialog.Accepted and found:
            relink.apply(proj, found, infos)
            self._relinked = (found, copy)
        return True

    def ask_relink(self, proj, gone, opening, can_copy, focus=None):
        """Show the 素材找不到 window: (its result, ({old: new}, probes, whether to copy them
        into Media))."""
        st = self.settings()
        dlg = RelinkDialog(self, proj, gone, opening=opening, can_copy=can_copy,
                           copy=st.value("relink_copy", False, type=bool), focus=focus)
        result = dlg.exec()
        out = (dict(dlg.found), dict(dlg.infos), dlg.copy())
        if result == QDialog.Accepted and can_copy:
            st.setValue("relink_copy", out[2])
        dlg.deleteLater()
        return result, out

    def relink_media(self, clip=None, item=None):
        """重新連結素材… in a project that is open: the same window, at the file of a clip or
        library item when one is given. Relinking is not a step of the edit: the undo history
        takes the new paths too."""
        if not self.proj:
            return
        self.settle()
        self.sync.finish()
        self.recheck_missing()
        if not self.gone:
            self.statusBar().showMessage(tr("沒有找不到的素材"), 4000)
            return
        focus = None
        if item is not None:
            focus = next((i["path"] for i in library.lib(self.proj)["items"] if i["id"] == item), None)
        elif clip is not None:
            focus = next((e["path"] for e in relink.entries(self.proj, self.gone)
                          if any(c["id"] == clip for _, c in e["clips"])), None)
        result, (found, infos, copy) = self.ask_relink(self.proj, set(self.gone), opening=False,
                                                       can_copy=bool(self.root), focus=focus)
        if result != QDialog.Accepted or not found:
            return
        relink.apply(self.proj, found, infos)
        if self.history:
            self.history.rewrite(lambda text: relink.apply_text(text, found, infos))
        self.fs_epoch += 1
        self.after_edit(tr("已重新連結 {fixed} 個素材").format(fixed=len(found)))
        self.request_sync(300)
        if copy:
            self.copy_into_media(library.plan_for(self.proj, self.root, found.values()), "已重新連結素材")

    def finish_relink(self, found, copy):
        """What follows opening a project whose files were found again: it has unsaved changes."""
        self.dirty = True
        self._update_title()
        self.statusBar().showMessage(tr("已重新連結 {fixed} 個素材").format(fixed=len(found)), 8000)
        if copy and self.root:
            self.copy_into_media(library.plan_for(self.proj, self.root, found.values()), "已重新連結素材")

    def recheck_missing(self):
        """Look again which of the project's files are there (one may have come back, or gone)."""
        if self.proj is None or relink.missing(self.proj) == self.gone:
            return
        self.refresh_library()
        self.rebuild()

    # -- editing ----------------------------------------------------------------------------------
    def apply(self, label, fn, *args, merge=None, select=None):
        """Run fn(open level, *args) through the undo history; refresh views and preview."""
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
        self.sync.finish()                               # (a recording is a step of its own, before this one)
        self.sound_auto.finish()
        if not self.history:
            return None
        # (nothing has touched the project since rebuild() last looked through it: the history need not read every clip again)
        self.history.vouched = self._looked is not None and self._looked == self.content_stamp()
        try:                                             # (a static level is flattened; a compound may grow: session.run)
            result = self.session.run(label, fn, args, merge)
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
        if select is not None:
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
        self._place_dropped_layers()
        self._centre_dropped()
        self.after_added()
        self._place_into_group()
        self.session.keep_level()                        # (an undo, or a delete, may have removed an open compound)
        self.show_master()
        sel, ids = self.timeline.selected_id, set(self.timeline.selected_ids)
        self.timeline.set_project(self.view(), keep_view=True)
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
        if self.audio_page_open():
            self.audio_page.refresh()
        if getattr(self, "beat_editor", None) is not None and not self.beat_editor.show_clip(self.container()):
            self.beat_editor.close()                               # (its clip is gone)
        self.statusBar().showMessage(tr(label, "undo"), 2000)      # (a name as written, or already put together)
        shown = getattr(self, "_props_shown", None)
        self.rebuild(changed=False)
        self._props_shown = shown                       # (refresh_inspector above filled the panels for just this)
        self.sound_meter.request()

    def on_sound_measured(self):
        """The global parameters that follow a sound read new numbers (or cannot be measured): draw with them."""
        if not self.proj:
            return
        self.rack_panel.problems = dict(self.sound_meter.problems)
        self.nodes.sound_problems = dict(self.sound_meter.problems)
        self.rebuild(changed=False)
        self.refresh_inspector()
        self.show_rack()
        if self.audio_page_open():
            self.audio_page.refresh()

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
        starts = edit.abs_starts(self.container())
        targets = [k for k in (sel and [self.placed(k, starts) for k in sel] or [k for track in self.container()["tracks"]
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

    def do_make_compound(self):
        """Alt+G: the selected clips into a new compound clip."""
        ids = sorted(self.timeline.selected_ids)
        if not self.proj or not ids:
            self.statusBar().showMessage(tr("先在時間軸上選取片段"), 3000)
            return
        self.on_clip_action("make_compound", ids[0])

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

    def _delete(self, ripple):
        if self.timeline.auto.delete_selected():             # 自動化線: the points picked
            return
        if self.timeline.picked_transition:                  # 轉場: its block is picked - it goes, the clips stay
            self.apply("移除轉場", edit.remove_transition, self.timeline.picked_transition)
            return
        if ripple and self.timeline.selected_clips():
            ids = [c["id"] for c in self.timeline.selected_clips()]
            self.timeline.selected_id = None
            self.apply("波紋刪除", edit.ripple_delete, ids)
            return
        if self.timeline.selected_tracks and not self.editing_static():     # tracks picked by their headers
            self.delete_tracks([t["id"] for t in self.timeline.rows if t["id"] in self.timeline.selected_tracks])
            return
        ids = [c["id"] for c in self.timeline.selected_clips()]
        if ids:
            self.timeline.selected_id = None
            self.apply("刪除" if len(ids) == 1 else tr("刪除 {n} 個片段").format(n=len(ids)), edit.delete_many, ids)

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
        self.clipboard = edit.copy_clips(self.container(), ids)
        systempaste.mark_clips(self._layers_for_design(self.clipboard) if features.has_design() else None)
        self.statusBar().showMessage((tr("已剪下 {n} 個片段") if cut else tr("已複製 {n} 個片段")).format(n=len(ids)), 3000)
        if cut:
            self.do_delete()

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

    def do_snap_beats(self):
        """Alt+Q: the selected clips' starts and ends trimmed to the nearest beats."""
        ids = [c["id"] for c in self.timeline.selected_clips()]
        if not self.proj or not ids:
            self.statusBar().showMessage(tr("先在時間軸上選取片段"), 3000)
            return
        self.apply("頭尾對齊拍子", edit.snap_to_beats, ids)

    def do_toggle_beat(self):
        """Alt+B: BPM alignment of the selected sound clips switched together - all to the opposite of the first one's."""
        clips = [c for c in self.timeline.selected_clips_primary_first() if edit.has_sound(c)]
        if not self.proj or not clips:
            self.statusBar().showMessage(tr("先在時間軸上選取有聲音的片段"), 3000)
            return
        on = not (clips[0].get("beat") or {}).get("on")
        ids = [c["id"] for c in clips]
        self.apply("啟用 BPM 對齊" if on else "關閉 BPM 對齊",
                   lambda level: [edit.set_beat(level, cid, on=on) for cid in ids])

    def do_open_beat_editor(self):
        """Alt+Shift+B: the 進階對齊編輯器 for the selected sound clip (the primary one when several)."""
        clips = [c for c in self.timeline.selected_clips_primary_first() if edit.has_sound(c)]
        if not self.proj or not clips:
            self.statusBar().showMessage(tr("先在時間軸上選取有聲音的片段"), 3000)
            return
        self.open_beat_editor(clips[0]["id"])

    def open_beat_editor(self, cid):
        win = getattr(self, "beat_editor", None)
        if win is not None and win.clip_id != cid:
            win.close()
            win = None
        if win is None:
            win = self.beat_editor = beat_dialog.BeatDialog(cid, self)
            win.destroyed.connect(lambda *_: setattr(self, "beat_editor", None))
            win.beatEdited.connect(self.on_beat_edited)
            win.pointEdited.connect(self.on_beat_point)
            self.timeline.peaksReady.connect(win.peaks_ready)
        if not win.show_clip(self.container(self.proj), self.timeline.peaks):
            win.close()
            return
        win.show()
        win.raise_()
        win.activateWindow()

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
        if clips:
            self.timeline.set_selection({c["id"] for c in clips}, clips[-1]["id"])

    def delete_compound_item(self, kid):
        """From the compound list: a fit compound (what a timeline was), or a compound with the clips that show it."""
        if self.is_fit(kid):
            self.timeline_do("delete", kid)
            return
        if kid.startswith("cf"):
            self.apply_root("刪除資料夾", edit.delete_compound_folder, kid)
            return
        n = len(project.compound_uses(self.proj).get(kid, []))
        name = self.proj["compounds"][kid].get("name") or tr("複合片段")
        msg = tr("刪除「{name}」？").format(name=name) + (tr("\n時間軸上有 {n} 個片段在使用它，會一起刪除。").format(n=n) if n else "")
        if questions.question(self, "delete_compound", tr("刪除複合片段"), msg):
            self.timeline.selected_id = None
            self.apply_root("刪除複合片段", lambda root: edit.delete_compound(root, kid, force=True))

    def clone_compound_item(self, kid):
        """From the compound list: a copy of a fit compound, or of a compound as one of its own."""
        if self.is_fit(kid):
            self.timeline_do("duplicate", kid)
        else:
            self.apply_root("建立副本", edit.clone_compound, kid)

    def create_from_panel(self, kind):
        """From the compound list's menu: a new timeline, or a new empty compound / static
        compound, opened by itself to be filled (drag it onto a timeline to use it)."""
        if not self.proj:
            return
        if kind == "timeline":
            self.blank_tab = None
            self.apply_root("新增時間線", edit.add_timeline)
            return
        component = kind in ("component", "static_component")
        static = kind in ("static", "static_component")
        label = tr("新增{kind}").format(kind=tr(edit.kind_name(static, component)))
        dlg = CompoundSizeDialog(self, edit.new_name(self.proj.get("compounds", {}), static, component),
                                 self.proj["width"], self.proj["height"], static, label)
        if dlg.exec() != QDialog.Accepted:
            return
        name, size = dlg.result()

        def make(root):
            kid = edit.add_compound(root, static, size, component)
            if name:
                root["compounds"][kid]["name"] = name
            return kid
        kid = self.apply_root(label, make)
        if kid:
            self.open_compound_entry(kid)

    def resize_compound(self, kid):
        """解析度… of a compound in the compound list: the size dialog with its size first; its content is scaled to look the same."""
        comp = (self.proj.get("compounds") or {}).get(kid)
        if comp is None:
            return
        dlg = CompoundSizeDialog(self, comp.get("name", ""), self.proj["width"], self.proj["height"],
                                 title=tr("解析度：{name}").format(name=comp.get("name", "")),
                                 current=(comp.get("width") or self.proj["width"], comp.get("height") or self.proj["height"]))
        if dlg.exec() != QDialog.Accepted:
            return
        _name, size = dlg.result()
        if tuple(size) != (comp.get("width"), comp.get("height")):
            self.apply_root("解析度", edit.resize_compound, kid, size, dlg.scale_fx.isChecked())

    def component_kind(self, kid, on):
        """Make a compound a component (元件), or a component a plain compound again (asking
        first when clips have set its parameters: those values go)."""
        if on:
            self.apply_root("轉為元件", edit.make_component, kid)
            return
        label = tr("轉回{kind}").format(kind=tr(edit.kind_name(self.proj["compounds"][kid].get("static"))))
        n = sum(1 for _tl, _p, c in project.compound_uses(self.proj).get(kid) or [] if c.get("params"))
        if n and not questions.question(self, "unmake_component", label, tr("有 {n} 個片段自己設定了這個元件的參數，{label}後這些設定會消失。要繼續嗎？").format(n=n, label=label)):
            return
        self.apply_root(label, edit.unmake_component, kid)

    def ask_lfo_kept(self, clips):
        """Turning clips into a static one: when they have LFOs, whether they stay ("keep": a static clip has no keyframes, but its LFOs
        swing as the clip made from it plays) or become the numbers they give now ("bake"). None: the user said no to all of it."""
        if not edit.has_lfo(clips):
            return "keep"
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle(tr("保留 LFO？"))
        box.setText(tr("這些片段上有 LFO。"))
        box.setInformativeText(tr("靜態片段沒有關鍵幀，但 LFO 可以留著：片段的「讀取時間」打開時（保留 LFO 會幫你打開）就會依片段的時間擺動"
                               "（在靜態片段裡面編輯時，看到的是 LFO 起點的樣子）。\n\n"
                               "「烘焙」是把 LFO 換成現在這一刻的數值，之後不會動。"))
        keep = box.addButton(tr("保留 LFO"), QMessageBox.AcceptRole)
        bake = box.addButton(tr("烘焙成現在的值"), QMessageBox.DestructiveRole)
        box.addButton(tr("取消"), QMessageBox.RejectRole)
        box.setDefaultButton(keep)
        box.exec()
        return "keep" if box.clickedButton() is keep else "bake" if box.clickedButton() is bake else None

    def compound_to_static(self, kid):
        """轉為靜態複合片段 (or 靜態元件): a compound whose content all lasts its whole length."""
        mode = self.ask_lfo_kept([c for t in self.proj["compounds"][kid]["tracks"] for c in t["clips"]])
        if mode is None:
            return
        self.apply_root(static_label(self.proj["compounds"][kid]), edit.to_static, kid, mode)

    def delete_use(self, tl_id, path, cid):
        self.timeline.selected_id = None
        self.apply_root("刪除片段", lambda root: edit.delete_use(root, tl_id, path, cid))

    def do_text(self):
        if self.proj:
            self.apply("新增文字", edit.add_text, self.edge_us(), select=lambda c: c["id"])

    def do_auto_subtitles(self):
        """自動字幕…: the selected sound clip's speech written as text clips (autosub.py), on a track of the user's choice."""
        clips = [c for c in self.timeline.selected_clips_primary_first() if edit.has_sound(c) and c.get("media")]
        if not self.proj or not clips:
            self.statusBar().showMessage(tr("先在時間軸上選取有聲音的片段"), 3000)
            return
        self.watch_downloads()
        dlg = autosub_dialog.AutoSubDialog(clips, self.container()["tracks"], self)
        proj, level = self.proj, list(self.path_ids)

        def made(items, tid):
            if self.proj is not proj or list(self.path_ids) != level:     # (在背景下載: the words came after leaving that timeline)
                self.statusBar().showMessage(tr("自動字幕做好了，但已經不在原本的時間線上，沒有放進去"), 10000)
                return
            self.subtitles_made(self.apply("自動字幕", edit.add_subtitles, items, tid))
        dlg.resultReady.connect(made)
        dlg.note.connect(lambda text: self.statusBar().showMessage(text, 8000))
        dlg.exec()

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
        if dlg.exec() != QDialog.Accepted:
            return
        settings, folder = dlg.settings(), self.root or self.cache_dir()
        job = object()
        self.status.task(job, tr("沖洗 RAW"), 0.0)

        def done(media):
            self.status.task_done(job)
            self.apply("RAW 沖洗", raw.set_raw, cid, media)

        def failed(m):
            self.status.task_done(job)
            self.statusBar().showMessage(m, 8000)
        self.run_task(lambda _progress: raw.media_of(info["source"], settings, folder), done, failed, lambda _p: None)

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
        """防手震…: the clip's camera path worked out (stabilize.analyse, on a thread, with a progress dialog that can stop it) and put
        into its 防手震 effect (one undo step); its settings are then the effect's, in the 效果 panel."""
        from PySide6.QtCore import QThread, Signal
        from PySide6.QtWidgets import QProgressDialog
        from .. import stabilize
        try:
            c = copy.deepcopy(edit.find(self.container(), cid)[1])
        except edit.EditError:
            return
        if c.get("type") != "video":
            self.statusBar().showMessage(tr("防手震只能用在影片片段"), 6000)
            return

        class Job(QThread):
            moved = Signal(int, int)
            finished_with = Signal(object, str)

            def run(job):
                try:
                    path = stabilize.analyse(c, self.fps, progress=lambda n, total: job.moved.emit(n, total),
                                             cancelled=lambda: job.isInterruptionRequested())
                except Exception as exc:                      # (said, never a crash: a file gone, ffmpeg missing, stopped)
                    job.finished_with.emit(None, str(exc))
                    return
                job.finished_with.emit(path, "")
        dlg = QProgressDialog(tr("分析畫面的晃動…"), tr("停止"), 0, 100, self)
        dlg.setWindowTitle(tr("防手震"))
        dlg.setMinimumDuration(0)
        dlg.setValue(0)
        job = Job(self)
        job.moved.connect(lambda n, total: dlg.setValue(int(100 * n / max(total, 1))))
        dlg.canceled.connect(job.requestInterruption)

        def done(path, error):
            dlg.reset()
            job.wait()
            job.deleteLater()
            if path is None:
                self.statusBar().showMessage(error or tr("防手震沒有做好"), 8000)
                return
            if self.apply("防手震", stabilize.put_effect, cid, path, self.fps) is not None:
                self.statusBar().showMessage(tr("防手震好了"), 6000)
        job.finished_with.connect(done)
        job.start()

    def do_ai_cut(self):
        """AI 去背…: the selected picture or video clip's subject cut out (matting.py) and put in as the clip's 路徑 mask (one frame: the
        playhead's; or the whole clip as path keyframes); the path is then open for the pen, to be adjusted by hand."""
        clip = next((c for c in self.timeline.selected_clips_primary_first()
                     if c["type"] in ("image", "video") and c.get("media") and not c.get("asset") and not c.get("viz")), None)
        if not self.proj or clip is None:
            self.statusBar().showMessage(tr("先在時間軸上選取一個圖片或影片片段"), 3000)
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
        dlg.cutReady.connect(cut)
        dlg.note.connect(lambda text: self.statusBar().showMessage(text, 8000))
        dlg.exec()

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

    def subtitles_made(self, clips):
        """自動字幕 is done: the 字幕列表 shows its track."""
        if clips:
            self.panels.show("subtitle_list")
            self.subtitle_list.show_level(self.container()["tracks"], {clips[0]["id"]})

    def pick_subtitle_clip(self, cid):
        """A line clicked in the 字幕列表: its clip is the timeline's selection."""
        self.timeline.selected_id = cid
        self.timeline.selected_ids = {cid}
        self.timeline.update()
        self.refresh_inspector()

    def apply_each(self, label, fn, ids, *args, merge=None):
        """fn(level, clip id, *args) for every clip of a selection, as one undo step."""
        def each(level):
            for cid in ids:
                fn(level, cid, *args)

        return self.apply(label, each, merge=merge)

    def apply_each_timed(self, label, fn, ids, *args):
        """fn(level, clip id, *args, playhead time in that clip) for every clip of a selection
        (keyframed choices get their keyframe at the playhead)."""
        times = self.key_times(ids)
        return self.apply_each(label, lambda lvl, cid, *a: fn(lvl, cid, *a, times[cid]), ids, *args)

    def on_text_edited(self, ids, fields):
        times = self.clip_times(ids) if "content" in fields else {}

        def each(lvl, cid):
            old = dict(edit.find(lvl, cid)[1]["text"])
            edit.set_text(lvl, cid, **fields)
            if "content" in fields:                       # (the words grow away from the side 對齊 holds)
                edit.keep_aligned_edge(lvl, cid, old, times[cid])

        self.apply_each("修改文字", each, ids, merge=("text", tuple(ids), tuple(sorted(fields))))

    def clip_time(self, cid, starts=None):
        """Playhead time relative to the start of clip cid (a group's clip: counted from where
        it is on the timeline). starts: edit.abs_starts of the open level, when at hand."""
        if starts is None and self.proj is not None:
            starts = self.kept("starts", lambda: edit.abs_starts(self.container()))
        s = starts.get(cid) if starts is not None else None
        return edit.time_in(self.playhead_us(), s if s is not None else edit.abs_start(self.container(), cid), self.fps)

    def clip_times(self, ids):
        """{clip id: clip_time} for several clips (one pass over the level)."""
        starts = self.kept("starts", lambda: edit.abs_starts(self.container()))
        return {cid: self.clip_time(cid, starts) for cid in ids}

    def placed(self, c, starts=None):
        """Clip c as the panels see it: a group's clip with its start on the timeline (a
        shallow copy; its parameters are its own)."""
        if c is None:
            return None
        if starts is None:
            starts = self.kept("starts", lambda: edit.abs_starts(self.container()))
        s = starts.get(c["id"])
        return c if s is None or s == c["start_us"] else dict(c, start_us=s)

    def on_param_edited(self, ids, group, key, value):
        """A value typed in the inspector: set on every selected clip (each at its own
        playhead time, so keyframed ones get or edit the keyframe there)."""
        if self.take_commit(self.live_items(ids, group, key, value), "panel"):
            return
        label = (tr("調整效果") if group.startswith("fx") else tr("調整素材") if group == "asset" else
                 tr("調整元件參數") if group == "params" else
                 tr("調整{name}").format(name=tr(self.PARAM_LABELS.get((group, key), N_("遮罩")), "undo")))
        times = self.key_times(ids)
        values = {i[0]: i[3] for i in self.live_items(ids, group, key, value) if i[2] == key} \
            if key in project.PIVOT_KEYS else {}
        self.apply_each(label, lambda lvl, cid: edit.set_param(
            lvl, cid, group, key, edit.pivot_value(lvl, cid, group, key, values.get(cid, value), times[cid]), times[cid]),
            ids, merge=("param", tuple(ids), group, key, round(times[ids[0]])))

    def on_key_toggled(self, ids, group, key):
        """◆ (批量): when every clip it reaches has a keyframe there, remove them; else add the
        missing ones. One of a multi-selection reaches every selected clip with that
        parameter (key_targets), each at its key_times time."""
        targets = self.key_targets(ids, group, key)
        times = self.key_times([cid for cid, _g in targets])
        level = self.container()
        targets = [(cid, g) for cid, g in targets
                   if 0 <= times[cid] <= edit.find(level, cid)[1]["duration_us"]]
        if not targets:
            self.statusBar().showMessage(tr("播放頭不在選取的片段上"), 3000)
            return

        def has(cid, g):
            c = edit.find(self.container(), cid)[1]
            return edit.key_at(group_holder(c, g).get(key), times[cid]) is not None

        todo = targets if all(has(*x) for x in targets) else [x for x in targets if not has(*x)]

        def toggle_all(lvl):
            for cid, g in todo:
                edit.toggle_key(lvl, cid, g, key, times[cid])

        self.apply(tr("關鍵幀") + (tr("（{n} 個片段）").format(n=len(todo)) if len(todo) > 1 else ""), toggle_all)
        self.fill_key_panels("curves", force=True)
        self.curves.select_param(group, key)

    def add_key_at_playhead(self, cid, params):
        """The curve editor's "add here": a keyframe holding the current value, for every
        shown parameter that has none there - in every selected clip with that parameter
        when cid is one of a multi-selection (批量, as ◆)."""
        level = self.container()
        todo = []
        for g, k in params:
            targets = self.key_targets([cid], g, k)
            times = self.key_times([c_id for c_id, _g in targets])
            for c_id, cg in targets:
                c = edit.find(level, c_id)[1]
                t = times[c_id]
                if 0 <= t <= c["duration_us"] and edit.key_at(group_holder(c, cg).get(k), t) is None:
                    todo.append((c_id, cg, k, t))
        if not todo:
            self.statusBar().showMessage(tr("播放頭上已經有關鍵幀"), 2000)
            return

        def add_all(level):
            for c_id, g, k, t in todo:
                edit.toggle_key(level, c_id, g, k, t)

        n = len({x[0] for x in todo})
        self.apply(tr("關鍵幀") + (tr("（{n} 個片段）").format(n=n) if n > 1 else ""), add_all)

    def key_targets(self, ids, group, key):
        """[(clip id, its group)] that a ◆ of group / key on clips ids reaches: those, and when
        the first is one of a multi-selection every other selected clip too (批量) - each
        that has the parameter (a filter's: the same filter at the same place, same_group)."""
        level = self.container()
        try:
            first = edit.find(level, ids[0])[1]
        except edit.EditError:
            return []
        sel = self.timeline.selected_ids
        every = list(ids) + ([i for i in sorted(sel) if i not in ids] if ids[0] in sel else [])
        out = []
        for cid in every:
            try:
                c = edit.find(level, cid)[1]
            except edit.EditError:
                continue
            g = same_group(first, c, group)
            if g is not None and edit.has_param(c, g, key):
                out.append((cid, g))
        return out

    def key_times(self, ids):
        """{clip id: the clip time a keyframe edit of it uses}: where the playhead is, for a clip
        it is over; for one it is not over (批量: copies spread along the timeline), as far
        from its start as the playhead is from the start of the main selected clip (or, when
        the playhead is not over that one, the first selected clip it is over), when that
        falls inside it."""
        if not ids:
            return {}
        level = self.container()
        starts = self.kept("starts", lambda: edit.abs_starts(level))
        durs = self.kept("durations", lambda: {c["id"]: c["duration_us"] for t in project.all_tracks(level["tracks"]) for c in t["clips"]})
        ref = None
        for c in self.timeline.selected_clips_primary_first():
            own = self.clip_time(c["id"], starts)
            if 0 <= own <= c["duration_us"]:
                ref = own
                break
        out = {}
        for cid in ids:
            own = self.clip_time(cid, starts)
            dur = durs.get(cid)
            if dur is None:
                out[cid] = own
                continue
            out[cid] = ref if not 0 <= own <= dur and ref is not None and 0 <= ref <= dur else own
        return out

    def seek_clip_time(self, t):
        c = self.placed(self.timeline.selected)
        if c is not None:
            self.seek(round((c["start_us"] + t) / US * self.fps))

    def on_curve_keys(self, cid, changes, final, src=None):
        """Curve editor edits ([(group, key, keys, value if no keys are left)]): shown live
        while dragging, one undo step when released. With 一起修改 (批量) the alike keyframes
        of the other selected clips change with them."""
        every = [(cid, *ch) for ch in changes] + self.curve_batch(cid, changes, src)
        if final:
            self.sync.release([(c_id, g, k) for c_id, g, k, _keys, _keep in every])
            def set_all(level):
                for c_id, g, k, keys, keep in every:
                    if keys:
                        edit.set_keys(level, c_id, g, k, keys)
                    else:
                        edit.clear_keys(level, c_id, g, k, keep)

            n = len({e[0] for e in every}) - 1
            label = tr("刪除關鍵幀") if all(not ch[2] for ch in changes) else tr("編輯曲線")
            self.apply(label + (tr("（另 {n} 個片段）").format(n=n) if n else ""), set_all)
            return
        self.sync.hold_whole([(c_id, g, k, {"keys": keys} if keys else keep) for c_id, g, k, keys, keep in every], "curves")
        self.push_view()
        self.show_held()

    def on_bake_expr(self, cid, g, k):
        """The key sheet's 烘焙成關鍵幀: a parameter's expression, 映射 or LFO written down as keyframes."""
        view = self.view()
        start = edit.abs_start(self.container(), cid)
        names_at = (lambda t: rack.values(view, start + t)) if rack.params(view) else None
        self.apply(tr("烘焙成關鍵幀"), lambda level: edit.bake_prop_expr(level, cid, f"{g}.{k}", self.proj["fps"], names_at))

    def on_extrap(self, cid, g, k, mode, src):
        """The key sheet's 保持 / 循環 / 乒乓 / 線性延伸 of a parameter - also of the alike parameters of the other selected
        clips with 一起修改 (批量)."""
        c, others = self._batch_clips(cid)
        todo = [(cid, g)]
        if c is not None and src.batch_on():
            todo += [(o["id"], og) for o, og, _p in self._alike(c, others, g, k)[1]]

        def set_all(level):
            for c_id, cg in todo:
                edit.set_extrap(level, c_id, cg, k, mode)

        self.apply(tr("關鍵幀外推"), set_all)

    def _batch_clips(self, cid):
        """(clip cid, [the other selected clips]) of the open level, for 批量."""
        clips = {k["id"]: k for t in project.all_tracks(self.container()["tracks"]) for k in t["clips"]}
        if cid not in clips:
            return None, []
        return clips[cid], [clips[oid] for oid in sorted(self.timeline.selected_ids - {cid}) if oid in clips]

    def _alike(self, c, others, g, k):
        """[(other clip, its group, its curve)] of others with keyframes on the parameter g / k
        of clip c, and c's curve (None when c's is not animated)."""
        mine = group_holder(c, g).get(k)
        if not curves.is_animated(mine):
            return None, []
        out = []
        for o in others:
            og = same_group(c, o, g)
            p = group_holder(o, og).get(k) if og else None
            if curves.is_animated(p):
                out.append((o, og, p))
        return mine, out

    def curve_batch(self, cid, changes, src=None):
        """批量: the curve editor's edit of clip cid done to the alike keyframes of the other
        selected clips (keybatch.carry; a typed value is set on them):
        [(clip id, group, key, keys, value if none are left)]."""
        src = src or self.curves
        if not src.batch_on():
            return []
        c, others = self._batch_clips(cid)
        out = []
        for g, k, keys, _keep in (changes if c else ()):
            mine, theirs = self._alike(c, others, g, k)
            for o, og, p in theirs:
                r = keybatch.carry(mine["keys"], keys, p["keys"], self.proj["fps"], o["duration_us"], edit.KEY_TOL_US,
                                   src.typing)
                if r is not None:
                    out.append((o["id"], og, k, r[0], r[1] if r[1] is not None else curves.value(p, 0)))
        return out

    def curve_links(self, sel):
        """批量, for the curve editor: (other clips selected, those with keyframes alike sel's,
        {(group, key): {sel's key index: how many clips have an alike one}})."""
        if sel is None or len(self.timeline.selected_ids) < 2:
            return 0, 0, {}
        c, others = self._batch_clips(sel["id"])
        if c is None:
            return 0, 0, {}
        links, linked = {}, set()
        for g, k, *_ in curve_param_rows(c, choices=True):
            mine, theirs = self._alike(c, others, g, k)
            for o, _og, p in theirs:
                for i in keybatch.match(mine["keys"], p["keys"], self.proj["fps"]):
                    links.setdefault((g, k), {}).setdefault(i, 0)
                    links[(g, k)][i] += 1
                    linked.add(o["id"])
        return len(others), len(linked), links

    def parent_choices(self, ids, primary):
        """[(id, name)] of what every selected clip can be bound to (父子綁定)."""
        ids = set(ids) | ({primary} if primary else set())
        if not ids:
            return []
        tracks = self.container()["tracks"]
        common = None
        for cid in ids:
            got = {k: c for k, c in parenting.candidates(tracks, cid) if k not in ids}
            common = got if common is None else {k: c for k, c in common.items() if k in got}
        return [(k, clip_name(c)) for k, c in (common or {}).items()]

    def bind_clips(self, ids, parent_id):
        times = self.clip_times(ids)
        names = rack.values(self.view(), self.playhead_us())
        self.apply_each("綁定父物件" if parent_id else "解除父物件",
                        lambda lvl, cid: edit.set_parent(lvl, cid, parent_id, times[cid], names), ids)

    def show_selection_props(self):
        if self.proj:
            self.inspector.set_path_choices(self.kept("paths", lambda: pathfollow.candidates(self.container()["tracks"])))
            self.inspector.set_look_choices(self.kept("looks", lambda: pathfollow.look_candidates(self.container()["tracks"])))
            self.inspector.set_parent_choices(self.parent_choices(self.timeline.selected_ids, self.timeline.selected_id))
        starts = self.kept("starts", lambda: edit.abs_starts(self.container())) if self.proj else {}
        picked, t = self.timeline.selected_clips_primary_first(), self.playhead_us()
        times = self.key_times([c["id"] for c in picked])
        clips = [self.placed(self.sync.holds.clip(c, times[c["id"]]), starts) for c in picked]
        if self.proj is not None:                            # (the lists the panels choose from, made once for all of them)
            images, videos, comps, tracks = self.mask_images(), self.mask_videos(), self.mask_compounds(), self.mask_tracks()
        if self.proj is not None and any(c.get("viz") for c in clips):       # (what an Audio Visualizer can listen to)
            self.inspector.set_sound_tracks([(track["id"], track.get("name") or track["id"])
                                             for track in reversed(self.container()["tracks"]) if self.sound_track(track)])
            self.inspector.set_compounds(comps)
        self.inspector.show_clips(clips, t, self.fps, [times[c["id"]] for c in clips])
        if self.proj is not None:
            self.effects.set_media(images, videos, comps, tracks)
            self.nodes.set_media(images, videos, comps, tracks)
            self.nodes.set_transition(transitions.is_transition(self.container()))
        if self.proj is not None:
            sounds = self.node_sounds()
            self.effects.set_sounds(sounds)
            self.nodes.set_sounds(sounds)
        self.effects.show_clips(clips, t, self.fps)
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
        vfx = {e.get("vfx") for e in clips[0].get("effects") or [] if e.get("filter") == fx.GRAPH and e.get("vfx")}
        return bool(vfx) and all(vfx & {e.get("vfx") for e in c.get("effects") or [] if e.get("filter") == fx.GRAPH} for c in clips[1:])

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
        return c if any(e.get("filter") in fx.GRAPHS for e in c.get("effects") or []) else None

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
                "nodes": self._nodes_shared(clips) and any(e.get("filter") in fx.GRAPHS for e in clips[0].get("effects") or [])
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
        self.effects.set_vfx_nodes(nodes)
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
                for e in c.get("effects") or ():
                    if e.get("filter") in fx.GRAPHS:
                        k = node_editor.tab_key(c, e)
                        if k in wanted and k not in names:
                            names[k] = node_editor.tab_label(c, e, vfx_names)
        self.nodes.set_tab_names(names)

    def on_easing(self, ids, easing, groups):
        """Apply a curve preset to every parameter (of these groups) with a keyframe at the playhead."""
        times = self.key_times(ids)

        def ease_all(level):
            done = 0
            for cid in ids:
                done += ease_clip(level, cid, times[cid])
            if not done:
                raise edit.EditError(tr("需要播放頭上有關鍵幀，而且後面還有下一個"))

        def ease_clip(level, cid, t):
            c = edit.find(level, cid)[1]
            done = 0
            for g in groups:
                holder = c if g == "clip" else (c.get(g) or {})
                for k, p in list(holder.items()):
                    if g == "clip" and k != "volume":
                        continue
                    if curves.is_animated(p) and curves.discrete(p["keys"][0][1]):
                        continue                         # choices hold: no curve to shape
                    i = edit.key_at(p, t)
                    if i is not None and i + 1 < len(p["keys"]):
                        edit.set_easing(level, cid, g, k, t, easing)
                        done += 1
            return done

        self.apply("曲線", ease_all)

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

    def jump_key(self, direction):
        c = self.timeline.selected
        if c is None:
            self.statusBar().showMessage(tr("先在時間軸上選取片段"), 2000)
            return
        t = self.clip_time(c["id"])
        times = edit.key_times(c)
        cands = [k for k in times if (k > t + edit.KEY_TOL_US if direction > 0 else k < t - edit.KEY_TOL_US)]
        if not cands:
            self.statusBar().showMessage(tr("沒有更多關鍵幀"), 2000)
            return
        k = min(cands) if direction > 0 else max(cands)
        self.seek(round((self.placed(c)["start_us"] + k) / US * self.fps))

    def on_mask_kind(self, ids, kind):
        self.apply_each_timed("遮罩" if kind else "移除遮罩", edit.set_mask, ids, kind)

    def on_preview_params(self, cid, group, values):
        """A drag of the clip or its mask on the canvas: one edit (keyframed values get or
        edit their keyframe at the playhead)."""
        try:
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
            label = tr("效果來源位置")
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

    def toggle_pen(self):
        """The 鋼筆 button: start drawing a path, or end the tool (an open path is kept as it is)."""
        if self.pen_btn.isChecked():
            if not self.preview.pen_begin():
                if not self.preview.pen_edit():
                    self.pen_btn.setChecked(False)
        elif self.preview.pen is not None:
            self.preview._pen_finish() if self.preview.pen["edit"] is None else self.preview.pen_end()

    def toggle_pencil(self):
        """The 鉛筆 button: start the pencil, or end the tool."""
        if self.pencil_btn.isChecked():
            if not self.preview.pencil_begin():
                self.pencil_btn.setChecked(False)
        else:
            self.preview.pencil_end()

    def on_pencil_toggled(self, on):
        """The pencil started or ended (a key, a button, another tool): its button and the tool strip follow."""
        self.pencil_btn.setChecked(on)
        if on and not self.guides_btn.isChecked():
            self.guides_btn.setChecked(True)
            self.toggle_guides()
        if getattr(self, "tool_strip", None) is not None:
            self.tool_strip.sync()

    def on_shape_drawn(self, key, rect):
        """A shape dragged out on the picture (形狀工具): a new shape clip of that size, where it was drawn, at the playhead."""
        if not self.ensure_project():
            return
        made = self.new_asset(assets.ident(key, *self.assets.colors))
        if made is None:
            return
        params = dict(made[0], w=max(1, round(rect.width())), h=max(1, round(rect.height())))
        path = self.store_asset(params)
        if not path:
            return
        level = self.container()
        W, H = level.get("width") or self.proj["width"], level.get("height") or self.proj["height"]
        start = self.edge_us()

        def fn(lvl):
            c = library.place_item(lvl, assets.item(params, path), None, start)
            c["asset"] = params
            tf = c.setdefault("transform", {})
            tf["x"], tf["y"] = round((rect.center().x() - W / 2) / (W / 2), 5), round((H / 2 - rect.center().y()) / (H / 2), 5)
            return c
        self.apply("加入內建素材", fn, select=lambda c: c["id"])

    def on_pen_toggled(self, on):
        """The pen tool started or ended: its points are drawn with the preview's guides, so starting it turns them on."""
        self.pen_btn.setChecked(on)
        if on and not self.guides_btn.isChecked():
            self.guides_btn.setChecked(True)
            self.toggle_guides()

    def on_pen_finished(self, paths):
        """A path drawn with the pen tool: a new 路徑 clip at the playhead, as big as the path, where it was drawn."""
        self.add_path_clip(paths, "鋼筆路徑")

    def add_path_clip(self, paths, label, color="#ffffff", remove=(), keep=None, blend=None, look=None, into=None, swap=None):
        """A new 路徑 clip of paths (canvas px) at the playhead, where they are (remove: clips taken away in the same undo step;
        into: the id of a group it goes into, on a new track on top of its clips - paths in that group's canvas; swap: the id
        of a clip it takes the place of, on that clip's track - paths in the canvas of the level or group that clip is in)."""
        self.add_path_clips([(paths, color, look)], label, remove, keep, blend, into, swap)

    def add_path_clips(self, items, label, remove=(), keep=None, blend=None, into=None, swap=None):
        """add_path_clip of every (paths, color, look) of items, in one undo step (the last one selected)."""
        if not self.ensure_project():
            return
        made = []
        for paths, color, paint in items:
            params, centre = assets.path_params(paths, color)
            if paint:                                    # (a vector layer's own paint)
                params = assets.normalize(dict(params, **paint))
            path = self.store_asset(params)
            if path:
                made.append((params, centre, path))
        if not made:
            return
        level = self.container()
        W, H = level.get("width") or self.proj["width"], level.get("height") or self.proj["height"]
        start = self.edge_us()

        if into is not None:                             # (a group's clips are timed from its content's start)
            try:
                start -= edit.abs_start(level, into) - edit.find(level, into)[1].get("source_start_us", 0)
            except edit.EditError:
                return

        def fn(lvl):
            spot = None
            if swap is not None:                         # (its track and place there: what it is drawn over stays so)
                t, old = edit.find(lvl, swap)
                spot = (t, t["clips"].index(old))
            if remove:
                edit.delete_many(lvl, list(remove))
            for params, (cx, cy), path in made:
                if spot is not None:
                    c = library.clip_from(assets.item(params, path), start)
                    spot[0]["clips"].insert(spot[1], c)
                else:
                    holder = edit.find(lvl, into)[1] if into is not None else lvl
                    c = library.place_item(holder, assets.item(params, path), None, start)
                c["asset"] = params
                for k, v in (keep or {}).items():
                    c[k] = copy.deepcopy(v)
                if blend and blend[0]:
                    c["blend"] = blend[0]
                tf = c.setdefault("transform", {})
                tf["x"], tf["y"] = round((cx - W / 2) / (W / 2), 5), round((H / 2 - cy) / (H / 2), 5)
                if blend and blend[1] is not None:
                    tf["opacity"] = blend[1]
            return c
        self.apply(label, fn, select=lambda c: c["id"])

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

    def number_menu(self, menu, ids, prop):
        """What a number's right-click menu adds (the inspector's, the mask panel's, a filter's): 表達式,
        a global parameter of the rack (or a new one made from its value), and in a component its parameters."""
        if not self.proj:
            return
        try:
            c = edit.find(self.container(), ids[0])[1]
        except edit.EditError:
            return
        if racklinks.kinds(c, prop):                   # (words, a colour, a font, a switch, a menu, a vector: linked)
            self.link_menu(menu, ids, prop, c)
        if components.is_check_prop(prop) or components.is_inst_prop(prop):       # (a filter's on / off or a check box of it, a nested component's text / colour...: only a component's parameter)
            comp = self.open_component()
            if comp is not None and prop in components.props_of(c):
                sub = menu.addMenu(tr("設為元件參數"))
                sub.addAction(tr("新參數"), lambda: self.layer_param_bind("", prop, ids))
                checks = [p for p in components.params(comp) if p["kind"] == components.prop_kind(prop)]
                if checks:
                    sub.addSeparator()
                for p in checks:
                    sub.addAction(tr("交給「{name}」").format(name=p['name']), lambda pid=p["id"]: self.layer_param_bind(pid, prop, ids))
                pairs = self.bind_pairs(ids, prop)
                mine = [p for cid, pr0 in pairs for p, pr in components.bound(comp).get(cid, ()) if pr == pr0]
                if mine:
                    menu.addAction(tr("解除元件參數「{names}」").format(names=tr("、", "list").join(dict.fromkeys(p["name"] for p in mine))),
                                   lambda: self.unbind_params(pairs))
            return
        if prop not in components.number_props_of(c) + components.instance_props(c):
            return
        menu.addSeparator()
        followmenu.add_items(menu, self.proj, _ClipNumber(self, ids, prop, (c.get("expr") or {}).get(prop)))
        comp = self.open_component()
        if comp is not None:
            sub = menu.addMenu(tr("設為元件參數"))
            sub.addAction(tr("新參數"), lambda: self.layer_param_bind("", prop, ids))
            nums = [p for p in components.params(comp) if p["kind"] == "number"]
            if nums:
                sub.addSeparator()
            for p in nums:
                sub.addAction(tr("交給「{name}」").format(name=p['name']), lambda pid=p["id"]: self.layer_param_bind(pid, prop, ids))
            pairs = self.bind_pairs(ids, prop)
            mine = [(cid, p) for cid, pr0 in pairs for p, pr in components.bound(comp).get(cid, ()) if pr == pr0]
            if mine:
                menu.addAction(tr("解除元件參數「{names}」").format(names=tr("、", "list").join(dict.fromkeys(p["name"] for _c, p in mine))),
                               lambda: self.unbind_params(pairs))

    def same_props(self, ids, prop):
        """[(clip id, its prop)] of number prop of clip ids[0] on each of clips ids that has it (an effect's: the one at the same place in
        each chain, whose id is another)."""
        level = self.container()
        c0 = edit.find(level, ids[0])[1]
        out = []
        for cid in ids:
            c = edit.find(level, cid)[1]
            mine = components.prop_in(c0, prop, c)
            if mine is not None and mine in components.number_props_of(c) + components.instance_props(c):
                out.append((cid, mine))
        return out

    def set_prop_exprs(self, label, ids, prop, text):
        """text (an expression, a 映射, an LFO; "": none) is what number prop of clips ids follows."""
        pairs = self.same_props(ids, prop)
        self.apply(label, lambda level: [edit.set_prop_expr(level, cid, pr, text) for cid, pr in pairs])

    def link_pairs(self, ids, prop):
        """[(clip id, its prop)] of prop of clip ids[0] on each of clips ids (a filter's: the one at the same place in each chain)."""
        level = self.container()
        c0 = edit.find(level, ids[0])[1]
        out = []
        for cid in ids:
            mine = racklinks.prop_in(c0, prop, edit.find(level, cid)[1])
            if mine is not None:
                out.append((cid, mine))
        return out

    def set_links(self, pairs, name):
        self.apply("綁定全局參數" if name else "解除全局參數",
                   lambda level: [edit.set_prop_link(level, cid, pr, name) for cid, pr in pairs])

    def link_menu(self, menu, ids, prop, c):
        """綁定全局參數 of a value that is no number (racklinks.py): the parameters of a fitting kind."""
        menu.addSeparator()
        have = (c.get("links") or {}).get(prop)
        sub = menu.addMenu(tr("綁定全局參數（{have}）").format(have=have) if have else tr("綁定全局參數"))
        sub.addAction(tr("新增全局參數並綁定…"), lambda: self.new_rack_and_link(ids, prop))
        kinds = racklinks.kinds(c, prop)
        fit = [p for p in rack.params(self.proj) if rack.kind_of(p) in kinds]
        if fit:
            sub.addSeparator()
        for p in fit:
            a = sub.addAction(tr("{name}（{v}）").format(name=p['name'], v=tr(rack.KINDS[rack.kind_of(p)], "rack")),
                              lambda n=p["name"]: self.set_links(self.link_pairs(ids, prop), n))
            a.setCheckable(True)
            a.setChecked(p["name"] == have)
        if have:
            menu.addAction(tr("解除全局參數「{have}」").format(have=have), lambda: self.set_links(self.link_pairs(ids, prop), ""))

    def new_rack_and_link(self, ids, prop):
        """新增全局參數並綁定: a parameter of the field's kind with what it holds now, and the field follows it."""
        c = edit.find(self.container(), ids[0])[1]
        got = racklinks.current(c, prop, self.key_times(ids)[ids[0]])
        if got is None:
            return
        kind, value, items = got
        name = self.ask_rack_name(kind)
        if not name:
            return
        pairs = self.link_pairs(ids, prop)

        def fn(root):
            edit.add_rack_param(root, name, value, kind, items or None)
            level = self.container(root)
            for cid, pr in pairs:
                edit.set_prop_link(level, cid, pr, name)
        self.apply_root("新增全局參數並綁定", fn)

    def field_range(self, c, prop):
        """(lo, hi) a number usually runs between: what its field drags across (a mapping's output at first)."""
        from .inspector import PARAMS, PLACE_ROWS
        g, k = prop.split(".", 1)
        if g.startswith("fxmix:"):
            return 0.0, 100.0
        if g.startswith(("fxmask:", "fxsrc:", "place:")):
            k = prop.rpartition(".")[2]
            return next(((float(r[2]), float(r[3])) for r in (PLACE_ROWS if g.startswith("place:") else PARAMS["mask"]) if r[0] == k), (-1.0, 1.0))
        for r in PARAMS.get(g, ()):
            if r[0] == k:
                return float(r[2]), float(r[3])
        try:
            if g == "asset":
                info = assets.FIELD_INFO[k]
                return float(info[2]), float(info[3])
            if g.startswith("fx:"):
                e = next(e for e in c.get("effects") or [] if e["id"] == g[3:])
                q = next(q for q in fx.def_of(e).params if q.name == k)
                return float(q.lo), float(q.hi)
        except (KeyError, StopIteration, IndexError, TypeError):
            pass
        return 0.0, 100.0

    def bind_rack(self, ids, prop, name):
        """綁定全局參數: the number follows rack parameter `name`, through a 映射 asked for now."""
        c = edit.find(self.container(), ids[0])[1]
        have = (c.get("expr") or {}).get(prop)
        m = have if mapping.is_mapping(have) and have.get("src") == name else mapping.make(src=name)
        vals = rack.values(self.proj, self.playhead_us())
        x = vals.get(name)
        out = mapdialog.ask_mapping(self, tr("綁定：{v}").format(v=components.prop_label(c, prop)), m, tr("全局參數「{name}」").format(name=name),
                                    None if x is None else float(x), vals, self.field_range(c, prop))
        if out is not None:
            self.set_prop_exprs("綁定全局參數", ids, prop, out)

    def new_rack_and_bind(self, ids, prop):
        """新增全局參數並綁定: a rack parameter with the number's value now, and the number follows it."""
        c = edit.find(self.container(), ids[0])[1]
        t = self.key_times(ids)[ids[0]]
        cur = components.number_at(c, prop, t)
        taken = {p["name"] for p in rack.params(self.proj)}
        name, k = "param", 1
        while f"{name}{k}" in taken:
            k += 1
        name, ok = QInputDialog.getText(self, tr("新增全局參數"), tr("名稱（在表達式裡直接寫它；英文字母、數字、_）："), text=f"{name}{k}")
        name = name.strip()
        if not ok or not name:
            return
        why = rack.name_problem(self.proj, name)
        if why:
            self.statusBar().showMessage(why, 5000)
            return

        out = mapdialog.ask_mapping(self, tr("綁定：{v}").format(v=components.prop_label(c, prop)), mapping.make(src=name),
                                    tr("新的全局參數「{name}」").format(name=name), cur, {name: cur}, self.field_range(c, prop))
        if out is None:
            return
        pairs = self.same_props(ids, prop)

        def fn(root):
            edit.add_rack_param(root, name, cur)
            level = self.container(root)
            for cid, pr in pairs:
                edit.set_prop_expr(level, cid, pr, out)
        self.apply_root("新增全局參數並綁定", fn)

    def ask_prop_expr(self, ids, prop):
        """表達式…: the expression a clip's number follows, asked for now (on every clip selected)."""
        c = edit.find(self.container(), ids[0])[1]
        label = components.prop_label(c, prop)
        have = (c.get("expr") or {}).get(prop, "")
        text = exprdialog.ask_expression(
            self, tr("表達式：{label}").format(label=label), have if isinstance(have, str) else "",       # (an LFO or a 映射 there: no words to start from)
            {"value": components.number_at(c, prop, 0), "time": 0.0, "progress": 0.0, "duration": 1.0,
             **rack.values(self.proj, self.playhead_us())},
            default="value",
            note=tr("value 是這個數字原本的值（關鍵幀的結果）；time 是片段內的秒數、progress 是 0–1 的進度；"
                 "全局參數直接寫名字。例：value + wiggle(2, 30)、100 * Math.abs(Math.sin(time))。"))
        if text is not None:
            self.set_prop_exprs("表達式", ids, prop, "" if text == "value" else text)

    def ask_prop_lfo(self, ids, prop):
        """LFO…: the number swings along a wave of its own (lfo.py), asked for now. Several clips: a field they do
        not agree on shows "--", and only the fields changed are written (each keeps its own for the rest)."""
        specs, pairs = [], self.same_props(ids, prop)
        ids = [cid for cid, _pr in pairs]
        for cid, pr in pairs:
            c = edit.find(self.container(), cid)[1]
            have = (c.get("expr") or {}).get(pr)
            lo, hi = self.field_range(c, pr)
            specs.append(have if lfo.is_lfo(have) else lfo.make(offset=components.number_at(c, pr, 0), amp=(hi - lo) / 10))
        c = edit.find(self.container(), ids[0])[1]
        seconds = project.expr_time(c, prop, 0, c["duration_us"])[1] / US

        def now():
            t = self.clip_time(ids[0])
            return project.expr_time(c, prop, t, c["duration_us"])[0] / US if 0 <= t <= c["duration_us"] else None

        out = self.while_live("lfo", lambda live: lfodialog.ask_lfo_each(
            self, tr("LFO：{v}").format(v=components.prop_label(c, prop)), specs,
            tr("這個數字會跟著低頻振盪器擺動（時間是片段內的秒數）：數字 = 偏移 ± 振幅 × 波形。"), clip=True,
            live=lambda got: live([(cid, "expr", pr, sp) for (cid, pr), sp in zip(pairs, got)]), seconds=seconds, now=now,
            transport=self.dialog_transport(), beats=lambda: self.lfo_beats(ids), controls=self.lfo_controls(),
            by=rack.Moments(self.view(), edit.abs_start(self.container(), ids[0]) - project.expr_time(c, prop, 0, 0)[0])))
        if out is not None:
            self.apply("LFO", lambda level: [edit.set_prop_expr(level, cid, pr, sp) for (cid, pr), sp in zip(pairs, out)])

    def copy_prop_lfo(self, cid, prop):
        c = edit.find(self.container(), cid)[1]
        lo, hi = self.field_range(c, prop)
        lfodialog.copy_lfo(c["expr"][prop], hi - lo, (self.level_key(), edit.abs_start(self.container(), cid) / US))
        self.statusBar().showMessage(tr("已複製 LFO：在別的數字上按右鍵 ▸ 貼上 LFO"), 4000)

    def paste_prop_lfo(self, ids, prop):
        """The LFO copied, on this number of clips ids: about where each one's number is, as far of its range as it went of its own."""
        pairs = self.same_props(ids, prop)

        def paste(level):
            for cid, pr in pairs:
                c = edit.find(level, cid)[1]
                have = (c.get("expr") or {}).get(pr)
                centre = have["offset"] if lfo.is_lfo(have) and not have.get("rel") else components.number_at(c, pr, 0)
                lo, hi = self.field_range(c, pr)
                edit.set_prop_expr(level, cid, pr, lfodialog.paste_lfo(centre, hi - lo, True, (self.level_key(), edit.abs_start(level, cid) / US)))

        self.apply("貼上 LFO", paste)

    def lfo_controls(self, but=None):
        """The names of the global parameters that can control an LFO's amplitude and speed: for the one of parameter `but`, those
        that do not follow it."""
        def follows(p, seen=()):
            return p is but or any(q["name"] in rack.refs(self.proj, p) and q["name"] not in seen and follows(q, (*seen, p["name"]))
                                   for q in rack.params(self.proj))

        ps = [p for p in rack.params(self.proj) if rack.kind_of(p) in rack.NUMERIC and not (but is not None and follows(p))]
        return {"amp": [p["name"] for p in ps], "rate": [p["name"] for p in ps if rack.kind_of(p) in rack.DRIVEN and not rack.driven(p)]}

    def lfo_beats(self, ids):
        """edit.beats_for the clips ids of the open level: where the beats of its sounds are on each one's own clock."""
        return edit.beats_for(self.container(), [edit.abs_start(self.container(), cid) for cid in ids], ids=True)

    def dialog_transport(self):
        """The preview's playback, for a dialog that lets it go on."""
        return _Transport(self)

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
    def open_rack(self):
        """工具 > 全局參數架: the panel, brought to the front."""
        self.panels.show("rack")
        self.show_rack()

    def show_rack(self):
        """Keep the rack panel in step with the project and the playhead."""
        if self.proj and self.panels["rack"].isVisible():
            t = self.playhead_us()
            self.rack_panel.fill(self.sync.holds.rack_root(self.proj, t), t)

    def ask_rack_name(self, kind="number"):
        """The name of a new global parameter of kind, asked for now ("" : given up, or not usable)."""
        taken = {p["name"] for p in rack.params(self.proj)}
        k = 1
        while f"param{k}" in taken:
            k += 1
        name, ok = QInputDialog.getText(self, tr("新增全局參數（{v}）").format(v=tr(rack.KINDS[kind], "rack")),
                                        tr("名稱（在表達式裡直接寫它；英文字母、數字、_）："), text=f"param{k}")
        name = name.strip()
        why = rack.name_problem(self.proj, name) if ok and name else None
        if why:
            self.statusBar().showMessage(why, 5000)
        return name if ok and not why else ""

    def ask_rack_items(self, title, items):
        """A menu parameter's choices, one a line (None: given up, or none left)."""
        text, ok = QInputDialog.getMultiLineText(self, title, tr("選項（一行一個）："), "\n".join(items))
        got = rack.clean_items(text.split("\n")) if ok else []
        if ok and not got:
            self.statusBar().showMessage(tr("選單至少要有一個選項"), 5000)
        return got or None

    def add_rack_param(self, kind="number"):
        name = self.ask_rack_name(kind)
        if not name:
            return
        items = None
        if kind == "menu":
            items = self.ask_rack_items(tr("{name} 的選項").format(name=name), rack.DEFAULT_ITEMS)
            if items is None:
                return
        self.apply_root("新增全局參數", edit.add_rack_param, name, None, kind, items)

    def on_rack_action(self, rid, action, arg):
        p = rack.find(self.proj, rid)
        if p is None:
            return
        t = self.playhead_us()
        if action == "value":
            if self.take_commit([(liveedit.RACK, rid, "value", arg)], "rack"):
                self.show_rack()
                return
            self.apply_root("調整全局參數", edit.set_rack_value, rid, arg, t, merge=("rack", rid, round(t)))
        elif action == "key":
            self.apply_root("全局參數關鍵幀", edit.toggle_rack_key, rid, t)
        elif action == "easing":
            self.apply_root("全局參數曲線", edit.set_rack_easing, rid, t, arg)
        elif action in ("up", "down"):
            self.apply_root("全局參數順序", edit.move_rack_param, rid, -1 if action == "up" else 1)
        elif action == "items":
            items = self.ask_rack_items(tr("{name} 的選項").format(name=p['name']), p.get("items") or [])
            if items is not None:
                self.apply_root("全局參數選項", edit.set_rack_items, rid, items)
        elif action == "rename":
            name, ok = QInputDialog.getText(self, tr("重新命名全局參數"), tr("名稱："), text=p["name"])
            if ok and name.strip() != p["name"]:
                self.apply_root("重新命名全局參數", edit.rename_rack_param, rid, name)
        elif action == "expr":
            others = {q["name"]: v for q, v in ((q, rack.values(self.proj, t).get(q["name"], 0.0))
                                                 for q in rack.params(self.proj)) if q is not p}
            text = exprdialog.ask_expression(
                self, tr("表達式：{name}").format(name=p['name']), p.get("expr", ""), {"input": float(curves.value(p.get("value", 0.0), t)),
                                                                 "time": t / US, **others},
                note=tr("input 是這個參數自己的值；time 是時間線的秒數；其他全局參數直接寫名字（不能繞一圈讀回自己）。"))
            if text is not None:
                self.apply_root("全局參數表達式", edit.set_rack_expr, rid, "" if text == "input" else text)
        elif action == "lfo":
            out = self.while_live("lfo", lambda live: lfodialog.ask_lfo(
                self, tr("LFO：{name}").format(name=p['name']), p.get("lfo") or lfo.make(offset=float(curves.value(p.get("value", 0.0), t))),
                tr("這個全局參數會是低頻振盪器的輸出（時間是時間線的秒數）：值 = 偏移 ± 振幅 × 波形；"
                   "原本的值不再用，表達式的 input 會是 LFO 的輸出。"),
                live=lambda got: live([(liveedit.RACK, rid, "lfo", got[0])]), now=lambda: self.playhead_us() / US,
                transport=self.dialog_transport(), beats=lambda: edit.beats_for(self.proj, [0], ids=True),
                controls=self.lfo_controls(p), by=rack.Moments(self.proj, 0)))
            if out is not None:
                self.apply_root("全局參數 LFO", edit.set_rack_lfo, rid, out)
        elif action == "lfo_copy":
            if lfo.is_lfo(p.get("lfo")):
                lfodialog.copy_lfo(p["lfo"], None, (self.proj["active_timeline"], 0.0))
                self.statusBar().showMessage(tr("已複製 LFO：在別的數字上按右鍵 ▸ 貼上 LFO"), 4000)
        elif action == "lfo_paste":
            centre = p["lfo"]["offset"] if lfo.is_lfo(p.get("lfo")) else float(curves.value(p.get("value", 0.0), t))
            got = lfodialog.paste_lfo(centre, None, False, (self.proj["active_timeline"], 0.0))
            if got is not None:
                self.apply_root("貼上 LFO", edit.set_rack_lfo, rid, got)
        elif action == "lfo_off":
            self.apply_root("取消全局參數 LFO", edit.set_rack_lfo, rid, None)
        elif action == "sound":
            steps = walk_path(self.proj, self.path_ids)
            level = steps[-1][2] if steps else self.proj["active_timeline"]
            out = sounddialog.ask_sound(self, tr("聲音來源：{name}").format(name=p['name']), self.proj, p.get("sound"), level,
                                        self.cache_dir(), t, self.dialog_transport())
            if out is not None:
                self.apply_root("全局參數聲音來源", edit.set_rack_sound, rid, out)
        elif action == "sound_off":
            self.apply_root("取消全局參數聲音來源", edit.set_rack_sound, rid, None)
        elif action == "track_ref":
            found = tracking.find_clip(self.proj, (p.get("track") or {}).get("clip"))
            if found is not None:
                self.apply_root("追蹤的中心點", tracking.set_rack_ref, rid, round(t - found[2]))
        elif action == "track_ref_first":
            self.apply_root("追蹤的中心點", tracking.set_rack_ref, rid, None)
        elif action == "track_off":
            self.apply_root("取消追蹤來源", tracking.set_rack_track, rid, None)
        elif action == "delete":
            n = rack.users(self.proj, p["name"])
            if n and not questions.question(self, "delete_rack", tr("刪除全局參數"), tr("有 {n} 個片段用到「{name}」，刪除後它們會讀不到這個名字（欄位維持原樣）。要繼續嗎？").format(n=n, name=p['name'])):
                return
            self.apply_root("刪除全局參數", edit.delete_rack_param, rid)

    def import_rack(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("匯入全局參數"), self.app_root(), tr("全局參數架 (*.json)"))
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as fh:
                items = rack.parse_import(fh.read())
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(tr("匯入失敗：{exc}").format(exc=exc), 5000)
            return
        self.apply_root("匯入全局參數", edit.import_rack, items)

    def export_rack(self):
        if not rack.params(self.proj):
            self.statusBar().showMessage(tr("還沒有全局參數可以匯出"), 3000)
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("匯出全局參數"), os.path.join(self.app_root(), tr("參數架") + ".json"),
                                              tr("全局參數架 (*.json)"))
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(rack.export_text(self.proj))
            self.statusBar().showMessage(tr("已匯出 {path}").format(path=path), 4000)

    def open_component(self):
        """The component being edited (its content), or None."""
        kid = self.open_kid()
        comp = self.proj["compounds"].get(kid) if kid and self.proj else None
        return comp if components.is_component(comp) else None

    def layer_param_expr(self, pid, cid, prop):
        """The 映射 a number parameter sets a layer's prop through, asked for now."""
        self.ask_bind_mapping(pid, [cid], prop)

    def ask_bind_mapping(self, pid, ids, prop):
        """映射: how component parameter pid's value becomes prop of layers ids (the first one's is shown)."""
        kid = self.open_kid()
        comp = self.open_component()
        p = components.param(comp, pid) if comp else None
        if p is None or p["kind"] != "number":
            return
        c = edit.find(comp, ids[0])[1]
        have = components.expr_of(p, ids[0], prop)
        if mapping.is_mapping(have):
            m = have
        elif have != "input":                              # (an expression written before: as it was)
            m = mapping.make(mode="js", js=have)
        else:
            m = mapping.make()
        cur = components.default(comp, p)
        out = mapdialog.ask_mapping(self, tr("映射：{name} → {v}").format(name=p['name'], v=components.prop_label(c, prop)), m,
                                    tr("元件參數「{name}」").format(name=p['name']), cur, {}, self.field_range(c, prop))
        if out is not None:
            self.apply_root("參數映射", lambda root: [edit.set_bind_expr(root, kid, pid, cid, pr, out) for cid, pr in self.bind_pairs(ids, prop)])

    def bind_pairs(self, ids, prop):
        """[(layer id, its prop)] of prop of layer ids[0] on each of layers ids (a filter's: the one at the same place in each chain)."""
        comp = self.open_component()
        if comp is None:
            return []
        c0 = edit.find(comp, ids[0])[1]
        out = []
        for cid in ids:
            mine = components.prop_in(c0, prop, edit.find(comp, cid)[1])
            if mine is not None:
                out.append((cid, mine))
        return out

    def unbind_params(self, binds):
        if self.open_kid():
            self.apply_root("解除參數", edit.unbind_param, self.open_kid(), binds)

    def layer_param_bind(self, pid, prop, ids):
        """設為參數: prop of layers ids set by parameter pid, or ("") by a new one (named now)."""
        kid = self.open_kid()
        comp = self.proj["compounds"].get(kid) if kid else None
        if not components.is_component(comp):
            return
        binds = self.bind_pairs(ids, prop)
        if not binds:
            return
        if pid:
            self.apply_root("設為參數", edit.bind_param, kid, pid, binds)
        else:
            c = edit.find(comp, ids[0])[1]
            label = components.prop_label(c, prop)
            name, ok = QInputDialog.getText(self, tr("新參數"), tr("參數名稱："),
                                            text=label if len(ids) > 1 else f"{clip_name(c)} {label}")
            if not ok:
                return
            made = self.apply_root("新增參數", edit.add_param, kid, components.prop_kind(prop), name, binds)
            pid = made["id"] if made else None
        if pid and components.prop_kind(prop) == "number":
            self.ask_bind_mapping(pid, ids, prop)

    def layer_param_add(self, kind):
        """新增參數: a parameter of the open compound made by hand, of kind (the compound becomes a component if it is not one)."""
        kid = self.open_kid()
        comp = self.proj["compounds"].get(kid) if kid and self.proj else None
        if comp is None:
            return
        name, ok = QInputDialog.getText(self, tr("新參數"), tr("參數名稱："), text=components.KINDS[kind])
        if ok:
            self.apply_root("新增參數", lambda root: edit.add_param(root, kid, kind, name, [], make=True))

    def layer_param_action(self, action, pid):
        """The 參數 list: set a parameter's default, rename, restack or delete it."""
        kid = self.open_kid()
        comp = self.proj["compounds"].get(kid) if kid else None
        p = components.param(comp, pid)
        if p is None:
            return
        if action.startswith("kind:"):
            self.apply_root("改參數種類", edit.set_param_kind, kid, pid, action[5:])
        elif action == "rename":
            name, ok = inplace.ask_name(self, p["name"])
            if ok:
                self.apply_root("重新命名參數", edit.rename_param, kid, pid, name)
        elif action in ("up", "down"):
            self.apply_root("參數順序", edit.move_param, kid, pid, -1 if action == "up" else 1)
        elif action == "delete":
            n = sum(1 for _tl, _p, c in project.compound_uses(self.proj).get(kid) or []
                    if pid in (c.get("params") or {}))
            if n and not questions.question(self, "delete_param", tr("刪除參數"), tr("有 {n} 個片段自己設定了「{name}」，刪除後這些設定會消失。要繼續嗎？").format(n=n, name=p['name'])):
                return
            self.apply_root("刪除參數", edit.delete_param, kid, pid)
        elif action == "default":
            v = components.default(comp, p)
            if p["kind"] == "text":
                v, ok = QInputDialog.getMultiLineText(self, p["name"], tr("預設的文字："), v)
            elif p["kind"] == "color":
                col = pick_color(self, qcolor(assets.hex_of(v)), p["name"])
                v, ok = (rgba(col), True) if col is not None else (None, False)
            elif p["kind"] == "number":
                v, ok = QInputDialog.getDouble(self, p["name"], tr("預設的值："), float(v), -1e9, 1e9, 4)
            elif p["kind"] == "image":
                v, _ = QFileDialog.getOpenFileName(self, p["name"], self.root or "",
                                                   tr("圖片 (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff *.svg)"))
                v, ok = v.replace("\\", "/"), bool(v)
            else:
                v, ok = not v, True
            if ok:
                self.apply_root("參數預設值", edit.set_param_default, kid, pid, v)

    def param_default_dropped(self, pid, path):
        """A picture dropped on a picture parameter in the 參數 list: its new default."""
        kid = self.open_kid()
        if kid and components.param(self.proj["compounds"].get(kid), pid) is not None:
            self.apply_root("參數預設值", edit.set_param_default, kid, pid, path.replace("\\", "/"))

    def media_at(self, gp, kinds):
        """點選來源: what is under global point gp that a picker of kinds ("image", "video",
        "compound") can use - a picture's / video's path (or a compound's id) of a clip on the
        timeline, of 專案素材 or the Library, or of the compound list; None when nothing there."""
        w = QApplication.widgetAt(gp)
        while w is not None:
            if w is self.timeline:
                _row, c, _zone = w._hit(QPointF(w.mapFromGlobal(gp)))
                if c is None:
                    return None
                if c["type"] == "compound" and "compound" in kinds and c.get("compound_id"):
                    return c["compound_id"]
                if c["type"] in kinds and c.get("media") and not c.get("asset"):
                    return c["media"]["path"]
                return None
            if isinstance(w, QAbstractItemView):
                idx = w.indexAt(w.viewport().mapFromGlobal(gp))
                md = w.model().mimeData([idx]) if idx.isValid() else None
                return self._media_of(md, kinds) if md is not None else None
            w = w.parentWidget()
        return None

    def _media_of(self, md, kinds):
        """The first path / compound id of kinds that drag data md carries (as media_at)."""
        if not md.hasFormat(MEDIA_MIME):
            return None
        for iid in bytes(md.data(MEDIA_MIME)).decode("utf-8").split(","):
            if iid.startswith(COMPOUND_PREFIX):
                if "compound" in kinds:
                    return iid[len(COMPOUND_PREFIX):]
                continue
            if iid.startswith("mu"):
                it = self.ulib.find(iid)[1] if self.ulib else None
            else:
                it = next((i for i in library.lib(self.proj)["items"] if i["id"] == iid), None) if self.proj else None
            ext = os.path.splitext((it or {}).get("path") or "")[1].lower()
            kind = "image" if ext in library.IMAGE_EXT else "video" if ext in userlib.VIDEO_EXT else None
            if kind in kinds:
                return it["path"]
        return None

    def dropped_picture(self, md):
        """The picture a drag carries: a picture of the media library or of the user's Library,
        or a picture file from the file manager (the first one); None when it carries none."""
        is_pic = lambda path: bool(path) and os.path.splitext(path)[1].lower() in library.IMAGE_EXT
        if md.hasFormat(MEDIA_MIME):
            for iid in bytes(md.data(MEDIA_MIME)).decode("utf-8").split(","):
                if iid.startswith(assets.TEST_PREFIX):
                    it = self.test_picture(iid)
                elif iid.startswith("mu"):
                    it = self.ulib.find(iid)[1] if self.ulib else None
                else:
                    it = next((i for i in library.lib(self.proj)["items"] if i["id"] == iid), None) if self.proj else None
                if it and is_pic(it.get("path")):
                    return it["path"]
            return None
        return next((path for path in dropped_paths(md) if is_pic(path) and os.path.isfile(path)), None)

    def _update_layers(self):
        """The layer panel in the timeline's place while a static compound is open."""
        static = self.editing_static()
        kid = self.open_kid()
        comp = self.proj["compounds"].get(kid) if kid and self.proj else None
        live = comp is not None and not static               # (a plain compound too: a parameter added there makes it a component)
        self.tl_params.setVisible(live)
        if live:
            self.tl_params.set_component(comp)
        page = self.retouch_open
        self.lower_stack.setCurrentIndex(2 if self.blank_tab else 1 if static and not page else 0)
        (self.layers_dock if page else self.layers_slot).layout().addWidget(self.layers)     # (one list: where the page has it)
        panels = getattr(self, "panels", None)
        if panels is not None:
            panels.set_usable("layers", static and page)
            if not page and not static and "layers" in panels.docks:     # (the 剪輯 page: layers in front would be an empty note; the timeline is what is wanted)
                g = panels.layout.group_of("layers")
                if g is not None and g.front_first()[0] == "layers" and "timeline" in g.front_first() and not panels.docks["timeline"].user_closed:
                    panels.show("timeline", raise_=False)
            if page and static != getattr(self, "_layers_shown", False):       # (a picture opened or left: its layers, or the timeline, to the front)
                self._layers_shown = static
                front = "layers" if static else "timeline"
                if not panels.docks[front].user_closed:
                    panels.show(front)
        self.static_btn.setVisible(bool(comp) and not static and edit.steady(comp))
        if comp:
            self.static_btn.setText(static_label(comp))
        for k in ("split",):
            self.buttons[k].setVisible(not static)
        for w in self.time_tools:                        # (a picture has no time: no 播放, 精度 or 時基 for it)
            w.setVisible(not static)
        for b in self.transport:                        # nothing to play in one picture (the preview's quality stays: it is drawn too)
            b.setVisible(not static)
        if static and self.player.worker.playing:
            self.player.worker.set_playing(False)
        self.preview.accept_media = static              # (the layers of a static compound: groups take drops)
        if static:
            self.layers.set_layers(self.container(), self.timeline.selected_ids, self.timeline.selected_id)

    def restack_layers(self, orders):
        """{group id or "": its layers' ids, top first}: restacked in one edit (those that changed)."""
        def fn(level):
            for parent, ids in orders.items():
                holder = edit.find(level, parent)[1] if parent else level
                if [c["id"] for c in edit.layers(holder)] != ids:
                    edit.set_layer_order(level, ids, parent or None)
        self.apply("圖層順序", fn)

    def layer_thumb(self, c, level):
        """A layer's small picture: the clip alone at the picture's moment (its own start when it
        is not there), on a checkerboard; kept until the clip (or what it shows) changes."""
        cache = self.__dict__.setdefault("_layer_thumbs", {})
        comps = self.proj.get("compounds", {})
        key = json.dumps([unplaced(c), level["width"], level["height"], fonts.map_key()],   # (a compound clip holds
                         sort_keys=True, default=str)                                       # what it shows)
        pix = cache.get(key)
        last = self.__dict__.setdefault("_layer_thumb_last", {})     # layer id -> the picture it last had
        if pix is not None:
            last[c["id"]] = pix
            return pix
        timer = getattr(self, "layer_thumb_timer", None)
        if timer is not None and c["id"] in last and not getattr(self, "_layer_thumbs_now", False):
            # (the layer changed: its picture is drawn - the clip rendered with its effects, the interface waiting - a moment
            #  after the last edit, not inside every one: the old picture stays till then)
            self.__dict__.setdefault("_layer_thumbs_due", set()).add(c["id"])
            timer.start()
            return last[c["id"]]
        from .layers import THUMB_H
        dpr = self.devicePixelRatioF()
        bw, bh = round(THUMB_H * 16 / 9), THUMB_H
        k = min(bw / level["width"], bh / level["height"])
        w, h = max(2, round(level["width"] * k * dpr)), max(2, round(level["height"] * k * dpr))
        at = 0 if c["start_us"] <= 0 < c["start_us"] + c["duration_us"] else c["start_us"]
        view = {"width": level["width"], "height": level["height"], "fps": self.proj["fps"],
                "duration_us": at + 1, "tracks": [{"id": "_", "kind": "video", "clips": [c]}],
                "compounds": comps}
        def job():
            if getattr(self, "_thumb_renderer", None) is None:     # (one for all: its pictures are decoded once)
                self._thumb_renderer = render.Renderer(self._thumb_video)
            try:
                return self._thumb_renderer.render(view, at / US * self.proj["fps"], w, h, alpha=True)
            finally:
                self._thumb_renderer.errors.clear()
        if getattr(self, "_thumb_pool", None) is None:           # (a thread of its own: the filters' OpenGL context made on the UI
            from concurrent.futures.thread import ThreadPoolExecutor   # (the submodule: Python 3.15's package lazily imports it, and the name came out a 'lazy_import' object) thread, beside the preview's, crashed the card's driver when a project opened)
            self._thumb_pool = ThreadPoolExecutor(1, "layer thumbnails")
        try:
            with gpu.ui_lock:
                img = self._thumb_pool.submit(job).result()
        except Exception:
            return None
        out = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
        p = QPainter(out)
        cell = max(2, round(4 * dpr))
        for y in range(0, h, cell):
            for x in range(0, w, cell):
                p.fillRect(x, y, cell, cell, QColor("#3a3a40" if (x // cell + y // cell) % 2 else "#2a2a2f"))
        p.drawImage(0, 0, img)
        p.end()
        pix = QPixmap.fromImage(out)
        pix.setDevicePixelRatio(dpr)
        if len(cache) > 300:
            cache.clear()
        cache[key] = pix
        if len(last) > 2000:
            last.clear()
        last[c["id"]] = pix
        return pix

    def draw_due_layer_thumbs(self):
        """The small pictures of the layers that changed since they were drawn (layer_thumb put them off)."""
        due, self._layer_thumbs_due = getattr(self, "_layer_thumbs_due", set()), set()
        if not due or not self.proj or not self.editing_static():
            return
        self._layer_thumbs_now = True
        try:
            for cid in due:
                self.layers.remake_row(cid)
        finally:
            self._layer_thumbs_now = False

    def layer_action(self, action):
        """The layer panel's buttons."""
        level = self.container()
        ids = [c["id"] for t in project.all_tracks(level["tracks"]) for c in t["clips"]   # (inside groups too)
               if c["id"] in self.timeline.selected_ids]
        if action.startswith("into:"):
            self.move_into_group(ids, action[5:])
        elif action == "flatten":
            self.flatten_booleans([c for c in project.walk_clips(level["tracks"]) if c["id"] in ids and project.is_group(c)
                                   and (c.get("matte") or {}).get("boolean")])
        elif action.startswith("bool:"):
            op = action[5:]
            self.path_boolean(op, next(n for n, o in pentool.OPS if o == op))
        elif action == "text":
            self.do_text()
        elif action == "delete":
            self.do_delete()
        elif action == "group":
            self.make_group(ids)
        elif action == "group_matte":
            self.toggle_group_matte(ids)
        elif action == "group_invert":
            self.toggle_group_matte(ids, "invert")
        elif action == "unique":
            self.make_groups_unique(ids)
        elif action == "copy" and ids:                       # copies right above, at the same moment
            self._select_new(self.apply_root("複製圖層", lambda root: edit.duplicate_moved(
                root, self.container(root), ids, moves={}, own=self.editing_static())))
        elif action in ("up", "down") and ids:
            orders = {}                                       # each layer moves inside its own group
            step = -1 if action == "up" else 1
            for cid in ids:
                parent = edit.layer_parent(level, cid) or ""
                if parent not in orders:
                    holder = edit.find(level, parent)[1] if parent else level
                    orders[parent] = [c["id"] for c in edit.layers(holder)]
            for order in orders.values():
                for cid in [k for k in (order if step < 0 else reversed(order)) if k in ids]:
                    i = order.index(cid)
                    j = i + step
                    if 0 <= j < len(order) and order[j] not in ids:
                        order[i], order[j] = order[j], order[i]
            self.restack_layers(orders)

    def layer_drop(self, idents, paths, above, at=None, group=None):
        """Media dropped on the layer list (or the preview): new layers, `above` layers from the
        top (of the group's layers when group: they go into it), centred at transform position
        at (x, y) when given. They are placed as on the timeline (at the picture's moment, 0) and
        moved there when they come (_place_dropped_layers; files are imported first)."""
        if not self.proj:
            return
        self.layer_drop_at = (above, {c["id"] for c in edit.layers(self.container())}, time.monotonic(), at, group)
        if paths:
            self.drop_files(paths, self.library.current_folder(), ("", 0, False))
            return
        self._place_idents(idents, "", 0)
        self.layer_drop_at = None                        # (placed by now; only imports come later)

    def preview_drop(self, idents, paths, x, y, group):
        """Media dropped on the picture: layers of a static compound, else clips at the playhead
        (as dropped on the timeline there), centred at transform position x, y."""
        if not self.proj:
            return
        if self.editing_static():
            self.layer_drop(idents, paths, 0, (x, y), group or None)
            return
        before = {c["id"] for c in project.walk_clips(self.container()["tracks"])}
        self.centre_drop = (before, (x, y), time.monotonic())
        start = self.edge_us()
        if paths:
            self.drop_files(paths, self.library.current_folder(), ("", start, False))
            return
        self._place_idents(idents, "", start)
        self.centre_drop = None                          # (placed by now; only imports come later)

    def _centre_dropped(self):
        """After an edit: clips that came from a drop on the picture are centred where it was."""
        pend = self.centre_drop
        if not pend or self.editing_static():
            return
        before, (x, y), when = pend
        if time.monotonic() - when > 120:                # (an import that never came)
            self.centre_drop = None
            return
        new = [c for c in project.walk_clips(self.container()["tracks"]) if c["id"] not in before]
        if not new:
            return
        self.centre_drop = None
        for c in new:
            tf = c.get("transform")
            if tf is not None and not curves.is_animated(tf.get("x")) and not curves.is_animated(tf.get("y")):
                tf["x"], tf["y"] = x, y

    def watch_added(self):
        """Clips are about to be added (from a list, by a drop): with 加入片段後播放頭 移到新片段的結尾 (設定 ▸ 使用習慣), the playhead
        goes to the end of the new ones once they are there (after_added) - for files, after they are imported."""
        if habits.state["after_add"] == "end" and self.proj:
            self.added_watch = ({c["id"] for c in project.walk_clips(self.container()["tracks"])}, time.monotonic())

    def after_added(self):
        """After an edit: the end of the clips watch_added waits for, the playhead put there."""
        pend = self.added_watch
        if not pend:
            return
        before, when = pend
        if time.monotonic() - when > 120:                # (an import that never came)
            self.added_watch = None
            return
        level = self.container()
        new = [c for c in project.walk_clips(level["tracks"]) if c["id"] not in before]
        if not new:
            return
        self.added_watch = None
        starts = edit.abs_starts(level)
        end = max(starts.get(c["id"], c["start_us"]) + c["duration_us"] for c in new)
        self.seek_when_loaded = round(end / US * self.fps)      # (the player has the old length until the edit reaches it: on_loaded)
        self.seek(self.seek_when_loaded)

    def _place_idents(self, idents, tid, start):
        """Media / assets / compounds by their drag idents, onto the level at start."""
        media = [i for i in idents if i.startswith("m")]
        if len(media) > 1:
            self.place_media_many(media, tid, start, False)
        else:
            for ident in idents:
                if ident.startswith("cmp:"):
                    self.place_compound(ident[4:], tid, start)
                elif ident.startswith((assets.PREFIX, assets.TEST_PREFIX, "viz:", "scene3d:", textpresets.PREFIX)):
                    self.place_asset(ident, tid, start)
                elif ident.startswith("m"):
                    self.place_media(ident, tid, start)

    def make_groups_unique(self, ids):
        """設為獨立 of the selected groups that share their content with others, one undo step."""
        def fn(root):
            level = self.container(root)
            groups = [c for c in (edit.find(level, i)[1] for i in ids) if project.is_group(c)]
            done = [edit.make_unique(root, level, c["id"]) for c in groups
                    if project.shown_by(root, c["compound_id"]) > 1]
            if groups and not done:
                edit.make_unique(root, level, groups[0]["id"])       # (says why not)
            return done
        self.apply_root("設為獨立", fn)

    def layers_into_group(self, ids, gid, order):
        """Layers dragged into a group in the layer list: moved in, then stacked as dropped."""
        if not self.proj:
            return

        def fn(root):
            level = self.container(root)
            out = edit.move_into_group(root, level, ids, gid)
            g = edit.find(level, gid)[1]
            have = [c["id"] for c in edit.layers(g)]
            want = [i for i in order if i in have]
            if sorted(want) == sorted(have) and want != have:
                edit.set_layer_order(level, want, gid)
            return out
        if self.apply_root("移入群組", fn) is not None:
            self.layers.opened.add(gid)
            self.timeline.open_groups.add(gid)
        self._update_layers()                            # (refused: the list as it was)

    def layers_out_of_group(self, ids, order):
        """Layers dragged out of their groups in the layer list: moved to the level, then stacked as dropped."""
        if not self.proj:
            return

        def fn(root):
            level = self.container(root)
            out = edit.move_out_of_group(root, level, ids)
            have = [c["id"] for c in edit.layers(level)]
            want = [i for i in order if i in have]
            if sorted(want) == sorted(have) and want != have:
                edit.set_layer_order(level, want)
            return out
        self.apply_root("移出群組", fn)
        self._update_layers()                            # (refused: the list as it was)

    def layers_dropped(self, ids, parent, order):
        """Layers dragged in the layer list and dropped where its line showed: into group parent ("": the level), out of
        their own groups as they must to get there, then stacked as order (parent's layers, top first) - one undo step."""
        if not self.proj:
            return
        gid = parent or None

        def fn(root):
            level = self.container(root)
            out = [cid for cid in ids if gid is None and edit.layer_parent(level, cid) is not None]
            if out:
                edit.move_out_of_group(root, level, out)
            need = [cid for cid in ids if gid is not None and edit.layer_parent(level, cid) != gid]
            if need:
                edit.move_into_group(root, level, need, gid)
            holder = edit.find(level, gid)[1] if gid else level
            have = [c["id"] for c in edit.layers(holder)]
            want = [i for i in order if i in have]
            want += [i for i in have if i not in want]
            if want != have:
                edit.set_layer_order(level, want, gid)
            return True
        now = self.container(self.proj)
        was = {cid: edit.layer_parent(now, cid) for cid in ids}
        label = ("移入群組" if gid and any(p != gid for p in was.values()) else
                 "移出群組" if any(p != gid for p in was.values()) else "圖層順序")
        if self.apply_root(label, fn) is not None and gid:
            self.layers.opened.add(gid)
            self.timeline.open_groups.add(gid)
        self._update_layers()                            # (refused: the list as it was)

    def move_into_group(self, ids, gid, track_id=None, start_us=None):
        """移入群組: clips of the open level into one of its groups, one undo step."""
        ids = [i for i in ids if i != gid]
        if not self.proj or not ids:
            return
        if self.apply_root("移入群組", lambda root: edit.move_into_group(
                root, self.container(root), ids, gid, track_id or None, start_us)) is not None:
            self.timeline.open_groups.add(gid)
            self.layers.opened.add(gid)
            self.timeline._layout()
            self.timeline.update()

    def group_drop(self, idents, paths, gid, track_id, start):
        """Media dropped on an open group's lane: placed, then moved into the group there."""
        if not self.proj:
            return
        before = {c["id"] for c in project.walk_clips(self.container()["tracks"])}
        self.group_drop_at = (gid, track_id, start, before, time.monotonic())
        if paths:
            self.drop_files(paths, self.library.current_folder(), ("", start, False))
            return
        self._place_idents(idents, "", start)
        self.group_drop_at = None

    def _place_into_group(self):
        """After an edit: clips that came from a drop on a group's lane go into it."""
        pend = self.group_drop_at
        if not pend:
            return
        gid, tid, start, before, when = pend
        if time.monotonic() - when > 120:
            self.group_drop_at = None
            return
        level = self.container()
        new = [c["id"] for c in project.walk_clips(level["tracks"]) if c["id"] not in before]
        if not new:
            return
        self.group_drop_at = None
        try:                                             # (part of the same undo step)
            edit.move_into_group(self.proj, level, new, gid, tid, start)
        except edit.EditError as exc:
            self.statusBar().showMessage(tr("沒有放進群組：{exc}").format(exc=exc), 5000)
            return
        self.timeline.open_groups.add(gid)

    def _place_dropped_layers(self):
        """After an edit: layers that came from a drop on the layer list go where it was."""
        pend = self.layer_drop_at
        if not pend or not self.editing_static():
            return
        above, before, when, at, group = pend
        if time.monotonic() - when > 120:                # (an import that never came)
            self.layer_drop_at = None
            return
        level = self.container()
        order = [c["id"] for c in edit.layers(level)]
        new = [cid for cid in order if cid not in before]
        if not new:
            return
        self.layer_drop_at = None
        old = [cid for cid in order if cid in before]
        i = min(above, len(old)) if not group else 0
        if order != old[:i] + new + old[i:]:             # (part of the same undo step)
            edit.set_layer_order(level, old[:i] + new + old[i:])
        for cid in new if at else ():                    # dropped on the preview: centred there
            tf = edit.find(level, cid)[1].get("transform")
            if tf is not None and not curves.is_animated(tf.get("x")) and not curves.is_animated(tf.get("y")):
                tf["x"], tf["y"] = at
        if group:                                        # into the group, `above` of its layers from its top
            try:
                edit.move_into_group(self.proj, level, new, group)
            except edit.EditError as exc:
                self.statusBar().showMessage(tr("沒有放進群組：{exc}").format(exc=exc), 5000)
                return
            g = edit.find(level, group)[1]
            inner = [c["id"] for c in edit.layers(g) if c["id"] not in new]
            j = min(above, len(inner))
            edit.set_layer_order(level, inner[:j] + new + inner[j:], group)
            self.layers.opened.add(group)

    def layer_fx_drop(self, payload, cid, above):
        """An effect dropped on the layer list: onto the layer it landed on, or a filter layer
        between layers."""
        if cid:
            self.on_filter_dropped(payload, cid, "", 0)
            return
        top = edit.layers(self.container())[:1]
        if above == 0 and top and top[0]["type"] == "filter":      # on top of a filter layer already: stacked in it
            self.on_filter_dropped(payload, top[0]["id"], "", 0)
            return
        vid = dropped_vfx(payload)
        ref, effect, _src = ("", None, None) if vid else dropped_fx(payload)
        self.layer_drop_at = (above, {c["id"] for c in edit.layers(self.container())}, time.monotonic(), None, None)
        if vid:
            self.add_vfx_filter_clip(vid, "", 0)
        else:
            self.add_filter_clip(ref, "", 0, effect)
        self.layer_drop_at = None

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

    def make_group(self, ids=None):
        """建立群組 (Ctrl+G): the selected picture clips into a new group, opened."""
        ids = ids if ids else sorted(self.timeline.selected_ids)
        if not self.proj or not ids:
            self.statusBar().showMessage(tr("先選取要放進群組的片段"), 3000)
            return
        g = self.apply_root("建立群組", lambda root: edit.make_group(root, self.container(root), ids),
                            select=lambda g: g["id"])
        if g:
            self.timeline.open_groups.add(g["id"])
            self.timeline._layout()
            self.timeline.update()

    def ungroup(self, gid=None):
        """解散群組 (Ctrl+Shift+G): the selected groups' clips back onto the level's tracks (gid:
        the group right-clicked - all the selected ones when it is one of them)."""
        if gid is not None and gid not in self.timeline.selected_ids:
            ids = [gid]
        else:
            ids = [c["id"] for c in self.timeline.selected_clips() if project.is_group(c)]
        if not self.proj or not ids:
            self.statusBar().showMessage(tr("先選取群組"), 3000)
            return
        self._select_new(self.apply_root("解散群組", lambda root: edit.ungroup_many(root, self.container(root), ids)))

    def expand_compound(self, cid=None):
        """展開到時間線 (Alt+Shift+G): what the selected compound clips show, back onto the level's tracks in their place
        (cid: the clip right-clicked - all the selected ones when it is one of them). What they had of their own and could not
        be put into the clips (effects, a mask...) is said in the status bar."""
        if cid is not None and cid not in self.timeline.selected_ids:
            ids = [cid]
        else:
            ids = [c["id"] for c in self.timeline.selected_clips() if c["type"] == "compound" and c.get("compound_id")]
        if not self.proj or not ids:
            self.statusBar().showMessage(tr("先選取複合片段"), 3000)
            return
        done = self.apply_root("展開複合片段到時間線", lambda root: edit.expand_compounds(root, self.container(root), ids))
        if done:
            clips, left, wider = done
            self._select_new(clips)
            say = []
            if left:
                say.append(tr("複合片段自己的這些設定沒有帶出來：{what}").format(what=tr("、").join(left)))
            if wider:
                say.append(tr("裡面的效果片段現在會作用到下面所有的軌道"))
            if say:
                self.statusBar().showMessage(tr("已展開。{notes}").format(notes=tr("；").join(say)), 9000)

    def on_freeze(self, ids, on, t):
        """凍結幀 switched, or its frame chosen (t: clip time, None: keep the one it has)."""
        level = self.container()

        def src(cid):
            c = edit.find(level, cid)[1]
            return None if t is None else project.source_time(dict(c, freeze=None), t)
        srcs = {cid: src(cid) for cid in ids}
        self.apply("凍結幀" if on else "取消凍結幀",
                   lambda lvl: [edit.set_freeze(lvl, cid, on, srcs[cid]) for cid in ids])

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
                                            for cid, vals in moves.items() for k, x in vals.items()])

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

    SHAPE_FAMILIES_NOT = project.BOOLEAN_NOT

    def _outline_of(self, box):
        """(QPainterPath in canvas px, colour #rrggbb[aa]) of a shape clip's or text clip's outline as drawn at the playhead, or None."""
        c = box.clip
        if c.get("asset") and c["asset"].get("family") not in self.SHAPE_FAMILIES_NOT:
            q = assets.at(c["asset"], box.t)
            qp = vector.parse_d(assets.outline_d(q, q["w"], q["h"]))
            qp.translate(-q["w"] / 2, -q["h"] / 2)
            return box.xf().map(qp), q.get("color") or "#ffffff"
        if c["type"] == "text":
            spec = textvars.spec_at(c["text"], box.t, render.TEXT_FIELDS)
            layers = vector.text_layers(spec, box.H)
            if layers:
                col = assets.hex_of(layers[0].fill) if layers[0].fill else "#ffffff"
                return box.xf().map(layers[0].path), col
        return None

    def to_path(self, boxes):
        """轉成路徑: shapes and texts become 路徑 clips (same place in time, mask, effects, blend, opacity), the old ones go."""
        done = 0
        for b in boxes:
            got = self._outline_of(b)
            if got is None:
                continue
            paths = pentool.paths_of_qpath(got[0])
            if not paths:
                continue
            old = b.clip
            keep = {k: copy.deepcopy(old[k]) for k in ("mask", "effects", "start_us", "duration_us") if old.get(k) is not None}
            blend = (old.get("blend"), (old.get("transform") or {}).get("opacity"))
            # (a clip inside a group - a boolean group's operand too - stays in it, where it was among its clips: its outline
            # is in that group's canvas, b being measured there)
            swap = old["id"] if getattr(b, "lifted", False) else None
            self.add_path_clip(paths, "轉成路徑", got[1], remove=[old["id"]], keep=keep, blend=blend, swap=swap)
            done += 1
        if not done:
            self.statusBar().showMessage(tr("轉成路徑：只能轉形狀和文字"), 4000)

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

    def path_boolean(self, op, name):
        """路徑運算 (非破壞性): the selected shapes / texts / boolean groups (two or more) go into a new boolean group, drawn
        as one path - 聯集, 差集 (the lowest one minus the others), 交集 or 排除 - painted as the lowest; they stay as they are
        inside it, so they can still be moved, turned and animated, and a boolean group among them is combined as the one
        path it draws (nested: a boolean of booleans). One boolean group selected alone changes its operation instead.
        轉成路徑 makes it a path of its own (to_path)."""
        done = [c for c in self.selected_clips_of(lambda c: project.is_group(c) and (c.get("matte") or {}).get("boolean"))]
        if len(done) == 1 and len(self.timeline.selected_ids) == 1:
            self.apply("路徑運算：{name}".format(name=name), lambda lvl: [edit.set_group_boolean(lvl, g["id"], op) for g in done])
            return
        picked = self.selected_clips_of(project.boolean_operand)
        inside = {k["id"] for c in picked if project.is_group(c) for k in project.walk_clips(c["tracks"])}
        ids = [c["id"] for c in picked if c["id"] not in inside]     # (an operand of a boolean group picked with it: the group)
        if len(ids) < 2:
            self.statusBar().showMessage(tr("路徑運算：先選兩個以上的形狀、文字或布林群組（Shift+點）"), 5000)
            return

        def fn(root):
            level = self.container(root)
            g = edit.make_group(root, level, ids)
            edit.set_group_boolean(level, g["id"], op)
            g["name"] = tr("路徑運算：{name}").format(name=tr(name))
            return g
        g = self.apply_root("路徑運算：{name}".format(name=name), fn, select=lambda g: g["id"])
        if g:
            self.timeline.open_groups.add(g["id"])
            self.timeline._layout()
            self.timeline.update()

    def flatten_booleans(self, groups):
        """轉成路徑 of boolean groups: each becomes a 路徑 clip of what it draws now (same place in time, mask, effects, blend,
        opacity), the group and its shapes go."""
        W, H = self.level_size()
        fps = self.proj["fps"]
        done = 0
        for g in groups:
            t = min(max(self.edge_us() - g["start_us"], 0), g["duration_us"])
            got = render.boolean_path(render.group_content(g, W, H), project.source_time(g, t), W, H, fps)
            if not got:
                continue
            world = render.clip_world(g, t, W, H)
            paths = pentool.paths_of_qpath(world.map(got[0].translated(-W / 2, -H / 2)))
            if not paths:
                continue
            keep = {k: copy.deepcopy(g[k]) for k in ("mask", "effects", "start_us", "duration_us") if g.get(k) is not None}
            self.add_path_clip(paths, "轉成路徑", got[1], remove=[g["id"]], keep=keep,
                               blend=(g.get("blend"), (g.get("transform") or {}).get("opacity")))
            done += 1
        if not done:
            self.statusBar().showMessage(tr("轉成路徑：這個布林群組現在沒有東西"), 4000)

    def mask_by_shape(self):
        """選取一個內建形狀或鋼筆路徑，再加選要被切的片段：它們用那個形狀當遮罩（形狀本身只當遮罩、不畫出來；它的軌道不變）。"""
        tl = self.timeline
        if not self.proj or not tl.selected_ids:
            return
        clips = {c["id"]: c for c in project.walk_clips(self.container()["tracks"]) if c["id"] in tl.selected_ids}
        shapes = [c for c in clips.values() if c.get("asset") and c["asset"].get("family") not in ("solid", "gradient", "empty", "grid")]
        shape = next((c for c in shapes if c["asset"].get("family") == "path"), shapes[0] if shapes else None)
        others = [i for i in clips if shape is None or i != shape["id"]]
        if shape is None or not others:
            self.statusBar().showMessage(tr("先選一個形狀或鋼筆路徑，再加選要被它切的片段（Ctrl+點）"), 5000)
            return
        size = self.level_size()
        self.apply("用路徑當遮罩", lambda lvl: edit.mask_by_shape(lvl, shape["id"], others, size))

    def cut_by_shapes(self):
        """用形狀切開: the one selected clip that is not a shape, cut into a piece for each selected shape (edit.cut_by_shapes)."""
        tl = self.timeline
        if not self.proj or not tl.selected_ids:
            return
        clips = [c for c in project.walk_clips(self.container()["tracks"]) if c["id"] in tl.selected_ids]
        shapes = [c for c in clips if c.get("asset") and c["asset"].get("family") not in ("solid", "gradient", "empty", "grid")]
        others = [c for c in clips if c not in shapes]
        if not shapes or len(others) != 1:
            self.statusBar().showMessage(tr("選一個要切的片段，再加選幾個形狀或鋼筆路徑（Ctrl+點）：每個形狀切出一片"), 5000)
            return
        size = self.level_size()
        self.apply("用形狀切開", lambda lvl: edit.cut_by_shapes(lvl, others[0]["id"], [c["id"] for c in shapes], size))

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
            self.move_into_group(sel if cid in sel else [cid], action[5:])
            return
        if action.startswith("audio_stream:"):              # 音軌 (the selection's sound clips, or the clip)
            sel = [c["id"] for c in self.timeline.selected_clips() if c["type"] in ("audio", "video")]
            self.apply_each("音軌", edit.set_audio_stream, sel if cid in sel else [cid], int(action[13:]))
            return
        if action == "relink":
            self.relink_media(clip=cid)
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
        elif action == "group_matte":
            self.toggle_group_matte([cid])
        elif action == "group_anchor":
            self.toggle_group_anchor([cid])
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

    # -- media library ----------------------------------------------------------------------------
    def import_media(self, folder):
        if not self.ensure_project():
            return
        files, _ = QFileDialog.getOpenFileNames(self, tr("匯入素材"), "",
                                                "Media (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.svg *.mp4 *.mov *.mkv "
                                                "*.avi *.webm *.mp3 *.wav *.m4a *.aac *.flac *.ogg *.obj *.gltf *.glb" + (" *.kdesign" if features.has_design() else "") + ");;All files (*)")
        designs = [f for f in files if features.has_design() and kdesign.is_file(f)]
        if designs:
            self.design_links().import_files(designs)
            files = [f for f in files if f not in designs]
        chosen = [f for f in files if models.is_model(f)]
        if chosen:
            self.import_models(chosen, None, self.edge_us())
        files = [f for f in files if f not in chosen]
        if files:
            self.import_files(files, folder)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            e.acceptProposedAction()
            self.drop_files(paths, self.library.current_folder())

    def drop_files(self, paths, folder, place=None):
        """Files (or folders of them) dragged in: they join the media library where they are,
        and the timeline too when dropped there
        (place = (track id, start us, across): stacked, or one after another with Alt)."""
        if place is not None:
            self.watch_added()
        designs = [p for p in paths if features.has_design() and kdesign.is_file(p) and os.path.isfile(p)]
        if designs:                                   # KiaseDesign files: their artboards as linked static compounds
            self.design_links().import_files(designs, place)
            paths = [p for p in paths if p not in designs]
            if not paths:
                return
        saved = [p for p in paths if p.lower().endswith(userlib.COMPOUND_EXT) and os.path.isfile(p)]
        for p in saved if place is not None else ():    # compounds saved in a Library: onto the timeline
            self.place_library_compound(p, place[0], place[1])
        found = [p for p in paths if models.is_model(p) and os.path.isfile(p)]
        if found:                                     # 3D models: onto the timeline, where dropped or at the playhead
            self.import_models(found, *(place[:2] if place is not None else (None, self.edge_us())))
        files = library.media_files(paths)
        if not files and found:
            return
        if not files:
            if not saved:
                self.statusBar().showMessage(tr("沒有可以匯入的圖片、影片或音訊檔案"), 4000)
            return
        mine = [f for f in files if library.in_user_library(f)]      # in the Library: used where they are
        if mine:
            self.ul_use_files(mine, place)
            files = [f for f in files if f not in mine]
            if not files:
                return
            if place is not None:
                place = None                  # (the rest only joins the project's media library)
        self.import_files(files, folder, place)

    def import_files(self, files, folder, place=None, label=None):
        """Add the files to the library (in `folder`) where they are, without copying them (the
        library's copy button does that later) and, with place, to the timeline."""
        if not self.ensure_project():
            return
        root = self.root
        self.statusBar().showMessage(tr("匯入 {n} 個檔案…").format(n=len(files)))
        job = object()
        self.status.task(job, tr("匯入中"), 0.0)

        raws = {}                                      # developed picture -> its RAW file and settings (raw.py)

        def work(progress):                            # probing reads the files: off the UI thread
            from .. import raw
            probes, bad = {}, []
            raw_files = [f for f in files if raw.is_raw(f)]
            others = [f for f in files if not raw.is_raw(f)]
            for i, f in enumerate(others):
                try:
                    probes[library.norm(f)] = library.probe(f)
                except Exception:
                    bad.append(os.path.basename(f))
                progress((i + 1) / len(files))
            if raw_files:                              # (RAW photos: developed into the project's RAW/, a few at once - that picture imported)
                done = len(others)
                made = raw.write_many([(f, raw.DEFAULT) for f in raw_files], root or self.cache_dir(),
                                      lambda p: progress((done + p * len(raw_files)) / len(files)))
                for f, m in zip(raw_files, made):
                    if isinstance(m, dict):
                        probes[library.norm(m["path"])] = {"kind": "image", "width": m["width"], "height": m["height"]}
                        raws[library.norm(m["path"])] = m["raw"]
                    else:
                        bad.append(os.path.basename(f))
            return probes, bad

        def add_and_place(proj, ids):
            track_id, start, across = place
            return library.place_items(self.container(proj), [library.item(proj, iid) for iid in ids],
                                       track_id or None, start, across)

        def done(result):
            self.status.task_done(job)
            probes, bad = result
            if self.root != root:
                return
            before = {id(it) for it in library.lib(self.proj)["items"]}
            items = library.add_files(self.proj, list(probes), folder, probes, reuse=True)
            for it in items:
                if library.norm(it["path"]) in raws and not it.get("raw"):
                    it["raw"] = raws[library.norm(it["path"])]
                    it["name"] = os.path.basename(it["raw"]["source"])
            had = sum(1 for it in dict((id(i), i) for i in items).values() if id(it) in before)
            self.dirty = True
            self.fs_epoch += 1
            self.refresh_library()
            self.request_sync(300)                     # files already in Media go to their own folder
            self.panels.show("library")
            if items and place is not None:
                self._select_new(self.apply_root(label or "匯入素材並加入時間軸", add_and_place, [it["id"] for it in items],
                                                 select=lambda cs: cs[-1]["id"]))
            elif items:
                new = len({id(i) for i in items}) - had
                self.statusBar().showMessage(tr("已匯入 {new} 個素材").format(new=new) + (tr("（{had} 個已經在素材庫裡，沒有重複加入）").format(had=had) if had else ""),
                                             5000)
            if bad:
                from .. import raw
                why = "\n\n" + raw.missing_text() if not raw.available() and any(raw.is_raw(f) for f in bad) else ""
                QMessageBox.warning(self, tr("部分檔案無法匯入"), tr("讀不到：\n") + "\n".join(bad) + why)

        def failed(m):
            self.status.task_done(job)
            QMessageBox.critical(self, tr("匯入失敗"), m)

        def progressed(p):
            if job in self.status.tasks:                 # (a late one, after the end, would stay for good)
                self.status.task(job, tr("匯入中"), p)
            self.statusBar().showMessage(tr("匯入中… {v}%").format(v=int(p * 100)))

        self.run_task(work, done, failed, progressed)

    def library_do(self, label, fn):
        """A file operation on Media: it is done on the disk at once (not part of undo); clips,
        the undo history and the library follow the files."""
        if not self.proj or not self.root:
            if self.proj:
                self.statusBar().showMessage(tr("先儲存專案（Ctrl+S），才有專案資料夾可以放素材"), 6000)
            return False, None
        try:
            result = fn()
        except (edit.EditError, OSError, shutil.Error) as exc:
            QMessageBox.warning(self, label, str(exc))
            return False, None
        finally:
            self.fs_epoch += 1
            self.refresh_library()
            self.watch_media()
        return True, result

    def new_folder(self, parent):
        if not self.ensure_project():
            return
        name, ok = QInputDialog.getText(self, tr("新資料夾"), tr("名稱"), text=tr("新資料夾"))
        if ok:
            self.library_do("新資料夾", lambda: library.make_folder(self.proj, self.root, name, parent))

    def rename_library(self, ident):
        target = library.folder(self.proj, ident) if ident.startswith("f") else library.item(self.proj, ident)
        name, ok = inplace.ask_name(self, target["name"])
        if ok:
            _ok, pairs = self.library_do("重新命名", lambda: library.rename_on_disk(self.proj, self.root, ident, name))
            if pairs:
                self.paths_changed(pairs, "重新命名素材")

    def move_library(self, ident, to_folder):
        _ok, pairs = self.library_do("移動素材", lambda: library.move_on_disk(self.proj, self.root, ident, to_folder))
        if pairs:
            self.paths_changed(pairs, "移動素材")

    def trash(self, path):
        if QFile.moveToTrash(path):
            return
        if QMessageBox.question(self, tr("無法移到資源回收筒"), tr("{v}\n要直接永久刪除嗎？").format(v=os.path.basename(path))) != QMessageBox.Yes:
            raise OSError(tr("已取消"))
        shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)

    def library_link_only(self, idents):
        """Whether taking these library entries out deletes no file (all of them are links to files elsewhere)."""
        if self.proj and not self.root:
            return bool(idents)                          # (no project folder yet: nothing is in Media, all of it are links)
        return bool(self.proj and self.root and idents) and all(library.link_only(self.proj, self.root, i) for i in idents)

    def delete_library(self, idents):
        folders = any(i.startswith("f") for i in idents)
        links = sum(1 for i in idents if library.link_only(self.proj, self.root, i)) if self.root else len(idents)
        link_only = links == len(idents)
        what = tr("資料夾和裡面所有的檔案") if folders else tr("素材檔案")
        gone = set()
        for ident in idents:
            if ident.startswith("f"):
                gone |= {it["path"] for it in library.lib(self.proj)["items"] if it.get("folder") in library.descendants(self.proj, ident)}
            else:
                gone.add(library.item(self.proj, ident)["path"])
        used = sum(1 for c in project.all_clips(self.proj) if c.get("media") and c["media"]["path"] in gone)
        if used:
            note = (tr("\n\n時間軸上有 {used} 個片段用到，移除後它們會找不到素材。") if link_only
                    else tr("\n\n時間軸上有 {used} 個片段用到，刪除後它們會找不到素材。")).format(used=used)
        else:
            note = ""
        if link_only:
            text = tr("要移除這個素材嗎？") if len(idents) == 1 else tr("要移除這 {n} 個素材嗎？").format(n=len(idents))
            ask = tr("{text}只會從專案移除，原檔案不會被刪除。{note}").format(text=text, note=note)
        else:
            text = tr("要刪除這個{what}嗎？").format(what=what) if len(idents) == 1 else tr("要刪除這 {n} 個項目（{what}）嗎？").format(n=len(idents), what=what)
            mixed = tr("\n其中 {n} 個只是連到別處的檔案，只會移除連結。").format(n=links) if links else ""
            ask = tr("{text}它們會被移到資源回收筒。{mixed}{note}").format(text=text, mixed=mixed, note=note)
        if questions.question(self, "remove_media" if link_only else "delete_media", tr("移除") if link_only else tr("刪除"), ask):
            def run():
                for ident in idents:
                    if self.root:
                        library.delete_on_disk(self.proj, self.root, ident, self.trash)
                    elif any(i["id"] == ident for i in library.lib(self.proj)["items"] + library.lib(self.proj)["folders"]):
                        library.unlink(self.proj, ident)
            if self.root:
                ok, _ = self.library_do("移除" if link_only else "刪除", run)
            else:
                run()
                self.refresh_library()
                ok = True
            if ok:
                self.after_edit("移除素材" if link_only else "刪除素材")
                self.request_sync(300)

    def place_library_compound(self, path, track_id, start_us):
        """A compound saved in the Library: into the project (once per version of the file) and
        onto the open level, as a compound clip."""
        try:
            pack = userlib.load_compound(path)
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(tr("讀不到複合片段：{exc}").format(exc=exc), 5000)
            return

        def fn(root):
            return edit.place_library_compound(root, self.container(root), pack, track_id or None, start_us, self.asset_media_dir())
        self.apply_root("加入複合片段", fn, select=lambda c: c["id"])

    def save_compound_to_library(self, kid, folder=None, clip=None):
        """存到 Library: compound kid (with what it shows) as a file in the Library's 複合片段,
        to use in any project. clip: the clip it was saved from (a 3D 場景's camera is that clip's)."""
        if not self.proj or not self.ulib or kid not in self.proj.get("compounds", {}):
            return
        comp = self.proj["compounds"][kid]
        name, ok = QInputDialog.getText(self, tr("存到 Library"), tr("名稱"), text=comp.get("name") or tr("複合片段"))
        if not ok or not name.strip():
            return
        base = library.folder_dir(self.ulib.proj("compounds"), self.ulib.mirror("compounds"), folder)
        try:
            userlib.save_compound(self.ulib.root, base, name.strip(), self.proj, kid, clip)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("存到 Library"), str(exc))
            return
        self.ul_epoch += 1
        self.request_ul_sync(0)
        self.show_library_category("compounds")
        self.statusBar().showMessage(tr("已存到 Library > 複合片段：{v}").format(v=name.strip()), 4000)

    def save_selected_compound(self, folder):
        """The Library's 存選取的複合片段: the compound the selected compound clip shows."""
        c = next((k for k in self.timeline.selected_clips_primary_first() if k.get("type") == "compound" and k.get("compound_id")), None)
        if c is None:
            self.statusBar().showMessage(tr("先在時間軸選一個複合片段（或在「複合片段」分頁按右鍵 > 存到 Library）"), 5000)
            return
        self.save_compound_to_library(c["compound_id"], folder, c)

    @_adds_clips
    def place_compound(self, kid, track_id, start_us):
        if not self.proj:
            return
        self.apply_root("加入複合片段",
                        lambda root: edit.place_compound(root, self.container(root), kid, track_id or None, start_us),
                        select=lambda c: c["id"])

    def new_compound_folder(self, parent):
        if not self.proj:
            return
        name, ok = QInputDialog.getText(self, tr("新資料夾"), tr("名稱"), text=tr("新資料夾"))
        if ok:
            self.apply_root("新資料夾", edit.add_compound_folder, name, parent)

    def move_compound_item(self, ident, folder):
        self.apply_root("移到資料夾", edit.move_to_compound_folder, ident, folder)

    def rename_compound(self, kid):
        if self.is_fit(kid):                                        # (its tab shows the name being typed)
            self.timeline_do("rename", kid)
            return
        if kid.startswith("cf"):
            name, ok = inplace.ask_name(self, edit.compound_folder(self.proj, kid)["name"])
            if ok:
                self.apply_root("重新命名資料夾", edit.rename_compound_folder, kid, name)
            return
        comp = self.proj["compounds"][kid]
        name, ok = inplace.ask_name(self, comp.get("name") or "")
        if ok:
            self.apply_root("重新命名複合片段", edit.rename_compound, kid, name)

    @_adds_clips
    def place_media(self, item_id, track_id, start_us):
        if not self.proj:
            return
        if item_id.startswith("mu"):                         # an item of the user's Library
            key, it = self.ulib.find(item_id)
            if it is None:
                return
            if key == "filters":
                self.add_filter_clip(it["path"], track_id, start_us)
            elif key == "textstyles":
                self.apply_text_style(it["path"])
            elif key == "compounds":
                self.place_library_compound(it["path"], track_id, start_us)
            elif key == "presets":
                self.use_effect_preset(it["path"], track_id, start_us)
            elif key == "soundpresets":
                self.use_sound_preset(it["path"], track_id, start_us)
            elif key == "shapes":
                self.place_library_shape(it["path"], track_id, start_us)
            else:
                self.apply_root("加入素材", lambda root: library.place_item(
                    self.container(root), it, track_id or None, start_us), select=lambda c: c["id"])
            return
        self.apply_root("加入素材",
                        lambda root: library.place(self.container(root), root, item_id, track_id or None, start_us),
                        select=lambda c: c["id"])

    @_adds_clips
    def place_media_many(self, item_ids, track_id, start_us, across):
        """Several media items dragged together: stacked on tracks of their own, or (Alt,
        across) one after another; one undo step, and they end up selected."""
        if not self.proj:
            return
        items = []
        for iid in item_ids:
            if iid.startswith("mu"):                         # the user's Library: media only
                key, it = self.ulib.find(iid)
                if it is not None and key not in ("filters", "textstyles", "compounds", "presets", "soundpresets", "shapes"):
                    items.append(it)
            else:
                it = next((i for i in library.lib(self.proj)["items"] if i["id"] == iid), None)
                if it is not None:
                    items.append(it)
        if not items:
            return
        self._select_new(self.apply_root("加入素材", lambda root: library.place_items(
            self.container(root), items, track_id or None, start_us, across), select=lambda cs: cs[-1]["id"]))

    def asset_media_dir(self):
        """Where the files of built-in assets are drawn: the Media folder, or for a project not saved yet (no
        folder) the project's cache - the first 儲存 copies them into Media with the other outside files."""
        if self.root:
            return workspace.media_dir(self.root)
        return os.path.join(self.cache_dir(), "media")

    def store_asset(self, params):
        """Draw built-in asset parameters (assets.py) into the project's Media/.內建素材;
        the file's path, or None after telling the user why not."""
        try:
            return assets.store(self.asset_media_dir(), params)
        except OSError as exc:
            QMessageBox.critical(self, tr("無法建立素材"), str(exc))
            return None

    def test_picture(self, ident):
        """The picture item of a 測試用圖片 ident, its file copied into the project; None when
        there is nothing to make."""
        name = ident[len(assets.TEST_PREFIX):]
        if name not in assets.TEST_PICTURES or not self.ensure_project():
            return None
        try:
            return assets.test_item(self.asset_media_dir(), name)
        except OSError as exc:
            QMessageBox.critical(self, tr("無法建立素材"), str(exc))
            return None

    def viz_media(self):
        """The (empty) picture an Audio Visualizer clip stands on, in Media/.內建素材."""
        return assets.viz_file(self.asset_media_dir())

    def add_visualizer(self, kind, track_id=None, start_us=None):
        """新增 Audio Visualizer: at start_us (the playhead), on track_id when it has room, listening to the first
        track with sound (else nothing yet: 屬性 chooses)."""
        if not self.ensure_project():
            return
        level = self.container()
        track = next((t for t in level["tracks"] if self.sound_track(t)), None)
        start = round(self.edge_us() if start_us is None else start_us)
        if track is not None:
            source = {"type": "track", "id": track["id"]}
            dur = max(US, project.end_us([track]) - start) if project.end_us([track]) > start else 5 * US
        else:                                           # (no sound yet: the source is chosen in 屬性 afterwards)
            source, dur = {"type": "track", "id": ""}, 10 * US
        media = self.viz_media()
        w, h = level.get("width") or self.proj["width"], level.get("height") or self.proj["height"]
        self.apply("新增 Audio Visualizer", lambda lvl: edit.add_visualizer(lvl, kind, source, media, start, dur, w, h, track_id or None),
                   select=lambda c: c["id"])

    @staticmethod
    def sound_track(t):
        """Whether a track has something a visualizer can listen to."""
        return any(c["type"] in ("audio", "video") and c.get("media") or project.is_group(c) or c["type"] == "compound"
                   for c in t["clips"])

    def new_asset(self, ident):
        """(parameters, file path) of a new clip of the 內建素材 preset ident, sized for the
        open level's canvas; None when there is nothing to make."""
        got = assets.parse(ident)
        if got is None or not self.ensure_project():
            return None
        level = self.container()
        params = assets.make(*got, level.get("width") or self.proj["width"],
                             level.get("height") or self.proj["height"])
        path = self.store_asset(params)
        return (params, path) if path else None

    @_adds_clips
    def place_asset(self, ident, track_id, start_us):
        if ident.startswith(textpresets.PREFIX):           # a text preset of the 內建素材 tab: a new text clip with those looks
            style = textpresets.fields(ident)
            if style is not None and self.ensure_project():
                self.apply("加入文字", lambda lvl: edit.add_text(lvl, round(start_us), track_id=track_id or None, style=style),
                           select=lambda c: c["id"])
            return
        if ident == "scene3d:camera":                      # 相機: an object of a 3D 場景 that the scene is seen with
            if self.ensure_project():
                made = self.new_asset(assets.ident("empty.small", *self.assets.colors))
                if made is not None:
                    params, path = made
                    self.apply("加入相機", lambda lvl: edit.new_camera(lvl, params, path, round(start_us), track_id or None),
                               select=lambda c: c["id"])
            return
        if ident[8:] in lights.KINDS and ident.startswith("scene3d:"):    # 燈光: an object of a 3D 場景 that lights its solids
            if self.ensure_project():
                made = self.new_asset(assets.ident("empty.small", *self.assets.colors))
                if made is not None:
                    params, path = made
                    kind = ident[8:]
                    self.apply(tr("加入{name}").format(name=tr(lights.KINDS[kind], "inspector")), lambda lvl: edit.new_light(lvl, kind, params, path, round(start_us), track_id or None),
                               select=lambda c: c["id"])
                    if not camera.on(self.view().get("camera")) and not camera.has_clips(self.view()["tracks"]):
                        self.statusBar().showMessage(tr("燈光在 3D 場景裡才有作用：先放一台相機，或進入一個 3D 場景"), 5000)
            return
        if ident == "scene3d:model":                       # 匯入模型: an OBJ or glTF file made an object of a 3D 場景
            if self.ensure_project():
                files, _ = QFileDialog.getOpenFileNames(self, tr("匯入 3D 模型"), self.root or "",
                                                        tr("3D 模型 (*.obj *.gltf *.glb);;All files (*)"))
                if files:
                    self.import_models(files, track_id, start_us)
            return
        if ident[8:] in mesh.PRIMITIVES and ident.startswith("scene3d:"):    # 基礎物件: a basic solid of a 3D 場景
            if self.ensure_project():
                made = self.new_asset(assets.ident("empty.small", *self.assets.colors))
                if made is not None:
                    params, path = made
                    kind, color = ident[8:], self.assets.colors[0]
                    self.apply(tr("加入{name}").format(name=tr(mesh.PRIMITIVES[kind][0], "asset")),
                               lambda lvl: edit.new_primitive(lvl, kind, params, path, round(start_us), track_id or None, color),
                               select=lambda c: c["id"])
                    if not camera.on(self.view().get("camera")) and not camera.has_clips(self.view()["tracks"]):
                        self.statusBar().showMessage(tr("基礎物件在 3D 場景裡才看得到：先放一台相機，或進入一個 3D 場景"), 5000)
            return
        if ident.startswith("scene3d:"):                   # 3D 場景: a compound with a camera, entered to put clips in it
            if self.ensure_project():
                self.apply_root("加入 3D 場景", lambda root: edit.new_scene(root, self.container(root), round(start_us), track_id or None),
                                select=lambda c: c["id"])
            return
        if ident.startswith("viz:"):                       # an Audio Visualizer of the 內建素材 tab
            self.add_visualizer(ident[4:], track_id, start_us)
            return
        if ident.startswith(assets.TEST_PREFIX):
            it = self.test_picture(ident)
            if it is not None:
                self.apply("加入內建素材", lambda lvl: library.place_item(lvl, it, track_id or None, start_us), select=lambda c: c["id"])
            return
        made = self.new_asset(ident)
        if made is None:
            return
        params, path = made

        def fn(level):
            c = library.place_item(level, assets.item(params, path), track_id or None, start_us)
            c["asset"] = params
            return c
        self.apply("加入內建素材", fn, select=lambda c: c["id"])

    def import_models(self, files, track_id, start_us):
        """OBJ / glTF files: each is kept in the project as one .kmodel file (models.convert: its textures in it) and put on the
        timeline at start_us."""
        if not self.ensure_project():
            return
        made = self.new_asset(assets.ident("empty.small", *self.assets.colors))
        if made is None:
            return
        params, path = made
        root, folder = self.root, os.path.join(self.asset_media_dir(), assets.MODEL_FOLDER)
        self.statusBar().showMessage(tr("讀取 {n} 個模型…").format(n=len(files)))
        job = object()
        self.status.task(job, tr("讀取模型"), 0.0)

        def work(progress):                            # reading a big model takes a while: off the UI thread
            good, bad = [], []
            for i, f in enumerate(files):
                try:
                    kept, size = models.convert(f, folder)
                    good.append((os.path.splitext(os.path.basename(f))[0], kept, size))
                except (models.ModelError, OSError, MemoryError) as exc:
                    bad.append(tr("{v}：{exc}").format(v=os.path.basename(f), exc=exc))
                progress((i + 1) / len(files))
            return good, bad

        def done(result):
            self.status.task_done(job)
            good, bad = result
            if self.root != root:
                return

            def add(lvl):
                return [edit.new_model(lvl, params, path, kept, size, round(start_us), track_id or None, name)
                        for name, kept, size in good]
            if good:
                self.apply("匯入模型", add, select=lambda cs: cs[-1]["id"])
                if not camera.on(self.view().get("camera")) and not camera.has_clips(self.view()["tracks"]):
                    self.statusBar().showMessage(tr("模型在 3D 場景裡才看得到：先放一台相機，或進入一個 3D 場景"), 5000)
                else:
                    self.statusBar().showMessage(tr("已匯入 {n} 個模型").format(n=len(good)), 3000)
            if bad:
                QMessageBox.warning(self, tr("模型無法匯入"), "\n".join(bad))

        def failed(m):
            self.status.task_done(job)
            QMessageBox.critical(self, tr("匯入失敗"), m)

        def progressed(p):
            if job in self.status.tasks:
                self.status.task(job, tr("讀取模型"), p)
            self.statusBar().showMessage(tr("讀取模型… {v}%").format(v=int(p * 100)))

        self.run_task(work, done, failed, progressed)

    def replace_source(self, ident, cid):
        """Media dropped on a clip with Alt held: the clip shows (or plays) it instead, keeping
        its place, length, look and keyframes. Dropped on one of several selected clips, every
        selected clip that can take it does (批量替換), in one undo step."""
        if not self.proj:
            return
        picture = True
        if ident.startswith(("viz:", textpresets.PREFIX)):
            self.statusBar().showMessage(tr("Audio Visualizer 和文字不能用來替換素材"), 4000)
            return
        if ident.startswith(assets.PREFIX):
            made = self.new_asset(ident)
            if made is None:
                return
            params, path = made
            one = lambda root, level, k: edit.replace_media(level, k, assets.item(params, path), params)
        elif ident.startswith(assets.TEST_PREFIX):
            it = self.test_picture(ident)
            if it is None:
                return
            one = lambda root, level, k: edit.replace_media(level, k, dict(it))
        elif ident.startswith("cmp:"):
            one = lambda root, level, k: edit.replace_with_compound(root, level, k, ident[4:])
        else:
            if ident.startswith("mu"):                     # an item of the user's Library
                key, it = self.ulib.find(ident)
                if it is None or key not in ("videos", "images", "sounds", "compounds"):
                    self.statusBar().showMessage(tr("替換素材：只能換成圖片、影片、聲音或複合片段"), 4000)
                    return
            else:
                key = None
                try:
                    it = library.item(self.proj, ident)
                except edit.EditError:
                    return
            if key == "compounds":                         # a compound kept in the Library
                try:
                    pack = userlib.load_compound(it["path"])
                except (OSError, ValueError) as exc:
                    self.statusBar().showMessage(tr("讀不到複合片段：{exc}").format(exc=exc), 5000)
                    return

                def one(root, level, k):
                    kid = edit.add_library_compound(root, pack)
                    assets.restore(project.walk_clips(root["compounds"][kid]["tracks"]), self.asset_media_dir())
                    return edit.replace_with_compound(root, level, k, kid)
            else:
                picture = it["kind"] != "audio"
                one = lambda root, level, k: edit.replace_media(level, k, dict(it))
        targets = self.replace_targets(cid, picture)

        def fn(root):
            level = self.container(root)
            return [one(root, level, k) for k in targets]
        if len(targets) == 1:
            self.apply_root("替換素材", fn, select=lambda cs: cs[0]["id"])
        else:                                            # (the selection stays as it was)
            self.apply_root(tr("替換素材（{n} 個）").format(n=len(targets)), fn)

    def replace_targets(self, cid, picture):
        """The clips a source dropped on clip cid replaces: cid, and when it is selected, the
        other selected clips that can take it (pictures, videos and compounds for a picture,
        sounds for a sound) - cid first."""
        if cid not in self.timeline.selected_ids:
            return [cid]
        ok = edit.REPLACEABLE if picture else ("audio",)
        return [cid] + [c["id"] for c in self.timeline.selected_clips_primary_first()
                        if c["id"] != cid and c["type"] in ok]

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
    def on_transition_dropped(self, ref, cid):
        """A transition of the Library dropped on the junction clip cid starts at."""
        look = self.transition_look() if isinstance(ref, str) and ref.startswith(transitions.BUILTIN) else None
        if isinstance(ref, str) and ref.startswith("lib:"):                 # 我的 Library: into the project first (once per file)
            pack = self.library_pack(ref)
            if pack is None:
                return
            done = self.apply("加入轉場", lambda lvl: edit.add_transition(lvl, cid, edit.add_library_compound(edit._root(lvl), pack)))
            if done is not None:
                self.timeline.pick_transition(cid)
            return
        if self.apply("加入轉場", edit.add_transition, cid, ref, None, "center", look) is not None:
            self.timeline.pick_transition(cid)

    def transition_look(self):
        """{"a", "b": picture item}: KiaseCut's own A and B pictures (images/transition-*.png) in the project's Media, what a
        transition put into the project shows on its placeholders while it is edited; None when they cannot be copied."""
        try:
            return {w: assets.transition_item(self.asset_media_dir(), w) for w in ("a", "b")}
        except OSError:
            return None

    def new_transition(self):
        """轉場 ▸ 本專案 ▸ 新增轉場: a blank transition, opened in a tab of its own to be made."""
        if not self.proj:
            return
        kid = self.apply_root("新增轉場", edit.new_transition, None, self.transition_look())
        if kid:
            self.open_in_tab(kid)

    def edit_transition(self, ref):
        """Open a transition in a tab of its own: the project's compound of it (a built-in is put into the project first)."""
        if not self.proj:
            return
        kid = ref
        if isinstance(ref, str) and ref.startswith("lib:"):
            pack = self.library_pack(ref)
            if pack is None:
                return
            kid = self.apply_root("加入轉場", edit.add_library_compound, pack)
        elif isinstance(ref, str) and ref.startswith(transitions.BUILTIN):
            kid = "tx_" + ref[len(transitions.BUILTIN):]
            if not transitions.is_transition(self.proj.get("compounds", {}).get(kid)):
                look = self.transition_look()
                kid = self.apply_root("加入轉場", lambda root: transitions.ensure(root, ref, edit.new_clip_id, look))
        if kid and transitions.is_transition(self.proj.get("compounds", {}).get(kid)):
            self.open_in_tab(kid)

    def library_pack(self, ref):
        """The pack of a transition saved in the Library ("lib:<file>", userlib.load_compound), or None (said in the status bar)."""
        try:
            pack = userlib.load_compound(ref[4:])
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(str(exc), 5000)
            return None
        if not transitions.is_transition(pack["compounds"][pack["root"]]):
            self.statusBar().showMessage(tr("這不是轉場"), 5000)
            return None
        return pack

    def save_transition_to_library(self, kid):
        """轉場 ▸ 本專案 ▸ 存到 Library: the transition as a file of the Library's transitions/, for every project."""
        comp = self.proj and self.proj.get("compounds", {}).get(kid)
        if not comp or not self.ulib:
            return
        name, ok = QInputDialog.getText(self, tr("存到 Library"), tr("名稱"), text=comp.get("name") or tr("轉場"))
        if not ok or not name.strip():
            return
        try:
            userlib.save_transition(self.ulib.root, name.strip(), self.proj, kid)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("存到 Library"), str(exc))
            return
        if self.library_transitions_page.widget is not None:
            self.library_transitions_page.widget.refresh()
        self.statusBar().showMessage(tr("已存到 Library > 轉場：{v}").format(v=name.strip()), 4000)

    def rename_library_transition(self, path):
        """A transition file of the Library renamed (the name it shows: the file's own name too)."""
        try:
            with open(path, encoding="utf-8") as fh:
                pack = json.load(fh)
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(str(exc), 5000)
            return
        name, ok = QInputDialog.getText(self, tr("重新命名"), tr("名稱"), text=pack.get("name") or "")
        if not ok or not name.strip() or name.strip() == pack.get("name"):
            return
        pack["name"] = name.strip()
        folder = os.path.dirname(path)
        dst = os.path.join(folder, library.unique_name(folder, workspace.safe_name(name.strip(), "轉場") + userlib.COMPOUND_EXT))
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(pack, fh, ensure_ascii=False, indent=1)
            os.replace(path, dst)
        except OSError as exc:
            QMessageBox.warning(self, tr("重新命名"), str(exc))
        if self.library_transitions_page.widget is not None:
            self.library_transitions_page.widget.refresh()

    def delete_library_transition(self, path):
        """A transition file of the Library to the system's trash (it can be taken back from there); projects that used it keep
        their own copy."""
        if not questions.question(self, "delete_library_transition", tr("刪除轉場"),
                                  tr("把「{name}」移到垃圾桶？用過它的專案有自己的一份，不受影響。").format(name=os.path.basename(path))):
            return
        if not QFile.moveToTrash(path):
            QMessageBox.warning(self, tr("刪除轉場"), tr("無法移到垃圾桶：{path}").format(path=path))
        if self.library_transitions_page.widget is not None:
            self.library_transitions_page.widget.refresh()

    def rename_transition(self, kid):
        comp = self.proj and self.proj.get("compounds", {}).get(kid)
        if not comp:
            return
        name, ok = QInputDialog.getText(self, tr("重新命名"), tr("名稱"), text=comp.get("name") or "")
        if ok and name.strip() and name != comp.get("name"):
            self.apply_root("重新命名", edit.rename_compound, kid, name)

    def delete_transition(self, kid):
        """A transition of the project goes, and with it from every junction that uses it (the clips stay)."""
        comp = self.proj and self.proj.get("compounds", {}).get(kid)
        if not comp:
            return
        uses = sum(1 for c in project.all_clips(self.proj) if (c.get(transitions.KEY) or {}).get("id") == kid)
        msg = tr("刪除「{name}」？").format(name=comp.get("name") or tr("轉場")) + \
            (tr("\n有 {n} 個接點在使用它，那些轉場也會拿掉（片段不動）。").format(n=uses) if uses else "")
        if questions.question(self, "delete_transition", tr("刪除轉場"), msg):
            self.apply_root("刪除轉場", edit.delete_compound, kid)

    def use_transition(self, ref):
        """A transition double-clicked in the Library: onto the junction whose block is picked, or the one the selected clip
        starts at."""
        cid = self.timeline.picked_transition or self.timeline.selected_id
        if not cid:
            self.statusBar().showMessage(tr("把轉場拖到兩個片段的接點上"), 5000)
            return
        self.on_transition_dropped(ref, cid)

    def on_transition_action(self, action, cid, value):
        if action == "duration":
            self.apply("轉場長度", edit.set_transition_duration, cid, int(value), merge=f"transition:length:{cid}")
        elif action == "align":
            self.apply("轉場對齊", edit.set_transition_align, cid, value)
        elif action == "sound":
            self.apply("轉場的聲音", edit.set_transition_sound, cid, value)
        elif action == "param":
            self.apply("轉場參數", edit.set_transition_param, cid, value[0], value[1], merge=f"transition:param:{cid}:{value[0]}")
        elif action == "remove":
            self.apply("移除轉場", edit.remove_transition, cid)
        elif action == "edit":
            self.edit_transition(value)
        elif action == "replace":
            self.on_transition_dropped(value, cid)

    def show_transition_props(self):
        """The inspector shows the transition whose block is picked on the timeline, in place of the clips' form."""
        got = self.timeline.picked_join() if self.proj else None
        j = got[1] if got else None
        comp = (self.proj.get("compounds") or {}).get(j.tr.get("id")) if j else None
        panel = self.inspector.show_transition(j, comp, self.fps)
        if panel is not None and not getattr(panel, "wired", False):
            panel.wired = True
            panel.lengthChosen.connect(lambda cid, us: self.on_transition_action("duration", cid, us))
            panel.alignChosen.connect(lambda cid, align: self.on_transition_action("align", cid, align))
            panel.fadeChosen.connect(lambda cid, fade: self.on_transition_action("sound", cid, fade))
            panel.paramChosen.connect(lambda cid, pid, v: self.on_transition_action("param", cid, (pid, v)))

    def fill_key_panels(self, only=None, force=False):
        """The curve editor and the 關鍵幀 panel shown what refresh_inspector last chose - each only while it can be seen (or
        the window is not on screen, as a test's is): a clip with a node effect of a thousand nodes has thousands of rows, and
        a hidden panel filled after every edit took most of that edit's time. A panel coming into view is filled then."""
        held = getattr(self, "_key_panels", None)
        if held is None:
            return
        args, sel = held
        for key, w in (("curves", self.curves), ("keysheet", self.keysheet)):
            if key not in self._key_panels_stale or only not in (None, key):
                continue
            if self.isVisible() and not self.panels[key].isVisible() and not force:
                continue
            self._key_panels_stale.discard(key)
            w.set_clip(*args)
            w.set_links(*self.curve_links(sel))

    def refresh_subtitle_list(self):
        if self.subtitle_list.isVisible():
            self.subtitle_list.show_level(self.container()["tracks"] if self.proj else [], self.timeline.selected_ids)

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

    def audio_page_open(self):
        page = getattr(self, "audio_page", None)
        return page is not None and not page.isHidden()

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
        self._update_timeline_tabs()
        self._update_layers()                            # (the layers: a panel here, the timeline's place on the 剪輯 page)

    def set_audio_page(self, on):
        """Show the 聲音 page over the panels, with the editor's timeline in it; or put it all back."""
        if on == self.audio_page_open():
            return
        if on and self.retouch_open:
            self.set_retouch_page(False, 1)
        if self.page_tabs.currentIndex() != int(on):
            self.page_tabs.blockSignals(True)
            self.page_tabs.setCurrentIndex(int(on))
            self.page_tabs.blockSignals(False)
        tl = self.timeline
        self.layout_tabs.setVisible(not on and not self.retouch_open)    # (the editor's layouts: the 聲音 page has its own panels, in 視窗)
        self.layout_plus.setVisible(not on and not self.retouch_open)
        if on:
            if getattr(self, "audio_page", None) is None:
                self.audio_page = AudioPage(self)
                self.audio_page.panels.lockedChanged.connect(lambda _on: self._show_lock())
                self.audio_page.picture.set_locked(self.preview_lock.on)
            self._tl_sizes = self.tl_split.sizes()
            self.audio_page.timeline_slot.addWidget(tl)
            tl.audio_mode = True
            tl.show()
            self.audio_page.open()
        else:
            self.audio_page.close_page()
            self.tl_split.insertWidget(0, tl)
            self.tl_split.setStretchFactor(0, 1)
            self.tl_split.setSizes(self._tl_sizes)
            tl.audio_mode = False
            tl.show()
        tl._layout()
        tl.update()
        self.sync_picture_size()
        self._show_lock()                               # (the page's own lock)
        if self.proj is not None:
            self.rebuild()                              # (the page's meters need the mix made channel by channel)
            self.seek(self.pos)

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

    def matte_target(self):
        """{clip, opacity} while the 遮罩 tab edits a compound mask that has its compound and
        預覽複合片段 is on: the preview draws that compound over the clip, at the opacity
        typed beside it."""
        sel = self.timeline.selected if self.proj else None
        m = (sel or {}).get("mask") or {}
        has = (m.get("compound_id") in self.proj.get("compounds", {}) if m.get("kind") == "compound"
               else bool(m.get(m.get("kind"))) if m.get("kind") in ("image", "video") else False)
        if not (self.preview.mask_mode and self.preview.mask_group == "mask" and has and self.mask_panel.matte_preview):
            return None
        return {"clip": sel["id"], "opacity": self.mask_panel.matte_opacity}

    def _update_matte_region(self):
        """編輯區域: the ghost of the selected clip's (live) compound mask, or its video mask's
        video, on the timeline, while the 遮罩 tab edits it with 編輯區域 on."""
        sel = self.timeline.selected if self.proj else None
        m = (sel or {}).get("mask") or {}
        self.matte_group = "mask"
        ef = self.effects
        if sel is not None and ef.source_region and self.panels.is_active("effects"):     # a colour source's
            try:
                m = edit.holder(sel, "fxsrc:{}:{}".format(*ef.source_region))
                self.matte_group = "fxsrc:{}:{}".format(*ef.source_region)
            except edit.EditError:
                m = {}
        comp = self.proj.get("compounds", {}).get(m.get("compound_id")) if self.proj else None
        if m.get("kind") == "video" and m.get("video"):
            src = {"duration_us": m.get("vid_dur") or 0, "name": os.path.basename(m["video"]), "icon": "▶"}
        else:
            src = comp if m.get("kind") == "compound" and comp is not None and not comp.get("static") else None
        on = (self.mask_panel.matte_region and self.preview.mask_mode and self.preview.mask_group == "mask"
              or self.matte_group != "mask") and src
        self.timeline.set_matte_region({"clip": sel["id"], "t_off": int(m.get("t_off", 0)),
                                        "duration": src.get("duration_us") or 0, "name": src.get("name"),
                                        "icon": src.get("icon")}
                                       if on else None)

    def mask_images(self):
        """[(path, name)] of the media library's pictures (what an image mask can cut with)."""
        return [(it["path"], it.get("name") or os.path.basename(it["path"]))
                for it in library.lib(self.proj)["items"] if it.get("kind") == "image" and it.get("path")]

    def on_matte_offset(self, cid, t_off):
        """編輯區域 dragged on the timeline: a mask's part, or a colour source's."""
        g = self.matte_group
        self.sync.release([(cid, g, "t_off")])
        if g == "mask":
            self.apply("編輯區域", edit.set_mask_offset, cid, t_off)
        else:
            eid, _, name = g[6:].partition(":")
            self.apply("編輯區域", edit.set_effect_source_offset, cid, eid, name, t_off)

    def on_fx_source_media(self, ids, eid, name, value):
        """What a colour source shows (of effect eid and the alike ones of the other clips ids): a
        picture / video of the media library's, a compound, or ("") a file picked now."""
        try:
            kind = edit.holder(edit.find(self.container(), ids[0])[1], f"fxsrc:{eid}:{name}")["kind"]
        except (edit.EditError, IndexError):
            return
        if kind == "compound":
            comp = self.proj.get("compounds", {}).get(value)
            self.fx_each("效果來源", ids, eid, lambda lvl, cid, e: edit.set_effect_source_media(
                lvl, cid, e, name, compound=(value, comp)))
            return
        if kind == "track":
            size = self.level_size()
            self.fx_each("效果來源", ids, eid, lambda lvl, cid, e: edit.set_effect_source_media(
                lvl, cid, e, name, track=(value, size)))
            return
        if not value:
            svg = False
            try:
                svg = bool(self.container() and edit.find(self.container(), ids[0])[1] and
                           next(e for e in edit.find(self.container(), ids[0])[1]["effects"] if e["id"] == eid)["graph"]["nodes"][name].get("svg"))
            except (KeyError, StopIteration, TypeError, edit.EditError):
                pass
            what = tr("SVG 向量圖 (*.svg)") if svg else tr("圖片 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.svg)") if kind == "image" else \
                tr("影片 (*.mp4 *.mov *.mkv *.webm *.avi *.m4v *.gif)")
            value, _ = QFileDialog.getOpenFileName(self, tr("效果來源"), self.root or "", what)
            if not value:
                self.refresh_inspector()
                return
            value = value.replace("\\", "/")
        try:
            info = library.probe(value)
        except Exception:
            info = {}
        if info.get("kind") != kind or not info.get("width"):
            self.statusBar().showMessage(tr("讀不到這個檔案"), 4000)
            self.refresh_inspector()
            return
        media = {"image": (value, info["width"], info["height"])} if kind == "image" else \
            {"video": (value, info["width"], info["height"], info.get("duration_us"))}
        self.fx_each("效果來源", ids, eid, lambda lvl, cid, e: edit.set_effect_source_media(lvl, cid, e, name, **media))

    def mask_videos(self):
        """[(path, name)] of the media library's videos (what a video mask can play)."""
        return [(it["path"], it.get("name") or os.path.basename(it["path"]))
                for it in library.lib(self.proj)["items"] if it.get("kind") == "video" and it.get("path")]

    MASK_MEDIA = ("image", "img_w", "img_h", "video", "vid_w", "vid_h", "vid_dur", "compound_id", "w", "h")

    def preview_mask_media(self, ids, kind, path):
        """The image / video / compound mask of clips ids shown with the file at path (a compound: its id) - its list stepped through,
        the mouse resting on one: held, not an edit; cancel_live("panel") puts it back, the edit (on_mask_image, ...) lets it go."""
        cache = self.__dict__.setdefault("_mask_probed", {})
        if kind != "compound" and path not in cache:          # (a video is probed once, not each time the mouse comes back to it)
            try:
                cache[path] = library.probe(path) if os.path.exists(path) else {}
            except Exception:
                cache[path] = {}
        info, level, items = cache.get(path, {}), self.container(), []
        if kind == "video" and info.get("kind") != "video":
            return
        for cid in ids:
            try:
                c = edit.find(level, cid)[1]
                if (c.get("mask") or {}).get("kind") != kind:
                    continue
                fields = edit.mask_compound_fields(c, path, self.proj["compounds"].get(path)) if kind == "compound" else \
                    edit.mask_media_fields(c, kind, path, info.get("width"), info.get("height"), info.get("duration_us"))
            except edit.EditError:
                continue
            items += [(cid, "mask", k, v) for k, v in fields.items()]
        if items:
            self.sync.hold_whole(items, "panel")
            self.push_view()
            self.show_held()

    def _release_mask_media(self, ids):
        self.sync.release([(cid, "mask", k) for cid in ids for k in self.MASK_MEDIA])

    def on_mask_video(self, ids, path):
        """A video mask's video: one of the library's, or ("") a file picked now."""
        self._release_mask_media(ids)
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, tr("遮罩影片"), self.root or "",
                                                  tr("影片 (*.mp4 *.mov *.mkv *.webm *.avi *.m4v *.gif)"))
            if not path:
                self.refresh_inspector()
                return
            path = path.replace("\\", "/")
        try:
            info = library.probe(path)
        except Exception:
            info = {}
        if info.get("kind") != "video":
            self.statusBar().showMessage(tr("讀不到這個影片"), 4000)
            self.refresh_inspector()
            return
        self.apply_each("遮罩影片", lambda lvl, cid: edit.set_mask_video(
            lvl, cid, path, info["width"], info["height"], info.get("duration_us")), ids)

    def on_mask_image(self, ids, path):
        """An image mask's picture: one of the library's, or ("") a file picked now."""
        self._release_mask_media(ids)
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, tr("遮罩圖片"), self.root or "",
                                                  tr("圖片 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.svg)"))
            if not path:
                self.refresh_inspector()
                return
            path = path.replace("\\", "/")
        info = library.probe(path) if os.path.exists(path) else {}
        w, h = info.get("width"), info.get("height")
        self.apply_each("遮罩圖片", lambda lvl, cid: edit.set_mask_image(lvl, cid, path, w, h), ids)

    def _matte_preview_changed(self, force=False):
        """Draw the frame again when what matte_target() or ghost_target() shows has changed."""
        if self.proj is not None and (force or self.matte_target() != getattr(self, "_matte_shown", None)
                                      or self.ghost_target() != getattr(self, "_ghost_shown", None)):
            self.rebuild()

    def ghost_target(self):
        """{clip, opacity, effect} while a mask of the selected clip is edited (編輯遮罩: its own, effect None, or an effect's)
        and 顯示被遮住的部分 is on: the preview draws what the mask takes away, faint (add_mask_ghost)."""
        sel = self.timeline.selected if self.proj else None
        group = self.preview.mask_group
        if sel is None or not self.preview.mask_mode or not self.mask_panel.mask_ghost or self.mask_panel.ghost_opacity <= 0:
            return None
        if group == "mask":
            eid, m = None, sel.get("mask")
        elif group.startswith("fxmask:"):
            eid = group[7:]
            m = next((e.get("mask") for e in sel.get("effects") or () if e.get("id") == eid and e.get("enabled", True)), None)
        else:
            return None
        if not m or not curves.on(m.get("enabled", True), self.clip_time(sel["id"])):
            return None
        return {"clip": sel["id"], "opacity": self.mask_panel.ghost_opacity, "effect": eid}

    def set_mask_ghost(self, on, opacity):
        """顯示被遮住的部分 changed in the 遮罩 tab or the 效果 one: both have it so, and the frame is drawn again."""
        for panel in (self.mask_panel, self.effects):
            panel.mask_ghost, panel.ghost_opacity = bool(on), float(opacity)
        w = self.mask_panel.widgets
        if "mask_ghost" in w:
            w["mask_ghost"].blockSignals(True)
            w["mask_ghost"].setChecked(bool(on))
            w["mask_ghost"].blockSignals(False)
        self._matte_preview_changed(force=True)

    def mask_tracks(self):
        """[(id, name)] of the open level's picture tracks (what a 軌道 source can show)."""
        return [(t["id"], t.get("name") or t["id"]) for t in reversed(self.container()["tracks"]) if t["kind"] != "audio"]

    def level_size(self):
        """(width, height) of the open level's canvas."""
        lvl = self.container()
        return lvl.get("width") or self.proj["width"], lvl.get("height") or self.proj["height"]

    def mask_compounds(self):
        """[(id, name)] of the compounds a clip of the open level can be masked with: not one
        that shows this level (it would cut with itself)."""
        def look():
            steps = walk_path(self.proj, self.path_ids)      # (the open level: the last compound's content)
            here = steps[-1][2] if steps else self.proj["active_timeline"]
            around = project.holders_of(self.proj, here) | project.group_compounds(self.proj)     # (nor a group: no canvas of its own)
            return [(kid, ("◧ " if comp.get("static") else "") + (comp.get("name") or kid))
                    for kid, comp in self.proj.get("compounds", {}).items() if kid not in around]
        return list(self.kept("mask compounds", look))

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
                holder = self.sync.holds.clip(c, times[cid]).get("transform") or {}
                vals = edit.with_linked_radius(holder, edit.with_linked_scale(holder, vals, times[cid]))
            out += [(cid, group, k, v) for k, v in vals.items()]
        return out

    def canvas_items(self, cid, group, values):
        """The same of a drag on the canvas: {key: value} of clip cid's group ("multi": of
        several groups), as the clip's own numbers."""
        level, t, out = self.container(), self.clip_time(cid), []
        c = self.sync.holds.clip(edit.find(level, cid)[1], t)
        for g, vals in (values.items() if group == "multi" else [(group, values)]):
            if g == "transform":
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
            if by[cid].get("parent"):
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
        self.sync.change(items, "preview")
        self.push_view()
        parts = {}
        for _cid, g, k, v in items:
            parts.setdefault(g, {})[k] = v
        for panel in (self.inspector, self.mask_panel, self.effects):   # the numbers follow the drag
            for g, vals in parts.items():
                panel.show_live(cid, g, vals)
        self.show_held()

    def live_moves(self, moves):
        """While several clips are dragged on the canvas: draw them there without editing yet."""
        items = self.move_items(moves)
        self.sync.change(items, "preview")
        self.push_view()
        parts = {}
        for cid, _g, k, v in items:
            parts.setdefault(cid, {})[k] = v
        for cid, vals in parts.items():
            self.inspector.show_live(cid, "transform", vals)
        self.show_held()

    def live_dup(self, moves):
        """While copies are Alt-dragged on the canvas: the clips stay, their copies are drawn
        moved, on top of everything (not an edit yet)."""
        self.sync.holds.dups = dict(moves)
        self.push_view()

    @staticmethod
    def _add_dups(view, moves):
        copies = []
        for c in project.walk_clips(view["tracks"]):
            if c["id"] in moves:
                dup = dict(c, id=c["id"] + "~copy", transform=dict(c.get("transform") or {}, **moves[c["id"]]))
                copies.append(dup)
        audio_at = next((i for i, t in enumerate(view["tracks"]) if t["kind"] == "audio"), len(view["tracks"]))
        view["tracks"].insert(audio_at, {"id": "~copies", "kind": "video", "name": "", "clips": copies})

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

    def run_task(self, fn, done, failed, progress=None):
        if self.closing:                                 # (closed: nothing would take the result, and a thread
            return                                       # still running as the window goes takes the program down)
        th, task = QThread(self), Task(fn)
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

    # -- playback ---------------------------------------------------------------------------------
    def on_loaded(self, info):
        self.length = info["length"]
        if self.seek_when_loaded is not None:
            frame, self.seek_when_loaded = self.seek_when_loaded, None
            self.seek(frame)
        if self.audio_page_open():
            self.audio_page.refresh()                   # (it arrives after every change of what is shown)
        if not self.statusBar().currentMessage():        # (it arrives after every edit: never hide what an edit said)
            fine = tr("，時間線每秒 {fps:g} 格").format(fps=self.fps) if self.fps != self.proj["fps"] else ""
            self.statusBar().showMessage(tr("{width}×{height} {fps:g}fps{fine}，長度 {v}").format(width=info['width'], height=info['height'], fps=self.proj['fps'], fine=fine, v=timecode(self.length / self.fps * US, self.fps)), 3000)

    def on_frame(self, img, pos):
        if self.proj is None:                            # (one that was on its way as the project was closed)
            return
        if self.preview_lock.on:                         # (one that was on its way as the lock went on: not shown)
            self.after_frame(None, pos)
            return
        if self.player.worker.small is None:             # (one drawn for the 聲音 page's small view: not the editor's)
            self.preview.show_image(img)
            self.scopes.frame_shown()
        self.after_frame(img, pos)

    def on_skipped(self, pos):
        """The playhead is at pos and no picture was computed for it (預覽鎖定): all else goes on as with one."""
        self.after_frame(None, pos)

    def on_preview_lock(self, on):
        """預覽鎖定 went on or off: every view of the picture says so and keeps the one it has; the player computes
        none (off again: the frame at the playhead at once)."""
        for view in self.picture_views():
            view.set_locked(on)
        self.player.worker.set_locked(on)
        if getattr(self, "android_bar", None):
            self.android_bar.refresh()
        if getattr(self, "status", None):
            self.status.refresh()

    def toggle_preview_lock(self):
        """The button's way to 預覽鎖定 (Android's top bar)."""
        self.preview_lock.toggle()
        if getattr(self, "android_bar", None):            # (also when nothing changed: the button shows what is)
            self.android_bar.refresh()

    def picture_views(self):
        """What shows the preview picture, with a mark of its own while it is locked."""
        views = [self.preview]
        if self.fullscreen:
            views.append(self.fullscreen.canvas)
        if getattr(self, "audio_page", None) is not None:
            views.append(self.audio_page.picture)
        if self.export_panel is not None:
            views.append(self.export_panel)
        return views

    def on_texture(self, frame, pos):
        """A frame that stays in the GPU (sharedgl.py): the preview, and the fullscreen one, draw its texture; a picture is
        read back only for what shows one (the node editor's backdrop, the audio page's)."""
        if self.preview_lock.on:
            self.after_frame(None, pos)
            return
        self.preview.show_texture(frame)
        self.scopes.frame_shown()
        if self.fullscreen:                          # (read back and sent up again for it, a 1080p picture held every frame up ~12 ms)
            self.fullscreen.canvas.show_texture(frame)
        seen = (self.nodes.view.backdrop_visible and self.nodes.view.isVisible()) \
            or (self.audio_page_open() and self.audio_page.wants_picture())
        self.after_frame(self.preview.image() if seen else None, pos)

    def on_preview_failed(self, message):
        """The player's error, never modal. A method, not a lambda: a lambda ran on the player's thread and made the status bar's
        label there (Qt: "Cannot create children for a parent that is in a different thread")."""
        self.close_compile_progress()                      # (no picture is coming to close it)
        self.statusBar().showMessage(tr("預覽錯誤：{message}").format(message=message), 10000)

    def texture_failed(self, why):
        self.statusBar().showMessage(tr("預覽直接用 GPU 貼圖失敗，改用一般方式：{why}").format(why=why), 10000)
        self.seek(self.pos)                              # (the frame again, as a picture)

    def after_frame(self, img, pos):
        self.pos = pos
        self.sync.frame(pos)                         # (a recording takes the values of this frame)
        if self.sound_auto.tracks:
            self.sound_auto.sample()
        self.show_master(moved=True)
        if self.compile_dialog is not None and self.compile_seen:
            self.close_compile_progress()
        self.show_rack()
        if img is not None:
            self.nodes.view.set_backdrop(img)
        if self.fullscreen:
            if img is not None:
                self.fullscreen.canvas.show_image(img)
            self.fullscreen.set_position(pos, self.length, self.fps)
        self.timeline.set_position(pos, follow=self.playing or getattr(self, "follow", True), playing=self.playing)
        self.show_time()
        if self.subtitle_list.isVisible():
            self.subtitle_list.set_playhead(round(self.playhead_us()))
        if self.track_panel.isVisible():
            self.track_control.refresh()
        if self.audio_page_open():
            self.audio_page.after_frame(img)
        sel = self.timeline.selected
        if sel is not None:
            if not self.playing:
                stamp = self._props_stamp()
                if stamp is None or stamp != getattr(self, "_props_shown", None):   # (the frame of an edit just shown: its panels already are - a second
                    self.show_selection_props()                                      # time took ~150 ms with a node effect of a thousand nodes)
            elif not self.props_timer.isActive():     # (every frame cost playing its frame rate)
                self.props_timer.start()
            stale = getattr(self, "_key_panels_stale", ())
            if "curves" not in stale:                  # (a hidden one is filled, at this time, when it is shown: fill_key_panels)
                self.curves.set_time(sel, self.clip_time(sel["id"]))
            if "keysheet" not in stale:
                self.keysheet.set_time(sel, self.clip_time(sel["id"]))
            held = getattr(self, "_key_panels", None)
            if stale and held is not None and held[1] is not None and held[1]["id"] == sel["id"]:
                (c, _t, fps), was = held
                self._key_panels = ((c, self.clip_time(sel["id"]), fps), was)
        self.preview.set_scene(self.preview_view(), self.playhead_us(),
                               sel["id"] if sel else None, self.timeline.selected_ids)

    def on_state(self, playing):
        self.playing = playing
        if self.audio_page_open():
            self.audio_page.set_playing(playing)
        self.play_btn.setIcon(icons.icon("pause" if playing else "play"))
        if self.fullscreen:
            self.fullscreen.set_playing(playing)
        if playing:
            self.hear_timer.start()
        else:
            self.hear_timer.stop()
            self.nodes.hear_at(None)
        if not playing:
            self.sync.cut()                          # (a recording ends where playing did)
            self.sound_auto.cut()
        if not playing and self.props_timer.isActive():
            self.props_timer.stop()
            self._playing_props()                     # (where playing stopped)

    def _playing_props(self):
        if self.proj is not None and self.timeline.selected is not None:
            self.show_selection_props()
        if self.sync.holds.values:
            self.show_rack()

    def set_play_rate(self, rate):
        """播放速度 of the preview (remembered for the next time)."""
        self.player.worker.set_rate(rate)
        self.settings().setValue("play_rate", rate)
        if self.rate_box.currentData() != rate:
            self.rate_box.setCurrentIndex(max(0, self.rate_box.findData(rate)))

    def set_preview_volume(self, v):
        """預覽音量 (percent), remembered for the next time; the export never hears it."""
        self.player.worker.set_volume(v / 100)
        self.vol_lbl.setText(f"{v}%")
        self.settings().setValue("preview_volume", v)
        self._refresh_play_menu()

    def open_play_settings(self):
        """播放設定: the Popover under its button."""
        pop = popover.Popover(self.play_btn_menu, content=self.play_panel)
        pop.place(self.play_btn_menu, self.play_btn_menu.rect())
        pop.run(self.vol_slider)

    def _refresh_play_menu(self):
        """播放設定 button shows when it is not at its defaults."""
        odd = self.rate_box.currentData() != 1.0 or self.vol_slider.value() != 100
        self.play_btn_menu.setText(tr("播放設定") + (" •" if odd else ""))

    def set_keep_pitch(self, on):
        """保持音高 at other 播放速度 (remembered for the next time)."""
        self.player.worker.set_keep_pitch(on)
        self.settings().setValue("keep_pitch", bool(on))

    def toggle_play(self):
        """Space: play, or stop - where playback is, or (播放模式 回到開始處) back where it began."""
        if self.proj is None or (self.editing_static() and not self.player.worker.playing):
            return
        if self.record.busy():                     # (錄音: space stops it, or the count-in)
            self.record.toggle()
            return
        self.settle()                              # (what is being changed is an edit before playback starts or stops)
        w = self.player.worker
        if not w.playing:                          # (the player's own state: the UI's lags a moment)
            self.play_from = self.pos
            w.set_playing(True)
        elif self.play_mode.currentData() == "return" and getattr(self, "play_from", None) is not None:
            self.seek(self.play_from)
        else:
            w.set_playing(False)

    def _editing_shortcut_field(self):
        """Bare J / K / L must not steal letters from a text or number field."""
        if escapekey.typing() is not None:               # (a node's words too, inside the node editor's view)
            return True
        return isinstance(QApplication.focusWidget(), QComboBox)

    def pause_playback(self):
        if self.proj is not None:
            self.player.worker.set_playing(False)

    def cycle_play_rate(self, direction):
        if self.proj is None:
            return
        rate = float(self.rate_box.currentData() or 1.0)
        try:
            i = RATES.index(rate)
        except ValueError:
            i = min(range(len(RATES)), key=lambda n: abs(RATES[n] - rate))
        i = max(0, min(len(RATES) - 1, i + direction))
        self.set_play_rate(RATES[i])
        self.statusBar().showMessage(tr("播放速度：{rate}×").format(rate=RATES[i]), 2000)

    def play_mark_range(self):
        """播放入出點區段，並停留在區段內循環。"""
        if self.proj is None:
            return
        tl = self.timeline
        if tl.mark_in is None and tl.mark_out is None:
            self.statusBar().showMessage(tr("請先設定入點或出點"), 3000)
            return
        a = tl.mark_in or 0
        b = tl.mark_out if tl.mark_out is not None else max(a, self.length - 1)
        if b < a:
            b = a
        self.seek(a)
        self.marks_changed()
        self.player.worker.set_playing(True)

    def show_time(self):
        """The playhead's time as the timebase counts it (and, on a BPM one, in seconds too)."""
        us = self.pos / self.fps * US
        self.time_lbl.setText(time_text(us, self.fps, self.timebase))
        clock = timecode(us, self.fps) + "　" if self.timebase["kind"] == "bpm" else ""
        self.dur_lbl.setText(clock + tr("長度") + " " + timecode(self.length / self.fps * US, self.fps))

    def per_beat(self):
        """精度 on a BPM timebase: the editor's frames per beat."""
        return self.fps * 60 / self.timebase["bpm"]

    def show_edit_fps(self):
        """精度 as the timebase counts it: frames a second, or on a BPM one frames a beat
        (0: 跟專案, the project's frame rate)."""
        box, bpm = self.edit_fps_box, self.timebase["kind"] == "bpm"
        box.blockSignals(True)
        box.setSuffix(tr(" 格/拍") if bpm else tr(" 格/秒"))
        box.setRange(0, int(1000 * 60 / self.timebase["bpm"]) if bpm else 1000)
        own = self.proj is not None and self.fps != self.proj["fps"]
        box.setValue(round(self.per_beat() if bpm else self.fps) if own else 0)
        box.blockSignals(False)

    def on_edit_fps_box(self, v):
        if self.timebase["kind"] == "bpm":
            self.set_edit_fps(v * self.timebase["bpm"] / 60 if v else None)
        else:
            self.set_edit_fps(v or None)

    def set_timebase(self, tb, edited=True):
        """時基: how the ruler and the time readout count (timeline.timebase_of), for the open
        level (each timeline and compound has its own, level_key). Only shown, not an edit;
        saved with the view. On a BPM one 精度 counts frames a beat, and a new BPM keeps their
        number (the frames a second follow it)."""
        old, self.timebase = self.timebase, tb
        if self.tb_key is not None:
            self.timebases[self.tb_key] = tb
        if (edited and self.proj is not None and self.fps != self.proj["fps"] and old["kind"] == tb["kind"] == "bpm"
                and old["bpm"] != tb["bpm"]):
            self.set_edit_fps(min(1000, max(1, round(self.fps * 60 / old["bpm"])) * tb["bpm"] / 60))
        self.show_edit_fps()
        self.timeline.timebase = tb if tb["kind"] == "bpm" else None
        self.timeline.update()
        self.timebase_btn.setText(button_text(tb))
        if self.proj is not None:
            self.show_time()
            if edited:
                self.dirty = True
                self._update_title()

    def edit_timebase(self):
        if self.proj is None:
            return
        c = self.placed(self.timeline.selected)            # (a group's clip: its start on the timeline)
        edit_timebase(self.timebase_btn, self.timebase, self.playhead_us(),
                      c if c is not None and c.get("beat") else None, self.set_timebase)

    def set_edit_fps(self, rate):
        """時間線精度: the editor's frames per second (rate None: the project's). The playhead,
        time selection and saved positions are kept where they are in time. Not an edit and
        not part of the export, which uses the project's frame rate."""
        if not self.proj:
            return
        rate = float(rate or self.proj["fps"])
        if abs(rate - self.fps) < 1e-9:
            return
        k = rate / self.fps
        tl = self.timeline
        for v in self.tl_views.values():
            if isinstance(v.get("pos"), (int, float)):
                v["pos"] = round(v["pos"] * k)
        if tl.mark_in is not None:
            tl.mark_in = round(tl.mark_in * k)
        if tl.mark_out is not None:
            tl.mark_out = max(tl.mark_in or 0, round((tl.mark_out + 1) * k) - 1)
        if getattr(self, "play_from", None) is not None:
            self.play_from = round(self.play_from * k)
        pos = round(self.pos * k)
        self.fps = rate
        tl.edit_fps = rate if rate != self.proj["fps"] else None
        tl.fps = rate
        tl.px_per_s = min(tl.px_per_s, tl.max_zoom())
        self.player.worker.set_playing(False)
        self.pending_seek = pos
        self.rebuild()
        self.marks_changed()
        self.seek(pos)
        self.dirty = True
        self._update_title()

    def seek(self, frame, follow=True):
        if self.proj is not None:
            self.settle()                            # (at the time they were made)
            self.follow = follow
            if self.player.worker.playing:
                self.player.worker.set_playing(False)
            self.player.worker.request_seek(frame)

    def step(self, d):
        self.seek(self.pos + d)

    def toggle_guides(self):
        on = self.guides_btn.isChecked()
        self.preview.set_show_guides(on)
        self.settings().setValue("show_guides", "true" if on else "false")

    def toggle_overflow(self):
        on = self.overflow_btn.isChecked()
        self.player.worker.set_overflow(OVERFLOW if on or self.preview.view3d_on else 0.0)
        self.settings().setValue("show_outside", "true" if on else "false")

    def toggle_fullscreen(self):
        if self.fullscreen:
            self.fullscreen.close()
            return
        fs = FullscreenPreview(self if sys.platform == "android" or os.environ.get("KIASECUT_FULLSCREEN_COVER") else None)
        fs.canvas.W, fs.canvas.H = self.preview.W, self.preview.H
        fs.canvas.show_image(self.preview.image())
        fs.canvas.set_locked(self.preview_lock.on)
        fs.togglePlay.connect(self.toggle_play)
        fs.step.connect(self.step)
        fs.seekRequested.connect(self.seek)
        fs.canvas.renderWidth.connect(lambda w: self.set_render_width("full", w))
        fs.canvas.textureFailed.connect(self.texture_failed)
        fs.closed.connect(self._fullscreen_closed)
        fs.bar.clock = lambda frame, fps: time_text(frame / fps * US, fps, self.timebase)
        fs.set_position(self.pos, self.length, self.fps)
        fs.set_playing(self.playing)
        self.fullscreen = fs
        self.sync_picture_size()                     # (from the 聲音 page: whole pictures again)
        fs.present()
        if fs.isWindow() and fs.screen() == self.screen():
            self.setUpdatesEnabled(False)            # (all of it is covered; painted behind the fullscreen window, pictures came in bunches)

    def _fullscreen_closed(self):
        fs, self.fullscreen = self.fullscreen, None
        self.setUpdatesEnabled(True)
        self.set_render_width("full", 0)
        self.sync_picture_size()
        if fs is not None:
            # (closed from its own closeEvent, or from the double click on its canvas: dropping the last reference here deleted the window
            # - and the canvas - under the code that was still running in them, which ends the program on Android; deleted a turn later)
            QTimer.singleShot(0, lambda fs=fs: fs.deleteLater())

    def set_preview_quality(self, q):
        self.player.worker.set_quality(q)
        self.settings().setValue("preview_quality", q if q else 0)

    def set_render_width(self, who, w):
        """The preview (or the fullscreen one) shows frames w px wide: draw them that size."""
        self.render_w[who] = w
        if not hasattr(self, "player"):                  # (the preview reports its size while the window is still being built)
            return
        if not self._render_w_due:                       # (a layout being changed resizes the preview many times: only where it ends counts)
            self._render_w_due = True
            QTimer.singleShot(0, self._send_render_width)

    def _send_render_width(self):
        """Bigger at once; smaller only once it has stayed so a moment (panels shown again pass through small sizes on the way to
        their own: a frame a little too big looks right meanwhile, one drawn small and then big again costs two)."""
        self._render_w_due = False
        w = max(self.render_w.values(), default=0)
        if w <= 0:                                       # (nothing shows the picture - a panel filling the window over the preview: the
            return                                       #  size stays)
        if w >= self.player.worker.render_w - 8:
            self._render_shrink.stop()
            self.player.worker.set_render_width(w)
        else:
            self._render_shrink.start()

    def _send_smaller_width(self):
        w = max(self.render_w.values(), default=0)
        if w > 0:
            self.player.worker.set_render_width(w)

    # -- range and export -------------------------------------------------------------------------
    def on_volume_line(self, cid, vol):
        """The timeline's volume line was dragged: the clip's whole volume (or its keyframes)."""
        def set_vol(level):
            if curves.is_animated(vol):
                edit.set_keys(level, cid, "clip", "volume", vol["keys"])
            else:
                edit.set_param(level, cid, "clip", "volume", round(vol, 5))

        self.apply("調整音量", set_vol)

    def on_master(self, gain, final):
        """The meter's fader (and the 混音台's Master): heard at once, one undo step per drag; keyframes: the one at the playhead."""
        if self.proj is None:
            return
        lane, auto = MASTER_LANE, self.sound_auto
        if auto.done() if final else auto.feed({lane: gain}):
            return
        keyed = auto.keyed(lane)
        if final:
            if abs(gain - auto.value(lane)) > 1e-6:
                auto.set_values("主音量", {lane: gain}, merge=("master",))
        elif keyed:
            auto.hear_values({lane: gain})
        if not keyed and self.player.worker.mixer is not None:
            self.player.worker.mixer.master = gain

    def show_master(self, moved=False):
        """The meter's fader where the output's volume is (moved: only the playhead did)."""
        if self.proj is not None and not self.meter.fader.isSliderDown() and (not moved or self.sound_auto.keyed(MASTER_LANE)):
            self.meter.set_gain(self.sound_auto.shown(MASTER_LANE))

    def on_beat_edited(self, cid, fields):
        if "on" in fields:
            label = tr("啟用 BPM 對齊") if fields["on"] else tr("關閉 BPM 對齊")
        else:
            label = tr("調整 BPM") if "bpm" in fields else tr("BPM 細分") if "div" in fields else tr("調整起頭偏移")
        self.apply(label, lambda level: edit.set_beat(level, cid, **fields), merge=None if "on" in fields else ("beat", cid, tuple(fields)))

    def on_beat_point(self, cid, op, args):
        """The 進階對齊編輯器's change points (變速點 / 變拍點): op is add / move / set / remove."""
        fn, label = {"add": (edit.add_beat_point, tr("新增變速點")), "move": (edit.move_beat_point, tr("移動變速點")),
                     "set": (edit.set_beat_point, tr("改變速點")), "remove": (edit.remove_beat_point, tr("刪除變速點"))}[op]
        self.apply(label, lambda level: fn(level, cid, **args),
                   merge=("beatpt", cid, op, args["index"]) if op in ("move", "set") else None)

    def set_follow_play(self, on):
        self.timeline.follow_play = on
        self.statusBar().showMessage(tr("跟隨播放頭：開") if on else tr("跟隨播放頭：關"), 2000)
        if on and self.playing:
            self.timeline.set_position(self.timeline.pos, follow=True, playing=True)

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
        self.apply_root("畫布：自己的大小" if own else "畫布：跟外層同一個",
                        lambda root: [edit.set_canvas(root, k, own, size) for k in kids])

    def toggle_mask_edit(self):
        """Shift+M: 編輯遮罩 of the selected clip on or off (the 遮罩 panel comes up when it is not showing)."""
        c = self.timeline.selected
        if c is None or c["type"] not in edit.MASKABLE or len(self.timeline.selected_ids) != 1:
            if not self.mask_panel.mask_edit:
                self.statusBar().showMessage(tr("先選一個畫面片段"), 4000)
            self.mask_panel.set_mask_edit(False)
            return
        if not self.panels.docks["mask"].isVisible():
            self.panels.show("mask")
        self.mask_panel.set_mask_edit(not self.mask_panel.mask_edit)

    def show_library_category(self, key):
        """Show the user's Library things of category key (videos, filters ...): the browser panel of their kind, on 我的 Library."""
        where = BROWSER_OF.get(key)
        if where is None:
            return
        self.panels.show(where)
        self.browsers[where].set_source("mine")
        self.mine_pages[where].show_category(key)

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

    def begin_export(self, panel):
        """A video export starts, shown by panel (ExportProgress): the RAM preview is off and emptied and no preview
        picture is computed (the export has the memory and the card), and nothing but the panel can be worked."""
        if self.fullscreen:
            self.fullscreen.close()
        self.export_panel = panel
        panel.set_locked(self.preview_lock.on)
        panel.show()
        panel.raise_()
        panel.setFocus()
        self.player.worker.set_exporting(True)

        def allowed():
            bar = getattr(self, "android_bar", None)             # (預覽鎖定 stays at hand)
            return [panel] + ([bar.buttons["lock"]] if bar else [])

        self._input_lock = InputLock(self, allowed, panel.cancel)
        # (the desktop's global menu bar sends no events here: its menus are greyed out)
        self._menus_off = [a for a in self.menuBar().actions() if a.isEnabled()]
        for a in self._menus_off:
            a.setEnabled(False)
        self.status.task("export", tr("匯出中"), 0.0)

    def end_export(self):
        """The export is over (done, failed or stopped): everything is as it was."""
        panel = self.export_panel
        if panel is None:
            return
        panel.finish()
        self.export_panel = None
        self._input_lock.remove()
        self._input_lock = None
        for a in self._menus_off:
            a.setEnabled(True)
        self.player.worker.set_exporting(False)
        self.status.task_done("export")

    def export_host(self):
        """What the export's progress covers: the preview, or the whole window when that does not show."""
        pv = self.preview
        return pv if pv.isVisible() and not self.audio_page_open() else self

    def export_despite_missing(self):
        """Before an export: with clips whose files are not there, whether to go on without them."""
        self.recheck_missing()
        n = len(relink.broken(self.proj, self.gone)[0])
        if not n:
            return True
        box = QMessageBox(QMessageBox.Warning, tr("素材找不到"),
                          tr("有 {n} 個片段的素材找不到，匯出的影片裡它們的畫面會是「找不到素材」的圖，聲音會缺少。").format(n=n), parent=self)
        find = box.addButton(tr("重新連結素材…"), QMessageBox.AcceptRole)
        anyway = box.addButton(tr("照樣匯出"), QMessageBox.DestructiveRole)
        box.addButton(tr("取消"), QMessageBox.RejectRole)
        box.setDefaultButton(find)
        box.exec()
        if box.clickedButton() is find:
            self.relink_media()
        return box.clickedButton() is anyway

    def export(self):
        if not self.proj or self.export_panel is not None:
            return
        tab = self.current_tab()                         # 匯出 the tab shown: the root, or a compound open in a tab of its own
        if tab.startswith(BLANK_PREFIX):
            return
        kid = tab[len(OPEN_PREFIX):] if tab.startswith(OPEN_PREFIX) else None
        comp = self.proj["compounds"].get(kid) if kid else None
        if comp is not None and comp.get("static"):      # (a picture: the root instead)
            comp = kid = None
        if comp is None:
            while self.path_ids:
                self.leave_compound()
        else:
            self.path_ids = [tab]
            self._switch_level(self.pos)
        level = comp or self.proj
        width, height = (comp.get("width") or self.proj["width"], comp.get("height") or self.proj["height"]) if comp else \
            (self.proj["width"], self.proj["height"])
        if not self.export_despite_missing():
            return
        out_tracks = [t for t in level["tracks"] if project.present(t)]     # (參考 tracks are not exported)
        total = max(round(project.end_us(out_tracks or level["tracks"]) / US * self.fps), 1)
        default = (os.path.join(self.default_export_dir() or workspace.exports_dir(self.root), workspace.project_name(self.path) + ".mp4")
                   if self.root else os.path.join(os.path.expanduser("~"), "Videos", "KiaseCut.mp4"))
        if comp is not None or len(project.timelines(self.proj)) > 1:      # one file per compound
            default = default[:-4] + f" - {(comp or project.timeline(self.proj)).get('name') or '複合片段'}.mp4"
        try:
            last_spec = json.loads(self.settings().value("export_spec", "") or "{}")
        except (TypeError, ValueError):
            last_spec = {}
        dlg = ExportDialog(self, default, self.fps, total, self.timeline.mark_in, self.timeline.mark_out,
                           width, height, out_fps=self.proj["fps"], spec=last_spec)
        if dlg.exec() != QDialog.Accepted:
            return
        out, t0, t1, fmt, opts = dlg.result_options()
        spec = dlg.spec()
        self.settings().setValue("export_spec", json.dumps(spec))
        fps = fmt["fps"]
        first, last = dlg.frames()                      # frames of the export's own rate
        if not out:
            return
        self.player.worker.set_playing(False)
        snapshot = json.loads(json.dumps(self.proj))
        if self.gone:
            snapshot["missing"] = sorted(self.gone)      # (drawn as missing, as in the preview)
        if kid:                                          # a compound of its own: its tracks at its size are the picture
            snapshot["tracks"] = snapshot["compounds"][kid]["tracks"]
            snapshot["buses"] = snapshot["compounds"][kid].get("buses") or []
            snapshot["master"] = snapshot["compounds"][kid].get("master") or {}
            snapshot["width"], snapshot["height"] = width, height
            snapshot["duration_us"] = project.end_us(snapshot["tracks"])
        follows = pathfollow.has_followers(snapshot)
        heard = soundmeter.wanted(snapshot)
        if not heard:
            pathfollow.resolve(snapshot)
        cache = self.cache_dir()
        f = dlg.format()
        own = follows or renderexport.needs_renderer(snapshot) or not renderexport.uses_mlt(spec)
        desc = [tr(f.label)]
        if f.has_video:
            desc += [f"{fmt['width']}×{fmt['height']}", f"{fps:g} fps"]
        if f.quality:
            desc.append(tr(QUALITY[dlg.quality.currentIndex()][0]))
        desc.append(tr("KiaseCut 渲染器") if own else "MLT")
        cancel = threading.Event()
        running = {"engine": None, "why": None}   # the MLT engine process now exporting, killed on 取消;
                                                  # why it was stopped for the user (memory), None: by them
        def stop(reason=None):
            if reason and not cancel.is_set():
                running["why"] = reason
            cancel.set()
            eng = running["engine"]
            if eng is not None:
                eng.proc.kill()                   # MLT has no way to stop between frames: end its process

        count = last - first + 1
        prog = ExportProgress(self.export_host(), out, " · ".join(desc), count if f.has_video else 0, stop)

        def show_progress(p):
            prog.set_progress(p)
            if self.export_panel is prog:
                self.status.task("export", tr("匯出中"), prog.p)

        def send_picture(_frame, img):
            self.taskCall.emit(prog.set_picture, img)

        pictured = [0.0]                          # when the last picture was sent

        def on_picture(i, img):                   # (an export drawn here: on its thread)
            now = time.monotonic()
            if self.preview_lock.on or (now - pictured[0] < EXPORT_PICTURE_S and i + 1 < count):
                return
            pictured[0] = now
            send_picture(i, img.scaledToWidth(min(renderexport.PICTURE_W, img.width()), Qt.SmoothTransformation))

        def stage(text):
            self.taskCall.emit(prog.set_stage, text)

        def check():
            if cancelled():
                raise RuntimeError(tr("已取消"))

        def cancelled():
            """Asked between frames: also stops at once when the system's memory runs low (the
            window looks too, but only every 250 ms, and an MLT export is stopped from there)."""
            low = None if cancel.is_set() else prog.guard.low()
            if low:
                stop(prog.low_memory_reason(*low))
                self.taskCall.emit(prog.cancel, running["why"])        # (the window shows it)
            return cancel.is_set()

        def written(r):
            """r, when the export left its file (or its folder of pictures) - an encoder that could not open the file says
            nothing, and 匯出完成 was shown with no file made."""
            made = r.get("done", out)
            if not (os.path.isdir(made) or (os.path.isfile(made) and os.path.getsize(made) > 0)):
                raise RuntimeError(tr("沒有寫出檔案：{out}").format(out=made))
            return r

        def work(progress):
            os.makedirs(cache, exist_ok=True)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            if f.kind != "sequence":                      # the file can be written (not open in a player, not a folder, a name the
                new = not os.path.exists(out)             # system takes): said now, not after the whole film was drawn
                open(out, "ab").close()
                if new:
                    os.remove(out)
            if heard:
                stage(tr("分析聲音"))
                soundmeter.require(snapshot, cache, cancelled)
                pathfollow.resolve(snapshot)
            if own:
                # filters, blend modes, the other formats, transparency: our own renderer
                return written(renderexport.export(snapshot, out, (fmt["width"], fmt["height"]), fps, first, last, opts,
                                                   progress, cache, cancelled, spec, stage, on_picture))
            r = written(mlt_export(progress))
            if spec.get("stems"):
                stage(tr("分軌音檔"))
                r = dict(r, stems=renderexport.stems(snapshot, out, fps, first, last, spec["stems"], cache,
                                                     cancelled))
            return r

        def mlt_export(progress):
            stage(tr("建立 MLT 文件"))
            xml = build.build(snapshot, cache, os.path.join(cache, "export.mlt"),   # originals, no proxies
                              size=(fmt["width"], fmt["height"]), fps=fps)
            enc = gpu.mlt_video_opts(opts, (fmt["width"], fmt["height"]))
            reached = [0.0]

            def encoded(p):
                reached[0] = p
                progress(p)

            # MLT hands no pictures over: the frame it has reached is drawn again beside it
            side = renderexport.SidePicture(snapshot, (fmt["width"], fmt["height"]), fps,
                                            lambda: first + min(count - 1, int(reached[0] * count)),
                                            lambda: not self.preview_lock.on, send_picture, cache)
            try:
                return mlt_encode(xml, enc, encoded)
            finally:
                side.stop()

        def mlt_encode(xml, enc, progress):
            for attempt in ([enc] if enc else []) + [None]:          # NVENC first; x264 if it fails
                check()
                stage(tr("編碼（NVENC / GPU）") if attempt else tr("編碼（x264 / CPU）"))
                eng = EngineClient(16, 16)        # its own process; the preview stays usable
                running["engine"] = eng
                try:
                    check()                       # (取消 while the engine was starting)
                    r = eng.export(xml, out, progress, threads=os.cpu_count() or 4,
                                   **{"in": first, "out": last}, **dict(opts, **(attempt or {})))
                except RuntimeError:
                    check()                       # a killed engine is a 取消, not a reason to try x264
                    if attempt is None:
                        raise
                    continue
                finally:
                    running["engine"] = None
                    eng.close()
                if attempt is None or (os.path.exists(out) and os.path.getsize(out) > 1024):
                    return dict(r, encoder="NVENC (GPU)" if attempt else "x264 (CPU)")

        def failed(m):
            self.end_export()
            if not cancel.is_set():
                QMessageBox.critical(self, tr("匯出失敗"), m)
                return
            if f.kind != "sequence" and os.path.isfile(out):          # the half-written file is no use
                try:
                    os.remove(out)
                except OSError:
                    pass
            if running["why"]:
                peak = tr("，KiaseCut 記憶體最高 {v}").format(v=sysmem.gb(prog.peak)) if prog.peak else ""
                QMessageBox.warning(self, tr("已自動取消匯出"),
                                    tr("{why}\n\n已完成 {v} 幀{peak}。").format(why=running['why'], v=prog.count_text(), peak=peak))
            else:
                self.statusBar().showMessage(tr("已取消匯出（{v} 幀）").format(v=prog.count_text()), 6000)

        def done(r):
            self.end_export()
            extra = ("\n\n" + "\n".join(r["errors"])) if r.get("errors") else ""
            enc = tr("，{encoder}").format(encoder=r['encoder']) if r.get("encoder") else ""
            what = (tr("{width}×{height}，{fps:g} fps{enc}").format(width=fmt['width'], height=fmt['height'], fps=fps, enc=enc) if dlg.format().has_video
                    else enc.lstrip(tr("，", "list")))
            stems = (tr("\n分軌音檔 {n} 個：{v}").format(n=len(r['stems']), v=renderexport.stems_dir(out)) if r.get("stems")
                     else tr("\n沒有可分軌的聲音") if spec.get("stems") else "")
            made = r.get("done", out)
            size = (sum(e.stat().st_size for e in os.scandir(made) if e.is_file()) if os.path.isdir(made)
                    else os.path.getsize(made) if os.path.isfile(made) else None)
            n = last - first + 1
            facts = [tr("耗時 {elapsed:.0f} 秒").format(elapsed=r['elapsed'])]
            if f.has_video and r["elapsed"] > 0:
                facts.append(tr("平均 {v:.1f} 幀/秒（{n:,} 幀）").format(v=n / r['elapsed'], n=n))
            if size is not None:
                facts.append(tr("檔案 {v}").format(v=sysmem.gb(size)))
            if prog.peak:
                facts.append(tr("記憶體最高 {v}").format(v=sysmem.gb(prog.peak)))
            QMessageBox.information(self, tr("匯出完成"), f"{made}\n{what}{stems}\n" + tr("，", "list").join(facts) + extra)

        self.begin_export(prog)
        self.run_task(work, done, failed, show_progress)

    def export_compound_stills(self, picks):
        """匯出圖片 in the compound list. picks: [(compound id, the clip showing it, or None: the compound itself)]."""
        comps = self.proj.get("compounds", {}) if self.proj else {}
        self.export_stills([((c or {}).get("name") or comps[k].get("name"), comps[k], c) for k, c in picks if k in comps])

    def export_stills(self, items):
        """批量匯出靜態片段: a picture file for each of items [(name, static compound, the clip showing it or None)],
        named after it, in a folder picked in the dialog."""
        if not self.proj or not items:
            return
        folder = (self.default_export_dir() or workspace.exports_dir(self.root)) if self.root else os.path.join(os.path.expanduser("~"), "Pictures")
        try:
            last = json.loads(self.settings().value("still_spec", "") or "{}")
        except (TypeError, ValueError):
            last = {}
        names = renderexport.still_names([name for name, _comp, _clip in items])
        sizes = {(comp["width"], comp["height"]) for _name, comp, _clip in items}
        dlg = StillDialog(self, folder, *(next(iter(sizes)) if len(sizes) == 1 else (0, 0)), last, batch=names)
        if dlg.exec() != QDialog.Accepted:
            return
        out, _size, alpha, bg, quality, st = dlg.options()
        if not out:
            return
        outs = [os.path.join(out, name + st["format"]) for name in names]
        there = sum(map(os.path.exists, outs))
        if there and QMessageBox.question(self, dlg.title, tr("資料夾裡已經有 {n} 個同名的檔案，要覆寫嗎？").format(n=there),
                                          QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.settings().setValue("still_spec", json.dumps(st))
        k = st["scale"]
        jobs = [(name, path, (max(1, round(comp["width"] * k)), max(1, round(comp["height"] * k))),
                 renderexport.static_view(self.proj, comp, clip))
                for name, path, (_n, comp, clip) in zip(names, outs, items)]
        cache = self.cache_dir()

        def work(progress):
            os.makedirs(out, exist_ok=True)
            made, problems = 0, []
            for i, (name, path, size, (view, t)) in enumerate(jobs):
                progress(i + 1)
                try:                                      # (one that fails does not stop the rest)
                    soundmeter.require(view, cache)
                    errors = renderexport.still(view, t, size, path, alpha, bg, quality, cache)
                    made += 1
                    if errors:
                        problems.append(tr("{name}：{n} 個片段畫不出來").format(name=name, n=len(errors)))
                except Exception as exc:
                    problems.append(f"{name}：{exc}")
            return made, problems

        def show_progress(i):
            self.statusBar().showMessage(tr("匯出靜態片段圖片 {i} / {n}…").format(i=int(i), n=len(jobs)))

        def done(result):
            made, problems = result
            said = tr("已匯出 {n} 張圖片：{out}").format(n=made, out=out)
            self.statusBar().showMessage(said, 6000)
            if problems:
                QMessageBox.warning(self, dlg.title, said + "\n\n" + "\n".join(problems[:20]))

        self.run_task(work, done, lambda m: QMessageBox.warning(self, dlg.title, m), show_progress)

    # -- settings ---------------------------------------------------------------------------------
    def export_node_graph(self):
        """匯出節點圖: the graph open in the node editor as an SVG or PNG file (node_export.py), drawn in tiles."""
        from . import node_export
        from .node_export_dialog import NodeExportDialog
        ed = self.nodes
        if not ed.eid or not ed.view.items_by_id:
            self.statusBar().showMessage(tr("節點編輯器沒有打開的節點圖"), 4000)
            return
        name = (ed.tab_names.get(ed.tab_key) if ed.tab_key is not None else "") or tr("節點圖")
        name = re.sub(r'[\\/:*?"<>|\n]+', "_", name).strip() or "nodes"
        folder = (self.default_export_dir() or workspace.exports_dir(self.root)) if self.root else os.path.join(os.path.expanduser("~"), "Pictures")
        try:
            last = json.loads(self.settings().value("node_export_spec", "") or "{}")
        except (TypeError, ValueError):
            last = {}
        dlg = NodeExportDialog(self, ed, os.path.join(folder, name), last)
        if dlg.exec() != QDialog.Accepted:
            return
        opts = dlg.options()
        out = opts.pop("path")
        if not out:
            return
        if os.path.exists(out) and QMessageBox.question(self, dlg.title, tr("「{name}」已經存在，要覆蓋嗎？").format(name=os.path.basename(out)),
                                                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.settings().setValue("node_export_spec", json.dumps(dlg.remembered()))
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            done = node_export.export(ed, out, opts, title=name)
        except Exception as exc:                          # (a full disk, a folder it may not write in...)
            self.statusBar().showMessage(tr("匯出節點圖失敗：{exc}").format(exc=exc), 8000)
            return
        finally:
            QApplication.restoreOverrideCursor()
        if done is None:
            self.statusBar().showMessage(tr("節點編輯器沒有打開的節點圖"), 4000)
            return
        self.statusBar().showMessage(tr("已匯出節點圖：{out}").format(out=out), 8000)

    def export_still(self):
        """截取並匯出當下幀: the frame at the playhead (of the open level) as a picture file."""
        if not self.proj:
            return
        view = json.loads(json.dumps(self.view()))
        view["fps"] = self.proj["fps"]
        name = workspace.project_name(self.path) if self.path else "KiaseCut"
        stamp = clock_code(self.playhead_us(), self.fps).replace(":", "-")
        folder = (self.default_export_dir() or workspace.exports_dir(self.root)) if self.root else os.path.join(os.path.expanduser("~"), "Pictures")
        try:
            last = json.loads(self.settings().value("still_spec", "") or "{}")
        except (TypeError, ValueError):
            last = {}
        dlg = StillDialog(self, os.path.join(folder, f"{name} {stamp}.png"), view["width"], view["height"], last)
        if dlg.exec() != QDialog.Accepted:
            return
        out, size, alpha, bg, quality, st = dlg.options()
        if not out:
            return
        self.settings().setValue("still_spec", json.dumps(st))
        t = self.playhead_us()
        cache = self.cache_dir()

        def work(_progress):
            os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
            soundmeter.require(view, cache)
            pathfollow.resolve(view)
            return renderexport.still(view, t, size, out, alpha, bg, quality, cache)

        def done(errors):
            self.statusBar().showMessage(tr("已匯出目前畫面：{out}").format(out=out) + (tr("（{n} 個片段畫不出來）").format(n=len(errors)) if errors else ""),
                                         6000)

        self.run_task(work, done, lambda m: QMessageBox.warning(self, tr("匯出目前畫面"), m))

    def documents_dir(self):
        if sys.platform == "android" and androidfs.documents():          # (the shared Documents folder, where the user can find projects)
            return androidfs.documents()
        return QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or os.path.expanduser("~")

    def app_root(self):
        """設定 > 根資料夾: where the Library, new projects, autosaves, layouts and tools go unless
        set apart (Documents/KiaseCut to start with)."""
        s = self.settings().value("root_dir")
        return library.norm(str(s)) if s else os.path.join(self.documents_dir(), userlib.APP_FOLDER).replace("\\", "/")

    def autosave_folder(self):
        s = self.settings().value("autosave_dir")
        return library.norm(str(s)) if s else recovery.folder_in(self.app_root())

    def default_library_root(self):
        return os.path.join(self.app_root(), "Library").replace("\\", "/")

    def library_root(self):
        s = self.settings().value("library_dir")
        return library.norm(str(s)) if s else self.default_library_root()

    def default_cache_base(self):
        """Where project caches go by default (設定 > 緩存位置 > 預設): the user's cache folder."""
        base = QStandardPaths.writableLocation(QStandardPaths.GenericCacheLocation)   # (~/.cache, AppData/Local/cache)
        return os.path.join(base, "KiaseCut", "projects").replace("\\", "/")

    def cache_mode(self):
        m = str(self.settings().value("cache_mode", workspace.CACHE_DEFAULT))
        return m if m in workspace.CACHE_MODES else workspace.CACHE_DEFAULT

    def cache_custom(self):
        d = self.settings().value("cache_custom_dir")
        return library.norm(str(d)) if d else ""

    def cache_base_of(self, mode, custom):
        """The folder project caches go in for a 緩存位置 choice; None: in the project (Cache/)."""
        if mode == workspace.CACHE_PROJECT:
            return None
        return custom if mode == workspace.CACHE_CUSTOM and custom else self.default_cache_base()

    def set_cache_base(self, base):
        """Cache in a new place from now on (what was cached stays where it was)."""
        if base == self.cache_base:
            return
        self.cache_base = base
        if self.proj is not None:
            if self.timeline.peaks is not None:
                self.timeline.peaks.dir = os.path.join(self.cache_dir(), "peaks")
            self.rebuild()                            # the player's sound cache follows

    def project_cache_dirs(self):
        """Every folder the open project's cache can be in (in the project, in the default place, in the folder
        picked in 設定)."""
        if not self.root:
            return [self.cache_dir()]
        return workspace.cache_dirs(self.root, workspace.cache_id(self.proj, self.root),
                                    [self.default_cache_base(), self.cache_custom()])

    def open_cache_folder(self):
        """Show the folder the project's cache goes into now."""
        if self.proj is None:
            return
        where = self.cache_dir()
        os.makedirs(where, exist_ok=True)
        self.reveal_path(where)

    def clear_project_cache(self):
        """Delete the open project's cache wherever it is (in the project, in the default place,
        in the folder picked in 設定): it is made again when needed."""
        if self.proj is None:
            return
        dirs = self.project_cache_dirs()
        size = sum(workspace.folder_size(d) for d in dirs if os.path.isdir(d))
        if not size:
            self.statusBar().showMessage(tr("這個專案沒有緩存"), 4000)
            return
        if not questions.question(self, "clear_cache", tr("清除專案緩存"),
                            tr("要刪除這個專案的緩存（{v}）嗎？\n波形、聲音、文字和遮罩的圖片、代理圖片會在需要時重新產生，素材和專案不受影響。").format(v=workspace.show_size(size))):
            return
        freed = workspace.clear_cache(dirs)
        self.status.folder_changed()
        self.statusBar().showMessage(tr("已清除專案緩存（{v}）").format(v=workspace.show_size(freed)), 4000)

    def autosave_min(self):
        try:
            return max(1, int(self.settings().value("autosave_min", 5)))
        except (TypeError, ValueError):
            return 5

    def autosave_limit(self):
        """How many autosave files are kept."""
        try:
            return max(1, int(self.settings().value("autosave_limit", recovery.LIMIT)))
        except (TypeError, ValueError):
            return recovery.LIMIT

    def ram_cache_settings(self):
        """RAM 預覽快取 as 設定 has it: {ram_cache, ram_idle, ram_share (%)}."""
        s = self.settings()
        on = lambda k: str(s.value(k, True)).lower() not in ("false", "0")
        try:
            share = min(75, max(5, int(s.value("ram_share", 25))))
        except (TypeError, ValueError):
            share = 25
        return {"ram_cache": on("ram_cache"), "ram_idle": on("ram_idle"), "ram_share": share}

    def cache_limit_gb(self):
        """設定 > 緩存大小上限 in GB (0: none)."""
        try:
            return min(9999, max(0, int(self.settings().value("cache_limit", cachelimit.DEFAULT_GB))))
        except (TypeError, ValueError):
            return cachelimit.DEFAULT_GB

    def apply_cache_limit(self):
        cachelimit.limit_bytes = self.cache_limit_gb() << 30
        cachelimit.say = lambda text: self.taskCall.emit(lambda t: self.statusBar().showMessage(t, 15000), text)
        cachelimit.maybe_trim(self.cache_dir(), force=True)

    def apply_ram_cache(self):
        v = self.ram_cache_settings()
        self.player.worker.set_cache(v["ram_cache"], v["ram_idle"], v["ram_share"] / 100)

    def default_export_dir(self):
        """設定 > 匯出預設位置 ("" = each project's Exports folder)."""
        return str(self.settings().value("export_dir") or "")

    def snap_default(self):
        return str(self.settings().value("snap_default", True)).lower() not in ("false", "0")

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
        dlg.exec()
        if any(rescale):
            self.restart_for_scale()

    def apply_settings(self, v, offer_restart=True):
        """Use the settings dialog's values v (SettingsDialog.values()): write them and put them in effect. Whether 界面縮放
        changed (offer_restart: then offer to restart now)."""
        s = self.settings()
        if v["root"] and v["root"] != self.app_root():
            s.setValue("root_dir", v["root"])
        s.setValue("autosave_dir", v["autosave_dir"])
        if v["project_dir"] != str(s.value("project_dir") or ""):
            s.setValue("project_dir_chosen", True)
        s.setValue("project_dir", v["project_dir"])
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
        for k in ("ram_cache", "ram_idle", "ram_share"):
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
        if v["library"] != (self.ulib.root if self.ulib else None) and v["library"] != getattr(self, "library_moving", None):
            self.change_library_root(v["library"], v["copy_library"])
        if scale_changed and offer_restart:
            self.restart_for_scale()
        return scale_changed

    def restart_for_scale(self):
        """界面縮放 only takes hold as the program starts: offer to start it again now, with the project that is open."""
        if self.tasks:
            QMessageBox.information(self, tr("界面縮放"), tr("有工作正在進行（匯出、載入…），所以沒有重新開啟。\n"
                                    "新的縮放比例下次開啟程式時生效。"))
            return
        ans = QMessageBox.question(self, tr("界面縮放"), tr("要現在重新開啟程式，讓新的縮放比例生效嗎？\n"
                                   "（未儲存的修改會先問你要不要儲存，開著的專案會再開起來。）"))
        if ans != QMessageBox.Yes:
            return
        if self.dirty:
            if not self.maybe_save():
                return
            self.dirty = False                           # (the answer was 不儲存: closing is not asked again)
        args = ["-m", "kiasecut"] + ([self.path] if self.path and os.path.exists(self.path) else [])
        self.close()
        if self.closing:                                 # (closed: the new program starts when this one is gone)
            winjob.start_detached(sys.executable, args)

    def change_library_root(self, new, copy):
        old = self.ulib.root if self.ulib else None
        if copy and old and library.within(new, old):
            QMessageBox.warning(self, "Library", tr("新的位置不能放在目前的 Library 資料夾裡面。"))
            return
        prog = None
        if copy and old and os.path.isdir(old):
            prog = QProgressDialog(tr("複製 Library…"), None, 0, 0, self)
            prog.setWindowModality(Qt.WindowModal)
            prog.setMinimumDuration(0)

        def work(_progress):
            if prog is not None:
                shutil.copytree(old, new, dirs_exist_ok=True)

        self.library_moving = new                        # (a second 套用 while it copies does not start it again)

        def done(_r):
            self.library_moving = None
            if prog is not None:
                prog.close()
            self.settings().setValue("library_dir", new)
            was = self.ulib.root if self.ulib else None
            if not self.apply_library_root(new):
                return
            new_ = self.ulib.root                  # (the folder 選擇其他目錄… chose, if the one asked for was not there)
            if was and self.proj:                  # clips that use Library files follow it
                library.retarget(self.proj, was, new_, True)
                self.paths_changed([(was, new_, True)], "變更 Library 位置")
            self.statusBar().showMessage(tr("Library 已改為 {new}").format(new=new_), 5000)

        def failed(msg):
            self.library_moving = None
            if prog is not None:
                prog.close()
            QMessageBox.critical(self, tr("無法複製 Library"), msg)

        self.run_task(work, done, failed)

    # -- the user's Library -----------------------------------------------------------------------
    def apply_library_root(self, root):
        def attempt(folder):
            os.makedirs(folder, exist_ok=True)
            userlib.ensure_layout(folder)

        root = missing_folder.settle(self, "Library", library.norm(root), attempt)
        if root is None:
            return False
        if root != library.norm(self.library_root()):        # (another folder chosen: it becomes the Library)
            self.settings().setValue("library_dir", root)
        project.LIBRARY_ROOT = root
        self.ulib = userlib.UserLibrary(root)
        self.ul_prober = userlib.Prober(root)
        self.ulpanel.set_root(root)
        for page in self.mine_pages.values():
            page.set_root(root)
        os.makedirs(userlib.transitions_dir(root), exist_ok=True)
        if self.library_transitions_page.widget is not None:
            self.library_transitions_page.widget.set_root(root)
        for key, _ in userlib.CATEGORIES:
            self.ulpanel.panels[key].set_library(self.ulib.lib(key))
        self.refresh_user_filters()
        self.watch_userlib()
        self.request_ul_sync(0)
        return True

    def watch_userlib(self):
        old = self.ul_watcher.directories()
        if old:
            self.ul_watcher.removePaths(old)
        if self.ulib and os.path.isdir(self.ulib.root):
            root = self.ulib.root
            dirs = [d for d, _, _ in os.walk(root) if not any(p.startswith(".") for p in d[len(root):].split(os.sep))]
            self.ul_watcher.addPaths(dirs)

    def request_ul_sync(self, delay=500):
        if self.ulib:
            self.ul_timer.start(delay)

    def sync_userlib(self):
        """Read the Library folder (off the UI thread) and make the panel match it."""
        if not self.ulib:
            return
        if self.ul_busy:
            self.request_ul_sync(300)
            return
        self.ul_busy, ulib, epoch, prober = True, self.ulib, self.ul_epoch, self.ul_prober
        known = {key: library.known_paths(ulib.proj(key)) for key, _ in userlib.CATEGORIES}

        def work(_p):
            return {key: ulib.scan(key, prober, known[key]) for key, _ in userlib.CATEGORIES}

        def done(res):
            self.ul_busy = False
            if self.ulib is not ulib:
                return
            if epoch != self.ul_epoch:                    # one of our own file operations came in between
                self.request_ul_sync(100)
                return
            for key, r in res.items():
                if ulib.apply(key, r):
                    self.ulpanel.panels[key].set_library(ulib.lib(key))
                    if key == "soundpresets":
                        self.refresh_sound_presets()
            self.refresh_user_filters()
            self.watch_userlib()

        def failed(msg):
            self.ul_busy = False
            self.statusBar().showMessage(tr("整理 Library 失敗：{msg}").format(msg=msg), 6000)

        self.run_task(work, done, failed)

    def path_presets(self):
        """[(name, path)] of the Library's 效果預設 that hold a 路徑效果 (the path effect menu's 我的預設)."""
        out = []
        for it in sorted(self.ulib.lib("presets")["items"], key=lambda i: i["name"].lower()):
            try:
                with open(it["path"], encoding="utf-8") as fh:
                    if fx.PATHFX in {e.get("filter") for e in json.load(fh).get("effects") or []}:
                        out.append((it["name"], it["path"]))
            except (OSError, ValueError, AttributeError):
                continue
        return out

    def use_preset_on(self, ids, path):
        """A 效果預設's effects put on clips ids, one undo step."""
        try:
            effects = userlib.load_preset(path)
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(tr("讀不到效果預設：{exc}").format(exc=exc), 5000)
            return
        self.apply(tr("套用效果預設") + many(ids), lambda lvl: [edit.put_effect(lvl, cid, e) for cid in ids for e in effects])

    def refresh_user_filters(self):
        if not self.ulib:
            return
        mine = []
        for it in sorted(self.ulib.lib("filters")["items"], key=lambda i: i["name"].lower()):
            mine.append((fx.get(it["path"]).name or it["name"], it["path"]))
        self.effects.set_user_filters(mine)
        self.effects.set_path_presets(self.path_presets())
        self.nodes.set_user_filters(mine)
        self._user_filters = mine
        if self.vfx_page.widget is not None:
            self.vfx.set_user_filters(mine)
        if self.prewarm is not None:
            self.prewarm.user_filters([path for _name, path in mine])

    def ul_item(self, key, ident):
        return next((it for it in self.ulib.lib(key)["items"] if it["id"] == ident), None)

    def ul_do(self, key, fn, label):
        """A file operation in the Library: done on the disk at once (not part of undo)."""
        try:
            result = fn()
        except (edit.EditError, OSError, shutil.Error) as exc:
            QMessageBox.warning(self, label, str(exc))
            return False, None
        finally:
            self.ul_epoch += 1
            self.ulpanel.panels[key].set_library(self.ulib.lib(key))
            if key == "soundpresets":
                self.refresh_sound_presets()
            self.refresh_user_filters()
            self.watch_userlib()
        return True, result

    def ul_paths_changed(self, pairs, label):
        """Library files were renamed / moved: clips that use them follow."""
        if not pairs:
            return
        if self.proj:
            for old, new, is_dir in pairs:
                library.retarget(self.proj, old, new, is_dir)
            self.paths_changed(pairs, label)
        self.request_ul_sync(300)

    def ul_new_folder(self, key, parent):
        name, ok = QInputDialog.getText(self, tr("新資料夾"), tr("名稱"), text=tr("新資料夾"))
        if ok:
            self.ul_do(key, lambda: library.make_folder(self.ulib.proj(key), self.ulib.mirror(key), name, parent), "新資料夾")

    def ul_rename(self, key, ident):
        proj = self.ulib.proj(key)
        target = library.folder(proj, ident) if ident.startswith("f") else library.item(proj, ident)
        name, ok = inplace.ask_name(self, target["name"])
        if ok:
            _ok, pairs = self.ul_do(key, lambda: library.rename_on_disk(proj, self.ulib.mirror(key), ident, name), "重新命名")
            self.ul_paths_changed(pairs, "重新命名 Library 檔案")

    def ul_move(self, key, ident, to_folder):
        proj = self.ulib.proj(key)
        _ok, pairs = self.ul_do(key, lambda: library.move_on_disk(proj, self.ulib.mirror(key), ident, to_folder), "移動")
        self.ul_paths_changed(pairs, "移動 Library 檔案")

    def ul_delete(self, key, idents):
        proj = self.ulib.proj(key)
        folders = any(i.startswith("f") for i in idents)
        what = tr("資料夾和裡面所有的檔案") if folders else tr("檔案")
        gone = set()
        for ident in idents:
            if ident.startswith("f"):
                gone |= {it["path"] for it in library.lib(proj)["items"] if it.get("folder") in library.descendants(proj, ident)}
            else:
                gone.add(library.item(proj, ident)["path"])
        used = 0
        if self.proj:
            for c in project.all_clips(self.proj):
                used += bool(c.get("media") and c["media"]["path"] in gone)
                used += sum(1 for e in c.get("effects") or [] if e["filter"] in gone)
        note = tr("\n\n目前的專案有 {used} 個地方用到，刪除後它們會找不到檔案。").format(used=used) if used else ""
        text = tr("要刪除這個{what}嗎？").format(what=what) if len(idents) == 1 else tr("要刪除這 {n} 個項目（{what}）嗎？").format(n=len(idents), what=what)
        if not questions.question(self, "delete_library", tr("刪除"), tr("{text}它們會被移到資源回收筒。\n（Library 是所有專案共用的）{note}").format(text=text, note=note)):
            return

        def run():
            for ident in idents:
                library.delete_on_disk(proj, self.ulib.mirror(key), ident, self.trash)
        ok, _ = self.ul_do(key, run, "刪除")
        if ok:
            if self.proj:
                self.after_edit("刪除 Library 檔案")
            self.request_ul_sync(300)

    def ul_reveal(self, key, ident):
        target = self.ulib.mirror(key)
        select = False
        if ident:
            proj = self.ulib.proj(key)
            if ident.startswith("f"):
                target = library.folder_dir(proj, self.ulib.mirror(key), ident)
            else:
                target, select = library.item(proj, ident)["path"], True
        self.reveal_path(target, select)

    def reveal_path(self, target, select=True):
        """Show a file in the file manager (a folder: open it)."""
        if not os.path.exists(target):
            return
        if os.path.isdir(target):
            QDesktopServices.openUrl(QUrl.fromLocalFile(target))
        elif select and sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", target.replace("/", "\\")])
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(target)))

    IMPORT_FILTERS = {
        "videos": N_("影片 (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.flv *.wmv *.ts *.mts)"),
        "images": N_("圖片 (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff *.svg)"),
        "sounds": N_("音效 (*.mp3 *.wav *.m4a *.aac *.flac *.ogg *.opus *.wma)"),
        "filters": N_("GLSL 效果 (*.glsl)"), "textstyles": N_("文字樣式 (*.json)"), "compounds": N_("複合片段 (*.kccomp)"),
        "presets": N_("效果預設 (*.kcfx)"), "soundpresets": N_("聲音效果預設 (*.kcsfx)"), "shapes": N_("向量圖形 (*.kcpath)")}

    def ul_import(self, key, folder):
        files, _ = QFileDialog.getOpenFileNames(self, tr("加入 Library"), "", self.IMPORT_FILTERS[key] + ";;All files (*)")
        if files:
            self.ul_add_files(key, files, folder)

    def ul_drop(self, key, paths, folder):
        self.ul_add_files(key, userlib.expand(paths), folder)

    def ul_add_files(self, key, files, folder):
        """Copy files into the Library (sorted into their own category; into `folder` of the open
        tab's category). Files that are already in the Library stay where they are."""
        todo = {}
        for f in files:
            cat = userlib.category_for(f, prefer=key)
            if cat is not None and not userlib.inside(f, self.ulib.root):
                todo.setdefault(cat, []).append(f)
        if not todo:
            self.statusBar().showMessage(tr("沒有可以加入的檔案（或它們已經在 Library 裡了）"), 4000)
            return
        ulib = self.ulib
        dests = {cat: library.folder_dir(ulib.proj(cat), ulib.mirror(cat), folder if cat == key else None)
                 for cat in todo}

        def work(progress):
            n = sum(len(v) for v in todo.values())
            done = 0
            for cat, fs in todo.items():
                library.import_copy(ulib.mirror(cat), fs, dests[cat])
                done += len(fs)
                progress(done / n)
            return True

        def done(_r):
            self.ul_epoch += 1
            self.request_ul_sync(0)
            self.show_library_category(key if key in todo else next(iter(todo)))
            self.statusBar().showMessage(tr("已加入 {v} 個檔案到 Library").format(v=sum(len(v) for v in todo.values())), 4000)

        self.run_task(work, done, lambda m: QMessageBox.critical(self, tr("加入失敗"), m),
                      lambda p: self.statusBar().showMessage(tr("複製中… {v}%").format(v=int(p * 100))))

    def ul_use_files(self, files, place):
        """Files that are in the Library are used where they are: onto the timeline when
        dropped there (place = (track id, start us, across)), else just shown in the Library."""
        items = []
        for f in files:
            it = self.ulib.item_for_path(f)
            if it["kind"] in ("image", "video", "audio"):
                items.append(it)
        if not items:
            return
        cat = userlib.category_of(items[0]["path"], self.ulib.root)
        if cat in dict(userlib.CATEGORIES):
            self.show_library_category(cat)
        if place is None:
            self.statusBar().showMessage(tr("{n} 個檔案已經在 Library 裡，不需要複製到專案").format(n=len(items)), 5000)
            return
        track_id, start, across = place
        self._select_new(self.apply_root("加入 Library 素材", lambda root: library.place_items(
            self.container(root), items, track_id or None, start, across), select=lambda cs: cs[-1]["id"]))

    def ul_menu(self, key, menu, ident):
        if not ident or ident.startswith("f"):
            return
        it = self.ul_item(key, ident)
        if it is None:
            return
        if key == "filters":
            menu.addAction(tr("放成效果片段（播放頭位置）"), lambda: self.add_filter_clip(it["path"]))
            menu.addAction(tr("套用到選取的片段"), lambda: self.apply_filter_to_selected(it["path"]))
            menu.addAction(tr("用編輯器開啟（改完存檔就會更新）"), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(it["path"])))
        elif key == "compounds":
            menu.addAction(tr("放到播放頭"), lambda: self.place_library_compound(it["path"], "", self.edge_us()))
        elif key == "presets":
            menu.addAction(tr("套用到選取的片段"), lambda: self.use_effect_preset(it["path"], "", None, clip_ids=True))
            menu.addAction(tr("放成效果片段（播放頭位置）"), lambda: self.use_effect_preset(it["path"], "", self.edge_us(),
                                                                                  clip_ids=False))
        elif key == "soundpresets":
            menu.addAction(tr("套用到選取的片段"), lambda: self.use_sound_preset(it["path"]))
        elif key == "shapes":
            menu.addAction(tr("放到播放頭"), lambda: self.place_library_shape(it["path"], "", self.edge_us()))
        elif key == "textstyles":
            menu.addAction(tr("套用到選取的文字"), lambda: self.apply_text_style(it["path"], new_if_none=False))
            menu.addAction(tr("用這個樣式新增文字"), lambda: self.apply_text_style(it["path"], force_new=True))

    # -- filters ----------------------------------------------------------------------------------
    def _fill_filter_menu(self, menu, fn):
        menu.clear()
        box = searchbox.install(menu, lambda ref: fn(ref), tr("搜尋效果…"))
        menu.addAction(tr("節點效果（用節點編輯器組合）"), lambda: fn(fx.GRAPH))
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
                sub.addAction(said, lambda _=False, ref=ref: fn(ref))
                box.add(shown, said, ref, also=(cat, name))
        menu.addSeparator()
        mine = menu.addMenu(tr("我的效果（Library）"))
        n = 0
        for it in sorted(self.ulib.lib("filters")["items"], key=lambda i: i["name"].lower()) if self.ulib else []:
            name = fx.get(it["path"]).name
            mine.addAction(name, lambda _=False, p=it["path"]: fn(p))
            box.add(tr("我的效果"), name, it["path"], also=("我的效果", name))
            n += 1
        if not n:
            mine.addAction(tr("（Library 的「效果」頁還沒有檔案）")).setEnabled(False)
        searchbox.finish(box)

    def add_filter_clip(self, ref, track_id="", start_us=None, effect=None):
        """A filter as a clip of its own: it works on everything below it while it lasts (with
        effect: a copy of that one, settings and all)."""
        if not self.proj:
            return
        start = self.edge_us() if start_us is None else start_us
        self.apply("新增效果片段", lambda lvl: edit.add_filter_clip(lvl, ref, start, track_id=track_id or None,
                                                                 effect=effect, own_track=self.editing_static()),
                   select=lambda c: c["id"])

    def add_vfx_filter_clip(self, vid, track_id="", start_us=None):
        """A VFX Node dropped on an empty place: a filter clip that uses it."""
        if not self.proj:
            return
        start = self.edge_us() if start_us is None else start_us
        self.apply_root("新增效果片段", lambda root: edit.add_vfx_filter_clip(
            root, vid, start, track_id=track_id or None, own_track=self.editing_static(), level=self.container(root)),
            select=lambda c: c["id"])

    def on_sound_fx_dropped(self, payload, cid):
        """A sound effect or preset from the 聲音效果預設 panel dropped on a clip with sound: added to its own effects (all the selected ones when
        it is one of them)."""
        try:
            entries = json.loads(payload)
        except ValueError:
            return
        ids = list(self.timeline.selected_ids) if cid in self.timeline.selected_ids else [cid]
        targets = [("clip", i) for i in ids if soundedit.sounding(edit.find(self.container(), i)[1])]
        if targets:
            self.apply("套用聲音效果預設", soundedit.add_presets, targets, entries)

    def use_sound_preset(self, path, track_id="", start_us=None):
        """A 聲音效果預設 of the Library: its effects added to the clip with sound it was dropped on (track_id, start_us), else to the
        selected ones."""
        level = self.container()
        hit = next((c for t in level["tracks"] if track_id and t["id"] == track_id for c in t["clips"]
                    if start_us is not None and c["start_us"] <= start_us < edit.end(c)), None)
        chosen = self.timeline.selected_clips_primary_first()
        clips = chosen if hit is None or any(c["id"] == hit["id"] for c in chosen) else [hit]
        targets = [("clip", c["id"]) for c in clips if soundedit.sounding(c)]
        if not targets:
            self.statusBar().showMessage(tr("先在時間軸選一個有聲音的片段"), 4000)
            return
        try:
            entries = userlib.load_sound_preset(path)
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(tr("讀不了這個預設：{why}").format(why=exc), 6000)
            return
        self.apply("套用聲音效果預設", soundedit.add_presets, targets, entries)
        self.panels.show("effects")

    def refresh_sound_presets(self, changed=False):
        """The lists of 聲音效果預設 read the Library again (changed: from here - the Library's own list as well)."""
        for page in (self.clip_sound, getattr(self, "audio_page", None)):
            if page is not None:
                page.library.refresh()
        if changed:
            self.ul_epoch += 1
            self.request_ul_sync(0)

    def on_filter_dropped(self, payload, cid, track_id, start_us):
        """A filter dragged from the VFX tab, or an effect from the effects panel (a copy with
        its settings): onto a clip it joins that clip's effects (all the selected ones when it is
        one of them), elsewhere it becomes a filter clip."""
        vid = dropped_vfx(payload)
        if vid and not cid:
            self.add_vfx_filter_clip(vid, track_id, start_us)
            return
        ref, effect, _src = ("", None, None) if vid else dropped_fx(payload)
        if not cid:
            self.add_filter_clip(ref, track_id, start_us, effect)
            return
        sel = self.timeline.selected_ids
        ids = [c["id"] for c in self.timeline.selected_clips_primary_first()
               if c["type"] in edit.VISUAL] if cid in sel else [cid]
        if cid not in ids:                                   # (a selected layer inside a group is not on the level's rows:
            ids = [cid]                                      # dropping on it must not do nothing)
        if vid:
            self.add_vfx_to(ids, vid)
            self.panels.show("effects")
            return
        self.apply("複製效果" if effect else "新增效果", lambda lvl: [edit.put_effect(lvl, k, effect or ref) for k in ids])
        self.panels.show("effects")

    def effect_dropped(self, ids, payload, index):
        """Something dropped among the effects of clips ids (the main one's, the others alike) at
        place index: one of its own effects moves there, any other effect is copied there, a
        filter of the VFX tab is added there - in each of them (批量)."""
        vid = dropped_vfx(payload)
        if vid:
            self.add_vfx_to(ids, vid)
            return
        ref, effect, src = dropped_fx(payload)
        try:
            c = edit.find(self.container(), ids[0])[1]
        except (edit.EditError, IndexError):
            return
        mine = [e["id"] for e in c.get("effects") or []]
        if effect and src == ids[0] and effect["id"] in mine:
            if index not in (mine.index(effect["id"]), mine.index(effect["id"]) + 1):     # (where it is)
                self.fx_each("調整效果順序", ids, effect["id"],
                             lambda lvl, cid, e: edit.move_effect_to(lvl, cid, e, index))
        else:
            self.apply((tr("複製效果") if effect else tr("新增效果")) + many(ids),
                       lambda lvl: [edit.put_effect(lvl, cid, effect or ref, index) for cid in ids])

    def effect_swapped(self, ids, eid, payload):
        """A filter or an effect dropped with Alt onto effect eid of clips ids: that effect (and the
        alike ones of the others, 批量) becomes it, keeping its values when the parameters line up
        (edit.swap_filter)."""
        if dropped_vfx(payload):
            return
        ref, effect, _src = dropped_fx(payload)
        if effect and effect["id"] == eid:
            return
        kept = []
        self.fx_each("替換效果", ids, eid, lambda lvl, cid, e: kept.append(edit.swap_filter(lvl, cid, e, effect or ref)))
        if kept:
            self.statusBar().showMessage(tr("參數位置相同，沿用原本的參數") if all(kept) else
                                         (tr("參數不同，改用拖過來的效果的設定") if effect else tr("參數不同，改用新效果的預設值")), 4000)

    def effects_dropped(self, ids, payload):
        """A filter or an effect (a copy with its settings) dropped in the effects panel while
        the selected clips' effects are not alike: it replaces them all (add_effects_to)."""
        vid = dropped_vfx(payload)
        if vid:
            self.add_vfx_to(ids, vid)
            return
        ref, effect, _src = dropped_fx(payload)
        self.add_effects_to(ids, [effect or ref], "複製效果" if effect else "新增效果")

    def use_effect_preset(self, path, track_id, start_us, clip_ids=None):
        """效果預設: its effects added to the selected picture clips (clip_ids True; None: when some
        are selected and it was not dropped on a track), else a filter clip carrying them all at
        start_us (the playhead when None)."""
        try:
            effects = userlib.load_preset(path)
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(tr("讀不到效果預設：{exc}").format(exc=exc), 5000)
            return
        ids = [c["id"] for c in self.timeline.selected_clips_primary_first() if c["type"] in edit.VISUAL]
        if clip_ids is None:
            clip_ids = bool(ids) and not track_id
        if clip_ids:
            if not ids:
                self.statusBar().showMessage(tr("先在時間軸選一個畫面片段"), 4000)
                return
            self.apply("套用效果預設", lambda lvl: [edit.put_effect(lvl, cid, e) for cid in ids for e in effects])
            self.panels.show("effects")
            return
        start = self.edge_us() if start_us is None else start_us

        def fn(lvl):
            c = edit.add_filter_clip(lvl, effects[0]["filter"], start, track_id=track_id or None, effect=effects[0],
                                     own_track=self.editing_static())
            for e in effects[1:]:
                edit.put_effect(lvl, c["id"], e)
            return c
        self.apply("新增效果片段", fn, select=lambda c: c["id"])

    def save_effect_preset(self, folder, effects=None, default_name=None):
        """存選取片段的效果: the selected clip's effects, as they are, as a 效果預設 in the Library (effects: these
        instead - a node effect saved from the node editor)."""
        if effects is None:
            c = next((k for k in self.timeline.selected_clips_primary_first() if k.get("effects")), None)
            if c is None:
                self.statusBar().showMessage(tr("先在時間軸選一個有效果的片段"), 5000)
                return
            effects = c["effects"]
        if not self.ulib:
            self.statusBar().showMessage(tr("先開啟專案，Library 才找得到"), 5000)
            return
        name, ok = QInputDialog.getText(self, tr("存成效果預設"), tr("名稱"), text=default_name or tr("我的效果", "name"))
        if not ok or not name.strip():
            return
        base = library.folder_dir(self.ulib.proj("presets"), self.ulib.mirror("presets"), folder)
        try:
            userlib.save_preset(base, name.strip(), effects, self.ulib.root)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("存成效果預設"), str(exc))
            return
        self.ul_epoch += 1
        self.request_ul_sync(0)
        self.show_library_category("presets")
        self.statusBar().showMessage(tr("已存到 Library > 效果預設：{v}").format(v=name.strip()), 4000)

    def save_node_preset(self, eid):
        """存成自定效果 in the node editor: this node effect (graph, settings, pictures) as a 效果預設."""
        cid = self.node_clip()
        if not cid:
            return
        e = next((x for x in edit.find(self.container(), cid)[1].get("effects") or [] if x["id"] == eid), None)
        if e is not None:
            self.save_effect_preset("", [e])

    def apply_filter_to_selected(self, ref):
        ids = [c["id"] for c in self.timeline.selected_clips_primary_first() if c["type"] in edit.VISUAL]
        if not ids:
            self.statusBar().showMessage(tr("先在時間軸選一個畫面片段（圖片、影片、文字、複合片段）"), 4000)
            return
        self.apply("新增效果", lambda lvl: [edit.add_effect(lvl, cid, ref) for cid in ids])
        self.panels.show("effects")

    # -- VFX Nodes (project.py _share_vfx): node effects many clips share ----------------------------------
    def add_vfx_to(self, ids, vid):
        """新增效果 > 節點效果 on clips ids: a use of VFX Node vid, or ("" ) of a new blank one, named first."""
        if not self.proj:
            return
        name = None
        if not vid:
            name, ok = QInputDialog.getText(self, tr("新增 VFX Node"), tr("名稱"),
                                            text=f"VFX Node {len(self.proj.get('vfx_nodes') or {}) + 1}")
            if not ok or not name.strip():
                return

        def fn(root):
            v = vid or edit.new_vfx_node(root, name)
            level = self.container(root)
            return [edit.add_vfx_effect(root, cid, v, level=level) for cid in ids]
        self.apply_root(tr("新增效果") + many(ids), fn)

    def save_effect_as_vfx(self, eid):
        """存成 VFX Node: the selected clip's node effect eid becomes a VFX Node of the project (and this clip uses it)."""
        sel = self.timeline.selected_clips_primary_first()
        if len(sel) != 1 or not self.proj:
            return
        cid = sel[0]["id"]
        name, ok = QInputDialog.getText(self, tr("存成 VFX Node"), tr("名稱"), text=f"VFX Node {len(self.proj.get('vfx_nodes') or {}) + 1}")
        if ok and name.strip():
            self.apply_root("存成 VFX Node", lambda root: edit.vfx_from_effect(root, cid, eid, name, level=self.container(root)))

    def merge_effects_dialog(self):
        """合併成節點: ask which of the selected clip's effects become one node effect."""
        sel = self.timeline.selected_clips_primary_first()
        c = sel[0] if len(sel) == 1 else None
        effects = (c or {}).get("effects") or []
        if not effects:
            self.statusBar().showMessage(tr("先選一個有效果的片段"), 4000)
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("合併成節點效果"))
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(tr("選要合併的效果：照它們現在的順序接成一個節點效果（輸入 → … → 輸出），放在第一個被選的效果的位置。")))
        boxes = []
        for e in effects:
            why = edit.merge_problem(e)
            box = QCheckBox(fx.words(fx.get(e["filter"]), fx.label(e["filter"])) + (tr("　（不能合併：{why}）").format(why=why) if why else ""))
            box.setEnabled(why is None)
            box.setChecked(why is None)
            lay.addWidget(box)
            boxes.append((box, e["id"]))
        share = QCheckBox(tr("同時存成 VFX Node（專案裡共用，之後可以直接拖到別的片段上）"))
        name = QLineEdit(f"VFX Node {len(self.proj.get('vfx_nodes') or {}) + 1}")
        name.setEnabled(False)
        share.toggled.connect(name.setEnabled)
        lay.addWidget(share)
        lay.addWidget(name)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if dlg.exec() != QDialog.Accepted:
            return
        ids = [eid for box, eid in boxes if box.isChecked()]
        if not ids:
            return
        cid = c["id"]
        if not share.isChecked():
            self.apply("合併成節點效果", lambda lvl: edit.merge_effects(lvl, cid, ids))
            return

        def fn(root):
            level = self.container(root)
            e = edit.merge_effects(level, cid, ids)
            edit.vfx_from_effect(root, cid, e["id"], name.text(), level=level)
        self.apply_root("合併成節點效果", fn)

    def selected_visual_ids(self):
        return [c["id"] for c in self.timeline.selected_clips_primary_first() if c["type"] in edit.VISUAL]

    def apply_vfx_to_selected(self, vid):
        ids = self.selected_visual_ids()
        if not ids:
            self.statusBar().showMessage(tr("先在時間軸選一個畫面片段（圖片、影片、文字、複合片段）"), 4000)
            return
        self.add_vfx_to(ids, vid)
        self.panels.show("effects")

    def select_vfx_use(self, vid):
        """Select the first clip that uses VFX Node vid, and open the node editor on it."""
        if vfxtree.is_tree(self.proj["vfx_nodes"].get(vid)):
            return self._select_group_use(vid)
        use = next(iter(project.vfx_uses(self.proj).get(vid) or ()), None)
        if use is None:
            self.statusBar().showMessage(tr("還沒有片段在用這個 VFX Node：先套用到一個片段"), 4000)
            return
        c, e = use
        level = self.container()
        if all(k["id"] != c["id"] for k in project.walk_clips(level["tracks"])):
            self.statusBar().showMessage(tr("它用在別的時間線或複合片段裡：先打開那裡"), 5000)
            return
        self.timeline.select(c)
        self.open_node_editor(e["id"])

    def _select_group_use(self, vid):
        """A VFX Node of the group kind: select a clip with a group node of it, open the node editor there and go inside."""
        level = self.container()
        here = {k["id"] for k in project.walk_clips(level["tracks"])}
        elsewhere = False
        for c in project.all_clips(self.proj):
            for e in c.get("effects") or ():
                if e.get("graph") and not e.get("vfx"):
                    gid = next((i for i in vfxtree._tops(e["graph"]) if e["graph"]["nodes"][i]["vfx"] == vid), None)
                    if gid is None:
                        continue
                    if c["id"] not in here:
                        elsewhere = True
                        continue
                    self.timeline.select(c)
                    self.open_node_editor(e["id"])
                    self.nodes.enter(gid)
                    return
        self.statusBar().showMessage(tr("它用在別的時間線或複合片段裡：先打開那裡") if elsewhere
                                     else tr("還沒有片段在用這個 VFX Node：先套用到一個片段"), 5000)

    def rename_vfx(self, vid):
        m = (self.proj.get("vfx_nodes") or {}).get(vid)
        if m is None:
            return
        name, ok = QInputDialog.getText(self, tr("重新命名 VFX Node"), tr("名稱"), text=m["name"])
        if ok and name.strip():
            self.apply_root("重新命名 VFX Node", edit.rename_vfx_node, vid, name)

    def new_vfx_folder(self, parent):
        if not self.proj:
            return
        name, ok = QInputDialog.getText(self, tr("新資料夾"), tr("名稱"), text=tr("新資料夾"))
        if ok:
            self.apply_root("新資料夾", edit.add_vfx_folder, name, parent)

    def rename_vfx_folder(self, fid):
        name, ok = inplace.ask_name(self, edit.vfx_folder(self.proj, fid)["name"])
        if ok:
            self.apply_root("重新命名資料夾", edit.rename_vfx_folder, fid, name)

    def delete_vfx_folder(self, fid):
        f = edit.vfx_folder(self.proj, fid)
        if questions.question(self, "delete_vfx_folder", tr("刪除資料夾"),
                              tr("刪除資料夾「{name}」？\n裡面的項目會移到上一層。").format(name=f["name"])):
            self.apply_root("刪除資料夾", edit.delete_vfx_folder, fid)

    def delete_vfx(self, vid):
        n = len(project.vfx_uses(self.proj).get(vid) or ())
        if questions.question(self, "delete_vfx_node", tr("刪除 VFX Node"),
                              tr("刪除這個 VFX Node？") + (tr("\n{n} 個使用它的片段會各自留下一份節點效果。").format(n=n) if n else "")):
            self.apply_root("刪除 VFX Node", edit.delete_vfx_node, vid)

    def vfx_effect(self, vid):
        """VFX Node vid as an effect (what a 效果預設 file keeps): its graph, sources and the values uses start at."""
        m = self.proj["vfx_nodes"][vid]
        e = fx.new_effect(fx.GRAPH, "")
        e.update(graph=m["graph"], sources=m.get("sources") or {})
        e["params"].update(m.get("params") or {})
        return e

    def save_vfx_to_library(self, vid):
        m = (self.proj.get("vfx_nodes") or {}).get(vid)
        if m is not None:
            self.save_effect_preset("", [self.vfx_effect(vid)], m["name"])

    def import_vfx_from_library(self):
        """從 Library 匯入: a node effect of a 效果預設 file becomes a VFX Node of the project."""
        if not self.ulib or not self.proj:
            self.statusBar().showMessage(tr("先開啟專案，Library 才找得到"), 5000)
            return
        items = sorted(self.ulib.lib("presets")["items"], key=lambda it: it["name"])
        if not items:
            self.statusBar().showMessage(tr("Library 的「效果預設」還沒有檔案：先在 VFX Node 上按右鍵 > 存到 Library"), 5000)
            return
        menu = Menu(self)
        for it in items:
            menu.addAction(os.path.splitext(it["name"])[0], lambda _=False, it=it: self._import_vfx(it))
        menu.exec(QCursor.pos())

    def _import_vfx(self, it):
        try:
            nodes = [e for e in userlib.load_preset(it["path"]) if e.get("filter") == fx.GRAPH]
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(tr("讀不到效果預設：{exc}").format(exc=exc), 5000)
            return
        if not nodes:
            self.statusBar().showMessage(tr("這個預設裡沒有節點效果"), 4000)
            return
        base = os.path.splitext(it["name"])[0]

        def fn(root):
            for i, e in enumerate(nodes):
                edit.new_vfx_node(root, base if len(nodes) == 1 else f"{base} {i + 1}", e["graph"], e.get("sources") or {}, e["params"])
        self.apply_root("從 Library 匯入 VFX Node", fn)
        self.panels.show("vfx")
        self.browsers["vfx"].set_source("project")

    def add_effects_to(self, ids, whats, label=N_("新增效果")):
        """Filters or effects (put_effect's) added to each of clips ids (批量: the picture clips of
        a selection), one undo step; when the clips' effects are not the same filters in the same
        order, they replace all of them."""
        level = self.container()
        if len({tuple(e["filter"] for e in edit.find(level, cid)[1].get("effects") or []) for cid in ids}) > 1:
            self.apply(tr("覆寫效果") + many(ids), lambda lvl: [edit.replace_effects(lvl, cid, whats) for cid in ids])
        else:
            self.apply(tr(label, "undo") + many(ids), lambda lvl: [edit.put_effect(lvl, cid, w) for cid in ids for w in whats])

    def fx_targets(self, ids, group):
        """[(clip id, its group)] for an effect's group (fx:<id> / fxmask:<id> / fxmix:<id>) of clip ids[0] in
        each of clips ids: the same filter at the same place (same_group), where it has it."""
        level = self.container()
        try:
            first = edit.find(level, ids[0])[1]
        except (edit.EditError, IndexError):
            return []
        out = []
        for cid in ids:
            try:
                g = same_group(first, edit.find(level, cid)[1], group)
            except edit.EditError:
                continue
            if g is not None:
                out.append((cid, g))
        return out

    def fx_each(self, label, ids, eid, fn):
        """fn(level, clip id, its effect id) for effect eid of clip ids[0] and the alike ones of
        the other clips ids (批量), as one undo step."""
        targets = self.fx_targets(ids, "fx:" + eid)

        def each(level):
            for cid, g in targets:
                fn(level, cid, g.split(":", 1)[1])

        self.apply(tr(label, "undo") + many(targets), each)

    # -- the node editor (節點): one clip's node effect, every change an undo step ------------------------
    def node_clip(self):
        """The clip the node editor shows: the only one selected."""
        sel = self.timeline.selected_clips_primary_first()
        if not sel:                                              # (nothing picked: the editor still shows its clip)
            kept = self._nodes_kept(sel)
            return kept["id"] if kept else None
        return sel[0]["id"] if self._nodes_shared(sel) else None

    def node_tab_requested(self, key):
        """A tab of the node editor: select a clip that has that graph (on the open timeline or compound) and show it."""
        found = None
        if self.proj:
            for c in project.walk_clips(self.container()["tracks"]):
                found = next(((c, e) for e in c.get("effects") or () if e.get("filter") in fx.GRAPHS and node_editor.tab_key(c, e) == key), None)
                if found:
                    break
        if found is None:
            self.statusBar().showMessage(tr("它用在別的時間線或複合片段裡：先打開那裡"), 5000)
            self.nodes.restore_tab()
            self.nodes._tabs_sig = None
            self.nodes.refresh_tabs()
            return
        c, e = found
        self.timeline.select(c)
        self.open_node_editor(e["id"])

    def node_tab_menu(self):
        """The + of the node editor's tabs: 新增 VFX Node (on the selected clips) first, then the project's VFX Nodes."""
        if not self.proj:
            return
        menu = Menu(self)
        menu.addAction(tr("新增 VFX Node"), self.new_vfx_in_editor)
        menu.addSeparator()
        for vid, m in (self.proj.get("vfx_nodes") or {}).items():
            menu.addAction(m["name"], lambda _=False, vid=vid: self.select_vfx_use(vid))
        menu.exec(self.nodes.tab_add.mapToGlobal(self.nodes.tab_add.rect().bottomLeft()))

    def new_vfx_in_editor(self):
        ids = self.selected_visual_ids()
        if not ids:
            self.statusBar().showMessage(tr("先在時間軸選一個畫面片段（圖片、影片、文字、複合片段）"), 4000)
            return
        self.add_vfx_to(ids, "")
        try:
            es = [e for e in edit.find(self.container(), ids[0])[1].get("effects") or [] if e.get("filter") == fx.GRAPH]
        except (KeyError, StopIteration, edit.EditError):
            return
        if es:
            self.open_node_editor(es[-1]["id"])

    def rename_vfx_tab(self, key):
        """Double-click on the tab of a VFX Node in the node editor: its name, one undo step."""
        vid = key[len("vfx:"):]
        m = ((self.proj or {}).get("vfx_nodes") or {}).get(vid)
        if m is None:
            return
        name, ok = inplace.ask_name(self, m["name"], self.nodes.tab_anchor(key))
        if ok and name.strip():
            self.apply_root("重新命名 VFX Node", edit.rename_vfx_node, vid, name)

    def open_node_editor(self, eid):
        self.panels.show("nodes")
        self.nodes.show_clip(self.timeline.selected_clips_primary_first()[0], eid)

    def on_node_add(self, eid, node, x, y):
        cid = self.node_clip()
        node = dict(node)
        dropped = node.pop("drop", False)                       # (from the 節點選擇器: put down where it was let go, not stuck to the pointer)
        if cid:
            made = []
            def add(lvl):
                nid = edit.add_graph_node(lvl, cid, eid, node, x, y)
                pair = edit.graph_of(lvl, cid, eid)["nodes"][nid].get("pair")
                made[:] = [nid] + ([pair] if pair else [])      # (a zone: its two ends together)
            self.apply("新增節點", add)
            if made and not dropped:
                self.nodes.carry(made)                         # (stuck to the pointer till a click, as Blender's)

    def on_node_remove(self, eid, ids):
        cid = self.node_clip()
        if cid:
            self.apply("刪除節點", lambda lvl: [edit.remove_graph_node(lvl, cid, eid, n) for n in ids
                                               if n in edit.graph_of(lvl, cid, eid)["nodes"]])     # (a zone's other end may be gone with it)

    def on_node_connect(self, eid, src, dst, socket, out=""):
        cid = self.node_clip()
        if cid:
            self.apply("連接節點", lambda lvl: edit.connect_graph(lvl, cid, eid, src, dst, socket, out))

    def on_node_relink(self, eid, src, dst, socket, out, old_dst, old_socket):
        cid = self.node_clip()
        if cid:
            self.apply("連接節點", lambda lvl: edit.relink_graph(lvl, cid, eid, src, dst, socket, out, old_dst, old_socket))

    def on_node_expose(self, eid, src, dst, socket):
        cid = self.node_clip()
        if cid:
            self.apply("新增效果參數", lambda lvl: edit.expose_graph_param(lvl, cid, eid, src, dst, socket))

    def on_node_item(self, eid, nid, action, sock, name, src, out):
        cid = self.node_clip()
        if cid:
            label = {"add": tr("新增選項"), "rename": tr("重新命名選項"), "remove": tr("刪除選項"), "insert": tr("接進列表"),
                     "place": tr("調整列表順序")}.get(action, tr("移動選項"))
            self.apply(label, lambda lvl: edit.node_item(lvl, cid, eid, nid, action, sock, name, src, out))

    def bake_vector_node(self, eid, nid):
        """轉成路徑片段: what vector node nid of node effect eid draws at the playhead becomes 路徑 clips (one for every outline it
        has, with its colours): the node graph stays as it is, the clips are real paths to edit."""
        cid = self.node_clip()
        level = self.container()
        clip = next((c for c in project.walk_clips(level["tracks"]) if c["id"] == cid), None) if cid else None
        if clip is None or not any(e.get("id") == eid for e in clip.get("effects") or ()):
            return
        W, H = level.get("width") or self.proj["width"], level.get("height") or self.proj["height"]
        t = min(max(self.edge_us() - clip["start_us"], 0), max(clip["duration_us"] - 1, 0))
        view = {"width": W, "height": H, "fps": self.proj["fps"], "duration_us": clip["start_us"] + clip["duration_us"],
                "tracks": [{"id": "_", "kind": "video", "clips": [dict(clip, start_us=0)]}], "compounds": self.proj.get("compounds", {})}

        def job():
            if getattr(self, "_thumb_renderer", None) is None:
                self._thumb_renderer = render.Renderer(self._thumb_video)
            try:
                return self._thumb_renderer.bake_vector(view, t / US * self.proj["fps"], W, H, eid, nid)
            finally:
                self._thumb_renderer.errors.clear()
        if getattr(self, "_thumb_pool", None) is None:
            from concurrent.futures.thread import ThreadPoolExecutor
            self._thumb_pool = ThreadPoolExecutor(1, "layer thumbnails")
        try:
            with gpu.ui_lock:
                got = self._thumb_pool.submit(job).result()
        except Exception:
            got = []
        items = [(paths, pentool.hex_of(lay.fill or lay.stroke), pentool.look_of(lay)) for lay, qpath in got
                 if (paths := pentool.paths_of_qpath(qpath))]
        if items:                                        # (all of them one undo step)
            self.add_path_clips(items, tr("轉成路徑"))
        else:
            self.statusBar().showMessage(tr("轉成路徑片段：這個節點現在沒有東西"), 4000)

    def on_node_add_exposed(self, eid, kind):
        cid = self.node_clip()
        if cid:
            self.apply("新增效果參數", lambda lvl: edit.add_exposed_param(lvl, cid, eid, kind))

    def on_node_remove_exposed(self, eid, name):
        cid = self.node_clip()
        if cid:
            self.apply("刪除效果參數", lambda lvl: edit.remove_exposed_param(lvl, cid, eid, name))

    def on_node_exposed_edited(self, eid, name, fields):
        cid = self.node_clip()
        if cid:
            self.apply("修改效果參數", lambda lvl: edit.edit_exposed_param(lvl, cid, eid, name, fields),
                       merge=("exposed", cid, eid, name, tuple(fields)))

    def on_node_exposed_moved(self, eid, name, delta):
        cid = self.node_clip()
        if cid:
            self.apply("移動效果參數", lambda lvl: edit.move_exposed_param(lvl, cid, eid, name, delta))

    def on_node_cut(self, eid, pairs):
        cid = self.node_clip()
        if cid:
            self.apply("切斷連線", lambda lvl: [edit.disconnect_graph(lvl, cid, eid, dst, sock) for dst, sock in pairs])

    def on_node_insert(self, eid, nid, x, y, src, dst, socket, out):
        cid = self.node_clip()
        if cid:
            def do(lvl):
                edit.move_graph_nodes(lvl, cid, eid, {nid: (x, y)})
                edit.insert_graph_node(lvl, cid, eid, nid, src, dst, socket, out)
            self.apply("把節點放進連線", do)

    def node_sounds(self):
        """[(level id, name, [(channel id, label)])] a 聲音來源 node can hear: every timeline and compound."""
        kinds = {"track": tr("軌道　"), "bus": tr("Bus　"), "master": ""}
        return [(kid, comp.get("name") or kid, [(i, kinds[kind] + name) for i, kind, name in soundmeter.channels(comp)])
                for kid, comp in (self.proj.get("compounds") or {}).items() if not comp.get("static")]

    def on_node_rack(self, eid, nid, name, kind):
        cid = self.node_clip()
        if cid:
            self.fx_each("全局參數節點", [cid], eid, lambda lvl, c, e: edit.set_graph_rack(lvl, c, e, nid, name, kind))

    def node_canvases(self):
        """[(compound id, name)] whose canvas a 畫布解析度 node can read (besides the clip's own and the project's): the compounds and timelines;
        not a group, which has no canvas of its own, nor a transition."""
        return [(kid, comp.get("name") or kid) for kid, comp in ((self.proj or {}).get("compounds") or {}).items()
                if comp.get("canvas") != "parent" and comp.get("kind") != "transition" and comp.get("width") and comp.get("height")]

    def on_node_canvas(self, eid, nid, canvas):
        cid = self.node_clip()
        if cid:
            self.fx_each("畫布解析度節點", [cid], eid, lambda lvl, c, e: edit.set_graph_canvas(lvl, c, e, nid, canvas))

    def on_node_sound(self, eid, nid, level, channel):
        cid = self.node_clip()
        if cid:
            self.fx_each("聲音來源", [cid], eid, lambda lvl, c, e: edit.set_graph_sound(lvl, c, e, nid, level, channel))
            self.sound_meter.request(now=True)

    def on_node_group_socket(self, what, fn, eid, gid, *args):
        cid = self.node_clip()
        if cid and gid:
            self.apply(what, lambda lvl: fn(lvl, cid, eid, gid, *args))

    def on_node_lfo(self, eid, nid, spec):
        cid = self.node_clip()
        if cid:
            self.fx_each("LFO", [cid], eid, lambda lvl, c, e: edit.set_graph_lfo(lvl, c, e, nid, spec))

    def on_node_meter(self, eid, nid, values):
        cid = self.node_clip()
        if cid:
            self.fx_each("框選聲音", [cid], eid, lambda lvl, c, e: edit.set_graph_meter(lvl, c, e, nid, values))
            self.sound_meter.request(now=True)

    def on_node_add_linked(self, eid, node, x, y, src, out):
        """A node added where a link was let go: that link goes into its first picture input."""
        cid = self.node_clip()
        if not cid:
            return
        made = []

        def do(lvl):
            nid = edit.add_graph_node(lvl, cid, eid, node, x, y)
            made.append(nid)
            g = next(e for e in edit.find(lvl, cid)[1]["effects"] if e["id"] == eid)["graph"]
            ins = [s for s, _ in nodegraph.sockets(g["nodes"][nid]) if not s.startswith(nodegraph.PARAM)]
            if ins:
                edit.connect_graph(lvl, cid, eid, src, nid, ins[0], out)
        self.apply("新增節點", do)
        if made:
            self.nodes.carry(made)

    def on_node_add_feeding(self, eid, node, x, y, dst, socket):
        """A node added where a link dragged out of an input was let go: its output goes into that input, a constant keeping
        the value the input had."""
        cid = self.node_clip()
        if not cid:
            return
        made = []
        self.apply("新增節點", lambda lvl: made.append(edit.add_graph_node_feeding(lvl, cid, eid, node, x, y, dst, socket)))
        if made:
            self.nodes.carry(made)

    def on_node_media(self, eid, ids, paths, x, y):
        """Pictures, videos and compounds dragged into the node editor: a source node each, showing it."""
        cid = self.node_clip()
        if not cid:
            return
        found = []                                         # [(kind, what set_effect_source_media takes)]
        for ident in ids:
            if ident.startswith(textpresets.PREFIX):           # a text preset (內建素材 > 文字): a text node set the same way
                style = textpresets.fields(ident, still=True)
                if style is not None:
                    found.append(("text", style))
                continue
            if ident.startswith(assets.PREFIX):                # a built-in shape, solid or gradient (內建素材): a shape node with all its parameters
                parsed = assets.parse(ident)
                if parsed and parsed[0].cat in assets.NODE_CATS:      # (a shape, a solid or a gradient)
                    found.append(("asset", {"key": parsed[0].key, "colors": parsed[1:3]}))
                elif parsed and parsed[0].cat == "particle":         # (a 粒子 setting: a 粒子系統 node that starts with it)
                    found.append(("filter", nodegraph.particle_node(ident)))
                continue
            if ident.startswith(assets.TEST_PREFIX):
                it = self.test_picture(ident)
                if it is not None:
                    found.append(("image", self._node_media("image", it["path"], it)))
                continue
            if ident.startswith("cmp:"):
                comp = self.proj.get("compounds", {}).get(ident[4:])
                if comp is not None:
                    found.append(("compound", {"compound": (ident[4:], comp)}))
                continue
            try:
                if ident.startswith("mu"):
                    key, it = self.ulib.find(ident)
                    if it is None or key not in ("videos", "images"):
                        continue
                    path = it["path"]
                    kind = "image" if key == "images" else "video"
                    info = library.probe(path)
                else:
                    it = library.item(self.proj, ident)
                    path, kind = it.get("path"), it.get("kind")
                    info = it if it.get("width") else library.probe(path)
            except Exception:
                continue
            if kind in ("image", "video") and path:
                found.append((kind, self._node_media(kind, path, info)))
        for path in paths:
            try:
                info = library.probe(path.replace("\\", "/"))
            except Exception:
                continue
            if info.get("kind") in ("image", "video") and info.get("width"):
                found.append((info["kind"], self._node_media(info["kind"], path.replace("\\", "/"), info)))
        if not found:
            self.statusBar().showMessage(tr("節點編輯器只收圖片、影片、複合片段、內建形狀、純色、漸變色、粒子和文字"), 4000)
            return
        made = []
        level = self.nodes.level

        def do(lvl):
            for i, (kind, media) in enumerate(found):
                if kind == "text":
                    nid = edit.add_graph_node(lvl, cid, eid, {"type": nodegraph.SOURCE, "kind": "text", "preset": media, **({"group": level} if level else {})}, x + 40 * i, y + 40 * i)
                    made.append(nid)
                    continue
                if kind == "filter":
                    made.append(edit.add_graph_node(lvl, cid, eid, {**media, **({"group": level} if level else {})}, x + 40 * i, y + 40 * i))
                    continue
                if kind == "asset":
                    nid = edit.add_graph_node(lvl, cid, eid, {"type": nodegraph.SOURCE, "kind": "shape", "asset": media, **({"group": level} if level else {})}, x + 40 * i, y + 40 * i)
                    made.append(nid)
                    continue
                nid = edit.add_graph_node(lvl, cid, eid, {"type": nodegraph.SOURCE, "kind": kind, **({"group": level} if level else {})}, x + 40 * i, y + 40 * i)
                edit.set_effect_source_media(lvl, cid, eid, nid, **media)
                made.append(nid)
        self.apply("拖入節點", do)
        if made:
            self.nodes.select(made[-1])

    @staticmethod
    def _node_media(kind, path, info):
        if kind == "image":
            return {"image": (path, info.get("width"), info.get("height"))}
        return {"video": (path, info.get("width"), info.get("height"), info.get("duration_us"))}

    def on_node_group(self, eid, ids):
        cid = self.node_clip()
        if cid:
            made = []
            self.apply("群組節點", lambda lvl: made.append(edit.group_graph_nodes(lvl, cid, eid, ids)))
            if made:
                self.nodes.select(made[0])

    def on_node_ungroup(self, eid, gid):
        cid = self.node_clip()
        if cid:
            self.apply("拆開群組", lambda lvl: edit.ungroup_graph(lvl, cid, eid, gid))

    def on_node_group_renamed(self, eid, gid, label):
        cid = self.node_clip()
        if cid:
            self.apply("群組名稱", lambda lvl: edit.rename_graph_group(lvl, cid, eid, gid, label))

    def on_node_renamed(self, eid, nid, label):
        cid = self.node_clip()
        if cid:
            self.apply("節點改名", lambda lvl: edit.rename_graph_node(lvl, cid, eid, nid, label))

    def on_node_group_port(self, eid, gid, member, socket, out, name, old_member, old_socket):
        cid = self.node_clip()
        if not cid:
            return

        def do(lvl):
            if old_member:
                edit.group_unplug(lvl, cid, eid, gid, old_member, old_socket)
            edit.group_port(lvl, cid, eid, gid, member, socket=socket or None, out=out, name=name or None)
        self.apply("群組的連線", do)

    def on_node_group_unplug(self, eid, gid, member, socket, output):
        cid = self.node_clip()
        if cid:
            self.apply("群組的連線", lambda lvl: edit.group_unplug(lvl, cid, eid, gid, member or None, socket or None, output))

    def on_node_viewer(self, eid, nid, out):
        cid = self.node_clip()
        if cid:
            self.apply("預覽節點", lambda lvl: edit.set_graph_viewer(lvl, cid, eid, nid or None, out))

    def on_node_paste(self, eid, data, x, y):
        cid = self.node_clip()
        if cid:
            made = []
            self.apply("貼上節點", lambda lvl: made.extend(edit.paste_graph_nodes(lvl, cid, eid, data, x, y, self.nodes.level or None)))
            if made:
                self.nodes.carry(made)

    def on_node_frame(self, eid, nid, change):
        cid = self.node_clip()
        if cid:
            self.apply("編輯框架", lambda lvl: edit.set_graph_frame(lvl, cid, eid, nid, **change))

    def on_node_used_only(self, eid, nid, on):
        cid = self.node_clip()
        if cid:
            self.apply("參數輸入只列出用到的參數" if on else "參數輸入列出所有參數", lambda lvl: edit.set_graph_node_used_only(lvl, cid, eid, nid, on))

    def on_node_width(self, eid, nid, width):
        cid = self.node_clip()
        if cid:
            self.apply("調整節點寬度", lambda lvl: edit.set_graph_node_width(lvl, cid, eid, nid, width))

    def on_node_lines(self, eid, nid, lines):
        cid = self.node_clip()
        if cid:
            self.apply("調整文字框高度", lambda lvl: edit.set_graph_node_lines(lvl, cid, eid, nid, lines))

    def on_node_reroute(self, eid, spots):
        cid = self.node_clip()
        if cid:
            self.apply("新增繞線點", lambda lvl: edit.add_graph_reroutes(lvl, cid, eid, spots))

    def on_node_duplicate(self, eid, ids):
        cid = self.node_clip()
        if cid:
            made = []
            self.apply("複製節點", lambda lvl: made.extend(edit.duplicate_graph_nodes(lvl, cid, eid, ids)))
            if made:
                self.nodes.carry(made, remove=False)

    def on_node_dissolve(self, eid, ids):
        cid = self.node_clip()
        if cid:
            self.apply("刪除節點（保留連線）", lambda lvl: [edit.dissolve_graph_node(lvl, cid, eid, n) for n in ids])

    def on_node_disconnect(self, eid, dst, socket):
        cid = self.node_clip()
        if cid:
            self.apply("中斷連線", lambda lvl: edit.disconnect_graph(lvl, cid, eid, dst, socket))

    def on_node_move(self, eid, positions):
        cid = self.node_clip()
        if cid:
            self.apply("移動節點", lambda lvl: edit.move_graph_nodes(lvl, cid, eid, positions))

    def on_node_mute(self, eid, ids, on):
        cid = self.node_clip()
        if cid:
            self.apply("停用節點" if on else "啟用節點", lambda lvl: [edit.mute_graph_node(lvl, cid, eid, n, on) for n in ids])

    def on_node_selected(self, eid, nid):
        """A node picked in the node editor: a picture / video / compound / track one is placed on the preview
        as a mask is (the node's own settings are in the 效果 panel)."""
        cid = self.node_clip()
        want = None
        if cid and nid:
            c = edit.find(self.container(), cid)[1]
            e = next((x for x in c.get("effects") or [] if x["id"] == eid), None)
            if e is not None and nid in (e.get("sources") or {}) and e["graph"]["nodes"].get(nid, {}).get("kind") != nodegraph.VECTOR:
                want = (eid, nid)                              # (a path node draws over the whole clip: nothing to place)
            if e is not None and gizmos.node_effect(e, nid, c) is not None:
                self.node_gizmo = (eid, nid)
            else:
                self.node_gizmo = None
        else:
            self.node_gizmo = None
        self.node_source = want
        self.node_mask_mode()

    def on_fx_param_edited(self, ids, group, key, value):
        """A value of an effect typed in the effects panel: set on the alike effect of every clip
        ids (each at its own playhead time, so keyframed ones get or edit the keyframe there)."""
        targets = self.fx_targets(ids, group)
        if not targets:
            return
        if self.take_commit([(cid, g, key, value) for cid, g in targets], "panel"):
            return
        times = self.clip_times([cid for cid, _g in targets])

        def each(level):
            for cid, g in targets:
                edit.set_param(level, cid, g, key, value, times[cid])

        self.apply(tr("調整效果") + many(targets), each, merge=("param", tuple(ids), group, key, round(times[ids[0]])))

    def on_fx_live_edit(self, ids, group, key, value):
        """An effect's value being typed or scrubbed: the preview shows it at once, on each clip."""
        self.sync.change([(cid, g, key, value) for cid, g in self.fx_targets(ids, group)], "panel")
        self.push_view()
        self.show_held()

    def on_backdrop_chosen(self, ids, on, hide):
        """套用至背景 / 隱藏本體 for clips ids (a filter clip has none)."""
        level = self.container()
        ids = [cid for cid in ids if edit.find(level, cid)[1]["type"] != "filter"]
        times = self.key_times(ids)
        self.apply((tr("套用至背景") if on else tr("取消套用至背景") if on is not None else tr("隱藏本體")) + many(ids),
                   lambda lvl: [edit.set_backdrop(lvl, cid, on, hide, times[cid]) for cid in ids])

    def browse_effect(self, ids):
        start = self.ulib.mirror("filters") if self.ulib else ""
        paths, _ = QFileDialog.getOpenFileNames(self, tr("選擇效果檔案"), str(start), tr("GLSL 效果 (*.glsl)"))
        if paths:                                   # several at once: one undo step
            self.add_effects_to(ids, [library.norm(p) for p in paths])

    def new_filter_file(self, folder):
        """A new filter file made from the template, opened in the user's editor."""
        if not self.ulib:
            return
        name, ok = QInputDialog.getText(self, tr("新增效果檔"), tr("名稱"), text=tr("我的效果", "name"))
        if not ok or not name.strip():
            return
        base = library.folder_dir(self.ulib.proj("filters"), self.ulib.mirror("filters"), folder)
        os.makedirs(base, exist_ok=True)
        dst = os.path.join(base, library.unique_name(base, workspace.safe_name(name, tr("我的效果", "name")) + ".glsl"))
        with open(fx.template_path(), encoding="utf-8") as fh:
            text = fh.read()
        text = re.sub(r"^// @filter .*", lambda _: f"// @filter {name.strip()}", text, count=1, flags=re.M)
        with open(dst, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        self.ul_epoch += 1
        self.request_ul_sync(0)
        self.show_library_category("filters")
        QDesktopServices.openUrl(QUrl.fromLocalFile(dst))
        self.statusBar().showMessage(tr("已建立效果檔，用編輯器改完存檔，預覽會自動更新（說明：Library > 效果 > 說明）"), 8000)

    def show_filter_doc(self):
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("效果寫法說明"))
        dlg.resize(760, 640)
        view = QTextBrowser()
        view.setOpenExternalLinks(True)
        try:
            with open(fx.doc_path(), encoding="utf-8") as fh:
                view.setMarkdown(fh.read())
        except OSError as exc:
            view.setPlainText(tr("找不到說明文件：{exc}").format(exc=exc))
        lay = QVBoxLayout(dlg)
        lay.addWidget(view)
        row = QHBoxLayout()
        if self.ulib:
            open_dir = QPushButton(tr("開啟 Library 的效果資料夾"))
            open_dir.clicked.connect(lambda: self.reveal_path(self.ulib.mirror("filters")))
            row.addWidget(open_dir)
        row.addStretch(1)
        close = QPushButton(tr("關閉"))
        close.clicked.connect(dlg.accept)
        row.addWidget(close)
        lay.addLayout(row)
        dlg.exec()

    def check_filters(self):
        """Compile the built-in filters and the ones in the Library; list the ones with mistakes."""
        refs = fx.builtin_refs(nodes=True) + [it["path"] for it in self.ulib.lib("filters")["items"]] if self.ulib else []
        bad = []
        for ref in refs:
            err = fx.check(ref)
            if err:
                bad.append(f"{fx.get(ref).name}\n    {err.strip().splitlines()[0] if err.strip() else err}")
        if bad:
            QMessageBox.warning(self, tr("效果檢查"), tr("{n} / {n2} 個效果有問題：\n\n").format(n=len(bad), n2=len(refs)) + "\n\n".join(bad))
        else:
            QMessageBox.information(self, tr("效果檢查"), tr("{n} 個效果都可以使用。").format(n=len(refs)))

    # -- text: styles and fonts -------------------------------------------------------------------
    def font_cache_file(self):
        return os.path.join(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation) or
                            os.path.expanduser("~"), fonts.CACHE_FILE)

    def start_font_scan(self):
        """The list saved last time at once; then, in the background, read again when the font
        files are no longer the ones it was made from (a font installed, removed or replaced)."""
        cached = fonts.load_cache(self.font_cache_file())
        if cached:
            self.font_files = cached[1]
            self.set_fonts(cached[0])
        self._read_fonts(cached[1] if cached else None)

    def rescan_fonts(self):
        """重新掃描字體: read them all again, whether or not a change shows."""
        if self.font_reading:
            return
        self.statusBar().showMessage(tr("正在重新掃描字體…"), 3000)
        self._read_fonts(None, tell=True)

    def _read_fonts(self, known, tell=False):
        cache = self.font_cache_file()
        self.font_reading = True

        def done(got):
            self.font_reading = False
            if got is None:                          # (the files are the ones the list was made from)
                return
            found, files = got
            changed = self.font_files is not None and (tell or files != self.font_files)
            self.font_files = files
            self.set_fonts(found)
            if changed:
                self.redraw_fonts()
            if tell:
                self.statusBar().showMessage(tr("找到 {n} 個字體").format(n=len(found)), 4000)

        def failed(message):
            self.font_reading = False
            self.statusBar().showMessage(tr("讀取字體失敗：{message}").format(message=message), 5000)

        self.run_task(lambda _p: fonts.refresh(cache, known, cancelled=lambda: self.closing), done, failed)

    def redraw_fonts(self):
        """The installed fonts changed while texts may already be drawn: with a stand-in for one
        that is here now, or from a file since replaced."""
        fonts.changed()
        textlayout.forget()
        vector.forget_fonts()
        mesh.forget_fonts()
        if self.proj is not None:
            self.player.worker.clear_cache()         # (the RAM preview's frames do not say which fonts drew them)
            self.rebuild()
            self.refresh_inspector()
            self.timeline.update()

    def set_fonts(self, found):
        self.fonts = found
        if getattr(self, "nodes", None) is not None:
            self.nodes.fonts = found                # (a text node's font list)
        self.inspector.set_fonts(found)
        if getattr(self, "rack_panel", None) is not None:
            self.rack_panel.set_fonts(found)
        if getattr(self, "effects", None) is not None:
            self.effects.set_fonts(found)
        self.refresh_inspector()
        if self.font_check is not None:             # a project opened before the list was read
            self.check_fonts(self.font_check)

    # 字體對應: a font the project names that this operating system does not have gets a stand-in,
    # kept per system in project["font_map"] (fonts.py)
    def font_map_here(self):
        """This system's part of the project's font map."""
        m = (self.proj or {}).get("font_map") or {}
        return dict(m.get(fonts.os_key()) or {}) if isinstance(m, dict) else {}

    def remembered_fonts(self):
        """Stand-ins chosen on this computer before (any project), offered first."""
        try:
            v = json.loads(str(self.settings().value("font_map_" + fonts.os_key(), "{}")))
        except ValueError:
            v = {}
        return v if isinstance(v, dict) else {}

    def check_fonts(self, auto=True):
        """Open 字體對應: auto (a project was opened) only when fonts are missing here, without
        waiting for an answer; from the menu also with the stand-ins already chosen. Waits for
        the list of installed fonts when it is still being read."""
        self.font_check = None
        if auto and self.font_dlg is not None:         # (one left open for another project)
            self.font_dlg.close()
        if not self.proj:
            return
        if not self.fonts:
            self.font_check = auto
            if not auto:
                self.statusBar().showMessage(tr("還在讀取這台電腦的字體清單，讀完就會打開字體對應"), 4000)
            return
        mapping = self.font_map_here()
        gone = fonts.missing(self.proj, mapping)
        known = self.remembered_fonts()
        rows = [(p, fonts.guess(p, self.fonts, known), "gone") for p in gone]
        if not auto:                                   # every font the project uses
            used = fonts.used(self.proj)
            rows += [(p, mapping[p], "mapped") for p in sorted(mapping) if p in used and p not in gone]
            rows += [(p, None, "here") for p in sorted(used) if p not in gone and p not in mapping
                     and os.path.exists(p)]
            if not rows:
                self.statusBar().showMessage(tr("專案裡還沒有文字"), 4000)
                return
        if not rows:
            return
        if self.font_dlg is not None:
            self.font_dlg.close()
        dlg = FontMapDialog(self, rows, self.fonts, fonts.usage(self.proj))
        dlg.applied.connect(self.apply_font_map)
        dlg.replaced.connect(self.replace_fonts)
        dlg.destroyed.connect(lambda *_: setattr(self, "font_dlg", None) if self.font_dlg is dlg else None)
        self.font_dlg = dlg
        dlg.show()

    def apply_font_map(self, choices):
        """字體對應 answered: {font file: stand-in, or None to forget its stand-in} for this
        system; the texts are drawn again with them. Not an edit (undo leaves it alone)."""
        if not self.proj:
            return
        mapping = self.font_map_here()
        for p, repl in choices.items():
            if repl:
                mapping[p] = repl
            else:
                mapping.pop(p, None)
        whole = self.proj.setdefault("font_map", {})
        if mapping:
            whole[fonts.os_key()] = mapping
        else:
            whole.pop(fonts.os_key(), None)
        if not whole:
            self.proj.pop("font_map", None)
        known = self.remembered_fonts()
        known.update({p: r for p, r in choices.items() if r})
        self.settings().setValue("font_map_" + fonts.os_key(), json.dumps(known, ensure_ascii=False))
        fonts.use_map(mapping)
        self.dirty = True
        self._update_title()
        self.player.worker.clear_cache()             # (the RAM preview's frames do not say which fonts drew them)
        self.rebuild()
        self.refresh_inspector()
        self.timeline.update()
        n = sum(1 for r in choices.values() if r)
        self.statusBar().showMessage(tr("已設定 {n} 個字體對應（只用在這個系統）").format(n=n), 4000)

    def replace_fonts(self, swaps):
        """字體對應's 換成: {font file: new font file} in every text of the project (an edit)."""
        n = self.apply_root("更換字體", edit.replace_fonts, swaps)
        if n:
            self.statusBar().showMessage(tr("已更換 {n} 個字體（{n2} 個文字）").format(n=len(swaps), n2=n), 4000)

    def apply_text_style(self, path, new_if_none=True, force_new=False):
        try:
            style = userlib.load_style(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("文字樣式"), tr("讀不到樣式：{exc}").format(exc=exc))
            return
        ids = [] if force_new else [c["id"] for c in self.timeline.selected_clips_primary_first() if c["type"] == "text"]
        if ids:
            self.apply("套用文字樣式", lambda lvl: [edit.apply_text_style(lvl, cid, style) for cid in ids])
        elif new_if_none or force_new:
            def make(level):
                c = edit.add_text(level, self.edge_us())
                return edit.apply_text_style(level, c["id"], style)
            self.apply("用樣式新增文字", make, select=lambda c: c["id"])
        else:
            self.statusBar().showMessage(tr("先在時間軸選一個文字片段"), 4000)

    def save_text_style(self, folder):
        clips = [c for c in self.timeline.selected_clips_primary_first() if c["type"] == "text"]
        if not clips:
            self.statusBar().showMessage(tr("先在時間軸選一個文字片段，再把它的樣式存進 Library"), 5000)
            return
        name, ok = QInputDialog.getText(self, tr("存成文字樣式"), tr("樣式名稱"), text=tr("我的樣式"))
        if not ok or not name.strip():
            return
        base = library.folder_dir(self.ulib.proj("textstyles"), self.ulib.mirror("textstyles"), folder)
        userlib.save_style(base, name.strip(), clips[0])
        self.ul_epoch += 1
        self.request_ul_sync(0)
        self.show_library_category("textstyles")
        self.statusBar().showMessage(tr("已存到 Library > 文字樣式：{v}").format(v=name.strip()), 4000)

    def save_selected_shape(self, folder):
        """The Library's 存選取的路徑: the selected path clip's drawing, as a 向量圖形."""
        clip = next((c for c in self.timeline.selected_clips_primary_first()
                     if (c.get("asset") or {}).get("family") == "path"), None)
        if clip is None or not self.ulib:
            self.statusBar().showMessage(tr("先在時間軸選一個路徑片段（用鋼筆工具畫的曲線或線）"), 5000)
            return
        name, ok = QInputDialog.getText(self, tr("存成向量圖形"), tr("名稱"), text=clip.get("name") or tr("我的路徑"))
        if not ok or not name.strip():
            return
        base = library.folder_dir(self.ulib.proj("shapes"), self.ulib.mirror("shapes"), folder)
        try:
            userlib.save_shape(base, name.strip(), clip["asset"])
        except OSError as exc:
            QMessageBox.warning(self, tr("向量圖形"), str(exc))
            return
        self.ul_epoch += 1
        self.request_ul_sync(0)
        self.show_library_category("shapes")
        self.statusBar().showMessage(tr("已存到 Library > 向量圖形：{v}").format(v=name.strip()), 4000)

    def place_library_shape(self, path, track_id="", start_us=None):
        """A 向量圖形 of the Library as a new 路徑 clip, in the middle of the canvas."""
        try:
            params = userlib.load_shape(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("向量圖形"), tr("讀不到向量圖形：{exc}").format(exc=exc))
            return
        if not self.ensure_project():
            return
        file = self.store_asset(params)
        if not file:
            return
        start = self.edge_us() if start_us is None else round(start_us)

        def fn(lvl):
            c = library.place_item(lvl, assets.item(params, file), track_id or None, start)
            c["asset"] = params
            return c
        self.apply("加入路徑", fn, select=lambda c: c["id"])

    # -- layouts (佈局) -----------------------------------------------------------------------------
    def layout_dir(self):
        return layouts.folder_in(self.app_root())

    def layout_keys(self):
        """The layouts of the 剪輯 page: the built-in ones (not 製圖: that is the 製圖 page's) and the user's."""
        return ([layouts.builtin_key(i) for i, _ in layouts.BUILTIN if i != RETOUCH]
                + [layouts.user_key(n) for n in layouts.list_user(self.layout_dir())])

    def _live_layout(self, key):
        """The panels of layout key as last left in this program, or None."""
        raw = self.settings().value("layout_live/" + key)
        if not raw:
            return None
        try:
            return layouts.unpack(json.loads(str(raw)))
        except (ValueError, TypeError):
            return None

    def keep_layout(self):
        """Remember the panels as they are now for the layout they are in (each layout keeps
        its own arrangement while switching between them, as Blender's workspaces)."""
        if self.layout_key:
            self.keep_setting("layout_live/" + self.layout_key, json.dumps(layouts.pack(self.panels.state(), self.panels.closed())))

    def start_layout(self):
        key = str(self.settings().value("layout", ""))
        self.use_layout(key if key in self.layout_keys() else layouts.builtin_key("edit"), keep=False)

    def use_layout(self, key, keep=True, fresh=False):
        """Put the panels as layout key has them: as last left (unless fresh), else as it is
        made (built in) or as its file has them (the user's)."""
        self.panels.restore_fullscreen()                 # (a maximized panel: the layout it hid is the one to keep)
        if keep:
            self.keep_layout()
        kind, _, rest = key.partition(":")
        got = None if fresh else self._live_layout(key)
        if got is None and kind == "user":
            try:
                got = layouts.read(self.layout_dir(), rest)
            except ValueError as exc:
                self.statusBar().showMessage(str(exc), 6000)
        self.panels.hints = {}
        if got is None or not self.panels.restore(*got):  # (straight to the kept one: arranging first moved every panel twice)
            self.panels.arrange(rest if kind == "builtin" else "edit")
            if got is not None:
                self.statusBar().showMessage(tr("佈局「{v}」用不了，面板照預設排").format(v=layouts.title(key)), 6000)
        self.layout_key = key
        self.keep_setting("layout", key)
        self._update_side_tabs(self.timeline.selected_clips_primary_first())
        self._fill_layout_tabs()

    def step_layout(self, d):
        keys = self.layout_keys()
        i = keys.index(self.layout_key) if self.layout_key in keys else 0
        self.use_layout(keys[(i + d) % len(keys)])

    def page_panels(self):
        """The panels of the page that is open (the 聲音 page has its own)."""
        return self.audio_page.panels if self.audio_page_open() else self.panels

    def reset_layout(self, key):
        """Layout key back as it is made (built in) or as its file has it (the user's)."""
        if self.audio_page_open():
            self.audio_page.panels.restore_fullscreen()
            self.audio_page.panels.arrange("audio")
            self.audio_page.panels.set_usable("nodes", self.audio_page.graph_shown)
            return
        self.settings().remove("layout_live/" + key)
        if key == self.layout_key:
            self.use_layout(key, keep=False, fresh=True)

    def save_layout(self):
        """The panels as they are now into the user's layout (a built-in one: into a new one)."""
        kind, _, name = (self.layout_key or "").partition(":")
        if kind != "user":
            self.save_layout_as()
            return
        self._write_layout(name)

    def save_layout_as(self):
        name, ok = QInputDialog.getText(self, tr("另存為新佈局"), tr("佈局名稱"), text=tr("我的佈局"))
        if not ok:
            return
        try:
            name = layouts.clean_name(name)
        except ValueError as exc:
            QMessageBox.warning(self, tr("另存為新佈局"), str(exc))
            return
        if name in layouts.list_user(self.layout_dir()) and not questions.question(
                self, "overwrite_layout", tr("另存為新佈局"), tr("已經有叫「{name}」的佈局，要覆寫它嗎？").format(name=name)):
            return
        self.keep_layout()                               # the one left keeps its arrangement too
        self._write_layout(name)

    def _write_layout(self, name):
        try:
            path = layouts.write(self.layout_dir(), name, self.panels.state(), self.panels.closed())
        except OSError as exc:
            QMessageBox.warning(self, tr("儲存佈局"), tr("存不了佈局：{exc}").format(exc=exc))
            return
        key = layouts.user_key(name)
        self.settings().remove("layout_live/" + key)     # the file is now how it is
        self.layout_key = key
        self.settings().setValue("layout", key)
        self._fill_layout_tabs()
        self.statusBar().showMessage(tr("已儲存佈局「{name}」：{path}").format(name=name, path=path), 5000)

    def rename_layout(self, key):
        old = key.partition(":")[2]
        i = next((k for k in range(self.layout_tabs.count()) if self.layout_tabs.tabData(k) == key), -1)
        name, ok = inplace.ask_name(self, old, (self.layout_tabs, self.layout_tabs.tabRect(i)) if i >= 0 else None)
        if not ok or name.strip() == old:
            return
        try:
            name = layouts.clean_name(name)
            layouts.rename(self.layout_dir(), old, name)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, tr("重新命名佈局"), str(exc))
            return
        new = layouts.user_key(name)
        live = self.settings().value("layout_live/" + key)
        self.settings().remove("layout_live/" + key)
        if live:
            self.settings().setValue("layout_live/" + new, live)
        if self.layout_key == key:
            self.layout_key = new
            self.settings().setValue("layout", new)
        self._fill_layout_tabs()

    def delete_layout(self, key):
        name = key.partition(":")[2]
        if not questions.question(self, "delete_layout", tr("刪除佈局"), tr("刪除佈局「{name}」？\n（它的檔案會從 KiaseCut/preset/layout 移除）").format(name=name)):
            return
        try:
            layouts.remove(self.layout_dir(), name)
        except OSError as exc:
            QMessageBox.warning(self, tr("刪除佈局"), str(exc))
            return
        self.settings().remove("layout_live/" + key)
        if self.layout_key == key:
            self.use_layout(layouts.builtin_key("edit"), keep=False)
        else:
            self._fill_layout_tabs()

    def reveal_layouts(self):
        where = self.layout_dir()
        os.makedirs(where, exist_ok=True)
        self.reveal_path(where)

    def _fill_layout_tabs(self):
        tabs = self.layout_tabs
        tabs.blockSignals(True)
        while tabs.count():
            tabs.removeTab(0)
        for key in self.layout_keys():
            i = tabs.addTab(layouts.title(key))
            tabs.setTabData(i, key)
            if key == self.layout_key:
                tabs.setCurrentIndex(i)
        tabs.blockSignals(False)

    def _layout_tab_switched(self, i):
        key = self.layout_tabs.tabData(i)
        if key and key != self.layout_key:
            QTimer.singleShot(0, lambda: self.use_layout(key))   # (not while the tab bar is switching)

    def _layout_actions(self, menu, key):
        user = key.startswith("user:")
        menu.addAction(tr("重設為檔案裡的排法") if user else tr("重設為預設排法"), lambda: self.reset_layout(key))
        if user:
            a = menu.addAction(tr("用目前的排法覆寫"), lambda: self._write_layout(key.partition(":")[2]))
            a.setEnabled(key == self.layout_key)
            menu.addAction(tr("重新命名…"), lambda: self.rename_layout(key))
            menu.addAction(tr("刪除…"), lambda: self.delete_layout(key))
        menu.addSeparator()
        menu.addAction(tr("另存為新佈局…"), self.save_layout_as)
        menu.addAction(tr("開啟佈局資料夾"), self.reveal_layouts)

    def _layout_tab_menu(self, pos):
        i = self.layout_tabs.tabAt(pos)
        menu = Menu(self)
        if i >= 0:
            self._layout_actions(menu, self.layout_tabs.tabData(i))
        else:
            menu.addAction(tr("另存為新佈局…"), self.save_layout_as)
            menu.addAction(tr("開啟佈局資料夾"), self.reveal_layouts)
        menu.exec(self.layout_tabs.mapToGlobal(pos))

    def _fill_layout_menu(self):
        m = self.layout_menu
        m.clear()
        keys = self.layout_keys()
        for key in keys:
            a = m.addAction(layouts.title(key), lambda k=key: k != self.layout_key and self.use_layout(k))
            a.setCheckable(True)
            a.setChecked(key == self.layout_key)
            if key.startswith("user:") and (len(m.actions()) == 1 or not keys[keys.index(key) - 1].startswith("user:")):
                m.insertSeparator(a)
        self._fill_layout_tabs()                         # (files added to the folder by hand)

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
        self.track_control.shutdown()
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
        self.player.shutdown()
        if getattr(self, "_thumb_engine", None) is not None:
            self._thumb_engine.close()
        for th, _task in list(self.tasks):               # background work still running: let it end
            th.quit()
            th.wait(4000)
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


def run(argv):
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
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("KiaseCut.KiaseCut")
        except Exception:
            pass
    app = QApplication(argv)
    name_application(app)                            # its data folder is "kiasecut" however the program was started
    glcurrent.install(app)                           # Qt's current GL context stays known after the program's own GL work (glcurrent.py)
    qtlang.install(app)                              # Qt's own texts (OK / Cancel / Yes…) in the interface's language
    splash.show()                                    # 啟動畫面 (splash.py)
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
    win = MainWindow()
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
    return app.exec()
