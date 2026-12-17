"""Zones, as Blender's geometry nodes have them: a pair of nodes (an input and an output) and the nodes between them, worked out
again and again.

迴圈區域 (a loop): the nodes between are worked out `count` rounds. Every round the input node gives 輸入 (what is linked into it,
the same every round), 上一次的輸出 (what the output got in the round before: nothing in the first) and 第幾次 (from 0); the output
gives the last round's result. A 索引 node anywhere in the zone gives the round too, and a 隨機值 whose ID is not linked takes it
as its ID. Old projects' path loops (迴圈起點 / 迴圈終點, "loop_in" / "loop_out": every round takes the result of the one before,
the first the input) still run as they did, kind "repeat".

The two nodes of a zone know each other: node["pair"] is the id of the other one (old path loops have none: their 迴圈終點 finds its
迴圈起點 as brackets pair up, bracket_start). The nodes in a zone, its body, are those that depend on its input (or on a 隨機值 whose
ID is not linked, or a 索引: in Blender those are fields, worked out per element) and that its output depends on.

A picture zone is worked out by unrolling it (unroll): the body is copied once per round before the graph runs, so the evaluator
sees an ordinary graph (and fuse.py can draw many copies in one pass). Path zones are worked out by the renderer (render.run_for,
run_loop)."""
import contextlib
import threading

from .graph import *
from .graph import _MISSING

LOOP_IN, LOOP_OUT = "builtin:nodes/loop_input", "builtin:nodes/loop_output"
RANDOM = "builtin:nodes/random_value"
INDEX = "builtin:nodes/index"                                        # (Blender's Index: the innermost zone's index, wherever it is in the zone)
PAIRS = {LOOP_IN: LOOP_OUT}                                          # picture zones: input ref -> output ref
PATH_PAIRS = {"for_in": "for_out", "loop_in": "loop_out"}            # path zones: input op -> output op (loop_*: old projects')
MAX_ROUNDS = 1000                                                    # (as many rounds as a path zone runs at most: render.run_for)
MAX_NODES = 4000                                                     # (an unrolled graph has no more nodes than this: fewer rounds then)


def zone_role(node):
    """(kind, end) of a zone node - kind "loop" (迴圈區域) | "repeat" (an old project's path loop), end "in" | "out" - or None for any
    other node."""
    if node is None:
        return None
    if node.get("type") == FILTER:
        ref = node.get("ref")
        return ("loop", "in" if ref == LOOP_IN else "out") if ref in (LOOP_IN, LOOP_OUT) else None
    if is_vecop(node):
        op = node.get("op")
        for kind, (a, b) in zip(("loop", "repeat"), PATH_PAIRS.items()):
            if op in (a, b):
                return kind, "in" if op == a else "out"
    return None


def pair_of(node):
    """The node a zone node is added with: {"type", "ref" | "kind" + "op"} of its other end (None: it is no zone input)."""
    if node.get("type") == FILTER and node.get("ref") in PAIRS:
        return {"type": FILTER, "ref": PAIRS[node["ref"]]}
    if is_vecop(node) and node.get("op") in PATH_PAIRS:
        return {"type": SOURCE, "kind": VECTOR, "op": PATH_PAIRS[node["op"]]}
    return None


def _into(graph):
    into = {}
    for l in graph["links"]:
        into.setdefault(l["to"], []).append(l)
    return into


def bracket_start(graph, end):
    """The 迴圈起點 that goes with a 迴圈終點 `end` of an old project (no "pair"): the first one found going back up its inputs that no
    other 迴圈終點 on the way has taken (loops inside loops pair up as brackets do). None when there is none."""
    into = _into(graph)
    nodes = graph["nodes"]
    memo, on_way = {}, {end}                             # (what (node, depth) found: each looked at once, not once per path to it)

    def find(nid, depth):
        if nid in on_way or nid not in nodes:
            return None
        if (nid, depth) in memo:
            return memo[(nid, depth)]
        op = nodes[nid].get("op") if is_vecop(nodes[nid]) else None
        got, below = None, depth
        if op == "loop_in":
            if depth == 0:
                got = nid
            below = depth - 1
        elif op == "loop_out":
            below = depth + 1
        if got is None:
            on_way.add(nid)
            got = next((g for g in (find(l["from"], below) for l in into.get(nid, ())) if g), None)
            on_way.discard(nid)
        memo[(nid, depth)] = got
        return got
    return next((g for g in (find(l["from"], 0) for l in into.get(end, ())) if g), None)


def partner(graph, nid):
    """The other end of the zone node nid (None: it has none)."""
    nodes = graph["nodes"]
    node = nodes.get(nid)
    role = zone_role(node)
    if role is None:
        return None
    other = node.get("pair")
    if other in nodes and (zone_role(nodes[other]) or (None,))[0] == role[0] and zone_role(nodes[other])[1] != role[1] \
            and nodes[other].get("pair") in (None, nid):
        return other
    if role == ("repeat", "out") and is_vecop(node) and other is None:          # (an old 迴圈終點)
        return bracket_start(graph, nid)
    if role == ("repeat", "in") and is_vecop(node) and other is None:
        return next((o for o, n in nodes.items() if zone_role(n) == ("repeat", "out") and n.get("pair") is None
                     and bracket_start(graph, o) == nid), None)
    return None


def zone_pairs(graph):
    """[(input id, output id)] of the graph's zones that have both ends."""
    out = []
    for nid, node in graph["nodes"].items():
        if (zone_role(node) or (None, None))[1] == "in":
            other = partner(graph, nid)
            if other is not None:
                out.append((nid, other))
    return out


def body(graph, zin, zout, into=None):
    """The ids of the nodes inside zone (zin, zout): what depends on zin (or on a 隨機值 whose ID is not linked) and what zout depends
    on, not counting zin, zout and what zin depends on."""
    nodes, links = graph["nodes"], graph["links"]
    into = into if into is not None else _into(graph)
    outof = {}
    for l in links:
        outof.setdefault(l["from"], []).append(l["to"])

    def walk(starts, step):
        seen, todo = set(), list(starts)
        while todo:
            n = todo.pop()
            if n in seen or n not in nodes:
                continue
            seen.add(n)
            todo += step(n)
        return seen
    up_out = walk([l["from"] for l in into.get(zout, ())], lambda n: [l["from"] for l in into.get(n, ())])
    up_in = walk([zin], lambda n: [l["from"] for l in into.get(n, ())])
    seeds = [zin] + [n for n in up_out - up_in if is_index(nodes[n]) or
                     is_random(nodes[n]) and not any(l["socket"] == PARAM + "id" for l in into.get(n, ()))]
    down = walk(seeds, lambda n: [] if n == zout else outof.get(n, ()))
    return (down & up_out) - up_in - {zin, zout}


def is_random(node):
    return node.get("type") == FILTER and node.get("ref") == RANDOM


def is_index(node):
    return node.get("type") == FILTER and node.get("ref") == INDEX


def count_of(graph, params, nid, t, bound, default):
    """The number of rounds / copies zone input nid asks for at clip time t: its 次數 / 份數 (the effect parameter it is bound to, or
    the 數值 / 整數 node linked into it)."""
    name = PARAM + "count"
    if (nid, name) in bound:
        v = params.get(expose_key(bound[(nid, name)]), default)
    else:
        link = next((l for l in graph["links"] if l["to"] == nid and l["socket"] == name), None)
        src = graph["nodes"].get(link["from"]) if link else None
        if src is not None and src.get("type") == FILTER and src.get("ref") in (CONSTANTS["float"], CONSTANTS["int"]):
            v = params.get(param_key(link["from"], "value"), 0)
        else:
            v = params.get(param_key(nid, "count"), default)
    try:
        return max(0, int(round(float(curves.value(v, t)))))
    except (TypeError, ValueError):
        return default


def unroll(graph, params, t, bound, given=None, rounds=None):
    """(graph, {copy id: the id it is a copy of}): graph with its picture zones unrolled (innermost first). The copies' parameters are
    put into params (given: what to put back after, as _evaluate_given does); a zone's input and output become reroutes.
    rounds: filled with {copy id: ((zone input, round, rounds), ...)} of the zones it is in, outermost first (see as_copy)."""
    origin = {}
    rounds = rounds if rounds is not None else {}
    zoned = set()                                        # (隨機值 copies that took a zone's index as their ID already)
    for _ in range(64):
        pairs = [(a, b) for a, b in zone_pairs(graph) if graph["nodes"][a].get("type") == FILTER]
        if pairs:                                        # (a zone of outlines stays as it is: the renderer runs it)
            from . import validate
            rd = validate.reader(graph)
            pairs = [(a, b) for a, b in pairs if not carries_outlines(graph, b, rd)]
        if not pairs:
            break
        into = _into(graph)
        bodies = {p: body(graph, *p, into) for p in pairs}
        ends = {n for p in pairs for n in p}
        inner = next((p for p in pairs if not (bodies[p] & ends)), pairs[0])
        graph = _unroll_one(graph, params, t, bound, given, inner, bodies[inner], origin, zoned, rounds)
    return graph, origin


def _set(params, given, key, value):
    if given is not None:
        given.setdefault(key, params.get(key, _MISSING))
    params[key] = value


def _unroll_one(graph, params, t, bound, given, zone, members, origin, zoned, rounds):
    zin, zout = zone
    nodes = dict(graph["nodes"])
    n = min(count_of(graph, params, zin, t, bound, 5), MAX_ROUNDS)
    if members:
        n = min(n, max(1, MAX_NODES // max(1, len(members))))
    links = graph["links"]
    start = next(((l["from"], l.get("out") or "") for l in links if l["to"] == zin and l["socket"] == "src"), None)
    result = next(((l["from"], l.get("out") or "") for l in links if l["to"] == zout and l["socket"] == "src"), None)
    copies = [{m: f"{m}#{zin}.{k}" for m in members} for k in range(n)]
    new_links = []
    own = {m: [] for m in members}                       # (each member's parameters: "<id>.<name>")
    for key in params:
        m = key.rsplit(".", 1)[0] if "." in key else None
        if m in own:
            own[m].append(key)
        elif m is not None and "." in m:                 # (a node id with a dot in it)
            for mm in members:
                if key.startswith(mm + "."):
                    own[mm].append(key)

    def link(a, out, b, socket):
        d = {"from": a, "to": b, "socket": socket}
        if out:
            d["out"] = out
        new_links.append(d)

    numbers = {}

    def number(k, what, value):
        nid = f"{zin}#{what}.{k}"
        if nid not in numbers:
            nodes[nid] = {"type": FILTER, "ref": CONSTANTS["float"]}
            _set(params, given, param_key(nid, "value"), float(value))
            numbers[nid] = True
        return nid, ""

    def from_input(k, out):
        """What round k reads at output `out` of the zone's input: 輸入, 上一次的輸出 (None: nothing) or 第幾次."""
        if out == "index":
            return number(k, "index", k)
        if out == "prev":
            return round_result(k - 1) if k > 0 else None
        return start

    def round_result(k):
        """What round k gives the zone's output (上一次的輸出 linked straight to it: the round before's, and so on - not
        recursively, rounds can be many)."""
        while result is not None and k >= 0:
            a, out = result
            if a in members:
                return copies[k][a], out
            if a != zin:
                return result
            if out != "prev":
                return from_input(k, out)
            k -= 1
        return None
    # (the copies: their nodes, their parameters, their links)
    for k, cp in enumerate(copies):
        for m, c in cp.items():
            nodes[c] = dict(graph["nodes"][m])
            nodes[c].pop("x", None)
            origin[c] = origin.get(m, m)
            rounds[c] = ((origin.get(zin, zin), k, n),) + rounds.get(m, ())
            for key in own[m]:
                _set(params, given, c + key[len(m):], params[key])
            if is_random(nodes[c]):
                id_key, salt_key = param_key(c, "id"), param_key(c, "salt")
                if (m, PARAM + "id") in bound:
                    pass
                elif m not in zoned and not any(l["to"] == m and l["socket"] == PARAM + "id" for l in links):
                    _set(params, given, id_key, k)
                else:
                    old = int(curves.value(params.get(salt_key, 0), t) or 0)
                    _set(params, given, salt_key, (old * 31 + k + 1) % 2147483647)
                zoned.add(c)
            elif is_index(nodes[c]) and m not in zoned:                  # (the innermost zone it is in says its index)
                _set(params, given, param_key(c, "at"), k)
                _set(params, given, param_key(c, "count"), n)
                zoned.add(c)
            elif is_index(nodes[c]):
                zoned.add(c)
        for name, v in list(bound.items()):
            if name[0] in cp:
                bound[(cp[name[0]], name[1])] = v
    for l in links:
        a, b, out, sock = l["from"], l["to"], l.get("out") or "", l["socket"]
        if b in members:
            for k, cp in enumerate(copies):
                src = (cp[a], out) if a in members else from_input(k, out) if a == zin else (a, out)
                if src is not None:
                    link(src[0], src[1], cp[b], sock)
        elif b == zout and sock == "src":
            continue
        elif a in members:                               # (from inside the zone to outside it: the last copy's)
            if copies:
                link(copies[-1][a], out, b, sock)
        elif a == zin:                                   # (the input read outside the zone: as the first round reads it)
            src = from_input(0, out) if out != "index" else number(0, out, 0)
            if src is not None:
                link(src[0], src[1], b, sock)
        elif b == zin and sock != "src":
            continue                                     # (the zone's count: read above)
        else:
            new_links.append(l)
    final = round_result(n - 1) if n else None          # (the zone's output: the last round's; none at 0 rounds)
    nodes[zin] = {"type": REROUTE}
    nodes[zout] = {"type": REROUTE}
    new_links = [l for l in new_links if not (l["to"] == zin and l["socket"] != "src")]
    if final is not None:
        link(final[0], final[1], zout, "src")
    for m in members:
        del nodes[m]
    new_links = [l for l in new_links if l["from"] in nodes and l["to"] in nodes]
    for l in new_links:                                  # (a reroute gives its picture at the unnamed output)
        if l["from"] == zin:
            l.pop("out", None)
    return {**graph, "nodes": nodes, "links": new_links}


_active = threading.local()


def active_rounds():
    """{zone input: (round, rounds)} of the picture zones the copy being drawn now is in, outermost first (empty: none): what a path
    node inside a picture zone reads as its 索引 / 第幾次 (render.Renderer.number_of)."""
    return getattr(_active, "rounds", None) or {}


@contextlib.contextmanager
def as_copy(params, copy, orig, its_rounds):
    """While the source node copy (an unrolled zone's copy of node orig) is drawn by the renderer, which knows orig only: orig's
    parameters are the copy's (what the evaluator read into it), and active_rounds() says the copy's rounds."""
    pre = copy + "."
    swap = {orig + "." + k[len(pre):]: v for k, v in params.items() if k.startswith(pre)}
    old = {k: params.get(k, _MISSING) for k in swap}
    was = getattr(_active, "rounds", None)
    params.update(swap)
    _active.rounds = {z: (k, n) for z, k, n in its_rounds}
    try:
        yield
    finally:
        _active.rounds = was
        for k, v in old.items():
            if v is _MISSING:
                params.pop(k, None)
            else:
                params[k] = v


_cpu = threading.local()


def cpu_rounds():
    """{zone input: (round, rounds)} of the zones being worked out round by round on the CPU now (values.Values: a zone that carries
    a number, words, a list), outermost first."""
    return getattr(_cpu, "rounds", None) or {}


def cpu_prev(zin):
    """(whether zone input zin is past its first round now, what its output got the round before)."""
    at = cpu_rounds().get(zin)
    return (True, (getattr(_cpu, "prev", None) or {}).get(zin)) if at and at[0] > 0 else (False, None)


@contextlib.contextmanager
def cpu_round(zin, k, n, prev):
    """While round k of n of the zone whose input is zin is worked out: prev is what its output got the round before."""
    was = getattr(_cpu, "rounds", None), getattr(_cpu, "prev", None)
    _cpu.rounds, _cpu.prev = {**(was[0] or {}), zin: (k, n)}, {**(was[1] or {}), zin: prev}
    try:
        yield
    finally:
        _cpu.rounds, _cpu.prev = was


def carries_outlines(graph, zout, reader=None):
    """Whether the zone whose output is zout hands on outlines (a path node's): such a zone is worked out by the renderer round by
    round (render.run_for), not unrolled."""
    from . import kinds, validate
    link = next((l for l in graph["links"] if l["to"] == zout and l["socket"] == "src"), None)
    if link is None:
        return False
    got = (reader or validate.reader(graph)).source(link["from"], link.get("out") or "")
    return got is not None and got[1].kind == kinds.OUTLINE


def add_zone(graph, node, x=0.0, y=0.0):
    """Add a zone - node is its input ({"type": "filter", "ref": 重複輸入 / 逐項輸入} or a path zone's) - with its output to the
    right, the two knowing each other and the input's picture going straight to the output (Blender's new zone). Returns
    (input id, output id)."""
    other = pair_of(node)
    a = add_node(graph, node, x, y)
    b = add_node(graph, {**other, **({"group": node["group"]} if node.get("group") else {})}, x + 360.0, y)
    graph["nodes"][a]["pair"], graph["nodes"][b]["pair"] = b, a
    sock = "src" if node.get("type") == FILTER else "v1"
    graph["links"].append({"from": a, "to": b, "socket": sock, **({"out": "element"} if node.get("type") == FILTER else {})})
    return a, b


# -- 隨機值 on the CPU (the path nodes' numbers): the same hash as random_value.glsl (Blender's BLI_hash.h, Jenkins lookup3) -----------
_M = 0xFFFFFFFF


def _rot(x, k):
    return ((x << k) | (x >> (32 - k))) & _M


def _final(a, b, c):
    c ^= b; c = (c - _rot(b, 14)) & _M
    a ^= c; a = (a - _rot(c, 11)) & _M
    b ^= a; b = (b - _rot(a, 25)) & _M
    c ^= b; c = (c - _rot(b, 16)) & _M
    a ^= c; a = (a - _rot(c, 4)) & _M
    b ^= a; b = (b - _rot(a, 14)) & _M
    c ^= b; c = (c - _rot(b, 24)) & _M
    return c


def hash2(kx, ky):
    a = b = c = (0xDEADBEEF + (2 << 2) + 13) & _M
    b = (b + (ky & _M)) & _M
    a = (a + (kx & _M)) & _M
    return _final(a, b, c)


def hash3(kx, ky, kz):
    a = b = c = (0xDEADBEEF + (3 << 2) + 13) & _M
    c = (c + (kz & _M)) & _M
    b = (b + (ky & _M)) & _M
    a = (a + (kx & _M)) & _M
    return _final(a, b, c)


def random_float(seed, nid, salt=0, k=-1):
    """Blender's noise::hash_to_float(seed, id[, k]) (k -2: (id, seed), as its whole numbers and 布林 hash), in 0..1."""
    s, i = int(seed) & _M, int(nid) & _M
    if salt:
        i = hash2(i, int(salt) & _M)
    v = hash2(s, i) if k == -1 else hash2(i, s) if k == -2 else hash3(s, i, k)
    return v / _M


def random_value(vals, salt=0):
    """What a 隨機值 node gives (a number; a vector's X) of its parameter values vals ({name: value})."""
    seed, nid = int(round(float(vals.get("seed", 0)))), int(round(float(vals.get("id", 0))))
    kind = vals.get("data_type", "浮點")
    if kind == "整數":
        lo, hi = int(vals.get("min_i", 0)), int(vals.get("max_i", 100))
        return float(int(random_float(seed, nid, salt, -2) * (hi + 1 - lo) + lo) // 1)
    if kind == "布林":
        return 1.0 if random_float(seed, nid, salt, -2) <= float(vals.get("probability", 0.5)) else 0.0
    if kind == "向量":
        lo, hi = vals.get("min_v", [0, 0, 0]), vals.get("max_v", [1, 1, 1])
        return lo[0] + (hi[0] - lo[0]) * random_float(seed, nid, salt, 0)
    lo, hi = float(vals.get("min_f", 0.0)), float(vals.get("max_f", 1.0))
    return lo + (hi - lo) * random_float(seed, nid, salt)


def random_typed(vals, salt=0):
    """(kind, value) a 隨機值 node gives, of its data type: a number, a whole number, a vector [x, y, z] (each axis its own, as
    random_value.glsl), or a true / false."""
    from . import kinds as K
    kind = vals.get("data_type", "浮點")
    if kind == "向量":
        seed, nid = int(round(float(vals.get("seed", 0)))), int(round(float(vals.get("id", 0))))
        lo, hi = vals.get("min_v", [0, 0, 0]), vals.get("max_v", [1, 1, 1])
        return K.VEC3, [float(lo[i]) + (float(hi[i]) - float(lo[i])) * random_float(seed, nid, salt, i) for i in range(3)]
    v = random_value(vals, salt)
    if kind == "整數":
        return K.INT, int(v)
    if kind == "布林":
        return K.BOOL, v >= 0.5
    return K.FLOAT, v


def repair_pairs(graph, made):
    """After copying nodes (made: {old id: new id}): a copied zone end knows the copy of its other end; one copied without it is
    no zone end of a zone any more (its "pair" goes)."""
    for old, new in made.items():
        node = graph["nodes"].get(new)
        if node is not None and "pair" in node:
            if node["pair"] in made:
                node["pair"] = made[node["pair"]]
            else:
                node.pop("pair")
