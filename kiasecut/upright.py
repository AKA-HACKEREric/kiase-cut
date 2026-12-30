"""Which way up a picture or a video file is.

A phone held upright stores a landscape picture and says beside it how to turn it: a photo in its EXIF orientation, a video in its
display matrix. A turn is said here as the degrees (0, 90, 180, 270) the stored picture is turned clockwise to be upright, + MIRROR
when it is mirrored left to right first. Everything reads files the right way up: library.probe and videoreader.info give the size
they have then (and the turn itself), pictures are read by reader() / load(), videos by ffmpeg, which turns them.

(Up to file format 21 the turn was not looked at: a photo lay on its side, a video was squeezed into its landscape size. What
becomes of the clips of such projects: the second half of this file.)

A picture's name, as the renderers pass it round and keep what they made of it by, is its path - or named(path, True): its path
with a mark, for the picture as it is stored. A video's name has another mark (named(path, fields=True)) where the clip has
不去交錯 on: its pictures come as the file has them, an interlaced one's with both fields in them (videoreader.info)."""
import concurrent.futures
import contextlib
import json
import math
import os
import re
import sys
import threading

from .i18n import tr

MIRROR = 360
AS_STORED = "\0as stored"
FIELDS = "\0fields kept"             # (before AS_STORED, where a name has both)
_QT_TURNS = {0: 0, 1: MIRROR, 2: MIRROR + 180, 3: 180, 4: 90, 5: MIRROR + 90, 6: MIRROR + 270, 7: 270}     # QImageIOHandler.Transformation


def on_its_side(turn):
    """Whether width and height change places."""
    return bool(turn) and turn % 180 == 90


def size(w, h, turn):
    """A stored size, the right way up (and the other way round)."""
    return (h, w) if on_its_side(turn) else (w, h)


# -- pictures ----------------------------------------------------------------------------------------------------------------------
def named(path, as_stored=False, fields=False):
    return path + (FIELDS if fields else "") + (AS_STORED if as_stored else "")


def path_of(name):
    return name.removesuffix(AS_STORED).removesuffix(FIELDS)


def reader(name):
    """A QImageReader that gives picture `name` upright (its size() is the stored one, as ever, and so is setScaledSize's)."""
    from PySide6.QtGui import QImageReader
    r = QImageReader(path_of(name))
    r.setAutoTransform(not name.endswith(AS_STORED))
    return r


def reader_turn(r):
    """The turn a QImageReader makes (0 when it makes none)."""
    return _QT_TURNS.get(r.transformation().value, 0) if r.autoTransform() else 0


def load(name):
    """Picture `name` as a QImage (a null one when it cannot be read)."""
    return reader(name).read()


_read = {}                           # path -> the stamp of a picture file that was decoded without a fault
READ_KEPT = 20000


def stamp(path):
    """(size, modified) of a file, which tells it from what it is once it was changed; None: it is not there."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_size, st.st_mtime_ns


def note_read(name, was):
    """Picture `name` could be decoded, with the stamp `was` before that: nobody need try again (unread.py)."""
    if len(_read) >= READ_KEPT:
        _read.clear()
    _read[path_of(name)] = was


def was_read(path):
    """Whether the picture file as it is now was decoded before."""
    was = _read.get(path)
    return was is not None and was == stamp(path)


class NotRead(RuntimeError):
    """What a clip is drawn from could not be read, in an export (must_read): nothing of the clip is drawn (Renderer.missed)."""

    def __init__(self, name, why=None):
        super().__init__(why or tr("讀不到畫面：{v}").format(v=os.path.basename(path_of(name))))
        self.path = path_of(name)


_must = threading.local()


@contextlib.contextmanager
def must_read():
    """While this lasts, on this thread, a file that cannot be read is a NotRead - not the magenta, the plain colour or the picture without its
    effect that the preview shows for it."""
    was, _must.on = strict(), True
    try:
        yield
    finally:
        _must.on = was


def strict():
    return getattr(_must, "on", False)


def got(name, read):
    """read: what was read of file `name` (nothing: it could not be) - or NotRead (must_read)."""
    if not read:
        unread.add(path_of(name))
        if strict():
            raise NotRead(name)
    return read


unread = set()                       # the files that could not be read at some time since the program started: a picture drawn meanwhile has something else in their place (framestore)


def load_big(name, to=None):
    """Picture `name` as load() gives it, however big it is (Qt's own limit is 64 million pixels), scaled to `to` (width, height) when that
    is given. For a file made of it, on a thread. It takes memory for the whole picture meanwhile: 5.5 bytes a pixel, 19 with 16 bits a
    channel (made 0.6 times as wide and high); one of 270 million pixels 1.5 GB."""
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QImageReader
    r = reader(name)
    if to:
        r.setScaledSize(QSize(*size(*to, reader_turn(r))))
    limit = QImageReader.allocationLimit()
    QImageReader.setAllocationLimit(0)
    try:
        return r.read()
    finally:
        QImageReader.setAllocationLimit(limit)


def picture_turn(path):
    """The turn a picture file says (0: none, or it cannot be read)."""
    return reader_turn(reader(path))


def picture_size(name):
    """(width, height) of picture `name` as load() gives it, or None when it cannot be read."""
    r = reader(name)
    s = r.size()
    return size(s.width(), s.height(), reader_turn(r)) if s.isValid() else None


_UNDONE = {90: "ROTATE_90", 180: "ROTATE_180", 270: "ROTATE_270"}         # (Pillow turns counter-clockwise)


def pil(name):
    """Picture `name` as a Pillow image, the way up load() gives it. (Pillow turns a TIFF by itself, and gives its size turned, before
    anybody asked: that is taken back for one shown as it is stored.)"""
    from PIL import Image, ImageOps
    im = Image.open(path_of(name))
    turn = picture_turn(path_of(name))
    if not turn:
        return im
    if im.format != "TIFF":
        return im if name.endswith(AS_STORED) else ImageOps.exif_transpose(im)
    im.load()
    if name.endswith(AS_STORED):
        im = im.transpose(Image.Transpose[_UNDONE[turn % 360]]) if turn % 360 else im
        im = im.transpose(Image.Transpose.FLIP_LEFT_RIGHT) if turn >= MIRROR else im
    return im


# -- videos ------------------------------------------------------------------------------------------------------------------------
PROBED = "stream_side_data=rotation,displaymatrix:stream_tags=rotate"      # what video_turn reads, for ffprobe's -show_entries


def video_turn(stream):
    """The turn a video stream says (ffprobe's JSON of it, with PROBED), as ffmpeg makes it; one that is no quarter turn is none (ffmpeg
    turns such a picture inside the size it has)."""
    angle, mirrored = None, False
    for d in stream.get("side_data_list") or ():
        if "rotation" in d:
            angle = -float(d["rotation"])
            m = [int(x) for x in re.findall(r"(?<![\w-])-?\d+(?!\w*:)", re.sub(r"\w+:", " ", d.get("displaymatrix") or ""))]
            if len(m) == 9 and any(m[:2]) and any(m[3:5]):       # (ffprobe cuts the angle to whole degrees: 91 is said to be 90)
                angle = math.degrees(math.atan2(m[1] / math.hypot(m[1], m[4]) if m[1] else 0.0, m[0] / math.hypot(m[0], m[3]) if m[0] else 0.0))
                mirrored = m[0] * m[4] - m[1] * m[3] < 0
    if angle is None:                                    # (an ffprobe before 5.0 has only the tag, which is clockwise)
        try:
            angle = float((stream.get("tags") or {}).get("rotate") or 0)
        except ValueError:
            return 0
    if not math.isfinite(angle) or round(angle) % 90:    # (not a number: a matrix that is all 0)
        return 0
    turn = round(angle) % 360
    return (turn + 180) % 360 + MIRROR if mirrored else turn        # (a matrix that mirrors left to right alone reads as half a turn)


def mlt_can(path, turn, video):
    """Whether MLT shows the file the way up it says. It never mirrors a video; of the pictures only a JPEG is sure to be turned (newer
    ones turn a TIFF too)."""
    return not turn or (turn < MIRROR if video else path.lower().endswith((".jpg", ".jpeg")))


CARD_TURNS = {90: ",transpose=clock", 180: ",hflip,vflip", 270: ",transpose=cclock"}


def on_card(turn):
    """Whether a card may decode a video with this turn: its pictures are turned once they are back (after_card), which ffmpeg does
    not do by itself; a mirrored one is left to the CPU, where it does."""
    return not turn or turn in CARD_TURNS


def after_card(vf, turn):
    """The filters `vf`, which bring a decoded picture back from the card, and then turn it."""
    return vf + CARD_TURNS.get(turn, "")


# -- what was put in before turns were looked at -----------------------------------------------------------------------------------
# Whoever holds a file (a clip's media, a mask, an effect colour's source, a shape with pictures, a solid with a surface, a component's
# clip with pictures of its own) says of it:
#   turn        how the file is turned (video_turn, picture_turn); None: the file could not be looked at yet. Not there: a program that
#               did not look at turns put it in, or it is no turned one of a kind that says so (all but media)
#   as_stored   it is shown as it always was: the picture as it is stored, a video squeezed into the size it is stored in
# A clip that nobody adjusted is put upright - as it comes when it is dropped in now. Any other keeps its look, down to the pixel,
# because nothing of it changes: neither its numbers nor the picture they are about. What cannot be told counts as adjusted.
PLAIN_TRANSFORM = {"scale": 1.0, "scale_y": 1.0}            # what a new clip has; everything else: 0, "", nothing
FREE_TRANSFORM = ("opacity", "scale_link")                  # ... but these say nothing of its shape or place
FREE_KEYS = frozenset((                                     # what a clip may have and still be as it was put in (its sound, its times, its name)
    "id", "type", "name", "named", "color", "start_us", "duration_us", "source_start_us", "media", "transform", "compound_id", "compound",
    "volume", "fade_in_us", "fade_out_us", "sound_effects", "pan", "routes", "audio_stream", "channels", "normalize", "normalize_mode", "eq", "beat",
    "speed", "speed_curve", "keep_pitch", "freeze", "frame_interp", "transition"))
PICTURE_KEYS = ("fill_image", "stroke_image", "pt_sprite_image")        # (library.ASSET_PICTURES)


def as_stored(holder):
    return bool(holder.get("as_stored")) or ("turn" in holder and holder["turn"] is None)


def picture(holder, path):
    """The name (named) of the picture at path as `holder` shows it."""
    return named(path, as_stored(holder) and not path.lower().endswith((".svg", ".svgz")), bool(holder.get("keep_fields")))


def look(path, video):
    """(how the file is turned, its stored (w, h)), or None when it cannot be looked at: it is not there, or not all of it yet."""
    if video:
        from . import videoreader
        inf = videoreader.info(path)
        return None if inf is None else (inf.get("turn", 0), size(inf["w"], inf["h"], inf.get("turn", 0)))
    if not os.path.isfile(path):
        return None
    if path.lower().endswith((".svg", ".svgz")):
        return 0, (0, 0)
    r = reader(path)
    s = r.size()
    return (reader_turn(r), (s.width(), s.height())) if s.isValid() else None


def _look_at(files):
    """{(path, whether it is a video): look()}: several at a time - each video asks ffprobe - and no longer than LOOK_S altogether."""
    out = {f: look(*f) for f in files if not f[1]}
    known = _known()
    keys = {f: _key(f[0]) for f in files if f[1]}
    out.update({f: known[k] for f, k in keys.items() if k in known})
    videos = [f for f in keys if f not in out]
    if videos:
        pool = concurrent.futures.ThreadPoolExecutor(8, "which way up")
        jobs = {pool.submit(look, *f): f for f in videos}
        done, _late = concurrent.futures.wait(jobs, LOOK_S)
        new = {jobs[j]: j.result() for j in done}
        pool.shutdown(wait=False, cancel_futures=True)
        out.update(new)
        _remember({keys[f]: got for f, got in new.items() if got is not None and keys[f]})
    return out


LOOK_S = 10.0

# What was seen of videos, kept between runs: an old project that is opened and not saved asked ffprobe about every one of them each time
SEEN_MAX = 20000                                            # (so many files: some 1.5 MB)
_seen = None                                                # {_key: (turn, (w, h))}, the oldest first; None: not read yet
_seen_lock = threading.Lock()


def _seen_file():
    base = os.environ.get("XDG_CACHE_HOME")
    if not base:
        from PySide6.QtCore import QStandardPaths
        base = QStandardPaths.writableLocation(QStandardPaths.GenericCacheLocation) or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "KiaseCut", "video-turns-1.json")             # (another number when video_turn says something else of a file)


def _key(path):
    """The name what was seen of a file is kept by: another one once it is another file. None: it is not there."""
    from . import proxies
    try:
        return proxies.key(path)
    except OSError:
        return None


def _known():
    global _seen
    with _seen_lock:
        if _seen is None:
            _seen = {}
            try:
                with open(_seen_file(), encoding="utf-8") as fh:
                    _seen = {k: (int(turn), (int(w), int(h))) for k, (turn, w, h) in json.load(fh).items()}
            except FileNotFoundError:
                pass
            except (OSError, ValueError, TypeError, AttributeError) as exc:
                print(f"kiasecut: {_seen_file()} cannot be read and is made anew: {exc}", file=sys.stderr)
        return dict(_seen)


def _remember(new):
    global _seen
    if not new:
        return
    _known()
    with _seen_lock:
        _seen = dict(list({**_seen, **new}.items())[-SEEN_MAX:])
        path = _seen_file()
        tmp = f"{path}.{os.getpid()}.tmp"
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({k: [turn, w, h] for k, (turn, (w, h)) in _seen.items()}, fh)
            os.replace(tmp, path)
        except OSError as exc:                               # (asked again the next time, then)
            print(f"kiasecut: {path} cannot be written: {exc}", file=sys.stderr)


def has_media(c):
    return c.get("type") in ("image", "video") and bool((c.get("media") or {}).get("path")) and not any(c.get(k) for k in ("asset", "viz", "obs"))


def _others(c):
    """[(who holds it, path, whether it is a video)] of the pictures and videos of clip c that are not its media."""
    out = []
    m = c.get("mask")
    for h in ([m] if isinstance(m, dict) else []) + [s for e in c.get("effects") or () for s in (e.get("sources") or {}).values()]:
        out += [(h, h[k], k == "video") for k in ("image", "video") if isinstance(h.get(k), str) and h[k]]
    s = c.get("solid")
    if isinstance(s, dict) and s.get("surface"):
        out.append((s, s["surface"], (s.get("surface_info") or {}).get("kind") == "video"))
    held = [(c["asset"], c["asset"].get(k)) for k in PICTURE_KEYS] if isinstance(c.get("asset"), dict) else []
    held += [(c, v) for v in (c.get("params") or {}).values()]
    for h, v in held:
        for path in [k[1] for k in v.get("keys") or ()] if isinstance(v, dict) else [v]:
            if isinstance(path, str) and _PICTURE.search(path):
                out.append((h, path, False))
    return out


_PICTURE = re.compile(r"\.(jpe?g|png|webp|tiff?|heic|heif|avif|bmp|gif)$", re.I)


def _plain(c):
    """Whether clip c is, but for its times and its sound, as it was when it was put in."""
    for k, v in (c.get("transform") or {}).items():
        if k not in FREE_TRANSFORM and (isinstance(v, (dict, list)) or (v or 0.0) != PLAIN_TRANSFORM.get(k, 0.0)):
            return False
    return not any(v and k not in FREE_KEYS for k, v in c.items())


class _Project:
    """What tells whether a clip of project p was adjusted (untouched)."""

    def __init__(self, p):
        from . import project
        self.comps = p.get("compounds") or {}
        self.home, self.track, self.shown, self.levels = {}, {}, {}, {}
        self.drawn = set()                                   # the compounds that are a mask, or a source of an effect or of a shared node
        said = []                                            # every string that is no id of its own: who is named by somebody
        exprs = {}                                           # {compound: its expressions}

        def strings(v, key=""):
            if isinstance(v, dict):
                for k, x in v.items():
                    if k not in ("id", "home", "stood", "made_for", "transition", "compound_id"):
                        strings(x, k)
            elif isinstance(v, (list, tuple)):
                for x in v:
                    strings(x, key)
            elif isinstance(v, str):
                said.append(v)
        for kid, comp in self.comps.items():
            for t in project.all_tracks(comp.get("tracks") or [], inline=False):
                for c in t["clips"]:
                    self.home[c["id"]], self.track[c["id"]] = kid, t.get("id")
                    if c.get("compound_id"):
                        self.shown.setdefault(c["compound_id"], []).append(c)
                    self.drawn |= {h["compound_id"] for h in project.compound_holders(c) if h is not c}
                    strings({k: v for k, v in project.unlinked(c).items() if k not in ("name", "media")})
                    if c.get("expr"):
                        exprs.setdefault(kid, []).append(str(c["expr"]))
        for n in (p.get("vfx_nodes") or {}).values():
            self.drawn |= {s["compound_id"] for s in (n.get("sources") or {}).values() if isinstance(s, dict) and s.get("compound_id")}
        strings(list((p.get("vfx_nodes") or {}).values()))
        strings(p.get("rack"))
        strings([comp.get("params") for comp in self.comps.values()])
        self.said = set(said)
        self.words = "\n".join(s for s in self.said if '"' in s or "'" in s)
        self.by_number = {kid for kid, all_ in exprs.items() if "layer" in " ".join(all_)}      # (an expression that counts layers may mean any)

    def untouched(self, c):
        kid, name = self.home.get(c["id"]), c.get("name") or ""
        if kid is None or not _plain(c) or c["id"] in self.said or self.track[c["id"]] in self.said or kid in self.by_number:
            return False
        if name and (f'"{name}"' in self.words or f"'{name}'" in self.words):
            return False
        return self._level(kid)

    def _level(self, kid):
        """Whether what is in compound kid comes out as it is in it, wherever it is shown - as itself only: one that cuts or colours
        something else would do that otherwise."""
        if kid not in self.levels:
            comp = self.comps[kid]
            self.levels[kid] = False                         # (a loop ends here)
            self.levels[kid] = (kid not in self.drawn and comp.get("canvas") != "parent" and not comp.get("component") and not comp.get("auto_layout") and not comp.get("camera")
                                and (bool(comp.get("fit")) or kid not in self.said) and all(self.untouched(c) for c in self.shown.get(kid, ())))
        return self.levels[kid]


class Plan:
    """What becomes of the files of a project that were put in before turns were looked at. up: the ids of the clips that are put
    upright; kept: of those that keep the look they had. apply() does it; leave() keeps everything as it was, to be looked at again."""

    def __init__(self):
        self.up, self.kept, self._quiet, self._turned = [], [], [], []

    def __bool__(self):
        """Whether there is something to tell: a clip that is put upright, or that keeps its look."""
        return bool(self.up or self.kept)

    def note(self, holder, new):
        """What is known of holder's file, and nothing to tell of (left out when it says so already)."""
        if any(k not in holder or holder[k] != v for k, v in new.items()):
            self._quiet.append((holder, new))

    @property
    def pending(self):
        """Whether there is something to write down, told or not: that a file is no turned one is known now, too. (Left out, such a
        file counted as one that could not be looked at for as long as the project was open.)"""
        return bool(self._quiet or self._turned)

    def apply(self):
        for holder, new in self._quiet + self._turned:
            holder.update(new)
        return self

    def leave(self):
        for holder, new in self._quiet:
            holder.update(new)
        for holder, new in self._turned:
            holder.update(turn=None) if "width" in holder else holder.update(new)
        self.up, self.kept = [], []
        return self


def plan(p, old=False, only=None, keep_all=False, imported=False):
    """The Plan for project p. old: it was saved by a program that did not look at turns (project.UPRIGHT_READER), so what does not
    say is what such a program put in; else only what a size betrays is. only: the ids of the clips to look at (else all of it).
    keep_all: every clip keeps its look, adjusted or not. imported: p was just made (imported), so one that is not turned is noted too."""
    from . import project
    out = Plan()
    clips = [c for c in project.all_clips(p) if only is None or c["id"] in only]
    items = [] if only is not None else [it for it in (p.get("library") or {}).get("items", []) if it.get("kind") in ("image", "video") and it.get("path")]
    unsaid = lambda h: h.get("turn") is None
    media = [(c, c["media"], c["type"] == "video") for c in clips if has_media(c) and unsaid(c["media"])]
    others = [(c, h, path, video) for c in clips for h, path, video in _others(c) if unsaid(h) and (old or "turn" in h)]
    shared = [(None, s, s[k], k == "video") for n in (p.get("vfx_nodes") or {}).values() for s in (n.get("sources") or {}).values()
              for k in ("image", "video") if s.get(k) and unsaid(s) and (old or "turn" in s)] if only is None else []
    items = [it for it in items if unsaid(it)]
    if not (media or others or shared or items):
        return out
    seen = _look_at({(m["path"], v) for _c, m, v in media} | {(path, v) for _c, _h, path, v in others + shared}
                    | {(it["path"], it["kind"] == "video") for it in items})
    turned = lambda got: got is not None and got[0]
    for it in items:
        got = seen.get((it["path"], it["kind"] == "video"))
        if turned(got):
            w, h = size(*got[1], got[0])
            out.note(it, dict(turn=got[0], width=w, height=h) if it.get("width") else dict(turn=got[0]))
        elif got is not None or old or "turn" in it:
            out.note(it, {"turn": None if got is None else 0})
    facts = _Project(p) if any(turned(seen.get((m["path"], v))) for _c, m, v in media) else None
    for c, m, video in media:
        got = seen.get((m["path"], video))
        was_old = old or "turn" in m
        if got is None:
            if was_old:
                out.note(m, {"turn": None})
            continue
        turn, stored = got
        up, now = size(*stored, turn), (m.get("width"), m.get("height"))
        if not turn or (now == up and (video or not was_old)):
            # (nothing to turn; put in upright; a video that has its upright size - 剪映's drafts say that one, and upside down it is the
            # same - was always shown right, for ffmpeg turned it)
            if turn or was_old or imported:              # (a file of this format is not changed by being read)
                out.note(m, {"turn": turn})
        elif now in (stored, up) and not keep_all and facts.untouched(c):
            out._turned.append((m, {"turn": turn, "width": up[0], "height": up[1]}))
            out.up.append(c["id"])
        else:
            out._turned.append((m, {"turn": turn, "as_stored": True}))
            out.kept.append(c["id"])
    for c, h, path, video in others + shared:
        got = seen.get((path, video))
        if got is None:
            out.note(h, {"turn": None})
        elif got[0]:
            out._turned.append((h, {"turn": got[0], "as_stored": True}))
            if c is not None and c["id"] not in out.kept and c["id"] not in out.up:
                out.kept.append(c["id"])
        elif "turn" in h:
            out.note(h, {"turn": 0})
    return out


last = None                     # the Plan of the clips that were last put into an open project by an edit (look_over), for the window to tell


def look_over(p, clips):
    """Clips that an edit has just put into project p (pasted, a compound of the Library with what is in it): those a program that did
    not look at turns made are treated as such a project's are."""
    global last
    from . import project
    ids, todo = set(), list(clips)
    while todo:
        c = todo.pop()
        if c["id"] not in ids:
            ids.add(c["id"])
            comp = (p.get("compounds") or {}).get(c.get("compound_id"))
            todo += [k for t in project.all_tracks((comp or {}).get("tracks") or [], inline=False) for k in t["clips"]]
    got = plan(p, only=ids).apply()
    if got:
        last = got


def imported(p):
    """Project p was just made of another program's timeline: its media say how their files are turned, so that nobody asks ffprobe about
    all of them each time it is opened. What there is to tell of (a Plan) is left for when it is opened."""
    for holder, new in plan(p, imported=True)._quiet:
        holder.update(new)
    return p


def waiting(p):
    """Whether project p has a file that could not be looked at when it was to be, and that is there now."""
    from . import project
    late = {h_path for c in project.all_clips(p)
            for h, h_path in ([(c["media"], c["media"]["path"])] if has_media(c) else []) + [(h, path) for h, path, _v in _others(c)]
            if "turn" in h and h["turn"] is None}
    late |= {it["path"] for it in (p.get("library") or {}).get("items", []) if "turn" in it and it["turn"] is None and it.get("path")}
    return any(os.path.isfile(path) for path in late)


def stands_in(holder, info, keys=("width", "height")):
    """`holder`'s file was replaced by another (relink.py; info: library.probe's of it): its size, as the holder shows it."""
    w, h, turn = info["width"], info["height"], info.get("turn", 0)
    if as_stored(holder):
        w, h = size(w, h, turn)
        if holder.get("turn") is not None:
            holder["turn"] = turn
    elif "turn" in holder or turn:
        holder["turn"] = turn
    holder[keys[0]], holder[keys[1]] = w, h


def is_picture(path):
    return bool(_PICTURE.search(path))


def of_item(it):
    """What the media of a clip made of library item `it` say of its turn - and of its size, where the item has that of the file as it is
    stored: nobody could look at the file yet when the project was opened."""
    if it.get("turn") is not None:
        return {"turn": it["turn"]}
    video = it["kind"] == "video"
    got = look(it["path"], video) if video or is_picture(it["path"]) else None
    if got is None:
        return {"turn": None} if "turn" in it else {}
    w, h = size(*got[1], got[0])
    return {"turn": got[0], "width": w, "height": h} if got[0] else {"turn": 0}


def library_says(m):
    """What a library item made of a clip's media m says: the file's upright size, whatever the clip shows."""
    if not m.get("turn"):
        return {}
    w, h = m.get("width"), m.get("height")
    if m.get("as_stored") and on_its_side(m["turn"]) and not _says_upright(w, h, m["path"], m.get("duration_us") is not None):
        w, h = h, w
    return {"turn": m["turn"], "width": w, "height": h}


def _says_upright(w, h, path, video):
    """Whether w x h, what a holder that keeps the old look says its file's size is, is the size it has upright already (as 剪映's
    drafts say it) and not the one it is stored in."""
    got = look(path, video)
    return got is not None and size(*got[1], got[0]) == (w, h) != got[1]


def chosen(holder, path, video=False):
    """`holder` (a mask, a source, a shape, a solid, a component's clip) was given the file at path now: it is shown upright."""
    holder.pop("as_stored", None)
    holder.pop("turn", None)
    got = look(path, video) if path else None
    if got and got[0]:
        holder["turn"] = got[0]


def used(data):
    """Whether anything that is seen of a stored project counts on its file being shown upright: a program before UPRIGHT_READER would
    not. (Not its material library: a file in it shows nothing yet, and every file that was ever used is there - a project whose clips
    all kept their look was not to be opened by an older program for it.)"""
    from . import project
    held = lambda h, video=False: bool(h.get("turn")) and not h.get("as_stored") and (not video or on_its_side(h["turn"]))
    # (video: one that is only upside down, or mirrored, an older program shows right as well)
    if any(held(s) for n in (data.get("vfx_nodes") or {}).values() for s in (n.get("sources") or {}).values()):
        return True
    return project._any_clip(data, lambda c: has_media(c) and held(c["media"], c["type"] == "video") or any(held(h) for h, _p, _v in _others(c)))


# -- 照原檔方向修正 ----------------------------------------------------------------------------------------------------------------
def _kept_by(c):
    """Those of clip c's holders that keep the look of a file that is turned: [(holder, path, whether it is a video)]."""
    out = [(c["media"], c["media"]["path"], c["type"] == "video")] if has_media(c) and c["media"].get("as_stored") and c["media"].get("turn") else []
    for h, path, video in _others(c):
        if h.get("as_stored") and h.get("turn") and not any(h is x[0] for x in out):
            out.append((h, path, video))
    return out


def is_kept(c):
    return bool(_kept_by(c))


def kept(p):
    """[(compound id, clip)] of the clips of project p that keep the look they had, each once, by level and time."""
    from . import project
    out = [(kid, c) for kid, comp in (p.get("compounds") or {}).items() for t in project.all_tracks(comp.get("tracks") or [], inline=False)
           for c in t["clips"] if is_kept(c)]
    return sorted(out, key=lambda x: (str(x[0]), x[1]["start_us"]))


SIZES = (("width", "height"), ("img_w", "img_h"), ("vid_w", "vid_h"))


def fix(c, canvas):
    """照原檔方向修正: clip c (on a canvas (w, h)) shows its files upright, as one that is put in now does. What turned or stretched it
    to make up for how it lay is taken back, where it is plain to see: a photo turned just as far as it lay on its side, a video
    stretched back into its shape - as big as it looked. Everything else of it stays."""
    for h, path, video in _kept_by(c):
        turn = h["turn"]
        h.pop("as_stored")
        swaps = lambda w, h: on_its_side(turn) and not _says_upright(w, h, path, video)
        if h is c.get("media"):
            _take_back(c, canvas, turn, swaps(h["width"], h["height"]))
        if on_its_side(turn):
            for a, b in SIZES:
                if a in h and b in h and swaps(h[a], h[b]):
                    h[a], h[b] = h[b], h[a]
            info = h.get("surface_info")
            if isinstance(info, dict) and "width" in info and "height" in info and swaps(info["width"], info["height"]):
                info["width"], info["height"] = info["height"], info["width"]
    return c


def _take_back(c, canvas, turn, swaps):
    """(swaps: the size it says is that of the picture as it is stored, on its side)"""
    m, tf, side = c["media"], c["transform"], on_its_side(turn)
    sx, sy, rot = tf.get("scale", 1.0), tf.get("scale_y", tf.get("scale", 1.0)), tf.get("rotation", 0.0)
    if any(isinstance(v, dict) for v in (sx, sy, rot)):      # (keyframes: they are the user's)
        return
    W, H = canvas
    w, h = m["width"], m["height"]
    uw, uh = (h, w) if swaps else (w, h)
    was, now = min(W / w, H / h), min(W / uw, H / uh)
    if c["type"] == "image" and turn < MIRROR and rot and abs((rot - turn + 180) % 360 - 180) < 0.01:
        tf["rotation"] = 0.0
        if side:                                             # (it looks h x w: as big, when that is its shape)
            a, b = h * was * sy / (uw * now), w * was * sx / (uh * now)
            sx, sy = (a, b) if swaps or abs(a / b - 1) < 0.03 else (sx, sy)
    elif c["type"] == "video" and side and abs(w * sx / (h * sy) / (uw / uh) - 1) < 0.03:
        sx = sy = w * was * sx / (uw * now)
    elif side and abs(sx - sy) > 1e-9:
        sy = sx
    else:
        return
    tf["scale"] = round(sx, 6)
    if abs(sx - sy) < 1e-5:
        tf.pop("scale_y", None)
    else:
        tf["scale_y"] = round(sy, 6)
