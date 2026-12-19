"""防手震 (video stabilisation): the 防手震 effect (filters/stabilize.glsl) holds what an analysis found, and its settings turn that
into how each frame is moved back.

Analysis (analyse): the clip's frames are read in order, grey and small (ANALYSE_W wide), and the camera's motion from each frame
to the next is found as a similarity (move, turn, zoom): the whole frame matched first, smaller still, for the rough move; then a
grid of patches is followed into the next frame (tracking.find) and a similarity fitted to them, the patches that disagree (a
thing moving on its own) dropped. Chained, they are the camera's path:

    e["analysis"] = {"source": "auto" | "track", "frames": [[clip time us, x, y, angle, scale], ...]}

x, y: where the frame's middle has gone, as fractions of the frame's width (y down); angle: degrees (clockwise on the screen);
scale: times. Or the path is the clip's 動態追蹤 points (track_path): one point moves it, two turn and zoom it too.

Settings (the effect's parameters, SETTINGS; regenerate() runs after a change of any, no new analysis): 方式 平滑 (the path
smoothed over 平滑 seconds: shakes go, the camera's own moves stay) or 鎖定 (as if on a tripod: the first frame's place), which
of 位置 / 旋轉 / 縮放 to set right, and the edge: 自動放大 (zoomed in just so far that no frame shows its edge, times 再放大) or
不放大 (what is uncovered is left empty). They become keyframes of the hidden parameters sx, sy, ang, sk (one a frame) and zm (the edge's zoom): the
shader samples each frame through that move (stabilize.glsl). The clip's own 位置 / 縮放 / 旋轉 are never touched; switching the
effect off shows the clip as it was.
"""
import math

import numpy as np

from . import project, tracking
from .i18n import tr

US = 1_000_000
REF = "builtin:stabilize"
ANALYSE_W = 640                   # frames are read this wide (at most) to find the motion
ROUGH_W = 160                     # and this wide for the rough move of the whole frame
GRID = (8, 5)                     # patches across and down
HALF = 12                         # a patch is 2 * HALF + 1 px (at ANALYSE_W)
REACH = 10                        # px each patch looks round where the rough move puts it
MIN_SCORE = 0.6                   # patches matched worse are not used
ANCHOR_EVERY = 12                 # frames matched to the same anchor frame
MOST_ZOOM = 2.0                   # 自動放大 never zooms in more than this
SETTINGS = ("basis", "mode", "smoothing", "fix_pos", "fix_rot", "fix_scale", "edge", "more_zoom")
KEYED = ("sx", "sy", "ang", "sk", "zm")


class StabilizeError(tracking.TrackError):
    pass


# ----- the motion of the camera ---------------------------------------------------------------------------------------------

def fit_similarity(a, b):
    """The similarity (A, B, tx, ty: x' = A x - B y + tx, y' = B x + A y + ty) taking points a (N x 2) to b; least squares,
    then again without the points it misses by more than three times the median (at least 1.5 px). None with fewer than 3."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    keep = np.ones(len(a), bool)
    sol = None
    for _ in range(3):
        if keep.sum() < 3:
            return sol
        x, y = a[keep, 0], a[keep, 1]
        n = len(x)
        m = np.zeros((2 * n, 4))
        m[0::2] = np.stack([x, -y, np.ones(n), np.zeros(n)], 1)
        m[1::2] = np.stack([y, x, np.zeros(n), np.ones(n)], 1)
        rhs = b[keep].reshape(-1)
        sol = np.linalg.lstsq(m, rhs, rcond=None)[0]
        A, B, tx, ty = sol
        pred = np.stack([A * a[:, 0] - B * a[:, 1] + tx, B * a[:, 0] + A * a[:, 1] + ty], 1)
        err = np.hypot(*(pred - b).T)
        limit = max(1.5, 3.0 * float(np.median(err[keep])))
        new = err <= limit
        if (new == keep).all():
            break
        keep = new
    return sol


def compose(f, g):
    """f after g, both (A, B, tx, ty)."""
    A1, B1, x1, y1 = f
    A2, B2, x2, y2 = g
    return (A1 * A2 - B1 * B2, A1 * B2 + B1 * A2, A1 * x2 - B1 * y2 + x1, B1 * x2 + A1 * y2 + y1)


def _small(img, w):
    """img (H x W float) shrunk to w across (box average over whole steps)."""
    k = max(1, img.shape[1] // w)
    h2, w2 = img.shape[0] // k, img.shape[1] // k
    return img[:h2 * k, :w2 * k].reshape(h2, k, w2, k).mean(axis=(1, 3)), k


def frame_motion(prev, cur, pred=(1.0, 0.0, 0.0, 0.0)):
    """(A, B, tx, ty) from frame prev to cur (grey, same size), about the frame's middle, px, or None when too few patches
    agree. pred: the motion expected (its turn and zoom guide where each patch is looked for)."""
    guess = (pred[2], pred[3])
    h, w = prev.shape
    sp, k = _small(prev, ROUGH_W)
    sc, _ = _small(cur, ROUGH_W)
    sh, sw = sp.shape
    top, left = sh // 5, sw // 5
    pattern = sp[top: sh - top, left: sw - left]
    ph, pw = pattern.shape
    reach = max(2, sw // 8)
    big = np.pad(sc, reach, mode="edge")                       # (padded: a window may reach past the frame)
    y0 = min(max(0, top + int(round(guess[1] / k))), big.shape[0] - ph - 2 * reach)
    x0 = min(max(0, left + int(round(guess[0] / k))), big.shape[1] - pw - 2 * reach)
    score = tracking.ncc(big[y0:y0 + ph + 2 * reach, x0:x0 + pw + 2 * reach], pattern)
    j, i = np.unravel_index(int(np.argmax(score)), score.shape)
    rough = (float((x0 + i - reach) - left) * k, float((y0 + j - reach) - top) * k)
    gx, gy = GRID
    src, dst = [], []
    cx, cy = (w - 1) / 2, (h - 1) / 2
    for a in range(gx):
        for b in range(gy):
            x = w * (0.1 + 0.8 * (a + 0.5) / gx)
            y = h * (0.1 + 0.8 * (b + 0.5) / gy)
            pat = tracking._crop(prev, int(round(x)), int(round(y)), HALF)
            if pat.std() < 2.0:                     # (a flat patch says nothing)
                continue
            px, py = x - cx, y - cy                 # (where pred's turn and zoom, with the rough move, put it)
            ex = pred[0] * px - pred[1] * py + rough[0] + cx
            ey = pred[1] * px + pred[0] * py + rough[1] + cy
            nx, ny, s = tracking.find(cur, pat, ex, ey, REACH)
            if s >= MIN_SCORE:
                src.append((x - cx, y - cy))
                dst.append((nx - cx, ny - cy))
    sol = fit_similarity(src, dst)
    if sol is None:
        return None
    return tuple(float(v) for v in sol)


def analyse(clip, fps, progress=None, cancelled=None):
    """The camera's path through the clip: [[clip time us, x, y, angle, scale]] (see the module's note). progress(done, total);
    cancelled() -> True stops (StabilizeError)."""
    media = clip.get("media") or {}
    if clip.get("type") != "video" or not media.get("path") or clip.get("asset"):
        raise StabilizeError(tr("防手震只能用在影片片段"))
    times = [t for t in tracking.clip_frame_times(clip, 0, clip["duration_us"], fps) if t < clip["duration_us"]]
    if len(times) < 2:
        raise StabilizeError(tr("片段太短了"))
    vw, vh, rate = tracking.probe(media["path"])
    k = min(1.0, ANALYSE_W / max(vw, 1))
    w, h = max(2, int(vw * k) // 2 * 2), max(2, int(vh * k) // 2 * 2)
    srcs = [project.source_time(clip, t) for t in times]
    order = sorted(range(len(times)), key=lambda i: srcs[i])   # (in the file's order, read once: a clip played backwards too)
    fr = tracking.Frames(media["path"], (w, h), rate, min(srcs) - US / rate / 2)
    ident = (1.0, 0.0, 0.0, 0.0)
    cams = {}
    anchor = prev = None                                       # (frames are matched to an anchor frame, a new one every ANCHOR_EVERY:
    anchor_cam, rel, cam, since = ident, ident, ident, 0       # the small errors of each match do not add up frame after frame)
    try:                                                       # (only the anchor and the frame before are kept: a long clip fits)
        for n, i in enumerate(order):
            if cancelled and cancelled():
                raise StabilizeError(tr("停止了"))
            f = fr.get(srcs[i])
            f = f.copy() if f is not None else None
            if anchor is None or f is None:
                if f is not None:
                    anchor, prev, anchor_cam, rel, cam, since = f, f, cam, ident, cam, 0
                cams[i] = cam
                continue
            m = frame_motion(anchor, f, rel)
            if m is None and since > 1:                        # (the anchor too far: from the frame before)
                anchor, anchor_cam, rel, since = prev, cam, ident, 0
                m = frame_motion(anchor, f, rel)
            rel = m if m is not None else rel                  # (nothing to go by: as the frame before)
            cam = compose(rel, anchor_cam)
            cams[i] = cam
            prev, since = f, since + 1
            if since >= ANCHOR_EVERY:
                anchor, anchor_cam, rel, since = f, cam, ident, 0
            if progress and n % 10 == 0:
                progress(n, len(times))
    finally:
        fr.close()
    path = []
    for i, t in enumerate(times):
        A, B, tx, ty = cams.get(i, cam)
        path.append([t, tx / w, ty / w, math.degrees(math.atan2(B, A)), math.hypot(A, B)])
    return path


def track_path(clip):
    """The camera's path from the clip's 動態追蹤 points (one: its move; two or more: the first two's middle, turn and length), or
    StabilizeError when it has none."""
    tk = clip.get("track") or {}
    samples = tk.get("samples") or []
    if len(samples) < 2:
        raise StabilizeError(tr("這個片段還沒有追蹤資料：先在「追蹤」面板追蹤"))
    media = clip.get("media") or {}
    aspect = float(media.get("height") or 9) / float(media.get("width") or 16)
    out = []
    first = None
    for t, pts in samples:
        if len(pts) >= 2:
            (u0, v0), (u1, v1) = pts[0][:2], pts[1][:2]
            mx, my = (u0 + u1) / 2, (v0 + v1) * aspect / 2
            ang = math.degrees(math.atan2((v1 - v0) * aspect, u1 - u0))
            ln = math.hypot(u1 - u0, (v1 - v0) * aspect)
        else:
            mx, my, ang, ln = pts[0][0], pts[0][1] * aspect, 0.0, 1.0
        if first is None:
            first = (mx, my, ang, ln or 1.0)
        out.append([int(t), mx - first[0], my - first[1], ang - first[2], (ln / first[3]) if first[3] else 1.0])
    return out


# ----- the settings: how each frame is moved back -----------------------------------------------------------------------------

def _gauss(v, sigma):
    """v (1-D) smoothed with a Gaussian of sigma samples, its ends held (no pull towards 0)."""
    if sigma <= 0 or len(v) < 3:
        return np.array(v, float)
    r = int(min(len(v), math.ceil(sigma * 3)))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    p = np.pad(np.asarray(v, float), r, mode="edge")
    return np.convolve(p, k, mode="valid")


def _unwrap(deg):
    return np.degrees(np.unwrap(np.radians(np.asarray(deg, float))))


def corrections(path, settings, fps):
    """{t: (dx, dy, da, k)} the frames are moved by (fractions of the width, degrees, times) so that the path becomes the one the
    settings want."""
    a = np.array([[p[1], p[2], p[3], math.log(max(p[4], 1e-6))] for p in path], float)
    a[:, 2] = _unwrap(a[:, 2])
    if settings.get("mode", "平滑") == "鎖定":
        want = np.repeat(a[:1], len(a), axis=0)
    else:
        sigma = max(0.0, float(settings.get("smoothing", 1.0))) * fps / 3.0
        want = np.stack([_gauss(a[:, i], sigma) for i in range(4)], 1)
    d = want - a
    if not settings.get("fix_pos", True):
        d[:, :2] = 0.0
    if not settings.get("fix_rot", True):
        d[:, 2] = 0.0
    if not settings.get("fix_scale", True):
        d[:, 3] = 0.0
    return {int(p[0]): (float(x), float(y), float(r), math.exp(float(s))) for p, (x, y, r, s) in zip(path, d)}


def needed_zoom(corr, aspect):
    """How far a frame must be zoomed in (about its middle) so that none of corr's moves shows its edge; at most MOST_ZOOM."""
    hw, hh = 0.5, 0.5 * aspect
    corners = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
    worst = 1.0
    for dx, dy, da, k in corr.values():
        c, s = math.cos(math.radians(-da)), math.sin(math.radians(-da))
        lo, hi = 1.0, MOST_ZOOM
        inside = lambda z: all(abs(px) <= hw + 1e-9 and abs(py) <= hh + 1e-9 for px, py in _sampled(corners, dx, dy, c, s, k, z))
        if inside(1.0):
            continue
        if all(abs(px) <= hw + 1e-9 and abs(py) <= hh + 1e-9 for px, py in _sampled(corners, dx, dy, c, s, k, hi)):
            for _ in range(30):                      # (the smallest zoom whose corners all fall inside the frame)
                mid = (lo + hi) / 2
                if all(abs(px) <= hw + 1e-9 and abs(py) <= hh + 1e-9 for px, py in _sampled(corners, dx, dy, c, s, k, mid)):
                    hi = mid
                else:
                    lo = mid
        worst = max(worst, hi)
    return min(worst, MOST_ZOOM)


def _sampled(corners, dx, dy, c, s, k, zoom):
    """Where the output's corners are read from in the frame (the shader's mapping), fractions of the width."""
    out = []
    for qx, qy in corners:
        x, y = qx / zoom - dx, qy / zoom - dy
        out.append(((c * x - s * y) / k, (s * x + c * y) / k))
    return out


def keys(path, settings, fps, aspect):
    """{"sx" / "sy" / "ang" / "zm": keyframes} the shader reads, a key a frame (linear between)."""
    corr = corrections(path, settings, fps)
    zoom = 1.0
    if settings.get("edge", "自動放大") == "自動放大":
        zoom = min(MOST_ZOOM * 2, needed_zoom(corr, aspect) * max(1.0, float(settings.get("more_zoom", 1.0))))
    out = {k: [] for k in KEYED}
    for t in sorted(corr):
        dx, dy, da, k = corr[t]
        for name, v in (("sx", dx), ("sy", dy), ("ang", da), ("sk", k)):
            out[name].append([t, round(v, 6), 0.0, 0.0, 0.0, 0.0])
    got = {name: ({"keys": ks} if len(ks) > 1 else (ks[0][1] if ks else (1.0 if name == "sk" else 0.0))) for name, ks in out.items() if name != "zm"}
    got["zm"] = round(zoom, 6)
    return got


def settings_of(e):
    from . import fx
    d = fx.get(REF)
    p = e.get("params") or {}
    return {q.name: p.get(q.name, q.default) for q in d.params if q.name in SETTINGS}


def regenerate(clip, e, fps):
    """The effect's hidden keys again from its analysis (or the clip's 追蹤點, when its 依據 says so) and its settings."""
    s = settings_of(e)
    if s.get("basis") == "追蹤點":
        path = track_path(clip)
    else:
        path = (e.get("analysis") or {}).get("frames") or []
    if len(path) < 2:
        for name in KEYED:
            e["params"][name] = 1.0 if name in ("sk", "zm") else 0.0
        return e
    media = clip.get("media") or {}
    aspect = float(media.get("height") or 9) / float(media.get("width") or 16)
    e["params"].update(keys(path, s, fps, aspect))
    return e


def put_effect(level, clip_id, path, fps, basis=None):
    """Edit: the clip's 防手震 effect (its last one, or a new one at the end) holding this analysis, its keys made. basis
    "追蹤點": the effect follows the clip's 追蹤點 instead (path may be None). -> the effect."""
    from . import edit
    _, c = edit.find(level, clip_id)
    if c.get("type") != "video":
        raise StabilizeError(tr("防手震只能用在影片片段"))
    have = [e for e in c.get("effects") or [] if e.get("filter") == REF]
    e = have[-1] if have else edit.add_effect(level, clip_id, REF)
    if path is not None:
        e["analysis"] = {"source": "auto", "frames": [[int(p[0]), *(round(float(v), 7) for v in p[1:])] for p in path]}
    if basis is not None:
        e["params"]["basis"] = basis
    return regenerate(c, e, fps)
