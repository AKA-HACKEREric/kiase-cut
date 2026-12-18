"""The video pictures of a clip that plays slower than its file or backwards: 補格 (project.frame_interp) and
backwards reading, between the renderers and their video_frame(path, us, w, h).

A clip with 補格 "nearest" (the default) that plays forwards asks video_frame as it always has. Otherwise the frames
it needs are kept here (Frames.kept, by file, size and frame number):
- 補格 "blend" / "flow": at a time between frame j and j + 1 of the file both are read (forwards: j, then j + 1) and
  mixed - cross-faded, or with 光流 each moved along the motion between them (OpenCV's DIS optical flow, worked out at
  FLOW_SIDE px at most and kept; the two pictures are warped to the time between as Super SloMo's linear
  approximation does, then cross-faded). Without OpenCV (it is optional: not on Android) "flow" blends. The GPU
  preview's pictures (videoreader.YuvImage) are mixed plane by plane and stay YUV; others as RGBA arrays, the last
  few of them kept (at 0.1x one pair is mixed some 25 times).
- backwards (a 曲線變速 under 0, project.plays_backwards): the readers only read forwards (a step back starts a new
  stream - with a picture from the engine first, 200 ms and more at 1080p). So the frames a backwards stretch shows
  (project.reverse_ranges) are kept as forward play reads them on its way to the turn - every one of them, also those
  a faster forward play passes over (the stream decodes them anyway) - and going back finds them there. Where one is
  not kept (play started inside the stretch, or it did not fit), it is read forwards with the frames before it, as far
  back as the stretch goes and the memory allows (back_count), all kept.
What it mixed is kept too (Frames.mixed), so dragging the playhead back over it does not work it out again. A picture
that only stands in for the frame (the preview's while the playhead is dragged: scrub.py) sets Frames.rough as it is
given; such pictures are used but not kept, and a backwards read stops at the first one (the frame itself is asked
for then)."""
import collections
import math

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from . import project, videoreader

_cv2 = False                                  # OpenCV once looked for (optional: 光流 falls back to blending); False: not yet


def cv():
    """The cv2 module, or None (imported when first needed: it takes a while)."""
    global _cv2
    if _cv2 is False:
        try:
            import cv2
        except ImportError:
            cv2 = None
        _cv2 = cv2
    return _cv2

US = 1_000_000
KEEP_BYTES = 768 * 1024 * 1024                # decoded frames kept here at most
FLOW_SIDE = 640                               # the longest side the motion between two frames is worked out at
FLOW_KEEP = 24                                # motion fields kept (two of FLOW_SIDE px: 3 MB each)
MIXED_KEEP = 24                               # mixed pictures kept
PLAIN_KEEP = 8                                # frames kept for 補格 alone (not for a backwards stretch): the two it mixes are what counts
STEPS = 64                                    # how finely the time between two frames is told apart (what is kept)


def has_flow():
    """Whether 光流 can be worked out here (OpenCV is installed)."""
    if _cv2 is False:
        import importlib.util
        return importlib.util.find_spec("cv2") is not None
    return _cv2 is not None


def to_array(pic):
    """An RGBA uint8 array (h, w, 4) of a QImage or a videoreader.YuvImage: a copy of its own (a view of the picture's
    memory would outlive a picture made here - a YUV one's RGBA, a converted one's - and read what took its place)."""
    img = pic.toImage() if hasattr(pic, "toImage") else pic
    if img.format() != QImage.Format_RGBA8888:
        img = img.convertToFormat(QImage.Format_RGBA8888)
    w, h = img.width(), img.height()
    a = np.frombuffer(img.constBits(), np.uint8, count=img.bytesPerLine() * h).reshape(h, img.bytesPerLine())
    return a[:, :w * 4].reshape(h, w, 4).copy()


def to_image(a):
    h, w = a.shape[:2]
    a = np.ascontiguousarray(a)
    return QImage(a.data, w, h, w * 4, QImage.Format_RGBA8888).copy()


def blend(a, b, t):
    """a and b cross-faded at t (0: a, 1: b): uint8 arrays of one shape."""
    cv2 = cv()
    if cv2 is not None:
        return cv2.addWeighted(a, 1.0 - t, b, t, 0.0)
    k = int(round(t * 256))
    return ((a.astype(np.uint16) * (256 - k) + b.astype(np.uint16) * k + 128) >> 8).astype(np.uint8)


def planes(pic):
    """(Y (h, w), UV (h / 2, w / 2, 2)) uint8 arrays of a videoreader.YuvImage: views of its own memory."""
    w, h = pic.w, pic.h
    return (np.frombuffer(pic.data, np.uint8, count=w * h).reshape(h, w),
            np.frombuffer(pic.data, np.uint8, offset=w * h).reshape(h // 2, w // 2, 2))


def motion(a, b):
    """(flow a -> b, flow b -> a) of RGBA (or grey) arrays a and b: float32 (h, w, 2) at FLOW_SIDE px at most, in its
    own px."""
    cv2 = cv()
    h, w = a.shape[:2]
    k = min(1.0, FLOW_SIDE / max(w, h))
    size = (max(8, round(w * k)), max(8, round(h * k)))
    grey = lambda x: x if x.ndim == 2 else cv2.cvtColor(x, cv2.COLOR_RGBA2GRAY)
    ga = cv2.resize(grey(a), size, interpolation=cv2.INTER_AREA)
    gb = cv2.resize(grey(b), size, interpolation=cv2.INTER_AREA)
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    return dis.calc(ga, gb, None), dis.calc(gb, ga, None)


_grids = {}


def _grid(w, h):
    """(h, w, 2) float32 of each pixel's x, y."""
    g = _grids.get((w, h))
    if g is None:
        if len(_grids) > 4:
            _grids.clear()
        gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
        g = _grids[(w, h)] = np.dstack([gx, gy])
    return g


def _maps(flows, t, w, h):
    """The remap maps that take a picture w x h at time 0, and one at time 1, to time t: the flows from t to each (Super
    SloMo's linear approximation from the two flows), worked out at the flows' size and only then made w x h (numpy at
    w x h took 40 ms a frame at 1080p; OpenCV's resize and add take 2)."""
    cv2 = cv()
    f01, f10 = flows
    sh, sw = f01.shape[:2]
    scale = np.array([w / sw, h / sh], np.float32)
    out = []
    for ft in (-(1 - t) * t * f01 + t * t * f10, (1 - t) * (1 - t) * f01 - t * (1 - t) * f10):
        big = cv2.resize(ft * scale, (w, h), interpolation=cv2.INTER_LINEAR)
        out.append(cv2.add(big, _grid(w, h), dst=big))
    return out


def _moved(x, m):
    cv2 = cv()
    return cv2.remap(x, m, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def warp(a, b, flows, t):
    """The picture between a (t 0) and b (t 1) at t, a and b moved along flows (motion(a, b)), then cross-faded."""
    h, w = a.shape[:2]
    m0, m1 = _maps(flows, t, w, h)
    return blend(_moved(a, m0), _moved(b, m1), t)


def warp_yuv(a, b, flows, t):
    """warp of two YuvImages of one size and colours, plane by plane (the picture stays YUV: the GPU preview draws it as it
    draws a decoded one, and nothing is turned into RGBA here)."""
    w, h = a.w, a.h
    (ya, ca), (yb, cb) = planes(a), planes(b)
    m0, m1 = _maps(flows, t, w, h)
    c0, c1 = _maps(flows, t, w // 2, h // 2)
    y = blend(_moved(ya, m0), _moved(yb, m1), t)
    c = blend(_moved(ca, c0), _moved(cb, c1), t)
    return videoreader.YuvImage(w, h, a.matrix, a.full, bytearray(y.tobytes() + c.tobytes()))


def blend_yuv(a, b, t):
    data = blend(np.frombuffer(a.data, np.uint8), np.frombuffer(b.data, np.uint8), t)
    return videoreader.YuvImage(a.w, a.h, a.matrix, a.full, bytearray(data.tobytes()))


def _yuv_pair(a, b):
    """Whether a and b are YUV pictures that can be mixed as they are."""
    Y = videoreader.YuvImage
    return isinstance(a, Y) and isinstance(b, Y) and (a.w, a.h, a.matrix, a.full) == (b.w, b.h, b.matrix, b.full)


def _size_of(pic):
    return (pic.width(), pic.height()) if hasattr(pic, "width") and callable(pic.width) else (pic.w, pic.h)


def _same_size(a, b):
    """a and b at the smaller one's size (QImages)."""
    a = a.toImage() if hasattr(a, "toImage") else a
    b = b.toImage() if hasattr(b, "toImage") else b
    w, h = min((a.width(), a.height()), (b.width(), b.height()), key=lambda s: s[0] * s[1])
    fit = lambda q: q if (q.width(), q.height()) == (w, h) else q.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return fit(a), fit(b)


def _bytes(pic):
    """The memory a picture holds (a YUV one: 1.5 bytes a pixel)."""
    data = getattr(pic, "data", None)
    if isinstance(data, (bytes, bytearray)):
        return len(data)
    w, h = _size_of(pic)
    return w * h * 4


class Frames:
    def __init__(self, fetch):
        self.fetch = fetch                    # video_frame(path, us, w, h) -> picture or None (read when called)
        self.kept = collections.OrderedDict()     # (path, w, h, frame) -> picture
        self.kept_bytes = 0
        self.mixed = collections.OrderedDict()    # (path, w, h, frame, step, mode) -> QImage
        self.rough_seen = False                   # a stand-in was given since video() began
        self.flows = collections.OrderedDict()    # (path, w, h, frame) -> motion()
        self.arrays = collections.OrderedDict()   # id(picture) -> (picture, to_array of it): the last few mixed
        self.sized = (None, None)                 # (a, b, the two made one size): the last pair of two sizes
        self.rough = False                        # set by video_frame when what it gives only stands in for the frame
        self.last = {}                            # (path, w, h) -> the frame read last (forwards from there costs nothing)
        self.frame_bytes = {}                     # (path, w, h) -> what one of its pictures holds
        self.plain = collections.OrderedDict()    # the keys of kept that are there for 補格 alone (PLAIN_KEEP of them)

    @staticmethod
    def at(j, fps):
        """A source time inside frame j (a quarter in: no rounding takes it to the frame before or after)."""
        return int((j + 0.25) * US / fps)

    def video(self, c, path, us, t, w, h):
        """The picture clip c shows of video `path` at source time us (clip time t), asked for at w x h."""
        mode = project.frame_interp(c)
        if project.frozen(c) is not None:
            return self.fetch(path, us, w, h)
        back = project.plays_backwards(c, t)
        lo = next((a for a, b in project.reverse_ranges(c) if a - US / 10 <= us <= b + US / 10), None)
        if mode == "nearest" and lo is None:
            self.last.pop((path, w, h), None)         # (read past this class: where the stream is is not known here)
            return self.fetch(path, us, w, h)
        inf = videoreader.info(path)
        fps = (inf or {}).get("fps") or 0
        if fps <= 0:
            return self.fetch(path, us, w, h)
        how = "back" if back else "ahead" if lo is not None else "plain"
        lo = None if lo is None else max(0, math.floor(lo * fps / US) - 1)
        x = max(0.0, us * fps / US)
        j = math.floor(x + 1e-3)
        f = x - j
        if mode == "nearest" or f < 0.5 / STEPS:
            return self._frame(path, j, fps, w, h, how, lo)
        if f > 1 - 0.5 / STEPS:
            return self._frame(path, j + 1, fps, w, h, how, lo)
        step = round(f * STEPS)
        if mode == "flow" and cv() is None:
            mode = "blend"
        key = (path, w, h, j, step, mode)
        hit = self.mixed.get(key)
        if hit is not None:
            self.mixed.move_to_end(key)
            return hit
        self.rough_seen = False
        a = self._frame(path, j, fps, w, h, how, lo)
        b = self._frame(path, j + 1, fps, w, h, how, lo)
        rough = self.rough_seen
        if a is None or b is None:
            return a if b is None else b
        if _size_of(a) != _size_of(b):                # (one from the engine, at the file's size, one from a stream: the
            if self.sized[0] is not a or self.sized[1] is not b:     # smaller size - leaving one unmixed held it for a whole frame)
                self.sized = (a, b) + _same_size(a, b)
            a, b = self.sized[2:]
        t_mix = step / STEPS
        yuv = _yuv_pair(a, b)
        pa, pb = (a, b) if yuv else (self._array(a), self._array(b))
        if mode == "flow":
            fkey = (path, w, h, j)
            flows = None if rough else self.flows.get(fkey)
            if flows is None:
                flows = motion(planes(a)[0], planes(b)[0]) if yuv else motion(pa, pb)
                if not rough:
                    self.flows[fkey] = flows
                while len(self.flows) > FLOW_KEEP:
                    self.flows.popitem(last=False)
            else:
                self.flows.move_to_end(fkey)
            out = warp_yuv(a, b, flows, t_mix) if yuv else to_image(warp(pa, pb, flows, t_mix))
        else:
            out = blend_yuv(a, b, t_mix) if yuv else to_image(blend(pa, pb, t_mix))
        if rough:
            return out
        self.mixed[key] = out
        while len(self.mixed) > MIXED_KEEP:
            self.mixed.popitem(last=False)
        return out

    def _array(self, pic):
        """to_array(pic), kept for the next few calls: at 0.1x the same two frames are mixed some 25 times."""
        hit = self.arrays.get(id(pic))
        if hit is not None and hit[0] is pic:
            self.arrays.move_to_end(id(pic))
            return hit[1]
        a = to_array(pic)
        self.arrays[id(pic)] = (pic, a)
        while len(self.arrays) > 4:
            self.arrays.popitem(last=False)
        return a

    def back_count(self, path, w, h):
        """How many frames a backwards read of the file at w x h may keep: half of what is kept at most."""
        one = self.frame_bytes.get((path, w, h)) or w * h * 4
        return max(2, KEEP_BYTES // 2 // max(1, one))

    def _frame(self, path, j, fps, w, h, how="plain", lo=None):
        """Frame j of the file (kept here). how: "plain" - read it; "ahead" (forward play over what a backwards stretch
        shows) - with the frames after the one read last, so that every frame of the stretch is kept; "back" - when it
        is not kept, with the frames before it down to frame lo (the stretch's start) as far as back_count allows."""
        key = (path, w, h, j)
        hit = self.kept.get(key)
        if hit is not None:
            self.kept.move_to_end(key)
            if key in self.plain:
                self.plain.move_to_end(key)
            return hit
        first = j
        prev = self.last.get((path, w, h))
        if how == "ahead" and prev is not None and prev < j <= prev + 2 * fps:
            first = max(prev + 1, lo if lo is not None else 0)
        elif how == "back":
            first = max(0, j - self.back_count(path, w, h) + 1, lo if lo is not None else 0)
        got = None
        for i in range(first, j + 1):
            if (path, w, h, i) in self.kept:
                continue
            self.rough = False
            got = self.fetch(path, self.at(i, fps), w, h)
            if self.rough:                            # (a stand-in: not kept, and the frame itself is what is wanted now)
                self.rough_seen = True
                if i != j:
                    self.rough = False
                    got = self.fetch(path, self.at(j, fps), w, h)
                    self.rough_seen = self.rough
                    if not self.rough and got is not None:
                        self._keep(key, got)
                self.last.pop((path, w, h), None)
                return got
            if got is not None:
                self._keep((path, w, h, i), got, how == "plain")
        if first <= j:
            self.last[(path, w, h)] = j
        return self.kept.get(key, got)

    def _keep(self, key, pic, plain=False):
        n = _bytes(pic)
        self.frame_bytes[key[:3]] = n
        self.kept[key] = pic
        self.kept_bytes += n
        if plain:
            self.plain[key] = True
            while len(self.plain) > PLAIN_KEEP:
                self._drop(self.plain.popitem(last=False)[0])
        else:
            self.plain.pop(key, None)
        while self.kept_bytes > KEEP_BYTES and len(self.kept) > 2:
            self._drop(next(iter(self.kept)))

    def _drop(self, key):
        old = self.kept.pop(key, None)
        self.plain.pop(key, None)
        if old is not None:
            self.kept_bytes -= _bytes(old)

    def clear(self):
        self.last.clear()
        self.kept.clear()
        self.plain.clear()
        self.kept_bytes = 0
        self.mixed.clear()
        self.flows.clear()
        self.arrays.clear()
        self.sized = (None, None)
