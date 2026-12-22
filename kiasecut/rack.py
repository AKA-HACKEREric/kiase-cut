"""The global parameter rack (全局參數架): named values of the whole project. Any clip's number can
follow one through an expression (propexpr.py) by writing its name; its colours, words, fonts,
switches, menus and vectors can follow one of the same kind through a link (racklinks.py).

proj["rack"] = [{id, name, kind, value, expr, items, lfo, sound}]
    name   a name an expression can read (letters, digits, _; not one of expr.py's own)
    kind   one of KINDS; absent: "number" (older projects)
    value  a value of the kind, or keyframes (curves.py) along the project's timeline:
             number, int   a number          bool   True / False        menu  one of items (its name)
             vec2, vec3    a list of numbers color  [r, g, b, a] 0 - 1  text  words
             font          a font file
           choices (bool, menu, text, font) hold until the next key, the others blend
    items  a menu's choices, in order
    lfo    optional (number, int): an LFO (lfo.py) - the parameter is its output along the timeline
           instead of value
    sound  optional (number): a meter (soundmeter.py) - the parameter is how loud a box of a channel's
           spectrum is, 0 - 1, instead of value (0 until it has been measured)
    track  optional (vec2, number): 動態追蹤 (tracking.py: rack_value) - a tracked clip's offset / position (vec2) or
           rotation / scale (number) instead of value
    expr   optional (number, int): an expression (expr.py) that turns value into what the parameter
           is - input (value now), time (the timeline's seconds) and other parameters by name;
           absent: `input`

What an expression reads under a name: a number (int: rounded; menu: the choice's number from 0),
true / false, a list (vec2, vec3, color: name[0] ...) or words (text, font).

values() works them all out for a moment, in the order their expressions need; a parameter that
reads itself - through others too - is a circle (cycle()): edit.set_rack_expr refuses to make
one, and drawing one leaves such a parameter at its plain value.
"""
import copy
import json
import math
import re

from . import curves, expr, lfo, mapping, soundmeter
from .i18n import tr

RESERVED = ({"input", "value", "time", "progress", "duration", "Math", "undefined", "null"}
            | set(expr.CONSTANTS) | set(expr.FUNCTIONS) | set(expr.NEEDS_ENV))
NAME = re.compile(r"^[A-Za-z_$][\w$]*$")
FORMAT = "kiasecut-rack"

KINDS = {"number": "數字", "int": "整數", "bool": "開關", "menu": "選單", "vec2": "二維向量",
         "vec3": "三維向量", "color": "顏色", "text": "文字", "font": "字體"}
NUMERIC = ("number", "int", "bool", "menu")      # (read as one number: what a 映射 can bind a clip's number to)
DRIVEN = ("number", "int")                       # (take an expression or an LFO of their own)
BLENDING = ("number", "int", "vec2", "vec3", "color")       # (blend between keyframes: easing curves apply)
SIZES = {"vec2": 2, "vec3": 3}
DEFAULT_ITEMS = ("選項 1", "選項 2")


def kind_of(p):
    return p.get("kind") or "number"


def default_value(kind, items=()):
    if kind == "font":
        from .project import DEFAULT_FONT
        return DEFAULT_FONT
    if kind == "menu":
        return (list(items) or list(DEFAULT_ITEMS))[0]
    return copy.deepcopy({"number": 0.0, "int": 0, "bool": False, "vec2": [0.0, 0.0], "vec3": [0.0, 0.0, 0.0],
                          "color": [1.0, 1.0, 1.0, 1.0], "text": ""}[kind])


def clean_items(items):
    """A menu's choices as stored: no empty ones, none twice."""
    return list(dict.fromkeys(s for s in (str(x).strip() for x in items or ()) if s))


def clean(kind, v, items=()):
    """v as a value of kind; ValueError when it cannot be one."""
    def num(x):
        if not isinstance(x, (int, float)) or not math.isfinite(x):
            raise ValueError(tr("要是有限的數字"))
        return float(x)
    if kind == "number":
        return num(float(v) if isinstance(v, bool) else v)
    if kind == "int":
        return int(round(num(v)))
    if kind == "bool":
        if not isinstance(v, (bool, int, float)):
            raise ValueError(tr("要是開或關"))
        return bool(v)
    if kind == "menu":
        items = list(items)
        if isinstance(v, str) and v in items:
            return v
        if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= int(v) < len(items):
            return items[int(v)]
        raise ValueError(tr("選單裡沒有這個選項"))
    if kind in SIZES:
        if not isinstance(v, (list, tuple)) or len(v) != SIZES[kind]:
            raise ValueError(tr("向量的長度不對"))
        return [num(x) for x in v]
    if kind == "color":
        if not isinstance(v, (list, tuple)) or len(v) not in (3, 4):
            raise ValueError(tr("要是顏色"))
        return [min(1.0, max(0.0, num(x))) for x in (list(v) + [1.0])[:4]]
    if kind in ("text", "font"):
        if not isinstance(v, str):
            raise ValueError(tr("要是文字"))
        return v
    raise ValueError(tr("不認得的參數類型"))


def value_at(p, t_us):
    """Parameter p's own value at t_us (its keyframes; no expression or LFO), as a value of its kind."""
    kind, items = kind_of(p), p.get("items") or ()
    try:
        return clean(kind, curves.value(p.get("value", default_value(kind, items)), t_us), items)
    except (ValueError, TypeError, KeyError, IndexError):
        return default_value(kind if kind in KINDS else "number", items)


def params(root):
    return (root or {}).get("rack") or []


def find(root, rid):
    return next((p for p in params(root) if p["id"] == rid), None)


def by_name(root, name):
    return next((p for p in params(root) if p["name"] == name), None)


def name_problem(root, name, rid=None):
    """Why name cannot be a parameter's name (None: it can)."""
    if not NAME.match(name or ""):
        return tr("名稱只能用英文字母、數字和 _，而且不能以數字開頭")
    if name in RESERVED:
        return tr("「{name}」已經是表達式裡的名稱").format(name=name)
    other = by_name(root, name)
    if other is not None and other["id"] != rid:
        return tr("已經有叫「{name}」的參數").format(name=name)
    return None


def reads(p):
    """The names parameter p's expression and its LFO read."""
    return (_names(p["expr"]) if p.get("expr") else set()) | (lfo.names(p["lfo"]) if lfo.is_lfo(p.get("lfo")) else set())


def refs(root, p):
    """The names of other rack parameters p's expression and its LFO read."""
    used = reads(p)
    return {q["name"] for q in params(root) if q["name"] in used and q is not p}


def cycle(root):
    """The names of a circle of parameters that read each other (in order), or None."""
    graph = {p["name"]: refs(root, p) for p in params(root)}
    for p in params(root):                                   # (reading itself)
        if p["name"] in reads(p):
            return [p["name"]]
    state, path = {}, []

    def visit(n):
        state[n] = 1
        path.append(n)
        for m in sorted(graph.get(n, ())):
            if state.get(m) == 1:
                return path[path.index(m):]
            if m not in state:
                found = visit(m)
                if found:
                    return found
        path.pop()
        state[n] = 2
        return None

    for n in graph:
        if n not in state:
            found = visit(n)
            if found:
                return found
    return None


def _names(text):
    """The names an expression (text), a mapping (mapping.py) or an LFO (lfo.py) reads."""
    if lfo.is_lfo(text):
        return lfo.names(text)
    if mapping.is_mapping(text):
        return mapping.names(text)
    try:
        return expr.names(text)
    except expr.ExprError:
        return set()


def rename_expr(x, old, new):
    """An expression text, a mapping or an LFO with the name `old` read as `new`."""
    if lfo.is_lfo(x):
        return lfo.renamed(x, old, new)
    return mapping.renamed(x, old, new) if mapping.is_mapping(x) else rename_in(x, old, new)


class Values(dict):
    """{name: what an expression reads} of the rack's parameters at one moment. typed: {name: (kind, value)}
    as the parameter holds it (a menu's choice by its name), for links (racklinks.py). root, t_us: what they were read from,
    and when."""

    def __init__(self, root=None, t_us=0):
        super().__init__()
        self.typed = {}
        self.root, self.t_us = root, t_us


class Clock:
    """What an LFO reads of the global parameters (lfo.py's `by`): its second 0 is at start_us of the timeline. get(name): the
    parameter's value at the moment that is drawn."""

    def __init__(self, root, start_us, get):
        self.start_us, self.get = start_us, get
        self.by = {p["name"]: p for p in params(root) if kind_of(p) in NUMERIC}
        self.memo = {}

    def value(self, name, _seconds):
        v = self.get(name) if name in self.by else None
        return float(v) if isinstance(v, (int, float)) and math.isfinite(v) else None

    def own(self, name, seconds):
        p = self.by.get(name)
        if p is None or kind_of(p) == "menu":
            return None
        v = p.get("value", 0.0)
        return float(curves.value(v, self.start_us + seconds * curves.US) if curves.is_animated(v) else v)

    def keys(self, name, seconds):
        """The seconds of its keyframes between the LFO's 0 and `seconds` (those of a repeated stretch each time round)."""
        v = self.by[name].get("value")
        if not curves.is_animated(v):
            return []
        lo, hi = self.start_us, self.start_us + seconds * curves.US
        times = [k[0] for k in v["keys"]]
        span = times[-1] - times[0]
        out = times
        if v.get("extrap") in ("loop", "pingpong") and span > 0 and (hi - lo) / span * len(times) < 2000:
            out = []
            for i in range(math.floor((lo - times[0]) / span), math.floor((hi - times[0]) / span) + 1):
                turned = v["extrap"] == "pingpong" and i % 2
                out += [times[0] + i * span + (span - (k - times[0]) if turned else k - times[0]) for k in times]
        return [(k - lo) / curves.US for k in out if lo < k < hi]


def clock(names, start_us):
    """The Clock of values(...) for an LFO that starts at start_us of the timeline (None: the values are of no project)."""
    root = getattr(names, "root", None)
    return Clock(root, start_us, names.get) if root is not None else None


class Moments(Clock):
    """A Clock that gives a parameter's value at each second, not at one moment: for a picture of the LFO over time."""

    def __init__(self, root, start_us):
        super().__init__(root, start_us, None)
        self.root = root

    def value(self, name, seconds):
        p = self.by.get(name)
        if p is None:
            return None
        if kind_of(p) == "number" and not driven(p):
            return self.own(name, seconds)
        v = values(self.root, self.start_us + seconds * curves.US).get(name)
        return float(v) if isinstance(v, (int, float)) else None


def driven(p):
    """Whether something else than its own value and keyframes makes parameter p's number."""
    return bool(p.get("expr") or p.get("track") or lfo.is_lfo(p.get("lfo")) or soundmeter.is_spec(p.get("sound")))


def values(root, t_us):
    """Values of every parameter at timeline time t_us."""
    out = Values(root, t_us)
    ps = params(root)
    if not ps:
        return out
    busy = set()
    by = {p["name"]: p for p in ps}

    def get(p):
        n = p["name"]
        if n in out:
            return out[n]
        kind = kind_of(p)
        own = value_at(p, t_us)
        if p.get("track"):
            from . import tracking
            followed = tracking.rack_value(root, p["track"], t_us)
            if followed is not None:
                own = clean(kind, followed, ()) if kind != "number" else float(followed)
        if kind in DRIVEN:
            base = float(own)
            if p.get("track"):
                pass
            elif kind == "number" and soundmeter.is_spec(p.get("sound")):
                base = soundmeter.value(p, t_us)
            elif lfo.is_lfo(p.get("lfo")) and n not in busy:
                busy.add(n)
                by_ = Clock(root, 0, lambda m: get(by[m]) if m not in busy else None) if lfo.names(p["lfo"]) else None
                base = lfo.safe(p["lfo"], t_us / curves.US, base, None, by_)
                busy.discard(n)
            if p.get("expr") and n not in busy:
                busy.add(n)
                env = {"input": base, "value": base, "time": t_us / curves.US}
                for m in refs(root, p):
                    env[m] = get(by[m])
                base = expr.safe(p["expr"], env, default=base)
                busy.discard(n)
            if kind == "int":
                base = float(math.floor(base + 0.5))
            seen, own = base, int(base) if kind == "int" else base
        elif kind == "menu":
            items = p.get("items") or []
            seen = float(items.index(own)) if own in items else 0.0
        else:
            seen = own
        out[n] = seen
        out.typed[n] = (kind, own)
        return seen

    for p in ps:
        get(p)
    return out


def clips_with_exprs(root):
    """Every clip of the project (all timelines, compounds, groups) that has expressions or links."""
    from . import project
    holders = list((root.get("compounds") or {}).values()) or [root]
    for h in holders:
        for t in project.all_tracks(h.get("tracks") or [], inline=False):
            for c in t["clips"]:
                if c.get("expr") or c.get("links"):
                    yield c


def users(root, name):
    """How many clips (compounds' layers too) and sound effects have an expression or a link that
    reads the parameter `name`."""
    from . import soundfx
    sound = sum(1 for chain in soundfx.every_chain(root) for _path, e in soundfx.entries(chain)
                if any(name in _names(x) for x in (e.get("expr") or {}).values()))
    sound += sum(1 for d in soundfx.channel_exprs(root) if any(name in _names(x) for x in d.values()))
    return sound + sum(1 for c in clips_with_exprs(root)
               if any(name in _names(x) for x in (c.get("expr") or {}).values()) or name in (c.get("links") or {}).values())


def rename_in(text, old, new):
    """expression text with the name `old` read as `new` (names only: not after a dot)."""
    try:
        toks = expr.tokens(text)
    except expr.ExprError:
        return text
    out, last = [], 0
    for i, (kind, val, pos) in enumerate(toks):
        if kind == "name" and val == old and not (i and toks[i - 1][1] == "."):
            out.append(text[last:pos] + new)
            last = pos + len(val)
    return "".join(out) + text[last:] if out else text


def export_text(root):
    return json.dumps({"format": FORMAT, "params": [
        {"name": p["name"], **({"kind": p["kind"]} if kind_of(p) != "number" else {}),
         **({"items": list(p.get("items") or [])} if kind_of(p) == "menu" else {}),
         "value": copy.deepcopy(p.get("value", 0.0)), **({"expr": p["expr"]} if p.get("expr") else {}),
         **({"lfo": copy.deepcopy(p["lfo"])} if lfo.is_lfo(p.get("lfo")) else {}),
         **({"sound": copy.deepcopy(p["sound"])} if soundmeter.is_spec(p.get("sound")) else {})}
        for p in params(root)]}, ensure_ascii=False, indent=1)


def _import_value(kind, v, items):
    """An imported value (a constant or keyframes) checked as one of kind; the kind's default when it is not."""
    try:
        if isinstance(v, dict):
            keys = [[int(k[0]), clean(kind, k[1], items), *(float(x) for x in k[2:6])] for k in v["keys"]]
            if keys and all(len(k) == 6 for k in keys):
                return {"keys": sorted(keys, key=lambda k: k[0])}
            raise ValueError
        return clean(kind, v, items)
    except (ValueError, TypeError, KeyError, IndexError):
        return default_value(kind, items)


def parse_import(text):
    """[{name, kind, value, expr, ...}] of an exported rack (ValueError when it is not one)."""
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError(tr("這不是參數架檔案")) from None
    items = data.get("params") if isinstance(data, dict) and data.get("format") == FORMAT else None
    if not isinstance(items, list):
        raise ValueError(tr("這不是參數架檔案"))
    out = []
    for d in items:
        if not isinstance(d, dict) or not NAME.match(str(d.get("name", ""))):
            continue
        kind = d.get("kind", "number")
        if kind not in KINDS:                          # (a kind of a newer version)
            continue
        choices = clean_items(d.get("items")) if kind == "menu" else []
        if kind == "menu" and not choices:
            continue
        e, l, heard = d.get("expr"), d.get("lfo"), d.get("sound")
        out.append({"name": d["name"], **({"kind": kind} if kind != "number" else {}),
                    **({"items": choices} if kind == "menu" else {}),
                    "value": _import_value(kind, d.get("value"), choices),
                    **({"expr": e} if kind in DRIVEN and isinstance(e, str) and expr.check(e) is None else {}),
                    **({"lfo": l} if kind in DRIVEN and lfo.is_lfo(l) and lfo.check(l) is None else {}),
                    **({"sound": soundmeter.clean(heard)} if kind == "number" and soundmeter.check(heard) is None else {})})
    if not out:
        raise ValueError(tr("檔案裡沒有參數"))
    return out
