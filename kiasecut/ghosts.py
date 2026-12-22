"""殘影 (echo) and 軌跡 (trail): effects the renderers do themselves, as 動態模糊 - the whole clip (with its other
effects) drawn again at times before (or after) this one, each copy faded and maybe tinted, and the copies put
together with the clip as it is now.

殘影: a few copies a set number of frames apart (After Effects' Echo). 軌跡: many copies close together over a
length of time, fading out (and maybe shrinking) along it, so whatever moves leaves a streak. A trail's times sit
on a grid of the timeline (not of this frame), so a copy stays where it is from one frame to the next instead of
crawling along the streak."""
import math

from . import curves, fx, project

ECHO = "builtin:echo"
TRAIL = "builtin:trail"
FILTERS = (ECHO, TRAIL)
TINT = "builtin:_ghost_tint"
MODES = ("normal", "normal", "add", "screen", "lighten")   # 疊加方式: 在後面, 在前面, 相加, 濾色, 變亮
MAX_ECHO = 32
MAX_TRAIL = 64
FAINT = 1 / 512                                            # a copy fainter than this is not drawn


def effect_of(c):
    """Clip c's first 殘影 / 軌跡 effect that is on, or None."""
    return next((e for e in c.get("effects") or () if e.get("filter") in FILTERS and not e.get("disabled")), None)


def plan(c, t_us, fps):
    """What clip c draws at t_us (on the timeline) for its 殘影 / 軌跡: {"copies": [(time, opacity, tint amount, scale)]
    oldest first, "blend": the blend of the copies, "behind": whether they go under the clip as it is now (else
    over it), "tint": RGBA 0..1, "original": whether the clip as it is now is drawn} - or None when it has none or
    works on what is under it (套用至背景, 效果穿透)."""
    e = effect_of(c)
    if e is None or c.get("type") in ("filter", "audio") or project.backdrop_of(c)[0] or project.passes_through(c):
        return None
    t = t_us - c["start_us"]
    try:
        d = fx.get(e["filter"])
    except Exception:
        return None
    params = e.get("params") or {}
    v = {q.name: fx.uniform_value(q, params.get(q.name), t) for q in d.params}
    lo, hi = c["start_us"], c["start_us"] + max(0, c["duration_us"] - 1)
    start = min(1.0, max(0.0, v["start"]))
    amount = min(1.0, max(0.0, v["amount"]))
    copies = []
    if e["filter"] == ECHO:
        n = max(1, min(MAX_ECHO, v["copies"]))
        step = v["delay"] * curves.US / max(fps, 1e-6)
        decay = min(1.0, max(0.0, v["decay"]))
        if step:
            for k in range(1, n + 1):
                u = t_us - k * step
                if lo <= u <= hi:
                    copies.append((u, start * decay ** (k - 1), amount * k / n, 1.0))
    else:
        n = max(2, min(MAX_TRAIL, v["samples"]))
        length = max(0.0, v["length"]) * curves.US
        if length > 0:
            step = length / n
            grid = math.floor(t_us / step) * step
            end = v["end_scale"]
            for k in range(n + 1):
                u = grid - k * step
                age = (t_us - u) / length
                if u >= t_us or age >= 1 or u < lo:
                    continue
                copies.append((u, start * (1 - age), amount * age, 1 + (end - 1) * age))
    copies = [q for q in copies if q[1] > FAINT]
    copies.sort(key=lambda q: abs(t_us - q[0]), reverse=True)          # (oldest - farthest - first)
    mode = min(len(MODES) - 1, max(0, v["mode"]))
    return {"copies": copies, "blend": MODES[mode], "behind": mode == 0, "tint": v["tint"], "original": bool(v["show_clip"])}


def scaled(c, t, k):
    """Clip c with its size times k at clip time t (a 軌跡's copy growing or shrinking along it): c itself when k is 1."""
    if k == 1:
        return c
    tf = dict(c.get("transform") or {})
    t = project.stepped(c, t)
    sx = curves.value(tf.get("scale", 1.0), t)
    sy = curves.value(tf.get("scale_y", tf.get("scale", 1.0)), t)
    tf["scale"], tf["scale_y"] = sx * k, sy * k
    return dict(c, transform=tf)


def order(g):
    """The drawings of a plan g in the order they are put down: (time or None for the clip now, opacity, tint, scale,
    blend) - copies under the clip now (在後面) or the clip now first and the copies over it in their blend."""
    now = [(None, 1.0, 0.0, 1.0, "normal")] if g["original"] else []
    if g["behind"]:
        return [q + ("normal",) for q in g["copies"]] + now
    return now + [q + (g["blend"],) for q in g["copies"]]
