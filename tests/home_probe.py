"""Says where the settings of KiaseCut, KiaseDesign and KiaseLive would be, for a file of tests/ started in some way (test_own_home.py
starts it in every one). It only asks for the name of the file: nothing is read or written, also when that is the user's own.

It is written like the worst of the test files: QSettings is taken from Qt before the program is imported, and a child is started."""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, QStandardPaths  # noqa: E402

import kiasecut  # noqa: E402,F401
from kiasedesign import prefs  # noqa: E402

SETTINGS = (("KiaseCut", "KiaseCut"), prefs.OWN, ("KiaseCut", "KiaseLive"), ("tesetoa", "tesetoa"))
CHILD = ("import kiasecut; from PySide6.QtCore import QSettings; "
         "print('PLACE child', QSettings('KiaseCut', 'KiaseCut').fileName())")


def say():
    for pair in SETTINGS:
        print("PLACE", "/".join(pair), QSettings(*pair).fileName(), flush=True)
    print("PLACE prefs.own", prefs.own().fileName(), flush=True)
    print("PLACE documents", QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation), flush=True)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    subprocess.run([sys.executable, "-c", CHILD], cwd=root, timeout=60, check=True)


say()
