"""Running a graph: checks, thumbnails, the 32-bit decision, the pool, the cache and the evaluator (nodegraph, see __init__)."""
import copy
import hashlib
import math
import re

from .. import assets, curves, dashes, dynamic, fuse, fx, gpusync, sysmem
from ..i18n import tr
from .graph import *
from .graph import _MISSING, _bare, _copyable, _measured
from . import kinds
from . import values as _values
from . import zones as _zones


def check(graph):
    """A message when the graph cannot run (no output, a loop, a missing filter), else None."""
    nodes = graph.get("nodes") or {}
    if sum(n["type"] == OUTPUT for n in nodes.values()) != 1:
        return tr("節點圖要有一個輸出節點")
    if has_loop(flatten(graph)):
        return tr("節點連成了迴圈")
    for n in nodes.values():
        if n["type"] == FILTER:
            d = fx.for_node(n)
            if d.error:
                return tr("{name}：{error}").format(name=d.name, error=d.error)
    return None


def source_nodes(graph):
    """{node id: kind} of the graph's picture / video / compound / track nodes."""
    return {i: n.get("kind") for i, n in graph["nodes"].items() if n["type"] == SOURCE}




def _centre(eng, graph, f, params, src_tex, alloc, free, t, duration, fps, unit, picture, errors, known=None):
    """The colour (R, G, B) a picture (node f[0]'s output f[1]) has at the middle. Worked out small (a number does not care how big
    its picture is). known: (a Cache, the effect's id, stamp, input_stamp - as _evaluate's): the colour is kept with what the picture
    depends on, and not drawn and read again while that is the same."""
    import numpy as np
    nodes = graph["nodes"]
    into = {}
    for l in graph["links"]:
        into.setdefault(l["to"], []).append(l["from"])
    part, todo = set(), [f[0]]                                # (only what that picture comes from: a big graph is not gone through for one number)
    while todo:
        n = todo.pop()
        if n not in part and n in nodes:
            part.add(n)
            todo += into.get(n, ())
    part.update(n for n, node in nodes.items() if node["type"] in (OUTPUT, PARAMS) or node.get("ref") in (_zones.LOOP_IN, _zones.LOOP_OUT))
    g = {**graph, "nodes": {**{n: nodes[n] for n in nodes if n in part}, "\0control": {"type": VIEWER}},
         "links": [l for l in graph["links"] if l["to"] in part and l["from"] in part and nodes[l["to"]]["type"] != VIEWER] +
                  [{"from": f[0], "to": "\0control", "socket": "src", **({"out": f[1]} if f[1] else {})}]}
    peek = None
    if known is not None:
        peek = {"numbers": known[0].numbers, "key": (known[1], f)}
    tex, owner = evaluate(eng, g, params, src_tex, 4, 4, alloc, free, t=t, duration=duration, fps=fps, unit=unit, picture=picture,
                          errors=errors, viewer=True, **({"stamp": known[2], "input_stamp": known[3], "_peek": peek} if peek else {}))
    if peek is not None and "hit" in peek:
        return peek["hit"]
    if tex is None:
        return 0.0, 0.0, 0.0
    a = np.frombuffer(gpusync.read(tex), np.float16 if tex.dtype == "f2" else np.float32 if tex.dtype == "f4" else np.uint8).reshape(
        tex.size[1], tex.size[0], 4).astype(np.float64)
    if tex.dtype == "f1":
        a /= 255.0
    if owner is not None:
        free(owner)
    got = tuple(float(x) for x in a[tex.size[1] // 2, tex.size[0] // 2, :3])
    if peek is not None and peek.get("sig") is not None:
        if len(peek["numbers"]) > 4096:
            peek["numbers"].clear()
        peek["numbers"][peek["key"]] = (peek["sig"], got)
    return got


def _control(*args, **kw):
    """The value a picture says for a tick or a menu: its brightness at the middle (as a number node's picture is a float). True when
    above 0.5; a menu takes the number as the index of its choice."""
    r, g, b = _centre(*args, **kw)
    return float(0.2126 * r + 0.7152 * g + 0.0722 * b)


def read_rgba8(tex):
    """The picture of a node texture as 8-bit RGBA rows (floats - what nodes draw into - are clamped to 0 - 1)."""
    import numpy as np
    w, h = tex.size
    if tex.dtype == "f1":
        return np.frombuffer(gpusync.read(tex), np.uint8).reshape(h, w, 4)
    a = np.frombuffer(gpusync.read(tex), np.float16 if tex.dtype == "f2" else np.float32).reshape(h, w, 4)
    return (np.clip(a, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)


def small_rgba8(tex, size=96, linear=False):
    """(width, height, 8-bit RGBA rows as bytes) of a node texture shrunk to about size px wide. The card shrinks it (a
    mip level: an average, so nothing is skipped over) and only that is read back - not a whole picture a few times
    the size of the screen (floats are clamped to 0 - 1). linear: the picture is in linear light (線性光): shown sRGB-encoded."""
    import numpy as np
    w, h = tex.size
    level = max(0, int(math.log2(max(1.0, w / size))))
    if level:
        tex.build_mipmaps(0, level)
    lw, lh = max(1, w >> level), max(1, h >> level)
    raw = gpusync.read(tex, level=level)
    if tex.dtype == "f1":
        if not linear:
            return lw, lh, np.frombuffer(raw, np.uint8).reshape(lh, lw, 4).tobytes()
        a = np.frombuffer(raw, np.uint8).reshape(lh, lw, 4) / 255.0
    else:
        a = np.frombuffer(raw, np.float16 if tex.dtype == "f2" else np.float32).reshape(lh, lw, 4).astype(np.float32)
    a = np.clip(a, 0.0, 1.0)
    if linear:
        al = np.maximum(a[..., 3:], 1e-6)
        rgb = a[..., :3] / al
        rgb = np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * np.power(np.clip(rgb, 0.0031308, None), 1 / 2.4) - 0.055)
        a = np.concatenate([np.clip(rgb, 0.0, 1.0) * a[..., 3:], a[..., 3:]], -1)
    return lw, lh, (a * 255.0 + 0.5).astype(np.uint8).tobytes()


def thumb_tap(store, size=96, memo=None):
    """A tap for evaluate that keeps a small RGBA (premultiplied) copy of every node's picture in store:
    {node id: {output: (width, height, bytes)}}. memo ({(node id, output): (signature, copy)}, the caller's, kept between
    frames): a picture whose signature (what evaluate knows it depends on) is the one of the last copy is not read again."""
    def tap(nid, out, tex, sig=None, linear=False):
        sig = (sig, "linear") if linear and sig is not None else sig
        if memo is not None and sig is not None:
            got = memo.get((nid, out))
            if got is not None and got[0] == sig:
                store.setdefault(nid, {})[out] = got[1]
                return
        small = store.setdefault(nid, {})[out] = small_rgba8(tex, size, linear)
        if memo is not None and sig is not None:
            memo[(nid, out)] = (sig, small)
    return tap


# -- which nodes are drawn into 32-bit floats ---------------------------------------------------------------------
# Pictures go between nodes as 16-bit floats, which are enough for colours and not for numbers: past 1024 they cannot hold 1500.5, a
# frame 5001 comes out 5000, nothing goes past 65504. All of them in 32 bits was too slow (an Iris Xe: 6 blurs 25 -> 44 ms at 1080p),
# so only what carries numbers is: a chain of numbers alone (constants, times, maths on them), and whatever comes of coordinates, times,
# sizes or big constants, through the nodes that calculate or pass on - a picture filter (a blur, a glare) is as it was.
WIDE = sysmem.scaled("f4", "f2")                            # (not on a tablet: not every one samples 32-bit floats smoothly, and they are twice the memory)
BIG_NUMBER = 256                                            # (past it 16-bit floats are a quarter apart or more)
NUMBER_NODES = ("value", "integer", "vector", "integer_vector")                                  # (builtin:nodes/...) a number given by hand
MEASURE_NODES = ("coordinate", "time", "image_info", "integer_math", "two_points", "coords", "curve_point")                             # numbers that get big, or need their fraction (a whole number must stay whole)
TOOL_NODES = ("stats", "math", "compare", "boolean_math", "vector_math", "map_range", "clamp", "float_curve", "vector_curves", "mix", "combine", "combine_xyz",
              "separate_xyz", "separate_color", "vector_rotate", "rgb_to_bw", "switch", "index_switch", "menu_switch",
              "flip", "crop", "rotate", "transform", "corner_pin")        # nodes whose result is as big as what they are given
FACTOR_PARAMS = ("fac",)                                    # (how much of which: it does not make the result big)


def wide_nodes(order, nodes, feed, values):
    """The ids of the nodes of `order` (each after the ones that feed it) whose pictures are drawn into 32-bit floats. values(nid, d):
    the numbers filter node nid (filter d) has now."""
    numbers, big, wide = set(), set(), set()     # (numbers alone; carrying big or fine numbers; either)
    into = {}
    for (to, sock), f in feed.items():
        into.setdefault(to, []).append((sock, f[0]))
    for n in order:
        node = nodes[n]
        kind = node["type"]
        if kind == REROUTE or (kind == FILTER and node.get("mute")):
            kin = [f for sock, f in into.get(n, ()) if sock == "src"]
            for group in (numbers, big):
                if kin and kin[0] in group:
                    group.add(n)
        elif kind == FILTER:
            d = fx.for_node(node)
            ref = node.get("ref", "")
            name = ref.rpartition("/")[2] if ref.startswith("builtin:nodes/") else None
            if d.error or name is None:
                continue
            if name in MEASURE_NODES:
                numbers.add(n)
                big.add(n)
            elif name in NUMBER_NODES or name in TOOL_NODES:
                carried = [f for sock, f in into.get(n, ()) if not (sock.startswith(PARAM) and sock[len(PARAM):] in FACTOR_PARAMS)]
                if all(f in numbers for f in carried):
                    numbers.add(n)
                got = values(n, d)
                if any(f in big for f in carried) or any(_largest(got[p.name]) > BIG_NUMBER for p in d.params
                                                         if p.type in ("float", "int", "vec2", "vec3") and p.name not in FACTOR_PARAMS):
                    big.add(n)
        if n in numbers or n in big:
            wide.add(n)
    return wide


def single_pixels(order, nodes, feed, final, margin):
    """The ids of the nodes of `order` that are drawn as one pixel: what they give is the same everywhere (a constant, an LFO, maths on
    them: nothing in it reads the place, a picture, a noise - fuse.even), and whoever reads it reads it at the pixel being drawn. The
    same shader draws it and a card gives the colour of the one pixel wherever it is read, so every picture is the one it was, bit for
    bit. final: the (node, output) that is the result (it has the full size). margin: the pictures are more or less than the frame -
    a parameter read off a picture is the node's own number round the frame then (fx.SAMPLED), so not the same everywhere."""
    even = {}                                    # node -> whether its pictures are (only the nodes that give one)
    passes_on = set()                            # the nodes that hand on the picture they are given
    into = {}
    for (to, sock), f in feed.items():
        into.setdefault(to, []).append((sock, f))
    for n in order:
        node = nodes[n]
        kind = node["type"]
        if kind != REROUTE and kind != FILTER:
            continue
        d = fx.for_node(node) if kind == FILTER else None
        if d is None or node.get("mute") or d.error:
            passes_on.add(n)
            even[n] = all(even.get(f[0], False) for sock, f in into.get(n, ()) if sock == "src")
        elif not _outline_zone(node) and fuse.even(d):
            even[n] = all(even.get(f[0], False) and not (margin and sock.startswith(PARAM)) for sock, f in into.get(n, ()))
    if not any(even.values()):
        return set()
    whole = {final[0]} if final is not None else set()       # the nodes whose picture has to have the full size
    for n in reversed(order):
        if n in passes_on:
            if n in whole:
                whole.update(f[0] for sock, f in into.get(n, ()) if sock == "src")
            continue
        node = nodes[n]
        d = fx.for_node(node) if node["type"] == FILTER and not _outline_zone(node) else None
        for sock, f in into.get(n, ()):
            if d is None or not (not d.particles and not d.levels if sock.startswith(PARAM) else fuse.at_pixel(d) or
                                 sock != "src" and fuse.input_at_pixel(d, sock)):
                whole.add(f[0])
    return {n for n, yes in even.items() if yes and n not in whole and n not in passes_on}


def _largest(v):
    return max(map(abs, v)) if isinstance(v, (list, tuple)) else abs(v)


# -- running it -----------------------------------------------------------------------------------
class Pool:
    """Textures to draw nodes into, for callers that have no layer pool of their own (alloc / free as
    glrender.GL.layer / release)."""

    class Item:
        def __init__(self, eng, w, h, dtype="f2"):
            self.w, self.h, self.dtype = w, h, dtype
            self.bytes = w * h * (16 if dtype == "f4" else 8)
            self.tex = eng.ctx.texture((w, h), 4, dtype=dtype)       # (floats: a node can give more than 1 or less than 0; see WIDE)
            self.tex.filter = (eng.mgl.LINEAR, eng.mgl.LINEAR)
            self.tex.repeat_x = self.tex.repeat_y = False
            self.fbo = eng.ctx.framebuffer(color_attachments=[self.tex])

    def __init__(self, eng):
        self.eng, self.spare, self.made = eng, [], []

    def alloc(self, w, h, dtype="f2"):
        for i, it in enumerate(self.spare):
            if (it.w, it.h, it.dtype) == (w, h, dtype):
                it = self.spare.pop(i)
                break
        else:
            it = Pool.Item(self.eng, w, h, dtype)
            self.made.append(it)
        it.fbo.clear(0.0, 0.0, 0.0, 0.0)
        return it

    def free(self, it):
        self.spare.append(it)

    def close(self):
        """Let go of every texture this pool made - the ones handed back and the ones still out (the result's): moderngl frees
        nothing when its Python object goes, so one left out stayed on the card (the CPU renderer lost a picture-sized
        texture a frame this way: 16 MB a frame at 1080p, gigabytes within minutes of playback)."""
        for it in self.made:
            it.fbo.release()
            it.tex.release()
        self.spare, self.made = [], []


def viewed(graph):
    """(node id, output) the graph's last 預覽 node takes its picture from (in a text's own graph, its words: a variable or a constant too), or None."""
    nodes = graph.get("nodes") or {}
    found = None
    for vid, n in nodes.items():
        if n["type"] == VIEWER:
            for l in graph.get("links") or []:
                if l["to"] == vid and l["socket"] == "src" and l["from"] in nodes and (
                        bool(graph.get("text")) or not gives_params(nodes[l["from"]], l.get("out")) and nodes[l["from"]]["type"] not in WORDS):
                    found = (l["from"], l.get("out") or "")
    return found


_SRC_WORDS = re.compile(r"\b(src|original|has_src|source|original_|src_px)\b")
_TIME_WORDS = re.compile(r"\b(time|progress|frame|frame_phase)\b")
HEAVY = 1200                                                # (a filter with more code than this - comments aside - or more passes is worth keeping)


def traits(d):
    """(reads the picture it is given, changes with the time, costs enough to keep its picture) of filter d, from its code
    (its comments left out): what decides whether a node's picture can be reused (see Cache)."""
    got = getattr(d, "_traits", None)
    if got is None:
        code = re.sub(r"//[^\n]*", "", d.code)
        got = d._traits = (bool(_SRC_WORDS.search(code)), bool(_TIME_WORDS.search(code)), d.passes > 1 or len(code) > HEAVY)
    return got


_PLAIN = frozenset((float, int, bool, str, bytes, type(None)))


def _frozen(v):
    if v.__class__ in _PLAIN:
        return v
    if isinstance(v, dict):
        return tuple(sorted((k, _frozen(x)) for k, x in v.items()))
    if isinstance(v, (list, tuple)):
        if _PLAIN.issuperset(map(type, v)):                   # (a colour, the samples of a curve: nothing in it to go into)
            return tuple(v)
        return tuple(_frozen(x) for x in v)
    return v.tobytes() if hasattr(v, "tobytes") else v


def _digest(*parts):
    return hashlib.blake2b(repr(_frozen(parts)).encode("utf-8", "replace"), digest_size=16).digest()


def _settings(got):
    """A filter node's values (in its parameters' order) for _digest: the plain ones as they are - most are, and a graph has
    thousands at every frame."""
    return tuple([v if v.__class__ in _PLAIN else _frozen(v) for v in got.values()])


class Cache:
    """The pictures of the costly nodes of node effects (Cache.get / put: key (effect, node, output)), kept from one
    evaluation to the next while nothing they depend on changes (their settings, the pictures that go into them, the
    size, the time when the filter reads it) - as Blender's compositor keeps what is slow to make between its runs.
    A picture is the cache's, not the pool's, until it is dropped: when the effect no longer draws it (sweep), or for
    room (the ones longest unused go first, never one used by the evaluation going on) - limit bytes of them at most.
    Besides the costly nodes, the pictures that go from what stayed the same into what changed since the evaluation before
    (settle / warm) are kept: a setting being dragged, or a part of the graph that moves with time, draws only what comes
    after it - not the rest of the graph again at every step."""

    def __init__(self, limit=384 << 20, keep=240):
        self.limit, self.keep, self.bytes, self.serial, self.age, self.free = limit, keep, 0, 0, 0, None
        self.results = 0                         # the bytes of the effects' results (put's last): not among `bytes`
        self.items = {}                          # key -> [signature, item, the serial of the evaluation that used it last, the frame that did, the serial of the one it was last wanted in, whether it is a result]; least recently used first
        self.before = {}                         # scope -> {(node, output): signature} of its last evaluation
        self.warm = {}                           # scope -> the (node, output)s kept besides the costly ones: unchanged pictures that changed ones read
        self.moving = {}                         # scope -> the (node, output)s that are not what they were at its evaluation before
        self.numbers = {}                        # (scope, (node, output)) -> (signature, the colour at the middle of that picture): see _centre

    @staticmethod
    def size(item):
        return getattr(item, "bytes", item.w * item.h * 8)

    def frame(self):
        """A picture is being drawn: what none of the last `keep` frames used (an effect that was deleted, a place on the
        timeline the playhead has left) goes."""
        self.age += 1
        for k in [k for k, e in self.items.items() if self.age - e[3] > self.keep]:
            self._drop(k)
        if len(self.before) > 256:               # (effects long gone)
            self.before, self.warm, self.numbers, self.moving = {}, {}, {}, {}

    def begin(self, free):
        """A new evaluation (free(item) gives a picture back)."""
        self.serial += 1
        self.free = free

    def get(self, key, sig):
        e = self.items.pop(key, None)
        if e is None:
            return None
        self.items[key] = e                      # (most recently used last)
        if e[0] != sig:
            return None
        e[2], e[3], e[4] = self.serial, self.age, self.serial
        return e[1]

    def touch(self, key, sig):
        """The picture kept for key is still what the graph would draw, though this evaluation does not read it: it stays (sweep) while
        there is room - it is the first to go when what this evaluation draws needs the room."""
        e = self.items.get(key)
        if e is not None and e[0] == sig:
            e[3], e[4] = self.age, self.serial

    def settle(self, scope, sigs, feed):
        """The evaluation of scope going on has sigs (what each picture depends on) and feed ({(node, socket): the picture read}):
        when pictures changed since the one before, the unchanged ones they read are the warm ones from now on."""
        before = self.before.get(scope)
        self.before[scope] = sigs
        if before is None:
            self.moving.pop(scope, None)
            return
        self.moving[scope] = {f for f, s in sigs.items() if s is None or before.get(f) != s}
        changed = {f[0] for f in self.moving[scope]}
        if not changed:
            return                               # (the same picture again: what was warm stays so)
        self.warm[scope] = {f for (to, _sock), f in feed.items() if to in changed and sigs.get(f) is not None and before.get(f) == sigs[f]}

    def put(self, key, sig, item, last=False, moving=False):
        """True when the cache took item: it is the cache's from now on (nothing else gives it back). last: the effect's result.
        moving: a picture that is not what it was at the evaluation before (something that feeds it is being changed, or it
        moves with time) - likely another one next time too: kept only while half the room is free. The rest is for the part of
        the graph that stays as it is; a full cache used to lose that part to pictures that are new every frame.
        Results have room of their own first (half the limit again): with the result kept the same frame again draws nothing,
        and in a full cache it had no place - the last few nodes were drawn again every time - or would take the place of a
        picture the next change needs."""
        size = self.size(item)
        old = self.items.pop(key, None)
        if old is not None:
            self._gone(old)
        if last and self.results + size <= self.limit // 2:
            self.items[key] = [sig, item, self.serial, self.age, self.serial, True]
            self.results += size
            return True
        if size > self.limit or (moving and self.bytes + size > self.limit // 2):
            return False
        while self.bytes + size > self.limit:                 # (a result too, when the results' own room is taken)
            victim = next((k for k, e in self.items.items() if e[2] < self.serial and not e[5]), None)
            if victim is None:
                return False
            self._drop(victim)
        self.items[key] = [sig, item, self.serial, self.age, self.serial, False]
        self.bytes += size
        return True

    def _gone(self, e):
        if e[5]:
            self.results -= self.size(e[1])
        else:
            self.bytes -= self.size(e[1])
        self.free(e[1])

    def _drop(self, key):
        self._gone(self.items.pop(key))

    def sweep(self, scope):
        """The effect scope has been drawn: what it did not use this time is not wanted any more."""
        for k in [k for k, e in self.items.items() if k[0] == scope and e[4] != self.serial]:
            self._drop(k)

    def clear(self):
        for k in list(self.items):
            self._drop(k)
        self.before, self.warm, self.numbers, self.moving = {}, {}, {}, {}


OVERSCAN_STEPS = (0, 25, 50, 100)                           # 延伸範圍: % of the frame on each side; "auto": GEOMETRY_NODES have 50
GEOMETRY_NODES = ("rotate", "transform", "map_uv", "corner_pin")          # (builtin:nodes/...) and the filters below: what moves a picture, so the part that leaves the frame is wanted again
GEOMETRY_FILTERS = ("transform", "scale", "translate")
GLARE = "builtin:blender_glare"            # (reads by place on the card only for its grain's random seeds; Sun Beams reads every step under a margin, not its runs)
# (filters a graph never had a margin of its own with, when they read by place on the card: it stays so, or old projects would change)
NO_MARGIN = frozenset("builtin:" + f for f in ("blender_glare", "blur_number", "mask_blur"))
OVERSCAN_IN, OVERSCAN_OUT = "builtin:_overscan_in", "builtin:_overscan_out"
AI_DENOISE = "builtin:ai_denoise"           # (AI 降噪: worked out on the CPU, _ai_denoise)
LINEAR_LIGHT = "builtin:_linear_light"      # (a node effect's 線性光: pictures turned into linear light as they come in, and back at the end)


def to_linear(c):
    """One sRGB-encoded channel value in linear light (past 0 - 1 the curve goes on; below 0 mirrored)."""
    a = abs(c)
    v = a / 12.92 if a <= 0.04045 else ((a + 0.055) / 1.055) ** 2.4
    return -v if c < 0 else v
OVERSCAN_MAX_PX = 8192


def overscan_safe(d):
    """Whether filter d works the same with a bigger picture under it: it does not read pixels by their place on the card."""
    code = d.code or ""
    return d.ref not in NO_MARGIN and "gl_FragCoord" not in code and "texelFetch" not in code


def takes_frame(graph):
    """Whether a node effect can work on a picture whose frame is only a part of it (render.framed)."""
    try:
        return not any(fx.by_place(fx.get(n["ref"])) for n in (graph.get("nodes") or {}).values() if n["type"] == FILTER)
    except (KeyError, fx.FilterError):
        return False


def moves_picture(graph):
    """Whether graph has a node that moves the picture (GEOMETRY_NODES, GEOMETRY_FILTERS)."""
    refs = {n["ref"] for n in (graph.get("nodes") or {}).values() if n["type"] == FILTER}
    return any(r.rpartition("/")[2] in GEOMETRY_NODES and r.startswith("builtin:nodes/") for r in refs) or \
        any(r in ["builtin:" + f for f in GEOMETRY_FILTERS] for r in refs)


def overscan_fraction(graph, setting="auto", params=None):
    """The margin (a fraction of the frame, on each side) a node effect's graph is worked out with: its 延伸範圍 setting (a number of
    %, or "auto": 50 % when the graph has a node that moves the picture and none that cannot work with a margin)."""
    nodes = [n for n in (graph.get("nodes") or {}).values() if n["type"] == FILTER]
    if setting in (None, "auto"):
        refs = {n["ref"] for n in nodes}
        percent = 50 if moves_picture(graph) and all(overscan_safe(fx.get(r)) for r in refs) else 0
    else:
        try:
            percent = float(setting)
        except (TypeError, ValueError):
            percent = 0
    bound = binds(graph, params)
    linked = {l["to"] for l in graph.get("links") or () if l.get("socket") == PARAM + "full"}
    vals = [None]

    def full(nid):
        """Whether node nid's 計算全圖 is on: its tick, the effect parameter bound to it, or what a node linked into it says (a tick,
        a number - a picture is not asked: the margin is needed before anything is drawn)."""
        if nid in linked:
            if vals[0] is None:
                vals[0] = _values.Values(None, {"graph": graph, "params": params or {}}, flatten(graph), 0)
            try:
                return bool(curves.value(vals[0].param(nid, "full", False), 0))
            except Exception:
                return False
        return bool(bound_value(params or {}, bound, nid, "full", False))

    if any(n["type"] == FILTER and any(p.name == "full" for p in fx.get(n["ref"]).params) and full(nid)
           for nid, n in (graph.get("nodes") or {}).items()) and \
            all(overscan_safe(fx.get(n["ref"])) or n["ref"] == GLARE for n in nodes):
        percent = max(percent, 50)       # (a node with 計算全圖 on: what is round the frame counts too - unless a node cannot work with a margin: the picture would be wrong)
    return max(0.0, min(percent, 100.0)) / 100.0


def evaluate(eng, graph, params, src_tex, w, h, alloc, free, *args, overscan=None, **kw):
    """Work out graph's output - see _evaluate. The values a shape or text node reads from the nodes linked into its parameters are
    put into `params` while it runs (the shape and the text are drawn from the effect's params) and taken out again after.
    overscan: the effect's 延伸範圍 (overscan_fraction): the graph is worked out on pictures that many times bigger round the frame,
    so what a Rotate or Transform takes out of the frame can come back; the result is the frame's part. None: no margin. The
    picture itself can be more or less than the frame (eng.overscan as it is when this is called: render.framed)."""
    m = 0.0 if overscan is None else overscan_fraction(graph, overscan, params)
    mx, my = round(w * m), round(h * m)
    while m > 0 and max(w + 2 * mx, h + 2 * my) > OVERSCAN_MAX_PX:
        mx, my = mx * 3 // 4, my * 3 // 4
    if mx <= 0 and my <= 0:
        return _evaluate_given(eng, graph, params, src_tex, w, h, alloc, free, *args, **kw)
    W, H = w + 2 * mx, h + 2 * my
    given = eng.overscan
    own = given[0] if given else (1.0, 1.0, 0.0, 0.0)            # (where the frame is in the picture, and - ov - in the bigger one)
    whole = (w / W, h / H, mx / W, my / H)
    ov = (own[0] * whole[0], own[1] * whole[1], own[2] * whole[0] + whole[2], own[3] * whole[1] + whole[3])
    ident = (1.0, 1.0, 0.0, 0.0)
    unit, errors = kw.get("unit", 1.0), kw.setdefault("errors", [])
    big = alloc(W, H)
    result = (None, None)
    try:
        eng.overscan = (ident, whole)                               # (drawn in the middle of the bigger picture)
        if not _run(eng, fx.get(OVERSCAN_IN), {}, src_tex, W, H, [(0, big)], 0.0, 0.0, 0, unit, None, None, errors):
            eng.overscan = given
            return _evaluate_given(eng, graph, params, src_tex, w, h, alloc, free, *args, **kw)
        eng.overscan = (ov, ov)
        tex, owner = _evaluate_given(eng, graph, params, big.tex, W, H, alloc, free, *args, **kw)
        if tex is None:
            return None, None
        out = alloc(w, h)
        eng.overscan = (whole, ident)                               # (and the frame's part taken back)
        ok = _run(eng, fx.get(OVERSCAN_OUT), {}, tex, w, h, [(0, out)], 0.0, 0.0, 0, unit, None, None, errors)
        if owner is not None:
            free(owner)
        if not ok:
            free(out)
            return None, None
        result = (out.tex, out)
        return result
    finally:
        eng.overscan = given
        free(big)


def _evaluate_given(eng, graph, params, src_tex, w, h, alloc, free, *args, **kw):
    given = {}
    try:
        return _evaluate(eng, graph, params, src_tex, w, h, alloc, free, *args, _given=given, **kw)
    finally:
        for key, old in given.items():
            if old is _MISSING:
                params.pop(key, None)
            else:
                params[key] = old




_MAKE_LIST = "builtin:nodes/list_make"


_TAKEN = "\0picture"                                          # (the sockets of a node's outlines that are filled with pictures of this graph)


def _pictures_taken(graph, nodes, order, feed):
    """{path node: [(node, socket, (node, output))]}: the pictures worked out in this graph that the outlines it is drawn from are filled
    with, by the node and socket that take them (graph.PICTURE_OPS) - its own and those of the path nodes before it."""
    asks = [n for n in order if is_vecop(nodes[n]) and nodes[n].get("op") in PICTURE_OPS]
    if not asks:
        return {}
    from .validate import reader
    read, own = reader(graph), {}
    for m in asks:
        for sock in vecop_sockets(nodes[m]):
            f = feed.get((m, sock))
            got = read.source(*f) if f is not None else None
            if got is not None and got[1].kind != kinds.OUTLINE and not got[1].outline:
                own.setdefault(m, []).append((m, sock, f))
    if not own:
        return {}
    into = {}
    for l in graph["links"]:
        into.setdefault(l["to"], []).append(l["from"])
    out = {}
    for n in order:
        if not (is_vecop(nodes[n]) or _outline_zone(nodes[n])):
            continue
        seen, todo = set(), [n]
        while todo:
            m = todo.pop()
            if m not in seen:
                seen.add(m)
                todo += into.get(m, ())
        got = [x for m in order if m in seen for x in own.get(m, ())]
        if got:
            out[n] = got
    return out


def _outline_zone(node):
    """Whether node is the output of a 迴圈區域 left in the graph being drawn: one that outlines go round in (zones.unroll turns
    the others into plain nodes). Its picture is the renderer's, drawn from its outlines."""
    return node["type"] == FILTER and node.get("ref") == _zones.LOOP_OUT


def _evaluate(eng, graph, params, src_tex, w, h, alloc, free, t=0, duration=1, fps=30.0, unit=1.0, picture=None, errors=None, viewer=False, tap=None,
              stamp=None, cache=None, scope=None, input_stamp=None, heard=None, sound=None, sources=None, start=0, linear=False, world=None, outlines=None,
              _given=None, _peek=None):
    """Work out graph's output (params: the effect's e["params"]) for the w x h texture src_tex (the effect's input)
    at clip time t.
    alloc(w, h[, dtype]) -> an object with .tex and .fbo (16-bit floats, or what dtype says: see WIDE), free(it): where nodes are drawn. picture(node id) ->
    (texture, 3 x 3 map, done) of a source node's picture (see Engine.run_tex's sources) or None.
    viewer: show the picture a 預覽 node takes instead of the output (the editor's preview, not an export).
    tap(node id, output, texture, signature): told every picture a node gives (the editor's thumbnails, see thumb_tap; the
    signature is None unless there is a cache).
    cache (a Cache), scope (the effect's id) and stamp(node id[, paint, linked]) -> something hashable that says what a source's
    picture is (the same stamp: the same picture; None: it may be a different one every time, as a video's) keep the pictures of
    the costly nodes from one evaluation to the next: a node whose picture is kept, or that only nodes with kept pictures need, is
    not drawn. The nodes that read the picture the effect was given (the clip) are kept only with input_stamp, which says what
    that picture is in the same way (None: it may be a different one every time).
    heard(node id) -> the number a 電平 → 數值 node reads now (soundmeter.heard; None: they read 0).
    sound(value) -> how loud the sound an effect parameter or a 聲音來源 node names ("<level>/<channel>") is now, for one linked
    straight into a number (None: 0); sources: the effect's e["sources"] (which sound a 聲音來源 node has chosen).
    start: where the clip begins on its level's timeline (us): what a 時間線時間 node adds to the clip's own time.
    world(what, arg) -> (width, height) of what the project says (render.Renderer.world_size: a canvas, a source's picture, the clip's own media): what the
    解析度 nodes give (None: not known).
    outlines (render.PicturesTaken): the pictures path nodes take (graph.PICTURE_OPS): .size, .map (the picture's uv of its own uv) and
    .give(node, socket, signature, read) with read() -> RGBA rows, called before a node drawn from them is asked for.
    linear: 線性光 (as Blender's compositor): the pictures that come in (the clip's, the source nodes') are turned into linear light,
    and so are the colours the nodes are set to (a colour box, a colour node, the effect's colour parameters); the nodes work on
    that, and the result is turned back.
    Returns (texture, owner): owner is the object to give back to free when done with it (None: the
    texture is src_tex itself, or the cache's); (None, None) when the graph has no output. Node errors go to errors."""
    errors = errors if errors is not None else []
    if linear:
        if tap is not None:
            tap = (lambda f: lambda n, o, tex, sig=None: f(n, o, tex, sig, linear=True))(tap)
        if input_stamp is not None:
            input_stamp = (input_stamp, "linear")
        if stamp is not None:
            stamp = (lambda f: lambda *a: (lambda s: None if s is None else (s, "linear"))(f(*a)))(stamp)
    raw, graph = graph, _measured(flatten(graph), params, heard, _given)
    zoned = any(n["type"] == FILTER and n.get("ref") in _zones.PAIRS for n in graph["nodes"].values())
    # (what a zone's copies are bound to; without one only the group inputs that hold a value of their own are asked for - values.py reads the rest)
    bound = binds(raw, params) if zoned else group_binds(raw, params) if raw is not graph else {}
    origin = {}
    if zoned:                                                 # (a zone: its rounds / copies)
        rounds = {}
        graph, origin = _zones.unroll(graph, params, t, bound, _given, rounds)
        if origin:
            def orig(f, own=False):
                """f for the original node of a copy (own: drawn as the copy, its parameters and its rounds, see zones.as_copy)."""
                if f is None:
                    return None

                def call(n, *a):
                    o = origin.get(n, n)
                    if not own or o == n:
                        return f(o, *a)
                    with _zones.as_copy(params, n, o, rounds.get(n, ())):
                        return f(o, *a)
                return call
            picture, stamp, tap = orig(picture, True), orig(stamp, True), orig(tap)
    nodes, links = graph["nodes"], graph["links"]
    out = next((i for i, n in nodes.items() if n["type"] == OUTPUT), None)
    if out is None:
        return None, None
    # the values the CPU can work out (values.py): effect parameters, constants, number nodes - a picture is read only where one is linked
    vals = _values.Values(None, {"graph": raw, "params": params, "sources": sources}, graph, t, (w, h), fps, sound=sound, start=start, world=world, length=duration,
                          binds={k: v for k, v in bound.items() if v.startswith("@")})
    if any(n.get("ref") == _MAKE_LIST for n in nodes.values()):   # (a 列表 of pictures: a link that hands on one of its items - 取第幾項, or
        swapped = None                                            # the list itself, its first - reads the output that gives that picture)
        for i, l in enumerate(links):
            src, to = nodes.get(l["from"]), nodes.get(l["to"])
            if src is None or to is None or to["type"] == REROUTE or is_cpu_only(to) or not (src["type"] == REROUTE or is_cpu_only(src)):
                continue
            at = vals.picked((l["from"], l.get("out") or ""))
            if at is None:
                continue
            swapped = swapped if swapped is not None else list(links)
            swapped[i] = None if at == _values.EMPTY else {"from": at[0], "to": l["to"], "socket": l["socket"], **({"out": at[1]} if at[1] else {})}
        if swapped is not None:
            links = [l for l in swapped if l is not None]
            graph = {**graph, "links": links}
            vals = _values.Values(None, {"graph": raw, "params": params, "sources": sources}, graph, t, (w, h), fps, sound=sound, start=start, world=world, length=duration,
                                  binds={k: v for k, v in bound.items() if v.startswith("@")})
    made_of = {}                                              # (an effect parameter into a picture input: drawn as a constant node would be)
    for i, l in enumerate(links):
        src = nodes.get(l["from"])
        if src is None or (src["type"] not in (PARAMS, INPUT, REROUTE) and not is_cpu_only(src)) or l["socket"].startswith(PARAM):      # (asked of every link at every frame: the few that may hand on a parameter)
            continue
        to = nodes.get(l["to"])
        if to is None or to["type"] not in (FILTER, OUTPUT, VIEWER, SOURCE) or not vals.from_parameter((l["from"], l.get("out") or "")):
            continue
        typed = vals.sockets(l["to"]).get(l["socket"])
        if typed is None or typed.param is not None or typed.kind not in ("image", "any", "color", "float", "vec3"):
            continue
        key = (l["from"], l.get("out") or "")
        const = made_of.get(key)
        if const is None:
            got = vals.constant_for(key)
            if got is None:
                continue
            const = made_of[key] = (f"\0const:{len(made_of)}", got)
        made_of[i] = const[0]
    if made_of:
        nodes = dict(nodes)
        links = list(links)
        for key, const in made_of.items():
            if isinstance(key, int):
                links[key] = {"from": const, "to": links[key]["to"], "socket": links[key]["socket"]}
            else:
                cid, (ref, values) = const
                nodes[cid] = {"type": FILTER, "ref": ref}
                for name, v in values.items():
                    k = param_key(cid, name)
                    if _given is not None:
                        _given.setdefault(k, params.get(k, _MISSING))
                    params[k] = v
        graph = {**graph, "nodes": nodes, "links": links}
        vals = _values.Values(None, {"graph": raw, "params": params, "sources": sources}, graph, t, (w, h), fps, sound=sound, start=start, world=world, length=duration,
                              binds={k: v for k, v in bound.items() if v.startswith("@")})
    feed = {(l["to"], l["socket"]): (l["from"], l.get("out") or "") for l in links if l["from"] in nodes and l["to"] in nodes
            and not gives_params(nodes[l["from"]], l.get("out")) and nodes[l["from"]]["type"] not in WORDS
            and nodes[l["from"]]["type"] != SOUND_SOURCE and not is_cpu_only(nodes[l["from"]])     # (the node and the output it gives; words, sounds and values worked out on the CPU are no picture,
            and not (nodes[l["from"]]["type"] == REROUTE and nodes[l["to"]]["type"] != REROUTE     # nor is an effect parameter a 繞線 hands on)
                     and vals.from_parameter((l["from"], "")))}
    round_to = {}                                             # (output of a zone of outlines) -> what goes into it, where a path node in it or before it takes a picture:
    if zoned:                                                 # (a 迴圈區域 of outlines was not unrolled: its output is drawn from the
        for n, node in nodes.items():                         # outlines the renderer works out, as a path node is - _outline_zone)
            if _outline_zone(node):
                f = feed.pop((n, "src"), None)
                if f is not None and outlines is not None and cuts_picture(graph):      # (that picture has to be worked out)
                    round_to[n] = f
    view = viewed(graph) if viewer else None
    if view and (view[0] not in nodes or nodes[view[0]]["type"] in (PARAMS, FRAME, OUTPUT, VIEWER)):
        view = None
    ctrl = {}                                                 # (node, parameter) -> what a picture linked into its tick / menu socket says
    kept = (cache, scope, stamp, input_stamp) if cache is not None else None
    reach, todo = set(), [view[0] if view else out]
    feeds_of = {}                                             # consumer -> the pictures that feed it
    for (to, _s), f in feed.items():
        feeds_of.setdefault(to, []).append(f)
    for to, f in round_to.items():
        feeds_of.setdefault(to, []).append(f)
    while todo:                                               # (only the nodes the result comes from: a control of any other is not read)
        n = todo.pop()
        if n not in reach:
            reach.add(n)
            todo += [f[0] for f in feeds_of.get(n, ())]
    for (to, sock), f in list(feed.items()):
        p = param_of(graph, to, sock) if sock.startswith(PARAM) else None
        if p is not None and p.type == "curve":             # (a curve constant, straight or through 繞線: its curve is the parameter's, not a picture)
            c = through_reroutes(graph, f[0])
            if is_curve_constant(nodes[c]):
                del feed[(to, sock)]
                if to in reach:
                    key, src_key = param_key(to, p.name), param_key(c, "curve")
                    if _given is not None:
                        _given.setdefault(key, params.get(key, _MISSING))
                    params[key] = copy.deepcopy(params.get(src_key, fx.for_node(nodes[c]).params[0].default))
                continue
        if p is not None and p.type in fx.SOURCE_TYPES and to in reach and nodes[to]["type"] == FILTER:
            d_to = fx.for_node(nodes[to])
            if d_to.particles and p.name != d_to.sprite:      # (particles are placed by plain numbers, one for all of them: the value linked in, or
                typed = vals.sockets(to).get(sock)            # what a picture says at its middle - the filter's own pass still reads the picture at every pixel)
                known = vals.linked(to, typed) if typed is not None else None
                if known is None and p.type == "color":
                    c = _centre(eng, graph, f, params, src_tex, alloc, free, t, duration, fps, unit, picture, errors, known=kept)
                    known = [float(c[0]), float(c[1]), float(c[2]), 1.0]
                elif known is None:
                    known = _control(eng, graph, f, params, src_tex, alloc, free, t, duration, fps, unit, picture, errors, known=kept)
                ctrl[(to, p.name)] = known
        drawn = nodes[to]["type"] == SOURCE and is_drawn(nodes[to])      # (a shape / text node: its fields are read once)
        if p is not None and (p.type in CONTROL_TYPES + VECTOR_TYPES or (drawn and p.type in fx.SOURCE_TYPES)):
            del feed[(to, sock)]                              # (read once, a number: the picture itself is not drawn for it)
            if to not in reach:
                continue
            typed = vals.sockets(to).get(sock)
            known = vals.linked(to, typed) if typed is not None else None      # (one value the CPU works out: no picture is drawn to read it)
            if known is not None:
                if drawn:
                    key = param_key(to, p.name)
                    if _given is not None:
                        _given.setdefault(key, params.get(key, _MISSING))
                    params[key] = known
                else:
                    ctrl[(to, p.name)] = known
                continue
            if drawn:
                if p.type == "color":
                    c = _centre(eng, graph, f, params, src_tex, alloc, free, t, duration, fps, unit, picture, errors, known=kept)
                    v = [float(c[0]), float(c[1]), float(c[2]), 1.0]
                elif p.type in VECTOR_TYPES:                  # (a number gives the same to X and Y: 縮放 / 移動（矢量）)
                    c = _centre(eng, graph, f, params, src_tex, alloc, free, t, duration, fps, unit, picture, errors, known=kept)
                    v = fx.finite(p, [float(x) for x in c[:2 if p.type == "vec2" else 3]])
                else:
                    v = _control(eng, graph, f, params, src_tex, alloc, free, t, duration, fps, unit, picture, errors, known=kept)
                    if p.type == "bool":
                        v = v > 0.5
                    elif p.type == "menu":
                        v = p.items[fx.menu_index(p, v)] if p.items else v
                    else:                                     # (a whole number is rounded by what draws the node)
                        v = fx.finite(p, v)
                key = param_key(to, p.name)
                if _given is not None:
                    _given.setdefault(key, params.get(key, _MISSING))
                params[key] = v
                continue
            if p.type in VECTOR_TYPES:
                c = _centre(eng, graph, f, params, src_tex, alloc, free, t, duration, fps, unit, picture, errors, known=kept)
                ctrl[(to, p.name)] = list(c[:2 if p.type == "vec2" else 3])
                continue
            v = _control(eng, graph, f, params, src_tex, alloc, free, t, duration, fps, unit, picture, errors, known=kept)
            ctrl[(to, p.name)] = v > 0.5 if p.type == "bool" else v         # (a whole number: rounded where it is used)
    order, state = [], {}

    def visit(first):
        """order: every node the result comes from, each after the ones that feed it (no recursion: a chain of nodes can be long)."""
        stack = [(first, iter(feeds_of.get(first, ())))]
        state[first] = 1
        while stack:
            n, feeds = stack[-1]
            for f in feeds:
                m = f[0]
                if state.get(m) == 1:
                    raise GraphError(tr("節點連成了迴圈"))
                if state.get(m) != 2:
                    state[m] = 1
                    stack.append((m, iter(feeds_of.get(m, ()))))
                    break
            else:
                state[n] = 2
                order.append(n)
                stack.pop()

    visit(view[0] if view else out)                           # (a viewed node: the picture at it, not the output)
    final = view or feed.get((out, "src"))
    time = t / US
    prog = min(1.0, max(0.0, t / max(1, duration)))
    frame = max(0, round(t * fps / US))

    def linear_pass(tex, back):
        """A new w x h picture: tex in linear light (back: from it), or None when that could not be drawn."""
        dest = alloc(w, h, WIDE)
        if _run(eng, fx.get(LINEAR_LIGHT), {"back": back}, tex, w, h, [(0, dest)], t / US, prog, frame, unit, None, None, errors):
            return dest
        free(dest)
        return None
    settings = {}

    value_fed = vals.value_fed()

    def values(n, d):
        got = settings.get(n)
        if got is None:
            if n in value_fed:                                # (an effect parameter, words or a group's own value may feed it: values.py says)
                got = {p.name: fx.uniform_value(menu_constant_param(graph, n, p), ctrl[(n, p.name)] if (n, p.name) in ctrl else
                                                vals.stored(n, p, d), t) for p in d.params}
            else:                                             # (its parameters are its own, as stored)
                got = {p.name: fx.uniform_value(menu_constant_param(graph, n, p), ctrl[(n, p.name)] if (n, p.name) in ctrl else
                                                params.get(param_key(n, p.name)), t) for p in d.params}
            if linear:                                        # (線性光: the colours too - one read off a picture as well: the nodes that
                for p in d.params:                            # work that out are drawn without it)
                    if p.type == "color" and isinstance(got.get(p.name), (tuple, list)):
                        v = got[p.name]
                        got[p.name] = tuple(to_linear(float(x)) for x in v[:3]) + tuple(v[3:])
            settings[n] = got
        return got

    for (to, sock) in list(feed):                             # (@use: a picture the settings do not read is not worked out - Blender's lazy Switch)
        node = nodes[to]
        if node["type"] == FILTER and not node.get("mute"):
            d = fx.for_node(node)
            conds = d.input_use.get(sock)
            if conds is not None and not fx._holds(conds, fx.named(d, values(to, d))):
                del feed[(to, sock)]

    taken = _pictures_taken(graph, nodes, order, feed) if outlines is not None else {}
    if tap is None:                                           # (what path nodes hand each other are outlines: the renderer goes through those itself,
        for (to, sock) in list(feed):                         # none of them is drawn for it. The editor's thumbnails want every one)
            if is_vecop(nodes[to]) and not sock.startswith(PARAM):
                del feed[(to, sock)]
    for n, got in taken.items():
        for i, (_m, _sock, f) in enumerate(got):
            feed[(n, _TAKEN + str(i))] = f
    feeds_of = {}                                             # (again: the controls and the pictures a setting does not read are gone)
    for (to, _s), f in feed.items():
        feeds_of.setdefault(to, []).append(f)
    wide = wide_nodes(order, nodes, feed, values) if WIDE != "f2" else set()
    # (every picture goes to the thumbnails: those are small copies of whole ones)
    single = single_pixels(order, nodes, feed, final, eng.overscan is not None) if fuse.numbers_once and tap is None else set()

    def surface(n):
        """Where node n's picture is drawn."""
        size = (1, 1) if n in single else (w, h)
        return alloc(*size, WIDE) if n in wide else alloc(*size)
    # what each picture depends on (None: something that changes whatever is set), and which are kept from before
    sigs = {}
    warm = ()
    if cache is not None or _peek is not None:
        asked = {f[0] for f in feed.values()} | {final[0] if final is not None else None}
        for n in order:
            if n not in asked and is_vecop(nodes[n]) and tap is None:      # (its outlines are part of another path node's: nobody asks for it as a picture)
                continue
            _sign(n, nodes[n], feed, sigs, values, w, h, (unit, eng.overscan), time, prog, frame, stamp, input_stamp)
    if cache is not None:
        cache.begin(free)
        cache.settle(scope, sigs, feed)
        warm = cache.warm.get(scope, ())
    if _peek is not None:                                     # (_centre: only the colour at the middle is wanted - the one kept when the picture would be the same)
        _peek["sig"] = sigs.get(final) if final is not None else None
        had = _peek["numbers"].get(_peek["key"])
        if _peek["sig"] is not None and had is not None and had[0] == _peek["sig"]:
            _peek["hit"] = had[1]
            return None, None

    result, seen = final, set()                               # (the picture the result is: what a 繞線 or a muted node hands on is the one before it)
    while result is not None and result not in seen and result[0] in nodes and \
            (nodes[result[0]]["type"] == REROUTE or (nodes[result[0]]["type"] == FILTER and nodes[result[0]].get("mute"))):
        seen.add(result)
        result = feed.get((result[0], "src"))

    def cached(f):
        node = nodes[f[0]]
        if cache is None or sigs.get(f) is None or node["type"] != FILTER or node.get("mute"):
            return False
        d = fx.for_node(node)
        return not d.error and (traits(d)[2] or f == result or f in warm)

    hits, miss, needed = {}, set(), set()

    def demand(f):
        if f in hits or f in miss:
            return
        item = cache.get((scope, *f), sigs[f]) if cached(f) else None
        if item is not None and (f[0] in single or (item.w, item.h) == (w, h)):      # (one kept as a pixel is no picture for who needs a whole one)
            hits[f] = item
            return
        miss.add(f)
        if f[0] in needed:
            return
        needed.add(f[0])
        for g in feeds_of.get(f[0], ()):
            demand(g)

    if tap is not None:                                       # (every picture goes to the editor's thumbnails)
        for (to, _s), f in feed.items():
            if to in order and f[0] in order:
                demand(f)
    if final is not None:
        demand(final)
    if view is None:
        needed.add(out)                                       # (the output node records the result)
    if cache is not None:
        for f in sigs:                                        # (what is not asked for this time stays while the graph is the same)
            if cached(f):
                cache.touch((scope, *f), sigs[f])
    users = {}
    for (to, _s), f in feed.items():
        if to in needed and f[0] in needed:
            users[f] = users.get(f, 0) + 1
    if final is not None and final[0] in needed:
        users[final] = users.get(final, 0) + 1                # (the caller keeps the result)
    made = {}                  # node id -> (texture, owner)
    left = {}                  # id(owner) -> uses left of it
    blank = [None]

    def empty():
        if blank[0] is None:
            blank[0] = alloc(w, h)
        return blank[0].tex

    def put(n, tex, owner, o=""):
        made[(n, o)] = (tex, owner)
        if tap is not None:
            tap(n, o, tex, sigs.get((n, o)))
        if owner is not None:
            left[id(owner)] = left.get(id(owner), 0) + users.get((n, o), 0)

    moving = cache.moving.get(scope, ()) if cache is not None else ()

    def keep(n, o, dest):
        """Whether the cache took the picture dest of node n's output o."""
        f = (n, o)
        return cache is not None and cached(f) and cache.put((scope, n, o), sigs[f], dest, last=f == result, moving=f in moving)

    def take(n, socket):
        f = feed.get((n, socket))
        return made[f][0] if f in made else None

    def done_with(n):
        for f in feeds_of.get(n, ()):
            if f in made:
                owner = made[f][1]
                if owner is not None:
                    left[id(owner)] -= 1
                    if left[id(owner)] <= 0:
                        free(owner)

    def alias(n, f, o=""):
        tex, owner = made[f] if f in made else (empty(), None)
        put(n, tex, owner, o)

    def spread(f):
        """A new picture of the full size of the number that was drawn as one pixel for f, the same kind of floats; None when f's
        picture is no such pixel (its size says: a 繞線 or a muted node hands one on too) or that could not be drawn."""
        tex = made[f][0] if f in made else None
        if tex is None or tex is src_tex or tex.size != (1, 1) or (w, h) == (1, 1):
            return None
        dest = alloc(w, h, tex.dtype)
        was, tex.filter = tex.filter, (eng.mgl.NEAREST, eng.mgl.NEAREST)      # (its value as it is: Mesa makes no number of an infinite one between two)
        try:
            if _run(eng, fx.get(OVERSCAN_OUT), {}, tex, w, h, [(0, dest)], time, prog, frame, unit, None, None, errors):
                return dest
        finally:
            tex.filter = was
        free(dest)
        return None

    def taken_rows(tex):
        """Picture tex laid over the clip's frame (outlines.size), read back: RGBA rows, premultiplied; None when that could not be drawn."""
        lit = linear_pass(tex, True) if linear and tex.size == (w, h) else None
        fw, fh = outlines.size
        own = eng.overscan[0] if eng.overscan else (1.0, 1.0, 0.0, 0.0)      # (where the frame is in tex)
        m = outlines.map
        there = tuple(own[2 + r] * m[c * 3 + 2] + own[r] * m[c * 3 + r] if r < 2 else m[c * 3 + 2] for c in range(3) for r in range(3))
        dest, was = alloc(fw, fh), eng.overscan
        try:
            eng.overscan = None
            ok = _run(eng, fx.get(PICTURE), {"color": (0.0, 0.0, 0.0, 0.0)}, empty(), fw, fh, [(0, dest)], time, prog, frame, unit,
                      {"color": (lit.tex if lit is not None else tex, there)}, None, errors)
            return read_rgba8(dest.tex) if ok else None
        finally:
            eng.overscan = was
            free(dest)
            if lit is not None:
                free(lit)

    def filter_node(n, node):
        d = fx.for_node(node)
        main = feed.get((n, "src"))
        names = [o for o, _ in outputs(node)]
        if node.get("mute") or d.error:
            if d.error:
                errors.append(tr("{name}：{error}").format(name=d.name, error=d.error))
            for o in names:
                alias(n, main, o)
        elif node.get("ref") == AI_DENOISE:                       # (on the CPU: aidenoise.py)
            got = _ai_denoise(take(n, "src"), values(n, d), d, w, h, alloc, linear, errors)
            if got is None:
                for o in names:
                    alias(n, main, o)
            else:
                put(n, got.tex, None if keep(n, names[0], got) else got, names[0])
        else:
            vals = dict(values(n, d))
            srcs = {}
            for p in d.params:
                pt = take(n, PARAM + p.name)
                if pt is not None and p.type in fx.SOURCE_TYPES:
                    srcs[p.name] = (pt, IDENTITY)
                    if p.type == "float":                 # (a node's number is the number: 0 gives 0 and 1 gives 1, and 5 gives 5)
                        vals[p.name + fx.RANGE_MIN], vals[p.name + fx.RANGE_MAX] = 0.0, 1.0
            ins = {name: take(n, name) for name, _ in d.inputs}
            wanted = [(k, o) for k, o in enumerate(names) if (n, o) in miss]     # (an output nothing reads, or has kept, is not drawn)
            dests = [surface(n) for _ in wanted]
            if not _run(eng, d, vals, take(n, "src") or empty(), w, h, [(k, dest) for (k, _o), dest in zip(wanted, dests)], time,
                        prog, frame, unit, srcs, ins, errors, src_on=take(n, "src") is not None):
                for dest in dests:
                    free(dest)
                whole = spread(main) if n not in single else None     # (the picture it was given goes on - a number as a whole one: this may be the result)
                for _k, o in wanted:
                    if whole is None:
                        alias(n, main, o)
                    else:
                        put(n, whole.tex, whole, o)
            else:                                                 # (one run for all of them: see Engine.run_outputs)
                for dest, (_k, o) in zip(dests, wanted):
                    put(n, dest.tex, None if keep(n, o, dest) else dest, o)

    groups, absorbed = ({}, set()) if tap is not None or not fuse.enabled else _plan_fusion(nodes, feed, order, needed, miss, users, final, cached, fx, ctrl)

    def fused_group(members):
        """Draw the nodes of a group (see fuse.py) in one pass; False when that cannot be done (they are drawn one by one then)."""
        rank = {m: i for i, m in enumerate(members)}
        wanted_out = next(o for o, _ in outputs(nodes[members[-1]]) if (members[-1], o) in miss)
        wirings, ext, exts, defs, outs = [], [], {}, [], []
        for m in members:
            d = fx.for_node(nodes[m])
            names = [o for o, _ in outputs(nodes[m])]
            wiring = {}
            for sock in ["src"] + [name for name, _ in d.inputs]:
                f = feed.get((m, sock))
                if f is None:
                    continue
                if f[0] in rank:
                    wiring[sock] = ("node", rank[f[0]])
                elif f in made:
                    if f not in exts:
                        exts[f] = len(ext)
                        ext.append(f)
                    wiring[sock] = ("ext", exts[f])
            o = wanted_out if m == members[-1] else next(o for o, _ in outputs(nodes[m]) if (m, o) in miss)
            outs.append(names.index(o) if o in names else 0)
            defs.append((d, wiring, outs[-1]))
            wirings.append(wiring)
        if len(ext) > fuse.MAX_EXTERNAL:
            return False
        built = fuse.build(defs, [m in wide for m in members])
        if built is None or built[0].key() in fuse.bad:
            return False
        fused, mapping = built
        vals = {}
        for i, pname, new in mapping:
            vals[new] = values(members[i], defs[i][0])[pname]
        dest = surface(members[-1])
        mine = []
        if not _run(eng, fused, vals, empty(), w, h, [(0, dest)], time, prog, frame, unit, None,
                    {f"e{k}": made[f][0] for k, f in enumerate(ext)}, mine, src_on=False):
            free(dest)
            fuse.bad.add(fused.key())
            return False
        put(members[-1], dest.tex, dest, wanted_out)
        return True

    for f, item in hits.items():
        put(f[0], item.tex, None, f[1])
    for n in order:
        if n not in needed:
            continue
        node = nodes[n]
        kind = node["type"]
        if kind in (PARAMS, FRAME, VIEWER):
            continue
        if kind == REROUTE:                                   # (a bend in a link: the picture goes on)
            alias(n, feed.get((n, "src")))
            done_with(n)
            continue
        if kind == INPUT:
            if linear:
                lin = linear_pass(src_tex, False)
                put(n, *((lin.tex, lin) if lin is not None else (src_tex, None)))
            else:
                put(n, src_tex, None)
        elif kind == OUTPUT:
            f = feed.get((n, "src"))
            if f is None and not any(l["to"] == n for l in links):     # (nothing linked into the output: an empty picture, as Blender's)
                made[(n, "")] = (empty(), None)
            else:
                made[(n, "")] = made[f] if f in made else (src_tex, None)
        elif kind == SOURCE or _outline_zone(node):
            def draw(pic, dest):
                ptex, pmap, give = pic[:3]
                try:
                    _run(eng, fx.get(PICTURE), {"color": (0.0, 0.0, 0.0, 0.0)}, empty(), w, h, [(0, dest)], time, prog, frame, unit,
                         {"color": (ptex, pmap)}, None, errors)
                finally:
                    if give:
                        give()
            if outlines is not None:
                outlines.drawing = True
            for m, sock, f in taken.get(n, ()):
                if f in made:
                    outlines.give(m, sock, sigs.get(f), lambda f=f: taken_rows(made[f][0]))
            asset = is_asset(node)
            linked = frozenset(part for part, sock, _l in ASSET_PAINTS if take(n, sock) is not None) if asset else frozenset()
            pic = (picture(n, None, linked) if asset else picture(n)) if picture else None
            dest = alloc(w, h)
            if pic is not None:
                draw(pic, dest)
                for part, sock, _label in ASSET_PAINTS:         # (a picture as the fill / outline: where that paint is, from it)
                    mask = picture(n, part, linked) if part in linked else None
                    if mask is None:
                        continue
                    where = alloc(w, h)
                    draw(mask, where)
                    mixed = alloc(w, h)
                    if _run(eng, fx.get(SHAPE_PAINT), {"over": part == "stroke"}, take(n, sock), w, h, [(0, mixed)], time, prog, frame, unit,
                            None, {"base": dest.tex, "mask": where.tex}, errors):
                        free(dest)
                        dest = mixed
                    else:
                        free(mixed)
                    free(where)
            if linear and pic is not None:
                lin = linear_pass(dest.tex, False)
                if lin is not None:
                    free(dest)
                    dest = lin
            put(n, dest.tex, dest)
        else:
            if n in absorbed:                                     # (drawn inside the group it belongs to, see below)
                continue
            if n in groups:
                if not fused_group(groups[n]):
                    for m in groups[n]:
                        filter_node(m, nodes[m])
                for m in groups[n]:
                    done_with(m)
                continue
            filter_node(n, node)
        done_with(n)
    if cache is not None:
        cache.sweep(scope)
    tex, owner = made[final] if final in made else made.get((out, ""), (src_tex, None))
    if linear and tex is not None:                            # (線性光: back to what the rest of the program draws)
        back = linear_pass(tex, True)
        if back is not None:
            if owner is not None and (blank[0] is None or owner is not blank[0]):
                free(owner)
            tex, owner = back.tex, back
    if blank[0] is not None:
        if tex is blank[0].tex:                               # (an empty graph: nothing drawn)
            return tex, blank[0]
        free(blank[0])
    return tex, owner


def _ai_denoise(tex, vals, d, w, h, alloc, linear, errors):
    """AI 降噪 as a node: the picture tex read back, worked out by aidenoise.py and sent up again into a new w x h picture of floats;
    None when there is no picture or no library (said in errors)."""
    import numpy as np
    from .. import aidenoise
    if tex is None:
        return None
    if not aidenoise.available():
        errors.append(tr("AI 降噪：找不到 Open Image Denoise"))
        return None
    tw, th = tex.size
    raw = gpusync.read(tex)
    a = (np.frombuffer(raw, np.uint8).reshape(th, tw, 4) / 255.0 if tex.dtype == "f1" else
         np.frombuffer(raw, np.float16 if tex.dtype == "f2" else np.float32).reshape(th, tw, 4)).astype(np.float32)
    al = a[..., 3:]
    rgb = a[..., :3] / np.maximum(al, 1e-6)
    q = next((p for p in d.params if p.name == "quality"), None)
    qv = vals.get("quality", 1)
    quality = q.items[int(qv)] if q is not None and q.items and isinstance(qv, (int, float)) and 0 <= int(qv) < len(q.items) else str(qv)
    try:
        out = aidenoise.denoise(rgb if linear else np.clip(rgb, 0.0, 1.0), quality, linear)
    except RuntimeError as exc:
        errors.append(tr("AI 降噪：{exc}").format(exc=exc))
        return None
    dest = alloc(w, h)
    pix = np.concatenate([out * al, al], -1)
    dest.tex.write(np.ascontiguousarray(pix.astype(np.float16 if dest.tex.dtype == "f2" else np.float32 if dest.tex.dtype == "f4"
                                                   else np.uint8)).tobytes() if dest.tex.dtype != "f1" else
                   np.ascontiguousarray((np.clip(pix, 0, 1) * 255 + 0.5).astype(np.uint8)).tobytes())
    return dest


def _plan_fusion(nodes, feed, order, needed, miss, users, final, cached, fx_, ctrl):
    """({last node id: [member ids, drawn first to last]}, the ids of the members that are not the last): the nodes drawn in
    one pass (fuse.py). A group is a pointwise node and the pointwise nodes before it whose picture only it reads."""
    def fusable(n):
        node = nodes[n]
        if node["type"] != FILTER or node.get("mute") or n not in needed or _outline_zone(node):
            return None
        d = fx_.for_node(node)
        if not fuse.can_fuse(d) or any((n, PARAM + p.name) in feed for p in d.params):
            return None
        names = [o for o, _ in outputs(node)]
        if len([o for o in names if (n, o) in miss]) != 1 or any(cached((n, o)) for o in names):
            return None
        return d
    ok = {n: fusable(n) for n in order}
    absorbed, groups = set(), {}
    for root in reversed(order):
        if root in absorbed or ok.get(root) is None:
            continue
        members, todo, uniforms = [root], [root], fuse.uniforms(ok[root])
        while todo and len(members) < fuse.MAX_NODES:
            c = todo.pop()
            for sock in ["src"] + [name for name, _ in ok[c].inputs]:
                f = feed.get((c, sock))
                if f is None or len(members) >= fuse.MAX_NODES:
                    continue
                p = f[0]
                if p in members or p in absorbed or ok.get(p) is None or users.get(f) != 1 or f == final or (p, f[1]) not in miss:
                    continue
                if uniforms + fuse.uniforms(ok[p]) > fuse.MAX_UNIFORMS:        # (it starts a group of its own)
                    continue
                uniforms += fuse.uniforms(ok[p])
                members.append(p)
                todo.append(p)
        if len(members) < 2:
            continue
        absorbed.update(members[1:])
        groups[root] = sorted(members, key=order.index)
    return groups, absorbed


def _sign(n, node, feed, sigs, values, w, h, unit, time, prog, frame, stamp, input_stamp):
    """Set sigs[(n, output)] for node n: a digest of everything its picture depends on, or None when something it reads
    changes whatever the settings say (the picture the effect was given without an input_stamp, a source with no stamp)."""
    kind = node["type"]
    if kind == INPUT:
        if input_stamp is not None:
            sigs[(n, "")] = _digest("input", w, h, input_stamp)
    elif kind == REROUTE:
        f = feed.get((n, "src"))
        sigs[(n, "")] = sigs.get(f) if f is not None else _digest("blank", w, h)
    elif kind == SOURCE:
        if stamp is None:
            return
        asset = is_asset(node)
        linked = frozenset(part for part, sock, _l in ASSET_PAINTS if (n, sock) in feed) if asset else frozenset()
        what = stamp(n, None, linked) if asset else stamp(n)
        if what is None:                                      # (a picture that may be another every time: nothing kept from it)
            return
        parts = [("source", node.get("kind")), what, w, h, unit]
        for part, sock, _label in ASSET_PAINTS:
            if part in linked:
                s, mask = sigs.get(feed[(n, sock)]), stamp(n, part, linked)
                if s is None or mask is None:
                    return
                parts.append((part, mask, s))
        for (to, sock), f in feed.items():
            if to == n and sock.startswith(_TAKEN):           # (the pictures its outlines are filled with)
                if sigs.get(f) is None:
                    return
                parts.append((sock, sigs[f]))
        sigs[(n, "")] = _digest(*parts)
    elif _outline_zone(node):
        what = stamp(n) if stamp is not None else None
        given = [sigs.get(f) for (to, sock), f in feed.items() if to == n and sock.startswith(_TAKEN)]
        if what is not None and None not in given:
            sigs[(n, "")] = _digest("zone", what, w, h, unit, *given)
    elif kind == FILTER:
        d = fx.for_node(node)
        names = [o for o, _ in outputs(node)]
        main = feed.get((n, "src"))
        if node.get("mute") or d.error:                       # (the picture it is given goes on)
            s = sigs.get(main) if main is not None else _digest("blank", w, h)
            for o in names:
                sigs[(n, o)] = s
            return
        reads, timed, _heavy = traits(d)
        parts = [d.key(), w, h, unit, _settings(values(n, d)), main is not None]
        links = [(name, feed.get((n, name))) for name, _l in d.inputs]
        links += [(p.name, feed.get((n, PARAM + p.name))) for p in d.params if p.type in fx.SOURCE_TYPES]
        if reads:
            links.append(("", main))
        for name, f in links:
            if f is not None:
                s = sigs.get(f)
                if s is None:
                    return
                parts.append((name, s))
        if timed:
            parts += [time, prog, frame]
        base = hashlib.blake2b(repr(parts).encode("utf-8", "replace"), digest_size=16).digest()      # (every part is plain by now)
        for o in names:
            sigs[(n, o)] = hashlib.blake2b(base + o.encode(), digest_size=16).digest() if o else base


def _run(eng, d, vals, src, w, h, outs, time, prog, frame, unit, sources, inputs, errors, src_on=True):
    """Draw filter d's outputs outs [(output index, where: an alloc's item)] over src; False when it failed."""
    try:
        eng.run_outputs(d, vals, src, w, h, [(k, (dest.tex, dest.fbo)) for k, dest in outs], time=time, progress=prog, frame=frame,
                        unit=unit, sources=sources, inputs=inputs, src_on=src_on)
        return True
    except fx.FilterError as exc:
        errors.append(tr("節點「{name}」：{exc}").format(name=d.name, exc=exc))
        return False
