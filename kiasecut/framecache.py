"""RAM preview (RAM 預覽快取): the frames the preview has drawn, kept in memory, so playing over them again is
drawn at once - as After Effects' RAM preview - and, while the playhead rests, the frames after it are drawn
ahead of time (ui/player.py). A frame drawn while playing in well under its time on screen is not kept (drawing it again
is as quick): played through, a plain long video filled all of it in seconds.

The frames are kept as pictures (RGBA8888) at the size the preview draws them; a frame asked for at another
size (the preview resized, another quality, the margin round the canvas) is drawn again. The memory they take is
held under a limit (a share of the system's memory, 設定), the least recently used going first, and less when the
system runs short.

What an edit changes: every new project state (set_view) is compared with the last one, clip by clip. Each clip
of the open level has a signature - the clip as it is (pickled), with the compounds it names, what its track says
about the picture, and for an 空物體 whether it is selected, for the clip the 遮罩 tab previews that preview; an
Audio Visualizer's also has the sound's, and a clip with a node that hears a sound which measurement is out - and
only the frames from the start to the end of the clips that were added, removed or changed are dropped (and of
those on tracks put in another order). A transition (轉場) is an entry of its own over its overlap, made of what it is and
of its two clips' signatures. Anything else that draws every frame (the size, the frame rate, the camera,
the first or last 相機 object, the parameter rack, the filters' files) drops them all.
The project itself is the view of its top level, so what it only stores (NOT_DRAWN: the time spent, the saved view,
the media library) is left out: the time spent is written every few seconds.

Still stretches (stillspans.py): where nothing on the level changes with time every frame is the same picture, so one
frame kept there stands for the whole stretch - it is green at once, and drawing ahead passes over it. When the frame
that stands for one is dropped by an edit next to it, it is moved to a frame of the stretch the edit left alone.
"""
import bisect
import collections
import difflib
import hashlib
import io
import json
import os
import pickle
import re

US = 1_000_000
PAD = 1                                   # frames dropped round a changed clip's own
GLOBAL_SKIP = ("tracks", "compounds", "markers", "guides", "selected", "thumbs", "duration_us")
# kept in the project, never read to draw a frame. (vfx_nodes: every effect that uses one holds its graph itself.
# open_component: the open level's own dict, for the timeline. meter_channels: how the sound is mixed for the meters.)
# (shared_copy: the view is a copy made by History.private_copy - a clip of it is never written into: see _clip)
NOT_DRAWN = ("library", "info", "view", "compound_folders", "vfx_nodes", "open_component", "meter_channels", "typing", "sound_probe",
             "shared_copy", "laying", "unwritten")
SOUND_KEYS = ("master_gain", "buses", "master")      # heard only: what an Audio Visualizer shows has them
PER_CLIP = ("matte_preview", "meter_generation")     # part of the signatures of the clips they show on
TRACK_UI = ("clips", "name", "locked", "color", "transitions")      # (transitions: derived from the clips - transitions.py)
TRACK_SOUND = ("muted", "solo", "gain")
# the node types that read a measured sound (nodegraph.hears), as they are in a pickled clip
HEARING = (b"soundlevel", b"soundsrc", b"waveform", b"spectrum")       # (soundsrc: straight into a number)
FREE_CHECK = 30                           # frames kept between two looks at the system's free memory
TRIM = 2                                  # frames let go with each one kept while what is kept is being halved


def _digest(data):
    return hashlib.blake2b(data, digest_size=16).digest()


def _blob(obj):
    """The bytes of obj for a signature: the same for the same content, whichever of its strings and dicts are one
    object (no memo: an undo makes new ones)."""
    out = io.BytesIO()
    pickler = pickle.Pickler(out, pickle.HIGHEST_PROTOCOL)
    pickler.fast = True
    try:
        pickler.dump(obj)
    except (ValueError, RecursionError):              # (something that holds itself)
        return pickle.dumps(obj, pickle.HIGHEST_PROTOCOL)
    return out.getvalue()


def _canon(obj):
    """_blob() that does not mind the order of a dict's keys either (an undo puts the project's in another)."""
    try:
        return json.dumps(obj, sort_keys=True, default=repr).encode()
    except (TypeError, ValueError):
        return _blob(obj)


LINKS = ("compound", "tracks", "matte", "variant_comps")     # what project.link_clip puts into a clip that shows a compound
_KEYS = [()]
_SEEN = {}                                # what was worked out for a clip, by what it is made of: see _clip()
_CHECK = bool(os.environ.get("KIASECUT_CHECK_SHARED"))       # (tests: a clip found again by its objects is worked out again and compared)


class _Clip:
    """A clip as signatures() reads it: .digest of all it holds (its compound's content left out), .hay - every string and
    dict key in it, between zero bytes (what it names is looked for there, not in megabytes of keyframes) - and, for the
    compound ids last asked about (.keys): .names (those it mentions), .viz, .hears, .empty."""
    __slots__ = ("held", "digest", "hay", "keys", "names", "viz", "hears", "empty", "paths")


def _plain(keys):
    """Whether keyframes hold numbers only (looked at: the first, the middle and the last): nothing to read in them."""
    def number(v):
        return type(v) in (int, float, bool) or (type(v) in (list, tuple) and all(type(x) in (int, float, bool) for x in v))
    try:
        return all(type(r) in (list, tuple) and all(number(v) for v in r) for r in (keys[0], keys[len(keys) // 2], keys[-1]))
    except (IndexError, TypeError):
        return False


def _hay(obj):
    """Every string and dict key of obj, each between zero bytes (keyframes of numbers are not gone through)."""
    out, stack = set(), [obj]
    while stack:
        o = stack.pop()
        if isinstance(o, str):
            out.add(o)
        elif isinstance(o, dict):
            for k, v in o.items():
                out.add(k if isinstance(k, str) else str(k))
                if k == "keys" and isinstance(v, list) and v and _plain(v):
                    continue
                if not isinstance(v, (int, float, type(None))):
                    stack.append(v)
        elif isinstance(o, (list, tuple)):
            stack.extend(v for v in o if not isinstance(v, (int, float, type(None))))
    return b"\0" + b"\0".join(w.encode("utf-8", "surrogatepass") for w in out) + b"\0"


def _clip(c, now, without=(), again=True):
    """The _Clip of clip c (now: where the ones used by this call are kept). A clip made of the very objects it was made of
    the last time is not read again (again; only for a view marked shared_copy): the renderer's copy of a clip that did not
    change is the same object from one view to the next (clipstore.Store.private), and reading every clip - megabytes of
    keyframes - for every view took a second."""
    linked = "compound_id" in c
    items = [(k, v) for k, v in c.items() if not (linked and k in LINKS) and k not in without]
    ident = tuple([x for k, v in items for x in (k, id(v))])
    got = now.get(ident) if again else None
    if got is None:
        got = _SEEN.get(ident) if again else None     # (again False: a project that is edited in place - the same objects, other content)
        if got is None or _CHECK:
            was = got
            got = _Clip()
            own = dict(items)
            got.held = [v for _k, v in items]         # (kept: an id is not given to another object meanwhile)
            got.digest = _digest(_blob(own))
            got.hay = _hay(own)
            got.keys = got.paths = None               # (paths: the files it names, framestore)
            if was is not None and (was.digest != got.digest or was.hay != got.hay):
                raise AssertionError(f"a shared copy of clip {c.get('id')} was written into")
        now[ident] = got
    return got


_IDS = [None, (), {}]                     # the compounds' ids last asked about (signatures' keys), each with its bytes; {hay: its names}


def _names(hay, compounds, keys=None):
    """The compounds whose ids a hay mentions (k1 is not mentioned by k12). keys: signatures' tuple of the ids - what was
    found for a hay is kept while it is the same."""
    if keys is None or _IDS[0] is not keys:
        ids = [(k, k.encode("utf-8", "surrogatepass")) for k in compounds if isinstance(k, str)]
        if keys is None:
            return [k for k, kb in ids if kb in hay and re.search(re.escape(kb) + rb"(?![0-9])", hay)]
        _IDS[:] = [keys, ids, {}]
    got = _IDS[2].get(hay)
    if got is None:
        if len(_IDS[2]) > 50000:
            _IDS[2].clear()
        got = _IDS[2][hay] = [k for k, kb in _IDS[1] if kb in hay and re.search(re.escape(kb) + rb"(?![0-9])", hay)]
    return got


def _facts(e, c, compounds, keys):
    """(the compounds clip c names, holds "viz", hears a sound, holds "empty"), kept on its _Clip e while the project has the
    same compounds."""
    if e.keys is not keys:
        e.names = _names(e.hay, compounds, keys)
        e.viz, e.hears, e.empty = b"viz" in e.hay, any(w in e.hay for w in HEARING), b"empty" in e.hay
    e.keys = keys
    extra = c.get("variant_comps")                    # (a variant's siblings can be shown in its place)
    return (e.names + [k for k in extra if k not in e.names] if extra else e.names), e.viz, e.hears, e.empty


def _has(hay, s):
    """Whether s is one of the strings of a hay."""
    return b"\0" + str(s).encode("utf-8", "surrogatepass") + b"\0" in hay


def signatures(view, generation=0):
    """(signature of what every frame depends on, {clip id: (first frame, end frame, signature)}, the ids of the
    picture tracks in order, {clip id: its track's id}) of a view."""
    global _SEEN
    fps = float(view.get("fps") or 30.0)
    compounds = view.get("compounds") or {}
    keys = tuple(compounds)
    if keys == _KEYS[0]:
        keys = _KEYS[0]                               # (the same object while the compounds are the same: _facts)
    else:
        _KEYS[0] = keys
    preview = view.get("matte_preview")
    shown = preview.get("clip") if preview else None
    selected = [str(s) for s in view.get("selected") or ()]
    picked = [s.encode("utf-8", "surrogatepass") for s in selected]
    comp_sigs, comp_facts = {}, {}
    now = {}
    again = bool(view.get("shared_copy"))

    def comp_sig(cid, seen=()):
        """(signature, (holds "viz", hears a sound, holds the clip the 遮罩 tab previews, holds "empty", the selected ids
        mentioned in it)) of compound cid and those it names."""
        if cid in comp_sigs:
            return comp_sigs[cid], comp_facts[cid]
        comp = compounds[cid]
        own = {k: v for k, v in comp.items() if k != "tracks"}
        hay = _hay(own)
        parts = [_canon(own)]
        named = set(_names(hay, compounds, keys))
        viz, hears, empty = b"viz" in hay, any(w in hay for w in HEARING), b"empty" in hay
        holds = shown is not None and _has(hay, shown)
        found = {s for s in picked if s in hay}
        for t in comp.get("tracks") or ():
            about = {k: v for k, v in t.items() if k != "clips"}
            hay = _hay(about)
            parts.append(_canon(about))
            named.update(_names(hay, compounds, keys))
            viz, hears, empty = viz or b"viz" in hay, hears or any(w in hay for w in HEARING), empty or b"empty" in hay
            holds = holds or (shown is not None and _has(hay, shown))
            found.update(s for s in picked if s in hay)
            for c in t.get("clips") or ():
                e = _clip(c, now, (), again)
                parts.append(e.digest)
                names, v, h, m = _facts(e, c, compounds, keys)
                named.update(names)
                viz, hears, empty = viz or v, hears or h, empty or m
                holds = holds or (shown is not None and _has(e.hay, shown))
                if picked:
                    found.update(s for s in picked if s in e.hay)
            parts.append(b"|")
        d = _digest(b"".join(parts))
        inner = [comp_sig(k, seen + (cid,)) for k in compounds if k in named and k != cid and k not in seen]
        for _s, (v, h, o, m, f) in inner:
            viz, hears, holds, empty = viz or v, hears or h, holds or o, empty or m
            found = found | f
        sig = comp_sigs[cid] = _digest(b"".join([d] + [i[0] for i in inner]))
        comp_facts[cid] = (viz, hears, holds, empty, found)
        return sig, comp_facts[cid]

    tracks = view.get("tracks") or []
    heard = [t for t in tracks if t.get("kind") == "audio"]
    flags = [(t.get("id"), {k: t[k] for k in TRACK_SOUND if k in t}) for t in tracks if t.get("kind") != "audio"]
    sounds = [_canon({k: v for k, v in t.items() if k != "clips"}) for t in heard]
    for t in heard:
        for c in t.get("clips") or ():
            e = _clip(c, now, (), again)
            sounds.append(e.digest + b"".join(comp_sig(k)[0] for k in _facts(e, c, compounds, keys)[0]))
    audio = _digest(b"".join(sounds) + _canon((flags, {k: view.get(k) for k in SOUND_KEYS})))
    rest = {k: v for k, v in view.items() if k not in GLOBAL_SKIP + NOT_DRAWN + SOUND_KEYS + PER_CLIP}
    metered = view.get("meter_generation")
    # a global parameter that follows a sound can be read by anything (an expression, a link, a mapping): all of it
    rack_hears = any(isinstance(p, dict) and p.get("sound") for p in view.get("rack") or ())
    try:
        from . import camera
        scene = camera.has_clips(tracks)              # (a 相機 object anywhere makes the whole level a scene)
    except Exception:
        scene = None
    whole = _digest(_canon((rest, scene, metered if rack_hears else None, generation)))
    clips, order, on_track = {}, [], {}
    for tr in tracks:
        if tr.get("kind") == "audio":                 # (heard, not seen: what a visualizer shows of it is in its own signature)
            continue
        order.append(tr.get("id"))
        about = _canon({k: v for k, v in tr.items() if k not in TRACK_UI + TRACK_SOUND})
        joined = _joins(tr) if "transitions" in tr else ()
        for c in tr.get("clips") or []:
            e = _clip(c, now, ("transition",) if joined and "transition" in c else (), again)
            names, viz, hears, empty = _facts(e, c, compounds, keys)
            holds = shown is not None and _has(e.hay, shown)
            named = [comp_sig(k) for k in names]
            found = {s for s in picked if s in e.hay}
            for _s, (v, h, o, m, f) in named:
                viz, hears, holds, empty = viz or v, hears or h, holds or o, empty or m
                found = found | f
            parts = [e.digest, about] + [n[0] for n in named]
            if empty:                                 # (an 空物體 shows while it is selected)
                parts += [s for s in picked if s in found]
            if holds:
                parts.append(_canon(preview))
            if viz:
                parts.append(audio)
            if metered and hears:
                parts.append(str(metered).encode())
            lo = round(c.get("start_us", 0) * fps / US)
            hi = round((c.get("start_us", 0) + c.get("duration_us", 0)) * fps / US)
            key = c.get("id") or id(c)
            clips[key] = (lo, hi, _digest(b"".join(parts)))
            on_track[key] = tr.get("id")
        for j in joined:
            # 轉場: an overlap is an entry of its own, over its own frames - what the transition is and has (kept out of its
            # clip's signature above, so changing it drops the overlap and not the clip) with what its two clips are
            blob = _blob(j.tr)
            names = _names(_hay(j.tr), compounds, keys)
            parts = [_digest(blob)] + [clips[c.get("id") or id(c)][2] for c in (j.a, j.b)] + [comp_sig(k)[0] for k in names]
            key = ("transition", j.b.get("id") or id(j.b))
            clips[key] = (round(j.lo * fps / US), round(j.hi * fps / US), _digest(b"".join(parts)))
            on_track[key] = tr.get("id")
    if again:
        _SEEN = now                                   # (what this view does not have is let go)
    return whole, clips, order, on_track


def _joins(track):
    """The transitions (transitions.py) of a track that hold."""
    from . import transitions
    return transitions.joins(track)


def _reordered(before, after):
    """The tracks that changed places between two orders: all but a longest run of them that kept theirs."""
    both = set(before) & set(after)
    a, b = [t for t in before if t in both], [t for t in after if t in both]
    if a == b:
        return set()
    kept = set()
    for m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        kept.update(a[m.a:m.a + m.size])
    return both - kept


class FrameCache:
    """Frames by position (the player's frames, view["fps"]): (geometry, QImage); see the module's text."""

    def __init__(self, limit=0):
        self.limit = limit                    # bytes; 0: nothing is kept
        self.frames = collections.OrderedDict()     # pos -> (geometry, picture, bytes), least recently used first
        self.bytes = 0
        self.whole = None
        self.generation = 0                   # (of the effects' files, as set_view was told)
        self.clips = {}
        self.order, self.on_track = [], {}
        self.changed = True                   # what is kept changed since the last look (the timeline's bar)
        self.puts = 0
        self.trim_to = None                   # short of memory: the bytes what is kept is being brought down to
        self.still = []                       # [(first, end)] frames of the view's still stretches (stillspans.py)
        self._still_lo = []
        self._reps = {}                       # still stretch -> the frame kept that stands for it
        self._misses = {}                     # (stretch, geometry) -> self.puts when it was looked for in vain

    def set_limit(self, limit):
        self.limit = max(0, int(limit))
        self._shrink(self.limit)

    def clear(self):
        if self.frames:
            self.changed = True
        self.frames.clear()
        self.bytes = 0
        self.trim_to = None

    def set_view(self, view, generation=0):
        """Drop what a new project state changes (see the module's text)."""
        whole, clips, order, on_track = signatures(view)
        if whole != self.whole or generation != self.generation:
            self.clear()
        else:
            moved = _reordered(self.order, order)
            spans = []
            for cid in set(clips) | set(self.clips):
                a, b = self.clips.get(cid), clips.get(cid)
                if a != b or self.on_track.get(cid) in moved or on_track.get(cid) in moved:
                    spans += [s[:2] for s in (a, b) if s is not None]
            self._drop_spans([(lo - PAD, hi + PAD) for lo, hi in spans])
        self.whole, self.clips, self.order, self.on_track = whole, clips, order, on_track
        self.generation = generation
        try:
            from . import render, stillspans
            still = stillspans.frame_spans(view, render.frame_count(view))
        except Exception:                     # (a project it cannot read: every frame is drawn)
            still = []
        self.set_still(still)

    def _drop_spans(self, dirty):
        """Forget the frames in the spans [(lo, hi)] an edit changed. A frame that stood for a still stretch (the old
        view's) reaching out of them is moved out first: the rest of the stretch is the picture it was."""
        if not dirty:
            return
        merged = []
        for lo, hi in sorted(dirty):
            if merged and lo <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], hi)
            else:
                merged.append([lo, hi])
        starts = [lo for lo, _hi in merged]

        def inside(pos):
            i = bisect.bisect_right(starts, pos) - 1
            return i >= 0 and pos < merged[i][1]

        def clean(first, end):
            """A frame of [first, end) that no edit touched, or None."""
            p = first
            while p < end:
                i = bisect.bisect_right(starts, p) - 1
                if i < 0 or p >= merged[i][1]:
                    return p
                p = merged[i][1]
            return None

        for pos in [p for p in self.frames if inside(p)]:
            span = self._span(pos)
            to = clean(*span) if span else None
            kept = self.frames.pop(pos)
            if to is not None and to not in self.frames:
                self.frames[to] = kept
            else:
                self.bytes -= kept[2]
            self.changed = True

    def set_still(self, spans):
        """The frames [(first, end)] that are each one picture (see the module's text)."""
        self.still = sorted(spans)
        self._still_lo = [a for a, _b in self.still]
        self._reps, self._misses = {}, {}
        self.changed = True

    def _span(self, pos):
        i = bisect.bisect_right(self._still_lo, pos) - 1
        return self.still[i] if i >= 0 and pos < self.still[i][1] else None

    def _rep(self, span, geometry):
        """The frame kept in still stretch span at this geometry, or None."""
        p = self._reps.get(span)
        hit = self.frames.get(p) if p is not None else None
        if hit is not None and hit[0] == geometry:
            return p
        if self._misses.get((span, geometry)) == self.puts:     # (nothing kept since it was looked for: none still)
            return None
        p = next((q for q, (g, _i, _n) in self.frames.items() if span[0] <= q < span[1] and g == geometry), None)
        if p is not None:
            self._reps[span] = p
        else:
            self._misses[(span, geometry)] = self.puts
        return p

    def _kept(self, pos, geometry):
        """The frame kept for pos: itself, or the one standing for its still stretch."""
        hit = self.frames.get(pos)
        if hit is not None and hit[0] == geometry:
            return pos
        span = self._span(pos)
        return self._rep(span, geometry) if span else None

    def drop(self, lo, hi):
        """Forget frames lo .. hi - 1."""
        for pos in [p for p in self.frames if lo <= p < hi]:
            self.bytes -= self.frames.pop(pos)[2]
            self.changed = True

    def forget(self, pos):
        """Forget frame pos's picture: with it, in a still stretch, the frame that stands for the stretch."""
        span = self._span(pos)
        self.drop(*(span if span else (pos, pos + 1)))
        self._reps.pop(span, None)

    def get(self, pos, geometry):
        p = self._kept(pos, geometry)
        if p is None:
            return None
        self.frames.move_to_end(p)
        return self.frames[p][1]

    def has(self, pos, geometry):
        return self._kept(pos, geometry) is not None

    def room_for(self, nbytes):
        """Whether a frame of nbytes fits without dropping any kept one (drawing ahead stops there)."""
        return self.bytes + nbytes <= self.limit

    def put(self, pos, geometry, img, low_memory=None):
        """Keep picture img as frame pos (the least recently used go to make room). low_memory(): whether the
        system is short of memory (asked every FREE_CHECK frames): then half of what is kept goes, TRIM frames with
        each one kept (all at once, giving back some hundred 1080p pictures held playing up for 0.1 - 0.2 s)."""
        nbytes = img.sizeInBytes()
        if nbytes > self.limit:
            return
        span = self._span(pos)
        if span is not None:
            rep = self._rep(span, geometry)
            if rep is not None and rep != pos:      # (its stretch has its picture already)
                self.frames.move_to_end(rep)
                return
            self._reps[span] = pos
        old = self.frames.pop(pos, None)
        if old is not None:
            self.bytes -= old[2]
        self._shrink(self.limit - nbytes)
        self.frames[pos] = (geometry, img, nbytes)
        self.bytes += nbytes
        self.changed = True
        self.puts += 1
        if low_memory is not None and self.puts % FREE_CHECK == 0:
            self.trim_to = self.bytes // 2 if low_memory() else None
        if self.trim_to is not None:
            for _ in range(TRIM):
                if self.bytes <= self.trim_to or len(self.frames) <= 1:
                    self.trim_to = None
                    break
                self.bytes -= self.frames.popitem(last=False)[1][2]

    def _shrink(self, to):
        while self.frames and self.bytes > to:
            self.bytes -= self.frames.popitem(last=False)[1][2]
            self.changed = True

    def positions(self, geometry):
        """The positions of the frames kept at this geometry: every frame of a still stretch one of them stands for."""
        out, stood = [], {}
        for p, (g, _i, _n) in self.frames.items():
            if g == geometry:
                out.append(p)
                span = self._span(p)
                if span is not None:
                    stood.setdefault(span, p)
        for span, p in stood.items():                # (one look at each kept frame, not one per stretch: this is
            self._reps.setdefault(span, p)           # sent while drawing ahead, under the interpreter's lock)
            out += range(span[0], span[1])
        return out


def runs(positions, step=1):
    """[(first, end)] of the positions as runs: positions up to step apart (a timeline finer than the playing rate
    keeps every step-th frame) are one run, which ends step after its last."""
    out = []
    for p in sorted(positions):
        if out and p <= out[-1][1]:
            out[-1][1] = p + step
        else:
            out.append([p, p + step])
    return [tuple(r) for r in out]
