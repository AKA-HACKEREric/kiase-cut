"""Fusing nodes: a chain / tree of pointwise nodes drawn in ONE pass instead of one pass each.

A pointwise filter reads its pictures only at the pixel it draws (src(uv), input_x(uv) with the very uv it was given), so the
filter that feeds it can be called right there instead of drawing its picture first: a node that is not the last of the group
is never written to a texture or read back. On the card every node of a graph costs a full read and write of a picture (about
1.4 ms at 1080p, memory bound), a fused group costs one.

can_fuse(d) says whether a filter is pointwise (from its code); build() writes the one filter of a group: every node's code, its
parameters and functions renamed n<i>_..., glued together; its pictures from outside are the @inputs e0, e1...
The in-between values stay 32-bit floats (the unfused nodes round them to 16-bit), so a result may differ in the last bit."""
import copy
import hashlib
import re

from . import fx

import os

enabled = os.environ.get("KIASECUT_NOFUSE") != "1"                # (KIASECUT_NOFUSE=1: every node is drawn on its own, to compare)
numbers_once = os.environ.get("KIASECUT_NUMBERS_WHOLE") != "1"      # (KIASECUT_NUMBERS_WHOLE=1: a number that is the same everywhere is drawn as a picture of the full size, to compare: nodegraph.single_pixels)
bad = set()                                         # keys of fused filters that did not compile: those groups are drawn node by node
MAX_NODES = 16                                      # nodes in a group (a longer chain is cut into groups)
MAX_EXTERNAL = 6                                    # pictures from outside a group (a texture unit each)
MAX_UNIFORMS = 900                                  # uniform slots of a group: NVIDIA links no more than 1024 in a fragment shader ("constant register limit
                                                    # exceeded"), and every float of a curve's 128 takes a whole one - two RGB 曲線 (4 curves each) were past it

_COMMENTS = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)
_EFFECT = re.compile(r"\bvec4\s+effect\s*\(\s*vec2\s+(\w+)\s*\)\s*\{")
_UVFUNC = re.compile(r"\b(?:vec4|vec3|vec2|float|int|bool|void)\s+(\w+)\s*\(\s*vec2\s+(\w+)\s*\)\s*\{")
_CALL = re.compile(r"(?<![\w.])(src|input_\w+)\s*\(")
_FORBIDDEN = re.compile(r"(?<![\w.])(original|extra|texture|textureLod|texelFetch|textureSize|pass_index|pass_px|src_px|extra_px|"
                        r"source|original_|extra_|fragColor)\b|^\s*#\s*(?!define\b|undef\b)|\bdiscard\b|##", re.M)
_GLOBAL_IO = re.compile(r"(?:^|[;}])\s*(?:in|out|uniform|layout|varying|attribute)\b")
_MACRO = re.compile(r"^\s*#\s*define\s+(\w+)", re.M)
_STRUCT = re.compile(r"\bstruct\s+(\w+)")
_DECL = re.compile(r"(?:^|[;}])[ \t]*(?:const\s+)?(?:float|int|bool|uint|void|vec[234]|ivec[234]|bvec[234]|mat[234])\s+(\w+)\s*(?=[(\[=;,])", re.M)


def strip(code):
    return _COMMENTS.sub(" ", code)


def _match(text, i, open_, close):
    """Index just past the bracket that closes the one at text[i]."""
    depth = 0
    for j in range(i, len(text)):
        if text[j] == open_:
            depth += 1
        elif text[j] == close:
            depth -= 1
            if depth == 0:
                return j + 1
    return -1


def _top_level(text):
    """The text with everything inside braces and parentheses taken out (the brackets stay, empty): what is declared at the top
    of a file is left."""
    out, depth = [], 0
    for ch in text:
        if ch in "{(":
            if depth == 0:
                out.append(ch)
            depth += 1
        elif ch in "})":
            depth -= 1
            if depth == 0:
                out.append(ch)
        elif depth == 0:
            out.append(ch)
    return "".join(out)


def analyse(d):
    """None when filter d cannot be fused, else (the effect's uv name, the names it declares at the top of its code), kept on d."""
    got = getattr(d, "_fuse", False)
    if got is not False:
        return got
    d._fuse = None
    if d.error or d.passes != 1 or d.particles or d.levels or d.extras or d.shared or d.skips or d.precise:
        return None
    code = strip(d.code)
    if _FORBIDDEN.search(code):
        return None
    m = _EFFECT.search(code)
    if m is None:
        return None
    uv = m.group(1)
    if not _own_uv(code, _CALL):
        return None
    top = re.sub(r"^\s*#.*$", ";", _top_level(code), flags=re.M)
    if _GLOBAL_IO.search(top):
        return None
    if re.search(r"(?:float|int|bool|uint|vec[234]|ivec[234]|mat[234])\s+\w+\s*(?:\[\s*\w*\s*\])?\s*,", top):         # (float a, b; is not read)
        return None
    names = set(_DECL.findall(top)) | set(_MACRO.findall(code)) | set(_STRUCT.findall(code))
    names -= set(re.findall(r"^\s*#\s*undef\s+(\w+)", code, re.M))             # (a macro that is undone again - rot, mix - only lives inside its own text)
    names.discard("main")
    d._fuse = (uv, names)
    return d._fuse


def _own_uv(code, calls):
    """Whether every one of the calls that read a picture (a pattern up to the open bracket) in code is given the very uv of the pixel drawn."""
    funcs = {}                                                      # name -> (its vec2 parameter, start, end) of the functions that take only a uv
    for f in _UVFUNC.finditer(code):
        end = _match(code, f.end() - 1, "{", "}")
        if end > 0:
            funcs[f.group(1)] = (f.group(2), f.end() - 1, end)
    if "effect" not in funcs:
        return False

    def inside(pos):
        """(name, parameter) of the one-uv function pos is in, or None."""
        return next(((n, v[0]) for n, v in funcs.items() if v[1] <= pos < v[2]), None)

    def arg_at(open_paren):
        close = _match(code, open_paren, "(", ")")
        return code[open_paren + 1:close - 1].strip() if close > 0 else None
    reading = set()                                                 # the functions that read a picture, and the ones that call them: all at their own uv
    todo = []
    for c in calls.finditer(code):                                  # (every picture is read at the uv a function was given)
        at = inside(c.start())
        if at is None or arg_at(c.end() - 1) != at[1]:
            return False
        todo.append(at[0])
    while todo:
        name = todo.pop()
        if name in reading:
            continue
        reading.add(name)
        for c in re.finditer(r"(?<![\w.])%s\s*\(" % re.escape(name), code):
            if re.search(r"\b(?:vec4|vec3|vec2|float|int|bool|void)\s+$", code[:c.start()]):
                continue                                            # (its own definition)
            at = inside(c.start())
            if at is None or arg_at(c.end() - 1) != at[1]:
                return False
            todo.append(at[0])
    for name in reading:                                            # (a uv that is changed is no longer the pixel's)
        par, st, en = funcs[name]
        if re.search(r"(?<![\w.])%s(\.\w+)?\s*[-+*/]?=(?!=)" % re.escape(par), code[st:en]):
            return False
    return True


def uniforms(d):
    """Uniform slots the parameters of filter d take in a group (an array's every element is one)."""
    return sum(fx.CURVE_N if p.type == "curve" else 2 * fx.GRADIENT_N + 1 if p.type == "gradient" else 1 for p in d.params)


CPU_FILTERS = ("builtin:ai_denoise",)       # (worked out on the CPU by the program: nothing in the shader to fuse - project.AI_DENOISE_FILTER)


def can_fuse(d):
    return getattr(d, "ref", None) not in CPU_FILTERS and not d.bakes and not any(p.type == "lut" for p in d.params) and analyse(d) is not None    # (a baked setting is a constant of its own shader: nothing to fuse; a LUT's 3D texture is bound for one filter)


_SIZED = re.compile(r"(?<![\w.])ov_margin_px\b")
_PLACED = re.compile(r"(?<![\w.])(?:uv_|gl_\w+|frame_px_|dFd[xy]\w*|fwidth\w*)\b")          # what else than its uv tells a filter where it is


def at_pixel(d):
    """Whether filter d reads its pictures only at the pixel it draws and never asks how big they are: for it a picture that is one
    colour everywhere can be one pixel."""
    got = getattr(d, "_at_pixel", None)                             # (asked of every node at every frame)
    if got is None:
        got = d._at_pixel = getattr(d, "ref", None) not in CPU_FILTERS and analyse(d) is not None and not _SIZED.search(strip(d.code))
    return got


def input_at_pixel(d, name):
    """Whether filter d reads its @input `name` only at the pixel it draws, whatever it does with its other pictures (旋轉's angle: its
    main picture is read elsewhere). How big an @input is no filter is told, but one that asks its texture."""
    got = d.__dict__.setdefault("_inputs_at_pixel", {})
    if name not in got:
        code = strip(d.code)
        got[name] = getattr(d, "ref", None) not in CPU_FILTERS and not d.error and not d.particles and not d.levels and not _MACRO.search(code) and \
            not re.search(r"\binp_%s_|\btextureSize\b" % re.escape(name), code) and \
            _own_uv(code, re.compile(r"(?<![\w.])(input_%s)\s*\(" % re.escape(name)))
    return got[name]


def even(d):
    """Whether what filter d draws depends on the place through its pictures alone: with pictures that are one colour everywhere
    (or none), so is its own. From its code: the uv goes nowhere but into reading them. (In doubt: no.)"""
    got = getattr(d, "_even", None)
    if got is None:
        got = d._even = at_pixel(d) and _even(strip(d.code))
    return got


def _even(code):
    if _PLACED.search(code):
        return False
    funcs = {}                                                      # name -> (its vec2 parameter, its body) of the functions that take only a uv
    for f in _UVFUNC.finditer(code):
        end = _match(code, f.end() - 1, "{", "}")
        if end < 0 or f.group(1) in funcs:
            return False
        funcs[f.group(1)] = (f.group(2), code[f.end() - 1:end])
    macros = " ".join(re.findall(r"^\s*#\s*define\b((?:[^\n]*\\\n)*[^\n]*)", code, re.M))
    if any(re.search(r"\b%s\b" % re.escape(par), macros) for par, _body in funcs.values()):
        return False                                                # (a macro may say uv for it)
    blind = set(funcs)                                              # the functions that do nothing with their uv but read pictures there, or hand it to another one
    while True:
        reads = re.compile(r"(?<![\w.])(?:src|input_\w+%s)\s*\(\s*(\w+)\s*\)" % "".join("|" + re.escape(n) for n in sorted(blind)))
        seeing = {n for n in blind if re.search(r"(?<![\w.])%s\b" % re.escape(funcs[n][0]),
                                                reads.sub(lambda m, par=funcs[n][0]: "" if m[1] == par else m[0], funcs[n][1]))}
        if not seeing:
            return "effect" in blind
        blind -= seeing


def _renames(d, i, names):
    """{old name: new name} for node i of a group: its parameters, the pictures it reads and what it declares."""
    pre = f"n{i}_"
    r = {n: pre + n for n in names}
    for p in d.params:
        r[p.name] = pre + p.name
        if p.type == "gradient":
            for suffix in ("_p", "_c", "_n"):
                r[p.name + suffix] = pre + p.name + suffix
    for n in ("effect", "src", "has_src", "output_index"):
        r[n] = pre + n
    for name, _label in d.inputs:
        r["input_" + name] = pre + "input_" + name
        r["has_input_" + name] = pre + "has_input_" + name
    return r


def _rename(code, r):
    if not r:
        return code
    pattern = re.compile(r"(?<![\w.])(" + "|".join(sorted(map(re.escape, r), key=len, reverse=True)) + r")\b")
    return pattern.sub(lambda m: r[m.group(1)], code)


# the picture a node gives is stored as 16-bit floats (the targets are), so what the node after it reads is rounded to them; a fused
# group rounds at the same places, or a node that is chaotic in its input (white noise of a coordinate) would give another picture
# than the same nodes drawn one by one (nearest even, normals by their bits, the small ones on the 2^-24 grid)
HALF = """vec4 half_(vec4 v) {
    ivec4 b = floatBitsToInt(v);
    vec4 r = intBitsToFloat((b + 0x0FFF + ((b >> 13) & 1)) & ~0x1FFF);
    vec4 small = floor(v * 16777216.0 + 0.5) / 16777216.0;
    vec4 a = abs(v);
    return vec4(a.x < 6.103515625e-5 ? small.x : r.x, a.y < 6.103515625e-5 ? small.y : r.y,
                a.z < 6.103515625e-5 ? small.z : r.z, a.w < 6.103515625e-5 ? small.w : r.w);
}"""

_built = {}


def build(members, wide=()):
    """The one filter that draws a group. members: [(filter def, wiring, out)] in the order they are drawn, the last one the result;
    out: which of its outputs (output_index) it gives; wiring {"src" / input name: ("node", index of an earlier member) / ("ext", k) (the k-th picture from outside, a missing one
    is ("none", 0))}. Returns (a FilterDef, [(member, parameter name, name in the fused filter)]) - or None when the shader
    cannot be written. wide: for each member, whether its picture is 32-bit floats (nodegraph.WIDE): it is not rounded then."""
    wide = list(wide) or [False] * len(members)
    key = hashlib.sha1(repr([(d.key(), sorted(w.items()), o, x) for (d, w, o), x in zip(members, wide)]).encode()).hexdigest()
    got = _built.get(key)
    if got is not None:
        return got
    code, params, names = [HALF], [], []
    ext = 0

    def stored(k):                                   # what node k gives, as the nodes after it would read it
        return f"n{k}_effect(uv)" if wide[k] else f"half_(n{k}_effect(uv))"
    # Every node is worked out once, into n<k>_result_, and the nodes after it read that (they read at the same pixel). Calling
    # n<k>_effect(uv) from each read instead copied the whole chain before it into every one of them: a node that reads its
    # picture a few times (混合) made the shader many times longer per node - five in a row asked the driver for over 10 GB.
    for i, (d, wiring, out) in enumerate(members):
        uv, declared = analyse(d)
        r = _renames(d, i, declared)

        def read(socket):
            kind, k = wiring.get(socket, ("none", 0))
            return f"n{k}_result_" if kind == "node" else f"input_e{k}(uv)" if kind == "ext" else "vec4(0.0)"
        glue = [f"const int n{i}_output_index = {int(out)};",
                f"vec4 n{i}_src(vec2 uv) {{ return {read('src')}; }}",
                f"bool n{i}_has_src() {{ return {'true' if wiring.get('src', ('none', 0))[0] != 'none' else 'false'}; }}"]
        for name, _label in d.inputs:
            glue.append(f"vec4 n{i}_input_{name}(vec2 uv) {{ return {read(name)}; }}")
            glue.append(f"bool n{i}_has_input_{name}() {{ return {'true' if wiring.get(name, ('none', 0))[0] != 'none' else 'false'}; }}")
        code.append("\n".join(glue) + "\n" + _rename(strip(d.code), r) + f"\nvec4 n{i}_result_;")
        for p in d.params:
            q = copy.copy(p)
            q.name = f"n{i}_{p.name}"
            q.show = q.enable = []
            params.append(q)
            names.append((i, p.name, q.name))
    last = len(members) - 1
    code.append("vec4 effect(vec2 uv) {\n" + "".join(f"    n{i}_result_ = {stored(i)};\n" for i in range(len(members)))
                + f"    return n{last}_result_;\n}}")
    fused = fx.FilterDef("fused:" + key[:12], "fused", "\n".join(code), params)
    n_ext = 1 + max([k for _d, w, _o in members for kind, k in w.values() if kind == "ext"] or [-1])
    fused.inputs = [(f"e{k}", "") for k in range(n_ext)]
    got = _built[key] = (fused, names)
    if len(_built) > 256:
        _built.clear()
    return got
