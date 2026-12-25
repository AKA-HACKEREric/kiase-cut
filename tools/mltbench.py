"""Measure what the program is like without the MLT engine (KIASECUT_NO_MLT=1) against with it.

    python tools/mltbench.py --video FILE [--work FOLDER] [--only jump drag export cuts same formats] [--runs 3] [--json OUT]

--video is a real 1080p recording. The 4K files are made from it (scaled up: 4K in what decoding it costs, not in detail), and so is
a copy with a constant frame rate. They and everything exported go to --work, which wants ~10 GB; what was exported is removed again.

Every measurement is made by a process of its own, with the switch and without, taking turns:
  jump     the stopped playhead goes to a random place, 0.7 s after the last picture came (so it is no drag): ms from asking for
           the frame until the preview has it. Never a place one of the last jumps' streams, still open, would soon come to: that
           is quick with and without the engine, and in a short video it was half of them. The first one, which starts the engine,
           is left out. Also with everything decoded by the CPU, as on a computer whose graphics card is not used for it.
  drag     a place every 30 ms for 6 s, over 20 s of the video and back: pictures shown a second, how many of them were the very
           frame, and ms from letting go until the frame itself is there
  export   匯出 in the window, MP4 / H.264, a project of cuts only: seconds, and the most memory the program and all it started held
  cuts     200 pieces of about a second: the export's time, and played once: pictures left out, and how many cuts lost any
  same     the same project exported both ways, 20 s without loss (x264, crf 0: big files) and 1 min as usual, compared frame by frame: pictures, colours, sound, length
  formats  odd files, one picture each: read by the program's own reader and by the engine, and how far the two are apart
"""
import argparse
import atexit
import json
import math
import os
import random
import statistics
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:] = [ROOT] + [p for p in sys.path if os.path.abspath(p or ".") != os.path.join(ROOT, "tools")]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

US = 1_000_000
W, H, FPS = 1920, 1080, 30
PARTS = ("jump", "drag", "export", "cuts", "same", "formats")


def ffmpeg():
    from kiasecut.build import find_ffmpeg
    return find_ffmpeg()


def make(path, args, timeout=1800):
    """path, made by ffmpeg with args unless it is there."""
    if not os.path.exists(path):
        part = os.path.join(os.path.dirname(path), "part-" + os.path.basename(path))
        subprocess.run([ffmpeg(), "-v", "error", "-y", *args, part], check=True, timeout=timeout)
        os.replace(part, path)
    return path


def media(video, work):
    """{name: path} of the videos measured; the key frames of those made are as far apart as a phone's (~1.5 s)."""
    # (no notes of x265's own in the HEVC file, info=0: ffmpeg tells them at length, which stops scrub's KeyRun for 20 s on the CPU)
    up = ["-i", video, "-vf", "scale=3840:2160:flags=bicubic", "-fps_mode", "passthrough", "-c:a", "copy", "-preset", "veryfast", "-g", "60"]
    return {"1080p H.264": video,
            "4K H.264": make(f"{work}/4k-h264.mp4", [*up, "-c:v", "libx264", "-crf", "20", "-maxrate", "80M", "-bufsize", "160M"]),
            "4K HEVC": make(f"{work}/4k-hevc.mp4", [*up, "-c:v", "libx265", "-crf", "22", "-x265-params", "log-level=error:info=0", "-tag:v", "hvc1"], 3600),
            "cfr": make(f"{work}/cfr30.mp4", ["-i", video, "-r", "30", "-c:v", "libx264", "-crf", "16", "-preset", "veryfast", "-g", "45",
                                                          "-c:a", "copy"])}


# -- projects --------------------------------------------------------------------------------------
def cut_project(path, seconds, piece, aligned=False):
    """A project of nothing but cuts: pieces of `piece` seconds from all over the video, `seconds` long. aligned: each begins at a
    whole frame of the project (MLT begins a piece at the nearest one, the program's own renderer where it says)."""
    from kiasecut import library, project, videoreader
    inf, dur = videoreader.info(path), library.probe(path)["duration_us"] / US
    p = project.new(W, H, FPS)
    r, clips, n = random.Random(7), [], round(seconds / piece)
    for i in range(n):
        frames, at = round(piece * FPS), r.uniform(0, dur - piece - 0.5)
        at = round(at * FPS) / FPS if aligned else at
        clips.append({"id": f"c{i}", "type": "video", "name": f"c{i}", "start_us": round(i * frames * US / FPS),
                      "duration_us": round((i + 1) * frames * US / FPS) - round(i * frames * US / FPS),
                      "source_start_us": round(at * US), "volume": 1.0,
                      "media": {"path": path.replace("\\", "/"), "width": inf["w"], "height": inf["h"], "duration_us": round(dur * US), "has_audio": True},
                      "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}})
    p["tracks"] = [{"id": "t1", "kind": "video", "name": "v", "clips": clips}]
    project.refresh_duration(p)
    return project.link(p)


class Memory:
    """The most memory this process and all it started held, looked at every 0.2 s."""

    def __init__(self):
        from kiasecut import sysmem
        self.peak, self.stop = 0, threading.Event()

        def run():
            while not self.stop.wait(0.2):
                self.peak = max(self.peak, sysmem.used() or 0)
        threading.Thread(target=run, daemon=True).start()


# -- in a child ------------------------------------------------------------------------------------
def app():
    import tests                                       # noqa: F401  (settings, Library and caches of its own)
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def pump(qt, until, seconds):
    end = time.monotonic() + seconds
    while not until():
        if time.monotonic() > end:
            return False
        qt.processEvents()
        time.sleep(0.001)
    return True


def player(view, cache, quality, proxies_on):
    """(app, the player's worker, what it showed: [(when, position, the very frame)], its errors)"""
    qt = app()
    from PySide6.QtCore import Qt
    from kiasecut import project, proxies
    from kiasecut.ui.player import Player
    proxies.enabled = proxies_on
    view = project.link(view)
    v = dict(view, tracks=project.timeline(view)["tracks"], play_fps=view["fps"])
    pl = Player()
    worker, shown, errors = pl.worker, [], []
    seen = lambda _pic, pos: shown.append((time.perf_counter(), pos, not worker.approx))
    worker.frameReady.connect(seen, Qt.DirectConnection)
    worker.textureReady.connect(seen, Qt.DirectConnection)
    worker.failed.connect(errors.append, Qt.DirectConnection)
    worker.set_volume(0)
    worker.set_quality(quality)
    worker.set_cache(True, False, 0.25)                  # (as it is set, but nothing drawn ahead: every jump goes somewhere new)
    worker.set_view(v, cache)
    pump(qt, lambda: shown, 60)
    return qt, pl, shown, errors


def places(total, n):
    """n random frames of `total`, none of them where a stream of the jumps before it (MAX_STREAMS of them) reads on to (AHEAD_S)."""
    from kiasecut import videoreader
    r, out = random.Random(11), []
    while len(out) < n:
        f = r.randrange(total)
        if all(not -2 <= f - g <= (videoreader.AHEAD_S + 1) * FPS for g in out[-videoreader.MAX_STREAMS - 1:]):
            out.append(f)
    return out


def one_clip(path):
    from kiasecut import library
    return cut_project(path, math.floor(library.probe(path)["duration_us"] / US) - 1, math.floor(library.probe(path)["duration_us"] / US) - 1)


def ready_proxy(path, cache):
    """Wait until the whole proxy of the file is made; whether there is one."""
    from kiasecut import proxies, videoreader
    folder, inf = os.path.join(cache, "proxy"), videoreader.info(path)
    os.makedirs(folder, exist_ok=True)
    end = time.monotonic() + 600
    proxies.request(folder, path, inf)
    while proxies.busy() and time.monotonic() < end:
        time.sleep(0.1)
    return bool(proxies.request(folder, path, inf))


def child_jump(a):
    p = one_clip(a["path"])
    if a["proxy"]:
        app()
        if not ready_proxy(a["path"], a["cache"]):
            return {"error": "no proxy is made of this file"}
    began, mem = time.perf_counter(), Memory()
    qt, pl, shown, errors = player(p, a["cache"], a["quality"], a["proxy"])
    first = (time.perf_counter() - began) * 1000
    total, times = round(p["duration_us"] / US * FPS), []
    time.sleep(3)                                        # (the file's key frames are read in the background)
    for pos in places(total, a["n"]):
        del shown[:]
        t0 = time.perf_counter()
        pl.worker.request_seek(pos)
        if not pump(qt, lambda: any(s[1] == pos and s[2] for s in shown), 30):
            return {"error": f"frame {pos} never came", "errors": errors[:3]}
        times.append((next(s[0] for s in shown if s[1] == pos and s[2]) - t0) * 1000)
        pump(qt, lambda: False, 0.7)
    pl.shutdown()
    return {"first": first, "times": times[1:], "peak": mem.peak, "errors": errors[:3]}


def child_drag(a):
    p = one_clip(a["path"])
    if a["proxy"]:
        app()
        if not ready_proxy(a["path"], a["cache"]):
            return {"error": "no proxy is made of this file"}
    qt, pl, shown, errors = player(p, a["cache"], a["quality"], a["proxy"])
    pump(qt, lambda: False, 3)
    del shown[:]
    n, span = 200, 20 * FPS
    t0 = time.perf_counter()
    for i in range(n):
        f = i / (n - 1)
        pos = 30 + round(span * (2 * f if f < 0.5 else 2 - 2 * f))
        asked = time.perf_counter()
        pl.worker.request_seek(pos)
        while time.perf_counter() < t0 + (i + 1) * 0.03:
            qt.processEvents()
            time.sleep(0.001)
    t1 = time.perf_counter()
    during = [s for s in shown if s[0] <= t1]
    pump(qt, lambda: any(s[1] == pos and s[2] and s[0] >= asked for s in shown), 30)
    last = next((s[0] for s in shown if s[1] == pos and s[2] and s[0] >= asked), None)
    pl.shutdown()
    gaps = [b[0] - x[0] for x, b in zip(during, during[1:])]
    return {"fps": len(during) / (t1 - t0), "exact": sum(s[2] for s in during) / max(1, len(during)),
            "longest_gap": max(gaps, default=0) * 1000, "rest": None if last is None else max(0, last - t1) * 1000, "errors": errors[:3]}


def child_play(a):
    p, mem = cut_project(a["path"], a["seconds"], a["piece"]), Memory()
    qt, pl, shown, errors = player(p, a["cache"], a["quality"], False)
    pump(qt, lambda: False, 2)
    total = round(p["duration_us"] / US * FPS)
    del shown[:]
    pl.worker.set_playing(True)
    pump(qt, lambda: shown and not pl.worker.playing, a["seconds"] * 3)
    pl.shutdown()
    there, each = {s[1] for s in shown}, round(a["piece"] * FPS)
    missing = [f for f in range(total) if f not in there]
    at = {}                                              # position -> when first shown
    for t, pos, _ in shown:
        at.setdefault(pos, t)
    waits = []                                           # how long the picture before each cut stood
    for cut in range(each, total, each):
        before = max((f for f in at if f < cut), default=None)
        after = min((f for f in at if f >= cut), default=None)
        if before is not None and after is not None:
            waits.append((at[after] - at[before]) * 1000)
    cuts = {f // each for f in missing if f % each < 10 and f >= each}
    return {"frames": total, "missing": len(missing), "missing_by_cuts": sum(f % each < 10 and f >= each for f in missing),
            "cuts": total // each - 1, "cuts_hit": len(cuts), "peak": mem.peak, "waits": waits, "took": shown[-1][0] - shown[0][0], "errors": errors[:3]}


def child_export(a):
    """匯出 in the window, the dialog answered."""
    qt = app()
    from unittest import mock
    from PySide6.QtWidgets import QDialog, QMessageBox
    from kiasecut import gpu, renderexport
    from kiasecut.ui import main_window
    home = tempfile.mkdtemp(dir=a["cache"])
    cls = main_window.MainWindow
    cls.app_root = lambda self: home
    cls.default_library_root = lambda self: os.path.join(home, "Library")
    cls.show_project_manager = lambda self, *x, **k: None
    if not a["nvenc"]:
        gpu.nvenc_for = lambda size, codec="h264": False
    p = cut_project(a["path"], a["seconds"], a["piece"], a.get("aligned", False))
    total = round(p["duration_us"] / US * FPS)
    win = cls()
    win.relink = lambda pr: True
    win.cache_dir = lambda: a["cache"]
    win.resize(1400, 900)
    win.show()
    win.set_project(p)
    pump(qt, lambda: False, 2)
    boxes, dlg = [], main_window.ExportDialog
    with contextpatch(mock, [(QMessageBox, n, lambda *x, n=n: boxes.append((n, x[2]))) for n in ("information", "warning", "critical")] + [
            (dlg, "exec", lambda d: QDialog.Accepted), (dlg, "frames", lambda d: (0, total - 1)),
            (dlg, "result_options", lambda d: (a["out"], 0.0, p["duration_us"], {"width": W, "height": H, "fps": FPS}, a["opts"])),
            (dlg, "spec", lambda d: {"format": "mp4_h264", "audio": True})]):
        plain = not renderexport.needs_renderer(p)
        mem, t0 = Memory(), time.perf_counter()
        win.export()
        pump(qt, lambda: win.export_panel is None, 3600)
        took = time.perf_counter() - t0
        mem.stop.set()
    win.dirty = False
    win.close()
    return {"took": took, "plain": plain, "frames": total, "peak": mem.peak, "size": os.path.getsize(a["out"]) if os.path.exists(a["out"]) else 0,
            "said": boxes[0][1] if boxes else "", "error": None if boxes and boxes[0][0] == "information" else str(boxes)}


class contextpatch:
    def __init__(self, mock, what):
        self.patches = [mock.patch.object(*w) for w in what]

    def __enter__(self):
        for p in self.patches:
            p.start()

    def __exit__(self, *exc):
        for p in self.patches:
            p.stop()


CHILDREN = {"jump": child_jump, "drag": child_drag, "play": child_play, "export": child_export}


def child(kind, off, **args):
    """What child_<kind> says, in a process of its own with the engine (off: without)."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    env.pop("KIASECUT_NO_MLT", None)
    if off:
        env["KIASECUT_NO_MLT"] = "1"
    cache = tempfile.mkdtemp(prefix="cache-", dir=args.pop("work"))
    try:
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "--child", kind, json.dumps(dict(args, cache=cache))], env=env, cwd=ROOT,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3900)
    finally:
        import shutil
        shutil.rmtree(cache, ignore_errors=True)
    line = next((x for x in reversed(r.stdout.splitlines()) if x.startswith("{")), None)
    got = json.loads(line) if line else {"error": f"exit {r.returncode}: {r.stderr[-1500:]}"}
    if "yet this tried to start it" in r.stderr:
        got["error"] = "the engine was asked for: " + r.stderr[-1500:]
    return got


# -- the two exports, compared ---------------------------------------------------------------------
def frames_of(path, w, h):
    """The Y, U and V planes of each frame, as they are in the file."""
    import numpy as np
    proc = subprocess.Popen([ffmpeg(), "-v", "error", "-i", path, "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"], stdout=subprocess.PIPE)
    size = w * h * 3 // 2
    while len(raw := proc.stdout.read(size)) == size:
        a = np.frombuffer(raw, np.uint8)
        yield a[:w * h].reshape(h, w), a[w * h:w * h * 5 // 4].reshape(h // 2, w // 2), a[w * h * 5 // 4:].reshape(h // 2, w // 2)
    proc.stdout.close()
    proc.wait()


def probe(path):
    from kiasecut.build import find_ffprobe
    r = subprocess.run([find_ffprobe(), "-v", "error", "-count_packets", "-show_entries",
                        "stream=codec_type,nb_read_packets,duration,r_frame_rate,pix_fmt,color_space,color_primaries,color_transfer,color_range,bit_rate:format=duration",
                        "-of", "json", path], capture_output=True, text=True)
    return json.loads(r.stdout)


def compare(a, b):
    """How far video b is from video a: every frame against the one at its place, and against its neighbours (a file read a frame
    early or late); then the sound, the best shift within 100 ms taken out."""
    import numpy as np
    from itertools import zip_longest
    small = lambda y: y[::4, ::4].astype(np.int16)
    n = {"a": 0, "b": 0}
    worst, means, bias, shifted, prev = [], [], [], 0, None
    ring = []                                            # the last frames of a and b, small
    for fa, fb in zip_longest(frames_of(a, W, H), frames_of(b, W, H)):
        n["a"] += fa is not None
        n["b"] += fb is not None
        if fa is None or fb is None:
            continue
        d = [np.abs(x.astype(np.int16) - y) for x, y in zip(fa, fb)]
        worst.append(max(int(x.max()) for x in d))
        means.append(float(d[0].mean()))
        bias.append([float(y.mean()) - float(x.mean()) for x, y in zip(fa, fb)])
        ring.append((small(fa[0]), small(fb[0])))
        if len(ring) == 3:
            here = np.abs(ring[1][0] - ring[1][1]).mean()
            beside = min(np.abs(ring[0][0] - ring[1][1]).mean(), np.abs(ring[2][0] - ring[1][1]).mean())
            shifted += bool(beside + 0.25 < here)
            ring.pop(0)
    out = {"frames": [n["a"], n["b"]], "max": max(worst), "max_median": statistics.median(worst), "mean_y": statistics.mean(means),
           "mean_y_worst": max(means), "bias_yuv": np.mean(bias, axis=0).round(3).tolist(), "another_frame": shifted}
    snd = [np.frombuffer(subprocess.run([ffmpeg(), "-v", "error", "-i", f, "-f", "s16le", "-ac", "2", "-ar", "48000", "-"], stdout=subprocess.PIPE).stdout,
                         np.int16).reshape(-1, 2).astype(np.float32) / 32768 for f in (a, b)]
    rms, db = lambda v: float(np.sqrt(np.mean(v ** 2))), lambda v: round(20 * math.log10(max(v, 1e-9)), 1)
    lags, rest, each = [], [], 5 * 48000                 # (piece by piece: each may begin a little earlier or later)
    for at in range(0, min(len(s) for s in snd) - each + 1, each):
        x, y = (s[at + 4800:at + each - 4800] for s in snd)
        size = 1 << (2 * len(x) - 1).bit_length()
        c = np.fft.irfft(np.fft.rfft(x.mean(1), size) * np.conj(np.fft.rfft(y.mean(1), size)))
        c = np.r_[c[:2400], c[-2400:]]
        lag = int(np.argmax(c))
        lag = lag if lag < 2400 else lag - 4800          # (samples b is early)
        x, y = (x[lag:], y[:len(y) - lag]) if lag >= 0 else (x[:lag], y[-lag:])
        lags.append(lag)
        rest.append(rms(x - y))
    out["sound"] = {"samples": [len(s) for s in snd], "b_early_samples": lags, "level_db": [db(rms(s)) for s in snd], "difference_db": [db(v) for v in rest]}
    out["files"] = [probe(a), probe(b)]
    return out


# -- odd files -------------------------------------------------------------------------------------
T = "testsrc2=size=320x240:rate=25:duration=2"
RGBA = "color=c=red@0.5:s=320x240:r=25:d=2,format=rgba,drawbox=x=40:y=40:w=120:h=120:color=lime@1:t=fill:replace=1"
SOUND = ["-f", "lavfi", "-i", "sine=440:d=2"]


def odd_files(folder, video):
    """[(what it is, path, whether there is a picture in it)], made with ffmpeg; one it cannot make is left out and said."""
    os.makedirs(folder, exist_ok=True)
    src = lambda s=T: ["-f", "lavfi", "-i", s]
    x264 = ["-c:v", "libx264", "-pix_fmt"]
    rows = [("H.264 4:2:0", "a.mp4", [*src(), *x264, "yuv420p"]), ("H.264 4:4:4", "444.mp4", [*src(), *x264, "yuv444p"]),
            ("H.264 4:2:2 10-bit", "422p10.mp4", [*src(), *x264, "yuv422p10le"]), ("H.264 gray", "gray.mp4", [*src(), *x264, "gray"]),
            ("H.264 whole range (yuvj420p)", "full.mp4", [*src(), *x264, "yuvj420p"]),
            ("H.264 RGB", "rgb.mp4", [*src(), "-c:v", "libx264rgb", "-pix_fmt", "rgb24"]),
            ("HEVC 10-bit", "hevc10.mp4", [*src(), "-c:v", "libx265", "-pix_fmt", "yuv420p10le", "-x265-params", "log-level=error"]),
            ("HEVC 12-bit 4:4:4", "hevc12.mp4", [*src(), "-c:v", "libx265", "-pix_fmt", "yuv444p12le", "-x265-params", "log-level=error"]),
            ("AV1", "av1.mp4", [*src(), "-c:v", "libsvtav1"]), ("VP9", "vp9.webm", [*src(), "-c:v", "libvpx-vp9", "-b:v", "1M"]),
            ("MPEG-2 TS (does not start at 0)", "m2.ts", [*src(), "-c:v", "mpeg2video", "-q:v", "3"]),
            ("interlaced MPEG-2", "inter.mpg", [*src(), "-vf", "setfield=tff", "-c:v", "mpeg2video", "-flags", "+ildct+ilme", "-q:v", "3"]),
            ("MJPEG AVI", "mj.avi", [*src(), "-c:v", "mjpeg", "-q:v", "3"]), ("WMV2", "w.wmv", [*src(), "-c:v", "wmv2", "-b:v", "2M"]),
            ("raw YUY2 AVI", "yuy2.avi", [*src(), "-c:v", "rawvideo", "-pix_fmt", "yuyv422"]), ("raw RGB555 AVI", "rgb555.avi", [*src(), "-c:v", "rawvideo", "-pix_fmt", "rgb555le"]),
            ("raw 8-bit palette AVI", "pal8.avi", [*src("testsrc=size=320x240:rate=25:duration=2,format=rgb8"), "-c:v", "rawvideo", "-pix_fmt", "pal8"]),
            ("YUV 4:1:1 (DV)", "dv.avi", [*src("testsrc2=size=720x480:rate=30000/1001:duration=2"), "-c:v", "dvvideo", "-pix_fmt", "yuv411p"]),
            ("FFV1 gray16", "g16.mkv", [*src(), "-c:v", "ffv1", "-pix_fmt", "gray16le"]), ("FFV1 GBRP 16-bit", "gbrp16.mkv", [*src(), "-c:v", "ffv1", "-pix_fmt", "gbrp16le"]),
            ("UT Video", "ut.avi", [*src(), "-c:v", "utvideo", "-pix_fmt", "yuv422p"]), ("DNxHR", "dnx.mov", [*src("testsrc2=size=1280x720:rate=25:duration=2"), "-c:v", "dnxhd", "-profile:v", "dnxhr_hq", "-pix_fmt", "yuv422p"]),
            ("transparent ProRes 4444", "p4444.mov", [*src(RGBA), "-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuva444p10le"]),
            ("transparent QuickTime RLE", "qtrle.mov", [*src(RGBA), "-c:v", "qtrle", "-pix_fmt", "argb"]), ("transparent PNG in MOV", "png.mov", [*src(RGBA), "-c:v", "png", "-pix_fmt", "rgba"]),
            ("transparent VP9", "vp9a.webm", [*src(RGBA), "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p"]),
            ("transparent VP8", "vp8a.webm", [*src(RGBA), "-c:v", "libvpx", "-auto-alt-ref", "0", "-pix_fmt", "yuva420p"]),
            ("transparent FFV1", "ffv1a.mkv", [*src(RGBA), "-c:v", "ffv1", "-pix_fmt", "bgra"]),
            ("GIF", "a.gif", [*src()]), ("animated WebP", "a.webp", [*src(), "-c:v", "libwebp_anim", "-loop", "0"]), ("APNG", "a.apng", [*src(), "-c:v", "apng"]),
            ("variable frame rate", "vfr.mp4", [*src("testsrc2=size=320x240:rate=50:duration=2"), "-vf", "select='if(lt(t,1),1,not(mod(n,5)))'", "-fps_mode", "vfr", *x264, "yuv420p"]),
            ("odd size 321x241", "odd.mkv", [*src("testsrc2=size=321x241:rate=25:duration=2"), "-c:v", "ffv1", "-pix_fmt", "yuv444p"]),
            ("pixels not square (SAR 4:3)", "sar.mp4", [*src(), "-vf", "setsar=4/3", *x264, "yuv420p"]),
            ("one single frame", "one.mp4", [*src(), "-frames:v", "1", *x264, "yuv420p"]), ("a cover picture and sound (M4A)", "cover.m4a", None),
            ("sound alone, MP3", "s.mp3", SOUND), ("sound alone, WAV", "s.wav", SOUND), ("sound alone in MP4", "s.mp4", [*SOUND, "-c:a", "aac"])]
    out = []
    for name, file, args in rows:
        path = os.path.join(folder, file)
        try:
            if args is None:
                png = make(os.path.join(folder, "cover.png"), [*src(), "-frames:v", "1"])
                args = [*SOUND, "-i", png, "-map", "0", "-map", "1", "-c:a", "aac", "-c:v", "copy", "-disposition:v:0", "attached_pic"]
            out.append((name, make(path, args, 120), "sound alone" not in name))
        except subprocess.SubprocessError as exc:
            out.append((name + f" (not made: {exc.__class__.__name__})", None, False))
    turned = os.path.join(folder, "turned.mp4")          # as a phone held upright writes it
    if not os.path.exists(turned):
        subprocess.run([ffmpeg(), "-v", "error", "-y", "-display_rotation", "90", "-i", os.path.join(folder, "a.mp4"), "-c", "copy", turned], check=True, timeout=60)
    out.append(("turned 90° (a phone held upright)", turned, True))
    seq = os.path.join(folder, "seq_%03d.png")
    if not os.path.exists(seq % 1):
        subprocess.run([ffmpeg(), "-v", "error", "-y", *src(), seq], check=True, timeout=60)
    out += [("picture sequence (seq_%03d.png)", seq, True), ("one picture of it (PNG)", seq % 1, True), ("the recording itself (phone, variable rate)", video, True)]
    return out


def child_formats(a):
    """{name: {size, picture (saved as .npy)} or {error}} for each odd file, a picture at 1 s (0 s of one with a single frame)."""
    app()
    import numpy as np
    from PySide6.QtGui import QImage
    from kiasecut import mltlib, videoreader
    from kiasecut.client import EngineClient
    out = {}
    for name, path, _ in a["files"]:
        if path is None:
            continue
        us = 0 if "one " in name else US
        inf = videoreader.info(path) or {}
        w, h = inf.get("w", 320), inf.get("h", 240)
        try:
            if mltlib.ENABLED:                           # (an engine of its own for each: one it dies of does not take the others)
                eng = EngineClient(3840, 2160)
                try:
                    px, rw, rh = eng.media_frame(path, us, inf.get("fps") or 25, w, h)
                finally:
                    eng.close()
                img = QImage(px, rw, rh, rw * 4, QImage.Format_RGBA8888).copy()
            else:
                readers = videoreader.Readers()
                img = readers.get(path, us, w, h)
                readers.close()
            if img is None:
                out[name] = {"error": "no picture", "probed": bool(inf)}
                continue
            img = img.convertToFormat(QImage.Format_RGBA8888)
            arr = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)[:, :img.width()]
            file = os.path.join(a["keep"], f"{len(out)}-{'mlt' if mltlib.ENABLED else 'own'}.npy")
            np.save(file, arr)
            out[name] = {"size": [img.width(), img.height()], "file": file}
        except Exception as exc:
            out[name] = {"error": f"{type(exc).__name__}: {exc}"[:200], "probed": bool(inf)}
    return out


CHILDREN["formats"] = child_formats


# -- the report ------------------------------------------------------------------------------------
def p95(v):
    return sorted(v)[max(0, math.ceil(len(v) * 0.95) - 1)]


def machine():
    import platform
    from kiasecut import gpu, sysmem
    cpu = platform.processor()
    if sys.platform == "win32":
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            cpu = winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
    version = subprocess.run([ffmpeg(), "-version"], capture_output=True, text=True).stdout.splitlines()[0]
    return {"cpu": cpu, "threads": os.cpu_count(), "memory_gb": round((sysmem.available() or (0, 0))[1] / 2 ** 30, 1), "system": platform.platform(),
            "ffmpeg": ffmpeg(), "ffmpeg_version": version, "gpu": gpu.describe()}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--video", required=True)
    ap.add_argument("--work", default=os.path.join(tempfile.gettempdir(), "kiasecut-mltbench"))
    ap.add_argument("--only", nargs="*", default=PARTS, choices=PARTS)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--jumps", type=int, default=41)
    ap.add_argument("--minutes", type=float, nargs="*", default=[1, 10])
    ap.add_argument("--json")
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    a.video, a.work = (os.path.abspath(p).replace("\\", "/") for p in (a.video, a.work))      # (as a project writes them: proxies are kept by it)
    files, res = media(a.video, a.work), {"machine": machine()}
    say = lambda *x: print(*x, flush=True)
    say(json.dumps(res["machine"], ensure_ascii=False, indent=1))
    both = (("MLT", False), ("own", True))

    def keep(part, name, side, got):
        res.setdefault(part, {}).setdefault(name, {}).setdefault(side, []).append(got)
        if a.json:
            with open(a.json, "w", encoding="utf-8") as fh:
                json.dump(res, fh, ensure_ascii=False, indent=1)

    sizes = [("1x", 1.0, False, False), ("1x, CPU", 1.0, False, True), ("1/2x", 0.5, False, False), ("1/2x + proxy", 0.5, True, False)]
    for part in ("jump", "drag"):
        if part not in a.only:
            continue
        for name in ("1080p H.264", "4K H.264", "4K HEVC"):
            for label, q, proxy, cpu in sizes:
                for run in range(a.runs):
                    for side, off in (both if run % 2 == 0 else both[::-1]):
                        got = child(part, off, work=a.work, path=files[name], quality=q, proxy=proxy, cpu=cpu, n=a.jumps)
                        keep(part, f"{name} {label}", side, got)
                for side, _ in both:
                    runs = res[part][f"{name} {label}"][side]
                    bad = next((r["error"] for r in runs if r.get("error")), None) or next((r["errors"] for r in runs if r["errors"]), None)
                    if part == "jump":
                        t = [x for r in runs for x in r.get("times", ())]
                        say(f"jump  {name:12} {label:13} {side}: " + (f"median {statistics.median(t):6.0f} ms   95% {p95(t):6.0f}   slowest {max(t):6.0f}   peak {max(r.get('peak', 0) for r in runs) / 2 ** 30:.2f} GB" if t else "-"), bad or "")
                    else:
                        ok = [r for r in runs if "fps" in r]
                        say(f"drag  {name:12} {label:13} {side}: " + (" ".join(f"{k} {statistics.median(r[k] for r in ok if r[k] is not None):.2f}" for k in ("fps", "exact", "longest_gap", "rest") if any(r[k] is not None for r in ok)) if ok else "-"), bad or "")

    def export(part, name, path, seconds, piece, nvenc=True, opts=None, runs=1, keep_file=False, aligned=False):
        outs = {}
        for run in range(runs):
            for side, off in (both if run % 2 == 0 else both[::-1]):
                out = os.path.join(a.work, f"out-{side}.mp4")
                got = child("export", off, work=a.work, path=path, seconds=seconds, piece=piece, nvenc=nvenc, opts=opts or {"crf": 18, "preset": "medium"}, out=out, aligned=aligned)
                keep(part, name, side, got)
                outs[side] = out
                say(f"{part}  {name:22} {side}: {got.get('took', 0):7.1f} s   peak {got.get('peak', 0) / 2 ** 30:.2f} GB   {got.get('size', 0) / 2 ** 20:.0f} MB   {got.get('error') or ''}")
                if not keep_file:
                    os.path.exists(out) and os.remove(out)
        return outs

    if "export" in a.only:
        for minutes in a.minutes:
            for nvenc in (True, False):
                export("export", f"{minutes:g} min {'NVENC' if nvenc else 'x264'}", files["1080p H.264"], minutes * 60, 5, nvenc, runs=a.runs if minutes <= 1 else 1)
    if "cuts" in a.only:
        for nvenc in (True, False):
            export("cuts", f"200 cuts {'NVENC' if nvenc else 'x264'}", files["1080p H.264"], 200, 1, nvenc, runs=a.runs)
        for run in range(a.runs):
            for side, off in (both if run % 2 == 0 else both[::-1]):
                got = child("play", off, work=a.work, path=files["1080p H.264"], seconds=200, piece=1, quality=1.0)
                keep("cuts", "played 1x", side, got)
                w = got.get("waits") or [0]
                say(f"cuts  played {side}: {got.get('missing')} of {got.get('frames')} pictures left out, {got.get('missing_by_cuts')} of them just after a cut; "
                    f"{got.get('cuts_hit')} of {got.get('cuts')} cuts; the picture before a cut stood {statistics.median(w):.0f} ms, 95% {p95(w):.0f}, at most {max(w):.0f}", got.get("error") or got.get("errors") or "")
    if "same" in a.only:
        for name, path, aligned in (("constant rate, pieces at whole frames", files["cfr"], True), ("constant rate", files["cfr"], False),
                                    ("the recording (variable rate)", files["1080p H.264"], False)):
            for label, opts in (("lossless", {"crf": 0, "preset": "ultrafast"}), ("as exported", {"crf": 18, "preset": "medium"})):
                outs = export("same", f"{name}, {label}", path, 20 if label == "lossless" else 60, 5, label == "as exported", opts, keep_file=True, aligned=aligned)
                if not all(os.path.exists(f) for f in outs.values()):
                    continue
                got = compare(outs["MLT"], outs["own"])
                keep("same", f"{name}, {label}", "compared", got)
                say(json.dumps({k: v for k, v in got.items() if k != "files"}, ensure_ascii=False))
                for f in outs.values():
                    os.remove(f)
    if "formats" in a.only:
        import numpy as np
        odd, pics = odd_files(os.path.join(a.work, "odd"), files["1080p H.264"]), tempfile.mkdtemp(prefix="pics-", dir=a.work)
        got = {side: child("formats", off, work=a.work, files=odd, keep=pics) for side, off in both}
        for name, path, picture in odd:
            m, o = got["MLT"].get(name, {}), got["own"].get(name, {})
            note = ""
            if m.get("file") and o.get("file"):
                x, y = np.load(m["file"]).astype(np.int16), np.load(o["file"]).astype(np.int16)
                note = f"apart: mean {np.abs(x - y).mean():.2f}, most {np.abs(x - y).max()}" if x.shape == y.shape else "not the same size"
            keep("formats", name, "both", {"MLT": m.get("error") or m.get("size"), "own": o.get("error") or o.get("size"), "note": note, "picture": picture})
            say(f"{name:46} MLT {str(m.get('error') or m.get('size'))[:46]:46} own {str(o.get('error') or o.get('size'))[:40]:40} {note}")
        if got["MLT"].get("error") or got["own"].get("error"):
            say(got["MLT"].get("error"), got["own"].get("error"))


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--child":
        from kiasecut import gpu, winjob
        winjob.kill_children_on_exit()                   # (as the program: no ffmpeg is left to slow down the next one measured)
        asked_for = json.loads(sys.argv[3])
        if asked_for.get("cpu"):
            gpu.cuda = gpu.hwdecode = lambda: None
        result = CHILDREN[sys.argv[2]](asked_for)
        print("\n" + json.dumps(result, ensure_ascii=False), flush=True)
        atexit._run_exitfuncs()                          # (tests/__init__.py's folders go)
        os._exit(0)
    main()
