"""Where the time of every frame of an export goes, and whose the memory is (the program's own renderer: KIASECUT_NO_MLT=1).

    python tools/exportsplit.py --video FILE [--seconds 60] [--only frames parts memory] [--json OUT]

  frames  an export of cuts only and one of the same cuts with effects and a text, NVENC and x264, each step timed as it runs:
          the drawing thread waits for a decoded picture / sends it to the card / asks for the drawing / waits for the card / reads the
          picture back / waits for the writing thread; the writing thread writes to ffmpeg (which turns RGBA to YUV and encodes);
          and how busy the CPU and the card were
  parts   what each part could do alone, frames a second: decoding (RGBA, NV12), ffmpeg taking in / converting / encoding pictures,
          reading back from the card (blocking, by a pixel buffer a frame later, NV12's size), and the file cut by ffmpeg alone
  memory  匯出 in the window with the engine and without: what each process held when all together held the most
"""
import argparse
import atexit
import ctypes
import json
import os
import queue
import statistics
import subprocess
import sys
import tempfile
import threading
import time

import mltbench as mb                                    # (its first lines put this source tree on sys.path)

US, W, H, FPS = mb.US, mb.W, mb.H, mb.FPS
EFFECTS = ("builtin:glow", "builtin:color_adjust", "builtin:vignette")


def cpu_times():
    """(busy, all) processor time of the whole computer so far."""
    if sys.platform == "win32":
        idle, kernel, user = (ctypes.c_uint64() for _ in range(3))
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        return kernel.value + user.value - idle.value, kernel.value + user.value      # (kernel has the idle time in it)
    v = [int(x) for x in open("/proc/stat").readline().split()[1:9]]
    return sum(v) - v[3] - v[4], sum(v)


class Card:
    """nvidia-smi asked five times a second: median use of the card, its encoder and its decoder, %."""

    def __init__(self):
        try:
            self.proc = subprocess.Popen(["nvidia-smi", "--query-gpu=utilization.gpu,utilization.encoder,utilization.decoder", "--format=csv,noheader,nounits",
                                          "-lms", "200"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        except OSError:
            self.proc = None

    def stop(self):
        if self.proc is None:
            return None
        self.proc.kill()
        rows = [[int(x) for x in line.split(",")] for line in self.proc.stdout if line.count(",") == 2 and "N/A" not in line]
        return dict(zip(("gpu", "encoder", "decoder"), (statistics.median(c) for c in zip(*rows)))) if rows else None


class Clock:
    """ms spent in named calls, by thread name."""

    def __init__(self):
        self.ms, self.n = {}, {}

    def wrap(self, owner, name, label):
        real = getattr(owner, name)

        def run(*a, **k):
            t = time.perf_counter()
            try:
                return real(*a, **k)
            finally:
                key = label if threading.current_thread() is threading.main_thread() else label + " (other thread)"
                self.ms[key] = self.ms.get(key, 0.0) + (time.perf_counter() - t) * 1000
                self.n[key] = self.n.get(key, 0) + 1
        setattr(owner, name, run)


def project_for(path, seconds, effects):
    from kiasecut import edit, project
    p = mb.cut_project(path, seconds, 5)
    if effects:
        level = project.timeline(p)
        for c in list(project.walk_clips(level["tracks"])):
            for ref in EFFECTS:
                edit.add_effect(level, c["id"], ref)
        edit.add_text(p, 0, "KiaseCut 匯出測試", round(seconds * US))
    return p


def child_frames(a):
    mb.app()
    import moderngl
    from kiasecut import gpu, gpusync, project, renderexport, videoreader
    if not a["nvenc"]:
        gpu.nvenc_for = lambda size, codec="h264": False
    p, clock = project_for(a["path"], a["seconds"], a["effects"]), Clock()
    clock.wrap(videoreader.Readers, "get", "get")
    clock.wrap(moderngl.Texture, "write", "upload")
    clock.wrap(gpusync, "finish", "finish")
    clock.wrap(moderngl.Framebuffer, "read_into", "read")
    clock.wrap(renderexport, "_sound", "sound")
    from kiasecut import glrender
    clock.wrap(glrender.GLRenderer, "render", "render")
    clock.wrap(queue.Queue, "put", "put")
    RealPopen, writes = subprocess.Popen, [0.0, 0]

    class Timed:
        def __init__(self, pipe):
            self.pipe = pipe

        def write(self, data):
            t = time.perf_counter()
            self.pipe.write(data)
            writes[0] += (time.perf_counter() - t) * 1000
            writes[1] += 1

        def __getattr__(self, name):
            return getattr(self.pipe, name)

    class Popen(RealPopen):
        def __init__(self, cmd, *x, **k):
            super().__init__(cmd, *x, **k)
            if "rawvideo" in cmd and "-" in cmd and cmd[cmd.index("-i") + 1] == "-":
                self.stdin = Timed(self.stdin)
    subprocess.Popen = Popen
    total, view = round(p["duration_us"] / US * FPS), project.link(p)
    drawing = []
    card, c0, t0, own0 = Card(), cpu_times(), time.perf_counter(), time.process_time()
    r = renderexport.export(view, a["out"], (W, H), FPS, 0, total - 1, {"crf": 18, "preset": "medium"}, None, a["cache"],
                            on_stage=lambda s: drawing.append(time.perf_counter()))
    t1, c1, own1 = time.perf_counter(), cpu_times(), time.process_time()
    used = card.stop()
    os.remove(a["out"])
    ms = {k: v / total for k, v in clock.ms.items()}
    wall = (t1 - drawing[-1]) * 1000 / total
    g = ms.get
    out = {"frames": total, "seconds": t1 - t0, "sound_s": clock.ms.get("sound", 0) / 1000, "frame_ms": wall, "errors": r["errors"],
           "drawing thread": {"waits for the decoded picture": g("get", 0), "sends it to the card": g("upload", 0),
                              "asks for the drawing": g("render", 0) - g("get", 0) - g("upload", 0) - g("finish", 0) - g("read", 0),
                              "waits for the card to draw": g("finish", 0), "reads the picture back": g("read", 0),
                              "waits for the writing thread": g("put", 0), "the rest": wall - g("render", 0) - g("put", 0)},
           "writing thread": {"writes to ffmpeg": writes[0] / total}, "encoder": r["encoder"],
           "cpu_percent": 100 * (c1[0] - c0[0]) / max(1, c1[1] - c0[1]), "own_process_threads_busy": (own1 - own0) / (t1 - t0), "card_percent": used}
    return out


def child_parts(a):
    mb.app()
    import moderngl
    import numpy as np
    from kiasecut import formats, gpu, gpusync, videoreader
    ff, path, out = mb.ffmpeg(), a["path"], {}
    inf, n = videoreader.info(path), 600

    def rate(label, fn, count=n):
        t = time.perf_counter()
        fn()
        out[label] = count / (time.perf_counter() - t)
        print(f"  {label:78} {out[label]:7.0f} fps  {1000 / out[label]:6.2f} ms", file=sys.stderr, flush=True)

    kept = {}
    for label, yuv, hw in (("decode, RGBA through the pipe (now)", None, None), ("decode, NV12 through the pipe", videoreader.yuv_format(inf), None),
                           ("decode, NV12, the card decodes (cuda)", videoreader.yuv_format(inf), "cuda")):
        s = videoreader.Stream(path, US, W, H, inf["fps"], hw, inf["matrix"], None, inf["codec"], yuv)
        s.read_to(0)
        pics = []

        def run():
            for i in range(1, n + 1):
                img = s.read_to(i)
                if i % 20 == 0:
                    pics.append(img)
        rate(label, run)
        s.close()
        kept[label] = pics
    rgba = [bytes(p.constBits()) for p in kept["decode, RGBA through the pipe (now)"]]
    nv12 = [bytes(p.data) for p in kept["decode, NV12 through the pipe"]]

    def feed(frames, pix, args, dest):
        cmd = [ff, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", pix, "-s", f"{W}x{H}", "-r", "30", "-i", "-", *args, *dest]

        def run():
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
            for i in range(n):
                proc.stdin.write(frames[i % len(frames)])
            proc.stdin.close()
            proc.wait()
        return run
    null, file, fmt = ["-f", "null", "-"], [a["out"]], formats.get("mp4_h264")
    tagged = ["-color_range", "tv", *formats.BT709]
    rate("ffmpeg takes RGBA in, nothing else", feed(rgba, "rgba", ["-c", "copy"], null))
    rate("ffmpeg takes RGBA in, turns it to YUV", feed(rgba, "rgba", formats.bt709(["-c:v", "wrapped_avframe", "-pix_fmt", "yuv420p"]), null))
    real = gpu.nvenc_for
    for label, card in (("NVENC", True), ("x264", False)):
        gpu.nvenc_for = (lambda size, codec="h264": False) if not card else real
        args = formats.video_args(fmt, {"crf": 18, "preset": "medium"}, (W, H), False)
        rate(f"ffmpeg takes RGBA in, to YUV, {label} (now)", feed(rgba, "rgba", args, file))
        plain = gpu.ffmpeg_video_args({"crf": 18, "preset": "medium"}, (W, H))
        if card:
            plain[plain.index("-pix_fmt") + 1] = "nv12"
        rate(f"ffmpeg takes NV12 in, {label}", feed(nv12, "nv12", [*plain, *tagged], file))
    rate("ffmpeg takes NV12 in, nothing else", feed(nv12, "nv12", ["-c", "copy"], null))
    gpu.nvenc_for = real
    enc = gpu.ffmpeg_video_args({"crf": 18, "preset": "medium"}, (W, H))
    cut = [ff, "-y", "-v", "error", "-ss", "1", "-i", path, "-an", "-r", "30", "-frames:v", str(n), *enc, *tagged, a["out"]]
    rate("ffmpeg alone: decodes and encodes, no pictures come here (NVENC)", lambda: subprocess.run(cut, check=True))
    x264 = [*cut[:cut.index("-c:v")], "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p", a["out"]]
    rate("ffmpeg alone: decodes and encodes, no pictures come here (x264)", lambda: subprocess.run(x264, check=True))
    os.remove(a["out"])

    ctx = moderngl.create_standalone_context()
    vs = "#version 330\nin vec2 p; out vec2 u; void main() { u = p; gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0); }"
    fs = "#version 330\nin vec2 u; uniform float t; out vec4 c; void main() { c = vec4(fract(u + t), t, 1.0); }"
    prog = ctx.program(vertex_shader=vs, fragment_shader=fs)
    vao = ctx.vertex_array(prog, [(ctx.buffer(np.array([0, 0, 1, 0, 0, 1, 1, 1], "f4").tobytes()), "2f", "p")])
    for label, size, comp in (("RGBA", (W, H), 4), ("NV12's size", (W, H * 3 // 2), 1)):
        fbo, buf = ctx.framebuffer([ctx.texture(size, comp)]), bytearray(size[0] * size[1] * comp)
        fbo.use()

        def blocking():
            for i in range(n):
                prog["t"].value = i / n
                vao.render(moderngl.TRIANGLE_STRIP)
                gpusync.finish(ctx)
                fbo.read_into(buf, components=comp, alignment=1)
        rate(f"read back, waiting for the card: {label}", blocking)
        pbos = [ctx.buffer(reserve=len(buf)) for _ in range(3)]

        def later():
            for i in range(n):
                prog["t"].value = i / n
                vao.render(moderngl.TRIANGLE_STRIP)
                fbo.read_into(pbos[i % 3], components=comp, alignment=1)
                if i >= 2:
                    pbos[(i + 1) % 3].read_into(buf)
        rate(f"read back by a pixel buffer, two frames later: {label}", later)
    tex, one = ctx.texture((W, H), 4), rgba[0]

    def up():
        for i in range(n):
            tex.write(one)
        gpusync.finish(ctx)
    rate("send to the card: RGBA", up)
    y, c, ny = ctx.texture((W, H), 1), ctx.texture((W // 2, H // 2), 2), memoryview(nv12[0])

    def up2():
        for i in range(n):
            y.write(ny[:W * H])
            c.write(ny[W * H:])
        gpusync.finish(ctx)
    rate("send to the card: NV12", up2)
    return out


class Whose:
    """mltbench.Memory, and which process held what at the most. A process is named by the command it was started with."""

    def __init__(self):
        from kiasecut import sysmem
        self.peak, self.at, self.stop, self.names, self.most = 0, {}, threading.Event(), {}, {}
        Real, names = subprocess.Popen, self.names

        class Popen(Real):
            def __init__(self, cmd, *x, **k):
                super().__init__(cmd, *x, **k)
                line = cmd if isinstance(cmd, str) else " ".join(map(str, cmd))
                names[self.pid] = ("MLT engine" if "kiasecut.engine" in line else "ffmpeg, encoding" if "-i - " in line else
                                   "ffmpeg, a video stream" if "-fps_mode" in line else "ffmpeg, sound or other" if "ffmpeg" in line.lower() else line[:40])
        subprocess.Popen = Popen
        self.before = sysmem.used()

        def run():
            me = os.getpid()
            while not self.stop.wait(0.2):
                kids = sysmem._win_children() if sys.platform == "win32" else sysmem._linux_children()
                rss = sysmem._win_rss if sys.platform == "win32" else sysmem._linux_rss
                held, count = {}, {}
                for pid in sysmem._tree(me, kids):
                    up = pid
                    while up not in names and up != me and (up := next((k for k, v in kids.items() if up in v), me)) != me:
                        pass                             # (a program started by one named here is part of it: the .venv's python.exe)
                    name = "the program itself" if up == me else names[up]
                    held[name] = held.get(name, 0) + rss(pid)
                    count[name] = count.get(name, 0) + (pid in names)
                for k, v in held.items():
                    self.most[k] = max(self.most.get(k, 0), v)
                if sum(held.values()) > self.peak:
                    self.peak, self.at = sum(held.values()), {k: [v, count[k]] for k, v in held.items()}
        threading.Thread(target=run, daemon=True).start()


def child_memory(a):
    made = []
    mb.Memory = lambda: made.append(Whose()) or made[0]
    got = mb.child_export(a)
    os.path.exists(a["out"]) and os.remove(a["out"])
    return {"took": got["took"], "error": got["error"], "peak": got["peak"], "before": made[0].before, "at_peak": made[0].at, "most_each": made[0].most}


CHILDREN = {"frames": child_frames, "parts": child_parts, "memory": child_memory}


def child(kind, off, work, **args):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    env.pop("KIASECUT_NO_MLT", None)
    if off:
        env["KIASECUT_NO_MLT"] = "1"
    with tempfile.TemporaryDirectory(dir=work, ignore_cleanup_errors=True) as cache:
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "--child", kind, json.dumps(dict(args, cache=cache, out=os.path.join(work, "split.mp4")))],
                           env=env, cwd=mb.ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", timeout=1800)
    line = next((x for x in reversed(r.stdout.splitlines()) if x.startswith("{")), None)
    return json.loads(line) if line else {"error": f"exit {r.returncode}: {r.stderr[-2500:]}"}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--video", required=True)
    ap.add_argument("--work", default=tempfile.gettempdir())
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--only", nargs="*", default=list(CHILDREN), choices=list(CHILDREN))
    ap.add_argument("--json")
    a = ap.parse_args()
    path, res = os.path.abspath(a.video).replace("\\", "/"), {}

    def keep(name, got):
        res[name] = got
        print(f"--- {name}\n{json.dumps(got, ensure_ascii=False, indent=1)}", flush=True)
        if a.json:
            with open(a.json, "w", encoding="utf-8") as fh:
                json.dump(res, fh, ensure_ascii=False, indent=1)
    if "parts" in a.only:
        keep("parts", child("parts", True, a.work, path=path))
    if "frames" in a.only:
        for nvenc in (True, False):
            for effects in (False, True):
                keep(f"frames, {'effects' if effects else 'cuts only'}, {'NVENC' if nvenc else 'x264'}",
                     child("frames", True, a.work, path=path, seconds=a.seconds, effects=effects, nvenc=nvenc))
    if "memory" in a.only:
        for off in (False, True):
            keep(f"memory, {'own' if off else 'MLT'}", child("memory", off, a.work, path=path, seconds=a.seconds, piece=5, nvenc=True,
                                                                opts={"crf": 18, "preset": "medium"}))


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--child":
        from kiasecut import winjob
        winjob.kill_children_on_exit()
        result = CHILDREN[sys.argv[2]](json.loads(sys.argv[3]))
        print("\n" + json.dumps(result, ensure_ascii=False), flush=True)
        atexit._run_exitfuncs()                          # (tests/__init__.py's folders go)
        os._exit(0)
    main()
