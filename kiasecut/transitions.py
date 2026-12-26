"""Transitions (轉場): two clips that meet on a track, shown through a transition while they overlap.

THE DATA MODEL

A transition (the thing in the Library) is a compound of project.compounds with kind: "transition":
    {name, kind: "transition", width, height, duration_us, tracks, component: true, params: [...]}
  Its time is 0 - 100 %: duration_us (UNIT_US) is the whole of it, whatever the junction's length - a key at
  500000 is at 50 %. Two of its layers are placeholders, marked slot: "a" (the outgoing clip) and slot: "b" (the
  incoming one): ordinary full-canvas solid layers (so the compound opens, draws and is edited like any other,
  showing two plain colours), whose picture is swapped for the real clips' where the transition is used. They can
  be moved, scaled, faded, masked and given effects like any layer; anything else can lie over or under them. Its
  parameters are a component's (components.py). Its layers are laid out on its own canvas and stretched to the
  canvas of the level it is used on (positions are in canvas units already; a built-in asset's size is scaled).
  fixed (FIXED): [[from, to], ...] - its 固定長度 sections: each lasts in every overlap as long as it does in a one-second
  one (a flash of 4 frames stays 4 frames); the rest stretches to fill the overlap (tau()).

The built-in transitions (BUILTINS: 交叉淡化, 黑場, 白場) are such compounds too, made from the same blank one; one is put
into the project (as "tx_<key>") the first time it is used there and is the project's own from then on.

A transition applied to a junction is stored ON THE INCOMING CLIP (B), never as a copy of the compound:
    clip["transition"] = {id: the transition compound's id, duration_us: the overlap's length,
                          align: "center" | "end" | "start", params: {param id: value}, sound: {fade}}
  The outgoing clip (A) is not named: it is the clip of the same track that ends exactly where B starts
  (before()). No such clip, no transition. So it lives and travels with B: saved, copied, pasted, duplicated,
  moved to another track or into a group, undone and redone with it, with no other bookkeeping.
  align: where the overlap lies - centred on the junction, ending at it, or starting at it. params: B's own
  values of the transition's parameters, as a component clip's (never keyframed). sound.fade: "power" (equal power,
  the default), "linear" or "off" - how the two clips' sound crosses over the overlap.

The clips themselves are NOT moved or lengthened (as in Premiere and Resolve): A still ends and B still starts at
the junction, so every existing rule (clips of a track never overlap, trimming, snapping) holds as it was. The
overlap is drawn from what the clips have beyond their edges: A plays on past its end and B starts before its
start, out of their spare material (room()). Where a clip has none left, its last / first frame is held instead
(held() says how long: the timeline marks it). While it shows past its end A is otherwise as it was on its last
frame, and B before its start as on its first (their keyframes and effects do not run on; only the source does).

track["transitions"]: how many clips of the track carry a transition - DERIVED, kept by settle(), and the one
thing the per-frame code looks at: a track without it is drawn, heard and kept exactly as before (the renderers,
the mixers, the still-span finder and the frame cache each test this key and nothing else).

HOW THE RENDERER LEARNS IT

At time t on a track with the key, shown(track, t, ...) gives the clips to draw: the track's own, but while t is
inside an overlap (joins(): each junction's a, b, overlap lo - hi) A and B are left out and one stand-in clip put
in their place - a compound clip over lo - hi showing the transition compound at (t - lo) / (hi - lo) of its
length (as tau() has it with fixed sections), with its parameter values, in which each placeholder has become a compound clip showing a one-clip
level: A (or B) as it is at t. From there on it is an ordinary compound clip: both renderers, the preview and the
export draw it with the code they have. sounding(track) does the same for the mixers: A and B lengthened into the
overlap, each with a fade (ramp()).

WHAT EDITS DO TO IT (Premiere's rules, kept by settle() after every edit: edit.History.do)

- Both clips moved together, or the junction rolled (A's end and B's start moved together): it follows.
- B copied, pasted or duplicated: the copy keeps it where a clip ends at its start (else it goes).
- Either clip moved away, trimmed off the junction or deleted, or anything put between them: it goes (undo
  brings it back). A gap closed again by a ripple puts the clips before and after next to B: B's transition is then
  between them.
- A split: the left half keeps its incoming transition, the right half takes none (edit.split).
- A clip made shorter than the overlap's part on it, or two overlaps meeting on one clip: the later one is
  shortened (never below MIN_US: then it goes).
- Its compound deleted: it goes.
Only clips that draw can be joined (can_join); sound-only tracks are left for a later stage.
"""
import collections
import os

import numpy as np

from . import curves, project

KEY = "transition"               # the clip key (on the incoming clip)
FLAG = "transitions"             # the track key (derived: settle)
KIND = "transition"              # compound["kind"]
SLOT = "slot"                    # a placeholder layer's key: "a" | "b"
FIXED = "fixed"                  # a transition compound's 固定長度 sections: [[from, to], ...] (its own time, us)
UNIT_US = 1_000_000              # a transition compound's own length: its 0 - 100 %
DEFAULT_US = 1_000_000           # the length a new one is given (as much of it as fits)
MIN_US = 1_000_000 // 60         # an overlap is never shorter (edit.MIN_US)
ALIGNS = ("center", "end", "start")
FADES = ("power", "linear", "off")
VISUAL = ("image", "video", "text", "compound", "group")
WIDTH, HEIGHT = 1920, 1080       # the canvas transitions are laid out on
SLOT_COLORS = {"a": "#3a6ea5", "b": "#b0683a"}       # what the placeholders show where no clip stands in for them
US = 1_000_000
INF = float("inf")

Join = collections.namedtuple("Join", "a b tr lo hi")     # a transition in use: the two clips, clip["transition"], its overlap (level us)


# -- the model --------------------------------------------------------------------------------------
def is_transition(comp):
    return bool(comp) and comp.get("kind") == KIND


def can_join(c):
    """Whether a clip can be one side of a transition: it draws a picture of its own."""
    return c.get("type") in VISUAL and not c.get("matte_only") and \
        not (c["type"] == "image" and (c.get("camera") or c.get("light")))


def end(c):
    return c["start_us"] + c["duration_us"]


def before(track, b):
    """The clip of track that ends exactly where clip b starts (the A of b's junction), or None."""
    s = b["start_us"]
    for c in track["clips"]:
        if c is not b and c["duration_us"] > 0 and end(c) == s:
            return c
    return None


def joins(track):
    """[Join] of the transitions of a track that hold, in time order, each with the overlap it really has: as long as
    asked, but inside its two clips and not into the overlap before it (see the module's text)."""
    clips = track["clips"]
    ends = {end(c): c for c in clips if c["duration_us"] > 0}
    found = []
    for b in clips:
        tr = b.get(KEY)
        if not tr:
            continue
        a = ends.get(b["start_us"])
        if a is None or a is b or not can_join(a) or not can_join(b):
            continue
        found.append((a, b, tr))
    if len(found) > 1:
        found.sort(key=lambda j: j[1]["start_us"])
    out, floor = [], -INF
    for a, b, tr in found:
        j = b["start_us"]
        lo, hi = span(j, tr, j - max(a["start_us"], floor), end(b) - j)
        if hi - lo < MIN_US:
            continue
        out.append(Join(a, b, tr, lo, hi))
        floor = hi
    return out


def span(j, tr, room_before=INF, room_after=INF):
    """(lo, hi) of the overlap of transition tr at a junction at j, with at most that much room on either side."""
    try:
        length = max(0, int(tr.get("duration_us") or 0))
    except (TypeError, ValueError):
        length = 0
    align = tr.get("align")
    if align == "end":
        return j - int(min(length, room_before)), j
    if align == "start":
        return j, j + int(min(length, room_after))
    half = int(min(length // 2, room_before, room_after))
    return j - half, j + half


def longest(track, b):
    """The longest overlap b's transition can have with its alignment, or 0 when it has no junction."""
    for j in joins(dict(track, clips=[dict(c, **{KEY: dict(c[KEY], duration_us=1 << 60)}) if c is b else c
                                      for c in track["clips"]])):
        if j.b["id"] == b["id"]:
            return j.hi - j.lo
    return 0


def join_of(track, b):
    """The Join of clip b's transition on track, or None."""
    return next((j for j in joins(track) if j.b is b), None)


def _source_len(c):
    if c["type"] in ("video", "audio"):
        return (c.get("media") or {}).get("duration_us")
    if c["type"] in ("compound", "group") and c.get("compound") and not project.is_static(c):
        return c["compound"].get("duration_us")
    return None


def room(c):
    """(before its start, after its end): how much spare material clip c has past each edge, in clip time (us); INF where
    it needs none (a picture, a text, a still or frozen clip can be any length)."""
    n = _source_len(c)
    if n is None or project.frozen(c) is not None:
        return INF, INF
    v = project.speed(c)
    lo, hi = project.source_window(c) if project.curve_reverses(c) else (project.source_time(c, 0), project.source_time(c, c["duration_us"]))
    return max(0.0, lo) / v, max(0.0, n - hi) / v


def held(j):
    """(us of A's last frame held, us of B's first frame held) in the overlap of Join j: what the clips lack in spare
    material (0, 0: none held)."""
    cut = j.b["start_us"]
    after, before = j.hi - cut, cut - j.lo
    tail, head = room(j.a)[1], room(j.b)[0]
    return (round(after - tail) if tail < after else 0), (round(before - head) if head < before else 0)


def used(p):
    """Whether any clip of project p (in memory or as stored) carries a transition."""
    def inside(tracks):
        return any(KEY in c or ("tracks" in c and "compound_id" not in c and inside(c["tracks"]))
                   for t in tracks for c in t.get("clips") or ())
    return any(inside(comp.get("tracks") or ()) for comp in (p.get("compounds") or {}).values())


def settle(p):
    """Bring every track of project p in line with its clips (after an edit, after loading): transitions that no longer
    hold go, overlaps too long for their clips are shortened, and track["transitions"] says how many are left.
    Returns whether anything changed. A project with no transition is only looked through."""
    comps = p.get("compounds") or {}
    changed, seen = False, set()
    for comp in list(comps.values()):
        for t in project.all_tracks(comp.get("tracks") or ()):
            if id(t) in seen:
                continue
            seen.add(id(t))
            marked = [c for c in t["clips"] if KEY in c]
            if not marked:
                if FLAG in t:
                    del t[FLAG]
                    changed = True
                continue
            live = {id(j.b): j for j in joins(t)}
            n = 0
            for b in marked:
                j, tr = live.get(id(b)), b[KEY]
                if j is None or not isinstance(tr, dict) or not is_transition(comps.get(tr.get("id"))):
                    del b[KEY]
                    changed = True
                    continue
                n += 1
                if j.hi - j.lo < int(tr.get("duration_us") or 0) - 1:
                    tr["duration_us"] = j.hi - j.lo
                    changed = True
            if n != t.get(FLAG, 0):
                changed = True
                if n:
                    t[FLAG] = n
                else:
                    t.pop(FLAG, None)
    return changed


# -- transition compounds ---------------------------------------------------------------------------
def _slot(which, clip_id):
    from . import assets
    asset = assets.make(assets.get("solid.custom"), SLOT_COLORS[which], "#000000", WIDTH, HEIGHT)
    return {"id": clip_id, "type": "image", "name": which.upper(), SLOT: which, "start_us": 0, "duration_us": UNIT_US,
            "source_start_us": 0, "media": {"path": "", "width": WIDTH, "height": HEIGHT},
            "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}, "asset": asset}


def blank(name, new_id):
    """A new transition compound: the two placeholders, A under B, and nothing else (B simply covers A: a cut at the
    overlap's start). new_id() gives each layer its id."""
    return {"name": name, "kind": KIND, "width": WIDTH, "height": HEIGHT, "duration_us": UNIT_US, "component": True,
            "params": [],
            "tracks": [{"id": "txa", "kind": "video", "name": "A", "clips": [_slot("a", new_id())]},
                       {"id": "txb", "kind": "video", "name": "B", "clips": [_slot("b", new_id())]}]}


BUILTIN = "builtin:"              # a reference to a built-in transition: "builtin:<key>" (BUILTINS)


def _key(t, v):
    return [int(t), v, 0, 0, 0, 0]       # (straight lines between keys: curves.py)


def _fade(comp, _new_id):
    """交叉淡化: A fades out while B is added in - at every moment (1 - f) of A and f of B, colour and alpha alike."""
    sl = slots(comp)
    sl["a"]["transform"]["opacity"] = {"keys": [_key(0, 1.0), _key(UNIT_US, 0.0)]}
    sl["b"]["transform"]["opacity"] = {"keys": [_key(0, 0.0), _key(UNIT_US, 1.0)]}
    sl["b"]["blend"] = "add"


def _dip(colour):
    """黑場 / 白場: a colour comes up over A, B takes A's place under it at 50 %, and the colour goes again. The colour is
    the transition's parameter (顏色)."""
    def make(comp, new_id):
        from . import assets
        sl = slots(comp)
        sl["b"].update(start_us=UNIT_US // 2, duration_us=UNIT_US - UNIT_US // 2)
        layer = {"id": new_id(), "type": "image", "name": "顏色", "start_us": 0, "duration_us": UNIT_US, "source_start_us": 0,
                 "media": {"path": "", "width": WIDTH, "height": HEIGHT},
                 "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0,
                               "opacity": {"keys": [_key(0, 0.0), _key(UNIT_US // 2, 1.0), _key(UNIT_US, 0.0)]}},
                 "asset": assets.make(assets.get("solid.custom"), colour, "#000000", WIDTH, HEIGHT)}
        comp["tracks"].append({"id": "txc", "kind": "video", "name": "顏色", "clips": [layer]})
        comp["params"].append({"id": "p1", "name": "顏色", "kind": "color", "binds": [[layer["id"], "color"]]})
    return make


def _eased(*points):
    """Keys through (t, v) points, eased in and out between each two (a soft start and stop: curves.py's handles)."""
    keys = [[int(t), v, 0, 0, 0, 0] for t, v in points]
    for a, b in zip(keys, keys[1:]):
        span = (b[0] - a[0]) * 0.45
        a[4], b[2] = span, -span
    return {"keys": keys}


def _tf(layer, **keys):
    layer["transform"].update(keys)


DIRS = {"left": (-2.0, 0.0), "right": (2.0, 0.0), "up": (0.0, 2.0), "down": (0.0, -2.0)}     # (transform units: 2 is the canvas)
ARROWS = {"left": "←", "right": "→", "up": "↑", "down": "↓"}


def _push(way):
    """推進: B pushes A out of the picture, the two side by side, towards way."""
    dx, dy = DIRS[way]

    def make(comp, _new_id):
        sl = slots(comp)
        _tf(sl["a"], x=_eased((0, 0.0), (UNIT_US, dx)), y=_eased((0, 0.0), (UNIT_US, dy)))
        _tf(sl["b"], x=_eased((0, -dx), (UNIT_US, 0.0)), y=_eased((0, -dy), (UNIT_US, 0.0)))
    return make


def _slide(way):
    """滑入: B slides in over A, coming in towards way (A stays)."""
    dx, dy = DIRS[way]

    def make(comp, _new_id):
        _tf(slots(comp)["b"], x=_eased((0, -dx), (UNIT_US, 0.0)), y=_eased((0, -dy), (UNIT_US, 0.0)))
    return make


def _wipe(way):
    """擦除: B shows behind an edge that sweeps over the picture towards way (a soft edge: 柔邊, its mask's feather)."""
    dx, dy = DIRS[way]

    def make(comp, _new_id):
        b = slots(comp)["b"]
        b["mask"] = {"kind": "rectangle", "invert": False, "w": 1.0, "h": 1.0, "rotation": 0.0, "feather": 0.04,
                     "cx": _eased((0, -dx), (UNIT_US, 0.0)), "cy": _eased((0, -dy), (UNIT_US, 0.0))}
    return make


def _zoom(comp, _new_id):
    """縮放: A grows as it fades, B comes in from bigger and settles - the picture filled all through."""
    sl = slots(comp)
    _fade(comp, _new_id)
    _tf(sl["a"], scale=_eased((0, 1.0), (UNIT_US, 2.5)))
    _tf(sl["b"], scale=_eased((0, 2.5), (UNIT_US, 1.0)))


def _spin(comp, _new_id):
    """旋轉: A turns and shrinks away by the middle, B turns and grows in from there."""
    sl = slots(comp)
    half = UNIT_US // 2
    sl["a"]["duration_us"] = half
    sl["b"].update(start_us=half, duration_us=UNIT_US - half)
    _tf(sl["a"], rotation=_eased((0, 0.0), (half, 180.0)), scale=_eased((0, 1.0), (half, 0.0)))
    _tf(sl["b"], rotation=_eased((0, -180.0), (UNIT_US - half, 0.0)), scale=_eased((0, 0.0), (UNIT_US - half, 1.0)))


def _with_effect(layer, ref, new_id, **params):
    from . import fx
    e = fx.new_effect(ref, new_id())
    e["params"].update(params)
    layer.setdefault("effects", []).append(e)
    return e


def _blur(comp, new_id):
    """模糊: a cross-fade through a blur - A blurs away as B comes out of one."""
    sl = slots(comp)
    _fade(comp, new_id)
    _with_effect(sl["a"], "builtin:blur", new_id, radius=_eased((0, 0.0), (UNIT_US, 60.0)), radius_y=_eased((0, 0.0), (UNIT_US, 60.0)))
    _with_effect(sl["b"], "builtin:blur", new_id, radius=_eased((0, 60.0), (UNIT_US, 0.0)), radius_y=_eased((0, 60.0), (UNIT_US, 0.0)))


def _flash(comp, new_id):
    """閃白: a short flash of a colour (顏色) in the middle - B in its place under it. The flash is a 固定長度 section: it
    lasts as long in a long transition as in a short one."""
    _dip("#ffffff")(comp, new_id)
    sl = slots(comp)
    a, mid, b = int(UNIT_US * 0.4), UNIT_US // 2, int(UNIT_US * 0.6)
    flash = next(c for t in comp["tracks"] for c in t["clips"] if not c.get(SLOT))
    flash["transform"]["opacity"] = {"keys": [_key(0, 0.0), _key(a, 0.0), _key(mid, 1.0), _key(b, 0.0), _key(UNIT_US, 0.0)]}
    sl["b"].update(start_us=mid, duration_us=UNIT_US - mid)
    comp[FIXED] = [[a, b]]


def _glitch(comp, new_id):
    """故障: the picture breaks up more and more, jumps to B at the middle and settles again."""
    sl = slots(comp)
    half = UNIT_US // 2
    sl["a"]["duration_us"] = half
    sl["b"].update(start_us=half, duration_us=UNIT_US - half)
    _with_effect(sl["a"], "builtin:glitch", new_id, intensity=_eased((0, 0.0), (half, 1.0)))
    _with_effect(sl["b"], "builtin:glitch", new_id, intensity=_eased((0, 1.0), (UNIT_US - half, 0.0)))


def _shatter(comp, new_id):
    """碎片: A breaks into glass that flies apart from the middle, B under it."""
    comp["tracks"].reverse()                                   # (A over B: B shows where A has gone)
    _with_effect(slots(comp)["a"], "builtin:pieces", new_id, cut="碎玻璃", count=14, order="從點擴散",
                 amount={"keys": [_key(0, 0.0), _key(UNIT_US, 100.0)]}, spread=0.5, jitter=0.3, push=700.0, turn=240.0,
                 size=0.5, fade=0.0, random=0.7, move=[0.0, 300.0])


# key -> (name, make(comp, new_id)): the built-in transitions, each made from blank() - ordinary transition compounds, not
# drawing code of their own (the names are Chinese here and translated where they are shown)
BUILTINS = {"fade": ("交叉淡化", _fade), "black": ("黑場", _dip("#000000")), "white": ("白場", _dip("#ffffff")),
            "flash": ("閃白", _flash),
            **{f"push_{w}": (f"推進 {ARROWS[w]}", _push(w)) for w in DIRS},
            **{f"slide_{w}": (f"滑入 {ARROWS[w]}", _slide(w)) for w in DIRS},
            **{f"wipe_{w}": (f"擦除 {ARROWS[w]}", _wipe(w)) for w in DIRS},
            "zoom": ("縮放", _zoom), "spin": ("旋轉", _spin), "blur": ("模糊", _blur), "glitch": ("故障", _glitch),
            "shatter": ("碎片", _shatter)}


# -- built-in transitions kept as files ------------------------------------------------------------------
FILE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "builtin_transitions")
# (transitions made in KiaseCut's own editor and saved as Library files - .kccomp, userlib.save_transition - that come with the
# program: each is a built-in like the ones above, "builtin:<file name>"; those of KILO, who made them, are named "[KILO] …")


def _from_file(path):
    """make(comp, new_id) for a built-in kept as a file: comp becomes the file's transition, with new ids for its layers. Its
    pictures are found beside it (paths relative to the file). One that shows other compounds is not taken (FileNotFoundError
    from the loader: none such is shipped)."""
    def make(comp, new_id):
        import copy
        import json
        with open(path, encoding="utf-8") as fh:
            pack = json.load(fh)
        if pack.get("format") != "kiasecut-compound" or len(pack.get("compounds") or {}) != 1:
            raise ValueError(f"{os.path.basename(path)}: one transition compound, nothing else")
        src = copy.deepcopy(pack["compounds"][pack["root"]])
        project._map_paths(src, lambda p: project.to_abs(p, os.path.dirname(path)))
        renamed = {}
        for t in project.all_tracks(src.get("tracks") or ()):
            for c in t["clips"]:
                renamed[c["id"]] = c["id"] = new_id()
        for p in src.get("params") or []:
            p["binds"] = [[renamed.get(cid, cid), prop] for cid, prop in p.get("binds") or []]
            if p.get("exprs"):
                p["exprs"] = {renamed.get(k.split(":", 1)[0], k.split(":", 1)[0]) + ":" + k.split(":", 1)[1]: x
                              for k, x in p["exprs"].items()}
        src.pop("library_source", None)
        comp.clear()
        comp.update(src, kind=KIND, component=True)
        comp["name"] = pack.get("name") or src.get("name") or ""
    return make


def _file_builtins():
    """{key: (name, make)} of the built-ins kept as files (FILE_DIR), by file name."""
    import json
    out = {}
    try:
        names = sorted(f for f in os.listdir(FILE_DIR) if f.endswith(".kccomp"))
    except OSError:
        return out
    for f in names:
        path = os.path.join(FILE_DIR, f)
        try:
            with open(path, encoding="utf-8") as fh:
                name = json.load(fh).get("name") or f[:-7]
        except (OSError, ValueError):
            continue
        out[f[:-7]] = (name, _from_file(path))
    return out


BUILTINS.update(_file_builtins())


def sample(comp, fps=30.0, compounds=None):
    """A small project-like view that shows transition compound comp between two plain colours (the placeholders' own),
    its overlap the whole of it: frame n of round(fps) is n / round(fps) of the transition - for a thumbnail, a preview.
    compounds: the project's, for the compounds comp shows."""
    half = US // 2
    a, b = _slot("a", "sample-a"), _slot("b", "sample-b")
    a.update(duration_us=half)
    b.update(start_us=half, duration_us=half, **{KEY: {"id": "sample", "duration_us": US, "align": "center"}})
    for c in (a, b):
        del c[SLOT]
    return {"width": WIDTH, "height": HEIGHT, "fps": fps, "duration_us": US, "compounds": dict(compounds or {}, sample=comp),
            "tracks": [{"id": "sample", "kind": "video", "name": "", "clips": [a, b], FLAG: 1}]}


def builtin(key, new_id):
    """The compound of built-in transition key, made afresh."""
    name, make = BUILTINS[key]
    comp = blank(name, new_id)
    make(comp, new_id)
    comp["builtin"] = key
    return comp


def ensure(root, ref, new_id, look=None):
    """The id of the project's compound for transition reference ref: a transition compound's own id, or "builtin:<key>" -
    that built-in's compound, put into the project the first time it is used (as "tx_<key>": every junction that uses it
    shares it). None when there is no such transition."""
    comps = root.setdefault("compounds", {})
    if isinstance(ref, str) and ref.startswith(BUILTIN):
        key = ref[len(BUILTIN):]
        if key not in BUILTINS:
            return None
        kid = "tx_" + key
        if not is_transition(comps.get(kid)):
            comps[kid] = dress(builtin(key, new_id), look)
        return kid
    return ref if is_transition(comps.get(ref)) else None


def show_preview(layer, media=None):
    """Placeholder layer made to show media while its transition is edited ({kind "image" | "video", path, width, height,
    duration_us}), or its plain colour again (None). Where the transition is used it is the real clip all the same."""
    which = layer[SLOT]
    for k in ("asset", "media", "volume"):
        layer.pop(k, None)
    layer["source_start_us"] = 0
    if media is None:
        plain = _slot(which, layer["id"])
        layer.update(type="image", media=plain["media"], asset=plain["asset"])
        return layer
    layer["type"] = media["kind"]
    layer["media"] = {"path": media["path"], "width": int(media["width"]), "height": int(media["height"]),
                      **{k: media[k] for k in ("turn", "as_stored") if k in media}}
    if media["kind"] == "video":
        layer["media"]["duration_us"] = int(media.get("duration_us") or 0)
        layer["volume"] = 0.0                              # (heard nowhere: only to look at)
    return layer


def dress(comp, look):
    """Transition compound comp with its placeholders that show their plain colour showing look's pictures instead
    ({"a" / "b": picture item}, assets.transition_item: KiaseCut's own A and B); comp itself."""
    for which, layer in slots(comp).items() if look else ():
        item = look.get(which)
        if item and (layer.get("asset") or {}).get("family") == "solid":
            show_preview(layer, item)
    return comp


def slots(comp):
    """{"a": layer, "b": layer}: the placeholders of a transition compound (those it still has)."""
    return {c[SLOT]: c for t in project.all_tracks(comp.get("tracks") or ()) for c in t["clips"] if c.get(SLOT) in ("a", "b")}


# -- drawing ----------------------------------------------------------------------------------------
def _frame(us, fps):
    return round(us * fps / US)


def shown(track, t_us, fps, W, H, comps):
    """The clips of a track with transitions to draw at t_us on a W x H level (see the module's text): its own, or
    inside an overlap its own without the two clips of that junction and with their stand-in."""
    f = _frame(t_us, fps)
    for j in joins(track):
        if _frame(j.lo, fps) <= f < _frame(j.hi, fps):
            comp = comps.get(j.tr.get("id"))
            if not is_transition(comp):
                break
            return [c for c in track["clips"] if c is not j.a and c is not j.b] + [stand_in(j, comp, t_us, fps, W, H)]
    return track["clips"]


def fixed(comp):
    """[(from, to)] of transition compound comp's 固定長度 sections (its own time, us), in order, inside it and apart."""
    length = max(comp.get("duration_us") or UNIT_US, 1)
    out = []
    for x in comp.get(FIXED) or ():
        try:
            a, b = max(0, int(x[0])), min(length, int(x[1]))
        except (TypeError, ValueError, IndexError):
            continue
        if b - a > 0:
            out.append((a, b))
    out.sort()
    kept = []
    for a, b in out:
        if kept and a < kept[-1][1]:
            a = kept[-1][1]
        if b > a:
            kept.append((a, b))
    return kept


def tau(comp, x, T):
    """The transition's own time (us) at x us into an overlap T us long: all of it stretched alike, but a 固定長度 section
    always lasts as long as it does in a one-second transition (UNIT_US: its own length) and the rest takes up what is
    left; where the overlap is too short for the fixed sections, all of it is squeezed alike."""
    length = max(comp.get("duration_us") or UNIT_US, 1)
    parts = fixed(comp)
    F = sum(b - a for a, b in parts)
    if not parts or T <= F or length <= F:
        return x * length / max(T, 1)
    k = (T - F) / (length - F)                              # real time per transition time, out of the fixed sections
    at, real = 0.0, 0.0
    for a, b in parts + [(length, length)]:
        free = (a - at) * k
        if x <= real + free:
            return at + (x - real) / k
        real += free
        if x <= real + (b - a):
            return a + (x - real)
        real += b - a
        at = b
    return float(length)


def stand_in(j, comp, t_us, fps, W, H):
    """The clip drawn in place of the two clips of Join j at t_us: a compound clip over the overlap showing transition
    compound comp at the moment tau() gives, its placeholders showing A and B as they are at t_us."""
    length = max(comp.get("duration_us") or UNIT_US, 1)
    rate = (j.hi - j.lo) / length                           # level time per transition time (on average)
    live = bool(j.tr.get("live"))
    subs = {"a": outgoing(j.a, t_us, fps, live), "b": incoming(j.b, t_us, fps, live)}
    now = tau(comp, t_us - j.lo, j.hi - j.lo)
    at = (t_us, now, W, H)
    kx, ky = W / (comp.get("width") or W), H / (comp.get("height") or H)
    view = dict(comp, width=W, height=H, tracks=_layers(comp["tracks"], subs, at, j.lo, rate, length, kx, ky))
    return {"id": j.b["id"] + ":transition", "type": "compound", "name": comp.get("name") or "", "start_us": j.lo,
            "duration_us": j.hi - j.lo, "source_start_us": now - (t_us - j.lo) / rate if comp.get(FIXED) else 0, "speed": 1.0 / rate,
            "compound": view,
            "params": j.tr.get("params") or {}}


def _level_of(c, W, H):
    return {"width": W, "height": H, "duration_us": 1 << 60, "tracks": [{"id": "tx", "kind": "video", "clips": [c]}]}


def _layers(tracks, subs, at, lo, rate, length, kx, ky):
    """A transition compound's tracks as they are drawn at a junction (at: the level's time, the transition's time, the
    level's canvas): each placeholder a compound clip showing its clip on a level of its own at the level's time, the
    built-in assets stretched with the canvas, and what lasts to the end of the transition lasting past it (the last
    frame of a long overlap is past the end at the transition's own rate).
    A placeholder that is added to what is under it (blend "add": a cross-fade is A fading out with B added in) hands its
    opacity to the clip it shows: Qt adds a faded picture wrongly where the sum passes 1 (white over white dips to grey,
    the alpha never reaches 1), a picture faded beforehand it adds exactly, as the GPU does both ways."""
    t_us, tau, W, H = at
    out = []
    for t in tracks:
        clips = []
        for c in t["clips"]:
            k = c
            if c.get(SLOT) in subs:
                inner = subs[c[SLOT]]
                k = {x: v for x, v in c.items() if x not in ("asset", "media", SLOT)}
                if c.get("blend") == "add":
                    tf, own = c.get("transform") or {}, inner.get("transform") or {}
                    k["transform"] = dict(tf, opacity=1.0)
                    inner = dict(inner, transform=dict(own, opacity=curves.value(own.get("opacity", 1.0), t_us - inner["start_us"])
                                                       * min(1.0, max(0.0, curves.value(tf.get("opacity", 1.0), tau - c["start_us"])))))
                k.update(type="compound", compound=_level_of(inner, W, H), source_start_us=t_us - (tau - c["start_us"]) * rate, speed=rate)
            elif project.is_group(c) and "tracks" in c:
                k = dict(c, tracks=_layers(c["tracks"], subs, at, lo, rate, length, kx, ky))
                if c.get("compound") is not None:
                    k["compound"] = dict(c["compound"], tracks=k["tracks"])
            elif c.get("asset") and (kx != 1 or ky != 1):
                a = dict(c["asset"])
                for key, f in (("w", kx), ("h", ky)):
                    if isinstance(a.get(key), (int, float)):
                        a[key] = a[key] * f
                k = dict(c, asset=a)
            if end(c) >= length - 1:
                k = dict(k, duration_us=c["duration_us"] + length)
            clips.append(k)
        out.append(dict(t, clips=clips))
    return out


def outgoing(a, t_us, fps, live=False):
    """Clip a as it is drawn at t_us in an overlap: itself until its end; past it, as it was on its last frame, its source
    playing on (held on its last frame where it has no more). live (an overlap made by laying one clip over the other):
    past its end it simply goes on - its keyframes and effects too, as if it had not been cut."""
    last_f = _frame(end(a), fps)
    if _frame(t_us, fps) < last_f:
        return a
    if live:
        long = a["duration_us"] + max(0, int(t_us - end(a))) + int(US / fps) + 1
        a = dict(a, duration_us=a["duration_us"] if a.get("speed_curve") else long)
        if a.get("speed_curve"):                          # (its curve goes on past its end, not stretched over the longer clip)
            project.recut_curve(a, 0, long)
        return a
    last = max(0.0, (last_f - 1) * US / fps - a["start_us"])          # clip time of its last frame
    n = _source_len(a)
    if n is None or project.frozen(a) is not None:
        return dict(a, start_us=t_us - last)
    v = project.speed(a)
    there = project.source_time(a, last)
    want = project.source_time(a, a["duration_us"]) + (t_us - end(a)) * v
    want = min(want, max(n - US / fps * v, there))
    return dict(a, start_us=t_us - last, source_start_us=a.get("source_start_us", 0) + want - there)


def incoming(b, t_us, fps, live=False):
    """Clip b as it is drawn at t_us in an overlap: itself from its start on; before it, as it is on its first frame, its
    source playing up to it (held on its first frame where it has none before). live: before its start it simply runs, as
    if it had started that much earlier - keyframes and effects too (its keys before its start are kept where they were)."""
    if _frame(t_us, fps) >= _frame(b["start_us"], fps):
        return b
    if live:
        return earlier(b, b["start_us"] - t_us)
    n = _source_len(b)
    if n is None or project.frozen(b) is not None:
        return dict(b, start_us=t_us)
    first = project.source_time(b, 0)
    want = max(0.0, first - (b["start_us"] - t_us) * project.speed(b))
    return dict(b, start_us=t_us, source_start_us=b.get("source_start_us", 0) + want - first)


def earlier(c, d):
    """A copy of clip c that starts d us earlier, its content where it was: the same frame of its source, its keyframes
    and effects at the same moments of the level (the part before its old start shows what it has before it)."""
    import copy
    from . import edit
    d = int(d)
    k = copy.deepcopy(c)
    k["start_us"] = c["start_us"] - d
    if c.get("speed_curve"):
        project.recut_curve(k, -d, c["duration_us"])
    else:
        k["duration_us"] = c["duration_us"] + d
    if not c.get("speed_curve") and _source_len(c) is not None and project.frozen(c) is None:
        k["source_start_us"] = max(0, round(c.get("source_start_us", 0) - d * project.speed(c)))
    edit.shift_keys(k, -d)
    return k


def pictures(tracks, t_us, fps):
    """How many more pictures the overlaps of a level's tracks draw at t_us than its clips alone: 1 for each overlap
    there (two clips where a cut would show one) - for an estimate of the work a frame takes."""
    f = _frame(t_us, fps)
    return sum(1 for t in tracks if t.get(FLAG) for j in joins(t) if _frame(j.lo, fps) <= f < _frame(j.hi, fps))


def overlaps(track):
    """[(lo, hi)] of a track's overlaps (us), in time order."""
    return [(j.lo, j.hi) for j in joins(track)]


# -- sound ------------------------------------------------------------------------------------------
def sounding(track):
    """The clips of a track with transitions as the mixers hear them: the two clips of each junction lengthened into
    the overlap as far as their source goes (silent beyond), each carrying its fade as "xfade":
    ((kind "in" | "out", from, to (clip time, us), curve), ...); the fade a clip has of its own at that end gives way."""
    js = joins(track)
    if not js:
        return track["clips"]
    swap = {}
    for j in js:
        curve = (j.tr.get("sound") or {}).get("fade", "power")
        if curve not in FADES or curve == "off":
            continue
        cut = j.b["start_us"]
        a, b = swap.get(id(j.a), j.a), j.b
        tail = 0 if a.get("speed_curve") else int(min(j.hi - cut, room(j.a)[1]))
        head = 0 if b.get("speed_curve") else int(min(cut - j.lo, room(j.b)[0]))
        swap[id(j.a)] = dict(a, duration_us=a["duration_us"] + tail, fade_out_us=0,
                             xfade=tuple(a.get("xfade") or ()) + (("out", j.lo - a["start_us"], j.hi - a["start_us"], curve),))
        start = b["start_us"] - head
        swap[id(j.b)] = dict(b, start_us=start, duration_us=b["duration_us"] + head, fade_in_us=0,
                             source_start_us=max(0, round(b.get("source_start_us", 0) - head * project.speed(b))),
                             volume=_later(b.get("volume", 1.0), head), xfade=(("in", j.lo - start, j.hi - start, curve),))
    return [swap.get(id(c), c) for c in track["clips"]]


def _later(value, d):
    """A keyframed value with its keys d us later (the clip starts that much earlier)."""
    if d and isinstance(value, dict) and value.get("keys"):
        return dict(value, keys=[[k[0] + d] + list(k[1:]) for k in value["keys"]])
    return value


def fades_of(c, start_us, rate):
    """Clip c's "xfade" in mixed time: ((kind, from, to, curve), ...) for a clip that starts at start_us where its time
    runs rate times the mix's."""
    return tuple((kind, start_us + t0 / rate, start_us + t1 / rate, curve) for kind, t0, t1, curve in c["xfade"])


def ramp(fades, t_us, n, hz):
    """The gain of n samples (float32 [n]) at hz from mixed time t_us on under fades (fades_of): equal power (the two
    sides' squares add up to 1) or linear."""
    t = t_us + np.arange(n, dtype=np.float64) * (US / hz)
    g = np.ones(n, np.float32)
    for kind, t0, t1, curve in fades:
        u = np.clip((t - t0) / max(t1 - t0, 1.0), 0.0, 1.0)
        if kind == "out":
            u = 1.0 - u
        g *= (np.sin(u * (np.pi / 2)) if curve == "power" else u).astype(np.float32)
    return g
