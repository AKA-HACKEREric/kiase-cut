"""Preview canvas: shows frames and edits the selected clip with handles on the canvas.

Selection (never a clip on a locked track, project.locked: those only show and are snapped
to): click a clip to select it; Shift / Ctrl+click adds a clip to the selection or
takes it out, and a drag from where no clip is draws a box that selects every clip it
touches (Shift / Ctrl: added to the selection); a click on nothing selects nothing. Several
selected clips show their outlines in one dashed box and can only be moved together
(selectionPicked; movesLive / movesCommitted, {clip id: {x, y}}). Clips that overlap along x
make a column, along y a row; with the mouse over the selection, the gaps between columns
show an upright pink bar and the gaps between rows a flat one (in line with each column).
Dragging a bar sets every gap of its kind to the same width (the first column / row stays
put; 間距 shows it), so a row, a column or a grid is spaced evenly.

Transform: drag the clip to move it (it snaps to the canvas centre lines and edges, to
other visible clips' centres and edges and to equal spacing - centred between its
neighbours, or as far from one as two other clips are apart, shown in pink; Ctrl moves
freely); with Alt held the selection stays and copies of it are dragged instead (dupLive
while dragging, dupCommitted on release: {original clip id: {x, y}}), as in Lunacy. Drag a
corner or edge square to
scale it with the opposite corner / edge staying put (Alt: about its centre; the moving edges
snap to the same lines while the clip is upright or turned by a right angle, Ctrl scales
freely), drag the round
handle above it to rotate (a picture, video or compound clip also has a round handle inside each corner for 圓角: drag it in / out, Shift: all four) (Shift: 15° steps; it also settles on 0 / 90 / 180 / 270). It turns
and scales about its pivot (中心點, the ring with a cross, at its centre unless moved; with Alt a
scale drag keeps the pivot in place): drag the ring to move the pivot (Ctrl+drag while it is at
the centre, where a plain drag moves the clip) - x / y stay (a turned or scaled clip swings round the new pivot, as with CSS transform-origin) - and it snaps to the clip's centre, corners and edge middles (Shift: freely). With X / Y
scale linked a corner or an edge keeps their ratio; unlinked, a corner sets both freely (Shift
keeps the ratio) and an edge only its own axis. The anchor (錨點, the orange diamond: the point of the clip that 位置 places, unmoved while the pivot is) is dragged like the pivot (Alt+drag while it is at the centre): the diamond stays and the clip moves the other way. A picture, video or compound clip also has a round handle inside each corner for 圓角 (drag it in or out, Shift: all four; radius_*). A built-in asset (assets.py) is resized instead:
its 寬 / 高 change and its scale stays (an edge changes one side, a corner both, Shift keeps
their ratio); that drag reports group "multi": {"asset": {w, h}, "transform": {x, y}}. An Audio
Visualizer (viz.py) is resized the same way ("viz": {w, h}; its bar and line widths stay). So is a
text with a 文字框 (textlayout.py; not one as big as its words, which scales): an edge sets its
own side's box_w / box_h, a corner both (a box of 自動高度 gets a fixed height), "multi":
{"text": {box_w, box_h}, "transform": {x, y}}.

Mask mode (`mask_mode`, while the 遮罩 tab is open, or 編輯遮罩 of an effect's 範圍 in the
效果 tab: `mask_group` "mask" or "fxmask:<effect id>"; 編輯位置 of an effect's colour source:
"fxsrc:<effect id>:<colour param>", placed like a picture mask) edits only that mask: the clip itself
cannot be moved, scaled or turned there, and a click on another clip just selects it. The
mask outline is drawn where it cuts the clip (dimmed while the mask is switched off). Drag inside it to move it, the squares on its edges / corner to size it, the
round handle to rotate it and the arrow below it for the feather. A shape's corner with Shift, or any size handle while
the mask's 大小連動 (size_link) is on, keeps its width and height in proportion. The mask snaps to the
clip's centre and edges (and to a square, to full size, to feather 0 / 1) while it is dragged; Alt
drags freely. Snapped lines show in amber. A 複合片段 mask is a frame like a rectangle (no
feather) whose corner keeps the compound's proportions (Shift: free); the renderer draws the
compound itself in it (matte_preview, see render.py). 影片 masks are the same.

編輯位置 of a component's image parameter (the 屬性 tab: `mask_group` "place:<param id>") edits
where that picture sits in its layer the same way, through the layer's frame inside the
component (LayerFrame): drag it to move it, its squares to size it (no turning, no feather).

Groups (群組), as in Figma / Lunacy: a group is one box around its clips (GroupBox, through the group's transform):
a click on one of its clips selects the group (the outermost one not entered), then drag it by anything inside its box -
its clips or the space between them - to move it (its transform). It has the
handles of any clip, round what is in it (Box.outline), which scale and turn the group itself; its pivot begins in the middle
of that and dragging it (with Ctrl as long as it is in the frame, where a plain drag always moves the group) leaves the picture where it is (grouppivot.py), and its anchor shows only once it was moved. A double-click goes
in one level: the clip (or group) under the mouse inside it (groupPicked); while the selection is inside a group, a click
on another of its clips (or of a group around it) picks that one at once, a click outside leaves the groups. Ctrl (Cmd)
+click on a group picks the deepest clip under the mouse, whatever groups it is in (on a clip of no group it adds to the
selection, as Shift); Esc selects the group the selected clip is in (one level up). Shift adds clips of a group to the
selection and they are dragged together. A selected clip inside groups (selected on the canvas or the timeline) is moved,
scaled and turned on the canvas like any clip, however its groups are moved, scaled, turned or nested: its box is lifted
onto the canvas (lift(): pxf, the chain of group_xf), its handles are drawn where it shows, a handle drag is worked out in
its group's canvas (the mouse taken back through pxf) and a move, its snapping and align / space on the canvas, turned
back into x / y of its own (the same keys as any clip). Its path's nodes (the pen, pentool), a 路徑 mask drawn on it and
the words of a text clip typed on the canvas are on the preview's canvas the same way (Box.cxf(): its frame through pxf),
so they are where it shows however its groups shear it; the pen draws a new path into the group the selection is in
(penFinishedIn).

Align and space (the inspector's buttons, as Lunacy's): align_moves() lines the selected
clips up by their left / centre / right / top / middle / bottom edges (one clip: on the
canvas); spacing() and space_moves() put the same gap between neighbours (in the order of
their centres along the direction they spread in most), a typed gap or their average one;
a negative gap makes them overlap. Both give {clip id: {x / y}} for movesCommitted.

The view is moved about as in Blender's image editor: the wheel zooms around the mouse
(Ctrl+wheel too), the middle button drags the view (Shift+middle too), Ctrl+middle-drag
zooms smoothly (right / up: in), a touchpad's two-finger scroll moves it and its pinch zooms.
Every drag on the canvas is endless (無邊界, wrapdrag.py): the pointer reaching an edge of the
preview jumps to the other one and the drag goes on; what is moved or sized (a clip, a mask, a
selection box) keeps the view following it. The pointer hides while dragging and comes back
where the drag ended up.
Alt held over another clip (or the canvas) while clips are selected shows the distances between the selection and it, in canvas px (measure).
Rulers (標尺, 檢視 menu, the canvas keeps clear of them): a drag out of the top ruler makes a flat reference line, out of the left one
an upright one (the project's / compound's "guides": {"x": [px], "y": [px]}; guidesCommitted); drag one in the open to move it, back onto
the ruler to take it away (Ctrl: freely). Clips, drops and scaled edges settle on the lines (吸附到參考線) and on the grid (格線,
吸附到格線, grid_size canvas px; also what a reference line settles on).
With the mouse over the preview (and no text being typed): the arrow keys nudge the selected clips by a canvas pixel
(Shift: ten; movesCommitted), Shift+H / Shift+V flip them across / down, Home fits the canvas in the view,
numpad . frames the selection, numpad 1 shows it 1:1, numpad 2 / 4 / 8 at 1:2 / 1:4 / 1:8 and
Ctrl+numpad 2 / 4 / 8 at 2:1 / 4:1 / 8:1, numpad + / - zoom in / out, and Shift+B then a drag
zooms into the box dragged (Esc or the right button: not).

Double-clicking a text clip opens a box over it to type its words in (textEdited while
typing, one undo step); Ctrl+Enter or a click elsewhere closes it, Esc puts the words back.
A node's source (shape, text, picture...) also has an anchor (錨點, the orange diamond at its centre until moved): 位置 places it,
and the source turns and is sized about it. Alt+drag takes it off the centre (Ctrl: no settling on edges and corners); the
object stays where it is.

A text node of a node effect (編輯位置 of its fxsrc group) is edited the same way: its frame is what its
words take up (a clip box's eight handles, the ring at its centre, the round handle to turn it); an edge sets its
own side's 文字框 (box_w / box_h of the node, group "multi": {"fx:<effect id>": {...}}), a corner both - or, with no
box, scales its 字號; a double click types its words (sourceTextEdited) unless a string node gives them.

A selected shape (a built-in asset: 橢圓, 星形, 多邊形, 矩形) also has Lunacy's blue handles on itself - 弧掃, 開始, 比例,
內徑, 角數, 邊數, 圓角 - with its value in a blue label beside the one under the pointer (shapehandles.py).

Every drag shows live (paramsLive) and becomes one edit on release (paramsCommitted), in
the project's units: transform x / y in half-canvas units (y up), scale, clockwise degrees;
mask cx / cy in half-material units (y up), w / h as fractions of the material, feather.
A fullscreen window shows the same frames, with its own controls.

Media can be dragged onto the canvas from the media library, the Library tab, 內建素材, the
compound list or the file manager: mediaDropped reports them and where they were let go (centred
there: a top layer when a static compound is open, else a clip at the playhead). The point snaps
to the canvas centre lines and edges and to the centres and edges of the clips shown (Ctrl: freely),
and the lines it has snapped to are drawn. With Alt
held, media dropped on a picture clip replace its source (replaceDropped; on one of several
selected clips, all of them: 批量替換), and the clips that would change are outlined. Dropped
on a group (its box lit while they would), they go into it instead (移入群組).

G, R and S with the mouse over the preview (Blender's grab, rotate, scale): the selected clip (G: the whole selection)
follows the pointer - R turns about the pivot, S scales by how far the pointer is from it - till a click or Enter keeps
it; Esc or the right button puts it back. X / Y keep a G to one way; a typed number (px, degrees, times) says how much.
"""
import contextlib
import bisect
import copy
import json
import math
import os
import sys
import types

from PySide6.QtCore import QEvent, QLineF, QObject, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QFontMetricsF, QColor, QCursor, QFontMetrics, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPolygonF, QTextCursor, QTransform)
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QApplication, QComboBox, QFrame, QInputDialog, QLineEdit,
                               QPlainTextEdit, QTextEdit, QWidget)

from .. import assets, camera, components, curves, edit, fonts, gizmos, layoutrun, layoutslide, masks, mesh3d, nodegraph, project, render, shortcuts, sharedgl, textlayout, textvars
from ..i18n import N_, tr
from .. import theme
from . import escapekey
from . import appevents, icons, motion, mousebind, randomdialog, touch, typecaret, viewglide, wheel
from ..canvasgeo import (ANGLE_SNAP, ROT_PX, Box, CanvasFrame, GroupBox, LayerFrame, MaskGeo, _text_sizes, base_size,  # noqa: F401
                         disp_size, gap_snaps, grabs, group_xf, inner_xf, is_identity, lift, snap_angle, snap_others, text_frame,
                         text_node, unlift)       # (the canvas geometry moved to canvasgeo.py; imported back for this file and its users)
from .pencil import PencilMixin
from .pentool import PenMixin
from .trackgizmo import TrackMixin
from .shapehandles import ShapeHandlesMixin
from .timeline import timecode
from .view3d import View3D
from .zoomglide import ZoomGlide
from .wrapdrag import WrapDrag

SURROUND = "#2a2a2f"               # (what is round the canvas: lighter than a black picture, so the canvas shows)
CANVAS_EDGE = "#5a5a62"             # (and the line along the canvas edge)

US = 1_000_000
SNAP_PX = 7
HANDLE_PX = 4.5               # handle size on screen
PICK_PX = 9
PIVOT_PICK = 0.7              # the pivot's ring is picked closer than a handle (it sits on the clip)
RULER_PX = 18                 # width of the rulers along the top and left edge
GUIDE_COLOR = "#00eeff"       # the user's reference lines
theme.bind(__name__, SURROUND="pv_surround", CANVAS_EDGE="pv_edge", GUIDE_COLOR="pv_guide")
ZOOM_STEP = 1.25              # one wheel notch (as Blender's)
ZOOM_MIN, ZOOM_MAX = 0.05, 64.0   # view zoom, 1 = the canvas fits the widget
GIZMO_COLOR = "#4fc3f7"
theme.bind(__name__, GIZMO_COLOR="pv_gizmo")
SHAPE_TOOL_BLUE = "#1e8fff"                              # the shape being dragged out with the shape tool, and its size
# the colours of what the preview draws over the picture to edit it (Preview.marks: a design app on white artboards gives
# its own - DESIGN_MARKS in kiasedesign/canvas.py; these are KiaseCut's, for a dark picture)
MARKS = {"frame": "#ffffff", "frame_inner": "#e6e6e6", "handle": "#ffffff", "handle_edge": "#070707", "rot_handle": "#e6e6e6",
         "group_kids": "#9ec3ff", "multi": "#ffffff", "multi_box": "#e6e6e6", "marquee": "#e6e6e6", "marquee_fill": "#ffffff1c",
         "marquee_hit": "#ffffff", "guide": "#e6e6e6", "guide_dash": True, "gap": "#5cffb8", "gap_edge": "#ffffff",
         "gap_fill": "#5cffb832", "label": "#ffffff", "label_on": "#ffffff"}


def draw_handle(p, pt, k, round_=False, color="#ffffff"):
    s = HANDLE_PX * touch.scale() * k
    p.setPen(QPen(QColor("#070707"), 1 * k))
    p.setBrush(QColor(color))
    if round_:
        p.drawEllipse(pt, s / 1.6, s / 1.6)
    else:
        p.drawRect(QRectF(pt.x() - s / 2, pt.y() - s / 2, s, s))


def paint_custom_handle(p, h, pt, xf, k, col):
    """A handle of a particle system (gizmos.particle_handles): its style says how it looks, "from" a point it hangs on by a dashed line."""
    style = h["style"]
    if h.get("from") is not None:
        o = xf.map(QPointF(*h["from"]))
        for pen in (QPen(QColor("#070707"), 3 * k), QPen(col, 1.25 * k, Qt.DashLine)):
            p.setPen(pen)
            p.drawLine(o, pt)
        if style == "arrow":
            p.setBrush(col)
            p.drawEllipse(o, 2.5 * k, 2.5 * k)
            p.setBrush(Qt.NoBrush)
    if style == "hline":
        a, b = xf.map(QPointF(-h["span"] / 2, h["local"][1])), xf.map(QPointF(h["span"] / 2, h["local"][1]))
        for pen in (QPen(QColor("#070707"), 3.5 * k), QPen(col, 1.5 * k, Qt.DashLine)):
            p.setPen(pen)
            p.drawLine(a, b)
        draw_handle(p, pt, k, color=GIZMO_COLOR)
    elif style == "cross":
        r = 5 * k
        for w, c in ((3 * k, "#111114"), (1.25 * k, GIZMO_COLOR)):
            p.setPen(QPen(QColor(c), w))
            p.drawEllipse(pt, r, r)
            p.drawLine(pt - QPointF(2 * r, 0), pt + QPointF(2 * r, 0))
            p.drawLine(pt - QPointF(0, 2 * r), pt + QPointF(0, 2 * r))
    else:
        draw_handle(p, pt, k, round_=style in ("round", "arrow"), color=GIZMO_COLOR)
    if h.get("label"):
        f = p.font()
        f.setPixelSize(round(13 * k))
        p.setFont(f)
        p.setPen(col)
        p.drawText(pt + QPointF(9 * k, -7 * k), h["label"])


def paint_gizmo(p, e, box, k):
    """The handles of effect e (gizmos.handles) of the clip in box, drawn in canvas px with k canvas px to a screen px: a ring with a
    cross for a place, a square on a circle for a size, a round handle on a line for a turn."""
    xf = box.xf()
    col = QColor(GIZMO_COLOR)
    casing, line = QPen(QColor("#070707"), 3.5 * k), QPen(col, 1.5 * k)
    for h in gizmos.handles(e, box.t, box.dw, box.dh):
        pt = xf.map(QPointF(*h["local"]))
        kind = h["kind"]
        p.setBrush(Qt.NoBrush)
        if kind == "custom":                                   # (a particle system's)
            paint_custom_handle(p, h, pt, xf, k, col)
            continue
        if kind in ("radius", "angle"):
            c = h["centre"]
            ring = QPainterPath()
            rr = h["reach"] if kind == "angle" else math.hypot(h["local"][0] - c[0], h["local"][1] - c[1])
            ring.addEllipse(QPointF(*c), rr, rr)
            ring = xf.map(ring)
            for pen in (casing, QPen(col, 1.25 * k, Qt.DashLine)):
                p.setPen(pen)
                p.drawPath(ring)
            if kind == "angle":
                for pen in (casing, line):
                    p.setPen(pen)
                    p.drawLine(xf.map(QPointF(*c)), pt)
                draw_handle(p, pt, k, round_=True, color=GIZMO_COLOR)
            else:
                draw_handle(p, pt, k, color=GIZMO_COLOR)
        else:
            if kind == "offset":
                o = xf.map(QPointF(*h["origin"]))
                p.setPen(QPen(col, 1 * k, Qt.DashLine))
                p.drawLine(o, pt)
            r = 5 * k
            for w, c in ((3 * k, "#111114"), (1.25 * k, GIZMO_COLOR)):
                p.setPen(QPen(QColor(c), w))
                p.drawEllipse(pt, r, r)
                p.drawLine(pt - QPointF(2 * r, 0), pt + QPointF(2 * r, 0))
                p.drawLine(pt - QPointF(0, 2 * r), pt + QPointF(0, 2 * r))
            if h.get("label"):
                f = p.font()
                f.setPixelSize(round(13 * k))
                p.setFont(f)
                p.setPen(col)
                p.drawText(pt + QPointF(9 * k, -7 * k), h["label"])


QUAD_VERT = """#version 330
in vec2 pos; in vec2 uv; out vec2 v_uv;
void main() { v_uv = uv; gl_Position = vec4(pos, 0.0, 1.0); }"""
QUAD_FRAG = """#version 330
uniform sampler2D t; in vec2 v_uv; out vec4 c;
void main() {
    vec2 ex = dFdx(v_uv), ey = dFdy(v_uv);
    vec2 size = vec2(textureSize(t, 0));
    int n = int(clamp(ceil(max(length(ex * size), length(ey * size))), 1.0, 6.0));
    vec3 sum = vec3(0.0);
    for (int i = 0; i < n; i++) {
        for (int j = 0; j < n; j++) {
            vec2 o = (vec2(float(i), float(j)) + 0.5) / float(n) - 0.5;
            sum += texture(t, v_uv + ex * o.x + ey * o.y).rgb;
        }
    }
    c = vec4(sum / float(n * n), 1.0);
}"""
# (shown smaller than it is: each px the average of the texels it covers, a grid of smoothed reads - one read alone skips
# most of them, and a small thing that moves, a particle, a thin line, flickers and jumps from px to px)


# 預覽用 GPU 繪圖 when the setting was never touched. Not on a tablet: Qt paints what lies under a QOpenGLWidget again each
# time it shows a picture (the panel, the dock, the window: four backgrounds the size of the preview) and sends all of it
# to the screen's texture with the picture; an ordinary widget that fills itself is painted alone, a third less work a picture
GL_DEFAULT = sys.platform != "android"


def _gl_wanted():
    """Whether the preview is drawn on the GPU (a QOpenGLWidget; 設定 > 預覽用 GPU 繪圖, read once at start - it fixes the base class)."""
    if os.environ.get("KIASECUT_PREVIEW_GL", "1") == "0":
        return False
    if not sharedgl.widgets_supported():
        return False
    try:
        from PySide6.QtCore import QSettings
        return str(QSettings("KiaseCut", "KiaseCut").value("preview_gl", GL_DEFAULT)).lower() not in ("false", "0")
    except Exception:
        return False


try:
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
    GL_PREVIEW = _gl_wanted()
except ImportError:
    GL_PREVIEW = False
_Surface = QOpenGLWidget if GL_PREVIEW else QWidget


LOCKED_TEXT = N_("預覽更新已停用") if sys.platform == "android" else N_("預覽更新已停用（CapsLock）")
LOCKED_RED = "#c8322d"


def paint_locked(p, rect):
    """預覽鎖定's mark over a picture filling rect (a QRect): a red line round it, and a red band along its foot that
    says so - the picture shown is an old one."""
    p.save()
    p.resetTransform()
    p.setOpacity(1.0)
    p.setRenderHint(QPainter.Antialiasing, False)
    font = p.font()
    font.setPixelSize(12)
    font.setBold(True)
    p.setFont(font)
    fm = QFontMetrics(font)
    h = min(rect.height(), fm.height() + 6)
    band = QRect(rect.x(), rect.y() + rect.height() - h, rect.width(), h)
    p.fillRect(band, QColor(LOCKED_RED))
    p.setPen(QPen(QColor(LOCKED_RED), 2))
    p.setBrush(Qt.NoBrush)
    p.drawRect(rect.adjusted(1, 1, -1, -1))
    p.setPen(QColor("white"))
    p.drawText(band, Qt.AlignCenter, fm.elidedText(tr(LOCKED_TEXT), Qt.ElideRight, band.width() - 8))
    p.restore()


class Preview(TrackMixin, ShapeHandlesMixin, PenMixin, PencilMixin, _Surface):
    surround = None                             # the colour round the canvas, this canvas's own (None: the theme's, SURROUND)

    def mouse_area(self):
        """按鍵行為's area (mousemap.py): the 3D view's while it is on."""
        return "view3d" if self.view3d_on else "preview"

    clipPicked = Signal(object)                 # clip dict
    selectionPicked = Signal(object, object)    # {clip ids}, the primary one (or None): Shift / Ctrl+click, a box
    sceneCameraEdited = Signal(dict)            # the 3D view moved the scene's camera or its target: {x, y, z} or {tx, ty, tz}
    view3dChanged = Signal()                    # the 3D view's own camera moved: the picture is drawn again from it
    paramsLive = Signal(str, str, dict)         # clip id, group, {key: value} while dragging
    paramsCommitted = Signal(str, str, dict)    # the same on release
    follow_progress = None                      # (clip id, canvas QPointF) -> how far along its path the clip is there (0 - 1), or None
    movesLive = Signal(dict)                    # {clip id: {x, y}} while several clips are dragged
    movesCommitted = Signal(dict)               # the same on release
    groupPicked = Signal(object)                # a group's clip picked by double-clicking the group
    dupLive = Signal(dict)                      # {clip id: {x, y}}: copies of them dragged there (Alt)
    dupCommitted = Signal(dict)                 # the same on release: make the copies
    doubleClicked = Signal()
    textEdited = Signal(str, str)               # text clip id, its words: typed in on the canvas
    typingChanged = Signal()                        # words typed on the canvas: they, the caret or the selection changed
    sourceTextEdited = Signal(str, str, str, str)   # clip id, effect id, text node id, its words: typed in on the canvas
    regionChanged = Signal(object)              # (left, top, right, bottom) of what the widget shows, as fractions of the canvas
    renderWidth = Signal(int)                   # width of the canvas on screen, device px
    mediaDropped = Signal(list, list, float, float, str)  # idents, file paths, transform x / y there, group id or ""
    replaceDropped = Signal(str, str)           # media ident, clip it was Alt-dropped on (替換素材)
    textureFailed = Signal(str)                 # the GpuFrame could not be drawn: the player sends pictures from now on
    contextRequested = Signal(object, object)   # (global QPoint, id of the clip under the right click or None): the right-click menu is the window's
    penToggled = Signal(bool)                   # the pen tool started or ended
    pencilToggled = Signal(bool)                # the pencil tool started or ended
    pencilFinished = Signal(list)               # a path was drawn freehand: its parts, as penFinished's
    pencilFinishedIn = Signal(list, str)        # the same drawn in an entered group (as penFinishedIn)
    shapeToolToggled = Signal(bool)             # the shape tool started or ended
    shapeDrawn = Signal(str, object)            # a shape was dragged out: its preset key (assets), a QRectF in canvas px (a click: a default-sized one)
    penFinished = Signal(list)                  # a new path was drawn: its parts [{"nodes": [[x, y, in dx, in dy, out dx, out dy]], "closed"}] (canvas px)
    penFinishedIn = Signal(list, str)           # the same drawn in an entered group: the parts in that group's canvas (px), its id
    maskPathDrawn = Signal(str, list)           # clip id, the parts of a new 路徑 mask drawn on it, across the clip (0 - 1, y down)
    guidesCommitted = Signal(dict)              # {"x": [canvas px], "y": [canvas px]}: the reference lines after one was made, moved or taken away
    layoutDropped = Signal(str, object)         # a layer of an 自動排版 was dragged: its id, where the pointer let go (QPointF, px of its group's canvas)
    grabCancelled = Signal()                    # a G / R / S grab was put back (Esc / right button): draw the clips as they were
    trackPointsMoved = Signal(list)             # 動態追蹤: the points dragged to [[u, v]] (trackgizmo.py)
    selectToolRequested = Signal()              # V (快速鍵 preview.select): back to the select tool, as the tool strip's 選取

    def __init__(self, parent=None, interactive=True):
        super().__init__(parent)
        if GL_PREVIEW:
            self.setFormat(sharedgl.widget_format())     # (4 samples: smooth edges for the handles and guides, as the software painter's antialiasing)
            self.setUpdateBehavior(QOpenGLWidget.NoPartialUpdate)
        else:
            self.setAttribute(Qt.WA_OpaquePaintEvent)    # (it fills itself: what lies under it is not painted for every picture shown)
        self.img = None
        self._frame_img = None
        self.frame = None                  # a glrender.GpuFrame instead of img while the player keeps frames in the GPU (show_texture)
        self._mgl = None                   # (moderngl, its context of this widget's GL context, the program, the quad, its GL context)
        self.margin = 0.0                  # (the fraction of the canvas that self.img holds on every side of it)
        self.frame_rect = None             # (left, top, right, bottom) of the part of the canvas the frame holds, as fractions of it, when it is a part (a canvas too big to be drawn whole)
        self._region = None
        self.backdrop = None               # (a design app's sharp canvas, ui/canvas.py) the whole canvas, smaller, shown under a part where it does not reach
        self.pixel_grid = 0.0              # a grid along every canvas px from this zoom_percent() on (KiaseDesign's 像素格線); 0: none
        # (an app that shows more than the one canvas - KiaseDesign's page of artboards, kiasedesign/canvas.py; as they are, KiaseCut's)
        self.canvas_fill = "black"         # what the canvas is filled with under its picture; None: nothing (the surround shows through)
        self.canvas_edge = True            # the hair line round the canvas
        self.zoom_range = (ZOOM_MIN, ZOOM_MAX)     # what zoom_to keeps the zoom within (1 = the canvas fits the widget)
        self.dim_outside = True            # what the picture holds outside the canvas is drawn dimmed
        self.paint_under = None            # paint_under(painter): called once the surround is filled, before the canvas and its picture
        self.paint_over = None             # paint_over(painter): called once the picture is drawn, before the frames and handles
        self.picture_opacity = 1.0         # how the picture is laid on what paint_under drew: its opacity and composition mode (an
        self.picture_mode = None           #  app whose canvas is one layer among others: KiaseDesign's artboard); None: over
        self.boxes_stamp = None            # boxes_stamp() -> a value that changes whenever the scene's clips change without a new view (set_scene);
        #                                    given, visible_boxes() is worked out once per scene, time and selection (a canvas of thousands of
        #                                    layers measured them all for every paint and every mouse move). None: every time, as KiaseCut does
        self._boxes_memo = None
        self.marks = dict(MARKS)           # the colours of the editing marks (MARKS); a design app gives its own
        self._grid = None                  # (what the pixel grid's picture was made for, it): _paint_pixel_grid
        self._grid_at = None               # (where the canvas's corner was when the pixel grid was last painted)
        self._snap_memo = {}               # kind -> (the others, what else they were made from, the snap targets): _snap_targets
        self._track_boxes = {}             # (boxes_stamp given) id(track) -> (the track, what its boxes were made from, its boxes)
        self._kids = ((None, None), {}, {})  # (boxes_stamp given) ((stamp, time), {group's key: (its tracks, its boxes)}, {id(tracks): (tracks, the ids in them)})
        self._laid = (None, layoutslide.Kept())      # (... the stamp, what the 自動排版 are at each frame)
        self._digests = (None, {})         # (... the stamp, {id(track): (the track, its content's digest)} while it stays)
        self.track_digest = None           # (boxes_stamp given) track_digest(track) -> its digest (layerpictures.digest) while the
        #                                    document stays the same, or None (not told): a canvas that keeps them shares them
        self.W, self.H = 1920, 1080
        self.view = None
        self.t_us = 0
        self.selected_id = None
        self.selected_ids = set()               # the whole selection (with selected_id, the primary)
        self.interactive = interactive
        self.locked = False                              # 預覽鎖定: the picture is not renewed, and says so
        self.may_draw = lambda: True                     # asked as a shape, a stroke or a path is begun (the window says when it cannot be)
        self.shape_tool = None                           # 形狀工具: {"key", "a", "b"} (canvas px) while a shape is chosen / being dragged out
        self.pen = None                                  # 鋼筆工具 (pentool.py): its state while it draws or edits a path
        self._drawn_kept = None                          # (the lines of the selected 路徑 node as last painted: pentool.paint_drawn_node)
        self.pencil = None                               # 鉛筆工具 (pencil.py): {"pts" (the stroke being drawn), "into"} while it is on
        self.show_rulers = False                         # 標尺: along the top and left edge, reference lines are dragged out of them
        self.show_grid = False                           # 格線 (grid_size canvas px apart)
        self.grid_size = 50
        self.snap_grid = False                           # clips, masks and reference lines settle on the grid lines
        self.snap_guides = True                          # clips settle on the reference lines
        self.snap_objects = True                         # ... on the canvas's edges and middle and on the other clips (off: only
        #                                                  on reference lines and the grid; KiaseDesign's 吸附到物件)
        self.snap_px = SNAP_PX                           # how near (screen px) an edge must come to settle on a line
        self.show_snap_lines = True                      # the lines and equal gaps a drag settles on are drawn (智慧參考線)
        self.nudge_steps = (1, 10)                       # canvas px an arrow key moves the selection (with Shift: the second)
        self.grid_color = None                           # 格線's colour ("#rrggbbaa" / "#rrggbb"; None: a faint white)
        self.guide_color = None                          # the reference lines' colour (None: the theme's)
        self.extra_snap = None                           # () -> ([x], [y]) canvas px more lines settle on (KiaseDesign's 佈局指南)
        self.measure = None                              # (selection rect, other rect) while Alt is held over another clip or the canvas
        self.guide_live = None                           # ([x], [y]) while a reference line is dragged
        self.show_guides = True                          # 輔助線: the frame, handles and notes drawn over the picture (off: just the picture)
        self.whole_px = False                            # (KiaseDesign's) a drag ends on whole px - moved to them, sized to them; Ctrl: free
        self.grab_keys = True                            # G / R / S grab (or grab_keys(kind): whether that one - KiaseDesign's)
        self.mask_mode = False
        self.gizmo_node = None                  # the node of that node effect whose handles they are
        self.gizmo = None                       # id of the effect whose handles (gizmos.py) are on the canvas (編輯控制點)
        self.mask_group = "mask"                # which mask mask mode edits: the clip's, "fxmask:<effect id>"
        self.text_box = None                    # TextBox while a text clip's words are typed on the canvas
        self.type_drag = False                   # the mouse is selecting in those words
        self.drag = None
        self.guides = []
        self.mask_guides = []                   # (a, b) canvas points: lines a mask drag has snapped to
        self.gap_hover = None                   # several clips selected, the mouse over them: "group" / "handle"
        self.live = None                        # (group, values) shown while dragging
        self.zoom = 1.0                         # view zoom (1 = canvas fits the widget)
        self.nav_drag = None                    # a middle-button pan while the left button holds a drag (the drag's own is self.drag)
        self.pan = QPointF(0, 0)                # view offset, screen px
        self._flat_view = None                  # (zoom, pan) of the flat view while the 3D view is on
        self.box_zoom = False                   # Shift+B: the next left drag is a box to zoom into
        self.wrap = WrapDrag(self, lambda: QRectF(self.rect()))
        self.glide = viewglide.ViewGlide(self, self._glide_pan)         # (the view goes on a little after a middle-button drag)
        self.setMinimumSize(320, 180)
        self.setMouseTracking(True)
        self.lit_id = None                      # the clip a finger has held, to be dragged: it is white
        if interactive:                         # (a finger swipes the view; what is on it is picked and dragged only once held)
            touch.enable(self, hold_left=self._holds, lit=self._light_box, grip=self._grip)
        else:
            touch.enable(self)                  # (fingers: pinch zooms, two fingers move the view)
        self.accept_media = False               # media may be dropped on it (a static compound is open)
        self.drop_at = None                     # canvas point a drag from elsewhere is over
        self.drop_replace = []                  # boxes an Alt-drop there would give its media to
        self.drop_group = None                  # the group box a drop there would go into
        self.view3d = View3D(self)              # (3D 視角, view3d.py: the scene seen from outside)
        self.view3d_on = False
        self.setAcceptDrops(interactive)
        if interactive:                          # its keys work while the mouse is over it (see _view_key)
            appevents.watch(self, (QEvent.ShortcutOverride, QEvent.KeyPress, QEvent.KeyRelease), self.eventFilter)

    # -- state ------------------------------------------------------------------------------------
    def show_image(self, img):
        """img: the frame; when it holds what lies round the canvas too (its text "margin": the fraction of the canvas on
        every side), a preview that edits shows all of it, the other ones only the canvas."""
        self.img = img
        self.frame = None
        self.margin = 0.0
        self.frame_rect = None
        try:
            self.margin = max(0.0, float(img.text("margin") or 0.0)) if img is not None else 0.0
        except ValueError:
            pass
        if self.margin and not self.interactive:
            mx, my = round(img.width() * self.margin / (1 + 2 * self.margin)), round(img.height() * self.margin / (1 + 2 * self.margin))
            self.img = img.copy(mx, my, img.width() - 2 * mx, img.height() - 2 * my)
            self.margin = 0.0
        rect = img.text("rect") if img is not None else ""
        if rect:                                         # a part of the canvas (the frame is not all of it)
            try:
                self.frame_rect = tuple(float(v) for v in rect.strip("()").split(","))
            except ValueError:
                self.frame_rect = None
            else:
                self.margin = 0.0
                if not self.interactive:                 # (only the canvas: the part of the frame on it)
                    x0, y0, x1, y1 = self.frame_rect
                    c0, d0, c1, d1 = max(x0, 0.0), max(y0, 0.0), min(x1, 1.0), min(y1, 1.0)
                    sx, sy = img.width() / (x1 - x0), img.height() / (y1 - y0)
                    if c1 > c0 and d1 > d0:
                        self.img = img.copy(round((c0 - x0) * sx), round((d0 - y0) * sy), round((c1 - c0) * sx), round((d1 - d0) * sy))
                        self.frame_rect = (c0, d0, c1, d1)
        self.update()

    def set_backdrop(self, img):
        """img: the whole canvas (with its "margin" text), shown under a picture of a part of it (show_image with a "rect")
        where that does not reach - what a pan or a zoom out uncovers before the part is drawn again; None: none."""
        self.backdrop = img
        self.update()

    def show_texture(self, frame):
        """frame: a glrender.GpuFrame, drawn from its texture without a trip through the CPU (image() reads it when it is wanted)."""
        self.frame, self.img, self._frame_img = frame, None, None
        self.margin = frame.margin
        self.frame_rect = frame.rect
        self.update()

    def canvas_image(self):
        """The frame shown without what lies round the canvas, or None (also when only a part of the canvas is drawn)."""
        img = self.image()
        if img is None or self.frame_rect is not None:
            return None
        if not self.margin:
            return img
        mx = round(img.width() * self.margin / (1 + 2 * self.margin))
        my = round(img.height() * self.margin / (1 + 2 * self.margin))
        return img.copy(mx, my, img.width() - 2 * mx, img.height() - 2 * my)

    def image(self):
        """The frame shown as a QImage (read back from the GPU when it is a texture), or None."""
        if self.img is not None or self.frame is None:
            return self.img
        fr = self.frame
        if getattr(self, "_frame_img", None) is None:
            self.makeCurrent()
            try:
                mgl = self._gl_objects()
                tex = mgl[0].external_texture(fr.glo, (fr.w, fr.h), 4, 0, "f1")
                img = QImage(tex.read(), fr.w, fr.h, fr.w * 4, QImage.Format_RGBA8888).copy()
            except Exception:
                return None
            finally:
                self._restore_gl_state()
                self.doneCurrent()
            img.setText("margin", repr(fr.margin))
            self._frame_img = img
        return self._frame_img

    def small_image(self, most_w):
        """The canvas shown now (without what lies round it), at most most_w px wide, as a QImage, or None - for the 示波器. A frame
        left in a texture is made small on the GPU and only that is read back (the whole picture read back every frame held the
        player up); a picture in memory is cut and scaled here."""
        if self.frame is None:
            img = self.canvas_image() or self.image()
            if img is not None and img.width() > most_w:
                img = img.scaledToWidth(most_w, Qt.FastTransformation)
            return img
        fr = self.frame
        if fr.rect is not None:
            u0 = v0 = 0.0
        else:
            u0 = v0 = fr.margin / (1 + 2 * fr.margin)
        cw, ch = fr.w * (1 - 2 * u0), fr.h * (1 - 2 * v0)
        k = min(1.0, most_w / max(cw, 1.0))
        w, h = max(1, round(cw * k)), max(1, round(ch * k))
        self.makeCurrent()
        try:
            import moderngl
            import numpy as np
            ctx, prog, vao, _cur, vbo, samplers = self._gl_objects()
            key = ("small", w, h)
            fbo = samplers.get(key)
            if fbo is None:
                for old in [x for x in samplers if isinstance(x, tuple) and x[0] == "small"]:
                    samplers.pop(old).release()
                fbo = samplers[key] = ctx.simple_framebuffer((w, h), components=4)
            fbo.use()
            ctx.viewport = (0, 0, w, h)
            ctx.disable(moderngl.BLEND | moderngl.DEPTH_TEST | moderngl.CULL_FACE)
            u1, v1 = 1 - u0, 1 - v0               # (the texture's first row is the picture's top: put it where the read starts)
            vbo.write(np.array([-1, -1, u0, v0, 1, -1, u1, v0, -1, 1, u0, v1, 1, 1, u1, v1], "f4").tobytes())
            tex = ctx.external_texture(fr.glo, (fr.w, fr.h), 4, 0, "f1")
            sm = samplers.get(True)
            if sm is None:
                sm = samplers[True] = ctx.sampler(filter=(moderngl.LINEAR, moderngl.LINEAR), repeat_x=False, repeat_y=False)
            tex.use(0)
            sm.use(0)
            prog["t"].value = 0
            vao.render(moderngl.TRIANGLE_STRIP)
            data = fbo.read(components=4, alignment=1)
            img = QImage(data, w, h, w * 4, QImage.Format_RGBA8888_Premultiplied).copy()
        except Exception:                         # (a driver that will not: the whole picture read back, as before)
            img = None
        finally:
            self._restore_gl_state()
            self.doneCurrent()
        if img is None:
            img = self.canvas_image() or self.image()
            if img is not None and img.width() > most_w:
                img = img.scaledToWidth(most_w, Qt.FastTransformation)
        return img

    def _restore_gl_state(self):
        """Put back what a moderngl read changes in this widget's context and Qt takes for granted (no painter resets it
        outside beginNativePainting): with rows 1-byte aligned, the letters Qt uploads from then on come out sheared."""
        f = self.context().functions()
        f.glPixelStorei(0x0CF5, 4)          # GL_UNPACK_ALIGNMENT
        f.glPixelStorei(0x0D05, 4)          # GL_PACK_ALIGNMENT
        f.glActiveTexture(0x84C0)           # GL_TEXTURE0

    def _gl_objects(self):
        """(moderngl context, program, quad) of this widget's GL context (made when first wanted; made current by the caller)."""
        cur = self.context()
        if self._mgl is None or self._mgl[3] is not cur:
            import moderngl
            import numpy as np
            ctx = sharedgl.detect()
            prog = ctx.program(vertex_shader=QUAD_VERT, fragment_shader=QUAD_FRAG)
            vbo = ctx.buffer(reserve=4 * 4 * 4, dynamic=True)
            self._mgl = (ctx, prog, ctx.vertex_array(prog, [(vbo, "2f 2f", "pos", "uv")]), cur, vbo, {})
        return self._mgl

    def _paint_texture(self, p, dest):
        """Draw the GpuFrame's texture into dest (QRectF, widget px) under the painter p (native painting)."""
        import numpy as np
        import moderngl
        fr = self.frame
        p.beginNativePainting()
        try:
            ctx, prog, vao, _cur, vbo, samplers = self._gl_objects()
            dpr = self.devicePixelRatioF()
            W, H = max(1, round(self.width() * dpr)), max(1, round(self.height() * dpr))
            fb = ctx.detect_framebuffer(self.defaultFramebufferObject())
            fb.use()
            ctx.viewport = (0, 0, W, H)
            fb.scissor = None
            if not self.interactive:                       # (only the canvas, of a frame that holds what lies round it too)
                c = self._rect()
                fb.scissor = (round(c.left() * dpr), H - round(c.bottom() * dpr), round(c.width() * dpr), round(c.height() * dpr))
            ctx.disable(moderngl.BLEND | moderngl.DEPTH_TEST | moderngl.CULL_FACE)
            x0, x1 = dest.left() * dpr / W * 2 - 1, dest.right() * dpr / W * 2 - 1
            y0, y1 = 1 - dest.top() * dpr / H * 2, 1 - dest.bottom() * dpr / H * 2
            vbo.write(np.array([x0, y0, 0, 0, x1, y0, 1, 0, x0, y1, 0, 1, x1, y1, 1, 1], "f4").tobytes())
            tex = ctx.external_texture(fr.glo, (fr.w, fr.h), 4, 0, "f1")
            smooth = dest.width() * dpr < fr.w                  # (shown smaller: smoothed; zoomed in, the pixels stay square)
            sm = samplers.get(smooth)
            if sm is None:
                sm = samplers[smooth] = ctx.sampler(filter=(moderngl.LINEAR, moderngl.LINEAR) if smooth else (moderngl.NEAREST, moderngl.NEAREST),
                                                    repeat_x=False, repeat_y=False)
            tex.use(0)
            sm.use(0)
            prog["t"].value = 0
            vao.render(moderngl.TRIANGLE_STRIP)
        finally:
            p.endNativePainting()

    def set_scene(self, view, t_us, selected_id, selected_ids=None):
        self.view = view
        if view and (self.W, self.H) != (view["width"], view["height"]):
            self.W, self.H = view["width"], view["height"]
            self.zoom, self.pan = 1.0, QPointF(0, 0)          # (another resolution - a compound of its own size: the view fits it, not as the other one was left)
            self._flat_view = None
            self._view_changed()
            self._report_size()
        self.t_us = t_us
        self.selected_id = selected_id
        self.selected_ids = (set(selected_ids or ()) | {selected_id}) if selected_id else set()
        if self.view3d_on and not self.view3d.available():       # (a level without a camera: back to the flat view)
            self.view3d_on = False
            self._view3d_turned()
            self.view3dChanged.emit()
        self.pen_reload()
        if self.drag is None:
            self.update()

    def set_show_guides(self, on):
        self.show_guides = bool(on)
        if not on or self.pen is None:                   # (the pen tool keeps its cursor when it turns the guides on)
            self.unsetCursor()
        self._view_changed()

    def set_mask_mode(self, on, group="mask"):
        if self.pen is not None and self.pen.get("node"):
            if not on or group != self.pen["node"]:      # (another node, another clip: what was drawn into this one stays in it)
                self.pen_stop()
        if self.pencil is not None and self.pencil.get("node") not in (None, group if on else None):
            self.pencil_end()                            # (as the pen: it was for that node)
        if self.pen is not None and not self.pen.get("node") and (self.pen.get("mask") or self.pen.get("mask_for")) and (not on or group != "mask"):
            self.pen_end()                               # (a 路徑 mask is drawn and edited in mask mode only)
        if not on or group != self.mask_group:
            self._drawn_kept = None                      # (a picture as big as the preview)
        self.mask_mode, self.mask_group = on, group
        self.update()

    def set_gizmo(self, eid, nid=None):
        """Show the handles of effect eid on the canvas (None: none); nid: those of one node of a node effect."""
        if (eid, nid) != (self.gizmo, self.gizmo_node):
            self.gizmo, self.gizmo_node = eid, nid
            self.update()

    def gizmo_effect(self, box):
        """The effect (of box's clip) whose handles are shown, or None."""
        if box is not None and not self.mask_mode and not self.multi() and (box.clip["type"] in ("group", "compound") or camera.is_clip(box.clip)):
            cam = gizmos.camera_effect(box.clip, box.W, box.H)         # (a camera that is on: its handles are always there)
            if cam is not None:
                return cam
        if box is not None and not self.mask_mode and not self.multi() and not getattr(box, "group", False):
            own = gizmos.particle_effect(box.clip)               # (a particle object: its handles are always there)
            if own is not None:
                return own
        if not self.gizmo or box is None or self.mask_mode or self.multi() or getattr(box, "group", False):
            return None
        e = next((e for e in box.clip.get("effects") or [] if e["id"] == self.gizmo), None)
        if e is not None and self.gizmo_node:             # (a node of a node effect: its parameters, as an effect of its own)
            return gizmos.node_effect(e, self.gizmo_node, box.clip)
        return e if e is not None and gizmos.has_gizmo(e["filter"]) else None

    def gizmo_hit(self, box, m, k):
        """The handle (gizmos.handles, with its canvas point) under canvas point m, the last drawn first, or None."""
        e = self.gizmo_effect(box)
        if e is None:
            return None
        if e.get("canvas"):
            box = CanvasFrame(box)
        xf = box.xf()
        for h in reversed(gizmos.handles(e, box.t, box.dw, box.dh)):
            pt = xf.map(QPointF(*h["local"]))
            if self._near(pt, m, k):
                return dict(h, canvas=pt, effect=e["id"])
        return None

    def mask_of(self, clip):
        """The mask that mask mode edits on clip (編輯位置: a component picture's placement), or None."""
        if self.mask_group.startswith("place:"):
            p = components.param(components.of_clip(clip), self.mask_group[6:]) if components.of_clip(clip) else None
            return components.place_of(clip, p["id"]) if p and p["kind"] == "image" else None
        try:
            m = edit.holder(clip, self.mask_group)
        except (edit.EditError, KeyError):
            return None
        warp = self._source_warp(clip)                   # (a node's source put through a 透視 after it: its frame on that plane)
        if warp is not None:
            m = dict(m, warp=warp)
        drawn = self._source_node(clip) if self.mask_group.startswith("fxsrc:") else None
        if drawn is not None and nodegraph.is_drawn_path(drawn):
            return self._drawn_place(clip, m)
        if m.get("kind") == "text":                      # (a text node's frame is what its words take up, as a text clip's box is)
            box = self.selected_box()
            info = box is not None and box.clip["id"] == clip["id"] and text_node(clip, self.mask_group, box.t)
            if info:
                w, h = text_frame(info[3], self.H)
                return dict(m, w=w / max(box.dw, 1e-6), h=h / max(box.dh, 1e-6))
        elif self.mask_group.startswith("fxsrc:") and curves.value(m.get("fit", 0.0), 0) > 0:
            box, node = self.selected_box(), self._source_node(clip)
            if box is not None and box.clip["id"] == clip["id"] and node is not None and nodegraph.is_asset(node):
                size = nodegraph.fitted(curves.value(m.get("w", 1.0), box.t) * box.dw, curves.value(m.get("h", 1.0), box.t) * box.dh,
                                        curves.value(m["fit"], box.t))
                return dict(m, anchor_size=size)
        return m

    def _drawn_place(self, clip, m):
        """Source m of the 路徑 node being placed, with what is linked into its place: what is drawn on it is written by it."""
        eid, _, nid = self.mask_group[6:].partition(":")
        e = next(x for x in clip["effects"] if x["id"] == eid)
        g, box = e["graph"], self.selected_box()
        if box is None or box.clip["id"] != clip["id"] or not (g["nodes"][nid].get("group") or any(l["to"] == nid for l in g["links"])):
            return m
        vals = nodegraph.values.Values(None, {"graph": g, "params": e.get("params") or {}, "sources": e.get("sources")}, nodegraph.flatten(g),
                                       box.t, (box.dw, box.dh))
        return vals.placed(m, nid)

    def _source_warp(self, clip):
        """The QTransform (clip px -> clip px, with perspective) a 透視 node puts the source node being placed through
        (gizmos.source_warp), or None."""
        if not self.mask_group.startswith("fxsrc:"):
            return None
        box = self.selected_box()
        if box is None or box.clip["id"] != clip["id"]:
            return None
        eid, _, nid = self.mask_group[6:].partition(":")
        e = next((x for x in clip.get("effects") or [] if x["id"] == eid), None)
        if e is None or not isinstance(e.get("graph"), dict):
            return None
        try:
            w = gizmos.source_warp(e, nid, box.t, box.dw, box.dh)
        except Exception:
            return None
        if w is None:
            return None
        return QTransform(w[0][0], w[1][0], w[2][0], w[0][1], w[1][1], w[2][1], w[0][2], w[1][2], w[2][2])

    def _source_node(self, clip):
        """The source node (shape, text, picture, video...) whose place mask mode edits, or None: it has an anchor (錨點)."""
        if not self.mask_group.startswith("fxsrc:"):
            return None
        node = ((self._graph_of(clip) or {}).get("nodes") or {}).get(self.mask_group[6:].partition(":")[2])
        return node if node is not None and node.get("type") == nodegraph.SOURCE and node.get("kind") != nodegraph.VECTOR else None

    def _grabs_source_anchor(self, clip, g, m, k, mods):
        """As _grabs_anchor, for a node's source."""
        return self._source_node(clip) is not None and self._near(g.anchor_pt(), m, k * PIVOT_PICK) and (
            g.anchored() or bool(mods & Qt.AltModifier))

    def _source_anchor_values(self, g, q, free):
        """{anchor_x, anchor_y, cx, cy} for the anchor of a node's source dragged to q (its frame): the object stays where
        it is. The anchor settles on its middle, edges and corners (free: not)."""
        at = [q.x() / g.aw if g.aw > 1e-6 else 0.0, -q.y() / g.ah if g.ah > 1e-6 else 0.0]
        if not free:
            reach = self.snap_px * self._kd()
            for i, (size, s) in enumerate(((g.aw, g.box.s), (g.ah, g.box.sy))):
                hit = self._best([at[i]], [-0.5, 0.0, 0.5], reach / max(size * abs(s), 1e-6))
                if hit:
                    at[i] = hit[1]
        spot = g.local.map(QPointF(at[0] * g.aw, -at[1] * g.ah))
        return {"anchor_x": round(at[0], 5), "anchor_y": round(at[1], 5),
                "cx": round(spot.x() / (g.dw / 2), 5), "cy": round(-spot.y() / (g.dh / 2), 5)}

    def mask_frame(self, box, m=None):
        """(transform from the clip's 路徑 mask frame - centre origin, y down, clip px - to the canvas, its width, height); a
        clip inside moved, scaled or turned groups (lifted): onto the preview's canvas, through its groups' transforms. m: another mask than the
        clip's own (a node's source: mask_of)."""
        geo = MaskGeo(unlift(box), m)
        xf = geo.xf * box.pxf if getattr(box, "pxf", None) is not None else geo.xf
        return xf, 2 * geo.hw, 2 * geo.hh

    def _path_mask_box(self):
        """The selected clip's box when mask mode edits the clip's own mask (not an effect's), else None."""
        box = self.selected_box()
        if not self.mask_mode or self.mask_group != "mask" or box is None or self.multi() or getattr(box, "group", False):
            return None
        return box if box.clip["type"] in edit.MASKABLE else None

    def _path_mask_key(self, k, pen):
        """In mask mode: P (pen) draws a 路徑 mask on the selected clip (or edits the one it has), Enter edits it; else None."""
        box = self._path_mask_box()
        if box is None or self.pen is not None or self.drag is not None:
            return None
        m = box.clip.get("mask") or {}
        has = curves.value(m.get("kind"), box.t) == masks.PATH
        if pen:
            return (lambda: self.pen_edit_mask(box)) if has else (lambda: self.pen_begin(mask_for=box.clip["id"]))
        if k in (Qt.Key_Return, Qt.Key_Enter) and has:
            return lambda: self.pen_edit_mask(box)
        return None

    def mask_box(self, box):
        """What mask mode edits in: the clip's box, or for 編輯位置 its layer's frame (or None)."""
        if box is not None and self.mask_mode and self.mask_group.startswith("place:"):
            return LayerFrame(box, self.mask_group[6:])
        return box

    def _report_size(self):
        r = self._rect()
        i = self._ruler_inset()
        if r.width() > 0 and r.height() > 0:
            region = tuple(round(v, 4) for v in ((i - r.x()) / r.width(), (i - r.y()) / r.height(),
                                                 (self.width() - r.x()) / r.width(), (self.height() - r.y()) / r.height()))
            if region != self._region:
                self._region = region
                self.regionChanged.emit(region)
        self.renderWidth.emit(round(self._rect().width() * self.devicePixelRatioF()) if self.isVisible() else 0)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._report_size()
        self.place_penbar()

    def showEvent(self, e):                     # (a preview that is not seen - its panel hidden, a full screen panel over it - asks for no size)
        super().showEvent(e)
        self._report_size()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._report_size()

    def _ruler_inset(self):
        return RULER_PX if self.show_rulers and self.interactive and self.show_guides else 0

    def _rect(self):
        i = self._ruler_inset()
        w, h = self.width() - i, max(1, self.height() - i)
        a = self.W / self.H
        dw, dh = (h * a, h) if w / h > a else (w, w / a)
        dw, dh = dw * self.zoom, dh * self.zoom
        return QRectF(i + (w - dw) / 2 + self.pan.x(), i + (h - dh) / 2 + self.pan.y(), dw, dh)

    def _fit_size(self):
        """(w, h) the canvas has on the widget at zoom 1."""
        i = self._ruler_inset()
        w, h = self.width() - i, max(1, self.height() - i)
        a = self.W / self.H
        return (h * a, h) if w / max(1, h) > a else (w, w / a)

    def _drag_anchor(self):
        """(drag, the canvas point it has the pointer at, where the pointer is) of a drag going on - moving, resizing, a handle,
        a marquee: whatever the left button holds - or None. A drag counts on the view as it was when it began; the wheel or
        a middle-button drag changing the view meanwhile must not move what it holds (_drag_reanchor)."""
        d = self.drag
        if d is None or d.get("modal") or d["kind"] in ("pan", "zoomdrag", "zoombox") or "wrap_pan" not in d or "live" not in d:
            return None
        return d, QPointF(*self._to_canvas(d["live"])), d["live"] - self.pan + d["wrap_pan"]

    def _drag_reanchor(self, anchor, pointer=None):
        """The view changed (zoom, scroll, pan): the drag goes on from the same canvas point under the pointer (at `pointer`, else
        where it was) - what it holds stays with the pointer as it did - instead of being thrown off by the new view."""
        if anchor is None:
            return
        d, c, pos = anchor
        pos = pos if pointer is None else pointer
        q = self.canvas_to_widget(c.x(), c.y())
        d["wrap_pan"] = pos + self.pan - q
        d["live"] = QPointF(q)

    def zoom_to(self, z, at=None):
        """Zoom the view to z, the canvas point under at (widget px; the middle) staying there."""
        anchor = self._drag_anchor()
        z = min(self.zoom_range[1], max(self.zoom_range[0], z))
        at = QPointF(self.width() / 2, self.height() / 2) if at is None else QPointF(at)
        cx, cy = self._to_canvas(at)
        self.zoom = z
        r = self._rect()
        self.pan += at - QPointF(r.x() + cx / self.W * r.width(), r.y() + cy / self.H * r.height())
        self._drag_reanchor(anchor)
        self._view_changed()

    def view_target(self):
        """(zoom, pan) the view will rest at while it glides - a smooth zoom's notches still to spend (平滑縮放), the
        inertia after a middle-button drag - or None when it is not gliding. (What draws the picture can draw it for
        there at once: it was only drawn once the glide had ended, a blurred picture all the way.)"""
        zoom, pan, gliding = self.zoom, QPointF(self.pan), False
        g = getattr(self, "_zoom_glide", None)
        if g is not None and g.timer.isActive() and g.left:
            z = min(self.zoom_range[1], max(self.zoom_range[0], zoom * ZOOM_STEP ** g.left))
            at = QPointF(self.width() / 2, self.height() / 2) if g.anchor is None else QPointF(g.anchor)
            cx, cy = self._to_canvas(at)                 # (as zoom_to: the canvas point under the pointer stays there)
            self.zoom = z
            try:
                r = self._rect()
            finally:
                self.zoom = zoom
            pan += at - QPointF(r.x() + cx / self.W * r.width(), r.y() + cy / self.H * r.height())
            zoom, gliding = z, True
        dx, dy = self.glide.left()
        if dx or dy:
            pan += QPointF(dx, dy)
            gliding = True
        return (zoom, pan) if gliding else None

    @contextlib.contextmanager
    def at_target(self):
        """While inside: the view's zoom and place are those it glides to (view_target) - for working out what will be
        seen there; nothing is told, nothing painted. Gives whether it is gliding (False: left as it is)."""
        target = self.view_target()
        if target is None:
            yield False
            return
        was = self.zoom, self.pan
        self.zoom, self.pan = target[0], QPointF(target[1])
        try:
            yield True
        finally:
            self.zoom, self.pan = was

    def view_fit(self):
        self.zoom, self.pan = 1.0, QPointF(0, 0)
        self._view_changed()

    def view_ratio(self, ratio):
        """Canvas pixels at ratio screen pixels each (1: 1:1), about the middle of the view."""
        fw, _ = self._fit_size()
        self.zoom_to(self.W * ratio / self.devicePixelRatioF() / max(1.0, fw))

    def view_rect(self, l, r, t, b, margin=0.1):
        """Zoom and move the view so the canvas rectangle (left, right, top, bottom) fills it."""
        fw, fh = self._fit_size()
        w, h = max(1.0, r - l), max(1.0, b - t)
        z = min(ZOOM_MAX, max(ZOOM_MIN, min(self.W / w, self.H / h) / (1 + 2 * margin)))
        dw, dh = fw * z, fh * z
        self.zoom = z
        self.pan = QPointF(dw * (0.5 - (l + r) / 2 / self.W), dh * (0.5 - (t + b) / 2 / self.H))
        self._view_changed()

    # -- the view, for an app's own controls (the canvas interaction layer, ui/canvas.py) -----------
    def canvas_rect(self):
        """Where the canvas is on the widget (widget px)."""
        return self._rect()

    def to_canvas(self, pos):
        """(x, y) canvas px under widget point pos."""
        return self._to_canvas(pos)

    def view_changed(self):
        """Draw again after the app changed zoom / pan / rulers / grid itself (and tell regionChanged / renderWidth)."""
        self._view_changed()

    def zoom_percent(self):
        """Screen px per 100 canvas px (widget px: 100 = one canvas px on one widget px)."""
        return self._rect().width() / max(1, self.W) * 100

    def centre_on(self, cx, cy, at):
        """Move the view so canvas point (cx, cy) is at widget point at."""
        r = self._rect()
        self.pan += QPointF(at) - QPointF(r.x() + cx / self.W * r.width(), r.y() + cy / self.H * r.height())
        self._view_changed()

    def set_zoom_percent(self, p, within=None):
        """Zoom to p % (zoom_percent), the canvas centred in within (a QRectF of the widget not covered; None: all of it)."""
        within = QRectF(self.rect()) if within is None else within
        self.zoom = max(0.01, p / 100 / (self._fit_size()[0] / max(1, self.W)))
        self.centre_on(self.W / 2, self.H / 2, within.center())

    def fit_canvas_rect(self, l, r, t, b, within=None, margin=0.92):
        """Zoom and move the view so the canvas rectangle (left, right, top, bottom) fills `margin` of within (a QRectF of the
        widget not covered, as cards over the canvas leave it; None: all of it)."""
        within = QRectF(self.rect()) if within is None else within
        s = min(within.width() * margin / max(1.0, r - l), within.height() * margin / max(1.0, b - t))
        self.zoom = max(0.01, s / (self._fit_size()[0] / max(1, self.W)))
        self.centre_on((l + r) / 2, (t + b) / 2, within.center())

    def selection_rect(self):
        """(left, right, top, bottom) round the selected clips in canvas px, or None."""
        boxes = self._picked_boxes()
        return self._union(boxes) if boxes else None

    def view_selected(self):
        boxes = self._picked_boxes()
        if boxes:
            self.view_rect(*self._union(boxes))
        else:
            self.view_fit()

    def _holds(self, pos):
        """Whether a finger at pos is held before it picks or drags (not while the view is boxed or a grab is on)."""
        return self.show_guides and not self.box_zoom and not (self.drag and self.drag.get("modal")) and not self._on_handle(pos)

    def _on_handle(self, pos):
        """Whether pos is on a handle of what is selected (they are taken at once, without a hold - they are small and are no part of the view)."""
        if not self.view:
            return False
        if self.track_view is not None and self._track_hit(QPointF(pos)) is not None:      # (動態追蹤's points)
            return True
        x, y = self._to_canvas(QPointF(pos))
        m, k = QPointF(x, y), self._k()
        box, bm, bk = self._in_box(self.selected_box(), m, k)
        mbox = self.mask_box(box)
        if mbox is not None and self.masking(mbox):
            g = MaskGeo(mbox, self.mask_of(box.clip))
            return self._grabs_source_anchor(box.clip, g, bm, bk, Qt.NoModifier) or any(self._near(pt, bm, bk) for _n, pt in g.handles(bk))
        if box is not None and self.gizmo_hit(box, bm, bk) is not None:                     # (編輯控制點: an effect's handles)
            return True
        if box is not None and not self.mask_mode and not self.multi() and not self._bare(box):
            return (self._near(box.rot_handle(bk), bm, bk) or self._grabs_anchor(box, bm, bk, Qt.NoModifier)
                    or self._grabs_pivot(box, bm, bk, Qt.NoModifier)
                    or self._side_at(box, bm, bk) is not None)
        return self._gap_at(m, k) is not None

    def _light_box(self, pos, on):
        """The clip a finger holds goes white (on) until it is lifted: the selected one if it is on it, else the one under it."""
        lit = None
        if on and pos is not None:
            x, y = self._to_canvas(QPointF(pos))
            boxes = [b for b in self.visible_boxes() if not b.locked]
            hit = next((b for b in boxes if b.clip["id"] in self.selected_ids and grabs(b, x, y)), None) \
                or next((b for b in boxes if b.contains(x, y)), None)
            lit = hit.clip["id"] if hit is not None else None
        if lit != self.lit_id:
            self.lit_id = lit
            self.update()

    def _glide_pan(self, dx, dy):
        """The view goes on after a middle-button drag by the pixels the pointer would have moved it."""
        self.pan = self.pan + QPointF(dx, dy)
        self._view_changed()

    def _view_changed(self):
        if self.text_box is not None:                    # it stays over its clip
            box = next((b for b in self.visible_boxes() if b.clip["id"] == self.text_box.clip_id), None)
            if box is not None and self.text_box.source is None:
                self._place_text_box(box)
            elif box is not None and self.mask_mode and self.masking(self.mask_box(box)):
                self._place_text_box(MaskGeo(self.mask_box(box), self.mask_of(box.clip)))
        self._report_size()
        self.update()

    def _view3d_turned(self):
        """The 3D view went on or off. The 3D view fills the preview as it fits (its own camera is what moves): the flat view's zoom and
        place are put aside meanwhile."""
        self.view3d.pointer = self.view3d.lit = None
        self.unsetCursor()
        if self.view3d_on:
            self._flat_view = (self.zoom, QPointF(self.pan))
            self.zoom, self.pan = 1.0, QPointF(0, 0)
        else:
            (self.zoom, self.pan), self._flat_view = self._flat_view or (self.zoom, self.pan), None
        self._view_changed()

    def set_view3d(self, on):
        """The 3D 視角 (view3d.py) on or off; it only works for a level whose camera is on."""
        on = bool(on) and self.view3d.available()
        if on != self.view3d_on:
            self.view3d_on = on
            self._view3d_turned()
            if on:
                self.view3d.cam = None
            self.view3dChanged.emit()
            self.update()
        return on

    def render_camera(self):
        """The 3D view's own camera when it is on (the renderer draws from it), else None."""
        return self.view3d.render_camera() if self.view3d_on and self.view3d.available() else None

    def wheelEvent(self, e):
        if not self.interactive:
            return
        e.accept()
        if self.view3d_on:
            shift, ctrl = bool(e.modifiers() & Qt.ShiftModifier), bool(e.modifiers() & Qt.ControlModifier)
            act = mousebind.pick("view3d", e, ("zoom", "scroll", "hscroll"))      # (按鍵行為: Shift / Ctrl slide, else nearer)
            if wheel.touchpad(e):
                d = e.pixelDelta()
                self.view3d.swipe(d.x(), d.y(), shift, ctrl)
            elif act and (n := wheel.notch(e)):
                self.view3d.wheel(n, act == "scroll", act == "hscroll")
            return
        if wheel.touchpad(e) and not e.modifiers() & Qt.ControlModifier:   # two-finger scroll: moves the view
            anchor = self._drag_anchor()
            self.pan += QPointF(e.pixelDelta())
            self._drag_reanchor(anchor)
            self._view_changed()
            return
        n = wheel.notch(e)
        act = mousebind.pick("preview", e, ("zoom", "scroll", "hscroll"))     # (按鍵行為: the wheel zooms, whatever the keys)
        if act in ("scroll", "hscroll") and n:                             # (Lunacy / Figma: it scrolls; 60 px a notch)
            anchor = self._drag_anchor()
            self.pan += QPointF(n * 60, 0) if act == "hscroll" else QPointF(0, n * 60)
            self._drag_reanchor(anchor)
            self._view_changed()
            return
        if n and act == "zoom":
            if not hasattr(self, "_zoom_glide"):
                self._zoom_glide = ZoomGlide(self, lambda k, at: self.zoom_to(self.zoom * ZOOM_STEP ** k, at), "preview_zoom")
            if wheel.touchpad(e):
                self.zoom_to(self.zoom * ZOOM_STEP ** n, e.position())
            else:
                self._zoom_glide.add(n, e.position())

    def event(self, e):
        f = wheel.pinch(e) if self.interactive else None
        if f is not None:                                # a touchpad's pinch
            if self.view3d_on:                           # (the 3D view's camera, not the picture on the screen)
                self.view3d.pinch(f)
            else:
                self.zoom_to(self.zoom * f, e.position())
            return True
        return super().event(e)

    def _typing(self):
        return escapekey.typing() is not None            # (a node's words too: the focus is then the node editor's view)

    def _view_key(self, e):
        """The view action of key event e, or None: only while the mouse is over the preview, as
        in Blender (the area under the mouse gets the keys), and nothing is being typed."""
        if not self.view or not self.isVisible() or not self.underMouse() or self._typing():
            return None
        if self.view3d_on and (act := self.view3d.key_action(e)) is not None:
            return act
        k, mods = e.key(), e.modifiers()
        pad = bool(mods & Qt.KeypadModifier)
        ctrl, shift = bool(mods & Qt.ControlModifier), bool(mods & Qt.ShiftModifier)
        if self.shape_tool is not None and k == Qt.Key_Escape and not mods:
            return self.shape_end
        hit = lambda cid: shortcuts.matches(cid, k, mods)             # noqa: E731  (the keys are the registry's: 快速鍵)
        if hit("preview.select") and not pad:
            return self.selectToolRequested.emit
        if self.pencil is not None and (act := self.pencil_key(e)) is not None:
            return act
        if self.pen is not None and (act := self.pen_key(e)) is not None:
            return act
        pen = hit("preview.pen")
        if (pen or (k in (Qt.Key_Return, Qt.Key_Enter) and not mods)) and self.mask_mode and (act := self._path_mask_key(k, pen)):
            return act
        if pen and self.interactive and self.pen is None and self.drag is None:
            return self.pen_begin
        if hit("preview.pencil") and self.interactive and self.pencil is None and self.drag is None and (not self.mask_mode or self.drawn_node_box() is not None):
            return self.pencil_begin
        if k in (Qt.Key_Return, Qt.Key_Enter) and not mods and self.pen_can_edit():
            return self.pen_edit
        if hit("preview.fit") and not ctrl:
            return self.view_fit
        if pad and k in (Qt.Key_Period, Qt.Key_Comma):
            return self.view_selected
        ratios = {Qt.Key_1: 1, Qt.Key_2: 2, Qt.Key_4: 4, Qt.Key_8: 8}
        if pad and k in ratios and not (ctrl and ratios[k] == 1):
            n = ratios[k]
            return lambda: self.view_ratio(n if ctrl else 1 / n)
        if pad and k in (Qt.Key_Plus, Qt.Key_Minus):
            return lambda: self.zoom_to(self.zoom * (ZOOM_STEP if k == Qt.Key_Plus else 1 / ZOOM_STEP))
        grab = next((g for cid, g in (("preview.grab_move", "move"), ("preview.grab_rotate", "rotate"),
                                      ("preview.grab_scale", "gscale")) if hit(cid)), None)
        if grab and not pad and (self.grab_keys(grab) if callable(self.grab_keys) else self.grab_keys) and self._can_grab(grab):
            return lambda: self._grab_begin(grab)
        if hit("preview.box_zoom"):
            return self._arm_box_zoom
        if hit("preview.randomize") and not pad and self._can_nudge():
            return self.randomize
        if (hit("preview.flip_h") or hit("preview.flip_v")) and not pad and self._can_nudge():
            return lambda: self.flip("flip_h" if hit("preview.flip_h") else "flip_v")
        step = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}.get(k)
        if step and not pad and not ctrl and not mods & Qt.AltModifier and self._can_nudge():
            n = self.nudge_steps[1] if shift else self.nudge_steps[0]
            return lambda: self.nudge(step[0] * n, step[1] * n)
        if k == Qt.Key_Escape and self.box_zoom:
            return lambda: self._arm_box_zoom(False)
        if (k == Qt.Key_Escape and not mods and self.interactive and self.drag is None and self.text_box is None
                and not self.mask_mode and len(self.selected_ids) == 1 and self._entered()):
            return self.select_parent                   # Esc: the group the selected clip is in (one level up)
        return None

    # -- rulers, reference lines and the grid ---------------------------------------------------
    def set_rulers(self, on):
        self.show_rulers = bool(on)
        self._view_changed()

    def set_grid(self, show=None, size=None, snap=None, snap_guides=None):
        if show is not None:
            self.show_grid = bool(show)
        if size is not None:
            self.grid_size = max(1, int(size))
        if snap is not None:
            self.snap_grid = bool(snap)
        if snap_guides is not None:
            self.snap_guides = bool(snap_guides)
        self.update()

    def guide_lists(self):
        """([x], [y]) canvas px of the reference lines (the ones being dragged, while one is)."""
        if self.guide_live is not None:
            return self.guide_live
        g = (self.view or {}).get("guides") or {}
        return list(g.get("x") or ()), list(g.get("y") or ())

    def _extra_targets(self):
        """([x], [y]) canvas px a moved edge or centre settles on besides the clips: reference lines and grid lines."""
        xs, ys = self.guide_lists() if self.snap_guides else ([], [])
        xs, ys = list(xs), list(ys)
        s = self.grid_size
        if self.snap_grid and s >= 1 and self.W / s <= 800 and self.H / s <= 800:
            xs += [i * s for i in range(int(self.W // s) + 1)]
            ys += [i * s for i in range(int(self.H // s) + 1)]
        if self.extra_snap is not None:
            more = self.extra_snap()
            if more:
                xs += list(more[0])
                ys += list(more[1])
        return xs, ys

    def _guide_at(self, m, k):
        """("x" or "y", index) of the reference line within a few screen px of canvas point m, else None."""
        tol = 5 * k
        xs, ys = self.guide_lists()
        for i, v in enumerate(xs):
            if abs(m.x() - v) <= tol:
                return "x", i
        for i, v in enumerate(ys):
            if abs(m.y() - v) <= tol:
                return "y", i
        return None

    def _guide_move(self, d, e, m):
        """A reference line being made or moved: it settles on the canvas centre / edges and the grid (Ctrl: freely) and is
        taken away when the pointer is back on the ruler it came from (or the one for its kind)."""
        axis = d["axis"]
        v = m.x() if axis == "x" else m.y()
        full = self.W if axis == "x" else self.H
        if not e.modifiers() & Qt.ControlModifier:
            cands = [0, full / 2, full]
            if self.snap_grid and self.grid_size >= 1:
                cands.append(round(v / self.grid_size) * self.grid_size)
            near = min(cands, key=lambda c: abs(c - v))
            v = near if abs(near - v) < self.snap_px * self._k() else round(v)
        if "base" not in d:
            g = (self.view or {}).get("guides") or {}
            d["base"] = (list(g.get("x") or ()), list(g.get("y") or ()))
        xs, ys = (list(a) for a in d["base"])
        lst = xs if axis == "x" else ys
        if d["idx"] is not None:
            del lst[d["idx"]]
        pos = e.position()
        away = (pos.x() if axis == "x" else pos.y()) < RULER_PX and self.show_rulers
        d["value"], d["pos_w"] = (None if away else v), pos
        if not away:
            lst.append(v)
            lst.sort()
        self.guide_live = (xs, ys)
        self.update()

    def _paint_grid(self, p, k):
        """The grid and the reference lines, in canvas coordinates under the handles."""
        s = self.grid_size
        if self.show_grid and s >= 1 and s / k >= 6:
            p.setPen(QPen(_mark(self.grid_color) if self.grid_color else QColor(255, 255, 255, 38), 1 * k))
            for i in range(int(self.W // s) + 1):
                p.drawLine(QPointF(i * s, 0), QPointF(i * s, self.H))
            for i in range(int(self.H // s) + 1):
                p.drawLine(QPointF(0, i * s), QPointF(self.W, i * s))
        xs, ys = self.guide_lists()
        if xs or ys:
            far = (self.W + self.H) * 50
            p.setPen(QPen(_mark(self.guide_color or GUIDE_COLOR), 1 * k))
            for v in xs:
                p.drawLine(QPointF(v, -far), QPointF(v, far))
            for v in ys:
                p.drawLine(QPointF(-far, v), QPointF(far, v))

    @staticmethod
    def _ruler_step(per_px):
        """Canvas px between the numbers of a ruler when one screen px is per_px canvas px (about 70 screen px apart)."""
        raw = 70 * per_px
        mag = 10 ** math.floor(math.log10(max(raw, 1e-9)))
        for m in (1, 2, 5, 10):
            if m * mag >= raw:
                return m * mag, m
        return 10 * mag, 10

    def _paint_rulers(self, p):
        r = self._rect()
        w, h = self.width(), self.height()
        bg, ink, tick = QColor(34, 34, 40), QColor("#9a9aa0"), theme.q("text_faint")
        p.fillRect(QRectF(0, 0, w, RULER_PX), bg)
        p.fillRect(QRectF(0, 0, RULER_PX, h), bg)
        p.setPen(QPen(QColor("#4a4a52"), 1))
        p.drawLine(QPointF(0, RULER_PX), QPointF(w, RULER_PX))
        p.drawLine(QPointF(RULER_PX, 0), QPointF(RULER_PX, h))
        f = p.font()
        f.setPixelSize(9)
        p.setFont(f)
        for axis in ("x", "y"):
            full = self.W if axis == "x" else self.H
            size = r.width() if axis == "x" else r.height()
            origin = r.x() if axis == "x" else r.y()
            unit = size / full                                   # screen px per canvas px
            step, mant = self._ruler_step(1 / unit)
            minor = step / (4 if mant == 2 else 5 if mant in (1, 5) else 10)
            lo = math.floor((RULER_PX - origin) / unit / minor) * minor
            hi = ((w if axis == "x" else h) - origin) / unit
            n = int((hi - lo) / minor) + 2
            for i in range(min(n, 4000)):
                v = lo + i * minor
                sp = origin + v * unit
                if sp < RULER_PX:
                    continue
                major = abs(v / step - round(v / step)) < 1e-6
                p.setPen(tick)
                if axis == "x":
                    p.drawLine(QPointF(sp, RULER_PX - (9 if major else 4)), QPointF(sp, RULER_PX))
                else:
                    p.drawLine(QPointF(RULER_PX - (9 if major else 4), sp), QPointF(RULER_PX, sp))
                if major:
                    p.setPen(ink)
                    text = f"{v:g}"
                    if axis == "x":
                        p.drawText(QPointF(sp + 3, 9), text)
                    else:
                        p.save()
                        p.translate(9, sp - 3)
                        p.rotate(-90)
                        p.drawText(QPointF(0, 0), text)
                        p.restore()
        xs, ys = self.guide_lists()                              # the reference lines marked on the rulers
        p.setPen(QPen(QColor(GUIDE_COLOR), 2))
        for v in xs:
            sx = r.x() + v / self.W * r.width()
            if sx >= RULER_PX:
                p.drawLine(QPointF(sx, 0), QPointF(sx, RULER_PX))
        for v in ys:
            sy = r.y() + v / self.H * r.height()
            if sy >= RULER_PX:
                p.drawLine(QPointF(0, sy), QPointF(RULER_PX, sy))
        d = self.drag
        if d and d["kind"] == "guide" and d.get("value") is not None and d.get("pos_w") is not None:
            text = ("X " if d["axis"] == "x" else "Y ") + f"{d['value']:g}"
            pos = d["pos_w"]
            box = QRectF(pos.x() + 14, pos.y() + 14, p.fontMetrics().horizontalAdvance(text) + 10, 16)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(GUIDE_COLOR))
            p.drawRoundedRect(box, 3, 3)
            p.setPen(QColor("#10222a"))
            p.drawText(box, Qt.AlignCenter, text)

    # -- Alt: the distances between the selection and the clip (or the canvas) under the mouse ---------------------
    def _measure_update(self, on, x, y):
        """Alt held with the mouse over another clip (or over nothing: the canvas): self.measure = (the selection's rect, that one's)."""
        new = None
        if on and self.drag is None and self.pen is None and not self.mask_mode and self.view and self.selected_ids:
            picked = self._picked_boxes()
            if picked:
                mine = self._union(picked)
                other = next((b for b in self.visible_boxes() if not b.locked and b.clip["id"] not in self.selected_ids
                              and b.contains(x, y)), None)
                new = (mine, other.extents() if other is not None else (0, self.W, 0, self.H))
        if new != self.measure:
            self.measure = new
            self.update()

    @staticmethod
    def measure_segments(a, b):
        """[(x1, y1, x2, y2)] canvas px: the gaps between rect a and rect b (left, right, top, bottom) along each axis -
        between them when they are apart, else from each edge of the inner one to the outer one's (those that differ)."""
        out = []
        apart = any(a[i + 1] <= b[i] or b[i + 1] <= a[i] for i in (0, 2))
        for axis in (0, 2):
            alo, ahi, blo, bhi = a[axis], a[axis + 1], b[axis], b[axis + 1]
            if apart and not (ahi <= blo or bhi <= alo):       # apart along one axis only: just that gap
                continue
            o = 2 - axis                                       # the other axis' pair of indexes
            lo, hi = max(a[o], b[o]), min(a[o + 1], b[o + 1])
            cross = (lo + hi) / 2 if lo < hi else (a[o] + a[o + 1]) / 2          # where along the other axis the line is drawn
            spans = []
            if ahi <= blo:
                spans.append((ahi, blo))
            elif bhi <= alo:
                spans.append((bhi, alo))
            else:
                for u, v in ((alo, blo), (ahi, bhi)):
                    if abs(u - v) > 0.5:
                        spans.append((min(u, v), max(u, v)))
            for u, v in spans:
                out.append((u, cross, v, cross) if axis == 0 else (cross, u, cross, v))
        return out

    def _paint_measure(self, p, k):
        if self.measure is None or self.drag is not None:
            return
        a, b = self.measure
        red = QColor("#e13333")
        f = p.font()
        f.setPixelSize(round(11 * k))
        p.setFont(f)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(red, 1 * k, Qt.DashLine))
        p.drawRect(QRectF(b[0], b[2], b[1] - b[0], b[3] - b[2]))
        p.setPen(QPen(red, 1 * k))
        for x1, y1, x2, y2 in self.measure_segments(a, b):
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
            n = QPointF(0, 4 * k) if y1 == y2 else QPointF(4 * k, 0)
            p.drawLine(QPointF(x1, y1) - n, QPointF(x1, y1) + n)
            p.drawLine(QPointF(x2, y2) - n, QPointF(x2, y2) + n)
            text = f"{math.hypot(x2 - x1, y2 - y1):.0f}"
            tw = p.fontMetrics().horizontalAdvance(text) + 8 * k
            box = QRectF(0, 0, tw, 16 * k)
            box.moveCenter(QPointF((x1 + x2) / 2, (y1 + y2) / 2) + (QPointF(0, -12 * k) if y1 == y2 else QPointF(tw / 2 + 4 * k, 0)))
            p.setPen(Qt.NoPen)
            p.setBrush(red)
            p.drawRoundedRect(box, 2 * k, 2 * k)
            p.setPen(QColor("#ffffff"))
            p.drawText(box, Qt.AlignCenter, text)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(red, 1 * k))

    # -- 圓角: a round handle inside each corner of a picture clip -------------------------------------------------
    CORNER_SIGNS = ((-1, -1), (1, -1), (1, 1), (-1, 1))             # project.CORNERS' order, in the clip's own frame (y down)

    def _has_radius_handles(self, box):
        return (not getattr(box, "group", False) and box.clip["type"] in ("image", "video", "compound") and not box.clip.get("asset")
                and not getattr(box, "locked", False) and min(box.w, box.h) / box.local_k(self._k()) >= 44)

    def radius_handles(self, box, k):
        """[(radius key, canvas point)]: each handle sits as far in from its corner as that corner is rounded (at least a
        dozen screen px, so a square corner has one too)."""
        radii = project.corner_radii(box.clip, box.t, (box.bw, box.bh), box.H) or (0.0,) * 4
        floor = 14 * k / max(min(abs(box.s), abs(box.sy)), 1e-6)
        xf = box.xf()
        out = []
        for key, (sx, sy), r in zip(project.CORNERS, self.CORNER_SIGNS, radii):
            ins = min(max(r, floor), min(box.bw, box.bh) / 2)
            out.append((key, xf.map(QPointF(sx * (box.bw / 2 - ins), sy * (box.bh / 2 - ins)))))
        return out

    def _radius_hit(self, box, m, k):
        """The radius key of the handle under canvas point m, the nearest one where several overlap (big radii meet in the middle)."""
        near = [(math.hypot(pt.x() - m.x(), pt.y() - m.y()), key) for key, pt in self.radius_handles(box, k) if self._near(pt, m, k)]
        return min(near)[1] if near else None

    CORNER_NAMES = (N_("左上"), N_("右上"), N_("右下"), N_("左下"))

    def _ask_radius(self, box, key, all_four):
        """Double click on a 圓角 handle: that corner's radius (px) typed in (Shift: all four)."""
        now = curves.value((box.clip.get("transform") or {}).get(key, 0.0), box.t)
        all_four = all_four or edit.radius_linked(box.clip.get("transform") or {})
        name = tr("四個角") if all_four else tr(self.CORNER_NAMES[project.CORNERS.index(key)], "corner")
        v, ok = QInputDialog.getDouble(self, tr("圓角", "corner"), tr("{name} 圓角 px（1080 高的畫面、縮放 1）").format(name=name), float(now), 0.0, 4000.0, 1)
        if ok:
            self.paramsCommitted.emit(box.clip["id"], "transform", {k: v for k in (project.CORNERS if all_four else (key,))})

    def _radius_values(self, box, d, m, mods):
        """{radius_*: px} of dragging a corner handle to canvas point m: how far in from the corner it is (all four with Shift)."""
        inv, _ = box.xf().inverted()
        q = inv.map(m)
        sx, sy = self.CORNER_SIGNS[project.CORNERS.index(d["corner"])]
        ins = ((box.bw / 2 - sx * q.x()) + (box.bh / 2 - sy * q.y())) / 2
        ins = min(max(ins, 0.0), min(box.bw, box.bh) / 2)
        v = round(ins * 1080 / box.H, 1)
        linked = bool(mods & Qt.ShiftModifier) or edit.radius_linked(box.clip.get("transform") or {})      # (Shift, or 四個角關聯)
        return {k: v for k in (project.CORNERS if linked else (d["corner"],))}

    # -- arrow keys: nudge the selection by a pixel (Shift: ten) ------------------------------------------------
    def _can_nudge(self):
        return (self.pen is None and self.interactive and self.show_guides and not self.mask_mode and self.drag is None
                and self.text_box is None and bool(self._nudge_boxes()))

    def _nudge_boxes(self):
        boxes = self._picked_boxes()
        if boxes:
            return boxes
        kids = self._kid_boxes()
        return [k for k, _ in kids.values()]

    def anchor_grid(self, gx, gy):
        """The 9-point grid of the inspector: the anchor of every selected clip goes to the clip's corner, edge middle or centre
        (gx, gy: -1 / 0 / 1; y down) without the clip moving (paramsCommitted, one edit each)."""
        for b in self._picked_boxes():
            if not getattr(b, "followed", False):
                self.paramsCommitted.emit(b.clip["id"], "transform", b.anchor_to(gx, gy))

    def flip(self, key):
        """Shift+H / Shift+V (and the inspector's buttons): the selected clips are turned over - all of them like the
        primary one if it is not flipped yet, else all back."""
        boxes = self._nudge_boxes()
        if not boxes:
            return
        on = not (boxes[0].flip[0] < 0 if key == "flip_h" else boxes[0].flip[1] < 0)
        for b in boxes:
            self.paramsCommitted.emit(b.clip["id"], "transform", {key: on})

    def randomize(self):
        """Alt+Shift+R: the 隨機變形 window - the selected clips move, turn and stretch at random by its numbers and seed,
        shown live; OK is one edit."""
        boxes = self._nudge_boxes()
        if not boxes:
            return
        dlg = randomdialog.RandomDialog(self.window(), boxes, self.movesLive.emit, self.movesCommitted.emit, self.grabCancelled.emit)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        dlg.open()

    def nudge_moves(self, dx, dy):
        """{clip id: {x, y}} of the selected clips moved by dx, dy canvas pixels (y down)."""
        return {b.clip["id"]: b.shift_vals(dx, dy) for b in self._nudge_boxes() if not getattr(b, "followed", False)}

    def nudge(self, dx, dy):
        moves = self.nudge_moves(dx, dy)
        if moves:
            self.movesCommitted.emit(moves)

    # -- G / R / S: Blender's grab, rotate and scale: the selected clip follows the pointer till a click --------------
    def _can_grab(self, kind):
        box = self.selected_box()
        if (self.pen is not None or not self.interactive or not self.show_guides or self.mask_mode or self.drag is not None or self.text_box is not None
                or box is None or box.locked):
            return False
        return kind == "move" or (not self.multi() and not box.empty and not getattr(box, "followed", False))

    def _grab_begin(self, kind):
        """G (move, the whole selection), R (rotate) or S (scale) of the selected clip: it follows the pointer, X / Y
        keep a move to one way, a typed number says how much (px, degrees, times); a click or Enter keeps it, Esc or the
        right button puts it back."""
        box = self.selected_box()
        m = QPointF(*self._to_canvas(QPointF(self.mapFromGlobal(QCursor.pos()))))
        boxes = [b for b in self.visible_boxes() if b.clip["id"] in self.selected_ids and not b.locked]
        d = {"kind": kind, "box": box, "m0": m, "m": m, "moved": True, "modal": True, "axis": None, "num": "",
             "mods": Qt.NoModifier}
        if kind != "move" and box.pxf is not None:      # (R / S of a clip inside groups: in its group's canvas)
            d.update(self._drag_xf(box, m, self._k()), box=unlift(box))
            d["m0"] = d["inv"].map(m)
        if kind == "move":
            d.update(boxes=boxes, x0=m.x(), y0=m.y(), others=[b for b in self.visible_boxes() if b.clip["id"] not in self.selected_ids])
        self.drag = d
        self.wrap.start()                                # (endless, as a middle-button drag: the pointer wraps at the edges)
        self.setCursor(Qt.SizeAllCursor)
        self.update()

    GRIP_TURN = 8.0                           # degrees two fingers turn before the clip does: a pinch alone does not tilt it

    def _grip(self, what, a, b):
        """Two fingers on the selected clip a finger held (touch.py): it is scaled, turned and moved with them - what
        lay between them stays between them -, shown live; one edit when a finger lifts. Whether it was taken."""
        if what == "begin":
            if not self._can_grab("scale"):
                return False
            a, b = (QPointF(*self._to_canvas(QPointF(p))) for p in (a, b))
            box = self.selected_box()
            d = {"kind": "grip", "box": box, "m0": a, "m": a, "moved": True, "modal": True, "axis": None, "num": "", "mods": Qt.NoModifier,
                 "angle": 0.0}
            if box.pxf is not None:                          # (a clip inside groups: in its group's canvas)
                d.update(self._drag_xf(box, a, self._k()), box=unlift(box))
                a, b = d["inv"].map(a), d["inv"].map(b)
            d["from"] = d["to"] = (a, b)
            self.drag = d
            self.update()
            return True
        d = self.drag
        if d is None or d["kind"] != "grip":                 # (Esc has put it back meanwhile)
            return False
        if what == "move":
            a, b = (QPointF(*self._to_canvas(QPointF(p))) for p in (a, b))
            d["to"] = (d["inv"].map(a), d["inv"].map(b)) if "inv" in d else (a, b)
            self._grab_update()
        else:
            self._grab_end(what == "end")
        return True

    def _grip_values(self, d):
        """The transform that takes what lay under the two fingers of a _grip to where they are now."""
        box, (a0, b0), (a1, b1) = d["box"], d["from"], d["to"]
        r0 = max(math.hypot(b0.x() - a0.x(), b0.y() - a0.y()), 20 * self._kd())
        f = max(0.02, math.hypot(b1.x() - a1.x(), b1.y() - a1.y()) / r0)
        turn = math.degrees(math.atan2(b1.y() - a1.y(), b1.x() - a1.x()) - math.atan2(b0.y() - a0.y(), b0.x() - a0.x()))
        d["angle"] += (turn - d["angle"] + 180) % 360 - 180           # (on from the last: past half a turn it does not jump back)
        turn = math.copysign(max(0.0, abs(d["angle"]) - self.GRIP_TURN), d["angle"])
        deg = snap_angle(box.deg + turn, False) if turn else box.deg
        size = lambda s: math.copysign(max(0.01, abs(s * f)), s or 1.0)
        rad = math.radians(deg - box.deg)
        c, s = math.cos(rad) * f, math.sin(rad) * f
        p, m0, m1 = box.pivot_pt(), (a0 + b0) / 2, (a1 + b1) / 2       # (its pivot stays put when it is scaled and turned: moved to where the fingers take it)
        x, y = p.x() - m0.x(), p.y() - m0.y()
        moved = box.shift_vals(m1.x() + c * x - s * y - p.x(), m1.y() + s * x + c * y - p.y())
        return {"scale": round(size(box.s), 4), "scale_y": round(size(box.sy), 4), "rotation": round(deg, 2), **moved}

    def _grab_update(self):
        d = self.drag
        group, vals = self._values(types.SimpleNamespace(modifiers=lambda: d["mods"]), d["m"])
        self._live(d, group, vals)

    def _live(self, d, group, vals):
        if group == "mask":
            group = self.mask_group
        self.live = (group, vals)
        if group == "moves" and d.get("dup"):
            self.dupLive.emit(vals)
        elif group == "moves":
            self.movesLive.emit(vals)
        else:
            self.paramsLive.emit(d["box"].clip["id"], group, vals)
        self.update()

    def _grab_end(self, keep):
        d, self.drag = self.drag, None
        live, self.live = self.live, None
        self.wrap.stop(d.get("pos"))                     # (the pointer where the grab ended up)
        self.guides = []
        self.setCursor(Qt.ArrowCursor)
        if keep and live:
            self._commit(d, live)
        elif live:
            self.grabCancelled.emit()
        self.update()

    def _grab_key(self, e, act):
        """A key while a grab is on; True when the grab takes it."""
        d, k = self.drag, e.key()
        if e.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
            return False
        if k == Qt.Key_Escape:
            if act:
                self._grab_end(False)
            return True
        if k in (Qt.Key_Return, Qt.Key_Enter):
            if act:
                self._grab_end(True)
            return True
        text = e.text()
        if k in (Qt.Key_X, Qt.Key_Y):
            if act and d["kind"] == "move":
                axis = "x" if k == Qt.Key_X else "y"
                d["axis"] = None if d["axis"] == axis else axis
                self._grab_update()
            return True
        if k in (Qt.Key_G, Qt.Key_R, Qt.Key_S):
            return True
        if k == Qt.Key_Backspace or (len(text) == 1 and text in "0123456789.-"):
            if act:
                n = d["num"]
                if k == Qt.Key_Backspace:
                    n = n[:-1]
                elif text == "-":
                    n = n[1:] if n.startswith("-") else "-" + n
                elif text != "." or "." not in n:
                    n += text
                d["num"] = n
                self._grab_update()
            return True
        return False

    @staticmethod
    def _typed(d):
        """The number typed during a grab, or None."""
        try:
            return float(d["num"]) if d.get("num") else None
        except ValueError:
            return 0.0

    def eventFilter(self, obj, e):
        t = e.type()
        if t in (QEvent.KeyPress, QEvent.KeyRelease) and e.key() == Qt.Key_Alt and isinstance(obj, QWidget) and obj.window() is self.window():
            if self.interactive and self.view and self.show_guides and self.isVisible() and self.underMouse():
                x, y = self._to_canvas(QPointF(self.mapFromGlobal(QCursor.pos())))
                self._measure_update(t == QEvent.KeyPress and self.drag is None, x, y)
            return False
        if t == QEvent.KeyRelease:
            if self.pen is not None and e.key() == Qt.Key_Space and not e.isAutoRepeat():
                self._pen_space(False)
            return False
        if (self.view3d_on and self.view3d.modal is not None and t in (QEvent.ShortcutOverride, QEvent.KeyPress)
                and isinstance(obj, QWidget) and obj.window() is self.window()):
            if self.view3d.modal_key(e, t == QEvent.KeyPress):
                e.accept()
                return True
        if (self.drag and self.drag.get("modal") and t in (QEvent.ShortcutOverride, QEvent.KeyPress)
                and isinstance(obj, QWidget) and obj.window() is self.window()):
            if self._grab_key(e, t == QEvent.KeyPress):
                e.accept()
                return True
        if t in (QEvent.ShortcutOverride, QEvent.KeyPress) and isinstance(obj, QWidget) and obj.window() is self.window():
            act = self._view_key(e)
            if act is not None:
                if t == QEvent.KeyPress:
                    act()
                e.accept()                               # (ShortcutOverride: no menu shortcut takes it)
                return True
        return False

    def _arm_box_zoom(self, on=True):
        self.box_zoom = on
        self.setCursor(Qt.CrossCursor if on else Qt.ArrowCursor)

    # -- drops ------------------------------------------------------------------------------------
    def _takes(self, md):
        from .timeline import MEDIA_MIME
        return self.view is not None and (md.hasFormat(MEDIA_MIME) or md.hasUrls())

    def dragEnterEvent(self, e):
        if self._takes(e.mimeData()):
            e.setDropAction(Qt.CopyAction)
            e.accept()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if not self._takes(e.mimeData()):
            e.ignore()
            return
        self.drop_replace = self._replace_boxes(e)
        self.drop_at, self.guides = (None, []) if self.drop_replace else self._drop_point(e)
        self.drop_group = None if self.drop_replace or not self.accept_media else self._group_at(*self._to_canvas(e.position()))
        e.setDropAction(Qt.CopyAction)
        e.accept()
        self.update()

    def _drop_point(self, e):
        """(canvas point a drop is centred at, guides): where the pointer is, snapped to the canvas
        centre lines and edges and to the centres and edges of the clips shown (Ctrl: as it is)."""
        x, y = self._to_canvas(e.position())
        if e.modifiers() & Qt.ControlModifier:
            return QPointF(x, y), []
        tol = self.snap_px * self._k()
        objects = self.snap_objects
        rects = [b.extents() for b in self.visible_boxes()] if objects else []
        ex, ey = self._extra_targets()
        tx = ([self.W / 2, 0, self.W] if objects else []) + [v for o in rects for v in ((o[0] + o[1]) / 2, o[0], o[1])] + ex
        ty = ([self.H / 2, 0, self.H] if objects else []) + [v for o in rects for v in ((o[2] + o[3]) / 2, o[2], o[3])] + ey
        guides = []
        hit = self._best([x], tx, tol)
        if hit:
            x = hit[1]
            guides.append(("x", x))
        hit = self._best([y], ty, tol)
        if hit:
            y = hit[1]
            guides.append(("y", y))
        return QPointF(x, y), guides

    def dragLeaveEvent(self, e):
        self.guides = []
        self.drop_at, self.drop_replace, self.drop_group = None, [], None
        self.update()

    def _group_at(self, x, y):
        """The topmost group box (not locked) at canvas point x, y, or None."""
        return next((b for b in self.visible_boxes() if getattr(b, "group", False) and not b.locked and not b.lifted
                     and b.contains(x, y)), None)

    def _replace_boxes(self, e):
        """With Alt held, media over a picture clip replace its source: its box, and the other
        selected picture clips' when it is selected (批量替換)."""
        from PySide6.QtWidgets import QApplication
        from .timeline import MEDIA_MIME
        alt = (e.modifiers() | QApplication.queryKeyboardModifiers()) & Qt.AltModifier
        if not alt or not e.mimeData().hasFormat(MEDIA_MIME):
            return []
        x, y = self._to_canvas(e.position())
        boxes = [b for b in self.visible_boxes() if not b.locked]
        hit = next((b for b in boxes if b.clip["type"] in edit.REPLACEABLE and b.contains(x, y)), None)
        if hit is None:
            return []
        if hit.clip["id"] not in self.selected_ids:
            return [hit]
        return [hit] + [b for b in boxes if b is not hit and b.clip["id"] in self.selected_ids
                        and b.clip["type"] in edit.REPLACEABLE]

    def dropEvent(self, e):
        from .timeline import MEDIA_MIME
        lit = self._replace_boxes(e) if self._takes(e.mimeData()) else []
        at = self._drop_point(e)[0]
        self.guides = []
        self.drop_at, self.drop_replace, self.drop_group = None, [], None
        self.update()
        md = e.mimeData()
        if not self._takes(md):
            return
        if lit:                                          # Alt: the clip's (clips') source
            self.replaceDropped.emit(bytes(md.data(MEDIA_MIME)).decode("utf-8").split(",")[0], lit[0].clip["id"])
            e.setDropAction(Qt.CopyAction)
            e.accept()
            return
        x, y = self._to_canvas(e.position())
        tx, ty = round((at.x() - self.W / 2) / (self.W / 2), 5), round((self.H / 2 - at.y()) / (self.H / 2), 5)
        g = self._group_at(x, y) if self.accept_media else None
        gid = g.clip["id"] if g is not None else ""
        if md.hasFormat(MEDIA_MIME):
            ids = [i for i in bytes(md.data(MEDIA_MIME)).decode("utf-8").split(",") if i]
            self.mediaDropped.emit(ids, [], tx, ty, gid)
        else:
            self.mediaDropped.emit([], [u.toLocalFile() for u in md.urls() if u.isLocalFile()], tx, ty, gid)
        e.setDropAction(Qt.CopyAction)
        e.accept()

    def _to_canvas(self, pos):
        r = self._rect()
        return (pos.x() - r.x()) / r.width() * self.W, (pos.y() - r.y()) / r.height() * self.H

    def _k(self):
        """Canvas px per screen px."""
        return self.W / max(1.0, self._rect().width())

    def _kd(self):
        """_k() in the canvas the drag going on works in (a lifted clip's handles: its group's)."""
        return self.drag["k"] if self.drag and "k" in self.drag else self._k()

    @staticmethod
    def _in_box(box, m, k):
        """(box, m, k) for the handles of box: a lifted box (inside moved, scaled or turned groups) in its group's
        canvas, canvas point m and k there."""
        if box is None or box.pxf is None:
            return box, m, k
        inv, _ = box.pxf.inverted()
        return unlift(box), inv.map(m), box.local_k(k)

    @staticmethod
    def _drag_xf(box, m, k):
        """What a drag of a lifted box's handle keeps (_values works in its group's canvas: the press at canvas point m,
        k there): {} for any other box."""
        if box is None or box.pxf is None:
            return {}
        inv, _ = box.pxf.inverted()
        return {"pxf": box.pxf, "inv": inv, "k": box.local_k(k), "c0": m}

    def visible_boxes(self):
        """Boxes of clips showing now, topmost first (a group as one GroupBox); first, a lifted box (lift()) of each
        selected clip inside a group - moved, scaled and turned on the canvas as any clip, its groups' transforms or not."""
        if self.boxes_stamp is None:
            return self._visible_boxes()
        key = (self.boxes_stamp(), self.t_us, frozenset(self.selected_ids), self.selected_id, self.mask_mode, self.W, self.H)
        memo = self._boxes_memo
        if memo is None or memo[0] is not self.view or memo[1] != key:
            memo = self._boxes_memo = (self.view, key, self._visible_boxes())
        return list(memo[2])

    def _visible_boxes(self):
        if not self.view:
            return []
        picked = []
        fps = self.view["fps"]
        kept = self._track_boxes if self.boxes_stamp is not None else None
        fresh = {}
        env = (fps, self.W, self.H, self.mask_mode, self.selected_id if self.mask_mode else None, fonts.map_key())
        if kept is not None:
            stamp = self.boxes_stamp()
            if self._digests[0] != stamp or len(self._digests[1]) > 50000:
                self._digests = (stamp, {})
            if self._laid[0] != stamp:
                self._laid = (stamp, layoutslide.Kept())
            if self._kids[0] != (stamp, self.t_us):       # (a group's boxes: kept for this state and time only)
                self._kids = ((stamp, self.t_us), {}, self._kids[2] if self._kids[0][0] == stamp else {})
        kids_kept, inside = (self._kids[1], self._kids[2]) if kept is not None else (None, None)

        def chosen_in(tracks):
            """Whether a selected clip is somewhere in tracks (the ids in them: looked up once per project state)."""
            got = inside.get(id(tracks))
            if got is None or got[0] is not tracks:
                got = inside[id(tracks)] = (tracks, frozenset(k["id"] for k in project.walk_clips(tracks)))
            return not got[1].isdisjoint(self.selected_ids)

        def boxes(tracks, t_us, locked, xf=None, g=None):
            out = []
            for tr in reversed(tracks):
                if tr["kind"] == "audio" or tr.get("hidden"):
                    continue
                key = None
                now = render.clips_at(tr["clips"], t_us, fps)           # (the clips at the frame: not every clip of the track)
                if kept is not None and g is None and not any(project.is_group(c) for c in now):
                    key = self._track_key(tr, now, t_us, locked, env)   # (a track of the level's own, no group at the frame: its
                    got = kept.get(id(tr))                              #  boxes again while it stays as it was)
                    if key is not None and got is not None and got[0] is tr and got[1] == key:
                        fresh[id(tr)] = got
                        out.extend(got[2])
                        continue
                    first = len(out)
                ax, ay = project.anchored(g, tr, t_us) if g is not None else (0.0, 0.0)
                shift = (ax * self.W / 2, -ay * self.H / 2)
                for c in now:
                    if c["type"] == "filter" and not (self.mask_mode and c["id"] == self.selected_id):
                        continue                # a filter covers the whole picture: only its mask is edited here
                    if c.get("transform") is None:
                        continue
                    t = t_us - c["start_us"]
                    lock = locked or project.locked(tr)     # (shown and snapped to, never picked)
                    if c.get("matte_only") and c["id"] not in self.selected_ids:
                        lock = True                         # 只當遮罩: not drawn, so a click goes through it (pick it on the timeline)
                    if project.is_group(c):
                        gxf = group_xf(c, self.W, self.H, t) * QTransform.fromTranslate(*shift)
                        # (what is in a group is measured again only when the project, the time or a selection inside it
                        #  changed: at the top of a project made of groups every click measured thousands of clips)
                        inner_t = project.source_time(c, t)
                        memo = (id(c["tracks"]), inner_t, lock, env) if kids_kept is not None and not chosen_in(c["tracks"]) else None
                        got = kids_kept.get(memo) if memo is not None else None
                        if got is not None and got[0] is c["tracks"]:
                            kids = got[1]
                        else:
                            with textvars.viewing_as(True), layoutslide.keeping(self._laid[1] if kept is not None else None, fps):         # (自動排版: where it has them at this moment)
                                laid = layoutrun.shown(c, self.W, self.H, inner_t, fps)
                            kids = boxes(laid, inner_t, lock, gxf * xf if xf is not None else gxf, c)
                            if memo is not None:
                                if len(kids_kept) > 200:      # (a view that is a new copy each time never finds its own again)
                                    kids_kept.clear()
                                    inside.clear()
                                kids_kept[memo] = (c["tracks"], kids)
                        b = GroupBox(c, self.W, self.H, t, kids, shift)
                    else:
                        b = Box(c, self.W, self.H, t, shift)
                    b.locked = lock
                    b.followed = bool((c.get("transform") or {}).get("_followed"))     # (a clip on a path: picked, but dragging it slides it along the path)
                    if xf is not None and c["id"] in self.selected_ids and abs(xf.determinant()) > 1e-12:
                        picked.append(lift(b, xf))      # (a group scaled to nothing shows nothing of it: no box to grab)
                    out.append(b)
                if key is not None:
                    fresh[id(tr)] = (tr, key, out[first:])
            return out
        top = boxes(self.view["tracks"], self.t_us, False)
        if kept is not None:
            self._track_boxes = fresh
        return picked + top

    def _track_key(self, tr, now, t_us, locked, env):
        """What the boxes of a track (of the level's own, no group at the frame) are made from, or None when it cannot be
        told: the track's content (whichever dicts are one object: its clips at the frame, now, as the same objects too),
        the time, the selection among them and the canvas. 2000 layers took 45 ms to measure again after each change, for the one or two that changed."""
        from .layerpictures import digest
        seen = self._digests[1]
        got = seen.get(id(tr))
        if self.track_digest is not None:
            d = self.track_digest(tr)
            if d is None:
                return None
        elif got is not None and got[0] is tr:
            d = got[1]                                  # (the document has not changed since: the track is as it was)
        else:
            d = digest(tr)
            if d is None:
                return None
            seen[id(tr)] = (tr, d)
        return (d, tuple(map(id, now)), t_us, locked, env, tuple(c["id"] for c in now if c["id"] in self.selected_ids))

    def _path_at(self, x, y):
        """[(box, xf)] under canvas point (x, y): the topmost clip or group there (not locked), then down through the
        groups the clip under the point is in (xf: its level's transform to the canvas, None at the top)."""
        out, xf = [], None
        level = [b for b in self.visible_boxes() if not b.lifted]
        q = (x, y)
        while True:
            hit = next((b for b in level if not b.locked and b.contains(*q)), None)
            if hit is None:
                return out
            out.append((hit, xf))
            if not getattr(hit, "group", False):
                return out
            xf = inner_xf(hit, xf)
            inv, ok = xf.inverted()
            if not ok:
                return out
            p = inv.map(QPointF(x, y))
            q, level = (p.x(), p.y()), hit.kids

    def _find_box(self, cid):
        """(box, xf, [the GroupBoxes it is in, outermost first]) of clip cid shown now, or None."""
        def walk(bs, xf, anc):
            for b in bs:
                if b.lifted:
                    continue
                if b.clip["id"] == cid:
                    return b, xf, anc
                if getattr(b, "group", False):
                    got = walk(b.kids, inner_xf(b, xf), anc + [b])
                    if got:
                        return got
            return None
        return walk(self.visible_boxes(), None, []) if cid is not None else None

    def _entered(self):
        """Ids of the groups the selected clip is in (entered, as in Figma: a click on one of their clips picks it)."""
        got = self._find_box(self.selected_id)
        return [g.clip["id"] for g in got[2]] if got else []

    def _pick_at(self, x, y, deep=False):
        """The box a click at canvas point (x, y) picks: the topmost clip or group there - but inside the groups the
        selection is in, the clip of the innermost of them there; deep (Ctrl+click): the deepest clip there, whatever
        groups it is in. A clip inside a group comes lifted (lift()). None: nothing there."""
        path = self._path_at(x, y)
        if not path:
            return None
        if deep:
            b, xf = path[-1]
            return lift(b, xf) if xf is not None else b
        entered = set(self._entered())
        for i in range(len(path) - 1, 0, -1):
            if path[i - 1][0].clip["id"] in entered:
                return lift(*path[i])
        return path[0][0]

    def group_kid(self, x, y):
        """The clip one level further in under canvas point (x, y) than the selection (double-click: into the group
        there), or None."""
        path = self._path_at(x, y)
        known = set(self._entered()) | ({self.selected_id} if self.selected_id else set())
        i = max((j for j, (b, _) in enumerate(path) if b.clip["id"] in known), default=0)
        if i + 1 >= len(path) or not getattr(path[i][0], "group", False):
            return None
        return path[i + 1][0].clip

    def select_parent(self):
        """Esc: the group the selected clip is in is selected (one level up). Whether there was one."""
        got = self._find_box(self.selected_id)
        if not got or not got[2]:
            return False
        g = got[2][-1].clip
        self.selected_id, self.selected_ids = g["id"], {g["id"]}
        self.groupPicked.emit(g)
        self.update()
        return True

    def selected_box(self):
        if self.selected_id is None:        # (nothing selected: every clip's box is not worked out to find none - asked at each paint,
            return None                     #  14 ms of the interface's thread for every frame played, taken from the thread that draws)
        return next((b for b in self.visible_boxes() if b.clip["id"] == self.selected_id), None)

    def multi(self):
        """Several clips selected: they can only be moved together (no handles)."""
        return len(self.selected_ids) > 1 and not self.mask_mode

    def _live_boxes(self):
        """Boxes of the selected clips showing now, moved as they are being dragged."""
        moves = self.live[1] if self.live and self.live[0] == "moves" else {}
        out = []
        for b in self.visible_boxes():
            if b.clip["id"] in self.selected_ids:
                if b.clip["id"] in moves:
                    b = b.moved(dict(b.clip, transform=dict(b.clip["transform"], **moves[b.clip["id"]])))
                out.append(b)
        return out

    def _live_box(self):
        """The selected clip's box with the values being dragged applied."""
        box = self.selected_box()
        if box is None or self.live is None or self.live[0] == "moves":
            return box
        group, vals = self.live
        c = json.loads(json.dumps(box.clip))
        for g, v in (vals.items() if group == "multi" else [(group, vals)]):
            holder = c if g == "clip" else edit.holder(c, g) if g.startswith(("fx:", "fxmask:", "fxsrc:", "place:")) else c.setdefault(g, {})
            if g == "transform":
                v = {k: project.own_pivot(c, k, x, box.t, box.W, box.H) for k, x in v.items()}
                holder = c["transform"]
                v = edit.with_linked_scale(holder, v, box.t)
            holder.update(v)
        return box.moved(c)

    def masking(self, box):
        if not self.mask_mode or box is None or not self.mask_of(box.clip):
            return False
        return self.mask_group != "mask" or box.clip["type"] in edit.MASKABLE

    # -- painting ---------------------------------------------------------------------------------
    def _draw_screen_px(self, p, dest):
        """A picture drawn at the screen's own device px (its text "screen") laid on the screen pixel for pixel when it is
        the size of dest there; scaled into dest (a zoom not drawn yet) otherwise."""
        dpr = self.devicePixelRatioF()
        img = self.img
        if abs(img.width() - dest.width() * dpr) < 1.0 and abs(img.height() - dest.height() * dpr) < 1.0:
            if img.devicePixelRatio() != dpr:            # (once for the picture, not for each paint: a copy each time, and on
                img.setDevicePixelRatio(dpr)             #  the GPU a new texture each time)
            p.drawImage(QPointF(round(dest.x() * dpr) / dpr, round(dest.y() * dpr) / dpr), img)
        else:
            p.drawImage(dest, img)

    GRID_PAD = 256                                      # device px of pixel grid kept round the view (_paint_pixel_grid)

    def _paint_pixel_grid(self, p, r):
        """(pixel_grid) a thin line along every canvas px over the whole view, from pixel_grid % on. The lines are a picture
        made once (drawing them took 20 ms a paint: each mouse move of a drag zoomed in), with what Qt draws for them - a
        cosmetic grey line of a quarter alpha along each device px, aliased - put in by hand. It reaches GRID_PAD past the
        view and is laid where the lines are now: a pan moves it and does not make it again (it was made again at every
        step of a pan, 17 ms of a 27 ms paint on a 2x screen) until the view has gone further than that - never, at a zoom
        where a canvas px is a whole number of device px (the lines then come round again)."""
        if not self.pixel_grid or self.zoom_percent() < self.pixel_grid:
            return
        dpr = self.devicePixelRatioF()
        dw, dh = max(1, round(self.width() * dpr)), max(1, round(self.height() * dpr))
        sx, sy = r.width() / max(1, self.W) * dpr, r.height() / max(1, self.H) * dpr      # device px per canvas px
        ox, oy = r.x() * dpr, r.y() * dpr                # where the canvas's corner is, device px
        key = (dw, dh, dpr, sx, sy)
        got = self._grid
        nx = ny = None
        if got is not None and got[0] == key:
            (nx, exact_x), (ny, exact_y) = self._grid_shift(ox, got[2], sx), self._grid_shift(oy, got[3], sy)
            # (moved by a part of a px, a line may be one device px from where it would be drawn - as the picture itself is
            #  laid on whole px: so while the view moves; made again once it is painted twice in one place)
            if not (exact_x and exact_y) and self._grid_at == (ox, oy):
                nx = None
        self._grid_at = (ox, oy)
        if nx is None or ny is None:
            img, kept = self._grid_picture(dw, dh, dpr, sx, sy, ox, oy)
            got = self._grid = (key, img, ox, oy, kept)      # (kept: the array the picture is on)
            nx = ny = 0
        pad = self.GRID_PAD
        p.drawImage(QPointF((nx - pad) / dpr, (ny - pad) / dpr), got[1])

    @classmethod
    def _grid_shift(cls, at, was, step):
        """(n, exact): how many device px the pixel grid's picture, made with the canvas's corner at `was`, is to be moved
        for the corner at `at` (lines `step` apart) for its lines to be where they would be drawn now - exact: every one of
        them (else within a px); n None: it has to be made again (further than GRID_PAD)."""
        whole = round(step)
        tie = lambda v: abs(v - math.floor(v) - 0.5) < 1e-9      # (half a px: rounded to the even one, not always up)
        if whole >= 1 and abs(step - whole) < 1e-9 and not tie(at) and not tie(was):
            # (the lines come round every `whole` px: any place is one of them)
            n, exact = (round(at) - round(was) + whole // 2) % whole - whole // 2, True
        else:
            n = round(at - was)
            exact = abs(at - was - n) <= 1e-6            # (by a part of a px: each line may round another way)
        return (n if abs(n) <= cls.GRID_PAD else None), exact

    @classmethod
    def _grid_picture(cls, dw, dh, dpr, sx, sy, ox, oy):
        """The pixel grid for a view of dw x dh device px and GRID_PAD more on every side: lines sx / sy apart from the
        canvas's corner at (ox, oy)."""
        import numpy as np
        pad = cls.GRID_PAD
        w, h = dw + 2 * pad, dh + 2 * pad

        def lines(o, s, n):
            got = (round(o + i * s) + pad for i in range(math.floor((-pad - o) / s), math.ceil((n - pad - o) / s) + 1))
            return [v for v in got if 0 <= v < n]
        xs, ys = lines(ox, sx, w), lines(oy, sy, h)
        line, both = 0x40202020, 0x70383838             # (QColor(128, 128, 128, 64) premultiplied; one over another)
        row = np.zeros(w, np.uint32)
        row[xs] = line
        a = np.empty((h, w), np.uint32)
        a[:] = row                                       # (row by row: a column at a time was 25 ms of a 3200 x 2000 view)
        a[ys, :] = np.where(row != 0, both, line).astype(np.uint32)
        img = QImage(a.data, w, h, w * 4, QImage.Format_ARGB32_Premultiplied)     # (on the array itself: a copy of a 3700 x
        img.setDevicePixelRatio(dpr)                                              #  2500 one was 20 ms more)
        return img, a

    def _draw_picture(self, p, dest):
        if self.frame is None:
            p.drawImage(dest, self.img)
            return
        try:
            self._paint_texture(p, dest)
        except Exception as exc:                       # (this computer cannot show the texture: the player is told to send pictures)
            self.frame = None
            sharedgl.ENABLED = False
            self.textureFailed.emit(str(exc))

    def set_locked(self, on):
        """預覽鎖定 on or off. A texture the player holds on to is made a picture first: it is shown for as long as the
        lock lasts, past the frames the player keeps its textures for."""
        if on and self.frame is not None:
            img = self.image()
            if img is not None:
                self.show_image(img)
        self.locked = bool(on)
        self.update()

    def paintEvent(self, e):
        self._paint_view(e)
        if self.interactive and self.show_guides and self.show_rulers and self.view:
            p = QPainter(self)
            self._paint_rulers(p)
            p.end()
        if self.locked:
            p = QPainter(self)
            paint_locked(p, self.rect())
            p.end()

    def _paint_view(self, _):
        p = QPainter(self)
        free = self.view3d_on and self.interactive          # (the 3D view has no canvas: no frame, no dimmed outside)
        p.fillRect(self.rect(), QColor("black" if free else (self.surround or SURROUND)))
        r = self._rect()
        if self.paint_under is not None and not free:
            p.save()
            self.paint_under(p)
            p.restore()
        if self.canvas_fill is not None or free:
            p.fillRect(r, QColor(self.canvas_fill or "black"))
        shown = self.img is not None or self.frame is not None
        laid = self.picture_opacity < 1.0 or self.picture_mode is not None
        if laid:
            p.save()
            p.setOpacity(self.picture_opacity)
            if self.picture_mode is not None:
                p.setCompositionMode(self.picture_mode)
        if shown and self.frame_rect:   # (a part of a canvas too big to be drawn whole: where it is, what lies outside the canvas dimmed)
            x0, y0, x1, y1 = self.frame_rect
            m = QRectF(r.x() + r.width() * x0, r.y() + r.height() * y0, r.width() * (x1 - x0), r.height() * (y1 - y0))
            outside = QPainterPath()
            outside.setFillRule(Qt.WindingFill)          # (the backdrop's rect and the part's: their union)
            back = self.backdrop if self.img is not None and self.img.text("screen") else None
            if back is not None:                         # (the whole canvas, smaller, where the part does not reach)
                try:
                    bm = max(0.0, float(back.text("margin") or 0.0))
                except ValueError:
                    bm = 0.0
                b = QRectF(r.x() - r.width() * bm, r.y() - r.height() * bm, r.width() * (1 + 2 * bm), r.height() * (1 + 2 * bm))
                around, part = QPainterPath(), QPainterPath()
                around.addRect(b)
                part.addRect(m)
                p.save()
                p.setClipPath(around.subtracted(part))   # (not under the part: what it holds see-through would show twice)
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawImage(b, back)
                p.restore()
                outside.addRect(b)
            if self.img is not None and self.img.text("screen") and self.frame is None:
                self._draw_screen_px(p, m)
            else:
                self._draw_picture(p, m)
            outside.addRect(m)
            canvas = QPainterPath()
            canvas.addRect(r)
            if self.interactive and not free and self.dim_outside:
                p.fillPath(outside.subtracted(canvas), QColor(42, 42, 47, 150))
        elif shown and self.margin:       # (what lies outside the canvas: drawn dimmed)
            m = QRectF(r.x() - r.width() * self.margin, r.y() - r.height() * self.margin,
                       r.width() * (1 + 2 * self.margin), r.height() * (1 + 2 * self.margin))
            self._draw_picture(p, m)
            outside = QPainterPath()
            outside.addRect(m)
            outside.addRect(r)
            if self.interactive and not free and self.dim_outside:
                p.fillPath(outside, QColor(42, 42, 47, 150))
        elif shown:
            self._draw_picture(p, r)                   # (no smoothing: zoomed in, the pixels stay square)
        if laid:
            p.restore()
        if self.interactive and not free and shown:
            self._paint_pixel_grid(p, r)
        if self.paint_over is not None and not free:
            p.save()
            self.paint_over(p)
            p.restore()
        if self.interactive and not free and self.canvas_edge:   # (a hair line round the canvas: where it ends, even where the picture is as dark as the surround)
            p.setPen(QPen(QColor(CANVAS_EDGE), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r.adjusted(-0.5, -0.5, 0.5, 0.5))
        if not self.interactive or not self.show_guides:
            return
        if self.view3d_on:                             # (the picture is drawn from the 3D view's camera: its grid, axes, camera and planes over it)
            p.setRenderHint(QPainter.Antialiasing)
            p.translate(r.x(), r.y())
            p.scale(r.width() / self.W, r.height() / self.H)
            self.view3d.paint(p, self._k())
            return
        if self.zoom != 1.0 or self.pan != QPointF(0, 0):
            p.setPen(QColor("#9a9aa0"))
            px = r.width() * self.devicePixelRatioF() / self.W * 100     # as canvas pixels to screen pixels
            p.drawText(QRectF(8, 6, 260, 18), Qt.AlignLeft, f"{px:.0f}%")
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(r.x(), r.y())
        p.scale(r.width() / self.W, r.height() / self.H)
        k = self._k()
        self._paint_grid(p, k)
        self._paint_measure(p, k)
        self.paint_editing(p, k)
        if self.pen is not None and getattr(self, "update_penbar", None):
            self.update_penbar()

    def paint_editing(self, p, k):
        """What is being edited, over the picture: the frame and handles of what is selected, the pen's points, snap lines, ... p counts
        in canvas px; k: canvas px per screen px. (Also for another screen than this one: kiaselive/follow.py.)"""
        if self.pen is not None:
            self.paint_pen(p, k)
        if self.pencil is not None:
            self.paint_pencil(p, k)
        if self.shape_tool is not None:
            self.paint_shape_tool(p, k)
        box = self._live_box()
        lbox, lk = unlift(box), (box.local_k(k) if box is not None else k)     # (a clip inside groups: in its group's canvas)
        mbox = self.mask_box(lbox)
        if self.pen is not None:                         # (the pen tool shows its own points: no frame round the clip)
            pass
        elif self.multi():
            self._paint_group(p, k)
        elif box is not None:
            masked = mbox is not None and self.masking(mbox)
            if masked or self.mask_mode or self.gizmo_effect(box) is not None:
                p.save()
                if box.pxf is not None:                  # (its mask and effect handles: drawn through its groups' transforms)
                    p.setTransform(box.pxf * p.transform())
                if masked:
                    self._paint_mask(p, mbox, lk)
                else:                                    # no mask: just where the clip is
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(QColor(255, 255, 255, 120), 1 * lk, Qt.DashLine))
                    p.drawPolygon(QPolygonF(lbox.corners()))
                    self._paint_gizmo(p, lbox, lk)
                p.restore()
            else:
                self._paint_transform(p, box, k)
        self.paint_drawn_node(p, k)
        if self.track_view is not None:
            self.paint_track(p, k)
        if self.drag and self.drag["kind"] == "zoombox" and self.drag["moved"]:
            p.setPen(QPen(_mark(self.marks["marquee"]), 1 * k, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(self.drag["rect"])
        if self.drag and self.drag["kind"] == "marquee" and self.drag["moved"]:
            p.setPen(QPen(_mark(self.marks["marquee"]), 1 * k, Qt.DashLine))
            p.setBrush(_mark(self.marks["marquee_fill"]))
            p.drawRect(self.drag["rect"])
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(_mark(self.marks["marquee_hit"]), 1.5 * k))
            for b in self.drag["hits"]:
                p.drawPolygon(QPolygonF(b.corners()))
        for i, b in enumerate(self.drop_replace):         # an Alt-drop's clips (替換素材)
            p.setPen(QPen(QColor("#fcfe67"), 2 * k))
            p.setBrush(QColor(252, 254, 103, 40))
            p.drawPolygon(QPolygonF(b.corners()))
            if i == 0:
                n = len(self.drop_replace)
                f = p.font()
                f.setPixelSize(round(14 * k))
                p.setFont(f)
                p.setPen(theme.q("marker"))
                p.drawText(b.corners()[0] + QPointF(6 * k, -6 * k), tr("替換素材（{n} 個）").format(n=n) if n > 1 else tr("替換素材"))
        p.setBrush(Qt.NoBrush)
        if self.lit_id is not None:                      # held by a finger: white, and it is let go to be dragged
            for b in self.visible_boxes():
                if b.clip["id"] == self.lit_id:
                    p.setPen(QPen(QColor("#ffffff"), 3 * k))
                    p.setBrush(QColor(255, 255, 255, 90))
                    p.drawPolygon(QPolygonF(b.corners()))
                    p.setBrush(Qt.NoBrush)
                    break
        if self.drop_group is not None:                  # dropped media go into this group
            b = self.drop_group
            p.setPen(QPen(QColor("#8f9fe0"), 2 * k))
            p.setBrush(QColor(95, 108, 150, 40))
            p.drawPolygon(QPolygonF(b.corners()))
            p.setBrush(Qt.NoBrush)
            f = p.font()
            f.setPixelSize(round(14 * k))
            p.setFont(f)
            p.setPen(QColor("#d6bdf5"))
            p.drawText(b.corners()[0] + QPointF(6 * k, -6 * k), tr("移入群組：{name}").format(name=b.clip.get("name") or ""))
        if self.drop_at is not None:                     # where dropped media will be centred
            d = self.drop_at
            p.setPen(QPen(QColor("#70f5ff"), 1.5 * k))
            p.drawLine(d - QPointF(14 * k, 0), d + QPointF(14 * k, 0))
            p.drawLine(d - QPointF(0, 14 * k), d + QPointF(0, 14 * k))
            p.drawEllipse(d, 6 * k, 6 * k)
        if self.mask_guides:
            p.setPen(QPen(QColor("#fcfe67"), 1.5 * k, Qt.DashLine))
            for a, b in self.mask_guides:
                p.drawLine(a, b)
        for g in (self.guides if self.show_snap_lines else ()):
            if g[0] == "gap":                            # an equal gap: a line with ends
                a, b = g[1], g[2]
                n = QPointF(0, 5 * k) if abs(b.x() - a.x()) > abs(b.y() - a.y()) else QPointF(5 * k, 0)
                p.setPen(QPen(_mark(self.marks["gap"]), 1.5 * k))
                p.drawLine(a, b)
                p.drawLine(a - n, a + n)
                p.drawLine(b - n, b + n)
                continue
            p.setPen(QPen(_mark(self.marks["guide"]), 1.5 * k, Qt.DashLine if self.marks["guide_dash"] else Qt.SolidLine))
            if g[0] == "x":
                p.drawLine(QPointF(g[1], 0), QPointF(g[1], self.H))
            else:
                p.drawLine(QPointF(0, g[1]), QPointF(self.W, g[1]))

    def _handle(self, p, pt, k, round_=False, color=None):
        s = HANDLE_PX * touch.scale() * k
        p.setPen(QPen(_mark(self.marks["handle_edge"]), 1 * k))
        p.setBrush(_mark(color or self.marks["handle"]))
        if round_:
            p.drawEllipse(pt, s / 1.6, s / 1.6)
        else:
            p.drawRect(QRectF(pt.x() - s / 2, pt.y() - s / 2, s, s))

    def _paint_transform(self, p, box, k):
        """The frame and handles of the selected clip; one inside moved, scaled or turned groups (lifted) has them where it
        shows, mapped through its groups' transforms (box.cmap), the squares upright and as big as any."""
        to, lb, lk = box.cmap, unlift(box), box.local_k(k)
        pts = box.outline()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(_mark(self.marks["frame"]), 2 * k))
        p.drawPolygon(QPolygonF(pts))
        p.setPen(QPen(_mark(self.marks["frame_inner"]), 1 * k))
        p.drawPolygon(QPolygonF(pts))
        if getattr(box, "group", False):                # a group: the outlines of what is in it too
            p.setPen(QPen(_mark(self.marks["group_kids"]), 1 * k, Qt.DashLine))
            for kid in box.kids:
                p.drawPolygon(QPolygonF([to(box.gxf.map(q)) for q in kid.corners()]))
        if self._bare(box):
            return
        top = (pts[0] + pts[1]) / 2
        rh = to(lb.rot_handle(lk))
        p.setPen(QPen(_mark(self.marks["frame"]), 1 * k))
        p.drawLine(top, rh)
        for _sx, _sy, pt in lb.handles():
            self._handle(p, to(pt), k)
        self._handle(p, rh, k, round_=True, color=self.marks["rot_handle"])
        if self._has_radius_handles(box):
            for key, pt in self.radius_handles(lb, lk):
                self._handle(p, to(pt), k, round_=True, color="#5881fe" if self.drag and self.drag["kind"] == "radius" else None)
            if self.drag and self.drag["kind"] == "radius":
                v = (self.live[1] if self.live else {}).get(self.drag["corner"], curves.value((box.clip.get("transform") or {}).get(self.drag["corner"], 0.0), box.t))
                p.setPen(_mark(self.marks["label"]))
                f = p.font()
                f.setPixelSize(round(14 * k))
                p.setFont(f)
                p.drawText(to(dict(self.radius_handles(lb, lk))[self.drag["corner"]]) + QPointF(12 * k, -8 * k), tr("圓角 {v}").format(v=f"{v:g}"))
        self.paint_shape_handles(p, box, k)
        an, d = to(lb.anchor_pt()), 4 * k                         # 錨點: a diamond
        diamond = QPolygonF([an + QPointF(0, -d), an + QPointF(d, 0), an + QPointF(0, d), an + QPointF(-d, 0)])
        for w, col in ((3 * k, "#111114"), (1.25 * k, "#fcfe67")) if self._has_anchor(box) else ():
            p.setPen(QPen(QColor(col), w))
            p.setBrush(Qt.NoBrush)
            p.drawPolygon(diamond)
        pv, r = to(lb.pivot_pt()), 5 * k                          # 中心點: a ring with a cross
        for w, col in ((3 * k, "#111114"), (1.25 * k, "#ffffff")):
            p.setPen(QPen(QColor(col), w))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(pv, r, r)
            p.drawLine(pv - QPointF(2 * r, 0), pv + QPointF(2 * r, 0))
            p.drawLine(pv - QPointF(0, 2 * r), pv + QPointF(0, 2 * r))
        if self.drag and self.drag["kind"] == "rotate":
            p.setPen(_mark(self.marks["label"]))
            f = p.font()
            f.setPixelSize(round(14 * k))
            p.setFont(f)
            p.drawText(rh + QPointF(12 * k, -8 * k), f"{box.deg:.1f}°")

    def _paint_group(self, p, k):
        """Several clips selected: each outline and a dashed box around them all."""
        boxes = self._live_boxes()
        if not boxes:
            return
        p.setBrush(Qt.NoBrush)
        for b in boxes:
            p.setPen(QPen(_mark(self.marks["multi"]), (2 if b.clip["id"] == self.selected_id else 1.25) * k))
            p.drawPolygon(QPolygonF(b.outline()))
        l, r, t, b = self._union(boxes)
        p.setPen(QPen(_mark(self.marks["multi_box"]), 1 * k, Qt.DashLine))
        p.drawRect(QRectF(l, t, r - l, b - t))
        dragging = self.drag and self.drag["kind"] == "gap"
        if not (self.gap_hover or dragging):
            return
        gaps = self._gaps(boxes, k)
        pink = _mark(self.marks["gap"])
        if dragging or self.gap_hover == "handle":       # where the gaps are (while dragging: its kind)
            area = QPainterPath()
            area.setFillRule(Qt.WindingFill)             # (where gaps cross: tinted once)
            for axis, _, _, rect, _ in gaps:
                if not dragging or axis == self.drag["axis"]:
                    area.addRect(rect)
            p.fillPath(area, _mark(self.marks["gap_fill"]))
        for _, _, bars, _, _ in gaps:                    # pink bars in each gap, drawn on white
            for line in bars:
                p.setPen(QPen(_mark(self.marks["gap_edge"]), 4 * k, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(*line)
                p.setPen(QPen(pink, 2 * k, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(*line)
        width = next((g[4] for g in gaps if dragging and g[0] == self.drag["axis"]), None)
        if width is not None:
            f = p.font()
            f.setPixelSize(round(13 * k))
            p.setFont(f)
            text = tr("間距 {v}").format(v=f"{width:.0f}")
            box = QRectF(0, 0, p.fontMetrics().horizontalAdvance(text) + 12 * k, 20 * k)
            box.moveCenter(QPointF((l + r) / 2, b + 18 * k))
            p.setPen(Qt.NoPen)
            p.setBrush(pink)
            p.drawRoundedRect(box, 3 * k, 3 * k)
            p.setPen(_mark(self.marks["label_on"]))
            p.drawText(box, Qt.AlignCenter, text)

    @staticmethod
    def _bands(boxes, axis):
        """The boxes grouped where they overlap along axis - columns for "x", rows for "y" - in
        order: [[lo, hi, boxes]]."""
        lo, hi = (0, 1) if axis == "x" else (2, 3)
        out = []
        for b in sorted(boxes, key=lambda b: b.extents()[lo]):
            e = b.extents()
            if out and e[lo] < out[-1][1] - 0.5:
                out[-1][1] = max(out[-1][1], e[hi])
                out[-1][2].append(b)
            else:
                out.append([e[lo], e[hi], [b]])
        return out

    def _gaps(self, boxes, k):
        """[(axis, index, bars [(a, b)], gap area, gap width)] of the gaps between the columns
        ("x") and between the rows ("y") the boxes stand in; k = canvas px per screen px. A
        column gap has one bar halfway down; a row gap one in line with each column."""
        if len(boxes) < 2:
            return []
        l, r, t, b = self._union(boxes)
        cols, rows = self._bands(boxes, "x"), self._bands(boxes, "y")
        out = []
        half = min(10 * k, (b - t) / 2)
        for i, (c, n) in enumerate(zip(cols, cols[1:])):
            a, z = c[1], n[0]
            mid = QPointF((a + z) / 2, (t + b) / 2)
            out.append(("x", i, [(mid - QPointF(0, half), mid + QPointF(0, half))], QRectF(a, t, z - a, b - t), z - a))
        for i, (c, n) in enumerate(zip(rows, rows[1:])):
            a, z = c[1], n[0]
            bars = []
            for col in cols:
                mid, h = QPointF((col[0] + col[1]) / 2, (a + z) / 2), min(10 * k, (col[1] - col[0]) / 2)
                bars.append((mid - QPointF(h, 0), mid + QPointF(h, 0)))
            out.append(("y", i, bars, QRectF(l, a, r - l, z - a), z - a))
        return out

    def _gap_at(self, m, k):
        """(axis, index, gap width) of the gap bar at canvas point m while several clips are
        selected."""
        if not self.multi():
            return None
        pad = PICK_PX * touch.scale() * k
        for axis, i, bars, _, width in self._gaps(self._live_boxes(), k):
            if any(QRectF(a, b).normalized().adjusted(-pad, -pad, pad, pad).contains(m) for a, b in bars):
                return axis, i, width
        return None

    def _spread(self, boxes, axis, gap):
        """{clip id: {x or y}} for the boxes with every gap between their columns (axis "x") or
        rows ("y") gap canvas px wide, the first column / row staying where it is."""
        pos, out = None, {}
        for lo, hi, members in self._bands(boxes, axis):
            pos = lo if pos is None else pos
            for b in members:
                out[b.clip["id"]] = b.shift_vals(pos - lo, 0.0, "x") if axis == "x" else b.shift_vals(0.0, pos - lo, "y")
            pos += hi - lo + gap
        return out

    # -- align and space (the inspector's buttons) ------------------------------------------------
    ALIGNS = ("left", "hcenter", "right", "top", "vcenter", "bottom")

    def _picked_boxes(self):
        return [b for b in self.visible_boxes() if b.clip["id"] in self.selected_ids and not b.locked]

    def _kid_boxes(self):
        """{clip id: (its Box in its group's canvas, the GroupBox)} of the selected clips inside groups."""
        out = {}

        def walk(bs):
            for b in bs:
                if getattr(b, "group", False) and not b.lifted:
                    for k in b.kids:
                        if k.clip["id"] in self.selected_ids and not k.locked:
                            out[k.clip["id"]] = (k, b)
                    walk(b.kids)
        walk(self.visible_boxes())
        return out

    def align_moves(self, how):
        """{clip id: {x} or {y}} lining the selected clips up by how (ALIGNS): to the box around
        them all, or one clip to the canvas - one inside a group to the box around the group's
        clips (all in the group's own canvas, so a moved or scaled group works too)."""
        boxes = self._picked_boxes()
        kids = self._kid_boxes()
        outer = {id(g): g for _, g in kids.values()}
        if len(outer) == 1 and all(b.clip["id"] in kids for b in boxes):
            boxes = [k for k, _ in kids.values()]
            g = next(iter(outer.values()))
            ref = boxes if len(boxes) > 1 else g.kids if len(g.kids) > 1 else None
        else:
            ref = boxes if len(boxes) > 1 else None
        if not boxes:
            return {}
        l, r, t, b = self._union(ref) if ref else (0, self.W, 0, self.H)
        out = {}
        for bx in boxes:
            e = bx.extents()
            if how in ("left", "hcenter", "right"):
                d = {"left": l - e[0], "right": r - e[1], "hcenter": (l + r) / 2 - (e[0] + e[1]) / 2}[how]
                out[bx.clip["id"]] = bx.shift_vals(d, 0.0, "x")
            else:
                d = {"top": t - e[2], "bottom": b - e[3], "vcenter": (t + b) / 2 - (e[2] + e[3]) / 2}[how]
                out[bx.clip["id"]] = bx.shift_vals(0.0, d, "y")
        return out

    def spacing(self, axis=None):
        """(axis, [gaps]) between the selected clips in the order of their centres along axis
        ("x" or "y"; None: the one they spread in most; gaps may be negative), or None for fewer than two."""
        boxes = self._picked_boxes()
        if len(boxes) < 2:
            return None
        ex = [b.extents() for b in boxes]
        cx = [(e[0] + e[1]) / 2 for e in ex]
        cy = [(e[2] + e[3]) / 2 for e in ex]
        if axis not in ("x", "y"):
            axis = "x" if max(cx) - min(cx) >= max(cy) - min(cy) else "y"
        lo, hi = (0, 1) if axis == "x" else (2, 3)
        order = sorted(ex, key=lambda e: (e[lo] + e[hi]) / 2)
        return axis, [n[lo] - p[hi] for p, n in zip(order, order[1:])]

    def space_moves(self, gap=None, axis=None):
        """{clip id: {x} or {y}} with the same gap between every two neighbours (spacing(axis)):
        gap canvas px, or (None) their average gap; the first one stays where it is."""
        sp = self.spacing(axis)
        if sp is None:
            return {}
        axis, gaps = sp
        if gap is None:
            gap = sum(gaps) / len(gaps)
        lo, hi = (0, 1) if axis == "x" else (2, 3)
        boxes = sorted(self._picked_boxes(), key=lambda b: (b.extents()[lo] + b.extents()[hi]) / 2)
        pos, out = None, {}
        for b in boxes:
            e = b.extents()
            pos = e[lo] if pos is None else pos
            d = pos - e[lo]
            out[b.clip["id"]] = b.shift_vals(d, 0.0, "x") if axis == "x" else b.shift_vals(0.0, d, "y")
            pos += e[hi] - e[lo] + gap
        return out

    @staticmethod
    def _union(boxes):
        """(left, right, top, bottom) around all the boxes."""
        ex = [b.extents() for b in boxes]
        return min(e[0] for e in ex), max(e[1] for e in ex), min(e[2] for e in ex), max(e[3] for e in ex)

    def _paint_gizmo(self, p, box, k):
        """The handles of the effect picked for 編輯控制點."""
        e = self.gizmo_effect(box)
        if e is not None:
            paint_gizmo(p, e, CanvasFrame(box) if e.get("canvas") else box, k)

    def gizmo_frame(self):
        """(clip id, effect, box, node id or None) whose handles the preview shows now, or None: the node editor draws them on
        its backdrop too."""
        box = self.selected_box()
        e = self.gizmo_effect(box)
        return None if e is None else (box.clip["id"], e, box, self.gizmo_node)

    def source_frame(self):
        """The box whose 編輯位置 frame (a node's object, in mask mode) the node editor's backdrop shows too, or None."""
        box = self.selected_box()
        mbox = self.mask_box(box)
        if box is None or self.multi() or not self.mask_mode or not self.mask_group.startswith("fxsrc:") or not self.masking(mbox):
            return None
        return mbox

    def source_hit(self, box, m, k):
        """What canvas point m (k canvas px to a screen px) picks of that frame: "handle", "inside" (its body), or None."""
        g = MaskGeo(box, self.mask_of(box.clip))
        if any(self._near(pt, m, k) for _n, pt in g.handles(k)) or self._near(g.anchor_pt(), m, k):
            return "handle"
        return "inside" if g.contains(m) or self._near(g.centre(), m, k) else None

    def canvas_to_widget(self, x, y):
        r = self._rect()
        return QPointF(r.x() + x / self.W * r.width(), r.y() + y / self.H * r.height())

    def _paint_mask(self, p, box, k):
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 90), 1 * k, Qt.DashLine))
        p.drawPolygon(QPolygonF(box.corners()))
        g = MaskGeo(box, self.mask_of(box.clip))
        path = g.outline()
        on = curves.on(g.m.get("enabled", True), box.t)
        edge = QColor("#fcfe67") if on else QColor(252, 254, 103, 110)
        if g.is_picture():                     # drawn as the clip's own box is (white, the same handles)
            edge = QColor("#ffffff") if on else QColor(255, 255, 255, 110)
        p.save()
        clip = QPainterPath()
        clip.addPolygon(QPolygonF(box.corners()))
        if g.kind != "place":                  # the mask only matters inside the clip (a picture may go past its frame)
            p.setClipPath(clip)
        p.setPen(QPen(QColor("#070707"), 3.5 * k))
        p.drawPath(path)
        p.setPen(QPen(edge, 2 * k, Qt.SolidLine if on else Qt.DashLine))
        p.drawPath(path)
        p.restore()
        c = g.centre()
        pic = g.is_picture()
        hcol = "#ffffff" if pic else "#fcfe67"
        for name, pt in g.handles(k):
            if name == "rot":
                u, hh = g.down()
                p.setPen(QPen(QColor("#ffffff") if pic else QColor("#fcfe67"), 1 * k))
                p.drawLine(c - u * hh if pic else c, pt)
                self._handle(p, pt, k, round_=True, color="#e6e6e6" if pic else "#fcfe67")
            elif name == "feather":
                u, _ = g.down()
                n = QPointF(-u.y(), u.x())
                s = HANDLE_PX * touch.scale() * k
                p.setPen(QPen(QColor("#070707"), 1 * k))
                p.setBrush(QColor("#fcfe67"))
                p.drawPolygon(QPolygonF([pt + u * s * 0.8, pt - u * s * 0.4 + n * s * 0.7, pt - u * s * 0.4 - n * s * 0.7]))
            else:
                self._handle(p, pt, k, color=hcol)
        if self._source_node(box.clip) is not None:          # 錨點 of a node's object: a diamond, what it turns and is sized about
            an, d = g.anchor_pt(), 5 * k
            diamond = QPolygonF([an + QPointF(0, -d), an + QPointF(d, 0), an + QPointF(0, d), an + QPointF(-d, 0)])
            for w, col in ((3 * k, "#111114"), (1.25 * k, "#fcfe67")):
                p.setPen(QPen(QColor(col), w))
                p.setBrush(Qt.NoBrush)
                p.drawPolygon(diamond)
        elif pic:                              # 中心點: a ring with a cross, as on a clip
            r = 5 * k
            for w, col in ((3 * k, "#111114"), (1.25 * k, "#ffffff")):
                p.setPen(QPen(QColor(col), w))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(c, r, r)
                p.drawLine(c - QPointF(2 * r, 0), c + QPointF(2 * r, 0))
                p.drawLine(c - QPointF(0, 2 * r), c + QPointF(0, 2 * r))
        else:
            self._handle(p, c, k, round_=True, color="#ffffff")
        if self.drag and self.drag["kind"] == "feather":
            f = p.font()
            f.setPixelSize(round(14 * k))
            p.setFont(f)
            p.setPen(QColor("#ffffff"))
            p.drawText(g.handles(k)[-1][1] + QPointF(12 * k, 4 * k), tr("羽化 {v}").format(v=f"{g.feather * 100:.0f}"))

    # -- mouse ------------------------------------------------------------------------------------
    def _near(self, a, b, k):
        return math.hypot(a.x() - b.x(), a.y() - b.y()) <= PICK_PX * touch.scale() * k

    def _side_at(self, box, m, k):
        """The size handle (sx, sy) of box near m, or None: the nearest. For a finger, whose reach is wide, a small clip's handles
        reach inward only a quarter of its size: what is between them is still the clip, to be held and moved."""
        near = []
        for sx, sy, pt in box.handles():
            if self._near(pt, m, k):
                near.append((math.hypot(pt.x() - m.x(), pt.y() - m.y()), sx, sy))
        if not near:
            return None
        far, sx, sy = min(near)
        if touch.scale() > 1 and far > PICK_PX * k and box.contains(m.x(), m.y()):
            pts = [QPointF(pt) for _x, _y, pt in box.handles()]
            size = min(max(p.x() for p in pts) - min(p.x() for p in pts), max(p.y() for p in pts) - min(p.y() for p in pts))
            if far > size / 4:
                return None
        return sx, sy

    # -- 形狀工具: drag a shape out on the picture (as the design programs do) ---------------------------------------------------
    SHAPE_CLICK = 160.0                       # (a click without a drag: a shape this big, canvas px, centred there)

    def shape_begin(self, key):
        """Choose shape `key` (assets.py) to draw: the next drag on the picture makes it."""
        if self.pen is not None:
            self.pen_end()
        self.pencil_end()
        self.shape_tool = {"key": key, "a": None, "b": None}
        self.setCursor(Qt.CrossCursor)
        self.shapeToolToggled.emit(True)
        self.update()

    def shape_end(self):
        if self.shape_tool is None:
            return
        self.shape_tool = None
        self.guides = []
        self.unsetCursor()
        self.shapeToolToggled.emit(False)
        self.update()

    def shape_rect(self, mods=None):
        """The rectangle being dragged out (canvas px): Shift keeps it square, Alt (Option) draws it from the centre."""
        t = self.shape_tool
        a, b = t["a"], t["b"]
        if a is None or b is None:
            return None
        mods = Qt.KeyboardModifier(0) if mods is None else mods
        dx, dy = b.x() - a.x(), b.y() - a.y()
        if mods & Qt.ShiftModifier:
            m = max(abs(dx), abs(dy))
            dx, dy = (m if dx >= 0 else -m), (m if dy >= 0 else -m)
        if mods & Qt.AltModifier:
            return QRectF(a.x() - abs(dx), a.y() - abs(dy), abs(dx) * 2, abs(dy) * 2)
        return QRectF(a, QPointF(a.x() + dx, a.y() + dy)).normalized()

    def shape_point(self, e):
        """Where the shape's corner is for mouse event e (canvas px): snapped as a moved clip is - to the canvas's centre
        lines and edges, the other clips' centres and edges, the reference lines and the grid - with the guides shown
        (Ctrl: as it is); on whole px where a drag ends on them (whole_px)."""
        x, y = self._to_canvas(e.position())
        self.guides = []
        if not e.modifiers() & Qt.ControlModifier:
            t = self.shape_tool
            if t.get("others") is None:                  # (the clips shown, measured once a drag: _snap_targets keeps their lines)
                t["others"] = [b.extents() for b in self.visible_boxes()]
            objects = self.snap_objects
            others = t["others"] if objects else []
            ex, ey = self._extra_targets()

            def make():
                tx = ([self.W / 2, 0, self.W] if objects else []) + [v for o in others for v in ((o[0] + o[1]) / 2, o[0], o[1])] + ex
                ty = ([self.H / 2, 0, self.H] if objects else []) + [v for o in others for v in ((o[2] + o[3]) / 2, o[2], o[3])] + ey
                return _ordered(tx), _ordered(ty)
            tx, ty = self._snap_targets("shape", others, (self.W, self.H, tuple(ex), tuple(ey), objects), make)
            tol = self.snap_px * self._k()
            hit = _best_ordered([x], tx, tol)
            if hit:
                x = hit[1]
                self.guides.append(("x", x))
            hit = _best_ordered([y], ty, tol)
            if hit:
                y = hit[1]
                self.guides.append(("y", y))
            if self.whole_px:
                x, y = round(x), round(y)
        return QPointF(x, y)

    def _begins_drawing(self, e):
        """Whether press e begins something with a drawing tool - not when it goes on with a path that has points already."""
        if e.button() != Qt.LeftButton:
            return False
        pen = self.pen
        if self.shape_tool is not None or self.pencil is not None or pen is None:
            return self.shape_tool is not None or self.pencil is not None
        return pen["drag"] is None and (pen["edit"] is not None or not any(p["nodes"] for p in pen["paths"]))

    def shape_press(self, e):
        if e.button() == Qt.RightButton:
            self.shape_end()
        elif e.button() == Qt.LeftButton:
            self.shape_tool["others"] = None
            self.shape_tool["a"] = self.shape_tool["b"] = self.shape_point(e)
            self.shape_tool["mods"] = e.modifiers()
            self.update()

    def shape_move(self, e):
        t = self.shape_tool
        if t["a"] is not None:
            t["b"], t["mods"] = self.shape_point(e), e.modifiers()
            self.update()

    def shape_release(self, e):
        t = self.shape_tool
        if e.button() != Qt.LeftButton or t["a"] is None:
            return
        t["b"] = self.shape_point(e)
        self.guides = []
        r = self.shape_rect(e.modifiers())
        k = self.SHAPE_CLICK
        if r.width() < 4 and r.height() < 4:
            r = QRectF(t["a"].x() - k / 2, t["a"].y() - k / 2, k, k)
        key = t["key"]
        self.shape_end()
        self.shapeDrawn.emit(key, r)

    def paint_shape_tool(self, p, k):
        t = self.shape_tool
        r = self.shape_rect(t.get("mods")) if t["a"] is not None else None
        if r is None:
            return
        blue = QColor(SHAPE_TOOL_BLUE)                    # (seen on a white artboard as on a black canvas)
        p.setBrush(QColor(blue.red(), blue.green(), blue.blue(), 40))
        p.setPen(QPen(blue, 1.5 * k))
        p.drawRect(r)
        f = p.font()
        f.setPixelSize(max(1, round(11 * k)))
        p.setFont(f)
        text = f"{r.width():.0f} × {r.height():.0f}"
        fm = QFontMetricsF(f)
        tag = QRectF(0, 0, fm.horizontalAdvance(text) + 10 * k, fm.height() + 4 * k)
        tag.moveCenter(QPointF(r.center().x(), r.bottom() + 6 * k + tag.height() / 2))     # (the size under it, centred)
        p.fillRect(tag, blue)
        p.setPen(QColor("#ffffff"))
        p.drawText(tag, Qt.AlignCenter, text)

    def mousePressEvent(self, e):
        if self._type_press(e):
            return
        if self.view3d_on and self.view3d.mouse_press(e):
            return
        if self.drag and self.drag.get("modal"):         # (the click that keeps a grab, or the right button that puts it back)
            if e.button() in (Qt.LeftButton, Qt.RightButton):
                self._grab_end(e.button() == Qt.LeftButton)
            return
        self.glide.stop()
        nav = mousebind.pick(self.mouse_area(), e, ("pan", "zoom")) if self.interactive else None
        if nav == "pan" and self._drag_anchor() is not None:          # (the left button holds something: the view moves under it, it stays with the pointer)
            self.nav_drag = {"button": e.button(), "pos": self.wrap.pos(e), "pan": QPointF(self.pan)}
            self.setCursor(Qt.ClosedHandCursor)
            return
        if nav is not None:                                           # (按鍵行為) the middle button: Ctrl: zoom, else move the view
            zoom = nav == "zoom"
            self.drag = {"kind": "zoomdrag" if zoom else "pan", "pos": e.position(), "pan": QPointF(self.pan),
                         "zoom": self.zoom, "moved": False}
            self.setCursor(Qt.SizeVerCursor if zoom else Qt.ClosedHandCursor)
            return
        if self.track_view is not None and self.drag is None and self.track_press(e):
            return
        if self._begins_drawing(e) and not self.may_draw():
            return
        if self.shape_tool is not None:
            self.shape_press(e)
            return
        if self.pencil is not None:
            self.pencil_press(e)
            return
        if self.pen is not None:
            self.pen_press(e)
            return
        if self.box_zoom and e.button() == Qt.RightButton:
            self._arm_box_zoom(False)
            return
        self._ctx = (e.button() == Qt.RightButton and self.interactive and bool(self.view) and self.show_guides
                     and not self.box_zoom and self.drag is None)
        if not self.interactive or e.button() != Qt.LeftButton or not self.view or not self.show_guides:
            return
        x, y = self._to_canvas(e.position())
        m = QPointF(x, y)
        if self.show_rulers and (e.position().x() < RULER_PX) != (e.position().y() < RULER_PX):
            axis = "y" if e.position().y() < RULER_PX else "x"          # the top ruler makes a flat line, the left one an upright one
            self.drag = {"kind": "guide", "axis": axis, "idx": None, "m0": m, "moved": False}
            return
        if self.show_rulers and e.position().x() < RULER_PX and e.position().y() < RULER_PX:
            return
        if self.box_zoom:
            self.drag = {"kind": "zoombox", "m0": m, "moved": False, "rect": QRectF(m, m)}
            return
        k = self._k()
        lifted = self.selected_box()
        box, bm, bk = self._in_box(lifted, m, k)       # (a clip inside moved, scaled or turned groups: its handles in its group's canvas)
        lx = self._drag_xf(lifted, m, k)
        mbox = self.mask_box(box)
        if (h := self.gizmo_hit(box, bm, bk)) is not None:                # a handle of the effect picked for 編輯控制點
            fbox = CanvasFrame(box) if camera.is_clip(box.clip) and h["effect"] == "camera" else box
            self.drag = {"kind": "gizmo", "box": fbox, "m0": bm, "moved": False, "handle": h, "grab": h["canvas"] - bm, "turn": {}, **lx}
            return
        if mbox is not None and self.masking(mbox):
            g = MaskGeo(mbox, self.mask_of(box.clip))
            if self._grabs_source_anchor(box.clip, g, bm, bk, e.modifiers()):
                self.drag = {"kind": "source_anchor", "box": mbox, "geo": g, "m0": bm, "moved": False, **lx}
                return
            hit = next((n for n, pt in g.handles(bk) if self._near(pt, bm, bk)), None)
            if hit is None and (g.contains(bm) or self._near(g.centre(), bm, bk)):
                hit = "move"
            if hit is not None:
                self.drag = {"kind": hit, "box": mbox, "geo": g, "m0": bm, "moved": False, **lx}
                return
        elif box is not None and not self.mask_mode and not self.multi() and not box.empty \
                and not getattr(box, "followed", False) and self.gizmo_effect(box) is None:
            if self._near(box.rot_handle(bk), bm, bk):
                self.drag = {"kind": "rotate", "box": box, "m0": bm, "moved": False, **lx}
                return
            if self._grabs_anchor(box, bm, bk, e.modifiers()):
                self.drag = {"kind": "anchor", "box": box, "m0": bm, "a0": box.anchor, "moved": False, **lx}
                return
            if self._grabs_pivot(box, bm, bk, e.modifiers()):
                self.drag = {"kind": "pivot", "box": box, "m0": bm, "moved": False, **lx}
                if getattr(box, "group", False) and e.modifiers() & Qt.ControlModifier:
                    self.drag["deep"] = m                # (Ctrl+click, not dragged: the clip in the group there, as anywhere on it)
                return
            side = self._side_at(box, bm, bk)
            if side is not None:
                self.drag = {"kind": "scale", "box": box, "m0": bm, "moved": False, "side": side,
                             "others": snap_others(self.visible_boxes(), {box.clip["id"]}), **lx}
                return
            if (key := self.shape_handle_hit(box, bm, bk)) is not None:     # a shape's own handles (形狀參數: 弧掃, 角數...)
                self.drag = {"box": box, "m0": bm, "moved": False, **self.shape_drag(box, key, bm, bk), **lx}
                self.update()
                return
            if self._has_radius_handles(box):
                corner = self._radius_hit(box, bm, bk)
                if corner is not None:
                    self.drag = {"kind": "radius", "box": box, "m0": bm, "moved": False, "corner": corner, **lx}
                    return
        gap = self._gap_at(m, k)
        if gap is not None:                              # a gap bar: all the gaps of its kind change together
            boxes = self._live_boxes()
            self.drag = {"kind": "gap", "box": boxes[0], "boxes": boxes, "axis": gap[0], "gap0": gap[2],
                         "m0": m, "moved": False}
            return
        boxes = self.visible_boxes()
        mods = e.modifiers()
        # Ctrl (Cmd) on a group: the deepest clip under the mouse (as Figma's); on a clip of no group, as Shift
        deep = bool(mods & Qt.ControlModifier) and not mods & Qt.ShiftModifier and not self.mask_mode \
            and len(self._path_at(x, y)) > 1
        adding = bool(mods & (Qt.ShiftModifier | Qt.ControlModifier)) and not self.mask_mode and not deep
        pickable = [b for b in boxes if not b.locked]          # clips on locked tracks are not picked
        sel = None if deep else next((b for b in pickable if b.clip["id"] in self.selected_ids and grabs(b, x, y)), None)
        hit = sel or self._pick_at(x, y, deep)
        if hit is None and (g := self._guide_at(m, k)) is not None:      # a reference line in the open: move it
            self.drag = {"kind": "guide", "axis": g[0], "idx": g[1], "m0": m, "moved": False}
            return
        if hit is None:
            if not self.mask_mode:                       # a box around the clips to select
                self.drag = {"kind": "marquee", "m0": m, "moved": False, "adding": adding, "hits": []}
            return
        cid = hit.clip["id"]
        was = set(self.selected_ids)
        if adding:                                       # Shift / Ctrl+click: in or out of the selection
            ids = set(self.selected_ids) ^ {cid}
            primary = cid if cid in ids else (self.selected_id if self.selected_id in ids else next(iter(ids), None))
            self._select(ids, primary)
            if cid not in ids:
                return
        elif cid != self.selected_id and (self.mask_mode or deep or cid not in self.selected_ids):
            self._pick(hit)
        if self.mask_mode:                               # masks only: the clip stays put
            self.update()
            return
        if self.selected_ids != was:                     # (a clip inside a group, now selected, comes lifted)
            boxes = self.visible_boxes()
            hit = next((b for b in boxes if b.clip["id"] == cid), hit)
        moving = [b for b in boxes if b.clip["id"] in self.selected_ids]
        others = snap_others(boxes, {b.clip["id"] for b in moving})
        self.drag = {"kind": "move", "box": hit, "boxes": moving, "x0": x, "y0": y, "moved": False, "others": others}
        self.update()

    def _pick(self, hit):
        """The clip of box hit is selected, alone."""
        self.selected_id, self.selected_ids = hit.clip["id"], {hit.clip["id"]}
        if hit.lifted:                                   # a clip inside a group: its groups open on the timeline
            self.groupPicked.emit(hit.clip)
        else:
            self.clipPicked.emit(hit.clip)

    def _select(self, ids, primary):
        self.selected_ids, self.selected_id = (set(ids), primary) if primary else (set(), None)
        self.selectionPicked.emit(set(self.selected_ids), self.selected_id)
        self.update()

    def _marquee_hits(self, rect):
        """Visible clips the selection box touches, topmost first."""
        area = QPolygonF(rect)
        return [b for b in self.visible_boxes() if not b.locked and not b.lifted and QPolygonF(b.corners()).intersects(area)]

    def _snap(self, rect, dx, dy, others, tol):
        """Snap an outline being moved by dx, dy (rect: its left, right, top, bottom) to the
        canvas centre lines and edges, to other clips' centres and edges and to equal gaps
        between clips (others: their rects). Returns dx, dy and the guides to draw."""
        l, r, t, b = rect
        ex, ey = self._extra_targets()
        objects = self.snap_objects
        if not objects:
            others = []

        def make():
            tx = ([self.W / 2, 0, self.W] if objects else []) + [v for o in others for v in ((o[0] + o[1]) / 2, o[0], o[1])] + ex
            ty = ([self.H / 2, 0, self.H] if objects else []) + [v for o in others for v in ((o[2] + o[3]) / 2, o[2], o[3])] + ey
            return _ordered(tx), _ordered(ty)
        tx, ty = self._snap_targets("move", others, (self.W, self.H, tuple(ex), tuple(ey), objects), make)

        def axis(name, lo, hi, d, gaps, point):
            hit = _best_ordered([(lo + hi) / 2 + d, lo + d, hi + d], tx if name == "x" else ty, tol)
            best = (abs(hit[0]), hit[0], [(name, hit[1])]) if hit else None
            for nl, segs in gaps:
                s = nl - (lo + d)
                if abs(s) < tol and (best is None or abs(s) < best[0]):
                    best = (abs(s), s, [("gap", point(a, c), point(z, c)) for a, z, c in segs])
            return (d, []) if best is None else (d + best[1], best[2])

        across = self._snap_targets("across", others, None, lambda: [(o[2], o[3], o[0], o[1]) for o in others])
        dy, gy = axis("y", t, b, dy, gap_snaps(t + dy, b + dy, l + dx, r + dx, across, tol),
                      lambda a, c: QPointF(c, a))
        dx, gx = axis("x", l, r, dx, gap_snaps(l + dx, r + dx, t + dy, b + dy, others, tol), lambda a, c: QPointF(a, c))
        return dx, dy, gx + gy

    def _snap_targets(self, kind, others, key, make):
        """make() (the snap targets, put in order: _ordered) kept while others - a drag's, _others_ext: the same list for
        all of it - and key stay (5000 layers' 15000 lines put together and looked through at each mouse move: 10 ms)."""
        got = self._snap_memo.get(kind)
        if got is None or got[0] is not others or got[1] != key:
            got = self._snap_memo[kind] = (others, key, make())
        return got[2]

    @staticmethod
    def _best(cands, targets, tol):
        """(shift, target) of the closest candidate / target pair within tol, else None."""
        hit = None
        for v in cands:
            for g in targets:
                if abs(v - g) < tol and (hit is None or abs(g - v) < abs(hit[0])):
                    hit = (g - v, g)
        return hit

    def _mask_line(self, box, g, axis, v):
        """A guide through clip-frame value v (half-material units) along `axis`, across the clip."""
        reach = 2 * math.hypot(g.dw, g.dh)
        if axis == "x":
            a, b = QPointF(v * g.dw / 2, -reach), QPointF(v * g.dw / 2, reach)
        else:
            a, b = QPointF(-reach, -v * g.dh / 2), QPointF(reach, -v * g.dh / 2)
        xf = g.cxf
        return xf.map(a), xf.map(b)

    def _snap_mask(self, kind, vals, g, box, free, keep=None):
        """Snap the mask values being dragged (move: cx / cy, size: w / h, feather) to the clip's
        centre and edges; keep = h / w to hold (a compound's corner: one side snaps, the other
        follows). Returns the values; self.mask_guides gets the lines shown."""
        self.mask_guides = []
        if free:
            return vals
        k = self._kd()
        tx = SNAP_PX * k / max(g.dw / 2 * abs(box.s), 1e-6)       # canvas px -> half-material units
        ty = SNAP_PX * k / max(g.dh / 2 * abs(box.sy), 1e-6)
        if g.m.get("warp") is not None:                          # (on a 透視's plane: as many px on the screen where it is, not on the flat picture)
            c, bxf = g.local.map(QPointF(0, 0)), box.xf()
            for i, step in enumerate((QPointF(1, 0), QPointF(0, 1))):
                seen = g.cxf.map(c + step) - g.cxf.map(c)
                flat = bxf.map(c + step) - bxf.map(c)
                r = math.hypot(seen.x(), seen.y()) / max(math.hypot(flat.x(), flat.y()), 1e-9)
                if i == 0:
                    tx /= max(r, 1e-3)
                else:
                    ty /= max(r, 1e-3)
        upright = abs(g.rot) % 180 < 0.01                         # edges line up with the clip's
        guides = []
        if kind == "move":
            cx, cy = vals["cx"], vals["cy"]
            ex = [0.0] if g.hw == 0 else ([-g.mw, 0.0, g.mw] if upright else [0.0])
            ey = [0.0] if g.hh == 0 else ([-g.mh, 0.0, g.mh] if upright else [0.0])
            hx = self._best([cx + d for d in ex], [-1.0, 0.0, 1.0], tx)
            hy = self._best([cy + d for d in ey], [-1.0, 0.0, 1.0], ty)
            if hx:
                vals["cx"] = round(cx + hx[0], 5)
                guides.append(("x", hx[1]))
            if hy:
                vals["cy"] = round(cy + hy[0], 5)
                guides.append(("y", hy[1]))
        elif kind in ("w", "h", "wh") and upright:
            cx, cy = g.cx, g.cy
            if "w" in vals:                   # an edge reaches the clip's edge, or the full width
                hit = self._best([vals["w"]], [1.0 - cx, 1.0 + cx, 1.0], tx)
                if hit:
                    vals["w"] = round(vals["w"] + hit[0], 4)
                    guides += [("x", cx - vals["w"]), ("x", cx + vals["w"])]
            if keep is not None:              # one side snaps, the other keeps the proportions
                hit = None if guides else self._best([vals["h"]], [1.0 - cy, 1.0 + cy, 1.0], ty)
                if hit:
                    vals["h"] = round(vals["h"] + hit[0], 4)
                    vals["w"] = round(vals["h"] / keep, 4)
                    guides += [("y", cy - vals["h"]), ("y", cy + vals["h"])]
                else:
                    vals["h"] = round(vals["w"] * keep, 4)
            elif "h" in vals:
                hit = self._best([vals["h"]], [1.0 - cy, 1.0 + cy, 1.0], ty)
                if hit:
                    vals["h"] = round(vals["h"] + hit[0], 4)
                    guides += [("y", cy - vals["h"]), ("y", cy + vals["h"])]
            if kind == "wh" and "w" in vals and "h" in vals and not guides:
                # a square (or a circle): as wide as high on screen
                pw, ph = vals["w"] * g.dw, vals["h"] * g.dh
                if abs(pw - ph) < SNAP_PX * k:
                    vals["h"] = round(pw / g.dh, 4)
        elif kind == "feather":
            hit = self._best([vals["feather"]], [0.0, 1.0], 0.025)
            if hit:
                vals["feather"] = hit[1]
        self.mask_guides = [self._mask_line(box, g, ax, v) for ax, v in guides]
        return vals

    @staticmethod
    def _one_way(dx, dy, mods):
        """With Shift held a move keeps to one direction, whichever way it has gone further from where it began: whether that is across.
        None without it."""
        return abs(dx) >= abs(dy) if mods & Qt.ShiftModifier else None

    def _values(self, e, m):
        """(group, {key: value}) for the drag at canvas point m."""
        d = self.drag
        box = d["box"]
        kind = d["kind"]
        free = bool(e.modifiers() & Qt.ShiftModifier)
        if d.get("inv") is not None:                           # (a handle of a clip inside groups: in its group's canvas)
            m = d["inv"].map(m)
        if kind == "move" and "geo" not in d:
            dx, dy = m.x() - d["x0"], m.y() - d["y0"]
            boxes = d.get("boxes") or [box]
            d["dup"] = bool(e.modifiers() & Qt.AltModifier)    # Alt: copies move, the clips stay
            across = self._one_way(dx, dy, e.modifiers()) if not d.get("axis") else None      # Shift: one direction only
            if across is not None:
                dx, dy = (dx, 0.0) if across else (0.0, dy)
            many = len(boxes) > 1
            if many:                                           # (a clip on a path slides along it alone, never with the others)
                boxes = [b for b in boxes if not getattr(b, "followed", False)]
                if not boxes:
                    return "moves", {}
            typed = self._typed(d)
            if e.modifiers() & Qt.ControlModifier or typed is not None:    # Ctrl: move freely
                self.guides = []
            else:
                dx, dy, self.guides = self._snap(self._union(boxes), dx, dy, self._others_ext(d),
                                                 self.snap_px * self._k())
                if self.whole_px:                              # (its left / top edge on a whole px)
                    l, _r, t, _b = self._union(boxes)
                    dx, dy = round(l + dx) - l, round(t + dy) - t
            if across is not None:
                dx, dy = (dx, 0.0) if across else (0.0, dy)
                self.guides = [g for g in self.guides if (abs(g[1].y() - g[2].y()) < 1e-6 if g[0] == "gap" else g[0] == "x") == across]
            if d.get("modal"):                                 # (G: X / Y keep it to one way, a typed number is the way)
                axis = d["axis"]
                if typed is not None:
                    dx, dy = (0.0, typed) if axis == "y" else (typed, 0.0)
                elif axis:
                    dx, dy = (dx, 0.0) if axis == "x" else (0.0, dy)
            if not many and not d["dup"] and self.follow_progress:     # 路徑跟隨: it slides along the path
                ldx, ldy = box.local_delta(dx, dy)
                prog = self.follow_progress(box.clip["id"], QPointF(box.cx + ldx, box.cy + ldy))
                if prog is not None:
                    return "transform", {"path_progress": round(prog, 5)}
            at = {b.clip["id"]: b.shift_vals(dx, dy) for b in boxes}     # (a clip inside groups: the move in its group's canvas)
            return ("moves", at) if many or d["dup"] else ("transform", at[box.clip["id"]])
        if kind == "gap":
            along = m.x() - d["m0"].x() if d["axis"] == "x" else m.y() - d["m0"].y()
            return "moves", self._spread(d["boxes"], d["axis"], max(0.0, round(d["gap0"] + along)))
        if kind == "gizmo":
            inv, _ = box.xf().inverted()
            pt = inv.map(m + d["grab"])
            h = d["handle"]
            vals = gizmos.dragged(h, (pt.x(), pt.y()), box.dw, box.dh, d["turn"], snap=not e.modifiers() & Qt.AltModifier,
                                  turn_snap=lambda v: snap_angle(v, free))
            if self.gizmo_node:
                vals = {f"{self.gizmo_node}.{k}": v for k, v in vals.items()}
            if h["effect"] == "camera" and camera.is_clip(box.clip):      # (a 相機 object's: where it stands is its transform)
                if not any(k in box.clip["camera"] for k in ("tx", "ty", "tz")):        # (turned by angles: the handles' target becomes them)
                    vals = camera.as_angles(camera.from_clip(box.clip, project.stepped(box.clip, box.t)), 0, box.W, box.H, vals)
                where = {k: v for k, v in vals.items() if k in ("x", "y", "z", "rot_x", "rot_y", "rotation")}
                lens = {k: v for k, v in vals.items() if k not in where}
                return "multi", {g: v for g, v in (("transform", where), ("camera", lens)) if v}
            if h["effect"] == "camera":                        # (a group's or compound's camera: its own fields)
                return "camera", vals
            if h["effect"] == "particles":                     # (a particle object: the handles change its fields)
                return "asset", {assets.PT + k: v for k, v in vals.items()}
            return "fx:" + h["effect"], vals
        c = QPointF(box.cx, box.cy)
        if kind == "scale":
            return self._scale_values(box, d, m, e.modifiers())
        if kind == "pivot":
            return "transform", self._pivot_values(box, m, e.modifiers())
        if kind == "anchor":
            return "transform", self._anchor_values(box, d, m)
        if kind == "radius":
            return "transform", self._radius_values(box, d, m, e.modifiers())
        if kind == "shapeparam":
            return self.shape_handle_values(box, d, m, e.modifiers())
        if kind == "rotate":
            c = box.pivot_pt()                                 # (中心點: it turns about its pivot)
            a0 = math.degrees(math.atan2(d["m0"].y() - c.y(), d["m0"].x() - c.x()))
            a1 = math.degrees(math.atan2(m.y() - c.y(), m.x() - c.x()))
            if d.get("modal") and self._typed(d) is not None:
                return "transform", {"rotation": round(box.deg + self._typed(d), 2)}
            return "transform", {"rotation": round(snap_angle(box.deg + a1 - a0, free), 2)}
        if kind == "grip":                                     # (two fingers)
            return "transform", self._grip_values(d)
        if kind == "gscale":                                   # S: the scale follows how far the pointer is from the pivot
            c = box.pivot_pt()
            r0 = max(math.hypot(d["m0"].x() - c.x(), d["m0"].y() - c.y()), 30 * self._kd())
            f = self._typed(d)
            if f is None:
                f = math.hypot(m.x() - c.x(), m.y() - c.y()) / r0
            scale = lambda s: math.copysign(max(0.01, abs(s * f)), s or 1.0)
            return "transform", {"scale": round(scale(box.s), 4), "scale_y": round(scale(box.sy), 4)}
        # mask handles work in the clip's own frame (they move and turn with the clip)
        g = d["geo"]
        inv, _ = g.cxf.inverted()                              # (on a 透視's plane: back through it, to the flat picture)
        p0, p1 = inv.map(d["m0"]), inv.map(m)
        if kind == "move":
            across = self._one_way(m.x() - d["m0"].x(), m.y() - d["m0"].y(), e.modifiers())      # Shift: one direction only, of the canvas
            upright = abs(g.cxf.m12()) < 1e-9 and abs(g.cxf.m21()) < 1e-9
            if across is not None:
                p1 = inv.map(QPointF(m.x(), d["m0"].y()) if across else QPointF(d["m0"].x(), m.y()))
            ox, oy = g.off[0] / (g.dw / 2), -g.off[1] / (g.dh / 2)    # (the centre is what snaps; cx / cy place the anchor)
            centre = copy.copy(g)
            centre.cx, centre.cy = g.cx + ox, g.cy + oy
            vals = self._snap_mask("move", {"cx": round(centre.cx + (p1.x() - p0.x()) / (g.dw / 2), 5),
                                            "cy": round(centre.cy - (p1.y() - p0.y()) / (g.dh / 2), 5)},
                                   centre, box, bool(e.modifiers() & Qt.AltModifier) or (across is not None and not upright))       # (settled, a turned one would leave its line)
            if across is not None and upright:
                return "mask", {"cx": round(vals["cx"] - ox, 5) if across else g.cx, "cy": g.cy if across else round(vals["cy"] - oy, 5)}
            return "mask", {"cx": round(vals["cx"] - ox, 5), "cy": round(vals["cy"] - oy, 5)}
        if kind == "source_anchor":
            linv, _ = g.local.inverted()
            return "mask", self._source_anchor_values(g, linv.map(p1), bool(e.modifiers() & Qt.ControlModifier))
        if kind == "rot":
            o = g.local.map(g.anchor_local())                  # (it turns about its anchor)
            a0 = math.degrees(math.atan2(p0.y() - o.y(), p0.x() - o.x()))
            a1 = math.degrees(math.atan2(p1.y() - o.y(), p1.x() - o.x()))
            return "mask", {"rotation": round(snap_angle(g.rot + a1 - a0, free), 2)}
        if kind == "feather":
            u, hh = g.down()
            ctr = g.centre()
            dist = (m.x() - ctr.x()) * u.x() + (m.y() - ctr.y()) * u.y()
            return "mask", self._snap_mask("feather", {"feather": round(
                min(1.0, max(0.0, ((dist - hh) / self._kd() - 14) / 80)), 3)}, g, box, bool(e.modifiers() & Qt.AltModifier))
        linv, _ = g.local.inverted()
        q = linv.map(p1)                                       # in the mask's own frame
        along = None
        if g.anchored():
            q, along = g.about_anchor(kind, linv.map(p0), q, PICK_PX * touch.scale() * self._kd())
        if g.kind == "text":
            return self._text_node_values(box, g, kind, q, free)
        out = {}
        if "w" in kind:
            out["w"] = round(max(0.01, 2 * abs(q.x()) / g.dw), 4)
        if "h" in kind:
            out["h"] = round(max(0.01, 2 * abs(q.y()) / g.dh), 4)
        if kind == "wh" and g.kind in ("compound", "image", "video", "track", "place") and not free:   # a picture keeps its proportions (Shift: free)
            vx, vy = g.mw * g.dw, g.mh * g.dh                       # the corner, from the centre
            f = max(0.01 / max(g.mw, g.mh, 1e-6), along if along is not None else
                    (abs(q.x()) * vx + abs(q.y()) * vy) * 2 / max(vx * vx + vy * vy, 1e-9))
            out = {"w": round(g.mw * f, 4), "h": round(g.mh * f, 4)}
            if g.anchored():                                       # (the snapping is of sizes about the middle)
                return "mask", out
            return "mask", self._snap_mask("w", out, g, box, bool(e.modifiers() & Qt.AltModifier), keep=g.mh / max(g.mw, 1e-9))
        m_now = self.mask_of(box.clip) or {}
        if kind in ("w", "h", "wh") and (edit.mask_linked(m_now) or (kind == "wh" and free)):
            # 大小連動 on, or Shift on a corner: the shape keeps its proportions (as a clip's corner with Shift does)
            mw, mh = max(g.mw, 1e-6), max(g.mh, 1e-6)
            if kind == "wh":
                vx, vy = mw * g.dw, mh * g.dh
                f = along if along is not None else (abs(q.x()) * vx + abs(q.y()) * vy) * 2 / max(vx * vx + vy * vy, 1e-9)
            else:
                f = out[kind] / (mw if kind == "w" else mh)
            f = max(0.01 / min(mw, mh), f)
            out = {"w": round(mw * f, 4), "h": round(mh * f, 4)}
            if g.anchored():
                return "mask", out
            return "mask", self._snap_mask("w", out, g, box, bool(e.modifiers() & Qt.AltModifier), keep=mh / mw)
        return "mask", self._snap_mask(kind, out, g, box, g.anchored() or bool(e.modifiers() & Qt.AltModifier))

    def _text_node_values(self, box, g, kind, q, free):
        """("multi", values) of a drag of a size handle of a text node's frame: its 文字框 (an edge fixes its own side, a
        corner both - as a text clip's), or, with no box, its 字號 as the clip is scaled."""
        eid, nid, _node, spec = text_node(box.clip, self.mask_group, box.t)
        nw, nh = max(1.0, 2 * abs(q.x())), max(1.0, 2 * abs(q.y()))        # (canvas px, about its centre)
        group = {}
        if textlayout.boxed(spec):
            k = 1080 / box.H
            for f, n, on in (("box_w", nw, "w" in kind), ("box_h", nh, "h" in kind)):
                if on:
                    group[nodegraph.param_key(nid, f)] = round(n * k, 1)
        else:
            cw, ch = g.mw * g.dw, g.mh * g.dh
            f = nw / cw if kind == "w" else nh / ch if kind == "h" else (
                (abs(q.x()) * cw + abs(q.y()) * ch) * 2 / max(cw * cw + ch * ch, 1e-9))
            group[nodegraph.param_key(nid, "size")] = round(min(200.0, max(0.1, (spec.get("size") or 1.0) * f)), 2)
        return "multi", {"fx:" + eid: group}

    def _scale_values(self, box, d, m, mods):
        """(group, values) of a drag of scale handle d["side"] to canvas point m (see the
        module notes): scale, scale_y - or a built-in asset's or an Audio Visualizer's w / h - and, unless Alt holds
        the centre, x / y so that the opposite corner or edge stays where it is. A group's pivot may be right at the handle: a drag of
        a few px would be many times its size then, so Alt does nothing there."""
        sx, sy = d["side"]
        centre = bool(mods & Qt.AltModifier)
        lx0, ly0 = box.to_local(d["m0"])
        lx, ly = box.to_local(m)
        ux, uy = sx * box.fw / 2, sy * box.fh / 2
        hx, hy = box.mx + ux, box.my + uy                      # the handle (clip frame, px)
        px, py = hx + lx - lx0, hy + ly - ly0                  # where it is dragged to
        tf = box.clip.get("transform") or {}
        sized = "asset" if box.clip.get("asset") else "viz" if box.clip.get("viz") else None   # (has a w / h of its own)
        framed = box.clip["type"] == "text" and textlayout.boxed(box.clip["text"])     # (its 文字框 is resized)
        tied = bool((edit.linked(tf) and not (sized or framed)) or (sx and sy and mods & Qt.ShiftModifier))
        ax, ay = box.scales_about()                            # what stays put
        least = (0.0, 0.0)                                     # (as near to the handle, there is no ratio to scale by)
        if getattr(box, "group", False):
            near = lambda size: min(PICK_PX * touch.scale() * self._kd(), size / 4)
            least = near(box.fw), near(box.fh)
            if tied and sx and sy:
                centre = centre and math.hypot(hx - ax, hy - ay) > near(math.hypot(box.fw, box.fh))
            else:
                centre = centre and bool(sx and abs(hx - ax) > least[0] or sy and abs(hy - ay) > least[1])
        if not centre:
            ax, ay = box.mx - ux, box.my - uy
        kx = (px - ax) / (hx - ax) if sx and abs(hx - ax) > least[0] else 1.0
        ky = (py - ay) / (hy - ay) if sy and abs(hy - ay) > least[1] else 1.0
        if tied:
            if sx and sy:                                      # along the diagonal
                vx, vy = hx - ax, hy - ay
                kx = ky = ((px - ax) * vx + (py - ay) * vy) / ((vx * vx + vy * vy) or 1.0)
            else:
                kx = ky = kx if sx else ky
        self.guides = []
        if not mods & Qt.ControlModifier:                      # Ctrl: scale freely
            kx, ky, self.guides = self._snap_scale(box, self._others_ext(d), (bool(sx) or tied, bool(sy) or tied),
                                                   (ax, ay), (kx, ky), tied)
        if sized or framed:                                    # its own size changes, not the scale
            w0, h0 = box.bw, box.bh
            least = 0.0 if sized == "asset" else 1.0           # (a shape can be 0 wide or high)
            nw, nh = max(least, w0 * kx), max(least, h0 * ky)
            grown = [0.0, 0.0]                                 # (a side of 0 has no ratio to grow by: it is as long as the drag)
            if not w0 and sx:
                nw, grown[0] = (abs(px - ax) * (2 if centre else 1) / (abs(box.s) or 1.0)), (px - ax) / 2
            if not h0 and sy:
                nh, grown[1] = (abs(py - ay) * (2 if centre else 1) / (abs(box.sy) or 1.0)), (py - ay) / 2
            if self.whole_px and not mods & Qt.ControlModifier:     # (whole px wide and high; Ctrl: free)
                nw, nh = (max(least, round(nw)) if sx or tied else nw), (max(least, round(nh)) if sy or tied else nh)
            kx, ky = (nw / w0 if w0 else 1.0), (nh / h0 if h0 else 1.0)
            if sized:
                vals = {sized: {"w": round(nw, 1), "h": round(nh, 1)}, "transform": {}}
            else:                                              # (an edge fixes its own side: 自動高度 -> 固定大小)
                k = 1080 / box.H
                vals = {"text": {f: round(n * k, 1) for f, n, on in (("box_w", nw, sx), ("box_h", nh, sy)) if on},
                        "transform": {}}
            out = vals["transform"]
        else:
            scale = lambda s, k: math.copysign(max(0.01, abs(s * k)), s or 1.0)
            ns, nsy = scale(box.s, kx), scale(box.sy, ky)
            out = vals = {"scale": round(ns, 4), "scale_y": round(nsy, 4)}
            kx, ky = ns / box.s if box.s else 1.0, nsy / box.sy if box.sy else 1.0
        if not centre:
            dx, dy = ax - ax * kx, ay - ay * ky                    # the anchor's move, cancelled
            if sized or framed:
                dx, dy = dx + grown[0], dy + grown[1]
            c, s = math.cos(box.rot), math.sin(box.rot)
            cx, cy = box.cx + dx * c - dy * s, box.cy + dx * s + dy * c
            if framed and tf.get("pivot_rel"):                     # (中心點 / 錨點 are measured in the box: they grow too)
                grown_tf = dict(project.placed_tf(box.clip, box.t, box.W, box.H))
                for key, k in zip(project.PIVOT_KEYS, (kx, ky, kx, ky)):
                    grown_tf[key] = curves.value(grown_tf.get(key, 0.0), box.t) * k
                pdx, pdy = project.pivot_shift(grown_tf, box.t, box.W, box.H)
            elif sized or framed:
                pdx, pdy = box.pdx, box.pdy
            else:
                pdx, pdy = project.pivot_shift(project.placed_tf(box.clip, box.t, box.W, box.H), box.t, box.W, box.H,
                                               scale=out["scale"], scale_y=out["scale_y"])
            out.update(x=box.x_at(cx, pdx), y=box.y_at(cy, pdy))
        if (sized or framed) and not out:
            del vals["transform"]
        return ("multi" if sized or framed else "transform"), vals

    @staticmethod
    def _bare(box):
        """A group without handles, only its outline: one that shows nothing now, or that follows a path."""
        return box.empty or getattr(box, "group", False) and getattr(box, "followed", False)

    @staticmethod
    def _has_anchor(box):
        """Whether the anchor's diamond is there: always, but a group's only once it was moved (it begins in the middle of the canvas,
        which may be far from what is in it)."""
        return not getattr(box, "group", False) or any(abs(v) > 1e-9 for v in box.anchor)

    def _grabs_anchor(self, box, m, k, mods):
        """Whether a press at m takes the anchor's diamond: once it is off the centre, else with
        Alt (a plain press there moves the clip)."""
        return self._has_anchor(box) and self._near(box.anchor_pt(), m, k * PIVOT_PICK) and (
            any(abs(v) > 1e-9 for v in box.anchor) or bool(mods & Qt.AltModifier))

    def _anchor_values(self, box, d, m):
        """anchor_x / anchor_y of a drag of the anchor (錨點) from d["m0"] to m: the diamond stays
        where 位置 puts it and the clip moves the other way; x / y are not touched."""
        a0 = d["a0"]
        return {"anchor_x": round((a0[0] + (m.x() - d["m0"].x()) / (box.W / 2)) / box.unit[0], 5),
                "anchor_y": round((a0[1] - (m.y() - d["m0"].y()) / (box.H / 2)) / box.unit[1], 5)}

    def _grabs_pivot(self, box, m, k, mods):
        """Whether a press at m takes the pivot's ring: once it is off the centre (a group's: off its frame), else with
        Ctrl (a plain press at the centre moves the clip)."""
        return self._near(box.pivot_pt(), m, k * PIVOT_PICK) and (
            bool(mods & Qt.ControlModifier) or box.pivot_moved(PICK_PX * touch.scale() * k * PIVOT_PICK))

    def _pivot_values(self, box, m, mods):
        """pivot_x / pivot_y of a drag of the pivot (中心點) to canvas point m, and x / y so
        unchanged (like CSS transform-origin: x / y place the clip, the pivot only says what it
        turns and scales about, so a turned or scaled clip swings round the new pivot). It snaps to the clip's centre, corners and edge
        middles (Shift: freely). A group stays where it is seen: its x / y are changed too (the edit is grouppivot.move's)."""
        inv, ok = box.xf().inverted()
        if not ok:
            return {}
        q = inv.map(m)
        if not mods & Qt.ShiftModifier:
            tol = self.snap_px * self._kd()
            spots = [box.spot(sx, sy) for sx in (-1, 0, 1) for sy in (-1, 0, 1)]
            dist = lambda s: math.hypot(box.xf().map(s).x() - m.x(), box.xf().map(s).y() - m.y())
            near = min(spots, key=dist)
            if dist(near) <= tol:
                q = near
        px, py = round(q.x() / (box.W / 2) / box.unit[0], 5), round(-q.y() / (box.H / 2) / box.unit[1], 5)
        out = {"pivot_x": px, "pivot_y": py}
        if getattr(box, "group", False):
            pdx, pdy = project.pivot_shift(dict(box.clip["transform"], **out), box.t, box.W, box.H)
            out.update(x=box.x_at(box.cx, pdx), y=box.y_at(box.cy, pdy))
        return out

    @staticmethod
    def _others_ext(d):
        """The extents of drag d's others (the clips it snaps to stay put while it lasts: measured once, not at each
        mouse move - 2000 layers took 14 ms a move)."""
        got = d.get("others_ext")
        if got is None:
            got = d["others_ext"] = [o.extents() for o in d.get("others", [])]
        return got

    def _snap_scale(self, box, others, driven, anchor, ks, tied):
        """Snap the factors ks = (kx, ky) of a scale drag so that a moving edge lands on the
        canvas centre lines / edges or another clip's centre / edges (others: their extents). Only for a clip turned by
        a right angle (its edges are then upright); `driven`: which axes the drag changes,
        `anchor`: the clip-frame point that stays put, `tied`: kx = ky. Returns (kx, ky, guides)."""
        r = box.deg % 90
        if min(r, 90 - r) > 0.01:
            return ks[0], ks[1], []
        tol = self.snap_px * self._kd()
        ex, ey = self._extra_targets()
        pxf = (self.drag or {}).get("pxf")
        if pxf is not None:                                    # (a clip inside groups: the lines in its group's canvas)
            if abs(pxf.m12()) > 1e-9 or abs(pxf.m21()) > 1e-9 or not pxf.m11() or not pxf.m22():
                return ks[0], ks[1], []                        # (turned groups: no edge of it is upright on the canvas)

        objects = self.snap_objects
        if not objects:
            others = []

        def make():
            targets = {"x": ([self.W / 2, 0, self.W] if objects else []) + ex, "y": ([self.H / 2, 0, self.H] if objects else []) + ey}
            for ol, orr, ot, ob in others:
                targets["x"] += [(ol + orr) / 2, ol, orr]
                targets["y"] += [(ot + ob) / 2, ot, ob]
            if pxf is not None:
                targets = {"x": [(v - pxf.dx()) / pxf.m11() for v in targets["x"]],
                           "y": [(v - pxf.dy()) / pxf.m22() for v in targets["y"]]}
            return {k: _ordered(v) for k, v in targets.items()}
        targets = self._snap_targets("scale", others, (self.W, self.H, tuple(ex), tuple(ey), objects, None if pxf is None else
                                                       (pxf.m11(), pxf.m22(), pxf.dx(), pxf.dy())), make)
        c, s = round(math.cos(box.rot)), round(math.sin(box.rot))
        hits = [None, None]                                    # per axis: (distance, k, canvas axis, target)
        for i, u, half, mid in ((0, (c, s), box.fw / 2, box.mx), (1, (-s, c), box.fh / 2, box.my)):
            if not driven[i]:
                continue
            axis, base, sign = ("x", box.cx, u[0]) if u[0] else ("y", box.cy, u[1])
            a = anchor[i]
            most = max(abs(mid + half - a), abs(mid - half - a))
            for e in (mid + half, mid - half):                 # each edge: at base + (a + (e - a) k) sign
                v = (e - a) * sign
                if abs(v) < 1e-9:                              # the edge that stays put
                    continue
                pos = base + a * sign + v * ks[i]
                reach = tol * abs(v) / most                    # (one nearer to what stays put: it takes the other along further)
                for g in _near_ordered(targets[axis], pos, reach):
                    k = (g - base - a * sign) / v
                    if abs(pos - g) < reach and k > 0 and (hits[i] is None or abs(pos - g) < hits[i][0]):
                        hits[i] = (abs(pos - g), k, axis, g)
        kx, ky = ks
        back = (lambda a, v: v) if pxf is None else (            # (a guide is drawn on the canvas)
            lambda a, v: v * pxf.m11() + pxf.dx() if a == "x" else v * pxf.m22() + pxf.dy())
        if tied:
            best = min((h for h in hits if h), default=None)
            if best is None:
                return kx, ky, []
            return best[1], best[1], [(best[2], back(best[2], best[3]))]
        if hits[0]:
            kx = hits[0][1]
        if hits[1]:
            ky = hits[1][1]
        return kx, ky, [(h[2], back(h[2], h[3])) for h in hits if h]

    FOLLOW = {"move", "scale", "marquee", "zoombox", "w", "h", "wh"}     # drags the view keeps in sight

    def _follow(self, p):
        """Pan so screen point p (where a drag is, on the view as it is now) is in the preview."""
        r = QRectF(self.rect())
        dx = min(0.0, p.x() - r.left()) + max(0.0, p.x() - r.right())
        dy = min(0.0, p.y() - r.top()) + max(0.0, p.y() - r.bottom())
        if dx or dy:
            self.pan -= QPointF(dx, dy)
            self._view_changed()

    def mouseMoveEvent(self, e):
        if self.type_drag and self._words_geo() is not None:
            self._caret_to(self._index_at(e.position()), True)
            return
        if self.drag is None and self.text_box is not None and self.over_typing(e.position()):
            self.setCursor(Qt.IBeamCursor)
            return
        if self.view3d_on and self.view3d.mouse_move(e):
            return
        if self.track_drag is not None:
            self.track_move(e)
            return
        d = self.drag
        if d is None:
            if self.shape_tool is not None:
                self.shape_move(e)
                return
            if self.pencil is not None:
                self.pencil_move(e)
                return
            if self.pen is not None:
                self.pen_move(e)
                return
            if self.track_view is not None and self.track_hover(e.position()):
                return
            self._hover(e)
            return
        if d.get("modal"):
            d["pos"] = self.wrap.pos(e)
            d["m"], d["mods"] = QPointF(*self._to_canvas(d["pos"])), e.modifiers()
            self._grab_update()
            return
        if "wrap_pan" not in d:                          # (this drag's first move)
            self.wrap.start()
            d["wrap_pan"] = QPointF(self.pan)
        pos = self.wrap.pos(e)
        n = self.nav_drag
        if n is not None and d["kind"] not in ("pan", "zoomdrag", "zoombox"):    # (the view moved by the middle button meanwhile)
            anchor = self._drag_anchor()
            self.pan = n["pan"] + pos - n["pos"]
            self._drag_reanchor(anchor, pos)
            self._view_changed()
        if d["kind"] == "pan":
            self.pan = d["pan"] + pos - d["pos"]
            self.glide.sample(pos.x(), pos.y())
            self._view_changed()
            return
        if d["kind"] == "zoomdrag":                      # right / up: in
            v = pos - d["pos"]
            want = d["zoom"] * 2 ** ((v.x() - v.y()) / 200)
            self.zoom_to(want, d["pos"])
            return
        # the drag counts on the view as it was when it began (the view may follow it since)
        d["live"] = pos + self.pan - d["wrap_pan"]
        x, y = self._to_canvas(d["live"])
        m = QPointF(x, y)
        if not d["moved"]:
            m0 = d["c0"] if "c0" in d else d["m0"] if "m0" in d else QPointF(d["x0"], d["y0"])
            if math.hypot(m.x() - m0.x(), m.y() - m0.y()) < 3 * self._k():
                return
        d["moved"] = True
        if d["kind"] in self.FOLLOW:
            self._follow(d["live"])
            d["live"] = pos + self.pan - d["wrap_pan"]
        if d["kind"] == "guide":
            self._guide_move(d, e, m)
            return
        if d["kind"] == "zoombox":
            d["rect"] = QRectF(d["m0"], m).normalized()
            self.update()
            return
        if d["kind"] == "marquee":
            d["rect"] = QRectF(d["m0"], m).normalized()
            d["hits"] = self._marquee_hits(d["rect"])
            self.update()
            return
        d["at"] = m
        group, vals = self._values(e, m)
        self._live(d, group, vals)

    def leaveEvent(self, e):
        if self.view3d_on:
            self.view3d.hover(None)
        if self.gap_hover or self.shape_hover:
            self.gap_hover = self.shape_hover = None
            self.update()
        super().leaveEvent(e)

    def _hover(self, e):
        if not self.interactive or not self.view or self.box_zoom or not self.show_guides:
            return
        x, y = self._to_canvas(e.position())
        m, k = QPointF(x, y), self._k()
        self._measure_update(bool(e.modifiers() & Qt.AltModifier), x, y)
        if self.show_rulers and (e.position().x() < RULER_PX) != (e.position().y() < RULER_PX):
            self.setCursor(Qt.SizeVerCursor if e.position().y() < RULER_PX else Qt.SizeHorCursor)
            return
        if (g := self._guide_at(m, k)) is not None and not any(b.contains(x, y) for b in self.visible_boxes() if not b.locked):
            self.setCursor(Qt.SizeVerCursor if g[0] == "y" else Qt.SizeHorCursor)
            return
        box = self.selected_box()
        lbox, bm, bk = self._in_box(box, m, k)          # (a clip inside groups: its handles in its group's canvas)
        cur = Qt.ArrowCursor
        hover = None
        shape_hover = None
        mbox = self.mask_box(lbox)
        if self.gizmo_hit(lbox, bm, bk) is not None:
            cur = Qt.PointingHandCursor
        elif mbox is not None and self.masking(mbox):
            g = MaskGeo(mbox, self.mask_of(box.clip))
            if self._grabs_source_anchor(box.clip, g, bm, bk, Qt.NoModifier) or any(self._near(pt, bm, bk) for _, pt in g.handles(bk)):
                cur = Qt.PointingHandCursor
            elif g.contains(bm):
                cur = Qt.SizeAllCursor
        elif self.multi():
            boxes = self._live_boxes()
            l, r, t, b = self._union(boxes) if boxes else (0, 0, 0, 0)
            pad = 2 * PICK_PX * touch.scale() * k
            if (gap := self._gap_at(m, k)) is not None:
                cur, hover = (Qt.SizeHorCursor if gap[0] == "x" else Qt.SizeVerCursor), "handle"
            elif any(grabs(bx, x, y) for bx in boxes):
                cur, hover = Qt.SizeAllCursor, "group"
            elif l - pad <= x <= r + pad and t - pad <= y <= b + pad:
                hover = "group"
        elif box is not None and not self.mask_mode and self.gizmo_effect(box) is not None:
            if grabs(box, x, y):
                cur = Qt.SizeAllCursor
        elif box is not None and not self.mask_mode:
            held = self._bare(box)
            if not held and self._near(lbox.rot_handle(bk), bm, bk):
                cur = Qt.PointingHandCursor
            elif not held and (self._grabs_anchor(lbox, bm, bk, e.modifiers())
                                or self._grabs_pivot(lbox, bm, bk, e.modifiers())):
                cur = Qt.CrossCursor
            elif not held and (side := next(((sx, sy) for sx, sy, pt in lbox.handles() if self._near(pt, bm, bk)), None)):
                sx, sy = side
                cur = (Qt.SizeHorCursor if not sy else Qt.SizeVerCursor if not sx else
                       Qt.SizeFDiagCursor if sx == sy else Qt.SizeBDiagCursor)
            elif (key := self.shape_handle_hit(lbox, bm, bk)) is not None:
                cur, shape_hover = Qt.PointingHandCursor, (box.clip["id"], key)
            elif self._has_radius_handles(lbox) and self._radius_hit(lbox, bm, bk) is not None:
                cur = Qt.PointingHandCursor
            elif grabs(box, x, y):
                cur = Qt.SizeAllCursor
        if hover != self.gap_hover:                      # the gap bars show while over the selection
            self.gap_hover = hover
            self.update()
        if shape_hover != self.shape_hover:              # (a shape's handle: its value shows beside it)
            self.shape_hover = shape_hover
            self.update()
        self.setCursor(cur)

    def _drop_laid(self, d, live):
        """A drag of layers an 自動排版 places ends: they go back to their places - one alone to the place of the one it was let go on
        (layoutDropped) - and the others dragged with them stay where they were put. False: none of them is."""
        boxes = d.get("boxes") or [d["box"]]
        laid = [b for b in boxes if layoutrun.relative(b.clip)]
        if not laid:
            return False
        rest = {cid: v for cid, v in live[1].items() if all(b.clip["id"] != cid for b in laid)} if live[0] == "moves" else {}
        if rest:
            self.movesCommitted.emit(rest)
        elif len(laid) == 1:
            b, m = laid[0], d.get("at")
            self.layoutDropped.emit(b.clip["id"], QPointF(*b.lmap(m.x(), m.y())) if m is not None else QPointF(b.cx, b.cy))
        else:
            self.grabCancelled.emit()
        return True

    def _commit(self, d, live):
        if live[0] == "moves" and d.get("dup"):
            self.dupCommitted.emit(live[1])
        elif d["kind"] == "move" and self._drop_laid(d, live):
            return
        elif live[0] == "moves":
            self.movesCommitted.emit(live[1])
        else:
            self.paramsCommitted.emit(d["box"].clip["id"], *live)

    def mouseReleaseEvent(self, e):
        if self.type_drag:
            self.type_drag = False
            return
        if self.view3d_on and self.view3d.mouse_release(e):
            return
        if self.track_drag is not None:
            self.track_release(e)
            return
        if self.drag and self.drag.get("modal"):
            return
        if self.shape_tool is not None and self.drag is None:
            self.shape_release(e)
            return
        if self.pencil is not None and self.drag is None:
            self.pencil_release(e)
            return
        if self.pen is not None and self.drag is None:
            self.pen_release(e)
            return
        if e is not None and e.button() == Qt.RightButton and getattr(self, "_ctx", False) and self.drag is None:
            self._ctx = False
            x, y = self._to_canvas(e.position())
            hit = next((b for b in self.visible_boxes() if not b.locked and b.contains(x, y)), None)
            if hit is not None and hit.clip["id"] not in self.selected_ids:
                self._select([hit.clip["id"]], hit.clip["id"])
                self.clipPicked.emit(hit.clip)
            self.contextRequested.emit(e.globalPosition().toPoint(), hit.clip["id"] if hit is not None else None)
            return
        if self.nav_drag is not None:
            ended = e is not None and e.button() == self.nav_drag["button"]
            self.nav_drag = None
            self.setCursor(Qt.CrossCursor if self.box_zoom else Qt.ArrowCursor)
            if ended:                                  # (the middle button let go: the left one still holds what it holds)
                return
        d, self.drag = self.drag, None
        self.wrap.stop(d and d.get("live"))            # (the pointer where the drag ended up)
        if d and d["kind"] in ("pan", "zoomdrag"):
            self.setCursor(Qt.CrossCursor if self.box_zoom else Qt.ArrowCursor)
            if d["kind"] == "pan":
                self.glide.release()
            return
        if d and d["kind"] == "zoombox":
            self._arm_box_zoom(False)
            if d["moved"]:
                rc = d["rect"]
                self.view_rect(rc.left(), rc.right(), rc.top(), rc.bottom(), margin=0)
            self.update()
            return
        if d and d["kind"] == "guide":
            live, self.guide_live = self.guide_live, None
            if d["moved"] and live is not None:
                self.guidesCommitted.emit({"x": live[0], "y": live[1]})
            self.update()
            return
        self.guides = []
        self.mask_guides = []
        live, self.live = self.live, None
        if d and d["kind"] == "marquee":
            ids = {b.clip["id"] for b in d["hits"]} | (self.selected_ids if d["adding"] else set())
            primary = self.selected_id if self.selected_id in ids else next(
                (b.clip["id"] for b in d["hits"]), None)
            if d["moved"] or not d["adding"]:             # (a plain click on nothing selects nothing)
                self._select(ids, primary)
        elif d and d["moved"] and live:
            self._commit(d, live)
        elif d and "deep" in d and (hit := self._pick_at(d["deep"].x(), d["deep"].y(), True)) is not None:
            self._pick(hit)
        self.update()

    def mouseDoubleClickEvent(self, e):
        if self.text_box is not None and e.button() == Qt.LeftButton and self.over_typing(e.position()):
            cur = self.text_box.textCursor()                 # (the word under it)
            cur.select(QTextCursor.WordUnderCursor)
            self.text_box.setTextCursor(cur)
            return
        if not self.interactive:
            self.doubleClicked.emit()
            return
        if self._begins_drawing(e) and not self.may_draw():
            return
        if self.pencil is not None:
            self.pencil_press(e)                         # (a second press of a quick click is still a stroke)
            return
        if self.pen is not None:
            self.pen_double_click(e)
            return
        if e.button() != Qt.LeftButton or not self.view:
            return
        x, y = self._to_canvas(e.position())
        if self.mask_mode:                               # (a text node's frame: its words are typed in as a text clip's)
            self._edit_source_text(QPointF(x, y))
            return
        box, bm, bk = self._in_box(self.selected_box(), QPointF(x, y), self._k())
        if box is not None and not self.multi() and not self.mask_mode and self._has_radius_handles(box):
            key = self._radius_hit(box, bm, bk)
            if key is not None:                           # (a 圓角 handle: its number)
                self.drag = None
                self._ask_radius(box, key, bool(e.modifiers() & Qt.ShiftModifier))
                return
        boxes = [b for b in self.visible_boxes() if not b.locked]
        sel = next((b for b in boxes if b.clip["id"] == self.selected_id and b.contains(x, y)), None)
        hit = sel or self._pick_at(x, y)
        if hit is not None and getattr(hit, "group", False):       # into the group: its clip under the mouse (one level in)
            kid = self.group_kid(x, y)
            if kid is not None:
                self.drag = None
                self.selected_id, self.selected_ids = kid["id"], {kid["id"]}
                self.groupPicked.emit(kid)
                self.update()
            return
        if hit is not None and (hit.clip.get("asset") or {}).get("family") == "path" and not hit.locked:      # a pen path: its nodes
            self.drag = None
            self._select([hit.clip["id"]], hit.clip["id"])
            self.pen_edit(next((b for b in self.visible_boxes() if b.clip["id"] == hit.clip["id"]), hit))
        elif hit is not None and hit.clip["type"] == "text" and not curves.is_animated(hit.clip["text"].get("content")):
            self.drag = None
            self.edit_text(hit)
        elif hit is None:                                # (double click / tap on nothing: the whole picture)
            self.view_fit()

    # -- typing a text clip's words on the canvas -------------------------------------------------
    def _screen_rect(self, box):
        """Where box (a clip's Box, or a text node's MaskGeo) is on the widget (its bounding rectangle)."""
        r = self._rect()
        pts = box.corners() if hasattr(box, "corners") else list(box.xf.map(QPolygonF(
            QRectF(-box.hw, -box.hh, 2 * box.hw, 2 * box.hh))))
        xs = [r.x() + pt.x() / self.W * r.width() for pt in pts]
        ys = [r.y() + pt.y() / self.H * r.height() for pt in pts]
        return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

    def _edit_source_text(self, m):
        """Double-click at canvas point m while a text node's frame is edited: its words open for typing."""
        box = self.selected_box()
        mbox = self.mask_box(box)
        if mbox is None or not self.masking(mbox):
            return
        info = text_node(box.clip, self.mask_group, box.t)
        src = self.mask_of(box.clip)
        if not info or nodegraph.words_given(self._graph_of(box.clip), info[1], nodegraph.TEXT_SOCKET) \
                or curves.is_animated(src.get("content")):
            return                                       # (words a string node or an effect parameter gives are edited there)
        g = MaskGeo(mbox, src)
        if not g.contains(self._in_box(box, m, 1.0)[1]):       # (its frame is in its group's canvas)
            return
        self.drag = None
        self.close_text_box()
        eid, nid = info[0], info[1]
        self.text_box = TextBox(self, box.clip["id"], str(src.get("content", "")), info[3].get("align"))
        self.text_box.source = (eid, nid)
        self.text_box.edited.connect(lambda cid, words: self.sourceTextEdited.emit(cid, eid, nid, words))
        self._open_text_box(box.clip, g)

    def _graph_of(self, clip):
        eid = self.mask_group[6:].partition(":")[0]
        try:
            return edit.holder(clip, "fxmix:" + eid).get("graph")
        except (edit.EditError, KeyError):
            return None

    def edit_text(self, box):
        self.close_text_box()
        self.text_box = TextBox(self, box.clip["id"], box.clip["text"]["content"],
                                curves.value(box.clip["text"].get("align") or "center", box.t))
        self.text_box.edited.connect(lambda cid, words: self.textEdited.emit(cid, words))
        self._open_text_box(box.clip, box)

    def _open_text_box(self, clip, frame):
        """Show self.text_box over frame (the clip's Box, a text node's MaskGeo) and start typing, all of it selected. In the
        picture itself where the words are drawn flat (the box then only takes the keys); a 立體 text keeps the box to be seen."""
        tb = self.text_box
        tb.finished.connect(self.close_text_box)
        if not (tb.source is None and mesh3d.on(clip)):
            tb.go_inline()
            self._policy_before = self.focusPolicy()
            self.setFocusPolicy(Qt.NoFocus)              # (a click in the words must not take the focus from the box)
        self._place_text_box(frame)
        tb.show()
        tb.setFocus()
        tb.selectAll()
        tb.caret.changed.connect(self._typing_moved)
        self._typing_moved()

    def _typing_moved(self):
        if self.text_box is not None and self.text_box.inline:
            self._place_at_caret()
            self.typingChanged.emit()

    # -- the words typed in the picture: where their characters are ----------------------------
    def _words_geo(self):
        """(words as they show, the caret's state, the lines of textlayout.carets, words' frame -> widget) of the words being
        typed in the picture, or None (not shown at this moment)."""
        tb = self.text_box
        if tb is None or not tb.inline or not self.view:
            return None
        words, state = tb.caret.state()
        if tb.source is None:
            box = next((b for b in self.visible_boxes() if b.clip["id"] == tb.clip_id), None)
            if box is None or box.clip["type"] != "text":
                return None
            box = box.moved(dict(box.clip, text=dict(box.clip["text"], content=words)))     # (its size with what is typed)
            spec = textvars.clip_spec(dict(box.clip, text=dict(box.clip["text"], editing=state)), box.t, render.TEXT_FIELDS)
            xf = box.cxf()                               # (a clip inside moved, scaled or turned groups: where it shows)
        else:
            box = self.selected_box()
            mbox = self.mask_box(box) if box is not None else None
            info = text_node(box.clip, self.mask_group, box.t) if mbox is not None else None
            if info is None or (info[0], info[1]) != tb.source:
                return None
            spec = dict(info[3], content=words)
            xf = MaskGeo(mbox, self.mask_of(box.clip)).xf
            if box.pxf is not None:                      # (its frame in its group's canvas: onto the preview's)
                xf = xf * box.pxf
        r = self._rect()
        to_widget = xf * QTransform(r.width() / self.W, 0, 0, r.height() / self.H, r.x(), r.y())
        return words, state, textlayout.carets(spec, self.H), to_widget

    def _place_at_caret(self):
        """The unseen box sits on the caret: the input method opens its list of words there."""
        got = self._words_geo()
        if got is None:
            return
        _words, state, lines, xf = got
        stop = next((s for line in reversed(lines) for s in line if s[0] == state["caret"]), lines[-1][-1])
        a, b = xf.map(QPointF(*stop[1])), xf.map(QPointF(*stop[2]))
        h = round(min(max(math.hypot(b.x() - a.x(), b.y() - a.y()), 8), 200))
        x = min(max(round(min(a.x(), b.x())), 0), max(self.width() - 4, 0))
        y = min(max(round(min(a.y(), b.y())), 0), max(self.height() - h, 0))
        self.text_box.setGeometry(x, y, 4, h)
        QGuiApplication.inputMethod().update(Qt.ImCursorRectangle)

    def over_typing(self, pos):
        """Whether widget point pos is on the words being typed in the picture (a click there moves the caret)."""
        got = self._words_geo()
        if got is None:
            return False
        inv, ok = got[3].inverted()
        if not ok:
            return False
        p = inv.map(QPointF(pos))
        pts = [q for line in got[2] for s in line for q in s[1:]]
        pad = 0.5 * max(math.hypot(s[2][0] - s[1][0], s[2][1] - s[1][1]) for line in got[2] for s in line)
        return min(q[0] for q in pts) - pad <= p.x() <= max(q[0] for q in pts) + pad \
            and min(q[1] for q in pts) - pad <= p.y() <= max(q[1] for q in pts) + pad

    def _index_at(self, pos):
        words, state, lines, xf = self._words_geo()
        p = xf.inverted()[0].map(QPointF(pos))
        mid = lambda s: ((s[1][0] + s[2][0]) / 2, (s[1][1] + s[2][1]) / 2)
        flat = all(len({round(s[1][1], 3) for s in line}) == 1 for line in lines)
        if flat:                                       # the line first, then the place in it
            line = min(lines, key=lambda ln: abs(mid(ln[0])[1] - p.y()))
            index = min(line, key=lambda s: abs(mid(s)[0] - p.x()))[0]
        else:                                          # (words on a path)
            index = min((s for line in lines for s in line), key=lambda s: math.hypot(mid(s)[0] - p.x(), mid(s)[1] - p.y()))[0]
        first, last = state["compose"]
        return index - max(0, min(index, last) - first)      # (places in toPlainText: without what is being composed)

    def _caret_to(self, index, keep):
        tb = self.text_box
        cur = tb.textCursor()
        cur.setPosition(typecaret.to_position(tb.toPlainText(), index), QTextCursor.KeepAnchor if keep else QTextCursor.MoveAnchor)
        tb.setTextCursor(cur)

    def type_key(self, key, keep):
        """↑ ↓ Home End in the words typed in the picture: by its lines as they are drawn (the box wraps none of them)."""
        got = self._words_geo()
        if got is None:
            return False
        _words, state, lines, _xf = got
        at = next((n for n in range(len(lines) - 1, -1, -1) if any(s[0] == state["caret"] for s in lines[n])), len(lines) - 1)
        if key in (Qt.Key_Home, Qt.Key_End):
            index = lines[at][0 if key == Qt.Key_Home else -1][0]
        else:
            n = at + (-1 if key == Qt.Key_Up else 1)
            x = next((s[1][0] for s in lines[at] if s[0] == state["caret"]), 0.0)
            if 0 <= n < len(lines):
                index = min(lines[n], key=lambda s: abs(s[1][0] - x))[0]
            else:
                index = lines[at][0 if key == Qt.Key_Up else -1][0]
        self._caret_to(index, keep)
        return True

    def _type_press(self, e):
        """A press on the words being typed. True: it was one."""
        if self.text_box is None or not self.text_box.inline or not self.over_typing(e.position()):
            return False
        QGuiApplication.inputMethod().commit()
        if e.button() == Qt.LeftButton:
            self.type_drag = True
            self._caret_to(self._index_at(e.position()), bool(e.modifiers() & Qt.ShiftModifier))
        elif e.button() == Qt.RightButton:
            menu = self.text_box.createStandardContextMenu()
            menu.exec(e.globalPosition().toPoint())
            menu.deleteLater()
        else:
            return False
        return True

    def _place_text_box(self, box):
        if self.text_box.inline:
            self._place_at_caret()
            return
        sr = self._screen_rect(box)
        w = min(max(sr.width() + 24, 220), self.width() - 8)
        h = min(max(sr.height() + 16, 70), self.height() - 8)
        side = {"center": sr.center().x() - w / 2, "right": sr.right() + 12 - w}
        x = min(max(side.get(self.text_box.align, sr.left() - 12), 4), self.width() - w - 4)   # (grows away from the aligned side)
        y = min(max(sr.center().y() - h / 2, 4), self.height() - h - 4)
        self.text_box.setGeometry(round(x), round(y), round(w), round(h))

    def close_text_box(self):
        tb, self.text_box = self.text_box, None
        if tb is not None:
            tb.flush()
            tb.hide()
            tb.deleteLater()
            self.type_drag = False
            if tb.inline:
                self.setFocusPolicy(self._policy_before)
                self.unsetCursor()
                self.typingChanged.emit()


class TextBox(QPlainTextEdit):
    """The words of a text clip typed in on the preview. Changes go out a moment after typing
    stops (and when it closes). Esc finishes it keeping the words, as Ctrl+Enter does (Esc leaves what is being done and
    keeps what was made; Ctrl+Z takes the words back), and so does a click anywhere else in the program (the click still
    does what it does there):
    the preview itself, among others, never takes the focus away, so losing it is not enough."""
    edited = Signal(str, str)                   # clip id, words
    finished = Signal()

    ALIGN = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight, "justify": Qt.AlignJustify}

    def __init__(self, parent, clip_id, words, align=None):
        super().__init__(parent)
        self.align = align if align in self.ALIGN else "center"      # (the text's 對齊; textlayout's default)
        option = self.document().defaultTextOption()
        option.setAlignment(self.ALIGN[self.align])                  # (Qt justifies wrapped lines only)
        self.document().setDefaultTextOption(option)
        self.clip_id, self.original, self.sent = clip_id, words, words
        self.source = None                      # (effect id, node id) when it types a text node's words
        self.inline = False                     # not seen: the words, caret and selection show in the picture (go_inline)
        self.setPlainText(words)
        self.setToolTip(tr("Ctrl+Enter、Esc 或點別的地方完成（Ctrl+Z 復原）"))
        self.setStyleSheet("QPlainTextEdit { background: rgba(20, 20, 24, 225); color: #ffffff;"
                           " border: 2px solid #4da3ff; border-radius: 0; font-size: 15px; }")
        self.timer = QTimer(self, singleShot=True, interval=300)
        self.timer.timeout.connect(self.flush)
        self.textChanged.connect(self.timer.start)
        self.done = False
        self.watch = ClickOutside(self)
        self.finished.connect(self._finish)
        self.caret = typecaret.Caret(self)

    def go_inline(self):
        """Only the keys and the input method stay: nothing of the box is drawn, and the mouse goes to the preview under it."""
        self.inline = True
        fader = self.property("kcField")                    # (the theme's outline round a field, motion.FieldFader: none here,
        if isinstance(fader, motion.FieldFader):            #  it showed as a little box on the caret)
            fader.frame.hide()
        else:
            self.setProperty("kcField", False)              # (not given one later either)
        self.setToolTip("")
        self.setFrameShape(QFrame.NoFrame)
        self.setStyleSheet("QPlainTextEdit { background: transparent; color: transparent; border: none; padding: 0; }")
        self.viewport().setAutoFillBackground(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.viewport().setAttribute(Qt.WA_TransparentForMouseEvents)

    def keeps_click(self, obj, e):
        """Whether a press on obj leaves the typing going on: one on the words in the picture."""
        return self.inline and obj is self.parentWidget() and obj.over_typing(e.position())

    def paintEvent(self, e):
        if not self.inline:
            super().paintEvent(e)

    def inputMethodQuery(self, query, *a):
        if self.inline and query == Qt.ImCursorRectangle:
            return QRectF(0, 0, 1, self.height())
        return super().inputMethodQuery(query, *a)

    def _finish(self):
        if not self.done:
            self.done = True
            self.watch.stop()

    def flush(self):
        self.timer.stop()
        words = self.toPlainText()
        if words != self.sent:
            self.sent = words
            self.edited.emit(self.clip_id, words)

    def event(self, e):
        if e.type() == QEvent.ShortcutOverride and e.key() in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter):
            e.accept()                          # these belong to the box, not the window's shortcuts
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.finished.emit()
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter) and e.modifiers() & Qt.ControlModifier:
            self.finished.emit()
        elif self.inline and e.key() in (Qt.Key_Up, Qt.Key_Down, Qt.Key_Home, Qt.Key_End) \
                and not e.modifiers() & (Qt.ControlModifier | Qt.AltModifier) \
                and self.parentWidget().type_key(e.key(), bool(e.modifiers() & Qt.ShiftModifier)):
            pass
        else:
            super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        if e.reason() != Qt.PopupFocusReason and not self.done:   # (not for its own right-click menu)
            self.finished.emit()


class ClickOutside(QObject):
    """Watches every mouse press in the program while a TextBox is open: one outside it (and
    outside a popup, such as its own right-click menu) finishes it."""

    def __init__(self, box):
        super().__init__(box)
        self.box = box
        QApplication.instance().installEventFilter(self)

    def stop(self):
        QApplication.instance().removeEventFilter(self)

    def eventFilter(self, obj, e):
        if (e.type() == QEvent.MouseButtonPress and isinstance(obj, QWidget) and not self.box.done
                and obj is not self.box and not self.box.isAncestorOf(obj)
                and obj.window().windowType() != Qt.Popup and not self.box.keeps_click(obj, e)):
            self.box.finished.emit()
        return False


class RoundButton(QAbstractButton):
    """An icon over the picture: nothing round it till the mouse is on it, then a faint disc (the style's buttons have a
    frame and a ground of their own)."""

    def __init__(self, name, icon_px, side, parent=None):
        super().__init__(parent)
        self.setIcon(icons.icon(name))
        self.setIconSize(QSize(icon_px, icon_px))
        self.setFixedSize(side, side)
        self.setFocusPolicy(Qt.NoFocus)         # (the keys stay the fullscreen preview's)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)          # (painted again as the mouse comes and goes)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.isDown() or self.underMouse():
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 70 if self.isDown() else 40))
            p.drawEllipse(self.rect())
        size = self.iconSize()
        self.icon().paint(p, QRect((self.width() - size.width()) // 2, (self.height() - size.height()) // 2,
                                   size.width(), size.height()))


class SeekBar(QWidget):
    """The track of the fullscreen preview's controls: where the playhead is in the length, click or drag to seek."""
    seekRequested = Signal(int)                 # frame
    HEIGHT = 20
    KNOB = 7                                    # its radius; the track stops that far short of the ends, so the knob stays inside

    def __init__(self, parent=None):
        super().__init__(parent)
        self.at, self.length = 0, 1
        self.dragging = self.hover = False
        self.setFixedHeight(self.HEIGHT)
        self.setCursor(Qt.PointingHandCursor)

    def set_position(self, pos, length):
        if (pos, length) != (self.at, self.length):
            self.at, self.length = pos, max(1, length)
            self.update()

    def _track(self):
        h = 6 if self.hover or self.dragging else 4
        return QRectF(self.KNOB, (self.height() - h) / 2, max(1, self.width() - 2 * self.KNOB), h)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        tr = self._track()
        r = tr.height() / 2
        x = tr.x() + tr.width() * min(1.0, max(0.0, self.at / max(1, self.length - 1)))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 70))
        p.drawRoundedRect(tr, r, r)
        p.setBrush(QColor("#ffffff"))
        p.drawRoundedRect(QRectF(tr.x(), tr.y(), x - tr.x(), tr.height()), r, r)
        knob = self.KNOB if self.hover or self.dragging else self.KNOB - 1
        p.drawEllipse(QPointF(x, tr.center().y()), knob, knob)

    def _seek(self, x):
        tr = self._track()
        frac = min(1.0, max(0.0, (x - tr.x()) / tr.width()))
        self.seekRequested.emit(round(frac * (self.length - 1)))

    def enterEvent(self, e):
        self.hover = True
        self.update()

    def leaveEvent(self, e):
        self.hover = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.dragging = True
            self._seek(e.position().x())

    def mouseMoveEvent(self, e):
        if self.dragging:
            self._seek(e.position().x())

    def mouseReleaseEvent(self, e):
        self.dragging = False
        self.update()


class FullscreenControls(QWidget):
    """Along the bottom of the fullscreen preview, over a shade: the track, and under it the time / length on the left, the
    transport in the middle and the way out on the right."""
    seekRequested = Signal(int)                 # frame
    jumpRequested = Signal(int)                 # frame: the start / end buttons
    step = Signal(int)
    togglePlay = Signal()
    leaveRequested = Signal()
    HEIGHT = 108
    SIDE = 24                                   # the margin left and right
    BUTTON = 40

    def __init__(self, parent=None):
        super().__init__(parent)
        self.at, self.length, self.fps = 0, 1, 60.0
        self.clock = lambda frame, fps: timecode(frame / fps * US, fps)     # how a time reads (the window gives its timebase's)
        self.setFixedHeight(self.HEIGHT)
        self.setStyleSheet("background: transparent;")
        self.track = SeekBar(self)
        self.track.seekRequested.connect(self.seekRequested)
        self.start_btn = self._button("start", tr("到開頭（Home）"), lambda: self.jumpRequested.emit(0))
        self.prev_btn = self._button("prev", tr("上一幀（←）"), lambda: self.step.emit(-1))
        self.play_btn = self._button("play", tr("播放 / 暫停（空白鍵）"), self.togglePlay.emit, 26)
        self.next_btn = self._button("next", tr("下一幀（→）"), lambda: self.step.emit(1))
        self.end_btn = self._button("end", tr("到結尾（End）"), lambda: self.jumpRequested.emit(self.length - 1))
        self.leave_btn = self._button("leave_fullscreen", tr("離開全螢幕（Esc）"), self.leaveRequested.emit)

    def _button(self, name, tip, fn, size=20):
        b = RoundButton(name, size, self.BUTTON, self)
        b.setToolTip(tip)
        b.clicked.connect(fn)
        return b

    def set_position(self, pos, length, fps):
        if (pos, length, fps) != (self.at, self.length, self.fps):
            self.at, self.length, self.fps = pos, max(1, length), fps
            self.track.set_position(self.at, self.length)
            self.update()

    def set_playing(self, playing):
        self.play_btn.setIcon(icons.icon("pause" if playing else "play"))
        self.play_btn.update()

    def time_text(self):
        return f"{self.clock(self.at, self.fps)}  /  {self.clock(self.length, self.fps)}"

    def resizeEvent(self, e):
        w = self.width()
        self.track.setGeometry(self.SIDE - SeekBar.KNOB, 34, max(1, w - 2 * (self.SIDE - SeekBar.KNOB)), SeekBar.HEIGHT)
        y = self.height() - self.BUTTON - 10
        row = (self.start_btn, self.prev_btn, self.play_btn, self.next_btn, self.end_btn)
        x = (w - len(row) * self.BUTTON - (len(row) - 1) * 8) // 2
        for b in row:
            b.move(x, y)
            x += self.BUTTON + 8
        self.leave_btn.move(w - self.SIDE - self.BUTTON + 10, y)

    def paintEvent(self, _):
        p = QPainter(self)
        shade = QLinearGradient(0, 0, 0, self.height())
        shade.setColorAt(0, QColor(0, 0, 0, 0))
        shade.setColorAt(0.45, QColor(0, 0, 0, 150))
        shade.setColorAt(1, QColor(0, 0, 0, 215))
        p.fillRect(self.rect(), shade)
        f = p.font()
        f.setPixelSize(14)
        p.setFont(f)
        p.setPen(QColor("#ffffff"))
        y = self.height() - self.BUTTON - 10
        room = self.start_btn.x() - self.SIDE - 8
        p.drawText(QRectF(self.SIDE, y, max(0, room), self.BUTTON), Qt.AlignLeft | Qt.AlignVCenter, self.time_text())


class FullscreenPreview(QWidget):
    """Frameless fullscreen copy of the preview with its controls along the bottom (FullscreenControls: they show
    when the mouse moves and hide after a moment). Esc / double-click closes, Space plays."""
    closed = Signal()
    togglePlay = Signal()
    step = Signal(int)
    seekRequested = Signal(int)                 # frame, from the controls

    def __init__(self, cover=None):
        """cover: a window to cover, as a widget of its own - where a second window of the program is a poor thing (Android's: closing
        it while the video plays ended the program); None: a window of its own, set fullscreen."""
        if cover is None:
            super().__init__(None, Qt.Window | Qt.FramelessWindowHint)
        else:
            super().__init__(cover)
            cover.installEventFilter(self)
        self.cover = cover
        self.setStyleSheet("background: black;")
        self.canvas = Preview(self, interactive=False)
        self.canvas.doubleClicked.connect(self.close)
        self.canvas.setMouseTracking(True)
        self.canvas.installEventFilter(self)
        self.bar = FullscreenControls(self)
        self.bar.seekRequested.connect(self.seekRequested)
        self.bar.jumpRequested.connect(self.seekRequested)
        self.bar.step.connect(self.step)
        self.bar.togglePlay.connect(self.togglePlay)
        self.bar.leaveRequested.connect(self.close)
        self.hide_timer = QTimer(self, singleShot=True, interval=2500)
        self.hide_timer.timeout.connect(self._hide_bar)
        self.setMouseTracking(True)

    def set_position(self, pos, length, fps):
        self.bar.set_position(pos, length, fps)

    def set_playing(self, playing):
        self.bar.set_playing(playing)

    def eventFilter(self, obj, e):
        if e.type() == QEvent.MouseMove:
            self._show_bar()
        elif obj is self.cover and e.type() == QEvent.Resize:
            self.setGeometry(self.cover.rect())                  # (it goes on covering the window)
        return False

    def present(self):
        """Show it over the whole screen (or over the window it covers)."""
        if self.cover is None:
            self.showFullScreen()
            return
        self.setGeometry(self.cover.rect())
        self.show()
        self.raise_()
        self.setFocus()

    def _show_bar(self):
        self.bar.show()
        self.bar.raise_()
        self.unsetCursor()
        self.hide_timer.start()

    def _hide_bar(self):
        if self.bar.track.dragging or self.bar.underMouse():
            self.hide_timer.start()
            return
        self.bar.hide()
        self.setCursor(Qt.BlankCursor)

    def showEvent(self, e):
        super().showEvent(e)
        self._show_bar()

    def resizeEvent(self, e):
        self.canvas.setGeometry(self.rect())
        self.bar.setGeometry(0, self.height() - FullscreenControls.HEIGHT, self.width(), FullscreenControls.HEIGHT)

    def keyPressEvent(self, e):
        k, mods = e.key(), e.modifiers()
        hit = lambda cid: shortcuts.matches(cid, k, mods)             # noqa: E731  (the main window's keys: 快速鍵)
        if k == Qt.Key_Escape or hit("play.fullscreen"):
            self.close()
        elif hit("play.toggle"):
            self.togglePlay.emit()
        elif hit("play.back") or hit("play.forward"):
            self.step.emit(-1 if hit("play.back") else 1)
        elif hit("play.start") or hit("play.end"):
            self.seekRequested.emit(0 if hit("play.start") else self.bar.length - 1)
        self._show_bar()

    def closeEvent(self, e):
        self.hide_timer.stop()
        self.closed.emit()
        super().closeEvent(e)


def _ordered(values):
    """values (snap targets) with them sorted, for _best_ordered / _near_ordered: (values, sorted values, their places in values)."""
    order = sorted((i for i in range(len(values)) if values[i] == values[i]), key=values.__getitem__)    # (NaN meets nothing)
    return values, [values[i] for i in order], order


def _near_ordered(ordered, pos, tol):
    """The values of ordered (_ordered) within tol of pos, in the order they have in values (what a pass over all of them
    would meet first, first)."""
    _values, vals, order = ordered
    lo, hi = bisect.bisect_left(vals, pos - tol), bisect.bisect_right(vals, pos + tol)
    return [vals[j] for j in sorted(range(lo, hi), key=order.__getitem__)]


def _best_ordered(cands, ordered, tol):
    """Preview._best(cands, values, tol) of ordered = _ordered(values), looking only at the values near each candidate."""
    hit = None
    for v in cands:
        for g in _near_ordered(ordered, v, tol):
            if abs(v - g) < tol and (hit is None or abs(g - v) < abs(hit[0])):
                hit = (g - v, g)
    return hit


def _mark(spec):
    """A QColor of a MARKS entry: #rrggbb or #rrggbbaa (alpha last, as CSS writes it)."""
    if isinstance(spec, str) and len(spec) == 9:
        c = QColor(spec[:7])
        c.setAlpha(int(spec[7:], 16))
        return c
    return QColor(spec)
