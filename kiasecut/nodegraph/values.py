"""The one evaluator of values: what a node gives on the CPU - a number, a vector, a colour, a string, a font, a sound - as
(kind, value), for both kinds of graph (design/node-rewrite.md). A picture is not worked out here: `out` says None for an
output only the picture graph can give ("a field").

    v = Values(host, e, graph, t, disp, fps)
    v.out(nid, output)            -> (kind, value) | None
    v.input(nid, socket)          -> the socket's own kind of value: what is linked in, converted by the table (kinds.py); with
                                     nothing linked (or a picture), the parameter's own value
    v.param(nid, name, default)   -> the same for parameter `name`, as stored when it is the node's own (it may be keyframed)

An effect parameter (a row of a 參數輸入 or of the 輸入) is an output like any other, a 繞線 hands on what it is given.
host: the renderer, for what only it knows - the outlines of a path node (vector_layers), the round of a zone (loop_index, loop_at)."""
import math

from .. import curves, fx, lfo
from . import graph as G
from . import kinds as K
from . import nodetypes as NT
from . import zones as Z

NODES = "builtin:nodes/"
_UNSET = object()
_MAY_BE_VALUES = (G.PARAMS, G.INPUT, G.REROUTE, G.STRING, G.FONT, G.SOUND_SOURCE)    # the nodes a link may come from that hands on an effect parameter, words or a sound


class NotHere(Exception):
    """Something linked into a node cannot be worked out on the CPU (a picture's brightness, a 電平…): neither can the node's value."""


class Problem:
    """A link whose kinds the table has no row for (found while a value was asked through it)."""

    def __init__(self, src, out, dst, socket, message):
        self.src, self.out, self.dst, self.socket, self.message = src, out, dst, socket, message


class _Env(K.Env):
    def __init__(self, items=(), values=None, source=None):
        self.items, self.values, self.source = items, values, source

    def sound_level(self, value):
        return self.values.sound_level(value, self.source) if self.values is not None else 0.0

    def sound_name(self, value):
        return self.values.sound_name(value, self.source) if self.values is not None else str(value or "")


def remap(x, from_min, from_max, to_min, to_max, steps, mode, clamp_on):
    """filters/nodes/map_range.glsl's remap()."""
    span = from_max - from_min
    k = (x - from_min) / span if span else 0.0
    if clamp_on:
        k = min(max(k, 0.0), 1.0)
    if mode == "階梯":
        k = math.floor(k * (steps + 1.0)) / max(steps, 1e-6)
    elif mode in ("平滑", "更平滑"):
        k = min(max(k, 0.0), 1.0)
        k = k * k * (3.0 - 2.0 * k) if mode == "平滑" else k * k * k * (k * (k * 6.0 - 15.0) + 10.0)
    r = to_min + k * (to_max - to_min)
    return min(max(r, min(to_min, to_max)), max(to_min, to_max)) if clamp_on else r


EMPTY = ("\0empty", "")                    # (Values.picked: the list has no item there)


class Values:
    def __init__(self, host, e, graph, t, disp=(1920, 1080), fps=30.0, binds=None, sound=None, start=None, world=None, length=None):
        self.host, self.e, self.graph, self.t, self.disp, self.fps = host, e, graph, t, disp, fps
        self._world = world                  # (world(what, arg) -> (width, height) of what the project says: the evaluator of pictures has no host to ask, see world())
        self.params = e["params"]
        self._binds = binds                  # ({(member, socket): "@group/input"}: the group inputs that hold a value of their own)
        self._sound = sound                  # (sound(value) -> its level now, when there is no host to ask: the evaluator of pictures)
        self._start = start                  # (where the clip begins on its level, us; None: the host's - the renderer drawing it)
        self._length = length                # (how long the clip is, us, for 場景時間's 片段進度; None: the host's - the renderer drawing it)
        self._feed = None
        self._socks = {}                     # ({node id: {socket name: Socket}})
        memo = getattr(host, "vmemo", None)   # (while the renderer works out outlines: every node of every round asks, so what is read
        if memo is not None:                  # off the graph is kept)
            key = ("values", id(e), id(graph))
            kept = memo.get(key)
            if kept is None:
                kept = memo[key] = (e, graph, self._links(), self.group_binds(), {})
            self._feed, self._binds, self._socks = kept[2], kept[3], kept[4]
        self.problems = []                   # (the links found to carry nothing: no row in the table)
        self._memo = {} if host is None else None     # (the evaluator of pictures asks once per frame: what a node gives is kept. The renderer's
                                                      # own asks are not: the round of a zone changes between them)
        self._busy = set()                   # (the outputs being worked out: a loop of links gives None, it does not recurse for ever)
        self._reader = None                  # (validate.reader(graph), made when a list is put together: what each link really carries)

    # -- the graph -----------------------------------------------------------------------------------------------------------
    def node(self, nid):
        return self.graph["nodes"].get(nid) or self.e["graph"]["nodes"].get(nid)

    def _links(self):
        return {(l["to"], l["socket"]): (l["from"], l.get("out") or "") for l in self.graph["links"]}

    def feed(self, nid, socket):
        """The link into `socket` of node nid: (from, output) or None."""
        if self._feed is None:
            self._feed = self._links()
        got = self._feed.get((nid, socket))
        if got is not None and got[1] == "prev" and not Z.cpu_prev(got[0])[0] and self._is_zone_in(got[0]):
            return None                      # (a 迴圈區域's 上一次的輸出 in its first round: nothing is linked in, the socket holds its own value)
        return got

    def _is_zone_in(self, nid):
        node = self.node(nid)
        return node is not None and node.get("type") == G.FILTER and node.get("ref") == Z.LOOP_IN

    def link_into(self, nid, sock):
        """The link that feeds socket `sock` (a nodetypes.Socket) of node nid: at its own name, or - a number input that stands for
        a parameter (數學's A) - at the parameter's (an older graph spells it so)."""
        got = self.feed(nid, sock.name)
        if got is None and sock.param is not None and not sock.name.startswith(G.PARAM):
            got = self.feed(nid, G.PARAM + sock.param.name)
        return got

    def group_binds(self):
        if self._binds is None:
            self._binds = G.group_binds(self.e["graph"], self.params) if any(
                n.get("type") == G.GROUP for n in self.e["graph"]["nodes"].values()) else {}
        return self._binds

    def exposed(self, name):
        return next((x for x in G.exposed(self.e["graph"]) if x["name"] == name), None)

    def level_seconds(self):
        """The time on the timeline the clip is on (its level), in seconds: where the clip begins plus the clip's own time."""
        start = self._start if self._start is not None else getattr(self.host, "level_start", 0)
        return (float(start or 0) + self.t) / G.US

    def names(self):
        """{"project", "clip", "track"}: the names a 名稱 node gives (the renderer knows them; "" without one)."""
        ask = getattr(self.host, "node_names", None)
        return ask(self.e) if ask else {"project": "", "clip": "", "track": ""}

    def world(self, what, arg=""):
        """(width, height) in px of something the project says (render.Renderer.world_size: a canvas, a source node's picture, the clip's own
        media); None where it is not known - a thumbnail, a graph with no clip."""
        if self._world is not None:
            return self._world(what, arg)
        ask = getattr(self.host, "world_size", None)
        return ask(self.e, what, arg, self.t) if ask else None

    def rack(self):
        """{parameter name: (kind, value)} of the global parameter rack (rack.py) now - what a 全局參數 node gives; the renderer
        works them out for the frame (its `names`); {} where nothing does (a thumbnail)."""
        names = getattr(self.host, "names", None)
        return getattr(names, "typed", None) or {}

    # -- sounds (what a conversion asks) ---------------------------------------------------------------------------------------
    def sound_level(self, value, source=None):
        if self._sound is not None:
            return float(self._sound(value))
        heard = getattr(self.host, "sound_now", None)
        return float(heard(self.e, value, self.t)) if heard else 0.0

    def sound_name(self, value, source=None):
        name = getattr(self.host, "sound_label", None)
        return str(name(self.e, value)) if name else str(value or "")

    # -- asking ----------------------------------------------------------------------------------------------------------------
    def out(self, nid, out=""):
        """(kind, value) of output `out` of node nid, None when it is not known here. (An item of a list of pictures or outlines
        is the output that gives it - kinds.Ref: what that output gives is asked.)"""
        got = self.raw(nid, out)
        hops = 0
        while got is not None and type(got[1]) is K.Ref and hops < 64:
            got = self.raw(*got[1])
            hops += 1
        return got

    def picked(self, link):
        """Where the picture or the outlines that link (node, output) hands on really come from, when it hands on an item of a
        list of them (取第幾項) or such a list itself (its first item): the (node, output) to read instead; EMPTY when the list
        has no such item; None when the link hands on no such thing (it is read as it is)."""
        seen, followed = set(), False
        while True:
            got = self.raw(*link)
            v = got[1] if got is not None else None
            if type(v) is K.Ref:
                nxt = v
            elif isinstance(v, K.Items) and v.kind in K.REF_KINDS:
                if not v:
                    return EMPTY
                nxt = v[0]
            else:
                return tuple(link) if followed else None
            if nxt in seen:
                return EMPTY
            seen.add(nxt)
            link, followed = tuple(nxt), True

    def flow(self, link):
        """What really comes along link (node, output), for a list being made of it: K.LIST (a list: its items), K.OUTLINE,
        K.IMAGE (a picture, or a value worked out for every pixel), else the kind of the one value; None: nothing comes."""
        if self._reader is None:
            from . import validate
            self._reader = validate.reader(self.graph)
        return self._reader.flow(*link)[0]

    def raw(self, nid, out=""):
        walked = set()
        while True:                                                # (a bend in a link hands on what goes in: followed without
            node = self.node(nid)                                  # recursion, a chain of them can be long)
            if node is None or node.get("type") != G.REROUTE:
                break
            back = self.feed(nid, "src")
            if back is None or nid in walked:
                return None
            walked.add(nid)
            nid, out = back
        key = (nid, out)
        if self._memo is not None and key in self._memo:
            return self._memo[key]
        if key in self._busy:
            return None
        self._busy.add(key)
        try:
            got = self._out(nid, out or "")
        except NotHere:
            got = None
        except RecursionError:                                     # (a chain of value nodes too long to follow here: as a picture's
            got = None                                             # number, it is read where the pictures are worked out)
        finally:
            self._busy.discard(key)
        if self._memo is not None:
            self._memo[key] = got
        return got

    def items_of(self, nid, out=""):
        """The options of the menu output `out` of node nid gives (a 選單 constant's, a menu parameter's)."""
        node = self.node(nid)
        if node is None:
            return ()
        if G.gives_params(node, out):
            x = self.exposed(out)
            return list((x or {}).get("items") or ())
        if node.get("type") == G.REROUTE:
            back = self.feed(nid, "src")
            return self.items_of(*back) if back else ()
        if G.is_menu_constant(node):
            return G.menu_items(self.graph, nid) or list(fx.for_node(node).params[0].items)
        return ()

    def converted(self, got, src, kind, target=None, to=None):
        """Value `got` ((kind, value), from output src = (node, output)) as `kind`; None when the table has no row (the link is noted)."""
        if got is None:
            return None
        have, value = got
        if have == kind and kind != K.MENU:
            return value
        if have == K.LIST and kind != K.LIST and isinstance(value, K.Items) and value.kind in K.REF_KINDS:
            return self.converted(self.out(*value[0]), tuple(value[0]), kind, target, to) if value else None      # (a list of pictures where one value is taken: its first, if that is a value)
        try:
            return K.convert(value, have, kind, target, _Env(self.items_of(*src) if have == K.MENU else (), self, src))
        except K.NoConversion:
            if to is not None:
                self.problems.append(Problem(src[0], src[1], to[0], to[1], (have, kind)))
            return None

    def number(self, nid, out=""):
        """The number node nid gives, None when it cannot be worked out here."""
        got = self.out(nid, out)
        if got is None:
            return None
        r = self.converted(got, (nid, out), K.FLOAT)
        if r is None:
            return None
        r = float(r)
        return r if math.isfinite(r) else 0.0

    def vector(self, nid, out=""):
        """The vector [x, y, z] node nid gives (a number: the same on all three), None when it cannot be worked out here."""
        got = self.out(nid, out)
        r = self.converted(got, (nid, out), K.VEC3) if got is not None else None
        return None if r is None else [float(x) for x in r]

    def own(self, nid, p, default=_UNSET):
        """Parameter p of node nid as it is stored: the value of the group input that feeds it, else the node's own (maybe keyframed);
        default: what it is when nothing is stored (the parameter's own default otherwise)."""
        default = p.default if default is _UNSET or default is None else default
        name = self.group_binds().get((nid, G.PARAM + p.name))
        if name is not None:
            return self.params.get(G.expose_key(name), default)
        return self.params.get(G.param_key(nid, p.name), default)

    def linked(self, nid, sock, clamp=False, strict=False):
        """What is linked into socket `sock` of node nid, as the socket's kind; None when nothing is, or it is not known here
        (strict: NotHere then - a value node fed by a picture gives a picture, it does not fall back on its own field)."""
        link = self.link_into(nid, sock)
        if link is None:
            return None
        got = self.out(*link)
        if got is None:
            if strict:
                raise NotHere
            return None
        p = sock.param
        v = self.converted(got, link, sock.kind, p, (nid, sock.name))
        if v is None:
            return None
        if clamp and p is not None and p.type in ("int", "float") and sock.kind in K.NUMBERS and not isinstance(v, bool):
            v = min(max(v, p.lo), p.hi)          # (kept inside the parameter's own range: a 面積 into 陣列's 份數 asks for millions)
        return v

    def from_parameter(self, link):
        """Whether link (node, output) hands on a value only the CPU works out: a parameter of the effect (a row of a 參數輸入 / the
        輸入) or what a value node made in Python gives (valuenodes.py), straight or through 繞線."""
        seen = set()
        while link is not None and link not in seen:
            seen.add(link)
            node = self.node(link[0])
            if node is None:
                return False
            if G.gives_params(node, link[1]) or G.is_cpu_only(node):
                return True
            if node.get("type") != G.REROUTE:
                return False
            link = self.feed(link[0], "src")
        return False

    def alias_of(self, nid, name):
        """The number input that stands for parameter `name` of node nid (數學's A, "src", for value_a); None: it has none."""
        node = self.node(nid)
        d = NT.of(node).definition(node) if node is not None else None
        if not getattr(d, "input_param", None):
            return None
        return getattr(d, "param_input", {}).get(name)

    def never_a_picture(self, link):
        """Whether link (node, output) carries what no picture can stand for - words, a font, a sound: a 字串 / 字體 / 聲音來源 node's,
        straight or through 繞線. Its value goes to a filter as one value (a string read as a number...)."""
        seen = set()
        while link is not None and link not in seen:
            seen.add(link)
            node = self.node(link[0])
            if node is None:
                return False
            if node.get("type") in G.WORDS or node.get("type") == G.SOUND_SOURCE:
                return True
            if node.get("type") != G.REROUTE:
                return False
            link = self.feed(link[0], "src")
        return False

    def value_fed(self):
        """The ids of the nodes something other than a picture may feed: a link from a 參數輸入 / 輸入 / 繞線 / 字串 / 字體 / 聲音來源
        goes into them, or a group input that holds a value does. Every other node's parameters are its own as stored (asked for
        every node at every frame: one pass over the links)."""
        nodes = self.graph["nodes"]
        fed = {l["to"] for l in self.graph["links"]
               if (nodes.get(l["from"]) or {}).get("type") in _MAY_BE_VALUES or G.is_cpu_only(nodes.get(l["from"]) or {})}
        fed.update(n for n, _s in self.group_binds())
        return fed

    def stored(self, nid, p, d=None):
        """What the picture graph gives a filter as parameter p of node nid when no picture is read for it: the effect parameter
        linked into it (as the parameter's kind), or the words / font / sound linked into it; else the value of the group input that
        feeds it, else its own as stored (None: nothing is). d: the node's definition, when the caller has it.
        (Asked for every parameter of every node at every frame: nothing is built unless a link of that sort is there.)"""
        feed = self._feed
        if feed is None:
            feed = self._feed = self._links()
        name = p.name
        link = feed.get((nid, G.PARAM + name))
        if link is None:
            if d is None:
                alias = self.alias_of(nid, name)
            elif d.input_param:                                    # (the number input that stands for it: 數學's A, "src", for value_a)
                alias = d.param_input.get(name)
            else:
                alias = None
            if alias:
                link = feed.get((nid, alias))
        if link is not None:
            src = self.graph["nodes"].get(link[0])
            if src is not None and (src.get("type") in _MAY_BE_VALUES or G.is_cpu_only(src)) and (self.from_parameter(link) or self.never_a_picture(link)):
                sock = self.sockets(nid).get(G.PARAM + name)
                if sock is not None:
                    v = self.converted(self.out(*link), link, sock.kind, sock.param, (nid, sock.name))
                    if v is not None:
                        return v
        bound = self._binds
        if bound is None:
            bound = self.group_binds()
        if bound:
            held = bound.get((nid, G.PARAM + name))
            if held is not None:
                return self.params.get(G.expose_key(held))
        return self.params.get(G.param_key(nid, name))

    def constant_for(self, link):
        """(constant filter, {its parameter: value}) that draws the effect parameter link (node, output) hands on as a picture - a
        colour, a number (a tick, a whole number, a menu's place) or a vector, as the 顏色 / 數值 / 向量 nodes do - for an effect
        parameter linked into a picture input. None when the link hands on none, or one no picture stands for (words, a font, a sound)."""
        if not self.from_parameter(link):
            return None
        got = self.out(*link)
        if got is None:
            return None
        kind = got[0]
        if kind == K.COLOR:
            return G.CONSTANTS["color"], {"color": [float(x) for x in (list(got[1]) + [1.0])[:4]]}
        if kind in (K.VEC2, K.VEC3):
            return G.CONSTANTS["vector"], {"vector": self.converted(got, link, K.VEC3)}
        if kind in (K.FLOAT, K.INT, K.BOOL, K.MENU):
            return G.CONSTANTS["float"], {"value": float(self.converted(got, link, K.FLOAT))}
        return None

    def socket_of(self, nid, name):
        """The input socket that stands for parameter `name` of node nid: "param:<name>" (None: the node has no such parameter)."""
        return self.sockets(nid).get(G.PARAM + name)

    def sockets(self, nid):
        """{name: Socket} of node nid's inputs."""
        got = self._socks.get(nid)
        if got is None:
            node = self.node(nid)
            got = self._socks[nid] = {s.name: s for s in NT.of(node).inputs(node, self.graph, nid)} if node is not None else {}
        return got

    def param(self, nid, name, default=None, strict=False):
        """Parameter `name` of node nid: what is linked into its socket, as the parameter's kind; else what it is set to (as stored:
        a keyframed one is read by the caller). strict: see linked."""
        sock = self.socket_of(nid, name)
        if sock is None:
            return self.params.get(G.param_key(nid, name), default)
        node = self.node(nid)
        if G.is_vecop(node) and sock.kind == K.INT:                # (a path node's whole number takes the number as it comes: the
            sock = NT.Socket(sock.name, sock.label, K.FLOAT, sock.shape, sock.param)     # node itself rounds it, or counts with the fraction)
        v = self.linked(nid, sock, clamp=G.is_vecop(node), strict=strict)
        if v is None and sock.param is not None:                   # (the number input that stands for it: 數學's A is "src")
            alias = self.alias_of(nid, name)
            link = self.feed(nid, alias) if alias else None
            if link is not None:
                got = self.out(*link)
                if got is None and strict:
                    raise NotHere
                v = self.converted(got, link, sock.kind, sock.param, (nid, alias))
        if v is not None:
            return v
        if sock.param is None:
            return self.params.get(G.param_key(nid, name), default)
        return self.own(nid, sock.param, default)

    def at(self, nid, name, default=None, strict=False):
        """param(...) read at the clip's time (a keyframed value: what it is now)."""
        return curves.value(self.param(nid, name, default, strict), self.t)

    def input(self, nid, socket):
        """What socket `socket` of node nid holds now, as its own kind (see the module's words)."""
        node = self.node(nid)
        sock = self.sockets(nid).get(socket)
        if sock is None:
            return None
        v = self.linked(nid, sock, clamp=G.is_vecop(node))
        if v is None and sock.param is not None:
            v = curves.value(self.own(nid, sock.param), self.t)
        return v

    def getter(self, nid):
        """get(name, default) for the *_of functions of graph.py: parameter `name` of node nid (param)."""
        return lambda name, default=None: self.param(nid, name, default)

    def placed(self, src, nid):
        """Source dict src with the place fields (位置, 大小, 旋轉…) something is linked into, or the evaluator of pictures has read
        from a picture (it puts the value in the effect's params while it runs), taken from there."""
        out = dict(src)
        binds = self.group_binds()
        for name, *_ in G.PLACE:
            sock = self.socket_of(nid, name)
            v = self.linked(nid, sock) if sock is not None else None
            if v is not None:
                out[name] = v
            elif (nid, G.PARAM + name) in binds:
                out[name] = curves.value(self.params.get(G.expose_key(binds[(nid, G.PARAM + name)]), src.get(name)), self.t)
            elif G.param_key(nid, name) in self.params:
                out[name] = curves.value(self.params[G.param_key(nid, name)], self.t)
        return out

    def words(self, nid, socket):
        """The words (文字) or the font (字體) linked into text node nid, as a string; None when nothing is linked. A number is written
        out; one that cannot be worked out here gives no words."""
        link = self.feed(nid, socket)
        if link is None:
            return None
        kind = K.FONT if socket == G.FONT_SOCKET else K.STRING
        got = self.out(*link)
        v = self.converted(got, link, kind, None, (nid, socket)) if got is not None else None
        return "" if v is None else str(v)

    # -- a filter node's settings ----------------------------------------------------------------------------------------------
    def filter_values(self, nid, d, strict=False):
        """{parameter: value} filter node nid (filter d) has now: what is linked into a parameter (or into the input that stands for
        one) worked out here, else what it is set to; a menu's value is the name of its choice (as fx.named gives it). strict: NotHere
        when something linked in is not known here."""
        socks = self.sockets(nid)
        sock_of = getattr(d, "param_input", None) or {name: sock for sock, name in d.input_param.items()}
        out = {}
        for q in d.params:
            sock = socks.get(G.PARAM + q.name)
            v = None
            if sock is not None:
                link = self.feed(nid, sock.name) or (self.feed(nid, sock_of[q.name]) if q.name in sock_of else None)
                if link is not None:
                    got = self.out(*link)
                    if got is None and strict:
                        raise NotHere
                    v = self.converted(got, link, sock.kind, sock.param, (nid, sock.name))
            if v is None:
                v = curves.value(self.own(nid, sock.param if sock is not None and sock.param is not None else q), self.t)
            out[q.name] = v
        return fx.named(d, out)

    def switch_pick(self, nid, node, strict=False):
        """The input a 切換 / 索引切換 / 選單切換 node passes on now (its @use that holds), None for none (an index past its inputs); a
        muted one passes on its first."""
        if node.get("mute"):
            return "src"
        d = fx.for_node(node)
        vals = self.filter_values(nid, d, strict)
        return next((sock for sock, conds in d.input_use.items() if fx._holds(conds, vals)), None)

    # -- every node's value ------------------------------------------------------------------------------------------------------
    def _zoned(self):
        return {**Z.active_rounds(), **getattr(self.host, "loop_at", {}), **Z.cpu_rounds()}     # (the picture zones the copy being drawn is in, the path zones, the zones of values)

    def _zone(self, zout):
        """What a 迴圈區域's output gives when what goes round in it is a value (a number, words, a list...): the nodes between
        worked out again every round, each round reading the one before at the input's 上一次的輸出. (Pictures are unrolled by
        the evaluator of pictures, outlines run by the renderer: neither comes here.)"""
        zin = Z.partner(self.graph, zout)
        if zin is None:
            back = self.feed(zout, "src")
            return self.out(*back) if back else None
        try:
            n = min(max(0, int(round(float(self.at(zin, "count", 5))))), Z.MAX_ROUNDS)
        except (TypeError, ValueError):
            n = 5
        memo, self._memo = self._memo, None                        # (what a node gives changes from round to round)
        got = None
        try:
            for k in range(n):
                with Z.cpu_round(zin, k, n, got):
                    back = self.feed(zout, "src")
                    got = self.out(*back) if back else None
                if got is None:                                    # (nothing known here: a picture, or nothing linked)
                    break
        finally:
            self._memo = memo
        return got

    def _out(self, nid, out):
        node = self.node(nid)
        if node is None:
            return None
        t = node.get("type")
        if t == G.LFO:
            return K.FLOAT, lfo.safe(node.get("lfo") or lfo.make(), self.lfo_seconds(nid))
        if t == G.REROUTE:                                         # (a bend in a link: what goes in comes out)
            back = self.feed(nid, "src")
            return self.out(*back) if back else None
        if G.gives_params(node, out):                              # (參數輸入, the 輸入's named rows: the effect's own parameter)
            x = self.exposed(out)
            if x is None:
                return None
            return K.of_param_type(x["type"]), curves.value(self.params.get(G.expose_key(out), x.get("default")), self.t)
        if t in G.WORDS:                                           # (字串 / 字體: its own words, or the effect parameter linked into it)
            kind = K.STRING if t == G.STRING else K.FONT
            link = self.feed(nid, G.WORD_VALUE)
            got = self.out(*link) if link else None
            v = self.converted(got, link, kind, None, (nid, G.WORD_VALUE)) if got is not None else None
            return kind, (str(v) if v is not None else str(node.get("value", "")))
        if t == G.SOUND_LEVEL:                                     # (measured beforehand: the evaluator of pictures holds this frame's
            key = G.param_key(nid, "value")                        # number in the effect's params while it runs)
            return (K.FLOAT, float(curves.value(self.params[key], self.t))) if key in self.params else None
        if t == G.SOUND_SOURCE:
            return K.SOUND, G.sound_value(*G.sound_choice(self.e["graph"], self.e.get("sources"), self.params, nid))
        if G.is_vecop(node):
            return self._path_number(nid, node, out)
        if t != G.FILTER:
            return None
        ref = node.get("ref", "")
        if ref == Z.LOOP_IN and out in ("index", "total"):
            at = self._zoned().get(nid)
            return K.INT, (int(at[0 if out == "index" else 1]) if at else 0)
        if ref == Z.LOOP_IN:                                       # (輸入: what is linked in, every round; 上一次的輸出: the round before's)
            if out == "prev":
                return Z.cpu_prev(nid)[1]
            back = self.feed(nid, "src")
            return self.out(*back) if back else None
        if ref == Z.LOOP_OUT:
            return self._zone(nid)
        if ref == Z.INDEX:                                         # (索引: the innermost zone's, 0 outside one)
            zoned = self._zoned()
            if not zoned:                                          # (an unrolled copy of a picture zone holds its round itself)
                return K.INT, int(float(self.at(nid, "count" if out == "total" else "at", 0) or 0))
            at = list(zoned.values())[-1]
            return K.INT, int(at[1] if out == "total" else at[0])
        if ref == Z.RANDOM:
            return self._random(nid, node)
        if not ref.startswith(NODES) or node.get("mute") and ref not in (NODES + "value", NODES + "math"):
            return None
        f = FILTERS.get(ref[len(NODES):])
        return f(self, nid, node, out) if f is not None else None

    def _path_number(self, nid, node, out):
        op = node.get("op")
        if op == "iteration":
            return K.INT, int(getattr(self.host, "loop_index", 0))
        if op == "point_count":                                    # (取點數量: how many points come in)
            link = self.host.vector_links(self.graph, nid).get("v1")
            return K.INT, (sum(len(l.points or []) for l in self.layers(link)) if link else 0)
        if out in ("index", "total") and op in ("loop_in", "for_in"):
            at = self._zoned().get(nid)                            # (a zone's 第幾次 / 總數)
            return K.INT, (int(at[0 if out == "index" else 1]) if at else 0)
        if op == "measure":
            from .. import vector
            return K.FLOAT, vector.measure(self.layers(nid), self.at(nid, "what", G.MEASURE_WHATS[0]),
                                           self.at(nid, "split", G.SPLITS[0]), int(float(self.at(nid, "index", 0))))
        return None

    def layers(self, nid):
        return self.host.counted_layers(self.e, self.graph, nid, self.t, self.disp, self.fps)

    def _random(self, nid, node):
        """隨機值: in a zone, its ID is the index."""
        d = fx.for_node(node)
        vals = {q.name: self.at(nid, q.name, strict=True) for q in d.params}
        for name in ("id", "seed", "min_f", "max_f", "min_i", "max_i", "probability"):
            link = self.feed(nid, G.PARAM + name)
            if link is not None:
                v = self.number(*link)
                if v is not None:
                    vals[name] = v
        salt = 0
        zoned = self._zoned()
        id_set = self.feed(nid, G.PARAM + "id") is not None or (nid, G.PARAM + "id") in self.group_binds()
        if not id_set and zoned:
            *outer, inner = list(zoned.values())                   # (the innermost zone's index; the outer ones' mixed in)
            vals["id"] = inner[0]
            for i, _n in outer:
                salt = (salt * 31 + i + 1) % 2147483647
        elif not zoned:                                            # (an unrolled copy of a picture zone: its zone is in its own 區域)
            salt = int(float(vals.get("salt") or 0))
        return Z.random_typed(vals, salt)

    def clip_progress(self):
        """How far through its clip t is, 0 - 1; None when the clip's length is not known here (nothing is being drawn)."""
        length = self._length if self._length is not None else getattr(self.host, "clip_length", None)
        return None if length is None else min(1.0, max(0.0, self.t / max(1, length)))

    def lfo_seconds(self, nid):
        """The seconds an LFO node reads its wave at: what is linked into its 時間 (a 場景時間 node's 影格 or 秒, a number), else the clip's
        own time."""
        link = self.feed(nid, G.LFO_TIME)
        if link is not None:
            v = self.number(*link)
            if v is not None:
                return float(v)
        return self.t / G.US

    # -- helpers of the filter nodes ---------------------------------------------------------------------------------------------
    def given(self, nid, sock, default=0.0):
        """The number linked into input sock (an unlinked one is black: 0); NotHere when it cannot be worked out here."""
        link = self.feed(nid, sock)
        if link is None:
            return default
        v = self.number(*link)
        if v is None:
            raise NotHere
        return v

    def vin(self, nid, sock, default):
        link = self.feed(nid, sock) if sock else None
        if link is None:
            return [float(x) for x in default]
        got = self.vector(*link)
        if got is None:
            raise NotHere
        return got

    def vector_math(self, nid, d):
        """(vector, number) a 向量數學 node gives: filters/nodes/vector_math.glsl's calc(). NotHere when an input cannot be worked out."""
        v = self.filter_values(nid, d, strict=True)
        a, b, c = self.vin(nid, "src", v["vector_a"]), self.vin(nid, "b", v["vector_b"]), self.vin(nid, "c", v["vector_c"])
        s = float(v["vec_scale"])
        each = lambda f, *vs: [f(*xs) for xs in zip(*vs)]
        dot = lambda p, q: sum(x * y for x, y in zip(p, q))
        length = lambda p: math.sqrt(dot(p, p))
        norm = lambda p: [x / length(p) for x in p] if length(p) > 0 else [0.0, 0.0, 0.0]
        sign = lambda x: (x > 0) - (x < 0)
        div = lambda x, y: x / y if y else 0.0
        mod = lambda x, y: x - y * math.trunc(x / y) if y else 0.0

        def vpow(x, y):
            try:
                r = x ** y if x >= 0 else (abs(x) ** y * (1 if y % 2 == 0 else -1) if y == math.floor(y) else -(abs(x) ** y))
            except (OverflowError, ZeroDivisionError):
                return 0.0
            return float(r) if math.isfinite(r) else 0.0

        def wrap(x, hi, lo):
            span = hi - lo
            return x - span * math.floor((x - lo) / span) if span else lo

        def refract(i, n, eta):
            k = 1.0 - eta * eta * (1.0 - dot(n, i) ** 2)
            return [0.0, 0.0, 0.0] if k < 0 else [eta * x - (eta * dot(n, i) + math.sqrt(k)) * y for x, y in zip(i, n)]
        op = v["op"]
        ops = {"相加": lambda: each(lambda x, y: x + y, a, b), "相減": lambda: each(lambda x, y: x - y, a, b),
               "相乘": lambda: each(lambda x, y: x * y, a, b), "相除": lambda: each(div, a, b),
               "乘加": lambda: each(lambda x, y, z: x * y + z, a, b, c),
               "外積": lambda: [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]],
               "投影": lambda: [dot(a, b) / dot(b, b) * x for x in b] if dot(b, b) > 0 else [0.0, 0.0, 0.0],
               "反射": lambda: (lambda n: [x - 2.0 * dot(n, a) * y for x, y in zip(a, n)])(norm(b)),
               "折射": lambda: refract(a, norm(b), s),
               "朝向": lambda: a if dot(c, b) < 0 else [-x for x in a],
               "縮放": lambda: [x * s for x in a], "正規化": lambda: norm(a), "絕對值": lambda: [abs(x) for x in a],
               "次方": lambda: each(vpow, a, b), "正負號": lambda: [float(sign(x)) for x in a],
               "最小": lambda: each(min, a, b), "最大": lambda: each(max, a, b),
               "四捨五入": lambda: [float(math.floor(x + 0.5)) for x in a], "向下取整": lambda: [float(math.floor(x)) for x in a],
               "向上取整": lambda: [float(math.ceil(x)) for x in a], "小數部分": lambda: [x - math.floor(x) for x in a],
               "取餘": lambda: each(mod, a, b), "迴繞": lambda: each(wrap, a, b, c),
               "對齊": lambda: each(lambda x, y: math.floor(x / y) * y if y else 0.0, a, b),
               "正弦": lambda: [math.sin(x) for x in a], "餘弦": lambda: [math.cos(x) for x in a], "正切": lambda: [math.tan(x) for x in a]}
        nums = {"點積": lambda: dot(a, b), "距離": lambda: length([x - y for x, y in zip(a, b)]), "長度": lambda: length(a)}
        try:
            if op in nums:
                return [0.0, 0.0, 0.0], float(nums[op]())
            r = [float(x) for x in ops.get(op, ops["相加"])()]
        except (ValueError, OverflowError, ZeroDivisionError):
            return [0.0, 0.0, 0.0], 0.0
        return [x if math.isfinite(x) else 0.0 for x in r], 0.0


# -- the filter nodes that give a value (builtin:nodes/<name>): worked out here as their shaders do -------------------------------
FILTERS = {}


def node(*names):
    def add(f):
        for n in names:
            FILTERS[n] = f
        return f
    return add


@node("value")
def _value(v, nid, node, out):
    return K.FLOAT, float(v.at(nid, "value", strict=True))


@node("math")
def _math(v, nid, node, out):
    from .. import soundnumbers

    a, b, c = (float(v.at(nid, name, strict=True)) for name in ("value_a", "value", "value3"))     # (A, B, C: what is linked in, else the field)
    try:
        r = float(soundnumbers._MATH[v.at(nid, "op", "相加", strict=True)](a, b, c))
    except (KeyError, ValueError, OverflowError, ZeroDivisionError, TypeError):
        return K.FLOAT, 0.0
    if v.at(nid, "clamp_on", False, strict=True):
        r = min(max(r, 0.0), 1.0)
    return K.FLOAT, (r if r == r and abs(r) != float("inf") else 0.0)


INTEGER_OPS = ("相加", "相減", "相乘", "相除（去尾）", "乘加", "絕對值", "負號", "次方", "最小", "最大", "正負號", "相除（四捨五入）", "相除（向下）",
               "相除（向上）", "取餘（向下）", "取餘", "最大公因數", "最小公倍數", "階乘", "位元且", "位元或", "位元互斥或", "位元非", "左移", "右移")


def _i32(x):
    """x as the shader's whole numbers hold it: 32 bits, going round past their ends."""
    return (int(x) + 2147483648) % 4294967296 - 2147483648


def integer_math(op, a, b, c):
    """filters/nodes/integer_math.glsl's calc(): keep the two alike."""
    a, b, c = _i32(a), _i32(b), _i32(c)

    def cut(x, y):                                                 # (towards zero)
        if y == 0:
            return 0
        q = abs(x) // abs(y)
        return -q if (x < 0) != (y < 0) else q
    i = INTEGER_OPS.index(op) if op in INTEGER_OPS else 0
    if i == 0:
        r = a + b
    elif i == 1:
        r = a - b
    elif i == 2:
        r = a * b
    elif i == 3:
        r = cut(a, b)
    elif i == 4:
        r = a * b + c
    elif i == 5:
        r = abs(a)
    elif i == 6:
        r = -a
    elif i == 7:
        r = 0 if b < 0 else 1
        for _ in range(min(b, 64) if b > 0 else 0):
            r = _i32(r * a)
    elif i == 8:
        r = min(a, b)
    elif i == 9:
        r = max(a, b)
    elif i == 10:
        r = (a > 0) - (a < 0)
    elif 11 <= i <= 15:
        if b == 0:
            r = 0
        else:
            q = cut(a, b)
            left = a - q * b
            same = (a < 0) == (b < 0)
            if i == 11:
                r = q + (1 if same else -1) if abs(left) * 2 >= abs(b) else q
            elif i == 12:
                r = q - 1 if left != 0 and not same else q
            elif i == 13:
                r = q + 1 if left != 0 and same else q
            elif i == 14:
                r = left + b if left != 0 and not same else left
            else:
                r = left
    elif i in (16, 17):
        g = math.gcd(abs(a), abs(b))
        r = g if i == 16 else (0 if g == 0 else abs(cut(a, g) * b))
    elif i == 18:
        r = math.factorial(min(max(a, 0), 12))
    elif i == 19:
        r = a & b
    elif i == 20:
        r = a | b
    elif i == 21:
        r = a ^ b
    elif i == 22:
        r = ~a
    elif i == 23:
        r = a << min(max(b, 0), 31)
    else:
        r = a >> min(max(b, 0), 31)
    return _i32(r)


@node("integer_math")
def _integer_math(v, nid, node, out):
    a, b, c = (int(math.floor(float(v.at(nid, name, strict=True)) + 0.5)) for name in ("value_a", "value", "value3"))
    return K.INT, integer_math(v.at(nid, "op", INTEGER_OPS[0], strict=True), a, b, c)


@node("integer")
def _integer(v, nid, node, out):
    return K.INT, int(round(float(v.filter_values(nid, fx.for_node(node), strict=True)["value"])))


@node("boolean")
def _boolean(v, nid, node, out):
    return K.BOOL, bool(v.filter_values(nid, fx.for_node(node), strict=True)["value"])


@node("menu")
def _menu(v, nid, node, out):
    return K.MENU, v.filter_values(nid, fx.for_node(node), strict=True)["choice"]


@node("rgb")
def _rgb(v, nid, node, out):
    c = v.filter_values(nid, fx.for_node(node), strict=True)["color"]
    return K.COLOR, [float(x) for x in (list(c) + [1.0])[:4]]


@node("time")
def _time(v, nid, node, out):
    if out in ("", "frame"):
        return K.FLOAT, v.t / G.US * v.fps
    if out == "seconds":
        return K.FLOAT, v.t / G.US
    p = v.clip_progress() if out == "progress" else None
    return None if p is None else (K.FLOAT, p)


@node("switch", "index_switch", "menu_switch")
def _switch(v, nid, node, out):
    pick = v.switch_pick(nid, node, strict=True)
    if out.startswith("sel_"):                                         # (選單切換's "is this option the chosen one")
        return K.BOOL, pick == out[4:]
    if not pick:
        return K.FLOAT, 0.0
    link = v.feed(nid, pick)
    if link is None:
        return K.FLOAT, 0.0
    got = v.out(*link)
    if got is None:
        raise NotHere
    if got[0] == K.MENU:                                               # (a choice passed on: as its place, the options are the other node's)
        return K.FLOAT, float(v.converted(got, link, K.FLOAT))
    return got


@node("separate_xyz")
def _separate_xyz(v, nid, node, out):
    link = v.feed(nid, "src")
    vec = v.vector(*link) if link is not None else v.filter_values(nid, fx.for_node(node), strict=True)["vec_in"]
    if vec is None:
        raise NotHere
    return K.FLOAT, float(vec["xyz".index(out) if out in ("x", "y", "z") else 0])


@node("vector_math")
def _vector_math(v, nid, node, out):
    vec, num = v.vector_math(nid, fx.for_node(node))
    return (K.FLOAT, num) if out == "value" else (K.VEC3, vec)


@node("vector")
def _vector(v, nid, node, out):
    return K.VEC3, [float(x) for x in v.filter_values(nid, fx.for_node(node), strict=True)["vector"]][:3]


@node("integer_vector", "combine_xyz")
def _xyz(v, nid, node, out):
    s = v.filter_values(nid, fx.for_node(node), strict=True)
    return K.VEC3, [float(s["x"]), float(s["y"]), float(s["z"])]


# -- points: 兩點關係, 座標轉換, 曲線上取點 (angles in degrees, 0 along X, counter-clockwise, Y up) - as their shaders ---------------------
COORD_WAYS = ("直角→極座標", "極座標→直角", "角度→方向", "方向→角度")
CURVE_KINDS = ("兩點直線", "二次貝茲", "三次貝茲", "圓弧")


def angle_of(x, y):
    return 0.0 if x == 0 and y == 0 else math.degrees(math.atan2(y, x))


def two_points(a, b):
    """(distance, angle, direction) from point a to point b: filters/nodes/two_points.glsl."""
    d = [b[i] - a[i] for i in range(3)]
    l = math.sqrt(sum(x * x for x in d))
    return l, angle_of(d[0], d[1]), ([x / l for x in d] if l > 0 else [0.0, 0.0, 0.0])


def coords(way, v):
    """filters/nodes/coords.glsl."""
    x, y, z = v
    if way == COORD_WAYS[1]:
        return [math.cos(math.radians(x)) * y, math.sin(math.radians(x)) * y, z]
    if way == COORD_WAYS[2]:
        return [math.cos(math.radians(x)), math.sin(math.radians(x)), 0.0]
    if way == COORD_WAYS[3]:
        return [angle_of(x, y), 0.0, 0.0]
    return [angle_of(x, y), math.hypot(x, y), z]


def curve_point(kind, t, a, b, c, d, radius, angle_from, angle_to):
    """filters/nodes/curve_point.glsl."""
    u = 1.0 - t
    if kind == CURVE_KINDS[1]:
        w = (u * u, 2.0 * u * t, t * t, 0.0)
    elif kind == CURVE_KINDS[2]:
        w = (u * u * u, 3.0 * u * u * t, 3.0 * u * t * t, t * t * t)
    elif kind == CURVE_KINDS[3]:
        ang = math.radians(angle_from + (angle_to - angle_from) * t)
        return [a[0] + math.cos(ang) * radius, a[1] + math.sin(ang) * radius, a[2]]
    else:
        w = (u, t, 0.0, 0.0)
    return [a[i] * w[0] + b[i] * w[1] + c[i] * w[2] + d[i] * w[3] for i in range(3)]


def stats(how, xs):
    """The sum, average, largest, smallest or median of numbers xs (none: 0): the generator dynamic.stats writes the same shader."""
    from .. import dynamic
    if not xs:
        return 0.0
    i = dynamic.STATS.index(how) if how in dynamic.STATS else 0
    if i == 0:
        return float(sum(xs))
    if i == 1:
        return float(sum(xs)) / len(xs)
    if i == 2:
        return float(max(xs))
    if i == 3:
        return float(min(xs))
    ys = sorted(xs)
    m = len(ys) // 2
    return float(ys[m]) if len(ys) % 2 else (ys[m - 1] + ys[m]) * 0.5


@node("stats")
def _stats(v, nid, node, out):
    d = fx.for_node(node)
    xs = []
    for sock in ["src"] + [name for name, _l in d.inputs]:             # (the inputs with something linked in)
        link = v.feed(nid, sock)
        if link is not None:
            got = v.number(*link)
            if got is None:
                raise NotHere
            xs.append(got)
    return K.FLOAT, stats(v.filter_values(nid, d, strict=True)["how"], xs)


@node("two_points")
def _two_points(v, nid, node, out):
    s = v.filter_values(nid, fx.for_node(node), strict=True)
    l, ang, direction = two_points(v.vin(nid, "src", s["vector_a"]), v.vin(nid, "b", s["vector_b"]))
    return (K.VEC3, direction) if out == "direction" else (K.FLOAT, ang if out == "angle" else l)


@node("coords")
def _coords(v, nid, node, out):
    s = v.filter_values(nid, fx.for_node(node), strict=True)
    r = coords(s["way"], v.vin(nid, "src", s["vec_in"]))
    return (K.FLOAT, r[0]) if out == "first" else (K.FLOAT, r[1]) if out == "second" else (K.VEC3, r)


@node("curve_point")
def _curve_point(v, nid, node, out):
    s = v.filter_values(nid, fx.for_node(node), strict=True)
    pts = [v.vin(nid, k, s["point_" + k]) for k in "abcd"]
    return K.VEC3, curve_point(s["kind"], float(v.at(nid, "where", strict=True)), *pts, float(s["radius"]), float(s["angle_from"]), float(s["angle_to"]))


@node("compare")
def _compare(v, nid, node, out):
    s = v.filter_values(nid, fx.for_node(node), strict=True)
    a, b, eps = v.given(nid, "src", float(s["value_a"])), v.given(nid, "b", float(s["value"])), float(s["epsilon"])
    return K.BOOL, bool({"等於": abs(a - b) <= eps, "不等於": abs(a - b) > eps, "小於": a < b, "小於等於": a <= b, "大於": a > b}.get(s["op"], a >= b))


@node("boolean_math")
def _boolean_math(v, nid, node, out):
    s = v.filter_values(nid, fx.for_node(node), strict=True)
    a, b = bool(s["a"]), bool(s["b"])
    return K.BOOL, bool({"且": a and b, "或": a or b, "非": not a, "不且": not (a and b), "不或": not (a or b), "互斥或": a != b, "互斥不或": a == b,
                         "蘊含": (not a) or b}.get(s["op"], a and not b))


@node("clamp")
def _clamp(v, nid, node, out):
    s = v.filter_values(nid, fx.for_node(node), strict=True)
    a, lo, hi = v.given(nid, "src", float(s["value"])), float(s["lo"]), float(s["hi"])
    return K.FLOAT, (min(max(a, lo), hi) if s["mode"] == "最小最大" else min(max(a, min(lo, hi)), max(lo, hi)))


@node("map_range")
def _map_range(v, nid, node, out):
    s = v.filter_values(nid, fx.for_node(node), strict=True)
    if s["data_type"] == "浮點":
        return K.FLOAT, remap(v.given(nid, "src", float(s["value"])), s["from_min"], s["from_max"], s["to_min"], s["to_max"], s["steps"], s["mode"], s["clamp_on"])
    if s["data_type"] == "向量":
        a = v.vin(nid, "src", (float(s["value"]),) * 3)
        return K.VEC3, [remap(a[i], s["from_min_v"][i], s["from_max_v"][i], s["to_min_v"][i], s["to_max_v"][i], s["steps_v"][i],
                              s["mode"], s["clamp_on"]) for i in range(3)]
    return None


@node("float_curve")
def _float_curve(v, nid, node, out):
    from .. import soundnumbers
    s = v.filter_values(nid, fx.for_node(node), strict=True)
    x = float(s["value"])
    return K.FLOAT, x + (soundnumbers._through_curve(s["curve"], x) - x) * float(s["fac"])


@node("mix")
def _mix(v, nid, node, out):
    s = v.filter_values(nid, fx.for_node(node), strict=True)
    if s["data_type"] == "浮點":
        f = min(max(float(s["fac"]), 0.0), 1.0) if s["clamp_fac"] else float(s["fac"])
        a, b = v.given(nid, "src", float(s["a_f"])), v.given(nid, "b", float(s["b_f"]))
        return K.FLOAT, a + (b - a) * f
    if s["data_type"] == "向量":
        a, b = v.vin(nid, "src", s["a_v"]), v.vin(nid, "b", s["b_v"])
        k = [float(s["fac"])] * 3
        if s["factor_mode"] == "非統一":
            k = v.vin(nid, "facv", (0.5, 0.5, 0.5))
        if s["clamp_fac"]:
            k = [min(max(x, 0.0), 1.0) for x in k]
        return K.VEC3, [a[i] + (b[i] - a[i]) * k[i] for i in range(3)]
    return None
