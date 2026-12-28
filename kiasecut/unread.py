"""Files an export needs and that cannot be read: which clips need one, where on the timeline, and an export without them.

A file that is not there is asked about before (relink.py). One that is there and broken is found out by whoever reads it: MLT once it has
loaded the project (Engine.unread), or unreadable() with the program's own readers (KiaseCut's renderer: renderexport.py). Only what the
export draws or sounds counts: a broken file on a hidden or 參考 track, or outside the frames exported, is nobody's business.

uses() is one list for both ways of exporting: the clips' own files, and those a mask, an effect, a shape's paint or a solid's surface reads.
Without the first a clip is empty. Without one of the others its clip is drawn with that mask, effect or paint as the renderer has it then."""
import collections
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor, wait

from . import camera, components, curves, project, svgimage, transitions, upright
from .i18n import tr

US = 1_000_000
ALL = "all"                      # (uses) the time inside does not run as outside: all of it counts, for as long as it shows
WORKERS = 2                      # files looked at at once (a big picture is up to 256 MB while it is decoded)
ROLES = ("mask", "effect", "fill", "stroke", "sprite", "surface")        # what a file is of a clip that is not made of it
MATTE = "matte"                  # a clip made of the file, drawn as another's mask or in another's effect
# a clip with a file, and where the export shows or sounds it. track: its name (what it is in before it); first, end: frames of the export, end
# being the one after the last; picture: it is seen (else only heard); role: "" the clip is made of it, MATTE, or one of ROLES; kind: "image",
# "video" or "audio"; big: it is a picture of more pixels than are read (unreadable)
Use = collections.namedtuple("Use", "clip path track first end picture role kind big", defaults=("", None, None))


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
    return isinstance(v, (int, float)) and v <= 0 and not c.get("expr") and not c.get("links")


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
    """The nodes the result of a node effect comes from."""
    from . import nodegraph
    flat = nodegraph.flatten(graph)
    nodes, into, got = flat["nodes"], {}, set()
    for l in flat["links"]:
        into.setdefault(l["to"], []).append(l["from"])
    todo = [i for i, n in nodes.items() if n.get("type") == nodegraph.OUTPUT] or list(nodes)
    while todo:
        n = todo.pop()
        if n in nodes and n not in got:
            got.add(n)
            todo += [*into.get(n, ()), nodes[n].get("pair")]                    # (pair: the other end of a 迴圈區域)
    return got


class _Walk:
    """uses(): through the tracks as the renderer goes through them."""

    def __init__(self, proj, fps):
        self.comps, self.fps = proj.get("compounds") or {}, fps
        self.out = []
        self.without = set(proj.get("unread") or ())
        self.cutting = set()                 # the compounds and tracks being drawn as a mask (Renderer._matting)

    def frame(self, us):
        return int(round(us * self.fps / US))                        # (as build.Builder.fr)

    def add(self, c, path, where, a, b, picture, role="", kind=None):
        if path and path not in self.without:
            self.out.append(Use(c, path, " ▸ ".join(where), a, b, picture, role, kind or c["type"]))

    def tracks(self, tracks, offset, lo, hi, shown, heard, inside, when=None, role="", made=False, cut=frozenset(), cam=None):
        """The clips of a level on frames lo to hi. when: None - its time runs as the timeline's, from offset on; ALL; or the time it is held at.
        made: a component's, whose numbers its instance may set. cut: the 只當遮罩 clips that are drawn (render.matte_ids).
        cam: the camera of what holds the level."""
        scene = camera.on(cam) or camera.has_clips(tracks)
        solo = project.any_solo(tracks)
        for i, tr_ in enumerate(tracks):
            see = shown and tr_["kind"] != "audio" and project.visible(tr_)
            hear = heard and project.sounds(tr_, tracks, solo=solo) > 0
            if not see and not hear:
                continue
            where = inside + [tr_.get("name") or tr_["kind"]]
            joins = transitions.joins(tr_) if transitions.FLAG in tr_ else ()       # (轉場: both clips reach into the overlap)
            begins, ends = {id(j.b): j.lo for j in joins}, {id(j.a): j.hi for j in joins}
            for j in joins if see else ():
                self.transition(j, offset, lo, hi, where, when, role)
            for c in tr_["clips"]:
                s, e = c["start_us"], c["start_us"] + c["duration_us"]
                at, to = begins.get(id(c), s), ends.get(id(c), e)
                if when is None:
                    a, b = max(self.frame(offset + at), lo), min(self.frame(offset + to), hi)
                else:
                    a, b = (lo, hi) if when is ALL or self.frame(at) <= self.frame(when) < self.frame(to) else (0, 0)
                if b <= a:
                    continue
                drawn = see and (not c.get("matte_only") or c["id"] in cut) and \
                    (made or not _is_none(c, (c.get("transform") or {}).get("opacity", 1.0)) or (c.get("asset") and project.backdrop_of(c)[0]))
                sounds = hear and project.frozen(c) is None and (made or not _is_none(c, c.get("volume", 1.0)))
                if drawn:
                    self.beside(c, tracks, i, offset, a, b, where, when, made, scene)
                if (c["type"] == "compound" and c.get("compound")) or project.is_group(c):
                    if drawn or sounds:
                        self.content(c, offset, a, b, drawn, sounds, where, when, role, made, cut, (s - at, to - e))
                    continue
                if {"image": drawn, "audio": sounds}.get(c["type"], drawn or sounds):
                    self.add(c, file_of(c), where, a, b, drawn and c["type"] != "audio", role)

    def transition(self, j, offset, lo, hi, where, when, role):
        """What the transition itself shows, beside the two clips."""
        comp = self.comps.get(j.tr.get("id"))
        a, b = (max(self.frame(offset + j.lo), lo), min(self.frame(offset + j.hi), hi)) if when is None else (lo, hi)
        if transitions.is_transition(comp) and b > a:
            self.tracks(comp["tracks"], 0, a, b, True, False, where + [comp.get("name") or ""], ALL, role, True)

    def content(self, c, offset, a, b, see, hear, where, when, role, made, cut, past):
        """A compound or a group. past: how long it shows before its start and after its end (transitions)."""
        s = c["start_us"]
        time = lambda f: (int(round(f * US / self.fps)) - offset if when is None else when) - s
        inner = made or components.of_clip(c) is not None
        cam = next((x for x in (c.get("camera"), (c.get("compound") or {}).get("camera")) if camera.on(x)), None)
        pieces = _contents(c, time, a, b, when is ALL) if c["type"] == "compound" else [(c["tracks"], a, b)]
        if see:
            self.replaced(c, time, a, b, where, when, role)
        for kids, x, y in pieces:
            for o, p, q, t in self.moments(c, offset, x, y, when, time, past):
                self.tracks(kids, o, p, q, see, hear, where, t, role, inner, cut, cam)

    def moments(self, c, offset, a, b, when, time, past):
        """[(offset, first, end, when)]: the times of its content that c shows from frame a to b."""
        s, length = c["start_us"], c["duration_us"]
        if project.frozen(c) is not None:
            return [(0, a, b, project.frozen(c))]
        if when is ALL or project.is_static(c):
            return [(0, a, b, ALL)]
        if when is not None:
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
        out = [(offset + s - (c.get("source_start_us") or 0), begun, b, None)] + early
        if any(past):                                                # (轉場: past what its content has, the first / last moment of it is held)
            before, after = transitions.room(c)
            first, last = self.frame(offset + s - before) if past[0] > before else a, self.frame(offset + s + length + after) if past[1] > after else b
            out += [(0, a, min(b, first), 0)] if first > a else []
            out += [(0, max(a, last), b, project.source_time(c, length + after) - US / self.fps)] if last < b else []
        return out

    def replaced(self, c, time, a, b, where, when, role):
        """The pictures clip c gives its component of which not even the size can be read: the renderer has the component's own there."""
        comp = components.of_clip(c)
        for p in components.params(comp) if comp is not None else ():
            v = (c.get("params") or {}).get(p["id"])
            if p["kind"] != "image" or not v:
                continue
            for path, x, y in [(path, a, b) for path in dict.fromkeys(_said(v))] if when is ALL else _runs(lambda f: curves.value(v, time(f)), a, b):
                if path and components.media_size(upright.picture(c, path)) is None:
                    self.add(c, path, where, x, y, True, role, "image")

    def beside(self, c, tracks, i, offset, a, b, where, when, made, scene):
        """What clip c, number i's track of tracks, reads beside the file it is made of."""
        mask = project.active_mask(c)
        if mask:
            self.source(c, mask, "mask", tracks, offset, a, b, where, when)
        for e in c.get("effects") or ():
            if not project.effect_on(e) or (not made and _is_none(c, e.get("mix", 1.0))):
                continue
            wanted = _wanted(e["graph"]) if e.get("graph") else None
            for name, src in (e.get("sources") or {}).items():
                if wanted is None or name in wanted:
                    self.source(c, src, "effect", tracks, offset, a, b, where, when)
        if c["type"] == "filter" and any(e.get("filter") in project.TIME_FILTERS for e in c.get("effects") or ()):
            self.below(c, tracks[:i], offset, a, b, where, when)
        q = c.get("asset") or {}
        paints = [("fill", "fill_image")] if any(_said(q.get("fill", True))) else []
        paints += [("stroke", "stroke_image")] if any(_said(q.get("stroke_on"))) else []
        for role, key in paints:
            for path in dict.fromkeys(_said(q.get(key))) if "image" in _said(q.get(role + "_type")) else ():
                self.add(c, path, where, a, b, True, role, "image")
        if q.get("family") == "particles" and "圖片" in _said(q.get("pt_look")):
            self.add(c, q.get("pt_sprite_image"), where, a, b, True, "sprite", "image")
        solid = c.get("solid") or {}
        if scene and any(_said(solid.get("on"))):                    # (a solid is one where there is a camera)
            self.add(c, solid.get("surface"), where, a, b, True, "surface", (solid.get("surface_info") or {}).get("kind") or "image")

    def below(self, c, tracks, offset, a, b, where, when):
        """A filter clip with 凍結 / 降低幀數 draws the tracks under it as they were at an earlier moment."""
        if when is not None:
            return
        time = lambda f: int(round(f * US / self.fps)) - offset - c["start_us"]
        held = project.stepped(c, time(a))
        if held < time(a):
            until = next((f for f in range(a, b) if project.stepped(c, time(f)) != held), b)
            self.tracks(tracks, 0, a, until, True, False, where[:-1], c["start_us"] + held)

    def source(self, c, src, role, tracks, offset, a, b, where, when):
        """What a mask, or a colour or node of an effect, takes its picture from (Renderer.matte_compound)."""
        for kind in dict.fromkeys(_said(src.get("kind"))):
            if kind == "image" and src.get("img_w") and src.get("img_h"):
                self.add(c, src.get("image"), where, a, b, True, role, "image")
            elif kind == "video" and src.get("vid_w") and src.get("vid_h"):
                self.add(c, src.get("video"), where, a, b, True, role, "video")
            elif kind == "track":
                self.track(src, tracks, offset, a, b, where, when)
            elif kind == "compound" and src.get("compound_id") in self.comps and src["compound_id"] not in self.cutting:
                self.compound(c, src, offset, a, b, where, when)

    def track(self, src, tracks, offset, a, b, where, when):
        tid, cid = src.get("track_id"), src.get("clip_id")
        found = next((t for t in project.all_tracks(tracks) if (any(k["id"] == cid for k in t["clips"]) if cid else t["id"] == tid)), None)
        key = "track:" + str(tid)
        if found is None or key in self.cutting:
            return
        clips = [k for k in found["clips"] if not cid or k["id"] == cid]
        self.cutting.add(key)
        self.tracks([dict(found, clips=clips, reference=False)], offset, a, b, True, False, where[:-1], when, MATTE,
                    cut=frozenset(k["id"] for k in clips if k.get("matte_only")))
        self.cutting.discard(key)

    def compound(self, c, src, offset, a, b, where, when):
        kid = src["compound_id"]
        comp, off = self.comps[kid], src.get("t_off", 0) or 0
        last = max(0, (comp.get("duration_us") or 0) - US / self.fps)
        begins = offset + c["start_us"] - off                        # (when its time is 0; held at its first and its last moment: render.matte_time)
        if comp.get("static") or when is ALL:
            pieces = [(0, a, b, ALL)]
        elif when is not None:
            pieces = [(0, a, b, min(max(0, when - c["start_us"] + off), last))]
        else:
            x, y = max(a, min(b, self.frame(begins))), max(a, min(b, self.frame(begins + last) + 1))
            pieces = [p for p in ((0, a, x, 0), (begins, x, y, None), (0, y, b, last)) if p[2] > p[1]]
        self.cutting.add(kid)
        for o, x, y, t in pieces:
            self.tracks(comp["tracks"], o, x, y, True, False, where + [comp.get("name") or kid], t, MATTE)
        self.cutting.discard(kid)


def uses(proj, fps, first, last, seen=True, heard=True):
    """[Use] of frames first..last of the project exported at fps, compounds and groups looked into; less those it is exported without
    (do_without). seen, heard: whether the export has a picture, and a sound (renderexport.has)."""
    walk = _Walk(proj, fps)
    walk.tracks(proj["tracks"], 0, first, last + 1, seen, heard, [], cam=proj.get("camera"))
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


def do_without(proj, paths):
    """The same for an export through KiaseCut's renderer. A clip that is seen stays, as others may go by it (a transition, a group cut by its
    bottom track, a component that puts another picture into it): the renderer draws nothing for it (proj["unread"]), and it is silent."""
    paths = set(paths)
    proj["unread"] = sorted(paths.union(proj.get("unread") or (), [components.NOTHING]))
    swap = lambda v: components.NOTHING if isinstance(v, str) and v in paths else v
    for t in _every_track(proj):
        t["clips"] = [c for c in t["clips"] if c["type"] != "audio" or file_of(c) not in paths]
        for c in t["clips"]:
            if c["type"] == "video" and file_of(c) in paths:
                c["type"] = "image"
            for pid, v in (c.get("params") or {}).items():
                c["params"][pid] = dict(v, keys=[[k[0], swap(k[1]), *k[2:]] for k in v["keys"]]) if curves.is_animated(v) else swap(v)


# -- what is told -----------------------------------------------------------------------------------
def _role(role):
    return {"mask": tr("（遮罩）"), "effect": tr("（效果）"), "fill": tr("（填充圖片）"), "stroke": tr("（外框圖片）"), "sprite": tr("（粒子圖片）"),
            "surface": tr("（表面圖片）"), MATTE: tr("（當遮罩用）")}[role]


def lines(found, stamp):
    """What to tell of the [Use] found: each file, and under it the stretches of the timeline it is missing from. stamp(frame) -> text."""
    out, at = [], collections.OrderedDict()
    for u in found:
        text = tr("軌道「{track}」 {a} – {b}").format(track=u.track, a=stamp(u.first), b=stamp(u.end))
        if not u.picture:
            text += tr("（聲音）")
        elif u.role:
            text += _role(u.role)
        places = at.setdefault(u.path + (tr("（圖片太大：{w}×{h}）").format(w=u.big[0], h=u.big[1]) if u.big else ""), [])
        if text not in places:
            places.append(text)
    for path, places in at.items():
        out.append(path)
        out += ["    " + p for p in places]
    return out


def parts(found):
    """([Use] of the clips that are empty without their file, [Use] of those drawn without a mask's, an effect's or a paint's)."""
    return [u for u in found if u.role not in ROLES], [u for u in found if u.role in ROLES]


# -- looking at them --------------------------------------------------------------------------------
def _readable(path, kind):
    """Whether the program's own readers get a picture or a sound out of the file."""
    from PySide6.QtCore import QSize
    from . import edit, library, videoreader
    try:
        if svgimage.is_svg(path):
            svgimage.size(path)
            return True
        if kind == "image":
            if upright.was_read(path):                               # (by the preview, whole, as it is now)
                return True
            stamp = upright.stamp(path)
            r = upright.reader(path)                                 # (read small: render.Mips does so with a big JPEG)
            size = r.size()
            if size.isValid():
                r.setScaledSize(QSize(min(size.width(), 16), min(size.height(), 16)))
            if r.read().isNull():
                return False
            upright.note_read(path, stamp)
            return True
        if kind == "video" and videoreader.info(path) is not None:   # (asked once: the renderer's streams go by the same answer)
            return True
        return library.probe(path)["kind"] in ("video", "audio")
    except (OSError, ValueError, subprocess.SubprocessError, edit.EditError):
        return False


def _too_big(path):
    """(width, height) of a picture that is not read for being too big (Qt's own limit, that of the renderer and the preview), else None."""
    from PySide6.QtGui import QImage, QImageReader
    r = upright.reader(path)
    s, limit = r.size(), QImageReader.allocationLimit()
    bits = QImage.toPixelFormat(r.imageFormat()).bitsPerPixel()
    return (s.width(), s.height()) if s.isValid() and limit and s.width() * s.height() * bits / 8 > limit << 20 else None


def unreadable(found, tick=None):
    """Those of the [Use] whose file is there and cannot be read. Each file is looked at once, on threads. tick(done, how many): asked all the
    while on this one; what it raises ends the looking."""
    def look(path, kind):
        if not os.path.exists(path) or _readable(path, kind):
            return None
        return (kind == "image" and not svgimage.is_svg(path) and _too_big(path)) or ()
    files, bad = dict.fromkeys((u.path, u.kind) for u in found), {}
    pool = ThreadPoolExecutor(WORKERS)
    try:
        jobs = [(f, pool.submit(look, *f)) for f in files]
        for i, (f, job) in enumerate(jobs):
            while tick is not None and (tick(i, len(jobs)) or not wait([job], 0.2).done):
                pass
            bad[f] = job.result()
    finally:
        pool.shutdown(wait=False, cancel_futures=True)               # (stopped: not even the one being looked at is waited for)
    return [u._replace(big=bad[u.path, u.kind] or None) for u in found if bad[u.path, u.kind] is not None]
