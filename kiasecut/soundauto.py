"""自動化線: the numbers and switches of a level's sound that a lane on the timeline shows and edits (ui/autolanes.py).

A lane is (kind, id, what): whose sound, as soundedit's targets ("track" / "bus" / "clip" and its id; "master", ""), and
  "gain"                    推桿 (linear, 0: silent); the master's is 主音量 (soundfx.master_gain)
  "pan", "muted"            聲像 (-1 ... 1), 靜音
  "send:<channel id>"       the line to another channel, dB
  "on:<effect id>"          an effect's 啟用
  "fx:<effect id>[/<node id>]:<parameter>"
What it holds is a plain value or keyframes (curves.py), in the clip's time for a clip's effects, else in the level's.

Every edit is fn(root, level, lane, ...): the output's volume is the project's while it has no keyframes, the rest is the
level's (the project itself, or an open compound).
"""
import copy
import math

import numpy as np

from . import curves, edit, soundedit, soundfx, soundmeter, soundnodes
from .i18n import N_, tr

MASTER_LANE = ("master", "", "gain")         # 主音量
FADER_DB = soundfx.FADER_DB
TAPER = 0.35                                # its lane's height is (gain / the most) ** this: most of it for the loud end, silence its foot
RECORD_ERROR = 0.01                         # a recorded move is kept as the points that stay this near it (of the lane's height)


class Spec:
    """How a lane's values are shown: scale "db" (a linear gain drawn in dB), "log", "lin" or "switch"."""

    def __init__(self, label, lo, hi, default, scale="lin", unit="", owner=""):
        self.label, self.lo, self.hi, self.default, self.scale, self.unit = label, lo, hi, default, scale, unit
        self.owner = owner                  # the effect the parameter is of, "" for the channel's own

    @property
    def switch(self):
        return self.scale == "switch"

    @property
    def straight(self):
        """Whether a curve of the values is the same curve on screen (no scale bends it)."""
        return self.scale == "lin"

    @property
    def title(self):
        return f"{self.owner}·{self.label}" if self.owner else self.label

    def unit_of(self, v):
        """Where value v is in the lane: 0 its foot, 1 its top."""
        if self.switch:
            return 1.0 if v else 0.0
        if self.scale == "db":
            return min(1.0, (max(0.0, v) / self.hi) ** TAPER)
        if self.scale == "log":
            v, lo, hi = math.log(max(v, self.lo)), math.log(self.lo), math.log(self.hi)
        else:
            lo, hi = self.lo, self.hi
        return min(1.0, max(0.0, (v - lo) / (hi - lo)))

    def value_at(self, f):
        """The value at height f (0 - 1)."""
        f = min(1.0, max(0.0, f))
        if self.switch:
            return f >= 0.5
        if self.scale == "db":
            return self.hi * f ** (1 / TAPER)
        if self.scale == "log":
            return self.lo * (self.hi / self.lo) ** f
        return self.lo + f * (self.hi - self.lo)

    def clean(self, v):
        if self.switch:
            return bool(v)
        return round(min(self.hi, max(self.lo, float(v))), 5)

    def shown(self, v):
        """The number a person reads and types for value v (dB, percent ...)."""
        if self.scale == "db":
            return FADER_DB[0] if v <= 10 ** (FADER_DB[0] / 20) else 20 * math.log10(v)
        return v * 100 if self.unit == "pan" else v

    def stored(self, x):
        """shown() undone."""
        if self.scale == "db":
            return 0.0 if x <= FADER_DB[0] else 10 ** (x / 20)
        return x / 100 if self.unit == "pan" else x

    def limits(self):
        """(lowest, highest) of shown()."""
        if self.scale == "db":
            return FADER_DB
        return (-100.0, 100.0) if self.unit == "pan" else (self.lo, self.hi)

    def text(self, v):
        if self.switch:
            return tr("開") if v else tr("關")
        x = self.shown(v)
        if self.scale == "db":
            return "-∞ dB" if x <= FADER_DB[0] else f"{x:+.1f} dB"
        if self.unit == "pan":
            n = round(x)
            return tr("中間", "pan") if not n else tr("左 {n}").format(n=-n) if n < 0 else tr("右 {n}").format(n=n)
        span = self.hi - self.lo
        number = f"{x:.0f}" if span >= 1000 else f"{x:.1f}" if span >= 50 else f"{x:.2f}"
        return f"{number} {self.unit}".rstrip()


def _fx(lane):
    """(effect address, parameter) of an "fx:" lane."""
    address, _, name = lane[2][3:].rpartition(":")
    return address, name


def _param_spec(e, name):
    """The description of effect entry e's parameter when a lane can show it, or None (a choice, a fixed number)."""
    p = soundfx.spec(e, name)
    return None if p is None or p.get("choices") or p.get("fixed") else p


def _param_label(p):
    label = tr(p["label"])
    return tr("頻段 {n}").format(n=p["band"]) + " " + label if p.get("band") else label


def channel_name(level, ident):
    if ident == soundfx.MASTER:
        return "Master"
    h = soundedit.channels(level).get(ident)
    return ident if h is None else h.get("name") or ident


def spec(level, lane):
    """The Spec of a lane, or None when what it shows is not there (any more)."""
    kind, ident, what = lane
    try:
        h = soundedit.holder(level, (kind, ident))
        if what == "gain":
            return None if kind == "clip" else Spec(tr("主音量") if kind == "master" else tr("音量"), 0.0, soundedit.db_gain(FADER_DB[1]), 1.0, "db")
        if what in ("pan", "muted"):
            if kind not in ("track", "bus"):
                return None
            return Spec(tr("聲像"), -1.0, 1.0, 0.0, "lin", "pan") if what == "pan" else Spec(tr("靜音"), 0, 1, False, "switch")
        if what.startswith("send:"):
            if kind not in ("track", "bus") or soundedit.route_to(level, (kind, ident), what[5:]) is None:
                return None
            return Spec(tr("送到 {name}").format(name=channel_name(level, what[5:])), soundfx.SEND_OFF_DB, 12.0, 0.0, "lin", "dB")
        if what.startswith("on:"):
            e = soundedit.effect(level, (kind, ident), what[3:])
            return Spec(tr("啟用"), 0, 1, True, "switch", owner=tr(soundfx.title(e)))
        if what.startswith("fx:"):
            address, name = _fx(lane)
            e = soundedit.effect(level, (kind, ident), address)
            p = _param_spec(e, name)
            if p is None:
                return None
            head = soundedit.effect(level, (kind, ident), address.partition("/")[0])
            owner = tr(soundfx.title(head))
            if e is not head:
                owner += "·" + tr(soundfx.title(e) if e.get("effect") else soundnodes.title(e))
            return Spec(_param_label(p), float(p["min"]), float(p["max"]), float(p["default"]),
                        "log" if p.get("log") and p["min"] > 0 else "lin", p.get("unit") or "", owner)
    except (edit.EditError, KeyError):
        pass
    return None


def lanes_of(level, target):
    """[(group title, [lanes])] of everything of target a lane can show: the channel's own, then each effect's."""
    kind, ident = target
    own = [] if kind == "clip" else ["gain"] if kind == "master" else ["gain", "pan", "muted"]
    if kind in ("track", "bus"):
        own += ["send:" + r["to"] for r in soundedit.routes(level, target) if r["to"] != soundfx.MASTER or r.get("gain") is not None]
    out = [("", [(kind, ident, w) for w in own])] if own else []
    for e in soundedit.chain(level, target):
        whats = ["on:" + e["id"]]
        for address, one in soundfx.entries([e]):
            if one is e:
                names = [p["name"] for p in soundfx.EFFECTS.get(e.get("effect"), {}).get("params", ())]
            else:
                names = sorted(one["params"]) if one.get("type") != "global" else []
            whats += [f"fx:{address}:{n}" for n in names if _param_spec(one, n) is not None]
        out.append((tr(soundfx.title(e)), [(kind, ident, w) for w in whats]))
    return out


def keyed_lanes(level, target):
    """The lanes of target that have keyframes."""
    return [ln for _title, lanes in lanes_of(level, target) for ln in lanes if curves.is_animated(get(level, level, ln))]


# -- reading and writing ----------------------------------------------------------------------------
def _place(root, level, lane, make=False):
    """(dict, key, default) of where a lane's value is kept. A route's dict is a copy: see put()."""
    kind, ident, what = lane
    target = (kind, ident)
    if what in ("gain", "pan", "muted"):
        return soundedit.holder(level, target, make), what, {"gain": 1.0, "pan": 0.0, "muted": False}[what]
    if what.startswith("send:"):
        return soundedit.route_to(level, target, what[5:]) or {}, "gain", 0.0
    if what.startswith("on:"):
        return soundedit.effect(level, target, what[3:]), "enabled", True
    address, name = _fx(lane)
    e = soundedit.effect(level, target, address)
    return e.setdefault("params", {}) if make else e.get("params") or {}, name, float(soundedit._spec(e, name)["default"])


def get(root, level, lane):
    """What a lane holds: a plain value, or {"keys": ...}."""
    if lane[0] == "master" and lane[2] == "gain":
        own = soundedit.holder(level, ("master", "")).get("gain")
        return own if curves.is_animated(own) else root.get("master_gain", 1.0)
    h, key, default = _place(root, level, lane)
    return h.get(key, default)


def value(root, level, lane, t):
    return curves.value(get(root, level, lane), t)


def _clean_keys(sp, keys):
    """Keys in order of time, one at a time, inside the lane, their handles kept from crossing the next key."""
    out = []
    for k in sorted(keys, key=lambda k: k[0]):
        k = [int(max(0, round(k[0]))), sp.clean(k[1])] + [0.0 if sp.switch else float(x) for x in k[2:6]]
        if out and k[0] - out[-1][0] <= 0:
            out[-1] = k
        else:
            out.append(k)
    for i, k in enumerate(out):
        k[2] = min(0.0, max(float(out[i - 1][0] - k[0]) if i else 0.0, k[2]))
        k[4] = max(0.0, min(float(out[i + 1][0] - k[0]) if i + 1 < len(out) else 0.0, k[4]))
        if not k[2]:
            k[3] = 0.0
        if not k[4]:
            k[5] = 0.0
    return out


def put(root, level, lane, param):
    """Give a lane a plain value or keyframes (none left: the plain value of param["value"], or the default)."""
    sp = spec(level, lane)
    if sp is None:
        raise edit.EditError(tr("這條自動化線的參數已經不在了"))
    if isinstance(param, dict):
        keys = _clean_keys(sp, param.get("keys") or ())
        param = {"keys": keys} if keys else param.get("value", sp.default)
    if not isinstance(param, dict):
        param = sp.clean(param)
    if lane[0] == "master" and lane[2] == "gain":
        own = soundedit.holder(level, ("master", ""), make=isinstance(param, dict))
        if isinstance(param, dict):
            own["gain"] = param
        else:
            own.pop("gain", None)
            soundedit._prune(level, ("master", ""))
            edit.set_master_gain(root, param)
        return
    if lane[2].startswith("send:"):
        soundedit.set_route_param(level, lane[:2], lane[2][5:], param)
        return
    h, key, default = _place(root, level, lane, make=True)
    if param == default and not lane[2].startswith("fx:"):
        h.pop(key, None)
    else:
        h[key] = param


def set_value(root, level, lane, v, t):
    """v as the lane's value - of its point at t (a new one there) when it has keyframes."""
    p = get(root, level, lane)
    if not curves.is_animated(p):
        put(root, level, lane, v)
        return
    p = copy.deepcopy(p)
    i = edit.key_at(p, t)
    if i is None:
        add_point(p["keys"], t, v)
    else:
        p["keys"][i][1] = v
    put(root, level, lane, p)


def add_point(keys, t, v=None):
    """A point at t on the curve (which keeps its shape), then moved to v (None: left on it). Its place among keys."""
    t = int(max(0, round(t)))
    if keys:
        curves.split_at(keys, t, 0)
    else:
        keys.append([t, v, 0.0, 0.0, 0.0, 0.0])
    i = next(i for i, k in enumerate(keys) if k[0] == t)
    if v is not None:
        keys[i][1] = v
    return i


def toggle_key(root, level, lane, t):
    """A point at t holding the value there, or the one there taken away. Whether there is one now."""
    p = copy.deepcopy(get(root, level, lane))
    if not curves.is_animated(p):
        put(root, level, lane, {"keys": [[int(t), p, 0.0, 0.0, 0.0, 0.0]]})
        return True
    i = edit.key_at(p, t)
    if i is None:
        add_point(p["keys"], t)
    else:
        gone = p["keys"].pop(i)
        p["value"] = gone[1]
    put(root, level, lane, p)
    return i is None


# -- what a lane's number follows --------------------------------------------------------------------
def can_follow(lane):
    """Whether the number of a lane can follow an expression, a 映射, a global parameter or an LFO (a switch cannot)."""
    return lane[2] in ("gain", "pan") and lane[0] != "clip" or lane[2].startswith(("send:", "fx:"))


def _kept_in(level, lane):
    """(dict with "expr", name in it) of a lane's number; a route's is as it is kept."""
    kind, ident, what = lane
    if what.startswith("fx:"):
        address, name = _fx(lane)
        return soundedit.effect(level, (kind, ident), address), name
    if what.startswith("send:"):
        return soundedit.route_to(level, (kind, ident), what[5:]) or {}, "gain"
    return soundedit.holder(level, (kind, ident)), what


def followed(level, lane):
    """What a lane's number follows (an expression, a 映射 or an LFO's spec), or None."""
    try:
        h, name = _kept_in(level, lane)
    except edit.EditError:
        return None
    return (h.get("expr") or {}).get(name)


def follow(root, level, lane, what):
    """what (an expression, a 映射, an LFO's spec; "": nothing) is what a lane's number follows; refused when a global parameter's
    meter would come to hear its own number. The master's 主音量, the project's while it is one number, is kept with the level then: as
    one keyframe."""
    kind, ident, name = lane
    if name.startswith("fx:"):
        address, param = _fx(lane)
        soundedit.bind(root, level, (kind, ident), address, param, what)
        return
    if not can_follow(lane) or spec(level, lane) is None:
        raise edit.EditError(tr("這條自動化線的參數已經不在了"))
    what = soundedit.checked(what)
    heard = soundmeter.loops(root)
    if name.startswith("send:"):
        soundedit.set_route_expr(level, (kind, ident), name[5:], what)
    else:
        own = get(root, level, lane)
        if kind == "master" and what and not curves.is_animated(own):
            put(root, level, lane, {"keys": [[0, own, 0.0, 0.0, 0.0, 0.0]]})
        h = soundedit.holder(level, (kind, ident), make=True)
        soundedit.keep_expr(h, name, what)
        if kind == "master" and not what and curves.is_animated(own) and len(own["keys"]) == 1:
            put(root, level, lane, own["keys"][0][1])
    try:
        soundmeter.refuse_new_loops(root, heard)
    except soundmeter.MeterError as exc:
        raise edit.EditError(str(exc)) from None


# -- 邊播邊錄 ----------------------------------------------------------------------------------------
def recorded(sp, param, samples, step_us):
    """param after the samples [(t, value)] were recorded over it, as few points: a curve with points goes back to what it
    was a moment after the last sample (curves.record); one that had none stays at the last value."""
    keys = _fitted(sp, [(int(max(0, t)), sp.clean(v)) for t, v in samples])
    first, last = keys[0], keys[-1]
    if curves.is_animated(param):
        ends = [(k[0], k[1]) for k in (keys if len(keys) == 1 else (first, last))]
        out = curves.record(param["keys"], ends, int(step_us), edit.RECORD_BACK_US, 1 << 50, edit.KEY_TOL_US)
        i = next(i for i, k in enumerate(out) if k[0] == first[0])
        return {"keys": out[:i] + keys + out[i + len(ends):]}
    if first[0] > step_us and first[1] != param:                # (what it was until then)
        keys.insert(0, [int(first[0] - step_us), param, 0.0, 0.0, 0.0, 0.0])
    return {"keys": keys}


def _fitted(sp, samples):
    """The samples as few keyframes: curves between them that stay RECORD_ERROR (of the lane's height) near every sample."""
    samples = [s for i, s in enumerate(samples) if i + 1 == len(samples) or samples[i + 1][0] > s[0]]
    if sp.switch or len(samples) < 3:
        return [[t, v, 0.0, 0.0, 0.0, 0.0] for t, v in curves.simplify(samples)]
    t = np.array([s[0] for s in samples], float)
    v = np.array([s[1] for s in samples], float)
    unit = np.array([sp.unit_of(x) for x in v])
    # (how much a small change of the value shows: near the foot of a scale in dB or Hz much more than at its top)
    weight = np.array([1 / max(1e-6, sp.value_at(min(1.0, u + 0.01)) - sp.value_at(max(0.0, u - 0.01))) for u in unit])
    parts, todo = [], [(0, len(samples) - 1)]
    while todo:
        i, j = todo.pop()
        inner, worst = _fit(sp, t, v, unit, weight, i, j)
        if worst is None:
            parts.append((i, j, inner))
        else:
            todo += [(worst, j), (i, worst)]
    out = parts[:1]
    for i, j, inner in parts[1:]:                               # (two next to each other that one curve can be)
        joined, worst = _fit(sp, t, v, unit, weight, out[-1][0], j)
        if worst is None:
            out[-1] = (out[-1][0], j, joined)
        else:
            out.append((i, j, inner))
    keys = [[int(t[i]), float(v[i]), 0.0, 0.0, 0.0, 0.0] for i in [out[0][0]] + [p[1] for p in out]]
    for (_i, _j, inner), a, b in zip(out, keys, keys[1:]):
        if inner is not None:
            third = (b[0] - a[0]) / 3
            a[4], a[5], b[2], b[3] = third, float(inner[0] - a[1]), -third, float(inner[1] - b[1])
    return keys


def _fit(sp, t, v, unit, weight, i, j):
    """((c1, c2) of the curve nearest to samples i ... j, None: a straight line will do; the sample furthest off when it is
    too far, else None). Its handles are at a third of the time each, so its value is a cubic of the time."""
    if j - i < 2:
        return None, None
    s = (t[i + 1:j] - t[i]) / (t[j] - t[i])
    r = 1 - s
    held, near, far = v[i + 1:j], unit[i + 1:j], None
    for inner in (None, "fit"):
        if inner is None:
            got = v[i] * r + v[j] * s
        else:
            w = weight[i + 1:j]
            m = np.stack([3 * r * r * s * w, 3 * r * s * s * w], axis=1)
            inner = np.linalg.lstsq(m, (held - v[i] * r ** 3 - v[j] * s ** 3) * w, rcond=None)[0]
            inner = np.clip(inner, sp.lo, sp.hi)
            got = v[i] * r ** 3 + 3 * r * r * s * inner[0] + 3 * r * s * s * inner[1] + v[j] * s ** 3
        off = np.abs(np.array([sp.unit_of(x) for x in got]) - near)
        far = int(np.argmax(off))
        if off[far] <= RECORD_ERROR:
            return inner, None
    return None, i + 1 + far


# -- shapes --------------------------------------------------------------------------------------------
SHAPES = ((N_("線性"), (0.0, 0.0, 1.0, 1.0)), (N_("緩入"), (0.42, 0.0, 1.0, 1.0)), (N_("緩出"), (0.0, 0.0, 0.58, 1.0)),
          (N_("緩入緩出"), (0.42, 0.0, 0.58, 1.0)))


def bend(a, b, f):
    """Bow the segment a -> b (keys, changed in place) so that half way along its time it is at f (0 - 1) of the way from a's
    value to b's; f 0.5: a straight line."""
    f = min(0.96, max(0.04, f))
    lo, hi = 0.0, 1.0
    for _ in range(24):                                  # (how far both handles go from the straight line into the corner)
        k = (lo + hi) / 2
        lo, hi = (k, hi) if _bowed(k) < max(f, 1 - f) else (lo, k)
    near, far = (1 - k) / 3, 2 / 3 * (1 - k)
    if f >= 0.5:
        curves.apply_bezier(a, b, near, near + k, far, far + k)
    else:
        curves.apply_bezier(a, b, near + k, near, far + k, far)


def _bowed(k):
    """The height half way along of a segment whose handles go k (0 ... 1) of the way into the top left corner."""
    a, b = [0, 0.0, 0, 0, 0, 0], [1_000_000, 1.0, 0, 0, 0, 0]
    near, far = (1 - k) / 3, 2 / 3 * (1 - k)
    curves.apply_bezier(a, b, near, near + k, far, far + k)
    return curves.value({"keys": [a, b]}, 500_000)


def hold(keys, i, step_us):
    """The value of point i stays until just before the next one: a point one step ahead of it, at i's value."""
    a, b = keys[i], keys[i + 1]
    t = b[0] - int(step_us)
    a[4] = a[5] = b[2] = b[3] = 0.0
    if t > a[0]:
        keys.insert(i + 1, [t, a[1], 0.0, 0.0, 0.0, 0.0])
