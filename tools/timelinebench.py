"""時間線繪圖的壓力量測: a timeline piled with clips, painted on the real display, timed.

    python tools/timelinebench.py                         every scene, the default sizes
    python tools/timelinebench.py --tracks 120 --clips 2000 --runs 30
    python tools/timelinebench.py --gl 0                  force the software (QWidget) timeline
    python tools/timelinebench.py --gl 1                  force the GPU timeline
    python tools/timelinebench.py --both                  each in a process of its own, side by side

The project is made up here (nothing on disk is read or written): picture, text, compound, filter and sound tracks,
clips of 0.1 - 4 s laid end to end, sound clips with keyframed volume, fades and BPM ticks, transitions on some
junctions, effects, markers, a fake waveform for every clip with sound. The Timeline alone is shown in a window of
--size and each operation is done --runs times; the table shows the median and the worst, in ms, of the UI thread's time
(the operation and the event loop until the window is drawn) and, for the GPU timeline, how long the GPU then still took
(glFinish: the UI thread does not wait for it, but a GPU that cannot keep up slows the screen).

Operations: a whole repaint at three zooms (everything in view / about a minute / a few seconds), the playhead stepping
(the strip it repaints), scrolling sideways and up and down, a zoom step, the selection changing.
"""
import argparse
import json
import os
import random
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)
US = 1_000_000


def make_project(tracks, clips, seed=1):
    from kiasecut import project
    rnd = random.Random(seed)
    p = project.new()
    p["tracks"] = []
    n = 0
    kinds = ["video"] * 5 + ["text", "compound", "filter"]
    n_audio = max(1, tracks // 4)
    for ti in range(tracks):
        audio = ti >= tracks - n_audio
        kind = "audio" if audio else rnd.choice(kinds)
        t = {"id": f"t{ti}", "kind": "audio" if audio else "video", "name": f"軌道 {ti}", "clips": []}
        if not audio and rnd.random() < 0.15:
            t["color"] = rnd.choice(["#c0392b", "#2980b9", "#27ae60", "#8e44ad"])
        at = rnd.randrange(0, 2 * US)
        for ci in range(clips):
            dur = rnd.randrange(US // 10, 4 * US)
            n += 1
            c = {"id": f"c{n}", "start_us": at, "duration_us": dur, "name": f"片段 {n} 很長的名字 clip_{n}.mp4"}
            if audio or kind == "video":
                c.update(type="audio" if audio else "video", source_start_us=rnd.randrange(0, 5 * US),
                         media={"path": f"m{n % 37}.wav" if audio else f"v{n % 23}.mp4", "duration_us": 120 * US,
                                "width": 1920, "height": 1080})
                c["volume"] = 1.0
                if rnd.random() < 0.4:
                    c["volume"] = {"keys": [[k * dur // 5, rnd.uniform(0.2, 2.0), 0, 0, 0, 0] for k in range(6)]}
                if rnd.random() < 0.3:
                    c["fade_in_us"], c["fade_out_us"] = dur // 5, dur // 6
                if audio and rnd.random() < 0.3:
                    c["beat"] = {"on": True, "bpm": 128, "offset_us": 0}
            elif kind == "text":
                c.update(type="text", text={"content": f"字幕 第 {n} 句 很多字在這裡"})
            elif kind == "compound":
                c.update(type="compound", compound={"name": f"複合 {n}", "tracks": [], "width": 1920, "height": 1080, "fps": 30}, source_start_us=0)
            else:
                c.update(type="filter", name=f"濾鏡 {n}")
            if rnd.random() < 0.2:
                c["effects"] = [{"id": f"e{n}_{k}", "ref": "blur"} for k in range(rnd.randint(1, 3))]
            if rnd.random() < 0.25:                                # keyframes (diamonds on the selected one)
                c.setdefault("transform", {})["x"] = {"keys": [[k * dur // 8, k * 10.0, 0, 0, 0, 0] for k in range(9)]}
            t["clips"].append(c)
            at += dur + (0 if rnd.random() < 0.7 else rnd.randrange(0, US))
        p["tracks"].append(t)
    p["markers"] = [{"id": f"mk{i}", "t_us": i * 7 * US, "name": f"標記 {i}"} for i in range(200)]
    project.refresh_duration(p)
    return p


class FakePeaks:
    """waveform.Peaks with every file already decoded (random noise, 2 minutes)."""

    def __init__(self):
        import numpy as np
        rng = np.random.default_rng(3)
        from kiasecut import waveform
        n = int(120 / waveform.BIN_S)
        env = (np.sin(np.linspace(0, 60, n)) * 0.4 + 0.5).astype(np.float32)
        hi = (rng.random(n).astype(np.float32) * env)
        self.res = (np.stack([hi, -hi * 0.9], 1), 0.0)

    def get(self, path, stream=0):
        return self.res


def child(args):
    os.environ.setdefault("PYTHONUTF8", "1")
    if args.gl is not None:
        os.environ["KIASECUT_TIMELINE_GL"] = str(args.gl)
    from kiasecut import sharedgl
    sharedgl.configure_application()
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtWidgets import QApplication
    app = QApplication(["kiasecut"])
    from kiasecut.ui import timeline as tlmod
    from kiasecut.ui.timeline import Timeline

    t0 = time.perf_counter()
    proj = make_project(args.tracks, args.clips)
    made = time.perf_counter() - t0
    n_clips = sum(len(t["clips"]) for t in proj["tracks"])
    tl = Timeline()
    w, h = (int(v) for v in args.size.split("x"))
    tl.resize(w, h)
    tl.set_project(proj)
    tl.set_peaks(FakePeaks())
    tl.show()
    for _ in range(20):
        app.processEvents()
    gl = getattr(tlmod, "GL_TIMELINE", False)

    def settle():
        app.processEvents()

    def finish():                                  # (the GPU has really drawn it)
        f = getattr(tl, "gl_finish", None)
        if f:
            f()

    paints = [0, 0.0]
    inner = tl._paint

    def counted(p):                                # (how many paints, and their own time)
        a = time.perf_counter()
        inner(p)
        paints[0] += 1
        paints[1] += time.perf_counter() - a
    tl._paint = counted

    def timed(fn, runs):
        """(median, worst) ms of fn(i) through the window being drawn and the GPU done, and how many paints a run
        made: an operation that painted nothing measured nothing."""
        out, gpu = [], []
        paints[0] = 0
        for i in range(runs):
            a = time.perf_counter()
            fn(i)
            settle()
            b = time.perf_counter()
            finish()
            out.append((b - a) * 1000)
            gpu.append((time.perf_counter() - b) * 1000)
        return statistics.median(out), max(out), paints[0] / runs, statistics.median(gpu)

    total_s = proj["duration_us"] / US
    view_w = w - tl.header_w
    rows = {}

    def zoom(px_per_s, scroll=0.0):
        tl.px_per_s, tl.scroll_s = px_per_s, scroll
        tl.update()
        settle()

    def full(_i):
        tl.update()

    zooms = [("全部在畫面內", view_w / total_s), ("約一分鐘", view_w / 60), ("幾秒", view_w / 4)]
    for name, pps in zooms:
        zoom(pps, 0 if pps == zooms[0][1] else total_s * 0.3)
        rows[f"整個重畫：{name}"] = timed(full, args.runs)

    zoom(view_w / 60, total_s * 0.3)
    start = int(tl._sec(tl.header_w + 50) * tl.fps)

    def step(i):
        tl.set_position(start + i, follow=False)
    rows["播放頭前進一格"] = timed(step, args.runs * 3)

    def follow(i):                                 # playing with 跟隨: the whole view each frame
        tl.follow_play = True
        tl.set_position(start + 600 + i * 2, follow=True, playing=True)
        tl.update()
    rows["播放跟隨（每格整個重畫）"] = timed(follow, args.runs * 2)

    def hscroll(i):
        tl.scroll_s += 0.5 * (1 if i % 2 == 0 else -1) * 3
        tl.update()
    rows["左右捲動"] = timed(hscroll, args.runs)

    def vscroll(i):
        tl.vbar.setValue(tl.vbar.value() + (60 if (i // 5) % 2 == 0 else -60))
        tl.update()
    rows["上下捲動"] = timed(vscroll, args.runs)

    def zoomstep(i):
        k = 1.15 if (i // 4) % 2 == 0 else 1 / 1.15
        tl.px_per_s *= k
        tl.update()
    rows["縮放一步"] = timed(zoomstep, args.runs)

    ids = [c["id"] for t in proj["tracks"][:3] for c in t["clips"][:40]]

    def select(i):
        tl.selection.set({ids[i % len(ids)]}, ids[i % len(ids)]) if hasattr(tl.selection, "set") else None
        tl.selected_ids = {ids[i % len(ids)]}
        tl._primary = ids[i % len(ids)]
        tl.update()
    rows["換選取的片段"] = timed(select, args.runs)

    zoom(view_w / total_s, 0)

    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent
    moves = []

    def mouse(i):                                  # (the timeline's own handling: the event loop round it is not its)
        pos = QPointF(tl.header_w + 40 + (i * 13) % (view_w - 80), 60 + (i * 7) % (h - 100))
        ev = QMouseEvent(QEvent.MouseMove, pos, tl.mapToGlobal(pos), Qt.NoButton, Qt.NoButton, Qt.NoModifier)
        a = time.perf_counter()
        app.sendEvent(tl, ev)
        moves.append((time.perf_counter() - a) * 1000)
    timed(mouse, args.runs * 2)
    rows["滑鼠在時間線上移動"] = (statistics.median(moves), max(moves), None, 0.0)

    result = {"gl": bool(gl), "clips": n_clips, "tracks": len(proj["tracks"]), "made_s": made, "rows": rows,
              "size": args.size}
    print("RESULT " + json.dumps(result, ensure_ascii=False))
    sys.stdout.flush()
    os._exit(0)


def show(results):
    keys = list(results[0]["rows"])
    head = ["操作"] + [("GPU" if r["gl"] else "CPU") + "（中位 / 最差 ms" + ("；+ 等 GPU 畫完" if r["gl"] else "") + "）" for r in results]
    print(f"\n{results[0]['tracks']} 軌、{results[0]['clips']} 個片段、視窗 {results[0]['size']}")
    print(" | ".join(head))
    for k in keys:
        print(" | ".join([k] + [f"{r['rows'][k][0]:.1f} / {r['rows'][k][1]:.1f}" + (f"；+{r['rows'][k][3]:.1f}" if r["gl"] else "") + ("" if r['rows'][k][2] is None or abs(r['rows'][k][2] - 1) < 0.01 else f"（畫 {r['rows'][k][2]:.1f} 次）") for r in results]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tracks", type=int, default=80)
    ap.add_argument("--clips", type=int, default=1500)
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--size", default="1600x700")
    ap.add_argument("--gl", type=int, default=None)
    ap.add_argument("--both", action="store_true")
    ap.add_argument("--child", action="store_true")
    args = ap.parse_args()
    if args.child:
        return child(args)
    modes = [0, 1] if args.both else [args.gl]
    results = []
    for g in modes:
        cmd = [sys.executable, "-u", __file__, "--child", "--tracks", str(args.tracks), "--clips", str(args.clips),
               "--runs", str(args.runs), "--size", args.size] + ([] if g is None else ["--gl", str(g)])
        env = dict(os.environ, PYTHONUTF8="1")
        out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, cwd=REPO)
        line = next((ln for ln in out.stdout.splitlines() if ln.startswith("RESULT ")), None)
        if line is None:
            print(out.stdout[-3000:], out.stderr[-3000:])
            continue
        results.append(json.loads(line[7:]))
    if results:
        show(results)


if __name__ == "__main__":
    main()
