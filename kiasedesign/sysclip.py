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

The picture is never bigger than PICTURE_MAX px on its longer side (two layers far apart, a huge artboard: a clipboard
manager that asks for it after every copy waits for a picture it can hold). Programs that read only the system's own picture
format (Windows: Paint, Word...) get it through Qt's (application/x-qt-image).

When the window goes (release(): its shutdown) what was copied stays on the clipboard - to paste in KiaseCut, in
another KiaseDesign, in any program, as a clipboard manager keeps it - but nothing is drawn any more: only what was drawn by
then is offered with the payload.
"""
import atexit
import json

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, QRectF
from PySide6.QtGui import QGuiApplication

from kiasecut import edit

from . import clipboard, document

MIME = "application/x-kiase-layers"
PNG, SVG = "image/png", "image/svg+xml"
QT_IMAGE = "application/x-qt-image"                      # (Qt's own picture: what becomes the system's bitmap on Windows)
PICTURE_MAX = 4096
SOURCE = "KiaseDesign"
VERSION = 1


# -- the payload as JSON -------------------------------------------------------------------------------------------------
def _stored_clips(p):
    """An edit.copy_clips payload without what only this program can use (the compounds themselves, the project they are from)."""
    return dict({k: v for k, v in p.items() if k not in ("from", "vfx_of")}, items=[dict(it, compound=None) for it in p["items"]], live={})


def to_json(payload, source=SOURCE):
    """payload (clipboard.py's: layers, artboards, a style) as bytes for the system clipboard."""
    p = {k: v for k, v in payload.items() if k != "vfx_of"}      # (a style's)
    if p.get("masters"):
        p["masters"] = {k: v for k, v in p["masters"].items() if k != "vfx_of"}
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
    copied (crop None, fill: the artboard - its own paint, vectorout.Plan's fill), or the copied layers on a level as big as theirs (crop: the box round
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
        return root, kid, None, lvl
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
    lvl = root["compounds"][kid]
    longest = PICTURE_MAX if max(lvl["width"], lvl["height"]) > PICTURE_MAX else None
    return document.picture(root, kid, longest, fill=payload["kind"] == "artboards")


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
        self.frozen = False             # (the window is gone: nothing more is drawn - freeze())
        self._made = {}
        self.setData(MIME, QByteArray(to_json(payload)))

    def formats(self):
        if not self.pictures:
            return [MIME]
        if self.frozen:
            return [MIME] + [f for f in (PNG, SVG) if self._made.get(f)] + ([QT_IMAGE] if self._made.get(PNG) else [])
        return [MIME, PNG, SVG, QT_IMAGE]

    def hasFormat(self, fmt):
        return fmt in self.formats()

    def freeze(self):
        """Only what is drawn already is offered from now on (the window that drew it is gone)."""
        self.frozen = True

    def _picture(self, fmt):
        if fmt not in self._made:
            if self.frozen:
                return QByteArray()
            try:
                self._made[fmt] = _png(picture(self.payload)) if fmt == PNG else QByteArray(svg(self.payload).encode("utf-8"))
            except Exception:                           # (a picture that cannot be drawn: the layers are still pasted here)
                self._made[fmt] = QByteArray()
        return self._made[fmt]

    def retrieveData(self, fmt, kind):
        if self.pictures and fmt in (PNG, SVG):
            return self._picture(fmt)
        if self.pictures and fmt == QT_IMAGE:
            from PySide6.QtGui import QImage
            return QImage.fromData(self._picture(PNG), "PNG")
        return super().retrieveData(fmt, kind)


def put(payload):
    """payload copied: the system clipboard holds it now, in place of what it held."""
    QGuiApplication.clipboard().setMimeData(Data(payload))
    atexit.unregister(_at_exit)
    atexit.register(_at_exit)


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
    """The window that copied is going: what it copied stays on the clipboard, but nothing more is drawn for it (see the
    module notes)."""
    if QGuiApplication.instance() is not None:
        md = QGuiApplication.clipboard().mimeData()
        if isinstance(md, Data):
            md.freeze()


def _at_exit():
    """PySide crashes at exit while the clipboard still holds a QMimeData made here (kiasecut/ui/systempaste.py): taken back
    when Python ends with the application still there (a test; the program has let its application go by then)."""
    if QGuiApplication.instance() is not None:
        md = QGuiApplication.clipboard().mimeData()
        if isinstance(md, Data):
            QGuiApplication.clipboard().clear()


# -- KiaseCut <-> KiaseDesign ----------------------------------------------------------------------------------------------
KIASECUT = "KiaseCut"
NOT_DRAWN = ("video", "audio")                           # clip types a still picture has no use for


def from_kiasecut(clips, size, sets=None, tracks=None):
    """The bytes KiaseCut offers of clips it copied (edit.copy_clips' payload; size: their level's canvas; tracks: its
    tracks' ids, the bottom one first): a layers payload - the clips in layer order, the top track's first, as KiaseDesign's
    own copies are - the components they show as its masters."""
    from kiasecut import components
    if tracks:
        pos = {tid: i for i, tid in enumerate(tracks)}
        clips = dict(clips, items=sorted(clips["items"], key=lambda it: (-pos.get(it.get("track"), -1), it["clip"]["start_us"])))
    kept = clips.get("compounds") or {}
    named = {k: v.get("name") or "" for k, v in kept.items() if components.is_component(v)}
    used = {(v.get("variant") or {}).get("set") for k, v in kept.items() if k in named}
    masters = {"compounds": kept, "components": named, "sets": {k: v for k, v in (sets or {}).items() if k in used},
               "vfx_nodes": clips.get("vfx_nodes")} if named else None
    return to_json({"kind": "layers", "doc": None, "level": None, "page": None, "size": [size[0], size[1]], "origin": [0, 0],
                    "pasteboard": False, "clips": clips, "flags": {}, "masters": masters}, KIASECUT)


def for_design(payload):
    """(payload, how many clips were left out) of what KiaseCut copied, as KiaseDesign can take it: videos and sounds are
    left out (texts, shapes, pictures, groups and compound clips stay, with their keyframes; a paste puts them all on the
    one frame a static level has). The payload is None when nothing is left."""
    import copy
    clips = payload["clips"]
    keep = [it for it in clips["items"] if it.get("kind") != "audio" and it["clip"].get("type") not in NOT_DRAWN]
    left = len(clips["items"]) - len(keep)
    if not keep:
        return None, left
    inside = copy.deepcopy(clips.get("compounds") or {})
    for comp in inside.values():                         # (in groups and compound clips too)
        for t in comp.get("tracks") or []:
            gone = [c for c in t.get("clips") or [] if t.get("kind") == "audio" or c.get("type") in NOT_DRAWN]
            left += len(gone)
            t["clips"] = [c for c in t.get("clips") or [] if not any(c is g for g in gone)]
    return dict(payload, clips=dict(clips, items=keep, compounds=inside)), left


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
            p = _stored_clips(edit.copy_clips(lvl, [c["id"] for c in order], s_root))
            (p,) = clipboard.bring_masters(root, [p], clipboard.masters_of(s_root, [p]), pages=False)
            made = edit.paste_clips(root, comp, p, 0)
            edit.flatten_static(comp, root["fps"])
            edit.set_layer_order(comp, [c["id"] for c in made])
        if fill is not None:                             # (an artboard's fill and outline are KiaseDesign's own: here layers)
            from kiasecut.importers.kdesign import board_assets
            under, over = board_assets(fill)
            for a, top, layer in ((under, False, "背景"), (over, True, "邊框")):
                if a is None:
                    continue
                c = library.clip_from(assets.item(a, assets.store(media_dir, a)), 0)
                c.update(asset=a, id=edit.new_clip_id(), name=layer)
                tr_ = {"id": edit.new_track_id(comp), "kind": "video", "name": layer, "clips": [c]}
                comp["tracks"].insert(len(comp["tracks"]) if top else 0, tr_)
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
