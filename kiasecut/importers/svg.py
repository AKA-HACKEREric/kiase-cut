"""展開 SVG: a clip that shows an SVG file becomes a group of what is in it, looking the same - each shape a 路徑 clip whose points the
pen can edit, the document's own groups groups in it.

read(text, place) goes through the document and gives a tree of items, bottom first, in canvas px (place: the document's units to
canvas px); expand() puts them in a clip's place. How each thing arrives:

  path, rect, circle, ellipse, line, polyline, polygon   a 路徑: fill and stroke colours, linear and radial gradients, dashes, corners.
                     A line with round or square ends, or stretched one way, is the outline of that line, filled (a 路徑 has flat
                     ends only); a fill whose overlaps are not holes (nonzero), where that shows, is one outline
  g, a, use, symbol  a group, when there is more than one thing in it; its opacity and blend mode are the group's
  clip-path, and a mask that is one white shape   the group's mask (left out where it cuts nothing: many programs clip to the frame)
  <style>            its rules, as far as a selector is made of names, classes, ids, "a b" and "a > b"
  all else           (words, pictures, patterns, filters, soft masks, markers...) stays an SVG picture, that part alone, in its place

What cannot be seen (display: none, an empty path) is left out."""
import copy
import hashlib
import math
import os
import re
import xml.etree.ElementTree as ET

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QPainterPath, QPainterPathStroker, QTransform

from .. import assets, components, edit, library, project, render, svgimage, vector
from ..i18n import tr

MAX_SHAPES = 2000                 # (more would not be edited one by one, and each is a layer)
MAX_PARTS, MAX_NODES = 200, 5000  # what one 路徑 holds (assets._paths)
NS = "http://www.w3.org/2000/svg"
XLINK = "{http://www.w3.org/1999/xlink}href"
LABEL = "{http://www.inkscape.org/namespaces/inkscape}label"
SHAPES = ("path", "rect", "circle", "ellipse", "line", "polyline", "polygon")
UNSEEN = ("defs", "clipPath", "mask", "symbol", "marker", "linearGradient", "radialGradient", "pattern", "style", "title", "desc",
          "metadata", "filter", "script", "namedview")
INHERITED = {"fill": "black", "fill-opacity": "1", "fill-rule": "nonzero", "stroke": "none", "stroke-opacity": "1", "stroke-width": "1",
             "stroke-linecap": "butt", "stroke-linejoin": "miter", "stroke-miterlimit": "4", "stroke-dasharray": "none", "stroke-dashoffset": "0",
             "color": "black", "visibility": "visible", "clip-rule": "nonzero", "paint-order": "normal",
             "marker-start": "none", "marker-mid": "none", "marker-end": "none", "marker": "none"}
OWN = ("opacity", "clip-path", "mask", "filter", "display", "mix-blend-mode", "stop-color", "stop-opacity")
BLENDS = {"multiply": "multiply", "screen": "screen", "overlay": "overlay", "darken": "darken", "lighten": "lighten",
          "color-dodge": "color_dodge", "color-burn": "color_burn", "hard-light": "hard_light", "soft-light": "soft_light",
          "difference": "difference", "exclusion": "exclusion", "plus-lighter": "add"}
UNITS = {"": 1.0, "px": 1.0, "pt": 4 / 3, "pc": 16.0, "mm": 96 / 25.4, "cm": 96 / 2.54, "in": 96.0, "em": 16.0, "rem": 16.0, "ex": 8.0}
_LENGTH = re.compile(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([a-z%]*)")


class Keep(Exception):
    """An element that has to stay a picture: str() says why."""


class Item:
    """One thing of the document. kind "shape": path, fill, stroke (a colour (r, g, b, a), a Gradient or None), width, join, align,
    dash (length, gap, offset, cap) or None; "group": items; "picture": text (an SVG document), rect. All: name, opacity, blend; a group's
    cut: the outline it is cut to (a QPainterPath) or None."""

    def __init__(self, kind, name="", **kw):
        self.kind, self.name, self.opacity, self.blend, self.cut = kind, name, 1.0, None, None
        self.__dict__.update(kw)

    def bounds(self):
        if self.kind == "picture":
            return self.rect
        if self.kind == "shape":
            r = self.width / 2 if self.stroke else 0.0
            return self.path.boundingRect().adjusted(-r, -r, r, r)
        out = _united(i.bounds() for i in self.items)
        return out.intersected(self.cut.boundingRect()) if self.cut is not None else out


class Gradient:
    """gtype "linear" | "radial", its points (from, to, side: assets._geo's, in canvas px), stops [(0 - 1, (r, g, b, a))]."""

    def __init__(self, gtype, points, stops):
        self.gtype, self.points, self.stops = gtype, points, stops


def _united(rects):
    out = None
    for r in rects:
        out = QRectF(r) if out is None else QRectF(QPointF(min(out.left(), r.left()), min(out.top(), r.top())),
                                                   QPointF(max(out.right(), r.right()), max(out.bottom(), r.bottom())))
    return out if out is not None else QRectF()


def _tag(el):
    return el.tag.rpartition("}")[2] if isinstance(el.tag, str) else ""


def _number(v, whole=0.0, default=0.0):
    """A length in px; whole: what 100 % of it is."""
    m = _LENGTH.match(str(v)) if v is not None else None
    if not m:
        return default
    n, unit = float(m.group(1)), m.group(2)
    return n / 100 * whole if unit == "%" else n * UNITS.get(unit, 1.0)


def _fraction(v, default):
    """An opacity or an offset: 0 - 1."""
    return min(1.0, max(0.0, _number(v, 1.0, default)))


# -- <style> --------------------------------------------------------------------------------------------------------------
def _rules(root):
    """[(specificity, place, [selector parts, the last one the element's own], {property: value})] of the style sheets."""
    out = []
    for el in root.iter():
        if _tag(el) != "style":
            continue
        text = re.sub(r"/\*.*?\*/", "", "".join(el.itertext()), flags=re.S)
        text = re.sub(r"@[^{};]*;", "", text)
        text = re.sub(r"@[^{}]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}", "", text)        # (@media, @font-face: not looked at)
        for heads, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
            props = _declared(body)
            for head in heads.split(","):
                parts = re.findall(r">|[^\s>]+", head.strip())
                if parts and all(p == ">" or re.fullmatch(r"(?:\*|[\w-]+)?(?:[.#][\w-]+)*", p) for p in parts):
                    ids, classes = head.count("#"), head.count(".")
                    names = sum(1 for p in parts if re.match(r"[A-Za-z]", p))
                    out.append(((ids, classes, names), len(out), parts, props))
    return sorted(out, key=lambda r: r[:2])


def _declared(text):
    out = {}
    for part in (text or "").split(";"):
        k, _, v = part.partition(":")
        if v.strip():
            out[k.strip()] = re.sub(r"\s*!important\s*$", "", v.strip())
    return out


def _fits(el, part):
    name = re.match(r"\*|[\w-]+", part)
    if name and name.group() not in ("*", _tag(el)):
        return False
    classes = (el.attrib.get("class") or "").split()
    return all(c in classes for c in re.findall(r"\.([\w-]+)", part)) and all(i == el.attrib.get("id") for i in re.findall(r"#([\w-]+)", part))


def _selected(chain, parts):
    """Whether the element at the end of chain (its ancestors first) is one the selector means."""
    if not _fits(chain[-1], parts[-1]):
        return False
    rest = parts[:-1]
    if not rest:
        return True
    if rest[-1] == ">":
        return len(chain) > 1 and len(rest) > 1 and _selected(chain[:-1], rest[:-1])
    return any(_selected(chain[:i], rest) for i in range(len(chain) - 1, 0, -1))


# -- the document -----------------------------------------------------------------------------------------------------------
class Reader:
    def __init__(self, text, box, folder=None):
        """text: the document; box: what of its own coordinates shows (svgimage.view_box); folder: where the file is (a picture
        beside it is found there). place: a QTransform from its units (its viewBox's) to canvas px, to be set before items()."""
        self.root = ET.fromstring(text)
        self.folder = folder
        self.box = QRectF(box)
        self.place = QTransform()
        self.ids = {el.attrib["id"]: el for el in self.root.iter() if "id" in el.attrib}
        self.rules = _rules(self.root)
        self.kept = []                 # [(name, why)] of the pictures
        self.count = 0

    def items(self):
        out = self.children(self.root, [self.root], self.place, self.style([self.root], dict(INHERITED)))
        self.join(out)
        if len(out) == 1 and out[0].kind == "group" and out[0].cut is None and out[0].opacity >= 1 and not out[0].blend:
            out = out[0].items         # (one group round everything: the clip's own group is that)
        return out

    def style(self, chain, inherited):
        """What holds for the last element of chain: the inherited properties, its attributes, the style sheets' rules, its style=."""
        el = chain[-1]
        s = {k: v for k, v in inherited.items() if k in INHERITED}
        own = {k: v.strip() for k, v in el.attrib.items() if k in INHERITED or k in OWN}
        for _spec, _n, parts, props in self.rules:
            if _selected(chain, parts):
                own.update(props)
        own.update(_declared(el.attrib.get("style")))
        for k, v in own.items():
            if v == "inherit":
                v = inherited.get(k, INHERITED.get(k, ""))
            if k in INHERITED or k in OWN:
                s[k] = v
        if s.get("color") == "currentColor":
            s["color"] = inherited.get("color", "black")
        return s

    def children(self, el, chain, tf, s, depth=0):
        out = []
        for child in el:
            out += self.element(child, chain + [child], tf, s, depth)
        return out

    def element(self, el, chain, tf, inherited, depth=0):
        """The items of element el (0 or 1, or a group's own when nothing of the group is needed)."""
        tag = _tag(el)
        if not tag or tag in UNSEEN or depth > 60 or (el.tag.startswith("{") and not el.tag.startswith("{" + NS)):
            return []
        s = self.style(chain, inherited)
        if s.get("display") == "none":
            return []
        name = self.name(el)
        opacity = _fraction(s.get("opacity"), 1.0)
        if opacity <= 0:
            return []
        start = len(self.kept), self.count
        own = vector._transform(el.attrib.get("transform")) * tf
        try:
            if s.get("filter", "none") not in ("", "none"):
                raise Keep(tr("濾鏡"))
            blend = s.get("mix-blend-mode", "normal")
            if blend not in BLENDS and blend != "normal":
                raise Keep(tr("混合模式"))
            if tag in SHAPES:
                items = self.shape(el, tag, own, s) if s.get("visibility", "visible") == "visible" else []
            elif tag in ("g", "a", "switch"):
                items = self.children(el, chain, own, s, depth + 1)[:1 if tag == "switch" else None]
            elif tag == "use":
                items = self.use(el, chain, own, s, depth)
            elif tag in ("text", "image", "foreignObject"):
                if s.get("visibility", "visible") != "visible":
                    return []
                raise Keep(tr("文字") if tag == "text" else tr("圖片"))
            else:
                return []                                     # (a nested <svg>, an animation: KiaseCut's SVG pictures do not show them)
            if not items:
                return []
            if tag not in SHAPES:
                self.join(items)
            cut = self.cut(el, s, own, items)
        except Keep as why:
            del self.kept[start[0]:]
            self.count = start[1]
            got = self.picture(chain, name, str(why))
            if got:
                got.blend = BLENDS.get(s.get("mix-blend-mode"))
            return [got] if got else []
        if cut is None and len(items) == 1 and (blend == "normal" or items[0].blend is None):
            items[0].opacity *= opacity
            items[0].blend = BLENDS.get(blend, items[0].blend)
            items[0].name = items[0].name or name
            return items
        g = Item("group", name, items=items)
        g.opacity, g.blend, g.cut = opacity, BLENDS.get(blend), cut
        return [g]

    def name(self, el):
        title = next((c.text.strip() for c in el if _tag(c) == "title" and (c.text or "").strip()), "")
        return (el.attrib.get(LABEL) or title or el.attrib.get("id") or "").strip()[:80]

    def target(self, ref):
        """The element a href or url(#...) names, or None."""
        m = re.search(r"#([^)\"']+)", ref or "")
        return self.ids.get(m.group(1).strip()) if m else None

    def use(self, el, chain, tf, s, depth):
        what = self.target(el.attrib.get("href") or el.attrib.get(XLINK))
        if what is None or what in chain:
            return []
        view = self.box
        at = QTransform().translate(_number(el.attrib.get("x"), view.width()), _number(el.attrib.get("y"), view.height())) * tf
        if _tag(what) != "symbol":
            return self.element(what, chain + [what], at, s, depth + 1)
        at = self.symbol_place(el, what) * at
        return self.children(what, chain + [what], at, self.style(chain + [what], s), depth + 1)

    def symbol_place(self, use, symbol):
        """Where the viewBox of symbol goes for the <use> that shows it (from the use's x, y)."""
        vb = [float(x) for x in vector._NUM.findall(symbol.attrib.get("viewBox") or "")]
        if len(vb) != 4 or vb[2] <= 0 or vb[3] <= 0:
            return QTransform()
        w = _number(use.attrib.get("width") or symbol.attrib.get("width"), self.box.width(), self.box.width())
        h = _number(use.attrib.get("height") or symbol.attrib.get("height"), self.box.height(), self.box.height())
        k = min(w / vb[2], h / vb[3])
        return QTransform().translate((w - vb[2] * k) / 2, (h - vb[3] * k) / 2).scale(k, k).translate(-vb[0], -vb[1])

    # -- shapes --------------------------------------------------------------------------------------------------------------
    def outline(self, el, tag, rule):
        """The QPainterPath of a shape element, in its own units."""
        W, H = self.box.width(), self.box.height()
        n = lambda k, whole: _number(el.attrib.get(k), whole)
        path = QPainterPath()
        path.setFillRule(rule)
        if tag == "path":
            return vector.parse_d(el.attrib.get("d", ""), rule)
        if tag == "rect":
            x, y, w, h = n("x", W), n("y", H), n("width", W), n("height", H)
            rx, ry = el.attrib.get("rx"), el.attrib.get("ry")
            rx, ry = _number(ry if rx in (None, "auto") else rx, W), _number(rx if ry in (None, "auto") else ry, H)
            if w > 0 and h > 0:
                if rx > 0 and ry > 0:
                    path.addRoundedRect(QRectF(x, y, w, h), min(rx, w / 2), min(ry, h / 2))
                else:
                    path.addRect(QRectF(x, y, w, h))
        elif tag in ("circle", "ellipse"):
            rx = n("r", math.hypot(W, H) / math.sqrt(2)) if tag == "circle" else n("rx", W)
            ry = rx if tag == "circle" else n("ry", H)
            if rx > 0 and ry > 0:
                path.addEllipse(QPointF(n("cx", W), n("cy", H)), rx, ry)
        else:
            if tag == "line":
                pts = [(n("x1", W), n("y1", H)), (n("x2", W), n("y2", H))]
            else:
                v = [float(x) for x in vector._NUM.findall(el.attrib.get("points", ""))]
                pts = list(zip(v[0::2], v[1::2]))
            for i, p in enumerate(pts):
                (path.lineTo if i else path.moveTo)(*p)
            if tag == "polygon" and pts:
                path.closeSubpath()
        return path

    def shape(self, el, tag, tf, s):
        """The items of a shape element: one, or its fill and its stroke apart."""
        rule = Qt.OddEvenFill if s["fill-rule"] == "evenodd" else Qt.WindingFill
        own = self.outline(el, tag, rule)
        if own.isEmpty() or not vector.finite(own) or abs(tf.determinant()) < 1e-12:
            return []
        if any(s[k] not in ("none", "") for k in ("marker-start", "marker-mid", "marker-end", "marker")):
            raise Keep(tr("端點記號"))
        flat = own.boundingRect()
        fill = self.paint(s, "fill", own, tf) if flat.width() > 0 and flat.height() > 0 else None       # (a straight line has no inside)
        width = _number(s["stroke-width"], math.hypot(self.box.width(), self.box.height()) / math.sqrt(2), 1.0)
        stroke = self.paint(s, "stroke", own, tf) if width > 0 else None
        path = tf.map(own)
        path.setFillRule(rule)
        k = math.sqrt(abs(tf.determinant()))
        join = s["stroke-linejoin"] if s["stroke-linejoin"] in ("round", "bevel") else "miter"
        out = []
        body = _holes_shown(path) if fill else path            # (a 路徑's overlaps are always holes)
        line = None
        if stroke:
            dash = self.dash(s, k)
            a, b = math.hypot(tf.m11(), tf.m12()), math.hypot(tf.m21(), tf.m22())
            even = abs(a - b) <= 0.01 * max(a, b) and abs(tf.m11() * tf.m21() + tf.m12() * tf.m22()) <= 0.01 * a * b
            cap = s["stroke-linecap"]
            if (cap in ("round", "square") and not dash and _has_ends(own)) or not even:
                if dash:
                    raise Keep(tr("虛線"))
                fine = 4 * k                                    # (worked out larger than it shows: Qt makes curves of lines for it, as fine as its units)
                pen = QPainterPathStroker()
                pen.setWidth(width * fine)
                pen.setCapStyle({"round": Qt.RoundCap, "square": Qt.SquareCap}.get(cap, Qt.FlatCap))
                pen.setJoinStyle({"round": Qt.RoundJoin, "bevel": Qt.BevelJoin}.get(join, Qt.SvgMiterJoin))
                pen.setMiterLimit(_number(s["stroke-miterlimit"], 1.0, 4.0))
                ring = pen.createStroke(QTransform.fromScale(fine, fine).map(own))
                ring.setFillRule(Qt.WindingFill)
                line = Item("shape", path=(QTransform.fromScale(1 / fine, 1 / fine) * tf).map(ring.simplified()), fill=stroke, stroke=None, width=0.0, join="miter", align="center", dash=None)
            else:
                line = Item("shape", path=path, fill=None, stroke=stroke, width=width * k, join=join, align="center", dash=dash)
        if fill:
            out.append(Item("shape", path=body, fill=fill, stroke=None, width=0.0, join=join, align="center", dash=None))
        if line is not None:
            if out and line.stroke and _alike(body, path) and s["paint-order"].split()[0] != "stroke":
                line.fill = fill                               # (one 路徑 with both)
                out = [line]
            else:
                out.insert(0 if s["paint-order"].split()[0] == "stroke" else len(out), line)
        self.count += len(out)
        for i in out:
            _fits_a_path(i.path)
        return out

    def dash(self, s, k):
        """(length, gap, offset, cap) of the dashes as a 路徑 has them, or None: a solid line."""
        v = [_number(x) for x in re.split(r"[\s,]+", s["stroke-dasharray"].strip()) if x] if s["stroke-dasharray"] not in ("none", "") else []
        if not v or sum(v) <= 0:
            return None
        if len(v) == 1:
            v = v * 2
        width = _number(s["stroke-width"], 1.0, 1.0)
        if len(v) != 2 or v[1] <= 0:
            raise Keep(tr("虛線"))
        cap = s["stroke-linecap"]
        more = width if cap in ("round", "square") else 0.0     # (what is seen: the caps count in a mark's length)
        if v[1] - more <= 0:
            raise Keep(tr("虛線"))
        return (v[0] + more) * k, (v[1] - more) * k, -_number(s["stroke-dashoffset"]) * k, "round" if cap == "round" else "butt"

    def paint(self, s, key, path, tf):
        """The fill or stroke of a shape: a colour, a Gradient, or None."""
        text = s[key].strip()
        alpha = _fraction(s[key + "-opacity"], 1.0)
        m = re.match(r"url\(\s*['\"]?#([^)'\"]+)['\"]?\s*\)\s*(.*)", text)
        if m:
            what = self.ids.get(m.group(1).strip())
            if what is not None:
                return self.gradient(what, path, tf, alpha, key)
            text = m.group(2) or "none"
        c = vector.parse_colour(s["color"] if text == "currentColor" else text, (0.0, 0.0, 0.0, 1.0))
        return tuple(c[:3]) + (c[3] * alpha,) if c and c[3] * alpha > 0 else None

    def gradient(self, el, path, tf, alpha, key):
        tag = _tag(el)
        if tag not in ("linearGradient", "radialGradient"):
            raise Keep(tr("圖樣填充"))
        chain, seen = [el], {id(el)}                            # (what it takes from the one it names)
        while True:
            up = self.target(chain[-1].attrib.get("href") or chain[-1].attrib.get(XLINK))
            if up is None or id(up) in seen:
                break
            chain.append(up)
            seen.add(id(up))
        get = lambda k, d=None: next((g.attrib[k] for g in chain if k in g.attrib), d)
        stops = []
        for g in chain:
            for x in g:
                if _tag(x) == "stop":
                    s = self.style([g, x], dict(INHERITED))
                    text = s.get("stop-color", "black")
                    c = vector.parse_colour(s["color"] if text == "currentColor" else text, (0.0, 0.0, 0.0, 1.0)) or (0.0, 0.0, 0.0, 0.0)
                    at = max(_fraction(x.attrib.get("offset"), 0.0), stops[-1][0] if stops else 0.0)
                    stops.append((at, tuple(c[:3]) + (c[3] * _fraction(s.get("stop-opacity"), 1.0) * alpha,)))
            if stops:
                break
        if not stops:
            return None
        if len(stops) == 1:
            return stops[0][1]
        if get("spreadMethod", "pad") != "pad":
            raise Keep(tr("重複的漸變"))
        boxed = get("gradientUnits", "objectBoundingBox") != "userSpaceOnUse"
        W, H = (1.0, 1.0) if boxed else (self.box.width(), self.box.height())
        m = vector._transform(get("gradientTransform"))
        if boxed:
            b = path.boundingRect()
            if b.width() <= 0 or b.height() <= 0:
                return None if key == "fill" else stops[-1][1]
            m = m * QTransform(b.width(), 0, 0, b.height(), b.x(), b.y())
        m = m * tf
        back, ok = m.inverted()
        if not ok:
            return stops[-1][1]
        if tag == "linearGradient":
            x1, y1, x2, y2 = (_number(get(k, d), whole) for k, d, whole in (("x1", "0%", W), ("y1", "0%", H), ("x2", "100%", W), ("y2", "0%", H)))
            dx, dy = x2 - x1, y2 - y1
            if dx * dx + dy * dy < 1e-18:
                return stops[-1][1]
            # (its colours change along a direction, which a slanting transform does not carry as it carries points)
            nx, ny = dx / (dx * dx + dy * dy), dy / (dx * dx + dy * dy)
            gx, gy = back.m11() * nx + back.m12() * ny, back.m21() * nx + back.m22() * ny
            a, n = m.map(QPointF(x1, y1)), gx * gx + gy * gy
            to = QPointF(a.x() + gx / n, a.y() + gy / n)
            return Gradient("linear", (a, to, QPointF(a.x() - (to.y() - a.y()), a.y() + (to.x() - a.x()))), stops)
        D = math.hypot(W, H) / math.sqrt(2)
        cx, cy, r = _number(get("cx", "50%"), W), _number(get("cy", "50%"), H), _number(get("r", "50%"), D)
        fx, fy = _number(get("fx"), W, cx), _number(get("fy"), H, cy)
        if r <= 0:
            return stops[-1][1]
        if math.hypot(fx - cx, fy - cy) > 0.02 * r or _number(get("fr"), D) > 0.02 * r:
            raise Keep(tr("偏心的放射漸變"))
        return Gradient("radial", tuple(m.map(QPointF(*p)) for p in ((cx, cy), (cx + r, cy), (cx, cy + r))), stops)

    # -- what cuts ------------------------------------------------------------------------------------------------------------
    def cut(self, el, s, tf, items):
        """The outline (canvas px) el's items are cut to by its clip-path and mask, or None when nothing of them is cut off."""
        out = None
        for key in ("clip-path", "mask"):
            ref = s.get(key, "none")
            what = self.target(ref) if ref not in ("", "none") else None
            if what is None:
                if ref not in ("", "none") and "#" not in ref:
                    raise Keep(tr("裁切"))                       # (inset(), circle()...)
                continue
            side = self.side(what, items, el.attrib.get("d")) if key == "mask" else None
            if side:
                items[0].align, items[0].width = side, items[0].width / 2
                continue
            path = self.area(what, key, tf, items)
            ink = _united(i.bounds() for i in items)
            if _is_box(path) and path.boundingRect().adjusted(-0.5, -0.5, 0.5, 0.5).contains(ink):
                continue
            out = path if out is None else vector.combine_paths("intersect", [out, path])
        return out

    def area(self, what, key, tf, items):
        """The union of the shapes of clipPath / mask what, in canvas px."""
        units = what.attrib.get("clipPathUnits" if key == "clip-path" else "maskContentUnits", "userSpaceOnUse")
        m = tf
        if units == "objectBoundingBox":
            raise Keep(tr("裁切"))
        s = self.style([what], dict(INHERITED))
        if any(s.get(k, "none") not in ("", "none") for k in ("clip-path", "mask", "filter")):
            raise Keep(tr("裁切"))
        if key == "clip-path":
            m = vector._transform(what.attrib.get("transform")) * m
        paths = []

        def walk(el, chain, m, s):
            for child in el:
                tag = _tag(child)
                if tag in UNSEEN:
                    continue
                cs = self.style(chain + [child], s)
                if cs.get("display") == "none":
                    continue
                cm = vector._transform(child.attrib.get("transform")) * m
                plain = _fraction(cs.get("opacity"), 1.0) >= 1 and not any(cs.get(k, "none") not in ("", "none") for k in ("clip-path", "mask", "filter"))
                if tag == "g" and plain and key == "mask":
                    walk(child, chain + [child], cm, cs)
                    continue
                if tag == "use" and plain and self.target(child.attrib.get("href") or child.attrib.get(XLINK)) is not None:
                    got = self.target(child.attrib.get("href") or child.attrib.get(XLINK))
                    at = QTransform().translate(_number(child.attrib.get("x")), _number(child.attrib.get("y"))) * cm
                    tag, child, cs = _tag(got), got, self.style(chain + [got], cs)
                    cm = vector._transform(got.attrib.get("transform")) * at
                if tag not in SHAPES or not plain:
                    raise Keep(tr("遮罩") if key == "mask" else tr("裁切"))
                rule = Qt.OddEvenFill if cs["clip-rule" if key == "clip-path" else "fill-rule"] == "evenodd" else Qt.WindingFill
                own = self.outline(child, tag, rule)
                if key == "mask":                              # (white is what shows)
                    c = self.paint(cs, "fill", own, cm)
                    if not isinstance(c, tuple) or min(c) < 0.999 or cs["stroke"] not in ("none", ""):
                        raise Keep(tr("遮罩"))
                p = cm.map(own)
                p.setFillRule(rule)
                paths.append(_holes_shown(p))
        walk(what, [what], m, s)
        return vector.combine_paths("union", paths) if len(paths) != 1 else paths[0]

    def side(self, what, items, me):
        """"inside" / "outside" when mask what only keeps that side of the stroke it is on (how KiaseCut's own shapes are written: a line
        twice as wide, half of it masked off by the shape), else None."""
        if len(items) != 1 or items[0].kind != "shape" or items[0].fill or not items[0].stroke or items[0].dash:
            return None
        kids = [c for c in what if _tag(c) not in UNSEEN]
        d = [c for c in kids if _tag(c) == "path"]
        white = lambda c: (c.attrib.get("fill") or "").lower() in ("#fff", "#ffffff", "white")
        black = lambda c: (c.attrib.get("fill") or "").lower() in ("#000", "#000000", "black")
        if not me or len(d) != 1 or d[0].attrib.get("d") != me:
            return None
        if len(kids) == 1 and white(d[0]):
            return "inside"
        if len(kids) == 2 and _tag(kids[0]) == "rect" and white(kids[0]) and black(d[0]):
            return "outside"
        return None

    @staticmethod
    def join(items):
        """A shape's fill and, right after it, its stroke, written apart (as KiaseCut writes them): one 路徑 again. In place."""
        i = 0
        while i + 1 < len(items):
            a, b = items[i], items[i + 1]
            if a.kind == b.kind == "shape" and a.fill and not a.stroke and b.stroke and not b.fill and a.opacity == b.opacity == 1 \
                    and not a.blend and not b.blend and (not a.name or not b.name) and _alike(a.path, b.path):
                b.fill, b.name, b.path = a.fill, a.name or b.name, a.path
                del items[i]
            else:
                i += 1

    # -- what stays a picture -----------------------------------------------------------------------------------------------------
    def picture(self, chain, name, why):
        """Element chain[-1] alone as an SVG document of its own, cut to what it draws; None when it draws nothing."""
        ET.register_namespace("", NS)
        ET.register_namespace("xlink", XLINK[1:].partition("}")[0])
        on, wanted = {id(e) for e in chain}, chain[-1]
        needed = set()                                          # (ids that what is kept names)

        def names(el):
            for x in el.iter():
                for v in list(x.attrib.values()):
                    for ref in re.findall(r"url\(\s*['\"]?#([^)'\"]+)", str(v)):
                        needed.add(ref.strip())
                ref = x.attrib.get("href") or x.attrib.get(XLINK) or ""
                if ref.startswith("#"):
                    needed.add(ref[1:])
        size = -1
        names(wanted)
        for e in chain:
            needed.update(r.strip() for v in e.attrib.values() for r in re.findall(r"url\(\s*['\"]?#([^)'\"]+)", str(v)))
        while size != len(needed):
            size = len(needed)
            for ref in list(needed):
                if ref in self.ids:
                    names(self.ids[ref])

        def copied(el):
            """el with only the way to the wanted element, the definitions, the style sheets and what is named."""
            if el is wanted:
                return copy.deepcopy(el)
            out = ET.Element(el.tag, self.passed_on(el))
            out.text = el.text
            for child in el:
                tag = _tag(child)
                if id(child) in on:
                    out.append(copied(child))
                elif tag in UNSEEN:
                    out.append(copy.deepcopy(child))
                elif any(x.attrib.get("id") in needed for x in child.iter()):
                    hidden = ET.SubElement(out, f"{{{NS}}}defs")
                    hidden.append(copy.deepcopy(child))
            return out
        doc = self.flat(chain) if _through_use(chain) else copied(self.root)
        for x in doc.iter():
            self.carry_picture(x)
        box = QRectF(self.box)
        k = 512 / max(box.width(), box.height(), 1e-9)
        doc.attrib.update(viewBox=_view(box), width=f"{box.width() * k:.4f}", height=f"{box.height() * k:.4f}")
        doc.attrib.pop("preserveAspectRatio", None)
        img = svgimage.raster_text(ET.tostring(doc, encoding="unicode"), round(box.width() * k), round(box.height() * k))
        from ..svgout import ink_box
        ink = ink_box(img)
        if ink is None:
            return None
        kx, ky = box.width() / img.width(), box.height() / img.height()
        part = QRectF(box.x() + (ink[0] - 2) * kx, box.y() + (ink[1] - 2) * ky, (ink[2] + 4) * kx, (ink[3] + 4) * ky)
        part = part.intersected(box)                            # (what is past the document's frame was not shown)
        big = 1024 / max(part.width(), part.height())
        w, h = max(1, math.ceil(part.width() * big)), max(1, math.ceil(part.height() * big))
        part = QRectF(part.x(), part.y(), w / big, h / big)     # (whole px: a file's size is)
        doc.attrib.update(viewBox=_view(part), width=str(w), height=str(h))
        self.kept.append((name or why, why))
        return Item("picture", name or why, text=ET.tostring(doc, encoding="unicode"), rect=self.place.mapRect(part), size=(w, h))

    @staticmethod
    def passed_on(el):
        """The attributes of a group round a picture: not what works on the group as a whole (the group's own clip does that)."""
        a = {k: v for k, v in el.attrib.items() if k not in OWN}
        if "style" in a:
            a["style"] = ";".join(f"{k}:{v}" for k, v in _declared(a["style"]).items() if k not in OWN)
        return a

    def flat(self, chain):
        """The document of an element reached through a <use>: the way to it as groups of their own."""
        from ..svgout import matrix
        top = ET.Element(self.root.tag, self.passed_on(self.root))
        for child in self.root:
            if _tag(child) in UNSEEN:
                top.append(copy.deepcopy(child))
        at = top
        for before, e in zip(chain, chain[1:]):
            if _tag(e) == "use":
                x, y = _number(e.attrib.get("x"), self.box.width()), _number(e.attrib.get("y"), self.box.height())
                a = {k: v for k, v in self.passed_on(e).items() if k not in ("x", "y", "width", "height", "href", XLINK, "id")}
                a["transform"] = f"{a.get('transform', '')} translate({x} {y})".strip()
                at = ET.SubElement(at, f"{{{NS}}}g", a)
            elif e is chain[-1]:
                at.append(copy.deepcopy(e))
            elif _tag(e) == "symbol":
                at = ET.SubElement(at, f"{{{NS}}}g", {"transform": matrix(self.symbol_place(before, e))})
            else:
                at = ET.SubElement(at, e.tag, {k: v for k, v in self.passed_on(e).items() if k != "id"})
        return top

    def carry_picture(self, el):
        """A picture file named beside the document: its bytes in the document (it is kept somewhere else)."""
        if _tag(el) != "image":
            return
        for key in ("href", XLINK):
            ref = el.attrib.get(key)
            if not ref or ref.startswith(("data:", "#", "http:", "https:")) or not self.folder:
                continue
            from urllib.parse import unquote
            path = os.path.join(self.folder, unquote(re.sub(r"^file:/{2,3}", "", ref)))
            kind = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif", ".webp": "webp", ".svg": "svg+xml"}.get(os.path.splitext(path)[1].lower())
            if kind and os.path.isfile(path):
                import base64
                with open(path, "rb") as fh:
                    el.attrib[key] = f"data:image/{kind};base64," + base64.b64encode(fh.read()).decode("ascii")


def _alike(a, b):
    a, b = QPainterPath(a), QPainterPath(b)
    a.setFillRule(Qt.OddEvenFill)
    b.setFillRule(Qt.OddEvenFill)
    return a == b


def _through_use(chain):
    return any(_tag(e) == "use" for e in chain[:-1])


def _view(r):
    return f"{r.x():.6f} {r.y():.6f} {r.width():.6f} {r.height():.6f}"


def _is_box(path):
    """Whether path is an upright rectangle."""
    r = path.boundingRect()
    pts = [path.elementAt(i) for i in range(path.elementCount())]
    e = 1e-3 * max(r.width(), r.height(), 1.0)
    return 4 <= len(pts) <= 5 and not path.isEmpty() and all(p.type in (QPainterPath.MoveToElement, QPainterPath.LineToElement) for p in pts) and \
        all(min(abs(p.x - r.left()), abs(p.x - r.right())) < e and min(abs(p.y - r.top()), abs(p.y - r.bottom())) < e for p in pts) and \
        len({(abs(p.x - r.left()) < e, abs(p.y - r.top()) < e) for p in pts}) == 4


def _has_ends(path):
    """Whether any outline of path is open (or a dot): its ends show the line's caps."""
    first = last = None
    n = path.elementCount()
    for i in range(n + 1):
        e = path.elementAt(i) if i < n else None
        if e is None or e.type == QPainterPath.MoveToElement:
            if first is not None and math.hypot(first.x - last.x, first.y - last.y) > 1e-9 * max(1.0, abs(first.x), abs(first.y)):
                return True
            first = e
        last = e
    return False


def _holes_shown(path):
    """path (canvas px) as an even-odd one that covers the same: itself when it does so already, else the outline of what its nonzero rule fills."""
    if path.fillRule() == Qt.OddEvenFill:
        return path
    r = path.boundingRect()
    k = 160 / max(r.width(), r.height(), 1e-9)
    shots = []
    for rule in (Qt.WindingFill, Qt.OddEvenFill):
        im = QImage(max(1, math.ceil(r.width() * k)), max(1, math.ceil(r.height() * k)), QImage.Format_ARGB32_Premultiplied)
        im.fill(Qt.transparent)
        p = QPainter(im)
        p.scale(k, k)
        p.translate(-r.topLeft())
        q = QPainterPath(path)
        q.setFillRule(rule)
        p.fillPath(q, Qt.white)
        p.end()
        shots.append(render.image_to_array(im)[..., 3] > 127)
    out = QPainterPath(path) if not np.logical_xor(*shots).any() else path.simplified()
    out.setFillRule(Qt.OddEvenFill)
    return out


def subpaths(path):
    """[{"nodes", "closed"}] of a QPainterPath as a 路徑 keeps them (assets.path_params): an outline is closed when it comes back to
    where it started."""
    outs, cur, i, n = [], None, 0, path.elementCount()
    while i < n:
        e = path.elementAt(i)
        if e.type == QPainterPath.MoveToElement:
            cur = [[e.x, e.y, 0.0, 0.0, 0.0, 0.0]]
            outs.append(cur)
        elif e.type == QPainterPath.LineToElement:
            cur.append([e.x, e.y, 0.0, 0.0, 0.0, 0.0])
        elif e.type == QPainterPath.CurveToElement and i + 2 < n:
            c2, end = path.elementAt(i + 1), path.elementAt(i + 2)
            cur[-1][4:6] = [e.x - cur[-1][0], e.y - cur[-1][1]]
            cur.append([end.x, end.y, c2.x - end.x, c2.y - end.y, 0.0, 0.0])
            i += 2
        i += 1
    r = path.boundingRect()
    near = 1e-6 * max(r.width(), r.height(), 1.0)
    subs = []
    for nodes in outs:
        clean = nodes[:1]
        for nd in nodes[1:]:                                    # (a point on top of the last one adds nothing)
            if math.hypot(nd[0] - clean[-1][0], nd[1] - clean[-1][1]) < near and not any(clean[-1][4:6]) and not any(nd[2:4]):
                clean[-1][4:6] = nd[4:6]
            else:
                clean.append(nd)
        nodes = clean
        closed = len(nodes) > 2 and math.hypot(nodes[0][0] - nodes[-1][0], nodes[0][1] - nodes[-1][1]) < near
        if closed:
            last = nodes.pop()
            nodes[0][2:4] = last[2:4]
            if len(nodes) == 2:                                 # (closed needs three points: one more on its first side)
                nodes.insert(1, _halved(nodes[0], nodes[1]))
        if len(nodes) > 1:
            subs.append({"nodes": nodes, "closed": closed})
    return subs


def _halved(a, b):
    """The point in the middle of the curve from node a to node b, whose handles it shares (a's and b's made shorter)."""
    p = np.array([a[:2], [a[0] + a[4], a[1] + a[5]], [b[0] + b[2], b[1] + b[3]], b[:2]])
    if not any(a[4:6]) and not any(b[2:4]):
        m = (p[0] + p[3]) / 2
        return [*m, 0.0, 0.0, 0.0, 0.0]
    q = (p[:-1] + p[1:]) / 2
    r = (q[:-1] + q[1:]) / 2
    m = (r[0] + r[1]) / 2
    a[4:6], b[2:4] = list(q[0] - p[0]), list(q[2] - p[3])
    return [float(v) for v in (*m, *(r[0] - m), *(r[1] - m))]


def _fits_a_path(path):
    parts = points = 0
    for i in range(path.elementCount()):
        move = path.elementAt(i).type == QPainterPath.MoveToElement
        parts, points = parts + move, 1 if move else points + 1
        if parts > MAX_PARTS or points > MAX_NODES:
            raise Keep(tr("點太多的路徑"))


# -- clips -------------------------------------------------------------------------------------------------------------------
class Builder:
    """Items as clips of a group on a W x H level, dur long."""

    def __init__(self, W, H, dur, media_dir, stem):
        self.W, self.H, self.dur, self.media_dir, self.stem = W, H, dur, media_dir, stem
        self.have = {}
        self.unnamed = 0

    def tracks(self, items):
        return [{"id": "g" + edit.new_clip_id()[1:9], "kind": "video", "name": f"video {n + 1}", "clips": [self.clip(i)]} for n, i in enumerate(items)]

    def put(self, c, item, centre=None):
        c.update(start_us=0, duration_us=int(self.dur), source_start_us=0)
        tf = c["transform"] = {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": round(item.opacity, 6)}
        if centre is not None:
            tf.update(x=round((centre[0] - self.W / 2) / (self.W / 2), 7), y=round((self.H / 2 - centre[1]) / (self.H / 2), 7))
        if item.blend:
            c["blend"] = item.blend
        return c

    def clip(self, i):
        if i.kind == "group":
            g = self.put({"id": edit.new_clip_id(), "type": "group", "name": i.name or tr("群組"), "matte": dict(project.GROUP_MATTE_DEFAULT),
                          "tracks": self.tracks(i.items)}, i)
            if i.cut is not None:
                g["mask"] = mask_of(i.cut, self.W, self.H)
            return g
        if i.kind == "picture":
            path = self.keep(i)
            w, h = i.size
            c = library.clip_from({"kind": "image", "name": i.name, "path": path, "width": w, "height": h}, 0)
            self.put(c, i, (i.rect.center().x(), i.rect.center().y()))
            c["transform"]["scale"] = round(i.rect.width() / (w * min(self.W / w, self.H / h)), 8)
            return c
        p, centre = assets.path_params(subpaths(i.path))
        w, h = p["w"], p["h"]
        p.update(fill=i.fill is not None, stroke_on=i.stroke is not None and i.width > 0, stroke=i.width, stroke_align=i.align, join=i.join)
        for pre, paint, key in (("fill", i.fill, "color"), ("stroke", i.stroke, "stroke_color")):
            if isinstance(paint, Gradient):
                x0, y0 = centre[0] - w / 2, centre[1] - h / 2
                geo = [v for q in paint.points for v in ((q.x() - x0) / w, (q.y() - y0) / h)]
                p.update({key: list(paint.stops[0][1]), pre + "_color2": list(paint.stops[-1][1]), pre + "_type": "gradient", pre + "_gtype": paint.gtype,
                          pre + "_stops": [[at, list(c)] for at, c in paint.stops], pre + "_ggeo": geo})
            elif paint:
                p[key] = list(paint)
        if i.dash:
            length, gap, offset, cap = i.dash
            p.update(stroke_dash="dash", stroke_dash_len=length, stroke_dash_gap=gap, stroke_dash_offset=offset, stroke_cap=cap)
        p = assets.normalize(p)
        self.unnamed += not i.name
        c = library.clip_from(dict(assets.item(p, assets.store(self.media_dir, p, self.have)), name=i.name or tr("路徑 {n}").format(n=self.unnamed)), 0)
        c["asset"] = p
        return self.put(c, i, centre)

    def keep(self, i):
        """A picture's SVG kept in the project's Media, named by what is in it; its path."""
        data = i.text.encode("utf-8")
        path = os.path.join(self.media_dir, f"{self.stem} - {hashlib.sha1(data).hexdigest()[:10]}.svg").replace("\\", "/")
        if not os.path.exists(path):
            os.makedirs(self.media_dir, exist_ok=True)
            with open(path + ".tmp", "wb") as fh:
                fh.write(data)
            os.replace(path + ".tmp", path)
        return path


def mask_of(path, W, H):
    """A group's mask that leaves what is inside QPainterPath path (canvas px of a W x H level): a rectangle, or a 路徑."""
    b = path.boundingRect()
    m = {"kind": "rectangle", "invert": False, "cx": (b.center().x() - W / 2) / (W / 2), "cy": (H / 2 - b.center().y()) / (H / 2),
         "w": b.width() / W, "h": b.height() / H, "rotation": 0.0, "feather": 0.0}
    if _is_box(path):
        return m
    w, h = max(b.width(), 1e-6), max(b.height(), 1e-6)
    nodes = lambda sub: [[(n[0] - b.x()) / w, (n[1] - b.y()) / h, n[2] / w, n[3] / h, n[4] / w, n[5] / h] for n in sub["nodes"]]
    m.update(kind="path", paths=[{"nodes": nodes(sub), "closed": True} for sub in subpaths(path)], pth_w=1000, pth_h=max(1, round(1000 * h / w)))
    return m


def can_expand(c):
    """Whether clip c shows an SVG file."""
    return c.get("type") == "image" and not c.get("asset") and svgimage.is_svg((c.get("media") or {}).get("path"))


def expand(root, level, clip_id, media_dir):
    """展開 SVG: clip clip_id of the level, which shows an SVG file, becomes a group (the same clip: its id, time, place, effects, mask,
    keyframes) of what is in the file. media_dir: the project's Media, for the files of the shapes and of what stays a picture.
    Returns (the clip, [(name, why)] of the parts that stay pictures, [what of the clip's own no longer works, in words])."""
    _t, c = edit.find(level, clip_id)
    if not can_expand(c):
        raise edit.EditError(tr("這不是 SVG 圖片"))
    if any(prop in ("source", "place") for _p, prop in components.bound(level).get(clip_id, ())):
        raise edit.EditError(tr("這張圖是元件的參數：先把參數拿掉再展開"))
    path = c["media"]["path"]
    W, H = level.get("width") or root.get("width") or 1920, level.get("height") or root.get("height") or 1080
    bw, bh = project.picture_size(c, W, H)
    rect = render.placed(QRectF(-bw / 2, -bh / 2, bw, bh), c.get("place"), bw, bh).translated(W / 2, H / 2)
    try:
        with open(path, "rb") as fh:
            data = fh.read()
        reader = Reader(data, svgimage.view_box(path), os.path.dirname(os.path.abspath(path)))
    except (OSError, ET.ParseError, ValueError) as exc:
        raise edit.EditError(tr("讀不到這個 SVG：{exc}").format(exc=exc)) from exc
    box = reader.box
    k = min(rect.width() / max(box.width(), 1e-9), rect.height() / max(box.height(), 1e-9))      # (as svgimage draws it: whole, in the middle)
    reader.place = QTransform().translate(rect.center().x(), rect.center().y()).scale(k, k).translate(-box.center().x(), -box.center().y())
    items = reader.items() if not box.isEmpty() else []
    if not items:
        raise edit.EditError(tr("這個 SVG 裡沒有東西"))
    if reader.count > MAX_SHAPES:
        raise edit.EditError(tr("這個 SVG 有 {n} 個形狀，太多了（最多 {most} 個）").format(n=reader.count, most=MAX_SHAPES))
    stem = os.path.splitext(os.path.basename(path))[0]
    made = Builder(W, H, c["duration_us"], media_dir, stem[:60])
    tracks = made.tracks(items)

    left = []
    if any(e.get("filter") == project.PATH_FILTER for e in c.get("effects") or ()):
        left.append(tr("路徑效果"))
    if project.has_corners(c):
        left.append(tr("圓角"))
    frame = reader.place.mapRect(box)
    past = not frame.adjusted(-0.5, -0.5, 0.5, 0.5).contains(_united(i.bounds() for i in items))
    if c.get("mask"):                                          # (its frame was the picture's: now it is the canvas)
        m = c["mask"]
        for key, by, was in (("cx", bw / W, 0.0), ("w", bw / W, 1.0), ("cy", bh / H, 0.0), ("h", bh / H, 1.0)):
            m[key] = edit._map_value(m.get(key, was), lambda v, by=by: v * by)
        if past:
            left.append(tr("SVG 範圍的裁切"))
    elif past:                                                 # (what is past the document's frame did not show)
        cut = QPainterPath()
        cut.addRect(frame)
        c["mask"] = mask_of(cut, W, H)
    if not c.get("named") and (c.get("name") or "").lower().endswith(".svg"):
        c["name"] = c["name"][:-4]
    for key in ("media", "place"):
        c.pop(key, None)
    for key in project.CORNERS:
        c["transform"].pop(key, None)
    c.update(type="group", source_start_us=0, matte=dict(project.GROUP_MATTE_DEFAULT), tracks=tracks)
    project.adopt_groups(root, [{"clips": [c]}])
    project.link(root)
    return edit.find(level, clip_id)[1], reader.kept, left


def expand_many(root, level, clip_ids, media_dir):
    """Several at once: expand()'s results together."""
    out, kept, left = [], [], []
    for cid in dict.fromkeys(clip_ids):
        c, k, l = expand(root, level, cid, media_dir)
        out.append(c)
        kept += k
        left += [x for x in l if x not in left]
    return out, kept, left
