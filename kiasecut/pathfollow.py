"""路徑跟隨 and 父子綁定 (parenting.py, worked out here too): a clip moves along the outline of a shape or pen path clip of its own level.

clip["transform"]["path_id"] = the shape / path clip's id, ["path_progress"] = how far along (0 - 1, a number or a curve: keyframes,
easing, LFOs like any other); the clip's own x / y then are an offset from the point of the path it is at. ["path_loop"]: progress
past 100% (or under 0%) comes round again instead of stopping at the end; ["path_reverse"]: the path is gone along backwards;
["path_shift"]: px of a 1080-high canvas off the path, up for a path running to the right (off its left); ["path_rotate"]: the clip
turns with the way it goes. The outline is the
asset's (assets.outline_d: a path's parts, a rectangle's edge, a star...) as the path clip is placed, scaled and turned - at each
moment, so a moving path takes its followers with it.

resolve(root) is for a private copy that is going to be drawn (the renderer's snapshot, an export's, the preview's): it writes each
follower's x / y as the numbers (or, when anything moves, keyframes at every frame) that put it there, and takes the path_id away so
a second pass leaves it alone. resolved(view) does that on a copy only when something follows.
"""
import copy
import math

from PySide6.QtCore import QPointF
from PySide6.QtGui import QTransform

import numpy as np

from . import assets, camera, curves, numberinfo, parenting, project, propexpr, rack, vector

FIELDS = ("path_id", "path_progress", "path_rotate", "path_loop", "path_reverse", "path_shift")
NOT_PATHS = ("solid", "gradient", "empty", "grid")
MAX_KEYS = 4000
MOVING = ("x", "y", "scale", "scale_y", "rotation", "pivot_x", "pivot_y", "anchor_x", "anchor_y")


def is_follower(c):
    return bool((c.get("transform") or {}).get("path_id") or (c.get("text") or {}).get("on_path")
                or (c.get("camera") or {}).get("look_at"))


def is_path(c):
    """Whether clip c is something a clip can follow: a built-in shape or a pen path."""
    a = c.get("asset")
    return bool(a) and a.get("family") not in NOT_PATHS


def _levels(root):
    """Every list of tracks that is a level of its own: the compounds' (the root one's first); [(tracks, width, height)]."""
    out, seen = [], set()

    def add(tracks, w, h):
        if id(tracks) not in seen:
            seen.add(id(tracks))
            out.append((tracks, w, h))
    add(root["tracks"], root["width"], root["height"])
    for comp in (root.get("compounds") or {}).values():
        add(comp["tracks"], comp.get("width") or root["width"], comp.get("height") or root["height"])
    return out


def _clips(tracks):
    """The clips of one level: its tracks' and those of the groups in them (a compound's are its own level)."""
    for t in project.all_tracks(tracks):
        yield from t["clips"]


def has_followers(root):
    return any(is_follower(c) for tracks, _w, _h in _levels(root) for c in _clips(tracks)) or parenting.has_parents(root)


def candidates(level_tracks):
    """[(id, name)] of the clips of a level that can be followed."""
    return [(c["id"], project.clip_name(c)) for c in _clips(level_tracks) if is_path(c)]


def look_candidates(level_tracks):
    """[(id, name)] of the clips of a level a 相機 object can look at: whatever has a place."""
    return [(c["id"], project.clip_name(c)) for c in _clips(level_tracks) if c.get("transform") is not None]


def _outline(path_clip):
    """The path clip's outline in its own frame (QPainterPath centred on 0, y down), as at its start."""
    q = assets.at(path_clip["asset"], 0)
    qp = vector.parse_d(assets.outline_d(q, q["w"], q["h"]))
    qp.translate(-q["w"] / 2, -q["h"] / 2)
    return qp


def _frame(path_clip, tp, W, H):
    """QTransform of the path clip's frame at its own time tp, as the renderers place it."""
    tf = path_clip.get("transform") or {}
    v = lambda k, d: curves.value(tf.get(k, d), tp)
    sx = v("scale", 1.0)
    sy = curves.value(tf.get("scale_y", tf.get("scale", 1.0)), tp)
    return QTransform().translate(*project.centre_px(tf, tp, W, H)).rotate(v("rotation", 0.0)) \
        .scale(sx * (-1 if curves.on(tf.get("flip_h"), tp) else 1), sy * (-1 if curves.on(tf.get("flip_v"), tp) else 1))


def along(progress, loop=False, reverse=False):
    """Where on the outline (0 - 1 of it) a clip at `progress` is: held at the ends, or with loop round again."""
    u = float(progress)
    if loop and not -1e-9 <= u <= 1 + 1e-9:
        u %= 1.0
    u = min(1.0, max(0.0, u))
    return 1.0 - u if reverse else u


def point_at(path_clip, progress, tp, W, H, outline=None):
    """Canvas point (px) of the path clip's outline `progress` (0 - 1) of the way along, at the path clip's time tp."""
    qp = outline if outline is not None else _outline(path_clip)
    if qp.isEmpty():
        return None
    return _frame(path_clip, tp, W, H).map(qp.pointAtPercent(min(1.0, max(0.0, float(progress)))))


def _angle_at(path_clip, progress, tp, W, H, qp):
    """Degrees (clockwise on the canvas, as a clip's rotation) of the outline's direction at `progress`."""
    frame = _frame(path_clip, tp, W, H)
    e = 0.002
    a, b = min(1.0, max(0.0, progress - e)), min(1.0, max(0.0, progress + e))
    if b - a < 1e-9:
        return 0.0
    pa, pb = frame.map(qp.pointAtPercent(a)), frame.map(qp.pointAtPercent(b))
    return math.degrees(math.atan2(pb.y() - pa.y(), pb.x() - pa.x()))


def progress_near(path_clip, pt, tp, W, H):
    """How far along (0 - 1) the path clip's outline the point nearest to canvas point pt (px) is, at the path clip's time tp."""
    qp = _outline(path_clip)
    if qp.isEmpty():
        return None
    frame = _frame(path_clip, tp, W, H)

    def dist(u):
        q = frame.map(qp.pointAtPercent(u))
        return (q.x() - pt.x()) ** 2 + (q.y() - pt.y()) ** 2
    n = 400
    best = min(range(n + 1), key=lambda i: dist(i / n))
    lo, hi = max(0.0, (best - 1) / n), min(1.0, (best + 1) / n)
    fine = min((lo + (hi - lo) * i / 40 for i in range(41)), key=dist)
    return fine


def _moving(c):
    tf = c.get("transform") or {}
    return any(curves.is_animated(tf.get(k)) for k in MOVING + parenting.FLIPS + ("path_progress", "path_shift")) \
        or tf.get("scale_link") is False


TURNED = ("z", "rot_x", "rot_y")
SWITCHES = ("path_rotate", "path_loop", "path_reverse")     # (each can have keyframes)


def _in_space(p):
    """Whether path clip p stands in depth (a 3D 位置 Z or a 3D 旋轉 X / Y, set or keyframed): its followers then go along it in 3D."""
    tf = p.get("transform") or {}
    return any(curves.is_animated(tf.get(k)) or abs(float(curves.value(tf.get(k, 0.0), 0))) > 1e-9 for k in TURNED)


def _local(p, tp, u, qp):
    """(u, v) px from the middle of path clip p's flat picture of its outline's point `u` of the way along (scaled and flipped as drawn)."""
    tf = p.get("transform") or {}
    sx = curves.value(tf.get("scale", 1.0), tp) * (-1 if curves.on(tf.get("flip_h"), tp) else 1)
    sy = curves.value(tf.get("scale_y", tf.get("scale", 1.0)), tp) * (-1 if curves.on(tf.get("flip_v"), tp) else 1)
    q = qp.pointAtPercent(min(1.0, max(0.0, u)))
    return q.x() * sx, q.y() * sy


def point_in_space(p, u, tp, W, H, qp, shift=0.0):
    """(world point px, unit direction) of path clip p's outline `u` of the way along at its time tp, as the scene places the path (its x, y,
    z and 3D turns); shift: px off the path, to its left (as path_shift)."""
    e = 0.002
    a, b = _local(p, tp, max(0.0, u - e), qp), _local(p, tp, min(1.0, u + e), qp)
    du, dv = b[0] - a[0], b[1] - a[1]
    n = math.hypot(du, dv) or 1.0
    lu, lv = _local(p, tp, u, qp)
    lu, lv = lu + dv / n * shift, lv - du / n * shift
    tf = p.get("transform") or {}
    pa, pb, here = camera.world_of(tf, tp, W, H, [a, b, (lu, lv)])
    d = pb - pa
    dn = float(np.linalg.norm(d))
    return here, (d / dn if dn > 1e-9 else np.array([1.0, 0.0, 0.0]))


def _apply_space(c, p, W, H, fps, qp):
    """A follower of a path that stands in depth, or a 相機 object on any path: x, y and z from where the path is in space; a camera with
    ↻ 跟隨旋轉 looks the way it goes (its target a step ahead along the path's direction)."""
    tf = c["transform"]
    base = {k: tf.get(k, 0.0) for k in ("x", "y", "z")}
    look = bool(tf.get("path_rotate")) and camera.is_clip(c)
    turned = any(curves.is_animated(tf.get(k)) for k in SWITCHES)
    s = H / 2.0

    def at(t):
        back = curves.on(tf.get("path_reverse"), t)
        u = along(curves.value(tf.get("path_progress", 0.0), t), curves.on(tf.get("path_loop"), t), back)
        tp = c["start_us"] + t - p["start_us"]
        shift = curves.value(tf.get("path_shift", 0.0), t) * H / 1080.0
        here, way = point_in_space(p, u, tp, W, H, qp, shift)
        if back:
            way = -way
        pos = {"x": here[0] / (W / 2.0) + curves.value(base["x"], t), "y": -here[1] / s + curves.value(base["y"], t),
               "z": here[2] / s + curves.value(base["z"], t)}
        ahead = None
        if look:
            if not curves.on(tf.get("path_rotate"), t):          # (switched off here by a keyframe: it looks where it does by itself)
                own = c.get("camera") or {}
                if any(k in own for k in ("tx", "ty", "tz")):
                    return pos, {k: curves.value(own.get(k, 0.0), t) for k in ("tx", "ty", "tz")}
                way = camera._rot(*(curves.value(tf.get(k, 0.0), t) for k in ("rot_x", "rot_y", "rotation")))[:, 2]
            w = np.array([pos["x"] * W / 2.0, -pos["y"] * s, pos["z"] * s]) + way * s
            ahead = camera._units(w, W, H, "t")
        return pos, ahead
    dur = max(int(c.get("duration_us") or 0), 1)
    still = not turned and not _moving(p) and not any(curves.is_animated(tf.get(k)) for k in ("path_progress", "path_shift", "x", "y", "z")) \
        and not any(curves.is_animated((p.get("transform") or {}).get(k)) for k in TURNED)
    times = [0] if still else None
    if times is None:
        step = max(1_000_000 / max(fps, 1.0), dur / MAX_KEYS)
        times = [int(i * step) for i in range(int(dur / step) + 1)]
        if times[-1] < dur:
            times.append(dur)
    got = [(t, *at(t)) for t in times]
    for k in ("x", "y", "z"):
        tf[k] = round(got[0][1][k], 5) if still else {"keys": [[t, round(pos[k], 5), 0.0, 0.0, 0.0, 0.0] for t, pos, _a in got]}
    if look:
        cam = c.setdefault("camera", {})
        for k in ("tx", "ty", "tz"):
            cam[k] = round(got[0][2][k], 5) if still else {"keys": [[t, round(a[k], 5), 0.0, 0.0, 0.0, 0.0] for t, _p, a in got]}


def _apply(c, p, W, H, fps):
    tf = c["transform"]
    bx, by = tf.get("x", 0.0), tf.get("y", 0.0)
    if p is None or not is_path(p):
        return
    qp = _outline(p)
    if qp.isEmpty():
        return
    if _in_space(p) or camera.is_clip(c):
        _apply_space(c, p, W, H, fps, qp)
        return
    turn = bool(tf.get("path_rotate"))
    rot = tf.get("rotation", 0.0)
    still = not any(curves.is_animated(tf.get(k)) for k in SWITCHES) and not curves.is_animated(tf.get("path_progress")) and not curves.is_animated(tf.get("path_shift")) and not _moving(p) and not curves.is_animated(bx) \
        and not curves.is_animated(by) and not (turn and curves.is_animated(rot))

    def at(t):
        back, turn = curves.on(tf.get("path_reverse"), t), curves.on(tf.get("path_rotate"), t)
        u = along(curves.value(tf.get("path_progress", 0.0), t), curves.on(tf.get("path_loop"), t), back)
        tp = c["start_us"] + t - p["start_us"]
        pt = point_at(p, u, tp, W, H, qp)
        shift = curves.value(tf.get("path_shift", 0.0), t) * H / 1080.0
        deg = _angle_at(p, u, tp, W, H, qp) + (180.0 if back else 0.0) if turn or shift else 0.0       # (the way it goes)
        a = math.radians(deg)
        x, y = pt.x() + math.sin(a) * shift, pt.y() - math.cos(a) * shift
        return ((x - W / 2) / (W / 2) + curves.value(bx, t), (H / 2 - y) / (H / 2) + curves.value(by, t), deg if turn else 0.0)
    if still:
        x, y, a = at(0)
        tf["x"], tf["y"] = round(x, 5), round(y, 5)
        if turn:
            tf["rotation"] = round(curves.value(rot, 0) + a, 3)
        return
    dur = max(int(c.get("duration_us") or 0), 1)
    step = max(1_000_000 / max(fps, 1.0), dur / MAX_KEYS)
    times = [int(i * step) for i in range(int(dur / step) + 1)]
    if times[-1] < dur:
        times.append(dur)
    xs, ys, rs = [], [], []
    prev = None
    for t in times:
        x, y, a = at(t)
        xs.append([t, round(x, 5), 0.0, 0.0, 0.0, 0.0])
        ys.append([t, round(y, 5), 0.0, 0.0, 0.0, 0.0])
        if turn:
            if prev is not None:                                # (no spin back across the 180° seam)
                a += 360.0 * round((prev - a) / 360.0)
            prev = a
            rs.append([t, round(a + curves.value(rot, t), 3), 0.0, 0.0, 0.0, 0.0])
    tf["x"], tf["y"] = {"keys": xs}, {"keys": ys}
    if turn:
        tf["rotation"] = {"keys": rs}


def _drive(c, names_at, fps):
    """The expression, 映射 or LFO follower c's 路徑進度 / 離路徑距離 has written down as numbers at every frame (c: a private
    copy's; names_at(T): what the global parameters are at its level's time T): where it is on the path is worked out from them."""
    mine = {k: v for k, v in (c.get("expr") or {}).items() if k in numberinfo.FOLLOWING}
    if not mine:
        return
    one = {k: v for k, v in c.items() if k not in ("links", "effects", "mask", "backdrop", "compound", "tracks")}
    one["expr"] = mine
    dur = max(int(c.get("duration_us") or 0), 1)
    step = max(1_000_000 / max(fps, 1.0), dur / MAX_KEYS)
    times = [int(i * step) for i in range(int(dur / step) + 1)]
    if times[-1] < dur:
        times.append(dur)
    got = [propexpr.at(one, t, names_at(c["start_us"] + t))["transform"] for t in times]
    tf = c["transform"]
    for prop in mine:
        k = prop.split(".", 1)[1]
        vals = [float(curves.value(g.get(k, 0.0), t)) for t, g in zip(times, got)]
        tf[k] = vals[0] if max(vals) - min(vals) < 1e-9 else {"keys": [[t, v, 0.0, 0.0, 0.0, 0.0] for t, v in zip(times, vals)]}
    c["expr"] = {k: v for k, v in c["expr"].items() if k not in mine}
    if not c["expr"]:
        del c["expr"]


def _shifted(param, d):
    """A number or curve with d added to every value."""
    if curves.is_animated(param):
        out = copy.deepcopy(param)
        for k in out["keys"]:
            k[1] = round(k[1] + d, 5)
        return out
    return round(curves.value(param, 0) + d, 5)


TEXT_POINTS = 240


def _apply_text(c, p, W, H):
    """路徑文字: the text's path_pts (its polyline, px of a 1080-high canvas round the polyline's middle) from the path clip as it is
    at the text's start, and the clip's x / y moved to that middle."""
    tx, tf = c["text"], c.setdefault("transform", {})
    if p is None or not is_path(p):
        return
    qp = _outline(p)
    if qp.isEmpty():
        return
    frame = _frame(p, c["start_us"] - p["start_us"], W, H)
    pts = [frame.map(qp.pointAtPercent(i / TEXT_POINTS)) for i in range(TEXT_POINTS + 1)]
    xs, ys = [q.x() for q in pts], [q.y() for q in pts]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    k = 1080.0 / H
    tx["path_pts"] = [[round((q.x() - cx) * k, 2), round((q.y() - cy) * k, 2)] for q in pts]
    tf["x"] = _shifted(tf.get("x", 0.0), (cx - W / 2) / (W / 2))
    tf["y"] = _shifted(tf.get("y", 0.0), (H / 2 - cy) / (H / 2))


def _follow(c, by_id, W, H, fps, names_at):
    """Clip c (a private copy's) put on the path it follows: plain x / y (and rotation) from now on."""
    tf = c["transform"]
    _drive(c, names_at, fps)
    _apply(c, by_id.get(tf["path_id"]), W, H, fps)
    tf["_followed"] = True
    for k in FIELDS:
        tf.pop(k, None)


def placed(c, by_id, W, H, fps, names_at):
    """Clip c of the level whose clips are by_id where it is seen on its path: a copy, or c when it follows none."""
    if not (c.get("transform") or {}).get("path_id"):
        return c
    c = dict(c, transform=dict(c["transform"]))
    if c.get("expr"):
        c["expr"] = dict(c["expr"])
    _follow(c, by_id, W, H, fps, names_at)
    return c


def resolve(root, names_at=None):
    """Write the followers of a private copy of a project (or of the open level's view) as plain x / y; True when there were any.
    names_at(T): the names expressions read at time T (None: root's own global parameters)."""
    found = False
    names_at = names_at or (lambda T: rack.values(root, T))
    fps = float(root.get("play_fps") or root.get("fps") or 30.0)
    for tracks, W, H in _levels(root):
        clips = list(_clips(tracks))
        by_id = {c["id"]: c for c in clips}
        for c in clips:
            tf = c.get("transform")
            if c.get("text") and c["text"].get("on_path"):
                found = True
                _apply_text(c, by_id.get(c["text"]["on_path"]), W, H)
                c["text"].pop("on_path", None)
                c.setdefault("transform", {})["_followed"] = True
            elif tf and tf.get("path_id"):
                found = True
                _follow(c, by_id, W, H, fps, names_at)
    # 父子綁定 (after the paths: a parent that follows one takes its clips along)
    if parenting.has_parents(root):
        found = parenting.bake(root, names_at) or found
    # 對準物件 (last: where the object is after its path and its parent)
    for tracks, W, H in _levels(root):
        clips = list(_clips(tracks))
        by_id = {c["id"]: c for c in clips}
        for c in clips:
            aim = (c.get("camera") or {}).get("look_at") if camera.is_clip(c) else None
            if aim:
                found = True
                _aim(c, by_id.get(aim), fps)
                c["camera"].pop("look_at", None)
    return found


def _aim(c, obj, fps):
    """A 相機 object that looks at object obj (Blender's Track To): its target is obj's place (x, y, z) at every moment of the camera."""
    if obj is None or obj is c:
        return
    otf, cam = obj.get("transform") or {}, c["camera"]
    off = c["start_us"] - obj["start_us"]                   # (the object's own time at the camera's)
    if not any(curves.is_animated(otf.get(k)) for k in ("x", "y", "z")):
        for k in ("x", "y", "z"):
            cam["t" + k] = round(float(curves.value(otf.get(k, 0.0), 0)), 5)
        return
    dur = max(int(c.get("duration_us") or 0), 1)
    step = max(1_000_000 / max(fps, 1.0), dur / MAX_KEYS)
    times = [int(i * step) for i in range(int(dur / step) + 1)]
    if times[-1] < dur:
        times.append(dur)
    for k in ("x", "y", "z"):
        cam["t" + k] = {"keys": [[t, round(float(curves.value(otf.get(k, 0.0), t + off)), 5), 0.0, 0.0, 0.0, 0.0] for t in times]}


def resolved(view, follows=None):
    """view with its followers placed: the view itself when nothing follows, else a copy. follows: has_followers(view)
    when the caller knows it."""
    if not (has_followers(view) if follows is None else follows):
        return view
    out = copy.deepcopy(view)
    resolve(out)
    return out
