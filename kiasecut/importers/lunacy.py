"""Lunacy designs (.free) as 靜態元件: every top-level frame of a page becomes a static component whose layers are
KiaseCut's own - 內建素材 shapes and paths, text - so a picture drawn in Lunacy stays sharp at any size and costs no big file.

A .free file is a zip: document.json (pages, colour variables), pages/<id>.json (the layers) and a preview. A layer is
{"_t": kind, "transform": [x, y] or [a, b, x, c, d, y] (the 2 x 3 matrix to its parent: x' = a x + b y + x), "size": [w, h],
"fills": [{"color" | "colorId" | "gradient"}], "borders": [...], "layers": [...]}, the first in a list the lowest.
Colours are hex of 1 (grey, one digit), 2 (grey), 3 (rgb, a digit each), 4 (argb), 6 (rrggbb) or 8 (aarrggbb) digits. A layer's one fill or border
can also be written short: "fill" (a colour) / "fillId" (a colour variable), "border" with "thickness" and "linePos".

How each kind arrives:
  FRAME (top level)  the component (its fill as a 純色 layer under the rest - also with backgroundInExport off, as Lunacy's
                     exported pictures have it)
  RECT               a 矩形 (rotated and flipped by the clip); one whose corners were moved (edited) a 路徑
  TRIANGLE, PATH,    a 路徑: the points are fractions of the layer's size, [x, y], [x, y, mode, corner radius] or with the
  LINE, POLYGON      Bézier handles too (also fractions, where they are, not offsets): [..., out x, out y] (the handle towards the
                     next point; the one from the last is at the point) or [..., out x, out y, in x, in y]. A corner radius rounds
                     a corner between straight sides. "open" (a LINE's): a line, not filled.
  SHAPE              one 路徑 of all the outlines inside it, filled even-odd (as Lunacy draws them: a smaller outline inside a
                     letter is its hole; touching pieces join)
  TEXT               a text in a fixed 文字框 the layer's size, the font found by its PostScript name (one not installed is kept
                     by name: KiaseCut lists it as missing)
  OVAL               a 路徑; an arc (startAngle, angle - taken round a whole turn: -270° is 90°) a slice of it, with a
                     ratio a ring
  blendMode          the clip's 混合模式 (Sketch's numbers); one KiaseCut has not: an SVG
  a hidden layer     made all the same, on a hidden track (a hidden mask cuts nothing)
  GROUP, INSTANCE    a group clip of their layers, by the same name (an INSTANCE shows its COMPONENT's, with the texts'
                     overrides): 穿透 when plain, as in Lunacy; one with an opacity or a blur has them (and is not 穿透); a
                     mask (and a frame that cuts what is in it) is a group clip whose 遮罩 is the mask's shape
  a picture fill     an image clip (covering, fitted or stretched) cut to the layer's outline by a 路徑 mask
  a blur             a 模糊 effect: a layer's on it, a background blur on what is under it (套用至背景)
  SHAPE of a TEXT    the text; with other layers, combined by their boolOp (text as outlines: vector.text_layers)
  a gradient        a linear or radial gradient fill / border (the only one): KiaseCut's own (assets: a linear one at an angle, its
                     stops moved to Lunacy's ends; a radial one with its own ellipse, fill_ggeo)
What cannot be a layer of KiaseCut's (gradients over other fills, an angular gradient, a border not plain, a hue / colour blend...) is drawn as one SVG picture
(the group it is in, written to the project's Media/Lunacy folder); what even the SVG cannot draw stops the frame
(Unsupported), and the 剪映 import then keeps the exported picture.

swap_pictures() puts a component in the place of each picture of a project that was exported from a frame: same name as the
frame (an "@2x" style suffix left out) and the same shape.
"""
import bisect
import hashlib
import json
import math
import os
import re
import struct
import uuid
import zipfile

from .. import assets, edit, fonts, fx, masks, project, textlayout
from ..i18n import N_, tr

US = 1_000_000
EXT = ".free"
SVG_FOLDER = "Lunacy"                    # (in the project's Media folder)
ALIGNS = {0: "left", 1: "right", 2: "center", 3: "justify"}
VALIGNS = {0: "top", 1: "middle", 2: "bottom"}
BORDER_POS = {0: "center", 1: "inside", 2: "outside"}
DEFAULT_FONT_PX = 14.0
ASPECT_TOL = 0.02                         # a picture and a frame are the same shape within 2 %
SUFFIX = re.compile(r"@[0-9.]+x$", re.I)


class Unsupported(Exception):
    """A layer neither KiaseCut's layers nor an SVG can show."""


# -- reading --------------------------------------------------------------------------------------------------------
def read(path):
    """{"path", "vars": {colour id: hex}, "components": {component id: layer}, "frames": [frame layer, ...]} of a .free file."""
    with zipfile.ZipFile(path) as z:
        doc = json.loads(z.read("document.json"))
        pages = [json.loads(z.read(f"pages/{pid}.json")) for pid in doc.get("pages", [])
                 if f"pages/{pid}.json" in z.namelist()]
    comps = {}

    def collect(layers):
        for l in layers:
            if l.get("_t") == "COMPONENT" and l.get("componentId"):
                comps.setdefault(l["componentId"], l)
            collect(l.get("layers") or [])
    for pg in pages:
        collect(pg.get("layers") or [])
    frames = [l for pg in pages for l in pg.get("layers") or [] if l.get("_t") in ("FRAME", "COMPONENT")]
    return {"path": path.replace("\\", "/"), "vars": colour_vars(doc), "components": comps, "frames": frames}


def colour_vars(doc):
    """{colour id: hex} of a document.json: its colour variables (older files' colorVariables; variableCollections - their
    first theme's value) and colour styles."""
    out = {v["id"]: v.get("value", "0") for v in doc.get("colorVariables", []) if isinstance(v, dict) and "id" in v}
    for col in doc.get("variableCollections") or []:
        for v in col.get("variables") or []:
            vals = v.get("values") or []
            if v.get("_t") == "COLOR" and "id" in v and vals and isinstance(vals[0], dict):
                out.setdefault(v["id"], vals[0].get("value", "0"))
    for st in doc.get("colorStyles") or []:
        if isinstance(st, dict) and "id" in st and isinstance(st.get("fill"), str):
            out.setdefault(st["id"], st["fill"])
    return out


def frame_name(f):
    return f.get("name") or "Frame"


def rgba(text):
    """[r, g, b, a] (0 - 1) of a Lunacy colour."""
    s = str(text or "0").strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]+", s):
        return [0.0, 0.0, 0.0, 1.0]
    if len(s) == 1:
        s = s * 6
    elif len(s) == 2:
        s = s * 3
    elif len(s) in (3, 4):
        s = "".join(ch * 2 for ch in s)
    if len(s) == 6:
        s = "ff" + s
    if len(s) != 8:
        return [0.0, 0.0, 0.0, 1.0]
    return [int(s[i:i + 2], 16) / 255 for i in (2, 4, 6, 0)]          # (alpha first: AARRGGBB, ARGB)


# -- gradients ------------------------------------------------------------------------------------------------------
def gradient_params(pre, g, lw, lh, frac, w, h):
    """The fill ("fill") / outline ("stroke") parameters of an asset w x h px painted with Lunacy gradient g (Builder.gradient: in
    the layer's lw x lh box; frac(x, y) a point of that box as fractions of the asset's). A linear one is KiaseCut's own at an
    angle, its stops moved to where Lunacy's ends fall on it (still editable as any); a radial one keeps its own shape (*_ggeo)."""
    (fx, fy), (tx, ty) = frac(g["from"][0] * lw, g["from"][1] * lh), frac(g["to"][0] * lw, g["to"][1] * lh)
    stops = g["stops"]
    out = {pre + "_type": "gradient", ("color" if pre == "fill" else "stroke_color"): stops[0][1]}
    if g["radial"]:
        if g["side"] is not None:
            sx, sy = frac(g["side"][0] * lw, g["side"][1] * lh)
        else:                            # (a circle: the second axis as long as the first, square to it in px)
            ax, ay = (g["to"][0] - g["from"][0]) * lw, (g["to"][1] - g["from"][1]) * lh
            sx, sy = frac(g["from"][0] * lw - ay, g["from"][1] * lh + ax)
        out.update({pre + "_gtype": "radial", pre + "_ggeo": [fx, fy, tx, ty, sx, sy],
                    pre + "_stops": [[x, c] for x, c in stops]})
        return out
    dx, dy = (tx - fx) * w, (ty - fy) * h
    length = math.hypot(dx, dy)
    if length < 1e-9:                    # (no length: the last colour everywhere)
        return {pre + "_type": "solid", ("color" if pre == "fill" else "stroke_color"): stops[-1][1]}
    ux, uy = dx / length, dy / length
    half = (abs(ux) * w + abs(uy) * h) / 2               # (assets._grad_def: the gradient spans the box along its angle)
    base = (fx * w - (w / 2 - ux * half)) * ux + (fy * h - (h / 2 - uy * half)) * uy
    out.update({pre + "_gtype": "linear", pre + "_angle": math.degrees(math.atan2(dy, dx)),
                pre + "_stops": _in_range([((base + x * length) / (2 * half), c) for x, c in stops])})
    return out


def _in_range(stops):
    """Stops [(position, colour)] in order held to 0 - 1 as the gradient looks: past an end, the colour there takes its place."""
    def at(u):
        if u <= stops[0][0]:
            return list(stops[0][1])
        for (a, ca), (b, cb) in zip(stops, stops[1:]):
            if u <= b:
                k = (u - a) / (b - a) if b > a else 1.0
                return [p + (q - p) * k for p, q in zip(ca, cb)]
        return list(stops[-1][1])
    out = [[x, list(c)] for x, c in stops if 0.0 <= x <= 1.0]
    if stops[0][0] < 0.0:
        out.insert(0, [0.0, at(0.0)])
    if stops[-1][0] > 1.0:
        out.append([1.0, at(1.0)])
    if len(out) < 2:                     # (all of it past one end)
        c = out[0][1] if out else at(0.0 if stops[0][0] > 1.0 else 1.0)
        out = [[0.0, c], [1.0, list(c)]]
    return out


# -- matrices: [a, b, x, c, d, y] ----------------------------------------------------------------------------------
IDENTITY = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)


def matrix(l):
    t = l.get("transform")
    if isinstance(t, list) and len(t) == 6:
        return tuple(float(v) for v in t)
    if isinstance(t, list) and len(t) == 2:
        return (1.0, 0.0, float(t[0]), 0.0, 1.0, float(t[1]))
    p = l.get("pos")
    if isinstance(p, list) and len(p) == 2:
        return (1.0, 0.0, float(p[0]), 0.0, 1.0, float(p[1]))
    return IDENTITY


def mul(m, n):
    a, b, x, c, d, y = m
    a2, b2, x2, c2, d2, y2 = n
    return (a * a2 + b * c2, a * b2 + b * d2, a * x2 + b * y2 + x, c * a2 + d * c2, c * b2 + d * d2, c * x2 + d * y2 + y)


def apply(m, x, y):
    return m[0] * x + m[1] * y + m[2], m[3] * x + m[4] * y + m[5]


def decompose(m):
    """(rotation ° clockwise, scale x, scale y - less than 0: flipped) of a matrix."""
    a, _b, _x, c, d, _y = m
    sx = math.hypot(a, c) or 1e-9
    rot = math.degrees(math.atan2(c, a))
    sy = (a * d - m[1] * c) / sx
    return rot, sx, sy


# -- layers' fills and outlines ---------------------------------------------------------------------------------------
PATH_KINDS = ("RECT", "PATH", "TRIANGLE", "LINE", "POLYGON", "OVAL")
GROUP_KINDS = ("GROUP", "INSTANCE", "FRAME", "COMPONENT")
BLUR = "builtin:blur"
BLUR_SIZE = 1.5                                           # KiaseCut's 模糊 大小 (and 陰影 模糊) per px of Lunacy's blur radius: Lunacy's
                                                          # Gaussian has sigma = radius / 2, KiaseCut's size / 3 (fitted on a Lunacy export)
BLUR_DEFAULT = 0.0
BLUR_KINDS = {0: "layer", 3: "background"}
BLENDS = {0: "normal", 1: "darken", 2: "multiply", 3: "color_burn", 4: "lighten", 5: "screen", 6: "color_dodge", 7: "overlay",
          8: "soft_light", 9: "hard_light", 10: "difference", 11: "exclusion", 17: "add"}      # Lunacy's (Sketch's) blendMode numbers             # Lunacy's blur "type": 圖層模糊, 背景模糊 (others: not known)
KAPPA = 0.5522847                                         # (a quarter circle's handles, of its radius)
NAMES = {"RECT": N_("矩形"), "PATH": N_("路徑"), "TRIANGLE": N_("三角形"), "SHAPE": N_("形狀"), "LINE": N_("直線"),
         "POLYGON": N_("多邊形"), "OVAL": N_("橢圓"), "TEXT": N_("文字")}


def layer_name(l):
    return l.get("name") or tr(NAMES.get(l.get("_t"), N_("圖層")))


def picture_fill(l):
    """{"image": file in the .free's images/, "mode": how it fills (0 tile, 1 cover, 2 stretch, 3 fit), "opacity", "fill": the
    fill} of a layer's topmost shown picture fill, None when it has none."""
    shown = [f for f in fills_of(l) if f.get("enabled", True) is not False and f.get("visible", True) is not False]
    for f in reversed(shown):
        pat = f.get("pattern") if isinstance(f.get("pattern"), dict) else {}
        img = pat.get("image") or f.get("image")
        if isinstance(img, str) and img:
            return {"image": img, "mode": int(pat.get("type", 1) or 0) or 1, "opacity": float(f.get("opacity", 1.0)), "fill": f}
    return None


def needs_boolean(l):
    """Whether SHAPE l has to be combined as Lunacy does (shape_qpath) - it has a text, or a layer subtracted or intersected -
    rather than its outlines filled even-odd (which is right for holes and pieces apart, and keeps the curves)."""
    for ch in l.get("layers") or []:
        if ch.get("visible") is False or ch.get("hidden"):
            continue
        if ch.get("_t") == "TEXT" or int(ch.get("boolOp", 0) or 0) in (1, 2) or (ch.get("_t") == "SHAPE" and needs_boolean(ch)):
            return True
    return False


def qpath_subpaths(qp):
    """[{"nodes", "closed"}] (subpaths() form) of a QPainterPath: its moves, lines and cubics; a subpath that ends where it
    started is closed."""
    from PySide6.QtGui import QPainterPath
    out, cur, i, n = [], None, 0, qp.elementCount()
    while i < n:
        e = qp.elementAt(i)
        if e.type == QPainterPath.MoveToElement:
            cur = [[e.x, e.y, 0.0, 0.0, 0.0, 0.0]]
            out.append(cur)
        elif e.type == QPainterPath.LineToElement and cur is not None:
            cur.append([e.x, e.y, 0.0, 0.0, 0.0, 0.0])
        elif e.type == QPainterPath.CurveToElement and cur is not None and i + 2 < n:
            c2, end = qp.elementAt(i + 1), qp.elementAt(i + 2)
            cur[-1][4:6] = [e.x - cur[-1][0], e.y - cur[-1][1]]
            cur.append([end.x, end.y, c2.x - end.x, c2.y - end.y, 0.0, 0.0])
            i += 2
        i += 1
    subs = []
    for nodes in out:
        closed = len(nodes) > 2 and abs(nodes[0][0] - nodes[-1][0]) < 1e-6 and abs(nodes[0][1] - nodes[-1][1]) < 1e-6
        if closed:
            last = nodes.pop()
            nodes[0][2:4] = last[2:4]
        if len(nodes) > 1:
            subs.append({"nodes": nodes, "closed": closed or len(nodes) > 2})
    return subs


def hidden(l):
    """Whether layer l is hidden in Lunacy."""
    return l.get("visible") is False or bool(l.get("hidden"))


def track(tid, c):
    """A track of its own for clip c: hidden when c was made of a hidden layer."""
    t = {"id": tid, "kind": "video", "name": c["name"], "clips": [c]}
    if c.pop("_hidden", False):
        t["hidden"] = True
    return t


def lone_text(l):
    """A SHAPE that is one TEXT (Lunacy makes them: a text turned into a shape) as that TEXT, in the shape's place, with its
    fill, opacity and blur; None for any other layer."""
    if l.get("_t") != "SHAPE":
        return None
    kids = [ch for ch in l.get("layers") or [] if ch.get("visible") is not False and not ch.get("hidden")]
    if len(kids) != 1 or kids[0].get("_t") != "TEXT":
        return None
    t = {k: v for k, v in kids[0].items() if k not in ("fill", "fillId", "fills", "pos", "boolOp")}
    t["transform"] = list(mul(matrix(l), matrix(kids[0])))
    for k in ("fill", "fillId", "fills", "opacity", "blur", "shadows", "blendMode", "mask"):
        if k in l:
            t[k] = l[k]
    if not fills_of(t):
        t["fills"] = fills_of(kids[0])
    return t


def blur_of(l):
    """(kind, radius) of a layer's blur: "layer" (its own picture) or "background" (what is under it); None for none."""
    b = l.get("blur")
    if not isinstance(b, dict) or b.get("enabled", True) is False:
        return None
    radius = float(b.get("radius", BLUR_DEFAULT) or 0)      # (no radius written: Lunacy's default)
    if radius <= 0:
        return None
    kind = BLUR_KINDS.get(int(b.get("type", 0) or 0))
    if kind is None:
        raise Unsupported("blur")
    return kind, radius


def fills_of(l):
    """A layer's fills: its "fills", or the one written short ("fill" / "fillId")."""
    if l.get("fills"):
        return l["fills"]
    if l.get("fillId") or isinstance(l.get("fill"), str):
        return [{"color": l.get("fill", "0"), "colorId": l.get("fillId")}]
    return []


def borders_of(l):
    """A layer's borders: its "borders", or the one written short ("border", "thickness", "linePos")."""
    if l.get("borders"):
        return l["borders"]
    if l.get("borderId") or isinstance(l.get("border"), str):
        return [{"color": l.get("border", "0"), "colorId": l.get("borderId"), "thickness": l.get("thickness", 1),
                 "pos": l.get("linePos", 0)}]
    return []


def subpaths(l):
    """The outline of a RECT / PATH / TRIANGLE / LINE / POLYGON layer in its own px: [{"nodes": [[x, y, in dx, in dy, out dx,
    out dy], ...], "closed": bool}] (the handles as offsets from their node, as KiaseCut's paths have them); Unsupported for
    another kind or one without points."""
    kind = l.get("_t")
    w, h = (float(v) for v in (l.get("size") or (0, 0)))
    if kind == "RECT" and not (l.get("edited") and l.get("points")):
        return [{"nodes": [[0.0, 0.0, 0, 0, 0, 0], [w, 0.0, 0, 0, 0, 0], [w, h, 0, 0, 0, 0], [0.0, h, 0, 0, 0, 0]], "closed": True}]
    if kind not in PATH_KINDS:
        raise Unsupported(kind)
    if kind == "OVAL":
        if any(k in l for k in ("angle", "startAngle", "ratio")):          # (an arc or a ring)
            return _arc(w, h, float(l.get("startAngle", 0.0)), float(l.get("angle", 2 * math.pi)),
                        float(l.get("ratio", 0.0)))
        rx, ry = w / 2, h / 2
        kx, ky = rx * KAPPA, ry * KAPPA
        return [{"nodes": [[rx, 0.0, -kx, 0.0, kx, 0.0], [w, ry, 0.0, -ky, 0.0, ky], [rx, h, kx, 0.0, -kx, 0.0],
                           [0.0, ry, 0.0, ky, 0.0, -ky]], "closed": True}]
    pts = l.get("points") or ([[0.5, 0], [1, 1], [0, 1]] if kind == "TRIANGLE" else None)
    if not pts or any(not isinstance(p, list) or len(p) not in (2, 4, 6, 8) for p in pts):
        raise Unsupported(kind)
    nodes, radii = [], []
    for p in pts:
        x, y = float(p[0]) * w, float(p[1]) * h
        ox, oy = (float(p[4]) * w - x, float(p[5]) * h - y) if len(p) >= 6 else (0.0, 0.0)
        ix, iy = (float(p[6]) * w - x, float(p[7]) * h - y) if len(p) >= 8 else (0.0, 0.0)
        nodes.append([x, y, ix, iy, ox, oy])
        radii.append(float(p[3]) if len(p) >= 4 else 0.0)
    closed = not l.get("open")
    if closed and len(nodes) > 2 and abs(nodes[0][0] - nodes[-1][0]) < 1e-6 and abs(nodes[0][1] - nodes[-1][1]) < 1e-6:
        last = nodes.pop()                                # (the last point on the first: one node, the way in is the last's)
        radii.pop()
        if not any(nodes[0][2:4]):
            nodes[0][2:4] = last[2:4]
    if any(radii):
        nodes = _rounded(nodes, radii, closed)
    return [{"nodes": nodes, "closed": closed}]


ARC_SIGN = 1.0                                            # (which way Lunacy's angles turn, y down)


def _arc_nodes(cx, cy, rx, ry, a0, sweep):
    """Nodes along the ellipse (cx, cy, rx, ry) from angle a0 turning sweep (radians, y down: positive is clockwise), cubics of at
    most a quarter turn each: [x, y, in dx, in dy, out dx, out dy]."""
    n = max(1, math.ceil(abs(sweep) / (math.pi / 2) - 1e-9))
    step = sweep / n
    k = 4 / 3 * math.tan(step / 4)
    pt = lambda a: (cx + rx * math.cos(a), cy + ry * math.sin(a))
    tan = lambda a: (-rx * math.sin(a) * k, ry * math.cos(a) * k)          # (the handle along the way it turns)
    out = []
    for i in range(n + 1):
        a = a0 + step * i
        x, y = pt(a)
        tx, ty = tan(a)
        out.append([x, y, -tx if i else 0.0, -ty if i else 0.0, tx if i < n else 0.0, ty if i < n else 0.0])
    return out


def _arc(w, h, start, angle, ratio):
    """A Lunacy OVAL that is an arc: a pie slice from start turning angle (radians; a whole turn or more: the whole ellipse), or a
    ring of it when ratio (the hole's size, of the ellipse's) is above 0."""
    cx, cy, rx, ry = w / 2, h / 2, w / 2, h / 2
    turn = angle % (2 * math.pi)                          # (-270° is the same arc as 90°: as Lunacy draws it)
    whole = turn < 1e-6 or turn > 2 * math.pi - 1e-6
    a0, sweep = ARC_SIGN * start, ARC_SIGN * (2 * math.pi if whole else turn)
    outer = _arc_nodes(cx, cy, rx, ry, a0, sweep)
    r = max(0.0, min(1.0, ratio))
    if whole:
        def closed(nodes):                                # (the last node is the first: it keeps the way in)
            last = nodes.pop()
            nodes[0][2:4] = last[2:4]
            return {"nodes": nodes, "closed": True}
        subs = [closed(outer)]
        if r > 0:
            subs.append(closed(_arc_nodes(cx, cy, rx * r, ry * r, a0, -sweep)))
        return subs
    if r > 0:
        inner = _arc_nodes(cx, cy, rx * r, ry * r, a0 + sweep, -sweep)
        return [{"nodes": outer + inner, "closed": True}]
    return [{"nodes": outer + [[cx, cy, 0.0, 0.0, 0.0, 0.0]], "closed": True}]


def _rounded(nodes, radii, closed):
    """nodes with each corner of radius r > 0 between straight sides (no handles) rounded: two nodes on its sides, joined by
    the circle's arc (a cubic)."""
    out, n = [], len(nodes)
    for i, node in enumerate(nodes):
        r = radii[i]
        has_sides = closed or 0 < i < n - 1
        if r <= 0 or not has_sides or any(node[2:6]):
            out.append(node)
            continue
        prev, nxt = nodes[i - 1], nodes[(i + 1) % n]
        if any(prev[4:6]) or any(nxt[2:4]):
            out.append(node)
            continue
        ux, uy = prev[0] - node[0], prev[1] - node[1]
        vx, vy = nxt[0] - node[0], nxt[1] - node[1]
        lu, lv = math.hypot(ux, uy), math.hypot(vx, vy)
        if lu < 1e-9 or lv < 1e-9:
            out.append(node)
            continue
        ux, uy, vx, vy = ux / lu, uy / lu, vx / lv, vy / lv
        theta = math.acos(max(-1.0, min(1.0, ux * vx + uy * vy)))       # the angle inside the corner
        if theta < 1e-6 or theta > math.pi - 1e-6:
            out.append(node)
            continue
        t = min(r / math.tan(theta / 2), lu / 2, lv / 2)                  # how far along each side the arc starts
        rad = t * math.tan(theta / 2)
        k = 4 / 3 * math.tan((math.pi - theta) / 4) * rad                # the arc's handles
        a = [node[0] + ux * t, node[1] + uy * t, 0.0, 0.0, -ux * k, -uy * k]
        b = [node[0] + vx * t, node[1] + vy * t, -vx * k, -vy * k, 0.0, 0.0]
        out += [a, b]
    return out


# -- fonts ------------------------------------------------------------------------------------------------------------
def _ps_names(path):
    """The PostScript names (name ID 6) of the faces of a font file, {name: face index}. Only the table directories and the
    name tables are read (the whole files were: 1.4 s for a thousand fonts, the first .free opened)."""
    out = {}
    try:
        fh = open(path, "rb")
    except OSError:
        return out
    with fh:
        def at(off, n):
            fh.seek(off)
            got = fh.read(n)
            if len(got) < n:
                raise struct.error("short")
            return got
        try:
            head = at(0, 12)
            offsets = [0]
            if head[:4] == b"ttcf":
                n = struct.unpack_from(">I", head, 8)[0]
                offsets = list(struct.unpack(f">{n}I", at(12, 4 * n)))
        except (struct.error, OSError):
            return out
        for face, off in enumerate(offsets):
            try:
                num = struct.unpack(">H", at(off + 4, 2))[0]
                dirs = at(off + 12, 16 * num)
                for i in range(num):
                    tag, _sum, toff, tlen = struct.unpack_from(">4sIII", dirs, 16 * i)
                    if tag != b"name":
                        continue
                    data = at(toff, tlen)
                    _fmt, count, strings = struct.unpack_from(">HHH", data, 0)
                    for r in range(count):
                        pid, eid, _lang, nid, length, soff = struct.unpack_from(">HHHHHH", data, 6 + 12 * r)
                        if nid != 6:
                            continue
                        raw = data[strings + soff:strings + soff + length]
                        name = raw.decode("utf-16-be", "ignore") if pid in (0, 3) or (pid == 2 and eid == 1) else \
                            raw.decode("latin-1", "ignore")
                        if name:
                            out.setdefault(name, face)
            except (struct.error, OSError):
                continue
    return out


_FONTS = None


def font_path(name):
    """The installed font file (fonts.join form) whose PostScript name is name; else "<name>.ttf", which KiaseCut lists as a
    missing font (and finds again once a file of that name is installed)."""
    global _FONTS
    if not name:
        return project.DEFAULT_FONT
    if _FONTS is None:
        _FONTS = {}
        for p in fonts.font_files():
            for ps, face in _ps_names(p).items():
                _FONTS.setdefault(ps.lower(), fonts.join(p, face))
    return _FONTS.get(name.lower()) or f"{name}.ttf"


def line_height(path):
    """A font's ascent + descent in ems (KiaseCut's line pitch before its 行距); 1 for a font that is not here."""
    if not fonts.exists(path):
        return 1.0
    try:
        asc, desc = textlayout.font(path, 100).getmetrics()
    except (OSError, ValueError):
        return 1.0
    return (asc + desc) / 100


# -- building a frame --------------------------------------------------------------------------------------------------
class Builder:
    """The layers of one frame as KiaseCut clips, on a cw x ch canvas (frame px times k)."""

    def __init__(self, doc, frame, k, media_dir=None):
        self.doc, self.frame, self.k = doc, frame, k
        fw, fh = frame.get("size") or (1920, 1080)
        self.cw, self.ch = max(1, round(fw * k)), max(1, round(fh * k))
        self.media_dir = media_dir
        self.clips, self.warnings = [], []
        self.tag = False                    # (KiaseDesign's .free: each clip told the layer it was made of - free_id - and
        self._src, self.at = [], {}         # where each layer was: at[layer id] = its matrix, layer px -> canvas px)
        self._plain = 0                     # (inside an INSTANCE: its component's layers are not this frame's - not told apart)

    # colours and paints
    def colour(self, f):
        if f.get("colorId") and f["colorId"] in self.doc["vars"]:
            c = rgba(self.doc["vars"][f["colorId"]])
        else:
            c = rgba(f.get("color", "0"))
        if f.get("opacity") is not None:
            c[3] *= float(f["opacity"])
        return c

    def fill(self, l):
        """The paint of a layer's (topmost shown) fill: a colour, a gradient (gradient()) when it is the only fill, None when it has
        none; Unsupported for a picture or a gradient over other fills."""
        shown = [f for f in fills_of(l) if f.get("enabled", True) is not False and f.get("visible", True) is not False]
        if len(shown) == 1 and "gradient" in shown[0]:
            return self.gradient(shown[0])
        if any("gradient" in f or "image" in f or f.get("type") not in (None, 0) for f in shown):
            raise Unsupported("fill")
        return self.colour(shown[-1]) if shown else None

    def gradient(self, f):
        """Fill / border f's linear or radial gradient: {"radial": bool, "from", "to", "side" (fractions of the layer's box; side
        None: a circle), "stops": [(position, colour)]} - a colour when it has one stop."""
        g = f["gradient"]
        if g.get("type", 0) not in (0, 1):
            raise Unsupported("gradient")
        a = float(f["opacity"]) if f.get("opacity") is not None else 1.0
        stops = []
        for st in g.get("stops") or []:
            c = self.colour(st)
            c[3] *= a
            stops.append((float(st.get("pos", 0)), c))
        stops.sort(key=lambda q: q[0])
        if not stops:
            raise Unsupported("gradient")
        if len(stops) == 1:
            return stops[0][1]
        pt = lambda v, d: (float(v[0]), float(v[1])) if isinstance(v, list) and len(v) == 2 else d
        return {"radial": g.get("type", 0) == 1, "from": pt(g.get("from"), (0.5, 0.0)), "to": pt(g.get("to"), (0.5, 1.0)),
                "side": pt(g.get("side"), None), "stops": stops}

    def painted(self, p, lw, lh, frac):
        """Asset parameters p with their gradient paints (gradient(), in "color" / "stroke_color") as the asset's own: lw x lh the
        layer's box, frac(x, y) a point of it (layer px) as fractions of the asset's w x h box."""
        for pre, col in (("fill", "color"), ("stroke", "stroke_color")):
            if isinstance(p.get(col), dict):
                p.update(gradient_params(pre, p.pop(col), lw, lh, frac, p["w"], p["h"]))
        return p

    def border(self, l):
        shown = [b for b in borders_of(l) if b.get("enabled", True) is not False]
        if not shown:
            return None
        b = shown[-1]
        if len(shown) > 1 or b.get("dash") or b.get("type") not in (None, 0) and "gradient" not in b:
            raise Unsupported("border")
        return {"stroke_on": True, "stroke_color": self.gradient(b) if "gradient" in b else self.colour(b), "stroke": float(b.get("thickness", 1)) * self.k,
                "stroke_align": BORDER_POS.get(b.get("pos", 0), "center")}

    # clips
    def place(self, c, cx, cy, rot=0.0, flip_h=False, flip_v=False, opacity=1.0):
        """c at the canvas px (cx, cy) (its centre), as the clip's position."""
        tf = {"x": (cx - self.cw / 2) / (self.cw / 2), "y": -(cy - self.ch / 2) / (self.ch / 2), "scale": 1.0,
              "rotation": round(rot, 4) if abs(rot) > 1e-4 else 0.0, "opacity": opacity}
        if flip_h:
            tf["flip_h"] = True
        if flip_v:
            tf["flip_v"] = True
        c.update(id=edit.new_clip_id(), start_us=0, duration_us=US, source_start_us=0, transform=tf)
        if self.tag and self._src and "free_id" not in c:
            c["free_id"] = self._src[-1]
        self.clips.append(c)
        return c

    def asset_clip(self, p, name):
        return {"type": "image", "name": name, "asset": assets.normalize(p), "media": {"path": ""}}

    def background(self):
        f = self.frame                  # (its fill even with backgroundInExport off: Lunacy's own exports have it)
        try:
            col = self.fill(f)
        except Unsupported:
            self.warnings.append(tr("「{name}」的背景不是純色，沒有匯入").format(name=frame_name(f)))
            return
        if isinstance(col, dict):       # (a gradient: a 矩形 over the whole canvas)
            fw, fh = (float(v) or 1.0 for v in f.get("size") or (1, 1))
            p = {"key": "shape.rect", "family": "rect", "w": self.cw, "h": self.ch, "fill": True, "color": col, "radius": 0}
            self.place(self.asset_clip(self.painted(p, fw, fh, lambda x, y: (x / fw, y / fh)), tr("背景")), self.cw / 2, self.ch / 2)
        elif col and col[3] > 0:
            p = assets.make(assets.get("solid.custom"), assets.hex_of(col), None, self.cw, self.ch)
            self.place(self.asset_clip(p, tr("背景")), self.cw / 2, self.ch / 2)

    def outlines(self, l, m):
        """The outlines of a path-like layer under matrix m (frame px -> canvas): [{"nodes": [[x, y, in dx, in dy, out dx, out dy],
        ...], "closed": bool}] in canvas px (as assets.path_params takes them)."""
        kind = l.get("_t")
        if kind == "SHAPE" and needs_boolean(l):
            return qpath_subpaths(self.shape_qpath(l, m))
        if kind in ("SHAPE", "GROUP"):
            out = []
            for ch in l.get("layers") or []:
                if ch.get("visible") is False or ch.get("hidden"):
                    continue
                out += self.outlines(ch, mul(m, matrix(ch)))
            return out
        lin = lambda dx, dy: (m[0] * dx + m[1] * dy, m[3] * dx + m[4] * dy)
        return [{"nodes": [[*apply(m, n[0], n[1]), *lin(n[2], n[3]), *lin(n[4], n[5])] for n in sub["nodes"]], "closed": sub["closed"]}
                for sub in subpaths(l)]

    def path_layer(self, l, m, fill, border, name):
        subs = [sub for sub in self.outlines(l, m) if len(sub["nodes"]) > (2 if sub["closed"] else 1)]
        if not subs:
            return
        p, (cx, cy) = assets.path_params(subs)
        closed = subs[0]["closed"]
        p.update(fill=fill is not None and closed, color=fill or [1.0, 1.0, 1.0, 1.0], stroke_on=False, stroke_align="center")
        if border:
            p.update(border)
        x0, y0, lw, lh = cx - p["w"] / 2, cy - p["h"] / 2, *(float(v) for v in l.get("size") or (1, 1))

        def frac(x, y):
            X, Y = apply(m, x, y)
            return (X - x0) / p["w"], (Y - y0) / p["h"]
        self.painted(p, lw or 1.0, lh or 1.0, frac)
        self.place(self.asset_clip(p, name), cx, cy)

    def layer(self, l, parent, as_group=False):
        """Clips of layer l, whose parent's matrix (frame px -> canvas px) is parent. as_group: a group-like layer becomes a
        group clip even when it needs none (it gets an effect)."""
        if not self.tag or self._plain or not l.get("id") or (self._src and self._src[-1] == l["id"]):
            return self._layer(l, parent, as_group)
        self.at.setdefault(l["id"], mul(parent, matrix(l)))
        self._src.append(l["id"])
        try:
            return self._layer(l, parent, as_group)
        finally:
            self._src.pop()

    def _layer(self, l, parent, as_group=False):
        if hidden(l):                                       # (made all the same, on hidden tracks: as in Lunacy, there to show)
            n = len(self.clips)
            try:
                self.layer(dict(l, visible=True, hidden=False), parent, as_group)
            except Unsupported:                             # (what cannot be made of it does not stop the frame: it shows nothing)
                del self.clips[n:]
            for c in self.clips[n:]:
                c["_hidden"] = True
            return
        if float(l.get("opacity", 1.0)) <= 0:
            return
        blur = blur_of(l)
        if blur:
            return self.blurred(l, parent, *blur)
        inner = lone_text(l)
        if inner is not None:
            return self._layer(inner, parent, as_group)          # (the SHAPE it is in is the layer it was made of)
        blend = BLENDS.get(l.get("blendMode")) if l.get("blendMode") else None
        if blend:                                           # (a blend mode KiaseCut has: on the clip it makes, one group of several)
            n = len(self.clips)
            self.layer({k: v for k, v in l.items() if k != "blendMode"}, parent, as_group)
            c = self.grouped(n, layer_name(l)) if len(self.clips) > n + 1 else (self.clips[n] if len(self.clips) > n else None)
            if c is not None and blend != "normal":
                c["blend"] = blend
            return
        kind = l.get("_t")
        m = mul(parent, matrix(l))
        name = layer_name(l)
        opacity = float(l.get("opacity", 1.0))
        if kind in GROUP_KINDS:
            return self.group_layer(l, m, name, opacity, as_group)
        if l.get("mask") or l.get("shadows") and kind != "TEXT" or l.get("blendMode"):
            return self.svg_layer(l, parent, name)
        if kind == "TEXT":
            return self.text(l, m, name, opacity)
        if picture_fill(l) is not None and kind in PATH_KINDS + ("SHAPE",):
            return self.picture_layer(l, m, name, opacity)
        try:
            fill, border = self.fill(l), self.border(l)
        except Unsupported:
            return self.svg_layer(l, parent, name)
        if fill is None and border is None:
            return
        self.shape(l, m, name, fill, border, opacity, parent)

    def shape(self, l, m, name, fill, border, opacity=1.0, parent=None):
        """A path-like layer as a 內建素材 shape: a 矩形 (box) or a 路徑 (with neither fill nor border: an empty one)."""
        kind = l.get("_t")
        if kind == "RECT" and not (l.get("edited") and l.get("points")):
            radii = {float(p[3]) for p in l.get("points") or [] if isinstance(p, list) and len(p) >= 4}
            if len(radii) > 1:                              # (corners of different radii: a path)
                l = dict(l, edited=True)
            else:
                return self.box(dict(l, radius=l.get("radius") or (radii.pop() if radii else 0)), m, name, fill, border, opacity,
                                empty=fill is None and border is None)
        if kind in PATH_KINDS + ("SHAPE",):
            try:
                return self.path_layer(l, m, fill, border, name)
            except Unsupported:
                if parent is None:
                    raise
                return self.svg_layer(l, parent, name)
        raise Unsupported(kind)

    def group_layer(self, l, m, name, opacity, as_group):
        """A GROUP / INSTANCE / FRAME / COMPONENT: its layers laid out where it is, or - when it has to be one (a mask in it, a
        frame cutting what is in it, an opacity, as_group) - a group clip: a Lunacy mask is the group's 遮罩 (the mask layer at
        the bottom cuts the layers after it; drawn too when it has a fill)."""
        kind = l.get("_t")
        kids = list(l.get("layers") or [])
        if kind == "INSTANCE":
            comp = self.doc["components"].get(l.get("componentId"))
            if comp is None:
                raise Unsupported("instance")
            kids = self.overridden(comp.get("layers") or [], l.get("overrides") or [])
        frame = kind in ("FRAME", "COMPONENT")
        cut = frame and l.get("clipContent")
        n = len(self.clips)
        inside = kind == "INSTANCE" and self.tag            # (what it shows is its component's: made of the instance, not of
        self._plain += inside                               # the component's layers - those are written where they are)
        try:
            if cut:                                         # (the frame's own box cuts what is in it, and shows its fill)
                box = {"_t": "RECT", "size": l.get("size"), "radius": l.get("radius"), "fills": fills_of(l), "borders": borders_of(l)}
                self.masked(box, kids, m, name)
            else:
                if frame and (fills_of(l) or borders_of(l)):
                    self.box(dict(l, _t="RECT"), m, name)
                i = 0
                while i < len(kids):
                    if kids[i].get("mask") and not hidden(kids[i]):     # (a hidden mask cuts nothing)
                        j = next((j for j in range(i + 1, len(kids)) if kids[j].get("breakMask") or kids[j].get("mask") and not hidden(kids[j])),
                                 len(kids))
                        self.masked(kids[i], kids[i + 1:j], m, layer_name(kids[i]))
                        i = j
                    else:
                        self.layer(kids[i], m)
                        i += 1
        finally:
            self._plain -= inside
        g = self.grouped(n, name, opacity=opacity, force=True)          # (the layers' tree kept as it is in Lunacy)
        if g is not None and not (as_group or opacity < 1 or cut):    # (a plain group: 穿透, as Lunacy's are - what is in it
            g["blend"] = "pass_through"                                 # draws straight on what is under it, so a 背景模糊 sees it)

    def masked(self, mask, kids, m, name):
        """A group clip of kids cut by mask - its 遮罩, which cuts by the mask clip's alpha: so the mask is in the group opaque and
        not shown (Lunacy cuts by the mask's shape, whatever its fill's alpha), and what it shows itself (a fill, a border) is
        drawn as a layer of its own right under the group."""
        plain = {k: v for k, v in mask.items() if k not in ("mask", "blur", "shadows", "opacity", "blendMode", "breakMask")}
        if any(self._shows(f) for f in fills_of(plain)) or borders_of(plain):     # (with its blur, shadow...: drawn as it is)
            self.layer({k: v for k, v in mask.items() if k not in ("mask", "breakMask")}, m)
        n = len(self.clips)
        self.layer(dict({k: v for k, v in plain.items() if k not in ("fill", "fillId", "border", "borders")},
                        fills=[{"color": "F"}]), m)
        if len(self.clips) != n + 1:                         # (the mask must be one clip at the bottom)
            del self.clips[n:]
            raise Unsupported("mask")
        for ch in kids:
            self.layer(ch, m)
        g = self.grouped(n, name, force=True)
        g["matte"] = {"on": True, "show": False, "invert": False, "body": True}
        g["blend"] = "pass_through"                         # (as Lunacy: a 背景模糊 in it sees what is under the group)
        if self.tag and not self._plain and mask.get("id") and all(ch.get("id") for ch in kids):
            g["free_id"] = "+".join([mask["id"]] + [ch["id"] for ch in kids])     # (no layer of its own: these, side by side)

    def _shows(self, f):
        """Whether fill f draws anything (on, and not see-through)."""
        if f.get("enabled", True) is False or f.get("visible", True) is False:
            return False
        if "pattern" in f or "gradient" in f or "image" in f:
            return True
        return self.colour(f)[3] > 0

    def grouped(self, n, name, opacity=1.0, force=False):
        """The clips made since the n-th (bottom first) as one group clip in their place; nothing when none, and the clip itself
        when it is one and nothing needs a group (force)."""
        made = self.clips[n:]
        if not made:
            return None
        if len(made) == 1 and not force:
            made[0]["transform"]["opacity"] = round(made[0]["transform"].get("opacity", 1.0) * opacity, 6)
            return made[0]
        del self.clips[n:]
        tracks = [track("g" + uuid.uuid4().hex[:8], c) for c in made]
        g = {"type": "group", "name": name, "tracks": tracks, "matte": dict(project.GROUP_MATTE_DEFAULT)}
        return self.place(g, self.cw / 2, self.ch / 2, opacity=opacity)

    def blurred(self, l, parent, kind, radius):
        """Layer l with its blur: a 模糊 effect on what it is made of (canvas px: the radius as the layer is scaled) - the layer's
        own picture (Lunacy's 圖層模糊; a group, or a layer made of more than one clip, blurred as one group), or what is under it
        inside its shape (背景模糊: 套用至背景, the layer drawn over it)."""
        plain = {k: v for k, v in l.items() if k != "blur"}
        size = radius * BLUR_SIZE * abs(decompose(mul(parent, matrix(l)))[1])
        n = len(self.clips)
        self.layer(plain, parent, as_group=kind == "layer")
        if kind == "background" and len(self.clips) == n and l.get("_t") in PATH_KINDS + ("SHAPE",) and not fills_of(l) \
                and not borders_of(l):                       # (nothing to draw: it blurs what is under it, in its shape)
            self.shape(plain, mul(parent, matrix(l)), layer_name(l), None, None)
        made = self.clips[n:]
        if kind == "layer" and len(made) > 1:
            made = [self.grouped(n, layer_name(l), force=True)]
        for c in made:
            if kind == "background" and not c.get("asset"):
                self.warnings.append(tr("「{name}」的背景模糊只能放在形狀上，沒有匯入").format(name=layer_name(l)))
                continue
            e = fx.new_effect(BLUR, edit.new_effect_id())
            e["params"].update(radius=round(size, 3), radius_y=round(size, 3), extend=True)
            c.setdefault("effects", []).append(e)
            if kind == "background":
                c["backdrop"] = {"on": True, "hide": False}

    def picture(self, name):
        """The file of picture `name` of the .free (its images/ folder), copied to the project's Media/Lunacy folder once."""
        if not self.media_dir:
            raise Unsupported("picture")
        d = os.path.join(self.media_dir, SVG_FOLDER)
        out = os.path.join(d, os.path.basename(name)).replace("\\", "/")
        if not os.path.isfile(out):
            try:
                with zipfile.ZipFile(self.doc["path"]) as z:
                    data = z.read("images/" + name)
            except (KeyError, OSError, zipfile.BadZipFile):
                raise Unsupported("picture")
            os.makedirs(d, exist_ok=True)
            with open(out, "wb") as fh:
                fh.write(data)
        return out

    def picture_layer(self, l, m, name, opacity):
        """A layer filled with a picture: the picture as an image clip - covering the layer (pattern 1, Lunacy's default),
        fitted into it (3), stretched over it (2) - cut to the layer's outline with a 路徑 mask; a plain fill or border over the
        picture, a shape on top."""
        from PySide6.QtGui import QImageReader
        f = picture_fill(l)
        path = self.picture(f["image"])
        size = QImageReader(path).size()
        iw, ih = size.width(), size.height()
        if iw <= 0 or ih <= 0:
            raise Unsupported("picture")
        w, h = (float(v) for v in l.get("size") or (0, 0))
        rot, sx, sy = decompose(m)
        bw, bh = max(w * abs(sx), 1e-6), max(h * abs(sy), 1e-6)            # the layer's box, canvas px
        mode = int(f.get("mode", 1))
        if mode == 2:
            kx, ky = bw / iw, bh / ih
        else:
            kx = ky = (min if mode == 3 else max)(bw / iw, bh / ih)
        fit = min(self.cw / iw, self.ch / ih)                              # (an image clip fits the canvas at scale 1)
        c = {"type": "image", "name": name, "media": {"path": path, "width": iw, "height": ih}}
        cx, cy = apply(m, w / 2, h / 2)
        self.place(c, cx, cy, rot, flip_v=sy < 0, opacity=opacity * float(f.get("opacity", 1.0)))
        c["transform"]["scale"] = round(kx / fit, 6)
        if abs(kx - ky) > 1e-9:
            c["transform"]["scale_y"] = round(ky / fit, 6)
        fw, fh = iw * kx / abs(sx), ih * ky / abs(sy)                      # the picture's frame in the layer's px
        ox, oy = w / 2 - fw / 2, h / 2 - fh / 2
        outline = subpaths(l) if l.get("_t") != "SHAPE" else qpath_subpaths(self.shape_qpath(l, IDENTITY))
        if l.get("_t") == "RECT" and not (l.get("edited") and l.get("points")):
            r = float(l.get("radius") or next((p[3] for p in l.get("points") or [] if isinstance(p, list) and len(p) >= 4), 0))
            if r > 0:
                outline = [{"nodes": _rounded(outline[0]["nodes"], [r] * 4, True), "closed": True}]
        plain_rect = len(outline) == 1 and len(outline[0]["nodes"]) == 4 and not any(v for nd in outline[0]["nodes"] for v in nd[2:6])
        if not (plain_rect and fw <= w + 1e-6 and fh <= h + 1e-6):
            mk = edit._new_mask({}, masks.PATH, fw / max(fh, 1e-9))
            mk["paths"] = [{"nodes": [[(nd[0] - ox) / fw, (nd[1] - oy) / fh, nd[2] / fw, nd[3] / fh, nd[4] / fw, nd[5] / fh]
                                      for nd in sub["nodes"]], "closed": sub["closed"]} for sub in outline]
            c["mask"] = mk
        try:
            top, border = self.fill(dict(l, fills=[x for x in fills_of(l) if x is not f["fill"]])), self.border(l)
        except Unsupported:
            top, border = None, None
        if top is not None or border is not None:
            self.shape(dict(l, fills=[x for x in fills_of(l) if x is not f["fill"]]), m, name, top, border)

    def box(self, l, m, name, fill=None, border=None, opacity=1.0, empty=False):
        """A RECT as a 矩形; empty: drawn even with neither fill nor border (what a 背景模糊 works inside)."""
        if fill is None and border is None and not empty:
            fill, border = self.fill(l), self.border(l)
            if fill is None and border is None:
                return
        w, h = l.get("size") or (0, 0)
        rot, sx, sy = decompose(m)
        p = {"key": "shape.rect", "family": "rect", "w": abs(w * sx), "h": abs(h * sy), "fill": fill is not None,
             "color": fill or [1.0, 1.0, 1.0, 1.0], "radius": float(l.get("radius") or 0) * self.k}
        if border:
            p.update(border)
        self.painted(p, w or 1.0, h or 1.0, lambda x, y: (x / (w or 1.0), y / (h or 1.0)))
        cx, cy = apply(m, w / 2, h / 2)
        self.place(self.asset_clip(p, name), cx, cy, rot, flip_v=sy < 0, opacity=opacity)

    def overridden(self, layers, overrides):
        """A component's layers with an instance's text overrides (by the target layer's id)."""
        by = {o["target"][-1]: o for o in overrides if o.get("target")}

        def fix(ls):
            out = []
            for l in ls:
                o = by.get(l.get("id"))
                if o:
                    l = dict(l)
                    if "text" in o:
                        l["text"] = o["text"]
                    if o.get("inlines"):
                        l["inlines"] = o["inlines"]
                if l.get("layers"):
                    l = dict(l, layers=fix(l["layers"]))
                out.append(l)
            return out
        return fix(layers)

    # text
    def text(self, l, m, name, opacity):
        spec, (cx, cy), rot, sy, alpha = self.text_spec(l, m)
        c = {"type": "text", "name": spec["content"][:20] or name, "text": spec}
        self.place(c, cx, cy, rot, flip_v=sy < 0, opacity=opacity * alpha)

    def text_qpath(self, l, m):
        """The outline of TEXT layer l under matrix m, as KiaseCut draws the text (vector.text_layers) - for a boolean shape."""
        from PySide6.QtGui import QPainterPath, QTransform
        from .. import vector
        spec, (cx, cy), rot, sy, _alpha = self.text_spec(l, m)
        out = QPainterPath()
        for lay in vector.text_layers(spec, self.ch):
            out.addPath(lay.path)
        return QTransform().translate(cx, cy).rotate(rot).scale(1.0, -1.0 if sy < 0 else 1.0).map(out)

    def shape_qpath(self, l, m):
        """The outline of SHAPE l under matrix m as Lunacy combines it: each layer in it onto those before it by its boolOp (0
        union, 1 subtract, 2 intersect, 3 difference)."""
        from PySide6.QtGui import QPainterPath
        acc = None
        for ch in l.get("layers") or []:
            if ch.get("visible") is False or ch.get("hidden"):
                continue
            mm = mul(m, matrix(ch))
            kind = ch.get("_t")
            if kind == "SHAPE":
                q = self.shape_qpath(ch, mm)
            elif kind == "TEXT":
                q = self.text_qpath(ch, mm)
            else:
                q = QPainterPath()
                lin = lambda dx, dy: (mm[0] * dx + mm[1] * dy, mm[3] * dx + mm[4] * dy)
                for sub in subpaths(ch):
                    pts = [(apply(mm, n[0], n[1]), lin(n[2], n[3]), lin(n[4], n[5])) for n in sub["nodes"]]
                    q.moveTo(*pts[0][0])
                    pairs = list(zip(pts, pts[1:])) + ([(pts[-1], pts[0])] if sub["closed"] else [])
                    for (a, _ai, ao), (b, bi, _bo) in pairs:
                        q.cubicTo(a[0] + ao[0], a[1] + ao[1], b[0] + bi[0], b[1] + bi[1], *b)
                    if sub["closed"]:
                        q.closeSubpath()
            if acc is None:
                acc = q
                continue
            op = int(ch.get("boolOp", 0) or 0)
            acc = (acc.subtracted(q) if op == 1 else acc.intersected(q) if op == 2
                   else acc.united(q).subtracted(acc.intersected(q)) if op == 3 else acc.united(q))
        return acc if acc is not None else QPainterPath()

    def text_colour(self, st, l):
        """The colour of a text's style st (a colour of its own, a fill or a fill written short), else layer l's fill; black."""
        if "color" in st or "colorId" in st:
            return self.colour(st)
        return self.colour((fills_of(st) or fills_of(l) or [{"color": "0"}])[-1])

    def text_spec(self, l, m):
        """(text spec, its middle in canvas px, rotation, y scale (< 0: flipped), colour alpha) of TEXT layer l under matrix m."""
        st = dict(l.get("textStyle") or {})
        inl = l.get("inlines") or []
        if inl:
            st.update({k: v for k, v in inl[0].items() if k != "range"})
        font = st.get("font") or l.get("font")
        px = float(st.get("size") or st.get("fontSize") or l.get("fontSize") or DEFAULT_FONT_PX)
        col = self.text_colour(st, l)
        rot, sx, sy = decompose(m)
        align = ALIGNS.get(st.get("align", l.get("align", 0)), "left")
        # Lunacy fits a box to its words exactly (or wraps them in it): a little wider, as fonts measure a little differently
        # here - much wider for one that grows with its text ("behavior" 0) - so none wraps where it did not; kept on its side
        wider = 1.0 if align == "justify" else 1.5 if not l.get("behavior") else 1.03
        em = px * abs(sx)                                  # canvas px
        unit = textlayout.PX_PER_FONT_UNIT * self.ch / 1080
        w, h = l.get("size") or (0, 0)
        to1080 = 1080 / self.ch
        spec = {"content": l.get("text", ""), "font_path": font_path(font), "size": em / unit, "color": col[:3],
                "fill": True, "stroke_on": False, "letter_spacing": float(st.get("kerning", l.get("kerning", 0)) or 0) / px,
                "line_spacing": (float(st["lineHeight"]) / px - line_height(font_path(font))) if st.get("lineHeight") else 0.0,
                "italic_deg": 0,
                "align": ALIGNS.get(st.get("align", l.get("align", 0)), "left"),
                "valign": VALIGNS.get(st.get("valign", l.get("valign", 0)), "top"),
                "box_w": round(w * wider * abs(sx) * to1080, 2), "box_h": round(h * abs(sy) * to1080, 2)}
        if len(inl) > 1:
            spec["styles"] = [{"range": _range(s.get("range"), spec["content"]), "size": float(s.get("size") or s.get("fontSize") or px) * abs(sx) / unit,
                               "color": self.text_colour(s, {"fills": [{"color": assets.hex_of(col)}]})[:3],
                               "font_path": font_path(s.get("font") or font)} for s in inl]
        sh = next((s for s in l.get("shadows") or [] if float(s.get("opacity", 1)) > 0 and s.get("enabled", True)), None)
        if sh:
            c = self.colour(sh)
            c[3] *= float(sh.get("opacity", 1))
            spec.update(shadow_on=True, shadow_color=c, shadow_x=float(sh.get("x", 0)) * abs(sx) * to1080,
                        shadow_y=float(sh.get("y", 0)) * abs(sx) * to1080, shadow_blur=float(sh.get("radius", 0)) * BLUR_SIZE * abs(sx) * to1080)
        x = {"left": w * wider / 2, "right": w - w * wider / 2}.get(align, w / 2)
        return spec, apply(m, x, h / 2), rot, sy, col[3]

    # SVG
    def svg_layer(self, l, parent, name):
        """Layer l (with all inside it) as one SVG picture over the whole canvas."""
        if not self.media_dir:
            raise Unsupported("svg")
        body = SvgWriter(self).layer(l, parent)
        if not body:
            return
        text = (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{self.cw}" height="{self.ch}" '
                f'viewBox="0 0 {self.cw} {self.ch}">{body}</svg>')
        d = os.path.join(self.media_dir, SVG_FOLDER)
        os.makedirs(d, exist_ok=True)
        stem = re.sub(r'[\\/:*?"<>|]+', "_", f"{frame_name(self.frame)}-{name}")[:60]
        path = os.path.join(d, f"{stem}-{hashlib.sha1(text.encode('utf-8')).hexdigest()[:8]}.svg").replace("\\", "/")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        c = {"type": "image", "name": name, "media": {"path": path, "width": self.cw, "height": self.ch}}
        self.place(c, self.cw / 2, self.ch / 2)

    def build(self):
        self.background()
        top = (self.k, 0.0, 0.0, 0.0, self.k, 0.0)        # (frame px -> canvas px; the frame's own place left out)
        for l in self.frame.get("layers") or []:
            self.layer(l, top)
        return self.clips


class SvgWriter:
    """Layers as SVG elements in canvas px (for what KiaseCut's own layers cannot be)."""

    def __init__(self, b):
        self.b = b
        self.n = 0

    def _id(self):
        self.n += 1
        return f"l{self.n}"

    def paint(self, l, defs):
        shown = [f for f in fills_of(l) if f.get("enabled", True) is not False]
        if not shown or l.get("open"):
            return 'fill="none"'
        f = shown[-1]
        if "gradient" in f:
            g = f["gradient"]
            gid = self._id()
            w, h = l.get("size") or (1, 1)
            stops = "".join(f'<stop offset="{float(s.get("pos", 0))}" stop-color="{_hex(self.b.colour(s))}" '
                            f'stop-opacity="{self.b.colour(s)[3]:.4f}"/>' for s in g.get("stops", []))
            fx, fy = g.get("from", [0.5, 0]); tx, ty = g.get("to", [0.5, 1])
            if g.get("type", 0) == 1:
                ax, ay = (tx - fx) * w, (ty - fy) * h
                sx, sy = g.get("side") or (fx - ay / w, fy + ax / h)
                bx, by = (sx - fx) * w, (sy - fy) * h
                defs.append(f'<radialGradient id="{gid}" gradientUnits="userSpaceOnUse" cx="0" cy="0" r="1" '
                            f'gradientTransform="matrix({ax} {ay} {bx} {by} {fx * w} {fy * h})">{stops}</radialGradient>')
            elif g.get("type", 0) == 0:
                defs.append(f'<linearGradient id="{gid}" gradientUnits="userSpaceOnUse" x1="{fx * w}" y1="{fy * h}" '
                            f'x2="{tx * w}" y2="{ty * h}">{stops}</linearGradient>')
            else:
                raise Unsupported("gradient")
            return f'fill="url(#{gid})"'
        if "image" in f or "pattern" in f:
            raise Unsupported("image fill")
        c = self.b.colour(f)
        return f'fill="{_hex(c)}" fill-opacity="{c[3]:.4f}"'

    def stroke(self, l):
        b = next((x for x in reversed(borders_of(l)) if x.get("enabled", True) is not False), None)
        if not b:
            return ""
        c = self.b.colour(b)
        return f' stroke="{_hex(c)}" stroke-opacity="{c[3]:.4f}" stroke-width="{float(b.get("thickness", 1))}"'

    def d(self, l):
        """The SVG path of a path-like layer in its own px."""
        kind = l.get("_t")
        if kind == "SHAPE":
            if needs_boolean(l):
                return " ".join(_svg_d(sub) for sub in qpath_subpaths(self.b.shape_qpath(l, IDENTITY)))
            return _joined(self, l)
        return " ".join(_svg_d(sub) for sub in subpaths(l))

    def element(self, l, defs):
        if l.get("visible") is False or l.get("hidden"):
            return ""
        if lone_text(l) is not None:
            return self.element(lone_text(l), defs)
        if l.get("blur") and blur_of(l):                   # (Qt's SVG has no filters: drawn sharp)
            self.b.warnings.append(tr("「{name}」畫成 SVG 時沒有模糊").format(name=layer_name(l)))
        kind = l.get("_t")
        m = matrix(l)
        tf = f'transform="matrix({m[0]} {m[3]} {m[1]} {m[4]} {m[2]} {m[5]})"'
        op = f' opacity="{float(l["opacity"])}"' if "opacity" in l else ""
        if kind in ("GROUP", "FRAME", "COMPONENT", "INSTANCE"):
            kids = l.get("layers") or []
            if kind == "INSTANCE":
                comp = self.b.doc["components"].get(l.get("componentId"))
                if comp is None:
                    raise Unsupported("instance")
                kids = self.b.overridden(comp.get("layers") or [], l.get("overrides") or [])
            inner, clip = [], None
            if kind in ("FRAME", "COMPONENT") and fills_of(l):
                w, h = l.get("size") or (0, 0)
                inner.append(f'<path d="M0 0H{w}V{h}H0Z" {self.paint(l, defs)}/>')
            for ch in kids:
                if ch.get("mask"):                   # (masks what comes after it in the group)
                    cid = self._id()
                    cm = matrix(ch)
                    defs.append(f'<clipPath id="{cid}"><path clip-rule="evenodd" d="{_moved_d(self.d(ch), cm)}"/></clipPath>')
                    clip = cid
                    continue
                if ch.get("breakMask"):
                    clip = None
                e = self.element(ch, defs)
                inner.append(f'<g clip-path="url(#{clip})">{e}</g>' if clip and e else e)
            if kind in ("FRAME", "COMPONENT") and l.get("clipContent"):
                w, h = l.get("size") or (0, 0)
                cid = self._id()
                defs.append(f'<clipPath id="{cid}"><path d="M0 0H{w}V{h}H0Z"/></clipPath>')
                return f'<g {tf}{op} clip-path="url(#{cid})">{"".join(inner)}</g>'
            return f'<g {tf}{op}>{"".join(inner)}</g>'
        if kind == "TEXT":
            return self.text(l, tf, op)
        if picture_fill(l) is not None and kind in PATH_KINDS + ("SHAPE",):
            return self.picture(l, tf, op, defs)
        if kind == "SHAPE":
            return f'<path {tf}{op} fill-rule="evenodd" d="{self.d(l)}" {self.paint(l, defs)}{self.stroke(l)}/>'
        return f'<path {tf}{op} d="{self.d(l)}" {self.paint(l, defs)}{self.stroke(l)}/>'

    def picture(self, l, tf, op, defs):
        """A layer filled with a picture: the picture (covering, fitted or stretched) cut to the layer's outline."""
        from PySide6.QtGui import QImageReader
        f = picture_fill(l)
        path = self.b.picture(f["image"])
        size = QImageReader(path).size()
        iw, ih = max(size.width(), 1), max(size.height(), 1)
        w, h = (float(v) for v in l.get("size") or (0, 0))
        mode = f["mode"]
        kx, ky = (w / iw, h / ih) if mode == 2 else ((min if mode == 3 else max)(w / iw, h / ih),) * 2
        cid = self._id()
        rule = ' clip-rule="evenodd"' if l.get("_t") == "SHAPE" else ""
        defs.append(f'<clipPath id="{cid}"><path{rule} d="{self.d(l)}"/></clipPath>')
        x, y = w / 2 - iw * kx / 2, h / 2 - ih * ky / 2
        return (f'<g {tf}{op} clip-path="url(#{cid})"><image x="{x:.3f}" y="{y:.3f}" width="{iw * kx:.3f}" height="{ih * ky:.3f}" '
                f'preserveAspectRatio="none" opacity="{f["opacity"]}" href="{_esc(_file_url(path))}" xlink:href="{_esc(_file_url(path))}"/>'
                f'<path d="{self.d(l)}" fill="none"{self.stroke(l)}/></g>')

    def text(self, l, tf, op):
        st = dict(l.get("textStyle") or {})
        for s in (l.get("inlines") or [])[:1]:
            st.update({k: v for k, v in s.items() if k != "range"})
        px = float(st.get("size") or st.get("fontSize") or l.get("fontSize") or DEFAULT_FONT_PX)
        c = self.b.text_colour(st, l)
        w, _h = l.get("size") or (0, 0)
        anchor, x = {"right": ("end", w), "center": ("middle", w / 2)}.get(ALIGNS.get(st.get("align", 0)), ("start", 0))
        lh = float(st.get("lineHeight") or px * 1.2)
        lines = "".join(f'<tspan x="{x}" dy="{lh if i else px}">{_esc(t)}</tspan>'
                        for i, t in enumerate(str(l.get("text", "")).split("\n")))
        return (f'<text {tf}{op} font-family="{_esc(st.get("font") or l.get("font") or "sans-serif")}" font-size="{px}" '
                f'fill="{_hex(c)}" fill-opacity="{c[3]:.4f}" text-anchor="{anchor}">{lines}</text>')

    def layer(self, l, parent):
        defs = []
        e = self.element(l, defs)
        m = parent
        return (f'<defs>{"".join(defs)}</defs>' if defs else "") + \
            f'<g transform="matrix({m[0]} {m[3]} {m[1]} {m[4]} {m[2]} {m[5]})">{e}</g>'


def _joined(w, l):
    """One path d of all the outlines in a SHAPE (in its px)."""
    return " ".join(_moved_d(w.d(ch), matrix(ch)) for ch in l.get("layers") or [] if ch.get("visible") is not False)


def _moved_d(d, m):
    """A path d of M / L / C / H / V / Z (absolute) moved by matrix m."""
    out, x, y = [], 0.0, 0.0
    for cmd, args in re.findall(r"([MLCHVZ])([^MLCHVZ]*)", d):
        nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?(?:e-?\d+)?", args)]
        if cmd in "MLC":
            pairs = []
            for i in range(0, len(nums) - 1, 2):
                x, y = nums[i], nums[i + 1]
                pairs.append("%.3f %.3f" % apply(m, x, y))
            if cmd == "C":
                out.append("C" + " ".join(pairs))
            else:
                out += [f"{cmd if i == 0 else 'L'}{q}" for i, q in enumerate(pairs)]
        elif cmd == "H":
            x = nums[0]
            out.append("L%.3f %.3f" % apply(m, x, y))
        elif cmd == "V":
            y = nums[0]
            out.append("L%.3f %.3f" % apply(m, x, y))
        else:
            out.append("Z")
    return "".join(out)


def _svg_d(sub):
    """SVG path d of one outline of subpaths()."""
    nodes = sub["nodes"]
    out = ["M%.3f %.3f" % (nodes[0][0], nodes[0][1])]
    pairs = list(zip(nodes, nodes[1:])) + ([(nodes[-1], nodes[0])] if sub["closed"] else [])
    for a, b in pairs:
        if any(a[4:6]) or any(b[2:4]):
            out.append("C%.3f %.3f %.3f %.3f %.3f %.3f" % (a[0] + a[4], a[1] + a[5], b[0] + b[2], b[1] + b[3], b[0], b[1]))
        else:
            out.append("L%.3f %.3f" % (b[0], b[1]))
    return "".join(out) + ("Z" if sub["closed"] else "")


def _range(r, text=""):
    """A Lunacy text style's range [first, last] - UTF-16 places (a letter past U+FFFF, as Nerd Font icons, counts two), the last
    letter in it - as KiaseCut's [start, end): letters of text, the end after the range."""
    if not (isinstance(r, list) and len(r) == 2):
        return r
    starts, u = [], 0                                     # (each letter's UTF-16 place)
    for ch in text:
        starts.append(u)
        u += 2 if ord(ch) > 0xFFFF else 1
    a, b = int(r[0]), int(r[1])
    return [bisect.bisect_left(starts, a), bisect.bisect_right(starts, b)] if starts else [a, b + 1]


def _file_url(path):
    from PySide6.QtCore import QUrl
    return QUrl.fromLocalFile(os.path.abspath(path)).toString()


def _hex(c):
    return "#" + "".join(f"{round(v * 255):02x}" for v in c[:3])


def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


# -- components --------------------------------------------------------------------------------------------------------
def scale_for(frame, size):
    """How much a frame is scaled down to fit a canvas of size (w, h) (never up)."""
    fw, fh = frame.get("size") or (1920, 1080)
    return min(1.0, size[0] / max(fw, 1), size[1] / max(fh, 1))


def add_component(root, doc, frame, media_dir=None, k=None):
    """A static component (靜態元件) of a frame of doc, in root's compounds (the one made of the same frame before is used
    again). Returns (its id, warnings); Unsupported when the frame cannot be made."""
    src = {"file": doc["path"], "frame": frame.get("id")}
    comps = root.setdefault("compounds", {})
    for kid, comp in comps.items():
        if comp.get("lunacy") == src:
            return kid, []
    b = Builder(doc, frame, scale_for(frame, (root.get("width", 1920), root.get("height", 1080))) if k is None else k,
                media_dir)
    clips = b.build()
    tracks = [track(f"t{i}", c) for i, c in enumerate(clips)] or \
        [{"id": "t0", "kind": "video", "name": "V1", "clips": []}]
    comp = {"name": frame_name(frame), "width": b.cw, "height": b.ch, "duration_us": US, "tracks": tracks,
            "static": True, "component": True, "params": [], "lunacy": src}
    edit.flatten_static(comp, float(root.get("fps") or 30.0))
    kid = project.new_compound_id(root)
    comps[kid] = comp
    if any(project.is_group(c) for t in tracks for c in t["clips"]):
        project.adopt_groups(root, comp["tracks"])       # (the groups' contents: compounds of their own)
        project.link(root)
    return kid, b.warnings


def import_file(root, doc, media_dir=None):
    """匯入 Lunacy: every frame of a .free file (its path, or read()'s doc) as a static component of root. Returns ([ids],
    warnings)."""
    doc = read(doc) if isinstance(doc, str) else doc
    ids, warnings = [], []
    for f in doc["frames"]:
        if f.get("_t") != "FRAME":
            continue
        try:
            kid, w = add_component(root, doc, f, media_dir)
        except Unsupported as e:
            warnings.append(tr("「{name}」有畫不出來的內容（{what}），沒有匯入").format(name=frame_name(f), what=e))
            continue
        ids.append(kid)
        warnings += w
    project.link(root)
    if media_dir:
        assets.restore_project(root, media_dir)
    return ids, warnings


# -- swapping exported pictures -------------------------------------------------------------------------------------
def find_files(roots):
    """Every .free file under the folders roots."""
    out = []
    for r in roots:
        for base, _dirs, files in os.walk(r):
            out += [os.path.join(base, f).replace("\\", "/") for f in files if f.lower().endswith(EXT)]
    return sorted(set(out))


def _picture_size(c):
    m = c.get("media") or {}
    if m.get("width") and m.get("height"):
        return m["width"], m["height"]
    try:
        from PIL import Image
        with Image.open(m["path"]) as im:
            return im.size
    except (OSError, KeyError, ValueError):
        return None


def match(c, frames):
    """(doc, frame) a picture clip was exported from: same name (no "@2x" suffix) and shape, the nearest .free file to the
    picture first. frames: [(doc, frame), ...]."""
    path = (c.get("media") or {}).get("path") or ""
    stem = SUFFIX.sub("", os.path.splitext(os.path.basename(path))[0]).strip().lower()
    size = _picture_size(c)
    if not stem or not size:
        return None
    want = size[0] / max(size[1], 1)
    hits = [(d, f) for d, f in frames if f.get("_t") == "FRAME" and frame_name(f).strip().lower() == stem
            and abs((f["size"][0] / max(f["size"][1], 1)) / want - 1) <= ASPECT_TOL]

    def near(hit):
        folder = os.path.dirname(hit[0]["path"])
        here = os.path.dirname(path.replace("\\", "/"))
        return 0 if here == folder else 1 if here.startswith(folder + "/") or folder.startswith(here + "/") else 2
    hits.sort(key=near)
    return hits[0] if hits else None


def swap_pictures(root, media_dir, roots):
    """Every picture clip of root exported from a frame of a .free file under roots becomes a clip of that frame's static
    component (same place, timing, effects). Returns (how many, warnings)."""
    frames = []
    for p in find_files(roots):
        try:
            doc = read(p)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):
            continue
        frames += [(doc, f) for f in doc["frames"]]
    made, warnings, failed, n = {}, [], set(), 0
    for c in list(project.all_clips(root)):          # (components are added on the way)
        if c.get("type") != "image" or c.get("asset") or not c.get("media"):
            continue
        hit = match(c, frames)
        if not hit:
            continue
        doc, f = hit
        key = (doc["path"], f.get("id"))
        if key in failed:
            continue
        if key not in made:
            try:
                kid, w = add_component(root, doc, f, media_dir)
            except Unsupported as e:
                failed.add(key)
                warnings.append(tr("「{name}」有畫不出來的內容（{what}），保留原本的圖片").format(name=frame_name(f), what=e))
                continue
            made[key] = kid
            warnings += w
        kid = made[key]
        for k in ("media", "asset", "place", "crop"):
            c.pop(k, None)
        c.update(type="compound", compound_id=kid, compound=root["compounds"][kid])
        n += 1
    project.link(root)
    if media_dir:
        assets.restore_project(root, media_dir)
    return n, warnings
