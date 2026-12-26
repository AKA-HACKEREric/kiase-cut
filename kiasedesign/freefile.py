"""Lunacy's .free files in KiaseDesign (規格: Lunacy .free - read and saved back).

Opening one (read()): each page of the file is a page, each frame (and component) on it an artboard where it is, the layers
outside every frame the page's pasteboard; the layers are built by KiaseCut's Lunacy importer (kiasecut/importers/lunacy.py:
the same shapes, paths, texts, groups, masks, blurs it makes of them), each clip told the Lunacy layer it was made of
(clip["free_id"]: its id; a mask's group the ids of the mask and of what it cuts, joined by "+").

Saving one (write()): the file is written again from the document. A layer kept as it was opened - nothing of it changed
but where it is (moved, turned, flipped: its Lunacy matrix follows) - is written back exactly as the file had it, with all
Lunacy knows of it that KiaseDesign does not; a changed or a new one is written from KiaseDesign's layer:

    a 矩形 / 純色 / 漸變        RECT (its corner radius, fill, border, linear / radial / angular / diamond gradient)
    a whole 橢圓                OVAL
    any other shape, a path     PATH (several outlines: a SHAPE of them, each over the ones before by difference, as
                                Lunacy fills holes)
    a text                      TEXT (font by its PostScript name, size, colour, spacing, alignment, its box; styled parts)
    a picture                   RECT filled with it (the file's images/, by SHA-1 as Lunacy names them)
    a group                     GROUP (opacity, blend mode, 模糊); a boolean group a SHAPE of its operands
    a component instance        GROUP of what it shows (the link to its component is lost)
    anything else               a picture of it (Lunacy cannot show it as it is: an effect, a mask, 3D, a blend mode
                                Lunacy has not...) - told beforehand (losses())

Frames keep what the file had of them (export settings, a component's id...); pages their place and zoom; the document its
colour variables and styles; the zip all else it held (shared libraries, pictures, ...). The format has no public
description: it is what Lunacy 14 writes (meta.json version 8), read from files it made.
"""
import base64
import copy
import hashlib
import json
import math
import os
import uuid
import zipfile

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF
from PySide6.QtGui import QImage, QTransform

from kiasecut import assets, curves, edit, fonts, grouppivot, project, render, textlayout, textvars, vector
from kiasecut.i18n import tr
from kiasecut.importers import lunacy

from . import boardpaint, document, kdesign

EXT = ".free"
OWN_FILES = ("document.json", "meta.json", "preview.webp")     # (written again each time; and pages/)
META = {"version": 8, "app": "lunacy", "variant": "Standalone", "appVersion": "14.1.0.0"}   # (a file made here)
BG = "#fill"                                                # (free_id of the layer a frame's gradient fill was made into)
RIGID = ("x", "y", "rotation", "flip_h", "flip_v")          # (what moving a layer changes: its Lunacy matrix follows)
KEEP = ("export", "constraints", "skipConstraints", "lockAspect", "expand", "breakMask")   # (what a layer written again keeps)
BLEND_OF = {v: k for k, v in lunacy.BLENDS.items()}
BOOL_OF = {"union": 0, "subtract": 1, "intersect": 2, "xor": 3, "difference": 3, "exclude": 3}
PICTURE_DPI = 192                                           # a layer Lunacy cannot show: drawn at 2x


class Damaged(ValueError):
    """Not a .free file KiaseDesign can read."""


class Source:
    """What a .free file held, for writing it back: its meta / document / pages (without their layers), every layer's JSON
    and where it was (at: frame px matrix), the zip's other files, and each layer's clips as they were opened (sigs, where:
    their matrices then)."""

    def __init__(self, path):
        self.path = path
        self.meta, self.document, self.pages = dict(META), {}, {}
        self.layers, self.at = {}, {}
        self.files = {}                 # zip name -> bytes (images/, shared/...)
        self.sigs, self.where = {}, {}
        self.flags = {}                 # free_id -> (hidden, locked) of the track it was opened on
        self.fills = {}                 # frame id -> _board_sig of its artboard as it was opened (fill, paint, opacity, blend)
        self.warnings = []


def new_id():
    """A Lunacy layer / page id: 16 random bytes, URL-safe base64."""
    return base64.urlsafe_b64encode(uuid.uuid4().bytes).decode("ascii").rstrip("=")


# -- reading -----------------------------------------------------------------------------------------------------------
def read(path):
    """(root, Source) of the .free file path; Damaged when it is not one."""
    path = os.path.abspath(path).replace("\\", "/")
    src = Source(path)
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            src.document = json.loads(z.read("document.json"))
            if "meta.json" in names:
                src.meta = json.loads(z.read("meta.json"))
            pages = []
            for pid in src.document.get("pages") or []:
                if isinstance(pid, str) and f"pages/{pid}.json" in names:
                    pg = json.loads(z.read(f"pages/{pid}.json"))
                    if isinstance(pg, dict):
                        pages.append(pg)
            for n in names:                                 # (all the rest, written back as it was: pictures, libraries...)
                if not n.endswith("/") and n not in OWN_FILES and not n.startswith("pages/"):
                    src.files[n] = z.read(n)
    except (OSError, KeyError, ValueError) + kdesign.ZIP_ERRORS as exc:
        raise Damaged(str(exc)) from exc
    if not isinstance(src.document, dict) or not isinstance(src.document.get("pages"), list):
        raise Damaged("document.json")
    ldoc = {"path": path, "vars": lunacy.colour_vars(src.document), "components": {}}

    def collect(layers):
        for l in layers:
            if not isinstance(l, dict):
                continue
            if l.get("id"):
                src.layers[l["id"]] = l
            if l.get("_t") == "COMPONENT" and l.get("componentId"):
                ldoc["components"].setdefault(l["componentId"], l)
            collect(l.get("layers") or [])
    for pg in pages:
        collect(pg.get("layers") or [])
    root = project.new(*document.ARTBOARD, document.FPS)
    root["design"] = {"frame": 0}
    root["pages"] = []
    edit.ROOTS.append(root)
    try:
        for pg in pages:
            if not isinstance(pg, dict) or not pg.get("id"):
                continue
            src.pages[pg["id"]] = {k: v for k, v in pg.items() if k != "layers"}
            page = {"id": document._new_page_id(), "name": pg.get("name") or tr("頁面"), "artboards": [], "free_id": pg["id"]}
            root["pages"].append(page)
            loose = []
            for l in pg.get("layers") or []:
                if not isinstance(l, dict):
                    continue
                if l.get("_t") in ("FRAME", "COMPONENT"):
                    _artboard(root, ldoc, l, page, src)
                else:
                    loose.append(l)
            if loose:
                _pasteboard(root, ldoc, loose, page, src)
        if not root["pages"]:
            document.add_page(root)
        elif not any(pg["artboards"] for pg in root["pages"]):
            document.add_artboard(root, root["pages"][0])
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, ZeroDivisionError) as exc:
        raise Damaged(f"{type(exc).__name__}: {exc}") from exc         # (a file not as Lunacy writes them)
    finally:
        edit.ROOTS.pop()
    project.link(root)
    assets.restore_project(root, document.media_dir())
    for comp in root["compounds"].values():
        if comp.get("canvas") != "parent":                   # (a group's content: reached through it)
            grouppivot.place_made(root, comp["tracks"], comp["width"], comp["height"])
    _lock(root, src)
    _remember(root, src)
    return root, src


def _lock(root, src):
    """The tracks of clips made of a layer locked in Lunacy locked (written back locked while they stay so)."""
    def walk(tracks):
        for tr_ in tracks:
            keys = {c.get("free_id") for c in tr_.get("clips") or []}
            if len(keys) == 1 and (src.layers.get(next(iter(keys))) or {}).get("locked"):
                tr_["locked"] = True
            for c in tr_.get("clips") or []:
                if project.is_group(c):
                    walk(c["tracks"])
    for lvl in _levels(root):
        walk(lvl["tracks"])


class _Builder(lunacy.Builder):
    """The importer's, for an artboard: its fill (a colour or a gradient), border, corner radius, opacity and blend mode are
    the artboard's own (boardpaint)."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.tag = True
        self.fill_hex = None
        self.paint = {}                 # the artboard's design_paint
        self._masks = set()

    def background(self):
        f = self.frame
        fw, fh = (float(v) or 1.0 for v in f.get("size") or (1, 1))
        frac = lambda x, y: (x / fw, y / fh)               # noqa: E731
        try:
            col = self.fill(f)
        except lunacy.Unsupported:
            col = None
            self.warnings.append(tr("「{name}」的背景 KiaseDesign 畫不出來，存回 .free 時照原樣保留").format(
                name=lunacy.frame_name(f)))
        if isinstance(col, dict):                         # (a gradient: the artboard's own)
            p = lunacy.gradient_params("fill", col, fw, fh, frac, self.cw, self.ch)
            self.fill_hex = assets.hex_of(assets.to_rgba(p.pop("color")))
            self.paint.update(p)
        elif col and col[3] > 0:
            self.fill_hex = assets.hex_of(col)
        try:
            b = self.border(f)
        except lunacy.Unsupported:
            b = None
            self.warnings.append(tr("「{name}」的邊框 KiaseDesign 畫不出來，存回 .free 時照原樣保留").format(
                name=lunacy.frame_name(f)))
        if b:
            if isinstance(b.get("stroke_color"), dict):
                b.update(lunacy.gradient_params("stroke", b.pop("stroke_color"), fw, fh, frac, self.cw, self.ch))
            self.paint.update({k: (assets.to_rgba(v) if k == "stroke_color" else v) for k, v in b.items()})
        r = float(f.get("radius") or 0)
        if r > 0:
            self.paint["radius"] = r * self.k

    BOOL_OPS = {0: "union", 1: "subtract", 2: "intersect", 3: "xor"}

    def layer(self, l, parent, as_group=False):
        """The importer's; a layer of the file that makes no clip (see-through, nothing to fill, an empty group, a hidden one that
        cannot be made...) an empty one in its place that keeps it: written back as the file had it while it is left alone."""
        own = bool(l.get("id")) and not self._plain and not (self._src and self._src[-1] == l["id"]) \
            and l["id"] not in self._masks
        n = len(self.clips)
        got = super().layer(l, parent, as_group)
        if own and len(self.clips) == n:
            self.hold(l, parent)
        return got

    def masked(self, mask, kids, m, name):
        self._masks.add(mask.get("id"))                   # (the mask must make one clip itself: never a stand-in)
        try:
            return super().masked(mask, kids, m, name)
        finally:
            self._masks.discard(mask.get("id"))

    def hold(self, l, parent):
        """An empty clip standing for layer l (its box, where it is) - a hidden one on a hidden track."""
        m = lunacy.mul(parent, lunacy.matrix(l))
        self.at.setdefault(l["id"], m)
        try:
            w, h = (float(v) for v in l.get("size") or (1, 1))
        except (TypeError, ValueError):
            w, h = 1.0, 1.0
        p = {"key": "empty", "family": "empty", "w": max(w, 1.0), "h": max(h, 1.0)}
        c = self.asset_clip(p, lunacy.layer_name(l))
        rot, _sx, _sy = lunacy.decompose(m)
        self.place(c, *lunacy.apply(m, w / 2, h / 2), rot)
        c["free_id"] = l["id"]
        if lunacy.hidden(l):
            c["_hidden"] = True
        return c

    def _layer(self, l, parent, as_group=False):
        """A SHAPE whose parts are each combined one way, said outright (boolOp on every one after the first: Lunacy's boolean
        shape, KiaseDesign's own written back) is a boolean group of them, still editable; any other layer as the importer
        makes it (outlines without a boolOp are filled even-odd: a letter's holes)."""
        kids = list(l.get("layers") or [])
        ops = {int(ch.get("boolOp", 0) or 0) for ch in kids[1:]}
        plain = not any(k in l for k in ("blur", "shadows", "mask", "blendMode")) and float(l.get("opacity", 1.0)) >= 1 \
            and not lunacy.hidden(l)
        if l.get("_t") != "SHAPE" or len(kids) < 2 or len(ops) != 1 or ops.pop() not in self.BOOL_OPS or not plain \
                or any("boolOp" not in ch for ch in kids[1:]) or not self._solid(l) or lunacy.borders_of(l) \
                or any(ch.get("_t") not in lunacy.PATH_KINDS + ("SHAPE",) or lunacy.hidden(ch)
                       or any(ch.get(k) for k in ("blur", "mask", "shadows", "blendMode")) for ch in kids):
            return super()._layer(l, parent, as_group)
        op = self.BOOL_OPS[int(kids[1].get("boolOp", 0) or 0)]
        fills = lunacy.fills_of(l)                          # (filled as the shape is: a boolean group is painted as its first part)
        m = lunacy.mul(parent, lunacy.matrix(l))
        n = len(self.clips)
        for ch in kids:
            self.layer(dict({k: v for k, v in ch.items() if k not in ("fill", "fillId", "fills", "border", "borders")},
                            fills=fills), m)
        g = self.grouped(n, lunacy.layer_name(l), force=True)
        if g is None:
            return
        g["matte"] = dict(project.GROUP_MATTE_DEFAULT, boolean=op)

    def _solid(self, l):
        """Whether layer l is filled with one plain colour (what a boolean group is painted with, and written back as)."""
        try:
            return isinstance(self.fill(l), list)
        except lunacy.Unsupported:
            return False

    def build(self):
        """The frame's layers; one that cannot be made (lunacy.Unsupported) an empty layer in its place that keeps it: written
        back as the file had it while it is left alone."""
        self.background()
        for l in self.frame.get("layers") or []:
            n = len(self.clips)
            try:
                self.layer(l, lunacy.IDENTITY)
            except lunacy.Unsupported as exc:
                del self.clips[n:]
                if not l.get("id"):
                    continue
                self.hold(l, lunacy.IDENTITY)
                self.warnings.append(tr("「{name}」KiaseDesign 畫不出來（{what}），存回 .free 時照原樣保留").format(
                    name=lunacy.layer_name(l), what=exc))
        return self.clips


def _level(root, b, clips, name, w, h):
    tracks = [lunacy.track(f"t{i}", c) for i, c in enumerate(clips)] or [{"id": "t0", "kind": "video", "name": "V1", "clips": []}]
    comp = {"name": name, "width": w, "height": h, "duration_us": lunacy.US, "tracks": tracks, "static": True}
    edit.flatten_static(comp, float(root.get("fps") or document.FPS))
    kid = project.new_compound_id(root)
    root["compounds"][kid] = comp
    if any(project.is_group(c) for t in tracks for c in t["clips"]):
        project.adopt_groups(root, comp["tracks"])
    return kid, comp


def _artboard(root, ldoc, frame, page, src):
    b = _Builder(ldoc, frame, 1.0, document.media_dir())
    try:
        clips = b.build()
    except lunacy.Unsupported as exc:
        src.warnings.append(tr("「{name}」有畫不出來的內容（{what}）").format(name=lunacy.frame_name(frame), what=exc))
        clips = b.clips
    src.at.update(b.at)
    src.warnings += b.warnings
    kid, comp = _level(root, b, clips, lunacy.frame_name(frame), b.cw, b.ch)
    comp["design_fill"] = b.fill_hex or document.ARTBOARD_FILL
    comp["design_fill_on"] = b.fill_hex is not None
    if b.paint:
        comp["design_paint"] = {k: assets.clean(k, v) for k, v in b.paint.items() if k in boardpaint.KEYS}
    op = float(frame.get("opacity", 1.0) if frame.get("opacity") is not None else 1.0)
    if op < 1.0:
        comp["design_opacity"] = max(0.0, op)
    if lunacy.BLENDS.get(frame.get("blendMode"), "normal") != "normal":
        comp["design_blend"] = lunacy.BLENDS[frame["blendMode"]]
    if frame.get("id"):
        src.fills[frame["id"]] = _board_sig(comp)
    if frame.get("clipContent") is False:
        comp["design_clip"] = False
    comp["free_id"] = frame.get("id")
    m = lunacy.matrix(frame)
    page["artboards"].append({"kid": kid, "x": round(m[2], 4), "y": round(m[5], 4)})
    return kid


def _board_sig(lvl):
    """What of an artboard's own look a .free frame holds (its fill, border, corners, opacity, blend mode): as one value."""
    return json.dumps([lvl.get("design_fill"), lvl.get("design_fill_on", True), lvl.get("design_paint") or {},
                       lvl.get("design_opacity", 1.0), lvl.get("design_blend", "normal")], sort_keys=True, default=str)


def _pasteboard(root, ldoc, layers, page, src):
    """The layers outside every frame, on the page's pasteboard (its canvas px are the page's)."""
    w, h = document.ARTBOARD
    b = _Builder(ldoc, {"_t": "FRAME", "size": [w, h], "layers": layers}, 1.0, document.media_dir())
    b.background = lambda: None
    try:
        clips = b.build()
    except lunacy.Unsupported as exc:
        src.warnings.append(str(exc))
        clips = b.clips
    src.at.update(b.at)
    src.warnings += b.warnings
    kid, comp = _level(root, b, clips, "暫存區", w, h)
    comp.update(design_fill_on=False, design_clip=False)
    page["pasteboard"] = kid


# -- what changed since it was opened -------------------------------------------------------------------------------
def _sig(clips, worlds):
    """A digest of clips (the parts one Lunacy layer was made into) leaving out where the first is (RIGID) - and where the
    others are from it."""
    h = hashlib.sha1()
    w0 = worlds[0]
    inv0, _ = w0.inverted()
    for i, c in enumerate(clips):
        d = dict(c)
        tf = dict(d.get("transform") or {})
        if i == 0:
            for k in RIGID:
                tf.pop(k, None)
        d["transform"] = tf
        h.update(json.dumps(d, sort_keys=True, default=str, ensure_ascii=False).encode("utf-8"))
        if i:
            r = worlds[i] * inv0
            h.update(repr([round(v, 3) for v in (r.m11(), r.m12(), r.m21(), r.m22(), r.dx(), r.dy())]).encode())
    return h.hexdigest()


def _visit(tracks, W, H, t_us, xf, fn, fps):
    """fn(clip, its world: clip space -> the level's canvas, its track) for every clip of tracks and in their groups; fn's
    True: not gone into."""
    for tr_ in tracks:
        if tr_.get("kind") == "audio":
            continue
        for c in sorted(tr_["clips"], key=lambda k: k["start_us"]):
            if c["type"] == "filter" or c.get("transform") is None:
                continue
            t = project.stepped(c, t_us - c["start_us"])
            world = render.clip_world(c, t, W, H) * xf
            if fn(c, world, tr_) is True:
                continue
            if project.is_group(c):
                _visit(c["tracks"], W, H, project.source_time(c, t), QTransform().translate(-W / 2, -H / 2) * world, fn, fps)


def _parts(level, t_us, fps, xf=None, inside=None):
    """{free_id: ([clips], [worlds], [tracks])} of a level: the outermost clips made of each Lunacy layer, in drawing order
    (worlds: clip space -> the canvas xf puts the level on; the level's own canvas without one). inside: a list given each of
    those clips that is a group, with its world and its time (what is in it: the layers it was made of)."""
    out = {}

    def fn(c, world, tr_):
        key = c.get("free_id")
        if isinstance(key, str) and key:
            got = out.setdefault(key, ([], [], []))
            got[0].append(c)
            got[1].append(world)
            got[2].append(tr_)
            if inside is not None and project.is_group(c):
                inside.append((c, world))
            return True                              # (what is in it is part of it)
    _visit(level["tracks"], level["width"], level["height"], t_us, xf or QTransform(), fn, fps)
    return out


def _levels(root):
    comps = root.get("compounds") or {}
    for pg in document.pages(root):
        if pg.get("component"):
            continue
        for kid in document.levels(root, pg):
            yield comps[kid]


def _remember(root, src):
    """What every Lunacy layer's clips were as opened - those in a group too, so that what is left alone in a group that
    changed is still written as the file had it; where they were on their level's canvas, their track's flags."""
    fps = float(root.get("fps") or document.FPS)
    for lvl in _levels(root):
        _remember_in(lvl["tracks"], lvl["width"], lvl["height"], 0, QTransform(), src, fps)


def _remember_in(tracks, W, H, t_us, xf, src, fps):
    groups = []
    for key, (clips, worlds, trs) in _parts({"tracks": tracks, "width": W, "height": H}, t_us, fps, xf, groups).items():
        if key in src.sigs:                             # (a layer's own clip in what it was made into: the outer one counts)
            continue
        src.sigs[key] = _sig(clips, worlds)
        src.where[key] = worlds[0]
        src.flags[key] = _flags(trs[0])
    for g, world in groups:
        t = project.stepped(g, t_us - g["start_us"])
        _remember_in(g["tracks"], W, H, project.source_time(g, t), QTransform().translate(-W / 2, -H / 2) * world, src, fps)


def _flags(track):
    return bool(track.get("hidden")), bool(track.get("locked"))


# -- writing -----------------------------------------------------------------------------------------------------------
def _num(v):
    v = round(float(v), 4)
    return int(v) if v == int(v) else v


def _hex(c):
    """Lunacy's colour of [r, g, b, a] / #rrggbb[aa]: RRGGBB, or AARRGGBB when not opaque."""
    r, g, b, a = (round(min(1.0, max(0.0, float(x))) * 255) for x in assets.to_rgba(c))
    return (f"{a:02X}" if a < 255 else "") + f"{r:02X}{g:02X}{b:02X}"


def _matrix(q):
    """[a, b, x, c, d, y] of a QTransform (x' = a x + b y + x); [x, y] when it only moves."""
    if abs(q.m11() - 1) < 1e-7 and abs(q.m22() - 1) < 1e-7 and abs(q.m12()) < 1e-7 and abs(q.m21()) < 1e-7:
        return [_num(q.dx()), _num(q.dy())]
    return [_num(q.m11()), _num(q.m21()), _num(q.dx()), _num(q.m12()), _num(q.m22()), _num(q.dy())]


def _qt(m):
    """A QTransform of a Lunacy matrix tuple (lunacy.matrix's)."""
    a, b, x, c, d, y = m
    return QTransform(a, c, b, d, x, y)


def _rigid(q):
    """Whether q only moves, turns and flips (lengths kept)."""
    return abs(math.hypot(q.m11(), q.m12()) - 1) < 1e-4 and abs(math.hypot(q.m21(), q.m22()) - 1) < 1e-4 \
        and abs(q.m11() * q.m21() + q.m12() * q.m22()) < 1e-4


def _boxed(xf, w, h):
    """(Lunacy matrix QTransform, size [w, h]) of a box w x h (top left origin) put on the frame by xf: its scale moved into
    the size, so the matrix only moves, turns and flips."""
    sx, sy = math.hypot(xf.m11(), xf.m12()) or 1e-9, math.hypot(xf.m21(), xf.m22()) or 1e-9
    return QTransform.fromScale(1 / sx, 1 / sy) * xf, [w * sx, h * sy]


class _Out:
    """A layer written: its JSON, its matrix (layer -> frame px) and size; parent() makes the JSON's own matrix."""
    __slots__ = ("d", "m", "size")

    def __init__(self, d, m, size):
        self.d, self.m, self.size = d, m, size

    def corners(self):
        w, h = self.size
        return [self.m.map(QPointF(x, y)) for x, y in ((0, 0), (w, 0), (w, h), (0, h))]


def _place(outs, parent):
    """The JSON of outs with their matrices to the parent's (parent: frame px matrix of its own box)."""
    inv, _ = parent.inverted()
    out = []
    for o in outs:
        d = o.d
        d.pop("pos", None)
        d["transform"] = _matrix(o.m * inv)
        out.append(d)
    return out


class Writer:
    """A document as Lunacy pages; losses: {why: [layer names]} of what is not written as it is."""

    def __init__(self, root, src=None, t_us=0):
        self.root, self.src, self.t = root, src, t_us
        self.fps = float(root.get("fps") or document.FPS)
        self.used = set()                       # (ids written: a layer copied in KiaseDesign gets a new one)
        self.images = {}                        # images/<name> -> bytes
        self.losses = {}
        self.skip = set()                       # (free_ids written as something else: a frame's fill)

    def lost(self, why, name):
        names = self.losses.setdefault(why, [])
        if name not in names:
            names.append(name)

    # -- the document
    def pages(self):
        """[(page id, page JSON)] of the document."""
        comps = self.root["compounds"]
        out = []
        if any(pg.get("component") for pg in document.pages(self.root)):
            self.lost(tr("元件本體（實例變成一般群組）"), tr("元件"))
        for pg in document.pages(self.root):
            if pg.get("component"):
                continue
            pid = pg.get("free_id") if self.src and pg.get("free_id") in self.src.pages else new_id()
            base = dict(self.src.pages[pid]) if self.src and pid in self.src.pages else \
                {"id": pid, "nameFixed": False, "background": "3"}
            base["name"] = pg.get("name") or base.get("name") or "Page"
            layers = []
            pb = pg.get("pasteboard")
            if pb in comps:
                lvl = comps[pb]
                layers += _place(self.level(lvl), QTransform())
            for a in pg.get("artboards") or ():
                if a["kid"] in comps:
                    layers.append(self.frame(comps[a["kid"]], a.get("x", 0), a.get("y", 0)))
            base["layers"] = layers
            out.append((pid, base))
        return out

    def frame(self, lvl, x, y):
        """A frame's JSON: what the file had of it (its border, shadows, export settings...) but its name, place, size, fill and
        layers - its fill as the file had it while it is left as it was opened."""
        fid = lvl.get("free_id")
        orig = self.src.layers.get(fid) if self.src and fid else None
        self.skip = set()                                   # (a copy's fill layer, in another frame, is a layer of it)
        d = {k: copy.deepcopy(v) for k, v in (orig or {}).items() if k not in ("layers", "fill", "fills", "fillId")}
        d.setdefault("_t", "FRAME")
        d["id"] = self._id(fid)
        d["name"] = lvl.get("name") or "Frame"
        d.pop("pos", None)
        m = list(lunacy.matrix(orig)) if orig else [1, 0, 0, 0, 1, 0]
        m[2], m[5] = x, y
        d["transform"] = _matrix(_qt(m))
        d["size"] = [_num(lvl["width"]), _num(lvl["height"])]
        d.setdefault("breakMask", True)
        bg = f"{fid}{BG}"
        parts = _parts(lvl, self.t, self.fps).get(bg) if orig and self.src else None
        own = ("fill", "fills", "fillId", "border", "borders", "thickness", "radius", "opacity", "blendMode")
        if parts and self.src.sigs.get(bg) == _sig(parts[0], parts[1]) \
                or orig and not parts and self.src.fills.get(fid) == _board_sig(lvl) and f"{fid}{BG}" not in self.src.sigs:
            d.update({k: copy.deepcopy(orig[k]) for k in ("fill", "fills", "fillId") if k in orig})   # (as opened: as the file had it)
            self.skip.add(bg)
        else:
            for k in own:
                d.pop(k, None)
            self.board_paint(d, lvl)
        if lvl.get("design_effects"):
            self.lost(tr("畫板的效果（Lunacy 的畫框沒有這些）"), d["name"])
        if lvl.get("design_clip") is False:
            d["clipContent"] = False
        elif d.get("clipContent") is False:
            del d["clipContent"]
        if lvl.get("auto_layout"):
            self.lost(tr("自動排版的設定（圖層留在原位）"), d["name"])
        d["layers"] = _place(self.level(lvl), QTransform())
        return d

    def board_paint(self, d, lvl):
        """d (a frame's JSON) given the artboard's own paint: fill (a colour or a gradient), border, corner radius, opacity,
        blend mode (boardpaint)."""
        q = boardpaint.params(lvl)
        size = (lvl["width"], lvl["height"])
        if lvl.get("design_fill_on", True):
            if q.get("fill_type") == "gradient":
                d["fills"] = [_gradient(q, "fill", size)]
            else:
                d["fill"] = _hex(lvl.get("design_fill") or document.ARTBOARD_FILL)
                if q.get("fill_type") == "image":
                    self.lost(tr("畫板的圖片背景（存成它的顏色）"), d["name"])
        if q.get("stroke_on") and float(q.get("stroke", 0) or 0) > 0:
            pos = {"center": 0, "inside": 1, "outside": 2}.get(q.get("stroke_align", "center"), 0)
            if q.get("stroke_type") == "gradient":
                b = _gradient(q, "stroke", size)
                b.update(thickness=_num(float(q["stroke"])), pos=pos)
                d["borders"] = [b]
            else:
                d["borders"] = [{"color": _hex(q.get("stroke_color")), "thickness": _num(float(q["stroke"])), "pos": pos}]
        if float(q.get("radius", 0) or 0) > 0:
            d["radius"] = _num(float(q["radius"]))
        op = float(lvl.get("design_opacity", 1.0) if lvl.get("design_opacity") is not None else 1.0)
        if op < 1.0:
            d["opacity"] = _num(max(0.0, op))
        blend = lvl.get("design_blend", "normal")
        if blend in BLEND_OF and blend != "normal":
            d["blendMode"] = BLEND_OF[blend]

    def _id(self, want):
        if isinstance(want, str) and want and "+" not in want and BG not in want and want not in self.used:
            self.used.add(want)
            return want
        nid = new_id()
        self.used.add(nid)
        return nid

    # -- layers
    def level(self, lvl):
        """[_Out] of a level's layers (bottom first), its canvas px as the frame's."""
        return self.tracks(lvl["tracks"], lvl["width"], lvl["height"], self.t, QTransform(), lvl)

    def tracks(self, tracks, W, H, t_us, xf, lvl=None):
        found = _parts({"tracks": tracks, "width": W, "height": H}, t_us, self.fps, xf) if self.src else {}
        done = set()
        out = []
        for tr_ in tracks:
            if tr_.get("kind") == "audio":
                continue
            for c in sorted(tr_["clips"], key=lambda k: k["start_us"]):
                if c["type"] == "filter" or c.get("transform") is None or c.get("matte_only"):
                    continue
                if not render.on_frame(c, t_us, self.fps):
                    continue
                t = project.stepped(c, t_us - c["start_us"])
                world = render.clip_world(c, t, W, H) * xf
                key = c.get("free_id")
                if key in done or key in self.skip:
                    continue
                if key and key in found:
                    got = self.kept(key, found[key])
                    if got is not None:
                        done.add(key)
                        flags = _flags(tr_)
                        if flags != self.src.flags.get(key, flags):     # (hidden / locked here since: as it is now)
                            for o in got:
                                _set_flags(o.d, *flags)
                        out += got
                        continue
                self.beside = tracks                     # (the tracks of the level c is on: picture())
                got = self.clip(c, tr_, world, W, H, t, t_us, xf)
                if got is not None:
                    _set_flags(got.d, *_flags(tr_))
                    out.append(got)
        return out

    def kept(self, key, parts):
        """[_Out] of the Lunacy layers clips were made of, as the file had them, when nothing of them changed but where they
        are (they moved, turned or flipped together); else None - also when one of their ids (or of a layer in them) is
        already written: a copy of the layer made in KiaseDesign, written before it."""
        src = self.src
        clips, worlds = parts[0], parts[1]
        ids = key.split("+")
        if src.sigs.get(key) != _sig(clips, worlds) or any(i not in src.layers for i in ids) \
                or any(i in self.used for i in ids for i in _ids(src.layers[i])):
            return None
        then = src.where.get(key)
        if then is None:
            return None
        inv, ok = then.inverted()
        delta = inv * worlds[0]
        if not ok or not _rigid(delta):
            return None
        out = []
        for i in ids:
            d = copy.deepcopy(src.layers[i])
            m = _qt(src.at.get(i, lunacy.matrix(d))) * delta
            self._mark(d)
            for n in _pictures(d):
                if "images/" + n in src.files:
                    self.images["images/" + n] = src.files["images/" + n]
            out.append(_Out(d, m, [float(v) for v in d.get("size") or (0, 0)]))
        return out

    def _mark(self, d):
        self.used.update(_ids(d))

    def clip(self, c, track, world, W, H, t, t_us, xf):
        """An _Out of one clip written from what it is now, or None (it draws nothing); the Lunacy layer it was made of (one
        whose id it keeps) lends it what KiaseDesign has no say in (KEEP) and its name, unless the layer was renamed."""
        out = self._clip(c, track, world, W, H, t, t_us, xf)
        orig = self.src.layers.get(c.get("free_id")) if self.src and out is not None else None
        if orig is None or out.d.get("id") != orig.get("id"):
            return out
        d = out.d
        for k in KEEP:
            if k in orig and k not in d:
                d[k] = copy.deepcopy(orig[k])
        name = d.get("name") or lunacy.layer_name(orig)
        if orig.get("_t") == "INSTANCE":
            self.lost(tr("元件實例（變成一般群組）"), name)
        if orig.get("shadows") and d.get("_t") != "TEXT" or orig.get("blendMode") and "blendMode" not in d:
            self.lost(tr("陰影、混合模式（變成圖片）"), name)
        if any(k in orig for k in ("fillId", "borderId")) or any(isinstance(f, dict) and f.get("colorId")
                                                                for f in lunacy.fills_of(orig) + lunacy.borders_of(orig)):
            self.lost(tr("顏色變數的連結（留下顏色）"), name)
        made = {lunacy.layer_name(orig), (orig.get("text") or "")[:20]}     # (the names the importer gives it)
        if d.get("name") in made or c["type"] == "text" and not c.get("named"):    # (a text named by its words: still so)
            if "name" in orig:
                d["name"] = orig["name"]
            else:
                d.pop("name", None)
        return out

    def _clip(self, c, track, world, W, H, t, t_us, xf):
        name = project.clip_name(c)
        if _animated(c):
            self.lost(tr("動畫（只留目前這一格）"), name)
        why = self.why(c)
        if why:
            self.lost(tr("{why}（變成圖片）").format(why=why), name)
            return self.picture(c, W, H, t_us, xf)
        for what in _unwritten(c):
            self.lost(tr("{what}（不會存進 .free）").format(what=what), name)
        d = {"_t": "RECT", "id": self._id(c.get("free_id")), "name": name}
        op = float(curves.value((c.get("transform") or {}).get("opacity", 1.0), t))
        if op < 1:
            d["opacity"] = _num(max(0.0, op))
        blend = c.get("blend", "normal")
        if blend not in ("normal", "pass_through"):
            d["blendMode"] = BLEND_OF[blend]
        blur = next((e for e in c.get("effects") or [] if e.get("enabled", True)), None)
        if blur is not None:
            k = math.sqrt(abs(world.determinant())) or 1.0
            d["blur"] = {"radius": _num(float(blur["params"].get("radius", 0)) / lunacy.BLUR_SIZE / k)}
            if (c.get("backdrop") or {}).get("on"):
                d["blur"]["type"] = 3
        if project.is_group(c):
            return self.group(c, d, world, W, H, t)
        if c["type"] == "compound":
            return self.instance(c, d, world, W, H, t)
        if c.get("asset"):
            return self.shape(c, d, world, t)
        if c["type"] == "text":
            return self.text(c, d, world, W, H, t)
        return self.image(c, d, world, W, H, t)

    def why(self, c):
        """Why clip c cannot be written as Lunacy layers ("": it can)."""
        on = [e for e in c.get("effects") or [] if e.get("enabled", True)]
        if len(on) > 1 or on and on[0].get("filter") != lunacy.BLUR:
            return tr("效果")
        if c.get("mask") and (c["mask"].get("on", True) is not False) or c.get("mask_track"):
            return tr("遮罩")
        if c.get("blend", "normal") not in ("normal", "pass_through") and c["blend"] not in BLEND_OF:
            return tr("混合模式")
        if c.get("solid") or c.get("camera") or c.get("light"):
            return tr("立體")
        if project.is_group(c):
            m = c.get("matte") or {}
            if m.get("on") and not m.get("boolean"):
                return tr("遮罩")
            return ""
        a = c.get("asset")
        if a:
            if a.get("family") in ("particles", "grid") or float(a.get("fade", 0) or 0) > 0:
                return tr("這種圖形")
            if a.get("fill_type") == "image" or a.get("stroke_type") == "image" or a.get("dash"):
                return tr("這種填色或邊框")
            return ""
        if c["type"] == "text":
            s = c.get("text") or {}
            if s.get("shadow_on") or s.get("fill_type", "solid") not in ("solid", "gradient") or s.get("animators") or s.get("path") \
                    or s.get("stroke_on") or s.get("italic_deg"):
                return tr("文字效果")
            if s.get("ot_features"):
                return tr("OpenType 特性")
            return ""
        if c["type"] == "compound":
            return ""
        if c["type"] == "image":
            return ""
        return tr("不是圖形")

    def picture(self, c, W, H, t_us, xf):
        """An _Out of clip c drawn as it is drawn: a rectangle filled with its picture."""
        from . import vectorout
        plan = vectorout.Plan(W, H)
        vectorout._picture(self.root, plan, c, self.beside, W, H, t_us, xf, 1.0, PICTURE_DPI)
        if not plan.items:
            return None
        _kind, img, rect, pxf, _op = plan.items[0]
        name = self.add_image(_png(img))
        m, size = _boxed(QTransform().translate(rect.x(), rect.y()) * pxf, rect.width(), rect.height())
        d = {"_t": "RECT", "id": self._id(c.get("free_id")), "name": project.clip_name(c),
             "size": [_num(v) for v in size], "fills": [{"type": 4, "pattern": {"type": 2, "image": name}}]}
        return _Out(d, m, size)

    def add_image(self, data, ext="png"):
        name = hashlib.sha1(data).hexdigest() + "." + ext
        self.images["images/" + name] = data
        return name

    def group(self, c, d, world, W, H, t):
        inner = QTransform().translate(-W / 2, -H / 2) * world
        kids = self.tracks(c["tracks"], W, H, project.source_time(c, t), inner)
        m = c.get("matte") or {}
        if m.get("boolean"):
            d["_t"] = "SHAPE"
            first = True
            for k in kids:
                k.d.pop("fill", None)
                k.d.pop("fills", None)
                k.d["boolOp"] = 0 if first else BOOL_OF.get(m["boolean"], 0)
                first = False
            got = render.boolean_path(render.group_content(c, W, H), project.source_time(c, t), W, H, self.fps)
            if got:
                d["fill"] = _hex(got[1])
        else:
            d["_t"] = "GROUP"
        if not kids:
            return None
        pts = [q for k in kids for q in k.corners()]
        x0, y0 = min(q.x() for q in pts), min(q.y() for q in pts)
        x1, y1 = max(q.x() for q in pts), max(q.y() for q in pts)
        gm = QTransform.fromTranslate(x0, y0)
        d["size"] = [_num(x1 - x0), _num(y1 - y0)]
        d["layers"] = _place(kids, gm)
        return _Out(d, gm, [x1 - x0, y1 - y0])

    def instance(self, c, d, world, W, H, t):
        from kiasecut import components
        self.lost(tr("元件實例（變成一般群組）"), d["name"])
        comp = components.content(c, t)
        w2, h2 = max(comp["width"], 1), max(comp["height"], 1)
        k = min(W / w2, H / h2)
        inner = QTransform().translate(-w2 / 2, -h2 / 2) * QTransform().scale(k, k) * world
        kids = self.tracks(comp["tracks"], w2, h2, project.source_time(c, t), inner)
        if not kids:
            return None
        d["_t"] = "GROUP"
        pts = [q for kk in kids for q in kk.corners()]
        x0, y0 = min(q.x() for q in pts), min(q.y() for q in pts)
        x1, y1 = max(q.x() for q in pts), max(q.y() for q in pts)
        gm = QTransform.fromTranslate(x0, y0)
        d["size"] = [_num(x1 - x0), _num(y1 - y0)]
        d["layers"] = _place(kids, gm)
        return _Out(d, gm, [x1 - x0, y1 - y0])

    def shape(self, c, d, world, t):
        q = assets.at(c["asset"], t)
        fam = q.get("family")
        w, h = float(q.get("w") or 0), float(q.get("h") or 0)
        if fam == "empty" or w <= 0 and h <= 0:
            return None
        m, size = _boxed(QTransform().translate(-w / 2, -h / 2) * world, w, h)
        d["size"] = [_num(v) for v in size]
        sx = size[0] / w if w else 1.0
        self.paint(d, q, size, sx)
        if fam in ("solid", "gradient"):
            d["_t"] = "RECT"
        elif fam in ("rect", "line"):
            d["_t"] = "RECT"
            r = float(q.get("radius", 0) or 0) * sx
            if r > 0:
                d["points"] = [[0, 0, 0, _num(r)], [1, 0, 0, _num(r)], [1, 1, 0, _num(r)], [0, 1, 0, _num(r)]]
        elif fam == "ellipse" and float(q.get("arc_sweep", 100)) >= 100 and not float(q.get("ratio", 0) or 0):
            d["_t"] = "OVAL"
        else:
            subs = lunacy.qpath_subpaths(vector.parse_d(assets.outline_d(q, w, h)))
            if not subs:
                return None
            pts = [_points(s, w, h) for s in subs]
            if len(pts) == 1:
                d["_t"] = "PATH"
                d["points"] = pts[0]
                if not subs[0]["closed"]:
                    d["open"] = True
            else:
                d["_t"] = "SHAPE"
                d["layers"] = [{"_t": "PATH", "id": new_id(), "boolOp": 0 if i == 0 else 3, "size": list(d["size"]),
                                "points": p, **({} if s["closed"] else {"open": True})} for i, (s, p) in enumerate(zip(subs, pts))]
        return _Out(d, m, size)

    def paint(self, d, q, size, k):
        """d's fill and border of asset parameters q (size: the layer's px; k: layer px per asset px)."""
        fam = q.get("family")
        if fam == "solid":
            d["fill"] = _hex(q.get("color"))
            return
        if fam == "gradient":
            f = _gradient(q, "", size)
            d["fills"] = [f]
            return
        if q.get("fill", True) and fam not in ("line",) or fam == "line":
            if q.get("fill_type", "solid") == "gradient":
                d["fills"] = [_gradient(q, "fill", size)]
            else:
                d["fill"] = _hex(q.get("color"))
        if q.get("stroke_on") and float(q.get("stroke", 0) or 0) > 0:
            pos = {"center": 0, "inside": 1, "outside": 2}.get(q.get("stroke_align", "center"), 0)
            if q.get("stroke_type", "solid") == "gradient":
                b = _gradient(q, "stroke", size)
                b.update(thickness=_num(float(q["stroke"]) * k), pos=pos)
                d["borders"] = [b]
            else:
                d["border"] = _hex(q.get("stroke_color"))
                d["thickness"] = _num(float(q["stroke"]) * k)
                if pos:
                    d["linePos"] = pos

    def text(self, c, d, world, W, H, t):
        spec = textvars.clip_spec(c, t, render.TEXT_FIELDS, self.fps)
        bw, bh = textlayout.box_size(spec, H)
        orig = self.src.layers.get(c.get("free_id")) if self.src else None
        orig = orig if orig and orig.get("_t") == "TEXT" else None
        x0 = -bw / 2
        if orig is not None and spec.get("box_w"):          # (the importer's box is wider than Lunacy's: as wide as it was)
            align = spec.get("align", "left")
            wider = 1.0 if align == "justify" else 1.5 if not orig.get("behavior") else 1.03
            lw = bw / wider
            x0 = {"left": -bw / 2, "right": bw / 2 - lw}.get(align, -lw / 2)
            bw = lw
        m, size = _boxed(QTransform().translate(x0, -bh / 2) * world, bw, bh)
        k = size[0] / bw if bw else 1.0
        unit = textlayout.PX_PER_FONT_UNIT * H / 1080
        px = float(spec.get("size", 40)) * unit * k
        fpath = spec.get("font_path") or project.DEFAULT_FONT
        d.update({"_t": "TEXT", "size": [_num(v) for v in size], "text": spec.get("content", ""), "font": _ps_name(fpath),
                  "fontSize": _num(px), "fill": _hex(list(spec.get("color") or (1, 1, 1))[:3] + [1.0])})
        if spec.get("fill_type") == "gradient":           # (the letters painted with a gradient across the text's box)
            d["fills"] = [_gradient(textlayout.gradient_params(spec, "fill"), "fill", size)]
        if orig is not None:
            if "behavior" in orig:
                d["behavior"] = orig["behavior"]
        elif spec.get("box_w"):
            d["behavior"] = 1
        al = {"left": 0, "right": 1, "center": 2, "justify": 3}.get(spec.get("align", "left"), 0)
        if al:
            d["align"] = al
        va = {"top": 0, "middle": 1, "bottom": 2}.get(spec.get("valign", "top"), 0)
        if va:
            d["valign"] = va
        if spec.get("letter_spacing"):
            d["kerning"] = _num(float(spec["letter_spacing"]) * px)
        if spec.get("line_spacing"):
            d["lineHeight"] = _num((float(spec["line_spacing"]) + lunacy.line_height(fpath)) * px)
        styles = spec.get("styles") or []
        if styles:
            inl = []
            for s in styles:
                r = s.get("range") or [0, 0]
                a, b = _utf16(d["text"], r[0]), _utf16(d["text"], r[1]) - 1
                if b < a:
                    continue
                part = {"range": [a, b], "font": _ps_name(s.get("font_path") or fpath),
                        "fontSize": _num(float(s.get("size", spec.get("size", 40))) * unit * k)}
                if s.get("color"):
                    part["fill"] = _hex(list(s["color"])[:3] + [1.0])
                inl.append(part)
            if inl:
                d["inlines"] = inl
        return _Out(d, m, size)

    def image(self, c, d, world, W, H, t):
        media = c.get("media") or {}
        p = media.get("path") or ""
        bw, bh = project.picture_size(c, W, H, t=t)
        if bw <= 0 or bh <= 0:
            return None
        data, ext = _picture_bytes(p)
        if data is None:
            self.lost(tr("找不到的圖片"), d["name"])
            return None
        m, size = _boxed(QTransform().translate(-bw / 2, -bh / 2) * world, bw, bh)
        d.update({"_t": "RECT", "size": [_num(v) for v in size],
                  "fills": [{"type": 4, "pattern": {"type": 2, "image": self.add_image(data, ext)}}]})
        return _Out(d, m, size)


TEXT_UNWRITTEN = (("bg_on", "文字背景"), ("underline", "底線"), ("strike", "刪除線"), ("text_case", "大小寫"),
                  ("small_caps", "小型大寫"), ("script", "上下標"), ("baseline", "基線位移"), ("scale_h", "水平縮放"),
                  ("scale_v", "垂直縮放"), ("indent", "縮排"), ("space_before", "段前距離"), ("space_after", "段後距離"),
                  ("word_spacing", "詞距"), ("max_chars", "截斷"), ("max_lines", "截斷"), ("autofit", "自動縮字"),
                  ("reveal", "逐字顯示"))


def _unwritten(c):
    """What of clip c a Lunacy layer written of it has no room for (the clip is written all the same)."""
    out = []
    tf = c.get("transform") or {}
    if any(tf.get(k) for k in project.CORNERS) and not c.get("asset"):
        out.append(tr("個別圓角"))
    if c["type"] == "text":
        s = c.get("text") or {}
        for k, what in TEXT_UNWRITTEN:
            if k in s and s[k] != textlayout.DECOR[k] and tr(what) not in out:
                out.append(tr(what))
    return out


def _ids(d):
    """The ids of layer JSON d and of the layers in it."""
    out = [d.get("id")] if d.get("id") else []
    for ch in d.get("layers") or []:
        if isinstance(ch, dict):
            out += _ids(ch)
    return out


def _set_flags(d, hidden, locked):
    """Layer JSON d hidden / locked as said (Lunacy's way of each: "hidden" / "visible" false, "locked")."""
    if hidden:
        if not lunacy.hidden(d):
            d["hidden"] = True
    else:
        d.pop("hidden", None)
        if d.get("visible") is False:
            del d["visible"]
    if locked:
        d["locked"] = True
    else:
        d.pop("locked", None)


def _animated(c):
    tf = c.get("transform") or {}
    if any(curves.is_animated(v) for v in tf.values()):
        return True
    a = c.get("asset") or {}
    return any(curves.is_animated(v) for v in a.values())


def _pictures(d):
    """The images/ names layer JSON d (and what is in it) is filled with."""
    out = []
    for f in (d.get("fills") or []) + (d.get("borders") or []):
        pat = f.get("pattern") if isinstance(f, dict) and isinstance(f.get("pattern"), dict) else {}
        n = pat.get("image") or (f.get("image") if isinstance(f, dict) else None)
        if isinstance(n, str) and n:
            out.append(n)
    for ch in d.get("layers") or []:
        out += _pictures(ch)
    return out


def _points(sub, w, h):
    """Lunacy points (fractions of the w x h box: [x, y] where straight, [x, y, mode, 0, out x, out y, in x, in y] with
    handles - where they are, not offsets) of a subpath {"nodes": [[x, y, in dx, in dy, out dx, out dy]...]}."""
    w, h = w or 1.0, h or 1.0
    out = []
    for n in sub["nodes"]:
        x, y, ix, iy, ox, oy = (float(v) for v in n[:6])
        if not (ix or iy or ox or oy):
            out.append([_num(x / w), _num(y / h)])
            continue
        smooth = abs(ix * oy - iy * ox) < 1e-6 * max(1.0, math.hypot(ix, iy) * math.hypot(ox, oy)) and ix * ox + iy * oy <= 0
        out.append([_num(x / w), _num(y / h), 3 if smooth else 4, 0, _num((x + ox) / w), _num((y + oy) / h),
                    _num((x + ix) / w), _num((y + iy) / h)])
    return out


GRADIENT_TYPE = {v: k for k, v in lunacy.GRADIENT_KINDS.items()}


def _gradient(q, pre, size):
    """A Lunacy gradient fill of KiaseCut's asset parameters q (pre "fill" / "stroke"; "" for a gradient asset) over a layer of
    size px (assets.gradient_geo: its own ends / ellipse, or the plain one's - linear at its angle across the box, radial from the
    middle to the corners, angular / diamond round the middle)."""
    w, h = size
    gtype, g6, st = assets.gradient_geo(q, pre, w or 1, h or 1)
    out = []
    for pos, col in sorted(st, key=lambda s: s[0]):
        e = {"color": _hex(col)}
        if float(pos):
            e["pos"] = _num(pos)
        out.append(e)
    g = {"from": [_num(g6[0]), _num(g6[1])], "to": [_num(g6[2]), _num(g6[3])]}
    if gtype != "linear":
        g = {"type": GRADIENT_TYPE[gtype], **g, "side": [_num(g6[4]), _num(g6[5])]}
    g["stops"] = out
    return {"type": 1, "color": out[0]["color"], "gradient": g}


def _utf16(text, i):
    """The UTF-16 index of Python index i of text (Lunacy counts UTF-16 units)."""
    return len(text[:max(0, i)].encode("utf-16-le")) // 2


_PS = {}


def _ps_name(path):
    """The PostScript name of font file path ("file" or "file|face"); a missing font ("Name.ttf") its stem."""
    if path in _PS:
        return _PS[path]
    file, face = fonts.split(path)
    name = None
    for n, f in lunacy._ps_names(file).items():
        if f == face:
            name = n
            break
    if not name:
        name = os.path.splitext(os.path.basename(file))[0]
    _PS[path] = name
    return name


def _png(img):
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def _picture_bytes(path):
    """(bytes, extension) of a picture file as Lunacy takes it (PNG / JPEG as they are, anything else as PNG), or (None, None)."""
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    if ext in ("png", "jpg", "jpeg"):
        try:
            with open(path, "rb") as fh:
                return fh.read(), ("jpg" if ext == "jpeg" else ext)
        except OSError:
            return None, None
    img = QImage(path)
    if img.isNull():
        from kiasecut import svgimage
        if svgimage.is_svg(path):
            w, h = svgimage.size(path) or (0, 0)
            img = svgimage.raster(path, max(1, round(w * 2)), max(1, round(h * 2))) if w and h else QImage()
    if img.isNull():
        return None, None
    return _png(img), "png"


def _preview(root):
    """preview.webp: the first artboard, its longer side 512 px at most (bytes), or None."""
    try:
        img = document.preview(root)
    except Exception:                                      # (no preview is no reason not to save)
        img = None
    if img is None or img.isNull():
        return None
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "WEBP", 80)
    return bytes(buf.data()) or None


def prepare(root, src=None):
    """root's pages as Lunacy's (src: the Source it was opened from - what is kept of it): a Writer whose losses say what is
    not kept as it is; save(path, root, it) writes them."""
    w = Writer(root, src)
    w.made = w.pages()
    return w


def write(path, root, src=None):
    """Save root as the .free file path (src: the Source it was opened from). The losses."""
    return save(path, root, prepare(root, src))


def save(path, root, w):
    """Write prepare()'s w as the .free file path (never half: a file of its own first; a link: the file it links to;
    read-only: PermissionError). Its losses."""
    path = os.path.realpath(os.path.abspath(path))
    if os.path.exists(path) and not os.access(path, os.W_OK):
        raise PermissionError(13, os.strerror(13), path)
    src, pages = w.src, w.made
    doc = dict(src.document) if src else {"id": new_id()}
    doc["pages"] = [pid for pid, _ in pages]
    meta = dict(src.meta) if src else dict(META)
    files = {}
    for pid, pg in pages:
        files[f"pages/{pid}.json"] = json.dumps(pg, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    files["document.json"] = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    files.update(w.images)
    if src:
        for n, data in src.files.items():
            files.setdefault(n, data)
    files["meta.json"] = json.dumps(meta, separators=(",", ":")).encode("utf-8")
    pv = _preview(root)
    if pv:
        files["preview.webp"] = pv
    tmp = path + ".part"
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for n, data in files.items():
                z.writestr(n, data, zipfile.ZIP_STORED if n.startswith("images/") else zipfile.ZIP_DEFLATED)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return w.losses


def is_free(path):
    return bool(path) and str(path).lower().endswith(EXT)
