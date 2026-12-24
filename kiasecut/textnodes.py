"""文字節點: a text clip's words worked on by a node graph before they are drawn. text["nodes"] is shaped as a node effect is
(edit._effect finds it by its id, so the node editor edits it with the same commands):

    {"id", "filter": fx.TEXTFX, "on", "graph": {"text": True, "nodes", "links"}, "params"}

The graph's 原始內容 (its INPUT) gives the content with the variables written in, a 變數 node (PARAMS) each variable by its own kind,
and what goes into its one OUTPUT, as a string, is what is drawn (textvars.spec_at). A variable is not kept in the graph: graph["exposed"]
is made from text["vars"] (exposed_of) whenever it is asked for.

A graph that cannot be worked out (a red link, nothing on the output) leaves the words as they are, and result() says why.
Nothing here asks the computer's clock but a variable that does so itself (系統時間): it comes through as it is, its moment as
seconds since 1970."""
from . import curves, fx, nodegraph as ng, nodemenu, textvars
from .i18n import N_, tr
from .nodegraph import kinds as K, validate, values

NAMES = {ng.INPUT: N_("原始內容"), ng.PARAMS: N_("變數"), ng.OUTPUT: N_("輸出")}
TYPES = {"number": "int", "float": "float", "color": "color", "time": "float", "text": "string"}      # a variable's kind -> its socket's type
FREE = (ng.INPUT, ng.PARAMS, ng.OUTPUT, ng.VIEWER, ng.REROUTE, ng.FRAME, ng.STRING, ng.LFO)
FILTERS = frozenset(nodemenu.placed(nodemenu.TEXT_ROOT)) | {ng.LOOP_IN, ng.LOOP_OUT}
TIMED = frozenset("builtin:nodes/" + n for n in ("time", "str_date"))      # (what they give moves with the clip's time)
TIME_FORMAT = "builtin:nodes/str_time"
_made = {}                                   # id(a graph's nodes) -> (its nodes, links, what its variables are, the graph with them)


def new(effect_id):
    """What a text's nodes start as: the words straight through, on."""
    return {"id": effect_id, "filter": fx.TEXTFX, "on": True, "graph": ng.new_graph(words=True), "params": {}}


def of(tx):
    """The nodes of text tx (on or off), or None."""
    return (tx or {}).get("nodes")


def is_on(tx):
    e = of(tx)
    return bool(e and e.get("on"))


def allows(node):
    """Whether a text's graph may hold node: only what is worked out from the clip alone, the same each time."""
    t = node.get("type")
    return node.get("ref") in FILTERS if t == ng.FILTER else t in FREE


def name_of(node):
    return node.get("label") or tr(NAMES.get(node["type"]) or ng.nodetypes.of(node).title(node))


# -- the variables ---------------------------------------------------------------------------------------------------------
def exposed_of(tx):
    """tx's variables as the rows of its 變數 nodes."""
    return [{"name": v["name"], "label": v["name"], "type": TYPES[v.get("kind", "text")], "lo": -1e10, "hi": 1e10,
             "default": textvars.default_value(v.get("kind", "text"))} for v in textvars.variables(tx)]


def value_of(v, t):
    """Variable v at clip time t, as its row gives it (a time: seconds; the computer's clock: seconds since 1970)."""
    kind = v.get("kind", "text")
    got = curves.value(v.get("value", textvars.default_value(kind)), t)
    if kind == "number":
        return int(round(float(got)))
    if kind == "color":
        return [float(x) for x in (list(got) + [1.0])[:4]]
    if kind == "time":
        source = v.get("source")
        return float(got) + (t / curves.US if source == "elapsed" else textvars.now() if source == "clock" else 0.0)
    return float(got) if kind == "float" else str(got)


def graph_of(tx):
    """tx's graph with its variables as they are now - the same object while neither changes, so what is kept by it stays."""
    g = of(tx)["graph"]
    sig = tuple((v["name"], v.get("kind")) for v in textvars.variables(tx))
    hit = _made.get(id(g["nodes"]))
    if hit is not None and hit[0] is g["nodes"] and hit[1] is g["links"] and hit[2] == sig:
        return hit[3]
    if len(_made) > 256:
        _made.clear()
    out = dict(g, exposed=exposed_of(tx))
    _made[id(g["nodes"])] = (g["nodes"], g["links"], sig, out)
    return out


def effect_of(tx, t=0):
    """tx's nodes as an effect the node editor shows: with the variables and what they hold at clip time t."""
    e = of(tx)
    return dict(e, graph=graph_of(tx), params={**e["params"], **{ng.expose_key(v["name"]): value_of(v, t) for v in textvars.variables(tx)}})


def is_clock(tx, name):
    v = textvars.find(tx, name)
    return bool(v and v.get("kind") == "time" and v.get("source") == "clock")


# -- working it out --------------------------------------------------------------------------------------------------------
class _Words(values.Values):
    """The evaluator of a text's graph: its INPUT gives the words, and a node that is muted hands on its first input."""

    def __init__(self, words, *a, **k):
        super().__init__(None, *a, **k)
        self.words_in = words

    def _out(self, nid, out):
        node = self.node(nid)
        if node is not None and node["type"] == ng.INPUT:
            return K.STRING, self.words_in
        if node is not None and node["type"] == ng.FILTER and node.get("mute"):
            sock = next(iter(self.sockets(nid).values()), None)
            link = self.link_into(nid, sock) if sock is not None else None
            if link is not None:
                return self.out(*link)
            return None if sock is None or sock.param is None else (sock.kind, curves.value(self.own(nid, sock.param), self.t))
        return super()._out(nid, out)


def _broken(graph):
    """Why graph cannot be worked out, "" when it can."""
    for n in graph["nodes"].values():
        if not allows(n):
            return tr("文字節點裡不能用「{name}」").format(name=name_of(n))
    got = validate.errors(graph)
    return got[0].message if got else ""


def result(tx, words, t, fps, length=None, viewing=False):
    """(what tx shows, why not) at clip time t: words (the content with its variables) through tx's nodes; words themselves, with the
    reason, when the graph does not give any. length: how long the clip is, us (片段進度). viewing: what a 預覽 node takes, when
    there is one, in the output's place."""
    e = effect_of(tx, t)
    g = e["graph"]
    why = _broken(g)
    if why:
        return words, why
    out = next(i for i, n in g["nodes"].items() if n["type"] == ng.OUTPUT)
    v = _Words(words, e, g, t, fps=fps, length=length)
    link = viewing and ng.viewed(g) or v.feed(out, "src")
    if link is None:
        return words, tr("輸出沒有接東西")
    got = v.out(*link)
    said = v.converted(got, link, K.STRING, None, (out, "src")) if got is not None else None
    return (words, tr("這張節點圖算不出文字")) if said is None else (str(said), "")


def moves(tx):
    """Whether what tx's nodes give may change along the clip by itself (what its variables do is textvars.animated's)."""
    if not is_on(tx):
        return False
    e = of(tx)
    return any(n["type"] == ng.LFO or n.get("ref") in TIMED for n in e["graph"]["nodes"].values()) or \
        any(curves.is_animated(p) for p in e["params"].values())


# -- the variables' edits, followed by the graph ------------------------------------------------------------------------------
def _from_vars(graph, name):
    return [l for l in graph["links"] if l.get("out") == name and (graph["nodes"].get(l["from"]) or {}).get("type") == ng.PARAMS]


def renamed(tx, old, new_name):
    e = of(tx)
    if e:
        for l in _from_vars(e["graph"], old):
            l["out"] = new_name


def removed(tx, name):
    e = of(tx)
    if e:
        gone = _from_vars(e["graph"], name)
        e["graph"]["links"] = [l for l in e["graph"]["links"] if l not in gone]


def link_made(tx, nid, socket):
    """A link was just made into `socket` of node nid: a 時間格式 that a 系統時間 variable now feeds writes it as a date and time."""
    e = of(tx)
    g = e["graph"]
    if g["nodes"][nid].get("ref") != TIME_FORMAT or ng.canonical(g, nid, socket) != ng.PARAM + "seconds":
        return
    got = validate.reader(g).source(*next(((l["from"], l.get("out") or "") for l in g["links"] if l["to"] == nid and l["socket"] == ng.PARAM + "seconds"), ("", "")))
    if got is not None and g["nodes"][got[0]]["type"] == ng.PARAMS and is_clock(tx, got[1].name):
        e["params"][ng.param_key(nid, "reads")] = ng.valuenodes.TIME_READS[1]
