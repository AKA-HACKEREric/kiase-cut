"""The values being changed right now: dragged, scrubbed, wheeled or typed, and not an edit of the project yet.

Everything that shows the project while one is on - the renderer's view, the canvas handles, every panel - shows
the project with these put over it (Holds), so no source writes an older value back over another's. ui/livesync.py
says when they start and end, and records them while playing.

A value's name is (clip id, group, key), the groups as edit.set_param's - and "expr", whose key is a number's prop and whose
value is what it follows (propexpr.py); a global parameter's is (RACK, its id, "value"), its LFO's (RACK, its id, "lfo")."""
import copy

from . import curves, edit, project

RACK = ""                          # the clip id of a global parameter's value

_FIELD = {"fx": "effects", "fxon": "effects", "sfxon": "sound_effects", "fxmix": "effects", "fxmask": "effects", "fxsrc": "effects", "fxnode": "effects", "sfx": "sound_effects",
          "place": "places", "tvar": "text"}


class Held:
    __slots__ = ("value", "source", "whole")

    def __init__(self, value, source, whole):
        self.value, self.source, self.whole = value, source, whole


def with_value(p, t, value):
    """Parameter p (a plain value or keys) showing `value` at time t: with keys, the key there holds it (a new one
    when none is there), as the edit will make it."""
    if not curves.is_animated(p):
        return copy.deepcopy(value)
    keys = copy.deepcopy(p["keys"])
    i = edit.key_at(p, t)
    if i is None:
        keys.append([int(t), copy.deepcopy(value), 0.0, 0.0, 0.0, 0.0])
        keys.sort(key=lambda k: k[0])
    else:
        keys[i][1] = copy.deepcopy(value)
    return {"keys": keys}


def _holder(c, group):
    if group == "expr":                                # (a dict of its own: the copy may share the clip's)
        c["expr"] = dict(c.get("expr") or {})
        return c["expr"]
    try:
        return edit.holder(c, group)
    except (edit.EditError, KeyError, TypeError):     # (the effect, mask or parameter is gone)
        return None


def _put(c, group, key, h, t, canvas, value):
    """What a held value is stored as in clip copy c (project.own_pivot, which may change the copy over)."""
    if group != "transform" or canvas is None or h.whole:         # (whole parameters are in the stored units already)
        return value
    if c.get("transform") is not None:
        c["transform"] = dict(c["transform"])
    return project.own_pivot(c, key, value, t, *canvas)


def add_dups(view, moves):
    """Draw copies of clips ({clip id: {x, y}}) in view, a copy of one's own, moved and on top of everything (Holds.dups)."""
    copies = []
    for c in project.walk_clips(view["tracks"]):
        if c["id"] in moves:
            copies.append(dict(c, id=c["id"] + "~copy", transform=dict(c.get("transform") or {}, **moves[c["id"]])))
    audio_at = next((i for i, t in enumerate(view["tracks"]) if t["kind"] == "audio"), len(view["tracks"]))
    view["tracks"].insert(audio_at, {"id": "~copies", "kind": "video", "name": "", "clips": copies})


class Holds:
    def __init__(self):
        self.canvas = None         # (W, H) of the level the values are of
        self.values = {}           # name -> Held, in the order they were taken
        self.dups = {}             # {clip id: {x, y}}: copies being Alt-dragged on the canvas (drawn, no values yet)

    def __bool__(self):
        return bool(self.values or self.dups)

    def set(self, name, value, source, whole=False):
        """`whole`: the value is the whole parameter (keys and all), not what it is at one time."""
        self.values[name] = Held(copy.deepcopy(value), source, whole)

    def get(self, name):
        return self.values.get(name)

    def release(self, names):
        return [n for n in names if self.values.pop(n, None) is not None]

    def release_source(self, source, but=()):
        """but: the ids of clips whose values stay held."""
        return self.release([n for n, h in self.values.items() if h.source == source and n[0] not in but])

    def clear(self):
        self.values.clear()
        self.dups.clear()

    def by_clip(self):
        out = {}
        for (cid, group, key), h in self.values.items():
            if cid != RACK:
                out.setdefault(cid, []).append((group, key, h))
        return out

    # -- the renderer's own copy of the project -------------------------------------------------
    def apply(self, view):
        """Put the values over `view` (a private copy, changed in place): each one plain, so the frames drawn
        ahead of the playhead show it too. Before the followers of paths are placed."""
        mine = self.by_clip()
        if mine:
            for c in project.walk_clips(view["tracks"]):
                for group, key, h in mine.get(c["id"], ()):
                    value = _put(c, group, key, h, 0, self.canvas, copy.deepcopy(h.value))
                    holder = _holder(c, group)
                    if holder is not None:
                        holder[key] = value
        view_ = self._rack(view, lambda p, value: copy.deepcopy(value))
        if view_ is not None:
            view["rack"] = view_

    def _rack(self, root, value_of):
        """root's global parameters with what is held of them; None when nothing is. value_of(p, value held): what p's
        value is stored as. (One that hears a sound swings with the LFO being made for it instead, as the edit will have it.)"""
        held = {}
        for (cid, rid, key), h in self.values.items():
            if cid == RACK:
                held.setdefault(rid, {})[key] = h.value
        if not held:
            return None
        out = []
        for p in root.get("rack") or []:
            mine = held.get(p["id"]) or {}
            if "value" in mine:
                p = dict(p, value=value_of(p, mine["value"]))
            if "lfo" in mine:
                p = dict({k: v for k, v in p.items() if k != "sound"}, lfo=copy.deepcopy(mine["lfo"]))
            out.append(p)
        return out

    # -- what the panels and the canvas see ------------------------------------------------------
    def clip(self, c, t, but=()):
        """Clip c as it shows with the values over it (a copy only where one is), at its own time t; keyframed
        values stay keyframed, with a key at t. c itself when none is of it. but: keys of its transform left as the project has them."""
        if c is None:
            return None
        mine = [(g, k, h) for (cid, g, k), h in self.values.items() if cid == c["id"] and not (g == "transform" and k in but)]
        if not mine:
            return c
        out, copied = dict(c), set()
        for group, key, h in mine:
            field = None if group == "clip" else _FIELD.get(group.split(":", 1)[0], group)
            if field is not None and field not in copied:
                copied.add(field)
                if out.get(field) is not None:
                    out[field] = copy.deepcopy(out[field])
            value = _put(out, group, key, h, t, self.canvas, h.value)
            holder = _holder(out, group)
            if holder is None:
                continue
            holder[key] = copy.deepcopy(value) if h.whole else with_value(holder.get(key), t, value)
        return out

    def tracks(self, tracks, time_of):
        """`tracks` showing the values (new lists and clips only along the way to them); time_of(clip id)."""
        mine = {cid for cid, _g, _k in self.values if cid != RACK}
        if not mine:
            return tracks

        def walk(tracks):
            out, changed = [], False
            for tr in tracks:
                clips, touched = [], False
                for c in tr["clips"]:
                    new = c
                    if project.is_group(c):
                        inner = walk(c["tracks"])
                        if inner is not c["tracks"]:
                            new = dict(c, tracks=inner)
                    if c["id"] in mine:
                        new = self.clip(new, time_of(c["id"]))
                    touched = touched or new is not c
                    clips.append(new)
                changed = changed or touched
                out.append(dict(tr, clips=clips) if touched else tr)
            return out if changed else tracks

        return walk(tracks)

    def rack_root(self, root, t_us):
        """The project (or a view of it) with the global parameters' held values, at timeline time t_us."""
        ps = self._rack(root, lambda p, value: with_value(p.get("value", 0.0), t_us, value))
        return root if ps is None else dict(root, rack=ps)
