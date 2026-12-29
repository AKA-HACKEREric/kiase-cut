"""The 中心點 of a group: the middle of what is in it.

A group's own picture is the whole canvas, so without a pivot (transform.pivot_x / pivot_y) it turns and scales about the canvas's
middle, and what is in a corner is thrown out of the picture. place() gives a group just made (edit.make_group) the middle of the
outline of what shows in it at the playhead - the outline the preview draws round it (canvasgeo.layer_box); when nothing does, each
layer counts where it is at its moment nearest to that. A new group is not turned nor scaled, so nothing moves. The groups an
importer makes (SVG, Lunacy) get theirs the same way: place_made().

move() puts the pivot of a group that is there anywhere (to_middle(): in the middle) and changes its position by what that would
move the picture by: exact at the playhead, and all through when its turn and size stay the same (swings() says when not). Clips bound to the group go by
where it is drawn, so they stay too. What reads its x / y themselves would jump - a 相機 looking at it, the layers over it that
count their place from it (中心點跟隨最下層物件) - and a position that is an expression's, or a component's parameter's, cannot be
changed: those are refused, unless there is nothing to make up for."""
from . import camera, canvasgeo, components, curves, edit, layoutrun, parenting, pathfollow, project, propexpr, rack
from .i18n import tr

PIVOT = ("pivot_x", "pivot_y")


def middle(root, g, W, H, t):
    """(pivot_x, pivot_y) of the middle of what group g shows at its time t, or None when there is no picture in it at all."""
    fps = float(root.get("fps") or 30.0)
    view = {"tracks": g["tracks"], "width": W, "height": H, "fps": fps, "rack": rack.params(root)}
    if pathfollow.has_followers(view):                       # (layers bound to each other, on a path: where they are seen)
        g = dict(g, tracks=pathfollow.resolved(view, True)["tracks"])
    g = dict(g, transform={})                                # (in its own canvas)
    with layoutrun.forcing(True):                            # (自動排版: its layers may not be stored in their places yet)
        b = canvasgeo.layer_box(g, W, H, t, fps)
        if b.empty:
            b = canvasgeo.layer_box(g, W, H, t, fps, near=True)
    if b.empty:
        return None
    left, right, top, bottom = b.inner
    return round((left + right) / W - 1.0, 6), round(1.0 - (top + bottom) / H, 6)


def _time(root, level, g, at_us):
    """Group g's own time at time at_us of the level, the nearest it has (at most its last frame's)."""
    frame = edit.US / float(root.get("fps") or 30.0)
    return int(min(max(at_us - edit.abs_start(level, g["id"]), 0), max(0, g["duration_us"] - frame)))


def _in_scene(root, level, track):
    """Whether what is on `track` is drawn by a 攝影機: planes in space have no pivot (camera.flat)."""
    holder = edit.group_of(level, track)
    return camera.on((holder or level).get("camera")) or camera.has_clips((holder or level)["tracks"]) or holder is None and any(
        c.get("compound") is level and camera.on(c.get("camera")) for c in project.all_clips(root))


def place(root, level, gid, at_us=None):
    """The pivot of group gid, just made (not turned, scaled nor moved yet), goes to the middle of what it shows at time at_us of
    the level (None: the playhead)."""
    track, g = edit.find(level, gid)
    if _in_scene(root, level, track):
        return g
    W, H = edit._canvas(level)
    at = middle(root, g, W, H, _time(root, level, g, layoutrun.playhead_us() if at_us is None else at_us))
    if at is not None:
        g["transform"].update(zip(PIVOT, at))
    return g


def place_made(root, tracks, W, H):
    """place() for every group in tracks (of a W x H canvas) and in those: what an importer has just made of a file - none of them
    turned or scaled, each as it is at its start."""
    for t in tracks:
        for g in t["clips"]:
            if project.is_group(g):
                place_made(root, g["tracks"], W, H)
                at = middle(root, g, W, H, 0)
                if at is not None:
                    g["transform"].update(zip(PIVOT, at))


def to_middle(root, level, gid, at_us):
    """中心點移到內容中央: move() to the middle of what the group shows at time at_us of the level."""
    _track, g = edit.find(level, gid)
    if not project.is_group(g):
        raise edit.EditError(tr("這不是群組"))
    at = middle(root, g, *edit._canvas(level), _time(root, level, g, at_us))
    if at is None:
        raise edit.EditError(tr("群組裡沒有畫面"))
    return move(root, level, gid, at, at_us)


def _varies(v):
    """Whether number (or switch) v is not the same all along."""
    return curves.is_animated(v) and (len({k[1] for k in v["keys"]}) > 1 or any(h for k in v["keys"] for h in (k[3:4] + k[5:6])))


def swings(level, gid):
    """Whether group gid turns, grows or flips as time goes - by keyframes, an expression, along a path, or what it is bound to does: its
    pivot moved, it is seen elsewhere at other times than the playhead's."""
    g = edit.find(level, gid)[1]
    for c in [g] + parenting.chain(g, parenting.scope_of(level["tracks"], gid)):
        tf, expr = c["transform"], c.get("expr") or {}
        if any(_varies(tf.get(k)) or f"transform.{k}" in expr for k in ("rotation", *parenting.SIZE, *parenting.FLIPS)):
            return True
        if tf.get("path_id") and tf.get("path_rotate"):
            return True
    return False


def _on_paths(root, level, clips, W, H, fps):
    """Copies of clips, those that follow a path put on it."""
    by = {c["id"]: c for t in project.all_tracks(level["tracks"]) for c in t["clips"]}
    return [pathfollow.placed(c, by, W, H, fps, lambda T: rack.values(root, T)) for c in clips]


def _made_up(root, level, g, new, t):
    """{x / y (z): how much more it has to be} for group g to be seen where it is, at its time t, with its pivot at `new`. In an
    自動排版 it is its 相對位置: the layout says where x / y are, for the group as big as it counts there and not turned."""
    W, H = edit._canvas(level)
    fps = float(root.get("fps") or 30.0)
    T = g["start_us"] + t
    names = rack.values(root, edit.abs_start(level, g["id"]) + t)
    scope = parenting.scope_of(level["tracks"], g["id"])
    tracks = [{"kind": "video", "clips": _on_paths(root, level, [g] + parenting.chain(g, scope), W, H, fps)}]
    seen = parenting.seen(tracks, g["id"], T, W, H, names)
    own = propexpr.at(tracks[0]["clips"][0], t, names)["transform"]

    def off(tf, **kw):
        """(dx, dy) px the picture goes by when the pivot does"""
        a, b = project.pivot_shift(tf, t, W, H, **kw), project.pivot_shift(dict(tf, **new), t, W, H, **kw)
        return b[0] - a[0], b[1] - a[1]
    dx, dy = off(dict(own, **seen))
    if layoutrun.relative(g):
        kx, ky = layoutrun.base_of(g)
        bx, by = off(g["transform"], scale=kx, scale_y=ky, rotation=0.0)
        out = {"lay_x": (bx - dx) / (W / 2), "lay_y": (dy - by) / (H / 2)}
    else:
        want = {"x": seen["x"] - dx / (W / 2), "y": seen["y"] + dy / (H / 2)}
        was = parenting.read(own, t)
        out = {k: v - was[k] for k, v in parenting.to_local(tracks, g["id"], t, want, W, H, names).items()}
    return {k: v for k, v in out.items() if abs(v) > 1e-6}


def holds(root, level, gid):
    """What stands in the way of the pivot of group gid: (why it cannot be moved at all or None, why not when its position has to be
    changed for it or None, the props of its that are not its own to change). Goes through the level's clips: asked once for a drag."""
    track, g = edit.find(level, gid)
    held = set(g.get("expr") or ()) | {p for _q, p in components.bound(level).get(gid, ())}
    if _in_scene(root, level, track):
        return tr("3D 場景裡的圖層沒有中心點"), None, held
    if any(f"transform.{k}" in held for k in PIVOT):
        return tr("中心點由表達式、LFO 或元件參數決定，不能移動"), None, held
    if any((c.get("camera") or {}).get("look_at") == gid for t in project.all_tracks(level["tracks"]) for c in t["clips"]):
        return None, tr("有相機對準這個群組：移動中心點會讓相機轉向"), held
    holder = edit.group_of(level, track)
    if holder is not None and project.group_anchor(holder):
        pics = project.matte_tracks(holder["tracks"])
        if len(pics) > 1 and pics[0] is track:
            return None, tr("上面的物件跟隨這個群組的位置：移動中心點會讓它們跳動"), held
    return None, None, held


def _change(root, level, gid, at, at_us, held=None):
    """(group gid, its time, {pivot_x, pivot_y}, _made_up() for them); EditError when it cannot be (held: holds())."""
    never, if_moved, props = held or holds(root, level, gid)
    if never:
        raise edit.EditError(never)
    _track, g = edit.find(level, gid)
    t = _time(root, level, g, at_us)
    new = {k: round(float(v), 6) for k, v in zip(PIVOT, at)}
    moved = _made_up(root, level, g, new, t)
    if any(f"transform.{k}" in props for k in moved):
        raise edit.EditError(tr("位置由表達式、LFO 或元件參數決定：移動中心點會讓畫面跳動"))
    if moved and if_moved:
        raise edit.EditError(if_moved)
    return g, t, new, moved


def numbers(root, level, gid, at, at_us, held=None):
    """{key: value} of the transform of group gid at time at_us of the level as move() would leave it: what a drag shows meanwhile."""
    g, t, new, moved = _change(root, level, gid, at, at_us, held)
    return {**new, **{k: curves.value(g["transform"].get(k, 0.0), t) + d for k, d in moved.items()}}


def _put(tf, new, moved, t):
    """Into transform tf: its pivot at new, its position moved by `moved` - at its time t, and its keyframes all by as much."""
    for k, v in new.items():
        old = tf.get(k, 0.0)
        tf[k] = layoutrun.plus(old, v - curves.value(old, t)) if curves.is_animated(old) else v
    for k, d in moved.items():
        tf[k] = layoutrun.plus(tf.get(k, 0.0), d)


def shown(root, level, g, values, at_us):
    """The transform of group g as move() will leave it, from what numbers() gave for the drag."""
    tf, t = dict(g["transform"]), _time(root, level, g, at_us)
    _put(tf, {k: values[k] for k in PIVOT if k in values}, {k: v - curves.value(tf.get(k, 0.0), t) for k, v in values.items() if k not in PIVOT}, t)
    return tf


def move(root, level, gid, at, at_us):
    """The pivot of group gid goes to at = (pivot_x, pivot_y), its picture staying where it is at time at_us of the level (see
    above). Keyframes of the pivot and of the position are kept, all moved by as much."""
    g, t, new, moved = _change(root, level, gid, at, at_us)
    _put(g["transform"], new, moved, t)
    return g
