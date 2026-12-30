"""預覽存到硬碟: frames of the preview that were slow to draw, kept in the project's cache (frames/), so that playing over them is
smooth when the project is opened again, and past what the RAM preview (framecache.py) has room for.

A frame's file is named <what covers it>-<how it is drawn>-<frame>.frame. The first is a digest of everything the RAM preview drops the
frame for (framecache.signatures: the clips that show there, in their order, and what every frame depends on), and of what that leaves out because it
does not change while the program runs, or is told in another way: each file those clips read (its size and time), the program with its
effects, and the fonts there are. So nothing is ever compared or dropped after an edit: a frame of another project state has another
name, and an undo finds the old ones again.

The pictures are JPEGs (0.7 MB at 1080p; exact they are 5.7): not quite the frame, so the player shows one at once and draws the
frame it rests on again (ui/player.py). Kept only are frames that took longer to draw than to read, and none whose clips hear a sound (what
is measured of it changes on its own).

Everything here runs on the player's thread, but for the reading ahead (ahead)."""
import bisect
import collections
import concurrent.futures
import hashlib
import io
import json
import math
import os
import re
import struct
import sys
import time
import zlib

import numpy as np
from PySide6.QtCore import Qt, qVersion
from PySide6.QtGui import QImage

from . import cachelimit, fonts, framecache, fx, nodegraph, upright

UNTOLD = (b"viz", b"nodes/names", b"spectrumdata") + framecache.HEARING       # in a clip: what it shows is not all told (a sound, the project's and the tracks' names)
KIND = "frames"                          # the folder in the project's cache (cachelimit.KINDS)
NAME = re.compile(r"([0-9a-f]{32})-([0-9a-f]{8})-(\d+)\.frame")
MAGIC = b"KCF1"
QUALITY = 95
SLOW_S = 0.04                            # drawn quicker than this a frame is not kept: reading it takes about 0.015 s, one full of detail more
SHARE = 0.5                              # of the caches' limit on disk: the most this project's frames take
AHEAD = 3                                # frames read before they are shown, while playing
LEFT_S = 3600                            # a file begun this long ago and never finished was left by a program that ended
UNLIKE = 24                              # (alike) of 255: what the JPEG does to a picture is far under it
HEAD_MOST = 4096
SVG_MOST = 32 << 20
FORMATS = {"RGBA8888": QImage.Format_RGBA8888, "RGBA8888_Premultiplied": QImage.Format_RGBA8888_Premultiplied,
           "RGBX8888": QImage.Format_RGBX8888}
_NAMES = {v: k for k, v in FORMATS.items()}


def pack(img, took, margin):
    """The bytes of a frame's file."""
    from PIL import Image
    if img.format() not in _NAMES:
        img = img.convertToFormat(QImage.Format_RGBA8888_Premultiplied)
    w, h = img.width(), img.height()
    whole = Image.frombuffer("RGBA", (w, h), bytes(img.constBits()), "raw", "RGBA", img.bytesPerLine(), 1)
    out = io.BytesIO()
    whole.convert("RGB").save(out, "JPEG", quality=QUALITY, subsampling=0)
    alpha = whole.getchannel("A")
    clear = b"" if alpha.getextrema()[0] == 255 else zlib.compress(alpha.tobytes(), 1)
    head = json.dumps({"w": w, "h": h, "format": _NAMES[img.format()], "took": took, "margin": margin, "rgb": out.tell(),
                       "alpha": len(clear)}).encode()
    return MAGIC + struct.pack("<I", len(head)) + head + out.getvalue() + clear


def unpack(data, geometry=None):
    """The QImage of a frame's file (its text "lossy", "took" and "margin" set), or None when it is not a whole one, or not as big as one
    drawn so (geometry: width, height, margin) can be. The file may have come with somebody else's project."""
    from PIL import Image
    try:
        if data[:4] != MAGIC:
            return None
        n = struct.unpack("<I", data[4:8])[0]
        if n > HEAD_MOST:
            return None
        head = json.loads(data[8:8 + n])
        at, w, h, took, margin = 8 + n, int(head["w"]), int(head["h"]), float(head["took"]), head["margin"]
        if len(data) != at + head["rgb"] + head["alpha"] or not math.isfinite(took) or not math.isfinite(margin) or w < 1 or h < 1:
            return None
        if geometry is not None:
            round_it = 1 + 2 * max(0.0, float(geometry[2]))
            if w > geometry[0] * round_it + 8 or h > geometry[1] * round_it + 8 or abs(margin - geometry[2]) > 1e-6:
                return None
        with Image.open(io.BytesIO(data[at:at + head["rgb"]]), formats=["JPEG"]) as im:
            if im.size != (w, h):
                return None
            im = im.convert("RGBA")
        if head["alpha"]:
            plane = zlib.decompressobj().decompress(data[at + head["rgb"]:], w * h)
            im.putalpha(Image.frombytes("L", (w, h), plane))
        raw = im.tobytes()
        if head["alpha"] and head["format"] == "RGBA8888_Premultiplied":       # (the JPEG gave some more colour than they have opacity)
            a = np.frombuffer(raw, np.uint8).reshape(h, w, 4).copy()
            np.minimum(a[..., :3], a[..., 3:], out=a[..., :3])
            raw = a.tobytes()
        img = QImage(raw, w, h, w * 4, FORMATS[head["format"]]).copy()
    except (ValueError, KeyError, TypeError, AttributeError, OSError, OverflowError, RecursionError, MemoryError, struct.error, zlib.error,
            Image.DecompressionBombError):
        return None                                  # (cut short, or damaged: drawn, and written, again)
    img.setText("lossy", "1")
    img.setText("took", repr(took))
    img.setText("margin", repr(margin))
    return img


def is_lossy(img):
    return img.text("lossy") == "1"


def alike(a, b):
    """Whether two pictures of one frame show the same (looked at small: a JPEG's own faults even out)."""
    if a.size() != b.size():
        return False
    small = []
    for i in (a, b):                                 # (im is held while its bytes are read: constBits() does not)
        im = i.scaled(64, 36, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGBA8888_Premultiplied)
        small.append(np.frombuffer(bytes(im.constBits()), np.uint8).astype(int))
    return int(abs(small[0] - small[1]).max()) <= UNLIKE


# what names a file: a href or url(...) that is not "#..." (in it) or "data:..."
_ELSEWHERE = re.compile(rb"""href\s*=\s*["'](?!\s*(?:#|data:))|@import|url\((?!(?:\s|["']|&quot;|&apos;|&#3[49];)*(?:#|data:))""")
_svgs = {}                               # SVG file -> (its stamp, whether it shows another file)


def _links_out(path, stamp):
    """Whether an SVG file shows pictures of other files (which this does not look at)."""
    got = _svgs.get(path)
    if got is None or got[0] != stamp:
        try:
            with open(path, "rb") as fh:
                text = fh.read(SVG_MOST + 1)
            links = len(text) > SVG_MOST or b"\0" in text or _ELSEWHERE.search(text) is not None        # (zeros: UTF-16, not looked through)
        except OSError:
            links = True
        got = _svgs[path] = (stamp, links)
    return got[1]


def _program():
    """What draws the pictures: the program's files and its effects', by size and time."""
    top = os.path.dirname(os.path.abspath(__file__))
    parts = [qVersion()]
    for folder, dirs, files in os.walk(top):
        dirs[:] = sorted(d for d in dirs if d not in ("__pycache__", "ui"))
        parts += [(os.path.relpath(p, top), upright.stamp(p)) for p in (os.path.join(folder, f) for f in sorted(files))]
    if getattr(sys, "frozen", False):                # (built: the modules are in it)
        parts.append(("", upright.stamp(sys.executable)))
    return hashlib.blake2b(repr(parts).encode(), digest_size=16).digest()


def _fonts():
    """The fonts there are, by size and time, and what stands in for those that are not (字體對應)."""
    return hashlib.blake2b(repr((sorted(fonts.font_files().items()), fonts.map_key())).encode("utf-8", "replace"), digest_size=16).digest()


def _untold(e):
    """Whether clip e (a framecache._Clip) shows something that is told nowhere in it (UNTOLD, as a whole word of it: a picture in a
    folder called "viz" is a picture)."""
    return any(b"\0" + a + w + b"\0" in e.hay for w in UNTOLD for a in (b"", b"builtin:"))


def _hears_by_parameter(e, c):
    """Whether an effect of clip c has a sound among its own parameters (its graph says so there alone)."""
    return b"\0sound\0" in e.hay and any(x.get("type") == "sound" for f in c.get("effects") or () if isinstance(f, dict) and f.get("graph")
                                         for x in nodegraph.exposed(f["graph"]))


def _paths(e):
    """The files a clip names (e: its framecache._Clip)."""
    if e.paths is None:
        e.paths = [p for p in (w.decode("utf-8", "surrogatepass") for w in e.hay.split(b"\0") if b"/" in w or b"\\" in w)
                   if len(p) < 4096 and "\n" not in p and os.path.isabs(p)]
    return e.paths


class FrameStore:
    def __init__(self):
        self.on = False
        self.folder = None                   # frames/ of the project's cache (None: it has none)
        self.index = {}                      # (cover, how) -> {frame: bytes of its file}
        self.bytes = 0
        self.stretches = []                  # [(first, end, cover or None)] of the view followed, one after another
        self._lo = []
        self.view = None                     # the view they are of
        self.first = {}                      # file -> its stamp when it was first looked at: one replaced since may still be drawn from memory
        self.program = None                  # (fx.generation, _program()) as of then
        self.fonts = None                    # (what tells that they may have changed, _fonts())
        self.reads = {}                      # cover -> [(file, its stamp)] of what its clips read
        self.told_full = False
        self.error = None                    # why nothing is written any more (OSError, or "full"), told once by the player
        self.stopped = False
        self._reading = collections.OrderedDict()       # path -> future (ahead)
        self._pool = None

    def close(self):
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None
        self._reading.clear()

    # what is where ------------------------------------------------------------------------
    def follow(self, view, cache, cache_dir):
        """Work out what covers each frame of view (cache: the FrameCache, set to the same view)."""
        # (a project not saved yet: its folder is not found again)
        folder = os.path.join(cache_dir, KIND) if cache_dir and os.path.basename(os.path.dirname(cache_dir)) != "unsaved" else None
        if folder != self.folder:
            self.folder, self.stopped = folder, False
            self._look()
        elif self.told_full:
            self.stopped = False                     # (what filled it may be of another state now, and go: _room)
        self.view = view
        if self.program is None or self.program[0] != fx.generation:      # (an effect's file was read again: it may be another)
            self.program = (fx.generation, _program())
        state = (fonts.map_key(), fonts.changes())
        if self.fonts is None or self.fonts[0] != state:
            self.fonts = (state, _fonts())
        self.stretches = self._covers(view, cache) if folder else []
        self._lo = [s[0] for s in self.stretches]

    def _look(self):
        self.index, self.bytes = {}, 0
        self._reading.clear()
        now = time.time()
        try:
            with os.scandir(self.folder or "") as it:
                for e in it:
                    m = NAME.fullmatch(e.name.removesuffix(".part"))
                    if m is None:
                        continue
                    try:
                        st = e.stat()
                        if not e.name.endswith(".part"):
                            self.index.setdefault((m[1], m[2]), {})[int(m[3])] = st.st_size
                            self.bytes += st.st_size
                        elif now - st.st_mtime > LEFT_S:
                            os.remove(e.path)
                    except FileNotFoundError:
                        pass                         # (let go meanwhile, by another program or for the limit)
        except FileNotFoundError:
            pass                                     # (nothing kept yet)
        except OSError as exc:
            self.error, self.stopped = exc, True

    def _covers(self, view, cache):
        self.reads = {}
        if any(isinstance(p, dict) and (p.get("sound") or p.get("track")) for p in view.get("rack") or ()):
            return []                                # (a sound, or a clip's motion tracking - wherever that is -, anything may follow)
        by_id, compounds = {}, view.get("compounds") or {}
        for t in view.get("tracks") or ():
            for c in t.get("clips") or ():
                by_id[c.get("id") or id(c)] = c
        again, now, stamps, inside, ids = bool(view.get("shared_copy")), {}, {}, {}, tuple(compounds)
        rank = {tid: i for i, tid in enumerate(cache.order)}

        def own(cs):
            """(files, the compounds named, whether they can be kept) of some clips (or what else a compound holds), those compounds left out."""
            files, names, good = set(), set(), True
            for c in cs:
                e = framecache._clip(c, now, (), again)
                files.update(_paths(e))
                names.update(k for k in (*framecache._names(e.hay, compounds, ids), *(c.get("variant_comps") or ())) if k in compounds)
                good = good and not _untold(e) and not _hears_by_parameter(e, c)
            return files, names, good

        def clip(c):
            """(files, whether it can be kept) of a clip, with every compound it shows at any depth."""
            files, names, good = own([c])
            seen, more = set(), list(names)
            while more:
                k = more.pop()
                if k in seen:
                    continue
                seen.add(k)
                if k not in inside:
                    tracks = compounds[k].get("tracks") or ()
                    inside[k] = own([{a: b for a, b in compounds[k].items() if a != "tracks"}]
                                    + [{a: b for a, b in t.items() if a != "clips"} for t in tracks]
                                    + [x for t in tracks for x in t.get("clips") or ()])
                f, n, g = inside[k]
                files, good = files | f, good and g
                more += n
            return files, good

        def stamp(path):
            if path not in stamps:
                stamps[path] = upright.stamp(path)
                self.first.setdefault(path, stamps[path])
            return stamps[path]

        level = hashlib.blake2b(repr(sorted((str(k), v) for k, v in cache.clips.items())).encode(), digest_size=16).digest()
        marks, parts = collections.defaultdict(lambda: ([], [])), {}
        read = {}                                    # (clip -> [(file, stamp)])
        for key, (lo, hi, sig) in cache.clips.items():
            c = by_id.get(key[1] if isinstance(key, tuple) and key[0] == "transition" else key)
            files, good = clip(c) if c is not None else (set(), False)
            told = [(p, stamp(p)) for p in sorted(files)]
            good = good and all(self.first[p] == s for p, s in told) \
                and not any(p.lower().endswith(".svg") and _links_out(p, s) for p, s in told)
            if c is not None and (c.get("expr") or c.get("links")):         # (what it follows may be anywhere on the level)
                sig = sig + level
            parts[key] = (rank.get(cache.on_track.get(key), -1), lo, sig, repr(told)) if good else None
            read[key] = told
            marks[lo - framecache.PAD][0].append(key)
            marks[max(hi, lo) + framecache.PAD][1].append(key)
        out, live = [], set()
        ends = sorted(marks)
        for i, at in enumerate(ends):
            live.difference_update(marks[at][1])
            live.update(marks[at][0])
            if i + 1 < len(ends) and live:
                shown = [parts[k] for k in live]
                cover = None if None in shown else hashlib.blake2b(
                    self.program[1] + self.fonts[1] + cache.whole + repr(sorted(shown)).encode(), digest_size=16).hexdigest()
                if cover is not None:
                    self.reads[cover] = [f for k in live for f in read[k]]
                out.append((at, ends[i + 1], cover))
        return out

    def _cover(self, pos):
        i = bisect.bisect_right(self._lo, pos) - 1
        return self.stretches[i][2] if i >= 0 and pos < self.stretches[i][1] else None

    @staticmethod
    def _how(geometry):
        return hashlib.blake2b(repr(geometry).encode(), digest_size=4).hexdigest()

    def _find(self, pos, geometry, span=None):
        """(cover, how, the frame that is kept for pos: itself, or one of its still stretch span), or None."""
        cover = self._cover(pos) if self.on else None
        if cover is None:
            return None
        key = (cover, self._how(geometry))
        have = self.index.get(key)
        if not have:
            return None
        if pos in have:
            return (*key, pos)
        if span:
            p = next((p for p in have if span[0] <= p < span[1] and self._cover(p) == cover), None)
            if p is not None:
                return (*key, p)
        return None

    def has(self, pos, geometry, span=None):
        return self._find(pos, geometry, span) is not None

    def positions(self, geometry, spans=()):
        """The frames kept for the view followed, drawn so (spans: its still stretches: one frame stands for all of one)."""
        if not self.on:
            return []
        how, out = self._how(geometry), []
        for lo, hi, cover in self.stretches:
            have = self.index.get((cover, how)) if cover else None
            if have:
                got = [p for p in have if lo <= p < hi]
                out += got
                for a, b in spans:
                    if a < hi and b > lo and any(a <= p < b for p in got):
                        out += range(max(a, lo), min(b, hi))
        return out

    # reading ------------------------------------------------------------------------------
    def _path(self, found):
        return os.path.join(self.folder, "{}-{}-{}.frame".format(*found))

    @staticmethod
    def _read(path, geometry=None):
        try:
            with open(path, "rb") as fh:
                data = fh.read()
            os.utime(path)                           # (used now: cachelimit lets the longest unused go first)
        except OSError:
            return None                              # (let go for the limit, or by the user)
        img = unpack(data, geometry)
        if img is None:
            try:
                os.remove(path)                      # (damaged: one of this module's by its name)
            except OSError:
                pass                                 # (looked at again another time, and drawn all the same)
        return img

    def get(self, pos, geometry, span=None):
        """The picture kept for frame pos (is_lossy), or None."""
        found = self._find(pos, geometry, span)
        if found is None:
            return None
        path = self._path(found)
        job = self._reading.pop(path, None)
        img = job.result() if job is not None else self._read(path, geometry)
        if img is None:
            self._gone(found)
        return img

    def ahead(self, wanted, geometry):
        """Read the frames wanted [(frame, its still stretch or None)] on other threads: they are shown next."""
        paths = [self._path(f) for f in (self._find(p, geometry, s) for p, s in wanted) if f is not None]
        for path in [p for p in self._reading if p not in paths]:
            self._reading.pop(path).cancel()
        for path in paths:
            if path not in self._reading:
                if self._pool is None:
                    self._pool = concurrent.futures.ThreadPoolExecutor(2, thread_name_prefix="framestore")
                self._reading[path] = self._pool.submit(self._read, path, geometry)

    # writing ------------------------------------------------------------------------------
    def wants(self, pos, geometry, took, span=None):
        """Whether frame pos, drawn in took seconds, is to be written."""
        return bool(self.on and not self.stopped and took is not None and took >= SLOW_S and self._cover(pos)
                    and self._find(pos, geometry, span) is None)

    def put(self, pos, geometry, img, took, margin):
        """Write picture img of frame pos. Whether it is there now."""
        cover = self._cover(pos)
        if cover is None or self.stopped:
            return False
        if any(p in upright.unread or upright.stamp(p) != s for p, s in self.reads.get(cover, ())):
            return False                             # (a file that could not be read, or is another by now: what was drawn may not be its)
        data = pack(img, took, margin)
        if not self._room(len(data)):
            self.error = None if self.told_full else "full"
            self.stopped = self.told_full = True
            return False
        found = (cover, self._how(geometry), pos)
        path = self._path(found)
        try:
            os.makedirs(self.folder, exist_ok=True)
            with open(path + ".part", "wb") as fh:
                fh.write(data)
            os.replace(path + ".part", path)
        except OSError as exc:
            self.error, self.stopped = exc, True
            return False
        self._gone(found)
        self.index.setdefault(found[:2], {})[pos] = len(data)
        self.bytes += len(data)
        cachelimit.maybe_trim(os.path.dirname(self.folder))
        return True

    def _room(self, need):
        """Whether need bytes more fit in this project's share, the frames of other states of the project going for them."""
        limit = cachelimit.limit_bytes * SHARE
        if limit and self.bytes + need > limit:
            now = {s[2] for s in self.stretches}
            for key in [k for k in self.index if k[0] not in now]:      # (the first found were written first, or by an earlier run)
                for pos in list(self.index[key]):
                    self._remove((*key, pos))
                if self.bytes + need <= limit * 0.9:
                    break
            if self.bytes + need > limit:
                return False
        return cachelimit.make_room(os.path.dirname(self.folder), need, warn=False)

    def _gone(self, found):
        have = self.index.get(found[:2])
        if have and found[2] in have:
            self.bytes -= have.pop(found[2])
            if not have:
                del self.index[found[:2]]

    def _remove(self, found):
        """Delete one frame's file (its name is one of this module's: NAME)."""
        try:
            os.remove(self._path(found))
        except FileNotFoundError:
            pass
        except OSError as exc:                       # (it stays, and is counted when the folder is looked at again)
            self.error = exc
        self._gone(found)

    def forget(self, pos, geometry, span=None):
        found = self._find(pos, geometry, span)
        if found is not None:
            self._reading.pop(self._path(found), None)
            self._remove(found)

    def distrust(self):
        """A frame kept for the view followed was not what it shows: the others may be as wrong, at any size. They are deleted."""
        self._reading.clear()
        now = {s[2] for s in self.stretches}
        for key in [k for k in self.index if k[0] in now]:
            for p in list(self.index[key]):
                self._remove((*key, p))

    def clear(self):
        """Delete every frame kept for this project."""
        self._reading.clear()
        for key in list(self.index):
            for pos in list(self.index.get(key, ())):
                self._remove((*key, pos))
        self.stopped = self.told_full = False
