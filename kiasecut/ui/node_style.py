"""Node editor: the look and the numbers (sizes, colours, socket types, what the colour of a node is) (split from node_editor.py)."""
import glob
import os
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor

from .. import fx, nodegraph as ng, shortcuts
from .. import theme
from ..nodegraph.kinds import SOCKET_COLORS      # noqa: F401  (core: the help draws the same dots, wiki.py)

ZOOM_MIN, ZOOM_MAX = 0.05, 3.0                       # the node graph's zoom (set_view_state and 全部顯示 reach down to the same)

WIDTH, HEAD, ROW, PAD = 210.0, 24.0, 22.0, 6.0
SCENE_EXTENT = QRectF(-100000, -100000, 200000, 200000)         # the scene's extent: the view pans freely inside it
GL_VIEW = os.environ.get("KIASECUT_NODE_GL", "1") != "0"      # the graph is drawn on the GPU (a QOpenGLWidget viewport); 設定 turns it off (main_window sets this)
UNBOUNDED = 1e6                                            # (a number with no limit still stays finite)
RAMP_INTERP = (2, 0, 4, 1, 3)                              # (a Color Ramp's 插值 choices as the shader's numbers: linear, ease, constant, cardinal, b-spline)
MIN_WIDTH, EDGE = 140.0, 7.0                              # (narrowest node; the strip of its right edge that widens it)
SOCKET_R = 5.5
GRID = 20.0                                                # (Blender's NODE_GRID_STEP_SIZE: what a dragged node snaps to)
HIT_R = 9.0
FAR = 0.15                                                 # (a node drawn smaller than this (zoom) is only a box: no rows, no text - a row is then 3 px tall)
SNAP_R = 28.0                                              # (a dragged link this near (screen px) to a socket it can go into jumps onto it)
LINK_W = 5.0                                               # (the width of a placed link)
DRAG_W = 7.0                                               # (and of one being dragged)
WRONG = "#e5484d"                                          # (a link or a node that is wrong: Blender's red - its outline, its head)
WRONG_FONT_PX = 11                                         # (the reason, written at the middle of a wrong link)
LINK_BORDER = 1.5                                          # (the dark edge round a link, each side: it shows on any colour behind it)
THUMB_H = 54.0                                 # the height of a node's thumbnail (縮圖)
PLOT_H = {"curve": 190.0, "gradient": 96.0}          # the height of a curve / gradient parameter in a node (a curve is edited right there: its plot and buttons)
LABEL_W = 0.42                                  # the part of a row the label takes; the field gets the rest
HEADS = {ng.SOUND_SOURCE: "#8f3f5a", ng.SOUND_LEVEL: "#8f3f5a", ng.LFO: "#a8473f", ng.STRING: "#a8473f", ng.FONT: "#a8473f", ng.INPUT: "#a8473f", ng.OUTPUT: "#a8473f", ng.VIEWER: "#a8473f", ng.SOURCE: "#3f8a5a", ng.PARAMS: "#8a6f3f", ng.GROUP: "#3f7f78",
         "groupin": "#7a5f3f", "groupout": "#7a5f3f"}
MAX_LINES = 12                                  # (as many lines of a string as its box can be dragged to show; the rest are in the edit box)
GRIP = 12.0                                     # (the corner of a words box that drags it taller)
GHOST_ITEM = "\0newitem"                       # the empty input of a Menu Switch: drag a link into it to make an option
GHOST_IN = "\0newsocket"                       # the empty input of a 群組輸出: drag a link into it to make a group output
PORT_IN, PORT_OUT = "\0gin", "\0gout"            # the ids of the 群組輸入 / 群組輸出 boxes drawn inside a group
CATEGORY_COLORS = ("#3f6fa8", "#7a55a8", "#a8843f", "#3f8f9a", "#a8553f", "#5f8f3f", "#8f3f78")
LINK_COLOR = "#b3b3b3"                           # (a link with no types to colour it)
# the interface's greys (Color(n) is white times n): the canvas under everything, a node's body, its head, a field and its outline
CANVAS = "#080808"
GLIDE_SCALE = 0.5                                # how far the view goes on after a middle-button drag or two fingers (half of the other views')
NODE_BODY = "#1a1a1a"
NODE_HEAD = "#262626"                            # (Color(.15): a reroute's body; a node's head is filled with its own colour)
FIELD_BG = "#0a0a0a"
FIELD_LINE = "#4d4d4d"                           # a field's outline, Color(.3) ...
FIELD_HOT = "#808080"                            # ... and under the mouse, Color(.5)
LABEL = "#ffffff"
INK = "#ffffff"                                  # what a field shows
DASH = "#808080"                                 # an unlinked (ghost) socket
SELECT = "#ffffff"                               # the outline of what is selected


def type_color(t):
    """The colour of a socket that holds a value of parameter type t."""
    return SOCKET_COLORS.get("vector" if t in ("vec2", "vec3") else
                             t if t in ("float", "int", "bool", "color", "menu", "vector", "image", "string", "font", "sound", "list") else "other")


GHOST = "\0ghost"                              # the empty socket of a 參數輸入 node: drag out of it to make a parameter


def node_refs():
    """Refs of the filters made for graphs (filters/nodes/*.glsl)."""
    refs = sorted("builtin:nodes/" + os.path.splitext(os.path.basename(p))[0]
                  for p in glob.glob(os.path.join(fx.PKG, "nodes", "*.glsl")))
    return [r for r in refs if r != ng.PICTURE]                  # (the picture node is what source nodes are drawn with)


NODE_HEADS = {"輸入": "#a8473f", "色彩": "#8a8a3f", "向量": "#5a5aa8", "轉換器": "#3f6fa8", "變換": "#3f8f9a", "效果": "#6c696f", "紋理": "#b3702f"}   # the tool nodes, as Blender colours them


def is_tool(ref):
    return ref.startswith("builtin:nodes/")


def head_colour(node):
    if node["type"] in HEADS:
        return QColor(HEADS[node["type"]])
    cat = fx.get(node["ref"]).category or ""
    if is_tool(node["ref"]):
        return QColor(NODE_HEADS.get(cat, "#3f6fa8"))
    return QColor(CATEGORY_COLORS[sum(map(ord, cat)) % len(CATEGORY_COLORS)])


def number_text(p, v):
    if p.type == "int":
        return str(int(round(float(v))))
    return f"{float(v):.3f}".rstrip("0").rstrip(".") if abs(float(v)) < 1000 else f"{float(v):.1f}"


NODE_KEYS = tuple(c.id for c in shortcuts.COMMANDS if c.scope == "node")      # the keys of the view (快速鍵)

theme.bind(__name__, CANVAS="ne_canvas", NODE_BODY="ne_body", NODE_HEAD="ne_head", FIELD_BG="ne_field", LINK_COLOR="ne_link",
           FIELD_LINE="groove", FIELD_HOT="handle", LABEL="text", INK="text", DASH="handle", SELECT="text")
