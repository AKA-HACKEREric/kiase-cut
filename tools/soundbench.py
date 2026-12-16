"""The 聲音 page while playing (offscreen, a sound output that drains in real time): how late the event loop runs (a 4 ms
timer's gaps: "stall") while nothing is touched and while a node, a node's value, a selection box, a fader and the chain's
EQ are dragged at 60 moves a second, and how long sound takes to work out.

    python tools/soundbench.py TREE                  the table (TREE: a checkout, e.g. . or an old one to compare)
    python tools/soundbench.py TREE --scenario "node drag" --sample     where the main thread's time goes (stack samples)
    python tools/soundbench.py TREE --engine [--save out.npy] [--profile x]   10 s of the mix worked out on this thread
    python tools/soundbench.py TREE --events         time in the node graph's viewport events, by type
    python tools/soundbench.py TREE --count          paints of the sound pictures

Run it under the memory cap (systemd-run --user --scope -p MemoryMax=3500M). Its files go to tools/soundbench-home (removed after).
"""
import os
import sys
import tempfile
import time
import wave
import statistics

TREE = os.path.abspath(sys.argv[1])
sys.path.insert(0, TREE)
sys.path.insert(0, os.path.join(TREE, "tests"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from unittest import mock  # noqa

import numpy as np  # noqa
from PySide6.QtCore import QEventLoop, QSettings, QTimer, QPointF, QPoint, Qt, QEvent  # noqa
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tempfile.mkdtemp())
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp())
from PySide6.QtGui import QMouseEvent  # noqa
from PySide6.QtWidgets import QApplication  # noqa

from kiasecut import gpu, project, soundedit  # noqa
from kiasecut.ui import player  # noqa
from kiasecut.ui.main_window import MainWindow  # noqa
from test_player_clock import Draining  # noqa
from test_player_output import Device  # noqa

APP = QApplication.instance() or QApplication([])
if os.environ.get("SWI"):
    sys.setswitchinterval(float(os.environ["SWI"]))
import shutil
HOME = os.path.join(os.path.dirname(os.path.abspath(__file__)), "soundbench-home")
shutil.rmtree(HOME, ignore_errors=True)
os.makedirs(HOME)
MainWindow.app_root = lambda self: HOME
MainWindow.default_library_root = lambda self: os.path.join(HOME, "Library")
S = 1_000_000
PROF = sys.argv[sys.argv.index("--profile") + 1] if "--profile" in sys.argv else None
ONLY = sys.argv[sys.argv.index("--scenario") + 1] if "--scenario" in sys.argv else None


def run_for(seconds):
    loop = QEventLoop()
    QTimer.singleShot(round(seconds * 1000), loop.quit)
    loop.exec()


devices = mock.Mock()
devices.defaultAudioOutput = lambda: Device("speakers")
for patch in (mock.patch.object(player, "QAudioSink", Draining),
              mock.patch.object(player, "QMediaDevices", devices), mock.patch.object(gpu, "enabled", False)):
    patch.start()

tracks = []
for k in range(4):
    path = os.path.join(HOME, f"a{k}.wav")
    t = np.arange(48000 * 40) / 48000
    x = (0.3 * 32767 * np.sin(2 * np.pi * (220 + 50 * k) * t) * np.abs(np.sin(2 * np.pi * 1.3 * t))).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(np.repeat(x[:, None], 2, 1).tobytes())
    tracks.append({"id": f"t{k}", "kind": "audio", "name": f"A{k}", "clips": [
        {"id": f"c{k}", "type": "audio", "name": "a", "start_us": 0, "duration_us": 40 * S, "source_start_us": 0,
         "media": {"path": path, "duration_us": 40 * S}}]})
p = project.new(1280, 720, 30.0)
p["duration_us"] = 40 * S
p["tracks"][:] = tracks
import collections
CNT = collections.Counter()
if "--count" in sys.argv:
    from kiasecut.ui import sound_visuals as sv, sounddialog as sd, timeline as tlm
    def wrap(cls, name):
        real = getattr(cls, name)
        def f(self, *a, **k):
            CNT[cls.__name__ + "." + name] += 1
            return real(self, *a, **k)
        setattr(cls, name, f)
    for cls in (sv.Spectrum, sv.Response, sv.Dynamics, sd.BoxSpectrum):
        wrap(cls, "paintEvent")
    wrap(sv.Analysis, "path")
    wrap(sv.Analysis, "feed")
    wrap(tlm.Timeline, "paintEvent")
EVT = collections.defaultdict(list) if "--events" in sys.argv else None
if EVT is not None:
    from kiasecut.ui import sound_node_editor as sne
    real_ve = sne.GraphView.viewportEvent
    def ve(self, e):
        t = time.perf_counter()
        k = int(e.type())
        r = real_ve(self, e)
        EVT[k].append((time.perf_counter() - t) * 1000)
        return r
    sne.GraphView.viewportEvent = ve
win = MainWindow()
win.relink = lambda pr: True
win.resize(1600, 1000)
win.show()
win.set_project(project.link(p))
win.set_audio_page(True)
run_for(1.0)
page = win.audio_page
for k in range(1, 4):
    page.select(("track", f"t{k}"))
    page.add_effect("eq", ("track", f"t{k}"))
    page.add_effect("compressor", ("track", f"t{k}"))
page.select(("track", "t0"))
page.add_effect("graph", ("track", "t0"))
run_for(0.5)
ed = page.nodes
eid = ed.eid
assert eid, "no graph opened"
a = ed.edit("x", soundedit.add_node, "eq", 200.0, 0.0, None, None, ["in", 0, "out", 0])
b = ed.edit("x", soundedit.add_node, "compressor", 500.0, 0.0, None, None, [a, 0, "out", 0])
c = ed.edit("x", soundedit.add_node, "analyzer", 800.0, 0.0, None, None, [b, 0, "out", 0])
d = ed.edit("x", soundedit.add_node, "gain", 1100.0, 0.0, None, None, [c, 0, "out", 0])
lv = ed.edit("x", soundedit.add_node, "level", 200.0, 400.0)
run_for(0.3)
ed.view.show_all()
run_for(1.5)

res = {}
busy = []
if "--engine" in sys.argv:
    from kiasecut import soundgraph, audiomix
    mixer = win.player.worker.mixer
    view = win.snapshot()
    eng = soundgraph.Engine(audiomix.Source_of)
    eng.set_view(view)
    for s_ in eng.sources():
        k = s_.dkey()
        if k in mixer.decoded:
            s_.pcm, s_.offset = mixer.decoded[k]
    print("sources ready", sum(s_.pcm is not None for s_ in eng.sources()), len(eng.sources()))
    eng.watched = frozenset(ed.drawn())
    import cProfile, pstats
    def go():
        t = time.perf_counter()
        for f in range(300):          # 10 s at 30 fps
            eng.render(f * 1600, (f + 1) * 1600)
        return time.perf_counter() - t
    if "--save" in sys.argv:
        eng.set_view(win.snapshot())
        for s_ in eng.sources():
            s_.pcm, s_.offset = mixer.decoded[s_.dkey()]
        outs = [eng.render(f * 1600, (f + 1) * 1600) for f in range(300)]
        np.save(sys.argv[sys.argv.index("--save") + 1], np.concatenate(outs))
    print(f"engine: 10 s of sound in {go():.3f} s")
    print(f"engine: 10 s of sound in {go():.3f} s")
    t = time.perf_counter()
    for _ in range(50):
        eng.set_view(win.snapshot())
    print(f"set_view+snapshot: {(time.perf_counter() - t) / 50 * 1000:.1f} ms")
    t = time.perf_counter()
    for _ in range(50):
        win.snapshot()
    print(f"snapshot: {(time.perf_counter() - t) / 50 * 1000:.1f} ms")
    if PROF:
        pr = cProfile.Profile()
        pr.enable()
        go()
        pr.disable()
        pstats.Stats(pr).sort_stats("tottime").print_stats(25)
    shutil.rmtree(HOME, ignore_errors=True)
    os._exit(0)
if "--paint" in sys.argv:
    vp = ed.view.viewport()
    print("viewport", vp.size(), "zoom", ed.view.zoom(), "items", len(ed.view.scene_.items()))
    def tm(label, n=20):
        t = time.perf_counter()
        for _ in range(n):
            vp.repaint()
        print(f"{label}: {(time.perf_counter() - t) / n * 1000:.1f} ms")
    tm("full repaint")
    for it in ed.view.nodes.values():
        if getattr(it, "proxy", None) is not None:
            it.proxy.hide()
    tm("no proxies")
    for it in ed.view.nodes.values():
        if getattr(it, "proxy", None) is not None:
            it.proxy.show()
    for it in ed.view.nodes.values():
        it.hide()
    tm("no nodes")
    for it in ed.view.nodes.values():
        it.show()
    for w in (page.spectrum, page.chain):
        t = time.perf_counter()
        for _ in range(20):
            w.repaint()
        print(type(w).__name__, f"{(time.perf_counter() - t) / 20 * 1000:.1f} ms")
    t = time.perf_counter()
    for _ in range(10):
        win.repaint()
    print("whole window", f"{(time.perf_counter() - t) / 10 * 1000:.1f} ms")
    shutil.rmtree(HOME, ignore_errors=True)
    os._exit(0)


def view_pt(item_scene):
    return ed.view.mapFromScene(item_scene)


def send_move(widget, pt, buttons=Qt.LeftButton):
    ev = QMouseEvent(QEvent.MouseMove, QPointF(pt), widget.mapToGlobal(QPointF(pt)), Qt.NoButton, buttons, Qt.NoModifier)
    APP.sendEvent(widget, ev)


def send(widget, kind, pt, button=Qt.LeftButton):
    ev = QMouseEvent(kind, QPointF(pt), widget.mapToGlobal(QPointF(pt)), button,
                     button if kind == QEvent.MouseButtonPress else Qt.NoButton, Qt.NoModifier)
    APP.sendEvent(widget, ev)


class Stalls:
    """Records how late a 4 ms timer fires: the event loop's stalls."""
    def __init__(self):
        self.gaps, self.last = [], None
        self.timer = QTimer()
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.setInterval(4)
        self.timer.timeout.connect(self.tick)

    def tick(self):
        now = time.perf_counter()
        if self.last is not None:
            self.gaps.append((now - self.last) * 1000)
        self.last = now

    def start(self):
        self.gaps, self.last = [], None
        self.timer.start()

    def stop(self):
        self.timer.stop()
        return self.gaps


def drive(name, widget, press_at, step, n=120, hz=60):
    """Press at press_at, move by step a frame for n frames at hz, release. Records time in each move handler."""
    if ONLY and ONLY != name:
        return
    took = []
    stalls = Stalls()
    stalls.start()
    send(widget, QEvent.MouseButtonPress, press_at)
    i = [0]
    loop = QEventLoop()
    t0 = time.perf_counter()

    def frame():
        i[0] += 1
        k = i[0] if i[0] <= n // 2 else n - i[0]
        pt = QPoint(press_at.x() + round(step.x() * k), press_at.y() + round(step.y() * k))
        t = time.perf_counter()
        send_move(widget, pt)
        took.append((time.perf_counter() - t) * 1000)
        if i[0] >= n:
            timer.stop()
            loop.quit()
    timer = QTimer()
    timer.setTimerType(Qt.PreciseTimer)
    timer.timeout.connect(frame)
    timer.start(round(1000 / hz))
    loop.exec()
    wall = time.perf_counter() - t0
    send(widget, QEvent.MouseButtonRelease, press_at)
    run_for(0.3)
    gaps = stalls.stop()
    gaps.sort()
    res[name] = dict(move_med=statistics.median(took), move_p95=sorted(took)[int(len(took) * .95)], move_max=max(took),
                     stall_p95=gaps[int(len(gaps) * .95)], stall_max=gaps[-1], wall=wall, frames=len(took))


def idle(name, secs=2.0):
    if ONLY and ONLY != name:
        return
    stalls = Stalls()
    stalls.start()
    t = time.process_time()
    run_for(secs)
    cpu = time.process_time() - t
    gaps = sorted(stalls.stop())
    res[name] = dict(stall_p95=gaps[int(len(gaps) * .95)], stall_max=gaps[-1], cpu_pct=cpu / secs * 100)


import collections
import threading
SAMPLE = "--sample" in sys.argv
SAMPLES = []
if SAMPLE:
    import threading
    main = threading.main_thread().ident

    def sampler():
        while True:
            f = sys._current_frames().get(main)
            st = []
            while f is not None:
                st.append(f"{f.f_code.co_filename.split('/kiasecut/')[-1]}:{f.f_code.co_name}")
                f = f.f_back
            SAMPLES.append(st)
            time.sleep(0.002)
prof = None
if PROF:
    import cProfile
    prof = cProfile.Profile()

win.toggle_play()
run_for(1.5)
assert win.playing
if prof:
    prof.enable()
if SAMPLE:
    threading.Thread(target=sampler, daemon=True).start()
idle("playing, idle")
vp = ed.view.viewport()
# a node's title bar
item = ed.view.nodes[b]
drive("node drag", vp, view_pt(item.pos() + QPointF(30, 8)), QPointF(3, 1))
# a value row of the gain node
item = ed.view.nodes[d]
row = item.rows[0]
drive("node value drag", vp, view_pt(item.pos() + row.rect.center()), QPointF(2, 0))
# graph pan (empty space, middle button)
drive("box select", vp, QPoint(vp.width() - 20, vp.height() - 20), QPointF(-4, -3))
# the fader of track t1
strip = page.strips[("track", "t1")]
f = strip.fader
from PySide6.QtWidgets import QStyle, QStyleOptionSlider  # noqa
opt = QStyleOptionSlider()
f.initStyleOption(opt)
handle = f.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, f)
drive("fader drag", f, handle.center(), QPointF(0, -1))
page.close_graph()
page.select(("track", "t1"))
run_for(0.5)
idle("chain, idle")
from kiasecut.ui.sound_visuals import Response  # noqa
resp = [w for w in page.chain.findChildren(Response) if w.isVisible()]
if resp:
    r = resp[0]
    i = next(i for i in range(1, 9) if r.values.get(f"o{i}", 0) > 0.5)
    at = r.dot(i).toPoint()
    drive("chain EQ drag", r, at, QPointF(2, -0.5))
drive("chain fader drag", f, handle.center(), QPointF(0, -1))
if prof:
    prof.disable()
    prof.dump_stats(PROF)
for k, v in CNT.most_common():
    print("count", k, v)
if EVT is not None:
    for k, v in sorted(EVT.items(), key=lambda kv: -sum(kv[1])):
        print(f"event {k}: n={len(v)} total={sum(v):.0f} ms  med={statistics.median(v):.1f} max={max(v):.1f}")
if SAMPLE:
    got = list(SAMPLES)
    inc = collections.Counter()
    for st in got:
        for name in set(st):
            inc[name] += 1
    print("samples", len(got))
    for name, n in inc.most_common(60):
        print(f"{n / len(got) * 100:5.1f}%  {name}")
win.toggle_play()
run_for(0.3)
for k, v in res.items():
    print(f"{k:18s} " + "  ".join(f"{a}={b:.1f}" for a, b in v.items()), flush=True)
win.dirty = False
shutil.rmtree(HOME, ignore_errors=True)
os._exit(0)
