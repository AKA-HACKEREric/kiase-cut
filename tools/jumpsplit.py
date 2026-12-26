"""Where the time of one jump goes (the preview's playhead put somewhere else in a video), without the MLT engine and with it.

    python tools/jumpsplit.py --video FILE [--n 20] [--json OUT]

Medians over n random places of the file, at its full size as the preview reads it (NV12). Nothing else should be running.
  own     what videoreader.py does for a jump - an ffmpeg of its own - in steps, each command going one step further than the last:
          the program starts / + the file is opened, its header read / + its decoder starts and gives the key frame before the place /
          + the frames from there to the place. Then the same whole command with other options.
  engine  one picture of the MLT engine: its file open already / opened again by the same process / the engine started too
  others  what could stand in: the key frame before the place alone (Readers.scrub), the preview proxy, and Qt's own player kept open
          on the file (QMediaPlayer: the FFmpeg that comes with PySide6)
"""
import argparse
import atexit
import json
import os
import random
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:] = [ROOT] + [p for p in sys.path if os.path.abspath(p or ".") != os.path.join(ROOT, "tools")]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("KIASECUT_NO_MLT", None)                  # (both are measured here)

import tests  # noqa: E402,F401  (settings and caches of its own)
from PySide6.QtCore import QUrl  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import gpu, proxies, scrub, videoreader, winjob  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402

US = 1_000_000


def timed(fn):
    t = time.perf_counter()
    got = fn()
    return (time.perf_counter() - t) * 1000, got


def first_bytes(cmd, size):
    """ms until the first `size` bytes a command writes are here (0: until it has ended)."""
    t = time.perf_counter()
    if not size:
        subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=videoreader.NO_WINDOW)
        return (time.perf_counter() - t) * 1000
    proc, out = videoreader._spawn(cmd, size)
    view, got = memoryview(bytearray(size)), 0
    while got < size:
        n = out.readinto(view[got:])
        if not n:
            break
        got += n
    took = (time.perf_counter() - t) * 1000 if got == size else None
    proc.kill()
    proc.wait()
    out.close()
    return took


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--video", required=True)
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--json")
    a = ap.parse_args()
    winjob.kill_children_on_exit()
    qt = QApplication.instance() or QApplication([])
    path = os.path.abspath(a.video).replace("\\", "/")
    inf = videoreader.info(path)
    w, h, yuv = inf["w"], inf["h"], videoreader.yuv_format(inf)
    size, frame = videoreader.YuvImage.size(w, h), US / inf["fps"]
    while (keys := scrub.times(path)) is None:
        time.sleep(0.05)
    r = random.Random(5)
    places = [round(r.uniform(US, keys[-1])) for _ in range(a.n)]
    before = [max(k for k in keys if k <= p) for p in places]
    res = {"file": {k: inf[k] for k in ("w", "h", "fps", "codec", "pix")}, "frames from the key frame to the place, median":
           round(statistics.median((p - k) / frame for p, k in zip(places, before)))}

    def note(name, values):
        v = [x for x in values if x is not None]
        res[name] = {"median": round(statistics.median(v)), "min": round(min(v)), "max": round(max(v)), "n": len(v)} if v else None
        print(f"{name:75}", res[name], flush=True)

    def command(us, extra=(), hw=None):
        cmd = videoreader.Stream.command(path, us, w, h, inf["fps"], hw, inf["matrix"], None, inf["codec"], yuv)
        at = cmd.index("-ss")
        cmd[at:at] = extra
        return cmd

    print(json.dumps(res), flush=True)
    ff = find_ffmpeg()
    note("own: ffmpeg starts and ends", [first_bytes([ff, "-v", "error", "-version"], 0) for _ in places])
    note("own: + file opened, header read", [first_bytes([ff, "-v", "error", "-nostdin", "-ss", f"{p / US:.6f}", "-i", path, "-map", "0:v:0",
                                                          "-c", "copy", "-frames:v", "1", "-f", "null", "-"], 0) for p in places])
    note("own: + the key frame before the place decoded", [first_bytes(command(k), size) for k in before])
    note("own: + the frames up to the place (the whole jump)", [first_bytes(command(p), size) for p in places])
    for name, extra, hw in (("1 thread", ["-threads", "1"], None), ("2 threads", ["-threads", "2"], None), ("4 threads", ["-threads", "4"], None),
                            ("threads by slice", ["-thread_type", "slice"], None), ("no loop filter on frames nothing refers to", ["-skip_loop_filter", "noref"], None),
                            ("little looked at first (-probesize 32k -analyzeduration 0)", ["-probesize", "32768", "-analyzeduration", "0"], None),
                            ("the card decodes, cuda", (), "cuda"), ("the card decodes, d3d11va", (), "d3d11va")):
        note(f"own, the whole jump: {name}", [first_bytes(command(p, extra, hw), size) for p in places])

    def jump(readers):
        readers.recent.clear()
        return lambda p: timed(lambda: readers.get(path, p, w, h))[0]

    videoreader.ENGINE = False
    readers = videoreader.Readers(preview=True)
    readers.yuv = True
    ms = []
    for p in places:
        for s in readers.streams:
            s.close()
        readers.streams.clear()
        ms.append(jump(readers)(p))
    readers.close()
    note("own: Readers.get, as the preview calls it", ms)

    from kiasecut.client import EngineClient
    eng = EngineClient(3840, 2160)
    eng.media_frame(path, 0, 30.0, w, h)
    note("engine: file open already", [timed(lambda: eng.media_frame(path, p, 30.0, w, h))[0] for p in places])
    note("engine: file open already, the key frame before the place", [timed(lambda: eng.media_frame(path, k, 30.0, w, h))[0] for k in before])
    note("engine: file opened again by the same process", [timed(lambda: eng.media_frame(path, p, 30.0 + (i + 1) / 1000, w, h))[0]     # (kept by path and rate)
                                                           for i, p in enumerate(places)])
    eng.close()

    def fresh(p):
        e = EngineClient(3840, 2160)
        e.media_frame(path, p, 30.0, w, h)
        return e
    ms = []
    for p in places[:6]:
        t, e = timed(lambda: fresh(p))
        ms.append(t)
        e.close()
    note("engine: started for it", ms)

    ms, near = [], []
    for p, k in zip(places, before):                     # (readers of its own each: nothing is kept)
        readers = videoreader.Readers(preview=True)
        readers.kept.set_limit(1 << 30)
        readers.yuv = True
        t, got = timed(lambda: readers.scrub(path, p, w, h))
        ms.append(t if got else None)
        near.append((p - k) / US * 1000)
        readers.close()
    note("stand-in: the key frame before the place (Readers.scrub)", ms)
    note("          ... how long before the place it is (ms of the video)", near)

    folder = tempfile.mkdtemp()
    proxies.request(folder, path, inf)
    while proxies.busy():
        time.sleep(0.05)
    readers = videoreader.Readers(folder, preview=True)
    readers.yuv = True
    if proxies.request(folder, path, inf):
        ms = []
        for p in places:
            for s in readers.streams:
                s.close()
            readers.streams.clear()
            ms.append(timed(lambda: readers.get(path, p, w // 2, h // 2))[0])
        note("stand-in: the preview proxy (half size)", ms)
    readers.close()

    from PySide6.QtMultimedia import QMediaPlayer, QVideoSink
    pl, sink, came = QMediaPlayer(), QVideoSink(), []
    pl.setVideoSink(sink)
    sink.videoFrameChanged.connect(lambda f: came.append((time.perf_counter(), f.startTime(), f.isValid() and f.toImage().width())))
    pl.setSource(QUrl.fromLocalFile(path))
    pl.pause()

    def until(test, seconds):
        end = time.perf_counter() + seconds
        while not test() and time.perf_counter() < end:
            qt.processEvents()
            time.sleep(0.0005)
    until(lambda: came, 10)
    until(lambda: False, 0.5)
    ms, off = [], []
    for p in places:
        del came[:]
        t = time.perf_counter()
        pl.setPosition(p // 1000)
        until(lambda: any(c[2] for c in came), 5)
        until(lambda: False, 0.15)                       # (one that comes after the first: is the first the right one?)
        good = [c for c in came if c[2]]
        ms.append((good[0][0] - t) * 1000 if good else None)
        off.append((good[0][1] - p) / 1000 if good and good[0][1] >= 0 else None)
    note("kept open: QMediaPlayer, the first picture after setPosition", ms)
    note("          ... how far from the place it is (ms of the video)", off)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    atexit._run_exitfuncs()                              # (tests/__init__.py's folders go)
    os._exit(0)
