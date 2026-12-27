"""KiaseLive's editor while OBS is at work: how long its window stands still for a click or a drag, what it waits for meanwhile, and
how many new pictures OBS gets.

    python tools/livebench.py                           beside the OBS that is open, on a copy of the project one of its sources shows
    python tools/livebench.py --project X.kiasecut.json [--scene ID]          with no OBS, or for another project
        --label "recording"     what the run is called in its result
        --editing on|off|both   在 OBS 顯示編輯畫面 (both: one after the other)
        --real                  click with the real pointer (Windows; it moves about, only over this window), not with events of Qt's
        --behind                the window is seen, but is not the one in front (Windows gives that one more of the card)
        --yield-fps 8           pictures a second of the preview while it holds back for OBS, in place of the program's own (a trial)
        --work 120              so many seconds of ordinary work: clicks, drags that are kept, undo, pauses (--parts work)
        --still                 the preview does not run by itself (a trial: what it costs the clicks)
        --parts clicks,drags    only these
        --same-file             the editor opens and writes the very file OBS reads, so that every edit is seen there. Only for a project in
                                the folder for temporary files: a copy already
        --hand 30               at the end the user clicks about for that many seconds
        --set FILE              settings to start with, {"KiaseCut": {name: value}, "KiaseLive": {...}} (the user's own are not read)
        --out FILE              everything that was measured, as JSON

DO NOT RUN IT WHILE OBS IS LIVE: the frame of what is selected, and what is dragged, are seen in OBS's picture (see below).

The window is the real one, started as the program starts it, on a screen, in the tests' home. The project's folder is copied first and
only the copy is opened. OBS is only listened to; but while this window stands in for the editor, its helpers hear it as they would the
real one: with 在 OBS 顯示編輯畫面 on, the frame of what is selected is in OBS's picture, and what is dragged moves there for as long
as it is held (up to 10 s longer, until the helper goes by the file again). Close the real editor first.

What is looked at (times in ms):

    stop        nobody answered a message to the window for that long (one is sent every few ms, from another thread)
    click       from the moment the button went down until the layer was selected / the window was painted with it / the screen itself
                showed its row in the list as selected (Windows: that pixel of the screen is looked at over and over)
    lock        the wait for gpu.ui_lock, and how often others had it meanwhile
    GIL         no other Python thread got to run for that long
    GPU calls   moderngl's calls, which keep the GIL, and the waits that do not (gpusync, the pictures from OBS)
"""
import argparse
import bisect
import collections
import ctypes
import functools
import hashlib
import json
import os
import random
import shutil
import statistics
import subprocess
import sys
import threading
import time
from ctypes import wintypes

HOME = "KIASECUT_TEST_HOME"
OWN_HOME = HOME not in os.environ
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tests  # noqa: E402,F401  (a home of its own: never the user's settings, Library or caches)

now = time.perf_counter
MS = 1000
STOP_MS = 100                              # a stop this long is told on its own
LONG_S = 0.002                             # calls shorter than this are only counted
CREATE_NO_WINDOW = 0x08000000


class Log:
    """What happened, from any thread: spans (start, end, thread, what)."""

    def __init__(self):
        self.spans, self.pings, self.gil, self.lock, self.gpu, self.obs = [], [], [], [], [], []
        self.phases, self.clicks, self.pictures, self.paints, self.front = [], [], [], [], []
        self.pace, self.held = [], []      # what the helpers said: (when, who, wanted, drawn); (when, how far the preview holds back: set_yields)
        self.calls = collections.Counter()

    def span(self, start, what, least=LONG_S):
        end = now()
        self.calls[what] += 1
        if end - start >= least:
            self.spans.append((start, end, threading.current_thread().name, what))


log = Log()


def timed(owner, name, what=None, least=LONG_S):
    real = getattr(owner, name)
    what = what or f"{owner.__name__}.{name}"

    @functools.wraps(real)               # (its name too: PySide goes by it, and calls a method it does not know on the thread of the signal)
    def call(*args, **more):
        start = now()
        try:
            return real(*args, **more)
        finally:
            log.span(start, what, least)
    setattr(owner, name, call)


class TimedLock:
    """gpu.ui_lock, with who waited for it and how long."""

    def __init__(self, real):
        self.real, self.taken = real, 0

    def acquire(self, blocking=True, timeout=-1):
        start, before = now(), self.taken
        got = self.real.acquire(blocking, timeout)
        if got:
            self.taken += 1
        if blocking:
            log.lock.append((start, now(), threading.current_thread().name, got, self.taken - before - bool(got)))
        return got

    def release(self):
        self.real.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *_exc):
        self.release()


def wrap_gpu():
    """The calls that may wait for the card."""
    import moderngl

    from kiasecut import gpu, gpusync, livepicture
    gpu.ui_lock = TimedLock(gpu.ui_lock)
    for name in ("finish", "read"):
        timed(gpusync, name, "gpusync." + name)
    for cls, names in ((moderngl.Texture, ("write", "read", "read_into", "build_mipmaps")), (moderngl.Framebuffer, ("read", "read_into", "clear", "use")),
                       (moderngl.VertexArray, ("render",)), (moderngl.Buffer, ("write", "read")), (moderngl.Context, ("__enter__", "__exit__", "texture", "framebuffer", "program", "finish", "copy_framebuffer"))):
        for name in names:
            timed(cls, name, f"moderngl {cls.__name__}.{name}")
    timed(livepicture, "picture", "a picture from OBS")
    if sys.platform == "win32":
        from kiaselive import share
        for cls in vars(share).values():
            if isinstance(cls, type) and "copy" in vars(cls):
                timed(cls, "copy", "OBS's texture copied")


def wrap_window(LiveWindow):
    """The parts of a selection, and the painting."""
    from kiasecut.ui import effects_panel, inspector, layers, layervideos, node_editor, node_view, player, preview, timeline
    from kiasecut.ui.main_window import MainWindow
    from kiaselive import follow
    for owner, names in ((inspector.Inspector, ("show_clips", "_build", "_put_form")), (effects_panel.EffectsPanel, ("show_clips", "set_media")),
                         (node_editor.NodeEditor, ("show_clip", "set_media")), (layers.LayerPanel, ("remake_row", "paintEvent")), (MainWindow, ("show_selection_props", "layer_thumb", "draw_due_layer_thumbs", "on_texture", "on_frame", "after_frame")),
                         (LiveWindow, ("snapshot", "push_view", "write_now", "rebuild")), (follow.Teller, ("say", "tell")),
                         (layervideos.LayerVideos, ("take_turn",)), (node_view.GraphView, ("paintEvent",)), (timeline.Timeline, ("paintEvent",)),
                         (preview.Preview, ("paintEvent", "mousePressEvent", "mouseMoveEvent", "mouseReleaseEvent")), (player.Worker, ("_show",))):
        for name in names:
            if name in vars(owner) or name not in ("paintEvent",) and hasattr(owner, name):
                timed(owner, name)


def wrap_pace(fps):
    """What the helpers say of OBS (nothing in a program of before that), and how often the preview is drawn meanwhile."""
    try:
        from kiaselive import pace
    except ImportError:
        return
    real = pace.Judge.hear

    @functools.wraps(real)
    def hear(judge, who, wanted, drawn, at):
        log.pace.append((now(), who, wanted, drawn))
        return real(judge, who, wanted, drawn, at)
    pace.Judge.hear = hear
    if fps:
        from kiasecut.ui import player

        def rest(worker, began):
            if worker.yields:
                worker.rest_until = worker.ask_until = began + 1 / fps
        player.Worker._rest = rest


def beat(stop):
    """Whether Python threads get to run: this one would, every 2 ms."""
    while not stop.is_set():
        start = now()
        time.sleep(0.002)
        end = now()
        if end - start > 0.008:
            log.gil.append((start + 0.002, end))


# -- OBS ------------------------------------------------------------------------------------------------------
def helpers():
    """[(the memory's name, OBS's process id)] of the helpers that draw for an OBS now."""
    if sys.platform != "win32":
        return []
    ask = "[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | ForEach-Object { $_.CommandLine }"
    got = subprocess.run(["powershell", "-NoProfile", "-Command", ask], capture_output=True, encoding="utf-8", errors="replace", timeout=30, creationflags=CREATE_NO_WINDOW)
    out = []
    for line in got.stdout.splitlines():
        words = line.replace('"', " ").split()
        if "kiaselive.helper" in words and "--map" in words and "--parent" in words:
            out.append((words[words.index("--map") + 1], int(words[words.index("--parent") + 1])))
    return sorted(set(out))


def watch_obs(wires, stop):
    """What each helper has drawn, and which frame OBS wanted."""
    while not stop.wait(0.1):
        log.obs.append((now(), [(w.head.drawn, w.head.skipped, w.head.want, w.head.draw_us) for w in wires]))


def watch_card():
    """nvidia-smi, saying every half second how busy the card is (None: there is none)."""
    try:
        p = subprocess.Popen(["nvidia-smi", "--query-gpu=utilization.gpu,utilization.encoder,clocks.gr", "--format=csv,noheader,nounits", "-lms", "500"],
                             stdout=subprocess.PIPE, text=True, creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0)
    except OSError:
        return None

    def read():
        for line in p.stdout:
            try:
                log.gpu.append((now(), *[float(x) for x in line.split(",")]))
            except ValueError:
                pass
    threading.Thread(target=read, name="nvidia-smi", daemon=True).start()
    return p


# -- the window -----------------------------------------------------------------------------------------------
def make_app(real):
    from PySide6.QtCore import QEvent

    class App(real):
        """Each event the window takes long over."""

        def notify(self, receiver, event):
            start, kind = now(), event.type()
            who = type(receiver).__name__
            try:
                return super().notify(receiver, event)
            finally:
                end = now()
                if kind == QEvent.UpdateRequest:
                    log.paints.append(end)
                if end - start >= LONG_S:
                    log.spans.append((start, end, "MainThread", f"event {kind.name} {who}"))
    return App


class Driver:
    """The hand on the mouse, on a thread of its own: what the window does not take at once waits, as a real click does."""

    def __init__(self, win, args, wires):
        from PySide6.QtCore import QEvent, QObject
        self.win, self.args, self.wires, self.random = win, args, wires, random.Random(1)
        self.stop = threading.Event()
        driver = self

        class Door(QObject):
            def event(self, e):
                if e.type() == QEvent.User:
                    driver.took.set()
                    return True
                if e.type() == QEvent.User + 1:
                    fn, box, done = driver.asked
                    try:
                        box.append(fn())
                    except Exception as exc:
                        box.append(exc)
                    done.set()
                    return True
                return super().event(e)
        self.door, self.took, self.asked = Door(), threading.Event(), None
        self.ended, self.mine, self.seen_there = False, 0, False
        win.timeline.clipSelected.connect(lambda _c: self.selected.append(now()))
        win.player.worker.textureReady.connect(lambda *_a: log.pictures.append(now()))
        win.player.worker.frameReady.connect(lambda *_a: log.pictures.append(now()))
        self.selected = []

    def ping(self):
        from PySide6.QtCore import QCoreApplication, QEvent
        while not self.stop.is_set():
            start = now()
            self.took.clear()
            QCoreApplication.postEvent(self.door, QEvent(QEvent.User))
            self.took.wait(30)
            log.pings.append((start, now()))
            log.held.append((start, getattr(self.win.player.worker, "yields", None) or None))
            if self.mine and sys.platform == "win32":
                log.front.append((start, ctypes.windll.user32.GetForegroundWindow() == self.mine))
            time.sleep(0.004)

    def ask(self, fn):
        """fn() on the window's thread."""
        from PySide6.QtCore import QCoreApplication, QEvent
        box, done = [], threading.Event()
        self.asked = fn, box, done
        QCoreApplication.postEvent(self.door, QEvent(QEvent.Type(QEvent.User + 1)))
        if not done.wait(120):
            raise TimeoutError("the window does not answer")
        if isinstance(box[0], Exception):
            raise box[0]
        return box[0]

    def mouse(self, widget, kind, at, held=True):
        from PySide6.QtCore import QCoreApplication, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        at = QPointF(*at)
        button = Qt.NoButton if kind == QMouseEvent.MouseMove else Qt.LeftButton
        QCoreApplication.postEvent(widget, QMouseEvent(kind, at, QPointF(widget.mapToGlobal(at)), button, Qt.LeftButton if held else Qt.NoButton, Qt.NoModifier))

    def phase(self, name):
        log.phases.append([name, now(), None])

    def over(self):
        log.phases[-1][2] = now()

    # what to click on
    def on_preview(self):
        """{layer: a point of the preview where a click picks it}, and a point where it picks none (or None)."""
        pv, found, none = self.win.preview, {}, None
        pv.selected_ids, was = set(), pv.selected_ids
        for j in range(3, 38):
            for i in range(3, 38):
                x, y = pv.width() * i / 40, pv.height() * j / 40
                from PySide6.QtCore import QPointF
                hit = pv._pick_at(*pv.to_canvas(QPointF(x, y)), False)
                if hit is None:
                    none = none or (x, y)
                else:
                    found.setdefault(hit.clip["id"], []).append((x, y))
        pv.selected_ids = was
        return {k: v[len(v) // 2] for k, v in found.items()}, none

    def in_list(self):
        lst = self.win.layers.list
        from kiasecut.ui.layers import ROLE
        rows = [(lst.item(i).data(ROLE), lst.visualItemRect(lst.item(i))) for i in range(lst.count())]
        return [(cid, (r.x() + min(r.width() * 0.6, 160), r.center().y())) for cid, r in rows if r.height() > 4 and lst.viewport().rect().contains(r.center())]

    def on_screen(self, widget, at):
        """A point of a widget in the screen's own px."""
        from PySide6.QtCore import QPointF
        p, k = widget.mapToGlobal(QPointF(*at)), widget.devicePixelRatioF()
        return round(p.x() * k), round(p.y() * k)

    def row_mark(self, cid):
        """Where on the screen the background of a layer's row in the list is (its colour says whether it is selected), or None."""
        from kiasecut.ui.layers import ROLE
        lst = self.win.layers.list
        for i in range(lst.count()):
            if lst.item(i).data(ROLE) == cid:
                r = lst.visualItemRect(lst.item(i))
                return self.on_screen(lst.viewport(), (r.right() - 5, r.top() + 4))
        return None

    def really(self, x, y, there):
        """The real pointer goes to x, y of the screen and presses there, there() called in between; when it went down (None: something
        else is there)."""
        user = ctypes.windll.user32
        user.WindowFromPoint.argtypes, user.WindowFromPoint.restype = [wintypes.POINT], ctypes.c_void_p
        user.GetAncestor.argtypes, user.GetAncestor.restype = [ctypes.c_void_p, ctypes.c_uint], ctypes.c_void_p
        was = wintypes.POINT()
        user.GetCursorPos(ctypes.byref(was))
        for k in range(1, 26):                           # (a hand's way there: the window is told of every step)
            user.SetCursorPos(round(was.x + (x - was.x) * k / 25), round(was.y + (y - was.y) * k / 25))
            time.sleep(0.008)
        under = user.GetAncestor(user.WindowFromPoint(wintypes.POINT(x, y)), 2)
        if under != self.mine or user.GetForegroundWindow() != self.mine:
            return None
        time.sleep(0.25)
        there()                                          # (what is under the pointer lights up: that is over by now)
        start = now()
        user.mouse_event(2, 0, 0, 0, 0)
        time.sleep(0.06)
        user.mouse_event(4, 0, 0, 0, 0)
        return start

    def click(self, widget, at, where, cid=None):
        from PySide6.QtGui import QMouseEvent
        if where == "preview":                           # (a layer that is selected already is not selected anew)
            self.ask(lambda: self.win.timeline.select(None))
        time.sleep(0.45 + self.random.random() * 0.25)
        mark = self.ask(lambda: self.row_mark(cid)) if cid and self.seen_there else None
        place = self.ask(lambda: self.on_screen(widget, at))
        gdi, dc, was, seen = None, None, [None], None
        if mark:
            gdi, dc = ctypes.windll.gdi32, ctypes.windll.user32.GetDC(0)

        def look():
            self.selected.clear()
            was[0] = gdi.GetPixel(dc, *mark) if mark else None
        look()
        if self.args.real:
            start = self.really(*place, look)
            if start is None:
                print("  something else is in front: not clicked", flush=True)
                return
        else:
            start = now()
            self.mouse(widget, QMouseEvent.MouseButtonPress, at)
            time.sleep(0.06)
            self.mouse(widget, QMouseEvent.MouseButtonRelease, at, held=False)
        while now() - start < 4 and not (self.selected and (seen or not mark)):
            if mark and seen is None and gdi.GetPixel(dc, *mark) != was[0]:
                seen = now()
            time.sleep(0.001)
        if dc:
            ctypes.windll.user32.ReleaseDC(0, dc)
        time.sleep(0.4)
        log.clicks.append([where, start, self.selected[0] if self.selected else None, seen])

    def drag(self, at, name, far=160, steps=60):
        from PySide6.QtGui import QMouseEvent
        pv = self.win.preview
        time.sleep(0.5)
        self.phase(name + ": start")
        self.mouse(pv, QMouseEvent.MouseButtonPress, at)
        for k in range(1, steps + 1):
            time.sleep(1 / 60)
            if k == 6:
                self.over()
                self.phase(name + ": on the way")
            self.mouse(pv, QMouseEvent.MouseMove, (at[0] + far * k / steps, at[1] + far * 0.5 * k / steps))
        self.over()
        self.phase(name + ": let go")
        self.mouse(pv, QMouseEvent.MouseButtonRelease, (at[0] + far, at[1] + far * 0.5), held=False)
        time.sleep(0.5)
        self.over()

    def series(self, editing):
        tag = "editing shown" if editing else "editing not shown"
        self.ask(lambda: self.win.teller.show(editing))
        self.ask(lambda: self.win.timeline.select(None))
        time.sleep(1.5)
        self.phase(f"{tag}: nothing done, nothing selected")
        time.sleep(3)
        self.over()
        points, empty = self.ask(self.on_preview)
        rows = self.ask(self.in_list)
        print(f"  {tag}: {len(points)} layers can be clicked in the preview, {len(rows)} in the list", flush=True)
        for where, widget, targets in (("preview", self.win.preview, list(points.items())), ("list", self.win.layers.list.viewport(), rows)):
            if "clicks" not in self.args.parts or len(targets) < (1 if where == "preview" else 2):
                continue
            self.phase(f"{tag}: clicks, {where}")
            for i in range(self.args.clicks):
                cid, at = targets[i % len(targets)]
                self.click(widget, at, where, cid)
            self.over()
        self.phase(f"{tag}: nothing done, a layer selected")
        time.sleep(3)
        self.over()
        if "work" in self.args.parts:
            self.work(tag, rows, points)
        if "drags" not in self.args.parts:
            return
        for cid, at in list(points.items())[:3]:
            self.ask(lambda cid=cid: self.win.timeline.select(self.clip(cid)))
            version = self.ask(lambda: self.win.history.version)
            self.drag(at, f"{tag}: drag")
            if self.ask(lambda: self.win.history.version) != version:
                self.ask(self.win.do_undo)
        if empty:
            for _ in range(3):
                self.ask(lambda: self.win.timeline.select(None))
                self.drag(empty, f"{tag}: rubber band", far=300)

    def work(self, tag, rows, points):
        """As someone goes about it: every edit is kept and written to the file, which the helper reads again."""
        self.phase(f"{tag}: ordinary work")
        end, spots = now() + self.args.work, list(points.items())
        while now() < end:
            cid, at = self.random.choice(rows)
            self.click(self.win.layers.list.viewport(), at, "list", cid)
            time.sleep(self.random.uniform(0.3, 2.5))
            if spots and self.random.random() < 0.6:
                cid, at = self.random.choice(spots)
                self.ask(lambda cid=cid: self.win.timeline.select(self.clip(cid)))
                self.pull(at, self.random.uniform(-120, 120), self.random.uniform(-60, 60))
                time.sleep(self.random.uniform(0.5, 3))
                self.ask(self.win.do_undo)
                time.sleep(self.random.uniform(0.3, 1.5))
        self.over()

    def pull(self, at, dx, dy, steps=40):
        from PySide6.QtGui import QMouseEvent
        pv = self.win.preview
        self.mouse(pv, QMouseEvent.MouseButtonPress, at)
        for k in range(1, steps + 1):
            time.sleep(1 / 60)
            self.mouse(pv, QMouseEvent.MouseMove, (at[0] + dx * k / steps, at[1] + dy * k / steps))
        self.mouse(pv, QMouseEvent.MouseButtonRelease, (at[0] + dx, at[1] + dy), held=False)

    def clip(self, cid):
        return next((c for t in self.win.container()["tracks"] for c in t["clips"] if c["id"] == cid), None)

    def by_hand(self, seconds):
        """The user clicks: when the button went down is read from the system, not from Qt, which hears of it only once it listens."""
        user = ctypes.windll.user32
        user.GetForegroundWindow.restype = ctypes.c_void_p
        self.ask(lambda: self.win.statusBar().showMessage("現在換你點：照平常的樣子選物件、拖曳", int(seconds * MS)))
        print(f"  the user's turn: {seconds:g} s", flush=True)
        self.phase("by hand")
        end, was = now() + seconds, False
        while now() < end:
            down = bool(user.GetAsyncKeyState(1) & 0x8000) and user.GetForegroundWindow() == self.mine
            if down and not was:
                start = now()
                self.selected.clear()
                log.clicks.append(["hand", start, None, None])
            if log.clicks and log.clicks[-1][0] == "hand" and log.clicks[-1][2] is None and self.selected:
                log.clicks[-1][2] = self.selected[0]
            was = down
            time.sleep(0.002)
        self.over()

    def run(self):
        try:
            time.sleep(self.args.warm)
            self.mine = self.ask(lambda: int(self.win.winId()))
            from PySide6.QtGui import QGuiApplication
            self.seen_there = QGuiApplication.platformName() == "windows"            # (else nothing of it is on the screen)
            if sys.platform == "win32":
                user = ctypes.windll.user32
                user.GetForegroundWindow.restype = user.GetShellWindow.restype = ctypes.c_void_p
                user.SetForegroundWindow.argtypes = [ctypes.c_void_p]
                if self.args.behind:                     # (the desktop itself)
                    self.ask(lambda: user.SetForegroundWindow(user.GetShellWindow()))
            if self.args.still:
                self.ask(lambda: self.win.player.worker.set_live(False))
            for editing in {"on": (True,), "off": (False,), "both": (True, False)}[self.args.editing]:
                self.series(editing)
            if self.args.hand:
                self.ask(lambda: self.win.teller.show(True))
                self.by_hand(self.args.hand)
        except Exception:
            import traceback
            traceback.print_exc()
        finally:
            self.ended = True
            self.stop.set()
            from PySide6.QtCore import QCoreApplication
            self.ask(QCoreApplication.quit)


# -- the result -----------------------------------------------------------------------------------------------
def spread(values):
    if not values:
        return "-"
    v = sorted(values)
    return f"{statistics.median(v):6.0f} (9 of 10 under {v[min(len(v) - 1, int(len(v) * 0.9))]:5.0f}, most {v[-1]:5.0f})"


def within(rows, a, b):
    return [r for r in rows if r[0] < b and r[1] > a]


def share(rows, a, b):
    """How much of a..b the spans rows cover, in ms (one inside another counted once)."""
    total, last = 0.0, a
    for s, e in sorted((max(r[0], a), min(r[1], b)) for r in rows):
        if e > last:
            total += e - max(s, last)
            last = e
    return total * MS


def about(a, b):
    """What there was in a stop from a to b: [(what, ms)], the biggest first. (They overlap: a click paints, and paints wait.)"""
    parts = collections.defaultdict(list)
    for s, e, thread, what in within(log.spans, a, b):
        parts[("the window: " if thread == "MainThread" else f"{thread}: ") + what].append((s, e))
    for s, e, thread, _got, others in within(log.lock, a, b):
        parts[f"{'the window' if thread == 'MainThread' else thread} waits for ui_lock (others had it {others} times)"].append((s, e))
    parts["no Python thread could run (GIL)"] = within(log.gil, a, b)
    return sorted(((what, share(rows, a, b)) for what, rows in parts.items()), key=lambda x: -x[1])


def told(name, a, b):
    """A phase, in words."""
    span = b - a
    pings = [(e - s) * MS for s, e in log.pings if a <= s < b]
    waits = [(e - s) * MS for s, e, thread, _g, _o in log.lock if a <= s < b and thread == "MainThread"]
    shown = [t for t in log.pictures if a <= t < b]
    gaps = [(y - x) * MS for x, y in zip(shown, shown[1:])]
    frames = [(e - s) * MS for s, e, _t, what in log.spans if what == "Worker._show" and a <= s < b]
    line = [f"\n{name} ({span:.1f} s)",
            f"  stop               {spread(pings)}; {sum(p > STOP_MS for p in pings)} over {STOP_MS} ms, {sum(p > 500 for p in pings)} over 500 ms",
            f"  window waits lock  {spread([w for w in waits if w > 0.1])}; {sum(waits) / span / 10:.0f} % of the time",
            f"  no GIL             {spread([(e - s) * MS for s, e in log.gil if a <= s < b])}",
            f"  preview            {len(shown) / span:.0f} pictures/s, one takes {spread(frames)}, longest without a new one {max(gaps, default=0):.0f}"]
    clicks = [c for c in log.clicks if a <= c[1] < b]
    if clicks:
        done = [c for c in clicks if c[2]]
        paints = [next((p for p in log.paints[bisect.bisect(log.paints, c[2]):]), None) for c in done]
        line.append(f"  click to selected  {spread([(c[2] - c[1]) * MS for c in done])}; {len(done)} of {len(clicks)} selected something")
        line.append(f"  click to painted   {spread([(p - c[1]) * MS for c, p in zip(done, paints) if p])}")
        line.append(f"  click to screen    {spread([(c[3] - c[1]) * MS for c in clicks if c[3]])}; {sum(bool(c[3]) and c[3] - c[1] > 1 for c in clicks)} over a second")
    seen = [r for r in log.obs if a <= r[0] < b]
    if len(seen) > 1:
        took = seen[-1][0] - seen[0][0]
        for k, (x, y) in enumerate(zip(seen[0][1], seen[-1][1])):
            line.append(f"  OBS, source {k + 1}      {(y[0] - x[0]) / took:.0f} new pictures/s of {(y[2] - x[2]) / took:.0f} wanted, {(y[1] - x[1]) / took:.0f} left out, one takes "
                        f"{statistics.median(r[1][k][3] for r in seen) / 1000:.0f} ms")
    front = [r[1] for r in log.front if a <= r[0] < b]
    if front:
        line.append(f"  in front           {100 * sum(front) / len(front):.0f} % of the time")
    held = [r[1] for r in log.held if a <= r[0] < b]
    said = [r for r in log.pace if a <= r[0] < b]
    if said:
        behind = sum(r[3] < 0.9 * r[2] for r in said)
        ways = collections.Counter(str(h) for h in held if h)
        line.append(f"  held back for OBS  {100 * sum(ways.values()) / max(1, len(held)):.0f} % of the time {dict(ways)}; OBS got less than 9 of 10 frames in {behind} of {len(said)} half seconds")
    card = [r for r in log.gpu if a <= r[0] < b]
    if card:
        line.append(f"  card               {statistics.mean(r[1] for r in card):.0f} % busy, encoder {statistics.mean(r[2] for r in card):.0f} %")
    return "\n".join(line)


def report():
    for name in dict.fromkeys(p[0] for p in log.phases):
        for _n, a, b in [p for p in log.phases if p[0] == name][:3 if "drag" in name or "band" in name else 1]:
            print(told(name, a, b or now()))
    a0 = log.phases[0][1] if log.phases else 0
    worst = sorted((p for p in log.pings if p[0] >= a0), key=lambda p: p[0] - p[1])[:8]
    print("\nThe longest stops, and what there was meanwhile (ms; these overlap):")
    for a, b in worst:
        phase = next((n for n, x, y in log.phases if x <= a < (y or 1e18)), "in between")
        print(f"  {(b - a) * MS:5.0f}  {phase}")
        for what, ms in about(a, b)[:9]:
            if ms >= (b - a) * MS * 0.1:
                print(f"           {ms:5.0f}  {what}")


def main():
    ap = argparse.ArgumentParser(prog="livebench", description=__doc__.split("\n")[0])
    ap.add_argument("--project")
    ap.add_argument("--scene")
    ap.add_argument("--label", default="")
    ap.add_argument("--editing", choices=("on", "off", "both"), default="both")
    ap.add_argument("--clicks", type=int, default=25)
    ap.add_argument("--real", action="store_true")
    ap.add_argument("--behind", action="store_true")
    ap.add_argument("--still", action="store_true")
    ap.add_argument("--yield-fps", type=float, default=0)
    ap.add_argument("--work", type=float, default=60)
    ap.add_argument("--parts", default="clicks,drags")
    ap.add_argument("--same-file", action="store_true")
    ap.add_argument("--hand", type=float, default=0)
    ap.add_argument("--warm", type=float, default=10)
    ap.add_argument("--set", dest="given")
    ap.add_argument("--out")
    args = ap.parse_args()

    from kiaselive import editor, wire
    found = helpers()
    wires = [wire.Wire(name) for name, _pid in found]
    asks = [json.loads(w.head.request.decode("utf-8") or "{}") for w in wires]
    if not args.project and not asks:
        sys.exit("no KiaseLive source is shown by an OBS that is open: --project")
    mine = next((k for k, a in enumerate(asks) if args.project and os.path.normcase(os.path.abspath(a.get("project") or "")) == os.path.normcase(os.path.abspath(args.project))), None if args.project else 0)
    original = os.path.abspath(args.project or asks[mine]["project"])
    head = wires[mine].head if mine is not None else None
    if not editor.claim(original):
        sys.exit("the real editor has this project open: close it first")
    with open(original, "rb") as fh:
        before = hashlib.sha256(fh.read()).hexdigest()

    home = os.environ[HOME]
    if args.same_file:
        import tempfile
        if not os.path.realpath(original).lower().startswith(os.path.realpath(tempfile.gettempdir()).lower() + os.sep):
            sys.exit("--same-file writes the project: only one in the folder for temporary files")
        folder = os.path.dirname(original)
    else:
        folder = os.path.join(home, "live", os.path.basename(os.path.dirname(original)))
        shutil.copytree(os.path.dirname(original), folder)
    path = os.path.join(folder, os.path.basename(original))
    from kiasecut import project
    comps = project.load(path)["compounds"]
    scene = args.scene or (mine is not None and asks[mine].get("compound")) or max(
        (k for k, c in comps.items() if c.get("static")), key=lambda k: sum(len(t["clips"]) for t in comps[k]["tracks"]), default="bench")
    ask = {"project": path, "scene": scene, "name": "bench", "width": head.width if head else 1920, "height": head.height if head else 1080,
           "fps": head.fps_num / head.fps_den if head else 60.0, "obs": found[mine][1] if mine is not None else 0}
    if found:
        print("OBS is open. Not while it is live: what is selected and dragged here is seen in its picture.\n直播中不要跑：這裡選取和拖曳的東西會出現在 OBS 的畫面裡。", flush=True)
    print(f"{args.label or 'run'}: {'' if args.same_file else 'a copy of '}{original}\n  scene {scene}, {ask['width']}x{ask['height']}, {ask['fps']:g} fps; "
          f"{len(found)} sources of an OBS{'' if found else ' (none is open)'}", flush=True)

    from PySide6.QtCore import QSettings
    if args.given:
        with open(args.given, encoding="utf-8") as fh:
            for program, values in json.load(fh).items():
                st = QSettings("KiaseCut", program)
                for k, v in values.items():
                    st.setValue(k, v)
                st.sync()

    from kiasecut import winjob
    winjob.kill_children_on_exit()
    wrap_gpu()
    from kiasecut.ui import main_window
    from kiaselive.window import LiveWindow
    wrap_window(LiveWindow)
    wrap_pace(args.yield_fps)
    main_window.QApplication = make_app(main_window.QApplication)
    stop, made = threading.Event(), []

    class Window(LiveWindow):
        relink = staticmethod(lambda *a, **k: True)               # (no question is asked: nobody is there to answer)
        collect_external = staticmethod(lambda *a, **k: None)

        def start(self, _argv):
            self.serve(original)                     # (OBS's helpers look for the editor of their project: this one answers)
            self.set_page(2)
            self.showMaximized()
            self.show_scene(ask)
            driver = Driver(self, args, wires)
            made.append(driver)
            for fn, name in ((driver.ping, "ping"), (driver.run, "driver"), (lambda: beat(stop), "beat")):
                threading.Thread(target=fn, name=name, daemon=True).start()
            if wires:
                threading.Thread(target=watch_obs, args=(wires, stop), name="obs", daemon=True).start()

    LiveWindow.ask = ask
    from kiasecut import sharedgl
    from kiasecut.ui import waitend
    waitend.leave = lambda code: code                # (the result is still to be told)
    card = watch_card()
    main_window.run([sys.argv[0]], Window)
    stop.set()
    if card:
        card.kill()
    print(f"\n  the preview shows the card's own textures: {sharedgl.ENABLED}")
    report()
    if args.same_file:
        print("\n  (the project was worked on where it is)")
    with open(original, "rb") as fh:
        args.same_file or print("\n  the original project is", "as it was" if hashlib.sha256(fh.read()).hexdigest() == before else "NOT AS IT WAS")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump({"label": args.label, "scene": scene, "sources": len(found), "textures": sharedgl.ENABLED, **vars(log)}, fh)
    sys.stdout.flush()
    if OWN_HOME:                                     # (made for this run)
        shutil.rmtree(home, ignore_errors=True)
    os._exit(0)


if __name__ == "__main__":
    main()
