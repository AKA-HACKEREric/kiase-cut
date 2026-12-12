"""A level drawn as its layers' pictures laid on each other, each kept while its layer stays as it is.

render.Renderer.render draws a level whole: every layer again for a change to one (a level of 2000 shapes: a second), and
again for every step of a zoom. Layered.render gives the same picture from one picture per top-level layer (a track: a
shape, a text, a picture, a group with what is in it):

    a layer's picture   is drawn alone (the same renderer, the level holding only that track), only the part of the
                        canvas round its outline (canvasgeo's boxes, and some more: where its picture touches that
                        part's edge it is drawn again with more room - a glow, a shadow, a thick outline), cut down to
                        what is not empty, and kept under what it was drawn from (the track as it is, the scale, the
                        frame, the fonts, the filters' files, the rest of the view: the parameter rack, the size).
    the level's picture is those that reach into the part asked for, laid on each other from the bottom up. (The
                        canvas's size in px is taken to the nearest whole px for it: see render().)
    a change            to a few layers (one dragged, one given another colour): the last picture is mended where those
                        layers were and are, instead of being put together again.
    a budget            (seconds) ends the drawing of layers early: what is not drawn yet shows as its last picture at
                        another scale (a zoom), or not yet (a file just opened); `pending` says how many are left, and
                        the caller asks again.

Only for a level whose layers stay apart (canvas.separable: the normal blend, nothing working on what is under it, no
layer reading another, no camera) and where no track is soloed; render() gives None otherwise and the caller draws the
level whole. What it gives can differ from the whole drawing by a level of a colour where see-through layers overlap
(rounded once more for each layer), as canvas.StaticFrameSource's split while dragging did.

No widget here; it is in ui/ for canvas.separable.
"""
import hashlib
import io
import math
import pickle
import time

import numpy as np
from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QImage, QPainter

from .. import fonts, fx, project, render, sysmem
from ..canvasgeo import Box, GroupBox
from .canvas import separable

ROOM = 0.25              # a layer's picture is drawn this much of its outline's longer side round it, and
ROOM_PX = 8              # ... this many px more
GROW = 3.0               # the room is made this many times bigger while the picture touches its edge
TRIES = 3                # ... at most this often
UNIT_PX = 6_000_000      # a layer's picture bigger than this (a background zoomed in far) is only drawn where it is asked for
NEAR_PX = 256            # ... and this far round that
ENV = ("width", "height", "fps", "rack", "camera", "clear_under")     # what of a view, besides a track, its picture is drawn from
MEND = 400               # at most this many layers changed: the last picture is mended instead of put together again
LASTS = 4                # the levels (sets of layers) whose last picture is kept for mending
CACHE_BYTES = sysmem.scaled(512 << 20, 96 << 20)


def digest(*what):
    """Bytes that are the same for the same content (whichever dicts are one object), or None."""
    out = io.BytesIO()
    pickler = pickle.Pickler(out, pickle.HIGHEST_PROTOCOL)
    pickler.fast = True                                 # (no memo: equal dicts that are other objects pickle the same)
    try:
        pickler.dump(what)
    except (ValueError, RecursionError, pickle.PicklingError, TypeError):
        return None
    return hashlib.blake2b(out.getbuffer(), digest_size=16).digest()


def outline(view, track, t_us=0):
    """(left, top, right, bottom) round track's layers on the view's canvas (px of it), or None when there is none to
    measure (hidden, empty) - what document.boxes measures, for one track."""
    W, H = view["width"], view["height"]

    def walk(tracks, t, g=None):
        out = []
        for tr in tracks:
            if tr["kind"] == "audio" or tr.get("hidden"):
                continue
            ax, ay = project.anchored(g, tr, t) if g is not None else (0.0, 0.0)
            shift = (ax * W / 2, -ay * H / 2)
            for c in tr["clips"]:
                if c["type"] == "filter" or c.get("transform") is None:
                    continue
                ct = t - c["start_us"]
                if project.is_group(c):
                    out.append(GroupBox(c, W, H, ct, walk(c["tracks"], project.source_time(c, ct), c), shift))
                else:
                    out.append(Box(c, W, H, ct, shift))
        return out
    try:
        pts = [q for b in walk([track], t_us) for q in b.corners()]
    except Exception:                                   # (a layer that cannot be measured: drawn with the room it turns out to need)
        return None
    if not pts:
        return None
    xs, ys = [q.x() for q in pts], [q.y() for q in pts]
    if not all(map(math.isfinite, xs + ys)):
        return None
    return min(xs), min(ys), max(xs), max(ys)


class Unit:
    """A layer's picture: img (None: nothing of it shows) with its top left at (x, y) px of the canvas drawn width x
    height; part: the part of the canvas it was drawn for when it is too big to be kept whole (else None)."""
    __slots__ = ("img", "x", "y", "width", "height", "part", "used", "bytes", "of", "_rect")

    def __init__(self, img, x, y, width, height, part=None):
        self.img, self.x, self.y, self.width, self.height, self.part = img, x, y, width, height, part
        self.used = 0
        self.of = None                  # (the track's digest, the view's) it was drawn from
        self.bytes = img.sizeInBytes() if img is not None else 0
        self._rect = (x, y, x + img.width(), y + img.height()) if img is not None else None

    def rect(self):
        return self._rect


def _alpha(img):
    """The alpha of a premultiplied ARGB32 image as an array (a view: img must outlive it)."""
    w, h = img.width(), img.height()
    return np.ndarray((h, w), np.uint8, buffer=img.constBits(), offset=3, strides=(img.bytesPerLine(), 4))


class Digests:
    """digest(track) of each track object while a stamp stays - a value that changes whenever a track may have been changed
    in place: a track that is the same object is taken to be as it was. One can be shared (a canvas's Layered and its
    Preview's boxes: each looked 5000 layers through after every edit, 30 ms)."""

    def __init__(self):
        self.stamp = None
        self.seen = {}                  # id(track) -> (the track, its digest)

    def of(self, tr, stamp):
        if stamp != self.stamp or len(self.seen) > 40000:
            self.seen, self.stamp = {}, stamp
        got = self.seen.get(id(tr))
        if got is not None and got[0] is tr:
            return got[1]
        d = digest(tr)
        if d is not None:
            self.seen[id(tr)] = (tr, d)                 # (the track kept: its id is no other object's meanwhile)
        return d

    def clear(self):
        self.seen, self.stamp = {}, None


class Layered:
    def __init__(self, renderer=None, digests=None):
        self.renderer = renderer or render.Renderer()
        self.digests = digests or Digests()
        self.units = {}                 # key -> Unit
        self.by_track = {}              # track id -> its last Unit (shown at another scale until the new one is drawn)
        self.bytes = 0
        self.turn = 0
        self.pending = 0                # layers the last render() left undrawn (its budget ran out)
        self.drawn = 0                  # layers drawn so far (the tests, the bench)
        self.mended = 0                 # pictures mended instead of put together again
        self._last = {}                 # tuple of track ids -> what the last picture of them was put together from:
        #                                 (sig, [keys], img, {track id: its unit's rect}) - a few levels' (LASTS)
        self._outlines = {}             # (track digest, env) -> outline
        self._apart = {}                # track digest -> whether it can be drawn alone (canvas.separable)
        self._kept = (None, {})         # (what the last render() with a stamp asked for, {id(track): (the track, its key, its unit)})
        self.same = False               # the last render() gave the picture it gave before (nothing changed)

    def forget(self):
        self._kept = (None, {})
        self.units.clear()
        self.by_track.clear()
        self._outlines.clear()
        self._apart.clear()
        self.digests.clear()
        self.bytes = 0
        self._last = {}

    # -- one layer -----------------------------------------------------------------------------------
    def _draw(self, view, track, frame, width, height, box, want):
        """Track's Unit at the scale width x height (the canvas's size in px). box: its outline in px there (None: not
        known); want: the part asked for (x0, y0, x1, y1 px), for one too big to keep whole."""
        r = self.renderer
        alone = dict(view, tracks=[track])
        whole = want if box is None else None
        room = 0.0
        part = whole                                    # (not measured: only what is asked for, drawn again when that changes)
        for attempt in range(TRIES + 1):
            if whole is not None:
                x0, y0, x1, y1 = whole
            else:
                if attempt == 0:
                    room = ROOM * max(box[2] - box[0], box[3] - box[1]) + ROOM_PX
                x0, y0 = math.floor(box[0] - room), math.floor(box[1] - room)
                x1, y1 = math.ceil(box[2] + room), math.ceil(box[3] + room)
                if (x1 - x0) * (y1 - y0) > UNIT_PX:         # too big to keep whole: only round what is asked for
                    part = (max(x0, want[0] - NEAR_PX), max(y0, want[1] - NEAR_PX), min(x1, want[2] + NEAR_PX), min(y1, want[3] + NEAR_PX))
                    x0, y0, x1, y1 = part
            if x1 <= x0 or y1 <= y0:
                return Unit(None, 0, 0, width, height, part)
            img = r.render(alone, frame, width, height, alpha=True,
                           region=(x0 / width, y0 / height, x1 / width, y1 / height))
            a = _alpha(img)
            if not a.any():
                return Unit(None, 0, 0, width, height, part)
            edge = a[0].any() or a[-1].any() or a[:, 0].any() or a[:, -1].any()
            if not edge or part is not None or attempt == TRIES:
                break
            room *= GROW                                    # (it reaches past the room it was given: a glow, a shadow)
        rows, cols = np.flatnonzero(a.any(axis=1)), np.flatnonzero(a.any(axis=0))
        cx0, cy0, cx1, cy1 = int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1
        del a
        if (cx1 - cx0, cy1 - cy0) != (img.width(), img.height()):
            img = img.copy(cx0, cy0, cx1 - cx0, cy1 - cy0)
        return Unit(img, x0 + cx0, y0 + cy0, width, height, part)

    def _keep(self, key, unit):
        old = self.units.get(key)
        if old is not None:
            self.bytes -= old.bytes
        self.units[key] = unit
        self.bytes += unit.bytes
        if self.bytes > CACHE_BYTES:
            for k in sorted((k for k, u in self.units.items() if u.used < self.turn), key=lambda k: self.units[k].used):
                self.bytes -= self.units.pop(k).bytes
                if self.bytes <= CACHE_BYTES * 0.8:
                    break

    # -- the level -----------------------------------------------------------------------------------
    def render(self, view, frame, width, height, alpha=True, margin=0.0, region=None, budget=None, reuse=False, stamp=None):
        """As render.Renderer.render(view, frame, width, height, alpha=True, margin, region) - see the module notes - or
        None when the level cannot be drawn layer by layer. budget: seconds to spend drawing layers (None: all of them).
        reuse: a layer that has a picture of what it is now at another size is shown as that one, stretched, and not
        drawn for this size (a small picture of the level: a thumbnail, what lies under a part) - nothing is kept of it
        for mending. stamp: a value that changes whenever a track may have been changed in place; given, a track that
        is the same object as at the last render with that stamp is taken to be as it was (not looked through again:
        2000 layers took 13 ms a picture)."""
        if not alpha or any(t.get("solo") for t in view["tracks"]) or not separable(dict(view, tracks=[]), compounds=True):
            return None
        tracks = [t for t in view["tracks"] if t.get("kind") != "audio"]
        if len({t.get("id") for t in tracks}) != len(tracks) or any(t.get("id") is None for t in tracks):
            return None
        full_w, full_h, fx0, fy0, rect = render.frame_geometry(width, height, margin, region)
        # (a part is asked for at the screen's own size of the canvas, which is no whole number of px, from a corner that
        #  is on no whole px: the layers are drawn for the nearest whole size and laid from the nearest whole px - at most
        #  half a px out - so that a part and the whole picture at one zoom, and the parts of a pan, share their pictures)
        width, height = max(1, round(width)), max(1, round(height))
        tx, ty = round(fx0), round(fy0)             # (... and the canvas's corner to the nearest whole px of the picture)
        want = (-tx, -ty, full_w - tx, full_h - ty)             # the part asked for, px of the canvas drawn width x height
        r = self.renderer
        env = digest({k: view.get(k) for k in ENV}, frame, fonts.map_key(), fx.generation,
                     bool(r.sharp), bool(getattr(r, "square", False)))
        if env is None:
            return None
        self.turn += 1
        sx, sy = width / view["width"], height / view["height"]
        t_us = frame / view["fps"] * render.US
        started, drawn0 = time.perf_counter(), self.drawn       # (a budget: at least one layer is drawn all the same)
        placed = []                      # (Unit, scaled from another size or not) of the layers that show, bottom first
        keys, ids, rects = [], [], {}    # every layer's key (None: out of sight) and id; {id: its picture's rect, px of the canvas}
        self.pending = 0
        self.same = False
        # (with a stamp, a track that is the same object as at the last call asking for the same - a drag: all but the
        #  dragged layers' - gets the picture it got then, not looked at again: 5000 layers took 13 ms a mouse move)
        asked = (stamp, env, width, height, want) if stamp is not None and not reuse else None
        kept = self._kept[1] if asked is not None and self._kept[0] == asked and len(self._kept[1]) < 4 * len(tracks) + 1000 else {}
        self._kept = (asked, kept)                      # (kept is added to: a call for some of the layers - _finish's - keeps the rest)
        for tr in tracks:
            got = kept.get(id(tr))
            if got is not None and got[0] is tr and self.units.get(got[1]) is got[2]:
                unit = got[2]
                unit.used = self.turn
                self.by_track[tr["id"]] = unit
                ids.append(tr["id"])
                keys.append(got[1] if unit.part is None else (got[1], unit.part))
                if unit.img is not None:
                    placed.append((unit, False))
                    rects[tr["id"]] = unit.rect()
                continue
            d = self.digests.of(tr, stamp) if stamp is not None else digest(tr)
            if d is None:
                return None
            if d not in self._apart:
                if len(self._apart) > 50000:
                    self._apart.clear()
                self._apart[d] = separable(dict(view, tracks=[tr]), compounds=True)
            if not self._apart[d]:
                return None
            okey = (d, env)
            if okey not in self._outlines:
                if len(self._outlines) > 20000:
                    self._outlines.clear()
                self._outlines[okey] = outline(view, tr, t_us)
            o = self._outlines[okey]
            box = None if o is None else (o[0] * sx, o[1] * sy, o[2] * sx, o[3] * sy)
            key = (d, env, width, height)
            ids.append(tr["id"])
            unit = self.units.get(key)
            if unit is not None and unit.part is not None and not _inside(want, unit.part, box):
                unit = None                                     # (a part of a big one, and not the part asked for now)
            if unit is None and box is not None and not _near(box, want):
                keys.append(None)                               # (out of sight: not drawn, not looked at)
                continue
            if unit is None:
                old = self.by_track.get(tr["id"])
                same = reuse and old is not None and old.of == okey and old.part is None
                if same or (budget is not None and self.drawn > drawn0 and time.perf_counter() - started > budget):
                    self.pending += 0 if same else 1
                    keys.append(("old", id(old)))
                    if old is not None and old.img is not None:
                        kx, ky = width / old.width, height / old.height
                        placed.append((old, True))
                        rects[tr["id"]] = (math.floor(old.x * kx), math.floor(old.y * ky),
                                           math.ceil((old.x + old.img.width()) * kx), math.ceil((old.y + old.img.height()) * ky))
                    continue
                unit = self._draw(view, tr, frame, width, height, box, want)
                unit.of = okey
                self.drawn += 1
                self._keep(key, unit)
            unit.used = self.turn
            self.by_track[tr["id"]] = unit
            keys.append(key if unit.part is None else (key, unit.part))
            if unit.img is not None:
                placed.append((unit, False))
                rects[tr["id"]] = unit.rect()
            if asked is not None:
                kept[id(tr)] = (tr, key, unit)
        sig = (full_w, full_h, tx, ty, width, height, env)
        ids = tuple(ids)
        at = np.array([rects[i] for i in ids if i in rects], np.int64).reshape(-1, 4)       # (placed's rects, in its order)
        img = None if reuse else self._mend(sig, keys, ids, placed, at, rects, tx, ty)
        if img is None:
            img = QImage(full_w, full_h, QImage.Format_ARGB32_Premultiplied)
            img.fill(Qt.transparent)
            p = QPainter(img)
            self._lay(p, placed, at, tx, ty, width, height, QRect(0, 0, full_w, full_h))
            p.end()
        if reuse:
            out = img
        else:
            self._last.pop(ids, None)
            while len(self._last) >= LASTS:
                self._last.pop(next(iter(self._last)))
            self._last[ids] = (sig, keys, img, rects)
            out = img.copy()                                    # (the caller's own: the next mend works on ours)
        if region:
            out.setText("rect", repr(rect))
        return out

    @staticmethod
    def _lay(p, placed, at, tx, ty, width, height, clip):
        """Lay on each other the units that reach into clip (a QRect in the picture's px), from the bottom up."""
        x0, y0, x1, y1 = clip.left() - tx, clip.top() - ty, clip.right() + 1 - tx, clip.bottom() + 1 - ty
        if not len(at):
            return
        for i in np.flatnonzero((at[:, 0] < x1) & (at[:, 2] > x0) & (at[:, 1] < y1) & (at[:, 3] > y0)):
            u, old = placed[i]
            if old:                                             # (drawn for another size of the canvas: stretched to this one)
                kx, ky = width / u.width, height / u.height
                p.drawImage(QRectF(tx + u.x * kx, ty + u.y * ky, u.img.width() * kx, u.img.height() * ky), u.img)
            else:
                p.drawImage(QPoint(tx + u.x, ty + u.y), u.img)

    def _mend(self, sig, keys, ids, placed, at, rects, tx, ty):
        """The last picture of these layers with only what changed drawn again, or None when it has to be put together anew."""
        last = self._last.get(ids)
        if last is None or last[0] != sig:
            return None
        changed = [i for k0, k1, i in zip(last[1], keys, ids) if k0 != k1]
        if len(changed) > MEND:
            return None
        img = last[2]
        if not changed:
            self.same = not self.pending
            return img
        p = QPainter(img)
        for i in changed:
            for rc in (last[3].get(i), rects.get(i)):           # where the layer was, where it is
                if rc is None:
                    continue
                dirty = QRect(tx + rc[0], ty + rc[1], rc[2] - rc[0], rc[3] - rc[1]).intersected(img.rect())
                if dirty.isEmpty():
                    continue
                p.setClipRect(dirty)
                p.setCompositionMode(QPainter.CompositionMode_Source)
                p.fillRect(dirty, Qt.transparent)
                p.setCompositionMode(QPainter.CompositionMode_SourceOver)
                self._lay(p, placed, at, tx, ty, sig[4], sig[5], dirty)
        p.end()
        self.mended += 1
        return img


def _near(box, want):
    """Whether a layer whose outline is box may show in the part want (its room round it counted in)."""
    room = ROOM * max(box[2] - box[0], box[3] - box[1]) + ROOM_PX
    return box[0] - room < want[2] and box[2] + room > want[0] and box[1] - room < want[3] and box[3] + room > want[1]


def _inside(want, part, box):
    """Whether the part a big layer's picture was drawn for covers what is asked for of it now."""
    x0, y0, x1, y1 = want
    if box is not None:
        room = ROOM * max(box[2] - box[0], box[3] - box[1]) + ROOM_PX
        x0, y0 = max(x0, math.floor(box[0] - room)), max(y0, math.floor(box[1] - room))
        x1, y1 = min(x1, math.ceil(box[2] + room)), min(y1, math.ceil(box[3] + room))
    return x1 <= x0 or y1 <= y0 or (part[0] <= x0 and part[1] <= y0 and part[2] >= x1 and part[3] >= y1)
