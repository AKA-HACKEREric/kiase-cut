"""Timeline view and its mouse editing.

Layout follows Jianying: the topmost layer is drawn at the top, audio tracks at the bottom.
Click to seek or select; Ctrl / Shift + click adds to or removes from the selection, dragging
on empty track space draws a selection box, and a selection moves together. Drag a clip to move it (also to another track of the same kind),
drag its edges to trim. Moves and trims snap to the playhead and to other clips' starts,
ends and keyframes, and to the beat grid of sound clips with BPM alignment on (drawn as
ticks along the clip's top, coloured by where in the beat they fall: BEAT_COLORS; lines
too close together at the zoom are neither drawn nor snapped to); a yellow line shows
where a drag has snapped. Dragging the playhead (on the ruler, or by its line anywhere
on the tracks) snaps to the same places.

Drags along time are endless (無邊界, wrapdrag.py): the pointer reaching the left or right edge
of the tracks jumps to the other one and the drag goes on, the view scrolling to keep what is
dragged (the playhead, clips, keyframes, a time selection) in sight; the middle-button view
drags wrap up and down too. The pointer hides while dragging and comes back where the drag
ended up.

Times are counted in frames of `fps`, the editor's rate (時間線精度: it can be finer than
the project's frame rate, which the export uses); clip edges land on the project's frames all the same (on_frame,
clip_fps) - the finer rate is for the playhead and keyframes. The ruler marks each frame once
they are far enough apart, and the zoom reaches 40 px per frame. With a BPM timebase (時基,
`timebase`) the ruler counts bars, beats and their parts instead of seconds, and drags and the playhead snap to its lines
as FL's grid does (_grid_line: finer as the zoom goes in; Ctrl / snapping off: not).
The drag is only drawn while it happens; the edit is requested when the mouse is released.
The wheel scrolls the tracks up and down, Shift+wheel scrolls left and right, Ctrl+wheel
zooms time around the mouse (a touchpad's two-finger scroll moves both ways at once, its
pinch zooms time; see wheel.py), the middle button drags the view. Ctrl+middle-drag zooms around
where the drag started, as in the curve editor: sideways the time, up and down the track
height (right / up: in). Alt+wheel or the toolbar slider changes the track height; dragging the line under a track header resizes that track
(a picked one: every picked track takes the same height; a double-click on the line gives them back their own)
alone. Ctrl+D clears the selection (with none, the time selection). Dragging a picture clip above the top row, or a sound clip
below the bottom row, puts it on a new track. Holding Alt while dragging clips leaves them
where they are and drops copies there instead (dupMoveRequested). Media dropped on a clip with Alt held replaces
that clip's source (the clip lights up while it would).

Transitions (轉場, transitions.py): a transition between two clips that meet shows as a block over their junction, as wide as
its overlap, in the upper part of the clips (under it their edges are grabbed as ever). A click picks it (the inspector
shows it; Delete removes it), dragging an edge changes its length - both sides with a centred one, the free side with one
that ends or starts at the junction - and its right-click menu sets the alignment and the sound's cross-fade or removes it.
Where a clip has no more material and its last / first frame is held, that part of the block is hatched. A transition
dragged in from the Library's 轉場 tab goes onto the junction nearest the pointer (shown dashed), or nowhere.

Markers (時間線標記, edit.markers_of): flags on the ruler in their own colour, with a faint line
down the tracks; M (or the ruler's right-click menu) adds one at the playhead. Hovering one
shows its name, a click goes to it, dragging moves it (snapping like the playhead), a
double-click renames it, and its right-click menu renames it, sets its colour or deletes
it (markerAction). Drags snap to markers too.

Time selection (as in FL Studio): drag with the right button anywhere on the timeline to
select a span of time (it snaps like clips do); playback then starts at its beginning and
loops inside it, and it is the range a marked export uses (入出點: I / O set its ends). Alt+X clears it, so does Ctrl+D when no
clip is selected. A right
drag that starts at either end of the selection moves only that end, the other staying where
it is; one that starts elsewhere selects anew. A right click without dragging opens the menu.

The selected clip shows its keyframes as diamonds along its bottom edge; drag one sideways
to move every keyframe at that time (it snaps to frames, the playhead and other clips'
starts, ends and keyframes), click it to go there.

Sound clips have a volume line (as in Jianying): drag it up or down to change the clip's
volume. With volume keyframes only a level stretch can be dragged - between two points of
the same volume (both move), or before the first / after the last point (that point moves);
a sloping stretch cannot. Alt+drag anywhere on the line moves all of it (every keyframe);
the keyframes are points on the line that can be dragged up / down (value) and sideways
(time). The line's height is
in dB: the top is +20 dB (1000 %), 0 dB (100 %) two thirds of the way up.

曲線變速 on the timeline (時間軸上顯示速度曲線, a clip's right-click menu, for clips with a speed curve; speed_lines,
not saved): the clip shows its speed curve in place of its volume line, in the scale of the curve's own editor
(speedcurve.y_of: 1x - or with 可倒放 0 - across the middle). Drag a point (the first and last only up and down),
double-click the line to add one, right-click a point to take it away; the edit is made on release
(speedCurveEdited), the clip's length then follows.

自動化線 (autolanes.py): lanes under a track (and under the last one, for the buses and Master) with the keyframes of its sound,
opened from the header's menu or, on the 聲音 page, its 自動化 button. The mouse in them is that module's.

Groups (群組) show as a clip with a ▸ / ▾ at its left: click it (or double-click the group) to
open or fold it. An open group's tracks lie under its track's row as lanes, its clips on them
at their times; the track grows by the most lanes any open group on it needs (nested groups
add theirs), whether the playhead is on that group or not, so heights do not jump while
playing. A lane's clips are picked, dragged (along their lane or onto another lane of the
same group, never out of it) and trimmed like any clip. Clips of the level dragged onto an
open group's lane, and media dropped there, go into that group (移入群組: intoGroupRequested,
groupDropped; the lane lights up while they would).

編輯區域 (set_matte_region): while a clip's compound mask is edited that way, the mask's
compound shows as a ghost over the clip, placed where its time runs along the clip; dragging
it sideways picks which part of the compound cuts the clip (matteOffsetLive while dragging,
matteOffsetEdited on release: the compound's time at the clip's start).

Audio and video clips show their waveform (scaled by the clip volume and fades). Track
headers have mute / solo buttons (sound), a hide button (pictures) and a padlock: a locked
track (hatched) cannot have its clips selected or grabbed, and moves and drops skip it.
The buttons stand in columns: padlock, speaker, then the eye (pictures) or S (sound); a
picture track with no sound leaves the speaker's place empty. Press a button and drag over
other tracks to set them the same way (trackPaint: one undo step). The header's menu locks,
mutes, hides or solos the selected tracks together, and its 全部軌道 does every track; each is
one item that sets it, or clears it when every one has it, as the keys H (hide), L (lock) and
M (mute, with tracks picked) do (switch_to).
Click a track header to select the track (Ctrl+click: in or out of the selection, Shift+click:
every track from the last one picked); selected tracks are deleted together (Delete, or the
header's menu), and the menu's 清除空軌道 removes every track with nothing on it. Drag a
header up or down to move its track (a picked one: every picked track of its kind, pictures
among pictures and sound among sound; a line shows where: tracksReordered); the menu's
上移 / 下移 still move one row. Picking
tracks clears the clip selection and picking clips clears the tracks'.
Drag the headers' right edge to make them wider (longer track names) or narrower; the
width (header_w) is kept in view_state with the scroll and zoom. The edge is grabbed up in the
ruler, so a clip at the very start can still be grabbed by its edge down on the tracks.
G with the mouse over the timeline (Blender's grab): the selected clips move with the pointer as when dragged, till a click
or Enter keeps them; Esc or the right button puts them back.
"""
import bisect
import copy
import itertools
import math
import os
import sys
import time
from collections import OrderedDict

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QCursor, QFont, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QPolygonF, QRegion, QStaticText, QTransform)
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QComboBox, QLineEdit, QPlainTextEdit, QScrollBar, QTextEdit, QToolTip, QWidget

from .. import build, components, curves, edit, features, project, sharedgl, shortcuts, transitions, upright, waveform
from ..importers import svg as svgfile
from ..session import Selection
from ..i18n import tr
from . import escapekey
from .. import theme
from . import appevents, habits, inertia, mousebind, touch, touchsize, viewglide, wheel
from .autolanes import AutoLanes
from .params import param_menu
from .menukeys import Menu
from .speedcurve import s_of, y_of
from .wrapdrag import WrapDrag
from . import timeline_gl

US = 1_000_000
GLIDE_SCALE = 0.5             # how far the view glides on after a middle-button drag or two fingers: half of what the other views do
MEDIA_MIME = "application/x-kiasecut-media"
SFXLIB_MIME = "application/x-kiasecut-sfxlib"     # an effect or preset of the 聲音效果預設 panel (sound_library.py)
FX_MIME = "application/x-kiasecut-fx"                # a filter dragged from the VFX tab: its ref
TRANSITION_MIME = "application/x-kiasecut-transition"   # a transition dragged from the Library's 轉場 tab: what main_window.transition_id reads (utf-8)
TX_MIN_W = 12                                        # px: a transition's block is never drawn (or grabbed) narrower
TX_DROP_PX = 48                                      # a transition dropped this near a junction goes onto it
COLORS = {"video": "#3f6585", "image": "#3f6585", "compound": "#5d5488",    # by type, muted as in
          "text": "#7c5574", "audio": "#3e7055", "filter": "#8a6f2e", "static": "#3f7378", "group": "#7a5c96",
          "component": "#4d5fa8"}                              # DaVinci Resolve
ROW_BG = theme.q("panel_alt")
theme.bind(__name__, ROW_BG=("panel_alt", "q"))
WAVE_TILE = 256                                      # waveforms are drawn in pixmaps this wide,
WAVE_BYTES = 64 << 20                                # kept up to about this much memory


# a clip is filled with its colour at this alpha and outlined in the colour itself, so even a
# light colour leaves its name readable
FILL_ALPHA = 0x50
REC_COLOR = "#e5484d"                                            # 錄音: a readied track's R, the clip being recorded
LABEL_INK, LABEL_DIM = QColor("#ffffff"), QColor("#9a9aa0")      # a clip's name, on a shown / a hidden (muted) track
LOST_COLOR = "#e0433f"          # a clip whose file is not there


ROW_SHADE = 0.3                                      # a coloured row's brightness, of its colour's


def row_color(track):
    """A track's row background: a deep shade of its colour (its hue and saturation at
    ROW_SHADE of its brightness), the dark row grey without one."""
    if not track.get("color"):
        return ROW_BG
    c = QColor(track["color"])
    return QColor.fromHsv(max(0, c.hsvHue()), c.hsvSaturation(), max(ROW_BG.value(), round(c.value() * ROW_SHADE)))


def clip_color(c, track=None):
    """A clip's colour: its own, else its track's (a coloured track colours the clips that
    keep the default), else the default for its kind."""
    return QColor(c.get("color") or (track or {}).get("color") or COLORS.get(clip_kind(c), "#555"))


def _start(c):
    return c["start_us"]


def _end(c):
    return c["start_us"] + c["duration_us"]


def span(clips, lo, hi, at=0):
    """(i, j): clips[i:j] are those of a track that reach into lo .. hi (us; at: where the track's time 0 is on the
    timeline), found by halving - a track keeps its clips in order and none inside another (a transition's overlap
    leaves their ends in order too), so a timeline of a hundred thousand clips is not walked to paint or hit a few."""
    i = bisect.bisect_left(clips, lo - at, key=_end)
    while i > 0 and _end(clips[i - 1]) >= lo - at:     # (equal ends: the first of them)
        i -= 1
    return i, bisect.bisect_right(clips, hi - at, lo=i, key=_start)


def _kind_flags(c):
    """What makes a clip show more than its bar when narrow (timeline_gl.TrackArrays)."""
    f = 0
    if c.get("type") in ("audio", "video"):
        f |= timeline_gl.SOUND
    if c.get("beat", {}).get("on"):
        f |= timeline_gl.BEAT
    if c.get("type") == "group":
        f |= timeline_gl.GROUP
    if c.get("matte_only"):
        f |= timeline_gl.MATTE
    return f


def clip_kind(c):
    """What a clip is for its colour: its type, or "static" / "component" (元件)."""
    return "component" if components.of_clip(c) else "static" if project.is_static(c) else c["type"]
RULER_H, TRACK_H, AUDIO_H, HEADER_W = 26, 34, 52, 140   # HEADER_W: the track headers' default width
SEEN_PAD = 24                                            # px round what is repainted that a clip is still drawn in (its outline's width, its soft edge)
LABEL_CHAR_W = 24                                        # (no letter of a clip's label is wider)
RULER_LABEL_W = 96                                       # (a label on the ruler is no wider: one that starts this far left of what is repainted is drawn again)
# drags along time: the pointer wraps (both ways for the view's own), the view follows the others
WRAP_MODES = {"seek", "region", "body", "start", "end", "group", "key", "matte", "vol", "volkey",
              "lane_body", "lane_start", "lane_end", "pan", "zoom", "marker", "auto_points"}
MARKER_PX = 6                                        # half a marker flag's width (and its grab distance)
HEADER_MIN, HEADER_MAX = 110, 520                          # how narrow / wide dragging makes them
BTN = 18                                             # header button size
TRACK_SWITCHES = (("locked", "鎖定軌道", "解除鎖定軌道"), ("muted", "靜音軌道", "取消靜音軌道"),   # the header menu's
                  ("hidden", "隱藏軌道", "顯示軌道"), ("solo", "獨奏軌道", "取消獨奏"))          # (flag, set, clear)
SWITCH_KEYS = {"locked": "play.lock_track", "muted": "play.marker", "hidden": "play.hide_track"}     # (their 快速鍵; M mutes with tracks picked)
CLIP_KEYS = {"copy": "edit.copy", "cut": "edit.cut", "paste": "edit.paste", "duplicate": "edit.duplicate", "rename": "edit.rename",
             "split": "edit.split", "snap_beats": "edit.snap_beats", "shuffle": "edit.shuffle", "reverse_rows": "edit.reverse_rows",
             "delete": "edit.delete", "group": "edit.group", "ungroup": "edit.ungroup", "make_compound": "edit.compound",
             "expand": "edit.expand_compound"}
#            (the clip menu's items a key does too: shortcuts.hint)
ALL_SWITCHES = {"locked": ("全部鎖定", "全部解除鎖定"), "muted": ("全部靜音", "全部取消靜音"),   # 全部軌道's
                "hidden": ("全部隱藏", "全部顯示"), "solo": (None, "全部取消獨奏")}       # (soloing all: nothing)
PAINTS = itertools.count()                           # a number for each drag over header buttons
REF_COLOR = "#e0a84a"                                # 參考 tracks: their badge and row lines
MIN_H, MAX_H = 22, 240                               # track heights
MIN_ZOOM_FLOOR = 0.005                             # px per second: the widest the timeline zooms out, whatever the project (min_zoom)
EDGE_PX, SNAP_PX, DRAG_PX = 6, 8, 3
PLAYHEAD_PX = 4                 # how near the playhead line the mouse grabs it
CACHED_LINE_MS = 250            # (GPU timeline) the RAM preview's line under the ruler is painted again this long after it changed
BEAT_PX = 5                                          # beat grid lines at least this far apart show
# beat grid lines by their place in the beat (edit.beat_grid; 0: a bar's first beat): colour,
# tick length - a bar's first beat reaches about half way down, the other beats less
BEAT_COLORS = {0: "#ffd34d", 1: "#ffd34d", 2: "#ff8a3d", 3: "#ff6bd5", 4: "#4dd2ff", 6: "#b48cff"}
BEAT_TICKS = {0: (0.55, 12, 2.5), 1: (0.3, 8, 1.8), 2: (0.24, 7, 1.5), 3: (0.2, 6, 1.4), 4: (0.2, 6, 1.4),
              6: (0.15, 5, 1.2)}                    # share of the clip's height, at least px; pen width


def level_stretch(keys, t, tol_db=0.05):
    """Indices of the keys bounding a level stretch of a volume line at clip time t: the two
    around t when they have the same volume, the first / last alone before / after them;
    None on a sloping stretch."""
    after = next((i for i, k in enumerate(keys) if k[0] > t), len(keys))
    if after == 0:
        return (0,)
    if after == len(keys):
        return (len(keys) - 1,)
    a, b = keys[after - 1][1], keys[after][1]
    db = lambda g: 20 * math.log10(g) if g > 1e-5 else -100.0
    return (after - 1, after) if abs(db(a) - db(b)) <= tol_db else None


def clock_code(us, fps):
    """mm:ss.ff, the frame number as wide as the largest one (240 per second: .000 - .239): the ruler's labels and
    file names, whatever 時間顯示格式 is."""
    s = us / US
    n = max(1, int(fps))
    if fps != n:                                         # (23.976, 29.97: frames counted 24 / 30 to a "second", as timecode is)
        n = max(1, round(fps))
        secs, f = divmod(int(round(s * fps)), n)
        return f"{secs // 60:02d}:{secs % 60:02d}.{f:0{max(2, len(str(n - 1)))}d}"
    return f"{int(s // 60):02d}:{int(s % 60):02d}.{int(round((s % 1) * fps)) % n:0{max(2, len(str(n - 1)))}d}"


def timecode(us, fps):
    """A time as 時間顯示格式 (設定 ▸ 一般) shows it: mm:ss.ff (clock_code), hh:mm:ss:ff, seconds or a frame count."""
    form = habits.state["time_format"]
    if form == "seconds":
        return tr("{s} 秒").format(s=f"{us / US:.2f}")
    if form == "frames":
        return str(int(round(us / US * fps)))
    if form == "hmsf":
        n = max(1, int(fps)) if fps == int(fps) else max(1, round(fps))
        secs, f = divmod(int(round(us / US * fps)), n)       # (23.976, 29.97: 24 / 30 frames to a "second", as timecode is)
        return f"{secs // 3600:02d}:{secs // 60 % 60:02d}:{secs % 60:02d}:{f:0{max(2, len(str(n - 1)))}d}"
    return clock_code(us, fps)


def group_menu(menu, level, skip, pick, span=None, when=None):
    """移入群組 added to menu: the level's groups but those in skip, pick(group id) of the one
    chosen. The groups at the time of span (lo, hi) come first (同時間); then 全部, a name
    each - the groups sharing one in its own menu, by their start (when(us): how a time reads)."""
    groups = []
    for gid, name in edit.group_ids(level):
        if gid not in skip:
            s = edit.abs_start(level, gid)
            groups.append((gid, name, s, s + edit.find(level, gid)[1]["duration_us"]))
    if not groups:
        return
    sub = menu.addMenu(tr("移入群組"))

    def add(m, g, text):
        m.addAction(text + (f"　{when(g[2])}" if when else ""), lambda gid=g[0]: pick(gid))
    here = sorted((g for g in groups if span and g[2] < span[1] and g[3] > span[0]), key=lambda g: g[2])
    if here and len(here) < len(groups):
        sub.addSection(tr("同時間"))
        for g in here:
            add(sub, g, g[1])
        sub.addSection(tr("全部", "timeline"))
    names = {}
    for g in groups:
        names.setdefault(g[1], []).append(g)
    for name, gs in names.items():
        if len(gs) == 1:
            add(sub, gs[0], name)
        else:
            m = sub.addMenu(tr("{name}（{n}）").format(name=name, n=len(gs)))
            for i, g in enumerate(sorted(gs, key=lambda g: g[2]), 1):
                add(m, g, name if when else f"{name} #{i}")


# 時基: how times are shown - "time" (mm:ss.ff) or "bpm" (小節.拍.格: bars, beats and the beat's
# div parts, counted from 1 at offset_us, meter beats a bar, 0: beats alone). Only shown: nothing
# snaps to it (BPM alignment of a sound clip, edit.beat_grid, is what snaps).
TIMEBASE_DEFAULT = {"kind": "time", "bpm": 120.0, "div": 4, "meter": 4, "offset_us": 0}
TIMEBASE_DIVS = (1, 2, 3, 4, 6)


def timebase_of(v):
    """A whole timebase from a saved one (anything that is not one: the default)."""
    tb = dict(TIMEBASE_DEFAULT)
    if isinstance(v, dict):
        try:
            tb.update(kind="bpm" if v.get("kind") == "bpm" else "time",
                      bpm=min(edit.BPM_MAX, max(edit.BPM_MIN, float(v.get("bpm", tb["bpm"])))),
                      div=int(v.get("div", tb["div"])), meter=int(v.get("meter", tb["meter"])),
                      offset_us=int(v.get("offset_us", 0)))
        except (TypeError, ValueError):
            return dict(TIMEBASE_DEFAULT)
        if tb["div"] not in TIMEBASE_DIVS:
            tb["div"] = TIMEBASE_DEFAULT["div"]
        if tb["meter"] not in edit.METERS:
            tb["meter"] = TIMEBASE_DEFAULT["meter"]
    return tb


def on_frames(tb, fps):
    """tb with its offset moved to the nearest frame of fps (the editor's): frames count from
    time 0, so only then do the beats fall on frames (with a whole number of frames a beat,
    精度 格/拍). The offset typed in stays as it was; this is what is shown."""
    frame = US / fps
    return dict(tb, offset_us=round(tb["offset_us"] / frame) * frame)


def beat_parts(us, tb):
    """(bar, beat, part) of a time on a BPM timebase, each from 1 (bar None without a meter);
    a time just before a line counts as the part before it. Bars before offset_us are 0, -1, ..."""
    n = math.floor((us - tb["offset_us"]) / (60 * US / tb["bpm"]) * tb["div"] + 1e-6)
    beat, part = divmod(n, tb["div"])
    if not tb["meter"]:
        return None, beat + 1, part + 1
    bar, beat = divmod(beat, tb["meter"])
    return bar + 1, beat + 1, part + 1


def beat_code(us, tb):
    """小節.拍.格 of a time (拍.格 without a meter; no 格 when beats are not split)."""
    bar, beat, part = beat_parts(us, tb)
    return ".".join(str(x) for x in (bar, beat, part if tb["div"] > 1 else None) if x is not None)


def time_text(us, fps, tb=None):
    """A time as the timebase shows it: beat_code on a BPM one (its beats on frames of fps,
    on_frames), else timecode."""
    return beat_code(us, on_frames(tb, fps)) if tb and tb.get("kind") == "bpm" else timecode(us, fps)


# 時間線用 GPU 繪圖 when the setting was never touched (not on a tablet: see preview.GL_DEFAULT - what lies under a
# QOpenGLWidget is painted again with it there)
GL_DEFAULT = sys.platform != "android"


def _gl_wanted():
    """Whether the timeline is drawn on the GPU (a QOpenGLWidget, its clips' bars in one draw: timeline_gl.py; 設定 >
    時間線用 GPU 繪圖, read once at start - it fixes the base class)."""
    if os.environ.get("KIASECUT_TIMELINE_GL", "1") == "0" or not sharedgl.widgets_supported():
        return False
    try:
        import moderngl  # noqa: F401
        from PySide6.QtCore import QSettings
        return str(QSettings("KiaseCut", "KiaseCut").value("timeline_gl", GL_DEFAULT)).lower() not in ("false", "0")
    except Exception:
        return False


try:
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
    GL_TIMELINE = _gl_wanted()
except ImportError:
    GL_TIMELINE = False
_Surface = QOpenGLWidget if GL_TIMELINE else QWidget


class PlayheadLine(QWidget):
    """The playhead's line over a timeline drawn on the GPU, as a widget of its own: moving it does not paint the timeline.
    (A GL widget is painted whole, with the painter's every call a call to the card: while playing, the timeline's paint for
    each step of the line took the card from the thread that draws the preview - on an RTX 3050 a part played at 29
    pictures a second plays at 48 with the line apart; with the timeline drawn by the processor only its strip was painted.)"""
    HALF = 4                                         # (the widget reaches this far either side of the line)

    def __init__(self, timeline):
        super().__init__(timeline)
        self.held = False                            # the mouse is on it, or drags it: lighter and thicker
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.lower()                                 # (under the scroll bars, as the painted line was)
        self.hide()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)       # (as the timeline's painter has it: the same pixels)
        p.setPen(QPen(QColor("#ff6b6d") if self.held else theme.q("danger"), 3 if self.held else 2))
        p.drawLine(self.HALF, 0, self.HALF, self.height())
        p.end()


class Timeline(_Surface):
    mouse_area = "timeline"                          # (按鍵行為: mousemap.py)
    level_stamp = None                               # fn() -> something that changes when the level's clips may have (the window's project_stamp): level_clips is kept by it
    _level_clips = (None, [])
    seekRequested = Signal(int)                      # frame
    clipSelected = Signal(object)                    # clip dict or None (the primary selection)
    groupMoveRequested = Signal(list, int, int)      # clip ids, shift us, rows down (negative: up)
    dupMoveRequested = Signal(list, int, int)        # the same with Alt held: copies go there, the clips stay
    matteOffsetLive = Signal(str, int)               # clip id, its compound mask's t_off: while dragged
    matteOffsetEdited = Signal(str, int)             # the same on release
    keyMoveRequested = Signal(str, int, int)         # clip id, keyframe clip time from, to (us)
    marksChanged = Signal()                          # the time selection (mark_in / mark_out) changed
    markerAdd = Signal(int)                          # level time us: a new marker there
    markerMoved = Signal(str, int)                   # marker id, its new time us
    markerAction = Signal(str, str)                  # "rename" | "delete" | "color" | "color:#rrggbb", marker id
    volumeEdited = Signal(str, object)               # clip id, new volume (number or {"keys": ...})
    speedCurveEdited = Signal(str, list)             # clip id, its 曲線變速's new points
    moveRequested = Signal(str, int, str)            # clip id, start us, track id
    trimRequested = Signal(str, str, int)            # clip id, "start" | "end", time us
    trimManyRequested = Signal(list, str, int)       # clip ids, "start" | "end", how far every one's edge moves (us)
    trackAction = Signal(str, str)                   # action, track id
    trackPaint = Signal(str, list, bool, str, int)   # flag, track ids, on, the drag's undo key, tracks it has set so far
    tracksReordered = Signal(list)                   # every track id of the level, in the new order on screen
    intoGroupRequested = Signal(list, str, str, int)  # clip ids, group id, its track id, start (level time)
    groupDropped = Signal(list, list, str, str, int)  # media idents, file paths, group id, its track id, start
    clipAction = Signal(str, str)                    # action, clip id
    paramBind = Signal(str, str, list)               # inside a component: parameter id ("": new), prop, clip ids
    paramUnbind = Signal(list)                       # inside a component: [(clip id, prop)] let go
    mediaDropped = Signal(str, str, int)             # library item id, track id or "", start us
    mediaManyDropped = Signal(list, str, int, bool)  # library item ids, track id or "", start us, across (_across)
    compoundDropped = Signal(str, str, int)          # compound id, track id or "", start us
    assetDropped = Signal(str, str, int)             # built-in asset ("asset:…"), track id or "", start us
    soundFxDropped = Signal(str, str)                # what SFXLIB_MIME carries (JSON), the clip with sound it was dropped on
    filterDropped = Signal(str, str, str, int)       # filter ref, clip id or "", track id or "", start us
    transitionDropped = Signal(str, str)             # what TRANSITION_MIME carries, the clip whose junction (its start) it was dropped on
    transitionPicked = Signal(str)                   # the clip whose transition's block is picked ("": none)
    transitionAction = Signal(str, str, object)      # "duration" (us) | "align" | "sound" | "remove", that clip, the value
    filesDropped = Signal(list, str, int, bool)      # file manager paths, track id or "", start us, across (_across)
    replaceDropped = Signal(str, str)                # media id (library item, "cmp:<id>" or "asset:…"), clip id: Alt + drop
    newTrackRequested = Signal(str, int, bool)       # clip id, start us, on top (else bottom)
    besideRequested = Signal(str, int, str)          # clip id, start us, the track whose spot was taken: a new one next to it
    fixedRequested = Signal(int, int, bool)          # 轉場's own tab: from, to (us of it), on - a 固定長度 section
    overlapRequested = Signal(str, int, str)         # clip id, start us, track id: Shift + drag laid it over a clip's head / tail (轉場)
    clipDragging = Signal(str, int, int)             # clip id, start us, duration us: while dragging
    grabCancelled = Signal()                         # a G grab was put back (Esc / right button)
    peaksReady = Signal(str)                         # emitted from the waveform thread
    vzoomChanged = Signal(float)
    viewMovedByHand = Signal()                       # dragged (middle button) or scrolled sideways: playback stops following
    armChanged = Signal()                            # the sound tracks readied for 錄音 (armed) or a track's input changed

    # the selection is a model of its own (session.Selection), shared with the editing session: these are its fields
    _primary = property(lambda self: self.selection.primary, lambda self, cid: setattr(self.selection, "primary", cid))
    selected_ids = property(lambda self: self.selection.ids, lambda self, ids: setattr(self.selection, "ids", ids))

    RULER = RULER_H

    def __init__(self, parent=None, selection=None):
        super().__init__(parent)
        self.selection = Selection() if selection is None else selection
        self.proj = None
        self.fps = 60.0
        self.edit_fps = None                       # 時間線精度 (frames per second), None: the project's
        self.timebase = None                       # 時基 of the ruler (timebase_of); None / "time": seconds
        self.cached = []                           # [(first, end)] frames in the RAM preview (set_cached)
        self.pos = 0
        self.px_per_s = 40.0
        self.scroll_s = 0.0
        self.header_w = HEADER_W                   # width of the track headers: drag their right edge
        self._primary = None
        self.selected_ids = set()
        self.selected_tracks = set()               # ids of the tracks picked by their headers
        self.armed = set()                         # ids of the sound tracks readied for 錄音 (R): the view's, not undone (recorder.py)
        self.levels = {}                           # armed track id -> how loud its microphone is (0..1)
        self.recording = {}                        # while recording: track id -> (start us, duration us, peaks)
        self.speed_lines = set()                   # ids of the clips showing their 曲線變速 in place of the volume line
        self.track_anchor = None                   # the track a Shift+click selects from
        self.band = None                           # selection box (QRectF) while dragging
        self.glide = viewglide.ViewGlide(self, self._glide_pan, scale=GLIDE_SCALE)    # (the view goes on a little after a middle-button drag)
        self.lit_id = None                         # the clip a finger has held, to be dragged: it is white
        self.lost_ids, self.lost_inside = set(), set()     # set_missing()
        self.snapping = True                       # 自動吸附: moves / trims snap to edges and the playhead
        self.rows = []
        self.drag = None
        self.mark_in = self.mark_out = None        # export range, frames
        self.setMinimumHeight(220)
        self._bound_now = None                     # (while painting) _bound()
        self._dirty = None                         # (GPU) what update() asked to repaint: a QRect, True (all), None (nothing asked)
        self._head_moved = False                   # (GPU) the playhead's line moved since the last paint (_place_head)
        self._drawn_on = None                      # (GPU) the framebuffer the last paint went into: another one starts empty
        self._arrays = {}                          # id(track) -> timeline_gl.TrackArrays (GPU drawing)
        # (the base class is QOpenGLWidget then; a test that made its offscreen QApplication after importing this has one
        # too, where Qt cannot show it: drawn as a plain widget would be)
        self.gl = GL_TIMELINE and sharedgl.widgets_supported()
        if self.gl:
            self.setFormat(sharedgl.widget_format())
            self.setUpdateBehavior(QOpenGLWidget.PartialUpdate)     # (what is not repainted stays: the playhead's strip alone)
            self._renderer = timeline_gl.Renderer()
            self._cached_timer = QTimer(self, interval=CACHED_LINE_MS, singleShot=True)     # (set_cached)
            self._cached_timer.timeout.connect(lambda: self.update(0, 0, self.width(), RULER_H))
        else:
            self.setAttribute(Qt.WA_OpaquePaintEvent)     # (it fills itself: what lies under it is not painted each time the playhead moves)
        self.setMouseTracking(True)
        # fingers: what is dragged in the tracks - a clip, or empty space (a box that picks clips) - is let go by a hold (a clip goes
        # white from it), and a finger that moves first scrolls the view; the ruler selects time once held (and moves the playhead
        # if the finger moves first)
        touch.enable(self, hold_left=self._tracks_at, hold_right=self._hold_selects_time, lit=self._light_clip, glide_scale=GLIDE_SCALE)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setAcceptDrops(True)
        self.zoom_habit = None                          # (使用習慣's own state for the settings page's preview; None: the program's)
        self.hscroll_habit = None                       # (the same for the 橫向捲軸: True / False, None: the program's)
        self.drop_at = None                        # (row, us) while library media hovers
        self.picked_transition = None              # 轉場: the clip (its id) whose transition's block is picked
        self.drop_join = None                      # (row, clip) of the junction a transition being dragged in would go onto
        self.selection.changed.connect(self._clips_picked)
        self.hover_playhead = False                # the mouse is on the playhead line (it can be dragged)
        self.paint_span = (-math.inf, math.inf)    # x range being painted (paintEvent)
        self.paint_rect = None                     # ... and the rectangle (None: all of it)
        self.drop_clip = None                      # clip a filter from the VFX tab would go onto
        self.drop_replace = False                  # drop_clip would get the dragged media as its source (Alt)
        self.matte_region = None                   # 編輯區域: {clip, t_off, duration, name} or None
        self.open_groups = set()                   # ids of the groups shown open (their lanes)
        self.into_lane = None                      # the open group's lane a drag or drop would go into
        self.drop_many = None                      # (count, across) while several media items hover
        self.stacks = lambda: False                # whether several media dropped together go on top of one another (in a still compound, which has no time)
        self.tops = []                             # y of each row (on screen)
        self.auto = AutoLanes(self)                # 自動化線
        self.vzoom = 1.0                           # track height factor
        self.follow_play = False                   # 跟隨: the view goes with the playhead while playing
        self.heights = {}                          # track id -> height set by dragging its edge
        self.audio_mode = False                    # on the 聲音 page: sound tracks tall, the others thin
        self.scroll_y = 0
        self.vbar = QScrollBar(Qt.Vertical, self)
        self.vbar.hide()
        self.vbar.valueChanged.connect(self._on_vscroll)
        self._head = PlayheadLine(self) if self.gl else None     # (GPU) the playhead's line: see PlayheadLine
        self.hbar = QScrollBar(Qt.Horizontal, self)      # 使用習慣's 橫向捲軸: under the tracks, in ms (update_hbar)
        self.hbar.hide()
        self.hbar.valueChanged.connect(self._on_hscroll)
        self.wrap = WrapDrag(self, self._wrap_area)
        appevents.watch(self, (QEvent.ShortcutOverride, QEvent.KeyPress), self._grab_filter)    # (G: see _grab_target)
        self.rows_end = RULER_H
        self.peaks = None                          # waveform.Peaks
        self._waves = OrderedDict()                # waveform tiles, least recently drawn first
        self._wave_bytes = 0
        self.peaksReady.connect(self._on_peaks)

    def content_changed(self):
        """Clips changed where the timeline was not told (set_project tells it): a colour being picked, say. The arrays
        the GPU draws the clips from are made again."""
        self._arrays.clear()
        self.update()

    def gl_finish(self):
        """Wait for the GPU to have drawn (measurements)."""
        if self.gl:
            self._renderer.finish(self)

    def set_peaks(self, peaks):
        self.peaks = peaks
        self._waves.clear()
        self._wave_bytes = 0
        self.update()

    def _on_peaks(self, _path):
        self.update()

    # -- data -----------------------------------------------------------------------------------
    def _bound(self):
        """{clip id: [(param, prop)]} the open component's parameters set (none outside one)."""
        comp = (self.proj or {}).get("open_component")
        return components.bound(comp) if comp is not None else {}

    def set_missing(self, own, holding):
        """Clip ids to mark: own lack a file of theirs (red), holding have such a clip inside."""
        if (own, holding) != (self.lost_ids, self.lost_inside):
            self.lost_ids, self.lost_inside = own, holding
            self.content_changed()

    def set_project(self, proj, keep_view=False):
        self.proj = proj
        self._arrays.clear()
        self._level_clips = (None, [])
        if proj is None:                                    # (the project was closed)
            self.rows, self.drag, self.selected_id, self.scroll_y, self.scroll_s = [], None, None, 0, 0
            self.picked_transition = None
            self.selected_tracks.clear()
            self._unarm(set())
            self.auto.refresh()
            self._layout()
            self.update()
            return
        self.fps = self.edit_fps or proj["fps"]
        visual = [t for t in proj["tracks"] if t["kind"] != "audio"]
        audio = [t for t in proj["tracks"] if t["kind"] == "audio"]
        self.rows = list(reversed(visual)) + audio
        self.auto.refresh()
        self.selected_tracks &= {t["id"] for t in self.rows}
        self._unarm({t["id"] for t in audio} if keep_view else set())   # (another project or level: nothing stays readied)
        if self.picked_transition and self.picked_join() is None:      # (its transition went with an edit)
            self.transitionPicked.emit("")
        self._layout()
        if not (keep_view and self.drag and self.drag["mode"] in ("seek", "pan", "paint")):
            self.drag = None                            # (dragging the playhead goes on past an edit: M adds markers)
        if not keep_view:
            self.selected_id = None
            self.zoom_fit()
        self._layout()
        self.update()

    def _unarm(self, keep):
        """Only the readied tracks in keep stay so (a track deleted, another project or level)."""
        if self.armed - keep:
            self.armed &= keep
            self.armChanged.emit()

    def zoom_fit(self):
        """Shift+Z: the whole timeline in view."""
        if self.proj is None:
            return
        dur = max(self.proj["duration_us"] / US, 1)
        self.px_per_s = min(self.max_zoom(), max(min(2.0, self.min_zoom()), (self.width() - self.header_w - 20) / dur))
        self.scroll_s = 0
        self.update()

    def zoom_by(self, k, at_s):
        """Ctrl+= / Ctrl+-: zoom the time by k, at_s (seconds) staying where it is on screen -
        or, out of view, put a fifth of the way in."""
        x = self._x(at_s)
        if not self.header_w <= x <= self.width():
            x = self.header_w + (self.width() - self.header_w) * 0.2
        self.px_per_s = min(self.max_zoom(), max(self.min_zoom(), self.px_per_s * k))
        self.scroll_s = max(0.0, at_s - (x - self.header_w) / self.px_per_s)
        self.update()

    @property
    def selected_id(self):
        """The primary selected clip (shown in the inspector); setting it selects only it."""
        return self._primary

    @selected_id.setter
    def selected_id(self, cid):
        self._primary = cid
        self.selected_ids = {cid} if cid else set()

    def level_clips(self):
        """Every clip of the open level, those inside groups included - each once (groups sharing their content show the
        same clips: an edit given one of them twice, 刪除 say, would find it gone the second time)."""
        stamp = self.level_stamp() if self.level_stamp is not None else None
        if stamp is None or self._level_clips[0] != stamp:     # (asked for several times at each click: 14 000 clips, 5 ms each time)
            self._level_clips = (stamp, list({c["id"]: c for t in project.all_tracks(self.rows) for c in t["clips"]}.values()))
        return list(self._level_clips[1])

    def selected_clips(self):
        return [c for c in self.level_clips() if c["id"] in self.selected_ids]

    def selected_clips_primary_first(self):
        return sorted(self.selected_clips(), key=lambda c: c["id"] != self._primary)

    def locked_ids(self):
        """Clips on locked tracks: they can never be selected."""
        if not any(project.locked(t) for t in self.rows):
            return set()
        here = {k["id"] for k in self.level_clips()}
        return {c["id"] for t in self.rows if project.locked(t) for c in project.walk_clips([t]) if c["id"] in here}

    def set_selection(self, ids, primary=None, notify=True):
        """notify False: the panels are not told (a selection box on its way: they are told once, as it is let go)."""
        ids = set(ids) - self.locked_ids()
        if primary not in ids:
            primary = next((c["id"] for c in self.selected_clips() if c["id"] in ids), None) \
                or next((c["id"] for c in self.level_clips() if c["id"] in ids), None)
        self._primary = primary
        self.selected_ids = ids if primary else set()
        if self.selected_ids:
            self.selected_tracks = set()
        if notify:
            self.clipSelected.emit(self.selected)
        self.update()

    def select_all(self):
        ids = {c["id"] for t in self.rows if not project.locked(t) for c in t["clips"]}
        self.set_selection(ids, self._primary if self._primary in ids else None)

    @property
    def selected(self):
        """The primary selected clip. Remembered with the track it was found on while it is still there (asked on every
        mouse move: finding it walked every clip of the level)."""
        sid = self._primary
        if sid is None:
            return None
        memo = self.__dict__.get("_sel_memo")
        if memo is not None and memo[0] == sid and memo[1]["id"] == sid:
            c, clips = memo[1], memo[2]["clips"]
            a, b = span(clips, c["start_us"], c["start_us"])
            if any(k is c for k in clips[a:b]) and (any(t is memo[2] for t in self.rows)      # (a row's: no walk into groups)
                                                    or any(t is memo[2] for t in self._level_tracks())):
                return c
        for t in self._level_tracks():
            for c in t["clips"]:
                if c["id"] == sid:
                    self._sel_memo = (sid, c, t)
                    return c
        return None

    def _row_of(self, c, by_id=False):
        """The row whose track holds clip c (itself; by_id: or a clip of its id), or None. Looked for where its start is
        in each track (`c in clips` compared it with every clip of the timeline, dict by dict)."""
        for i, t in enumerate(self.rows):
            clips = t["clips"]
            a, b = span(clips, c["start_us"], c["start_us"])
            if any(k is c or (by_id and k["id"] == c["id"]) for k in clips[a:b]):
                return i
        if by_id:                                        # (a copy whose times are not the clip's)
            return next((i for i, t in enumerate(self.rows) if any(k["id"] == c["id"] for k in t["clips"])), None)
        return None

    def _level_tracks(self):
        """The rows and the tracks inside their groups (project.all_tracks), with the groups found by type alone."""
        return project.all_tracks(self.rows)

    def select(self, clip):
        if clip and clip["id"] in self.locked_ids():
            clip = None
        self.selected_id = clip["id"] if clip else None
        if clip:
            self.selected_tracks = set()
        self.clipSelected.emit(clip)
        self.update()

    def select_tracks(self, ids, anchor=None):
        """Pick tracks (by id) by their headers; the clip selection goes."""
        self.selected_tracks = {t["id"] for t in self.rows if t["id"] in set(ids)}
        if anchor is not None:
            self.track_anchor = anchor
        if self.selected_ids:
            self.set_selection(set())
        self.update()

    def _click_header(self, row, mods):
        tid = self.rows[row]["id"]
        if mods & Qt.ShiftModifier and self.track_anchor in [t["id"] for t in self.rows]:
            a = next(i for i, t in enumerate(self.rows) if t["id"] == self.track_anchor)
            lo, hi = sorted((a, row))
            self.select_tracks({t["id"] for t in self.rows[lo:hi + 1]} | (
                self.selected_tracks if mods & Qt.ControlModifier else set()))
        elif mods & Qt.ControlModifier:
            self.select_tracks(self.selected_tracks ^ {tid}, tid)
        else:
            self.select_tracks({tid}, tid)

    def view_state(self):
        """Where the view is (scroll, zoom, track heights, header width), to save with the project."""
        return {"scroll_s": round(self.scroll_s, 4), "px_per_s": round(self.px_per_s, 4),
                "scroll_y": self.scroll_y, "heights": dict(self.heights), "header_w": self.header_w,
                "open_groups": sorted(self.open_groups), "auto": self.auto.view_state()}

    def max_zoom(self):
        """Px per second at the closest zoom: 40 px per frame, at least 2000."""
        return max(2000.0, 40.0 * self.fps)

    def min_zoom(self):
        """Px per second at the widest zoom: 1, or less for a long project, down to the whole of it in view (a 3 hour film
        is 10800 px at 1 px/s: it could not be seen at once)."""
        dur = self.proj["duration_us"] / US if self.proj else 0
        return min(1.0, max(MIN_ZOOM_FLOOR, (self.width() - self.header_w - 20) / max(dur * 1.05, 1)))

    def set_view_state(self, v):
        """Put the view back where view_state() was (missing parts stay as they are)."""
        if not v:
            return
        self.scroll_s = max(0.0, float(v.get("scroll_s", self.scroll_s)))
        self.px_per_s = min(self.max_zoom(), max(MIN_ZOOM_FLOOR, float(v.get("px_per_s", self.px_per_s))))
        if isinstance(v.get("heights"), dict):
            self.heights = {k: min(MAX_H, max(MIN_H, int(h))) for k, h in v["heights"].items()
                            if isinstance(h, (int, float))}
        self.scroll_y = int(v.get("scroll_y", self.scroll_y))
        if isinstance(v.get("open_groups"), list):
            self.open_groups = {str(g) for g in v["open_groups"]}
        if isinstance(v.get("header_w"), (int, float)):
            self.header_w = int(min(HEADER_MAX, max(HEADER_MIN, v["header_w"])))
        self.auto.set_view_state(v.get("auto"))
        self._layout()
        self.update()

    def _on_header_edge(self, pos):
        """Whether pos is on the line between the track headers' corner and the ruler (drag it to
        widen them) - up in the ruler, so that down on the tracks a clip at the very start can be
        grabbed by its edge."""
        return self.header_w - 6 <= pos.x() <= self.header_w + 2 and pos.y() < RULER_H

    FOLLOW_AT = 0.3                                      # where in the view the playhead is held while it is followed

    def set_cached(self, runs):
        """The runs of frames the RAM preview keeps (framecache.py): a green line under the ruler."""
        self.cached = list(runs or [])
        if self.gl:                          # (drawn on the GPU: not a paint of the timeline for every frame played and kept -
            if not self._cached_timer.isActive():       # the line follows a few times a second)
                self._cached_timer.start()
            return
        self.update(0, 0, self.width(), RULER_H)

    def set_position(self, frame, follow=True, playing=False):
        """Move the playhead. With follow, scroll so it stays in view (keys, a seek). While playing, the 跟隨 switch
        (follow_play) decides: on, the view scrolls with the playhead continuously (it goes on to FOLLOW_AT of the width
        and is held there); off, the view stays."""
        was, self.pos = self.pos, frame
        x = self._x(frame / self.fps)
        if follow and playing:
            pin = self.header_w + (self.width() - self.header_w) * self.FOLLOW_AT
            if self.follow_play and (x > pin or x < self.header_w):
                self.scroll_s = max(0.0, frame / self.fps - (pin - self.header_w) / self.px_per_s)
                self.update()
                return
        elif follow and (x > self.width() - 30 or x < self.header_w):
            self.scroll_s = max(0.0, frame / self.fps - (self.width() - self.header_w) * 0.2 / self.px_per_s)
            self.update()
            return
        self.auto.playhead_moved(playing)
        if self._head is not None:          # (GPU: the line is a widget of its own, the timeline is not painted)
            self._place_head()
            return
        for f in (was, frame):              # only the line moved: where it was and where it is
            x = int(self._x(f / self.fps))
            self.update(x - 4, 0, 9, self.height())

    def _place_head(self):
        """(GPU) The playhead's widget where the line is now, and as it looks now (PlayheadLine)."""
        head = self.__dict__.get("_head")
        if head is None:
            return
        x = self._x(self.pos / self.fps) if self.proj else -1
        if x < self.header_w:
            if not head.isHidden():
                self._head_moved = True
                head.hide()
            return
        grab = bool(self.hover_playhead or (self.drag and self.drag["mode"] == "seek"))
        if grab != head.held:
            head.held = grab
            self._head_moved = True
            head.update()
        at = QRect(int(x) - head.HALF, 0, 2 * head.HALF + 1, self.height())
        if at != head.geometry() or head.isHidden():
            self._head_moved = True
            head.setGeometry(at)
            head.show()

    def changeEvent(self, e):
        """(Qt asks for a paint of its own after a change of the font, the palette, the style: a whole one.)"""
        if self.__dict__.get("gl"):
            self._dirty = True
        super().changeEvent(e)

    def showEvent(self, e):
        """(What it drew before may be gone, and another framebuffer can have the old one's number.)"""
        self._drawn_on = None
        super().showEvent(e)

    # -- geometry -------------------------------------------------------------------------------
    def _x(self, sec):
        return self.header_w + (sec - self.scroll_s) * self.px_per_s

    def _sec(self, x):
        return (x - self.header_w) / self.px_per_s + self.scroll_s

    def _zoom_x(self, pointer_x):
        """The x a Ctrl+wheel / pinch / Ctrl+middle drag zooms time around (使用習慣)."""
        return habits.zoom_x(pointer_x, self.header_w, self.width(), self.zoom_habit, self._x(self.pos / self.fps))

    def base_h(self, i):
        """A row's own height (its clips' bars), without the lanes of open groups."""
        t = self.rows[i]
        if self.audio_mode:
            sounds = t["kind"] == "audio" or any(c["type"] in ("audio", "video", "compound", "group") for c in t["clips"])
            return round(AUDIO_H * 1.5 * self.vzoom) if sounds else MIN_H
        h = self.heights.get(t["id"])
        return h or round((AUDIO_H if t["kind"] == "audio" else TRACK_H) * self.vzoom)

    def row_h(self, i):
        t = self.rows[i]
        return self.base_h(i) + self.extra_lanes(t) * self.lane_h() + self.auto.extra_h(t["id"])

    # -- groups: open ones show their tracks as lanes under their track ------------------------
    def lane_h(self):
        return max(MIN_H, round(TRACK_H * 0.85 * self.vzoom))

    def is_open(self, c):
        return project.is_group(c) and c["id"] in self.open_groups

    def extra_lanes(self, track):
        """Lanes a track needs under it: the most any of its open groups takes."""
        if not self.open_groups:
            return 0                                     # (row_h asks this for every clip drawn: not a walk over the track each time)
        return max((self.group_lanes(c) for c in track["clips"] if self.is_open(c)), default=0)

    def group_lanes(self, g):
        return sum(1 + self.extra_lanes(ct) for ct in g["tracks"])

    def lanes(self, i):
        """[{group, track, y, h, abs0, lo, hi, inside}] of row i's open groups (nested ones too; inside: the ids of the group and of those round it): each group's
        tracks, top one first, each followed by the lanes of the open groups on it; abs0 is
        where the group's content time 0 is on the timeline, lo - hi the part of it the group shows."""
        out, lh = [], self.lane_h()
        if not self.open_groups:
            return out

        def walk(g, y, at, inside=()):                   # at: where g starts on the timeline
            inside = (g["id"], *inside)
            abs0 = at - g.get("source_start_us", 0)
            for ct in reversed(g["tracks"]):
                out.append({"group": g, "track": ct, "y": y, "h": lh, "abs0": abs0, "lo": at, "hi": at + g["duration_us"], "inside": inside})
                y += lh
                sub = 0
                for k in ct["clips"]:
                    if self.is_open(k):
                        walk(k, y, abs0 + k["start_us"], inside)
                        sub = max(sub, self.group_lanes(k))
                y += sub * lh
        for c in self.rows[i]["clips"]:
            if self.is_open(c):
                walk(c, self.tops[i] + self.base_h(i), c["start_us"])
        return out

    def _lane_hit(self, pos):
        """(lane, clip, zone) under pos in the lanes of open groups, or (lane / None, None, None)."""
        row = self._row_at(pos.y())
        if row is None or pos.y() < self.tops[row] + self.base_h(row) or project.locked(self.rows[row]):
            return None, None, None
        sec = self._sec(pos.x()) * US
        edge = EDGE_PX * touch.scale()
        for ln in self.lanes(row):
            g = ln["group"]
            if not (ln["y"] <= pos.y() < ln["y"] + ln["h"]) or not (ln["lo"] <= sec <= ln["hi"]):
                continue
            for c in ln["track"]["clips"]:
                x0 = self._x((ln["abs0"] + c["start_us"]) / US)
                x1 = self._x((ln["abs0"] + c["start_us"] + c["duration_us"]) / US)
                if x0 - edge / 2 <= pos.x() <= x1 + edge / 2:
                    if x1 - x0 > 3 * edge and pos.x() <= x0 + edge:
                        return ln, c, "start"
                    if x1 - x0 > 3 * edge and pos.x() >= x1 - edge:
                        return ln, c, "end"
                    if x0 <= pos.x() <= x1:
                        return ln, c, "body"
            return ln, None, None
        return None, None, None

    def _into_lane(self, pos, ids=()):
        """The lane of an open group under pos that clips ids (none: new media) could go into."""
        ln = self._lane_hit(pos)[0]
        if ln is None or (ln["track"]["kind"] == "audio" and not ids):     # (clips go onto a sound lane too; new media: pictures only)
            return None
        g = ln["group"]
        inside = {g["id"]} | {k["id"] for k in project.walk_clips(g["tracks"])}
        if ids and (set(ids) & inside or any(project.is_group(c) and any(k is g for k in project.walk_clips(c["tracks"]))
                                             for c in self.level_clips() if c["id"] in ids)):
            return None
        return ln

    def _track_slot(self, y, sound):
        """Where dragged tracks would go: before the row at the returned index, among the rows
        of their kind (pictures / sound)."""
        mine = [i for i, t in enumerate(self.rows) if (t["kind"] == "audio") == sound]
        if not mine:
            return None
        for i in mine:
            if y < self.tops[i] + self.row_h(i) / 2:
                return i
        return mine[-1] + 1

    def _paint_track_drag(self, p):
        d = self.drag
        if not d or d["mode"] != "tracks" or not d["moved"] or d["slot"] is None:
            return
        for i, t in enumerate(self.rows):                # the tracks being moved: dimmed in place
            if t["id"] in d["ids"]:
                p.fillRect(QRectF(0, self.tops[i], self.width(), self.row_h(i) - 1), QColor(0, 0, 0, 90))
        i = d["slot"]
        y = self.tops[i] if i < len(self.rows) else self.tops[i - 1] + self.row_h(i - 1)
        p.fillRect(QRectF(0, y - 1.5, self.width(), 3), theme.q("tl_guide"))

    def _paint_into(self, p):
        ln = self.into_lane
        if ln is None:
            return
        x0 = max(self._x(ln["lo"] / US), self.header_w)
        x1 = self._x(ln["hi"] / US)
        r = QRectF(x0, ln["y"], max(2.0, x1 - x0), ln["h"] - 1)
        p.fillRect(r, QColor(122, 92, 150, 70))
        p.setPen(QPen(QColor("#b48ee0"), 1.5))
        p.drawRect(r)
        p.drawText(r.adjusted(6, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, tr("移入群組：{name}").format(name=ln["group"].get("name") or ""))

    def _fold_hit(self, pos):
        """The group whose ▸ / ▾ is under pos, or None."""
        row = self._row_at(pos.y())
        if row is None:
            return None
        spots = [(c, self.tops[row], self.base_h(row), c["start_us"]) for c in self.rows[row]["clips"]
                 if project.is_group(c)]
        spots += [(c, ln["y"], ln["h"], ln["abs0"] + c["start_us"]) for ln in self.lanes(row)
                  for c in ln["track"]["clips"] if project.is_group(c)]
        for c, y, h, s in spots:
            if self._fold_rect(self._x(s / US), y, h).adjusted(-2, -2, 2, 2).contains(pos):
                return c
        return None

    def _fold_rect(self, x, y, h):
        """A group clip's ▸ / ▾ button (x: the clip's left edge on screen, y / h: its row's)."""
        s = max(12, min(22, h - 12))
        return QRectF(max(x, self.header_w) + 4, y + 3 + (h - 8 - s) / 2, s, s)

    def toggle_group(self, g):
        """Open or fold a group (not an edit: kept with the view)."""
        self.open_groups ^= {g["id"]}
        self._layout()
        self.update()

    def _draw_lanes(self, p, i, dim):
        w = self.width()
        for ln in self.lanes(i):
            g = ln["group"]
            x0 = max(self._x(ln["lo"] / US), self.header_w)
            x1 = min(self._x(ln["hi"] / US), w)
            if x1 <= x0:
                continue
            p.fillRect(QRectF(x0, ln["y"], x1 - x0, ln["h"] - 1), QColor(0, 0, 0, 70))
            p.fillRect(QRectF(x0, ln["y"], 2, ln["h"] - 1), QColor(COLORS["group"]))
            for c in ln["track"]["clips"]:
                d = self.drag
                if d and d.get("mode", "").startswith("lane_") and d.get("moved") and d["clip"] is c:
                    continue                             # (drawn where it is being dragged)
                self._draw_clip(p, c, ln["y"], ln["abs0"] + c["start_us"], c["duration_us"],
                                track=ln["track"], h=ln["h"], dim=dim)
        d = self.drag
        if d and d.get("mode", "").startswith("lane_") and d.get("moved") and d.get("row") == i:
            ln = d["lane_to"]
            self._draw_clip(p, d["clip"], ln["y"], ln["abs0"] + d["start"], d["end"] - d["start"], ghost=True,
                            track=ln["track"], h=ln["h"],
                            lead=d["start"] - d["clip"]["start_us"] if d["mode"] == "lane_start" else 0)

    def _layout(self):
        """Row positions for the current heights and vertical scroll; updates the scroll bar."""
        view = max(1, self.height() - RULER_H - self._hbar_h())
        content = sum(self.row_h(i) for i in range(len(self.rows))) + self.auto.bottom_h() + AUDIO_H   # room to drop below
        top = max(0, content - view)
        self.scroll_y = min(max(0, self.scroll_y), top)
        self.vbar.blockSignals(True)
        self.vbar.setRange(0, top)
        self.vbar.setPageStep(view)
        self.vbar.setSingleStep(20)
        self.vbar.setValue(self.scroll_y)
        self.vbar.blockSignals(False)
        self.vbar.setGeometry(self.width() - 12, RULER_H, 12, view)
        self.vbar.setVisible(top > 0)
        self.tops, y = [], RULER_H - self.scroll_y
        for i in range(len(self.rows)):
            self.tops.append(y)
            y += self.row_h(i)
        self.rows_end = y
        self.auto.layout()

    HBAR_H = 12

    def _hbar_h(self):
        on = habits.state["hscroll"] if self.hscroll_habit is None else self.hscroll_habit
        return self.HBAR_H if on and self.proj else 0

    def update(self, *args):
        """QWidget.update, with the horizontal scroll bar first brought to where scroll_s and the zoom are. Brought there
        only while painting (_paint calls update_hbar: whoever changed them), the bar's change came after the frame's
        region was taken and asked for a second paint of the timeline a frame later: each zoom step took two frames."""
        if self.__dict__.get("hbar") is not None and not self.__dict__.get("_syncing_hbar"):
            self._syncing_hbar = True
            try:
                self.update_hbar()
            finally:
                self._syncing_hbar = False
        self._place_head()                           # (the scroll, the zoom, the size, the mouse on the line: whatever asked for a paint)
        if self.__dict__.get("gl"):                  # (a GL widget is always painted whole: what is to change is kept here)
            if not args or self._dirty is True:
                self._dirty = True
            else:
                r = QRect(*args) if len(args) == 4 else QRect(args[0]) if isinstance(args[0], (QRect, QRectF)) else None
                self._dirty = True if r is None else r if self._dirty is None else self._dirty.united(r)
            super().update()
            return
        super().update(*args)

    def update_hbar(self):
        """The horizontal scroll bar (使用習慣) where scroll_s is: the time to scroll through is the clips' end, or the view
        past it, plus half a view of room."""
        on = bool(self._hbar_h())
        if on == self.hbar.isHidden():
            self.hbar.setVisible(on)
            self._layout()
        if not on:
            return
        view_s = max(0.001, (self.width() - self.header_w) / self.px_per_s)
        end_s = max((_end(t["clips"][-1]) for t in self.rows if t["clips"]), default=0) / US    # (clips in order: each track's last)
        total = max(end_s, self.scroll_s + view_s) + view_s / 2
        self.hbar.blockSignals(True)
        self.hbar.setRange(0, round((total - view_s) * 1000))
        self.hbar.setPageStep(round(view_s * 1000))
        self.hbar.setSingleStep(max(1, round(view_s * 100)))
        self.hbar.setValue(round(self.scroll_s * 1000))
        self.hbar.blockSignals(False)
        right = self.width() - (self.vbar.width() if self.vbar.isVisible() else 0)
        self.hbar.setGeometry(self.header_w, self.height() - self.HBAR_H, max(0, right - self.header_w), self.HBAR_H)

    def _on_hscroll(self, v):
        self.scroll_s = v / 1000
        self.viewMovedByHand.emit()
        self.update()

    def _on_vscroll(self, v):
        self.scroll_y = v
        self._layout()
        self.update()

    def set_vzoom(self, z):
        """Scale every track's height (tracks resized by hand keep their proportion)."""
        z = min(MAX_H / TRACK_H, max(MIN_H / TRACK_H, z))
        k = z / self.vzoom
        self.heights = {tid: min(MAX_H, max(MIN_H, round(h * k))) for tid, h in self.heights.items()}
        self.vzoom = z
        self.auto.refresh()
        self._layout()
        self.vzoomChanged.emit(z)
        self.update()

    def _row_part(self, y):
        """(row, fraction of its height) at widget y, to keep in place while zooming; below the
        rows: (row count, px below them)."""
        for i, top in enumerate(self.tops):
            if y < top + self.row_h(i):
                return i, min(1.0, max(0.0, (y - top) / self.row_h(i)))
        return len(self.rows), y - self.rows_end

    def resizeEvent(self, e):
        self._drawn_on = None                        # (a framebuffer of its new size, empty)
        self._layout()
        super().resizeEvent(e)

    def _edge_at(self, pos):
        """Row whose bottom edge is under pos in the header (for resizing), or None."""
        if pos.x() >= self.header_w:
            return None
        for i, top in enumerate(self.tops):
            if abs(pos.y() - (top + self.row_h(i) - 1)) <= 3 and pos.y() > RULER_H:
                return i
        return None

    def _sized_with(self, row):
        """Ids of the tracks sized along with row's by the line under its header: it, or every
        picked track when it is one of them."""
        tid = self.rows[row]["id"]
        return list(self.selected_tracks) if tid in self.selected_tracks else [tid]

    def _row_at(self, y):
        """The row at y; none on the ruler (rows scrolled up under it must not be grabbed
        through it: dragging there always moves the playhead)."""
        if y < RULER_H:
            return None
        for i, top in enumerate(self.tops):
            if top <= y < top + self.row_h(i):
                return i
        return None

    def track_name_rect(self, tid):
        """Where a track's name is written in its header (QRect), or None when it is not shown."""
        for i, tr in enumerate(self.rows):
            if tr["id"] == tid and i < len(self.tops):
                btns = self.header_buttons(i)
                name_w = (btns[0][1].left() if btns else self.header_w) - 40
                r = QRect(34, round(self.tops[i]), max(40, int(name_w)), min(self.row_h(i) - 1, 26))
                return r if r.bottom() > RULER_H and r.top() < self.height() else None
        return None

    def clip_rect(self, cid):
        """The part in view of a clip's bar, its label's line (QRect), or None when it is not in view."""
        for i, tr in enumerate(self.rows):
            if i >= len(self.tops):
                break
            spots = [(c, self.tops[i], 0, self.base_h(i)) for c in tr["clips"]]
            spots += [(c, ln["y"], ln["abs0"], ln["h"]) for ln in self.lanes(i) for c in ln["track"]["clips"]]
            for c, y, abs0, h in spots:
                if c["id"] != cid:
                    continue
                x0 = max(self._x((abs0 + c["start_us"]) / US), self.header_w)
                x1 = min(self._x((abs0 + c["start_us"] + c["duration_us"]) / US), self.width())
                if x1 <= x0 or y + h <= RULER_H or y >= self.height():
                    return None
                return QRect(round(x0), round(y) + 3, round(x1 - x0), min(round(h) - 8, 22))
        return None

    def header_buttons(self, i):
        """[(flag, rect)] of a track header's toggle buttons: right-aligned columns, level with
        the track's name."""
        flags = self._button_flags(self.rows[i])
        y = self.tops[i] + (min(self.row_h(i) - 1, 26) - BTN) / 2
        return [(f, QRectF(self.header_w - 6 - (len(flags) - k) * (BTN + 3), y, BTN, BTN))
                for k, f in enumerate(flags) if f is not None]

    def header_button_at(self, i, pos):
        """The flag of track i's header button pos presses (a finger: anywhere near it in the track's height), or None."""
        btns = self.header_buttons(i)
        k = touchsize.hit([r for _, r in btns], pos, (self.tops[i], self.tops[i] + self.row_h(i)))
        return None if k is None else btns[k][0]

    @staticmethod
    def _button_flags(tr):
        """What stands in a header's button columns (None: an empty one): R (sound: readied for 錄音), the padlock, the
        speaker, then S (sound) or the eye (pictures)."""
        if tr["kind"] == "audio":
            return ["armed", "locked", "muted", "solo"]
        sound = any(c["type"] in ("video", "compound") for c in tr["clips"])
        return [None, "locked", "muted" if sound else None, "hidden"]

    def flag_on(self, track, flag):
        """Whether a header button is lit: R is the view's (self.armed), the others the track's."""
        if flag == "muted":                              # (it can have keyframes: as it is at the playhead)
            return bool(curves.value(track.get(flag, False), self.pos / self.fps * US))
        return track["id"] in self.armed if flag == "armed" else bool(track.get(flag))

    def _set_flags(self, flag, ids, on, key, n):
        """A header button pressed (or dragged over more tracks): R readies them here; the others are an edit."""
        if flag == "armed":
            self.armed = (self.armed | set(ids)) if on else (self.armed - set(ids))
            self.armChanged.emit()
            self.update()
        else:
            self.trackPaint.emit(flag, ids, on, key, n)

    def tracks_to_set(self, flag, on, ids=None):
        """Ids of the tracks (of ids; None: of all) that would change when flag is set to on:
        setting: those with its button; clearing: any that has the flag."""
        return [t["id"] for t in self.rows if (ids is None or t["id"] in ids) and self.flag_on(t, flag) != on
                and (not on or flag in self._button_flags(t))]

    def switch_to(self, flag, ids=None):
        """(on, track ids that change) when flag of ids' tracks (None: of all) is toggled: set
        while any of them can be, else cleared."""
        tids = self.tracks_to_set(flag, True, ids)
        return (True, tids) if tids else (False, self.tracks_to_set(flag, False, ids))

    def _paint_to(self, y):
        """A drag from a header button has got to widget y: the tracks passed over are set too."""
        d = self.drag
        y = max(y, RULER_H)
        row = self._row_at(y)
        if row is None:
            row = len(self.rows) - 1 if y >= self.rows_end else d["row"]
        lo, hi = sorted((d["row"], row))                  # (every row between: a fast mouse skips some)
        d["row"] = row
        passed = {t["id"] for t in self.rows[lo:hi + 1]} - d["done"]
        ids = self.tracks_to_set(d["flag"], d["on"], passed)
        if ids:
            d["done"] |= set(ids)
            self._set_flags(d["flag"], ids, d["on"], d["key"], len(d["done"]))

    def _glide_pan(self, dx, dy):
        """The view goes on after a middle-button drag by the pixels the pointer would have moved it."""
        self.scroll_s = max(0.0, self.scroll_s - dx / self.px_per_s)
        self.vbar.setValue(self.vbar.value() - dy)
        self.update()

    def _hold_selects_time(self, pos):
        """Where a finger that is held and then moved selects time: the ruler (a finger that moves there at once still moves the
        playhead, and a tap puts it where the finger lifts: only the hold selects)."""
        return "late" if pos.x() >= self.header_w and pos.y() < RULER_H else False

    def _tracks_at(self, pos):
        """Whether pos is in the tracks (below the ruler, right of the headers)."""
        return pos.x() >= self.header_w and pos.y() >= RULER_H

    def _light_clip(self, pos, on):
        """The clip a finger holds goes white (on) until it is lifted."""
        lit = None
        if on and pos is not None:
            c = self._hit(pos)[1]
            lit = c["id"] if c is not None else None
        if lit != self.lit_id:
            self.lit_id = lit
            self.update()

    def _hit(self, pos):
        """(row, clip, zone) under pos; zone is 'start', 'end' or 'body'."""
        row = self._row_at(pos.y())
        if row is None:
            return None, None, None
        if project.locked(self.rows[row]):                  # its clips cannot be grabbed
            return row, None, None
        if pos.y() >= self.tops[row] + self.base_h(row):    # (the lanes of open groups)
            return row, None, None
        edge = EDGE_PX * touch.scale()
        clips = self.rows[row]["clips"]
        a, b = span(clips, self._sec(pos.x() - edge) * US, self._sec(pos.x() + edge) * US)
        for c in clips[a:b]:
            x0 = self._x(c["start_us"] / US)
            x1 = self._x((c["start_us"] + c["duration_us"]) / US)
            if x0 - edge / 2 <= pos.x() <= x1 + edge / 2:
                if x1 - x0 > 3 * edge:
                    if pos.x() <= x0 + edge:
                        return row, c, "start"
                    if pos.x() >= x1 - edge:
                        return row, c, "end"
                if x0 <= pos.x() <= x1:
                    return row, c, "body"
        return row, None, None

    # -- 轉場 (transitions.py): the block on a junction ---------------------------------------------
    def _clips_picked(self):
        if self.picked_transition and self.selection.ids:      # (a clip was picked: the block no longer is)
            self.pick_transition(None)

    def pick_transition(self, cid):
        """Pick the block of the transition clip cid starts with (None: none); the clips are let go."""
        cid = cid or None
        if cid and self.selected_ids:
            self.picked_transition = None                      # (so that letting the clips go tells no one it went)
            self.set_selection(set())
        if cid != self.picked_transition:
            self.picked_transition = cid
            self.transitionPicked.emit(cid or "")
            self.update()

    def picked_join(self):
        """(row, Join) of the picked transition, or None (and nothing picked any more) when it is gone."""
        if self.picked_transition:
            for row, track in enumerate(self.rows):
                if transitions.FLAG in track:
                    for j in transitions.joins(track):
                        if j.b["id"] == self.picked_transition:
                            return row, j
            self.picked_transition = None
        return None

    def transition_rect(self, row, lo, hi):
        """The block of an overlap lo - hi (us) on a row: over the two clips where they lie on each other, all but their
        lower edge (where the clips' own ends are still grabbed)."""
        y, h = self.tops[row] + 2, self.base_h(row) - 6
        x0, x1 = self._x(lo / US), self._x(hi / US)
        if x1 - x0 < TX_MIN_W:
            mid = (x0 + x1) / 2
            x0, x1 = mid - TX_MIN_W / 2, mid + TX_MIN_W / 2
        return QRectF(x0, y, x1 - x0, max(8.0, round(h * 0.78)))

    def _tx_hit(self, pos):
        """(row, Join, zone) of the transition block under pos - zone "start" / "end" (its edges: they change its length)
        or "body" - or None."""
        row = self._row_at(pos.y())
        if row is None or transitions.FLAG not in self.rows[row] or pos.x() < self.header_w or project.locked(self.rows[row]):
            return None
        edge = EDGE_PX * touch.scale()
        for j in transitions.joins(self.rows[row]):
            r = self.transition_rect(row, j.lo, j.hi)
            if r.adjusted(-edge / 2, 0, edge / 2, 0).contains(pos):
                align = j.tr.get("align", "center")
                if r.width() <= 3 * edge:                    # (a narrow one: each half is the edge on its side)
                    zone = "start" if pos.x() < r.center().x() else "end"
                else:
                    zone = "start" if pos.x() <= r.left() + edge else "end" if pos.x() >= r.right() - edge else "body"
                if (zone == "start" and align == "start") or (zone == "end" and align == "end"):
                    zone = "body"                            # (that edge is the junction itself)
                return row, j, zone
        return None

    def _junction_at(self, pos):
        """(row, clip) of the junction nearest pos on its row a transition can go onto (the clip that starts there), or None."""
        row = self._drop_row(pos.y())
        if row is None or self.rows[row]["kind"] == "audio":
            return None
        track, best = self.rows[row], None
        if transitions.FLAG in track:                    # over a transition's block: that junction (its transition replaced)
            for j in transitions.joins(track):
                if self.transition_rect(row, j.lo, j.hi).adjusted(-4, -40, 4, 40).contains(pos):
                    return row, j.b
        for b in track["clips"]:
            a = transitions.before(track, b)
            if a is None or not transitions.can_join(a) or not transitions.can_join(b):
                continue
            dx = abs(pos.x() - self._x(b["start_us"] / US))
            if dx <= TX_DROP_PX * touch.scale() and (best is None or dx < best[0]):
                best = (dx, b)
        return (row, best[1]) if best else None

    def _draw_transitions(self, p, row):
        d = self.drag if self.drag and self.drag["mode"] == "transition" and self.drag["moved"] else None
        comps = self.proj.get("compounds") or {}
        w = self.width()
        p.save()
        p.setClipRect(QRectF(self.header_w, RULER_H, w - self.header_w, self.height() - RULER_H), Qt.IntersectClip)
        for j in transitions.joins(self.rows[row]):
            lo, hi = (d["lo"], d["hi"]) if d and d["id"] == j.b["id"] else (j.lo, j.hi)
            r = self.transition_rect(row, lo, hi)
            if r.right() < max(self.header_w, self.paint_span[0] - 4) or r.left() > min(w, self.paint_span[1] + 4):
                continue
            picked = j.b["id"] == self.picked_transition
            track = self.rows[row]
            ca, cb = clip_color(j.a, track), clip_color(j.b, track)
            grad = QLinearGradient(r.topLeft(), r.topRight())      # A's colour giving way to B's: the two clips on each other
            for at, col in ((0.0, ca), (1.0, cb)):
                col = QColor(col)
                col = QColor.fromHsvF(col.hsvHueF() if col.hsvHueF() >= 0 else 0.0, min(1.0, col.hsvSaturationF() * 1.3),
                                      0.92 if picked else 0.78)
                grad.setColorAt(at, col)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(grad))
            p.drawRect(r)
            a_held, b_held = transitions.held(j) if not d or d["id"] != j.b["id"] else (0, 0)
            marks = ([(self._x((hi - a_held) / US), r.right())] if a_held else []) + ([(r.left(), self._x((lo + b_held) / US))] if b_held else [])
            for x0, x1 in marks:                             # 停格: where a clip has no more material, its frame is held
                x0, x1 = max(x0, r.left()), min(x1, r.right())
                if x1 - x0 >= 1:
                    p.fillRect(QRectF(x0, r.top(), x1 - x0, r.height()), QBrush(theme.q("warning"), Qt.BDiagPattern))
            if r.width() >= 10:                              # the two clips crossing: A fading out, B coming in (an X)
                inner = r.adjusted(2, 3, -2, -3)
                p.setPen(QPen(QColor(255, 255, 255, 235), 2))
                p.drawLine(inner.topLeft(), inner.bottomRight())
                p.setPen(QPen(QColor(255, 255, 255, 235), 2, Qt.DashLine))
                p.drawLine(inner.bottomLeft(), inner.topRight())
            cut = self._x(j.b["start_us"] / US)               # the junction itself: where one clip ends and the next starts
            if r.left() + 1 < cut < r.right() - 1:
                p.setPen(QPen(QColor(0, 0, 0, 120), 1, Qt.DashLine))
                p.drawLine(QPointF(cut, r.top() + 1), QPointF(cut, r.bottom() - 1))
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(theme.q("tl_guide") if picked else QColor(255, 255, 255, 200), 2 if picked else 1))
            p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
            name = (comps.get(j.tr.get("id")) or {}).get("name") or ""
            if name and r.width() >= 40 and r.height() >= 12:
                f0 = p.font()
                f = QFont(f0)
                f.setPointSizeF(max(6.5, f0.pointSizeF() - 1))
                f.setBold(True)
                p.setFont(f)
                text = p.fontMetrics().elidedText("⇄ " + tr(name, "transition"), Qt.ElideRight, int(r.width() - 10))
                tw = p.fontMetrics().horizontalAdvance(text)
                pill = QRectF(r.left() + 3, r.top() + 2, tw + 8, p.fontMetrics().height() + 2)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 0, 0, 150))
                p.drawRect(pill)
                p.setPen(QColor("#ffffff"))
                p.drawText(pill, Qt.AlignCenter, text)
                p.setFont(f0)
        p.restore()

    def _tx_menu(self, j, global_pos):
        cid, tr_ = j.b["id"], j.tr
        self.pick_transition(cid)
        menu = Menu(self)
        for key, text in (("center", tr("以接點為中心")), ("end", tr("在接點前結束")), ("start", tr("從接點開始"))):
            a = menu.addAction(text, lambda key=key: self.transitionAction.emit("align", cid, key))
            a.setCheckable(True)
            a.setChecked(tr_.get("align", "center") == key)
        menu.addSeparator()
        sound = menu.addMenu(tr("聲音交叉淡化"))
        now = (tr_.get("sound") or {}).get("fade", "power")
        for key, text in (("power", tr("等功率")), ("linear", tr("線性")), ("off", tr("關閉", "transition"))):
            a = sound.addAction(text, lambda key=key: self.transitionAction.emit("sound", cid, key))
            a.setCheckable(True)
            a.setChecked(now == key)
        menu.addSeparator()
        swap = menu.addMenu(tr("換成"))
        for key, (name, _make) in transitions.BUILTINS.items():
            a = swap.addAction(tr(name, "transition"), lambda key=key: self.transitionAction.emit("replace", cid, transitions.BUILTIN + key))
            a.setCheckable(True)
            a.setChecked(tr_.get("id") == "tx_" + key)
        own = [(k, c) for k, c in (self.proj.get("compounds") or {}).items()
               if transitions.is_transition(c) and not (k.startswith("tx_") and k[3:] in transitions.BUILTINS)]
        if own:
            swap.addSeparator()
            for k, c in sorted(own, key=lambda kc: kc[1].get("name") or ""):
                a = swap.addAction(c.get("name") or k, lambda k=k: self.transitionAction.emit("replace", cid, k))
                a.setCheckable(True)
                a.setChecked(tr_.get("id") == k)
        menu.addAction(tr("編輯這個轉場"), lambda: self.transitionAction.emit("edit", cid, tr_.get("id")))
        shortcuts.hint(menu.addAction(tr("移除轉場"), lambda: self.transitionAction.emit("remove", cid, None)), "edit.delete")
        menu.exec(global_pos)

    def markers(self):
        """The open level's markers, in time order."""
        return edit.markers_of(self.proj) if self.proj else []

    def _marker_at(self, pos):
        """The marker whose flag on the ruler is at pos (the nearest), or None."""
        if not self.proj or pos.y() >= RULER_H or pos.x() < self.header_w:
            return None
        near = [(abs(self._x(m["t_us"] / US) - pos.x()), m) for m in self.markers()]
        near = [n for n in near if n[0] <= MARKER_PX + 1]
        return min(near, key=lambda n: n[0])[1] if near else None

    def marker_rect(self, mid):
        """Where a marker's flag is (QRect, for inplace), or None when it is out of view."""
        m = next((m for m in self.markers() if m["id"] == mid), None)
        if m is None:
            return None
        x = self._x(m["t_us"] / US)
        return QRect(int(x) - MARKER_PX, 0, 160, RULER_H) if self.header_w <= x <= self.width() else None

    def _snap_markers(self):
        return [m["t_us"] for m in self.markers() if not (self.drag and self.drag.get("marker") is m)]

    def _snap_clip_times(self, exclude, fresh=False):
        """Every other clip's start, end, keyframes and beats (see _snap_targets), sorted. Gathering them walks every clip's
        keyframes, which a drag of a long timeline asked for on every move (and again to paint): so a drag keeps them once -
        the clips do not change until it lets go; a zoom asks again (the beats that show depend on it)."""
        memo = None if fresh or not isinstance(self.drag, dict) else self.drag.setdefault("snap_memo", {})
        key = (frozenset(exclude) if isinstance(exclude, set) else id(exclude), self.px_per_s)
        if memo is not None and key in memo:
            return memo[key]
        out = []
        for tr in self.rows:
            for c in tr["clips"]:
                if c is not exclude and not (isinstance(exclude, set) and c["id"] in exclude):
                    s = c["start_us"]
                    out += [s, s + c["duration_us"]]
                    out += [s + k for k in edit.key_times(c) if 0 <= k <= c["duration_us"]]
                    out += [t for t, _ in self._beat_lines(c)]
        out.sort()
        if memo is not None:
            memo[key] = out
        return out

    def _snap_targets(self, exclude, playhead=True):
        """Times a drag snaps to: 0, the playhead (unless it is what moves), and every other
        clip's start, end, keyframes and beats (BPM alignment); exclude is a clip or a set of
        clip ids (a moving group)."""
        cands = [0, self.pos / self.fps * US] if playhead else [0]
        cands += self._snap_markers()
        return cands + self._snap_clip_times(exclude, fresh=True)

    def _snap_near(self, t_us, limit, exclude, playhead=True):
        """The target nearest t_us closer than limit (strictly), or None: what _snap_targets gives, without making the list."""
        best = None
        for k in (0, self.pos / self.fps * US, *self._snap_markers()) if playhead else (0, *self._snap_markers()):
            if abs(k - t_us) < limit:
                best, limit = k, abs(k - t_us)
        times = self._snap_clip_times(exclude)
        i = bisect.bisect_left(times, t_us)
        for k in times[max(0, i - 1):i + 1]:
            if abs(k - t_us) < limit:
                best, limit = k, abs(k - t_us)
        return best

    def _beat_lines(self, c, lo=None, hi=None, bars=False):
        """A clip's beat grid lines [(time us, place in the beat)] that are far enough apart
        at this zoom to be seen (halves can show while sixths are too dense)."""
        beat = c.get("beat")
        if not beat or not beat.get("on"):
            return []
        period_px = 60 / beat["bpm"] * self.px_per_s
        div = beat.get("div", 1)
        if div < 1:                                      # a line every 2 / 4 beats
            return edit.beat_grid(c, lo, hi, bars) if period_px / div >= BEAT_PX else []
        return [(t, d) for t, d in edit.beat_grid(c, lo, hi, bars) if period_px / max(d, 1) >= BEAT_PX]

    def on_frame(self, t_us):
        """t_us on the project's frames (clip_fps): where a clip's edge can be (the editor's own 時間線精度 may be finer)."""
        f = US / (getattr(self, "clip_fps", None) or self.fps)
        return round(t_us / f) * f

    def frame_us(self):
        """One of the project's frames, us: the shortest a clip can be made by dragging."""
        return US / (getattr(self, "clip_fps", None) or self.fps)

    def _snap(self, t_us, exclude, playhead=True):
        """Snap a time to the nearest _snap_targets within SNAP_PX. With snapping off, times
        are left as they are."""
        if not self.snapping:
            return t_us
        limit = SNAP_PX / self.px_per_s * US
        near = self._snap_near(t_us, limit, exclude, playhead)
        grid = self._grid_line(t_us)
        if grid is not None and abs(grid - t_us) < (limit if near is None else abs(near - t_us)):
            return grid
        return t_us if near is None else near

    def _grid_line(self, t_us):
        """With a BPM timebase (時基): the ruler's beat line nearest t_us, as FL's grid - the finest of its steps (a part of a
        beat, a beat, a bar, 2, 4 ... bars) at least two snapping distances apart at this zoom; None on a seconds one."""
        tb = self.timebase
        if not tb or tb.get("kind") != "bpm":
            return None
        tb = on_frames(tb, self.fps)
        div = tb["div"]
        part_s = 60 / tb["bpm"] / div
        bar = div * (tb["meter"] or 1)
        steps = ([1] if div > 1 else []) + ([div] if bar > div else []) + [bar * 2 ** i for i in range(40)]
        step = next(s for s in steps if s * part_s * self.px_per_s >= 2 * SNAP_PX)
        period = step * part_s * US
        t = tb["offset_us"] + round((t_us - tb["offset_us"]) / period) * period
        return t if t >= 0 else None

    def _snap_span(self, start, length, exclude):
        """Start of a moved span [start, start + length): snapped by whichever of its ends
        lands on a target nearer; unchanged when neither does."""
        moved = [x for x in (self._snap(start, exclude), self._snap(start + length, exclude) - length)
                 if x != start and x >= 0]
        return min(moved, key=lambda x: abs(x - start)) if moved else start

    def _seek_to(self, x):
        """Move the playhead to screen x, snapped like a dragged clip (but not to itself)."""
        t = self._snap(max(0.0, self._sec(x)) * US, None, playhead=False)
        if self.drag and self.drag["mode"] == "seek":
            self.drag["t"] = t
        self.seekRequested.emit(max(0, round(t / US * self.fps)))

    def _on_playhead(self, pos):
        """Whether pos is on the playhead line (below the ruler: the ruler seeks anyway)."""
        x = self._x(self.pos / self.fps)
        return x >= self.header_w and pos.x() >= self.header_w and pos.y() >= RULER_H and abs(pos.x() - x) <= PLAYHEAD_PX

    def _snap_guides(self):
        """Times where the current drag sits on a snap target (drawn as guide lines)."""
        d = self.drag
        if self.snapping and d and d["mode"] == "seek" and "t" in d:
            t = d["t"]
            return [t] if self._snap_near(t, 1, None, playhead=False) is not None else []
        if not (self.snapping and d and d.get("moved") and d.get("clip")):
            return []
        c = d["clip"]
        if d["mode"] == "key":
            edges, exclude = [c["start_us"] + d["t"]] if "t" in d else [], c
        elif d["mode"] == "group":
            sh = d.get("shift", 0)
            edges, exclude = [c["start_us"] + sh, c["start_us"] + c["duration_us"] + sh], d["ids"]
        elif d["mode"] in ("body", "start", "end"):
            edges = [d.get("start", c["start_us"]), d.get("end", c["start_us"] + c["duration_us"])]
            exclude = c
        else:
            return []
        return sorted({e for e in edges if self._snap_near(e, 1, exclude) is not None})

    # -- painting -------------------------------------------------------------------------------
    def _to_paint(self, where):
        """(GPU) What a paint that has come has to draw, `where` telling the framebuffer: what update() asked for; nothing when only
        the playhead's line moved (Qt then paints what lies under it, and that is all still there: played, the timeline was
        painted whole for every picture); all of it otherwise."""
        dirty, self._dirty = self._dirty, None
        moved, self._head_moved = self._head_moved, False
        if where != self._drawn_on or dirty is True:
            return self.rect()
        if dirty is None:
            return QRect() if moved else self.rect()
        return dirty.intersected(self.rect())

    def paintEvent(self, e):
        r, engine = e.rect(), None
        if self.gl:
            # a GL widget is painted whole, and keeps what it had (PartialUpdate): only what update() was told changes is
            # painted again (a system clip keeps the rest - the playhead moving repaints its strip, as a plain widget does);
            # a paint nobody asked for (shown, resized, another window's context) is a whole one
            where = (self.context(), self.defaultFramebufferObject(), self.width(), self.height(), self.devicePixelRatioF())
            r = self._to_paint(where)
            if r.isEmpty():
                return
            if r != self.rect():
                dpr = self.devicePixelRatioF()
                engine = self.paintEngine()
                x, y = math.floor(r.x() * dpr), math.floor(r.y() * dpr)
                engine.setSystemClip(QRegion(x, y, math.ceil((r.x() + r.width()) * dpr) - x, math.ceil((r.y() + r.height()) * dpr) - y))
                r = r.adjusted(-1, -1, 1, 1) & self.rect()       # (what is painted covers the clip: a row of it left out kept the ground's colour)
            self._drawn_on = where
        p = QPainter(self)
        self.paint_span = (r.left(), r.right() + 1)  # (clips and headers outside it are not drawn)
        self.paint_rect = r
        self._bound_now = self._bound()              # (asked for every clip's label: once a paint)
        try:
            self._paint(p)
            if self.proj:                            # the line that sets the track headers' width
                x = self.header_w - 1
                p.fillRect(QRectF(x, 0, 1, RULER_H), QColor("#000000"))
                p.fillRect(QRectF(x - 3, RULER_H / 2 - 6, 1, 12), QColor("#5a5a62"))
                p.fillRect(QRectF(x - 5, RULER_H / 2 - 6, 1, 12), QColor("#5a5a62"))
        finally:
            p.end()                                  # never leave the painter open on an error
            if engine is not None:
                engine.setSystemClip(QRegion())
            self.paint_span = (-math.inf, math.inf)
            self.paint_rect = None
            self._bound_now = None

    def _paint_beat_ruler(self, p, w):
        """The ruler on a BPM timebase (時基): a line on every bar - every 2, 4, 8 ... bars when
        they crowd - shorter ones on beats and on the beat's parts when there is room, labelled
        小節.拍.格 as far as their spacing allows (only bars when far out)."""
        tb = on_frames(self.timebase, self.fps)          # (beats on the frames)
        div = tb["div"]
        part_s = 60 / tb["bpm"] / div
        bar = div * (tb["meter"] or 1)                   # parts in a bar (without a meter: a beat)
        steps = ([1] if div > 1 else []) + ([div] if bar > div else []) + [bar * 2 ** i for i in range(40)]
        tick = next(s for s in steps if s * part_s * self.px_per_s >= 6)
        label = next(s for s in steps if s * part_s * self.px_per_s >= 56)
        zero = tb["offset_us"] / US
        n = math.floor((self.scroll_s - zero) / part_s / tick) * tick
        lo, hi = self.paint_span
        while True:
            x = self._x(zero + n * part_s)
            if x >= w:
                break
            if x >= self.header_w and lo - RULER_LABEL_W <= x <= hi + 2:     # (a moving playhead repaints only near it; 2: a line's soft edge)
                length, pen = (9, "#a8a8ae") if n % bar == 0 else (6, "#6a6a70") if n % div == 0 else (3, "#4a4a50")
                p.setPen(QColor(pen))
                p.drawLine(int(x), RULER_H - length, int(x), RULER_H)
                if n % label == 0:
                    code = beat_code(tb["offset_us"] + n * part_s * US + 1, tb).split(".")
                    keep = 1 if label % bar == 0 else len(code) - 1 if label % div == 0 and div > 1 else len(code)
                    p.setPen(theme.q("text") if n % bar == 0 else QColor("#8a8a90"))
                    p.drawText(int(x) + 3, RULER_H - 9, ".".join(code[:keep]))
            n += tick

    def _paint(self, p):
        p.fillRect(self.rect(), theme.q("chrome"))
        self.update_hbar()                               # (wherever scroll_s or the zoom was changed from)
        if not self.proj:
            p.setPen(QColor("#777"))
            p.drawText(self.rect(), Qt.AlignCenter, tr("檔案 > 匯入剪映草稿"))
            return
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        p.fillRect(0, 0, w, RULER_H, theme.q("tl_ruler"))
        p.fillRect(0, RULER_H - 1, w, 1, QColor("#000000"))
        txc = self.transition_level()
        steps = sorted({n / self.fps for n in (1, 2, 5, 10, 20)} | {0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1200, 1800, 3600, 7200})
        step = next((s for s in steps if s * self.px_per_s >= 70), steps[-1])
        p.setPen(QColor("#4a4a50"))
        if self.px_per_s / self.fps >= 6:                # a mark for every frame (時間線精度)
            f = math.floor(self.scroll_s * self.fps)
            while self._x(f / self.fps) < w:
                x = self._x(f / self.fps)
                if x >= self.header_w:
                    p.drawLine(int(x), RULER_H - 3, int(x), RULER_H)
                f += 1
        p.setPen(QColor("#8a8a90"))
        p.setFont(QFont("Segoe UI", 8))
        n = int(self.scroll_s / step)
        if self.timebase and self.timebase.get("kind") == "bpm":
            self._paint_beat_ruler(p, w)                 # (bars and beats instead of seconds)
        else:
            while self._x(n * step) < w:
                t = n * step
                x = self._x(t)
                if x >= self.header_w and self.paint_span[0] - RULER_LABEL_W <= x <= self.paint_span[1] + 2:     # (a moving playhead repaints only near it; 2: a line's soft edge)
                    p.drawLine(int(x), RULER_H - 6, int(x), RULER_H)
                    if txc is not None:                  # 轉場's own tab: 0 - 100 % of it
                        label = f"{t * US * 100 / max(txc.get('duration_us') or transitions.UNIT_US, 1):.0f}%"
                    else:
                        label = clock_code(t * US, self.fps)          # (the ruler keeps mm:ss whatever 時間顯示格式 is)
                        label = label if step < 1 else label.split(".")[0]
                    p.drawText(int(x) + 3, RULER_H - 9, label)
                n += 1
        for a, b in transitions.fixed(txc) if txc is not None else ():      # its 固定長度 sections: a band on the ruler
            x0, x1 = max(self._x(a / US), self.header_w), self._x(b / US)
            if x1 > x0:
                p.fillRect(QRectF(x0, 0, x1 - x0, 5), QColor(255, 150, 40, 200))
                p.fillRect(QRectF(x0, 5, x1 - x0, RULER_H - 5), QColor(255, 150, 40, 40))
        if self.mark_in is not None or self.mark_out is not None:
            a = self._x((self.mark_in or 0) / self.fps)
            b = self._x(((self.mark_out if self.mark_out is not None else
                          self.proj["duration_us"] / US * self.fps)) / self.fps)
            a, b = max(a, self.header_w), max(b, self.header_w)
            p.fillRect(QRectF(a, 0, b - a, RULER_H), QColor(255, 255, 255, 70))
            p.fillRect(QRectF(a, self.height() - 3, b - a, 3), QColor(255, 255, 255, 160))
            p.setPen(QPen(theme.q("tl_guide"), 2))
            if self.mark_in is not None and a > self.header_w:
                p.drawLine(int(a), 0, int(a), RULER_H)
            if self.mark_out is not None and b > self.header_w:
                p.drawLine(int(b), 0, int(b), RULER_H)
        if self.cached:                                  # RAM 預覽快取: the frames kept (framecache.py), a line under the ruler's marks
            for a, b in self.cached:
                x0, x1 = max(self._x(a / self.fps), self.header_w), self._x(b / self.fps)
                if x1 > x0:
                    p.fillRect(QRectF(x0, RULER_H - 3, max(1.0, x1 - x0), 2), QColor("#3fbf5a"))
        self._paint_markers(p, w)
        # a clip being moved / trimmed is drawn at its new place (other drags have no ghost)
        dragged = self.drag["clip"] if self.drag and self.drag["moved"] and self.drag["mode"] in ("body", "start", "end")             else None
        group = self.drag["ids"] if self.drag and self.drag["moved"] and self.drag["mode"] == "group" else ()
        trims = self.drag["trim_ids"] - {dragged["id"]} if dragged and self.drag.get("trim_ids") else ()
        tracks = self.proj["tracks"]
        level = ({id(t) for t in project.all_tracks(tracks)}     # (參考 tracks are shown while edited; only they ask: not
                 if any(t.get("reference") for t in self.rows) else ())   #  a walk over every clip for each paint)
        p.save()
        p.setClipRect(QRectF(0, RULER_H, w, self.height() - RULER_H))
        bodies, later = timeline_gl.Bodies(), []
        batch = self.gl and not self._renderer.failed
        pr = self.paint_rect or self.rect()
        for i, track in enumerate(self.rows):
            if self.tops[i] > self.height() or self.tops[i] + self.row_h(i) < RULER_H:
                continue
            y, h = self.tops[i], self.row_h(i)
            if pr.bottom() < RULER_H or y > pr.bottom() + 2 or y + h < pr.top() - 2:    # (a row the painted rectangle does not reach - the ruler's strip alone is
                continue                                       #  painted when the RAM preview's line grows, at every frame played: each
                                                               #  track's header and buttons were drawn again for it, clipped away)
            p.fillRect(0, y, w, h - 1, row_color(track))       # the track colour: its row, and clip_color
            if self.paint_span[0] < self.header_w:      # (a moving playhead repaints only near it)
                picked = track["id"] in self.selected_tracks
                p.fillRect(0, y, self.header_w, h - 1, theme.q("tl_header_sel" if picked else "tl_header"))   # as in Resolve
                p.fillRect(self.header_w - 1, y, 1, h - 1, QColor("#000000"))
                if track.get("color"):
                    p.fillRect(0, y, 3, h - 1, QColor(track["color"]))
                if picked:
                    p.setPen(QPen(QColor("#c9c9cd"), 1))
                    p.drawRect(QRectF(0.5, y + 0.5, self.header_w - 2, h - 2))
                # V1 is the bottom picture track, A1 the first sound track (Resolve's numbering)
                if track["kind"] == "audio":
                    label = f"A{sum(1 for t in self.rows[:i] if t['kind'] == 'audio') + 1}"
                else:
                    label = f"V{sum(1 for t in self.rows[i:] if t['kind'] != 'audio')}"
                p.setPen(theme.q("text_muted"))
                f0 = p.font()
                fb = QFont(f0)
                fb.setBold(True)
                p.setFont(fb)
                p.drawText(QRectF(8, y, 26, min(h - 1, 26)), Qt.AlignVCenter, label)
                p.setFont(f0)
                btns = self.header_buttons(i)
                name_w = (btns[0][1].left() if btns else self.header_w) - 40
                if track.get("reference"):                 # 參考: shown here, left out of exports
                    name_w -= 34
                    r = QRectF(34 + name_w + 4, y + (min(h - 1, 26) - 15) / 2, 28, 15)
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(REF_COLOR))
                    p.drawRoundedRect(r, 3, 3)
                    p.setPen(QColor("#111114"))
                    p.drawText(r, Qt.AlignCenter, tr("參考", "timeline"))
                p.setPen(theme.q("text"))
                name = p.fontMetrics().elidedText(track.get("name") or track["kind"], Qt.ElideRight, int(name_w))
                gain = track.get("gain", 1.0)
                if curves.is_animated(gain):                     # (what it is changes: 音量 with a ◆, its line has the rest)
                    p.drawText(QRectF(34, y + 5, name_w, 16), Qt.AlignVCenter, name)
                    p.setPen(QColor("#8a8a90"))
                    p.drawText(QRectF(34, y + 21, name_w, 16), Qt.AlignVCenter, "◆ dB")
                elif abs(gain - 1.0) > 1e-6:
                    p.drawText(QRectF(34, y + 5, name_w, 16), Qt.AlignVCenter, name)
                    p.setPen(QColor("#8a8a90"))
                    db = "-∞" if gain <= 0 else f"{20 * math.log10(gain):+.1f}"
                    p.drawText(QRectF(34, y + 21, name_w, 16), Qt.AlignVCenter, f"{db} dB")
                else:
                    p.drawText(QRectF(34, y, name_w, min(h - 1, 26)), Qt.AlignVCenter, name)
                for flag, r in btns:
                    self._draw_button(p, flag, r, self.flag_on(track, flag))
                if track["id"] in self.armed:              # how loud its microphone is: a bar along the header's foot
                    self._draw_level(p, y, h, self.levels.get(track["id"], 0.0))
            dim = (project.sounds(track, tracks, level) <= 0) if track["kind"] == "audio" else not project.visible(track, level)
            copying = bool(self.drag and self.drag.get("dup"))      # (Alt: the clips stay, copies move)
            seen_lo = self._sec(max(self.header_w, self.paint_span[0] - 12 - 1)) * US      # (the clips outside what is painted are not even asked: a
            seen_hi = self._sec(min(self.width(), self.paint_span[1] + 12 + 1)) * US      # long timeline has hundreds, _draw_clip says no to each)
            base_h = self.base_h(i)
            hidden = set() if copying else ({dragged["id"]} if dragged else set()) | set(group) | set(trims)
            if batch:                                          # the bars all at once, after every row's background
                later.append((i, track, dim, self._gather(bodies, i, track, dim, seen_lo, seen_hi, hidden), (seen_lo, seen_hi, hidden)))
                continue
            clips = track["clips"]
            a, b = span(clips, seen_lo, seen_hi)
            for c in clips[a:b]:
                if c["id"] not in hidden:
                    self._draw_clip(p, c, y, c["start_us"], c["duration_us"], track=track, h=base_h, dim=dim, row=i)
            self._paint_row_rest(p, i, track, dim)
        if batch:
            x0, x1 = max(self.header_w, pr.left()), min(w, pr.right() + 1)
            y0, y1 = max(RULER_H, pr.top()), min(self.height(), pr.bottom() + 1)
            drawn = x1 <= x0 or y1 <= y0 or self._renderer.draw(self, p, bodies.array(), (x0, y0, x1 - x0, y1 - y0))
            for i, track, dim, shown, (lo_us, hi_us, hidden) in later:
                y, base_h = self.tops[i], self.base_h(i)
                if not drawn:                                  # (the GPU could not: every clip by the painter, as without it)
                    clips = track["clips"]
                    a, b = span(clips, lo_us, hi_us)
                    shown = [c for c in clips[a:b] if c["id"] not in hidden]
                for c in shown:                                # (what is on them: names, waveforms ...)
                    self._draw_clip(p, c, y, c["start_us"], c["duration_us"], track=track, h=base_h, dim=dim, row=i, body=not drawn)
                self._paint_row_rest(p, i, track, dim)
        self.auto.paint_bottom(p)
        self._paint_into(p)
        self._paint_track_drag(p)
        if self.recording:
            self._paint_recording(p)
        if group:                                         # the moving clips, on the rows they will land on
            dr = self.drag.get("drow", 0)
            for i, track in enumerate(self.rows):
                for c in track["clips"]:
                    if c["id"] in group and 0 <= i + dr < len(self.rows):
                        j = i + dr
                        self._draw_clip(p, c, self.tops[j], c["start_us"] + self.drag["shift"], c["duration_us"],
                                        ghost=True, track=self.rows[j], h=self.base_h(j))
        if trims:                                         # the other picked clips, their edges moved as far
            d = self.drag
            for i, track in enumerate(self.rows):
                for c in track["clips"]:
                    if c["id"] in trims:
                        a, b = c["start_us"], c["start_us"] + c["duration_us"]
                        a, b = (a + d["delta"], b) if d["mode"] == "start" else (a, b + d["delta"])
                        self._draw_clip(p, c, self.tops[i], a, b - a, ghost=True, track=track, h=self.base_h(i),
                                        lead=a - c["start_us"])
        if dragged:
            d = self.drag
            h = self.base_h(d["row"])
            if d.get("new") == "beside":                # a new track opens next to the row: a line where, the clip across it
                audio = self.rows[d["row"]]["kind"] == "audio"
                line = self.tops[d["row"]] + (self.row_h(d["row"]) if audio else 0)
                p.fillRect(QRectF(self.header_w, line - 1, w - self.header_w, 3), theme.q("tl_guide"))
                y = line - h / 2
            elif d.get("new") == "top":                 # landing on a new top track
                p.fillRect(QRectF(self.header_w, RULER_H, w - self.header_w, 3), theme.q("tl_guide"))
                y = RULER_H - h + 2
            elif d.get("new") == "bottom":              # landing on a new last audio track
                p.fillRect(QRectF(self.header_w, self.rows_end, w - self.header_w, 3), theme.q("tl_guide"))
                y = self.rows_end + 2
            else:
                y = self.tops[d["row"]]
            self._draw_clip(p, dragged, y, d["start"], d["end"] - d["start"], ghost=True,
                            track=None if d.get("new") else self.rows[d["row"]], h=h,
                            lead=d["start"] - dragged["start_us"] if d["mode"] == "start" else 0)
            if d.get("overlap"):                        # Shift: where it lies on the other clip - the cross-fade to be
                lo, hi = d["overlap"]
                box = QRectF(self._x(lo / US), y + 1, max(2.0, self._x(hi / US) - self._x(lo / US)), h - 2)
                p.setPen(QPen(theme.q("tl_guide"), 2))
                p.setBrush(QColor(255, 255, 255, 40))
                p.drawRect(box)
                p.drawLine(box.topLeft(), box.bottomRight())
                p.drawLine(box.bottomLeft(), box.topRight())
        self._draw_matte_region(p)
        if self.band is not None:
            p.setPen(QPen(theme.q("tl_guide"), 1, Qt.DashLine))
            p.setBrush(QColor(255, 255, 255, 35))
            p.drawRect(self.band)
        if self.drop_clip is not None:
            lit = self.replace_lit() if self.drop_replace else [self.drop_clip]
            for c in lit:
                row = self._row_of(c)
                if row is None:
                    continue
                x0 = max(self._x(c["start_us"] / US), self.header_w)
                x1 = self._x((c["start_us"] + c["duration_us"]) / US)
                p.setPen(QPen(theme.q("warning"), 2))
                p.setBrush(QColor(255, 176, 32, 40))
                box = QRectF(x0, self.tops[row] + 2, max(2.0, x1 - x0), self.base_h(row) - 6)
                p.drawRect(box)
                if self.drop_replace and c is self.drop_clip:   # (written on the part of the clip in view)
                    shown = box.intersected(QRectF(self.header_w, box.top(), w - self.header_w, box.height()))
                    p.setPen(theme.q("marker"))
                    p.drawText(shown.adjusted(6, 0, -8, 0), Qt.AlignVCenter | Qt.AlignRight,
                               tr("替換素材（{n} 個）").format(n=len(lit)) if len(lit) > 1 else tr("替換素材"))
        if self.drop_join is not None:                   # a transition dragged in: the junction it would go onto
            row, b = self.drop_join
            j = transitions.join_of(self.rows[row], b) if transitions.KEY in b else None
            lo, hi = (j.lo, j.hi) if j else transitions.span(b["start_us"], {"duration_us": transitions.DEFAULT_US})
            p.setPen(QPen(theme.q("tl_guide"), 2, Qt.DashLine))
            p.setBrush(QColor(255, 255, 255, 40))
            p.drawRect(self.transition_rect(row, lo, hi))
        if self.drop_at is not None:
            row, t = self.drop_at
            dx = self._x(t / US)
            p.setPen(QPen(theme.q("tl_guide"), 2, Qt.DashLine))
            p.drawLine(int(dx), RULER_H, int(dx), self.height())
            if row is not None:
                p.fillRect(QRectF(self.header_w, self.tops[row], w - self.header_w, self.row_h(row) - 2),
                           QColor(255, 255, 255, 30))
            if self.drop_many is not None:              # how several items will be laid out
                n, across = self.drop_many
                p.setPen(theme.q("tl_guide"))
                p.drawText(QPointF(dx + 6, RULER_H + 14),
                           (tr("{n} 個素材：接在後面") if self.stacks() else tr("{n} 個素材：接在後面（按 Alt 上下疊放）")).format(n=n) if across
                           else tr("{n} 個素材：上下疊放").format(n=n))
        p.setPen(QPen(theme.q("marker"), 1))                     # where a drag has snapped
        for t in self._snap_guides():
            gx = self._x(t / US)
            if gx >= self.header_w:
                p.drawLine(QPointF(gx, RULER_H), QPointF(gx, self.height()))
        p.restore()
        x = self._x(self.pos / self.fps)
        if x >= self.header_w and self._head is None:        # (GPU: the line is PlayheadLine's)
            grab = self.hover_playhead or (self.drag and self.drag["mode"] == "seek")
            p.setPen(QPen(QColor("#ff6b6d") if grab else theme.q("danger"), 3 if grab else 2))
            p.drawLine(int(x), 0, int(x), self.height())

    def _paint_row_rest(self, p, i, track, dim):
        """What is drawn over a row's clips: the lanes of its open groups, its transitions, the marks of a 參考 or locked track."""
        w, y, h = self.width(), self.tops[i], self.row_h(i) - self.auto.extra_h(track["id"])
        self._draw_lanes(p, i, dim)
        self.auto.paint_row(p, i)
        if transitions.FLAG in track:                      # 轉場: the blocks on its junctions
            self._draw_transitions(p, i)
        if track.get("reference"):                         # 參考: dashed lines along its row
            p.save()
            p.setClipRect(QRectF(self.header_w, RULER_H, w - self.header_w, self.height() - RULER_H))
            p.setPen(QPen(QColor(REF_COLOR), 1, Qt.DashLine))
            p.drawLine(QPointF(self.header_w, y + 0.5), QPointF(w, y + 0.5))
            p.drawLine(QPointF(self.header_w, y + h - 2.5), QPointF(w, y + h - 2.5))
            p.restore()
        if project.locked(track):                          # locked: hatched over, nothing to grab
            p.save()
            p.setClipRect(QRectF(self.header_w, RULER_H, w - self.header_w, self.height() - RULER_H))
            p.fillRect(QRectF(self.header_w, y, w - self.header_w, h - 2), QBrush(QColor(0, 0, 0, 70)))
            p.fillRect(QRectF(self.header_w, y, w - self.header_w, h - 2), QBrush(QColor(255, 255, 255, 26), Qt.BDiagPattern))
            p.restore()

    # -- GPU drawing (timeline_gl.py) -------------------------------------------------------------
    def _track_arrays(self, track):
        arr = self._arrays.get(id(track))
        if arr is None or not arr.ok(track["clips"]):
            arr = self._arrays[id(track)] = timeline_gl.TrackArrays(
                track["clips"], lambda c: COLORS.get(clip_kind(c), "#555"), _kind_flags)
        return arr

    def _gather(self, bodies, i, track, dim, lo_us, hi_us, hidden):
        """Row i's clips between lo_us and hi_us as bars for the GPU (added to bodies), as _draw_clip would draw them;
        returns the clips that show more than their bar at this zoom (their names, waveforms ...: painted over them)."""
        arr = self._track_arrays(track)
        a, b = arr.span(lo_us, hi_us)
        if a >= b:
            return []
        clips, n, w, hw = track["clips"], b - a, self.width(), self.header_w
        x0 = hw + (arr.start[a:b] / US - self.scroll_s) * self.px_per_s
        x1 = hw + (arr.end[a:b] / US - self.scroll_s) * self.px_per_s
        h = self.base_h(i)
        left = np.maximum(x0, hw) + 0.5
        width = np.maximum(1.0, x1 - np.maximum(x0, hw) - 1)
        rgb = arr.kind_rgb[a:b].copy()
        if track.get("color"):
            q = QColor(track["color"])
            rgb[:] = (q.redF(), q.greenF(), q.blueF())
        own = arr.has_own[a:b]
        rgb[own] = arr.own[a:b][own]
        flags = np.where(x0 < hw, timeline_gl.CUT_L, 0) | np.where(x1 > w, timeline_gl.CUT_R, 0)
        sel = np.zeros(n, bool)
        keep = np.ones(n, bool)
        special = np.zeros(n, bool)               # (never a sliver: _draw_clip's own exceptions)

        def mark(ids, into):                      # (by the ids, or by the clips in view when they are fewer: every clip of a
            if len(ids) <= n:                     #  timeline picked, or missing, is not looked up for every row)
                for cid in ids:
                    k = arr.where(cid)
                    if k is not None and a <= k < b:
                        into[k - a] = True
            else:
                into[:] = [c["id"] in ids for c in clips[a:b]]
        mark(self.selected_ids, sel)
        if self.lost_ids:
            lost = np.zeros(n, bool)
            mark(self.lost_ids, lost)
            q = QColor(LOST_COLOR)
            rgb[lost] = (q.redF(), q.greenF(), q.blueF())
            special |= lost
        if hidden:
            gone = np.zeros(n, bool)
            mark(hidden, gone)
            keep &= ~gone
        lit = np.zeros(n, bool)
        if self.lit_id is not None:
            mark((self.lit_id,), lit)
        if dim:
            rgb /= 2.2                            # (QColor.darker(220): its value / 2.2)
        else:
            matte = (arr.kflags[a:b] & timeline_gl.MATTE) != 0      # 只當遮罩: dimmed as _draw_clip does
            rgb[matte] /= 2.2
        beat = (arr.kflags[a:b] & timeline_gl.BEAT) != 0
        special |= sel | lit | beat
        flags |= np.where(sel, timeline_gl.SEL, 0) | np.where(lit, timeline_gl.LIT, 0)
        flags |= np.where((width < 4) & ~special, timeline_gl.SLIVER, 0)
        inst = np.empty((n, timeline_gl.STRIDE), np.float32)
        y = self.tops[i] + 3
        inst[:, 0] = left
        inst[:, 1] = y
        inst[:, 2] = left + width
        inst[:, 3] = y + h - 8
        inst[:, 4:7] = rgb
        inst[:, 7] = np.where(sel, FILL_ALPHA * 3 // 2, FILL_ALPHA) / 255
        inst[:, 8:11] = rgb
        inst[:, 11] = 1.0
        inst[:, 12] = flags
        bodies.add(inst[keep])
        # more than a bar: a name (wider than 24 px), a waveform / volume line / beat ticks (6 px), a group's button,
        # the selected clip's keyframes
        kf = arr.kflags[a:b]
        more = (width > 24) | ((width >= 6) & ((kf & (timeline_gl.SOUND | timeline_gl.BEAT)) != 0))
        if self._primary is not None:
            k = arr.where(self._primary)
            if k is not None and a <= k < b:
                more[k - a] = True
        if self.lit_id is not None:
            more |= lit
        return [clips[a + k] for k in np.flatnonzero(more & keep)]

    def _paint_markers(self, p, w):
        """Marker flags on the ruler (a dragged one where it is going), lines down the tracks."""
        d = self.drag if self.drag and self.drag["mode"] == "marker" else None
        for m in self.markers():
            t = d["t"] if d and d["marker"] is m else m["t_us"]
            x = self._x(t / US)
            if not self.header_w <= x <= w:
                continue
            col = QColor(m.get("color") or edit.MARKER_COLORS[0][1])
            line = QColor(col)
            line.setAlpha(110)
            p.setPen(QPen(line, 1, Qt.DashLine))
            p.drawLine(QPointF(x, RULER_H), QPointF(x, self.height()))
            flag = QPolygonF([QPointF(x - MARKER_PX, 2), QPointF(x + MARKER_PX, 2), QPointF(x + MARKER_PX, 12),
                              QPointF(x, RULER_H - 4), QPointF(x - MARKER_PX, 12)])
            p.setPen(QPen(QColor("#000000"), 1))
            p.setBrush(col)
            p.drawPolygon(flag)
            p.setBrush(Qt.NoBrush)

    LABELS_KEPT = 4096

    def _draw_label(self, p, r, text):
        """A clip's name in r (QRectF), as drawText(r, AlignVCenter) - from a QStaticText kept for it (laid out once:
        drawText lays the words out each time, half of what a zoomed-in timeline's paint cost), clipped only where it
        is wider than r."""
        font = p.font()
        fk = self.__dict__.get("_font_key")
        if fk is None or fk[0] != font:              # (QFont.key() is slow: the font is the same for every label)
            fk = self._font_key = (QFont(font), font.key())
        key = (text, fk[1])
        kept = self.__dict__.setdefault("_labels", OrderedDict())
        st = kept.get(key)
        if st is None:
            st = kept[key] = QStaticText(text)
            st.setTextFormat(Qt.PlainText)
            st.setPerformanceHint(QStaticText.AggressiveCaching)
            st.prepare(QTransform(), p.font())
            if len(kept) > self.LABELS_KEPT:
                kept.popitem(last=False)
        size = st.size()
        at = QPointF(r.left(), r.top() + (r.height() - size.height()) / 2)
        if size.width() <= r.width() and size.height() <= r.height() + 0.5:
            p.drawStaticText(at, st)
        else:
            p.save()
            p.setClipRect(r, Qt.IntersectClip)
            p.drawStaticText(at, st)
            p.restore()

    @staticmethod
    def clip_label(c):
        if c.get("compound") and not c.get("named"):
            return c["compound"].get("name") or c.get("name") or tr("複合片段")
        if c.get("named") or not c.get("text"):
            return c.get("name") or c["type"]
        return c["text"]["content"]

    @staticmethod
    def _draw_button(p, flag, r, on):
        p.save()
        p.setPen(Qt.NoPen)
        p.setBrush(theme.q("tl_guide") if on
                   else QColor("#2c2c31"))
        p.drawRoundedRect(r, 3, 3)
        ink = QColor("#111114") if on else QColor("#a0a0a6")
        p.setPen(QPen(ink, 1.3))
        cx, cy = r.center().x(), r.center().y()
        if flag == "solo":
            p.setFont(QFont("Segoe UI", 8, QFont.Bold))
            p.drawText(r, Qt.AlignCenter, "S")
        elif flag == "armed":                   # 錄音: a dot, red when readied
            p.setPen(Qt.NoPen if on else QPen(ink, 1.3))
            p.setBrush(QColor(REC_COLOR) if on else Qt.NoBrush)
            p.drawEllipse(QPointF(cx, cy), 4.2, 4.2)
        elif flag == "locked":                  # a padlock; shut when locked
            p.setBrush(ink)
            p.drawRoundedRect(QRectF(cx - 4.5, cy - 0.5, 9, 6.5), 1.2, 1.2)
            p.setBrush(Qt.NoBrush)
            path = QPainterPath()
            path.moveTo(cx - 2.8, cy - 0.5)
            path.lineTo(cx - 2.8, cy - 3)
            path.arcTo(QRectF(cx - 2.8, cy - 5.8, 5.6, 5.6), 180, -180)
            if on:
                path.lineTo(cx + 2.8, cy - 0.5)
            p.drawPath(path)
        elif flag == "muted":                   # a speaker; crossed when muted
            p.setBrush(ink)
            p.drawPolygon(QPolygonF([QPointF(cx - 6, cy - 2), QPointF(cx - 3, cy - 2), QPointF(cx + 1, cy - 5),
                                     QPointF(cx + 1, cy + 5), QPointF(cx - 3, cy + 2), QPointF(cx - 6, cy + 2)]))
            p.setBrush(Qt.NoBrush)
            if on:
                p.drawLine(QPointF(cx + 3, cy - 3), QPointF(cx + 7, cy + 3))
                p.drawLine(QPointF(cx + 7, cy - 3), QPointF(cx + 3, cy + 3))
            else:
                p.drawArc(QRectF(cx - 2, cy - 4, 7, 8), -60 * 16, 120 * 16)
        else:                                   # an eye; crossed when hidden
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QRectF(cx - 6, cy - 3.5, 12, 7))
            p.setBrush(ink)
            p.drawEllipse(QPointF(cx, cy), 1.8, 1.8)
            if on:
                p.drawLine(QPointF(cx - 6, cy + 5), QPointF(cx + 6, cy - 5))
        p.restore()

    def _draw_level(self, p, y, h, v):
        """An armed track's input level along the foot of its header: green, then yellow, red near the top."""
        x0, x1 = 8.0, self.header_w - 8.0
        by = y + min(h - 1, 26) + 1 if h >= 34 else y + h - 5
        p.fillRect(QRectF(x0, by, x1 - x0, 3), QColor("#1c1c20"))
        if v > 0:
            db = 20 * math.log10(max(v, 1e-5))
            f = max(0.0, min(1.0, (db + 60) / 60))
            col = "#e04040" if db > -3 else "#e0c040" if db > -12 else "#45c060"
            p.fillRect(QRectF(x0, by, (x1 - x0) * f, 3), QColor(col))

    def _paint_recording(self, p):
        """What is being recorded: a red clip on each armed track, growing, with the waveform so far."""
        for i, track in enumerate(self.rows):
            got = self.recording.get(track["id"])
            if got is None:
                continue
            start, dur, peaks = got
            x0, x1 = self._x(start / US), self._x((start + dur) / US)
            y, h = self.tops[i] + 2, self.base_h(i) - 5
            if x1 <= self.header_w or h <= 2:
                continue
            box = QRectF(max(x0, self.header_w), y, max(1.0, x1 - max(x0, self.header_w)), h)
            p.setPen(QPen(QColor(REC_COLOR), 1))
            p.setBrush(QColor(200, 50, 50, 170))
            p.drawRoundedRect(box, 3, 3)
            if peaks and x1 - x0 >= 2:
                per_px = len(peaks) / (x1 - x0)
                mid = y + h / 2
                path = QPainterPath()
                px = max(int(x0), int(self.header_w))
                while px < x1 and px < self.width():
                    a = int((px - x0) * per_px)
                    v = max(peaks[a:max(a + 1, int((px + 1 - x0) * per_px))] or [0.0])
                    path.addRect(QRectF(px, mid - v * h / 2, 1, max(1.0, v * h)))
                    px += 1
                p.fillPath(path, QColor(255, 235, 235, 220))

    def _wave(self, c, x, wx0, wx1, height):
        """Waveform of an audio / video clip starting at screen x, between screen wx0..wx1, as
        (x, pixmap) tiles of a white shape on transparent; [] when there is none (yet). Tiles are
        measured from the clip's start, so scrolling or moving the clip draws the same pixmaps."""
        if self.peaks is None or not c.get("media") or c["type"] not in ("audio", "video"):
            return []
        if project.frozen(c) is not None:                   # (a frozen clip is silent)
            return []
        stream = build.audio_stream(c)
        res = self.peaks.get(c["media"]["path"], stream)
        if res is None or not len(res[0]):
            return []
        dpr = self.devicePixelRatioF()
        base = (c["media"]["path"], stream, c["duration_us"], c.get("source_start_us", 0), str(c.get("speed")),
                str(c.get("volume", 1.0)), c.get("fade_in_us", 0), c.get("fade_out_us", 0), height, self.px_per_s, dpr)
        tiles = []
        for i in range(max(0, int((wx0 - x) // WAVE_TILE)), int((wx1 - x) // WAVE_TILE) + 1):
            key = base + (i,)
            pix = self._waves.get(key)
            if pix is None:
                pix = self._waves[key] = self._wave_tile(c, res, i, height, dpr)
                self._wave_bytes += pix.width() * pix.height() * 4
                while self._wave_bytes > WAVE_BYTES and len(self._waves) > 1:
                    old = self._waves.popitem(last=False)[1]
                    self._wave_bytes -= old.width() * old.height() * 4
            else:
                self._waves.move_to_end(key)
            tiles.append((x + i * WAVE_TILE, pix))
        return tiles

    def _wave_tile(self, c, res, i, height, dpr):
        """Tile i (WAVE_TILE px from the clip's start on) of a clip's waveform, height px tall
        (in device pixels: dpr times as many)."""
        peaks, lead = res
        n, height = round(WAVE_TILE * dpr), round(height * dpr)
        t0, t1 = i * WAVE_TILE / self.px_per_s, (i + 1) * WAVE_TILE / self.px_per_s     # seconds into the clip
        src, k = c.get("source_start_us", 0) / US, project.speed(c)
        hi, lo = waveform.columns(peaks, lead, src + t0 * k, src + t1 * k, n)   # highest / lowest sample per px
        # the clip's volume and fades, sampled every few columns
        vol, fi, fo, dur = c.get("volume", 1.0), c.get("fade_in_us", 0), c.get("fade_out_us", 0), c["duration_us"]
        if curves.is_animated(vol) or fi or fo:
            ts = np.linspace(t0, t1, n // 4) * US
            g = np.array([curves.value(vol, t) for t in ts], np.float32)
            if fi:
                g *= np.clip(ts / fi, 0, 1)
            if fo:
                g *= np.clip((dur - ts) / fo, 0, 1)
            gain = np.interp(np.linspace(t0, t1, n) * US, ts, g)
        else:
            gain = curves.value(vol, 0)
        # quieter parts stay visible; the line stays at least a hair thick
        shape = lambda a: np.sign(a) * np.clip(np.abs(a * gain), 0, 1) ** 0.7
        hi, lo = np.maximum(shape(hi), 0.02), np.minimum(shape(lo), -0.02)
        half = height / 2
        top, bottom = (half - hi * half)[None, :], (half - lo * half)[None, :]
        rows = np.arange(height, dtype=np.float32)[:, None]
        # how much of each pixel the shape covers (smooth top and bottom edges), as premultiplied white
        a = (np.clip(np.minimum(rows + 1, bottom) - np.maximum(rows, top), 0, 1) * 255 + 0.5).astype(np.uint32)
        argb = np.ascontiguousarray(a * 0x01010101)
        img = QImage(argb.data, n, height, n * 4, QImage.Format_ARGB32_Premultiplied)
        pix = QPixmap.fromImage(img.copy())                # (copied: the array goes away)
        pix.setDevicePixelRatio(dpr)
        return pix

    @staticmethod
    def _led(c, lead, dur):
        """Clip c as it will be with its left edge moved lead us (negative: further out), dur long: what its
        waveform is drawn from while that edge is dragged."""
        if not lead:
            return c
        if c.get("speed_curve"):
            out = dict(c)
            project.recut_curve(out, lead, lead + dur)
        else:
            out = dict(c, duration_us=dur,
                       source_start_us=max(0, round(c.get("source_start_us", 0) + lead * project.speed(c))))
        if curves.is_animated(c.get("volume")):                  # (its keys stay where they are in time)
            out["volume"] = dict(c["volume"], keys=[[k[0] - lead, *k[1:]] for k in c["volume"]["keys"]])
        return out

    @staticmethod
    def _source_room(c):
        """How far (us of the timeline) c's left edge can go out before its source begins; endless for what has none."""
        if c["type"] not in ("video", "audio", "compound", "group") or project.is_static(c):
            return float("inf")
        return c["start_us"] - edit._earliest(c, -math.inf if not c.get("speed_curve") else c["start_us"] - 86_400 * US)

    def _draw_fold(self, p, r, opened, dim, clip):
        """A group's open / fold button: a box with a triangle (pointing down when open)."""
        p.save()
        p.setClipRect(clip)                                # (a narrow clip cuts it off)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(255, 255, 255, 60 if dim else 110), 1))
        p.setBrush(QColor(0, 0, 0, 90 if dim else 130))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
        cx, cy, a = r.center().x(), r.center().y(), r.width() * 0.22
        pts = ([QPointF(cx - a, cy - a * 0.6), QPointF(cx + a, cy - a * 0.6), QPointF(cx, cy + a * 0.8)] if opened
               else [QPointF(cx - a * 0.6, cy - a), QPointF(cx + a * 0.8, cy), QPointF(cx - a * 0.6, cy + a)])
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#9a9aa0") if dim else QColor("#ffffff"))
        p.drawPolygon(QPolygonF(pts))
        p.restore()

    def _draw_clip(self, p, c, y, start, dur, ghost=False, track=None, h=TRACK_H, dim=False, lead=0, row=None, body=True):
        """One clip at start us for dur on a row at y, h tall. body False: all but its bar (fill, outline, the white of
        a finger's hold) - the GPU drew that (timeline_gl.py)."""
        w = self.width()
        x0, x1 = self._x(start / US), self._x((start + dur) / US)
        lo, hi = self.paint_span
        if x1 < max(self.header_w, lo - 12) or x0 > min(w, hi + 12):     # (12: its keyframes' diamonds)
            return
        r = QRectF(max(x0, self.header_w) + 0.5, y + 3, max(1.0, x1 - max(x0, self.header_w) - 1), h - 8)
        # the part of it that this painting can show (and a little more, so that the ends cut here are not seen): a clip far
        # longer than the view - or than the strip a moving playhead repaints - was filled and outlined over all its
        # length each time, 20 ms for one clip on a tablet
        near = QRectF(r)
        near.setLeft(max(r.left(), lo - SEEN_PAD))
        near.setRight(max(near.left() + 1.0, min(r.right(), min(w, hi) + SEEN_PAD)))
        kind = clip_kind(c)
        lost = c["id"] in self.lost_ids
        sel = c["id"] in self.selected_ids
        dim = dim or bool(c.get("matte_only"))           # 只當遮罩: not drawn, only read by masks
        if body:
            col = QColor(LOST_COLOR) if lost else clip_color(c, track)
            if dim:
                col = col.darker(220)
            # the colour on the outline, a see-through tint of it inside (FILL_ALPHA): light
            # colours no longer swallow the name; a selected clip is tinted a little more, outlined white
            fill = QColor(col)
            fill.setAlpha(FILL_ALPHA * (3 if sel else 2) // 2 * (3 if ghost else 4) // 4)
            edge = QColor(col)
            edge.setAlpha(190 if ghost else 255)
        if r.width() < 4 and not (sel or ghost or lost or c["id"] == self.lit_id or c.get("beat", {}).get("on")):
            if body:
                p.fillRect(near, edge)                       # (a sliver - a long project zoomed out: its outline would be all there is to it)
            return
        if body:
            p.setBrush(fill)
            p.setPen(Qt.NoPen)
            p.drawRect(near)
            p.setBrush(Qt.NoBrush)
            def outline(fade=1.0):
                if sel:
                    faded = QColor(edge)
                    faded.setAlpha(round(edge.alpha() * fade))
                    p.setPen(QPen(faded, 4))
                    p.drawRect(near.adjusted(1, 1, -1, -1))
                    white = QColor("#ffffff")
                    white.setAlpha(round(255 * fade))
                    p.setPen(QPen(white, 1.5))
                else:
                    faded = QColor(edge)
                    faded.setAlpha(round(edge.alpha() * fade))
                    p.setPen(QPen(faded, 2))
                p.drawRect(near.adjusted(1, 1, -1, -1))

            cut_l, cut_r = x0 < self.header_w, x1 > w          # (it goes on out of view: that side has no edge)
            if cut_l or cut_r:
                strip = 5.0
                top, tall = r.top() - 4, r.height() + 8
                left = r.left() + (strip if cut_l else 0)
                right = r.right() - (strip if cut_r else 0)
                bw = 4.0 if sel else 2.0

                def only(rect, fade=1.0):                      # (outline() inside rect alone)
                    p.save()
                    p.setClipRect(rect, Qt.IntersectClip)
                    outline(fade)
                    p.restore()

                only(QRectF(left, top, right - left, tall))
                for on, sx, inner in ((cut_l, r.left(), r.left() + strip), (cut_r, r.right() - strip, r.right() - strip - bw - 0.5)):
                    if on:
                        only(QRectF(sx, top, strip, tall), 0.0)
                        bx, ex = (sx + bw + 0.5, sx + strip) if sx == r.left() else (sx, sx + strip - bw - 0.5)
                        only(QRectF(bx, top, ex - bx, bw + 3))                    # (the top and bottom lines stay whole:
                        only(QRectF(bx, r.bottom() - bw - 2, ex - bx, bw + 6))    # only the side is fainter)
            else:
                outline()
            if c["id"] == self.lit_id and not ghost:                 # (held by a finger: white, and it is let go to be dragged)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(255, 255, 255, 120))
                p.drawRect(near)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor("#ffffff"), 2))
                p.drawRect(near.adjusted(1, 1, -1, -1))
        audio = c["type"] == "audio"
        wx0, wx1 = max(r.left() + 1, self.header_w), min(r.right() - 1, w)
        # sound clips: the waveform under the label; video: a thin strip at the bottom (where the label ends too: set
        # even when no waveform shows - a clip almost out of view raised here, and the rest of the timeline went undrawn)
        wt, wh = (r.top() + 15, r.height() - 17) if audio else (r.bottom() - 10, 9)
        if not audio and r.height() > 40:                # tall video rows: a bigger strip
            wt, wh = r.top() + r.height() / 2, r.height() / 2 - 1
        wt, wh = round(wt), round(wh)
        if wx1 - wx0 >= 6:                               # (narrower: no waveform to see; 237 clips seen at once)
            tiles = self._wave(self._led(c, lead, dur), x0, wx0, wx1, wh) if wh >= 4 and (audio or r.height() >= 24) else []
            if tiles:
                p.save()
                p.setClipRect(r)
                p.setOpacity((90 if dim else 235 if audio else 200) / 255)
                for tx, pix in tiles:
                    p.drawPixmap(QPointF(tx, wt), pix)
                p.restore()
        if r.width() > 24:
            p.setPen(LABEL_DIM if dim else LABEL_INK)
            label = self.clip_label(c).replace("\n", " ")
            if c["type"] == "compound":
                label = (components.ICON + " " if kind == "component"
                         else "◧ " if kind == "static" else "▣ ") + label
            elif c["type"] == "filter":
                label = "✦ " + label
            elif project.is_group(c):                    # after its ▸ / ▾ button (_fold_rect)
                label += f"  ({sum(len(t['clips']) for t in c['tracks'])})"
            elif c.get("effects"):
                label += "  ✦" + (str(len(c["effects"])) if len(c["effects"]) > 1 else "")
            if c["id"] in (self._bound_now if self._bound_now is not None else self._bound()):   # a parameter of the open component sets it
                label += "  " + components.ICON
            if c.get("matte_only"):
                label = tr("遮罩用 · {name}").format(name=label)
            if lost:
                label = tr("找不到素材 · {name}").format(name=label)
            elif c["id"] in self.lost_inside:
                label = "⚠ " + label
            lr = r.adjusted(4, 0, -2, 0)
            if project.is_group(c):
                fr = self._fold_rect(x0, y, h)
                lr.setLeft(fr.right() + 5)
                self._draw_fold(p, fr, self.is_open(c), dim, r)
            if audio and r.height() > 20:
                lr.setHeight(16)
            elif c["type"] == "video" and r.height() >= 24:
                lr.setBottom(wt - 1 if r.height() > 40 else r.bottom() - 9)
            if lr.left() <= hi + SEEN_PAD and lr.left() + len(label) * LABEL_CHAR_W >= lo - SEEN_PAD:     # (its words reach what is repainted)
                self._draw_label(p, lr, label)
        if row is None:
            row = self._row_of(c)
        if row is not None and not ghost and abs(self.tops[row] - y) < 0.5 and r.width() >= 6:     # (a line of a few px: not worth a clip state)
            if self._speed_line(c):
                self._draw_speed(p, c, row, r)
            else:
                self._draw_volume(p, c, row, r)
        if c.get("beat", {}).get("on") and r.height() > 10:
            # BPM alignment: a tick per grid line along the top, longer and yellow on the beat
            # (the grid moves with a dragged clip)
            shift = start - c["start_us"]
            lines = self._beat_lines(c, self._sec(max(self.header_w, lo - SEEN_PAD)) * US - shift, self._sec(min(w, hi + SEEN_PAD)) * US - shift, bars=True)
            if lines:
                p.save()
                p.setClipRect(r)
                pens, lengths = {}, {}
                for d, col in BEAT_COLORS.items():
                    col = QColor(col)
                    col.setAlpha(110 if dim else 235)
                    share, least, width = BEAT_TICKS[d]
                    pens[d] = QPen(col, width, Qt.SolidLine, Qt.FlatCap)
                    lengths[d] = min(r.height() - 2, max(least, r.height() * share))
                for t, d in lines:
                    bx = self._x((t + shift) / US)
                    p.setPen(pens.get(d, pens[1]))
                    p.drawLine(QPointF(bx, r.top() + 1), QPointF(bx, r.top() + 1 + lengths.get(d, lengths[1])))
                p.restore()
        if c["id"] == self.selected_id and not ghost:
            # keyframes of the selected clip, as diamonds along its bottom edge
            d = self.drag if self.drag and self.drag["mode"] == "key" and self.drag["clip"] is c else None
            p.setPen(QPen(QColor("#111114"), 1))
            for k in edit.key_times(c):
                moving = d is not None and abs(k - d["t0"]) <= edit.KEY_TOL_US
                kx = self._x((start + (d["t"] if moving else k)) / US)
                if self.header_w <= kx <= w:
                    ky = r.bottom() - 5
                    p.setBrush(QColor("#ffffff") if moving else theme.q("warning"))
                    p.drawPolygon([QPointF(kx, ky - 5), QPointF(kx + 5, ky), QPointF(kx, ky + 5), QPointF(kx - 5, ky)])

    # -- 編輯區域 (a compound mask's part) ------------------------------------------------------
    def set_matte_region(self, region):
        """{clip: id, t_off: us, duration: the compound's (video's) us, name, icon} to show, or None."""
        if region != self.matte_region:
            self.matte_region = region
            self.update()

    def _matte_rect(self):
        """(screen rect of the ghost, the clip) or (None, None)."""
        mr = self.matte_region
        if not mr:
            return None, None
        for i, t in enumerate(self.rows):
            for c in t["clips"]:
                if c["id"] == mr["clip"]:
                    d = self.drag if self.drag and self.drag.get("mode") == "matte" else None
                    off = d["t_off"] if d else mr["t_off"]
                    k = project.speed(c)
                    x0 = self._x((c["start_us"] - off / k) / US)
                    x1 = self._x((c["start_us"] + (mr["duration"] - off) / k) / US)
                    y, h = self.tops[i], self.base_h(i)
                    return QRectF(x0, y + 2, max(4.0, x1 - x0), h - 5), c
        return None, None

    def _draw_matte_region(self, p):
        r, c = self._matte_rect()
        if r is None:
            return
        p.save()
        p.setClipRect(QRectF(self.header_w, RULER_H, self.width() - self.header_w, self.height() - RULER_H))
        p.setPen(QPen(QColor("#d6a8ff"), 1.5, Qt.DashLine))
        p.setBrush(QColor(170, 110, 255, 60))
        p.drawRect(r)
        p.setPen(QColor("#f0e0ff"))
        name = self.matte_region.get("name") or tr("複合片段")
        icon = self.matte_region.get("icon") or "⧉"
        p.drawText(r.adjusted(6, 0, -6, 0), Qt.AlignLeft | Qt.AlignBottom, tr("{icon} {name}（編輯區域：左右拖曳）").format(icon=icon, name=name))
        p.restore()

    # -- volume line ----------------------------------------------------------------------------
    DB_LO, DB_HI = -40.0, 20.0

    def _vol_band(self, c, row):
        """(top, bottom) of the area the volume line moves in, or None (no line on this clip)."""
        if "volume" not in c or c["type"] not in ("audio", "video"):
            return None
        h = self.base_h(row)
        top, bottom = self.tops[row] + 5, self.tops[row] + h - 7       # the clip's whole height
        if c["type"] == "video" and h < 44 or bottom - top < 10:
            return None
        return top, bottom

    def _vol_y(self, g, band):
        db = 20 * math.log10(g) if g > 1e-5 else self.DB_LO
        f = (min(max(db, self.DB_LO), self.DB_HI) - self.DB_LO) / (self.DB_HI - self.DB_LO)
        return band[1] - f * (band[1] - band[0])

    def _vol_of_y(self, y, band):
        f = (band[1] - y) / max(1.0, band[1] - band[0])
        db = self.DB_LO + min(max(f, 0.0), 1.0) * (self.DB_HI - self.DB_LO)
        return 0.0 if f <= 0 else 10 ** (db / 20)

    def _volume(self, c):
        """The clip's volume, or the one being dragged."""
        d = self.drag
        if d and d["mode"] in ("vol", "volkey") and d["clip"] is c:
            return d["vol"]
        return c.get("volume", 1.0)

    def _vol_hit(self, pos, alt=False):
        """("vol" | "volkey", clip, row, key index or the keys a "vol" drag moves) under pos, or
        None. A keyframed line is only grabbed on a level stretch (its keys move), or anywhere
        with alt (every key: None)."""
        row = self._row_at(pos.y())
        if row is None or pos.x() < self.header_w or project.locked(self.rows[row]):
            return None
        clips = self.rows[row]["clips"]
        at = self._sec(pos.x()) * US
        i, j = span(clips, at, at)                      # (the clips under the pointer: not every clip of the row)
        for c in clips[i:j]:
            band = self._vol_band(c, row)
            x0, x1 = self._x(c["start_us"] / US), self._x((c["start_us"] + c["duration_us"]) / US)
            if band is None or not x0 + EDGE_PX <= pos.x() <= x1 - EDGE_PX:
                continue
            vol = c.get("volume", 1.0)
            if curves.is_animated(vol):
                for i, k in enumerate(vol["keys"]):
                    kx = self._x((c["start_us"] + k[0]) / US)
                    if abs(pos.x() - kx) <= 5 and abs(pos.y() - self._vol_y(k[1], band)) <= 5:
                        return "volkey", c, row, i
            t = (self._sec(pos.x()) * US) - c["start_us"]
            if abs(pos.y() - self._vol_y(curves.value(vol, t), band)) <= 4:
                if alt or not curves.is_animated(vol):
                    return "vol", c, row, None
                seg = level_stretch(vol["keys"], t)
                if seg is not None:
                    return "vol", c, row, seg
        return None

    def _draw_volume(self, p, c, row, r):
        band = self._vol_band(c, row)
        if band is None:
            return
        vol = self._volume(c)
        x0, x1 = max(r.left(), self.header_w), min(r.right(), self.width())
        p.save()
        p.setClipRect(r)
        p.setPen(QPen(theme.q("tl_guide"), 1.4))
        if curves.is_animated(vol):
            pts = []
            x = x0
            while True:
                t = self._sec(x) * US - c["start_us"]
                pts.append(QPointF(x, self._vol_y(curves.value(vol, t), band)))
                if x >= x1:
                    break
                x = min(x + 3, x1)
            p.drawPolyline(QPolygonF(pts))
            p.setPen(QPen(QColor("#111114"), 1))
            p.setBrush(theme.q("warning"))
            for k in vol["keys"]:
                kx = self._x((c["start_us"] + k[0]) / US)
                if x0 - 4 <= kx <= x1 + 4:
                    p.drawEllipse(QPointF(kx, self._vol_y(k[1], band)), 3.5, 3.5)
        else:
            y = self._vol_y(curves.value(vol, 0), band)
            p.drawLine(QPointF(x0, y), QPointF(x1, y))
        d = self.drag
        if d and d["mode"] in ("vol", "volkey") and d["clip"] is c and d["moved"]:
            g = d["shown"]
            text = "-∞ dB" if g <= 1e-5 else f"{20 * math.log10(g):+.1f} dB"
            p.setPen(theme.q("text"))
            p.drawText(QRectF(d["x"] + 8, band[0] - 2, 90, 14), Qt.AlignLeft | Qt.AlignVCenter, text)
        p.restore()

    # -- 曲線變速 line ------------------------------------------------------------------------------
    def _speed_line(self, c):
        return c["id"] in self.speed_lines and bool(c.get("speed_curve"))

    def toggle_speed_line(self, c):
        self.speed_lines ^= {c["id"]}
        self.update()

    def _speed_band(self, c, row):
        """(top, bottom) of the area the speed line moves in, or None."""
        top, bottom = self.tops[row] + 5, self.tops[row] + self.base_h(row) - 7
        return (top, bottom) if bottom - top >= 10 else None

    def _speed_points(self, c):
        d = self.drag
        if d and d["mode"] == "speedkey" and d["clip"] is c:
            return d["pts"]
        return project.curve_shown(c)

    def _speed_px(self, c, band, u, s):
        x = self._x((c["start_us"] + u * c["duration_us"]) / US)
        return QPointF(x, band[1] - y_of(s, project.curve_reverses(c)) * (band[1] - band[0]))

    def _speed_hit(self, pos):
        """(clip, row, point index or None: on the line) of a speed line under pos, or None."""
        row = self._row_at(pos.y())
        if row is None or pos.x() < self.header_w or project.locked(self.rows[row]) or not self.speed_lines:
            return None
        clips = self.rows[row]["clips"]
        i, j = span(clips, self._sec(pos.x() - 5) * US, self._sec(pos.x() + 5) * US)     # (the clips under the pointer)
        for c in clips[i:j]:
            if not self._speed_line(c):
                continue
            band = self._speed_band(c, row)
            x0, x1 = self._x(c["start_us"] / US), self._x((c["start_us"] + c["duration_us"]) / US)
            if band is None or not x0 - 5 <= pos.x() <= x1 + 5:
                continue
            pts = project.curve_shown(c)
            for i, (u, sp) in enumerate(pts):
                q = self._speed_px(c, band, u, sp)
                if abs(q.x() - pos.x()) <= 5 and abs(q.y() - pos.y()) <= 5:
                    return c, row, i
            u = (pos.x() - x0) / max(1.0, x1 - x0)
            if 0 < u < 1 and abs(self._speed_px(c, band, u, project.curve_speed(c, u * c["duration_us"])).y() - pos.y()) <= 5:
                return c, row, None
        return None

    def _draw_speed(self, p, c, row, r):
        band = self._speed_band(c, row)
        if band is None:
            return
        pts = self._speed_points(c)
        signed = project.curve_reverses(c)
        x0, x1 = max(r.left(), self.header_w), min(r.right(), self.width())
        cx0, cx1 = self._x(c["start_us"] / US), self._x((c["start_us"] + c["duration_us"]) / US)
        p.save()
        p.setClipRect(r)
        mid = self._speed_px(c, band, 0, 0.0 if signed else 1.0).y()
        p.setPen(QPen(theme.q("border"), 1, Qt.DotLine))
        p.drawLine(QPointF(x0, mid), QPointF(x1, mid))
        line = []
        held = self.drag is not None and self.drag["mode"] == "speedkey" and self.drag["clip"] is c
        x = x0
        while True:
            u = (x - cx0) / max(1.0, cx1 - cx0)
            sp = project.curve_speed_at(pts, u) if held else project.curve_speed(c, u * c["duration_us"])
            line.append(QPointF(x, self._speed_px(c, band, u, sp).y()))
            if x >= x1:
                break
            x = min(x + 3, x1)
        p.setPen(QPen(theme.q("info"), 1.6))
        p.drawPolyline(QPolygonF(line))
        d = self.drag if self.drag and self.drag["mode"] == "speedkey" and self.drag["clip"] is c else None
        p.setPen(QPen(QColor("#111114"), 1))
        for i, (u, sp) in enumerate(pts):
            q = self._speed_px(c, band, u, sp)
            p.setBrush(QColor("#ffb347") if d is not None and d["i"] == i else theme.q("info"))
            p.drawEllipse(q, 3.5, 3.5)
        if d is not None and d["moved"]:
            p.setPen(theme.q("text"))
            p.drawText(QRectF(d["x"] + 8, band[0] - 2, 90, 14), Qt.AlignLeft | Qt.AlignVCenter, f"{pts[d['i']][1]:.2f}x")
        p.restore()

    # -- mouse ----------------------------------------------------------------------------------
    def _key_hit(self, pos):
        """(clip, keyframe clip time) of the selected clip's diamond under pos, or (None, None)."""
        c = self.selected
        if c is None:
            return None, None
        row = self._row_of(c)
        if row is None:
            return None, None
        ky = self.tops[row] + 3 + (self.base_h(row) - 8) - 5
        if abs(pos.y() - ky) > 7 or pos.y() < RULER_H:
            return None, None
        best = None
        for k in edit.key_times(c):
            dx = abs(pos.x() - self._x((c["start_us"] + k) / US))
            if dx <= 7 and (best is None or dx < best[0]):
                best = (dx, k)
        return (c, best[1]) if best else (None, None)

    def _region_edge(self, x):
        """Pressed at screen x near an end of the time selection (as in FL Studio): the time of
        its other end, which stays while the drag moves this one; None elsewhere."""
        if self.mark_in is None and self.mark_out is None:
            return None
        a = (self.mark_in or 0) / self.fps
        b = ((self.mark_out + 1) if self.mark_out is not None else
             self.proj["duration_us"] / US * self.fps) / self.fps
        # (the end line is drawn at the last frame's start; either side of that frame grabs it)
        ends = [(abs(x - self._x(a)), b)]
        if self.mark_out is not None:
            ends += [(abs(x - self._x(self.mark_out / self.fps)), a), (abs(x - self._x(b)), a)]
        else:
            ends.append((abs(x - self._x(b)), a))
        dx, other = min(ends, key=lambda d: d[0])
        return other * US if dx <= SNAP_PX else None

    # -- G: Blender's grab ---------------------------------------------------------------------------
    def _grab_target(self):
        """(the selected clip, its row) when G, with the mouse over the timeline, would grab, else None."""
        c = self.selected
        if self.proj and self.auto.covers(QPointF(self.mapFromGlobal(QCursor.pos()))):
            return None
        if not (self.proj and c and self.isVisible() and self.underMouse() and self.drag is None):
            return None
        if escapekey.typing() is not None:               # (a node's words too: the focus is then the node editor's view)
            return None
        row = self._row_of(c, by_id=True)
        return None if row is None or project.locked(self.rows[row]) else (c, row)

    def _grab_filter(self, obj, e):
        if not isinstance(obj, QWidget) or obj.window() is not self.window():
            return False
        act = e.type() == QEvent.KeyPress
        k, mods = e.key(), e.modifiers() & ~Qt.KeypadModifier
        d = self.drag
        if d and d.get("modal"):
            if mods & (Qt.ControlModifier | Qt.AltModifier) or k not in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter, Qt.Key_G):
                return False
            if act and k != Qt.Key_G:
                self._grab_end(k != Qt.Key_Escape)
            e.accept()
            return True
        if not shortcuts.matches("timeline.grab", k, mods) or (target := self._grab_target()) is None:
            return False
        if act:
            self._grab_begin(*target)
        e.accept()                                       # (ShortcutOverride: no menu shortcut takes it)
        return True

    def _grab_begin(self, c, row):
        """G: the selected clips move along time (and tracks) with the pointer, as when dragged, till a click or Enter keeps
        them; Esc or the right button puts them back."""
        pos = self.mapFromGlobal(QCursor.pos())
        prow = self._row_at(pos.y())
        if len(self.selected_ids) > 1:
            d = {"clip": c, "mode": "group", "x0": pos.x(), "moved": False, "shift": 0, "ids": set(self.selected_ids),
                 "adding": False, "row0": row if prow is None else prow, "drow": 0}
        else:
            d = {"clip": c, "mode": "body", "x0": pos.x(), "row0": row, "row": row, "start": c["start_us"],
                 "end": c["start_us"] + c["duration_us"], "moved": False}
            if prow is not None:
                d["prow0"] = prow                        # (the pointer's row: the clip changes rows as the pointer does)
        d["modal"] = True
        self.drag = d
        self.update()

    def _grab_end(self, keep):
        d = self.drag
        if keep:
            del d["modal"]
            self.mouseReleaseEvent(None)                 # (as the button let go of a drag)
            return
        self.drag, self.into_lane = None, None
        self.wrap.stop(d.get("live"))
        self.setCursor(Qt.ArrowCursor)
        if d["moved"]:
            self.grabCancelled.emit()
        self.update()

    def mousePressEvent(self, e):
        if self.drag and self.drag.get("modal"):         # (the click that keeps a grab, the right button that puts it back)
            if e.button() in (Qt.LeftButton, Qt.RightButton):
                self._grab_end(e.button() == Qt.LeftButton)
            return
        nav = mousebind.pick(self.mouse_area, e, ("pan", "zoom")) if self.proj else None    # (按鍵行為: the middle button by default)
        if nav is not None:                                   # drag the view (Ctrl: zoom it)
            self.glide.stop()
            zoom = nav == "zoom"
            zx = self._zoom_x(e.position().x()) if zoom else e.position().x()
            self.drag = {"clip": None, "mode": "zoom" if zoom else "pan", "moved": False, "pos": e.position(),
                         "s": self.scroll_s, "y": self.scroll_y, "px": self.px_per_s, "zx": zx,
                         "at": self._sec(zx), "row": self._row_part(max(RULER_H, e.position().y())),
                         "vz": self.vzoom, "heights": dict(self.heights)}
            self.setCursor(Qt.SizeAllCursor if zoom else Qt.ClosedHandCursor)
            return
        if self.proj and e.button() == Qt.RightButton and e.position().x() >= self.header_w:
            # right-drag selects time; a right click without moving opens the menu (on release)
            t0 = self._region_edge(e.position().x())
            if t0 is None:
                t0 = self._snap(max(0.0, self._sec(e.position().x())) * US, None)
            else:
                self.setCursor(Qt.SizeHorCursor)
            self.drag = {"clip": None, "mode": "region", "moved": False, "pos": e.position(), "t0": t0}
            return
        self.glide.stop()
        if not self.proj or e.button() != Qt.LeftButton:
            return
        if not self._on_playhead(e.position()) or self.auto.hit(e.position()) and self.auto.hit(e.position())[0] == "point":
            if self.auto.press(e.position(), e.modifiers()):      # 自動化線
                return
        mk = self._marker_at(e.position())
        if mk is not None and not e.modifiers():              # a marker: click to go there, drag to move it
            self.drag = {"clip": None, "mode": "marker", "marker": mk, "t": mk["t_us"], "x0": e.position().x(),
                         "moved": False}
            return
        if self._on_header_edge(e.position()):                   # widen / narrow the track headers
            self.drag = {"clip": None, "mode": "header", "x0": e.position().x(), "w0": self.header_w, "moved": False}
            return
        if e.position().x() < self.header_w:
            edge = self._edge_at(e.position())
            if edge is not None:
                self.drag = {"clip": None, "mode": "resize", "ids": self._sized_with(edge), "y0": e.position().y(),
                             "h0": self.base_h(edge), "moved": False}
                return
            row = self._row_at(e.position().y())
            if row is not None:
                flag = self.header_button_at(row, e.position())
                if flag is not None:                         # (dragging on: more tracks the same way)
                    tid, on = self.rows[row]["id"], not self.flag_on(self.rows[row], flag)
                    key = f"drag:tracks:{next(PAINTS)}"
                    self.drag = {"clip": None, "mode": "paint", "flag": flag, "on": on, "row": row,
                                 "done": {tid}, "key": key, "moved": False}
                    self._set_flags(flag, [tid], on, key, 1)
                    return
                mods = e.modifiers()
                tid = self.rows[row]["id"]
                later = tid in self.selected_tracks and not mods & (Qt.ControlModifier | Qt.ShiftModifier)
                if not later:                                # (a picked one: it may be dragged with the rest)
                    self._click_header(row, mods)
                sound = self.rows[row]["kind"] == "audio"
                moving = [t["id"] for t in self.rows if t["id"] in self.selected_tracks
                          and (t["kind"] == "audio") == sound] if tid in self.selected_tracks else [tid]
                self.drag = {"clip": None, "mode": "tracks", "row": row, "y0": e.position().y(), "moved": False,
                             "ids": moving, "slot": None, "later": later}
            return
        if self.selected_tracks:                                  # a click among the clips: no tracks picked
            self.selected_tracks = set()
            self.update()
        pos = e.position()
        mr, mc = self._matte_rect()
        if mr is not None and mr.contains(pos) and not e.modifiers():     # 編輯區域: the compound's part
            self.drag = {"clip": None, "mode": "matte", "x0": pos.x(), "t_off0": self.matte_region["t_off"],
                         "t_off": self.matte_region["t_off"], "cid": mc["id"], "speed": project.speed(mc),
                         "moved": False}
            return
        if self._on_playhead(pos) and not e.modifiers():         # the playhead line: drag it
            self.drag = {"clip": None, "mode": "seek", "moved": False}
            self.update()
            return
        mods = e.modifiers()
        tx = self._tx_hit(pos) if not mods else None
        if tx is not None:                                       # 轉場: its block - a click picks it, its edges change its length
            row, j, zone = tx
            self.pick_transition(j.b["id"])
            self.drag = {"clip": None, "mode": "transition", "moved": False, "x0": pos.x(), "row": row, "id": j.b["id"],
                         "zone": zone, "cut": j.b["start_us"], "align": j.tr.get("align", "center"), "length": j.hi - j.lo,
                         "length0": j.hi - j.lo, "lo": j.lo, "hi": j.hi, "most": transitions.longest(self.rows[row], j.b)}
            return
        if self.picked_transition:                               # (a press anywhere else lets the block go)
            self.pick_transition(None)
        sh = self._speed_hit(pos) if mods == Qt.NoModifier else None
        if sh is not None and sh[2] is not None:                 # 曲線變速 line: a point
            c, row, i = sh
            self.select(c)
            self.drag = {"clip": c, "mode": "speedkey", "row": row, "i": i, "y0": pos.y(), "x0": pos.x(), "x": pos.x(),
                         "pts": [list(q) for q in project.curve_shown(c)], "moved": False}
            return
        vh = self._vol_hit(pos, alt=mods == Qt.AltModifier) if mods in (Qt.NoModifier, Qt.AltModifier) else None
        if vh is not None and not self._speed_line(vh[1]):
            kind, c, row, i = vh
            self.select(c)
            vol = copy.deepcopy(c.get("volume", 1.0))
            self.drag = {"clip": c, "mode": kind, "row": row, "i": i, "y0": pos.y(), "x0": pos.x(), "x": pos.x(),
                         "orig": copy.deepcopy(vol), "vol": vol, "moved": False,
                         "shown": curves.value(vol, self._sec(pos.x()) * US - c["start_us"]) if kind == "vol"
                         else vol["keys"][i][1]}
            return
        kc, kt = self._key_hit(pos)
        if kc is not None and not e.modifiers():
            self.drag = {"clip": kc, "mode": "key", "t0": kt, "t": kt, "x0": pos.x(), "moved": False}
            return
        fold = self._fold_hit(pos)
        if fold is not None and not e.modifiers():             # a group's ▸ / ▾: open or fold it
            self.toggle_group(fold)
            return
        adding = bool(e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier))
        ln, lc, lzone = self._lane_hit(pos)
        if lc is not None:                                     # a clip on an open group's lane
            if adding:
                ids = set(self.selected_ids) ^ {lc["id"]}
                self.set_selection(ids, lc["id"] if lc["id"] in ids else None)
                return
            self.select(lc)
            row = self._row_at(pos.y())
            self.drag = {"clip": lc, "mode": "lane_" + lzone, "x0": pos.x(), "row": row, "lane0": ln,
                         "lane_to": ln, "start": lc["start_us"], "end": lc["start_us"] + lc["duration_us"],
                         "moved": False}
            return
        row, c, zone = self._hit(pos)
        if c is None:
            if pos.y() < RULER_H or row is None and pos.y() < self.rows_end:
                self.drag = {"clip": None, "mode": "seek", "moved": False}
                self._seek_to(pos.x())
                self.update()
                return
            # empty track space: a click seeks (unless 使用習慣 says no) and clears, a drag draws a selection box
            self.drag = {"clip": None, "mode": "band", "moved": False, "x0": pos.x(), "y0": pos.y(),
                         "base": set(self.selected_ids) if adding else set(), "remove": None}
            return
        if adding:
            # Ctrl / Shift: the clip flips in or out of the selection, and dragging on draws a box
            # whose clips follow it (all selected, or all deselected when it was selected)
            base = set(self.selected_ids)
            remove = c["id"] in base
            ids = base - {c["id"]} if remove else base | {c["id"]}
            self.set_selection(ids, None if remove else c["id"])
            self.drag = {"clip": c, "mode": "band", "moved": False, "x0": pos.x(), "y0": pos.y(),
                         "base": base, "remove": remove}
            return
        if c["id"] not in self.selected_ids or len(self.selected_ids) == 1:
            self.select(c)
        else:
            self.set_selection(self.selected_ids, c["id"])
        if len(self.selected_ids) > 1 and zone == "body":
            self.drag = {"clip": c, "mode": "group", "x0": pos.x(), "moved": False, "shift": 0,
                         "ids": set(self.selected_ids), "adding": adding, "row0": row, "drow": 0}
            return
        self.drag = {"clip": c, "mode": zone, "x0": pos.x(), "row0": row, "row": row,
                     "start": c["start_us"], "end": c["start_us"] + c["duration_us"], "moved": False}
        if zone in ("start", "end") and len(self.selected_ids) > 1 and c["id"] in self.selected_ids:
            self.drag["trim_ids"] = set(self.selected_ids)       # (an edge of one of several picked clips: every one's edge goes the same way)
            self.drag["delta"] = 0.0

    def _wrap_area(self):
        """Where the pointer wraps in an endless drag: the tracks, scroll bar left out."""
        right = self.width() - (self.vbar.width() if self.vbar.isVisible() else 0)
        return QRectF(self.header_w, RULER_H, max(0, right - self.header_w), max(0, self.height() - RULER_H))

    def _follow(self, sec):
        """Scroll so time sec (where a drag is, which may be past the view's edges) is in view."""
        right = self.width() - (self.vbar.width() if self.vbar.isVisible() else 0)
        span = max(1.0, right - self.header_w) / self.px_per_s
        if sec > self.scroll_s + span:
            self.scroll_s = sec - span
        elif sec < self.scroll_s:
            self.scroll_s = max(0.0, sec)
        else:
            return
        self.update()

    def mouseMoveEvent(self, e):
        d = self.drag
        if d is None or d["mode"] not in WRAP_MODES:
            self._mouse_move(e, e.position())
            return
        if "wrap_s" not in d:                            # (this drag's first move)
            self.wrap.start("xy" if d["mode"] in ("pan", "zoom") else "x")
            d["wrap_s"] = self.scroll_s
            if d["mode"] == "pan":
                self.viewMovedByHand.emit()
        v = self.wrap.pos(e)
        if d["mode"] in ("pan", "zoom"):
            self._mouse_move(e, v)
            return
        # the drags count from where they began, on the view as it was then; what reads the
        # place under the pointer gets it on the view as it is now
        live = QPointF(v.x() - (self.scroll_s - d["wrap_s"]) * self.px_per_s, e.position().y())
        d["live"] = live
        self._mouse_move(e, live if d["mode"] in ("seek", "region") else QPointF(v.x(), live.y()), live)
        if self.drag is d and (d.get("moved") or d["mode"] == "seek"):
            self._follow(d["wrap_s"] + (v.x() - self.header_w) / self.px_per_s)

    def _mouse_move(self, e, pos, live=None):
        """A mouse move at pos (live: the same on the view as it is now, when they differ)."""
        d = self.drag
        if d is not None and d["mode"].startswith("auto_"):          # 自動化線
            self.auto.move(pos, e.modifiers())
            return
        if d is not None and d["mode"] in ("body", "group") and d["moved"] and not d.get("dup"):
            ids = d["ids"] if d["mode"] == "group" else [d["clip"]["id"]]
            self.into_lane = self._into_lane(pos if live is None else live, ids)
        if d is None and self._marker_at(pos) is not None:
            self.setCursor(Qt.PointingHandCursor)
            return
        if d is None:
            on = bool(self.proj) and self._on_playhead(pos) and not self._on_header_edge(pos)    # (the edge wins)
            if on != self.hover_playhead:
                self.hover_playhead = on
                self.update()
            shape = self.auto.cursor(pos, e.modifiers()) if self.proj else None
            if on and shape != Qt.SizeAllCursor:
                self.setCursor(Qt.SizeHorCursor)
                return
            if shape is not None:
                self.setCursor(shape)
                return
            if self.proj and self._on_header_edge(pos):
                self.setCursor(Qt.SplitHCursor)
                return
            if self.proj and self._edge_at(pos) is not None:
                self.setCursor(Qt.SizeVerCursor)
                return
            if self.proj and self._key_hit(pos)[0] is not None:
                self.setCursor(Qt.SizeHorCursor)
                return
            tx = self._tx_hit(pos) if self.proj else None
            if tx is not None:
                self.setCursor(Qt.SizeHorCursor if tx[2] != "body" else Qt.ArrowCursor)
                return
            sh = self._speed_hit(pos) if self.proj else None
            if sh is not None:
                self.setCursor(Qt.SizeAllCursor if sh[2] is not None else Qt.PointingHandCursor)
                return
            vh = self._vol_hit(pos, alt=bool(e.modifiers() & Qt.AltModifier)) if self.proj else None
            if vh is not None and not self._speed_line(vh[1]):
                self.setCursor(Qt.SizeAllCursor if vh[0] == "volkey" else Qt.SizeVerCursor)
                return
            _, c, zone = self._hit(pos) if self.proj else (None, None, None)
            if self.proj and c is None:                     # (a clip of an open group)
                zone = self._lane_hit(pos)[2]
            self.setCursor(Qt.SizeHorCursor if zone in ("start", "end") else Qt.ArrowCursor)
            return
        if d["mode"] == "transition":                           # 轉場: an edge of its block - its length
            if d["zone"] == "body" or (not d["moved"] and abs(pos.x() - d["x0"]) < DRAG_PX):
                return
            d["moved"] = True
            t = self.on_frame(self._snap(max(0.0, self._sec(pos.x())) * US, None))
            length = d["cut"] - t if d["align"] == "end" else t - d["cut"] if d["align"] == "start" else 2 * abs(t - d["cut"])
            d["length"] = int(round(min(max(length, self.frame_us(), transitions.MIN_US), d["most"])))
            d["lo"], d["hi"] = transitions.span(d["cut"], {"duration_us": d["length"], "align": d["align"]})
            self.setCursor(Qt.SizeHorCursor)
            self.update()
            return
        if d["mode"].startswith("lane_"):                       # a clip of an open group
            if not d["moved"] and abs(pos.x() - d["x0"]) < DRAG_PX:
                return
            d["moved"] = True
            c, ln0 = d["clip"], d["lane0"]
            g, abs0 = ln0["group"], ln0["abs0"]
            dt = (pos.x() - d["x0"]) / self.px_per_s * US
            s0, e0 = c["start_us"], c["start_us"] + c["duration_us"]
            if d["mode"] == "lane_body":
                start = self.on_frame(self._snap_span(abs0 + s0 + dt, e0 - s0, c)) - abs0
                ss = g.get("source_start_us", 0)               # (inside what the group shows of its content)
                d["start"] = min(max(float(ss), start), ss + g["duration_us"] - (e0 - s0))
                d["end"] = d["start"] + (e0 - s0)
                for ln in self.lanes(d["row"]):          # another lane of the same group, same kind
                    if ln["group"] is g and ln["y"] <= pos.y() < ln["y"] + ln["h"] and \
                            ln["track"]["kind"] == ln0["track"]["kind"]:
                        d["lane_to"] = ln
            elif d["mode"] == "lane_start":                     # (past the group's edges: it grows)
                d["start"] = min(max(self.on_frame(self._snap(abs0 + s0 + dt, c)) - abs0, s0 - self._source_room(c)),
                                 e0 - self.frame_us())
            else:
                d["end"] = max(self.on_frame(self._snap(abs0 + e0 + dt, c)) - abs0, s0 + self.frame_us())
            self.clipDragging.emit(c["id"], int(round(abs0 + d["start"])), int(round(d["end"] - d["start"])))
            self.update()
            return
        if d["mode"] == "marker":
            if not d["moved"] and abs(pos.x() - d["x0"]) < DRAG_PX:
                return
            d["moved"] = True
            raw = max(0.0, self._sec(pos.x())) * US
            t = self._snap(raw, None)
            d["t"] = int(round(t if t != raw else round(raw / US * self.fps) / self.fps * US))   # (else on a frame)
            self.setCursor(Qt.SizeHorCursor)
            self.update()
            return
        if d["mode"] == "matte":
            if not d["moved"] and abs(pos.x() - d["x0"]) < DRAG_PX:
                return
            d["moved"] = True
            frame = US / self.fps
            off = d["t_off0"] - (pos.x() - d["x0"]) / self.px_per_s * US * d["speed"]
            d["t_off"] = int(round(off / frame) * frame)
            self.matteOffsetLive.emit(d["cid"], d["t_off"])
            self.update()
            return
        if d["mode"] == "region":
            if not d["moved"] and abs(pos.x() - d["pos"].x()) < DRAG_PX:
                return
            d["moved"] = True
            t = self._snap(max(0.0, self._sec(pos.x())) * US, None)
            a, b = sorted((d["t0"], t))
            self.mark_in = round(a / US * self.fps)
            self.mark_out = max(self.mark_in, round(b / US * self.fps) - 1)
            self.marksChanged.emit()
            self.update()
            return
        if d["mode"] == "speedkey":
            if not d["moved"] and abs(pos.y() - d["y0"]) + abs(pos.x() - d["x0"]) < DRAG_PX:
                return
            d["moved"] = True
            d["x"] = pos.x()
            c, pts, i = d["clip"], d["pts"], d["i"]
            band = self._speed_band(c, d["row"])
            if band is not None:
                sp = s_of((band[1] - pos.y()) / max(1.0, band[1] - band[0]), project.curve_reverses(c))
                u = pts[i][0]
                if 0 < i < len(pts) - 1:                   # (the ends stay at the clip's start and end)
                    x0, x1 = self._x(c["start_us"] / US), self._x((c["start_us"] + c["duration_us"]) / US)
                    u = min(pts[i + 1][0] - 0.01, max(pts[i - 1][0] + 0.01, (pos.x() - x0) / max(1.0, x1 - x0)))
                pts[i] = [round(u, 4), round(sp, 4)]
            self.update()
            return
        if d["mode"] in ("vol", "volkey"):
            if not d["moved"] and abs(pos.y() - d["y0"]) + abs(pos.x() - d["x0"]) < DRAG_PX:
                return
            d["moved"] = True
            d["x"] = pos.x()
            band = self._vol_band(d["clip"], d["row"])
            c, orig = d["clip"], d["orig"]
            if d["mode"] == "vol":                         # the whole volume (or a level stretch), in dB steps
                db = -(pos.y() - d["y0"]) / max(1.0, band[1] - band[0]) * (self.DB_HI - self.DB_LO)
                k = 10 ** (db / 20)
                clamp = lambda g: min(10.0, max(0.0, g * k))
                if curves.is_animated(orig):
                    moving = d["i"]                         # None: every key
                    d["vol"] = {"keys": [[q[0], clamp(q[1]) if moving is None or j in moving else q[1]] + q[2:]
                                         for j, q in enumerate(orig["keys"])]}
                    d["shown"] = clamp(curves.value(orig, self._sec(d["x0"]) * US - c["start_us"]))
                else:
                    d["vol"] = d["shown"] = clamp(curves.value(orig, 0))
            else:                                          # one keyframe: value and time
                keys = [list(q) for q in orig["keys"]]
                i = d["i"]
                frame = US / self.fps
                t = keys[i][0] + (pos.x() - d["x0"]) / self.px_per_s * US
                lo = keys[i - 1][0] + frame if i > 0 else 0
                hi = keys[i + 1][0] - frame if i + 1 < len(keys) else c["duration_us"]
                keys[i][0] = int(min(max(round(t / frame) * frame, lo), hi))
                keys[i][1] = min(10.0, self._vol_of_y(self._vol_y(orig["keys"][i][1], band) + pos.y() - d["y0"], band))
                d["vol"], d["shown"] = {"keys": keys}, keys[i][1]
            self.update()
            return
        if d["mode"] == "key":
            if not d["moved"] and abs(pos.x() - d["x0"]) < DRAG_PX:
                return
            d["moved"] = True
            c = d["clip"]
            frame = US / self.fps
            t = d["t0"] + (pos.x() - d["x0"]) / self.px_per_s * US
            g = c["start_us"] + t                                   # snap on the timeline's frames
            snapped = self._snap(g, c)                              # or onto other clips' edges / keys
            g = snapped if snapped != g else round(g / frame) * frame
            others = [k for k in edit.key_times(c) if abs(k - d["t0"]) > edit.KEY_TOL_US]
            lo = max([k + frame for k in others if k < d["t0"]], default=0)
            hi = min([k - frame for k in others if k > d["t0"]], default=c["duration_us"])
            d["t"] = int(round(min(max(g - c["start_us"], lo), hi)))
            self.update()
            return
        if d["mode"] == "pan":
            self.scroll_s = max(0.0, d["s"] - (pos.x() - d["pos"].x()) / self.px_per_s)
            self.vbar.setValue(round(d["y"] - (pos.y() - d["pos"].y())))
            self.glide.sample(pos.x(), pos.y())
            self.update()
            return
        if d["mode"] == "zoom":                                 # around the press (or the place 使用習慣 sets); right / up: in
            v = pos - d["pos"]
            self.px_per_s = min(self.max_zoom(), max(self.min_zoom(), d["px"] * 2 ** (v.x() / 200)))
            self.scroll_s = max(0.0, d["at"] - (d["zx"] - self.header_w) / self.px_per_s)
            self.heights, self.vzoom = dict(d["heights"]), d["vz"]   # from the press: no rounding creep
            self.set_vzoom(d["vz"] * 2 ** (-v.y() / 200))
            i, f = d["row"]
            y = sum(self.row_h(j) for j in range(i)) + (f * self.row_h(i) if i < len(self.rows) else f)
            self.vbar.setValue(round(y - max(0.0, d["pos"].y() - RULER_H)))
            self.update()
            return
        if d["mode"] == "header":
            d["moved"] = True
            self.header_w = int(min(HEADER_MAX, max(HEADER_MIN, d["w0"] + pos.x() - d["x0"])))
            self.update()
            return
        if d["mode"] == "paint":
            self._paint_to(pos.y())
            return
        if d["mode"] == "tracks":
            if not d["moved"] and abs(pos.y() - d["y0"]) < 4:
                return
            d["moved"] = True
            d["slot"] = self._track_slot(pos.y(), self.rows[d["row"]]["kind"] == "audio")
            self.setCursor(Qt.ClosedHandCursor)
            self.update()
            return
        if d["mode"] == "resize":
            h = min(MAX_H, max(MIN_H, round(d["h0"] + pos.y() - d["y0"])))
            self.heights.update(dict.fromkeys(d["ids"], h))
            self._layout()
            self.update()
            return
        if d["mode"] == "seek":
            self._seek_to(pos.x())
            self.update()
            return
        if d["mode"] == "band":
            if not d["moved"] and abs(pos.x() - d["x0"]) + abs(pos.y() - d["y0"]) < DRAG_PX:
                return
            d["moved"] = True
            self.band = QRectF(QPointF(d["x0"], d["y0"]), pos).normalized()
            hit = {}                                    # clip id -> its distance from where the box began
            for i, tr in enumerate(self.rows):
                top, bottom = self.tops[i], self.tops[i] + self.row_h(i)
                if bottom < self.band.top() or top > self.band.bottom() or project.locked(tr):
                    continue
                for c in tr["clips"]:
                    left, right = self._x(c["start_us"] / US), self._x((c["start_us"] + c["duration_us"]) / US)
                    if left <= self.band.right() and right >= self.band.left():
                        hit[c["id"]] = math.hypot(max(left - d["x0"], 0, d["x0"] - right),
                                                  max(top - d["y0"], 0, d["y0"] - bottom))
            if d["remove"] is None and hit:              # the first clip reached: was it selected?
                d["remove"] = min(hit, key=hit.get) in d["base"]
            ids = d["base"] - hit.keys() if d["remove"] else d["base"] | hit.keys()
            if ids != self.selected_ids - self.locked_ids() and ids != d.get("last_ids"):
                d["last_ids"] = ids                      # (the inspector, curves and preview follow once, on letting go)
                d["told"] = False
                self.set_selection(ids, notify=False)
            else:
                self.update()
            return
        if d["mode"] in ("group", "body"):
            d["dup"] = bool(e.modifiers() & Qt.AltModifier)        # Alt: copies are dragged, the clips stay
        if d["mode"] == "group":
            if not d["moved"] and abs(pos.x() - d["x0"]) < DRAG_PX and self._row_at(pos.y()) == d["row0"]:
                return
            d["moved"] = True
            d["drow"] = self._group_rows(d, pos.y())
            c = d["clip"]
            dt = (pos.x() - d["x0"]) / self.px_per_s * US
            group = [k for t in self.rows for k in t["clips"] if k["id"] in d["ids"]]
            dt = max(dt, -min(k["start_us"] for k in group))
            # snap the clip under the mouse by its start or its end
            d["shift"] = self.on_frame(self._snap_span(c["start_us"] + dt, c["duration_us"], d["ids"])) - c["start_us"]
            self.update()
            return
        if not d["moved"] and abs(pos.x() - d["x0"]) < DRAG_PX and self._row_at(pos.y()) == d.get("prow0", d["row0"]):
            return
        d["moved"] = True
        c = d["clip"]
        dt = (pos.x() - d["x0"]) / self.px_per_s * US
        s0, e0 = c["start_us"], c["start_us"] + c["duration_us"]
        if d["mode"] == "body":
            start = max(0.0, self.on_frame(self._snap_span(max(0.0, s0 + dt), e0 - s0, c)))
            d["start"], d["end"] = start, start + (e0 - s0)
            row = self._row_at(pos.y())
            if row is not None and "prow0" in d:         # (a grab: by how many rows the pointer went, not which it is on)
                row += d["row0"] - d["prow0"]
                row = row if 0 <= row < len(self.rows) else None
            audio = self.rows[d["row0"]]["kind"] == "audio"
            d["new"] = None
            d["overlap"] = None
            if row is not None and (self.rows[row]["kind"] == "audio") == audio and \
                    (row == d["row0"] or not project.locked(self.rows[row])):     # (never onto a locked track)
                d["row"] = row
                tr = self.rows[row]
                if any(k is not c and k["start_us"] < d["end"] and k["start_us"] + k["duration_us"] > d["start"]
                       for k in tr["clips"]):
                    d["overlap"] = self._overlap_span(c, tr, d["start"], d["end"]) if self._shift(e) else None
                    if d["overlap"] is None:
                        d["new"] = "beside"             # that spot is taken: a new track next to it (pictures above, sound below)
            elif row is None and not audio and pos.y() < RULER_H:
                d["new"] = "top"                        # above the top layer: a new top track
            elif row is None and audio and pos.y() >= self.rows_end:
                d["new"] = "bottom"                     # below the last audio row
        elif d["mode"] == "start":
            d["start"] = min(max(self.on_frame(self._snap(s0 + dt, c)), s0 - self._source_room(c)), e0 - self.frame_us())
            if d.get("trim_ids"):
                group = [k for k in self.level_clips() if k["id"] in d["trim_ids"]]
                d["delta"] = min(max(d["start"] - s0, -min(k["start_us"] for k in group)),
                                 min(k["duration_us"] for k in group) - self.frame_us())
                d["start"] = s0 + d["delta"]
        else:
            d["end"] = max(self.on_frame(self._snap(e0 + dt, c)), s0 + self.frame_us())
            if d.get("trim_ids"):
                group = [k for k in self.level_clips() if k["id"] in d["trim_ids"]]
                d["delta"] = max(d["end"] - e0, self.frame_us() - min(k["duration_us"] for k in group))
                d["end"] = e0 + d["delta"]
        s1 = d.get("start", s0) if d["mode"] != "end" else s0
        e1 = d.get("end", e0) if d["mode"] != "start" else e0
        self.clipDragging.emit(c["id"], int(round(s1)), int(round(e1 - s1)))
        self.update()

    @staticmethod
    def _shift(e):
        return bool((e.modifiers() | QApplication.queryKeyboardModifiers()) & Qt.ShiftModifier)

    @staticmethod
    def _overlap_span(c, track, s, e):
        """(lo, hi) where clip c dropped at s - e on track would lie over one clip's head or tail (Shift + drag: the part
        that becomes a cross-fade, edit.overlap_move), or None where it cannot (more than one clip under it, all of one,
        a track of sound, a clip that draws nothing)."""
        if track["kind"] == "audio" or not transitions.can_join(c):
            return None
        under = [k for k in track["clips"] if k is not c and k["duration_us"] > 0
                 and k["start_us"] < e and k["start_us"] + k["duration_us"] > s]
        if len(under) != 1 or not transitions.can_join(under[0]):
            return None
        a, b = under[0]["start_us"], under[0]["start_us"] + under[0]["duration_us"]
        if a < s < b < e:
            lo, hi = s, b
        elif s < a < e < b:
            lo, hi = a, e
        else:
            return None
        if (e - s) - (hi - lo) < edit.MIN_US:
            return None
        rest = [k for k in track["clips"] if k is not c and k is not under[0]]
        if any(k["start_us"] < e and k["start_us"] + k["duration_us"] > s for k in rest):
            return None
        return lo, hi

    def _group_rows(self, d, y):
        """How many rows down (negative: up) the dragged group goes with the mouse at y: the row
        under the mouse, held to what every moving clip can reach among its own kind of track."""
        row = self._row_at(y)
        if row is None:
            row = 0 if y < RULER_H else len(self.rows) - 1
        n_vis = sum(1 for t in self.rows if t["kind"] != "audio")
        lo, hi = -len(self.rows), len(self.rows)
        moving = [i for i, t in enumerate(self.rows) if any(c["id"] in d["ids"] for c in t["clips"])]
        for i in moving:
            t = self.rows[i]
            a, b = (n_vis, len(self.rows) - 1) if t["kind"] == "audio" else (0, n_vis - 1)
            lo, hi = max(lo, a - i), min(hi, b - i)
        drow = min(max(row - d["row0"], lo), hi)
        if any(project.locked(self.rows[i + drow]) for i in moving if drow):
            return d.get("drow", 0)                         # (never onto a locked track: stay where it was)
        return drow

    def mouseReleaseEvent(self, e):
        if self.drag and self.drag.get("modal"):
            return
        d, self.drag = self.drag, None
        self.wrap.stop(d and d.get("live"))            # (the pointer where the drag ended up)
        if d and d["mode"].startswith("auto_"):            # 自動化線
            if self.auto.release(d) and habits.state["empty_click"] != "deselect":
                self._seek_to(e.position().x())
            return
        into, self.into_lane = self.into_lane, None
        if d and d["mode"] in ("body", "group") and d["moved"] and not d.get("dup") and into is not None:
            if d["mode"] == "group":                    # (onto a group's lane: into it, at the same shift)
                ids = sorted(d["ids"])
                start = min(k["start_us"] for k in self.level_clips() if k["id"] in d["ids"]) + d["shift"]
            else:
                ids, start = [d["clip"]["id"]], d["start"]
            self.intoGroupRequested.emit(ids, into["group"]["id"], into["track"]["id"], int(round(max(0, start))))
            self.update()
            return
        if d and d["mode"] == "transition":
            if d["moved"] and d["length"] != d["length0"]:
                self.transitionAction.emit("duration", d["id"], int(d["length"]))
            self.update()
            return
        if d and d["mode"].startswith("lane_"):
            c = d["clip"]
            if d["moved"] and d["mode"] == "lane_body":
                self.moveRequested.emit(c["id"], int(round(d["start"])), d["lane_to"]["track"]["id"])
            elif d["moved"] and d["mode"] == "lane_start":
                self.trimRequested.emit(c["id"], "start", int(round(d["start"])))
            elif d["moved"]:
                self.trimRequested.emit(c["id"], "end", int(round(d["end"])))
            self.update()
            return
        if d and d["mode"] == "marker":
            self.setCursor(Qt.ArrowCursor)
            if d["moved"] and d["t"] != d["marker"]["t_us"]:
                self.markerMoved.emit(d["marker"]["id"], d["t"])
            elif not d["moved"]:
                self.seekRequested.emit(round(d["marker"]["t_us"] / US * self.fps))
            self.update()
            return
        if d and d["mode"] == "matte":
            if d["moved"]:
                self.matte_region = dict(self.matte_region, t_off=d["t_off"])
                self.matteOffsetEdited.emit(d["cid"], d["t_off"])
            self.update()
            return
        if d and d["mode"] == "region":
            self.setCursor(Qt.ArrowCursor)
            if not d["moved"]:
                self._menu(e.position().toPoint(), e.globalPosition().toPoint())
            return
        if d and d["mode"] == "speedkey":
            if d["moved"]:
                self.speedCurveEdited.emit(d["clip"]["id"], d["pts"])
            self.update()
            return
        if d and d["mode"] in ("vol", "volkey"):
            if d["moved"]:
                self.volumeEdited.emit(d["clip"]["id"], d["vol"])
            self.update()
            return
        if d and d["mode"] == "key":
            if d["moved"] and d["t"] != d["t0"]:
                self.keyMoveRequested.emit(d["clip"]["id"], int(d["t0"]), int(d["t"]))
            elif not d["moved"]:                        # a click goes to the keyframe
                self.seekRequested.emit(round((d["clip"]["start_us"] + d["t0"]) / US * self.fps))
            self.update()
            return
        if d and d["mode"] in ("pan", "zoom"):
            self.setCursor(Qt.ArrowCursor)
            if d["mode"] == "pan":
                self.glide.release()
        if d and d["mode"] == "seek":
            self.update()                               # (its guide line goes)
        if d and d["mode"] == "tracks":
            self.setCursor(Qt.ArrowCursor)
            if d["moved"] and d["slot"] is not None:
                ids = [t["id"] for t in self.rows]
                order = edit.reordered(ids, set(d["ids"]), d["slot"])
                if order != ids:
                    self.tracksReordered.emit(order)
            elif not d["moved"] and d["later"]:              # a plain click on a picked track: it alone
                self._click_header(d["row"], Qt.NoModifier)
            self.update()
            return
        if not d or d["mode"] in ("seek", "resize", "pan", "zoom", "header", "paint"):
            return
        if d["mode"] == "band":
            self.band = None
            if d.get("told") is False:
                self.clipSelected.emit(self.selected)
            if not d["moved"] and d["clip"] is None:
                if not d["base"]:
                    self.select(None)
                if habits.state["empty_click"] != "deselect":    # (使用習慣: or it only clears the selection)
                    self._seek_to(e.position().x())
            self.update()
            return
        if d["mode"] == "group":
            if d["moved"] and d.get("dup"):
                self.dupMoveRequested.emit(sorted(d["ids"]), int(round(d["shift"])), d["drow"])
            elif d["moved"] and (d["shift"] or d["drow"]):
                self.groupMoveRequested.emit(sorted(d["ids"]), int(round(d["shift"])), d["drow"])
            elif not d["moved"] and not d["adding"]:
                self.select(d["clip"])                  # a plain click picks one of the group
            self.update()
            return
        c = d["clip"]
        if not d["moved"]:                              # clicking a clip only selects it (as in
            self.update()                               # Jianying): the playhead stays put
            return
        if d["mode"] == "body" and d.get("dup"):
            self.dupMoveRequested.emit([c["id"]], int(round(d["start"] - c["start_us"])),
                                       0 if d.get("new") in ("top", "bottom") else d["row"] - d["row0"])
        elif d["mode"] == "body" and d.get("overlap"):
            self.overlapRequested.emit(c["id"], int(round(d["start"])), self.rows[d["row"]]["id"])
        elif d["mode"] == "body" and d.get("new") == "beside":
            self.besideRequested.emit(c["id"], int(round(d["start"])), self.rows[d["row"]]["id"])
        elif d["mode"] == "body" and d.get("new"):
            self.newTrackRequested.emit(c["id"], int(round(d["start"])), d["new"] == "top")
        elif d["mode"] == "body":
            self.moveRequested.emit(c["id"], int(round(d["start"])), self.rows[d["row"]]["id"])
        elif d.get("trim_ids"):
            if round(d["delta"]):
                self.trimManyRequested.emit(sorted(d["trim_ids"]), d["mode"], int(round(d["delta"])))
        elif d["mode"] == "start":
            self.trimRequested.emit(c["id"], "start", int(round(d["start"])))
        else:
            self.trimRequested.emit(c["id"], "end", int(round(d["end"])))
        self.update()

    # -- drops from the media library -----------------------------------------------------------
    def _accepts(self, md):
        return (bool(self.proj) and (md.hasFormat(MEDIA_MIME) or md.hasFormat(FX_MIME) or md.hasFormat(SFXLIB_MIME)
                                     or md.hasFormat(TRANSITION_MIME))) or md.hasUrls()

    def dragEnterEvent(self, e):
        if self._accepts(e.mimeData()):
            e.setDropAction(Qt.CopyAction)
            e.accept()

    def dragMoveEvent(self, e):
        if not self._accepts(e.mimeData()):
            return
        pos = e.position()
        if self.proj and e.mimeData().hasFormat(TRANSITION_MIME):     # 轉場: onto the junction nearest the pointer, or nowhere
            self.drop_join = self._junction_at(pos)
            e.setDropAction(Qt.CopyAction if self.drop_join else Qt.IgnoreAction)
            e.setAccepted(self.drop_join is not None)
            self.update()
            return
        if self.proj:
            self.drop_at = (self._drop_row(pos.y()), max(0.0, self._sec(pos.x())) * US)
            md = e.mimeData()
            n = len(self._media_ids(md)) if md.hasFormat(MEDIA_MIME) else len(self._file_paths(md))
            self.drop_many = (n, self._across(e)) if n > 1 else None
            self.drop_replace = self._alt(e) and e.mimeData().hasFormat(MEDIA_MIME) and n <= 1
            if e.mimeData().hasFormat(SFXLIB_MIME):
                self.drop_clip = self._sound_target(pos)
            elif e.mimeData().hasFormat(FX_MIME):
                self.drop_clip = self._fx_target(pos)
            elif self.drop_replace:
                self.drop_clip = self._replace_target(pos)
            else:
                self.drop_clip = None
            if self.drop_clip is not None:                 # onto a clip: no time line, the clip is lit
                self.drop_at = None
            fx = e.mimeData().hasFormat(FX_MIME) or e.mimeData().hasFormat(SFXLIB_MIME)
            self.into_lane = None if fx or self.drop_clip is not None else self._into_lane(pos)
            if self.into_lane is not None:                 # onto an open group's lane: it is lit
                self.drop_at = None
        e.setDropAction(Qt.CopyAction)                     # (Alt must not turn the drop into a link)
        e.accept()
        self.update()

    def _drop_row(self, y):
        """The row a drop at y lands on: none over a locked track (a new track is made instead)."""
        row = self._row_at(y)
        return None if row is None or project.locked(self.rows[row]) else row

    @staticmethod
    def _media_ids(md):
        """Media library items in a drag (not compounds or built-in assets)."""
        if not md.hasFormat(MEDIA_MIME):
            return []
        return [i for i in bytes(md.data(MEDIA_MIME)).decode().split(",") if i.startswith("m")]

    @staticmethod
    def _file_paths(md):
        """Files (or folders) dragged in from the file manager."""
        return [u.toLocalFile() for u in md.urls() if u.isLocalFile()] if md.hasUrls() else []

    @staticmethod
    def _alt(e):
        return bool((e.modifiers() | QApplication.queryKeyboardModifiers()) & Qt.AltModifier)

    def _across(self, e):
        """Whether several media dropped together go one after another: they do, and with Alt on top of one another (a hundred photos
        dragged in at once were a hundred layers, all of them drawn for every frame); in a still compound the other way round."""
        return self._alt(e) == self.stacks()

    def _replace_target(self, pos):
        """The clip whose source media dropped at pos with Alt would replace."""
        _, c, _ = self._hit(pos)
        return c if c is not None and c["type"] in edit.REPLACEABLE + ("audio",) else None

    def replace_lit(self):
        """The clips an Alt-drop on drop_clip would give the new source: it, and with it the
        other selected clips of its kind (pictures or sounds) when it is selected."""
        c = self.drop_clip
        if c is None or c["id"] not in self.selected_ids:
            return [c] if c is not None else []
        sound = c["type"] == "audio"
        return [c] + [k for k in self.selected_clips() if k is not c and
                      (k["type"] == "audio" if sound else k["type"] in edit.REPLACEABLE)]

    def _fx_target(self, pos):
        """The clip a filter dropped at pos goes onto (pictures, texts, compounds, filter clips)."""
        _, c, _ = self._hit(pos)
        if c is None:                                       # (or a clip on an open group's lane)
            c = self._lane_hit(pos)[1]
        return c if c is not None and c["type"] in edit.VISUAL else None

    def _sound_target(self, pos):
        """The clip with sound a sound effect dropped at pos goes onto."""
        _, c, _ = self._hit(pos)
        if c is None:
            c = self._lane_hit(pos)[1]
        return c if c is not None and edit.has_sound(c) else None

    def leaveEvent(self, e):
        if self.hover_playhead:
            self.hover_playhead = False
            self.update()

    def dragLeaveEvent(self, e):
        self.into_lane = self.drop_join = None
        self.drop_at = self.drop_clip = self.drop_many = None
        self.drop_replace = False
        self.update()

    def dropEvent(self, e):
        lit = self.drop_clip                               # (what the user saw lit: the last move may differ from the release)
        self.drop_at = self.drop_clip = self.drop_many = None
        self.drop_replace = False
        self.into_lane = None
        pos = e.position()
        if e.mimeData().hasFormat(TRANSITION_MIME):          # 轉場 from the Library: onto a junction
            at, self.drop_join = self.drop_join or (self._junction_at(pos) if self.proj else None), None
            if at is not None:
                self.transitionDropped.emit(bytes(e.mimeData().data(TRANSITION_MIME)).decode("utf-8"), at[1]["id"])
                e.setDropAction(Qt.CopyAction)
                e.accept()
            self.update()
            return
        many = self._media_ids(e.mimeData())
        many = many if len(many) > 1 else None             # (with several, Alt lines them up instead)
        target = self._replace_target(pos) if self.proj and self._alt(e) and not many else None
        if target is not None and e.mimeData().hasFormat(MEDIA_MIME):     # Alt: replace that clip's source
            ident = bytes(e.mimeData().data(MEDIA_MIME)).decode().split(",")[0]
            self.replaceDropped.emit(ident, target["id"])
            e.setDropAction(Qt.CopyAction)
            e.accept()
            self.update()
            return
        if e.mimeData().hasFormat(SFXLIB_MIME):              # a sound effect or preset: onto a clip with sound
            c = lit if lit is not None else (self._sound_target(pos) if self.proj else None)
            if c is not None:
                self.soundFxDropped.emit(bytes(e.mimeData().data(SFXLIB_MIME)).decode("utf-8"), c["id"])
                e.acceptProposedAction()
            self.update()
            return
        if e.mimeData().hasFormat(FX_MIME):                  # a filter from the VFX tab
            if self.proj:
                ref = bytes(e.mimeData().data(FX_MIME)).decode("utf-8")
                row = self._drop_row(pos.y())
                c = lit if lit is not None and e.mimeData().hasFormat(FX_MIME) else self._fx_target(pos)
                tid = self.rows[row]["id"] if row is not None and self.rows[row]["kind"] != "audio" else ""
                self.filterDropped.emit(ref, c["id"] if c else "", tid, int(round(self.on_frame(max(0.0, self._sec(pos.x())) * US))))
                e.acceptProposedAction()
            self.update()
            return
        ln = self._into_lane(pos) if self.proj else None
        if ln is not None:                                   # onto an open group's lane: into the group
            md = e.mimeData()
            ids = [i for i in bytes(md.data(MEDIA_MIME)).decode().split(",") if i] if md.hasFormat(MEDIA_MIME) else []
            paths = [] if ids else self._file_paths(md)
            if ids or paths:
                self.groupDropped.emit(ids, paths, ln["group"]["id"], ln["track"]["id"],
                                       int(round(self.on_frame(max(0.0, self._sec(pos.x())) * US))))
                e.acceptProposedAction()
            self.update()
            return
        row = self._drop_row(pos.y()) if self.proj else None
        tid = self.rows[row]["id"] if row is not None else ""
        start = int(round(self.on_frame(max(0.0, self._sec(pos.x())) * US))) if self.proj else 0
        if not e.mimeData().hasFormat(MEDIA_MIME):           # files from the file manager
            paths = self._file_paths(e.mimeData())
            if paths:                                         # (stacked, or one after another with Alt)
                self.filesDropped.emit(paths, tid, start, self._across(e))
                e.acceptProposedAction()
            self.update()
            return
        if many:                                         # several library items: one edit
            self.mediaManyDropped.emit(many, tid, start, self._across(e))
            e.acceptProposedAction()
            self.update()
            return
        for ident in bytes(e.mimeData().data(MEDIA_MIME)).decode().split(","):
            if ident.startswith("cmp:"):                 # from the compound browser
                self.compoundDropped.emit(ident[4:], tid, start)
            elif ident.startswith(("asset:", "test:", "viz:", "text:", "scene3d:")):   # from the 內建素材 tab
                self.assetDropped.emit(ident, tid, start)
            elif ident.startswith("m"):
                self.mediaDropped.emit(ident, tid, start)
        e.acceptProposedAction()
        self.update()

    def clear_marks(self):
        if self.mark_in is not None or self.mark_out is not None:
            self.mark_in = self.mark_out = None
            self.marksChanged.emit()
            self.update()

    def contextMenuEvent(self, e):
        # menus from the mouse open on the right button's release (a right drag selects
        # time instead); the keyboard's menu key still opens one here
        if e.reason() == e.Reason.Mouse and e.pos().x() >= self.header_w:
            return
        self._menu(e.pos(), e.globalPos())

    def _menu(self, pos, global_pos):
        if not self.proj:
            return
        if pos.y() < RULER_H and pos.x() >= self.header_w:      # the ruler: markers
            self._marker_menu(self._marker_at(QPointF(pos)), global_pos, self._sec(pos.x()) * US)
            return
        if self.auto.menu(QPointF(pos), global_pos):
            return
        tx = self._tx_hit(QPointF(pos))
        if tx is not None:                               # 轉場: its block's own menu
            self._tx_menu(tx[1], global_pos)
            return
        sh = self._speed_hit(QPointF(pos))
        if sh is not None and sh[2] is not None:            # 曲線變速 line: a point (not the first nor the last) goes
            pts = project.curve_shown(sh[0])
            if 0 < sh[2] < len(pts) - 1:
                self.speedCurveEdited.emit(sh[0]["id"], [q for j, q in enumerate(pts) if j != sh[2]])
                return
        row, c, _ = self._hit(QPointF(pos))
        if row is None:                                  # below the tracks (or none yet): new tracks
            menu = Menu(self)
            if self._summon_items(menu):                 # 轉場's own tab, below its tracks: A / B back
                menu.addSeparator()
            menu.addAction(tr("新增畫面軌道"), lambda: self.trackAction.emit("add:video", ""))
            menu.addAction(tr("新增音訊軌道"), lambda: self.trackAction.emit("add:audio", ""))
            menu.exec(global_pos)
            return
        lane = None
        if c is None:                                    # (a clip on an open group's lane)
            lane, c, _ = self._lane_hit(QPointF(pos))
        menu = Menu(self)
        if pos.x() < self.header_w:
            track = self.rows[row]
            tid = track["id"]
            if tid not in self.selected_tracks:
                self.select_tracks({tid}, tid)
            n = len(self.selected_tracks)
            self._switch_menu(menu, tid)
            menu.addSeparator()
            if track["clips"]:
                ids = {c["id"] for c in track["clips"]}
                menu.addAction(tr("選取軌道上的所有片段"), lambda: self.set_selection(ids, track["clips"][0]["id"]))
                menu.addSeparator()
            items = [(tr("重新命名軌道…"), "rename"), (tr("軌道顏色…"), "color"), (tr("預設顏色"), "nocolor"), None]
            if track["clips"]:
                if track.get("color"):
                    items += [(tr("將軌道顏色套用到所有片段"), "clips:track")]
                items += [(tr("設定所有片段的顏色…"), "clips:pick"), (tr("所有片段改回預設顏色"), "clips:none"), None]
            if track["kind"] == "audio" or any(c["type"] in ("video", "compound") for c in track["clips"]):
                items += [(tr("軌道音量…"), "gain")]
            if track["kind"] == "audio" or any(c["type"] in ("video", "compound", "group") for c in track["clips"]):
                self.auto.fill_menu(menu.addMenu(tr("自動化線")), ("track", tid))
            if track["kind"] == "audio":
                self._input_menu(menu, track)
            items += [(tr("取消參考軌道") if track.get("reference") else tr("設為參考軌道（只在剪輯時看到 / 聽到）"),
                       "toggle:reference"), None]
            items += [(tr("上移", "timeline"), "up"), (tr("下移", "timeline"), "down"), None,
                      (tr("新增畫面軌道"), "add:video"), (tr("新增音訊軌道"), "add:audio"),
                      None, (tr("刪除 {n} 條軌道").format(n=n) if n > 1 else tr("刪除軌道"), "delete"), (tr("清除空軌道"), "clear_empty")]
            keys = {"delete": "edit.delete", "clear_empty": "edit.clear_empty_tracks", "rename": "edit.rename" if n == 1 else None}
            if bool(track.get("reference")) == all(t.get("reference") for t in self.rows if t["id"] in self.selected_tracks):
                keys["toggle:reference"] = "play.reference"      # (some of several: the item goes by the one clicked, R by them all)
            for it in items:
                if it is None:
                    menu.addSeparator()
                else:
                    a = menu.addAction(it[0], lambda a=it[1]: self.trackAction.emit(a, tid))     # (already translated)
                    shortcuts.hint(a, keys.get(it[1]))
        elif c is not None:
            if c["id"] not in self.selected_ids:
                self.select(c)
            items = [(tr("複製"), "copy"), (tr("剪下"), "cut"), (tr("貼上到播放頭"), "paste"), (tr("建立副本"), "duplicate"), None,
                     (tr("重新命名…") if len(self.selected_ids) < 2 else tr("全部重新命名（{n} 個）…").format(n=len(self.selected_ids)), "rename"),
                     (tr("顏色…"), "color"), (tr("預設顏色"), "nocolor"), None,
                     (tr("在播放頭分割"), "split"), (tr("頭尾對齊拍子"), "snap_beats"), (tr("打亂順序"), "shuffle"),
                     (tr("刪除"), "delete")]
            if edit.can_reverse_rows(self.proj, list(self.selected_ids)):        # (one above another)
                items.insert(items.index((tr("打亂順序"), "shuffle")) + 1, (tr("反轉排序"), "reverse_rows"))
            if c["type"] == "compound":
                comp = components.of_clip(c)
                head = [(tr("編輯元件") if comp else tr("編輯靜態片段") if project.is_static(c) else tr("編輯複合片段"), "enter"),
                        (tr("建立獨立副本"), "clone"), (tr("設為獨立（不再共用）"), "unique")]
                if comp:
                    head.append((tr("轉回靜態片段") if project.is_static(c) else tr("轉回複合片段"), "from_component"))
                elif c.get("compound_id"):
                    head.append((tr("轉為元件"), "to_component"))
                if c.get("compound_id") and not project.is_static(c) and edit.steady(c["compound"]):
                    head.append((tr("轉為靜態元件") if comp else tr("轉為靜態複合片段"), "to_static"))
                if c.get("compound_id"):                     # (not a nested timeline)
                    head.insert(1, (tr("展開到時間線"), "expand"))
                    head.append((tr("存到 Library…"), "save_library"))
                if features.has_design() and "kdesign" in (c.get("compound") or {}):   # (linked to a KiaseDesign file: importers/kdesign.py)
                    head.insert(1, (tr("在 KiaseDesign 中編輯"), "edit_design"))
                items = head + [None] + items
            n = sum(map(project.is_static, self.selected_clips()))
            if n:                                            # 批量匯出: the selection's still clips, each as a picture
                items += [None, (tr("匯出靜態片段圖片（{n} 張）…").format(n=n) if n > 1 else tr("匯出靜態片段圖片…"),
                                 "export_stills")]
            if project.is_group(c):
                m = project.group_matte(c, edit.time_in(self.pos / self.fps * US, edit.abs_start(self.proj, c["id"]), self.fps))
                head = [(tr("摺疊群組") if self.is_open(c) else tr("展開群組"), "fold"), (tr("解散群組"), "ungroup"),
                        (tr("設為獨立（不再共用）"), "unique"),
                        (tr("✓ 最下面的物件當遮罩") if m.get("on") else tr("最下面的物件當遮罩"), "group_matte"),
                        (tr("✓ 中心點跟隨最下層物件") if project.group_anchor(c) else tr("中心點跟隨最下層物件"), "group_anchor")]
                if edit.muted_inside(self.proj, [c["id"]]):
                    head.append((tr("取消群組裡的靜音"), "group_unmute"))
                if m.get("on"):
                    head.append((tr("✓ 反轉遮罩") if m.get("invert") else tr("反轉遮罩"), "group_invert"))
                items = head + [None] + items
            if c.get("matte_only"):
                items = [(tr("顯示這個片段（不再只當遮罩）"), "show_matte")] + [None] + items
            if c.get(transitions.SLOT) in ("a", "b") and self.transition_level() is not None:     # 轉場's A / B
                items = [(tr("預覽用的畫面…"), "slot_preview")] + \
                    ([(tr("預覽用原本的顏色"), "slot_preview_clear")] if not c.get("asset") else []) + [None] + items
            if c.get("effects") and c["type"] != "audio":
                items += [None, (tr("匯出調色為 LUT…"), "export_lut")]
            if svgfile.can_expand(c):
                items = [(tr("展開 SVG"), "expand_svg"), None] + items
            if c["type"] == "image" and (c.get("media") or {}).get("raw"):
                items = [(tr("RAW 沖洗…"), "develop_raw"), None] + items
            items += [None, (tr("建立群組"), "group")]                  # (sounds too: on sound tracks of the group)
            if all(k["type"] not in ("audio", "filter") for k in self.selected_clips()) and not (c.get("compound") or {}).get("auto_layout"):
                items.append((tr("加入自動排版"), "auto_layout"))
            if all(k["type"] != "audio" for k in self.selected_clips()):
                items += [None, (tr("建立靜態片段"), "make_static"), (tr("建立靜態元件"), "make_static_component"),
                          (tr("建立複合片段"), "make_compound"), (tr("建立元件"), "make_component"), (tr("建立 3D 場景"), "make_scene")]
            else:
                items += [None, (tr("建立複合片段"), "make_compound"), (tr("建立元件"), "make_component")]
            streams = build.audio_streams(c["media"]["path"]) if c["type"] in ("audio", "video") and c.get("media") else []
            if c["id"] in self.lost_ids or c["id"] in self.lost_inside:
                items = [(tr("重新連結素材…"), "relink"), None] + items
            if upright.is_kept(c):
                items = [(tr("照原檔方向修正"), "upright"), None] + items
            if c["type"] == "video":
                head = [(tr("動態追蹤"), "track_motion"), (tr("防手震…"), "stabilize"), (tr("分離音訊"), "detach_audio")]
                if len(streams) > 1:
                    head.append((tr("分離所有音軌（{n} 條）").format(n=len(streams)), "detach_all_audio"))
                items = head + [None] + items
            keys = CLIP_KEYS if len(self.selected_ids) != 1 else {**CLIP_KEYS, "enter": "Tab", "fold": "Tab"}     # (Tab: MainWindow.tab_level)
            for it in items:
                if it is None:
                    menu.addSeparator()
                else:
                    shortcuts.hint(menu.addAction(it[0], lambda a=it[1]: self.clipAction.emit(a, c["id"])), keys.get(it[1]))
            if c.get("speed_curve"):
                menu.addSeparator()
                menu.addAction(tr("✓ 時間軸上顯示速度曲線") if c["id"] in self.speed_lines else tr("時間軸上顯示速度曲線"),
                               lambda: self.toggle_speed_line(c))
            if len(streams) > 1:                              # 音軌: which of the file's sound streams plays
                menu.addSeparator()
                sub = menu.addMenu(tr("音軌", "timeline"))
                now = build.audio_stream(c)
                for n in range(len(streams)):
                    sub.addAction(("✓ " if n == now else "") + build.stream_label(streams, n),
                                  lambda n=n: self.clipAction.emit(f"audio_stream:{n}", c["id"]))
            sel = self.selected_clips()
            comp = self.proj.get("open_component")
            if comp is not None and all(k["type"] != "audio" for k in sel):     # 設為參數 (元件)
                menu.addSeparator()
                param_menu(menu, comp, sel, self.paramBind.emit, self.paramUnbind.emit)
            if sel or c:                                         # 移入群組: one of the level's groups
                skip = {k["id"] for g in sel for k in [g] + list(project.walk_clips(g.get("tracks") or []))}
                every = edit.abs_starts(self.proj)
                if c is not None and lane is not None:       # (the one it was picked on, when the group is shown more than once)
                    every[c["id"]] = int(lane["abs0"] + c["start_us"])
                inside = "".join("<" + i for i in lane["inside"]) if lane is not None else ""
                starts = [every[k["id"]] for k in sel or [c]]
                span = (min(starts), max(s + k["duration_us"] for s, k in zip(starts, sel or [c])))
                group_menu(menu, self.proj, skip, lambda g: self.clipAction.emit("into:" + g + inside, c["id"]),
                           span, lambda us: time_text(us, self.fps, self.timebase))
        else:                                          # a free spot on a track
            shortcuts.hint(menu.addAction(tr("貼上到播放頭"), lambda: self.clipAction.emit("paste", "")), "edit.paste")
            if row is not None and self.rows[row]["kind"] != "audio":
                tid = self.rows[row]["id"]
                menu.addAction(tr("新增空白靜態片段（在播放頭）"), lambda: self.clipAction.emit("new_static", tid))
                menu.addAction(tr("新增空白靜態元件（在播放頭）"), lambda: self.clipAction.emit("new_component", tid))
            if self.transition_level() is not None:
                menu.addSeparator()
                self._summon_items(menu)
        menu.exec(global_pos)

    def _summon_items(self, menu):
        """轉場's own tab: 召回 A / B for the placeholders it has none of (deleted by mistake). Whether any was added."""
        txc = self.transition_level()
        if txc is None:
            return False
        have = transitions.slots(txc)
        missing = [w for w in ("a", "b") if w not in have]
        for w in missing:
            menu.addAction(tr("召回 {w}").format(w=w.upper()), lambda w=w: self.clipAction.emit("summon:" + w, ""))
        return bool(missing)

    def _input_menu(self, menu, track):
        """錄音輸入: the microphone this sound track records from (the system's default unless picked)."""
        from .recorder import inputs
        sub = menu.addMenu(tr("錄音輸入"))
        have = (track.get("rec_input") or {}).get("id")
        a = sub.addAction(tr("系統預設"), lambda: self.trackAction.emit("rec_input:", track["id"]))
        a.setCheckable(True)
        a.setChecked(not have)
        for ident, name in inputs():
            a = sub.addAction(name, lambda i=ident: self.trackAction.emit("rec_input:" + i, track["id"]))
            a.setCheckable(True)
            a.setChecked(ident == have)

    def _switch_menu(self, menu, tid):
        """Lock, mute, hide and solo in a header's menu: the selected tracks, or every one."""
        sel = set(self.selected_tracks)
        for flag, set_label, clear_label in TRACK_SWITCHES:
            on, tids = self.switch_to(flag, sel)
            if tids:
                label = tr(set_label if on else clear_label)
                a = menu.addAction(tr("{name}（{n} 條）").format(name=label, n=len(tids)) if len(sel) > 1 else label,
                                   lambda a=f"flag:sel:{flag}:{int(on)}": self.trackAction.emit(a, tid))
                shortcuts.hint(a, SWITCH_KEYS.get(flag))
        every = menu.addMenu(tr("全部軌道"))
        for flag, (set_label, clear_label) in ALL_SWITCHES.items():
            on, tids = self.switch_to(flag) if set_label else (False, self.tracks_to_set(flag, False))
            a = every.addAction(tr(set_label if on else clear_label),
                                lambda a=f"flag:all:{flag}:{int(on)}": self.trackAction.emit(a, tid))
            a.setEnabled(bool(tids))
        menu.addAction(tr("選取所有軌道"), lambda: self.select_tracks({t["id"] for t in self.rows}, tid))

    def transition_level(self):
        """The transition compound the open level is (its own tab), or None."""
        comp = self.proj.get("open_component") if self.proj else None
        return comp if transitions.is_transition(comp) else None

    def _fixed_menu(self, menu, t_us):
        """轉場's own tab: the ruler's 固定長度 items - the In / Out range made one, or the section clicked freed."""
        txc = self.transition_level()
        if txc is None:
            return
        menu.addSeparator()
        if self.mark_in is not None and self.mark_out is not None and self.mark_out > self.mark_in:
            a, b = round(self.mark_in / self.fps * US), round(self.mark_out / self.fps * US)
            menu.addAction(tr("In／Out 範圍設成固定長度"), lambda: self.fixedRequested.emit(a, b, True))
        else:
            menu.addAction(tr("In／Out 範圍設成固定長度（先用 I、O 標出一段）")).setEnabled(False)
        hit = next(((a, b) for a, b in transitions.fixed(txc) if a <= t_us <= b), None)
        if hit is not None:
            menu.addAction(tr("取消這段的固定長度"), lambda: self.fixedRequested.emit(hit[0], hit[1], False))

    def _marker_menu(self, mk, global_pos, t_us=None):
        menu = Menu(self)
        if mk is not None:
            mid = mk["id"]
            menu.addAction(tr("重新命名標記…"), lambda: self.markerAction.emit("rename", mid))
            colors = menu.addMenu(tr("標記顏色"))
            for name, hexc in edit.MARKER_COLORS:
                pm = QPixmap(14, 14)
                pm.fill(QColor(hexc))
                a = colors.addAction(tr(name, "color"), lambda h=hexc: self.markerAction.emit("color:" + h, mid))
                a.setIcon(QIcon(pm))
                a.setCheckable(True)
                a.setChecked(mk.get("color") == hexc)
            colors.addSeparator()
            colors.addAction(tr("自訂顏色…"), lambda: self.markerAction.emit("color", mid))
            menu.addAction(tr("刪除標記"), lambda: self.markerAction.emit("delete", mid))
            menu.addSeparator()
        t = round(self.pos / self.fps * US)
        a = menu.addAction(tr("在播放頭新增標記"), lambda: self.markerAdd.emit(t))
        shortcuts.hint(a, None if self.selected_tracks else "play.marker")       # (with tracks picked the key mutes them)
        if self.markers():
            menu.addAction(tr("刪除所有標記"), lambda: self.markerAction.emit("delete", ""))
        if t_us is not None:
            self._fixed_menu(menu, t_us)
        menu.exec(global_pos)

    def mouseDoubleClickEvent(self, e):
        if not self.proj:
            return
        mk = self._marker_at(e.position())
        if mk is not None:
            self.drag = None
            self.markerAction.emit("rename", mk["id"])
            return
        if self.auto.double(e.position()):
            return
        if self._tx_hit(e.position()) is not None:     # (a transition's block: nothing under it is entered)
            return
        sh = self._speed_hit(e.position())
        if sh is not None:                             # 曲線變速 line: a new point there
            sc, _row, i = sh
            if i is None:
                pts = project.curve_shown(sc)
                x0, x1 = self._x(sc["start_us"] / US), self._x((sc["start_us"] + sc["duration_us"]) / US)
                u = (e.position().x() - x0) / max(1.0, x1 - x0)
                self.drag = None
                self.speedCurveEdited.emit(sc["id"], sorted(pts + [[round(u, 4), round(project.curve_speed(sc, u * sc["duration_us"]), 4)]]))
            return
        row, c, _ = self._hit(e.position())
        if row is None:
            return
        if e.position().x() < self.header_w:
            edge = self._edge_at(e.position())
            if edge is not None:                       # double-click the edge: default height
                for tid in self._sized_with(edge):
                    self.heights.pop(tid, None)
                self._layout()
                self.update()
                return
            if self.header_button_at(row, e.position()) is not None:
                self.mousePressEvent(e)                # (a second quick click on a button counts too)
            else:
                self.trackAction.emit("rename", self.rows[row]["id"])
        elif c is not None and project.is_group(c):
            self.toggle_group(c)
        elif c is not None and c["type"] == "compound":
            self.clipAction.emit("enter", c["id"])
        else:
            _ln, lc, _z = self._lane_hit(e.position())
            if lc is not None and project.is_group(lc):
                self.toggle_group(lc)
            elif lc is not None and lc["type"] == "compound":
                self.clipAction.emit("enter", lc["id"])

    WHEEL_CHANNEL = {"dx": "timeline_scroll", "dy": "timeline_scroll", "ctrl": "timeline_zoom", "alt": "timeline_zoom"}   # (inertia.py)

    def wheelEvent(self, e):
        if not self.proj:
            return
        n = wheel.notch(e)                               # Alt / Shift may turn the wheel sideways
        act = mousebind.pick(self.mouse_area, e, ("zoom_v", "zoom", "scroll", "hscroll"))     # (按鍵行為: Alt, Ctrl, Shift by default)
        part = {}
        if act == "zoom_v":                              # track height
            part["alt"] = n
        elif act == "zoom":                              # zoom time around the mouse (or the place 使用習慣 sets)
            part["ctrl"] = n
            self._wheel_x = self._zoom_x(e.position().x())
        elif act is not None:                            # a notch: 80 px sideways, 40 px up / down
            shift = act == "hscroll"
            dx, dy = wheel.pixels(e, 80, 80 if shift else 40)
            if shift:                                    # left / right
                dx, dy = dy if abs(dy) >= abs(dx) else dx, 0.0
            part["dx"], part["dy"] = dx, dy              # (a touchpad moves both ways at once)
            if dx:
                self.viewMovedByHand.emit()
        glide = {k: v for k, v in part.items() if not wheel.touchpad(e) and inertia.percent(self.WHEEL_CHANNEL[k])}
        self._wheel_apply({k: v for k, v in part.items() if k not in glide})   # (a touchpad's fingers already move it smoothly)
        if glide:
            queue = self.__dict__.setdefault("_wheel_queue", {})
            for k, v in glide.items():
                queue[k] = queue.get(k, 0.0) + v
            if not hasattr(self, "_wheel_timer"):
                self._wheel_timer = QTimer(self, interval=8)
                self._wheel_timer.timeout.connect(self._wheel_step)
            if not self._wheel_timer.isActive():
                self._wheel_last = time.monotonic()
                self._wheel_timer.start()
        self.update()

    def _wheel_step(self):
        now = time.monotonic()
        dt = (now - self._wheel_last) * 1000.0
        self._wheel_last = now
        queue = self._wheel_queue
        part = {}
        for key, left in list(queue.items()):
            k = 1.0 - 0.5 ** (dt / max(inertia.half_life_ms(self.WHEEL_CHANNEL[key]), 1.0))
            small = 0.5 if key in ("dx", "dy") else 0.01
            take = left if abs(left) * (1 - k) < small else left * k
            part[key] = take
            if take == left:
                del queue[key]
            else:
                queue[key] = left - take
        if not queue:
            self._wheel_timer.stop()
        self._wheel_apply(part)
        self.update()

    def _wheel_apply(self, part):
        if "alt" in part:
            self.set_vzoom(self.vzoom * 1.15 ** part["alt"])
        if "ctrl" in part:
            self.zoom_time(1.25 ** part["ctrl"], self._wheel_x)
        if "dx" in part:
            self.scroll_s = max(0.0, self.scroll_s - part["dx"] / self.px_per_s)
        if "dy" in part:
            self._wheel_y = getattr(self, "_wheel_y", 0.0) + part["dy"]
            whole = round(self._wheel_y)
            self._wheel_y -= whole                       # (the bar takes whole pixels: the rest waits for the next step)
            self.vbar.setValue(self.scroll_y - whole)

    def zoom_time(self, f, x):
        """Zoom time by f around x."""
        anchor = self._sec(x)
        self.px_per_s = min(self.max_zoom(), max(self.min_zoom(), self.px_per_s * f))
        self.scroll_s = max(0.0, anchor - (x - self.header_w) / self.px_per_s)

    def event(self, e):
        if e.type() == QEvent.ToolTip:                   # a marker's name, where the mouse is on it
            mk = self._marker_at(QPointF(e.pos()))
            tip = self.auto.tip(QPointF(e.pos())) if mk is None and self.proj else None
            if tip:
                QToolTip.showText(e.globalPos(), tip, self)
                return True
            if mk is None:
                QToolTip.hideText()
                e.ignore()
                return True
            QToolTip.showText(e.globalPos(), f"{mk['name']}\n{time_text(mk['t_us'], self.fps, self.timebase)}", self)
            return True
        f = wheel.pinch(e)
        if f is not None:                                # a touchpad's pinch zooms time
            if self.proj:
                self.zoom_time(f, self._zoom_x(e.position().x()))
                self.update()
            return True
        return super().event(e)
