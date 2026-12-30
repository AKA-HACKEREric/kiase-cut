"""Filters: GLSL fragment shaders (format in filters/FORMAT.md) run with moderngl.

A filter file has a header of `// @name value` lines and an `effect(vec2 uv)` function; the
program adds the version line, the uniforms and main(). The built-in filters in filters/
use the same format as the user's (<Library>/filters/*.glsl).

Engine().run(def, params, rgba, ...) filters a premultiplied RGBA8 picture (numpy, H x W x 4)
and returns the result. An effect's colour parameter can read a picture instead (effect
"sources" {param: a picture / video / compound placed on the clip as a mask is, with the same
fields}): the shader then gets that colour per pixel (SAMPLED), the picture over the colour;
a number parameter (float, 使用遮罩) gets its number times the picture's brightness there
(SAMPLED_NUMBER), the number itself where the picture does not reach or is see-through. OpenGL contexts belong to the thread that made them, so every thread
that filters (the preview worker, the export) makes its own Engine.
"""
import contextlib
import glob
import hashlib
import math
import os
import re
import shlex
import sys
import threading
import time

import numpy as np

from . import curves, expr, gpusync, noisedata, sysmem, upright
from .i18n import N_, known, language, tr

PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "filters")
DOC_PATH = os.path.join(PKG, "FORMAT.md")
TEMPLATE_PATH = os.path.join(PKG, "_template.glsl")


def doc_path():
    """效果寫法 in the interface's language (FORMAT.en.md in English)."""
    path = f"{DOC_PATH[:-len('.md')]}.{language()}.md"
    return path if os.path.exists(path) else DOC_PATH


def template_path():
    """The template of a new filter in the interface's language (_template.en.glsl in English)."""
    path = f"{TEMPLATE_PATH[:-len('.glsl')]}.{language()}.glsl"
    return path if os.path.exists(path) else TEMPLATE_PATH


BUILTIN = "builtin:"
MAX_PASSES = 256
MAX_PARTICLES = 200000
PARTICLE_COUNT = re.compile(r"^(\w+)(?:\*\((\w+)\+1\))?(?:\+\1\*(\w+))?$")           # count, count*(trail+1), count*(trail+1)+count*sub
BIG = 0                          # a filter longer than this is first compiled with Python's lock let go (precompile()): all of them - a cold
                                 # compile takes hundreds of ms for some short ones too, and moderngl keeps the lock for all of it
TYPES = ("float", "int", "bool", "color", "vec2", "vec3", "menu", "curve", "gradient", "lut")
LUT_UNIT = 14                     # the texture unit of a filter's "lut" parameter (one a filter; its @input pictures stop below it)
VALUE_TYPES = ("string",)                 # (what only a node worked out on the CPU holds: register(), valuenodes.py - never a shader's uniform)
RESERVED = {"extra", "extra_", "pass_px", "src_px", "extra_px", "source", "original_", "resolution", "scene_m", "scene_f", "scene_z", "time", "progress", "frame", "scale", "pass_index", "output_index", "src",
            "original", "effect", "curve_ease", "gradient_eval", "unpremultiply", "premultiply", "limit8", "out8_", "rand", "uv_", "fragColor", "main"}


class FilterError(Exception):
    pass


class Param:
    def __init__(self, name, type_, default, lo=-1000.0, hi=1000.0, label=None, items=()):
        self.name, self.type, self.default = name, type_, default
        self.lo, self.hi, self.label = lo, hi, label or name
        self.items = list(items)                 # a menu's choices, in order (the shader gets the index)
        self.panel = None                        # the @panel it is in (None: the effect's own rows)
        self.enable = []                         # @enable conditions: (other param, negate, values or None)
        self.show = []                           # @show conditions (the same): a node shows the row only while they hold
        self.step = None                         # @step: how much one step of the number box is (None: by the size of the range)
        self.px = None                           # @px: the number is a length in px - "canvas" (canvas px) or "1080" (px of a 1080-high
                                                 # canvas) - that 解析度… (edit.resize_compound) scales with the content; None: it is not
        self.kept = False                        # a node keeps it and never shows a row for it (what a drag on the preview wrote): nothing links to it

    def __repr__(self):
        return f"Param({self.name}, {self.type}, {self.default})"


class FilterDef:
    def __init__(self, ref, name, code, params=(), category="", description="", passes=1, error=None, precise=False,
                 panels=(), levels=(), level_param=None, extras=(), fixed=()):
        self.ref, self.name, self.code = ref, name, code
        self.levels = list(levels)               # @levels: pass i < len is drawn 2^levels[i] times smaller than the canvas
        self.level_param = level_param           # ... and another 2^(that menu's choice number) times (Glare's 品質)
        self.fixed = list(fixed)                 # ... except the passes written "2f": those keep to the canvas size
        self.extras = list(extras)               # @extras: the earlier pass each pass can also read with extra() (None: none)
        self.panels = list(panels)               # [(name, closed at first)], in order (@panel)
        self.precise = precise                   # the passes before the last one keep 16-bit floats, not 8 bits
        self.params, self.category, self.description = list(params), category, description
        self.passes, self.error = passes, error
        self.src_label = "圖像"                  # @source: what the main picture socket is called
        self.out_label = "圖像"                  # what the main output is called (@socket out - ...)
        self.socket_types = {}                   # @socket: {("in" / "out", name): type} - what a socket carries, as Blender types its sockets (none: a picture)
        self.time_when = []                      # @time: the conditions its code reads the time under (none: whenever it says so)
        self.outputs = []                        # @output: [(name, label)] pictures a node gives (output_index tells which is drawn); none: one
        self.pixelwise = False                   # @pixelwise: a px of the result comes from that px of the picture alone, and a see-through px stays see-through:
        #                                          on a layer with one small thing on it only that part is worked out (glrender.GLRenderer._gl_chain)
        self.shared = False                      # @shared: only the last pass looks at output_index, the ones before it are drawn once for every output asked
        self.alone = []                          # @alone: outputs the last pass draws from nothing the earlier passes drew (they are not drawn for it)
        self.skips = []                          # @skip: (first pass, last pass, conditions): not drawn while the conditions hold
        self.shrink = None                       # @shrink: an expression (expr.py) of the parameters: how many more times the @levels passes are halved (see Engine.shrink_of)
        self.jumps = None                        # @jumps: (first pass, last pass, [number parameters], conditions) - jump flooding passes, see Engine._skipped
        self.mipmaps = set()                     # @mipmap: @levels passes whose picture gets its smaller copies after it is drawn (read with textureLod)
        self.slots = {}                          # @slot: {pass: name}: the @levels passes of one name draw into one picture (else each has its own)
        self.bakes = []                          # @bake: menu / bool / int parameters written into the shader as constants (one compile per setting; the driver drops the branches left unused)
        self.input_param = {}                    # @input name "Label" param: the number box of that parameter sits on the input's row, hidden while a link feeds it
        self.input_alts = {}                     # @input name "Label" p1 p2 ...: several such parameters, the first @show lets is the box (混合's A: a colour, a number or a vector by 資料型態)
        self.param_input = {}                    # {parameter: the input it is the box of} (every one of input_alts)
        self.input_show = {}                     # @show on an @input: {name: conditions}
        self.labels = {}                         # @label name cond "label": {input / output / parameter: [(conditions, label)]} - what it is called as the settings are (分離色彩's 色相 in HSV)
        self.dynamic = None                      # @dynamic: the name of the generator that makes this filter's text from a node's items (dynamic.py)
        self.input_use = {}                      # @use: {input or "src": conditions}: the picture is read only while they hold (else it is not worked out at all)
        self.inputs = []                         # @input: [(name, label)] more pictures the filter reads, input_<name>(uv) (a node's sockets)
        self.data = None                         # @data: the numbers (noisedata.TABLES) its shader reads as data_<name>_
        self.particles = 0                       # @particles: the most particles the filter draws (0: it is no particle filter); the last pass is followed by one instanced draw of them
        self.particle_param = None               # ... and the int parameter that says how many of them there are
        self.sprite = None                       # @sprite: the colour parameter whose picture (a picture, video or compound set on it) is what a particle looks like: sprite_picture(q)
        self.particle_children = None            # ... plus count * this int parameter: sub-particles, each of them born from one of the others
        self.particle_copies = None              # ... times (this int parameter + 1), when each particle is drawn more than once (a trail)

    def socket_type(self, way, name):
        """What socket `name` ("src" for the main input, "" for the main output) of way "in" / "out" carries: one of SOCKET_TYPES."""
        return self.socket_types.get((way, name), "image")

    def key(self):
        got = getattr(self, "_key", None)
        if got is None:
            got = self._key = self._make_key()
        return got

    def _make_key(self):
        return hashlib.sha1((self.code + "|" + str(self.passes) + "|" + ",".join(n for n, _ in self.inputs) + "|" +
                             ",".join(f"{p.name}:{p.type}" for p in self.params)).encode()).hexdigest()


# -- reading filter files ---------------------------------------------------------------------------
PX_TYPES = ("float", "int", "vec2", "vec3")     # what @px can mark
HEADER = re.compile(r"^\s*//\s*@(\w+)[ \t]*(.*?)\s*$")
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _color(text):
    t = text.strip()
    if t.startswith("#") and len(t) in (7, 9):
        v = [int(t[i:i + 2], 16) / 255 for i in range(1, len(t), 2)]
        return v + [1.0] * (4 - len(v))
    parts = [float(x) for x in t.split(",")]
    if len(parts) not in (3, 4):
        raise ValueError(tr("顏色要寫成 #rrggbb 或 #rrggbbaa"))
    return parts + [1.0] * (4 - len(parts))


def _param(rest):
    tok = shlex.split(rest)
    if len(tok) < 3:
        raise ValueError(tr("@param 需要：名稱 型別 預設值"))
    name, typ, default, extra = tok[0], tok[1].lower(), tok[2], tok[3:]
    if not IDENT.match(name) or name in RESERVED:
        raise ValueError(tr("參數名稱不能用「{name}」").format(name=name))
    if typ not in TYPES:
        raise ValueError(tr("參數型別要是 {v}，不是「{typ}」").format(v=tr('、').join(TYPES), typ=typ))
    lo, hi, label = -1000.0, 1000.0, None
    nums = []
    while extra:
        try:
            nums.append(float(extra[0]))
            extra = extra[1:]
        except ValueError:
            break
    if typ == "menu":
        return _menu_param(name, default, extra)
    if typ == "lut":                                 # a .cube file (lut.py): its path; the shader gets <name>_apply(rgb)
        return Param(name, typ, default, 0.0, 0.0, extra[0] if extra else None)
    if len(nums) >= 2:
        lo, hi = nums[0], nums[1]
    if extra:
        label = extra[0]
    if typ == "float":
        d = float(default)
    elif typ == "int":
        d = int(float(default))
    elif typ == "bool":
        d = default.lower() in ("1", "true", "yes", "on")
    elif typ == "color":
        d = _color(default)
    elif typ == "curve":
        d = [float(x) for x in default.split(",")]
        if len(d) != 4 or not (0 <= d[0] <= 1 and 0 <= d[2] <= 1):
            raise ValueError(tr("curve 的預設值要寫成 x1,y1,x2,y2（cubic-bezier 的兩個控制點，x 在 0 - 1）"))
    elif typ == "gradient":
        d = _gradient_default(default)
    else:
        n = 2 if typ == "vec2" else 3
        d = [float(x) for x in default.split(",")]
        if len(d) != n:
            raise ValueError(tr("{typ} 的預設值要寫成 {v}").format(typ=typ, v=','.join('xyz'[:n])))
    return Param(name, typ, d, lo, hi, label)


def _gradient_default(text):
    """`0:#000000,0.5:#ff0000,1:#ffffff`: the colour stops (position 0 - 1: colour) of a gradient parameter."""
    try:
        stops = [[float(a), _color(b)] for a, b in (x.split(":", 1) for x in text.split(","))]
    except ValueError:
        raise ValueError(tr("gradient 的預設值要寫成 位置:顏色,位置:顏色…（例如 0:#000000,1:#ffffff）")) from None
    if len(stops) < 2 or len(stops) > GRADIENT_N or not all(0 <= x[0] <= 1 for x in stops):
        raise ValueError(tr("gradient 要有 2 - {GRADIENT_N} 個色標，位置在 0 - 1").format(GRADIENT_N=GRADIENT_N))
    return sorted(stops, key=lambda x: x[0])


def _menu_param(name, default, extra):
    """`// @param name menu default "A|B|C" ["label"]`: the default is one of the choices, or its
    number (0 is the first)."""
    items = [x.strip() for x in extra[0].split("|")] if extra else []
    if not items or not all(items):
        raise ValueError(tr("menu 要寫出選項，用 | 隔開，例如 \"線性|平滑|銳利\""))
    if len(set(items)) != len(items):
        raise ValueError(tr("menu 的選項重複了"))
    if default not in items:
        try:
            default = items[int(default)]
        except (ValueError, IndexError):
            raise ValueError(tr("menu 的預設值要是其中一個選項（{v}）").format(v=tr('、').join(items))) from None
    return Param(name, "menu", default, 0, len(items) - 1, extra[1] if len(extra) > 1 else None, items)


ENABLE = re.compile(r"^(\w+)\s+(?:(!?)(\w+)|(\w+)\s*(==|!=)\s*(.+))$")


def _enable(rest, params, inputs=(), show=None, word=None):
    """`// @enable target cond`: cond is `flag`, `!flag` (a bool parameter) or `other == A|B`,
    `other != A` (a menu's choices, or numbers)."""
    m = ENABLE.match(rest.strip())
    if not m:
        raise ValueError(tr("@enable 要寫成：參數 條件（例如 size type == Bloom|Fog Glow，或 maximum clamp_on）"))
    target, neg, flag, other, op, vals = m.groups()
    by = {p.name: p for p in params}
    word = word or ("@enable" if show is None else "@show" if "src" not in inputs else "@use")
    name = flag or other
    if target in by:
        into = by[target].show if show is not None else by[target].enable
    elif show is not None and target in inputs:
        into = show.setdefault(target, [])
    else:
        raise ValueError(tr("{word}：沒有叫「{target}」的參數").format(word=word, target=target))
    if name not in by:
        raise ValueError(tr("{word}：沒有叫「{name}」的參數").format(word=word, name=name))
    if flag:
        into.append((name, bool(neg), None))
    else:
        into.append((name, op == "!=", [v.strip() for v in vals.split("|")]))


SHRINK = "shrink_"                 # (the name of a @shrink filter's number, among its values and as a uniform)
SHRINK_MOST = 6


def _pass_list(word):
    """`30-125/6` (every 6th from 30 to 125), `30-35` or `30`: the pass numbers."""
    m = re.fullmatch(r"(\d+)(?:-(\d+)(?:/(\d+))?)?", word)
    if not m:
        raise ValueError(tr("@slot：看不懂「{word}」（要寫 30、30-35 或 30-125/6）").format(word=word))
    first = int(m.group(1))
    return list(range(first, int(m.group(2) or first) + 1, int(m.group(3) or 1)))


SKIP = re.compile(r"^(\d+)(?:\s*-\s*(\d+)(?:/(\d+))?)?\s+(\w+)\s*(==|!=)\s*(.+)$")


def _skip(rest, params, more=()):
    """`// @skip 1-23 type != Bloom`: passes 1 to 23 (`3`: just that one; `30-125/6`: every 6th of them) are not drawn while
    the condition holds (a menu parameter's choices, or numbers, as @enable's; more: names that are no parameter and can be
    asked about too - shrink_ of a filter with @shrink). [(first, last, conditions)]"""
    m = SKIP.match(rest.strip())
    if not m:
        raise ValueError(tr("@skip 要寫成：第幾次（或 起-訖、起-訖/間隔） 參數 == 選項（例如 1-23 type != Bloom）"))
    first, last, step, name, op, vals = m.groups()
    if all(q.name != name for q in params) and name not in more:
        raise ValueError(tr("@skip：沒有叫「{name}」的參數").format(name=name))
    first, last = int(first), int(last if last is not None else first)
    conds = [(name, op == "!=", [v.strip() for v in vals.split("|")])]
    if step:
        return [(i, i, conds) for i in range(first, last + 1, max(1, int(step)))]
    return [(first, max(first, last), conds)]


def enabled(p, values):
    """Whether parameter p does anything with the effect's other values {name: value} (its
    @enable conditions; a menu's value is its choice's name, or its number)."""
    return _holds(p.enable + p.show, values)


def shown(d, name, values):
    """Whether a node of filter d shows the row of input or parameter `name` (its @show conditions, as enabled())."""
    conds = d.input_show.get(name)
    if conds is None:
        conds = next((p.show for p in d.params if p.name == name), [])
    return _holds(conds, values)


def pair_of(d, name, values):
    """The parameter whose box sits on input `name` of filter d with these values: of its @input parameters, the first @show
    lets be seen (the first when none is); None when it has none."""
    alts = getattr(d, "input_alts", {}).get(name) or ([d.input_param[name]] if name in d.input_param else [])
    return next((pn for pn in alts if shown(d, pn, values)), alts[0] if alts else None)


def label_of(d, name, label, values):
    """What input / output / parameter `name` of filter d is called with these values: its first @label whose condition holds,
    else `label`."""
    for conds, said in getattr(d, "labels", {}).get(name, ()):
        if _holds(conds, values):
            return said
    return label


def reads_time(d, values):
    """Whether filter d reads the time with these parameter values {name: value}: its @time conditions (any of them), or
    always when it has none."""
    return not d.time_when or any(_holds(c, values) for c in d.time_when)


def _holds(conds, values):
    for other, negate, want in conds:
        v = values.get(other)
        if want is None:
            ok = bool(v)
        else:
            ok = str(v) in want or (isinstance(v, (int, float)) and not isinstance(v, bool)
                                    and any(_num(w) == v for w in want))
        if ok == negate:
            return False
    return True


def named(d, values):
    """values {name: value} of filter d with each menu's value as its choice's name (a number
    stored for one becomes the name), as enabled() compares them."""
    out = dict(values)
    for p in d.params:
        v = out.get(p.name)
        if p.type == "menu" and isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= int(v) < len(p.items):
            out[p.name] = p.items[int(v)]
    return out


def _num(text):
    try:
        return float(text)
    except ValueError:
        return None


DATA_UNIT = 15                    # the texture unit of a filter's @data (its @input pictures are at 8 and up)
SOCKET_TYPES = ("image", "float", "int", "bool", "vector", "color", "menu", "curve")       # (a node made in Python may say more: "string", "list" - valuenodes.py)       # what a socket can carry (@socket)
SOCKET_LABELS = {"image": "圖像", "float": "數值", "int": "整數", "bool": "布林", "vector": "向量", "color": "顏色", "menu": "選單", "curve": "曲線"}


def parse(text, ref, fallback_name="效果"):
    """FilterDef of a filter file's text. A file with mistakes still gives a FilterDef, with
    `error` set (the panel shows it) so that one bad file never breaks the program."""
    head = {}
    params, error = [], None
    panels, panel, enables, inputs, outputs, relabels = [], None, [], [], [], []
    input_param, alone, skips, steps, bakes, pxs = {}, [], [], [], [], []
    input_alts = {}
    sockets = []
    for line in text.splitlines():
        m = HEADER.match(line)
        if not m:
            continue
        key, rest = m.group(1).lower(), m.group(2)
        try:
            if key == "param":
                p = _param(rest)
                if any(q.name == p.name for q in params):
                    raise ValueError(tr("參數「{name}」重複了").format(name=p.name))
                p.panel = panel
                params.append(p)
            elif key == "panel":                          # the params after it go in a folding panel
                words = shlex.split(rest) if rest.strip() else []
                panel = words[0] if words and words[0] != "-" else None
                if panel and all(n != panel for n, _ in panels):
                    panels.append((panel, "closed" in words[1:]))
            elif key == "source":
                words = shlex.split(rest)
                head["source"] = words[0] if words else ""
                if len(words) > 1:                            # (the same pairing as @input: this parameter's box sits on the row)
                    input_param["src"] = words[1]
                    input_alts["src"] = words[1:]
            elif key == "input":                          # a picture more than src(): input_<name>(uv)
                words = shlex.split(rest)
                if not words or not IDENT.match(words[0]) or words[0] in RESERVED or any(words[0] == n for n, _ in inputs):
                    raise ValueError(tr("@input 要寫：名稱（英文、數字、底線，不重複）[\"顯示名稱\"]"))
                inputs.append((words[0], words[1] if len(words) > 1 else words[0]))
                if len(words) > 2:
                    input_param[words[0]] = words[2]
                    input_alts[words[0]] = words[2:]
            elif key == "output":                         # a picture more than one a node gives: drawn again with output_index = its place
                words = shlex.split(rest)
                if words and words[0] == "-":                 # ("-": the unnamed output among named ones - old links into it, which name none, stay)
                    words[0] = ""
                if not words or not (IDENT.match(words[0]) or words[0] == "") or any(words[0] == n for n, _ in outputs):
                    raise ValueError(tr("@output 要寫：名稱（英文、數字、底線，不重複）[\"顯示名稱\"]"))
                outputs.append((words[0], words[1] if len(words) > 1 else words[0]))
            elif key == "socket":                         # @socket in|out name|- type ["label"]: a socket that carries a value, not a picture
                words = shlex.split(rest)
                if len(words) < 3 or words[0] not in ("in", "out") or words[2] not in SOCKET_TYPES:
                    raise ValueError(tr("@socket 要寫：in 或 out、插槽名稱（- 是主要的）、種類（") + " / ".join(SOCKET_TYPES) + tr("）[\"顯示名稱\"]"))
                sockets.append((words[0], "" if words[1] == "-" and words[0] == "out" else "src" if words[1] == "-" else words[1],
                                words[2], words[3] if len(words) > 3 else None))
            elif key == "particles":                      # @particles most [count param]: particle() / sprite(), drawn as instanced quads over the last pass
                words = rest.split()
                counted = PARTICLE_COUNT.match(words[1]) if len(words) == 2 else None
                if not words or not words[0].isdigit() or not 1 <= int(words[0]) <= MAX_PARTICLES or len(words) > 2 or (len(words) == 2 and not counted):
                    raise ValueError(tr("@particles 要寫：最多幾個粒子（1 到 {MAX_PARTICLES}）[數量參數的名稱，或 名稱*(拖尾參數+1)]").format(MAX_PARTICLES=MAX_PARTICLES))
                head["particles"] = (int(words[0]), *(counted.groups() if counted else (None, None, None)))
            elif key == "sprite":                         # @sprite name: a colour parameter whose picture the particles are drawn with
                head["sprite"] = rest.strip()
            elif key == "data":                           # @data name: numbers worked out on the CPU that the shader reads: data_<name>_ (noisedata.py)
                if rest not in noisedata.TABLES or head.get("data"):
                    raise ValueError(tr("@data 要寫一個：") + " / ".join(noisedata.TABLES))
                head["data"] = rest
            elif key == "shared":
                head["shared"] = True
            elif key == "pixelwise":                      # @pixelwise: each px of the result is made from that px of the picture alone, and nothing stays nothing
                head["pixelwise"] = True
            elif key == "nodes":                          # made for the node editor: not in the filter library or a clip's 新增效果
                head["nodes"] = True
            elif key == "library":                        # @library [category]: a filter of filters/nodes/ that is also an effect of its own (the filter library, 新增效果)
                head["library"] = rest.strip() or True
            elif key == "time":                           # @time cond: it reads the time only while cond holds (read once every @param is known)
                head.setdefault("time", []).append((line, rest))
            elif key == "bake":                           # (read once every @param is known)
                bakes += shlex.split(rest)
            elif key == "alone":
                alone += shlex.split(rest)
            elif key == "skip":                           # (read once every @param is known)
                skips.append((line, rest))
            elif key == "shrink":                         # @shrink expression: see Engine.shrink_of
                head["shrink"] = rest.strip()
            elif key == "jumps":                          # @jumps 1-14 size falloff_size : kind == 閾值 - see Engine._skipped
                m = re.match(r"\s*(\d+)\s*-\s*(\d+)((?:\s+\w+)*)\s*:\s*(\w+)\s*(==|!=)\s*(.+)$", rest)
                if m:
                    head["jumps"] = (int(m.group(1)), int(m.group(2)), m.group(3).split(),
                                     [(m.group(4), m.group(5) == "!=", [v.strip() for v in m.group(6).split("|")])])
            elif key == "step":                           # @step amount name...: the step of those number parameters
                steps.append((line, rest))
            elif key == "px":                             # @px [1080] name...: those numbers are px (read once every @param is known)
                pxs.append((line, rest))
            elif key in ("enable", "show", "use"):         # (read once every @param is known)
                enables.append((line, rest, key))
            elif key == "label":                          # @label name cond "label" (read once every @param is known)
                relabels.append((line, rest))
            elif key in ("filter", "category", "description"):
                head[key] = rest
            elif key == "dynamic":
                head["dynamic"] = rest.strip()
            elif key == "passes":
                head["passes"] = max(1, min(MAX_PASSES, int(rest)))
            elif key == "levels":                         # (read once every @param is known)
                head["levels"] = rest.split()
            elif key == "extras":
                head["extras"] = [None if w == "-" else int(w) for w in rest.split()]
            elif key == "mipmap":                         # @mipmap passes...: those keep smaller copies of their picture (textureLod)
                head.setdefault("mipmaps", []).extend(i for w in rest.split() for i in _pass_list(w))
            elif key == "slot":                           # @slot name passes...: those passes draw into one picture
                words = rest.split()
                if len(words) < 2:
                    raise ValueError(tr("@slot 要寫：名字 第幾次…（例如 a 30-125/6，起-訖/間隔）"))
                head.setdefault("slots", []).append((words[0], [i for w in words[1:] for i in _pass_list(w)]))
            elif key == "precision":
                if rest.lower() not in ("float", "8bit"):
                    raise ValueError(tr("@precision 要寫 float 或 8bit"))
                head["precise"] = rest.lower() == "float"
        except ValueError as exc:
            error = error or f"{line.strip()}\n{exc}"
    for line, rest in steps:
        try:
            words = rest.split()
            by = {p.name: p for p in params}
            if len(words) < 2 or float(words[0]) <= 0 or any(w not in by or by[w].type not in ("float", "vec2", "vec3") for w in words[1:]):
                raise ValueError(tr("@step 要寫：每一步的大小（大於 0）、數字參數的名稱…"))
            for w in words[1:]:
                by[w].step = float(words[0])
        except ValueError as exc:
            error = error or f"{line.strip()}\n{exc}"
    for line, rest in pxs:
        try:
            words = rest.split()
            unit = "canvas"
            if words and words[0] == "1080":
                unit, words = "1080", words[1:]
            by = {p.name: p for p in params}
            if not words or any(w not in by or by[w].type not in PX_TYPES for w in words):
                raise ValueError(tr("@px 要寫：[1080] 以像素為單位的數字參數的名稱…"))
            for w in words:
                by[w].px = unit
        except ValueError as exc:
            error = error or f"{line.strip()}\n{exc}"
    input_show, input_use, labels = {}, {}, {}
    for line, rest in relabels:
        try:
            m = re.match(r'^(.*?)\s+"([^"]*)"\s*$', rest.strip())
            c = ENABLE.match(m.group(1).strip()) if m else None
            if c is None or c.group(4) not in {p.name for p in params} or c.group(5) is None:
                raise ValueError(tr("@label 要寫：名稱 選單 == 選項|選項 \"顯示名稱\""))
            target = "" if c.group(1) == "out" else c.group(1)       # ("out": the one unnamed output)
            labels.setdefault(target, []).append(([(c.group(4), c.group(5) == "!=", [v.strip() for v in c.group(6).split("|")])], m.group(2)))
        except ValueError as exc:
            error = error or f"{line.strip()}\n{exc}"
    for line, rest, kind in enables:
        try:
            _enable(rest, params, [n for n, _ in inputs] + (["src"] if kind != "enable" else []) + ([n or "out" for n, _ in outputs] if kind == "show" else []),
                    input_show if kind == "show" else input_use if kind == "use" else None, "@" + kind)       # (@show: also the main picture and the outputs - "out", the unnamed one)
        except ValueError as exc:
            error = error or f"{line.strip()}\n{exc}"
    if "out" in input_show and any(n == "" for n, _ in outputs):
        input_show[""] = input_show.pop("out")
    skipped = []
    for line, rest in skips:
        try:
            skipped += _skip(rest, params, (SHRINK,) if head.get("shrink") else ())
        except ValueError as exc:
            error = error or f"{line.strip()}\n{exc}"
    for name in bakes:
        if all(q.name != name or q.type not in BAKEABLE for q in params):
            error = error or tr("@bake：「{name}」不是選單、整數或勾選參數").format(name=name)
    for name in alone:
        if all(name != n for n, _ in outputs):
            error = error or tr("@alone：沒有叫「{name}」的 @output").format(name=name)
    levels, level_param, fixed = [], None, []
    words = head.get("levels", [])
    shrink = None
    if head.get("shrink"):
        try:
            shrink = (expr.parse(head["shrink"]), sorted(expr.names(expr.parse(head["shrink"]))))
        except expr.ExprError as exc:
            error = error or f"@shrink {head['shrink']}\n{exc}"
    if shrink is not None:
        level_param = SHRINK
    elif words and not words[-1].rstrip("f").lstrip("-").isdigit():
        level_param = words.pop()
        if not any(q.name == level_param and q.type == "menu" for q in params):
            error = error or tr("@levels：「{level_param}」不是選單參數").format(level_param=level_param)
    try:
        levels = [max(0, int(w.rstrip("f"))) for w in words]
        fixed = [w.endswith("f") for w in words]
    except ValueError:
        error = error or tr("@levels 要寫一串數字（每一次繪製縮小幾次），最後可以接一個選單參數的名字")
    n = head.get("passes", 1)
    if len(levels) > n or any(e is not None and not 0 <= e < i for i, e in enumerate(head.get("extras", []))):
        error = error or tr("@levels 不能比 @passes 多；@extras 只能讀前面的繪製")
    if "particles" in head:
        for pcount in head["particles"][1:]:               # (the names in the count)
            if pcount and not any(q.name == pcount and q.type == "int" for q in params):
                error = error or tr("@particles：「{pcount}」不是整數參數").format(pcount=pcount)
        if head.get("sprite") and not any(q.name == head["sprite"] and q.type == "color" for q in params):
            error = error or tr("@sprite：「{sprite}」不是顏色參數").format(sprite=head['sprite'])
        if not re.search(r"\bparticle\s*\(", text):
            error = error or tr("找不到 particle() 函式")
    elif "effect" not in text:
        error = error or tr("找不到 effect() 函式")
    d = FilterDef(ref, head.get("filter") or fallback_name, text, params, head.get("category", ""),
                  head.get("description", ""), n, error, head.get("precise", False), panels, levels, level_param,
                  head.get("extras", []), fixed)
    d.inputs = inputs
    d.data = head.get("data")
    if d.data and len(inputs) > DATA_UNIT - 8:
        d.error = d.error or tr("@data：@input 最多 {v} 個").format(v=DATA_UNIT - 8)
    d.particles, d.particle_param, d.particle_copies, d.particle_children = head.get("particles", (0, None, None, None))
    d.sprite = head.get("sprite")
    d.input_show = input_show
    d.labels = labels
    d.input_use = input_use
    d.dynamic = head.get("dynamic")
    d.nodes_only = bool(head.get("nodes"))
    d.library = head.get("library")                   # (a node filter that is an effect too: its category there, True for its own)
    d.time_when = []                                  # [[conditions]]: it reads the time while any of them holds (stillspans.py)
    for line, rest in head.get("time", []):
        m = ENABLE.match("_ " + rest.strip())
        name = m and (m.group(3) or m.group(4))
        if not m or all(q.name != name for q in params):
            d.error = d.error or tr("{v}\n@time 要寫成：勾選參數、!勾選參數，或 參數 == 值|值（例如 animated、rate != 0）").format(v=line.strip())
            continue
        d.time_when.append([(name, bool(m.group(2)), None)] if m.group(3) else
                           [(name, m.group(5) == "!=", [v.strip() for v in m.group(6).split("|")])])
    for name, passes in head.get("slots", []):
        for i in passes:
            if not 0 <= i < len(levels):
                error = error or tr("@slot {name}：第 {i} 次不在 @levels 裡").format(name=name, i=i)
            d.slots[i] = name
    for i in head.get("mipmaps", []):
        if not 0 <= i < len(levels) or i in d.slots:
            error = error or tr("@mipmap：第 {i} 次要在 @levels 裡、不能和別次共用圖（@slot）").format(i=i)
        d.mipmaps.add(i)
    d.error = d.error or error
    d.input_param = input_param
    d.input_alts = input_alts
    d.param_input = {pn: iname for iname, alts in input_alts.items() for pn in alts}
    for iname, alts in input_alts.items():
        for pname in alts:
            if not any(q.name == pname and q.type in ("float", "int", "vec2", "vec3", "color") for q in params):     # (a vector / colour input: its fields, as Blender's)
                d.error = d.error or tr("@input {iname}：「{pname}」不是數字參數").format(iname=iname, pname=pname)
    d.outputs = outputs
    d.shared, d.alone, d.skips = head.get("shared", False), alone, skipped
    d.pixelwise = bool(head.get("pixelwise")) and d.passes == 1
    d.jumps = head.get("jumps")
    d.shrink = shrink
    d.bakes = bakes
    d.src_label = head.get("source") or d.src_label
    for way, name, kind, label in sockets:
        d.socket_types[(way, name)] = kind
        if way == "in" and name == "src":
            d.src_label = label or (d.src_label if head.get("source") else SOCKET_LABELS[kind])
        elif way == "out" and name == "":
            d.out_label = label or SOCKET_LABELS[kind]
        elif way == "out" and label:
            d.outputs = [(n, label if n == name else l) for n, l in d.outputs]
    return d


_cache = {}
generation = 0                    # counts the filter files read (again): a frame drawn before may look different now (framecache.py)


STAT_EVERY = 0.5                  # (s: a filter file is looked at for changes this often at most - the node editor asks for the same few hundred every paint)


def _file_def(path, ref, fallback):
    now = time.monotonic()
    hit = _cache.get(path)
    if hit and now - hit[2] < STAT_EVERY:
        return hit[1]
    try:
        st = os.stat(path)
    except OSError:
        return FilterDef(ref, fallback, "", error=tr("找不到效果檔案"))
    key = (path, st.st_mtime_ns, st.st_size)
    if hit and hit[0] == key:
        _cache[path] = (key, hit[1], now)
        return hit[1]
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        d = FilterDef(ref, fallback, "", error=tr("讀不到檔案：{exc}").format(exc=exc))
    else:
        d = parse(text, ref, fallback)
    global generation
    generation += 1
    _cache[path] = (key, d, now)
    return d


GRAPH = "nodes:graph"            # the filter of an effect that is a node graph (nodegraph.py; e["graph"])
GRAPH_DEF = FilterDef(GRAPH, "節點效果", "", category="節點", description="用節點編輯器組出來的效果")
PATHFX = "nodes:pathfx"          # the filter of a 路徑效果: a node graph of path nodes (e["graph"], graph["path"]) that changes the outline of a shape clip before it is drawn
PATHFX_DEF = FilterDef(PATHFX, N_("路徑效果"), "", category="節點", description=N_("用路徑節點改形狀的輪廓"))
TEXTFX = "nodes:text"            # the "filter" of a text's own nodes (textnodes.py; text["nodes"]): words in, words out - never one of a clip's effects
PATH_PRESETS = (                 # (key, name, [(path node, its parameters)]): 路徑效果 made up already, in the path effect menu's 預設 (nodes:pathfx:@key)
    ("hand", N_("手繪抖動"), [("noise", {"amount": 6.0, "size": 40.0})]),
    ("brush", N_("毛筆線"), [("inked", {"w0": 2.0, "wmid": 24.0, "w1": 0.0, "peak": 40.0})]),
    ("neon", N_("霓虹線"), [("inked", {"w0": 14.0, "wmid": 14.0, "w1": 14.0, "color1": [0.0, 1.0, 1.0, 1.0], "colormid": [1.0, 0.2, 0.9, 1.0],
                                      "color2": [0.2, 0.4, 1.0, 1.0], "steps": 80})]),
    ("sketch", N_("手繪筆觸"), [("noise", {"amount": 5.0, "size": 30.0}), ("inked", {"w0": 3.0, "wmid": 14.0, "w1": 3.0, "peak": 50.0,
                                                                         "color1": [0.95, 0.95, 0.95, 1.0], "colormid": [0.95, 0.95, 0.95, 1.0], "color2": [0.95, 0.95, 0.95, 1.0]})]),
    ("flower", N_("圓鼓鼓的花"), [("bulge", {"amount": 60.0})]),
    ("star", N_("尖角的星"), [("bulge", {"amount": -60.0})]),
    ("swirl", N_("旋渦"), [("twist", {"angle": 180.0})]),
    ("lace", N_("花邊"), [("wave", {"amplitude": 8.0, "wavelength": 40.0})]),
    ("ripples", N_("一圈一圈"), [("ripple", {"count": 6, "step": 15.0, "width": 3.0})]),
    ("soft", N_("圓潤的角"), [("round", {"radius": 60.0})]),
    ("fly", N_("逐字飛入"), [("stagger", {"progress": 50.0, "spread": 80.0, "move": [0.0, -60.0], "opacity": 0.0})]),
    ("jumble", N_("每個字各歪各的"), [("random", {"turn": 10.0, "move": [6.0, 6.0], "hue": 40.0})]),
    ("scribble", N_("塗鴉填色"), [("scribble", {})]),
    ("dashed", N_("虛線框"), [("dash", {})]),
    ("arc", N_("弧形彎曲"), [("warp", {"style": "弧形", "bend": 40.0})]),
    ("flag", N_("旗子"), [("warp", {"style": "旗形", "bend": 30.0})]),
    ("fisheye", N_("魚眼鼓起"), [("warp", {"style": "魚眼", "bend": 50.0})]),
    ("gear", N_("齒輪邊"), [("zigzag", {"size": 10.0, "spacing": 24.0})]),
    ("cushion", N_("軟墊"), [("smooth", {"amount": 100.0})]),
    ("tiles", N_("磚牆圖案"), [("tile", {"layout": "磚塊（橫排錯開）", "columns": 6, "rows": 6, "scale": 30.0, "gap": [8.0, 8.0]})]),
    ("petals", N_("十六瓣花"), [("subdivide", {"times": 2}), ("bulge", {"amount": 60.0})]),
)
GRAPHS = (GRAPH, PATHFX)         # the effects that are node graphs of one kind or the other
EDITED = GRAPHS + (TEXTFX,)      # what the node editor's commands work on


_paths = {}                       # ref -> (file path, name when the file has none)
# filters merged into another: the [Blender] Texture filters were the node editor's textures twice over (filters/nodes/tex_*).
# A clip or graph that has one draws the other; parameters of other names are at their defaults
MERGED = {"blender_tex_" + k: "nodes/tex_" + k for k in ("brick", "checker", "gradient", "magic", "noise", "voronoi", "wave", "white_noise")}


_registered = {}                  # ref -> FilterDef of the nodes made in Python (register): worked out on the CPU, they draw no picture


def register(d):
    """Make d (a FilterDef with ref "builtin:nodes/<name>" and no shader) a node of the node editor that is worked out on the CPU
    alone (valuenodes.py: the string nodes…): it is found by get(), listed by builtin_refs(nodes=True), and never compiled or drawn."""
    d.cpu_only = True
    d.nodes_only = True
    if not d.code:
        d.code = DEFAULT_EFFECT                           # (should anything draw it all the same: the picture as it came)
    _registered[d.ref] = d
    return d


def is_cpu_only(ref):
    return ref in _registered


def get(ref):
    """FilterDef of "builtin:name" or of a filter file's path."""
    if ref == GRAPH:
        return GRAPH_DEF
    if ref == PATHFX:
        return PATHFX_DEF
    got = _registered.get(ref)
    if got is not None:
        return got
    got = _paths.get(ref)
    if got is None:
        if len(_paths) > 4096:
            _paths.clear()
        if ref.startswith(BUILTIN):
            name = MERGED.get(ref[len(BUILTIN):], ref[len(BUILTIN):])
            got = (os.path.join(PKG, name + ".glsl"), name)
        else:
            got = (ref, os.path.splitext(os.path.basename(ref))[0])
        _paths[ref] = got
    return _file_def(got[0], ref, got[1])


_special = {}


def for_node(node):
    """FilterDef of a filter node: its file's, or - for a filter that says @dynamic - one made from the node's own items
    (the Menu Switch's options, named and counted by the user): the generator of dynamic.py writes the filter text."""
    d = get(node["ref"])
    variant = getattr(d, "variant", None)                 # (a node made in Python whose sockets are the node's own: valuenodes.py)
    if variant is not None:
        return variant(node)
    if not d.dynamic:
        return d
    from . import dynamic
    items = dynamic.items_of(node, d.dynamic)
    key = (node["ref"], d.dynamic, tuple(items))
    got = _special.get(key)
    if got is None:
        if len(_special) > 256:
            _special.clear()
        got = _special[key] = parse(dynamic.generate(d.dynamic, items), node["ref"], d.name)
    return got


def def_of(e):
    """FilterDef of effect e: its filter's, or for a node graph one whose parameters are those of its nodes."""
    if e["filter"] in (GRAPH, TEXTFX) and "graph" in e:
        from . import nodegraph
        return nodegraph.virtual_def(e)
    return get(e["filter"])


_library_cats = {}


def _library_category(ref):
    """The category a node filter has in the effect library (its @library), None if it is not an effect: read from the file's text, so the lists are made without compiling every node."""
    if ref not in _library_cats:
        path = os.path.join(PKG, ref[len(BUILTIN):] + ".glsl")
        got = None
        with open(path, encoding="utf-8") as f:
            for line in f:
                if not line.startswith("//"):
                    break
                m = re.match(r"//\s*@library\b\s*(.*)", line)
                if m:
                    got = m.group(1).strip() or ""
                    break
        _library_cats[ref] = got
    return _library_cats[ref]


def library_category(d):
    """The category of filter d in the effect lists: a node filter's @library one if it says, else its own."""
    return d.library if isinstance(getattr(d, "library", None), str) and d.library else d.category


def builtin_refs(nodes=False):
    """Refs of the built-in filters, in the order the menus list them; the ones made for the node editor (@nodes) too
    with nodes (the node editor's lists), not in the filter library. A clip that has one keeps it: the ref still works."""
    out = []
    for path in sorted(glob.glob(os.path.join(PKG, "*.glsl"))):
        name = os.path.splitext(os.path.basename(path))[0]
        if not name.startswith("_") and (nodes or not getattr(get(BUILTIN + name), "nodes_only", False)):
            out.append(BUILTIN + name)
    for path in sorted(glob.glob(os.path.join(PKG, "nodes", "*.glsl"))):       # (the node filters that are effects too: @library)
        ref = BUILTIN + "nodes/" + os.path.splitext(os.path.basename(path))[0]
        if _library_category(ref) is not None:
            out.append(ref)
    if nodes:
        out += list(_registered)
    return sorted(out, key=lambda r: (library_category(get(r)), get(r).name))


def default_params(d):
    return {p.name: (list(p.default) if isinstance(p.default, list) else p.default) for p in d.params}


def new_effect(ref, effect_id):
    """A new effect entry for a clip: {id, filter, enabled, params}; an optional "mix" (0 - 1,
    may be keyframed: 混合程度) blends the result with the picture it was given, 1 when absent."""
    if ref.startswith(PATHFX + ":"):             # a 路徑效果 made up already: one path node (the 新增效果 menu's: 波浪, 圓角...) or a 預設's chain
        from . import nodegraph
        what = ref.split(":", 2)[2]
        preset = next((p for p in PATH_PRESETS if "@" + p[0] == what), None)
        chain = preset[2] if preset else [(what, {})]
        e = new_effect(PATHFX, effect_id)
        g = e["graph"]
        g["links"] = []
        last, x = "input", -300.0
        g["nodes"]["input"]["x"], g["nodes"]["output"]["x"] = x, 300.0 + 220.0 * (len(chain) - 1)
        for i, (op, _set) in enumerate(chain):
            nid = nodegraph.add_node(g, {"type": nodegraph.SOURCE, "kind": nodegraph.VECTOR, "op": op}, 220.0 * i - 60.0, 0.0, base=op)
            nodegraph.connect(g, last, nid, nodegraph.vecop_sockets(g["nodes"][nid])[0])
            last = nid
        nodegraph.connect(g, last, "output", "src")
        e["params"].update(nodegraph.default_params(g))
        for (op, values), nid in zip(chain, [n for n in nodegraph.ordered(g) if nodegraph.is_vecop(g["nodes"][n])]):
            e["params"].update({nodegraph.param_key(nid, k): v for k, v in values.items()})
        e["name"] = preset[1] if preset else dict(nodegraph.VECOPS).get(what, what)
        pid = nodegraph.add_node(g, {"type": nodegraph.PARAMS}, -60.0, -260.0, base="params")     # (the panel shows only what a 參數輸入 gives: these start with all their nodes' settings)
        for nid in [n for n in nodegraph.ordered(g) if nodegraph.is_vecop(g["nodes"][n])]:
            for q in nodegraph.vecop_def(g["nodes"][nid]).params:
                if q.name == "edits":
                    continue
                try:
                    nodegraph.expose(g, e["params"], pid, nid, nodegraph.PARAM + q.name, e.get("sources"))
                except nodegraph.GraphError:
                    pass
        return e
    d = get(ref)
    params = default_params(d)
    for p in d.params:
        if p.name == "seed" and p.type in ("float", "int") and p.hi > p.lo:
            stamp = time.time_ns() / 1_000_000_000
            seed = p.lo + (stamp % (p.hi - p.lo))
            params[p.name] = round(seed) if p.type == "int" else seed
    e = {"id": effect_id, "filter": ref, "enabled": True, "params": params}
    if ref == GRAPH:                             # (nodegraph.py)
        from . import nodegraph
        e["graph"] = nodegraph.new_graph()
        e["params"].update(nodegraph.default_params(e["graph"]))
    elif ref == PATHFX:                          # (a graph of path nodes: nothing in it is a picture)
        from . import nodegraph
        e["graph"] = nodegraph.new_graph(path=True)
    return e


def mix_at(e, t):
    """How much of effect e's result shows at clip time t (0 - 1: its 混合程度)."""
    return min(1.0, max(0.0, float(curves.value(e.get("mix", 1.0), t))))


def words(d, text):
    """Text of filter d (its name, category, a panel, parameter or choice) as the interface shows
    it: translated for the built-in filters, a user's own file as written. A node effect's
    parameters are named by the user and its nodes; only its own name is translated."""
    if not text or d.ref.endswith(".glsl") or (d.ref in GRAPHS and text not in (d.name, d.category, d.description)):
        return text
    if d.ref in GRAPHS:
        return tr(text, "filter")
    if text == d.name and known(text, "fxname"):               # (a name that is another's word: 暗角 the effect is not the CRT's 暗角)
        return tr(text, "fxname")
    if not d.ref.startswith(BUILTIN):                       # one nodegraph.py makes (a text node ...): "node|..." (its 中 is Middle)
        return tr(text, "node")
    if d.ref.startswith(BUILTIN + "nodes/") and known(text, "nodes"):      # a node filter's own: 裁切's 高 is a height, not "high"
        return tr(text, "nodes")
    return tr(text, "filter")


def label(ref):
    return get(ref).name


def menu_index(p, v):
    """Index of choice v of menu parameter p (a choice that is not there, or what is not a number: the default's). A number past
    the ends is the first or the last, an infinite one too."""
    if isinstance(v, str) and v in p.items:
        return p.items.index(v)
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v:
        return int(round(min(max(v, 0), len(p.items) - 1)))         # (kept inside first: an infinite number cannot be rounded)
    return p.items.index(p.default) if p.default in p.items else 0          # (no usable default: the first choice)


INT_LEAST, INT_MOST = -2 ** 31, 2 ** 31 - 1      # the whole numbers a shader holds


def past_all(p, v):
    """What whole-number parameter p is for v, a number no whole number stands for: the largest it goes to for plus infinity, the
    smallest for minus infinity (no further than a shader's whole numbers: a user's filter may say `inf`), its default for what is
    not a number."""
    if v != v:
        return int(round(p.default))
    if v > 0:
        return math.floor(p.hi) if p.hi <= INT_MOST else INT_MOST          # (a range that is not a number: the shader's too)
    return math.ceil(p.lo) if p.lo >= INT_LEAST else INT_LEAST


def whole_uniform(p, v):
    """v as the shader's whole number for parameter p. One its 32 bits do not hold is as an infinite one (past_all); any other
    stays, past the parameter's range too."""
    n = int(round(v)) if math.isfinite(v) else None
    return n if n is not None and INT_LEAST <= n <= INT_MOST else past_all(p, v)


def finite(p, v):
    """What parameter p (a number, or two or three of them: a list) is for v, for what cannot draw an infinite number or one that is not a
    number: the largest it goes to, the smallest or its default, each of several numbers by itself. Any other number stays, past the
    parameter's range too."""
    if p.type in ("vec2", "vec3"):
        return [_finite(x, d, p.lo, p.hi) for x, d in zip(v, p.default)]
    if p.type == "int":
        return v if math.isfinite(v) else past_all(p, v)
    return _finite(v, p.default, p.lo, p.hi)


def _finite(v, default, lo, hi):
    return v if math.isfinite(v) else default if v != v else hi if v > 0 else lo


GRADIENT_N = 32                  # most colour stops a gradient parameter has (Blender's colour ramp has as many)
CURVE_N = 128                    # a curve parameter reaches the shader as this many samples


def curve_keys(v):
    """The keys [[x, y, left dx, left dy, right dx, right dy], ...] (x from 0 to 1, as the
    keyframe editor's, handles as offsets) of a curve parameter's value: a list of keys, or the
    four numbers of a cubic-bezier (x1, y1, x2, y2); an empty or unusable one is a straight line."""
    try:
        if isinstance(v, (list, tuple)) and len(v) == 4 and not isinstance(v[0], (list, tuple)):
            x1, y1, x2, y2 = (float(a) for a in v)
            return [[0.0, 0.0, 0.0, 0.0, x1, y1], [1.0, 1.0, x2 - 1.0, y2 - 1.0, 0.0, 0.0]]
        keys = [[float(a) for a in k][:6] for k in v]
        if keys and all(len(k) == 6 for k in keys):
            return sorted(keys, key=lambda k: k[0])
    except (TypeError, ValueError):
        pass
    return [[0.0, 0.0, 0.0, 0.0, 0.0, 0.0], [1.0, 1.0, 0.0, 0.0, 0.0, 0.0]]


def gradient_stops(v):
    """The stops [[position, [r, g, b, a]], ...] (positions 0 - 1, in order, up to GRADIENT_N) of a gradient
    parameter's value; an empty or unusable one is black to white."""
    try:
        stops = [[min(1.0, max(0.0, float(x))), [min(1.0, max(0.0, float(a))) for a in (list(c) + [1.0])[:4]]]
                 for x, c in v][:GRADIENT_N]
        if len(stops) >= 1 and all(len(c) == 4 for _x, c in stops):
            return sorted(stops, key=lambda s: s[0])
    except (TypeError, ValueError):
        pass
    return [[0.0, [0.0, 0.0, 0.0, 1.0]], [1.0, [1.0, 1.0, 1.0, 1.0]]]


def gradient_color(stops, x, interp=2, mode=0, hue=0):
    """The colour [r, g, b, a] of gradient `stops` at x (0 - 1) as gradient_eval() of the shader gives it (interp 0 ease,
    1 cardinal, 2 linear, 3 b-spline, 4 constant; mode 0 rgb, 1 hsv, 2 hsl; hue 0 near, 1 far, 2 clockwise, 3 counter-
    clockwise): what a node's picture of a gradient draws."""
    import colorsys
    p = [s[0] for s in stops]
    c = [list(s[1]) for s in stops]
    n = len(stops)
    x = min(1.0, max(0.0, x))
    if n < 2:
        return c[0]
    if mode != 0:
        interp = 2
    spline = interp in (1, 3)
    a = 0
    while a < n and p[a] <= x:
        a += 1
    if (a == n or a == 0) and not spline:
        return c[n - 1] if a == n else c[0]
    if a == 0:
        l = pl = c[0]; lp = 0.0; r = c[0]; rp = p[0]; nr = c[1]
    elif a == n:
        if p[n - 1] >= 1.0:
            l = c[n - 2]; lp = p[n - 2]; r = nr = c[n - 1]; rp = p[n - 1]; pl = c[max(n - 3, 0)]
        else:
            l = c[n - 1]; lp = p[n - 1]; r = nr = c[n - 1]; rp = 1.0; pl = c[n - 2]
    else:
        l = c[a - 1]; lp = p[a - 1]; r = c[a]; rp = p[a]
        pl = l if a < 2 else c[a - 2]
        nr = r if a >= n - 1 else c[a + 1]
    u = (x - lp) / (rp - lp) if rp > lp else 0.0
    if interp == 4:
        return l
    if interp == 0:
        u = u * u * (3.0 - 2.0 * u)
    if spline:
        u2, u3 = u * u, u * u * u
        if interp == 1:
            w = (-0.71 * u3 + 1.42 * u2 - 0.71 * u, 1.29 * u3 - 2.29 * u2 + 1.0, -1.29 * u3 + 1.58 * u2 + 0.71 * u, 0.71 * u3 - 0.71 * u2)
        else:
            w = (-u3 / 6.0 + 0.5 * u2 - 0.5 * u + 1.0 / 6.0, 0.5 * u3 - u2 + 2.0 / 3.0, -0.5 * u3 + 0.5 * u2 + 0.5 * u + 1.0 / 6.0, u3 / 6.0)
        return [min(1.0, max(0.0, pl[i] * w[0] + l[i] * w[1] + r[i] * w[2] + nr[i] * w[3])) for i in range(4)]
    if mode == 0:
        return [l[i] + (r[i] - l[i]) * u for i in range(4)]
    conv = colorsys.rgb_to_hsv if mode == 1 else lambda *q: colorsys.rgb_to_hls(*q)
    back = colorsys.hsv_to_rgb if mode == 1 else lambda h, s_, l_: colorsys.hls_to_rgb(h, l_, s_)

    def split(col):                                     # (hue, saturation, value / lightness)
        if mode == 1:
            return colorsys.rgb_to_hsv(*col[:3])
        h, lt, s_ = colorsys.rgb_to_hls(*col[:3])
        return h, s_, lt
    x1, x2 = split(l), split(r)
    h1, h2 = x1[0], x2[0]
    d = h2 - h1
    if hue == 0:
        if d > 0.5: h1 += 1.0
        elif d < -0.5: h2 += 1.0
    elif hue == 1:
        if 0.0 < d < 0.5: h1 += 1.0
        elif d <= 0.0 and d > -0.5: h2 += 1.0
    elif hue == 2:
        if h2 < h1: h2 += 1.0
    elif h1 < h2:
        h1 += 1.0
    h = (h1 + (h2 - h1) * u) % 1.0
    s_ = x1[1] + (x2[1] - x1[1]) * u
    v = x1[2] + (x2[2] - x1[2]) * u
    rgb = colorsys.hsv_to_rgb(h, s_, v) if mode == 1 else colorsys.hls_to_rgb(h, v, s_)
    return [rgb[0], rgb[1], rgb[2], l[3] + (r[3] - l[3]) * u]


def gradient_uniforms(v):
    """(positions padded to GRADIENT_N, colours padded to GRADIENT_N x 4 flat, how many) for the shader."""
    st = gradient_stops(v)
    pos = [s[0] for s in st] + [1.0] * (GRADIENT_N - len(st))
    col = [a for s in st for a in s[1]] + list(st[-1][1]) * (GRADIENT_N - len(st))
    return tuple(pos), tuple(col), len(st)


_curve_memo = {}                 # (keys, n) -> samples: a curve is sampled again for every frame it is drawn (~0.7 ms each)


def curve_samples(v, n=CURVE_N):
    """n samples of a curve parameter's value from x = 0 to 1 (the keyframe editor's curve: the value
    holds before its first key and after its last)."""
    keys = curve_keys(v)
    memo = (tuple(tuple(k) for k in keys), n)
    got = _curve_memo.get(memo)
    if got is None:
        u = 1_000_000
        param = {"keys": [[k[0] * u, k[1], k[2] * u, k[3], k[4] * u, k[5]] for k in keys]}
        got = tuple(float(curves.value(param, u * i / (n - 1))) for i in range(n))
        if len(_curve_memo) >= 512:
            _curve_memo.clear()
        _curve_memo[memo] = got
    return got


def uniform_value(p, stored, t):
    """The value to give the shader for parameter p (stored: a number / list / curve; a menu
    stores the name of its choice)."""
    v = curves.value(stored if stored is not None else p.default, t)
    if p.type == "menu":
        return menu_index(p, v)
    if p.type in ("string", "lut"):
        return "" if v is None else str(v)
    if p.type == "float":
        return float(v)
    if p.type == "int":
        return whole_uniform(p, v)
    if p.type == "bool":
        return bool(v)
    if p.type == "color":
        v = list(v) + [1.0] * (4 - len(v))
        return tuple(float(x) for x in v[:4])
    if p.type == "curve":
        return curve_samples(v)
    if p.type == "gradient":
        return gradient_uniforms(v)
    n = 3 if p.type == "vec3" else 2
    v = list(v) + [0.0] * (n - len(v))
    return tuple(float(x) for x in v[:n])


def by_place(d):
    """Whether filter d reads pixels by their place on the card, so that it cannot work on a picture whose frame is only a part of
    it (Engine.overscan) - unless it minds that itself (ov_margin_px)."""
    code = d.code or ""
    return "ov_margin_px" not in code and ("gl_FragCoord" in code or bool(_PICTURE_FETCH.search(code)))


_PICTURE_FETCH = re.compile(r"texelFetch\s*\(\s*(?:source|original_|extra_|inp_\w+)\b")        # (not a filter's own table: @data)


# -- the shader -------------------------------------------------------------------------------------
PRELUDE = """#version 330
uniform sampler2D source;
uniform sampler2D original_;
uniform vec2 resolution;
uniform float time;
uniform float progress;
uniform int frame;
uniform float scale;
uniform int pass_index;
uniform int output_index;
uniform int shrink_;                                // (@shrink: how many more times the @levels passes are halved now)
uniform sampler2D extra_;
uniform vec2 pass_px;
uniform vec2 src_px;
uniform vec2 extra_px;
uniform vec2 ov_scale;                              // (a node effect's 延伸範圍, the preview's 畫布外: the pictures are bigger than the frame; uv still runs 0 - 1 over the frame)
uniform vec2 ov_off;
uniform mat4 scene_m;                               // (a particle system in a 3D 場景: its own space to the scene camera's, and that camera's focal length in px - 0: not in one)
uniform float scene_f;
uniform vec2 scene_z;                               // (and the stretch of depth - the camera's z, px - whose particles it draws)
uniform bool obj_on_;                               // (an effect on a clip: obj_m_ takes this picture's uv to the uv of the clip's own frame -
uniform mat3 obj_m_;                                //  0 - 1 over its box, y down, as the preview's handles have it -, obj_inv_ back, obj_px_ the
uniform mat3 obj_inv_;                              //  box's size in canvas px before the clip's scale; off a clip the frame is the picture's own)
uniform vec2 obj_px_;
vec2 ov_(vec2 uv) { return clamp(uv * ov_scale + ov_off, 0.0, 1.0); }
// the clip's own frame: obj_uv(uv) where this pixel is on it, frame_uv(p) where a point of it is on this picture, obj_px() its size
// (canvas px), obj_center() where its middle is. Off a clip (an effect clip, a node graph's preview) they are the picture's own
vec2 obj_uv(vec2 uv) { if (!obj_on_) return uv; vec3 q = obj_m_ * vec3(uv, 1.0); return q.xy / q.z; }
vec2 frame_uv(vec2 p) { if (!obj_on_) return p; vec3 q = obj_inv_ * vec3(p, 1.0); return q.xy / q.z; }
vec2 obj_px() { return obj_on_ ? obj_px_ : resolution; }
vec2 obj_center() { return frame_uv(vec2(0.5)); }
// a direction v (canvas px, y down) on the clip's own frame, as it lies on the picture: turned (and flipped) as the clip is, as long
vec2 obj_turn(vec2 v) {
    if (!obj_on_ || dot(v, v) == 0.0) return v;
    vec2 w = (frame_uv(vec2(0.5) + v / obj_px()) - obj_center()) * resolution;
    return dot(w, w) > 0.0 ? normalize(w) * length(v) : v;
}
// whether a uv has a picture under it: the frame, and with 延伸範圍 the margin round it (what a transform may bring into the frame)
bool in_picture(vec2 uv) {
    vec2 lo = -ov_off / ov_scale, hi = (1.0 - ov_off) / ov_scale;
    return all(greaterThanEqual(uv, lo)) && all(lessThanEqual(uv, hi));
}
// gl_FragCoord.xy, counted from the frame's corner (a random seed for each pixel that stays with the picture)
uniform vec2 ov_dst_scale;
uniform vec2 ov_dst_off;
#ifndef VERTEX_STAGE
vec2 frame_px_() { return gl_FragCoord.xy - floor(ov_dst_off / ov_dst_scale * pass_px + 0.5); }
#endif
// the margin in texels (src_px: the frame's)
ivec2 ov_margin_px() { return ivec2(floor(ov_off / ov_scale * src_px + 0.5)); }
%(params)s
in vec2 uv_;
out vec4 fragColor;
uniform bool src_on_;
bool has_src() { return src_on_; }
// limit8(): a limit only an 8-bit picture has. It holds when the result goes into 8 bits (an effect on a clip); into a node graph's
// float pictures the value passes as it is (a node's colour can be more than 1 or less than 0). hi: the most (the alpha, say)
uniform bool out8_;
float limit8(float v) { return out8_ ? clamp(v, 0.0, 1.0) : v; }
vec3 limit8(vec3 v) { return out8_ ? clamp(v, 0.0, 1.0) : v; }
float limit8(float v, float hi) { return out8_ ? clamp(v, 0.0, hi) : v; }
vec3 limit8(vec3 v, float hi) { return out8_ ? clamp(v, 0.0, hi) : v; }
vec4 src(vec2 uv) { return texture(source, ov_(uv)); }
vec4 original(vec2 uv) { return texture(original_, ov_(uv)); }
vec4 extra(vec2 uv) { return texture(extra_, ov_(uv)); }
vec4 unpremultiply(vec4 c) { return c.a > 0.0 ? vec4(c.rgb / c.a, c.a) : vec4(0.0); }
vec4 premultiply(vec4 c) { return vec4(c.rgb * c.a, c.a); }
// a curve parameter: its y at x (0 - 1), between its samples
float curve_ease(float c[128], float x) {
    float f = clamp(x, 0.0, 1.0) * float(127);
    int i = int(floor(f));
    return mix(c[i], c[min(i + 1, 127)], f - float(i));
}
// a gradient parameter (name_p positions, name_c colours, name_n how many): its colour at x (0 - 1), as Blender's
// colour ramp gives it. interp 0 ease, 1 cardinal, 2 linear, 3 b-spline, 4 constant; mode 0 rgb, 1 hsv, 2 hsl;
// hue (hsv / hsl): 0 near, 1 far, 2 clockwise, 3 counter-clockwise. Straight (not premultiplied) colours
vec3 gradient_hsv_(vec3 c) {
    float mx = max(c.r, max(c.g, c.b)), mn = min(c.r, min(c.g, c.b)), d = mx - mn, h = 0.0;
    if (d > 0.0) {
        if (mx == c.r) h = (c.g - c.b) / d; else if (mx == c.g) h = 2.0 + (c.b - c.r) / d; else h = 4.0 + (c.r - c.g) / d;
        h /= 6.0; if (h < 0.0) h += 1.0;
    }
    return vec3(h, mx > 0.0 ? d / mx : 0.0, mx);
}
vec3 gradient_hsl_(vec3 c) {
    float mx = max(c.r, max(c.g, c.b)), mn = min(c.r, min(c.g, c.b)), d = mx - mn, l = (mx + mn) * 0.5, h = 0.0, s = 0.0;
    if (d > 0.0) {
        s = l <= 0.5 ? d / (mx + mn) : d / (2.0 - mx - mn);
        if (mx == c.r) h = (c.g - c.b) / d; else if (mx == c.g) h = 2.0 + (c.b - c.r) / d; else h = 4.0 + (c.r - c.g) / d;
        h /= 6.0; if (h < 0.0) h += 1.0;
    }
    return vec3(h, s, l);
}
vec3 gradient_from_hsv_(vec3 c) {
    vec3 k = clamp(abs(fract(c.x + vec3(0.0, 2.0 / 3.0, 1.0 / 3.0)) * 6.0 - 3.0) - 1.0, 0.0, 1.0);
    return c.z * mix(vec3(1.0), k, c.y);
}
vec3 gradient_from_hsl_(vec3 c) {
    vec3 k = clamp(abs(fract(c.x + vec3(0.0, 2.0 / 3.0, 1.0 / 3.0)) * 6.0 - 3.0) - 1.0, 0.0, 1.0);
    float ch = (1.0 - abs(2.0 * c.z - 1.0)) * c.y;
    return (k - 0.5) * ch + c.z;
}
vec4 gradient_blend_(vec4 a, vec4 b, float f, int mode, int hue) {
    if (mode == 0) return mix(a, b, f);
    vec3 x = mode == 1 ? gradient_hsv_(a.rgb) : gradient_hsl_(a.rgb), y = mode == 1 ? gradient_hsv_(b.rgb) : gradient_hsl_(b.rgb);
    float h1 = x.x, h2 = y.x, d = h2 - h1;
    if (hue == 0) { if (d > 0.5) h1 += 1.0; else if (d < -0.5) h2 += 1.0; }
    else if (hue == 1) { if (d > 0.0 && d < 0.5) h1 += 1.0; else if (d <= 0.0 && d > -0.5) h2 += 1.0; }
    else if (hue == 2) { if (h2 < h1) h2 += 1.0; }
    else { if (h1 < h2) h1 += 1.0; }
    vec3 m = vec3(fract(mix(h1, h2, f)), mix(x.yz, y.yz, f));
    return vec4(mode == 1 ? gradient_from_hsv_(m) : gradient_from_hsl_(m), mix(a.a, b.a, f));
}
vec4 gradient_eval(float p[32], vec4 c[32], int n, float x, int interp, int mode, int hue) {
    x = clamp(x, 0.0, 1.0);
    if (n < 2) return c[0];
    if (mode != 0) interp = 2;                                 // (hsv / hsl: always linear, as Blender's)
    bool spline = interp == 1 || interp == 3;
    int a = 0;                                                // the first stop after x
    for (int i = 0; i < 32; i++) a += (i < n && p[i] <= x) ? 1 : 0;   // (stops are in order: the same count a loop to the first later one gives)
    if (a == n && !spline) return c[n - 1];
    if (a == 0 && !spline) return c[0];
    vec4 l, r, pl, nr;                                        // the segment's left and right, and the stops outside them
    float lp, rp;
    if (a == 0) { l = pl = c[0]; lp = 0.0; r = c[0]; rp = p[0]; nr = c[1]; }
    else if (a == n) {
        if (p[n - 1] >= 1.0) { l = c[n - 2]; lp = p[n - 2]; r = nr = c[n - 1]; rp = p[n - 1]; pl = c[max(n - 3, 0)]; }
        else { l = c[n - 1]; lp = p[n - 1]; r = nr = c[n - 1]; rp = 1.0; pl = c[n - 2]; }
    } else { l = c[a - 1]; lp = p[a - 1]; r = c[a]; rp = p[a]; pl = a < 2 ? l : c[a - 2]; nr = a >= n - 1 ? r : c[a + 1]; }
    float u = rp > lp ? (x - lp) / (rp - lp) : 0.0;
    if (interp == 4) return l;
    if (interp == 0) u = u * u * (3.0 - 2.0 * u);
    if (spline) {
        float u2 = u * u, u3 = u2 * u;
        vec4 w = interp == 1 ? vec4(-0.71 * u3 + 1.42 * u2 - 0.71 * u, 1.29 * u3 - 2.29 * u2 + 1.0, -1.29 * u3 + 1.58 * u2 + 0.71 * u, 0.71 * u3 - 0.71 * u2)
                             : vec4(-u3 / 6.0 + 0.5 * u2 - 0.5 * u + 1.0 / 6.0, 0.5 * u3 - u2 + 2.0 / 3.0, -0.5 * u3 + 0.5 * u2 + 0.5 * u + 1.0 / 6.0, u3 / 6.0);
        return clamp(pl * w.x + l * w.y + r * w.z + nr * w.w, 0.0, 1.0);
    }
    return gradient_blend_(l, r, u, mode, hue);
}
float rand(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
// the frame as two small numbers (the frame itself is too big for a hash to stay fine: past ~20000 the float
// loses its fraction and noise made from it stops changing): .x the frame within a block of 1024, .y the block
vec2 frame_phase() { return vec2(float(frame & 1023), float(frame >> 10)); }
%(sampled)s
#line 1
"""
# a colour parameter fed by a picture (an effect's "sources"): its value at this pixel is the
# picture's colour there (placed by NAME_map_: this layer's uv -> the picture's), over its own
# colour where the picture does not reach or is see-through; straight alpha, as a colour is
SAMPLED = """uniform vec4 %(n)s_col_;
uniform sampler2D %(n)s_tex_;
uniform mat3 %(n)s_map_;
vec4 %(n)s_at_() {
    vec3 q = %(n)s_map_ * vec3(uv_, 1.0);
    vec4 s = (q.x < 0.0 || q.y < 0.0 || q.x > 1.0 || q.y > 1.0) ? vec4(0.0) : texture(%(n)s_tex_, q.xy);
    vec4 c = %(n)s_col_;
    float a = s.a + c.a * (1.0 - s.a);
    return a > 0.0 ? vec4((s.rgb + c.rgb * c.a * (1.0 - s.a)) / a, a) : vec4(0.0);
}
vec4 %(n)s;"""
# a number parameter fed by a picture (使用遮罩): from its minimum (black) to its maximum (white) by
# the picture's brightness at this pixel (Rec. 709 weights, as a 明度 mask's) - 0 and the number
# itself unless the source says otherwise - and its own number where the picture does not reach,
# fading to it where the picture is see-through. The brightness is not clamped: a node's number can be
# more than 1 (or less than 0) and goes on past the maximum (or the minimum)
SAMPLED_NUMBER = """uniform float %(n)s_val_;
uniform float %(n)s_min_;
uniform float %(n)s_max_;
uniform sampler2D %(n)s_tex_;
uniform mat3 %(n)s_map_;
float %(n)s_at_() {
    vec3 q = %(n)s_map_ * vec3(uv_, 1.0);
    vec4 s = (q.x < 0.0 || q.y < 0.0 || q.x > 1.0 || q.y > 1.0) ? vec4(0.0) : texture(%(n)s_tex_, q.xy);
    float k = s.a > 0.0 ? dot(s.rgb, vec3(0.2126, 0.7152, 0.0722)) / s.a : 0.0;
    return mix(%(n)s_val_, mix(%(n)s_min_, %(n)s_max_, k), s.a);
}
float %(n)s;"""
SOURCE_TYPES = ("color", "float")              # parameters that can read a picture
RANGE_MIN, RANGE_MAX = "\0min", "\0max"        # (suffixes of a number source's value keys: what black and white give)


def source_range(src, own, t):
    """(minimum, maximum) a number source gives for black and white at clip time t: 0 and the
    parameter's own number unless the source has its own."""
    mn, mx = src.get("min"), src.get("max")
    return (0.0 if mn is None else float(curves.value(mn, t)), own if mx is None else float(curves.value(mx, t)))
# (a sampled parameter is a variable main() fills in before the filter runs, not a #define of its name: that also rewrote
# the .z of a vector and a function's own argument of that name, and the filter did not compile)
EPILOGUE = "\nvoid main() { %(sampled)sfragColor = effect(uv_); }\n"
# v = 0 is the first row of the picture (its top), both for what is read and what is written
VERTEX = """#version 330
in vec2 pos;
out vec2 uv_;
uniform vec2 ov_dst_scale;
uniform vec2 ov_dst_off;
void main() { uv_ = (pos * 0.5 + 0.5 - ov_dst_off) / ov_dst_scale; gl_Position = vec4(pos, 0.0, 1.0); }
"""
GLSL_TYPES = {"float": "float", "int": "int", "bool": "bool", "color": "vec4", "vec2": "vec2", "vec3": "vec3",
              "menu": "int", "curve": "float", "gradient": "vec4"}


BAKEABLE = ("menu", "int", "bool")


def baked_values(d, values):
    """((name, value), ...) of the parameters filter d says @bake, as the shader is made with them."""
    if not d.bakes:
        return ()
    by = {p.name: p for p in d.params}
    return tuple((n, int(values.get(n, by[n].default if by[n].type != "menu" else menu_index(by[n], by[n].default))))
                 for n in d.bakes if n in by)


def _declarations(d, sampled=(), baked=()):
    """The uniform declarations (and constants of the @bake parameters) of filter d's parameters and inputs."""
    consts = dict(baked)
    decl = "\n".join((f"uniform float {p.name}_p[{GRADIENT_N}];\nuniform vec4 {p.name}_c[{GRADIENT_N}];\nuniform int {p.name}_n;"
                      if p.type == "gradient" else
                      f"uniform {GLSL_TYPES[p.type]} {p.name}" + (f"[{CURVE_N}]" if p.type == "curve" else "") + ";")
                     for p in d.params if p.name not in sampled and p.name not in consts and p.type not in VALUE_TYPES and p.type != "lut")     # (words are no uniform: a value node's own, never drawn)
    for p in d.params:
        if p.type == "lut":                          # (a .cube file as a 3D texture; off: the colour as it came)
            n = p.name
            decl += (f"\nuniform sampler3D {n};\nuniform bool {n}_on_;\nuniform vec3 {n}_lo_;\nuniform vec3 {n}_hi_;\nuniform float {n}_n_;\n"
                     f"vec3 {n}_apply(vec3 c) {{ if (!{n}_on_) return c; vec3 x = clamp((c - {n}_lo_) / max({n}_hi_ - {n}_lo_, vec3(1e-9)), 0.0, 1.0); "
                     f"return texture({n}, (x * ({n}_n_ - 1.0) + 0.5) / {n}_n_).rgb; }}")
    for p in d.params:
        if p.name in consts:
            decl += f"\nconst {GLSL_TYPES[p.type]} {p.name} = " + ("true" if consts[p.name] else "false") * (p.type == "bool") + \
                    str(consts[p.name]) * (p.type != "bool") + ";"
    if d.data:
        decl += f"\nuniform sampler2D data_{d.data}_;"
    for name, _label in d.inputs:
        decl += (f"\nuniform sampler2D inp_{name}_;\nuniform bool inp_{name}_on_;\n"
                 f"bool has_input_{name}() {{ return inp_{name}_on_; }}\n"
                 f"vec4 input_{name}(vec2 uv) {{ return texture(inp_{name}_, ov_(uv)); }}")
    return decl


# a particle filter without an effect() leaves the picture as it is under its particles
DEFAULT_EFFECT = "\nvec4 effect(vec2 uv) { return src(uv); }\n"
HAS_EFFECT = re.compile(r"\beffect\s*\(")
HAS_SPRITE = re.compile(r"\bsprite\s*\(")


def shader_source(d, sampled=(), baked=()):
    """The fragment shader of filter d; sampled: its colour and number parameters that read a
    picture; baked: ((name, value), ...) of its @bake parameters, written in as constants."""
    consts = dict(baked)
    decl = _declarations(d, sampled, baked)
    kinds = {p.name: SAMPLED if p.type == "color" else SAMPLED_NUMBER for p in d.params}
    code = d.code + (DEFAULT_EFFECT if d.particles and not HAS_EFFECT.search(d.code) else "")
    return PRELUDE % {"params": decl, "sampled": "\n".join(([PARTICLE_STRUCT, SPRITE_NONE] if d.particles else []) + [kinds[n] % {"n": n} for n in sampled])} + code + \
        EPILOGUE % {"sampled": "".join(f"{n} = {n}_at_(); " for n in sampled)}


# -- particles ---------------------------------------------------------------------------------------------------
# A filter with @particles writes particle(i, p) (what particle number i is at the filter's time: nothing is kept from one
# frame to the next, so any frame can be drawn on its own) and, if it likes, sprite(q, colour, data) (the colour of the point q,
# -1 to 1 across the particle's quad). One quad is drawn for each particle, instanced, over the picture of the last pass.
# The same text is compiled for both stages (VERTEX_STAGE tells which); sprite() is read by the fragment one, particle() by the vertex one.
PARTICLE_STRUCT = """struct Particle {
    vec2 pos;          // canvas px, from the top left
    vec2 size;         // half the quad's width and height, canvas px
    float rot;         // radians, the quad turned this much (clockwise on the screen)
    vec4 color;        // straight (not premultiplied) RGBA
    vec4 data;         // whatever sprite() wants to know
};"""
PARTICLE_COMMON = PARTICLE_STRUCT + """
#ifdef VERTEX_STAGE
out vec4 pc_;
out vec4 pd_;
out vec2 pq_;
#else
in vec4 pc_;
in vec4 pd_;
in vec2 pq_;
#endif"""
# sprite_picture(q): the picture a @sprite parameter has (q from -1 to 1 across the particle; premultiplied), with its size, and whether there is one.
# The program that draws the particles has the picture; the one that draws the filter's own pass has none
SPRITE_NONE = """vec4 sprite_picture(vec2 q) { return vec4(0.0); }
vec2 sprite_picture_size() { return vec2(1.0); }
bool has_sprite_picture() { return false; }"""
SPRITE_PICTURE = """uniform sampler2D %(n)s_tex_;
vec4 sprite_picture(vec2 q) { return texture(%(n)s_tex_, vec2(q.x * 0.5 + 0.5, q.y * 0.5 + 0.5)); }
vec2 sprite_picture_size() { return vec2(textureSize(%(n)s_tex_, 0)); }
bool has_sprite_picture() { return true; }"""
DEFAULT_SPRITE = """
vec4 sprite(vec2 q, vec4 color, vec4 data) {
    float a = 1.0 - smoothstep(0.0, 1.0, length(q));
    return vec4(color.rgb * color.a * a, color.a * a);
}
"""
PARTICLE_VERTEX_MAIN = """
void main() {
    Particle p;
    p.pos = vec2(0.0);
    p.size = vec2(0.0);
    p.rot = 0.0;
    p.color = vec4(0.0);
    p.data = vec4(0.0);
    if (!particle(gl_InstanceID, p) || p.color.a <= 0.0) {
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
        pc_ = vec4(0.0);
        pd_ = vec4(0.0);
        pq_ = vec2(0.0);
        uv_ = vec2(0.0);
        return;
    }
    float c = cos(p.rot), s = sin(p.rot);
    vec2 grow = (abs(p.size) + 1.0) / max(abs(p.size), vec2(1e-3));     // (a px more on every side: room for the smoothed edge)
    vec2 off = pos * p.size * grow;
    off = vec2(c * off.x - s * off.y, s * off.x + c * off.y);
    vec2 at = (p.pos + off) / resolution;
    uv_ = at;
    gl_Position = vec4((at * ov_dst_scale + ov_dst_off) * 2.0 - 1.0, 0.0, 1.0);
    pc_ = p.color;
    pd_ = p.data;
    pq_ = pos * grow;
}
"""
# Each px is the average of sprite() over the px (a grid of points, more of them the smaller the particle): a small particle,
# or a thin part of one (the arms of 星芒), is not hit or missed whole by the middle of a px, so it moves smoothly instead
# of jumping from px to px and flickering. A big one is read once, as before. Nothing outside its own quad is drawn.
PARTICLE_FRAGMENT_MAIN = """
void main() {
    vec2 ex_ = dFdx(pq_), ey_ = dFdy(pq_);
    float px_ = max(length(ex_), length(ey_));                 // (one px, in q: 2 / the particle's width in px)
    int n_ = px_ > 0.12 ? 4 : px_ > 0.03 ? 2 : 1;
    vec4 sum_ = vec4(0.0);
    for (int a_ = 0; a_ < n_; a_++) {
        for (int b_ = 0; b_ < n_; b_++) {
            vec2 o_ = (vec2(float(a_), float(b_)) + 0.5) / float(n_) - 0.5;
            vec2 q_ = pq_ + ex_ * o_.x + ey_ * o_.y;
            if (max(abs(q_.x), abs(q_.y)) <= 1.0)
                sum_ += sprite(q_, pc_, pd_);
        }
    }
    fragColor = sum_ / float(n_ * n_);
}
"""


def particle_sources(d, sampled=(), baked=()):
    """(vertex shader, fragment shader) that draw the particles of filter d: its parameters are plain uniforms in both (sampled: the
    colour parameters that have a picture: the @sprite one is what the particles are drawn with)."""
    sprite = SPRITE_PICTURE % {"n": d.sprite} if d.sprite and d.sprite in sampled else SPRITE_NONE
    pre = PRELUDE % {"params": _declarations(d, (), baked), "sampled": PARTICLE_COMMON + "\n" + sprite}
    code = d.code + (DEFAULT_SPRITE if not HAS_SPRITE.search(d.code) else "")
    vertex = pre.replace("#version 330\n", "#version 330\n#define VERTEX_STAGE 1\n", 1) \
        .replace("in vec2 uv_;\nout vec4 fragColor;", "out vec2 uv_;\nin vec2 pos;", 1)
    return vertex + code + PARTICLE_VERTEX_MAIN, pre + code + PARTICLE_FRAGMENT_MAIN


def particle_count(d, values):
    """How many particles of filter d are drawn with these parameter values."""
    n = d.particles
    if d.particle_param:
        try:
            base = int(values.get(d.particle_param, n))
            n = min(n, base * (int(values.get(d.particle_copies, 0)) + 1 if d.particle_copies else 1)
                    + (base * int(values.get(d.particle_children, 0)) if d.particle_children else 0))
        except (TypeError, ValueError):
            pass
    return max(0, n)


def use_gles():
    """Whether filters run on OpenGL ES (gles.py): on Android, which has no desktop OpenGL and no moderngl,
    or with KIASECUT_GLES=1 (how it is tried on a PC)."""
    return sys.platform == "android" or os.environ.get("KIASECUT_GLES") == "1"


def own_garbage(ctx):
    """Have a moderngl context free what nothing holds any more at sweep(ctx). moderngl's own default (gc_mode None) never
    frees an object dropped without release(): the filters' targets let go of (_targets...) stayed on the card - the system's
    memory on a chip without memory of its own - for as long as the program ran. (gles.py frees them itself.)"""
    try:
        if getattr(ctx, "gc_mode", "context_gc") is None:
            ctx.gc_mode = "context_gc"
    except Exception:
        pass
    return ctx


def sweep(ctx):
    """Free the objects of ctx that were dropped since the last sweep (own_garbage); ctx must be current (this thread's)."""
    left = getattr(ctx, "objects", None)
    if left is None or getattr(ctx, "gc_mode", None) != "context_gc":
        return
    while left:                                             # (ctx.gc(), which stops at the first one already released: the rest stayed on the card)
        obj = left.popleft()
        if type(obj).__name__ != "InvalidObject":
            try:
                obj.release()
            except Exception as exc:                         # (the picture is made: said, and the others are still freed)
                print(f"KiaseCut: a {type(obj).__name__} could not be freed: {exc}", file=sys.stderr)


def make_context():
    """(moderngl or gles, a hidden OpenGL 3.3 / ES 3 context of this thread); FilterError when there is none."""
    if use_gles():
        from . import gles
        try:
            return gles, gles.create_standalone_context()
        except Exception as exc:
            raise FilterError(tr("無法建立 OpenGL ES（{exc}）").format(exc=exc)) from exc
    try:
        import moderngl
    except ImportError as exc:
        raise FilterError(tr("效果需要 moderngl：pip install moderngl")) from exc
    # On Linux EGL goes first: a GLX context made while Qt has a QOpenGLWidget (the preview, the node editor) ends the program with
    # an X error (GLXMakeCurrent: BadAccess) - which no exception tells. KIASECUT_GL_BACKEND=glx puts GLX first.
    order = ["egl", None] if sys.platform.startswith("linux") and os.environ.get("KIASECUT_GL_BACKEND") != "glx" else [None, "egl"]
    last = None
    for backend in order:
        try:
            return moderngl, own_garbage(moderngl.create_standalone_context(backend=backend) if backend else moderngl.create_standalone_context())
        except Exception as exc:
            last = exc
    raise FilterError(tr("無法建立 OpenGL（{last}）").format(last=last)) from last


_UNSET = object()

compiled = set()                 # (filter key, baked values) of every program any engine has compiled in this run (the project's progress bar counts what is left)
compile_listeners = []           # fn(filter name, finished): told before and after each compile, on the thread that compiles


class Prog:
    """A compiled program with its uniform names and objects kept: `name in prog` is a set lookup (moderngl walks all of
    the program's members for it) and put() skips a write of what the uniform already holds - every node of a graph used to
    pay for both, a few dozen times per frame, before the card had anything to do."""
    __slots__ = ("p", "names", "objs", "last")

    def __init__(self, p):
        self.p, self.objs, self.last = p, {}, {}
        self.names = set(p.uniforms) if hasattr(p, "uniforms") else set(p)       # (gles.py's program is no iterable)

    def __contains__(self, name):
        return name in self.names

    def __getitem__(self, name):
        u = self.objs.get(name)
        if u is None:
            u = self.objs[name] = self.p[name]
            self.last.pop(name, None)
        return u

    def put(self, name, v):
        """prog[name].value = v, when the uniform is there and not already v (only values set through put are remembered)."""
        if name in self.names:
            key = tuple(v) if isinstance(v, (list, tuple)) else v
            if self.last.get(name, _UNSET) != key:
                self[name].value = v
                self.last[name] = key

    def put_array(self, name, v, width=1):
        """put() for an array: v its numbers, one after the other, width of them to an element. Only as many as the program holds are
        given to it: a driver may cut an array after the last element the shader reads (Mesa keeps 65 of a curve's 128 where only
        its middle is read), and moderngl takes no other length."""
        key = tuple(v)
        if name in self.names and self.last.get(name, _UNSET) != key:
            u = self[name]
            u.write(np.array(key[:u.array_length * width], "f4").tobytes())
            self.last[name] = key

    def forget(self, name):
        self.last.pop(name, None)


_IDENT3 = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)


def place_of(m, box, frame=None):
    """Engine.place for a clip: m the 3 x 3 matrix (9 numbers by columns, render.source_map's) from the picture's uv to the
    uv of the clip's own frame, box that frame's size (canvas px); None when it cannot be turned back (a clip seen edge on), or
    when it is the picture itself (frame: the picture's size in canvas px) - a clip that fills the canvas as it is."""
    a = np.array(m, dtype=np.float64).reshape(3, 3).T          # (by columns)
    if abs(np.linalg.det(a)) < 1e-12 or box[0] <= 0 or box[1] <= 0:
        return None
    if frame is not None and np.abs(a - np.eye(3)).max() < 1e-6 and abs(box[0] - frame[0]) < 1e-3 and abs(box[1] - frame[1]) < 1e-3:
        return None
    inv = np.linalg.inv(a)
    return (tuple(float(x) for x in a.T.ravel()), tuple(float(x) for x in inv.T.ravel()), (float(box[0]), float(box[1])))


_NO_SCENE = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)
PROGRAMS = sysmem.scaled(1024, 256)     # compiled filter programs kept (each a filter with its baked settings)
TARGET_SIZES = sysmem.scaled(7, 4)       # sizes the working targets are kept for (the preview's size changes with the layout: the old ones are dead weight)
LEVEL_TARGETS = sysmem.scaled(96, 40)   # passes of @levels filters kept
LEVEL_BYTES = sysmem.scaled(768 << 20, 160 << 20)    # ... and at most this much of them (32-bit floats: 16 bytes a px; a zoomed-in preview's passes are big)
LEVEL_DTYPE = sysmem.scaled("f4", "f2")    # (32-bit floats are 33 MB each at 1080p: half of that on a tablet)


class _Innermost(threading.local):
    engine = None                             # the Engine whose current() this thread is in, the innermost


_innermost = _Innermost()


class Engine:
    """Runs filters on the GPU (any OpenGL 3.3 context; a hidden one is made, or the GPU
    compositor's own is shared: glrender.py)."""

    def __init__(self, mgl=None, ctx=None):
        self.window = None                    # (x0, y0, x1, y1) px of the full-size result: the last pass draws only there (glrender's static_live compounds)
        self.scene = None                     # (16 numbers of a mat4 by columns, focal px) while a particle system is drawn in a 3D 場景 (camera.scene_matrix)
        self.overscan = None                  # (scale, offset) of the pictures read and of the one drawn, while a node effect with 延伸範圍 runs (nodegraph.evaluate) or the picture is more or less than the canvas (Renderer.framed)
        self.place = None                     # (9 numbers of a 3 x 3 matrix by columns: the picture's uv -> the clip's own frame's, its box's size in canvas px) while a clip's effects run (place_of)
        if ctx is None:
            mgl, ctx = make_context()
        self.mgl, self.ctx = mgl, ctx
        quad = np.array([-1, -1, 1, -1, -1, 1, 1, 1], dtype="f4")
        self.quad = self.ctx.buffer(quad.tobytes())
        self.programs = {}
        self.particle_progs = {}     # the same keys -> (Prog, vertex array) that draws a particle filter's particles
        self.data_textures = {}      # @data name -> texture
        self.targets = {}            # (w, h) -> [(texture, fbo)] x 3
        self.mid_targets = {}        # (w, h) -> [(texture, fbo)] x 2, 16-bit floats (@precision float)
        self.level_targets = {}      # (filter key, pass, w, h) -> (texture, fbo): a pass of @levels (16-bit floats, kept)

    @contextlib.contextmanager
    def current(self):
        """This engine's context, whatever else the thread uses. One in another is the outer one's: moderngl's EGL context keeps one place
        to go back to, so a `with ctx` in another ended with none current, and the outer one could make nothing more (a node effect
        that draws a compound in the middle of its own drawing, whose clips have effects: "cannot create texture")."""
        outer = _innermost.engine
        if outer is self:
            yield
            return
        try:
            with self.ctx:                       # (another engine's was current in between: this one's has to be again)
                _innermost.engine = self
                try:
                    yield
                finally:
                    _innermost.engine = outer
        finally:
            if outer is not None:
                outer.ctx.__enter__()            # (moderngl leaves none current; the outer one's own `with` lets go of it in the end)

    def _program(self, d, sampled=(), baked=()):
        key = (d.key(), sampled, baked)
        prog = self.programs.pop(key, None)
        if prog is not None:
            self.programs[key] = prog                    # (least recently used first)
        else:
            if d.error:
                raise FilterError(d.error)
            for fn in compile_listeners:
                fn(d.name, False)
            try:
                if len(d.code) > BIG and not use_gles():          # (gles.py's calls already let go of Python's lock)
                    # (on this engine's context, current already: a `with self.ctx` here, inside the caller's, let go of an EGL
                    # context as it ended - every program and texture after it failed, "cannot create program")
                    precompile(shader_source(d, sampled, baked))
                try:
                    prog = self.ctx.program(vertex_shader=VERTEX, fragment_shader=shader_source(d, sampled, baked))
                except Exception as exc:
                    raise FilterError(tr("{name}：{exc}").format(name=d.name, exc=exc)) from exc
            finally:
                compiled.add((d.key(), baked))
                for fn in compile_listeners:
                    fn(d.name, True)
            vao = self.ctx.vertex_array(prog, [(self.quad, "2f", "pos")])
            parts = None
            if d.particles:                      # (the particles' own program: its vertex shader places the quad of each, instanced)
                vs, fs = particle_sources(d, sampled, baked)
                if len(d.code) > BIG and not use_gles():
                    precompile(fs, vs)
                try:
                    pprog = self.ctx.program(vertex_shader=vs, fragment_shader=fs)
                except Exception as exc:
                    raise FilterError(tr("{name}：{exc}").format(name=d.name, exc=exc)) from exc
                parts = (Prog(pprog), self.ctx.vertex_array(pprog, [(self.quad, "2f", "pos")]))
            while len(self.programs) >= PROGRAMS:          # (the one used longest ago goes: a graph of a thousand nodes uses hundreds every
                old = next(iter(self.programs))           # frame - all of them were thrown away at 64 and compiled again, 2.6 s a frame)
                self.programs.pop(old)
                self.particle_progs.pop(old, None)
            if parts:
                self.particle_progs[key] = parts
            self.programs[key] = prog = (Prog(prog), vao)
        return prog

    def blank_texture(self):
        """A 1 x 1 transparent texture: what an @input nothing was given reads."""
        t = getattr(self, "_blank", None)
        if t is None:
            t = self._blank = self.ctx.texture((1, 1), 4, bytes(4))
            t.filter = (self.mgl.NEAREST, self.mgl.NEAREST)
        return t

    def lut_texture(self, path):
        """(3D texture, lut.Table) of a .cube file - (an empty one, None) when there is none or it cannot be read; kept while the
        file is unchanged."""
        from . import lut
        cache = self.__dict__.setdefault("lut_textures", {})
        try:
            table = lut.table(path) if path else None
        except lut.LutError:
            table = None
        if path:
            upright.got(path, table is not None)
        if table is None:
            t = cache.get(None)
            if t is None:
                t = cache[None] = self.ctx.texture3d((1, 1, 1), 3, bytes(12), dtype="f4")
            return t, None
        got = cache.get(path)
        if got is None or got[1] is not table:
            if got is not None:
                got[0].release()
            if len(cache) > 8:
                for k in [k for k in cache if k is not None]:
                    cache.pop(k)[0].release()
            tex = self.ctx.texture3d((table.size,) * 3, 3, table.data.tobytes(), dtype="f4")
            tex.filter = (self.mgl.LINEAR, self.mgl.LINEAR)
            tex.repeat_x = tex.repeat_y = tex.repeat_z = False
            got = cache[path] = (tex, table)
        return got

    def data_texture(self, name):
        """The texture of the numbers @data name asks for (noisedata.py), read a texel at a time; made once."""
        t = self.data_textures.get(name)
        if t is None:
            table = noisedata.TABLES[name]()
            t = self.data_textures[name] = self.ctx.texture((table.shape[1], table.shape[0]), 4, table.tobytes(), dtype="f4")
            t.filter = (self.mgl.NEAREST, self.mgl.NEAREST)
        return t

    def _targets(self, w, h):
        t = self.targets.pop((w, h), None)
        if t is not None:
            self.targets[(w, h)] = t                 # (least recently used first)
        else:
            while len(self.targets) >= TARGET_SIZES:
                self.targets.pop(next(iter(self.targets)))           # (what is still drawing into them keeps them; the rest goes when nothing holds them)
            sweep(self.ctx)
            t = []
            for _ in range(3):              # the input can stay one of them while two take turns
                tex = self.ctx.texture((w, h), 4)
                tex.filter = (self.mgl.LINEAR, self.mgl.LINEAR)
                tex.repeat_x = tex.repeat_y = False
                t.append((tex, self.ctx.framebuffer(color_attachments=[tex])))
            self.targets[(w, h)] = t
        return t

    def _mid_targets(self, w, h):
        """Two 16-bit float targets for the passes between the first and the last of a @precision float filter."""
        t = self.mid_targets.pop((w, h), None)
        if t is not None:
            self.mid_targets[(w, h)] = t
        else:
            while len(self.mid_targets) >= TARGET_SIZES:
                self.mid_targets.pop(next(iter(self.mid_targets)))
            sweep(self.ctx)
            t = []
            for _ in range(2):
                tex = self.ctx.texture((w, h), 4, dtype="f2")
                tex.filter = (self.mgl.LINEAR, self.mgl.LINEAR)
                tex.repeat_x = tex.repeat_y = False
                t.append((tex, self.ctx.framebuffer(color_attachments=[tex])))
            self.mid_targets[(w, h)] = t
        return t

    def _level_target(self, d, i, w, h):
        key = (d.key(), i, w, h)
        t = self.level_targets.pop(key, None)
        if t is not None:
            self.level_targets[key] = t
        else:
            px = 16 if LEVEL_DTYPE == "f4" else 8
            held = sum(k[2] * k[3] for k in self.level_targets) * px
            while self.level_targets and (len(self.level_targets) >= LEVEL_TARGETS or held + w * h * px > LEVEL_BYTES):
                gone = next(iter(self.level_targets))
                self.level_targets.pop(gone)
                held -= gone[2] * gone[3] * px
            sweep(self.ctx)
            tex = self.ctx.texture((w, h), 4, dtype=LEVEL_DTYPE)
            tex.filter = (self.mgl.LINEAR, self.mgl.LINEAR)
            tex.repeat_x = tex.repeat_y = False
            t = self.level_targets[key] = (tex, self.ctx.framebuffer(color_attachments=[tex]))
        return t

    @staticmethod
    def shrink_of(d, values, w, h, unit, sources=()):
        """The number of a @shrink filter (`// @shrink ceil(log2(radius / 96))`: an expression of its parameters, a menu's as the
        number of its choice): how many more times its @levels passes are halved - a filter that reads far (a big blur) works on a
        small picture and its last pass reads that. 0 (as if there were no @shrink) when the expression gives none or breaks,
        when one of the parameters it names is read from a picture (it is not one number then), or when the picture drawn (w x h,
        unit of its px a canvas px) is that small already: the passes would be no smaller than it, or only a few pixels. The shader reads it as shrink_,
        @skip can ask about it (`// @skip 0-2 shrink_ == 0`)."""
        tree, used = d.shrink
        if any(n in (sources or ()) for n in used):
            return 0
        try:
            q = float(expr.run(tree, {k: (float(v) if isinstance(v, (bool, int, float)) else v) for k, v in values.items()}))
        except (expr.ExprError, TypeError, ValueError):
            return 0
        if not q > 0:                                          # (nor a NaN)
            return 0
        q = int(min(q, SHRINK_MOST))
        while q > 0 and (((int(w / unit) >> q) >= w and (int(h / unit) >> q) >= h) or min(int(w / unit) >> q, int(h / unit) >> q) < 8):
            q -= 1                                             # (nor is a picture shrunk to a few pixels)
        return q

    @staticmethod
    def level_size(d, i, values, w, h, canvas):
        """(w, h) pass i of a filter with @levels is drawn at: the canvas shrunk 2^level times (and 2^choice
        more for the @levels menu), never bigger than the picture it is drawn for. A @mipmap pass: each side the nearest
        power of two to that - its smaller copies are then exact halves; how a driver halves an odd side is its own
        (Mesa 26 left the 5 x 2 copy of a 160 x 90 picture twice as bright, and Fog Glow's far rings with it)."""
        q = 0 if d.fixed and d.fixed[i] else int(values.get(d.level_param, 0) if d.level_param else 0)
        shrink = 2 ** (d.levels[i] + q)
        tw, th = max(1, min(w, int(canvas[0]) // shrink)), max(1, min(h, int(canvas[1]) // shrink))
        if i in d.mipmaps:
            tw, th = (1 << max(0, round(math.log2(v))) for v in (tw, th))
        return tw, th

    def run(self, d, values, rgba, time=0.0, progress=0.0, frame=0, unit=1.0, sources=None):
        """Filter rgba (H x W x 4, uint8, premultiplied) with filter d. values: {param: value
        for the shader}; unit: rgba's px per canvas px (see run_tex); sources {colour param:
        (picture as such an array, map)} (see run_tex). Returns the same kind of array."""
        h, w = rgba.shape[:2]
        with self.current():
            (ta, _), _, _ = self._targets(w, h)
            ta.write(np.ascontiguousarray(rgba).tobytes())
            texs = {}
            try:
                for name, (pic, m) in (sources or {}).items():
                    tex = self.ctx.texture((pic.shape[1], pic.shape[0]), 4, np.ascontiguousarray(pic).tobytes())
                    tex.filter = (self.mgl.LINEAR, self.mgl.LINEAR)
                    tex.repeat_x = tex.repeat_y = False
                    texs[name] = (tex, m)
                out = self.run_tex(d, values, ta, w, h, time, progress, frame, unit, texs)
                data = gpusync.read(out)
            finally:
                for tex, _m in texs.values():
                    tex.release()
        return np.frombuffer(data, np.uint8).reshape(h, w, 4)

    def run_tex(self, d, values, src, w, h, time=0.0, progress=0.0, frame=0, unit=1.0, sources=None, inputs=None,
                dest=None, output=0, src_on=True):
        """Filter the w x h texture src (premultiplied RGBA) on the card; returns the texture
        holding the result, one of this engine's own (valid until its next run at that size).
        unit: texture px per canvas px. The filter is told the canvas size as its resolution, so
        its pixel lengths are canvas px whatever size the picture is drawn at (a small preview,
        full screen, the export). sources {colour or number param: (texture, map)}: those read a
        picture (premultiplied), map the 3 x 3 matrix (9 numbers, by columns) from src's uv to
        the picture's (both with v = 0 at the top). inputs {@input name: texture} (w x h, premultiplied;
        a missing one reads as transparent); dest (texture, framebuffer) of w x h: the last pass is drawn
        there instead of into this engine's own targets (so the result outlives the next run); output: which of the
        filter's @output pictures is drawn (output_index)."""
        return self.run_outputs(d, values, src, w, h, [(output, dest)], time, progress, frame, unit, sources, inputs, src_on)[0]

    def run_outputs(self, d, values, src, w, h, outs, time=0.0, progress=0.0, frame=0, unit=1.0, sources=None, inputs=None,
                    src_on=True):
        """run_tex for several of the filter's @output pictures at once: outs [(output, dest)], each dest a
        (texture, framebuffer) of w x h (None: this engine's own, only for one); the textures holding the results,
        in the same order. (A dest of one pixel, for a picture that is the same everywhere: the filter is told the size w x h all
        the same.) A filter that says @shared draws the passes before its last once for all of them (as Blender's
        nodes are worked out once, whichever of their outputs are used), and an @alone output is drawn by the last
        pass alone; any other is drawn all over again for every output."""
        types = {p.name: p.type for p in d.params}
        sources = {n: v for n, v in (sources or {}).items() if types.get(n) in SOURCE_TYPES}
        if d.shrink is not None:
            values = {**values, SHRINK: self.shrink_of(d, values, w, h, unit, sources)}
        sampled, baked = tuple(sorted(sources)), baked_values(d, values)
        prog, vao = self._program(d, sampled, baked)
        parts = self.particle_progs.get((d.key(), sampled, baked)) if d.particles else None
        targets = self._targets(w, h)
        unit = unit if unit > 1e-9 else 1.0
        ov = self.overscan or ((1.0, 1.0, 0.0, 0.0), (1.0, 1.0, 0.0, 0.0))        # (the pictures read, the one drawn: scale x y, offset x y)
        def fill(prog):
            for name, v in (("resolution", (w / unit * ov[1][0], h / unit * ov[1][1])), ("ov_scale", ov[0][:2]), ("ov_off", ov[0][2:]),
                            ("ov_dst_scale", ov[1][:2]), ("ov_dst_off", ov[1][2:]), ("time", float(time)), ("progress", float(progress)),
                            ("frame", int(frame)), ("scale", 1.0)):
                prog.put(name, v)
            m, inv_m, box = self.place or (_IDENT3, _IDENT3, (0.0, 0.0))
            for name, v in (("obj_on_", self.place is not None), ("obj_m_", m), ("obj_inv_", inv_m), ("obj_px_", box)):
                prog.put(name, v)
            for p in d.params:
                if p.type == "gradient" and p.name in values:
                    pos, col, n = values[p.name]
                    prog.put_array(p.name + "_p", pos)
                    prog.put_array(p.name + "_c", col, 4)
                    prog.put(p.name + "_n", n)
                elif p.type == "lut":
                    tex, table = self.lut_texture(values.get(p.name) or "")
                    tex.use(LUT_UNIT)
                    prog.put(p.name, LUT_UNIT)
                    prog.put(p.name + "_on_", table is not None)
                    if table is not None:
                        prog.put(p.name + "_lo_", table.lo)
                        prog.put(p.name + "_hi_", table.hi)
                        prog.put(p.name + "_n_", float(table.size))
                elif p.type == "curve" and p.name in values:
                    prog.put_array(p.name, values[p.name])
                elif p.name in values:
                    prog.put(p.name, values[p.name])
            prog.put("source", 0)
            prog.put("original_", 1)
            for i, (name, (tex, m)) in enumerate(sorted(sources.items())):
                tex.use(2 + i)
                own = ((name + "_col_", tuple(values.get(name, (1.0, 1.0, 1.0, 1.0)))) if types[name] == "color"
                       else (name + "_val_", float(values.get(name, 0.0))))
                more = [] if types[name] == "color" else [
                    (name + "_min_", float(values.get(name + RANGE_MIN, 0.0))),
                    (name + "_max_", float(values.get(name + RANGE_MAX, values.get(name, 0.0))))]
                for u, v in ((name + "_tex_", 2 + i), (name + "_map_", tuple(float(x) for x in m)), own, *more):
                    prog.put(u, v)
            for k, (name, _label) in enumerate(d.inputs):
                tex = (inputs or {}).get(name)
                if tex is None:
                    tex = self.blank_texture()
                tex.use(8 + k)
                prog.put("inp_" + name + "_", 8 + k)
                prog.put("inp_" + name + "_on_", (inputs or {}).get(name) is not None)
            if d.data:
                self.data_texture(d.data).use(DATA_UNIT)
                prog.put("data_" + d.data + "_", DATA_UNIT)
            prog.put("src_on_", bool(src_on))
            prog.put("out8_", all(dest is None or dest[0].dtype == "f1" for _k, dest in outs))
            prog.put("extra_", 7)
        fill(prog)
        if parts:
            fill(parts[0])
        if d.shrink is not None:
            prog.put(SHRINK, int(values[SHRINK]))
        self.ctx.disable(self.mgl.BLEND)
        run = (d, prog, vao, values, src, w, h, (w / unit, h / unit), targets, self._skipped(d, values, w, h, (w / unit, h / unit), sources), parts)
        last = d.passes - 1
        if not (d.shared and last > 0):
            return [self._chain(run, 0, d.passes, src, [], k, dst) for k, dst in outs]
        names = [n for n, _ in d.outputs]
        read, made = None, []
        if any(names[k] not in d.alone for k, _ in outs):       # (the passes before the last, once)
            read, made = self._chain(run, 0, last, src, made, None, None, whole=False)
        results = []
        for k, dst in outs:
            alone = names[k] in d.alone
            results.append(self._chain(run, last, d.passes, src if alone else read, [] if alone else list(made), k, dst))
        return results

    @staticmethod
    def _skipped(d, values, w=0, h=0, canvas=None, sources=()):
        """The passes of filter d that its settings (@skip) leave undrawn - and, of its jump flooding passes (`@jumps 1-14 size
        falloff_size : kind == 閾值`: while the condition holds pass 1 looks 2^13 of its pixels away, each one after it half as far,
        pass 14 one pixel), those that look further than the picture (w x h px, canvas: its size in canvas px) is long - every pixel
        they read is outside it - or than four times the reach asked for (the sum of the numbers named, canvas px, when none of them
        is read from a picture): a pixel takes what is within that reach from the passes that are left (twice the reach gave another
        nearest pixel in a few places of 2 masks in 60, four times in none)."""
        skip = set()
        named_values = named(d, values) if d.skips or d.jumps else None
        if d.skips:
            skip = {i for first, last, conds in d.skips if _holds(conds, named_values) for i in range(first, last + 1)}
        if d.jumps and canvas and _holds(d.jumps[3], named_values):
            first, last, names = d.jumps[:3]
            tw, th = Engine.level_size(d, first, values, w, h, canvas) if first < len(d.levels) else (w, h)
            far = max(tw, th)
            if names and not any(n in (sources or ()) for n in names):
                try:
                    far = min(far, 4.0 * (sum(abs(float(values[n])) for n in names) * tw / canvas[0] + 2.0))
                except (KeyError, TypeError, ValueError, ZeroDivisionError):
                    pass
            skip.update(i for i in range(first, last + 1) if 2 ** (last - i) >= far)
        return skip

    def _chain(self, run, first, stop, read, made, output, dest, whole=True):
        """Draw passes first .. stop - 1 of a run (see run_outputs) from picture read, the earlier passes' sizes and
        results being made [(texture, w, h)] (it is added to); output: the output_index to draw (None: leave as it was);
        dest: where the last pass of the filter goes. Returns the texture holding the result - or, with whole False,
        (that, made)."""
        d, prog, vao, values, src, w, h, canvas, targets, skip, parts = run
        both = (prog, parts[0]) if parts else (prog,)
        if output is not None:
            for pr in both:
                pr.put("output_index", int(output))
        for i in range(first, stop):
            for pr in both:
                pr.put("pass_index", i)
            if i < len(d.levels):
                tw, th = self.level_size(d, i, values, w, h, canvas)
                if i in skip:                          # (not drawn: it keeps its place in made, and what the pass after reads)
                    made.append((None, tw, th))
                    continue
                dst_tex, dst_fbo = self._level_target(d, d.slots.get(i, i), tw, th)
            elif dest is not None and i == d.passes - 1:
                tw, th = dest[0].size                  # (w x h - or one pixel, of a picture that is the same everywhere: nodegraph.single_pixels)
                dst_tex, dst_fbo = dest
            else:
                tw, th = w, h
                if i in skip:
                    made.append((None, tw, th))
                    continue
                pool = self._mid_targets(w, h) if d.precise and i < d.passes - 1 else targets
                dst_tex, dst_fbo = next(t for t in pool if t[0] is not read and t[0] is not src)
            sw, sh = read.size
            ex = d.extras[i] if i < len(d.extras) else None
            ov = self.overscan or ((1.0, 1.0, 0.0, 0.0), (1.0, 1.0, 0.0, 0.0))     # (the sizes a filter is told are those of the frame's part)
            for name, v in (("pass_px", (float(tw) * ov[1][0], float(th) * ov[1][1])), ("src_px", (float(sw) * ov[0][0], float(sh) * ov[0][1])),
                            ("extra_px", (float(made[ex][1]) * ov[0][0], float(made[ex][2]) * ov[0][1]) if ex is not None else (1.0, 1.0)),
                            ("scene_m", self.scene[0] if self.scene else _NO_SCENE), ("scene_f", self.scene[1] if self.scene else 0.0),
                            ("scene_z", tuple(self.scene[2:4]) if self.scene and len(self.scene) > 3 else (-1e30, 1e30))):
                for pr in both:
                    pr.put(name, v)
            dst_fbo.use()
            self.ctx.viewport = (0, 0, tw, th)
            part = self.window if self.window and (tw, th) == (w, h) and i == d.passes - 1 else None      # (the passes before are read around it)
            if part:
                x0, y0 = max(0, int(part[0])), max(0, int(part[1]))
                dst_fbo.scissor = (x0, y0, max(1, min(tw, int(math.ceil(part[2]))) - x0), max(1, min(th, int(math.ceil(part[3]))) - y0))
            elif hasattr(dst_fbo, "discard"):             # (gles.py: every px is drawn, the tiles need not be filled with the old picture)
                dst_fbo.discard()
            read.use(0)
            src.use(1)
            if ex is not None:
                (made[ex][0] or self.blank_texture()).use(7)
            vao.render(self.mgl.TRIANGLE_STRIP)
            if parts and i == d.passes - 1:
                self._particles(d, parts, values)
            if i in d.mipmaps and i < len(d.levels):
                dst_tex.build_mipmaps()
            if part:
                dst_fbo.scissor = None
            read = dst_tex
            made.append((dst_tex, tw, th))
        return read if whole else (read, made)

    def _particles(self, d, parts, values):
        """Draw the particles of filter d over what the pass just drew: one instanced quad each, premultiplied (a
        particle that gives alpha 0 and a colour adds to the picture, as light does)."""
        n = particle_count(d, values)
        if n <= 0:
            return
        self.ctx.enable(self.mgl.BLEND)
        self.ctx.blend_func = (self.mgl.ONE, self.mgl.ONE_MINUS_SRC_ALPHA)
        try:
            parts[1].render(self.mgl.TRIANGLE_STRIP, instances=n)
        finally:
            self.ctx.disable(self.mgl.BLEND)

    def close(self):
        try:
            self.ctx.release()
        except Exception:
            pass


def _gl_loader():
    """name -> address of a GL function, for the context current on this thread, or None. (glcontext's own "detect" mode, which
    this used to rely on, only knows GLX on Linux: with the EGL context the program makes, nothing was ever precompiled.)"""
    import ctypes
    if sys.platform.startswith("linux"):
        for lib, current, address in (("libEGL.so.1", "eglGetCurrentContext", "eglGetProcAddress"),
                                      ("libGL.so.1", "glXGetCurrentContext", "glXGetProcAddressARB")):
            try:
                dll = ctypes.CDLL(lib)
                have, get = getattr(dll, current), getattr(dll, address)
            except (OSError, AttributeError):
                continue
            have.restype, have.argtypes = ctypes.c_void_p, []
            get.restype, get.argtypes = ctypes.c_void_p, [ctypes.c_char_p]
            if have():
                return lambda name, get=get: get(name.encode())
        return None
    try:
        import glcontext
        return glcontext.default_backend()(mode="detect", glversion=330).load
    except Exception:
        return None


def precompile(source, vertex=None):
    """Compile and link a vertex shader (VERTEX unless given) + source on this thread's current context through ctypes, which
    lets go of Python's lock while the driver works. moderngl keeps the lock, and the first
    compile of a big filter (or of fused nodes) can take the driver seconds: every thread, the
    window too, would stand still. The driver remembers what it compiled, so moderngl's own
    compile of the same source right after is quick. Does nothing when the functions cannot be
    found; whether the program linked."""
    import ctypes
    try:
        load = _gl_loader()
        if load is None:
            return False
        uint, c_int = ctypes.c_uint, ctypes.c_int
        functype = ctypes.WINFUNCTYPE if sys.platform == "win32" else ctypes.CFUNCTYPE

        def fn(name, res, *args):
            addr = load(name)
            if not addr:
                raise OSError(name)
            return functype(res, *args)(addr)
        create_shader = fn("glCreateShader", uint, uint)
        shader_source = fn("glShaderSource", None, uint, c_int, ctypes.POINTER(ctypes.c_char_p), ctypes.c_void_p)
        compile_shader = fn("glCompileShader", None, uint)
        create_program = fn("glCreateProgram", uint)
        attach = fn("glAttachShader", None, uint, uint)
        link = fn("glLinkProgram", None, uint)
        get_programiv = fn("glGetProgramiv", None, uint, uint, ctypes.POINTER(c_int))
        delete_shader = fn("glDeleteShader", None, uint)
        delete_program = fn("glDeleteProgram", None, uint)
    except Exception:
        return False
    prog = create_program()
    shaders = []
    for kind, text in ((0x8B31, vertex or VERTEX), (0x8B30, source)):          # GL_VERTEX_SHADER, GL_FRAGMENT_SHADER
        sh = create_shader(kind)                                      # (stripped, as moderngl does: the same text)
        shader_source(sh, 1, (ctypes.c_char_p * 1)(text.strip().encode("utf-8")), None)
        compile_shader(sh)
        attach(prog, sh)
        shaders.append(sh)
    link(prog)
    ok = c_int(0)
    get_programiv(prog, 0x8B82, ctypes.byref(ok))                   # GL_LINK_STATUS: waits for the driver
    for sh in shaders:
        delete_shader(sh)
    delete_program(prog)
    return bool(ok.value)


def missing():
    """Why filters cannot run on this computer (the panels show it), or None."""
    if use_gles():
        from . import gles
        return None if gles.available() else tr("這台裝置沒有 OpenGL ES 3，預覽和匯出都看不到效果。")
    try:
        import moderngl  # noqa: F401
    except ImportError:
        return tr("效果引擎沒有安裝，預覽和匯出都看不到效果。請執行：python -m pip install moderngl")
    return None


def check(ref):
    """Compile a filter on its own (for the Library and tests): None, or the error text."""
    d = get(ref)
    if d.error:
        return d.error
    if getattr(d, "cpu_only", False):                     # (worked out on the CPU: it has no shader)
        return None
    try:
        Engine()._program(d)
    except FilterError as exc:
        return str(exc)
    return None
