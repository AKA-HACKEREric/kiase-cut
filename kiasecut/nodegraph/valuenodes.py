"""Nodes that work a value out of values on the CPU and draw no picture: the 字串 nodes (design/node-rewrite.md, phase 4).

Each is a FilterDef made here (fx.register), so it is a filter node like any other to the menus, the editor, the panels, copy and
paste - with every input a parameter socket ("param:<name>": a field on its row while nothing is linked in) and typed outputs -
and a function in values.FILTERS that gives its value. The evaluator of pictures never draws one: what it gives reaches a
filter as one value, as an effect parameter does.

    define("str_length", "長度", "字串", "…", [Param("text", "string", "", label="字串")], [("", "int", "長度")], lambda s, out: len(s["text"]))
"""
import math

from .. import fx, textvars
from ..i18n import N_
from . import kinds as K
from . import values

CATEGORY = N_("字串")
MATCH = (N_("包含"), N_("開頭是"), N_("等於"))
CASES = (N_("全部大寫"), N_("全部小寫"), N_("每字首大寫"))
_GLSL_WORDS = ("sign", "length", "mix", "min", "max", "mod", "step", "floor", "round", "input", "output", "float", "int", "bool", "sample", "filter", "common", "texture")
MAX_ITEMS = 100000                           # (nor a list longer)
MAX_TEXT = 100000                            # (no string a node makes is longer than this: 重複 a million times is cut here)
ITEM = "item"                                # (an output's kind: one item of the list the node takes, whatever the list holds)


def define(name, title, description, params, outputs, work, category=CATEGORY):
    """Register value node builtin:nodes/<name>. params: [fx.Param] - its inputs, each a socket with its field; outputs:
    [(output name ("" the only / main one), kind, label)]; work(s, out) -> the value of output `out`, s = {parameter: value now}
    (what is linked in already converted to the parameter's kind)."""
    taken = [p.name for p in params if p.name in fx.RESERVED or p.name in _GLSL_WORDS]
    assert not taken, f"{name}: {taken} are names of the shader's own"     # (it is a filter like any other: its parameters would be uniforms)
    d = fx.FilterDef(fx.BUILTIN + "nodes/" + name, title, "", params, category, description)
    d.outputs = [(o, label) for o, _kind, label in outputs] if len(outputs) > 1 else []
    d.out_label = outputs[0][2]
    for o, kind, _label in outputs:
        d.socket_types[("out", o)] = kind
    fx.register(d)
    kinds = {o: kind for o, kind, _l in outputs}

    lists = [p for p in params if getattr(p, "kind", None) == K.LIST]
    item_of = next((p.name for p in lists if getattr(p, "any_items", False)), None)
    for o, kind, _label in outputs:
        if kind == ITEM:                                           # (取第幾項: one item of the list, of the kind the list holds)
            d.socket_types[("out", o)] = "float"
            d.item_of = item_of

    def run(v, nid, node, out):
        s = v.filter_values(nid, d, strict=True)
        for p in lists:
            name = p.name
            if isinstance(s[name], str):                           # (a list typed into its field is words: "1, 2, 3")
                s[name] = K.parse_list(s[name])
            elif not getattr(p, "any_items", False):               # (a node that reckons: the items as numbers)
                s[name] = K.as_numbers(s[name])
        o = out if out in kinds else outputs[0][0]
        got = work(s, o)
        kind = kinds[o]
        if kind == ITEM:
            have = K.item_kind(s[item_of])
            if got is None:                                        # (no such item: nothing - of pictures, an empty picture)
                return (have, K.Ref(*values.EMPTY)) if have in K.REF_KINDS else None
            return have, got
        if kind == K.LIST:
            got = K.Items(got.kind, got[:MAX_ITEMS]) if isinstance(got, K.Items) else [float(x) for x in list(got)[:MAX_ITEMS]]
        elif kind == K.STRING:
            got = str(got)[:MAX_TEXT]
        elif kind == K.INT:
            got = int(got)
        elif kind == K.BOOL:
            got = bool(got)
        elif kind == K.FLOAT:
            got = float(got)
        return kind, got
    values.FILTERS[name] = run
    return d


def text(name="text", label=N_("字串"), default=""):
    return fx.Param(name, "string", default, label=label)


def whole(name, label, default=0, lo=-MAX_TEXT, hi=MAX_TEXT):
    return fx.Param(name, "int", default, lo, hi, label)


def numbers(name="items", label=N_("列表"), default=""):
    """A parameter that holds a 列表: typed into its field as words ("1, 2, 3"), its socket carries a list."""
    p = fx.Param(name, "string", default, label=label)
    p.kind = K.LIST
    return p


def things(name="items", label=N_("列表"), default=""):
    """A 列表 parameter whose items may be of any kind (words, colours, pictures...): the node hands them on as they are."""
    p = numbers(name, label, default)
    p.any_items = True
    return p


def _piece(s, sep, index):
    """Piece number `index` (from 0; a negative one counts from the end) of s cut at every sep; "" when there is none. An empty
    sep cuts between every two characters."""
    parts = list(s) if sep == "" else s.split(sep)
    i = int(index)
    return parts[i] if -len(parts) <= i < len(parts) else ""


def _count(s, sep):
    return len(s) if sep == "" else len(s.split(sep))


def _slice(s, start, count):
    """`count` characters of s from character `start` (from 0; a negative start counts from the end)."""
    n = len(s)
    a = int(start)
    if a < 0:
        a = max(0, n + a)
    return s[a:a + max(0, int(count))]


def _title(s):
    """Every word's first letter a capital, the rest as written (str.title lowers the rest and breaks at apostrophes)."""
    out, new = [], True
    for ch in s:
        out.append(ch.upper() if new and ch.isalpha() else ch)
        new = not (ch.isalnum() or ch == "'")
    return "".join(out)


def _typed(s, progress):
    """The first part of s, as much of it as progress (0 none, 1 all of it) says: a typewriter."""
    k = min(max(float(progress), 0.0), 1.0)
    return s[:int(round(k * len(s)))]


# -- the basic ones (Blender's string nodes) ---------------------------------------------------------------------------------------
def _linked_words(v, nid, sock):
    """The words linked into input `sock` of value node nid (anything else written out by the table); None: nothing is linked.
    values.NotHere when what is linked cannot be worked out here."""
    link = v.feed(nid, sock)
    if link is None:
        return None
    got = v.out(*link)
    if got is None:
        raise values.NotHere
    words = v.converted(got, link, K.STRING, None, (nid, sock))
    return "" if words is None else str(words)


def _define_join():
    """接合字串: as many inputs as the user adds (node["items"], as a 選單切換's - dynamic.py), put together with the separator between."""
    from .. import dynamic
    name = N_("接合字串")
    about = N_("節點用：照 Blender 的「接合字串」（Join Strings）：把接進來的字串照順序接在一起，中間放分隔字串（空的就直接接）。沒接線的輸入不算；數字、顏色、向量接進來會先寫成字。輸入自己加（把線拉到最下面的空插槽）、刪除（在輸入上按右鍵）")
    made = {}

    def variant(node):
        socks = tuple(s for s, _n in dynamic.items_of(node, "str_join"))
        d = made.get(socks)
        if d is None:
            d = fx.FilterDef(base.ref, name, fx.DEFAULT_EFFECT, [text("sep", N_("分隔"))], CATEGORY, about)
            d.cpu_only = d.nodes_only = True
            d.dynamic = "str_join"
            d.src_label = "字串 1"
            d.inputs = [(s, f"字串 {k + 1}") for k, s in enumerate(socks) if k]
            d.out_label = N_("字串")
            d.socket_types = {("out", ""): "string", ("in", "src"): "string", **{("in", s): "string" for s in socks[1:]}}
            d.variant = variant
            if len(made) > 64:
                made.clear()
            made[socks] = d
        return d
    base = define("str_join", name, about, [text("sep", N_("分隔"))], [("", "string", N_("字串"))], lambda s, out: "")
    base.dynamic = "str_join"
    base.variant = variant

    def run(v, nid, node, out):
        d = variant(node)
        sep = v.filter_values(nid, d, strict=True)["sep"]
        parts = [w for w in (_linked_words(v, nid, sock) for sock in ["src"] + [n for n, _l in d.inputs]) if w is not None]
        return K.STRING, sep.join(parts)[:MAX_TEXT]
    values.FILTERS["str_join"] = run


_define_join()

# -- 格式化: a template whose {names} are the node's inputs ---------------------------------------------------------------------------
import re as _re

FORMAT_SOCKET = "t:"                           # (the socket of {name}: "t:name")
_FIELD = _re.compile(r"\{\{|\}\}|\{([^{}:]*)(?::([^{}]*))?\}")
FORMAT_START = "{a} / {b}"


def template_names(template):
    """The names in the {} of a template, each once, in the order they come ({{ and }} are plain braces; a {} with no name is "值")."""
    out = []
    for m in _FIELD.finditer(str(template)):
        if m.group(0) in ("{{", "}}"):
            continue
        name = m.group(1).strip() or "值"
        if name not in out:
            out.append(name)
    return out


def _shown(got, spec):
    """Value got ((kind, value) or None: nothing linked) as the words {name:spec} stands for: a number by the spec (.2f, 03, +…)."""
    if got is None:
        return ""
    kind, value = got
    if kind in (K.INT, K.FLOAT, K.BOOL):
        x = float(value)
        if not spec:
            return K.number_text(x) if kind != K.INT else str(int(value))
        for number in ((int(round(x)), x) if kind == K.INT or (x == int(x) and not any(c in spec for c in "feEgG%.")) else (x,)):
            try:
                return format(number, spec)
            except (ValueError, TypeError):
                pass
        return K.number_text(x)
    words = value if kind == K.STRING else K.convert(value, kind, K.STRING) if K.can_convert(kind, K.STRING) else ""
    try:
        return format(str(words), spec) if spec else str(words)
    except (ValueError, TypeError):
        return str(words)


def formatted(template, value_of):
    """template with every {name} / {name:spec} put in: value_of(name) -> (kind, value) or None."""
    def put(m):
        if m.group(0) == "{{":
            return "{"
        if m.group(0) == "}}":
            return "}"
        return _shown(value_of(m.group(1).strip() or "值"), m.group(2) or "")
    return _FIELD.sub(put, str(template))[:MAX_TEXT]


def is_format(node):
    return node.get("type") == "filter" and node.get("ref") == fx.BUILTIN + "nodes/str_format"


def _define_format():
    """格式化: the template is the node's own words (node["value"], typed in the node as a 字串 node's), every {name} in it an input."""
    name = N_("格式化字串")
    about = N_("節點用：照 Blender 的「格式化字串」（Format String）：樣板裡寫的每個 {name}（名字自己取，中文也行）都會變成一個輸入插槽，接進來的東西就放在那個位置。數字可以指定寫法：{score:.2f} 是兩位小數、{id:03} 是補 0 到三位、{diff:+} 是正數也寫 +。要寫大括號本身就連打兩個。改樣板時名字不見的插槽，線會斷掉")
    made = {}

    def variant(node):
        names = tuple(template_names(node.get("value", FORMAT_START)))
        d = made.get(names)
        if d is None:
            d = fx.FilterDef(base.ref, name, fx.DEFAULT_EFFECT, [], CATEGORY, about)
            d.cpu_only = d.nodes_only = True
            d.inputs = [(FORMAT_SOCKET + n, n) for n in names]
            d.out_label = N_("字串")
            d.socket_types = {("out", ""): "string", **{("in", FORMAT_SOCKET + n): "any" for n in names}}
            d.variant = variant
            if len(made) > 256:
                made.clear()
            made[names] = d
        return d
    base = define("str_format", name, about, [], [("", "string", N_("字串"))], lambda s, out: "")
    base.variant = variant

    def run(v, nid, node, out):
        def value_of(n):
            link = v.feed(nid, FORMAT_SOCKET + n)
            if link is None:
                return None
            got = v.out(*link)
            if got is None:
                raise values.NotHere
            return got
        return K.STRING, formatted(node.get("value", FORMAT_START), value_of)
    values.FILTERS["str_format"] = run


_define_format()

define("str_length", N_("字串長度"), N_("節點用：照 Blender 的「字串長度」（String Length）：字串有幾個字（空白和換行也算）"),
       [text()], [("", "int", N_("長度"))], lambda s, out: len(s["text"]))
define("str_slice", N_("擷取字串"), N_("節點用：照 Blender 的「擷取字串」（Slice String）：從第幾個字開始取幾個字。位置從 0 開始，負的從最後面數"),
       [text(), whole("start", N_("位置（從 0 開始）"), 0), whole("count", N_("長度"), 10, 0)], [("", "string", N_("字串"))],
       lambda s, out: _slice(s["text"], s["start"], s["count"]))
define("str_replace", N_("取代字串"), N_("節點用：照 Blender 的「取代字串」（Replace String）：把字串裡每一處「尋找」換成「取代成」。尋找是空的就不換"),
       [text(), text("find", N_("尋找")), text("with", N_("取代成"))], [("", "string", N_("字串"))],
       lambda s, out: s["text"].replace(s["find"], s["with"]) if s["find"] else s["text"])
define("str_find", N_("尋找字串"), N_("節點用：照 Blender 的「在字串中尋找」（Find in String）：「尋找」第一次出現在第幾個字（從 0 開始，找不到是 -1），以及一共出現幾次"),
       [text(), text("find", N_("尋找"))], [("position", "int", N_("位置")), ("count", "int", N_("次數"))],
       lambda s, out: (s["text"].count(s["find"]) if s["find"] else 0) if out == "count" else (s["text"].find(s["find"]) if s["find"] else -1))
define("str_match", N_("比對字串"), N_("節點用：字串有沒有包含「比對」、是不是用它開頭、或是不是和它一模一樣；成立輸出真。接到「切換」的開關就是 if"),
       [text(), text("with", N_("比對")), fx.Param("mode", "menu", MATCH[0], label=N_("方式"), items=list(MATCH))], [("", "bool", N_("結果"))],
       lambda s, out: {MATCH[0]: s["with"] in s["text"], MATCH[1]: s["text"].startswith(s["with"])}.get(s["mode"], s["text"] == s["with"]))
# -- cutting --------------------------------------------------------------------------------------------------------------------
define("str_split", N_("拆分字串"), N_("節點用：用分隔字串把字串切成好幾段，取其中第幾段（從 0 開始，負的從最後面數；沒有那一段就是空的），另外給一共幾段。分隔是空的就一個字一段。配迴圈區域可以一段一段處理"),
       [text(), text("sep", N_("分隔"), ","), whole("index", N_("第幾段（從 0 開始）"), 0)], [("piece", "string", N_("那一段")), ("count", "int", N_("段數"))],
       lambda s, out: _count(s["text"], s["sep"]) if out == "count" else _piece(s["text"], s["sep"], s["index"]))
define("str_line", N_("取第幾行"), N_("節點用：字串的第幾行（從 0 開始，負的從最後面數；沒有那一行就是空的）"),
       [text(), whole("index", N_("第幾行（從 0 開始）"), 0)], [("", "string", N_("那一行"))],
       lambda s, out: _piece(s["text"], "\n", s["index"]))
define("str_lines", N_("行數"), N_("節點用：字串有幾行"),
       [text()], [("", "int", N_("行數"))], lambda s, out: _count(s["text"], "\n"))
# -- changing ------------------------------------------------------------------------------------------------------------------
define("str_case", N_("大小寫"), N_("節點用：把英文字母改成全部大寫、全部小寫，或每個字的第一個字母大寫"),
       [text(), fx.Param("mode", "menu", CASES[0], label=N_("方式"), items=list(CASES))], [("", "string", N_("字串"))],
       lambda s, out: {CASES[0]: s["text"].upper(), CASES[1]: s["text"].lower()}.get(s["mode"], _title(s["text"])))
define("str_trim", N_("去空白"), N_("節點用：去掉字串頭尾的空白和換行"),
       [text()], [("", "string", N_("字串"))], lambda s, out: s["text"].strip())
define("str_reverse", N_("反轉字串"), N_("節點用：把字串倒過來"),
       [text()], [("", "string", N_("字串"))], lambda s, out: s["text"][::-1])
define("str_repeat", N_("重複字串"), N_("節點用：把字串重複幾次接在一起"),
       [text(), whole("count", N_("次數"), 2, 0, 10000)], [("", "string", N_("字串"))],
       lambda s, out: (s["text"] * max(0, int(s["count"])))[:MAX_TEXT] if len(s["text"]) * max(0, int(s["count"])) <= MAX_TEXT
       else (s["text"] * (MAX_TEXT // max(1, len(s["text"])) + 1))[:MAX_TEXT])
# -- animating -----------------------------------------------------------------------------------------------------------------
define("str_typewriter", N_("打字機"), N_("節點用：照進度一個字一個字打出來：進度 0 是空的，1 是整個字串。進度自己打關鍵幀或接 LFO、場景時間"),
       [text(), fx.Param("amount", "float", 1.0, 0.0, 1.0, N_("進度"))], [("", "string", N_("字串"))],
       lambda s, out: _typed(s["text"], s["amount"]))

# -- numbers and times written out -------------------------------------------------------------------------------------------------
TIME_STYLES = (N_("時:分:秒"), N_("分:秒.百分秒"), N_("時間碼（時:分:秒:格）"))


def _number(v, decimals, digits, thousands, sign):
    """Number v written with `decimals` places after the point, at least `digits` digits before it (zeros in front), a comma every
    three digits when asked, and a + in front of a positive one when asked."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        v = 0.0
    if v != v or abs(v) == float("inf"):
        v = 0.0
    decimals = min(max(int(decimals), 0), 12)
    body = f"{abs(v):.{decimals}f}"
    whole, _, frac = body.partition(".")
    whole = whole.rjust(min(max(int(digits), 1), 32), "0")
    if thousands:                                                  # (in threes from the right, the zeros in front too)
        parts = []
        while len(whole) > 3:
            parts.insert(0, whole[-3:])
            whole = whole[:-3]
        whole = ",".join([whole] + parts)
    negative = v < 0 and float(body) != 0.0
    return ("-" if negative else "+" if sign and not negative else "") + whole + ("." + frac if frac else "")


def _time(seconds, style, fps):
    """Seconds written as a time: 00:01:23, 1:23.45 or the timecode 00:01:23:15 (the last part: the frame of the second, at fps)."""
    try:
        t = float(seconds)
    except (TypeError, ValueError):
        t = 0.0
    if t != t or abs(t) == float("inf"):
        t = 0.0
    neg, t = ("-" if t < 0 else ""), abs(t)
    if style == TIME_STYLES[1]:
        cs = int(round(t * 100))
        return f"{neg}{cs // 6000}:{cs // 100 % 60:02d}.{cs % 100:02d}"
    if style == TIME_STYLES[2]:
        rate = max(1, int(round(fps)))                            # (23.976, 29.97: 24 / 30 frames to a "second", as on the timeline)
        frames = int(round(t * fps))
        s = frames // rate
        return f"{neg}{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}:{frames % rate:02d}"
    s = int(t)
    return f"{neg}{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}"


define("str_number", N_("數字轉文字"), N_("節點用：把數字寫成字，可以指定小數幾位、整數至少幾位（前面補 0）、要不要千分位的逗號、正數要不要寫 +。直接把數字接到字串也行，那樣是原樣寫出（最多四位小數）"),
       [fx.Param("value", "float", 0.0, -1e12, 1e12, N_("數值")), whole("decimals", N_("小數位數"), 0, 0, 12), whole("digits", N_("整數至少幾位"), 1, 1, 32),
        fx.Param("thousands", "bool", False, label=N_("千分位逗號")), fx.Param("plus", "bool", False, label=N_("正數寫 +"))],
       [("", "string", N_("字串"))], lambda s, out: _number(s["value"], s["decimals"], s["digits"], s["thousands"], s["plus"]))


def _define_time():
    d = define("str_time", N_("時間格式"), N_("節點用：把秒數寫成時間：時:分:秒（00:01:23）、分:秒.百分秒（1:23.45），或時間碼（00:01:23:15，最後是那一秒的第幾格，照專案的影格率）。秒數接「場景時間」的秒就是片段的時間"),
               [fx.Param("seconds", "float", 0.0, -1e9, 1e9, N_("秒")), fx.Param("style", "menu", TIME_STYLES[0], label=N_("樣式"), items=list(TIME_STYLES))],
               [("", "string", N_("字串"))], lambda s, out: "")

    def run(v, nid, node, out):                                    # (the timecode needs the frame rate: the evaluator's)
        s = v.filter_values(nid, d, strict=True)
        return K.STRING, _time(s["seconds"], s["style"], v.fps)
    values.FILTERS["str_time"] = run


_define_time()

# -- 列表 (lists of numbers) ----------------------------------------------------------------------------------------------------------
LISTS = N_("列表")
STATS = (N_("總和"), N_("平均"), N_("最大"), N_("最小"), N_("中位數"))


def _item(xs, index, wrap):
    """Item `index` of xs (from 0; a negative one counts from the end); past its ends 0 - or, with wrap, counted round again."""
    n, i = len(xs), int(index)
    none = None if isinstance(xs, K.Items) else 0.0                # (a list of things: nothing, not the number 0)
    if not n:
        return none
    if wrap:
        return xs[i % n]
    return xs[i] if -n <= i < n else none


def _sorted(xs, reverse):
    """xs from small to large - numbers, words, vectors and colours part by part; pictures and outlines keep their order."""
    if isinstance(xs, K.Items) and xs.kind in K.REF_KINDS:
        return K.like(xs, xs[::-1] if reverse else xs)
    try:
        return K.like(xs, sorted(xs, reverse=bool(reverse)))
    except TypeError:
        return xs


def _joined(a, b):
    """b after a, as a list of the kind a is (b's items converted to it; what cannot be is left out)."""
    ka, kb = K.item_kind(a), K.item_kind(b)
    if ka == kb or (not a and isinstance(b, K.Items)):
        return K.like(b if not a else a, list(a) + list(b))
    out = list(a)
    for x in b:
        try:
            out.append(K.convert(x, kb, ka))
        except K.NoConversion:
            pass
    return K.like(a, out)


def _stat(xs, how):
    if not xs:
        return 0.0
    if how == STATS[0]:
        return sum(xs)
    if how == STATS[1]:
        return sum(xs) / len(xs)
    if how == STATS[2]:
        return max(xs)
    if how == STATS[3]:
        return min(xs)
    ys = sorted(xs)
    m = len(ys) // 2
    return ys[m] if len(ys) % 2 else (ys[m - 1] + ys[m]) / 2.0


def _range(start, step, count):
    n = min(max(int(count), 0), MAX_ITEMS)
    return [float(start) + float(step) * i for i in range(n)]


define("list_value", N_("列表"), N_("節點用：一串數字，用逗號隔開打在欄位裡（1, 2, 3）。接到數字的插槽是它的第一個數字，接到字串會寫成「1, 2, 3」，向量和它互相轉換"),
       [numbers(default="1, 2, 3")], [("", "list", N_("列表"))], lambda s, out: s["items"], category=LISTS)
define("list_range", N_("數列"), N_("節點用：從「開始」起，每次加「間隔」，一共幾個數字的列表（0, 1, 2, 3…）"),
       [fx.Param("start", "float", 0.0, -1e9, 1e9, N_("開始")), fx.Param("gap", "float", 1.0, -1e9, 1e9, N_("間隔")), whole("count", N_("個數"), 5, 0, MAX_ITEMS)],
       [("", "list", N_("列表"))], lambda s, out: _range(s["start"], s["gap"], s["count"]), category=LISTS)
define("list_item", N_("取第幾項"), N_("節點用：列表的第幾項（從 0 開始，負的從最後面數）。列表裝什麼，拿出來的就是什麼：數字、字串、顏色、向量、圖像或路徑。超過範圍時數字列表是 0、其他的是空的；打開「超過就從頭再數」就繞回去。配迴圈區域的「第幾次」可以一項一項拿"),
       [things(), whole("index", N_("第幾項（從 0 開始）"), 0), fx.Param("wrap", "bool", False, label=N_("超過就從頭再數"))], [("", ITEM, N_("項目"))],
       lambda s, out: _item(s["items"], s["index"], s["wrap"]), category=LISTS)
define("list_length", N_("列表長度"), N_("節點用：列表有幾項"),
       [things()], [("", "int", N_("長度"))], lambda s, out: len(s["items"]), category=LISTS)
define("list_stat", N_("列表統計"), N_("節點用：列表所有數字的總和、平均、最大、最小或中位數。空的列表是 0"),
       [numbers(), fx.Param("how", "menu", STATS[0], label=N_("方式"), items=list(STATS))], [("", "float", N_("數值"))],
       lambda s, out: _stat(s["items"], s["how"]), category=LISTS)
define("list_sort", N_("排序列表"), N_("節點用：把列表從小排到大（打開「反向」就從大排到小）。字串照字的順序排；圖像和路徑的列表不能比大小，只有「反向」會把它倒過來"),
       [things(), fx.Param("reverse", "bool", False, label=N_("反向"))], [("", "list", N_("列表"))],
       lambda s, out: _sorted(s["items"], s["reverse"]), category=LISTS)
define("list_join", N_("接合列表"), N_("節點用：把 B 接在 A 後面成為一個列表。數字接進來就是只有一個數字的列表，所以也能拿來把一個數字加到列表最後面。兩邊裝的東西不一樣時，B 的每一項先轉成 A 的那一種"),
       [things("a", "A"), things("b", "B")], [("", "list", N_("列表"))], lambda s, out: _joined(s["a"], s["b"]), category=LISTS)
define("list_slice", N_("擷取列表"), N_("節點用：從第幾項開始取幾項。位置從 0 開始，負的從最後面數"),
       [things(), whole("start", N_("位置（從 0 開始）"), 0), whole("count", N_("個數"), 3, 0, MAX_ITEMS)], [("", "list", N_("列表"))],
       lambda s, out: K.like(s["items"], _slice(list(s["items"]), s["start"], s["count"])), category=LISTS)
define("list_reverse", N_("反轉列表"), N_("節點用：把列表倒過來"),
       [things()], [("", "list", N_("列表"))], lambda s, out: K.like(s["items"], list(s["items"])[::-1]), category=LISTS)


def _define_make():
    """組成列表: every link let go on its one input is an item, in the order they were linked (node["items"], as a 接合字串's
    inputs; the editor draws them as one socket). The list is of the kind its first item is - numbers, words, colours, vectors,
    pictures, outlines - and the others are converted to it; a list linked in gives its items."""
    from .. import dynamic
    name = N_("組成列表")
    about = N_("節點用：把接進來的東西排成一個列表。一個插槽可以接很多條線，先接的排前面（把線頭在插槽上拖到別的位置可以調順序）。整個列表是同一種東西，看第一條線接的是什麼：數字、字串、顏色、向量、圖像或路徑；後面接的會轉成那一種。接進來的如果本身是列表，它的每一項都排進來")
    made = {}

    def variant(node):
        socks = tuple(s for s, _n in dynamic.items_of(node, "list_make"))
        d = made.get(socks)
        if d is None:
            d = fx.FilterDef(base.ref, name, fx.DEFAULT_EFFECT, [], LISTS, about)
            d.cpu_only = d.nodes_only = True
            d.dynamic = "list_make"
            d.src_label = "項目 1"
            d.inputs = [(s, f"項目 {k + 1}") for k, s in enumerate(socks) if k]
            d.out_label = N_("列表")
            d.socket_types = {("out", ""): "list", ("in", "src"): "any", **{("in", s): "any" for s in socks[1:]}}
            d.variant = variant
            if len(made) > 64:
                made.clear()
            made[socks] = d
        return d
    base = define("list_make", name, about, [], [("", "list", N_("列表"))], lambda s, out: [], category=LISTS)
    base.dynamic = "list_make"
    base.variant = variant

    def run(v, nid, node, out):
        d = variant(node)
        kind, items = None, []
        for sock in ["src"] + [n for n, _l in d.inputs]:
            link = v.feed(nid, sock)
            if link is None:
                continue
            flow = v.flow(link)                                    # (what really comes along the link: a value's kind, a picture, outlines, a list)
            if flow is None:
                continue
            if kind is None and flow in K.REF_KINDS:
                kind = flow
            if kind in K.REF_KINDS:                                # (pictures / outlines: the outputs that give them; a list of them, its items)
                got = v.raw(*link) if flow == K.LIST else None
                if got is not None and isinstance(got[1], K.Items) and got[1].kind in K.REF_KINDS:
                    items += list(got[1])
                else:
                    items.append(K.Ref(*link))
                continue
            got = v.out(*link)
            if got is None:
                raise values.NotHere
            have, value = got
            if have == K.LIST:                                     # (a list: its items)
                have, some = K.item_kind(value), list(value)
            else:
                have, some = (K.FLOAT, [K.convert(value, have, K.FLOAT)]) if have in K.NUMBER_ITEMS else (have, [value])
            if kind is None:
                kind = have
            for x in some:
                if have != kind:
                    x = v.converted((have, x), link, kind, None, (nid, sock))
                    if x is None:
                        continue
                items.append(x)
        items = items[:MAX_ITEMS]
        return K.LIST, (items if kind in (None, K.FLOAT) else K.Items(kind, items))
    values.FILTERS["list_make"] = run


_define_make()

# -- 亂碼→解碼: the string comes out of scrambled characters one by one ------------------------------------------------------------
SCRAMBLE_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789#%&@$?"


def _scrambled(s, amount, chars, seed, phase):
    """s with its first part as written - as much as amount (0 none, 1 all) says - and every character after it one of `chars`,
    picked by the seed, its place, how many are out already and the phase (so it changes as the amount goes on, and with the
    phase when something moves that). Spaces and line breaks stay; with no chars the rest is left as written."""
    from . import zones
    k = min(max(float(amount), 0.0), 1.0)
    n = int(round(k * len(s)))
    chars = [c for c in str(chars) if not c.isspace()]
    if not chars:
        return s
    step = int(math.floor(float(phase)))
    out = list(s[:n])
    for i in range(n, len(s)):
        ch = s[i]
        out.append(ch if ch.isspace() else chars[int(zones.random_float(int(seed) * 7919 + step * 104729 + n, i) * len(chars)) % len(chars)])
    return "".join(out)


define("str_scramble", N_("亂碼解碼"), N_("節點用：字串從亂碼裡一個字一個字解出來：進度 0 全是亂碼，1 是整個字串。亂碼用「亂碼用字」裡的字，空白和換行不變；進度每前進一個字亂碼就換一次，「亂碼相位」接場景時間的影格就會一直閃"),
       [text(), fx.Param("amount", "float", 1.0, 0.0, 1.0, N_("進度")), text("chars", N_("亂碼用字"), SCRAMBLE_CHARS), whole("seed", N_("種子"), 0, 0, 1000000),
        fx.Param("phase", "float", 0.0, -1e9, 1e9, N_("亂碼相位"))], [("", "string", N_("字串"))],
       lambda s, out: _scrambled(s["text"], s["amount"], s["chars"], s["seed"], s["phase"]))

# -- 日期時間: a start typed in, running with the clip's time ------------------------------------------------------------------------
DATE_STYLES = (N_("年-月-日 時:分:秒"), N_("VHS（DEC. 10 2026 PM 9:30）"), N_("時:分:秒"), N_("年/月/日"))
DATE_START = "2026-01-01 00:00:00"
_MONTHS = ("JAN.", "FEB.", "MAR.", "APR.", "MAY", "JUN.", "JUL.", "AUG.", "SEP.", "OCT.", "NOV.", "DEC.")


def parse_date(words):
    """The date and time `words` say ("2026-12-10 21:30:00"; / for -, the seconds or the whole time may be left out); None: none."""
    import datetime
    w = " ".join(str(words).replace("/", "-").replace("T", " ").split())
    for form in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(w, form)
        except ValueError:
            pass
    return None


def _date(start, seconds, style):
    import datetime
    at = parse_date(start) or parse_date(DATE_START)
    try:
        at = at + datetime.timedelta(seconds=float(seconds))
    except (OverflowError, ValueError):
        pass
    if style == DATE_STYLES[1]:
        return f"{_MONTHS[at.month - 1]} {at.day} {at.year} {'AM' if at.hour < 12 else 'PM'} {at.hour % 12 or 12}:{at.minute:02d}"
    if style == DATE_STYLES[2]:
        return f"{at.hour:02d}:{at.minute:02d}:{at.second:02d}"
    if style == DATE_STYLES[3]:
        return f"{at.year}/{at.month:02d}/{at.day:02d}"
    return f"{at.year}-{at.month:02d}-{at.day:02d} {at.hour:02d}:{at.minute:02d}:{at.second:02d}"


def _define_date():
    d = define("str_date", N_("日期時間"), N_("節點用：從「開始」的日期時間（打成 2026-12-10 21:30:00）起，跟著片段的時間一秒一秒往前走，像錄影機、監視器畫面上的時間。「加秒數」可以再往前或往後推，樣式從選單選"),
               [text("start", N_("開始"), DATE_START), fx.Param("add", "float", 0.0, -1e10, 1e10, N_("加秒數")),
                fx.Param("style", "menu", DATE_STYLES[0], label=N_("樣式"), items=list(DATE_STYLES))],
               [("", "string", N_("字串"))], lambda s, out: "")

    def run(v, nid, node, out):                                    # (it runs with the clip's time: the evaluator's)
        s = v.filter_values(nid, d, strict=True)
        return K.STRING, _date(s["start"], v.t / 1_000_000 + float(s["add"]), s["style"])
    values.FILTERS["str_date"] = run


_define_date()

# -- 分離時間: a time as the numbers it is made of --------------------------------------------------------------------------------------
TIME_SOURCES = (N_("系統時間"), N_("持續時間"), N_("從「開始」起算"))
TIME_PARTS = (("year", "int", N_("年")), ("month", "int", N_("月")), ("day", "int", N_("日")), ("weekday", "int", N_("星期（1–7）")),
              ("hour", "int", N_("時（0–23）")), ("hour12", "int", N_("時（1–12）")), ("minute", "int", N_("分")), ("second", "int", N_("秒")),
              ("exact", "float", N_("秒（含小數）")), ("half", "string", "AM / PM"), ("part", "float", N_("一天過了多少（0–1）")))


def time_parts(source, clip_s, start, add):
    """{output of 分離時間: its value} at clip_s seconds of the clip. 持續時間 has no date: its 日 are the whole days gone by."""
    import datetime
    try:
        if source == TIME_SOURCES[1]:
            s = max(0.0, round(clip_s + add, 6))                  # (a frame's time may be a hair short of its second)
            days, rest = divmod(s, 86400.0)
            at, date = datetime.datetime(2000, 1, 1) + datetime.timedelta(seconds=rest), (0, 0, int(days), 0)
        else:
            if source == TIME_SOURCES[2]:
                at = (parse_date(start) or parse_date(DATE_START)) + datetime.timedelta(seconds=clip_s + add)
            else:
                at = datetime.datetime.fromtimestamp(textvars.now() + add)
            date = (at.year, at.month, at.day, at.isoweekday())
    except (OverflowError, ValueError, OSError):                   # (a date no calendar goes to)
        at, date = datetime.datetime(2000, 1, 1), (0, 0, 0, 0)
    exact = at.second + at.microsecond / 1e6
    return dict(zip(("year", "month", "day", "weekday"), date), hour=at.hour, hour12=at.hour % 12 or 12, minute=at.minute, second=at.second,
                exact=exact, half="AM" if at.hour < 12 else "PM", part=(at.hour * 3600 + at.minute * 60 + exact) / 86400.0)


def _define_split():
    start = text("start", N_("開始"), DATE_START)
    start.show = [("origin", False, [TIME_SOURCES[2]])]
    d = define("time_split", N_("分離時間"), N_("節點用：把時間拆成一個一個數值：年、月、日、星期（一是 1，日是 7）、時、分、秒、AM / PM，還有一天過了多少（0 是午夜，0.5 是中午）。時間可以是電腦的時鐘、片段出現後過了多久（這時沒有年月，「日」是過了幾天），或從自己打的日期時間起算。「加秒數」可以往前或往後推"),
               [fx.Param("origin", "menu", TIME_SOURCES[0], label=N_("時間"), items=list(TIME_SOURCES)), start,
                fx.Param("add", "float", 0.0, -1e10, 1e10, N_("加秒數"))], list(TIME_PARTS), lambda s, out: 0, category=fx.get(fx.BUILTIN + "nodes/time").category)
    kinds = {name: kind for name, kind, _label in TIME_PARTS}

    def run(v, nid, node, out):
        s = v.filter_values(nid, d, strict=True)
        out = out if out in kinds else "year"
        return kinds[out], time_parts(s["origin"], v.t / 1_000_000, s["start"], float(s["add"]))[out]
    values.FILTERS["time_split"] = run


_define_split()
SPLIT_REF = fx.BUILTIN + "nodes/time_split"

LIST_REFS = tuple(fx.BUILTIN + "nodes/" + n for n in ("list_value", "list_range", "list_item", "list_length", "list_stat", "list_sort", "list_join",
                                                      "list_slice", "list_reverse", "list_make"))
# -- what the project says: names, and the time on the timeline ------------------------------------------------------------------------
def _define_sources():
    names = define("names", N_("名稱"), N_("節點用：專案的名稱（專案檔的檔名）、這個效果所在片段的名稱、那個片段所在軌道的名稱，各是一個字串。拿來自動標示畫面，不用每個片段自己打字"),
                   [], [("project", "string", N_("專案")), ("clip", "string", N_("片段")), ("track", "string", N_("軌道"))], lambda s, out: "")
    values.FILTERS["names"] = lambda v, nid, node, out: (K.STRING, str(v.names().get(out or "project", "")))
    kinds = {"seconds": K.FLOAT, "frame": K.INT, "timecode": K.STRING}
    define("timeline_time", N_("時間線時間"), N_("節點用：片段所在時間線上現在的時間（片段的起點加上片段自己的時間）：秒、影格，和時間碼（00:01:23:15，最後是那一秒的第幾格）。「場景時間」給的是片段自己的時間，從片段開頭算"),
           [], [("seconds", "float", N_("秒")), ("frame", "int", N_("影格")), ("timecode", "string", N_("時間碼"))], lambda s, out: "")

    def run(v, nid, node, out):
        out = out if out in kinds else "seconds"
        t = v.level_seconds()
        return kinds[out], (t if out == "seconds" else int(round(t * v.fps)) if out == "frame" else _time(t, TIME_STYLES[2], v.fps))
    values.FILTERS["timeline_time"] = run


_define_sources()
SOURCE_REFS = (fx.BUILTIN + "nodes/names", fx.BUILTIN + "nodes/timeline_time")


# -- sizes: how many px a source or a canvas has, and a number moved from one range into another ----------------------------------------------
PROJECT_CANVAS = "@project"                  # (node["canvas"] of a 畫布解析度: the project's own canvas; "" the canvas of the clip's level, else a compound's id)
SIZE_OUTS = [("width", "float", N_("寬")), ("height", "float", N_("高")), ("size", "vec3", N_("尺寸"))]
SOURCE_PICTURES = ("image", "video", "compound", "track")


def size_outputs(wh, out):
    """(kind, value) of output `out` of a 解析度 node whose size is wh = (width, height)."""
    w, h = float(wh[0]), float(wh[1])
    if out == "height":
        return K.FLOAT, h
    if out == "size":
        return K.VEC3, [w, h, 0.0]
    return K.FLOAT, w


def source_size(v, nid):
    """(width, height) of the picture linked into 來源解析度 node nid as it is in its file or compound - through the nodes in between (a blur
    does not change what the picture is); nothing linked in: the media of the clip the effect is on. The size of the effect's own picture
    where that is not known (a shape, a text…)."""
    from . import graph as G                 # (graph.py reaches back into this module)
    link = v.feed(nid, "pic")
    if link is None:
        return v.world("clip") or v.disp
    seen = set()
    nodes = v.graph["nodes"]
    cur = link[0]
    while cur in nodes and cur not in seen:
        seen.add(cur)
        node = nodes[cur]
        kind = node.get("type")
        if kind == G.REROUTE or kind == G.FILTER and not node.get("mute") and not G.is_cpu_only(node):
            up = v.feed(cur, "src")
            if up is None:
                break
            cur = up[0]
            continue
        if kind == G.SOURCE and node.get("kind") in SOURCE_PICTURES:
            return v.world("source", cur) or v.disp
        if kind == G.INPUT:
            return v.world("clip") or v.disp
        break
    return v.disp


def canvas_size(v, nid, node):
    """(width, height) of the canvas 畫布解析度 node nid reads: the project's, a compound's, or - by default - the one the clip is on."""
    which = str(node.get("canvas") or "")
    return v.world("canvas", "project" if which == PROJECT_CANVAS else which) or v.disp


def _define_sizes():
    define("source_resolution", N_("來源解析度"),
           N_("節點用：一張圖原本的大小，單位是像素：接一張圖片、影片、複合片段或軌道的節點進來，量的是檔案或複合片段本來的寬高（中間經過模糊、變換這些節點不影響）。什麼都沒接就量這個片段自己的素材。形狀、文字這些沒有原本大小的，給目前畫面的大小。輸出寬、高（兩個數字），和一個向量 (寬, 高, 0)"),
           [], SIZE_OUTS, lambda s, out: 0.0, category=N_("輸入"))
    d = fx.get(fx.BUILTIN + "nodes/source_resolution")
    d.inputs = [("pic", N_("圖像"))]
    d.socket_types[("in", "pic")] = "image"
    values.FILTERS["source_resolution"] = lambda v, nid, node, out: size_outputs(source_size(v, nid), out or "width")
    define("canvas_resolution", N_("畫布解析度"),
           N_("節點用：畫布的大小，單位是像素。預設是這個片段所在的那張畫布（專案的畫布，或它在某個複合片段裡就是那個複合片段的畫布），也可以在節點上改選專案的畫布或任何一個複合片段的畫布。輸出寬、高（兩個數字），和一個向量 (寬, 高, 0)"),
           [], SIZE_OUTS, lambda s, out: 0.0, category=N_("輸入"))
    values.FILTERS["canvas_resolution"] = lambda v, nid, node, out: size_outputs(canvas_size(v, nid, node), out or "width")


_define_sizes()
SIZE_REFS = tuple(fx.BUILTIN + "nodes/" + n for n in ("source_resolution", "canvas_resolution"))


def is_canvas(node):
    return node.get("type") == "filter" and node.get("ref") == fx.BUILTIN + "nodes/canvas_resolution"


define("range_convert", N_("範圍轉換"),
       N_("節點用：把一個數字從一段範圍換到另一段：「來源最小、來源最大」換成「目標最小、目標最大」，按比例換算（來源的最小換成目標的最小，最大換成目標的最大，中間照比例）。超出來源範圍的數字會照比例延伸出去，不會被卡住。要限制範圍、階梯或平滑，用「映射範圍」"),
       [fx.Param("value", "float", 0.0, -1e9, 1e9, N_("數值")), fx.Param("from_min", "float", 0.0, -1e9, 1e9, N_("來源最小")),
        fx.Param("from_max", "float", 1.0, -1e9, 1e9, N_("來源最大")), fx.Param("to_min", "float", 0.0, -1e9, 1e9, N_("目標最小")),
        fx.Param("to_max", "float", 1.0, -1e9, 1e9, N_("目標最大"))],
       [("", "float", N_("結果"))],
       lambda s, out: values.remap(s["value"], s["from_min"], s["from_max"], s["to_min"], s["to_max"], 4, "線性", False), category=N_("轉換器"))


# -- 全局參數: a value of the global parameter rack (rack.py) - an LFO's, a sound's, a 動態追蹤's, an expression's ------------------
# The node keeps which parameter it reads: node["value"] its name, node["kind"] its kind (rack.KINDS) - chosen in the node
# (edit.set_graph_rack), and its outputs are that kind's only: a number one 數字, a vector 向量 and its X, Y (Z), a colour 顏色, ...
RACK_KINDS = {"number": K.FLOAT, "int": K.INT, "bool": K.BOOL, "menu": K.FLOAT, "vec2": K.VEC2, "vec3": K.VEC3, "color": K.COLOR,
              "text": K.STRING, "font": K.FONT}
RACK_LABELS = {"number": N_("數字"), "int": N_("整數"), "bool": N_("開關"), "menu": N_("數字"), "vec2": N_("向量"), "vec3": N_("向量"),
               "color": N_("顏色"), "text": N_("字串"), "font": N_("字體")}
AXES = {"vec2": ("x", "y"), "vec3": ("x", "y", "z")}
RACK_REF = fx.BUILTIN + "nodes/rack_value"
RACK_NOTHING = {K.FLOAT: 0.0, K.INT: 0, K.BOOL: False, K.VEC2: [0.0, 0.0], K.VEC3: [0.0, 0.0, 0.0], K.COLOR: [0.0, 0.0, 0.0, 1.0],
                K.STRING: "", K.FONT: ""}


def is_rack(node):
    return node.get("type") == "filter" and node.get("ref") == RACK_REF


def rack_outputs(kind):
    """[(output, kind, label)] of a 全局參數 node reading a parameter of rack kind `kind` (None: not chosen yet - a number)."""
    kind = kind if kind in RACK_KINDS else "number"
    out = [("", RACK_KINDS[kind], RACK_LABELS[kind])]
    return out + [(a, K.FLOAT, a.upper()) for a in AXES.get(kind, ())]


def _rack_value(got, kind, out):
    """(kind, value) of output `out` of a node set to rack kind `kind`; got: (kind, value) of the parameter now, None when it is gone."""
    kind = kind if kind in RACK_KINDS else "number"
    if out in ("x", "y", "z"):
        v = got[1] if got is not None else None
        i = "xyz".index(out)
        return K.FLOAT, float(v[i]) if isinstance(v, (list, tuple)) and len(v) > i else 0.0
    dst = RACK_KINDS[kind]
    if got is None:
        return dst, RACK_NOTHING[dst]
    have, v = got
    if have == "menu":                                             # (a menu's value is the choice's number, as expressions read it)
        have, v = "number", 0.0
    src = RACK_KINDS.get(have, K.FLOAT)
    if src == dst:
        return dst, v
    try:
        return dst, K.convert(v, src, dst)
    except Exception:                                              # (the parameter changed kind: nothing of the node's)
        return dst, RACK_NOTHING[dst]


def _define_rack():
    name = N_("全局參數")
    about = N_("節點用：全局參數架裡一個參數現在的值，在節點裡選是哪一個。只顯示那個參數的類型：數字、向量（和它的 X、Y）、顏色、字串…。"
               "LFO、聲音、動態追蹤、表達式做出來的值都拿得到")
    made = {}

    def variant(node):
        kind = node.get("kind") if node.get("kind") in RACK_KINDS else "number"
        d = made.get(kind)
        if d is None:
            d = fx.FilterDef(RACK_REF, name, fx.DEFAULT_EFFECT, [], N_("輸入"), about)
            d.cpu_only = d.nodes_only = True
            outs = rack_outputs(kind)
            d.outputs = [(o, label) for o, _k, label in outs] if len(outs) > 1 else []
            d.out_label = outs[0][2]
            d.socket_types = {("out", o): k for o, k, _l in outs}
            d.variant = variant
            made[kind] = d
        return d
    base = define("rack_value", name, about, [], [("", "float", N_("數字"))], lambda s, out: 0.0, category=N_("輸入"))
    base.variant = variant

    def run(v, nid, node, out):
        return _rack_value(v.rack().get(str(node.get("value") or "")), node.get("kind"), out or "")
    values.FILTERS["rack_value"] = run


_define_rack()
TIMED_REFS = tuple(fx.BUILTIN + "nodes/" + n for n in ("str_date", "time_split", "timeline_time", "rack_value"))   # (what they give moves with the time: never still)

REFS = tuple(fx.BUILTIN + "nodes/" + n for n in ("str_join", "str_length", "str_slice", "str_replace", "str_find", "str_match", "str_split", "str_line",
                                                 "str_lines", "str_case", "str_trim", "str_reverse", "str_repeat", "str_typewriter", "str_number", "str_time", "str_scramble", "str_date", "str_format"))
