"""KiaseDesign files (.kdesign) in a KiaseCut project: an artboard becomes a 靜態複合片段 whose layers are clips of their
own, and stays in step with its file (as After Effects keeps an Illustrator file imported with its layers). Core: no widget.

What a linked compound holds (`comp["kdesign"]`, the link):

    file       the .kdesign: relative to the project folder when it is inside it, else absolute (file_of)
    artboard   the artboard's id in the file
    hash, mtime, size   of the file as it was when last read (state)
    frame      the frame the file freezes its time-varying effects at (carried; a static compound draws its first frame)
    layers     {layer id in the file: {"clip": the layer as it was brought in, "track": its track's, "in": the file's
               compound it was in}} - the snapshot the next update compares with
    comps      {compound id in the file: {"kid": its compound here, "base": its own values as brought in, "order": [layer
               ids, the bottom one first]}} - the artboard itself and every compound its layers show (the groups' content)

and each clip made of a layer: `clip["design"] = {"id": the layer's id in the file}`. A layer's id never changes in the file
(kiasedesign/document.py); the clip's own id is the project's (they are unique across a project), so a layer is found by
that mark, never by its name. A copy of such a clip inside the same compound is KiaseCut's own (the first one found is
the layer).

Updating (merge) is three-way, for every layer and every value of it: `base` (the snapshot), `mine` (the clip now) and
`theirs` (the layer in the file now, brought in the same way):

    mine == base          the file's value is taken                       (nothing was changed here)
    theirs == base        KiaseCut's stays                                (the file did not change it)
    both changed          dicts (transform, text, asset, ...) are merged value by value, the effects one by one (by their
                          ids, an effect's parameters one by one); anything else: KiaseCut's stays
    a curve (keyframes)   is one value, here and in the file: a number given keyframes here is "changed here", one given
                          keyframes in the file is the file's new value

A value is opaque: whatever the file holds for it - a number, a keyframed curve, an expression, an LFO - is the file's
value of it, taken or left whole (a .kdesign may carry animation on its layers); so are when and how long a layer plays
(start_us, duration_us, ...) and every key this program does not know. Nothing of a layer is flattened or left out. Only
made_here leaves the timing out of "changed here": a static compound re-times its layers by itself the next time it is
edited (edit.flatten_static), which is no work of the user's. A layer new in the file is added on a track of its own right
above the layer it is above in the file (one that lasts its whole compound there lasts the whole compound here); one the
file no longer has is removed - unless its clip differs from the snapshot (made_here says in what) and the caller asks
to keep it (doomed lists them): it then stays as an ordinary clip (its mark taken off), with the groups it is in. A layer
deleted here stays deleted. A layer moved to another group, or the layers' order changed in the file, is followed while
they are here as they were brought in. A group's content is merged the same way (it is a compound of the file).

The artboard's fill is a layer of its own under the others (layer id FILL_ID: a 純色, or a 矩形 painted as the artboard is - a
gradient, a picture, rounded corners: board_assets), its outline (邊框) one over them (STROKE_ID); its 剪輯內容 switch and the frozen
frame are carried as data (design_clip, link["frame"]): a compound always cuts at its canvas and a static one draws
frame 0, which is what KiaseDesign draws today too. The pasteboard is never read. The file's colour variables are not
brought in: a layer's link to one (clip["links"], by name) is carried as it is and the layer shows its own value.

kiasedesign imports kiasecut, not the other way round: kiasedesign.kdesign is imported here only when a file is read
(_kd), so a project without a link never loads it.
"""
import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import uuid

from .. import assets, edit, library, project
from ..i18n import N_, tr

EXT = ".kdesign"
KEY = "kdesign"                        # on a compound: the link
MARK = "design"                        # on a clip: {"id": the layer's id in the file}
FOLDER = "KiaseDesign"                 # in the project's Media folder: the pictures the layers use
FILL_ID = "@fill"                      # the layer id of an artboard's fill
STROKE_ID = "@stroke"                  # ... and of its outline
BOARD_PAINT = ("fill_type", "fill_color2", "fill_stops", "fill_gtype", "fill_angle", "fill_ggeo", "fill_image", "fill_scale", "fill_seed",
               "fill_z", "stroke_on", "stroke_type", "stroke_color", "stroke_color2", "stroke_stops", "stroke_gtype", "stroke_angle",
               "stroke_ggeo", "stroke_image", "stroke_scale", "stroke_seed", "stroke_z", "stroke", "stroke_align", "stroke_dash",
               "stroke_dash_len", "stroke_dash_gap", "stroke_dash_offset", "stroke_cap", "join", "radius")


def board_assets(comp):
    """(fill, outline) of a KiaseDesign artboard as built-in asset parameters its size (assets.normalize), each None when it has
    none: a 純色 when its paint is only a colour (design_fill), else a 矩形 painted as its design_paint says - the fill without
    the outline, the outline without the fill."""
    w, h = comp.get("width") or 1920, comp.get("height") or 1080
    d = {k: v for k, v in (comp.get("design_paint") or {}).items() if k in BOARD_PAINT}
    on = comp.get("design_fill_on", True)
    colour = comp.get("design_fill") or "#ffffff"
    if d.get("fill_type", "solid") == "solid" and not float(d.get("radius", 0) or 0):
        fill = assets.make(assets.get("solid.custom"), colour, None, w, h) if on else None
    else:
        fill = assets.normalize(dict(d, key="shape.rect", family="rect", w=w, h=h, color=colour, fill=True, stroke_on=False)) if on else None
    outline = None
    if d.get("stroke_on") and float(d.get("stroke", 0) or 0) > 0:
        outline = assets.normalize(dict(d, key="shape.rect", family="rect", w=w, h=h, color=colour, fill=False))
    return fill, outline
US = 1_000_000
OWN = ("id", MARK)                                                       # a clip's own here: never compared, never taken
TIMING = ("start_us", "duration_us", "source_start_us", "fade_in_us", "fade_out_us")    # merged like any value, but not "made here" (made_here)
COMP_OWN = ("tracks", "static", KEY)                                   # a compound's own here
_NO = object()


class Unreadable(Exception):
    """A linked file that cannot be used: kind "missing", "too_new", "damaged" or "gone" (the artboard is no longer in it)."""

    def __init__(self, kind, path, detail=""):
        super().__init__(detail or kind)
        self.kind, self.path = kind, path


class Doc:
    """A .kdesign file as read: its path, the document (a KiaseCut-shaped project root) and what the file was then."""

    def __init__(self, path, root, digest, mtime, size):
        self.path, self.root, self.hash, self.mtime, self.size = path, root, digest, mtime, size


class Report:
    """What a merge did: the names of the layers added, removed and kept (as ordinary clips), how many it changed."""

    def __init__(self):
        self.added, self.removed, self.kept, self.changed = [], [], [], 0


# -- the links of a project -------------------------------------------------------------------------------------------
def has_links(proj):
    """Whether the project holds a linked compound at all (the one question a project without one is ever asked)."""
    return any(KEY in comp for comp in (proj.get("compounds") or {}).values())


def links(proj):
    """[(compound id, its link)] of the linked compounds."""
    return [(kid, comp[KEY]) for kid, comp in (proj.get("compounds") or {}).items() if isinstance(comp.get(KEY), dict)]


def link_of(proj, kid):
    link = ((proj.get("compounds") or {}).get(kid) or {}).get(KEY)
    return link if isinstance(link, dict) else None


def is_file(path):
    return isinstance(path, str) and path.lower().endswith(EXT)


def file_of(link, folder):
    """The linked file's path (folder: the project's folder, or None for a project not saved yet)."""
    p = link.get("file") or ""
    return project.to_abs(p, folder) if folder and not project.is_abs(p) else p


def stored_path(path, folder):
    """How a link names file path: relative to the project folder when it is inside it."""
    path = os.path.abspath(path).replace("\\", "/")
    if folder:
        rel = project.to_rel(path, folder)
        if not rel.startswith(project.LIB_TAG):
            return rel
    return path


def stat_of(path):
    """(mtime in ns, size) of a file, or None when it is not there."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def state(link, folder, hashes=None):
    """("missing", None), ("same", hash) or ("changed", hash) of a link's file against what the link last read.
    hashes: {(path, mtime, size): hash} kept by the caller, so a file is hashed once per change."""
    path = file_of(link, folder)
    st = stat_of(path)
    if st is None:
        return "missing", None
    if list(st) == [link.get("mtime"), link.get("size")] and link.get("hash"):
        return "same", link["hash"]
    key = (path, *st)
    digest = (hashes or {}).get(key)
    if digest is None:
        try:
            digest = file_hash(path)
        except OSError:
            return "missing", None
        if hashes is not None:
            hashes[key] = digest
    return ("same" if digest == link.get("hash") else "changed"), digest


# -- reading ----------------------------------------------------------------------------------------------------------
def _kd():
    """kiasedesign.kdesign, imported when a file is first read (both programs ship together; see the module notes)."""
    from kiasedesign import kdesign
    return kdesign


def read(path):
    """The .kdesign file path as a Doc. Unreadable when it is missing, needs a newer program or is damaged."""
    st = stat_of(path)
    if st is None:
        raise Unreadable("missing", path)
    kd = _kd()
    name = project.shown_name                           # (reading a design is not opening a project: 名稱 nodes keep theirs)
    try:
        digest = file_hash(path)
        root, _kept = kd.read(path)
    except kd.TooNew as exc:
        raise Unreadable("too_new", path, str(exc)) from exc
    except kd.Damaged as exc:
        raise Unreadable("damaged", path, str(exc)) from exc
    except OSError as exc:
        raise Unreadable("missing", path, str(exc)) from exc
    finally:
        project.shown_name = name
    return Doc(os.path.abspath(path).replace("\\", "/"), root, digest, *st)


def artboards(doc):
    """[{"id", "name", "width", "height", "page"}] of the file's artboards, in order (the pasteboards are not among them, nor
    its components' pages: a component comes with the instances that show it)."""
    comps, out = doc.root.get("compounds") or {}, []
    for pg in doc.root.get("pages") or []:
        if pg.get("component"):
            continue
        for a in pg.get("artboards") or []:
            comp = comps.get(a.get("kid"))
            if comp is not None:
                out.append({"id": a["kid"], "name": comp.get("name") or "", "width": comp.get("width") or 0,
                            "height": comp.get("height") or 0, "page": pg.get("name") or ""})
    return out


def picture(doc, artboard, longest=160):
    """A small picture of an artboard of the file (the picker's), a QImage."""
    from kiasedesign import document
    return document.picture(doc.root, artboard, longest)


# -- the file's layers, as this project would hold them ---------------------------------------------------------------
class _Mine:
    """The linked compound kid as it is now: kids (it and the compounds of the link that are still here), where
    {layer id: (compound id, track, clip)}, twin {clip id: the clip as stored, its VFX Nodes written into it}, fields
    {compound id: the compound as stored, without its tracks}."""

    def __init__(self, root, kid):
        comps = root["compounds"]
        link = comps[kid][KEY]
        self.kids = [kid] + [e["kid"] for e in (link.get("comps") or {}).values() if e.get("kid") in comps and e["kid"] != kid]
        self.kids = list(dict.fromkeys(self.kids))
        stored = {k: json.loads(json.dumps({**{a: b for a, b in comps[k].items() if a != KEY},
                                            "tracks": project._tracks_out(comps[k]["tracks"])}, ensure_ascii=False))
                  for k in self.kids}
        project.inline_vfx(stored, root)
        self.where, self.twin, self.fields = {}, {}, {}
        for k in self.kids:
            self.fields[k] = {a: b for a, b in stored[k].items() if a != "tracks"}
            for t, st in zip(comps[k]["tracks"], stored[k]["tracks"]):
                for c, sc in zip(t["clips"], st["clips"]):
                    did = (c.get(MARK) or {}).get("id") if isinstance(c.get(MARK), dict) else None
                    if did and did not in self.where:
                        self.where[did] = (k, t, c)
                        self.twin[c["id"]] = sc


def _deps(comps, kid):
    """kid and every compound its clips show (a group's content, a compound clip's, a mask's, an effect source's), each once."""
    out, todo = [], [kid]
    while todo:
        k = todo.pop(0)
        if k in out or k not in comps:
            continue
        out.append(k)
        sid = (comps[k].get("variant") or {}).get("set")
        if sid:                                         # (a variant: the others of its set, to be picked - components.VARIANT)
            todo += [x for x, v in comps.items() if (v.get("variant") or {}).get("set") == sid]
        for t in comps[k].get("tracks") or []:
            for c in t.get("clips") or []:
                todo += [h["compound_id"] for h in project.compound_holders(c)]
    return out


def layer_ids(doc, artboard):
    """The ids of every layer the artboard holds, inside its groups too (and FILL_ID when it has a fill); None when the
    file no longer has the artboard."""
    comps = doc.root.get("compounds") or {}
    if artboard not in {a["id"] for a in artboards(doc)}:
        return None
    fill, outline = board_assets(comps[artboard])
    out = ({FILL_ID} if fill else set()) | ({STROKE_ID} if outline else set())
    for k in _deps(comps, artboard):
        out.update(c["id"] for t in comps[k]["tracks"] for c in t["clips"])
    return out


class _Incoming:
    """The file's artboard as this project holds it: comps {the file's compound id: the compound, stored form, its clips
    with this project's ids and their marks}, kmap {the file's compound id: the id here}, layers {layer id: {"clip",
    "track", "in"}}, order {the file's compound id: [layer ids, the bottom first]}."""


def _fill_clip(comp, media_dir, p=None, cid=FILL_ID):
    """The clip of the artboard's fill (or, p and cid given, of its outline)."""
    if p is None:
        p = board_assets(comp)[0]
    c = library.clip_from(assets.item(p, assets.store(media_dir, p)), 0)
    c["asset"] = p
    c["id"] = cid
    c["duration_us"] = comp.get("duration_us") or c["duration_us"]     # (it lasts the artboard's time, whatever a new picture lasts here)
    return c


def _asset_media(c, media_dir):
    """A built-in asset's picture drawn into this project's Media folder (the clip's media: what its asset says)."""
    p = c["asset"]
    w, h = assets.size_at(p, 0)
    c["media"] = {"path": assets.store(media_dir, assets.normalize(p)), "width": w, "height": h}


def _incoming(root, kid, doc, media_dir, mine):
    kd = _kd()
    link = root["compounds"][kid][KEY]
    board = link["artboard"]
    if layer_ids(doc, board) is None:
        raise Unreadable("gone", doc.path)
    stored = json.loads(project.dumps(doc.root))["compounds"]
    project.inline_vfx(stored, doc.root)
    inc = _Incoming()
    inc.comps = {dk: stored[dk] for dk in _deps(stored, board)}
    top = inc.comps[board]
    fill, outline = board_assets(top)
    if fill:
        top["tracks"].insert(0, {"id": "fill", "kind": "video", "name": "", "clips": [_fill_clip(top, media_dir, fill)]})
    if outline:
        top["tracks"].append({"id": "stroke", "kind": "video", "name": "", "clips": [_fill_clip(top, media_dir, outline, STROKE_ID)]})
    for comp in inc.comps.values():
        comp["tracks"] = [t for t in comp["tracks"] if t.get("clips")]          # (an empty track is no layer)

    # the compounds' ids here: the ones the link knows, new ones for the rest
    known = {dk: e["kid"] for dk, e in (link.get("comps") or {}).items() if e.get("kid") in root["compounds"]}
    known[board] = kid
    taken = set(root["compounds"])
    inc.kmap = {}
    for dk in inc.comps:
        pk = known.get(dk)
        if pk is None:
            n = len(taken) + 1
            while f"k{n}" in taken:
                n += 1
            pk = f"k{n}"
        taken.add(pk)
        inc.kmap[dk] = pk

    # the clips' and tracks' ids here
    clip_ids, inc.layers, inc.order = {}, {}, {}
    for dk, comp in inc.comps.items():
        for t in comp["tracks"]:
            for c in t["clips"]:
                at = mine.where.get(c["id"])
                clip_ids[c["id"]] = at[2]["id"] if at else edit.new_clip_id()
    for dk, comp in inc.comps.items():
        renamed = dict(clip_ids)
        inc.order[dk] = []
        for t in comp["tracks"]:
            at = mine.where.get(t["clips"][0]["id"])
            renamed[t["id"]] = t["id"] = at[1]["id"] if at else "g" + uuid.uuid4().hex[:8]
            for c in t["clips"]:
                did = c["id"]
                c["id"], c[MARK] = clip_ids[did], {"id": did}
                for h in project.compound_holders(c):
                    h["compound_id"] = inc.kmap.get(h["compound_id"], h["compound_id"])
                if c.get("asset"):
                    _asset_media(c, media_dir)
                if did not in inc.layers:
                    inc.layers[did] = {"clip": c, "track": {a: b for a, b in t.items() if a not in ("id", "clips")}, "in": dk}
                    inc.order[dk].append(did)
        edit._repoint(comp["tracks"], renamed)
        for p in comp.get("params") or []:                       # (a component's parameters name its layers)
            p["binds"] = [[clip_ids.get(cid, cid), prop] for cid, prop in p.get("binds") or []]
            if p.get("exprs"):
                p["exprs"] = {":".join([clip_ids.get(k.split(":", 1)[0], k.split(":", 1)[0]), k.split(":", 1)[1]]): x
                              for k, x in p["exprs"].items()}

    # the pictures: out of KiaseDesign's cache into this project's Media folder, by their names there (their hashes)
    cache = os.path.abspath(kd.assets_dir())
    dest = os.path.join(media_dir, FOLDER)
    copied = {}

    def bring(path, _role=None, _clip=None):
        if not isinstance(path, str) or not path or os.path.dirname(os.path.abspath(path)) != cache:
            return path
        if path not in copied:
            to = os.path.join(dest, os.path.basename(path))
            if not os.path.isfile(to) and os.path.isfile(path):
                os.makedirs(dest, exist_ok=True)
                shutil.copyfile(path, to + ".tmp")
                os.replace(to + ".tmp", to)
            copied[path] = to.replace("\\", "/")
        return copied[path]
    library.map_paths({"compounds": inc.comps}, bring)
    return inc


# -- the three-way merge of one thing ---------------------------------------------------------------------------------
def _plain(*values):
    return all(isinstance(v, dict) and "keys" not in v for v in values)


def _listed(*values):
    return all(isinstance(v, list) and all(isinstance(e, dict) and e.get("id") for e in v) for v in values)


def _merge_dict(live, mine, base, theirs, skip=(), deep=True):
    """The file's values (theirs) into live where it was not changed here (mine: live as stored; base: as it was brought
    in). deep False (an effect): only its parameters are merged one by one. Whether live changed."""
    changed = False
    for k in dict.fromkeys([*theirs, *base]):                    # (a key only mine has was made here: it stays)
        if k in skip:
            continue
        m, b, t = mine.get(k, _NO), base.get(k, _NO), theirs.get(k, _NO)
        if t == b or m == t:
            continue
        if m == b:
            if t is _NO:
                live.pop(k, None)
            else:
                live[k] = copy.deepcopy(t)
            changed = True
            continue
        if isinstance(m, (dict, list)):                              # (made in both, or dropped by the file: merged with nothing)
            if b is _NO and type(t) is type(m):
                b = type(m)()
            elif t is _NO and type(b) is type(m):
                t = type(m)()
        if (deep or k == "params") and _plain(m, b, t) and isinstance(live.get(k), dict):
            changed |= _merge_dict(live[k], m, b, t, deep=deep)
        elif deep and _listed(m, b, t) and isinstance(live.get(k), list) and len(live[k]) == len(m):
            changed |= _merge_list(live[k], m, b, t)
    return changed


def _merge_list(live, mine, base, theirs):
    """The same for a list of things with ids (a clip's effects): each by its id; one new in the file goes right after the
    one it follows there, one the file dropped goes unless it was changed here, one added here stays."""
    changed = False
    by_base, by_theirs = {e["id"]: e for e in base}, {e["id"]: e for e in theirs}
    here = {e["id"] for e in mine}
    out = []
    for le, me in zip(list(live), mine):
        be, te = by_base.get(me["id"]), by_theirs.get(me["id"])
        if be is not None and te is None:
            if me != be:
                out.append(le)
            else:
                changed = True
            continue
        if be is not None and te != be and me != te:
            if me == be:
                le, changed = copy.deepcopy(te), True
            else:
                changed |= _merge_dict(le, me, be, te, deep=False)
        out.append(le)
    for j, te in enumerate(theirs):
        if te["id"] in by_base or te["id"] in here:
            continue
        at = 0
        for before in reversed(theirs[:j]):
            i = next((n for n, e in enumerate(out) if e.get("id") == before["id"]), None)
            if i is not None:
                at = i + 1
                break
        out.insert(at, copy.deepcopy(te))
        changed = True
    live[:] = out
    return changed


def _skip(*clips):
    """What is not compared of a clip: its ids, and a built-in asset's picture (drawn from its asset)."""
    return OWN + ("media",) if any(isinstance(c, dict) and c.get("asset") for c in clips) else OWN


def _base_of(clip):
    return {k: copy.deepcopy(v) for k, v in clip.items() if k not in OWN}


def made_here(mine, base):
    """In what a clip (as stored) differs from its snapshot, as the question lists it: 關鍵幀, 效果, 遮罩, 表達式, LFO, or 其他修改."""
    from .. import curves, lfo
    out = []

    def animated(v):
        if curves.is_animated(v):
            return True
        return any(animated(x) for x in (v.values() if isinstance(v, dict) else v if isinstance(v, list) else ()))

    def note(what):
        if what not in out:
            out.append(what)
    skip = _skip(mine, base) + TIMING        # (a static compound re-times its layers by itself: edit.flatten_static)
    for k in dict.fromkeys([*mine, *base]):
        m, b = mine.get(k), base.get(k)
        if k in skip or m == b:
            continue
        if k == "effects":
            note(N_("效果"))
        elif k == "mask":
            note(N_("遮罩"))
        elif k == "expr":
            for prop, x in (m or {}).items():
                if (b or {}).get(prop) != x:
                    note("LFO" if lfo.is_lfo(x) else N_("表達式"))
        elif animated(m) and not animated(b):
            note(N_("關鍵幀"))
        else:
            note(N_("其他修改"))
    order = (N_("關鍵幀"), N_("效果"), N_("遮罩"), N_("表達式"), "LFO", N_("其他修改"))
    return sorted(out, key=order.index)


# -- what an update would remove --------------------------------------------------------------------------------------
def doomed(root, kid, doc, artboard=None):
    """[{"id": layer id, "clip": clip id, "name", "made": [what was made here]}] of the layers the file no longer has
    whose clips were changed here: what the user is asked about before merge (keep: their layer ids).
    artboard: the artboard the compound is about to follow (relink), else its own.
    Unreadable("gone") when the file no longer has the artboard."""
    link = root["compounds"][kid][KEY]
    there = layer_ids(doc, artboard or link["artboard"])
    if there is None:
        raise Unreadable("gone", doc.path)
    mine = _Mine(root, kid)
    out = []
    for did, entry in (link.get("layers") or {}).items():
        if did in there or did not in mine.where:
            continue
        clip = mine.where[did][2]
        made = made_here(mine.twin[clip["id"]], entry.get("clip") or {})
        if made:
            out.append({"id": did, "clip": clip["id"], "name": project.clip_name(clip), "made": made})
    return out


# -- merging ----------------------------------------------------------------------------------------------------------
def _shown(root):
    """The ids of every compound a clip of the project shows or uses."""
    return {h["compound_id"] for c in project.all_clips(root) for h in project.compound_holders(c)}


def _take_out(comp, track, clip):
    """Clip off its track; the track too when that leaves it empty."""
    edit._release(comp, [clip["id"]])
    track["clips"].remove(clip)
    if not track["clips"] and track in comp["tracks"]:
        comp["tracks"].remove(track)


def merge(root, kid, doc, media_dir, keep=()):
    """Bring linked compound kid up to the file as read (doc): see the module notes. keep: the layer ids, of those the file
    no longer has, whose clips stay (as ordinary clips). Returns a Report. Unreadable("gone") - nothing changed - when
    the file no longer has the artboard."""
    comps = root["compounds"]
    comp = comps[kid]
    link = comp[KEY]
    mine = _Mine(root, kid)
    inc = _incoming(root, kid, doc, media_dir, mine)
    base_layers, base_comps = link.get("layers") or {}, link.get("comps") or {}
    frame = max(1, round(US / float(root.get("fps") or 30.0)))
    report = Report()

    # the compounds: new ones made, the others' own values merged
    for dk, theirs in inc.comps.items():
        pk = inc.kmap[dk]
        fields = {k: v for k, v in theirs.items() if k not in COMP_OWN}
        if pk not in comps:
            comps[pk] = {**copy.deepcopy(fields), "tracks": []}
            comps[pk].setdefault("duration_us", frame)
            if theirs.get("static"):
                comps[pk]["static"] = True
        elif dk in base_comps and pk in mine.fields:
            report.changed += _merge_dict(comps[pk], mine.fields[pk], base_comps[dk].get("base") or {}, fields, skip=COMP_OWN)

    # the layers the file no longer has: gone, or kept as ordinary clips (with the groups they are in)
    gone = [did for did in base_layers if did not in inc.layers and did in mine.where]
    kept = {did for did in gone if did in set(keep)}
    grew = True
    while grew:                                                  # (a kept clip keeps the group clips it is inside)
        grew = False
        inside = {mine.where[did][0] for did in kept}
        for did in gone:
            if did not in kept and mine.where[did][2].get("compound_id") in inside:
                kept.add(did)
                grew = True
    for did in gone:
        pk, track, clip = mine.where.pop(did)
        if did in kept:
            clip.pop(MARK, None)
            report.kept.append(project.clip_name(clip))
        else:
            report.removed.append(project.clip_name(clip))
            _take_out(comps[pk], track, clip)

    back = {e["kid"]: dk for dk, e in base_comps.items()}        # the compound here -> the file's, as brought in
    for dk, theirs in inc.comps.items():
        pk = inc.kmap[dk]
        level = comps[pk]
        order = inc.order[dk]

        # a layer the file moved here from another of its compounds follows, while it is where it was brought in
        moved = {}
        for did in order:
            at = mine.where.get(did)
            entry = base_layers.get(did)
            if at and at[0] != pk and entry and back.get(at[0]) == entry.get("in") and entry.get("in") != dk:
                _take_out(comps[at[0]], at[1], at[2])
                moved[did] = mine.where.pop(did)[2]

        # the order: the file's, while the layers are here in the order they were brought in
        both = [did for did in order if did in mine.where and mine.where[did][0] == pk
                and (base_layers.get(did) or {}).get("in") == dk]
        tracks = level["tracks"]
        index = {id(t): i for i, t in enumerate(tracks)}
        rows = [index.get(id(mine.where[did][1])) for did in both]
        if None not in rows and len(set(rows)) == len(rows):
            now = [did for _i, did in sorted(zip(rows, both))]
            was = [did for did in (base_comps.get(dk) or {}).get("order") or [] if did in both]
            if now == was and now != both:
                for slot, did in zip(sorted(rows), both):
                    tracks[slot] = mine.where[did][1]
                report.changed += 1

        # each layer: merged where it is, or added right above the one it is above in the file
        last = -1
        for did in order:
            entry = inc.layers[did]
            at = mine.where.get(did)
            clip = at[2] if at is not None else moved.get(did)
            base = (base_layers.get(did) or {}).get("clip")
            if clip is not None and base is not None:
                twin = mine.twin[clip["id"]]
                had = json.dumps(clip["asset"], sort_keys=True) if clip.get("asset") else None
                changed = _merge_dict(clip, twin, base, entry["clip"], skip=_skip(twin, base, entry["clip"]))
                if clip.get("asset"):
                    if json.dumps(clip["asset"], sort_keys=True) != had or not os.path.isfile((clip.get("media") or {}).get("path") or ""):
                        _asset_media(clip, media_dir)
                elif had:                                        # (no longer a built-in asset: the file's picture)
                    clip["media"] = copy.deepcopy(entry["clip"].get("media"))
                track = at[1] if at is not None else None
                if track is not None and len(track["clips"]) == 1 and base_layers[did].get("track") is not None:
                    own = {a: b for a, b in track.items() if a not in ("id", "clips")}
                    changed |= _merge_dict(track, own, base_layers[did]["track"], entry["track"], skip=("id", "clips"))
                report.changed += bool(changed)
            if at is not None:
                if at[0] == pk and at[1] in tracks:
                    last = tracks.index(at[1])
                continue
            if clip is None:
                if did in base_layers:                           # (deleted here: it stays deleted)
                    continue
                clip = copy.deepcopy(entry["clip"])
                whole = theirs.get("duration_us") or 0             # (one that fills its compound's time there fills it here)
                if not clip.get("start_us") and whole and clip.get("duration_us", 0) >= whole and (level.get("duration_us") or 0) > whole:
                    clip["duration_us"] = level["duration_us"]
                report.added.append(project.clip_name(clip))
            else:
                report.changed += 1
            last += 1
            tracks.insert(last, {"id": "g" + uuid.uuid4().hex[:8], **copy.deepcopy(entry["track"]), "clips": [clip]})

    # the compounds the file no longer has, when nothing here shows them any more
    shown = _shown(root)
    for dk, e in base_comps.items():
        pk = e.get("kid")
        if dk not in inc.comps and pk in comps and pk != kid and pk not in shown and KEY not in comps[pk]:
            del comps[pk]

    link["layers"] = {did: {"clip": _base_of(e["clip"]), "track": copy.deepcopy(e["track"]), "in": e["in"]}
                      for did, e in inc.layers.items()}
    link["comps"] = {dk: {"kid": inc.kmap[dk], "base": {k: copy.deepcopy(v) for k, v in theirs.items() if k not in COMP_OWN},
                          "order": list(inc.order[dk])} for dk, theirs in inc.comps.items()}
    link.update(hash=doc.hash, mtime=doc.mtime, size=doc.size)
    try:
        link["frame"] = max(0, int((doc.root.get("design") or {}).get("frame") or 0))
    except (TypeError, ValueError):
        link["frame"] = 0
    project.link(root)                                           # (a new group meets its content)
    return report


# -- putting a file in ------------------------------------------------------------------------------------------------
def linked_to(root, path, artboard, folder):
    """The id of the compound already linked to this artboard of this file, or None."""
    want = os.path.abspath(path).replace("\\", "/")
    for kid, link in links(root):
        if link.get("artboard") == artboard and os.path.abspath(file_of(link, folder)).replace("\\", "/") == want:
            return kid
    return None


def import_artboards(root, doc, ids, media_dir, folder=None):
    """The artboards ids of file doc as static compounds of the project, linked to the file (one already linked to the
    same artboard is used again, as it is). folder: the project's folder. Returns their compound ids."""
    out = []
    there = {a["id"]: a for a in artboards(doc)}
    for board in ids:
        if board not in there:
            continue
        kid = linked_to(root, doc.path, board, folder)
        if kid is None:
            kid = project.new_compound_id(root)
            src = doc.root["compounds"][board]
            root["compounds"][kid] = {
                "name": src.get("name") or tr("畫板"), "width": src.get("width") or 1920, "height": src.get("height") or 1080,
                "duration_us": src.get("duration_us") or max(1, round(US / float(root.get("fps") or 30.0))), "tracks": [], "static": True,
                KEY: {"file": stored_path(doc.path, folder), "artboard": board, "layers": {}, "comps": {}}}
            for k in ("design_fill", "design_fill_on", "design_clip", "design_paint"):
                if k in src:
                    root["compounds"][kid][k] = copy.deepcopy(src[k])
            merge(root, kid, doc, media_dir)
        out.append(kid)
    project.link(root)
    return out


def relink(root, kid, path, folder, artboard=None):
    """重新連結: the linked compound follows file path from now on (artboard: another artboard's id; else the same one).
    The next merge brings it up to that file."""
    link = root["compounds"][kid][KEY]
    link["file"] = stored_path(path, folder)
    if artboard is not None:
        link["artboard"] = artboard
    for k in ("hash", "mtime", "size"):
        link.pop(k, None)
    return link


def unlink(root, kid):
    """中斷連結: the compound becomes an ordinary one - its link, the snapshots and its clips' marks go; nothing it shows changes."""
    comps = root["compounds"]
    link = comps[kid].pop(KEY, None) or {}
    kids = [kid] + [e.get("kid") for e in (link.get("comps") or {}).values()]
    others = {e.get("kid") for _k, other in links(root) for e in (other.get("comps") or {}).values()}
    for k in dict.fromkeys(kids):
        if k in comps and k not in others:                       # (a group another linked compound shares keeps its marks)
            for t in comps[k]["tracks"]:
                for c in t["clips"]:
                    c.pop(MARK, None)
    return comps[kid]


# -- 在 KiaseDesign 中編輯 ---------------------------------------------------------------------------------------------
# -- writing one: KiaseCut's static compounds as a .kdesign (the exchange format: every layer as it is, animation and all) --
def export(proj, kids, path, embed=True):
    """Static compounds kids of project proj as the artboards of a new .kdesign file path, side by side on its one page,
    with every compound they show (groups, components and their variants); their layers as they are here - keyframes,
    expressions, LFOs (KiaseDesign shows one frame and keeps the rest). embed False: the pictures are linked, not put in
    (kdesign.write). A compound linked to a file is written without its link. The path written."""
    from kiasedesign import document
    comps = proj.get("compounds") or {}
    kids = [k for k in kids if (comps.get(k) or {}).get("static") and not comps[k].get("fit")]
    if not kids:
        raise ValueError(tr("只有靜態片段可以匯出成 KiaseDesign 設計檔"))
    first = comps[kids[0]]
    root, default = document.new((first["width"], first["height"]))
    page = document.pages(root)[0]
    root["compounds"].pop(default, None)
    page["artboards"] = []
    root["fps"] = proj.get("fps", root["fps"])
    if proj.get("rack"):
        root["rack"] = copy.deepcopy(proj["rack"])
    x = 0
    for kid in kids:
        for dk in _deps(comps, kid):
            if dk not in root["compounds"]:
                stored = json.loads(json.dumps(dict(comps[dk], tracks=project._tracks_out(comps[dk]["tracks"])), ensure_ascii=False))
                stored.pop(KEY, None)
                root["compounds"][dk] = stored
        page["artboards"].append({"kid": kid, "x": x, "y": 0})
        x += comps[kid]["width"] + document.ARTBOARD_GAP
    from kiasecut import components
    for dk in list(root["compounds"]):                # (a component it shows: on a page of its own, as KiaseDesign keeps them -
        comp = root["compounds"][dk]                  #  listed in 元件, opened to be edited)
        if components.is_component(comp) and dk not in kids:
            document.pages(root).append({"id": document._new_page_id(), "name": comp.get("name") or dk, "component": dk,
                                         "artboards": [{"kid": dk, "x": 0, "y": 0}]})
    sets = {(k.get("variant") or {}).get("set") for k in root["compounds"].values()} - {None}
    if sets and proj.get("component_sets"):           # (its variants' sets: their names, the 變體 picker)
        root["component_sets"] = {k: copy.deepcopy(v) for k, v in proj["component_sets"].items() if k in sets}
    if proj.get("text_styles"):
        root["text_styles"] = copy.deepcopy(proj["text_styles"])
    for c in project.all_clips(root):
        c.pop(MARK, None)                        # (which layer of another file it was: that file's business, not this one's)
    project.link(root)
    return _kd().write(path, root, embed=embed)


def restore_deleted(root, kid):
    """還原已刪除的圖層: the layers of the file deleted here no longer stay deleted - the next merge brings them back (as new).
    How many there were."""
    link = link_of(root, kid)
    if not link:
        return 0
    here = {c[MARK].get("id") for c in project.all_clips(root) if isinstance(c.get(MARK), dict)}
    gone = [did for did in (link.get("layers") or {}) if did not in here]
    for did in gone:
        del link["layers"][did]
    link.pop("hash", None)                       # (read again, whatever it was when it was last read)
    return len(gone)


def packaged_launcher():
    """PACKAGING (a later step - nothing builds this yet): the KiaseDesign program of a built KiaseCut, or None.

    What is known today: build_exec.sh / packaging/kiasecut.spec build `kiasecut[.exe]` with the render engine in
    `engine/` beside it and no KiaseDesign. The plan is one installer for both programs, so the launcher is looked for
    beside this program under the name below; whoever adds KiaseDesign to the spec makes that name true (or changes it
    here). Until then a built KiaseCut has no KiaseDesign to start and launch() says so (OSError)."""
    if not getattr(sys, "frozen", False):
        return None
    return os.path.join(os.path.dirname(sys.executable), "kiasedesign" + (".exe" if sys.platform == "win32" else ""))


def launch_command(path):
    """The command that opens file path in KiaseDesign as a program of its own: the same interpreter running
    `-m kiasedesign`, or the packaged launcher (packaged_launcher)."""
    exe = packaged_launcher()
    if exe is not None:
        return [exe, path]
    return [sys.executable, "-m", "kiasedesign", path]


def launch(path):
    """Start KiaseDesign on file path (its own process, not waited for). OSError when it cannot be started."""
    cmd = launch_command(path)
    if packaged_launcher() is not None and not os.path.isfile(cmd[0]):
        raise OSError(tr("這個版本沒有附 KiaseDesign"))
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    env = dict(os.environ)
    if packaged_launcher() is None:
        env["PYTHONPATH"] = here + os.pathsep + env.get("PYTHONPATH", "")
    else:
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"            # (another built program, not this one again: client.py)
    return subprocess.Popen(cmd, env=env, cwd=here if os.path.isdir(here) else None, stdin=subprocess.DEVNULL,
                            start_new_session=(os.name != "nt"))
