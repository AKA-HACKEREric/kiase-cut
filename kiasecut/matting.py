"""AI 去背: a picture's subject as a 路徑 mask (masks.PATH), made offline by two small neural networks.

BiRefNet_lite (MIT) cuts the subject out of a picture; MobileSAM (Apache-2.0) finds the thing under a click, so a click can add
a piece the first cut missed or take away one it should not have. Both run as ONNX models on the CPU (onnxruntime); they are
not packed with the app, they are downloaded the first time they are needed (ui/downloads.py) into the app's data folder.

Nothing here is stored as a bitmap: the answer of the networks is a soft picture (0 - 1, "how much is the subject"), and trace()
turns it at once into pen paths: marching squares finds the outlines, small bits are dropped, they are grown or shrunk, smoothed,
and fitted with as few cubic bezier nodes as the precision asks (Schneider's curve fitting). A video is cut a frame at a time; the
outlines of the frames are followed from frame to frame (Tracker), every outline keeping its number of nodes, so that the path
mask's keyframes blend into each other (curves.blend) and the cut moves smoothly between the frames that were computed.

Pure numpy / Pillow / pyclipper: no Qt in this file (the dialog is ui/matting_dialog.py), so it can be tested on its own. A path's
nodes are [x, y, in dx, in dy, out dx, out dy] across the picture (0 - 1, y down), the handles as offsets from the point, as in
masks.py."""
import hashlib
import io
import math
import os
import re
import subprocess
import threading
import urllib.request

import numpy as np
from PIL import Image

from . import masks, ortc, project, upright
from .autosub import Cancelled
from .build import find_ffmpeg
from .i18n import tr

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
HF = "https://huggingface.co/"
MODELS = {                       # key: (file, bytes, sha256, url): pinned to one commit of the repository, and checked after the download
    # (BiRefNet: shozebDev/birefnet-lite-512-onnx model_fp16.onnx rewritten by tools/birefnet_fast.py: its deformable convolutions
    #  as DeformConv, about 2.6 times faster on the CPU and 2.1 → 0.8 GB, the same answer; needs onnxruntime 1.25)
    "birefnet": ("birefnet-lite-512-deform.onnx", 92_240_544, "c422086e36262271393ae655934d12947f86414decabe8834ae58d42644589bf",
                 "https://github.com/kiasenolo/kiase-cut/releases/download/models-1/birefnet-lite-512-deform.onnx"),
    "sam-encoder": ("mobilesam-encoder-fp16.onnx", 14_134_124, "32f3b49e514c029b42e8468c5aa520c2042f8a04c68bc671474a45ba27781070",
                    HF + "HRusby/mobilesam-onnx/resolve/c67a738797c29b09d4eb593e46578719e67a926f/onnx/vision_encoder_fp16.onnx"),
    "sam-decoder": ("mobilesam-decoder-fp16.onnx", 8_315_766, "dbb173ef25ef066f8ecdc7b476d0ad3c4d074ea27bed038353b8d7ad945705ce",
                    HF + "HRusby/mobilesam-onnx/resolve/c67a738797c29b09d4eb593e46578719e67a926f/onnx/prompt_encoder_mask_decoder_fp16.onnx"),
}
OLD_FILES = ("birefnet-lite-512-fp16.onnx",)   # models no longer used: removed when their replacement has come
ORT_LEAST = (1, 25)             # (DeformConv on the CPU)
CUT = ("birefnet",)              # what cutting a picture out needs
CLICK = ("sam-encoder", "sam-decoder")      # what a click needs
BIREFNET_SIZE = 512             # (the network looks at the picture squeezed to this many pixels square)
SAM_SIZE = 1024
TRACE_SIDE = 1024               # outlines are found on a picture of at most this many pixels on its longer side
MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)


class MattingError(Exception):
    pass


# ----- the models: where they are, how they are fetched

def data_dir():
    if os.environ.get("KIASECUT_MATTING_MODELS"):
        return os.environ["KIASECUT_MATTING_MODELS"]
    try:
        from PySide6.QtCore import QStandardPaths
        base = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
    except ImportError:
        base = ""
    return os.path.join(base or os.path.expanduser("~/.local/share/kiasecut"), "matting")


def model_path(key):
    return os.path.join(data_dir(), MODELS[key][0])


def has_model(key):
    p = model_path(key)
    return os.path.exists(p) and os.path.getsize(p) == MODELS[key][1]


def has_models(keys):
    return all(has_model(k) for k in keys)


def downloads():
    """[(key, name, bytes)] for the download manager."""
    names = {"birefnet": tr("AI 去背模型（BiRefNet lite）"), "sam-encoder": tr("AI 去背點選微調（MobileSAM 編碼器）"),
             "sam-decoder": tr("AI 去背點選微調（MobileSAM 解碼器）")}
    return [(k, names[k], MODELS[k][1]) for k in MODELS]


def download_model(key, progress=None, cancelled=None):
    """Fetch a model into the data folder (progress(done, total) in bytes; cancelled() true stops it). It is written to a .part file,
    checked against its SHA-256, and only then given its name: a stopped or damaged download is never taken for a model."""
    fname, size, digest, url = MODELS[key]
    dst = model_path(key)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    part = dst + ".part"
    try:
        h = hashlib.sha256()
        req = urllib.request.Request(url, headers={"User-Agent": "kiasecut"})
        with urllib.request.urlopen(req, timeout=30) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or size)
            done = 0
            while True:
                if cancelled and cancelled():
                    raise Cancelled(tr("已取消"))
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        if done != size:
            raise MattingError(tr("模型下載到一半就斷了"))
        if h.hexdigest() != digest:
            raise MattingError(tr("下載的模型檔不對（校驗碼不符），已丟掉"))
        os.replace(part, dst)
        for old in OLD_FILES:
            if os.path.exists(os.path.join(data_dir(), old)):
                os.remove(os.path.join(data_dir(), old))
    except (OSError, ValueError) as exc:
        raise MattingError(tr("下載模型失敗：{e}").format(e=exc)) from exc
    finally:
        if os.path.exists(part):
            os.remove(part)
    return dst


# ----- the networks

def runtime():
    """onnxruntime, or its C library by ourselves where there is no Python package of it (Android: ortc.py); None without either.

    Microsoft's builds report how they are used unless they are told not to (its Privacy.md), and AI 去背 promises that nothing
    leaves the computer. There are two ways, each with its own switch: the Linux, macOS and Android builds send events over the
    network, stopped by the variable, which has to be set before the library is loaded; the Windows package has no sender but
    writes events for Windows itself to collect (ETW), does not know the variable and is stopped by the call."""
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    try:
        import onnxruntime
    except ImportError:
        return ortc if ortc.available() else None               # (ortc makes the call itself)
    onnxruntime.disable_telemetry_events()
    return onnxruntime


def available():
    """Whether there is an onnxruntime."""
    return runtime() is not None


def threads():
    return max(2, min((os.cpu_count() or 4) - 2, 8))


def sigmoid(x):
    return 1.0 / (1.0 + np.exp(-np.clip(x, -30.0, 30.0)))


def _resized(a, size):
    """A float32 picture (h, w) resized to size (w, h), bilinear."""
    return np.asarray(Image.fromarray(np.ascontiguousarray(a, np.float32), "F").resize(size, Image.BILINEAR))


class Embedding:
    """What MobileSAM's encoder made of a picture: kept, so that every click costs only the small decoder."""

    def __init__(self, emb, pos, size, resized):
        self.emb, self.pos, self.size, self.resized = emb, pos, size, resized       # (size: the picture's w, h; resized: as the network saw it)


class Engine:
    """The three networks, loaded when first used. segment() / embed() / refine() may be called from any thread."""

    def __init__(self):
        self._sessions = {}
        self._lock = threading.Lock()

    def session(self, key):
        with self._lock:
            if key not in self._sessions:
                if not available():
                    raise MattingError(tr("需要 onnxruntime（這個系統沒有）"))
                if not has_model(key):
                    raise MattingError(tr("模型還沒下載"))
                ort = runtime()
                if tuple(int(x) for x in re.findall(r"\d+", ort.__version__)[:2]) < ORT_LEAST:
                    raise MattingError(tr("onnxruntime 太舊（{v}），AI 去背要 {need} 以上").format(
                        v=ort.__version__, need=".".join(map(str, ORT_LEAST))))
                so = ort.SessionOptions()
                so.log_severity_level = 3
                so.intra_op_num_threads = threads()
                so.enable_cpu_mem_arena = False                # (BiRefNet at 1024 wanted more than 6 GB; these keep the 512 one near 2)
                so.enable_mem_pattern = False
                self._sessions[key] = ort.InferenceSession(model_path(key), so, providers=["CPUExecutionProvider"])
            return self._sessions[key]

    def close(self):
        with self._lock:
            self._sessions.clear()

    def segment(self, rgb):
        """How much each pixel of the picture (uint8, h x w x 3) is the subject: float32 h x w, 0 - 1."""
        h, w = rgb.shape[:2]
        small = np.asarray(Image.fromarray(rgb).resize((BIREFNET_SIZE, BIREFNET_SIZE), Image.BILINEAR), np.float32) / 255.0
        x = ((small - MEAN) / STD).transpose(2, 0, 1)[None].astype(np.float32)
        y = self.session("birefnet").run(None, {"input_image": x})[0][0, 0]
        return np.clip(_resized(sigmoid(y), (w, h)), 0.0, 1.0)

    def embed(self, rgb):
        h, w = rgb.shape[:2]
        k = SAM_SIZE / max(w, h)
        rw, rh = max(1, round(w * k)), max(1, round(h * k))
        x = np.zeros((SAM_SIZE, SAM_SIZE, 3), np.float32)
        x[:rh, :rw] = (np.asarray(Image.fromarray(rgb).resize((rw, rh), Image.BILINEAR), np.float32) / 255.0 - MEAN) / STD
        emb, pos = self.session("sam-encoder").run(None, {"pixel_values": x.transpose(2, 0, 1)[None]})
        return Embedding(emb, pos, (w, h), (rw, rh))

    def refine(self, e, points, labels):
        """The thing under the clicks: points [(x, y)] in picture pixels, labels 1 (on it) / 0 (not on it). float32 h x w, 0 - 1."""
        w, h = e.size
        k = SAM_SIZE / max(w, h)
        pts = np.array([[[[x * k, y * k] for x, y in points]]], np.float32)
        lab = np.array([[list(labels)]], np.int64)
        iou, masks = self.session("sam-decoder").run(None, {"image_embeddings": e.emb, "image_positional_embeddings": e.pos,
                                                            "input_points": pts, "input_labels": lab})
        logit = masks[0, 0, int(np.argmax(iou[0, 0]))]                   # (SAM gives three: part / thing / whole; its own score picks one)
        big = _resized(logit, (SAM_SIZE, SAM_SIZE))[:e.resized[1], :e.resized[0]]
        return sigmoid(_resized(big, (w, h)))


_engine = None


def engine():
    global _engine
    if _engine is None:
        _engine = Engine()
    return _engine


def release():
    """Let go of the networks (they hold about 2 GB while loaded)."""
    global _engine
    if _engine is not None:
        _engine.close()
        _engine = None


# ----- the picture to cut: a picture file, or a frame of a video clip

def read_frame(path, src_us=0, max_side=1024, still=False):
    """The picture (uint8 h x w x 3) of a file at source time src_us (a still one: path is its name, upright.named), its longer side
    at most max_side."""
    if still:
        im = Image.open(upright.path_of(path))
        if upright.reader_turn(upright.reader(path)):
            from PIL import ImageOps
            im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            flat = Image.new("RGBA", im.size, (128, 128, 128, 255))
            flat.alpha_composite(im)
            im = flat
        im = im.convert("RGB")
    else:
        exe = find_ffmpeg()
        if not exe:
            raise MattingError(tr("找不到 ffmpeg"))
        # ffmpeg makes the picture small itself: a 4K frame sent whole as a PNG and made small here took 1.6 s, longer than
        # the network; this way 0.3 s
        small = f"scale=w='min(iw,{int(max_side)})':h='min(ih,{int(max_side)})':force_original_aspect_ratio=decrease:flags=lanczos"
        proc = subprocess.run([exe, "-v", "error", "-ss", f"{max(src_us, 0) / 1_000_000:.6f}", "-i", path, "-frames:v", "1",
                               "-vf", small, "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True, timeout=60,
                              creationflags=NO_WINDOW)
        if proc.returncode or not proc.stdout:
            raise MattingError(tr("讀不到影片的這一格"))
        im = Image.open(io.BytesIO(proc.stdout)).convert("RGB")
    k = min(1.0, max_side / max(im.size))
    if k < 1.0:
        im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
    return np.asarray(im, np.uint8)


def clip_frame(clip, t_us, max_side=1024):
    """The picture a clip shows at clip time t_us (its own material: no transform, no effects, no mask)."""
    media = clip.get("media") or {}
    if not media.get("path") or clip.get("type") not in ("image", "video") or clip.get("asset") or clip.get("viz") or clip.get("obs"):
        raise MattingError(tr("AI 去背只能用在圖片和影片片段"))
    still = clip["type"] == "image"
    return read_frame(upright.picture(media, media["path"]) if still else media["path"], 0 if still else int(project.source_time(clip, t_us)), max_side, still)


# ----- the soft picture to outlines

class Options:
    """How an answer of the networks becomes paths. precision 0 - 100 (more: more nodes, closer to the edge); threshold 0 - 1;
    grow pixels (to a picture 1000 pixels across; negative: shrink); clean 0 - 100 (bigger bits it throws away: specks and holes)."""

    def __init__(self, precision=60, threshold=0.5, grow=0.0, clean=20):
        self.precision, self.threshold, self.grow, self.clean = precision, threshold, grow, clean

    def tolerance(self, w=1000, h=1000):
        """How far (in pixels of a picture w x h) a fitted curve may lie from the outline: 0.35 - 11 pixels of a picture 1000 across,
        never under 0.6 pixel (the outline is not more exact than that)."""
        return max(0.6, 0.35 * 2 ** ((100 - self.precision) / 20.0) * max(w, h) / 1000.0)

    def min_area(self, w, h):
        return w * h * 5e-7 * self.clean ** 2

    def key(self):
        return (self.precision, self.threshold, self.grow, self.clean)


def trace_size(w, h):
    k = min(1.0, TRACE_SIDE / max(w, h))
    return max(1, round(w * k)), max(1, round(h * k))


def _cases():
    # marching squares: for each of the 16 corner patterns the (from, to) edges of its segments, the subject on the left
    # (T top, R right, B bottom, L left; the corners a b / d c clockwise from the top left; a bit set where the corner is inside)
    one = {8: ("L", "T"), 4: ("T", "R"), 2: ("R", "B"), 1: ("B", "L")}
    t = {c: [s] for c, s in one.items()}
    for c, (a, b) in one.items():
        t[15 - c] = [(b, a)]
    t.update({3: [("R", "L")], 12: [("L", "R")], 6: [("T", "B")], 9: [("B", "T")]})
    return t


CASES = _cases()
SADDLE = {5: ([("T", "L"), ("B", "R")], [("T", "R"), ("B", "L")]),      # (centre inside: the two corners that are out cut off; outside: the two in)
          10: ([("R", "T"), ("L", "B")], [("L", "T"), ("R", "B")])}


def contours(prob, threshold=0.5):
    """The outlines of where prob (h x w, 0 - 1) is at least threshold, as closed loops [(n, 2) points in pixels]: marching squares,
    each crossing placed between its two pixels by their values. The subject is on the left of a loop as it runs (on screen), so an
    outer outline has a negative signed_area() and a hole a positive one. Outlines that reach the border run along it."""
    p = np.pad(np.asarray(prob, np.float32), 1, constant_values=0.0)
    hp, wp = p.shape
    inside = p >= threshold
    a, b, c, d = inside[:-1, :-1], inside[:-1, 1:], inside[1:, 1:], inside[1:, :-1]
    code = a * 8 + b * 4 + c * 2 + d * 1
    centre = (p[:-1, :-1] + p[:-1, 1:] + p[1:, 1:] + p[1:, :-1]) / 4 >= threshold
    nh = hp * (wp - 1)                                       # ids: horizontal edges (row r, between columns c and c + 1), then vertical ones

    def edge(name, i, j):
        if name == "T":
            return i * (wp - 1) + j
        if name == "B":
            return (i + 1) * (wp - 1) + j
        if name == "L":
            return nh + i * wp + j
        return nh + i * wp + j + 1                           # "R"

    src, dst = [], []
    for case, segs in list(CASES.items()) + [(k, None) for k in SADDLE]:
        ii, jj = np.nonzero(code == case)
        if not len(ii):
            continue
        if segs is None:
            keep = centre[ii, jj]
            groups = [(SADDLE[case][0], ii[keep], jj[keep]), (SADDLE[case][1], ii[~keep], jj[~keep])]
        else:
            groups = [(segs, ii, jj)]
        for ss, gi, gj in groups:
            for f, t in ss:
                src.append(edge(f, gi, gj))
                dst.append(edge(t, gi, gj))
    if not src:
        return []
    src, dst = np.concatenate(src), np.concatenate(dst)
    follow = dict(zip(src.tolist(), dst.tolist()))
    loops, seen = [], set()
    for start in follow:
        if start in seen:
            continue
        ids, cur = [], start
        while cur not in seen and cur in follow:
            seen.add(cur)
            ids.append(cur)
            cur = follow[cur]
        if len(ids) >= 3 and cur == start:
            loops.append(np.array(ids, np.int64))
    out = []
    for ids in loops:
        horiz = ids < nh
        x, y = np.empty(len(ids)), np.empty(len(ids))
        hi = ids[horiz]
        r, cc = hi // (wp - 1), hi % (wp - 1)
        v0, v1 = p[r, cc], p[r, cc + 1]
        x[horiz], y[horiz] = cc + _cross(v0, v1, threshold), r
        vi = ids[~horiz] - nh
        r, cc = vi // wp, vi % wp
        v0, v1 = p[r, cc], p[r + 1, cc]
        x[~horiz], y[~horiz] = cc, r + _cross(v0, v1, threshold)
        out.append(np.stack([x - 0.5, y - 0.5], axis=1))     # (the padding is one pixel; a pixel's centre is half a pixel in)
    h, w = prob.shape
    for pts in out:
        np.clip(pts[:, 0], 0, w, out=pts[:, 0])
        np.clip(pts[:, 1], 0, h, out=pts[:, 1])
    return out


def _cross(v0, v1, thr):
    d = v1 - v0
    return np.clip(np.where(d != 0, (thr - v0) / np.where(d != 0, d, 1), 0.5), 0.0, 1.0)


def signed_area(pts):
    x, y = pts[:, 0], pts[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y))


def perimeter(pts):
    return float(np.linalg.norm(np.roll(pts, -1, axis=0) - pts, axis=1).sum())


def resample(pts, n):
    """n points evenly along the closed loop, starting at its first point."""
    closed = np.vstack([pts, pts[:1]])
    seg = np.linalg.norm(np.diff(closed, axis=0), axis=1)
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    if cum[-1] <= 0:
        return np.repeat(pts[:1], n, axis=0)
    s = np.linspace(0.0, cum[-1], n, endpoint=False)
    return np.stack([np.interp(s, cum, closed[:, 0]), np.interp(s, cum, closed[:, 1])], axis=1)


def smooth(pts, sigma):
    """A closed loop with its points averaged with their neighbours along it (a gaussian of sigma points)."""
    if sigma <= 0.3 or len(pts) < 8:
        return pts
    r = min(max(1, int(math.ceil(sigma * 3))), len(pts) // 2 - 1)
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    ext = np.concatenate([pts[-r:], pts, pts[:r]])
    return np.stack([np.convolve(ext[:, i], k, mode="valid") for i in range(2)], axis=1)


def offset_loops(loops, delta):
    """The loops (subject on the left: holes the other way round) grown by delta pixels (shrunk when negative), round corners."""
    import pyclipper
    if not delta:
        return loops
    scale = 16.0
    co = pyclipper.PyclipperOffset(2.0, 0.25 * scale)
    for pts in loops:       # (clipper takes an outer outline the other way round from ours, and its holes too: every loop is turned over)
        co.AddPath([(int(round(x * scale)), int(round(y * scale))) for x, y in pts[::-1]], pyclipper.JT_ROUND,
                   pyclipper.ET_CLOSEDPOLYGON)
    out = []
    for poly in co.Execute(delta * scale):
        pts = np.array(poly, np.float64)[::-1] / scale
        if len(pts) >= 3:
            out.append(pts)
    return out


def _step(pts):
    """The loop with points about a pixel apart (offsetting leaves long straight stretches)."""
    return resample(pts, max(8, int(round(perimeter(pts)))))


def loops_of(prob, opts):
    """The cleaned, smoothed outlines of a soft picture: [(n, 2) loops in pixels of the picture traced], that is prob shrunk to
    trace_size() when it is bigger; and that size (w, h)."""
    h, w = prob.shape
    tw, th = trace_size(w, h)
    if (tw, th) != (w, h):
        prob = _resized(prob, (tw, th))
    scale = max(tw, th) / 1000.0
    raw = contours(prob, opts.threshold)
    floor = opts.min_area(tw, th)
    keep = [pts for pts in raw if abs(signed_area(pts)) >= floor]
    if opts.grow:
        keep = offset_loops(keep, opts.grow * scale)
        keep = [pts for pts in keep if abs(signed_area(pts)) >= floor]
    loops = []
    for pts in keep:
        pts = _step(pts)
        loops.append(smooth(pts, 1.2))
    return loops, (tw, th)


# ----- outlines to bezier nodes (Schneider, "An Algorithm for Automatically Fitting Digitized Curves")

def _bern(u):
    v = 1 - u
    return v ** 3, 3 * u * v ** 2, 3 * u ** 2 * v, u ** 3


def _bez(c, u):
    b0, b1, b2, b3 = _bern(u)
    return c[0] * b0[:, None] + c[1] * b1[:, None] + c[2] * b2[:, None] + c[3] * b3[:, None]


def _unit(v):
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else np.array([1.0, 0.0])


def _chord(pts):
    d = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
    return d / d[-1] if d[-1] > 0 else np.linspace(0, 1, len(pts))


def _generate(pts, u, t1, t2):
    p0, p3 = pts[0], pts[-1]
    b0, b1, b2, b3 = _bern(u)
    a1, a2 = t1[None, :] * b1[:, None], t2[None, :] * b2[:, None]
    tmp = pts - (p0[None, :] * (b0 + b1)[:, None] + p3[None, :] * (b2 + b3)[:, None])
    c00, c01, c11 = float((a1 * a1).sum()), float((a1 * a2).sum()), float((a2 * a2).sum())
    x0, x1 = float((a1 * tmp).sum()), float((a2 * tmp).sum())
    det = c00 * c11 - c01 * c01
    seg = float(np.linalg.norm(p3 - p0))
    al = ar = seg / 3.0
    if abs(det) > 1e-12:
        al, ar = (x0 * c11 - x1 * c01) / det, (c00 * x1 - c01 * x0) / det
    if al < 1e-6 * seg or ar < 1e-6 * seg:
        al = ar = seg / 3.0
    return np.array([p0, p0 + t1 * al, p3 + t2 * ar, p3])


def _reparam(c, pts, u):
    d1 = 3 * (c[1:] - c[:-1])
    d2 = 2 * (d1[1:] - d1[:-1])
    v = 1 - u
    q1 = d1[0] * (v ** 2)[:, None] + 2 * d1[1] * (u * v)[:, None] + d1[2] * (u ** 2)[:, None]
    q2 = d2[0] * v[:, None] + d2[1] * u[:, None]
    diff = _bez(c, u) - pts
    num = (diff * q1).sum(axis=1)
    den = (q1 * q1).sum(axis=1) + (diff * q2).sum(axis=1)
    return np.clip(np.where(np.abs(den) > 1e-12, u - num / np.where(den == 0, 1, den), u), 0.0, 1.0)


def fit_cubics(pts, t1, t2, tol, depth=0):
    """Cubic beziers [(p0, c1, c2, p3)] through an open run of points from its first to its last, within tol of every point.
    t1 is the tangent leaving the first point, t2 the one leaving the last point backwards (unit vectors)."""
    n = len(pts)
    if n == 2:
        gap = float(np.linalg.norm(pts[1] - pts[0])) / 3.0
        return [np.array([pts[0], pts[0] + t1 * gap, pts[1] + t2 * gap, pts[1]])]
    u = _chord(pts)
    c = _generate(pts, u, t1, t2)
    for _ in range(5):
        err = np.linalg.norm(_bez(c, u) - pts, axis=1)
        if err.max() <= tol:
            return [c]
        if err.max() > tol * 4:
            break
        u = _reparam(c, pts, u)
        c = _generate(pts, u, t1, t2)
    err = np.linalg.norm(_bez(c, u) - pts, axis=1)
    if err.max() <= tol:
        return [c]
    split = int(np.clip(np.argmax(err), 1, n - 2))
    if n < 4 or depth > 40:
        mid = n // 2
        split = mid
    centre = _unit(pts[split - 1] - pts[split + 1])
    return (fit_cubics(pts[:split + 1], t1, centre, tol, depth + 1) +
            fit_cubics(pts[split:], -centre, t2, tol, depth + 1))


def corners(pts, angle=55.0, reach=4):
    """Indices of the sharp turns of a closed loop (points about a pixel apart): where the way out differs from the way in by more
    than angle degrees, at the sharpest point of such a stretch."""
    n = len(pts)
    k = min(reach, n // 4)
    if n < 12 or k < 2:
        return []
    ahead, back = np.roll(pts, -k, axis=0) - pts, pts - np.roll(pts, k, axis=0)
    turn = np.abs(np.arctan2(back[:, 0] * ahead[:, 1] - back[:, 1] * ahead[:, 0], (back * ahead).sum(axis=1)))
    sharp = np.nonzero(turn > math.radians(angle))[0]
    out = []
    for i in sharp:
        window = [turn[(i + j) % n] for j in range(-k, k + 1)]
        if turn[i] >= max(window) and all((i - o) % n > k for o in out[-1:]):
            out.append(int(i))
    return out


def _halves(c):
    """A cubic bezier cut in two at its middle (de Casteljau): the same curve as two."""
    p0, p1, p2, p3 = c
    a, b, d = (p0 + p1) / 2, (p1 + p2) / 2, (p2 + p3) / 2
    e, f = (a + b) / 2, (b + d) / 2
    m = (e + f) / 2
    return np.array([p0, a, e, m]), np.array([m, f, d, p3])


def fit_loop(pts, tol, flat=0.5, least=4):
    """A closed loop of points (about a pixel apart) as bezier nodes [[x, y, in dx, in dy, out dx, out dy]] (in pixels). Corners stay
    corners; between them a few nodes follow the points to within tol, nearly straight stretches are straight lines. At least
    `least` nodes (a path of two would not be a closed shape)."""
    n = len(pts)
    if n < 4:
        return [[float(x), float(y), 0.0, 0.0, 0.0, 0.0] for x, y in pts]
    cut = corners(pts)
    curves = []
    if cut:
        near, far = 3, 10                              # (a corner is rounded over a few points: lines are taken from beyond them)
        at = lambda i: pts[i % n]

        def sharp(i):                                  # (where the lines of the two sides meet: the corner as it was before it was rounded)
            d1, d2 = _unit(at(i - near) - at(i - far)), _unit(at(i + far) - at(i + near))
            det = d1[0] * d2[1] - d1[1] * d2[0]
            if abs(det) < 0.2:
                return at(i)
            r = at(i + near) - at(i - near)
            q = at(i - near) + d1 * ((r[0] * d2[1] - r[1] * d2[0]) / det)
            return q if float(np.linalg.norm(q - at(i))) <= 3 * near else at(i)
        tips = [sharp(i) for i in cut]
        for k, (a, b) in enumerate(zip(cut, cut[1:] + [cut[0] + n])):
            size = b - a + 1
            if size >= 2 * far:                       # (the rounded points beside a corner are left out: its tip stands for them)
                run = np.array([tips[k]] + [at(a + j) for j in range(near, size - near)] + [tips[(k + 1) % len(cut)]])
                t1, t2 = _unit(at(a + far) - at(a + near)), _unit(at(b - far) - at(b - near))
            else:
                run = np.array([at(a + j) for j in range(size)])
                t1, t2 = _unit(run[-1] - run[0]), _unit(run[0] - run[-1])
            curves += fit_cubics(run, t1, t2, tol)
    else:
        m = min(5, n // 6)
        t = _unit(pts[m % n] - pts[-m])
        curves += fit_cubics(pts[list(range(n)) + [0]], t, -t, tol)
    while len(curves) < least:                           # (the longest curve is cut in two)
        k = max(range(len(curves)), key=lambda i: float(np.linalg.norm(curves[i][3] - curves[i][0])))
        curves[k:k + 1] = _halves(curves[k])
    nodes, backs = [], []
    for p0, c1, c2, p3 in curves:
        chord = p3 - p0
        length = float(np.linalg.norm(chord))
        straight = length > 0 and all(abs(chord[0] * (q - p0)[1] - chord[1] * (q - p0)[0]) / length < flat for q in (c1, c2))
        out = np.zeros(2) if straight else c1 - p0
        backs.append(np.zeros(2) if straight else c2 - p3)
        nodes.append([float(p0[0]), float(p0[1]), 0.0, 0.0, float(out[0]), float(out[1])])
    for k, node in enumerate(nodes):                      # (a node's handle in is the one the curve before it ends with)
        node[2], node[3] = float(backs[k - 1][0]), float(backs[k - 1][1])
    return nodes


def _normalised(nodes, w, h):
    """Nodes in pixels as nodes across the picture (0 - 1), to five decimals: a hundredth of a pixel of a 1000 pixel picture, and half the file."""
    return [[round(x / w, 5), round(y / h, 5), round(a / w, 5), round(b / h, 5), round(c / w, 5), round(d / h, 5)] for x, y, a, b, c, d in nodes]


def paths_of(loops, size, opts):
    """Pen paths [{"nodes", "closed"}] (across the picture, 0 - 1, y down) from loops found by loops_of() on a picture size = (w, h)."""
    w, h = size
    tol = opts.tolerance(w, h)
    out = []
    for pts in sorted(loops, key=lambda q: -abs(signed_area(q))):
        nodes = fit_loop(pts, tol)
        if len(nodes) >= 3:
            out.append({"nodes": _normalised(nodes, w, h), "closed": True})
    return out


def trace(prob, opts=None):
    """A soft picture (h x w, 0 - 1) as pen paths. [] when nothing in it is the subject."""
    opts = opts or Options()
    loops, size = loops_of(prob, opts)
    return paths_of(loops, size, opts)


# ----- a video: the outlines of one frame after another, every outline keeping its number of nodes

def _raster(pts, size, grid=160):
    """A loop as a small picture (grid pixels on its longer side) for comparing where outlines are."""
    from PIL import ImageDraw
    w, h = size
    k = grid / max(w, h)
    im = Image.new("1", (max(1, round(w * k)), max(1, round(h * k))), 0)
    ImageDraw.Draw(im).polygon([(x * k, y * k) for x, y in pts], fill=1)
    return np.asarray(im, bool)


def catmull(nodes):
    """Smooth bezier nodes through the points (n, 2) of a closed loop: the handles lie along the line between the neighbours."""
    d = (np.roll(nodes, -1, axis=0) - np.roll(nodes, 1, axis=0)) / 6.0
    return [[float(p[0]), float(p[1]), float(-g[0]), float(-g[1]), float(g[0]), float(g[1])] for p, g in zip(nodes, d)]


class Tracker:
    """Follows the outlines of a video's frames: add(loops) once for each frame, in order; paths(frame) are then the frame's paths.
    A path of the first frame is one track; in the next frame the outline that lies mostly on it is that track again (its points
    kept in the same places along it), so a track keeps its number of nodes for the whole video. An outline no track claims starts
    a new one (in the frames before it, it was a point); a track without an outline in a frame is a point there. Every frame so has
    the same paths with the same numbers of nodes, which is what lets the path mask's keyframes blend."""

    def __init__(self, size, opts, spacing=None):
        self.size, self.opts = size, opts
        w, h = size
        self.spacing = spacing or max(3.0, opts.tolerance(w, h) * 4.0)      # (about this many pixels between nodes)
        self.tracks = []                       # each: {"n", "points": [(n, 2) or None per frame], "last": loop, "centre"}
        self.frames = 0

    def _count(self, pts):
        return int(np.clip(round(perimeter(pts) / self.spacing), 12, 240))

    def add(self, loops):
        f = self.frames
        self.frames += 1
        rasters = [_raster(p, self.size) for p in loops]
        free = list(range(len(loops)))
        pairs = []
        for ti, tr_ in enumerate(self.tracks):
            for li in free:
                inter = np.logical_and(tr_["raster"], rasters[li]).sum()
                union = np.logical_or(tr_["raster"], rasters[li]).sum()
                if inter and union:
                    pairs.append((inter / union, ti, li))
        used_t = set()
        for iou, ti, li in sorted(pairs, reverse=True):
            if iou < 0.05 or ti in used_t or li not in free:
                continue
            used_t.add(ti)
            free.remove(li)
            self._put(ti, f, loops[li], rasters[li])
        for ti, tr_ in enumerate(self.tracks):
            if ti not in used_t:
                tr_["points"].append(None)
        for li in free:
            pts = loops[li]
            n = self._count(pts)
            start = int(np.argmin(pts[:, 1]))
            nodes = resample(np.roll(pts, -start, axis=0), n)
            self.tracks.append({"n": n, "points": [None] * f + [nodes], "raster": rasters[li], "centre": nodes.mean(axis=0)})

    def _put(self, ti, f, pts, raster):
        tr_ = self.tracks[ti]
        nodes = resample(pts, tr_["n"])
        last = next(p for p in reversed(tr_["points"]) if p is not None)
        n = tr_["n"]
        best, shift = None, 0
        for s in range(n):                     # (the way round that puts each node nearest to where it was)
            cost = float(((np.roll(nodes, -s, axis=0) - last) ** 2).sum())
            if best is None or cost < best:
                best, shift = cost, s
        tr_["points"].append(np.roll(nodes, -shift, axis=0))
        tr_["raster"] = raster
        tr_["centre"] = nodes.mean(axis=0)

    def paths(self, smoothing=1.0):
        """[[{"nodes", "closed"}] of each frame], across the picture (0 - 1, y down). smoothing 0 - 1: how much each frame's points are
        pulled to their neighbours' (the networks do not agree with themselves from frame to frame; this takes the shiver out)."""
        w, h = self.size
        per_track = []
        life = lambda t: sum(p is not None for p in t["points"])
        tracks = [t for t in self.tracks if life(t) >= 2] if self.frames >= 3 else self.tracks       # (a speck that was there for one frame is noise)
        for tr_ in tracks or self.tracks:
            pts, first = list(tr_["points"]), next(i for i, p in enumerate(tr_["points"]) if p is not None)
            for i, p in enumerate(pts):        # (before it is there, and when it is gone, a track is a point where it was)
                if p is None:
                    ref = next((q for q in reversed(pts[:i]) if q is not None), pts[first])
                    pts[i] = np.repeat(ref.mean(axis=0, keepdims=True), tr_["n"], axis=0)
            arr = np.stack(pts)                # (frames, n, 2)
            if smoothing > 0 and len(arr) >= 3:
                mid = (arr[:-2] + 2 * arr[1:-1] + arr[2:]) / 4.0
                arr[1:-1] = arr[1:-1] * (1 - smoothing) + mid * smoothing
            per_track.append(arr)
        out = []
        for f in range(self.frames):
            frame = []
            for arr in per_track:
                frame.append({"nodes": _normalised(catmull(arr[f]), w, h), "closed": True})
            out.append(frame)
        return out


# ----- 髮絲: the soft fringe round the path

HAIR_REACH = 0.06                # how far from the subject (of the picture's long side) a bit of fringe may be
BITMAP_REACH = 0.12              # the 點陣圖 way of storing reaches further: loose hair far from the body is kept too
HAIR_FLOOR = 0.04                # a fringe fainter than this is noise


def _box2(a, r):
    return masks._box_blur(masks._box_blur(a, r, 0), r, 1)


def guided(guide, a, r, eps=1e-3):
    """a (float32 h x w, 0 - 1) made to follow the edges of guide (float32 h x w): He et al.'s guided filter. A blurry cut of fine hair
    gets its strands back where the picture itself shows them."""
    mi, mp = _box2(guide, r), _box2(a, r)
    cov = _box2(guide * a, r) - mi * mp
    var = _box2(guide * guide, r) - mi * mi
    k = cov / (var + eps)
    return _box2(k, r) * guide + _box2(mp - k * mi, r)


def hair_matte(rgb, soft, threshold=0.5, reach=HAIR_REACH):
    """The fringe of the cut that a path cannot hold: soft (float32 h x w, the cut) as the picture's edges say it is, where it is part way
    (below ~0.98: the path covers the rest) and not further than `reach` of the picture's long side from the subject. uint8 h x w, or None
    when there is hardly any."""
    h, w = soft.shape
    long = max(w, h)
    r = max(2, round(long / 220))
    grey = (np.asarray(rgb, np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)) / 255.0
    part = (soft > 0.02) & (soft < 0.98)
    near = _box2(part.astype(np.float32), r * 2) > 0.001               # (only where the cut was unsure is it looked at again)
    a = np.where(near & (soft < 0.98), np.clip(guided(grey, soft, r), 0.0, 1.0), soft)
    inside = soft >= threshold
    reach_px = max(2, round(long * reach))
    band = _box2(_box2(inside.astype(np.float32), reach_px // 2 or 1), reach_px - reach_px // 2) > 0.001
    out = np.where(band & (a < 0.98) & (a >= HAIR_FLOOR), a, 0.0)
    if float((out > 0).mean()) < 1e-4:
        return None
    return np.clip(out * 255 + 0.5, 0, 255).astype(np.uint8)


def hair_png(matte):
    """hair_matte() as the mask's data: {"png": base64 of the 8-bit PNG, "w", "h"} (masks.hair_array reads it)."""
    import base64
    buf = io.BytesIO()
    Image.fromarray(matte, "L").save(buf, "PNG", optimize=True)
    return {"png": base64.b64encode(buf.getvalue()).decode("ascii"), "w": int(matte.shape[1]), "h": int(matte.shape[0])}


def hide_path():
    """Paths that show nothing (a mask of them cuts everything away), for a frame with no subject at all."""
    return [{"nodes": [[0.5, 0.5, 0.0, 0.0, 0.0, 0.0] for _ in range(3)], "closed": True}]
