"""Files an export needs and that cannot be read: which clips need one, where on the timeline, and an export without them.

A file that is not there is asked about before (relink.py). One that is there and broken is found out by whoever reads it: MLT once it has
loaded the project (Engine.unread), or unreadable() with the program's own readers (the command line). Only what the export draws or
sounds counts: a broken file on a hidden or 參考 track, or outside the frames exported, is nobody's business."""
import collections
import os

from . import assets, components, curves, project, svgimage, upright
from .i18n import tr

US = 1_000_000
# a clip with a file of its own, and where the export shows or sounds it. track: its name (what it is in before it); first, end: frames of
# the export, end being the one after the last
Use = collections.namedtuple("Use", "clip path track first end picture")


class Unread(RuntimeError):
    def __init__(self, paths):
        super().__init__(tr("讀不到這些檔案，沒有匯出：\n{v}").format(v="\n".join(paths)))
        self.paths = list(paths)


def file_of(c):
    """The file clip c is made of, or None (a text, a compound, one drawn from its settings)."""
    if c.get("type") not in ("image", "video", "audio") or any(c.get(k) for k in ("asset", "viz", "obs")):
        return None
    return (c.get("media") or {}).get("path") or None


def _own(c):
    """The values of its own with which clip c picks the files its component shows: pictures, what is visible, the variant."""
    comp = components.of_clip(c)
    if comp is None:
        return {}
    kinds = {p["id"]: p["kind"] for p in components.params(comp)}
    return {pid: v for pid, v in (c.get("params") or {}).items() if pid == components.VARIANT or kinds.get(pid) in ("image", "visible")}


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
    out = []
    for f in range(a, b):                                            # (they hold until the next keyframe, and can repeat)
        tracks = at(time(f))
        if out and out[-1][0] is tracks:
            out[-1][2] = f + 1
        else:
            out.append([tracks, f, f + 1])
    return out


def uses(proj, fps, first, last):
    """[Use] of frames first..last of the project exported at fps, compounds and groups looked into."""
    out = []
    frame = lambda us: int(round(us * fps / US))                     # (as build.Builder.fr)

    def walk(tracks, offset, lo, hi, shown, heard, inside, still):
        """still: the time inside does not run as outside (a compound's speed, a frozen one): all of it counts, for as long as it shows."""
        solo = project.any_solo(tracks)
        for tr_ in tracks:
            see = shown and tr_["kind"] != "audio" and project.visible(tr_)
            hear = heard and project.sounds(tr_, tracks, solo=solo) > 0
            if not see and not hear:
                continue
            for c in tr_["clips"]:
                s = offset + c["start_us"]
                a, b = (lo, hi) if still else (max(frame(s), lo), min(frame(s + c["duration_us"]), hi))
                if b <= a:
                    continue
                where = inside + [tr_.get("name") or tr_["kind"]]
                compound = c["type"] == "compound" and c.get("compound")
                if compound or project.is_group(c):
                    stands = still or project.speed(c) != 1.0 or bool(c.get("speed_curve")) or project.frozen(c) is not None or project.is_static(c)
                    shown_ = _contents(c, lambda f: int(round(f * US / fps)) - s, a, b, still) if compound else [(c["tracks"], a, b)]
                    for kids, x, y in shown_:
                        walk(kids, s - (c.get("source_start_us") or 0), x, y, see, hear, where, stands)
                    continue
                path = file_of(c)
                if path and {"image": see, "audio": hear}.get(c["type"], True):
                    out.append(Use(c, path, " ▸ ".join(where), a, b, see and c["type"] != "audio"))
    walk(proj["tracks"], 0, first, last + 1, True, True, [], False)
    return out


def leave_out(proj, paths):
    """Take the clips made of these files out of proj (an export's own copy): nothing is where they were. A layer whose picture clips give
    their component a picture for stays, with nothing in it: theirs is still put into it."""
    paths = set(paths)
    swapped = any(_own(c) for c in project.all_clips(proj))          # (none in an export through MLT: renderexport.needs_renderer)

    def strip(tracks, given=(), size=None):
        for t in tracks:
            clips = []
            for c in t["clips"]:
                if file_of(c) not in paths:
                    clips.append(c)
                elif c["id"] in given:
                    w, h = project.picture_size(c, *size)
                    clips.append(dict(c, asset=assets.normalize({"family": "empty", "w": w, "h": h})))
            t["clips"] = clips
            for c in clips:
                strip(c.get("tracks") or (), given, size)
                for comp in [c.get("compound"), *(c.get("variant_comps") or {}).values()]:
                    inside(comp or {})

    def inside(comp):
        given = {cid for cid, binds in components.bound(comp).items() if swapped and any(prop == "source" for _p, prop in binds)}
        strip(comp.get("tracks") or (), given, (comp.get("width") or proj["width"], comp.get("height") or proj["height"]))
    strip(proj["tracks"])
    for comp in (proj.get("compounds") or {}).values():
        inside(comp)


def lines(found, stamp):
    """What to tell of the [Use] found: each file, and under it the stretches of the timeline it is missing from. stamp(frame) -> text."""
    out, at = [], collections.OrderedDict()
    for u in found:
        text = tr("軌道「{track}」 {a} – {b}").format(track=u.track, a=stamp(u.first), b=stamp(u.end))
        if not u.picture:
            text += tr("（聲音）")
        if text not in at.setdefault(u.path, []):
            at[u.path].append(text)
    for path, places in at.items():
        out.append(path)
        out += ["    " + p for p in places]
    return out


def _readable(path, kind):
    """Whether the program's own readers get a picture or a sound out of the file."""
    from PySide6.QtCore import QSize
    from . import edit, library
    try:
        if svgimage.is_svg(path):
            svgimage.size(path)
            return True
        if kind == "image":
            r = upright.reader(path)                                 # (read small: render.Mips does so with a big JPEG)
            size = r.size()
            if size.isValid():
                r.setScaledSize(QSize(min(size.width(), 16), min(size.height(), 16)))
            return not r.read().isNull()
        return library.probe(path)["kind"] in ("video", "audio")
    except (OSError, ValueError, edit.EditError):
        return False


def unreadable(found):
    """Those of the [Use] whose file is there and cannot be read."""
    bad = {}
    for u in found:
        if u.path not in bad:
            bad[u.path] = os.path.exists(u.path) and not _readable(u.path, u.clip["type"])
    return [u for u in found if bad[u.path]]
