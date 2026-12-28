"""Built-in assets (內建素材): solid colours, gradients and basic shapes, made as SVG pictures.

A clip made from one is a picture clip that also holds its parameters:

clip["asset"] = {key, family, w, h, color, ...}   key: the preset it came from; family: what
                is drawn (solid, gradient, rect, ellipse, polygon, star, heart, arrow,
                parallelogram, line, grid, corners); w, h: its size in canvas pixels; the rest
                depends on the family (FIELDS).
                Every field is a parameter like a clip's position: a value or a curve dict
                with keyframes (curves.py). Colours are [r, g, b, a] (0 - 1), so their
                keyframes blend; choices and switches (gtype, fill, stroke_align...) hold until
                the next keyframe.

Shapes have a fill (fill: on / off, in color) and an outline (stroke_on, in stroke_color,
stroke px wide - 0 draws none; stroke_dash...: dashes.py) that can be on together. Each is painted with fill_type /
stroke_type: a plain colour, a gradient (to fill_color2 / stroke_color2, or along *_stops; linear at fill_angle, radial,
angular or diamond; across the shape's w x h box - or along a shape of its own, fill_ggeo / stroke_ggeo: gradient_geo) or a picture (fill_image / stroke_image: a file,
covering the box) or one of Blender's textures (textures.py, in the two colours, at *_scale and
moved by *_seed and *_z, a third direction the 3D patterns change smoothly along). stroke_align puts the outline inside
the shape's edge, on it or outside it; join shapes its corners (miter, round, bevel). An
ellipse can be an arc (arc_start °, clockwise from 3 o'clock; arc_sweep % of the full turn, < 0: anticlockwise)
with a hole (ratio: the inner radius, % of the outer), as in Lunacy; a parallelogram leans
by skew °; a rectangle's and a star's corners are rounded by radius px (a star's inner ones
curve inwards). 角框 (corners) is only the corners of its box: from each corner that is on a
bar of gline px runs armx px along the top / bottom edge and one army px along the side. An outline outside or on the edge reaches past the w x h frame (overflow()): the
SVG is drawn that much larger, around the same centre. Older projects had outline (filled or
outline only): normalize() turns it into fill / stroke_on.

Unlike other pictures, which are fitted into the canvas, an asset clip is drawn at its own
size (project.picture_size), so 寬 / 高 are canvas pixels and corners or outlines keep their
thickness when it is resized. The renderers draw it from its parameters at each moment
(at(), svg()); the SVG written into the project's Media/.內建素材 folder (hidden from the
media library) when the clip is made only gives it a file, as every picture clip has.

Media/.內建素材 is a cache: all in it is the program's own and is made again when it is gone
(restore_project()). What cannot be made again, imported models, is kept in Media/.模型.

The 內建素材 tab names a preset on its drag data as "asset:<key>:<colour 1>:<colour 2>":
presets carry their own colours, the 自訂 ones and every shape take the tab's two colours.
"""
import hashlib
import marshal
import math
import os
import re
import shutil
import struct
import zlib

from . import curves, dashes, fx, textures
from .i18n import tr

FOLDER = ".內建素材"
MODEL_FOLDER = ".模型"                      # imported models (.kmodel); older projects have them in FOLDER/models
VIZ_NAME = "audio-visualizer.png"
PREFIX = "asset:"
TEST_PREFIX = "test:"                      # 測試用圖片: drawn by hand (images/hq/*.png), ordinary picture clips once placed
TEST_PICTURES = ("example-filter", "example-wiki-scene", "example-wiki-scene2",     # (shown by these names, as the user has them)
                 "example-wiki-badge", "example-wiki-mask", "image-not-found")
TEST_SIZE = (3200, 1800)
TEST_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "images", "hq")
NODE_CATS = ("shape", "solid", "gradient")     # what a node effect's shape node can be (dragged into the node editor: 基礎物件 > 內建)
CATEGORIES = [("solid", "純色"), ("gradient", "漸變色"), ("shape", "基礎形狀"), ("empty", "空物體"), ("particle", "粒子")]
DEFAULT_COLORS = ("#ffffff", "#000000")
SHAPE_PX = 400                             # a new shape's size on a 1080-high canvas

PAINT_TYPES = (("純色", "solid"), ("漸變", "gradient"), ("圖片", "image"), ("Blender 棋盤格", "checker"),
               ("Blender 磚塊", "brick"), ("Blender 噪點", "noise"), ("Blender Voronoi", "voronoi"),
               ("Blender 波浪", "wave"), ("Blender Magic", "magic"))
GRADIENT_TYPES = (("線性", "linear"), ("放射", "radial"), ("角度", "angular"), ("菱形", "diamond"))
RASTER_GRADIENTS = ("angular", "diamond")  # (SVG has neither: drawn as a picture - gradient_rgba)

# field: label, kind, min, max, step, decimals (min / max: the soft limits a drag keeps to)
FIELD_INFO = {
    "w": ("寬", "number", 0, 16384, 1, 0),
    "h": ("高", "number", 0, 16384, 1, 0),
    "color": ("顏色", "color"),
    "color2": ("顏色 2", "color"),
    "gtype": ("漸變類型", "choice", GRADIENT_TYPES),
    "stops": ("漸變色", "stops"),
    "fill_stops": ("填充漸變色", "stops"),
    "stroke_stops": ("外框漸變色", "stops"),
    "angle": ("角度 °", "number", -360, 360, 1, 0),
    "radius": ("圓角", "number", 0, 8192, 1, 0),
    "sides": ("邊數", "number", 3, 24, 1, 0),
    "points": ("角數", "number", 3, 24, 1, 0),
    "inner": ("內徑 %", "number", 5, 95, 1, 0),
    "arc_start": ("開始 °", "number", -360, 360, 1, 0),
    "arc_sweep": ("弧掃 %", "number", -100, 100, 1, 1),
    "ratio": ("比例 %", "number", 0, 100, 1, 1),
    "fade": ("邊緣淡出 %", "number", 0, 100, 1, 0),
    "skew": ("斜度 °", "number", -80, 80, 1, 0),
    "gcols": ("欄數", "number", 1, 100, 1, 0),
    "grows": ("列數", "number", 1, 100, 1, 0),
    "gratio": ("格子比例 寬/高（0＝填滿）", "number", 0, 10, 0.05, 2),
    "gline": ("線寬 px", "number", 0.5, 200, 0.5, 1),
    "gleft": ("左外框", "toggle"),
    "gright": ("右外框", "toggle"),
    "gtop": ("上外框", "toggle"),
    "gbottom": ("下外框", "toggle"),
    "armx": ("橫邊長 px", "number", 0, 2000, 1, 0),
    "army": ("直邊長 px", "number", 0, 2000, 1, 0),
    "ctl": ("左上角", "toggle"),
    "ctr": ("右上角", "toggle"),
    "cbl": ("左下角", "toggle"),
    "cbr": ("右下角", "toggle"),
    "fill": ("填充", "toggle"),
    "fill_type": ("填充類型", "choice", PAINT_TYPES),
    "fill_color2": ("填充顏色 2", "color"),
    "fill_gtype": ("填充漸變", "choice", GRADIENT_TYPES),
    "fill_angle": ("填充漸變角度 °", "number", -360, 360, 1, 0),
    "fill_ggeo": ("填充漸變形狀", "geo"),
    "fill_image": ("填充圖片", "image"),
    "fill_scale": ("填充材質比例", "number", 0.1, 100, 0.1, 2),
    "fill_seed": ("填充材質位置", "number", -1000, 1000, 0.1, 2),
    "fill_z": ("填充材質 Z", "number", -1000, 1000, 0.05, 2),
    "stroke_on": ("外框", "toggle"),
    "stroke_type": ("外框類型", "choice", PAINT_TYPES),
    "stroke_color": ("外框顏色", "color"),
    "stroke_color2": ("外框顏色 2", "color"),
    "stroke_gtype": ("外框漸變", "choice", GRADIENT_TYPES),
    "stroke_angle": ("外框漸變角度 °", "number", -360, 360, 1, 0),
    "stroke_ggeo": ("外框漸變形狀", "geo"),
    "stroke_image": ("外框圖片", "image"),
    "stroke_scale": ("外框材質比例", "number", 0.1, 100, 0.1, 2),
    "stroke_seed": ("外框材質位置", "number", -1000, 1000, 0.1, 2),
    "stroke_z": ("外框材質 Z", "number", -1000, 1000, 0.05, 2),
    "stroke": ("外框粗細", "number", 0, 2000, 1, 0),
    "paths": ("路徑", "path"),                  # (the pen tool's paths: not a field to edit by number)
    "stroke_align": ("外框位置", "choice", (("內側", "inside"), ("居中", "center"), ("外側", "outside"))),
    "stroke_dash": ("外框線型", "choice", dashes.STYLES),
    "stroke_dash_len": ("虛線長度", "number", 0, 200, 1, 1),
    "stroke_dash_gap": ("虛線間隔", "number", 0, 200, 1, 1),
    "stroke_dash_offset": ("虛線偏移", "number", -500, 500, 1, 1),
    "stroke_cap": ("虛線端點", "choice", dashes.CAPS),
    "join": ("轉角", "choice", (("直角", "miter"), ("圓角", "round"), ("倒角", "bevel"))),
    "stroke_line_cap": ("線條端點", "choice", dashes.LINE_CAPS),
    "stroke_start": ("起點端點", "choice", dashes.MARKERS),
    "stroke_start_size": ("起點端點大小 %", "number", 10, 1000, 5, 0),
    "stroke_end": ("終點端點", "choice", dashes.MARKERS),
    "stroke_end_size": ("終點端點大小 %", "number", 10, 1000, 5, 0),
}
# the hard limits of numbers (typing or Alt-dragging reaches them; None: unlimited), when not
# the soft ones; clean() keeps values inside them
HARD = {"w": (0, 65536), "h": (0, 65536), "angle": (None, None), "radius": (0, None),
        "sides": (3, 100), "points": (3, 100), "inner": (1, 99), "stroke": (0, None),
        "arc_start": (None, None), "skew": (-89, 89), "gcols": (1, 500), "grows": (1, 500),
        "gratio": (0, 100), "gline": (0.1, None), "armx": (0, None), "army": (0, None), "fill_scale": (0.01, 1000), "stroke_scale": (0.01, 1000),
        "stroke_dash_len": (0, None), "stroke_start_size": (1, None), "stroke_end_size": (1, None), "stroke_dash_gap": (0, None), "stroke_dash_offset": (None, None),
        "fill_seed": (None, None), "stroke_seed": (None, None), "fill_z": (None, None), "stroke_z": (None, None)}


def hard_range(f):
    """(lo, hi) a number field can be typed to; None: no limit."""
    info = FIELD_INFO[f]
    return HARD.get(f, (info[2], info[3]))


FILL_PAINT = ("fill_type", "fill_color2", "fill_stops", "fill_gtype", "fill_angle", "fill_ggeo", "fill_image", "fill_scale", "fill_seed", "fill_z")    # (beside color)
STROKE = ("fade", "fill", "stroke_on", "stroke_type", "stroke_color", "stroke_color2", "stroke_stops", "stroke_gtype", "stroke_angle",
          "stroke_ggeo", "stroke_image", "stroke_scale", "stroke_seed", "stroke_z", "stroke", "stroke_align",
          "stroke_dash", "stroke_dash_len", "stroke_dash_gap", "stroke_dash_offset", "stroke_cap", "join") + FILL_PAINT
MARKER_FIELDS = ("stroke_line_cap", "stroke_start", "stroke_start_size", "stroke_end", "stroke_end_size")      # (a pen path's 箭頭端點: on the ends of its open parts)
FIELDS = {                                 # what each family has besides w, h and color
    "solid": (),
    "gradient": ("color2", "gtype", "angle", "stops"),
    "rect": ("radius",) + STROKE,
    "ellipse": ("arc_start", "arc_sweep", "ratio") + STROKE,
    "polygon": ("sides",) + STROKE,
    "star": ("points", "inner", "radius") + STROKE,
    "heart": STROKE,
    "arrow": STROKE,
    "parallelogram": ("skew",) + STROKE,
    "line": (),
    "path": ("paths",) + STROKE + MARKER_FIELDS,
    "empty": (),
    "grid": ("gcols", "grows", "gratio", "gline", "gleft", "gright", "gtop", "gbottom", "fade"),
    "corners": ("gline", "armx", "army", "radius", "ctl", "ctr", "cbl", "cbr") + STROKE,
}
NAMES = {"solid": "純色", "gradient": "漸變", "rect": "矩形", "ellipse": "橢圓", "polygon": "多邊形",
         "star": "星形", "heart": "心形", "arrow": "箭頭", "parallelogram": "平行四邊形", "line": "線條", "grid": "網格", "corners": "角框", "path": "路徑", "empty": "空物體"}


class Asset:
    """A preset of the 內建素材 tab."""

    def __init__(self, key, cat, name, family, colors=None, **params):
        self.key = key
        self.cat = cat
        self.name = name
        self.family = family
        self.colors = colors               # fixed (c1, c2), or None: the tab's colours
        self.params = params               # family parameters; sizes in px of a 1080-high canvas

    @property
    def custom(self):
        return self.colors is None


_SOLIDS = [("白", "#ffffff"), ("黑", "#000000"), ("灰", "#808080"), ("紅", "#e53935"), ("橙", "#fb8c00"),
           ("黃", "#fdd835"), ("綠", "#43a047"), ("青", "#00acc1"), ("藍", "#1e88e5"), ("紫", "#8e24aa"),
           ("粉", "#ec407a")]
_GRADIENTS = [("日落", "#ff5f6d", "#ffc371", "linear", 30), ("海洋", "#2193b0", "#6dd5ed", "linear", 90),
              ("森林", "#134e5e", "#71b280", "linear", 30), ("紫霞", "#8e2de2", "#4a00e0", "linear", 30),
              ("桃粉", "#ee9ca7", "#ffdde1", "linear", 90), ("夜空", "#0f2027", "#2c5364", "linear", 90),
              ("黑白", "#000000", "#ffffff", "linear", 0),
              ("底部黑色漸層", "#00000000", "#000000cc", "linear", 90),      # behind subtitles
              ("暗角", "#00000000", "#000000d9", "radial", 0)]
_CUSTOM_GRADIENTS = [("橫向漸變", "linear", 0), ("直向漸變", "linear", 90), ("斜向漸變", "linear", 30),
                     ("放射漸變", "radial", 0)]
S = SHAPE_PX
EMPTY_COLOR = "#ff9800"                    # (what an empty is drawn in while editing)
# invisible layers to parent, anchor or hold effects on; sizes in px of a 1080-high canvas (full: the canvas)
_EMPTIES = [("small", "空物體 小", {"w": 100, "h": 100}), ("medium", "空物體 中", {"w": 400, "h": 400}),
            ("large", "空物體 大", {"w": 800, "h": 800}), ("wide", "空物體 橫幅", {"w": 1200, "h": 300}),
            ("tall", "空物體 直幅", {"w": 300, "h": 1200}), ("full", "空物體 滿版", {})]
_SHAPES = [("rect", "矩形", "rect", {}), ("roundrect", "圓角矩形", "rect", {"radius": 64}),
           ("circle", "圓形", "ellipse", {}), ("triangle", "三角形", "polygon", {"sides": 3}),
           ("diamond", "菱形", "polygon", {"sides": 4}), ("pentagon", "五邊形", "polygon", {"sides": 5}),
           ("hexagon", "六邊形", "polygon", {"sides": 6}), ("star", "星形", "star", {"points": 5, "inner": 40}),
           ("heart", "心形", "heart", {}), ("arrow", "箭頭", "arrow", {"w": 480, "h": 300}),
           ("parallelogram", "平行四邊形", "parallelogram", {"w": 480, "h": 300, "skew": 20}),
           ("arc", "扇形", "ellipse", {"arc_start": -90, "arc_sweep": 75}),
           ("ring", "圓環", "ellipse", {"ratio": 68}),
           ("rectframe", "外框矩形", "rect", {"fill": False, "stroke_on": True, "stroke": 24}),
           ("circleframe", "外框圓形", "ellipse", {"fill": False, "stroke_on": True, "stroke": 24}),
           ("line", "線條", "line", {"w": 800, "h": 16}),
           ("grid", "網格", "grid", {"w": 1440, "h": 810}),
           ("corners", "角框", "corners", {"w": 960, "h": 540, "gline": 12, "armx": 100, "army": 100})]

ASSETS = ([Asset(f"solid.{i}", "solid", name, "solid", (c, c)) for i, (name, c) in enumerate(_SOLIDS)]
          + [Asset("solid.custom", "solid", "自訂純色", "solid")]
          + [Asset(f"gradient.{i}", "gradient", name, "gradient", (a, b), gtype=g, angle=ang)
             for i, (name, a, b, g, ang) in enumerate(_GRADIENTS)]
          + [Asset(f"gradient.custom.{i}", "gradient", name, "gradient", gtype=g, angle=ang)
             for i, (name, g, ang) in enumerate(_CUSTOM_GRADIENTS)]
          + [Asset(f"shape.{k}", "shape", name, fam, **p) for k, name, fam, p in _SHAPES]
          + [Asset("path.pen", "path", "路徑", "path")]               # (made by the pen tool, not listed in the tab)
          + [Asset(f"empty.{k}", "empty", name, "empty", (EMPTY_COLOR, EMPTY_COLOR), **p) for k, name, p in _EMPTIES])
_BY_KEY = {a.key: a for a in ASSETS}


OUTLINE_FAMILIES = ("rect", "line", "ellipse", "star", "polygon", "arrow", "parallelogram", "heart", "path")   # the shapes that are outlines (the ones path nodes work on)


def has_outline(c):
    """Whether clip c has outlines the path nodes work on: a shape or pen path, a text, an SVG picture."""
    if c.get("type") == "text":
        return True
    if c.get("asset"):
        return c["asset"].get("family") in OUTLINE_FAMILIES
    m = c.get("media") or {}
    from . import svgimage
    return c.get("type") == "image" and svgimage.is_svg(m.get("path"))


def get(key):
    return _BY_KEY.get(key)


_HEX = re.compile(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")


def clean_color(c, default="#ffffff"):
    """#rrggbb or #rrggbbaa (lower case), else the default."""
    c = (c or "").strip() if isinstance(c, str) else ""
    return c.lower() if _HEX.match(c) else default


def ident(key, c1, c2):
    return f"{PREFIX}{key}:{clean_color(c1)}:{clean_color(c2, '#000000')}"


def parse(text):
    """(preset, colour 1, colour 2) from an ident(), or None."""
    if not text.startswith(PREFIX):
        return None
    parts = text[len(PREFIX):].split(":")
    a = get(parts[0])
    if a is None:
        return None
    c1 = clean_color(parts[1] if len(parts) > 1 else "", DEFAULT_COLORS[0])
    c2 = clean_color(parts[2] if len(parts) > 2 else "", DEFAULT_COLORS[1])
    return a, c1, c2


# -- parameters -------------------------------------------------------------------------------------
def to_rgba(c, default=(1.0, 1.0, 1.0, 1.0)):
    """[r, g, b, a] (0 - 1) of #rrggbb[aa] or of such a list; else the default."""
    if isinstance(c, (list, tuple)) and len(c) in (3, 4):
        try:
            v = [min(1.0, max(0.0, float(x))) for x in c]
        except (TypeError, ValueError):
            return list(default)
        return v + [1.0] * (4 - len(v))
    c = clean_color(c, "")
    if not c:
        return list(default)
    return [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)] + [int(c[7:], 16) / 255 if len(c) == 9 else 1.0]


def hex_of(rgba):
    """#rrggbb, or #rrggbbaa when not opaque."""
    v = [round(min(1.0, max(0.0, x)) * 255) for x in to_rgba(rgba)]
    return "#" + "".join(f"{x:02x}" for x in v[:3]) + (f"{v[3]:02x}" if v[3] < 255 else "")


def fields_of(family):
    """Every parameter a family has (FIELDS plus size and colour)."""
    return ("w", "h", "color") + FIELDS.get(family, ())


def clean(f, v):
    """One value of field f as it is stored: a colour as [r, g, b, a], a choice that exists,
    a number in range (sides and points are rounded when drawn)."""
    info = FIELD_INFO[f]
    if info[1] == "path":
        return _paths(v)
    if info[1] == "color":
        return to_rgba(v, (0.0, 0.0, 0.0, 1.0) if f in ("color2", "stroke_color", "fill_color2", "stroke_color2")
                       else (1.0, 1.0, 1.0, 1.0))
    if info[1] == "stops":
        return _stops(v)
    if info[1] == "geo":
        return _geo(v)
    if info[1] == "image":
        return v.replace("\\", "/") if isinstance(v, str) else ""
    if info[1] == "toggle":
        return bool(_DEFAULTS.get(f) if v is None else v)
    if info[1] == "choice":
        vals = [x for _n, x in info[2]]
        return v if v in vals else vals[0]
    try:
        v = float(v)
    except (TypeError, ValueError):
        v = float(info[2])
    lo, hi = hard_range(f)
    return min(max(v, -math.inf if lo is None else lo), math.inf if hi is None else hi)


def _paths(v):
    """A pen path's subpaths [{"nodes": [[x, y, in dx, in dy, out dx, out dy], ...], "closed": bool}, ...] as stored: floats, in the
    units of its w x h box (0 - 1 across it, the handles as offsets from their node); [] if v is not such a list."""
    out = []
    try:
        for sub in v or ():
            nodes = []
            for n in sub["nodes"]:
                n = [float(x) for x in n]
                if len(n) in (6, 7) and all(math.isfinite(x) for x in n):
                    nodes.append(n)
            if nodes:
                out.append({"nodes": nodes[:5000], "closed": bool(sub.get("closed")) and len(nodes) > 2})
    except (TypeError, ValueError, KeyError, AttributeError):
        return []
    return out[:200]


def _geo(v):
    """A gradient's own shape [from x, y, to x, y, side x, y] (fractions of the w x h box, as Lunacy / Sketch keep it): a linear one
    runs from `from` to `to` (side is not used); a radial or diamond one has its centre at `from` and the ends of its two axes at
    `to` and `side`; an angular one turns round `from`, starting towards `to` (side: its second axis). None: the plain one
    (gradient_geo)."""
    try:
        g = [float(x) for x in v]
    except (TypeError, ValueError):
        return None
    return g if len(g) == 6 and all(math.isfinite(x) for x in g) else None


def _stops(v):
    """A gradient's colour stops [[position 0 - 1, [r, g, b, a]], ...] in order, or [] (no stops of its
    own: the gradient goes from its colour to its colour 2)."""
    try:
        st = sorted(([min(1.0, max(0.0, float(x))), to_rgba(c)] for x, c in v), key=lambda q: q[0])
    except (TypeError, ValueError):
        return []
    return st if len(st) >= 2 else []


def stops_of(p, pre=""):
    """The colour stops [(position, #rrggbb[aa])] a gradient of p (as at() gives it) is made of: its own,
    or its two colours at 0 and 1. pre: "fill" / "stroke" for a shape's paint, "" for a gradient asset."""
    own = p.get((pre + "_" if pre else "") + "stops") or []
    if own:
        return [(x, c) for x, c in own]
    a = p.get("color") if pre in ("", "fill") else p.get("stroke_color", "#000000")
    return [(0.0, a), (1.0, p.get((pre + "_" if pre else "") + "color2", "#000000"))]


def gradient_geo(p, pre, w, h):
    """(type, geo, stops) of the gradient of p (as at() gives it; pre "fill" / "stroke", "" for a gradient asset) over its w x h
    box: geo [from x, y, to x, y, side x, y] (_geo) - its own, or the one the plain look is (linear at the angle across the box;
    radial from the centre to the corners; angular / diamond round the centre, turned by the angle, reaching the box's edges) -
    and its stops [(position, colour)] (a radial one with no stops of its own: colour 1 holds to 0.35, as drawn)."""
    k = (pre + "_") if pre else ""
    gtype = p.get(k + "gtype", "linear")
    if gtype not in ("linear", "radial", "angular", "diamond"):
        gtype = "linear"
    own = p.get(k + "stops") or []
    stops = [(float(x), c) for x, c in own] if own else stops_of(p, pre)
    if gtype == "radial" and not own:                     # (as _grad_def draws it)
        stops = [(0.35, stops[0][1]), (1.0, stops[-1][1])]
    geo = _geo(p.get(k + "ggeo")) if p.get(k + "ggeo") else None
    if geo is not None:
        return gtype, geo, stops
    w, h = max(float(w), 1e-6), max(float(h), 1e-6)
    if gtype == "radial":
        r = math.hypot(w, h) / 2
        return gtype, [0.5, 0.5, 0.5 + r / w, 0.5, 0.5, 0.5 + r / h], stops
    a = math.radians(float(p.get(k + "angle", 0) or 0))
    dx, dy = math.cos(a), math.sin(a)
    if gtype == "linear":
        half = (abs(dx) * w + abs(dy) * h) / 2
        fx, fy, tx, ty = 0.5 - dx * half / w, 0.5 - dy * half / h, 0.5 + dx * half / w, 0.5 + dy * half / h
        ax, ay = (tx - fx) * w, (ty - fy) * h
        return gtype, [fx, fy, tx, ty, fx - ay / w, fy + ax / h], stops
    return gtype, [0.5, 0.5, 0.5 + dx / 2, 0.5 + dy / 2, 0.5 - dy / 2, 0.5 + dx / 2], stops


def geo_angle(geo, w, h):
    """The direction ° of a gradient shape (_geo) in px of its w x h box: from `from` towards `to`."""
    return math.degrees(math.atan2((geo[3] - geo[1]) * h, (geo[2] - geo[0]) * w))


def turn_geo(geo, angle, w, h, gtype="linear"):
    """Gradient shape geo turned so it points at angle ° (px of its w x h box): a linear one round its middle, the others round
    their centre; its lengths kept."""
    w, h = max(float(w), 1e-6), max(float(h), 1e-6)
    d = math.radians(angle - geo_angle(geo, w, h))
    co, si = math.cos(d), math.sin(d)
    fx, fy, tx, ty, sx, sy = (v * (w if i % 2 == 0 else h) for i, v in enumerate(geo))
    ox, oy = ((fx + tx) / 2, (fy + ty) / 2) if gtype == "linear" else (fx, fy)
    out = []
    for x, y in ((fx, fy), (tx, ty), (sx, sy)):
        x, y = x - ox, y - oy
        out += [(ox + x * co - y * si) / w, (oy + x * si + y * co) / h]
    return out


def gradient_rgba(gtype, geo, stops, w, h, box=None, px=None):
    """A gradient drawn as pixels: uint8 [rows, cols, 4] (straight alpha) over box (x, y, width, height in the w x h box's px;
    None: the box itself), px wide at most (None: GRADIENT_PX). For the kinds SVG cannot draw (angular, diamond); any works."""
    import numpy as np
    bx, by, bw, bh = box if box is not None else (0.0, 0.0, float(w), float(h))
    k = min(1.0, (px or GRADIENT_PX) / max(bw, bh, 1.0))
    cols, rows = max(1, round(bw * k)), max(1, round(bh * k))
    xs = bx + (np.arange(cols, dtype=np.float64) + 0.5) * bw / cols
    ys = by + (np.arange(rows, dtype=np.float64) + 0.5) * bh / rows
    X, Y = np.meshgrid(xs, ys)
    fx, fy, tx, ty, sx, sy = geo
    ox, oy = fx * w, fy * h
    ax, ay, cx, cy = (tx - fx) * w, (ty - fy) * h, (sx - fx) * w, (sy - fy) * h
    X, Y = X - ox, Y - oy
    if gtype == "linear":
        n = ax * ax + ay * ay or 1e-12
        t = (X * ax + Y * ay) / n
    else:
        det = ax * cy - ay * cx
        if abs(det) < 1e-12:
            det = 1e-12
        u, v = (X * cy - Y * cx) / det, (Y * ax - X * ay) / det       # (in the axes' units)
        if gtype == "angular":
            t = np.mod(np.arctan2(v, u) / (2 * math.pi), 1.0)
        elif gtype == "diamond":
            t = np.abs(u) + np.abs(v)
        else:
            t = np.sqrt(u * u + v * v)
    pos = np.array([min(1.0, max(0.0, float(x))) for x, _c in stops])
    col = np.array([to_rgba(c, (0.0, 0.0, 0.0, 1.0)) for _x, c in stops], dtype=np.float64)
    order = np.argsort(pos, kind="stable")
    pos, col = pos[order], col[order]
    lut_x = np.linspace(0.0, 1.0, 1024)
    lut = np.stack([np.interp(lut_x, pos, col[:, i]) for i in range(4)], axis=1)
    idx = np.clip(np.rint(np.clip(t, 0.0, 1.0) * 1023), 0, 1023).astype(np.int32)
    return np.ascontiguousarray((lut[idx] * 255 + 0.5).astype(np.uint8))


GRADIENT_PX = 2048


def _gradient_uri(gtype, geo, stops, w, h, box):
    """A data URI (PNG) of gradient_rgba, kept (_PICTURES)."""
    key = ("gradient", gtype, tuple(geo), tuple((x, str(c)) for x, c in stops), round(w, 2), round(h, 2), tuple(round(v, 2) for v in box))
    uri = _PICTURES.get(key)
    if uri is None:
        from PIL import Image
        import base64
        import io
        a = gradient_rgba(gtype, geo, stops, w, h, box)
        buf = io.BytesIO()
        Image.fromarray(a, "RGBA").save(buf, "PNG")
        uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        if len(_PICTURES) >= 16:
            _PICTURES.pop(next(iter(_PICTURES)))
        _PICTURES[key] = uri
    return uri


def make(a, c1, c2, canvas_w, canvas_h):
    """The parameters (clip["asset"]) of a new clip of preset a on a canvas_w x canvas_h canvas:
    solids and gradients fill it, shapes keep their size relative to its height."""
    c1, c2 = a.colors if a.colors else (c1, c2)
    p = {"key": a.key, "family": a.family, "color": clean_color(c1)}
    if a.family == "gradient":
        p.update(color2=clean_color(c2, "#000000"), gtype="linear", angle=0)
    if "stroke_color" in FIELDS[a.family]:                 # the tab's second colour outlines
        p["stroke_color"] = clean_color(c2, "#000000")
    for f in FIELDS[a.family]:
        p.setdefault(f, _DEFAULTS.get(f))
    k = canvas_h / 1080
    if a.cat == "shape":
        p.update(w=S, h=S)
    for f, v in a.params.items():
        p[f] = v
    if a.cat == "empty" and not a.params:                  # (滿版)
        p.update(w=int(canvas_w), h=int(canvas_h))
    elif a.cat in ("shape", "empty"):
        for f in ("w", "h", "radius", "stroke", "gline", "armx", "army"):
            if f in p:
                p[f] = max(1, round(p[f] * k)) if f in ("w", "h") else round(p[f] * k)
    else:
        p.update(w=int(canvas_w), h=int(canvas_h))
    return normalize(p)


def _migrate(p):
    """Parameters of an older project (outline: filled or outline only) as fill / stroke_on;
    others as they are."""
    if "gborder" in p:                                      # (one switch for all four edges, before they had their own)
        p = dict(p)
        on = p.pop("gborder")
        p.update(gleft=on, gright=on, gtop=on, gbottom=on)
    if p.get("family") == "path" and "nodes" in p and "paths" not in p:       # (a pen path before it could have several parts)
        p = dict(p)
        p["paths"] = [{"nodes": p.pop("nodes"), "closed": bool(p.pop("closed", False))}]
    if "outline" not in p or "fill" in p:
        return p
    p = dict(p)
    o = p.pop("outline")
    o = bool(o["keys"][0][1]) if curves.is_animated(o) else bool(o)
    p.update(fill=not o, stroke_on=o, stroke_color=p.get("color"), stroke_align="inside", join="round")
    return p


def normalize(p):
    """Parameters made valid (clean() for every value and keyframe); fields the family does
    not have are dropped, missing ones get a default."""
    p = _migrate(p)
    fam = p.get("family") if p.get("family") in FIELDS else "rect"
    out = {"key": str(p.get("key") or fam), "family": fam}
    for f in fields_of(fam):
        v = p.get(f)
        if curves.is_animated(v):
            out[f] = {"keys": [[k[0], clean(f, k[1])] + list(k[2:]) for k in v["keys"]]}
        else:
            out[f] = clean(f, v if v is not None else _DEFAULTS.get(f))
    return _which_way(p, out)


def _which_way(p, out):
    """out with what p says of the way up its pictures are shown (upright.py)."""
    out.update((k, p[k]) for k in ("turn", "as_stored") if k in p)
    return out


_DEFAULTS = {"stroke_line_cap": "butt", "stroke_start": "none", "stroke_end": "none", "stroke_start_size": 100, "stroke_end_size": 100, "stroke_dash": "solid", "stroke_dash_len": 24, "stroke_dash_gap": 16, "stroke_dash_offset": 0, "stroke_cap": "round",
             "fill": True, "stroke_on": False, "stroke": 8, "stroke_align": "inside", "join": "miter",
             "stroke_color": "#000000", "radius": 0, "sides": 6, "points": 5, "inner": 40, "angle": 0,
             "arc_start": 0, "arc_sweep": 100, "ratio": 0, "skew": 20, "fade": 0,
             "gcols": 16, "grows": 9, "gratio": 0, "gline": 4, "gleft": True, "gright": True, "gtop": True, "gbottom": True,
             "armx": 100, "army": 100, "ctl": True, "ctr": True, "cbl": True, "cbr": True,
             "gtype": "linear", "w": SHAPE_PX, "h": SHAPE_PX, "paths": [],
             "fill_type": "solid", "fill_color2": "#000000", "fill_gtype": "linear", "fill_angle": 0, "fill_ggeo": None, "fill_image": "",
             "stroke_type": "solid", "stroke_color2": "#ffffff", "stroke_gtype": "linear", "stroke_angle": 0,
             "stroke_ggeo": None, "stroke_image": "",
             "fill_stops": [], "stroke_stops": [], "stops": [],
             "fill_scale": 5, "fill_seed": 0, "stroke_scale": 5, "stroke_seed": 0, "fill_z": 0, "stroke_z": 0}


def at(p, t):
    """The parameters at clip time t, ready to draw: plain values, colours as #rrggbb[aa],
    sides and points whole."""
    p = _migrate(p)
    fam = p.get("family") if p.get("family") in FIELDS else "rect"
    out = {"key": p.get("key"), "family": fam}
    for f in fields_of(fam):
        v = clean(f, curves.value(p[f], t) if f in p else _DEFAULTS.get(f))
        if FIELD_INFO[f][1] == "color":
            v = hex_of(v)
        elif FIELD_INFO[f][1] == "stops":
            v = [[x, hex_of(c)] for x, c in v]
        elif f in ("sides", "points", "gcols", "grows") or f in PT_INTS:
            v = int(round(v))
        elif f in ("w", "h"):
            v = round(v, 2)
        out[f] = v
    return _which_way(p, out)


def size_at(p, t):
    """(w, h) in canvas px at clip time t: at()'s, without the other parameters (a pen path's every point checked again -
    the preview asks the size of every shape on the canvas each time it lays its boxes out)."""
    p = _migrate(p)
    return tuple(round(clean(f, curves.value(p[f], t) if f in p else _DEFAULTS.get(f)), 2) for f in ("w", "h"))


def animated(p):
    return bool(p) and any(curves.is_animated(v) for v in p.values())


def name_of(p):
    preset = get(p.get("key", ""))
    return tr(preset.name if preset else NAMES.get(p.get("family"), "素材"), "asset")


# -- drawing --------------------------------------------------------------------------------------
def _alpha(c):
    """(#rrggbb, opacity) of #rrggbb[aa] (Qt's SVG reader wants the alpha apart)."""
    return c[:7], (int(c[7:], 16) / 255 if len(c) == 9 else 1.0)


def _fill(c):
    rgb, op = _alpha(c)
    return f'fill="{rgb}"' + (f' fill-opacity="{op:.3f}"' if op < 1 else "")


def _stop(offset, c):
    rgb, op = _alpha(c)
    return f'<stop offset="{offset}" stop-color="{rgb}" stop-opacity="{op:.3f}"/>'


def _svg(w, h, body, defs="", pad=0.0):
    """An SVG document of a w x h asset; pad: room around it for an outline reaching out."""
    vb = f"{-pad:g} {-pad:g} {w + 2 * pad:g} {h + 2 * pad:g}" if pad else f"0 0 {w} {h}"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{w + 2 * pad:g}" height="{h + 2 * pad:g}" viewBox="{vb}">\n'
            + (f"<defs>{defs}</defs>\n" if defs else "") + body + "\n</svg>\n")


# -- 粒子 (family "particles") ------------------------------------------------------------------------
# A particle object is a see-through picture as big as the canvas that the particle system (filters/particle_system.glsl) draws into at each
# moment, from its own settings: every parameter of that filter is a field here, named pt_<parameter> (a gradient pt_<parameter>_stops,
# the sprite picture pt_sprite_image), so the inspector shows it with its ◆ and it keyframes like a shape's. The effect the renderer runs
# (particle_effect()) is made from the fields, not kept on the clip: it is not in the 效果 tab.
PT = "pt_"
PT_FILE = "particle_system"
PT_PARAMS = {}                                       # filter parameter name -> fx.Param, in the order of the file
SECTIONS = {}                                        # field -> the title of the group that starts at it (the inspector)
PT_INTS = set()
PT_KEEP_RANGE = ("spread", "persp", "sides")                  # (angles and a corner count: the range is the real one)
PT_PX = ("ewidth", "eheight", "speed", "gravity", "wind", "turb", "turb_scale", "size", "sub_speed", "sub_size", "origin_z", "ethick", "speed_z", "gravity_z")   # (lengths: in px of a 1080-high canvas)


def pt_field(par):
    """The field of filter parameter par (an fx.Param), or None for one that has none (a curve: kept at its default)."""
    if par.type == "curve":
        return None
    if par.type == "gradient":
        return PT + par.name + "_stops"
    if par.type == "color":
        return PT + "sprite_image" if par.name == "sprite_img" else PT + par.name
    return PT + par.name


def _pt_setup():
    try:
        d = fx.get(fx.BUILTIN + PT_FILE)
    except Exception:
        return
    if d.error:
        return
    fields, panel = [], object()
    for par in d.params:
        f = pt_field(par)
        if f is None:
            continue
        PT_PARAMS[par.name] = par
        fields.append(f)
        if par.panel != panel:
            SECTIONS[f] = par.panel or "基本"
            panel = par.panel
        label = par.label
        if par.type in ("float", "int"):
            span = par.hi - par.lo
            step = par.step or (0.01 if span <= 10 else 0.1 if span <= 100 else 1.0)
            if par.type == "int":
                step = 1
                PT_INTS.add(f)
            FIELD_INFO[f] = (label, "number", par.lo, par.hi, step, 0 if step >= 1 else 1 if step >= 0.1 else 2)
            _DEFAULTS[f] = par.default
            if par.name == "time_offset":
                HARD[f] = (None, None)
            elif f not in HARD and not (par.lo >= 0 and par.hi <= 1) and par.name not in PT_KEEP_RANGE:
                HARD[f] = (None if par.lo < 0 else par.lo, None)          # (the slider's range is the soft one: typing, or Alt, goes past it, as the effect's does)
        elif par.type == "bool":
            FIELD_INFO[f] = (label, "toggle")
            _DEFAULTS[f] = bool(par.default)
        elif par.type == "menu":
            FIELD_INFO[f] = (label, "choice", tuple((n, n) for n in par.items))
            _DEFAULTS[f] = par.default if par.default in par.items else par.items[0]
        elif par.type == "gradient":
            FIELD_INFO[f] = (label, "stops")
            _DEFAULTS[f] = [[x, list(c)] for x, c in par.default]
        elif par.name == "sprite_img":
            FIELD_INFO[f] = (label, "image")
            _DEFAULTS[f] = ""
        else:
            FIELD_INFO[f] = (label, "color")
            _DEFAULTS[f] = list(par.default)
    FIELDS["particles"] = tuple(fields)


_pt_setup()


def pt_enabled(f, q):
    """Whether field f of particle parameters q (as at() gives them) does anything with the other values (the filter's @enable lines)."""
    par = next((x for n, x in PT_PARAMS.items() if pt_field(x) == f), None)
    if par is None or not (par.enable or par.show):
        return True
    values = {n: q.get(pt_field(x)) for n, x in PT_PARAMS.items() if pt_field(x) in q}
    return fx.enabled(par, values)


_image_sizes = {}


def _image_size(path):
    got = _image_sizes.get(path)
    if got is None:
        from . import upright
        got = _image_sizes[path] = upright.picture_size(path) or (0, 0)
        if len(_image_sizes) > 256:
            _image_sizes.clear()
    return got


def particle_effect(p):
    """The effect that draws a particle object p (its parameters, not at(): values and keyframes as stored) over its see-through picture."""
    params = {}
    for name, par in PT_PARAMS.items():
        v = p.get(pt_field(par))
        if v is not None and par.type != "color" or (par.type == "color" and name != "sprite_img" and v is not None):
            params[name] = v
    e = {"id": "particles", "filter": fx.BUILTIN + PT_FILE, "enabled": True, "params": params}
    path = p.get(PT + "sprite_image")
    if isinstance(path, str) and path:
        from . import upright
        w, h = _image_size(upright.picture(p, path))
        if w and h:
            e["sources"] = {"sprite_img": {"kind": "image", "cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0, "rotation": 0.0, "image": path,
                                           "img_w": w, "img_h": h, **({"as_stored": True} if upright.as_stored(p) else {})}}
    return e


def _px(values, k=3.0):
    """A preset written for a 360-high canvas, in the px of a 1080-high one; origin [x, y] split into the two parameters."""
    out = dict(values)
    for n in PT_PX:
        if n in out:
            out[n] = out[n] * k
    if "origin" in out:
        out["origin_x"], out["origin_y"] = out.pop("origin")
    return out


def _grad(text):
    """A gradient parameter's value from "position:#rrggbb[aa],position:..." (the stops fx.py keeps: [position, [r, g, b, a]])."""
    out = []
    for stop in text.split(","):
        pos, col = stop.split(":")
        v = [int(col[i:i + 2], 16) / 255 for i in range(1, len(col), 2)]
        out.append([float(pos), v + [1.0] * (4 - len(v))])
    return out


# (key, name, the parameters of the filter that differ from its defaults). Written for a 360-high canvas (_px)
_PARTICLE_PRESETS = (
    ("system", "粒子系統", {"count": 400}),
    ("sparks", "火花", {
        "count": 600, "life": 1.5, "life_var": 0.4, "origin": [0.5, 0.6], "speed": 500.0, "speed_var": 0.6, "gravity": 700.0, "drag": 0.8,
        "look": "線條", "size": 3.0, "size_var": 0.3, "size_end": 0.4, "stretch": 0.05, "colors": _grad("0:#fff0b0,0.5:#ffc35a,1:#ff3a10"),
        "fade_out": 0.5, "brightness": 1.5, "time_offset": 1.5}),
    ("shells", "煙花彈", {                                  # (shells go up with a trail and burst into sparks where they die)
        "count": 5, "life": 1.5, "life_var": 0.2, "emitter": "線", "origin": [0.5, 0.95], "ewidth": 700.0, "angle": 0.0, "spread": 24.0, "speed": 520.0,
        "speed_var": 0.15, "gravity": 380.0, "drag": 0.15, "look": "實心圓", "size": 4.0, "size_var": 0.1, "size_end": 1.0, "trail": 12, "trail_step": 0.014,
        "trail_fade": 0.9, "colors": _grad("0:#fff2c0,1:#ffb347"), "fade_out": 0.0, "sub": 70, "sub_mode": "死亡時", "sub_life": 1.5, "sub_speed": 210.0,
        "sub_inherit": 0.25, "sub_size": 5.0, "sub_size_end": 0.3, "sub_colors": _grad("0:#ffffff,0.35:#ffd070,1:#ff4a1a")}),
    ("magic", "魔法光點", {
        "count": 130, "life": 3.0, "life_var": 0.4, "time_offset": 3.0, "emitter": "圓形", "ewidth": 120.0, "speed": 8.0, "gravity": -7.0, "drag": 0.2,
        "turb": 30.0, "turb_scale": 60.0, "turb_speed": 0.4, "look": "星芒", "size": 5.0, "size_var": 0.5, "size_end": 0.4,
        "colors": _grad("0:#ffffff,0.5:#bfe3ff,1:#8f7bff"), "twinkle": 0.7, "fade_in": 0.2, "fade_out": 0.4}),
    ("pictures", "圖片粒子", {                               # (the picture is chosen next: 粒子圖片)
        "count": 60, "life": 6.0, "life_var": 0.3, "time_offset": 6.0, "emitter": "線", "origin": [0.5, -0.05], "ewidth": 667.0, "angle": 180.0, "spread": 30.0,
        "speed": 13.0, "gravity": 40.0, "drag": 0.3, "turb": 20.0, "turb_scale": 73.0, "turb_speed": 0.4, "look": "圖片", "size": 20.0, "size_var": 0.4,
        "size_end": 1.0, "rotmode": "旋轉", "spin": 1.5, "glow": 0.0, "fade_in": 0.05, "fade_out": 0.15}),
)


def _particle_asset(key, name, values):
    """An Asset of the 粒子 list: the fields from the filter's parameters of `values`."""
    params = {}
    for n, v in _px(dict(values, count=0)).items():                # (it starts with none: they are added in 粒子數)
        par = PT_PARAMS.get(n)
        if par is not None and pt_field(par):
            params[pt_field(par)] = v
    return Asset(f"particle.{key}", "particle", name, "particles", ("#ffffff", "#000000"), **params)


def particle_values(key):
    """{filter parameter: value} of the 粒子 list's setting `key` ("fire"), for a 粒子系統 node of the node editor to start with."""
    values = next((v for k, _n, v in _PARTICLE_PRESETS if k == key), None)
    return {} if values is None else _px(dict(values, count=0))


def particle_thumb_count(key):
    """How many particles the thumbnail of the 粒子 list's setting `key` shows (the settings themselves start with none)."""
    values = next((v for k, _n, v in _PARTICLE_PRESETS if k == key), None)
    return int((values or {}).get("count", 400))


if "particles" in FIELDS:
    ASSETS.extend(_particle_asset(k, n, v) for k, n, v in _PARTICLE_PRESETS)
    _BY_KEY.update({a.key: a for a in ASSETS if a.cat == "particle"})



def _grad_def(gid, a, b, gtype, angle, w, h, stops=None, geo=None):
    """The SVG gradient element gid from colour a to b across the w x h box - or along stops
    [(position, colour)] when it has its own. geo: a radial one's own shape (_geo)."""
    if gtype == "radial":                 # from the centre to the corners; the middle third holds colour 1
        body = ("".join(_stop(x, c) for x, c in stops) if stops else f"{_stop(0.35, a)}{_stop(1, b)}")
        if geo:                           # (the unit circle carried onto the ellipse whose axes end at to and side)
            fx, fy, tx, ty, sx, sy = geo
            m = ((tx - fx) * w, (ty - fy) * h, (sx - fx) * w, (sy - fy) * h, fx * w, fy * h)
            if abs(m[0] * m[3] - m[1] * m[2]) > 1e-9:
                return (f'<radialGradient id="{gid}" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" '
                        f'gradientTransform="matrix({" ".join(f"{v:.4f}" for v in m)})">{body}</radialGradient>')
        return (f'<radialGradient id="{gid}" cx="{w / 2:g}" cy="{h / 2:g}" r="{math.hypot(w, h) / 2:.1f}" '
                f'gradientUnits="userSpaceOnUse">{body}</radialGradient>')
    if geo:                               # (its own ends)
        x1, y1, x2, y2 = geo[0] * w, geo[1] * h, geo[2] * w, geo[3] * h
    else:
        r = math.radians(angle)           # 0° left to right, 90° top to bottom, across the whole box
        dx, dy = math.cos(r), math.sin(r)
        half = (abs(dx) * w + abs(dy) * h) / 2
        x1, y1, x2, y2 = w / 2 - dx * half, h / 2 - dy * half, w / 2 + dx * half, h / 2 + dy * half
    return (f'<linearGradient id="{gid}" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'gradientUnits="userSpaceOnUse">'
            + ("".join(_stop(x, c) for x, c in stops) if stops else f"{_stop(0, a)}{_stop(1, b)}") + '</linearGradient>')


def _gradient(p, w, h):
    if p["gtype"] in RASTER_GRADIENTS:
        gtype, geo, stops = gradient_geo(p, "", w, h)
        uri = _gradient_uri(gtype, geo, stops, w, h, (0.0, 0.0, float(w), float(h)))
        return _svg(w, h, f'<image width="{w}" height="{h}" preserveAspectRatio="none" xlink:href="{uri}"/>')
    g = _grad_def("g", p["color"], p["color2"], p["gtype"], p["angle"], w, h, p.get("stops") or None)
    return _svg(w, h, f'<rect width="{w}" height="{h}" fill="url(#g)"/>', g)


_PICTURES = {}                             # (path, mtime) -> data URI of the picture (at most 2048 px)
PICTURE_PX = 2048
unread = set()                             # the paths of those that could not be read when they were last asked for (renderexport.py)


def _picture(path):
    """A data URI of picture `path` (its name: upright.named), scaled down to PICTURE_PX, or "" when it cannot be read."""
    from . import upright
    try:
        key = (path, os.stat(upright.path_of(path)).st_mtime_ns)
    except OSError:
        unread.add(upright.path_of(path))
        return ""
    uri = _PICTURES.get(key)
    if uri is None:
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
        from PySide6.QtGui import QImage
        from . import svgimage
        if svgimage.is_svg(path):
            try:
                sw, sh = svgimage.size(path)
                k = PICTURE_PX / max(sw, sh)
                im = svgimage.raster(path, sw * k, sh * k)
            except ValueError:
                im = QImage()
        else:
            from .srgb import to_srgb
            im = to_srgb(upright.load(path))
        if not im.isNull() and max(im.width(), im.height()) > PICTURE_PX:
            im = im.scaled(PICTURE_PX, PICTURE_PX, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        uri = ""
        if not im.isNull():
            buf = QBuffer()
            buf.open(QIODevice.WriteOnly)
            im.save(buf, "PNG")
            uri = "data:image/png;base64," + bytes(buf.data().toBase64()).decode("ascii")
        if len(_PICTURES) >= 16:
            _PICTURES.pop(next(iter(_PICTURES)))
        _PICTURES[key] = uri
    (unread.discard if uri else unread.add)(upright.path_of(path))
    return uri


def _texture(kind, w, h, scale, seed, z, c1, c2):
    """A data URI of Blender texture `kind` (textures.py) in colours c1, c2 for a w x h shape."""
    key = (kind, round(w), round(h), scale, seed, z, c1, c2)
    uri = _PICTURES.get(key)
    if uri is None:
        from PIL import Image
        import base64
        import io
        a = textures.render(kind, w, h, scale, seed, z, to_rgba(c1), to_rgba(c2, (0.0, 0.0, 0.0, 1.0)))
        buf = io.BytesIO()
        Image.fromarray(a, "RGBA").save(buf, "PNG")
        uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        if len(_PICTURES) >= 16:
            _PICTURES.pop(next(iter(_PICTURES)))
        _PICTURES[key] = uri
    return uri


def _paint(p, pre, w, h, pad=0.0):
    """How the fill (pre "fill") or outline ("stroke") of p is painted: (kind, value, defs) -
    ("solid", colour, ""), ("gradient", "url(#id)", the gradient) or ("image", data URI, ""): a picture over the box and pad
    round it (an angular or diamond gradient is one)."""
    c = p["color"] if pre == "fill" else p.get("stroke_color", "#000000")
    kind = p.get(pre + "_type", "solid")
    if kind == "gradient" and p.get(pre + "_gtype") in RASTER_GRADIENTS:
        gtype, geo, stops = gradient_geo(p, pre, w, h)
        return "image", _gradient_uri(gtype, geo, stops, w, h, (-pad, -pad, w + 2 * pad, h + 2 * pad)), ""
    if kind == "gradient":
        gid = "g" + pre[0]
        return kind, f"url(#{gid})", _grad_def(gid, c, p.get(pre + "_color2", "#000000"), p.get(pre + "_gtype", "linear"),
                                               p.get(pre + "_angle", 0), w, h, p.get(pre + "_stops") or None, p.get(pre + "_ggeo"))
    if kind in textures.KINDS:
        uri = _texture(kind, w, h, p.get(pre + "_scale", 5), p.get(pre + "_seed", 0), p.get(pre + "_z", 0), c,
                       p.get(pre + "_color2", "#000000"))
        return "image", uri, ""
    if kind == "image" and p.get(pre + "_image"):
        from . import upright
        uri = _picture(upright.picture(p, p[pre + "_image"]))
        if uri:
            return kind, uri, ""
    return "solid", c, ""


def _star_points(n, inner):
    """Unit-circle points of a regular polygon (inner None) or star, the first at the top."""
    m = n * (2 if inner else 1)
    return [((inner if inner and i % 2 else 1.0) * math.cos(math.radians(-90 + i * 360 / m)),
             (inner if inner and i % 2 else 1.0) * math.sin(math.radians(-90 + i * 360 / m))) for i in range(m)]


def _fit(pts, x0, y0, bw, bh):
    """Points stretched to fill the box (x0, y0, bw, bh)."""
    xs, ys = [x for x, _ in pts], [y for _, y in pts]
    lx, ly = (max(xs) - min(xs)) or 1, (max(ys) - min(ys)) or 1
    return [(x0 + (x - min(xs)) / lx * bw, y0 + (y - min(ys)) / ly * bh) for x, y in pts]


_HEART = [(0.5, 0.92), (0.12, 0.66), (0.0, 0.47), (0.0, 0.29), (0.0, 0.13), (0.12, 0.04), (0.26, 0.04),
          (0.37, 0.04), (0.45, 0.11), (0.5, 0.2), (0.55, 0.11), (0.63, 0.04), (0.74, 0.04), (0.88, 0.04),
          (1.0, 0.13), (1.0, 0.29), (1.0, 0.47), (0.88, 0.66), (0.5, 0.92)]
_ARROW = [(0, 0.35), (0.6, 0.35), (0.6, 0.12), (1, 0.5), (0.6, 0.88), (0.6, 0.65), (0, 0.65)]


MITER_LIMIT = 4


def stroked(p):
    """Whether parameters p (as at() gives them) draw an outline."""
    return bool(p.get("stroke_on")) and p.get("stroke", 0) > 0


def has_marks(p):
    """Whether parameters p (as at() gives them) draw end marks (箭頭端點) on a pen path's open parts."""
    return p.get("family") == "path" and stroked(p) and any(p.get(f, "none") not in ("none", None) for f in ("stroke_start", "stroke_end"))


def overflow(p):
    """How far (asset px) the outline of p (as at() gives it) reaches past its w x h frame:
    all of it outside, half of it on the edge; sharp corners with miter joins reach further; end marks as far as they are wide."""
    if not stroked(p):
        return 0.0
    marks = 0.0
    if has_marks(p):
        from . import vector
        marks = max(vector.marker_reach(p.get(f"stroke_{e}", "none"), p["stroke"] * 4.0 * float(p.get(f"stroke_{e}_size", 100)) / 100.0)
                    for e in ("start", "end"))
    if p.get("stroke_align") == "inside":
        return marks
    s = p["stroke"] * (1.0 if p["stroke_align"] == "outside" else 0.5)
    square = p.get("family") == "path" and p.get("stroke_line_cap") == "square"        # (its corners: that much further out)
    return max(marks, s * (MITER_LIMIT if p.get("join") == "miter" else math.sqrt(2) if square else 1.0))


def fade_distance(p):
    """How far (asset px) inside its edge the fill of p fades in: 邊緣淡出 % of half its short side (100: to the middle)."""
    return max(0.0, float(p.get("fade", 0) or 0)) / 100.0 * min(p["w"], p["h"]) / 2


def _num(x):
    return f"{x:.2f}".rstrip("0").rstrip(".")


def _poly(q):
    return "M" + " L".join(f"{_num(x)} {_num(y)}" for x, y in q) + " Z"


def _rounded_d(q, r):
    """A closed polygon's path with every corner rounded by an arc of radius r (smaller where
    the sides are too short for it: at most half of each side is used)."""
    if r <= 0:
        return _poly(q)
    n, out = len(q), []
    for i, (px, py) in enumerate(q):
        (ax, ay), (bx, by) = q[i - 1], q[(i + 1) % n]
        ux, uy, vx, vy = ax - px, ay - py, bx - px, by - py
        la, lb = math.hypot(ux, uy), math.hypot(vx, vy)
        if la < 1e-9 or lb < 1e-9:
            continue
        ux, uy, vx, vy = ux / la, uy / la, vx / lb, vy / lb
        half = math.acos(max(-1.0, min(1.0, ux * vx + uy * vy))) / 2      # half the corner's angle
        if half < 1e-6 or half > math.pi / 2 - 1e-6:                      # (no corner to round)
            out.append((px, py, px, py, 0.0, 0))
            continue
        t = min(r / math.tan(half), la / 2, lb / 2)                      # from the corner to the arc's ends
        cross = (px - ax) * (by - py) - (py - ay) * (bx - px)             # (y down: > 0 turns clockwise)
        out.append((px + ux * t, py + uy * t, px + vx * t, py + vy * t, t * math.tan(half), 1 if cross > 0 else 0))
    if not out:
        return _poly(q)
    d = f"M{_num(out[0][0])} {_num(out[0][1])}"
    for i, (x0, y0, x1, y1, rr, sweep) in enumerate(out):
        if i:
            d += f" L{_num(x0)} {_num(y0)}"
        if rr > 0:
            d += f" A{_num(rr)} {_num(rr)} 0 0 {sweep} {_num(x1)} {_num(y1)}"
    return d + " Z"


def _rect_d(w, h, r):
    r = min(r, w / 2, h / 2)
    if r <= 0:
        return _poly([(0, 0), (w, 0), (w, h), (0, h)])
    k = r * (1 - 0.5522847498)
    n = _num
    return (f"M{n(r)} 0 L{n(w - r)} 0 C{n(w - k)} 0 {n(w)} {n(k)} {n(w)} {n(r)} L{n(w)} {n(h - r)} "
            f"C{n(w)} {n(h - k)} {n(w - k)} {n(h)} {n(w - r)} {n(h)} L{n(r)} {n(h)} C{n(k)} {n(h)} 0 {n(h - k)} 0 {n(h - r)} "
            f"L0 {n(r)} C0 {n(k)} {n(k)} 0 {n(r)} 0 Z")


def _ellipse_d(w, h, start, sweep, ratio):
    """An ellipse filling w x h; as Lunacy's: an arc from start ° (clockwise from 3 o'clock)
    over sweep % of a turn (< 0: anticlockwise, as Lunacy's sweep handle dragged back past the start), with a hole of
    ratio % of the radius."""
    cx, cy, rx, ry = w / 2, h / 2, w / 2, h / 2
    sweep = min(max(sweep, -100.0), 100.0) / 100 * 360
    if sweep < 0:                                   # (the same arc, drawn from its other end)
        start, sweep = start + sweep, -sweep
    k = min(max(ratio, 0.0), 100.0) / 100           # (100: no fill left, only the outline)
    n = _num
    pt = lambda a, s=1.0: (cx + rx * s * math.cos(math.radians(a)), cy + ry * s * math.sin(math.radians(a)))
    if sweep <= 0:
        return ""
    if sweep >= 359.99:
        def loop(s, cw):
            (x0, y0), (x1, y1) = pt(start, s), pt(start + 180, s)
            f = 1 if cw else 0
            return (f"M{n(x0)} {n(y0)} A{n(rx * s)} {n(ry * s)} 0 1 {f} {n(x1)} {n(y1)} "
                    f"A{n(rx * s)} {n(ry * s)} 0 1 {f} {n(x0)} {n(y0)} Z")
        return loop(1.0, True) + (" " + loop(k, False) if k > 0 else "")
    big = 1 if sweep > 180 else 0
    (x0, y0), (x1, y1) = pt(start), pt(start + sweep)
    d = f"M{n(x0)} {n(y0)} A{n(rx)} {n(ry)} 0 {big} 1 {n(x1)} {n(y1)} "
    if k > 0:
        (x2, y2), (x3, y3) = pt(start + sweep, k), pt(start, k)
        d += f"L{n(x2)} {n(y2)} A{n(rx * k)} {n(ry * k)} 0 {big} 0 {n(x3)} {n(y3)} Z"
    else:
        d += f"L{n(cx)} {n(cy)} Z"
    return d


def _parallelogram(w, h, skew):
    off = max(-w, min(w, h * math.tan(math.radians(min(max(skew, -89.0), 89.0)))))
    if off >= 0:
        return [(off, 0), (w, 0), (w - off, h), (0, h)]
    return [(0, 0), (w + off, 0), (w, h), (-off, h)]


def _corners_d(p, w, h):
    """角框: an L-shaped bar in each corner of the w x h box that is on - gline px thick, running armx px along the top or
    bottom edge and army px along the side, its corner rounded by radius px. An arm stops half way when the corner at its
    other end is on too (the bars then meet); both arms 0: nothing, so keyframed from 0 the bars grow out of the corners."""
    on = {(0, 0): p.get("ctl", True), (1, 0): p.get("ctr", True), (0, 1): p.get("cbl", True), (1, 1): p.get("cbr", True)}
    s = min(p.get("gline", 4), w / 2, h / 2)
    out = []
    for (right, bottom), shown in on.items():
        ax, ay = p.get("armx", 0), p.get("army", 0)
        if not shown or (ax <= 0 and ay <= 0):
            continue
        ax = max(min(ax, w / 2 if on[(1 - right, bottom)] else w), s)
        ay = max(min(ay, h / 2 if on[(right, 1 - bottom)] else h), s)
        r = min(p.get("radius", 0), ax, ay)
        ri = max(min(r - s, ax - s, ay - s), 0)

        def pt(x, y):                                   # (the top left one, mirrored into its corner)
            return f"{_num(w - x if right else x)} {_num(h - y if bottom else y)}"
        c = 1 - 0.5522847498                             # (a quarter circle as a cubic)
        d = f"M{pt(0, r)}"
        if r > 0:
            d += f" C{pt(0, r * c)} {pt(r * c, 0)} {pt(r, 0)}"
        d += f" L{pt(ax, 0)} L{pt(ax, s)} L{pt(s + ri, s)}"
        if ri > 0:
            d += f" C{pt(s + ri * c, s)} {pt(s, s + ri * c)} {pt(s, s + ri)}"
        out.append(d + f" L{pt(s, ay)} L{pt(0, ay)} Z")
    return " ".join(out)


def outline_d(p, w, h):
    """The path (SVG d, in a w x h box) of a shape family."""
    fam = p["family"]
    if fam == "path":
        return _path_d(p, w, h)
    if fam in ("rect", "line"):
        return _rect_d(w, h, p.get("radius", 0))
    if fam == "corners":
        return _corners_d(p, w, h)
    if fam == "ellipse":
        return _ellipse_d(w, h, p.get("arc_start", 0), p.get("arc_sweep", 100), p.get("ratio", 0))
    if fam == "star":
        return _rounded_d(_fit(_star_points(p["points"], p["inner"] / 100), 0, 0, w, h), p.get("radius", 0))
    if fam == "polygon":
        return _poly(_fit(_star_points(p["sides"], None), 0, 0, w, h))
    if fam == "arrow":
        return _poly([(x * w, y * h) for x, y in _ARROW])
    if fam == "parallelogram":
        return _poly(_parallelogram(w, h, p.get("skew", 0)))
    q = [(x * w, (y - 0.04) / 0.88 * h) for x, y in _HEART]       # heart: cubic segments through _HEART
    return (f"M{q[0][0]:.1f} {q[0][1]:.1f} " + " ".join(
        "C " + " ".join(f"{x:.1f} {y:.1f}" for x, y in q[i:i + 3]) for i in range(1, len(q), 3)) + " Z")


def _path_d(p, w, h):
    """The path (SVG d, in a w x h box) of a pen path: straight where a segment's handles are both 0, else a cubic curve."""
    out = []
    for sub in p.get("paths") or []:
        nodes, closed = sub["nodes"], bool(sub.get("closed")) and len(sub["nodes"]) > 2
        if len(nodes) < 2:
            continue
        out.append(f"M{_num(nodes[0][0] * w)} {_num(nodes[0][1] * h)}")
        for a, b in list(zip(nodes, nodes[1:])) + ([(nodes[-1], nodes[0])] if closed else []):
            if a[4] == a[5] == b[2] == b[3] == 0:
                out.append(f"L{_num(b[0] * w)} {_num(b[1] * h)}")
            else:
                out.append("C" + " ".join(_num(v) for v in ((a[0] + a[4]) * w, (a[1] + a[5]) * h, (b[0] + b[2]) * w,
                                                            (b[1] + b[3]) * h, b[0] * w, b[1] * h)))
        if closed:
            out.append("Z")
    return " ".join(out)


def bezier_points(a, b, steps=24):
    """Points along the cubic from node a to node b ([x, y, in dx, in dy, out dx, out dy], any units), ends included."""
    p0, p1 = (a[0], a[1]), (a[0] + a[4], a[1] + a[5])
    p2, p3 = (b[0] + b[2], b[1] + b[3]), (b[0], b[1])
    out = []
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        out.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                    u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))
    return out


def path_params(paths, color="#ffffff"):
    """(parameters, (cx, cy)) of a new pen path clip: paths [{"nodes": [[x, y, in dx, in dy, out dx, out dy], ...], "closed": bool}]
    in px (any origin; y down). The clip is as big as the paths (w x h), their nodes stored across that box, (cx, cy) is the middle
    of it in the nodes' own coordinates. A closed first path makes a fill, an open one a line."""
    pts = [(n[0], n[1]) for sub in paths for n in sub["nodes"]]
    if pts:
        bx0, bx1 = min(x for x, _ in pts), max(x for x, _ in pts)
        by0, by1 = min(y for _, y in pts), max(y for _, y in pts)
    for sub in paths:
        nodes = sub["nodes"]
        for a, b in list(zip(nodes, nodes[1:])) + ([(nodes[-1], nodes[0])] if sub.get("closed") and len(nodes) > 2 else []):
            # (a curve stays inside its control points' box: one whose handles stay inside the points' box cannot reach
            # past it, and its points along it change nothing - most of a text's hundreds of curves)
            hx, hy = (a[0] + a[4], b[0] + b[2]), (a[1] + a[5], b[1] + b[3])
            if min(hx) >= bx0 and max(hx) <= bx1 and min(hy) >= by0 and max(hy) <= by1:
                continue
            pts += bezier_points(a, b)
    x0, x1 = min(x for x, _ in pts), max(x for x, _ in pts)
    y0, y1 = min(y for _, y in pts), max(y for _, y in pts)
    w, h = max(x1 - x0, 1.0), max(y1 - y0, 1.0)
    norm = [{"nodes": [[(n[0] - x0) / w, (n[1] - y0) / h, n[2] / w, n[3] / h, n[4] / w, n[5] / h] + list(n[6:7]) for n in sub["nodes"]],
             "closed": bool(sub.get("closed")) and len(sub["nodes"]) > 2} for sub in paths]
    closed = bool(norm and norm[0]["closed"])
    p = {"key": "path.pen", "family": "path", "color": color, "paths": norm, "w": w, "h": h,
         "fill": closed, "stroke_on": not closed, "stroke": 8, "stroke_color": color, "stroke_align": "center", "join": "round"}
    return normalize(p), ((x0 + x1) / 2 if x1 > x0 else x0, (y0 + y1) / 2 if y1 > y0 else y0)


def _grid(p, w, h):
    """Lines of colour dividing the w x h box into gcols x grows cells; gratio > 0 holds the cells
    to that width / height (the grid is as large as fits, centred), gleft / gright / gtop / gbottom draw the outer edges."""
    cols, rows, s = p["gcols"], p["grows"], p["gline"]
    aw, ah = max(w - s, 1.0), max(h - s, 1.0)                 # (the lines stay inside the box)
    cw, ch = aw / cols, ah / rows
    if p["gratio"] > 0:
        cw = min(cw, ch * p["gratio"])
        ch = cw / p["gratio"]
    gw, gh = cw * cols, ch * rows
    x0, y0 = (w - gw) / 2, (h - gh) / 2
    xs = [x0 + i * cw for i in range(cols + 1)]
    ys = [y0 + j * ch for j in range(rows + 1)]
    xs = xs[(0 if p["gleft"] else 1):len(xs) - (0 if p["gright"] else 1)]
    ys = ys[(0 if p["gtop"] else 1):len(ys) - (0 if p["gbottom"] else 1)]
    d = "".join(f"M{_num(x)} {_num(y0)} V{_num(y0 + gh)} " for x in xs) + "".join(f"M{_num(x0)} {_num(y)} H{_num(x0 + gw)} " for y in ys)
    rgb, op = _alpha(p["color"])
    body = (f'<path d="{d}" fill="none" stroke="{rgb}" stroke-width="{s:g}" stroke-linecap="square"'
            + (f' stroke-opacity="{op:.3f}"' if op < 1 else "") + "/>") if d else ""
    return _svg(w, h, body)


def _shape(p, w, h, part=None):
    """part: only the "fill", only the "stroke", or only the shape's "mask" (white; what 邊緣淡出 measures from)."""
    d = outline_d(p, w, h)
    pad = overflow(p)
    body, defs = [], ""
    box = f'x="{-pad:g}" y="{-pad:g}" width="{w + 2 * pad:g}" height="{h + 2 * pad:g}"'

    def put(pre, make):
        """Add the fill / outline made by make(paint attributes): a picture shows through a mask
        of the same shape drawn in white."""
        nonlocal defs
        kind, value, gdefs = _paint(p, pre, w, h, pad)
        defs += gdefs
        if kind == "image":
            defs += (f'<mask id="m{pre[0]}" maskUnits="userSpaceOnUse" {box}><rect {box} fill="#000"/>'
                     f'{make("fill" if pre == "fill" else "stroke", "#fff", 1.0)}</mask>')
            body.append(f'<image {box} preserveAspectRatio="xMidYMid slice" mask="url(#m{pre[0]})" '
                        f'xlink:href="{value}"/>')
        elif kind == "gradient":
            body.append(make(pre, value, 1.0))
        else:
            rgb, op = _alpha(value)
            body.append(make(pre, rgb, op))

    def attr(prop, v, op):
        return f'{prop}="{v}"' + (f' {prop}-opacity="{op:.3f}"' if op < 1 else "")

    if part == "mask":
        return _svg(w, h, f'<path d="{d}" fill-rule="evenodd" fill="#fff"/>', "", pad)
    if p.get("fill", True) and d and part != "stroke":
        put("fill", lambda prop, v, op: f'<path d="{d}" fill-rule="evenodd" {attr("fill", v, op)}/>')
    if stroked(p) and d and part != "fill":
        align, s = p.get("stroke_align", "inside"), p["stroke"]
        line = f'fill="none" stroke-linejoin="{p.get("join", "miter")}" stroke-miterlimit="{MITER_LIMIT}"'
        dash, wide, sd = dashes.of(p), s, d
        cap = p.get("stroke_line_cap", "butt") if p.get("family") == "path" and not dash else "butt"
        line_path, heads_d = None, ""
        if has_marks(p):                   # 箭頭端點: the marks, and the line stopping where a filled one starts
            from . import vector
            line_path, heads = vector.ends_of(vector.parse_d(d), p.get("stroke_start"), p.get("stroke_end"),
                                              float(p.get("stroke_start_size", 100)), float(p.get("stroke_end_size", 100)), s)
            if cap != "butt":                  # (線條端點 on the ends without a mark: pieces of their own, the line's are flat)
                heads.addPath(vector.end_caps(vector.parse_d(d), cap, s, *(p.get(f"stroke_{e}") in ("none", None) for e in ("start", "end"))))
                cap = "butt"
            sd, heads_d = vector.path_d(line_path), vector.path_d(heads)
        if dash:                           # the marks themselves, on the side of the edge they show on
            from . import vector
            sd = dashes.svg_d(dashes.of_path(line_path if line_path is not None else vector.parse_d(d), dash, s, align))
            line += f' stroke-linecap="{dash.cap}"'
        elif cap != "butt":
            line += f' stroke-linecap="{cap}"'
        if align == "center":
            put("stroke", lambda prop, v, op: f'<path d="{sd}" {line} {attr("stroke", v, op)} stroke-width="{s:g}"/>')
        else:                              # a solid one: twice as wide, half of it masked off by the shape
            wide = s if dash else 2 * s
            big = f'x="{-pad - s:g}" y="{-pad - s:g}" width="{w + 2 * (pad + s):g}" height="{h + 2 * (pad + s):g}"'
            if align == "inside":
                defs += f'<mask id="s" maskUnits="userSpaceOnUse" {big}><path d="{d}" fill-rule="evenodd" fill="#fff"/></mask>'
            else:
                defs += (f'<mask id="s" maskUnits="userSpaceOnUse" {big}><rect {big} fill="#fff"/>'
                         f'<path d="{d}" fill-rule="evenodd" fill="#000"/></mask>')
            put("stroke", lambda prop, v, op: f'<path d="{sd}" {line} {attr("stroke", v, op)} '
                                              f'stroke-width="{wide:g}" mask="url(#s)"/>')
        if heads_d:
            put("stroke", lambda prop, v, op: f'<path d="{heads_d}" fill-rule="nonzero" {attr("fill", v, op)}/>')
    return _svg(w, h, "\n".join(body), defs, pad)


def cover(p):
    """Parameters p (as at() gives them) drawn opaque: where the asset is, whatever its colours'
    alpha - what 套用至背景 works inside (a shape with neither fill nor outline: its fill)."""
    q = dict(p)
    for f in ("color", "color2", "stroke_color", "fill_color2", "stroke_color2"):
        if f in q:
            q[f] = "#ffffff"
    q["fill_type"] = q["stroke_type"] = "solid"
    for f in ("stops", "fill_stops", "stroke_stops"):
        if f in q:
            q[f] = [[x, "#ffffff"] for x, _c in q[f]]
    if q["family"] not in ("solid", "gradient") and not (q.get("fill", True) or stroked(q)):
        q["fill"] = True
    return q


def _empty(w, h):
    """An empty as the editor's preview shows it: its frame (dashed) and axes through the middle."""
    s = max(2.0, min(w, h) / 120)
    line = f'stroke="{EMPTY_COLOR}" stroke-width="{s:g}" fill="none"'
    return _svg(w, h, f'<rect x="{s / 2:g}" y="{s / 2:g}" width="{max(w - s, 1):g}" height="{max(h - s, 1):g}" {line} '
                      f'stroke-dasharray="{4 * s:g} {3 * s:g}"/>'
                      f'<path d="M0 {h / 2:g}H{w:g}M{w / 2:g} 0V{h:g}" {line}/>')


def svg(p, editing=False, part=None):
    """The SVG text of asset parameters p as at() gives them (editing: the editor's preview, which
    also shows an empty - nothing otherwise)."""
    w, h = p["w"], p["h"]
    if p["family"] == "empty":
        return _empty(w, h) if editing else _svg(w, h, "")
    if p["family"] == "particles":
        return _svg(w, h, "")                    # (a particle object: see-through; the particle system draws into it)
    if p["family"] == "solid":
        return _svg(w, h, f'<rect width="{w}" height="{h}" {_fill(p["color"])}/>')
    if p["family"] == "gradient":
        return _gradient(p, w, h)
    if p["family"] == "grid":
        if part == "mask":                       # (邊緣淡出 measures from the frame's edge)
            return _svg(w, h, f'<rect width="{w}" height="{h}" fill="#fff"/>')
        return _grid(p, w, h)
    return _shape(p, w, h, part)


def store(media_dir, p, have=None):
    """Write the SVG of p (at its start) into media_dir/.內建素材, named after its content
    (an identical one is reused). Returns its path. have: {folder: the names in it}, kept by a caller that stores many."""
    text = svg(at(p, 0))
    d = os.path.join(media_dir, FOLDER)
    name = f"{p['family']}-{hashlib.sha1(text.encode('utf-8')).hexdigest()[:12]}.svg"
    path = os.path.join(d, name)
    if have is not None:                                # (restore: thousands of clips - the folder is read once, not asked per clip)
        if d not in have:
            os.makedirs(d, exist_ok=True)
            have[d] = set(os.listdir(d))
        if name in have[d]:
            return path.replace("\\", "/")
        have[d].add(name)
    else:
        os.makedirs(d, exist_ok=True)
    if not os.path.exists(path):
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(path + ".tmp", path)
    return path.replace("\\", "/")


def item(p, path):
    """A library-item-like dict for placing or replacing with asset p (stored at path)."""
    w, h = size_at(p, 0)
    return {"kind": "image", "name": name_of(p), "path": path, "width": w, "height": h}


def test_source(name):
    """The file of the test picture name, in the program's folder."""
    return os.path.join(TEST_DIR, name + ".png")


def test_thumb_source(name):
    """What the panel's thumbnail of a test picture is made from: the small copy beside hq/ when there is one (quicker to read)."""
    small = os.path.join(os.path.dirname(TEST_DIR), name + ".png")
    return small if os.path.exists(small) else test_source(name)


def test_item(media_dir, name):
    """A library-item-like dict for placing test picture name, copied into media_dir/.內建素材
    (so the project holds what it shows). OSError when it cannot be."""
    with open(test_source(name), "rb") as fh:
        data = fh.read()
    d = os.path.join(media_dir, FOLDER)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"test-{name}-{hashlib.sha1(data).hexdigest()[:12]}.png")
    if not os.path.exists(path):
        with open(path + ".tmp", "wb") as fh:
            fh.write(data)
        os.replace(path + ".tmp", path)
    return {"kind": "image", "name": name, "path": path.replace("\\", "/"), "width": TEST_SIZE[0], "height": TEST_SIZE[1]}


TRANSITION_DIR = os.path.dirname(TEST_DIR)            # images/: transition-a.png, transition-b.png


def transition_item(media_dir, which):
    """The picture a new transition's placeholder which ("a" / "b") shows while it is edited (images/transition-<which>.png),
    copied into media_dir/.內建素材 as test pictures are: {kind, path, width, height} for edit.set_slot_preview. OSError when
    it cannot be."""
    src = os.path.join(TRANSITION_DIR, f"transition-{which}.png")
    with open(src, "rb") as fh:
        data = fh.read()
    d = os.path.join(media_dir, FOLDER)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"transition-{which}-{hashlib.sha1(data).hexdigest()[:12]}.png")
    if not os.path.exists(path):
        with open(path + ".tmp", "wb") as fh:
            fh.write(data)
        os.replace(path + ".tmp", path)
    w, h = struct.unpack(">II", data[16:24])            # (a PNG's IHDR)
    return {"kind": "image", "path": path.replace("\\", "/"), "width": w, "height": h}


def viz_file(media_dir):
    """The (empty) picture an Audio Visualizer clip stands on: one see-through pixel in
    media_dir/.內建素材. Returns its path."""
    d = os.path.join(media_dir, FOLDER)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, VIZ_NAME)
    if not os.path.exists(path):
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        with open(path + ".tmp", "wb") as fh:
            fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(bytes(5))) + chunk(b"IEND", b""))
        os.replace(path + ".tmp", path)
    return path.replace("\\", "/")


def redraw(path, media_dir):
    """The file that stands in for path, a lost file of a .內建素材 folder that its name is
    enough to make again (a test picture, the Audio Visualizer's) or a model that has since
    moved to .模型; made in media_dir. None when path is none of these."""
    p = (path or "").replace("\\", "/")
    if "/" + FOLDER + "/" not in p or os.path.exists(path):
        return None
    head = "/" + re.escape(FOLDER) + "/"
    test = re.search(head + r"test-(.+)-[0-9a-f]{12}\.png$", p)
    if test and test[1] in TEST_PICTURES:
        return test_item(media_dir, test[1])["path"]
    tx = re.search(head + r"transition-([ab])-[0-9a-f]{12}\.png$", p)
    if tx:
        return transition_item(media_dir, tx[1])["path"]
    if re.search(head + re.escape(VIZ_NAME) + "$", p):
        return viz_file(media_dir)
    model = re.search(head + r"models/([^/]+)$", p)
    if model:
        new = os.path.join(media_dir, MODEL_FOLDER, model[1])
        if os.path.exists(new):
            return new.replace("\\", "/")
    return None


def restore(clips, media_dir):
    """Make again the files of these clips' own pictures that are missing (a deleted
    .內建素材, a project copied without hidden files). Returns [(old path, new path)] of the
    clips that changed."""
    out = []
    have, there, drawn = {}, {}, {}
    for c in clips:
        p = c.get("asset")
        was = (c.get("media") or {}).get("path") or ""
        if not was and not p:
            continue
        if was and was not in there:                    # (each file asked about once: clips share them, and a slow drive answers in ms)
            there[was] = os.path.exists(was)
        if p and not (was and there[was]):
            # (store draws it as it is at its start: at() makes every value valid - normalize() first went through every
            #  keyframe, twice the time; the same shape again - thousands of clips share a few - is not drawn again)
            try:
                same = marshal.dumps(p, 2)
            except ValueError:
                same = None
            new = drawn.get(same) if same is not None else None
            if new is None:
                new = store(media_dir, p, have)
                if same is not None:
                    drawn[same] = new
            out.append((was, new))
            w, h = size_at(p, 0)
            c["media"] = {"path": new, "width": w, "height": h}
            continue
        if there[was]:
            continue                                    # (redraw only makes again what is not there)
        new = redraw(was, media_dir)
        if new:
            out.append((was, new))
            c["media"]["path"] = new
    return out


def restore_project(proj, media_dir):
    """restore() for all a project holds: also the masks, effect and component pictures and
    library items that use a file of .內建素材. Returns {old path: new path} of what was made
    again (mostly the same path)."""
    from . import library, project
    moved = {}

    kept = set()                                    # (paths found to need nothing: asked once, not once per clip)

    def fix(path, _role, _clip):
        if path in kept:
            return path
        new = moved.get(path) or redraw(path, media_dir)
        if not new:
            kept.add(path)
            return path
        moved[path] = new
        return new
    library.map_paths(proj, fix)                    # (first: an asset may be filled with one of these)
    made = restore(project.all_clips(proj), media_dir)
    moved.update(made)
    kept.update(new for _old, new in made)          # (just written or found: not asked about again)
    library.map_paths(proj, fix)                    # (whatever else named an asset's lost file)
    return moved


def move_models(proj, media_dir):
    """Models an older version kept in .內建素材/models are copied to .模型, and the project
    points at the copies: deleting .內建素材 must not lose them."""
    from . import library
    head = "/" + FOLDER + "/models/"

    def fix(path, role, _clip):
        if role != "solid" or head not in path.replace("\\", "/") or not os.path.isfile(path):
            return path
        new = os.path.join(media_dir, MODEL_FOLDER, os.path.basename(path))
        try:
            os.makedirs(os.path.dirname(new), exist_ok=True)
            if not os.path.exists(new):
                shutil.copy2(path, new + ".tmp")
                os.replace(new + ".tmp", new)
        except OSError:
            return path
        return new.replace("\\", "/")
    library.map_paths(proj, fix)
