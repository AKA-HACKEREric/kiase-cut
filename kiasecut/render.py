"""Live preview renderer: draws a frame straight from the project model with QPainter.

The export path (build.py -> MLT) is the reference; this one trades a little exactness
for speed so edits and drags show on the next frame without rebuilding anything. It
follows the same rules as build.py:
  * a clip covers frames round(start * fps) .. round(end * fps) - 1;
  * keyframe time is frame time minus the clip start;
  * position in half-canvas units (y up), clockwise rotation, uniform scale about the
    clip centre - or its pivot (中心點, project.centre_px); pictures are fitted into the canvas, texts are textlayout images;
  * masks live in material space (they move with the clip), drawn as clip paths;
  * a clip whose effects go to the background (project.backdrop_of) runs them on what is
    under it inside its box (past the box, its edge pixels repeated: edge_box, repeat_edges),
    shown inside its shape (a built-in asset's: where it is, not its colours' alpha nor
    its opacity, assets.cover), then draws itself on top unless its body is hidden;
  * a group (群組) is drawn like a compound the size of its level: its tracks go to a layer
    at group time (draw_content: with its matte on, the bottom track's clips cut the ones
    above), which goes through the group's transform, effects and mask;
  * compound clips render their tracks into a layer first, at time - start + source start;
    a static compound (靜態片段) always at time 0 (its first frame), drawn once and reused
    like a picture; a component's instance (元件, components.py) draws the component with
    its own parameter values put in, at clip time; with 效果穿透 (project.passes_through)
    the layer has what is under the clip beside it (self.outer, mapped into the layer), and
    the 套用至背景 and filter clips drawn straight on it run their effects on that with the
    layer over it (seen) - what they give is kept in the layer where they cover, so it shows
    over what was under the clip wherever the compound is drawn (a static one live then);
  * a compound mask (kind "compound") cuts with a compound's picture (view["compounds"]):
    its alpha or luma, at clip time + its t_off (a static one: its still); an image mask
    (kind "image") the same way with a picture file, a video mask (kind "video") with a video's
    frame at clip time + its t_off. view["matte_preview"] =
    {clip, opacity} (the editor, while the mask is edited) draws that picture over the clip.
QPainter on QImage is usable from any thread, so the player renders off the UI thread.
glrender.py draws the same frames on the GPU (and is used when it can be); this one is the
reference and the fallback.
"""
import bisect
import contextlib
import hashlib
import json
import math
import os
import pickle
import re
import sys
import threading

import numpy as np
from PIL.ImageQt import ImageQt
from PySide6.QtCore import QByteArray, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QImageIOHandler, QPainter, QPainterPath, QTransform
from PySide6.QtSvg import QSvgRenderer

from . import assets, camera, components, curves, dashes, fonts, fx, fxreach, ghosts, layoutrun, layoutslide, lfo, lights, livepicture, masks, nodegraph, project, propexpr, rack, slices, soundmeter, soundpictures, svgimage, sysmem, textlayout, textvars, transitions, tween, upright, vector, viz
from .i18n import tr

US = 1_000_000
LOST_PICTURE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "images", "image-not-found.png")
TEXT_FIELDS = textlayout.ANIM_FIELDS + tuple(textlayout.DECOR)
BIG = 1e5
IMAGE_FILES = 600
IMAGE_CACHE_BYTES = sysmem.scaled(1 << 30, 160 << 20)      # (pictures and their mip levels, decoded)
TEXT_CACHE_BYTES = sysmem.scaled(192 << 20, 48 << 20)
TEXT_PART_PAD = 4            # px of empty room kept round the drawn part of a text picture (text_part): the soft edge reads into it
SHARP_TEXT_PX = 16384           # (Renderer.sharp) the longest side of a text's picture
# clip blend modes (edit.BLEND_MODES) as the painter's composition modes
BLEND_OPS = {"normal": QPainter.CompositionMode_SourceOver, "multiply": QPainter.CompositionMode_Multiply,
             "screen": QPainter.CompositionMode_Screen, "overlay": QPainter.CompositionMode_Overlay,
             "darken": QPainter.CompositionMode_Darken, "lighten": QPainter.CompositionMode_Lighten,
             "color_dodge": QPainter.CompositionMode_ColorDodge, "color_burn": QPainter.CompositionMode_ColorBurn,
             "hard_light": QPainter.CompositionMode_HardLight, "soft_light": QPainter.CompositionMode_SoftLight,
             "difference": QPainter.CompositionMode_Difference, "exclusion": QPainter.CompositionMode_Exclusion,
             "add": QPainter.CompositionMode_Plus}


from .srgb import to_srgb  # noqa: E402,F401  (pictures in sRGB: srgb.py)


WHOLE_KEPT_PX = 4_000_000        # a picture of more px than this is not kept whole once a smaller level of it is made (Mips)


def level_for(sizes, w, h):
    """The number of the smallest of a picture's levels (Mips.sizes) at least w x h (0, the whole picture, when none is)."""
    return next((i for i in range(len(sizes) - 1, -1, -1) if sizes[i][0] >= w and sizes[i][1] >= h), 0)


class Mips:
    """A picture file's mip levels: its size halved n times (level n), while both sides are
    over 64 px. Each is decoded when it is first needed: a JPEG straight at that level's size
    (about twice as quick as the whole, which a small preview never needs), others halved from
    the whole picture. A file that cannot be read is one magenta pixel. path: the picture's name (upright.named)."""

    def __init__(self, path):
        self.path = path
        self.stamp = upright.stamp(upright.path_of(path))      # (upright.stamp of the file as it was read: glrender keeps textures by it)
        self.levels = {}            # n -> QImage (premultiplied)
        r = upright.reader(path)
        s = r.size()
        self.turned = upright.on_its_side(upright.reader_turn(r))
        self.partial = r.supportsOption(QImageIOHandler.ScaledSize)
        w, h = (s.height(), s.width()) if self.turned else (s.width(), s.height())
        self.sizes = [(w, h)] if s.isValid() else [(1, 1)]
        self.broken = not s.isValid()                # (it is the magenta pixel, or was once: Renderer.unread)
        while self.sizes[-1][0] > 64 and self.sizes[-1][1] > 64:
            self.sizes.append((max(1, self.sizes[-1][0] // 2), max(1, self.sizes[-1][1] // 2)))
        if not s.isValid():
            self.levels[0] = self._missing()
        self.bytes = sum(x.sizeInBytes() for x in self.levels.values())    # what its levels hold now
        self.tally = None           # [bytes]: the total of the cache that keeps it (Renderer.keep_image), which follows what it holds
        self.used = {}              # n -> the frame level n was last drawn at (Renderer.image: a level long undrawn goes first)

    @staticmethod
    def _missing():
        im = QImage(1, 1, QImage.Format_ARGB32_Premultiplied)
        im.fill(QColor(255, 0, 255))
        return im

    def level_for(self, w, h):
        return level_for(self.sizes, w, h)

    def at(self, w, h, now=0):
        """The smallest level at least w x h (the whole picture when none is); now: the frame it is drawn at."""
        n = self.level_for(w, h)
        im = self.levels.get(n)
        if im is None:
            im = self.levels[n] = self._make(n)
            self._count()
        self.used[n] = now
        return im

    def _count(self):
        held = sum(x.sizeInBytes() for x in self.levels.values())
        if self.tally is not None:
            self.tally[0] += held - self.bytes
        self.bytes = held

    def needs_file(self, w, h):
        """Whether the level for w x h is not made and cannot be made from one it has: the file is to be decoded again."""
        n = self.level_for(w, h)
        return n not in self.levels and not any(m < n for m in self.levels)

    def nearest(self, now=0):
        """The biggest level it has (shown in place of a bigger one that is being decoded: Renderer.image), or None."""
        if not self.levels:
            return None
        n = min(self.levels)
        self.used[n] = now
        return self.levels[n]

    def adopt(self, other):
        """Take the levels another Mips of the same file made and this one has not. Each is what this one would have
        made at that moment: only asked of one that needs_file, when both decode the file the same way."""
        for n, im in other.levels.items():
            if all(n < m for m in self.levels):        # (a smaller one it would have made from a level it has, not from the file)
                self.levels[n] = im
        self._count()

    def drop(self, n):
        """Forget level n (made again when it is asked for)."""
        if self.levels.pop(n, None) is not None:
            self.used.pop(n, None)
            self._count()

    def _make(self, n):
        bigger = [m for m in self.levels if m < n]
        had_whole = 0 in self.levels
        if not bigger:
            now = upright.stamp(upright.path_of(self.path))
            if now != self.stamp:                    # (another file by now: the levels made from the old one go)
                self.levels.clear()
                self.used.clear()
            self.stamp = now
        if not bigger and n and self.partial:
            r = upright.reader(self.path)
            w, h = self.sizes[n]
            r.setScaledSize(QSize(h, w) if self.turned else QSize(w, h))
            im = r.read()
            if not im.isNull():
                return to_srgb(im).convertToFormat(QImage.Format_ARGB32_Premultiplied)
        if not bigger:
            src = upright.load(self.path)
            if src.isNull():
                self.broken = True
                self.levels[0] = self._missing()
                return self.levels[0]
            upright.note_read(self.path, self.stamp)
            self.levels[0] = to_srgb(src).convertToFormat(QImage.Format_ARGB32_Premultiplied)
            bigger = [0]
        m = max(bigger)
        im = self.levels[m]
        for w, h in self.sizes[m + 1:n + 1]:
            im = im.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        if n and m == 0 and not had_whole and self.sizes[0][0] * self.sizes[0][1] > WHOLE_KEPT_PX:
            # (a big picture shown small: the whole of it - 50 MB of a 3555 x 3555 one - is not kept beside the level drawn.
            #  Eighteen of them filled the pictures' memory, and each was decoded again for every frame. Shown bigger
            #  later, it is decoded once more - and kept then: something shows it that big)
            del self.levels[0]
        return im


AHEAD_US = 1_000_000             # a picture is decoded this long before its clip starts (Ahead): whole seconds
NEAR_LONG_US = 600_000_000        # a clip longer than this is not entered second by second (tracks_near)
AHEAD_FAR_US = 3_000_000         # ... and this long before, when many begin at the same moment (whole seconds)
AHEAD_MANY = 6                   # that many pictures beginning within AHEAD_TOGETHER frames of each other: a part of the project that
AHEAD_TOGETHER = 6               # opens with eighteen 3555 px pictures stood still for a second, a second ahead being too late for them
#                                  (all pictures that far ahead: a stretch showing a new 4K picture eight times a second played a quarter slower)
AHEAD_DEPTH = 6                  # groups inside groups about to begin that are looked into
AHEAD_BYTES = sysmem.scaled(384 << 20, 48 << 20)     # the most decoded pictures waiting for their frame
AHEAD_WORKERS = 2                # (three, and two seconds ahead: a part that begins with twenty pictures had them sooner, and a stretch
#                                  showing a new 4K picture eight times a second played a quarter slower - they take the processor from the drawing)
AHEAD_LEFT_FRAMES = 4            # a picture nothing has wanted for this many frames is dropped (the playhead went elsewhere)
AHEAD_KEPT_FRAMES = 30           # ... and one whose clip has been showing this long without drawing it
STAND_IN = os.environ.get("KIASECUT_STANDIN", "1") != "0"     # (Renderer.image; 0: a played frame waits for its pictures' levels too)
TINT_SQUEEZED = 4                # (Renderer.tint_picture) a side of a shape's picture this many times what shows of it is drawn smaller
IMAGES_MOST = sysmem.scaled(2 << 30, 512 << 20)       # (Renderer.let_go) pictures past this are not kept, even for the frame that draws them
IMAGES_OVER = 1.5                # the pictures the frame before drew are kept until the cache is this many times its budget


def behind():
    """This thread gives way to the others (the one that draws): three of them decoding took the fast cores of a laptop
    whose processor has two, and the frames drawn meanwhile took 0.13 s each instead of 0.02."""
    try:
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.kernel32.SetThreadPriority(ctypes.windll.kernel32.GetCurrentThread(), -1)     # (THREAD_PRIORITY_BELOW_NORMAL)
        else:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)       # (Linux, Android: a thread has a niceness of its own)
    except Exception:
        pass


class Ahead:
    """Picture files decoded before the frame that shows them, on threads of their own (Qt lets the others run while it
    decodes): a picture sequence is a new PNG every frame - 15 ms of a 16 ms frame at 1080p - and a clip that begins
    brought its picture's whole decoding (0.3 s for a 4096 px one) into the frame it begins on.

    The renderer says what it will want (want: a file and the size it will be asked for at), and takes a file's Mips when
    it comes to draw it (take). What is taken is what the renderer would have made itself at that moment - Mips(path)
    asked once for that size - so the frame is the same picture; a file decoded for another level than is asked for in
    the end is not used."""

    def __init__(self):
        self.cv = threading.Condition()
        self.jobs = {}              # path (the picture's name: upright.named) -> [state ("wait", "work", "done"), w, h, the frame it is due at, the frame it was last wanted at, Mips, its level, its bytes, drawn from a smaller level meanwhile, further off than AHEAD_US, its file's bytes]
        self.skip = set()           # files decoded for a clip that showed and never drew them: not decoded ahead again
        self.bytes = 0              # of the pictures done and not taken
        self.frame = 0
        self.threads = []
        self.closed = False

    def tick(self):
        """A new frame is drawn: what was decoded and not wanted for a long while goes."""
        with self.cv:
            self.frame += 1
            if not self.jobs:
                return
            for path, j in list(self.jobs.items()):
                left = self.frame - j[4] > AHEAD_LEFT_FRAMES                           # (the playhead went elsewhere)
                unused = j[0] == "done" and self.frame - j[3] > AHEAD_KEPT_FRAMES      # (its clip shows, and does not draw it)
                if j[0] == "work" or not (left or unused):
                    continue
                del self.jobs[path]
                if j[0] == "done":
                    self.bytes -= j[7]
                if unused and not left:
                    if len(self.skip) > 4096:
                        self.skip.clear()
                    self.skip.add(path)
            self.cv.notify_all()             # (room again)

    def want(self, path, w, h, frames, sure=False, far=False):
        """path will be asked for at w x h in `frames` frames (0: now; sure: it is being drawn now, from a smaller level;
        far: further off than pictures are decoded ahead - only begun when many are due together)."""
        with self.cv:
            j = self.jobs.get(path)
            if j is not None:
                j[4] = self.frame
                if j[0] == "wait" and sure and j[8]:
                    j[1], j[2] = max(j[1], w), max(j[2], h)       # (drawn at two sizes: the bigger one's level makes the other's)
                elif j[0] == "wait":
                    j[1], j[2], j[3], j[9] = w, h, self.frame + frames, far
                return
            if (path in self.skip and not sure) or self.closed:
                return
            try:
                heavy = os.path.getsize(upright.path_of(path))          # (the bigger the file, the longer it takes to decode)
            except OSError:
                heavy = 0
            self.jobs[path] = ["wait", w, h, self.frame + frames, self.frame, None, 0, 0, sure, far, heavy]
            if len(self.threads) < AHEAD_WORKERS:
                th = threading.Thread(target=self._work, name="pictures-ahead", daemon=True)
                self.threads.append(th)
                th.start()
            self.cv.notify()

    def take(self, path, w, h, wait=True, any_level=False):
        """The Mips of path decoded ahead for w x h, or None (not asked for, not begun, or made for another level: the caller
        decodes it). One being decoded now is waited for - or, with wait off, left to go on (None), and one made for
        another level is given all the same (the caller takes what it can of it: Mips.adopt); so it is with any_level."""
        with self.cv:
            j = self.jobs.get(path)
            if j is None:
                return None
            if not wait and j[0] != "done":
                return None
            while j[0] == "work":
                self.cv.wait()
            if self.jobs.get(path) is j:           # (not closed meanwhile)
                del self.jobs[path]
            if j[0] != "done":
                return None
            self.bytes -= j[7]
            self.cv.notify_all()
            mips = j[5]
            return mips if mips is not None and (not wait or any_level or j[6] == mips.level_for(w, h)) else None

    def _work(self):
        behind()
        while True:
            with self.cv:
                while True:
                    if self.closed:
                        return
                    # a picture about to begin first (it has nothing to be drawn from meanwhile); of those due together the
                    # biggest files first: a part that opens with 124 pictures is more than may wait decoded, and the ones
                    # left for the frame that draws them had better be the small ones (5 ms each, not 200)
                    waiting = [(j[8], round(j[3]), -j[10], k) for k, j in self.jobs.items() if j[0] == "wait" and not j[9]]
                    if not waiting:                      # (nothing due soon: those further off that begin many at a time)
                        dues = sorted(j[3] for j in self.jobs.values() if j[9] or j[0] != "wait")
                        waiting = [(False, round(j[3]), -j[10], k) for k, j in self.jobs.items() if j[0] == "wait" and j[9]
                                   and bisect.bisect_right(dues, j[3] + AHEAD_TOGETHER) - bisect.bisect_left(dues, j[3] - AHEAD_TOGETHER) >= AHEAD_MANY]
                    if waiting and self.bytes < AHEAD_BYTES:
                        break
                    self.cv.wait()
                path = min(waiting)[3]
                j = self.jobs[path]
                j[0] = "work"
                w, h = j[1], j[2]
            mips = n = None
            size = 0
            try:
                mips = Mips(path)
                n = mips.level_for(w, h)
                mips.at(w, h)
                size = sum(x.sizeInBytes() for x in mips.levels.values())
            except Exception:                      # (the renderer reads it itself, and says what is wrong with it)
                mips = None
            with self.cv:
                j[0], j[5], j[6], j[7] = "done", mips, n, size
                self.bytes += size
                self.cv.notify_all()

    def close(self):
        with self.cv:
            self.closed = True
            self.jobs.clear()
            self.bytes = 0
            self.cv.notify_all()


def coverage_picture(fill, line):
    """Two pictures of the same size drawn white on nothing (ARGB32 premultiplied; either may be None) as one RGBA8888
    picture: red is the first's alpha, green the second's, blue the two multiplied (rounded) and alpha 255. The product is
    kept apart: the outline hides the fill by that much, and a product of two values the card has already blended between
    pixels is not the blend of the products - a seam between two tiles came out dark.
    Worked out a few rows at a time, in whole px (a stretched shape is an 8192 x 8192 picture: a channel at a time
    over all of it was 0.5 s of the frame it first showed in)."""
    first = fill if fill is not None else line
    w, h = first.width(), first.height()
    im = QImage(w, h, QImage.Format_RGBA8888)
    out = np.frombuffer(im.bits(), np.uint32).reshape(h, im.bytesPerLine() // 4)[:, :w]
    px = [np.frombuffer(x.constBits(), np.uint32).reshape(h, x.bytesPerLine() // 4)[:, :w] if x is not None else None for x in (fill, line)]
    step = max(1, 262144 // w)
    a, b, both = (np.empty((step, w), np.uint32) for _ in range(3))
    for y in range(0, h, step):
        n = min(step, h - y)
        ta, tb, tp = a[:n], b[:n], both[:n]
        for t, x in ((ta, px[0]), (tb, px[1])):
            if x is None:
                t.fill(0)
            else:
                np.right_shift(x[y:y + n], 24, out=t)           # (drawn white: every channel is the coverage)
        if ta.any() and tb.any():
            np.multiply(ta, tb, out=tp)
            tp += 128                                            # (x / 255 rounded, for x up to 255 x 255)
            tp += tp >> 8
            tp >>= 8
            tp <<= 16
            ta |= tp
        tb <<= 8
        ta |= tb
        ta |= 0xFF000000
        out[y:y + n] = ta
    del out
    return im


MAX_VECTOR_PX = 4096                  # longest side of the picture a vector node is drawn into
LIVE_LAYER_PX = 32_000_000            # the most px of the layer a compound / group with effects of its own is drawn into whole


def whole_or_near(vis, whole, step):
    """The part of a compound's / group's picture to draw for its own effects: all of it (whole), which is what the content
    inside it is laid out in - its own clips' effects end at the layer's edge, not at the screen's; but a layer past
    LIVE_LAYER_PX (zoomed in far - KiaseDesign at 1600 %: a 20480 x 13440 layer and its copies, 5 GB - or scaled up many
    times) is only what shows (vis) and half as much again on every side, which the effects inside reach into. Its edges are
    on whole px of the layer whole would be (step: one px of it): what shows of it is the same picture, cut out."""
    if whole.width() / step * (whole.height() / step) <= LIVE_LAYER_PX:
        return whole
    near = vis.adjusted(-vis.width() / 2, -vis.height() / 2, vis.width() / 2, vis.height() / 2).intersected(whole)
    x0 = whole.left() + math.floor((near.left() - whole.left()) / step + 1e-6) * step
    y0 = whole.top() + math.floor((near.top() - whole.top()) / step + 1e-6) * step
    x1 = min(whole.right(), whole.left() + math.ceil((near.right() - whole.left()) / step - 1e-6) * step)
    y1 = min(whole.bottom(), whole.top() + math.ceil((near.bottom() - whole.top()) / step - 1e-6) * step)
    return QRectF(x0, y0, x1 - x0, y1 - y0)


def frame_in(frame, w, h, reach, vis, s):
    """Renderer.frame of the layer a live group or compound is drawn in: where that layer would be if its level were drawn without
    anything round the canvas. frame: the level's own (or None), w x h px its picture; reach(rect): the part of the group drawn
    when rect of that picture shows; vis: the part that is; s: the layer's px per unit of them."""
    if frame is None or frame[0] != (w, h):
        return None
    own = reach(frame[1])
    if own.isEmpty():
        return None
    return (max(1, math.ceil(vis.width() * s)), max(1, math.ceil(vis.height() * s))), \
        QRectF((own.left() - vis.left()) * s, (own.top() - vis.top()) * s, own.width() * s, own.height() * s)


ROOM = 4                              # a picture with room round it (room_round) has at most this many times the px of the whole canvas,
ROOM_SIDE = 8192                      # ... no longer than this (textures of a tablet), nor more px than this in all
ROOM_PX = sysmem.scaled(36_000_000, 12_000_000)
ROOM_STEPS = 24                       # each side's room is a whole number of these parts of the picture's height: a clip that turns or grows
#                                       keeps the size of its layers for some frames


def canvas_in(frame, w, h):
    """Where the canvas is in a w x h px picture (frame: Renderer.frame)."""
    return frame[1] if frame is not None and frame[0] == (w, h) else QRectF(0, 0, w, h)


def has_whole_frame(c, t):
    """Whether clip c is, at its time t, one picture that fills its frame, corner to corner (what the picture itself has in it is not looked at)."""
    return c["type"] in ("image", "video") and not c.get("place") and not c.get("asset") and not c.get("viz") \
        and project.corner_radii(c, t, (1.0, 1.0), 1080) is None


def room_round(c, effects, t, wt, disp, w, h, unit, frame=None):
    """How many px (left, top, right, bottom) more than the w x h px picture of clip c its effects need to be given, or None: one
    that moves the picture (fxreach) brings in what lies off it, and got the picture's last px there instead - bars drawn out of a
    ring that was turned and flipped -, or nothing. effects: the clip's, at its time t; wt: from its space (centre origin) to the
    picture (unit of its px to one of the canvas); disp: its size there. None too when an effect cannot tell the frame from the
    picture (framed()). frame: Renderer.frame (the picture is a part of the canvas, or more). Where it would be too much (ROOM...)
    it is as much as there is room for."""
    on = [e for e in effects if project.effect_on(e, t) and e.get("filter") not in project.PLACE_FILTERS and fx.mix_at(e, t) > 0]
    moving = [e for e in on if fxreach.moves(e)]
    if not moving or not all(fxreach.minds_frame(e) for e in on):
        return None
    inv, ok = wt.inverted()
    if not ok or not wt.isAffine():
        return None
    # 晃動 goes on past the picture's edge with its last px, which hides the edge as it shakes. It is given more only where that is
    # the clip's own picture up to the last corner: what is empty would be shaken into view
    held = any(e.get("filter") == fxreach.SHAKE for e in moving)
    if held and (len(moving) > 1 or not has_whole_frame(c, t)):
        held, moving = False, [e for e in moving if fxreach.flips(e)]
        if not moving:
            return None
    box = None if c["type"] == "group" else QRectF(-disp[0] / 2, -disp[1] / 2, disp[0], disp[1])      # (a group's clips may lie outside)
    canvas = canvas_in(frame, w, h)
    dev = QRectF(0, 0, w, h)
    for e in reversed(moving):                               # (the last one is given what those before it made, which can be anywhere)
        dev = fxreach.reads(e, t, dev, wt, inv, disp, (canvas.width(), canvas.height()), unit, box if e is moving[0] else None)
    step = max(1, round(min(h, canvas.height()) / ROOM_STEPS))
    wanted = (-dev.left(), -dev.top(), dev.right() - w, dev.bottom() - h)
    if not all(math.isfinite(v) for v in wanted):
        return None
    most = min(ROOM * max(canvas.width() * canvas.height(), w * h), ROOM_PX)

    def part(share, step):
        """That much of the room wanted, in whole steps: the clip and its room are at most ROOM_SIDE px long."""
        got = [max(0, math.ceil((v * share - 0.01) / step)) * step for v in wanted]
        for a, b, long in ((0, 2, w), (1, 3, h)):            # (across and down each by itself: a wide clip keeps what is over and under it)
            over = long + got[a] + got[b] - ROOM_SIDE
            if over > 0 and got[a] + got[b]:
                free, both = max(0, ROOM_SIDE - long), got[a] + got[b]
                got[a], got[b] = (free * v // both // step * step for v in (got[a], got[b]))
        return got

    def fits(room):
        W, H = w + room[0] + room[2], h + room[1] + room[3]
        if W * H > most:
            return False
        if not held:
            return True
        near = box.adjusted(-0.01, -0.01, 0.01, 0.01)
        return all(near.contains(inv.map(QPointF(x, y))) for x in (-room[0], w + room[2]) for y in (-room[1], h + room[3]))
    for k in range(32, 0, -1):
        for whole in (step, 1):                              # (to the px where a whole step is too much)
            room = part(k / 32, whole)
            if fits(room):
                return tuple(room) if any(room) else None
    return None


def framed_in(frame, w, h, room):
    """Renderer.frame of a w x h px picture given room round it (room_round): where its frame - frame, or all of it - is then."""
    at = canvas_in(frame, w, h)
    return (w + room[0] + room[2], h + room[1] + room[3]), at.translated(room[0], room[1])


def pivot_choice(name):
    """A path node's 繞著 / 以此為中心 menu (nodegraph.ROTATE_ABOUT) as vector.pivot's about: True (the frame), "anchor" or False."""
    return {nodegraph.ROTATE_ABOUT[1]: True, nodegraph.ROTATE_ABOUT[2]: "anchor"}.get(name, False)


def raster_side(w, h):
    """The long side a vector picture (a shape, an SVG) is drawn at for about w x h px: the next step at or above it, steps
    of the square root of 2 from 64 (a power of two each time was up to twice too big each way, four times the memory:
    a shape 4200 px across was made 8192)."""
    return math.ceil(2 ** (max(12, math.ceil(2 * math.log2(max(w, h, 1)) - 1e-9)) / 2))


def kept_side(side, long, pad=0.0):
    """What a vector picture drawn at raster_side `side` is kept under: side itself, or one name for every side at which
    the picture would be longer than svgimage.MAX_PX (long: the longer of the drawing's own sides, pad: what is added to
    it) - it is drawn MAX_PX long then, the same picture whatever was asked for. A line stretched 26 000 to 200 000 px
    wide as it grew was kept as a new 8192 x 8192 picture (268 MB) at every step, six of them drawn again for each frame."""
    return "most" if (long + pad) * side / max(long, 1) >= svgimage.MAX_PX else side


def frame_geometry(width, height, margin=0.0, region=None):
    """(w, h of the frame in px, where the canvas's top left is in it, rect): a canvas drawn width x height with margin (a
    fraction of it more on every side) or only the part region (left, top, right, bottom: fractions of the canvas); rect is the
    frame's own corners as fractions of the canvas."""
    if region:
        x0, y0, x1, y1 = region
        return (max(1, round((x1 - x0) * width)), max(1, round((y1 - y0) * height)), -x0 * width, -y0 * height, tuple(region))
    mx, my = round(width * margin), round(height * margin)
    return width + 2 * mx, height + 2 * my, mx, my, (-margin, -margin, 1 + margin, 1 + margin)


class Renderer:
    def __init__(self, video_frame=None, cache_limit=600):
        """video_frame(path, source_us, w, h) -> QImage or None, for video clips."""
        self.video_frame = video_frame
        self.tween = tween.Frames(lambda *a: self.video_frame(*a) if self.video_frame else None)   # 補格, backwards play
        self.video_shown = None     # (path, source_us) is told of every video clip drawn, also where no picture is read for it (an export's readers: showing)
        self.images = {}            # path -> Mips; (path or asset, size) -> QImage
        self.file_sizes = {}        # path -> (Mips.sizes, Mips.stamp) of the picture files read (they stay when the picture itself is let go)
        self.images_bytes = [0]     # what they hold (keep_image)
        self.ahead = None           # Ahead: pictures being decoded before their frame (look_ahead), made when first needed
        self.images_now = set()     # the keys of images used while this frame is drawn (begin): those are not dropped
        self.images_before = set()  # ... and of the frame before: dropped last (keep_image)
        self.images_frame = 0       # frames begun: when a picture's level was last drawn (Mips.used)
        self.images_stale = None    # (frame, [levels not drawn lately, oldest last]): keep_image's, worked out once a frame
        self.hurry = False          # the frame is one of a playing preview (the player says): a picture whose level has to be
        #                             decoded from its file is drawn from the level it has meanwhile (image)
        self.stood_in = False       # ... and this frame drew one so: it is not that frame's picture exactly (not kept as it)
        self.trust = False          # the view being drawn is a copy whose clips are never written into (view["shared_copy"]): begin
        self._frames_of = {}        # id(a track's clips) -> (the list, fps, the frame each starts at, the frame each ends at): frame_clips
        self._shown = {}            # (id(a level's tracks), time, fps) -> (the tracks, level_shown's answer), for the frame being drawn
        self._tints = {}            # id(an asset's parameters) -> (them, tint_of's (parameters at 0, them migrated) or None); id(parameters at 0) -> (them, (its fill's SVG, its outline's))
        self._tint_colours = {}     # #rrggbb[aa] -> tint_colour's answer
        self._asset_at = {}         # id(an asset's parameters) -> (them, what they are at every time or None); id(that) -> (it, (its SVG, its fade), ("svg", editing))
        self.layouts = layoutslide.Kept()       # what the 自動排版 of the groups drawn lately are at each frame (layoutrun.drawing)
        self.texts = {}             # (spec json, scale, ..., part) -> (QImage, the whole picture's size, where the QImage lies in it)
        self.text_bytes = 0         # what they hold: an animated text makes a new picture every frame
        self.texts_now = set()      # the keys of the texts the frame being drawn has used (begin): kept past TEXT_CACHE_BYTES
        self.frames = {}            # (spec json, canvas height) -> a 文字框's (w, h)
        self.stills = {}            # (static compound content, scale) -> QImage
        self.cache_limit = cache_limit
        self.errors = []            # clips that could not be drawn, reported by the player
        self._fx = None             # filter engine (an OpenGL context of the thread that renders)
        self._fx_error = None
        self.compounds = {}         # the view's compounds (what compound masks cut with)
        self._quiet = {}            # 時間降噪: clip id -> the pictures of it drawn at the frames round the last one (quiet_layers)
        self.matte_preview = None   # {clip, opacity}: show that clip's mask compound over it
        self.editing = False
        self.selected = set()
        self.missing = frozenset()  # media files that are not there (view["missing"])
        self.unread = set()         # picture files that could not be read when they were to be drawn (an export empties it at every frame)
        self.cutting = 0            # inside the clips that cut others (a group's 遮罩)
        self._lost = {}             # (w, h) -> the picture that stands for a missing one
        self.thumbs = {}            # {effect id: nodegraph.thumb_tap store} of the node effects the editor shows thumbnails of
        self.want_thumbs = set()
        self.thumb_memo = {}        # {effect id: {(node id, output): (signature, thumbnail)}}: pictures of nodes that did not change are not read back again
        self.level = frozenset()    # ids of the tracks a 參考 track shows on (project.level_tracks)
        self._matting = set()       # compounds being drawn as a mask now (one cannot cut itself)
        self._facts_of, self._facts = None, {}
        self._matte_ok = frozenset()  # ids of the 只當遮罩 clips drawn now: those of the track a 軌道 mask is reading
        self.sharp = False          # a canvas zoomed in far, drawn by part (KiaseDesign): shapes and SVG pictures drawn from their
        #                             vectors at the target's own px, only where they land on it (draw_cropped), never through a
        #                             raster of the whole of them (capped at svgimage.MAX_PX: blurred); pictures past their own
        #                             size shown with square pixels; static compounds drawn live (not capped at STILL_MAX_PX)
        self._svgs = {}             # (assets.svg text or a file's path) -> QSvgRenderer, for sharp
        self.svg_log = None         # a list: every SvgDraw adds what it drew and how (layerpictures.Layered learns from it
        #                             which layers are one vector drawing, drawn again at another size without all this)
        self.square = False         # pictures shown larger than their own size: their pixels as squares (a design app's canvas)
        self.frame = None           # ((w, h) of a picture being drawn on, QRectF where on it the frame is that effects go by: framed),
        #                             when more or less than the canvas is drawn (margin, region); None: all of it
        self.outer = None           # (painter / layer, what is under it) of a 效果穿透 compound's layer
        self.clip_dur = None        # microseconds the outermost compound clip being drawn lasts (components.content)
        self.names = {}             # the names expressions read besides their own (the parameter rack)
        self.cache_dir = None       # the project's cache: where the sound a visualizer looks at is decoded to
        self._probe = None
        self.pics = {}              # (id of an effect, path node, socket) -> (QImage, whether it is the same while its signature is): PicturesTaken
        self.taking = None          # the PicturesTaken of the node effect being worked out
        self.pics_kept = {}         # (effect's id, node, socket) -> (signature, QImage) of those, from one frame to the next
        self.margins = {}           # fxreach.margins_left, while the effects of a clip given room round its picture run
        self.draft = False          # a layer is being dragged: 套用至背景 with a big reach worked out smaller (draft_factor)
        self.backdrops = {}         # clip id -> (what its 套用至背景 was run with, the picture under it, what came out): the same
                                    # picture under it again (a layer dragged elsewhere) is not run through its effects again

    # -- assets -----------------------------------------------------------------------------------
    def video_image(self, path, us, w, h):
        """video_frame's picture as a QImage, or None (the preview's readers send the GL renderer pictures as they were decoded,
        videoreader.YuvImage: what is painted here gets the QImage of one)."""
        pic = self.video_frame(path, us, w, h) if self.video_frame else None
        return pic.toImage() if hasattr(pic, "toImage") else pic

    def clip_video(self, c, path, t, w, h):
        """The picture video clip c shows of `path` at clip time t, at least w x h: with its 補格 and played backwards
        (tween.py); the picture video_frame gives (QImage or YuvImage), or None."""
        if self.video_frame is None:
            return None
        us = project.source_time(c, t)
        if self.video_shown is not None:
            self.video_shown(path, us)
        return self.tween.video(c, path, us, t, w, h)

    def asset_at(self, p, t):
        """assets.at(p, t). In a view whose clips are never written into (shared_copy: the preview's copy of the project) the
        parameters of an asset that has no keyframes are worked out once, not for every frame: a pen path's every point
        was checked again and its SVG written again for each of a hundred shapes in a frame - a quarter of the frame's
        time. The dict given back must be read only."""
        if not self.trust:
            return assets.at(p, t)
        got = self._asset_at.get(id(p))
        if got is None or got[0] is not p:
            if len(self._asset_at) > 60000:
                self._asset_at.clear()
            still = not any(curves.is_animated(v) for v in p.values())
            got = self._asset_at[id(p)] = (p, assets.at(p, 0) if still else None, None)
            if still:                                    # (asset() finds its SVG's text by the dict it is given)
                self._asset_at[id(got[1])] = (got[1], None, ("svg", None))
        return got[1] if got[1] is not None else assets.at(p, t)

    def asset(self, p, w, h, flat=False):
        """A built-in asset with parameters p (assets.at) drawn for about w x h px: at the next
        step at or above it (raster_side), so it stays sharp (as SVG files are). flat: the caller draws the picture
        stretched over the asset's frame as a texture (glrender.py), so a 純色 with no outline - one colour from edge to
        edge - is given at the smallest step: a full-screen one whose colour has keyframes was drawn at 2048 x 1152,
        sent to the card and given mip levels again for every frame (5 - 10 ms), to show one colour."""
        side = raster_side(w, h)
        if flat and p.get("family") == "solid" and not assets.overflow(p):
            side = raster_side(1, 1)
        kept = self._asset_at.get(id(p))                 # (parameters asset_at keeps: their SVG is written once, not for every frame)
        if kept is not None and kept[0] is p and kept[2] == ("svg", self.editing):
            text, fade = kept[1]
        else:
            text, fade = assets.svg(p, self.editing), round(assets.fade_distance(p), 3)
            if kept is not None and kept[0] is p and kept[2] is not None:
                self._asset_at[id(p)] = (p, (text, fade), ("svg", self.editing))
        key = ("asset", text, kept_side(side, max(p["w"], p["h"]), 2 * assets.overflow(p)), fade)     # (邊緣淡出 is not in the SVG's text)
        im = self.images.get(key)
        if im is None:
            k = side / max(p["w"], p["h"], 1)
            pad = 2 * assets.overflow(p)                 # (an outline reaching out of its frame)
            size = ((p["w"] + pad) * k, (p["h"] + pad) * k)
            reach = assets.fade_distance(p) * k * min(1.0, svgimage.MAX_PX / max(size[0], size[1], 1))   # (in the px of the picture
                                                                           # drawn, which is no larger than MAX_PX: past it the fade was 2 - 4 times too wide)
            if reach >= 0.5 and p.get("family") not in ("empty", "solid", "gradient"):    # 邊緣淡出: the fill, faded by the distance from the edge, then the outline over it
                im = svgimage.faded(svgimage.raster_text(assets.svg(p, part="fill"), *size),
                                    svgimage.raster_text(assets.svg(p, part="mask"), *size), reach)
                if assets.stroked(p):
                    painter = QPainter(im)
                    painter.drawImage(0, 0, svgimage.raster_text(assets.svg(p, part="stroke"), *size))
                    painter.end()
            else:
                im = svgimage.raster_text(text, *size)
            self.keep_image(key, im)
        return im

    def svg_renderer(self, what):
        """A QSvgRenderer of SVG text (assets.svg) or of an SVG file's path (None when it cannot be read), kept."""
        r = self._svgs.get(what)
        if r is None and what not in self._svgs:
            if what.lstrip().startswith("<"):
                r = QSvgRenderer(QByteArray(what.encode("utf-8")))
            else:
                try:
                    r = svgimage._renderer(what)
                    r.setAspectRatioMode(Qt.IgnoreAspectRatio)        # (filling the rect it goes into, as its picture would)
                except ValueError:
                    r = None
            if len(self._svgs) >= 256:
                self._svgs.pop(next(iter(self._svgs)))
            self._svgs[what] = r
        return r

    @staticmethod
    def draw_cropped(q, rect, paint, smooth=True):
        """paint(painter, rect), a picture made for rect in q's present space, put on q as a picture drawn into rect would be
        (one layer: q's opacity, blend and clip work on it whole), but made only where it lands on q's target, at the
        target's own px (sharp: a shape zoomed in 25x is not a raster 25x its size)."""
        dev = q.device()
        wt = q.worldTransform()
        area = wt.mapRect(rect).intersected(QRectF(0, 0, dev.width(), dev.height()))
        if area.isEmpty():
            return
        x0, y0 = math.floor(area.left()), math.floor(area.top())
        w, h = math.ceil(area.right()) - x0, math.ceil(area.bottom()) - y0
        if w <= 0 or h <= 0:
            return
        layer = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
        layer.fill(Qt.transparent)
        lp = QPainter(layer)
        try:                                     # (an error with a painter still on its picture: Qt crashes when the picture goes)
            lp.setRenderHint(QPainter.Antialiasing)
            lp.setRenderHint(QPainter.SmoothPixmapTransform, smooth)
            lp.setTransform(wt * QTransform.fromTranslate(-x0, -y0))
            paint(lp, rect)
        finally:
            lp.end()
        q.save()
        q.resetTransform()
        q.drawImage(x0, y0, layer)
        q.restore()

    canvas_h = 1080

    def text_source(self, e, nid, src, t, disp, unit, fps):
        """(picture, the source to place it by) of a node effect's text node: the words drawn as a text clip's are, at
        `unit` render px per canvas px, as big as they come out (the source's w / h are what they take up)."""
        node = e["graph"]["nodes"][nid]
        vals = self.values(e, nodegraph.flatten(e["graph"]), t, disp, fps)
        spec = textvars.spec_at(nodegraph.text_of(node, nid, e["params"], t, src=src, get=vals.getter(nid), given=lambda sk: vals.words(nid, sk)),
                                t, TEXT_FIELDS, fps)
        src = vals.placed(src, nid)
        H = self.canvas_h
        em_unit = (spec.get("size") or 1.0) * textlayout.PX_PER_FONT_UNIT * H / 1080
        rs = quantize(max(unit, 1.0 / max(em_unit, 1e-6)))
        pic = self.text(spec, rs, H)
        aw, ah = textlayout.frame_size(spec, H)                        # (錨點: of the text's box, without the drawing's margin)
        src = nodegraph.centred(src, aw, ah, disp, t)
        placed = dict(src, w=pic.width() / rs / max(disp[0], 1e-6), h=pic.height() / rs / max(disp[1], 1e-6))
        return pic, placed

    source_memo = None                # ({what was asked: the answer} while one node effect is worked out: a source node is asked twice
                                      # a frame - what its picture is, to tell whether the pictures made of it can be kept, then for the picture)

    def once(self, key, make):
        """make() - or what it gave the last time `key` was asked while this node effect is worked out (a copy of a node in a 迴圈區域
        is asked for under the node's own id, with the copy's rounds: those are part of what is asked)."""
        memo = self.source_memo
        if memo is None:
            return make()
        key += (tuple(nodegraph.zones.active_rounds().items()),)
        if key not in memo:
            memo[key] = make()
        return memo[key]

    def sound_source(self, e, nid, src, t, disp, unit, level_us):
        """(picture, the source to place it by) of a node effect's 波形 / 頻譜 / 頻譜資料 node: its sound round time level_us of the
        clip's level, drawn at `unit` render px per canvas px in its frame."""
        return self.once(("sound", id(e), nid, t, tuple(disp), unit, level_us), lambda: self._sound_source(e, nid, src, t, disp, unit, level_us))

    def _sound_source(self, e, nid, src, t, disp, unit, level_us):
        node = e["graph"]["nodes"][nid]
        vals = self.values(e, nodegraph.flatten(e["graph"]), t, disp, 30.0)
        values = nodegraph.soundpic_of(node, nid, e["params"], t, get=vals.getter(nid))
        src = vals.placed(src, nid)
        fw, fh = (max(abs(curves.value(src.get(k, 1.0), t)) * disp[i], 1.0) for i, k in enumerate(("w", "h")))
        k = min(max(unit, 1e-3), MAX_VECTOR_PX / max(fw, fh))
        spec = soundmeter.picture_spec(e["graph"], e.get("sources"), nid, e["params"])
        sound, name = soundmeter.picture_sound((e.get("id"), nid), spec)
        if sound is None:
            level_us = 0                       # (silence looks the same at every moment: one picture, kept)
        pw, ph = max(1, round(fw * k)), max(1, round(fh * k))
        key = ("sound", node["kind"], name, round(level_us), pw, ph, round(k, 6), repr(sorted(values.items())))
        im = self.images.get(key)
        if im is None:
            im = soundpictures.paint(node["kind"], values, sound, level_us, pw, ph, k, name)
            self.keep_image(key, im)
        return im, self.centred_source(src, disp, t)

    def shape_source(self, e, nid, src, t, disp, paint=None, linked=(), unit=1.0, fps=30.0):
        """(picture, the source to place it by) of a node effect's shape node made from a built-in shape (assets.py), or
        None for the plain shapes. Drawn at the size of its frame on the clip (so corners and outlines keep their
        thickness), and as much larger as an outline reaching out of the frame needs. linked: the paints ("fill" /
        "stroke") a picture input takes over, left out of the shape; paint: instead the opaque area of one of them.
        A text node (unit: render px per canvas px) gives its words' picture; it has no paints."""
        return self.once(("shape", id(e), nid, t, tuple(disp), paint, frozenset(linked), unit, fps),
                         lambda: self._shape_source(e, nid, src, t, disp, paint, linked, unit, fps))

    def _shape_source(self, e, nid, src, t, disp, paint, linked, unit, fps):
        node = e["graph"]["nodes"].get(nid)
        if node is not None and nodegraph.is_text(node):
            return None if paint else self.text_source(e, nid, src, t, disp, unit, fps)
        if node is None or not nodegraph.is_asset(node):
            return None
        def read():
            vals = self.values(e, nodegraph.flatten(e["graph"]), t, disp, fps)
            return nodegraph.asset_of(node, nid, e["params"], t, get=vals.getter(nid)), vals.placed(src, nid)      # (a position / size / turn something is linked into)
        q, src = self.once(("asset", id(e), nid, t, tuple(disp), fps), read)     # (the same for the shape and for each of its paints)
        q = dict(q)
        if nodegraph.is_drawn_path(node):
            q["paths"], src = nodegraph.drawn_parts(src), dict(src, fit=0.0)
            if not q["paths"]:
                return None if paint else (self.asset(dict(q, w=1, h=1, fill=False, stroke_on=False), 1, 1), dict(src, w=1e-3, h=1e-3))
        v = lambda k: curves.value(src.get(k, 1.0), t)
        sw, sh = max(round(v("w") * disp[0], 2), 1), max(round(v("h") * disp[1], 2), 1)
        ratio = v("fit") if "fit" in src else 0.0
        if ratio > 0:                                    # (比例: the shape keeps its proportions inside the frame; 0 stretches it to the frame)
            sw, sh = (round(x, 2) for x in nodegraph.fitted(sw, sh, ratio))
        src = nodegraph.centred(src, sw, sh, disp, t)
        if nodegraph.is_drawn_path(node):                # (its picture is as big as what is drawn: that may go past the clip, or fill little of it)
            px = [{"nodes": [[(n[0] - 0.5) * sw, (n[1] - 0.5) * sh, n[2] * sw, n[3] * sh, n[4] * sw, n[5] * sh] for n in s["nodes"]],
                   "closed": bool(s.get("closed"))} for s in q["paths"]]
            fit = assets.path_params(px)[0]
            q["paths"], sw, sh = fit["paths"], fit["w"], fit["h"]
            a, b = px[0]["nodes"][0], fit["paths"][0]["nodes"][0]       # (the same point in both: where the middle of the picture is)
            at = QTransform().rotate(curves.value(src.get("rotation", 0.0), t)).map(QPointF(a[0] + (0.5 - b[0]) * sw, a[1] + (0.5 - b[1]) * sh))
            src = dict(src, cx=curves.value(src.get("cx", 0.0), t) + at.x() * 2 / max(disp[0], 1e-6),
                       cy=curves.value(src.get("cy", 0.0), t) - at.y() * 2 / max(disp[1], 1e-6))
        q["w"], q["h"] = sw, sh
        clear = "#00000000"                              # (hidden paint keeps the outline's reach: the same size for every variant)
        if paint == "fill":
            q.update(fill=True, fill_type="solid", color="#ffffff", stroke_color=clear, stroke_type="solid")
        elif paint == "stroke":
            q.update(fill=False, stroke_type="solid", stroke_color="#ffffff", stroke_on=True)
        else:
            if "fill" in linked:
                q["fill"] = False
            if "stroke" in linked:
                q.update(stroke_color=clear, stroke_type="solid")
        if paint == "stroke" and not assets.stroked(q):
            return None
        reach = 2 * assets.overflow(q)
        placed = dict(src, w=(sw + reach) / max(disp[0], 1e-6), h=(sh + reach) / max(disp[1], 1e-6))
        if nodegraph.is_drawn_path(node) and sum(len(s["nodes"]) for s in q["paths"]) > self.DRAWN_MAX:
            pw, ph = sw + reach, sh + reach
            k = min(max(unit, 1.0), MAX_VECTOR_PX / max(pw, ph, 1.0))
            key = ("drawn", hashlib.sha1(repr(sorted(q.items())).encode()).digest(), round(pw * k), round(ph * k))
            im = self.images.get(key)
            if im is None:
                im = vector.render([self.asset_outline(q, sw, sh)], max(1, round(pw * k)), max(1, round(ph * k)), k)
                self.keep_image(key, im)
            return im, placed
        return self.asset(q, sw, sh), placed

    DRAWN_MAX = 8000                  # (points of a 路徑 node: Qt draws nothing of an SVG path of 10 000 or so, and says nothing)

    # -- vector nodes (vector.py) -------------------------------------------------------------------
    bake = baked = None                       # (bake_vector)
    loop_over, loop_index = {}, 0             # (a zone: the outlines its input gives while its body is worked out, and which round it is)
    loop_at = {}                              # ... {zone input: (round / piece, how many)}
    OUTLINE_FAMILIES = assets.OUTLINE_FAMILIES

    @staticmethod
    def centred_source(src, disp, t):
        """A source node's picture that fills its w x h frame, placed by its centre (nodegraph.centred)."""
        v = lambda k: curves.value(src.get(k, 1.0), t)
        return nodegraph.centred(src, v("w") * disp[0], v("h") * disp[1], disp, t)

    @staticmethod
    def path_effect(op, get, t, layers):
        """What path node `op` (nodegraph.MORE_OPS) makes of layers. get(name, default): what its parameter holds."""
        val = lambda name, d: curves.value(get(name, d), t)
        num = lambda name, d: float(val(name, d))
        about = pivot_choice
        join = lambda: dict(zip(nodegraph.JOINS, ("miter", "round", "bevel"))).get(val("join", nodegraph.JOINS[1]), "round")
        if op == "appearance":
            col = lambda on, name: (tuple(float(c) for c in val(name, [1, 1, 1, 1])) if val(on, False) else None)
            w = num("width", -1.0)
            line = val("line", nodegraph.KEEP_JOIN)
            dash = False if line == nodegraph.SOLID else None
            if line in nodegraph.DASH_STYLES:
                dash = dashes.Dash(dict(vector.DASH_STYLES)[line], max(num("dash_len", 24.0), 0.1), max(num("dash_gap", 16.0), 0.0),
                                   num("dash_offset", 0.0), "round" if val("dash_round", True) else "butt")
            return vector.appearance(layers, col("fill_on", "fill"), col("stroke_on", "stroke"), None if w < 0 else w,
                                     join() if val("join", nodegraph.KEEP_JOIN) in nodegraph.JOINS else None,
                                     dict(nodegraph.STROKE_SIDES).get(val("align", nodegraph.KEEP_JOIN)), dash,
                                     dict(dashes.LINE_CAPS).get(val("cap", nodegraph.KEEP_JOIN)))
        if op == "offset":
            return vector.offset_path(layers, num("distance", 10.0), join())
        if op == "outline":
            return vector.outlined(layers, num("width", 0.0), join(), bool(val("keep_fill", False)))
        sel = lambda soft=True: (num("sel_from", 0.0), num("sel_to", 100.0), num("sel_soft", 0.0) if soft else 0.0)
        if op == "round":
            return vector.rounded(layers, num("radius", 20.0), sel(False))
        if op == "reverse":
            return vector.reversed_path(layers)
        if op == "mirror":
            axis = dict(zip(nodegraph.MIRROR_AXES, ("x", "y", "xy"))).get(val("axis", nodegraph.MIRROR_AXES[0]), "x")
            return vector.mirrored(layers, axis, about(val("about", nodegraph.ROTATE_ABOUT[0])), bool(val("keep", True)))
        if op == "array":
            off = val("offset", [60.0, 0.0])
            return vector.arrayed(layers, num("count", 5), float(off[0]), float(off[1]), num("angle", 0.0), num("scale", 100.0))
        if op == "wave":
            return vector.waved(layers, num("amplitude", 10.0), num("wavelength", 60.0), num("phase", 0.0), sel())
        if op == "noise":
            return vector.noised(layers, num("amount", 10.0), num("size", 80.0), num("seed", 0), num("phase", 0.0), sel())
        if op == "random":
            mv = val("move", [0.0, 0.0])
            return vector.randomized(layers, val("split", nodegraph.SPLITS[1]), num("seed", 0), (float(mv[0]), float(mv[1])), num("turn", 0.0),
                                     num("scale", 0.0), num("opacity", 100.0), num("hue", 0.0), num("light", 0.0))
        if op == "stagger":
            mv = val("move", [0.0, -60.0])
            return vector.staggered(layers, val("split", vector.SPLITS[1]), num("progress", 50.0), num("spread", 80.0), (float(mv[0]), float(mv[1])),
                                    num("turn", 0.0), num("scale", 100.0), num("opacity", 0.0), num("random", 0.0), num("seed", 0), bool(val("reverse", False)))
        if op in ("twist", "bulge"):
            off = val("offset", [0.0, 0.0])
            how = about(val("about", nodegraph.ROTATE_ABOUT[0]))
            c = QPointF(0, 0) if how is True else next((l.anchor for l in layers if l.anchor is not None), None) if how else None
            centre = (c.x(), c.y()) if c is not None else None          # (None: the middle of each outline)
            if op == "twist":
                return vector.twisted(layers, num("angle", 90.0), num("reach", 0.0), centre, (float(off[0]), float(off[1])))
            return vector.bulged(layers, num("amount", 50.0), centre, (float(off[0]), float(off[1])))
        if op == "vertices":
            return vector.vertices(layers, num("size", 12.0), bool(val("handles", False)))
        if op == "simplify":
            return vector.simplified(layers, num("tolerance", 2.0))
        if op == "taper":
            prof = get("profile", [0.33, 0.33, 0.67, 0.67])
            return vector.tapered(layers, num("start", 20.0), num("end", 0.0), fx.curve_samples(prof))
        if op == "gradline":
            c = lambda name, d: tuple(float(x) for x in val(name, d))
            return vector.gradient_line(layers, c("color1", [1.0, 0.5, 0.0, 1.0]), c("color2", [0.0, 0.5, 1.0, 1.0]), num("width", 12.0), num("steps", 40))
        if op == "inked":
            c = lambda name, d: tuple(float(x) for x in val(name, d))
            return vector.inked(layers, num("w0", 2.0), num("wmid", 24.0), num("w1", 0.0), num("peak", 40.0), c("color1", [1.0, 0.5, 0.0, 1.0]),
                                c("colormid", [1.0, 0.9, 0.3, 1.0]), c("color2", [0.0, 0.5, 1.0, 1.0]), num("steps", 40), num("shift", 0.0), bool(val("ease", True)))
        if op == "scatter":
            return vector.scattered(layers, num("count", 30), num("seed", 0), num("size", 12.0), num("gap", 0.0))
        if op == "grid":
            return vector.gridded(layers, num("dx", 60.0), num("dy", 60.0), num("size", 12.0), num("angle", 0.0), bool(val("inside", True)))
        if op == "ripple":
            return vector.ripples(layers, num("count", 5), num("step", 20.0), num("width", 3.0), join())
        if op == "iterate":
            maps = [(num(f"scale{j}", 50.0), num(f"turn{j}", 0.0), num(f"x{j}", 0.0), num(f"y{j}", 0.0)) for j in range(1, int(num("count", 3)) + 1)]
            return vector.iterated(layers, maps, num("depth", 3), bool(val("keep", False)))
        if op == "connect":
            return vector.connected(layers, bool(val("closed", False)), num("width", 4.0), num("smooth", 0.0), bool(val("fill", False)))
        if op == "subdivide":
            return vector.subdivided(layers, num("times", 1))
        if op == "smooth":
            return vector.smoothed(layers, num("amount", 100.0))
        if op == "zigzag":
            return vector.zigzagged(layers, num("size", 10.0), num("ridges", 4), num("spacing", 0.0), bool(val("smooth", False)), num("phase", 0.0))
        if op == "warp":
            return vector.warped(layers, val("style", nodegraph.WARPS[0]), num("bend", 50.0), num("hdist", 0.0), num("vdist", 0.0),
                                 bool(val("vertical", False)), num("phase", 0.0))
        if op == "freedistort":
            corner = lambda name: tuple(float(c) for c in val(name, [0.0, 0.0])[:2])
            return vector.free_distorted(layers, corner("tl"), corner("tr"), corner("br"), corner("bl"))
        if op == "scribble":
            return vector.scribbled(layers, num("angle", 30.0), num("spacing", 8.0), num("width", 2.0), num("overlap", 2.0), num("jitter", 20.0),
                                    num("curvy", 30.0), num("seed", 0), num("phase", 0.0))
        if op == "dash":
            style = dict(vector.DASH_STYLES).get(val("style", nodegraph.DASH_STYLES[0]), "dash")
            return vector.dashed(layers, num("length", 24.0), num("gap", 16.0), num("offset", 0.0), style, bool(val("round", True)), num("width", 0.0),
                                 bool(val("keep_fill", False)))
        if op == "arrow":
            return vector.arrowed(layers, val("start", nodegraph.ARROWS[0]), val("end", nodegraph.ARROWS[1]), num("size", 100.0), bool(val("pull", True)),
                                  num("end_size", num("size", 100.0)))
        if op == "pathfinder":
            return vector.pathfinder(layers, dict(vector.PATHFINDERS).get(val("how", nodegraph.PATHFINDERS[0]), "divide"))
        if op == "slice":
            return slices.sliced(layers, val("how", slices.CUTS[0]), num("density", 50.0), num("smallest", 40.0), num("biggest", 160.0), num("seed", 0),
                                 num("curve", 100.0))
        if op == "movepoints":
            off = val("offset", [0.0, 0.0])
            return vector.moved_points(layers, float(off[0]), float(off[1]), num("amount", 0.0), num("size", 80.0), num("seed", 0), num("phase", 0.0),
                                       sel(False)[:2], val("edits", []))
        return layers

    def graph_broken(self, e):
        """Whether node effect e has something wrong with it (nodegraph.validate: a link of kinds that do not go together, a loop…).
        It is not rendered then - the clip is drawn as without it, the other effects go on - and what is wrong goes to self.errors."""
        problems = nodegraph.validate.errors(e["graph"], e.get("sources"))
        if not problems:
            return False
        for n in e["graph"]["nodes"].values() if upright.strict() else ():        # (the user's own effect files)
            if n.get("type") == nodegraph.FILTER:
                upright.got(n["ref"], n["ref"].startswith(fx.BUILTIN) or not fx.get(n["ref"]).error)
        for p in problems:
            msg = tr("節點效果：{exc}").format(exc=p.message)
            if msg not in self.errors:
                self.errors.append(msg)
        return True

    # -- values (nodegraph/values.py: the one evaluator of what a node gives on the CPU) ------------------------------------------
    def values(self, e, graph, t, disp, fps):
        return nodegraph.values.Values(self, e, graph, t, disp, fps)

    def number_of(self, e, graph, nid, t, disp, fps, out=""):
        """The number node nid of graph gives at clip time t (a vector node cannot wait for the picture graph); None when it cannot be
        worked out here (a picture's brightness…)."""
        return self.values(e, graph, t, disp, fps).number(nid, out)

    def vector_of(self, e, graph, nid, t, disp, fps, out=""):
        """The vector [x, y, z] node nid gives at clip time t (a number: the same on all three). None when it cannot be."""
        return self.values(e, graph, t, disp, fps).vector(nid, out)

    def filter_values(self, e, graph, nid, d, t, disp, fps):
        return self.values(e, graph, t, disp, fps).filter_values(nid, d)

    def switch_pick(self, e, graph, nid, node, t, disp, fps):
        """The input a 切換 / 索引切換 / 選單切換 node nid passes on at clip time t, None for none; a muted one passes on its first."""
        return self.values(e, graph, t, disp, fps).switch_pick(nid, node)

    def pvalue(self, e, graph, nid, t, disp, fps, name, default):
        """Parameter `name` of node nid: what is linked into its socket (any node's value, an effect parameter's), as the parameter's
        kind; else what it is set to."""
        return self.values(e, graph, t, disp, fps).param(nid, name, default)

    remap = staticmethod(nodegraph.values.remap)

    level_start = 0                   # (where the clip being drawn starts on its level: a sound's time is the clip's plus this)
    root = None                       # (the project-like view being drawn: who knows the names of its sounds)
    clip_length = None                # (how long the clip being drawn is, us: 場景時間's 片段進度 where values.py works it out)

    @contextlib.contextmanager
    def clip_lasting(self, length):
        """Draw a clip `length` us long; the one drawn round it is put back after (a compound clip inside a node effect)."""
        saved, self.clip_length = self.clip_length, length
        try:
            yield
        finally:
            self.clip_length = saved

    def sound_now(self, e, value, t):
        """values.py: how loud sound `value` ("<level>/<channel>") is at clip time t - what a 電平 → 數值 node with its default
        settings reads (a sound linked straight into a number)."""
        return soundmeter.sound_now(e, value, self.level_start + t)

    def clip_of(self, e):
        """(clip, the level it is on - the project or a compound, as a dict with width / height) of the clip effect e is on, looked for in what is
        being drawn; (None, None) where there is none."""
        root = self.root or {}
        levels = [(root, root.get("tracks") or [])] + [(comp, comp.get("tracks") or []) for comp in (root.get("compounds") or {}).values()]
        for level, tracks in levels:
            for tr_ in project.all_tracks(tracks):
                for c in tr_.get("clips") or ():
                    if any(x is e or (e.get("id") and x.get("id") == e.get("id") and x.get("graph") is e.get("graph")) for x in c.get("effects") or ()):
                        return c, level, tr_
        return None, None, None

    def node_names(self, e):
        """values.py: {"project", "clip", "track"} - the names a 名稱 node of effect e gives: the project file's, and those of the clip
        the effect is on and of the track that clip is on (looked for in what is being drawn; "" where there is none)."""
        out = {"project": project.shown_name, "clip": "", "track": ""}
        c, _level, tr_ = self.clip_of(e)
        if c is not None:
            out["clip"], out["track"] = str(c.get("name") or ""), str(tr_.get("name") or "")
        return out

    def world_size(self, e, what, arg, t):
        """values.py: (width, height) in px of something the project says, None where it is not known:
        what "canvas": arg "" the canvas of the level effect e's clip is on, "project" the project's, else a compound's id;
        what "source": arg a picture / video / compound / track node of e - the size of what it shows (as the file or compound is);
        what "clip": the media of the clip effect e is on."""
        root = self.root or {}
        if what == "canvas":
            if arg == "project":
                level = root
            elif arg:
                level = (root.get("compounds") or {}).get(arg)
            else:
                _c, level, _tr = self.clip_of(e)
                level = level if level is not None else root
            w, h = (level or {}).get("width"), (level or {}).get("height")
            return (float(w), float(h)) if w and h else None
        if what == "source":
            src = (e.get("sources") or {}).get(arg)
            if not src:
                return None
            try:
                got = self.matte_compound(src, t)
            except Exception:
                got = None
            kind = (e.get("graph") or {}).get("nodes", {}).get(arg, {}).get("kind")
            if not got and kind == "track":
                _c, got, _tr = self.clip_of(e)
            elif not got and kind == "compound":                   # (not being drawn: the compounds of the project it is in)
                got = (root.get("compounds") or {}).get(src.get("compound_id"))
            w, h = (got or {}).get("width"), (got or {}).get("height")
            return (float(w), float(h)) if w and h else None
        if what == "clip":
            c, _level, _tr = self.clip_of(e)
            if c is None:
                return None
            m = c.get("media") or {}
            w, h = m.get("width"), m.get("height")
            if not (w and h) and c.get("type") == "compound":
                comp = c.get("compound") or {}
                w, h = comp.get("width"), comp.get("height")
            return (float(w), float(h)) if w and h else None
        return None

    def sound_label(self, e, value):
        """values.py: the name of sound `value`'s source (a sound linked into words): its track's or bus's, "Master"."""
        level, channel = nodegraph.sound_parts(value)
        try:
            return next((name for cid, _kind, name in soundmeter.channels(soundmeter.holder(self.root or {}, level)) if cid == channel), channel)
        except Exception:
            return channel

    def hearing(self, e, t, disp, fps, start=0):
        """nodegraph.evaluate's `heard` for node effect e: what a 電平 → 數值 node reads (soundmeter.hearing) and what a 路徑量測 node measures."""
        hear = soundmeter.hearing(e, start + t)
        nodes = e["graph"]["nodes"]
        if not any(nodegraph.is_number_node(n) for n in nodes.values()):
            return hear

        def read(nid):
            n = nodes.get(nid)
            if n is not None and nodegraph.is_number_node(n):
                return self.number_of(e, e["graph"], nid, t, disp, fps)
            try:
                return hear(nid) if hear else 0.0
            except Exception:
                return 0.0
        return read

    @staticmethod
    def loop_start(graph, end):
        """The input (迴圈起點 / 逐項起點) of the zone whose output is `end` (nodegraph.partner: its "pair", or, in an old project, the
        迴圈起點 found as brackets pair up). None when there is none."""
        return nodegraph.partner(graph, end)

    def zone_count(self, e, graph, start, end, t, disp, fps, default):
        """How many rounds / pieces zone (start, end) asks for: its input's 次數 (an old project's 迴圈終點 held it)."""
        key = nodegraph.param_key(start, "count")
        linked = any(l["to"] == start and l["socket"] == nodegraph.PARAM + "count" for l in graph["links"])
        bound = (start, nodegraph.PARAM + "count") in self.values(e, graph, t, disp, fps).group_binds()
        holder = start if key in e["params"] or linked or bound else end
        return float(curves.value(self.pvalue(e, graph, holder, t, disp, fps, "count", default), t))

    def run_loop(self, e, graph, nid, links, t, disp, fps, seen):
        """重複區域's output nid: what its input makes of what the zone's input (迴圈起點) is given, `count` rounds one after another
        (every round's result goes in again); `keep`: the outlines of every round together, not just the last."""
        start = self.loop_start(graph, nid)
        body = links.get("v1")
        if start is None or body is None:
            return self.vector_layers(e, graph, body, t, disp, fps, seen) if body else []
        count = max(0, min(200, int(round(self.zone_count(e, graph, start, nid, t, disp, fps, 5)))))
        keep = bool(self.pvalue(e, graph, nid, t, disp, fps, "keep", False))
        first = {l["socket"]: l["from"] for l in graph["links"] if l["to"] == start}.get("v1")
        now = self.vector_layers(e, graph, first, t, disp, fps, ()) if first else []
        out = list(now) if keep else None
        saved = self.loop_over, self.loop_index, self.loop_at
        try:
            for i in range(count):
                self.loop_over, self.loop_index = {**saved[0], start: now}, i
                self.loop_at = {**saved[2], start: (i, count)}
                now = self.vector_layers(e, graph, body, t, disp, fps, seen)
                if keep:
                    out += now
                if len(now) > vector.MAX_COPIES or (out is not None and len(out) > vector.MAX_COPIES):
                    break
        finally:
            self.loop_over, self.loop_index, self.loop_at = saved
        return out if keep else now

    PREV = "\0prev"                          # (a link from a 迴圈輸入's 上一次的輸出: the node id with this on it, see vector_links)
    loop_prev = {}                            # {迴圈輸入: what the 迴圈輸出 got in the round before}

    def vector_links(self, graph, nid):
        """{socket: node id} of what is linked into node nid; a 迴圈輸入's 上一次的輸出 as "<its id>\0prev"."""
        out = {}
        for l in graph["links"]:
            if l["to"] == nid:
                out[l["socket"]] = l["from"] + (self.PREV if l.get("out") == "prev" else "")
        return out

    def run_for(self, e, graph, nid, links, t, disp, fps, seen):
        """迴圈區域's output nid: what the nodes between make, `count` rounds; every round the zone's input gives the outlines linked into
        it (輸入), what this output got the round before (上一次的輸出: nothing at first) and the round (第幾次). The last round's."""
        start = self.loop_start(graph, nid)
        sock = "v1" if nodegraph.is_vecop(graph["nodes"].get(nid) or {}) else "src"      # (a 迴圈區域 of any kind takes it at 結果)
        body = links.get(sock)
        if start is None or body is None:
            return self.vector_layers(e, graph, body, t, disp, fps, seen) if body else []
        count = max(0, min(1000, int(round(self.zone_count(e, graph, start, nid, t, disp, fps, 5)))))
        first = self.vector_links(graph, start).get(sock)
        given = self.vector_layers(e, graph, first, t, disp, fps, ()) if first else []
        prev = []
        saved = self.loop_over, self.loop_index, self.loop_at, self.loop_prev
        try:
            for i in range(count):
                self.loop_over, self.loop_index = {**saved[0], start: given}, i
                self.loop_at, self.loop_prev = {**saved[2], start: (i, count)}, {**saved[3], start: prev}
                prev = self.vector_layers(e, graph, body, t, disp, fps, seen)
                if len(prev) > vector.MAX_COPIES:
                    break
        finally:
            self.loop_over, self.loop_index, self.loop_at, self.loop_prev = saved
        return prev

    STILL_SEEDS = ("loop_in", "for_in", "iteration")      # (path nodes whose outlines / numbers change from one round of a zone to the next)
    vmemo = None                              # ({key: outlines} while a vector_layers call runs: see there)

    def still_nodes(self, graph):
        """The nodes of graph whose outlines are the same every round of every zone: none of what they are made of (through any link)
        is a zone's input, a 迴圈次數, a 索引 or a 隨機值."""
        nodes = graph["nodes"]
        moving = [n for n, d in nodes.items() if nodegraph.is_vecop(d) and d.get("op") in self.STILL_SEEDS
                  or d.get("type") == nodegraph.FILTER and d.get("ref") in (nodegraph.INDEX, nodegraph.RANDOM, nodegraph.LOOP_IN)]
        outof = {}
        for l in graph["links"]:
            outof.setdefault(l["from"], []).append(l["to"])
        seen = set()
        while moving:
            n = moving.pop()
            if n not in seen:
                seen.add(n)
                moving += outof.get(n, ())
        return set(nodes) - seen

    def subpaths(self, path):
        """vector._subpaths(path), kept while a vector_layers call runs (取第幾個點 takes one point of the same dots every round)."""
        if self.vmemo is None:
            return vector._subpaths(path)
        key = ("subpaths", id(path))
        got = self.vmemo.get(key)
        if got is None:
            got = self.vmemo[key] = (path, vector._subpaths(path))
        return got[1]

    def taken(self, e, graph, nid, sock, links, t, disp, fps, seen):
        """The outlines linked into `sock` of path node nid: another node's, or a picture as its frame (nodegraph.PICTURE_OPS)."""
        if graph["nodes"][nid].get("op") in nodegraph.PICTURE_OPS:
            got = self.picture_in(e, nid, sock, disp)
            if got is not None:
                return got
        return self.vector_layers(e, graph, links[sock], t, disp, fps, seen)

    def counted_layers(self, e, graph, nid, t, disp, fps):
        """vector_layers for a number worked out from them (測量, how many points): their shape alone counts, so a picture not given is no error."""
        was, self.taking = self.taking, None
        try:
            return self.vector_layers(e, graph, nid, t, disp, fps)
        finally:
            self.taking = was

    def vector_layers(self, e, graph, nid, t, disp, fps, seen=()):
        """The outlines (vector.Layer, canvas px centred on the clip's frame) node nid of effect e's graph gives at clip time t:
        a built-in shape's, a text's, an SVG picture's, or what a vector node makes of the nodes linked into it.
        While it runs, what a node that is the same every round of a zone (still_nodes) gives is worked out once, not every round."""
        top = self.vmemo is None
        if top:
            self.vmemo = {}
        try:
            memo = self.vmemo
            if nid and not nid.endswith(self.PREV):
                still = memo.get(("still", id(graph)))
                if still is None:
                    still = memo[("still", id(graph))] = (graph, self.still_nodes(graph))
                if nid in still[1]:
                    key = (id(e), id(graph), nid, t, tuple(disp), fps, id(self.path_in))
                    got = memo.get(key)
                    if got is None:
                        got = memo[key] = (self.path_in, self._vector_layers(e, graph, nid, t, disp, fps, seen))
                    return list(got[1])
            return self._vector_layers(e, graph, nid, t, disp, fps, seen)
        finally:
            if top:
                self.vmemo = None

    def _vector_layers(self, e, graph, nid, t, disp, fps, seen=()):
        if nid and nid.endswith(self.PREV):                                                 # (a 迴圈輸入's 上一次的輸出)
            return list(self.loop_prev.get(nid[:-len(self.PREV)], []))
        node = graph["nodes"].get(nid) or e["graph"]["nodes"].get(nid)
        if node is None or nid in seen:
            return []
        seen += (nid,)
        if node.get("type") == nodegraph.REROUTE:                                          # (a bend in a link: what goes in comes out)
            back = self.vector_links(graph, nid).get("src")                                 # (keeps a 迴圈輸入's 上一次的輸出 mark)
            return self.vector_layers(e, graph, back, t, disp, fps, seen) if back else []
        if node.get("type") == nodegraph.INPUT and nodegraph.is_path_graph(e["graph"]):      # (a 路徑效果: the outline of the clip)
            return list(self.path_in or [])
        if nodegraph.is_switch(node):                                                      # (切換 / 索引切換 / 選單切換: the chosen input's outlines)
            sock = self.switch_pick(e, graph, nid, node, t, disp, fps)
            back = self.vector_links(graph, nid).get(sock) if sock else None
            return self.vector_layers(e, graph, back, t, disp, fps, seen) if back else []
        if node.get("type") == nodegraph.FILTER and nodegraph.is_cpu_only(node):          # (取第幾項 of a 列表 of outlines, or such a list: its first)
            at = self.values(e, graph, t, disp, fps).picked((nid, ""))
            if at is None or at == nodegraph.values.EMPTY:
                return []
            return self.vector_layers(e, graph, at[0] + (self.PREV if at[1] == "prev" else ""), t, disp, fps, seen)
        if node.get("type") == nodegraph.FILTER and node.get("ref") in (nodegraph.LOOP_IN, nodegraph.LOOP_OUT):
            links = self.vector_links(graph, nid)                                          # (a 迴圈區域 that outlines go round in)
            if node["ref"] == nodegraph.LOOP_OUT:
                return self.run_for(e, graph, nid, links, t, disp, fps, seen)
            if nid in self.loop_over:                                                      # (inside its zone: what it was given)
                return list(self.loop_over[nid])
            return self.vector_layers(e, graph, links["src"], t, disp, fps, seen) if "src" in links else []
        src = (e.get("sources") or {}).get(nid) or {}
        vals = self.values(e, graph, t, disp, fps)
        if nodegraph.is_vecop(node):
            links = self.vector_links(graph, nid)
            if node.get("op") in ("loop_in", "for_in"):
                if nid in self.loop_over:                                                  # (inside its zone: what the last round made / this piece)
                    return list(self.loop_over[nid])
                return self.vector_layers(e, graph, links["v1"], t, disp, fps, seen) if "v1" in links else []
            if node.get("op") == "loop_out":
                return self.run_loop(e, graph, nid, links, t, disp, fps, seen)
            if node.get("op") == "for_out":
                return self.run_for(e, graph, nid, links, t, disp, fps, seen)
            if node.get("op") == "pick_point":                                             # (取第幾個點: that one point, as 沿路徑取點 gives it)
                i = int(round(float(curves.value(self.pvalue(e, graph, nid, t, disp, fps, "index", 0), t))))
                wrap = bool(curves.value(self.pvalue(e, graph, nid, t, disp, fps, "wrap", False), t))
                return vector.point_piece(self.vector_layers(e, graph, links["v1"], t, disp, fps, seen) if "v1" in links else [], i, wrap,
                                          self.subpaths)
            if node.get("op") == "line":                                                   # (no input: a straight line through the middle, turned)
                val = lambda name, d: curves.value(self.pvalue(e, graph, nid, t, disp, fps, name, d), t)
                half, a = float(val("length", 400.0)) / 2, math.radians(float(val("angle", 0.0)))
                path = QPainterPath(QPointF(-half * math.cos(a), -half * math.sin(a)))
                path.lineTo(QPointF(half * math.cos(a), half * math.sin(a)))
                col = tuple(float(c) for c in val("color", [1.0, 1.0, 1.0, 1.0]))
                return [vector.Layer(path, None, col, float(val("width", 8.0)))]
            if node.get("op") == "spiral":                                                 # (no input: a spiral round the middle)
                val = lambda name, d: curves.value(self.pvalue(e, graph, nid, t, disp, fps, name, d), t)
                return vector.spiral(float(val("outer", 300.0)), float(val("inner", 0.0)), float(val("turns", 5.0)), float(val("angle", 0.0)),
                                     tuple(float(c) for c in val("color", [1.0, 1.0, 1.0, 1.0])), float(val("width", 6.0)), bool(val("clockwise", True)))
            groups = [self.taken(e, graph, nid, sock, links, t, disp, fps, seen) for sock in nodegraph.vecop_sockets(node) if sock in links]
            op = nodegraph.vecop_of(node, nid, e["params"], t, get=vals.getter(nid))        # (a number into 運算 picks the option)
            if op == "move":
                off = curves.value(self.pvalue(e, graph, nid, t, disp, fps, "offset", [0.0, 0.0]), t)
                return vector.moved(vector.add(groups), float(off[0]), float(off[1]))
            if op == "scale":
                k = curves.value(self.pvalue(e, graph, nid, t, disp, fps, "factor", [1.0, 1.0]), t)
                about = curves.value(self.pvalue(e, graph, nid, t, disp, fps, "about", nodegraph.ROTATE_ABOUT[0]), t)
                return vector.scaled(vector.add(groups), float(k[0]), float(k[1]), pivot_choice(about))
            if op == "bend":
                val = lambda name, d: curves.value(self.pvalue(e, graph, nid, t, disp, fps, name, d), t)
                socks = nodegraph.vecop_sockets(node)
                shape, path = (self.vector_layers(e, graph, links[sk], t, disp, fps, seen) if sk in links else [] for sk in socks[:2])
                return vector.bent(shape, path, bool(val("stretch", True)), float(val("offset", 0.0)), float(val("shift", 0.0)))
            if op in ("blend", "morph"):
                val = lambda name, d: curves.value(self.pvalue(e, graph, nid, t, disp, fps, name, d), t)
                socks = nodegraph.vecop_sockets(node)
                a, b = (self.vector_layers(e, graph, links[sk], t, disp, fps, seen) if sk in links else [] for sk in socks[:2])
                if op == "morph":
                    return vector.morphed(a, b, float(val("amount", 50.0)))
                return vector.blended(a, b, int(round(float(val("steps", 5)))), bool(val("ends", True)), float(val("ease", 0.0)))
            if op == "carry":
                val = lambda name, d: curves.value(self.pvalue(e, graph, nid, t, disp, fps, name, d), t)
                num = lambda name, d: float(val(name, d))
                socks = nodegraph.vecop_sockets(node)
                parts, where = (self.taken(e, graph, nid, sk, links, t, disp, fps, seen) if sk in links else [] for sk in socks[:2])
                src = (e.get("sources") or {}).get(links.get(socks[1])) or {}
                if any(src.get(k) and not os.path.exists(src[k]) for k in ("image", "video")):
                    where = []                               # (its file is not there: the picture that says so is no range)
                return slices.moved(parts, where, val("way", slices.WAYS[0]), num("angle", 90.0), num("distance", 60.0), num("progress", 100.0),
                                    num("width", 200.0), num("soft", 50.0), bool(val("follow", True)), num("turn", 0.0), num("scale", 100.0),
                                    num("opacity", 100.0), num("uneven", 0.0), num("seed", 0))
            if op == "tile":
                val = lambda name, d: curves.value(self.pvalue(e, graph, nid, t, disp, fps, name, d), t)
                pick = lambda name, choices: dict(choices).get(val(name, choices[0][0]), choices[0][1])
                socks = nodegraph.vecop_sockets(node)
                shape, area = (self.vector_layers(e, graph, links[sk], t, disp, fps, seen) if sk in links else None for sk in socks[:2])
                gap, off = val("gap", [0.0, 0.0]), val("offset", [0.0, 0.0])
                return vector.tiled(shape or [], area, pick("layout", vector.TILINGS), float(val("columns", 5)), float(val("rows", 5)),
                                    (float(gap[0]), float(gap[1])), float(val("shift", 50.0)), float(val("scale", 100.0)), float(val("angle", 0.0)),
                                    float(val("turn", 0.0)), pick("flip", vector.TILE_FLIPS), (float(off[0]), float(off[1])), pick("edge", vector.TILE_EDGES))
            if op == "instance":
                val = lambda name, d: curves.value(self.pvalue(e, graph, nid, t, disp, fps, name, d), t)
                socks = nodegraph.vecop_sockets(node)
                pts, shape = (self.vector_layers(e, graph, links[s], t, disp, fps, seen) if s in links else [] for s in socks[:2])
                return vector.instanced(pts, shape, bool(val("follow", True)), float(val("scale", 100.0)), float(val("rotate", 0.0)))
            if op in nodegraph.MORE_OPS:
                return self.path_effect(op, vals.getter(nid), t, vector.add(groups))
            if op in ("trim", "points"):
                val = lambda name, d: float(curves.value(self.pvalue(e, graph, nid, t, disp, fps, name, d), t))
                if op == "trim":
                    return vector.trimmed(vector.add(groups), val("start", 0.0), val("end", 100.0), val("offset", 0.0), val("width", 0.0))
                return vector.dotted(vector.add(groups), val("count", 10), val("start", 0.0), val("end", 100.0), val("size", 12.0), val("spacing", 0.0))
            if op == "rotate":
                angle = curves.value(self.pvalue(e, graph, nid, t, disp, fps, "angle", 0.0), t)
                about = curves.value(self.pvalue(e, graph, nid, t, disp, fps, "about", nodegraph.ROTATE_ABOUT[0]), t)
                return vector.rotated(vector.add(groups), angle, pivot_choice(about))
            return vector.add(groups) if op == "add" else vector.combine(op, groups)
        params = e["params"]                                # (what is linked into a shape's / text's setting - 數值, 數學, 路徑量測, a parameter of the effect… - is its value)
        src = vals.placed(src, nid)
        v = lambda k, d=0.0: curves.value(src.get(k, d), t)
        def placing(w, h):                                  # (the frame of a w x h px object: its anchor at cx / cy)
            at = nodegraph.centred(src, w, h, disp, t)
            return QTransform().translate(curves.value(at.get("cx", 0.0), t) * disp[0] / 2,
                                          -curves.value(at.get("cy", 0.0), t) * disp[1] / 2).rotate(v("rotation"))
        if nodegraph.is_asset(node):
            q = nodegraph.asset_of(node, nid, params, t, get=vals.getter(nid))
            if q.get("family") not in self.OUTLINE_FAMILIES:
                return []
            sw, sh = max(v("w", 1.0) * disp[0], 1.0), max(v("h", 1.0) * disp[1], 1.0)
            ratio = v("fit") if "fit" in src and not nodegraph.is_drawn_path(node) else 0.0
            sw, sh = nodegraph.fitted(sw, sh, ratio)
            if nodegraph.is_drawn_path(node):
                q = dict(q, paths=nodegraph.drawn_parts(src))
                if not q["paths"]:
                    return []
            local = placing(sw, sh)
            return vector.anchored([self.asset_outline(q, sw, sh).mapped(local)], local.map(QPointF(0, 0)))
        if nodegraph.is_text(node):
            spec = textvars.spec_at(nodegraph.text_of(node, nid, params, t, src=src, get=vals.getter(nid), given=lambda sk: vals.words(nid, sk)),
                                    t, TEXT_FIELDS, fps)
            layers = vector.text_layers(spec, self.canvas_h)
            local = placing(*textlayout.frame_size(spec, self.canvas_h))
            return vector.anchored([l.mapped(local) for l in layers], local.map(QPointF(0, 0)))
        if node.get("type") == nodegraph.SOURCE and node.get("kind") == "image" and svgimage.is_svg(src.get("image")):
            layers, box = vector.load_svg(src["image"])
            if not layers or box.width() <= 0 or box.height() <= 0:
                return []
            sw, sh = max(v("w", 1.0) * disp[0], 1.0), max(v("h", 1.0) * disp[1], 1.0)
            k = min(sw / box.width(), sh / box.height())
            local = placing(sw, sh)
            fit = QTransform().scale(k, k).translate(-box.center().x(), -box.center().y())      # (the picture keeps its proportions in its frame)
            return vector.anchored([l.mapped(QTransform(fit.m11(), fit.m12(), fit.m21(), fit.m22(), fit.dx(), fit.dy()) * local) for l in layers],
                                   local.map(QPointF(0, 0)))
        if node.get("type") == nodegraph.SOURCE and node.get("kind") in nodegraph.PICTURE_KINDS:
            sw, sh = max(v("w", 1.0) * disp[0], 1.0), max(v("h", 1.0) * disp[1], 1.0)
            local = placing(sw, sh)
            lay = self.picture_layer(src, sw, sh, t, fps)
            return vector.anchored([lay.mapped(local)], local.map(QPointF(0, 0))) if lay is not None else []
        return []

    PICTURE_LAYER_MAX = 2048                  # (px: the longest side a picture outline's picture is drawn at)

    def picture_in(self, e, nid, sock, disp):
        """What path node nid is given at `sock` by a picture worked out in its graph (PicturesTaken): the clip's frame, filled with it;
        white while it is not worked out (only its shape is asked for then). None when no such picture is linked there."""
        graph = nodegraph.flatten(e["graph"])
        if nodegraph.is_path_graph(e["graph"]):
            return None
        into = {(l["to"], l["socket"]): (l["from"], l.get("out") or "") for l in graph["links"]}
        got = self.pics.get((id(e), nid, sock))
        if got is None:
            f = into.get((nid, sock))
            src = nodegraph.validate.reader(graph).source(*f) if f else None
            if src is None or src[1].kind == nodegraph.kinds.OUTLINE or src[1].outline:
                return None
        path = QPainterPath()
        path.addRect(QRectF(-disp[0] / 2, -disp[1] / 2, disp[0], disp[1]))
        if got is None:
            if self.taking is not None and self.taking.e is e and self.taking.drawing:
                self.errors.append(tr("節點效果：「{name}」拿不到接進來的圖像").format(name=tr(dict(nodegraph.VECOPS)[graph["nodes"][nid]["op"]])))
            return [vector.Layer(path, (1.0, 1.0, 1.0, 1.0))]
        brush = QBrush(got[0])
        brush.setTransform(QTransform().translate(-disp[0] / 2, -disp[1] / 2).scale(disp[0] / got[0].width(), disp[1] / got[0].height()))
        return [vector.Layer(path, brush)]

    def picture_layer(self, src, sw, sh, t, fps):
        """A picture / video / compound / track source as an outline (vector.Layer): the sw x sh px rectangle round its middle, filled
        with its picture at clip time t (a texture brush, so path nodes move, turn and copy it with the rectangle). None when it has no
        picture."""
        comp = self.matte_compound(src, t)
        if comp is None or not comp.get("width") or not comp.get("height"):
            return None
        k = min(max(sw, sh), self.PICTURE_LAYER_MAX) / max(sw, sh) * sw / comp["width"]
        try:
            pic = self.matte_image(src, comp, t, k, fps)
        except upright.NotRead:
            raise
        except Exception:
            return None
        if pic is None or pic.isNull():
            return None
        pic = pic.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        brush = QBrush(pic)
        brush.setTransform(QTransform().translate(-sw / 2, -sh / 2).scale(sw / pic.width(), sh / pic.height()))
        path = QPainterPath()
        path.addRect(QRectF(-sw / 2, -sh / 2, sw, sh))
        return vector.Layer(path, brush)

    def asset_outline(self, q, sw, sh):
        """The outline (vector.Layer) of a built-in shape q (assets.at) at sw x sh canvas px, centred on 0."""
        path = vector.parse_d(assets.outline_d(q, sw, sh))
        path.translate(-sw / 2, -sh / 2)
        fill = vector.paint_of(q, "fill", sw, sh) if q.get("fill", True) else None
        stroke = vector.paint_of(q, "stroke", sw, sh) if assets.stroked(q) else None
        return vector.Layer(path, fill, stroke, float(q.get("stroke", 0.0)) if stroke else 0.0, q.get("join", "miter"),
                            q.get("stroke_align", "inside"), dashes.of(q), cap=q.get("stroke_line_cap", "butt"))

    PATHFX_MAX = 4.0                  # (the picture of a shape under a 路徑效果 holds its outline: at most this many times its longer side (or the canvas height) from the middle)

    def pathfx_asset(self, c, q, bw, bh, tw, th, t, fps=30.0, size=None):
        """pathfx_picture of shape clip c (parameters q), or None when q is not an outline."""
        if q.get("family") not in self.OUTLINE_FAMILIES:
            return None
        after = None
        if assets.has_marks(q):
            after = lambda layers: [m for lay in layers for m in (vector.arrowed([lay], q.get("stroke_start"), q.get("stroke_end"),
                                                                              float(q.get("stroke_start_size", 100)), True,
                                                                              float(q.get("stroke_end_size", 100))) if lay.stroke else [lay])]
        return self.pathfx_picture(c, lambda: [self.asset_outline(q, bw, bh)], bw, bh, tw, t, fps, size, after)

    def base_outline(self, c, t, bw, bh, fps=30.0):
        """The outlines of clip c as its 路徑效果s get them (centred on its frame bw x bh), at clip time t: [] when it has none."""
        if c.get("asset"):
            q = assets.at(c["asset"], t)
            return [self.asset_outline(q, bw, bh)] if q.get("family") in self.OUTLINE_FAMILIES else []
        if c.get("type") == "text":
            return vector.text_layers(textvars.clip_spec(c, t, TEXT_FIELDS, fps), self.canvas_h)
        m = c.get("media") or {}
        if c.get("type") == "image" and svgimage.is_svg(m.get("path")):
            layers, box = vector.load_svg(m["path"])
            if not layers or box.width() <= 0 or box.height() <= 0:
                return []
            k = min(bw / box.width(), bh / box.height())
            fit = QTransform().scale(k, k).translate(-box.center().x(), -box.center().y())
            return [l.mapped(fit) for l in layers]
        return []

    def pathfx_text(self, c, spec, k_size, bw, bh, tw, t, fps=30.0, size=None):
        """pathfx_picture of text clip c (its words as outlines, k_size times their size)."""
        return self.pathfx_picture(c, lambda: [l.mapped(QTransform().scale(k_size, k_size)) for l in vector.text_layers(spec, self.canvas_h)],
                                   bw, bh, tw, t, fps, size)

    def pathfx_svg(self, c, path, bw, bh, tw, t, fps=30.0, size=None):
        """pathfx_picture of an SVG picture clip c (its shapes as outlines, fitted in its frame bw x bh)."""
        def make():
            layers, box = vector.load_svg(path)
            if not layers or box.width() <= 0 or box.height() <= 0:
                return None
            k = min(bw / box.width(), bh / box.height())
            fit = QTransform().scale(k, k).translate(-box.center().x(), -box.center().y())
            return [l.mapped(fit) for l in layers]
        return self.pathfx_picture(c, make, bw, bh, tw, t, fps, size)

    def pathfx_picture(self, c, make, bw, bh, tw, t, fps=30.0, size=None, after=None):
        """(picture, rect) of clip c with its 路徑效果s worked on its outlines (make() gives them, centred on the frame bw x bh), or None
        when it has none (or make() gives nothing). The outlines keep each of their own colours; rect is where the picture goes."""
        fxs = [e for e in c.get("effects") or [] if e.get("filter") == project.PATH_FILTER and project.effect_on(e, t)]
        layers = make() if fxs else None
        if not layers:
            return None
        with self.clip_lasting(c.get("duration_us")):
            for e in fxs:
                if self.bake and self.bake[0] == e.get("id") and e["graph"]["nodes"].get(self.bake[1]):     # (bake_vector: what that node draws, where the clip is)
                    saved, self.path_in = self.path_in, layers
                    try:
                        world = clip_world(c, t, size[0], size[1]) * QTransform().scale(size[2], size[2])
                        self.baked = (self.baked or []) + [(lay, world) for lay in self.vector_layers(e, e["graph"], self.bake[1], t, (bw, bh), fps)] if size else self.baked
                    finally:
                        self.path_in = saved
                self.level_start = c.get("start_us", 0)       # (a 時間線時間 node of the path effect: the clip's place on its level)
                layers = self.run_pathfx(e, layers, t, (bw, bh), fps, viewer=self.editing)
        if after is not None:                             # (a pen path's end marks: on the ends of the lines its 路徑效果s made)
            layers = after(layers)
        box = vector.bounds(layers)
        margin = max([l.width for l in layers if l.stroke] + [0.0]) + 2.0
        reach = self.PATHFX_MAX * max(bw, bh, self.canvas_h or 0.0)     # (the same both ways: a thin shape - a line - sent up or down is not cut flat)
        fw = 2 * min(max(bw / 2, abs(box.left()), abs(box.right())) + margin, reach)      # (it holds all the outline, however far a node sent it)
        fh = 2 * min(max(bh / 2, abs(box.top()), abs(box.bottom())) + margin, reach)
        k = min(max(tw / max(bw, 1e-9), 1e-3), MAX_VECTOR_PX / max(fw, fh, 1.0))
        pw, ph = 2 * max(1, math.ceil(fw * k / 2)), 2 * max(1, math.ceil(fh * k / 2))     # (an even number of pixels, and the frame exactly that big: its
        fw, fh = pw / k, ph / k                                                            # middle is between two pixels, as the canvas's is - else the picture sat half a pixel off and came out soft)
        key = ("pathfx", vector.signature(layers), pw, ph)
        im = self.images.get(key)
        if im is None:
            im = vector.render(layers, pw, ph, k)
            self.keep_image(key, im)
        return im, QRectF(-fw / 2, -fh / 2, fw, fh)

    path_in = None                    # (a 路徑效果's graph being worked out: the outlines of the clip, what its Input gives)

    def run_pathfx(self, e, layers, t, disp, fps=30.0, viewer=False):
        """The outlines a 路徑效果 e makes of `layers`: what flows into its Output node (viewer: in the editor's preview, what flows into
        its 預覽 node instead, when it has one linked)."""
        if self.graph_broken(e):                             # (something is wrong in it: the outlines pass as they came)
            return layers
        graph = nodegraph.flatten(e["graph"])
        out = next((n for n, nd in graph["nodes"].items() if nd["type"] == nodegraph.OUTPUT), None)
        link = next((l["from"] for l in graph["links"] if l["to"] == out), None) if out else None
        if viewer:
            view = next((l["from"] for l in graph["links"] if (graph["nodes"].get(l["to"]) or {}).get("type") == nodegraph.VIEWER), None)
            link = view or link
        if link is None:
            return []
        saved = self.path_in
        self.path_in = layers
        try:
            return self.vector_layers(e, graph, link, t, disp, fps)
        finally:
            self.path_in = saved

    @staticmethod
    def draws_outlines(e, nid, src):
        """Whether node nid of node effect e is drawn from outlines (vector_source): a path node, or the output of a 迴圈區域 that
        outlines go round in (the evaluator of pictures leaves it as it is: nodegraph.zones.unroll)."""
        if src:
            return src.get("kind") == nodegraph.VECTOR
        node = e["graph"]["nodes"].get(nid) or nodegraph.flatten(e["graph"])["nodes"].get(nid)
        return node is not None and node.get("type") == nodegraph.FILTER and node.get("ref") == nodegraph.LOOP_OUT

    def vector_source(self, e, nid, src, t, disp, unit=1.0, fps=30.0):
        """(picture, the source to place it by) of a vector node of a node effect: its outlines drawn over the whole clip at `unit`
        render px per canvas px (a few thousand px at most)."""
        given = tuple((k, im.cacheKey()) for k, (im, _s) in self.pics.items() if k[0] == id(e))
        drawn = self.taking is not None and self.taking.drawing and nodegraph.cuts_picture(e["graph"])     # (a missing picture is said then only)
        return self.once(("vector", id(e), nid, t, tuple(disp), unit, fps, given, drawn), lambda: self._vector_source(e, nid, t, disp, unit, fps))

    def _vector_source(self, e, nid, t, disp, unit, fps):
        graph = nodegraph.flatten(e["graph"])
        layers = self.vector_layers(e, graph, nid, t, disp, fps)
        k = min(max(unit, 1e-3), MAX_VECTOR_PX / max(disp[0], disp[1], 1.0))
        pw, ph = max(1, round(disp[0] * k)), max(1, round(disp[1] * k))
        key = ("vector", vector.signature(layers), pw, ph)
        im = self.images.get(key)
        if im is None:
            im = vector.render(layers, pw, ph, k)
            if all(still for k_, (_im, still) in self.pics.items() if k_[0] == id(e)):      # (one of a picture that is another every frame is not asked for again)
                self.keep_image(key, im)
        return im, {"cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0, "rotation": 0.0}

    def drop_pictures(self, e):
        """The pictures effect e's path nodes took are done with (PicturesTaken)."""
        for k in [k for k in self.pics if k[0] == id(e)]:
            del self.pics[k]
        if self.taking is not None and self.taking.e is e:
            self.taking = self.taking.outer

    def keep_image(self, key, im):
        """images[key] = im, the ones longest unused dropped past IMAGE_FILES of them or IMAGE_CACHE_BYTES of
        pixels (a count alone dropped a compound's 60 pictures at every frame, each decoded again)."""
        tally = self.images_bytes                     # (kept as pictures come and go, and as a Mips decodes another level: adding
        #                                               up all of them for each picture kept was 0.2 ms, ten times a frame)

        def counted(v, sign):
            if isinstance(v, Mips):
                v.tally = tally if sign > 0 else None
                tally[0] += sign * v.bytes
            else:
                tally[0] += sign * v.sizeInBytes()
        was = self.images.pop(key, None)
        if was is not None:
            counted(was, -1)
        self.images[key] = im
        counted(im, 1)
        self.images_now.add(key)
        self.fit_images()

    def let_go(self, key):
        """Forget picture `key` now (whoever draws it still holds it)."""
        v = self.images.pop(key, None)
        if v is None:
            return
        if isinstance(v, Mips):
            v.tally = None
            self.images_bytes[0] -= v.bytes
        else:
            self.images_bytes[0] -= v.sizeInBytes()

    def fit_images(self):
        """Drop pictures until the cache is within IMAGE_FILES and IMAGE_CACHE_BYTES. First the levels of a picture file
        that have not been drawn for two frames while another of its levels has (one that was zoomed into for a moment
        kept its whole 50 MB beside the level drawn, and others drawn every frame were dropped for it and decoded
        again); then the pictures longest unused - those the frame before drew only past IMAGES_OVER times the budget
        (they are most likely drawn in this one too, further on: dropped, each was decoded again a moment later), and
        never one this frame has drawn (a frame whose pictures are more than the budget dropped each before the next
        frame and decoded them all again)."""
        tally, images = self.images_bytes, self.images
        if tally[0] > IMAGE_CACHE_BYTES:
            now = self.images_frame
            if self.images_stale is None or self.images_stale[0] != now:
                stale = [(m.used.get(n, 0), key, n) for key, m in images.items() if isinstance(m, Mips) and len(m.levels) > 1
                         for n in m.levels if m.used.get(n, 0) < now - 1 and m.used.get(n, 0) < max(m.used.values(), default=0)]
                stale.sort(key=lambda x: -x[0])
                self.images_stale = (now, stale)
            stale = self.images_stale[1]
            while stale and tally[0] > IMAGE_CACHE_BYTES:
                at, key, n = stale.pop()
                m = images.get(key)
                if isinstance(m, Mips) and len(m.levels) > 1 and m.used.get(n, 0) == at:
                    m.drop(n)
        while len(images) > 1 and (len(images) > IMAGE_FILES or tally[0] > IMAGE_CACHE_BYTES):
            oldest = next(iter(images))
            if oldest in self.images_now:
                break
            if oldest in self.images_before and len(images) <= IMAGE_FILES and tally[0] <= IMAGE_CACHE_BYTES * IMAGES_OVER:
                break
            v = images.pop(oldest)
            if isinstance(v, Mips):
                v.tally = None
                tally[0] -= v.bytes
            else:
                tally[0] -= v.sizeInBytes()

    def image(self, path, w, h):
        """The image at the smallest mip level at least w x h; the painter scales it the rest
        of the way (less than 2x, so bilinear stays clean). Decoding and smooth scaling happen
        once per file: animated sizes (zooming compounds) used to redo them every frame.
        An SVG is drawn afresh at the next step (raster_side) at or above the size asked for, so it
        stays sharp however far it is zoomed."""
        if svgimage.is_svg(path):
            side = raster_side(w, h)
            key = (path, kept_side(side, 1))
            im = self.images.get(key)
            if im is None:
                try:
                    sw, sh = svgimage.size(path)
                    k = side / max(sw, sh)
                    im = svgimage.raster(path, sw * k, sh * k)
                except ValueError:
                    im = QImage(1, 1, QImage.Format_ARGB32_Premultiplied)
                    im.fill(QColor(255, 0, 255))
                    upright.got(path, None)
                self.keep_image(key, im)
            return im
        levels = self.images.pop(path, None)
        now = self.images_frame
        if levels is not None:
            self.images[path] = levels                # (used last: the one longest unused goes first)
            self.images_now.add(path)
            if levels.needs_file(w, h):
                # shown bigger than the levels it has (the whole of a big picture is not kept beside a smaller level): the file
                # is decoded again, 0.13 s for a 3555 px PNG - six of them growing past a step at the same frame stopped a
                # playing preview for a second. A played frame draws the biggest level it has meanwhile (a little soft, for
                # the few frames the decoding takes on another thread); any other frame waits for the level, as before.
                hurry = self.hurry and STAND_IN and levels.levels
                if self.ahead is None and hurry:
                    self.ahead = Ahead()
                got = self.ahead.take(path, w, h, wait=not hurry) if self.ahead is not None else None
                if got is not None and got.turned == levels.turned and got.sizes == levels.sizes:
                    levels.adopt(got)
                if hurry and levels.needs_file(w, h):
                    self.ahead.want(path, w, h, 0, sure=True)
                    self.stood_in = True
                    return levels.nearest(now)
        else:
            levels = self.ahead.take(path, w, h, any_level=True) if self.ahead is not None else None     # (decoded ahead: look_ahead)
            if levels is not None and levels.needs_file(w, h) and not (self.hurry and STAND_IN and levels.levels):
                levels = None                         # (made for a smaller size than it is drawn at: decoded here, as before)
            elif levels is not None and levels.level_for(w, h) not in levels.levels and levels.partial:
                levels = None                         # (a JPEG made bigger than asked: one read at its size is another picture than one made smaller)
            if levels is None:
                levels = Mips(path)
            self.keep_image(path, levels)
            if levels.levels and levels.needs_file(w, h):     # (a playing frame: the smaller one it has for now, as above)
                self.ahead.want(path, w, h, 0, sure=True)
                self.stood_in = True
                return levels.nearest(now)
        im = levels.at(w, h, now)
        if levels.broken:
            upright.got(path, None)
            self.file_sizes.pop(path, None)
        else:
            self.file_sizes[path] = (levels.sizes, levels.stamp)
        if self.images_bytes[0] > IMAGE_CACHE_BYTES:      # (it made another level)
            self.fit_images()
        if self.images_bytes[0] > IMAGES_MOST:
            # (a frame of hundreds of big pictures: what it draws is never dropped above, and it took all the memory there is. Those kept
            #  stay, and this one is decoded for each frame: the longest unused going instead, every one would be, every time)
            self.let_go(path)
        return im

    def has_picture(self, path, w, h):
        """Whether picture file path is ready to be drawn at w x h px (look_ahead)."""
        return path in self.images

    def look_ahead(self, tracks, W, H, fps, t_us, ppu, depth=0):
        """The pictures the image clips of a level will ask for within AHEAD_US of t_us - and those showing now, after a
        jump - are decoded on other threads meanwhile (Ahead). Only in a view whose clips are never written into
        (shared_copy: the preview's): what to look for is kept by level and second. The size a picture will be asked
        for at is worked out as gl_clip does at the clip's first moment; a clip that turns out to ask for another
        (one that grows from nothing, an expression) decodes its picture itself, as before.

        A group about to begin is looked into as well, as it will be at its first moment (a project whose every part is
        a group that begins with twenty pictures: none of them was known before the frame that drew them all - two
        seconds of decoding in that frame)."""
        sec = int(t_us // US)
        key = ("ahead", id(tracks), sec)
        got = self._facts.get(key)
        if got is None or got[0] is not tracks:
            found = []
            near = {i: track for s in range(AHEAD_FAR_US // US + 1) for i, track in self.tracks_near(tracks, t_us + s * US)}
            for track in near.values():
                if track["kind"] == "audio" or transitions.FLAG in track or not project.visible(track, self.level):
                    continue
                for c in track["clips"]:
                    if c.get("expr") or c.get("links") or not (c["start_us"] < sec * US + US + AHEAD_FAR_US
                                                              and c["start_us"] + c["duration_us"] > sec * US):
                        continue
                    if c["type"] == "image" and not c.get("asset") and not c.get("viz") and not c.get("obs"):
                        path = (c.get("media") or {}).get("path")
                        if path and path not in self.missing and not svgimage.is_svg(path):
                            found.append((c["start_us"], c["start_us"] + c["duration_us"], upright.picture(c["media"], path), c))
                    elif c["type"] == "group" and c.get("tracks") and depth < AHEAD_DEPTH and not c.get("speed_curve") \
                            and project.speed(c) == 1 and project.frozen(c) is None:
                        found.append((c["start_us"], c["start_us"] + c["duration_us"], None, c))
            if len(self._facts) > 20000:
                self._facts.clear()
            got = self._facts[key] = (tracks, found)
        if not got[1]:
            return
        images = self.images
        for start, end, path, c in got[1]:
            if start - t_us > AHEAD_FAR_US or end <= t_us or (path is None and start <= t_us) or (path is not None and path in images):
                continue                         # (a group that shows looks ahead itself when it is drawn)
            t = project.stepped(c, max(0, t_us - start))
            tf = c.get("transform") or {}
            sx = curves.value(tf.get("scale", 1.0), t)
            sy = curves.value(tf.get("scale_y", tf.get("scale", 1.0)), t)
            if path is None:                     # its clips as they are when it begins, that long from now
                self.look_ahead(c["tracks"], W, H, fps, project.source_time(c, 0) - (start - t_us),
                                max(abs(sx), abs(sy), 0.01) * ppu, depth + 1)
                continue
            if not sx or not sy or curves.value(tf.get("opacity", 1.0), t) <= 0:      # (nothing of it is drawn, as it is then)
                continue
            if self.ahead is None:
                self.ahead = Ahead()
            bw, bh = project.picture_size(c, W, H, t=t)
            pl = c.get("place") or {}
            w, h = bw * abs(sx) * ppu * pl.get("w", 1.0), bh * abs(sy) * ppu * pl.get("h", 1.0)
            if self.has_picture(path, w, h):
                continue
            self.ahead.want(path, w, h,
                            max(0.0, (start - t_us) * fps / US), far=start - t_us > AHEAD_US)

    def text(self, spec, scale, canvas_h):
        """textlayout image at `scale` px per layout px; its centre is the text box centre."""
        return self._text(spec, scale, canvas_h, False)

    def text_part(self, spec, scale, canvas_h):
        """(picture, (w, h), (x, y)): the drawn part of text()'s image - what is not empty, TEXT_PART_PAD px more on every
        side - the size of the whole image and where the part lies in it. The room textlayout leaves for a slant, the line
        height and shadows is mostly empty (a big title: two thirds of 268 MB), and that much less is kept, converted
        and sent to the card."""
        return self._text(spec, scale, canvas_h, True)

    def _text(self, spec, scale, canvas_h, part):
        key = (json.dumps(spec, sort_keys=True, default=str), round(scale, 3), canvas_h, fonts.map_key(), part)
        got = self.texts.get(key)
        self.texts_now.add(key)
        if got is None:
            im = textlayout.render(spec, scale, canvas_h)
            whole, at = im.size, (0, 0)
            if part:
                box = im.getbbox() or (0, 0, 1, 1)
                p = TEXT_PART_PAD
                box = (max(0, box[0] - p), max(0, box[1] - p), min(im.width, box[2] + p), min(im.height, box[3] + p))
                im, at = im.crop(box), box[:2]
            pic = QImage(ImageQt(im)).convertToFormat(QImage.Format_ARGB32_Premultiplied)
            got = self.texts[key] = (pic, whole, at)
            self.text_bytes += pic.sizeInBytes()
            # the oldest goes first, but not one this frame has used: two big titles that together are over the
            # limit took turns pushing each other out, and both were drawn again every frame (a 5030 px wide
            # canvas with two 14000 x 4800 titles: ~4 s a frame instead of nothing)
            old = (k for k in list(self.texts) if k not in self.texts_now)
            while self.text_bytes > TEXT_CACHE_BYTES or len(self.texts) > self.cache_limit:
                gone = next(old, None)
                if gone is None:
                    break
                self.text_bytes -= self.texts.pop(gone)[0].sizeInBytes()
        return got if part else got[0]

    def text_rects(self, spec, rs, canvas_h, k_size):
        """(picture, bw, bh, rect) of a text clip's words drawn at rs px per canvas px and shown k_size times as big: the
        size of the whole text picture in clip units (what its effects and masks are placed in) and where the drawn part
        (text_part) goes in the frame centred on the clip's origin."""
        pic, (w, h), (x, y) = self.text_part(spec, rs, canvas_h)
        k = k_size / rs
        bw, bh = w * k, h * k
        return pic, bw, bh, QRectF(-bw / 2 + x * k, -bh / 2 + y * k, pic.width() * k, pic.height() * k)

    def text_disp(self, spec, canvas_h, pic_size, k_size):
        """The size a text's mask and effect ranges are placed in at scale 1 (canvas px), as
        textlayout.picture_size says: its 文字框 when it has one, else pic_size (what is drawn,
        margin included)."""
        if not textlayout.boxed(spec):
            return pic_size
        key = (json.dumps(spec, sort_keys=True, default=str), canvas_h, fonts.map_key())
        if key not in self.frames:
            self._remember(self.frames, key, textlayout.frame_size(spec, canvas_h))
        fw, fh = self.frames[key]
        return fw * k_size, fh * k_size

    STILL_MAX_PX = 4096

    def still_key(self, comp, k):
        """What a static compound's kept picture is found by: all that shows in it. Its layers (with what they show), and what
        they only name: the compounds that cut them or that their effects read, the global parameters (rack.py) they follow as
        they are now, which of their files are not there, the 字體對應."""
        text = json.dumps(comp["tracks"], sort_keys=True, default=str)
        named, reads = [], []
        if '"compound_id"' in text or self.names:
            self._still_reads(comp["tracks"], named, reads, set())
        live = [livepicture.picture({"obs": x}, getattr(self, "gl", None)).cacheKey() for x in livepicture.asked([*comp["tracks"], *(t for x in named for t in x["tracks"])])] \
            if '"obs"' in text or named else []
        named = [json.dumps(x, sort_keys=True, default=str) for x in named]
        return (text, comp["width"], comp["height"], round(k, 4), tuple(named), self._rack_read(reads),
                tuple(m for m in sorted(self.missing) if any(json.dumps(m)[1:-1] in x for x in (text, *named))), fonts.map_key(), *live)

    def _still_reads(self, tracks, named, reads, seen):
        """Into named: the compounds the clips of tracks (and of what they show) use as masks and effect sources, those of them
        too. Into reads: what of the clips may name a global parameter."""
        for tr_ in project.all_tracks(tracks):
            for c in tr_["clips"]:
                reads += [x for x in (c.get("expr"), c.get("links")) if x]
                reads += [e for e in c.get("effects") or () if e.get("graph")]
                for h in project.compound_holders(c):
                    kid = h["compound_id"]
                    comp = c.get("compound") if h is c else self.compounds.get(kid)
                    if comp is None or h is c and project.is_group(c):         # (a group's tracks are among all_tracks)
                        continue
                    if h is c:                                                  # (its content is in the layers' own text)
                        if ("in", id(comp)) not in seen:
                            seen.add(("in", id(comp)))
                            self._still_reads(comp["tracks"], named, reads, seen)
                    elif kid not in seen:
                        seen.add(kid)
                        named.append(comp)
                        self._still_reads(comp["tracks"], named, reads, seen)

    def _rack_read(self, reads):
        """The global parameters named in reads (_still_reads), with what they are now."""
        if not reads or not self.names:
            return ()
        text = json.dumps(reads, sort_keys=True, default=str)
        typed = getattr(self.names, "typed", {})
        return tuple((n, json.dumps((v, typed.get(n)), default=str)) for n, v in sorted(self.names.items())
                     if n in text and re.search(rf"(?<![A-Za-z0-9_]){re.escape(n)}(?![A-Za-z0-9_])", text))

    def still(self, comp, k, fps):
        """A static compound's picture at k px per compound unit (rounded up to a few steps,
        at most STILL_MAX_PX on its long side): drawn once, then reused while it is unchanged."""
        cw, ch = comp["width"], comp["height"]
        k = min(quantize(k), self.STILL_MAX_PX / max(cw, ch))
        key = self.still_key(comp, k)
        im = self.stills.get(key)
        if im is None:
            im = QImage(max(1, math.ceil(cw * k)), max(1, math.ceil(ch * k)), QImage.Format_ARGB32_Premultiplied)
            im.fill(Qt.transparent)
            lp = QPainter(im)
            frame, self.frame = self.frame, None
            try:
                lp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
                lp.scale(k, k)
                self.draw_tracks(lp, comp["tracks"], cw, ch, fps, 0, k)
            finally:
                self.frame = frame
                lp.end()
            if len(self.stills) >= 24:
                self.stills.pop(next(iter(self.stills)))
            self.stills[key] = im
        return im

    TINT_FIELDS = ("color", "stroke_color")

    def tint_of(self, c, t):
        """(parameters, fill colour, outline colour) of shape clip c at clip time t when nothing of the shape changes in
        time but those two colours - plain colours on an outline shape, no end marks, dashes, 邊緣淡出 or 路徑效果 - else None.
        The parameters are assets.at()'s at any time (the colours in them are not to be read); the colours are as at()
        gives them for t (#rrggbb[aa]). Such a shape is drawn from one picture of where its fill and its outline are
        (tint_picture), coloured as it is drawn: a row of tiles flashing was a new SVG read, drawn and sent to the card
        for every tile of every frame."""
        p = c["asset"]
        got = self._tints.get(id(p))
        if got is None or got[0] is not p:
            if len(self._tints) > 60000:
                self._tints.clear()
            info = None
            m = assets._migrate(p)
            moving = [f for f, v in m.items() if curves.is_animated(v)]
            if moving and all(f in self.TINT_FIELDS for f in moving) and m.get("family") in assets.OUTLINE_FAMILIES:
                q = assets.at(m, 0)
                if q.get("fill_type", "solid") == "solid" and q.get("stroke_type", "solid") == "solid" and not assets.has_marks(q) \
                        and not assets.fade_distance(q) and all(f in assets.fields_of(q["family"]) for f in moving) \
                        and not (assets.stroked(q) and dashes.of(q)):     # (a dashed outline: the SVG reader's own rounding is 3 levels off there)
                    info = (q, m)
            got = self._tints[id(p)] = (p, info)
        if got[1] is None or any(e.get("filter") == project.PATH_FILTER for e in c.get("effects") or ()):
            return None
        q, m = got[1]
        fill, line = (assets.hex_of(assets.clean(f, curves.value(m[f], t))) if curves.is_animated(m.get(f)) else q.get(f)
                      for f in self.TINT_FIELDS)
        return q, fill, line

    def tint_picture(self, q, w, h):
        """A shape's fill and outline as coverage, for about w x h px (the size asset() draws it at): an RGBA8888 picture whose
        red is how much of each pixel the fill covers, whose green how much the outline does (each drawn white by
        itself, as asset() draws them in their colours one over the other) and whose blue is the two multiplied."""
        side = raster_side(w, h)
        kept = self._tints.get(id(q))
        if kept is None or kept[0] is not q:
            white = dict(q, color="#ffffff", stroke_color="#ffffff")
            kept = self._tints[id(q)] = (q, (assets.svg(white, part="fill") if q.get("fill", True) else None,
                                             assets.svg(white, part="stroke") if assets.stroked(q) else None))
        fill, line = kept[1]
        k = side / max(q["w"], q["h"], 1)
        pad = 2 * assets.overflow(q)
        size = ((q["w"] + pad) * k, (q["h"] + pad) * k)
        # a shape shown far smaller one way than the other - a line stretched 100 000 px wide and 25 high - is drawn that
        # way: its picture was a square of 8192 (268 MB, of which 25 rows' worth showed; six of them were more than the
        # pictures kept, and each was drawn again for every frame: 1 - 3 s a frame). The side it is squeezed along is drawn
        # at twice the step it shows at, when the square's is TINT_SQUEEZED times that or more; the card stretches the
        # picture over the shape's frame either way.
        most = min(1.0, svgimage.MAX_PX / max(size[0], size[1], 1))
        drawn = [size[0] * most, size[1] * most]
        squeezed = False
        for i, (shown, own) in enumerate(((w, q["w"]), (h, q["h"]))):
            enough = 2 * raster_side(shown * (1 + pad / max(own, 1)), 1)
            if drawn[i] >= TINT_SQUEEZED * enough:
                drawn[i], squeezed = enough, True
        key = ("tint", fill, line, kept_side(side, max(q["w"], q["h"]), pad), (drawn[0], drawn[1]) if squeezed else None)
        im = self.images.get(key)
        if im is None:
            if squeezed:
                size = drawn
            parts = [svgimage.raster_text(text, *size) if text else None for text in (fill, line)]
            first = next((x for x in parts if x is not None), None)
            if first is None:                                # (neither: nothing of it shows)
                im = QImage(1, 1, QImage.Format_RGBA8888)
                im.fill(QColor(0, 0, 0, 255))
            else:
                im = coverage_picture(*parts)
            self.keep_image(key, im)
        return im

    def tint_colour(self, c, line=False):
        """Colour c (#rrggbb[aa], as assets.at gives it) as the SVG reader paints a fill with it (line: an outline): (r, g, b, a)
        premultiplied, 0 - 1 in steps of 1 / 255. Read from a tiny SVG drawn the way the shape's is: its rounding of a
        see-through colour is its own (a painter filling with the same colour is a level off for two colours in three)."""
        got = self._tint_colours.get((c, line))
        if got is None:
            rgb, op = assets._alpha(c)
            name = "stroke" if line else "fill"
            paint = f'{name}="{rgb}"' + (f' {name}-opacity="{op:.3f}"' if op < 1 else "")
            body = f'<path d="M-4 1 H6" fill="none" {paint} stroke-width="20"/>' if line else f'<rect width="2" height="2" {paint}/>'
            px = svgimage.raster_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="2" height="2" viewBox="0 0 2 2">{body}</svg>', 2, 2)
            b, g, r, a = bytes(px.constBits())[:4]
            if len(self._tint_colours) > 20000:
                self._tint_colours.clear()
            got = self._tint_colours[(c, line)] = (r / 255.0, g / 255.0, b / 255.0, a / 255.0)
        return got

    def _remember(self, cache, key, value):
        if len(cache) >= self.cache_limit:
            cache.pop(next(iter(cache)))
        cache[key] = value

    # -- compound masks ---------------------------------------------------------------------------
    MATTE_MAX_PX = 2048

    def begin(self, view):
        """Take what a frame of view needs besides its tracks."""
        if view is not self._facts_of:                       # (what is worked out once for a view: _has_camera_clips)
            self._facts_of, self._facts = view, {}
        self.trust = bool(view.get("shared_copy"))
        self.compounds = view.get("compounds") or {}
        self.texts_now = set()
        self.images_before, self.images_now = self.images_now, set()
        self.images_frame += 1
        self.stood_in = False
        if self.ahead is not None:
            self.ahead.tick()
        self._shown = {}
        self.matte_preview = view.get("matte_preview")
        self.want_thumbs = set(view.get("thumbs") or ()) if view.get("editing") else set()
        self.thumbs = {}
        self.editing = bool(view.get("editing"))            # (the editor's preview: a node effect shows the node picked with 預覽)
        self.selected = set(view.get("selected") or ())     # (the clips picked on the timeline: an 空物體 shows while it is)
        if self.trust:                                       # (every track of the level, each frame: once for a view that stays as it is)
            if "level" not in self._facts:
                self._facts["level"] = project.level_tracks(view)
            self.level = self._facts["level"]
        else:
            self.level = project.level_tracks(view)
        self.missing = frozenset(view.get("missing") or ())
        self.canvas_h = view.get("height") or 1080          # (a text node's size is in px of a 1080-high canvas, as a text clip's)

    def lost(self, m):
        """Whether the file of media m is known not to be there. In an export not of a picture given to a component: its clip is empty then."""
        return m["path"] in self.missing and not m.get("given")

    def lost_picture(self, w, h):
        """What the preview and an export show for a picture or video whose file is not there:
        the picture drawn for it (LOST_PICTURE), whole, on black where the shapes differ,
        about w x h px."""
        k = min(1.0, 1280 / max(w, h, 1))
        w, h = max(8, round(w * k)), max(8, round(h * k))
        im = self._lost.get((w, h))
        if im is None:
            im = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
            drawn = QImage(LOST_PICTURE)
            im.fill(QColor("#000000" if not drawn.isNull() else "#5a0000"))     # (plain red without it)
            if not drawn.isNull():
                drawn = drawn.scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                p = QPainter(im)
                p.drawImage((w - drawn.width()) // 2, (h - drawn.height()) // 2, drawn)
                p.end()
            if len(self._lost) > 32:
                self._lost.clear()
            self._lost[(w, h)] = im
        return im

    track_ctx = None                    # (tracks, W, H, time) of the level being drawn: what 軌道 sources read

    def viz_picture(self, c, t, tw, th):
        """An Audio Visualizer clip's picture (viz.py) at clip time t, tw x th pixels."""
        if self._probe is None and self.cache_dir:
            self._probe = viz.Probe(self.cache_dir)
        tracks = self.track_ctx[0] if self.track_ctx else None
        return viz.paint(c["viz"], self._probe, c, t, max(1, round(tw)), max(1, round(th)), c["media"]["height"],
                         self.compounds, tracks)

    def matte_compound(self, mask, t=0):
        """What a picture mask cuts with: the compound of a compound mask, or for an image mask
        {image, width, height}; None when it is not one, has none (chosen, deleted, a file that
        is gone) or that compound is being drawn as a mask already."""
        kind = curves.value(mask.get("kind"), t) if mask else None
        if kind == masks.PATH:                           # 路徑: the path drawn as a picture over the mask's frame
            paths = curves.value(mask.get("paths"), t)
            w, h = mask.get("pth_w") or 1000, mask.get("pth_h") or 1000
            hair = mask.get("hair") if curves.on(mask.get("hair_on", True), t) else None          # (髮絲: the soft fringe AI 去背 made)
            return {"path": paths or [], "width": w, "height": h, "hair": hair,
                    "feather": max(0.0, curves.value(mask.get("feather", 0.0), t))} if paths else None
        if kind == "image":
            path, w, h = mask.get("image"), mask.get("img_w"), mask.get("img_h")
            return {"image": upright.picture(mask, path), "width": w, "height": h} if path and w and h else None
        if kind == "video":
            path, w, h = mask.get("video"), mask.get("vid_w"), mask.get("vid_h")
            return ({"video": upright.picture(mask, path), "width": w, "height": h, "duration_us": mask.get("vid_dur") or 0}
                    if path and w and h else None)
        if kind == "track":                              # 軌道: that track of this level, at this moment
            tracks, W, H, t_us = self.track_ctx or ((), 0, 0, 0)
            tid, cid = mask.get("track_id"), mask.get("clip_id")
            if cid:                                      # 用路徑當遮罩: that one clip, wherever it went
                track = next((x for x in project.all_tracks(tracks) if any(k["id"] == cid for k in x["clips"])), None)
                track = track and dict(track, clips=[k for k in track["clips"] if k["id"] == cid])
            else:
                track = next((x for x in project.all_tracks(tracks) if x["id"] == tid), None)
            if track is None or "track:" + str(tid) in self._matting or not W:
                return None
            track = dict(track, reference=False)               # (a 參考 track cuts in an export too: it is not drawn, not left out)
            return {"width": W, "height": H, "tracks": [track], "level_t": t_us, "track_id": tid}
        if kind != "compound":
            return None
        kid = mask.get("compound_id")
        comp = None if kid in self._matting else self.compounds.get(kid)
        if comp is not None and comp.get("static") and mask.get("static_live"):          # 讀取時間: drawn afresh at its own time, as a compound
            at = int(max(0, t + mask.get("t_off", 0)))
            comp = dict(comp, static=False, duration_us=max(comp.get("duration_us") or 0, at + US),
                        tracks=components._stretch(comp["tracks"], at + curves.US))
        return comp

    def clip_mask(self, c, t):
        """The mask that cuts clip c now (None: none, off, or a picture mask without its picture)."""
        m = project.active_mask(c)
        if m and curves.value(m.get("kind"), t) in ("compound", "image", "video", "track", masks.PATH) and self.matte_compound(m, t) is None:
            return None
        return m

    def matte_k(self, mask, t, disp, comp, world):
        """Px per compound unit for a mask's compound to be as sharp as it shows through world."""
        kd = math.sqrt(abs(world.determinant())) or 1.0
        return max(curves.value(mask.get("w", 1.0), t) * disp[0], 1.0) * kd / comp["width"]

    def matte_image(self, mask, comp, t, k, fps):
        frame, self.frame = self.frame, None               # (a picture of its own: all of it)
        try:
            return self._matte_image(mask, comp, t, k, fps)
        finally:
            self.frame = frame

    def _matte_image(self, mask, comp, t, k, fps):
        """A mask's compound drawn at k px per compound unit: a static one's still, else its
        frame at clip time t + t_off (held at its first / last frame); an image mask's picture;
        a video mask's frame at clip time t + t_off (a white one while it cannot be had)."""
        if comp.get("image"):
            return self.image(comp["image"], comp["width"] * k, comp["height"] * k)
        if comp.get("path") is not None:
            k = min(k, self.MATTE_MAX_PX / max(comp["width"], comp["height"]))
            return masks.path_picture(comp["path"], math.ceil(comp["width"] * k), math.ceil(comp["height"] * k),
                                      comp["feather"], comp.get("hair"))
        if comp.get("video"):
            w, h = max(1, round(comp["width"] * k)), max(1, round(comp["height"] * k))
            pic = self.video_image(comp["video"], matte_time(comp, t + mask.get("t_off", 0), fps), w, h)
            if pic is None:
                pic = QImage(1, 1, QImage.Format_ARGB32_Premultiplied)
                pic.fill(QColor("white"))
            return pic
        if comp.get("level_t") is not None:              # 軌道: the track drawn alone, at the level's moment
            key = "track:" + str(comp["track_id"])
            self._matting.add(key)
            ok, self._matte_ok = self._matte_ok, matte_ids(comp["tracks"])
            try:
                cw, ch = comp["width"], comp["height"]
                k = min(k, self.MATTE_MAX_PX / max(cw, ch))
                im = QImage(max(1, math.ceil(cw * k)), max(1, math.ceil(ch * k)), QImage.Format_ARGB32_Premultiplied)
                im.fill(Qt.transparent)
                lp = QPainter(im)
                try:  # (an error with a painter still on its picture: Qt crashes when the picture goes)
                    lp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
                    lp.scale(k, k)
                    self.draw_tracks(lp, comp["tracks"], cw, ch, fps, comp["level_t"], k)
                finally:
                    lp.end()
                return im
            finally:
                self._matting.discard(key)
                self._matte_ok = ok
        kid = mask.get("compound_id")
        self._matting.add(kid)
        try:
            if comp.get("static"):
                return self.still(comp, k, fps)
            cw, ch = comp["width"], comp["height"]
            k = min(k, self.MATTE_MAX_PX / max(cw, ch))
            im = QImage(max(1, math.ceil(cw * k)), max(1, math.ceil(ch * k)), QImage.Format_ARGB32_Premultiplied)
            im.fill(Qt.transparent)
            lp = QPainter(im)
            try:
                lp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
                lp.scale(k, k)
                self.draw_tracks(lp, comp["tracks"], cw, ch, fps, matte_time(comp, t + mask.get("t_off", 0), fps), k)
            finally:
                lp.end()
            return im
        finally:
            self._matting.discard(kid)

    def mask_coverage(self, mask, t, disp, wt, W, H, fps):
        """coverage() of any mask, compound masks included."""
        comp = self.matte_compound(mask, t)
        if comp is None:
            return coverage(mask, t, disp, wt, W, H, curves.value(mask.get("feather", 0.0), t))
        img = self.matte_image(mask, comp, t, self.matte_k(mask, t, disp, comp, wt), fps)
        return matte_coverage(mask, t, disp, wt, W, H, img)

    def draw_matte_ghost(self, p, mask, t, disp, fps, opacity):
        """A compound mask's picture over the clip (p: in the clip's own space), to place it."""
        comp = self.matte_compound(mask, t)
        if comp is None:
            return
        img = self.matte_image(mask, comp, t, self.matte_k(mask, t, disp, comp, p.worldTransform()), fps)
        v = lambda k, d: curves.value(mask.get(k, d), t)
        w, h = v("w", 1.0) * disp[0], v("h", 1.0) * disp[1]
        p.save()
        p.setClipping(False)
        p.setOpacity(opacity)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.translate(v("cx", 0.0) * disp[0] / 2, -v("cy", 0.0) * disp[1] / 2)
        p.rotate(v("rotation", 0.0))
        p.drawImage(QRectF(-w / 2, -h / 2, w, h), img)
        p.restore()

    # -- frames -----------------------------------------------------------------------------------
    def close(self):
        """Done with, of a renderer made for one job (glrender.py's holds a context)."""
        if self.ahead is not None:
            self.ahead.close()

    @textvars.at_view_rate
    def render(self, view, frame, width, height, alpha=False, margin=0.0, region=None):
        """RGB frame `frame` of a project-like view, drawn at width x height; on a transparent
        background instead of black with alpha (transparent exports). margin: the picture is
        given that fraction of width / height more on every side, the canvas in the middle
        (what lies outside the canvas, for the preview). region: (left, top, right, bottom) as fractions of the canvas
        (0 - 1 is the canvas): only that part is drawn, at the canvas's width x height scale (a canvas too big to be drawn
        whole; its text "rect" says where it is).
        view["clear_under"] (the editor looking inside a compound): drawn on a clear background, as the compound is
        where a clip shows it - nothing for 套用至背景 to work on where it is empty - and only then laid over black."""
        full_w, full_h, tx, ty, rect = frame_geometry(width, height, margin, region)
        self.root = view
        clear = alpha or view.get("clear_under")
        img = QImage(full_w, full_h, QImage.Format_ARGB32_Premultiplied)
        if region:
            img.setText("rect", repr(rect))
        img.fill(Qt.transparent if clear else QColor("black"))
        p = QPainter(img)
        try:                                     # (an error with the painter still on img: Qt crashes the program when img goes)
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            p.translate(tx, ty)
            p.scale(width / view["width"], height / view["height"])
            self.begin(view)
            self.names = rack.values(view, frame / view["fps"] * US)
            self.frame = self.frame_of(view, full_w, full_h, tx, ty, width, height)
            self.draw_tracks(p, view["tracks"], view["width"], view["height"], view["fps"],
                             frame / view["fps"] * US, width / view["width"], view.get("camera"))
            if clear and not alpha:
                p.resetTransform()
                p.setCompositionMode(QPainter.CompositionMode_DestinationOver)
                p.fillRect(img.rect(), QColor("black"))
        finally:
            p.end()
        return img

    @staticmethod
    def frame_of(view, full_w, full_h, tx, ty, width, height):
        """self.frame of a picture full_w x full_h with the canvas (width x height) at tx, ty. view["own_frame"]: the part drawn
        is a frame of its own (svgout.draw_part)."""
        if view.get("own_frame") or (full_w, full_h) == (width, height):
            return None
        return (full_w, full_h), QRectF(tx, ty, width, height)

    @contextlib.contextmanager
    def framed(self, eng, can, w, h, t, disp, world, unit):
        """A filter or a node graph is about to run on eng over a picture of w x h px (world: from the clip's space to it; unit of its
        px to a canvas px): gives (world, w, h) of the frame its uv, 0 - 1, goes over. That is the picture - but when the preview
        draws more than the canvas, or a part of it (self.frame), where the canvas is in it: a length, a pattern, a wave, a split
        falls then as it does in the export. can: whether it can work so (not fx.by_place)."""
        kept = eng.overscan, eng.place
        space = world, w, h
        eng.overscan = None                      # (a compound drawn as a source of a node graph: that graph's own reach is not its effects')
        if can and self.frame is not None and self.frame[0] == (w, h):
            at = self.frame[1]
            ov = (at.width() / w, at.height() / h, at.x() / w, at.y() / h)
            eng.overscan = (ov, ov)
            space = world * QTransform.fromTranslate(-at.x(), -at.y()), at.width(), at.height()
        eng.place = fx.place_of(source_map({}, t, disp, *space), disp, (space[1] / unit, space[2] / unit) if unit > 1e-9 else None)    # (the clip's own frame: its centre, its box)
        try:
            yield space
        finally:
            eng.overscan, eng.place = kept

    def missed(self, c, exc):
        """Clip c could not be drawn: nothing of it is there, the others are. In an export a file that cannot be read empties what the clip cuts
        as well (as a mask, as the object that cuts a group): else what is to be hidden would show."""
        if not (isinstance(exc, upright.NotRead) and upright.strict()):
            self.errors.append(f"{c.get('name') or c['type']}: {exc}")
        elif self._matting or self.cutting:
            raise exc
        else:
            self.unread.add(exc.path)

    @contextlib.contextmanager
    def cuts(self):
        self.cutting += 1
        try:
            yield
        finally:
            self.cutting -= 1

    def draw_content(self, p, comp, W, H, fps, t_us, px_per_unit, through=False):
        """A compound's or a group's tracks; a group with its matte on: its bottom track's clips
        cut the clips above them (by their alpha) - with invert, cut them out of them - and are
        drawn too with show; the clips above are left out with body off (顯示主體). through
        (穿透): what p has is under them, not a clear layer."""
        matte = (comp.get("matte") or {}) if comp.get("group") else {}
        if matte.get("boolean"):                              # 布林群組: one path of its shapes, not its clips
            got = boolean_path(comp, t_us, W, H, fps, scale=px_scale(p))
            if got:
                p.fillPath(got[0], vector._qcolor_of(got[1]))
            return
        tracks = project.matte_tracks(comp["tracks"])
        a = project.anchor_of(comp, t_us) if comp.get("group") else None
        shift = (a[1] * W / 2, -a[2] * H / 2) if a else (0.0, 0.0)      # (中心點跟隨最下層物件)
        if not matte.get("on") or len(tracks) < 2 or not isinstance(p.device(), QImage):
            i = next(i for i, t in enumerate(comp["tracks"]) if t is a[0]) + 1 if a else len(comp["tracks"])
            cam = comp.get("camera")
            self.draw_tracks(p, comp["tracks"][:i], W, H, fps, t_us, px_per_unit, cam)
            if a:
                p.save()
                p.translate(*shift)
                self.draw_tracks(p, comp["tracks"][i:], W, H, fps, t_us, px_per_unit, cam)
                p.restore()
            return
        dev = p.device()

        def layer(trs, under=None, moved=False):
            if under is None:
                im = QImage(dev.width(), dev.height(), QImage.Format_ARGB32_Premultiplied)
                im.fill(Qt.transparent)
            else:
                im = under.copy()
            lp = QPainter(im)
            try:
                lp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
                lp.setTransform(p.worldTransform())
                if moved:
                    lp.translate(*shift)
                self.draw_tracks(lp, trs, W, H, fps, t_us, px_per_unit)
            finally:
                lp.end()
            return im
        with self.cuts():
            cut = layer(tracks[:1])
        under = dev.copy().convertToFormat(QImage.Format_ARGB32_Premultiplied) if through else None
        if matte.get("show"):
            if under is None:
                under = cut
            else:
                up = QPainter(under)
                up.drawImage(0, 0, cut)
                up.end()
        if under is None:
            under = layer([])
        out = under
        if matte.get("body", True):
            # as Photoshop's clipping masks: the clips above are drawn on what is under them (the
            # shown mask object), so their blend modes mix with it, and kept where the mask object
            # is (inverted: where it is not)
            above = layer(tracks[1:], under, moved=True)
            out = lerp_images(under, above, cut, invert=bool(matte.get("invert")))
        p.save()
        p.resetTransform()
        if through:
            p.setClipping(False)
            p.setOpacity(1.0)
            p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawImage(0, 0, out)
        p.restore()

    def draw_through(self, p, c, comp, t, fps, opacity, disp, fit, k, W, H):
        """穿透 (as Photoshop's pass-through groups): group c's clips drawn straight on p, so their
        blend modes mix with what is under the group; its opacity and mask fade between that and
        what was there."""
        dev = p.device()
        world = clip_world(c, t, W, H) * p.worldTransform()
        mask = self.clip_mask(c, t)
        fade = opacity < 1 or mask is not None
        before = dev.copy().convertToFormat(QImage.Format_ARGB32_Premultiplied) if fade else None
        a = opacity
        if mask is not None:                             # (before anything is drawn on p: its picture may not be there to read)
            a = opacity * self.mask_coverage(mask, t, disp, world, dev.width(), dev.height(), fps)
        p.save()
        p.setTransform(QTransform(fit, 0, 0, fit, -disp[0] / 2, -disp[1] / 2) * world)
        self.draw_content(p, comp, comp["width"], comp["height"], fps, project.source_time(c, t), k, through=True)
        p.restore()
        if not fade:
            return
        now = dev.copy().convertToFormat(QImage.Format_ARGB32_Premultiplied)
        p.save()
        p.resetTransform()
        p.setClipping(False)
        p.setOpacity(1.0)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawImage(0, 0, lerp_images(before, now, a))
        p.restore()

    def seen(self, p, img):
        """img (a copy of what p's device has) as 套用至背景 and filter clips see it: over what is
        under the compound clip when p draws that 效果穿透 compound's layer (self.outer)."""
        if not (self.outer and self.outer[0] is p):
            return img
        out = self.outer[1].copy()
        q = QPainter(out)
        q.drawImage(0, 0, img)
        q.end()
        return out

    def level_camera(self, cam, tracks, fps, t_us):
        """level_camera() of a level of the view being drawn."""
        return level_camera(cam, tracks, fps, t_us, self.level, self.names, self._has_camera_clips(tracks))

    def matte_split(self, tracks):
        """(project.matte_tracks(tracks), the first of them in a list, the others): the same lists each time in a view whose
        clips are never written into, so that what is kept for a level (tracks_near, _has_camera_clips) is found again."""
        if not self.trust:
            got = project.matte_tracks(tracks)
            return got, got[:1], got[1:]
        got = self._facts.get(("split", id(tracks)))
        if got is None or got[0] is not tracks:
            if len(self._facts) > 20000:
                self._facts.clear()
            shown = project.matte_tracks(tracks)
            got = self._facts[("split", id(tracks))] = (tracks, (shown, shown[:1], shown[1:]))
        return got[1]

    def tracks_near(self, tracks, t_us):
        """[(its number, track)] of the tracks of a level that may show something at t_us, in order: all of them, or - in a
        view whose clips are never written into (shared_copy) - only those with a clip within the second t_us is in
        (kept by second for each level: a level of 500 tracks, each with a clip now and then, was gone through track by
        track for every frame)."""
        if not self.trust or len(tracks) < 24:
            return enumerate(tracks)
        got = self._facts.get(("near", id(tracks)))
        if got is None or got[0] is not tracks:
            if len(self._facts) > 20000:              # (lists made anew for each frame - a group split at its anchor - are never found again)
                self._facts.clear()
            by_s, always = {}, []
            for i, track in enumerate(tracks):
                if track["kind"] == "audio":
                    continue
                # (a clip of hours - KiaseLive's scenes have no end: theirs last a month - is on its track always: entered
                # second by second, 24 of them were 10 s of work and 900 MB for every new view)
                if transitions.FLAG in track or any(c["duration_us"] > NEAR_LONG_US for c in track["clips"]):
                    always.append(i)
                    continue
                for c in track["clips"]:
                    s = c["start_us"]
                    for sec in range(int((s - 1_050_000) // US), int((s + c["duration_us"] + 1_050_000) // US) + 1):   # (a frame either side, down to 1 fps: on_frame rounds to frames)
                        by_s.setdefault(sec, set()).add(i)
            got = self._facts[("near", id(tracks))] = (tracks, by_s, always, {})
        sec = int(t_us // US)
        if sec not in got[1]:
            sec = None                                # (one list for all of those: a live scene goes through them for hours)
        out = got[3].get(sec)
        if out is None:
            out = got[3][sec] = [(i, tracks[i]) for i in sorted(got[1].get(sec, set()).union(got[2]))]
        return out

    def frame_clips(self, clips, t_us, fps):
        """clips_at(clips, t_us, fps) in a view whose clips are never written into (shared_copy): the frames each clip of
        the list starts and ends at (as on_frame rounds them) are worked out once, and the clips showing are found among
        those whole numbers - not by rounding the times of each clip near t_us again for every frame."""
        got = self._frames_of.get(id(clips))
        if got is None or got[0] is not clips or got[1] != fps:
            if len(self._frames_of) > 60000:
                self._frames_of.clear()
            starts = [round(c["start_us"] * fps / US) for c in clips]
            ends = [round((c["start_us"] + c["duration_us"]) * fps / US) for c in clips]
            ordered = all(a <= b for a, b in zip(starts, starts[1:])) and all(a <= b for a, b in zip(ends, ends[1:]))
            got = self._frames_of[id(clips)] = (clips, fps, starts, ends) if ordered else (clips, fps, None, None)
        if got[2] is None:                               # (not in order - an old file: looked through)
            return clips_at(clips, t_us, fps)
        f = round(t_us * fps / US)
        i, j = bisect.bisect_right(got[3], f), bisect.bisect_right(got[2], f)     # (ended by f: before i; not begun by f: from j)
        return clips[i:j] if i < j else ()

    def level_shown(self, tracks, t_us, fps):
        """[(its number, track, its clips showing at t_us)] of the tracks of a level that draw (not sound, not hidden), in
        order; the clips are None for a track with transitions (transitions.shown says what it shows). In a view whose
        clips are never written into, only the tracks that show something, and the answer is kept while the frame is
        drawn: a level is asked about twice or more (flat_content, then the drawing itself)."""
        if not self.trust:
            return [(i, track, None if transitions.FLAG in track else clips_at(track["clips"], t_us, fps))
                    for i, track in self.tracks_near(tracks, t_us) if track["kind"] != "audio" and project.visible(track, self.level)]
        key = (id(tracks), t_us, fps)
        got = self._shown.get(key)
        if got is not None and got[0] is tracks:
            return got[1]
        out = []
        level = self.level
        for i, track in self.tracks_near(tracks, t_us):
            if track["kind"] == "audio" or not project.visible(track, level):
                continue
            if transitions.FLAG in track:
                out.append((i, track, None))
                continue
            clips = self.frame_clips(track["clips"], t_us, fps)
            if clips:
                out.append((i, track, clips))
        self._shown[key] = (tracks, out)                 # (tracks is held: its id is not another list's while this is kept)
        return out

    def _has_camera_clips(self, tracks):
        """camera.has_clips, once for each level of the view being drawn while its tracks keep their clips (each frame
        looked through every clip for it): the preview is given a copy of the project made again for each change."""
        got = self._facts.get(id(tracks))
        if self.trust and got is not None and got[0] is tracks:
            return got[2]
        sig = tuple((id(t["clips"]), len(t["clips"])) for t in tracks)
        if got is None or got[0] is not tracks or got[1] != sig:
            if len(self._facts) > 20000:
                self._facts.clear()
            got = self._facts[id(tracks)] = (tracks, sig, camera.has_clips(tracks))
        return got[2]

    def draw_tracks(self, p, tracks, W, H, fps, t_us, px_per_unit, cam=None):
        """Draw every visible clip at time t_us (us) on a W x H canvas, bottom track first; with a camera (camera.py) as planes in
        space, far to near."""
        outer, self.track_ctx = self.track_ctx, (tracks, W, H, t_us)     # (what a 軌道 source reads)
        try:
            cam = self.level_camera(cam, tracks, fps, t_us)
            if camera.on(cam, t_us) and isinstance(p.device(), QImage):
                self.draw_scene(p, cam, tracks, W, H, fps, t_us, px_per_unit)
            else:
                self._draw_tracks(p, tracks, W, H, fps, t_us, px_per_unit)
        finally:
            self.track_ctx = outer

    def _draw_tracks(self, p, tracks, W, H, fps, t_us, px_per_unit):
        for i, track in enumerate(tracks):
            if track["kind"] == "audio" or not project.visible(track, self.level):
                continue
            # (轉場: inside an overlap the two clips of the junction are one stand-in clip - transitions.shown)
            for c in clips_at(track["clips"], t_us, fps) if transitions.FLAG not in track else transitions.shown(track, t_us, fps, W, H, self.compounds):
                if on_frame(c, t_us, fps) and (not c.get("matte_only") or c["id"] in self._matte_ok):
                    try:
                        now = project.at_switches(c, t_us - c["start_us"])     # (its effects switched by keyframes: which are on)
                        ghost = ghosts.plan(now, t_us, fps) if isinstance(p.device(), QImage) and c.get("effects") else None
                        if ghost:
                            self.draw_ghosts(p, c, ghost, W, H, fps, t_us, px_per_unit)
                            continue
                        times = project.shutter_times(now, t_us, fps) if isinstance(p.device(), QImage) else None
                        if times:
                            self.draw_blurred(p, c, times, W, H, fps, px_per_unit)
                            continue
                        quiet = project.denoise_times(now, t_us, fps) if isinstance(p.device(), QImage) else None
                        if quiet:
                            self.draw_denoised(p, c, *quiet, W, H, fps, px_per_unit)
                            continue
                        c = propexpr.at(c, t_us - c["start_us"], self.names)
                        if c["type"] == "filter":
                            self.draw_filter_clip(p, c, W, H, fps, t_us, px_per_unit, tracks[:i])
                        else:
                            self.draw_clip(p, c, W, H, fps, t_us, px_per_unit)
                    except Exception as exc:          # one bad clip must not blank the preview
                        self.missed(c, exc)

    def draw_scene(self, p, cam, tracks, W, H, fps, t_us, px_per_unit):
        """draw_tracks with a camera: each clip drawn flat on a layer of its own and the layer put on p through the perspective
        (as glrender.gl_scene)."""
        dev = p.device()
        base = p.worldTransform()
        inv_base, _ = base.inverted()
        items = []
        for i, track in enumerate(tracks):
            if track["kind"] == "audio" or not project.visible(track, self.level):
                continue
            for c in clips_at(track["clips"], t_us, fps) if transitions.FLAG not in track else transitions.shown(track, t_us, fps, W, H, self.compounds):
                if on_frame(c, t_us, fps) and (not c.get("matte_only") or c["id"] in self._matte_ok) and not camera.is_clip(c) and not lights.is_clip(c):
                    c = propexpr.at(c, t_us - c["start_us"], self.names)
                    t = project.stepped(c, t_us - c["start_us"])
                    items.append((1e9 if c["type"] == "filter" else -camera.depth(cam, c.get("transform") or {}, t, W, H, t_us), len(items), c, i, t))
        for _d, _n, c, i, t in sorted(items, key=lambda it: it[:2]):
            try:
                if c["type"] == "filter":
                    self.draw_filter_clip(p, c, W, H, fps, t_us, px_per_unit, tracks[:i])
                    continue
                q, d = camera.plane(cam, c.get("transform") or {}, t, W, H, t_us)
                if d <= camera.NEAR:
                    continue
                layer = QImage(dev.width(), dev.height(), QImage.Format_ARGB32_Premultiplied)
                layer.fill(Qt.transparent)
                lp = QPainter(layer)
                lp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
                lp.setTransform(base)
                try:
                    self.draw_clip(lp, camera.deepfocus(cam, c, t, W, H, t_us), W, H, fps, t_us, px_per_unit)
                finally:
                    lp.end()
                p.save()
                p.setTransform(inv_base * q * base)
                p.setCompositionMode(BLEND_OPS.get(curves.value(c.get("blend", "normal"), t), QPainter.CompositionMode_SourceOver))
                p.drawImage(0, 0, layer)
                p.restore()
            except Exception as exc:
                self.missed(c, exc)

    def quiet_layers(self, c, times, place, draw, drop=None):
        """時間降噪: clip c drawn at each of times (draw(u) -> a picture of it), in time order - a video read forward, as when it
        plays - and kept: the next frame needs all but one of them again (2 frames round it: 4 of 5). place: what else the
        pictures depend on (the size and place drawn at); drop(picture) gives one back. A picture drawn while a video frame
        was not there yet is used once and drawn again next time. Returns them in the order of times."""
        sig = (json.dumps(c, sort_keys=True, default=str), json.dumps(self.compounds.get(c.get("compound_id")), sort_keys=True,
                                                                      default=str) if c.get("compound_id") else None, place)
        old = self._quiet.pop(c["id"], None)
        kept = old["at"] if old and old["sig"] == sig else {}
        if old and old["sig"] != sig and drop:
            for lay, _whole in old["at"].values():
                drop(lay)
        at = {}
        for u in sorted(set(times)):
            got = kept.pop(u, None)
            if got is not None and not got[1]:
                if drop:
                    drop(got[0])
                got = None
            try:
                at[u] = got or self._drawn_whole(lambda: draw(u))
            except BaseException:
                for lay, _whole in (*at.values(), *kept.values()) if drop else ():       # (none of them is kept: they are drawn again next time)
                    drop(lay)
                raise
        if drop:
            for lay, _whole in kept.values():
                drop(lay)
        self._quiet[c["id"]] = {"sig": sig, "at": at, "drop": drop}
        while len(self._quiet) > QUIET_CLIPS:
            gone = self._quiet.pop(next(iter(self._quiet)))
            if gone["drop"]:
                for lay, _whole in gone["at"].values():
                    gone["drop"](lay)
        return [at[u][0] for u in times]

    def _drawn_whole(self, fn):
        """(fn(), whether every video frame it asked for was there)."""
        got = self.video_frame
        if got is None:
            return fn(), True
        missed = []

        def watch(*a, **k):
            pic = got(*a, **k)
            if pic is None:
                missed.append(1)
            return pic
        self.video_frame = watch
        try:
            return fn(), not missed
        finally:
            self.video_frame = got

    def draw_denoised(self, p, c, times, strength, W, H, fps, px_per_unit):
        """時間降噪: clip c drawn as it is at each of times (project.denoise_times: this frame first) on a clear layer the size of
        p's (kept for the next frame: quiet_layers), merged a pixel at a time (temporal_merge) and put on p in the clip's blend
        mode."""
        dev = p.device()
        plain = dict(c, blend="normal")
        m = p.worldTransform()

        def draw(u):
            layer = QImage(dev.width(), dev.height(), QImage.Format_ARGB32_Premultiplied)
            layer.fill(Qt.transparent)
            lp = QPainter(layer)
            lp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            lp.setTransform(m)
            try:
                self.draw_clip(lp, propexpr.at(plain, u - c["start_us"], self.names), W, H, fps, u, px_per_unit)
            finally:
                lp.end()
            return image_to_array(layer)
        place = ("cpu", dev.width(), dev.height(), m.m11(), m.m12(), m.m21(), m.m22(), m.dx(), m.dy(), W, H, px_per_unit)
        pic = array_to_image(temporal_merge(self.quiet_layers(c, times, place, draw), strength))
        p.save()
        p.resetTransform()
        p.setCompositionMode(BLEND_OPS.get(curves.value(c.get("blend", "normal"), project.stepped(c, times[0] - c["start_us"])),
                                           QPainter.CompositionMode_SourceOver))
        p.drawImage(0, 0, pic)
        p.restore()

    def draw_ghosts(self, p, c, g, W, H, fps, t_us, px_per_unit):
        """殘影 / 軌跡 (ghosts.plan g): clip c drawn at each of its times on a clear layer the size of p's - faded, tinted,
        grown as the plan says - put together on one layer (ghosts.order), and that put on p in the clip's blend mode."""
        dev = p.device()
        plain = dict(c, blend="normal")
        m = p.worldTransform()
        acc = QImage(dev.width(), dev.height(), QImage.Format_ARGB32_Premultiplied)
        acc.fill(Qt.transparent)
        ap = QPainter(acc)
        try:
            for u, alpha, tint, k, blend in ghosts.order(g):
                u = t_us if u is None else u
                layer = QImage(dev.width(), dev.height(), QImage.Format_ARGB32_Premultiplied)
                layer.fill(Qt.transparent)
                lp = QPainter(layer)
                lp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
                lp.setTransform(m)
                try:
                    q = propexpr.at(plain, u - c["start_us"], self.names)
                    self.draw_clip(lp, ghosts.scaled(q, u - c["start_us"], k), W, H, fps, u, px_per_unit)
                finally:
                    lp.end()
                if tint > 0:
                    arr = image_to_array(layer).astype(np.float32)
                    col = np.array(g["tint"][:3], np.float32) * 255
                    arr[..., :3] += (col * (arr[..., 3:4] / 255) - arr[..., :3]) * tint
                    layer = array_to_image(arr.round().clip(0, 255).astype(np.uint8))
                if blend != "normal" and alpha < 1:     # (faded first, as the card does: Qt's 相加 at an opacity is cut at 1 before it fades)
                    faded = QImage(layer.size(), QImage.Format_ARGB32_Premultiplied)
                    faded.fill(Qt.transparent)
                    fp = QPainter(faded)
                    fp.setOpacity(alpha)
                    fp.drawImage(0, 0, layer)
                    fp.end()
                    layer, alpha = faded, 1.0
                ap.setOpacity(alpha)
                ap.setCompositionMode(BLEND_OPS.get(blend, QPainter.CompositionMode_SourceOver))
                ap.drawImage(0, 0, layer)
        finally:
            ap.end()
        p.save()
        p.resetTransform()
        p.setCompositionMode(BLEND_OPS.get(curves.value(c.get("blend", "normal"), project.stepped(c, t_us - c["start_us"])),
                                           QPainter.CompositionMode_SourceOver))
        p.drawImage(0, 0, acc)
        p.restore()

    def draw_blurred(self, p, c, times, W, H, fps, px_per_unit):
        """動態模糊: clip c drawn as it is at each of times (project.shutter_times) on a clear layer
        the size of p's, and their average put on p in the clip's blend mode; when the first and
        the last drawing are the same nothing moves, and that one is the picture."""
        dev = p.device()
        plain = dict(c, blend="normal")
        acc = pic = None
        for i, u in enumerate([times[0], times[-1]] + times[1:-1]):
            layer = QImage(dev.width(), dev.height(), QImage.Format_ARGB32_Premultiplied)
            layer.fill(Qt.transparent)
            lp = QPainter(layer)
            lp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            lp.setTransform(p.worldTransform())
            try:
                self.draw_clip(lp, propexpr.at(plain, u - c["start_us"], self.names), W, H, fps, u, px_per_unit)
            finally:
                lp.end()
            arr = image_to_array(layer)
            if acc is None:
                acc, pic = arr.astype(np.float32), layer
                continue
            if i == 1 and np.array_equal(arr, acc):
                break
            acc += arr
            pic = None
        if pic is None:
            pic = array_to_image((acc / len(times)).round().clip(0, 255).astype(np.uint8))
        p.save()
        p.resetTransform()
        p.setCompositionMode(BLEND_OPS.get(curves.value(c.get("blend", "normal"), project.stepped(c, times[len(times) // 2]
                                                                                                    - c["start_us"])),
                                           QPainter.CompositionMode_SourceOver))
        p.drawImage(0, 0, pic)
        p.restore()

    def draw_clip(self, p, c, W, H, fps, t_us, px_per_unit):
        tf = c.get("transform") or {}
        t = project.stepped(c, t_us - c["start_us"])           # (降低幀數: in steps)
        v = lambda k, d: curves.value(tf.get(k, d), t)
        opacity = min(1.0, max(0.0, v("opacity", 1.0)))
        backdrop, hide = project.backdrop_of(c)
        if opacity <= 0 and not (backdrop and c.get("asset")):    # (a shape's: not faded by it)
            return
        sx = v("scale", 1.0)
        sy = curves.value(tf.get("scale_y", tf.get("scale", 1.0)), t)
        kind = c["type"]
        cover = None                                       # what 套用至背景 covers, when not draw
        if kind == "text":
            tx = c["text"]
            size = tx.get("size", 5.0)
            animated = any(curves.is_animated(tx.get(k)) for k in TEXT_FIELDS if k != "size") or textvars.animated(tx) or (
                textlayout.boxed(tx) and curves.is_animated(size))      # (a 文字框 does not grow with the words)
            if animated:
                spec, k_size = textvars.clip_spec(c, t, TEXT_FIELDS, fps), 1.0
            else:
                ref = curves.max_abs(size) or 1.0
                spec = textvars.clip_spec(c, t, TEXT_FIELDS, fps)
                spec["size"] = ref
                k_size = curves.value(size, t) / ref
            # draw at the target resolution so text stays sharp at any preview size, but
            # never below 1 px per em (fonts refuse that; it is invisible anyway)
            em_unit = (curves.value(spec.get("size", 5.0), 0) or 1.0) * textlayout.PX_PER_FONT_UNIT * H / 1080
            rs = max(max(abs(sx), abs(sy)) * k_size * px_per_unit, 1.0 / em_unit)
            rs = quantize(rs)                   # animated scales reuse a few renderings
            if self.sharp:                      # (zoomed in far: never a picture of the words past SHARP_TEXT_PX)
                rs = min(rs, max(1.0 / em_unit, SHARP_TEXT_PX / max(*textlayout.picture_size(spec, H), 1.0)))
            pic, bw, bh, rect = self.text_rects(spec, rs, H, k_size)
            got = self.pathfx_text(c, spec, k_size, bw, bh, bw * abs(sx) * px_per_unit, t, fps, (W, H, px_per_unit))
            if got:
                pic, rect = got
            draw = lambda q=p: q.drawImage(rect, pic)
            disp = self.text_disp(spec, H, (bw, bh), k_size)
        elif kind in ("image", "video"):
            m = c["media"]
            bw, bh = project.picture_size(c, W, H, t=t)
            tw, th = bw * abs(sx) * px_per_unit, bh * abs(sy) * px_per_unit
            rect = QRectF(-bw / 2, -bh / 2, bw, bh)
            if c.get("asset"):                       # drawn from its parameters at t
                q = assets.at(c["asset"], t)
                if q.get("family") == "empty" and not backdrop and not (self.editing and c["id"] in self.selected):
                    return                           # 空物體: nothing to see (its effects too); the preview's box shows it while it is selected
                vec = self.sharp and not (assets.fade_distance(q) * max(tw, th) / max(q["w"], q["h"], 1) >= 0.5
                                           and q.get("family") not in ("empty", "solid", "gradient"))     # (邊緣淡出: a raster)
                pic = SvgDraw(self.svg_renderer(assets.svg(q, self.editing)), not assets.fade_distance(q)) if vec \
                    else self.asset(q, tw, th)
                rect = asset_rect(q, bw, bh)
                got = self.pathfx_asset(c, q, bw, bh, tw, th, t, fps, (W, H, px_per_unit))
                if got:
                    pic, rect = got
                if backdrop:
                    shape = self.asset(assets.cover(q), tw, th)
                    cover = lambda qq=p: qq.drawImage(rect, shape)
            elif c.get("viz"):                       # drawn from the sound at t (viz.py)
                pic = self.viz_picture(c, t, tw, th)
            elif c.get("obs"):                       # what OBS shows now (livepicture.py)
                pic = livepicture.picture(c)
                rect = livepicture.fitted(rect, pic)
                if pic.width() > 1.5 * tw:           # (the painter blends only the pixels next to each other)
                    pic = pic.scaled(max(1, round(rect.width() / bw * tw)), max(1, round(rect.height() / bh * th)), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            elif self.lost(m):                   # (its file is not there)
                pic = self.lost_picture(tw, th)
            elif kind == "image":
                pl = c.get("place") or {}
                if self.sharp and svgimage.is_svg(m["path"]) and self.svg_renderer(m["path"]) is not None:
                    pic = SvgDraw(self.svg_renderer(m["path"]))
                else:
                    pic = self.image(upright.picture(m, m["path"]), tw * pl.get("w", 1.0), th * pl.get("h", 1.0))
                    if (self.sharp or self.square) and pic.width() < tw * pl.get("w", 1.0) - 0.5:
                        pic = Square(pic)                # (past its own size: its pixels as squares, as design apps show them)
                if svgimage.is_svg(m["path"]):
                    got = self.pathfx_svg(c, m["path"], bw, bh, tw, t, fps, (W, H, px_per_unit))
                    if got:
                        pic, rect = got
            else:
                pic = self.clip_video(c, upright.picture(m, m["path"]), t, max(1, round(tw)), max(1, round(th)))
                pic = pic.toImage() if hasattr(pic, "toImage") else pic
                if pic is None:
                    return
            rect = placed(rect, c.get("place"), bw, bh)
            draw = (lambda q=p: pic.draw(self, q, rect)) if isinstance(pic, (SvgDraw, Square)) else (lambda q=p: q.drawImage(rect, pic))
            disp = (bw, bh)
        elif kind in ("compound", "group"):
            dur = self.clip_dur or c.get("duration_us")        # (the outermost clip: its LFOs fade out at its end)
            comp = components.content(c, t, dur, names=self.names) if kind == "compound" else group_content(c, W, H, project.source_time(c, t), fps, self.names)
            if kind == "compound" and camera.on(c.get("camera"), project.source_time(c, t)):          # 攝影機 (camera.py): the clip's own
                comp = dict(comp, camera=c["camera"])
            cw, ch = comp["width"], comp["height"]
            fw0, fh0 = comp.get("fit_as") or (cw, ch)     # (a component an auto layout made bigger: at the scale of its own size)
            fit = min(W / fw0, H / fh0)
            bw, bh = cw * fit, ch * fit
            k = fit * max(abs(sx), abs(sy), 0.01) * px_per_unit       # layer px per compound unit
            if kind == "group" and curves.value(c.get("blend", "normal"), t) == "pass_through" \
                    and not project.visual_effects(c, True) and isinstance(p.device(), QImage):
                self.draw_through(p, c, comp, t, fps, opacity, (bw, bh), fit, k, W, H)
                return
            # 效果穿透: what is under it now, for its clips that work on what is under them
            under = self.seen(p, p.device().copy().convertToFormat(QImage.Format_ARGB32_Premultiplied)) \
                if kind == "compound" and isinstance(p.device(), QImage) and project.passes_through(c) else None
            live = project.static_live(c)                     # (static_live: drawn afresh at its own time, as a compound)
            if comp.get("static") and under is None and not live and not camera.on(comp.get("camera")) and not camera.has_clips(comp["tracks"]) \
                    and not (self.sharp and k * max(cw, ch) > self.STILL_MAX_PX):
                pic = self.still(comp, k, fps)
                draw = lambda q=p: q.drawImage(QRectF(-bw / 2, -bh / 2, bw, bh), pic)
                disp = (bw, bh)
            else:
                draw = None

            def draw_live(q=p):
                # only the part that lands on the target: a compound zoomed in 6x used to
                # get a 6000 px layer of which a 960 px window was shown
                inv, ok = q.worldTransform().inverted()
                dev = q.device()
                full = QRectF(-bw / 2, -bh / 2, bw, bh)
                pad = 2 * fit / k

                def reach(rect):
                    vis = inv.mapRect(rect) if ok else full
                    vis = vis.adjusted(-pad, -pad, pad, pad)
                    if kind != "group":                # a group only gathers its clips: what reaches past the
                        vis = vis.intersected(full)    # canvas still shows where the group takes it
                    if not vis.isEmpty() and under is None and project.visual_effects(c, True):       # its own effects work on the whole object (its edge is the object's, not the canvas's)
                        vis = whole_or_near(vis, full.united(vis), fit / k)
                    return vis
                vis = reach(QRectF(0, 0, dev.width(), dev.height()))
                if vis.isEmpty():
                    return
                ux, uy = (vis.left() + bw / 2) / fit, (vis.top() + bh / 2) / fit      # compound units
                layer = QImage(max(1, math.ceil(vis.width() / fit * k)), max(1, math.ceil(vis.height() / fit * k)),
                               QImage.Format_ARGB32_Premultiplied)
                layer.fill(Qt.transparent)
                lp = QPainter(layer)
                lp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
                lp.scale(k, k)
                lp.translate(-ux, -uy)
                outer, outer_dur = self.outer, self.clip_dur
                self.clip_dur = dur
                if under is not None:                  # (q's device is the size of p's, through the same world)
                    seen = QImage(layer.size(), QImage.Format_ARGB32_Premultiplied)
                    seen.fill(Qt.transparent)
                    up = QPainter(seen)
                    up.setRenderHints(QPainter.SmoothPixmapTransform)
                    up.setTransform(inv * QTransform.fromTranslate(-vis.left(), -vis.top()) * QTransform.fromScale(k / fit, k / fit))
                    up.drawImage(0, 0, under)
                    up.end()
                    self.outer = (lp, seen)
                frame, self.frame = self.frame, frame_in(self.frame, dev.width(), dev.height(), reach, vis, k / fit)
                try:
                    self.draw_content(lp, comp, cw, ch, fps, project.source_time(c, t) if kind == "group" else 0 if comp.get("static") and not live
                                      else project.source_time(c, t), k)
                finally:
                    self.outer, self.clip_dur, self.frame = outer, outer_dur, frame
                    lp.end()                           # (also after an error: a painter left on `layer` crashes Qt as it goes)
                q.drawImage(QRectF(vis.left(), vis.top(), layer.width() / k * fit, layer.height() / k * fit), layer)
            draw = draw or draw_live
            disp = (bw, bh)
        else:
            return
        radii = project.corner_radii(c, t, disp, H)
        if radii:                                          # 圓角: the picture cut round, before its effects
            square = draw

            def draw(q=p):
                q.save()
                q.setClipPath(rounded_path(disp, radii), Qt.IntersectClip)
                square(q)
                q.restore()
        if backdrop:                                       # 套用至背景: the effects work on what is under it, in its box
            box = rect if kind in ("text", "image", "video") else QRectF(-disp[0] / 2, -disp[1] / 2, disp[0], disp[1])
            self.draw_backdrop(p, c, W, H, t, disp, fps, px_per_unit, box,
                               lambda q: self.paint_body(q, c, W, H, t, disp, cover or draw,
                                                         1.0 if cover else opacity, fps))
            if hide or opacity <= 0:
                return
        elif project.visual_effects(c, True):
            plain = draw

            def draw(q=p):
                self.draw_filtered(q, plain, c, t, disp, fps, px_per_unit)
        self.paint_body(p, c, W, H, t, disp, draw, opacity, fps)

    def paint_body(self, p, c, W, H, t, disp, draw, opacity, fps):
        """A clip's picture (draw(painter) in its own space) put on p: opacity, blend mode,
        transform and mask."""
        tf = c.get("transform") or {}
        v = lambda k, d: curves.value(tf.get(k, d), t)
        sx = v("scale", 1.0)
        sy = curves.value(tf.get("scale_y", tf.get("scale", 1.0)), t)
        p.save()
        p.setOpacity(p.opacity() * opacity)
        p.setCompositionMode(BLEND_OPS.get(curves.value(c.get("blend", "normal"), t), QPainter.CompositionMode_SourceOver))
        p.translate(*project.centre_px(project.placed_tf(c, t, W, H), t, W, H))       # (中心點: about its pivot)
        p.rotate(v("rotation", 0.0))                       # clockwise on a y-down canvas
        p.scale(sx * (-1 if curves.on(tf.get("flip_h"), t) else 1), sy * (-1 if curves.on(tf.get("flip_v"), t) else 1))
        mask = self.clip_mask(c, t)
        feather = curves.value(mask.get("feather", 0.0), t) if mask else 0.0
        if mask and (feather > 1e-3 or self.matte_compound(mask, t)):
            self.draw_soft(p, mask, t, disp, draw, fps)      # a clip path has no soft edge (nor a picture)
        else:
            if mask:
                p.setClipPath(mask_path(mask, t, disp))
            draw(p)
        if self.matte_preview and self.matte_preview.get("clip") == c["id"]:
            self.draw_matte_ghost(p, c.get("mask"), t, disp, fps, self.matte_preview.get("opacity", 0.4))
        p.restore()

    def draw_backdrop(self, p, c, W, H, t, disp, fps, unit, box, body):
        """套用至背景: what has been drawn so far inside the clip's box (clip space; past it, its edge
        pixels repeated: edge_box) goes through the clip's effects, which show inside the clip's
        coverage (body(painter) paints the clip as it would show: its alpha, mask, opacity;
        unit: device px per canvas px)."""
        dev = p.device()
        if not isinstance(dev, QImage):
            return
        dw, dh = dev.width(), dev.height()
        world = clip_world(c, t, W, H) * p.worldTransform()
        edges = edge_box(world, box, dw, dh)
        if edges is None:                                  # (not on the picture: nothing to show)
            return
        # only round the clip's box, as far as its effects reach (what lies further is its edge pixels repeated, which the
        # effects cannot tell from the box's own edge): a 毛玻璃 (a blur) on a small layer blurred the whole picture
        outer = bool(self.outer and self.outer[0] is p)
        reach = None if outer else backdrop_reach(c["effects"], unit, H, t)
        crop = backdrop_crop(reach, edges, dw, dh)
        f = draft_factor(reach) if self.draft else 1
        ox, oy = (crop[0], crop[1]) if crop else (0, 0)
        cw, ch = (crop[2] - crop[0], crop[3] - crop[1]) if crop else (dw, dh)
        shift = QTransform.fromTranslate(-ox, -oy)
        cov = QImage(cw, ch, QImage.Format_ARGB32_Premultiplied)
        cov.fill(Qt.transparent)
        cp = QPainter(cov)
        try:
            cp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            cp.setTransform(p.worldTransform() * shift)
            body(cp)
        finally:
            cp.end()
        base = (dev.copy(ox, oy, cw, ch) if crop else dev.copy()).convertToFormat(QImage.Format_ARGB32_Premultiplied)
        edges = (edges[0] - ox, edges[1] - oy, edges[2] - ox, edges[3] - oy)
        wt = world * shift
        try:
            key = None if outer or any(e.get("sources") for e in c["effects"]) else pickle.dumps(
                (c["effects"], f, t, c["duration_us"], fps, disp, unit, c["start_us"], edges, cw, ch,
                 tuple(round(v, 6) for v in (wt.m11(), wt.m12(), wt.m21(), wt.m22(), wt.dx(), wt.dy()))), pickle.HIGHEST_PROTOCOL)
        except (pickle.PicklingError, TypeError, ValueError, RecursionError):
            key = None
        got = self.backdrops.get(c.get("id")) if key is not None else None
        if got is not None and got[0] == key and got[1] == base:
            out = got[2]
        else:
            errors = len(self.errors)
            if f > 1:                                       # (dragging: a smaller picture, scaled back up)
                sw, sh = max(1, -(-cw // f)), max(1, -(-ch // f))
                small = base.scaled(sw, sh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                kx, ky = sw / cw, sh / ch
                se = (min(sw - 1, int(edges[0] * kx)), min(sh - 1, int(edges[1] * ky)),
                      min(sw - 1, int(edges[2] * kx)), min(sh - 1, int(edges[3] * ky)))
                out = self.run_effects(c["effects"], repeat_edges(small, se), t, c["duration_us"], fps,
                                       wt * QTransform.fromScale(kx, ky), disp, unit * kx, c["start_us"])
                out = out.scaled(cw, ch, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            else:
                out = self.run_effects(c["effects"], repeat_edges(self.seen(p, base), edges), t, c["duration_us"], fps,
                                       wt, disp, unit, c["start_us"])
            self.backdrops.pop(c.get("id"), None)
            if key is not None and len(self.errors) == errors:
                self.backdrops[c.get("id")] = (key, base, out)
                while sum(g[1].sizeInBytes() + g[2].sizeInBytes() for g in self.backdrops.values()) > BACKDROP_MEMO_BYTES:
                    self.backdrops.pop(next(iter(self.backdrops)))
        res = lerp_images(base, out, cov)
        p.save()
        p.resetTransform()
        p.setClipping(False)
        p.setOpacity(1.0)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawImage(ox, oy, res)
        p.restore()

    def draw_soft(self, p, mask, t, disp, draw, fps):
        """Draw the clip through a feathered (or compound) mask: the clip goes to a layer the
        size of the target, which is multiplied by the mask's coverage and drawn back."""
        dev = p.device()
        W, H = dev.width(), dev.height()
        wt = p.worldTransform()
        if not wt.isInvertible():
            return
        layer = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
        layer.fill(Qt.transparent)
        lp = QPainter(layer)
        try:
            lp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            lp.setTransform(wt)
            draw(lp)
        finally:
            lp.end()
        m8 = (self.mask_coverage(mask, t, disp, wt, W, H, fps) * 255 + 0.5).astype(np.uint16)
        px = np.ndarray((H, W, 4), np.uint8, buffer=layer.bits(), strides=(layer.bytesPerLine(), 4, 1))
        px[...] = ((px.astype(np.uint16) * m8[..., None] + 127) // 255).astype(np.uint8)
        p.save()
        p.resetTransform()
        p.drawImage(0, 0, layer)
        p.restore()

    # -- filters ----------------------------------------------------------------------------------
    def engine(self):
        """The filter engine of this thread, or None (the reason goes to errors, once)."""
        if self._fx is None and self._fx_error is None:
            try:
                self._fx = fx.Engine()
            except fx.FilterError as exc:
                self._fx_error = str(exc)
                self.errors.append(tr("效果：{exc}").format(exc=exc))
        return self._fx

    def thumb_tap(self, e):
        return (nodegraph.thumb_tap(self.thumbs.setdefault(e["id"], {}), memo=self.thumb_memo.setdefault(e["id"], {}))
                if e["id"] in self.want_thumbs else None)

    def bake_vector(self, view, frame, W, H, eid, nid):
        """[(vector.Layer, QPainterPath in canvas px)] what vector node nid of node effect eid draws in frame `frame` of view, drawn at
        W x H (the canvas): found while the frame is drawn, so that it is placed as the effect places it."""
        self.bake, self.baked = (eid, nid), None
        try:
            self.render(view, frame, W, H)
        finally:
            self.bake = None
        got, self.baked = self.baked, None
        return [(lay, wt.map(lay.path)) for lay, wt in got or ()]

    def graph_effect(self, eng, e, arr, t, duration, fps, disp, wt, unit, start=0, space=None):
        """Node graph effect e over arr (H x W x 4, premultiplied) on the CPU renderer's engine: the
        result as such an array, or None when it cannot run. space: framed()'s."""
        h, w = arr.shape[:2]
        space = space or (wt, w, h)
        if self.graph_broken(e):
            return None
        self.level_start = start
        if self.bake and self.bake[0] == e.get("id") and e["graph"]["nodes"].get(self.bake[1]):     # (bake_vector: what that node draws, where it is)
            self.baked = (self.baked or []) + [(lay, QTransform(wt)) for lay in self.vector_layers(e, e["graph"], self.bake[1], t, disp, fps)]
        sources = e.get("sources") or {}
        pool = nodegraph.Pool(eng)
        texs = []
        with eng.current():
            def upload(a):
                tex = eng.ctx.texture((a.shape[1], a.shape[0]), 4, np.ascontiguousarray(a).tobytes())
                tex.filter = (eng.mgl.LINEAR, eng.mgl.LINEAR)
                tex.repeat_x = tex.repeat_y = False
                texs.append(tex)
                return tex

            def picture(nid, paint=None, linked=()):
                src = sources.get(nid)
                if self.draws_outlines(e, nid, src):
                    pic, placed = self.vector_source(e, nid, src, t, disp, unit, fps)
                    return upload(image_to_array(pic)), source_map(placed, t, disp, *space), None
                if src and src.get("kind") in nodegraph.SOUND_PICTURES:
                    pic, placed = self.sound_source(e, nid, src, t, disp, unit, start + t)
                    return upload(image_to_array(pic)), source_map(placed, t, disp, *space), None
                if src and src.get("kind") in ("shape", "text"):
                    got = self.shape_source(e, nid, src, t, disp, paint, linked, unit, fps)
                    if got is None and paint:
                        return None
                    pic, placed = got or (nodegraph.shape_image(src), self.centred_source(src, disp, t))
                    return upload(image_to_array(pic)), source_map(placed, t, disp, *space), None
                comp = self.matte_compound(src, t) if src else None
                if comp is None:
                    return None
                pic = self.matte_image(src, comp, t, self.matte_k(src, t, disp, comp, wt), fps)
                return upload(image_to_array(pic)), source_map(self.centred_source(src, disp, t), t, disp, *space), None
            errors = []
            owner = None
            try:
                tex, owner = nodegraph.evaluate(eng, e["graph"], e["params"], upload(arr), w, h, pool.alloc, pool.free,
                                                t=t, duration=duration, fps=fps, unit=unit, picture=picture, errors=errors,
                                                viewer=self.editing, tap=self.thumb_tap(e), overscan=self.margins.get(id(e), e.get("overscan", "auto")),
                                                linear=bool(e.get("linear")),
                                                heard=self.hearing(e, t, disp, fps, start),
                                                sound=lambda value: self.sound_now(e, value, t), sources=e.get("sources"), start=start,
                                                world=lambda what, arg: self.world_size(e, what, arg, t), outlines=PicturesTaken(self, e, t, disp, unit, space))
                out = nodegraph.read_rgba8(tex).copy() if tex is not None else None
            except nodegraph.GraphError as exc:
                self.errors.append(tr("節點效果：{exc}").format(exc=exc))
                out = None
            finally:
                self.drop_pictures(e)
                if owner is not None:              # (the result's texture: back to the pool, which lets go of all it made)
                    pool.free(owner)
                for tex in texs:
                    tex.release()
                pool.close()
        self.errors += errors
        return out

    def run_effects(self, effects, img, t, duration, fps, wt, disp, unit, start=0):
        """Apply a chain of effects to img (QImage ARGB32 premultiplied, unit of its px per canvas
        px) at clip time t; each effect's own mask (clip-local, through world transform wt)
        limits where it shows, its 混合程度 how much."""
        todo = [e for e in effects if project.effect_on(e, t) and e.get("filter") not in project.PLACE_FILTERS]
        eng = self.engine() if todo else None
        if eng is None:
            return img
        arr = image_to_array(img)
        return self._run_effects(todo, eng, arr, t, duration, fps, wt, disp, unit, start)

    def _run_effects(self, todo, eng, arr, t, duration, fps, wt, disp, unit, start):
        for e in todo:
            amount = fx.mix_at(e, t)
            if amount <= 0:
                continue
            d = fx.get(e["filter"])
            if d.error:
                upright.got(d.ref, d.ref.startswith(fx.BUILTIN))
            if e["filter"] == fx.GRAPH:                                  # a node graph (nodegraph.py)
                with self.clip_lasting(duration), self.framed(eng, nodegraph.takes_frame(e["graph"]), arr.shape[1], arr.shape[0], t, disp, wt, unit) as space:
                    out = self.graph_effect(eng, e, arr, t, duration, fps, disp, wt, unit, start, space)
                if out is None:
                    continue
                mk = e.get("mask")
                if mk or amount < 1:
                    h, w = arr.shape[:2]
                    m = coverage(mk, t, disp, wt, w, h, curves.value(mk.get("feather", 0.0), t))[..., None] * amount \
                        if mk else amount
                    out = (arr * (1 - m) + out * m).round().astype(np.uint8)
                arr = np.ascontiguousarray(out)
                continue
            if e["filter"] == project.AI_DENOISE_FILTER:                  # (on the CPU)
                out = self.ai_denoised(e, arr, t)
                if out is None:
                    continue
                mk = e.get("mask")
                if mk or amount < 1:
                    h, w = arr.shape[:2]
                    m = coverage(mk, t, disp, wt, w, h, curves.value(mk.get("feather", 0.0), t))[..., None] * amount \
                        if mk else amount
                    out = (arr * (1 - m) + out * m).round().astype(np.uint8)
                arr = np.ascontiguousarray(out)
                continue
            vals = {p.name: fx.uniform_value(p, e["params"].get(p.name), t) for p in d.params}
            h, w = arr.shape[:2]
            pics = []
            for name, src in (e.get("sources") or {}).items():           # colours read from a picture
                comp = self.matte_compound(src, t)
                if comp is not None:
                    pics.append((name, src, image_to_array(self.matte_image(src, comp, t, self.matte_k(src, t, disp, comp, wt), fps))))
                    if any(q.name == name and q.type == "float" for q in d.params):
                        vals[name + fx.RANGE_MIN], vals[name + fx.RANGE_MAX] = fx.source_range(src, vals.get(name, 0.0), t)
            try:
                with self.framed(eng, not fx.by_place(d), w, h, t, disp, wt, unit) as space:
                    out = eng.run(d, vals, arr, time=t / US, progress=min(1.0, max(0.0, t / max(1, duration))),
                                  frame=max(0, round(t * fps / US)), unit=unit,
                                  sources={name: (pic, source_map(src, t, disp, *space)) for name, src, pic in pics})
            except fx.FilterError as exc:
                self.errors.append(tr("效果「{name}」：{exc}").format(name=d.name, exc=exc))
                continue
            mk = e.get("mask")
            if mk or amount < 1:
                h, w = arr.shape[:2]
                m = coverage(mk, t, disp, wt, w, h, curves.value(mk.get("feather", 0.0), t))[..., None] * amount \
                    if mk else amount
                out = (arr * (1 - m) + out * m).round().astype(np.uint8)
            arr = np.ascontiguousarray(out)
        return array_to_image(arr)

    def ai_denoised(self, e, arr, t):
        """AI 降噪 of the premultiplied RGBA picture arr (aidenoise.py): a new one, or None when it is not worked out (no library - said
        once in errors -, or 預覽時也算 off in the preview)."""
        from . import aidenoise
        params = e.get("params") or {}
        if self.editing and not curves.value(params.get("preview", True), t):
            return None
        if not aidenoise.available():
            self.errors.append(tr("AI 降噪：找不到 Open Image Denoise"))
            return None
        try:
            return aidenoise.denoise_rgba8(arr, str(curves.value(params.get("quality", "平衡"), t)))
        except RuntimeError as exc:
            self.errors.append(tr("AI 降噪：{exc}").format(exc=exc))
            return None

    def draw_filtered(self, q, plain, c, t, disp, fps, unit):
        """Draw a clip's picture, run its effects over it (unit: q's px per canvas px), and put
        the result on q."""
        dev = q.device()
        W, H = dev.width(), dev.height()
        wt = q.worldTransform()
        effects = project.visual_effects(c, True)
        room = room_round(c, effects, t, wt, disp, W, H, unit, self.frame)
        frame, left = self.frame, self.margins
        self.margins = {}
        if room:
            at = canvas_in(frame, W, H)
            self.margins = fxreach.margins_left(effects, W, H, room, (at.width(), at.height()))
            self.frame = framed_in(frame, W, H, room)
            wt = wt * QTransform.fromTranslate(room[0], room[1])
            W, H = self.frame[0]
        try:
            layer = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
            layer.fill(Qt.transparent)
            lp = QPainter(layer)
            try:
                lp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
                lp.setTransform(wt)
                plain(lp)
            finally:
                lp.end()
            layer = self.run_effects(effects, layer, t, c["duration_us"], fps, wt, disp, unit, c["start_us"])
        finally:
            self.frame, self.margins = frame, left
        q.save()
        q.resetTransform()
        q.drawImage(-room[0] if room else 0, -room[1] if room else 0, layer)
        q.restore()

    def draw_filter_clip(self, p, c, W, H, fps, t_us, px_per_unit, below=None):
        """A filter clip: what has been drawn so far (the tracks below) goes through its
        effects, inside its mask and at its opacity. With 凍結 / 降低幀數 the tracks below
        (below) are drawn again at the moment it holds them to, and that goes through instead."""
        tf = c.get("transform") or {}
        t = t_us - c["start_us"]
        v = lambda k, d: curves.value(tf.get(k, d), t)
        strength = min(1.0, max(0.0, v("opacity", 1.0)))
        held = project.stepped(c, t)
        timed = below is not None and held != t
        if strength <= 0 or not (project.visual_effects(c) or timed):
            return
        dev = p.device()
        w, h = dev.width(), dev.height()
        p.save()
        p.translate(*project.centre_px(project.placed_tf(c, t, W, H), t, W, H))
        p.rotate(v("rotation", 0.0))
        p.scale(v("scale", 1.0), curves.value(tf.get("scale_y", tf.get("scale", 1.0)), t))
        wt = p.worldTransform()
        p.restore()
        if not wt.isInvertible():
            return
        base = dev.copy() if isinstance(dev, QImage) else None
        if base is None:
            return
        base = base.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        under = base
        if timed:                                          # what is under it as it was at the held moment
            under = QImage(base.size(), QImage.Format_ARGB32_Premultiplied)
            under.fill(Qt.transparent)
            hp = QPainter(under)
            try:
                hp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
                hp.setTransform(p.worldTransform())
                self.draw_tracks(hp, below, W, H, fps, c["start_us"] + held, px_per_unit)
            finally:
                hp.end()
            t = held
        out = self.run_effects(c["effects"], self.seen(p, under), t, c["duration_us"], fps, wt, (W, H), px_per_unit,
                               c["start_us"])
        cov = strength
        mk = self.clip_mask(c, t)
        if mk:
            cov = strength * self.mask_coverage(mk, t, (W, H), wt, w, h, fps)
        res = lerp_images(base, out, cov)
        p.save()
        p.resetTransform()
        p.setClipping(False)
        p.setOpacity(1.0)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawImage(0, 0, res)
        p.restore()


def _mask_points(mask, t, disp, wt, W, H):
    """Each device pixel (H x W) in the mask's own frame (centre origin, y down)."""
    inv, ok = wt.inverted()
    v = lambda k, d: curves.value(mask.get(k, d), t)
    dw, dh = disp
    gx, gy = np.meshgrid(np.arange(W) + 0.5, np.arange(H) + 0.5)
    lx = inv.m11() * gx + inv.m21() * gy + inv.dx()                 # clip-local, y down
    ly = inv.m12() * gx + inv.m22() * gy + inv.dy()
    mx, my = lx - v("cx", 0.0) * dw / 2, ly + v("cy", 0.0) * dh / 2
    b = math.radians(v("rotation", 0.0))
    return mx * math.cos(b) + my * math.sin(b), -mx * math.sin(b) + my * math.cos(b)


def coverage(mask, t, disp, wt, W, H, feather):
    """How much of each device pixel (H x W) a mask lets through, 0..1. The mask lives in the
    clip's own space (centre origin, y up, disp = the clip's size there); wt maps that space
    to the device."""
    v = lambda k, d: curves.value(mask.get(k, d), t)
    fx_, fy_ = _mask_points(mask, t, disp, wt, W, H)
    m = masks.alpha(v("kind", "rectangle"), v("w", 1.0) * disp[0], v("h", 1.0) * disp[1], feather, fx_, -fy_)
    if v("invert", False):
        m = 1 - m
    return m.astype(np.float32)


LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)


def matte_coverage(mask, t, disp, wt, W, H, img):
    """coverage() of a compound mask whose picture is img, stretched over its w x h frame:
    the picture's alpha, or its brightness (matte "luma"); nothing outside the frame."""
    v = lambda k, d: curves.value(mask.get(k, d), t)
    fx_, fy_ = _mask_points(mask, t, disp, wt, W, H)
    u = fx_ / max(v("w", 1.0) * disp[0], 1e-6) + 0.5
    vv = fy_ / max(v("h", 1.0) * disp[1], 1e-6) + 0.5
    arr = image_to_array(img).astype(np.float32) / 255
    ih, iw = arr.shape[:2]
    inside = (u >= 0) & (u < 1) & (vv >= 0) & (vv < 1)
    px = arr[np.clip((vv * ih).astype(int), 0, ih - 1), np.clip((u * iw).astype(int), 0, iw - 1)]
    val = px[..., :3] @ LUMA if v("matte", "alpha") == "luma" else px[..., 3]      # (premultiplied: luma on black)
    m = np.where(inside, val, 0.0)
    if v("invert", False):
        m = 1 - m
    return m.astype(np.float32)


class PicturesTaken:
    """What a node graph's evaluator needs to hand path nodes the pictures worked out in it (nodegraph.evaluate's outlines): the size of
    the clip's frame in px, the map from that to the picture, and give()."""
    KEEP_BYTES = sysmem.scaled(256 << 20, 64 << 20)             # of Renderer.pics_kept (one 1080p picture is 8 MB)
    drawing = False                                             # (whether the nodes are being drawn: a picture not given by then is missing)

    def __init__(self, renderer, e, t, disp, unit, space):
        self.r, self.e = renderer, e
        self.outer, renderer.taking = renderer.taking, self     # (a compound drawn inside has its own meanwhile)
        k = min(max(unit, 1e-3), MAX_VECTOR_PX / max(disp[0], disp[1], 1.0))      # (as _vector_source draws)
        self.size = max(1, round(disp[0] * k)), max(1, round(disp[1] * k))
        inv, ok = QTransform(*source_map({}, t, disp, *space)).inverted()
        self.map = (inv.m11(), inv.m12(), inv.m13(), inv.m21(), inv.m22(), inv.m23(), inv.m31(), inv.m32(), inv.m33())

    def give(self, nid, sock, sig, read):
        """Path node nid is given the picture read() gives at `sock`; the one it had while sig (None: never the same) says it is that."""
        r, key = self.r, (self.e["id"], nid, sock)
        had = r.pics_kept.get(key)
        if sig is not None and had is not None and had[0] == (sig, self.size):
            r.pics_kept[key] = r.pics_kept.pop(key)
            r.pics[(id(self.e), nid, sock)] = had[1], True
            return
        rows = read()
        if rows is None:
            return
        h, w = rows.shape[:2]
        img = QImage(np.ascontiguousarray(rows).tobytes(), w, h, w * 4, QImage.Format_RGBA8888_Premultiplied).convertToFormat(QImage.Format_ARGB32_Premultiplied)
        r.pics_kept.pop(key, None)
        if sig is not None:
            r.pics_kept[key] = (sig, self.size), img
            size = sum(im.sizeInBytes() for _s, im in r.pics_kept.values())
            while len(r.pics_kept) > 1 and size > self.KEEP_BYTES:
                size -= r.pics_kept.pop(next(iter(r.pics_kept)))[1].sizeInBytes()
        r.pics[(id(self.e), nid, sock)] = img, sig is not None


def source_map(src, t, disp, world, w, h):
    """The 3 x 3 matrix (9 numbers, by columns) from the uv of a w x h layer that world maps a
    clip's frame onto, to the uv of an effect's colour source placed in that frame as a mask is
    (cx / cy in half-material units, y up; w / h fractions of the material disp; rotation)."""
    v = lambda k, d: curves.value(src.get(k, d), t)
    sw, sh = max(v("w", 1.0) * disp[0], 1e-6), max(v("h", 1.0) * disp[1], 1e-6)
    inv, _ = world.inverted()
    local = QTransform().translate(v("cx", 0.0) * disp[0] / 2, -v("cy", 0.0) * disp[1] / 2).rotate(v("rotation", 0.0))
    linv, _ = local.inverted()
    m = QTransform.fromScale(w, h) * inv * linv * QTransform.fromScale(1 / sw, 1 / sh) * QTransform.fromTranslate(0.5, 0.5)
    return (m.m11(), m.m12(), m.m13(), m.m21(), m.m22(), m.m23(), m.m31(), m.m32(), m.m33())


def edge_box(world, box, w, h):
    """(x0, y0, x1, y1), the device pixels (inclusive, on the w x h device) that clip-space rect box covers through world,
    or None when it covers none: what 套用至背景 reads (repeat_edges)."""
    r = world.mapRect(box)
    x0, y0 = max(0, math.floor(r.left() + 1e-6)), max(0, math.floor(r.top() + 1e-6))
    x1, y1 = min(w - 1, math.ceil(r.right() - 1e-6) - 1), min(h - 1, math.ceil(r.bottom() - 1e-6) - 1)
    return (x0, y0, x1, y1) if x0 <= x1 and y0 <= y1 else None


# 套用至背景 effects that work the same on a picture cut round the clip: what each reads as far as its px parameters times
# this (+ BACKDROP_PAD px); per-pixel ones (0) read only their own pixel. Others (a centre, the picture's size, noise by
# position, a node graph) are given the whole picture, as ever.
BACKDROP_REACH = {"builtin:blur": 2.0, "builtin:glow": 3.0, "builtin:sharpen": 3.0, "builtin:lens_blur": 2.0,
                  **{f"builtin:{k}": 0.0 for k in ("color_adjust", "color_pop", "duotone", "exposure", "grayscale", "invert",
                                                   "posterize", "sepia", "split_tone", "temperature", "thermal")}}
BACKDROP_PAD = 8
DRAFT_REACH = 48            # device px: 套用至背景 reading this far round each pixel is worked out at half size while dragging (4x: a quarter)
BACKDROP_MEMO_BYTES = 96 << 20      # Renderer.backdrops: past it the oldest go


def backdrop_reach(effects, unit, H, t):
    """How far (device px) 套用至背景's effects read round a pixel (BACKDROP_REACH; unit: device px per canvas px, H: the
    canvas's height); None: not known (an effect not known to work on a part of the picture)."""
    reach = 0.0
    for e in effects:
        if not project.effect_on(e) or e.get("filter") in project.PLACE_FILTERS:
            continue
        k = BACKDROP_REACH.get(e.get("filter"))
        d = fx.get(e["filter"]) if k is not None else None
        if d is None:
            return None
        for prm in d.params:
            if not prm.px:
                continue
            v = curves.value((e.get("params") or {}).get(prm.name, prm.default), t)
            v = max((abs(float(x)) for x in v), default=0.0) if isinstance(v, (list, tuple)) else abs(float(v or 0.0))
            reach += k * v * unit * (H / 1080 if prm.px == "1080" else 1.0)
    return reach


def backdrop_crop(reach, edges, w, h):
    """(x0, y0, x1, y1) the device px (end exclusive) of a w x h picture that 套用至背景's effects need round the pixel box
    edges (edge_box), reading reach px round each (backdrop_reach); None: the whole picture."""
    if reach is None:
        return None
    pad = math.ceil(reach) + BACKDROP_PAD
    x0, y0, x1, y1 = edges
    out = max(0, x0 - pad), max(0, y0 - pad), min(w, x1 + 1 + pad), min(h, y1 + 1 + pad)
    return None if out == (0, 0, w, h) else out


def draft_factor(reach):
    """How much smaller 套用至背景 is worked out while a layer is dragged (Renderer.draft): its effects reading far round
    each pixel (a big blur) look the same from a smaller picture, scaled back up; 1: at full size."""
    if reach is None or reach < DRAFT_REACH:
        return 1
    return 4 if reach >= 4 * DRAFT_REACH else 2


def repeat_edges(img, edges):
    """img with what lies outside pixel box edges (edge_box) made of the box's edge pixels, repeated (Repeat Edge Pixels)."""
    x0, y0, x1, y1 = edges
    if (x0, y0, x1, y1) == (0, 0, img.width() - 1, img.height() - 1):
        return img
    out = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    out = out.copy() if out.cacheKey() == img.cacheKey() else out        # (img is left as it is)
    a = np.ndarray((out.height(), out.width()), np.uint32, buffer=out.bits(), strides=(out.bytesPerLine(), 4))
    a[:y0] = a[y0]
    a[y1 + 1:] = a[y1]
    a[:, :x0] = a[:, x0:x0 + 1]
    a[:, x1 + 1:] = a[:, x1:x1 + 1]
    return out


def placed(rect, place, bw, bh):
    """rect (a picture in its bw x bh frame, centred on 0) where a component's image parameter
    puts it (components.PLACE: centre in half-frame units, y up; size as fractions)."""
    if not place:
        return rect
    w, h = place.get("w", 1.0), place.get("h", 1.0)
    cx, cy = place.get("cx", 0.0) * bw / 2, -place.get("cy", 0.0) * bh / 2
    return QRectF(rect.left() * w + cx, rect.top() * h + cy, rect.width() * w, rect.height() * h)


def matte_time(comp, t, fps):
    """Compound time for a mask at clip time t: the same, held at the compound's last frame."""
    return min(max(0.0, t), max(0.0, (comp.get("duration_us") or 0) - US / fps))


QUIET_CLIPS = 4          # 時間降噪 clips whose pictures are kept for the next frame (Renderer.quiet_layers)


def temporal_merge(arrs, strength):
    """時間降噪 (filters/_temporal_merge.glsl on the card): arrs[0] (premultiplied RGBA uint8, the frame now) averaged a pixel at a
    time with arrs[1:], each weighted by how like it it is (exp(-d^2 / 2 strength^2), d^2: the mean of the colours' squared differences, premultiplied,
and 4 x alpha's)."""
    c0 = arrs[0].astype(np.float32) / 255.0
    acc, wsum = c0.copy(), np.ones(c0.shape[:2] + (1,), np.float32)
    h2 = max(strength * strength, 1e-6)
    for a in arrs[1:]:
        ci = a.astype(np.float32) / 255.0
        e = ci - c0                                      # (premultiplied, alpha too: a clear frame is not taken)
        w = np.exp(-((e[..., :3] ** 2).mean(-1, keepdims=True) + 4 * e[..., 3:] ** 2) / (2 * h2))
        acc += ci * w
        wsum += w
    return (acc / wsum * 255.0).round().clip(0, 255).astype(np.uint8)


def image_to_array(img):
    """QImage -> H x W x 4 uint8 RGBA, premultiplied (a copy)."""
    im = img.convertToFormat(QImage.Format_RGBA8888_Premultiplied)
    w, h = im.width(), im.height()
    return np.ndarray((h, w, 4), np.uint8, buffer=im.constBits(), strides=(im.bytesPerLine(), 4, 1)).copy()


def array_to_image(arr):
    h, w = arr.shape[:2]
    im = QImage(np.ascontiguousarray(arr).data, w, h, w * 4, QImage.Format_RGBA8888_Premultiplied).copy()
    return im.convertToFormat(QImage.Format_ARGB32_Premultiplied)


def _weight_image(weight, w, h):
    """An H x W weight (0..1, floats) as a picture whose alpha is it (premultiplied black)."""
    a = np.clip(np.asarray(weight, np.float32) * 255 + 0.5, 0, 255).astype(np.uint32)
    arr = np.ascontiguousarray(np.broadcast_to(a.reshape(h, w) << 24, (h, w)))
    return QImage(arr.data, w, h, w * 4, QImage.Format_ARGB32_Premultiplied).copy()


def lerp_images(under, over, weight, invert=False):
    """under where weight is 0, over where it is 1, in between between them (premultiplied, every channel) - as numpy's
    round(under + (over - under) * weight), within a level or two, by Qt's raster: 10x and more as fast. weight: a number,
    an H x W array of them, or a picture (its alpha); invert: 1 - weight. The same size, all three."""
    src = QImage.Format_ARGB32_Premultiplied
    if isinstance(weight, (int, float, np.floating)):
        w = 1.0 - float(weight) if invert else float(weight)
        out = under.convertToFormat(src) if under.format() != src else under.copy()
        q = QPainter(out)
        q.setCompositionMode(QPainter.CompositionMode_Source)          # (with an opacity: dest + (src - dest) * opacity)
        q.setOpacity(max(0.0, min(1.0, w)))
        q.drawImage(0, 0, over)
        q.end()
        return out
    if isinstance(weight, np.ndarray):
        weight = _weight_image(weight, under.width(), under.height())
    keep = over.convertToFormat(src) if over.format() != src else over.copy()
    q = QPainter(keep)
    q.setCompositionMode(QPainter.CompositionMode_DestinationOut if invert else QPainter.CompositionMode_DestinationIn)
    q.drawImage(0, 0, weight)
    q.end()
    out = under.convertToFormat(src) if under.format() != src else under.copy()
    q = QPainter(out)
    q.setCompositionMode(QPainter.CompositionMode_DestinationIn if invert else QPainter.CompositionMode_DestinationOut)
    q.drawImage(0, 0, weight)
    q.setCompositionMode(QPainter.CompositionMode_Plus)
    q.drawImage(0, 0, keep)
    q.end()
    return out


def rounded_path(disp, radii):
    """A (w, h) frame round its centre with corners (top left, top right, bottom right, bottom
    left) of these radii, as a QPainterPath (y down)."""
    w, h = disp
    tl, track, br, bl = radii
    x0, y0, x1, y1 = -w / 2, -h / 2, w / 2, h / 2
    path = QPainterPath()
    path.moveTo(x0 + tl, y0)
    path.lineTo(x1 - track, y0)
    path.arcTo(x1 - 2 * track, y0, 2 * track, 2 * track, 90, -90)
    path.lineTo(x1, y1 - br)
    path.arcTo(x1 - 2 * br, y1 - 2 * br, 2 * br, 2 * br, 0, -90)
    path.lineTo(x0 + bl, y1)
    path.arcTo(x0, y1 - 2 * bl, 2 * bl, 2 * bl, 270, -90)
    path.lineTo(x0, y0 + tl)
    path.arcTo(x0, y0, 2 * tl, 2 * tl, 180, -90)
    path.closeSubpath()
    return path


def level_camera(cam, tracks, fps, t_us, level, names, scene):
    """The camera a level of planes is seen with at t_us, or None for a flat level: the topmost 相機 object (camera.is_clip) that is playing,
    else the level's own cam, else - with a 相機 object somewhere in the level (scene: camera.has_clips(tracks)) - the default camera (which
    changes nothing). The level is drawn through the perspective when camera.on() says so of it. level: project.level_tracks; names: the
    global parameters then."""
    if cam and cam.get("free"):
        return cam
    if not scene:                                              # (no 相機 object in the level at any time: none to look for at this one,
        return cam                                             #  on every track of every level of every frame)
    for track in reversed(tracks):
        if track["kind"] == "audio" or not project.visible(track, level):
            continue
        for c in reversed(clips_at(track["clips"], t_us, fps)):
            if camera.is_clip(c):
                c = propexpr.at(c, t_us - c["start_us"], names)
                return camera.from_clip(c, project.stepped(c, t_us - c["start_us"]))
    return cam if camera.on(cam, t_us) else {"on": True}


def group_content(g, W, H, t_us=None, fps=30.0, names=None):
    """A group as compound-like content: its tracks on a canvas the size of its level. t_us: its time, whose 自動排版 is wanted
    (layoutrun.shown; None: the layers as they are stored); names: the global parameters then."""
    tracks = g["tracks"] if t_us is None else layoutrun.shown(g, W, H, t_us, fps, names)
    return {"width": W, "height": H, "tracks": tracks, "group": True, "matte": g.get("matte"),
            "anchor": project.group_anchor(g), "camera": g.get("camera"), "duration_us": (g.get("compound") or g)["duration_us"]}


BOOLEAN_NOT = project.BOOLEAN_NOT


def clip_outline(c, t, W, H, fps=30.0, depth=0, scale=1.0):
    """(QPainterPath of clip c at its time t, in its own space (centre origin, y down), colour #rrggbb[aa]) when it is a shape, a text
    or a boolean group, else None - what 路徑運算 takes."""
    if depth > 8:
        return None
    if c.get("asset") and c["asset"].get("family") not in BOOLEAN_NOT:
        q = assets.at(c["asset"], t)
        qp = vector.parse_d(assets.outline_d(q, q["w"], q["h"]))
        qp.translate(-q["w"] / 2, -q["h"] / 2)
        return qp, q.get("color") or "#ffffff"
    if c["type"] == "text":
        layers = vector.text_layers(textvars.clip_spec(c, t, TEXT_FIELDS, fps), H)
        if layers:
            return layers[0].path, assets.hex_of(layers[0].fill) if layers[0].fill else "#ffffff"
    elif project.is_group(c) and (c.get("matte") or {}).get("boolean"):
        got = boolean_path(group_content(c, W, H, project.source_time(c, t), fps), project.source_time(c, t), W, H, fps, depth + 1, scale)
        if got:
            return got[0].translated(-W / 2, -H / 2), got[1]
    return None


def boolean_path(comp, t_us, W, H, fps=30.0, depth=0, scale=1.0):
    """(QPainterPath in canvas px (top left origin), colour) of a boolean group's content at group time t_us: its operands (shapes,
    texts, boolean groups on its picture tracks, the bottom track's first) put where they are drawn - their own transforms, keyframes
    and all - and combined by the group's operation; painted as the first operand. None when nothing is there. scale: picture px
    per canvas px where it is drawn (curves are made of lines finer than a picture px: vector.combine_paths)."""
    op = (comp.get("matte") or {}).get("boolean") or "union"
    paths, colour = [], None
    for tr_ in project.matte_tracks(comp["tracks"]):
        if tr_.get("hidden"):
            continue
        for c in sorted(tr_["clips"], key=lambda k: k["start_us"]):
            if not on_frame(c, t_us, fps):
                continue
            t = project.stepped(c, t_us - c["start_us"])
            got = clip_outline(c, t, W, H, fps, depth, scale)
            if got is None:
                continue
            paths.append(clip_world(c, t, W, H).map(got[0]))
            colour = colour or got[1]
    if not paths:
        return None
    path = vector.combine_paths(op, paths, scale)
    return (path, colour) if not path.isEmpty() else None


def px_scale(p):
    """Picture px per unit of painter p's present transform (the larger way)."""
    m = p.worldTransform()
    return max(math.hypot(m.m11(), m.m12()), math.hypot(m.m21(), m.m22()), 1e-9)


def boolean_image(path, colour, scale):
    """(QImage, QRectF in canvas px) of a combined outline filled with colour, `scale` picture px per canvas px."""
    rect = path.boundingRect().adjusted(-2, -2, 2, 2)
    s = min(scale, 8192 / max(rect.width(), rect.height(), 1.0))
    img = QImage(max(1, math.ceil(rect.width() * s)), max(1, math.ceil(rect.height() * s)), QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    q = QPainter(img)
    q.setRenderHints(QPainter.Antialiasing)
    q.scale(s, s)
    q.translate(-rect.topLeft())
    q.fillPath(path, vector._qcolor_of(colour))
    q.end()
    return img, rect


def clip_world(c, t, W, H):
    """Clip space (centre origin, y down) -> canvas, as draw_clip places a clip at clip time t."""
    tf = c.get("transform") or {}
    v = lambda k, d: curves.value(tf.get(k, d), t)
    return QTransform().translate(*project.centre_px(project.placed_tf(c, t, W, H), t, W, H)).rotate(v("rotation", 0.0)) \
        .scale(v("scale", 1.0) * (-1 if curves.on(tf.get("flip_h"), t) else 1),
               curves.value(tf.get("scale_y", tf.get("scale", 1.0)), t) * (-1 if curves.on(tf.get("flip_v"), t) else 1))


class SvgDraw:
    """(Renderer.sharp) an SVG drawn from its vectors where a picture of it would go. steady: it is drawn so at every size
    (not one with 邊緣淡出, which is a raster once it is big on the screen)."""
    __slots__ = ("svg", "steady")

    def __init__(self, svg, steady=True):
        self.svg = svg
        self.steady = steady

    def draw(self, r, q, rect):
        if r.svg_log is not None:                    # (None in place of one that is not the same at every size)
            r.svg_log.append((self.svg, QRectF(rect), q.worldTransform(), q.opacity(), q.compositionMode(), q.hasClipping())
                             if self.steady else None)
        r.draw_cropped(q, rect, self.svg.render)


class Square:
    """(Renderer.sharp) a picture shown larger than its own size: its pixels drawn as squares."""
    __slots__ = ("img",)

    def __init__(self, img):
        self.img = img

    def draw(self, r, q, rect):
        r.draw_cropped(q, rect, lambda lp, rc: lp.drawImage(rc, self.img), smooth=False)


def asset_rect(q, bw, bh):
    """Where a built-in asset's picture (parameters q, as assets.at gives them) goes for a
    bw x bh frame centred on the origin: larger by the outline that reaches out of it."""
    pad = assets.overflow(q)
    kx, ky = bw / max(q["w"], 1e-9), bh / max(q["h"], 1e-9)
    return QRectF(-bw / 2 - pad * kx, -bh / 2 - pad * ky, bw + 2 * pad * kx, bh + 2 * pad * ky)


def quantize(scale):
    """The next step of 2^(1/4) at or above scale: text drawn at most 19% larger than shown."""
    return 2 ** (math.ceil(math.log2(scale) * 4 - 1e-9) / 4)


def mask_path(mask, t, disp):
    """The visible area of a mask in the clip's own coordinates (centre origin, y down)."""
    v = lambda k, d: curves.value(mask.get(k, d), t)
    dw, dh = disp
    w, h = v("w", 1.0) * dw, v("h", 1.0) * dh
    shape = QPainterPath()
    kind = v("kind", "rectangle")
    if kind == "line":                                  # keeps the side above the line
        shape.addRect(QRectF(-BIG, -BIG, 2 * BIG, BIG))
    elif kind == "mirror":
        shape.addRect(QRectF(-BIG, -h / 2, 2 * BIG, h))
    elif kind == "circle":
        shape.addEllipse(QPointF(0, 0), w / 2, h / 2)
    else:
        shape.addRect(QRectF(-w / 2, -h / 2, w, h))
    xf = QTransform().translate(v("cx", 0.0) * dw / 2, -v("cy", 0.0) * dh / 2).rotate(v("rotation", 0.0))
    path = xf.map(shape)
    if v("invert", False):
        everything = QPainterPath()
        everything.addRect(QRectF(-BIG, -BIG, 2 * BIG, 2 * BIG))
        path = everything.subtracted(path)
    return path


def matte_ids(tracks):
    """Ids of the 只當遮罩 (matte_only) clips on tracks: drawn while a 軌道 mask reads those tracks."""
    return frozenset(c["id"] for t in tracks for c in t["clips"] if c.get("matte_only"))


def on_frame(c, t_us, fps):
    """Whether clip c shows at time t_us: both rounded to frames, so a clip that starts where
    the playhead is (start_us rounded to whole us) shows on that frame and not on its end one."""
    f = round(t_us * fps / US)
    return round(c["start_us"] * fps / US) <= f < round((c["start_us"] + c["duration_us"]) * fps / US)


_ORDER = {}              # id(a track's clips) -> (its length, its first and last clip, whether it is in order). The list itself is not
#                          kept: thousands of lists of a project closed since - each with all its clips - stayed in memory
ORDER_KEPT = 4096
HALVE_FROM = 24           # (a shorter list is looked through)


def in_order(clips):
    """Whether a track's clips are in order of start and of end (a track keeps them so - edit.py sorts them - and none
    inside another: a transition's overlap leaves the ends in order too). Looked at once for each list (again when it
    gets longer or shorter or another first or last clip): an old file might not have them so."""
    n = len(clips)
    got = _ORDER.get(id(clips))
    if got is not None and got[0] == n and got[1] is clips[0] and got[2] is clips[-1]:
        return got[3]
    ok = True
    prev_s = prev_e = -math.inf
    for c in clips:
        s = c["start_us"]
        e = s + c["duration_us"]
        if s < prev_s or e < prev_e:
            ok = False
            break
        prev_s, prev_e = s, e
    if len(_ORDER) >= ORDER_KEPT:
        _ORDER.clear()
    _ORDER[id(clips)] = (n, clips[0], clips[-1], ok)
    return ok


def _clip_end(c):
    return c["start_us"] + c["duration_us"]


def _clip_start(c):
    return c["start_us"]


def clips_at(clips, t_us, fps):
    """The clips of a track's list that show at t_us (on_frame), in their order: found by halving, so a frame of a
    timeline of tens of thousands of clips does not go through all of them (each frame did, for the picture, the camera
    and the canvas boxes)."""
    if len(clips) < HALVE_FROM or not in_order(clips):
        return [c for c in clips if on_frame(c, t_us, fps)]
    pad = US / fps + 1                                   # (on_frame rounds to frames: a frame either side)
    i = bisect.bisect_left(clips, t_us - pad, key=_clip_end)
    j = bisect.bisect_right(clips, t_us + pad, lo=i, key=_clip_start)
    return [c for c in clips[i:j] if on_frame(c, t_us, fps)]


def frame_count(view):
    return max(1, round(view["duration_us"] * view["fps"] / US))


def qimage_rgba_bytes(img):
    """Bytes of an image as RGBA8888 (for tests and comparisons)."""
    im = img.convertToFormat(QImage.Format_RGBA8888)
    return bytes(im.constBits())[: im.width() * im.height() * 4], im.width(), im.height()
