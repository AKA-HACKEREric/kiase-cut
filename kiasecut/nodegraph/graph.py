"""The graph as data: nodes, links, groups, sockets, copy and paste (nodegraph, see __init__)."""
import copy
import hashlib
import math
import re

from .. import assets, curves, dashes, dynamic, fuse, fx, gpusync, sysmem
from ..i18n import N_, tr

US = 1_000_000
INPUT, OUTPUT, SOURCE, FILTER, PARAMS, REROUTE, FRAME, GROUP = "input", "output", "source", "filter", "params", "reroute", "frame", "group"
FONT = "font"                                               # 字體: Blender's Font constant - a font file that feeds a text node (never a picture)
STRING = "string"                                           # 字串: Blender's String constant - words that feed a text node (never a picture)
VIEWER = "viewer"                                           # 預覽: what the editor's preview shows (never exported)
SOUND_SOURCE = "soundsrc"                                   # 聲音來源: a track, bus or Master (e["sources"][id]: {"kind": "sound", "level", "channel"}) - never a picture
SOUND_LEVEL = "soundlevel"                                  # 電平 → 數值: how loud a box of a sound's spectrum is (node["meter"], soundmeter.py), a number
SOUND_SOCKET = "sound"                                      # the input an analysis node hears at: only a sound goes in (straight or through reroutes)
LFO = "lfo"                                                 # LFO: a number swinging along a wave (node["lfo"]: lfo.py's spec), worked out on the CPU
LFO_TIME = "time"                                           # an LFO's input: the seconds it reads its wave at (unlinked: the clip's own time)
SOUND_PICK = "pick"                                         # the input of a 聲音來源 node: an effect parameter of type "sound", so that every clip chooses its own
SOURCE_KINDS = ("image", "video", "compound", "track", "shape", "text", "vector", "waveform", "spectrum", "spectrumdata")
SHAPES = (("rectangle", "矩形"), ("ellipse", "圓形"), ("rounded", "圓角矩形"), ("triangle", "三角形"),
          ("hexagon", "六邊形"), ("star", "星形"), ("heart", "愛心"))
PICTURE = "builtin:nodes/picture"
SHAPE_PAINT = "builtin:_shape_paint"      # (a built-in shape node whose fill / outline is a picture: the picture put where the paint is)
ASSET_PAINTS = (("fill", "fill_image", "填充圖片"), ("stroke", "stroke_image", "外框圖片"))
IDENTITY = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
PARAM = "param:"
CONTROL_TYPES = ("bool", "int", "menu")        # parameters a number can set: a picture linked into one is read as a number (Blender's implicit conversions)
VECTOR_TYPES = ("vec2", "vec3")                # a picture linked into one is read as its colour at the middle: R, G (, B) (a grey one gives
                                               # the same number to each: Blender's float to vector)


class GraphError(Exception):
    pass


# -- the graph as data ----------------------------------------------------------------------------
def new_graph(path=False, words=False):
    """A graph of an Input going straight to an Output. path: a 路徑效果's (its Input is the outline of the clip, its nodes path nodes).
    words: a text's (textnodes.py: its Input the text's words, its Output what is drawn)."""
    g = {"nodes": {"input": {"type": INPUT, "x": -240.0, "y": 0.0},
                   "output": {"type": OUTPUT, "x": 240.0, "y": 0.0}},
         "links": [{"from": "input", "to": "output", "socket": "src"}]}
    if path:
        g["path"] = True
    if words:
        g["text"] = True
    return g


def is_path_graph(graph):
    """Whether graph is a 路徑效果's: its Input gives the outline of the clip, and what goes into its Output is outlines."""
    return bool((graph or {}).get("path"))


def is_words_graph(graph):
    """Whether graph is a text's own (textnodes.py): words go through it from its Input to its Output."""
    return bool((graph or {}).get("text"))


def new_effect(effect_id, graph=None):
    """A node-graph effect for a clip (edit.add_effect makes them from fx.GRAPH)."""
    e = fx.new_effect(fx.GRAPH, effect_id)
    if graph:
        e["graph"] = copy.deepcopy(graph)
        e["params"] = default_params(e["graph"])
    return e


def new_node_id(graph, base):
    n = 1
    while f"{base}{n}" in graph["nodes"]:
        n += 1
    return f"{base}{n}"


def add_node(graph, node, x=0.0, y=0.0, base=None):
    """Put node ({"type": ...}) in the graph at (x, y); returns its id."""
    if node["type"] == OUTPUT and any(n["type"] == OUTPUT for n in graph["nodes"].values()):
        raise GraphError(tr("只能有一個輸出節點"))
    base = base or (node.get("ref") or node["type"]).rsplit("/", 1)[-1].replace(":", "_")
    parent = graph["nodes"].get(node.get("group") or "")
    if parent is not None and parent.get("vfx"):             # (a member of a VFX Node's group: "<group>/<name>", as the tree's other instances name theirs)
        n = 1
        while f"{base}{n}" in graph["nodes"] or f"{node['group']}/{base}{n}" in graph["nodes"]:
            n += 1
        nid = f"{node['group']}/{base}{n}"
    else:
        nid = new_node_id(graph, base)
    graph["nodes"][nid] = {**node, "x": float(x), "y": float(y)}
    if node["type"] == FILTER and node["ref"] == "builtin:nodes/str_format" and "value" not in node:
        from . import valuenodes                              # (格式化: the template it starts with is the node's own words from the first)
        graph["nodes"][nid]["value"] = valuenodes.FORMAT_START
    if node["type"] == FILTER and fx.get(node["ref"]).dynamic and not node.get("items"):
        graph["nodes"][nid]["items"] = dynamic.default_items(fx.get(node["ref"]).dynamic)      # (a Menu Switch starts with three options)
    return nid


def param_key(nid, name):
    return f"{nid}.{name}"


# -- nodes with items of their own (Menu Switch): node["items"] = [{"sock", "name"}], see dynamic.py ------------------------
def is_dynamic(node):
    return (is_vecop(node) and node.get("op") not in SINGLE_OPS + DUAL_OPS + NO_INPUT_OPS) or (node["type"] == FILTER and bool(fx.get(node["ref"]).dynamic))


def _items(node):
    if not node.get("items"):
        node["items"] = dynamic.default_items(fx.get(node["ref"]).dynamic)
    return node["items"]


def _swap_sockets(graph, nid, a, b):
    """Links into socket a of node nid go to b and the other way round."""
    oa, ob = dynamic.selected_output(a), dynamic.selected_output(b)
    for l in graph["links"]:
        if l["to"] == nid and l["socket"] in (a, b):
            l["socket"] = b if l["socket"] == a else a
        if l["from"] == nid and l.get("out") in (oa, ob):                   # (a Menu Switch's "this one is chosen" outputs go with their options too)
            l["out"] = ob if l["out"] == oa else oa


def _settle_items(graph, params, nid, old_names):
    """After the items of node nid changed: the first one is on "src", names stay clean and unique, the choice (and an effect
    parameter bound to it) follows the names (old_names: the names before, by item)."""
    node = graph["nodes"][nid]
    items = node["items"]
    if items and items[0]["sock"] != "src":
        first = items[0]["sock"]
        for it in items:
            if it["sock"] == "src":
                it["sock"] = first
        items[0]["sock"] = "src"
        _swap_sockets(graph, nid, first, "src")
    names = dynamic.unique(it["name"] for it in items)
    for it, n in zip(items, names):
        it["name"] = n
    key = param_key(nid, "choice")
    now = {id(it): it["name"] for it in items}
    was = params.get(key)
    if isinstance(was, str):                                    # (the choice follows its option's new name; a removed one: the first)
        sock = next((s for s, n in old_names.items() if n == was), None)
        params[key] = now.get(sock, items[0]["name"]) if sock else (was if was in now.values() else items[0]["name"])
    for l in graph["links"]:                                     # (an effect parameter bound to the choice has the same options)
        if l["to"] == nid and l["socket"] == PARAM + "choice" and l.get("out"):
            x = next((x for x in exposed(graph) if x["name"] == l["out"]), None)
            if x is not None:
                x["items"] = list(now.values())
                x["default"] = items[0]["name"]
                pk = expose_key(x["name"])
                v = params.get(pk)
                sock = next((s for s, n in old_names.items() if n == v), None)
                params[pk] = now.get(sock, items[0]["name"]) if sock else (v if v in x["items"] else items[0]["name"])


def add_item(graph, params, nid, name=None):
    """A new option at the end of node nid's items; returns its socket."""
    node = graph["nodes"][nid]
    if is_vecop(node):
        if node.get("op") in SINGLE_OPS + DUAL_OPS:
            raise GraphError(tr("這個節點的輸入是固定的"))
        items = vecop_items(node)
        node["items"] = items
        node["next_item"] = max(node.get("next_item", 0), len(items), *(int(it["sock"][1:]) for it in items)) + 1
        sock = f"v{node['next_item']}"
        items.append({"sock": sock})
        return sock
    if not is_dynamic(node):
        raise GraphError(tr("這個節點沒有選項"))
    items = _items(node)
    old = {id(it): it["name"] for it in items}
    node["next_item"] = max(node.get("next_item", 0), len(items) + 1, *(int(it["sock"][1:]) for it in items if it["sock"] != "src")) + 1
    sock = f"i{node['next_item']}"
    items.append({"sock": sock, "name": name or f"選項 {len(items) + 1}"})
    _settle_items(graph, params, nid, old)
    return sock


def rename_item(graph, params, nid, sock, name):
    node = graph["nodes"][nid]
    if is_vecop(node):
        raise GraphError(tr("矢量節點的輸入不用命名"))
    items = _items(node)
    old = {id(it): it["name"] for it in items}
    it = next((i for i in items if i["sock"] == sock), None)
    if it is None:
        raise GraphError(tr("找不到這個選項"))
    it["name"] = name
    _settle_items(graph, params, nid, old)


def remove_item(graph, params, nid, sock):
    node = graph["nodes"][nid]
    if is_vecop(node):
        items = vecop_items(node)
        if len(items) <= 2:
            raise GraphError(tr("矢量節點至少要有兩個輸入"))
        if not any(it["sock"] == sock for it in items):
            raise GraphError(tr("找不到這個輸入"))
        node["items"] = [it for it in items if it["sock"] != sock]
        graph["links"] = [l for l in graph["links"] if not (l["to"] == nid and l["socket"] == sock)]
        return
    items = _items(node)
    if len(items) <= 2:
        raise GraphError(tr("選單切換至少要有兩個選項"))
    old = {id(it): it["name"] for it in items}
    if not any(it["sock"] == sock for it in items):
        raise GraphError(tr("找不到這個選項"))
    node["items"] = [it for it in items if it["sock"] != sock]
    gone = dynamic.selected_output(sock)
    graph["links"] = [l for l in graph["links"] if not (l["to"] == nid and l["socket"] == sock) and not (l["from"] == nid and l.get("out") == gone)]
    _settle_items(graph, params, nid, old)


def move_item(graph, params, nid, sock, delta):
    node = graph["nodes"][nid]
    if is_vecop(node):
        items = node["items"] = vecop_items(node)
        i = next((k for k, it in enumerate(items) if it["sock"] == sock), None)
        if i is not None and 0 <= i + delta < len(items):
            items[i], items[i + delta] = items[i + delta], items[i]
        return
    items = _items(node)
    old = {id(it): it["name"] for it in items}
    i = next((k for k, it in enumerate(items) if it["sock"] == sock), None)
    if i is None or not 0 <= i + delta < len(items):
        return
    items[i], items[i + delta] = items[i + delta], items[i]
    _settle_items(graph, params, nid, old)


MAKE_LIST = "builtin:nodes/list_make"


def collapsible(node):
    """Whether node can be folded (H): a filter or drawn node shows only its outputs, its main inputs
    (ui/node_items.py: main_input) and those a link feeds. A 組成列表's one long
    socket, the group ports, a reroute, a frame and the effect's own 輸入 / 輸出 are drawn as they are."""
    return (node.get("type") == FILTER or is_drawn(node)) and not is_list_maker(node)


def is_list_maker(node):
    """Whether node is a 組成列表: its inputs are one socket that takes many links (each its own item, in order)."""
    return node is not None and node.get("type") == FILTER and node.get("ref") == MAKE_LIST


def list_links(graph, nid):
    """[(item socket, from, output)] of the links into 組成列表 nid, in the order of its items."""
    node = graph["nodes"][nid]
    into = {l["socket"]: l for l in graph["links"] if l["to"] == nid}
    return [(s, into[s]["from"], into[s].get("out") or "") for s, _n in dynamic.items_of(node, "list_make") if s in into]


def _list_set(graph, nid, sources):
    """組成列表 nid holds the links from `sources` [(from, output)], in that order: its items are made anew, one for each (two
    at least, as any node with inputs to add), the ones nothing is linked into gone."""
    node = graph["nodes"][nid]
    socks = ["src" if k == 0 else f"i{k + 1}" for k in range(max(2, len(sources)))]
    node["items"] = [{"sock": s, "name": f"選項 {k + 1}"} for k, s in enumerate(socks)]
    node["next_item"] = len(socks)
    graph["links"] = [l for l in graph["links"] if l["to"] != nid]
    for s, (src, out) in zip(socks, sources):
        connect(graph, src, nid, s, out or None)


def list_insert(graph, nid, src, out=None, at=None, old=None):
    """A link from output `out` of src let go on 組成列表 nid: a new item, the last one - or item number `at`. old: (node, socket)
    the link was picked up from, freed in the same step. Returns the item's socket."""
    if not is_list_maker(graph["nodes"].get(nid)):
        raise GraphError(tr("這個節點沒有選項"))
    if src == nid or src not in graph["nodes"]:
        raise GraphError(tr("找不到這個節點"))
    if old is not None:
        disconnect(graph, old[0], old[1])
    now = [(a, o) for _s, a, o in list_links(graph, nid)]
    k = len(now) if at is None else min(max(int(at), 0), len(now))
    now.insert(k, (src, out or ""))
    _list_set(graph, nid, now)
    return "src" if k == 0 else f"i{k + 1}"


def list_place(graph, nid, sock, at):
    """The item on socket `sock` of 組成列表 nid goes to place `at` (from 0) among the linked ones."""
    if not is_list_maker(graph["nodes"].get(nid)):
        raise GraphError(tr("這個節點沒有選項"))
    held = list_links(graph, nid)
    i = next((k for k, (s, _a, _o) in enumerate(held) if s == sock), None)
    if i is None:
        raise GraphError(tr("找不到這個選項"))
    now = [(a, o) for _s, a, o in held]
    it = now.pop(i)
    now.insert(min(max(int(at), 0), len(now)), it)
    _list_set(graph, nid, now)


def default_params(graph):
    """{"<node>.<param>": default} of every filter node of the graph, and of the effect's own parameters."""
    out = {expose_key(x["name"]): exposed_default(x) for x in exposed(graph)}
    for nid, n in graph["nodes"].items():
        if n["type"] == FILTER:
            out.update({param_key(nid, k): v for k, v in fx.default_params(fx.for_node(n)).items()})
        elif is_drawn(n):
            out.update({param_key(nid, k): v for k, v in fx.default_params(node_def(n)).items()})
    return out


# -- shape nodes made from the built-in shapes (assets.py): node["asset"] = {"key": preset, "family": ...} ----------
ASSET_SKIP = ("w", "h", "paths", "fill_image", "stroke_image", "stops", "fill_stops", "stroke_stops")   # (size: the node's frame; pictures: its inputs; gradients: made with nodes)
PLACE = (("cx", "位置 X", -2.0, 2.0, 0.0), ("cy", "位置 Y", -2.0, 2.0, 0.0),
         ("anchor_x", "錨點 X", -1.0, 1.0, 0.0), ("anchor_y", "錨點 Y", -1.0, 1.0, 0.0), ("w", "寬", 0.01, 4.0, 1.0),
         ("h", "高", 0.01, 4.0, 1.0), ("rotation", "旋轉 °", -360.0, 360.0, 0.0),
         ("fit", "寬高比 寬/高（0＝拉伸）", 0.0, 10.0, 0.0))   # where a source sits on the clip (the source's own fields)


def place_params():
    """The Params of where a shape node sits (position, size as fractions of the clip, rotation): sockets like any, fed by
    parameters of the effect; their values are the source's (what the preview's handles move)."""
    out = []
    for name, label, lo, hi, default in PLACE:
        q = fx.Param(name, "float", default, lo, hi, label)
        q.place = True
        out.append(q)
    return out
_asset_defs = {}


def particle_node(ident):
    """The 粒子系統 node a 粒子 setting of 基礎物件 > 內建 (assets.ident, or its preset key "particle.…") starts as, else None."""
    parsed = assets.parse(ident) if str(ident).startswith(assets.PREFIX) else ((assets.get(ident),) if assets.get(ident) else None)
    if not parsed or parsed[0].cat != "particle":
        return None
    return {"type": FILTER, "ref": fx.BUILTIN + assets.PT_FILE, "set": assets.particle_values(parsed[0].key.split(".", 1)[1])}


def is_asset(node):
    return node.get("type") == SOURCE and node.get("kind") == "shape" and bool((node.get("asset") or {}).get("key"))


DRAWN = "path.pen"                                 # (the 路徑 node: what the pen and the pencil drew in it is its source's "paths")


def is_drawn_path(node):
    """Whether node is a 路徑: a shape node of paths drawn on the preview (its source's "paths", across its frame 0 - 1, y down)."""
    return is_asset(node) and node["asset"]["key"] == DRAWN


def drawn_parts(src):
    """The parts of a 路徑 node's source that are something: two points or more."""
    return [s for s in src.get("paths") or [] if len(s.get("nodes") or ()) >= 2]


def asset_groups(family):
    """([own fields], [fill fields], [stroke fields]) a shape of this family can be edited by."""
    fields = [f for f in assets.fields_of(family) if f not in ASSET_SKIP]
    fill = [f for f in fields if f.startswith("fill_")]
    stroke = [f for f in fields if f.startswith("stroke_") and f != "stroke_on"] + [f for f in ("stroke", "join") if f in fields]
    stroke = [f for f in fields if f in stroke]
    main = [f for f in fields if f not in fill and f not in stroke]
    return main, fill, stroke


def asset_def(node):
    """FilterDef standing for shape node `node`: the shape's fields as parameters (the numbers, colours, choices
    and switches; the size is the node's frame, set where it sits)."""
    a = node["asset"]
    key = (a["key"], a.get("family"))
    hit = _asset_defs.get(key)
    if hit is not None:
        return hit
    preset = assets.get(a["key"])
    base = assets.make(preset, "#ffffff", "#000000", 1920, 1080) if preset else {}
    if a["key"] == DRAWN:                          # (a line to start with, as one the pen draws is: white, round)
        base.update(fill=False, stroke_on=True, stroke_align="center", join="round", stroke_line_cap="round", stroke_color="#ffffff")
    family = base.get("family") or a.get("family") or "rect"
    main, fill, stroke = asset_groups(family)
    params, panels = [], []
    for names, panel in ((main, None), (fill, "填充"), (stroke, "外框")):
        if panel and names:
            panels.append((panel, True))
        for f in names:
            info = assets.FIELD_INFO[f]
            default = base.get(f, assets._DEFAULTS.get(f))
            if info[1] == "number":
                q = fx.Param(f, "float", float(default if default is not None else 0.0), info[2], info[3], info[0])
            elif info[1] == "color":
                q = fx.Param(f, "color", list(assets.to_rgba(default)), label=info[0])
            elif info[1] == "toggle":
                q = fx.Param(f, "bool", bool(default), label=info[0])
            elif info[1] == "choice":
                items = [n for n, _ in info[2]]
                label = next((n for n, v in info[2] if v == default), items[0])
                q = fx.Param(f, "menu", label, label=info[0], items=items)
            else:
                continue
            q.panel = panel
            params.append(q)
    out = fx.FilterDef("asset:" + a["key"], preset.name if preset else "形狀", "", params, "形狀", "", panels=panels)
    _asset_defs[key] = out
    return out


# -- vector nodes (矢量): 相加 puts the outlines of its inputs one over the other, 布林 combines them by an operation. A source node
# of kind "vector" (node["op"]: "add" | "boolean"); its inputs are the sockets of node["items"] ("v1", "v2"...), each taking the outline of
# a shape, a text, an SVG file or another vector node (vector.py; the picture of the node is its outlines drawn) ---------------------------
VECTOR = "vector"
VECOPS = (("add", "相加"), ("boolean", "布林運算"), ("rotate", "旋轉"), ("move", "移動"), ("scale", "縮放"), ("trim", "修剪路徑"),
          ("points", "沿路徑取點"), ("instance", "放實例到點上"),
          ("appearance", "設定外觀"), ("offset", "路徑偏移"), ("outline", "轉成輪廓"), ("round", "圓角"), ("reverse", "反向"),
          ("mirror", "鏡像"), ("array", "陣列"), ("wave", "波浪"), ("noise", "雜訊位移"), ("twist", "扭轉"), ("bulge", "膨脹／捏縮"), ("stagger", "逐項動起來"), ("random", "隨機分組"), ("connect", "取點連線"), ("vertices", "路徑的點"), ("movepoints", "移動點"),
          ("simplify", "簡化路徑"), ("taper", "錐形線"), ("gradline", "漸變描邊"), ("inked", "變化線"), ("bend", "沿路徑變形"),
          ("scatter", "面積內取點"), ("grid", "網格取點"), ("ripple", "多重輪廓"), ("measure", "路徑量測"), ("iterate", "疊代"),
          ("loop_in", "迴圈起點"), ("loop_out", "迴圈終點"), ("iteration", "迴圈次數"), ("line", "線"),
          ("for_in", "迴圈輸入"), ("for_out", "迴圈輸出"), ("pick_point", "取第幾個點"), ("point_count", "取點數量"),
          ("subdivide", "增加錨點"), ("smooth", "平滑路徑"), ("zigzag", "鋸齒狀"), ("warp", "彎曲變形效果"), ("freedistort", "自由扭曲"),
          ("blend", "混合形狀"), ("morph", "形狀補間"), ("scribble", "塗鴉"), ("dash", "虛線外框"), ("arrow", "箭頭端點"), ("spiral", "螺旋線"),
          ("pathfinder", "路徑管理員"), ("tile", "平鋪"), ("slice", "隨機切片"), ("carry", "沿線移動碎片"))
SINGLE_OPS = ("rotate", "move", "scale", "trim", "points", "appearance", "offset", "outline", "round", "reverse", "mirror", "array",
              "wave", "noise", "twist", "bulge", "stagger", "random", "connect", "vertices", "movepoints", "simplify", "taper", "gradline", "inked", "scatter", "grid", "ripple", "measure", "iterate", "loop_in", "loop_out", "iteration",
              "for_in", "for_out", "pick_point", "point_count",
              "subdivide", "smooth", "zigzag", "warp", "freedistort", "scribble", "dash", "arrow", "pathfinder", "slice")
MORE_OPS = SINGLE_OPS[5:]                                    # (the path nodes after 修剪路徑 / 沿路徑取點: render.path_effect)
DUAL_OPS = ("instance", "bend", "blend", "morph", "tile", "carry")
SINGLE_LABELS = {"loop_in": N_("起始"), "loop_out": N_("每一次做完的結果"), "for_in": N_("輸入"), "for_out": N_("結果"),
                 "pick_point": N_("點"), "point_count": N_("點")}
ZONE_OUTPUTS = {"loop_in": (("", N_("形狀")), ("index", N_("第幾次"))),
                "for_in": (("", N_("輸入")), ("prev", N_("上一次的輸出")), ("index", N_("第幾次")))}     # (path zone inputs)
DUAL_LABELS = {"instance": (N_("取到的點"), N_("形狀")), "bend": (N_("形狀"), N_("路徑")), "blend": (N_("起點形狀"), N_("終點形狀")),
               "morph": (N_("起點形狀"), N_("終點形狀")), "tile": (N_("圖案"), N_("鋪滿的範圍")), "carry": (N_("碎片"), N_("線或圖片"))}                                    # the vector nodes with two inputs of their own: the points, the shape                    # the vector nodes that change one vector (the others take many)
ROTATE_ABOUT = ("自己的中心", "畫面中心", "錨點")          # (錨點: the anchor of the object the outlines came from)
MEASURE_WHATS = ("長度", "面積", "寬", "高", "中心 X", "中心 Y", "點數", "輪廓數", "起點 X", "起點 Y", "終點 X", "終點 Y")
SPLITS = ("照原本的各個輪廓", "每個字／形狀", "每個詞", "每一行")      # (逐項動起來's choices: vector.SPLITS the same)
KEEP_JOIN = "照原本的"
JOINS = ("尖角", "圓角", "斜角")
MIRROR_AXES = ("左右", "上下", "上下左右")
BOOLEAN_OPS = (("聯集", "union"), ("差集", "subtract"), ("交集", "intersect"), ("排除", "xor"))
WARPS = ("弧形", "下弧形", "上弧形", "拱形", "凸出", "旗形", "波浪形", "魚形", "上升", "魚眼", "膨脹", "擠壓", "扭轉")      # (vector.WARPS the same)
SOLID = "實線"
DASH_STYLES = ("虛線", "點線", "點劃線")                                                                    # (vector.DASH_STYLES)
ARROWS = tuple(n for n, _k in dashes.MARKERS)                                                            # (vector.ARROWS)
PATHFINDERS = ("切成每一塊", "剪除後方", "合併同色", "裁切", "減去後方", "減去前方", "全部合成一個")                  # (vector.PATHFINDERS)
STROKE_SIDES = (("內側", "inside"), ("置中", "center"), ("外側", "outside"))                                    # (vector.Layer.align)
TILINGS = ("方格", "磚塊（橫排錯開）", "磚塊（直排錯開）", "六角（橫排）", "六角（直排）", "三角（一正一倒）")          # (vector.TILINGS)
TILE_FLIPS = ("不翻", "左右", "上下", "左右和上下")                                                         # (vector.TILE_FLIPS)
TILE_EDGES = ("沿範圍裁切", "碰到的整塊留著", "只留完整的")                                                  # (vector.TILE_EDGES)
SLICE_CUTS = ("直線亂切", "碎玻璃", "曲線亂切")                                                                # (slices.CUTS)
CARRY_WAYS = ("沿著線", "單一方向", "往線的兩側推開", "被線吸過去")                                              # (slices.WAYS)
PICTURE_OPS = ("slice", "carry")                                                                      # path nodes that take any picture too, as its frame filled with it
_vecop_defs = {}


def _iterate_params():
    """疊代's parameters: how many maps and rounds, then a scale, a turn and a place for each map (a map shows while there are that many)."""
    out = [fx.Param("count", "int", 3, 1, 4, "份數（幾種複製）"), fx.Param("depth", "int", 3, 0, 10, "次數"),
           fx.Param("keep", "bool", False, label="每一次都留著")]
    defaults = [(50.0, 0.0, -25.0, 25.0), (50.0, 0.0, 25.0, 25.0), (50.0, 0.0, 0.0, -25.0), (50.0, 0.0, 0.0, 0.0)]
    for j, (sc, deg, x, y) in enumerate(defaults, 1):
        q = [fx.Param(f"scale{j}", "float", sc, 0.0, 1000.0, f"縮放 {j} %"), fx.Param(f"turn{j}", "float", deg, -3600.0, 3600.0, f"轉 {j} °"),
             fx.Param(f"x{j}", "float", x, -1000.0, 1000.0, f"位置 {j} X %（形狀寬）"), fx.Param(f"y{j}", "float", y, -1000.0, 1000.0, f"位置 {j} Y %（形狀高）")]
        if j > 1:
            for p in q:
                p.show = [("count", False, [str(n) for n in range(j, 5)])]
        out += q
    return out


def _dash_params():
    """設定外觀's settings of a dashed line, shown while its 線型 is one (the 長度 of a dotted line's dots is their width)."""
    out = [fx.Param("dash_len", "float", 24.0, 0.1, 10000.0, "長度 px"), fx.Param("dash_gap", "float", 16.0, 0.0, 10000.0, "間隔 px"),
           fx.Param("dash_offset", "float", 0.0, -100000.0, 100000.0, "位移 px"), fx.Param("dash_round", "bool", True, label="圓頭")]
    for p in out:
        p.show = [("line", False, [n for n in DASH_STYLES if p.name != "dash_len" or n != "點線"])]
    return out


def _shown_for(p, name, *choices, but=False):
    """Parameter p, whose row shows only while menu `name` is one of choices (but: none of them)."""
    p.show = [(name, but, list(choices))]
    return p


def _for_lines(p):
    """Parameter p of 沿線移動碎片, whose row shows only while lines, not a picture, say what moves (as_used)."""
    p.show = p.show + [("by", True, ["picture"])]
    return p


def _hidden(p):
    """Parameter p that a node keeps but never shows a row for (what a drag on the preview wrote)."""
    p.show = [("edits", False, ["\x00"])]
    p.kept = True
    return p


def is_vecop(node):
    return node.get("type") == SOURCE and node.get("kind") == VECTOR


NUMBER_OPS = ("measure", "iteration", "point_count")              # the vector nodes that give a number, not an outline
NO_INPUT_OPS = ("iteration", "line", "spiral")


def is_number_node(node):
    """Whether node gives a number worked out on the CPU: an LFO, or a vector node that gives one (路徑量測, 迴圈次數)."""
    return node.get("type") == LFO or (is_vecop(node) and node.get("op") in NUMBER_OPS)


def number_output(node, out=""):
    """Whether output `out` of node gives a whole number / number, not a picture or outline: a number node's, a path zone input's
    第幾次 (and an old one's), a loop / index node's 第幾次 / 索引 / 總數."""
    if is_number_node(node):
        return True
    if is_vecop(node) and node.get("op") in ZONE_OUTPUTS:
        return out in ("index", "total")
    return node.get("type") == FILTER and node.get("ref") in ("builtin:nodes/loop_input", "builtin:nodes/index") and out in ("index", "total")


def is_measure(node):
    """Whether node is a 路徑量測: a vector node that gives a number (of the outlines linked into it), not an outline."""
    return is_vecop(node) and node.get("op") == "measure"


def cuts_picture(graph):
    """Whether a path node of graph (PICTURE_OPS) is given a picture that is worked out in the graph, not a source node's."""
    nodes = graph.get("nodes") or {}
    asks = [i for i, n in nodes.items() if is_vecop(n) and n.get("op") in PICTURE_OPS]
    if not asks:
        return False
    into = {(l["to"], l["socket"]): l["from"] for l in graph.get("links") or []}
    for (to, sock), f in into.items():
        if to not in asks or sock.startswith(PARAM):
            continue
        seen = set()
        while f in nodes and nodes[f]["type"] == REROUTE and f not in seen:
            seen.add(f)
            f = into.get((f, "src"))
        if f in nodes and nodes[f]["type"] in (INPUT, FILTER):
            return True
    return False


def carried_by(graph, svgs=()):
    """{沿線移動碎片 node: "picture" or "unsure"}: what its 線或圖片 is, where that is a picture (it moves one way then, whatever 往哪動
    says: slices.moved), or where it went through nodes that may have kept a picture or not. Not there: lines. svgs: the picture sources
    whose file is an SVG, which are lines."""
    asks = [i for i, n in (graph.get("nodes") or {}).items() if is_vecop(n) and n.get("op") == "carry"]
    if not asks:
        return {}
    from . import kinds, validate
    graph = flatten(graph)                                      # (one in a group is given what is linked into the group)
    nodes, read = graph["nodes"], validate.reader(graph)
    media = lambda i, n: n.get("type") == SOURCE and n.get("kind") in ("image", "video", "compound", "track") and i not in svgs      # noqa: E731
    out = {}
    for nid in asks:
        f = read.feed.get((nid, vecop_sockets(nodes[nid])[1]))
        src = read.source(*f) if f else None
        if src is None:
            continue
        at, sock = src
        if media(at, nodes.get(at) or {}) or not (sock.kind == kinds.OUTLINE or sock.outline):
            out[nid] = "picture"
            continue
        todo, seen = [f[0]], set()
        while todo:                                             # (anything a picture may have come from)
            i = todo.pop()
            if i in seen:
                continue
            seen.add(i)
            node = nodes.get(i) or {}
            if media(i, node) or node.get("type") in (INPUT, FILTER, GROUP):
                out[nid] = "unsure"
                break
            todo += [g for g, _o in read.into.get(i, ())]
    return out


def as_used(named, by):
    """fx.named() values of a node as its rows go by, `by` being what carried_by() says of it: with a picture there is one direction; not
    sure, every row that may count shows."""
    return dict(named, by=by, way=CARRY_WAYS[1] if by == "picture" else "?") if by else named


def vecop_items(node):
    """[{"sock"}] the inputs of a vector node (two to start with)."""
    if node.get("op") in NO_INPUT_OPS:
        return []
    return node.get("items") or ([{"sock": "v1"}] if node.get("op") in SINGLE_OPS else [{"sock": "v1"}, {"sock": "v2"}])


def vecop_sockets(node):
    return [it["sock"] for it in vecop_items(node)]


def vecop_def(node):
    """FilterDef standing for a vector node: 布林's operation as its only parameter."""
    op = node.get("op", "add")
    hit = _vecop_defs.get(op)
    if hit is None:
        shift = fx.Param("shift", "float", 50.0, -100.0, 100.0, "錯開 %")            # (平鋪: only bricks are pushed by a number)
        shift.show = [("layout", False, [TILINGS[1], TILINGS[2]])]
        params = {"boolean": [fx.Param("operation", "menu", BOOLEAN_OPS[0][0], label="運算", items=[n for n, _ in BOOLEAN_OPS])],
                  "rotate": [fx.Param("angle", "float", 0.0, -3600.0, 3600.0, "角度 °"),
                             fx.Param("about", "menu", ROTATE_ABOUT[0], label="繞著", items=list(ROTATE_ABOUT))],
                  "line": [fx.Param("length", "float", 400.0, 0.0, 100000.0, "長度 px"), fx.Param("angle", "float", 0.0, -3600.0, 3600.0, "旋轉 °"),
                           fx.Param("color", "color", [1.0, 1.0, 1.0, 1.0], label="顏色"), fx.Param("width", "float", 8.0, 0.0, 10000.0, "寬度 px")],
                  "move": [fx.Param("offset", "vec2", [0.0, 0.0], -10000.0, 10000.0, "位移（px）")],
                  "trim": [fx.Param("start", "float", 0.0, 0.0, 100.0, "開始 %"), fx.Param("end", "float", 100.0, 0.0, 100.0, "結束 %"),
                           fx.Param("offset", "float", 0.0, -10000.0, 10000.0, "位移 %（封閉的路徑繞一圈）"),
                           fx.Param("width", "float", 0.0, 0.0, 1000.0, "線寬 px（0：照原本的）")],
                  "points": [fx.Param("count", "int", 10, 1, 2000, "點數"), fx.Param("start", "float", 0.0, 0.0, 100.0, "開始 %"),
                             fx.Param("end", "float", 100.0, 0.0, 100.0, "結束 %"), fx.Param("size", "float", 12.0, 0.1, 1000.0, "點大小 px"),
                             fx.Param("spacing", "float", 0.0, 0.0, 10000.0, "間距 px（0：用點數）")],
                  "instance": [fx.Param("follow", "bool", True, label="跟著切線轉"), fx.Param("scale", "float", 100.0, 0.01, 10000.0, "縮放 %"),
                               fx.Param("rotate", "float", 0.0, -3600.0, 3600.0, "再轉 °")],
                  "appearance": [fx.Param("fill_on", "bool", False, label="改填色"), fx.Param("fill", "color", [1.0, 1.0, 1.0, 1.0], label="填色"),
                                 fx.Param("stroke_on", "bool", False, label="改外框"), fx.Param("stroke", "color", [1.0, 1.0, 1.0, 1.0], label="外框色"),
                                 fx.Param("width", "float", -1.0, -1.0, 1000.0, "外框寬 px（-1：照原本的）"),
                                 fx.Param("join", "menu", KEEP_JOIN, label="轉角", items=[KEEP_JOIN] + list(JOINS)),
                                 fx.Param("align", "menu", KEEP_JOIN, label="外框位置", items=[KEEP_JOIN] + [n for n, _k in STROKE_SIDES]),
                                 fx.Param("cap", "menu", KEEP_JOIN, label="線條端點", items=[KEEP_JOIN] + [n for n, _k in dashes.LINE_CAPS]),
                                 fx.Param("line", "menu", KEEP_JOIN, label="線型", items=[KEEP_JOIN, SOLID] + list(DASH_STYLES))] + _dash_params(),
                  "offset": [fx.Param("distance", "float", 10.0, -10000.0, 10000.0, "距離 px（負的：縮小）"),
                             fx.Param("join", "menu", JOINS[1], label="轉角", items=list(JOINS))],
                  "outline": [fx.Param("width", "float", 0.0, 0.0, 1000.0, "線寬 px（0：照原本的）"),
                              fx.Param("join", "menu", JOINS[1], label="轉角", items=list(JOINS)), fx.Param("keep_fill", "bool", False, label="留著填色")],
                  "round": [fx.Param("radius", "float", 20.0, 0.0, 10000.0, "半徑 px"), fx.Param("sel_from", "float", 0.0, 0.0, 100.0, "作用範圍 從 %"),
                            fx.Param("sel_to", "float", 100.0, 0.0, 100.0, "作用範圍 到 %")],
                  "mirror": [fx.Param("axis", "menu", MIRROR_AXES[0], label="方向", items=list(MIRROR_AXES)),
                             fx.Param("about", "menu", ROTATE_ABOUT[0], label="以此為中心", items=list(ROTATE_ABOUT)),
                             fx.Param("keep", "bool", True, label="留著原本的")],
                  "array": [fx.Param("count", "int", 5, 1, 1000, "份數"), fx.Param("offset", "vec2", [60.0, 0.0], -10000.0, 10000.0, "每份位移（px）"),
                            fx.Param("angle", "float", 0.0, -3600.0, 3600.0, "每份轉 °"),
                            fx.Param("scale", "float", 100.0, 0.01, 10000.0, "每份縮放 %")],
                  "wave": [fx.Param("amplitude", "float", 10.0, -1000.0, 1000.0, "高度 px"), fx.Param("wavelength", "float", 60.0, 1.0, 10000.0, "波長 px"),
                           fx.Param("phase", "float", 0.0, -36000.0, 36000.0, "相位 °"), fx.Param("sel_from", "float", 0.0, 0.0, 100.0, "作用範圍 從 %"), fx.Param("sel_to", "float", 100.0, 0.0, 100.0, "作用範圍 到 %"),
                           fx.Param("sel_soft", "float", 0.0, 0.0, 100.0, "邊緣柔化 %")],
                  "noise": [fx.Param("amount", "float", 10.0, -1000.0, 1000.0, "強度 px"), fx.Param("size", "float", 80.0, 1.0, 10000.0, "雜訊大小 px"),
                            fx.Param("seed", "int", 0, 0, 100000, "種子"), fx.Param("phase", "float", 0.0, -10000.0, 10000.0, "移動"), fx.Param("sel_from", "float", 0.0, 0.0, 100.0, "作用範圍 從 %"), fx.Param("sel_to", "float", 100.0, 0.0, 100.0, "作用範圍 到 %"),
                           fx.Param("sel_soft", "float", 0.0, 0.0, 100.0, "邊緣柔化 %")],
                  "twist": [fx.Param("angle", "float", 90.0, -3600.0, 3600.0, "角度 °（中心轉多少）"), fx.Param("reach", "float", 0.0, 0.0, 100000.0, "範圍 px（0：自己的一半大）"),
                            fx.Param("offset", "vec2", [0.0, 0.0], -10000.0, 10000.0, "中心位移（px）"),
                            fx.Param("about", "menu", ROTATE_ABOUT[0], label="以此為中心", items=list(ROTATE_ABOUT))],
                  "bulge": [fx.Param("amount", "float", 50.0, -200.0, 200.0, "強度 %（正的：膨脹，負的：捏縮）"),
                            fx.Param("offset", "vec2", [0.0, 0.0], -10000.0, 10000.0, "中心位移（px）"),
                            fx.Param("about", "menu", ROTATE_ABOUT[0], label="以此為中心", items=list(ROTATE_ABOUT))],
                  "stagger": [fx.Param("split", "menu", SPLITS[1], label="拆成", items=list(SPLITS)),
                              fx.Param("progress", "float", 50.0, 0.0, 100.0, "進度 %（0：全在起點，100：全到位）"),
                              fx.Param("spread", "float", 80.0, 0.0, 1000.0, "錯開 %（一項接一項）"),
                              fx.Param("move", "vec2", [0.0, -60.0], -10000.0, 10000.0, "起點位移（px）"),
                              fx.Param("turn", "float", 0.0, -3600.0, 3600.0, "起點轉 °"),
                              fx.Param("scale", "float", 100.0, 0.0, 10000.0, "起點縮放 %"),
                              fx.Param("opacity", "float", 0.0, 0.0, 100.0, "起點透明度 %"),
                              fx.Param("random", "float", 0.0, 0.0, 10000.0, "隨機位移 px"), fx.Param("seed", "int", 0, 0, 100000, "種子"),
                              fx.Param("reverse", "bool", False, label="從最後一項開始")],
                  "random": [fx.Param("split", "menu", SPLITS[1], label="拆成", items=list(SPLITS)), fx.Param("seed", "int", 0, 0, 100000, "種子"),
                             fx.Param("move", "vec2", [0.0, 0.0], 0.0, 10000.0, "位移 ± px"), fx.Param("turn", "float", 0.0, 0.0, 3600.0, "旋轉 ± °"),
                             fx.Param("scale", "float", 0.0, 0.0, 100.0, "縮放 ± %"), fx.Param("opacity", "float", 100.0, 0.0, 100.0, "最低透明度 %"),
                             fx.Param("hue", "float", 0.0, 0.0, 360.0, "色相 ± °"), fx.Param("light", "float", 0.0, 0.0, 100.0, "明度 ± %")],
                  "vertices": [fx.Param("size", "float", 12.0, 0.1, 1000.0, "點大小 px"), fx.Param("handles", "bool", False, label="也取曲線的把手")],
                  "simplify": [fx.Param("tolerance", "float", 2.0, 0.0, 1000.0, "容許誤差 px")],
                  "taper": [fx.Param("start", "float", 20.0, 0.0, 1000.0, "起點線寬 px"), fx.Param("end", "float", 0.0, 0.0, 1000.0, "終點線寬 px"),
                            fx.Param("profile", "curve", [0.33, 0.33, 0.67, 0.67], label="漸變曲線")],
                  "gradline": [fx.Param("color1", "color", [1.0, 0.5, 0.0, 1.0], label="起點色"), fx.Param("color2", "color", [0.0, 0.5, 1.0, 1.0], label="終點色"),
                               fx.Param("width", "float", 12.0, 0.1, 1000.0, "線寬 px"), fx.Param("steps", "int", 40, 1, 400, "分段數")],
                  "inked": [fx.Param("w0", "float", 2.0, 0.0, 1000.0, "起點線寬 px"), fx.Param("wmid", "float", 24.0, 0.0, 1000.0, "中間線寬 px"),
                            fx.Param("w1", "float", 0.0, 0.0, 1000.0, "終點線寬 px"), fx.Param("peak", "float", 40.0, 0.0, 100.0, "中間在哪裡 %"),
                            fx.Param("color1", "color", [1.0, 0.5, 0.0, 1.0], label="起點色"), fx.Param("colormid", "color", [1.0, 0.9, 0.3, 1.0], label="中間色"),
                            fx.Param("color2", "color", [0.0, 0.5, 1.0, 1.0], label="終點色"), fx.Param("steps", "int", 40, 1, 400, "分段數"),
                            fx.Param("shift", "float", 0.0, -10000.0, 10000.0, "沿著位移 %"), fx.Param("ease", "bool", True, label="粗細平滑變化")],
                  "bend": [fx.Param("stretch", "bool", True, label="拉伸到路徑長度"), fx.Param("offset", "float", 0.0, -10000.0, 10000.0, "沿著位移 %"),
                           fx.Param("shift", "float", 0.0, -10000.0, 10000.0, "垂直位移 px")],
                  "scatter": [fx.Param("count", "int", 30, 1, 5000, "點數"), fx.Param("seed", "int", 0, 0, 100000, "種子"),
                              fx.Param("gap", "float", 0.0, 0.0, 10000.0, "最小間距 px"), fx.Param("size", "float", 12.0, 0.1, 1000.0, "點大小 px")],
                  "grid": [fx.Param("dx", "float", 60.0, 0.5, 10000.0, "水平間距 px"), fx.Param("dy", "float", 60.0, 0.5, 10000.0, "垂直間距 px"),
                           fx.Param("angle", "float", 0.0, -3600.0, 3600.0, "網格轉 °"), fx.Param("inside", "bool", True, label="只取輪廓裡面的"),
                           fx.Param("size", "float", 12.0, 0.1, 1000.0, "點大小 px")],
                  "ripple": [fx.Param("count", "int", 5, 1, 200, "圈數"), fx.Param("step", "float", 20.0, -10000.0, 10000.0, "每圈距離 px（負的：往內）"),
                             fx.Param("width", "float", 3.0, 0.1, 1000.0, "線寬 px"), fx.Param("join", "menu", JOINS[1], label="轉角", items=list(JOINS))],
                  "measure": [fx.Param("what", "menu", MEASURE_WHATS[0], label="量什麼", items=list(MEASURE_WHATS)),
                              fx.Param("split", "menu", SPLITS[0], label="拆成", items=list(SPLITS)),
                              fx.Param("index", "int", 0, 0, 100000, "第幾項（0：全部加起來）")],
                  "iterate": _iterate_params(),
                  "loop_in": [fx.Param("count", "int", 5, 0, 200, "次數")],
                  "loop_out": [fx.Param("keep", "bool", False, label="每一次都留著")],
                  "for_in": [fx.Param("count", "int", 5, 0, 200, "次數")],
                  "pick_point": [fx.Param("index", "int", 0, -100000, 100000, "第幾個（從 0 開始，負的從最後數）"),
                                 fx.Param("wrap", "bool", False, label="超過就從頭再數")],
                  "connect": [fx.Param("closed", "bool", False, label="封閉（接回第一點）"), fx.Param("width", "float", 4.0, 0.1, 1000.0, "線寬 px"),
                              fx.Param("smooth", "float", 0.0, 0.0, 100.0, "平滑 %（0：直線）"), fx.Param("fill", "bool", False, label="填滿")],
                  "movepoints": [fx.Param("offset", "vec2", [0.0, 0.0], -10000.0, 10000.0, "位移（px）"),
                                 fx.Param("amount", "float", 0.0, -1000.0, 1000.0, "雜訊強度 px"), fx.Param("size", "float", 80.0, 1.0, 10000.0, "雜訊大小 px"),
                                 fx.Param("seed", "int", 0, 0, 100000, "種子"), fx.Param("phase", "float", 0.0, -10000.0, 10000.0, "移動"),
                                 fx.Param("sel_from", "float", 0.0, 0.0, 100.0, "作用範圍 從 %"), fx.Param("sel_to", "float", 100.0, 0.0, 100.0, "作用範圍 到 %"),
                                 _hidden(fx.Param("edits", "float", [], -1e9, 1e9, "手動拖的點"))],
                  "subdivide": [fx.Param("times", "int", 1, 0, 6, "次數（每次點數加倍）")],
                  "smooth": [fx.Param("amount", "float", 100.0, 0.0, 200.0, "平滑 %")],
                  "zigzag": [fx.Param("size", "float", 10.0, -1000.0, 1000.0, "大小 px"), fx.Param("ridges", "int", 4, 0, 200, "每段幾個起伏"),
                             fx.Param("spacing", "float", 0.0, 0.0, 10000.0, "間距 px（0：用每段幾個）"), fx.Param("smooth", "bool", False, label="平滑（圓的起伏）"),
                             fx.Param("phase", "float", 0.0, -100000.0, 100000.0, "沿著位移 %")],
                  "warp": [fx.Param("style", "menu", WARPS[0], label="樣式", items=list(WARPS)), fx.Param("bend", "float", 50.0, -100.0, 100.0, "彎曲 %"),
                           fx.Param("hdist", "float", 0.0, -100.0, 100.0, "水平透視 %"), fx.Param("vdist", "float", 0.0, -100.0, 100.0, "垂直透視 %"),
                           fx.Param("vertical", "bool", False, label="上下方向"), fx.Param("phase", "float", 0.0, -36000.0, 36000.0, "相位 °（旗形、波浪形）")],
                  "freedistort": [fx.Param("tl", "vec2", [0.0, 0.0], -10000.0, 10000.0, "左上角位移（px）"),
                                  fx.Param("tr", "vec2", [0.0, 0.0], -10000.0, 10000.0, "右上角位移（px）"),
                                  fx.Param("br", "vec2", [0.0, 0.0], -10000.0, 10000.0, "右下角位移（px）"),
                                  fx.Param("bl", "vec2", [0.0, 0.0], -10000.0, 10000.0, "左下角位移（px）")],
                  "blend": [fx.Param("steps", "int", 5, 0, 500, "中間幾個"), fx.Param("ends", "bool", True, label="包含兩端的形狀"),
                            fx.Param("ease", "float", 0.0, 0.0, 100.0, "往兩端擠 %")],
                  "morph": [fx.Param("amount", "float", 50.0, 0.0, 100.0, "比例 %")],
                  "scribble": [fx.Param("angle", "float", 30.0, -3600.0, 3600.0, "角度 °"), fx.Param("spacing", "float", 8.0, 0.5, 1000.0, "間距 px"),
                               fx.Param("width", "float", 2.0, 0.1, 1000.0, "線寬 px"), fx.Param("overlap", "float", 2.0, -1000.0, 1000.0, "超出邊緣 px"),
                               fx.Param("jitter", "float", 20.0, 0.0, 300.0, "抖動 %"), fx.Param("curvy", "float", 30.0, 0.0, 100.0, "轉彎圓滑 %"),
                               fx.Param("seed", "int", 0, 0, 100000, "種子"), fx.Param("phase", "float", 0.0, -100000.0, 100000.0, "抖動變化")],
                  "dash": [fx.Param("style", "menu", DASH_STYLES[0], label="樣式", items=list(DASH_STYLES)),
                           fx.Param("length", "float", 24.0, 0.1, 10000.0, "長度 px"), fx.Param("gap", "float", 16.0, 0.0, 10000.0, "間隔 px"),
                           fx.Param("offset", "float", 0.0, -100000.0, 100000.0, "位移 px"), fx.Param("round", "bool", True, label="圓頭"),
                           fx.Param("width", "float", 0.0, 0.0, 1000.0, "線寬 px（0：照原本的）"), fx.Param("keep_fill", "bool", False, label="留著填色")],
                  "arrow": [fx.Param("start", "menu", ARROWS[0], label="起點", items=list(ARROWS)), fx.Param("end", "menu", ARROWS[1], label="終點", items=list(ARROWS)),
                            fx.Param("size", "float", 100.0, 1.0, 1000.0, "起點大小 %"),
                            fx.Param("end_size", "float", 100.0, 1.0, 1000.0, "終點大小 %"), fx.Param("pull", "bool", True, label="線縮到箭頭後面")],
                  "spiral": [fx.Param("outer", "float", 300.0, 0.0, 100000.0, "外半徑 px"), fx.Param("inner", "float", 0.0, 0.0, 100000.0, "內半徑 px"),
                             fx.Param("turns", "float", 5.0, 0.05, 200.0, "轉幾圈"), fx.Param("angle", "float", 0.0, -3600.0, 3600.0, "旋轉 °"),
                             fx.Param("clockwise", "bool", True, label="順時針"),
                             fx.Param("color", "color", [1.0, 1.0, 1.0, 1.0], label="顏色"), fx.Param("width", "float", 6.0, 0.0, 10000.0, "寬度 px")],
                  "pathfinder": [fx.Param("how", "menu", PATHFINDERS[0], label="運算", items=list(PATHFINDERS))],
                  "tile": [fx.Param("layout", "menu", TILINGS[0], label="排法", items=list(TILINGS)),
                           fx.Param("columns", "int", 5, 1, 1000, "欄數（沒接範圍時）"), fx.Param("rows", "int", 5, 1, 1000, "列數（沒接範圍時）"),
                           fx.Param("gap", "vec2", [0.0, 0.0], -10000.0, 10000.0, "間距（px）"),
                           shift, fx.Param("scale", "float", 100.0, 0.01, 10000.0, "圖案縮放 %"), fx.Param("angle", "float", 0.0, -3600.0, 3600.0, "整片轉 °"),
                           fx.Param("turn", "float", 0.0, -3600.0, 3600.0, "每格多轉 °"),
                           fx.Param("flip", "menu", TILE_FLIPS[0], label="隔一個翻面", items=list(TILE_FLIPS)),
                           fx.Param("offset", "vec2", [0.0, 0.0], -100000.0, 100000.0, "位移（px）"),
                           fx.Param("edge", "menu", TILE_EDGES[0], label="範圍邊緣", items=list(TILE_EDGES))],
                  "slice": [fx.Param("how", "menu", SLICE_CUTS[0], label="切法", items=list(SLICE_CUTS)),
                            fx.Param("density", "float", 50.0, 0.0, 100.0, "多密 %（0：偏大塊，100：偏小塊）"),
                            fx.Param("smallest", "float", 40.0, 1.0, 10000.0, "最小 px"), fx.Param("biggest", "float", 160.0, 1.0, 10000.0, "最大 px"),
                            _shown_for(fx.Param("curve", "float", 100.0, 0.0, 200.0, "彎多少 %"), "how", SLICE_CUTS[2]),
                            fx.Param("seed", "int", 0, 0, 100000, "種子")],
                  "carry": [_for_lines(fx.Param("way", "menu", CARRY_WAYS[0], label="往哪動", items=list(CARRY_WAYS))),
                            _shown_for(fx.Param("angle", "float", 90.0, -3600.0, 3600.0, "方向 °（0：右，90：下）"), "way", *(w for w in CARRY_WAYS if w != CARRY_WAYS[1]), but=True),
                            fx.Param("distance", "float", 60.0, -100000.0, 100000.0, "距離 px"),
                            fx.Param("progress", "float", 100.0, 0.0, 100.0, "進度 %（0：原位）"),
                            _for_lines(fx.Param("width", "float", 200.0, 0.0, 100000.0, "寬度 px")),
                            _for_lines(fx.Param("soft", "float", 50.0, 0.0, 100.0, "邊緣柔化 %")),
                            _shown_for(fx.Param("follow", "bool", True, label="跟著線轉"), "way", *CARRY_WAYS[1:], but=True),
                            fx.Param("turn", "float", 0.0, -3600.0, 3600.0, "旋轉 °"), fx.Param("scale", "float", 100.0, 0.0, 10000.0, "縮放 %"),
                            fx.Param("opacity", "float", 100.0, 0.0, 100.0, "透明度 %"), fx.Param("uneven", "float", 0.0, 0.0, 100.0, "快慢不一 %"),
                            fx.Param("seed", "int", 0, 0, 100000, "種子")],
                  "scale": [fx.Param("factor", "vec2", [1.0, 1.0], 0.001, 1000.0, "縮放"),
                            fx.Param("about", "menu", ROTATE_ABOUT[0], label="以此為中心", items=list(ROTATE_ABOUT))]}.get(op, [])
        hit = _vecop_defs[op] = fx.FilterDef("vector:" + op, dict(VECOPS).get(op, "相加"), "", params, "路徑", "")
    return hit


def _getter(params, bound, nid, get):
    """get(name, default): what parameter `name` of node nid holds - the caller's (values.Values.param: what is linked in, of any
    kind), else the effect parameter it is bound to or its own."""
    return get or (lambda name, default=None: bound_value(params, bound, nid, name, default))


def vecop_of(node, nid, params, t, bound=None, get=None):
    """The operation of vector node nid at clip time t: "add", "union", "subtract", "intersect" or "xor"."""
    if node.get("op", "add") in SINGLE_OPS + DUAL_OPS:
        return node["op"]
    if node.get("op", "add") != "boolean":
        return "add"
    v = curves.value(_getter(params, bound, nid, get)("operation", BOOLEAN_OPS[0][0]), t)
    return dict(BOOLEAN_OPS).get(v, "union")


def through_reroutes(graph, nid):
    """The node nid really stands for: a reroute hands on what is linked into it, so follow it back up (a loop stops at the last reroute)."""
    nodes, seen = graph["nodes"], set()
    while nid in nodes and nodes[nid].get("type") == REROUTE and nid not in seen:
        seen.add(nid)
        up = next((l["from"] for l in graph["links"] if l["to"] == nid), None)
        if up is None or up not in nodes:
            break
        nid = up
    return nid


PICTURE_KINDS = ("image", "video", "compound", "track")      # source nodes whose picture goes into a vector node as a picture outline


SWITCH_REFS = ("builtin:nodes/switch", "builtin:nodes/index_switch", "builtin:nodes/menu_switch")


def is_switch(node):
    """Whether node is a 切換 / 索引切換 / 選單切換: it passes on one of its inputs, so between path nodes it passes on outlines
    (render.Renderer.switch_pick) as it passes on pictures and numbers."""
    return node.get("type") == FILTER and node.get("ref") in SWITCH_REFS


def gives_vector(node, source=None):
    """Whether the node's outline can go into a vector node: a built-in shape, a text, a vector node, an SVG picture (its outlines) or
    any other picture, video, compound or track (a rectangle filled with its picture, render.picture_layer; source: unused, kept for
    the callers)."""
    if is_vecop(node):
        return node.get("op") not in NUMBER_OPS              # (a 路徑量測 gives a number, not an outline)
    if is_asset(node) or is_text(node):
        return True
    return node.get("type") == SOURCE and node.get("kind") in PICTURE_KINDS


# -- sound pictures: 波形, 頻譜 and 頻譜資料, source nodes drawn of the sound wired into them (soundpictures.py) ---------------------
SPECTRUM_DATA = "spectrumdata"           # the spectrum as numbers: over the whole clip, no place of its own
SOUND_PICTURES = ("waveform", "spectrum", SPECTRUM_DATA)
# (name, type, label, default, lo, hi, (the style that uses it, None: both))
SOUND_PICTURE_FIELDS = {
    "waveform": (("style", "menu", "樣式", ("線", "填滿"), None, None, None),
                 ("color", "color", "顏色", [1.0, 1.0, 1.0, 1.0], None, None, None),
                 ("length_ms", "float", "時間長度 ms", 60.0, 1.0, 2000.0, None),
                 ("line_w", "float", "線寬 px", 4.0, 0.5, 100.0, "線"),
                 ("smooth", "float", "平滑", 0.4, 0.0, 1.0, "填滿")),
    "spectrum": (("style", "menu", "樣式", ("長條", "曲線"), None, None, None),
                 ("color", "color", "顏色", [1.0, 1.0, 1.0, 1.0], None, None, None),
                 ("bar_w", "float", "長條寬 px", 12.0, 1.0, 400.0, "長條"),
                 ("gap", "float", "長條間隔 px", 6.0, 0.0, 400.0, "長條"),
                 ("line_w", "float", "線寬 px", 4.0, 0.5, 100.0, "曲線"),
                 ("f_lo", "float", "最低 Hz", 30.0, 20.0, 20000.0, None),
                 ("f_hi", "float", "最高 Hz", 16000.0, 40.0, 24000.0, None),
                 ("log", "float", "對數比例", 1.0, 0.0, 1.0, None),
                 ("floor_db", "float", "最低 dB", -72.0, -120.0, -12.0, None),
                 ("top_db", "float", "最高 dB", -6.0, -60.0, 6.0, None),
                 ("attack", "float", "啟音 秒", 0.02, 0.0, 2.0, None),
                 ("decay", "float", "釋音 秒", 0.3, 0.0, 3.0, None),
                 ("smooth", "float", "平滑", 0.4, 0.0, 1.0, None)),
}
# (頻譜資料: what of 頻譜 says which level a frequency has, with the same defaults)
SOUND_PICTURE_FIELDS[SPECTRUM_DATA] = tuple(row for row in SOUND_PICTURE_FIELDS["spectrum"]
                                            if row[0] in ("f_lo", "f_hi", "log", "floor_db", "top_db", "attack", "decay"))
SOUND_PICTURE_NAMES = {"waveform": "波形", "spectrum": "頻譜", SPECTRUM_DATA: "頻譜資料"}
_soundpic_defs = {}


def is_soundpic(node):
    return node.get("type") == SOURCE and node.get("kind") in SOUND_PICTURES


def is_drawn(node):
    """Whether node is a source drawn from its own parameters: a built-in shape, a text, a vector or a sound picture node."""
    return is_asset(node) or is_text(node) or is_vecop(node) or is_soundpic(node)


def hears(node):
    """Whether node takes a sound at its SOUND_SOCKET."""
    return node.get("type") == SOUND_LEVEL or is_soundpic(node)


def soundpic_def(node):
    """FilterDef standing for 波形 or 頻譜 node `node`."""
    kind = node["kind"]
    if kind not in _soundpic_defs:
        params = []
        for name, typ, label, default, lo, hi, style in SOUND_PICTURE_FIELDS[kind]:
            if typ == "menu":
                q = fx.Param(name, "menu", default[0], label=label, items=list(default))
            elif typ == "color":
                q = fx.Param(name, "color", list(default), label=label)
            else:
                q = fx.Param(name, "float", float(default), lo, hi, label)
            if style:
                q.enable = [("style", False, [style])]
                q.show = list(q.enable)                  # (a node hides the row, the effect's own panel greys it out)
            params.append(q)
        _soundpic_defs[kind] = fx.FilterDef(kind, SOUND_PICTURE_NAMES[kind], "", params, "聲音", "")
    return _soundpic_defs[kind]


def soundpic_place_params(node):
    """Where a sound picture sits: its frame, as a shape's (no 寬高比: it is drawn to fill the frame). 頻譜資料 has none."""
    return [] if node["kind"] == SPECTRUM_DATA else [q for q in place_params() if q.name != "fit"]


def node_place_params(node):
    """The Params of where a drawn source node (a built-in shape, a text, 波形, 頻譜) sits."""
    if is_drawn_path(node):                                    # (no 寬高比: what is drawn stays where it was drawn)
        return [q for q in place_params() if q.name != "fit"]
    return text_place_params() if is_text(node) else soundpic_place_params(node) if is_soundpic(node) else place_params()


def soundpic_of(node, nid, params, t, bound=None, get=None):
    """{name: value} of 波形 / 頻譜 node nid at clip time t (a menu's by its word)."""
    get = _getter(params, bound, nid, get)
    return {q.name: curves.value(get(q.name, q.default), t) for q in soundpic_def(node).params}


# -- text nodes: KiaseCut's text tool as a node (node["kind"] == "text"; its words and font are its source's "content" and
# "font_path", everything else a parameter like a text clip's - textlayout.py draws it) ---------------------------------------
TEXT_ALIGNS = (("靠左", "left"), ("置中", "center"), ("靠右", "right"), ("齊頭尾", "justify"))
TEXT_VALIGNS = (("上", "top"), ("中", "middle"), ("下", "bottom"))
TEXT_STROKE_ALIGNS = (("內側", "inside"), ("居中", "center"), ("外側", "outside"))
TEXT_JOINS = (("圓轉角", "round"), ("尖轉角", "miter"), ("斜轉角", "bevel"))
TEXT_CASES = (("原樣", "none"), ("全部大寫", "upper"), ("全部小寫", "lower"), ("每字首大寫", "title"))
TEXT_SCRIPTS = (("一般", "none"), ("上標", "super"), ("下標", "sub"))
TEXT_CONTENT = "輸入文字"
TEXT_SOCKET = "content"                                     # (where a string node is linked into a text node)
FONT_SOCKET = "font"                                        # (and a font node)
WORD_VALUE = "value"                                        # (the input of a string / font node: a string / font effect parameter feeds it, which makes the node's value one)
WORDS = {STRING: TEXT_SOCKET, FONT: FONT_SOCKET}            # the constants that are no picture: their node type -> the socket of a text node they go into
# name, type, label, default, lo, hi (menus: the choices instead), panel
TEXT_FIELDS = (
    ("size", "float", "字號", 7.95, 0.0, 200.0, None),
    ("color", "color", "顏色", [1.0, 1.0, 1.0, 1.0], None, None, None),
    ("fill", "bool", "填色", True, None, None, None),
    ("letter_spacing", "float", "字距", 0.0, -0.5, 5.0, None),
    ("line_spacing", "float", "行距", 0.02, -0.5, 5.0, None),
    ("word_spacing", "float", "詞距", 0.0, -0.5, 5.0, None),
    ("bold", "bool", "粗體", False, None, None, None),
    ("italic_deg", "float", "斜體角度", 0.0, -89.0, 89.0, None),
    ("italic_each", "bool", "逐行斜", True, None, None, None),
    ("align", "menu", "對齊", TEXT_ALIGNS, None, None, None),
    ("valign", "menu", "垂直對齊", TEXT_VALIGNS, None, None, None),
    ("text_case", "menu", "大小寫", TEXT_CASES, None, None, "截斷"),
    ("reveal", "float", "逐字顯示", 1.0, 0.0, 1.0, "截斷"),
    ("max_chars", "float", "最多字數（0＝不限）", 0.0, 0.0, 10000.0, "截斷"),
    ("max_lines", "float", "最多行數（0＝不限）", 0.0, 0.0, 1000.0, "截斷"),
    ("ellipsis", "bool", "截斷加「…」", True, None, None, "截斷"),
    ("baseline", "float", "基線位移 px", 0.0, -500.0, 500.0, "字元排版"),
    ("scale_h", "float", "字寬", 1.0, 0.01, 10.0, "字元排版"),
    ("scale_v", "float", "字高", 1.0, 0.0, 10.0, "字元排版"),
    ("small_caps", "bool", "小型大寫", False, None, None, "字元排版"),
    ("script", "menu", "上下標", TEXT_SCRIPTS, None, None, "字元排版"),
    ("indent", "float", "首行縮排 px", 0.0, -500.0, 2000.0, "段落"),
    ("space_before", "float", "段前間距 px", 0.0, 0.0, 1000.0, "段落"),
    ("space_after", "float", "段後間距 px", 0.0, 0.0, 1000.0, "段落"),
    ("underline", "bool", "底線", False, None, None, "線條"),
    ("strike", "bool", "刪除線", False, None, None, "線條"),
    ("stroke_below", "bool", "外框在填色下面", False, None, None, "外框"),
    ("autofit", "bool", "自動縮字", False, None, None, "文字框"),
    ("stroke_on", "bool", "外框", False, None, None, "外框"),
    ("stroke_color", "color", "外框顏色", [0.0, 0.0, 0.0, 1.0], None, None, "外框"),
    ("stroke", "float", "外框粗細 px", 2.0, 0.0, 100.0, "外框"),
    ("stroke_align", "menu", "外框位置", TEXT_STROKE_ALIGNS, None, None, "外框"),
    ("stroke_join", "menu", "外框轉角", TEXT_JOINS, None, None, "外框"),
    ("stroke_feather", "float", "外框柔邊 px", 0.0, 0.0, 50.0, "外框"),
    ("stroke_dash", "menu", "外框線型", dashes.STYLES, None, None, "外框"),
    ("stroke_dash_len", "float", "虛線長度 px", 12.0, 0.0, 200.0, "外框"),
    ("stroke_dash_gap", "float", "虛線間隔 px", 8.0, 0.0, 200.0, "外框"),
    ("stroke_dash_offset", "float", "虛線偏移 px", 0.0, -500.0, 500.0, "外框"),
    ("stroke_cap", "menu", "虛線端點", dashes.CAPS, None, None, "外框"),
    ("box_w", "float", "寬（0＝自動）", 0.0, 0.0, 4000.0, "文字框"),
    ("box_h", "float", "高（0＝自動）", 0.0, 0.0, 4000.0, "文字框"),
    ("shadow_on", "bool", "陰影", False, None, None, "陰影"),
    ("shadow_color", "color", "陰影顏色", [0.0, 0.0, 0.0, 0.6], None, None, "陰影"),
    ("shadow_x", "float", "陰影 X px", 4.0, -500.0, 500.0, "陰影"),
    ("shadow_y", "float", "陰影 Y px", 4.0, -500.0, 500.0, "陰影"),
    ("shadow_blur", "float", "陰影模糊 px", 6.0, 0.0, 200.0, "陰影"),
    ("bg_on", "bool", "背景", False, None, None, "背景"),
    ("bg_color", "color", "背景顏色", [0.0, 0.0, 0.0, 0.6], None, None, "背景"),
    ("bg_pad_t", "float", "背景間隔 上", 12.0, -500.0, 500.0, "背景"),
    ("bg_pad_b", "float", "背景間隔 下", 12.0, -500.0, 500.0, "背景"),
    ("bg_pad_l", "float", "背景間隔 左", 12.0, -500.0, 500.0, "背景"),
    ("bg_pad_r", "float", "背景間隔 右", 12.0, -500.0, 500.0, "背景"),
    ("bg_radius", "float", "背景圓角 px", 0.0, 0.0, 500.0, "背景"),
)
TEXT_BASED = (("字元", "char"), ("字元（不含空白）", "nospace"), ("詞", "word"), ("行", "line"))
TEXT_SHAPES = (("方形", "square"), ("上斜坡", "ramp_up"), ("下斜坡", "ramp_down"), ("三角形", "triangle"), ("圓形", "round"), ("平滑", "smooth"))
# 文字動畫器 (textanim.py): every one a panel of its own
NODE_ANIMATORS = 3                       # (a text node has this many: the panel of a clip can have more)
_ANIM = (("on", "bool", "啟用", False, None, None), ("based", "menu", "範圍單位", TEXT_BASED, None, None),
         ("shape", "menu", "範圍形狀", TEXT_SHAPES, None, None), ("random", "bool", "隨機順序", False, None, None),
         ("start", "float", "起點", 0.0, -1.0, 2.0), ("end", "float", "終點", 1.0, -1.0, 2.0), ("offset", "float", "偏移", 0.0, -2.0, 2.0),
         ("smooth", "float", "平滑度", 1.0, 0.0, 10.0), ("seed", "float", "隨機種子", 0.0, 0.0, 9999.0),
         ("amount", "float", "數量", 1.0, 0.0, 2.0), ("pos_x", "float", "字的位置 X px", 0.0, -2000.0, 2000.0),
         ("pos_y", "float", "字的位置 Y px", 0.0, -2000.0, 2000.0), ("scale", "float", "字的縮放", 1.0, 0.0, 10.0),
         ("rotation", "float", "字的旋轉 °", 0.0, -3600.0, 3600.0), ("opacity", "float", "字的不透明度", 1.0, 0.0, 1.0),
         ("tracking", "float", "字的字距", 0.0, -2.0, 5.0), ("blur", "float", "字的模糊 px", 0.0, 0.0, 200.0))
TEXT_FIELDS += tuple((f"an{n}_{a[0]}",) + a[1:] + (f"動畫器 {n}",) for n in range(1, NODE_ANIMATORS + 1) for a in _ANIM)
TEXT_MENUS = {"align": TEXT_ALIGNS, "valign": TEXT_VALIGNS, "stroke_align": TEXT_STROKE_ALIGNS, "stroke_join": TEXT_JOINS, "text_case": TEXT_CASES, "script": TEXT_SCRIPTS,
              "stroke_dash": dashes.STYLES, "stroke_cap": dashes.CAPS,
              **{f"an{n}_{k}": v for n in range(1, NODE_ANIMATORS + 1) for k, v in (("based", TEXT_BASED), ("shape", TEXT_SHAPES))}}
TEXT_MENU_DEFAULTS = {"align": "置中"}                      # (the first choice otherwise)
_text_def = []


def is_text(node):
    return node.get("type") == SOURCE and node.get("kind") == "text"


def text_def(_node=None):
    """FilterDef standing for every text node: the text tool's fields as parameters (the words and the font are the
    source's, set from the node)."""
    if _text_def:
        return _text_def[0]
    params, panels = [], []
    for name, typ, label, default, lo, hi, panel in TEXT_FIELDS:
        if typ == "menu":
            q = fx.Param(name, "menu", TEXT_MENU_DEFAULTS.get(name, default[0][0]), label=label, items=[n for n, _ in default])
        elif typ == "color":
            q = fx.Param(name, "color", list(default), label=label)
        elif typ == "bool":
            q = fx.Param(name, "bool", default, label=label)
        else:
            q = fx.Param(name, "float", float(default), lo, hi, label)
        q.panel = panel
        if panel and (panel, True) not in panels:
            panels.append((panel, True))
        params.append(q)
    _text_def.append(fx.FilterDef("text", "文字", "", params, "文字", "", panels=panels))
    return _text_def[0]


def text_value(name, v):
    """What text field `name` holds as a node parameter, from the value a clip's text has (a colour without alpha, a menu's word)."""
    q = next(q for q in text_def().params if q.name == name)
    if q.type == "color":
        return [float(x) for x in (list(v) + [1.0])[:4]] if len(v) < 4 else [float(x) for x in v[:4]]
    if q.type == "menu":
        return next((n for n, val in TEXT_MENUS[name] if val == v), v)
    return v


def text_place_params():
    """Where a text node sits: its centre and turn (its size comes from the words and the font)."""
    return [q for q in place_params() if q.name in ("cx", "cy", "anchor_x", "anchor_y", "rotation")]


def word_param(socket):
    """The Param that stands for a text node's 文字 or 字體 socket when it is made an effect parameter (their values are the
    node's source's, not node parameters)."""
    if socket == TEXT_SOCKET:
        return fx.Param(TEXT_SOCKET, "string", TEXT_CONTENT, label="文字")
    from ..project import DEFAULT_FONT
    return fx.Param(FONT_SOCKET, "font", DEFAULT_FONT, label="字體")


def words_given(graph, nid, socket):
    """Whether the words (TEXT_SOCKET) or the font (FONT_SOCKET) of text node nid come from a link - a string / font node or
    an effect parameter - and not from the node itself."""
    return bool(graph) and any(l["to"] == nid and l["socket"] == socket for l in flatten(graph)["links"])


NUMBER_TEXT_REFS = ("value", "integer", "boolean", "time", "math", "compare", "boolean_math", "clamp", "map_range", "float_curve", "mix",
                    "switch", "index_switch", "menu_switch", "separate_xyz", "vector_math", "random_value", "index", "loop_input")     # (builtin:nodes/<these>)


def gives_number(node, out=""):
    """Whether output `out` of node gives a number a text node can show as its words: a number node's (an LFO, a 路徑量測…), or a
    constant / math / compare / time ... node, a bend in a link (the node behind it is checked when it is linked in)."""
    if node.get("type") == REROUTE or number_output(node, out):
        return True
    return node.get("type") == FILTER and node.get("ref", "").startswith("builtin:nodes/") and node["ref"].rpartition("/")[2] in NUMBER_TEXT_REFS


def number_text(v):
    """A number as the words a text node shows: 3 for 3.0, 0.25 for 0.25 (at most four decimals, none left over)."""
    if v is None or v != v or abs(v) == float("inf"):
        return ""
    s = f"{float(v):.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def constant_into(graph, nid, socket, params=None, bound=None, t=0, number=None):
    """The value of the string / font node linked into `socket` of text node nid (None: there is no such link). With params and
    bound (binds(graph)): a node fed by an effect parameter gives that parameter's value at time t. A number node linked into the
    words gives number(node id, output) as text (number: None -> "", a number worked out elsewhere is not known here)."""
    graph = flatten(graph) if graph else graph
    for l in (graph or {}).get("links") or []:
        src = (graph["nodes"].get(l["from"]) or {}) if l["to"] == nid and l["socket"] == socket == TEXT_SOCKET else None
        if src and src.get("type") not in WORDS and src.get("type") != PARAMS and gives_number(src, l.get("out") or ""):
            return number_text(number(l["from"], l.get("out") or "")) if number else ""
        if l["to"] == nid and l["socket"] == socket and WORDS.get((graph["nodes"].get(l["from"]) or {}).get("type")) == socket:
            name = (bound or {}).get((l["from"], WORD_VALUE))
            if name is not None and params is not None and expose_key(name) in params:
                v = curves.value(params[expose_key(name)], t)
                return str(v) if v is not None else ""
            return str(graph["nodes"][l["from"]].get("value", ""))
    return None


def text_of(node, nid, params, t, bound=None, src=None, graph=None, number=None, get=None, given=None):
    """The text spec (textlayout.render) of text node nid at clip time t: the words (a bound effect parameter's, a linked
    string node's, else the source's) and the font (likewise), the fields from the effect's params (bound: binds(graph), the parameters fed by the
    effect's own). given(socket) -> the words / font linked into the node (None: nothing is), get: see _getter - the evaluator's
    (values.Values), which reads any kind of node."""
    if given is None and graph is not None:                      # (asked with the graph alone - the editor, a test: the evaluator reads it)
        from . import values as _values
        vals = _values.Values(None, {"graph": graph, "params": params, "sources": None}, flatten(graph), t)
        given, get = (lambda sk: vals.words(nid, sk)), get or vals.getter(nid)
    if given is not None:
        words, font = given(TEXT_SOCKET), given(FONT_SOCKET)
    else:
        words, font = (constant_into(graph, nid, TEXT_SOCKET, params, bound, t, number), constant_into(graph, nid, FONT_SOCKET, params, bound, t))
    out = {"content": (src or {}).get("content", TEXT_CONTENT) if words is None else words,
           "font_path": (src or {}).get("font_path") if font is None else font}
    for socket, key in ((TEXT_SOCKET, "content"), (FONT_SOCKET, "font_path")):
        if given is None and bound and (nid, socket) in bound:    # (an effect parameter's)
            v = curves.value(params.get(expose_key(bound[(nid, socket)]), out[key]), t)
            out[key] = str(v) if v is not None else out[key]
    if not out["font_path"]:
        out["font_path"] = None
    for k in ("vars", "styles", "editing"):
        if (src or {}).get(k):
            out[k] = (src or {})[k]
    get = _getter(params, bound, nid, get)
    for q in text_def(node).params:
        v = curves.value(get(q.name, q.default), t)
        if q.type == "menu":
            v = dict(TEXT_MENUS[q.name]).get(v, v)
        out[q.name] = v
    if out.get("font_path") is None:
        out.pop("font_path")
    return out


def bound_value(params, bound, nid, name, default=None):
    """What parameter `name` of node nid holds: the effect parameter it is bound to, or its own."""
    if bound and (nid, PARAM + name) in bound:
        return params.get(expose_key(bound[(nid, PARAM + name)]), default)
    return params.get(param_key(nid, name), default)


def placed_by(src, params, bound, nid, t):
    """Source dict src with the place fields that are bound to effect parameters taken from them."""
    out = dict(src)
    for name, *_ in PLACE:
        if bound and (nid, PARAM + name) in bound:
            out[name] = curves.value(params.get(expose_key(bound[(nid, PARAM + name)]), src.get(name)), t)
        elif param_key(nid, name) in params:                 # (read from a node linked into it: evaluate puts the value there while it runs)
            out[name] = curves.value(params[param_key(nid, name)], t)
    return out


def fitted(w, h, ratio):
    """(w, h) px a shape takes of its w x h frame: the largest of proportions `ratio` (寬高比) inside it; 0 is the frame."""
    if ratio <= 0:
        return w, h
    return (h * ratio, h) if w > h * ratio else (w, w / ratio)


def anchor_offset(src, w, h, t):
    """(x, y) px (y down) from the place of a source node's anchor (錨點) to its centre, for an object w x h px: the anchor is
    a point of the object (anchor_x / anchor_y in its own widths / heights from the middle, y up: ±0.5 is an edge) which
    cx / cy place and which it turns and is sized about."""
    ax, ay = curves.value(src.get("anchor_x", 0.0), t), curves.value(src.get("anchor_y", 0.0), t)
    if not ax and not ay:
        return 0.0, 0.0
    a = math.radians(curves.value(src.get("rotation", 0.0), t))
    x, y = -ax * w, ay * h
    return x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)


def centred(src, w, h, disp, t):
    """Source dict src as the renderers place a picture - cx / cy its centre - for an object w x h px on a clip of size disp:
    src itself while its anchor is in the middle."""
    dx, dy = anchor_offset(src, w, h, t)
    if not dx and not dy:
        return src
    return dict(src, cx=curves.value(src.get("cx", 0.0), t) + dx / max(disp[0] / 2, 1e-6),
                cy=curves.value(src.get("cy", 0.0), t) - dy / max(disp[1] / 2, 1e-6), anchor_x=0.0, anchor_y=0.0)


def asset_of(node, nid, params, t, bound=None, get=None):
    """The built-in shape's parameters (assets.at) of shape node nid at clip time t, from the effect's params
    (bound: binds(graph), the parameters fed by the effect's own; get: see _getter)."""
    a = node["asset"]
    d = asset_def(node)
    get = _getter(params, bound, nid, get)
    out = {"key": a["key"], "family": a.get("family") or (assets.get(a["key"]) or assets.ASSETS[0]).family}
    for q in d.params:
        v = curves.value(get(q.name, q.default), t)
        if q.type == "menu":
            v = next((val for n, val in assets.FIELD_INFO[q.name][2] if n == v), v)
        out[q.name] = v
    return assets.at(out, t)


def remove_node(graph, nid):
    if (graph["nodes"].get(nid) or {}).get("type") == GROUP:      # (a group takes its members with it)
        for m in members(graph, nid):
            remove_node(graph, m)
    graph["nodes"].pop(nid, None)
    graph["links"] = [l for l in graph["links"] if nid not in (l["from"], l["to"])]
    prune_groups(graph)


def reaches(graph, a, b):
    """Whether b can be reached from a following the links."""
    seen, todo = set(), [a]
    while todo:
        n = todo.pop()
        if n == b:
            return True
        if n in seen:
            continue
        seen.add(n)
        todo += [l["to"] for l in graph["links"] if l["from"] == n]
    return False


def has_loop(graph):
    nxt = {}
    for l in graph["links"]:
        nxt.setdefault(l["from"], []).append(l["to"])
    state = {}

    def walk(n):
        if state.get(n) == 1:
            return True
        if state.get(n) == 2:
            return False
        state[n] = 1
        if any(walk(m) for m in nxt.get(n, ())):
            return True
        state[n] = 2
        return False

    return any(walk(n) for n in list(graph["nodes"]))


EXPOSE = "expose."


def has_socket(p):
    """Whether parameter p can be fed by a link: a picture (a number or colour) or a bound effect parameter (all that a
    curve or a gradient takes) - not a LUT's file, which is only picked, nor what the node keeps to itself."""
    return p.type != "lut" and not p.kept


def expose_key(name):
    return EXPOSE + name


def exposed(graph):
    return graph.get("exposed") or []


def exposed_default(x):
    """The default of exposed parameter x: a menu's is one of its choices, the first when none was stored or it is gone."""
    if x["type"] == "menu" and x.get("items"):
        return x["default"] if x.get("default") in x["items"] else x["items"][0]
    return copy.deepcopy(x["default"])


def is_cpu_only(node):
    """Whether node is a value node worked out on the CPU alone (valuenodes.py: the string nodes…): it draws no picture, what it
    gives goes into a filter as one value - as an effect parameter does."""
    return node.get("type") == FILTER and fx.is_cpu_only(node.get("ref", ""))


def used_only(node):
    """Whether a 參數輸入 node lists only the parameters it is linked from (Blender's Group Input with its unused sockets hidden):
    a graph can hold many of them, each beside what it feeds, without every one being as long as the whole list."""
    return node.get("type") == PARAMS and bool(node.get("used_only"))


def params_used(graph, nid):
    """The names of the effect parameters that leave 參數輸入 / 輸入 node nid by a link."""
    return {l["out"] for l in graph["links"] if l["from"] == nid and l.get("out")}


def gives_params(node, out=""):
    """Whether the link leaving `node` at output `out` is an effect parameter: from a 參數輸入, or from the named rows of the 輸入
    (Blender's Group Input: the picture and the parameters on one node)."""
    return node["type"] == PARAMS or (node["type"] == INPUT and bool(out))


def reroute_param(graph, nid):
    """The effect parameter a reroute hands on (a 參數輸入 behind it, maybe through more reroutes), else None."""
    nodes, seen = graph["nodes"], set()
    while nid in nodes and nodes[nid].get("type") == REROUTE and nid not in seen:
        seen.add(nid)
        up = next((l for l in graph["links"] if l["to"] == nid), None)
        if up is None or up["from"] not in nodes:
            return None
        if gives_params(nodes[up["from"]], up.get("out") or ""):
            return up.get("out") or None
        nid = up["from"]
    return None


def binds(graph, params=None):
    """{(node id, socket): exposed parameter name} of the parameters bound to the effect's own. With params, also the members'
    parameters fed by a number input of a group node that nothing outside is linked into but that holds a value of its own
    (group_value_name: params[group_value_key])."""
    flat = flatten(graph)
    out = {(l["to"], l["socket"]): l["out"] for l in flat["links"]
           if l.get("out") and l["from"] in flat["nodes"] and gives_params(flat["nodes"][l["from"]], l["out"])}
    for l in flat["links"]:                                  # (a parameter that goes through reroutes binds what they feed)
        if l["from"] in flat["nodes"] and flat["nodes"][l["from"]].get("type") == REROUTE:
            name = reroute_param(flat, l["from"])
            if name is not None:
                out[(l["to"], l["socket"])] = name
    for (nid, sock), name in list(out.items()):               # (a number input: named here by the parameter it stands for, as its
        node = flat["nodes"].get(nid)                        # field is - 數學's A is stored at "src", bound as "param:value_a")
        if node is not None and node.get("type") == FILTER and not sock.startswith(PARAM):
            alts = fx.for_node(node).input_alts.get(sock)
            if alts:
                del out[(nid, sock)]
                for pair in alts:                            # (混合's A: bound as whichever of its boxes is in use)
                    out[(nid, PARAM + pair)] = name
    if params:
        for key, name in group_binds(graph, params).items():
            out.setdefault(key, name)
    return out


# -- the values of a group node's number inputs (Blender's group input values: each group node holds its own) -------------
def group_value_name(gid, name):
    """The bind name of input `name` of group node gid: its value is params[group_value_key(gid, name)]."""
    return f"@{gid}/{name}"


def group_value_key(gid, name):
    return expose_key(group_value_name(gid, name))


def group_sinks(graph, gid, name, seen=()):
    """[(member, socket)] input `name` of group gid feeds in the end (through the groups inside it)."""
    nodes = graph["nodes"]
    g = nodes.get(gid)
    item = next((i for i in (g or {}).get("inputs") or [] if i["name"] == name), None)
    if item is None or (gid, name) in seen:
        return []
    out = []
    for m, sk in item.get("to") or []:
        if (nodes.get(m) or {}).get("type") == GROUP:
            out += group_sinks(graph, m, sk, seen + ((gid, name),))
        elif m in nodes:
            out.append((m, sk))
    return out


def group_input_param(graph, gid, name):
    """An fx.Param for input `name` of group gid when it feeds a number (float / int) parameter: its range and default are the
    input's own (the interface: lo / hi / default) or the parameter's. None for any other input."""
    item = next((i for i in (graph["nodes"].get(gid) or {}).get("inputs") or [] if i["name"] == name), None)
    if item is None:
        return None
    for m, sk in group_sinks(graph, gid, name):
        p = param_of(graph, m, sk)
        if p is not None and p.type in ("float", "int"):
            return fx.Param(name, p.type, item.get("default", p.default), item.get("lo", p.lo), item.get("hi", p.hi), item.get("label") or p.label)
    return None


def group_binds(graph, params):
    """{(member, socket): group_value_name} for the number inputs of group nodes that hold a value and have no link coming in."""
    nodes = graph["nodes"]
    linked = {(l["to"], l["socket"]) for l in graph["links"]}
    out = {}
    for gid, g in nodes.items():
        if g["type"] != GROUP:
            continue
        for i in g.get("inputs") or []:
            if (gid, i["name"]) in linked or group_value_key(gid, i["name"]) not in params:
                continue
            for m, sk in group_sinks(graph, gid, i["name"]):
                if sk.startswith(PARAM) and (nodes.get(m) or {}).get("group") is not None:
                    out.setdefault((m, sk), group_value_name(gid, i["name"]))
    return out


def group_value(graph, params, gid, name):
    """What number input `name` of group gid gives now (its own value, else what the member it feeds holds); None: not a number input."""
    q = group_input_param(graph, gid, name)
    if q is None:
        return None
    key = group_value_key(gid, name)
    if key in params:
        return params[key]
    m, sk = next((m, sk) for m, sk in group_sinks(graph, gid, name) if param_of(graph, m, sk) is not None)
    return params.get(param_key(m, sk[len(PARAM):]), q.default)


def fill_group_values(graph, params):
    """Give the number inputs of group nodes that hold no value yet one: the interface's default, else what the member holds
    (so nothing changes) - a new group node starts at its group's defaults, as Blender's."""
    for gid, g in graph["nodes"].items():
        if g["type"] != GROUP:
            continue
        for i in g.get("inputs") or []:
            key = group_value_key(gid, i["name"])
            if key in params:
                continue
            q = group_input_param(graph, gid, i["name"])
            if q is not None:
                params[key] = copy.deepcopy(i["default"] if "default" in i else group_value(graph, params, gid, i["name"]))


def sockets(node):
    """[(socket, label)] a node takes values in at (nodetypes: the typed sockets)."""
    return [(k.name, k.label) for k in _nt.of(node).inputs(node)]


def outputs(node):
    """[(output name, label)] a node gives values at: one unnamed ("") for most, the @output ones of a filter. (The rows of a
    參數輸入 are the effect's parameters: nodetypes.outputs(graph, nid) lists them.)"""
    return [(k.name, k.label) for k in _nt.of(node).outputs(node)]


def short_name(name):
    """A filter's name as the node editor shows it: without the "[Blender] " mark the filter list has (a node
    there is Blender's by its look, the mark in a row of Chinese is odd)."""
    return name[len("[Blender] "):] if name.startswith("[Blender] ") else name


def title(node):
    return _nt.of(node).title(node)


def shown_title(node):
    """title(node) as the interface shows it: a group's name the user gave stays as written."""
    if node["type"] == GROUP:
        return node.get("label") or tr("群組")
    if node.get("label") and node["type"] != FRAME:     # (a name the user gave the node in the editor: as written)
        return node["label"]
    if node["type"] == FILTER or is_asset(node) or is_vecop(node):
        d = fx.for_node(node) if node["type"] == FILTER else node_def(node)
        said = fx.words(d, d.name)
        return short_name(said) if node["type"] == FILTER else said
    return tr(title(node), "node")


# -- groups: nodes boxed up in one (a flat graph keeps the nodes; a member says node["group"] = the group's id) ----
def flatten(graph):
    """The graph without its group nodes: every link that goes into / out of a group goes to / from the members
    behind its socket instead (a graph with no group is returned as it is)."""
    nodes = graph["nodes"]
    if not any(n["type"] == GROUP for n in nodes.values()):
        return graph

    def source(nid, out, seen=()):
        n = nodes.get(nid)
        if n is None:
            return None
        if n["type"] != GROUP:
            return nid, out
        o = next((o for o in n.get("outputs") or [] if o["name"] == out), None)
        if o is None or (nid, out) in seen:
            return None
        return source(o["from"], o.get("out") or "", seen + ((nid, out),))

    def sinks(nid, socket, seen=()):
        n = nodes.get(nid)
        if n is None:
            return []
        if n["type"] != GROUP:
            return [(nid, socket)]
        i = next((i for i in n.get("inputs") or [] if i["name"] == socket), None)
        if i is None or (nid, socket) in seen:
            return []
        return [t for m, sk in i.get("to") or [] for t in sinks(m, sk, seen + ((nid, socket),))]
    links = []
    for l in graph["links"]:
        a = source(l["from"], l.get("out") or "")
        if a is None:
            continue
        for to, socket in sinks(l["to"], l["socket"]):
            link = {"from": a[0], "to": to, "socket": socket}
            if a[1]:
                link["out"] = a[1]
            links.append(link)
    return {**graph, "nodes": {i: n for i, n in nodes.items() if n["type"] != GROUP}, "links": links}


def make_group(graph, ids, label=None):
    """Box the nodes ids (all at one level, none the output) up in a group node; every link across the border
    goes through a socket of it. Returns the group's id."""
    nodes = graph["nodes"]
    ids = [i for i in ids if i in nodes and nodes[i]["type"] not in (OUTPUT, FRAME)]
    if not ids:
        raise GraphError(tr("沒有可以群組的節點"))
    level = {nodes[i].get("group") for i in ids}
    if len(level) != 1:
        raise GraphError(tr("要群組的節點要在同一層"))
    parent = level.pop()
    inside = set(ids)
    gid = new_node_id(graph, "group")
    group = {"type": GROUP, "label": label or tr("群組", "name"), "x": sum(nodes[i].get("x", 0.0) for i in ids) / len(ids),
             "y": sum(nodes[i].get("y", 0.0) for i in ids) / len(ids), "inputs": [], "outputs": []}
    if parent:
        group["group"] = parent
    ins, outs, links = {}, {}, []
    for l in graph["links"]:
        a, b = l["from"] in inside, l["to"] in inside
        if b and not a:                                           # a link in: one socket per source
            key = (l["from"], l.get("out") or "")
            if key not in ins:
                n = len(group["inputs"]) + 1
                label_in = dict(sockets(nodes[l["to"]])).get(l["socket"]) or tr("輸入 {n}").format(n=n)
                group["inputs"].append({"name": f"in{n}", "label": label_in, "to": []})
                ins[key] = group["inputs"][-1]
                links.append({**l, "to": gid, "socket": ins[key]["name"]})
            ins[key]["to"].append([l["to"], l["socket"]])
        elif a and not b:                                         # a link out: one socket per member output
            key = (l["from"], l.get("out") or "")
            if key not in outs:
                n = len(group["outputs"]) + 1
                group["outputs"].append({"name": f"out{n}", "label": tr("輸出 {n}").format(n=n), "from": key[0], "out": key[1]})
                outs[key] = group["outputs"][-1]
            links.append({**l, "from": gid, "out": outs[key]["name"]})
        else:
            links.append(l)
    graph["links"] = links
    graph["nodes"][gid] = group
    for i in ids:
        nodes[i]["group"] = gid
    return gid


def members(graph, gid):
    return [i for i, n in graph["nodes"].items() if n.get("group") == gid]


def ungroup(graph, gid):
    """Take group gid apart: its members go to the group's level and its links are joined again."""
    g = graph["nodes"].get(gid)
    if g is None or g["type"] != GROUP:
        raise GraphError(tr("這不是群組"))
    links = []
    for l in graph["links"]:
        if l["to"] == gid:
            i = next((i for i in g.get("inputs") or [] if i["name"] == l["socket"]), None)
            links += [{**l, "to": m, "socket": s} for m, s in (i or {}).get("to") or []]
        elif l["from"] == gid:
            o = next((o for o in g.get("outputs") or [] if o["name"] == (l.get("out") or "")), None)
            if o is not None:
                link = {**l, "from": o["from"]}
                link.pop("out", None)
                if o.get("out"):
                    link["out"] = o["out"]
                links.append(link)
        else:
            links.append(l)
    graph["links"] = links
    for i in members(graph, gid):
        if g.get("group"):
            graph["nodes"][i]["group"] = g["group"]
        else:
            graph["nodes"][i].pop("group", None)
    del graph["nodes"][gid]


def group_input(graph, gid, member, socket, name=None):
    """Feed socket of member from the group's input name (a new one when None): what fed it inside goes."""
    g = graph["nodes"][gid]
    if graph["nodes"].get(member, {}).get("group") != gid:
        raise GraphError(tr("節點不在這個群組裡"))
    if socket not in [s for s, _ in sockets(graph["nodes"][member])]:
        raise GraphError(tr("這個節點沒有這個輸入"))
    for i in g["inputs"]:
        i["to"] = [t for t in i["to"] if t != [member, socket]]
    graph["links"] = [l for l in graph["links"] if not (l["to"] == member and l["socket"] == socket)]
    entry = next((i for i in g["inputs"] if i["name"] == name), None)
    if entry is None:
        n = 1
        while any(i["name"] == f"in{n}" for i in g["inputs"]):
            n += 1
        entry = {"name": name or f"in{n}", "label": dict(sockets(graph["nodes"][member])).get(socket) or tr("輸入 {n}").format(n=n), "to": []}
        g["inputs"].append(entry)
    entry["to"].append([member, socket])
    _tidy_group(graph, gid)
    return entry["name"]


def group_output(graph, gid, member, out="", name=None):
    """The group's output name (a new one when None) is member's output out."""
    g = graph["nodes"][gid]
    node = graph["nodes"].get(member)
    if node is None or node.get("group") != gid or not has_output(node):
        raise GraphError(tr("節點不在這個群組裡"))
    entry = next((o for o in g["outputs"] if o["name"] == name), None)
    if entry is None:
        n = 1
        while any(o["name"] == f"out{n}" for o in g["outputs"]):
            n += 1
        entry = {"name": name or f"out{n}", "label": tr("輸出 {n}").format(n=n)}
        g["outputs"].append(entry)
    entry["from"], entry["out"] = member, out or ""
    return entry["name"]


def group_unplug(graph, gid, member=None, socket=None, output=None):
    """Cut member's socket from the group's input, or take away the group's output named output."""
    g = graph["nodes"][gid]
    if output is not None:
        g["outputs"] = [o for o in g["outputs"] if o["name"] != output]
        graph["links"] = [l for l in graph["links"] if not (l["from"] == gid and (l.get("out") or "") == output)]
        return
    for i in g["inputs"]:
        i["to"] = [t for t in i["to"] if t != [member, socket]]
    _tidy_group(graph, gid)


def _tidy_group(graph, gid):
    """Inputs nothing is behind any more go (with the links that fed them)."""
    g = graph["nodes"][gid]
    gone = {i["name"] for i in g["inputs"] if not i["to"]}
    g["inputs"] = [i for i in g["inputs"] if i["name"] not in gone]
    graph["links"] = [l for l in graph["links"] if not (l["to"] == gid and l["socket"] in gone)]


def prune_groups(graph):
    """After nodes were removed: group sockets that lead to a missing node go."""
    nodes = graph["nodes"]
    for gid, g in list(nodes.items()):
        if g["type"] != GROUP:
            continue
        for i in g["inputs"]:
            i["to"] = [t for t in i["to"] if t[0] in nodes]
        _tidy_group(graph, gid)
        dead = [o["name"] for o in g["outputs"] if o["from"] not in nodes]
        g["outputs"] = [o for o in g["outputs"] if o["name"] not in dead]
        graph["links"] = [l for l in graph["links"] if not (l["from"] == gid and (l.get("out") or "") in dead)]


FRAME_COLORS = {"gray": "#5a5a60", "red": "#a04848", "orange": "#a8742e", "green": "#4a8a52", "blue": "#3f6fa8", "purple": "#7a5aa0"}


def frame_defaults(node):
    """A frame (框架 / 註解): the box, its label, the note written in it and its colour."""
    return {"type": FRAME, "w": float(node.get("w", 320.0)), "h": float(node.get("h", 200.0)), "label": node["label"] if "label" in node else tr("框架", "name"),
            "text": node.get("text", ""), "color": node.get("color", "gray") if node.get("color", "gray") in FRAME_COLORS else "gray"}


def ordered(graph):
    """Node ids from left to right (then top to bottom): the order their rows are listed in."""
    return sorted(graph["nodes"], key=lambda i: (graph["nodes"][i].get("x", 0.0), graph["nodes"][i].get("y", 0.0), i))


_defs = {}


def node_def(node):
    """FilterDef whose parameters node has: a filter's, or a shape made from a built-in one; else None."""
    return _nt.of(node).definition(node)


def programs_needed(proj):
    """{(filter key, baked values): the filter's name} of the shaders the node effects of project proj run (every clip's, compounds
    included), as the graphs' settings choose them: what opening the project compiles (the progress bar counts it against fx.compiled)."""
    from .. import project                     # (project imports this module)
    out = {}
    for c in project.all_clips(proj):
        for e in c.get("effects") or ():
            g = e.get("graph") if e.get("filter") == fx.GRAPH else None
            if not g:
                continue
            params = e.get("params") or {}
            for nid, node in flatten(g)["nodes"].items():
                if node["type"] == SOUND_LEVEL:                # (drawn as a 數值 node)
                    node = {"type": FILTER, "ref": CONSTANTS["float"]}
                d = node_def(node) if node["type"] == FILTER else None
                if d is None or d.error or getattr(d, "cpu_only", False):       # (a value node has no shader)
                    continue
                values = {p.name: fx.uniform_value(p, params.get(f"{nid}.{p.name}"), 0.0) for p in d.params if p.name in d.bakes}
                out[(d.key(), fx.baked_values(d, values))] = d.name
    return out


def exposed_params(graph):
    """The effect's own parameters (what its 參數輸入 node gives) as fx.Param rows: all a 路徑效果's panel shows, like a node effect's."""
    return [fx.Param(expose_key(x["name"]), x["type"], exposed_default(x), x["lo"], x["hi"], x["label"], x.get("items") or ())
            for x in exposed(graph)]


def virtual_def(e):
    """A FilterDef whose parameters are those of every filter node of effect e's graph, named
    "<node>.<parameter>" and in a panel (@panel) of the node each (so the effects panel, keyframes and the
    numbers lists treat a graph like any filter)."""
    g = e["graph"]
    rows = []
    for nid in ordered(g):
        n = g["nodes"][nid]
        d = node_def(n)
        if d is not None:
            rows.append((nid, n.get("mute"), d))
    bound = binds(g)
    own = exposed(g)
    key = (tuple((nid, mute, d.key(), d.error) for nid, mute, d in rows), tuple(sorted(bound)),
           tuple((x["name"], x["label"], x["type"], x["lo"], x["hi"], tuple(x.get("items") or ())) for x in own))
    hit = _defs.get(key)
    if hit is not None:
        return hit
    params, panels = [], []
    for x in own:                                              # the effect's own parameters first
        params.append(fx.Param(expose_key(x["name"]), x["type"], exposed_default(x), x["lo"], x["hi"], x["label"],
                               x.get("items") or ()))
    for nid, mute, d in rows:
        name = f"{d.name}（{nid}）"
        panels.append((name, False))
        for q in d.params:
            if (nid, PARAM + q.name) in bound:                 # (fed by an effect parameter)
                continue
            c = fx.Param(param_key(nid, q.name), q.type, q.default, q.lo, q.hi, q.label, q.items)
            c.panel = name
            c.enable = [(param_key(nid, o), neg, want) for o, neg, want in q.enable]
            params.append(c)
    out = fx.FilterDef(fx.GRAPH, fx.GRAPH_DEF.name, "", params, fx.GRAPH_DEF.category, fx.GRAPH_DEF.description,
                       panels=panels, error=next((f"{d.name}：{d.error}" for _n, _m, d in rows if d.error), None))
    if len(_defs) > 64:
        _defs.clear()
    _defs[key] = out
    return out


_shape_cache = {}


def shape_image(src, size=512):
    """The picture of a shape source ({"shape", "color"}): the shape in its colour, filling a size x size square
    (the source's frame: where and how big it is on the clip is cx / cy / w / h / rotation, as a picture's).
    QImage, premultiplied; the same image object while its settings are the same."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPolygonF
    import math
    shape = src.get("shape", "rectangle")
    col = [max(0.0, min(1.0, float(x))) for x in (list(src.get("color") or [1, 1, 1, 1]) + [1.0] * 4)[:4]]
    key = (shape, tuple(round(x, 4) for x in col), size)
    hit = _shape_cache.get(key)
    if hit is not None:
        return hit
    img = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor.fromRgbF(*col))
    r = QRectF(0, 0, size, size)
    c = size / 2
    if shape == "ellipse":
        p.drawEllipse(r)
    elif shape == "rounded":
        p.drawRoundedRect(r, size * 0.2, size * 0.2)
    elif shape == "triangle":
        p.drawPolygon(QPolygonF([QPointF(c, 0), QPointF(size, size), QPointF(0, size)]))
    elif shape in ("hexagon", "star"):
        n, inner = (6, 1.0) if shape == "hexagon" else (10, 0.42)
        pts = []
        for i in range(n):
            a = -math.pi / 2 + i * 2 * math.pi / n
            k = 1.0 if shape == "hexagon" or i % 2 == 0 else inner
            pts.append(QPointF(c + math.cos(a) * c * k, c + math.sin(a) * c * k))
        p.drawPolygon(QPolygonF(pts))
    elif shape == "heart":
        path = QPainterPath(QPointF(c, size * 0.95))
        path.cubicTo(QPointF(-size * 0.15, size * 0.55), QPointF(size * 0.1, -size * 0.05), QPointF(c, size * 0.3))
        path.cubicTo(QPointF(size * 0.9, -size * 0.05), QPointF(size * 1.15, size * 0.55), QPointF(c, size * 0.95))
        p.drawPath(path)
    else:
        p.drawRect(r)
    p.end()
    if len(_shape_cache) > 64:
        _shape_cache.clear()
    _shape_cache[key] = img
    return img


def has_output(node):
    if node["type"] == GROUP:
        return bool(node.get("outputs"))
    return node["type"] not in (OUTPUT, FRAME, VIEWER)


def param_of(graph, nid, socket):
    """The Param a socket "param:<name>" of node nid stands for (None: it is not one)."""
    node = graph["nodes"].get(nid)
    if node is None or not socket.startswith(PARAM):
        return None
    k = next((k for k in _nt.of(node).inputs(node, graph, nid) if k.name == socket), None)
    return k.param if k is not None else None


def is_menu_constant(node):
    """Whether node is the 選單 constant (builtin:nodes/menu): its options are the ones of the first menu it is linked into."""
    return node.get("type") == FILTER and node.get("ref") == MENU_REF


def is_curve_constant(node):
    return node.get("type") == FILTER and node.get("ref") == CURVE_REF


def menu_items(graph, nid):
    """The options of 選單 constant nid: those of the menu socket its first link goes into (the link made first stays the one
    that defines it while it exists); [] while it is linked into no menu - the undefined state."""
    for l in graph.get("links", ()):
        node = graph["nodes"].get(l["to"])
        if l["from"] != nid or node is None or not l["socket"].startswith(PARAM):
            continue
        if is_menu_constant(node):                          # (its own options are the blank ones: no recursion)
            q = next((p for p in fx.for_node(node).params if p.name == l["socket"][len(PARAM):]), None)
        else:
            q = param_of(graph, l["to"], l["socket"])
        if q is not None and q.type == "menu" and q.items:
            return list(q.items)
    return []


def menu_constant_param(graph, nid, q):
    """Parameter q of node nid; the choice of a 選單 constant defined by a link (menu_items) with those options instead of its
    eight blank ones, the first the default."""
    node = graph["nodes"].get(nid)
    if q.type != "menu" or node is None or not is_menu_constant(node):
        return q
    items = menu_items(graph, nid)
    if not items:
        return q
    q = copy.copy(q)
    q.items, q.default = items, items[0]
    return q


def takes_picture(graph, nid, socket):
    """Whether a picture (a constant node's, say) can be linked into `socket` of node nid: false for a parameter that only
    the effect's own parameters feed (where a shape or a text sits...)."""
    node = graph["nodes"].get(nid)
    if node is None:
        return False
    if socket in WORDS.values():
        return is_text(node)
    if node["type"] in WORDS:
        return False
    if node["type"] == SOUND_SOURCE or (socket == SOUND_SOCKET and hears(node)):
        return False
    p = param_of(graph, nid, socket)
    if p is None:
        return True
    if is_drawn(node):                                       # (a shape's or a text's values, and where it sits, are read once)
        return p.type in fx.SOURCE_TYPES + CONTROL_TYPES + (VECTOR_TYPES if is_vecop(node) else ())
    return p.type in fx.SOURCE_TYPES + CONTROL_TYPES + VECTOR_TYPES


MENU_REF, CURVE_REF = "builtin:nodes/menu", "builtin:nodes/curve"
CONSTANTS = {"menu": MENU_REF, "curve": CURVE_REF, "float": "builtin:nodes/value", "int": "builtin:nodes/integer", "bool": "builtin:nodes/boolean",
             "color": "builtin:nodes/rgb", "vector": "builtin:nodes/vector"}       # (the constant node for a kind of socket)


_SHOWN_KIND = {"image": "color", "outline": "color", "string": "color", "font": "color", "vec2": "vector", "vec3": "vector",
               "curve": "color", "gradient": "color", "any": "color"}


def socket_kind(graph, nid, socket):
    """What input `socket` of node nid takes, as the editor colours it: "float", "int", "bool", "color", "vector" or "menu" (a
    picture: "color"), "sound", or "soundpick" (a 聲音來源's own). The socket's real kind is nodetypes.input_socket(...).kind."""
    node = graph["nodes"].get(nid)
    if node is None:
        return "color"
    if node["type"] == SOUND_SOURCE:
        return "soundpick"
    k = _nt.input_socket(graph, nid, socket)
    return "color" if k is None else _SHOWN_KIND.get(k.kind, k.kind)


# -- the shape of a socket (Blender's): a circle holds one value (0-D), a diamond a value for every pixel (a field) -------------
SINGLE_NODES = ("value", "integer", "boolean", "rgb", "vector", "integer_vector", "menu", "curve", "random_value", "index")      # builtin:nodes/<these> give one value


def is_fixed_value(node):
    """Whether node is a constant that takes nothing in (數值, 整數, 顏色, 向量, 選單, 曲線 ...: what it gives is typed on it)."""
    ref = node.get("ref", "")
    return node["type"] == FILTER and ref.startswith("builtin:nodes/") and ref.rpartition("/")[2] in SINGLE_NODES \
        and ref.rpartition("/")[2] not in ("random_value", "index")


def is_constant(node):
    """Whether node is a constant (builtin:nodes/value, integer, boolean, rgb, vector, menu, curve ...): it gives a value, it reads no picture."""
    ref = node.get("ref", "")
    return node["type"] == FILTER and (ref.startswith("builtin:nodes/") and ref.rpartition("/")[2] in SINGLE_NODES
                                       or fx.is_cpu_only(ref) and not fx.get(ref).dynamic)      # (a value node reads no picture; one with inputs to add shows them)


def output_shape(graph, nid, out=""):
    """What output `out` of node nid gives: "single" (one number, colour or switch: a constant, a parameter of the effect)
    or "field" (a picture - or a number that changes over the picture)."""
    k = _nt.output_socket(graph or {}, nid, out)
    return k.shape if k is not None else "field"


def input_shape(graph, nid, socket):
    """What input `socket` of node nid takes: "field" (a picture), "either" (a number or colour that may be one value or a
    picture read at every pixel) or "single" (a whole number, switch, choice or vector: a picture linked in is read once, at its
    middle)."""
    k = _nt.input_socket(graph or {}, nid, socket)
    return k.shape if k is not None else "field"


def socket_value(graph, params, nid, socket):
    """The value of the number / colour / switch `socket` of filter node nid stands for - its field's (None: it has none)."""
    node = graph["nodes"].get(nid)
    if node is not None and is_drawn(node) and socket.startswith(PARAM):
        p = param_of(graph, nid, socket)
        if p is None:
            return None
        v = params.get(param_key(nid, p.name), p.default)
        return curves.value(v, 0) if curves.is_animated(v) else v
    if node is None or node["type"] != FILTER:
        return None
    name = socket[len(PARAM):] if socket.startswith(PARAM) else fx.for_node(node).input_param.get(socket)
    p = param_of(graph, nid, PARAM + name) if name else None
    if p is None:
        return None
    v = params.get(param_key(nid, name), p.default)
    return curves.value(v, 0) if curves.is_animated(v) else v


def constant_params(ref, value):
    """{parameter: value} a constant node `ref` (builtin:nodes/value, rgb, ...) starts with so that it gives `value` - what
    the socket it is made for held (Blender: a Value node made from a socket keeps the socket's value). {} when it does
    not fit."""
    name = ref.rpartition("/")[2]
    nums = isinstance(value, (int, float)) and not isinstance(value, bool)
    vec = isinstance(value, (list, tuple)) and len(value) >= 3 and all(isinstance(x, (int, float)) for x in value)
    if name == "value" and (nums or isinstance(value, bool)):
        return {"value": float(value)}
    if name == "integer" and (nums or isinstance(value, bool)):
        return {"value": int(round(float(value)))}
    if name == "boolean" and (nums or isinstance(value, bool)):
        return {"value": bool(value)}
    if name == "menu" and isinstance(value, str):
        return {"choice": value}
    if name == "curve" and isinstance(value, (list, tuple)):
        return {"curve": copy.deepcopy(list(value))}
    if name == "rgb" and vec:
        return {"color": [float(x) for x in value[:3]] + [float(value[3]) if len(value) > 3 else 1.0]}
    if name == "vector" and vec:
        return {"vector": [float(x) for x in value[:3]]}
    if name == "integer_vector" and vec:
        return dict(zip("xyz", (int(round(float(x))) for x in value[:3])))
    return {}


def canonical(graph, nid, socket):
    """The name socket `socket` of node nid is stored by. A number input that stands for a parameter (數學's A: the input "src", the
    field value_a) is one socket, named by the input; "param:value_a" is its older spelling."""
    node = graph["nodes"].get(nid)
    if node is not None and node.get("type") == FILTER and socket.startswith(PARAM):
        name = socket[len(PARAM):]
        alias = fx.for_node(node).param_input.get(name)
        if alias is not None:
            return alias
    return socket


def spellings(graph, nid, socket):
    """Every name a link into `socket` of node nid may be stored by (canonical: the new one; an older graph's: the parameter's)."""
    socket = canonical(graph, nid, socket)
    node = graph["nodes"].get(nid)
    if node is not None and node.get("type") == FILTER and not socket.startswith(PARAM):
        alts = fx.for_node(node).input_alts.get(socket)
        if alts:
            return (socket,) + tuple(PARAM + pn for pn in alts)
    return (socket,)


def socket_param(graph, nid, socket):
    """The Param socket `socket` of node nid stands for: a "param:<name>" socket's, or the field of a number input (None: none)."""
    k = _nt.input_socket(graph, nid, socket)
    return k.param if k is not None else None


def connect(graph, src, dst, socket, out=None):
    """Link output `out` of node src (a parameter of the effect, when src is a 參數輸入 or the 輸入) into `socket` of node dst,
    replacing what was there. Nothing is refused for its kind (眾生平等): where the two kinds have a conversion the value is
    converted (kinds.py), where they have none - or the link closes a loop - the link is stored all the same, validate.problems
    says why it is wrong, the editor draws it red and the effect is not rendered while it is there.
    GraphError only for what cannot be stored: a node, a socket or a parameter that is not there."""
    nodes = graph["nodes"]
    if src not in nodes or dst not in nodes or not has_output(nodes[src]):
        raise GraphError(tr("找不到這個節點"))
    socket = canonical(graph, dst, socket)
    if socket not in [s for s, _ in sockets(nodes[dst])]:
        raise GraphError(tr("這個節點沒有這個輸入"))
    if gives_params(nodes[src], out):
        if not any(x["name"] == out for x in exposed(graph)):
            raise GraphError(tr("找不到這個參數"))
    elif out not in [o for o, _ in outputs(nodes[src])]:
        out = outputs(nodes[src])[0][0]
    link = {"from": src, "to": dst, "socket": socket}
    if out:
        link["out"] = out
    graph["links"] = [l for l in graph["links"] if not (l["to"] == dst and l["socket"] in spellings(graph, dst, socket))] + [link]


# -- sound links --------------------------------------------------------------------------------------
def _gives_sound(nodes, feed, nid, seen=()):
    """Whether node nid of a flat graph gives a sound (None: a reroute nothing feeds, which may carry either)."""
    t = nodes[nid]["type"]
    if t != REROUTE:
        return t == SOUND_SOURCE
    up = feed.get((nid, "src"))
    return None if up is None or up not in nodes or up in seen else _gives_sound(nodes, feed, up, seen + (nid,))


def sounds_crossed(graph):
    """Whether a link of graph takes a sound where a picture or a number goes, or the other way round."""
    graph = flatten(graph)
    nodes = graph["nodes"]
    if not any(n["type"] == SOUND_SOURCE or hears(n) for n in nodes.values()):
        return False
    feed = {(l["to"], l["socket"]): l["from"] for l in graph["links"]}
    for l in graph["links"]:
        a, b = l["from"], l["to"]
        if a not in nodes or b not in nodes or nodes[b]["type"] == REROUTE:
            continue
        gives = False if l.get("out") and gives_params(nodes[a], l["out"]) else _gives_sound(nodes, feed, a)
        if gives is not None and gives != (hears(nodes[b]) and l["socket"] == SOUND_SOCKET):
            return True
    return False


def sound_value(level, channel):
    """What an effect parameter of type "sound" holds ("": nothing chosen)."""
    return f"{level}/{channel}" if level and channel else ""


def sound_parts(value):
    """(level id, channel id) of a "sound" parameter's value ("", "" when it holds none)."""
    level, _, channel = str(value or "").partition("/")
    return (level, channel) if level and channel else ("", "")


def sound_choice(graph, sources, params, nid):
    """(level id, channel id) 聲音來源 node nid hears: the effect parameter linked into it (params: the effect's), else
    its own choice (sources); "", "" when none is chosen."""
    graph = flatten(graph)
    name = binds(graph).get((nid, SOUND_PICK))
    if name is None:
        got = (sources or {}).get(nid) or {}
        return got.get("level") or "", got.get("channel") or ""
    key = expose_key(name)
    if params is not None and key in params:
        return sound_parts(curves.value(params[key], 0))
    return sound_parts(next((x["default"] for x in exposed(graph) if x["name"] == name), ""))


def sound_parameter(graph, nid):
    """The name of the effect parameter of type "sound" analysis node nid of a flat graph hears straight (a row of a 參數輸入 linked
    into its 聲音, through 繞線 or not); None when it hears a 聲音來源 node, or nothing."""
    nodes = graph["nodes"]
    feed = {(l["to"], l["socket"]): (l["from"], l.get("out") or "") for l in graph["links"]}
    at, seen = feed.get((nid, SOUND_SOCKET)), set()
    while at is not None and at[0] in nodes and at not in seen:
        seen.add(at)
        node = nodes[at[0]]
        if gives_params(node, at[1]):
            x = next((x for x in exposed(graph) if x["name"] == at[1]), None)
            return at[1] if x is not None and x.get("type") == "sound" else None
        if node["type"] != REROUTE:
            return None
        at = feed.get((at[0], "src"))
    return None


def sound_source(graph, nid):
    """The id of the 聲音來源 node analysis node nid of a flat graph hears (None: nothing is wired to it)."""
    nodes = graph["nodes"]
    feed = {(l["to"], l["socket"]): l["from"] for l in graph["links"]}
    at, seen = feed.get((nid, SOUND_SOCKET)), set()
    while at in nodes and at not in seen:
        if nodes[at]["type"] == SOUND_SOURCE:
            return at
        if nodes[at]["type"] != REROUTE:
            return None
        seen.add(at)
        at = feed.get((at, "src"))
    return None


def _measured(graph, params, heard, given):
    """graph with every 電平 → 數值 node and every 路徑量測 node made a 數值 node holding heard(its id) - the number at the moment
    being drawn, put into params while the evaluation runs (given: what _evaluate_given puts back) - and every sound link gone (a
    波形 or 頻譜 node's picture is a source's: the renderer draws it; the outlines into a 路徑量測 are measured by the renderer)."""
    levels = {i for i, n in graph["nodes"].items() if n["type"] == SOUND_LEVEL or is_number_node(n)}
    deaf = {i for i, n in graph["nodes"].items() if hears(n)}
    if not deaf and not any(is_number_node(graph["nodes"][i]) for i in levels):
        return graph
    for nid in levels:
        key = param_key(nid, "value")
        if given is not None:
            given.setdefault(key, params.get(key, _MISSING))
        params[key] = float(heard(nid)) if heard else 0.0
    return {**graph, "nodes": {i: {"type": FILTER, "ref": CONSTANTS["float"]} if i in levels else n for i, n in graph["nodes"].items()},
            "links": [l for l in graph["links"] if not (l["to"] in deaf and l["socket"] == SOUND_SOCKET) and l["to"] not in levels]}


def expose(graph, params, src, dst, socket, sources=None):
    """Make a new effect parameter out of parameter socket of node dst and bind it (a link from node src, a
    參數輸入 node): it starts at the value the parameter had and takes its name, range and choices. Returns its
    name. (params: the effect's e["params"].)"""
    dnode = graph["nodes"].get(dst) or {}
    if dnode.get("type") == REROUTE:                      # (onto a reroute: the parameter of the first socket it feeds, and the reroute hands it on)
        reroute, seen, todo = dst, set(), [dst]
        while todo and dst == reroute:
            at = todo.pop(0)
            seen.add(at)
            for l in graph["links"]:
                if l["from"] == at:
                    if (graph["nodes"].get(l["to"]) or {}).get("type") == REROUTE:
                        if l["to"] not in seen:
                            todo.append(l["to"])
                    elif param_of(graph, l["to"], l["socket"]) is not None:
                        dst, socket = l["to"], l["socket"]
                        break
        if dst == reroute:                                  # (it feeds nothing yet: a number parameter, its kind can change later)
            name = add_exposed(graph, params, "float")
            graph["links"] = [l for l in graph["links"] if not (l["to"] == reroute and l["socket"] == "src")]
            graph["links"].append({"from": src, "to": reroute, "socket": "src", "out": name})
            return name
        kept = next(l for l in graph["links"] if l["to"] == dst and l["socket"] == socket)          # (the link from the reroute stays)
        name = expose(graph, params, src, dst, socket, sources)
        names = spellings(graph, dst, socket)
        kept = {**kept, "socket": names[0]}
        graph["links"] = [kept if l["to"] == dst and l["socket"] in names else l for l in graph["links"]
                          if not (l["to"] == reroute and l["socket"] == "src")]
        graph["links"].append({"from": src, "to": reroute, "socket": "src", "out": name})
        return name
    own = dnode.get("type") in WORDS and socket == WORD_VALUE        # (a string / font node's own value)
    if own:
        socket = WORDS[dnode["type"]]
    words = own or socket in WORDS.values() and is_text(dnode)
    pick = socket == SOUND_PICK and (graph["nodes"].get(dst) or {}).get("type") == SOUND_SOURCE
    p = word_param(socket) if words else fx.Param(SOUND_PICK, "sound", "", label="聲音來源") if pick else param_of(graph, dst, socket)
    if p is None or graph["nodes"].get(src, {}).get("type") not in (PARAMS, INPUT):
        raise GraphError(tr("參數只能接到節點的參數插槽"))
    names = {x["name"] for x in exposed(graph)}
    base = {TEXT_SOCKET: "text", FONT_SOCKET: "font"}[socket] if words else "sound" if pick else p.name
    name, n = base, 1
    while name in names:
        n += 1
        name = f"{base}{n}"
    key = param_key(dst, p.name)
    label = p.label
    if words:                                           # (it starts as what the node shows now: its own, a string / font node's or another parameter's)
        was = binds(graph).get((dst, WORD_VALUE if own else socket))
        value = copy.deepcopy(params.get(expose_key(was))) if was else dnode.get("value") if own else constant_into(graph, dst, socket)
        if value is None:
            value = copy.deepcopy(((sources or {}).get(dst) or {}).get("content" if socket == TEXT_SOCKET else "font_path"))
        if value is None:
            value = p.default
        label = p.label if n == 1 else f"{p.label} {n}"
        p.default = copy.deepcopy(curves.value(value, 0))
    elif pick:                                          # (it starts as what the node hears now)
        value = sound_value(*sound_choice(graph, sources, params, dst))
        label = p.label if n == 1 else f"{p.label} {n}"
        p.default = value
    elif getattr(p, "place", False):                      # (where a shape sits is the source's own, not a node parameter)
        v = ((sources or {}).get(dst) or {}).get(p.name, p.default)
        value = copy.deepcopy(curves.value(v, 0) if curves.is_animated(v) else v)
    else:
        value = copy.deepcopy(params.pop(key, p.default))
    if p.type == "menu" and p.items:                    # (a choice of the menu: the first when the value is none of them)
        p.default = p.items[fx.menu_index(p, p.default)]
        value = p.items[fx.menu_index(p, value if value in p.items else p.default)]
    graph.setdefault("exposed", []).append({"name": name, "label": label, "type": p.type, "default": copy.deepcopy(p.default),
                                            "lo": p.lo, "hi": p.hi, "items": list(p.items)})
    params[expose_key(name)] = value
    connect(graph, src, dst, WORD_VALUE if own else socket, name)
    return name


# the parameter types made by hand in the 參數 panel: type -> (label, default, lo, hi); a link needs the very type of the socket
MANUAL_TYPES = {"float": ("浮點", 0.0, 0.0, 1.0), "int": ("整數", 0, 0, 10), "bool": ("開關", False, 0, 1),
                "color": ("顏色", [1.0, 1.0, 1.0, 1.0], 0.0, 1.0), "vec2": ("二維向量", [0.0, 0.0], -1000.0, 1000.0),
                "vec3": ("三維向量", [0.0, 0.0, 0.0], -1000.0, 1000.0),
                "string": ("字串", "文字", 0, 0), "font": ("字體", "", 0, 0), "sound": ("聲音來源", "", 0, 0)}           # (a font's start: the default font, add_exposed)


def manual_default(kind):
    if kind == "font":
        from ..project import DEFAULT_FONT
        return DEFAULT_FONT
    if kind == "string":
        return tr("文字", "name")
    return copy.deepcopy(MANUAL_TYPES[kind][1])


def add_exposed(graph, params, kind, label=None):
    """A new effect parameter made by hand (the 參數 panel's 新增參數) of type kind (MANUAL_TYPES); it is bound to nothing
    until a link from the 參數輸入 node's row of it goes into a socket of that type. Returns its name."""
    if kind not in MANUAL_TYPES:
        raise GraphError(tr("不能新增這種參數"))
    text, _default, lo, hi = MANUAL_TYPES[kind]
    default = manual_default(kind)
    names = {x["name"] for x in exposed(graph)}
    n = 1
    while f"param{n}" in names:
        n += 1
    name = f"param{n}"
    graph.setdefault("exposed", []).append({"name": name, "label": (label or "").strip() or f"{tr(text)} {n}", "type": kind,
                                            "default": copy.deepcopy(default), "lo": lo, "hi": hi, "items": []})
    params[expose_key(name)] = copy.deepcopy(default)
    return name


def remove_exposed(graph, params, name):
    graph["exposed"] = [x for x in exposed(graph) if x["name"] != name]
    graph["links"] = [l for l in graph["links"] if l.get("out") != name]
    params.pop(expose_key(name), None)


def edit_exposed(graph, params, name, fields):
    """Change an effect parameter (the 參數 panel): fields may hold label, type (a number between float and int only), lo, hi,
    default. The value it has now follows the range."""
    x = next((x for x in exposed(graph) if x["name"] == name), None)
    if x is None:
        raise GraphError(tr("找不到這個參數"))
    fields = dict(fields)
    if "label" in fields:
        fields["label"] = str(fields["label"]).strip() or x["label"]
    number = x["type"] in ("float", "int")
    if "type" in fields and fields["type"] != x["type"]:
        if number and fields["type"] in ("float", "int"):
            pass
        elif x["type"] in MANUAL_TYPES and fields["type"] in MANUAL_TYPES:
            _t, _d, lo, hi = MANUAL_TYPES[fields["type"]]
            default = manual_default(fields["type"])
            was = [l for l in graph["links"] if l.get("out") == name]      # (its links: the ones that still fit the new kind stay, the rest are cut)
            graph["links"] = [l for l in graph["links"] if l.get("out") != name]
            x.update({"type": fields.pop("type"), "default": copy.deepcopy(default), "lo": lo, "hi": hi})
            params[expose_key(name)] = copy.deepcopy(default)
            for l in was:
                try:
                    connect(graph, l["from"], l["to"], l["socket"], name)
                except GraphError:
                    pass
            number = x["type"] in ("float", "int")
        else:
            raise GraphError(tr("這種參數不能改種類"))
    if not number and {"lo", "hi"} & fields.keys():
        raise GraphError(tr("這個參數沒有範圍"))
    x.update({k: v for k, v in fields.items() if k in ("label", "type", "lo", "hi", "default")})
    if x["type"] in ("float", "int"):
        whole = x["type"] == "int"
        conv = (lambda v: int(round(v))) if whole else float
        x["lo"], x["hi"] = conv(x["lo"]), conv(x["hi"])
        if x["lo"] > x["hi"]:
            x["lo"], x["hi"] = x["hi"], x["lo"]
        clamp = lambda v: min(x["hi"], max(x["lo"], conv(v)))
        x["default"] = clamp(x["default"])
        key = expose_key(name)
        v = params.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            params[key] = clamp(v)


def move_exposed(graph, name, delta):
    """Move effect parameter `name` up (-1) or down (1) in the list."""
    xs = graph.get("exposed") or []
    i = next((i for i, x in enumerate(xs) if x["name"] == name), None)
    if i is None:
        raise GraphError(tr("找不到這個參數"))
    j = i + delta
    if 0 <= j < len(xs):
        xs[i], xs[j] = xs[j], xs[i]


def insert_socket(graph, nid, src, dst, socket, out=None):
    """The input of node nid the link src -> dst (socket) would go through, were the node put in the middle of it: its first one
    (parameters left out, unless it has only those: a value node) that what src gives can go into, the node's own output going on into dst. None when the node cannot be
    there: it has no such input or no output, it has links already, or either half would be a wrong link."""
    from . import validate
    nodes = graph["nodes"]
    node = nodes.get(nid)
    if node is None or src not in nodes or dst not in nodes or not has_output(node) or is_fixed_value(node) or node["type"] in WORDS:
        return None
    if any(l["from"] == nid or l["to"] == nid for l in graph["links"]):
        return None
    names = [s for s, _ in sockets(node)]
    main = [s for s in names if not s.startswith(PARAM)]
    for s in main or names:                                    # (a value node's inputs are all parameters: through those)
        trial = dict(graph, links=[dict(l) for l in graph["links"]])
        try:
            connect(trial, src, nid, s, out)
            connect(trial, nid, dst, socket)
        except GraphError:
            continue
        wrong = {p.link for p in validate.problems(trial) if p.link is not None}
        if not any(validate.link_key(l) in wrong for l in trial["links"] if nid in (l["from"], l["to"])):
            return s
    return None


MIX_REF = "builtin:nodes/mix"
_MIX_TYPES = {"vec2": "向量", "vec3": "向量", "float": "浮點", "int": "浮點", "bool": "浮點", "menu": "浮點",
              "image": "顏色", "color": "顏色", "outline": "顏色"}


def adapt_mix(graph, params, nid, socket):
    """A link was just made into `socket` of node nid: a 混合's 資料型態 follows what it brings (a vector: 向量, a number: 浮點, a
    picture or a colour: 顏色) - the user's choice (2026-12-16); its own menu still changes it by hand. Anything else: nothing."""
    node = graph["nodes"].get(nid)
    if node is None or node.get("type") != FILTER or node.get("ref") != MIX_REF or canonical(graph, nid, socket) not in ("src", "b"):
        return
    from . import validate
    link = next((l for l in graph["links"] if l["to"] == nid and l["socket"] in spellings(graph, nid, socket)), None)
    if link is None:
        return
    got = validate.reader(graph).source(link["from"], link.get("out") or "")
    want = _MIX_TYPES.get(got[1].kind) if got else None
    if want is not None:
        params[param_key(nid, "data_type")] = want


def insert_on_link(graph, nid, src, dst, socket, out=None):
    """Put node nid in the middle of the link src -> dst (socket): through its first input that takes what the link carries, and
    its output."""
    nodes = graph["nodes"]
    node = nodes[nid]
    if not sockets(node) or not has_output(node):
        raise GraphError(tr("這個節點不能放在連線上"))
    if any(l["from"] == nid or l["to"] == nid for l in graph["links"]):
        raise GraphError(tr("節點已經有連線"))
    s = insert_socket(graph, nid, src, dst, socket, out)
    if s is None:
        raise GraphError(tr("這個節點不能放在連線上"))
    connect(graph, src, nid, s, out)
    connect(graph, nid, dst, socket)


def dissolve(graph, nid):
    """Delete node nid but keep what goes through it (its first picture input to what its output fed; of a value node with parameters
    alone - the string nodes… - its first one that is no menu: the words, the seconds)."""
    feeds = [l for l in graph["links"] if l["to"] == nid and not l["socket"].startswith(PARAM)]
    if not feeds and is_cpu_only(graph["nodes"][nid]):
        first = next((k.name for k in _nt.of(graph["nodes"][nid]).inputs(graph["nodes"][nid]) if k.kind != "menu"), None)
        feeds = [l for l in graph["links"] if l["to"] == nid and l["socket"] == first]
    main = next((l for l in feeds if l["socket"] == "src"), feeds[0] if feeds else None)
    outs = [l for l in graph["links"] if l["from"] == nid]
    remove_node(graph, nid)
    if main is not None:
        for l in outs:
            try:
                connect(graph, main["from"], l["to"], l["socket"], main.get("out"))
            except GraphError:
                pass


def _copyable(node):
    """A node that goes with a copy: any but the output, and a group only when it is an instance of a VFX Node (its members
    are the tree's: the copy points at the same tree)."""
    return node["type"] != OUTPUT and (node["type"] != GROUP or bool(node.get("vfx")))


def _bare(node):
    """A copy of an instance's node without what the tree gives it (its members' sockets)."""
    node = copy.deepcopy(node)
    if node["type"] == GROUP:
        node["inputs"] = [{"name": x["name"], "label": x.get("label", x["name"])} for x in node.get("inputs") or []]
        node["outputs"] = [{"name": x["name"], "label": x.get("label", x["name"])} for x in node.get("outputs") or []]
    return node


def duplicate(graph, ids, dx=40.0, dy=40.0):
    """Copies of the nodes ids (with the links among them); returns {old id: new id}."""
    ids = [i for i in ids if i in graph["nodes"] and _copyable(graph["nodes"][i])]
    made = {}
    for i in ids:
        node = _bare(graph["nodes"][i])
        node["x"], node["y"] = node.get("x", 0.0) + dx, node.get("y", 0.0) + dy
        made[i] = add_node(graph, node, node["x"], node["y"], base=i.rsplit("/", 1)[-1].rstrip("0123456789") or "node")
    for l in list(graph["links"]):
        if l["from"] in made and l["to"] in made:
            graph["links"].append({**l, "from": made[l["from"]], "to": made[l["to"]]})
    return made


def pack(graph, ids, params=None, sources=None):
    """What copying nodes ids takes along (to paste in this or another graph): the nodes, the links among them,
    their settings and pictures."""
    ids = [i for i in ids if i in graph["nodes"] and _copyable(graph["nodes"][i])]
    out = {"nodes": {i: {k: v for k, v in _bare(graph["nodes"][i]).items() if k != "group"} for i in ids},
           "links": [copy.deepcopy(l) for l in graph["links"] if l["from"] in ids and l["to"] in ids],
           "params": {}, "sources": {i: copy.deepcopy(sources[i]) for i in ids if i in (sources or {})}}
    for k, v in (params or {}).items():
        if k.partition(".")[0] in ids:
            out["params"][k] = copy.deepcopy(v)
    return out


def paste(graph, data, x=0.0, y=0.0, group=None):
    """Put a pack (see pack) in the graph with its top left corner at (x, y); returns {old id: new id}. The
    caller copies params and sources under the new ids."""
    nodes = data["nodes"]
    if not nodes:
        return {}
    x0 = min(n.get("x", 0.0) for n in nodes.values())
    y0 = min(n.get("y", 0.0) for n in nodes.values())
    made = {}
    for i, n in nodes.items():
        node = _bare(n)
        node["x"], node["y"] = node.get("x", 0.0) - x0 + x, node.get("y", 0.0) - y0 + y
        if group:
            node["group"] = group
        made[i] = add_node(graph, node, node["x"], node["y"], base=i.rsplit("/", 1)[-1].rstrip("0123456789") or "node")
    for l in data["links"]:
        if l["from"] in made and l["to"] in made:
            graph["links"].append({**copy.deepcopy(l), "from": made[l["from"]], "to": made[l["to"]]})
    return made


def depths(graph):
    """{node id: column} - how many nodes a picture passes before it (0: nothing feeds it)."""
    ins = {}
    for l in graph["links"]:
        ins.setdefault(l["to"], []).append(l["from"])
    out = {}

    def depth(n, seen=()):
        if n in out:
            return out[n]
        if n in seen:
            return 0
        out[n] = 1 + max((depth(f, seen + (n,)) for f in ins.get(n, [])), default=-1)
        return out[n]
    for n in graph["nodes"]:
        depth(n)
    return out


def disconnect(graph, dst, socket):
    names = spellings(graph, dst, socket)
    graph["links"] = [l for l in graph["links"] if not (l["to"] == dst and l["socket"] in names)]


def _same_choice(params, key, old, new):
    """The choice `old` of menu parameter `key` by its name now, its keyframes' too."""
    v = params.get(key)
    if v == old:
        params[key] = new
    elif isinstance(v, dict):
        for k in v.get("keys") or ():
            if len(k) > 1 and k[1] == old:
                k[1] = new


RANDOM_OUTS = {"浮點": "", "整數": "int", "向量": "vector", "布林": "bool"}     # (隨機值: an output for each 資料型態, as Blender's)


def migrate(graph, params=None):
    """Make every link leave an output its node has: one made before the filter had @output pictures (or from a
    picture it no longer gives) names none, and is the filter's first (what the editor draws and the renderer reads) - a
    隨機值's, the one of its 資料型態 (params: the effect's)."""
    nodes = graph.get("nodes") or {}
    from .zones import bracket_start
    for nid, n in nodes.items():                         # (設定外觀's 外框位置 as KiaseLive's first scenes saved it)
        if is_vecop(n) and n.get("op") == "appearance" and params:
            _same_choice(params, param_key(nid, "align"), "居中", "置中")
    for nid, n in nodes.items():                         # (an old 迴圈終點 finds its 迴圈起點 and they become one zone)
        if is_vecop(n) and n.get("op") == "loop_out" and n.get("pair") is None:
            start = bracket_start(graph, nid)
            if start is not None and nodes[start].get("pair") is None:
                n["pair"], nodes[start]["pair"] = start, nid
    for l in graph.get("links") or []:
        src = nodes.get(l["from"])
        if src is None:
            continue
        if l["socket"].startswith(PARAM) and l["to"] in nodes and (gives_params(src, l.get("out") or "") or reroute_param(graph, l["from"]) is not None):
            l["socket"] = canonical(graph, l["to"], l["socket"])      # (an effect parameter into a number input: stored by the input's name now)
        if src["type"] != FILTER:
            continue
        names = [o for o, _ in outputs(src)]
        if src.get("ref") == "builtin:nodes/random_value" and not l.get("out"):     # (one output then: now the one of its 資料型態)
            want = RANDOM_OUTS.get((params or {}).get(param_key(l["from"], "data_type"), "浮點"), "")
            if want:
                l["out"] = want
        elif names and (l.get("out") or "") not in names:
            l["out"] = names[0]


_MISSING = object()


from . import nodetypes as _nt  # noqa: E402  (at the end: nodetypes reads this module's names)
