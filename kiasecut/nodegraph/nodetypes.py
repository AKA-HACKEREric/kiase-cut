"""One registry of node types: what each kind of node takes in and gives, as typed sockets (design/node-rewrite.md).

A Socket says its name, its label, the kind of value it carries (kinds.py) and its shape, as Blender draws it:
"single" (a circle: one value), "field" (a diamond: a value for every pixel - a picture) or "either" (a dotted diamond).
This is the only place that says so; graph.sockets / outputs / param_of / socket_kind / input_shape / output_shape ask here."""
from .. import fx
from ..i18n import N_
from . import graph as G
from . import kinds as K

SINGLE, FIELD, EITHER = "single", "field", "either"
ANY = "any"                                  # a 繞線 or a group socket: whatever is linked in


class Socket:
    __slots__ = ("name", "label", "kind", "shape", "param", "outline", "pictures")

    def __init__(self, name, label, kind=K.IMAGE, shape=FIELD, param=None, outline=False, pictures=False):
        self.name, self.label, self.kind, self.shape = name, label, kind, shape
        self.param = param                   # the fx.Param whose value the socket stands for when nothing is linked in (None: it has none)
        self.outline = outline               # an output that can also be read as outlines (a shape, a text, a picture: its frame)
        self.pictures = pictures             # an input of outlines that takes any picture too (graph.PICTURE_OPS)

    def __repr__(self):
        return f"Socket({self.name!r}, {self.kind}, {self.shape})"


def _param_kind(p):
    """The kind parameter p's socket carries: its type's - or the one it says itself (a 列表 is typed in as words: valuenodes.py)."""
    return getattr(p, "kind", None) or K.of_param_type(p.type)


def _param_socket(p, shape=None):
    """The socket of parameter p of a node ("param:<name>"): a float or a colour of a picture filter can be read at every pixel."""
    return Socket(G.PARAM + p.name, p.label, _param_kind(p), shape or (EITHER if p.type in fx.SOURCE_TYPES else SINGLE), p)


class NodeType:
    """What a family of nodes is. inputs / outputs: [Socket], in the order the editor lists them."""
    name = ""

    def inputs(self, node, graph=None, nid=None):
        return []

    def outputs(self, node, graph=None, nid=None):
        return [Socket("", "圖像")]

    def definition(self, node):
        """The fx.FilterDef its parameters come from (None: it has none)."""
        return None

    def title(self, node):
        return self.name


TYPES = []                                   # [(test(node), NodeType)], in the order registered
BY_TYPE = {}                                 # node["type"] -> NodeType, for the families told apart by the type alone
SOURCES = []                                 # [(test(node), NodeType)] of the source nodes ("type": "source"), the first that fits


def register(test):
    def add(cls):
        t = cls()
        TYPES.append((test, t))
        types = getattr(test, "types", None)
        if types is None:
            SOURCES.append((test, t))        # (a shape, a text, a path node, a sound picture: sources told apart by more than the type)
        else:
            for name in types:
                BY_TYPE.setdefault(name, t)
        return cls
    return add


def by_type(*types):
    test = lambda node: node.get("type") in types
    test.types = types
    return test


def of(node):
    """The NodeType of node (asked thousands of times a frame: by its type alone where that says it)."""
    t = node.get("type")
    if t == G.SOURCE:
        for test, got in SOURCES:
            if test(node):
                return got
    return BY_TYPE.get(t, _PLAIN)


# -- the ends of a graph ---------------------------------------------------------------------------------------------------
def _flow(graph):
    """What goes through a graph from its 輸入 to its 輸出: outlines in a 路徑效果, words in a text's own graph, a picture otherwise."""
    return K.STRING if G.is_words_graph(graph) else K.OUTLINE if G.is_path_graph(graph) else K.IMAGE


@register(by_type(G.OUTPUT))
class Output(NodeType):
    name = "輸出"

    def inputs(self, node, graph=None, nid=None):
        flow = _flow(graph)
        return [Socket("src", "結果", flow, SINGLE if flow == K.STRING else FIELD)]

    def outputs(self, node, graph=None, nid=None):
        return [Socket("", "圖像")]


@register(by_type(G.VIEWER))
class Viewer(Output):
    name = "預覽"

    def inputs(self, node, graph=None, nid=None):
        return [Socket("src", "圖像", ANY)]              # (it shows whatever is linked in: a picture, a path effect's outlines)


def _exposed_sockets(graph):
    """An output for each of the effect's own parameters: one value of the parameter's kind."""
    return [Socket(x["name"], x.get("label") or x["name"], K.of_param_type(x["type"]), SINGLE) for x in G.exposed(graph or {})]


@register(by_type(G.PARAMS))
class Params(NodeType):
    name = "參數輸入"

    def outputs(self, node, graph=None, nid=None):
        return _exposed_sockets(graph) if graph is not None else [Socket("", "圖像")]


@register(by_type(G.INPUT))
class Input(NodeType):
    name = "輸入"

    def outputs(self, node, graph=None, nid=None):
        flow = _flow(graph)
        if flow == K.STRING:                                       # (a text's: its variables are the 變數 node's alone)
            return [Socket("", "字串", flow, SINGLE)]
        return [Socket("", "圖像", flow, outline=flow == K.OUTLINE)] + (_exposed_sockets(graph) if graph is not None else [])


@register(by_type(G.REROUTE))
class Reroute(NodeType):
    name = "繞線"

    def inputs(self, node, graph=None, nid=None):
        return [Socket("src", "", ANY)]

    def outputs(self, node, graph=None, nid=None):
        return [Socket("", "圖像", ANY)]


@register(by_type(G.FRAME))
class Frame(NodeType):
    name = "框架"


@register(by_type(G.GROUP))
class Group(NodeType):
    def inputs(self, node, graph=None, nid=None):
        return [Socket(i["name"], i["label"], ANY) for i in node.get("inputs") or []]

    def outputs(self, node, graph=None, nid=None):
        return [Socket(o["name"], o["label"], ANY) for o in node.get("outputs") or []]

    def title(self, node):
        return node.get("label") or "群組"


@register(by_type("groupin"))
class GroupIn(NodeType):
    name = "群組輸入"


@register(by_type("groupout"))
class GroupOut(NodeType):
    name = "群組輸出"


# -- sound -----------------------------------------------------------------------------------------------------------------
@register(by_type(G.SOUND_SOURCE))
class SoundSource(NodeType):
    name = "聲音來源"

    def inputs(self, node, graph=None, nid=None):
        return [Socket(G.SOUND_PICK, "來源", K.SOUND, SINGLE)]

    def outputs(self, node, graph=None, nid=None):
        return [Socket("", "聲音", K.SOUND, SINGLE)]


@register(by_type(G.SOUND_LEVEL))
class SoundLevel(NodeType):
    name = "電平 → 數值"

    def inputs(self, node, graph=None, nid=None):
        return [Socket(G.SOUND_SOCKET, "聲音", K.SOUND, SINGLE)]

    def outputs(self, node, graph=None, nid=None):
        return [Socket("", "數值", K.FLOAT, SINGLE)]


@register(by_type(G.LFO))
class Lfo(NodeType):
    name = "LFO"

    def inputs(self, node, graph=None, nid=None):
        return [Socket(G.LFO_TIME, "時間", K.FLOAT, SINGLE)]

    def outputs(self, node, graph=None, nid=None):
        return [Socket("", "數值", K.FLOAT, SINGLE)]


# -- words -----------------------------------------------------------------------------------------------------------------
@register(by_type(G.STRING))
class String(NodeType):
    name, kind = "字串", K.STRING

    def inputs(self, node, graph=None, nid=None):
        return [Socket(G.WORD_VALUE, self.name, self.kind, SINGLE)]

    def outputs(self, node, graph=None, nid=None):
        return [Socket("", self.name, self.kind, SINGLE)]


@register(by_type(G.FONT))
class Font(String):
    name, kind = "字體", K.FONT


# -- sources drawn from their own parameters ----------------------------------------------------------------------------------
_PLACE = {}


def _place(which, make):
    """The parameters of where a drawn source sits, made once (as sockets they are asked for at every paint of the editor)."""
    got = _PLACE.get(which)
    if got is None:
        got = _PLACE[which] = make()
    return got


def _def_sockets(d):
    """The parameter sockets of a drawn source's definition (read once: every one a single value), kept on the definition."""
    got = getattr(d, "_single_sockets", None)
    if got is None:
        got = d._single_sockets = [_param_socket(q, SINGLE) for q in d.params if G.has_socket(q)]
    return got


@register(G.is_asset)
class Asset(NodeType):
    def inputs(self, node, graph=None, nid=None):
        return ([Socket(sock, label) for _p, sock, label in G.ASSET_PAINTS] + _def_sockets(G.asset_def(node)) +
                _place("shape", lambda: [_param_socket(q, SINGLE) for q in G.place_params()]))

    def outputs(self, node, graph=None, nid=None):
        return [Socket("", "圖像", outline=True)]

    def definition(self, node):
        return G.asset_def(node)

    def title(self, node):
        return G.asset_def(node).name


@register(G.is_vecop)
class PathNode(NodeType):
    def inputs(self, node, graph=None, nid=None):
        op = node.get("op")
        socks = G.vecop_sockets(node)

        def label(i):
            if op in G.SINGLE_LABELS:
                return G.SINGLE_LABELS[op]
            if op in G.DUAL_OPS and i < 2:
                return G.DUAL_LABELS[op][i]
            return f"矢量 {i + 1}"
        return [Socket(s, label(i), K.OUTLINE, pictures=op in G.PICTURE_OPS) for i, s in enumerate(socks)] + _def_sockets(G.vecop_def(node))

    def outputs(self, node, graph=None, nid=None):
        op = node.get("op")
        if op in G.NUMBER_OPS:
            return [Socket("", "數值", K.FLOAT if op == "measure" else K.INT, SINGLE)]
        if op in G.ZONE_OUTPUTS:
            return [Socket(o, lab, K.INT, SINGLE) if o in ("index", "total") else Socket(o, lab, K.OUTLINE, outline=True) for o, lab in G.ZONE_OUTPUTS[op]]
        return [Socket("", "圖像", K.OUTLINE, outline=True)]

    def definition(self, node):
        return G.vecop_def(node)

    def title(self, node):
        return G.vecop_def(node).name


@register(G.is_soundpic)
class SoundPicture(NodeType):
    def inputs(self, node, graph=None, nid=None):
        place = [] if node["kind"] == G.SPECTRUM_DATA else _place("sound", lambda: [_param_socket(q, SINGLE) for q in G.place_params() if q.name != "fit"])
        return [Socket(G.SOUND_SOCKET, "聲音", K.SOUND, SINGLE)] + _def_sockets(G.soundpic_def(node)) + place

    def definition(self, node):
        return G.soundpic_def(node)

    def title(self, node):
        return G.SOUND_PICTURE_NAMES[node["kind"]]


@register(G.is_text)
class Text(NodeType):
    name = "文字"

    def inputs(self, node, graph=None, nid=None):
        return ([Socket(G.TEXT_SOCKET, "文字", K.STRING, SINGLE), Socket(G.FONT_SOCKET, "字體", K.FONT, SINGLE)] + _def_sockets(G.text_def(node)) +
                _place("text", lambda: [_param_socket(q, SINGLE) for q in G.text_place_params()]))

    def outputs(self, node, graph=None, nid=None):
        return [Socket("", "圖像", outline=True)]

    def definition(self, node):
        return G.text_def(node)


@register(by_type(G.SOURCE))
class Source(NodeType):
    NAMES = {"image": "圖片", "video": "影片", "compound": "複合片段", "shape": "形狀", "text": "文字", "vector": "矢量", "track": "時間線（軌道）"}

    def outputs(self, node, graph=None, nid=None):
        return [Socket("", "圖像", outline=node.get("kind") in G.PICTURE_KINDS)]

    def title(self, node):
        return self.NAMES.get(node.get("kind"), "來源")


# -- filters: every filter is a node -------------------------------------------------------------------------------------------
def _input_shape(kind):
    return FIELD if kind == K.IMAGE else EITHER if kind in (K.FLOAT, K.COLOR) else SINGLE


def _filter_sockets(d):
    """(inputs, outputs) of filter definition d, kept on it (a definition never changes; a changed file is a new one)."""
    got = getattr(d, "_sockets", None)
    if got is not None:
        return got
    if getattr(d, "cpu_only", False):                       # (a value node made in Python - valuenodes.py: every input a parameter's socket, one value each)
        outs = [Socket(o, label, K.of_param_type(d.socket_types.get(("out", o), "float")), SINGLE) for o, label in (d.outputs or [("", d.out_label)])]
        own = lambda name: K.of_param_type(d.socket_types.get(("in", name), "string"))     # (inputs with no field: a 接合's strings, a 格式化's values)
        shape = lambda name: EITHER if own(name) == ANY else SINGLE      # (組成列表 takes a picture as it is: no value read off its middle)
        ins = ([Socket("src", d.src_label, own("src"), shape("src"))] if d.dynamic else []) + [Socket(n, label, own(n), shape(n)) for n, label in d.inputs]
        d._sockets = (ins + [_param_socket(p, SINGLE) for p in d.params], outs)
        return d._sockets
    by_name = {p.name: p for p in d.params}
    ins = []
    for name, label in [("src", d.src_label)] + list(d.inputs):
        p = by_name.get(d.input_param.get(name))             # (a number input that stands for a parameter: 數學's A)
        typed = d.socket_types.get(("in", name))
        kind = K.of_param_type(typed) if typed else _param_kind(p) if p is not None else K.IMAGE
        shape = (EITHER if p.type in fx.SOURCE_TYPES else SINGLE) if p is not None else _input_shape(K.of_param_type(typed or "image"))
        ins.append(Socket(name, label, kind, shape, p))
    ins += [_param_socket(p) for p in d.params if G.has_socket(p)]
    name = d.ref.rpartition("/")[2] if d.ref.startswith("builtin:nodes/") else ""
    one = name in G.SINGLE_NODES
    outs = []
    for o, label in (d.outputs or [("", d.out_label)]):
        single = one or (d.ref in ("builtin:nodes/loop_input", "builtin:nodes/index") and o in ("index", "total"))
        outs.append(Socket(o, label, K.of_param_type(d.socket_types.get(("out", o), "image")), SINGLE if single else FIELD))
    if d.ref in ZONE_REFS:                                   # (a 迴圈區域 carries whatever is linked in - a picture, outlines, a number, words, a list)
        ins = [Socket(s.name, s.label, ANY, s.shape, s.param) if s.name == "src" else s for s in ins]
        outs = [s if s.name in ("index", "total") else Socket(s.name, s.label, ANY, s.shape) for s in outs]
    if d.ref in G.SWITCH_REFS:                               # (切換 / 索引切換 / 選單切換 pass on whatever is linked into the one picked: each
        ins = [Socket(s.name, s.label, ANY, s.shape) if s.param is None else s for s in ins]      # input keeps its own kind - the user's choice, 2026-12-16)
        outs = [s if s.name.startswith("sel_") else Socket(s.name, s.label, ANY, s.shape) for s in outs]
    d._sockets = (ins, outs)
    return d._sockets


ZONE_REFS = ("builtin:nodes/loop_input", "builtin:nodes/loop_output")


@register(by_type(G.FILTER))
class Filter(NodeType):
    def inputs(self, node, graph=None, nid=None):
        ins = _filter_sockets(fx.for_node(node))[0]
        if graph is not None and nid is not None and G.is_menu_constant(node):      # (a 選單 constant: the options of the menu it is linked into)
            ins = [Socket(s.name, s.label, s.kind, s.shape, G.menu_constant_param(graph, nid, s.param)) if s.param is not None else s for s in ins]
        return ins

    def outputs(self, node, graph=None, nid=None):
        return _filter_sockets(fx.for_node(node))[1]

    def definition(self, node):
        return fx.for_node(node)

    def title(self, node):
        return G.short_name(fx.for_node(node).name)


_PLAIN = NodeType()


# -- asking ----------------------------------------------------------------------------------------------------------------
def inputs(graph, nid):
    node = (graph or {}).get("nodes", {}).get(nid)
    return of(node).inputs(node, graph, nid) if node is not None else []


def outputs(graph, nid):
    node = (graph or {}).get("nodes", {}).get(nid)
    return of(node).outputs(node, graph, nid) if node is not None else []


def input_socket(graph, nid, name):
    return next((s for s in inputs(graph, nid) if s.name == name), None)


def output_socket(graph, nid, name=""):
    outs = outputs(graph, nid)
    return next((s for s in outs if s.name == (name or "")), None)


N_("輸出"), N_("預覽"), N_("參數輸入"), N_("輸入"), N_("繞線"), N_("框架"), N_("群組輸入"), N_("群組輸出")
