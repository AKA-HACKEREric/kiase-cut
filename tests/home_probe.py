"""Says where the settings of KiaseCut, KiaseDesign and KiaseLive would be, and their caches and data, for a file of tests/ started in
some way (test_own_home.py starts it in every one). It only asks for names: nothing is read or written, also when that is the user's own.

It is written like the worst of the test files: QSettings is taken from Qt before the program is imported, and a child is started."""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402

import kiasecut  # noqa: E402,F401
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from kiasedesign import prefs  # noqa: E402

SETTINGS = (("KiaseCut", "KiaseCut"), prefs.OWN, ("KiaseCut", "KiaseLive"), ("tesetoa", "tesetoa"))
# every folder of the user's that Qt or Python is asked for in the program (QStandardPaths, expanduser)
FOLDERS = ("DocumentsLocation", "AppDataLocation", "AppLocalDataLocation", "GenericDataLocation", "CacheLocation", "GenericCacheLocation",
           "ConfigLocation", "GenericConfigLocation", "MoviesLocation", "PicturesLocation", "MusicLocation", "DownloadLocation", "DesktopLocation", "HomeLocation")
ASK = ("import os; from PySide6.QtCore import QStandardPaths as Q; "
       "[print('PLACE', {who!r} + n, Q.writableLocation(getattr(Q, n)), flush=True) for n in {folders!r}]; "
       "print('PLACE', {who!r} + '~', os.path.expanduser('~'), flush=True); "
       "[print('PLACE', {who!r} + n, os.environ.get(n), flush=True) for n in {names!r}]")
NAMES = ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME")        # (what the program asks itself, on every system)
CHILD = ("import kiasecut; from PySide6.QtCore import QSettings; "
         "print('PLACE child', QSettings('KiaseCut', 'KiaseCut').fileName()); " + ASK.format(who="child:", folders=FOLDERS, names=NAMES))


def say():
    for pair in SETTINGS:
        print("PLACE", "/".join(pair), QSettings(*pair).fileName(), flush=True)
    print("PLACE prefs.own", prefs.own().fileName(), flush=True)
    exec(ASK.format(who="", folders=FOLDERS, names=NAMES))
    print("PLACE project-cache", MainWindow.default_cache_base(None), flush=True)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    subprocess.run([sys.executable, "-c", CHILD], cwd=root, timeout=60, check=True)


say()
