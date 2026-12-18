"""The plain timeline every 交換專案 format is read into and written from.

KiaseCut's project is turned into one of these (flatten.py) and one of these into a new project (build.py); each format
(otio.py, fcpxml.py, xmeml.py, edl.py, mlt.py) only reads and writes it. Times are microseconds, like the project's.

timeline {name, fps, width, height, tracks: [track], markers: [{t_us, name, color}]}
track    {kind: "video" | "audio", name, enabled, clips: [clip]}
         video tracks bottom first (tracks[0] under the rest); a format's track order is kept for audio
clip     {kind: "video" | "image" | "audio" | "title", name, start_us, duration_us,
          path, media: {width, height, duration_us}                 not for titles; any of media's keys may be missing
          source_start_us, speed (> 0), reverse, freeze               the source shown: source_start_us + t * speed (reverse:
                     the same part of the source, played from its end; freeze: source_start_us held)
          transform: {x, y, scale, scale_y, rotation, opacity}        pictures and titles; KiaseCut's units: x, y in
                     half-canvas units (y up), scale 1 = fitted into the canvas, clockwise degrees, opacity 0 - 1; each a
                     number or keys [[t_us from the clip's start, value], ...] (straight lines between them)
          volume, fade_in_us, fade_out_us                             videos and sounds: gain (1 as recorded), a number or keys
          transition: {duration_us, align}                            a 交叉淡化 from the clip before it on the track
                     (align "center" | "end" | "start": the overlap centred on, ending at or starting at the cut)
          text, style                                                 titles: the words; style KiaseCut's text spec (only
                     formats that can keep it give it back)}
"""
import math
from fractions import Fraction

US = 1_000_000
NTSC = (24, 30, 48, 60, 120)


def rate(fps):
    """fps as a Fraction: 29.97 is 30000/1001, as every editor writes it."""
    for k in NTSC:
        if abs(fps - k * 1000 / 1001) < 0.005:
            return Fraction(k * 1000, 1001)
    if abs(fps - round(fps)) < 1e-6:
        return Fraction(round(fps))
    return Fraction(fps).limit_denominator(1001)


def ntsc(fps):
    """(timebase, ntsc) as FCP 7 and EDLs give a rate: 29.97 is 30 with ntsc."""
    r = rate(fps)
    return (round(float(r)), r.denominator == 1001)


def frames(us, fps):
    return int(round(us * float(rate(fps)) / US))


def us_of(n, fps):
    return int(round(n * US / float(rate(fps))))


def snap(us, fps):
    """us moved to the nearest frame."""
    return us_of(frames(us, fps), fps)


def new(name="", fps=30.0, width=1920, height=1080):
    return {"name": name, "fps": float(fps), "width": int(width), "height": int(height), "tracks": [], "markers": []}


def new_clip(kind, start_us, duration_us, **more):
    c = {"kind": kind, "name": "", "start_us": int(start_us), "duration_us": int(duration_us), "source_start_us": 0,
         "speed": 1.0}
    c.update(more)
    return c


def end(c):
    return c["start_us"] + c["duration_us"]


def animated(v):
    return isinstance(v, list)


def value(v, t):
    """A number or keys at clip time t."""
    if not animated(v):
        return v
    if not v:
        return 0.0
    if t <= v[0][0]:
        return v[0][1]
    for (t0, a), (t1, b) in zip(v, v[1:]):
        if t <= t1:
            return a if t1 <= t0 else a + (b - a) * (t - t0) / (t1 - t0)
    return v[-1][1]


def scaled(v, k=1.0, add=0.0):
    """v * k + add, keys too."""
    if animated(v):
        return [[t, x * k + add] for t, x in v]
    return v * k + add


def retimed(v, scale=1.0, shift=0.0):
    """Keys with their times t * scale + shift (a number as it is)."""
    if animated(v):
        return [[int(round(t * scale + shift)), x] for t, x in v]
    return v


def combine(a, b, fn):
    """fn(a, b) of two numbers or keys: keys at the times of both."""
    if not animated(a) and not animated(b):
        return fn(a, b)
    ts = sorted({t for v in (a, b) if animated(v) for t, _ in v})
    return [[t, fn(value(a, t), value(b, t))] for t in ts]


def plain(v, tol=1e-6):
    """Keys that never change become their number."""
    if animated(v) and v and all(abs(x - v[0][1]) <= tol for _, x in v):
        return v[0][1]
    return v


def collinear(keys, tol):
    """Keys without the ones on the straight line between their neighbours (within tol)."""
    if len(keys) < 3:
        return keys
    out = [keys[0]]
    for i in range(1, len(keys) - 1):
        (t0, a), (t1, b), (t2, c) = out[-1], keys[i], keys[i + 1]
        guess = a + (c - a) * (t1 - t0) / (t2 - t0) if t2 > t0 else a
        if abs(guess - b) > tol:
            out.append(keys[i])
    out.append(keys[-1])
    return out


def from_curve(p, fps, duration_us):
    """A KiaseCut parameter (a number or a curves dict) as a number or straight-line keys: curved stretches (bezier
    handles, held choices) are sampled once a frame."""
    from .. import curves
    if not curves.is_animated(p):
        v = curves.value(p, 0) if isinstance(p, dict) else p
        return float(v) if isinstance(v, (int, float)) else v
    keys = p["keys"]
    if not all(isinstance(k[1], (int, float)) for k in keys):
        return float(curves.value(p, 0)) if isinstance(curves.value(p, 0), (int, float)) else 0.0
    straight = all(not any(k[2:6]) for k in keys) and not p.get("extrap")
    if straight:
        out = [[int(k[0]), float(k[1])] for k in keys]
    else:
        step = US / max(fps, 1.0)
        lo, hi = (keys[0][0], keys[-1][0]) if not p.get("extrap") else (0, duration_us)
        n = max(1, int(math.ceil((hi - lo) / step)))
        out = [[int(round(lo + (hi - lo) * i / n)), float(curves.value(p, lo + (hi - lo) * i / n))] for i in range(n + 1)]
        span_v = max(x for _, x in out) - min(x for _, x in out)
        out = collinear(out, max(span_v, 1e-9) * 1e-3)
    return plain(out)


def to_curve(v):
    """Keys as a KiaseCut curves dict (straight lines), a number as it is."""
    if not animated(v):
        return float(v)
    v = plain(v)
    if not animated(v):
        return float(v)
    return {"keys": [[int(t), float(x), 0.0, 0.0, 0.0, 0.0] for t, x in v]}


def visual(c):
    return c["kind"] in ("video", "image", "title")


def sounding(c):
    return c["kind"] in ("video", "audio")


def tracks_of(tl, kind):
    return [t for t in tl["tracks"] if t["kind"] == kind]


def duration(tl):
    return max((end(c) for t in tl["tracks"] for c in t["clips"]), default=0)


def split_audio(tl):
    """A copy of tl for the formats that keep a video's sound as a clip of its own on an audio track (OTIO, FCP 7 XML,
    EDL): every video clip that makes a sound gets an audio clip of the same file, the same times, its volume and fades,
    on audio tracks of their own (one for each video track that has any), before the timeline's own audio tracks."""
    import copy
    out = copy.deepcopy(tl)
    linked = []
    for t in tracks_of(out, "video"):
        clips = []
        for c in t["clips"]:
            vol = c.get("volume", 1.0)
            if c["kind"] == "video" and not c.get("freeze") and (animated(vol) or vol > 0):
                a = {k: v for k, v in c.items() if k not in ("transform", "kind")}
                a["kind"] = "audio"
                clips.append(a)
            if c["kind"] == "video":
                for k in ("volume", "fade_in_us", "fade_out_us"):
                    c.pop(k, None)
        if clips:
            linked.append({"kind": "audio", "name": t["name"], "enabled": t.get("enabled", True), "clips": clips})
    if linked:
        at = next((i for i, t in enumerate(out["tracks"]) if t["kind"] == "audio"), len(out["tracks"]))
        out["tracks"][at:at] = linked
    return out


def join_audio(tl):
    """The other way (after reading such a format): an audio clip of the same file, times and source as a video clip
    becomes that clip's sound (its volume and fades go on the video clip, and it goes); a video clip with none is
    silent. Audio tracks left empty go."""
    def key(c):
        return (c.get("path"), c["start_us"], c["duration_us"], c.get("source_start_us", 0), round(c.get("speed", 1.0), 4),
                bool(c.get("reverse")))
    pool = {}
    for t in tracks_of(tl, "audio"):
        for c in t["clips"]:
            if c["kind"] == "audio":
                pool.setdefault(key(c), []).append((t, c))
    for t in tracks_of(tl, "video"):
        for c in t["clips"]:
            if c["kind"] != "video":
                continue
            got = pool.get(key(c))
            if got:
                at, a = got.pop(0)
                at["clips"].remove(a)
                for k in ("volume", "fade_in_us", "fade_out_us"):
                    if k in a:
                        c[k] = a[k]
                c.setdefault("volume", 1.0)
            else:
                c["volume"] = 0.0
    tl["tracks"] = [t for t in tl["tracks"] if t["kind"] == "video" or t["clips"]]
    return tl


MARKER_COLORS = {"RED": "#e5484d", "ORANGE": "#f76b15", "YELLOW": "#f5d90a", "GREEN": "#30a46c", "CYAN": "#12a5a5",
                 "BLUE": "#4c8dff", "PURPLE": "#8e4ec6", "MAGENTA": "#e93d82", "PINK": "#e93d82", "WHITE": "#e6e6e6",
                 "BLACK": "#202020"}


def colour_name(hexcolour):
    """The nearest of MARKER_COLORS' names to a #rrggbb."""
    try:
        r, g, b = (int(hexcolour[i:i + 2], 16) for i in (1, 3, 5))
    except (TypeError, ValueError):
        return "BLUE"

    def dist(name):
        h = MARKER_COLORS[name]
        return sum((x - int(h[i:i + 2], 16)) ** 2 for x, i in zip((r, g, b), (1, 3, 5)))
    return min((n for n in MARKER_COLORS if n != "PINK"), key=dist)


def colour_of(name):
    return MARKER_COLORS.get(str(name or "").upper(), MARKER_COLORS["BLUE"])
