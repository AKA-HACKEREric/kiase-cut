"""自動排版 (auto layout, as Figma's / Lunacy's): a group - or a static level (an artboard) - whose layers are put in a row, a
column or rows that wrap, with a gap between them (or the room shared out: 平均分配), padding inside its frame and an
alignment; each of its layers is as big as it is (固定) or fills the room (填滿), or keeps out of it (絕對位置: where it is,
or as big as the frame - a button's background).

Settings - on the group's compound (shared by its copies) or on the level itself: comp["auto_layout"]
    {"dir": "row" | "column" | "wrap", "gap": px, "spread": bool (平均分配), "pad": [top, right, bottom, left] px,
     "align": [main, cross] ("start" | "center" | "end"), "size": [w mode, h mode] ("hug" | "fixed"),
     "x", "y": the frame's top left (px of its canvas), "w", "h": the frame's size (worked out when it hugs)}
A layer's own: clip["layout"] {"w": "fixed" | "fill", "h": ..., "absolute": bool}.
(One made in KiaseCut says so - "basis": "own" - and has rules of its own, worked out for the moment drawn: layoutrun.py.
Nothing here touches those but arrange(), which both use.)

The layers go in the order the layer list shows them, top first (left to right, top to bottom). A group's frame is in the
canvas its layers are in (a group's canvas is its level's); a level's frame is the level (its "size" is fixed).

relayout(level, t) puts the layers where the layout says, in place (KiaseDesign after every edit: what is stored is what
is drawn and what the canvas picks); laid_out(tracks, W, H, t) gives tracks with copies of what moves - what components.
content does for an instance whose parameters change the size of a layout's layers (a text parameter: a button widens),
at every frame drawn. A project that uses no auto layout pays nothing: has() looks only at compounds that say they have one.
"""
import copy

from . import curves, layoutrun, project

DEFAULT = {"dir": "row", "gap": 10.0, "spread": False, "pad": [0.0, 0.0, 0.0, 0.0], "align": ["start", "start"],
           "size": ["hug", "hug"]}
DIRS = ("row", "column", "wrap")
ALIGNS = ("start", "center", "end")
EPS = 1e-3                   # (px: closer than this is where it is - stored numbers are rounded)


def settings(holder):
    """The auto layout of a group clip (its compound's) or of a level, with its defaults filled in; None when it has none."""
    comp = holder.get("compound") if project.is_group(holder) else holder
    s = (comp or {}).get("auto_layout")
    if not isinstance(s, dict):
        return None
    out = copy.deepcopy(DEFAULT)
    out.update(copy.deepcopy(s))
    return out


def change(s, key, v):
    """A setting of the stored settings s made v: dir, gap, spread, w, h, "pad:i", "align:i", "size:i"."""
    if key.startswith(("pad:", "align:", "size:")):
        name, i = key.split(":")
        base = {"pad": [0.0, 0.0, 0.0, 0.0], "align": ["start", "start"], "size": ["hug", "hug"]}[name]
        arr = list(s.get(name) or base)
        arr[int(i)] = v
        s[name] = arr
    else:
        s[key] = v
    if key.startswith("size:") and v == "fixed":
        s.setdefault("w", 100.0)
        s.setdefault("h", 100.0)


def change_layer(c, key, v):
    """Layer c's own way in its layout: w / h ("fixed" / "fill"), absolute."""
    own = c.setdefault("layout", {})
    own[key] = v
    if not any(own.values()) or own == {"w": "fixed", "h": "fixed"}:
        c.pop("layout", None)


def has(tracks, _depth=0):
    """Whether anything in tracks (groups inside too) has an auto layout."""
    if _depth > 12:
        return False
    for tr in tracks:
        for c in tr.get("clips") or ():
            if project.is_group(c) and ((c.get("compound") or {}).get("auto_layout") or has(c.get("tracks") or (), _depth + 1)):
                return True
    return False


def _own(c):
    return c.get("layout") or {}


def _flow(tracks, t_us, fps):
    """The layers in the layout's flow, in layer-list order (top first), and the absolute ones: ([clips], [clips])."""
    from . import render
    flow, absolute = [], []
    for tr in reversed(tracks):
        if tr.get("kind") == "audio" or tr.get("hidden"):
            continue
        for c in sorted(tr["clips"], key=lambda k: k["start_us"]):
            if c.get("transform") is None or c["type"] == "filter" or c.get("matte_only") or not render.on_frame(c, t_us, fps):
                continue
            (absolute if _own(c).get("absolute") else flow).append(c)
    return flow, absolute


def _measure(c, W, H, t, fps=30.0):
    """(w, h, box) of layer c at its time t: its upright extents on its canvas (a group's: round its layers)."""
    from .canvasgeo import layer_box
    b = layer_box(c, W, H, t, fps)
    l, r, top, bot = b.extents()
    return r - l, bot - top, b


def plan(tracks, s, W, H, t_us, fps=30.0):
    """{clip id: (centre x, centre y, w or None, h or None)} - where each layer of a layout goes (px of its canvas) and the size
    it is given when it fills (None: its own) - and the frame (x, y, w, h)."""
    flow, absolute = _flow(tracks, t_us, fps)
    sizes = {}
    for c in flow + absolute:
        t = t_us - c["start_us"]
        sizes[c["id"]] = _measure(c, W, H, t, fps)
    out, frame = arrange(flow, absolute, sizes, s)
    for c in absolute:                                       # (the way it does not fill it stays where it is)
        if c["id"] in out:
            x, y, w, h = out[c["id"]]
            b = sizes[c["id"]][2]
            out[c["id"]] = (b.cx if w is None else x, b.cy if h is None else y, w, h)
    return out, frame, sizes


def arrange(flow, absolute, sizes, s):
    """({clip id: (centre x, centre y, w or None, h or None)}, the frame (x, y, w, h)) of layers as big as sizes says ({clip
    id: (w, h, ...)}) laid out by the settings s. An absolute layer is there when it fills: None, the way it does not."""
    top, right, bottom, left = (float(v) for v in (list(s["pad"]) + [0, 0, 0, 0])[:4])
    gap = float(s["gap"])
    row = s["dir"] != "column"
    main = lambda c: sizes[c["id"]][0 if row else 1]
    cross = lambda c: sizes[c["id"]][1 if row else 0]
    fixed_w, fixed_h = (m == "fixed" for m in (list(s["size"]) + ["hug", "hug"])[:2])
    fx, fy = float(s.get("x", 0.0)), float(s.get("y", 0.0))
    fw, fh = float(s.get("w", 0.0) or 0.0), float(s.get("h", 0.0) or 0.0)
    fixed_main, fixed_cross = (fixed_w, fixed_h) if row else (fixed_h, fixed_w)
    inner_main = ((fw if row else fh) - (left + right if row else top + bottom)) if fixed_main else None
    inner_cross = ((fh if row else fw) - (top + bottom if row else left + right)) if fixed_cross else None
    fills = lambda c, axis: _own(c).get(axis) == "fill"
    main_axis, cross_axis = ("w", "h") if row else ("h", "w")
    # lines: wrap breaks where the next would pass the frame's inner width
    lines = [[]]
    for c in flow:
        if s["dir"] == "wrap" and inner_main is not None and lines[-1]:
            used = sum(main(k) for k in lines[-1]) + gap * len(lines[-1])
            if used + main(c) > inner_main + EPS:
                lines.append([])
        lines[-1].append(c)
    out = {}
    line_sizes = []
    for line in lines:
        grow = [c for c in line if fills(c, main_axis)] if inner_main is not None else []
        rest = sum(main(c) for c in line if c not in grow)
        n = len(line)
        g = gap
        if s.get("spread") and inner_main is not None and n > 1 and not grow:
            g = max(0.0, (inner_main - rest) / (n - 1))
        free = (inner_main - rest - g * max(0, n - 1)) if inner_main is not None else 0.0
        each = max(0.0, free / len(grow)) if grow else 0.0
        mains = [each if c in grow else main(c) for c in line]
        total = sum(mains) + g * max(0, n - 1)
        line_sizes.append((line, mains, g, total, max((cross(c) for c in line if not fills(c, cross_axis)), default=0.0)))
    content_main = max((ls[3] for ls in line_sizes), default=0.0)
    content_cross = sum(ls[4] for ls in line_sizes) + gap * max(0, len(line_sizes) - 1)
    frame_main = (inner_main if inner_main is not None else content_main) + (left + right if row else top + bottom)
    frame_cross = (inner_cross if inner_cross is not None else content_cross) + (top + bottom if row else left + right)
    fw2, fh2 = (frame_main, frame_cross) if row else (frame_cross, frame_main)
    start_main = fx + left if row else fy + top
    start_cross = fy + top if row else fx + left
    room_main = frame_main - (left + right if row else top + bottom)
    room_cross = frame_cross - (top + bottom if row else left + right)
    a_main, a_cross = (list(s["align"]) + ["start", "start"])[:2]
    k = {"start": 0.0, "center": 0.5, "end": 1.0}
    across = start_cross + (room_cross - content_cross) * k.get(a_cross, 0.0) if len(line_sizes) > 1 else start_cross
    for line, mains, g, total, line_cross in line_sizes:
        at = start_main + (room_main - total) * k.get(a_main, 0.0)
        lc = line_cross if len(line_sizes) > 1 else room_cross
        for c, m in zip(line, mains):
            cr = lc if fills(c, cross_axis) else cross(c)
            pos_cross = across + (lc - cr) * k.get(a_cross, 0.0)
            cx_main, cx_cross = at + m / 2, pos_cross + cr / 2
            w_new = m if fills(c, main_axis) and inner_main is not None else None
            h_new = cr if fills(c, cross_axis) else None
            if row:
                out[c["id"]] = (cx_main, cx_cross, w_new, h_new)
            else:
                out[c["id"]] = (cx_cross, cx_main, h_new, w_new)
            at += m + g
        across += line_cross + gap
    for c in absolute:                                        # (as big as the frame when it fills: a background)
        if fills(c, "w") or fills(c, "h"):
            nw = fw2 if fills(c, "w") else None
            nh = fh2 if fills(c, "h") else None
            out[c["id"]] = (fx + fw2 / 2 if nw is not None else None, fy + fh2 / 2 if nh is not None else None, nw, nh)
    return out, (fx, fy, fw2, fh2)


def _resize(c, w, h, W, H, t):
    """Layer c made w x h on its canvas (None: as it is): a shape's own size, a text's box; others keep theirs."""
    tf = c.get("transform") or {}
    sx = abs(float(curves.value(tf.get("scale", 1.0), t)) or 1.0)
    sy = abs(float(curves.value(tf.get("scale_y", tf.get("scale", 1.0)), t)) or 1.0)
    a = c.get("asset")
    if a is not None:
        if w is not None and not curves.is_animated(a.get("w")):
            a["w"] = max(0.0, w / sx)
        if h is not None and not curves.is_animated(a.get("h")):
            a["h"] = max(0.0, h / sy)
    elif c.get("text") is not None and w is not None and not curves.is_animated(c["text"].get("box_w")):
        c["text"]["box_w"] = max(0.0, w / sx) * 1080 / H


def _place(c, cx, cy, W, H, t, box):
    """Layer c moved so the middle of its extents is at (cx, cy); a keyframed position stays."""
    tf = c.setdefault("transform", {})
    if curves.is_animated(tf.get("x")) or curves.is_animated(tf.get("y")):
        return False
    l, r, top, bot = box.extents()
    dx, dy = cx - (l + r) / 2, cy - (top + bot) / 2
    if abs(dx) < EPS and abs(dy) < EPS:
        return False
    tf["x"] = round(float(tf.get("x", 0.0)) + dx / (W / 2), 6)
    tf["y"] = round(float(tf.get("y", 0.0)) - dy / (H / 2), 6)
    return True


def _apply(tracks, s, W, H, t_us, fps, store=None):
    """Lay tracks' layers out (in place). store: a dict the frame is written into (the settings: x / y / w / h). Whether any
    layer moved or changed size."""
    out, frame, sizes = plan(tracks, s, W, H, t_us, fps)
    changed = False
    by = {c["id"]: c for tr in tracks for c in tr["clips"]}
    for cid, (cx, cy, nw, nh) in out.items():
        c = by[cid]
        t = t_us - c["start_us"]
        if nw is not None or nh is not None:
            w0, h0, _b = sizes[cid]
            if (nw is not None and abs(nw - w0) > EPS) or (nh is not None and abs(nh - h0) > EPS):
                _resize(c, nw, nh, W, H, t)
                changed = True
        changed |= _place(c, cx, cy, W, H, t, _measure(c, W, H, t, fps)[2])
    if store is not None:
        for k, v in zip(("x", "y", "w", "h"), frame):
            if abs(float(store.get(k, 0.0) or 0.0) - v) > EPS:
                store[k] = round(v, 4)
                changed = True
    return changed


def relayout(level, t_us=0, fps=30.0, _depth=0):
    """Every auto layout in level - its groups', inside out, then the level's own - put in place (KiaseDesign: after an edit).
    Whether anything moved."""
    if _depth > 12:
        return False
    W, H = level["width"], level["height"]
    changed = False

    def walk(tracks, depth):
        nonlocal changed
        for tr in tracks:
            for c in tr["clips"]:
                if project.is_group(c):
                    walk(c["tracks"], depth + 1)
                    comp = c.get("compound") or {}
                    if isinstance(comp.get("auto_layout"), dict) and not layoutrun.is_own(comp["auto_layout"]):
                        t = project.source_time(c, t_us - c["start_us"])
                        changed |= _apply(c["tracks"], settings(c), W, H, t, fps, comp["auto_layout"])
    walk(level["tracks"], 0)
    own = level.get("auto_layout")
    if isinstance(own, dict) and not layoutrun.is_own(own):
        s = settings(level)
        hug = [m == "hug" for m in (list(s["size"]) + ["fixed", "fixed"])[:2]] if level.get("component") else [False, False]
        s.update(x=0.0, y=0.0, w=W, h=H, size=["hug" if h else "fixed" for h in hug])
        frame = {"x": 0.0, "y": 0.0, "w": own.get("w", W) if hug[0] else W, "h": own.get("h", H) if hug[1] else H}   # (as it
        #                                                  is: a frame the same as before is no change)
        changed |= _apply(level["tracks"], s, W, H, t_us, fps, frame)
        if any(hug):                                     # (a component that hugs: the size it wants - frame_of)
            own["w"], own["h"] = frame.get("w", W), frame.get("h", H)
    return changed


def frame_of(level):
    """(w, h) a component level with an auto layout that hugs wants to be (relayout found it), or None."""
    own = level.get("auto_layout") if level.get("component") else None
    if not isinstance(own, dict) or layoutrun.is_own(own) or "w" not in own or not any(m == "hug" for m in (own.get("size") or ())):
        return None
    w = own["w"] if own["size"][0] == "hug" else level["width"]
    h = own["h"] if (list(own["size"]) + ["fixed"])[1] == "hug" else level["height"]
    return max(1.0, float(w)), max(1.0, float(h))


def laid_out(comp, tracks, t_us, fps=30.0):
    """(tracks, size) of component comp's content tracks (its parameters put in) with every auto layout in them - its own too
    - done again at t_us: copies of the groups and layers that change (the very list when nothing does), and the size it
    then wants when it hugs (None: its own)."""
    own = comp.get("auto_layout")
    if not (isinstance(own, dict) or has(tracks)):
        return tracks, None
    W, H = comp.get("width") or 1920, comp.get("height") or 1080
    work = _copy(tracks)
    level = {"width": W, "height": H, "tracks": work, "component": comp.get("component")}
    if isinstance(own, dict):
        level["auto_layout"] = copy.deepcopy(own)
    if not relayout(level, t_us, fps):
        return tracks, None
    size = frame_of(level)
    if size is not None and abs(size[0] - W) < EPS and abs(size[1] - H) < EPS:
        size = None
    if size is not None:                                 # (laid out again on a canvas of that size: the middle stays, every
        from . import edit                               #  layer as big as it was in px - texts, pictures... - as KiaseDesign's)
        edit.rescale_tracks(work, {}, (W, H), size, 1.0)
        level.update(width=size[0], height=size[1])
        relayout(level, t_us, fps)
    return work, size


def _copy(tracks):
    """tracks copied for laying out: every layer and group (its compound too, holding the copied tracks); what only points
    elsewhere (a compound clip's content, a variant's others) is the same object."""
    out = []
    for tr in tracks:
        clips = []
        for c in tr["clips"]:
            keys = project.linked_keys(c)
            k = copy.deepcopy({x: v for x, v in c.items() if x not in keys})
            if project.is_group(c):
                inner = _copy(c["tracks"])
                k["compound"] = dict(c.get("compound") or {}, tracks=inner)
                if isinstance(k["compound"].get("auto_layout"), dict):
                    k["compound"]["auto_layout"] = copy.deepcopy(k["compound"]["auto_layout"])
                k["tracks"], k["matte"] = inner, c.get("matte")
            else:
                for x in keys:
                    if x in c:
                        k[x] = c[x]
            clips.append(k)
        out.append(dict(tr, clips=clips))
    return out
