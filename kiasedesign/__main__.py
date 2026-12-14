"""python -m kiasedesign [FILE.kdesign ...] [--demo] [--shot FOLDER]: KiaseDesign (see kiasedesign/WALLS.md).

FILE.kdesign: opened, each in its tab; none: the home tab (the recent files).
--demo: the demo document (document.demo) in a tab.
--shot FOLDER: the demo document's window built offscreen-capable, screenshots saved (default layout, node editor floating), quit."""
import os
import sys


def start(argv):
    """The window for these arguments, not shown yet (main(), and the tests)."""
    from . import document, kdesign
    from .window import DesignWindow
    win = DesignWindow(*(document.demo() if "--shot" in argv or "--demo" in argv else ()))
    files = [p for p in argv[1:] if p.lower().endswith((kdesign.EXT, ".free"))]
    for path in files:
        win.open_file(path)
    from . import options
    if not files and "--shot" not in argv and "--demo" not in argv and options.get("reopen_tabs"):
        win.restore_tabs()                                 # (the tabs open when it last closed)
    return win


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    from .app import make_app
    app = make_app(argv)
    win = start(argv)
    if "--shot" in argv:
        from . import shots
        shots.save(win, argv[argv.index("--shot") + 1])
        return 0
    from . import canvas
    canvas.BACKGROUND = os.environ.get("KIASEDESIGN_BACKGROUND", "1") != "0"     # (the other artboards drawn on their own thread)
    win.start_autosave()                                   # (autosave, crash report; what a KiaseDesign that crashed left)
    win.show()
    for w in win.panels.windows.values():
        w.show()
    from PySide6.QtCore import QTimer
    QTimer.singleShot(0, win.offer_recovery)
    try:
        return app.exec()
    finally:
        canvas.stop_painter()


if __name__ == "__main__":
    sys.exit(main())
