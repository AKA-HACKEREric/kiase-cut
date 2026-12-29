"""KiaseDesign's document model: what 新增 / 開啟 / 儲存 work on (the file itself: kdesign.py).

A document is a KiaseCut project (`root`, kiasecut/project.py) used the way KiaseCut's 製圖 page uses one:

- an **artboard** is a 靜態複合片段 (a static compound: one picture, its tracks are the layers), `root["compounds"][kid]`.
  Its size is the compound's width / height; KiaseDesign's own keys on it: `design_fill` / `design_fill_on` (its fill, or
  transparent), `design_paint` (the rest of its paint - a gradient or picture fill, 邊框, 圓角: boardpaint) and `design_clip`
  (剪輯內容: what lies outside it is not drawn);
- a **page** is an entry of `root["pages"]`: `{"id", "name", "artboards": [{"kid", "x", "y"}], "pasteboard": kid or absent}`
  - its artboards with where they are on the page (px; the list from the bottom one up, as tracks are), and the area outside
  them (暫存區) as one more static compound that no export and no KiaseCut link ever shows: its layers lie under the artboards,
  its own top left corner is the page's (0, 0) (its width / height mean nothing but the unit its layers' places are counted in);
- a **layer** is a clip; its `id` is made once (edit.new_clip_id: random, unique in the whole document) and never changes -
  KiaseCut maps a linked artboard's layers by it;
- the **colour variables** are the project's 全局參數架 (`root["rack"]`);
- `root["design"]["frame"]`: the frame time-varying effects are frozen at (stored; only frame 0 is drawn today, WALLS.md #7).

Everything here is plain data (JSON): the undo history snapshots it. Core: QtCore / QtGui only, no widget.
"""
import math
import os
import uuid

from kiasecut import assets, edit, fx, gpu, library, project
from kiasecut.session import OPEN_PREFIX, level_view

ARTBOARD = (1280, 840)
ARTBOARD_FILL = "#ffffff"
ARTBOARD_GAP = 100          # between an artboard and the next one added to its page (px)
FPS = 30
PREVIEW = 512               # preview.png: the first artboard, its longer side at most this many px


# -- folders ------------------------------------------------------------------------------------------------------------
def cache_dir():
    """KiaseDesign's cache folder (made): the pictures of opened files (assets/, by hash) and new shapes' SVGs (media/).
    $XDG_CACHE_HOME when set (every platform: the tests' own home), else the system's cache folder."""
    base = os.environ.get("XDG_CACHE_HOME")
    if not base:
        from PySide6.QtCore import QStandardPaths
        base = QStandardPaths.writableLocation(QStandardPaths.GenericCacheLocation) or os.path.join(os.path.expanduser("~"), ".cache")
    d = os.path.join(base, "KiaseDesign")
    os.makedirs(d, exist_ok=True)
    return d


def media_dir():
    """Where built-in shapes write their SVG (WALLS.md #6: a shape is a picture file). A save copies what the layers use
    into the file's assets/ - nothing depends on this folder once saved."""
    d = os.path.join(cache_dir(), "media")
    os.makedirs(d, exist_ok=True)
    return d


# -- pages and artboards -----------------------------------------------------------------------------------------------
def _new_page_id():
    return "p" + uuid.uuid4().hex[:10]


def pages(root):
    """The document's pages (the list itself)."""
    return root.setdefault("pages", [])


def page_of(root, kid):
    """The page artboard (or pasteboard) kid is on, or None."""
    for pg in pages(root):
        if pg.get("pasteboard") == kid or any(a["kid"] == kid for a in pg.get("artboards") or ()):
            return pg
    return None


def artboard_ids(root, page=None):
    """The artboards' compound ids, in order: of one page, or of every page (not the components': components())."""
    comps = root.get("compounds") or {}
    return [a["kid"] for pg in ([page] if page is not None else [g for g in pages(root) if not g.get("component")])
            for a in pg.get("artboards") or () if a["kid"] in comps]


def first_artboard(root, page=None):
    return next(iter(artboard_ids(root, page)), None)


def first_level(root, page=None, make=False):
    """The level to open on page (None: the document's first page that is not a component's): its first artboard, else its
    pasteboard (a page may have no artboard) - made when make and it has none; None when there is neither."""
    pg = page if page is not None else next((g for g in pages(root) if not g.get("component")), None)
    if pg is None:
        return first_artboard(root)
    kid = first_artboard(root, pg)
    if kid is None:
        kid = pasteboard(root, pg, make)
    return kid


def add_artboard(root, page, size=ARTBOARD, name=None, at=None):
    """A new empty artboard on page (at: its top left corner on the page; else right of the others). Its compound id."""
    comps = root["compounds"]
    kid = edit.add_compound(root, static=True, size=tuple(size))
    boards = page.setdefault("artboards", [])
    comps[kid]["name"] = name or "畫板 {n}".format(n=len(boards) + 1)
    if at is None:
        right = [a["x"] + comps[a["kid"]]["width"] for a in boards if a["kid"] in comps]
        at = (max(right) + ARTBOARD_GAP if right else 0, 0)
    boards.append({"kid": kid, "x": at[0], "y": at[1]})
    return kid


def add_page(root, name=None, size=ARTBOARD, empty=False):
    """A new page with one empty artboard (empty: none - only its pasteboard). The page."""
    pg = {"id": _new_page_id(), "name": name or "頁面 {n}".format(n=len(pages(root)) + 1), "artboards": []}
    pages(root).append(pg)
    if empty:
        pasteboard(root, pg)
    else:
        add_artboard(root, pg, size)
    return pg


def pasteboard(root, page, make=True):
    """The compound id of page's pasteboard (暫存區: the layers outside every artboard), made when there is none yet."""
    kid = page.get("pasteboard")
    if kid in root["compounds"] or not make:
        return kid if kid in root["compounds"] else None
    kid = edit.add_compound(root, static=True, size=ARTBOARD)
    root["compounds"][kid]["name"] = "暫存區"
    root["compounds"][kid].update(design_fill_on=False, design_clip=False)
    page["pasteboard"] = kid
    return kid


# -- a page's artboards on the canvas: where they are, made, moved, sized, copied, deleted; layers moved between them ---------
SIZE_MAX = 16384            # an artboard's longer side at most (edit.resize_compound's limit)
COPY_NAME = "{name} 複本"


def is_pasteboard(root, kid):
    return any(pg.get("pasteboard") == kid for pg in pages(root))


def place_of(root, kid):
    """Artboard kid's {"kid", "x", "y"} on its page (the dict itself), or None (a pasteboard, or no artboard)."""
    for pg in pages(root):
        for a in pg.get("artboards") or ():
            if a["kid"] == kid:
                return a
    return None


def origin(root, kid):
    """(x, y) of level kid's top left corner on its page (px). A pasteboard's is the page's own (0, 0)."""
    a = place_of(root, kid)
    return (a.get("x", 0), a.get("y", 0)) if a else (0, 0)


def rect_of(root, kid):
    """(x, y, width, height) of level kid on its page."""
    x, y = origin(root, kid)
    lvl = root["compounds"][kid]
    return x, y, lvl["width"], lvl["height"]


def levels(root, page):
    """The page's levels from the bottom up, as they are drawn: its pasteboard (when it has one), then its artboards."""
    comps = root.get("compounds") or {}
    pb = page.get("pasteboard")
    return ([pb] if pb in comps else []) + artboard_ids(root, page)


def level_of(root, page, clip_id):
    """The id of the level of page that holds clip clip_id (inside its groups too), or None."""
    comps = root["compounds"]
    for kid in levels(root, page):
        if any(c["id"] == clip_id for c in project.walk_clips(comps[kid]["tracks"])):
            return kid
    return None


def artboard_at(root, page, x, y):
    """The artboard of page that page point (x, y) is on - the top one - or None (the pasteboard)."""
    for kid in reversed(artboard_ids(root, page)):
        bx, by, w, h = rect_of(root, kid)
        if bx <= x < bx + w and by <= y < by + h:
            return kid
    return None


def boxes(level, t_us=0, only=None):
    """The outlines of level's own layers on its canvas (canvasgeo.Box; a group as one GroupBox round its clips), the top one
    first, hidden ones left out - what the canvas picks and measures by (Preview.visible_boxes, without a selection).
    only: the ids of the level's own layers to measure (the others are not looked at); None: all."""
    from kiasecut.canvasgeo import Box, GroupBox
    W, H = level["width"], level["height"]

    def walk(tracks, t_us, g=None):
        out = []
        for tr in reversed(tracks):
            if tr["kind"] == "audio" or tr.get("hidden"):
                continue
            ax, ay = project.anchored(g, tr, t_us) if g is not None else (0.0, 0.0)
            shift = (ax * W / 2, -ay * H / 2)
            for c in tr["clips"]:
                if c["type"] == "filter" or c.get("transform") is None or (only is not None and g is None and c["id"] not in only):
                    continue
                t = t_us - c["start_us"]
                try:
                    if project.is_group(c):
                        b = GroupBox(c, W, H, t, walk(c["tracks"], project.source_time(c, t), c), shift)
                    else:
                        b = Box(c, W, H, t, shift)
                except Exception:                       # (a layer that cannot be measured is not in the way of the others)
                    continue
                b.locked = project.locked(tr)
                out.append(b)
        return out
    return walk(level["tracks"], t_us)


def extents(bxs):
    """(left, top, right, bottom) round boxes on their canvas, or None."""
    pts = [q for b in bxs for q in b.corners()]
    if not pts:
        return None
    xs, ys = [q.x() for q in pts], [q.y() for q in pts]
    return min(xs), min(ys), max(xs), max(ys)


def page_bounds(root, page, layers=True):
    """(left, top, right, bottom) round the page's artboards (and, layers, round what its pasteboard holds), px; None for
    a page with neither."""
    out = [(x, y, x + w, y + h) for x, y, w, h in (rect_of(root, kid) for kid in artboard_ids(root, page))]
    pb = pasteboard(root, page, make=False) if layers else None
    if pb:
        ext = extents(boxes(root["compounds"][pb]))
        if ext:
            out.append(ext)
    if not out:
        return None
    return min(r[0] for r in out), min(r[1] for r in out), max(r[2] for r in out), max(r[3] for r in out)


def free_spot(root, page, size, beside=None):
    """Where a new artboard of size goes on page without covering another: right of them all, ARTBOARD_GAP away, its top
    level with artboard beside's (the first one's)."""
    comps = root["compounds"]
    boards = [a for a in page.get("artboards") or () if a["kid"] in comps]
    if not boards:
        return 0, 0
    top = next((a for a in boards if a["kid"] == beside), boards[0])
    return max(a.get("x", 0) + comps[a["kid"]]["width"] for a in boards) + ARTBOARD_GAP, top.get("y", 0)


def _name_taken(root, page, name):
    comps = root["compounds"]
    return any(comps[k].get("name") == name for k in artboard_ids(root, page))


def new_artboard(root, page, size=ARTBOARD, at=None, name=None, beside=None):
    """A new empty artboard on page, on top of the others: at (its top left corner, px) or where it covers no other
    (free_spot). Its name is 畫板 n: one more than the page has artboards, or the next n no artboard of it has. Its compound id."""
    w, h = (max(1, min(SIZE_MAX, int(round(v)))) for v in size)
    if name is None:
        n = len(artboard_ids(root, page)) + 1
        while _name_taken(root, page, "畫板 {n}".format(n=n)):
            n += 1
        name = "畫板 {n}".format(n=n)
    at = free_spot(root, page, (w, h), beside) if at is None else (int(round(at[0])), int(round(at[1])))
    return add_artboard(root, page, (w, h), name, at)


def delete_artboard(root, kid):
    """Artboard kid and its layers taken off its page (the last one too: the page then has only its pasteboard)."""
    pg = page_of(root, kid)
    if pg is None or place_of(root, kid) is None:
        raise edit.EditError("no such artboard")
    pasteboard(root, pg)
    pg["artboards"] = [a for a in pg["artboards"] if a["kid"] != kid]
    root["compounds"].pop(kid, None)
    project.link(root)


FLAGS = ("hidden", "locked", "color")           # a layer's track's switches: a copy of the layer has them too
_OWN_KEYS = ("tracks", "name", "width", "height", "duration_us")


def board_data(root, kid):
    """What a copy of level kid (an artboard, a pasteboard) is made of, as it is now: its name, size, where it is on its
    page, its own keys (fill, 剪輯內容, 自動排版 ...) and its layers (edit.copy_clips: copies of the groups' content with them),
    the top one first, with their tracks' switches. Kept by the clipboard: the level may be gone when it is pasted."""
    src = root["compounds"][kid]
    order = edit.layers(src)                            # (top first)
    x, y = origin(root, kid)
    flags = {c["id"]: {f: t[f] for f in FLAGS if t.get(f)} for t in src["tracks"] for c in t["clips"]}
    return {"kid": kid, "name": src.get("name") or "", "size": [src["width"], src["height"]], "x": x, "y": y,
            "keys": {k: json_copy(v) for k, v in src.items() if k not in _OWN_KEYS},
            "clips": edit.copy_clips(src, [c["id"] for c in order], root) if order else None,
            "order": [c["id"] for c in order], "flags": {k: v for k, v in flags.items() if v}}


def map_board_paths(root, fn):
    """fn(path, role, clip) for the files the artboards themselves use (library.map_paths does the layers'): a picture
    fill or outline of theirs (design_paint, role "asset"), their effects' files."""
    from kiasecut import library
    comps = root.get("compounds") or {}
    for comp in comps.values():
        d = comp.get("design_paint")
        if isinstance(d, dict):
            for k in library.ASSET_PICTURES:
                if isinstance(d.get(k), str) and d[k]:
                    d[k] = fn(d[k], "asset", None)
        if comp.get("design_effects"):
            holder = {"id": "", "type": "compound", "effects": comp["design_effects"]}
            project.map_clip_paths(holder, comps, lambda s, role: fn(s, role, None))
            comp["design_effects"] = holder["effects"]


def fill_level(root, dst, data):
    """Level dst given what board_data kept: the keys and copies of the layers (ids of their own, groups with content of
    their own), in their order, their tracks' switches as they were."""
    for k, v in data["keys"].items():
        dst[k] = json_copy(v)
    if data.get("clips"):
        made = edit.paste_clips(root, dst, data["clips"], 0, own=True)
        edit.flatten_static(dst, root["fps"])
        edit.set_layer_order(dst, [c["id"] for c in made])
        for c, old in zip(made, data["order"]):
            flags = data["flags"].get(old)
            if flags:
                next(x for x in dst["tracks"] if c in x["clips"]).update(flags)


def duplicate_artboard(root, kid, at=None):
    """A copy of artboard kid - its size, fill, 剪輯內容 and layers (copies with ids of their own, groups with content of
    their own) - where it covers no other (at: its top left corner on the page instead), right above kid in the page's
    order. Its compound id."""
    pg = page_of(root, kid)
    data = board_data(root, kid)
    new = new_artboard(root, pg, data["size"], at=at, name=COPY_NAME.format(name=data["name"]), beside=kid)
    fill_level(root, root["compounds"][new], data)
    boards = pg["artboards"]
    boards.insert(next(i for i, a in enumerate(boards) if a["kid"] == kid) + 1, boards.pop())
    project.link(root)
    return new


def paste_artboards(root, page, boards, same_page=False):
    """Copies of the artboards board_data kept (boards) on page, on top of its others: together right of them all,
    ARTBOARD_GAP away, as they lay to each other; their top where it was (same_page: they were copied from this page) or
    level with the page's first artboard. A name the page has already gets 複本 after it. Their compound ids."""
    comps = root["compounds"]
    here = [a for a in page.get("artboards") or () if a["kid"] in comps]
    left, top = min(b["x"] for b in boards), min(b["y"] for b in boards)
    x0 = max(a.get("x", 0) + comps[a["kid"]]["width"] for a in here) + ARTBOARD_GAP if here else 0
    y0 = top if same_page or not here else here[0].get("y", 0)
    made = []
    for b in boards:
        name = b["name"] or None
        if name and _name_taken(root, page, name):
            name = COPY_NAME.format(name=name)
        new = new_artboard(root, page, b["size"], at=(x0 + b["x"] - left, y0 + b["y"] - top), name=name)
        fill_level(root, comps[new], b)
        made.append(new)
    project.link(root)
    return made


def drop_unused(root, before):
    """The compounds made since `before` (the ids there were) that nothing shows: paste_clips leaves the copy it made of a
    group's content behind when the group then gets content of its own (a group pasted from another document) - one more
    compound in the file, and an instance in it no one sees kept its component from being deleted."""
    comps = root["compounds"]
    new = set(comps) - set(before)
    while new:
        used = {a["kid"] for pg in pages(root) for a in pg.get("artboards") or ()}
        used |= {pg.get(k) for pg in pages(root) for k in ("pasteboard", "component")}
        used |= {h["compound_id"] for comp in comps.values() for t in project.all_tracks(comp["tracks"], inline=False)
                 for c in t["clips"] for h in project.compound_holders(c)}
        gone = [k for k in new if k not in used and not comps[k].get("fit")]
        if not gone:
            break
        for k in gone:
            comps.pop(k)
            new.discard(k)


def duplicate_page(root, page_id):
    """複製頁面: a copy of page page_id - its artboards where they are, with their names, and its pasteboard, every layer a
    copy with an id of its own - named 複本, right after it in the list. The new page."""
    pgs = pages(root)
    src = next((g for g in pgs if g["id"] == page_id), None)
    if src is None or is_component_page(src):
        raise edit.EditError("no such page")
    comps = root["compounds"]
    new = {k: json_copy(v) for k, v in src.items() if k not in ("id", "name", "artboards", "pasteboard")}
    new.update(id=_new_page_id(), name=COPY_NAME.format(name=src.get("name") or ""), artboards=[])
    pgs.insert(pgs.index(src) + 1, new)
    for a in list(src.get("artboards") or ()):
        if a["kid"] in comps:
            data = board_data(root, a["kid"])
            kid = add_artboard(root, new, data["size"], data["name"], (data["x"], data["y"]))
            fill_level(root, comps[kid], data)
    pb = pasteboard(root, src, make=False)
    if pb:
        data = board_data(root, pb)
        kid = edit.add_compound(root, static=True, size=tuple(data["size"]))
        comps[kid]["name"] = data["name"]
        new["pasteboard"] = kid
        fill_level(root, comps[kid], data)
    project.link(root)
    return new


def json_copy(v):
    import json
    return json.loads(json.dumps(v))


def move_artboard(root, kid, x, y):
    """Artboard kid's top left corner to page point (x, y), on whole px."""
    a = place_of(root, kid)
    if a is None:
        raise edit.EditError("no such artboard")
    a["x"], a["y"] = int(round(x)), int(round(y))


# 佈局指南 (Figma's layout grids): an artboard's design_grids, a list of
#   {"type": "grid" | "columns" | "rows", "visible": bool, "color": "#rrggbbaa",
#    "size": px (a grid's cell),
#    "count", "gutter" (px between two), "align": "stretch" | "start" | "center" | "end",
#    "margin" (px at both ends, stretch), "offset" (px from the edge it keeps to, the others), "width" (px each, the others)}
GRID_TYPES = ("grid", "columns", "rows")
GRID_COLOURS = {"grid": "#ff000019", "columns": "#ff00001a", "rows": "#0080ff1a"}


def new_grid(kind="columns"):
    """A layout grid as + makes it (Figma's: a 10 px grid; 5 columns or rows, stretched, gutter 20, margin 0)."""
    if kind == "grid":
        return {"type": "grid", "visible": True, "size": 10, "color": GRID_COLOURS["grid"]}
    return {"type": kind, "visible": True, "count": 5, "gutter": 20, "align": "stretch", "margin": 0, "offset": 0,
            "width": 80, "color": GRID_COLOURS[kind]}


def grids(lvl):
    """The artboard's layout grids (a list, maybe empty)."""
    g = lvl.get("design_grids")
    return [x for x in g if isinstance(x, dict) and x.get("type") in GRID_TYPES] if isinstance(g, list) else []


def grid_bands(g, length):
    """[(start, end)] px along the artboard's width (columns) or height (rows) of a columns / rows grid g on a side
    length px long."""
    n = max(1, int(g.get("count", 1) or 1))
    gutter = float(g.get("gutter", 0) or 0)
    how = g.get("align", "stretch")
    if how == "stretch":
        margin = float(g.get("margin", 0) or 0)
        w = (length - 2 * margin - gutter * (n - 1)) / n
        start = margin
    else:
        w = max(0.0, float(g.get("width", 0) or 0))
        total = n * w + gutter * (n - 1)
        off = float(g.get("offset", 0) or 0)
        start = off if how == "start" else length - total - off if how == "end" else (length - total) / 2 + off
    if w <= 0:
        return []
    return [(start + i * (w + gutter), start + i * (w + gutter) + w) for i in range(n)]


def grid_lines(lvl):
    """([x], [y]) px of the artboard the visible layout grids' edges are at - what a drag settles on (a square grid's
    lines too while there are not too many)."""
    W, H = lvl["width"], lvl["height"]
    xs, ys = [], []
    for g in grids(lvl):
        if not g.get("visible", True):
            continue
        if g["type"] == "grid":
            s = float(g.get("size", 0) or 0)
            if s >= 1 and W / s <= 400 and H / s <= 400:
                xs += [i * s for i in range(int(W // s) + 1)]
                ys += [i * s for i in range(int(H // s) + 1)]
        else:
            bands = grid_bands(g, W if g["type"] == "columns" else H)
            edges = [v for b in bands for v in b]
            (xs if g["type"] == "columns" else ys).extend(edges)
    return xs, ys


# 切圖 (slices): an artboard's design_slices, a list of {"id", "name", "x", "y", "w", "h"} (px of the artboard) - parts of it
# exported on their own (匯出), drawn as dashed outlines with their names; nothing of them is drawn in a picture.
def slices(lvl):
    s = lvl.get("design_slices")
    return [x for x in s if isinstance(x, dict) and x.get("id")] if isinstance(s, list) else []


def slices_of_page(root, page):
    """[(artboard id, slice)] of every artboard of page, the bottom artboard's first."""
    comps = root["compounds"]
    return [(kid, sl) for kid in artboard_ids(root, page) for sl in slices(comps[kid])]


def new_slice(lvl, rect, name=None):
    """A slice of rect (x, y, w, h px of the artboard, whole px) added to artboard lvl; the slice."""
    taken = {sl["id"] for sl in slices(lvl)}
    n = 1
    while f"slice{n}" in taken:
        n += 1
    x, y, w, h = (int(round(v)) for v in rect)
    sl = {"id": f"slice{n}", "name": name or "切圖 {n}".format(n=n), "x": x, "y": y, "w": max(1, w), "h": max(1, h)}
    lvl["design_slices"] = slices(lvl) + [sl]
    return sl


def align_places(rects, how):
    """{kid: (x, y)}: the artboards rects ({kid: (x, y, w, h)}, two or more) lined up by how (left / hcenter / right /
    top / vcenter / bottom) to the box around them all; only those that move."""
    if len(rects) < 2:
        return {}
    l = min(r[0] for r in rects.values())
    t = min(r[1] for r in rects.values())
    r_ = max(r[0] + r[2] for r in rects.values())
    b = max(r[1] + r[3] for r in rects.values())
    out = {}
    for kid, (x, y, w, h) in rects.items():
        nx, ny = x, y
        if how == "left":
            nx = l
        elif how == "right":
            nx = r_ - w
        elif how == "hcenter":
            nx = (l + r_) / 2 - w / 2
        elif how == "top":
            ny = t
        elif how == "bottom":
            ny = b - h
        elif how == "vcenter":
            ny = (t + b) / 2 - h / 2
        nx, ny = int(round(nx)), int(round(ny))
        if (nx, ny) != (x, y):
            out[kid] = (nx, ny)
    return out


def spacing_of(rects, axis=None):
    """(axis, [gaps]) between the rects ({kid: (x, y, w, h)}) in the order of their middles along axis ("x" / "y"; None:
    the one they spread in most), or None for fewer than two (as Preview.spacing)."""
    if len(rects) < 2:
        return None
    rs = list(rects.values())
    if axis not in ("x", "y"):
        cx = [r[0] + r[2] / 2 for r in rs]
        cy = [r[1] + r[3] / 2 for r in rs]
        axis = "x" if max(cx) - min(cx) >= max(cy) - min(cy) else "y"
    i = 0 if axis == "x" else 1
    order = sorted(rs, key=lambda r: r[i] + r[i + 2] / 2)
    return axis, [n[i] - (p[i] + p[i + 2]) for p, n in zip(order, order[1:])]


def space_places(rects, axis=None, gap=None):
    """{kid: (x, y)}: the rects ({kid: (x, y, w, h)}) with the same gap between every two neighbours along axis (spacing_of):
    gap px, or (None) their average; the first one stays. Only those that move."""
    sp = spacing_of(rects, axis)
    if sp is None:
        return {}
    axis, gaps = sp
    if gap is None:
        gap = sum(gaps) / len(gaps)
    i = 0 if axis == "x" else 1
    out, pos = {}, None
    for kid, r in sorted(rects.items(), key=lambda kv: kv[1][i] + kv[1][i + 2] / 2):
        pos = r[i] if pos is None else pos
        p = int(round(pos))
        if p != r[i]:
            out[kid] = (p, r[1]) if axis == "x" else (r[0], p)
        pos += r[i + 2] + gap
    return out


def order_artboards(root, page, kids_top_first):
    """The page's artboards in this order, the top one first (every one of them named: EditError)."""
    boards = {a["kid"]: a for a in page.get("artboards") or ()}
    kids = list(dict.fromkeys(kids_top_first))
    if set(kids) != set(boards):
        raise edit.EditError("the order names every artboard")
    page["artboards"] = [boards[k] for k in reversed(kids)]


def _plus(v, d):
    """A number (or every key of a curve) plus d."""
    from kiasecut import curves
    if curves.is_animated(v):
        return dict(v, keys=[[k[0], round(k[1] + d, 6) if isinstance(k[1], (int, float)) else k[1]] + list(k[2:]) for k in v["keys"]])
    return round(v + d, 6) if isinstance(v, (int, float)) and not isinstance(v, bool) else v


def shift_layers(clips, dx, dy, W, H):
    """The layers clips of a W x H level moved by (dx, dy) px (y down): their x / y are in half-canvases, y up. One bound
    to a parent among them follows it."""
    ids = {c["id"] for c in clips}
    for c in clips:
        tf = c.get("transform")
        if tf is None or c.get("parent") in ids:
            continue
        if dx:
            tf["x"] = _plus(tf.get("x", 0.0), dx / (W / 2))
        if dy:
            tf["y"] = _plus(tf.get("y", 0.0), -dy / (H / 2))


def resize_artboard(root, kid, size, at=None):
    """Artboard kid becomes size (width, height) with its top left corner at page point at (None: where it is); its layers
    stay where they are on the page and as big as they are (their numbers, counted in canvases, are set anew:
    edit.resize_compound with scale 1). 剪輯內容 then cuts what the new edge leaves outside."""
    a = place_of(root, kid)
    lvl = root["compounds"][kid]
    w0, h0 = lvl["width"], lvl["height"]
    w, h = (max(1, min(SIZE_MAX, int(round(v)))) for v in size)
    x0, y0 = origin(root, kid)
    x, y = (x0, y0) if at is None or a is None else (int(round(at[0])), int(round(at[1])))
    if (w, h) != (w0, h0):
        edit.resize_compound(root, kid, (w, h), scale=1.0)      # (the content stays in the middle, each clip its size in px)
    dx, dy = (x0 + w0 / 2) - (x + w / 2), (y0 + h0 / 2) - (y + h / 2)
    shift_layers(edit.layers(lvl), dx, dy, w, h)
    if a is not None:
        a["x"], a["y"] = x, y
    return lvl


def move_layers(root, page, src, clip_ids, dst):
    """The layers clip_ids of level src (its own layers, not those inside its groups) put on top of level dst of the same
    page (None: the pasteboard, made when the page has none) in the order they had, where they are on the page and as big:
    their numbers are set anew for dst's size (edit.resize_compound with scale 1 does it for a level; here through a level
    made for the move). Each keeps its id. Returns dst's id."""
    comps = root["compounds"]
    dst = pasteboard(root, page) if dst is None else dst
    if dst == src:
        return dst
    a, b = comps[src], comps[dst]
    moving = [(t, c) for t in a["tracks"] if t["kind"] != "audio" for c in t["clips"] if c["id"] in set(clip_ids)]
    if not moving:
        return dst
    clips = [c for _t, c in moving]
    for t, c in moving:
        t["clips"].remove(c)
    a["tracks"][:] = [t for t in a["tracks"] if t["clips"] or not any(t is m for m, _c in moving)]
    wa, ha, wb, hb = a["width"], a["height"], b["width"], b["height"]
    if (wa, ha) != (wb, hb):
        tmp = "_move_layers"
        comps[tmp] = {"name": tmp, "static": True, "width": wa, "height": ha, "duration_us": 1,
                      "tracks": [{"id": "t0", "kind": "video", "name": "", "clips": clips}]}
        try:
            edit.resize_compound(root, tmp, (wb, hb), scale=1.0)
        finally:
            comps.pop(tmp, None)
    (ax, ay), (bx, by) = origin(root, src), origin(root, dst)
    shift_layers(clips, (ax + wa / 2) - (bx + wb / 2), (ay + ha / 2) - (by + hb / 2), wb, hb)
    video = [t for t in b["tracks"] if t["kind"] != "audio"]
    at = b["tracks"].index(video[-1]) + 1 if video else 0
    for i, (t, c) in enumerate(moving):
        flags = {k: v for k, v in t.items() if k in ("hidden", "locked", "color")}
        b["tracks"].insert(at + i, dict(flags, id=edit.new_track_id(b), kind="video", name=c.get("name") or "video", clips=[c]))
    edit.flatten_static(b, root["fps"])
    project.link(root)
    return dst


def frame(root):
    """The frame time-varying effects are frozen at."""
    try:
        return max(0, int((root.get("design") or {}).get("frame") or 0))
    except (TypeError, ValueError):
        return 0


def set_frame(root, n):
    root.setdefault("design", {})["frame"] = max(0, int(n))


# -- new documents -----------------------------------------------------------------------------------------------------
def new(size=ARTBOARD):
    """(root, artboard id) of a new, empty document: one page, one artboard."""
    root = project.new(*size, FPS)
    root["design"] = {"frame": 0}
    root["pages"] = []
    edit.ROOTS.append(root)
    try:
        pg = add_page(root, size=size)
    finally:
        edit.ROOTS.pop()
    project.link(root)
    return root, pg["artboards"][0]["kid"]


def new_empty(size=ARTBOARD):
    """(root, pasteboard id) of a new document with no artboard: one page holding only its pasteboard (畫板 are made by
    the user: the artboard tool, 新增畫板)."""
    root = project.new(*size, FPS)
    root["design"] = {"frame": 0}
    root["pages"] = []
    edit.ROOTS.append(root)
    try:
        pg = add_page(root, empty=True)
    finally:
        edit.ROOTS.pop()
    project.link(root)
    return root, pg["pasteboard"]


def _shape(root, level, key, c1, c2, name, x, y, w=None, h=None):
    """A built-in shape layer (assets key "shape.rect" / "shape.circle" / ...) placed at transform x, y (half-canvas
    units, y up), sized w x h canvas px."""
    W, H = level["width"], level["height"]
    p = assets.make(assets.get(key), c1, c2, W, H)
    if w:
        p["w"] = w
    if h:
        p["h"] = h
    path = assets.store(media_dir(), p)
    c = library.place_item(level, assets.item(p, path), None, 0)
    c["asset"] = p                              # (WALLS.md #6: MainWindow.on_shape_drawn's glue, copied)
    edit.rename_clip(level, c["id"], name)
    edit.set_param(level, c["id"], "transform", "x", x)
    edit.set_param(level, c["id"], "transform", "y", y)
    return c


def demo():
    """(root, artboard id) of the demo document the tests, the screenshots and the QA pass ask for (the program starts on
    its home tab, not with this): an artboard with a background, a rectangle, an ellipse, a text, a group (a star with a
    node effect, a badge) and a boolean group (a square minus a circle)."""
    root, kid = new()
    level = root["compounds"][kid]
    edit.ROOTS.append(root)                     # (edits of a compound's content look up the root through edit.ROOTS)
    try:
        _shape(root, level, "shape.rect", "#f4f1ea", "#000000", "Background", 0, 0, *ARTBOARD)
        _shape(root, level, "shape.rect", "#3d7bd9", "#000000", "Rectangle", -0.55, 0.25, 300, 180)
        _shape(root, level, "shape.circle", "#e8a33d", "#000000", "Ellipse", 0.0, 0.2, 220, 220)
        a = _shape(root, level, "shape.rect", "#2f9e6a", "#000000", "Square", -0.55, -0.45, 220, 220)
        b = _shape(root, level, "shape.circle", "#d94b4b", "#000000", "Hole", -0.45, -0.35, 160, 160)
        g = edit.make_group(root, level, [a["id"], b["id"]])
        edit.set_group_boolean(level, g["id"], "subtract")
        edit.rename_clip(level, g["id"], "Boolean")
        s1 = _shape(root, level, "shape.star", "#8a4fd1", "#000000", "Star", 0.5, -0.4, 200, 200)
        s2 = _shape(root, level, "shape.roundrect", "#ffd34d", "#000000", "Badge", 0.62, -0.62, 160, 50)
        edit.add_effect(level, s1["id"], fx.GRAPH)          # (a node effect: what the node editor shows when the star is picked)
        g2 = edit.make_group(root, level, [s1["id"], s2["id"]])
        edit.rename_clip(level, g2["id"], "Group")
        t = edit.add_text(level, 0, "KiaseDesign", style={"size": 9.0, "color": [0.12, 0.12, 0.14]})
        edit.rename_clip(level, t["id"], "Title")
        edit.set_param(level, t["id"], "transform", "x", 0.12)
        edit.set_param(level, t["id"], "transform", "y", 0.72)
        edit.flatten_static(level, root["fps"])
    finally:
        edit.ROOTS.pop()
    return root, kid


# -- pictures ----------------------------------------------------------------------------------------------------------
def artboard_view(root, kid):
    """The project-like dict the renderer is given for artboard kid (session.level_view), on a clear background."""
    return dict(level_view(root, [OPEN_PREFIX + kid], root["compounds"][kid]), clear_under=True)


BOARD_CLIP = "@board"       # the clip (and compound) id of an artboard drawn as one object (board_view)


def board_fx(lvl):
    """Whether the artboard has effects of its own that are on (design_effects): it is then drawn as one object, its
    effects over the whole of it (board_view)."""
    return any(not e.get("disabled") for e in lvl.get("design_effects") or [])


def rounded_paths(w, h, r):
    """A path mask's parts (masks.PATH: 0 - 1 across a w x h frame) of a w x h rectangle with corners rounded by r px."""
    r = max(0.0, min(r, w / 2, h / 2))
    k = 0.5522847 * r
    pts = [(r, 0, -k, 0, 0, 0), (w - r, 0, 0, 0, k, 0), (w, r, 0, -k, 0, 0), (w, h - r, 0, 0, 0, k),
           (w - r, h, k, 0, 0, 0), (r, h, 0, 0, -k, 0), (0, h - r, 0, k, 0, 0), (0, r, 0, 0, 0, -k)]
    return [{"nodes": [[x / w, y / h, ix / w, iy / h, ox / w, oy / h] for x, y, ix, iy, ox, oy in pts], "closed": True}]


def board_view(root, kid, view=None):
    """Artboard kid as one object, as a layer is drawn: one compound clip (BOARD_CLIP) of its fill, its layers and its
    outline (KiaseCut's board_assets: what KiaseCut's link makes of them), cut to its rounded corners while it cuts its
    content (a path mask), with the artboard's effects - on a clear canvas as big as the artboard. view: the level's view
    to draw it from (the canvas's, with what is being dragged), else artboard_view. Its opacity and blend mode are not in it:
    they are how it is laid on what is under it."""
    from kiasecut.importers.kdesign import board_assets
    lvl = root["compounds"][kid]
    v = view if view is not None else artboard_view(root, kid)
    W, H = v["width"], v["height"]
    dur = int(lvl.get("duration_us") or 1)
    fill, outline = board_assets(lvl)

    def layer(p, cid):
        c = {"id": cid, "type": "image", "name": "", "start_us": 0, "duration_us": dur, "source_start_us": 0, "asset": p,
             "media": {"path": "", "width": W, "height": H}, "transform": {}}
        return {"id": cid, "kind": "video", "name": "", "clips": [c]}
    tracks = ([layer(fill, "@fill")] if fill else []) + list(v["tracks"]) + ([layer(outline, "@stroke")] if outline else [])
    comps = dict(v.get("compounds") or root["compounds"])

    def holding(cid, tracks):                       # (a clip showing a compound of these tracks, as big as the artboard)
        comps[cid] = {"name": lvl.get("name") or "", "width": W, "height": H, "duration_us": dur, "static": True, "tracks": tracks}
        return {"id": cid, "type": "compound", "name": "", "start_us": 0, "duration_us": dur, "source_start_us": 0,
                "compound_id": cid, "compound": comps[cid], "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
    from . import boardpaint
    r = boardpaint.radius(lvl)
    if r > 0 and lvl.get("design_clip", True):     # (cut before the effects: a clip's mask cuts what its effects made too)
        cut = holding(BOARD_CLIP + "/cut", tracks)
        cut["mask"] = {"kind": "path", "paths": rounded_paths(W, H, r), "pth_w": W, "pth_h": H}
        tracks = [{"id": BOARD_CLIP + "/cut", "kind": "video", "name": "", "clips": [cut]}]
    clip = holding(BOARD_CLIP, tracks)
    clip["effects"] = json_copy(lvl.get("design_effects") or [])
    return dict(v, compounds=comps, tracks=[{"id": BOARD_CLIP, "kind": "video", "name": "", "clips": [clip]}], clear_under=True)


def picture(root, kid, longest=None, fill=True):
    """Artboard kid as a QImage, drawn with the core's CPU renderer at frame 0: its layers over its own fill (fill;
    transparent when it has none), cut to its rounded corners, its outline over them (boardpaint.picture). longest: its
    longer side in px (None: the artboard's own size)."""
    from kiasecut import render
    lvl = root["compounds"][kid]
    k = min(1.0, longest / max(lvl["width"], lvl["height"])) if longest else 1.0
    w, h = max(1, round(lvl["width"] * k)), max(1, round(lvl["height"] * k))
    gpu.ui_lock.acquire()                               # (the canvas's thread for the other artboards takes turns)
    was = gpu.enabled
    gpu.enabled = False
    from . import boardpaint
    fx_on = board_fx(lvl) and fill
    try:
        img = render.Renderer().render(board_view(root, kid) if fx_on else artboard_view(root, kid), 0, w, h, alpha=True)
    finally:
        gpu.enabled = was
        gpu.ui_lock.release()
    return boardpaint.picture(lvl, img, fill, whole=fx_on)


def preview(root):
    """preview.png's picture: the first artboard, small. None when the document has no artboard."""
    kid = first_artboard(root)
    return picture(root, kid, PREVIEW) if kid else None


# -- components (元件): KiaseCut's static components (components.py), each kept on a page of its own that is not listed with
#    the others (the page's one "artboard" is the component): it is edited there as any artboard; the canvas, the lists and
#    the KiaseCut importer leave those pages out (is_component_page). Instances are compound clips showing it. ------------
def is_component_page(page):
    return bool(page) and bool(page.get("component"))


def components(root):
    """The document's components' compound ids, in the order they were made."""
    comps = root.get("compounds") or {}
    return [pg["component"] for pg in pages(root) if pg.get("component") in comps]


def component_page(root, kid):
    return next((pg for pg in pages(root) if pg.get("component") == kid), None)


def is_component(root, kid):
    return component_page(root, kid) is not None


def _instance_tf(level, comp, cx, cy):
    """The transform that shows comp at its own size with its middle at level px (cx, cy)."""
    W, H, w, h = level["width"], level["height"], comp["width"], comp["height"]
    k = 1.0 / min(W / w, H / h)                  # (a compound clip at scale 1 is fitted into its level: canvasgeo.base_size)
    return {"x": round((cx - W / 2) / (W / 2), 5), "y": round((H / 2 - cy) / (H / 2), 5), "scale": k, "rotation": 0.0,
            "opacity": 1.0}


def make_component(root, kid, clip_ids, name=None):
    """建立元件: the layers clip_ids of level kid (its own) become a new component as big as they are, kept on its own page,
    and an instance of it takes their place, where they were and as big. (component's id, the instance)."""
    comps = root["compounds"]
    lvl = comps[kid]
    own = [c["id"] for c in edit.layers(lvl) if c["id"] in set(clip_ids)]
    if not own:
        raise edit.EditError("建立元件：先選這個畫板上的圖層")
    ext = extents(boxes(lvl, 0, only=set(own)))
    if ext is None:
        raise edit.EditError("建立元件：選的圖層沒有大小")
    l, t = math.floor(ext[0]), math.floor(ext[1])
    w, h = max(1, math.ceil(ext[2]) - l), max(1, math.ceil(ext[3]) - t)
    W, H = lvl["width"], lvl["height"]
    clip = edit.make_compound(root, lvl, own, static=True, component=True)
    ckid = clip["compound_id"]
    comp = comps[ckid]
    comp["name"] = name or "元件 {n}".format(n=len(components(root)) + 1)
    comp.update(design_fill_on=False, design_clip=False)
    edit.resize_compound(root, ckid, (w, h), scale=1.0)          # (each layer its size in px, the middle where it was)
    shift_layers(edit.layers(comp), (W - w) / 2 - l, (H - h) / 2 - t, w, h)
    clip["name"] = comp["name"]
    clip["transform"] = _instance_tf(lvl, comp, l + w / 2, t + h / 2)
    pages(root).append({"id": _new_page_id(), "name": comp["name"], "component": ckid, "artboards": [{"kid": ckid, "x": 0, "y": 0}]})
    edit.flatten_static(lvl, root["fps"])
    project.link(root)
    return ckid, clip


def add_instance(root, lvl, comp_kid, cx, cy):
    """An instance of component comp_kid on top of level lvl, its middle at level px (cx, cy), at the component's own size."""
    clip = edit.place_compound(root, lvl, comp_kid, None, 0)
    clip["transform"] = _instance_tf(lvl, root["compounds"][comp_kid], cx, cy)
    edit.flatten_static(lvl, root["fps"])
    return clip


def instances(root, comp_kid):
    """[(level id, clip)] of the clips showing component comp_kid, anywhere in the document (inside groups and other
    components too)."""
    return [(kid, c) for kid, comp in (root.get("compounds") or {}).items() for c in project.walk_clips(comp["tracks"])
            if c.get("type") == "compound" and c.get("compound_id") == comp_kid]


def delete_component(root, comp_kid):
    """A component no instance shows any more goes, with its page (and from its set: a set left empty goes too)."""
    if instances(root, comp_kid):
        raise edit.EditError("這個元件還有實例在用")
    pg = component_page(root, comp_kid)
    if pg is not None:
        pages(root).remove(pg)
    sid = set_of(root, comp_kid)
    root["compounds"].pop(comp_kid, None)
    if sid and not variants(root, sid):
        (root.get("component_sets") or {}).pop(sid, None)


# -- variants (變體): components put in a set (root["component_sets"] {set id: {"name"}}), each with its variant name
#    (comp["variant"] {"set", "name"}); an instance picks one of the set - swap_instance, as for any other component ----
def set_of(root, kid):
    """The id of the set component kid is a variant of, or None."""
    v = ((root.get("compounds") or {}).get(kid) or {}).get("variant") or {}
    return v.get("set") if v.get("set") in (root.get("component_sets") or {}) else None


def variants(root, sid):
    """The components of set sid, in the order they were made."""
    comps = root.get("compounds") or {}
    return [k for k in components(root) if (comps[k].get("variant") or {}).get("set") == sid]


def variant_name(root, kid):
    return ((root["compounds"].get(kid) or {}).get("variant") or {}).get("name") or ""


def label_of(root, kid):
    """What the lists call component kid: its name, or "set / variant" for a variant."""
    sid = set_of(root, kid)
    if sid is None:
        return root["compounds"][kid].get("name") or ""
    return "{s} / {v}".format(s=root["component_sets"][sid].get("name") or "", v=variant_name(root, kid))


def _new_id(taken, head):
    return next(f"{head}{i}" for i in range(1, len(taken) + 2) if f"{head}{i}" not in taken)


def combine_variants(root, kids, name=None):
    """合併成變體: components kids become the variants of one new set (each named by its name, or a set's variant by its
    variant name; a set they were in loses them). The set's id."""
    kids = [k for k in dict.fromkeys(kids) if k in components(root)]
    if len(kids) < 2:
        raise edit.EditError("合併成變體：至少要兩個元件")
    sets = root.setdefault("component_sets", {})
    comps = root["compounds"]
    sid = "set" + uuid.uuid4().hex[:10]
    sets[sid] = {"name": name or comps[kids[0]].get("name") or "元件組"}
    for k in kids:
        old = set_of(root, k)
        comps[k]["variant"] = {"set": sid, "name": variant_name(root, k) if old else comps[k].get("name") or ""}
        if old and not variants(root, old):
            sets.pop(old, None)
    return sid


def add_variant(root, kid, name=None):
    """加入變體: a copy of component kid (its layers with ids of their own, its parameters on them, its size) as another
    variant of its set - made of kid and it when kid is in none. The copy's id."""
    comps = root["compounds"]
    src = comps[kid]
    new = edit.add_compound(root, static=True, size=(src["width"], src["height"]))
    dst = comps[new]
    for k, v in src.items():
        if k not in ("tracks", "name", "width", "height", "duration_us", "params", "variant"):
            dst[k] = json_copy(v)
    order = edit.layers(src)                            # (top first)
    idmap = {}
    if order:
        made = edit.paste_clips(root, dst, edit.copy_clips(src, [c["id"] for c in order], root), 0, own=True)
        edit.flatten_static(dst, root["fps"])
        edit.set_layer_order(dst, [c["id"] for c in made])
        a, b = list(project.walk_clips(src["tracks"])), list(project.walk_clips(dst["tracks"]))
        if len(a) == len(b) and all(x["type"] == y["type"] for x, y in zip(a, b)):
            idmap = {x["id"]: y["id"] for x, y in zip(a, b)}
    params = []
    for p in json_copy(src.get("params") or []):
        p["binds"] = [[idmap[cid], prop] for cid, prop in p.get("binds") or [] if cid in idmap]
        if p.get("exprs"):
            p["exprs"] = {f"{idmap[k.split(':', 1)[0]]}:{k.split(':', 1)[1]}": v for k, v in p["exprs"].items()
                          if k.split(":", 1)[0] in idmap}
        params.append(p)
    dst["params"] = params
    sid = set_of(root, kid)
    if sid is None:
        sets = root.setdefault("component_sets", {})
        sid = "set" + uuid.uuid4().hex[:10]
        sets[sid] = {"name": src.get("name") or "元件組"}
        src["variant"] = {"set": sid, "name": "預設"}
    taken = {variant_name(root, k) for k in variants(root, sid)}
    vname = name or next(f"變體 {i}" for i in range(2, len(taken) + 3) if f"變體 {i}" not in taken)
    dst["name"] = f"{root['component_sets'][sid]['name']} {vname}"
    dst["variant"] = {"set": sid, "name": vname}
    pages(root).append({"id": _new_page_id(), "name": dst["name"], "component": new, "artboards": [{"kid": new, "x": 0, "y": 0}]})
    project.link(root)
    return new


def swap_instance(root, lvl, cid, comp_kid):
    """替換 (a variant picked, or another component): instance cid of level lvl shows component comp_kid; its own values
    of parameters the new one has too - the same name and kind - stay; it keeps its middle and how much bigger than its
    component it is drawn."""
    comps = root["compounds"]
    c = edit.find(lvl, cid)[1]
    old = comps.get(c.get("compound_id"))
    new = comps[comp_kid]
    if old is new:
        return c
    if project.contains(root, comp_kid, next((k for k, v in comps.items() if v is lvl), None)):
        raise edit.EditError("元件不能放進自己裡面")
    by = {(p["name"], p["kind"]): p["id"] for p in new.get("params") or []}
    was = {p["id"]: (p["name"], p["kind"]) for p in (old or {}).get("params") or []}
    for held in ("params", "places"):
        own = c.get(held) or {}
        moved = {by[was[pid]]: v for pid, v in own.items() if pid in was and was[pid] in by}
        if moved:
            c[held] = moved
        else:
            c.pop(held, None)
    W, H = lvl["width"], lvl["height"]
    tf = c.setdefault("transform", {})
    if old is not None:
        k_old, k_new = min(W / old["width"], H / old["height"]), min(W / new["width"], H / new["height"])
        for key in ("scale", "scale_y"):
            if key in tf and not isinstance(tf[key], (dict, list)):
                tf[key] = tf[key] * k_old / k_new
    if old is not None and c.get("name") in (old.get("name"), label_of(root, c["compound_id"])):
        c["name"] = label_of(root, comp_kid)            # (a name of its own stays)
    c["compound_id"] = comp_kid
    project.link(root)
    return c
