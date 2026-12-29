"""Files an export needs and that cannot be read: which clips need one, where on the timeline, and an export without them.

A file that is not there is asked about before (relink.py). One that is there and broken is found out by whoever reads it: MLT once it has
loaded the project (Engine.unread), or unreadable() with the program's own readers (KiaseCut's renderer: renderexport.py). Only what the
export draws or sounds counts: a broken file on a hidden or 參考 track, or outside the frames exported, is nobody's business.

uses() is one list for both ways of exporting: the clips' own files, and those a mask, an effect, a shape's paint or a solid's surface reads.
Without any of them the clip is empty while it needs it: never magenta, nor what a mask was to hide. One that works on what is not its own (an
adjustment clip, the effects of a bus and of the master) does nothing instead. Without a file of a clip's or a track's sound effects that is
silent, and its picture stays. The renderer does the emptying (upright.must_read, Renderer.missed), do_without the silence."""
import collections
import math
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor, wait

from . import camera, components, curves, fx, ghosts, project, svgimage, transitions, upright
from .i18n import tr

US = 1_000_000
ALL = "all"                      # (uses) the time inside does not run as outside: all of it counts, for as long as it shows
WORKERS = 2                      # files looked at at once (a big picture is up to 256 MB while it is decoded)
# what a file is of a clip that is not made of it (impulse: of a clip, a track, a bus)
ROLES = ("mask", "effect", "fill", "stroke", "sprite", "surface", "lut", "filter", "model", "impulse")
WHOLE = (math.inf, math.inf)     # (Use.px) read at its full size, however big it is drawn
SPREAD = (*project.GHOST_FILTERS, project.MOTION_BLUR_FILTER, project.TEMPORAL_DENOISE_FILTER)      # the effects that draw a clip at other moments too
# a clip with a file, and where the export shows or sounds it. track: its name (what it is in before it); first, end: frames of the export, end
# being the one after the last; picture: it is seen (else only heard); role: "" the clip is made of it, or one of ROLES; kind: "image",
# "video", "audio", or the role again for what is none of them; big: (width, height) of a picture of more pixels than are read (unreadable);
# px: the size a picture is drawn at, at most, where that is known. clip: a track for a track's file, None for a bus's
Use = collections.namedtuple("Use", "clip path track first end picture role kind big px", defaults=("", None, None, None))


class Unread(RuntimeError):
    def __init__(self, paths, found=None):
        """found: the [Use] of them, when known."""
        super().__init__(tr("讀不到這些檔案，沒有匯出：\n{v}").format(v="\n".join(paths)))
        self.paths, self.found = list(paths), found


def file_of(c):
    """The file clip c is made of, or None (a text, a compound, one drawn from its settings)."""
    if c.get("type") not in ("image", "video", "audio") or any(c.get(k) for k in ("asset", "viz", "obs")):
        return None
    return (c.get("media") or {}).get("path") or None


def _own(c):
    """The values of its own with which clip c picks the files its component shows: pictures, what is visible or on, the variant."""
    comp = components.of_clip(c)
    if comp is None:
        return {}
    kinds = {p["id"]: p["kind"] for p in components.params(comp)}
    return {pid: v for pid, v in (c.get("params") or {}).items() if pid == components.VARIANT or kinds.get(pid) in ("image", "visible")}


def _said(v):
    """Every value a setting has at some time."""
    return [k[1] for k in v["keys"]] if curves.is_animated(v) else [v]


def _is_none(c, v):
    """Whether v - a clip's volume, its opacity, an effect's 混合程度 - is 0 all along (nothing else moves it)."""
    return all(isinstance(x, (int, float)) and x <= 0 for x in _said(v)) and not c.get("expr") and not c.get("links")


def _runs(at, a, b):
    """[(at(frame), first, end)]: frames a to b, those one after another for which at gives the very same together."""
    out = []
    for f in range(a, b):                                            # (keyframes hold until the next one, and can repeat)
        v = at(f)
        if out and out[-1][0] is v:
            out[-1][2] = f + 1
        else:
            out.append([v, f, f + 1])
    return out


def _contents(c, time, a, b, still):
    """[(tracks, first, end)] of what compound clip c shows from frame a to b, as the renderer has it: a component with the clip's own
    pictures in it. time(frame): the time in the clip."""
    own = _own(c)
    if not own:
        return [(c["compound"]["tracks"], a, b)]
    c, made = dict(c, params=own, places={}), {}

    def at(t):
        key = tuple(curves.value(v, t) for v in own.values())
        if key not in made:
            made[key] = components._content(c, t)["tracks"]
        return made[key]
    moving = [v for v in own.values() if curves.is_animated(v)]
    if not moving:
        return [(at(0), a, b)]
    if still:
        return [(tracks, a, b) for tracks in {id(x): x for x in (at(k[0]) for v in moving for k in v["keys"])}.values()]
    return _runs(lambda f: at(time(f)), a, b)


def _wanted(graph):
    """{id: node} of the nodes the result of a node effect comes from."""
    from . import nodegraph
    flat = nodegraph.flatten(graph)
    nodes, into, got = flat["nodes"], {}, {}
    for l in flat["links"]:
        into.setdefault(l["to"], []).append(l["from"])
    todo = [i for i, n in nodes.items() if n.get("type") == nodegraph.OUTPUT] or list(nodes)
    while todo:
        n = todo.pop()
        if n in nodes and n not in got:
            got[n] = nodes[n]
            todo += [*into.get(n, ()), nodes[n].get("pair")]                    # (pair: the other end of a 迴圈區域)
    return got


def _scales(c):
    """The most a clip is made bigger each way."""
    tf = c.get("transform") or {}
    return curves.max_abs(tf.get("scale", 1.0)), curves.max_abs(tf.get("scale_y", tf.get("scale", 1.0)))


# a level _Walk goes through. inside: the names of what it is in; when: None - its time runs as the timeline's, from offset on; ALL; or the time it
# is held at; made: it is a component's, whose numbers its instance may set; cut: the 只當遮罩 clips that are drawn
# (render.matte_ids); cam: the camera of what holds it; w, h: its canvas; k: px of the export for one of the canvas's
_Level = collections.namedtuple("_Level", "inside offset when made cut cam w h k")


class _Walk:
    """uses(): through the tracks as the renderer goes through them."""

    def __init__(self, proj, fps):
        self.comps, self.fps = proj.get("compounds") or {}, fps
        self.out = []
        self.without = set(proj.get("unread") or ())
        self.cutting = set()                 # the compounds and tracks being drawn as a mask (Renderer._matting)

    def frame(self, us):
        return int(round(us * self.fps / US))                        # (as build.Builder.fr)

    def us(self, f):
        return int(round(f * US / self.fps))

    def add(self, c, path, where, a, b, picture, role="", kind=None, px=None):
        if path and path not in self.without:
            self.out.append(Use(c, path, " ▸ ".join(where), a, b, picture, role, kind or c["type"], None, px))

    def tracks(self, tracks, lo, hi, shown, heard, at):
        """The clips of a level (at: _Level) on frames lo to hi."""
        solo = project.any_solo(tracks)
        at = at._replace(cam=camera.on(at.cam) or camera.has_clips(tracks))
        for i, tr_ in enumerate(tracks):
            see = shown and tr_["kind"] != "audio" and project.visible(tr_)
            hear = heard and project.sounds(tr_, tracks, solo=solo) > 0
            if not see and not hear:
                continue
            here = at._replace(inside=at.inside + [tr_.get("name") or tr_["kind"]])
            joins = transitions.joins(tr_) if transitions.FLAG in tr_ else ()       # (轉場: both clips reach into the overlap)
            begins, ends = {id(j.b): j.lo for j in joins}, {id(j.a): j.hi for j in joins}
            for j in joins if see else ():
                self.transition(j, lo, hi, here)
            ringing = []
            for c in tr_["clips"]:
                s, e = c["start_us"], c["start_us"] + c["duration_us"]
                since, until = begins.get(id(c), s), ends.get(id(c), e)
                if at.when is None:
                    a, b = max(self.frame(at.offset + since), lo), min(self.frame(at.offset + until), hi)
                else:
                    a, b = (lo, hi) if at.when is ALL or self.frame(since) <= self.frame(at.when) < self.frame(until) else (0, 0)
                if b <= a:
                    continue
                drawn = see and (not c.get("matte_only") or c["id"] in at.cut) and \
                    (at.made or not _is_none(c, (c.get("transform") or {}).get("opacity", 1.0)) or (c.get("asset") and project.backdrop_of(c)[0]))
                sounds = hear and project.frozen(c) is None and not c.get("silent") and (at.made or not _is_none(c, c.get("volume", 1.0)))
                past = (s - since, until - e)
                n = len(self.out)
                both = drawn and self.drawn(c, tracks[:i], tracks, a, b, here, past, sounds)
                if sounds:
                    ringing += [a, b]
                    self.sounding(c.get("sound_effects"), a, b, here, c)
                    if c["type"] == "audio" or (c["type"] == "video" and not drawn):
                        self.add(c, file_of(c), here.inside, a, b, False)
                    elif self.holds(c) and not both:
                        m, seen = len(self.out), {id(u.clip) for u in self.out[n:] if u.picture}
                        self.content(c, a, b, False, True, here, past)
                        self.out[m:] = [u for u in self.out[m:] if u.kind != "video" or id(u.clip) not in seen]
            if ringing:
                self.sounding(tr_.get("sound_effects"), min(ringing), max(ringing), here, tr_)

    def holds(self, c):
        return bool(c["type"] == "compound" and c.get("compound")) or project.is_group(c)

    def sounding(self, chain, a, b, here, holder=None):
        """The files of a chain of sound effects (a 捲積混響's 脈衝響應) on holder, a clip or a track (None: a bus, the master)."""
        from . import soundfx
        for _path, entry in soundfx.entries(soundfx.active(chain)) if chain else ():
            self.add(holder, soundfx.file_shown(entry), here.inside, a, b, False, "impulse", "impulse")

    def mix(self, holder, lo, hi, here):
        """... of the buses and the master of a level."""
        for one in [*(holder.get("buses") or ()), holder.get("master") or {}]:
            if one.get("sound_effects"):
                self.sounding(one["sound_effects"], lo, hi, here._replace(inside=here.inside + [one.get("name") or "Master"]))

    def drawn(self, c, below, tracks, a, b, here, past, sounds):
        """What clip c needs to be seen on frames a to b: at those moments, and at those a 殘影, 軌跡, 動態模糊 or 時間降噪 draws it at again.
        sounds: it is heard as well. Whether what is heard inside it was gone through too (not when the moments are others)."""
        early, late = self.again(c, a, b, here)
        s, n = c["start_us"], len(self.out)
        x, y = (a, b) if not (early or late) else (max(a - late, self.frame(here.offset + s)), min(b - early, self.frame(here.offset + s + c["duration_us"])))
        self.beside(c, below, tracks, x, y, here)
        if self.holds(c):
            self.content(c, x, y, True, sounds and not (early or late), here, past)
        elif file_of(c) and c["type"] != "audio":
            self.add(c, file_of(c), here.inside, x, y, True, px=self.px(c, here))
        if early or late:
            again = [u._replace(first=max(a, u.first + early), end=min(b, u.end + late)) for u in self.out[n:]]
            self.out[n:] = [u for u in again if u.end > u.first]
        return not (early or late)

    def again(self, c, a, b, here):
        """(least, most) frames after one of its moments that clip c is still drawn as it was then: (0, 0) when it is drawn as it is now."""
        if here.when is not None or not any(e.get("filter") in SPREAD for e in c.get("effects") or ()):
            return 0, 0
        apart = []
        for f in range(a, b):
            t = self.us(f)
            now = project.at_switches(c, t - here.offset - c["start_us"])
            plan = ghosts.plan(now, t - here.offset, self.fps)
            if plan:
                times = [q[0] for q in plan["copies"]] + [t - here.offset] * plan["original"]
            else:
                times = project.shutter_times(now, t - here.offset, self.fps) or (project.denoise_times(now, t - here.offset, self.fps) or ([t - here.offset],))[0]
            apart += [round((t - here.offset - u) * self.fps / US) for u in times]
        return min(apart, default=0), max(apart, default=0)

    def px(self, c, here):
        """The size in px picture clip c is drawn at, at most (None: not known)."""
        m, (sx, sy), place = c.get("media") or {}, _scales(c), c.get("place") or {}
        if c["type"] != "image" or not m.get("width") or not m.get("height"):
            return None
        w, h = project.picture_size(c, here.w, here.h)
        return w * sx * here.k * place.get("w", 1.0), h * sy * here.k * place.get("h", 1.0)

    def shape(self, c, here):
        """(width, height) of clip c on its level at scale 1 (None: a text's is not looked for), and of what is in it: (canvas, its scale)."""
        if self.holds(c):
            comp = c["compound"] if c["type"] == "compound" else {"width": here.w, "height": here.h}
            fit = min(here.w / comp["width"], here.h / comp["height"])
            return (comp["width"] * fit, comp["height"] * fit), (comp["width"], comp["height"]), fit
        if c["type"] == "filter":
            return (here.w, here.h), None, 1.0
        if c["type"] in ("image", "video") and (c.get("asset") or (c.get("media") or {}).get("width")):
            return project.picture_size(c, here.w, here.h), None, 1.0
        return None, None, 1.0

    def transition(self, j, lo, hi, here):
        """What the transition itself shows, beside the two clips."""
        comp = self.comps.get(j.tr.get("id"))
        a, b = (max(self.frame(here.offset + j.lo), lo), min(self.frame(here.offset + j.hi), hi)) if here.when is None else (lo, hi)
        if transitions.is_transition(comp) and b > a:
            self.tracks(comp["tracks"], a, b, True, False, here._replace(inside=here.inside + [comp.get("name") or ""], when=ALL, made=True, cam=None))

    def content(self, c, a, b, see, hear, here, past):
        """A compound or a group. past: how long it shows before its start and after its end (transitions)."""
        s = c["start_us"]
        time = lambda f: (self.us(f) - here.offset if here.when is None else here.when) - s
        cam = next((x for x in (c.get("camera"), (c.get("compound") or {}).get("camera")) if camera.on(x)), None)
        pieces = _contents(c, time, a, b, here.when is ALL) if c["type"] == "compound" else [(c["tracks"], a, b)]
        if see:
            self.replaced(c, time, a, b, here)
        _disp, (w, h), fit = self.shape(c, here)
        inner = here._replace(made=here.made or components.of_clip(c) is not None, cam=cam, w=w, h=h, k=here.k * fit * max(_scales(c)))
        if hear and c.get("compound"):
            self.mix(c["compound"], a, b, here)
        for kids, x, y in pieces:
            for offset, p, q, when in self.moments(c, x, y, here, time, past):
                self.tracks(kids, p, q, see, hear, inner._replace(offset=offset, when=when))

    def moments(self, c, a, b, here, time, past):
        """[(offset, first, end, when)]: the times of its content that c shows from frame a to b."""
        s, length = c["start_us"], c["duration_us"]
        if project.frozen(c) is not None:
            return [(0, a, b, project.frozen(c))]
        if here.when is ALL or project.is_static(c):
            return [(0, a, b, ALL)]
        if here.when is not None:
            return [(0, a, b, project.source_time(c, project.stepped(c, time(a))))]
        begun, early = a, []
        timed = [e for e in c.get("effects") or () if e.get("filter") in project.TIME_FILTERS and project.effect_on(e)]
        if any(curves.is_animated(e.get("on")) for e in timed):
            return [(0, a, b, ALL)]
        if timed:                                                    # (凍結: one moment all along; 降低幀數: one from before frame a at first)
            held = project.stepped(c, time(a))
            until = next((f for f in range(a, b) if project.stepped(c, time(f)) != held), b)
            begun, early = until, [(0, a, until, project.source_time(c, held))]
            if until == b:
                return early
        if project.speed(c) != 1.0 or c.get("speed_curve"):
            return [(0, a, b, ALL)]
        offset = here.offset + s
        out = [(offset - (c.get("source_start_us") or 0), begun, b, None)] + early
        if any(past):                                                # (轉場: past what its content has, the first / last moment of it is held)
            before, after = transitions.room(c)
            first, last = self.frame(offset - before) if past[0] > before else a, self.frame(offset + length + after) if past[1] > after else b
            out += [(0, a, min(b, first), 0)] if first > a else []
            out += [(0, max(a, last), b, project.source_time(c, length + after) - US / self.fps)] if last < b else []
        return out

    def replaced(self, c, time, a, b, here):
        """The pictures clip c gives its component of which not even the size can be read: the renderer has the component's own there."""
        comp = components.of_clip(c)
        for p in components.params(comp) if comp is not None else ():
            v = (c.get("params") or {}).get(p["id"])
            if p["kind"] != "image" or not v:
                continue
            for path, x, y in [(path, a, b) for path in dict.fromkeys(_said(v))] if here.when is ALL else _runs(lambda f: curves.value(v, time(f)), a, b):
                if path and components.media_size(upright.picture(c, path)) is None:
                    self.add(c, path, here.inside, x, y, True, "", "image")

    def spans(self, c, a, b, here, at, *values):
        """[(at(value of each of values), first, end)] of clip c's frames a to b, where at gives something. (Keyframes that are choices hold until
        the next one.)"""
        if not any(map(curves.is_animated, values)):
            runs = [(at(*values), a, b)]
        elif here.when is ALL:
            runs = [(x, a, b) for x in dict.fromkeys(at(*(curves.value(v, k[0]) for v in values)) for w in values if curves.is_animated(w) for k in w["keys"])]
        else:
            time = lambda f: project.stepped(c, (self.us(f) - here.offset if here.when is None else here.when) - c["start_us"])
            runs = _runs(lambda f: at(*(curves.value(v, time(f)) for v in values)), a, b)
        return [(x, first, end) for x, first, end in runs if x]

    def beside(self, c, below, tracks, a, b, here):
        """What clip c, on a level of tracks (below: those under it), reads beside the file it is made of."""
        mask = c.get("mask")
        for _on, x, y in self.spans(c, a, b, here, bool, mask.get("enabled", True)) if mask else ():
            self.source(c, mask, "mask", tracks, x, y, here)
        for e in c.get("effects") or ():
            if here.made or not _is_none(c, e.get("mix", 1.0)):
                for _on, x, y in self.spans(c, a, b, here, bool, e["on"] if "on" in e else not e.get("disabled")):
                    self.effect(c, e, tracks, x, y, here)
        if c["type"] == "filter" and any(e.get("filter") in project.TIME_FILTERS for e in c.get("effects") or ()):
            self.below(c, below, a, b, here)
        q = c.get("asset") or {}
        for role, on in (("fill", q.get("fill", True)), ("stroke", q.get("stroke_on"))) if q else ():
            for path, x, y in self.spans(c, a, b, here, lambda on, kind, path: path if on and kind == "image" else None, on, q.get(role + "_type"), q.get(role + "_image")):
                self.add(c, path, here.inside, x, y, True, role, "image", WHOLE)
        if q.get("family") == "particles" and "圖片" in _said(q.get("pt_look")):
            self.add(c, q.get("pt_sprite_image"), here.inside, a, b, True, "sprite", "image")
        solid = c.get("solid") or {}
        if here.cam and any(_said(solid.get("on"))):                 # (a solid is one where there is a camera)
            self.add(c, solid.get("surface"), here.inside, a, b, True, "surface", (solid.get("surface_info") or {}).get("kind") or "image")
            self.add(c, solid.get("model") if solid.get("prim") == "model" else None, here.inside, a, b, True, "model", "model")

    def effect(self, c, e, tracks, a, b, here):
        """The files of an effect: the filter itself when it is the user's own, its LUTs, what its colours and nodes take a picture from."""
        from . import nodegraph
        params, nodes = e.get("params") or {}, _wanted(e["graph"]) if e.get("graph") else None
        for name, src in (e.get("sources") or {}).items():
            if nodes is None or name in nodes:
                self.source(c, src, "effect", tracks, a, b, here)
        run = [(e.get("filter"), lambda: fx.get(e["filter"]), lambda name: name)] if nodes is None else \
            [(n.get("ref"), lambda n=n: fx.for_node(n), lambda name, i=i: nodegraph.param_key(i, name)) for i, n in nodes.items()
             if n.get("type") == nodegraph.FILTER and not n.get("mute")]
        # (one file that is none and the whole of a node effect is not run, wherever its node is: Renderer.graph_broken)
        for ref in {n["ref"] for n in e["graph"]["nodes"].values() if n.get("type") == nodegraph.FILTER} if nodes is not None else ():
            if not ref.startswith(fx.BUILTIN):
                self.add(c, ref, here.inside, a, b, True, "filter", "filter")
        for ref, made, key in run:
            if not ref or e.get("filter") in project.PLACE_FILTERS and nodes is None:
                continue
            if nodes is None and not ref.startswith((fx.BUILTIN, "nodes:")):
                self.add(c, ref, here.inside, a, b, True, "filter", "filter")
            for p in made().params:
                for path in dict.fromkeys(_said(params.get(key(p.name)))) if p.type == "lut" else ():
                    self.add(c, path, here.inside, a, b, True, "lut", "lut")

    def below(self, c, tracks, a, b, here):
        """A filter clip with 凍結 / 降低幀數 draws the tracks under it as they were at an earlier moment."""
        if here.when is not None:
            return
        time = lambda f: self.us(f) - here.offset - c["start_us"]
        held = project.stepped(c, time(a))
        if held < time(a):
            until = next((f for f in range(a, b) if project.stepped(c, time(f)) != held), b)
            self.tracks(tracks, a, until, True, False, here._replace(inside=here.inside[:-1], when=c["start_us"] + held, cam={"on": True} if here.cam else None))

    def source(self, c, src, role, tracks, a, b, here):
        """What a mask, or a colour or node of an effect, takes its picture from (Renderer.matte_compound)."""
        disp, _canvas, _fit = self.shape(c, here)
        sx, sy = _scales(c)
        wide = curves.max_abs(src.get("w", 1.0)) * disp[0] * math.sqrt(sx * sy) * here.k if disp else None      # (as Renderer.matte_k)
        for kind, a, b in self.spans(c, a, b, here, lambda kind: kind, src.get("kind")):
            if kind == "image" and src.get("img_w") and src.get("img_h"):
                self.add(c, src.get("image"), here.inside, a, b, True, role, "image", (wide, wide * src["img_h"] / src["img_w"]) if wide else None)
            elif kind == "video" and src.get("vid_w") and src.get("vid_h"):
                self.add(c, src.get("video"), here.inside, a, b, True, role, "video")
            elif kind == "track":
                n = len(self.out)
                self.track(src, tracks, a, b, here._replace(k=(wide or 0) / here.w))
                self.theirs(n, c, role, here)
            elif kind == "compound" and src.get("compound_id") in self.comps and src["compound_id"] not in self.cutting:
                comp = self.comps[src["compound_id"]]
                w, h = comp.get("width") or here.w, comp.get("height") or here.h
                n = len(self.out)
                self.compound(c, src, comp, a, b, here, here._replace(w=w, h=h, k=(wide or 0) / w))
                self.theirs(n, c, role, here)

    def theirs(self, n, c, role, here):
        """What was found since the n-th [Use] is in a mask or an effect of clip c: it is c that is empty without it."""
        self.out[n:] = [u._replace(clip=c, track=" ▸ ".join(here.inside), role=role) for u in self.out[n:]]

    def track(self, src, tracks, a, b, here):
        tid, cid = src.get("track_id"), src.get("clip_id")
        found = next((t for t in project.all_tracks(tracks) if (any(k["id"] == cid for k in t["clips"]) if cid else t["id"] == tid)), None)
        key = "track:" + str(tid)
        if found is None or key in self.cutting:
            return
        clips = [k for k in found["clips"] if not cid or k["id"] == cid]
        self.cutting.add(key)
        self.tracks([dict(found, clips=clips, reference=False)], a, b, True, False,
                    here._replace(inside=here.inside[:-1], made=False, cam=None, cut=frozenset(k["id"] for k in clips if k.get("matte_only"))))
        self.cutting.discard(key)

    def compound(self, c, src, comp, a, b, here, inner):
        kid, off = src["compound_id"], src.get("t_off", 0) or 0
        last = max(0, (comp.get("duration_us") or 0) - US / self.fps)
        begins = here.offset + c["start_us"] - off                   # (when its time is 0; held at its first and its last moment: render.matte_time)
        if comp.get("static") or here.when is ALL:
            pieces = [(0, a, b, ALL)]
        elif here.when is not None:
            pieces = [(0, a, b, min(max(0, here.when - c["start_us"] + off), last))]
        else:
            x, y = max(a, min(b, self.frame(begins))), max(a, min(b, self.frame(begins + last) + 1))
            pieces = [p for p in ((0, a, x, 0), (begins, x, y, None), (0, y, b, last)) if p[2] > p[1]]
        self.cutting.add(kid)
        for offset, x, y, when in pieces:
            self.tracks(comp["tracks"], x, y, True, False,
                        inner._replace(inside=here.inside + [comp.get("name") or kid], offset=offset, when=when, made=False, cut=frozenset(), cam=None))
        self.cutting.discard(kid)


def uses(proj, fps, first, last, seen=True, heard=True, size=None):
    """[Use] of frames first..last of the project exported at fps, compounds and groups looked into; less those it is exported without
    (do_without). seen, heard: whether the export has a picture, and a sound (renderexport.has).
    size: the export's (width, height), the project's when None."""
    walk = _Walk(proj, fps)
    w, h = proj.get("width") or 1, proj.get("height") or 1
    top = _Level([], 0, None, False, frozenset(), proj.get("camera"), w, h, size[0] / w if size else 1.0)
    walk.tracks(proj["tracks"], first, last + 1, seen, heard, top)
    if heard:
        walk.mix(project.mix_of(proj), first, last + 1, top)
    return walk.out


# -- without them -----------------------------------------------------------------------------------
def _every_track(proj):
    """Every track of proj, those inside clips after the one they are in."""
    def inside(tracks):
        for t in tracks:
            yield t
            for c in t["clips"]:
                yield from inside(c.get("tracks") or ())
                for comp in [c.get("compound"), *(c.get("variant_comps") or {}).values()]:
                    yield from inside((comp or {}).get("tracks") or ())
    yield from inside(proj["tracks"])
    for comp in (proj.get("compounds") or {}).values():
        yield from inside(comp.get("tracks") or ())


def leave_out(proj, paths):
    """Take the clips made of these files out of proj, the own copy of an export through MLT: nothing is where they were."""
    paths = set(paths)
    for t in _every_track(proj):
        t["clips"] = [c for c in t["clips"] if file_of(c) not in paths]


def do_without(proj, found):
    """Have KiaseCut's renderer go on without the files of the [Use] found, in the own copy of an export: what cannot be read is empty by
    itself (upright.must_read), and is not told of again (proj["unread"]). Here what is heard of them is made silent."""
    proj["unread"] = sorted({u.path for u in found}.union(proj.get("unread") or ()))
    own, effects = ({u.path for u in found if u.role == role} for role in ("", "impulse"))
    from . import soundfx
    spoilt = lambda holder: effects and any(soundfx.file_shown(e) in effects for _path, e in soundfx.entries(soundfx.active(holder.get("sound_effects"))))
    for t in _every_track(proj):
        t["clips"] = [c for c in t["clips"] if c["type"] != "audio" or not (file_of(c) in own or spoilt(c))]
        for c in t["clips"]:
            if (c["type"] == "video" and file_of(c) in own) or spoilt(c):
                c["silent"] = True
        if spoilt(t):
            t["muted"] = True


# -- what is told -----------------------------------------------------------------------------------
def _role(role):
    return {"mask": tr("（遮罩）"), "effect": tr("（效果）"), "fill": tr("（填充圖片）"), "stroke": tr("（外框圖片）"), "sprite": tr("（粒子圖片）"),
            "surface": tr("（表面圖片）"), "lut": tr("（LUT）"), "filter": tr("（效果檔）"), "model": tr("（3D 模型）"), "impulse": tr("（聲音，脈衝響應）")}[role]


def lines(found, stamp=None):
    """What to tell of the [Use] found: each file, and under it the stretches of the timeline it is missing from. stamp(frame) -> text; None:
    one moment, without its time."""
    out, at = [], collections.OrderedDict()
    for u in found:
        text = tr("軌道「{track}」 {a} – {b}").format(track=u.track, a=stamp(u.first), b=stamp(u.end)) if stamp else tr("軌道「{track}」").format(track=u.track)
        if u.role:
            text += _role(u.role)
        elif not u.picture:
            text += tr("（聲音）")
        places = at.setdefault(u.path + (tr("（圖片太大：{w}×{h}）").format(w=u.big[0], h=u.big[1]) if u.big else ""), [])
        if text not in places:
            places.append(text)
    for path, places in at.items():
        out.append(path)
        out += ["    " + p for p in places]
    return out


def parts(found):
    """([Use] of what is empty without its file, [Use] of what only does nothing without it: an adjustment clip, the effects of a bus)."""
    idle = lambda u: u.role and (u.clip is None or u.clip.get("type") == "filter")
    return [u for u in found if not idle(u)], [u for u in found if idle(u)]


# -- looking at them --------------------------------------------------------------------------------
def _decoded(path):
    """Whether Qt gets a picture out of the file: the whole of it is decoded, but handed over small (render.Mips does so with a big JPEG)."""
    from PySide6.QtCore import QSize
    r = upright.reader(path)
    size = r.size()
    if size.isValid():
        r.setScaledSize(QSize(min(size.width(), 16), min(size.height(), 16)))
    return not r.read().isNull()


def _readable(path, kind):
    """Whether the program's own readers get out of the file what it is there for. What they keep of it the renderer goes on with."""
    from . import edit, impulse, library, lut, models, videoreader
    try:
        if kind == "lut":
            return lut.table(path) is not None
        if kind == "filter":
            return not fx.get(path).error
        if kind == "model":
            return models.load(path) is not None
        if kind == "impulse":
            return len(impulse.read_file(path)) > 0
        if svgimage.is_svg(path):
            svgimage.size(path)
            return True
        if kind == "image":
            stamp = upright.stamp(path)
            if not upright.was_read(path):                           # (else the preview did, whole, as it is now)
                if not _decoded(path):
                    return False
                upright.note_read(path, stamp)
            return True
        if kind == "video":
            if videoreader.reask(path) is not None:                  # (asked once: the renderer's streams go by the same answer)
                return True
            if videoreader.unanswered(path):                         # (nor would it answer library.probe)
                return False
        return library.probe(path)["kind"] in ("video", "audio")
    except (OSError, ValueError, subprocess.SubprocessError, edit.EditError, impulse.IrError, models.ModelError):
        return False


def _too_big(path, px=WHOLE):
    """(width, height) of a picture that the renderer cannot read for being too big (Qt's own limit, as in the preview), else None. px: the size it
    is drawn at: a kind that is read at a smaller size (a JPEG) is too big only where the level it is drawn from (render.Mips) is."""
    from PySide6.QtGui import QImage, QImageIOHandler, QImageReader
    r = upright.reader(path)
    s, limit = r.size(), QImageReader.allocationLimit() << 20
    if not s.isValid() or not limit:
        return None
    w, h = s.width(), s.height()
    if px != WHOLE and r.supportsOption(QImageIOHandler.ScaledSize):
        for_w, for_h = reversed(px) if upright.on_its_side(upright.reader_turn(r)) else px
        while min(w, h) > 64 and w // 2 >= for_w and h // 2 >= for_h:
            w, h = w // 2, h // 2
    bits = QImage.toPixelFormat(r.imageFormat()).bitsPerPixel()
    return (s.width(), s.height()) if w * h * max(bits, 32) / 8 > limit else None


def unreadable(found, tick=None, gone=False):
    """Those of the [Use] whose file is there and cannot be read. Each file is looked at once, on threads. tick(done, how many): asked all the
    while on this one; what it raises ends the looking. gone: those that are not there as well."""
    def look(path, kind, sizes):
        """{size it is drawn at: () or, of one that is too big, its own size}, where it cannot be read."""
        if not os.path.exists(path):                                 # (asked about before: relink.py - which does not know LUTs)
            return dict.fromkeys(sizes, ()) if gone or kind == "lut" else {}
        big = {px: _too_big(path, px or (0, 0)) for px in sizes} if kind == "image" and not svgimage.is_svg(path) else {}
        if all(big.get(px) for px in sizes):
            return big
        return {px: size for px, size in big.items() if size} if _readable(path, kind) else {px: big.get(px) or () for px in sizes}
    files, bad = {}, {}
    for u in found:
        files.setdefault((u.path, u.kind), {})[u.px] = None
    pool = ThreadPoolExecutor(WORKERS)
    try:
        jobs = [(f, pool.submit(look, *f, sizes)) for f, sizes in files.items()]
        for i, (f, job) in enumerate(jobs):
            while tick is not None and (tick(i, len(jobs)) or not wait([job], 0.2).done):
                pass
            bad[f] = job.result()
    finally:
        pool.shutdown(wait=False, cancel_futures=True)               # (stopped: not even the one being looked at is waited for)
    return [u._replace(big=bad[u.path, u.kind][u.px] or None) for u in found if u.px in bad[u.path, u.kind]]
