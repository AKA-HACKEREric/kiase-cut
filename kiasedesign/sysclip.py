"""KiaseDesign's clipboard on the system's: what Ctrl+C puts there and what Ctrl+V finds.

A copy puts three things on the system clipboard at once (Data):

- `application/x-kiase-layers` (MIME): clipboard.py's payload as JSON, with what made it ("source": KiaseDesign / KiaseCut) -
  layers, artboards or a style. Another KiaseDesign (and KiaseCut) reads it; in this program the payload itself is used (it
  still knows the compounds it was copied from), but only while it is what the system clipboard holds: whatever was copied
  last, here or in any program, is what a paste gets.
- `image/png`: the picture at its own size (@1x) - a whole artboard on its fill, or the copied layers alone on nothing, as
  big as the box round them;
- `image/svg+xml`: the same as vectors (vectorout: what cannot stay a vector is a picture in it, as in 匯出 SVG).

The two pictures are drawn when a program asks for them (QMimeData.retrieveData), not when Ctrl+C is pressed: a thousand
layers are copied as quickly as before.

PySide crashes at exit while the clipboard still holds a QMimeData made here (kiasecut/ui/systempaste.py): release() takes
it back - at exit, and when the window shuts down.
"""
import atexit
import json

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, QRectF
from PySide6.QtGui import QColor, QGuiApplication

from kiasecut import edit

from . import clipboard, document

MIME = "application/x-kiase-layers"
PNG, SVG = "image/png", "image/svg+xml"
SOURCE = "KiaseDesign"
VERSION = 1


# -- the payload as JSON -------------------------------------------------------------------------------------------------
def _stored_clips(p):
    """An edit.copy_clips payload without what only this program can use (the compounds themselves)."""
    return dict(p, items=[dict(it, compound=None) for it in p["items"]], live={})


def to_json(payload, source=SOURCE):
    """payload (clipboard.py's: layers, artboards, a style) as bytes for the system clipboard."""
    p = dict(payload)
    if p.get("clips"):
        p["clips"] = _stored_clips(p["clips"])
    if p.get("boards"):
        p["boards"] = [dict(b, clips=_stored_clips(b["clips"])) if b.get("clips") else b for b in p["boards"]]
    return json.dumps({"version": VERSION, "source": source, "payload": p}, ensure_ascii=False).encode("utf-8")


def from_json(data):
    """The payload of to_json's bytes (its "source" on it), or None when they are not one this program knows."""
    try:
        got = json.loads(bytes(data).decode("utf-8"))
        p = got["payload"]
        if not isinstance(p, dict) or p.get("kind") not in ("layers", "artboards", "style") or int(got.get("version", 0)) > VERSION:
            return None
    except (ValueError, KeyError, TypeError, UnicodeError):
        return None
    p["source"] = got.get("source") or ""
    return p


# -- what is copied as pictures ----------------------------------------------------------------------------------------------
def scene(payload):
    """(root, level id, crop, fill) - a document of its own holding what payload holds, as it looked: the first artboard
    copied (crop None, fill: its colour or None), or the copied layers on a level as big as theirs (crop: the box round
    them, QRectF; None when they have none)."""
    if payload["kind"] == "artboards":
        b = payload["boards"][0]
        root, kid = document.new(tuple(b["size"]))
        lvl = root["compounds"][kid]
        edit.ROOTS.append(root)
        try:
            if b.get("clips"):
                (clips,) = clipboard.bring_masters(root, [b["clips"]], payload.get("masters"))
                b = dict(b, clips=clips)
            document.fill_level(root, lvl, b)
        finally:
            edit.ROOTS.pop()
        fill = QColor(lvl.get("design_fill", document.ARTBOARD_FILL)) if lvl.get("design_fill_on", True) else None
        return root, kid, None, fill
    root, kid = document.new(tuple(payload["size"]))
    edit.ROOTS.append(root)
    try:
        made = clipboard.paste_layers(root, payload, kid, same=True)
    finally:
        edit.ROOTS.pop()
    lvl = root["compounds"][kid]
    lvl["design_fill_on"] = False
    ext = document.extents(document.boxes(lvl, 0, only={c["id"] for c in made}))
    if ext is None:
        return root, kid, None, None
    import math
    l, t = math.floor(ext[0]), math.floor(ext[1])
    return root, kid, QRectF(l, t, max(1, math.ceil(ext[2]) - l), max(1, math.ceil(ext[3]) - t)), None


def picture(payload):
    """What was copied as a QImage at its own size (@1x): an artboard on its fill, layers on nothing."""
    root, kid, crop, _fill = scene(payload)
    if crop is not None:                                 # (the level made as big as the box: layers past its edge are whole)
        edit.ROOTS.append(root)
        try:
            document.resize_artboard(root, kid, (crop.width(), crop.height()), at=(crop.x(), crop.y()))
        finally:
            edit.ROOTS.pop()
    return document.picture(root, kid, fill=payload["kind"] == "artboards")


def svg(payload, dpi=144):
    """What was copied as an SVG document (its text), as 匯出 SVG writes it."""
    from . import vectorout
    root, kid, crop, fill = scene(payload)
    return vectorout.svg_text(vectorout.plan(root, root["compounds"][kid], None, 0, fill, dpi), crop)


def _png(img):
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return QByteArray(buf.data())


class Data(QMimeData):
    """What a copy puts on the system clipboard: the payload (MIME) and, drawn when asked for, its PNG and its SVG."""

    def __init__(self, payload):
        super().__init__()
        self.payload = payload
        self.pictures = payload.get("kind") in ("layers", "artboards")
        self._made = {}
        self.setData(MIME, QByteArray(to_json(payload)))

    def formats(self):
        return [MIME] + ([PNG, SVG] if self.pictures else [])

    def hasFormat(self, fmt):
        return fmt in self.formats()

    def retrieveData(self, fmt, kind):
        if self.pictures and fmt in (PNG, SVG):
            if fmt not in self._made:
                try:
                    self._made[fmt] = _png(picture(self.payload)) if fmt == PNG else QByteArray(svg(self.payload).encode("utf-8"))
                except Exception:                       # (a picture that cannot be drawn: the layers are still pasted here)
                    self._made[fmt] = QByteArray()
            return self._made[fmt]
        return super().retrieveData(fmt, kind)


def put(payload):
    """payload copied: the system clipboard holds it now, in place of what it held."""
    QGuiApplication.clipboard().setMimeData(Data(payload))
    atexit.unregister(release)
    atexit.register(release)


def get(md=None):
    """The payload the system clipboard (or clipboard data md) holds - the very one put() was given when it was copied in
    this program - or None: something else was copied since, or nothing."""
    if md is None:
        md = QGuiApplication.clipboard().mimeData()
    if md is None:
        return None
    if isinstance(md, Data):
        return md.payload
    if md.hasFormat(MIME):
        return from_json(md.data(MIME))
    return None


def put_text(text):
    """Words copied (複製為 CSS / SVG)."""
    QGuiApplication.clipboard().setText(text)


def release():
    """The clipboard no longer holds what this program made for it (see the module notes)."""
    if QGuiApplication.instance() is not None:
        md = QGuiApplication.clipboard().mimeData()
        if isinstance(md, Data):
            QGuiApplication.clipboard().clear()


# -- KiaseCut <-> KiaseDesign ----------------------------------------------------------------------------------------------
KIASECUT = "KiaseCut"
NOT_DRAWN = ("video", "audio")                           # clip types a still picture has no use for


def from_kiasecut(clips, size, sets=None):
    """The bytes KiaseCut offers of clips it copied (edit.copy_clips' payload; size: their level's canvas): a layers
    payload, the components they show as its masters."""
    from kiasecut import components
    kept = clips.get("compounds") or {}
    named = {k: v.get("name") or "" for k, v in kept.items() if components.is_component(v)}
    used = {(v.get("variant") or {}).get("set") for k, v in kept.items() if k in named}
    masters = {"compounds": kept, "components": named, "sets": {k: v for k, v in (sets or {}).items() if k in used}} if named else None
    return to_json({"kind": "layers", "doc": None, "level": None, "page": None, "size": [size[0], size[1]], "origin": [0, 0],
                    "pasteboard": False, "clips": clips, "flags": {}, "masters": masters}, KIASECUT)


def for_design(payload):
    """(payload, how many clips were left out) of what KiaseCut copied, as KiaseDesign can take it: videos and sounds are
    left out (texts, shapes, pictures, groups and compound clips stay, with their keyframes; a paste puts them all on the
    one frame a static level has). The payload is None when nothing is left."""
    clips = payload["clips"]
    keep = [it for it in clips["items"] if it.get("kind") != "audio" and it["clip"].get("type") not in NOT_DRAWN]
    left = len(clips["items"]) - len(keep)
    if not keep:
        return None, left
    return dict(payload, clips=dict(clips, items=keep)), left


def _into_media(path, media_dir):
    """A picture kept in KiaseDesign's cache, copied into the KiaseCut project's Media folder (as importers/kdesign.py
    does for a linked file); any other path as it is."""
    import os
    import shutil

    from . import kdesign
    if not isinstance(path, str) or not path or os.path.dirname(os.path.abspath(path)) != os.path.abspath(kdesign.assets_dir()):
        return path
    dest = os.path.join(media_dir, "KiaseDesign")
    to = os.path.join(dest, os.path.basename(path))
    if not os.path.isfile(to) and os.path.isfile(path):
        os.makedirs(dest, exist_ok=True)
        shutil.copyfile(path, to + ".tmp")
        os.replace(to + ".tmp", to)
    return to.replace("\\", "/") if os.path.isfile(to) else path


def into_kiasecut(root, container, payload, at_us, media_dir):
    """(inside an edit of a KiaseCut project) What KiaseDesign copied, as 靜態複合片段 shown at at_us on new tracks on top of
    container: each artboard one - as big as it, with its name, over its fill - or the copied layers together - as big
    as the box round them, named by the first. The layers stay as they are (keyframes, LFOs, effects); a component comes
    along unless the project has it (one holding a layer of it). The new clips."""
    from kiasecut import assets, library, project
    jobs = [dict(payload, boards=[b]) for b in payload["boards"]] if payload["kind"] == "artboards" else [payload]
    comps = root["compounds"]
    out = []
    for job in jobs:
        s_root, s_kid, crop, fill = scene(job)
        lvl = s_root["compounds"][s_kid]
        if job["kind"] == "layers":
            if crop is None:
                continue
            edit.ROOTS.append(s_root)
            try:
                document.resize_artboard(s_root, s_kid, (crop.width(), crop.height()), at=(crop.x(), crop.y()))
            finally:
                edit.ROOTS.pop()
        order = edit.layers(lvl)
        name = job["boards"][0]["name"] if job["kind"] == "artboards" else (order[0].get("name") if order else "")
        before = set(comps)
        kid = edit.add_compound(root, static=True, size=(lvl["width"], lvl["height"]))
        comp = comps[kid]
        if name:
            comp["name"] = name
        if order:
            p = _stored_clips(edit.copy_clips(lvl, [c["id"] for c in order]))
            (p,) = clipboard.bring_masters(root, [p], clipboard.masters_of(s_root, [p]), pages=False)
            made = edit.paste_clips(root, comp, p, 0)
            edit.flatten_static(comp, root["fps"])
            edit.set_layer_order(comp, [c["id"] for c in made])
        if fill is not None:                             # (an artboard's fill is KiaseDesign's own: here a layer under the others)
            a = assets.make(assets.get("solid.custom"), fill.name(), None, lvl["width"], lvl["height"])
            c = library.clip_from(assets.item(a, assets.store(media_dir, a)), 0)
            c.update(asset=a, id=edit.new_clip_id(), name="背景")
            comp["tracks"].insert(0, {"id": edit.new_track_id(comp), "kind": "video", "name": "背景", "clips": [c]})
            edit.flatten_static(comp, root["fps"])
        project.link(root)
        new = {k: comps[k] for k in set(comps) - before}
        library.map_paths({"compounds": new}, lambda path, _role=None, _clip=None: _into_media(path, media_dir))
        for k in new:                                    # (built-in shapes: their pictures among this project's media)
            for t in comps[k]["tracks"]:
                for c in t["clips"]:
                    if c.get("asset") and not (c.get("media") or {}).get("path", "").startswith(media_dir):
                        w, h = assets.size_at(c["asset"], 0)
                        c["media"] = {"path": assets.store(media_dir, assets.normalize(c["asset"])), "width": w, "height": h}
        out.append(edit.place_compound(root, container, kid, None, at_us))
    project.link(root)
    return out
