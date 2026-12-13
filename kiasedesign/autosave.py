"""KiaseDesign's autosave and recovery after it ended unexpectedly - KiaseCut's (kiasecut/recovery.py), for several tabs.

Every few minutes (KiaseCut's 設定 > 自動存檔間隔) each tab with unsaved changes is written to the autosave folder - beside
KiaseCut's, <KiaseCut root folder>/auto-save-design - as "<tab> <date time>.kdesign" (one, the newest, per tab); the files
themselves are left alone. This program's session file there (recovery.py's session-<pid>.json) lists them:
{"tabs": [{"title", "path" (its file, or None), "free" (a Lunacy file's tab), "autosave"}]}. Closing normally removes it;
one left behind by a program no longer running is offered back at the next start (crashed()).

recovery.begin also starts this program's crash report (crashreport.py: <root>/crashReport, as KiaseCut's) and the hooks
that keep an exception nobody caught.
"""
import datetime
import os
import re

from PySide6.QtCore import QSettings

from kiasecut import recovery

from . import kdesign, prefs

SUBDIR = "auto-save-design"


def settings():
    return QSettings(*prefs.SETTINGS)


def folder():
    """The autosave folder: beside KiaseCut's, in its root folder (設定 > 根資料夾)."""
    return os.path.join(prefs.app_root(settings()), SUBDIR).replace("\\", "/")


def minutes():
    """How often (KiaseCut's 自動存檔間隔)."""
    try:
        return max(1, int(settings().value("autosave_min", 5)))
    except (TypeError, ValueError):
        return 5


def limit():
    """How many autosave files are kept (KiaseCut's 自動存檔上限)."""
    try:
        return max(1, int(settings().value("autosave_limit", recovery.LIMIT)))
    except (TypeError, ValueError):
        return recovery.LIMIT


def begin(where):
    """This program has started: its session file (no tab to bring back yet), crash.log, its crash report."""
    recovery.begin(where)
    recovery.note(where, tabs=[])


def end(where):
    """Closed normally: nothing to bring back."""
    recovery.end(where)


def _stem(title):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", title or "未命名").strip() or "未命名"


def write(where, doc):
    """Doc (window.Document) written to a new autosave file; its path."""
    os.makedirs(where, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H-%M-%S")
    path = os.path.join(where, f"{_stem(doc.title)} {stamp}{kdesign.EXT}").replace("\\", "/")
    n = 2
    while os.path.exists(path):
        path = os.path.join(where, f"{_stem(doc.title)} {stamp} {n}{kdesign.EXT}").replace("\\", "/")
        n += 1
    kdesign.write(path, doc.session.root, None if doc.free else doc.kept, preview=False, missing=[])
    return path


def note(where, tabs):
    """The session file's tabs: [{"title", "path", "free", "autosave"}] - the tabs with unsaved changes."""
    recovery.note(where, tabs=tabs, autosave=tabs[0]["autosave"] if tabs else None)


def crashed(where):
    """Sessions of programs that ended without closing and left unsaved tabs behind: [(session file, [tab])], the newest
    first. Those that left nothing are forgotten."""
    out = []
    for p, data in recovery.sessions(where):
        if recovery.alive(int(data["pid"])):
            continue
        tabs = [t for t in data.get("tabs") or [] if isinstance(t, dict) and t.get("autosave") and os.path.isfile(t["autosave"])]
        if tabs:
            out.append((p, tabs))
        else:
            recovery.forget(p)
    return sorted(out, key=lambda s: max(os.path.getmtime(t["autosave"]) for t in s[1]), reverse=True)


def files(where):
    """The autosave files, newest first."""
    try:
        names = [n for n in os.listdir(where) if n.endswith(kdesign.EXT)]
    except OSError:
        return []
    paths = [os.path.join(where, n).replace("\\", "/") for n in names]
    return sorted(paths, key=os.path.getmtime, reverse=True)


def prune(where, keep_n):
    """Keep the newest keep_n autosaves - and every one a session may still need."""
    keep = set()
    for _p, data in recovery.sessions(where):
        for t in data.get("tabs") or []:
            if isinstance(t, dict) and t.get("autosave"):
                keep.add(os.path.abspath(t["autosave"]))
    for path in files(where)[max(1, int(keep_n)):]:
        if os.path.abspath(path) not in keep:
            try:
                os.remove(path)
            except OSError:
                pass
