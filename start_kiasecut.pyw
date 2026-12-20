"""Windows: start the program without a terminal. Run by .venv\\Scripts\\pythonw.exe, from the KiaseCut.lnk that
start_kiasecut.bat makes beside itself and from the bat once it has checked the set-up. Takes the bat's arguments.
  KIASE_START   the program to start: kiasecut (the default) or kiasedesign
What the program prints (Qt's and ffmpeg's messages too) goes to .cache\\console.log."""
import ctypes
import importlib.util
import os
import runpy
import subprocess
import sys
import traceback

ROOT = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(ROOT, ".cache", "console.log")
PACKAGES = ("PySide6", "numpy", "PIL", "moderngl", "pyclipper")     # (start_kiasecut.bat's PKGS)


def open_log():
    """Point stdout and stderr at the log. pythonw has neither, and the programs started from here would get a broken
    one: printing in them would fail. (dup2 onto 1 and 2 also sets the handles those programs inherit.)"""
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        fresh = not os.path.exists(LOG) or os.path.getsize(LOG) > 1_000_000
        fd = os.open(LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND | (os.O_TRUNC if fresh else 0))
    except OSError:
        fd = os.open(os.devnull, os.O_WRONLY)
    for std in (1, 2):
        if fd != std:
            os.dup2(fd, std)
    sys.stdout = open(1, "w", encoding="utf-8", errors="replace", buffering=1, closefd=False)
    sys.stderr = open(2, "w", encoding="utf-8", errors="replace", buffering=1, closefd=False)


def main():
    if sys.stderr is None:                  # (run by python.exe, to see what happens: the terminal keeps the messages)
        open_log()
    os.chdir(ROOT)
    sys.path.insert(0, ROOT)
    if any(importlib.util.find_spec(name) is None for name in PACKAGES):
        # an update added a package: the bat installs it, in a terminal of its own, then starts the program
        subprocess.Popen(["cmd", "/c", os.path.join(ROOT, "start_kiasecut.bat"), *sys.argv[1:]],
                         creationflags=subprocess.CREATE_NEW_CONSOLE)
        return
    try:
        runpy.run_module(os.environ.get("KIASE_START") or "kiasecut", run_name="__main__", alter_sys=True)
    except Exception:
        traceback.print_exc()
        # there is no terminal to show why it did not start
        ctypes.windll.user32.MessageBoxW(None, f"{traceback.format_exc()[-1500:]}\n\n{LOG}", "KiaseCut", 0x10)
        sys.exit(1)


if __name__ == "__main__":
    main()
