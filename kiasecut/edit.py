"""Edit operations on a project, with undo/redo.

Every operation works on clip ids, keeps clips on one track from overlapping and keeps
keyframes where they were on screen: keys are relative to the clip start, so trimming the
head or splitting shifts them by the amount cut. Video, audio and compound clips cannot
be trimmed past their source; images and texts can be stretched freely.
"""
import bisect
import copy
import hashlib
import json
import math
import os
import pickle
import random
import re
import time
import uuid
from contextlib import ExitStack, contextmanager, nullcontext

from . import vfxtree, assets, clipstore, lengths, camera, components, curves, expr, fonts, fx, layoutrun, lfo, mapping, masks, nodegraph, project, rack, racklinks, soundfx, soundmeter, textanim, textlayout, textnodes, textvars, transitions, upright, viz
from .i18n import N_, tr

MIN_US = 1_000_000 // 60          # a clip never gets shorter than one 60 fps frame
MERGE_S = 2.0
US = 1_000_000


class EditError(Exception):
    pass


class History:
    """Snapshot undo stack: the state of the project before each change (clipstore.State: clip by clip, a clip that did
    not change shared between the states - the whole project as JSON text for every step took 0.8 s and 65 MB of a
    project with 14 000 clips).
    The media library and the project info mirror the project folder, not the edit, so
    they are left out of the snapshots: undo never brings back or hides a file. Nor is
    the saved view (playhead, scroll, track heights): undo leaves the view alone, and the
    font map (which installed font stands in for a missing one: fonts.py), which belongs
    to the computer the project is opened on, not to the edit."""
    SIDE = ("library", "info", "view", "font_map")

    def __init__(self, proj, limit=200):
        self.proj = proj
        self.undo_stack, self.redo_stack = [], []
        self.limit = limit
        self.store = clipstore.Store(self.SIDE)
        self.version = 0                   # counts the changes made through here (an edit, an undo, a redo, a rewrite)
        self._now = None                   # (version, the project's state when it was last looked at): now()
        self.vouched = False               # set by the caller before do(): no clip was changed since the project was last looked at (see do)

    def do(self, label, fn, *args, merge=None, **kw):
        """Apply fn(proj, *args, **kw) as one undoable step. Repeated edits with the same
        merge key within MERGE_S seconds (spinning a value, typing) share one step; a key
        starting "drag:" names one drag, whose edits share a step however long it takes."""
        last = self.undo_stack[-1] if self.undo_stack else None
        held = isinstance(merge, str) and merge.startswith("drag:")
        joins = merge is not None and last is not None and last[2] == merge
        vouched, self.vouched = self.vouched, False
        if joins and held:
            before = self.now(known=True)              # (a drag's next tick: the state its last tick left, when it is known)
        else:
            # vouched (the window: nothing touched the project since it handed the preview its copy): the clips that are
            # the objects looked at then are not read again - only what is new, moved or not a clip
            before = self.snap(trust=vouched and self._now is not None and self._now[0] == self.version)
        self.version += 1
        TOUCHED.clear()
        ROOTS.append(self.proj)
        try:
            result = fn(self.proj, *args, **kw)
            project.sync_vfx(self.proj, TOUCHED)
            sync_beats(self.proj)
            transitions.settle(self.proj)      # (轉場: one whose two clips no longer meet goes with the edit that parted them)
            layoutrun.settle(self.proj)        # (自動排版: its layers stored where the layout has them)
        except Exception:
            self._restore(before)              # never leave a half-applied edit behind
            raise
        finally:
            ROOTS.pop()
        now = time.monotonic()
        if joins and (held or now - last[3] < MERGE_S):
            self.undo_stack[-1] = (label, last[1], merge, now)
        else:
            self.undo_stack.append((label, before, merge, now))
            del self.undo_stack[:-self.limit]
        self.redo_stack.clear()
        project.refresh_duration(self.proj)
        return result

    def before_and_now(self):
        """Asked by an edit that do() is running, at its end: the states before it and as it leaves the project."""
        return self._now[1], self.store.scan(self.proj)

    def set_limit(self, limit):
        """Keep at most limit undo steps from now on; the oldest ones beyond it go now."""
        self.limit = max(1, int(limit))
        del self.undo_stack[:-self.limit]

    def snap(self, trust=False):
        """The state of the project now (two of them compare equal when the project is the same in both). trust: see
        clipstore.Store.scan."""
        state = self.store.scan(self.proj, trust)
        self._now = (self.version, state)
        return state

    def now(self, known=False):
        """snap(); known: nothing but this history has changed the project since it was last looked at - the state kept
        then is given when no change was made here either (a drag's ticks, the preview's copy while a value is held)."""
        if known and self._now is not None and self._now[0] == self.version:
            return self._now[1]
        return self.snap()

    def private_copy(self, known=False, own=()):
        """A copy of the project for the renderer's thread: (the copy, linked; whether any of its clips is shared with the
        copy made before - those must not be written into). own: the ids of the clips the caller changes in the copy."""
        data = self.store.private(self.now(known), own)
        data.update(pickle.loads(pickle.dumps({k: self.proj[k] for k in self.SIDE if k in self.proj}, pickle.HIGHEST_PROTOCOL)))
        project.link(data)
        if self.store.fresh >= 2000:                     # (a new project's worth of clips was read: see clipstore.keep)
            self.store.fresh = 0
            clipstore.keep()
        return data

    def _restore(self, snapshot, reuse=False):
        """The project becomes snapshot. reuse: it has not changed since snap() (an undo, a redo): only the clips that
        differ are read."""
        if isinstance(snapshot, str):                    # (JSON text, as the history once kept)
            snapshot = self.store.state_of(json.loads(snapshot))
            reuse = False
        data = self.store.build(snapshot, reuse)
        keep = {k: self.proj[k] for k in self.SIDE if k in self.proj}
        self.proj.clear()
        self.proj.update(data)
        self.proj.update(keep)
        project.link(self.proj)
        self.version += 1
        self.store.live, self.store.blobs = {}, {}       # (the project's clips are no longer those of the last scan)
        self._now = (self.version, snapshot)             # (what the project is now)

    def texts(self):
        """Every stored snapshot as JSON text, each once."""
        states = [s for _l, s, *_rest in (*self.undo_stack, *self.redo_stack)]
        return [s if isinstance(s, str) else s.text() for s in {id(s): s for s in states}.values()]

    def rewrite(self, fn):
        """Apply fn(text) -> text to every stored snapshot, as JSON text (media files that were renamed)."""
        done = {}

        def new(state):
            if isinstance(state, str):
                return fn(state)
            if id(state) not in done:
                text = state.text()
                out = fn(text)
                done[id(state)] = (state, state if out == text else clipstore.Store(self.SIDE).state_of(json.loads(out)))
            return done[id(state)][1]
        self.undo_stack = [(l, new(s), *rest) for l, s, *rest in self.undo_stack]
        self.redo_stack = [(l, new(s)) for l, s in self.redo_stack]
        self.version += 1
        self._now = None

    def touch(self):
        """Something was written into the project that is no edit (nothing to undo): what is known of its state is out of date."""
        self.version += 1
        self._now = None

    def undo(self):
        if not self.undo_stack:
            return None
        label, snap, _, _ = self.undo_stack.pop()
        self.redo_stack.append((label, self.snap()))
        self._restore(snap, reuse=True)
        return label

    def redo(self):
        if not self.redo_stack:
            return None
        label, snap = self.redo_stack.pop()
        self.undo_stack.append((label, self.snap(), None, 0.0))
        self._restore(snap, reuse=True)
        return label


# -- lookup ---------------------------------------------------------------------------------------
def find(proj, clip_id):
    """(track, clip) for a clip id of the level - a group's clips included (their track is
    the group's)."""
    for t in project.all_tracks(proj["tracks"]):
        for c in t["clips"]:
            if c["id"] == clip_id:
                return t, c
    raise EditError(f"clip {clip_id} not found")


def find_all(proj, clip_ids):
    """[find of each clip id], in one pass over the level."""
    want, got = set(clip_ids), {}
    for t in project.all_tracks(proj["tracks"]):
        for c in t["clips"]:
            if c["id"] in want:
                got.setdefault(c["id"], (t, c))
    for cid in clip_ids:
        if cid not in got:
            raise EditError(f"clip {cid} not found")
    return [got[cid] for cid in clip_ids]


def track_by_id(proj, track_id):
    for t in project.all_tracks(proj["tracks"]):
        if t["id"] == track_id:
            return t
    raise EditError(f"track {track_id} not found")


def group_of(proj, track, inside=()):
    """The group clip whose track `track` is, or None (a track of the level itself). Of a group that is shown more than once, the one that
    is among inside (ids), else the first as _level_starts() goes: from the first clip on, down into each group at once."""
    def look(tracks):
        for t in tracks:
            for c in t["clips"]:
                if project.is_group(c):
                    if any(x is track for x in c["tracks"]):
                        yield c
                    yield from look(c["tracks"])
    first = None
    for g in look(proj["tracks"]):
        if not inside or g["id"] in inside:
            return g
        first = first or g
    return first


def _level_starts(tracks, off=0):
    """(clip, its start in the level's time) for every clip of the tracks, groups' included (a group's content time 0 is at
    its start less its source_start_us: the part of its compound it shows)."""
    for t in tracks:
        for c in t["clips"]:
            yield c, off + c["start_us"]
            if project.is_group(c) and "tracks" in c:
                yield from _level_starts(c["tracks"], off + c["start_us"] - c.get("source_start_us", 0))


def abs_start(proj, clip_id):
    """A clip's start in the level's time (a group's clips count from the group's start)."""
    for c, s in _level_starts(proj["tracks"]):
        if c["id"] == clip_id:
            return s
    raise EditError(f"clip {clip_id} not found")


def abs_starts(proj):
    """{clip id: abs_start} for every clip of the level, in one pass (for a selection of many:
    abs_start of each would walk the level once per clip)."""
    return {c["id"]: s for c, s in _level_starts(proj["tracks"])}


def _first_starts(proj):
    """abs_starts, with a clip of a group that is shown more than once (Ctrl+D: the same clip, by the same id) where it is in the first of
    them: that is the one find() and group_of() give, by which it is worked out what is done to its sound and picture."""
    out = {}
    for c, s in _level_starts(proj["tracks"]):
        out.setdefault(c["id"], s)
    return out


def new_clip_id(_proj=None):
    """Clip ids are unique across the whole project, compound clips included, because
    edits address clips by id from whichever level is open."""
    return "c" + uuid.uuid4().hex[:10]


def end(c):
    return c["start_us"] + c["duration_us"]


def free_range(track, start, end_, ignore=None):
    """(lo, hi) of the gap in track around [start, end_), ignoring clip `ignore`."""
    lo, hi = 0, float("inf")
    for c in track["clips"]:
        if c is ignore:
            continue
        if end(c) <= start:
            lo = max(lo, end(c))
        elif c["start_us"] >= end_:
            hi = min(hi, c["start_us"])
        else:
            return None                          # overlaps
    return lo, hi


def gaps(track, ignore=None):
    """Free (lo, hi) spans of a track from time 0, the last one open-ended."""
    out, cur = [], 0
    for c in sorted((c for c in track["clips"] if c is not ignore), key=lambda c: c["start_us"]):
        if c["start_us"] > cur:
            out.append((cur, c["start_us"]))
        cur = max(cur, end(c))
    out.append((cur, float("inf")))
    return out


def source_length(c):
    """How long the clip's source runs, or None when it can be stretched freely."""
    if c["type"] in ("video", "audio"):
        return (c.get("media") or {}).get("duration_us")
    if c["type"] in ("compound", "group") and c.get("compound") and not project.is_static(c):   # a static one is a picture
        return c["compound"].get("duration_us")
    return None


def _params(c):
    """Every keyframed parameter of a clip whose keys are in the clip's own time, for shifting them. (The camera a group or
    compound clip has of its own is read in the time of what is inside: its keys stay where they are.)"""
    inside = c["type"] in ("group", "compound")
    out = [v for g, _k, v in animated_slots(c) if not g.startswith("sfx:") and not (g == "camera" and inside)]
    for params in soundfx.param_dicts(c.get("sound_effects")):
        out += [v for v in params.values() if curves.is_animated(v)]
    return out


def shift_keys(c, d_us):
    """Move every keyframe by -d_us: the clip's start moved d_us later in its source."""
    for p in _params(c):
        for k in p["keys"]:
            k[0] -= d_us


def _sort(track):
    track["clips"].sort(key=lambda c: c["start_us"])


# -- operations -----------------------------------------------------------------------------------
def move(proj, clip_id, start_us, track_id=None):
    """Move a clip to start_us (and optionally another track of the same kind).
    Snaps into the nearest free gap if the spot is taken."""
    src, c = find(proj, clip_id)
    dst = track_by_id(proj, track_id) if track_id else src
    if dst is not src and project.locked(dst):
        raise EditError(tr("那條軌道已鎖定"))
    if (dst["kind"] == "audio") != (src["kind"] == "audio"):
        raise EditError("audio clips stay on audio tracks, pictures on picture tracks")
    dur = c["duration_us"]
    g = group_of(proj, dst)
    if (g is None) != (group_of(proj, src) is None) or (g is not None and g is not group_of(proj, src)):
        raise EditError(tr("片段只能在同一個群組裡的軌道之間移動"))
    limit = group_end(g) if g is not None else float("inf")      # a group's clips stay inside what it shows
    # land in the gap nearest to where it was dropped
    best = None
    for lo, hi in gaps(dst, ignore=c):
        hi = min(hi, limit)
        if hi - lo < dur:
            continue
        s = min(max(int(start_us), lo), hi - dur)
        if best is None or abs(s - start_us) < abs(best - start_us):
            best = s
    if best is None:
        raise EditError("no room there")
    start_us = best
    if dst is not src:
        src["clips"].remove(c)
        dst["clips"].append(c)
    c["start_us"] = start_us
    _sort(dst)
    return c


def _room(t, c):
    """free_range around clip c on track t - but a text clip's neighbours that are text too (subtitle lines) do not count:
    stretching it over them overwrites them (_overwrite)."""
    if c.get("type") != "text":
        return free_range(t, c["start_us"], end(c), ignore=c)
    view = {"clips": [k for k in t["clips"] if k is c or k.get("type") != "text"]}
    return free_range(view, c["start_us"], end(c), ignore=c)


def _overwrite(proj, t, c, lo, hi):
    """Text clip c now covers [lo, hi) of its track t: the other text clips there are cut back to it, and the ones inside it
    are removed (a subtitle line stretched over the next one takes its place)."""
    if c.get("type") != "text" or hi <= lo:
        return
    for k in list(t["clips"]):
        if k is c or k.get("type") != "text":
            continue
        a, b = k["start_us"], end(k)
        if b <= lo or a >= hi:
            continue
        if a < lo and b > hi:                                   # (c lies inside it: not what a trim of c's edge makes)
            continue
        if a >= lo and b <= hi or (a < lo and lo - a < MIN_US) or (b > hi and b - hi < MIN_US):
            delete(proj, k["id"])
        elif a < lo:                                            # its tail is under c
            k["duration_us"] = int(lo - a)
        else:                                                   # its head is under c
            d = int(hi - a)
            k["start_us"] = int(hi)
            k["duration_us"] = int(b - hi)
            k["source_start_us"] = max(0, round(k.get("source_start_us", 0) + d * project.speed(k)))
            shift_keys(k, d)


def _earliest(c, want):
    """The start nearest to `want` that clip c, which has a source, can have: its source begins there. (One with a 曲線變速 goes
    on past the curve's ends at the speed it has there, and may run backwards: also not past the source's end.)"""
    if not c.get("speed_curve"):
        return c["start_us"] - c.get("source_start_us", 0) / project.speed(c)
    return c["start_us"] + _curve_reach(c, min(0, want - c["start_us"]), c["duration_us"], start=True)


def _latest(c, want):
    """The end nearest to `want` that clip c with a source of a known length can have (see _earliest)."""
    if not c.get("speed_curve"):
        return c["start_us"] + (source_length(c) - c.get("source_start_us", 0)) / project.speed(c)
    return c["start_us"] + _curve_reach(c, 0, max(c["duration_us"], want - c["start_us"]), start=False)


def _curve_reach(c, t0, t1, start):
    """How far a clip with a 曲線變速 can go out: t0 (start) or t1 as asked for, or as near to it as its source lasts."""
    length = source_length(c)
    if not project.curve_reverses(c) and (start or length is not None):
        spare = c.get("source_start_us", 0) if start else length - project.source_window(c)[1]
        room = project.curve_room(c, spare, start)
        return max(t0, -room) if start else min(t1, c["duration_us"] + room)
    top = math.inf if length is None else length

    def fits(x):
        a, b = (x, t1) if start else (t0, x)
        low, extent, _win = project.curve_cut(c, a, b)
        return low >= -2 and low + extent * (b - a) <= top + 2      # (2 us: what rounding to whole ones makes)
    want, here = (t0, 0) if start else (t1, c["duration_us"])
    if fits(want):
        return want
    good, bad = here, want
    while abs(bad - good) > 1:
        mid = (good + bad) / 2
        good, bad = (mid, bad) if fits(mid) else (good, mid)
    return math.trunc(good)


def trim_start(proj, clip_id, new_start_us):
    """Move the clip's left edge, keeping its right edge and its content in place."""
    t, c = find(proj, clip_id)
    g = group_of(proj, t)
    if g is not None and new_start_us < g.get("source_start_us", 0) and free_range(t, c["start_us"], end(c), ignore=c)[0] == 0:
        # before what its group shows: the group grows to the left (as far as its own track lets it)
        if c["type"] in ("video", "audio", "compound", "group") and not project.is_static(c):
            new_start_us = max(new_start_us, _earliest(c, new_start_us))
        new_start_us += _grow_group_left(proj, g, new_start_us)
    e = end(c)
    rng = _room(t, c)
    lo = rng[0]
    if c["type"] in ("video", "audio", "compound", "group") and not project.is_static(c):
        lo = max(lo, _earliest(c, new_start_us))                 # not before the source
    if g is not None:
        lo = max(lo, g.get("source_start_us", 0))                # not before what its group shows
    hi = e - MIN_US
    new_start_us = int(min(max(new_start_us, lo), hi))
    d = new_start_us - c["start_us"]
    _overwrite(proj, t, c, new_start_us, c["start_us"])
    c["start_us"] = new_start_us
    if c.get("speed_curve"):
        project.recut_curve(c, d, c["duration_us"])
    else:
        c["duration_us"] = e - new_start_us
        c["source_start_us"] = max(0, round(c.get("source_start_us", 0) + d * project.speed(c)))
    shift_keys(c, d)
    return c


def trim_end(proj, clip_id, new_end_us):
    """Move the clip's right edge."""
    t, c = find(proj, clip_id)
    rng = _room(t, c)
    hi = rng[1]
    src_len = source_length(c)
    if src_len is not None and project.frozen(c) is None:      # (a frozen clip can be any length)
        hi = min(hi, _latest(c, new_end_us))
    g = group_of(proj, t)
    if g is not None:                                            # past what its group shows: the group grows
        _grow_group(proj, g, min(new_end_us, hi))
        hi = min(hi, group_end(g))                               # (not out of it)
    lo = c["start_us"] + MIN_US
    new_end_us = int(max(min(new_end_us, hi), lo))
    _overwrite(proj, t, c, end(c), new_end_us)
    if c.get("speed_curve"):
        project.recut_curve(c, 0, new_end_us - c["start_us"])
    else:
        c["duration_us"] = new_end_us - c["start_us"]
    return c


def _grow_group_left(level, g, content_start):
    """Group g shows its content from content_start (content time) on - as far left as its own track lets it grow. Before
    its content's start the content moves on to make room (every clip of the level showing it shows it as before). Returns
    how far the content moved (to add to times in it)."""
    ss = g.get("source_start_us", 0)
    if content_start >= ss:
        return 0
    t = find(level, g["id"])[0]
    room = free_range(t, g["start_us"], end(g), ignore=g)
    d = int(min(ss - content_start, g["start_us"] - (room[0] if room else g["start_us"])))
    if d <= 0:
        return 0
    more = max(0, d - ss)
    if more:
        for ct in g["tracks"]:
            for k in ct["clips"]:
                k["start_us"] += more
        comp = g.get("compound")
        if comp is not None:
            comp["duration_us"] = (comp.get("duration_us") or 0) + more
        for u in project.walk_clips(level["tracks"]):
            if u is not g and u.get("compound_id") and u.get("compound_id") == g.get("compound_id"):
                u["source_start_us"] = u.get("source_start_us", 0) + more
        ss += more
    g["start_us"] -= d
    g["duration_us"] += d
    g["source_start_us"] = ss - d
    shift_keys(g, -d)
    return more


def group_end(g):
    """The content time where what group g shows ends (its clips stay before it)."""
    return g.get("source_start_us", 0) + g["duration_us"]


def _grow_group(level, g, content_end):
    """Group g shows its content up to content_end (content time) at least: its compound lasts that long, and g grows to
    show it - as far as its own track lets it (group_end tells how far it got)."""
    comp = g.get("compound")
    if comp is not None and content_end > (comp.get("duration_us") or 0):
        comp["duration_us"] = int(content_end)
    if content_end > group_end(g):
        trim_end(level, g["id"], g["start_us"] + content_end - g.get("source_start_us", 0))


def trim_many(proj, clip_ids, edge, delta_us):
    """Move the "start" or "end" edge of every clip in clip_ids by delta_us (each as far as it can go)."""
    for cid in clip_ids:
        c = find(proj, cid)[1]
        if edge == "start":
            trim_start(proj, cid, c["start_us"] + delta_us)
        else:
            trim_end(proj, cid, end(c) + delta_us)


def split(proj, clip_id, at_us):
    """Cut a clip in two at at_us (timeline time); returns the new right-hand clip. Both halves of a compound clip - a
    group's too - show the same shared content, each its part of it."""
    t, c = find(proj, clip_id)
    at_us -= abs_start(proj, clip_id) - c["start_us"]            # (a group's clip: in its group's time)
    if not (c["start_us"] + MIN_US <= at_us <= end(c) - MIN_US):
        raise EditError("the playhead is not inside the clip")
    at_us = int(at_us)
    d = at_us - c["start_us"]
    right = copy.deepcopy(project.unlinked(c))
    if "compound_id" in c and "compound" in c:
        project.link_clip({c["compound_id"]: c["compound"]}, right)      # both halves show the same shared compound
        if "variant_comps" in c:                                        # (and pick from the same variants: its @variant keys)
            right["variant_comps"] = c["variant_comps"]
    right["id"] = new_clip_id(proj)
    right.pop(transitions.KEY, None)          # (轉場: the one coming in stays on the left half)
    right["start_us"] = at_us
    if c.get("speed_curve"):                  # (each half plays its part of the curve)
        project.recut_curve(right, d, c["duration_us"])
        project.recut_curve(c, 0, d)
    else:
        right["duration_us"] = end(c) - at_us
        right["source_start_us"] = round(c.get("source_start_us", 0) + d * project.speed(c))
        c["duration_us"] = d
    shift_keys(right, d)
    if right.get("fade_in_us"):               # fades belong to the outer ends
        right["fade_in_us"] = 0
    if c.get("fade_out_us"):
        c["fade_out_us"] = 0
    t["clips"].append(right)
    _sort(t)
    return right


def _reid(c):
    """New ids for a copied group's clips and tracks (at every depth) - one that still holds them (not a compound's)."""
    if project.is_group(c) and "compound_id" not in c and "tracks" in c:
        for t in c["tracks"]:
            t["id"] = "g" + uuid.uuid4().hex[:8]
            for k in t["clips"]:
                k["id"] = new_clip_id()
                _reid(k)


def _canvas(level):
    return level.get("width") or 1920, level.get("height") or 1080


def set_parent(level, clip_id, parent_id, at_us=0, names=None):
    """父子綁定 (parenting.py): bind the clip to another of its level (None: to nothing) so that at its clip time at_us it stays
    where it is."""
    from . import parenting
    _t, c = find(level, clip_id)
    T = c["start_us"] + int(min(max(at_us, 0), c["duration_us"]))
    try:
        parenting.bind(level["tracks"], clip_id, parent_id, T, *_canvas(level), names)
    except ValueError as exc:
        raise EditError(str(exc)) from None
    return c


def _release(level, clip_ids):
    """The clips bound to any of clip_ids, about to be deleted, stay where they are."""
    from . import parenting
    parenting.release(level["tracks"], clip_ids, *_canvas(level))


def _sever(level, clip_ids):
    """Bindings between clip_ids, about to go to another level, and the clips staying are undone."""
    from . import parenting
    parenting.sever(level["tracks"], clip_ids, *_canvas(level))


def delete(proj, clip_id):
    delete_many(proj, [clip_id])


def delete_many(proj, clip_ids, kept=False):
    """kept: they are on the clipboard (剪下) - a group keeps the settings that were moved into it (_given_back)."""
    clip_ids = list(dict.fromkeys(clip_ids))
    _release(proj, clip_ids)
    with nullcontext() if kept else _given_back(proj):
        for cid in clip_ids:
            t, c = find(proj, cid)
            _release(proj, [cid])
            t["clips"].remove(c)


def ripple_delete(proj, clip_ids, kept=False):
    """波紋刪除: delete the clips and close the gaps they leave - each later clip of their
    tracks moves left by the time the deleted clips before it covered. kept: as delete_many's."""
    cut = {}                                             # id(track) -> (track, [(start, end)])
    clip_ids = list(dict.fromkeys(clip_ids))
    _release(proj, clip_ids)
    with nullcontext() if kept else _given_back(proj):
        for cid in clip_ids:
            t, c = find(proj, cid)
            cut.setdefault(id(t), (t, []))[1].append((c["start_us"], end(c)))
            t["clips"].remove(c)
        for t, spans in cut.values():
            for c in t["clips"]:
                c["start_us"] -= sum(e - s for s, e in spans if e <= c["start_us"])


def trim_to(proj, clip_ids, at_us, side, ripple=False):
    """向左裁剪 / 向右裁剪: what is before (side "start") or after ("end") at_us (the level's
    time) is cut off each clip at_us is inside; the others stay. ripple (Q / W): the time
    cut goes too - the clip and the later clips of its track close up, as 波紋刪除 does. Returns
    the clips trimmed."""
    done, cut = [], {}                                   # id(track) -> (track, [(start, end) of the time cut])
    for cid in clip_ids:
        t, c = find(proj, cid)
        at = at_us - (abs_start(proj, cid) - c["start_us"])         # (a group's clip: in its group's time)
        if c["start_us"] + MIN_US <= at <= end(c) - MIN_US:
            span = (c["start_us"], int(at)) if side == "start" else (int(at), end(c))
            (trim_start if side == "start" else trim_end)(proj, cid, at)
            done.append(c)
            cut.setdefault(id(t), (t, []))[1].append(span)
    if not done:
        raise EditError(tr("播放頭下沒有片段"))
    if ripple:
        for t, spans in cut.values():
            for c in t["clips"]:
                c["start_us"] -= sum(e - s for s, e in spans if e <= c["start_us"])
            _sort(t)
    return done


def display_groups(proj):
    """(pictures, sound) tracks as the timeline lists them, top row first."""
    visual = [t for t in proj["tracks"] if t["kind"] != "audio"]
    return list(reversed(visual)), [t for t in proj["tracks"] if t["kind"] == "audio"]


def move_many(proj, clip_ids, d_us, d_rows=0):
    """Shift several clips by d_us in time and d_rows rows down the screen (negative: up). Every
    clip keeps its row distance to the others and stays among pictures / among sound. Where a
    clip would land on one that is not moving, the clips going to that track go onto a new track
    next to it instead (pictures: above it, sound: below it), at the time they were dropped.
    Refuses (changing nothing) outside the tracks; never moves anything before 0."""
    ids = set(clip_ids)
    moving = find_all(proj, clip_ids)
    if not moving:
        return []
    d_us = int(max(d_us, -min(c["start_us"] for _, c in moving)))
    pictures, sound = display_groups(proj)
    plan = []                                         # (clip, from track, to track)
    for t, c in moving:
        group = sound if t["kind"] == "audio" else pictures
        j = next((i for i, x in enumerate(group) if x is t), None)
        if j is None:
            raise EditError(tr("群組裡的片段只能在群組的軌道之間移動"))
        j += int(d_rows)
        if not 0 <= j < len(group):
            raise EditError("no track there")
        plan.append((c, t, group[j]))
    taken = {id(dst) for c, _, dst in plan
             if any(o["id"] not in ids and o["start_us"] < end(c) + d_us and end(o) > c["start_us"] + d_us for o in dst["clips"])}
    if taken:
        if project.is_group(proj):
            raise EditError("no room there")
        made = {}
        for i, (c, src, dst) in enumerate(plan):
            if id(dst) in taken:
                if id(dst) not in made:
                    made[id(dst)] = _track_next_to(proj, dst)
                plan[i] = (c, src, made[id(dst)])
    for c, src, dst in plan:
        c["start_us"] += d_us
        if dst is not src:
            src["clips"].remove(c)
            dst["clips"].append(c)
    for t in {id(t): t for _, src, dst in plan for t in (src, dst)}.values():
        _sort(t)
    return [c for _, c in moving]


def shuffle_clips(proj, clip_ids, rng=random):
    """Alt+R: the clips in a random order, on each track - one run of clips next to each other
    (no other clip between them) at a time: they take the run's places one after another, the
    gaps between them kept, so the run spans what it did. Never the same order again (when
    there are two or more). Returns the clips."""
    ids = set(clip_ids)
    for t in project.all_tracks(proj["tracks"]):
        runs, run = [], []
        for c in sorted(t["clips"], key=lambda c: c["start_us"]):
            if c["id"] in ids:
                run.append(c)
            elif run:
                runs.append(run)
                run = []
        runs.append(run)
        for run in runs:
            if len(run) < 2:
                continue
            gaps_ = [b["start_us"] - end(a) for a, b in zip(run, run[1:])] + [0]
            order = list(run)
            while order == run:
                rng.shuffle(order)
            at = run[0]["start_us"]
            for c, gap in zip(order, gaps_):
                c["start_us"] = at
                at += c["duration_us"] + gap
        _sort(t)
    return [find(proj, cid)[1] for cid in clip_ids]


def stack_sets(proj, clip_ids):
    """The tracks clips are on, by the set they move among (a level's or a group's pictures,
    or its sound tracks), each set's tracks bottom first: [(tracks, clips by track)]."""
    picked = [find(proj, cid) for cid in dict.fromkeys(clip_ids)]
    ids = {c["id"] for _, c in picked}
    out = {}
    for t, _c in picked:
        holder = group_of(proj, t)
        key = (id(holder), t["kind"] == "audio")
        if key not in out:
            tracks = holder["tracks"] if holder is not None else proj["tracks"]
            out[key] = [x for x in tracks if (x["kind"] == "audio") == key[1]
                        and any(c["id"] in ids for c in x["clips"])]
    return [(used, [[c for c in t["clips"] if c["id"] in ids] for t in used]) for used in out.values()]


def can_reverse_rows(proj, clip_ids):
    """Whether 反轉排序 has something to turn round: clips on two or more tracks of one set."""
    return any(len(used) > 1 for used, _ in stack_sets(proj, clip_ids))


def reverse_rows(proj, clip_ids):
    """反轉排序: clips selected one above another the other way up - the clips of the top track
    of those they are on go to the bottom one, the second to the second from the bottom and
    so on (pictures and sound each among their own; in a group, among its tracks), each at
    its own time. Refuses (changing nothing) when one would land on a clip that stays. Returns
    the clips."""
    plan = []                                            # (clip, from track, to track)
    for used, moving in stack_sets(proj, clip_ids):
        for i, (t, clips) in enumerate(zip(used, moving)):
            plan += [(c, t, used[-1 - i]) for c in clips]
    if not any(src is not dst for _, src, dst in plan):
        raise EditError(tr("選取的片段要在兩條以上的軌道上"))
    going = {c["id"] for c, src, dst in plan if src is not dst}
    for c, src, dst in plan:
        if src is not dst and any(o["id"] not in going and o["start_us"] < end(c) and end(o) > c["start_us"]
                                  for o in dst["clips"]):
            raise EditError(tr("「{v}」上沒有位置").format(v=dst.get('name') or tr('軌道')))
    for c, src, dst in plan:
        if src is not dst:
            src["clips"].remove(c)
    for c, src, dst in plan:
        if src is not dst:
            dst["clips"].append(c)
    for _, src, dst in plan:
        _sort(src)
        _sort(dst)
    return [c for c, _, _ in plan]


def copy_clips(level, clip_ids, root=None):
    """What paste_clips needs to make copies of these clips (any selection of one level). Self-contained: it keeps a copy of
    every compound the clips show (a group's content, the groups inside it ...), so that what was copied can still be pasted
    when that content is gone from the project (the group ungrouped, deleted, undone) or was changed since. "from": the project
    itself and which of its levels they are on (root: that project, outside of an edit) - when that is known, and not of a
    KiaseDesign document (its groups do not say where their clips came from: make_group). "vfx_nodes", "vfx_of": the VFX Nodes they
    use and the project those are of (vfxtree.Bringer)."""
    items, compounds, live = [], {}, {}
    for cid in clip_ids:
        t, c = find(level, cid)
        items.append({"track": t["id"], "kind": t["kind"], "compound": c.get("compound"),
                      "clip": copy.deepcopy(project.unlinked(c))})
        _keep_compounds(c, compounds, live)
    if not items:
        raise EditError("nothing is selected")
    items.sort(key=lambda i: i["clip"]["start_us"])
    root = root or _root(level)
    kid = _container_id(root, level) if "compounds" in root and "pages" not in root else None
    nodes = vfxtree.used(root, [i["clip"] for i in items], compounds.values())
    return {"anchor_us": items[0]["clip"]["start_us"], "items": items, "compounds": compounds, "live": live,
            **({"vfx_nodes": nodes, "vfx_of": root} if nodes else {}),
            **({"from": (root, kid)} if kid is not None else {})}


def _stored(comp):
    """A compound as it is stored (its clips' links to compounds left out), a copy of its own."""
    return json.loads(json.dumps(dict(comp, tracks=project._tracks_out(comp["tracks"])), ensure_ascii=False))


def _keep_compounds(c, compounds, live):
    """{id: stored copy} and {id: the compound itself} of the compounds clip c shows, at any depth (copy_clips)."""
    kid, comp = project.ref_of(c), c.get("compound")
    if not kid or comp is None or kid in compounds:
        return
    compounds[kid], live[kid] = _stored(comp), comp
    for t in project.all_tracks(comp["tracks"], inline=False):
        for k in t["clips"]:
            _keep_compounds(k, compounds, live)


def _same_compound(now, kept):
    """Whether compound `now` is the one copied as `kept`, changed since or not: it still has a clip of it (or both are
    empty). A freed id goes to the next compound made, whose clips are others."""
    ids = lambda comp: {c["id"] for t in comp.get("tracks", ()) for c in t.get("clips", ())}     # noqa: E731
    a, b = ids(now), ids(kept)
    return bool(a & b) or not (a or b)


def _shown(root, clips, but=()):
    """{the id of each compound these clips show, at any depth: [the ids of the ones that show it, None for one of the clips]}. but: not
    what is shown by these."""
    out, todo, skip = {}, [(None, c) for c in clips], {id(c) for c in but}
    while todo:
        by, c = todo.pop()
        kid = project.ref_of(c)
        if kid not in root["compounds"] or id(c) in skip:
            continue
        if kid not in out:
            out[kid] = []
            todo += [(kid, k) for t in project.all_tracks(root["compounds"][kid]["tracks"], inline=False) for k in t["clips"]]
        out[kid].append(by)
    return out


def _shown_by_others(root, new, levels):
    """The ids of the compounds that are shown on these levels (timelines, compounds: what holds their tracks), at any depth, without the
    clips `new`."""
    return set(_shown(root, [c for lvl in levels for t in project.all_tracks(lvl["tracks"], inline=False) for c in t["clips"]], new))


def _settle_homes(root, new, others, was, elsewhere):
    """Where the tracks in the pasted groups `new` came from ("home": make_group). A track of a group round theirs that was copied along has
    another id now (was: {id: the one it had}), and they say that one. elsewhere: they are on another level than they were copied from, and
    came from none of its tracks, whatever the ids of those are. others: contents other clips show too, which stay as they are."""
    comps, shown = root["compounds"], _shown(root, new)

    def within(home, around):
        seen = set()
        for kid in around:                               # (from the innermost out: it grows)
            if kid is not None and kid not in seen:
                seen.add(kid)
                for t in comps[kid]["tracks"]:
                    if home in (t["id"], was.get(t["id"])):
                        return t["id"]
                around += shown[kid]
        return None
    for kid, by in shown.items():
        for t in comps[kid]["tracks"] if kid not in others else ():
            if "home" in t:
                home = within(t["home"], list(by))
                if home is not None:
                    t["home"] = home
                elif elsewhere:
                    t.pop("home")


def _pasted_compound(root, payload, kid, made, was, nodes):
    """The id of the compound a pasted copy shows where the copied clip showed kid: kid itself while the project has that
    compound (the copy shares the original's content as it is now; whether it had changed since the copy used to depend
    on an undo in between); gone, or its id now another compound's - the copy kept by copy_clips, as a compound of its
    own (new ids for its clips and tracks, and the same for the compounds it shows in turn). made: {kid: id} of this paste; was:
    {new id: old one} of the clips and tracks of such copies; nodes: the payload's VFX Nodes (vfxtree.Bringer)."""
    if kid in made:
        return made[kid]
    comps = root.setdefault("compounds", {})
    kept = (payload.get("compounds") or {}).get(kid)
    now = comps.get(kid)
    if now is not None and (kept is None or now is (payload.get("live") or {}).get(kid) or _same_compound(now, kept)):
        made[kid] = kid                 # (still in the project: shared as it is now, changed since or not - as ever)
        return kid
    if kept is None:
        raise EditError(tr("複製的內容已經不在專案裡了"))
    comp = copy.deepcopy(kept)
    renamed = {}
    for t in comp["tracks"]:
        renamed[t["id"]] = t["id"] = "g" + uuid.uuid4().hex[:8]
        for k in t["clips"]:
            renamed[k["id"]] = k["id"] = new_clip_id()
            _reid(k)
    nodes.tracks(comp["tracks"])
    _repoint(comp["tracks"], renamed)
    was.update((new, old) for old, new in renamed.items())
    made[kid] = new = project.new_compound_id(root)
    comps[new] = comp
    for t in project.all_tracks(comp["tracks"], inline=False):
        for k in t["clips"]:
            if project.ref_of(k):
                k["compound_id"] = _pasted_compound(root, payload, k["compound_id"], made, was, nodes)
    return new


def paste_clips(root, level, payload, at_us, own=False):
    """Put copies of copy_clips' clips into `level` with the earliest one at at_us, keeping
    their spacing. Each goes back to its own track if it fits there, else to another track
    of its kind with room, else to a new track. A copied group shows the same content as the
    original (關聯) while the project still has it, else a copy of what was copied (_pasted_compound);
    own (a copy in the static compound editor): content of its own. Returns the new clips."""
    at_us, anchor = max(0, int(at_us)), payload["anchor_us"]
    inside = _container_id(root, level)                  # (None: a group of the level they are on, duplicate_moved)
    source = payload.get("from")
    elsewhere = source is not None and inside is not None and not (source[0] is root and source[1] == inside)
    new, shown, was = [], {}, {}
    nodes = vfxtree.Bringer(root, payload.get("vfx_nodes"), payload.get("vfx_of") is root)
    for item in payload["items"]:
        c = copy.deepcopy(item["clip"])
        nodes.tracks([{"clips": [c]}])
        if project.ref_of(c):
            c["compound_id"] = _pasted_compound(root, payload, c["compound_id"], shown, was, nodes)
        ref = project.ref_of(c)
        if ref and inside is not None and project.contains(root, ref, inside):
            raise EditError("a timeline or compound cannot show itself")
        c["id"] = new_clip_id()
        _reid(c)                                        # (a group's clips get ids of their own)
        c["start_us"] = at_us + c["start_us"] - anchor
        s, e = c["start_us"], c["start_us"] + c["duration_us"]
        kind = item["kind"]
        orig = next((t for t in level["tracks"] if t["id"] == item["track"] and t["kind"] == kind), None)
        tracks = ([orig] if orig else []) + [t for t in level["tracks"] if t["kind"] == kind and t is not orig]
        track = next((t for t in tracks if free_range(t, s, e) is not None), None)
        if track is None:
            track = add_track(level, kind, near_id=item["track"])
        track["clips"].append(c)
        _sort(track)
        new.append(c)
    made = {item["clip"]["id"]: c["id"] for item, c in zip(payload["items"], new)}
    here = {k["id"] for t in level["tracks"] for k in t["clips"]}
    for c in new:                                        # (父子綁定: copies of both stay bound to each other)
        up = c.get("parent")
        if up in made:
            c["parent"] = made[up]
        elif up is not None and up not in here:
            c.pop("parent")
    project.link(root)
    lent = any("home" in t for kid in _shown(root, new) for t in root["compounds"][kid]["tracks"])
    others = set()
    if lent:                                             # (in a compound of its own it may be put on a timeline yet: that one has it too)
        others = _shown_by_others(root, new, [comp for comp in root["compounds"].values() if comp.get("canvas") != "parent"])
        _settle_homes(root, new, others, was, elsewhere)
        there = _shown_by_others(root, new, [level, *(tl for _, tl in project.timelines(root))])     # (as _given_back sees it)
        for item, c in zip(payload["items"], new):
            _take_back(level, c, item["clip"]["id"], was, there)
    if own:
        for c in new:
            if project.is_group(c) and c.get("compound_id"):
                _own_group(root, c)
        project.link(root)
        if lent and elsewhere:                           # (the copies of what others show, too)
            _settle_homes(root, new, others, {}, True)
    upright.look_over(root, new)
    return new


def duplicate_clips(root, level, clip_ids, own=False):
    """Copies of the clips right after the last of them (on the same tracks when free). own: see paste_clips."""
    payload = copy_clips(level, clip_ids, root)
    return paste_clips(root, level, payload,
                       max(i["clip"]["start_us"] + i["clip"]["duration_us"] for i in payload["items"]), own)


def duplicate_moved(root, level, clip_ids, d_us=0, d_rows=0, moves=None, t_of=None, own=False):
    """Alt+drag: copies of the clips, the originals staying where they are. On the timeline
    the copies go d_us later and d_rows rows down (negative: up) - onto that row when it is
    of their kind and free there, else wherever paste_clips finds room. On the preview
    (d_us 0) each copy goes just above its original (the free row above, else a new one) and
    gets moves[original id] ({x, y}) at clip time t_of(original id). own: see paste_clips.
    Returns the new clips."""
    payload = copy_clips(level, clip_ids, root)
    held = {}                                            # a group's clips are copied inside it, among its tracks
    for item in payload["items"]:
        g = group_of(level, track_by_id(level, item["track"]))
        held.setdefault(id(g), (level if g is None else g, []))[1].append(item)
    made = {}
    for holder, items in held.values():
        pictures, sound = display_groups(holder)
        for item in items:
            c = item["clip"]
            src = track_by_id(holder, item["track"])
            group = sound if src["kind"] == "audio" else pictures
            i = next(j for j, x in enumerate(group) if x is src)
            s, e = c["start_us"] + d_us, end(c) + d_us
            if d_us == 0 and not d_rows:                 # in place: on top of the original
                above = group[i - 1] if i > 0 and src["kind"] != "audio" else None
                if above is None or above["kind"] != src["kind"] or free_range(above, s, e) is None:
                    above = add_track(holder, src["kind"], near_id=src["id"])
                    pictures, sound = display_groups(holder)
                item["track"] = above["id"]
            elif 0 <= i + int(d_rows) < len(group):
                dst = group[i + int(d_rows)]
                if dst["kind"] == src["kind"]:
                    item["track"] = dst["id"]
        anchor = items[0]["clip"]["start_us"]            # (the items are in the order of their starts)
        at = max(0, anchor + int(d_us))
        if holder is not level:                          # the group grows to hold them, as far as it can
            last = max(end(item["clip"]) for item in items) + at - anchor
            if last > group_end(holder):
                _grow_group(level, holder, last)
            if last > group_end(holder):
                raise EditError(tr("群組後面沒有空間放這些片段"))
        copies = paste_clips(root, holder, dict(payload, anchor_us=anchor, items=items), at, own)
        made.update((id(item), c) for item, c in zip(items, copies))
    new = [made[id(item)] for item in payload["items"]]
    from . import parenting
    by = {c["id"]: c for c in new}
    pairs = sorted(zip(payload["items"], new), key=lambda p: len(parenting.chain(p[1], by)))     # (parents first)
    for item, c in pairs:
        old = item["clip"]["id"]
        vals = (moves or {}).get(old) or {}
        t = t_of(old) if t_of else None
        if vals and c.get("parent"):                     # (moved to where it was dragged: its own numbers are its parent's space)
            vals = parenting.to_local(level["tracks"], c["id"], t or 0, vals, *_canvas(level))
        for key, v in vals.items():
            set_param(level, c["id"], "transform", key, v, t)
    return new


def add_text(proj, at_us, content=None, duration_us=None, track_id=None, style=None):
    """New text clip at at_us on track_id when that is a picture track with room, else on the topmost picture track with room
    (not a locked one, nor one holding only filters), else a new top picture track. style: fields of its text that replace the
    defaults (textpresets.py)."""
    if content is None:
        content = tr("輸入文字")
    clip = {
        "id": new_clip_id(proj), "type": "text", "name": content[:20],
        "start_us": int(at_us), "duration_us": int(duration_us or lengths.text_us()), "source_start_us": 0,
        "text": {"content": content, "font_path": project.DEFAULT_FONT, "size": 7.95,
                 "color": [1.0, 1.0, 1.0], "fill": True, "stroke_on": False,
                 "stroke_color": [0.0, 0.0, 0.0], "stroke": 2.0, "stroke_align": "inside",
                 "letter_spacing": 0.0, "line_spacing": 0.02, "italic_deg": 0, **copy.deepcopy(style or {})},
        "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0},
    }
    asked = [t for t in proj["tracks"] if t["id"] == track_id and t["kind"] != "audio"]
    tops = [t for t in reversed(proj["tracks"]) if t["kind"] != "audio" and not project.locked(t)
            and not (t["clips"] and all(k["type"] == "filter" for k in t["clips"]))]     # (not onto a track of filters only)
    for t in asked + tops:
        if free_range(t, clip["start_us"], end(clip)) is not None:
            rng = free_range(t, clip["start_us"], end(clip))
            if rng[1] - clip["start_us"] >= MIN_US:
                clip["duration_us"] = min(clip["duration_us"], rng[1] - clip["start_us"])
                t["clips"].append(clip)
                _sort(t)
                return clip
    n = sum(1 for t in proj["tracks"] if t["kind"] != "audio") + 1
    track = {"id": new_track_id(proj), "kind": "video", "name": f"video {n}", "clips": [clip]}
    audio_at = next((i for i, t in enumerate(proj["tracks"]) if t["kind"] == "audio"), len(proj["tracks"]))
    proj["tracks"].insert(audio_at, track)       # topmost picture layer, below the audio rows
    return clip


SUBTITLE_STYLE = {"size": 5.0, "stroke_on": True, "stroke": 3.0, "stroke_color": [0.0, 0.0, 0.0], "align": "center"}
SUBTITLE_Y = -0.38                              # (canvas fractions, y is up: near the bottom)


def add_subtitles(proj, items, track_id=None):
    """自動字幕's result: one text clip for each (start_us, end_us, words[, times of its characters]) of items, all on one
    picture track - track_id's when that is a free picture track, else a new one on top. Returns the clips."""
    from . import subtitles
    if not items:
        raise EditError(tr("沒有辨識到任何話"))
    track = None
    if track_id is not None:
        track = track_by_id(proj, track_id)
        if track["kind"] == "audio" or project.locked(track):
            raise EditError(tr("字幕要放在沒有鎖定的畫面軌道上"))
    else:
        track = add_track(proj, "video")
        track["name"] = tr("字幕")
    clips = []
    for a, b, words, *more in items:
        if free_range(track, int(a), int(b)) is None:
            continue                                # (taken by something else: that line is left out)
        if b - a < MIN_US:
            continue
        c = add_text(proj, a, words, b - a, track["id"], SUBTITLE_STYLE)
        c["transform"]["y"] = SUBTITLE_Y
        if c["duration_us"] == b - a and c["text"]["content"] == words:
            tms = more[0] if more and more[0] and len(more[0]) == len(words) else subtitles.spread(words, int(a), int(b))
            subtitles.store(c, [[min(max(x, a), b), min(max(y, a), b)] for x, y in tms])
        clips.append(c)
    if not clips:
        raise EditError(tr("那條軌道上沒有空位"))
    return clips


def new_track_id(proj):
    """An id for a new track of the level: none of its tracks has it, and it is not that of a deleted one that is still spoken of (that a
    track in a group came from, or its group stood on: make_group, _off_its_track; that a track or bus sends into; or in _noted()) - it is not that one."""
    ids = {t["id"] for t in proj["tracks"]}
    n, root = len(ids), _root(proj)
    if "pages" not in root:                              # (a KiaseDesign document has none of these)
        from . import soundedit
        for tracks in (proj["tracks"], *(comp["tracks"] for comp in (root.get("compounds") or {}).values())):
            for t in tracks:
                if "home" in t:
                    ids.add(t["home"])
                if "stood" in t:
                    ids.add(t["stood"]["on"])
        ids.update(r.get("to") for x in soundedit.channels(proj).values() for r in soundfx.routes_of(x))
        ids.update(_noted(proj).get("given_back", ()))
    while f"t{n}" in ids:
        n += 1
    return f"t{n}"


TEXT_FIELDS = ("content", "font_path", "size", "color", "fill", "stroke_on", "stroke_color", "stroke",
               "stroke_align", "letter_spacing", "line_spacing", "italic_deg", "italic_each", "align", "valign", "box_w", "box_h") \
    + tuple(textlayout.DECOR) + tuple(textlayout.PATH)
TEXT_ALIGNS = ("left", "center", "right", "justify")      # 對齊 (justify: 齊頭尾)
TEXT_VALIGNS = ("top", "middle", "bottom")               # 垂直對齊 in a 文字框
TEXT_STROKE_ALIGNS = ("inside", "center", "outside")
TEXT_DASH_CHOICES = {"stroke_dash": ("solid", "dash", "dot", "dashdot"), "stroke_cap": ("round", "butt"), "stroke_join": textlayout.JOINS, "text_case": textlayout.CASES, "script": textlayout.SCRIPTS,
                     **{f"{pre}_type": ("solid", "gradient") for pre in ("fill", "stroke")}, **{f"{pre}_gtype": ("linear", "radial", "angular", "diamond") for pre in ("fill", "stroke")},
                     **textanim.CHOICE_KEYS}
TEXT_BOX_MODES = ("auto", "auto_h", "fixed")             # 自動寬度 / 自動高度 / 固定大小 (Lunacy's)
TRANSFORM_FIELDS = ("x", "y", "lay_x", "lay_y", "scale", "scale_y", "rotation", "opacity", "pivot_x", "pivot_y",
                    "anchor_x", "anchor_y", "path_progress", "path_shift", "z", "rot_x", "rot_y") + project.CORNERS   # (pivot: 中心點, anchor: 錨點; 圓角)


SHADOW_FIELDS = ("shadow_on", "shadow_color", "shadow_opacity", "shadow_x", "shadow_y", "shadow_blur", "shadow_spread")   # a clip's 陰影 (project.shadow_effect)
SHADOW_BLUR = 3.0                        # a clip's 陰影 is as soft as its words' with this times the 模糊 (the one's reach, the other's sigma)
SHADOW_DEFAULTS = {"shadow_on": False, "shadow_color": [0.0, 0.0, 0.0, 1.0], "shadow_opacity": 0.5, "shadow_x": 6.0,
                   "shadow_y": 6.0, "shadow_blur": 8.0, "shadow_spread": 0.0}


def _over_time(parts, fn):
    """fn(values of parts) as a parameter: a number, or - when some of parts (numbers or keyframed ones) have keys - keyframes at all
    their times. One that alone has keys and is only multiplied keeps its easing (fn is then linear in it)."""
    keyed = [p for p in parts if curves.is_animated(p)]
    if not keyed:
        return fn(*parts)
    at = lambda t: fn(*(curves.value(p, t) for p in parts))
    one = keyed[0] if len(keyed) == 1 else None
    if one is not None and all(isinstance(k[1], (int, float)) for k in one["keys"]) and isinstance(at(0), (int, float)):
        i = next(i for i, p in enumerate(parts) if p is one)
        with_ = lambda v: fn(*(v if j == i else p for j, p in enumerate(parts)))
        zero, k = with_(0.0), with_(1.0) - with_(0.0)
        if abs(k) < 1e-9:                                 # (it has no part in this one)
            return zero
        return dict(one, keys=[[q[0], zero + k * q[1], q[2], k * q[3], q[4], k * q[5]] for q in one["keys"]])
    times = sorted({k[0] for p in keyed for k in p["keys"]})
    return {"keys": [[t, at(t), 0.0, 0.0, 0.0, 0.0] for t in times]}


def set_shadow_kind(proj, clip_id, kind, t=0):
    """陰影 of a text clip: "text" (只有字) or "clip" (整個片段, its background too: project.shadow_kind). The one it has becomes the other, its
    colour, place, softness and keyframes carried over so that it looks the same (as the clip is turned and scaled at t); of a clip
    that has both, the other is switched off."""
    _, c = find(proj, clip_id)
    if not c.get("text"):
        raise EditError("not a text clip")
    if kind not in ("text", "clip"):
        raise EditError(f"unknown shadow {kind}")
    tx, tf = c["text"], c.setdefault("transform", {})
    have = project.shadow_kind(c)
    if have == kind:
        return c
    if have == "both":
        (tf if kind == "text" else tx).pop("shadow_on")
        return c
    if any(p.startswith(("text.shadow_", "transform.shadow_")) for p in c.get("expr") or {}) or "tc:shadow_color" in (c.get("links") or {}):
        raise EditError(tr("陰影有表達式、LFO 或綁定的全局參數：先解除再換範圍"))
    a = math.radians(curves.value(tf.get("rotation", 0.0), t))
    k = float(curves.value(tf.get("scale", 1.0), t)) or 1.0
    src, dst = (tx, tf) if kind == "clip" else (tf, tx)
    given = {n: src.pop(n) for n in SHADOW_FIELDS if n in src}
    base = textlayout.DECOR if kind == "clip" else SHADOW_DEFAULTS
    v = lambda n: given.get(n, base.get(n))
    sign, k = (1.0, k) if kind == "clip" else (-1.0, 1.0 / k)               # (the words' shadow turns with them, the clip's does not)
    cos, sin = math.cos(a) * k, math.sin(a) * k * sign
    x, y = v("shadow_x"), v("shadow_y")
    dst["shadow_x"] = _over_time((x, y), lambda p, q: round(p * cos - q * sin, 4))
    dst["shadow_y"] = _over_time((x, y), lambda p, q: round(p * sin + q * cos, 4))
    soft = SHADOW_BLUR * abs(k) if kind == "clip" else abs(k) / SHADOW_BLUR
    dst["shadow_blur"] = _over_time((v("shadow_blur"),), lambda b: round(b * soft, 4))
    col = v("shadow_color")
    alpha = lambda q: float(q[3]) if len(q) > 3 else 1.0
    if kind == "clip":
        dst["shadow_color"] = _over_time((col,), lambda q: [float(z) for z in q[:3]] + [1.0])
        dst["shadow_opacity"] = _over_time((col,), alpha)
        if curves.is_animated(dst["shadow_opacity"]) and len({q[1] for q in dst["shadow_opacity"]["keys"]}) == 1:
            dst["shadow_opacity"] = dst["shadow_opacity"]["keys"][0][1]
    else:
        dst["shadow_color"] = _over_time((col, v("shadow_opacity")), lambda q, o: [float(z) for z in q[:3]] + [min(1.0, max(0.0, float(o) * alpha(q)))])
    if v("shadow_on"):
        dst["shadow_on"] = v("shadow_on")
    return c


def set_text(proj, clip_id, **fields):
    _, c = find(proj, clip_id)
    if c["type"] != "text":
        raise EditError("not a text clip")
    for k, v in fields.items():
        if k not in TEXT_FIELDS:
            raise EditError(f"unknown text field {k}")
        if curves.is_animated(c["text"].get(k)):
            raise EditError(f"{k} has keyframes: edit it at the playhead")
        c["text"][k] = v
    if "color" in fields or "size" in fields:
        c["text"].pop("styles", None)          # a whole-clip style replaces per-range ones
    if "content" in fields and not c.get("named"):
        c["name"] = fields["content"][:20]
    return c


def keep_aligned_edge(level, clip_id, old_text, t):
    """Words of text clip clip_id were just changed (its text was old_text): move x / y so the edge its 對齊 holds stays
    where it was on the canvas - left keeps the left edge (the words grow rightwards), right the right one, centre grows both
    ways about the middle; justify counts as left. Done in the clip's own axes (turned and scaled as drawn), from the box
    textlayout.box_size gives before and after, so 中心點 / 錨點 (kept in widths of that box) go with it and are not changed.
    Nothing moves for a fixed width (文字框), words on a path, or x / y with keys or an expression (typing never rewrites them).
    t: clip time for 對齊, scale and rotation."""
    from . import textlayout, textvars
    c = find(level, clip_id)[1]
    tx, tf = c["text"], c.get("transform") or {}
    if c.get("type") != "text" or tx.get("path_pts") or textlayout.boxed(tx):
        return
    align = curves.value(tx.get("align") or "center", t)
    if align == "center" or any(curves.is_animated(tf.get(k)) or f"transform.{k}" in (c.get("expr") or {}) for k in ("x", "y")):
        return
    side = 1 if align == "right" else -1                 # (which edge: +1 right, -1 left)
    W, H = level.get("width", 1920), level.get("height", 1080)
    sx = curves.value(tf.get("scale", 1.0), t)
    sy = curves.value(tf.get("scale_y", tf.get("scale", 1.0)), t)
    b = math.radians(curves.value(tf.get("rotation", 0.0), t))

    def edge(text):
        spec = textvars.clip_spec(dict(c, text=text), t, textlayout.ANIM_FIELDS + tuple(textlayout.DECOR))
        w = textlayout.box_size(spec, H)[0]
        view = dict(c, text=text)
        cx, cy = project.centre_px(project.placed_tf(view, t, W, H), t, W, H)
        qx = side * w / 2 * sx * (-1 if curves.on(tf.get("flip_h"), t) else 1)
        return cx + qx * math.cos(b), cy + qx * math.sin(b)

    (ax, ay), (bx, by) = edge(old_text), edge(tx)
    if abs(ax - bx) < 1e-9 and abs(ay - by) < 1e-9:
        return
    tf = c.setdefault("transform", tf)
    tf["x"] = tf.get("x", 0.0) + (ax - bx) / (W / 2)
    tf["y"] = tf.get("y", 0.0) - (ay - by) / (H / 2)


def subtitle_line(content):
    """A text clip's words as one line of the 字幕 tab: its own line breaks become \\n."""
    return content.replace("\n", "\\n")


def subtitle_lines(text):
    """The 字幕 tab's text back as one content per line (trailing blank lines dropped)."""
    lines = text.split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    return [ln.replace("\\n", "\n") for ln in lines]


def set_texts(proj, contents):
    """Batch edit: {clip id: words} for several text clips at once."""
    for cid, content in contents.items():
        set_text(proj, cid, content=content)


def replace_fonts(proj, mapping):
    """字體對應's 換成: every text and node font of the project (all timelines and compounds, keyframes and
    styled ranges too) that uses a font file of mapping {old file: new file} uses the new one
    instead. Returns how many texts changed."""
    want = {k.replace("\\", "/"): v for k, v in mapping.items() if v}
    swap = lambda v: want.get(v.replace("\\", "/"), v) if isinstance(v, str) else v
    n = 0
    for c in project.all_clips(proj):
        tx = c.get("text")
        if not tx:
            continue
        before = json.dumps(tx, sort_keys=True)
        p = tx.get("font_path")
        if curves.is_animated(p):
            for k in p["keys"]:
                k[1] = swap(k[1])
        else:
            tx["font_path"] = swap(p)
        for st in tx.get("styles") or []:
            if "font_path" in st:
                st["font_path"] = swap(st["font_path"])
        n += json.dumps(tx, sort_keys=True) != before
    for d, k in fonts.named_fonts(proj):                    # the fonts of text nodes, font nodes and global parameters
        new = swap(d[k])
        n += new != d[k]
        d[k] = new
    if not n:
        raise EditError(tr("沒有文字用到這些字體"))
    return n


STYLE_TEXT_FIELDS = ("font_path", "size", "color", "fill", "stroke_on", "stroke_color", "stroke",
                     "stroke_align", "letter_spacing", "line_spacing", "italic_deg", "italic_each", "align", "valign") \
    + tuple(textlayout.DECOR)


def add_visualizer(level, kind, source, media_path, start_us, duration_us, width, height, track_id=None):
    """A new Audio Visualizer (viz.py) clip of this kind drawing `source`, the size of a
    width x height canvas, on the topmost picture track with room (or track_id), else a new
    track. media_path is the (empty) picture file it stands on. Returns the clip."""
    if kind not in viz.KINDS:
        raise EditError(f"unknown visualizer {kind}")
    clip = {"id": new_clip_id(level), "type": "image", "name": viz.KINDS[kind], "start_us": int(start_us),
            "duration_us": int(duration_us), "source_start_us": 0,
            "media": {"path": media_path, "width": int(width), "height": int(height)},
            "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0},
            "viz": viz.make(kind, source, width, height)}
    clip["media"]["width"], clip["media"]["height"] = (int(round(clip["viz"]["w"])), int(round(clip["viz"]["h"])))
    return _on_top(level, clip, track_id)


def add_obs(level, what, media_path, start_us, duration_us=None, track_id=None):
    """新增 OBS 物件: a new clip that shows a source of OBS (livepicture.py). what: {"uuid", "name", "width", "height"}; the size not known
    yet (0): the level's, until set_obs_size says it."""
    W, H = _canvas(level)
    clip = {"id": new_clip_id(level), "type": "image", "name": what.get("name") or "OBS", "start_us": int(start_us),
            "duration_us": int(duration_us or lengths.text_us()), "source_start_us": 0,
            "media": {"path": media_path, "width": int(what.get("width") or W), "height": int(what.get("height") or H)},
            "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
    _show_obs(clip, what)
    if "unsized" not in clip["obs"]:
        _own_size(level, clip)
    return _on_top(level, clip, track_id)


def _own_size(level, c):
    """A new OBS 物件 as big as its source is in OBS (px for px), no bigger than the canvas."""
    c["transform"]["scale"] = min(1.0, 1.0 / _fit(c["media"]["width"], c["media"]["height"], *_canvas(level)))


def _show_obs(c, what):
    c["obs"] = {"uuid": what.get("uuid") or "", "name": what.get("name") or ""}
    if not (what.get("width") and what.get("height")):
        c["obs"]["unsized"] = True


def set_obs(level, clip_id, what):
    """OBS 物件 clip_id shows another source, in the same place and as wide."""
    _, c = find(level, clip_id)
    if not c.get("obs"):
        raise EditError(tr("這不是 OBS 物件"))
    if not c.get("named"):
        c["name"] = what.get("name") or "OBS"
    _show_obs(c, what)
    if what.get("width") and what.get("height"):
        set_obs_size(level, clip_id, what["width"], what["height"])
    return c


def set_obs_size(level, clip_id, width, height):
    """How big the source of OBS 物件 clip_id is: its frame takes that shape, as wide as it was - its own size when it was not known
    before and nobody changed it."""
    _, c = find(level, clip_id)
    if c["obs"].pop("unsized", None) and c["transform"].get("scale", 1.0) == 1.0 and "scale_y" not in c["transform"]:
        c["media"].update(width=int(width), height=int(height))
        _own_size(level, c)
        return c
    m, (W, H) = c["media"], _canvas(level)
    was, now = _fit(m["width"], m["height"], W, H) * m["width"], _fit(width, height, W, H) * width
    m["width"], m["height"] = int(width), int(height)
    if abs(was - now) > 1e-6:
        tf = c["transform"]
        for k in ("scale", "scale_y"):
            if k in tf:
                tf[k] = _map_value(tf[k], lambda v: v * was / now)
    return c


def _on_top(level, clip, track_id=None):
    """Put a new picture clip on track track_id when it has room, else the topmost picture track with room, else a new one. The clip."""
    track = track_by_id(level, track_id) if track_id else None
    if track is not None and (track["kind"] == "audio" or free_range(track, clip["start_us"], end(clip)) is None):
        track = None
    if track is None:
        for t in reversed(level["tracks"]):
            if t["kind"] == "video" and not project.locked(t) and free_range(t, clip["start_us"], end(clip)) is not None:
                track = t
                break
    if track is not None:
        rng = free_range(track, clip["start_us"], end(clip))
        clip["duration_us"] = min(clip["duration_us"], rng[1] - clip["start_us"])
        track["clips"].append(clip)
        _sort(track)
        return clip
    n = sum(1 for t in level["tracks"] if t["kind"] == "video") + 1
    track = {"id": new_track_id(level), "kind": "video", "name": f"video {n}", "clips": [clip]}
    audio_at = next((i for i, t in enumerate(level["tracks"]) if t["kind"] == "audio"), len(level["tracks"]))
    level["tracks"].insert(audio_at, track)
    return clip


def set_viz(proj, clip_id, **fields):
    """Change an Audio Visualizer's settings (viz.py DEFAULTS' names, kind, source); the rest is cleaned."""
    _, c = find(proj, clip_id)
    if not c.get("viz"):
        raise EditError(tr("不是 Audio Visualizer"))
    new = dict(c["viz"])
    for k, v in fields.items():
        if k not in viz.DEFAULTS and k != "source":
            raise EditError(f"unknown visualizer setting {k}")
        new[k] = v
    if new.get("kind") not in viz.KINDS:
        raise EditError(f"unknown visualizer {new.get('kind')}")
    src = new.get("source") or {}
    if src.get("type") not in viz.SOURCE_TYPES:
        raise EditError(tr("來源要是檔案、複合片段或軌道"))
    c["viz"] = viz.clean(viz.with_palette(new, fields))
    c["media"]["width"], c["media"]["height"] = int(round(c["viz"]["w"])), int(round(c["viz"]["h"]))   # (what the picture is)
    c["name"] = c["name"] if c.get("named") else viz.KINDS[c["viz"]["kind"]]
    return c


def add_text_var(proj, clip_id, kind="number"):
    """新增變數: a new variable of a text (named value, value2, …); returns it."""
    _, c = find(proj, clip_id)
    if not c.get("text"):
        raise EditError(tr("只有文字片段有變數"))
    if kind not in textvars.KINDS:
        raise EditError(f"unknown kind {kind}")
    names = {v["name"] for v in textvars.variables(c["text"])}
    name, k = "value", 2
    while name in names:
        name, k = f"value{k}", k + 1
    v = {"name": name, "kind": kind, "value": textvars.default_value(kind)}
    if kind == "float":
        v["decimals"] = 2
    if kind == "time":
        v["format"] = "mm:ss"
    c["text"].setdefault("vars", []).append(v)
    return v


def add_animator(proj, clip_id):
    """新增動畫器: one more text animator (textanim.py), on; returns its number."""
    _, c = find(proj, clip_id)
    tx = c.get("text")
    if tx is None:
        raise EditError(tr("只有文字片段有動畫器"))
    n = textanim.count(tx)
    if n >= textanim.SLOTS:
        raise EditError(tr("動畫器最多 {n} 個").format(n=textanim.SLOTS))
    tx["an_count"] = n + 1
    tx[textanim.key(n + 1, "on")] = True
    return n + 1


def remove_animator(proj, clip_id, slot):
    """刪除動畫器: animator `slot` goes, the ones after it move up (their keyframes with them)."""
    _, c = find(proj, clip_id)
    tx = c.get("text")
    n = textanim.count(tx or {})
    if tx is None or not 1 <= slot <= n:
        raise EditError(tr("沒有這個動畫器"))
    for s in range(slot, n):
        for name in textanim.FIELDS:
            if textanim.key(s + 1, name) in tx:
                tx[textanim.key(s, name)] = tx[textanim.key(s + 1, name)]
            else:
                tx.pop(textanim.key(s, name), None)
    for name in textanim.FIELDS:
        tx.pop(textanim.key(n, name), None)
    tx["an_count"] = n - 1


def remove_text_var(proj, clip_id, name):
    _, c = find(proj, clip_id)
    vs = [v for v in textvars.variables(c.get("text") or {}) if v["name"] != name]
    if vs:
        c["text"]["vars"] = vs
    else:
        (c.get("text") or {}).pop("vars", None)
    textnodes.removed(c.get("text"), name)
    return c


def add_time(proj, at_us, source):
    """新增時間: a text clip that shows a time that runs by itself (textvars.SOURCES: "elapsed", "clock")."""
    name = tr("時間")
    title = tr(textvars.SOURCES[source])
    c = add_text(proj, at_us, "{" + name + "}", style={"vars": [
        {"name": name, "kind": "time", "value": 0.0, "source": source, "format": textvars.FORMATS[source][0]}]})
    c["name"], c["named"] = title, True                      # (its words say only {時間})
    return c


def set_text_var(proj, clip_id, name, new_name=None, kind=None, decimals=None, fmt=None, source=None):
    """A text variable's name (its {name}s in the words follow), its kind (its value goes back to
    that kind's start, keyframes and all), a float's decimal places, a time's format or source (textvars.SOURCES)."""
    _, c = find(proj, clip_id)
    v = textvars.find(c.get("text") or {}, name)
    if v is None:
        raise EditError(tr("沒有這個文字變數"))
    if kind is not None and kind != v["kind"]:
        if kind not in textvars.KINDS:
            raise EditError(f"unknown kind {kind}")
        v["kind"], v["value"] = kind, textvars.default_value(kind)
        v.pop("decimals", None)
        v.pop("format", None)
        v.pop("source", None)
        if kind == "float":
            v["decimals"] = 2
        if kind == "time":
            v["format"] = "mm:ss"
    if decimals is not None:
        v["decimals"] = max(0, min(10, int(decimals)))
    if source is not None and v["kind"] == "time" and source != (v.get("source") or ""):
        if source not in textvars.SOURCES:
            raise EditError(f"unknown source {source}")
        v.pop("source", None)
        if source:
            v["source"] = source
        v["value"], v["format"] = 0.0, textvars.FORMATS[source][0]
    if fmt is not None:
        v["format"] = str(fmt) or "mm:ss"
    if new_name is not None and new_name != name:
        new_name = new_name.strip()
        if not textvars.NAME.match(new_name):
            raise EditError(tr("變數名稱只能用文字、數字和底線，不能以數字開頭"))
        if textvars.find(c["text"], new_name) is not None:
            raise EditError(tr("已經有叫「{new_name}」的變數").format(new_name=new_name))
        c["text"]["content"] = textvars.REF.sub(
            lambda m: m.group(0) if m.group(1) != name else "{" + new_name + (":" + m.group(2) if m.group(2) is not None
                                                                                 else "") + "}",
            c["text"].get("content", ""))
        v["name"] = new_name
        textnodes.renamed(c["text"], name, new_name)
    return v


def apply_text_style(proj, clip_id, style):
    """Give a text clip a saved look (userlib.style_from_clip): font, size, colour, spacing,
    slant and scale. The words stay; keyframes of the replaced values are dropped."""
    _, c = find(proj, clip_id)
    if c["type"] != "text":
        raise EditError("not a text clip")
    for k, v in (style.get("text") or {}).items():
        if k in STYLE_TEXT_FIELDS:
            c["text"][k] = copy.deepcopy(v)
    c["text"].pop("styles", None)
    for k, v in (style.get("transform") or {}).items():
        if k in ("scale", "scale_y") and c.get("transform") is not None:
            c["transform"][k] = v
    return c


LOOK_TRANSFORM = ("x", "y", "scale", "scale_y", "rotation", "opacity")      # (a subtitle's place and size go with its look)


def sync_text_look(level, source_id, target_ids):
    """字幕 同步外觀: every text clip of target_ids gets the look of the text clip source_id - its font, size, colours, outline,
    shadow, background, bold ... (STYLE_TEXT_FIELDS: what it has not, the target loses too) and where it stands and how big
    (LOOK_TRANSFORM). The words, the times and what the clips are called stay. Locked tracks' clips are left. Returns the clips
    changed."""
    _, src = find(level, source_id)
    if src["type"] != "text":
        raise EditError(tr("先選一句文字"))
    want = [i for i in dict.fromkeys(target_ids) if i != source_id]
    done = []
    for track, c in find_all(level, want) if want else ():
        if c["type"] != "text" or project.locked(track):
            continue
        for k in STYLE_TEXT_FIELDS:
            if k in src["text"]:
                c["text"][k] = copy.deepcopy(src["text"][k])
            else:
                c["text"].pop(k, None)
        c["text"].pop("styles", None)                   # (a look of some letters only: it is of this clip's words)
        if c.get("transform") is not None and src.get("transform") is not None:
            for k in LOOK_TRANSFORM:
                if k in src["transform"]:
                    c["transform"][k] = copy.deepcopy(src["transform"][k])
                else:
                    c["transform"].pop(k, None)
        done.append(c)
    if not done:
        raise EditError(tr("沒有可以同步的文字片段"))
    return done


def text_box_mode(tx):
    """A text's 文字框 (TEXT_BOX_MODES): as big as its words, a fixed width it wraps in (the
    height follows), or a fixed width and height."""
    if curves.max_abs(tx.get("box_h") or 0.0) > 0:
        return "fixed"
    return "auto_h" if curves.max_abs(tx.get("box_w") or 0.0) > 0 else "auto"


def set_text_box(proj, clip_id, mode, t=None):
    """Switch a text's 文字框 (TEXT_BOX_MODES): a side that becomes fixed starts as big as the
    text is at clip time t (so nothing moves), a side that becomes automatic loses its size
    and its keyframes."""
    _, c = find(proj, clip_id)
    if c["type"] != "text":
        raise EditError("not a text clip")
    if mode not in TEXT_BOX_MODES:
        raise EditError(f"unknown text box {mode}")
    tx = c["text"]
    w, h = textlayout.frame_size(textvars.clip_spec(c, t or 0, TEXT_ANIM_FIELDS))
    for key, size, on in (("box_w", w, mode != "auto"), ("box_h", h, mode == "fixed")):
        if not on:
            tx.pop(key, None)
        elif not curves.max_abs(tx.get(key) or 0.0) > 0:
            tx[key] = math.ceil(size * 10) / 10
    return c


def set_transform(proj, clip_id, key, value, t=None):
    """Set a transform value; keyframed ones are edited at clip time t (see set_param)."""
    if key not in TRANSFORM_FIELDS:
        raise EditError(f"unknown transform field {key}")
    return set_param(proj, clip_id, "transform", key, value, t)


# -- keyframes ------------------------------------------------------------------------------------
TEXT_ANIM_FIELDS = ("size", "color", "fill", "stroke_on", "stroke_color", "stroke", "stroke_align",
                    "letter_spacing", "line_spacing", "italic_deg", "italic_each", "font_path", "align", "valign", "box_w", "box_h",
                    "path_offset") + tuple(textlayout.PATH) + tuple(textlayout.DECOR)
GROUP_FIELDS = {
    "transform": TRANSFORM_FIELDS + SHADOW_FIELDS,
    "text": TEXT_ANIM_FIELDS,
    "mask": ("cx", "cy", "w", "h", "rotation", "feather", "kind", "invert", "paths"),     # (paths: a 路徑 mask's)
    "clip": ("volume", "blend"),
    "camera": ("fov", "x", "y", "z", "tx", "ty", "tz", "aperture", "focus"),                   # 攝影機 of a group or compound (camera.py)
    "light": ("power", "color", "darkness", "softness"),                                       # 燈光 objects (lights.py)
    "solid": ("depth", "bevel", "metallic", "roughness"),                                      # 立體: a text, shape or basic solid of a scene (mesh3d.py)
}
# The switches (and the one choice, a picture mask's 不透明度 / 亮度) that keyframe, and what each is when nothing is said; their keys
# hold until the next. An effect's and a sound effect's 啟用 are groups of their own, "fxon:<effect id>" (key "on") and
# "sfxon:<effect id>" (key "enabled"); a group's 遮罩 is "matte_keys" (project.group_matte: keys of this clip, over what its
# compound says). Where one lives while it has no keyframes: _settle.
SWITCHES = {
    "transform": {"flip_h": False, "flip_v": False, "path_rotate": False, "path_loop": False, "path_reverse": False},
    "mask": {"enabled": True, "hair_on": True, "matte": "alpha"},
    "clip": {"fx_through": False},
    "backdrop": {"on": False, "hide": False},
    "matte_keys": dict(project.GROUP_MATTE_DEFAULT),
    "camera": {"on": False}, "light": {"shadow": False}, "solid": {"on": False, "advanced": False},
    "shade": {"cast": True, "receive": True},
}


def switch_of(c, group, key):
    """What switch group / key of clip c is while it has no keyframes, or None when it is no such switch (SWITCHES)."""
    kind, _, eid = group.partition(":")
    if kind == "fxon":
        return not _effect(c, eid).get("disabled") if key == "on" else None
    if kind == "sfxon":
        return True if key == "enabled" else None
    if group == "matte_keys" and key in SWITCHES[group]:
        return bool((c.get("matte") or {}).get(key, SWITCHES[group][key]))
    return SWITCHES.get(group, {}).get(key)


def switch_param(c, group, key):
    """Switch group / key of clip c as it is stored for the panels: its keyframes, or what it is without any."""
    kind = group.partition(":")[0]
    if kind in ("fxon", "sfxon"):
        held = _holder(c, group).get(key)
    else:
        held = c.get(key) if group == "clip" else (c.get(group) or {}).get(key)
    return switch_of(c, group, key) if held is None else held


def _has_switch(c, group, key):
    """Whether clip c is of a kind that has switch group / key."""
    kind, _, eid = group.partition(":")
    if kind == "fxon":
        return key == "on" and any(e["id"] == eid for e in c.get("effects") or ())
    if kind == "sfxon":
        return key == "enabled" and any(e["id"] == eid for e in c.get("sound_effects") or ())
    if key not in SWITCHES.get(group, ()):
        return False
    if group == "mask":
        m = c.get("mask")
        return bool(m) and (key == "enabled" or key == "hair_on" and bool(m.get("hair")) or key == "matte" and m.get("kind") in PICTURE_MASKS)
    if group == "clip":
        return c["type"] == "compound"
    if group == "backdrop":
        return c["type"] in VISUAL and c["type"] != "filter"
    if group == "matte_keys":
        return project.is_group(c)
    if group == "camera":
        return c["type"] in ("group", "compound")
    if group == "light":
        return bool(c.get("light"))
    if group == "solid":
        from . import mesh3d
        return mesh3d.can(c)
    if group == "shade":
        return c["type"] in VISUAL and c["type"] != "filter" and not c.get("camera") and not c.get("light")
    return c.get("transform") is not None


def _settle(c, group):
    """After an edit of `group`: a switch that has no keyframes (any more) is kept where it is without them - what a clip without
    keyframed switches has looks as it always did."""
    kind, _, eid = group.partition(":")
    if kind == "fxon":
        e = _effect(c, eid)
        if "on" in e and not curves.is_animated(e["on"]):
            if e.pop("on"):
                e.pop("disabled", None)
            else:
                e["disabled"] = True
        elif "on" in e:
            e.pop("disabled", None)
    elif kind == "sfxon":
        e = _sound_entry(c, eid)
        if e.get("enabled") is True:
            e.pop("enabled")
    elif group == "matte_keys":
        held = c.get("matte_keys") or {}
        for k in [k for k, v in held.items() if not curves.is_animated(v)]:
            c.setdefault("matte", dict(GROUP_MATTE_DEFAULT))[k] = held.pop(k)      # (shared by every clip showing the compound)
        if not held:
            c.pop("matte_keys", None)
    elif group == "backdrop":
        if not any((c.get("backdrop") or {}).values()):
            c.pop("backdrop", None)
    elif group == "mask" and c.get("mask"):
        for k in ("enabled", "hair_on"):
            if c["mask"].get(k) is True:
                c["mask"].pop(k)
    elif group == "clip" and c.get("fx_through") is False:
        c.pop("fx_through")
# how a picture mixes with what is under it (render.BLEND_OPS draws them); a group's can also be
# pass_through (穿透, as in Photoshop: its clips mix with what is under the group themselves)
BLEND_MODES = ("normal", "multiply", "screen", "overlay", "darken", "lighten", "color_dodge", "color_burn",
               "hard_light", "soft_light", "difference", "exclusion", "add", "pass_through")
DISCRETE_DEFAULTS = {"font_path": project.DEFAULT_FONT, "kind": "rectangle", "invert": False, "blend": "normal",
                     "align": "center", "valign": "top", "fill": True, "stroke_on": False, "italic_each": True,
                     "stroke_align": "inside", "text_case": "none", "script": "none", "ellipsis": True, "small_caps": False, "bold": False, "underline": False, "strike": False, "stroke_below": False, "autofit": False, **{k: v for k, v in textanim.DEFAULTS.items() if isinstance(v, (str, bool))}, "stroke_dash": "solid", "stroke_cap": "round", "stroke_join": "round", "shadow_on": False, "bg_on": False, "path_loop": False,
                     **{k: v for k, v in textlayout.PATH.items() if isinstance(v, (str, bool))}}
KEY_TOL_US = 1_000_000 // 120      # half a 60 fps frame


def time_in(t_us, start_us, fps):
    """Timeline time t_us in a clip starting at start_us. A clip starts on the frame nearest its
    start (build.fr), whose time may be up to half a frame before it: there it is 0, so a
    playhead on a clip's first frame is on the clip."""
    t = t_us - start_us
    return 0 if -US / fps / 2 < t < 0 else t
EASINGS = {                        # CSS-style cubic-bezier control x positions
    "linear": (0.0, 1.0),
    "ease_in": (0.42, 1.0),
    "ease_out": (0.0, 0.58),
    "ease_in_out": (0.42, 0.58),
}


ROOTS = []                        # the project an edit of History.do runs on (what edits get as `proj` may be the open compound)


def _root(proj):
    """The project itself, for what lives in it (the VFX Nodes): `proj` is the open compound's content when a compound is
    being edited, but History.do knows the project."""
    return ROOTS[-1] if ROOTS else proj


TOUCHED = []                      # the effects an edit went through (History.do hands those that use a VFX Node to the node)


def _effect(c, effect_id):
    for e in c.get("effects") or []:
        if e["id"] == effect_id:
            if e.get("vfx") or e.get("graph"):
                TOUCHED.append(e)
            return e
    own = textnodes.of(c.get("text"))             # (文字節點: a text's own graph)
    if own is not None and own["id"] == effect_id:
        return own
    raise EditError("effect not found")


def _valid_key(c, group, key):
    """Whether `key` is a parameter of `group` (groups "fx:<effect id>",
    "fxmask:<effect id>" and "fxmix:<effect id>" are an effect's own parameters, its mask and
    its 混合程度)."""
    if _has_switch(c, group, key):
        return True
    if group.startswith("sfx:"):                 # (the clip's 聲音效果: "sfx:<effect id>[/<node id>]")
        p = soundfx.spec(_sound(c, group), key)
        return p is not None and not p.get("choices")
    if group.startswith("fx:"):
        e = _effect(c, group[3:])
        return key in e["params"] or _group_value_of(e, key) is not None
    if group.startswith("fxmix:"):
        return key == "mix" and bool(_effect(c, group[6:]))
    if group.startswith("fxmask:"):
        return key in GROUP_FIELDS["mask"]
    if group.startswith("fxsrc:"):
        return key in SOURCE_FIELDS + ("min", "max") and bool(_source(c, group))
    if group == "asset":
        return bool(c.get("asset")) and key in assets.fields_of(c["asset"].get("family"))
    if group == "params":                        # a component instance's own values (元件參數)
        if key == components.VARIANT:
            return bool(components.variant_choices(c))
        return components.param(components.of_clip(c), key) is not None
    if group.startswith("tvar:"):                # a text variable's value (文字變數)
        return key == "value" and c.get("text") is not None and textvars.find(c["text"], group[5:]) is not None
    if group.startswith("place:"):               # where an image parameter's picture sits in its layer
        p = components.param(components.of_clip(c), group[6:])
        return p is not None and p["kind"] == "image" and key in components.PLACE
    return key in GROUP_FIELDS.get(group, ())


def _group_value_of(e, key):
    """(group id, input name) when key is the value of a number input of a group node in node effect e, else None."""
    if not key.startswith(nodegraph.expose_key("@")) or not e.get("graph"):
        return None
    gid, _, name = key[len(nodegraph.expose_key("@")):].partition("/")
    return (gid, name) if nodegraph.group_input_param(e["graph"], gid, name) is not None else None


def has_param(c, group, key):
    """Whether clip c has the parameter group / key to keyframe: a transform, text or mask
    of its own, a sound for the volume, a picture for the blend mode, that filter."""
    if _has_switch(c, group, key):
        return True
    if group in ("transform", "text", "mask", "camera", "solid", "light") and not c.get(group):
        return False
    if group == "clip" and (key == "volume" and key not in c or key == "blend" and c["type"] not in VISUAL):
        return False
    try:
        return _valid_key(c, group, key)
    except EditError:
        return False


def holder(c, group):
    """The dict that holds the parameters of `group` of clip c."""
    return _holder(c, group)


def _sound(c, group):
    found = next((e for path, e in soundfx.entries(c.get("sound_effects")) if path == group[4:]), None)
    if found is None:
        raise EditError(tr("找不到這個聲音效果"))
    return found


def _sound_entry(c, effect_id):
    """A 聲音效果 of clip c itself (one of nodes too, whose numbers _sound finds by node)."""
    found = next((e for e in c.get("sound_effects") or () if e["id"] == effect_id), None)
    if found is None:
        raise EditError(tr("找不到這個聲音效果"))
    return found


def _holder(c, group):
    if group.startswith("fxon:"):               # (the effect itself: its "on")
        return _effect(c, group[5:])
    if group.startswith("sfxon:"):              # (and a sound effect's "enabled")
        return _sound_entry(c, group[6:])
    if group == "backdrop":
        if c["type"] not in VISUAL or c["type"] == "filter":
            raise EditError(tr("只有畫面片段可以把效果套用到背景"))
        return c.setdefault("backdrop", {})
    if group == "matte_keys":
        if not project.is_group(c):
            raise EditError(tr("這不是群組"))
        return c.setdefault("matte_keys", {})
    if group.startswith("sfx:"):
        return _sound(c, group).setdefault("params", {})
    if group.startswith("fx:"):
        return _effect(c, group[3:])["params"]
    if group.startswith("fxmask:"):
        e = _effect(c, group[7:])
        if not e.get("mask"):
            raise EditError("effect has no mask")
        return e["mask"]
    if group.startswith("fxmix:"):              # (the effect itself: its "mix")
        return _effect(c, group[6:])
    if group.startswith("fxsrc:"):
        return _source(c, group)
    if group.startswith("fxnode:"):              # (a node of a node effect: its "value" - a font node's, while its list is stepped through)
        eid, _, nid = group[7:].partition(":")
        node = _graph(c, eid)[1]["nodes"].get(nid)
        if node is None:
            raise EditError(tr("找不到這個節點"))
        return node
    if group == "clip":
        return c
    if group == "mask":
        if not c.get("mask"):
            raise EditError("clip has no mask")
        return c["mask"]
    if group == "camera":
        if c["type"] not in ("group", "compound") and not (c["type"] == "image" and c.get("camera")):
            raise EditError(tr("只有群組、複合片段和相機物件有攝影機"))
        return c.setdefault("camera", {})
    if group == "shade":                                        # 投射陰影 / 接收陰影 of a clip in a scene (lights.shaded)
        if c["type"] not in VISUAL or c["type"] == "filter" or c.get("camera") or c.get("light"):
            raise EditError(tr("這個片段沒有陰影設定"))
        return c.setdefault("shade", {})
    if group == "light":
        if not c.get("light"):
            raise EditError(tr("只有燈光物件有燈光設定"))
        return c["light"]
    if group == "solid":
        from . import mesh3d
        if not mesh3d.can(c):
            raise EditError(tr("只有文字、形狀和基礎物件可以做成立體"))
        return c.setdefault("solid", {})
    if group == "text":
        if not c.get("text"):
            raise EditError("not a text clip")
        return c["text"]
    if group == "asset":
        if not c.get("asset"):
            raise EditError("not a built-in asset")
        return c["asset"]
    if group == "viz":                                          # (an Audio Visualizer's own size, dragged on the canvas)
        if not c.get("viz"):
            raise EditError(tr("不是 Audio Visualizer"))
        return c["viz"]
    if group == "params":
        if components.of_clip(c) is None:
            raise EditError(tr("不是元件"))
        return c.setdefault("params", {})
    if group.startswith("tvar:"):
        v = textvars.find(c.get("text") or {}, group[5:])
        if v is None:
            raise EditError(tr("沒有這個文字變數"))
        return v
    if group.startswith("place:"):
        if components.of_clip(c) is None:
            raise EditError(tr("不是元件"))
        return c.setdefault("places", {}).setdefault(group[6:], {})
    return c.setdefault("transform", {})


def _check(c, group, key, t):
    if not _valid_key(c, group, key):
        raise EditError(f"unknown {group} field {key}")
    if not (0 <= t <= c["duration_us"]):
        raise EditError("the playhead is not inside the clip")


def key_at(p, t):
    """Index of the key at t (within half a frame), or None."""
    if not curves.is_animated(p):
        return None
    for i, k in enumerate(p["keys"]):
        if abs(k[0] - t) <= KEY_TOL_US:
            return i
    return None


def _coerce(value):
    """A parameter value as stored: numbers as floats, colours as float lists, choices
    (text, true / false, nothing) as they are (curves.discrete)."""
    if isinstance(value, dict):                                  # (a pen path's parts: {"nodes": [...], "closed": bool})
        return {k: _coerce(v) if isinstance(v, (list, tuple, dict)) or isinstance(v, bool) else v for k, v in value.items()}
    if isinstance(value, bool):
        return value
    if isinstance(value, (list, tuple)):
        return [_coerce(v) if isinstance(v, (list, tuple, dict)) else v if isinstance(v, str) else float(v)
                for v in value]     # (gradient stops, a curve's keys: lists of lists; OpenType feature tags: words)
    return value if curves.discrete(value) else float(value)


def _finite(value):
    """Whether every number in value (a number, or lists / dicts of them: a colour, a curve's keys, a path's nodes) is finite."""
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(_finite(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return all(_finite(v) for v in value)
    return True


def _check_choice(c, group, key, value):
    if key == "kind" and not group.startswith("fx:") and value not in MASK_KINDS:     # (模糊 and 油畫 have a 類型 "kind" too)
        raise EditError(f"unknown mask {value}")
    if key == "matte" and group == "mask" and value not in MATTES:
        raise EditError(f"unknown matte {value}")
    if key == "align" and group == "text" and value not in TEXT_ALIGNS:
        raise EditError(f"unknown text alignment {value}")
    if key == "valign" and group == "text" and value not in TEXT_VALIGNS:
        raise EditError(f"unknown vertical alignment {value}")
    if key == "stroke_align" and group == "text" and value not in TEXT_STROKE_ALIGNS:
        raise EditError(f"unknown text outline alignment {value}")
    if group == "text" and key in TEXT_DASH_CHOICES and value not in TEXT_DASH_CHOICES[key]:
        raise EditError(f"unknown text outline {key} {value}")
    if group == "text" and key in textlayout.PATH_CHOICES and value not in textlayout.PATH_CHOICES[key]:
        raise EditError(f"unknown {key} {value}")
    if key == "blend" and group == "clip":
        if c["type"] not in VISUAL or c["type"] == "filter":
            raise EditError("blend modes go on pictures, videos, texts and compound clips")
        if value not in BLEND_MODES:
            raise EditError(f"unknown blend mode {value}")
        if value == "pass_through" and c["type"] != "group":
            raise EditError("only groups pass through")
    if group.startswith("fx:"):
        p = next((q for q in fx.def_of(_effect(c, group[3:])).params if q.name == key), None)
        if p is not None and p.type == "menu" and value not in p.items:
            raise EditError(f"{key} has no choice {value!r}")


def linked(h):
    """Whether a transform's X and Y scale change together (the default)."""
    return h.get("scale_link", True) is not False


def radius_linked(h):
    """Whether a transform's four 圓角 change together (radius_link; off by default)."""
    return bool(h.get("radius_link"))


def with_linked_radius(h, values):
    """A transform edit plus what 圓角 linking adds: one corner edited, the other three get its value."""
    if not radius_linked(h):
        return values
    mine = [k for k in values if k in project.CORNERS]
    if not mine:
        return values
    out = dict(values)
    for k in project.CORNERS:
        out[k] = values[mine[0]]
    return out


def with_linked_scale(h, values, t):
    """A transform edit (values at clip time t) plus what X / Y scale linking adds: the other
    scale keeps their ratio. While Y has no curve of its own it follows X; unlinked, it keeps
    its value instead."""
    out = dict(values)
    if "scale_y" not in h:
        if linked(h) and "scale_y" in out:
            out.setdefault("scale", out.pop("scale_y"))
        elif not linked(h) and "scale" in out and "scale_y" not in out:
            out["scale_y"] = curves.value(h.get("scale", 1.0), t)
        return out
    if linked(h):
        for key, other in (("scale", "scale_y"), ("scale_y", "scale")):
            if key in out and other not in out:
                cur = curves.value(h.get(key, 1.0), t)
                out[other] = curves.value(h.get(other, 1.0), t) * out[key] / cur if cur else out[key]
    return out


def mask_linked(m):
    """Whether a mask's width and height change together, keeping their ratio (size_link; off by default)."""
    return bool((m or {}).get("size_link"))


def with_linked_mask_size(m, values, t):
    """A mask edit (values at clip time t) plus what 大小連動 adds: the other of w / h keeps their ratio."""
    out = dict(values)
    if mask_linked(m):
        for key, other in (("w", "h"), ("h", "w")):
            if key in out and other not in out:
                cur = curves.value(m.get(key, 1.0), t)
                out[other] = curves.value(m.get(other, 1.0), t) * out[key] / cur if cur else out[key]
    return out


def set_param(proj, clip_id, group, key, value, t=None):
    """Set a parameter. Static ones change outright; keyframed ones get their key at t
    (clip time) updated, or a new key there - as Jianying does when you change a value.
    Transform scales follow X / Y linking (with_linked_scale). NaN and infinity (an expression, a pasted value, a script)
    are refused: stored, they made the clip vanish ("cannot convert float NaN to integer")."""
    _, c = find(proj, clip_id)
    if not _finite(value):
        raise EditError(tr("數值必須是有限的數字（不能是 NaN 或無限大）"))
    if group.startswith("place:"):
        if not _valid_key(c, group, key):
            raise EditError(tr("元件沒有這個圖片參數"))
        value = max(0.01, float(value)) if key in ("w", "h") else float(value)
    h = _holder(c, group)
    if (group == "asset" and key in upright.PICTURE_KEYS or group == "params") and isinstance(value, str) and h.get(key) != value:
        upright.chosen(h if group == "asset" else c, value if upright.is_picture(value) else None)       # (a picture picked now is shown upright)
    if group.startswith("fx:") and _effect(c, group[3:]).get("filter") == "builtin:stabilize" and key in ("basis", "mode", "smoothing", "fix_pos",
                                                                                                    "fix_rot", "fix_scale", "rolling", "edge", "more_zoom"):
        from . import stabilize                         # 防手震: its settings make its keys again (no new analysis)
        h[key] = _coerce(value)
        stabilize.regenerate(c, _effect(c, group[3:]), float(proj.get("fps") or 30.0))
        return c
    if group == "viz":                                  # (plain numbers: set_viz keeps the picture's size in step)
        if key not in ("w", "h"):
            raise EditError(f"unknown visualizer setting {key}")
        lo, hi = viz.LIMITS[key]
        return set_viz(proj, clip_id, **{key: min(hi, max(lo, float(value)))})
    if group == "transform" and key in ("scale", "scale_y"):
        if "scale_y" not in h and not linked(h):
            h["scale_y"] = copy.deepcopy(h.get("scale", 1.0))     # Y gets a curve of its own
        for k, v in with_linked_scale(h, {key: value}, t).items():
            _set_one(c, h, group, k, v, t)
        return c
    if group == "mask" and key == "size_link":
        h[key] = bool(value)
        return c
    if group == "mask" and key in ("w", "h") and mask_linked(h):
        for k, v in with_linked_mask_size(h, {key: value}, t).items():
            _set_one(c, h, group, k, v, t)
        return c
    if switch_of(c, group, key) is not None:
        if not _has_switch(c, group, key):
            raise EditError(f"unknown {group} field {key}")
        value = value if key == "matte" and group == "mask" else bool(value)
        _set_one(c, h, group, key, value, t)
        _settle(c, group)
        if group == "camera" and value:          # (where it stands is kept, not worked out: a later change of the angle of view does not move it)
            h.setdefault("fov", 40.0)
            h.setdefault("z", -1.0 / math.tan(math.radians(curves.value(h["fov"], 0)) / 2))
        return c
    if group == "light" and key == "color":
        value = [min(1.0, max(0.0, float(v))) for v in value[:3]]
    if group == "solid" and key == "surface":                    # 表面圖片: an image or video file, or None
        _set_surface(h, value)
        return c
    if group == "transform" and key in ("scale_link", "radius_link", "shadow_on") and not curves.is_animated(h.get(key)):
        h[key] = bool(value)
        return c
    if group == "transform" and key in project.CORNERS and radius_linked(h):
        for k, v in with_linked_radius(h, {key: value}).items():
            _set_one(c, h, group, k, v, t)
        return c
    if group == "text" and key == "box_mode":
        return set_text_box(proj, clip_id, value, t)
    if group == "text" and key == "borders":                    # 更多外框: the whole list at once (no keyframes)
        h[key] = textlayout.clean_borders(value)
        return c
    if group == "text" and key in ("box_w", "box_h"):
        value = max(0.0, float(value))
    if group == "asset":
        if not _valid_key(c, group, key):
            raise EditError(f"unknown asset field {key}")
        value = assets.clean(key, value)
        pre = key[:-len("_angle")] if key in ("fill_angle", "stroke_angle") else None
        geo = h.get(pre + "_ggeo") if pre else None
        if geo and not any(curves.is_animated(h.get(k)) for k in (pre + "_ggeo", "w", "h")):
            gt = h.get(pre + "_gtype", "linear")      # (a gradient with its own shape: the angle turns that shape)
            h[pre + "_ggeo"] = assets.turn_geo(geo, float(value), h.get("w", 1), h.get("h", 1), gt if isinstance(gt, str) else "linear")
    if group == "params" and key == components.VARIANT:      # (which variant of its set it shows: a compound id)
        if str(value) not in dict((k, n) for n, k in components.variant_choices(c)):
            raise EditError(tr("沒有這個變體"))
        value = str(value)
        root = _root(proj)
        here = next((kid for kid, k in (root.get("compounds") or {}).items() if k is proj), None)
        if here is not None and project.contains(root, value, here):     # (it would draw itself, over and over)
            raise EditError(tr("這個變體裡面有這個實例所在的元件，不能切換成它"))
    elif group == "params":
        p = components.param(components.of_clip(c), key)
        if p is None:
            raise EditError(tr("元件沒有這個參數"))
        value = components.clean(p, value)
    _set_one(c, h, group, key, value, t)
    return c


def _set_one(c, h, group, key, value, t):
    p = h.get(key)
    value = _coerce(value)
    _check_choice(c, group, key, value)
    if group == "text" and key in ("size", "color"):
        h.pop("styles", None)                    # a whole-clip style replaces per-range ones
    if not curves.is_animated(p):
        h[key] = value
        return c
    if t is None:
        raise EditError(f"{key} has keyframes: give the time to edit")
    _check(c, group, key, t)
    i = key_at(p, t)
    if i is None:
        p["keys"].append([int(t), value, 0.0, 0.0, 0.0, 0.0])
        p["keys"].sort(key=lambda k: k[0])
    else:
        p["keys"][i][1] = value
    if group == "text" and key in ("color", "stroke_color") and any(isinstance(k[1], list) and len(k[1]) > 3 for k in p["keys"]):
        for k in p["keys"]:                      # (keys from before the A: opaque - lists of another length would not blend)
            if isinstance(k[1], list) and len(k[1]) == 3:
                k[1] = k[1] + [1.0]
    return c


def _held_value(c, h, group, key, value):
    """A value of a live edit as set_param would store it."""
    if group.startswith("place:"):
        value = max(0.01, float(value)) if key in ("w", "h") else float(value)
    elif group == "text" and key in ("box_w", "box_h"):
        value = max(0.0, float(value))
    elif group == "asset":
        value = assets.clean(key, value)
    elif group == "params":
        p = components.param(components.of_clip(c), key)
        if p is None:
            raise EditError(tr("元件沒有這個參數"))
        value = components.clean(p, value)
    value = _coerce(value)
    _check_choice(c, group, key, value)
    if group == "text" and key in ("size", "color"):
        h.pop("styles", None)
    return value


def pivot_value(level, clip_id, group, key, value, t):
    """A value the interface is about to set -> the number to store: 中心點 / 錨點 of a text clip are given in widths /
    heights of its box (project.own_pivot, which may change the clip over to those first)."""
    if group != "transform" or key not in project.PIVOT_KEYS:
        return value
    return project.own_pivot(find(level, clip_id)[1], key, value, t, *_canvas(level))


def write_held(proj, clip_id, group, key, value, t):
    """One value of a live edit, plain or its key at t (what 圓角 / scale linking adds is a value of its own there)."""
    if group == "viz":                                  # (never keyframed)
        return set_param(proj, clip_id, group, key, value)
    value = pivot_value(proj, clip_id, group, key, value, t)
    _, c = find(proj, clip_id)
    if not _valid_key(c, group, key):
        raise EditError(f"unknown {group} field {key}")
    h = _holder(c, group)
    value = _held_value(c, h, group, key, value)
    t = int(min(max(t, 0), c["duration_us"]))
    _set_one(c, h, group, key, value, t)
    _settle(c, group)
    return c


RECORD_BACK_US = 250_000          # how soon after a recording the value is back on the curve it had


def record_param(proj, clip_id, group, key, samples, step_us):
    """Motion recording: the samples [(clip time, value)] taken while playing replace the keys of that stretch of an
    animated parameter (curves.record). One without keys gets the last value."""
    samples = [(t, pivot_value(proj, clip_id, group, key, v, t)) for t, v in samples]
    _, c = find(proj, clip_id)
    if not _valid_key(c, group, key):
        raise EditError(f"unknown {group} field {key}")
    h = _holder(c, group)
    samples = [(int(min(max(t, 0), c["duration_us"])), _held_value(c, h, group, key, v)) for t, v in samples]
    p = h.get(key)
    if not curves.is_animated(p):
        h[key] = samples[-1][1]
        _settle(c, group)
        return c
    p["keys"] = curves.record(p["keys"], samples, int(step_us), RECORD_BACK_US, c["duration_us"], KEY_TOL_US)
    return c


def toggle_key(proj, clip_id, group, key, t):
    """Add a key at t holding the current value, or remove the key that is there.
    Removing the last key leaves the parameter at that key's value. Linked X / Y scales
    get or lose their keys together."""
    _, c = find(proj, clip_id)
    _check(c, group, key, t)
    h = _holder(c, group)
    if group == "transform" and key in ("scale", "scale_y"):
        if key == "scale_y" and "scale_y" not in h:
            h["scale_y"] = copy.deepcopy(h.get("scale", 1.0))
        other = "scale_y" if key == "scale" else "scale"
        adding = key_at(h.get(key, 1.0), t) is None
        _toggle_one(c, h, group, key, t)
        if linked(h) and other in h and (key_at(h[other], t) is None) == adding:
            _toggle_one(c, h, group, other, t)
        return c
    return _toggle_one(c, h, group, key, t)


def _toggle_one(c, h, group, key, t):
    switch = switch_of(c, group, key)
    if switch is not None:
        default = switch
    elif group == "params":                        # (a component's own value until then)
        default = components.default(c["compound"], components.param(c["compound"], key))
    elif group.startswith("tvar:"):
        default = textvars.default_value(h.get("kind", "text"))
    elif group.startswith("sfx:"):
        default = soundfx.spec(_sound(c, group), key)["default"]
    elif group == "transform" and key in SHADOW_DEFAULTS:
        default = SHADOW_DEFAULTS[key]
    elif key in DISCRETE_DEFAULTS and not group.startswith("fx:"):
        _check_choice(c, group, key, DISCRETE_DEFAULTS[key])
        default = DISCRETE_DEFAULTS[key]
    else:
        default = {"scale": 1.0, "opacity": 1.0, "volume": 1.0, "w": 1.0, "h": 1.0, "size": 5.0,
                   "color": [1.0, 1.0, 1.0], "stroke_color": [0.0, 0.0, 0.0],
                   "stroke": 2.0, "mix": 1.0, **textlayout.DECOR}.get(key, 0.0)
    p = h.get(key, default)
    i = key_at(p, t)
    if i is not None:
        k = p["keys"].pop(i)
        if not p["keys"]:
            h[key] = k[1]
            _settle(c, group)
        return c
    v = curves.value(p, t)
    if curves.is_animated(p):
        p["keys"].append([int(t), v, 0.0, 0.0, 0.0, 0.0])
        p["keys"].sort(key=lambda k: k[0])
    else:
        h[key] = {"keys": [[int(t), v, 0.0, 0.0, 0.0, 0.0]]}
        _settle(c, group)
    return c


def set_easing(proj, clip_id, group, key, t, easing):
    """Shape the curve from the key at t to the next key with a preset."""
    _, c = find(proj, clip_id)
    _check(c, group, key, t)
    p = _holder(c, group).get(key)
    i = key_at(p, t)
    if i is None or i + 1 >= len(p["keys"]):
        raise EditError("needs a keyframe here and another one after it")
    if easing not in EASINGS:
        raise EditError(f"unknown easing {easing}")
    a, b = p["keys"][i], p["keys"][i + 1]
    if curves.discrete(a[1]):
        raise EditError("a choice holds until the next keyframe: it has no curve")
    dt = b[0] - a[0]
    x1, x2 = EASINGS[easing]
    a[4], a[5] = x1 * dt, 0.0                    # handles are flat: ease, not overshoot
    b[2], b[3] = (x2 - 1.0) * dt, 0.0
    return c


def easing_at(p, t):
    """Name of the preset matching the segment that starts at the key at t, if any."""
    i = key_at(p, t)
    if i is None or i + 1 >= len(p["keys"]) or curves.discrete(p["keys"][i][1]):
        return None
    a, b = p["keys"][i], p["keys"][i + 1]
    dt = b[0] - a[0] or 1
    for name, (x1, x2) in EASINGS.items():
        if abs(a[4] - x1 * dt) < 1 and abs(b[2] - (x2 - 1) * dt) < 1 and abs(a[5]) < 1e-9 and abs(b[3]) < 1e-9:
            return name
    return "custom"


def animated_slots(c):
    """[(group, key, parameter)] of every parameter of clip c that has keyframes, wherever it lives (the same group names
    the curve editor uses). Walks the clip's data, not a list of what the panels know, so a kind of keyframe added later
    still gets seen by the timeline's diamonds and the 關鍵幀 panel."""
    out = []

    def walk(group, h):
        for k, v in (h or {}).items():
            if curves.is_animated(v):
                out.append((group, k, v))
    for g in ("transform", "mask", "text", "asset", "params", "camera", "light", "solid", "shade", "viz", "backdrop", "matte_keys"):
        if isinstance(c.get(g), dict):
            walk(g, c[g])
    for k in ("volume", "blend", "fx_through"):
        if curves.is_animated(c.get(k)):
            out.append(("clip", k, c[k]))
    for pid, h in (c.get("places") or {}).items():
        walk("place:" + pid, h)
    for v in textvars.variables(c.get("text") or {}):
        if curves.is_animated(v.get("value")):
            out.append(("tvar:" + v["name"], "value", v["value"]))
    for e in c.get("effects") or []:
        walk("fx:" + e["id"], e.get("params"))
        walk("fxmask:" + e["id"], e.get("mask"))
        if curves.is_animated(e.get("mix")):
            out.append(("fxmix:" + e["id"], "mix", e["mix"]))
        if curves.is_animated(e.get("on")):
            out.append(("fxon:" + e["id"], "on", e["on"]))
        for n, src in (e.get("sources") or {}).items():
            walk(f"fxsrc:{e['id']}:{n}", src)
    for path, e in soundfx.entries(c.get("sound_effects")):
        walk("sfx:" + path, e.get("params"))
    for e in c.get("sound_effects") or ():
        if curves.is_animated(e.get("enabled")):
            out.append(("sfxon:" + e["id"], "enabled", e["enabled"]))
    return out


def key_times(c):
    """Sorted clip-time positions of every keyframe in a clip."""
    return sorted({k[0] for _g, _k, v in animated_slots(c) for k in v["keys"]})


def move_keys_at(proj, clip_id, t_from, t_to):
    """Move every keyframe of a clip at clip time t_from to t_to (the timeline's ◆)."""
    _, c = find(proj, clip_id)
    t_to = int(min(max(t_to, 0), c["duration_us"]))
    moved = 0
    for p in _params(c):
        i = key_at(p, t_from)
        if i is None:
            continue
        if any(j != i and abs(k[0] - t_to) <= KEY_TOL_US for j, k in enumerate(p["keys"])):
            raise EditError("another keyframe is already there")
        p["keys"][i][0] = t_to
        p["keys"].sort(key=lambda k: k[0])
        # keep the bezier handles inside their (new) neighbours
        for j, k in enumerate(p["keys"]):
            prev_dt = k[0] - p["keys"][j - 1][0] if j else 0
            next_dt = p["keys"][j + 1][0] - k[0] if j + 1 < len(p["keys"]) else 0
            k[2] = min(0.0, max(k[2], -prev_dt))
            k[4] = max(0.0, min(k[4], next_dt))
        moved += 1
    if not moved:
        raise EditError("no keyframe there")
    return c


# -- masks ----------------------------------------------------------------------------------------
MASK_KINDS = ("line", "mirror", "circle", "rectangle")
MASKABLE = ("image", "video", "text", "compound", "filter", "group")    # clips that take a mask (not sounds)


def _aspect(c):
    """Width / height of the clip's material, so default circles come out round."""
    if c.get("media", {}).get("width") and c["media"].get("height"):     # (a shape can be 0 wide or high)
        return c["media"]["width"] / c["media"]["height"]
    if c.get("compound"):
        return c["compound"]["width"] / c["compound"]["height"]
    if c.get("text"):
        w, h = textlayout.frame_size(textvars.clip_spec(c, 0, TEXT_ANIM_FIELDS))
        return w / h if w > 0 and h > 0 else 16 / 9
    return 16 / 9


MATTES = ("alpha", "luma")          # what of a compound mask's picture lets the clip through
PICTURE_MASKS = ("compound", "image", "video", "track")   # masks that cut with a picture: a compound's, an image
PICTURE_FIELDS = {"compound": ("compound_id", "t_off"),        # file's, a video's (playing), or what a track of
                  "image": ("image", "img_w", "img_h"),        # the clip's own level shows at that moment
                  "video": ("video", "vid_w", "vid_h", "vid_dur", "t_off"),
                  "track": ("track_id", "trk_w", "trk_h")}


def _new_mask(old, kind, aspect):
    """A mask of `kind` keeping what it can of the old one (shape keyframes too). A 路徑 mask starts over the whole clip
    (its path's nodes lie across that frame) with a rectangle across the middle, or the path it had."""
    if kind == masks.PATH:
        return {"kind": kind, "invert": old.get("invert", False), "cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0, "rotation": 0.0,
                "feather": old.get("feather", 0.0), "paths": old.get("paths") or masks.default_paths(),
                "pth_w": 1000, "pth_h": max(1, round(1000 / max(aspect, 1e-6)))}
    if kind in PICTURE_MASKS:          # a compound's / an image's picture cuts the clip: chosen next
        m = {"kind": kind, "matte": old.get("matte", "alpha"),
             "invert": old.get("invert", False), "cx": old.get("cx", 0.0), "cy": old.get("cy", 0.0),
             "w": old.get("w", 1.0), "h": old.get("h", 1.0), "rotation": old.get("rotation", 0.0),
             "feather": old.get("feather", 0.0)}
        for k in PICTURE_FIELDS[kind]:
            if old.get(k) is not None:
                m[k] = old[k]
        if kind == "compound":
            m.setdefault("compound_id", None)
        return m
    size = {"line": (1.0, 1.0), "mirror": (1.0, 0.3), "circle": (0.5, 0.5 * aspect),
            "rectangle": (0.5, 0.5 * aspect)}[kind]
    line = kind == "line" and not curves.is_animated(old.get("kind"))
    return {"kind": old["kind"] if curves.is_animated(old.get("kind")) else kind,
            "invert": old.get("invert", False), "cx": old.get("cx", 0.0), "cy": old.get("cy", 0.0),
            "w": old.get("w", size[0]) if not line else 1.0,
            "h": old.get("h", size[1]) if not line else 1.0,
            "rotation": old.get("rotation", 0.0), "feather": old.get("feather", 0.0)}


def set_mask(proj, clip_id, kind, t=None):
    """Give a clip a mask of `kind` (keeping its position), or remove it with None. A shape
    with keyframes gets its keyframe at clip time t set (or added), as numbers do."""
    _, c = find(proj, clip_id)
    if c["type"] not in MASKABLE:
        raise EditError("masks go on pictures, videos, texts, compound clips, groups and filters")
    if kind is None:
        c.pop("mask", None)
        return c
    if kind not in MASK_KINDS and kind not in PICTURE_MASKS and kind != masks.PATH:
        raise EditError(f"unknown mask {kind}")
    old = c.get("mask") or {}
    if curves.is_animated(old.get("kind")) and kind not in PICTURE_MASKS and kind != masks.PATH:
        return set_param(proj, clip_id, "mask", "kind", kind, t)
    c["mask"] = _new_mask(dict(old, kind=None) if curves.is_animated(old.get("kind")) else old, kind, _aspect(c))
    if "enabled" in old:                         # (off, or on and off by keyframes)
        c["mask"]["enabled"] = old["enabled"]
    return c


def set_mask_path(proj, clip_id, paths):
    """A new 路徑 mask drawn with the pen: paths [{"nodes": [[x, y, in dx, in dy, out dx, out dy], ...], "closed"}] across the
    whole clip (0 - 1, y down). It replaces the clip's mask (keeping its invert and feather), its frame the whole clip."""
    _, c = find(proj, clip_id)
    if c["type"] not in MASKABLE:
        raise EditError("masks go on pictures, videos, texts, compound clips, groups and filters")
    paths = [{"nodes": [[float(v) for v in n] for n in sub["nodes"]], "closed": bool(sub.get("closed"))}
             for sub in paths if len(sub.get("nodes") or []) >= 2]
    if not paths:
        raise EditError(tr("路徑至少要兩個點"))
    old = c.get("mask") or {}
    c["mask"] = _new_mask(dict(old, paths=None, kind=None) if curves.is_animated(old.get("kind")) else dict(old, paths=None),
                          masks.PATH, _aspect(c))
    c["mask"]["paths"] = paths
    if "enabled" in old:                         # (off, or on and off by keyframes)
        c["mask"]["enabled"] = old["enabled"]
    return c


def set_mask_cut(proj, clip_id, paths, t=None, feather=None, hair=None):
    """AI 去背 of one picture: its subject's `paths` become the clip's 路徑 mask. A mask whose path already has keyframes gets this one
    at clip time t (or the one there changed); otherwise the clip's mask is replaced. feather (the mask's 羽化) is set when given.
    hair: the 髮絲 ({"png", "w", "h"}, matting.hair_png), the soft fringe the path cannot hold, kept in the mask; None: the mask has none
    (a mask that was cut again does not keep the old fringe)."""
    _, c = find(proj, clip_id)
    m = c.get("mask") or {}
    if t is not None and m.get("kind") == masks.PATH and curves.is_animated(m.get("paths")):
        set_param(proj, clip_id, "mask", "paths", [{"nodes": sub["nodes"], "closed": bool(sub.get("closed", True))} for sub in paths], t)
    else:
        set_mask_path(proj, clip_id, paths)
    if feather is not None and not curves.is_animated(c["mask"].get("feather")):
        c["mask"]["feather"] = max(0.0, float(feather))
    c["mask"].pop("hair", None)
    c["mask"].pop("hair_on", None)
    if hair and not curves.is_animated(c["mask"].get("paths")):
        c["mask"]["hair"] = {"png": str(hair["png"]), "w": int(hair["w"]), "h": int(hair["h"])}
    return c


def set_mask_hair(proj, clip_id, on, t=None):
    """Show a 路徑 mask's 髮絲 (the soft fringe AI 去背 made) or not; with keyframes, at clip time t."""
    _, c = find(proj, clip_id)
    m = c.get("mask")
    if not m or not m.get("hair"):
        return c
    return set_param(proj, clip_id, "mask", "hair_on", bool(on), t)


def set_mask_cut_keys(proj, clip_id, frames, feather=None):
    """AI 去背 of a video clip: frames [(clip time us, paths)] become keyframes of the clip's 路徑 mask (every frame the same
    paths with the same numbers of nodes, so the keyframes blend into each other)."""
    frames = sorted(frames, key=lambda f: f[0])
    if not frames:
        raise EditError(tr("沒有可以放的畫面"))
    set_mask_path(proj, clip_id, frames[0][1])
    _, c = find(proj, clip_id)
    c["mask"].pop("paths", None)
    set_keys(proj, clip_id, "mask", "paths", [[t, [{"nodes": sub["nodes"], "closed": bool(sub.get("closed", True))} for sub in paths],
                                                0.0, 0.0, 0.0, 0.0] for t, paths in frames])
    if feather is not None and not curves.is_animated(c["mask"].get("feather")):
        c["mask"]["feather"] = max(0.0, float(feather))
    return c


def mask_compound_fields(c, compound_id, comp):
    """What a compound mask of clip c holds with compound compound_id (its entry comp): the id, and the mask's size - the
    compound's proportions fitted into the clip."""
    if comp is None:
        raise EditError(tr("找不到這個複合片段"))
    a, b = _aspect(c), comp["width"] / comp["height"]      # the clip's material, the compound
    w, h = (1.0, round(a / b, 4)) if b > a else (round(b / a, 4), 1.0)
    return {"compound_id": compound_id, "w": w, "h": h}


def set_mask_compound(proj, clip_id, compound_id=None, comp=None, matte=None, t=None):
    """A compound mask's compound (compound_id, its entry comp: the mask takes the compound's
    proportions, fitted into the clip) and / or what of its picture cuts: "alpha" or "luma" (with keyframes, at
    clip time t)."""
    _, c = find(proj, clip_id)
    m = c.get("mask")
    if not m or m.get("kind") not in PICTURE_MASKS or (compound_id is not None and m.get("kind") != "compound"):
        raise EditError(tr("這個片段的遮罩不是複合片段"))
    if compound_id is not None:
        m.update(mask_compound_fields(c, compound_id, comp))
    if matte is not None:
        set_param(proj, clip_id, "mask", "matte", matte, t)
    return c


def set_mask_track(proj, clip_id, track_id, size):
    """A 軌道 mask's track (of the clip's own level: what it shows at the same moment cuts the
    clip); size: (width, height) of that level's canvas - the mask takes its proportions."""
    t, c = find(proj, clip_id)
    m = c.get("mask")
    if not m or m.get("kind") != "track":
        raise EditError(tr("這個片段的遮罩不是軌道"))
    if not any(track["id"] == track_id for track in project.all_tracks(proj["tracks"])):
        raise EditError(tr("找不到這條軌道"))
    a, b = _aspect(c), size[0] / size[1]
    m.pop("clip_id", None)                     # (the whole track again: mask_by_shape's one clip is let go)
    m.update(track_id=track_id, trk_w=int(size[0]), trk_h=int(size[1]))
    m["w"], m["h"] = (1.0, round(a / b, 4)) if b > a else (round(b / a, 4), 1.0)
    return c


def set_path_follow(proj, clip_id, path_id):
    """路徑跟隨: the clip follows shape / pen path clip path_id (pathfollow.py), starting at its start; None: it stops, and stays
    where the path had it (x / y take that offset). Following begins with x / y as the offset from the path (0, 0)."""
    _, c = find(proj, clip_id)
    if c.get("transform") is None:
        raise EditError(tr("這個片段沒有畫面可以跟隨路徑"))
    tf = c["transform"]
    if path_id is None:
        tf.pop("path_id", None)
        tf.pop("path_progress", None)
        for k in ("path_rotate", "path_loop", "path_reverse", "path_shift"):
            tf.pop(k, None)
        return c
    _, target = find(proj, path_id)
    if not (target.get("asset") and target["asset"].get("family") not in ("solid", "gradient", "empty", "grid")) or path_id == clip_id:
        raise EditError(tr("要跟隨形狀或鋼筆路徑片段"))
    if not tf.get("path_id"):
        tf["x"], tf["y"] = 0.0, 0.0
        if camera.is_clip(c):                                   # (a camera goes on the path itself, depth too)
            tf["z"] = 0.0
        tf.setdefault("path_progress", 0.0)
    tf["path_id"] = path_id
    return c


def set_camera_look_at(proj, clip_id, target_id):
    """對準物件: 相機 object clip_id looks at clip target_id wherever it goes (pathfollow.resolve writes the target); None: it stops, and
    keeps looking where the object is now."""
    _, c = find(proj, clip_id)
    if not camera.is_clip(c):
        raise EditError(tr("只有相機物件可以對準物件"))
    cam = c["camera"]
    if target_id is None:
        cam.pop("look_at", None)
        return c
    if target_id == clip_id:
        raise EditError(tr("相機不能對準自己"))
    _, target = find(proj, target_id)
    if target.get("transform") is None:
        raise EditError(tr("這個片段沒有位置可以對準"))
    cam["look_at"] = target_id
    for k in ("x", "y", "z"):                                   # (a target to look at: the camera is no longer turned by its angles)
        cam.setdefault("t" + k, 0.0)
    return c


def set_text_path(proj, clip_id, path_id):
    """路徑文字: the text clip's words are set along shape / pen path clip path_id (pathfollow.py; textlayout's path_pts), or free
    again with None. Its x / y become the offset from the path's middle."""
    _, c = find(proj, clip_id)
    tx = c.get("text")
    if tx is None:
        raise EditError(tr("只有文字片段可以沿路徑排列"))
    if path_id is None:
        tx.pop("on_path", None)
        for k in ("path_offset",) + tuple(textlayout.PATH):
            tx.pop(k, None)
        return c
    _, target = find(proj, path_id)
    if not (target.get("asset") and target["asset"].get("family") not in ("solid", "gradient", "empty", "grid")):
        raise EditError(tr("要沿著形狀或鋼筆路徑片段排列"))
    if not tx.get("on_path"):
        tf = c.setdefault("transform", {})
        tf["x"], tf["y"] = 0.0, 0.0
        tx.setdefault("path_offset", 0.0)
    tx["on_path"] = path_id
    return c


def mask_by_shape(proj, shape_id, clip_ids, size):
    """用路徑當遮罩: the clips cut by what the shape clip (a pen path or a built-in shape) shows - a 軌道 mask of its track that
    reads that one clip (clip_id), and the shape becomes 只當遮罩 (matte_only) so it is not drawn itself; its track and the
    other clips on it are left as they were. Returns the clips that got the mask."""
    track, shape = find(proj, shape_id)
    if not shape.get("asset"):
        raise EditError(tr("要用內建形狀或鋼筆路徑當遮罩"))
    out = []
    for cid in clip_ids:
        t, c = find(proj, cid)
        if cid == shape_id or c["type"] not in MASKABLE or t is track:
            continue
        set_mask(proj, cid, "track")
        set_mask_track(proj, cid, track["id"], size)
        c["mask"]["clip_id"] = shape_id
        out.append(c)
    if out:
        shape["matte_only"] = True
    return out


def cut_by_shapes(proj, target_id, shape_ids, size):
    """用形狀切開: clip target_id cut into pieces, one for each shape clip of shape_ids - a copy of it on a new track of its own
    above it, cut by that shape (mask_by_shape: the shapes become 只當遮罩). The pieces are ordinary clips, to be moved, turned
    and faded each on its own; in a transition, a copy of a placeholder is still that placeholder (A / B). The clip itself
    stays under them, as it was. Returns the pieces."""
    _track, target = find(proj, target_id)
    shapes = [find(proj, sid)[1] for sid in shape_ids if sid != target_id]
    if not shapes or any(not s_.get("asset") or s_["asset"].get("family") in ("solid", "gradient", "empty", "grid") for s_ in shapes):
        raise EditError(tr("要用內建形狀或鋼筆路徑當遮罩"))
    if target["type"] not in MASKABLE:
        raise EditError(tr("這個片段不能加遮罩"))
    out = []
    for shape in shapes:
        piece = duplicate_moved(_root(proj), proj, [target_id])[0]
        piece["name"] = f"{target.get('name') or ''} · {shape.get('name') or ''}".strip(" ·")
        if not mask_by_shape(proj, shape["id"], [piece["id"]], size):
            raise EditError(tr("要用內建形狀或鋼筆路徑當遮罩"))
        out.append(piece)
    return out


def set_matte_only(proj, clip_id, on):
    """只當遮罩 (matte_only): the clip is not drawn, only read by the 軌道 masks that use it; off: it shows again."""
    _, c = find(proj, clip_id)
    if on:
        c["matte_only"] = True
    else:
        c.pop("matte_only", None)
    return c


def set_mask_enabled(proj, clip_id, on, t=None):
    """Switch a clip's mask on or off, keeping its settings (with keyframes, at clip time t); switching on a clip without
    a mask gives it a rectangle."""
    _, c = find(proj, clip_id)
    if not c.get("mask"):
        if not on:
            return c
        set_mask(proj, clip_id, "rectangle")
    return set_param(proj, clip_id, "mask", "enabled", bool(on), t)


BEAT_DEFAULT = {"on": False, "bpm": 120.0, "offset_us": 0, "div": 1, "meter": 4}
# meter (拍號): beats in a bar - the first beat of every bar gets a longer line; 0: no bars
METERS = (0, 2, 3, 4, 5, 6, 7, 9, 12)
# grid lines per beat: 0.25 / 0.5 a line every 4 / 2 beats (the BPM ÷4 / ÷2: 180 -> 90, the
# BPM itself unchanged), 1 on every beat, 2 / 3 / 4 / 6 the beat split into halves ... sixths
BEAT_DIVS = (0.25, 0.5, 1, 2, 3, 4, 6)
BPM_MIN, BPM_MAX = 1.0, 999.0


def has_sound(c):
    """Whether a clip plays sound of its own: a sound clip, or a video with a sound track."""
    return c.get("type") == "audio" or (c.get("type") == "video" and "volume" in c)


def set_beat(proj, clip_id, **fields):
    """Change a sound clip's BPM grid (on, bpm, offset_us, div); a clip without one gets
    the defaults first. Switching it off keeps the numbers."""
    _, c = find(proj, clip_id)
    if not has_sound(c):
        raise EditError(tr("只有有聲音的片段可以 BPM 對齊"))
    beat = c.setdefault("beat", dict(BEAT_DEFAULT))
    for k, v in fields.items():
        if k not in BEAT_DEFAULT:
            raise EditError(f"unknown beat field {k}")
        if k == "div" and v not in BEAT_DIVS:
            raise EditError(tr("細分只能是 {BEAT_DIVS}").format(BEAT_DIVS=BEAT_DIVS))
        if k == "meter":
            if int(v) not in METERS:
                raise EditError(tr("拍號只能是 {METERS} 拍一小節").format(METERS=METERS))
            beat[k] = int(v)
            continue
        if k == "div":
            v = int(v) if v >= 1 else float(v)
        beat[k] = (bool(v) if k == "on" else v if k == "div" else int(round(v)) if k == "offset_us"
                   else min(BPM_MAX, max(BPM_MIN, float(v))))
    return c


def clear_beat(proj, clip_id):
    """Remove a clip's BPM grid altogether (it is off afterwards)."""
    _, c = find(proj, clip_id)
    c.pop("beat", None)
    return c


def beat_times(c, lo=None, hi=None, beyond=False):
    """Timeline times (us) of the grid lines (beats and their subdivisions) of a clip with
    BPM alignment on, inside the clip (and inside lo..hi when given); with beyond, also the
    line just before its start and the one just after its end."""
    return [t for t, _ in beat_grid(c, lo, hi, beyond=beyond)]


def beat_grid(c, lo=None, hi=None, bars=False, beyond=False):
    """[(time us, d)] of a clip's grid lines: d is the line's place in the beat as the
    denominator of a reduced fraction - 1 on the beat, 2 on the half, 3 / 4 / 6 on thirds,
    quarters, sixths (a grid of every 2 or 4 beats is all on beats); with bars, 0 on the
    first beat of a bar (every meter beats from beat 0). The grid belongs to the sound:
    offset_us is the first beat's time in the source, so trimming or splitting the clip keeps
    it on the music."""
    beat = c.get("beat")
    if not beat or not beat.get("on") or not beat.get("bpm"):
        return []
    if beat.get("points"):
        return _points_grid(c, beat, lo, hi, bars, beyond)
    div = beat.get("div", 1) if beat.get("div", 1) in BEAT_DIVS else 1
    k = project.speed(c)                                 # (the beats are the source's: faster with it)
    period = 60 * US / beat["bpm"] / div / k
    zero = c["start_us"] + (beat.get("offset_us", 0) - c.get("source_start_us", 0)) / k   # timeline time of beat 0
    a, b = c["start_us"], end(c)
    if beyond:
        a, b = a - period, b + period
    if lo is not None:
        a = max(a, lo)
    if hi is not None:
        b = min(b, hi)
    if b < a:
        return []
    k0, k1 = math.ceil((a - zero) / period - 1e-9), math.floor((b - zero) / period + 1e-9)
    meter = int(beat.get("meter", BEAT_DEFAULT["meter"]) or 0) if bars else 0
    if div < 1:
        step = round(1 / div)                            # beats per line
        return [(zero + k * period, 0 if meter and (k * step) % meter == 0 else 1) for k in range(k0, k1 + 1)]
    out = []
    for k in range(k0, k1 + 1):
        d = div // math.gcd(k % div, div)
        out.append((zero + k * period, 0 if meter and d == 1 and (k // div) % meter == 0 else d))
    return out


def _lines(zero, bpm, div, meter, lo, hi, bars):
    """[(time us, d)] of the lines of a grid whose beat 0 is at zero, between lo and hi (d: see beat_grid)."""
    period = 60 * US / bpm / div
    k0, k1 = math.ceil((lo - zero) / period - 1e-9), math.floor((hi - zero) / period + 1e-9)
    meter = int(meter or 0) if bars else 0
    if div < 1:
        step = round(1 / div)
        return [(zero + k * period, 0 if meter and (k * step) % meter == 0 else 1) for k in range(k0, k1 + 1)]
    out = []
    for k in range(k0, k1 + 1):
        d = div // math.gcd(k % div, div)
        out.append((zero + k * period, 0 if meter and d == 1 and (k // div) % meter == 0 else d))
    return out


def beat_points(beat):
    """A grid's change points [{time_us, bpm?, meter?}] in time order (a bad one dropped)."""
    pts = [pt for pt in (beat.get("points") or ()) if isinstance(pt, dict) and "time_us" in pt
           and (pt.get("bpm") or pt.get("meter") is not None)]
    return sorted(pts, key=lambda pt: pt["time_us"])


def beat_segments(beat):
    """The stretches a grid is cut into by its change points (變速點 / 變拍點): [(start, end, bpm, meter, zero)] in the
    sound's time. The first starts at -inf with the grid's own BPM, meter and offset; each point starts a stretch with
    the point's BPM and / or meter (what it does not set goes on from the stretch before) and its own time as beat 0,
    so the beats and the bars begin again there."""
    beat = dict(BEAT_DEFAULT, **beat)
    bpm, meter, zero = beat["bpm"], beat["meter"], beat["offset_us"]
    segs, start = [], -math.inf
    for pt in beat_points(beat):
        segs.append([start, pt["time_us"], bpm, meter, zero])
        start = zero = pt["time_us"]
        bpm = pt.get("bpm") or bpm
        meter = pt["meter"] if pt.get("meter") is not None else meter
    segs.append([start, math.inf, bpm, meter, zero])
    return [tuple(s) for s in segs]


def beat_at(beat, t):
    """(bpm, meter) of a grid at source time t (what a point put there would start from)."""
    for start, end, bpm, meter, _ in beat_segments(beat):
        if start <= t < end:
            return bpm, meter
    return beat.get("bpm", BEAT_DEFAULT["bpm"]), beat.get("meter", BEAT_DEFAULT["meter"])


def source_grid(beat, lo, hi, bars=False):
    """[(time us, d)] of a BPM grid's lines in the sound's own time (the 進階對齊編輯器's), between lo and
    hi: the same lines and d as beat_grid, without a clip, its speed or whether the grid is on. With change
    points each stretch has its own lines (those of one stretch end before the next one's first)."""
    beat = dict(BEAT_DEFAULT, **(beat or {}))
    div = beat["div"] if beat["div"] in BEAT_DIVS else 1
    if not beat_points(beat):
        return _lines(beat["offset_us"], beat["bpm"], div, beat["meter"], lo, hi, bars)
    out = []
    for start, end, bpm, meter, zero in beat_segments(beat):
        a, b = max(lo, start), min(hi, end)
        if b < a:
            continue
        out += [(t, d) for t, d in _lines(zero, bpm, div, meter, a, b, bars) if t < end - 1e-6]
    return out


def _points_grid(c, beat, lo, hi, bars, beyond):
    """beat_grid for a grid with change points: the sound's lines (source_grid) on the timeline."""
    k = project.speed(c)
    ss, start = c.get("source_start_us", 0), c["start_us"]
    to_time = lambda t: start + (t - ss) / k
    to_src = lambda t: ss + (t - start) * k
    a, b = start, end(c)
    div = beat.get("div", 1) if beat.get("div", 1) in BEAT_DIVS else 1
    slowest = max(60 * US / min(seg[2] for seg in beat_segments(beat)) / div, 1.0)    # (a line past either end is within this)
    lines = [(to_time(t), d) for t, d in source_grid(beat, to_src(a) - slowest, to_src(b) + slowest, bars)]
    eps = 1e-6
    inside = [(t, d) for t, d in lines if a - eps <= t <= b + eps]
    if beyond:
        before = [x for x in lines if x[0] < a - eps]
        after = [x for x in lines if x[0] > b + eps]
        inside = before[-1:] + inside + after[:1]
    return [(t, d) for t, d in inside if (lo is None or t >= lo) and (hi is None or t <= hi)]


def _points(proj, clip_id):
    _, c = find(proj, clip_id)
    if not has_sound(c):
        raise EditError(tr("只有有聲音的片段可以 BPM 對齊"))
    return c, c.setdefault("beat", dict(BEAT_DEFAULT))


def _point_fields(bpm, meter):
    out = {}
    if bpm is not None:
        out["bpm"] = min(BPM_MAX, max(BPM_MIN, float(bpm)))
    if meter is not None:
        if int(meter) not in METERS:
            raise EditError(tr("拍號只能是 {METERS} 拍一小節").format(METERS=METERS))
        out["meter"] = int(meter)
    if not out:
        raise EditError(tr("變速點要改 BPM 或拍號"))
    return out


POINT_GAP_US = 1000                                      # two change points are at least this far apart


def add_beat_point(proj, clip_id, time_us, bpm=None, meter=None):
    """A change point at the sound's time time_us: from there the grid has this BPM and / or meter and its beats
    begin again (see beat_segments). Returns the point's index."""
    c, beat = _points(proj, clip_id)
    time_us = int(round(time_us))
    pts = beat.setdefault("points", [])
    if any(abs(p["time_us"] - time_us) < POINT_GAP_US for p in pts):
        raise EditError(tr("這裡已經有變速點了"))
    pts.append(dict(time_us=time_us, **_point_fields(bpm, meter)))
    pts.sort(key=lambda p: p["time_us"])
    return next(i for i, p in enumerate(pts) if p["time_us"] == time_us)


def _point(beat, index):
    pts = beat.get("points") or []
    if not 0 <= index < len(pts):
        raise EditError(tr("沒有這個變速點"))
    return pts, pts[index]


def move_beat_point(proj, clip_id, index, time_us):
    """Move a change point in time; it stays between its neighbours (their order does not change)."""
    c, beat = _points(proj, clip_id)
    pts, pt = _point(beat, index)
    lo = pts[index - 1]["time_us"] + POINT_GAP_US if index else -math.inf
    hi = pts[index + 1]["time_us"] - POINT_GAP_US if index + 1 < len(pts) else math.inf
    pt["time_us"] = int(round(min(max(time_us, lo), hi)))
    return pt


def set_beat_point(proj, clip_id, index, bpm=None, meter=None):
    """What a change point sets: its BPM and / or meter (None: it does not change that)."""
    c, beat = _points(proj, clip_id)
    _, pt = _point(beat, index)
    fields = _point_fields(bpm, meter)
    for k in ("bpm", "meter"):
        pt.pop(k, None)
    pt.update(fields)
    return pt


def remove_beat_point(proj, clip_id, index):
    c, beat = _points(proj, clip_id)
    pts, _ = _point(beat, index)
    del pts[index]
    if not pts:
        beat.pop("points")
    return c


def level_beats(proj):
    """Every beat grid line (us, the level's time) of the level's sound clips with BPM
    alignment on, a group's included, sorted - with the line just past each clip's ends, so
    an edge after a sound's last beat can go on to the next one."""
    out = set()
    for c, s in _level_starts(proj["tracks"]):
        if (c.get("beat") or {}).get("on"):
            off = s - c["start_us"]
            out |= {round(x + off) for x in beat_times(c, beyond=True)}
    return sorted(out)


def beats_for(proj, starts, ids=False):
    """[(name, BPM, [where its beat 0 is, in seconds from each of starts])] of the level's sound clips with BPM alignment on, for
    something that keeps time with one (lfo.py). starts: times of the level in us; a clip that sounds at the first of them comes
    first. Of a grid with change points, the stretch the first of starts is in. ids: each with its clip's id as well, last."""
    out = []
    at = starts[0]
    for c, s in _level_starts(proj["tracks"]):
        got = _beat_at(c, s, at)
        if got is not None:
            bpm, beat0 = got
            out.append((not s <= at < s + c["duration_us"], (c.get("name") or c["id"], bpm, [(beat0 - x) / US for x in starts])
                        + ((c["id"],) if ids else ())))
    return [got for _far, got in sorted(out, key=lambda x: x[0])]


def _beat_at(c, s, at):
    """(BPM, where its beat 0 is) of sound clip c, which starts at s of its level, for something that starts at `at` of it (us); None
    without BPM alignment."""
    beat = c.get("beat") or {}
    if not beat.get("on") or not beat.get("bpm"):
        return None
    k, source = project.speed(c), c.get("source_start_us", 0)
    inside = min(max(at, s), s + c["duration_us"] - 1)
    for a, b, bpm, _meter, zero in beat_segments(beat):
        if a <= source + (inside - s) * k < b:
            return bpm * k, s + (zero - source) / k
    return None


# -- LFOs that keep time with a sound -------------------------------------------------------------
FOLLOWED_BEATS = "beat_follow"          # project key: some LFO of it may have a beat_of (else no edit looks for one)


def note_beats(spec):
    """An LFO's spec is about to be kept in the project: History.do is to look after it when it keeps time with a sound."""
    if spec.get("beat_of") and ROOTS:
        ROOTS[-1][FOLLOWED_BEATS] = True


def _beat_lfos(level, clips):
    """(spec, where its clock starts in the level, us) of every LFO of a level that keeps time with a sound: clips' numbers, LFO nodes
    and sound effects, and those of its tracks, buses and master. clips: _level_starts of it."""
    def of(exprs):
        return [x for x in (exprs or {}).values() if lfo.is_lfo(x) and x.get("beat_of")]

    def chain(h):
        return [x for _path, e in soundfx.entries(h.get("sound_effects")) for x in of(e.get("expr"))]
    for c, s in clips:
        for x in of(c.get("expr")) + chain(c):
            yield x, s
        for e in [*(c.get("effects") or ()), textnodes.of(c.get("text")) or {}]:
            if e.get("graph") and not e.get("vfx"):       # (a VFX Node's graph is shared by clips that start anywhere)
                for node in e["graph"]["nodes"].values():
                    if node.get("type") == nodegraph.LFO and (node.get("lfo") or {}).get("beat_of"):
                        yield node["lfo"], s
    for h in [*level["tracks"], *(level.get("buses") or ()), level.get(soundfx.MASTER) or {}]:
        for x in of(h.get("expr")) + chain(h) + [x for r in h.get("routes") or () for x in of(r.get("expr"))]:
            yield x, 0


def sync_beats(root):
    """Every LFO that keeps time with a sound clip (beat_of) gets the BPM and the beat that clip has now, wherever the two have been
    moved, trimmed or sped up. One whose clip is gone from its level keeps the last ones as its own."""
    if not root.get(FOLLOWED_BEATS):
        return
    levels = list((root.get("compounds") or {}).values()) or [root]
    found, lost, any_left = set(), [], False
    main = root["tracks"]
    for level in levels:
        clips = [(c, s) for c, s in _level_starts(level["tracks"])]
        by = {c["id"]: (c, s) for c, s in clips}
        mine = list(_beat_lfos(level, clips))
        if level["tracks"] is main:                      # (the global parameters': along the project's timeline)
            mine += [(p["lfo"], 0) for p in rack.params(root) if lfo.is_lfo(p.get("lfo")) and p["lfo"].get("beat_of")]
        for spec, at in mine:
            if spec["beat_of"] not in by:
                lost.append(spec)                        # (a group's clip: its sound may be on the level the group is on)
                continue
            found.add(id(spec))
            any_left = True
            got = _beat_at(*by[spec["beat_of"]], at)
            if got is not None:                          # (switched off for now: it goes on as it was)
                spec["bpm"], spec["beat0"] = float(got[0]), (got[1] - at) / US
    for spec in lost:
        if id(spec) not in found:
            spec["beat_of"] = ""
    if not any_left:
        root.pop(FOLLOWED_BEATS, None)


def snap_to_beats(proj, clip_ids):
    """Alt+Q: trim each clip's start and end to the nearest beat grid line (level_beats); the
    end goes to the next line after the start when both would land on one. Edges that move
    in go first, so neighbours make room for the ones that move out. Returns the clips."""
    beats = level_beats(proj)
    if not beats:
        raise EditError(tr("沒有拍子：先在有聲音的片段上開啟 BPM 對齊"))

    def nearest(x):
        i = bisect.bisect_left(beats, x)
        return min(beats[max(0, i - 1):i + 1], key=lambda b: abs(b - x))
    off = lambda c: abs_start(proj, c["id"]) - c["start_us"]     # (a group's clip: its group's start)
    plans = []
    for cid in clip_ids:
        _, c = find(proj, cid)
        s, e = nearest(c["start_us"] + off(c)), nearest(end(c) + off(c))
        if e <= s:
            e = next((b for b in beats if b > s), None)
            if e is None:
                continue
        plans.append((c, s, e))
    # (in the level's time: a group that grows to the left moves its clips' times in it)
    for _ in range(2):                                   # (a second pass: room made by later clips)
        for grow in (False, True):
            for c, s, e in plans:
                if s != c["start_us"] + off(c) and (s < c["start_us"] + off(c)) == grow:
                    trim_start(proj, c["id"], s - off(c))
                if e != end(c) + off(c) and (e > end(c) + off(c)) == grow:
                    trim_end(proj, c["id"], e - off(c))
    return [c for c, _, _ in plans]


TIMED = ("video", "audio", "compound")          # clips with a source time: speed and 凍結幀
SPEED_MIN, SPEED_MAX = 0.01, 100.0


def _timed(c):
    if c["type"] not in TIMED or project.is_static(c):
        raise EditError(tr("只有影片、聲音和複合片段可以調速度或凍結"))


def scale_keys(c, k):
    """Every keyframe's time (and bezier handles) times k: the clip's time stretched."""
    for p in _params(c):
        for key in p["keys"]:
            key[0] = round(key[0] * k)
            for i in (2, 4):
                if len(key) > i:
                    key[i] = round(key[i] * k)


def set_speed(proj, clip_id, value):
    """A clip's plain speed (曲線變速 off): _set_speed."""
    _, c = find(proj, clip_id)
    c.pop("speed_curve", None)
    return _set_speed(proj, clip_id, value)


def _room_after(proj, t, c, want):
    """How long clip c of track t can get when it is to last `want`: up to the next clip of its track and, in a group,
    the group's end - the group grows for it as far as it can itself (as trim_end's)."""
    room = free_range(t, c["start_us"], end(c), ignore=c)[1] - c["start_us"]
    g = group_of(proj, t)
    if g is not None:
        last = c["start_us"] + min(want, room)
        if last > group_end(g):
            _grow_group(proj, g, last)
        room = min(room, group_end(g) - c["start_us"])
    return room


def _set_speed(proj, clip_id, value):
    """A clip's speed: its source plays value times as fast. The clip keeps the same stretch
    of its source, so it gets shorter or longer - as far as the room after it allows (and its
    source lasts); keyframes and fades stretch with it."""
    t, c = find(proj, clip_id)
    _timed(c)
    value = min(SPEED_MAX, max(SPEED_MIN, float(value)))
    old = project.speed(c)
    k = old / value                                      # the clip's new length / its old one
    dur = c["duration_us"] * k
    src_len = source_length(c)
    if src_len is not None and project.frozen(c) is None:
        dur = min(dur, (src_len - c.get("source_start_us", 0)) / value)
    new_dur = int(max(MIN_US, min(dur, _room_after(proj, t, c, dur))))
    scale_keys(c, new_dur / c["duration_us"] if c["duration_us"] else k)
    for f in ("fade_in_us", "fade_out_us"):
        if c.get(f):
            c[f] = int(min(c[f] * k, new_dur))
    c["duration_us"] = new_dur
    if abs(value - 1.0) < 1e-9:
        c.pop("speed", None)
    else:
        c["speed"] = value
    return c


def set_normalize(proj, clip_id, target_db, mode=None):
    """標準化: the clip's sound brought to target_db over the part it plays, on top of its 音量 (normalize.py): its
    peak in dBFS, or in mode "lufs" its loudness in LUFS (mode None: as it was). None turns it off."""
    _, c = find(proj, clip_id)
    if "volume" not in c and c["type"] not in ("audio", "video"):
        raise EditError(tr("這個片段沒有聲音"))
    if target_db is None:
        c.pop("normalize", None)
        return c
    if mode is not None:
        if mode not in ("peak", "lufs"):
            raise EditError(tr("不認得的標準化方式"))
        if mode == "lufs":
            c["normalize_mode"] = "lufs"
        else:
            c.pop("normalize_mode", None)
    c["normalize"] = round(min(0.0, max(-60.0, float(target_db))), 2)
    return c


def _sound_clip(proj, clip_id):
    _, c = find(proj, clip_id)
    if "volume" not in c and c["type"] not in ("audio", "video"):
        raise EditError(tr("這個片段沒有聲音"))
    return c


def set_channels(proj, clip_id, mode):
    """聲道: how the clip's left and right are rearranged (soundfx.CHANNEL_MODES); "normal" clears it."""
    c = _sound_clip(proj, clip_id)
    if mode not in dict(soundfx.CHANNEL_MODES):
        raise EditError(tr("沒有這個聲道選項"))
    if mode == "normal":
        c.pop("channels", None)
    else:
        c["channels"] = mode
    return c


def set_eq(proj, clip_id, values=None, enabled=None, reset=False, t=None):
    """The clip's EQ, the first effect of its chain (soundfx.clip_eq): values {parameter of the 參數等化器: number} written into it (kept
    within each one's limits; ones with keyframes at clip time t), enabled turns it on / off, reset takes it off the chain. There is
    none yet: a new one is put first."""
    c = _sound_clip(proj, clip_id)
    soundfx.take_in_eq(c)
    e = soundfx.clip_eq(c)
    if reset:
        if e is not None:
            c["sound_effects"].pop(0)
            if not c["sound_effects"]:
                del c["sound_effects"]
        return c
    if any(name not in {p["name"] for p in soundfx.EFFECTS["eq"]["params"]} for name in values or ()):
        raise EditError(tr("沒有這個參數"))
    from . import soundedit
    target = ("clip", clip_id)
    if e is None:
        soundedit.add_effect(proj, target, "eq", 0)
        e = c["sound_effects"][0]
    for name, v in (values or {}).items():
        soundedit.set_param(proj, target, e["id"], name, v, t)
    if enabled is not None:
        soundedit.set_enabled(proj, target, e["id"], enabled, t)
    return c


CURVE_DEFAULT = [[0.0, 1.0], [0.25, 1.0], [0.5, 1.0], [0.75, 1.0], [1.0, 1.0]]


def _clean_curve(points, reverse=False):
    """Sorted points from the clip's start to its end, speeds within 0.1 - 10 (with reverse -10 - 10)."""
    lo = -project.CURVE_MAX if reverse else project.CURVE_MIN
    pts = sorted([min(1.0, max(0.0, float(u))), min(project.CURVE_MAX, max(lo, float(s)))]
                 for u, s in points)
    if len(pts) < 2:
        raise EditError(tr("曲線變速至少要兩個點"))
    pts[0][0], pts[-1][0] = 0.0, 1.0                     # (from the clip's start to its end)
    pts = [[round(u, 4), round(s, 4)] for u, s in pts]
    if project.curve_mean(pts) < 0.01:
        raise EditError(tr("曲線變速不能整段都停住"))
    return pts


def set_speed_curve(proj, clip_id, points, reverse=None):
    """曲線變速 on (points: [[u, speed]], None: the curve it has, or a flat one), or off (False:
    it keeps its mean speed as a plain one); reverse (None: as it was) turns 可倒放 on or off - off,
    the speeds under 0.1 come up to 0.1. The clip goes on playing the same part of its source,
    so its length follows the curve (points of a cut clip: along the part it plays, project.curve_shown - that part is then its
    whole curve; its extent, project.curve_table: as far as the room after it
    allows - then it plays less of it); keyframes and fades stretch with it."""
    if isinstance(points, dict):                        # ({points, reverse}: the editor's)
        points, reverse = points.get("points"), points.get("reverse", reverse)
    t, c = find(proj, clip_id)
    _timed(c)
    if points is False:
        c.pop("speed_curve", None)
        return c
    old = c.get("speed_curve")
    if reverse is None:
        reverse = bool((old or {}).get("reverse"))
    span = c["duration_us"] * project.speed(c)          # (the part of the source it plays)
    pts = _clean_curve(points if points is not None else project.curve_shown(c) if (old or {}).get("points") else CURVE_DEFAULT, reverse)
    mean = project.curve_mean(pts)
    new_dur = int(max(MIN_US, min(span / mean, _room_after(proj, t, c, span / mean))))
    scale_keys(c, new_dur / c["duration_us"] if c["duration_us"] else 1.0)
    for f in ("fade_in_us", "fade_out_us"):
        if c.get(f):
            c[f] = int(min(c[f] * new_dur / max(c["duration_us"], 1), new_dur))
    c["duration_us"] = new_dur
    c["speed_curve"] = {"points": pts, "reverse": True} if reverse else {"points": pts}
    c["speed"] = round(mean, 6)
    return c


def set_frame_interp(proj, clip_id, mode):
    """補格: what a video clip shows between two of its frames when it plays slower than its file (project.FRAME_INTERPS)."""
    _, c = find(proj, clip_id)
    if c["type"] != "video":
        raise EditError(tr("只有影片片段可以設定補格"))
    if mode not in project.FRAME_INTERPS:
        raise EditError(tr("沒有這種補格方式"))
    if mode == "nearest":
        c.pop("frame_interp", None)
    else:
        c["frame_interp"] = mode
    return c


def set_keep_fields(proj, clip_id, on):
    """不去交錯: an interlaced video's pictures are shown as the file has them, both fields in one (off: without the comb that leaves).
    For files that say they are interlaced and are not."""
    _, c = find(proj, clip_id)
    if c["type"] != "video" or not c.get("media"):
        raise EditError(tr("只有影片片段可以設定不去交錯"))
    if on:
        c["media"]["keep_fields"] = True
    else:
        c["media"].pop("keep_fields", None)
    return c


def set_keep_pitch(proj, clip_id, on):
    """保持音高: a clip played faster or slower keeps its sound's pitch (off: it follows the speed)."""
    _, c = find(proj, clip_id)
    _timed(c)
    if on:
        c["keep_pitch"] = True
    else:
        c.pop("keep_pitch", None)
    return c


def set_duration_by_speed(proj, clip_id, target_us):
    """目標長度: the speed that makes the clip last target_us, playing the same part of its source
    (as far as the room after it allows - set_speed)."""
    _, c = find(proj, clip_id)
    _timed(c)
    if target_us <= 0:
        raise EditError(tr("長度要大於 0"))
    return set_speed(proj, clip_id, project.speed(c) * c["duration_us"] / float(target_us))


def set_freeze(proj, clip_id, on, src_us=None):
    """凍結幀: hold the clip at source time src_us (default: where it is now held, else its
    first frame) - or let it play again."""
    _, c = find(proj, clip_id)
    _timed(c)
    f = c.setdefault("freeze", {"on": False, "src_us": c.get("source_start_us", 0)})
    f["on"] = bool(on)
    if src_us is not None:
        length = source_length(c)
        f["src_us"] = int(max(0, min(src_us, (length - 1) if length else src_us)))
    if not f["on"] and src_us is None:
        c.pop("freeze", None)
    return c


def mask_media_fields(c, kind, path, width, height, duration_us=None):
    """What an image ("image") or video ("video") mask of clip c holds with the file at path (width x height px; a video
    duration_us long): the file, and the mask's size - the picture's proportions fitted into the clip."""
    if not path or not width or not height:
        raise EditError(tr("找不到這張圖片") if kind == "image" else tr("找不到這個影片"))
    a, b = _aspect(c), width / height
    w, h = (1.0, round(a / b, 4)) if b > a else (round(b / a, 4), 1.0)
    way = {"turn": (upright.look(path, kind == "video") or (0,))[0], "as_stored": False}
    if kind == "image":
        return {"image": path, "img_w": int(width), "img_h": int(height), "w": w, "h": h, **way}
    return {"video": path, "vid_w": int(width), "vid_h": int(height), "vid_dur": int(duration_us or 0), "w": w, "h": h, **way}


def set_mask_image(proj, clip_id, path, width, height):
    """An image mask's picture: the file at path (width x height px); the mask takes its
    proportions, fitted into the clip."""
    _, c = find(proj, clip_id)
    m = c.get("mask")
    if not m or m.get("kind") != "image":
        raise EditError(tr("這個片段的遮罩不是圖片"))
    m.update(mask_media_fields(c, "image", path, width, height))
    return c


def set_mask_video(proj, clip_id, path, width, height, duration_us):
    """A video mask's video: the file at path (width x height px, duration_us long); the mask
    takes its proportions, fitted into the clip, and plays it from its start (t_off)."""
    _, c = find(proj, clip_id)
    m = c.get("mask")
    if not m or m.get("kind") != "video":
        raise EditError(tr("這個片段的遮罩不是影片"))
    m.update(mask_media_fields(c, "video", path, width, height, duration_us))
    return c


def set_mask_offset(proj, clip_id, t_off):
    """編輯區域: which part of a (live) compound mask's compound, or a video mask's video, plays -
    its time at the clip's start (us; it plays on from there with the clip)."""
    _, c = find(proj, clip_id)
    m = c.get("mask")
    if not m or m.get("kind") not in ("compound", "video"):
        raise EditError(tr("這個片段的遮罩不是複合片段或影片"))
    t_off = int(round(t_off))
    if t_off:
        m["t_off"] = t_off
    else:
        m.pop("t_off", None)
    return c


# -- groups (群組) ----------------------------------------------------------------------------------
GROUP_MATTE_DEFAULT = project.GROUP_MATTE_DEFAULT


def _heard(clips):
    """Whether any of the clips may make a sound (what a track does to its sound matters to them)."""
    return any(c["type"] in ("audio", "video", "compound", "group") for c in clips)


def _sounds_in(tracks):
    """Whether any clip on these tracks makes a sound, those in groups too (a group of pictures does not)."""
    return any(_sounds_in(c["tracks"]) if project.is_group(c) else _heard([c]) for t in tracks for c in t["clips"])


# What a track does to the sound of its clips, while they are in a group, is in one place at a time:
#   靜音, 推桿, 聲像 and its effects (_channel) go with the clips. They are moved into the group's track, and back out of it; a track
#   left empty has none of them any more. One with more clips on it, or that other tracks send into (_fed), keeps its own for those, and
#   the group has a copy.
#   獨奏 and the buses are the level's: never on a track in a group. 獨奏 is on the track the group is on - all of the group is heard then -
#   and on each of its clips' when it is taken apart; a group goes out as its own track does, and each of its clips' tracks keeps its buses.
#   The LFOs and expressions of a fader (expr) stay on their track: they count its level's time.
# One sound in a group that is on its own track: all stays there. ("home", "made_for": make_group.)
def _channel(t):
    """What track t does to the sound of the clips on it (靜音, 推桿, 聲像, its effects), a copy: {} when nothing."""
    out = {k: copy.deepcopy(t[k]) for k in ("muted", "sound_effects") if t.get(k)}
    out.update((k, copy.deepcopy(t[k])) for k, plain in (("gain", 1.0), ("pan", 0.0)) if t.get(k, plain) != plain)
    return out


def _way_out(t):
    """Where track t sends its sound (buses), as it holds it, a copy: {} when straight into the master."""
    return {k: copy.deepcopy(t[k]) for k in ("routes", "output", "sends") if k in t}


def _clear_channel(t):
    """Track t does nothing to the sound any more: what it did (_channel) was moved."""
    for k in _channel(t):
        t.pop(k)


def _fed(level, t):
    """Whether the sound of another track or bus of the level goes through track t (not one in a group: nothing is sent into those)."""
    from . import soundedit
    return any(x is t for x in level["tracks"]) and any(
        r.get("to") == t["id"] for x in soundedit.channels(level).values() if x is not t for r in soundfx.routes_of(x))


def _free(level, t):
    """Whether what track t does to the sound is for no one."""
    return not t["clips"] and not _fed(level, t)


def _takes(level, home, own, alone, host=None):
    """Whether what is heard through own (and soloed or not: alone) can be on track home: it does just that for what it has, or is
    free and as it was left. host: the track their group was on, what it does is in own."""
    if not _free(level, home):
        return _channel(home) == own and bool(home.get("solo")) == alone
    return home is host or _channel(home) in ({}, own)


def _hand_over(level, home, own, alone):
    """Track home (_takes()) does to the sound what own says; before the clips are on it."""
    if not _free(level, home):                                   # (it does)
        return
    _clear_channel(home)
    home.update(own)
    if alone:
        home["solo"] = True


def _out_of(g, t, at_us, sounds=True):
    """[(how what is heard on track ct goes through it and the group's own track t, soloed or not)] for each track ct of group g, in the
    time of t's level, where the group starts at at_us; None for one without a sound. sounds: whether the level has any (without, a group
    of pictures counts as one, as ever)."""
    host, inside, out = _channel(t), any(ct.get("solo") for ct in g["tracks"]), []
    for ct in g["tracks"]:
        own = None
        if _heard(ct["clips"]) and (_sounds_in([ct]) or not sounds):
            own = _channel(ct)
            _retime_channel(own, g.get("source_start_us", 0) if g.get("compound_id") else 0, 1.0, at_us)
            own = _channels_joined(own, host, _sounds_in([ct])), bool(t.get("solo")) and bool(ct.get("solo") or not inside)
        out.append(own)
    return out


def _in_groups(level):
    """[(track in a group, [(the tracks that the one the group is on is one of, that one, the group)] from the outermost group in)] of every
    track in the groups of the level, those in others too, and in what was one (a group made a compound clip: 自己的大小)."""
    out = []

    def walk(holder, path):
        for t in holder:
            for c in t["clips"]:
                inner = (c.get("compound") or c).get("tracks") or ()
                if any("home" in ct for ct in inner) and len(path) < 16:
                    here = path + [(holder, t, c)]
                    out.extend((ct, here) for ct in inner)
                    walk(inner, here)
    walk(level["tracks"], [])
    return out


def _through(ct, path, k, start_us=None, host=True):
    """What is done to the sound of track ct in a group (path: _in_groups()) up to the level of path[k], in that one's time. start_us: as if
    that level's group began then; host: with what the track that one is on does."""
    own, sounds = _channel(ct), not ct["clips"] or _sounds_in([ct])
    for n in reversed(range(k, len(path))):
        _, t, g = path[n]
        _retime_channel(own, g.get("source_start_us", 0), project.speed(g), g["start_us"] if n > k or start_us is None else start_us)
        if (n > k or host) and (not sounds or _joins(own, _channel(t))):          # (two that cannot be one: it keeps what it did itself)
            own = _channels_joined(own, _channel(t), sounds)
    return own


def _homeward(ct, path):
    """[(k, track)]: the track that what is on ct came from, one of path[k]'s level, then the one that what was on that came from..."""
    out, want = [], ct.get("home")
    for k in reversed(range(len(path))):
        home = next((x for x in path[k][0] if x["id"] == want), None)
        if home is not None:
            out.append((k, home))
            want = home.get("home")
    return out


def _does(t):
    """What _given_back() may change of track t, a copy."""
    return dict(_channel(t), **({"solo": True} if t.get("solo") else {}))


def _noted(level):
    """The dict with "given_back": {track id: what _given_back() changed of that track of the level}, for _take_back(): {"for": [the ids of
    the groups that were deleted], "was": _does() before, "now": and after, None when it was the group's own and went with it, 獨奏 too}. The compound
    that holds the tracks, so an undo takes it along; not in a file (project.save): what is on the clipboard is not from there."""
    return (level.get("compounds") or {}).get(level.get("active_timeline"), level)


def _take_back(level, g, copied, was, others):
    """Group g was pasted, a copy of the one with the id copied (was: {new id: old one} of what is in it). What _given_back() did to the
    tracks as that one was deleted since is undone: what it gave to those its clips came from is in the group again, or the group would
    go through it twice; the one it is on is soloed as it was. Only that (_noted), and not of a track that was changed since. Nothing was
    given back for what other clips show, on the level or a timeline (others: the ids of the compounds)."""
    notes, t = _noted(level).get("given_back"), find(level, g["id"])[0]
    if not notes:
        return
    ids, tracks = {copied}, [t]
    for ct, path in _in_groups(level):
        if path[0][2] is g and project.ref_of(path[-1][2]) not in others:
            ids |= {was.get(x["id"], x["id"]) for _, _, x in path[1:]}
            tracks += [home for k, home in _homeward(ct, path)[-1:] if not k]
    for x in tracks:
        note = notes.get(x["id"])
        if note and ids & set(note["for"]) and _does(x) == note["now"] and not _heard(c for c in x["clips"] if c is not g) and not _fed(level, x):
            _clear_channel(x)
            alone = x.pop("solo", False) and not note["was"].get("solo")
            x.update(copy.deepcopy(note["was"]))
            if alone:
                t["solo"] = True
            del notes[x["id"]]
    for tid in [tid for tid, note in notes.items() if note["now"] is None and copied in note["for"]]:
        del notes[tid]
        if not _heard(c for c in t["clips"] if c is not g):
            t["solo"] = True


@contextmanager
def _given_back(level, root=None, apart=False):
    """Whatever is deleted in here, and however: when a track in a group is gone, and what was heard on it with it, the track it came from -
    empty and as it was left - does to the sound again what was done to it there, as ungroup() would have it. Not while another clip
    shows the same content: the settings are in that. A track made for a group goes with it (apart: ungroup() sees to that one itself)."""
    lent = []
    for ct, path in _in_groups(level):
        if _heard(ct["clips"]) or _channel(ct) or ct["kind"] == "audio":
            inside = any(x.get("solo") for x in (path[-1][2].get("compound") or path[-1][2])["tracks"])
            alone = bool(path[0][1].get("solo")) and bool(ct.get("solo") or not inside)
            homes = [(k, home, _through(ct, path, k), alone and not k) for k, home in _homeward(ct, path)]
            wait = [(n, path[n][1], _through(ct, path, n)) for n in reversed(range(1, len(path)))]
            lent.append((path, [c["id"] for c in ct["clips"]], homes, wait))
    groups = {id(g): (holder, t, g) for path, *_ in lent for holder, t, g in path}
    yield
    if not lent:
        return
    before = [(t, _does(t)) for t in level["tracks"]]
    here = list(project.walk_clips(level["tracks"]))
    ids = {c["id"] for c in here}
    shown = {project.ref_of(c) for c in here} | {kid for kid, uses in project.compound_uses(root or _root(level)).items() if uses}
    gone = [] if apart else [(holder, t, g) for holder, t, g in groups.values()
                             if project.ref_of(g) not in shown and not any(c["id"] == g["id"] for c in t["clips"])]
    given, soloed = [], []                                       # (soloed: (the groups it was in, the track that is soloed for it))
    def later(one):                                              # (after one a sound was on; a group shown more than once: as on the track it was made on)
        _, t, g = one[0][0]
        return not one[1], t.get("made_for") != g["id"] and not any(ct.get("home") == t["id"] for ct in (g.get("compound") or g)["tracks"])
    for path, clips, homes, wait in sorted(lent, key=later):
        if project.ref_of(path[-1][2]) in shown or any(i in ids for i in clips):          # (it is there; its clips are, with what it did)
            continue
        back = []
        for k, home, own, alone in homes:
            if project.ref_of(path[k - 1][2]) in shown if k else any(x is home for x in level["tracks"]):
                if k and _channel(home):                         # (one in a group that still has them, for what is on it)
                    break
                if _takes(level, home, own, alone, None if any(home is x for x in given) else path[k][1]):
                    back.append((home, own, alone))
        if back:                                                 # (the outermost one: there they are to be seen)
            _hand_over(level, *back[-1])
            given.append(back[-1][0])
            if back[-1][2]:
                soloed.append(([g for _, _, g in path], back[-1][0]))
        elif homes and any(any(c is g for c in homes[-1][1]["clips"]) for _, _, g in path):       # (the group round it is on that one: till that goes)
            for n, t, own in wait:
                if project.ref_of(path[n - 1][2]) in shown and _free(level, t) and _takes(level, t, own, False, t):
                    _hand_over(level, t, own, False)
                    t["home"] = homes[-1][1]["id"]
                    break
    for holder, t, g in gone:
        if t.get("solo") and not _heard(t["clips"]) and not _fed(level, t) and not any(home is t for _, home in soloed) \
                and any(x is g for groups, _ in soloed for x in groups):         # (獨奏 went back: else it stays, as when a clip is deleted)
            t.pop("solo")
        if t.get("made_for") == g["id"] and _free(level, t) and not _channel(t) and any(x is t for x in holder):
            holder.remove(t)
    for t, had in before if not apart else ():
        there, back = any(x is t for x in level["tracks"]), [g for groups, _ in soloed for g in groups]
        of = {g["id"] for path, _, homes, _ in lent for _, _, g in path if g["id"] not in ids
              and (path[0][1] is t or any(home is t for _, home, *_ in homes))}
        if _does(t) != had if there else had.get("solo") and not any(path[0][1] is t and any(path[0][2] is g for g in back) for path, *_ in lent):
            _noted(level).setdefault("given_back", {})[t["id"]] = {"for": sorted(of), "was": had, "now": _does(t) if there else None}


def _balance(pan):
    """A 聲像 as an effect, 左右平衡: that does just the same to the sound, keyframes too. (Its id says what it does: made twice of the same
    it is the same.)"""
    keyed = curves.is_animated(pan)
    of = json.dumps([k[1:] for k in pan["keys"]] if keyed else pan)
    e = soundfx.new_effect("balance", "e" + hashlib.md5(of.encode()).hexdigest()[:8])
    e["params"]["bal"] = dict(pan, keys=[[k[0], k[1] * 100, k[2], k[3] * 100, k[4], k[5] * 100] for k in pan["keys"]]) if keyed else pan * 100
    return e


def _channels_joined(inner, outer, sounds=True):
    """Two tracks' _channel() one after the other, as one: the sound goes through inner's, then through outer's. Of two 聲像 inner's is an
    effect then (_balance). Refused when it cannot be just the same (_joins). sounds: whether there is one that goes through them (a group of
    pictures: none is changed, and nothing refused, for it)."""
    if sounds and not _joins(inner, outer):
        raise EditError(tr("群組裡外的推桿都有動畫，沒辦法合成一樣的：先拿掉其中一邊的關鍵幀"))
    out = dict(outer, **inner)
    if "gain" in inner and "gain" in outer:
        out["gain"] = _gains_product(inner["gain"], outer["gain"], sounds)
    chain = list(inner.get("sound_effects", ()))
    if sounds and "pan" in inner and "pan" in outer:
        out["pan"] = outer["pan"]
        chain.append(_balance(inner["pan"]))
    chain += outer.get("sound_effects", ())
    if chain:
        ids = set()
        for n, e in enumerate(chain):                              # (each has an id of its own in a chain: the engine goes by it)
            if e["id"] in ids:
                chain[n] = e = dict(e, id=e["id"] + next(x for x in map(str, range(2, 99)) if e["id"] + x not in ids))
            ids.add(e["id"])
        out["sound_effects"] = chain
    if "muted" in inner and "muted" in outer:
        a, b = inner["muted"], outer["muted"]
        if curves.is_animated(a) and curves.is_animated(b):
            out["muted"] = {"keys": [[t, curves.on(a, t) or curves.on(b, t), 0.0, 0.0, 0.0, 0.0] for t in sorted({k[0] for m in (a, b) for k in m["keys"]})]}
        else:
            out["muted"] = b if curves.is_animated(a) else a       # (one is off all along)
    return out


def _channel_out(level, track, c, but=(), inside=()):
    """What is done to the sound of clip c on `track` by it and the tracks the groups round it (inside: group_of) are on, in the level's
    time; but: not by these (tracks)."""
    out, sounds = {}, _sounds_in([{"clips": [c]}])
    while True:
        if not any(track is x for x in but):
            out = _channels_joined(out, _channel(track), sounds)
        g = group_of(level, track, inside)
        if g is None:
            return out
        _retime_channel(out, g.get("source_start_us", 0), 1.0, g["start_us"])
        track = find(level, g["id"])[0]


def _topmost(loud):
    """The one of these tracks a group's own new track sends its sound out as."""
    return next((t for t in reversed(loud) if t["kind"] == "video"), loud[0])


def _tell(told, tracks, host):
    """What a group does to the sound of tracks that the user will not see, now that it is on host: told["bus"], where all of it goes when
    some of them went elsewhere, and told["expr"], when a fader of one follows something."""
    if told is None:
        return
    out = soundfx.routes_of(host)
    if any(soundfx.routes_of(t) != out for t in tracks):
        told["bus"] = [r["to"] for r in out]
    if any(t.get("expr") for t in (*tracks, host)):
        told["expr"] = True


def make_group(root, level, clip_ids, told=None):
    """Put clips of the open level into a new group (Ctrl+G) and return it: it spans them, sits on the topmost picture
    track they used (or a new one above it when that has no room; with only sounds, a new top picture track), and the
    tracks they were on come along, in order - their clips keep their places on the canvas and in time. Sounds come
    along on sound tracks of the group (version 6). What was on a hidden track stays hidden: its track in the group is - or, when
    all of the pictures are, the group's own - and what a track does to its sound goes along (see _channel). Which track
    each came from ("home") and that a new one was made for the group ("made_for") is kept for ungroup(), not in a KiaseDesign document
    (it has pages). told: a dict that gets what the user is to be told of the sound - "moved" (settings went into the group), "solo" (all
    of the group is heard, not all of it was), "bus" and "expr" (_tell). It turns and scales about the middle of what shows in it at the playhead (grouppivot.py)."""
    from . import grouppivot
    picked = [find(level, cid) for cid in dict.fromkeys(clip_ids)]
    if not picked:
        raise EditError(tr("先選取要放進群組的片段"))
    owners = {id(group_of(level, t)) for t, _ in picked}
    if len(owners) > 1:
        raise EditError(tr("選取的片段在不同的群組裡"))
    outer = group_of(level, picked[0][0])
    holder = outer["tracks"] if outer is not None else level["tracks"]
    ids = {c["id"] for _, c in picked}
    _sever(level, ids)
    layoutrun.let_go(root, level, ids)
    s0 = min(c["start_us"] for _, c in picked)
    span = max(end(c) for _, c in picked) - s0
    used = [t for t in holder if any(t is tt for tt, _ in picked)]           # bottom first
    pics = [t for t in used if t["kind"] == "video"]
    dark = bool(pics) and all(t.get("hidden") for t in pics)
    loud = [t for t in used if _heard(c for c in t["clips"] if c["id"] in ids)]
    top = next((t for t in reversed(pics) if bool(t.get("hidden")) == dark), None)
    solo = [bool(t.get("solo")) for t in loud] if outer is None else []
    alone = len(loud) == 1 and loud[0] is top
    other = not any(t is top for t in loud) and _sounds_in([{"clips": [c for _, c in picked]}])      # (a picture's: what it does is not for them)
    if top is not None and loud and not alone and (other or any(c["id"] not in ids for c in top["clips"]) or _fed(level, top)) \
            and (_channel(top) or bool(top.get("solo")) != any(solo)
                 or other and (top.get("expr") or soundfx.routes_of(top) != soundfx.routes_of(_topmost(loud)))):
        top = None                                             # (what stays on it keeps what it does)
    if top is not None and free_range(dict(top, clips=[c for c in top["clips"] if c["id"] not in ids]), s0, s0 + span) is None:
        top = None
    alone = alone and top is not None
    inner, back, moved_in = [], "pages" not in root, False
    for t in used:
        moved = [c for c in t["clips"] if c["id"] in ids]
        t["clips"] = [c for c in t["clips"] if c["id"] not in ids]
        for c in moved:
            c["start_us"] -= s0
        own = _channel(t) if not alone and any(t is x for x in loud) else {}
        if own and _free(level, t):
            _clear_channel(t)
            moved_in = True
        _retime_channel(own, s0, 1.0, 0)
        inner.append({"id": "g" + uuid.uuid4().hex[:8], "kind": t["kind"], "name": t.get("name") or t["kind"],
                      "clips": moved, **own, **({"hidden": True} if t["kind"] == "video" and t.get("hidden") and not dark else {}),
                      **({"home": t["id"]} if back else {})})
    n = sum(1 for c in project.walk_clips(level["tracks"]) if project.is_group(c)) + 1
    group = {"id": new_clip_id(), "type": "group", "name": tr("群組 {n}").format(n=n), "start_us": int(s0), "duration_us": int(span),
             "source_start_us": 0, "tracks": inner, "matte": dict(GROUP_MATTE_DEFAULT),
             "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
    if top is None:                                            # (above the topmost picture track it used, else on top of the pictures)
        at = holder.index(pics[-1]) + 1 if pics else next((i for i, x in enumerate(holder) if x["kind"] == "audio"), len(holder))
        n = sum(1 for t in holder if t["kind"] == "video") + 1
        top = {"id": "g" + uuid.uuid4().hex[:8] if outer is not None else new_track_id(level), "kind": "video",
               "name": f"video {n}", "clips": [], **({"hidden": True} if dark else {}),
               **(_way_out(_topmost(loud)) if loud else {}),
               **({"made_for": group["id"]} if back else {})}
        holder.insert(at, top)
    if any(solo):
        for t in loud:
            if _free(level, t):
                t.pop("solo", None)
        top["solo"] = True
    if told is not None and not alone:
        told.update({k: True for k, on in (("moved", moved_in), ("solo", any(solo) and not all(solo))) if on})
        _tell(told, loud, top) if loud else None
    top["clips"].append(group)
    _sort(top)
    project.link(root)
    return grouppivot.place(root, level, group["id"])


def _in_content(own, g):
    """_channel() of the track group g is on, in the time of what g shows."""
    own = copy.deepcopy(own)
    _retime_channel(own, g["start_us"], 1.0, g.get("source_start_us", 0))
    return own


def _shown_beside(root, tracks, g):
    """Whether the content of group g is shown anywhere but on these tracks."""
    here = {id(k) for t in tracks for k in t["clips"]}
    return any(id(u) not in here for _tl, _path, u in project.compound_uses(root).get(g["compound_id"], ()))


def _joins(inner, outer):
    """Whether _channels_joined() can be just what the two do one after the other: not of two faders that both move at a time, one of them
    not in a straight line (_product), nor of two 靜音 with keyframes that go on by themselves."""
    a, b = inner.get("gain"), outer.get("gain")
    if curves.is_animated(a) and curves.is_animated(b) and _product(a, b) is None:
        return False
    a, b = inner.get("muted"), outer.get("muted")
    return not (curves.is_animated(a) and curves.is_animated(b) and (a.get("extrap") or b.get("extrap")))


def _off_its_track(root, level, holder, g, leaving=(), back=True):
    """A sound is about to come into group g from elsewhere: what the track g is on does (_channel) is not for it. It goes to the tracks in
    g that have a sound, and leaves that track; one that has to keep it - for other clips (leaving: not these), for what is sent into it,
    or as g has no sound that could take it along - stays as it is, and g gets a new track over it, which remembers that ("stood":
    _on_its_track). What is in g is in its copies too: they leave their tracks as g does, and when one is on a track that does something
    else, nothing is changed - the sound that comes in then goes through the track, or the others would be heard differently."""
    t = find(level, g["id"])[0]
    if not _channel(t):
        return False
    kid, inner = g["compound_id"], [ct for ct in g["tracks"] if _sounds_in([ct])]
    was, tracks = {ct["id"]: _channel(ct) for ct in inner}, [t]
    if inner:
        own = _in_content(_channel(t), g)
        tracks = [x for x in holder if any(project.ref_of(k) == kid for k in x["clips"])]
        if _shown_beside(root, tracks, g) or any(_in_content(_channel(x), k) != own for x in tracks for k in x["clips"] if project.ref_of(k) == kid):
            return False
        was_joined = {i: _channels_joined(x, own) for i, x in was.items()}                      # (refused before anything changes)
    for x in tracks:
        mine = [k for k in x["clips"] if project.ref_of(k) == kid]
        if inner and not _fed(level, x) and all(any(k is m for m in mine) or id(k) in leaving for k in x["clips"]):
            _clear_channel(x)
            continue
        nested = not any(x is y for y in level["tracks"])
        new = {"id": "g" + uuid.uuid4().hex[:8] if nested else new_track_id(level), "kind": "video",
               "name": f"video {sum(1 for y in holder if y['kind'] == 'video') + 1}", "clips": mine, **_way_out(x),
               **{k: True for k in ("hidden", "solo") if x.get(k)},
               **({"made_for": (g if x is t else mine[0])["id"], "stood": {"on": x["id"], "solo": bool(x.get("solo")), "was": was}} if back else {})}
        x["clips"] = [k for k in x["clips"] if not any(k is m for m in mine)]
        holder.insert(next(i for i, y in enumerate(holder) if y is x) + 1, new)
        if _free(level, x):
            x.pop("solo", None)
    for ct in inner:
        _clear_channel(ct)
        ct.update(was_joined[ct["id"]])
    return bool(inner)


def _on_its_track(root, level, holder, g):
    """A sound was taken out of group g: when g was put on a track of its own for one (_off_its_track) and nothing else needs that now, it
    is on the one it stood on again, and that does to its sound what it did."""
    t = find(level, g["id"])[0]
    stood, inner = t.get("stood") or {}, [ct for ct in g["tracks"] if _sounds_in([ct])]
    old = next((x for x in holder if x["id"] == stood.get("on")), None)
    if old is None or t.get("made_for") != g["id"] or _channel(t) or _fed(level, t) or inner and bool(t.get("solo")) != stood["solo"] \
            or not _free(level, old) and bool(old.get("solo")) != stood["solo"] or inner and _shown_beside(root, [t], g):
        return
    own = _in_content(_channel(old), g)
    if any(ct["id"] not in stood["was"] or not _joins(stood["was"][ct["id"]], own)
           or _channels_joined(stood["was"][ct["id"]], own) != _channel(ct) for ct in inner) \
            or any(project.ref_of(k) != g["compound_id"] or free_range(old, k["start_us"], end(k)) is None for k in t["clips"]):
        return
    for ct in inner:
        _clear_channel(ct)
        ct.update(copy.deepcopy(stood["was"][ct["id"]]))
    if stood["solo"]:
        old["solo"] = True
    old["clips"] += t["clips"]
    _sort(old)
    holder.remove(t)


def _homes(holder, g):
    """{index of a track in group g: the track of holder its clips came from}, of those that are there."""
    by = {x["id"]: x for x in holder}
    return {i: by[ct["home"]] for i, ct in enumerate(g["tracks"]) if ct.get("home") in by}


def ungroup(root, level, group_id):
    """Take a group's clips out of it (Ctrl+Shift+G): back onto the tracks they came from when that changes nothing that is seen or
    heard (the track made for the group goes, when nothing else is on it), else onto tracks of the level around the
    group's (one of their kind with room, going up from it, else a new one above; hidden ones on a hidden one), at the same
    times, with the group's position, scale and opacity folded into theirs. A turned group,
    or one whose transform has keyframes, is refused (that cannot be folded in exactly). Its content is a compound: the
    clips of the part it shows come out (copies when other clips still show the compound, else the very clips, and the
    compound goes)."""
    with _given_back(level, root, True):                         # (of a track in it whose sound was deleted before)
        return _ungroup(root, level, group_id)


def _ungroup(root, level, group_id):
    """ungroup()'s work."""
    t, g = find(level, group_id)
    if not project.is_group(g):
        raise EditError(tr("這不是群組"))
    from . import parenting
    for inside in [k for ct in g["tracks"] for k in ct["clips"] if k.get("parent")]:     # (the group's place is folded into each: unbound first)
        parenting.bind(g["tracks"], inside["id"], None, inside["start_us"], *_canvas(level))
    _sever(level, [group_id])
    laid = layoutrun.places(root, level, group_id)               # (自動排版: where its layers are seen now)
    kid = g.get("compound_id")
    if kid:
        ss, shown = g.get("source_start_us", 0), g["duration_us"]
        # (every clip that shows it, wherever it is: also in a compound no timeline reaches - a deleted group's, a copy's -
        # which project.link links all the same; compound_uses starts from the timelines and would miss it)
        others = any(project.ref_of(k) == kid and k is not g for k in project.all_clips(root))
        tracks = []
        for ct in g["tracks"]:                                   # (what it shows of its content)
            clips = [k for k in ct["clips"] if k["start_us"] < ss + shown and end(k) > ss]
            was = [k["id"] for k in clips]
            if others:                                           # (the compound stays for them: copies come out)
                clips = [dict(copy.deepcopy(project.unlinked(k)), id=new_clip_id()) for k in clips]
                for k in clips:
                    _reid(k)
                    if "compound_id" in k:                       # (a copied group shows its compound at once: the
                        project.link_clip(root["compounds"], k)  # level is walked below, group_of wants its tracks)
            for k, old in zip(clips, was):
                if "base" in (k.get("layout") or {}):
                    layoutrun.release(k, laid.get(old), _canvas(level)[1])
                k["start_us"] -= ss
            tracks.append(dict(ct, clips=clips))
        g = dict(g, tracks=tracks)
        t["clips"][t["clips"].index(next(k for k in t["clips"] if k["id"] == group_id))] = g
        if not others:
            root["compounds"].pop(kid, None)
    tf = g.get("transform") or {}
    if any(curves.is_animated(v) for v in tf.values()) or abs(curves.value(tf.get("rotation", 0.0), 0)) > 1e-9 \
            or tf.get("flip_h") or tf.get("flip_v"):
        raise EditError(tr("群組有旋轉或關鍵幀動畫：先把它們歸零再解散"))
    gs = float(tf.get("scale", 1.0))
    gsy = float(tf.get("scale_y", gs))
    gx, gy = _placed(tf, gs, gsy)
    go = float(tf.get("opacity", 1.0))
    outer = group_of(level, t)
    holder = outer["tracks"] if outer is not None else level["tracks"]
    moves = {id(k): project.anchored(g, ct, k["start_us"]) for ct in g["tracks"] for k in ct["clips"]}
    t["clips"].remove(g)
    at, low = holder.index(t), 0                                 # (low: none of the next goes under this)
    homes, ways = _homes(holder, g), _out_of(g, t, g["start_us"], _sounds_in(level["tracks"]) or _sounds_in(g["tracks"]))         # (what is heard: through its track in it, then the group's own)
    out = []
    for i, ct in enumerate(g["tracks"]):                         # bottom first: each goes above the last
        for k in ct["clips"]:
            k["start_us"] += g["start_us"]
            ktf = k.get("transform")
            if ktf is not None:
                ax, ay = moves[id(k)]                            # (中心點跟隨最下層物件: folded in)
                ptf = project.placed_tf(k, 0, *_canvas(level))
                kpx, kpy = _pivot(ptf)                           # (its own 中心點 scales with it)
                kax, kay = _anchor(ptf)                          # (its own 錨點 does not: x / y place it)
                ktf["x"] = _map_value(ktf.get("x", 0.0), lambda v: gx + gs * (v + ax) + (gs - 1) * kpx + (1 - gs) * kax)
                ktf["y"] = _map_value(ktf.get("y", 0.0), lambda v: gy + gsy * (v + ay) + (gsy - 1) * kpy + (1 - gsy) * kay)
                sx = ktf.get("scale", 1.0)
                if "scale_y" in ktf or abs(gs - gsy) > 1e-9:
                    ktf["scale_y"] = _map_value(ktf.get("scale_y", sx), lambda v: v * gsy)
                ktf["scale"] = _map_value(sx, lambda v: v * gs)
                ktf["opacity"] = _map_value(ktf.get("opacity", 1.0), lambda v: v * go)
        dst = None
        dark = ct["kind"] != "audio" and bool(ct["clips"]) and bool(ct.get("hidden") or t.get("hidden"))
        loud = ways[i] is not None
        own, alone = ways[i] if loud else ({}, False)
        room = lambda x: x["kind"] == ct["kind"] and (ct["kind"] == "audio" or bool(x.get("hidden")) == dark) \
            and all(free_range(x, k["start_us"], end(k)) is not None for k in ct["clips"])
        home = homes.get(i)
        way = _way_out(home if home is not None else t)
        if home is not None and room(home) and (not loud or _takes(level, home, own, alone, t)):
            a, b = sorted((holder.index(home), holder.index(t)))
            if ct["kind"] == "audio" or holder.index(home) >= low and all(free_range(x, k["start_us"], end(k)) is not None for x in
                                                                          holder[a:b + 1] if x is not home and x["kind"] != "audio" for k in ct["clips"]):
                dst = home                                       # (nothing it was over is over it there)
                if loud:
                    _hand_over(level, home, own, alone)
        if dst is None:
            dst = next((x for x in holder[at:] if room(x) and (not loud or _way_out(x) == way and _channel(x) == own
                                                               and bool(x.get("solo")) == alone)), None)
        if dst is None:
            n = sum(1 for x in holder if x["kind"] == ct["kind"]) + 1
            dst = {"id": "g" + uuid.uuid4().hex[:8] if outer is not None else new_track_id(level), "kind": ct["kind"],
                   "name": ct.get("name") or f"{ct['kind']} {n}", "clips": [], **own, **({"hidden": True} if dark else {}),
                   **({"solo": True} if alone else {}), **(way if loud else {}),
                   **({"home": ct["home"]} if outer is not None and "home" in ct and _sounds_in([ct]) else {})}
            holder.insert(at + 1, dst)
        dst["clips"] += ct["clips"]
        _sort(dst)
        at = max(at, holder.index(dst))
        if ct["kind"] != "audio":
            low = holder.index(dst)
        out += ct["clips"]
    if t.get("solo") and any(ways) and not _heard(t["clips"]) and not _fed(level, t):
        t.pop("solo")
    if t.get("made_for") == group_id and _free(level, t) and not _channel(t):
        holder.remove(t)
    for k in out:                                                 # (copies of compound clips show the same compounds)
        if "compound_id" in k and k["compound_id"] in root["compounds"]:
            project.link_clip(root["compounds"], k)
    project.link(root)
    return out


def _outermost(level, track, inside=()):
    """The track of the level itself that `track` is, or that the groups round it (inside: group_of) are on."""
    while (g := group_of(level, track, inside)) is not None:
        track = find(level, g["id"])[0]
    return track


def muted_inside(level, group_ids):
    """Whether a track in any of these groups (or in one in them) is muted, all along or for a while."""
    return any(t.get("muted") for gid in group_ids for t in project.all_tracks(find(level, gid)[1]["tracks"]))


def unmute_inside(level, group_ids):
    """取消群組裡的靜音: every track in these groups and in those in them is heard."""
    for gid in group_ids:
        for t in project.all_tracks(find(level, gid)[1]["tracks"]):
            t.pop("muted", None)


def move_out_of_group(root, level, clip_ids):
    """Take clips out of their groups onto tracks of the level itself (pictures on top, sounds at the bottom - or on the track one came
    from), at the same times and the same on the canvas, with what was done to their sound (see _channel). Returns the clips."""
    picked = [find(level, cid) for cid in dict.fromkeys(clip_ids)]
    picked = [(t, c) for t, c in picked if group_of(level, t) is not None]
    if not picked:
        raise EditError(tr("片段已經在最上層"))
    _sever(level, [c["id"] for _, c in picked])
    layoutrun.let_go(root, level, [c["id"] for _, c in picked])
    every = _first_starts(level)
    spaces = {id(c): _space(level, t, every[c["id"]]) for t, c in picked}    # (refused before anything changes)
    left = [g for t, c in picked if _heard([c]) for g in _groups_around(level, t)]
    dark = {id(c) for t, c in picked if t["kind"] != "audio" and _unseen(level, t)}
    own = {id(c): _channel_out(level, t, c) if _heard([c]) else {} for t, c in picked}
    host = {id(c): _outermost(level, t) for t, c in picked}
    out = []
    for t, c in picked:
        t["clips"].remove(c)
        c["start_us"] = every[c["id"]]
        loud, alone = _heard([c]), bool(host[id(c)].get("solo"))
        home = next((x for x in level["tracks"] if loud and x["id"] == t.get("home")), None)
        if home is not None and t["kind"] == home["kind"] == "audio" and _takes(level, home, own[id(c)], alone) \
                and free_range(home, c["start_us"], end(c)) is not None:
            dst = home
            _hand_over(level, home, own[id(c)], alone)
        else:
            dst = add_track(level, t["kind"])                     # (a picture on top of the pictures, a sound below the sounds)
            dst.update(own[id(c)])
            if loud:
                dst.update({"solo": True} if alone else {}, **_way_out(home if home is not None else host[id(c)]))
        if loud and not _heard(t["clips"]):
            _clear_channel(t)
        if id(c) in dark:
            dst["hidden"] = True
        dst["clips"].append(c)
        _sort(dst)
        _refit(c, spaces[id(c)], [], _canvas(level))
        out.append(c)
    for g in left:                                                # (innermost first)
        if any(k is g for k in project.walk_clips(level["tracks"])):
            around = group_of(level, find(level, g["id"])[0])
            _on_its_track(root, level, around["tracks"] if around is not None else level["tracks"], g)
    project.link(root)
    return out


def ungroup_many(root, level, group_ids):
    """Several groups taken apart at once (outer ones first: a group in one comes out with
    its clips, then is taken apart too); returns the clips that came out."""
    def depth(gid):
        n, t = 0, find(level, gid)[0]
        while (g := group_of(level, t)) is not None:
            n, t = n + 1, find(level, g["id"])[0]
        return n
    out = []
    for gid in sorted(group_ids, key=depth):
        out = [k for k in out if k["id"] != gid] + ungroup(root, level, gid)
    return out


# -- 展開到時間線: a compound clip taken apart --------------------------------------------------------
def _plain_track(t):
    """Whether a track adds nothing of its own to the clips on it (not hidden, muted, louder, through an effect...)."""
    return not any(t.get(k) for k in ("muted", "solo", "hidden", "locked", "reference")) and not soundfx.routed(t) \
        and t.get("gain", 1.0) == 1.0


def _retime_channel(h, from_us, rate, to_us):
    """The keyframes of a track's sound (推桿, 聲像, 靜音, its effects) of a level whose time from_us is to_us now, running
    rate times as fast."""
    held = [h.get(k) for k in ("gain", "pan", "muted")] + [e.get("enabled") for e in h.get("sound_effects") or ()]
    for params in soundfx.param_dicts(h.get("sound_effects")):
        held += list(params.values())
    for p in held:
        for k in p["keys"] if curves.is_animated(p) else ():
            k[0] = int(round(to_us + (k[0] - from_us) / rate))
            k[2], k[4] = k[2] / rate, k[4] / rate


def _gains_product(a, b, exact=True):
    """Two gains as one, either with keyframes. Both: just their product when that can be a curve (_product; exact), else straight lines
    between the points of the two."""
    if not curves.is_animated(a):
        a, b = b, a
    if not curves.is_animated(a):
        return float(a) * float(b)
    if not curves.is_animated(b):
        return dict(a, keys=[[k[0], k[1] * b, k[2], k[3] * b, k[4], k[5] * b] for k in a["keys"]])
    return exact and _product(a, b) or {"keys": [[t, curves.value(a, t) * curves.value(b, t), 0.0, 0.0, 0.0, 0.0]
                                       for t in sorted({k[0] for p in (a, b) for k in p["keys"]})]}


def _piece(p, t0, t1):
    """What gain p (with keyframes) is from t0 to t1, no key between them: the four points [(t, value)] of its curve there."""
    keys = p["keys"]
    if t1 <= keys[0][0] or t0 >= keys[-1][0]:
        return [(t0 + (t1 - t0) * i / 3, float(curves.value(p, t0))) for i in range(4)]
    a, b = next((a, b) for a, b in zip(keys, keys[1:]) if a[0] <= t0 and t1 <= b[0])
    pts = [(a[0], a[1]), (a[0] + a[4], a[1] + a[5]), (b[0] + b[2], b[1] + b[3]), (b[0], b[1])]
    if not any((a[4], a[5], b[2], b[3])):                          # (a straight line)
        pts = [(a[0] + (b[0] - a[0]) * i / 3, a[1] + (b[1] - a[1]) * i / 3) for i in range(4)]
    mix = lambda u, v, s: (u[0] + (v[0] - u[0]) * s, u[1] + (v[1] - u[1]) * s)

    def cut(pts, s):                                               # (de Casteljau: the part before s, the part after it)
        first, last = [pts[0]], [pts[-1]]
        while len(pts) > 1:
            pts = [mix(u, v, s) for u, v in zip(pts, pts[1:])]
            first.append(pts[0])
            last.append(pts[-1])
        return first, last[::-1]
    if t1 < b[0]:
        pts = cut(pts, curves._solve(*(x for x, _ in pts), t1))[0]
    if t0 > a[0]:
        pts = cut(pts, curves._solve(*(x for x, _ in pts), t0))[1]
    return pts


def _product(a, b):
    """Two gains with keyframes as one that is just their product, at any time, or None when no curve is. Where one of them stays as it is
    the other's curve is only made higher or lower. Two that move in straight lines, or as such a product does, are a polynomial of the time:
    a curve with its handles at a third of the way is one of the third degree."""
    if any(p.get("extrap") or any(x[0] >= y[0] for x, y in zip(p["keys"], p["keys"][1:])) for p in (a, b)):
        return None                                                # (it goes on by itself, or jumps)
    times = sorted({k[0] for p in (a, b) for k in p["keys"]})
    keys = [[t, curves.value(a, t) * curves.value(b, t), 0.0, 0.0, 0.0, 0.0] for t in times]
    for k, n in zip(keys, keys[1:]):
        t0, w = k[0], n[0] - k[0]
        x, y = _piece(a, t0, n[0]), _piece(b, t0, n[0])
        still = lambda pts: all(abs(v - pts[0][1]) < 1e-9 for _, v in pts)
        even = lambda pts: all(abs(t - t0 - w * i / 3) < 1.0 for i, (t, _) in enumerate(pts))
        if still(x) or still(y):
            pts, by = (y, x[0][1]) if still(x) else (x, y[0][1])
            pts = [(t, v * by) for t, v in pts]
        elif even(x) and even(y):
            c = [0.0] * 7
            powers = [(p0, 3 * (p1 - p0), 3 * (p0 - 2 * p1 + p2), p3 - p0 + 3 * (p1 - p2)) for p0, p1, p2, p3 in ([v for _, v in pts] for pts in (x, y))]
            for i, u in enumerate(powers[0]):
                for j, v in enumerate(powers[1]):
                    c[i + j] += u * v
            if any(abs(v) > 1e-9 for v in c[4:]):
                return None
            pts = list(zip((t0 + w * i / 3 for i in range(4)), (c[0], c[0] + c[1] / 3, c[0] + 2 * c[1] / 3 + c[2] / 3, sum(c[:4]))))
        else:
            return None
        rise = pts[3][1] - pts[0][1]
        if even(pts) and all(abs(v - pts[0][1] - rise * i / 3) < 1e-9 for i, (_, v) in enumerate(pts)):
            continue                                               # (a straight line, as keys without handles are)
        k[4:6], n[2:4] = [pts[1][0] - t0, pts[1][1] - pts[0][1]], [pts[2][0] - n[0], pts[2][1] - pts[3][1]]
    return {"keys": keys}


def _named(obj, kid):
    """Whether kid (a compound's id) is said anywhere in obj."""
    if isinstance(obj, dict):
        return any(_named(v, kid) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return any(_named(v, kid) for v in obj)
    return obj == kid


def _used_elsewhere(root, kid):
    """Whether anything of the project names compound kid: a clip showing it, a mask, an effect's source, a node..."""
    for comp in root["compounds"].values():
        if _named({k: v for k, v in comp.items() if k != "tracks"}, kid) or _named(project._tracks_out(comp["tracks"]), kid):
            return True
    return _named({k: v for k, v in root.items() if k not in ("compounds", "tracks", "view", "active_timeline")}, kid)


def _own_tracks(root, tracks, renamed):
    """Copies of tracks with clips of their own (new ids: renamed gets {old: new}), the groups among them with content of
    their own - what they show here, which may be a component instance's. What names one of the clips names its copy."""
    out = []
    for t in tracks:
        clips = []
        for c in t["clips"]:
            k = copy.deepcopy(project.unlinked(c))
            renamed[c["id"]] = k["id"] = new_clip_id()
            if project.is_group(c):
                src = c["compound"]
                comp = {x: copy.deepcopy(v) for x, v in src.items() if x not in ("id", "tracks")}
                inside = {}
                comp["tracks"] = _own_tracks(root, c["tracks"], inside)
                names = {ct["id"]: "g" + uuid.uuid4().hex[:8] for ct in comp["tracks"]}
                for ct in comp["tracks"]:
                    ct["id"] = names[ct["id"]]
                _rename_in(comp["tracks"], names)
                renamed.update({a: b for a, b in inside.items() if a not in renamed})
                k["compound_id"] = project.new_compound_id(root)
                root["compounds"][k["compound_id"]] = comp
            if "compound_id" in k:
                project.link_clip(root["compounds"], k)
            clips.append(k)
        out.append(dict({x: copy.deepcopy(v) for x, v in t.items() if x != "clips"}, clips=clips))
    _rename_in(out, renamed)
    return out


def _rename_in(tracks, renamed):
    """_repoint in the clips of tracks and of the groups on them, not in what else they are linked to."""
    for t in tracks:
        for c in t["clips"]:
            plain = project.unlinked(c)                  # (a shallow copy, or c itself: only its own "parent" is put back)
            _repoint(plain, renamed)
            if "parent" in plain:
                c["parent"] = plain["parent"]
            if project.is_group(c):
                _rename_in(c["tracks"], renamed)


def _held_values(obj):
    """obj with every curve in it as the number it has at 0."""
    if curves.is_animated(obj):
        return curves.value(obj, 0)
    if isinstance(obj, dict):
        return {k: _held_values(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_held_values(v) for v in obj]
    return obj


def _hold(tracks, dur, live):
    """A static compound's layers as clips dur long that look as its picture does (its first moment): one clip a track,
    what plays held there. live (讀取時間): LFOs go on swinging, else they are worked out at 0."""
    if not live:
        bake_lfo(tracks, 0)
    for t in tracks:
        t["clips"] = [c for c in t["clips"] if c["start_us"] <= 0 < end(c)][:1]
        for c in t["clips"]:
            links = {k: c[k] for k in project.linked_keys(c)}
            if c["type"] in TIMED and not project.is_static(c) and project.frozen(c) is None:
                c["freeze"] = {"on": True, "src_us": int(project.source_time(c, -c["start_us"]))}
            shift_keys(c, -c["start_us"])
            held = _held_values(project.unlinked(c))
            c.clear()
            c.update(held, **links)
            c.pop(transitions.KEY, None)
            c["start_us"], c["duration_us"] = 0, int(dur)
            if project.is_static(c) and live and components.swings(c["compound"]):
                c["static_live"] = True
            if project.is_group(c):
                c["source_start_us"] = 0
                _hold(c["tracks"], dur, live)
                c["compound"]["duration_us"] = int(dur)


def _quicken(c, sp):
    """Clip c (its start left alone) as it is inside something playing sp times as fast."""
    scale_keys(c, 1 / sp)
    for f in ("fade_in_us", "fade_out_us"):
        if c.get(f):
            c[f] = int(c[f] / sp)
    if isinstance(c.get(transitions.KEY), dict) and c[transitions.KEY].get("duration_us"):
        c[transitions.KEY]["duration_us"] = int(c[transitions.KEY]["duration_us"] / sp)
    if c["type"] in TIMED and not project.is_static(c):
        was = project.speed(c)
        curve = c.get("speed_curve")
        pts = [[p[0], p[1] * sp] + list(p[2:]) for p in curve["points"]] if curve else []
        if not SPEED_MIN <= was * sp <= SPEED_MAX or any(abs(p[1]) > project.CURVE_MAX or 0 < p[1] < project.CURVE_MIN for p in pts):
            raise EditError(tr("裡面有片段加上這個速度後會超出範圍：先把複合片段的速度調回 1 倍"))
        if curve:
            c["speed_curve"] = dict(curve, points=pts)
        if abs(was - 1) < 1e-9:
            c.pop("keep_pitch", None)                    # (it did nothing: the compound's speed takes the pitch along)
        if abs(was * sp - 1) < 1e-9:
            c.pop("speed", None)
        else:
            c["speed"] = was * sp
    if project.is_group(c):
        c["source_start_us"] = round(c.get("source_start_us", 0) / sp)
        c["compound"]["duration_us"] = round((c["compound"].get("duration_us") or 0) / sp)
        for t in c["tracks"]:
            for k in t["clips"]:
                a, b = round(k["start_us"] / sp), round(end(k) / sp)
                _quicken(k, sp)
                k["start_us"], k["duration_us"] = a, max(1, b - a)


def _why_not_flat(c):
    """Why compound clip c cannot be taken apart with its clips staying where they are seen, or None."""
    tf = c.get("transform") or {}
    if any(curves.is_animated(v) for v in tf.values()) or any(p.startswith("transform.") for p in c.get("expr") or {}) or tf.get("path_id"):
        return tr("複合片段的位置、縮放或不透明度會動（關鍵幀、運算式或路徑跟隨）：先把它們拿掉再展開")
    if any(abs(float(tf.get(k) or 0.0)) > 1e-9 for k in ("rotation", "rot_x", "rot_y")) or tf.get("flip_h") or tf.get("flip_v"):
        return tr("複合片段有旋轉或翻轉：先歸零再展開")
    if float(tf.get("scale", 1.0)) <= 1e-9 or float(tf.get("scale_y", tf.get("scale", 1.0))) <= 1e-9:
        return tr("複合片段的縮放是 0")
    if c.get("speed_curve") or (project.frozen(c) is not None and not project.is_static(c)):
        return tr("複合片段有曲線變速或凍結幀：先關掉再展開")
    if any(curves.is_animated(v) for v in (c.get("params") or {}).values()):
        return tr("元件參數有關鍵幀：先拿掉再展開")
    return None


def _left_behind(level, t, c, comp):
    """What compound clip c (on track t) has of its own that its clips cannot take along, as words for the user."""
    tf, out = c.get("transform") or {}, []
    if any(not e.get("disabled") for e in c.get("effects") or ()) or (c.get("backdrop") or {}).get("on"):
        out.append(tr("效果"))
    if c.get("mask") and c["mask"].get("enabled", True):
        out.append(tr("遮罩"))
    if curves.is_animated(c.get("blend")) or c.get("blend", "normal") != "normal":
        out.append(tr("混合模式"))
    if tf.get("shadow_on"):
        out.append(tr("陰影"))
    if any(tf.get(k) for k in project.CORNERS):
        out.append(tr("圓角"))
    if camera.on(c.get("camera")) or camera.on(comp.get("camera")):
        out.append(tr("攝影機"))
    if soundfx.own_chain(c) or soundfx.channels_of(c) != "normal" or comp.get("buses") or (comp.get("master") or {}).get("sound_effects") \
            or curves.is_animated((comp.get("master") or {}).get("gain")):
        out.append(tr("聲音效果和混音"))
    if any(d.get("expr") for ct in comp.get("tracks") or () for d in (ct, *(ct.get("routes") or ()))):     # (they count the time of the compound)
        out.append(tr("軌道的表達式和 LFO"))
    after = next((k for k in t["clips"] if k["start_us"] == end(c)), {})
    if c.get(transitions.KEY) or after.get(transitions.KEY):
        out.append(tr("轉場"))
    return out


def _move_out(c, size, by, place, canvas):
    """The rest of the compound's place put into clip c, which is bound to nothing, its content being scaled as a whole already:
    size (scale x, scale y; 1, 1 unless they differ) and, with place, by (x, y)."""
    ktf = c["transform"]
    if place:
        ptf = project.placed_tf(c, 0, *canvas)
        piv, anc = _pivot(ptf), _anchor(ptf)
        for i, k in enumerate(("x", "y")):
            s = size[i]
            ktf[k] = _map_value(ktf.get(k, 0.0), lambda v: by[i] + s * v + (s - 1) * piv[i] + (1 - s) * anc[i])
    if abs(size[0] - 1) > 1e-9 or abs(size[1] - 1) > 1e-9:
        sx = ktf.get("scale", 1.0)
        ktf["scale_y"] = _map_value(ktf.get("scale_y", sx), lambda v: v * size[1])
        ktf["scale"] = _map_value(sx, lambda v: v * size[0])


def expand_compound(root, level, clip_id):
    """展開到時間線: compound clip clip_id of the level goes and what it shows comes out in its place - each track of its content
    on the clip's own track or a new one right above the last (sounds on sound tracks), only the part of the time the clip
    shows, at its speed, with its place, size and opacity put into the clips and a canvas of another size worked in. Copies
    come out while anything else uses the compound, or it is one to be used again (a component); else the very clips, and
    the compound goes. A static one gives its layers, as long as the clip.

    A turned, flipped or moving clip is refused (as ungroup does). Returns (the clips, [what of the clip's own was left
    behind: its effects, mask..., in words], whether what worked only on what was in the compound - effect clips, 套用至背景 -
    now works on all that is under it)."""
    from . import parenting
    t, c = find(level, clip_id)
    if c["type"] != "compound" or not c.get("compound_id"):
        raise EditError(tr("這不是複合片段"))
    why = _why_not_flat(c)
    if why:
        raise EditError(why)
    kid, stored = c["compound_id"], c["compound"]
    static = bool(stored.get("static"))
    comp = components._content(c, 0) if components.is_component(stored) or components.VARIANT in (c.get("params") or {}) else stored
    left = _left_behind(level, t, c, comp)
    _sever(level, [clip_id])
    t["clips"].remove(c)
    keep = stored.get("fit") or components.is_component(stored) or "kdesign" in stored or stored.get("name") == project.THUMBNAIL \
        or _used_elsewhere(root, kid)
    groups = [k for ct in project.all_tracks(comp["tracks"]) for k in ct["clips"] if project.is_group(k)]
    own = keep or static or comp is not stored or any(project.shown_by(root, g["compound_id"]) > 1 for g in groups)
    before = set(root["compounds"])
    renamed = {}
    tracks = _own_tracks(root, comp["tracks"], renamed) if own else comp["tracks"]
    if not keep:
        root["compounds"].pop(kid, None)

    # the time: what the clip shows of it, at its speed
    sp = 1.0 if static else project.speed(c)
    ss = 0 if static else c.get("source_start_us", 0)
    shown = c["duration_us"] * sp
    if static:
        _hold(tracks, c["duration_us"], project.static_live(c))
    W0, H0 = comp.get("width") or root.get("width", 1920), comp.get("height") or root.get("height", 1080)
    inside = {k["id"] for ct in tracks for k in ct["clips"] if k["start_us"] < ss + shown and end(k) > ss}
    parenting.sever(tracks, inside, W0, H0)              # (one bound to a clip that is not shown: free, where it is)
    for ct in tracks:
        kept = []
        for k in ct["clips"]:
            if k["id"] not in inside:
                continue
            a, b = max(k["start_us"], ss), min(end(k), ss + shown)
            d, over = a - k["start_us"], end(k) - b
            if k.get("speed_curve") and (d > 0 or over > 0):
                project.recut_curve(k, d, b - k["start_us"])
                k["start_us"] = a
            elif d > 0:
                k["source_start_us"] = round(k.get("source_start_us", 0) + d * project.speed(k))
            if d > 0:
                shift_keys(k, d)
                k.pop(transitions.KEY, None)
                if k.get("fade_in_us"):
                    k["fade_in_us"] = max(0, int(k["fade_in_us"] - d))
            if over > 0 and k.get("fade_out_us"):
                k["fade_out_us"] = max(0, int(k["fade_out_us"] - over))
            if abs(sp - 1) > 1e-9:
                _quicken(k, sp)
            k["start_us"] = c["start_us"] + round((a - ss) / sp)
            k["duration_us"] = c["start_us"] + round((b - ss) / sp) - k["start_us"]
            if k["duration_us"] > 0:
                kept.append(k)
        ct["clips"] = kept
    tracks = [ct for ct in tracks if ct["clips"]]
    if not tracks:
        raise EditError(tr("這一段裡面沒有片段"))

    # the place: the whole content scaled as the clip shows it, then moved
    tf = c.get("transform") or {}
    W, H = _canvas(level)
    fw, fh = comp.get("fit_as") or (W0, H0)              # (render.draw_clip's)
    gs = float(tf.get("scale", 1.0))
    gsy = float(tf.get("scale_y", gs))
    by, op = _placed(tf, gs, gsy), float(tf.get("opacity", 1.0))
    even = abs(gs - gsy) < 1e-9
    s = _fit(fw, fh, W, H) * (gs if even else 1.0)
    size = (1.0, 1.0) if even else (gs, gsy)
    if abs(s - 1) > 1e-9 or (W0, H0) != (W, H):
        rescale_tracks(tracks, root["compounds"], (W0, H0), (W, H), s)
    out = [k for ct in tracks for k in ct["clips"]]
    ids = {k["id"] for k in out}
    for k in out:
        ktf = k.get("transform")
        if ktf is None or k["type"] in ("audio", "filter"):
            continue
        if k.get("parent") not in ids:                   # (父子綁定, 路徑跟隨: what it goes by takes it along)
            _move_out(k, size, by, ktf.get("path_id") not in ids, (W, H))
        if abs(op - 1) > 1e-9:
            ktf["opacity"] = _map_value(ktf.get("opacity", 1.0), lambda v: v * op)
    wider = not c.get("fx_through") and any(k["type"] == "filter" or (k.get("backdrop") or {}).get("on") for k in out)

    # the tracks: a stack in the clip's place
    outer = group_of(level, t)
    holder = outer["tracks"] if outer is not None else level["tracks"]
    solo = any(ct.get("solo") for ct in tracks)
    at, first = holder.index(t), True
    for ct in tracks:
        extra = {k: copy.deepcopy(ct[k]) for k in ("muted", "hidden", "locked", "reference", "sound_effects", "pan") if ct.get(k)}
        if solo and not ct.get("solo"):
            extra["muted"] = True
        if ct.get("gain", 1.0) != 1.0:
            extra["gain"] = copy.deepcopy(ct["gain"])
        _retime_channel(extra, ss, sp, c["start_us"])        # (its keyframes: from the compound's time to the level's)
        fits = lambda x: all(free_range(x, k["start_us"], end(k)) is not None for k in ct["clips"])
        dst = None
        if ct["kind"] == "audio":
            if not extra and _plain_track(t):
                dst = next((x for x in holder if x["kind"] == "audio" and _plain_track(x) and fits(x)), None)
        elif first and not extra and t["kind"] == ct["kind"] and fits(t):
            dst = t
        elif not first and not extra and _plain_track(t) and at + 1 < len(holder):
            x = holder[at + 1]                           # (only the next one up: further up it would come out over clips it was under)
            free = free_range(x, c["start_us"], end(c)) is not None        # (all the time the clip showed: the next one goes over it)
            dst = x if x["kind"] == ct["kind"] and _plain_track(x) and free else None
        if dst is None:
            for k in ("solo", "muted", "hidden", "reference", "routes", "output", "sends", "pan", "expr"):      # (as the clip's track had it)
                if t.get(k) not in (None, False) and not extra.get(k):
                    extra[k] = copy.deepcopy(t[k])
            if t.get("sound_effects"):
                extra["sound_effects"] = extra.get("sound_effects", []) + copy.deepcopy(t["sound_effects"])
            if t.get("gain", 1.0) != 1.0:
                extra["gain"] = _gains_product(extra.get("gain", 1.0), t["gain"])
            n = sum(1 for x in holder if x["kind"] == ct["kind"]) + 1
            dst = {"id": "g" + uuid.uuid4().hex[:8] if outer is not None else new_track_id(level), "kind": ct["kind"],
                   "name": f"{ct['kind']} {n}", "clips": [], **extra}
            holder.insert(len(holder) if ct["kind"] == "audio" else at + 1, dst)
        dst["clips"] += ct["clips"]
        _sort(dst)
        renamed[ct["id"]] = dst["id"]
        if ct["kind"] != "audio":
            at, first = holder.index(dst), False
    _rename_in([{"clips": out}], {ct["id"]: renamed[ct["id"]] for ct in tracks})     # (masks and effects that name a track)
    for k in out:
        if k.get("compound_id") in root["compounds"]:
            project.link_clip(root["compounds"], k)
    for x in [x for x in root["compounds"] if root["compounds"][x].get("canvas") == "parent"]:     # (groups' content nothing shows any more)
        if (x not in before or any(g["compound_id"] == x for g in groups)) and not project.shown_by(root, x):
            root["compounds"].pop(x)
    project.link(root)
    return out, left, wider


def expand_compounds(root, level, clip_ids):
    """Several compound clips taken apart at once: expand_compound's results together."""
    out, left, wider = [], [], False
    for cid in dict.fromkeys(clip_ids):
        clips, lost, w = expand_compound(root, level, cid)
        out += clips
        left += [x for x in lost if x not in left]
        wider = wider or w
    return out, left, wider


def _flat_group(g):
    """(x, y, scale x, scale y) of a group that is not turned, flipped or animated in place
    or size (its clips' canvas place folds in and out of it exactly), else EditError."""
    tf = g.get("transform") or {}
    if any(curves.is_animated(tf.get(k)) for k in ("x", "y", "scale", "scale_y", "rotation", "pivot_x", "pivot_y",
                                              "anchor_x", "anchor_y")) \
            or abs(curves.value(tf.get("rotation", 0.0), 0)) > 1e-9 or tf.get("flip_h") or tf.get("flip_v"):
        raise EditError(tr("「{v}」有旋轉或關鍵幀動畫：片段沒辦法不移動地放進去").format(v=g.get('name') or tr('群組')))
    gs = float(tf.get("scale", 1.0))
    gsy = float(tf.get("scale_y", gs))
    if abs(gs) < 1e-9 or abs(gsy) < 1e-9:
        raise EditError(tr("群組的縮放是 0"))
    return _placed(tf, gs, gsy) + (gs, gsy)


def _pivot(tf):
    """A transform's pivot (中心點) at its start, half-canvas units."""
    return curves.value(tf.get("pivot_x", 0.0), 0), curves.value(tf.get("pivot_y", 0.0), 0)


def _anchor(tf):
    """A transform's anchor (錨點) at its start, half-canvas units."""
    return curves.value(tf.get("anchor_x", 0.0), 0), curves.value(tf.get("anchor_y", 0.0), 0)


def _placed(tf, gs, gsy):
    """(x, y) where an unturned, unanimated transform scaled gs x gsy puts its centre: x / y
    moved by scaling about its pivot (project.pivot_shift, which turning would add to)."""
    px, py = _pivot(tf)
    ax, ay = curves.value(tf.get("anchor_x", 0.0), 0), curves.value(tf.get("anchor_y", 0.0), 0)   # (錨點: x / y place it)
    return float(tf.get("x", 0.0)) - ax + (1 - gs) * px, float(tf.get("y", 0.0)) - ay + (1 - gsy) * py


def _groups_around(level, track, inside=()):
    """The groups a track is inside, innermost first (inside: group_of)."""
    out, g = [], group_of(level, track, inside)
    while g is not None:
        out.append(g)
        g = group_of(level, find(level, g["id"])[0], inside)
    return out


def _unseen(level, track, inside=()):
    """Whether what is on a track is hidden: by its own switch, or by that of a track a group round it is on."""
    return any(t.get("hidden") for t in [track] + [find(level, g["id"])[0] for g in _groups_around(level, track, inside)])


def _space(level, track, t_us, inside=()):
    """[(group (x, y, scale x, scale y), its anchored() move)] of the groups track is inside (inside: group_of),
    innermost first: how a clip on it at level time t_us is placed on the level's canvas."""
    out, around = [], _groups_around(level, track, inside)
    for n, g in enumerate(around):
        out.append((_flat_group(g), project.anchored(g, track, t_us - _start_in(g, around[n + 1:]))))
        track = find(level, g["id"])[0]
    return out


def _start_in(c, around):
    """Where clip c starts on the level, in these groups (_groups_around)."""
    return c["start_us"] + sum(g["start_us"] - g.get("source_start_us", 0) for g in around)


def _refit(c, out_of, into, canvas):
    """Clip c's place and size from the space inside the groups out_of to the space inside
    into (both _space lists, innermost first), the same on the canvas."""
    ktf = c.get("transform")
    if ktf is None:
        return
    fx = [f for f, _ in out_of]
    tx = [f for f, _ in reversed(into)]                           # outermost first
    ax = [a for _, a in out_of]
    tax = [a for _, a in reversed(into)]

    ptf = project.placed_tf(c, 0, *canvas)
    piv = _pivot(ptf)                                             # (its 中心點 scales with it)
    anc = _anchor(ptf)                                            # (its 錨點 does not)

    def axis(v, i):
        for f, a in zip(fx, ax):
            v = f[i] + f[2 + i] * (v + a[i]) + (f[2 + i] - 1) * piv[i] + (1 - f[2 + i]) * anc[i]
        for f, a in zip(tx, tax):
            v = (v - f[i]) / f[2 + i] - a[i] + (1 / f[2 + i] - 1) * piv[i] + (1 - 1 / f[2 + i]) * anc[i]
        return v

    def size(v, i):
        for f in fx:
            v *= f[2 + i]
        for f in tx:
            v /= f[2 + i]
        return v
    sx = ktf.get("scale", 1.0)
    sy = ktf.get("scale_y", sx)
    ktf["x"] = _map_value(ktf.get("x", 0.0), lambda v: axis(v, 0))
    ktf["y"] = _map_value(ktf.get("y", 0.0), lambda v: axis(v, 1))
    if "scale_y" in ktf or any(abs(f[2] - f[3]) > 1e-9 for f in fx + tx):
        ktf["scale_y"] = _map_value(sy, lambda v: size(v, 1))
    ktf["scale"] = _map_value(sx, lambda v: size(v, 0))


def move_into_group(root, level, clip_ids, group_id, track_id=None, start_us=None, told=None, inside=()):
    """移入群組: put clips of the open level (on it or in another group of it; sounds too) into a
    group, the same on the canvas (the groups' places and sizes folded out of theirs and into
    the new one's) and in time; the group grows to take them in. track_id: a track of the group
    to put them on when there is room (else each goes on a track of its kind in the group with
    room, going up, or on a new one on top - one as hidden, and that does as much to its sound, as the one it was on); start_us: where the first of them starts, in the
    level's time (else they keep their times). What was done to their sound goes along (see _channel); told: as make_group's. inside: the
    ids of the groups they were picked in - a clip of one that is shown more than once has the time, place and sound it has there (none:
    in the first of them). Returns the clips."""
    gt, g = find(level, group_id)
    if not project.is_group(g):
        raise EditError(tr("這不是群組"))
    picked = [find(level, cid) for cid in dict.fromkeys(clip_ids)]
    picked = [(t, c) for t, c in picked if not any(t is x for x in g["tracks"])]   # (already in it)
    if not picked:
        raise EditError(tr("片段已經在這個群組裡"))
    kid = g.get("compound_id")
    for t, c in picked:
        if c is g or (project.is_group(c) and any(k is g for k in project.walk_clips(c["tracks"]))):
            raise EditError(tr("群組不能放進自己裡面"))
        # (a copy of the group - Ctrl+D, a paste: 關聯, the same content - or anything showing its content, at any depth,
        # would have the group show itself)
        if kid and any(project.contains(root, h["compound_id"], kid) for h in project.compound_holders(c)
                       if h["compound_id"] in root.get("compounds", {})):
            raise EditError(tr("這個片段顯示的就是這個群組的內容（例如群組的複本）：不能放進群組裡"))
    into = [g] + _groups_around(level, gt)
    for x in into:
        _flat_group(x)                                             # (refused before anything changes)
    _sever(level, [c["id"] for _, c in picked])
    layoutrun.let_go(root, level, [c["id"] for _, c in picked])
    every = _first_starts(level) if not inside else {c["id"]: _start_in(c, _groups_around(level, t, inside)) for t, c in picked}
    starts = {c["id"]: every[c["id"]] for _, c in picked}
    shift = 0 if start_us is None else int(start_us) - min(starts.values())
    lo = min(starts.values()) + shift
    hi = max(starts[c["id"]] + c["duration_us"] for _, c in picked) + shift
    if lo < 0:
        raise EditError(tr("片段不能放到時間 0 之前"))
    ss = g.get("source_start_us", 0)
    g0 = abs_start(level, group_id)                                # (where it starts on the level: its content's time ss)
    leaving = {id(c) for _, c in picked}
    room = free_range({"clips": [k for k in gt["clips"] if id(k) not in leaving]}, g["start_us"], end(g), ignore=g) \
        or (g["start_us"], end(g))
    outer = group_of(level, gt)
    if outer is not None:                                          # (a group in a group stays inside it)
        room = (room[0], min(room[1], outer["duration_us"]))
    if lo < g0:                                                    # grows to the left: it shows earlier content
        d = g0 - lo
        if g["start_us"] - d < room[0]:
            raise EditError(tr("群組前面沒有空間放這些片段"))
        if d > ss:                                                 # (before its content's start: the content moves on,
            more = d - ss                                          # and every clip showing it shows it as before)
            for ct in g["tracks"]:
                _retime_channel(ct, 0, 1.0, more)
                for k in ct["clips"]:
                    k["start_us"] += more
            g["compound"]["duration_us"] = (g["compound"].get("duration_us") or 0) + more
            uses = project.compound_uses(root).get(g["compound_id"], [])
            for u in {id(u): u for _tl, _path, u in uses}.values():               # (one in a copied group is listed for each copy)
                u["source_start_us"] = u.get("source_start_us", 0) + more
            ss += more
        g["start_us"] -= d
        g["duration_us"] += d
        g["source_start_us"] = ss = ss - d
        shift_keys(g, -d)
        g0 = lo
    if hi > g0 + g["duration_us"]:                                 # and to the right
        if g["start_us"] + (hi - g0) > room[1]:
            raise EditError(tr("群組後面沒有空間放這些片段"))
        g["duration_us"] = hi - g0
        g["compound"]["duration_us"] = max(g["compound"].get("duration_us") or 0, ss + hi - g0)
    spaces = {id(c): _space(level, t, starts[c["id"]], inside) for t, c in picked}
    unseen = {id(c) for t, c in picked if t["kind"] != "audio" and _unseen(level, t, inside)}
    over = [gt] + [find(level, x["id"])[0] for x in _groups_around(level, gt)]
    loud = [(t, c) for t, c in picked if _heard([c])]
    paths = [[t] + [find(level, x["id"])[0] for x in _groups_around(level, t, inside)] for t, _ in loud]
    fresh = [x for x in over if not all(any(x is y for y in path) for path in paths)]     # (what these do is not done to all of them yet)
    sound = {id(c): _channel_out(level, t, c, over[len(fresh):], inside) for t, c in loud}            # (the others go on doing it)
    for own in sound.values():
        _retime_channel(own, g0, 1.0, ss)
    held = False
    for x in reversed(into[:len(fresh)]) if _sounds_in([{"clips": [c for _, c in picked]}]) else ():          # (outermost first)
        x_in = group_of(level, find(level, x["id"])[0])
        held = _off_its_track(root, level, x_in["tracks"] if x_in is not None else level["tracks"], x, leaving, "pages" not in root) or held
    over = [find(level, x["id"])[0] for x in into]
    gt = over[0]
    top, came = over[-1], {id(c): _outermost(level, t, inside) for t, c in loud}
    others = [x for x in came.values() if x is not top]
    solo = [bool(x.get("solo")) for x in others]
    if told is not None and others:
        told.update({"solo": True} if solo and (any(solo) or top.get("solo")) and not (all(solo) and top.get("solo")) else {})
        _tell(told, others, top)
    if any(solo):
        top["solo"] = True
    around = outer["tracks"] if outer is not None else level["tracks"]
    homes = {x["id"]: x for x in (*level["tracks"], *around)} if "pages" not in root else {}         # (into a group in a group: also from the level)
    came_from = {x["id"]: x.get("home") for x in project.all_tracks(level["tracks"])}
    from_track = {}
    for t, c in loud:
        tid, seen = t["id"], set()
        while tid is not None and tid not in homes and tid not in seen:             # (from group to group, out to one that is there)
            seen.add(tid)
            tid = came_from.get(tid)
        from_track[id(c)] = tid if tid in homes else None
    way = lambda tid: _way_out(homes[tid]) if tid in homes else {}
    for t, c in picked:
        t["clips"].remove(c)
    out, stay = [], []
    for t, c in sorted(picked, key=lambda tc: starts[tc[1]["id"]]):
        c["start_us"] = starts[c["id"]] + shift - g0 + ss
        kind = "audio" if t["kind"] == "audio" else "video"
        want = next((x for x in g["tracks"] if x["id"] == track_id and x["kind"] == kind), None)
        dark = id(c) in unseen
        cands = ([want] if want else []) + [x for x in g["tracks"] if x["kind"] == kind
                                            and (kind == "audio" or bool(x.get("hidden")) == dark)
                                            and (id(c) not in sound or _channel(x) == sound[id(c)]
                                                 and way(x.get("home")) == way(from_track[id(c)])
                                                 and (kind != "audio" or x.get("home") == from_track[id(c)]))]     # (each back to its own)
        dst = next((x for x in cands if free_range(x, c["start_us"], end(c)) is not None), None)
        if dst is None:
            n = sum(1 for x in g["tracks"] if x["kind"] == kind) + 1
            dst = {"id": "g" + uuid.uuid4().hex[:8], "kind": kind, "name": f"{kind} {n}", "clips": [], **sound.get(id(c), {}),
                   **({"hidden": True} if dark else {}), **({"home": from_track[id(c)]} if from_track.get(id(c)) else {})}
            first_sound = next((i for i, x in enumerate(g["tracks"]) if x["kind"] == "audio"), len(g["tracks"]))
            g["tracks"].insert(len(g["tracks"]) if kind == "audio" else first_sound, dst)
        if id(c) in sound and _channel(dst) != sound[id(c)]:       # (put on a track that does something else)
            stay.append(t)
        dst["clips"].append(c)
        _sort(dst)
        _refit(c, spaces[id(c)], _space(level, dst, starts[c["id"]] + shift), _canvas(level))
        out.append(c)
    for t, _c in loud:
        if t is not gt and _free(level, t):
            if any(x is t for x in level["tracks"]):
                t.pop("solo", None)
            if _channel(t) and not any(t is x for x in stay):
                _clear_channel(t)
                held = True
    if held and told is not None:
        told["moved"] = True
    project.link(root)
    return out


def group_ids(level):
    """[(group id, name)] of every group in the level, nested ones too (not those inside its
    compound clips: another level's), in order."""
    out = []

    def walk(tracks):
        for t in tracks:
            for c in t["clips"]:
                if project.is_group(c):
                    out.append((c["id"], c.get("name") or "群組"))
                    walk(c["tracks"])
    walk(level["tracks"])
    return out


def _map_value(v, fn):
    """fn applied to a value, or to every keyframe value of a curve."""
    if curves.is_animated(v):
        return {"keys": [[k[0], fn(k[1])] + list(k[2:]) for k in v["keys"]]}
    return fn(float(v))


def set_canvas(root, kid, own, size=None):
    """畫布 of compound kid: own (自己的大小: size, the level's when None - what Alt+G makes) or the canvas of the level using
    it (跟外層同一個: what Ctrl+G makes, a group). Every clip showing it becomes a compound clip or a group to match - on
    the same canvas size it looks the same either way. Not for static ones, components or fit ones (what timelines were)."""
    comp = (root.get("compounds") or {}).get(kid)
    if comp is None:
        raise EditError(tr("沒有這個複合片段"))
    if comp.get("static") or comp.get("fit") or components.is_component(comp):
        raise EditError(tr("靜態片段、元件和時間線的畫布不能改"))
    uses = [c for k in root["compounds"].values() for t in project.all_tracks(k["tracks"], inline=False)
            for c in t["clips"] if c.get("compound_id") == kid]
    if own:
        w, h = size or (root.get("width", 1920), root.get("height", 1080))
        comp.pop("canvas", None)
        comp["width"], comp["height"] = int(w), int(h)
        for c in uses:
            c["type"] = "compound"
            c.pop("tracks", None)
            c.pop("matte", None)
            c.pop("matte_keys", None)
    else:
        comp["canvas"] = "parent"
        comp.setdefault("matte", dict(GROUP_MATTE_DEFAULT))
        for c in uses:
            c["type"] = "group"
            for k in ("speed", "speed_curve", "freeze", "keep_pitch", "frame_interp"):    # (a group plays its content as it is)
                c.pop(k, None)
    project.link(root)
    return uses


def _times(v, a):
    """A value (or every key of a curve, with its handles' values) times a, to 6 places; text and other values stay."""
    if abs(a - 1) < 1e-9:
        return v
    if curves.is_animated(v):
        return dict(v, keys=[[k[0], round(k[1] * a, 6) if isinstance(k[1], (int, float)) else k[1]]
                             + [round(h * a, 6) if i in (1, 3) and isinstance(h, (int, float)) else h for i, h in enumerate(k[2:])]
                             for k in v["keys"]])
    return round(v * a, 6) if isinstance(v, (int, float)) and not isinstance(v, bool) else v


def _fit(w, h, W, H):
    """How much a w x h picture is scaled to fit into a W x H canvas."""
    return min(W / max(w, 1e-9), H / max(h, 1e-9))


def _px_times(v, a, whole=False):
    """A px value times a: a number, a vector (each part), {"value": ...} or a curve (every key and its handles' values); text,
    true / false and the like stay. whole: rounded to a whole number (an int parameter)."""
    if abs(a - 1) < 1e-9:
        return v
    if curves.is_animated(v):
        return dict(v, keys=[[k[0], _px_times(k[1], a, whole)] + [_px_times(h, a) if i in (1, 3) else h for i, h in enumerate(k[2:])]
                             for k in v["keys"]])
    if isinstance(v, dict) and "value" in v:
        return dict(v, value=_px_times(v["value"], a, whole))
    if isinstance(v, list):
        return [_px_times(x, a, whole) for x in v]
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return int(round(v * a)) if whole else round(v * a, 6)
    return v


def scale_effect_px(e, s, s1080):
    """The px numbers of effect e (its filter's @px parameters, fx.py) times s - s1080 for those in px of a 1080-high canvas -
    fixed values and keyframes; in a node effect its nodes' own, and the effect parameters a 參數輸入 gives into them.
    Expressions are left as they are. Returns how many numbers were changed."""
    params = e.get("params")
    if not isinstance(params, dict):
        return 0
    n = 0
    g = e.get("graph")
    if g:
        defs = {}
        for nid, node in g.get("nodes", {}).items():
            try:
                d = nodegraph.node_def(node)
            except Exception:                                # (a node whose filter file is gone)
                d = None
            defs[nid] = {q.name: q for q in d.params} if d is not None else {}
        for key in list(params):
            nid, _, name = key.rpartition(".")
            q = defs.get(nid, {}).get(name)
            if q is not None and q.px:
                params[key] = _px_times(params[key], s if q.px == "canvas" else s1080, q.type == "int")
                n += 1
        flat = nodegraph.flatten(g)
        fnodes, done = flat.get("nodes", {}), set()
        for l in flat.get("links", []):                      # an effect parameter a 參數輸入 (or the 輸入) gives into a px one
            src, out = fnodes.get(l["from"]), l.get("out")
            if not out or src is None or not nodegraph.gives_params(src, out) or out in done:
                continue
            sock = l["socket"]
            q = defs.get(l["to"], {}).get(sock[len(nodegraph.PARAM):] if sock.startswith(nodegraph.PARAM) else sock)
            k = nodegraph.expose_key(out)
            if q is not None and q.px and k in params:
                params[k] = _px_times(params[k], s if q.px == "canvas" else s1080, q.type == "int")
                done.add(out)
                n += 1
        return n
    try:
        d = fx.get(e.get("filter", ""))
    except Exception:
        return 0
    for q in d.params:
        if q.px and q.name in params:
            params[q.name] = _px_times(params[q.name], s if q.px == "canvas" else s1080, q.type == "int")
            n += 1
    return n


def _scale_camera(cam, ax, ay):
    """A camera's numbers (camera.py) for 解析度: its target and focus in half-canvas units; its lens so that it shows the content
    ay times as big as the new canvas's height has it (focal px = H / 2 / tan(fov / 2)); its depth of field's blur (光圈: of a 50th
    of the picture's height) the same."""
    for k, a in (("x", ax), ("tx", ax), ("y", ay), ("ty", ay), ("z", ay), ("tz", ay), ("focus", ay), ("aperture", ay)):
        if k in cam:
            cam[k] = _times(cam[k], a)
    if "fov" in cam and abs(ay - 1) > 1e-9:
        lens = lambda f: round(math.degrees(2 * math.atan(math.tan(math.radians(min(max(float(f), 1.0), 170.0)) / 2) / ay)), 6)
        if curves.is_animated(cam["fov"]) or isinstance(cam["fov"], (int, float)):
            cam["fov"] = _map_value(cam["fov"], lens)


def rescale_tracks(tracks, comps, old, new, s, effects=True, laid=False):
    """(resize_compound's work) The clips of tracks - on a canvas old (w, h) that becomes new - set so that each comes out s
    times its old size in px, its place from the middle s times as far (positions, 中心點 and 錨點, a text's size, a picture's
    fit, shapes, corners, shadows, 3D depths, cameras inside; effects: their px numbers too); in place. comps: the compounds
    compound clips show (theirs: c["compound"] when not there). laid: they are laid out (自動排版, layoutrun.py)."""
    W0, H0 = old
    W1, H1 = new
    ax, ay = s * W0 / W1, s * H0 / H1                      # half-canvas units: x, y and the pivots; ay: also z (half-heights) and
                                                           # px of a 1080-high canvas (a shadow's, 沿路徑's 偏移, particles')

    def grows(c):
        """How much c's scale is multiplied by for it to be s times its old size in px."""
        if c["type"] == "text":
            return s * H0 / H1
        if c["type"] in ("image", "video") and not c.get("asset") and not c.get("viz"):
            m = c.get("media") or {}
            if m.get("width") and m.get("height"):
                return s * _fit(m["width"], m["height"], W0, H0) / _fit(m["width"], m["height"], W1, H1)
        if c["type"] == "compound":
            k = comps.get(c.get("compound_id")) or c.get("compound") or {}
            if k.get("width") and k.get("height"):
                return s * _fit(k["width"], k["height"], W0, H0) / _fit(k["width"], k["height"], W1, H1)
        if project.is_group(c):
            return 1.0                                     # (its picture is the canvas; its clips are changed themselves)
        return s                                           # shapes, Audio Visualizers: their size is in canvas px

    def level(tracks, laid=False):
        clips = [c for t in tracks for c in t["clips"] if c.get("type") not in ("audio", "filter")]
        r = {c["id"]: grows(c) for c in clips}
        for c in clips:
            if laid and abs(r[c["id"]] - 1) > 1e-12:       # (how big it counts in its layout goes with its scale)
                c["layout"] = dict(c.get("layout") or {}, base=[k * r[c["id"]] for k in layoutrun.base_of(c)])
            tf = c.get("transform")
            if tf is not None:
                rp = r.get(c.get("parent"), 1.0)           # 父子綁定: its place and size are in its parent's space
                was = project.placed_tf(c, 0, W0, H0)
                piv, anc, held = _pivot(was), _anchor(was), c.get("parent") in r
                rel = c["type"] == "text" and tf.get("pivot_rel")         # (a text's can be in its box's widths / heights)
                unit = project.pivot_size(c, 0, W0, H0) if rel else (1.0, 1.0)
                for k, a in (("x", ax / rp), ("y", ay / rp), ("scale", r[c["id"]] / rp), ("scale_y", r[c["id"]] / rp), ("lay_x", ax), ("lay_y", ay)):
                    if k in tf or (k == "scale" and abs(a - 1) > 1e-12):
                        tf[k] = _times(tf.get(k, 1.0), a)
                for i, (k, a) in enumerate((("x", ax), ("y", ay))):
                    # 中心點: the same spot of the clip's picture (whose size before the clip's own scale changes by 1 / r); 錨點: a
                    # place on the canvas. What turning and scaling about the spot moves the clip by is made up for in x / y - or in the
                    # 錨點 of a clip bound to another, whose x / y are in that one's space (its 中心點 and 錨點 are not: parenting._at)
                    own = a / r[c["id"]]
                    d = a * piv[i] - own * piv[i]
                    if not rel:
                        for name, b in (("pivot_" + k, own), ("anchor_" + k, a)):
                            if name in tf:
                                tf[name] = _times(tf[name], b)
                    else:
                        d -= (a - own) * anc[i]            # (kept in the box's widths / heights it has changed by own)
                    if abs(d) > 1e-9 and held:
                        tf["anchor_" + k] = _map_value(tf.get("anchor_" + k, 0.0), lambda v: round(v - d / (unit[i] * own if rel else 1.0), 6))
                    elif abs(d) > 1e-9:
                        tf[k] = _map_value(tf.get(k, 0.0), lambda v: round(v + d, 6))
                if c["type"] in ("image", "video", "compound") and not c.get("asset"):
                    gone = r[c["id"]] * H1 / H0 / s        # 圓角: px of a 1080-high canvas on the clip's picture before its scale
                    for k in project.CORNERS:
                        if k in tf:
                            tf[k] = _times(tf[k], 1 / gone)
                for k in ("shadow_x", "shadow_y", "shadow_blur", "shadow_spread", "path_shift"):    # 陰影, 沿路徑's 偏移: px of a 1080-high canvas
                    if k in tf:
                        tf[k] = _times(tf[k], ay)
                if "z" in tf:                              # (3D: half-heights, as y)
                    tf["z"] = _times(tf["z"], ay / rp)
            if isinstance(c.get("camera"), dict) and (camera.is_clip(c) or project.is_group(c)):
                _scale_camera(c["camera"], ax, ay)         # (a compound clip's camera looks at its own compound: not this one)
            if effects:
                for e in c.get("effects") or ():
                    scale_effect_px(e, s, ay)
            if project.is_group(c) and "tracks" in c:
                level(c["tracks"], layoutrun.on(c.get("compound")))
                if layoutrun.on(c.get("compound")):
                    layoutrun.rescale(c["compound"]["auto_layout"], old, new, s)
        if effects:                                        # filter clips: no transform, their effects work on the canvas
            for c in (c for t in tracks for c in t["clips"] if c.get("type") == "filter"):
                for e in c.get("effects") or ():
                    scale_effect_px(e, s, ay)
    level(tracks, laid)


def resize_compound(root, kid, size, effects=True, scale=None):
    """解析度: compound kid (a plain, static or component one - not a timeline, nor a group's) becomes size (width, height), looking
    the same: its content is scaled as a whole by s = how much bigger it gets (the smaller of the two ways) and stays in the middle; when
    the proportions change, what is left over is empty, or cut off. Clips showing it fit it into their level as before (by its new
    proportions); compound masks made of it take them too. Positions, 中心點 and 錨點 are in half-canvas units and a text's size in px of
    a 1080-high canvas, a picture fits the canvas, a shape's size is in canvas px - each is set so that it comes out s times its old
    size in px; 3D depths (z), cameras and 沿路徑's 偏移 too. effects (同時縮放): the effects' own px numbers (a blur's size, a
    glow's radius... their filters' @px parameters, fx.py) are scaled the same way, so they look the same; expressions are not
    changed. scale: how much bigger the content gets instead of s (1.0: every clip keeps its size in px and its place from the
    middle - a canvas made bigger or smaller round its content, KiaseDesign's artboards). Returns the compound."""
    comp = (root.get("compounds") or {}).get(kid)
    if comp is None:
        raise EditError(tr("沒有這個複合片段"))
    if comp.get("fit") or comp.get("canvas") == "parent":
        raise EditError(tr("時間線和群組的大小跟著外層，不能自己改"))
    W1, H1 = (int(v) for v in size)
    if W1 < 1 or H1 < 1 or max(W1, H1) > 16384:
        raise EditError(tr("大小要在 1 到 16384 像素之間"))
    W0, H0 = comp.get("width") or root.get("width", 1920), comp.get("height") or root.get("height", 1080)
    if (W0, H0) == (W1, H1):
        return comp
    s = min(W1 / W0, H1 / H0) if scale is None else float(scale)
    ax, ay = s * W0 / W1, s * H0 / H1
    comps = root["compounds"]
    laid = layoutrun.on(comp)
    rescale_tracks(comp["tracks"], comps, (W0, H0), (W1, H1), s, effects, laid)
    if laid:
        layoutrun.rescale(comp["auto_layout"], (W0, H0), (W1, H1), s)
    if isinstance(comp.get("camera"), dict):
        _scale_camera(comp["camera"], ax, ay)
    comp["width"], comp["height"] = W1, H1
    for k in comps.values():                               # compound masks made of it: its new proportions, fitted into the clip
        for c in project.walk_clips(k.get("tracks") or []):
            m = c.get("mask")
            if m and m.get("kind") == "compound" and m.get("compound_id") == kid:
                a, b = _aspect(c), W1 / H1
                m["w"], m["h"] = (1.0, round(a / b, 4)) if b > a else (round(b / a, 4), 1.0)
    project.link(root)
    return comp


def set_group_matte(proj, clip_id, on=None, show=None, invert=None, body=None, t=None):
    """A group's 遮罩: its bottom track's clips cut the clips above them (on), and are drawn
    too (show) - else only their shape counts; invert (反轉遮罩): the clips above are kept
    where the bottom ones are not (a hole in their shape); body (顯示主體, on unless set
    off): the clips above are drawn at all. One this clip has keyframes for is set at clip time t, for this clip alone;
    without them it is the compound's, shared by every clip that shows it."""
    _, g = find(proj, clip_id)
    if not project.is_group(g):
        raise EditError(tr("這不是群組"))
    for key, value in (("on", on), ("show", show), ("invert", invert), ("body", body)):
        if value is not None:
            set_param(proj, clip_id, "matte_keys", key, bool(value), t)
    return g


def set_group_boolean(proj, clip_id, op):
    """路徑運算 of a group (非破壞性): its shapes and texts are drawn as one path, combined by op ("union", "subtract", "intersect",
    "xor"), painted as the bottom one; None draws the clips as they are again. Kept in the group's matte (shared like it)."""
    _, g = find(proj, clip_id)
    if not project.is_group(g):
        raise EditError(tr("這不是群組"))
    if op not in (None, "union", "subtract", "intersect", "xor"):
        raise EditError(tr("沒有這個運算"))
    m = g.setdefault("matte", dict(GROUP_MATTE_DEFAULT))
    if op:
        m["boolean"] = op
    else:
        m.pop("boolean", None)
    return g


def set_group_anchor(proj, clip_id, on):
    """中心點跟隨最下層物件 (project.anchor_of): the clips above a group's bottom object count
    their x / y from its centre. They stay where they are: each one's x / y loses (or, turned
    off, gets back) the bottom object's centre at its own start."""
    _, g = find(proj, clip_id)
    if not project.is_group(g):
        raise EditError(tr("這不是群組"))
    holder = g.get("compound") or g                      # (its compound keeps it: every clip showing it alike)
    if project.group_anchor(g) == bool(on):
        return g
    if on and layoutrun.on(holder):
        raise EditError(tr("自動排版決定了圖層的位置，不能再跟隨最下層物件"))
    holder["anchor"] = True                              # (anchored() reads the moves with it on)
    moves = [(k, project.anchored(g, t, k["start_us"])) for t in g["tracks"] for k in t["clips"]]
    sign = -1 if on else 1
    for k, (ax, ay) in moves:
        ktf = k.get("transform")
        if ktf is not None and (ax or ay):
            ktf["x"] = _map_value(ktf.get("x", 0.0), lambda v: v + sign * ax)
            ktf["y"] = _map_value(ktf.get("y", 0.0), lambda v: v + sign * ay)
    holder["anchor"] = bool(on)
    return g


def set_backdrop(proj, clip_id, on=None, hide=None, t=None):
    """套用至背景 (on) and 隱藏本體 (hide) of a clip's effects (project.backdrop_of); one with keyframes, at clip time t."""
    _, c = find(proj, clip_id)
    if c["type"] not in VISUAL or c["type"] == "filter":
        raise EditError(tr("只有畫面片段可以把效果套用到背景"))
    for key, value in (("on", on), ("hide", hide)):
        if value is not None:
            set_param(proj, clip_id, "backdrop", key, bool(value), t)
    if c.get("backdrop"):
        c["backdrop"] = dict({"on": False, "hide": False}, **c["backdrop"])
    return c


def set_fx_through(proj, clip_id, on, t=None):
    """效果穿透 of a compound clip (project.passes_through); with keyframes, at clip time t."""
    _, c = find(proj, clip_id)
    if c["type"] != "compound":
        raise EditError(tr("只有複合片段可以讓效果穿透"))
    return set_param(proj, clip_id, "clip", "fx_through", bool(on), t)


def set_mask_invert(proj, clip_id, invert, t=None):
    _, c = find(proj, clip_id)
    if not c.get("mask"):
        raise EditError("clip has no mask")
    return set_param(proj, clip_id, "mask", "invert", bool(invert), t)


# -- filters ----------------------------------------------------------------------------------------
VISUAL = ("image", "video", "text", "compound", "filter", "group")
FILTER_DEFAULT_US = 5_000_000


def new_effect_id():
    return "e" + uuid.uuid4().hex[:8]


def add_effect(proj, clip_id, ref):
    """Put filter `ref` ("builtin:blur" or a filter file) on a clip, after the others."""
    _, c = find(proj, clip_id)
    if c["type"] not in VISUAL:
        raise EditError("filters go on pictures, videos, texts, compound clips and filter clips")
    e = fx.new_effect(ref, new_effect_id())
    c.setdefault("effects", []).append(e)
    return e


# -- node graph effects (nodegraph.py) ---------------------------------------------------------------
def _graph(c, effect_id):
    e = _effect(c, effect_id)
    if e.get("filter") not in fx.EDITED:
        raise EditError(tr("這不是節點效果"))
    if e["filter"] == fx.TEXTFX:                         # (its parameters are the text's variables, as they are now)
        e["graph"]["exposed"] = textnodes.exposed_of(c["text"])
    return e, e["graph"]


def graph_effects(c, t=0):
    """What of clip c the node editor can show: its node effects, and - a text whose 文字節點 are on - those (at clip time t)."""
    own = [textnodes.effect_of(c["text"], t)] if textnodes.is_on(c.get("text")) else []
    return own + [e for e in c.get("effects") or [] if e.get("filter") in fx.GRAPHS]


def _of_text(e):
    """Whether e is a text's own nodes: what an effect alone can have is refused there."""
    return e["filter"] == fx.TEXTFX


def _link_made(c, e, g, dst, socket):
    """A link was just made into `socket` of node dst: what the node is set to follows what it brings."""
    nodegraph.adapt_mix(g, e["params"], dst, socket)
    if _of_text(e):
        textnodes.link_made(c["text"], dst, socket)


def set_text_nodes(proj, clip_id, on):
    """文字節點 on or off; on for the first time: the words straight through. Off, the graph stays. Returns the nodes (None: it has none)."""
    _, c = find(proj, clip_id)
    if c["type"] != "text":
        raise EditError("not a text clip")
    if on and textnodes.of(c["text"]) is None:
        c["text"]["nodes"] = textnodes.new(new_effect_id())
    e = textnodes.of(c["text"])
    if e is not None:
        e["on"] = bool(on)
    return e


def add_graph_node(proj, clip_id, effect_id, node, x=0.0, y=0.0):
    """Add a node to a node effect: {"type": "filter", "ref": ...}, {"type": "source", "kind": "image" |
    "video" | "compound" | "track" | "shape"} (placed on the clip as a mask is: chosen next, set_effect_source_media). Returns
    its id."""
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    inside = node.get("group")                           # (added while looking inside a group: it is a member)
    if _of_text(e) and not textnodes.allows(node):
        raise EditError(tr("文字節點裡不能新增這種節點"))
    if node["type"] == nodegraph.GROUP and node.get("vfx"):          # (a use of a VFX Node)
        return add_vfx_group(proj, clip_id, effect_id, node["vfx"], x, y, inside)
    if node["type"] == nodegraph.FILTER:
        d = fx.get(node["ref"])
        values = node.get("set") or {}                   # (a menu choice the node starts with: the search's 數學 ▸ 向下取整)
        rack_pick = {k: node[k] for k in ("value", "kind") if k in node} if nodegraph.valuenodes.is_rack(node) else {}
        node = {"type": nodegraph.FILTER, "ref": node["ref"], **rack_pick}     # (全局參數: the parameter it reads, picked in the add menu)
    elif node["type"] == nodegraph.PARAMS and any(n.get("type") == nodegraph.PARAMS for n in g["nodes"].values()):
        node = {**node, "used_only": True}               # (another 參數輸入: it lists what it is used for, the first one lists them all)
    elif node["type"] == nodegraph.SOURCE:
        if node.get("kind") not in nodegraph.SOURCE_KINDS:
            raise EditError(tr("來源節點要是圖片、影片、複合片段、軌道、形狀、文字、波形、頻譜或頻譜資料"))
        shape = node.get("shape")
        slot = node.get("slot")                          # 轉場 ▸ A / B (a transition's placeholder: a 軌道 source that reads it)
        preset = node.get("preset")                      # (a text node: looks to start with)
        asset = node.get("asset")                        # {"key": a shape preset of assets.py, "colors": (c1, c2)}
        colors = (asset or {}).get("colors")
        if asset:
            preset = assets.get(asset.get("key", ""))
            if node["kind"] != "shape" or preset is None or preset.cat not in assets.NODE_CATS and preset.key != nodegraph.DRAWN:
                raise EditError(tr("這不是內建形狀"))
            asset = {"key": preset.key, "family": preset.family}
        node = {"type": nodegraph.SOURCE, "kind": node["kind"], **({"asset": asset} if asset else {}),
                **({"op": node["op"] if node.get("op") in dict(nodegraph.VECOPS) else "add"} if node["kind"] == nodegraph.VECTOR else {}),
                **({"svg": True} if node["kind"] == "image" and node.get("svg") else {})}
    elif node["type"] in (nodegraph.INPUT, nodegraph.PARAMS, nodegraph.REROUTE, nodegraph.VIEWER):
        node = {"type": node["type"]}
    elif node["type"] == nodegraph.STRING:                 # (Blender's String constant: words for a text node)
        node = {"type": nodegraph.STRING, "value": str(node.get("value", tr("文字", "name")))}
    elif node["type"] == nodegraph.FONT:                   # (Blender's Font constant: a font file for a text node)
        node = {"type": nodegraph.FONT, "value": str(node.get("value") or project.DEFAULT_FONT)}
    elif node["type"] == nodegraph.FRAME:
        node = nodegraph.frame_defaults(node)
    elif node["type"] == nodegraph.SOUND_SOURCE:
        node = {"type": nodegraph.SOUND_SOURCE}
    elif node["type"] == nodegraph.SOUND_LEVEL:
        node = {"type": nodegraph.SOUND_LEVEL, "meter": {k: soundmeter.DEFAULTS[k] for k in soundmeter.DEFAULTS}}
    elif node["type"] == nodegraph.LFO:
        node = {"type": nodegraph.LFO, "lfo": lfo.make(**{k: v for k, v in (node.get("lfo") or {}).items() if k in lfo.make()})}
    else:
        raise EditError(tr("不能新增這種節點"))
    if inside and (g["nodes"].get(inside) or {}).get("type") == nodegraph.GROUP:
        node["group"] = inside
    try:
        nid = nodegraph.add_node(g, node, x, y)
    except nodegraph.GraphError as exc:
        raise EditError(str(exc)) from exc
    if node["type"] == nodegraph.FILTER:
        for k, v in fx.default_params(d).items():
            e["params"][nodegraph.param_key(nid, k)] = v
        for k, v in values.items():
            q = next((q for q in d.params if q.name == k), None)
            if q is not None and (v in q.items if q.type == "menu" else q.type not in ("color", "image", "curve")
                                  or isinstance(v, (list, tuple))):
                e["params"][nodegraph.param_key(nid, k)] = copy.deepcopy(v)
    elif node["type"] == nodegraph.SOUND_SOURCE:            # (which channel: chosen in the node, set_graph_sound)
        e.setdefault("sources", {})[nid] = {"kind": "sound", "level": "", "channel": ""}
    elif node["type"] == nodegraph.SOURCE:
        set_effect_source(proj, clip_id, effect_id, nid, node["kind"])
        if node["kind"] == "track" and slot in ("a", "b"):   # 轉場 ▸ A / B: the placeholder, wherever its layer goes
            _slot_source(proj, e, nid, slot)
        if node["kind"] == "shape" and shape:
            set_effect_shape(proj, clip_id, effect_id, nid, shape)
        if node["kind"] == nodegraph.VECTOR:             # (its operation: a parameter of the effect)
            for q in nodegraph.vecop_def(node).params:
                e["params"][nodegraph.param_key(nid, q.name)] = copy.deepcopy(q.default)
        if node["kind"] in nodegraph.SOUND_PICTURES:
            for q in nodegraph.soundpic_def(g["nodes"][nid]).params:
                e["params"][nodegraph.param_key(nid, q.name)] = copy.deepcopy(q.default)
        if node["kind"] == "text":                       # (its fields: parameters of the effect; a preset of the 內建素材 tab sets some)
            for q in nodegraph.text_def(node).params:
                e["params"][nodegraph.param_key(nid, q.name)] = copy.deepcopy(q.default)
            for k, v in (preset or {}).items():
                key = nodegraph.param_key(nid, k)
                if key in e["params"]:
                    e["params"][key] = nodegraph.text_value(k, v)
        if asset:                                        # (its fields: parameters of the effect; its frame keeps the preset's proportions)
            d = nodegraph.asset_def(node)
            for q in d.params:
                e["params"][nodegraph.param_key(nid, q.name)] = copy.deepcopy(q.default)
            c1, c2 = colors or ("#ffffff", "#000000")
            preset = assets.get(asset["key"])
            made = assets.make(preset, c1, c2, 1920, 1080)       # (a solid or gradient of the tab keeps its own colours, as on the timeline)
            names = {q.name for q in d.params}
            for k in ("color", "color2", "stroke_color"):
                if k in names and k in made and asset["key"] != nodegraph.DRAWN:
                    e["params"][nodegraph.param_key(nid, k)] = assets.to_rgba(made[k], (0.0, 0.0, 0.0, 1.0))
            src = e["sources"][nid]
            if preset.cat == "shape":
                src["h"] = round(min(1.0, src["w"] * made["h"] / max(made["w"], 1)), 4)
            else:                                        # (what is drawn is across the whole clip; a solid or gradient fills the clip's frame, as it fills the canvas on the timeline)
                src["w"] = src["h"] = 1.0
            if asset["key"] == nodegraph.DRAWN:
                src["paths"] = []
    other = nodegraph.pair_of(node)
    if other is not None:                                # (a zone's input: its output comes with it, as Blender adds a zone)
        if inside:
            other["group"] = inside
        oid = add_graph_node(proj, clip_id, effect_id, other, x + 360.0, y)
        g["nodes"][nid]["pair"], g["nodes"][oid]["pair"] = oid, nid
        vec = node["type"] == nodegraph.SOURCE
        g["links"].append({"from": nid, "to": oid, "socket": "v1" if vec else "src", **({} if vec else {"out": "element"})})
    return nid


def graph_of(proj, clip_id, effect_id):
    """The node graph of effect effect_id of clip clip_id."""
    _, c = find(proj, clip_id)
    return _graph(c, effect_id)[1]


def remove_graph_node(proj, clip_id, effect_id, nid, _pair=True):
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    node = g["nodes"].get(nid)
    if node is None:
        raise EditError(tr("找不到這個節點"))
    if node["type"] == nodegraph.OUTPUT:
        raise EditError(tr("輸出節點不能刪除"))
    other = nodegraph.partner(g, nid) if _pair else None
    if other is not None and other in g["nodes"]:        # (a zone goes as a whole: its other end with it)
        remove_graph_node(proj, clip_id, effect_id, other, False)
    gone = {nid}                                         # (a group goes with its members, at any depth)
    todo = [nid]
    while todo:
        for m in nodegraph.members(g, todo.pop()):
            gone.add(m)
            todo.append(m)
    nodegraph.remove_node(g, nid)
    for n in gone:
        for k in [k for k in e["params"] if k.startswith(n + ".")]:
            del e["params"][k]
        (e.get("sources") or {}).pop(n, None)
    if "sources" in e and not e["sources"]:
        e.pop("sources")


def group_graph_nodes(proj, clip_id, effect_id, ids, label=None):
    """Box nodes ids up in a group node (Ctrl+G); returns its id."""
    _, c = find(proj, clip_id)
    _, g = _graph(c, effect_id)
    e = _effect(c, effect_id)
    if _of_text(e):
        raise EditError(tr("文字節點裡還不能用群組"))
    try:
        gid = nodegraph.make_group(g, ids, label)
    except nodegraph.GraphError as exc:
        raise EditError(str(exc)) from exc
    vfxtree.bind(_root(proj), e, e["params"], gid, label)               # (the group is a VFX Node: its members are the tree's)
    nodegraph.fill_group_values(g, e["params"])
    return gid


def ungroup_graph(proj, clip_id, effect_id, gid):
    """Take a group apart (Ctrl+Alt+G)."""
    _, c = find(proj, clip_id)
    _, g = _graph(c, effect_id)
    try:
        nodegraph.ungroup(g, gid)
    except nodegraph.GraphError as exc:
        raise EditError(str(exc)) from exc


def group_port(proj, clip_id, effect_id, gid, member, socket=None, out=None, name=None):
    """Inside group gid: socket of member is fed by the group's input name (a new one when None), or - with out -
    the group's output name is member's output out."""
    _, c = find(proj, clip_id)
    _, g = _graph(c, effect_id)
    try:
        if out is not None:
            return nodegraph.group_output(g, gid, member, out, name)
        got = nodegraph.group_input(g, gid, member, socket, name)
    except nodegraph.GraphError as exc:
        raise EditError(str(exc)) from exc
    nodegraph.fill_group_values(g, _effect(c, effect_id)["params"])
    return got


GROUP_FIELDS_IFACE = ("label", "lo", "hi", "default")


def edit_group_socket(proj, clip_id, effect_id, gid, kind, name, fields):
    """The interface of group gid (Blender's group interface): input or output `name` (kind "input" / "output") gets a new
    label; a number input also its range (lo, hi) and default - the value a new group node starts at (the ones there keep
    theirs, held inside the new range)."""
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    node = g["nodes"].get(gid)
    if node is None or node["type"] != nodegraph.GROUP:
        raise EditError(tr("這不是群組"))
    item = next((x for x in node.get("inputs" if kind == "input" else "outputs") or [] if x["name"] == name), None)
    if item is None:
        raise EditError(tr("找不到這個插槽"))
    fields = {k: v for k, v in fields.items() if k in GROUP_FIELDS_IFACE}
    if "label" in fields:
        item["label"] = str(fields.pop("label")).strip() or item["label"]
    if not fields:
        return
    q = nodegraph.group_input_param(g, gid, name) if kind == "input" else None
    if q is None:
        raise EditError(tr("這個插槽沒有範圍"))
    conv = (lambda v: int(round(float(v)))) if q.type == "int" else float
    lo, hi = conv(fields.get("lo", q.lo)), conv(fields.get("hi", q.hi))
    if lo > hi:
        lo, hi = hi, lo
    item["lo"], item["hi"] = lo, hi
    if "default" in fields or "default" in item:
        item["default"] = min(hi, max(lo, conv(fields.get("default", item.get("default", q.default)))))
    key = nodegraph.group_value_key(gid, name)
    v = e["params"].get(key)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        e["params"][key] = min(hi, max(lo, conv(v)))


def move_group_socket(proj, clip_id, effect_id, gid, kind, name, delta):
    """Input or output `name` of group gid one place up (-1) or down (1) among its kind."""
    _, c = find(proj, clip_id)
    _, g = _graph(c, effect_id)
    node = g["nodes"].get(gid)
    if node is None or node["type"] != nodegraph.GROUP:
        raise EditError(tr("這不是群組"))
    xs = node.get("inputs" if kind == "input" else "outputs") or []
    i = next((i for i, x in enumerate(xs) if x["name"] == name), None)
    if i is None:
        raise EditError(tr("找不到這個插槽"))
    j = i + delta
    if 0 <= j < len(xs):
        xs[i], xs[j] = xs[j], xs[i]


def remove_group_socket(proj, clip_id, effect_id, gid, kind, name):
    """Take input or output `name` away from group gid (the links through it go; the nodes inside stay)."""
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    node = g["nodes"].get(gid)
    if node is None or node["type"] != nodegraph.GROUP:
        raise EditError(tr("這不是群組"))
    if kind == "output":
        nodegraph.group_unplug(g, gid, output=name)
        return
    node["inputs"] = [x for x in node.get("inputs") or [] if x["name"] != name]
    g["links"] = [l for l in g["links"] if not (l["to"] == gid and l["socket"] == name)]
    e["params"].pop(nodegraph.group_value_key(gid, name), None)


def group_unplug(proj, clip_id, effect_id, gid, member=None, socket=None, output=None):
    _, c = find(proj, clip_id)
    _, g = _graph(c, effect_id)
    nodegraph.group_unplug(g, gid, member, socket, output)


def rename_graph_group(proj, clip_id, effect_id, gid, label):
    _, c = find(proj, clip_id)
    node = _graph(c, effect_id)[1]["nodes"].get(gid)
    if node is None or node["type"] != nodegraph.GROUP:
        raise EditError(tr("這不是群組"))
    node["label"] = label.strip() or tr("群組", "name")


def rename_graph_node(proj, clip_id, effect_id, nid, label):
    """The name a node is shown under in the editor (the head); empty: the node's own name again. A group's and a
    frame's empty name is their default one."""
    _, c = find(proj, clip_id)
    node = _graph(c, effect_id)[1]["nodes"].get(nid)
    if node is None or node["type"] in (nodegraph.REROUTE,):
        raise EditError(tr("這個節點不能改名"))
    label = (label or "").strip()
    if node["type"] == nodegraph.GROUP:
        node["label"] = label or tr("群組", "name")
    elif label or node["type"] == nodegraph.FRAME:
        node["label"] = label
    else:
        node.pop("label", None)


def _slot_source(level, e, nid, slot):
    """Source node nid of effect e made to read placeholder slot ("a" / "b") of transition level: a 軌道 source of the clip
    itself (its id: it stays that clip wherever it is moved), so A or B where the transition is used."""
    layer = transitions.slots(level).get(slot) if transitions.is_transition(level) else None
    if layer is None:
        raise EditError(tr("只有在轉場裡才有 A 和 B"))
    track = next(t for t in project.all_tracks(level["tracks"]) if layer in t["clips"])
    e["sources"][nid].update(track_id=track["id"], clip_id=layer["id"], trk_w=int(level.get("width") or transitions.WIDTH),
                             trk_h=int(level.get("height") or transitions.HEIGHT))


def add_graph_node_feeding(proj, clip_id, effect_id, node, x, y, dst, socket):
    """A node added where a link dragged out of input `socket` of node dst was let go: its output goes into that input. A
    constant (数值, 顏色...) starts at the value the input held; a 參數輸入 node makes the input's value a parameter of the
    effect (for what only those can feed). Returns the new node's id."""
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    value = nodegraph.socket_value(g, e["params"], dst, socket)
    nid = add_graph_node(proj, clip_id, effect_id, node, x, y)
    if _of_text(e) and node["type"] == nodegraph.PARAMS:             # (one of the text's variables: node["out"])
        connect_graph(proj, clip_id, effect_id, nid, dst, socket, node.get("out"))
        return nid
    if node["type"] == nodegraph.PARAMS:
        expose_graph_param(proj, clip_id, effect_id, nid, dst, socket)
        return nid
    connect_graph(proj, clip_id, effect_id, nid, dst, socket)
    if node["type"] == nodegraph.FILTER and value is not None:
        for k, v in nodegraph.constant_params(node["ref"], value).items():
            e["params"][nodegraph.param_key(nid, k)] = v
    return nid


def connect_graph(proj, clip_id, effect_id, src, dst, socket, out=None):
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    try:
        nodegraph.connect(g, src, dst, socket, out or None)
    except nodegraph.GraphError as exc:
        raise EditError(str(exc)) from exc
    _link_made(c, e, g, dst, socket)


def relink_graph(proj, clip_id, effect_id, src, dst, socket, out, old_dst, old_socket):
    """Connect src -> dst.socket and free the place the link was picked up from (old_dst.old_socket): the link moves."""
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    try:
        nodegraph.disconnect(g, old_dst, old_socket)
        nodegraph.connect(g, src, dst, socket, out or None)
    except nodegraph.GraphError as exc:
        raise EditError(str(exc)) from exc
    _link_made(c, e, g, dst, socket)


def set_effect_overscan(proj, clip_id, effect_id, value):
    """A node effect's 延伸範圍: "auto" (a margin when the graph moves the picture), or 0 / 25 / 50 / 100 (% of the frame on each side)."""
    _, c = find(proj, clip_id)
    e, _g = _graph(c, effect_id)
    if value in (None, "auto"):
        e.pop("overscan", None)
    elif value in nodegraph.OVERSCAN_STEPS:
        e["overscan"] = value
    else:
        raise EditError(tr("延伸範圍要是自動、0、25、50 或 100"))
    return e


def set_effect_linear(proj, clip_id, effect_id, on):
    """A node effect's 線性光: its nodes work on pictures (and colours) in linear light, as Blender's compositor does."""
    _, c = find(proj, clip_id)
    e, _g = _graph(c, effect_id)
    if on:
        e["linear"] = True
    else:
        e.pop("linear", None)
    return e


def node_item(proj, clip_id, effect_id, nid, action, sock="", name="", src="", out=""):
    """A node with options of its own (Menu Switch): action "add" (a new option at the end, named `name`; src: a node whose picture
    goes into it - the link let go on the empty socket), "rename" (option `sock`), "remove", "up" or "down". Returns the socket."""
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    if nid not in g["nodes"]:
        raise EditError(tr("找不到這個節點"))
    try:
        if action == "add":
            sock = nodegraph.add_item(g, e["params"], nid, name or None)
            if src:
                nodegraph.connect(g, src, nid, sock, out or None)
        elif action == "rename":
            nodegraph.rename_item(g, e["params"], nid, sock, name)
        elif action == "remove":
            nodegraph.remove_item(g, e["params"], nid, sock)
        elif action in ("up", "down"):
            nodegraph.move_item(g, e["params"], nid, sock, -1 if action == "up" else 1)
        elif action == "insert":                             # (組成列表: a link let go on its socket - sock: "<node>\x1f<socket>" it was picked up from, name: the place)
            old = tuple(sock.split("\x1f", 1)) if "\x1f" in sock else None
            sock = nodegraph.list_insert(g, nid, src, out or None, int(name) if name != "" else None, old)
        elif action == "place":                              # (... one of its links dragged to another place: name)
            nodegraph.list_place(g, nid, sock, int(name or 0))
        else:
            raise EditError(tr("不知道這個動作"))
    except nodegraph.GraphError as exc:
        raise EditError(str(exc)) from exc
    return sock


def expose_graph_param(proj, clip_id, effect_id, src, dst, socket):
    """Drag out of a 參數輸入 node's empty socket onto a parameter: it becomes a parameter of the effect (the 效果
    panel shows it) and is bound to that one. Returns its name."""
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    if _of_text(e):
        raise EditError(tr("變數在屬性面板的內容下面新增"))
    try:
        return nodegraph.expose(g, e["params"], src, dst, socket, e.get("sources"))
    except nodegraph.GraphError as exc:
        raise EditError(str(exc)) from exc


def add_exposed_param(proj, clip_id, effect_id, kind, label=None):
    """The 參數 panel's 新增參數: a parameter of the effect made by hand, of type kind. Returns its name."""
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    if _of_text(e):
        raise EditError(tr("變數在屬性面板的內容下面新增"))
    try:
        return nodegraph.add_exposed(g, e["params"], kind, label)
    except nodegraph.GraphError as exc:
        raise EditError(str(exc)) from exc


def remove_exposed_param(proj, clip_id, effect_id, name):
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    nodegraph.remove_exposed(g, e["params"], name)


# -- VFX Nodes: node effects shared by link (project.py _share_vfx) --------------------------------------------
def _vfx(proj, vid):
    m = (proj.get("vfx_nodes") or {}).get(vid)
    if m is None:
        raise EditError(tr("找不到這個 VFX Node"))
    return m


def new_vfx_node(proj, name=None, graph=None, sources=None, params=None, path=False):
    """A VFX Node of the project: blank (path: a 路徑效果's) unless given a graph (and its sources, and the parameters new uses start at).
    Returns its id."""
    nodes = proj.setdefault("vfx_nodes", {})
    vid = project.new_vfx_id(proj)
    nodes[vid] = {"id": vid, "name": (name or "").strip() or f"VFX Node {len(nodes) + 1}",
                  "graph": graph if graph is not None else nodegraph.new_graph(path=path), "sources": sources if sources is not None else {}}
    nodes[vid]["params"] = copy.deepcopy(params) if params is not None else nodegraph.default_params(nodes[vid]["graph"])
    vfxtree.adopt_effect(proj, nodes[vid])               # (group nodes of a preset meet this project's VFX Nodes)
    return vid


def takes_path_effect(c):
    """Whether clip c has the outline a 路徑效果 works on."""
    return c["type"] in VISUAL and assets.has_outline(c)


def only_outlines():
    """Why something without outlines cannot have a 路徑效果, in words."""
    return tr("路徑效果只能用在形狀、文字和 SVG 圖片上")


def vfx_as_effect(proj, vid):
    """VFX Node vid as an effect that stands alone (what a 效果預設 file keeps): its graph, sources and the values uses start at."""
    m = _vfx(proj, vid)
    if vfxtree.is_tree(m):                               # (a node group: with the 輸入 and the 輸出 it needs)
        return _wrap_tree(proj, vid)
    e = fx.new_effect(vfxtree.filter_of(m), "")
    e.update(graph=m["graph"], sources=m.get("sources") or {})
    e["params"].update(m.get("params") or {})
    return e


def add_vfx_effect(proj, clip_id, vid, index=None, level=None):
    """Put a use of VFX Node vid on a clip (of `level`, the open compound's content, else the project): the same graph as every
    other use, parameter values of its own (the node's to start)."""
    m = _vfx(proj, vid)
    _, c = find(level or proj, clip_id)
    if c["type"] not in VISUAL:
        raise EditError("filters go on pictures, videos, texts, compound clips and filter clips")
    if vfxtree.is_path(m) and not takes_path_effect(c):
        raise EditError(only_outlines())
    if vfxtree.is_tree(m):                               # (a node group: a node effect that is the input, the group and the output)
        e = _wrap_tree(proj, vid)
        es = c.setdefault("effects", [])
        es.insert(len(es) if index is None else max(0, min(index, len(es))), e)
        return e
    e = fx.new_effect(vfxtree.filter_of(m), new_effect_id())
    e["vfx"] = vid
    e["params"].update(copy.deepcopy(m.get("params") or {}))
    if not m.get("params"):                              # (a node made before it kept its settings: those of a use it already has)
        for _c, used in project.vfx_uses(proj).get(vid, ())[:1]:
            e["params"].update({k: copy.deepcopy(v) for k, v in used["params"].items() if not k.startswith(project.EXPOSE_PREFIX)})
    project._share_vfx(proj, e)
    es = c.setdefault("effects", [])
    es.insert(len(es) if index is None else max(0, min(index, len(es))), e)
    return e


def _wrap_tree(proj, vid):
    """A node effect made of Input → the group node of VFX Node vid → Output (the first input and output sockets joined)."""
    m = proj["vfx_nodes"][vid]
    e = fx.new_effect(vfxtree.filter_of(m), new_effect_id())
    g = e["graph"]
    gid = nodegraph.add_node(g, {"type": nodegraph.GROUP, "label": m["name"], "vfx": vid, "inputs": [], "outputs": []}, 0.0, 0.0, base="group")
    e["params"] = {}
    vfxtree.materialise(proj, e, [e["params"]], gid)
    node = g["nodes"][gid]
    g["links"] = []
    if node["inputs"]:
        g["links"].append({"from": "input", "to": gid, "socket": node["inputs"][0]["name"]})
    if node["outputs"]:
        g["links"].append({"from": gid, "to": "output", "socket": "src", "out": node["outputs"][0]["name"]})
    elif node["inputs"]:
        pass
    e["params"].update(nodegraph.default_params(g))
    return e


def add_vfx_filter_clip(proj, vid, at_us, track_id=None, own_track=False, level=None):
    """A filter clip (add_filter_clip) whose one effect is a use of VFX Node vid, over what is below it while it lasts."""
    m = _vfx(proj, vid)
    if vfxtree.is_path(m):
        raise EditError(only_outlines())
    clip = add_filter_clip(level or proj, fx.GRAPH, at_us, track_id=track_id, own_track=own_track)
    if vfxtree.is_tree(m):
        e = _wrap_tree(proj, vid)
    else:
        e = fx.new_effect(fx.GRAPH, new_effect_id())
        e["vfx"] = vid
        e["params"].update(copy.deepcopy(m.get("params") or {}))
        project._share_vfx(proj, e)
    clip["effects"] = [e]
    clip["name"] = m["name"]
    return clip


def vfx_from_effect(proj, clip_id, effect_id, name=None, level=None):
    """A node effect or a 路徑效果 of a clip becomes a VFX Node (and this clip's use of it). Returns its id."""
    _, c = find(level or proj, clip_id)
    e = _effect(c, effect_id)
    if e.get("filter") not in fx.GRAPHS:
        raise EditError(tr("這不是節點效果"))
    if e.get("vfx"):
        raise EditError(tr("這已經是 VFX Node"))
    vid = new_vfx_node(proj, name, e["graph"], e.setdefault("sources", {}), e["params"])
    e["vfx"] = vid
    return vid


def unshare_vfx(proj, clip_id, effect_id):
    """This use of a VFX Node gets a graph of its own (a copy): editing it no longer changes the others."""
    _, c = find(proj, clip_id)
    e = _effect(c, effect_id)
    if not e.get("vfx"):
        raise EditError(tr("這不是 VFX Node"))
    e["graph"], e["sources"] = copy.deepcopy(e["graph"]), copy.deepcopy(e.get("sources") or {})
    del e["vfx"]


def rename_vfx_node(proj, vid, name):
    name = (name or "").strip()
    if not name:
        raise EditError(tr("名字不能是空的"))
    m = _vfx(proj, vid)
    was, m["name"] = m["name"], name
    if vfxtree.is_tree(m):                               # (the group nodes that still carry its name follow it)
        graphs = [owner["graph"] for owner, _ps in vfxtree._holders(proj)] + [r["graph"] for r in proj["vfx_nodes"].values() if vfxtree.is_tree(r)]
        for g in graphs:
            for n in g["nodes"].values():
                if vfxtree.is_bound(n) and n["vfx"] == vid and n.get("label") == was:
                    n["label"] = name


def delete_vfx_node(proj, vid):
    """Delete VFX Node vid; every clip that used it keeps the effect, as a copy of its own."""
    m = _vfx(proj, vid)
    if vfxtree.is_tree(m):                               # (a node group: its users keep the members, as groups of their own)
        for owner, _ps in vfxtree._holders(proj):
            for n in owner["graph"]["nodes"].values():
                if vfxtree.is_bound(n) and n["vfx"] == vid:
                    del n["vfx"]
        for rec in proj["vfx_nodes"].values():           # (a tree that holds it keeps what it held)
            if vfxtree.is_tree(rec):
                for h, n in list(rec["graph"]["nodes"].items()):
                    if vfxtree.is_bound(n) and n["vfx"] == vid:
                        sub = vfxtree.expand(proj, vid)
                        n.pop("vfx")
                        n["inputs"], n["outputs"] = vfxtree._put(rec["graph"]["nodes"], rec["graph"]["links"], rec.setdefault("sources", {}),
                                                                  [rec.setdefault("params", {})], sub, h + "/", h)
        del proj["vfx_nodes"][vid]
        return
    for c, e in project.vfx_uses(proj)[vid]:
        e["graph"], e["sources"] = copy.deepcopy(e["graph"]), copy.deepcopy(e.get("sources") or {})
        del e["vfx"]
    del proj["vfx_nodes"][vid]


def duplicate_vfx_node(proj, vid):
    m = _vfx(proj, vid)
    if vfxtree.is_tree(m):
        new = vfxtree.copy_tree(proj, vid)
        proj["vfx_nodes"][new]["name"] = tr("{name} 副本").format(name=m["name"])
        return new
    new = new_vfx_node(proj, tr("{name} 副本").format(name=m["name"]), copy.deepcopy(m["graph"]), copy.deepcopy(m.get("sources") or {}), m.get("params"))
    if m.get("folder"):
        proj["vfx_nodes"][new]["folder"] = m["folder"]                  # (the copy sits next to the original)
    return new


# -- the VFX Node list's folders (proj["vfx_folders"]: [{id, name, parent}]; a VFX Node's "folder" is a folder id) ------------
def vfx_folder(proj, folder_id):
    for f in proj.get("vfx_folders") or []:
        if f["id"] == folder_id:
            return f
    raise EditError("folder not found")


def vfx_folder_below(proj, folder_id):
    """Folder ids inside folder_id, itself included."""
    out, todo = set(), [folder_id]
    while todo:
        f = todo.pop()
        out.add(f)
        todo += [g["id"] for g in proj.get("vfx_folders") or [] if g.get("parent") == f]
    return out


def add_vfx_folder(proj, name, parent=None):
    """A new folder in the VFX Node list (inside folder `parent`, else at the top). Returns its id."""
    if parent:
        vfx_folder(proj, parent)
    ids = {f["id"] for f in proj.get("vfx_folders") or []}
    n = 1
    while f"vf{n}" in ids:
        n += 1
    proj.setdefault("vfx_folders", []).append(
        {"id": f"vf{n}", "name": str(name).strip() or tr("新資料夾"), "parent": parent or None})
    return f"vf{n}"


def rename_vfx_folder(proj, folder_id, name):
    name = str(name).strip()
    if not name:
        raise EditError("name is empty")
    vfx_folder(proj, folder_id)["name"] = name


def move_to_vfx_folder(proj, ident, folder_id=None):
    """VFX Node (or folder) `ident` into folder `folder_id` (None: the top of the list)."""
    if folder_id:
        vfx_folder(proj, folder_id)
    if ident.startswith("vf"):
        if folder_id and folder_id in vfx_folder_below(proj, ident):
            raise EditError("a folder cannot go into itself")
        vfx_folder(proj, ident)["parent"] = folder_id or None
    else:
        m = _vfx(proj, ident)
        if folder_id:
            m["folder"] = folder_id
        else:
            m.pop("folder", None)


def delete_vfx_folder(proj, folder_id):
    """The folder goes; what it holds moves up into its own folder."""
    f = vfx_folder(proj, folder_id)
    up = f.get("parent")
    for g in proj["vfx_folders"]:
        if g.get("parent") == folder_id:
            g["parent"] = up
    for m in (proj.get("vfx_nodes") or {}).values():
        if m.get("folder") == folder_id:
            if up:
                m["folder"] = up
            else:
                m.pop("folder", None)
    proj["vfx_folders"] = [g for g in proj["vfx_folders"] if g["id"] != folder_id]
    if not proj["vfx_folders"]:
        proj.pop("vfx_folders")


def edit_exposed_param(proj, clip_id, effect_id, name, fields):
    """The 參數 panel: change an effect parameter's label, type, range or default."""
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    try:
        nodegraph.edit_exposed(g, e["params"], name, fields)
    except nodegraph.GraphError as exc:
        raise EditError(str(exc)) from exc


def move_exposed_param(proj, clip_id, effect_id, name, delta):
    _, c = find(proj, clip_id)
    _, g = _graph(c, effect_id)
    try:
        nodegraph.move_exposed(g, name, delta)
    except nodegraph.GraphError as exc:
        raise EditError(str(exc)) from exc


def insert_graph_node(proj, clip_id, effect_id, nid, src, dst, socket, out=None):
    """A node dropped on a link: the link goes through it."""
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    try:
        nodegraph.insert_on_link(g, nid, src, dst, socket, out or None)
    except nodegraph.GraphError as exc:
        raise EditError(str(exc)) from exc
    for l in [l for l in g["links"] if l["to"] == nid]:
        _link_made(c, e, g, nid, l["socket"])


def add_graph_reroutes(proj, clip_id, effect_id, spots):
    """Bends put in links (Shift + right drag across them): spots [(x, y, from node, to node, socket, output)]. The links that
    start at the same output are merged: they share one bend, put where the drag crossed them on average."""
    byout = {}
    for spot in spots:
        byout.setdefault((spot[2], spot[5]), []).append(spot)
    for (src, out), group in byout.items():
        x = sum(g[0] for g in group) / len(group)
        y = sum(g[1] for g in group) / len(group)
        first = group[0]
        grp = (_graph(find(proj, clip_id)[1], effect_id)[1]["nodes"].get(first[3]) or {}).get("group")
        nid = add_graph_node(proj, clip_id, effect_id, {"type": nodegraph.REROUTE, **({"group": grp} if grp else {})}, x, y)
        insert_graph_node(proj, clip_id, effect_id, nid, src, first[3], first[4], out)
        for _x, _y, _src, dst, socket, _out in group[1:]:
            connect_graph(proj, clip_id, effect_id, nid, dst, socket)


def dissolve_graph_node(proj, clip_id, effect_id, nid):
    """Delete a node and keep the picture going through it."""
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    if (g["nodes"].get(nid) or {}).get("type") == nodegraph.OUTPUT:
        raise EditError(tr("輸出節點不能刪除"))
    if (g["nodes"].get(nid) or {}).get("type") == nodegraph.GROUP:     # (a group: taken apart, nothing lost)
        nodegraph.ungroup(g, nid)
        return
    nodegraph.dissolve(g, nid)
    for k in [k for k in e["params"] if k.startswith(nid + ".")]:
        del e["params"][k]
    (e.get("sources") or {}).pop(nid, None)
    if "sources" in e and not e["sources"]:
        e.pop("sources")


def duplicate_graph_nodes(proj, clip_id, effect_id, ids, dx=40.0, dy=40.0):
    """Copies of nodes (settings and pictures too, links among them); returns the new ids."""
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    made = nodegraph.duplicate(g, ids, dx, dy)
    nodegraph.repair_pairs(g, made)
    for old, new in made.items():
        for k in [k for k in e["params"] if k.startswith(old + ".")]:
            e["params"][new + k[len(old):]] = copy.deepcopy(e["params"][k])
        for k in [k for k in e["params"] if k.startswith(nodegraph.group_value_key(old, ""))]:     # (a group node's input values)
            e["params"][nodegraph.group_value_key(new, k[len(nodegraph.group_value_key(old, "")):])] = copy.deepcopy(e["params"][k])
        if old in (e.get("sources") or {}):
            e["sources"][new] = copy.deepcopy(e["sources"][old])
    _fill_instances(_root(proj), e, made, {old: vfxtree.instance_values(_root(proj), e, old) for old in made})
    nodegraph.fill_group_values(g, e["params"])
    return list(made.values())


def _fill_instances(proj, e, made, values):
    """New group nodes that point at a VFX Node get its members (and the values of the one they were copied from)."""
    for old, new in made.items():
        node = e["graph"]["nodes"].get(new)
        if node is not None and vfxtree.is_bound(node):
            for k in [k for k in e["params"] if k.startswith(new + ".")]:
                del e["params"][k]
            vfxtree.materialise(proj, e, [e["params"]], new, (values or {}).get(old))


def paste_graph_nodes(proj, clip_id, effect_id, data, x=0.0, y=0.0, group=None):
    """Nodes copied from a node effect (nodegraph.pack) put in this one; returns the new ids."""
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    for n in data["nodes"].values():
        if n["type"] == nodegraph.FILTER:
            fx.get(n["ref"])
        if _of_text(e) and not textnodes.allows(n):
            raise EditError(tr("複製的節點裡有文字節點不能用的：{name}").format(name=textnodes.name_of(n)))
    here = group if (g["nodes"].get(group) or {}).get("type") == nodegraph.GROUP else None
    data = _adopt_trees(_root(proj), e, g, data, here)
    made = nodegraph.paste(g, data, x, y, here)
    nodegraph.repair_pairs(g, made)
    for old, new in made.items():
        for k, v in data["params"].items():
            if k.startswith(old + "."):                      # (a text's nodes have no keyframes: their first value)
                e["params"][new + k[len(old):]] = copy.deepcopy(curves.value(v, 0) if _of_text(e) else v)
        if old in data["sources"]:
            e.setdefault("sources", {})[new] = copy.deepcopy(data["sources"][old])
    _fill_instances(_root(proj), e, made, data.get("values") or {})
    nodegraph.fill_group_values(g, e["params"])
    return list(made.values())


def _hosts(g, level):
    """The trees (ids) the level `level` of graph g is inside of: where a group node put there must not lead back to."""
    out = []
    while level and level in g["nodes"]:
        if vfxtree.is_bound(g["nodes"][level]):
            out.append(g["nodes"][level]["vfx"])
        level = g["nodes"][level].get("group")
    return out


def _check_cycle(proj, g, level, vid):
    for host in _hosts(g, level):
        if vfxtree.would_cycle(proj, host, vid):
            raise EditError(tr("VFX Node 不能放進自己裡面"))


def pack_graph_nodes(proj, clip_id, effect_id, ids):
    """What copying nodes ids takes along (nodegraph.pack), with the VFX Nodes the group nodes among them point at (all they hold
    too) and the values of their own the instances have: pasting makes them users of the same trees."""
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    return _pack_with_trees(_root(proj), e, g, ids)


def _pack_with_trees(proj, e, g, ids):
    return vfxtree.pack(proj, e, ids)


def add_vfx_group(proj, clip_id, effect_id, vid, x=0.0, y=0.0, group=None):
    """A group node that uses VFX Node vid (one more user of it), in a node effect. Returns its id."""
    root = _root(proj)
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    rec = vfxtree.tree_of(root, vid)
    if rec is None:
        raise EditError(tr("找不到這個 VFX Node"))
    if not vfxtree.works_in(root, vid, g):
        raise EditError(tr("裡面有節點不能用在這種節點圖"))
    level = group if (g["nodes"].get(group) or {}).get("type") == nodegraph.GROUP else None
    _check_cycle(root, g, level, vid)
    node = {"type": nodegraph.GROUP, "label": rec["name"], "vfx": vid, "inputs": [], "outputs": [], **({"group": level} if level else {})}
    gid = nodegraph.add_node(g, node, x, y, base="group")
    vfxtree.materialise(root, e, [e["params"]], gid)
    nodegraph.fill_group_values(g, e["params"])
    return gid


def group_users(proj, vid):
    """How many group nodes use VFX Node vid."""
    return vfxtree.users(proj).get(vid, 0)


def single_user_group(proj, clip_id, effect_id, gid):
    """設為獨立: this group node gets a copy of its VFX Node (a new id, name ".001"), the other users keep the original. Nested
    VFX Nodes stay shared, as in Blender. Returns the new id."""
    root = _root(proj)
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    node = g["nodes"].get(gid)
    if node is None or not vfxtree.is_bound(node) or vfxtree.tree_of(root, node["vfx"]) is None:
        raise EditError(tr("這不是 VFX Node 群組"))
    old = node["vfx"]
    new = vfxtree.copy_tree(root, old)
    node["vfx"] = new
    if node.get("label") == root["vfx_nodes"][old]["name"]:
        node["label"] = root["vfx_nodes"][new]["name"]
    return new


def _adopt_trees(proj, e, g, data, level):
    """A pack (nodegraph.pack) that carries trees ("trees": {id: tree}): the ones this project lacks are added; one it has with
    another content is made another tree (the pack's nodes follow). Returns the pack to paste."""
    trees = data.get("trees") or {}
    if not trees and not any(vfxtree.is_bound(n) for n in data["nodes"].values()):
        return data
    data = copy.deepcopy(data)
    remap = {}
    for vid, rec in trees.items():
        have = vfxtree.tree_of(proj, vid)
        if have is None:
            proj.setdefault("vfx_nodes", {})[vid] = copy.deepcopy(rec)
        elif {k: have.get(k) for k in ("graph", "sources", "inputs", "outputs")} != {k: rec.get(k) for k in ("graph", "sources", "inputs", "outputs")}:
            new = vfxtree.new_id(proj)
            proj["vfx_nodes"][new] = dict(copy.deepcopy(rec), id=new, name=vfxtree.unique_name(proj, rec["name"]))
            remap[vid] = new
    for n in data["nodes"].values():
        if vfxtree.is_bound(n):
            n["vfx"] = remap.get(n["vfx"], n["vfx"])
            if vfxtree.tree_of(proj, n["vfx"]) is None:
                n.pop("vfx")
            else:
                _check_cycle(proj, g, level, n["vfx"])
    return data


def disconnect_graph(proj, clip_id, effect_id, dst, socket):
    _, c = find(proj, clip_id)
    nodegraph.disconnect(_graph(c, effect_id)[1], dst, socket)


def move_graph_nodes(proj, clip_id, effect_id, positions):
    """positions {node id: (x, y)}."""
    _, c = find(proj, clip_id)
    _, g = _graph(c, effect_id)
    for nid, (x, y) in positions.items():
        if nid in g["nodes"]:
            g["nodes"][nid]["x"], g["nodes"][nid]["y"] = float(x), float(y)


def set_graph_frame(proj, clip_id, effect_id, nid, label=None, text=None, color=None, w=None, h=None):
    """A frame's label, note, colour (nodegraph.FRAME_COLORS) and size."""
    _, c = find(proj, clip_id)
    node = _graph(c, effect_id)[1]["nodes"].get(nid)
    if node is None or node["type"] != nodegraph.FRAME:
        raise EditError(tr("這不是框架"))
    if color is not None and color not in nodegraph.FRAME_COLORS:
        raise EditError(f"unknown colour {color}")
    for k, v in (("label", label), ("text", text), ("color", color)):
        if v is not None:
            node[k] = v
    if w is not None:
        node["w"] = max(60.0, float(w))
    if h is not None:
        node["h"] = max(40.0, float(h))


def set_graph_node_used_only(proj, clip_id, effect_id, nid, on):
    """Whether a 參數輸入 node lists only the parameters it is linked from (nodegraph.used_only)."""
    _, c = find(proj, clip_id)
    node = _graph(c, effect_id)[1]["nodes"].get(nid)
    if node is None or node.get("type") != nodegraph.PARAMS:
        raise EditError(tr("沒有這個節點"))
    if on:
        node["used_only"] = True
    else:
        node.pop("used_only", None)


def set_graph_node_width(proj, clip_id, effect_id, nid, width):
    """How wide a node's box is drawn in the editor (nodes.MIN_WIDTH and up)."""
    _, c = find(proj, clip_id)
    node = _graph(c, effect_id)[1]["nodes"].get(nid)
    if node is None:
        raise EditError(tr("沒有這個節點"))
    node["width"] = max(140.0, float(width))


def set_graph_node_lines(proj, clip_id, effect_id, nid, lines):
    """How many lines tall the words box of a string or text node is drawn."""
    _, c = find(proj, clip_id)
    node = _graph(c, effect_id)[1]["nodes"].get(nid)
    if node is None:
        raise EditError(tr("沒有這個節點"))
    lines = max(1, min(12, int(lines)))
    if lines > 1:
        node["lines"] = lines
    else:
        node.pop("lines", None)


def set_graph_viewer(proj, clip_id, effect_id, nid, out=""):
    """Point the editor's preview at node nid's output (Ctrl+Shift+click): the graph's 預覽 node (made when
    there is none, beside the node) takes its picture from there. nid None: the preview node lets go. Exports
    never use it."""
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    viewers = [i for i, n in g["nodes"].items() if n["type"] == nodegraph.VIEWER]
    if nid is None:
        g["links"] = [l for l in g["links"] if l["to"] not in viewers]
        return
    node = g["nodes"].get(nid)
    if node is None or node["type"] in (nodegraph.FRAME, nodegraph.OUTPUT, nodegraph.GROUP, nodegraph.VIEWER, nodegraph.SOUND_SOURCE) \
            or node["type"] == nodegraph.PARAMS and not _of_text(e):             # (a text's variables are words to look at)
        raise EditError(tr("這個節點沒有圖可以預覽"))
    if out not in [s.name for s in nodegraph.nodetypes.outputs(g, nid)]:
        raise EditError(tr("這個節點沒有這個輸出"))
    if viewers:
        vid = viewers[-1]
    else:
        vid = nodegraph.add_node(g, {"type": nodegraph.VIEWER, **({"group": node["group"]} if node.get("group") else {})},
                                 node.get("x", 0.0) + float(node.get("width", 210.0)) + 60.0, node.get("y", 0.0))
    g["links"] = [l for l in g["links"] if l["to"] != vid]
    try:
        nodegraph.connect(g, nid, vid, "src", out or None)
    except nodegraph.GraphError as exc:
        raise EditError(str(exc)) from exc


def mute_graph_node(proj, clip_id, effect_id, nid, on):
    """Mute a filter node: the picture goes through it unchanged."""
    _, c = find(proj, clip_id)
    node = _graph(c, effect_id)[1]["nodes"].get(nid)
    if node is None or node["type"] != nodegraph.FILTER:
        raise EditError(tr("只有效果節點可以停用"))
    if on:
        node["mute"] = True
    else:
        node.pop("mute", None)


def _binds_of(c, effect_id):
    """[("expr" or "links", prop, what it follows)] of what effect effect_id of clip c has bound: its numbers' expressions, 映射 and
    LFOs, and its other values' global parameters."""
    return [(held, prop, x) for held in ("expr", "links") for prop, x in (c.get(held) or {}).items() if _bound_effect(prop) == effect_id]


def _bound_effect(prop):
    if prop.startswith(racklinks.FXP):
        return prop[len(racklinks.FXP):].partition(".")[0]
    return components.effect_id_of(prop)


def _let_go(c, effect_id, keep=lambda prop: False):
    """Clip c's bindings of an effect it has not got any more go (but the props keep() says)."""
    for held, prop, _x in _binds_of(c, effect_id):
        if not keep(prop):
            c[held].pop(prop)
            (c.get("expr_clock") or {}).pop(prop, None)
    for held in ("expr", "links", "expr_clock"):
        if held in c and not c[held]:
            del c[held]


def effect_to_copy(c, e):
    """Effect e of clip c with what is bound on it, as put_effect takes it: "binds" [[expr / links, prop, what it follows]]."""
    binds = _binds_of(c, e["id"])
    return dict(copy.deepcopy(e), **({"binds": [list(b) for b in copy.deepcopy(binds)]} if binds else {}))


def _bind_again(c, e, binds, old):
    """The bindings a copied effect came with (effect_to_copy), on its copy e on clip c."""
    for held, prop, x in binds or ():
        if held in ("expr", "links") and old:
            c.setdefault(held, {})[prop.replace(old, e["id"], 1)] = x


def put_effect(proj, clip_id, what, index=None):
    """Put an effect on a clip: what is a filter ref (a new effect at its defaults) or an effect
    (a copy of it, its settings, keyframes and mask included: one dragged from a clip), at index
    in the clip's chain, else after the others."""
    _, c = find(proj, clip_id)
    if c["type"] not in VISUAL:
        raise EditError("filters go on pictures, videos, texts, compound clips and filter clips")
    e = fx.new_effect(what, new_effect_id()) if isinstance(what, str) else dict(copy.deepcopy(what), id=new_effect_id())
    es = c.setdefault("effects", [])
    es.insert(len(es) if index is None else max(0, min(index, len(es))), e)
    if not isinstance(what, str):
        _bind_again(c, e, e.pop("binds", None), what.get("id"))
    vfxtree.adopt_effect(_root(proj), e)                        # (group nodes in it meet this project's VFX Nodes)
    return e


def merge_problem(e):
    """Why effect e cannot be one of the nodes of a merged node effect (merge_effects), else None."""
    if e.get("filter") == fx.GRAPH:
        return tr("已經是節點效果")
    if e.get("mask"):
        return tr("有遮罩")
    if e.get("sources"):
        return tr("有圖片來源")
    if "mix" in e and e["mix"] != 1.0:
        return tr("混合程度不是 100%")
    return None


def merge_effects(proj, clip_id, effect_ids):
    """合併成節點效果: the effects of the clip with effect_ids (the ones merge_problem lets through) become the nodes of one node
    effect, in the order they were in (輸入 → each → 輸出), where the first of them was; their parameters (keyframes too) go with
    them, a disabled one is a muted node. Returns the new effect."""
    _, c = find(proj, clip_id)
    effects = c.get("effects") or []
    chosen = [e for e in effects if e["id"] in set(effect_ids)]
    if not chosen:
        raise EditError(tr("沒有選要合併的效果"))
    for e in chosen:
        why = merge_problem(e)
        if why:
            raise EditError(tr("「{v}」不能合併：{why}").format(v=fx.label(e['filter']), why=why))
    g = nodegraph.new_graph()
    params = {}
    prev, x = "input", -240.0
    g["links"] = []
    for e in chosen:
        x += 260.0
        nid = nodegraph.add_node(g, {"type": nodegraph.FILTER, "ref": e["filter"]}, x, 0.0)
        if not e.get("enabled", True):
            g["nodes"][nid]["mute"] = True
        nodegraph.connect(g, prev, nid, "src")
        params.update({nodegraph.param_key(nid, k): copy.deepcopy(v) for k, v in e["params"].items()})
        prev = nid
    g["nodes"]["output"]["x"] = x + 260.0
    nodegraph.connect(g, prev, "output", "src")
    merged = nodegraph.new_effect(new_effect_id(), g)
    merged["params"].update(params)
    at = effects.index(chosen[0])
    ids = {e["id"] for e in chosen}
    c["effects"] = [e for e in effects if e["id"] not in ids]
    c["effects"].insert(at, merged)
    for i in ids:
        _let_go(c, i)
    return merged


def add_effects(proj, clip_id, refs):
    """Several filters on a clip, in order (the files picked together in 選擇效果檔案)."""
    return [add_effect(proj, clip_id, ref) for ref in refs]


def replace_effects(proj, clip_id, whats):
    """A clip's effects all replaced by whats (filter refs or effects, as put_effect): 新增效果 on
    selected clips whose effects are not alike."""
    _, c = find(proj, clip_id)
    for e in c.pop("effects", None) or ():
        _let_go(c, e["id"])
    return [put_effect(proj, clip_id, w) for w in whats]


_FITS = {"float": "number", "int": "number", "bool": "bool", "menu": "choice", "color": 4, "vec2": 2, "vec3": 3, "curve": 4, "gradient": "gradient"}


def _value_kind(v):
    """What kind of parameter a stored value (or its keyframes') is: as _FITS's values."""
    v = curves.value(v, 0)
    if isinstance(v, list) and v and isinstance(v[0], list) and len(v[0]) == 2 and isinstance(v[0][1], list):
        return "gradient"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, (int, float)):
        return "number"
    if isinstance(v, str):
        return "choice"
    return len(v) if isinstance(v, list) else None


def _map_keys(v, fn):
    """Stored value v (a constant or keyframes) with each value turned by fn."""
    if not curves.is_animated(v):
        return fn(v)
    out = copy.deepcopy(v)
    for k in out["keys"]:
        k[1] = fn(k[1])
    return out


def swap_filter(proj, clip_id, effect_id, what):
    """Alt-drop of a filter (or an effect) onto effect effect_id of a clip: the effect becomes
    that filter, keeping its place, switch and mask. When the parameters line up - as many, of
    the same kinds, in the same order (the same filter rewritten or renamed) - the effect keeps
    its values, keyframes included; else it takes what's settings (a dropped effect's, or the
    filter's defaults). Returns whether the values were kept."""
    _, c = find(proj, clip_id)
    e = _effect(c, effect_id)
    ref = what if isinstance(what, str) else what["filter"]
    new = fx.get(ref).params
    old = list((e.get("params") or {}).values())
    kept = bool(new) and len(old) == len(new) and all(_value_kind(v) == _FITS[p.type] for v, p in zip(old, new))
    if kept:
        before = fx.get(e["filter"]).params                   # (none when its file is gone)
        before = before if len(before) == len(new) else [None] * len(new)

        def carry(v, p, q):
            if p.type == "int":
                return _map_keys(v, lambda x: int(round(x)))
            if p.type != "menu":
                return v

            def choice(x):                                     # the same place in the new menu
                if x in p.items:
                    return x
                if q is not None and q.type == "menu" and x in q.items and q.items.index(x) < len(p.items):
                    return p.items[q.items.index(x)]
                return p.default
            return _map_keys(v, choice)
        params = {p.name: carry(v, p, q) for v, p, q in zip(old, new, before)}
    elif isinstance(what, str):
        params = fx.default_params(fx.get(ref))
    else:
        params = copy.deepcopy(what.get("params") or {})
    e["filter"] = ref
    e["params"] = params
    colours = {p.name for p in new if p.type in fx.SOURCE_TYPES}     # (those that can have a source)
    if not isinstance(what, str) and not kept:
        e["sources"] = copy.deepcopy(what.get("sources") or {})
    elif kept:                                     # (renamed with its values: the sources go along)
        names = dict(zip([p.name for p in before if p is not None], [p.name for p in new])) if before[0] else {}
        e["sources"] = {names.get(k, k): v for k, v in (e.get("sources") or {}).items()}
    else:
        e.pop("sources", None)
    e["sources"] = {k: v for k, v in (e.get("sources") or {}).items() if k in colours}
    if not e["sources"]:
        e.pop("sources", None)
    # (what was bound on the old filter's parameters goes with them; its switch's, mix's and mask's stay)
    _let_go(c, effect_id, lambda prop: kept and prop.partition(".")[2] in params
            if prop.startswith(("fx:", components.FX_BOOL, racklinks.FXP)) else components.prop_alive(c, prop))
    return kept


def remove_effect(proj, clip_id, effect_id, drop_empty=False):
    """Take an effect off a clip. A filter clip without effects does nothing but stays on a
    timeline; drop_empty (a static compound's layers) deletes it with its last effect."""
    _, c = find(proj, clip_id)
    c["effects"].remove(_effect(c, effect_id))
    _let_go(c, effect_id)
    if not c["effects"]:
        del c["effects"]
        if c["type"] == "filter" and drop_empty:
            delete(proj, clip_id)


def set_effect_enabled(proj, clip_id, effect_id, on, t=None):
    """Switch an effect on or off; one switched by keyframes, at clip time t."""
    set_param(proj, clip_id, "fxon:" + effect_id, "on", bool(on), t)


def move_effect(proj, clip_id, effect_id, delta):
    """Move an effect earlier (-1) or later (+1) in the clip's chain."""
    _, c = find(proj, clip_id)
    es = c["effects"]
    i = es.index(_effect(c, effect_id))
    j = i + (1 if delta > 0 else -1)
    if 0 <= j < len(es):
        es[i], es[j] = es[j], es[i]


def move_effect_to(proj, clip_id, effect_id, index):
    """Move an effect to place index of its clip's chain (counted with it still in its place)."""
    _, c = find(proj, clip_id)
    es = c["effects"]
    e = _effect(c, effect_id)
    i = es.index(e)
    es.remove(e)
    es.insert(max(0, min(index - (index > i), len(es))), e)


def set_effect_mask(proj, clip_id, effect_id, kind, t=None):
    """Limit an effect to a shape (None removes it): coverage in the clip's own space. A
    shape with keyframes gets its keyframe at clip time t set (or added)."""
    _, c = find(proj, clip_id)
    e = _effect(c, effect_id)
    if kind is None:
        e.pop("mask", None)
        _let_go(c, effect_id, lambda prop: components.prop_alive(c, prop))
        return e
    if kind not in MASK_KINDS:
        raise EditError(f"unknown mask {kind}")
    old = e.get("mask") or {}
    if curves.is_animated(old.get("kind")):
        set_param(proj, clip_id, "fxmask:" + effect_id, "kind", kind, t)
        return e
    e["mask"] = _new_mask(old, kind, 1.0)
    return e


SOURCE_FIELDS = ("cx", "cy", "w", "h", "rotation", "fit", "anchor_x", "anchor_y")     # where an effect's colour source sits (as a mask)


def _source(c, group):
    """The colour source of group "fxsrc:<effect id>:<param>" of clip c."""
    eid, _, name = group[6:].partition(":")
    src = (_effect(c, eid).get("sources") or {}).get(name)
    if src is None:
        raise EditError(tr("這個顏色沒有來源"))
    return src


def _kept_anchor(old):
    """The anchor (錨點) a source node keeps when what it shows is chosen again."""
    return {k: old[k] for k in ("anchor_x", "anchor_y") if k in old}


def set_effect_source(proj, clip_id, effect_id, param, kind):
    """Feed colour parameter param of an effect from a picture ("image"), a video ("video") or
    a compound ("compound"), chosen next (set_effect_source_media); None: its own colour again.
    A number parameter (使用遮罩) takes its number times that picture's brightness. The source
    sits on the clip as a mask does (the whole clip until it is placed)."""
    _, c = find(proj, clip_id)
    e = _effect(c, effect_id)
    if e["filter"] in fx.GRAPHS:                          # a node graph's picture / video / compound / track node
        if (e["graph"]["nodes"].get(param) or {}).get("type") != nodegraph.SOURCE:
            raise EditError(tr("這個節點不是來源節點"))
    elif not any(p.name == param and p.type in fx.SOURCE_TYPES for p in fx.get(e["filter"]).params):
        raise EditError(tr("這個效果沒有這個顏色或數字參數"))
    sources = e.setdefault("sources", {})
    if kind is None:
        sources.pop(param, None)
        if not sources:
            e.pop("sources")
        return e
    if kind == "shape" and e["filter"] in fx.GRAPHS:      # a shape node: drawn, not a file (nodegraph.shape_image)
        old = sources.get(param) or {}
        sources[param] = {"kind": "shape", "shape": old.get("shape", "rectangle"), "color": old.get("color", [1.0, 1.0, 1.0, 1.0]),
                          **{k: old.get(k, d) for k, d in (("cx", 0.0), ("cy", 0.0), ("w", 0.5), ("h", 0.5), ("rotation", 0.0))},
                          **_kept_anchor(old)}
        return e
    if kind == nodegraph.VECTOR and e["filter"] in fx.GRAPHS:      # a vector node: its outlines drawn over the whole clip (nothing to place)
        sources[param] = {"kind": nodegraph.VECTOR, "cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0, "rotation": 0.0}
        return e
    if kind == nodegraph.SPECTRUM_DATA and e["filter"] in fx.GRAPHS:       # 頻譜資料: over the whole clip (nothing to place)
        sources[param] = {"kind": kind, "cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0, "rotation": 0.0}
        return e
    if kind in nodegraph.SOUND_PICTURES and e["filter"] in fx.GRAPHS:      # 波形 / 頻譜: drawn of a sound, placed as a shape is
        old = sources.get(param) or {}
        sources[param] = {"kind": kind, **{k: old.get(k, d) for k, d in (("cx", 0.0), ("cy", 0.0), ("w", 1.0), ("h", 0.35), ("rotation", 0.0))},
                          **_kept_anchor(old)}
        return e
    if kind == "text" and e["filter"] in fx.GRAPHS:       # a text node: the words drawn by textlayout.py
        old = sources.get(param) or {}
        sources[param] = {"kind": "text", "content": old.get("content", tr(nodegraph.TEXT_CONTENT)),
                          "font_path": old.get("font_path", project.DEFAULT_FONT),
                          **{k: old.get(k, d) for k, d in (("cx", 0.0), ("cy", 0.0), ("w", 1.0), ("h", 1.0), ("rotation", 0.0))},
                          **_kept_anchor(old)}
        return e
    if kind not in PICTURE_MASKS:
        raise EditError(f"unknown source {kind}")
    old = sources.get(param) or {}
    src = {"kind": kind, **{k: old.get(k, d) for k, d in (("cx", 0.0), ("cy", 0.0), ("w", 1.0), ("h", 1.0),
                                                          ("rotation", 0.0))}}
    src.update(_kept_anchor(old))
    for k in PICTURE_FIELDS[kind]:
        if old.get("kind") == kind and old.get(k) is not None:
            src[k] = old[k]
    sources[param] = src
    return e


def set_effect_shape(proj, clip_id, effect_id, nid, shape=None, color=None):
    """A shape node's shape (nodegraph.SHAPES id) and / or colour ([r, g, b, a], 0 - 1)."""
    _, c = find(proj, clip_id)
    src = _source(c, f"fxsrc:{effect_id}:{nid}")
    if src.get("kind") != "shape":
        raise EditError(tr("這不是形狀節點"))
    if shape is not None:
        if shape not in dict(nodegraph.SHAPES):
            raise EditError(f"unknown shape {shape}")
        src["shape"] = shape
    if color is not None:
        src["color"] = [float(x) for x in color][:4]
    return src


def set_graph_string(proj, clip_id, effect_id, nid, value):
    """The words of a string node."""
    _, c = find(proj, clip_id)
    _, g = _graph(c, effect_id)
    node = g["nodes"].get(nid) or {}
    if node.get("type") != nodegraph.STRING and not nodegraph.valuenodes.is_format(node):
        raise EditError(tr("這不是字串節點"))
    node["value"] = str(value)
    if nodegraph.valuenodes.is_format(node):             # (格式化's template: an input whose {name} is gone loses its link)
        left = {s for s, _l in nodegraph.sockets(node)}
        g["links"] = [l for l in g["links"] if l["to"] != nid or l["socket"] in left]


def set_graph_rack(proj, clip_id, effect_id, nid, name, kind):
    """Which global parameter a 全局參數 node reads: its name and kind (its outputs are that kind's; links from outputs it no
    longer has go)."""
    _, c = find(proj, clip_id)
    _, g = _graph(c, effect_id)
    node = g["nodes"].get(nid) or {}
    if not nodegraph.valuenodes.is_rack(node):
        raise EditError(tr("這不是全局參數節點"))
    if kind not in rack.KINDS:
        raise EditError(tr("不認得的參數類型"))
    node["value"], node["kind"] = str(name), kind
    left = {o for o, _l in nodegraph.outputs(node)}
    g["links"] = [l for l in g["links"] if l["from"] != nid or l.get("out", "") in left]


def set_graph_canvas(proj, clip_id, effect_id, nid, canvas):
    """Which canvas a 畫布解析度 node reads: "" the one the clip is on, "@project" the project's, or a compound's id."""
    _, c = find(proj, clip_id)
    _, g = _graph(c, effect_id)
    node = g["nodes"].get(nid) or {}
    if not nodegraph.valuenodes.is_canvas(node):
        raise EditError(tr("這不是畫布解析度節點"))
    canvas = str(canvas or "")
    if canvas and canvas != nodegraph.valuenodes.PROJECT_CANVAS and canvas not in (proj.get("compounds") or {}):
        raise EditError(tr("沒有這個畫布"))
    if canvas:
        node["canvas"] = canvas
    else:
        node.pop("canvas", None)


def _rack_nodes(root):
    """Every 全局參數 node of the project: in the clips' node effects (all timelines, compounds, groups) and in its VFX Nodes."""
    graphs = [e.get("graph") for c in project.all_clips(root) for e in c.get("effects") or () if isinstance(e, dict)]
    graphs += [m.get("graph") for m in (root.get("vfx_nodes") or {}).values() if isinstance(m, dict)]
    for g in graphs:
        for node in (g or {}).get("nodes", {}).values() if isinstance(g, dict) else ():
            if nodegraph.valuenodes.is_rack(node):
                yield node


def set_graph_font(proj, clip_id, effect_id, nid, path):
    """The font file of a font node."""
    _, c = find(proj, clip_id)
    _, g = _graph(c, effect_id)
    if (g["nodes"].get(nid) or {}).get("type") != nodegraph.FONT:
        raise EditError(tr("這不是字體節點"))
    g["nodes"][nid]["value"] = str(path)


def set_graph_sound(proj, clip_id, effect_id, nid, level, channel):
    """What a 聲音來源 node hears: channel (a track's or bus's id, or "master") of the timeline or compound `level`."""
    _, c = find(proj, clip_id)
    e, g = _graph(c, effect_id)
    if (g["nodes"].get(nid) or {}).get("type") != nodegraph.SOUND_SOURCE:
        raise EditError(tr("這不是聲音來源節點"))
    e.setdefault("sources", {})[nid] = {"kind": "sound", "level": str(level), "channel": str(channel)}


def set_graph_lfo(proj, clip_id, effect_id, nid, spec):
    """The wave of an LFO node (lfo.py's spec)."""
    _, c = find(proj, clip_id)
    _, g = _graph(c, effect_id)
    node = g["nodes"].get(nid) or {}
    if node.get("type") != nodegraph.LFO:
        raise EditError(tr("這不是 LFO 節點"))
    spec = lfo.make(**{k: v for k, v in spec.items() if k in lfo.make()})
    bad = lfo.check(spec)
    if bad:
        raise EditError(bad)
    if _effect(c, effect_id).get("vfx"):                   # (shared by clips that start anywhere: the numbers as they are now)
        spec["beat_of"] = ""
    note_beats(spec)
    node["lfo"] = spec


def set_graph_meter(proj, clip_id, effect_id, nid, values):
    """The box and the times of a 電平 → 數值 node (values: some of soundmeter.DEFAULTS' keys), kept inside their
    ranges."""
    _, c = find(proj, clip_id)
    _, g = _graph(c, effect_id)
    node = g["nodes"].get(nid) or {}
    if node.get("type") != nodegraph.SOUND_LEVEL:
        raise EditError(tr("這不是「電平 → 數值」節點"))
    merged = {**soundmeter.DEFAULTS, **(node.get("meter") or {}),
              **{k: v for k, v in values.items() if k in soundmeter.DEFAULTS}}
    try:
        spec = soundmeter.clean(dict(merged, level="", channel=""))
    except ValueError as exc:
        raise EditError(str(exc)) from exc
    node["meter"] = {k: spec[k] for k in soundmeter.DEFAULTS}


def set_effect_text(proj, clip_id, effect_id, nid, content=None, font_path=None):
    """A text node's words and / or font (a file path)."""
    _, c = find(proj, clip_id)
    src = _source(c, f"fxsrc:{effect_id}:{nid}")
    if src.get("kind") != "text":
        raise EditError(tr("這不是文字節點"))
    if content is not None:
        src["content"] = str(content)
    if font_path is not None:
        src["font_path"] = str(font_path)
    return src


def set_effect_source_media(proj, clip_id, effect_id, param, image=None, video=None, compound=None, track=None):
    """What a colour source shows: image (path, width, height), video (path, width, height,
    duration_us) or compound (its id, its entry); it takes that picture's proportions, fitted
    into the clip."""
    _, c = find(proj, clip_id)
    src = _source(c, f"fxsrc:{effect_id}:{param}")
    kind = "image" if image else "video" if video else "track" if track else "compound"
    if src["kind"] != kind:
        raise EditError(tr("來源的種類不對"))
    if track:                                            # (track id, (width, height) of its level)
        tid, (w, h) = track
        src.update(track_id=tid, trk_w=int(w), trk_h=int(h))
    elif image:
        path, w, h = image
        if not path or not w or not h:
            raise EditError(tr("找不到這張圖片"))
        src.update(image=path, img_w=int(w), img_h=int(h))
        upright.chosen(src, path)
    elif video:
        path, w, h, dur = video
        if not path or not w or not h:
            raise EditError(tr("找不到這個影片"))
        src.update(video=path, vid_w=int(w), vid_h=int(h), vid_dur=int(dur or 0))
        upright.chosen(src, path, True)
    else:
        kid, comp = compound
        if comp is None:
            raise EditError(tr("找不到這個複合片段"))
        src["compound_id"] = kid
        w, h = comp["width"], comp["height"]
    a, b = _aspect(c), w / h
    src["w"], src["h"] = (1.0, round(a / b, 4)) if b > a else (round(b / a, 4), 1.0)
    return src


def set_effect_source_live(proj, clip_id, effect_id, param, on):
    """讀取時間 of a compound node: a static compound it shows is drawn afresh at its own time (the effects inside that read the
    time move), not as a still."""
    _, c = find(proj, clip_id)
    src = _source(c, f"fxsrc:{effect_id}:{param}")
    if src["kind"] != "compound":
        raise EditError(tr("只有複合片段能讀取時間"))
    if on:
        src["static_live"] = True
    else:
        src.pop("static_live", None)
    return src


def set_effect_source_offset(proj, clip_id, effect_id, param, t_off):
    """編輯區域 of a video's or a compound's colour source: its time at the clip's start (us)."""
    _, c = find(proj, clip_id)
    src = _source(c, f"fxsrc:{effect_id}:{param}")
    if src["kind"] not in ("compound", "video"):
        raise EditError(tr("圖片沒有時間"))
    t_off = int(round(t_off))
    if t_off:
        src["t_off"] = t_off
    else:
        src.pop("t_off", None)
    return src


def set_effect_mask_invert(proj, clip_id, effect_id, invert, t=None):
    _, c = find(proj, clip_id)
    e = _effect(c, effect_id)
    if not e.get("mask"):
        raise EditError("effect has no mask")
    set_param(proj, clip_id, "fxmask:" + effect_id, "invert", bool(invert), t)


def add_filter_clip(proj, ref, at_us, duration_us=FILTER_DEFAULT_US, track_id=None, effect=None, own_track=False):
    """A filter as a clip of its own: it filters everything on the tracks below it while it
    lasts (with effect: a copy of that effect, settings and all, instead of ref at its
    defaults). It goes on the given track, else on a track that only holds filters (topmost
    with room), else on a new top picture track (own_track: always a new one - a layer of a static compound,
    which is one clip on its own track and always at time 0)."""
    clip = {"id": new_clip_id(proj), "type": "filter", "name": fx.words(fx.get(ref), fx.label(ref)), "start_us": int(at_us),
            "duration_us": int(duration_us), "source_start_us": 0,
            "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0},
            "effects": [fx.new_effect(ref, new_effect_id()) if effect is None
                        else dict(copy.deepcopy(effect), id=new_effect_id())]}
    if effect is not None:
        _bind_again(clip, clip["effects"][0], clip["effects"][0].pop("binds", None), effect.get("id"))
    cands = []
    if track_id:
        t = track_by_id(proj, track_id)
        if t["kind"] != "audio":
            cands = [t]
    if not cands and not own_track:
        cands = [t for t in reversed(proj["tracks"]) if t["kind"] == "video" and t["clips"] and
                 all(k["type"] == "filter" for k in t["clips"])]
    for t in cands:
        rng = free_range(t, clip["start_us"], end(clip))
        if rng is not None:
            t["clips"].append(clip)
            _sort(t)
            return clip
        gap = next(((lo, hi) for lo, hi in gaps(t) if hi - lo >= MIN_US and hi > clip["start_us"]), None)
        if gap and track_id is None:
            clip["start_us"] = int(max(gap[0], min(clip["start_us"], gap[1] - MIN_US)))
            clip["duration_us"] = int(min(clip["duration_us"], gap[1] - clip["start_us"]))
            t["clips"].append(clip)
            _sort(t)
            return clip
    n = sum(1 for t in proj["tracks"] if t["kind"] == "video" and t["clips"] and
            all(k["type"] == "filter" for k in t["clips"])) + 1
    track = {"id": new_track_id(proj), "kind": "video", "name": f"filter {n}", "clips": [clip]}
    audio_at = next((i for i, t in enumerate(proj["tracks"]) if t["kind"] == "audio"), len(proj["tracks"]))
    proj["tracks"].insert(audio_at, track)
    return clip


# -- replacing a clip's source ----------------------------------------------------------------------
REPLACEABLE = ("image", "video", "compound")          # clips whose picture can be swapped


def _source_check(c, picture):
    if c["type"] == "audio" and picture:
        raise EditError(tr("聲音片段只能換成聲音"))
    if c["type"] in REPLACEABLE and not picture:
        raise EditError(tr("畫面片段只能換成圖片、影片或複合片段"))
    if c["type"] not in REPLACEABLE + ("audio",):
        raise EditError(tr("文字和效果片段沒有素材可以替換"))


def _fit_source(c, length):
    """Keep a clip inside a source `length` us long: its cut point stays when it fits, else
    it starts at the source's start and is shortened to the source."""
    if not length:
        return
    s = c.get("source_start_us", 0)
    if s + c["duration_us"] > length:
        c["source_start_us"] = int(max(0, min(s, length - c["duration_us"])))
        c["duration_us"] = int(min(c["duration_us"], length - c["source_start_us"]))
    if c["duration_us"] < MIN_US:
        raise EditError(tr("素材太短"))


def replace_media(proj, clip_id, it, asset=None):
    """Give a clip another source (a media library item {kind, path, name, width, height,
    duration_us}), keeping its place, length, look, mask, effects and keyframes (Jianying's
    替換素材). A picture or video replaces a picture, video or compound clip; a sound
    replaces a sound. A clip longer than its new source is shortened to it. asset: the
    parameters when the new source is a built-in asset (assets.py)."""
    _, c = find(proj, clip_id)
    kind = it["kind"]
    _source_check(c, kind in ("image", "video"))
    for k in ("compound", "compound_id", "asset"):
        c.pop(k, None)
    if asset is not None:
        c["asset"] = copy.deepcopy(asset)
    c["type"] = kind
    c["media"] = {"path": it["path"]}
    if kind in ("image", "video"):
        c["media"].update({"width": it["width"], "height": it["height"], **upright.of_item(it)})
    if kind == "image":
        c["source_start_us"] = 0
        for k in ("volume", "fade_in_us", "fade_out_us"):
            c.pop(k, None)
    else:
        c["media"]["duration_us"] = it.get("duration_us")
        c.setdefault("volume", 1.0)
        _fit_source(c, it.get("duration_us"))
    if not c.get("named"):
        c["name"] = it.get("name") or c["media"]["path"].replace("\\", "/").rsplit("/", 1)[-1]
    return c


def fix_upright(proj, clip_ids):
    """照原檔方向修正: the clips (wherever in the project they are) that keep the look their file had before its turn was looked at show
    it upright (upright.fix)."""
    from . import parenting
    want = set(clip_ids)
    for tracks, W, H in parenting.scopes(proj):
        for c in list(parenting.clips_of(tracks).values()):
            if c["id"] in want:
                upright.fix(c, (W, H))
    return want


def replace_with_compound(root, container, clip_id, ref):
    """Make a picture, video or compound clip show compound (or timeline) ref instead,
    keeping its place, length and look. A static compound fits any length."""
    _, c = find(container, clip_id)
    _source_check(c, True)
    try:
        comp = project.content(root, ref)
    except (StopIteration, KeyError):
        raise EditError("unknown compound") from None
    if project.contains(root, ref, _container_id(root, container)):
        raise EditError("a compound cannot show itself")
    for k in ("media", "volume", "fade_in_us", "fade_out_us", "compound_id", "asset"):
        c.pop(k, None)
    c["type"] = "compound"
    c["compound_id"] = ref
    c["compound"] = comp
    c["source_start_us"] = 0
    if not comp.get("static"):
        _fit_source(c, project.end_us(comp["tracks"]) if comp.get("fit") else
                    comp.get("duration_us") or project.end_us(comp["tracks"]))
    if not c.get("named"):
        c["name"] = comp.get("name") or tr("複合片段")
    return c


# -- names and colours ----------------------------------------------------------------------------
def rename_track(proj, track_id, name):
    track_by_id(proj, track_id)["name"] = str(name).strip() or track_by_id(proj, track_id)["kind"]


def set_track_color(proj, track_id, color):
    """color: '#rrggbb' or None for the default."""
    t = track_by_id(proj, track_id)
    if color:
        t["color"] = color
    else:
        t.pop("color", None)


def set_track_clip_colors(proj, track_id, color):
    """Give every clip of a track the colour '#rrggbb' (None: each its default colour)."""
    for c in track_by_id(proj, track_id)["clips"]:
        if color:
            c["color"] = color
        else:
            c.pop("color", None)


def rename_clip(proj, clip_id, name):
    _, c = find(proj, clip_id)
    c["name"] = str(name).strip()
    c["named"] = bool(c["name"])            # a user name wins over the text content label


def set_clip_color(proj, clip_id, color):
    _, c = find(proj, clip_id)
    if color:
        c["color"] = color
    else:
        c.pop("color", None)


def set_keys(proj, clip_id, group, key, keys):
    """Replace a parameter's keyframes (the curve editor's edits). Keys are
    [t, value, l_dt, l_dv, r_dt, r_dv] in clip time; they are sorted, kept inside the
    clip, and handles are kept from crossing the neighbouring keys."""
    _, c = find(proj, clip_id)
    if not _valid_key(c, group, key):
        raise EditError(f"unknown {group} field {key}")
    if not keys:
        raise EditError("a curve needs at least one keyframe")
    h = _holder(c, group)
    clean = []
    for k in sorted(keys, key=lambda k: k[0]):
        t = int(min(max(k[0], 0), c["duration_us"]))
        if clean and t - clean[-1][0] <= KEY_TOL_US:
            raise EditError("two keyframes at the same time")
        clean.append([t, _coerce(k[1])] + [float(x) for x in k[2:6]])
    for i, k in enumerate(clean):
        prev_dt = k[0] - clean[i - 1][0] if i else 0
        next_dt = clean[i + 1][0] - k[0] if i + 1 < len(clean) else 0
        k[2] = min(0.0, max(-prev_dt, k[2]))
        k[4] = max(0.0, min(next_dt, k[4]))
    old = h.get(key)
    h[key] = {**{n: v for n, v in old.items() if n != "keys"}, "keys": clean} if isinstance(old, dict) else {"keys": clean}
    _settle(c, group)
    return c


def set_extrap(proj, clip_id, group, key, mode):
    """A parameter with keyframes going on after the last one and before the first: mode "loop", "pingpong", "linear",
    or None (it holds)."""
    _, c = find(proj, clip_id)
    if not _valid_key(c, group, key):
        raise EditError(f"unknown {group} field {key}")
    p = _holder(c, group).get(key)
    if not curves.is_animated(p):
        raise EditError("the parameter has no keyframes")
    if mode in curves.EXTRAPS:
        p["extrap"] = mode
    else:
        p.pop("extrap", None)
    return c


def clear_keys(proj, clip_id, group, key, value):
    """Drop every keyframe of a parameter, leaving it at `value`."""
    _, c = find(proj, clip_id)
    if not _valid_key(c, group, key):
        raise EditError(f"unknown {group} field {key}")
    _holder(c, group)[key] = _coerce(value)
    _settle(c, group)
    return c


# -- tracks -----------------------------------------------------------------------------------------
TRACK_FLAGS = ("muted", "solo", "hidden", "locked", "reference")      # locked: its clips cannot be
                                                                     # picked; reference: 參考 (not output)


def set_track_flag(proj, track_id, flag, on, t_us=None):
    """t_us: the playhead, where a 靜音 with keyframes changes."""
    if flag not in TRACK_FLAGS:
        raise EditError(f"unknown track flag {flag}")
    t = track_by_id(proj, track_id)
    if flag == "muted" and curves.is_animated(t.get(flag)):
        if t_us is None:
            raise EditError(tr("這個參數有關鍵幀：要給時間"))
        i = key_at(t[flag], t_us)
        if i is None:
            t[flag]["keys"] = sorted(t[flag]["keys"] + [[int(t_us), bool(on), 0.0, 0.0, 0.0, 0.0]], key=lambda k: k[0])
        else:
            t[flag]["keys"][i][1] = bool(on)
    elif on:
        t[flag] = True
    else:
        t.pop(flag, None)


# -- layers (the static compound editor: a picture made of layers, as in Photoshop) -----------------
def layers(level):
    """The picture clips of a level as layers, the top one first: tracks from the top, a
    track's clips by start."""
    out = []
    for t in reversed(level["tracks"]):
        if t["kind"] != "audio":
            out += sorted(t["clips"], key=lambda c: c["start_us"])
    return out


def set_layer_order(level, ids_top_first, parent=None):
    """Put a level's picture clips in this order, top first, one per track (as layers are):
    each keeps its own track's switches (hidden, locked, colour); sound tracks stay below.
    parent: a group's id - its clips are restacked instead (inside it)."""
    holder = find(level, parent)[1] if parent else level
    if parent and not project.is_group(holder):
        raise EditError(tr("只有群組裡面有圖層"))
    ids = list(dict.fromkeys(ids_top_first))
    clips = {c["id"]: (t, c) for t in holder["tracks"] if t["kind"] != "audio" for c in t["clips"]}
    if set(ids) != set(clips):
        raise EditError(tr("圖層的順序要包含每一個圖層"))
    tracks, used = [], set()
    for cid in reversed(ids):                                   # bottom first
        t, c = clips[cid]
        kind = "video"
        keep = {k: v for k, v in t.items() if k in ("hidden", "locked", "color", "name")} if id(t) not in used else {}
        used.add(id(t))
        if not any(x["id"] == t["id"] for x in tracks):
            tid = t["id"]
        elif parent:                                            # (a group's tracks: ids of their own kind)
            tid = "g" + uuid.uuid4().hex[:8]
        else:
            tid = new_track_id({"tracks": tracks + level["tracks"]})
        tracks.append(dict(keep, id=tid, kind=kind, name=keep.get("name") or c.get("name") or kind, clips=[c]))
    audio = [t for t in holder["tracks"] if t["kind"] == "audio"]
    holder["tracks"][:] = tracks + audio
    return tracks


def layer_parent(level, clip_id):
    """The id of the group a layer is directly inside, or None (the level itself)."""
    def walk(tracks, gid):
        for t in tracks:
            for c in t["clips"]:
                if c["id"] == clip_id:
                    return gid
                if project.is_group(c):
                    found = walk(c["tracks"], c["id"])
                    if found is not False:
                        return found
        return False
    found = walk(level["tracks"], None)
    if found is False:
        raise EditError(f"clip {clip_id} not found")
    return found


def set_track_gain(proj, track_id, gain):
    """(One with keyframes loses them: the window asks for the number at the playhead of those, soundedit.set_gain.)"""
    t = track_by_id(proj, track_id)
    g = min(4.0, max(0.0, float(gain)))
    if abs(g - 1.0) < 1e-6:
        t.pop("gain", None)
    else:
        t["gain"] = round(g, 4)


def _visual_slot(proj, top=True):
    """Index in proj['tracks'] for a new picture track: the topmost layer or the bottom one."""
    audio_at = next((i for i, t in enumerate(proj["tracks"]) if t["kind"] == "audio"), len(proj["tracks"]))
    return audio_at if top else 0


def add_track(proj, kind, near_id=None):
    """New empty track of kind: next to near_id (above it on screen), else on top of the
    pictures / below the audio."""
    kind = "video" if kind == "text" else kind              # (tracks are pictures or sounds: texts go on picture tracks)
    if kind not in ("video", "audio"):
        raise EditError(f"unknown track kind {kind}")
    n = sum(1 for t in proj["tracks"] if t["kind"] == kind) + 1
    tid = "g" + uuid.uuid4().hex[:8] if project.is_group(proj) else new_track_id(proj)   # (a group's tracks: as make_group names them)
    track = {"id": tid, "kind": kind, "name": f"{kind} {n}", "clips": []}
    near = next((i for i, t in enumerate(proj["tracks"]) if t["id"] == near_id), None)
    if near is not None and (proj["tracks"][near]["kind"] == "audio") == (kind == "audio"):
        # pictures: a later index is a higher layer (higher on screen); audio rows go down
        proj["tracks"].insert(near + 1 if kind != "audio" else near, track)
    elif kind == "audio":
        proj["tracks"].append(track)
    else:
        proj["tracks"].insert(_visual_slot(proj), track)
    return track


def delete_track(proj, track_id):
    delete_tracks(proj, [track_id])


def delete_tracks(proj, track_ids):
    """Delete several tracks of the level (and their clips) at once."""
    gone = [track_by_id(proj, tid) for tid in dict.fromkeys(track_ids)]
    with _given_back(proj):
        proj["tracks"][:] = [t for t in proj["tracks"] if not any(t is g for g in gone)]
    return len(gone)


def remove_empty_tracks(proj):
    """清除空軌道: delete every track of the level with no clips; returns how many."""
    kept = [t for t in proj["tracks"] if t["clips"]]
    n = len(proj["tracks"]) - len(kept)
    if not n:
        raise EditError(tr("沒有空軌道"))
    proj["tracks"][:] = kept
    return n


def move_track(proj, track_id, up):
    """Move a track one row up or down on screen, among tracks of its group (pictures / audio)."""
    t = track_by_id(proj, track_id)
    audio = t["kind"] == "audio"
    group = [i for i, x in enumerate(proj["tracks"]) if (x["kind"] == "audio") == audio]
    pos = group.index(proj["tracks"].index(t))
    step = (1 if up else -1) if not audio else (-1 if up else 1)     # pictures: up = later
    j = pos + step
    if not 0 <= j < len(group):
        raise EditError("already at the edge")
    a, b = group[pos], group[j]
    proj["tracks"][a], proj["tracks"][b] = proj["tracks"][b], proj["tracks"][a]


def set_track_order(proj, ids_on_screen):
    """The level's tracks in this order on screen, top first (as the timeline shows them:
    pictures, the top layer first, then sound); every track once, pictures above sound."""
    by_id = {t["id"]: t for t in proj["tracks"]}
    ids = list(dict.fromkeys(ids_on_screen))
    if set(ids) != set(by_id) or len(ids) != len(proj["tracks"]):
        raise EditError(tr("軌道的順序要包含每一條軌道"))
    rows = [by_id[i] for i in ids]
    sound = [t["kind"] == "audio" for t in rows]
    if sound != sorted(sound):
        raise EditError(tr("畫面軌道要在聲音軌道上面"))
    proj["tracks"][:] = [t for t in reversed(rows) if t["kind"] != "audio"] + [t for t in rows if t["kind"] == "audio"]


def reordered(ids, moving, slot):
    """ids (screen order) with the ids in moving taken out and put, in their order, before the
    row that was at index slot (len(ids): at the end)."""
    keep = [i for i in ids[:slot] if i not in moving]
    return keep + [i for i in ids if i in moving] + [i for i in ids[slot:] if i not in moving]


def _track_next_to(proj, track):
    """A new empty track of track's kind next to it on screen: above it for pictures, below it for sound."""
    kind = track["kind"]
    n = sum(1 for t in proj["tracks"] if t["kind"] == kind) + 1
    new = {"id": new_track_id(proj), "kind": kind, "name": f"{kind} {n}", "clips": []}
    i = proj["tracks"].index(track)
    proj["tracks"].insert(i + 1, new)                    # (pictures: a later index is higher; sound rows go down)
    return new


def move_beside(proj, clip_id, start_us, track_id):
    """A clip dropped where track_id already has something at that time: onto a new track next to that one (pictures: above,
    sound: below), at start_us - where it was dropped."""
    src, c = find(proj, clip_id)
    near = track_by_id(proj, track_id)
    if (near["kind"] == "audio") != (src["kind"] == "audio"):
        raise EditError("audio clips stay on audio tracks, pictures on picture tracks")
    if group_of(proj, near) is not None:
        raise EditError(tr("群組裡沒有空間"))
    track = _track_next_to(proj, near)
    src["clips"].remove(c)
    track["clips"].append(c)
    c["start_us"] = max(0, int(start_us))
    return c


def move_to_new_track(proj, clip_id, start_us, top):
    """Move a clip onto a new track: for pictures a new top layer (top) or bottom layer,
    for sound a new last audio row (top=False) or first one."""
    src, c = find(proj, clip_id)
    kind = src["kind"]
    n = sum(1 for t in proj["tracks"] if t["kind"] == kind) + 1
    track = {"id": new_track_id(proj), "kind": kind, "name": f"{kind} {n}", "clips": []}
    if kind == "audio":
        first = next(i for i, t in enumerate(proj["tracks"]) if t["kind"] == "audio")
        proj["tracks"].insert(first if top else len(proj["tracks"]), track)
    else:
        proj["tracks"].insert(_visual_slot(proj, top), track)
    src["clips"].remove(c)
    track["clips"].append(c)
    c["start_us"] = max(0, int(start_us))
    return c


def detach_audio(proj, clip_id, streams=None):
    """Split a video clip's sound onto an audio track (as Jianying's 分離音訊): the new audio
    clip takes the volume and fades, the video clip is silenced. streams: the sound streams
    to detach, an audio clip each on its own track (a recording with several); None: the one
    the clip plays. Returns the first new clip."""
    _, c = find(proj, clip_id)
    if c["type"] != "video":
        raise EditError("only video clips have sound to detach")
    m = c["media"]
    fades = {k: c.pop(k) for k in ("fade_in_us", "fade_out_us") if c.get(k)}
    out = []
    for n in [c.get("audio_stream", 0)] if streams is None else streams:
        a = {"id": new_clip_id(proj), "type": "audio", "name": c.get("name") or "audio",
             "start_us": c["start_us"], "duration_us": c["duration_us"],
             "source_start_us": c.get("source_start_us", 0),
             "media": {"path": m["path"], "duration_us": m.get("duration_us")},
             "volume": copy.deepcopy(c.get("volume", 1.0)), **copy.deepcopy(fades)}
        if n:
            a["audio_stream"] = int(n)
        if c.get("speed"):
            a["speed"] = c["speed"]
        # the first audio track with room for it (free_range is None where it overlaps a clip)
        dst = next((t for t in proj["tracks"] if t["kind"] == "audio"
                    and free_range(t, a["start_us"], end(a)) is not None), None)
        if dst is None:
            dst = add_track(proj, "audio")
        dst["clips"].append(a)
        _sort(dst)
        out.append(a)
    c["volume"] = 0.0
    return out[0]


def set_audio_stream(proj, clip_id, n):
    """Which of its file's sound streams an audio or video clip plays (0: the first)."""
    _, c = find(proj, clip_id)
    if c["type"] not in ("audio", "video") or not c.get("media"):
        raise EditError("only video and audio clips have sound streams")
    n = int(n)
    if n < 0:
        raise EditError("no such sound stream")
    if n:
        c["audio_stream"] = n
    else:
        c.pop("audio_stream", None)


# -- shared compounds -------------------------------------------------------------------------------
def _container_id(root, container):
    """The id of the compound whose tracks `container` holds (the root one's: the project itself)."""
    if container is root:
        return root["active_timeline"]
    for k, v in root["compounds"].items():
        if v is container:
            return k
    return None


def add_library_compound(root, pack):
    """A compound from the Library (userlib.load_compound) into the project, with the
    compounds it shows: new ids for them and their clips. The same file, unchanged since,
    is added once: its compound is used again. Returns the compound's id here."""
    comps = root.setdefault("compounds", {})
    for k, comp in comps.items():
        if comp.get("library_source") == pack["source"]:
            return k
    ids = {}
    for old in pack["compounds"]:
        ids[old] = project.new_compound_id(root)
        comps[ids[old]] = {"tracks": []}                 # (taken, for the next new id)
    for old, comp in pack["compounds"].items():
        comp = copy.deepcopy(comp)
        renamed = {}
        for t in project.all_tracks(comp["tracks"]):
            for c in t["clips"]:
                renamed[c["id"]] = c["id"] = new_clip_id()
                for h in project.compound_holders(c):    # (a compound clip, mask or effect source)
                    if h["compound_id"] in ids:
                        h["compound_id"] = ids[h["compound_id"]]
        _repoint(comp["tracks"], renamed)
        for p in comp.get("params") or []:               # a component's parameters follow its layers
            p["binds"] = [[renamed.get(cid, cid), prop] for cid, prop in p.get("binds") or []]
            if p.get("exprs"):
                p["exprs"] = {components.expr_key(renamed.get(k.split(":", 1)[0], k.split(":", 1)[0]), k.split(":", 1)[1]): x
                              for k, x in p["exprs"].items()}
        comps[ids[old]] = comp
    top = comps[ids[pack["root"]]]
    top["library_source"] = pack["source"]
    if pack.get("name"):                                 # named as it was saved
        top["name"] = pack["name"]
    if top.get("canvas") == "parent":                    # a group's (saved before they were left out of the compound list): it has no
        for k in ("canvas", "matte", "anchor"):          # canvas of its own to be shown by a compound clip with - the project's
            top.pop(k, None)
        top["width"], top["height"] = root.get("width", 1920), root.get("height", 1080)
    project.link(root)
    return ids[pack["root"]]


def place_library_compound(root, container, pack, track_id, start_us, media_dir=None):
    """A compound saved in the Library (userlib.load_compound) into the project (add_library_compound) and onto container as a
    compound clip (place_compound), its built-in assets' pictures drawn again into media_dir; a 3D 場景 with its camera.
    Returns the clip."""
    kid = add_library_compound(root, pack)
    if media_dir:
        from . import assets
        assets.restore(project.walk_clips(root["compounds"][kid]["tracks"]), media_dir)
    c = place_compound(root, container, kid, track_id, start_us)
    if pack.get("camera"):
        c["camera"] = copy.deepcopy(pack["camera"])
    return c


def place_compound(root, container, ref, track_id, start_us):
    """A new clip showing shared compound (or another timeline, nested as in Resolve) ref in
    container (the open timeline or an open compound) at start_us: on track_id when it has
    room, else a new picture track. A timeline or compound can never show itself."""
    try:
        comp = project.content(root, ref)
    except StopIteration:
        raise EditError("unknown compound or timeline") from None
    if project.contains(root, ref, _container_id(root, container)):
        raise EditError("a timeline or compound cannot show itself")
    # a timeline is as long as its content; a compound keeps its own length; a static one is
    # placed like a picture
    if comp.get("static"):
        dur = lengths.still_us()
    else:
        dur = int((project.end_us(comp["tracks"]) if comp.get("fit")
                   else comp.get("duration_us") or project.end_us(comp["tracks"])) or MIN_US)
    clip = {"id": new_clip_id(), "type": "compound", "name": comp.get("name") or tr("複合片段"),
            "start_us": max(0, int(start_us)), "duration_us": dur, "source_start_us": 0,
            "compound_id": ref, "compound": comp,
            "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
    track = None
    if track_id:
        t = track_by_id(container, track_id)
        if t["kind"] != "audio" and not project.locked(t):
            best = None
            for lo, hi in gaps(t):
                if hi - lo >= dur:
                    s = min(max(clip["start_us"], lo), hi - dur)
                    if best is None or abs(s - clip["start_us"]) < abs(best - clip["start_us"]):
                        best = s
            if best is not None:
                track, clip["start_us"] = t, int(best)
    if track is None:
        n = sum(1 for t in container["tracks"] if t["kind"] == "video") + 1
        track = {"id": new_track_id(container), "kind": "video", "name": f"video {n}", "clips": []}
        container["tracks"].insert(_visual_slot(container), track)
    track["clips"].append(clip)
    _sort(track)
    return clip


STILL_DEFAULT_US = 5_000_000          # a new static clip lasts as long as a new picture


def freeze_at(tracks, t_us):
    """Re-time content so that what shows at t_us shows at 0 (a static compound shows only its
    first frame): clips are moved t_us earlier, one running across t_us loses what came before
    (as a trim, keyframes kept in place) and one that ended by then is dropped (it could never
    show). Returns the tracks."""
    t_us = int(t_us)
    if t_us <= 0:
        return tracks
    for t in tracks:
        kept = []
        for c in t["clips"]:
            if end(c) <= t_us:
                continue
            if c["start_us"] < t_us:
                d = t_us - c["start_us"]
                _source_on(c, d)
                c["start_us"], c["duration_us"] = t_us, c["duration_us"] - d
                shift_keys(c, d)
                if c.get("fade_in_us"):
                    c["fade_in_us"] = 0
            c["start_us"] -= t_us
            kept.append(c)
        t["clips"] = kept
    return tracks


def _source_on(c, d):
    """Clip c's source from what it shows d us in: its start moved on at the clip's speed. A 曲線變速 is read against the clip's
    length, which is about to change: the speed it has there instead (played backwards or standing there: held)."""
    if c["type"] not in TIMED or project.is_static(c):
        c["source_start_us"] = c.get("source_start_us", 0) + d
        return
    if project.frozen(c) is not None:
        c["freeze"] = dict(c["freeze"], src_us=int(project.frozen(c)))
    src = max(0, round(project.source_time(c, d)))
    v = project.curve_speed(c, d) if c.get("speed_curve") else None
    c.pop("speed_curve", None)
    if project.frozen(c) is not None:
        return
    if v is not None:
        if v > 0:
            c["speed"] = min(max(v, SPEED_MIN), SPEED_MAX)
        else:
            c.pop("speed", None)
            c["freeze"] = {"on": True, "src_us": src}
    c["source_start_us"] = src


READS_CLOCK = re.compile(r"\b(time|progress|duration|wiggle|lfo)\b")


def _to_moment(c, d, base, frame):
    """Clip c (not a group's content) as a layer one frame long that starts as it is d us in: its source, keyframes and what
    its expressions read (project.expr_time). base: how far before its level's 0 the static clip's own 0 is - a kept LFO
    goes on swinging where it was on the timeline, counted from the clip's start."""
    clock = {}
    for prop, text in (c.get("expr") or {}).items():
        off, long = (c.get("expr_clock") or {}).get(prop) or (0, 0)
        if lfo.is_lfo(text):
            off += base - c["start_us"]
            if off:
                clock[prop] = [int(off), 0]
        elif READS_CLOCK.search(json.dumps(text)):
            clock[prop] = [int(off + d), int(long or c["duration_us"])]
    c.pop("expr_clock", None)
    if clock:
        c["expr_clock"] = clock
    if d or c.get("speed_curve"):
        _source_on(c, d)
    if d:
        shift_keys(c, d)
    for f in ("fade_in_us", "fade_out_us", transitions.KEY):
        c.pop(f, None)
    c["start_us"], c["duration_us"] = 0, frame


def _path_refs(obj, out):
    """Into out: the clips whose path obj follows or is written along."""
    for k, v in obj.items() if isinstance(obj, dict) else enumerate(obj) if isinstance(obj, list) else ():
        if k in ("path_id", "on_path") and isinstance(v, str):
            out.add(v)
        elif isinstance(v, (dict, list)) and k not in ("compound", "tracks", "variant_comps", "keys"):
            _path_refs(v, out)


def is_still_frame(tracks, frame):
    """Whether tracks are a static compound's as they are kept: one clip a track, all at 0 and `frame` us long, groups' too."""
    return all(len(t["clips"]) <= 1 and all(
        c["start_us"] == 0 and c["duration_us"] == frame and
        (not project.is_group(c) or not c.get("source_start_us") and is_still_frame(c["tracks"], frame))
        for c in t["clips"]) for t in tracks)


def still_frame(root, tracks, t_us, size, origin=0, gone=None, keep=False):
    """Content as the one frame a static compound is, looking as it does at t_us: every clip that shows then (groups' too) is a
    layer at 0, a frame long, that starts as it was; the others go (their names into the list gone) - or with keep, for a
    static compound of before this was done as it was made, become hidden layers. A group used elsewhere too gets content of
    its own here. size: the canvas; origin: where the tracks' 0 is on the timeline (frames are counted there). Returns {old
    clip id: new} of the groups made separate."""
    from . import parenting
    fps = float(root.get("fps") or 30.0)
    frame = max(1, round(US / fps))
    groups, done, renamed = {}, set(), {}

    def shows(c, t, origin):
        f = lambda us: round((us + origin) * fps / US)                      # noqa: E731  (as render.on_frame)
        return f(c["start_us"]) <= f(t) < f(end(c))

    def look(tracks, t, origin):
        for tr_ in tracks:
            for c in tr_["clips"]:
                if project.is_group(c) and (shows(c, t, origin) or keep):
                    u = round(project.source_time(c, max(0, t - c["start_us"])))
                    who, times, _uses = groups.setdefault(c["compound_id"], (set(), set(), project.shown_by(root, c["compound_id"])))
                    who.add(c["id"])
                    if u not in times:
                        times.add(u)
                        look(c["tracks"], u, 0)

    def settle(tracks, t, origin, base):
        by = {c["id"]: c for tr_ in tracks for c in tr_["clips"]}
        on = {cid for cid, c in by.items() if shows(c, t, origin)}
        refs = set()
        for cid in on:
            _path_refs(by[cid], refs)
            if by[cid].get("parent") in by and by[cid]["parent"] not in on and not keep:
                parenting.bind(tracks, cid, None, t, *size)                 # (what it was bound to goes: it stays where it is)
        out = []
        for tr_ in tracks:
            clips, tr_["clips"] = tr_["clips"], []
            out.append(tr_)
            for c in clips:
                here = c["id"] in on
                if not here and not keep and c["id"] not in refs:
                    if gone is not None and c["type"] != "audio":
                        gone.append(project.clip_name(c))
                    continue
                at = tr_
                if tr_["clips"]:                                            # (one clip a track: the layers' rule)
                    at = {"id": "g" + uuid.uuid4().hex[:8], "kind": tr_["kind"], "name": tr_.get("name", ""), "clips": []}
                    out.append(at)
                at["clips"].append(c)
                if not here:
                    at["hidden"] = True
                d = max(0, t - c["start_us"]) if here else 0
                if project.is_group(c):
                    inside(c, d, base)
                _to_moment(c, d, base, frame)
                if project.is_group(c):
                    c["source_start_us"] = 0
        tracks[:] = out                                                     # (in place: a group's list is its compound's)

    def inside(c, d, base):
        u, kid = round(project.source_time(c, d)), c["compound_id"]
        if u == 0 and is_still_frame(c["tracks"], frame):
            return
        # (uses: counted before any track was taken apart)
        who, times, uses = groups.get(kid) or ({c["id"]}, {u}, project.shown_by(root, kid))
        if not keep and (len(times) > 1 or uses > len(who)):
            renamed.update(_own_group(root, c))
        if c["compound_id"] not in done:
            done.add(c["compound_id"])
            settle(c["tracks"], u, 0, base + c.get("source_start_us", 0) - c["start_us"])
            c["compound"]["duration_us"] = frame

    look(tracks, t_us, origin)
    settle(tracks, t_us, origin, 0)
    return renamed


def _rebind(level, renamed):
    """What component level's parameters set in clips that have new ids ({old: new}) is set in those too."""
    for p in level.get("params") or []:
        p["binds"] = (p.get("binds") or []) + [[renamed[cid], prop] for cid, prop in p.get("binds") or [] if cid in renamed]
        for k, x in list((p.get("exprs") or {}).items()):
            cid, prop = k.split(":", 1)
            if cid in renamed:
                p["exprs"][components.expr_key(renamed[cid], prop)] = x


def flatten_static(level, fps):
    """A static compound's content as one frame: every layer (inside its groups too) starts at 0
    and lasts one frame, a track holding more than one clip hands the others to tracks of their
    own right above it, and the compound lasts that frame - whatever is added fills the picture
    (a layer put after the first frame used never to show)."""
    frame, was = max(1, round(US / fps)), level.get("duration_us")
    taken = {t["id"] for t in project.all_tracks(level["tracks"])}      # (ids are the level's, groups' too)

    def new_id():
        k = len(taken)
        while f"t{k}" in taken:
            k += 1
        taken.add(f"t{k}")
        return f"t{k}"

    def flat(tracks):
        out = []
        for t in tracks:
            out.append(t)
            extra = t["clips"][1:]
            t["clips"] = t["clips"][:1]
            for c in extra:                              # (one clip a track: the layers' rule)
                out.append({"id": new_id(), "kind": t["kind"], "name": t.get("name", ""), "clips": [c]})
        for t in out:
            for c in t["clips"]:
                if not c["start_us"] and c["duration_us"] == was:   # (a layer already: the project's frame rate changed)
                    c["duration_us"] = frame
                elif c["start_us"] or c["duration_us"] != frame:
                    _to_moment(c, 0, c["start_us"], frame)          # (it shows as it starts)
                if project.is_group(c):                  # (in place: the list is its compound's, shared by
                    c["tracks"][:] = flat(c["tracks"])   # every group showing it - a new one would part them)
                    c["source_start_us"] = 0
        return out
    level["tracks"][:] = flat(level["tracks"])           # (in place too: an open group's content is this list)
    level["duration_us"] = frame
    return level


def kind_name(static, component=False):
    """複合片段, 靜態片段, 元件 or 靜態元件."""
    if component:
        return N_("靜態元件") if static else N_("元件")
    return N_("靜態片段") if static else N_("複合片段")


def new_name(comps, static, component=False):
    """"複合片段 n", "靜態片段 n", "元件 n" or "靜態元件 n": the next number of that kind."""
    kind = (component, bool(static))
    n = sum(1 for k in comps.values() if not k.get("fit") and (components.is_component(k), bool(k.get("static"))) == kind) + 1
    return f"{tr(kind_name(static, component))} {n}"


def bake_lfo(tracks, t_us, names=None):
    """names: the global parameters' values then (rack.values). Every LFO on the layers of tracks (groups' too) becomes the number it gives at t_us (the layer's time: t_us minus where it
    starts; a group's layers count from the group's start) and goes."""
    for track in tracks:
        for c in track["clips"]:
            local = max(0, t_us - c["start_us"])
            for prop, text in list((c.get("expr") or {}).items()):
                if not lfo.is_lfo(text):
                    continue
                try:
                    cur = components.number_at(c, prop, local)
                except (KeyError, ValueError, TypeError):
                    continue
                at, long = project.expr_time(c, prop, local, c.get("duration_us") or 0)
                c.update(components._put(c, prop, lfo.safe(text, at / US, cur, long / US, components._rack_clock(text, names, at))))
            left = {k: x for k, x in (c.get("expr") or {}).items() if not lfo.is_lfo(x)}
            if left:
                c["expr"] = left
            else:
                c.pop("expr", None)
            if project.is_group(c):
                bake_lfo(c["tracks"], local + c.get("source_start_us", 0), names)


def has_lfo(clips):
    """Whether any of clips (and the layers inside the groups among them) has a number an LFO swings."""
    return any(components.lfo_layers([{"clips": [c]}]) for c in clips)


def make_compound(root, container, clip_ids, at_us=None, static=False, component=False, lfo_mode="keep", gone=None):
    """Move clips of the open level into a new shared compound and leave one clip showing it
    in their place: over their whole span, on the topmost picture track they used (or a new
    one above it when that has no room). The tracks they were on come along, in order.
    static makes a static compound (靜態片段), which shows only its first frame, like a
    picture: the content becomes the moment at at_us (the playhead, kept inside the span)
    (still_frame: the clips that do not show then go, their names into the list gone). component makes it a component (元件; with static a
    靜態元件). A static one keeps the LFOs of its layers (lfo_mode "keep": they swing as the clip made from it plays, its 讀取時間 on,
    components.content) or has them worked out at that moment ("bake")."""
    picked = [find(container, cid) for cid in dict.fromkeys(clip_ids)]
    if not picked:
        raise EditError(tr("先在時間軸上選取片段"))
    if static and any(c["type"] == "audio" for _, c in picked):
        raise EditError(tr("靜態片段只放畫面：選取裡有聲音片段"))
    ids = {c["id"] for _, c in picked}
    _sever(container, ids)
    s0 = min(c["start_us"] for _, c in picked)
    span = max(end(c) for _, c in picked) - s0
    used = [t for t in container["tracks"] if any(t is tt for tt, _ in picked)]       # bottom first
    inner = []
    for t in used:
        moved = [c for c in t["clips"] if c["id"] in ids]
        t["clips"] = [c for c in t["clips"] if c["id"] not in ids]
        for c in moved:
            c["start_us"] -= s0
        inner.append(dict({k: v for k, v in t.items() if k != "clips"}, clips=moved))
    size = root if container is root or "width" not in container else container
    comps = root.setdefault("compounds", {})
    comp = {"name": new_name(comps, static, component), "width": size.get("width", 1920),
            "height": size.get("height", 1080), "duration_us": int(span), "tracks": inner}
    if component:
        comp.update(component=True, params=[])
    kid = project.new_compound_id(root)
    comps[kid] = comp
    if static:
        frame = max(1, round(US / float(root.get("fps") or 30.0)))
        t = span // 2 if at_us is None else int(at_us) - s0
        t = min(max(t, 0), max(0, span - frame))
        if lfo_mode == "bake":
            bake_lfo(inner, t, rack.values(root, s0 + t))
        still_frame(root, inner, t, (comp["width"], comp["height"]), s0, gone)
        if not any(not k.get("hidden") for k in inner if k["clips"]):
            raise EditError(tr("播放頭的位置沒有畫面：先把播放頭移到要變成圖片的那一刻"))
        comp["duration_us"] = frame
        comp["static"] = True
    clip = {"id": new_clip_id(), "type": "compound", "name": comp["name"], "start_us": int(s0),
            "duration_us": int(span), "source_start_us": 0, "compound_id": kid, "compound": comp,
            "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
    if static and lfo_mode == "keep" and components.swings(comp):      # (kept LFOs move only with 讀取時間 on)
        clip["static_live"] = True
    top = next((t for t in reversed(used) if t["kind"] != "audio"), None)
    if top is None or free_range(top, s0, s0 + span) is None:
        at = container["tracks"].index(top) + 1 if top is not None else _visual_slot(container)
        n = sum(1 for t in container["tracks"] if t["kind"] == "video") + 1
        top = {"id": new_track_id(container), "kind": "video", "name": f"video {n}", "clips": []}
        container["tracks"].insert(at, top)
    top["clips"].append(clip)
    _sort(top)
    project.link(root)
    return clip


def steady(comp):
    """Whether everything in compound comp lasts its whole length: every clip starts at 0 and
    all are as long as each other (a group's clips as long as the group), and none is sound -
    so 轉為靜態片段 (to_static) loses nothing of its layout."""
    def ok(tracks, length):
        for t in tracks:
            for c in t["clips"]:
                if c["type"] == "audio" or c["start_us"] != 0:
                    return False
                if length is not None and abs(c["duration_us"] - length) > KEY_TOL_US:
                    return False
                length = c["duration_us"]
                if project.is_group(c) and not ok(c["tracks"], c["duration_us"]):
                    return False
        return True
    return ok(comp["tracks"], None)


def to_static(root, kid, lfo_mode="keep"):
    """轉為靜態片段: compound kid (a steady one) becomes a static one, shown like a picture
    (its first frame) by every clip showing it; a component becomes a 靜態元件."""
    comp = (root.get("compounds") or {}).get(kid)
    if not comp:
        raise EditError(tr("只有複合片段可以轉成靜態片段（時間線不行）"))
    if comp.get("static"):
        raise EditError(tr("已經是靜態片段"))
    if not steady(comp):
        raise EditError(tr("裡面的片段要全部從頭開始、長度一樣，而且沒有聲音"))
    if lfo_mode == "bake":
        bake_lfo(comp["tracks"], 0, rack.values(root, 0))
    _rebind(comp, still_frame(root, comp["tracks"], 0, (comp.get("width") or 1920, comp.get("height") or 1080)))
    comp["duration_us"] = max(1, round(US / float(root.get("fps") or 30.0)))
    comp["static"] = True
    live = lfo_mode == "keep" and components.swings(comp)       # (kept LFOs move only with 讀取時間 on)
    for c in project.all_clips(root):
        if project.ref_of(c) == kid:
            for k in ("speed", "speed_curve", "freeze", "keep_pitch", "frame_interp"):       # (a picture has no time of its own)
                c.pop(k, None)
            c["source_start_us"] = 0
            if live:
                c["static_live"] = True
    project.link(root)


def new_static(root, container, at_us, track_id=None):
    """An empty static clip at at_us (enter it to build its picture)."""
    return new_compound(root, container, at_us, track_id, static=True)


def add_compound(root, static=False, size=None, component=False):
    """A new empty compound entry (static: a static one; component: a component, 元件),
    size (width, height) or the project's; no clip shows it yet (it can be opened by
    itself). Returns its id."""
    comps = root.setdefault("compounds", {})
    w, h = size or (root.get("width", 1920), root.get("height", 1080))
    kid = project.new_compound_id(root)
    comps[kid] = {"name": new_name(comps, static, component), "width": w, "height": h,
                  "duration_us": STILL_DEFAULT_US, "tracks": [{"id": "t0", "kind": "video", "name": "V1", "clips": []}]}
    if static:
        comps[kid]["static"] = True
    if component:
        comps[kid].update(component=True, params=[])
    return kid


def new_compound(root, container, at_us, track_id=None, static=False, component=False):
    """A new empty compound (static: a static one; component: a component) and a clip
    showing it at at_us: on track_id, or else on the topmost picture track with room there,
    or a new track. Enter the clip to fill it."""
    size = root if container is root or "width" not in container else container
    kid = add_compound(root, static, (size.get("width", 1920), size.get("height", 1080)), component)
    if track_id is None:
        track_id = next((t["id"] for t in reversed(container["tracks"]) if t["kind"] == "video"
                         and not project.locked(t) and free_range(t, at_us, at_us + lengths.still_us()) is not None), None)
    return place_compound(root, container, kid, track_id, at_us)


def _scenes(root):
    """How many compounds are named as 3D scenes, in Chinese or in the interface's language."""
    starts = ("3D 場景", tr("3D 場景 {n}").format(n="").rstrip())
    return sum(1 for k in root["compounds"].values() if str(k.get("name", "")).startswith(starts))


def make_scene(root, container, clip_ids):
    """建立 3D 場景: the clips go into a new 3D 場景 (new_scene's) and one clip showing it stands where they were. They look as they did
    (the camera looks straight at the z = 0 they are on) and can now be moved in depth."""
    c = make_compound(root, container, clip_ids)
    comp = c["compound"]
    n = _scenes(root) + 1
    comp["name"] = c["name"] = tr("3D 場景 {n}").format(n=n)
    c["camera"] = {"on": True, "fov": 40.0, "z": -1.0 / math.tan(math.radians(40.0) / 2)}
    return c


def new_camera(level, params, path, at_us, track_id=None):
    """相機: a camera object (camera.is_clip) at at_us in the level, a 3D 場景: an 空物體 that draws nothing but a frame while selected, standing
    where a camera of the scene stands by itself (looking straight ahead), with the lens in c["camera"]. params, path: the 空物體 it is made of."""
    from . import assets, library
    c = library.place_item(level, assets.item(params, path), track_id, at_us)
    c["asset"] = params
    c["name"] = tr("相機")
    c.setdefault("transform", {})["z"] = -1.0 / math.tan(math.radians(40.0) / 2)
    c["camera"] = {"fov": 40.0, "aperture": 0.0}        # (no target: it is turned by the clip's 旋轉 X, Y, Z)
    return c


def new_light(level, kind, params, path, at_us, track_id=None):
    """燈光: a light object of `kind` (lights.KINDS) at at_us in the level, a scene. params, path: the 空物體 it is made of."""
    from . import assets, library, lights
    c = library.place_item(level, assets.item(params, path), track_id, at_us)
    c["asset"] = params
    c["name"] = tr(lights.KINDS[kind], "inspector")
    c.setdefault("transform", {}).update(lights.new_transform(kind))
    c["light"] = lights.new_settings(kind)
    return c


def new_primitive(level, kind, params, path, at_us, track_id=None, color="#ffffff"):
    """基礎物件: a basic solid (mesh.PRIMITIVES) at at_us in the level, a 3D 場景: an 空物體 as wide and high as it, with how deep it is
    in c["solid"], turned a little so that it is seen to be solid. params, path: the 空物體 it is made of."""
    from . import assets, library, mesh
    name, w, h, depth, bevel = mesh.PRIMITIVES[kind]
    k = params["w"] / 100                              # (the 小 空物體 it is made of is 100 px of a 1080-high canvas)
    params = assets.normalize(dict(params, w=round(w * k), h=round(h * k), color=assets.to_rgba(color)))
    c = library.place_item(level, assets.item(params, path), track_id, at_us)
    c["asset"] = params
    c["name"] = tr(name, "asset")
    c.setdefault("transform", {}).update(rot_x=-20.0, rot_y=30.0 if kind != "sphere" else 0.0)
    c["solid"] = {"on": True, "prim": kind, "depth": float(depth), "bevel": float(bevel)}
    return c


def _set_surface(h, path):
    from . import library
    if not path:
        h.pop("surface", None)
        h.pop("surface_info", None)
        return
    try:
        info = library.probe(path)
    except EditError:
        raise
    except Exception:
        raise EditError(tr("讀不到：{v}").format(v=os.path.basename(path))) from None
    if info.get("kind") not in ("image", "video"):
        raise EditError(tr("表面只能放圖片或影片"))
    h["surface"] = path.replace("\\", "/")
    upright.chosen(h, h["surface"], info.get("kind") == "video")
    h["surface_info"] = {k: info[k] for k in ("kind", "width", "height", "duration_us") if k in info}


def new_model(level, params, path, model_path, size, at_us, track_id=None, name=None):
    """匯入模型: a model (models.convert's .kmodel at model_path, size: its (x, y, z) proportions) at at_us in the level, a 3D 場景:
    an 空物體 whose width and height are the model's, its longest side 600 px of a 1080-high canvas, with how deep it is in c["solid"].
    params, path: the 空物體 it is made of."""
    from . import assets, library
    k = params["w"] / 100                              # (the 小 空物體 it is made of is 100 px of a 1080-high canvas)
    params = assets.normalize(dict(params, w=max(1, round(600 * size[0] * k)), h=max(1, round(600 * size[1] * k)),
                                   color=[1.0, 1.0, 1.0, 1.0]))          # (a tint over the model's own colours)
    c = library.place_item(level, assets.item(params, path), track_id, at_us)
    c["asset"] = params
    c["name"] = name or tr("模型", "name")
    c.setdefault("transform", {})
    c["solid"] = {"on": True, "prim": "model", "model": model_path, "depth": float(max(1.0, round(600 * size[2], 1))), "advanced": True}
    return c


def new_scene(root, container, at_us, track_id=None):
    """3D 場景: a new empty compound with a camera on (camera.py) and a clip showing it at at_us (new_compound's). Enter the clip to put clips
    in it; they get 3D 位置 and 3D 旋轉, the camera is in 屬性."""
    c = new_compound(root, container, at_us, track_id)
    comp = c["compound"]
    n = _scenes(root) + 1
    comp["name"] = tr("3D 場景 {n}").format(n=n)
    c["name"] = comp["name"]
    c["camera"] = {"on": True, "fov": 40.0, "z": -1.0 / math.tan(math.radians(40.0) / 2)}
    return c


def _copy_compound(root, src):
    """A new compound entry with a copy of src's content (a compound, or a nested timeline),
    named "… 副本". Returns its id (link the project afterwards)."""
    copy_ = {k: v for k, v in src.items() if k not in ("id", "tracks")}
    copy_["tracks"] = json.loads(json.dumps(project._tracks_out(src["tracks"])))
    kid = project.new_compound_id(root)
    copy_["name"] = tr("{name} 副本").format(name=src.get("name") or tr("複合片段"))
    root.setdefault("compounds", {})[kid] = copy_
    return kid


def _repoint(obj, renamed):
    """What names a clip or track of a copied content by its id (父子綁定, 路徑跟隨, text on a path, a track mask - of one shape on it
    too - or source, the sound an LFO keeps time with) names its copy."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("parent", "path_id", "on_path", "track_id", "clip_id", "beat_of") and isinstance(v, str):
                obj[k] = renamed.get(v, v)
            else:
                _repoint(v, renamed)
    elif isinstance(obj, list):
        for v in obj:
            _repoint(v, renamed)


def _own_group(root, g):
    """Give group g content of its own, the groups inside it too, with new ids for the clips and tracks (the layer list, the
    preview and every edit find a clip by its id). Returns {old clip id: new} of its own clips and those inside (link the
    project afterwards)."""
    src = root["compounds"][g["compound_id"]]
    comp = {k: copy.deepcopy(v) for k, v in src.items() if k not in ("id", "tracks")}
    comp["tracks"] = json.loads(json.dumps(project._tracks_out(src["tracks"])))
    renamed, clips = {}, {}
    for t in comp["tracks"]:
        renamed[t["id"]] = t["id"] = "g" + uuid.uuid4().hex[:8]
        for k in t["clips"]:
            old, k["id"] = k["id"], new_clip_id()
            renamed[old] = clips[old] = k["id"]
    _repoint(comp["tracks"], renamed)
    kid = project.new_compound_id(root)
    root["compounds"][kid] = comp
    g["compound_id"] = kid
    project.link_clip(root["compounds"], g)
    for t in comp["tracks"]:
        for k in t["clips"]:
            if project.is_group(k) and k.get("compound_id"):
                clips.update(_own_group(root, k))
    return clips


def clone_compound(root, compound_id):
    """A copy of compound compound_id as a compound of its own (no clip shows it yet).
    Returns its id."""
    kid = _copy_compound(root, root["compounds"][compound_id])
    project.link(root)
    return kid


def make_unique(root, container, clip_id):
    """Give one compound clip or group its own copy of its content (edits no longer reach the others). What a component's
    parameters set inside a group goes on being set in it."""
    _, c = find(container, clip_id)
    if not project.ref_of(c):
        raise EditError("not a compound clip")
    if project.is_group(c):
        if project.shown_by(root, c["compound_id"]) < 2:
            raise EditError(tr("這個群組沒有和別的群組共用內容"))
        renamed = _own_group(root, c)
        _rebind(container, renamed)
        project.link(root)
        return c
    kid = _copy_compound(root, c["compound"])
    c["compound_id"] = kid
    project.link(root)
    return c


def clone_clips(root, level, clip_ids):
    """建立獨立副本: copies of the clips right after them, as duplicate_clips, each compound
    copy with its own copy of its compound (editing it leaves the original alone)."""
    new = duplicate_clips(root, level, clip_ids)
    for c in new:
        if project.ref_of(c):
            make_unique(root, level, c["id"])
    return new


def rename_compound(root, compound_id, name):
    """Rename a compound; _thumbnail (the project's thumbnail) only fits a static one."""
    comp = root["compounds"][compound_id]
    name = str(name).strip() or tr("複合片段")
    if name == project.THUMBNAIL and not comp.get("static"):
        raise EditError(tr("{THUMBNAIL} 一定要是靜態複合片段").format(THUMBNAIL=project.THUMBNAIL))
    comp["name"] = name


# -- the compound list's folders (root["compound_folders"]: [{id, name, parent}]; a compound's "folder" is a folder id) ------------
def compound_folder(root, folder_id):
    for f in root.get("compound_folders") or []:
        if f["id"] == folder_id:
            return f
    raise EditError("folder not found")


def compound_folder_below(root, folder_id):
    """Folder ids inside folder_id, itself included."""
    out, todo = set(), [folder_id]
    while todo:
        f = todo.pop()
        out.add(f)
        todo += [g["id"] for g in root.get("compound_folders") or [] if g.get("parent") == f]
    return out


def add_compound_folder(root, name, parent=None):
    """A new folder in the compound list (inside folder `parent`, else at the top). Returns its id."""
    if parent:
        compound_folder(root, parent)
    ids = {f["id"] for f in root.get("compound_folders") or []}
    n = 1
    while f"cf{n}" in ids:
        n += 1
    root.setdefault("compound_folders", []).append(
        {"id": f"cf{n}", "name": str(name).strip() or tr("新資料夾"), "parent": parent or None})
    return f"cf{n}"


def rename_compound_folder(root, folder_id, name):
    name = str(name).strip()
    if not name:
        raise EditError("name is empty")
    compound_folder(root, folder_id)["name"] = name


def move_to_compound_folder(root, ident, folder_id=None):
    """Compound (or folder) `ident` into folder `folder_id` (None: the top of the list)."""
    if folder_id:
        compound_folder(root, folder_id)
    if ident.startswith("cf"):
        if folder_id and folder_id in compound_folder_below(root, ident):
            raise EditError("a folder cannot go into itself")
        compound_folder(root, ident)["parent"] = folder_id or None
    else:
        comp = root["compounds"][ident]
        if folder_id:
            comp["folder"] = folder_id
        else:
            comp.pop("folder", None)


def delete_compound_folder(root, folder_id):
    """The folder goes; what it holds moves up into its own folder."""
    f = compound_folder(root, folder_id)
    up = f.get("parent")
    for g in root["compound_folders"]:
        if g.get("parent") == folder_id:
            g["parent"] = up
    for comp in root.get("compounds", {}).values():
        if comp.get("folder") == folder_id:
            if up:
                comp["folder"] = up
            else:
                comp.pop("folder", None)
    root["compound_folders"] = [g for g in root["compound_folders"] if g["id"] != folder_id]
    if not root["compound_folders"]:
        root.pop("compound_folders")


def delete_compound(root, compound_id, force=False):
    """Remove a shared compound; with force also every clip that shows it (anywhere)."""
    uses = project.compound_uses(root).get(compound_id) or []
    if uses and not force:
        raise EditError("still used on a timeline")
    if compound_id == root.get("active_timeline"):
        raise EditError(tr("先切到別的時間線再刪除這個"))
    shown = {id(c) for _, _, c in uses}
    with ExitStack() as back:
        for owner in root.get("compounds", {}).values():
            if owner.get("canvas") != "parent":                  # (a level: its groups are looked at from it)
                back.enter_context(_given_back(owner, root))
        for owner in list(root.get("compounds", {}).values()):
            for t in owner["tracks"]:
                t["clips"] = [c for c in t["clips"] if id(c) not in shown]
        root["compounds"].pop(compound_id, None)
    project.link(root)


# -- components (元件: static compounds with parameters, components.py) ------------------------------
def _component(root, kid):
    comp = (root.get("compounds") or {}).get(kid)
    if not components.is_component(comp):
        raise EditError(tr("不是元件"))
    return comp


def make_component(root, kid):
    """Make compound kid a component (元件; a static one a 靜態元件): its clips can be given
    parameters, which every clip showing it sets for itself."""
    comp = (root.get("compounds") or {}).get(kid)
    if not comp or comp.get("fit"):
        raise EditError(tr("只有複合片段可以轉成元件（時間線不行）"))
    comp["component"] = True
    comp.setdefault("params", [])


def unmake_component(root, kid):
    """A component back to a plain compound (or static compound): its parameters go, and what
    the clips showing it had set for them."""
    comp = _component(root, kid)
    comp.pop("component", None)
    comp.pop("params", None)
    for _tl, _path, c in project.compound_uses(root).get(kid) or []:
        c.pop("params", None)


def _check_binds(comp, kind, binds):
    index = components.layer_index(comp)
    out = []
    for cid, prop in binds:
        if cid not in index or prop not in components.props_of(index[cid][1]):
            raise EditError(tr("這個圖層沒有那個屬性"))
        if components.prop_kind(prop) != kind:
            raise EditError(tr("「{v}」不是{v2}參數能設的").format(v=components.prop_label(index[cid][1], prop), v2=components.KINDS[kind]))
        out.append([cid, prop])
    return out


def _unbind(comp, binds):
    gone = {tuple(b) for b in binds}
    for p in components.params(comp):
        p["binds"] = [b for b in p.get("binds") or [] if tuple(b) not in gone]
        for cid, prop in gone:                           # (the expression a number was set through goes too)
            (p.get("exprs") or {}).pop(components.expr_key(cid, prop), None)
        if "exprs" in p and not p["exprs"]:
            del p["exprs"]


def add_param(root, kid, kind, name, binds, make=False):
    """A new parameter of component kid setting prop of each layer of binds [(clip id,
    prop)] (taken from any parameter that set it before: one parameter per property); no
    binds: one made by hand, of the given kind, to be handed layers later. make: kid is
    made a component first when it is a plain compound. Returns it."""
    if make and not components.is_component((root.get("compounds") or {}).get(kid)):
        make_component(root, kid)
    comp = _component(root, kid)
    if kind not in components.KINDS:
        raise EditError(f"unknown parameter kind {kind}")
    binds = _check_binds(comp, kind, binds)
    _unbind(comp, binds)
    ids = {p["id"] for p in components.params(comp)}
    pid = next(f"p{i}" for i in range(1, len(ids) + 2) if f"p{i}" not in ids)
    p = {"id": pid, "name": str(name).strip() or tr(components.KINDS[kind]), "kind": kind, "binds": binds}
    if not binds:
        p["default"] = components.clean(p, components.FALLBACK[kind])
    comp.setdefault("params", []).append(p)
    return p


def set_param_kind(root, kid, pid, kind):
    """A parameter made by hand takes another kind: its default starts again, and what clips set for it goes. One that
    sets layers keeps its kind (the layers' props are of it): let go of them first."""
    comp = _component(root, kid)
    p = components.param(comp, pid)
    if p is None:
        raise EditError(tr("元件沒有這個參數"))
    if kind not in components.KINDS:
        raise EditError(f"unknown parameter kind {kind}")
    if kind == p["kind"]:
        return
    if p.get("binds"):
        raise EditError(tr("這個參數還在控制片段：先解除片段，才能改種類"))
    p["kind"] = kind
    p["default"] = components.clean(p, components.FALLBACK[kind])
    p.pop("exprs", None)
    for _tl, _path, c in project.compound_uses(root).get(kid) or []:
        for held in ("params", "places"):
            own = c.get(held) or {}
            own.pop(pid, None)
            if not own:
                c.pop(held, None)


def bind_param(root, kid, pid, binds):
    """Let parameter pid set these layers' props too."""
    comp = _component(root, kid)
    p = components.param(comp, pid)
    if p is None:
        raise EditError(tr("元件沒有這個參數"))
    binds = _check_binds(comp, p["kind"], binds)
    _unbind(comp, binds)
    p["binds"] = (p.get("binds") or []) + binds


def unbind_param(root, kid, binds):
    """No parameter sets these [(clip id, prop)] any more."""
    _unbind(_component(root, kid), binds)


def set_prop_expr(proj, clip_id, prop, text):
    """The expression (propexpr.py) the clip's number prop ("group.key", components.number_props_of)
    follows; "" takes it away."""
    _, c = find(proj, clip_id)
    if prop not in components.number_props_of(c) + components.instance_props(c):
        raise EditError(tr("這個片段沒有那個數字"))
    if lfo.is_lfo(text):
        why = lfo.check(text)
        if why:
            raise EditError(tr("LFO 有問題：{why}").format(why=why))
        text = copy.deepcopy(text)
        note_beats(text)
    elif mapping.is_mapping(text):
        why = mapping.check(text)
        if why:
            raise EditError(tr("映射有問題：{why}").format(why=why))
        text = copy.deepcopy(text)
    else:
        text = str(text).strip()
        why = expr.check(text) if text else None
        if why:
            raise EditError(tr("表達式有問題：{why}").format(why=why))
    (c.get("expr_clock") or {}).pop(prop, None)              # (the new one reads the layer's own time)
    if not c.get("expr_clock"):
        c.pop("expr_clock", None)
    if text:
        c.setdefault("expr", {})[prop] = text
    else:
        (c.get("expr") or {}).pop(prop, None)
        if not c.get("expr"):
            c.pop("expr", None)
    return c


BAKE_SAMPLES = 4000                      # at most this many readings of an expression when it is baked


def bake_prop_expr(proj, clip_id, prop, fps, names_at=None):
    """The expression, 映射 or LFO a number prop follows, written down as keyframes (read once a frame - coarser on a long clip -
    and kept as the fewest straight pieces within half a percent, curves.simplify), and taken off the prop. names_at(us): the
    global parameters' values that far into the clip (rack.values); without it they are not known, and an expression that
    asks for one gives the number as it is."""
    from . import propexpr
    _, c = find(proj, clip_id)
    text = (c.get("expr") or {}).get(prop)
    if text is None:
        raise EditError(tr("這個數字沒有表達式"))
    group, key = prop.split(".", 1)
    if group.startswith(("fxsrc:", "place:")):
        group, _, key = prop.rpartition(".")
    if group == "params":
        raise EditError(tr("元件的參數還不能烘焙"))
    factor = components.number_info(c, prop)[2] or 1
    dur = int(c["duration_us"])
    step = max(curves.US / fps, dur / BAKE_SAMPLES)
    times = [int(round(i * step)) for i in range(int(dur // step) + 1)]
    if times[-1] != dur:
        times.append(dur)
    samples = []
    for t in times:
        v = components.number_at(propexpr.at(c, t, names_at(t) if names_at else None), prop, t) / factor
        samples.append((t, v))
    keys = [[t, v, 0.0, 0.0, 0.0, 0.0] for t, v in curves.simplify(samples)]
    if group == "camera" and c["type"] in ("group", "compound"):     # (kept in the time of what is inside, _params)
        inside = {int(round(project.source_time(c, k[0]))): k for k in keys}
        keys = [[t, *inside[t][1:]] for t in sorted(inside)]
    set_prop_expr(proj, clip_id, prop, "")
    if group == "camera" and c["type"] in ("group", "compound"):
        c["camera"][key] = {"keys": keys}               # (set_keys would hold them to the clip's length)
    else:
        set_keys(proj, clip_id, group, key, keys)
    return c


def set_prop_link(level, clip_id, prop, name):
    """Bind prop of a clip (racklinks.py: a colour, words, a font, a switch, ...) to the global parameter
    `name` ("": unbind)."""
    c = find(level, clip_id)[1]
    if not name:
        (c.get("links") or {}).pop(prop, None)
        if "links" in c and not c["links"]:
            del c["links"]
        return c
    if not racklinks.kinds(c, prop):
        raise EditError(tr("這個欄位不能綁定全局參數"))
    c.setdefault("links", {})[prop] = str(name)
    return c


# -- the parameter rack (全局參數架, rack.py) --------------------------------------------------------
def _rack_param(root, rid):
    p = rack.find(root, rid)
    if p is None:
        raise EditError(tr("沒有這個全局參數"))
    return p


def _rack_value(kind, value, items=()):
    try:
        return rack.clean(kind, value, items)
    except (ValueError, TypeError) as exc:
        raise EditError(tr("參數的值不對：{exc}").format(exc=exc)) from None


def add_rack_param(root, name, value=None, kind="number", items=None):
    """A new global parameter of kind (rack.KINDS; items: a menu's choices); returns it."""
    name = str(name).strip()
    why = rack.name_problem(root, name)
    if why:
        raise EditError(why)
    if kind not in rack.KINDS:
        raise EditError(tr("不認得的參數類型"))
    if kind == "menu":
        items = rack.clean_items(items if items is not None else rack.DEFAULT_ITEMS)
        if not items:
            raise EditError(tr("選單至少要有一個選項"))
    else:
        items = []
    value = rack.default_value(kind, items) if value is None else _rack_value(kind, value, items)
    ids = {p["id"] for p in rack.params(root)}
    rid = next(f"r{i}" for i in range(1, len(ids) + 2) if f"r{i}" not in ids)
    p = {"id": rid, "name": name, "value": value}
    if kind != "number":                                     # (a number is stored as it always was)
        p["kind"] = kind
    if kind == "menu":
        p["items"] = items
    root.setdefault("rack", []).append(p)
    return p


def set_rack_items(root, rid, items):
    """A menu parameter's choices. A value (keyframes too) whose choice is gone takes the one now at its place -
    so renaming a choice keeps it - and clips' filter menus follow by name (racklinks.py)."""
    p = _rack_param(root, rid)
    if rack.kind_of(p) != "menu":
        raise EditError(tr("這個參數不是選單"))
    items = rack.clean_items(items)
    if not items:
        raise EditError(tr("選單至少要有一個選項"))
    old = p.get("items") or []

    def follow(v):
        if v in items:
            return v
        i = old.index(v) if v in old else 0
        return items[min(i, len(items) - 1)]

    if curves.is_animated(p.get("value")):
        for k in p["value"]["keys"]:
            k[1] = follow(k[1])
    else:
        p["value"] = follow(p.get("value"))
    p["items"] = items
    return p


def rename_rack_param(root, rid, name):
    """Rename a parameter; every expression that reads it (clips', other parameters') follows."""
    p = _rack_param(root, rid)
    name = str(name).strip()
    why = rack.name_problem(root, name, rid)
    if why:
        raise EditError(why)
    old, p["name"] = p["name"], name
    if old == name:
        return p
    for q in rack.params(root):
        if q.get("expr"):
            q["expr"] = rack.rename_in(q["expr"], old, name)
        if lfo.is_lfo(q.get("lfo")):
            q["lfo"] = lfo.renamed(q["lfo"], old, name)
    for chain in soundfx.every_chain(root):
        for _path, e in soundfx.entries(chain):
            if e.get("expr"):
                e["expr"] = {k: rack.rename_expr(x, old, name) for k, x in e["expr"].items()}
    for d in soundfx.channel_exprs(root):                # (tracks', buses' and lines' faders)
        d.update({k: rack.rename_expr(x, old, name) for k, x in d.items()})
    for c in rack.clips_with_exprs(root):
        if c.get("expr"):
            c["expr"] = {k: rack.rename_expr(x, old, name) for k, x in c["expr"].items()}
        if c.get("links"):
            c["links"] = {k: name if x == old else x for k, x in c["links"].items()}
    for node in _rack_nodes(root):                      # (全局參數 nodes read it by name)
        if node.get("value") == old:
            node["value"] = name
    return p


def delete_rack_param(root, rid):
    """Remove a parameter (expressions that read it are left, and read nothing)."""
    _rack_param(root, rid)
    root["rack"] = [p for p in rack.params(root) if p["id"] != rid]
    if not root["rack"]:
        del root["rack"]


def move_rack_param(root, rid, d):
    ps = rack.params(root)
    i = next((i for i, p in enumerate(ps) if p["id"] == rid), None)
    if i is None:
        raise EditError(tr("沒有這個全局參數"))
    j = min(max(i + d, 0), len(ps) - 1)
    ps.insert(j, ps.pop(i))


def set_rack_expr(root, rid, text):
    """The expression of a parameter ("" or "input": none). Refused when it makes a circle."""
    p = _rack_param(root, rid)
    if rack.kind_of(p) not in rack.DRIVEN:
        raise EditError(tr("只有數字和整數參數可以用表達式"))
    text = str(text).strip()
    why = expr.check(text) if text else None
    if why:
        raise EditError(tr("表達式有問題：{why}").format(why=why))
    before = p.get("expr")
    if not text or text == "input":
        p.pop("expr", None)
        return p
    heard = soundmeter.loops(root)
    p["expr"] = text

    def undo():
        if before:
            p["expr"] = before
        else:
            p.pop("expr", None)

    loop = rack.cycle(root)
    if loop:
        undo()
        raise EditError(tr("循環依賴：") + " → ".join(loop + [loop[0]]))
    try:
        soundmeter.refuse_new_loops(root, heard)
    except soundmeter.MeterError as exc:
        undo()
        raise EditError(str(exc)) from None
    return p


def set_rack_lfo(root, rid, spec):
    """The LFO (lfo.py) a parameter is the output of; None takes it away (the parameter is its value again)."""
    p = _rack_param(root, rid)
    if spec is None:
        p.pop("lfo", None)
        return p
    if rack.kind_of(p) not in rack.DRIVEN:
        raise EditError(tr("只有數字和整數參數可以用 LFO"))
    why = lfo.check(spec)
    if why:
        raise EditError(tr("LFO 有問題：{why}").format(why=why))
    before = {k: p[k] for k in ("lfo", "sound") if k in p}
    heard = soundmeter.loops(root)
    p["lfo"] = copy.deepcopy(spec)
    note_beats(spec)
    p.pop("sound", None)

    def undo():
        for k in ("lfo", "sound"):
            p.pop(k, None)
        p.update(before)

    loop = rack.cycle(root)                              # (one that controls it follows it)
    if loop:
        undo()
        raise EditError(tr("循環依賴：") + " → ".join(loop + [loop[0]]))
    try:
        soundmeter.refuse_new_loops(root, heard)
    except soundmeter.MeterError as exc:
        undo()
        raise EditError(str(exc)) from None
    return p


def set_rack_sound(root, rid, spec):
    """The meter (soundmeter.py) a number parameter takes its value from; None takes it away (the
    parameter is its value again). Refused when the parameter would hear itself."""
    p = _rack_param(root, rid)
    if spec is None:
        p.pop("sound", None)
        return p
    if rack.kind_of(p) != "number":
        raise EditError(tr("只有數字參數可以用聲音來源"))
    try:
        spec = soundmeter.clean(spec)
        soundmeter.upstream(soundmeter.holder(root, spec["level"]), spec["channel"])
    except (ValueError, soundmeter.MeterError) as exc:
        raise EditError(tr("聲音來源有問題：{exc}").format(exc=exc)) from None
    before, lfo_before = p.get("sound"), p.get("lfo")
    heard = soundmeter.loops(root)
    heard.pop(rid, None)                    # (a circle this one is in already is not a reason to keep it)
    p["sound"] = spec
    p.pop("lfo", None)
    try:
        soundmeter.refuse_new_loops(root, heard)
    except soundmeter.MeterError as exc:
        for key, was in (("sound", before), ("lfo", lfo_before)):
            if was is None:
                p.pop(key, None)
            else:
                p[key] = was
        raise EditError(str(exc)) from None
    return p


def set_rack_value(root, rid, value, t_us=None):
    """A parameter's value; with keyframes, the key at t_us (new when none is there)."""
    p = _rack_param(root, rid)
    value = _rack_value(rack.kind_of(p), value, p.get("items") or ())
    cur = p.get("value", 0.0)
    if not curves.is_animated(cur):
        p["value"] = value
        return p
    if t_us is None:
        raise EditError(tr("這個參數有關鍵幀：要給時間"))
    i = key_at(cur, t_us)
    if i is None:
        cur["keys"].append([int(t_us), value, 0.0, 0.0, 0.0, 0.0])
        cur["keys"].sort(key=lambda k: k[0])
    else:
        cur["keys"][i][1] = value
    return p


def record_rack_value(root, rid, samples, step_us):
    """record_param for a global parameter (its times are the timeline's)."""
    p = _rack_param(root, rid)
    kind, items = rack.kind_of(p), p.get("items") or ()
    samples = [(int(max(t, 0)), _rack_value(kind, v, items)) for t, v in samples]
    cur = p.get("value", 0.0)
    if not curves.is_animated(cur):
        p["value"] = samples[-1][1]
        return p
    cur["keys"] = curves.record(cur["keys"], samples, int(step_us), RECORD_BACK_US, 1 << 50, KEY_TOL_US)
    return p


def toggle_rack_key(root, rid, t_us):
    """Add a key at t_us holding the value there, or remove the key that is there."""
    p = _rack_param(root, rid)
    cur = p.get("value", 0.0)
    i = key_at(cur, t_us)
    if i is not None:
        k = cur["keys"].pop(i)
        if not cur["keys"]:
            p["value"] = k[1]
        return p
    v = rack.value_at(p, t_us)
    if curves.is_animated(cur):
        cur["keys"].append([int(t_us), v, 0.0, 0.0, 0.0, 0.0])
        cur["keys"].sort(key=lambda k: k[0])
    else:
        p["value"] = {"keys": [[int(t_us), v, 0.0, 0.0, 0.0, 0.0]]}
    return p


def set_rack_easing(root, rid, t_us, easing):
    """Shape the curve from the key at t_us to the next one with a preset (EASINGS)."""
    p = _rack_param(root, rid)
    if rack.kind_of(p) not in rack.BLENDING:
        raise EditError(tr("這種參數的值不會漸變（到下一個關鍵幀才換）"))
    cur = p.get("value", 0.0)
    i = key_at(cur, t_us)
    if i is None or i + 1 >= len(cur["keys"]):
        raise EditError(tr("需要播放頭上有關鍵幀，而且後面還有下一個"))
    if easing not in EASINGS:
        raise EditError(f"unknown easing {easing}")
    a, b = cur["keys"][i], cur["keys"][i + 1]
    dt = b[0] - a[0]
    x1, x2 = EASINGS[easing]
    a[4], a[5] = x1 * dt, 0.0
    b[2], b[3] = (x2 - 1.0) * dt, 0.0
    return p


def import_rack(root, items):
    """Add the parameters of an exported rack (rack.parse_import); one whose name is taken gets a
    number after it. Returns how many were added."""
    for d in items:
        name, k = d["name"], 2
        while rack.name_problem(root, name):
            name, k = f"{d['name']}{k}", k + 1
        p = add_rack_param(root, name, kind=d.get("kind", "number"), items=d.get("items"))
        p["value"] = copy.deepcopy(d["value"])
        if d.get("expr"):
            p["expr"] = d["expr"]
        if d.get("lfo"):
            p["lfo"] = d["lfo"]
        if d.get("sound"):                      # (a channel of another project's reads 0 until it is picked again)
            p["sound"] = d["sound"]
    loop = rack.cycle(root)
    if loop:                                                  # (names that were taken may have joined a circle)
        for p in rack.params(root)[-len(items):]:
            p.pop("expr", None)
    return len(items)


def set_bind_expr(root, kid, pid, cid, prop, text):
    """The expression (expr.py) through which number parameter pid sets prop of layer cid ("" or
    "input": the value as it is)."""
    p = components.param(_component(root, kid), pid)
    if p is None:
        raise EditError(tr("元件沒有這個參數"))
    if p["kind"] != "number":
        raise EditError(tr("只有數字參數可以用表達式"))
    if [cid, prop] not in [list(b) for b in p.get("binds") or []]:
        raise EditError(tr("這個參數沒有設定那個屬性"))
    if mapping.is_mapping(text):
        why = mapping.check(text)
        if why:
            raise EditError(tr("映射有問題：{why}").format(why=why))
        text = None if text["mode"] == "direct" else copy.deepcopy(text)
    else:
        text = str(text).strip()
        why = expr.check(text) if text else None
        if why:
            raise EditError(tr("表達式有問題：{why}").format(why=why))
    key = components.expr_key(cid, prop)
    if not text or text == "input":
        (p.get("exprs") or {}).pop(key, None)
        if "exprs" in p and not p["exprs"]:
            del p["exprs"]
    else:
        p.setdefault("exprs", {})[key] = text


def rename_param(root, kid, pid, name):
    p = components.param(_component(root, kid), pid)
    if p is None:
        raise EditError(tr("元件沒有這個參數"))
    p["name"] = str(name).strip() or tr(components.KINDS[p["kind"]])


def move_param(root, kid, pid, d):
    """A parameter d places up (-) or down (+) the list (the order the inspector shows)."""
    ps = _component(root, kid)["params"]
    i = next((i for i, p in enumerate(ps) if p["id"] == pid), None)
    if i is None:
        raise EditError(tr("元件沒有這個參數"))
    j = min(max(i + d, 0), len(ps) - 1)
    ps.insert(j, ps.pop(i))


def delete_param(root, kid, pid):
    """Remove a parameter, and every clip's value for it."""
    comp = _component(root, kid)
    comp["params"] = [p for p in comp["params"] if p["id"] != pid]
    for _tl, _path, c in project.compound_uses(root).get(kid) or []:
        own, places = c.get("params") or {}, c.get("places") or {}
        own.pop(pid, None)
        places.pop(pid, None)
        if not own:
            c.pop("params", None)
        if not places:
            c.pop("places", None)


def set_param_default(root, kid, pid, value):
    """A parameter's default: every clip it sets gets value (at its start, where keyframed)."""
    comp = _component(root, kid)
    p = components.param(comp, pid)
    if p is None:
        raise EditError(tr("元件沒有這個參數"))
    value = components.clean(p, value)
    p["default"] = value                                 # (what it shows while no layer is set by it)
    index = components.layer_index(comp)
    for cid, prop in p.get("binds") or []:
        if cid not in index:
            continue
        t, c = index[cid]
        if not components.prop_alive(c, prop):
            continue
        at = 0
        if prop == "content":
            c["text"]["content"] = value
        elif prop == "text_color":
            set_param(comp, cid, "text", "color", value[:3], at)
        elif prop in ("color", "color2", "stroke_color"):
            set_param(comp, cid, "asset", prop, value, at)
        elif prop == "source":
            size = components.media_size(value) if value else None
            if size is None:
                raise EditError(tr("讀不到這張圖片"))
            replace_media(comp, cid, {"kind": "image", "path": value, "width": size[0], "height": size[1]})
        elif components.is_inst_prop(prop):
            set_param(comp, cid, "params", prop.split(":", 2)[2], value, at)
        elif components.is_check_prop(prop):
            eid = prop.split(":", 1)[1].split(".")[0]
            if prop.startswith(components.FX_ON):
                set_effect_enabled(comp, cid, eid, bool(value), at)
            else:
                set_param(comp, cid, "fx:" + eid, prop.split(".", 1)[1], bool(value), at)
        elif "." in prop:
            group, key = prop.split(".", 1)
            _label, _d, factor, lo, hi = components.number_info(c, prop)
            v = min(max(float(value) / factor, -1e12 if lo is None else lo), 1e12 if hi is None else hi)
            set_param(comp, cid, group, key, v, at)
        elif prop == "visible":
            if len(t["clips"]) > 1:
                raise EditError(tr("「{v}」的軌道上還有別的片段：顯示開關的預設值是整條軌道的隱藏，先把它放到自己的軌道上").format(v=c.get('name') or c['type']))
            if value:
                t.pop("hidden", None)
            else:
                t["hidden"] = True


def reset_params(proj, clip_id, pids=None):
    """A component clip's values for these parameters (None: all) go: it shows the
    component's own again."""
    _, c = find(proj, clip_id)
    own = c.get("params") or {}
    places = c.get("places") or {}
    for pid in list(own) + list(places) if pids is None else pids:
        own.pop(pid, None)
        places.pop(pid, None)                    # (its picture's place goes with it)
    if not own:
        c.pop("params", None)
    if not places:
        c.pop("places", None)
    return c


def delete_use(root, tl_id, path, clip_id):
    """Delete one clip showing a compound: it sits in timeline tl_id, inside the compound
    clips of `path` (their ids, outermost first)."""
    node = project.timeline(root, tl_id)
    for pid in path:
        node = find(node, pid)[1]["compound"]
    delete(node, clip_id)


def set_master_gain(proj, gain):
    """The whole output's volume (the meter's fader); 1 is unchanged."""
    g = min(4.0, max(0.0, float(gain)))
    if abs(g - 1.0) < 1e-4:
        proj.pop("master_gain", None)
    else:
        proj["master_gain"] = round(g, 5)


# -- timelines ------------------------------------------------------------------------------------
def _timeline_id(proj):
    return project._free_id(proj["compounds"], "tl")


def add_timeline(proj, name=None, copy_of=None):
    """A new fit compound (what a timeline was: the project's canvas, as long as its content - empty with V1 / A1, or a copy
    of copy_of), opened as the root."""
    tid = _timeline_id(proj)
    if copy_of:
        src = project.timeline(proj, copy_of)
        tracks = json.loads(json.dumps(project._tracks_out(src["tracks"])))
        for t in tracks:
            for c in t["clips"]:
                c["id"] = new_clip_id()                  # (compound content stays shared)
        name = name or tr("{name} 副本").format(name=src["name"])
    else:
        tracks = [{"id": "t0", "kind": "video", "name": "video 1", "clips": []},
                  {"id": "t1", "kind": "audio", "name": "audio 1", "clips": []}]
    tl = {"name": name or tr("時間線 {n}").format(n=len(project.timelines(proj)) + 1), "tracks": tracks, "fit": True,
          "width": proj["width"], "height": proj["height"], "duration_us": 0}
    proj["compounds"][tid] = tl
    open_timeline(proj, tid)
    return dict(tl, id=tid)


def open_timeline(proj, tl_id):
    project.link(proj)                                   # settle the open timeline first
    tl = project.timeline(proj, tl_id)                   # (raises for an unknown id)
    if not tl.get("fit"):
        raise EditError(tr("這個複合片段不能當時間線打開"))
    proj["active_timeline"] = tl_id
    proj["tracks"] = tl["tracks"]
    project.link(proj)
    project.refresh_duration(proj)


def rename_timeline(proj, tl_id, name):
    project.timeline(proj, tl_id)["name"] = str(name).strip() or tr("時間線", "name")


def delete_timeline(proj, tl_id):
    ids = [k for k, _ in project.timelines(proj)]
    if len(ids) < 2:
        raise EditError("a project keeps at least one timeline")
    if project.compound_uses(proj).get(tl_id):
        raise EditError("this timeline is used inside another one")
    project.timeline(proj, tl_id)
    i = ids.index(tl_id)
    if proj["active_timeline"] == tl_id:                 # leave it first: proj["tracks"] is its tracks, and
        open_timeline(proj, ids[i - 1 if i else 1])      # linking without it would put them in another
    proj["compounds"].pop(tl_id)


# -- markers (時間線標記) ----------------------------------------------------------------------------
# a marker: {"id", "t_us" (level time), "name", "color" (#rrggbb)}, kept by the level it is on: the
# open timeline (the project's: its timeline entry), a compound's content, a nested timeline
MARKER_COLORS = (("藍", "#4c8dff"), ("紅", "#e5484d"), ("橙", "#f76b15"), ("黃", "#f5d90a"),
                 ("綠", "#30a46c"), ("青", "#12a5a5"), ("紫", "#8e4ec6"), ("粉", "#e93d82"), ("白", "#e6e6e6"))


def _marker_owner(level):
    return project.timeline(level) if "active_timeline" in level else level


def markers_of(level):
    """A level's markers in time order (a timeline view of a compound: its "markers")."""
    return sorted(_marker_owner(level).get("markers") or (), key=lambda m: m["t_us"])


def _marker(level, mid):
    m = next((m for m in _marker_owner(level).get("markers") or () if m["id"] == mid), None)
    if m is None:
        raise EditError(tr("沒有這個標記"))
    return m


def add_marker(level, t_us, name=None, color=None):
    """A marker at level time t_us (named 標記 n, in the colour of the last one added)."""
    ms = _marker_owner(level).setdefault("markers", [])
    t_us = int(max(0, t_us))
    if any(m["t_us"] == t_us for m in ms):
        raise EditError(tr("這裡已經有標記"))
    ids = {m["id"] for m in ms}
    n = len(ms) + 1
    while f"m{n}" in ids:
        n += 1
    m = {"id": f"m{n}", "t_us": t_us, "name": str(name).strip() if name else tr("標記 {n}").format(n=n),
         "color": color or (ms[-1]["color"] if ms else MARKER_COLORS[0][1])}
    ms.append(m)
    return m


def move_marker(level, mid, t_us):
    m = _marker(level, mid)
    t_us = int(max(0, t_us))
    if any(o["t_us"] == t_us and o is not m for o in _marker_owner(level)["markers"]):
        raise EditError(tr("那裡已經有標記"))
    m["t_us"] = t_us
    return m


def rename_marker(level, mid, name):
    m = _marker(level, mid)
    m["name"] = str(name).strip() or m["name"]
    return m


def set_marker_color(level, mid, color):
    m = _marker(level, mid)
    m["color"] = color
    return m


def delete_marker(level, mid):
    """Remove a marker (None: every marker of the level)."""
    owner = _marker_owner(level)
    if mid is None:
        owner.pop("markers", None)
        return
    m = _marker(level, mid)
    owner["markers"].remove(m)


# -- 轉場 (transitions.py) ---------------------------------------------------------------------------
def _junction(level, clip_id):
    """(track, the clip before, clip) of the junction clip_id starts at; EditError when no clip ends there or the two
    cannot be joined."""
    t, b = find(level, clip_id)
    a = transitions.before(t, b)
    if t["kind"] == "audio" or a is None or not transitions.can_join(a) or not transitions.can_join(b):
        raise EditError(tr("轉場要放在同一條軌道上兩個相接的片段之間"))
    if project.locked(t):
        raise EditError(tr("那條軌道已鎖定"))
    return t, a, b


def _applied(level, clip_id):
    t, b = find(level, clip_id)
    if transitions.KEY not in b or transitions.join_of(t, b) is None:
        raise EditError(tr("這個片段前面沒有轉場"))
    return t, b, b[transitions.KEY]


def _fit_transition(t, b):
    """The transition of clip b cut to what its junction has room for; EditError when not even the shortest fits."""
    most = transitions.longest(t, b)
    if most < transitions.MIN_US:
        raise EditError(tr("這個接點放不下轉場"))
    b[transitions.KEY]["duration_us"] = int(min(max(int(b[transitions.KEY]["duration_us"]), transitions.MIN_US), most))


def new_transition(root, name=None, look=None):
    """A new, empty transition (transitions.blank) in the project; returns its compound id. look: {"a" / "b": a picture
    item} its placeholders show while it is edited (transitions.dress)."""
    kid = project.new_compound_id(root)
    root["compounds"][kid] = transitions.dress(transitions.blank(name or tr("轉場"), new_clip_id), look)
    return kid


def restore_slot(comp, which, look=None):
    """召回 A／B: transition compound comp (the open level) gets its placeholder which ("a" / "b") back when it has none left
    (deleted by mistake): a fresh one over the whole transition, on a new track - A under everything, B over everything,
    as a new transition has them. look: the picture it shows while edited (transitions.dress). Returns the layer."""
    if not transitions.is_transition(comp):
        raise EditError(tr("只有在轉場裡才有 A 和 B"))
    if which not in ("a", "b"):
        raise EditError(f"no placeholder {which}")
    if which in transitions.slots(comp):
        raise EditError(tr("轉場裡已經有 {w} 了").format(w=which.upper()))
    layer = transitions._slot(which, new_clip_id())
    layer["duration_us"] = int(comp.get("duration_us") or transitions.UNIT_US)
    if look and look.get(which):
        transitions.show_preview(layer, look[which])
    track = {"id": new_track_id(comp), "kind": "video", "name": which.upper(), "clips": [layer]}
    pictures = [i for i, t in enumerate(comp["tracks"]) if t["kind"] != "audio"]
    if which == "a":
        comp["tracks"].insert(pictures[0] if pictures else 0, track)
    else:
        comp["tracks"].insert(pictures[-1] + 1 if pictures else len(comp["tracks"]), track)
    return layer


def set_transition_fixed(comp, a_us, b_us, on=True):
    """固定長度 in transition compound comp (the open level): from a_us to b_us of its own time made a section that keeps its
    length in every overlap (on), or no longer (off: what of the fixed sections lies in it is freed)."""
    if not transitions.is_transition(comp):
        raise EditError(tr("只有轉場可以設定固定長度"))
    length = max(comp.get("duration_us") or transitions.UNIT_US, 1)
    a, b = sorted((int(a_us), int(b_us)))
    a, b = max(0, a), min(length, b)
    if b - a < 1:
        raise EditError(tr("先用 I／O 標出一段"))
    cut = []
    for x, y in transitions.fixed(comp):                 # (what lies outside a - b is kept as it was)
        if y <= a or x >= b:
            cut.append((x, y))
            continue
        if x < a:
            cut.append((x, a))
        if y > b:
            cut.append((b, y))
    if on:
        cut.append((a, b))
    merged = []
    for x, y in sorted(cut):
        if merged and x <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], y)
        else:
            merged.append([x, y])
    if merged:
        comp[transitions.FIXED] = merged
    else:
        comp.pop(transitions.FIXED, None)
    return comp


def set_slot_preview(level, clip_id, media=None):
    """What placeholder clip_id (a transition's A / B) shows while the transition is edited: a picture or video file
    (media: {kind "image" | "video", path, width, height, duration_us}), or None - its plain colour again. Where the
    transition is used the real clip shows whatever this is."""
    _t, c = find(level, clip_id)
    if c.get(transitions.SLOT) not in ("a", "b"):
        raise EditError(tr("只有轉場的 A 和 B 有預覽用的畫面"))
    if media is not None and media.get("kind") not in ("image", "video"):
        raise EditError(tr("要用圖片或影片"))
    transitions.show_preview(c, media)
    return c


def add_transition(level, clip_id, kid, duration_us=None, align="center", look=None):
    """Put transition kid (a transition compound's id, or "builtin:<key>": transitions.ensure) on the junction clip clip_id
    starts at (the clip before it on its track is the other side), in place of the one there: duration_us long (None: the usual length), as much of it as fits. The values
    of parameters the two transitions share (by id) are kept. Returns the clip."""
    root = _root(level)
    kid = transitions.ensure(root, kid, new_clip_id, look)
    if kid is None:
        raise EditError(tr("找不到這個轉場"))
    if align not in transitions.ALIGNS:
        raise EditError(f"unknown alignment {align}")
    t, _a, b = _junction(level, clip_id)
    old = b.get(transitions.KEY) or {}
    ids = {p["id"] for p in components.params(root["compounds"][kid])}
    b[transitions.KEY] = {"id": kid, "duration_us": int(duration_us or old.get("duration_us") or transitions.DEFAULT_US),
                          "align": align if duration_us or not old else old.get("align", align),
                          "params": {k: v for k, v in (old.get("params") or {}).items() if k in ids},
                          "sound": dict(old.get("sound") or {"fade": "power"}),
                          **({"live": True} if old.get("live") else {})}      # (laid over each other: still so)
    try:
        _fit_transition(t, b)
    except EditError:
        if old:
            b[transitions.KEY] = old
        else:
            del b[transitions.KEY]
        raise
    return b


def overlap_move(level, clip_id, start_us, track_id=None, ref=transitions.BUILTIN + "fade"):
    """Lay clip clip_id over the end of the clip before it (or the start of the clip after it) on track track_id, starting at
    start_us (Shift + drag on the timeline): the part where the two lie on each other becomes a transition (ref, 交叉淡化
    unless said) between them. The clips stay as the transitions' model has them - meeting at a junction: the clip that was
    moved gives up the part that lies on the other (it is still there, as material past its edge), and the transition lies
    on the side of the clip that did not move ("live": both clips run on through it as they are, keyframes and effects too).
    It may cover only one clip, and only that clip's head or tail. Returns the clip."""
    src, c = find(level, clip_id)
    dst = track_by_id(level, track_id) if track_id else src
    if dst["kind"] == "audio" or not transitions.can_join(c):
        raise EditError(tr("轉場要放在同一條軌道上兩個相接的片段之間"))
    s, e = int(start_us), int(start_us) + c["duration_us"]
    under = [k for k in dst["clips"] if k is not c and k["duration_us"] > 0 and k["start_us"] < e and end(k) > s]
    if len(under) != 1 or not transitions.can_join(under[0]):
        raise EditError(tr("只能疊在一個片段的頭或尾上"))
    k = under[0]
    if k["start_us"] < s < end(k) < e:               # over k's tail: c is the incoming clip, its head goes
        d = end(k) - s
        if c["duration_us"] - d < MIN_US:
            raise EditError(tr("只能疊在一個片段的頭或尾上"))
        c["start_us"] = s
        if c.get("speed_curve"):
            project.recut_curve(c, d, c["duration_us"])
        else:
            c["duration_us"] -= d
        if not c.get("speed_curve") and source_length(c) is not None and project.frozen(c) is None:
            c["source_start_us"] = max(0, round(c.get("source_start_us", 0) + d * project.speed(c)))
        shift_keys(c, d)
        at, b, align = end(k), c, "end"
    elif s < k["start_us"] < e < end(k):             # over k's head: c is the outgoing clip, its tail goes
        d = e - k["start_us"]
        if c["duration_us"] - d < MIN_US:
            raise EditError(tr("只能疊在一個片段的頭或尾上"))
        if c.get("speed_curve"):
            project.recut_curve(c, 0, c["duration_us"] - d)
        else:
            c["duration_us"] -= d
        at, b, align = s, k, "start"
    else:
        raise EditError(tr("只能疊在一個片段的頭或尾上"))
    moved = move(level, clip_id, at, dst["id"])
    if moved["start_us"] != at:
        raise EditError(tr("那裡放不下"))
    add_transition(level, b["id"], ref, d, align)
    b[transitions.KEY]["live"] = True
    if b[transitions.KEY]["duration_us"] < d - 1:
        raise EditError(tr("那裡放不下"))
    return c


def remove_transition(level, clip_id):
    """Take the transition off the junction clip clip_id starts at."""
    _t, b = find(level, clip_id)
    if b.pop(transitions.KEY, None) is None:
        raise EditError(tr("這個片段前面沒有轉場"))


def set_transition_duration(level, clip_id, duration_us):
    """The overlap of clip_id's transition made duration_us long: at least the shortest, at most what its two clips and
    the transitions next to it leave room for with its alignment. Returns the length it got."""
    t, b, x = _applied(level, clip_id)
    x["duration_us"] = int(max(duration_us, transitions.MIN_US))
    _fit_transition(t, b)
    return x["duration_us"]


def set_transition_align(level, clip_id, align):
    """Where the overlap of clip_id's transition lies: "center" (half before the junction, half after), "end" (it ends at
    the junction) or "start" (it starts there); it keeps its length where that fits."""
    if align not in transitions.ALIGNS:
        raise EditError(f"unknown alignment {align}")
    t, b, x = _applied(level, clip_id)
    was = x.get("align", "center")
    x["align"] = align
    try:
        _fit_transition(t, b)
    except EditError:
        x["align"] = was
        raise


def set_transition_param(level, clip_id, pid, value):
    """clip_id's transition's own value of parameter pid of its transition (None: back to the transition's own). A plain
    value for the whole overlap: a transition's parameters take no keyframes."""
    _t, _b, x = _applied(level, clip_id)
    p = components.param(_root(level)["compounds"][x["id"]], pid)
    if p is None:
        raise EditError(f"no parameter {pid}")
    if curves.is_animated(value):
        raise EditError(tr("轉場的參數不能打關鍵幀"))
    own = x.setdefault("params", {})
    if value is None:
        own.pop(pid, None)
    else:
        own[pid] = components.clean(p, value)


def set_transition_sound(level, clip_id, fade):
    """How the two clips' sound crosses over clip_id's transition: "power" (equal power), "linear" or "off" (each clip's
    sound ends and starts at the junction, as without a transition)."""
    if fade not in transitions.FADES:
        raise EditError(f"unknown fade {fade}")
    _t, _b, x = _applied(level, clip_id)
    x["sound"] = dict(x.get("sound") or {}, fade=fade)
