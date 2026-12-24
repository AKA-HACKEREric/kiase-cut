"""自動排版 as KiaseCut has it: a group's (or a component's) layers laid out for the moment that is drawn.

Set on the compound as autolayout.py's settings are, with two more keys:
    "basis": "own"      these rules, not KiaseDesign's (a file without it is laid out by autolayout.relayout as ever)
    "at": [x, y]        the point of the frame that stays where it is as the frame grows and shrinks, px of its canvas: its
                        left edge, middle or right edge by the alignment (and top, middle, bottom)
and on a layer, clip["layout"], one more:
    "base": [sx, sy]    the scale the layer had when it was put into the layout: how big it counts

What counts is how big an object is by itself - a shape's w and h, a text's words and box, a picture as it was put in, a group
round its layers - times its base. Its position, scale and rotation are only how it is seen: they move nothing else. (A plain
group is measured with its layers where they are half way through their time, so that one that slides or pops in it does not
shake the layout.) Not laid out, and taking no room: a layer set to 絕對位置, one that is not there at the frame, sound, effect
clips, the mask object of a group with its mask on, a layer bound to another or following a path, one whose position has
keyframes or an expression.

A layout whose content does not change with time is worked out at each edit and stored in the layers' x / y (settle, called by
the undo history): playing it costs nothing. One that does (varies: words that run, sizes with keyframes, layers that come
and go) - or whose content is not the stored one (an instance's own values, values being dragged: forcing) - is worked
out for each frame drawn, on shallow copies of the layers it moves (shown, which everything that draws or measures a group asks). What
shows at a moment depends on that moment only.
"""
import math
import threading
from contextlib import contextmanager

from . import curves, project

OWN = "own"
EPS = 1e-3
SIDES = {"start": 0.0, "center": 0.5, "end": 1.0}
NOT_SIZE = frozenset(("color", "fill", "stroke_on", "stroke_color", "stroke", "stroke_align"))     # (of textlayout.ANIM_FIELDS)
SIZE_PROPS = ("asset.w", "asset.h", "viz.w", "viz.h", "text.", "tvar:", "params.", "inst:", "content", "font")
PLACE_PROPS = ("transform.x", "transform.y")
_here = threading.local()


def is_own(s):
    return isinstance(s, dict) and s.get("basis") == OWN


def on(comp):
    """Whether compound comp is laid out by these rules."""
    return is_own((comp or {}).get("auto_layout"))


def used(p):
    return any(on(comp) for comp in (p.get("compounds") or {}).values())


@contextmanager
def forcing(yes):
    """Meanwhile every layout is worked out where it is asked for, the still ones too: the layers are not as they were at the last
    edit (values being dragged, words being typed)."""
    was = getattr(_here, "force", False)
    _here.force = bool(yes)
    try:
        yield
    finally:
        _here.force = was


# -- what is laid out ------------------------------------------------------------------------------------------------------
def settings(comp):
    from . import autolayout
    return dict(autolayout.DEFAULT, **comp["auto_layout"])


def base_of(c):
    b = (c.get("layout") or {}).get("base") or (1.0, 1.0)
    return abs(float(b[0])) or 1.0, abs(float(b[1])) or 1.0


def placed_by_itself(c):
    """Whether something else says where layer c is: a parent, a path, keyframes or an expression of its position."""
    tf = c.get("transform") or {}
    return bool(c.get("parent") or c.get("_bound") or tf.get("path_id") or tf.get("_followed")
                or curves.is_animated(tf.get("x")) or curves.is_animated(tf.get("y")) or any(p in PLACE_PROPS for p in c.get("expr") or ()))


def _layers(tracks, matte=None):
    """(track, clip) of what can take part, in layer-list order (top first)."""
    pics = project.matte_tracks(tracks) if (matte or {}).get("on") else ()
    for tr in reversed(tracks):
        if tr.get("kind") == "audio" or tr.get("hidden") or pics and tr is pics[0]:
            continue
        for c in sorted(tr["clips"], key=lambda k: k["start_us"]) if len(tr["clips"]) > 1 else tr["clips"]:
            if c.get("transform") is not None and c["type"] != "filter" and not c.get("matte_only"):
                yield tr, c


def in_flow(c):
    return not (c.get("layout") or {}).get("absolute") and not placed_by_itself(c)


def _now(tracks, matte, t_us, fps):
    """(the layers in the flow at t_us, the absolute ones, {id: the layer it changes over to}): of the two clips of a 轉場 the one
    that comes has the place, the one that goes is in it too."""
    from . import render
    flow, absolute, pairs, last = [], [], {}, None
    for tr, c in _layers(tracks, matte):
        if not render.on_frame(c, t_us, fps):
            continue
        if not in_flow(c):
            if (c.get("layout") or {}).get("absolute"):
                absolute.append(c)
            continue
        if last is not None and last[0] is tr:
            pairs[last[1]["id"]] = c
            flow.pop()
        flow.append(c)
        last = (tr, c)
    return flow, absolute, pairs


# -- how big an object is --------------------------------------------------------------------------------------------------
def _as_now(c, t, names):
    """Layer c with its expressions' and links' numbers as they are at its time t."""
    if c.get("expr") or c.get("links"):
        from . import propexpr
        return propexpr.at(c, t, names)
    return c


def own_size(c, W, H, t, fps, names=None, depth=0):
    """(w, h, dx, dy) of layer c at its time t, px of its canvas: how big it is by itself, and how far the middle of that is from
    where the layer's centre is (a group's layers need not be in its middle)."""
    kx, ky = base_of(c)
    c = _as_now(c, t, names)
    if project.is_group(c):
        box = content_box(c, W, H, project.source_time(c, t), fps, names, depth + 1)
        if box is None:
            return 0.0, 0.0, 0.0, 0.0
        l, top, r, b = box
        return (r - l) * kx, (b - top) * ky, ((l + r) / 2 - W / 2) * kx, ((top + b) / 2 - H / 2) * ky
    from . import canvasgeo
    w, h = canvasgeo.base_size(c, W, H, project.stepped(c, t))
    return w * kx, h * ky, 0.0, 0.0


def content_box(g, W, H, t_us, fps, names=None, depth=0):
    """(left, top, right, bottom) of what is in group g at its time t_us, on its canvas: its layout's frame, else round its layers
    as they are half way through their time; None when nothing is."""
    if depth > 12:
        return None
    if on(g.get("compound")):
        x, y, w, h = solve(g["tracks"], settings(g["compound"]), W, H, t_us, fps, names, g.get("matte"), depth=depth)[1]
        return x, y, x + w, y + h
    from PySide6.QtCore import QPointF

    from . import render
    xs, ys = [], []
    for tr, c in _layers(g["tracks"]):
        if not render.on_frame(c, t_us, fps):
            continue
        t = t_us - c["start_us"]
        w, h, dx, dy = own_size(dict(c, layout=None), W, H, t, fps, names, depth)
        half = c.get("duration_us", 0) / 2
        ax, ay = project.anchored(g, tr, t_us)
        xf = render.clip_world(c, half, W, H)
        for sx in (-0.5, 0.5):
            for sy in (-0.5, 0.5):
                q = xf.map(QPointF(dx + sx * w, dy + sy * h))
                xs.append(q.x() + ax * W / 2)
                ys.append(q.y() - ay * H / 2)
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


# -- where they go ---------------------------------------------------------------------------------------------------------
def sides(s):
    """(across, down) of the frame's point that stays: 0 its left / top, 0.5 its middle, 1 its right / bottom."""
    a = [SIDES.get(v, 0.0) for v in (list(s["align"]) + ["start", "start"])[:2]]
    return (a[0], a[1]) if s["dir"] != "column" else (a[1], a[0])


def point_of(s):
    """The point of the frame that stays where it is."""
    if s.get("at"):
        return float(s["at"][0]), float(s["at"][1])
    kx, ky = sides(s)
    return float(s.get("x") or 0.0) + kx * float(s.get("w") or 0.0), float(s.get("y") or 0.0) + ky * float(s.get("h") or 0.0)


def rescale(s, old, new, k):
    """Settings s of a layout on a canvas old (w, h) that becomes new, what is on it k times as big (edit.rescale_tracks), in place."""
    if "at" in s:
        s["at"] = [round(n / 2 + (v - o / 2) * k, 3) for v, o, n in zip(s["at"], old, new)]
    if abs(k - 1) > 1e-12:
        for name in ("gap", "w", "h"):
            if name in s:
                s[name] = round(float(s[name] or 0.0) * k, 4)
        if "pad" in s:
            s["pad"] = [round(float(v) * k, 4) for v in s["pad"]]


def solve(tracks, s, W, H, t_us, fps, names=None, matte=None, level=False, depth=0):
    """({clip id: (x or None, y or None, w or None, h or None)}, the frame (x, y, w, h)) at t_us: the transform's x / y of each layer
    the layout s places, and the size it gives those that fill (before their own scale), px. level: the frame is the
    canvas's top left on (a component's own layout)."""
    from . import autolayout
    flow, absolute, pairs = _now(tracks, matte, t_us, fps)
    sizes = {c["id"]: own_size(c, W, H, t_us - c["start_us"], fps, names, depth) for c in flow}
    (px, py), (kx, ky) = point_of(s), sides(s)
    s = dict(s, x=0.0, y=0.0)
    out, frame = autolayout.arrange(flow, absolute, sizes, s)
    taller = False
    for c in flow:                                      # (words that fill the width break into lines: how high they are then)
        nw = out[c["id"]][2]
        if nw is not None and c.get("text") is not None and abs(nw - sizes[c["id"]][0]) > EPS:
            sizes[c["id"]] = own_size(sized(c, nw, None, H), W, H, t_us - c["start_us"], fps, names, depth)
            taller = True
    if taller:
        out, frame = autolayout.arrange(flow, absolute, sizes, s)
    fx, fy = (0.0, 0.0) if level else (px - kx * frame[2], py - ky * frame[3])
    placed = {}
    for c in flow + absolute:
        if c["id"] in out:
            cx, cy, nw, nh = out[c["id"]]
            placed[c["id"]] = place(c, None if cx is None else cx + fx, None if cy is None else cy + fy, nw, nh, W, H, t_us, sizes.get(c["id"]))
    by = {c["id"]: c for _tr, c in _layers(tracks, matte)} if pairs else {}
    for cid, to in pairs.items():
        cx, cy, _w, _h = out[to["id"]]
        c = by[cid]
        placed[cid] = place(c, cx + fx, cy + fy, None, None, W, H, t_us, own_size(c, W, H, t_us - c["start_us"], fps, names, depth))
    return placed, (fx, fy, frame[2], frame[3])


def place(c, cx, cy, nw, nh, W, H, t_us, size):
    """The x / y that put the middle of what layer c is - at its base scale, not turned - at (cx, cy), and its size when given."""
    t = t_us - c["start_us"]
    kx, ky = base_of(c)
    _w, _h, ox, oy = size or (0.0, 0.0, 0.0, 0.0)
    dx, dy = project.pivot_shift(project.placed_tf(c, t, W, H), t, W, H, scale=kx, scale_y=ky, rotation=0.0)
    x = None if cx is None else round((cx - ox - W / 2 - dx) / (W / 2), 6)
    y = None if cy is None else round((H / 2 - (cy - oy) + dy) / (H / 2), 6)
    return x, y, nw, nh


def sized(c, w, h, H):
    """A copy of layer c made w x h px (None: as it is): a shape's own size, a text's box; others keep theirs."""
    kx, ky = base_of(c)
    a = c.get("asset")
    if a is not None:
        new = {k: max(0.0, round(v / q, 4)) for k, v, q in (("w", w, kx), ("h", h, ky)) if v is not None and not curves.is_animated(a.get(k))}
        return dict(c, asset=dict(a, **new)) if any(a.get(k) != v for k, v in new.items()) else c
    if c.get("text") is not None and w is not None and not curves.is_animated(c["text"].get("box_w")):
        box = max(0.0, round(w / kx * 1080 / H, 4))
        return dict(c, text=dict(c["text"], box_w=box)) if c["text"].get("box_w") != box else c
    return c


def moved(c, got, H):
    """Layer c as the layout has it (solve): a copy, or c when it is so already."""
    x, y, w, h = got
    if w is not None or h is not None:
        c = sized(c, w, h, H)
    tf = c["transform"]
    new = {k: v for k, v in (("x", x), ("y", y)) if v is not None and tf.get(k, 0.0) != v}
    return dict(c, transform=dict(tf, **new)) if new else c


def _with(tracks, placed, H):
    """tracks with their layers where solve has put them: copies of what is moved only."""
    out, changed = [], False
    for tr in tracks:
        clips = [moved(c, placed[c["id"]], H) if c["id"] in placed else c for c in tr["clips"]]
        touched = any(a is not b for a, b in zip(clips, tr["clips"]))
        out.append(dict(tr, clips=clips) if touched else tr)
        changed = changed or touched
    return out if changed else tracks


# -- does it change with time ----------------------------------------------------------------------------------------------
def _size_moves(c):
    """Whether how big layer c is by itself changes as it plays."""
    if any(p.startswith(SIZE_PROPS) for held in (c.get("expr"), c.get("links")) for p in held or ()):
        return True
    tx = c.get("text")
    if tx is not None:
        from . import textlayout, textvars
        return textvars.animated(tx) or any(curves.is_animated(tx.get(k)) for k in textlayout.ANIM_FIELDS if k not in NOT_SIZE)
    held = c.get("asset") or c.get("viz")
    if held:
        return curves.is_animated(held.get("w")) or curves.is_animated(held.get("h"))
    if project.is_group(c):
        return group_varies(c)
    if c["type"] == "compound":
        return component_varies(c)
    return False


def varies(tracks, length, matte=None, absolute=False):
    """Whether a layout of these layers is not the same all through 0 .. length (us; all of the content, whatever part of it a clip
    shows - the halves of a group that was cut share it): a layer comes or goes, or its size changes.
    absolute: they are no layout's, only measured (a plain group in one): all of them count."""
    slack = curves.US / 240                              # (half a frame at 120 fps: starts and lengths are rounded to us)
    for _tr, c in _layers(tracks, matte):
        s, e = c["start_us"], c["start_us"] + c["duration_us"]
        if (absolute or in_flow(c)) and (s > slack or e < length - slack or _size_moves(c)):
            return True
    return False


def group_varies(g):
    comp = g.get("compound") or g
    laid = on(comp)
    return varies(g["tracks"], comp.get("duration_us") or 0, g.get("matte") if laid else None, not laid)


def component_varies(c):
    """Whether how big the component that clip c shows is changes as the clip plays."""
    comp = c.get("compound") or {}
    if not on(comp):
        return False
    if any(curves.is_animated(v) for v in (c.get("params") or {}).values()) or any(p.get("exprs") for p in comp.get("params") or ()):
        return True
    if comp.get("static"):
        return project.static_live(c) and any(_size_moves(k) for _tr, k in _layers(comp["tracks"]) if in_flow(k))
    return varies(comp["tracks"], comp.get("duration_us") or 0)


# -- asked where it is drawn -----------------------------------------------------------------------------------------------
def shown(g, W, H, t_us, fps, names=None):
    """Group g's tracks as they are at its time t_us on its W x H canvas: the very list when it has no layout of these rules, or
    one that stays as it was stored."""
    comp = g.get("compound")
    if not on(comp):
        return g["tracks"]
    if not (getattr(_here, "force", False) or g["tracks"] is not comp["tracks"] or group_varies(g)):
        return g["tracks"]
    return _with(g["tracks"], solve(g["tracks"], settings(comp), W, H, t_us, fps, names, g.get("matte"))[0], H)


def component_runs(c):
    """Whether what component instance c shows has to be laid out where it is drawn, whatever its own values are."""
    return on(c.get("compound")) and (getattr(_here, "force", False) or component_varies(c))


def _hug(s):
    return [m == "hug" for m in (list(s["size"]) + ["fixed", "fixed"])[:2]]


def wanted(tracks, s, W, H, t_us, fps, names=None):
    """(w, h) in whole px a component laid out by s wants to be at t_us: as big as its layers, the ways it hugs them."""
    hug = _hug(s)
    if not any(hug):
        return W, H
    f = solve(tracks, dict(s, w=W, h=H), W, H, t_us, fps, names, level=True)[1]
    return tuple(max(1, math.ceil(v - 0.01)) if k else z for v, k, z in zip(f[2:], hug, (W, H)))


def component(comp, tracks, t_us, fps, names=None):
    """(tracks, size) of component comp's tracks (its values put in) laid out at t_us; size: the canvas they are on when it is
    another than comp's (every layer as big in px as on that), else None."""
    s = settings(comp)
    W, H = comp.get("width") or 1920, comp.get("height") or 1080
    w, h = wanted(tracks, s, W, H, t_us, fps, names)
    if (w, h) != (W, H):
        from . import autolayout, edit
        tracks = autolayout._copy(tracks)
        edit.rescale_tracks(tracks, {}, (W, H), (w, h), 1.0, laid=True)
    got = solve(tracks, dict(s, w=w, h=h, size=["fixed", "fixed"]), w, h, t_us, fps, names, level=True)[0]
    return _with(tracks, got, h), ((w, h) if (w, h) != (W, H) else None)


# -- stored at every edit --------------------------------------------------------------------------------------------------
def _put_in(c, got, H):
    """Layer c itself put where solve has it."""
    new = moved(c, got, H)
    if new is c:
        return False
    c["transform"].update({k: new["transform"][k] for k in ("x", "y") if k in new["transform"]})
    for k in ("asset", "text"):
        if new.get(k) is not c.get(k):
            c[k].update(new[k])
    return True


def store(tracks, s, held, W, H, fps, matte=None, level=False):
    """Put every layer of a layout where it is as it first shows, and the frame as it is when the first does into held (the stored
    settings). Whether anything changed."""
    changed, frame, done = False, None, set()
    by = {c["id"]: c for _tr, c in _layers(tracks, matte)}
    for t in sorted({c["start_us"] for c in by.values()} | {0}):
        placed, f = solve(tracks, s, W, H, t, fps, matte=matte, level=level)
        for cid, got in placed.items():
            if cid not in done:
                done.add(cid)
                changed |= _put_in(by[cid], got, H)
        if frame is None and any(in_flow(by[cid]) for cid in placed):
            frame = f
    if held is not None and frame is not None:
        if "at" not in held:
            held["at"] = [round(v, 3) for v in point_of(dict(s, x=held.get("x", 0.0), y=held.get("y", 0.0), w=frame[2], h=frame[3]))]
            changed = True
        for k, v in zip(("x", "y", "w", "h"), frame):
            if abs(float(held.get(k) or 0.0) - v) > EPS:
                held[k] = round(v, 4)
                changed = True
    return changed


def settle(root):
    """After an edit: every layout of these rules in project root stored in its layers. Whether anything changed. (A project
    with none: one look at each compound.)"""
    comps = root.get("compounds") or {}
    if not used(root):
        return False
    from . import textvars
    fps = float(root.get("fps") or 30.0)
    changed, seen = False, set()

    def level(tracks, W, H, depth=0):
        nonlocal changed
        for tr in tracks:
            for g in tr["clips"]:
                comp = g.get("compound") if project.is_group(g) else None
                if comp is None or id(comp) in seen or depth > 12:
                    continue
                seen.add(id(comp))
                level(comp["tracks"], W, H, depth + 1)
                if on(comp):
                    changed |= store(comp["tracks"], settings(comp), comp["auto_layout"], W, H, fps, comp.get("matte"))
    with textvars.rate_at(fps):
        for kid, comp in list(comps.items()):
            if comp.get("canvas") == "parent":
                continue
            W, H = comp.get("width") or root.get("width") or 1920, comp.get("height") or root.get("height") or 1080
            level(comp.get("tracks") or (), W, H)
            if on(comp) and comp.get("component"):
                changed |= _settle_component(root, kid, comp, W, H, fps)
    return changed


def _settle_component(root, kid, comp, W, H, fps):
    """Component comp as big as its layers want, the ways it hugs them - the instances as big per px of it as they were - and
    its layers put in place."""
    from . import edit
    s = settings(comp)
    w, h = wanted(comp["tracks"], s, W, H, 0, fps)
    changed = (w, h) != (W, H)
    if changed:
        edit.resize_compound(root, kid, (w, h), scale=1.0)
        done = set()                                     # (a group's layers come up once for each clip that shows it)
        for lvl in root["compounds"].values():
            for c in (c for t in project.all_tracks(lvl["tracks"]) for c in t["clips"]) if lvl.get("canvas") != "parent" else ():
                if c.get("compound_id") != kid or c.get("type") != "compound" or not c.get("transform") or id(c) in done:
                    continue
                done.add(id(c))
                LW, LH = lvl.get("width") or root["width"], lvl.get("height") or root["height"]
                k = min(LW / W, LH / H) / min(LW / w, LH / h)
                for key in ("scale", "scale_y"):
                    if key in c["transform"]:
                        c["transform"][key] = edit._times(c["transform"][key], k)
    return store(comp["tracks"], dict(s, w=w, h=h, size=["fixed", "fixed"]), None, w, h, fps, level=True) or changed
