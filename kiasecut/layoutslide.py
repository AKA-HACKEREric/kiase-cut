"""補位動畫: when an 自動排版 changes - a layer comes or goes, words get wider - what it places slides to its new place.

Settings, with the layout's (layoutrun.py): "slide_us" (how long; 0 or none: it jumps), "slide_curve" (fx.curve_keys: 0 where it was,
1 where it goes), "early" (a layer that comes finds its room made: the others have slid by the frame it shows; else they begin then).

Where something is at a moment depends on the moment only. The layout is worked out as it would be without this - the targets -
at the project's frames of the group's own time, and what changed from one frame to the next is an event. At a moment it is at
its target, less what is left of every event no older than the slide: the change x (1 - curve(how long ago / how long it takes)).
One that begins while another runs is added to it. An event of a layer that comes is moved the slide's length earlier when
`early`. The first frame is no event, and a layer is part of the events between frames it is there at both of.

What slides is the side the alignment holds (its left edge, middle or right edge), so that words that get wider in place do not
shake; a layer that fills slides in size too, and the frame with them. Not events:
    a size with keyframes, an LFO or an expression: what is next to it keeps to it as it grows (steady())
    a layer that takes over from another on its track at the same frame (a subtitle after a subtitle) neither comes nor goes: the
    difference in size is what changes.

The targets of a group are kept while its clips are the same objects (keeping(): a renderer's view whose clips are never written
into), so a frame played needs one new one; a jump needs a slide's length of them."""
import collections
import math
import threading
from contextlib import contextmanager

from . import curves, layoutrun, project

FRAME = ""                      # (the frame's own entry among the layers' ids)
KEPT = 200_000                  # targets kept by a renderer, counted by the layers in them (about 200 bytes each: 40 MB)
RUNS = 512                      # groups kept
DEFAULT_US = 300_000            # (what a layout made in KiaseCut starts with)
_here = threading.local()


def length(s):
    return max(0.0, float(s.get("slide_us") or 0.0))


class Kept:
    """The Runs of the groups drawn lately."""

    def __init__(self):
        self.runs = collections.OrderedDict()
        self.size = 0
        self.shown = {}                                   # id(a group's tracks) -> (them, where its layers were last put, the tracks that made)
        self.root = None                                  # (the view the Runs that read the global parameters are of: those of an older go)

    def run(self, key, make, root=None):
        if root is not None and root is not self.root:
            self.root = root
            for old in [k for k, r in self.runs.items() if r.names is not None]:
                self.size -= self.runs.pop(old).size
        got = self.runs.get(key)
        if got is None:
            got = self.runs[key] = make()
            got.kept = self
        self.runs.move_to_end(key)
        while (self.size > KEPT or len(self.runs) > RUNS) and len(self.runs) > 1:
            self.size -= self.runs.popitem(last=False)[1].size
        if self.size > KEPT:                              # (one long group alone: it begins again)
            got.drop()
            self.size = got.size
        return got


def same_as_last(tracks, placed, make):
    """make() - tracks with their layers put where placed says - or what it made the last time, when that was the same."""
    kept = getattr(_here, "kept", None)
    if kept is None:
        return make()
    got = kept.shown.get(id(tracks))
    if got is None or got[0] is not tracks or got[1] != placed:
        if len(kept.shown) >= RUNS:
            kept.shown.clear()
        got = kept.shown[id(tracks)] = (tracks, placed, make())
    return got[2]


@contextmanager
def keeping(kept=None, grid=None):
    """Meanwhile what is worked out is kept in `kept` (None: not), and the project's frames are grid a second (None: as asked for)."""
    was = getattr(_here, "kept", None), getattr(_here, "grid", None)
    _here.kept, _here.grid = kept, grid
    try:
        yield
    finally:
        _here.kept, _here.grid = was


def _identity(tracks, out, held, depth=0):
    """What a group's layers are, by the objects they are: into out (ids, the tracks' switches), held (the objects)."""
    for tr in tracks:
        out.append((tr.get("kind"), bool(tr.get("hidden"))))
        for c in tr["clips"]:
            out.append(id(c))
            held.append(c)
            comp = c.get("compound")
            if comp is not None and depth < 12:
                out.append(repr(comp.get("auto_layout")))
                _identity(c.get("tracks") or comp.get("tracks") or (), out, held, depth + 1)


def _reads(tracks, test):
    return any(test(c) for c in project.walk_clips(tracks))


def steady(c):
    """Whether how big layer c is moves by itself, bit by bit: numbers with keyframes, an LFO, an expression."""
    if any(p.startswith(("asset.", "viz.", "text.")) for p in c.get("expr") or ()):
        return True
    tx = c.get("text")
    if tx is not None:
        from . import textlayout
        return any(curves.is_animated(tx.get(k)) for k in textlayout.ANIM_FIELDS if k not in layoutrun.NOT_SIZE)
    held = c.get("asset") or c.get("viz")
    if held:
        return curves.is_animated(held.get("w")) or curves.is_animated(held.get("h"))
    if project.is_group(c):
        return any(steady(k) for _tr, k in layoutrun._layers(c["tracks"]))
    if c["type"] == "compound":
        from . import components
        kinds = {p["id"]: p["kind"] for p in components.params(c.get("compound"))}
        return any(kinds.get(pid) == "number" and curves.is_animated(v) for pid, v in (c.get("params") or {}).items())
    return False


class Target:
    """The layout at a frame: at {id: (x, y of the side that is held, w, h or None - the size when it fills)}, FRAME the frame's;
    there {id: its track's id}; sizes {id: (w, h, ...)}."""
    __slots__ = ("at", "there", "sizes")


class Run:
    """One group's (or component's) layout as time goes by."""

    def __init__(self, tracks, s, W, H, grid, names, u, matte, level):
        self.tracks, self.s, self.W, self.H, self.grid = tracks, s, W, H, grid
        self.matte, self.level, self.names, self.u0 = matte, level, names, u
        self.frames = length(s) * grid / curves.US               # (how long it takes, in frames)
        self.curve = _curve(s.get("slide_curve"))
        self.kx, self.ky = layoutrun.sides(s)
        self.early = bool(s.get("early"))
        self.track_of = {c["id"]: tr["id"] for tr, c in layoutrun._layers(tracks, matte)}
        self.steady = {c["id"] for _tr, c in layoutrun._layers(tracks, matte) if steady(c)}
        self.starts = sorted({round(c["start_us"] * grid / curves.US) for _tr, c in layoutrun._layers(tracks, matte)})
        self.clock = None                                    # (the computer's clock at the group's time 0, for words that show it)
        self.held, self.kept, self.size = None, None, 0
        self.targets, self.changes = {}, {}

    def drop(self):
        self.targets, self.changes, self.size = {}, {}, 0

    def _names(self, t):
        """The global parameters as they were at the group's time t."""
        if self.names is None or getattr(self.names, "root", None) is None:
            return self.names
        from . import rack
        return rack.values(self.names.root, self.names.t_us + t - self.u0)

    def rects(self, j, without=(), sizes=None):
        from . import textvars
        t = j * curves.US / self.grid
        with textvars.clock_at(self.clock + t / curves.US) if self.clock is not None else _nothing():
            return layoutrun.rects(self.tracks, self.s, self.W, self.H, t, self.grid, self._names(t) if self.names is not None else None,
                                   self.matte, self.level, without=without, sizes=sizes)

    def held_side(self, rects, frame, sizes):
        out = {}
        for cid, (cx, cy, w, h) in rects.items():
            sw, sh = sizes.get(cid, (0.0, 0.0))[:2]
            out[cid] = (None if cx is None else cx + (self.kx - 0.5) * (sw if w is None else w),
                        None if cy is None else cy + (self.ky - 0.5) * (sh if h is None else h), w, h)
        x, y, w, h = frame
        out[FRAME] = (x + self.kx * w, y + self.ky * h, w, h)
        return out

    def target(self, j):
        got = self.targets.get(j)
        if got is None:
            got = self.targets[j] = Target()
            rects, frame, got.sizes, _pairs = self.rects(j)
            got.at = self.held_side(rects, frame, got.sizes)
            got.there = {cid: self.track_of[cid] for cid in got.sizes}
            self.size += len(got.at) + 1
            if self.kept is not None:
                self.kept.size += len(got.at) + 1
        return got

    def change(self, j):
        """(what frame j changed, what layers that came with it changed or None): {id: (x, y, w, h)}, None when nothing did."""
        if j in self.changes:
            return self.changes[j]
        a, b = self.target(j - 1), self.target(j)
        got = None
        if a.there != b.there or any(abs(p - q) > layoutrun.EPS for cid, z in a.sizes.items() for p, q in zip(z[:2], b.sizes[cid][:2])):
            left = {tid for cid, tid in a.there.items() if cid not in b.there}
            new = [cid for cid, tid in b.there.items() if cid not in a.there and tid not in left]
            before = a.at
            grown = {cid: b.sizes[cid] for cid in self.steady if cid in a.there and cid in b.there and a.sizes[cid] != b.sizes[cid]}
            if grown:                                        # (as it was, those that grow by themselves as big as now)
                sizes = dict(a.sizes, **grown)
                before = self.held_side(*self.rects(j - 1, sizes=sizes)[:2], sizes)
            if new and self.early:
                r, frame, sizes, _pairs = self.rects(j, without=new)
                mid = self.held_side(r, frame, sizes)
                got = _less(mid, before), _less(b.at, mid)
            else:
                got = _less(b.at, before), None
        self.changes[j] = got
        return got

    def ease(self, x):
        return 0.0 if x <= 0 else 1.0 if x >= 1 else float(curves.value(self.curve, x * curves.US))

    def left(self, u):
        """(the frame u is in, {id: (x, y, w, h) still to go}) at the group's time u."""
        at = u * self.grid / curves.US
        k = max(0, math.floor(at + 0.01))
        out = {}

        def more(d, f):
            for cid, v in d.items():
                was = out.get(cid, (0.0, 0.0, 0.0, 0.0))
                out[cid] = tuple(p + q * f for p, q in zip(was, v))
        for j in range(max(1, k - math.ceil(self.frames) - 1), k + 1):
            ago = max(0.0, at - j) / self.frames
            if ago < 1:
                got = self.change(j)
                if got is not None:
                    more(got[0], 1 - self.ease(ago))         # (what came with an early one has its room by now)
        if self.early:
            for j in self.starts:
                if k < j <= at + self.frames:
                    got = self.change(j)
                    if got is not None and got[1] is not None:
                        more(got[1], -self.ease((at - j) / self.frames + 1))
        return k, out

    def rects_at(self, u, fps):
        """layoutrun.rects() at the group's time u, on the way to where they go; the frame too."""
        k, left = self.left(u)
        now = self.target(k)
        rects, frame, sizes, pairs = layoutrun.rects(self.tracks, self.s, self.W, self.H, u, fps, self.names, self.matte, self.level)
        here = self.held_side(rects, frame, sizes)
        out = {}
        for cid in rects:
            x, y, w, h = now.at.get(cid, here[cid])
            dx, dy, dw, dh = left.get(cid, (0.0, 0.0, 0.0, 0.0))
            w, h = None if w is None else max(0.0, w - dw), None if h is None else max(0.0, h - dh)
            sw, sh = sizes.get(cid, (0.0, 0.0))[:2]
            out[cid] = (None if x is None else x - dx - (self.kx - 0.5) * (sw if w is None else w),
                        None if y is None else y - dy - (self.ky - 0.5) * (sh if h is None else h), w, h)
        x, y, w, h = (p - q for p, q in zip(now.at[FRAME], left.get(FRAME, (0.0, 0.0, 0.0, 0.0))))
        return out, (x - self.kx * w, y - self.ky * h, max(0.0, w), max(0.0, h)), sizes, pairs


@contextmanager
def _nothing():
    yield


def _less(a, b):
    """{id: a's less b's} of what is in both."""
    return {cid: tuple(0.0 if p is None or q is None else p - q for p, q in zip(v, b[cid])) for cid, v in a.items() if cid in b}


def _curve(v):
    from . import fx
    return {"keys": [[k[0] * curves.US, k[1], k[2] * curves.US, k[3], k[4] * curves.US, k[5]] for k in fx.curve_keys(v or EASE)]}


EASE = (0.42, 0.0, 0.58, 1.0)            # (緩入緩出)


def run_of(tracks, s, W, H, u, fps, names, matte, level):
    """The Run of a layout, the one kept when its layers are the same objects."""
    from . import textvars
    grid = getattr(_here, "grid", None) or fps
    follows = _reads(tracks, lambda c: c.get("expr") or c.get("links"))
    ticks = _reads(tracks, lambda c: textvars.shows_clock(c.get("text")))
    names = names if follows else None
    clock = round((textvars.now() - u / curves.US) * grid) / grid if ticks else None    # (on the frames: it runs on evenly)

    def make():
        got = Run(tracks, s, W, H, grid, names, u, matte, level)
        got.clock = clock
        return got
    kept = getattr(_here, "kept", None)
    if kept is None:
        return make()
    key, held = [], []
    _identity(tracks, key, held)
    since = round(names.t_us - u) if names is not None else None       # (where its time 0 is on the timeline)
    got = kept.run((tuple(key), repr(s), W, H, grid, bool(level), bool((matte or {}).get("on")), textvars.viewing(), clock, since,
                    names is not None), make, names.root if names is not None else None)
    if got.held is None:
        got.held = held                                  # (kept with it: an id is not given to another object meanwhile)
    return got


def rects(tracks, s, W, H, u, fps, names=None, matte=None, level=False):
    """layoutrun.rects() with what changed lately still on its way."""
    return run_of(tracks, s, W, H, u, fps, names, matte, level).rects_at(u, fps)


def slides(comp):
    """Whether what the layout of compound comp places slides to its place."""
    return layoutrun.on(comp) and length(comp["auto_layout"]) > 0


def _resized(c, depth=0):
    """The moments, on the level clip c is on, group c may become another size because a layer in it, or in a group in it, comes or goes."""
    if not project.is_group(c) or depth > 12:
        return
    laid, slack = layoutrun.on(c.get("compound")), curves.US / 240
    for _tr, k in layoutrun._layers(c["tracks"], c.get("matte") if laid else None):
        if laid and not layoutrun.in_flow(k):
            continue
        for u in (k["start_us"], k["start_us"] + k["duration_us"], *_resized(k, depth + 1)):
            t = (u - c.get("source_start_us", 0)) / project.speed(c)
            if slack < t < c["duration_us"] - slack:
                yield c["start_us"] + t


def moving(comp):
    """[(from, to)] us of compound comp's own time in which its layers may be sliding because one came or went, or one in a group
    among them did."""
    if not slides(comp):
        return []
    s = comp["auto_layout"]
    more = curves.US / 24                                   # (a frame more: the slide ends between two, and is counted from the
    long, out = length(s) + more, []                        # frame a layer first shows at, which may be after its start)
    for _tr, c in layoutrun._layers(comp.get("tracks") or (), comp.get("matte")):
        if layoutrun.in_flow(c):
            a, b = c["start_us"], c["start_us"] + c["duration_us"]
            if a > curves.US / 240:                         # (there from the first frame on: it did not come)
                out.append((a - long, a + more) if s.get("early") else (a, a + long))
            out.append((b, b + long))
            out += [(t, t + long) for t in _resized(c)]
    return out
