"""A project's state kept clip by clip, so that two states share what did not change between them.

The undo history kept the whole project as JSON text for every step, and the preview got a copy of the whole open level for
every edit and every tick of a drag: with 14 000 clips and 3.5 million keyframes that was 65 MB and 0.8 s for each of them (and
an undo history of a few steps took gigabytes). Here a state (State) is one small piece of bytes per clip - what the clip is
as stored (project._tracks_out), written with marshal - and a clip that is as it was has the very same bytes object as in the
state before. So

- a state costs one walk over the project (Store.scan; marshal is several times quicker than JSON and nothing is copied
  twice), and keeps only the clips that changed;
- going back to a state (Store.build) reads only the clips that differ from what the project holds now;
- the renderer's private copy of the project (Store.private) reuses the copies of the clips it made last time.

What is in a state is what project.detached() stores: links to compounds left out (project.link puts them back).
"""
import contextlib
import gc
import json
import marshal

from . import project


@contextlib.contextmanager
def no_gc():
    """While millions of objects are made at once (a project read, a copy of one): Python's collector is not let look for
    cycles among them - it found none, and each look went through all of them (a third of the time of reading a big file)."""
    was = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if was:
            gc.enable()


def keep(collect=False):
    """What is in memory now is long-lived (a project just read, the renderer's copy of one): Python's collector does not
    look through it again (gc.freeze). With millions of keyframes each of its full looks took a quarter of a second, and
    they came at random moments of editing. collect: a full look first, so that what is no longer used does not stay for
    good (done when a project opens: the one before it is gone by then)."""
    if collect:
        gc.unfreeze()
        gc.collect()
    gc.freeze()


_JSON = b"\x00J"              # (no marshal data begins like this)


def blob(obj):
    """obj (what JSON can hold) as bytes. The same bytes mean the same content; the same content nearly always the same bytes
    (never relied on: see same())."""
    try:
        return marshal.dumps(obj, 2)                   # (version 2: no references between objects - they depend on who else holds them)
    except ValueError:                                 # (something marshal does not take - a NumPy number: as JSON took it)
        return _JSON + json.dumps(obj, ensure_ascii=False).encode("utf-8")


def load(b):
    """A fresh object of the bytes blob() made."""
    if b[:2] == _JSON:
        return json.loads(b[2:].decode("utf-8"))
    return marshal.loads(b)


def same(a, b):
    """Whether two blobs hold the same content."""
    return a is b or a == b or load(a) == load(b)


class State:
    """A project as stored, in pieces: .top (everything but the compounds), .comps {compound id: (its own values, ((a track's
    own values, (its clips, ...)), ...))} - each piece a blob."""
    __slots__ = ("top", "comps")

    def __init__(self, top, comps):
        self.top, self.comps = top, comps

    def __eq__(self, other):
        if not isinstance(other, State):
            return NotImplemented
        if other is self:
            return True
        if not same(self.top, other.top) or list(self.comps) != list(other.comps):
            return False
        for kid, (meta, tracks) in self.comps.items():
            meta2, tracks2 = other.comps[kid]
            if not same(meta, meta2) or len(tracks) != len(tracks2):
                return False
            for (tm, clips), (tm2, clips2) in zip(tracks, tracks2):
                if not same(tm, tm2) or len(clips) != len(clips2) or not all(map(same, clips, clips2)):
                    return False
        return True

    def __ne__(self, other):
        eq = self.__eq__(other)
        return eq if eq is NotImplemented else not eq

    __hash__ = None

    def data(self):
        """The project this state is, as project.detached() gives it (all of it read afresh)."""
        out = load(self.top)
        out["compounds"] = {kid: dict(load(meta), tracks=[dict(load(tm), clips=[load(c) for c in clips]) for tm, clips in tracks])
                            for kid, (meta, tracks) in self.comps.items()}
        return out

    def text(self):
        """The state as the JSON text the history once kept (History.rewrite's functions work on it)."""
        return json.dumps(self.data(), ensure_ascii=False)


def same_compounds(a, b, ids, but=()):
    """Whether the compounds ids are in state b as they are in a (but: their own values that are not looked at)."""
    def own(meta):
        return {k: v for k, v in load(meta).items() if k not in but}
    for kid in ids:
        one, two = a.comps.get(kid), b.comps.get(kid)
        if (one is None) != (two is None):
            return False
        if one is not None and (own(one[0]) != own(two[0]) or State(b"", {kid: (b"", one[1])}) != State(b"", {kid: (b"", two[1])})):
            return False
    return True


SHARED, SHALLOW, OWN = 0, 1, 2


def sharing(c):
    """How the renderer's copy of stored clip c can be shared between the copies of the project (Store.private):
    SHARED - nothing writes into it after it is read: the very object;
    SHALLOW - only its own keys are written (its compound: project.link_clip): a new dict of the same values;
    OWN - something is put inside it (a VFX Node's graph, where it is on its path or with its parent: pathfollow.resolve,
    an older form brought up to date): read afresh each time."""
    if c.get("parent") or c.get("viz") or ("tracks" in c and "compound_id" not in c):
        return OWN
    if any(e.get("vfx") or e.get("graph") for e in c.get("effects") or ()):
        return OWN
    if (c.get("transform") or {}).get("path_id") or (c.get("text") or {}).get("on_path") or (c.get("camera") or {}).get("look_at"):
        return OWN
    return SHALLOW if "compound_id" in c or c.get("type") == "group" else SHARED


class Store:
    """Makes the states of one project (see the module's notes). side: the top-level keys that are not part of a state."""

    def __init__(self, side=()):
        self.side = frozenset(side) | {"tracks", "compounds"}
        self.last = {}                 # compound id -> {clip id: blob} and {("track", n): blob}, ("meta",): blob - of the last scan
        self.last_top = None
        self.live = {}                 # id(blob) -> the project's own clip it was made of, at the last scan (build's reuse)
        self.blobs = {}                # id(blob) -> the blob, for those of live
        self.copies = {}               # id(blob) -> (blob, the renderer's copy of it or None, sharing()): private()
        self.fresh = 0                 # how many clips private() has read since it was last set to 0

    # -- the project -> a state -----------------------------------------------------------------------------------------------
    def scan(self, proj, trust=False):
        """The state proj is in now. A piece that is as it was at the scan before is the same bytes object.
        trust: the caller knows that no clip was changed since the last scan - only clips added, taken away or put
        somewhere else, and whatever is not a clip, are looked for (a clip that is the very object scanned last is not
        read again: reading them all is 0.6 s of 23 000 clips)."""
        project._sync(proj)
        return self._scan(proj, proj, trust and bool(self.live))

    def state_of(self, data):
        """The state of a project as stored (State.data(), a file's content)."""
        return self._scan(data, None)

    def _scan(self, data, proj, trust=False):
        top = blob({k: v for k, v in data.items() if k not in self.side})
        if self.last_top is not None and self.last_top == top:
            top = self.last_top
        self.last_top = top
        comps, last, live = {}, {}, {}
        known = {id(own): b for b, own in ((self.blobs[k], own) for k, own in self.live.items())} if trust else {}
        blobs = {}
        for kid, comp in (data.get("compounds") or {}).items():
            old = self.last.get(kid) or {}
            mine = last[kid] = {}

            def kept(key, b):
                o = old.get(key)
                if o is not None and o == b:
                    b = o
                mine[key] = b
                return b
            tracks = []
            real = comp["tracks"]
            if trust:
                for n, t in enumerate(real):
                    clips = []
                    for own in t["clips"]:
                        b = known.get(id(own))
                        if b is None:
                            c = project._tracks_out([{"clips": [own]}], proj)[0]["clips"][0]
                            b = kept(c.get("id"), blob(c))
                        else:
                            mine[own.get("id")] = b
                        live[id(b)] = own
                        blobs[id(b)] = b
                        clips.append(b)
                    tracks.append((kept(("track", n), blob({k: v for k, v in t.items() if k != "clips"})), tuple(clips)))
            else:
                for n, t in enumerate(project._tracks_out(real, proj)):
                    clips = []
                    for c, own in zip(t["clips"], real[n]["clips"]):
                        b = kept(c.get("id"), blob(c))
                        live[id(b)] = own
                        blobs[id(b)] = b
                        clips.append(b)
                    tracks.append((kept(("track", n), blob({k: v for k, v in t.items() if k != "clips"})), tuple(clips)))
            comps[kid] = (kept(("meta",), blob({k: v for k, v in comp.items() if k != "tracks"})), tuple(tracks))
        self.last, self.live = last, (live if proj is not None else {})
        self.blobs = blobs if proj is not None else {}
        return State(top, comps)

    # -- a state -> the project -----------------------------------------------------------------------------------------------
    def build(self, state, reuse=False):
        """The project of state, as project.detached() gave it (project.link is still to be called on it). reuse: the project
        scanned last has not changed since that scan - its own clips are taken where they are what the state has (they are
        linked: project.link points them at the new compounds)."""
        live = dict(self.live) if reuse else {}
        with no_gc():
            out = load(state.top)
            comps = out["compounds"] = {}
            for kid, (meta, tracks) in state.comps.items():
                comp = comps[kid] = load(meta)
                comp["tracks"] = made = []
                for tm, clips in tracks:
                    t = load(tm)
                    t["clips"] = [live.pop(id(b), None) or load(b) for b in clips]       # (popped: an object is in one place only)
                    made.append(t)
        return out

    # -- a state -> the renderer's copy ---------------------------------------------------------------------------------------
    def private(self, state, own=()):
        """A copy of state's project for another thread to read (as build() gives it: not linked yet). A clip that nothing writes
        into after this (own: the ids of the clips the caller will change) is the same object as in the copy
        made before (see sharing()), as long as the clip did not change: such a copy must be read, never written."""
        with no_gc():
            return self._private(state, set(own))

    def _private(self, state, own):
        before, now = self.copies, {}
        out = load(state.top)
        comps = out["compounds"] = {}
        for kid, (meta, tracks) in state.comps.items():
            comp = comps[kid] = load(meta)
            comp["tracks"] = made = []
            for tm, clips in tracks:
                t = load(tm)
                t["clips"] = row = []
                for b in clips:
                    got = now.get(id(b)) or before.get(id(b))
                    if got is None:
                        c = load(b)
                        how = sharing(c)
                        got = (b, None if how == OWN else c, how)
                        self.fresh += 1
                        if how == OWN:                   # (the caller's own, to write into)
                            now[id(b)] = got
                            row.append(c)
                            continue
                    now[id(b)] = got
                    c = got[1]
                    if c is None or c.get("id") in own:
                        row.append(load(b))
                    else:
                        row.append(dict(c) if got[2] == SHALLOW else c)
                made.append(t)
        self.copies = now                              # (what this state does not have is let go)
        return out

    def check_copies(self):
        """The shared copies that are no longer what their bytes say (something wrote into one): [clip id]. For tests."""
        return [c.get("id") for b, c, _how in self.copies.values() if c is not None and blob(c) != b and load(b) != c]
