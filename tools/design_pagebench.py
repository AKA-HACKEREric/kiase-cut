"""What moving round a page of artboards costs on KiaseDesign's canvas (offscreen): a page of N artboards (1280 x 840, 40
layers each: shapes and a few texts, in rows of four) in a 1600 x 1000 window, fitted (all of them in view) and at 100 %
(a few in view). For each: a pan of 30 steps (360 px) and a zoom of 10 wheel notches (6 in, 4 out) - the time of a step (its event and
its paint), the paints, the worst stall of the event loop (a 1 ms timer's longest gap) - and what is drawn once the view
rests (how many pictures, how long).

    python tools/design_pagebench.py [N ...]        (default: 1 12)

Run it under a memory cap:  systemd-run --user --scope -p MemoryMax=5500M python tools/design_pagebench.py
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
from kiasecut import edit, render
from kiasecut.ui import inertia, preview as pvmod
from kiasedesign import document, shots
from kiasedesign.window import DesignWindow

LAYERS = 40
stats = {"render": [], "paint": []}
real_render = render.Renderer.render
real_paint = pvmod.Preview.paintEvent


def timed_render(self, *a, **k):
    t = time.perf_counter()
    out = real_render(self, *a, **k)
    stats["render"].append(time.perf_counter() - t)
    return out


def timed_paint(self, e):
    t = time.perf_counter()
    real_paint(self, e)
    stats["paint"].append(time.perf_counter() - t)


render.Renderer.render = timed_render
pvmod.Preview.paintEvent = timed_paint
COLOURS = ("#3d7bd9", "#e8a33d", "#2f9e6a", "#d94b4b", "#8a4fd1", "#ffd34d")


def page(n):
    """(root, the first artboard) of a document with n artboards of LAYERS layers each."""
    root, first = document.new()
    pg = document.pages(root)[0]
    edit.ROOTS.append(root)
    try:
        for i in range(n):
            at = ((i % 4) * 1380, (i // 4) * 940)
            kid = first if i == 0 else document.add_artboard(root, pg, document.ARTBOARD, None, at)
            lvl = root["compounds"][kid]
            document._shape(root, lvl, "shape.rect", "#f4f1ea", "#000000", "Background", 0, 0, *document.ARTBOARD)
            for j in range(LAYERS - 5):
                key = ("shape.rect", "shape.circle", "shape.star", "shape.roundrect")[j % 4]
                document._shape(root, lvl, key, COLOURS[j % 6], "#000000", f"Shape {j}", -0.85 + 0.25 * (j % 7), 0.7 - 0.3 * (j // 7),
                                120 + 10 * (j % 3), 90)
            for j in range(4):
                t = edit.add_text(lvl, 0, f"Artboard {i + 1} text {j}", style={"size": 5.0, "color": [0.1, 0.1, 0.12]})
                edit.set_param(lvl, t["id"], "transform", "y", -0.5 - 0.12 * j)
            edit.flatten_static(lvl, root["fps"])
    finally:
        edit.ROOTS.pop()
    return root, first


def spin(seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        QApplication.processEvents()


def rest(w):
    """The view rests: what is drawn then. (pictures drawn, their time in ms)"""
    for k in stats:
        stats[k].clear()
    spin(0.7)
    return len(stats["render"]), 1000 * sum(stats["render"])


def burst(w, name, step, n):
    pv = w.preview
    for k in stats:
        stats[k].clear()
    ticks = []
    tick = QTimer()
    tick.setInterval(1)
    tick.timeout.connect(lambda: ticks.append(time.perf_counter()))
    tick.start()
    spin(0.05)
    per = []
    for i in range(n):
        t0 = time.perf_counter()
        step(i)
        QApplication.processEvents()                  # (what the step sets off at once: its paint)
        per.append(time.perf_counter() - t0)
        spin(0.016)
    tick.stop()
    gaps = [b - a for a, b in zip(ticks, ticks[1:])] or [0]
    paints, during = list(stats["paint"]), len(stats["render"])
    drawn, ms = rest(w)
    print(f"  {name:<5} step avg {1000 * sum(per) / n:5.1f} max {1000 * max(per):5.1f} ms | paint avg {1000 * sum(paints) / max(1, len(paints)):5.2f} "
          f"max {1000 * max(paints or [0]):5.1f} ms ({len(paints)}) | worst stall {1000 * max(gaps):4.0f} ms | drawn while moving {during}, "
          f"once it rests {drawn} ({ms:.0f} ms)", flush=True)


def run(n):
    w = DesignWindow(*page(n))
    w.resize(1600, 1000)
    w.show()
    shots.settle(20)
    w.fit_all()
    spin(1.0)
    pv = w.preview
    inertia.state["separate"] = False
    inertia.state["all"] = 0                          # (平滑縮放 off: a notch is a step)

    def pan(i):
        pv.pan += QPointF(12, 7)
        pv.view_changed()

    def wheel(i):
        pos = QPointF(pv.width() / 2, pv.height() / 2)
        e = QWheelEvent(pos, pv.mapToGlobal(pos), QPoint(), QPoint(0, 120 if i < 6 else -120), Qt.NoButton, Qt.ControlModifier,
                        Qt.NoScrollPhase, False)
        QApplication.sendEvent(pv, e)
    shown = len(getattr(w.session, "boards", lambda: [0])())
    for label, view in (("fitted", w.fit_all), ("100 %", lambda: w.zoom_percent(100))):
        view()
        spin(1.0)
        print(f"{n} artboard(s) x {LAYERS} layers ({shown} shown), {label} ({pv.zoom_percent():.0f} %):", flush=True)
        burst(w, "pan", pan, 30)
        burst(w, "zoom", wheel, 10)
    w.shutdown()
    w.close()
    shots.settle()


for count in [int(a) for a in sys.argv[1:]] or [1, 12]:
    run(count)
sys.stdout.flush()
os._exit(0)
