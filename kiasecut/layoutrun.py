"""自動排版 as KiaseCut has it: a group's (or a component's) layers laid out for the moment that is drawn.

Set on the compound as autolayout.py's settings are, with two more keys:
    "basis": "own"      these rules, not KiaseDesign's (a file without it is laid out by autolayout.relayout as ever)
    "at": [x, y]        the point of the frame that stays where it is as the frame grows and shrinks, px of its canvas: its
                        left edge, middle or right edge by the alignment (and top, middle, bottom)
and on a layer, clip["layout"], one more:
    "base": [sx, sy]    the scale the layer had when it was put into the layout: how big it counts
and in its transform, "lay_x" / "lay_y" (相對位置): how far from its place in the layout it is seen, as x / y count it, 0 when it
comes in; keyframes too. x / y are its place, without that: whatever reads them alone knows where the layout has it.

What counts is how big an object is by itself - a shape's w and h, a text's words and box, a picture as it was put in, a group
round its layers - times its base. Its position, scale and rotation are only how it is seen: they move nothing else. (A plain
group is measured with its layers where they are half way through their time, so that one that slides or pops in it does not
shake the layout.) Not laid out, and taking no room: a layer set to 絕對位置, one that is not there at the frame, sound, effect
clips, the mask object of a group with its mask on, a layer bound to another or following a path, one whose position has an
expression. (Keyframes of its position become its 相對位置 as it comes in.)

A layout whose content does not change with time is worked out at each edit and stored in the layers' x / y (settle, called by
the undo history): playing it costs nothing. One that does (varies: words that run, sizes with keyframes, layers that come
and go) - or whose content is not the stored one (an instance's own values, values being dragged: forcing) - is worked
out for each frame drawn, on shallow copies of the layers it moves (shown, which everything that draws or measures a group asks). What
shows at a moment depends on that moment only.
"""
import math
import threading
from contextlib import contextmanager

from . import curves, layoutslide, project
from .i18n import tr

OWN = "own"
EPS = 1e-3
SIDES = {"start": 0.0, "center": 0.5, "end": 1.0}
NOT_SIZE = frozenset(("color", "fill", "stroke_on", "stroke_color", "stroke", "stroke_align"))     # (of textlayout.ANIM_FIELDS)
SIZE_PROPS = ("asset.w", "asset.h", "viz.w", "viz.h", "text.", "tvar:", "params.", "inst:", "content", "font")
PLACE_PROPS = ("transform.x", "transform.y")
OFFSET = (("x", "lay_x"), ("y", "lay_y"))
_here = threading.local()


def is_own(s):
    return isinstance(s, dict) and s.get("basis") == OWN


def on(comp):
    """Whether compound comp is laid out by these rules."""
    return is_own((comp or {}).get("auto_layout"))


def used(p):
    return any(on(comp) for comp in (p.get("compounds") or {}).values())


@contextmanager
def drawing(view, kept=None):
    """A renderer draws view: every layout afresh when it says "laying" (forcing), the frames things change at the project's own
    (an export and the editor's preview may count others), the targets kept in `kept` when its clips are never written into."""
    with forcing(view.get("laying")), layoutslide.keeping(kept, float(view.get("play_fps") or view["fps"])):
        yield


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
    """Whether something else says where layer c is: a parent, a path, an expression of its position."""
    tf = c.get("transform") or {}
    return bool(c.get("parent") or c.get("_bound") or tf.get("path_id") or tf.get("_followed")
                or any(p in PLACE_PROPS for p in c.get("expr") or ()))


def _layers(tracks, matte=None):
    """(track, clip) of what can take part, in layer-list order (top first)."""
    pics = project.matte_tracks(tracks) if (matte or {}).get("on") else ()
    for tr in reversed(tracks):
        if tr.get("kind") == "audio" or tr.get("hidden") or pics and tr is pics[0]:
            continue
        for c in sorted(tr["clips"], key=lambda k: k["start_us"]) if len(tr["clips"]) > 1 else tr["clips"]:
            if c.get("transform") is not None and c["type"] != "filter" and not c.get("matte_only"):
                yield tr, c


def relative(c):
    """Whether layer c is placed by a layout: its position is shown and changed as 相對位置 (lay_x / lay_y)."""
    return "base" in (c.get("layout") or {}) and in_flow(c)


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
        x, y, w, h = rects(g["tracks"], settings(g["compound"]), W, H, t_us, fps, names, g.get("matte"), depth=depth)[1]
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


def rects(tracks, s, W, H, t_us, fps, names=None, matte=None, level=False, depth=0, without=(), sizes=None):
    """({clip id: (centre x, centre y, w, h)} px of the canvas - None: not the layout's to say -, the frame (x, y, w, h), {clip id in the
    flow: own_size}, {id: the layer it changes over to}) at t_us: where the layout s puts what its layers are. level: the frame
    begins at the canvas's top left (a component's own layout). without: as if these layers were not there; sizes: how big they are,
    when that is known."""
    from . import autolayout
    flow, absolute, pairs = _now(tracks, matte, t_us, fps)
    if without:
        flow = [c for c in flow if c["id"] not in without]
    known, sizes = sizes, {}
    for c in flow:
        sizes[c["id"]] = known[c["id"]] if known is not None else own_size(c, W, H, t_us - c["start_us"], fps, names, depth)
    (px, py), (kx, ky) = point_of(s), sides(s)
    s = dict(s, x=0.0, y=0.0)
    out, frame = autolayout.arrange(flow, absolute, sizes, s)
    taller = False
    for c in flow if known is None else ():              # (words that fill the width break into lines: how high they are then)
        nw = out[c["id"]][2]
        if nw is not None and c.get("text") is not None and abs(nw - sizes[c["id"]][0]) > EPS:
            sizes[c["id"]] = own_size(sized(c, nw, None, H), W, H, t_us - c["start_us"], fps, names, depth)
            taller = True
    if taller:
        out, frame = autolayout.arrange(flow, absolute, sizes, s)
    fx, fy = (0.0, 0.0) if level else (px - kx * frame[2], py - ky * frame[3])
    out = {cid: (None if x is None else x + fx, None if y is None else y + fy, w, h) for cid, (x, y, w, h) in out.items()}
    return out, (fx, fy, frame[2], frame[3]), sizes, pairs


def placing(tracks, got, W, H, t_us, fps, names=None, matte=None):
    """{clip id: (x or None, y or None, w or None, h or None)}: the transform's x / y that put the layers where rects() has them (got),
    and the size of those that fill (before their own scale), px."""
    out, _frame, sizes, pairs = got
    by = {c["id"]: c for _tr, c in _layers(tracks, matte)}
    placed = {cid: place(by[cid], cx, cy, nw, nh, W, H, t_us, sizes.get(cid)) for cid, (cx, cy, nw, nh) in out.items()}
    for cid, to in pairs.items():
        if to["id"] in out:
            c = by[cid]
            cx, cy, _w, _h = out[to["id"]]
            placed[cid] = place(c, cx, cy, None, None, W, H, t_us, own_size(c, W, H, t_us - c["start_us"], fps, names))
    return placed


def solve(tracks, s, W, H, t_us, fps, names=None, matte=None, level=False, slide=False):
    """(placing(), the frame (x, y, w, h)) at t_us. slide: with what changed lately still on its way (補位動畫, layoutslide.py)."""
    if slide and layoutslide.length(s):
        got = layoutslide.rects(tracks, s, W, H, t_us, fps, names, matte, level)
    else:
        got = rects(tracks, s, W, H, t_us, fps, names, matte, level)
    return placing(tracks, got, W, H, t_us, fps, names, matte), got[1]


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


def plus(v, d):
    """The number or keyframes v, d more."""
    if not curves.is_animated(v):
        return round(float(v or 0.0) + d, 6)
    return dict(v, keys=[[k[0], round(k[1] + d, 6), *k[2:]] for k in v["keys"]])


def plain(c, names=None, t=None):
    """Layer c where it is seen - its 相對位置 put into its x / y - for what draws or measures it (a copy; c when it has none).
    names, t: the global parameters and its time, for a 相對位置 with an expression."""
    tf = c.get("transform") or {}
    if not tf.get("lay_x") and not tf.get("lay_y"):
        return c
    if t is not None and any(p.startswith("transform.lay_") for p in c.get("expr") or ()):
        c = dict(c, expr={p: e for p, e in c["expr"].items() if not p.startswith("transform.lay_")}, transform=dict(tf, **{
            k: v for k, v in _as_now(c, t, names)["transform"].items() if k in ("lay_x", "lay_y")}))
        tf = c["transform"]
    new = {k: v for k, v in tf.items() if k not in ("lay_x", "lay_y")}
    for k, off in OFFSET:
        at = tf.get(k, 0.0)
        new[k] = plus(tf.get(off) or 0.0, 0.0 if curves.is_animated(at) else float(at or 0.0))
    return dict(c, transform=new)


def _with(tracks, placed, H, t_us, names=None):
    """tracks as they are seen: their layers where solve has put them (placed; {}: where they are stored), each as far from
    there as its 相對位置 says. Copies of what is moved only."""
    out, changed = [], False
    for tr in tracks:
        clips = [plain(moved(c, placed[c["id"]], H) if c["id"] in placed else c, names, t_us - c["start_us"]) if c.get("transform") else c
                 for c in tr["clips"]]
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
    placed, moves = {}, group_varies(g)
    if moves or getattr(_here, "force", False) or g["tracks"] is not comp["tracks"]:
        placed = solve(g["tracks"], settings(comp), W, H, t_us, fps, names, g.get("matte"), slide=moves)[0]
    if any(p.startswith("transform.lay_") for _tr, c in _layers(g["tracks"]) for p in c.get("expr") or ()):
        return _with(g["tracks"], placed, H, t_us, names)
    return layoutslide.same_as_last(g["tracks"], placed, lambda: _with(g["tracks"], placed, H, t_us, names))


def component_runs(c):
    """Whether what component instance c shows has to be laid out where it is drawn, whatever its own values are."""
    comp = c.get("compound")
    return on(comp) and (getattr(_here, "force", False) or component_varies(c) or any(
        k["transform"].get("lay_x") or k["transform"].get("lay_y") for _tr, k in _layers(comp["tracks"])))


def _hug(s):
    return [m == "hug" for m in (list(s["size"]) + ["fixed", "fixed"])[:2]]


def wanted(tracks, s, W, H, t_us, fps, names=None):
    """(w, h) in whole px a component laid out by s wants to be at t_us: as big as its layers, the ways it hugs them."""
    hug = _hug(s)
    if not any(hug):
        return W, H
    f = solve(tracks, dict(s, w=W, h=H), W, H, t_us, fps, names, level=True)[1]
    return tuple(max(1, math.ceil(v - 0.01)) if k else z for v, k, z in zip(f[2:], hug, (W, H)))


def _component_sliding(comp, tracks, s, W, H, t_us, fps, names):
    """component() with what changed lately still on its way: its canvas as big as the frame is by now."""
    got = layoutslide.rects(tracks, dict(s, w=W, h=H), W, H, t_us, fps, names, None, True)
    w, h = (max(1, math.ceil(v - 0.01)) if k else z for v, k, z in zip(got[1][2:], _hug(s), (W, H)))
    if (w, h) != (W, H):
        from . import autolayout, edit
        tracks = autolayout._copy(tracks)
        edit.rescale_tracks(tracks, {}, (W, H), (w, h), 1.0, laid=True)
    fills = {c["id"]: c.get("layout") or {} for _tr, c in _layers(tracks) if (c.get("layout") or {}).get("absolute")}
    out = {}                                              # (a background: all of the canvas, which is whole px)
    for cid, (x, y, rw, rh) in got[0].items():
        if cid in fills:
            x, rw = (w / 2, float(w)) if rw is not None else (x, rw)
            y, rh = (h / 2, float(h)) if rh is not None else (y, rh)
        out[cid] = (x, y, rw, rh)
    placed = placing(tracks, (out, *got[1:]), w, h, t_us, fps, names)
    return _with(tracks, placed, h, t_us, names), ((w, h) if (w, h) != (W, H) else None)


def component(comp, tracks, t_us, fps, names=None, slide=False):
    """(tracks, size) of component comp's tracks (its values put in) laid out at t_us; size: the canvas they are on when it is
    another than comp's (every layer as big in px as on that), else None."""
    s = settings(comp)
    W, H = comp.get("width") or 1920, comp.get("height") or 1080
    if slide and layoutslide.length(s):
        return _component_sliding(comp, tracks, s, W, H, t_us, fps, names)
    w, h = wanted(tracks, s, W, H, t_us, fps, names)
    if (w, h) != (W, H):
        from . import autolayout, edit
        tracks = autolayout._copy(tracks)
        edit.rescale_tracks(tracks, {}, (W, H), (w, h), 1.0, laid=True)
    got = solve(tracks, dict(s, w=w, h=h, size=["fixed", "fixed"]), w, h, t_us, fps, names, level=True)[0]
    return _with(tracks, got, h, t_us, names), ((w, h) if (w, h) != (W, H) else None)


# -- edits (of the open level: level; t_us: the playhead on it) -------------------------------------------------------------
class Home:
    """What lays clip cid of a level out, or (own) the layout clip cid itself has: .comp (the compound the settings are on), .tracks, the
    canvas (.W, .H), .t (its own time at the playhead), .matte, .level (a component's own)."""

    def __init__(self, root, level, cid, t_us, own=False):
        from . import edit
        W, H = level.get("width") or root["width"], level.get("height") or root["height"]
        self.clip = None if cid is None else edit.find(level, cid)[1]
        gid = cid if own else edit.layer_parent(level, cid)
        g = self.holder = None if gid is None else self.clip if own else edit.find(level, gid)[1]
        self.level = g is None or not project.is_group(g)
        self.comp = level if g is None else g.get("compound") or {}
        if self.level and g is not None:
            W, H = self.comp.get("width") or W, self.comp.get("height") or H
        self.W, self.H, self.tracks, self.matte = W, H, self.comp.get("tracks") or [], None if self.level else self.comp.get("matte")
        if g is None:
            self.t = 0 if level.get("static") else t_us
        else:
            at = min(max(t_us - edit.abs_start(level, gid), 0), max(0, g["duration_us"] - 1))
            self.t = 0 if self.comp.get("static") else project.source_time(g, at)
        self.fps = float(root.get("fps") or 30.0)

    def solve(self, slide=False):
        """solve() at the playhead (slide: as it is seen, on its way)."""
        s = settings(self.comp)
        if self.level:
            s = dict(s, w=self.W, h=self.H, size=["fixed", "fixed"])
        return solve(self.tracks, s, self.W, self.H, self.t, self.fps, matte=self.matte, level=self.level,
                     slide=slide and varies(self.tracks, self.comp.get("duration_us") or 0, self.matte))

    def time_of(self, c):
        """The time of layer c the playhead is at (the nearest it has)."""
        return min(max(self.t - c["start_us"], 0), max(0, c["duration_us"] - 1))


def can_have(c):
    """Whether clip c can be laid out: a group (not a boolean one: its layers are the shapes of one outline), a component."""
    from . import components
    if project.is_group(c):
        return not (c.get("matte") or {}).get("boolean")
    return components.of_clip(c) is not None


def scale_at(c, t):
    tf = c.get("transform") or {}
    s = tf.get("scale", 1.0)
    return [abs(float(curves.value(v, t))) or 1.0 for v in (s, tf.get("scale_y", s))]


def join(c, t):
    """Layer c comes into a layout: as big as it is at its time t is how big it counts, and there it is in its place - keyframes
    of its position go on from that as its 相對位置."""
    own = {k: v for k, v in (c.get("layout") or {}).items() if k != "base"}
    c["layout"] = dict(own, base=[round(v, 6) for v in scale_at(c, t)])
    c["transform"].pop("lay_x", None)
    c["transform"].pop("lay_y", None)
    if not own.get("absolute"):
        _loosen(c, t)


def _loosen(c, t):
    """Keyframes of layer c's x / y become its 相對位置, nothing at its time t (more of it, when it has some)."""
    tf, changed = c["transform"], False
    for k, off in OFFSET:
        if curves.is_animated(tf.get(k)):
            now = curves.value(tf[k], t)
            tf[off], tf[k], changed = plus(tf[k], -float(now)), round(float(now), 6), True
    return changed


def release(c, got=None, H=1080):
    """Layer c is laid out no more: where it is seen (got: where solve has it) is its position from now on."""
    if got is not None and in_flow(c):
        _put_in(c, got, H)
    c["transform"] = dict(plain(c)["transform"])
    c.pop("layout", None)


def places(root, level, gid):
    """{layer id: where the layout of group gid has it at the playhead (playhead())}, {} when it has none."""
    from . import edit
    if not on(edit.find(level, gid)[1].get("compound")):
        return {}
    return Home(root, level, gid, playhead_us(), own=True).solve(slide=True)[0]


@contextmanager
def playhead(t_us):
    """Meanwhile an edit that takes layers out of a layout (edit.py) leaves them where they are seen at t_us of the open level."""
    was = getattr(_here, "at", 0)
    _here.at = t_us
    try:
        yield
    finally:
        _here.at = was


def playhead_us():
    """The time of the open level the playhead is at, as playhead() says it (0: nothing did)."""
    return getattr(_here, "at", 0)


def let_go(root, level, clip_ids):
    """Clips of the level that leave the group they are in: those that are laid out stay where they are seen at the playhead."""
    from . import edit
    for cid in clip_ids:
        c, gid = edit.find(level, cid)[1], edit.layer_parent(level, cid)
        if gid and "base" in (c.get("layout") or {}):
            release(c, places(root, level, gid).get(cid), level.get("height") or root.get("height") or 1080)


def _backing(layers, boxes):
    """The layer under all the others that is their background - a shape, not turned, round all of them - or None."""
    if len(layers) < 2:
        return None
    c = layers[-1]
    turned = curves.is_animated(c["transform"].get("rotation")) or abs(float(c["transform"].get("rotation") or 0.0)) > 1e-6
    if (c.get("asset") or {}).get("family") in (None, "empty", "particles") or turned:
        return None
    l, r, t, b = boxes[c["id"]]
    return c if all(x[0] >= l - 0.5 and x[1] <= r + 0.5 and x[2] >= t - 0.5 and x[3] <= b + 0.5
                    for k, x in boxes.items() if k != c["id"]) else None


def add(root, level, cid, t_us):
    """加入自動排版 to clip cid, a group or a component's: a row of its layers from where they begin, each as big as it is now. A shape
    under all of them that is round them becomes their background: as big as the frame, the room it leaves them the padding."""
    from . import autolayout, canvasgeo, edit
    c = edit.find(level, cid)[1]
    if not can_have(c):
        raise edit.EditError(tr("自動排版：先選圖層、群組或元件"))
    comp = c["compound"]
    if comp.get("auto_layout"):
        return c
    if project.is_group(c):
        edit.set_group_anchor(level, cid, False)              # (their places are counted from the canvas's middle again)
    home = Home(root, level, cid, t_us, own=True)
    layers = [k for _tr, k in _layers(home.tracks, home.matte) if not placed_by_itself(k)]
    boxes = {k["id"]: canvasgeo.layer_box(k, home.W, home.H, home.time_of(k), home.fps).extents() for k in layers}
    for k in layers:
        k.pop("layout", None)
        join(k, home.time_of(k))
    back = _backing(layers, boxes)
    rest = [boxes[k["id"]] for k in layers if k is not back] or [(0.0, 0.0, 0.0, 0.0)]
    l, r, t, b = min(x[0] for x in rest), max(x[1] for x in rest), min(x[2] for x in rest), max(x[3] for x in rest)
    pad = [0.0] * 4
    if back is not None:
        L, R, T, B = boxes[back["id"]]
        pad = [round(max(0.0, v), 3) for v in (t - T, R - r, B - b, l - L)]
        back["layout"].update(absolute=True, w="fill", h="fill")
    comp["auto_layout"] = dict(autolayout.DEFAULT, basis=OWN, pad=pad, align=["start", "start"], size=["hug", "hug"],
                               slide_us=layoutslide.DEFAULT_US, early=True,
                               at=[round(l - pad[3], 3), round(t - pad[0], 3)])
    if home.level:                                            # (its canvas becomes the frame: what shows it stays where it is seen)
        x, y = comp["auto_layout"].pop("at")
        _x, _y, w, h = solve(home.tracks, settings(comp), home.W, home.H, home.t, home.fps, level=True)[1]
        _shift_instances(root, c["compound_id"], x + w / 2 - home.W / 2, y + h / 2 - home.H / 2, home.W, home.H)
    return c


def _instances(root, kid):
    """[(the level, clip)] of the clips showing component kid, each once."""
    done, out = set(), []
    for lvl in root["compounds"].values():
        if lvl.get("canvas") == "parent":
            continue
        for tr in project.all_tracks(lvl["tracks"]):
            for c in tr["clips"]:
                if c.get("compound_id") == kid and c.get("type") == "compound" and c.get("transform") and id(c) not in done:
                    done.add(id(c))                           # (a group's layers come up once for each clip that shows it)
                    out.append((lvl, c))
    return out


def _shift_instances(root, kid, dx, dy, W, H):
    """What shows component kid moved by dx, dy px of the component's canvas (W x H)."""
    from PySide6.QtCore import QPointF

    from . import edit, render
    for lvl, c in _instances(root, kid):
        LW, LH = lvl.get("width") or root["width"], lvl.get("height") or root["height"]
        k, xf = min(LW / W, LH / H), render.clip_world(c, 0, LW, LH)
        d = xf.map(QPointF(dx * k, dy * k)) - xf.map(QPointF(0.0, 0.0))
        for key, v in (("x", d.x() / (LW / 2)), ("y", -d.y() / (LH / 2))):
            c["transform"][key] = edit._map_value(c["transform"].get(key, 0.0), lambda u, v=v: round(u + v, 6))


def _adopt(home):
    """A layout made in KiaseDesign becomes one of these: its frame where it is, its layers as big as they are."""
    s = home.comp["auto_layout"]
    if is_own(s):
        return
    s["at"] = [round(v, 3) for v in point_of(settings(home.comp))]
    s["basis"] = OWN
    for _tr, c in _layers(home.tracks, home.matte):
        join(c, home.time_of(c))


def change(root, level, cid, key, v, t_us):
    """A setting of the layout of clip cid (autolayout.change). The frame stays where it is at the playhead."""
    from . import autolayout
    home = Home(root, level, cid, t_us, own=True)
    s = home.comp["auto_layout"]
    _adopt(home)
    frame = None if home.level or key.split(":")[0] not in ("dir", "align", "size") else home.solve()[1]
    autolayout.change(s, key, v)
    if frame is not None:
        s["at"] = [round(p, 3) for p in point_of(dict(settings(home.comp), at=None, x=frame[0], y=frame[1], w=frame[2], h=frame[3]))]
        if key.startswith("size:"):
            i = int(key[-1])
            s["wh"[i]] = round(frame[2 + i], 3)               # (as big as it was, to go on from)
    return True


def remove(root, level, cid, t_us):
    """移除自動排版: the layers stay where they are at the playhead."""
    home = Home(root, level, cid, t_us, own=True)
    _stop(root, home.clip["compound_id"], home)
    return True


def _stop(root, kid, home):
    """Compound kid (home's) laid out no more, its layers and a component's canvas as they are drawn at home's time."""
    comp = home.comp
    if on(comp):
        if home.level:
            slide = varies(home.tracks, comp.get("duration_us") or 0)
            drawn = lambda: component(comp, comp["tracks"], home.t, home.fps, slide=slide)
            size = drawn()[1]
            if size is not None:
                _resize(root, kid, comp, home.W, home.H, *size)
            tracks = drawn()[0]
        else:
            tracks = shown(home.clip, home.W, home.H, home.t, home.fps)
        seen = {c["id"]: c for _tr, c in _layers(tracks)}
        for _tr, c in _layers(comp["tracks"]):
            c.update({k: seen[c["id"]][k] for k in ("transform", "asset", "text", "expr") if k in seen[c["id"]]})
    _take_off(comp)


def _take_off(comp):
    """Compound comp laid out no more, its layers where they are stored."""
    comp.pop("auto_layout", None)
    for tr in comp.get("tracks") or ():
        for c in tr["clips"]:
            if "base" in (c.get("layout") or {}):
                release(c)
            c.pop("layout", None)


def leave(root, kid, level, t_us):
    """Compound kid is about to become something no layout goes with (畫布：自己的大小, 轉回複合片段): 移除自動排版, as it is seen at the
    playhead, t_us of the open level. One that is not seen there is left to settle()."""
    comp = root["compounds"][kid]
    uses = [c for tr in project.all_tracks(level["tracks"]) for c in tr["clips"] if c.get("compound_id") == kid and c.get("transform")]
    if not on(comp) or not uses and level is not comp:
        return
    from . import edit
    cid = None
    if uses:                                                  # (the one the playhead is on, when it is on one)
        starts = edit.abs_starts(level)
        cid = min(uses, key=lambda c: not 0 <= t_us - starts[c["id"]] < c["duration_us"])["id"]
    _stop(root, kid, Home(root, level, cid, t_us, own=True))


def spots(root, level, t_us):
    """{(ids of the groups and compounds it is in, its own): [its corners, px of the level's canvas]} of every picture seen at t_us of
    the level, whatever it is in: whether an edit moved any."""
    from PySide6.QtGui import QTransform

    from . import canvasgeo, components, render
    fps, out = float(root.get("fps") or 30.0), {}

    def walk(tracks, t, W, H, xf, path, holder=None):
        for tr in tracks:
            if tr.get("kind") == "audio" or tr.get("hidden"):
                continue
            ax, ay = project.anchored(holder, tr, t) if holder is not None else (0.0, 0.0)
            on_it = QTransform.fromTranslate(ax * W / 2, -ay * H / 2) * xf
            for c in tr["clips"]:
                if c["type"] == "filter" or c.get("transform") is None or not render.on_frame(c, t, fps):
                    continue
                at = t - c["start_us"]
                if project.is_group(c):
                    src = project.source_time(c, at)
                    walk(shown(c, W, H, src, fps), src, W, H, canvasgeo.group_xf(c, W, H, at) * on_it, (*path, c["id"]), c)
                elif c["type"] == "compound":
                    comp = components.content(c, at)
                    w, h = comp["width"], comp["height"]
                    k = min(W / w, H / h)
                    inside = QTransform.fromTranslate(-w / 2, -h / 2) * QTransform.fromScale(k, k) * render.clip_world(c, at, W, H) * on_it
                    walk(comp["tracks"], 0 if comp.get("static") else project.source_time(c, at), w, h, inside, (*path, c["id"]))
                else:
                    out[(*path, c["id"])] = [on_it.map(q).toTuple() for q in canvasgeo.Box(c, W, H, at).corners()]
    walk(level["tracks"], t_us, level.get("width") or root["width"], level.get("height") or root["height"], QTransform(), ())
    return out


def rooms(root, kids, level, t_us):
    """How big the clips that show compounds kids count in the layouts they are in, for keep_rooms(): asked before 畫布 changes what
    that is - a group is as big as what is in it, a compound clip as its canvas. At the playhead, t_us of the open level."""
    from . import edit
    starts, fps, out = edit.abs_starts(level), float(root.get("fps") or 30.0), []
    for comp in root["compounds"].values():
        own = comp if comp.get("canvas") != "parent" else level
        W, H = own.get("width") or root["width"], own.get("height") or root["height"]
        for c in (c for tr in comp.get("tracks") or () for c in tr["clips"] if on(comp)):
            if c.get("compound_id") not in kids or not relative(c):
                continue
            t = min(max(t_us - starts.get(c["id"], t_us), 0), max(0, c["duration_us"] - 1))
            if min(own_size(c, W, H, t, fps)[:2]) <= EPS:         # (nothing in it there: as when the first of it comes)
                begins = [k["start_us"] - c.get("source_start_us", 0) for _tr, k in _layers(c["compound"]["tracks"])]
                t = min((b for b in begins if 0 <= b < c["duration_us"]), default=t)
            size = own_size(c, W, H, t, fps)
            out.append((c, W, H, t, size, place(c, 0.0, 0.0, None, None, W, H, c["start_us"] + t, size)[:2]))
    return out


def keep_rooms(root, held):
    """The clips of rooms() count as big as they did, and are where they were in the room they have."""
    fps = float(root.get("fps") or 30.0)
    for c, W, H, t, was, at in held:
        now = own_size(c, W, H, t, fps)
        if min(*was[:2], *now[:2]) <= EPS:
            continue
        c["layout"]["base"] = [round(b * a / n, 9) for b, a, n in zip(base_of(c), was, now)]
        there = place(c, 0.0, 0.0, None, None, W, H, c["start_us"] + t, own_size(c, W, H, t, fps))
        for (_k, off), a, b in zip(OFFSET, at, there):
            if abs(a - b) > 1e-6:
                c["transform"][off] = plus(c["transform"].get(off), a - b)


def change_layer(root, level, cid, key, v, t_us):
    """Layer cid's own way in the layout it is in: w / h ("fixed" / "fill"), absolute, "room:w" / "room:h" (how big it counts: it is
    made that big, its own proportions kept)."""
    from . import edit
    home = Home(root, level, cid, t_us)
    c = home.clip
    if not on(home.comp):
        _adopt(home)
    own = c.setdefault("layout", {})
    if key == "absolute":
        if v:
            release(c, home.solve(slide=True)[0].get(cid), home.H)
            c["layout"] = dict(own, absolute=True)
        else:
            own.pop("absolute", None)
            join(c, home.time_of(c))
    elif key.startswith("room:"):
        now = own_size(c, home.W, home.H, home.time_of(c), home.fps)[key[-1] == "h"]
        k = float(v) / now if now > EPS else 1.0
        if k > 0:
            own["base"] = [round(x * k, 6) for x in base_of(c)]
            for name in ("scale", "scale_y"):
                if name in c["transform"]:
                    c["transform"][name] = edit._times(c["transform"][name], k)
    else:
        own[key] = v
    return True


def layer_at(root, level, cid, x, y, t_us):
    """The id of the layer beside cid in its layout that is seen at (x, y) px of their canvas at the playhead, or None."""
    from . import canvasgeo
    home = Home(root, level, cid, t_us)
    flow = _now(home.tracks, home.matte, home.t, home.fps)[0]
    placed, _frame = home.solve(slide=True)
    for c in flow:
        if c["id"] != cid and c["id"] in placed:
            t = home.t - c["start_us"]
            if canvasgeo.layer_box(plain(moved(c, placed[c["id"]], home.H), None, t), home.W, home.H, t, home.fps).contains(x, y):
                return c["id"]
    return None


def put_at(root, level, a, b):
    """Layer a goes to the place of layer b of the same layout, and those from there to where it was move up by one: its track does,
    with whatever else is on it."""
    from . import edit
    comp = Home(root, level, a, 0).comp
    ids = [t["id"] for t in reversed(comp["tracks"]) if t["kind"] != "audio"] + [t["id"] for t in comp["tracks"] if t["kind"] == "audio"]
    i, j = (ids.index(edit.find(level, cid)[0]["id"]) for cid in (a, b))
    ids.insert(j, ids.pop(i))
    edit.set_track_order(comp, ids)
    return True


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
    for c in by.values():
        if in_flow(c) and "base" not in (c.get("layout") or {}):         # (new in it: moved in, pasted, drawn there)
            join(c, c["duration_us"] / 2)
            changed = True
        elif in_flow(c):
            changed |= _loosen(c, c["duration_us"] / 2)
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


def _inside_out(comps):
    """[(id, compound)] of all but the groups', a component with a layout before what shows it: that one goes by its size."""
    out, seen = [], set()

    def visit(kid):
        comp = comps.get(kid)
        if comp is None or kid in seen or comp.get("canvas") == "parent":
            return
        seen.add(kid)
        for c in (c for tr in project.all_tracks(comp.get("tracks") or ()) for c in tr["clips"] if c.get("type") == "compound"):
            for k in (c.get("compound_id"), *(c.get("variant_comps") or ())):
                if on(comps.get(k)):
                    visit(k)
        out.append((kid, comp))
    for kid in comps:
        visit(kid)
    return out


def settle(root):
    """After an edit: every layout of these rules in project root stored in its layers. Whether anything changed. (A project
    with none: one look at each compound.)"""
    comps = root.get("compounds") or {}
    if not used(root):
        return False
    from . import textvars
    fps = float(root.get("fps") or 30.0)
    changed, seen = False, set()

    def level(tracks, W, H, laid=False, depth=0):
        nonlocal changed
        for tr in tracks:
            for g in tr["clips"]:
                if not laid and "base" in (g.get("layout") or {}):       # (out of the layout it was in)
                    release(g)
                    changed = True
                comp = g.get("compound") if project.is_group(g) else None
                if comp is None or id(comp) in seen or depth > 12:
                    continue
                seen.add(id(comp))
                level(comp["tracks"], W, H, on(comp), depth + 1)
                if on(comp):
                    changed |= store(comp["tracks"], settings(comp), comp["auto_layout"], W, H, fps, comp.get("matte"))
    with textvars.rate_at(fps):
        for kid, comp in _inside_out(comps):
            W, H = comp.get("width") or root.get("width") or 1920, comp.get("height") or root.get("height") or 1080
            if on(comp) and not comp.get("component"):       # (nothing would lay it out: its layers could not be moved)
                _take_off(comp)
                changed = True
            level(comp.get("tracks") or (), W, H, on(comp))
            if on(comp) and comp.get("component"):
                changed |= _settle_component(root, kid, comp, W, H, fps)
    return changed


def _resize(root, kid, comp, W, H, w, h):
    """Component comp's canvas, W x H, made w x h round its layers, the instances as big per px of it as they were."""
    from . import edit
    edit.resize_compound(root, kid, (w, h), scale=1.0)
    for lvl, c in _instances(root, kid):
        LW, LH = lvl.get("width") or root["width"], lvl.get("height") or root["height"]
        k = min(LW / W, LH / H) / min(LW / w, LH / h)
        for key in ("scale", "scale_y"):
            if key in c["transform"]:
                c["transform"][key] = edit._times(c["transform"][key], k)
        if "base" in (c.get("layout") or {}) and "scale" in c["transform"]:      # (in a layout: how big it counts there goes with it)
            c["layout"]["base"] = [round(v * k, 6) for v in base_of(c)]


def _settle_component(root, kid, comp, W, H, fps):
    """Component comp as big as its layers want, the ways it hugs them, and its layers put in place."""
    s = settings(comp)
    w, h = wanted(comp["tracks"], s, W, H, 0, fps)
    changed = (w, h) != (W, H)
    if changed:
        _resize(root, kid, comp, W, H, w, h)
    return store(comp["tracks"], dict(s, w=w, h=h, size=["fixed", "fixed"]), None, w, h, fps, level=True) or changed
