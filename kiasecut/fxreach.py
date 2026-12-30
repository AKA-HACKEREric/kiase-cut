"""Where the effects that move a clip's picture (鏡像, Scale, Translate, Transform, 晃動, 鏡頭變形...) read it: more than what shows of
the clip, when it is turned, bigger than the canvas or to one side of it (render.room_round draws that much more)."""
import math

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPolygonF

from . import fx, nodegraph

FLIPS = ("builtin:mirror", "builtin:kaleidoscope")            # (round the clip's own middle)
SHAKE = "builtin:shake"
LENS = "builtin:blender_lens_distortion"
EDGE = 8                                                      # points taken along each edge of what shows: a lens bends them


def minds_frame(e):
    """Whether effect e can work on a picture whose frame is only a part of it (render.framed)."""
    if e.get("filter") == fx.GRAPH:
        return nodegraph.takes_frame(e.get("graph") or {})
    return e.get("filter") != "builtin:ai_denoise" and not fx.by_place(fx.get(e["filter"]))


def _values(ref, params, t, node=""):
    """Filter ref's parameters at time t (node: "<id>." of its node, whose links are not followed)."""
    params = params or {}
    return {p.name: fx.uniform_value(p, params.get(node + p.name), t) for p in fx.get(ref).params}


def _nodes(graph, refs):
    return [(nid, n) for nid, n in (graph.get("nodes") or {}).items() if n.get("ref") in refs]


# -- one effect: functions (x, y) -> (x, y) in the clip's own space (px from its middle, y down) from a point of the result to the
#    one shown there, as its shader has them -----------------------------------------------------------------------------------
def _scaled(kx, ky):
    return lambda x, y: (x * kx, y * ky)


def _mirror(v, w, h, shift):
    across, down = v["flip_x"] or v["sym_x"], v["flip_y"] or v["sym_y"]
    return [_scaled(*way) for way, need in (((-1, 1), across), ((1, -1), down), ((-1, -1), across and down)) if need]


def _every_way(v, w, h, shift):
    return [_scaled(-1, 1), _scaled(1, -1), _scaled(-1, -1)]


def _scale(v, w, h, shift):
    (kx, ky), px, py = (max(k, 0.01) for k in v["factor"]), v["anchor"][0] * w, v["anchor"][1] * h
    return [lambda x, y: (px + (x - px) / kx, py + (y - py) / ky)]


def _translate(v, w, h, shift):
    dx, dy = shift(*v["offset"])                              # (along the canvas, however the clip is turned)
    return [lambda x, y: (x - dx, y - dy)]


def _transform(v, w, h, shift):
    (kx, ky), px, py = (max(k, 0.01) for k in v["factor"]), v["anchor"][0] * w, v["anchor"][1] * h
    a = math.radians(v["rotation"])
    c, s = math.cos(a), math.sin(a)
    ox, oy = px + v["position"][0], py + v["position"][1]
    return [lambda x, y: (px + (c * (x - ox) + s * (y - oy)) / kx, py + (c * (y - oy) - s * (x - ox)) / ky)]


def _shake(v, w, h, shift):
    """The furthest it goes at any time, not where it is now: the layers keep their size."""
    amount, zoom = abs(v["amount"]), max(v["zoom"], 0.01)
    if not v["speed"] and not amount and not v["rotation"]:
        return []

    def at(turn, dx, dy):
        c, s = math.cos(turn) / zoom, math.sin(turn) / zoom
        return lambda x, y: (c * x - s * y + dx, s * x + c * y + dy)
    r = math.radians(v["rotation"])
    return [at(turn, dx, dy) for turn in ((-r, 0.0, r) if r else (0.0,)) for dx in (-amount, amount) for dy in (-amount, amount)]


def _lens(v, w, h, shift):
    if v["mode"] == 1 or v["mirror"]:                         # (水平: a few px; 延伸邊界 turns the picture over at its edge)
        return []
    d, spread = min(max(v["distortion"], -0.999), 1.0), min(max(v["dispersion"], 0.0), 1.0) / 4
    each = [min(max(k, -0.999), 1.0) for k in (d + spread, d - spread)]
    most = max(each)
    out = 1 / (1 + 2 * most) if v["fit"] and most > 0 else 1 / (1 + most)
    size = max(v["range"], 0.01) / 2
    cx, cy = (v["center"][0] - 0.5) * w, (v["center"][1] - 0.5) * h

    def bent(k):
        def at(x, y):
            u, n = out * (x - cx) / (w * size), out * (y - cy) / (h * size)
            by = 2 * out / (1 + math.sqrt(max(0.0, 1 - 4 * k * (u * u + n * n))))
            return cx + (x - cx) * by, cy + (y - cy) * by
        return at
    return [bent(k) for k in each]


MOVES = {FLIPS[0]: _mirror, FLIPS[1]: _every_way, "builtin:scale": _scale, "builtin:translate": _translate, "builtin:transform": _transform,
         SHAKE: _shake, LENS: _lens}


def _graph(e):
    return e.get("graph") or {} if e.get("filter") == fx.GRAPH else None


def graph_margin(e):
    """The part of the frame, on each side, that the nodes of effect e which move the picture may bring in: its 延伸範圍; 0 when there are none."""
    graph = _graph(e)
    return nodegraph.overscan_fraction(graph, e.get("overscan", "auto"), e.get("params")) if graph and nodegraph.moves_picture(graph) else 0.0


def moves(e):
    """Whether effect e can show a part of the clip that lies elsewhere."""
    graph = _graph(e)
    if graph is None:
        return e.get("filter") in MOVES
    return nodegraph.moves_picture(graph) or bool(_nodes(graph, FLIPS + (LENS,))) or nodegraph.cuts_picture(graph)


def flips(e):
    """Whether effect e, or a node of its graph, is one of FLIPS."""
    graph = _graph(e)
    return e.get("filter") in FLIPS if graph is None else bool(_nodes(graph, FLIPS))


def _edge(r):
    at = [i / EDGE for i in range(EDGE)]
    l, t, w, h = r.left(), r.top(), r.width(), r.height()
    return [(l + w * k, t) for k in at] + [(l + w, t + h * k) for k in at] + [(l + w - w * k, t + h) for k in at] + [(l, t + h - h * k) for k in at]


def reads(e, t, r, wt, inv, disp, frame, unit, box=None):
    """r, a part of the picture that effect e of a clip has to give at clip time t, and all it reads for that (px of the picture).
    wt, inv: from the clip's space to the picture and back; disp: its size there; frame: the canvas's size in the picture's px;
    unit: px of the picture to one of the canvas; box: where the clip has anything (its space; None: anywhere)."""
    graph = _graph(e)
    m = graph_margin(e)
    if m:
        more = r.adjusted(-frame[0] * m, -frame[1] * m, frame[0] * m, frame[1] * m)
        r = r.united(more.intersected(wt.mapRect(box))) if box is not None else more
    if graph is not None and nodegraph.cuts_picture(graph):      # (隨機切片 cuts all of the clip, and a piece can come from anywhere on it)
        r = r.united(wt.mapRect(QRectF(-disp[0] / 2, -disp[1] / 2, disp[0], disp[1])))
    if graph is not None:
        made = _every_way(None, *disp, None) if _nodes(graph, FLIPS) else []
        for nid, _n in _nodes(graph, (LENS,)):
            made += _lens(_values(LENS, e.get("params"), t, nid + "."), *disp, None)
    elif e.get("filter") in MOVES:
        def shift(dx, dy):
            p = inv.map(QPointF(dx * unit, dy * unit)) - inv.map(QPointF(0, 0))
            return p.x(), p.y()
        made = MOVES[e["filter"]](_values(e["filter"], e.get("params"), t), *disp, shift)
    else:
        made = []
    if not made:
        return r
    seen = [inv.map(x, y) for x, y in _edge(r)]
    out = QRectF(r)
    for at in made:
        part = QPolygonF([QPointF(*at(x, y)) for x, y in seen])
        if box is not None:
            part = part.intersected(QPolygonF(box))
        if not part.isEmpty():
            out = out.united(wt.map(part).boundingRect())
    return out


def margins_left(effects, w, h, room, frame):
    """{id of an effect: the 延伸範圍 (%) its node graph still has to make for itself} on a w x h px picture given room round it
    (frame: the canvas's size in its px)."""
    W, H = w + room[0] + room[2], h + room[1] + room[3]
    out = {}
    for e in effects:
        m = graph_margin(e)
        if m:
            out[id(e)] = 100 * max(max(m * frame[0] - min(room[0], room[2]), 0.0) / W, max(m * frame[1] - min(room[1], room[3]), 0.0) / H)
    return out


__all__ = ["FLIPS", "LENS", "SHAKE", "flips", "graph_margin", "margins_left", "minds_frame", "moves", "reads"]
