"""Vector shapes: outlines kept as paths (not pictures) so they can be added together and combined by boolean operations
(the 矢量 nodes of the node editor), and drawn sharp at any size.

A drawing is a list of Layers: a QPainterPath in canvas px (the clip's frame, centred on 0, y down) with the paint it is
drawn with (a fill and / or an outline). The built-in shapes, a text's glyphs and an SVG file give layers; 相加 puts the
layers of its inputs together, 布林 combines the outlines of its inputs into one layer painted as the first input is."""
import functools
import hashlib
import math
import os
import re
import threading
import xml.etree.ElementTree as ET

from PySide6.QtCore import QByteArray, QDataStream, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontDatabase, QImage, QLinearGradient, QPainter, QPainterPath, QPainterPathStroker, QPen, QPolygonF,
                           QRadialGradient, QRawFont, QTransform)

from . import assets, dashes, pathops, svgimage, textures  # noqa: E402
from . import fonts as fontlib

OPS = (("聯集", "union"), ("差集", "subtract"), ("交集", "intersect"), ("排除", "xor"))
MAX_PX = 4096                      # longest side of a picture made from a drawing


class Layer:
    """One outline with its paint. fill / stroke: (r, g, b, a) in 0..1, a QBrush (a gradient or a picture, in the outline's own
    coordinates: it is turned and moved with it) or None; width px; join "miter" | "round" | "bevel";
    align "center" | "inside" | "outside" (which side of the outline the stroke is on); dash: dashes.Dash or None (solid);
    cap "butt" | "round" | "square": the ends of its open outlines (線條端點; dashes have their own); anchor: the 錨點 of the object it came from (a QPointF, moved with the layer) or None;
    piece: slices.Piece of what 隨機切片 cut, or None; alpha: how much of it shows (0 - 1), whatever its paint is."""
    __slots__ = ("path", "fill", "stroke", "width", "join", "align", "dash", "points", "anchor", "cap", "piece", "alpha")

    def __init__(self, path, fill=(1.0, 1.0, 1.0, 1.0), stroke=None, width=0.0, join="miter", align="center", dash=None, points=None,
                 anchor=None, cap="butt"):
        self.path, self.fill, self.stroke, self.width, self.join, self.align = path, fill, stroke, width, join, align
        self.dash = dash
        self.points = points            # [(x, y, direction °, 0 - 1 along its outline)] a layer of 沿路徑取點 knows where its points are
        self.anchor = anchor
        self.cap = cap
        self.piece = None
        self.alpha = 1.0

    def mapped(self, tf):
        """The layer moved / turned / scaled by QTransform tf (the stroke's width follows a scale)."""
        k = math.sqrt(abs(tf.determinant()))
        moved = lambda c: _brush_moved(c, tf)
        out = Layer(tf.map(self.path), moved(self.fill), moved(self.stroke), self.width * k, self.join, self.align,
                     self.dash and self.dash.scaled(k), self.points and [_point_mapped(tf, *pt) for pt in self.points],
                     None if self.anchor is None else tf.map(self.anchor), self.cap)
        out.piece, out.alpha = self.piece and self.piece.mapped(tf), self.alpha
        return out

    def styled(self, path):
        out = Layer(path, self.fill, self.stroke, self.width, self.join, self.align, self.dash, anchor=self.anchor, cap=self.cap)
        out.piece, out.alpha = self.piece and self.piece.reshaped(), self.alpha
        return out

    def reshaped(self, path):
        """styled(path) for a change that leaves the points of 沿路徑取點 where they are (their dots rounded, grown...)."""
        lay = self.styled(path)
        lay.points = self.points
        return lay


def _like(lay, new, same=False):
    """Layer new, made from lay by hand: as see-through as it, and - same: its outline is lay's - the same piece."""
    new.alpha = lay.alpha
    if lay.piece is not None:
        new.piece = lay.piece if same else lay.piece.reshaped()
    return new


def anchored(layers, point):
    """The layers with their 錨點 at QPointF point (where the object they came from is placed by)."""
    for l in layers:
        l.anchor = QPointF(point)
    return layers


def pivot(layers, about):
    """The point a turn / scale / flip goes round: about is True for the frame's middle, "anchor" for the 錨點 of the first layer that
    has one (their own middle when none has), a QPointF itself, anything else their own middle."""
    if isinstance(about, QPointF):
        return about
    if about is True:
        return QPointF(0, 0)
    if about == "anchor":
        hit = next((l.anchor for l in layers if l.anchor is not None), None)
        if hit is not None:
            return QPointF(hit)
    return bounds(layers).center()


def _point_mapped(tf, x, y, deg, f):
    """A point of Layer.points (its direction too) under QTransform tf."""
    a = math.radians(deg)
    q = tf.map(QPointF(x, y))
    return (q.x(), q.y(), math.degrees(math.atan2(tf.m12() * math.cos(a) + tf.m22() * math.sin(a),
                                                  tf.m11() * math.cos(a) + tf.m21() * math.sin(a))), f)


def _brush_moved(c, tf):
    if isinstance(c, QBrush):
        c = QBrush(c)
        c.setTransform(c.transform() * tf)
    return c


def _paint_key(c):
    if isinstance(c, QBrush):
        g = c.gradient()
        t = c.transform()
        return repr((int(c.style().value), g.type().value if g else None, [(round(x, 3), y.name(QColor.HexArgb)) for x, y in g.stops()] if g else
                     c.textureImage().cacheKey() if not c.textureImage().isNull() else None,
                     tuple(round(x, 2) for x in (t.m11(), t.m12(), t.m21(), t.m22(), t.dx(), t.dy()))))
    return c


# -- SVG path data -----------------------------------------------------------------------------------------------------------
_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


def _arc(path, x0, y0, rx, ry, phi, large, sweep, x, y):
    """The elliptical arc of SVG path data from (x0, y0) to (x, y) as cubic curves."""
    if rx == 0 or ry == 0 or (x0 == x and y0 == y):
        path.lineTo(x, y)
        return
    rx, ry = abs(rx), abs(ry)
    cp, sp = math.cos(math.radians(phi)), math.sin(math.radians(phi))
    dx, dy = (x0 - x) / 2, (y0 - y) / 2
    x1, y1 = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = x1 * x1 / (rx * rx) + y1 * y1 / (ry * ry)
    if lam > 1:
        s = math.sqrt(lam)
        rx, ry = rx * s, ry * s
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    co = math.sqrt(max(0.0, (rx * rx * ry * ry - den) / den)) if den else 0.0
    if bool(large) == bool(sweep):
        co = -co
    cx1, cy1 = co * rx * y1 / ry, -co * ry * x1 / rx
    cx, cy = cp * cx1 - sp * cy1 + (x0 + x) / 2, sp * cx1 + cp * cy1 + (y0 + y) / 2
    ang = lambda ux, uy, vx, vy: math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
    th1 = ang(1, 0, (x1 - cx1) / rx, (y1 - cy1) / ry)
    dth = ang((x1 - cx1) / rx, (y1 - cy1) / ry, (-x1 - cx1) / rx, (-y1 - cy1) / ry)
    if not sweep and dth > 0:
        dth -= 2 * math.pi
    elif sweep and dth < 0:
        dth += 2 * math.pi
    n = max(1, math.ceil(abs(dth) / (math.pi / 2) - 1e-9))
    delta = dth / n
    k = 4 / 3 * math.tan(delta / 4)
    at = lambda ux, uy: (cx + cp * rx * ux - sp * ry * uy, cy + sp * rx * ux + cp * ry * uy)
    for i in range(n):
        a1, a2 = th1 + i * delta, th1 + (i + 1) * delta
        c1 = at(math.cos(a1) - k * math.sin(a1), math.sin(a1) + k * math.cos(a1))
        c2 = at(math.cos(a2) + k * math.sin(a2), math.sin(a2) - k * math.cos(a2))
        e = at(math.cos(a2), math.sin(a2))
        path.cubicTo(c1[0], c1[1], c2[0], c2[1], e[0], e[1])


def parse_d(d, rule=Qt.OddEvenFill):
    """The QPainterPath of SVG path data d (every command, relative or absolute)."""
    path = QPainterPath()
    path.setFillRule(rule)
    i, n = 0, len(d)
    cmd, cur, start, last_c, last_q = None, (0.0, 0.0), (0.0, 0.0), None, None

    def skip():
        nonlocal i
        while i < n and (d[i].isspace() or d[i] == ","):
            i += 1

    def number():
        nonlocal i
        skip()
        m = _NUM.match(d, i)
        if not m:
            raise ValueError("bad path data")
        i = m.end()
        return float(m.group())

    def flag():
        nonlocal i
        skip()
        if i < n and d[i] in "01":
            i += 1
            return d[i - 1] == "1"
        raise ValueError("bad arc flag")

    try:
        while True:
            skip()
            if i >= n:
                break
            if d[i].isalpha():
                cmd = d[i]
                i += 1
                if cmd in "Zz":
                    path.closeSubpath()
                    cur = start
                    last_c = last_q = None
                    continue
            elif cmd is None or cmd in "Zz":
                break
            elif cmd == "M":                      # (more pairs after a moveto are linetos)
                cmd = "L"
            elif cmd == "m":
                cmd = "l"
            rel = cmd.islower()
            c = cmd.upper()
            if c not in _ARGS:
                break
            ox, oy = cur if rel else (0.0, 0.0)
            if c == "M":
                x, y = number() + ox, number() + oy
                path.moveTo(x, y)
                cur = start = (x, y)
                last_c = last_q = None
            elif c == "L":
                x, y = number() + ox, number() + oy
                path.lineTo(x, y)
                cur = (x, y)
                last_c = last_q = None
            elif c == "H":
                x = number() + ox
                path.lineTo(x, cur[1])
                cur = (x, cur[1])
                last_c = last_q = None
            elif c == "V":
                y = number() + oy
                path.lineTo(cur[0], y)
                cur = (cur[0], y)
                last_c = last_q = None
            elif c in "CS":
                if c == "C":
                    x1, y1 = number() + ox, number() + oy
                else:
                    x1, y1 = (2 * cur[0] - last_c[0], 2 * cur[1] - last_c[1]) if last_c else cur
                x2, y2, x, y = number() + ox, number() + oy, number() + ox, number() + oy
                path.cubicTo(x1, y1, x2, y2, x, y)
                cur, last_c, last_q = (x, y), (x2, y2), None
            elif c in "QT":
                if c == "Q":
                    x1, y1 = number() + ox, number() + oy
                else:
                    x1, y1 = (2 * cur[0] - last_q[0], 2 * cur[1] - last_q[1]) if last_q else cur
                x, y = number() + ox, number() + oy
                path.quadTo(x1, y1, x, y)
                cur, last_q, last_c = (x, y), (x1, y1), None
            elif c == "A":
                rx, ry, phi = number(), number(), number()
                large, sweep = flag(), flag()
                x, y = number() + ox, number() + oy
                _arc(path, cur[0], cur[1], rx, ry, phi, large, sweep, x, y)
                cur = (x, y)
                last_c = last_q = None
    except ValueError:
        pass                                      # (what was read before the mistake is kept)
    return path


# -- colours and SVG files ---------------------------------------------------------------------------------------------------
def parse_colour(text, default=None):
    """(r, g, b, a) of a CSS colour, None for none, `default` when it is not understood."""
    t = (text or "").strip()
    if not t:
        return default
    if t == "none" or t == "transparent":
        return None
    if t == "currentColor":
        return (0.0, 0.0, 0.0, 1.0)
    m = re.fullmatch(r"rgba?\(([^)]*)\)", t)
    if m:
        v = [x.strip() for x in m.group(1).replace("/", ",").split(",")]
        if len(v) >= 3:
            try:
                ch = [min(max(float(x[:-1]) / 100 if x.endswith("%") else float(x) / 255, 0.0), 1.0) for x in v[:3]]
                a = float(v[3][:-1]) / 100 if len(v) > 3 and v[3].endswith("%") else float(v[3]) if len(v) > 3 else 1.0
                return (ch[0], ch[1], ch[2], min(max(a, 0.0), 1.0))
            except ValueError:
                return default
    c = QColor(t)
    if not c.isValid():
        return default
    return (c.redF(), c.greenF(), c.blueF(), c.alphaF())


def _transform(text):
    """QTransform of an SVG transform list."""
    tf = QTransform()
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", text or ""):
        a = [float(x) for x in _NUM.findall(args)]        # ("-1-1" is two numbers)
        if name == "matrix" and len(a) == 6:
            m = QTransform(a[0], a[1], a[2], a[3], a[4], a[5])
        elif name == "translate" and a:
            m = QTransform().translate(a[0], a[1] if len(a) > 1 else 0.0)
        elif name == "scale" and a:
            m = QTransform().scale(a[0], a[1] if len(a) > 1 else a[0])
        elif name == "rotate" and a:
            m = QTransform()
            if len(a) == 3:
                m.translate(a[1], a[2])
            m.rotate(a[0])
            if len(a) == 3:
                m.translate(-a[1], -a[2])
        elif name == "skewX" and a:
            m = QTransform(1, 0, math.tan(math.radians(a[0])), 1, 0, 0)
        elif name == "skewY" and a:
            m = QTransform(1, math.tan(math.radians(a[0])), 0, 1, 0, 0)
        else:
            continue
        tf = m * tf                                  # (the first one in the list is applied last)
    return tf


def _length(v, default=0.0):
    try:
        return float(re.match(_NUM, str(v).strip()).group())
    except (AttributeError, ValueError):
        return default


def _style(el, inherited):
    """The paint attributes of element el over its parent's."""
    s = dict(inherited)
    for k, v in el.attrib.items():
        if k in _PAINT:
            s[k] = v
    for part in (el.attrib.get("style") or "").split(";"):
        k, _, v = part.partition(":")
        if k.strip() in _PAINT:
            s[k.strip()] = v.strip()
    return s


_PAINT = ("fill", "stroke", "stroke-width", "fill-opacity", "stroke-opacity", "opacity", "fill-rule", "stroke-linejoin")


def _paint(s, ids):
    def colour(key, default):
        v = s.get(key, default)
        m = re.fullmatch(r"url\(\s*#([^)\s]+)\s*\)", v.strip())
        if m:                                        # (a gradient: its first stop's colour)
            g = ids.get(m.group(1))
            stop = next((x for x in g.iter() if x.tag.rpartition("}")[2] == "stop"), None) if g is not None else None
            if stop is None:
                return (0.5, 0.5, 0.5, 1.0)
            st = _style(stop, {})
            return parse_colour(st.get("stop-color") or stop.attrib.get("stop-color"), (0.0, 0.0, 0.0, 1.0))
        return parse_colour(v, (0.0, 0.0, 0.0, 1.0))
    fill, stroke = colour("fill", "black"), colour("stroke", "none")
    op = _length(s.get("opacity", 1.0), 1.0)
    if fill:
        fill = fill[:3] + (fill[3] * _length(s.get("fill-opacity", 1.0), 1.0) * op,)
    if stroke:
        stroke = stroke[:3] + (stroke[3] * _length(s.get("stroke-opacity", 1.0), 1.0) * op,)
    return fill, stroke


_svg_cache = {}


def load_svg(path):
    """(layers, QRectF of the picture) of an SVG file, in its own units; ([], empty) when it cannot be read. Paths, rectangles,
    circles, ellipses, lines and polygons are read, with their transforms and plain colours (a gradient: its first stop)."""
    try:
        stamp = os.stat(path).st_mtime_ns
    except OSError:
        return upright.got(path, None) or ([], QRectF())
    hit = _svg_cache.get(path)
    if hit and hit[0] == stamp:
        return hit[1], hit[2]
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return upright.got(path, None) or ([], QRectF())
    layers = parse_svg(root)
    box = _svg_box(root, layers)
    if len(_svg_cache) > 32:
        _svg_cache.clear()
    _svg_cache[path] = (stamp, layers, box)
    return layers, box


def _svg_box(root, layers):
    vb = re.split(r"[\s,]+", (root.attrib.get("viewBox") or "").strip())
    if len(vb) == 4:
        try:
            r = QRectF(*[float(x) for x in vb])
            if r.width() > 0 and r.height() > 0:
                return r
        except ValueError:
            pass
    w, h = _length(root.attrib.get("width", 0)), _length(root.attrib.get("height", 0))
    if w > 0 and h > 0:
        return QRectF(0, 0, w, h)
    box = QRectF()
    for l in layers:
        box = box.united(l.path.boundingRect())
    return box


def parse_svg(root):
    """The layers of an SVG document element."""
    ids = {el.attrib["id"]: el for el in root.iter() if "id" in el.attrib}
    out = []

    def walk(el, tf, inherited):
        tag = el.tag.rpartition("}")[2]
        if tag in ("defs", "clipPath", "mask", "symbol", "marker", "linearGradient", "radialGradient", "pattern", "style", "title", "desc", "metadata"):
            return
        tf = _transform(el.attrib.get("transform")) * tf
        s = _style(el, inherited)
        path = None
        a = el.attrib
        rule = Qt.WindingFill if s.get("fill-rule", "nonzero") == "nonzero" else Qt.OddEvenFill
        if tag == "path":
            path = parse_d(a.get("d", ""), rule)
        elif tag == "rect":
            x, y, w, h = (_length(a.get(k)) for k in ("x", "y", "width", "height"))
            rx, ry = _length(a.get("rx"), -1.0), _length(a.get("ry"), -1.0)
            rx, ry = (ry if rx < 0 else rx), (rx if ry < 0 else ry)
            path = QPainterPath()
            if w > 0 and h > 0:
                if rx > 0 or ry > 0:
                    path.addRoundedRect(QRectF(x, y, w, h), max(rx, 0.0), max(ry, 0.0))
                else:
                    path.addRect(QRectF(x, y, w, h))
        elif tag in ("circle", "ellipse"):
            cx, cy = _length(a.get("cx")), _length(a.get("cy"))
            rx = _length(a.get("r")) if tag == "circle" else _length(a.get("rx"))
            ry = rx if tag == "circle" else _length(a.get("ry"))
            path = QPainterPath()
            if rx > 0 and ry > 0:
                path.addEllipse(QPointF(cx, cy), rx, ry)
        elif tag in ("polygon", "polyline", "line"):
            if tag == "line":
                pts = [(_length(a.get("x1")), _length(a.get("y1"))), (_length(a.get("x2")), _length(a.get("y2")))]
            else:
                nums = [float(x) for x in _NUM.findall(a.get("points", ""))]
                pts = list(zip(nums[0::2], nums[1::2]))
            path = QPainterPath()
            path.setFillRule(rule)
            if pts:
                path.moveTo(*pts[0])
                for p in pts[1:]:
                    path.lineTo(*p)
                if tag == "polygon":
                    path.closeSubpath()
        if path is not None and not path.isEmpty():
            fill, stroke = _paint(s, ids)
            if tag in ("line", "polyline") and "fill" not in s:
                fill = None
            layer = Layer(path, fill, stroke, _length(s.get("stroke-width", 1.0), 1.0) if stroke else 0.0,
                          s.get("stroke-linejoin", "miter") if s.get("stroke-linejoin") in ("miter", "round", "bevel") else "miter")
            out.append(layer.mapped(tf))
        for child in el:
            walk(child, tf, s)

    walk(root, QTransform(), {})
    return out


# -- text ------------------------------------------------------------------------------------------------------------------
_fonts = {}
_faces = {}                      # (font name of a collection's face, thread) -> its QRawFont at FACE_EM, or None
FACE_EM = 1000.0


def forget_fonts():
    """Drop what was read from font files (the installed fonts changed)."""
    _fonts.clear()
    _faces.clear()


def _face(name):
    """The QRawFont of face "path|N" at FACE_EM, or None (QFont only picks a family, which does not
    say which face of a collection). One for each thread: a QRawFont belongs to the thread that
    made it, and one size serves all (a face of a CJK collection holds over 10 MB)."""
    key = (name, threading.get_ident())
    if key not in _faces:
        raw = raw_font(name, FACE_EM, QFont.PreferNoHinting)
        _faces[key] = raw if raw.isValid() else None
    return _faces[key]


def raw_font(name, px, hinting=QFont.PreferDefaultHinting):
    """The QRawFont of a font's name ("path" or "path|N") at px (not valid when unreadable)."""
    file, face = fontlib.split(str(name))
    if face:
        data = fontlib.face_data(file, face)
        return QRawFont(QByteArray(data or b""), px, hinting)
    return QRawFont(file, px, hinting)


def _family(path):
    """The font family of a font file (Qt loads it once)."""
    if not path:
        return None
    if path not in _fonts:
        fid = QFontDatabase.addApplicationFont(path)
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        _fonts[path] = fams[0] if fams else None
    return _fonts[path]


def text_runs(spec, canvas_h=1080):
    """(runs, layout) of a text spec: [(QPainterPath, colour (0 - 255 RGBA))] - the glyph outlines of each colour its letters
    have, centred on the text box's middle, not slanted yet (italic_deg) - and the textlayout._layout they were placed by."""
    from . import textlayout
    lay = textlayout._layout(spec, 1.0, canvas_h)
    fw, align = lay["fw"], spec.get("align") or "center"
    runs = {}
    fonts = {}
    for li, (glyphs, lw) in enumerate(lay["lines"]):
        ox = {"left": -fw / 2, "justify": -fw / 2, "right": fw / 2 - lw}.get(align, -lw / 2)
        spread = (fw - lw) / (len(glyphs) - 1) if align == "justify" and li < len(lay["lines"]) - 1 and len(glyphs) > 1 else 0.0
        ox += textlayout.line_slant(spec, lay, li)
        base = lay["ct"] + lay["ext_top"] + lay["lead"][li] + lay["asc"]
        for gi, (gx, ch, f, rgba, _adv) in enumerate(glyphs):
            if not ch.strip():
                continue
            out = runs.get(rgba)
            if out is None:
                out = runs[rgba] = QPainterPath()
                out.setFillRule(Qt.WindingFill)
            # the outlines come from the very file the glyph is drawn with: a family name picks whichever file of that name
            # Qt found first (another weight, an older copy, the system's), not this one
            raw = _face(textlayout.face_name(f)) if f.path else None
            if raw is not None:
                index = (raw.glyphIndexesForString(ch) or [0])[0]
                if index:
                    k = max(1, round(f.size)) / FACE_EM
                    out.addPath(QTransform(k, 0, 0, k, ox + gx + gi * spread, base).map(raw.pathForGlyph(index)))
                    continue
            key = (f.path, f.size)
            font = fonts.get(key)
            if font is None:
                font = fonts[key] = QFont()
                fam = _family(f.path)
                if fam:
                    font.setFamily(fam)
                font.setPixelSize(max(1, round(f.size)))
            out.addText(ox + gx + gi * spread, base, font, ch)
    return [(path, rgba) for rgba, path in runs.items()], lay


def text_layers(spec, canvas_h=1080):
    """The glyph outlines of a text spec (the text tool's fields) as one layer centred on the text box's middle: every glyph where
    textlayout.py puts it (the same lines, wrapping, alignment and spacing), its outline from the font."""
    from . import textlayout
    shear = math.tan(math.radians(spec.get("italic_deg", 0.0) or 0.0))
    out = QPainterPath()
    out.setFillRule(Qt.WindingFill)
    for path, _rgba in text_runs(spec, canvas_h)[0]:
        out.addPath(path)
    if shear:
        out = QTransform(1, 0, -shear, 1, 0, 0).map(out)
    col = spec.get("color") or (1.0, 1.0, 1.0, 1.0)
    fill = tuple(float(x) for x in (list(col) + [1.0])[:4]) if spec.get("fill", True) else None
    stroke = None
    width = float(spec.get("stroke", 2.0) or 0.0) * canvas_h / 1080
    if spec.get("stroke_on") and width > 0:
        sc = spec.get("stroke_color") or (0.0, 0.0, 0.0, 1.0)
        stroke = tuple(float(x) for x in (list(sc) + [1.0])[:4])
    return [Layer(out, fill, stroke, width if stroke else 0.0, "round",
                  {"inside": "inside", "outside": "outside", "center": "center"}.get(spec.get("stroke_align"), "inside"),
                  textlayout.dash_of(spec, canvas_h / 1080))]


# -- combining ---------------------------------------------------------------------------------------------------------------
def region(layers):
    """The outlines of layers as one path (their union)."""
    paths = [l.path for l in layers]
    if len(paths) < 2:
        return QPainterPath(paths[0]) if paths else QPainterPath()
    return combine_paths("union", paths)


def bounds(layers):
    """The box round the outlines of layers: what bounds(layers) is, without working out their union (which takes
    seconds for a few thousand outlines - 疊代, a 陣列 of many)."""
    box, first = QRectF(), True
    for l in layers:
        if l.path.isEmpty():
            continue
        r = l.path.boundingRect()
        box, first = (r if first else box.united(r)), False
    return box


def finite(path):
    """Whether every point of QPainterPath path is a number (NaN / infinity in a clip's place - from a hand-edited file or a
    value typed - made Qt's boolean operations crash the program)."""
    r = path.boundingRect()
    return all(math.isfinite(v) for v in (r.x(), r.y(), r.width(), r.height()))


def combine_paths(op, qpaths, scale=1.0):
    """The QPainterPath of boolean operation op ("union", "subtract", "intersect", "xor") over qpaths: the first minus / with / ...
    (a path that is not all numbers counts as empty). scale: px per unit where it is drawn (pathops.combine: Clipper, kept)."""
    qpaths = [q if finite(q) else QPainterPath() for q in qpaths]
    return pathops.combine(op, qpaths, scale)


def combine(op, groups):
    """The layers of boolean operation op ("union", "subtract", "intersect" or "xor") over groups (a list of the layers each
    input gave): one layer, painted as the first input is. Only one input: it as it is."""
    groups = [g for g in groups if g]
    if not groups:
        return []
    if len(groups) == 1:
        return list(groups[0])
    first = groups[0][0]
    path = combine_paths(op, [region(g) for g in groups])
    return [first.styled(path)]


# -- along the outline: 修剪路徑 (a stretch of each outline) and 沿路徑取點 (points spaced along it) --------------------------------------------
def _lines(path):
    """[(points (N x 2 array, canvas px), closed)] the subpaths of a QPainterPath flattened (curves into short segments; a closed
    one without its first point repeated at the end), as dashes.of_path reads them."""
    import numpy as np
    box = path.boundingRect()
    k = max(1.0, min(64.0, 800.0 / max(box.width(), box.height(), 1.0)))
    out = []
    for poly in path.toSubpathPolygons(QTransform.fromScale(k, k)):
        pts = np.array([(q.x(), q.y()) for q in poly], float).reshape(-1, 2) / k
        if len(pts) < 2:
            continue
        closed = len(pts) > 2 and bool(np.hypot(*(pts[0] - pts[-1])) < 0.05)
        keep = np.concatenate(([True], np.hypot(*np.diff(pts, axis=0).T) >= 0.05))      # (a hair of a segment points anywhere)
        pts = pts[keep]
        if closed and len(pts) > 2 and np.hypot(*(pts[0] - pts[-1])) < 0.05:
            pts = pts[:-1]
        if len(pts) >= 2:
            out.append((pts, closed))
    return out


class _Walk:
    """A flattened subpath to walk along: at(d) is the point d px from its start (a closed one comes back to its start)."""

    def __init__(self, pts, closed, ways=None):
        """ways: (N x 2) the direction (degrees) the outline has where each of its pieces begins and ends (_walks); None: that of the piece."""
        import numpy as np
        self.closed, self.ways = closed, ways
        self.p = np.vstack([pts, pts[:1]]) if closed else pts
        self.cum = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(self.p, axis=0).T))))
        self.length = float(self.cum[-1])

    def at(self, d):
        import numpy as np
        d = min(max(d, 0.0), self.length)
        i = int(np.clip(np.searchsorted(self.cum, d, side="right") - 1, 0, len(self.p) - 2))
        seg = self.cum[i + 1] - self.cum[i]
        u = 0.0 if seg <= 0 else (d - self.cum[i]) / seg
        return self.p[i] + (self.p[i + 1] - self.p[i]) * u

    def direction(self, d):
        """Which way the outline goes at distance d from its start, in degrees (0: right, 90: down - canvas y goes down)."""
        import numpy as np
        d = min(max(d, 0.0), self.length)
        i = int(np.clip(np.searchsorted(self.cum, d, side="right") - 1, 0, len(self.p) - 2))
        if self.ways is not None:
            a, b = self.ways[i]
            seg = self.cum[i + 1] - self.cum[i]
            turn, k = (b - a + 180.0) % 360.0 - 180.0, (d - self.cum[i]) / seg if seg > 0 else 0.0
            return float(a + turn * k) if abs(turn) <= 90.0 else float(a if k < 0.5 else b)         # (a cusp: back the way it came)
        v = self.p[i + 1] - self.p[i]
        return math.degrees(math.atan2(v[1], v[0]))

    def stretch(self, a, b):
        """The points of the outline from distance a to b (a <= b, both inside it)."""
        mid = [self.p[i] for i in range(len(self.p)) if a < self.cum[i] < b]
        return [self.at(a)] + mid + [self.at(b)]


def _walks(path):
    """A _Walk for each subpath of a QPainterPath that knows the direction of its curves: _lines' straight pieces are a degree or more off
    where a curve goes, and what stands on a point of it (放實例到點上) was seen to lean."""
    import numpy as np
    if not finite(path):
        return []
    subs, ends, curves, i, at = [], [], [], 0, (0.0, 0.0)     # subs: of each subpath its lines (2 points) and its curves (where in curves)
    while i < path.elementCount():
        e = path.elementAt(i)
        if e.type == QPainterPath.MoveToElement:
            subs.append([])
            ends.append([(e.x, e.y), (e.x, e.y)])
        elif e.type == QPainterPath.LineToElement:
            if math.hypot(e.x - at[0], e.y - at[1]) >= 0.05:                     # (a hair of a line points anywhere)
                subs[-1].append((at, (e.x, e.y)))
        else:
            c2, end = path.elementAt(i + 1), path.elementAt(i + 2)
            q = (at, (e.x, e.y), (c2.x, c2.y), (end.x, end.y))
            if max(math.hypot(x - at[0], y - at[1]) for x, y in q) >= 0.05:
                subs[-1].append(len(curves))
                curves.append(q)
            e = end
            i += 2
        at = ends[-1][1] = (e.x, e.y)
        i += 1
    curves = _curves(np.array(curves, float)) if curves else []
    out = []
    for parts, (first, last) in zip(subs, ends):
        if not parts:
            continue
        lines, ways = [], []
        for part in parts:
            if isinstance(part, int):
                p, way = curves[part]
            else:
                p = np.array(part)
                way = np.full(2, math.degrees(math.atan2(*(p[1] - p[0])[::-1])))
            lines.append(p if not lines else p[1:])
            ways.append(np.stack([way[:-1], way[1:]], axis=1))
        line = np.vstack(lines)
        closed = len(line) > 2 and math.hypot(first[0] - last[0], first[1] - last[1]) < 0.05         # (hairs left out may be more than that)
        gap = line[0] - line[-1]
        if closed and np.hypot(*gap) >= 0.05:
            ways.append(np.full((1, 2), math.degrees(math.atan2(gap[1], gap[0]))))
        elif closed:
            line = line[:-1]
        out.append(_Walk(line, closed, np.vstack(ways)))
    return out


def _curves(q):
    """[(points along it, the direction (degrees) at each)] of the Bezier curves q (N x 4 x 2), with so many points that no curve is further
    than 0.02 px from the lines between them. (Those with as many points are done together.)"""
    import numpy as np
    q = np.nan_to_num(q)                                     # (finite() sees no single bad number)
    bend = np.abs(q[:, :-2] - 2 * q[:, 1:-1] + q[:, 2:]).max(axis=(1, 2))
    count = np.clip(np.ceil(np.sqrt(bend * 6 / (8 * 0.02)) / 4) * 4, 8, 512).astype(int)
    out = [None] * len(q)
    for n in np.unique(count):
        which = np.flatnonzero(count == n)
        q0, q1, q2, q3 = (q[which, j][:, None] for j in range(4))
        u, t = _steps(int(n))
        p = u ** 3 * q0 + 3 * u * u * t * q1 + 3 * u * t * t * q2 + t ** 3 * q3
        v = u * u * (q1 - q0) + 2 * u * t * (q2 - q1) + t * t * (q3 - q2)
        for k in np.flatnonzero(np.abs(v).sum(axis=2).min(axis=1) < 1e-6 * np.abs(v).sum(axis=2).max(axis=1)):     # (it stands still somewhere)
            c, way = q[which[k]], v[k]
            size = np.abs(way).sum(axis=1)
            still = size < 1e-6 * size.max()
            way[:-1][still[:-1]] = np.diff(p[k], axis=0)[still[:-1]]                # (the way it goes on: between both would be across a cusp)
            for end, others in ((0, (1, 2, 3)), (3, (2, 1, 0))):                  # (a handle on its own point: it goes to the next one)
                if still[0 if end == 0 else -1]:
                    to = next(c[j] - c[end] for j in others if np.abs(c[j] - c[end]).sum() > 1e-6 * size.max() or j == others[-1])
                    way[0 if end == 0 else -1] = to if end == 0 else -to
        for k, way in zip(which, np.degrees(np.arctan2(v[..., 1], v[..., 0]))):
            out[k] = way
        for k, points in zip(which, p):
            out[k] = points, out[k]
    return out


@functools.lru_cache(maxsize=512)
def _steps(n):
    import numpy as np
    t = np.linspace(0.0, 1.0, n + 1)[:, None]
    return 1.0 - t, t


def _ink(layer):
    return layer.stroke or layer.fill or (1.0, 1.0, 1.0, 1.0)


def trimmed(layers, start, end, offset=0.0, width=0.0):
    """修剪路徑: of every outline, the stretch from `start` to `end` percent of its length (a closed one goes round: `offset` percent
    turns the stretch along it, and one that passes its start comes out on the other side). What is left is a line - the outline's own
    stroke, or its fill's colour - `width` px wide (0: the stroke's own, else 8)."""
    out = []
    span = min(max((end - start) / 100.0, 0.0), 1.0)
    for lay in layers:
        path = QPainterPath()
        for pts, closed in _lines(lay.path):
            walk = _Walk(pts, closed)
            if walk.length <= 0 or span <= 0:
                continue
            s = (start + offset) / 100.0
            if closed:
                a = (s % 1.0) * walk.length
                b = a + span * walk.length
                runs = [walk.stretch(a, b)] if b <= walk.length else [walk.stretch(a, walk.length)[:-1] + walk.stretch(0.0, b - walk.length)]
                whole = span >= 1.0 - 1e-9
            else:
                a, b = min(max(s, 0.0), 1.0) * walk.length, min(max(s + span, 0.0), 1.0) * walk.length
                runs, whole = ([walk.stretch(a, b)] if b - a > 1e-9 else []), False
            for run in runs:
                path.moveTo(QPointF(*run[0]))
                for q in run[1:]:
                    path.lineTo(QPointF(*q))
                if whole:
                    path.closeSubpath()
        if path.isEmpty():
            continue
        w = width if width > 0 else (lay.width if lay.stroke and lay.width > 0 else 8.0)
        out.append(_like(lay, Layer(path, None, _ink(lay), w, "round", "center", lay.dash, anchor=lay.anchor, cap=lay.cap)))
    return out


def dotted(layers, count, start, end, size, spacing=0.0):
    """沿路徑取點: `count` points spaced evenly along every outline between `start` and `end` percent of it (a closed one all the way
    round has no point at its end on top of the first), each drawn as a dot `size` px across, in the outline's colour. `spacing` > 0: a point every `spacing` px instead
    (`count` is not used)."""
    out = []
    count0 = max(1, int(round(count)))
    for lay in layers:
        path = QPainterPath()
        path.setFillRule(Qt.WindingFill)
        marks = []
        for walk in _walks(lay.path):
            closed = walk.closed
            if walk.length <= 0:
                continue
            a, b = min(max(start, 0.0), 100.0) / 100.0 * walk.length, min(max(end, 0.0), 100.0) / 100.0 * walk.length
            around = closed and b - a >= walk.length - 1e-6
            count = count0 if spacing <= 0 else max(1, int(round((b - a) / spacing)) if around else int((b - a) / spacing + 1e-6) + 1)
            step = spacing if spacing > 0 and not around and count > 1 else (b - a) / count if around else (b - a) / (count - 1) if count > 1 else 0.0
            for i in range(count):
                d = a + (i * step if count > 1 or around else (b - a) / 2)
                c = walk.at(d)
                path.addEllipse(QPointF(*c), size / 2, size / 2)
                marks.append((float(c[0]), float(c[1]), walk.direction(min(d, walk.length - 1e-6)), d / walk.length))
        if not path.isEmpty():
            out.append(_like(lay, Layer(path, _ink(lay), None, 0.0, points=marks, anchor=lay.anchor)))
    return out


def scattered(layers, count, seed=0, size=12.0, gap=0.0):
    """面積內取點: `count` points at random places inside the outlines (the same ones for the same `seed`), at least `gap` px from each
    other (fewer come out when there is no room), each drawn as a dot `size` px across; they point along the x axis."""
    import random
    out = []
    count = max(0, int(round(count)))
    for lay in layers:
        box = lay.path.boundingRect()
        if box.width() <= 0 or box.height() <= 0 or not count:
            continue
        rnd = random.Random(int(seed))
        marks, tries, cells = [], 0, {}                  # (cells: the points by a grid of gap-sized squares, so a try looks at its 9 squares, not at every point)
        cell = lambda v: int(math.floor(v / gap)) if gap > 0 else 0
        while len(marks) < count and tries < count * 60:
            tries += 1
            x, y = box.left() + rnd.random() * box.width(), box.top() + rnd.random() * box.height()
            if not lay.path.contains(QPointF(x, y)):
                continue
            cx, cy = cell(x), cell(y)
            if gap > 0 and any((x - a) ** 2 + (y - b) ** 2 < gap * gap
                               for i in (-1, 0, 1) for j in (-1, 0, 1) for a, b in cells.get((cx + i, cy + j), ())):
                continue
            cells.setdefault((cx, cy), []).append((x, y))
            marks.append((x, y, 0.0, len(marks) / max(count - 1, 1)))
        if marks:
            path = QPainterPath()
            path.setFillRule(Qt.WindingFill)
            for x, y, *_ in marks:
                path.addEllipse(QPointF(x, y), size / 2, size / 2)
            out.append(_like(lay, Layer(path, _ink(lay), None, 0.0, points=marks, anchor=lay.anchor)))
    return out


def gridded(layers, dx, dy, size=12.0, degrees=0.0, inside=True):
    """網格取點: points on a grid `dx` x `dy` px over every outline (`degrees`: the grid turned; `inside`: only those inside the
    outline), each drawn as a dot `size` px across. A grid of more than 20000 points is spread out to that many."""
    import numpy as np
    out = []
    dx, dy = max(dx, 0.5), max(dy, 0.5)
    for lay in layers:
        box = lay.path.boundingRect()
        if box.width() <= 0 or box.height() <= 0:
            continue
        r = math.hypot(box.width(), box.height()) / 2 if degrees else None
        w, h = (2 * r, 2 * r) if r else (box.width(), box.height())
        kx, ky = dx, dy
        n = (w / kx + 1) * (h / ky + 1)
        if n > 20000:
            f = math.sqrt(n / 20000.0)
            kx, ky = kx * f, ky * f
        c = box.center()
        nx, ny = int(w / 2 / kx), int(h / 2 / ky)
        tf = QTransform().translate(c.x(), c.y()).rotate(degrees)
        marks = []
        for j in range(-ny, ny + 1):
            for i in range(-nx, nx + 1):
                q = tf.map(QPointF(i * kx, j * ky))
                if inside and not lay.path.contains(q):
                    continue
                if not inside and not box.adjusted(-1e-6, -1e-6, 1e-6, 1e-6).contains(q) and not r:
                    continue
                marks.append((q.x(), q.y(), degrees, len(marks)))
        if marks:
            path = QPainterPath()
            path.setFillRule(Qt.WindingFill)
            for x, y, *_ in marks:
                path.addEllipse(QPointF(x, y), size / 2, size / 2)
            out.append(_like(lay, Layer(path, _ink(lay), None, 0.0, points=[(x, y, d, i / max(len(marks) - 1, 1)) for i, (x, y, d, _f) in enumerate(marks)],
                             anchor=lay.anchor)))
    return out


def ripples(layers, count, step, width=3.0, join="round"):
    """多重輪廓: `count` outlines of every outline, each `step` px further out than the one before (negative: in), drawn as lines
    `width` px wide in the outline's colour (the first is the outline itself)."""
    out = []
    for lay in layers:
        for i in range(max(1, int(round(count)))):
            shown = offset_path([lay], step * i, join)[0].path
            if not shown.isEmpty():
                out.append(_like(lay, Layer(shown, None, _ink(lay), width, join if join in _JOINS else "round", "center", anchor=lay.anchor)))
    return out


MEASURES = (("length", "長度"), ("area", "面積"), ("width", "寬"), ("height", "高"), ("cx", "中心 X"), ("cy", "中心 Y"),
            ("points", "點數"), ("count", "輪廓數"), ("sx", "起點 X"), ("sy", "起點 Y"), ("ex", "終點 X"), ("ey", "終點 Y"))


def _area(path):
    import numpy as np
    polys = [np.array([(q.x(), q.y()) for q in poly], float) for poly in path.toSubpathPolygons()]
    polys = [p for p in polys if len(p) >= 3]
    areas = [abs(float(np.dot(p[:, 0], np.roll(p[:, 1], -1)) - np.dot(p[:, 1], np.roll(p[:, 0], -1)))) / 2 for p in polys]
    total = 0.0
    for i, poly in enumerate(polys):
        depth = sum(1 for j in range(len(polys)) if j != i and areas[j] > areas[i] and path_contains(polys[j], poly[0]))
        total += areas[i] if depth % 2 == 0 else -areas[i]
    return total


def path_contains(poly, point):
    """Whether `point` is inside the polygon (an N x 2 array), by counting the crossings."""
    x, y = point
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1, x2, y2 = poly[i][0], poly[i][1], poly[(i + 1) % n][0], poly[(i + 1) % n][1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def measure(layers, what="length", split=None, index=0):
    """路徑量測 (measure_all) of one piece of the layers: split (SPLITS: how they are cut up) and index (1: the first piece, 2: the second...,
    past the last it goes round; 0: all of them together). 輪廓數 then counts the pieces."""
    if split is not None and split != SPLITS[0] or index:
        items = pieces(layers, split if split is not None else SPLITS[0])
        if dict((b, a) for a, b in MEASURES).get(what, what) == "count" and not index:
            return float(len(items))
        if index:
            items = [items[(int(index) - 1) % len(items)]] if items else []
        layers = items
    return measure_all(layers, what)


def measure_all(layers, what="length"):
    """路徑量測: a number of the outlines: their `length` (all together, px), `area` (px squared, holes taken off), `width` / `height` of
    their box, the box's centre (`cx`, `cy`: px from the middle of the frame, y down), the number of `points` (where lines and curves
    start and end) or of `count` outlines."""
    if what not in dict(MEASURES) and what in dict((b, a) for a, b in MEASURES):
        what = dict((b, a) for a, b in MEASURES)[what]
    if not layers:
        return 0.0
    if what == "length":
        return float(sum(_Walk(pts, closed).length for lay in layers for pts, closed in _lines(lay.path)))
    if what == "area":
        return float(sum(_area(lay.path) for lay in layers))
    if what == "points":
        return float(sum(len(pts) for lay in layers for pts, _h, _c in _anchors(lay.path)))
    if what == "count":
        return float(sum(len(_anchors(lay.path)) for lay in layers))
    if what in ("sx", "sy", "ex", "ey"):                      # (where the first outline starts and ends)
        for lay in layers:
            lines = _lines(lay.path)
            if lines:
                pts = lines[0][0]
                p = pts[0] if what in ("sx", "sy") else pts[-1] if not lines[0][1] else pts[0]
                return float(p[0] if what in ("sx", "ex") else p[1])
        return 0.0
    box = None
    for lay in layers:
        b = lay.path.boundingRect()
        if lay.path.isEmpty():
            continue
        box = b if box is None else box.united(b)
    if box is None:
        return 0.0
    return float({"width": box.width(), "height": box.height(), "cx": box.center().x(), "cy": box.center().y()}.get(what, 0.0))


def _anchors(path):
    """[([(x, y) anchors], [(x, y) handles], closed)] the own points of every subpath of a QPainterPath: where its lines and curves
    start and end (a closed one without its start repeated at the end), and the handles of its curves."""
    subs, cur = [], None
    i, n = 0, path.elementCount()
    while i < n:
        e = path.elementAt(i)
        if e.type == QPainterPath.MoveToElement:
            if cur:
                subs.append(cur)
            cur = [[(e.x, e.y)], [], False]
        elif cur is not None and e.type == QPainterPath.LineToElement:
            cur[0].append((e.x, e.y))
        elif cur is not None and e.type == QPainterPath.CurveToElement and i + 2 < n:
            e2, e3 = path.elementAt(i + 1), path.elementAt(i + 2)
            cur[1] += [(e.x, e.y), (e2.x, e2.y)]
            cur[0].append((e3.x, e3.y))
            i += 2
        i += 1
    if cur:
        subs.append(cur)
    out = []
    for pts, handles, _ in subs:
        closed = len(pts) > 2 and abs(pts[0][0] - pts[-1][0]) < 0.05 and abs(pts[0][1] - pts[-1][1]) < 0.05
        if closed:
            pts = pts[:-1]
        out.append((pts, handles, closed))
    return out


def vertices(layers, size=12.0, handles=False):
    """路徑的點: the points a path is made of (where its lines and curves start and end; `handles`: the handles of its curves as well),
    each drawn as a dot `size` px across in the outline's colour. The dots know where they are and which way the path goes there, so
    放實例到點上 and 取點連線 can take them."""
    out = []
    for lay in layers:
        path = QPainterPath()
        path.setFillRule(Qt.WindingFill)
        marks = []
        for pts, hands, closed in _anchors(lay.path):
            n = len(pts)
            for i, (x, y) in enumerate(pts):
                a = pts[i - 1] if i > 0 or closed else None
                b = pts[(i + 1) % n] if i < n - 1 or closed else None
                if a and b:
                    deg = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
                elif b or a:
                    p0, p1 = (a, (x, y)) if a else ((x, y), b)
                    deg = math.degrees(math.atan2(p1[1] - p0[1], p1[0] - p0[0]))
                else:
                    deg = 0.0
                path.addEllipse(QPointF(x, y), size / 2, size / 2)
                marks.append((float(x), float(y), deg, i / max(n - 1, 1)))
            if handles:
                for x, y in hands:
                    path.addEllipse(QPointF(x, y), size / 3, size / 3)
        if not path.isEmpty():
            out.append(_like(lay, Layer(path, _ink(lay), None, 0.0, points=marks, anchor=lay.anchor)))
    return out


def _simplify(pts, tol):
    """Douglas-Peucker: the points of the line (an N x 2 array) that are left when none of the others is more than tol from it."""
    import numpy as np
    keep = np.zeros(len(pts), bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        seg = pts[b] - pts[a]
        rel = pts[a + 1:b] - pts[a]
        norm = math.hypot(*seg)
        dist = np.hypot(*rel.T) if norm < 1e-9 else np.abs(seg[0] * rel[:, 1] - seg[1] * rel[:, 0]) / norm
        k = int(np.argmax(dist))
        if dist[k] > tol:
            keep[a + 1 + k] = True
            stack += [(a, a + 1 + k), (a + 1 + k, b)]
    return pts[keep]


def simplified(layers, tolerance):
    """簡化路徑: every outline with the points taken away that are no more than `tolerance` px from the line between their neighbours
    (curves become straight pieces; it is for paths with too many points, such as those of an SVG or of 雜訊位移)."""
    import numpy as np
    out = []
    for lay in layers:
        lines = []
        for pts, closed in _lines(lay.path):
            ring = np.vstack([pts, pts[:1]]) if closed else pts
            keep = _simplify(ring, max(tolerance, 0.0))
            if closed:
                keep = keep[:-1]
            if len(keep) >= (3 if closed else 2):
                lines.append((keep, closed))
        out.append(lay.reshaped(_path_of(lines, lay.path.fillRule())))
    return out


def _normals(res, closed):
    import numpy as np
    tan = np.roll(res, -1, axis=0) - np.roll(res, 1, axis=0) if closed else np.gradient(res, axis=0)
    nrm = np.stack([-tan[:, 1], tan[:, 0]], axis=1)
    return nrm / np.maximum(np.hypot(nrm[:, 0], nrm[:, 1]), 1e-9)[:, None]


def tapered(layers, start, end, profile=None):
    """錐形線: every outline as a line whose width goes from `start` px at its beginning to `end` px at its end (a filled shape, in the
    outline's colour; a closed outline comes out as a ring whose width jumps back where it started). profile: samples of a curve
    (x = position along the line, y = how far from `start` to `end` the width is there; None: a straight line = even change)."""
    import numpy as np
    out = []
    for lay in layers:
        path = QPainterPath()
        for pts, closed in _lines(lay.path):
            walk = _Walk(pts, closed)
            if walk.length <= 0:
                continue
            res, _w = _resampled(pts, closed, max(1.0, walk.length / 400.0))
            d = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(res, axis=0).T))))
            f = np.clip(d / max(d[-1], 1e-9), 0.0, 1.0)
            if profile is not None and len(profile) > 1:
                f = np.interp(f, np.linspace(0.0, 1.0, len(profile)), profile)
            half = np.maximum(start + (end - start) * f, 0.0) / 2
            nrm = _normals(res, closed)
            left, right = res + nrm * half[:, None], res - nrm * half[:, None]
            if closed:
                path.addPath(_path_of([(left, True)]))
                path.addPath(_path_of([(right[::-1], True)]))
            else:
                path.addPath(_path_of([(np.vstack([left, right[::-1]]), True)]))
        if not path.isEmpty():
            out.append(_like(lay, Layer(path, _ink(lay), None, 0.0, anchor=lay.anchor)))
    return out


def gradient_line(layers, c0, c1, width, steps=40):
    """漸變描邊: every outline as a line `width` px wide whose colour goes from c0 to c1 (r, g, b, a) along it: cut into `steps`
    pieces, each a layer of its own colour."""
    import numpy as np
    out = []
    steps = max(1, int(round(steps)))
    for lay in layers:
        for pts, closed in _lines(lay.path):
            walk = _Walk(pts, closed)
            if walk.length <= 0:
                continue
            res, _w = _resampled(pts, closed, max(1.0, walk.length / (steps * 6.0)))
            ring = np.vstack([res, res[:1]]) if closed else res
            d = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(ring, axis=0).T))))
            for k in range(steps):
                a, b = d[-1] * k / steps, d[-1] * (k + 1) / steps
                idx = [i for i in range(len(ring)) if a - 1e-9 <= d[i] <= b + 1e-9]
                if idx and k < steps - 1 and idx[-1] + 1 < len(ring):
                    idx.append(idx[-1] + 1)                      # (a sample into the next piece, so there is no seam between them)
                if idx and k and idx[0] > 0:
                    idx.insert(0, idx[0] - 1)
                if len(idx) < 2:
                    continue
                f = (k + 0.5) / steps
                col = tuple(c0[j] + (c1[j] - c0[j]) * f for j in range(4))
                out.append(_like(lay, Layer(_path_of([(ring[idx], False)]), None, col, width, "round", "center", anchor=lay.anchor)))
    return out


def inked(layers, w0, wmid, w1, peak, c0, cmid, c1, steps=40, shift=0.0, ease=True):
    """變化線: every outline as a line whose width goes from `w0` px at its beginning through `wmid` px at `peak` percent of its length to
    `w1` px at its end (eased, or straight), and whose colour goes c0 -> cmid -> c1 (r, g, b, a) the same way: cut into `steps` filled pieces.
    `shift` percent slides the pattern along (round and round on a closed outline)."""
    import numpy as np
    steps = max(1, min(int(round(steps)), 400))
    peak = min(max(peak / 100.0, 0.0), 1.0)
    out = []

    def ramp(f, a, b, lo, hi):                         # (f in lo..hi goes from a to b)
        u = np.clip((f - lo) / max(hi - lo, 1e-9), 0.0, 1.0)
        if ease:
            u = u * u * (3 - 2 * u)
        return a + (b - a) * u

    for lay in layers:
        for pts, closed in _lines(lay.path):
            walk = _Walk(pts, closed)
            if walk.length <= 0:
                continue
            res, _w = _resampled(pts, closed, max(1.0, walk.length / (steps * 6.0)))
            nrm = _normals(res, closed)
            ring = np.vstack([res, res[:1]]) if closed else res
            nrm = np.vstack([nrm, nrm[:1]]) if closed else nrm
            d = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(ring, axis=0).T))))
            f = d / max(d[-1], 1e-9)
            g = (f - shift / 100.0) % 1.0 if closed else np.clip(f - shift / 100.0, 0.0, 1.0)
            half = np.where(g <= peak, ramp(g, w0, wmid, 0.0, peak), ramp(g, wmid, w1, peak, 1.0)) / 2
            left, right = ring + nrm * half[:, None], ring - nrm * half[:, None]
            for k in range(steps):
                a, b = k / steps, (k + 1) / steps
                idx = [i for i in range(len(ring)) if a - 1e-9 <= f[i] <= b + 1e-9]
                if idx and idx[-1] + 1 < len(ring) and k < steps - 1:
                    idx.append(idx[-1] + 1)
                if idx and k and idx[0] > 0:
                    idx.insert(0, idx[0] - 1)
                if len(idx) < 2:
                    continue
                m = float(g[idx].mean()) if not closed else float(((a + b) / 2 - shift / 100.0) % 1.0)
                col = tuple((c0[j] + (cmid[j] - c0[j]) * min(m / peak, 1.0)) if m <= peak and peak > 0
                            else (cmid[j] + (c1[j] - cmid[j]) * min((m - peak) / max(1.0 - peak, 1e-9), 1.0)) for j in range(4))
                out.append(_like(lay, Layer(_path_of([(np.vstack([left[idx], right[idx][::-1]]), True)]), col, None, 0.0, anchor=lay.anchor)))
    return out


def bent(shapes, paths, stretch=True, offset=0.0, shift=0.0):
    """沿路徑變形: `shapes` bent along the first outline of `paths`: what is left-right in the shape runs along the path (`stretch`: the
    shape's whole width over the whole path, else as long as it is; `offset` percent of the path along), what is up-down goes sideways
    from it (`shift` px more). The paint stays."""
    import numpy as np
    walks = [walk for lay in paths for walk in _walks(lay.path)]
    if not walks or not shapes:
        return []
    most = max(w.length for w in walks)
    walk = next(w for w in walks if w.length >= most * (1 - 1e-6))        # (of equal ones the first, wherever they are)
    if walk.length <= 0:
        return []
    box = bounds(shapes)
    x0, cy = box.left(), box.center().y()
    span = max(box.width(), 1e-6)
    step = max(1.0, min(span, walk.length) / 300.0)
    out = []
    for lay in shapes:
        sub = []
        for pts, closed in _lines(lay.path):
            res, _w = _resampled(pts, closed, step)
            d = (res[:, 0] - x0) / span * walk.length if stretch else res[:, 0] - x0
            d = d + offset / 100.0 * walk.length
            if walk.closed:
                d = d % walk.length
            new = np.empty_like(res)
            for i, di in enumerate(d):
                c = walk.at(di)
                a = math.radians(walk.direction(min(di, walk.length - 1e-6)))
                y = res[i, 1] - cy + shift
                new[i] = (c[0] - math.sin(a) * y, c[1] + math.cos(a) * y)
            sub.append((new, closed))
        out.append(lay.styled(_path_of(sub, lay.path.fillRule())))
    return out


def instanced(point_layers, shapes, follow=True, scale=100.0, rotate=0.0):
    """放實例到點上: a copy of `shapes` (centred on the middle of their outlines) at every point the layers of `point_layers` know
    (沿路徑取點): turned to the way the outline goes there when `follow`, `rotate` degrees more, `scale` percent as big."""
    marks = [pt for lay in point_layers for pt in (lay.points or [])]
    if not marks or not shapes:
        return []
    c = bounds(shapes).center()
    k = scale / 100.0
    out = []
    for x, y, deg, _f in marks:
        tf = QTransform().translate(x, y).rotate((deg if follow else 0.0) + rotate).scale(k, k).translate(-c.x(), -c.y())
        out += [lay.mapped(tf) for lay in shapes]
    return out


# -- more path nodes: look, offset, rounding, direction, copies, waves --------------------------------------------------------------------
def _path_of(lines, rule=Qt.OddEvenFill):
    """A QPainterPath of [(points, closed)] as (N x 2) arrays."""
    path = QPainterPath()
    path.setFillRule(rule)
    for pts, closed in lines:
        path.moveTo(QPointF(*pts[0]))
        for q in pts[1:]:
            path.lineTo(QPointF(*q))
        if closed:
            path.closeSubpath()
    return path


def appearance(layers, fill=None, stroke=None, width=None, join=None, align=None, dash=None, cap=None):
    """設定外觀: the layers with a new fill / stroke colour ((r, g, b, a), or False to take it off, None to leave it), stroke width
    (None: leave), join, side of the outline the stroke is on (Layer.align), dashes (a dashes.Dash, False: a solid line) and ends of
    its open lines (cap)."""
    out = []
    for lay in layers:
        f = lay.fill if fill is None else (fill or None)
        s = lay.stroke if stroke is None else (stroke or None)
        w = lay.width if width is None else width
        if s and w <= 0:
            w = 4.0
        side = align or lay.align
        if align in ("inside", "outside") and not any(closed for _pts, _hands, closed in _anchors(lay.path)):
            side = "center"                                 # (an open line has no inside)
        out.append(_like(lay, Layer(lay.path, f, s, w, join or lay.join, side, lay.dash if dash is None else dash or None, lay.points,
                         lay.anchor, cap or lay.cap), True))
    return out


_JOINS = {"miter": Qt.MiterJoin, "round": Qt.RoundJoin, "bevel": Qt.BevelJoin}
_CAPS = {"butt": Qt.FlatCap, "round": Qt.RoundCap, "square": Qt.SquareCap}


def _grown(path, distance, join):
    st = QPainterPathStroker()
    st.setWidth(abs(distance) * 2)
    st.setJoinStyle(_JOINS.get(join, Qt.RoundJoin))
    st.setMiterLimit(4.0)
    ring = st.createStroke(path)                            # (path with its own fill rule: a hole stays a hole, whichever way round it was drawn)
    ring.setFillRule(Qt.WindingFill)
    got = path.united(ring) if distance > 0 else path.subtracted(ring)
    subs = _subpaths(got)
    real = [q for q in subs if max(q.boundingRect().width(), q.boundingRect().height()) > 1e-3]
    return got if len(real) == len(subs) else _joined(real, got.fillRule())      # (Qt leaves outlines of no size where round corners meet: not one to count or take points on)


def offset_path(layers, distance, join="round"):
    """路徑偏移: every outline grown by `distance` px (negative: shrunk). The paint stays."""
    out = []
    for lay in layers:
        if abs(distance) < 1e-6:
            out.append(lay)
            continue
        dots = _dots(lay) if lay.points else None           # (dots one by one: they stay in the order of their points)
        out.append(lay.reshaped(_joined([_grown(d, distance, join) for d in dots], lay.path.fillRule()) if dots else _grown(lay.path, distance, join)))
    return out


def stroke_area(lay, width=0.0, join=None):
    """The stroke of layer lay as an area (a QPainterPath): its dashes, and only the side of the outline it is on, as render() draws it.
    width / join: others than its own (0 / None: its own; 4 px where it has none)."""
    own = lay.stroke and lay.width > 0
    w = width if width > 0 else lay.width if own else 4.0
    align = lay.align if own else "center"
    line, cap, wide = lay.path, _CAPS.get(lay.cap, Qt.FlatCap), w
    if lay.dash and own:
        line = dashes.painter_path(dashes.of_path(lay.path, lay.dash, w, align))
        cap = Qt.RoundCap if lay.dash.cap == "round" else Qt.FlatCap
    elif align != "center":                                 # (twice as wide, the other half cut off by the outline)
        wide = 2 * w
    st = QPainterPathStroker()
    st.setWidth(wide)
    st.setJoinStyle(_JOINS.get(join or lay.join, Qt.RoundJoin))
    st.setCapStyle(cap)
    area = st.createStroke(line)
    if align == "center":
        return area
    return combine_paths("intersect" if align == "inside" else "subtract", [area, lay.path])


def outlined(layers, width, join="round", keep_fill=False):
    """轉成輪廓: the stroke of every outline (`width` px, 0: the layer's own stroke width) made into a filled shape, in the stroke's colour,
    looking as the stroke did (its dashes, its ends, the side of the outline it was on). keep_fill: the fill stays under it, a layer of its own."""
    out = []
    for lay in layers:
        area = stroke_area(lay, width, join if width > 0 or not lay.stroke else None)
        if keep_fill and lay.fill:
            out.append(_like(lay, Layer(lay.path, lay.fill, None, 0.0, points=lay.points, anchor=lay.anchor), True))
        out.append(_like(lay, Layer(area, _ink(lay), None, 0.0, points=None if keep_fill and lay.fill else lay.points, anchor=lay.anchor)))
    return out


def rounded(layers, radius, sel=(0.0, 100.0, 0.0)):
    """圓角: the corners of every outline rounded off by `radius` px (no more than half of the shorter side next to it); nearly straight
    places (a curve that was cut into short pieces) stay as they are. `sel`: (from, to, soft) percent along each outline - only the corners
    in that stretch are rounded."""
    import numpy as np
    out = []
    lo, hi = sel[0] / 100.0 - 1e-9, sel[1] / 100.0 + 1e-9
    for lay in layers:
        path = QPainterPath()
        path.setFillRule(lay.path.fillRule())
        for pts, closed in _lines(lay.path):
            n = len(pts)
            if radius <= 0 or n < 3:
                path.addPath(_path_of([(pts, closed)]))
                continue
            first = True
            walk = _Walk(pts, closed)
            for i in range(n):
                if not closed and i in (0, n - 1) or not lo <= walk.cum[i] / max(walk.length, 1e-9) <= hi:
                    q = QPointF(*pts[i])
                    path.moveTo(q) if first else path.lineTo(q)
                    first = False
                    continue
                a, v, b = pts[i - 1], pts[i], pts[(i + 1) % n]
                da, db = a - v, b - v
                la, lb = float(np.hypot(*da)), float(np.hypot(*db))
                cos = float(np.dot(da, db) / (la * lb)) if la > 0 and lb > 0 else -1.0
                if cos < -0.9962:                          # (turns less than 5 degrees)
                    q = QPointF(*v)
                    path.moveTo(q) if first else path.lineTo(q)
                    first = False
                    continue
                r = min(radius, la / 2, lb / 2)
                p1, p2 = v + da / la * r, v + db / lb * r
                path.moveTo(QPointF(*p1)) if first else path.lineTo(QPointF(*p1))
                first = False
                path.quadTo(QPointF(*v), QPointF(*p2))
            if closed:
                path.closeSubpath()
        out.append(lay.reshaped(path))
    return out


def reversed_path(layers):
    """反向: every outline run the other way round (the way 修剪路徑, 沿路徑取點 and a dashed stroke go along it)."""
    out = []
    for lay in layers:
        back = lay.styled(lay.path.toReversed())
        if lay.points:                                      # (points: the last first, each pointing the other way)
            dots = _dots(lay)
            if dots is not None:
                back.path = _joined(dots[::-1], lay.path.fillRule())
            back.points = [(x, y, deg + 180.0, 1.0 - f) for x, y, deg, f in reversed(lay.points)]
        out.append(back)
    return out


def mirrored(layers, axis="x", about_frame=False, keep=True):
    """鏡像: the layers flipped left-right (axis "x"), top-bottom ("y") or both ("xy": four of them with `keep`), about their middle or the
    frame's. With `keep` the original stays and the flipped one is added."""
    if not layers:
        return []
    c = pivot(layers, about_frame)
    flips = {"x": [(-1, 1)], "y": [(1, -1)], "xy": [(-1, 1), (1, -1), (-1, -1)]}.get(axis, [(-1, 1)])
    out = list(layers) if keep else []
    if not keep and axis == "xy":
        flips = [(-1, -1)]
    for kx, ky in flips:
        tf = QTransform().translate(c.x(), c.y()).scale(kx, ky).translate(-c.x(), -c.y())
        out += [lay.mapped(tf) for lay in layers]
    return out


def arrayed(layers, count, dx, dy, degrees=0.0, scale=100.0):
    """陣列: `count` copies, each one moved by dx, dy, turned by `degrees` and `scale` percent as big as the one before (about the
    middle of the layers; the first is the original)."""
    if not layers:
        return []
    count = max(1, int(round(count)))
    c = bounds(layers).center()
    out = []
    for i in range(count):
        k = (scale / 100.0) ** i
        tf = QTransform().translate(c.x() + dx * i, c.y() + dy * i).rotate(degrees * i).scale(k, k).translate(-c.x(), -c.y())
        out += [lay.mapped(tf) for lay in layers] if i else list(layers)
    return out


def _resampled(pts, closed, step):
    """The outline as points `step` px apart or less (its corners kept)."""
    import numpy as np
    walk = _Walk(pts, closed)
    out = []
    for i in range(len(walk.p) - 1):
        seg = walk.cum[i + 1] - walk.cum[i]
        n = max(1, int(math.ceil(seg / step)))
        for j in range(n):
            out.append(walk.p[i] + (walk.p[i + 1] - walk.p[i]) * (j / n))
    if not closed:
        out.append(walk.p[-1])
    return np.array(out, float).reshape(-1, 2), walk


def _weight(f, sel):
    """How much of the effect the places at fractions f (an array, 0 - 1 along an outline) get: 1 inside sel = (from %, to %, soft %), 0
    outside, and a smooth ramp `soft` percent wide at both ends."""
    import numpy as np
    a, b, soft = sel[0] / 100.0, sel[1] / 100.0, sel[2] / 100.0
    if soft <= 0:
        return ((f >= a - 1e-9) & (f <= b + 1e-9)).astype(float)
    t = np.clip(np.minimum(f - a, b - f) / soft + 0.5, 0.0, 1.0)
    return t * t * (3 - 2 * t)


def _joined(paths, rule):
    out = QPainterPath()
    out.setFillRule(rule)
    for p in paths:
        out.addPath(p)
    return out


def _dots(lay, split=None):
    """[QPainterPath] the dot drawn at each of lay.points, None when its path is not one subpath a point (each round its point)."""
    subs = (split or _subpaths)(lay.path)
    if len(subs) != len(lay.points or []):
        return None
    for sub, pt in zip(subs, lay.points):
        if not sub.boundingRect().adjusted(-1, -1, 1, 1).contains(QPointF(pt[0], pt[1])):
            return None
    return subs


def _points_moved(lay, new, turn=None):
    """A layer of points (沿路徑取點...) with its points at `new` (N x 2), each dot moved whole with its point; `turn`: the degrees each
    turned by (its direction). A node that bends outlines moves points this way, so 放實例到點上 and 取點連線 can still take them."""
    old = lay.points
    marks = [(float(x), float(y), pt[2] + (float(turn[i]) if turn is not None else 0.0), pt[3]) for i, (pt, (x, y)) in enumerate(zip(old, new))]
    dots = _dots(lay)
    if dots is None:                                        # (the dots cannot be told apart: 6 px ones)
        path = QPainterPath()
        for x, y, *_ in marks:
            path.addEllipse(QPointF(x, y), 3.0, 3.0)
    else:
        path = _joined([d.translated(m[0] - pt[0], m[1] - pt[1]) for d, m, pt in zip(dots, marks, old)], lay.path.fillRule())
    out = lay.styled(path)
    out.points = marks
    return out


def _points_mapped(lay, fn):
    """_points_moved by fn((N x 2) places) -> (N x 2) new places; the directions turn as fn turns what is there."""
    import numpy as np
    at = np.array([pt[:2] for pt in lay.points], float).reshape(-1, 2)
    a = np.radians([pt[2] for pt in lay.points])
    way = np.stack([np.cos(a), np.sin(a)], axis=1)
    new, ahead, back = fn(at), fn(at + way * 0.5), fn(at - way * 0.5)
    d = ahead - back
    turn = np.where(np.hypot(d[:, 0], d[:, 1]) > 1e-9, np.degrees(np.arctan2(d[:, 1], d[:, 0]) - a), 0.0)
    return _points_moved(lay, new, turn)


def _displaced(layers, fn, step, sel=(0.0, 100.0, 0.0)):
    """The layers with every point of their outlines moved by fn(points, distance along it, length, normals) -> (N x 2) offsets
    (only in the stretch `sel` of every outline: see _weight)."""
    import numpy as np
    out = []
    for lay in layers:
        if lay.points:                                      # (points: the line through them, one after another, is the outline)
            res = np.array([pt[:2] for pt in lay.points], float).reshape(-1, 2)
            a = np.radians([pt[2] for pt in lay.points])
            d = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(res, axis=0).T)))) if len(res) > 1 else np.zeros(1)
            total = max(float(d[-1]), 1e-9)
            move = fn(res, d, total, np.stack([np.sin(a), -np.cos(a)], axis=1))
            if tuple(sel) != (0.0, 100.0, 0.0):
                move = move * _weight(d / total, sel)[:, None]
            out.append(_points_moved(lay, res + move))
            continue
        rule = lay.path.fillRule()
        lines = []
        for pts, closed in _lines(lay.path):
            res, walk = _resampled(pts, closed, step)
            if len(res) < 2 or walk.length <= 0:
                lines.append((pts, closed))
                continue
            d = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(res, axis=0).T))))
            tan = np.gradient(res, axis=0)
            if closed:
                tan = np.roll(res, -1, axis=0) - np.roll(res, 1, axis=0)
            nrm = np.stack([tan[:, 1], -tan[:, 0]], axis=1)
            nrm /= np.maximum(np.hypot(nrm[:, 0], nrm[:, 1]), 1e-9)[:, None]
            move = fn(res, d, walk.length, nrm)
            if tuple(sel) != (0.0, 100.0, 0.0):
                move = move * _weight(d / walk.length, sel)[:, None]
            lines.append((res + move, closed))
        out.append(lay.styled(_path_of(lines, rule)))
    return out


def waved(layers, amplitude, wavelength, phase=0.0, sel=(0.0, 100.0, 0.0)):
    """波浪: every outline pushed sideways along a sine wave: `amplitude` px high, `wavelength` px long (a closed outline gets a whole
    number of them), `phase` degrees along."""
    if not amplitude or wavelength <= 0:
        return list(layers)

    def fn(res, d, length, nrm):
        import numpy as np
        w = wavelength
        n = max(1, round(length / w))
        w = length / n if length / w >= 0.5 else wavelength
        return nrm * (amplitude * np.sin(d / w * 2 * math.pi + math.radians(phase)))[:, None]
    return _displaced(layers, fn, max(1.0, min(wavelength / 12.0, 6.0)), sel)


def _warped(layers, fn, centre, reach, offset=(0.0, 0.0)):
    """The layers with every point of their outlines (resampled a few px apart, so a straight edge can bend) moved by fn(r, v) -> new
    points: v the points' offsets from the centre (N x 2), r their distances in `reach`es (0 at the centre, 1 at `reach` px). centre:
    None for the middle of the layers' region; offset moves it."""
    import numpy as np
    if not layers:
        return []
    box = bounds(layers)
    c = np.array([box.center().x(), box.center().y()] if centre is None else centre, float) + np.array(offset, float)
    reach = reach if reach > 0 else max(math.hypot(box.width(), box.height()) / 2, 1.0)
    step = max(1.0, min(reach / 80.0, 8.0))
    out = []

    def place(at):
        v = at - c
        return c + fn(np.hypot(v[:, 0], v[:, 1]) / reach, v)
    for lay in layers:
        if lay.points:
            out.append(_points_mapped(lay, place))
            continue
        rule = lay.path.fillRule()
        lines = []
        for pts, closed in _lines(lay.path):
            res, _walk = _resampled(pts, closed, step)
            if len(res) < 2:
                lines.append((pts, closed))
                continue
            lines.append((place(res), closed))
        out.append(lay.styled(_path_of(lines, rule)))
    return out


def twisted(layers, angle, reach=0.0, centre=None, offset=(0.0, 0.0)):
    """扭曲: the layers turned about a centre by `angle` degrees at the middle, less and less the further away (nothing at `reach` px;
    0: the layers' own half size): a spiral of the outline."""
    if not angle:
        return list(layers)

    def fn(r, v):
        import numpy as np
        a = np.radians(angle) * np.clip(1.0 - r, 0.0, 1.0)
        s, c = np.sin(a), np.cos(a)
        return np.stack([v[:, 0] * c - v[:, 1] * s, v[:, 0] * s + v[:, 1] * c], axis=1)
    return _warped(layers, fn, centre, reach, offset)


def bulged(layers, amount, centre=None, offset=(0.0, 0.0)):
    """膨脹／捏縮 (as Illustrator's 縮攏與膨脹): `amount` percent over 0 bloats: the anchor points of an outline move towards its centre
    while its curves bulge out (a flower, a pillow); under 0 puckers: the points move out and the curves cave in (a star). Straight edges
    count as curves with their handles at the thirds. centre: None for the middle of each outline; offset moves it."""
    if not amount:
        return list(layers)
    a = amount / 100.0
    ka, kh = max(1.0 - a, 0.0), max(1.0 + a, 0.0)
    out = []
    for lay in layers:
        box = lay.path.boundingRect()
        cx, cy = ((box.center().x(), box.center().y()) if centre is None else centre)
        cx, cy = cx + offset[0], cy + offset[1]
        pt = lambda x, y, k: QPointF(cx + (x - cx) * k, cy + (y - cy) * k)
        if lay.points:                                      # (points are anchor points)
            out.append(_points_moved(lay, [(cx + (p[0] - cx) * ka, cy + (p[1] - cy) * ka) for p in lay.points]))
            continue
        path = QPainterPath()
        path.setFillRule(lay.path.fillRule())
        for sub in _subpaths(lay.path):
            segs, el = [], [sub.elementAt(i) for i in range(sub.elementCount())]
            start = (el[0].x, el[0].y)
            cur, i = start, 1
            while i < len(el):
                e1 = el[i]
                if e1.type == QPainterPath.CurveToElement and i + 2 < len(el):
                    segs.append((cur, (e1.x, e1.y), (el[i + 1].x, el[i + 1].y), (el[i + 2].x, el[i + 2].y)))
                    cur, i = (el[i + 2].x, el[i + 2].y), i + 3
                else:
                    end = (e1.x, e1.y)
                    segs.append((cur, (cur[0] + (end[0] - cur[0]) / 3, cur[1] + (end[1] - cur[1]) / 3),
                                 (cur[0] + (end[0] - cur[0]) * 2 / 3, cur[1] + (end[1] - cur[1]) * 2 / 3), end))
                    cur, i = end, i + 1
            if not segs:
                continue
            path.moveTo(pt(*start, ka))
            for p0, c1, c2, p1 in segs:
                path.cubicTo(pt(*c1, kh), pt(*c2, kh), pt(*p1, ka))
        out.append(lay.styled(path))
    return out


def _subpaths(path):
    """[QPainterPath] one for every subpath of path, its curves kept."""
    out, cur = [], None
    n, i = path.elementCount(), 0
    while i < n:
        el = path.elementAt(i)
        if el.type == QPainterPath.MoveToElement:
            cur = QPainterPath()
            cur.setFillRule(path.fillRule())
            cur.moveTo(el.x, el.y)
            out.append(cur)
        elif el.type == QPainterPath.LineToElement and cur is not None:
            cur.lineTo(el.x, el.y)
        elif el.type == QPainterPath.CurveToElement and cur is not None and i + 2 < n:
            c2, e = path.elementAt(i + 1), path.elementAt(i + 2)
            cur.cubicTo(el.x, el.y, c2.x, c2.y, e.x, e.y)
            i += 2
        i += 1
    return out


SPLITS = ("照原本的各個輪廓", "每個字／形狀", "每個詞", "每一行")


def pieces(layers, mode):
    """The layers cut into the pieces of `mode` (SPLITS), in reading order (lines from the top, each left to right): a letter is an
    outline with the outlines inside it (the hole of an o); a word, letters with less than a fifth of a line between them; a line,
    what shares a stretch of height. Every piece keeps its layer's paint."""
    if mode == SPLITS[0]:
        return list(layers)
    out = []
    for lay in layers:
        dots = _dots(lay) if lay.points else None
        mark = {id(d): pt for d, pt in zip(dots, lay.points)} if dots else {}
        subs = [(p, p.boundingRect()) for p in dots or _subpaths(lay.path)]
        subs.sort(key=lambda s: -s[1].width() * s[1].height())
        groups = []                                    # [[outer, holes...]] as (path, rect) lists
        for p, r in subs:
            home = next((g for g in groups if g[0][1].contains(r) and g[0][0].contains(p.pointAtPercent(0.0))), None)
            if home is not None:
                home.append((p, r))
            else:
                groups.append([(p, r)])
        boxes = [(g, g[0][1]) for g in groups]
        lines = []
        for g, r in sorted(boxes, key=lambda b: b[1].center().y()):
            for ln in lines:
                lo, hi = max(ln["top"], r.top()), min(ln["bottom"], r.bottom())
                if hi - lo > 0.5 * min(ln["bottom"] - ln["top"], r.height()):
                    ln["items"].append((g, r))
                    ln["top"], ln["bottom"] = min(ln["top"], r.top()), max(ln["bottom"], r.bottom())
                    break
            else:
                lines.append({"top": r.top(), "bottom": r.bottom(), "items": [(g, r)]})
        lines.sort(key=lambda ln: ln["top"])
        for ln in lines:
            items = sorted(ln["items"], key=lambda it: it[1].left())
            if mode == SPLITS[3]:
                clusters = [items]
            elif mode == SPLITS[2]:
                gap = 0.2 * (ln["bottom"] - ln["top"])
                clusters, right = [], None
                for it in items:
                    if right is None or it[1].left() - right > gap:
                        clusters.append([])
                        right = it[1].right()
                    else:
                        right = max(right, it[1].right())
                    clusters[-1].append(it)
            else:
                clusters = [[it] for it in items]
            for cl in clusters:
                path = QPainterPath()
                path.setFillRule(lay.path.fillRule())
                for g, _r in cl:
                    for p, _q in g:
                        path.addPath(p)
                piece = lay.styled(path)
                if mark:                                    # (points of 沿路徑取點: each piece knows its own)
                    piece.points = [mark[id(p)] for g, _r in cl for p, _q in g]
                out.append(piece)
    return out


def _faded(c, k):
    """Paint c (r, g, b, a) with its alpha times k; a brush is left as it is."""
    return (c[0], c[1], c[2], c[3] * k) if isinstance(c, (tuple, list)) and len(c) == 4 else c


def staggered(layers, mode, progress, spread, move, turn, scale, opacity, random=0.0, seed=0, reverse=False):
    """逐項動起來: the layers cut into pieces (see pieces), each one coming from the state "start" (moved by `move`, turned `turn` degrees,
    `scale` percent big, `opacity` percent there, up to `random` px more) to where it is, one after the other: at `progress` 0 % all are
    at the start, at 100 % all are in place; `spread` percent of the time goes to the wait between the first and the last one."""
    items = pieces(layers, mode)
    if not items:
        return []
    n = len(items)
    p, s = min(max(progress / 100.0, 0.0), 1.0), max(spread / 100.0, 0.0)
    out = []
    for i, lay in enumerate(items):
        pos = (n - 1 - i if reverse else i) / (n - 1) if n > 1 else 0.0
        u = min(max((p * (1.0 + s) - pos * s) / 1.0, 0.0), 1.0)
        u = u * u * (3.0 - 2.0 * u)                         # (eased)
        left = 1.0 - u
        if left <= 1e-9:
            out.append(lay)
            continue
        ra = _hash01(i, seed) * math.tau
        rr = random * _hash01(i, seed + 7919)
        dx, dy = move[0] * left + math.cos(ra) * rr * left, move[1] * left + math.sin(ra) * rr * left
        k = 1.0 + (scale / 100.0 - 1.0) * left
        c = lay.path.boundingRect().center()
        tf = QTransform().translate(c.x() + dx, c.y() + dy).rotate(turn * left).scale(k, k).translate(-c.x(), -c.y())
        moved = lay.mapped(tf)
        fade = 1.0 - (1.0 - opacity / 100.0) * left
        moved.fill, moved.stroke = _faded(moved.fill, fade), _faded(moved.stroke, fade)
        out.append(moved)
    return out


def _recoloured(c, hue, light, sat):
    """Paint c (r, g, b, a) with its hue turned `hue` degrees and its lightness / saturation raised by `light` / `sat` (-1 .. 1); a brush stays."""
    if not (isinstance(c, (tuple, list)) and len(c) == 4):
        return c
    import colorsys
    h, l, s = colorsys.rgb_to_hls(*c[:3])
    h = (h + hue / 360.0) % 1.0
    l = min(max(l + light, 0.0), 1.0)
    s = min(max(s + sat, 0.0), 1.0)
    return (*colorsys.hls_to_rgb(h, l, s), c[3])


def randomized(layers, mode, seed, move, turn, scale, opacity, hue, light):
    """隨機分組: the layers cut into pieces (see pieces) and every piece changed by a number of its own, always the same for the same
    `seed` and place in the order: moved up to `move` = (x, y) px either way, turned up to `turn` degrees, scaled by up to `scale` percent
    (either way), `opacity` percent of its alpha at the least, its hue turned up to `hue` degrees, its lightness changed up to `light`
    percent. A paint that is a brush stays as it is."""
    out = []
    for i, lay in enumerate(pieces(layers, mode)):
        r = lambda j: _hash01(i * 8 + j, seed) * 2.0 - 1.0              # -1 .. 1
        c = lay.path.boundingRect().center()
        k = max(1.0 + scale / 100.0 * r(2), 0.0)
        tf = QTransform().translate(c.x() + move[0] * r(0), c.y() + move[1] * r(1)).rotate(turn * r(3)).scale(k, k).translate(-c.x(), -c.y())
        moved = lay.mapped(tf)
        fade = 1.0 - (1.0 - opacity / 100.0) * (r(4) + 1.0) / 2.0
        look = lambda p: _faded(_recoloured(p, hue * r(5), light / 100.0 * r(6), 0.0), fade)
        moved.fill, moved.stroke = look(moved.fill), look(moved.stroke)
        out.append(moved)
    return out


def _hash01(i, seed):
    """A number 0 - 1 that is always the same for i and seed."""
    n = (int(i) * 374761393 + int(seed) * 668265263 + 1013904223) & 0xFFFFFFFF
    n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((n ^ (n >> 16)) & 0xFFFF) / 65535.0


def _noise2(x, y, seed):
    """Smooth value noise in -1 .. 1 at (x, y) (arrays)."""
    import numpy as np
    xi, yi = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    fx, fy = x - xi, y - yi
    fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)

    def h(a, b):
        n = (a * 374761393 + b * 668265263 + int(seed) * 2147483647) & 0xFFFFFFFF
        n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
        return ((n ^ (n >> 16)) & 0xFFFF) / 32767.5 - 1.0
    top = h(xi, yi) * (1 - fx) + h(xi + 1, yi) * fx
    bot = h(xi, yi + 1) * (1 - fx) + h(xi + 1, yi + 1) * fx
    return top * (1 - fy) + bot * fy


def noised(layers, amount, size, seed=0, phase=0.0, sel=(0.0, 100.0, 0.0)):
    """雜訊位移: every point of the outlines moved by smooth noise: up to `amount` px, with bumps `size` px across; `seed` another
    pattern, `phase` slides it (turn it with time to make it boil)."""
    if not amount or size <= 0:
        return list(layers)

    def fn(res, d, length, nrm):
        import numpy as np
        x, y = res[:, 0] / size, res[:, 1] / size
        return np.stack([_noise2(x + phase, y, seed), _noise2(x, y + phase, seed + 101)], axis=1) * amount
    return _displaced(layers, fn, max(1.0, min(size / 6.0, 8.0)), sel)


def connected(point_layers, closed=False, width=4.0, smooth=0.0, fill=False):
    """取點連線: a line through the points of 沿路徑取點 / 路徑的點, one after another (`closed`: back to the first), `width` px wide,
    in the points' colour. `smooth` percent turns the corners into a curve through the points (0: straight lines); `fill` fills it."""
    out = []
    t = min(max(smooth, 0.0), 100.0) / 100.0
    for lay in point_layers:
        marks = [(m[0], m[1]) for m in (lay.points or [])]
        n = len(marks)
        if n < 2:
            continue
        path = QPainterPath(QPointF(*marks[0]))
        last = n if closed else n - 1
        for i in range(last):
            p1, p2 = marks[i], marks[(i + 1) % n]
            if t <= 0:
                path.lineTo(QPointF(*p2))
                continue
            pa = marks[(i - 1) % n] if closed or i > 0 else p1
            pb = marks[(i + 2) % n] if closed or i + 2 < n else p2
            c1 = (p1[0] + (p2[0] - pa[0]) / 6 * t * 2, p1[1] + (p2[1] - pa[1]) / 6 * t * 2)
            c2 = (p2[0] - (pb[0] - p1[0]) / 6 * t * 2, p2[1] - (pb[1] - p1[1]) / 6 * t * 2)
            path.cubicTo(QPointF(*c1), QPointF(*c2), QPointF(*p2))
        if closed:
            path.closeSubpath()
        out.append(_like(lay, Layer(path, _ink(lay) if fill else None, _ink(lay), max(width, 0.1), "round", "center", anchor=lay.anchor)))
    return out


def moved_points(layers, dx=0.0, dy=0.0, amount=0.0, size=80.0, seed=0, phase=0.0, sel=(0.0, 100.0), edits=None):
    """移動點: every point of a path (where its lines and curves start and end - the handles go with their point, so a curve keeps
    its shape) moved by dx, dy and by smooth noise (up to `amount` px, bumps `size` px across). `sel`: (from %, to %) of the points
    of every outline (by their order) to move. `edits`: [[layer, outline, point, dx, dy], ...] the points the user dragged on the preview:
    each moved by that much more (whatever `sel` says)."""
    import numpy as np
    out = []
    hand = {(int(a), int(b), int(c)): (float(x), float(y)) for a, b, c, x, y in (edits or ())}
    for li, lay in enumerate(layers):
        if lay.points:                                      # (points of 沿路徑取點: each one a point to move, dot and all)
            new, cnt = [], len(lay.points)
            for i, (x, y, *_rest) in enumerate(lay.points):
                f = i / max(cnt - 1, 1)
                if sel[0] / 100.0 - 1e-9 <= f <= sel[1] / 100.0 + 1e-9:
                    nx = ny = 0.0
                    if amount and size > 0:
                        a, b = np.array([x / size + phase]), np.array([y / size])
                        nx, ny = float(_noise2(a, b, seed)[0]) * amount, float(_noise2(a - phase, b, seed + 101)[0]) * amount
                    x, y = x + dx + nx, y + dy + ny
                new.append((x, y))
            for (a, b, c), (mx, my) in hand.items():        # (dragged on the preview: outline = which point, point = 0)
                if a == li and 0 <= b < cnt and c == 0:
                    new[b] = (new[b][0] + mx, new[b][1] + my)
            out.append(_points_moved(lay, new))
            continue
        subs = _anchors(lay.path)
        counts = [len(pts) for pts, _h, _c in subs]
        path = QPainterPath()
        path.setFillRule(lay.path.fillRule())
        src, n = lay.path, lay.path.elementCount()
        si, ai, i = -1, 0, 0

        def delta(x, y, idx, cnt):
            f = idx / max(cnt - 1, 1)
            mx, my = hand.get((li, si, idx % max(cnt, 1)), (0.0, 0.0))
            if not (sel[0] / 100.0 - 1e-9 <= f <= sel[1] / 100.0 + 1e-9):
                return mx, my
            mx, my = mx + dx, my + dy
            if amount and size > 0:
                a, b = np.array([x / size + phase]), np.array([y / size])
                mx += float(_noise2(a, b, seed)[0]) * amount
                my += float(_noise2(a - phase, b, seed + 101)[0]) * amount
            return mx, my
        pos = []                                                   # (the anchors of the current subpath, to move the handles with them)
        while i < n:
            e = src.elementAt(i)
            if e.type == QPainterPath.MoveToElement:
                if 0 <= si < len(subs) and subs[si][2]:
                    path.closeSubpath()
                si, ai = si + 1, 0
                cnt = counts[si] if si < len(counts) else 1
                pos = subs[si][0] if si < len(subs) else []
                d = delta(e.x, e.y, 0, cnt)
                path.moveTo(e.x + d[0], e.y + d[1])
            elif e.type == QPainterPath.LineToElement:
                ai += 1
                idx = ai % cnt if (subs[si][2] and ai >= cnt) else ai
                d = delta(e.x, e.y, idx, cnt)
                path.lineTo(e.x + d[0], e.y + d[1])
            elif e.type == QPainterPath.CurveToElement and i + 2 < n:
                e2, e3 = src.elementAt(i + 1), src.elementAt(i + 2)
                ai += 1
                idx = ai % cnt if (subs[si][2] and ai >= cnt) else ai
                p0 = pos[(ai - 1) % cnt] if pos else (e.x, e.y)
                d0 = delta(p0[0], p0[1], (ai - 1) % cnt, cnt)
                d3 = delta(e3.x, e3.y, idx, cnt)
                path.cubicTo(QPointF(e.x + d0[0], e.y + d0[1]), QPointF(e2.x + d3[0], e2.y + d3[1]), QPointF(e3.x + d3[0], e3.y + d3[1]))
                i += 2
            i += 1
        if 0 <= si < len(subs) and subs[si][2]:
            path.closeSubpath()
        out.append(lay.styled(path))
    return out

MAX_COPIES = 4000                                     # (the most outlines 疊代 makes: it cuts the depth to stay under this)


def iterated(layers, maps, depth, keep=False):
    """疊代: the layers put through `depth` rounds of copying: every round replaces the set by one copy of it for every map in `maps`
    ([(scale %, turn °, x % of the shapes' width, y % of their height)], all about the middle of the layers as they are at the start),
    so the copies hold copies (a fractal: three maps of 50 % make a Sierpinski triangle). `keep`: every round stays in the result,
    not only the last. The depth is cut so that no more than MAX_COPIES outlines come out."""
    if not layers or not maps:
        return list(layers)
    box = bounds(layers)
    c = box.center()
    forms = []
    for sc, deg, px, py in maps:
        k = max(sc, 0.0) / 100.0
        forms.append(QTransform().translate(c.x() + px / 100.0 * box.width(), c.y() + py / 100.0 * box.height())
                     .rotate(deg).scale(k, k).translate(-c.x(), -c.y()))
    depth = max(0, int(round(depth)))
    size = len(layers)
    while depth > 0 and size * len(forms) ** depth > MAX_COPIES:
        depth -= 1
    now, out = list(layers), list(layers) if keep else []
    for _ in range(depth):
        now = [lay.mapped(tf) for tf in forms for lay in now]
        if keep:
            out += now
    return out if keep else now


def rotated(layers, degrees, about_frame=False):
    """The layers turned clockwise by `degrees` about the middle of the frame, of their own outlines or their 錨點 (pivot's about)."""
    if not layers or not degrees:
        return list(layers)
    c = pivot(layers, about_frame)
    tf = QTransform().translate(c.x(), c.y()).rotate(degrees).translate(-c.x(), -c.y())
    return [l.mapped(tf) for l in layers]


def moved(layers, dx, dy):
    """The layers moved by dx, dy canvas px."""
    return [l.mapped(QTransform().translate(dx, dy)) for l in layers] if (dx or dy) else list(layers)


def scaled(layers, kx, ky, about_frame=False):
    """The layers scaled by kx, ky about the middle of the frame, of their own outlines or their 錨點 (pivot's about)."""
    if not layers or (kx == 1 and ky == 1):
        return list(layers)
    c = pivot(layers, about_frame)
    return [l.mapped(QTransform().translate(c.x(), c.y()).scale(kx, ky).translate(-c.x(), -c.y())) for l in layers]


def add(groups):
    """The layers of the inputs one over the other (the later on top)."""
    return [l for g in groups for l in g]


def signature(layers):
    """Something that is the same while the drawing is."""
    h = hashlib.sha1()
    for l in layers:
        p = l.path
        h.update(repr((_paint_key(l.fill), _paint_key(l.stroke), round(l.width, 3), l.join, l.align, l.cap, l.dash and l.dash.key(), p.fillRule() == Qt.WindingFill, p.elementCount(),
                       round(l.alpha, 5), l.piece and l.piece.key())).encode())
        h.update(_elements(p))
    return h.hexdigest()


def _elements(p):
    """The elements of path p - their kinds and their places - as bytes: the path as it is written to a stream, in one go (asking
    for them one by one took 50 ms for the 2000 outlines of a 疊代)."""
    raw = QByteArray()
    stream = QDataStream(raw, QIODevice.WriteOnly)
    stream << p
    return raw.data()


# -- drawing ---------------------------------------------------------------------------------------------------------------
def _qcolour(c):
    if isinstance(c, QBrush):
        return c
    return QColor.fromRgbF(*[min(max(x, 0.0), 1.0) for x in c])


def _qcolor_of(hexa):
    r, g, b, a = assets.to_rgba(hexa)
    return QColor.fromRgbF(r, g, b, a)


PICTURE_PX = 2048


def _cover_image(img, w, h):
    """The picture scaled to cover a w x h box and cut to it from the middle (an SVG's preserveAspectRatio slice)."""
    k = min(1.0, PICTURE_PX / max(w, h, 1.0))
    bw, bh = max(1, round(w * k)), max(1, round(h * k))
    big = img.scaled(bw, bh, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    return big.copy((big.width() - bw) // 2, (big.height() - bh) // 2, bw, bh), k


def paint_of(q, pre, w, h):
    """How the fill (pre "fill") or outline ("stroke") of built-in shape parameters q (assets.at) is painted over its w x h box
    (origin at its middle): a colour tuple, or a QBrush for a gradient, a texture or a picture."""
    c = q.get("color") if pre == "fill" else q.get("stroke_color", "#000000")
    c2 = q.get(pre + "_color2", "#000000")
    kind = q.get(pre + "_type", "solid")
    plain = tuple(assets.to_rgba(c, (0.0, 0.0, 0.0, 1.0) if pre == "stroke" else (1.0, 1.0, 1.0, 1.0)))
    if kind == "gradient" and (q.get(pre + "_gtype") in assets.RASTER_GRADIENTS or q.get(pre + "_ggeo")):
        gtype, geo, pts = assets.gradient_geo(q, pre, w, h)
        fx, fy, tx, ty, sx, sy = geo
        if gtype == "linear":
            g = QLinearGradient(fx * w - w / 2, fy * h - h / 2, tx * w - w / 2, ty * h - h / 2)
        elif gtype == "radial":
            g = QRadialGradient(0.0, 0.0, 1.0)
        else:
            a = assets.gradient_rgba(gtype, geo, pts, w, h)
            img = QImage(a.data, a.shape[1], a.shape[0], a.shape[1] * 4, QImage.Format_RGBA8888).copy()
            brush = QBrush(img.convertToFormat(QImage.Format_ARGB32_Premultiplied))
            brush.setTransform(QTransform().translate(-w / 2, -h / 2).scale(w / a.shape[1], h / a.shape[0]))
            return brush
        for x, col in pts:
            g.setColorAt(min(max(float(x), 0.0), 1.0), _qcolor_of(col))
        brush = QBrush(g)
        if gtype == "radial":                         # (the unit circle carried onto the ellipse whose axes end at to and side)
            brush.setTransform(QTransform((tx - fx) * w, (ty - fy) * h, (sx - fx) * w, (sy - fy) * h,
                                          fx * w - w / 2, fy * h - h / 2))
        return brush
    if kind == "gradient":
        stops = q.get(pre + "_stops") or None
        if q.get(pre + "_gtype", "linear") == "radial":
            g = QRadialGradient(0.0, 0.0, math.hypot(w, h) / 2)
            pts = stops or [(0.35, c), (1.0, c2)]
            if not stops:
                g.setColorAt(0.0, _qcolor_of(c))
        else:
            r = math.radians(q.get(pre + "_angle", 0))
            dx, dy = math.cos(r), math.sin(r)
            half = (abs(dx) * w + abs(dy) * h) / 2
            g = QLinearGradient(-dx * half, -dy * half, dx * half, dy * half)
            pts = stops or [(0.0, c), (1.0, c2)]
        for x, col in pts:
            g.setColorAt(min(max(float(x), 0.0), 1.0), _qcolor_of(col))
        return QBrush(g)
    img = None
    if kind in textures.KINDS:
        from PIL import Image
        a = textures.render(kind, max(1, round(w)), max(1, round(h)), q.get(pre + "_scale", 5), q.get(pre + "_seed", 0), q.get(pre + "_z", 0),
                            assets.to_rgba(c), assets.to_rgba(c2, (0.0, 0.0, 0.0, 1.0)))
        from PIL.ImageQt import ImageQt
        img = QImage(ImageQt(Image.fromarray(a, "RGBA"))).convertToFormat(QImage.Format_ARGB32_Premultiplied)
    elif kind == "image" and q.get(pre + "_image"):
        from . import upright
        path = upright.picture(q, q[pre + "_image"])
        if svgimage.is_svg(path):
            try:
                sw, sh = svgimage.size(path)
                k = PICTURE_PX / max(sw, sh)
                img = svgimage.raster(path, sw * k, sh * k)
            except ValueError:
                img = None
        else:
            from .srgb import to_srgb
            img = upright.load(path)
            img = None if img.isNull() else to_srgb(img).convertToFormat(QImage.Format_ARGB32_Premultiplied)
        upright.got(path, img is not None)
    if img is None or img.isNull():
        return plain
    img, k = _cover_image(img, w, h)
    brush = QBrush(img)
    brush.setTransform(QTransform().translate(-w / 2, -h / 2).scale(1 / k, 1 / k))
    return brush


def render(layers, w, h, k=1.0):
    """The layers drawn into a w x h picture (ARGB32 premultiplied, transparent): their canvas px, centred on 0, k picture px each."""
    from . import slices
    layers = slices.together(layers)
    img = QImage(max(1, w), max(1, h), QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    try:  # (an error with a painter still on its picture: Qt crashes when the picture goes)
        p.setRenderHints(QPainter.Antialiasing)
        p.translate(w / 2, h / 2)
        p.scale(k, k)
        for l in layers:
            p.setOpacity(l.alpha)
            p.setRenderHint(QPainter.SmoothPixmapTransform, l.piece is not None and not l.piece.tf.isIdentity())      # (a piece of a picture that has moved: no steps in it)
            if l.fill:
                p.fillPath(l.path, _qcolour(l.fill))
            if l.stroke and l.width > 0:
                joins = {"round": Qt.RoundJoin, "bevel": Qt.BevelJoin}.get(l.join, Qt.MiterJoin)
                line, wide, cap = l.path, l.width, _CAPS.get(l.cap, Qt.FlatCap)
                if l.dash:                               # the marks themselves, on the side of the edge they show on
                    line = dashes.painter_path(dashes.of_path(l.path, l.dash, l.width, l.align))
                    cap = Qt.RoundCap if l.dash.cap == "round" else Qt.FlatCap
                if l.align == "center":
                    p.strokePath(line, QPen(_qcolour(l.stroke), wide, Qt.SolidLine, cap, joins))
                else:                                    # (a solid one: twice as wide, the other half cut off by the outline)
                    pen = QPen(_qcolour(l.stroke), wide if l.dash else 2 * wide, Qt.SolidLine, cap, joins)
                    p.save()
                    if l.align == "inside":
                        p.setClipPath(l.path)
                    else:
                        cut = QPainterPath()
                        cut.addRect(QRectF(-w / k, -h / k, 2 * w / k, 2 * h / k))
                        p.setClipPath(cut.subtracted(l.path))
                    p.strokePath(line, pen)
                    p.restore()
    finally:
        p.end()
    return img


def point_pieces(layers, split=None):
    """The points the layers know (沿路徑取點, 網格取點...), one piece each: the dot drawn there (its own subpath when the layer has one
    per point, else a small circle), with that one point (x, y, direction, along) so 放實例到點上 inside a 逐項區域 puts it there.
    split: what cuts a path into its subpaths (_subpaths; a caller may keep them)."""
    return [_point_piece(lay, i, split) for lay in layers for i in range(len(lay.points or []))]


def point_piece(layers, i, wrap=False, split=None):
    """[point i of point_pieces(layers)] (negative: from the last; wrap: past the end from the first again), [] when there is none -
    without cutting the other layers up."""
    total = sum(len(lay.points or []) for lay in layers)
    if total and wrap:
        i %= total
    elif i < 0:
        i += total
    if not 0 <= i < total:
        return []
    for lay in layers:
        n = len(lay.points or [])
        if i < n:
            return [_point_piece(lay, i, split)]
        i -= n
    return []


def _point_piece(lay, i, split=None):
    pts, pt = lay.points, lay.points[i]
    subs = (split or _subpaths)(lay.path)
    if len(subs) == len(pts) and subs[i].boundingRect().adjusted(-1, -1, 1, 1).contains(QPointF(pt[0], pt[1])):
        path = subs[i]
    else:
        path = QPainterPath()
        path.addEllipse(QPointF(pt[0], pt[1]), 3.0, 3.0)
    return _like(lay, Layer(path, lay.fill, lay.stroke, lay.width, lay.join, lay.align, lay.dash, [tuple(pt)], lay.anchor, lay.cap))


# -- Illustrator-like path nodes: 增加錨點, 平滑, 鋸齒, 彎曲變形, 自由扭曲, 混合 / 形狀補間, 塗鴉, 虛線, 箭頭, 螺旋線, 路徑管理員 ----------------------
def _segs(sub):
    """(start (x, y), [(c1, c2, end)], closed) of a one-subpath QPainterPath: its lines as curves with handles at the thirds."""
    el = [sub.elementAt(i) for i in range(sub.elementCount())]
    if not el:
        return None, [], False
    start = (el[0].x, el[0].y)
    cur, i, segs = start, 1, []
    while i < len(el):
        e1 = el[i]
        if e1.type == QPainterPath.CurveToElement and i + 2 < len(el):
            end = (el[i + 2].x, el[i + 2].y)
            segs.append(((e1.x, e1.y), (el[i + 1].x, el[i + 1].y), end, False))
            cur, i = end, i + 3
        else:
            end = (e1.x, e1.y)
            segs.append(((cur[0] + (end[0] - cur[0]) / 3, cur[1] + (end[1] - cur[1]) / 3),
                         (cur[0] + (end[0] - cur[0]) * 2 / 3, cur[1] + (end[1] - cur[1]) * 2 / 3), end, True))
            cur, i = end, i + 1
    closed = bool(segs) and abs(cur[0] - start[0]) < 1e-6 and abs(cur[1] - start[1]) < 1e-6
    return start, segs, closed


def subdivided(layers, times=1):
    """增加錨點 (as Illustrator's 物件 > 路徑 > 增加錨點): every line and curve of every outline cut in half `times` times over, so the
    outline looks the same but has 2^times as many points (for 膨脹／捏縮, 移動點, 鋸齒… that work on the points)."""
    times = max(0, min(int(round(times)), 6))
    if not times:
        return list(layers)
    mid = lambda a, b: ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    out = []
    for lay in layers:
        path = QPainterPath()
        path.setFillRule(lay.path.fillRule())
        for sub in _subpaths(lay.path):
            start, segs, closed = _segs(sub)
            if start is None:
                continue
            for _ in range(times):
                cur, new = start, []
                for c1, c2, end, straight in segs:
                    if straight:
                        m = mid(cur, end)
                        new += [(None, None, m, True), (None, None, end, True)]
                    else:                                     # (de Casteljau at t = 0.5)
                        a, b, c = mid(cur, c1), mid(c1, c2), mid(c2, end)
                        d, e = mid(a, b), mid(b, c)
                        f = mid(d, e)
                        new += [(a, d, f, False), (e, c, end, False)]
                    cur = end
                segs = new
            path.moveTo(QPointF(*start))
            for c1, c2, end, straight in segs:
                if straight or c1 is None:
                    path.lineTo(QPointF(*end))
                else:
                    path.cubicTo(QPointF(*c1), QPointF(*c2), QPointF(*end))
            if closed:
                path.closeSubpath()
        out.append(lay.reshaped(path))
    return out


def _curve_through(pts, closed, k=1.0):
    """A QPainterPath through the points (x, y) as a smooth Catmull-Rom curve; k = 0: straight lines, 1: a full curve."""
    n = len(pts)
    path = QPainterPath(QPointF(*pts[0]))
    last = n if closed else n - 1
    for i in range(last):
        p1, p2 = pts[i], pts[(i + 1) % n]
        if k <= 0:
            path.lineTo(QPointF(*p2))
            continue
        pa = pts[(i - 1) % n] if closed or i > 0 else p1
        pb = pts[(i + 2) % n] if closed or i + 2 < n else p2
        c1 = (p1[0] + (p2[0] - pa[0]) / 6 * k, p1[1] + (p2[1] - pa[1]) / 6 * k)
        c2 = (p2[0] - (pb[0] - p1[0]) / 6 * k, p2[1] - (pb[1] - p1[1]) / 6 * k)
        path.cubicTo(QPointF(*c1), QPointF(*c2), QPointF(*p2))
    if closed:
        path.closeSubpath()
    return path


def smoothed(layers, amount=100.0):
    """平滑: the corners of every outline turned into a smooth curve through its points (`amount` percent: 0 leaves the corners, 100
    a full curve) - a rectangle becomes a cushion, 路徑的點 of a zigzag a wave. What is smooth already stays: a circle is still that circle."""
    k = min(max(amount, 0.0), 200.0) / 100.0
    if k <= 0:
        return list(layers)
    out = []
    for lay in layers:
        path = QPainterPath()
        path.setFillRule(lay.path.fillRule())
        for sub in _subpaths(lay.path):
            start, segs, _closed = _segs(sub)
            if not segs:
                continue
            pts = [start] + [end for _c1, _c2, end, _line in segs]
            n = len(segs)
            closed = n > 1 and math.hypot(pts[-1][0] - start[0], pts[-1][1] - start[1]) < 0.05
            if closed and n < 3 and all(line for *_c, line in segs):
                continue                                    # (there and back: no area, as before)
            handles = [[c1, c2] for c1, c2, _e, _line in segs]
            for i in range(n + 1 if not closed else n):
                p = pts[i]
                before, after = (i - 1) % n if closed or i > 0 else None, i if i < n else None     # (the pieces on both sides of the point)
                if before is not None and after is not None and not (segs[before][3] and segs[after][3]):
                    a = (p[0] - segs[before][1][0], p[1] - segs[before][1][1])
                    b = (segs[after][0][0] - p[0], segs[after][0][1] - p[1])
                    la, lb = math.hypot(*a), math.hypot(*b)
                    if la > 1e-6 and lb > 1e-6 and (a[0] * b[0] + a[1] * b[1]) / (la * lb) > 0.9962:
                        continue                            # (smooth already: turns less than 5 degrees)
                elif before is None and not segs[after][3] or after is None and not segs[before][3]:
                    continue                                # (the free end of a curve)
                pa = pts[before] if before is not None else p
                pb = segs[after][2] if after is not None else p
                way = ((pb[0] - pa[0]) / 6, (pb[1] - pa[1]) / 6)
                for seg, side, sign in ((before, 1, -1), (after, 0, 1)):
                    if seg is None:
                        continue
                    own = p if segs[seg][3] else handles[seg][side]
                    full = (p[0] + way[0] * sign, p[1] + way[1] * sign)
                    handles[seg][side] = (own[0] + (full[0] - own[0]) * k, own[1] + (full[1] - own[1]) * k)
            path.moveTo(QPointF(*start))
            for (c1, c2), (_a, _b, end, _line) in zip(handles, segs):
                path.cubicTo(QPointF(*c1), QPointF(*c2), QPointF(*end))
            if closed:
                path.closeSubpath()
        out.append(lay.reshaped(path))
    return out


def zigzagged(layers, size=10.0, ridges=4, spacing=0.0, smooth=False, phase=0.0):
    """鋸齒 (as Illustrator's 扭曲與變形 > 鋸齒): every outline pushed out and in, `size` px, at points spaced evenly along it - `ridges`
    for every piece of the outline between two of its points (`spacing` > 0: one every `spacing` px instead). Sharp corners, or a
    smooth wave through them; `phase` percent of a ridge slides the ridges along (round and round on a closed outline)."""
    import numpy as np
    out = []
    for lay in layers:
        path = QPainterPath()
        path.setFillRule(lay.path.fillRule())
        anchors = _anchors(lay.path)
        for j, (pts, closed) in enumerate(_lines(lay.path)):
            walk = _Walk(pts, closed)
            if walk.length <= 0:
                continue
            segs = len(anchors[j][0]) if j < len(anchors) and closed else (len(anchors[j][0]) - 1 if j < len(anchors) else 1)
            if spacing > 0:
                n = max(2, int(round(walk.length / spacing)))
            else:
                n = max(2, int(round(max(ridges, 0)) * max(segs, 1) * 2))
            if closed and n % 2:
                n += 1
            step = walk.length / n
            shift = (phase / 100.0 * 2 * step) % (2 * step) if closed else 0.0
            marks = []
            count = n if closed else n + 1
            for i in range(count):
                d = (i * step + shift) % walk.length if closed else min(i * step, walk.length)
                c = walk.at(d)
                a = math.radians(walk.direction(min(d, walk.length - 1e-6)))
                s = (size if i % 2 else -size) if (closed or 0 < i < count - 1) else 0.0
                marks.append((float(c[0] - math.sin(a) * s), float(c[1] + math.cos(a) * s)))
            path.addPath(_curve_through(marks, closed, 1.0 if smooth else 0.0))
        out.append(lay.reshaped(path))
    return out


WARPS = ("弧形", "下弧形", "上弧形", "拱形", "凸出", "旗形", "波浪形", "魚形", "上升", "魚眼", "膨脹", "擠壓", "扭轉")


def _warp_fn(style, b, phase):
    """fn(u, v) -> (du, dv) offsets in half-sizes for warp `style` (WARPS) bent b (-1..1): u, v the place in the box, -1..1 (v down)."""
    import numpy as np
    ph = math.radians(phase)
    if style == "下弧形":
        return lambda u, v: (0 * u, b * (1 - u * u) * (v + 1) / 2)
    if style == "上弧形":
        return lambda u, v: (0 * u, -b * (1 - u * u) * (1 - v) / 2)
    if style == "拱形":
        return lambda u, v: (0 * u, -b * (1 - u * u))
    if style == "凸出":
        return lambda u, v: (0 * u, b * (1 - u * u) * v)
    if style == "旗形":
        return lambda u, v: (0 * u, b * 0.5 * np.sin(math.pi * u + ph))
    if style == "波浪形":
        return lambda u, v: (0 * u, b * 0.4 * np.sin(2 * math.pi * u + ph) * (1 + 0.5 * v))
    if style == "魚形":
        def fish(u, v):
            k = 0.8 * np.exp(-((u + 0.3) / 0.55) ** 2) - 0.6 * np.exp(-((u - 0.55) / 0.25) ** 2)
            return 0 * u, b * k * v
        return fish
    if style == "上升":
        return lambda u, v: (0 * u, -b * np.sin(math.pi / 2 * u))
    if style == "魚眼":
        def eye(u, v):
            k = b * np.clip(1 - (u * u + v * v), 0.0, 1.0)
            return u * k, v * k
        return eye
    if style == "膨脹":
        return lambda u, v: (b * 0.5 * u * (1 - v * v), b * 0.5 * v * (1 - u * u))
    if style == "擠壓":
        return lambda u, v: (-b * 0.5 * u * (1 - v * v), b * 0.3 * v * (1 - u * u))
    if style == "扭轉":
        def twist(u, v):
            a = b * math.pi / 2 * np.clip(1 - np.sqrt(u * u + v * v), 0.0, 1.0)
            s, c = np.sin(a), np.cos(a)
            return u * c - v * s - u, u * s + v * c - v
        return twist
    return None                                         # (弧形: a bend round a circle, not an offset)


def warped(layers, style="弧形", bend=50.0, hdist=0.0, vdist=0.0, vertical=False, phase=0.0):
    """彎曲變形 (as Illustrator's 效果 > 彎曲): the layers bent as one by a style of WARPS, `bend` percent (negative: the other way),
    then `hdist` / `vdist` percent of perspective (one side taller / wider than the other). `vertical`: the style works top to bottom.
    `phase` degrees moves the waves of 旗形 and 波形 along (link it to time and the flag flies)."""
    import numpy as np
    if not layers:
        return []
    b = min(max(bend, -1000.0), 1000.0) / 100.0
    hd, vd = hdist / 100.0, vdist / 100.0
    if not b and not hd and not vd:
        return list(layers)
    box = bounds(layers)
    cx, cy = box.center().x(), box.center().y()
    w, h = max(box.width() / 2, 1e-6), max(box.height() / 2, 1e-6)
    if vertical:
        w, h = h, w
    fn = _warp_fn(style, b, phase)
    step = max(0.5, min(w, h) / 60.0, max(w, h) / 400.0)

    def place(at):
        dx, dy = at[:, 0] - cx, at[:, 1] - cy
        if vertical:
            dx, dy = dy, dx
        if b:
            if fn is None:                              # (弧形: the middle line becomes an arc of the same length)
                r0 = w / (b * math.pi / 2)
                th = dx / r0
                r = r0 - dy
                dx, dy = r * np.sin(th), r0 - r * np.cos(th)
            else:
                du, dv = fn(dx / w, dy / h)
                dx, dy = dx + du * w, dy + dv * h
        if hd:
            dy = dy * (1 + hd * np.clip(dx / w, -1.5, 1.5))
        if vd:
            dx = dx * (1 + vd * np.clip(dy / h, -1.5, 1.5))
        if vertical:
            dx, dy = dy, dx
        return np.stack([cx + dx, cy + dy], axis=1)
    out = []
    for lay in layers:
        if lay.points:
            out.append(_points_mapped(lay, place))
            continue
        lines = [(place(_resampled(pts, closed, step)[0]), closed) for pts, closed in _lines(lay.path)]
        out.append(lay.styled(_path_of(lines, lay.path.fillRule())))
    return out


def free_distorted(layers, tl=(0.0, 0.0), tr=(0.0, 0.0), br=(0.0, 0.0), bl=(0.0, 0.0)):
    """自由扭曲 (as Illustrator's 扭曲與變形 > 自由扭曲): the four corners of the layers' box moved by tl, tr, br, bl px and everything inside
    stretched with them (a straight edge may bend a little where the box becomes no parallelogram)."""
    import numpy as np
    if not layers or not any(v for c in (tl, tr, br, bl) for v in c):
        return list(layers)
    box = bounds(layers)
    x0, y0, bw, bh = box.left(), box.top(), max(box.width(), 1e-6), max(box.height(), 1e-6)
    corners = [np.array(p, float) + np.array(d, float) for p, d in
               (((x0, y0), tl), ((x0 + bw, y0), tr), ((x0 + bw, y0 + bh), br), ((x0, y0 + bh), bl))]
    step = max(0.5, max(bw, bh) / 200.0)
    out = []

    def place(at):
        u, v = ((at[:, 0] - x0) / bw)[:, None], ((at[:, 1] - y0) / bh)[:, None]
        return (1 - u) * (1 - v) * corners[0] + u * (1 - v) * corners[1] + u * v * corners[2] + (1 - u) * v * corners[3]
    for lay in layers:
        if lay.points:
            out.append(_points_mapped(lay, place))
            continue
        lines = []
        for pts, closed in _lines(lay.path):
            res, _walk = _resampled(pts, closed, step)
            lines.append((place(res), closed))
        out.append(lay.styled(_path_of(lines, lay.path.fillRule())))
    return out


_BLEND_N = 160                                          # (the most points an outline is cut into to blend it with another)


def _even(pts, closed, n):
    """n points evenly spaced along the outline (a closed one without its start repeated)."""
    import numpy as np
    p = np.vstack([pts, pts[:1]]) if closed else pts
    cum = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))))
    if cum[-1] <= 0:
        return np.repeat(pts[:1], n, axis=0)
    ds = np.linspace(0.0, cum[-1], n, endpoint=not closed)
    return np.stack([np.interp(ds, cum, p[:, 0]), np.interp(ds, cum, p[:, 1])], axis=1)


def _signed_area(p):
    import numpy as np
    return 0.5 * float(np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1]))


def _matched(a, b, closed):
    """b turned round so its points go with a's: the same way round, starting where it best fits (closed outlines only)."""
    import numpy as np
    if not closed:
        return b
    if (_signed_area(a) > 0) != (_signed_area(b) > 0):
        b = b[::-1]
    ra, rb = a - a.mean(axis=0), b - b.mean(axis=0)
    fa, fb = np.fft.fft(ra[:, 0] + 1j * ra[:, 1]), np.fft.fft(rb[:, 0] + 1j * rb[:, 1])
    match = np.fft.ifft(np.conj(fa) * fb).real              # (match[k] = sum of a_i . b_(i+k): the shift that fits best is the largest)
    return np.roll(b, -int(np.argmax(match)), axis=0)


def _mix_paint(a, b, t):
    """The paint t of the way from a to b: colours mixed, a colour and nothing fade, a gradient / picture snaps half way."""
    if isinstance(a, QBrush) or isinstance(b, QBrush):
        return a if t < 0.5 else b
    if a is None and b is None:
        return None
    if a is None:
        a = tuple(b[:3]) + (0.0,)
    if b is None:
        b = tuple(a[:3]) + (0.0,)
    return tuple(float(a[i] + (b[i] - a[i]) * t) for i in range(4))


def _blend_pairs(a_layers, b_layers):
    """[(layer a, layer b, [(points a, points b, closed)])]: the outlines of a matched with those of b, one by one (the fewer go round)."""
    if not a_layers or not b_layers:
        return []
    n = max(len(a_layers), len(b_layers))
    out = []
    for i in range(n):
        la, lb = a_layers[i % len(a_layers)], b_layers[i % len(b_layers)]
        sa, sb = _lines(la.path), _lines(lb.path)
        if not sa or not sb:
            continue
        m = max(len(sa), len(sb))
        subs = []
        for j in range(m):
            (pa, ca), (pb, cb) = sa[j % len(sa)], sb[j % len(sb)]
            closed = ca and cb
            long = max(_Walk(pa, ca).length, _Walk(pb, cb).length)
            n = int(min(max(long / 4.0, 24), _BLEND_N)) // 2 * 2          # (a point every 4 px or so: a small letter needs fewer)
            ea, eb = _even(pa, ca and closed, n), _even(pb, cb and closed, n)
            subs.append((ea, _matched(ea, eb, closed), closed))
        out.append((la, lb, subs))
    return out


def _mid(a, b, t):
    """The 錨點 t of the way from a to b (QPointF or None: the other)."""
    return a + (b - a) * t if a is not None and b is not None else a if b is None else b


def _blend_at(pairs, t):
    out = []
    for la, lb, subs in pairs:
        lines = [(pa + (pb - pa) * t, closed) for pa, pb, closed in subs]
        lay = la if t < 0.5 else lb
        out.append(_like(lay, Layer(_path_of(lines, lay.path.fillRule()), _mix_paint(la.fill, lb.fill, t), _mix_paint(la.stroke, lb.stroke, t),
                         la.width + (lb.width - la.width) * t, lay.join, lay.align, lay.dash, anchor=_mid(la.anchor, lb.anchor, t), cap=lay.cap)))
        out[-1].alpha = la.alpha + (lb.alpha - la.alpha) * t
    return out


def blended(a_layers, b_layers, steps=5, ends=True, ease=0.0):
    """混合 (as Illustrator's 漸變工具 / 物件 > 漸變): `steps` shapes in between the outlines of a and those of b, their places, shapes,
    colours and stroke widths going evenly from one to the other (`ends`: a and b themselves too, at the two ends). `ease` percent
    crowds the steps towards both ends."""
    if not a_layers or not b_layers:
        return list(a_layers or b_layers or [])
    steps = max(0, min(int(round(steps)), 500))
    pairs = _blend_pairs(a_layers, b_layers)
    out = list(a_layers) if ends else []
    k = min(max(ease, 0.0), 100.0) / 100.0
    for i in range(1, steps + 1):
        t = i / (steps + 1)
        t = t + (t * t * (3 - 2 * t) - t) * k
        out += _blend_at(pairs, t)
    return out + (list(b_layers) if ends else [])


def morphed(a_layers, b_layers, amount=50.0):
    """形狀補間: the one shape `amount` percent of the way from the outlines of a to those of b (0: a as it is, 100: b) - link it to
    time or a keyframe and a turns into b."""
    if not a_layers or not b_layers:
        return list(a_layers or b_layers or [])
    t = min(max(amount, 0.0), 100.0) / 100.0
    if t <= 0:
        return list(a_layers)
    if t >= 1:
        return list(b_layers)
    return _blend_at(_blend_pairs(a_layers, b_layers), t)


def _edges(lines):
    """(starts, ends) (N x 2 arrays) of all the edges of the outlines, each closed."""
    import numpy as np
    rings = [np.vstack([pts, pts[:1]]) for pts, _closed in lines]           # (an open outline fills as if closed)
    return np.vstack([r[:-1] for r in rings]), np.vstack([r[1:] for r in rings])


def _row_spans(edges, y):
    """[(x left, x right)] where the horizontal line at y is inside the outlines (odd-even), from left to right."""
    import numpy as np
    a, b = edges
    hit = ((a[:, 1] <= y) & (b[:, 1] > y)) | ((b[:, 1] <= y) & (a[:, 1] > y))
    if not hit.any():
        return []
    aa, bb = a[hit], b[hit]
    xs = np.sort(aa[:, 0] + (y - aa[:, 1]) / (bb[:, 1] - aa[:, 1]) * (bb[:, 0] - aa[:, 0]))
    return [(float(xs[i]), float(xs[i + 1])) for i in range(0, len(xs) - 1, 2)]


def scribbled(layers, angle=30.0, spacing=8.0, width=2.0, overlap=2.0, jitter=20.0, curvy=30.0, seed=0, phase=0.0):
    """塗鴉 (as Illustrator's 風格化 > 塗鴉): every filled outline filled with a pen going back and forth instead, lines `spacing` px apart
    at `angle` degrees, `width` px wide, going `overlap` px past the edge (negative: stopping short). `jitter` percent of the spacing
    makes it shaky (`seed` picks how; `phase` moves the shake on, linked to time it boils), `curvy` percent rounds the turns."""
    import random
    import numpy as np
    out = []
    spacing = max(spacing, 0.5)
    k = min(max(curvy, 0.0), 100.0) / 100.0
    for lay in layers:
        box = lay.path.boundingRect()
        if box.width() <= 0 or box.height() <= 0:
            continue
        c = box.center()
        to = QTransform().translate(c.x(), c.y()).rotate(-angle).translate(-c.x(), -c.y())
        lines = _lines(to.map(lay.path))
        if not lines:
            continue
        edges = _edges(lines)
        top = min(float(p[:, 1].min()) for p, _ in lines)
        bottom = max(float(p[:, 1].max()) for p, _ in lines)
        rows = min(int((bottom - top) / spacing) + 1, 2000)
        rnd = random.Random(int(seed) * 7919 + int(math.floor(phase)))
        nxt = random.Random(int(seed) * 7919 + int(math.floor(phase)) + 1)
        blend = phase - math.floor(phase)
        shake = lambda: (rnd.uniform(-1, 1) * (1 - blend) + nxt.uniform(-1, 1) * blend) * jitter / 100.0 * spacing
        strokes, cur, last_span, right = [], [], None, False
        for r in range(rows):
            y = top + (r + 0.5) * (bottom - top) / rows if rows > 1 else (top + bottom) / 2
            spans = _row_spans(edges, y)
            if not spans:
                if cur:
                    strokes.append(cur)
                cur, last_span = [], None
                continue
            span = min(spans, key=lambda s: abs((s[0] + s[1]) / 2 - (last_span[0] + last_span[1]) / 2)) if last_span else spans[0]
            if last_span and (span[0] > last_span[1] or span[1] < last_span[0]):
                strokes.append(cur)
                cur = []
            x = (span[1] + overlap if right else span[0] - overlap) + shake()
            cur.append((x, y + shake()))
            right = not right
            last_span = span
            for s in spans:                              # (the other parts of this row: a stroke of their own)
                if s is not span and s[1] - s[0] > spacing:
                    strokes.append([(s[0] - overlap, y), (s[1] + overlap, y)])
        if cur:
            strokes.append(cur)
        path = QPainterPath()
        for pts in strokes:
            if len(pts) < 2:
                continue
            if k <= 0:
                path.addPath(_curve_through(pts, False, 0.0))
                continue
            q = QPainterPath(QPointF(*pts[0]))          # (round turns: through the middles, the corners as handles)
            for i in range(1, len(pts) - 1):
                a, b, cc = pts[i - 1], pts[i], pts[i + 1]
                m0 = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) if i > 1 else a
                m1 = ((b[0] + cc[0]) / 2, (b[1] + cc[1]) / 2)
                p0 = (m0[0] + (b[0] - m0[0]) * (1 - k), m0[1] + (b[1] - m0[1]) * (1 - k))
                p1 = (b[0] + (m1[0] - b[0]) * k, b[1] + (m1[1] - b[1]) * k)
                q.lineTo(QPointF(*p0))
                q.quadTo(QPointF(*b), QPointF(*p1))
            q.lineTo(QPointF(*pts[-1]))
            path.addPath(q)
        st = QPainterPathStroker()
        st.setWidth(max(width, 0.1))
        st.setCapStyle(Qt.RoundCap)
        st.setJoinStyle(Qt.RoundJoin)
        ink = st.createStroke(path)
        ink.setFillRule(Qt.WindingFill)
        back = to.inverted()[0]
        out.append(_like(lay, Layer(back.map(ink), lay.fill or _ink(lay), None, 0.0, anchor=lay.anchor)))
    return out


DASH_STYLES = dashes.STYLES[1:]                         # ((name, style)) the marks a 虛線外框 can have


def dashed(layers, length=24.0, gap=16.0, offset=0.0, style="dash", round_cap=True, width=0.0, keep_fill=False):
    """虛線: every outline drawn as a dashed stroke - marks `length` px long with `gap` px between, slid `offset` px along (link it to
    time: marching ants). The stroke is its own (`width` > 0: that wide); an outline with only a fill gets a stroke of the fill's colour
    (4 px), and loses the fill unless `keep_fill`."""
    out = []
    dash = dashes.Dash(style, max(length, 0.1), max(gap, 0.0), offset, "round" if round_cap else "butt")
    for lay in layers:
        stroke = lay.stroke or lay.fill or (1.0, 1.0, 1.0, 1.0)
        w = width if width > 0 else (lay.width if lay.stroke and lay.width > 0 else 4.0)
        fill = lay.fill if (keep_fill or lay.stroke) else None
        out.append(_like(lay, Layer(lay.path, fill, stroke, w, lay.join, lay.align, dash, lay.points, lay.anchor, lay.cap), True))
    return out


ARROWS = dashes.MARKERS                                  # ((name, key)) the arrowheads / end marks a line can have
_PULL = {"triangle": 0.6, "swallow": 0.45, "dot": 0.5, "ring": 1.0, "square": 0.6, "box": 1.0, "diamond": 0.5, "hollow_diamond": 1.0}


def marker_key(v):
    """The key of an end mark given by its key or its name (a node's menu keeps names); "none" for anything else."""
    names = dict(ARROWS)
    return v if v in names.values() else names.get(v, "none")


def _arrow_head(kind, tip, deg, size, w):
    """The QPainterPath (filled, winding) of end mark `kind` (a key of ARROWS) with its tip at `tip`, pointing `deg` degrees, `size`
    px long, on a line w px wide (open and hollow marks are drawn with lines as wide)."""
    s, lw = size, max(w, 0.5)
    shape = QPainterPath()
    line = None
    if kind == "triangle":
        shape.moveTo(0, 0)
        shape.lineTo(-s, -s * 0.5)
        shape.lineTo(-s, s * 0.5)
        shape.closeSubpath()
    elif kind == "swallow":
        shape.moveTo(0, 0)
        shape.lineTo(-s, -s * 0.55)
        shape.lineTo(-s * 0.7, 0)
        shape.lineTo(-s, s * 0.55)
        shape.closeSubpath()
    elif kind in ("arrow", "thin"):
        line = QPainterPath(QPointF(-s, -s * 0.6))
        line.lineTo(0, 0)
        line.lineTo(-s, s * 0.6)
        if kind == "thin":
            lw *= 0.5
    elif kind == "harpoon":
        line = QPainterPath(QPointF(-s, -s * 0.6))
        line.lineTo(0, 0)
    elif kind == "dot":
        shape.addEllipse(QPointF(-s / 2, 0), s / 2, s / 2)
    elif kind == "ring":
        line = QPainterPath()
        line.addEllipse(QPointF(-s / 2, 0), max(s / 2 - lw / 2, 0.1), max(s / 2 - lw / 2, 0.1))
    elif kind == "square":
        shape.addRect(QRectF(-s, -s / 2, s, s))
    elif kind == "box":
        k = lw / 2
        line = QPainterPath()
        line.addRect(QRectF(-s + k, -s / 2 + k, max(s - 2 * k, 0.1), max(s - 2 * k, 0.1)))
    elif kind in ("diamond", "hollow_diamond"):
        k = lw * 0.7 if kind == "hollow_diamond" else 0.0
        p = QPainterPath()
        p.moveTo(-k, 0)
        p.lineTo(-s / 2, -s / 2 + k)
        p.lineTo(-s + k, 0)
        p.lineTo(-s / 2, s / 2 - k)
        p.closeSubpath()
        if kind == "hollow_diamond":
            line = p
        else:
            shape = p
    elif kind == "bar":
        shape.addRect(QRectF(-lw, -s * 0.6, lw, s * 1.2))
    elif kind == "slash":
        line = QPainterPath(QPointF(-s * 0.3 - lw / 2, s * 0.6))
        line.lineTo(s * 0.3 - lw / 2, -s * 0.6)
    else:
        return QPainterPath()
    if line is not None:
        st = QPainterPathStroker()
        st.setWidth(lw)
        st.setCapStyle(Qt.RoundCap if kind not in ("ring", "box", "hollow_diamond") else Qt.FlatCap)
        st.setJoinStyle(Qt.MiterJoin if kind in ("thin", "box", "hollow_diamond") else Qt.RoundJoin)
        shape = st.createStroke(line)
    shape.setFillRule(Qt.WindingFill)
    return QTransform().translate(tip[0], tip[1]).rotate(deg).map(shape)


def path_d(path):
    """SVG path data of QPainterPath path."""
    out, i, n = [], 0, path.elementCount()
    f = lambda x: f"{x:.2f}".rstrip("0").rstrip(".")
    while i < n:
        e = path.elementAt(i)
        if e.type == QPainterPath.MoveToElement:
            out.append(f"M{f(e.x)} {f(e.y)}")
        elif e.type == QPainterPath.LineToElement:
            out.append(f"L{f(e.x)} {f(e.y)}")
        elif e.type == QPainterPath.CurveToElement and i + 2 < n:
            c2, end = path.elementAt(i + 1), path.elementAt(i + 2)
            out.append(f"C{f(e.x)} {f(e.y)} {f(c2.x)} {f(c2.y)} {f(end.x)} {f(end.y)}")
            i += 2
        i += 1
    return " ".join(out)


def marker_reach(kind, size):
    """How far (px) end mark `kind` `size` px long reaches sideways from its line at most (what a picture of it must make room for)."""
    return 0.0 if marker_key(kind) == "none" else size * 0.62


_FIT_CACHE = {}


def _outer_of(kind, shape):
    """The whole area a hollow end mark (ring, box, hollow diamond) fences in, its hole included - None for any other mark."""
    r = shape.boundingRect()
    out = QPainterPath()
    if kind == "ring":
        out.addEllipse(r)
    elif kind == "box":
        out.addRect(r)
    elif kind == "hollow_diamond":
        out.addPolygon(QPolygonF([QPointF(r.left(), r.center().y()), QPointF(r.center().x(), r.top()),
                                  QPointF(r.right(), r.center().y()), QPointF(r.center().x(), r.bottom())]))
    else:
        return None
    return out


def _fit_depth(kind, s, w):
    """How far (px, along the line) from its tip a line `w` px wide may end inside end mark `kind` `s` px long so it fits: the cut end lies
    wholly on the mark's own ink (no gap where a round or slanted mark curves away from it), and none of the line shows in a hollow one.
    The shallowest such end, a little further in (so the seam has overlap); None when none fits (a line wider than the mark)."""
    key = (kind, round(s, 2), round(w, 2))
    if key in _FIT_CACHE:
        return _FIT_CACHE[key]
    shape = _arrow_head(kind, (0.0, 0.0), 0.0, s, w)
    outer = _outer_of(kind, shape)
    h = max(w, 0.5) / 2
    ys = [h * (2 * i / 8 - 1) for i in range(9)]
    ys_in = [h * (2 * i / 6 - 1) for i in range(7)]

    def fits(a):
        if any(not shape.contains(QPointF(-a, y)) for y in ys):
            return False
        if outer is not None:
            for i in range(15):
                x = -a - (s - a) * i / 14.0
                for y in ys_in:
                    pt = QPointF(x, y)
                    if outer.contains(pt) and not shape.contains(pt):
                        return False
        return True

    found = None
    steps = 32
    for i in range(steps + 1):
        a = s * (1.0 - i / steps)
        if fits(a):
            found = a
            break
    if found is not None:
        extra = max(0.6, w * 0.12)
        if found - extra > 0 and fits(found - extra):
            found -= extra
    if len(_FIT_CACHE) > 512:
        _FIT_CACHE.clear()
    _FIT_CACHE[key] = found
    return found


def _chord_back(walk, d, sign, s):
    """How far along the outline (px) from its end at distance d (sign +1: the line's end, -1: its start) the point is that lies a straight
    s px from that end - the back of an end mark `s` px long laid along the line - or None when the outline is too short (half of it)."""
    import numpy as np
    p = walk.at(d)
    lo, hi = s, walk.length / 2
    if hi < lo or float(np.hypot(*(p - walk.at(d - sign * hi)))) < s:
        return None
    for _i in range(32):
        mid = (lo + hi) / 2
        if float(np.hypot(*(p - walk.at(d - sign * mid)))) < s:
            lo = mid
        else:
            hi = mid
    return hi


def ends_of(path, start="none", end="none", start_size=100.0, end_size=100.0, width=4.0, pull=True):
    """(the line, the end marks) of QPainterPath path: the end marks of the kinds of ARROWS at the start and the end of each of its open
    outlines, `start_size` / `end_size` percent of 4 times `width` long, as one filled QPainterPath; the line, without the stretches the
    filled marks cover when `pull` (so a round end does not poke out past the tip) - path itself when nothing is cut off. A line that
    ends inside a mark ends where it fits that mark whatever its width (see _fit_depth), straight along the mark's axis."""
    start, end = marker_key(start), marker_key(end)
    heads = QPainterPath()
    heads.setFillRule(Qt.WindingFill)
    if start == "none" and end == "none":
        return path, heads
    body = QPainterPath()
    body.setFillRule(path.fillRule())
    cut_any = False
    for pts, closed in _lines(path):
        walk = _Walk(pts, closed)
        if closed or walk.length <= 0:
            body.addPath(_path_of([(pts, closed)]))
            continue
        a, b = 0.0, walk.length
        head_far = tail_far = None                  # (where the line ends inside a start / end mark that it fits)
        for which, kind, pct in (("start", start, start_size), ("end", end, end_size)):
            if kind == "none":
                continue
            s = max(width * 4.0 * pct / 100.0, 0.5)
            d = walk.length if which == "end" else 0.0
            sign = 1 if which == "end" else -1
            t = _chord_back(walk, d, sign, s) if pull and kind in _PULL else None
            depth = _fit_depth(kind, s, width) if t is not None else None
            if depth is not None:                   # laid along the chord from the point s px back: the line ends square inside the mark
                p, q = walk.at(d), walk.at(d - sign * t)
                v = p - q
                ux, uy = float(v[0]), float(v[1])
                n = math.hypot(ux, uy) or 1.0
                ux, uy = ux / n, uy / n
                heads.addPath(_arrow_head(kind, (float(p[0]), float(p[1])), math.degrees(math.atan2(uy, ux)), s, width))
                far = (float(p[0]) - ux * depth, float(p[1]) - uy * depth)
                if which == "end":
                    b = d - t
                    tail_far = far
                else:
                    a = t
                    head_far = far
                cut_any = True
                continue
            back = min(s, walk.length) * sign
            p, q = walk.at(d), walk.at(d - back * 0.5)
            deg = math.degrees(math.atan2(p[1] - q[1], p[0] - q[0]))
            heads.addPath(_arrow_head(kind, (float(p[0]), float(p[1])), deg, s, width))
            if pull and kind in _PULL:
                cut = min(s * _PULL[kind], walk.length / 2)
                if which == "end":
                    b = walk.length - cut
                else:
                    a = cut
                cut_any = True
        run = walk.stretch(a, b) if b >= a else []
        if len(run) >= 2:
            if head_far is not None:
                run = [head_far] + run
            if tail_far is not None:
                run = run + [tail_far]
            body.addPath(_path_of([(run, False)]))
    return (body if cut_any else path), heads


def end_caps(path, cap, width, start=True, end=True):
    """The round or square ends (線條端點 cap) of the open outlines of QPainterPath path, a line `width` px wide, as one filled
    QPainterPath: on their starts, their ends, or both (each reaches a little into the line, so no gap shows between them)."""
    out = QPainterPath()
    out.setFillRule(Qt.WindingFill)
    half, into = width / 2, min(0.5, width / 4)
    piece = QPainterPath()
    if cap == "round":
        piece.moveTo(-into, -half)
        piece.lineTo(0, -half)
        piece.arcTo(QRectF(-half, -half, width, width), 90, -180)
        piece.lineTo(-into, half)
        piece.closeSubpath()
    elif cap == "square":
        piece.addRect(QRectF(-into, -half, half + into, width))
    for pts, closed in _lines(path) if cap in ("round", "square") else ():
        walk = _Walk(pts, closed)
        if closed or walk.length <= 0:
            continue
        for on, d, turn in ((start, 0.0, 180.0), (end, walk.length, 0.0)):
            if on:
                at = walk.at(d)
                out.addPath(QTransform().translate(float(at[0]), float(at[1])).rotate(walk.direction(d) + turn).map(piece))
    return out


def arrowed(layers, start="無", end="三角", size=100.0, pull=True, end_size=None):
    """箭頭端點 (as Illustrator's 筆畫 > 箭頭): end marks of the kinds of ARROWS (a name or a key) at the start and the end of every open
    outline, `size` percent (`end_size`: of the end's, when given) of 4 times its stroke width long (its fill's colour when it has no
    stroke). `pull`: the line stops where a filled mark starts, so a round end does not poke out past the tip. Closed outlines get none.
    Behind 修剪路徑, the arrow draws itself."""
    out = []
    for lay in layers:
        w = lay.width if lay.stroke and lay.width > 0 else 4.0
        body, heads = ends_of(lay.path, start, end, size, size if end_size is None else end_size, w, pull)
        if heads.isEmpty():
            out.append(lay)
            continue
        line = lay if body is lay.path and lay.cap == "butt" else lay.styled(body)
        if lay.cap != "butt" and not lay.dash:           # (線條端點: only on the ends without a mark, as pieces of their own)
            heads.addPath(end_caps(lay.path, lay.cap, w, marker_key(start) == "none", marker_key(end) == "none"))
            line.cap = "butt"
        out.append(line)
        out.append(_like(lay, Layer(heads, _ink(lay), None, 0.0, anchor=lay.anchor)))
    return out


def spiral(outer=300.0, inner=0.0, turns=5.0, degrees=0.0, colour=(1.0, 1.0, 1.0, 1.0), width=6.0, clockwise=True):
    """螺旋線: a spiral from `inner` px out to `outer` px from the middle of the frame, `turns` times round, turned `degrees`, as a
    `width` px line."""
    import numpy as np
    turns = min(max(turns, 0.05), 200.0)
    n = max(8, int(turns * 72))
    th = np.linspace(0.0, turns * 2 * math.pi, n + 1)
    r = inner + (outer - inner) * th / th[-1]
    sgn = 1.0 if clockwise else -1.0
    a = sgn * th + math.radians(degrees)
    pts = np.stack([r * np.cos(a), r * np.sin(a)], axis=1)
    return [Layer(_path_of([(pts, False)]), None, tuple(colour), max(width, 0.1), "round", "center")]


PATHFINDERS = (("切成每一塊", "divide"), ("剪除後方", "trim"), ("合併同色", "merge"), ("裁切", "crop"), ("減去後方", "minus_back"),
               ("減去前方", "minus_front"), ("全部合成一個", "unite"))


def _empty(path):
    r = path.boundingRect()
    return path.isEmpty() or r.width() * r.height() < 1e-6


def pathfinder(layers, how="divide"):
    """路徑管理員 (as Illustrator's 路徑管理員), on the outlines as they lie one over another (the later on top):
    divide - cut into every piece where they overlap, each painted as the top one there; trim - each loses what the ones above cover;
    merge - trim, then touching ones of the same paint become one; crop - everything cut to the top one, which goes away;
    minus_back - the top one less all under it; minus_front - the bottom one less all above it; unite - all of them one outline, painted
    as the top one."""
    layers = [l for l in layers if not _empty(l.path)]
    if how == "unite" and layers:                       # (one alone too: a letter's strokes that lie over each other become one)
        return [layers[-1].styled(combine_paths("union", [l.path for l in layers]) if len(layers) > 1 else QPainterPath(layers[0].path).simplified())]
    if len(layers) < 2:
        return list(layers)
    reg = lambda l: QPainterPath(l.path)
    cut = lambda op, a, b: combine_paths(op, [a, b])
    if how == "crop":
        top = reg(layers[-1])
        return [l.styled(p) for l in layers[:-1] for p in [cut("intersect", reg(l), top)] if not _empty(p)]
    if how == "minus_back":
        p = reg(layers[-1])
        for l in layers[:-1]:
            p = cut("subtract", p, reg(l))
        return [layers[-1].styled(p)] if not _empty(p) else []
    if how == "minus_front":
        p = reg(layers[0])
        for l in layers[1:]:
            p = cut("subtract", p, reg(l))
        return [layers[0].styled(p)] if not _empty(p) else []
    if how == "divide":
        pieces = []                                     # [(path, layer whose paint it has)]
        for l in layers:
            r = reg(l)
            nxt = []
            for p, owner in pieces:
                rest, inter = cut("subtract", p, r), cut("intersect", p, r)
                if not _empty(rest):
                    nxt.append((rest, owner))
                if not _empty(inter):
                    nxt.append((inter, l))
            fresh = r
            for p, _o in pieces:
                fresh = cut("subtract", fresh, p)
            if not _empty(fresh):
                nxt.append((fresh, l))
            pieces = nxt
        out = []
        for p, owner in pieces:                         # (every island a piece of its own)
            out += pieces_of(owner.styled(p))
        return out
    out = []                                            # (trim / merge: each less the ones above it)
    for i, l in enumerate(layers):
        p = reg(l)
        for above in layers[i + 1:]:
            p = cut("subtract", p, reg(above))
        if not _empty(p):
            out.append(l.styled(p))
    if how == "merge":
        merged = []
        for l in out:
            same = next((m for m in merged if _paint_key(m.fill) == _paint_key(l.fill) and _paint_key(m.stroke) == _paint_key(l.stroke)
                         and m.path.boundingRect().adjusted(-1, -1, 1, 1).intersects(l.path.boundingRect())), None)
            if same is None:
                merged.append(l)
            else:
                merged[merged.index(same)] = same.styled(cut("union", same.path, l.path))
        out = merged
    return out


def pieces_of(layer):
    """The islands of one layer (an outline with the holes inside it), each a layer with its paint."""
    return pieces([layer], SPLITS[1])


# -- 平鋪 --------------------------------------------------------------------------------------------------------------------------
TILINGS = (("方格", "grid"), ("磚塊（橫排錯開）", "brick_row"), ("磚塊（直排錯開）", "brick_col"), ("六角（橫排）", "hex_row"),
           ("六角（直排）", "hex_col"), ("三角（一正一倒）", "triangle"))
TILE_FLIPS = (("不翻", ""), ("左右", "x"), ("上下", "y"), ("左右和上下", "xy"))
TILE_EDGES = (("沿範圍裁切", "clip"), ("碰到的整塊留著", "touch"), ("只留完整的", "whole"))
_TILE_CELLS = 40000                                     # (the most places looked at)


def tiled(layers, region_layers=None, layout="grid", columns=5, rows=5, gap=(0.0, 0.0), shift=50.0, scale=100.0, angle=0.0, turn=0.0,
          flip="", slide=(0.0, 0.0), edge="clip"):
    """平鋪: the layers as a tile, copied side by side (as Illustrator's 圖樣). With region_layers the copies fill the outlines of those,
    whatever their size (`edge`, TILE_EDGES: cut along them, the ones that touch them whole, or only the ones that are all inside);
    without, there are `columns` x `rows` of them about the tile itself. layout: TILINGS; a cell is the tile's box, `scale` percent as
    big, and gap = (x, y) px more (negative: they overlap); `shift` percent of a cell every row (column) of bricks is pushed on.
    angle: the whole pattern turned; turn: every cell that much more than the one before it; flip: every other one mirrored. slide px moves
    the pattern (inside a region it never runs out). No more than MAX_COPIES outlines come out, those nearest the middle."""
    if not layers:
        return []
    box = bounds(layers)
    k = max(scale, 0.01) / 100.0
    w, h = max(box.width() * k + gap[0], 0.5), max(box.height() * k + gap[1], 0.5)
    push = shift / 100.0
    sx, sy, row_push, col_push = {"brick_row": (w, h, push, 0.0), "brick_col": (w, h, 0.0, push), "hex_row": (w, h * 0.75, 0.5, 0.0),
                                  "hex_col": (w * 0.75, h, 0.0, 0.5), "triangle": (w / 2, h, 0.0, 0.0)}.get(layout, (w, h, 0.0, 0.0))
    at = lambda i, j: ((i + (j * row_push) % 1.0) * sx, (j + (i * col_push) % 1.0) * sy)
    area = None
    if region_layers is not None:
        area = region(region_layers)
        around = area.boundingRect()
        if area.isEmpty() or around.width() * around.height() <= 0:
            return []
        c = around.center()
    else:
        c = box.center()
    grid = QTransform().translate(c.x() + slide[0], c.y() + slide[1]).rotate(angle)
    if area is not None:
        reach = grid.inverted()[0].mapRect(around)          # (the region as the pattern sees it, and as far out as a turned tile reaches in)
        far = max([l.width for l in layers if l.stroke] + [0.0]) * k
        more = (math.hypot(box.width(), box.height()) * k / 2 + far) if turn else 0.0
        mx, my = max(box.width() * k / 2 + far, more), max(box.height() * k / 2 + far, more)
        i0, i1 = math.floor((reach.left() - mx) / sx) - 1, math.ceil((reach.right() + mx) / sx)
        j0, j1 = math.floor((reach.top() - my) / sy) - 1, math.ceil((reach.bottom() + my) / sy)
        many = (i1 - i0 + 1) * (j1 - j0 + 1)
        if many > _TILE_CELLS:                              # (tiny tiles: only the middle)
            f = math.sqrt(_TILE_CELLS / many)
            mi, mj, hi, hj = (i0 + i1) // 2, (j0 + j1) // 2, max(int((i1 - i0) * f / 2), 1), max(int((j1 - j0) * f / 2), 1)
            i0, i1, j0, j1 = max(i0, mi - hi), min(i1, mi + hi), max(j0, mj - hj), min(j1, mj + hj)
        mid = reach.center()
        cells = [(i, j, *at(i, j)) for j in range(j0, j1 + 1) for i in range(i0, i1 + 1)]
    else:
        columns, rows = max(1, min(int(round(columns)), MAX_COPIES)), max(1, min(int(round(rows)), MAX_COPIES))
        rows = max(1, min(rows, MAX_COPIES // columns))
        ox, oy = (columns - 1) / 2 * sx, (rows - 1) / 2 * sy
        mid = QPointF(0, 0)
        cells = [(i, j, x - ox, y - oy) for j in range(rows) for i in range(columns) for x, y in [at(i, j)]]
    b = box.center()
    ink = box.adjusted(*(s * max([l.width for l in layers if l.stroke] + [0.0]) for s in (-1, -1, 1, 1)))      # (with the strokes)
    placed, cutter = [], None if area is None else pathops.Cutter(area if finite(area) else QPainterPath())
    for i, j, x, y in cells:
        odd = (i % 2, j % 2)
        fx, fy = (-1 if odd[0] and "x" in flip else 1), (-1 if odd[1] and "y" in flip else 1)
        if layout == "triangle" and (i + j) % 2:
            fy = -fy
        tf = QTransform().translate(x, y).rotate(turn * (i + j)).scale(fx * k, fy * k).translate(-b.x(), -b.y()) * grid
        where = 1
        if area is not None:
            seen = tf.mapRect(ink)
            if not around.intersects(seen):
                continue
            where = 2 if area.contains(seen) else 1 if area.intersects(seen) else 0
            if not where or where == 1 and edge == "whole" and not _all_in(cutter, layers, tf):
                continue
        placed.append(((x - mid.x()) ** 2 + (y - mid.y()) ** 2, tf, where))
    most = max(1, MAX_COPIES // len(layers))
    if len(placed) > most:
        near = sorted(p[0] for p in placed)[most - 1]
        placed = [p for p in placed if p[0] <= near][:most]
    out = []
    for _d, tf, where in placed:
        for lay in layers:
            now = lay.mapped(tf)
            if area is None or where == 2 or edge == "whole":
                out.append(now)
            elif edge == "touch":
                if any(not _none(cutter.cut("intersect", p)) for p in _inks(now)):
                    out.append(now)
            else:
                out += clipped(now, area, cutter)
    return out


def _none(path):
    """Whether an area is too small to see."""
    r = path.boundingRect()
    return path.isEmpty() or r.width() < 1e-3 or r.height() < 1e-3


def _inks(lay):
    """The areas a layer paints: its fill's, its stroke's."""
    return ([lay.path] if lay.fill else []) + ([stroke_area(lay)] if lay.stroke and lay.width > 0 else [])


def _all_in(cutter, layers, tf):
    return all(_none(cutter.cut("subtract", p)) for lay in layers for p in _inks(lay.mapped(tf)))


def clipped(lay, area, cutter):
    """[Layer] what of layer lay is inside `area` (a QPainterPath; cutter: its pathops.Cutter): the fill cut along it, the stroke as an area of its own cut the same
    (so no stroke runs along the cut); of a layer of points (沿路徑取點) the points inside, their dots whole."""
    if lay.points:
        kept = [p for p, pt in zip(point_pieces([lay]), lay.points) if area.contains(QPointF(pt[0], pt[1]))]
        if not kept:
            return []
        out = lay.styled(_joined([p.path for p in kept], lay.path.fillRule()))
        out.points = [p.points[0] for p in kept]
        return [out]
    out = []
    for path, paint in ([(lay.path, lay.fill)] if lay.fill else []) + ([(stroke_area(lay), lay.stroke)] if lay.stroke and lay.width > 0 else []):
        cut = cutter.cut("intersect", path)
        if not _none(cut):
            out.append(_like(lay, Layer(cut, paint, None, 0.0, anchor=lay.anchor)))
    return out
