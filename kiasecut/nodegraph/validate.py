"""What is wrong with a graph (design/node-rewrite.md, 4): links are never refused for their kind - a bad one is drawn red with its
reason and the node effect it is in is not rendered (the other effects and clips go on).

    problems(graph, sources=None) -> [Problem]         every one of them, of the graph as it is stored (groups and all)

A Problem names a link (from, out, to, socket) or a node, and says why in words for the user."""
from ..i18n import N_, tr
from . import graph as G
from . import kinds as K
from . import nodetypes as NT
from . import zones as Z

KIND_NAMES = {K.INT: N_("整數"), K.FLOAT: N_("浮點"), K.BOOL: N_("開關"), K.MENU: N_("選單"), K.VEC2: N_("二維向量"), K.VEC3: N_("三維向量"),
              K.COLOR: N_("顏色"), K.STRING: N_("字串"), K.FONT: N_("字體"), K.SOUND: N_("聲音"), K.IMAGE: N_("圖像"), K.OUTLINE: N_("路徑輪廓"),
              K.CURVE: N_("曲線"), K.GRADIENT: N_("漸層"), K.LIST: N_("列表")}
PICTURE_LIKE = (K.INT, K.FLOAT, K.BOOL, K.MENU, K.VEC2, K.VEC3, K.COLOR)     # the kinds a picture filter draws as a picture (a number is a grey one)
# Settled with the user (2026-12-10): a value for every pixel into a socket that holds one value is read at the picture's middle, as
# before (the editor dashes the link) - not an error; a source node whose file is gone draws the "not found" picture, as before - not
# an error; a sound into a number is what a 電平 → 數值 node with its default settings reads (soundmeter.DEFAULTS).


class Problem:
    __slots__ = ("link", "node", "message")

    def __init__(self, message, link=None, node=None):
        self.message, self.link, self.node = message, link, node

    def __repr__(self):
        return f"Problem({self.message!r}, link={self.link}, node={self.node})"


def link_key(l):
    return l["from"], l.get("out") or "", l["to"], l["socket"]


def kind_name(kind):
    return tr(KIND_NAMES.get(kind, kind))


# -- what a link really carries: through 繞線 and group sockets -----------------------------------------------------------------
class _Reader:
    def __init__(self, graph):
        self.graph, self.nodes = graph, graph["nodes"]
        self.feed = {(l["to"], l["socket"]): (l["from"], l.get("out") or "") for l in graph["links"]}
        self.into = {}                                             # node -> [(from, output)] of every link into it
        for (to, _s), f in self.feed.items():
            self.into.setdefault(to, []).append(f)
        self.memo, self.srcs = {}, {}

    def source(self, nid, out, seen=()):
        """(node id, Socket) of the output that really gives what leaves node nid at `out`: behind the 繞線 and the group nodes.
        None when nothing does (a 繞線 nothing feeds, a group output that is gone, a loop of them)."""
        key, chain, walked = (nid, out), [], set()
        while True:                                                # (along the 繞線 without recursion: a chain of them can be long)
            if key in self.srcs:
                got = self.srcs[key]
                break
            node = self.nodes.get(key[0])
            if node is None or key in walked or key in seen:
                got = None
                break
            if node["type"] != G.REROUTE:
                got = self._source(key[0], key[1], node, seen + (key,))
                break
            walked.add(key)
            chain.append(key)
            up = self.feed.get((key[0], "src"))
            if up is None:
                got = None
                break
            key = up
        for k in chain:
            self.srcs[k] = got
        if not seen:
            self.srcs[key] = got
        return got

    def _source(self, nid, out, node, seen):
        if node["type"] == G.GROUP:
            o = next((o for o in node.get("outputs") or [] if o["name"] == out), None)
            return self.source(o["from"], o.get("out") or "", seen) if o else None
        up = self._zone_up(nid, out, node)                         # (a 迴圈區域's ends hand on what is linked in)
        if up is not False:
            return self.source(up[0], up[1], seen) if up else None
        if G.is_switch(node) and not out.startswith("sel_"):       # (a switch hands on one of its inputs: outlines when they all are;
            ins = [self.feed[(nid, s)] for s, _ in G.sockets(node) if not s.startswith(G.PARAM) and (nid, s) in self.feed]      # with none yet, anything)
            got = [g for g in (self.source(a, o, seen) for a, o in ins) if g is not None]
            if not got:
                return None
            if all(g[1].outline or g[1].kind == K.OUTLINE for g in got) or len({g[1].kind for g in got}) == 1:
                return got[0]                                      # (all of one kind: that kind; else each keeps its own - _into_why)
        item = self.item_socket(nid, out, node)                    # (取第幾項: of the kind the list holds)
        if item is not None:
            return nid, item
        outs = NT.of(node).outputs(node, self.graph, nid)
        sock = next((s for s in outs if s.name == out), None)
        if sock is None:
            sock = outs[0] if outs and not G.gives_params(node, out) else None
        return (nid, sock) if sock is not None else None

    def _zone_up(self, nid, out, node):
        """What an end of a 迴圈區域 hands on at `out`: the link (from, output) it comes from - its 輸入 what is linked into the zone's
        input, 上一次的輸出 and the zone's output what is linked into the zone's output - None with no such link; False for any
        other output."""
        if node["type"] != G.FILTER or node.get("ref") not in (Z.LOOP_IN, Z.LOOP_OUT) or out in ("index", "total"):
            return False
        end = nid
        if node["ref"] == Z.LOOP_IN and out == "prev":
            end = Z.partner(self.graph, nid)
        return self.feed.get((end, "src")) if end is not None else None

    # -- 列表: what a list holds ---------------------------------------------------------------------------------------------------
    def flow(self, nid, out, seen=()):
        """(kind, outline) of what really leaves node nid at `out`, as a list is made of it: K.LIST (see items), K.OUTLINE,
        K.IMAGE (a picture - or a value worked out for every pixel), else the kind of the one value (a number of any sort:
        K.FLOAT). outline: whether it can be read as outlines. (None, False): nothing leaves."""
        got = self.source(nid, out)
        if got is None:
            return None, False
        sock = got[1]
        if sock.kind == K.LIST:
            return K.LIST, self.items(got[0], sock.name, seen)[1]
        if sock.kind == K.OUTLINE:
            return K.OUTLINE, True
        single = self.single(nid, out)
        if sock.kind == K.IMAGE and single:                        # (a 混合 of numbers: a number)
            return K.FLOAT, False
        if sock.kind in (K.IMAGE, NT.ANY) or not single:
            return K.IMAGE, sock.outline
        return (K.FLOAT if sock.kind in K.NUMBER_ITEMS else sock.kind), False

    def items(self, nid, out="", seen=()):
        """(kind, outline) of the items of the list node nid gives at `out`: numbers (K.FLOAT) unless what is linked in says
        otherwise - a 組成列表 holds what its first link carries, the nodes that hand a list on (排序, 擷取, 反轉, 接合) what
        their list holds."""
        node = self.nodes.get(nid)
        if node is None or (nid, out) in seen or node["type"] != G.FILTER:
            return K.FLOAT, False
        seen += ((nid, out),)
        from .. import fx
        d = fx.for_node(node)
        if d.dynamic == "list_make":
            for sock in ["src"] + [n for n, _l in d.inputs]:
                up = self.feed.get((nid, sock))
                kind, outline = self.flow(*up, seen) if up else (None, False)
                if kind == K.LIST:
                    return self.items_at(up, seen)
                if kind is not None:
                    return kind, outline
            return K.FLOAT, False
        first = next((p for p in d.params if getattr(p, "any_items", False)), None)
        if first is None or not getattr(d, "cpu_only", False):
            return K.FLOAT, False
        up = self.feed.get((nid, G.PARAM + first.name))
        return self.items_at(up, seen) if up else (K.FLOAT, False)

    def items_at(self, link, seen=()):
        """items(...) of the list link (node, output) hands on (through 繞線 and groups); numbers when it is no list."""
        got = self.source(*link)
        if got is None or got[1].kind != K.LIST:
            return K.FLOAT, False
        return self.items(got[0], got[1].name, seen)

    def item_socket(self, nid, out, node):
        """The output of a 取第幾項 as what it gives: one item of the kind the list linked in holds. None for any other output."""
        if node["type"] != G.FILTER:
            return None
        from .. import fx
        d = fx.for_node(node)
        name = getattr(d, "item_of", None)
        if not name:
            return None
        up = self.feed.get((nid, G.PARAM + name))
        kind, outline = self.items_at(up) if up else (K.FLOAT, False)
        label = (d.outputs or [("", d.out_label)])[0][1]
        return NT.Socket(out, label, kind, NT.FIELD if kind in K.REF_KINDS else NT.SINGLE, outline=outline or kind == K.OUTLINE)

    def sinks(self, nid, socket, seen=()):
        """[(node id, Socket)] the inputs that really take what goes into `socket` of node nid: a group's members behind its socket.
        (A 繞線 takes anything: what it feeds is checked at its own links.)"""
        node = self.nodes.get(nid)
        if node is None or (nid, socket) in seen:
            return []
        if node["type"] == G.GROUP:
            i = next((i for i in node.get("inputs") or [] if i["name"] == socket), None)
            return [s for m, sk in (i or {}).get("to") or [] for s in self.sinks(m, sk, seen + ((nid, socket),))]
        if node["type"] == G.REROUTE:
            return []
        ins = NT.of(node).inputs(node, self.graph, nid)
        sock = next((s for s in ins if s.name == socket), None)
        if sock is None and socket.startswith(G.PARAM):            # (the older spelling of a number input that stands for a parameter)
            alias = G.canonical(self.graph, nid, socket)
            sock = next((s for s in ins if s.name == alias), None) if alias != socket else None
        return [(nid, sock)] if sock is not None else []

    # -- one value or a value for every pixel (Blender's field inference) ---------------------------------------------------------
    def _needs(self, key):
        """What decides whether output key = (node, output) is one value: True / False, or the outputs it depends on (all of them
        single: single)."""
        nid, out = key
        node = self.nodes.get(nid)
        if node is None:
            return False
        t = node["type"]
        if t == G.REROUTE:
            up = self.feed.get((nid, "src"))
            return [up] if up else True
        if t == G.GROUP:
            o = next((o for o in node.get("outputs") or [] if o["name"] == out), None)
            return [(o["from"], o.get("out") or "")] if o else False
        if G.gives_params(node, out) or t in G.WORDS or t in (G.SOUND_SOURCE, G.SOUND_LEVEL, G.LFO) or G.number_output(node, out) \
                or t == G.INPUT and G.is_words_graph(self.graph):
            return True
        up = self._zone_up(nid, out, node)
        if up is not False:                                        # (上一次的輸出 is what the zone's own nodes make of it: it decides nothing itself)
            return [up] if up and out != "prev" else True
        if t == G.FILTER and _value_node(node):
            return self.into.get(nid) or True
        return False

    def single(self, nid, out):
        """Whether what leaves node nid at `out` is one value (worked out without a picture): a constant, a parameter of the effect,
        a number node - and any value node all of whose linked inputs are single. (No recursion: a chain of nodes can be long.)"""
        memo = self.memo
        first = (nid, out)
        if first in memo:
            return memo[first]
        stack, opened = [first], set()
        while stack:
            k = stack[-1]
            if k in memo:
                stack.pop()
                continue
            needs = self._needs(k)
            if needs is True or needs is False:
                memo[k] = needs
                stack.pop()
                continue
            todo = [d for d in needs if d not in memo and d not in opened]
            if k in opened or not todo:                            # (what a loop leaves unanswered is no single value)
                memo[k] = all(memo.get(d, False) for d in needs)
                stack.pop()
            else:
                opened.add(k)
                stack.extend(todo)
        return memo[first]


def _value_node(node):
    """Whether filter node `node` works a value out of values (values.FILTERS and the constants): its result is one value when what
    is linked into it is."""
    from . import values
    ref = node.get("ref", "")
    return ref.startswith(values.NODES) and (ref[len(values.NODES):] in values.FILTERS or ref in (Z.RANDOM, Z.INDEX))


def reader(graph):
    """What reads graph for the editor: .single(node, output) says whether an output gives one value (a circle) or a value for
    every pixel (a diamond), kept as it is asked."""
    return _Reader(graph)


def output_shape(graph, nid, out=""):
    """"single" or "field": what output `out` of node nid gives in this graph, by what is linked into it."""
    return NT.SINGLE if _Reader(graph).single(nid, out or "") else NT.FIELD


# -- one link ----------------------------------------------------------------------------------------------------------------
def mismatch(src, dst, single=True):
    """The reason a value from output socket src cannot go into input socket dst, None when it can. single: whether the value is
    one value (worked out without a picture)."""
    a, b = src.kind, dst.kind
    if NT.ANY in (a, b):
        return None
    words = lambda: tr("{a}不能接到{b}").format(a=kind_name(src.kind), b=kind_name(b))
    if b == K.OUTLINE:                                             # (outlines: from what has an outline)
        if dst.pictures and (a == K.IMAGE or a in PICTURE_LIKE and not single):
            return None
        return None if a == K.OUTLINE or src.outline else tr("矢量節點只能接形狀、文字、圖片、影片、複合片段、軌道或別的矢量節點")
    if a == K.OUTLINE:                                             # (a path node's outlines drawn: a picture where pictures are read)
        a = K.IMAGE
    if a == K.IMAGE and single:                                    # (a value node with no kind of its own - 混合, 切換 - given values: a number)
        a = K.FLOAT
    if b == K.SOUND and a != K.SOUND:
        return tr("聲音線只能從「聲音來源」接到分析節點的「聲音」（可以經過繞線點）")
    if a in K.OWN_KINDS or b in K.OWN_KINDS:
        if a == b:
            return None
        if b == K.IMAGE:                                           # (into a picture socket: what a filter draws as a picture)
            return None if a in PICTURE_LIKE else words()
        if a == K.IMAGE:                                           # (a picture into a value: read where a filter reads pictures)
            return None if b in PICTURE_LIKE else words()
        return words()
    if not K.can_convert(a, b):
        return words()
    return None


# -- the whole graph -----------------------------------------------------------------------------------------------------------
MAKE_LIST = "builtin:nodes/list_make"


def _mixed_items(rd, graph, nid, node):
    """The links into 組成列表 nid that bring something the list cannot hold: not of the kind its first item is, and with no
    conversion to it."""
    from .. import fx
    d = fx.for_node(node)
    first, out = None, []
    for sock in ["src"] + [n for n, _l in d.inputs]:
        up = rd.feed.get((nid, sock))
        if up is None:
            continue
        kind, outline = rd.flow(*up)
        if kind == K.LIST:
            kind, outline = rd.items_at(up)
        if kind is None:
            continue
        if first is None:
            first = (kind, outline)
            continue
        why = mismatch(NT.Socket("", "", kind, NT.FIELD, outline=outline), NT.Socket("", "", first[0], NT.FIELD), kind not in K.REF_KINDS)
        if why:
            l = {"from": up[0], "out": up[1], "to": nid, "socket": sock}
            out.append(Problem(tr("{a}不能放進{b}的列表").format(a=kind_name(kind), b=kind_name(first[0])), link=link_key(l)))
    return out


def _cycle_links(graph):
    """The links that are part of a loop of links (both ends in one strongly connected set of nodes: Tarjan's, without recursion)."""
    nxt = {}
    for l in graph["links"]:
        nxt.setdefault(l["from"], []).append(l["to"])
    index, low, comp, stack, on = {}, {}, {}, [], set()
    count = 0
    for root in list(nxt):
        if root in index:
            continue
        work = [(root, iter(nxt.get(root, ())))]
        index[root] = low[root] = count
        count += 1
        stack.append(root)
        on.add(root)
        while work:
            n, it = work[-1]
            for m in it:
                if m not in index:
                    index[m] = low[m] = count
                    count += 1
                    stack.append(m)
                    on.add(m)
                    work.append((m, iter(nxt.get(m, ()))))
                    break
                if m in on:
                    low[n] = min(low[n], index[m])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[n])
                if low[n] == index[n]:
                    group = []
                    while True:
                        m = stack.pop()
                        on.discard(m)
                        group.append(m)
                        if m == n:
                            break
                    if len(group) > 1 or n in nxt.get(n, ()):
                        for m in group:
                            comp[m] = n
    return [l for l in graph["links"] if l["from"] in comp and comp.get(l["to"]) == comp[l["from"]]] if comp else []


def _switch_alts(rd, snid, seen=()):
    """[(node, Socket)] of what a switch whose inputs are of different kinds may hand on: each input's own (through switches)."""
    node = rd.nodes.get(snid)
    if node is None or not G.is_switch(node) or snid in seen:
        return []
    got = []
    for s, _l in G.sockets(node):
        up = rd.feed.get((snid, s)) if not s.startswith(G.PARAM) else None
        src = rd.source(*up) if up else None
        if src is None:
            continue
        if src[1].kind == NT.ANY and G.is_switch(rd.nodes.get(src[0]) or {}):
            got += _switch_alts(rd, src[0], seen + (snid,))
        else:
            got.append(src)
    return got


def _into_why(rd, src, single, held, to, socket, snid=None):
    """Why what output Socket src gives (single: one value; held: (kind, outline) of a list's items) cannot go into `socket` of
    node `to`; None when it can. snid: the node src is of - a switch with inputs of different kinds (each keeps its own, the
    user's choice 2026-12-16) is wrong where one of them would be."""
    if snid is not None and src.kind == NT.ANY:
        for anid, alt in _switch_alts(rd, snid):
            why = _into_why(rd, alt, single, rd.items(anid, alt.name) if alt.kind == K.LIST else None, to, socket)
            if why:
                return why
    for _dnid, dst in rd.sinks(to, socket):
        if held is not None and held[0] != K.FLOAT and dst.kind not in (K.LIST, NT.ANY):
            # (a list of things where one thing is taken: its first item - checked as that item)
            if mismatch(NT.Socket(src.name, src.label, held[0], NT.FIELD, outline=held[1]), dst, held[0] not in K.REF_KINDS):
                return tr("{a}的列表不能接到{b}").format(a=kind_name(held[0]), b=kind_name(dst.kind))
            continue
        why = mismatch(src, dst, single)
        if why:
            return why
    return None


def _reach(graph, start, forward):
    """The nodes start leads to along the links (forward) or that lead to it, start among them."""
    nxt = {}
    for l in graph["links"]:
        a, b = (l["from"], l["to"]) if forward else (l["to"], l["from"])
        nxt.setdefault(a, []).append(b)
    seen, todo = {start}, [start]
    while todo:
        for m in nxt.get(todo.pop(), ()):
            if m not in seen:
                seen.add(m)
                todo.append(m)
    return seen


def _without(graph, lifted):
    """graph with the link into (node, socket) lifted taken out (a link picked up and being dragged)."""
    if not lifted:
        return graph
    to, socket = lifted
    names = G.spellings(graph, to, socket)
    return dict(graph, links=[l for l in graph["links"] if not (l["to"] == to and l["socket"] in names)])


def fits_into(graph, src, out="", lifted=None):
    """For a link being dragged from output `out` of node src (lifted: the (node, socket) it was picked up from): fits(node,
    socket) - whether letting it go on that input would make a good link (not a red one: the kinds go together, no loop)."""
    graph = _without(graph, lifted)
    rd = _Reader(graph)
    got = rd.source(src, out or "")
    up = _reach(graph, src, False)
    if got is None:
        return lambda to, socket: to not in up
    snid, s = got
    single = rd.single(src, out or "")
    held = rd.items(snid, s.name) if s.kind == K.LIST else None
    memo = {}

    def fits(to, socket):
        if to in up:
            return False
        key = (to, socket)
        if key not in memo:
            memo[key] = _into_why(rd, s, single, held, to, socket, snid) is None
        return memo[key]
    return fits


def fits_from(graph, to, socket):
    """For a link being dragged out of input `socket` of node `to` (to be let go on an output): fits(node, output) - whether that
    output would make a good link into it."""
    graph = _without(graph, (to, socket))
    rd = _Reader(graph)
    down = _reach(graph, to, True)
    memo = {}

    def fits(src, out):
        if src in down:
            return False
        key = (src, out or "")
        if key not in memo:
            got = rd.source(src, out or "")
            if got is None:
                memo[key] = True
            else:
                snid, s = got
                held = rd.items(snid, s.name) if s.kind == K.LIST else None
                memo[key] = _into_why(rd, s, rd.single(src, out or ""), held, to, socket, snid) is None
        return memo[key]
    return fits


def problems(graph, sources=None):
    """Every Problem of graph (as stored: with its groups). sources: the effect's e["sources"]."""
    nodes = graph.get("nodes") or {}
    out = []
    outs = [i for i, n in nodes.items() if n["type"] == G.OUTPUT]
    if len(outs) != 1:
        return [Problem(tr("節點圖要有一個輸出節點"))]
    loop = _cycle_links(graph)
    for l in loop:
        out.append(Problem(tr("節點連成了迴圈"), link=link_key(l)))
    for nid in sorted({n for l in loop for n in (l["from"], l["to"])}):
        out.append(Problem(tr("節點連成了迴圈"), node=nid))
    rd = _Reader(graph)
    for l in graph["links"]:
        if l["from"] not in nodes or l["to"] not in nodes:
            continue
        got = rd.source(l["from"], l.get("out") or "")
        if got is None:
            continue
        snid, src = got
        single = rd.single(l["from"], l.get("out") or "")
        held = rd.items(snid, src.name) if src.kind == K.LIST else None
        why = _into_why(rd, src, single, held, l["to"], l["socket"], snid)
        if why:
            out.append(Problem(why, link=link_key(l)))
    for nid, n in nodes.items():                                   # (組成列表: every item of the kind the first one is)
        if n["type"] == G.FILTER and n.get("ref") == MAKE_LIST:
            out += _mixed_items(rd, graph, nid, n)
    for nid, n in nodes.items():                                   # (a zone's two ends go together)
        if Z.zone_role(n) and Z.partner(graph, nid) is None:
            out.append(Problem(tr("迴圈區域的起點和終點要成對"), node=nid))
        if n["type"] == G.FILTER:
            from .. import fx
            d = fx.for_node(n)
            if d.error:
                out.append(Problem(tr("{name}：{error}").format(name=d.name, error=d.error), node=nid))
    return out


def bad_links(graph, sources=None):
    """{(from, output, to, socket): message} of the links of graph that are wrong, {node id: message} of its nodes that are."""
    links, nodes = {}, {}
    for p in errors(graph, sources):
        if p.link is not None:
            links.setdefault(p.link, p.message)
        elif p.node is not None:
            nodes.setdefault(p.node, p.message)
    return links, nodes


_kept = {}


def _signature(graph, sources):
    nodes, links = graph.get("nodes") or {}, graph.get("links") or []
    return (len(nodes), len(links), hash(tuple((l["from"], l.get("out"), l["to"], l["socket"]) for l in links)),
            hash(tuple((i, n.get("type"), n.get("ref"), n.get("kind"), n.get("op"), n.get("pair"), n.get("vfx")) for i, n in nodes.items())),
            hash(tuple((x["name"], x["type"]) for x in graph.get("exposed") or ())),
            hash(tuple((i, (s or {}).get("image"), (s or {}).get("video")) for i, s in (sources or {}).items())) if sources else 0)


_PLACE = ("x", "y")                       # (of a node: where it sits in the editor says nothing about what is wrong)


def _content(graph, sources):
    """Everything of a graph that problems() can depend on, as one string: two graphs with the same one have the same problems."""
    import json
    nodes = {i: {k: v for k, v in n.items() if k not in _PLACE} for i, n in (graph.get("nodes") or {}).items()}
    rest = {k: v for k, v in graph.items() if k != "nodes"}
    kinds = {i: [(s or {}).get(k) for k in ("kind", "image", "video")] for i, s in (sources or {}).items()}
    return json.dumps([nodes, rest, kinds], sort_keys=True, ensure_ascii=False, default=repr)


def errors(graph, sources=None):
    """problems(...) kept while the graph stays the same (asked at every frame drawn): for this very dict by a quick look at its nodes
    and links, and for any other dict by all it holds - every tick of a drag draws a fresh copy of the project, and a graph of 80
    nodes was checked again (7 ms) at each."""
    sig = _signature(graph, sources)
    hit = _kept.get(id(graph))
    if hit is not None and hit[0] == sig:
        return hit[1]
    if len(_kept) > 512:
        _kept.clear()
    whole = _content(graph, sources)
    got = _kept.get(whole)
    if got is None:
        got = _kept[whole] = problems(graph, sources)
    _kept[id(graph)] = (sig, got)
    return got


def why(graph, src, dst, socket, out="", sources=None):
    """The reason the link from output `out` of node src into `socket` of node dst is wrong; None when it is fine (or not there)."""
    return bad_links(graph, sources)[0].get((src, out or "", dst, G.canonical(graph, dst, socket)))
