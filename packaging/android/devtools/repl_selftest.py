"""Start the real program; a thread watches for cmd.py beside this file and runs it on the UI thread (win, app in its globals),
its prints and any traceback going to cmd_out.txt. Unhandled exceptions of the program go to errors.txt too."""
import os, sys, io, time, threading, traceback, contextlib
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
CMD, OUT, ERR = (os.path.join(HERE, n) for n in ("cmd.py", "cmd_out.txt", "errors.txt"))
for f in (CMD, OUT):
    if os.path.exists(f): os.remove(f)
old_hook = sys.excepthook
def hook(t, v, tb):
    with open(ERR, "a") as f:
        f.write(time.strftime("%H:%M:%S ") + "".join(traceback.format_exception(t, v, tb)) + "\n")
    old_hook(t, v, tb)
sys.excepthook = hook
threading.excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)
G = {}
def run_cmd(src):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    win = next((w for w in app.topLevelWidgets() if type(w).__name__ == "MainWindow"), None)
    G.update(app=app, win=win)
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            exec(compile(src, "cmd.py", "exec"), G)
    except BaseException:
        buf.write("\nTRACEBACK\n" + traceback.format_exc())
    with open(OUT + ".tmp", "w") as f: f.write(buf.getvalue() + "\nCMDDONE\n")
    os.replace(OUT + ".tmp", OUT)
def watch():
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    while True:
        time.sleep(0.3)
        if os.path.exists(CMD) and QApplication.instance() is not None:
            try:
                src = open(CMD).read(); os.remove(CMD)
            except OSError:
                continue
            QTimer.singleShot(0, QApplication.instance(), lambda s=src: run_cmd(s))
threading.Thread(target=watch, daemon=True).start()
from kiasecut.ui.main_window import run
sys.exit(run(["kiasecut"]))
