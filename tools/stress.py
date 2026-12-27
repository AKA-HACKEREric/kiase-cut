"""壓力測試 (heavy tier, by hand - not part of CI): scale, long playback, GPU on / off, under a memory cap.

    systemd-run --user --scope -p MemoryMax=5500M -p MemorySwapMax=0 -- python tools/stress.py
    systemd-run --user --scope -p MemoryMax=5500M -p MemorySwapMax=0 -- python tools/stress.py --preset home --gpu all --minutes 30
    python tools/stress.py --preset tiny                    (a minute or two: does the script itself work - what CI-less clouds run)

Presets (--preset): tiny (proof that it runs), home (default: 1000 / 5000 layers, a 3-hour timeline of thousands of clips,
node graphs of hundreds of nodes, 30 minutes of playback), big (more of each).
--only layers,timeline,nodes,booleans,ui,longrun    a part of it
--gpu auto|cpu|gpu|all   auto: the card the program would use; cpu: the software renderer (render.py); gpu: OpenGL on the
                         default card; all: cpu, then OpenGL on each card found (Intel + NVIDIA on a hybrid laptop: PRIME
                         offload, as 設定 > 系統 > 顯卡 does), each part run with each
--minutes N              how long the playback runs (default: the preset's)
--out FILE               where the report goes (default stress-report-<date>.md here)
--mem-limit MB           a part whose memory passes this ends itself (default 5000, and at most 300 MB under the systemd
                         scope's cap, which is the real one): its RSS or, under a cap, all the scope counts - ffmpeg and the
                         graphics driver's buffers too

Every part runs in a process of its own, under an isolated HOME (tools/benchhome.py: the real settings, Library and
Projects are never touched), with a time limit; a crash, a hang or a part over the memory limit is written down and the next
part goes on. Run it under the systemd scope above: a runaway once took the whole desktop with it (OOM).
The report (Markdown, Traditional Chinese headings) goes to the file; a short summary to the console.
"""
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

PRESETS = {
    "tiny": dict(layers=[100], timeline=[(0.25, 200)], nodes=[30], booleans=[100, 200, 400, 800], nests=[4, 6],
                 ui=True, minutes=0.5, size=(640, 360), timeout=300),
    "home": dict(layers=[1000, 5000], timeline=[(3.0, 3000)], nodes=[100, 300], booleans=[200, 400, 800, 1500, 3000],
                 nests=[4, 6, 8, 12], ui=True, minutes=30.0, size=(1920, 1080), timeout=1800),
    "big": dict(layers=[1000, 5000, 10000], timeline=[(3.0, 3000), (6.0, 10000)], nodes=[300, 1000],
                booleans=[400, 800, 1500, 3000, 6000], nests=[4, 8, 12, 16], ui=True, minutes=60.0, size=(1920, 1080), timeout=3600),
}
PARTS = ("layers", "timeline", "nodes", "booleans", "ui", "longrun")


# == the child: one part, measured ========================================================================================
def rss_mb():
    try:
        with open("/proc/self/statm") as fh:
            return int(fh.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 2 ** 20
    except (OSError, ValueError, AttributeError):
        try:
            import psutil
            return psutil.Process().memory_info().rss / 2 ** 20
        except Exception:
            return _windows_rss_mb()


def _windows_rss_mb():
    """This process's working set on Windows (no psutil needed), MB; 0 elsewhere."""
    if os.name != "nt":
        return 0.0
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                                                 "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
    try:
        k32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        c = Counters()
        c.cb = ctypes.sizeof(c)
        psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
        return c.WorkingSetSize / 2 ** 20
    except Exception:
        return 0.0


def _cgroup_dir():
    """This process's cgroup v2 folder, or None."""
    try:
        with open("/proc/self/cgroup") as fh:
            rel = next(line.split("::", 1)[1].strip() for line in fh if line.startswith("0::"))
        return os.path.join("/sys/fs/cgroup", rel.lstrip("/"))
    except (OSError, StopIteration, IndexError):
        return None


def scope_mb():
    """What the memory cap this process runs under counts (cgroup v2 memory.current: every process of the systemd scope -
    ffmpeg too - and the graphics driver's buffers, which are shared memory and in nobody's RSS), MB; None when there is
    no cap (the cgroup is then the whole desktop session's, and its total says nothing about this part)."""
    d = _cgroup_dir()
    if not d:
        return None
    try:
        with open(os.path.join(d, "memory.max")) as fh:
            if fh.read().strip() == "max":
                return None
        with open(os.path.join(d, "memory.current")) as fh:
            return int(fh.read().strip()) / 2 ** 20
    except (OSError, ValueError):
        return None


class Memory:
    """RSS and the memory cap's count (scope_mb) every 0.25 s (and the most they were); when either passes limit MB the process
    ends itself (exit 3) - the systemd scope is the real cap, this one leaves a line in the report. RSS alone missed it: the
    CPU renderer's leak was textures of the graphics driver (shared memory), the RSS stayed at 500 MB while the scope was
    OOM-killed at 5.3 GB."""

    def __init__(self, limit):
        self.limit, self.samples, self.peak, self.scope_peak, self.t0 = limit, [], 0.0, 0.0, time.monotonic()
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            m, sc = rss_mb(), scope_mb()
            self.peak = max(self.peak, m)
            self.scope_peak = max(self.scope_peak, sc or 0.0)
            self.samples.append((time.monotonic() - self.t0, m, sc))
            worst = max(m, sc or 0.0)
            if self.limit and worst > self.limit:
                what = "記憶體" if worst == m else "記憶體上限範圍（含顯示卡驅動的共享記憶體）"
                every = self.samples[:: max(1, len(self.samples) // 120)]       # (the curve up to here, for the report)
                print(json.dumps({"error": f"{what}超過上限 {self.limit:.0f} MB（{worst:.0f} MB）", "over_memory": True,
                                  "peak_mb": m, "scope_peak_mb": sc, "memory": [(round(t, 1), round(r, 1)) for t, r, _ in every],
                                  "scope_memory": [(round(t, 1), round(c, 1)) for t, _, c in every if c is not None]},
                                 ensure_ascii=False), flush=True)
                os._exit(3)
            time.sleep(0.25)


def timed(fn, n=1):
    """(median ms, max ms, result of the last call) of n calls of fn."""
    ts, out = [], None
    for _ in range(n):
        t = time.perf_counter()
        out = fn()
        ts.append((time.perf_counter() - t) * 1000)
    return statistics.median(ts), max(ts), out


def log(*a):
    print("  ", *a, file=sys.stderr, flush=True)


def make_video(folder, secs=10):
    """A test video (ffmpeg's testsrc, 1280 x 720, 30 fps) to decode, or None without ffmpeg."""
    from kiasecut import videoreader
    ff = videoreader.find_ffmpeg()
    if not ff:
        return None
    out = os.path.join(folder, "testsrc.mp4")
    r = subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=30:duration={secs}",
                        "-pix_fmt", "yuv420p", out], capture_output=True, timeout=120)
    return out if r.returncode == 0 and os.path.exists(out) else None


def renderer_for(kind, video_frame=None):
    from kiasecut import render
    if kind == "cpu":
        return render.Renderer(video_frame)
    from kiasecut import glrender
    r = glrender.make(video_frame)
    if not isinstance(r, glrender.GLRenderer):
        raise RuntimeError("這台電腦沒有可用的 OpenGL 3.3：GPU 測試做不了")
    return r


def card_of(r):
    try:
        return r.gl.ctx.info.get("GL_RENDERER", "")
    except Exception:
        return "CPU（render.py）"


def build_layers(sk, n, seed=1):
    """n layers on one 1080p canvas: shapes, texts, pen paths, and boolean groups of three (each counted once)."""
    import random
    from kiasecut import edit, project
    rng = random.Random(seed)
    clips, groups = [], []
    for i in range(n):
        if i % 10 == 9:
            groups.append(i)
        c = sk.operand(rng, f"L{i}")
        c["transform"].update(sk.random_transform(rng, uneven=False), scale=rng.uniform(0.05, 0.4))
        c["start_us"], c["duration_us"] = 0, 10 * sk.S
        clips.append(c)
    p = sk.project_of(clips)
    for i in groups:                                       # (each with the two layers under it)
        ids = [f"L{i}", f"L{i - 1}", f"L{i - 2}"]
        try:
            g = edit.make_group(p, p, ids)
            edit.set_group_boolean(p, g["id"], sk.OPS[i % 4])
        except edit.EditError:
            pass
    project.refresh_duration(p)
    return p


def build_timeline(sk, hours, n_clips, video=None, seed=2):
    """A timeline `hours` long of n_clips clips over 8 picture tracks and 2 sound tracks: shapes, texts, paths, pictures
    (missing ones too) and pieces of a test video."""
    import random
    from kiasecut import project
    rng = random.Random(seed)
    total = int(hours * 3600 * sk.S)
    tracks = [{"id": f"v{i}", "kind": "video", "name": f"V{i}", "clips": []} for i in range(8)]
    tracks += [{"id": f"a{i}", "kind": "audio", "name": f"A{i}", "clips": []} for i in range(2)]
    per = max(1, n_clips // 10)
    n = 0
    for t in tracks:
        step = total // per
        for k in range(per):
            dur = max(sk.S // 5, int(step * rng.uniform(0.3, 0.95)))
            if t["kind"] == "audio":
                c = {"id": f"s{n}", "type": "audio", "name": "s", "start_us": k * step, "duration_us": dur, "source_start_us": 0,
                     "media": {"path": "/missing/sound.mp3", "duration_us": dur}, "volume": 1.0}
            elif video and rng.random() < 0.3:
                c = sk.base(f"c{n}", type="video", start_us=k * step, duration_us=min(dur, 9 * sk.S),
                            media={"path": video, "width": 1280, "height": 720, "duration_us": 10 * sk.S})
            else:
                c = sk.operand(rng, f"c{n}")
                c["start_us"], c["duration_us"] = k * step, dur
            t["clips"].append(c)
            n += 1
    p = project.new()
    p["tracks"] = tracks
    project.refresh_duration(p)
    return project.link(p)


def build_nodes(sk, n):
    """One clip with a node effect of n filter nodes in a chain (invert / exposure / blur / swirl ...), its x animated."""
    from kiasecut import edit, fx, nodegraph as ng
    p = sk.project_of([sk.shape("a", w=1920, h=1080)])
    edit.find(p, "a")[1]["transform"]["x"] = {"keys": [[0, -0.2, 0, 0, 0, 0], [2 * sk.S, 0.2, 0, 0, 0, 0]]}
    eid = edit.add_effect(p, "a", fx.GRAPH)["id"]
    refs = ["builtin:invert", "builtin:nodes/exposure", "builtin:blur", "builtin:swirl", "builtin:sharpen"]
    prev = "input"
    for i in range(n):
        nid = edit.add_graph_node(p, "a", eid, {"type": ng.FILTER, "ref": refs[i % len(refs)]}, i * 220.0, (i % 7) * 90.0)
        edit.connect_graph(p, "a", eid, prev, nid, "src")
        prev = nid
    edit.connect_graph(p, "a", eid, prev, "output", "src")
    return p, eid


def measure_project(p, renderer, size, label, frames=5, sk=None):
    """Save, load, draw, edit, undo of project p: {key: value} for the report."""
    from kiasecut import edit, project
    out = {}
    d = tempfile.mkdtemp()
    path = os.path.join(d, "stress.kiasecut.json")
    out["save_ms"] = timed(lambda: project.save(p, path))[0]
    out["file_mb"] = os.path.getsize(path) / 2 ** 20
    out["load_ms"], _, q = timed(lambda: project.load(path, keep_original=False))
    dur = max(1, int(project.end_us(q["tracks"]) * q["fps"] / 1_000_000))
    fr = [0] + [int(dur * k / frames) for k in range(1, frames)]
    ts = []
    for f in fr:
        t = time.perf_counter()
        renderer.render(q, f, *size)
        ts.append((time.perf_counter() - t) * 1000)
    out["first_frame_ms"], out["frame_ms_median"], out["frame_ms_max"] = ts[0], statistics.median(ts[1:] or ts), max(ts)
    out["render_errors"] = len(getattr(renderer, "errors", []) or [])
    hist = edit.History(q)
    cid = next(c["id"] for t in project.all_tracks(q["tracks"]) for c in t["clips"] if c.get("type") != "audio")
    i = [0]

    def one_edit():
        i[0] += 1
        hist.do("y", lambda pr: edit.set_param(pr, cid, "transform", "y", (i[0] % 100) / 100, 0))
    out["edit_ms"], out["edit_ms_max"], _ = timed(one_edit, 10)
    out["undo_redo_ms"] = timed(lambda: (hist.undo(), hist.redo()), 10)[0]
    out["rss_mb"] = rss_mb()
    log(f"{label}: 開檔 {out['load_ms']:.0f} ms，一格 {out['frame_ms_median']:.0f} ms，一次編輯 {out['edit_ms']:.0f} ms，{out['rss_mb']:.0f} MB")
    return out


def part_layers(args, sk):
    res = {}
    r = renderer_for(args["renderer"])
    res["card"] = card_of(r)
    for n in args["layers"]:
        t = time.perf_counter()
        p = build_layers(sk, n)
        res[f"{n}"] = dict(build_ms=(time.perf_counter() - t) * 1000, **measure_project(p, r, args["size"], f"{n} 層"))
    return res


def part_timeline(args, sk):
    res = {}
    r = renderer_for(args["renderer"])
    res["card"] = card_of(r)
    video = make_video(tempfile.mkdtemp())
    for hours, n in args["timeline"]:
        t = time.perf_counter()
        p = build_timeline(sk, hours, n, video)
        key = f"{hours:g} 小時 / {n} 個片段"
        res[key] = dict(build_ms=(time.perf_counter() - t) * 1000, **measure_project(p, r, args["size"], key))
        from kiasecut import edit, project
        cid = p["tracks"][0]["clips"][len(p["tracks"][0]["clips"]) // 2]["id"]
        res[key]["split_ms"] = timed(lambda: edit.split(p, cid, edit.find(p, cid)[1]["start_us"] + 100_000))[0]
        first = p["tracks"][1]["clips"][0]["id"]
        res[key]["ripple_delete_ms"] = timed(lambda: edit.ripple_delete(p, [first]))[0]
        res[key]["clips"] = sum(len(t["clips"]) for t in project.all_tracks(p["tracks"]))
    return res


def part_nodes(args, sk):
    from kiasecut import edit
    res = {}
    r = renderer_for(args["renderer"])
    res["card"] = card_of(r)
    for n in args["nodes"]:
        t = time.perf_counter()
        p, eid = build_nodes(sk, n)
        m = measure_project(p, r, args["size"], f"{n} 個節點")
        hist = edit.History(p)
        nodes = edit.find(p, "a")[1]["effects"][0]["graph"]["nodes"]
        nid = next((k for k, v in nodes.items() if v.get("ref") == "builtin:nodes/exposure"), None)
        if nid:
            m["node_param_edit_ms"] = timed(lambda: hist.do("p", lambda q: edit.set_param(q, "a", "fx:" + eid, nid + ".exposure", 0.5, 0)), 5)[0]
        res[f"{n}"] = dict(build_ms=(time.perf_counter() - t) * 1000, **m)
    return res


def part_boolean_one(args, sk):
    """One size of a self-crossing path in a boolean group (the parent runs each in a process of its own: Qt's boolean
    cannot be stopped)."""
    import math
    from kiasecut import edit, pathops, render
    n, op = args["points"], args.get("op", "union")
    pts = [(960 + 400 * math.cos(a * 2.618), 540 + 400 * math.sin(a * 2.618)) for a in range(n)]
    p = sk.project_of([sk.path_clip("a", [sk.polygon(pts)]), sk.shape("b", w=900, h=500)])
    g = edit.make_group(p, p, ["a", "b"])
    edit.set_group_boolean(p, g["id"], op)
    ms = timed(lambda: render.Renderer().render(p, 0, 320, 180))[0]
    return {"points": n, "ms": ms, "engine": "Clipper" if pathops.available() else "Qt"}


def part_nest_one(args, sk):
    import random
    from kiasecut import render
    p, groups, ops = sk.nested_booleans(random.Random(args["depth"]), depth=args["depth"], per_level=3)
    r = renderer_for(args["renderer"])
    ms = timed(lambda: r.render(p, 0, *args["size"]), 3)
    cpu = timed(lambda: render.Renderer().render(p, 0, *args["size"]))[0]
    return {"depth": args["depth"], "operands": len(ops), "ms": ms[0], "first_ms": ms[1], "cpu_ms": cpu}


def part_ui(args, sk):
    """The real main window (offscreen when there is no display) with a big project: open it, pick a clip, step the
    playhead, move the mouse over the preview, drag a clip there, undo + redo, repaint the timeline (uibench.py's ways)."""
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from kiasecut import project
    from kiasecut.ui.main_window import MainWindow
    app = QApplication.instance() or QApplication(["kiasecut"])
    MainWindow.relink = lambda *a, **k: True
    win = MainWindow()
    win.resize(1600, 940)
    win.show()

    def settle():
        for _ in range(3):
            app.processEvents()
    res = {}
    d = tempfile.mkdtemp()
    for label, p in args["_projects"](sk):
        path = os.path.join(d, "ui.kiasecut.json")
        project.save(p, path)
        settle()
        out = {}
        t = time.perf_counter()
        win.path = path
        win.set_project(project.load(path, keep_original=False))
        settle()
        out["open_ms"] = (time.perf_counter() - t) * 1000
        clips = [c for c in project.walk_clips(win.proj["tracks"]) if c.get("type") != "audio"][:40]
        tl, pv = win.timeline, win.preview
        out["select_ms"], out["select_ms_max"], _ = timed(lambda: (tl.select(clips[0]), settle()), 10)
        k = [0]

        def step():
            k[0] += 1
            win.seek(100 + k[0])
            settle()
        out["seek_ms"], out["seek_ms_max"], _ = timed(step, 20)
        c = pv.rect().center()
        out["mouse_move_ms"], out["mouse_move_ms_max"], _ = timed(lambda: (QTest.mouseMove(pv, QPoint(c.x() + k[0] % 50, c.y())), settle()), 40)

        def drag():
            a = QPointF(c)
            for kind, pt in (("press", a), ("move", a + QPointF(20, 10)), ("move", a + QPointF(60, 30)), ("release", a + QPointF(60, 30))):
                t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
                e = QMouseEvent(t, pt, pt, Qt.NoButton if kind == "move" else Qt.LeftButton,
                                Qt.NoButton if kind == "release" else Qt.LeftButton, Qt.ControlModifier)
                {"press": pv.mousePressEvent, "move": pv.mouseMoveEvent, "release": pv.mouseReleaseEvent}[kind](e)
                settle()
        out["canvas_drag_ms"], out["canvas_drag_ms_max"], _ = timed(drag, 5)
        out["undo_redo_ms"] = timed(lambda: (win.history.undo(), win.history.redo(), settle()), 5)[0]
        out["timeline_repaint_ms"] = timed(lambda: (tl.repaint(), settle()), 10)[0]
        out["rss_mb"] = rss_mb()
        res[label] = out
        log(f"介面 {label}: 開啟 {out['open_ms']:.0f} ms，拖曳 {out['canvas_drag_ms']:.0f} ms，{out['rss_mb']:.0f} MB")
    return res                                             # (not closed: it would ask whether to save; the process ends)


def ui_projects(params):
    """The one project a ui part opens (one a process: a second set_project would ask whether to save the first)."""
    def make(sk):
        if "layers_n" in params:
            yield f"{params['layers_n']} 層", build_layers(sk, params["layers_n"])
        else:
            hours, n = params["timeline_one"]
            yield f"{hours:g} 小時 / {n} 個片段", build_timeline(sk, hours, n)
    return make


def longrun_project(sk, video):
    """A minute of 1080p: a test video, animated texts, a nested boolean group turning, a node effect, missing pictures."""
    import random
    from kiasecut import edit, fx, project
    rng = random.Random(5)
    clips = []
    if video:
        for k in range(6):
            clips.append(sk.base(f"v{k}", type="video", start_us=k * 10 * sk.S, duration_us=10 * sk.S,
                                 media={"path": video, "width": 1280, "height": 720, "duration_us": 10 * sk.S}))
    p = project.new(1920, 1080, 30)
    p["tracks"] = [{"id": "tv", "kind": "video", "name": "V", "clips": clips}]
    nest, groups, _ = sk.nested_booleans(rng, depth=5, per_level=2)
    for t in nest["tracks"]:
        for c in t["clips"]:
            c["duration_us"] = 60 * sk.S
    for k, t in enumerate(nest["tracks"]):
        p["tracks"].insert(0, t)
    p["compounds"].update({k: v for k, v in nest["compounds"].items() if k != nest["active_timeline"]})
    for i in range(6):
        tx = sk.text_clip(f"tx{i}", f"字幕 {i} 長時間播放 KiaseCut", size=20, y=-0.6 + 0.2 * i)
        tx["duration_us"] = 60 * sk.S
        tx["transform"]["rotation"] = {"keys": [[0, 0.0, 0, 0, 0, 0], [60 * sk.S, 720.0, 0, 0, 0, 0]]}
        p["tracks"].insert(0, {"id": f"tt{i}", "kind": "video", "name": "T", "clips": [tx]})
    pic = sk.base("pic", duration_us=60 * sk.S, media={"path": "/missing/picture.png", "width": 800, "height": 600})
    p["tracks"].insert(0, {"id": "tp", "kind": "video", "name": "P", "clips": [pic]})
    project.refresh_duration(p)
    p = project.link(p)
    edit.find(p, groups[0])[1]["transform"]["rotation"] = {"keys": [[0, 0.0, 0, 0, 0, 0], [60 * sk.S, 360.0, 0, 0, 0, 0]]}
    if video:
        e = edit.add_effect(p, "v0", fx.GRAPH)
        prev = "input"
        from kiasecut import nodegraph as ng
        for i, ref in enumerate(("builtin:blur", "builtin:invert", "builtin:swirl")):
            nid = edit.add_graph_node(p, "v0", e["id"], {"type": ng.FILTER, "ref": ref}, i * 200.0, 0)
            edit.connect_graph(p, "v0", e["id"], prev, nid, "src")
            prev = nid
        edit.connect_graph(p, "v0", e["id"], prev, "output", "src")
    return p


def part_longrun(args, sk):
    """Play the long-run project for N minutes through the renderer the player uses (glrender.make / render.Renderer, video
    pictures from videoreader.Readers as the player reads them while playing), frame after frame as fast as it goes.
    Memory every second (a slope: MB a minute over the second half - a leak keeps climbing), frame times, and what the
    slowest frames spent their time on: shader compiles, video decoding, Python's garbage collection."""
    import gc
    from kiasecut import project, videoreader
    try:
        import moderngl
    except Exception:
        moderngl = None
    readers = videoreader.Readers()
    spent = {"shader": 0.0, "decode": 0.0, "gc": 0.0}

    def video(path, us, w, h):
        t = time.perf_counter()
        try:
            return readers.get(path, us, w, h)
        finally:
            spent["decode"] += time.perf_counter() - t
    if moderngl is not None:
        real_program = moderngl.Context.program

        def program(self, *a, **k):
            t = time.perf_counter()
            try:
                return real_program(self, *a, **k)
            finally:
                spent["shader"] += time.perf_counter() - t
        moderngl.Context.program = program
    gc_t = [0.0]

    def on_gc(phase, info):
        if phase == "start":
            gc_t[0] = time.perf_counter()
        else:
            spent["gc"] += time.perf_counter() - gc_t[0]
    gc.callbacks.append(on_gc)
    video_path = make_video(tempfile.mkdtemp())
    p = longrun_project(sk, video_path)
    r = renderer_for(args["renderer"], video)
    card = card_of(r)
    n_frames = max(1, int(project.end_us(p["tracks"]) * p["fps"] / 1_000_000))
    end = time.monotonic() + args["minutes"] * 60
    # (a frame's time in an array of doubles, only the slowest ten with what they spent: a tuple and a dict kept a frame were the
    # 9,600 Python objects a minute the GPU run's report blamed on the program - this part measures the program, not itself)
    import array
    import heapq
    frames, slow, mem, scope, objs, f = array.array("d"), [], [], [], [], 0
    t0 = time.monotonic()
    next_mem = 0.0
    while time.monotonic() < end:
        for k in spent:
            spent[k] = 0.0
        readers.next_frame()
        t = time.perf_counter()
        r.render(p, f % n_frames, *args["size"])
        took = time.perf_counter() - t
        frames.append(took)
        if len(slow) < 10:
            heapq.heappush(slow, (took, f, dict(spent)))
        elif took > slow[0][0]:
            heapq.heapreplace(slow, (took, f, dict(spent)))
        f += 1
        now = time.monotonic() - t0
        if now >= next_mem:
            mem.append((now, rss_mb()))
            sc = scope_mb()
            if sc is not None:
                scope.append((now, sc))
            if len(mem) % 10 == 1:
                objs.append((now, len(gc.get_objects())))
            next_mem += 1.0
    times = sorted(x * 1000 for x in frames)
    pick = lambda q: times[min(len(times) - 1, int(q * len(times)))]

    def slope(pts):
        """Least squares slope, per minute, after the caches have filled: past the first third of the run (at least its
        first minute - the picture caches grow up to their limits first, by design)."""
        skip = max(60.0, pts[-1][0] / 3) if pts else 0.0
        half = [(x, y) for x, y in pts if x >= skip]
        if len(half) < 3:
            return 0.0
        mx = statistics.fmean(x for x, _ in half)
        my = statistics.fmean(y for _, y in half)
        den = sum((x - mx) ** 2 for x, _ in half)
        return 60 * sum((x - mx) * (y - my) for x, y in half) / den if den else 0.0

    def cause(took, s):
        big = max(s, key=s.get)
        if s[big] > 0.3 * took:
            return {"shader": "編譯著色器", "decode": "影片解碼", "gc": "垃圾回收（gc）"}[big] + f" {s[big] * 1000:.0f} ms"
        return "繪製本身"
    slow = [(fi, tk, s) for tk, fi, s in sorted(slow, reverse=True)]
    return {"card": card, "minutes": args["minutes"], "frames": len(frames), "video": bool(video_path),
            "p50_ms": pick(0.5), "p99_ms": pick(0.99), "max_ms": times[-1] if times else 0.0,
            "fps": len(frames) / max(1e-9, time.monotonic() - t0),
            "rss_start_mb": mem[0][1] if mem else 0.0, "rss_end_mb": mem[-1][1] if mem else 0.0,
            "rss_peak_mb": max((m for _, m in mem), default=0.0), "rss_slope_mb_per_min": slope(mem),
            "objects_slope_per_min": slope(objs),
            "scope_start_mb": scope[0][1] if scope else None, "scope_end_mb": scope[-1][1] if scope else None,
            "scope_peak_mb": max((m for _, m in scope), default=None), "scope_slope_mb_per_min": slope(scope) if scope else None, "render_errors": len(getattr(r, "errors", []) or []),
            "slowest": [{"frame": fi, "ms": tk * 1000, "cause": cause(tk, s)} for fi, tk, s in slow],
            "memory": [(round(x, 1), round(y, 1)) for x, y in mem[:: max(1, len(mem) // 120)]],
            "scope_memory": [(round(x, 1), round(y, 1)) for x, y in scope[:: max(1, len(scope) // 120)]]}


def child(argv):
    sys.path.insert(0, os.environ.get("KIASECUT_BENCH_SRC") or REPO)
    sys.path.insert(1, os.path.join(REPO, "tests"))
    if os.name == "nt":                                    # Windows keeps settings in the registry, which HOME does not move, and
        import tests  # noqa: F401                         # offscreen has no fonts of its own: the tests' own home (tests/__init__.py)
        if os.environ.get("QT_QPA_PLATFORM", "offscreen") == "offscreen":
            os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen" if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
                          else os.environ.get("QT_QPA_PLATFORM", ""))
    if not os.environ["QT_QPA_PLATFORM"]:
        del os.environ["QT_QPA_PLATFORM"]
    name = argv[argv.index("--child") + 1]
    args = json.loads(argv[argv.index("--args") + 1])
    mem = Memory(args.get("mem_limit", 5000))
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication(["kiasecut"])      # (fonts and pictures need one)
    import stresskit as sk
    if name == "ui":
        args["_projects"] = ui_projects(args)
    fn = {"layers": part_layers, "timeline": part_timeline, "nodes": part_nodes, "boolean_one": part_boolean_one,
          "nest_one": part_nest_one, "ui": part_ui, "longrun": part_longrun}[name]
    t = time.perf_counter()
    try:
        out = fn(args, sk)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        out = {"error": f"{type(exc).__name__}: {exc}"}
    out["secs"] = time.perf_counter() - t
    out["peak_mb"] = mem.peak
    out["scope_peak_mb"] = mem.scope_peak or None
    print(json.dumps(out, ensure_ascii=False, default=str), flush=True)
    os._exit(0)                                            # (no Qt teardown: its crashes at exit are not this part's)


# == the parent: parts in processes, the report =============================================================================
def under_memory_cap():
    """The memory cap this process is under (cgroup v2 memory.max), MB, or None."""
    d = _cgroup_dir()
    try:
        with open(os.path.join(d, "memory.max")) as fh:
            v = fh.read().strip()
        return None if v == "max" else int(v) / 2 ** 20
    except (OSError, TypeError, ValueError):
        return None


def gpu_modes(choice):
    """[(label, renderer, extra environment)] for --gpu."""
    if choice == "cpu":
        return [("CPU", "cpu", {})]
    if choice in ("auto", "gpu"):
        return [("GPU（預設顯卡）", "gpu", {})]
    modes = [("CPU", "cpu", {}), ("GPU（預設顯卡）", "gpu", {})]
    sys.path.insert(0, REPO)
    try:
        from kiasecut import gpuselect
        adapters = gpuselect.list_adapters()
    except Exception:
        adapters = []
    if len(adapters) > 1:
        modes = [("CPU", "cpu", {})]
        for a in adapters:
            env = gpuselect.linux_env(a["id"], adapters)
            modes.append((f"GPU {a.get('name') or a['id']}", "gpu", env))
    return modes


def run_part(name, args, env_extra, timeout, root):
    import benchhome
    env = benchhome.child_env(root, REPO)
    env.update(env_extra)
    t = time.perf_counter()
    try:
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "--child", name, "--args", json.dumps(args)],
                           env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        err = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return {"status": "逾時", "error": f"超過 {timeout:.0f} 秒沒結束", "secs": time.perf_counter() - t, "log": err[-2000:]}
    sys.stderr.write(r.stderr if len(r.stderr) < 4000 else r.stderr[-4000:])
    for line in reversed(r.stdout.strip().split("\n")):
        if line.startswith("{"):
            out = json.loads(line)
            out["status"] = "記憶體超限" if out.get("over_memory") else ("錯誤" if "error" in out else "完成")
            return out
    sig = -r.returncode if r.returncode < 0 else None
    return {"status": "當掉", "error": f"程序結束碼 {r.returncode}" + (f"（訊號 {sig}）" if sig else ""), "secs": time.perf_counter() - t,
            "log": (r.stderr or "")[-2000:]}


def fmt(v):
    if isinstance(v, float):
        return f"{v:,.1f}"
    return str(v)


def table(rows, cols):
    """Markdown table of rows [{col: value}] (cols: [(key, heading)])."""
    out = ["| " + " | ".join(h for _, h in cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        out.append("| " + " | ".join(fmt(r.get(k, "")) for k, _ in cols) + " |")
    return "\n".join(out)


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--preset", choices=sorted(PRESETS), default="home")
    ap.add_argument("--only", default=",".join(PARTS))
    ap.add_argument("--gpu", choices=("auto", "cpu", "gpu", "all"), default="auto")
    ap.add_argument("--minutes", type=float)
    ap.add_argument("--out")
    ap.add_argument("--mem-limit", type=float, default=5000)
    a = ap.parse_args(argv)
    pre = dict(PRESETS[a.preset])
    if a.minutes is not None:
        pre["minutes"] = a.minutes
    only = [p.strip() for p in a.only.split(",") if p.strip()]
    for p in only:
        if p not in PARTS:
            ap.error(f"unknown part {p} (parts: {', '.join(PARTS)})")
    out_path = a.out or os.path.abspath(time.strftime("stress-report-%Y%m%d-%H%M.md"))
    cap = under_memory_cap()
    sys.path.insert(0, HERE)
    import benchhome
    root = benchhome.prepare(os.path.join(tempfile.gettempdir(), benchhome.apart.PREFIX + "stress"))
    if cap is None:
        print("注意：沒有在記憶體上限下執行。建議：\n  systemd-run --user --scope -p MemoryMax=5500M -p MemorySwapMax=0 -- "
              "python tools/stress.py ...", file=sys.stderr)
    if cap is not None and a.mem_limit > cap - 300:          # (ended by itself, with a line in the report - before the OOM killer)
        a.mem_limit = max(cap * 0.5, cap - 300)
    base = dict(size=list(pre["size"]), mem_limit=a.mem_limit)
    timeout = pre["timeout"]
    modes = gpu_modes(a.gpu)
    report, summary, problems = [], [], []
    started = time.time()

    def go(name, args, env, label, t=timeout):
        print(f"[{time.strftime('%H:%M:%S')}] {label} …", file=sys.stderr, flush=True)
        res = run_part(name, dict(base, **args), env, t, root)
        if res["status"] != "完成":
            problems.append(f"{label}：{res['status']} - {res.get('error', '')}")
        return res

    for mlabel, renderer, env in modes:
        report.append(f"\n## 顯示卡：{mlabel}\n")
        if "layers" in only:
            res = go("layers", dict(layers=pre["layers"], renderer=renderer), env, f"規模：一個畫布上的圖層（{mlabel}）")
            report.append(f"### 規模：一個畫布上的圖層\n\n顯示卡：{res.get('card', '?')}，狀態：{res['status']} {res.get('error', '')}\n")
            rows = [dict(n=k, **v) for k, v in res.items() if isinstance(v, dict)]
            report.append(table(rows, [("n", "圖層"), ("build_ms", "建立 ms"), ("save_ms", "存檔 ms"), ("file_mb", "檔案 MB"),
                                       ("load_ms", "開檔 ms"), ("first_frame_ms", "第一格 ms"), ("frame_ms_median", "一格 ms（中位數）"),
                                       ("edit_ms", "一次編輯 ms"), ("undo_redo_ms", "復原+重做 ms"), ("rss_mb", "記憶體 MB")]))
            for r_ in rows:
                summary.append(f"{mlabel} {r_['n']} 層：開檔 {r_.get('load_ms', 0):.0f} ms，一格 {r_.get('frame_ms_median', 0):.0f} ms，"
                               f"一次編輯 {r_.get('edit_ms', 0):.0f} ms")
        if "timeline" in only:
            res = go("timeline", dict(timeline=pre["timeline"], renderer=renderer), env, f"規模：長時間線（{mlabel}）")
            report.append(f"\n### 規模：長時間線\n\n顯示卡：{res.get('card', '?')}，狀態：{res['status']} {res.get('error', '')}\n")
            rows = [dict(n=k, **v) for k, v in res.items() if isinstance(v, dict)]
            report.append(table(rows, [("n", "時間線"), ("clips", "片段"), ("save_ms", "存檔 ms"), ("file_mb", "檔案 MB"), ("load_ms", "開檔 ms"),
                                       ("frame_ms_median", "跳到某處一格 ms"), ("frame_ms_max", "最慢一格 ms"), ("edit_ms", "一次編輯 ms"),
                                       ("split_ms", "分割 ms"), ("ripple_delete_ms", "波紋刪除 ms"), ("rss_mb", "記憶體 MB")]))
            for r_ in rows:
                summary.append(f"{mlabel} {r_['n']}：開檔 {r_.get('load_ms', 0):.0f} ms，一次編輯 {r_.get('edit_ms', 0):.0f} ms")
        if "nodes" in only:
            res = go("nodes", dict(nodes=pre["nodes"], renderer=renderer), env, f"規模：節點圖（{mlabel}）")
            report.append(f"\n### 規模：節點圖\n\n顯示卡：{res.get('card', '?')}，狀態：{res['status']} {res.get('error', '')}\n")
            rows = [dict(n=k, **v) for k, v in res.items() if isinstance(v, dict)]
            report.append(table(rows, [("n", "節點"), ("load_ms", "開檔 ms"), ("first_frame_ms", "第一格 ms（含編譯）"),
                                       ("frame_ms_median", "一格 ms"), ("node_param_edit_ms", "改一個節點參數 ms"), ("rss_mb", "記憶體 MB")]))
        if "booleans" in only and renderer == modes[-1][1] and mlabel == modes[-1][0]:
            report.append("\n## 路徑運算的複雜度\n\n一條處處自我交叉的路徑（每條邊都和大部分其他邊相交）和一個矩形做路徑運算，"
                          "CPU 畫一格的時間（第一次算，不是記住的結果）。kiasecut/pathops.py 用 Clipper（pyclipper）算；沒有 pyclipper 時退回 Qt 的 "
                          "QPainterPath 布林運算：它的時間增長得比交點數快得多（800 點約 30 秒），畫面在這段時間完全停住。\n")
            rows = []
            for n in pre["booleans"]:
                res = go("boolean_one", dict(points=n), {}, f"路徑運算 {n} 點", t=min(timeout, 600))
                rows.append(dict(points=n, ms=res.get("ms", ""), engine=res.get("engine", ""), status=res["status"]))
                if res["status"] != "完成":
                    break
            report.append(table(rows, [("points", "路徑的點"), ("ms", "一格 ms"), ("engine", "算法"), ("status", "狀態")]))
            if rows:
                summary.append("路徑運算：" + "，".join(f"{r_['points']} 點 {fmt(r_['ms'])} ms" for r_ in rows))
            rows = []
            for depth in pre["nests"]:
                res = go("nest_one", dict(depth=depth, renderer=renderer), env, f"巢狀路徑運算 {depth} 層")
                rows.append(dict(res, status=res["status"]))
            report.append("\n### 巢狀路徑運算群組\n\n" + table(rows, [("depth", "層數"), ("operands", "運算元"), ("first_ms", "第一格 ms"),
                                                                      ("ms", "一格 ms"), ("cpu_ms", "CPU 一格 ms"), ("status", "狀態")]))
        if "ui" in only and pre["ui"] and mlabel == modes[-1][0]:
            rows, states = [], []
            for one in [dict(layers_n=n) for n in pre["layers"]] + [dict(timeline_one=tl) for tl in pre["timeline"]]:
                res = go("ui", dict(one, renderer=renderer), env, f"介面操作 {one}（{mlabel}）")
                states.append(f"{res['status']} {res.get('error', '')}".strip())
                rows += [dict(n=k, **v) for k, v in res.items() if isinstance(v, dict)]
            report.append(f"\n## 介面操作（真的主視窗）\n\n狀態：{'；'.join(states)}\n")
            report.append(table(rows, [("n", "專案"), ("open_ms", "開啟 ms"), ("select_ms", "選片段 ms"), ("seek_ms", "移一格 ms"),
                                       ("mouse_move_ms", "滑鼠移動 ms"), ("canvas_drag_ms", "畫布拖曳 ms"), ("canvas_drag_ms_max", "最慢拖曳 ms"),
                                       ("undo_redo_ms", "復原+重做 ms"), ("timeline_repaint_ms", "時間線重畫 ms"), ("rss_mb", "記憶體 MB")]))
            for r_ in rows:
                summary.append(f"介面 {r_['n']}：開啟 {r_.get('open_ms', 0):.0f} ms，畫布拖曳 {r_.get('canvas_drag_ms', 0):.0f} ms")
        if "longrun" in only:
            res = go("longrun", dict(minutes=pre["minutes"], renderer=renderer), env, f"長時間播放 {pre['minutes']:g} 分鐘（{mlabel}）",
                     t=pre["minutes"] * 60 + timeout)
            leak = max(res.get("rss_slope_mb_per_min", 0.0), res.get("scope_slope_mb_per_min") or 0.0)
            verdict = ("時間太短，無法判斷（至少播 5 分鐘）" if res.get("minutes", 0) < 5 else
                       "可能有記憶體洩漏" if leak > 5 else "沒有看到洩漏")
            report.append(f"\n### 長時間播放\n\n顯示卡：{res.get('card', '?')}，狀態：{res['status']} {res.get('error', '')}\n\n"
                          f"- 播了 {fmt(res.get('minutes', 0))} 分鐘、{res.get('frames', 0)} 格（約 {fmt(res.get('fps', 0))} 格／秒；"
                          f"{'有' if res.get('video') else '沒有'}測試影片）\n"
                          f"- 一格：中位數 {fmt(res.get('p50_ms', 0))} ms，p99 {fmt(res.get('p99_ms', 0))} ms，最慢 {fmt(res.get('max_ms', 0))} ms\n"
                          f"- 記憶體：開始 {fmt(res.get('rss_start_mb', 0))} MB，結束 {fmt(res.get('rss_end_mb', 0))} MB，最高 "
                          f"{fmt(res.get('rss_peak_mb', 0))} MB；快取填滿後（前三分之一之後）的斜率 {fmt(leak)} MB／分鐘（{verdict}）；Python 物件數斜率 "
                          f"{fmt(res.get('objects_slope_per_min', 0))} 個／分鐘\n"
                          + (f"- 記憶體上限範圍（整個 systemd scope：含 ffmpeg 和顯示卡驅動的共享記憶體，不在 RSS 裡）：開始 "
                             f"{fmt(res['scope_start_mb'])} MB，結束 {fmt(res['scope_end_mb'])} MB，最高 {fmt(res['scope_peak_mb'])} MB，斜率 "
                             f"{fmt(res['scope_slope_mb_per_min'])} MB／分鐘\n" if res.get("scope_start_mb") is not None else "")
                          + "\n#### 最慢的幾格\n\n"
                          + table(res.get("slowest", []), [("frame", "第幾格"), ("ms", "ms"), ("cause", "原因")])
                          + "\n\n#### 記憶體（秒, MB）\n\n" + ", ".join(f"({x:g}, {y:g})" for x, y in res.get("memory", [])) + "\n"
                          + ("\n#### 記憶體上限範圍（秒, MB）\n\n" + ", ".join(f"({x:g}, {y:g})" for x, y in res["scope_memory"]) + "\n"
                             if res.get("scope_memory") else ""))
            summary.append(f"{mlabel} 播放 {fmt(res.get('minutes', 0))} 分鐘：p50 {fmt(res.get('p50_ms', 0))} ms，p99 "
                           f"{fmt(res.get('p99_ms', 0))} ms，最慢 {fmt(res.get('max_ms', 0))} ms，記憶體斜率 {fmt(leak)} MB／分鐘（{verdict}）")
    head = ["# KiaseCut 壓力測試報告\n",
            f"- 時間：{time.strftime('%Y-%m-%d %H:%M', time.localtime(started))}，共 {(time.time() - started) / 60:.1f} 分鐘",
            f"- 預設組：{a.preset}，部分：{', '.join(only)}，顯示卡：{a.gpu}，畫面 {pre['size'][0]}×{pre['size'][1]}",
            f"- 電腦：{platform.platform()}，Python {platform.python_version()}，{os.cpu_count()} 核心",
            f"- 記憶體上限：{f'{cap:.0f} MB（cgroup）' if cap else '沒有（建議用 systemd-run 的 MemoryMax）'}；每部分自己的上限 {a.mem_limit:.0f} MB",
            "\n## 摘要\n"] + [f"- {s}" for s in summary]
    head += ["\n## 失敗、逾時、當掉\n"] + ([f"- {p}" for p in problems] or ["- 沒有"])
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(head) + "\n" + "\n".join(report) + "\n")
    print("\n== 壓力測試摘要 ==")
    for s in summary:
        print("  " + s)
    print("  問題：" + ("；".join(problems) if problems else "沒有"))
    print(f"報告：{out_path}")
    return 1 if problems else 0


if __name__ == "__main__":
    if "--child" in sys.argv:
        child(sys.argv[1:])
    else:
        sys.exit(main(sys.argv[1:]))
