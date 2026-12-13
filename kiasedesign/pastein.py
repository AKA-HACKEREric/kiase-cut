"""Ctrl+V of what another program copied: a picture, an SVG, words, files - made into layers on a document of their own and
handed on as a clipboard.py payload, so they are pasted as copied layers are (where, into what: window.paste_layers).

- a picture (image/png ..., a picture file): a picture layer at its own size. The picture is kept among the cache's assets
  by its content (kdesign.assets_dir); a save puts it into the .kdesign.
- an SVG (image/svg+xml, words that are an SVG document, an .svg file): shapes that can be edited - each path, rectangle,
  ellipse, line and polygon a 路徑 layer with its fill and outline (kiasecut/vector.parse_svg reads them) - in one group
  named by its <title> (else SVG). What cannot be a shape - a gradient or pattern paint, <text>, <image>, <use>, anything
  clipped, masked or filtered - stays a picture: those parts alone as one SVG picture layer under the shapes.
- words: a text layer, its line breaks kept.
"""
import copy
import hashlib
import math
import os
import re
import xml.etree.ElementTree as ET

from kiasecut import assets, edit, library, vector
from kiasecut.importers.lunacy import qpath_subpaths

from . import clipboard, document

IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff")
MAX_SHAPES = 2000                                        # (more paths than this: the SVG is pasted as one picture)
SHAPES = ("path", "rect", "circle", "ellipse", "line", "polyline", "polygon")
PICTURES = ("text", "image", "use", "foreignObject", "switch")
_URL = re.compile(r"url\(")
SVG_NS = "http://www.w3.org/2000/svg"


def _tag(el):
    return el.tag.rpartition("}")[2] if isinstance(el.tag, str) else ""


# -- files kept by their content ---------------------------------------------------------------------------------------------
def keep(data, ext):
    """bytes kept in the cache's assets under the name of their content; the path."""
    from . import kdesign
    path = os.path.join(kdesign.assets_dir(), hashlib.sha256(data).hexdigest() + ext).replace("\\", "/")
    if not os.path.exists(path):                         # (whole or not at all: the name says what is in it)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    return path


def keep_image(image):
    """A QImage kept as a PNG (keep); its path."""
    from PySide6.QtCore import QBuffer, QIODevice
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    if not image.save(buf, "PNG"):
        raise OSError("the picture cannot be written")
    return keep(bytes(buf.data()), ".png")


# -- a document of their own, copied whole -------------------------------------------------------------------------------
def _payload(root, kid, ids):
    return clipboard.copy_layers(root, kid, ids, None)


def _picture_layer(root, lvl, path, name, cx, cy, size=None):
    """A picture layer showing file path at its own size (size: (w, h) px instead), its middle at level px (cx, cy)."""
    info = library.probe(path)
    w, h = info["width"], info["height"]
    c = library.place_item(lvl, {"kind": "image", "name": name, "path": path, "width": w, "height": h}, None, 0)
    W, H = lvl["width"], lvl["height"]
    k = ((size[0] / w) if size else 1.0) / min(W / w, H / h)      # (a picture at scale 1 is fitted into its level)
    c["transform"].update(x=round((cx - W / 2) / (W / 2), 6), y=round((H / 2 - cy) / (H / 2), 6), scale=k)
    c["name"] = name
    return c


def from_image_file(path, name=None):
    """The payload of one picture layer showing the picture file path."""
    info = library.probe(path)
    if info.get("kind") != "image":
        raise edit.EditError("not a picture")
    w, h = max(1, int(info["width"])), max(1, int(info["height"]))
    root, kid = document.new((w, h))
    lvl = root["compounds"][kid]
    edit.ROOTS.append(root)
    try:
        c = _picture_layer(root, lvl, path, name or os.path.splitext(os.path.basename(path))[0], w / 2, h / 2)
        edit.flatten_static(lvl, root["fps"])
    finally:
        edit.ROOTS.pop()
    return _payload(root, kid, [c["id"]])


def from_image(image, name="圖片"):
    """The payload of a picture layer showing QImage image (kept as a PNG)."""
    return from_image_file(keep_image(image), name)


def from_text(words):
    """The payload of a text layer saying words (its line breaks kept)."""
    root, kid = document.new()
    lvl = root["compounds"][kid]
    edit.ROOTS.append(root)
    try:
        c = edit.add_text(lvl, 0, words, style={"color": [0.1, 0.1, 0.12]})
        edit.flatten_static(lvl, root["fps"])
    finally:
        edit.ROOTS.pop()
    return _payload(root, kid, [c["id"]])


# -- SVG: shapes, and a picture of what cannot be one --------------------------------------------------------------------
def split_svg(text):
    """(document of the shapes, document of what stays a picture or None, title) of SVG text: the first has only what
    vector.parse_svg reads as it is drawn, the second only the rest (see the module notes)."""
    root = ET.fromstring(text)
    title = next((el.text.strip() for el in root if _tag(el) == "title" and (el.text or "").strip()), "")
    hard = {}                                            # element (by its place in root.iter()) -> stays a picture
    styled = any(_tag(el) == "style" and (el.text or "").strip() for el in root.iter())   # (CSS may paint any of them)

    def walk(el, style, held):
        tag = _tag(el)
        if tag in ("defs", "clipPath", "mask", "symbol", "marker", "linearGradient", "radialGradient", "pattern", "style",
                   "title", "desc", "metadata", "filter"):
            return
        s = vector._style(el, style)
        a = el.attrib
        inline = a.get("style") or ""
        held = held or styled or any(k in a for k in ("clip-path", "mask", "filter")) or \
            any(k in inline for k in ("clip-path", "mask:", "filter:")) or _raw(el, "display") == "none" \
            or _raw(el, "visibility") in ("hidden", "collapse")
        if tag in PICTURES:
            hard[id(el)] = True
            return                                       # (all of it: its children are not looked at)
        if tag in SHAPES:
            dashed = _raw(el, "stroke-dasharray") not in ("", "none")
            hard[id(el)] = bool(held or dashed or _URL.search(s.get("fill", "")) or _URL.search(s.get("stroke", "")))
        for child in el:
            walk(child, s, held)
    walk(root, {}, False)
    order = [hard.get(id(el)) for el in root.iter()]
    if not any(v for v in order):
        return root, None, title

    def pruned(drop):
        tree = copy.deepcopy(root)
        flags = dict(zip((id(el) for el in tree.iter()), order))
        for parent in list(tree.iter()):
            for child in list(parent):
                if flags.get(id(child)) is drop:
                    parent.remove(child)
        return tree
    return pruned(True), pruned(False), title


def _raw(el, key):
    """What element el says of key itself (its attribute, or its style=), "" when nothing."""
    for part in (el.attrib.get("style") or "").split(";"):
        k, _, v = part.partition(":")
        if k.strip() == key:
            return v.strip()
    return str(el.attrib.get(key, "")).strip()


def _px(root):
    """(the document's box in its own units: QRectF, px per unit)."""
    box = vector._svg_box(root, vector.parse_svg(root))
    w = vector._length(root.attrib.get("width", 0)) if not str(root.attrib.get("width", "")).strip().endswith("%") else 0
    k = w / box.width() if w > 0 and box.width() > 0 else 1.0
    return box, k


def from_svg(text, name=None):
    """The payload of SVG text as layers: one group (named by the document's <title>, else name, else SVG) of 路徑 layers,
    over a picture layer of the parts that cannot be shapes; a document with no shape at all: that picture alone.
    EditError when it draws nothing."""
    shapes, rest, title = split_svg(text)
    layers = vector.parse_svg(shapes)
    if len(layers) > MAX_SHAPES:                         # (that many layers would not be edited one by one)
        layers = []
    box, k = _px(ET.fromstring(text))
    if box.isEmpty():
        raise edit.EditError("the SVG has no size")
    W, H = max(1, math.ceil(box.width() * k)), max(1, math.ceil(box.height() * k))
    root, kid = document.new((W, H))
    lvl = root["compounds"][kid]
    made = []
    edit.ROOTS.append(root)
    try:
        if rest is not None or not layers:
            ET.register_namespace("", SVG_NS)
            ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
            whole = text if not layers else ET.tostring(rest, encoding="unicode")
            path = keep(whole.encode("utf-8"), ".svg")
            made.append(_picture_layer(root, lvl, path, "SVG" if not layers else "圖片", W / 2, H / 2, (W, H)))
        for n, layer in enumerate(layers):
            subs = [sub for sub in qpath_subpaths(layer.path) if len(sub["nodes"]) > 1]
            for sub in subs:                             # (the document's units, from its box's corner, as px)
                sub["nodes"] = [[(nd[0] - box.x()) * k, (nd[1] - box.y()) * k, *(v * k for v in nd[2:6])] for nd in sub["nodes"]]
            if not subs:
                continue
            p, (cx, cy) = assets.path_params(subs)
            fill, stroke = layer.fill, layer.stroke
            p.update(fill=fill is not None, color=list(fill) if fill is not None else [1.0, 1.0, 1.0, 1.0],
                     stroke_on=stroke is not None and layer.width > 0, stroke=max(0.0, layer.width * k),
                     stroke_color=list(stroke) if stroke is not None else [0.0, 0.0, 0.0, 1.0], stroke_align="center",
                     join=layer.join)
            p = assets.normalize(p)
            c = library.place_item(lvl, assets.item(p, assets.store(document.media_dir(), p)), None, 0)
            c["asset"] = p
            c["name"] = "路徑 {n}".format(n=n + 1)
            c["transform"].update(x=round((cx - W / 2) / (W / 2), 6), y=round((H / 2 - cy) / (H / 2), 6))
            made.append(c)
        if not made:
            raise edit.EditError("the SVG draws nothing")
        edit.flatten_static(lvl, root["fps"])
        ids = [c["id"] for c in made]
        if layers:
            g = edit.make_group(root, lvl, ids)
            g["name"] = title or name or "SVG"
            edit.flatten_static(lvl, root["fps"])
            ids = [g["id"]]
    finally:
        edit.ROOTS.pop()
    return _payload(root, kid, ids)


def from_file(path):
    """The payload for a file copied in a file manager: an .svg as shapes, a picture as a picture layer; None for any other
    (.kdesign and .free are opened, not pasted)."""
    ext = os.path.splitext(path)[1].lower()
    name = os.path.splitext(os.path.basename(path))[0]
    if ext == ".svg":
        with open(path, "rb") as fh:
            data = fh.read()
        from kiasecut.ui import systempaste
        text = systempaste.svg_in(data)
        if text:
            try:
                return from_svg(text, name)
            except (edit.EditError, ET.ParseError, ValueError):
                pass
        return from_image_file(keep(data, ".svg"), name)
    if ext in IMAGE_EXT:
        with open(path, "rb") as fh:
            return from_image_file(keep(fh.read(), ext), name)
    return None


def read(md, skipped=None):
    """[payload] of what clipboard data md holds from another program - an SVG, files (one payload each), a picture, words -
    or [] when it holds nothing a layer can be made of. skipped: a list given the files that could not be (not a picture,
    unreadable)."""
    from kiasecut.ui import systempaste
    if md is None:
        return []
    text = systempaste.svg_of(md)
    if text:
        try:
            return [from_svg(text)]
        except (edit.EditError, ET.ParseError, ValueError):
            pass
    kind, got = systempaste.read(md)
    if kind == "files":
        out = []
        for path in got:                                 # (each its own: one that cannot be leaves the others)
            try:
                p = from_file(path)
            except (edit.EditError, OSError, ValueError, ET.ParseError):
                p = None
            if p:
                out.append(p)
            elif skipped is not None:
                skipped.append(path)
        return out
    try:
        if kind == "image":
            return [from_image(got)]
        if kind == "text":
            return [from_text(got)]
    except (edit.EditError, OSError, ValueError):
        return []
    return []
