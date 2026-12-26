"""What 複製 / 貼上 costs in KiaseDesign with many layers (offscreen): an artboard of N layers (tools/design_layerbench.py's)
in a window; each line is the call itself, then the time until the canvas is at rest again.

    copy layers      every layer picked, Ctrl+C; its PNG / its SVG: what another program waits for when it pastes them
    paste layers     Ctrl+V on the same artboard (nothing picked: on top)
    paste elsewhere  Ctrl+V on another, smaller artboard (every layer placed anew)
    copy artboard    the artboard picked, Ctrl+C
    paste artboard   Ctrl+V
    copy page        複製頁面

    python tools/design_copybench.py [N ...]        (default: 1000)

Run it under a memory cap:  systemd-run --user --scope -p MemoryMax=3500M -p MemorySwapMax=0 python tools/design_copybench.py
"""
import os
import resource
import sys
import time

import types

HERE = os.path.dirname(os.path.abspath(__file__))
lb = types.SimpleNamespace()                # design_layerbench's document and rest() (the file runs when imported: its head only)
with open(os.path.join(HERE, "design_layerbench.py"), encoding="utf-8") as f:
    _src = f.read()
_ns = {"__file__": os.path.join(HERE, "design_layerbench.py"), "__name__": "design_layerbench"}
exec(compile(_src[:_src.index("\ndef timed(")], _ns["__file__"], "exec"), _ns)
lb.artboard, lb.rest = _ns["artboard"], _ns["rest"]

import tests  # noqa: E402,F401  (a home of its own: never the user's settings, Library or caches)
from PySide6.QtGui import QGuiApplication  # noqa: E402

from kiasedesign import shots  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402


def timed(name, fn):
    t = time.perf_counter()
    out = fn()
    call = time.perf_counter() - t
    settled = lb.rest()[0]
    print(f"  {name:16s} {call * 1000:8.0f} ms   (+ {settled * 1000:6.0f} ms until at rest)", flush=True)
    return out


def run(n):
    root, kid, ids = lb.artboard(n)
    w = DesignWindow(root, kid)
    w.warn = lambda text, detail="": None
    w.resize(1600, 1000)
    w.show()
    lb.rest()
    s = w.session
    print(f"{n} layers", flush=True)
    s.select(set(ids), ids[0])
    lb.rest()
    timed("copy layers", w.copy_layers)
    md = QGuiApplication.clipboard().mimeData()
    timed("  its PNG", lambda: md.data("image/png"))          # (drawn when another program asks for it)
    timed("  its SVG", lambda: md.data("image/svg+xml"))
    s.select(())
    lb.rest()
    timed("paste layers", w.paste_layers)
    s.undo()
    small = s.add_artboard((640, 420))
    lb.rest()
    timed("paste elsewhere", w.paste_layers)
    s.undo()
    s.delete_artboard(small)
    s.select_artboard(kid)
    lb.rest()
    timed("copy artboard", w.copy_layers)
    timed("paste artboard", w.paste_layers)
    s.undo()
    lb.rest()
    timed("copy page", s.duplicate_page)
    print(f"  memory peak      {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:8.0f} MB", flush=True)
    w.shutdown()
    w.close()
    w.deleteLater()
    shots.settle()


if __name__ == "__main__":
    for n in [int(a) for a in sys.argv[1:]] or [1000]:
        run(n)
