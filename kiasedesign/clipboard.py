"""複製 / 貼上: what KiaseDesign's clipboard holds and how it is put back - plain data and edits of a document, no widget
(the window's keys and menus call these: window.py).

- **layers** (copy_layers / paste_layers): edit.copy_clips' payload and where the layers were - their level's size, its place
  on the page, whether it was the pasteboard - so that a paste puts them where they were in their artboard (Lunacy's
  Ctrl+V), in the middle of another artboard they do not fit in, at the same place of the page on a pasteboard, or round a
  point (貼在滑鼠位置); and into what: on top of a level, into a group, right above a layer (Figma's).
- **artboards** (copy_artboards; document.paste_artboards puts them back): document.board_data of each.
- **components** (masters_of / bring_masters): an instance pasted into another document takes its component along - the
  other variants of its set too - unless that document has the component already: then its own is shown, untouched. A
  component is known by its layers (their ids are made once and are unique: document.py) - compound ids are counted up in
  each document and say nothing across two - which is why a component brought over keeps its layers' ids.
- **style** (copy_style / paste_style): the fill, the outline, the corners, the effects, opacity and blend mode, a text's
  type settings - not the size, the place or the content.
"""
import copy
import uuid

from kiasecut import assets, autolayout, components, edit, project, vfxtree
from kiasecut.session import copy_through

from . import document, textstyles

TMP = "_paste"              # the level pasted layers are made on before they go to theirs (never left in a document)


# -- layers ------------------------------------------------------------------------------------------------------------
def ordered(level, ids):
    """The layers ids of level from the top one down, those inside its groups too; one inside a group that is itself among
    them is left out (it comes with its group)."""
    ids, out = set(ids), []

    def walk(holder):
        for c in edit.layers(holder):
            if c["id"] in ids:
                out.append(c["id"])
            elif project.is_group(c):
                walk(c)
    walk(level)
    return out


def copy_layers(root, kid, ids, doc=None):
    """What a paste needs of the layers ids of level kid (the top one first). One inside a group is copied as it lies on
    the level (the group's place folded into its own; a turned group cannot be folded: then as it is in the group).
    doc: what tells this document from another (the window's; None: unknown). None when there is nothing to copy."""
    lvl = root["compounds"][kid]
    ids = ordered(lvl, ids)
    if not ids:
        return None
    flags = {}
    for cid in ids:
        t = edit.find(lvl, cid)[0]
        got = {f: t[f] for f in document.FLAGS if t.get(f)}
        if got:
            flags[cid] = got
    src = lvl
    inside = [cid for cid in ids if edit.layer_parent(lvl, cid)]
    if inside:
        try:
            src = copy_through(lvl, set(ids))            # (a level of its own: the document is not touched)
            edit.move_out_of_group(root, src, inside)
        except (edit.EditError, KeyError, ValueError):
            src = lvl
    clips = edit.copy_clips(src, ids, root)
    order = {cid: i for i, cid in enumerate(ids)}
    clips["items"].sort(key=lambda it: order[it["clip"]["id"]])
    x, y = document.origin(root, kid)
    pg = document.page_of(root, kid)
    return {"kind": "layers", "doc": doc, "level": kid, "page": pg["id"] if pg else None, "size": [lvl["width"], lvl["height"]],
            "origin": [x, y], "pasteboard": document.is_pasteboard(root, kid), "clips": clips, "flags": flags,
            "masters": masters_of(root, [clips])}


def _fits(ext, w, h, slack=0.5):
    return ext[0] >= -slack and ext[1] >= -slack and ext[2] <= w + slack and ext[3] <= h + slack


def paste_layers(root, payload, dst_kid, into=None, above=None, at=None, same=False):
    """Copies of the layers copy_layers kept, in level dst_kid of root (inside an edit: one undo step), in their order.

    Where: what was copied from an artboard goes where it was in it, counted from the top left corner - in another
    artboard too, unless it does not fit in that one: then in its middle; from or to a pasteboard, where it was on the
    page. same: dst is the very level they were copied from (they go where they were, fitting or not). at: a point of dst
    (px) the middle of them all goes to instead.
    Into what: on top of dst; into: on top of the group with that id; above: right above the layer with that id, in the
    group it is in. A 自動排版 they come into lays them out. Returns the new clips."""
    comps = root["compounds"]
    dst = comps[dst_kid]
    fps = root["fps"]
    before = set(comps)
    (clips,) = bring_masters(root, [payload["clips"]], payload.get("masters"))
    (wa, ha), (wb, hb) = payload["size"], (dst["width"], dst["height"])
    comps[TMP] = tmp = {"name": TMP, "static": True, "width": wa, "height": ha, "duration_us": 1, "tracks": []}
    try:
        made = edit.paste_clips(root, tmp, clips, 0, own=True)
        for c in made:
            if any(h["compound_id"] in comps and project.contains(root, h["compound_id"], dst_kid)
                   for k in project.walk_clips([{"clips": [c]}]) for h in project.compound_holders(k)):
                raise edit.EditError("元件不能放進自己裡面")
        edit.flatten_static(tmp, fps)
        edit.set_layer_order(tmp, [c["id"] for c in made])
        if (wa, ha) != (wb, hb):
            edit.resize_compound(root, TMP, (wb, hb), scale=1.0)     # (each layer its size in px, its place from the middle)
        to_pb = document.is_pasteboard(root, dst_kid)
        if payload.get("pasteboard") or to_pb:                       # (where it was on the page)
            (ax, ay), (bx, by) = payload["origin"], document.origin(root, dst_kid)
            dx, dy = (ax + wa / 2) - (bx + wb / 2), (ay + ha / 2) - (by + hb / 2)
        else:                                                        # (where it was from its artboard's top left corner)
            dx, dy = (wa - wb) / 2, (ha - hb) / 2
        document.shift_layers(made, dx, dy, wb, hb)
        ext = document.extents(document.boxes(tmp))
        if ext is not None:
            mx, my = (ext[0] + ext[2]) / 2, (ext[1] + ext[3]) / 2
            if at is not None:
                document.shift_layers(made, round(at[0] - mx), round(at[1] - my), wb, hb)
            elif not same and not to_pb and not _fits(ext, wb, hb):
                document.shift_layers(made, round(wb / 2 - mx), round(hb / 2 - my), wb, hb)
        tracks = [t for t in tmp["tracks"] if t["kind"] != "audio" and t["clips"]]
    finally:
        comps.pop(TMP, None)
    video = [t for t in dst["tracks"] if t["kind"] != "audio"]
    slot = dst["tracks"].index(video[-1]) + 1 if video else 0
    was = {c["id"]: it["clip"]["id"] for it, c in zip(clips["items"], made)}
    for i, t in enumerate(tracks):
        c = t["clips"][0]
        flags = (payload.get("flags") or {}).get(was.get(c["id"])) or {}
        dst["tracks"].insert(slot + i, dict(flags, id=edit.new_track_id(dst), kind="video", name=c.get("name") or "video", clips=t["clips"]))
    edit.flatten_static(dst, fps)
    ids = [c["id"] for c in made]
    holder = edit.layer_parent(dst, above) if above is not None else into
    if holder:
        edit.move_into_group(root, dst, ids, holder)
        edit.flatten_static(dst, fps)
    if holder or above is not None:
        rest = [c["id"] for c in edit.layers(edit.find(dst, holder)[1] if holder else dst) if c["id"] not in ids]
        k = rest.index(above) if above is not None else 0
        edit.set_layer_order(dst, rest[:k] + ids + rest[k:], holder)
    document.drop_unused(root, before)
    project.link(root)
    autolayout.relayout(dst, 0, fps)
    return [c for _t, c in edit.find_all(dst, ids)]


def target_of(level, clips):
    """(into, above) for a paste with clips selected (the primary first) in level: into the group picked (not a boolean
    one: its layers are the shapes of one outline), else right above the layer picked; (None, None) with nothing picked."""
    if not clips:
        return None, None
    c = clips[0]
    if project.is_group(c) and not (c.get("matte") or {}).get("boolean"):
        return c["id"], None
    return None, c["id"]


# -- artboards ---------------------------------------------------------------------------------------------------------
def copy_artboards(root, kids, doc=None):
    """What a paste needs of the artboards kids of one page, in the page's order (document.board_data of each)."""
    pg = document.page_of(root, kids[0])
    order = document.artboard_ids(root, pg)
    boards = [document.board_data(root, k) for k in order if k in set(kids)]
    return {"kind": "artboards", "doc": doc, "page": pg["id"], "boards": boards,
            "masters": masters_of(root, [b["clips"] for b in boards if b["clips"]])}


def paste_artboards(root, page, payload, same_page=False):
    """Copies of the artboards copy_artboards kept on page (document.paste_artboards), their components with them. Their ids."""
    boards = payload["boards"]
    with_clips = [b for b in boards if b["clips"]]
    new = iter(bring_masters(root, [b["clips"] for b in with_clips], payload.get("masters")))
    boards = [dict(b, clips=next(new)) if b["clips"] else b for b in boards]
    before = set(root["compounds"])
    made = document.paste_artboards(root, page, boards, same_page)
    document.drop_unused(root, before)
    return made


# -- components across documents -----------------------------------------------------------------------------------------
def _own_ids(comp):
    return {c["id"] for t in comp.get("tracks") or () for c in t.get("clips") or ()}


def masters_of(root, payloads):
    """The components the copied clips show (edit.copy_clips payloads: at any depth), the other variants of their sets, and
    every compound those show in turn, as they are stored: {"compounds": {id: compound}, "components": {id: its page's
    name}, "sets": {set id: the set}, and the VFX Nodes they use as edit.copy_clips keeps them} - what bring_masters makes them of in another document. None when they show none."""
    comps = root.get("compounds") or {}
    kids = [k for p in payloads for k in p.get("compounds") or () if document.is_component(root, k)]
    if not kids:
        return None
    sets = {}
    for k in list(kids):
        sid = document.set_of(root, k)
        if sid and sid not in sets:
            sets[sid] = copy.deepcopy(root["component_sets"][sid])
            kids += [v for v in document.variants(root, sid) if v not in kids]
    stored = {}

    def keep(kid):
        if kid in stored or kid not in comps:
            return
        stored[kid] = edit._stored(comps[kid])
        for t in stored[kid]["tracks"]:
            for c in t["clips"]:
                if project.ref_of(c):
                    keep(c["compound_id"])
    for k in kids:
        keep(k)
    return {"compounds": stored, "sets": sets, "vfx_of": root,
            "vfx_nodes": vfxtree.used(root, [], stored.values()),
            "components": {k: (document.component_page(root, k) or {}).get("name") or comps[k].get("name") or ""
                           for k in stored if document.is_component(root, k)}}


def bring_masters(root, payloads, masters, pages=True):
    """The components copied clips show (masters: masters_of), in root: its own where it has them - one that holds a
    layer of the copied one; never changed - else brought over as new components on pages of their own, with their sets
    and the sets' other variants (a set root has gets the variants it lacks). Returns the payloads with their clips
    pointing at root's components (copies; the ones given are not changed). pages False: root is a KiaseCut project -
    its components are the compounds marked so, and they have no pages."""
    if not masters or not masters.get("components"):
        return list(payloads)
    comps = root["compounds"]
    stored, named = masters["compounds"], masters["components"]
    here = {k: _own_ids(comps[k]) for k in (document.components(root) if pages else
                                            [k for k, v in comps.items() if components.is_component(v)])}
    taken = None                                         # (every layer id of root: looked up when something is brought)
    nodes = vfxtree.Bringer(root, masters.get("vfx_nodes"), masters.get("vfx_of") is root)
    done = {}                                            # compound id where it was copied -> its id in root

    def match(k):
        ids = _own_ids(stored[k])
        if not ids:
            return None
        if here.get(k, set()) & ids:
            return k
        return next((d for d, got in here.items() if got & ids), None)

    def bring(k):
        nonlocal taken
        if k in done:
            return done[k]
        if k not in stored:
            return k
        if k in named:
            d = match(k)
            if d is not None:
                done[k] = d
                return d
        comp = copy.deepcopy(stored[k])
        nodes.tracks(comp["tracks"])
        new = done[k] = project.new_compound_id(root)
        comps[new] = comp
        if taken is None:
            taken = {c["id"] for v in comps.values() if v is not comp for t in v.get("tracks") or () for c in t.get("clips") or ()}
        if _own_ids(comp) & taken:                       # (its layers' ids are someone else's here: ids of its own)
            _reid(comp)
        taken |= _own_ids(comp)
        for t in comp["tracks"]:
            for c in t["clips"]:
                if project.ref_of(c):
                    c["compound_id"] = bring(c["compound_id"])
        if k in named:
            here[new] = _own_ids(comp)
            if pages:
                document.pages(root).append({"id": document._new_page_id(), "name": named[k] or comp.get("name") or "",
                                             "component": new, "artboards": [{"kid": new, "x": 0, "y": 0}]})
            sid = (comp.get("variant") or {}).get("set")
            if sid and sid in masters.get("sets", {}):
                root.setdefault("component_sets", {}).setdefault(sid, copy.deepcopy(masters["sets"][sid]))
                for other in named:
                    if ((stored[other].get("variant") or {}).get("set")) == sid:
                        bring(other)
            else:
                comp.pop("variant", None)
        return new

    for p in payloads:
        for it in p["items"]:
            if project.ref_of(it["clip"]):
                bring(it["clip"]["compound_id"])
        for kept in (p.get("compounds") or {}).values():
            for t in kept["tracks"]:
                for c in t["clips"]:
                    if project.ref_of(c) and c["compound_id"] in named:
                        bring(c["compound_id"])
    project.link(root)
    return [_repointed(p, done) for p in payloads]


def _reid(comp):
    """New ids for a brought compound's own layers; its 參數 follow them."""
    renamed = {}
    for t in comp["tracks"]:
        for c in t["clips"]:
            renamed[c["id"]] = c["id"] = edit.new_clip_id()
    edit._repoint(comp["tracks"], renamed)
    for p in comp.get("params") or []:
        p["binds"] = [[renamed.get(cid, cid), prop] for cid, prop in p.get("binds") or []]
        if p.get("exprs"):
            p["exprs"] = {f"{renamed.get(k.split(':', 1)[0], k.split(':', 1)[0])}:{k.split(':', 1)[1]}": v
                          for k, v in p["exprs"].items()}


def _repointed(payload, done):
    """An edit.copy_clips payload whose clips show done's compounds of the document instead of the copied ones (which
    it no longer carries: paste_clips shares what the document has); a compound it carries whose id is now one of those
    gets another."""
    if not done:
        return payload
    ours = set(done.values())
    other = {k: "x" + uuid.uuid4().hex[:8] for k in payload.get("compounds") or {} if k not in done and k in ours}
    ren = {**done, **other}

    def point(c):
        if project.ref_of(c) and c["compound_id"] in ren:
            c["compound_id"] = ren[c["compound_id"]]
    items = []
    for it in payload["items"]:
        c = copy.deepcopy(it["clip"])
        point(c)
        items.append(dict(it, clip=c))
    kept = {}
    for k, v in (payload.get("compounds") or {}).items():
        if k in done:
            continue
        v = copy.deepcopy(v)
        for t in v["tracks"]:
            for c in t["clips"]:
                point(c)
        kept[other.get(k, k)] = v
    live = {k: v for k, v in (payload.get("live") or {}).items() if k not in ren}
    return dict(payload, items=items, compounds=kept, live=live)


# -- style ---------------------------------------------------------------------------------------------------------------
SHAPE_PAINT = ("color",) + assets.STROKE                 # a shape's fill and outline (assets.py)
TEXT_PAINT = ("color", "fill", "stroke_on", "stroke_color", "stroke", "stroke_align", "stroke_dash", "stroke_dash_len",
              "stroke_dash_gap", "stroke_dash_offset", "stroke_cap", "stroke_below")
TEXT_TYPE = textstyles.KEYS + ("style_id",)
ACROSS = ("fill", "stroke_on")                           # what a shape and a text both have, besides the two colours


def copy_style(clip, root):
    """A layer's style: its fill and outline (a shape's, a text's), corners, effects with 套用至背景, opacity and blend mode,
    a text's type settings. Not its size, place, turn or content. root: its document (the VFX Nodes its effects use go along)."""
    tf = clip.get("transform") or {}
    out = {"kind": "style", "vfx_nodes": vfxtree.used(root, [clip]), "vfx_of": root, "opacity": copy.deepcopy(tf.get("opacity", 1.0)), "blend": clip.get("blend", "normal"),
           "effects": copy.deepcopy(clip.get("effects") or []), "backdrop": copy.deepcopy(clip.get("backdrop")),
           "corners": {k: copy.deepcopy(tf[k]) for k in project.CORNERS + ("radius_link",) if k in tf}}
    a, t = clip.get("asset"), clip.get("text")
    if a:
        out["shape"] = {k: copy.deepcopy(a[k]) for k in SHAPE_PAINT + ("radius",) if k in a}
    if t:
        out["text"] = {k: copy.deepcopy(t[k]) for k in TEXT_PAINT if k in t}
        out["type"] = {k: copy.deepcopy(t[k]) for k in TEXT_TYPE if k in t}
    return out


def _plain(col):
    """Whether a colour is one colour (not keyframed)."""
    return isinstance(col, str) or isinstance(col, (list, tuple)) and len(col) in (3, 4)


def _rgb(col):
    """A shape's colour as a text's ([r, g, b])."""
    return [round(v, 4) for v in assets.to_rgba(col)[:3]]


def paste_style(root, level, clip_id, style):
    """A layer of level takes style (copy_style) - what it has a place for: a shape the fill, outline and corners of a
    shape; a text those of a text and its type settings; across the two only the fill and outline being on and their
    plain colours; every picture layer the effects, opacity and blend mode."""
    _t, c = edit.find(level, clip_id)
    if c.get("type") == "filter":
        return c

    def put(group, key, value):
        try:
            edit.set_param(level, clip_id, group, key, copy.deepcopy(value), 0)
        except (edit.EditError, KeyError, TypeError, ValueError):
            pass                                         # (a field this layer has not: left as it is)
    shape, text = style.get("shape"), style.get("text")
    if c.get("asset"):
        if shape:
            for k, v in shape.items():
                put("asset", k, v)
        elif text:
            for k in ACROSS:
                if k in text:
                    put("asset", k, text[k])
            for k in ("color", "stroke_color"):
                if _plain(text.get(k)):
                    put("asset", k, assets.to_rgba(text[k]))
            if "color" in text:
                put("asset", "fill_type", "solid")
    elif c.get("text"):
        if text:
            for k, v in text.items():
                put("text", k, v)
            for k, v in (style.get("type") or {}).items():
                if k != "style_id":
                    put("text", k, v)
            sid = (style.get("type") or {}).get("style_id")
            if sid and sid in (root.get("text_styles") or {}):
                c["text"]["style_id"] = sid
            else:
                c["text"].pop("style_id", None)
        elif shape:
            for k in ACROSS:
                if k in shape:
                    put("text", k, shape[k])
            if _plain(shape.get("color")) and shape.get("fill_type", "solid") == "solid":
                put("text", "color", _rgb(shape["color"]))
            if _plain(shape.get("stroke_color")) and shape.get("stroke_type", "solid") == "solid":
                put("text", "stroke_color", _rgb(shape["stroke_color"]))
    tf = c.get("transform")
    if tf is not None:
        tf["opacity"] = copy.deepcopy(style.get("opacity", 1.0))
        if style.get("corners") and c.get("type") not in ("text",) and not c.get("asset") and not project.is_group(c):
            tf.update(copy.deepcopy(style["corners"]))
    if style.get("blend", "normal") != c.get("blend", "normal"):
        put("clip", "blend", style.get("blend", "normal"))
    for e in list(c.get("effects") or []):
        edit.remove_effect(level, clip_id, e["id"])
    effects = copy.deepcopy(style.get("effects") or [])
    vfxtree.Bringer(root, style.get("vfx_nodes"), style.get("vfx_of") is root).effects(effects)
    for e in effects:
        edit.put_effect(level, clip_id, e)
    b = style.get("backdrop")
    if b:
        try:
            edit.set_backdrop(level, clip_id, bool(b.get("on")), bool(b.get("hide")))
        except edit.EditError:
            pass
    else:
        c.pop("backdrop", None)
    return c
