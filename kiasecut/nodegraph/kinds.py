"""What a socket carries (its kind) and the one table that says how a value of one kind becomes another (眾生平等: any pair that
is reasonable connects and converts; a pair with no row is a red link - see design/node-rewrite.md).

A value is plain Python: int, float, bool, a menu's option name (str), [x, y], [x, y, z], [r, g, b, a], a string, a font's path, a
sound's "<level>/<channel>". A new kind is a few rows: `rule(src, dst)` on a function, or `via_number` for the ones that go
through a number."""
import math

INT, FLOAT, BOOL, MENU, VEC2, VEC3, COLOR, STRING, FONT, SOUND = "int", "float", "bool", "menu", "vec2", "vec3", "color", "string", "font", "sound"
LIST = "list"                                # 列表: any number of numbers, in order ([1.0, 2.0, 3.0])
IMAGE, OUTLINE, CURVE, GRADIENT = "image", "outline", "curve", "gradient"      # take no part in the table: they link to their own kind
TABLE_KINDS = (INT, FLOAT, BOOL, MENU, VEC2, VEC3, COLOR, STRING, FONT, SOUND, LIST)
OWN_KINDS = (IMAGE, OUTLINE, CURVE, GRADIENT)
NUMBERS = (INT, FLOAT)
LUMA = (0.2126, 0.7152, 0.0722)
# The colour of a socket of each kind, as the node editor draws it (ui/node_style.py) and the help's legend shows it (wiki.py);
# Blender's socket colours for the numbers, switches and vectors. "outline": a shape, a text, an SVG, a vector node (what 相加 and 布林 take)
SOCKET_COLORS = {"image": "#c8c85a", "float": "#a0a0a8", "color": "#d6b04a", "other": "#6a9fd0", "string": "#70b870", "font": "#b070b0",
                 "int": "#598c5c", "bool": "#cca6d6", "vector": "#6363c7", "menu": "#e08a4a",
                 "outline": "#3fc7a8", "sound": "#e8607e", "list": "#5fd0e0"}


class NoConversion(Exception):
    """There is no row for this pair of kinds: the link is an error (red), it carries no value."""


class Env:
    """What a conversion may need to know of the things round the value. The evaluator gives its own."""
    items = ()                               # the options of the menu the value comes from (a menu's value is one of their names)

    def sound_level(self, value):            # how loud the sound is now
        return 0.0

    def sound_name(self, value):             # the name of the sound's source
        return str(value or "")


_ENV = Env()
_TABLE = {}


def rule(src, dst):
    def add(f):
        _TABLE[(src, dst)] = f
        return f
    return add


def number_text(v):
    """A number as words: 3 for 3.0, 0.25 for 0.25 (at most four decimals, none left over)."""
    if v is None or v != v or abs(v) == float("inf"):
        return ""
    s = f"{float(v):.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _finite(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return 0.0
    return x if math.isfinite(x) else 0.0


def _parts(v, n):
    """v as n numbers (a shorter one padded with 0, a single number on every one)."""
    if isinstance(v, (list, tuple)):
        return [_finite(x) for x in (list(v) + [0.0] * n)[:n]]
    return [_finite(v)] * n


# -- every kind that is "a number in the end" says how it becomes one ------------------------------------------------------
def _menu_index(v, env):
    items = list(env.items or ())
    if isinstance(v, str):
        return float(items.index(v)) if v in items else 0.0
    return _finite(v)


TO_NUMBER = {
    INT: lambda v, env: _finite(v),
    FLOAT: lambda v, env: _finite(v),
    BOOL: lambda v, env: 1.0 if v else 0.0,
    MENU: _menu_index,
    VEC2: lambda v, env: math.hypot(*_parts(v, 2)),
    VEC3: lambda v, env: math.sqrt(sum(x * x for x in _parts(v, 3))),
    COLOR: lambda v, env: sum(k * x for k, x in zip(LUMA, _parts(v, 3))),
    SOUND: lambda v, env: _finite(env.sound_level(v)),
}


# -- and a number becomes any of these -----------------------------------------------------------------------------------
def _to_menu(x, target):
    items = list(getattr(target, "items", None) or ())
    if not items:
        return int(round(x))
    return items[min(max(int(round(x)), 0), len(items) - 1)]


FROM_NUMBER = {
    INT: lambda x, target: int(round(x)),
    FLOAT: lambda x, target: float(x),
    BOOL: lambda x, target: x > 0.5,
    MENU: _to_menu,
    VEC2: lambda x, target: [float(x)] * 2,
    VEC3: lambda x, target: [float(x)] * 3,
    COLOR: lambda x, target: [float(x), float(x), float(x), 1.0],
    STRING: lambda x, target: number_text(x),
}


def _through_number(src, dst):
    a, b = TO_NUMBER[src], FROM_NUMBER[dst]
    return lambda v, target, env: b(a(v, env), target)


for _s in TO_NUMBER:
    for _d in FROM_NUMBER:
        if _s != _d:
            _TABLE[(_s, _d)] = _through_number(_s, _d)
for _k in TABLE_KINDS + OWN_KINDS:
    _TABLE[(_k, _k)] = lambda v, target, env: v


# -- the rows that are not "through a number" ------------------------------------------------------------------------------
@rule(INT, STRING)
def _(v, target, env):
    return str(int(round(_finite(v))))


@rule(MENU, MENU)
def _(v, target, env):
    """The option of the same name, else the one at the same place."""
    items = list(getattr(target, "items", None) or ())
    if not items or v in items:
        return v
    return _to_menu(_menu_index(v, env), target)


@rule(MENU, STRING)
def _(v, target, env):
    items = list(env.items or ())
    if isinstance(v, str):
        return v
    i = int(round(_finite(v)))
    return items[i] if 0 <= i < len(items) else number_text(v)


@rule(VEC2, VEC3)
def _(v, target, env):
    return _parts(v, 2) + [0.0]


@rule(VEC3, VEC2)
def _(v, target, env):
    return _parts(v, 3)[:2]


@rule(VEC2, COLOR)
def _(v, target, env):
    return _parts(v, 2) + [0.0, 1.0]


@rule(VEC3, COLOR)
def _(v, target, env):
    return _parts(v, 3) + [1.0]


@rule(COLOR, VEC2)
def _(v, target, env):
    return _parts(v, 2)


@rule(COLOR, VEC3)
def _(v, target, env):
    return _parts(v, 3)


@rule(VEC2, STRING)
def _(v, target, env):
    return ", ".join(number_text(x) for x in _parts(v, 2))


@rule(VEC3, STRING)
def _(v, target, env):
    return ", ".join(number_text(x) for x in _parts(v, 3))


@rule(COLOR, STRING)
def _(v, target, env):
    """Hex: #rrggbb, with the alpha after it when it is not 1."""
    c = list(v) if isinstance(v, (list, tuple)) else [v, v, v]
    rgba = _parts(c, 3) + [_finite(c[3]) if len(c) > 3 else 1.0]
    b = [min(max(int(round(x * 255.0)), 0), 255) for x in rgba]
    return "#" + "".join(f"{x:02x}" for x in (b if b[3] != 255 else b[:3]))


def parse_number(text):
    """The number a string says; 0 when it says none."""
    try:
        return _finite(float(str(text).strip().replace(",", "")))
    except ValueError:
        return 0.0


@rule(STRING, FLOAT)
def _(v, target, env):
    return parse_number(v)


@rule(STRING, INT)
def _(v, target, env):
    return int(round(parse_number(v)))


@rule(SOUND, STRING)
def _(v, target, env):
    return str(env.sound_name(v))


# -- 列表: a number is a list of one, a list is its first number; a vector is the list of its parts; a string says "1, 2, 3" -------
def numbers(v):
    """v as a list of numbers (what is no number in it is 0)."""
    if isinstance(v, (list, tuple)):
        return [_finite(x) for x in v]
    return [_finite(v)]


def parse_list(text):
    """The numbers a string says, parted by commas (or spaces, or line breaks): "1, 2.5, 3". An empty string says none."""
    parts = [p for p in str(text).replace("，", ",").replace("\n", ",").replace(";", ",").split(",")]
    if len(parts) == 1:
        parts = parts[0].split()
    return [parse_number(p) for p in parts if p.strip()]


def _first(v):
    v = numbers(v)
    return v[0] if v else 0.0


for _s in (INT, FLOAT, BOOL, MENU):                        # (a number, a tick, a menu's place: a list of that one number)
    _TABLE[(_s, LIST)] = (lambda to_number: lambda v, target, env: [to_number(v, env)])(TO_NUMBER[_s])
for _d in (INT, FLOAT, BOOL, MENU):                        # (a list: its first number, then as a number goes)
    _TABLE[(LIST, _d)] = (lambda from_number: lambda v, target, env: from_number(_first(v), target))(FROM_NUMBER[_d])
_TABLE[(VEC2, LIST)] = lambda v, target, env: _parts(v, 2)
_TABLE[(VEC3, LIST)] = lambda v, target, env: _parts(v, 3)
_TABLE[(LIST, VEC2)] = lambda v, target, env: (numbers(v) + [0.0, 0.0])[:2]
_TABLE[(LIST, VEC3)] = lambda v, target, env: (numbers(v) + [0.0, 0.0, 0.0])[:3]
_TABLE[(LIST, STRING)] = lambda v, target, env: ", ".join(number_text(x) for x in numbers(v))
_TABLE[(STRING, LIST)] = lambda v, target, env: parse_list(v)


# -- words into a tick, a vector, a colour (the user's ask, 2026-12-18): what people write for them -----------------------------------
TRUE_WORDS = ("true", "yes", "on", "是", "真", "開", "對", "有")
FALSE_WORDS = ("", "false", "no", "off", "否", "假", "關", "錯", "沒有", "無")


def parse_bool(text):
    """A tick a string says: 是 / true / yes / on…; 否 / false / no / off / nothing…; a number: whether it is not 0; other words: on."""
    t = str(text).strip().lower()
    if t in TRUE_WORDS:
        return True
    if t in FALSE_WORDS:
        return False
    try:
        return float(t.replace(",", "")) != 0.0
    except ValueError:
        return True


def parse_color(text):
    """[r, g, b, a] 0 - 1 a string says: #rgb, #rgba, #rrggbb, #rrggbbaa, or numbers "r, g, b[, a]" -
    0 - 1, or 0 - 255 when any is above 1; one number is a grey. Words that say none: opaque black."""
    t = str(text).strip()
    h = t[1:] if t.startswith("#") else ""             # (without the #, "255" is a grey, not a hex colour)
    if h and len(h) in (3, 4, 6, 8) and all(ch in "0123456789abcdefABCDEF" for ch in h):
        if len(h) in (3, 4):
            h = "".join(ch * 2 for ch in h)
        vals = [int(h[i:i + 2], 16) / 255.0 for i in range(0, len(h), 2)]
        return (vals + [1.0])[:4]
    n = parse_list(t)
    if not n:
        return [0.0, 0.0, 0.0, 1.0]
    if any(x > 1.0 for x in n):
        n = [x / 255.0 for x in n]
    if len(n) < 3:
        n = [n[0]] * 3
    return [min(max(x, 0.0), 1.0) for x in (n + [1.0])[:4]] if len(n) >= 3 else n


_TABLE[(STRING, BOOL)] = lambda v, target, env: parse_bool(v)
_TABLE[(STRING, VEC2)] = lambda v, target, env: (parse_list(v) + [0.0, 0.0])[:2]
_TABLE[(STRING, VEC3)] = lambda v, target, env: (parse_list(v) + [0.0, 0.0, 0.0])[:3]
_TABLE[(STRING, COLOR)] = lambda v, target, env: parse_color(v)


# -- a 列表 of things that are no numbers: words, colours, vectors, pictures, outlines - all of one kind ----------------------------
class Items(list):
    """A 列表 whose items are of kind .kind (a plain list is one of numbers). It goes where a 列表 goes; where one thing of its
    kind is taken, it stands for its first item."""
    __slots__ = ("kind",)

    def __init__(self, kind, items=()):
        super().__init__(items)
        self.kind = kind


class Ref(tuple):
    """An item that is no value the CPU holds - a picture, outlines: the output (node id, output name) that gives it."""
    __slots__ = ()

    def __new__(cls, node, out=""):
        return tuple.__new__(cls, (node, out or ""))


REF_KINDS = (IMAGE, OUTLINE)                 # (what a list holds as Refs)
NUMBER_ITEMS = (INT, FLOAT, BOOL, MENU)      # (kept as a plain list of numbers)


def item_kind(value):
    """The kind of the items of list `value`."""
    return value.kind if isinstance(value, Items) else FLOAT


def like(value, items):
    """`items` as a list of the kind list `value` is."""
    return Items(value.kind, items) if isinstance(value, Items) else list(items)


def as_numbers(value, env=None):
    """List `value` as numbers: each item by the table, 0 for one that is no number."""
    if not isinstance(value, Items):
        return numbers(value)
    out = []
    for x in value:
        try:
            out.append(_finite(convert(x, value.kind, FLOAT, None, env)))
        except NoConversion:
            out.append(0.0)
    return out


_EMPTY = {STRING: "", FONT: "", SOUND: "", COLOR: [0.0, 0.0, 0.0, 0.0], VEC2: [0.0, 0.0], VEC3: [0.0, 0.0, 0.0], FLOAT: 0.0, INT: 0, BOOL: False}


def _from_items(value, dst, target, env):
    """A list of things as dst: the list itself where a list goes, else its first item (none: what is empty of that kind)."""
    if dst == LIST:
        return value
    if not value:
        if dst in _EMPTY:
            return _EMPTY[dst] if not isinstance(_EMPTY[dst], list) else list(_EMPTY[dst])
        raise NoConversion(f"{LIST} of {value.kind} (empty) -> {dst}")
    return convert(value[0], value.kind, dst, target, env)


def can_convert_items(kind, dst):
    """Whether a list of `kind` goes where dst is taken: into a list, or as its first item."""
    return dst == LIST or kind == dst or can_convert(kind, dst)


# -- asking ----------------------------------------------------------------------------------------------------------------
def can_convert(src, dst):
    return (src, dst) in _TABLE


def convert(value, src, dst, target=None, env=None):
    """value (of kind src) as kind dst. target: the parameter it goes into (a menu's options are its .items); env: an Env.
    NoConversion when the table has no row for the pair."""
    if src == LIST and isinstance(value, Items):
        return _from_items(value, dst, target, env or _ENV)
    f = _TABLE.get((src, dst))
    if f is None:
        raise NoConversion(f"{src} -> {dst}")
    return f(value, target, env or _ENV)


def of_param_type(t):
    """The kind of an fx.Param's type or of an @socket type ("vector" is three numbers; a picture is "image")."""
    return {"vector": VEC3}.get(t, t)


def pairs():
    """Every (src, dst) the table converts, the same-kind ones left out - for the documentation and the tests."""
    return sorted(k for k in _TABLE if k[0] != k[1])
