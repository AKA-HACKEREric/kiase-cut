"""What a turn of the mouse wheel costs on KiaseDesign's canvas (offscreen): 範例設計 at 278 % in a 1600 x 1000 window, 10
notches 40 ms apart (5 in, 5 out), Ctrl + wheel and the plain wheel, 平滑縮放 off and on. For each: the time of a notch
(its event and what it sets off at once: 0 ms timers, its paint), the renders while the wheel turns and after it rests,
the paints, and the worst stall of the event loop (a 1 ms timer's longest gap).

    python tools/design_zoombench.py              the four bursts
    python tools/design_zoombench.py --profile    and a cProfile of one
"""
import os
import sys
import time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tests  # noqa: E402,F401  (a home of its own: never the user's settings, Library or caches; before anything of Qt: make_app opens them)
from kiasedesign.app import make_app
APP = make_app([])
from PySide6.QtCore import QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication
from kiasecut import render
from kiasecut.ui import inertia, preview as pvmod
from kiasedesign import shots
from kiasedesign.window import DesignWindow

from kiasecut.ui import zoomglide
stats = {"render": [], "paint": [], "step": [], "render_at": [], "glide_end": []}
orig_render = render.Renderer.render
def timed_render(self, *a, **k):
    t = time.perf_counter(); r = orig_render(self, *a, **k); stats["render"].append(time.perf_counter() - t)
    stats["render_at"].append(t); return r
orig_step = zoomglide.ZoomGlide.step
def timed_step(self):
    t = time.perf_counter(); orig_step(self); stats["step"].append(time.perf_counter() - t)
    if not self.timer.isActive():
        stats["glide_end"].append(time.perf_counter())
zoomglide.ZoomGlide.step = timed_step
render.Renderer.render = timed_render
orig_paint = pvmod.Preview.paintEvent
def timed_paint(self, e):
    t = time.perf_counter(); orig_paint(self, e); stats["paint"].append(time.perf_counter() - t)
pvmod.Preview.paintEvent = timed_paint

from kiasedesign import document
w = DesignWindow(*document.demo()); w.resize(1600, 1000); w.show(); shots.settle(20); w.fit_all(); shots.settle(10)
pv = w.preview
pv.set_zoom_percent(278); shots.settle(10)
t_end = time.perf_counter() + 0.5
while time.perf_counter() < t_end: QApplication.processEvents()

def wheel(ctrl, up=True):
    pos = QPointF(pv.width() / 2, pv.height() / 2)
    e = QWheelEvent(pos, pv.mapToGlobal(pos), QPoint(), QPoint(0, 120 if up else -120), Qt.NoButton,
                    Qt.ControlModifier if ctrl else Qt.NoModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(pv, e)

def burst(ctrl, glide_percent, gap_ms=40, n=10):
    inertia.state["separate"] = False; inertia.state["all"] = glide_percent
    for k in stats: stats[k].clear()
    ticks = []
    tick = QTimer(); tick.setInterval(1); tick.timeout.connect(lambda: ticks.append(time.perf_counter())); tick.start()
    per = []
    t1 = time.perf_counter() + 0.05
    while time.perf_counter() < t1: QApplication.processEvents()
    for i in range(n):
        t0 = time.perf_counter()
        wheel(ctrl, up=i < n // 2)                    # (in, then out again: round 278 %)
        QApplication.processEvents()                  # (what the notch sets off at once: 0 ms timers, its paint)
        per.append(time.perf_counter() - t0)
        t1 = time.perf_counter() + gap_ms / 1000
        while time.perf_counter() < t1: QApplication.processEvents()
    glide = getattr(pv, "_zoom_glide", None)
    while glide is not None and glide.timer.isActive():      # (the glide spent to its end)
        QApplication.processEvents()
    t1 = time.perf_counter() + 0.6
    while time.perf_counter() < t1: QApplication.processEvents()
    tick.stop()
    gaps = [b - a for a, b in zip(ticks, ticks[1:])]
    r = stats["render"]
    print(f"{'ctrl' if ctrl else 'plain'} wheel glide={glide_percent}%: per notch (event+paint) avg {1000*sum(per)/n:.1f} max {1000*max(per):.1f} ms; "
          f"renders {len(r)} ({1000*sum(r):.0f} ms total, max {1000*max(r or [0]):.0f}); paints {len(stats['paint'])} max {1000*max(stats['paint'] or [0]):.1f} ms; "
          f"worst UI stall {1000*max(gaps or [0]):.0f} ms; zoom now {pv.zoom_percent():.0f}%", flush=True)
    if stats["step"]:                                 # (平滑縮放: each frame of the glide is a step and a paint)
        st, pa = stats["step"], stats["paint"]
        end = max(stats["glide_end"] or [0])
        during = sum(1 for t in stats["render_at"] if t < end)
        print(f"    glide frames {len(st)}: step avg {1000*sum(st)/len(st):.2f} max {1000*max(st):.1f} ms, paint avg {1000*sum(pa)/len(pa):.2f} "
              f"max {1000*max(pa):.1f} ms; renders while gliding {during}, after it ended {len(stats['render_at']) - during}", flush=True)
    pv.set_zoom_percent(278); shots.settle(10)
    t1 = time.perf_counter() + 0.5
    while time.perf_counter() < t1: QApplication.processEvents()

import cProfile, pstats
for ctrl in (True, False):
    for glide in (0, 100, 400):
        burst(ctrl, glide)
if "--profile" in sys.argv:
    pr = cProfile.Profile(); pr.enable(); burst(True, 0); pr.disable()
    pstats.Stats(pr).sort_stats("cumtime").print_stats(40)
sys.stdout.flush(); os._exit(0)
