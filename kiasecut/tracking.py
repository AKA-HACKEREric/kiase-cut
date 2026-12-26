"""動態追蹤 (motion tracking): follow one, two or four points of a video clip from frame to frame, then write what they did as
keyframes onto something else (AE's tracker, without OpenCV: numpy only, so it runs on every platform the app does).

A clip's tracking lives in clip["track"]:
    {"n": 1 | 2 | 4,                 how many points (4: the corners of a plane: upper left, upper right, lower right, lower left)
     "size": 0.05, "search": 0.12,   the pattern box and the search box, as fractions of the picture's width
     "points": [[u, v], ...],        where the points were put (0 - 1 across the clip's own picture, y down) ...
     "t": us,                        ... at this clip time
     "samples": [[t_us, [[u, v, score], ...]], ...]}    where tracking found them, by clip time (sorted)

Tracking (Tracker) reads the clip's frames in order with one ffmpeg (grey, at most READ_W wide) and looks for each point's
pattern inside its search box by normalised cross-correlation (FFT), to a fraction of a pixel (a parabola through the best
score and its neighbours). The pattern is the one taken where the point was put; when the best score falls under ADAPT the
pattern is taken again from the frame just found (the thing slowly turns or changes light); under LOST the point is lost and
tracking stops there. The search box starts where the point would be if it kept its last frame's motion.

Applying (apply()): the points' canvas positions through the tracked clip's transform at each frame, and from them
    position    the target's 位置 follows the points' middle
    transform   位置, 旋轉 and 縮放 follow the first two points (the line between them)
    mask        the target's own mask (shape: centre, angle, size; 路徑: every node) the same way
    corners     the four corners of a 透視 effect on the target (one is put on it when it has none)
everything relative to the reference frame (the playhead's): the target stays where it is there and moves as the points move.
Every frame tracked becomes a keyframe (the target's earlier keys of those values are replaced).
"""
import json
import math
import subprocess

import numpy as np

from . import curves, edit, project, upright
from .build import find_ffmpeg, find_ffprobe
from .i18n import tr

US = 1_000_000
READ_W = 1280                   # frames are read at most this wide (grey)
ADAPT = 0.80                    # a best score under this: the pattern is taken again from the frame found
LOST = 0.45                     # under this: the point is lost
DEFAULT = {"n": 1, "size": 0.05, "search": 0.12}
CORNER_PIN = "builtin:nodes/corner_pin"
CORNER_KEYS = ("p_ul", "p_ur", "p_lr", "p_ll")      # (the 4 points' order: upper left, upper right, lower right, lower left)
WHATS = ("position", "transform", "mask", "corners")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class TrackError(edit.EditError):
    pass


# ----- the data on the clip

def default_points(n):
    """Where new points are put: in the middle (two: side by side; four: a square, clockwise from the upper left)."""
    if n == 1:
        return [[0.5, 0.5]]
    if n == 2:
        return [[0.4, 0.5], [0.6, 0.5]]
    return [[0.4, 0.4], [0.6, 0.4], [0.6, 0.6], [0.4, 0.6]]


def new_track(n=1, old=None):
    """A clip's tracking with n points (the sizes of `old` kept)."""
    tr_ = dict(DEFAULT)
    if old:
        tr_.update({k: old[k] for k in ("size", "search") if k in old})
    tr_.update({"n": int(n), "points": default_points(int(n)), "t": 0, "samples": []})
    return tr_


def sample_at(track, t_us, tol_us=1):
    """The sample at clip time t_us (within tol_us), or None."""
    best = None
    for s in track.get("samples") or []:
        if abs(s[0] - t_us) <= tol_us and (best is None or abs(s[0] - t_us) < abs(best[0] - t_us)):
            best = s
    return best


def points_at(track, t_us, tol_us=1):
    """[[u, v]] of the points at clip time t_us: the sample there, else where they were put."""
    s = sample_at(track, t_us, tol_us)
    if s is not None:
        return [[p[0], p[1]] for p in s[1]]
    return [list(p) for p in track["points"]]


def put_points(track, t_us, pts, tol_us=1):
    """The points moved by hand at clip time t_us: tracking starts from there (and a sample there takes them)."""
    track["points"] = [[float(u), float(v)] for u, v in pts]
    track["t"] = int(t_us)
    s = sample_at(track, t_us, tol_us)
    if s is not None:
        s[1] = [[float(u), float(v), 1.0] for u, v in pts]
    return track


def merge_samples(track, new):
    """Samples [(t_us, [[u, v, score]])] found by tracking put into the track (those at the same times replaced)."""
    got = {int(s[0]): s for s in track.get("samples") or []}
    for t, pts in new:
        got[int(t)] = [int(t), [[round(float(u), 6), round(float(v), 6), round(float(sc), 3)] for u, v, sc in pts]]
    track["samples"] = [got[t] for t in sorted(got)]
    return track


# ----- matching

def _crop(img, cx, cy, half):
    """The square of img round (cx, cy) (whole px), 2 * half + 1 across, the edge pixels repeated past the picture."""
    h, w = img.shape
    ys = np.clip(np.arange(cy - half, cy + half + 1), 0, h - 1)
    xs = np.clip(np.arange(cx - half, cx + half + 1), 0, w - 1)
    return img[np.ix_(ys, xs)]


def ncc(search, pattern):
    """The normalised cross-correlation of pattern at every place it fits wholly in search (-1 - 1): (sh - ph + 1, sw - pw + 1)."""
    s = search.astype(np.float64)
    p = pattern.astype(np.float64)
    ph, pw = p.shape
    sh, sw = s.shape
    n = ph * pw
    p = p - p.mean()
    pn = math.sqrt(float((p * p).sum()))
    fh, fw = sh + ph - 1, sw + pw - 1
    corr = np.fft.irfft2(np.fft.rfft2(s, (fh, fw)) * np.conj(np.fft.rfft2(p, (fh, fw))), (fh, fw))[:sh - ph + 1, :sw - pw + 1]
    ii = np.pad(s, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    ii2 = np.pad(s * s, ((1, 0), (1, 0))).cumsum(0).cumsum(1)

    def box(a):
        return a[ph:, pw:] - a[:-ph, pw:] - a[ph:, :-pw] + a[:-ph, :-pw]
    total, total2 = box(ii), box(ii2)
    var = np.maximum(total2 - total * total / n, 0.0)
    den = np.sqrt(var) * pn
    out = np.where(den > 1e-6 * n, corr / np.maximum(den, 1e-12), 0.0)
    return np.clip(out, -1.0, 1.0)


def _peak(a, i):
    """Where a parabola through a[i - 1], a[i], a[i + 1] peaks, from i (-0.5 - 0.5)."""
    if i <= 0 or i >= len(a) - 1:
        return 0.0
    d = a[i - 1] - 2 * a[i] + a[i + 1]
    return 0.0 if abs(d) < 1e-12 else max(-0.5, min(0.5, 0.5 * (a[i - 1] - a[i + 1]) / d))


def find(img, pattern, x, y, reach):
    """Where pattern (a square, odd across) is best in img near (x, y) px - at most `reach` px away: (x, y, score)."""
    half = pattern.shape[0] // 2
    cx, cy = int(round(x)), int(round(y))
    search = _crop(img, cx, cy, half + int(reach))
    score = ncc(search, pattern)
    j, i = np.unravel_index(int(np.argmax(score)), score.shape)
    best = float(score[j, i])
    fx_ = _peak(score[j, :], i)
    fy = _peak(score[:, i], j)
    r = int(reach)
    return cx + (i - r) + fx_, cy + (j - r) + fy, best


# ----- reading the frames

def probe(path):
    """(width, height, frames a second) of a video file."""
    exe = find_ffprobe()
    if not exe:
        raise TrackError(tr("找不到 ffprobe"))
    out = subprocess.run([exe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,avg_frame_rate,r_frame_rate:" + upright.PROBED,
                          "-of", "json", path], capture_output=True, timeout=30, creationflags=NO_WINDOW)
    try:
        st = json.loads(out.stdout)["streams"][0]
        w, h = upright.size(int(st["width"]), int(st["height"]), upright.video_turn(st))
    except (ValueError, KeyError, IndexError) as exc:
        raise TrackError(tr("讀不到這個影片")) from exc
    rate = 0.0
    for key in ("avg_frame_rate", "r_frame_rate"):
        a, _, b = str(st.get(key, "0/1")).partition("/")
        try:
            rate = float(a) / float(b or 1)
        except (ValueError, ZeroDivisionError):
            rate = 0.0
        if rate > 0:
            break
    return w, h, rate or 30.0


class Frames:
    """Grey frames of a video file from source time s0 on, in order: get(s) is the one nearest s. The file's frames are taken to be
    at whole steps of 1 / rate from 0 (ffmpeg's -ss starts on the first one at or after s0)."""

    def __init__(self, path, size, rate, s0_us):
        exe = find_ffmpeg()
        if not exe:
            raise TrackError(tr("找不到 ffmpeg"))
        self.w, self.h = size
        self.rate = rate
        self.s0 = max(0, int(s0_us))
        self.first = math.ceil(self.s0 / US * rate - 1e-6)      # (the number of the first frame ffmpeg sends)
        self.n = -1
        self.frame = None
        self.proc = subprocess.Popen([exe, "-v", "error", "-ss", f"{self.s0 / US:.6f}", "-i", path, "-an", "-sn",
                                      "-vf", f"scale={self.w}:{self.h}:flags=area,format=gray", "-f", "rawvideo", "-"],
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)

    def _next(self):
        need = self.w * self.h
        buf = self.proc.stdout.read(need)
        if len(buf) < need:
            return False
        self.frame = np.frombuffer(buf, np.uint8).reshape(self.h, self.w).astype(np.float32)
        self.n += 1
        return True

    def get(self, s_us):
        """The frame nearest source time s_us (not before the last one given), or None past the end."""
        want = max(0, round(s_us / US * self.rate) - self.first)
        while self.n < want:
            if not self._next():
                return self.frame if self.n >= 0 and want - self.n <= 1 else None
        return self.frame

    def abort(self):
        """From another thread: who waits for ffmpeg's next frame gets none, at once."""
        self.proc.kill()

    def close(self):
        try:
            self.proc.kill()
            self.proc.wait(timeout=5)
        except Exception:
            pass


def read_size(w, h):
    """The size frames are read at: at most READ_W wide, even."""
    k = min(1.0, READ_W / max(w, 1))
    return max(2, int(w * k) // 2 * 2), max(2, int(h * k) // 2 * 2)


# ----- tracking

class Cancelled(Exception):
    pass


def clip_frame_times(clip, t0_us, t1_us, fps):
    """Clip times of the frames from t0 to t1 (either way), on the timeline's frame grid."""
    step = US / fps
    k0, k1 = round(t0_us / step), round(t1_us / step)
    d = 1 if k1 >= k0 else -1
    return [round(k * step) for k in range(k0, k1 + d, d)]


def track(clip, track_data, t0_us, t1_us, fps, progress=None, cancelled=None, reading=None):
    """Follow the clip's points from clip time t0_us to t1_us (backwards when t1 < t0), one frame of the timeline at a time.
    The first frame's sample is where the points are there. progress(t_us, [[u, v, score]]) after each frame found; cancelled() -> True stops (what was found so far is kept).
    reading(frames): given each thing that reads the file (Frames), whose abort() ends the wait for a frame from another thread: together with cancelled().
    -> (samples [(t_us, [[u, v, score]])], why it stopped: "end" / "lost" / "cancelled" / "no_frame")."""
    media = clip.get("media") or {}
    if clip.get("type") != "video" or not media.get("path") or clip.get("asset"):
        raise TrackError(tr("動態追蹤只能用在影片片段"))
    t0_us = int(min(max(t0_us, 0), clip["duration_us"]))
    t1_us = int(min(max(t1_us, 0), clip["duration_us"]))
    times = [t for t in clip_frame_times(clip, t0_us, t1_us, fps) if t < clip["duration_us"]]     # (the clip's end is no frame of its own)
    if len(times) < 2:
        return [], "end"
    vw, vh, rate = probe(media["path"])
    w, h = read_size(vw, vh)
    pts = [[u * w, v * h] for u, v in points_at(track_data, times[0], round(US / fps / 2))]
    half = max(4, int(track_data.get("size", DEFAULT["size"]) * w / 2))
    reach = max(2, int(track_data.get("search", DEFAULT["search"]) * w / 2) - half)
    forward = times[-1] > times[0]
    srcs = [project.source_time(clip, t) for t in times]
    out = []
    if forward:
        chunks = [(0, len(times))]
    else:                                         # backwards: read a stretch forwards, then go through it the other way
        chunks, i = [], 0
        while i < len(times):
            chunks.append((i, min(len(times), i + max(2, int(fps)))))
            i = chunks[-1][1] - 1 if chunks[-1][1] < len(times) else len(times)
    patterns, vel, why = None, [[0.0, 0.0] for _ in pts], "end"
    first = True
    for a, b in chunks:
        lo = min(srcs[a:b])
        fr = Frames(media["path"], (w, h), rate, lo - US / rate / 2)
        try:
            if reading:
                reading(fr)
            if forward:
                frames = None
                order = range(a, b)
            else:
                want = sorted(range(a, b), key=lambda k: srcs[k])
                frames = {}
                for k in want:
                    f = fr.get(srcs[k])
                    if f is None:
                        break
                    frames[k] = f
                order = range(a, b)
            for k in order:
                if cancelled and cancelled():
                    return out, "cancelled"
                img = fr.get(srcs[k]) if frames is None else frames.get(k)
                if img is None:
                    return out, "cancelled" if cancelled and cancelled() else "no_frame"
                if first:                          # the frame the points were put on: the patterns (and a sample: where they are there)
                    patterns = [_crop(img, int(round(x)), int(round(y)), half) for x, y in pts]
                    first = False
                    out.append((times[k], [[x / w, y / h, 1.0] for x, y in pts]))
                    continue
                if not (a == chunks[0][0] or k != a):
                    continue                       # (a chunk's first frame is the last one of the chunk before)
                found = []
                for i, (x, y) in enumerate(pts):
                    nx, ny, score = find(img, patterns[i], x + vel[i][0], y + vel[i][1], reach)
                    if score < LOST:
                        return out, "lost"
                    vel[i] = [nx - x, ny - y]
                    pts[i] = [nx, ny]
                    if score < ADAPT:
                        patterns[i] = _crop(img, int(round(nx)), int(round(ny)), half)
                    found.append([nx / w, ny / h, score])
                out.append((times[k], found))
                if progress:
                    progress(times[k], found)
        finally:
            fr.close()
    return out, why


# ----- applying

def _geo():
    from . import canvasgeo                # (Qt's QTransform: imported only when applying)
    return canvasgeo


def canvas_point(clip, t, W, H, u, v):
    """Where (u, v) across the clip's picture is on the canvas at clip time t (canvas px, y down)."""
    from PySide6.QtCore import QPointF
    b = _geo().Box(clip, W, H, t)
    q = b.xf().map(QPointF((u - 0.5) * b.dw, (v - 0.5) * b.dh))
    return q.x(), q.y()


def local_point(clip, t, W, H, x, y):
    """A canvas point (px) in a clip's own frame at clip time t: (lx, ly) from its centre, clip px, y down; (dw, dh)."""
    from PySide6.QtCore import QPointF
    b = _geo().Box(clip, W, H, t)
    inv, ok = b.xf().inverted()
    q = inv.map(QPointF(x, y))
    return (q.x(), q.y()), (b.dw, b.dh)


def _angle(a, b):
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))


def _unwrap(prev, deg):
    while deg - prev > 180:
        deg -= 360
    while deg - prev < -180:
        deg += 360
    return deg


def plan(level, src_id, target_id, what, ref_us, W, H):
    """What applying writes: {(group, key): [(target clip time, value)]} (keys only where the target is). ref_us: the reference
    frame, the tracked clip's time (the sample nearest it). No change made."""
    _, src = edit.find(level, src_id)
    _, tgt = edit.find(level, target_id)
    tk = src.get("track") or {}
    samples = tk.get("samples") or []
    if not samples:
        raise TrackError(tr("還沒有追蹤資料：先按 ▶▶ 或 ◀◀ 追蹤"))
    n = int(tk.get("n", 1))
    if what == "transform" and n < 2:
        raise TrackError(tr("跟著旋轉和縮放要兩個以上的追蹤點"))
    if what == "corners" and n != 4:
        raise TrackError(tr("透視的四個角要四個追蹤點"))
    if what == "mask" and not tgt.get("mask"):
        raise TrackError(tr("目標片段沒有遮罩"))
    shift = edit.abs_start(level, src_id) - edit.abs_start(level, target_id)
    ref = min(samples, key=lambda s: abs(s[0] - ref_us))

    def canvas(s):
        return [canvas_point(src, s[0], W, H, p[0], p[1]) for p in s[1]]
    ref_pts = canvas(ref)
    rt = ref[0] + shift                                    # (the reference frame in the target's time)
    rows = [(s[0] + shift, canvas(s)) for s in samples if 0 <= s[0] + shift <= tgt["duration_us"]]
    if not rows:
        raise TrackError(tr("目標片段和追蹤的時間沒有重疊"))
    out = {}

    def add(group, key, t, value):
        out.setdefault((group, key), []).append((int(t), value))

    def mid(ps):
        return (sum(p[0] for p in ps) / len(ps), sum(p[1] for p in ps) / len(ps))

    def turn_scale(ps, prev):
        if n < 2:
            return 0.0, 1.0
        d0 = math.dist(ref_pts[0], ref_pts[1]) or 1.0
        return _unwrap(prev, _angle(ps[0], ps[1]) - _angle(ref_pts[0], ref_pts[1])), math.dist(ps[0], ps[1]) / d0
    if what in ("position", "transform"):
        tf = tgt.get("transform", {})
        x0, y0 = curves.value(tf.get("x", 0.0), rt), curves.value(tf.get("y", 0.0), rt)
        r0 = curves.value(tf.get("rotation", 0.0), rt)
        s0 = curves.value(tf.get("scale", 1.0), rt)
        sy0 = curves.value(tf["scale_y"], rt) if "scale_y" in tf else None
        m0 = mid(ref_pts[:2]) if what == "transform" else mid(ref_pts)
        prev = 0.0
        for t, ps in rows:
            m = mid(ps[:2]) if what == "transform" else mid(ps)
            add("transform", "x", t, round(x0 + (m[0] - m0[0]) / (W / 2), 6))
            add("transform", "y", t, round(y0 - (m[1] - m0[1]) / (H / 2), 6))
            if what == "transform":
                prev, k = turn_scale(ps, prev)
                add("transform", "rotation", t, round(r0 + prev, 4))
                add("transform", "scale", t, round(s0 * k, 6))
                if sy0 is not None:
                    add("transform", "scale_y", t, round(sy0 * k, 6))
    elif what == "mask":
        m = tgt["mask"]
        (l0, (dw, dh)) = local_point(tgt, rt, W, H, *mid(ref_pts))
        prev = 0.0
        if m.get("kind") == "path":
            paths0 = curves.value(m.get("paths"), rt) or []
            for t, ps in rows:
                (lc, _) = local_point(tgt, t, W, H, *mid(ps))
                prev, k = turn_scale(ps, prev)
                add("mask", "paths", t, _moved_paths(paths0, l0, lc, prev, k, dw, dh))
        else:
            cx0, cy0 = curves.value(m.get("cx", 0.0), rt), curves.value(m.get("cy", 0.0), rt)
            rot0 = curves.value(m.get("rotation", 0.0), rt)
            w0, h0 = curves.value(m.get("w", 1.0), rt), curves.value(m.get("h", 1.0), rt)
            for t, ps in rows:
                (lc, _) = local_point(tgt, t, W, H, *mid(ps))
                add("mask", "cx", t, round(cx0 + (lc[0] - l0[0]) / (dw / 2), 6))
                add("mask", "cy", t, round(cy0 - (lc[1] - l0[1]) / (dh / 2), 6))
                if n >= 2:
                    prev, k = turn_scale(ps, prev)
                    add("mask", "rotation", t, round(rot0 + prev, 4))
                    add("mask", "w", t, round(w0 * k, 6))
                    add("mask", "h", t, round(h0 * k, 6))
    elif what == "corners":
        for t, ps in rows:
            for key, (x, y) in zip(CORNER_KEYS, ps):
                (l, (dw, dh)) = local_point(tgt, t, W, H, x, y)
                add("fx", key, t, [round(l[0] / dw + 0.5, 6), round(0.5 - l[1] / dh, 6)])
    else:
        raise TrackError(f"unknown target {what}")
    return out


def _moved_paths(paths, l0, lc, deg, k, dw, dh):
    """A 路徑 mask's parts (0 - 1, y down) moved as the points moved: from l0 to lc (clip px), turned by deg and scaled by k
    round there."""
    c, s = math.cos(math.radians(deg)) * k, math.sin(math.radians(deg)) * k
    out = []
    for part in paths:
        nodes = []
        for nd in part["nodes"]:
            x, y = (nd[0] - 0.5) * dw - l0[0], (nd[1] - 0.5) * dh - l0[1]
            px, py = x * c - y * s + lc[0], x * s + y * c + lc[1]
            hs = []
            for hx, hy in ((nd[2], nd[3]), (nd[4], nd[5])):
                hx, hy = hx * dw, hy * dh
                hs += [round((hx * c - hy * s) / dw, 6), round((hx * s + hy * c) / dh, 6)]
            nodes.append([round(px / dw + 0.5, 6), round(py / dh + 0.5, 6), *hs, *nd[6:]])
        out.append({"nodes": nodes, "closed": bool(part.get("closed", True))})
    return out


def apply(level, src_id, target_id, what, ref_us, W, H):
    """Write plan()'s keys onto the target (an edit: run it through the undo history). corners: on the target's last 透視 effect,
    or a new one. -> the target clip."""
    keys = plan(level, src_id, target_id, what, ref_us, W, H)
    _, tgt = edit.find(level, target_id)
    fx_group = None
    if what == "corners":
        pins = [e for e in tgt.get("effects") or [] if e.get("filter") == CORNER_PIN]
        e = pins[-1] if pins else edit.add_effect(level, target_id, CORNER_PIN)
        fx_group = "fx:" + e["id"]
    for (group, key), rows in keys.items():
        g = fx_group if group == "fx" else group
        if len(rows) == 1:
            edit.set_param(level, target_id, g, key, rows[0][1])
            continue
        edit.set_keys(level, target_id, g, key, _thin(rows))
    return tgt


def _thin(rows):
    """Keys [t, value, 0, 0, 0, 0] (linear between: no handles), two at the same time made one."""
    out, last = [], None
    for t, v in sorted(rows, key=lambda r: r[0]):
        if last is not None and t - last <= edit.KEY_TOL_US:
            continue
        out.append([t, v, 0.0, 0.0, 0.0, 0.0])
        last = t
    return out


def set_track(level, clip_id, data):
    """Edit: a clip's tracking (None: none)."""
    _, c = edit.find(level, clip_id)
    if data is None:
        c.pop("track", None)
    else:
        if c.get("type") != "video":
            raise edit.EditError(tr("動態追蹤只能用在影片片段"))
        c["track"] = json.loads(json.dumps(data))
    return c



# ----- as values of the global parameter rack (rack.py: a parameter's "track")
#
# p["track"] = {"clip": clip id, "what": "offset" | "position" | "rotation" | "scale", "ref_us": clip time or None}
#     offset     vec2: where the points' middle is now less where it is at the centre frame (ref_us; None: the first frame
#                tracked) - 0, 0 there; canvas px, y up
#     position   vec2: where the points' middle is, canvas px from the canvas' centre, y up
#     rotation   number: how far the line from the first point to the second has turned since the centre frame (degrees,
#                clockwise on the screen, as a clip's 旋轉)
#     scale      number: how many times as long that line is as at the centre frame
# The parameter's time is its timeline's; the clip's own time is that less where the clip starts in its level. Before the
# first frame tracked and after the last the points stay where they were.

RACK_WHATS = {"offset": "vec2", "position": "vec2", "rotation": "number", "scale": "number"}
RACK_NAMES = {"offset": "offset", "position": "pos", "rotation": "rot", "scale": "scale"}


def find_clip(root, clip_id):
    """(the level holding the clip - a timeline or a compound -, the clip, its start in that level) or None."""
    for comp in (root.get("compounds") or {}).values():
        if not isinstance(comp, dict) or not comp.get("tracks"):
            continue
        for c, s in edit._level_starts(comp["tracks"]):
            if c["id"] == clip_id:
                return comp, c, s
    for c, s in edit._level_starts(root.get("tracks") or []):         # (a project of the older shape: its tracks at the top)
        if c["id"] == clip_id:
            return root, c, s
    return None


def points_between(samples, t_us):
    """[[u, v]] at clip time t_us: between two samples, along the line from one to the other."""
    import bisect
    times = [s[0] for s in samples]
    i = bisect.bisect_left(times, t_us)
    if i < len(times) and times[i] == t_us:
        return [[p[0], p[1]] for p in samples[i][1]]
    if i == 0:
        return [[p[0], p[1]] for p in samples[0][1]]
    if i >= len(times):
        return [[p[0], p[1]] for p in samples[-1][1]]
    a, b = samples[i - 1], samples[i]
    k = (t_us - a[0]) / max(1, b[0] - a[0])
    return [[pa[0] + (pb[0] - pa[0]) * k, pa[1] + (pb[1] - pa[1]) * k] for pa, pb in zip(a[1], b[1])]


def rack_value(root, spec, t_us):
    """What a parameter following tracking is at timeline time t_us (a [x, y] or a number), or None when there is nothing
    to follow (the clip is gone, or has nothing tracked)."""
    found = find_clip(root, spec.get("clip"))
    if found is None:
        return None
    level, c, start = found
    tk = c.get("track") or {}
    samples = tk.get("samples") or []
    what = spec.get("what", "offset")
    if not samples or what not in RACK_WHATS:
        return None
    W, H = level.get("width") or root.get("width", 1920), level.get("height") or root.get("height", 1080)
    ref = spec.get("ref_us")
    ref = samples[0][0] if ref is None else int(ref)

    def canvas(t):
        return [canvas_point(c, t, W, H, u, v) for u, v in points_between(samples, t)]
    t = t_us - start
    now = canvas(t)
    if what == "position":
        m = (sum(p[0] for p in now) / len(now), sum(p[1] for p in now) / len(now))
        return [round(m[0] - W / 2, 4), round(H / 2 - m[1], 4)]
    was = canvas(ref)
    if what == "offset":
        m = (sum(p[0] for p in now) / len(now), sum(p[1] for p in now) / len(now))
        m0 = (sum(p[0] for p in was) / len(was), sum(p[1] for p in was) / len(was))
        return [round(m[0] - m0[0], 4), round(m0[1] - m[1], 4)]
    if len(now) < 2:
        return 0.0 if what == "rotation" else 1.0
    if what == "rotation":
        d = _angle(now[0], now[1]) - _angle(was[0], was[1])
        return round((d + 180.0) % 360.0 - 180.0, 4)
    d0 = math.dist(was[0], was[1])
    return round(math.dist(now[0], now[1]) / d0, 6) if d0 > 1e-9 else 1.0


def set_rack_track(root, rid, spec):
    """Edit: the tracking a rack parameter follows; None: none (it is its own value again)."""
    p = edit._rack_param(root, rid)
    if spec is None:
        p.pop("track", None)
        return p
    from . import rack
    what = spec.get("what")
    if what not in RACK_WHATS or rack.kind_of(p) != RACK_WHATS[what]:
        raise TrackError(tr("這個參數的類型不能跟這個追蹤量"))
    if find_clip(root, spec.get("clip")) is None:
        raise TrackError(tr("找不到追蹤的片段"))
    p["track"] = {"clip": spec["clip"], "what": what, "ref_us": None if spec.get("ref_us") is None else int(spec["ref_us"])}
    p.pop("lfo", None)
    p.pop("sound", None)
    return p


def set_rack_ref(root, rid, ref_us):
    """Edit: the centre frame (偏移 0) of a parameter following tracking, in its clip's time; None: the first frame tracked."""
    p = edit._rack_param(root, rid)
    if not p.get("track"):
        raise TrackError(tr("這個參數沒有跟著追蹤"))
    p["track"]["ref_us"] = None if ref_us is None else int(ref_us)
    return p


def make_rack_params(root, clip_id):
    """Edit: rack parameters following a clip's tracking - trackN_offset, trackN_pos, and with two points or more trackN_rot,
    trackN_scale (N the first number free). -> their names."""
    found = find_clip(root, clip_id)
    if found is None:
        raise TrackError(tr("找不到追蹤的片段"))
    tk = found[1].get("track") or {}
    if not tk.get("samples"):
        raise TrackError(tr("還沒有追蹤資料：先按 ▶▶ 或 ◀◀ 追蹤"))
    from . import rack
    taken = {p["name"] for p in rack.params(root)}
    i = 1
    while any(f"track{i}_{n}" in taken for n in RACK_NAMES.values()):
        i += 1
    whats = ["offset", "position"] + (["rotation", "scale"] if int(tk.get("n", 1)) >= 2 else [])
    names = []
    for what in whats:
        kind = RACK_WHATS[what]
        p = edit.add_rack_param(root, f"track{i}_{RACK_NAMES[what]}", None, kind)
        set_rack_track(root, p["id"], {"clip": clip_id, "what": what, "ref_us": None})
        names.append(p["name"])
    return names
