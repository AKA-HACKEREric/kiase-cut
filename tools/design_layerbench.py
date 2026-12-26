"""What working on one artboard of many layers costs on KiaseDesign's canvas (offscreen): an artboard of 1280 x 840 with N
layers (shapes in a grid, one in fifty with a blur, one in forty a text) in a 1600 x 1000 window. Measured, each from the
action to the canvas at rest again (event loop idle, nothing left to draw):

    open      the window made and shown, every layer drawn (and when the first picture of it was on the screen)
    pick      a layer picked (nothing drawn changes); pick 2: another one of the same kind then (the panels only filled in)
    colour    one layer's fill changed (one undo step)
    nudge     one layer moved by a key's worth (one undo step)
    drag      a layer dragged with the mouse, 20 steps: the time of a step, and of letting go (small on the screen: by a
              scale handle); move: the same 4x zoomed in (by its middle)
    pan       30 steps;  zoom: 10 wheel notches;  each with what is drawn once the view rests
    memory    the process's peak

    python tools/design_layerbench.py [N ...]        (default: 500 2000 5000)

Run it under a memory cap:  systemd-run --user --scope -p MemoryMax=3500M -p MemorySwapMax=0 python tools/design_layerbench.py
"""
import os
import sys
import time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tests  # noqa: E402,F401  (a home of its own: never the user's settings, Library or caches; before anything of Qt: make_app opens them)
from kiasedesign.app import make_app
APP = make_app([])
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from kiasecut import edit, render
from kiasecut.ui import inertia, preview as pvmod
from kiasedesign import document, shots
from kiasedesign.window import DesignWindow



def peak_mb():
    """The most memory this process has had, in MB."""
    if os.name == "nt":
        from ctypes import wintypes
        import ctypes
        got = (ctypes.c_size_t * 9)()                # (PROCESS_MEMORY_COUNTERS: two DWORDs, the peak, the size now, ...)
        get = ctypes.WinDLL("kernel32").K32GetProcessMemoryInfo
        get.argtypes = (wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD)
        return got[1] / 2 ** 20 if get(wintypes.HANDLE(-1), got, ctypes.sizeof(got)) else 0.0
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


stats = {"render": [], "paint": []}
PAINTED = []                # when each paint of the canvas ended (never cleared)
SHOWN = []                  # ... those with a picture of the document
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
    PAINTED.append(time.perf_counter())
    if self.img is not None:
        SHOWN.append(PAINTED[-1])


render.Renderer.render = timed_render
pvmod.Preview.paintEvent = timed_paint
COLOURS = ("#3d7bd9", "#e8a33d", "#2f9e6a", "#d94b4b", "#8a4fd1", "#ffd34d")
KEYS = ("shape.rect", "shape.circle", "shape.star", "shape.roundrect")


def artboard(n):
    """(root, the artboard, [layer ids, bottom first]) of a document whose one artboard holds n layers."""
    root, kid = document.new()
    lvl = root["compounds"][kid]
    cols = max(1, round((n * 1280 / 840) ** 0.5))
    rows = -(-n // cols)
    w, h = 0.8 * 1280 / cols, 0.8 * 840 / rows
    ids = []
    edit.ROOTS.append(root)
    try:
        document._shape(root, lvl, "shape.rect", "#f4f1ea", "#000000", "Background", 0, 0, *document.ARTBOARD)
        for j in range(n - 1):
            x, y = -1 + (2 * (j % cols) + 1) / cols, 1 - (2 * (j // cols) + 1) / rows
            if j % 40 == 39:
                c = edit.add_text(lvl, 0, f"T{j}", style={"size": max(1.0, 60.0 / rows), "color": [0.1, 0.1, 0.12]})
                edit.set_param(lvl, c["id"], "transform", "x", x)
                edit.set_param(lvl, c["id"], "transform", "y", y)
            else:
                c = document._shape(root, lvl, KEYS[j % 4], COLOURS[j % 6], "#000000", f"Shape {j}", x, y, w, h)
                if j % 50 == 7:
                    edit.add_effect(lvl, c["id"], "blur")
            ids.append(c["id"])
        edit.flatten_static(lvl, root["fps"])
    finally:
        edit.ROOTS.pop()
    return root, kid, ids


def spin(seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        QApplication.processEvents()


def rest(quiet=0.25, limit=30.0):
    """Run the event loop until nothing has been drawn or painted for `quiet` seconds. (seconds until the last one, pictures drawn)"""
    for k in stats:
        stats[k].clear()
    t0 = last = time.perf_counter()
    seen = 0
    while True:
        QApplication.processEvents()
        now = time.perf_counter()
        n = len(stats["render"]) + len(stats["paint"])
        if n != seen:
            seen, last = n, now
        if now - last > quiet or now - t0 > limit:
            return last - t0, len(stats["render"])


def timed(label, act):
    """The action, then the event loop until all is at rest: the whole time, the action's own and when the canvas was first
    painted after it began (what is seen; the rest may be the panels' buttons fading - motion.py - or layers still drawn)."""
    rest()
    for k in stats:
        stats[k].clear()
    n0 = len(PAINTED)
    t0 = time.perf_counter()
    act()
    took_act = time.perf_counter() - t0
    took, drawn = rest()
    shown = f"on screen after {1000 * (PAINTED[n0] - t0):4.0f} ms" if len(PAINTED) > n0 else "nothing painted"
    print(f"  {label:<7} {1000 * (took_act + took):7.0f} ms  (the action itself {1000 * took_act:6.0f} ms, {shown}; {drawn} picture(s) "
          f"drawn, {1000 * sum(stats['render']):.0f} ms)", flush=True)


def steps(label, step, n):
    rest()
    for k in stats:
        stats[k].clear()
    per = []
    for i in range(n):
        t0 = time.perf_counter()
        step(i)
        QApplication.processEvents()
        per.append(time.perf_counter() - t0)
        spin(0.016)
    during = len(stats["render"])
    if os.environ.get("LAYERBENCH_STEPS"):
        print("   ", [round(1000 * x, 1) for x in per])
    took, drawn = rest()
    print(f"  {label:<7} step avg {1000 * sum(per) / n:6.1f}  max {1000 * max(per):6.1f} ms  ({during} picture(s) drawn while moving; "
          f"at rest after {1000 * took:.0f} ms, {drawn} more)", flush=True)


def run(n):
    t0 = time.perf_counter()
    root, kid, ids = artboard(n)
    built = time.perf_counter() - t0
    t0 = time.perf_counter()
    n0 = len(SHOWN)
    w = DesignWindow(root, kid)
    w.resize(1600, 1000)
    w.show()
    shots.settle(5)
    w.fit_all()
    took, _drawn = rest()
    print(f"{n} layers (document made in {built:.1f} s):", flush=True)
    first = f"first picture on screen after {1000 * (SHOWN[n0] - t0):.0f} ms" if len(SHOWN) > n0 else "no picture"
    print(f"  open    {1000 * (time.perf_counter() - t0 - 0.25):7.0f} ms  ({first})", flush=True)
    pv, s = w.preview, w.session
    inertia.state["separate"] = False
    inertia.state["all"] = 0
    mid = ids[len(ids) // 2]
    if (edit.find(s.level(), mid)[1].get("type")) == "text":
        mid = ids[len(ids) // 2 + 1]
    timed("pick", lambda: s.select({mid}, mid))
    near = next(i for i in ids[ids.index(mid) + 1:] if edit.find(s.level(), i)[1].get("type") == "image")
    timed("pick 2", lambda: s.select({near}, near))
    timed("pick", lambda: s.select({mid}, mid))
    timed("colour", lambda: s.apply("顏色", lambda lvl: edit.set_param(lvl, mid, "asset", "color", "#ff00aa")))
    timed("nudge", lambda: s.apply("移動", lambda lvl: edit.set_param(lvl, mid, "transform", "x",
                                                                    edit.find(lvl, mid)[1]["transform"]["x"] + 0.01)))
    c = edit.find(s.level(), mid)[1]
    r = pv._rect()
    at = QPoint(round(r.x() + r.width() * (c["transform"]["x"] + 1) / 2), round(r.y() + r.height() * (1 - c["transform"]["y"]) / 2))
    QTest.mousePress(pv, Qt.LeftButton, Qt.NoModifier, at)
    QApplication.processEvents()
    steps("drag", lambda i: QTest.mouseMove(pv, at + QPoint(3 * (i + 1), 2 * (i + 1))), 20)
    timed("let go", lambda: QTest.mouseRelease(pv, Qt.LeftButton, Qt.NoModifier, at + QPoint(60, 40)))

    def pan(i):
        pv.pan += QPointF(12, 7)
        pv.view_changed()

    def wheel(i):
        pos = QPointF(pv.width() / 2, pv.height() / 2)
        e = QWheelEvent(pos, pv.mapToGlobal(pos), QPoint(), QPoint(0, 120 if i < 6 else -120), Qt.NoButton, Qt.ControlModifier,
                        Qt.NoScrollPhase, False)
        QApplication.sendEvent(pv, e)
    steps("pan", pan, 30)
    steps("zoom", wheel, 10)
    c = edit.find(s.level(), near)[1]                    # (one not changed yet, big enough on the screen to be moved: 4x in)
    r = pv._rect()
    at = QPoint(round(r.x() + r.width() * (c["transform"]["x"] + 1) / 2), round(r.y() + r.height() * (1 - c["transform"]["y"]) / 2))
    pv.zoom_to(pv.zoom * 4, QPointF(at))
    rest()
    r = pv._rect()
    at = QPoint(round(r.x() + r.width() * (c["transform"]["x"] + 1) / 2), round(r.y() + r.height() * (1 - c["transform"]["y"]) / 2))
    QTest.mousePress(pv, Qt.LeftButton, Qt.NoModifier, at)
    QApplication.processEvents()
    kind = (pv.drag or {}).get("kind")
    steps("move" if kind == "move" else f"[{kind}]", lambda i: QTest.mouseMove(pv, at + QPoint(3 * (i + 1), 2 * (i + 1))), 20)
    timed("let go", lambda: QTest.mouseRelease(pv, Qt.LeftButton, Qt.NoModifier, at + QPoint(60, 40)))
    print(f"  memory  {peak_mb():.0f} MB peak", flush=True)
    w.shutdown()
    w.close()
    shots.settle()


for count in [int(a) for a in sys.argv[1:]] or [500, 2000, 5000]:
    run(count)
sys.stdout.flush()
os._exit(0)
