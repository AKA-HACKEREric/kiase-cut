"""Measure reading video files: starting a stream, jumping, playing, scrubbing, making a proxy.

    python tools/videobench.py [--media FOLDER] [--only start jump play scrub proxy] [--json OUT] [--compare OLD.json]

The files are long-GOP ones like a camera's or a phone's (tools/bench.py's own video has short GOPs and hides what a
jump costs): an H.264 1080p60 with a key frame every 5 s and an HEVC 4K60 10-bit with one every 4.2 s, read from
--media (default /mnt/data/vidtest, else the cache folder) and made there with ffmpeg when missing.

What is timed, per file, at half the file's size (the 預覽畫質 1/2x):
  start   a stream from 0 s: until its first picture
  jump    a stream from 3.7 s (the middle of a GOP): until its first picture
  play    the pictures after that, one by one (ms a picture), 1 stream and 4 streams of the file at once
  scrub   3 s of dragging over the file, 30 positions a second, one after the other: ms until each picture
  proxy   making the preview proxy: until the part at the playhead can be read, until all of it is made, and the ms a picture
          of a stream that plays meanwhile
"""
import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasecut import gpu, proxies, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402

US = 1_000_000
FILES = {
    "h264_1080": ["-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=60,noise=alls=12:allf=t", "-t", "20", "-c:v", "libx264",
                  "-preset", "veryfast", "-g", "300", "-b:v", "20M"],
    "hevc4k": ["-f", "lavfi", "-i", "testsrc2=size=3840x2160:rate=60,noise=alls=12:allf=t", "-t", "12", "-c:v", "libx265",
               "-preset", "ultrafast", "-x265-params", "keyint=250", "-pix_fmt", "yuv420p10le", "-b:v", "40M"],
}
JUMP_S = 3.7
LONG = {"h264_1080": 14, "hevc4k": 9}       # the proxy is timed on the file this many times more in a row (5 min, 2 min): as a real one


def media(folder):
    os.makedirs(folder, exist_ok=True)
    out = {}
    for name, args in FILES.items():
        path = os.path.join(folder, name + ".mp4")
        if not os.path.exists(path):
            subprocess.run([find_ffmpeg(), "-v", "error", "-y", *args, path], check=True, timeout=1800)
        out[name] = path
        long_ = os.path.join(folder, name + "_long.mp4")
        if not os.path.exists(long_):
            subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-stream_loop", str(LONG[name]), "-i", path, "-c", "copy", long_],
                           check=True, timeout=600)
        out[name + "_long"] = long_
    return out


YUV = [True]


def new_readers():
    """The preview's readers: the card's decoder where it helps, and pictures sent as YUV (as to the GL renderer) unless --rgba."""
    r = videoreader.Readers(preview=True)
    r.yuv = YUV[0]
    return r


def ms(t0):
    return (time.perf_counter() - t0) * 1000


def first_picture(path, seconds, repeats=5):
    """ms until the first picture of a new stream at `seconds` (the median of `repeats`; the first run warms the file cache)."""
    inf = videoreader.info(path)
    w, h = inf["w"] // 2, inf["h"] // 2
    times = []
    for _ in range(repeats + 1):
        readers = new_readers()
        t0 = time.perf_counter()
        img = readers.get(path, round(seconds * US), w, h)
        times.append(ms(t0))
        readers.close()
        if img is None:
            return None
    return statistics.median(times[1:])


def play(path, streams, frames=120):
    """ms a frame, reading `streams` streams of the file at once, front to back (median, slowest)."""
    inf = videoreader.info(path)
    w, h = inf["w"] // 2, inf["h"] // 2
    readers = new_readers()
    step = US / inf["fps"]
    starts = [round(k * 1.0 * US) for k in range(streams)]
    for s in starts:
        readers.get(path, s, w, h)
    times = []
    for i in range(1, frames):
        t0 = time.perf_counter()
        readers.next_frame()
        for s in starts:
            readers.get(path, round(s + i * step), w, h)
        times.append(ms(t0))
    readers.close()
    return statistics.median(times), max(times)


def scrub(path, seconds=3.0, rate=30, span=8.0):
    """Dragging the playhead over `span` seconds of the file for `seconds`, forwards then back: ms until each picture (median,
    slowest, the median of the way back - over what was just shown). With Readers.scrub (the key frame before the frame, and
    kept pictures) where there is one; else every position starts a stream, as a jump without an engine."""
    inf = videoreader.info(path)
    w, h = inf["w"] // 2, inf["h"] // 2
    readers = new_readers()
    scrubber = getattr(readers, "scrub", None)
    if scrubber:
        from kiasecut import scrub as keys
        readers.kept.set_limit(512 << 20)
        end = time.time() + 120
        while keys.times(path) is None and keys.busy() and time.time() < end:      # (read once in the background after an import)
            time.sleep(0.02)
    n = round(seconds * rate)
    times = []
    for i in range(n):
        f = i / (n - 1)
        at = span * (2 * f if f < 0.5 else 2 - 2 * f) + 0.31
        t0 = time.perf_counter()
        got = scrubber(path, round(at * US), w, h) if scrubber else None
        if got is None:
            readers.recent.clear()                   # (every position is a jump)
            readers.get(path, round(at * US), w, h)
        times.append(ms(t0))
    readers.close()
    return statistics.median(times), max(times), statistics.median(times[n // 2:])


def proxy(path, at=60.0):
    """Making the preview proxy of the file: {first: seconds until the part the playhead (at `at` seconds) is in can be read - the
    whole file where proxies are not made in parts, whole: seconds until all of it is made, alone: ms a picture [median, slowest] of
    a stream playing with nothing else running, during: the same while the proxy is being made (the player says it is playing, so
    proxies made in parts wait), made_during: parts finished meanwhile}."""
    inf = videoreader.info(path)
    w, h = inf["w"] // 2, inf["h"] // 2
    out = {"alone": play(path, 1, 240)}
    lookup = getattr(proxies, "lookup", None)

    def ready(folder):
        if lookup:
            return lookup(folder, path, inf, round(at * US)) is not None
        return proxies.request(folder, path, inf) is not None

    def clear(folder):
        while proxies.busy():
            time.sleep(0.02)
        for n in os.listdir(folder):
            os.remove(os.path.join(folder, n))
        os.rmdir(folder)

    folder = tempfile.mkdtemp(prefix="videobench-proxy-", dir=os.path.dirname(path))
    try:
        proxies._wanted.pop(path, None)
        t0 = time.perf_counter()
        ready(folder)
        while "whole" not in out:
            if "first" not in out and ready(folder):
                out["first"] = time.perf_counter() - t0
            if not proxies.busy():
                out["whole"] = time.perf_counter() - t0
            time.sleep(0.01)
        out.setdefault("first", out["whole"])
        if not any(n.endswith(".mp4") for n in os.listdir(folder)):
            out["first"] = out["whole"] = None
    finally:
        clear(folder)
    folder = tempfile.mkdtemp(prefix="videobench-proxy-", dir=os.path.dirname(path))
    try:
        proxies._wanted.pop(path, None)
        readers = new_readers()                      # (reads the file itself: what making the proxy costs a stream that plays)
        readers.get(path, 0, w, h)
        ready(folder)
        step, times, i = US / inf["fps"], [], 1
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 4.0 and (proxies.busy() or i < 30):
            t1 = time.perf_counter()
            getattr(proxies, "activity", lambda: None)()
            readers.get(path, round(i * step), w, h)
            times.append(ms(t1))
            i += 1
            time.sleep(max(0.0, 1 / inf["fps"] - (time.perf_counter() - t1)))      # (at the file's pace, as playing does)
        out["made_during"] = len([n for n in os.listdir(folder) if n.endswith(".mp4")])
        out["during"] = (statistics.median(times), max(times))
        readers.close()
    finally:
        clear(folder)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    default = "/mnt/data/vidtest" if os.path.isdir("/mnt/data/vidtest") else os.path.join(
        tempfile.gettempdir() if os.name == "nt" else os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")), "kiasecut-bench")
    ap.add_argument("--media", default=default)
    ap.add_argument("--only", nargs="*", default=[])
    ap.add_argument("--no-gpu", action="store_true", help="with the 設定 switch GPU 加速 off")
    ap.add_argument("--max-streams", type=int, default=0, help="keep at most this many ffmpeg streams open (a software 4K HEVC "
                    "decoder holds ~0.9 GB: 3 fit under a 3.5 GB memory limit); play with more streams than this is left out")
    ap.add_argument("--rgba", action="store_true", help="pictures as RGBA (an export's, the CPU renderer's), not the preview's YUV")
    ap.add_argument("--json")
    ap.add_argument("--compare")
    a = ap.parse_args()
    gpu.enabled = not a.no_gpu
    YUV[0] = not a.rgba
    videoreader.ENGINE = False                       # (no engine here: a jump starts a stream)
    if a.max_streams:
        videoreader.MAX_STREAMS = a.max_streams
    files = media(a.media)
    old = json.load(open(a.compare, encoding="utf-8")) if a.compare else {}
    res = {}

    def want(name):
        return not a.only or name in a.only

    def show(name, label, value, unit="ms"):
        res[f"{name}.{label}"] = value
        text = "失敗" if value is None else f"{value:8.1f} {unit}"
        was = old.get(f"{name}.{label}")
        if value is not None and isinstance(was, (int, float)) and was:
            text += f"   之前 {was:.1f}（{(value - was) / was * 100:+.0f}%）"
        print(f"  {label:30s} {text}", flush=True)

    print(gpu.describe())
    for name, path in files.items():
        if name.endswith("_long"):
            continue
        inf = videoreader.info(path)
        print(f"{name}: {inf['w']} x {inf['h']} {inf['fps']:g} fps {inf['codec']}，以 {inf['w'] // 2} x {inf['h'] // 2} 讀取")
        if want("start"):
            show(name, "從 0 秒開串流到第一幀", first_picture(path, 0.0))
        if want("jump"):
            show(name, f"跳到 {JUMP_S} 秒到第一幀", first_picture(path, JUMP_S))
        if want("play"):
            for n in (1, 4):
                if a.max_streams and n > a.max_streams and inf["w"] > 1920:
                    print(f"  播放 {n} 個串流：略過（--max-streams {a.max_streams}）")
                    continue
                med, worst = play(path, n)
                show(name, f"播放 {n} 個串流 每幀中位數", med)
                show(name, f"播放 {n} 個串流 每幀最慢", worst)
        if want("scrub"):
            med, worst, back = scrub(path)
            show(name, "拖曳 3 秒 每次中位數", med)
            show(name, "拖曳 3 秒 每次最慢", worst)
            show(name, "拖曳 回頭那一半 中位數", back)
        if want("proxy"):
            long_ = proxies.duration(files[name + "_long"]) if hasattr(proxies, "duration") else (LONG[name] + 1) * 20.0
            print(f"  代理檔用 {long_:.0f} 秒長的檔（同一段重複），播放頭在 60 秒")
            got = proxy(files[name + "_long"])
            show(name, "代理檔：播放頭那一段可用", got["first"], "s")
            show(name, "代理檔：整檔做完", got["whole"], "s")
            show(name, "單獨播放 每幀中位數", got["alone"][0])
            show(name, "單獨播放 每幀最慢", got["alone"][1])
            show(name, "做代理時播放 每幀中位數", got["during"][0])
            show(name, "做代理時播放 每幀最慢", got["during"][1])
            show(name, "播放的 4 秒內做好的代理段數", float(got["made_during"]), "個")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    os._exit(0)
