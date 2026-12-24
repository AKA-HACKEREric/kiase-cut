"""KiaseLive's editor: KiaseCut's window without what a live scene has no use for, on a project that saves itself.

    python -m kiaselive.editor --ask HEX        (HEX: the JSON of what to open, UTF-8, as hex - see Ask; from the plugin's 編輯 button)

One editor for each project: started again for the same one, it brings the window that is open forward, on the scene asked for.
Every edit is written to the project's file a moment later, and what OBS shows follows it (show.py)."""
import argparse
import hashlib
import json
import os
import sys
import time

ALLOW_ANY = 0xFFFFFFFF                     # ASFW_ANY
START_S = 60                               # how long another editor may take to start


def parse(argv):
    """{"project", "scene", "name", "width", "height", "fps", "obs"} from the command line (obs: OBS's process id, 0: not known)."""
    ap = argparse.ArgumentParser(prog="kiaselive.editor")
    ap.add_argument("--ask", required=True)
    ask = json.loads(bytes.fromhex(ap.parse_args(argv).ask).decode("utf-8"))
    return {"project": os.path.abspath(ask["project"]), "scene": str(ask["scene"]), "name": str(ask.get("name") or "KiaseLive"),
            "width": int(ask.get("width") or 1920), "height": int(ask.get("height") or 1080), "fps": float(ask.get("fps") or 60),
            "obs": int(ask.get("obs") or 0)}


def server_name(path):
    return "KiaseLive-" + hashlib.sha1(os.path.normcase(os.path.abspath(path)).encode()).hexdigest()[:16]


def reach(name, wait=5):
    """A connection to the QLocalServer of that name (window.py), as a binary file; OSError when there is none. wait: the seconds an
    answer may take (None: any time)."""
    if sys.platform == "win32":
        return open("\\\\.\\pipe\\" + name, "r+b", buffering=0)
    import socket
    import tempfile
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(wait)
    s.connect(os.path.join(tempfile.gettempdir(), name))
    return s.makefile("rwb", buffering=0)


def lines(f):
    """The lines that come from reach()'s file f, one after the other, until its other side is gone."""
    rest = b""
    while True:
        got = f.read(65536)                # (what there is, at least a byte: a line at a time would be read byte by byte)
        if not got:
            return
        *whole, rest = (rest + got).split(b"\n")
        yield from whole


def hand_over(ask):
    """Ask the editor that has this project open to show the scene. Whether there is one. (Without Qt: it is there at once.)"""
    try:
        with reach(server_name(ask["project"])) as f:
            if sys.platform == "win32":    # (this program was started by a click, so it may come to the front: it passes that on)
                import ctypes
                ctypes.windll.user32.AllowSetForegroundWindow(ALLOW_ANY)
            f.write(json.dumps(ask).encode("utf-8") + b"\n")
            return f.readline().strip() == b"ok"
    except OSError:
        return False


def claim(path):
    """The one editor of this project: its lock (kept until the program ends, however it does), or None: another has it."""
    import tempfile
    f = open(os.path.join(tempfile.gettempdir(), server_name(path) + ".lock"), "a+b")
    try:
        if sys.platform == "win32":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def main(argv=None):
    ask = parse(sys.argv[1:] if argv is None else argv)
    lock = None
    for _ in range(START_S * 10):          # (another that has the project may still be starting: 編輯 pressed twice)
        if hand_over(ask):
            return 0
        lock = claim(ask["project"])
        if lock:
            break
        time.sleep(0.1)
    if not lock:
        return 1
    from kiasecut import winjob
    winjob.kill_children_on_exit()
    from kiasecut.ui import main_window

    from .window import LiveWindow
    LiveWindow.ask = ask
    code = main_window.run([sys.argv[0]], LiveWindow)
    winjob.exit_watchdog()
    return code


if __name__ == "__main__":
    sys.exit(main())
