"""KiaseLive's hidden helper: draws what an OBS source shows into shared memory (wire.py). Started by the plugin:

    python -m kiaselive.helper --map NAME --event NAME --parent PID [--log FILE]

(--parent: what the plugin's memories are named by. Windows: OBS's process, which is watched. Elsewhere --event is not looked at.)

It ends when OBS does, or when the plugin ends it. When it fails it says why in the memory's `message`, then leaves with code 3
(starting it again as it is would not help); the plugin starts it again after anything else.
"""
import argparse
import ctypes as C
import gc
import os
import sys
import time
import traceback

from . import wire

FAILED = 3
UNDER_WAY = 3                              # pictures asked of the GPU at once, at most
FRAME, GONE, IDLE = range(3)


class Waiter:
    """Waits until the plugin wants another frame (FRAME), OBS is gone (GONE), or the time is up (IDLE)."""

    def __init__(self, event, parent):
        if sys.platform != "win32":
            self.k = self.handles = None
            return
        k = self.k = C.WinDLL("kernel32", use_last_error=True)
        k.OpenEventW.restype = k.OpenProcess.restype = C.c_void_p
        k.OpenEventW.argtypes = [C.c_uint32, C.c_int, C.c_wchar_p]
        k.OpenProcess.argtypes = [C.c_uint32, C.c_int, C.c_uint32]
        k.WaitForMultipleObjects.argtypes = [C.c_uint32, C.c_void_p, C.c_int, C.c_uint32]
        SYNCHRONIZE = 0x100000
        self.handles = (C.c_void_p * 2)(k.OpenProcess(SYNCHRONIZE, 0, parent), k.OpenEventW(SYNCHRONIZE, 0, event))
        if not all(self.handles):
            raise RuntimeError("OBS 已經關了")

    def wait(self, ms):
        if self.k is None:
            return self._wait_pipe(ms)
        got = self.k.WaitForMultipleObjects(2, self.handles, 0, ms)
        return {0: GONE, 1: FRAME, 0x102: IDLE}.get(got, GONE)

    @staticmethod
    def _wait_pipe(ms):
        """Not Windows: this program's input is a pipe from the plugin, which writes a byte for a frame; its end is OBS's (an OBS
        from Flatpak has process numbers of its own, so its process cannot be watched from here)."""
        import select
        try:
            if not select.select([0], [], [], ms / 1000)[0]:
                return IDLE
            return FRAME if os.read(0, 4096) else GONE
        except (OSError, ValueError):
            return GONE


def tell(w, text):
    """text into the memory's message, for the plugin to show ("": all is well)."""
    w.head.message = text.encode("utf-8")[:508].decode("utf-8", "ignore").encode("utf-8")


def ask_priority():
    """Ask Windows to let this program's drawing go before a game's, as OBS does for its own (which stays at least as high).
    Whether it was granted: OBS says that takes an administrator on some computers."""
    if os.environ.get("KIASELIVE_PRIORITY") == "0":
        return False
    HIGH = 4                               # D3DKMT_SCHEDULINGPRIORITYCLASS_HIGH
    try:
        k, g = C.WinDLL("kernel32"), C.WinDLL("gdi32")
        k.GetCurrentProcess.restype = C.c_void_p
        g.D3DKMTSetProcessSchedulingPriorityClass.argtypes = [C.c_void_p, C.c_int]
        return g.D3DKMTSetProcessSchedulingPriorityClass(k.GetCurrentProcess(), HIGH) == 0
    except (OSError, AttributeError):
        return False


def run(w, waiter, say, parent):
    """Draw until OBS (the process parent) is gone."""
    from kiasecut import livepicture

    from .feeds import Reader
    from .show import SeenAt, Show, parse
    feeds, clear = Reader(parent), livepicture.empty()
    livepicture.source = lambda what, gl=None: feeds.picture(what, gl) or clear       # (on air: nothing where a source is not there)
    h = w.head
    fps = h.fps_num / h.fps_den
    first = ask_priority()
    show = Show(parse(h.request), h.width, h.height, fps, feeds)
    try:
        t0 = time.perf_counter()
        show.warm()
        say(f"{show.card()}，{h.width}x{h.height}，{fps:g} fps，預熱 {time.perf_counter() - t0:.2f} 秒，顯示卡{'優先' if first else '不優先'}")
        gc.collect()
        gc.freeze()                        # (the project is millions of objects: never walked again while live)
        last, start, asks = -1, None, h.asks
        cost = busy = 0.0                  # the time a frame takes (a running mean), and that spent since the last one was handed over
        seen = SeenAt(fps)
        going = []                         # [(frame, ticket)] asked of the GPU, oldest first
        told = readings = None
        through_memory = False
        show.counts = lambda: (h.want, h.drawn, h.air) if h.want >= 0 else None
        show.follow()
        h.beat += 1
        h.state = wire.READY
        while True:
            now = h.asks
            if now != asks and not now & 1:              # another scene chosen: no new program for it
                request = h.request
                if h.asks == now:
                    asks = now
                    show.ask(parse(request))
            if feeds.trouble and not through_memory:
                through_memory = True
                say(f"OBS 的來源經過記憶體傳送：{feeds.trouble}")
            if (show.trouble, show.readings) != (told, readings):
                if show.trouble != told:
                    tell(w, show.trouble)
                told, readings = show.trouble, show.readings
                say(told or f"讀了專案（第 {readings} 次）")
            t0 = time.perf_counter()
            want = h.want                  # (before start: the plugin sets start first, so a new want never meets an old start)
            if h.start != start:           # begins again: the frames drawn before are another run's
                start, last = h.start, h.start - 1
            f = wire.next_frame(last, want, cost * fps)
            if f is not None:
                going.append((f, show.start(f - start, seen(f, want))))
                h.skipped += max(0, f - last - 1)
                last = f
            if going and (f is None or len(going) >= UNDER_WAY):
                g, ticket = going.pop(0)
                w.publish(g, lambda out: show.finish(ticket, out))
                busy += time.perf_counter() - t0
                cost += (busy - cost) * 0.1
                h.draw_us = int(busy * 1e6)
                h.drawn += 1
                h.beat += 1
                busy = 0.0
            elif f is not None:
                busy += time.perf_counter() - t0
            else:
                if waiter.wait(500) == GONE:
                    return
                h.beat += 1
    finally:
        show.close()
        feeds.close()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="kiaselive.helper")
    ap.add_argument("--map", required=True)
    ap.add_argument("--event", required=True)
    ap.add_argument("--parent", type=int, required=True)
    ap.add_argument("--log")
    args = ap.parse_args(argv)
    try:
        out = open(args.log or os.devnull, "a", encoding="utf-8", buffering=1)
    except OSError:                        # (no log is no reason not to show anything)
        out = open(os.devnull, "a", encoding="utf-8")
    if args.log or sys.stderr is None:
        sys.stdout = sys.stderr = out

    def say(text):
        print(time.strftime("%H:%M:%S"), os.getpid(), text, file=sys.stderr, flush=True)

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    w = wire.Wire(args.map)
    try:
        from PySide6.QtGui import QGuiApplication
        app = QGuiApplication(["kiaselive"])                       # noqa: F841 (texts and pictures need it)
        run(w, Waiter(args.event, args.parent), say, args.parent)
        say("OBS 關了，結束")
        return 0
    except Exception as exc:
        say(traceback.format_exc())
        tell(w, str(exc))
        w.head.state = wire.FAILED
        return FAILED


if __name__ == "__main__":
    code = main()
    sys.stderr.flush()
    os._exit(code)                         # (nothing to tidy: no waiting for threads of readers and drivers)
