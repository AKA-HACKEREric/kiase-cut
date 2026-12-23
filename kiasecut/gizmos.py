"""Handles on the preview for the parameters of an effect that stand for a place, a size or a turn on the picture: the centre of a
swirl, the radius of a bulge, the angle of a spin blur, where a Translate moves to... (編輯控制點 of an effect in the 效果 tab).

Everything here is in the clip's own frame: the origin at the middle of the picture the effects work on, bw x bh canvas px,
y down - the preview maps it to the canvas with the clip's box. A spec says which parameter is what:

  point   a vec2 in the picture's uv (0 - 1, y down; "up": y from the bottom, as Blender's Sun Beams); "input": the @input socket whose
          link takes its place (in a node graph), so no handle while it is linked
  offset  a vec2 in px that moves the picture ("origin": the point param it is measured from; else the middle)
  radius  a float in picture heights, round the point param "about"
  angle   a float in degrees, round "about": the handle sits on the circle of "reach" picture heights (of the param "reach_of"
          times "reach" when that is given), at "start" degrees (screen angle, clockwise from the right) turned by the value
          times "sign"

"when": (parameter, value) - the handle is there only while that parameter has that value."""
import math

from . import curves, fx, project
from .i18n import tr


def point(param, up=False, label=""):
    return {"kind": "point", "param": param, "up": up, "label": label}


def corner(param, label):
    """A corner of 透視: a point (Y up), gone while a link feeds it."""
    return point(param, up=True, label=label)


def offset(param, origin=None):
    return {"kind": "offset", "param": param, "origin": origin}


def radius(param, about):
    return {"kind": "radius", "param": param, "about": about}


def angle(param, about, sign=1, start=0.0, reach=0.3, reach_of=None):
    return {"kind": "angle", "param": param, "about": about, "sign": sign, "start": start, "reach": reach, "reach_of": reach_of}


SPECS = {
    "builtin:bulge": [point("center"), radius("radius", "center")],
    "builtin:swirl": [point("center"), radius("radius", "center"), angle("angle", "center", reach=0.6, reach_of="radius")],
    "builtin:ripple": [point("center")],
    "builtin:kaleidoscope": [point("center"), angle("rotation", "center", sign=-1, reach=0.3)],
    "builtin:zoom_pulse": [point("center")],
    "builtin:zoom_blur": [point("center")],
    "builtin:spin_blur": [point("center"), angle("angle", "center", reach=0.3)],
    "builtin:lens_flare": [point("position")],
    "builtin:blender_glare": [dict(point("sun_position", up=True), when=("type", "Sun Beams"))],
    "builtin:blender_lens_distortion": [{"kind": "lens", "param": "center", "label": ""}],
    "builtin:push_in": [point("from", label="起"), point("to", label="終")],
    "builtin:translate": [offset("offset")],
    "builtin:nodes/split": [point("position", up=True)],
    "builtin:transform": [offset("position", "anchor"), angle("rotation", "anchor", start=-90.0, reach=0.35)],
    "builtin:nodes/corner_pin": [corner("p_ul", "左上"), corner("p_ur", "右上"), corner("p_ll", "左下"), corner("p_lr", "右下")],
}


PARTICLES = "builtin:particle_system"
CAMERA = "builtin:camera"                    # (not a filter: the 攝影機 of a group or compound clip, handles that move it)
ACCEL_SCALE = 0.25                           # the gravity / wind arrow: a px of it is this many px/s² (of a 1080-high canvas)
SPEED_SCALE = 0.25                           # the velocity handle: its distance is the way a particle goes in this many seconds (without forces)


def particle_effect(clip):
    """The particle system of a particle object (clip["asset"]), as an effect with its own handles - None for any other clip."""
    from . import assets
    p = clip.get("asset")
    if not p or p.get("family") != "particles":
        return None
    e = assets.particle_effect(p)
    e["asset"] = True                        # (its handles edit the object's fields, not an effect's parameters)
    return e


def camera_effect(clip, W, H):
    """The camera of a group or compound clip, as an effect with its own handles - None when it has none on. W x H: the size of its picture."""
    from . import camera
    cam = clip.get("camera")
    if camera.is_clip(clip):                           # a 相機 object: its place is the clip's transform, the rest its own; handles over the picture
        tf = clip.get("transform") or {}
        merged = dict(cam, on=True, **{k: tf[k] for k in ("x", "y", "z") if k in tf})
        if not any(k in cam for k in ("tx", "ty", "tz")):                  # (turned by its angles, not looking at a target)
            merged.update({k: tf.get(k, 0.0) for k in ("rot_x", "rot_y", "rotation")})
        return {"id": "camera", "filter": CAMERA, "params": {}, "camera": merged, "W": W, "H": H, "asset": True, "canvas": True}
    if clip.get("type") not in ("group", "compound") or not camera.on(cam):
        return None
    if clip["type"] == "compound":
        comp = clip.get("compound") or {}
        W, H = comp.get("width", W), comp.get("height", H)
    return {"id": "camera", "filter": CAMERA, "params": {}, "camera": cam, "W": W, "H": H, "asset": True}


def camera_handles(e, t, bw, bh):
    """Four handles that stay where they are on the picture - the camera looks at its target, so that is always the middle - and change
    the camera by how far they are dragged: the middle moves it sideways (平移), one beside goes round the target (環繞), one on the other
    side goes nearer or farther (推拉), the one above widens or narrows the angle of view (視角). Clip-local px of the picture."""
    from . import camera
    cam, W, H = e["camera"], e["W"], e["H"]
    k = W / max(bw, 1e-9)                                         # picture px per clip px
    r = 0.22 * bh

    def drag(fn, home):
        return lambda pt, st, snap: {key: round(v, 4) for key, v in fn((pt[0] - home[0]) * k, (pt[1] - home[1]) * k).items()}
    fov0 = float(curves.value(cam.get("fov", camera.FOV), t))
    pos = {"pan": (0.0, 0.0), "orbit": (r, 0.0), "dolly": (-r, 0.0), "fov": (0.0, -r)}
    return [
        _custom("pan", pos["pan"], "cross", tr("平移"), drag(lambda dx, dy: camera.track(cam, t, W, H, dx, dy), pos["pan"])),
        _custom("orbit", pos["orbit"], "round", tr("環繞"), drag(lambda dx, dy: camera.orbit(cam, t, W, H, dx, dy), pos["orbit"]), pos["pan"]),
        _custom("dolly", pos["dolly"], "round", tr("推拉"), drag(lambda dx, dy: camera.dolly(cam, t, W, H, dy), pos["dolly"]), pos["pan"]),
        _custom("fov", pos["fov"], "round", tr("視角"),
                drag(lambda dx, dy: {"fov": min(150.0, max(5.0, fov0 - dy / H * 100.0))}, pos["fov"]), pos["pan"]),
    ]


def _custom(id_, local, style, label, apply, origin=None, **more):
    return dict({"kind": "custom", "item": {"kind": "custom"}, "param": id_, "id": id_, "local": local, "style": style, "label": label,
                 "apply": apply, "range": (0.0, 0.0), "from": origin}, **more)


def particle_handles(e, t, bw, bh):
    """The handles of a particle system e: its place, the size and turn of its emitter, where the particles go (a velocity handle and the
    two edges of the spread), the gravity and the wind as one arrow, the floor. All in the clip-local px of the picture."""
    d = fx.def_of(e)

    def val(name, default=0.0):
        v, par = _value(e, d, name, t)
        if v is not None and par.type == "menu":
            v = fx.menu_index(par, v)
        return default if v is None else v
    k = bh / 1080.0
    ox, oy = float(val("origin_x", 0.5)), float(val("origin_y", 0.5))
    o = ((ox - 0.5) * bw, (oy - 0.5) * bh)
    emitter, rot = int(val("emitter")), math.radians(float(val("erot")))
    ax, ay = (math.cos(rot), math.sin(rot)), (-math.sin(rot), math.cos(rot))
    out = []

    def at(v, along):
        return (o[0] + v[0] * along, o[1] + v[1] * along)

    def along(pt, v):
        return (pt[0] - o[0]) * v[0] + (pt[1] - o[1]) * v[1]

    out.append(_custom("origin", o, "cross", tr("發射位置"),
                       lambda pt, st, snap: {"origin_x": round(pt[0] / bw + 0.5, 4), "origin_y": round(pt[1] / bh + 0.5, 4)}))
    if emitter in (1, 2, 3, 5):
        w = float(val("ewidth"))
        out.append(_custom("ewidth", at(ax, w * k / 2), "square", tr("寬"),
                           lambda pt, st, snap: {"ewidth": round(min(4000.0, abs(along(pt, ax)) * 2 / k), 1)}, o))
    if emitter == 3:
        h = float(val("eheight"))
        out.append(_custom("eheight", at(ay, h * k / 2), "square", tr("高", "gizmo"),
                           lambda pt, st, snap: {"eheight": round(min(4000.0, abs(along(pt, ay)) * 2 / k), 1)}, o))
    if emitter in (1, 3):
        reach = float(val("ewidth")) * k / 2 + 0.06 * bh
        out.append(_custom("erot", at(ax, reach), "round", tr("旋轉"),
                           lambda pt, st, snap: {"erot": round(math.degrees(math.atan2(pt[1] - o[1], pt[0] - o[0])), 1)}, o))
    speed = float(val("speed"))
    length = min(max(speed * k * SPEED_SCALE, 0.07 * bh), 0.45 * bh)
    if bool(val("outward")):                                   # (away from the place: only how fast)
        out.append(_custom("speed", (o[0] + length, o[1]), "round", tr("初速"),
                           lambda pt, st, snap: {"speed": round(min(4000.0, max(0.0, abs(pt[0] - o[0]) / (k * SPEED_SCALE))), 1)}, o))
    else:
        ang, spread = math.radians(float(val("angle"))), float(val("spread"))

        def direction(a):
            return (math.sin(a), -math.cos(a))

        def aim(pt, st, snap):
            dx, dy = pt[0] - o[0], pt[1] - o[1]
            a = math.degrees(math.atan2(dx, -dy))
            if snap:
                a = round(a / 5) * 5 if abs(a - round(a / 15) * 15) > 1.5 else round(a / 15) * 15
            return {"angle": round(a, 1), "speed": round(min(4000.0, math.hypot(dx, dy) / (k * SPEED_SCALE)), 1)}

        def edge(pt, st, snap):
            a = math.degrees(math.atan2(pt[0] - o[0], -(pt[1] - o[1]))) - math.degrees(ang)
            a = abs((a + 180.0) % 360.0 - 180.0)
            return {"spread": round(min(360.0, a * 2), 1)}
        for sign, name in ((1, "spread_b"), (-1, "spread_a")):
            out.append(_custom(name, at(direction(ang + sign * math.radians(spread) / 2), length), "square", tr("散開") if sign > 0 else "", edge, o))
        out.append(_custom("aim", at(direction(ang), length), "round", tr("方向和初速"), aim, o))
    anchor = (0.38 * bw, -0.34 * bh)
    wind, gravity = float(val("wind")), float(val("gravity"))
    out.append(_custom("accel", (anchor[0] + wind * k * ACCEL_SCALE, anchor[1] + gravity * k * ACCEL_SCALE), "arrow", tr("重力／風"),
                       lambda pt, st, snap: {"wind": round(max(-2000.0, min(2000.0, (pt[0] - anchor[0]) / (k * ACCEL_SCALE))), 0),
                                             "gravity": round(max(-3000.0, min(3000.0, (pt[1] - anchor[1]) / (k * ACCEL_SCALE))), 0)}, anchor))
    if bool(val("floor_on")):
        fy = (float(val("floor_y")) - 0.5) * bh
        out.append(_custom("floor", (0.0, fy), "hline", tr("地面"),
                           lambda pt, st, snap: {"floor_y": round(max(0.0, min(1.0, pt[1] / bh + 0.5)), 4)}, None, span=bw))
    return out


VECTOR_POINTS = "vector:movepoints"                 # (not a filter: a 移動點 node's handles, one on every point of the path it moves)
VECTOR_FREE = "vector:freedistort"                  # (not a filter: a 自由扭曲 node's four corner handles)
MAX_POINT_HANDLES = 400
_renderer = None


def _points_renderer():
    global _renderer
    if _renderer is None:
        from . import render
        _renderer = render.Renderer()
    return _renderer


def _vector_input(e, t, bw, bh):
    """(renderer, effect with a drag's values, its graph, the node's id, the outlines that go into the node) for the handles of a path
    node (e: node_effect's stand-in); the outlines are [] when nothing goes in."""
    from . import nodegraph, vector
    nid = e["nid"]
    eff = dict(e["effect"], params=dict(e["effect"]["params"], **{f"{nid}.{k}": v for k, v in e["params"].items()}))      # (with a drag's values)
    graph = eff["graph"]
    node = graph["nodes"][nid]
    r = _points_renderer()
    disp = (bw, bh)
    if nodegraph.is_path_graph(graph):                          # (a 路徑效果: the outline of the clip, after the path effects before this one)
        clip = e.get("clip") or {}
        outline = r.base_outline(clip, t, bw, bh)
        if not outline:
            return r, eff, graph, nid, []
        for before in clip.get("effects") or []:
            if before["id"] == eff["id"]:
                break
            if before.get("filter") == fx.PATHFX and project.effect_on(before, t):
                outline = r.run_pathfx(before, outline, t, disp, 30)
        r.path_in = outline
    with r.clip_lasting((e.get("clip") or {}).get("duration_us")):
        links = {l["socket"]: l["from"] for l in graph["links"] if l["to"] == nid}
        try:
            layers = vector.add([r.vector_layers(eff, graph, links[s], t, disp, 30) for s in nodegraph.vecop_sockets(node) if s in links])
        finally:
            r.path_in = None                                        # (the renderer is shared: no clip's outline left in it)
    return r, eff, graph, nid, layers


def points_handles(e, t, bw, bh):
    """The handles of a 移動點 node (e: node_effect's stand-in): a round handle on every point of the path that goes into it, where the
    node puts it now; dragging one writes how far it is from where the node's own offset and noise put it (the node's "edits")."""
    from . import vector
    r, eff, graph, nid, layers = _vector_input(e, t, bw, bh)
    if not layers:
        return []
    disp = (bw, bh)
    pv = lambda name, d: r.pvalue(eff, graph, nid, t, disp, 30, name, d)
    off = pv("offset", [0.0, 0.0])
    base = vector.moved_points(layers, float(off[0]), float(off[1]), float(pv("amount", 0.0)), float(pv("size", 80.0)), float(pv("seed", 0)),
                               float(pv("phase", 0.0)), (float(pv("sel_from", 0.0)), float(pv("sel_to", 100.0))))
    edits = [list(x) for x in (pv("edits", []) or [])]
    out = []
    for li, lay in enumerate(base):
        subs = [[pt[:2]] for pt in lay.points] if lay.points else [pts for pts, _hands, _closed in vector._anchors(lay.path)]     # (沿路徑取點: one a dot)
        for si, pts in enumerate(subs):
            for idx, (bx, by) in enumerate(pts):
                if len(out) >= MAX_POINT_HANDLES:
                    return out
                mine = next((x for x in edits if x[:3] == [li, si, idx]), None)
                at = (bx + mine[3], by + mine[4]) if mine else (bx, by)

                def apply(pt, st, snap, li=li, si=si, idx=idx, bx=bx, by=by):
                    kept = [x for x in edits if x[:3] != [li, si, idx]]
                    dx, dy = round(pt[0] - bx, 1), round(pt[1] - by, 1)
                    return {"edits": kept + ([[li, si, idx, dx, dy]] if abs(dx) > 0.04 or abs(dy) > 0.04 else [])}
                out.append(_custom(f"p{li}.{si}.{idx}", at, "round", "", apply))
    return out


FREE_CORNERS = ("tl", "tr", "br", "bl")


def free_distort_handles(e, t, bw, bh):
    """The handles of a 自由扭曲 node (e: node_effect's stand-in): a square handle on each of the four corners of the box of what goes
    into it, where the node puts that corner; dragging one writes how far the corner is from the box's (its 左上角位移… vec2). A corner
    whose value comes in by a link has none."""
    from . import nodegraph, vector
    r, eff, graph, nid, layers = _vector_input(e, t, bw, bh)
    if not layers:
        return []
    box = vector.bounds(layers)
    taken = {l["socket"][len(nodegraph.PARAM):] for l in graph["links"] if l["to"] == nid and l["socket"].startswith(nodegraph.PARAM)}
    places = {"tl": (box.left(), box.top()), "tr": (box.right(), box.top()), "br": (box.right(), box.bottom()), "bl": (box.left(), box.bottom())}
    out = []
    for name in FREE_CORNERS:
        if name in taken:
            continue
        v = curves.value(r.pvalue(eff, graph, nid, t, (bw, bh), 30, name, [0.0, 0.0]), t)
        bx, by = places[name]

        def apply(pt, st, snap, name=name, bx=bx, by=by):
            return {name: [round(pt[0] - bx, 1), round(pt[1] - by, 1)]}
        out.append(_custom(name, (bx + float(v[0]), by + float(v[1])), "square", "", apply, (bx, by)))
    return out


def node_effect(e, nid, clip=None):
    """Node nid of node effect e as an effect of its own (its parameters without the node's name), or None when it has no
    handles: not a filter node, or its place is set by a link or by a parameter of the effect."""
    from . import nodegraph
    g = e.get("graph") or {}
    node = (g.get("nodes") or {}).get(nid)
    if node is not None and nodegraph.is_vecop(node) and node.get("op") in ("movepoints", "freedistort"):
        own = {k[len(nid) + 1:]: v for k, v in e["params"].items() if k.startswith(nid + ".")}
        return {"id": e["id"], "filter": VECTOR_POINTS if node["op"] == "movepoints" else VECTOR_FREE, "params": own, "effect": e, "nid": nid,
                "clip": clip}
    if node is None or node.get("type") != nodegraph.FILTER or not has_gizmo(node["ref"]):
        return None
    linked = [l["socket"] for l in g.get("links") or [] if l["to"] == nid]
    taken = {s[len(nodegraph.PARAM):] if s.startswith(nodegraph.PARAM) else "@" + s for s in linked}      # ("@ul": the input ul is linked)
    own = {k[len(nid) + 1:]: v for k, v in e["params"].items() if k.startswith(nid + ".")}
    out = {"id": e["id"], "filter": node["ref"], "params": own, "taken": taken}
    if node["ref"] == CORNER_PIN:              # (a corner fed by a 矢量 node: its value, so the 在平面上 handle knows the plane)
        nodes = g.get("nodes") or {}
        fed = {}
        for l in g.get("links") or []:
            src = nodes.get(l["from"]) or {}
            if l["to"] == nid and l["socket"][len(nodegraph.PARAM):] in CORNERS and src.get("ref") == VECTOR_NODE:
                fed[l["socket"][len(nodegraph.PARAM):]] = e["params"].get(l["from"] + ".vector", [0.0, 0.0, 0.0])
        out["fed"] = fed
    return out


CORNER_PIN, VECTOR_NODE = "builtin:nodes/corner_pin", "builtin:nodes/vector"
CORNERS = ("p_ll", "p_lr", "p_ur", "p_ul")


def square_to_quad(p0, p1, p2, p3):
    """3x3 (numpy, rows) taking the unit square (Y up) to the quad: (0,0) -> p0 lower left, (1,0) -> p1, (1,1) -> p2, (0,1) -> p3 -
    as corner_pin.glsl's."""
    import numpy as np
    d1, d2 = (p1[0] - p2[0], p1[1] - p2[1]), (p3[0] - p2[0], p3[1] - p2[1])
    d3 = (p0[0] - p1[0] + p2[0] - p3[0], p0[1] - p1[1] + p2[1] - p3[1])
    g = h = 0.0
    det = d1[0] * d2[1] - d2[0] * d1[1]
    if abs(d3[0]) + abs(d3[1]) > 1e-7 and abs(det) > 1e-12:
        g = (d3[0] * d2[1] - d2[0] * d3[1]) / det
        h = (d1[0] * d3[1] - d3[0] * d1[1]) / det
    a = (p1[0] - p0[0] + g * p1[0], p1[1] - p0[1] + g * p1[1])
    b = (p3[0] - p0[0] + h * p3[0], p3[1] - p0[1] + h * p3[1])
    return np.array([[a[0], b[0], p0[0]], [a[1], b[1], p0[1]], [g, h, 1.0]])


def plane_of(e, d, t):
    """透視's plane: the 3x3 (numpy) taking the unit square (Y up) to its four corners at clip time t, or None - in 反向, or while a corner
    is linked to something not a 矢量 node (its value is not known here)."""
    import numpy as np
    if e["params"].get("mode", "四角定位") != "四角定位":
        return None
    fed, corners = e.get("fed") or {}, []
    for name in CORNERS:
        if name in e.get("taken", ()):
            if name not in fed:
                return None
            v = _vec(curves.value(fed[name], t))
        else:
            v = _vec(_value(e, d, name, t)[0])
        if not v:
            return None
        corners.append(v)
    m = square_to_quad(*corners)
    return m if abs(np.linalg.det(m)) > 1e-12 else None


def pin_warp(e, d, t, bw, bh):
    """Where 透視 puts the points of the picture it is given: 3x3 (numpy, column vectors) taking a point of the bw x bh picture (px from its
    middle, y down) to the picture it gives (the same) - its 在平面上 place, then the plane. None when not known (see plane_of, or 位置 /
    角度 / 縮放 linked)."""
    import numpy as np
    m = plane_of(e, d, t)
    if m is None or any(k in e.get("taken", ()) for k in ("position", "angle", "zoom")):
        return None
    pos = _vec(_value(e, d, "position", t)[0]) or [0.0, 0.0]
    a = math.radians(float(_value(e, d, "angle", t)[0] or 0.0))
    z = float(_value(e, d, "zoom", t)[0] or 1.0)
    cs, sn = math.cos(a), math.sin(a)
    place = np.array([[cs * z, sn * z, pos[0]], [-sn * z, cs * z, -pos[1]], [0.0, 0.0, 1.0]])     # (as the shader undoes it: turned, sized, moved)
    to_unit = np.array([[1.0 / bw, 0.0, 0.5], [0.0, -1.0 / bh, 0.5], [0.0, 0.0, 1.0]])            # (px, y down -> the square, Y up)
    to_px = np.array([[bw, 0.0, -0.5 * bw], [0.0, -bh, 0.5 * bh], [0.0, 0.0, 1.0]])
    return to_px @ m @ to_unit @ place


def plane_handle(e, d, t, bw, bh):
    """透視's 在平面上 handle: where the picture's middle is on the plane (its 位置 through the four corners); dragged, the point under the
    pointer is taken back onto the plane. None in 反向, while 位置 is linked, or while a corner is linked to something not a 矢量 node."""
    import numpy as np
    if "position" in e.get("taken", ()):
        return None
    m = plane_of(e, d, t)
    pos = _vec(_value(e, d, "position", t)[0])
    if m is None or not pos:
        return None
    inv = np.linalg.inv(m)
    w = m @ np.array([pos[0] / bw + 0.5, pos[1] / bh + 0.5, 1.0])
    if w[2] <= 1e-9:                                           # (past the vanishing line: not on the picture)
        return None
    at = (float((w[0] / w[2] - 0.5) * bw), float((0.5 - w[1] / w[2]) * bh))
    lo, hi = next(((p.lo, p.hi) for p in d.params if p.name == "position"), (-1e5, 1e5))

    def apply(pt, st, snap):
        s = inv @ np.array([pt[0] / bw + 0.5, 0.5 - pt[1] / bh, 1.0])
        if s[2] <= 1e-9:                                       # (the pointer is past the vanishing line: stays where it was)
            return {"position": [round(pos[0], 1), round(pos[1], 1)]}
        x, y = float((s[0] / s[2] - 0.5) * bw), float((s[1] / s[2] - 0.5) * bh)
        return {"position": [round(_clamp(x, lo, hi), 1), round(_clamp(y, lo, hi), 1)]}
    return _custom("position", at, "round", tr("位置"), apply)


MOVERS = ("builtin:nodes/rotate", "builtin:nodes/transform", "builtin:nodes/map_uv", "builtin:transform", "builtin:scale",
          "builtin:translate", "builtin:nodes/flip", "builtin:blender_lens_distortion")     # (what moves a picture in a way not followed here)


def source_warp(e, nid, t, bw, bh):
    """Where the picture of source node nid (a text, a shape, a picture... of node effect e) ends up through the 透視 nodes after it: 3x3
    (numpy, px from the middle, y down), or None - when nothing after it moves the picture, or it is not known how: not every way from it
    to the effect's output goes through the same one 透視 (四角定位, by its 圖像 input), or something else on the way moves pictures."""
    g = e.get("graph") or {}
    nodes, links = g.get("nodes") or {}, g.get("links") or []
    found = set()

    def walk(at, pins, seen):
        if at == "output":
            found.add(pins)
            return
        if at in seen or len(found) > 1:
            return
        for l in links:
            if l["from"] != at:
                continue
            node = nodes.get(l["to"]) or {}
            ref = node.get("ref")
            if ref in MOVERS:
                found.add(("?",))
                continue
            here = pins + ((l["to"],) if ref == CORNER_PIN and l["socket"] == "src" else ())
            walk(l["to"], here, seen | {at})
    walk(nid, (), frozenset())
    if len(found) != 1:
        return None
    pins = next(iter(found))
    if len(pins) != 1 or pins == ("?",):
        return None
    own = node_effect(e, pins[0])
    if own is None:
        return None
    return pin_warp(own, fx.def_of(own), t, bw, bh)


def spec_of(ref):
    return SPECS.get(ref) or []


def has_gizmo(ref):
    return ref in SPECS


def _value(e, d, name, t):
    p = next((q for q in d.params if q.name == name), None)
    if p is None:
        return None, None
    return curves.value(e["params"].get(name, p.default), t), p


def _vec(v, n=2):
    try:
        return [float(x) for x in v][:n]
    except (TypeError, ValueError):
        return None


def local_of_uv(uv, up, bw, bh):
    """Clip-local point of a picture uv (y down, or from the bottom when `up`)."""
    return ((uv[0] - 0.5) * bw, ((1.0 - uv[1] if up else uv[1]) - 0.5) * bh)


def uv_of_local(pt, up, bw, bh):
    v = pt[1] / bh + 0.5
    return (pt[0] / bw + 0.5, 1.0 - v if up else v)


ANCHORS = ("anchor",)                       # vec2 params that are measured from the middle in picture widths / heights (not a uv)


def centre_of(e, d, name, t, bw, bh):
    """Clip-local point a point / anchor param stands for ((0, 0) when it has none)."""
    if name is None:
        return (0.0, 0.0)
    v, p = _value(e, d, name, t)
    uv = _vec(v)
    if uv is None:
        return (0.0, 0.0)
    if name in ANCHORS:
        return (uv[0] * bw, uv[1] * bh)
    return local_of_uv(uv, False, bw, bh)


def origin_of(e, d, item, t, bw, bh):
    """Clip-local origin an offset is measured from: the middle, or the anchor (a vec2 from the middle in picture widths / heights)."""
    if not item.get("origin"):
        return (0.0, 0.0)
    v, _ = _value(e, d, item["origin"], t)
    a = _vec(v)
    return (a[0] * bw, a[1] * bh) if a else (0.0, 0.0)


def shown(e, item):
    """Whether the handle is there with the settings the effect has (its "when")."""
    when = item.get("when")
    return when is None or e["params"].get(when[0]) == when[1]


def handles(e, t, bw, bh):
    """[{"kind", "param", "local": (x, y), "item", ...}] the handles of effect e at clip time t on a bw x bh picture, in their order
    (the preview takes the last under the pointer first: a point is under a radius or an angle that sits on the same spot)."""
    if e["filter"] == PARTICLES:
        return particle_handles(e, t, bw, bh)
    if e["filter"] == CAMERA:
        return camera_handles(e, t, bw, bh)
    if e["filter"] == VECTOR_POINTS:
        return points_handles(e, t, bw, bh)
    if e["filter"] == VECTOR_FREE:
        return free_distort_handles(e, t, bw, bh)
    d = fx.def_of(e)
    out = []
    for item in spec_of(e["filter"]):
        if not shown(e, item) or item["param"] in e.get("taken", ()) or (item.get("input") and "@" + item["input"] in e.get("taken", ())):
            continue
        v, p = _value(e, d, item["param"], t)
        if p is None or v is None:
            continue
        kind = item["kind"]
        if kind == "lens":
            out += lens_handles(e, d, t, bw, bh, v, p)
        elif kind == "point":
            uv = _vec(v)
            if uv:
                out.append({"kind": "point", "item": item, "param": item["param"], "label": item.get("label", ""),
                            "local": local_of_uv(uv, item["up"], bw, bh), "range": (p.lo, p.hi)})
        elif kind == "offset":
            xy = _vec(v)
            if xy:
                ox, oy = origin_of(e, d, item, t, bw, bh)
                out.append({"kind": "offset", "item": item, "param": item["param"], "local": (ox + xy[0], oy + xy[1]),
                            "origin": (ox, oy), "range": (p.lo, p.hi)})
        elif kind == "radius":
            cx, cy = centre_of(e, d, item["about"], t, bw, bh)
            r = float(v)
            out.append({"kind": "radius", "item": item, "param": item["param"], "local": (cx + r * bh, cy), "centre": (cx, cy),
                        "range": (p.lo, p.hi)})
        elif kind == "angle":
            cx, cy = centre_of(e, d, item["about"], t, bw, bh)
            reach = item["reach"]
            if item["reach_of"]:
                rv, _ = _value(e, d, item["reach_of"], t)
                reach *= float(rv)
            phi = math.radians(item["start"] + item["sign"] * float(v))
            out.append({"kind": "angle", "item": item, "param": item["param"], "centre": (cx, cy), "reach": reach * bh,
                        "local": (cx + math.cos(phi) * reach * bh, cy + math.sin(phi) * reach * bh), "value": float(v),
                        "range": (p.lo, p.hi)})
    if e["filter"] == CORNER_PIN:
        h = plane_handle(e, d, t, bw, bh)
        if h:
            out.append(h)
    return out


LENS_REACH = 0.4                            # the distortion handle at full: this many picture heights (times 範圍) from the centre
LENS_DISPERSION_MIN = 0.15                  # the dispersion handle at 0: this part of that, so it does not sit on the centre


def lens_handles(e, d, t, bw, bh, centre_value, centre_param):
    """鏡頭變形 (radial): the centre, a handle to the right of it whose distance is the distortion (middle = 0, the centre = -1, the full
    reach = 1) and one to the left whose distance is the dispersion. Nothing for 水平, which has no centre."""
    if e["params"].get("mode") == "水平":
        return []
    uv = _vec(centre_value)
    if not uv:
        return []
    cx, cy = local_of_uv(uv, False, bw, bh)
    rng, _ = _value(e, d, "range", t)
    reach = LENS_REACH * bh * max(float(rng if rng is not None else 1.0), 0.01)
    dist, _ = _value(e, d, "distortion", t)
    disp, _ = _value(e, d, "dispersion", t)
    dist = _clamp(float(dist or 0.0), -1.0, 1.0)
    disp = _clamp(float(disp or 0.0), 0.0, 1.0)
    centre = (cx, cy)
    out = [{"kind": "point", "item": {"kind": "point", "param": "center", "up": False, "label": ""}, "param": "center", "label": "",
            "local": centre, "range": (centre_param.lo, centre_param.hi)}]

    def far(pt):
        return math.hypot(pt[0] - cx, pt[1] - cy) / reach
    out.append(_custom("distortion", (cx + reach * (1.0 + dist) / 2.0, cy), "round", tr("變形"),
                       lambda pt, st, snap: {"distortion": round(_clamp(2.0 * far(pt) - 1.0, -0.999, 1.0), 3)}, centre))
    lo = LENS_DISPERSION_MIN
    out.append(_custom("dispersion", (cx - reach * (lo + (1.0 - lo) * disp), cy), "round", tr("色散"),
                       lambda pt, st, snap: {"dispersion": round(_clamp((far(pt) - lo) / (1.0 - lo), 0.0, 1.0), 3)}, centre))
    return out


def _clamp(v, lo, hi):
    return min(max(v, lo), hi)


def dragged(h, pt, bw, bh, state, snap=True, turn_snap=None):
    """{param: value} for handle h (from handles()) dragged to the clip-local point pt. state: a dict that belongs to the drag
    (the angle is followed round, turn after turn); snap: points settle on the middle (and a third) of the picture;
    turn_snap(degrees) -> degrees, for the angle."""
    kind, item = h["kind"], h["item"]
    if kind == "custom":                                       # (a particle system's: it knows what it changes)
        return h["apply"](pt, state, snap)
    lo, hi = h["range"]
    if kind == "point":
        u, v = uv_of_local(pt, item["up"], bw, bh)
        if snap:
            u, v = [0.5 if abs(x - 0.5) < 0.012 else x for x in (u, v)]
        return {item["param"]: [round(_clamp(u, lo, hi), 4), round(_clamp(v, lo, hi), 4)]}
    if kind == "offset":
        ox, oy = h["origin"]
        return {item["param"]: [round(_clamp(pt[0] - ox, lo, hi), 1), round(_clamp(pt[1] - oy, lo, hi), 1)]}
    if kind == "radius":
        cx, cy = h["centre"]
        return {item["param"]: round(_clamp(math.hypot(pt[0] - cx, pt[1] - cy) / bh, lo, hi), 4)}
    cx, cy = h["centre"]                                       # angle
    phi = math.degrees(math.atan2(pt[1] - cy, pt[0] - cx))
    last = state.setdefault("phi", math.degrees(math.atan2(h["local"][1] - cy, h["local"][0] - cx)))      # (from where the handle is)
    state.setdefault("value", h["value"])
    step = (phi - last + 180.0) % 360.0 - 180.0                # (the way round is the short one: the value goes on past 180)
    state["phi"] = phi
    value = state["value"] + item["sign"] * step
    value = _clamp(value, lo, hi)
    state["value"] = value
    shown_value = turn_snap(value) if turn_snap else value
    return {item["param"]: round(_clamp(shown_value, lo, hi), 2)}
