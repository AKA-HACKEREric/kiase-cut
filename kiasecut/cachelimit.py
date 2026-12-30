"""The size of the caches on disk (設定 > 緩存大小上限): what is kept for speed (a long clip's decoded sound, waveform peaks,
proxy pictures and videos, rendered text) is made again when it is needed, so the least recently used goes when the caches
are over the limit - or when the disk has no room for what is about to be written.

Only whole files of the folders named in KINDS are ever removed, and only of those in a project's cache folder (緩存位置 can be a
folder with the user's own files in it, which may have an "audio" of their own), never one that is being written or was used a moment ago
(unless the disk is full)."""
import os
import re
import shutil
import threading
import time

from . import sysmem
from .i18n import tr

KINDS = ("audio", "peaks", "proxy", "text", "frames")        # (folders of a project's cache that are only copies of what can be made again)
DEFAULT_GB = 10
RECENT_S = 600                                      # not removed for the limit when used in the last ten minutes (the project being worked on)
EVERY_S = 60                                        # the limit is looked at no more often than this
MARGIN = 1 << 30                                    # a disk is "full" when a write would leave less than this
_PROJECT = re.compile(r"[0-9a-f]{16}")              # a project's folder in a cache base (workspace.cache_id)
_UNSAVED = re.compile(r"[0-9a-f]{10}")              # an unsaved project's, in unsaved/ (MainWindow.cache_dir)
_FAMILY = re.compile(r"^(video-[0-9a-f]+)")         # a proxy video, its parts and its notes are one thing

limit_bytes = DEFAULT_GB << 30                      # 0: no limit (set from 設定 by the window)
say = None                                          # called with a message to show (from any thread) when the disk had no room
_lock = threading.Lock()
_last = 0.0


def top_of(cache_dir):
    """The folder that holds this project's cache and the other projects' (what the limit counts)."""
    cache_dir = os.path.abspath(cache_dir)
    name = os.path.basename(cache_dir)
    parent = os.path.dirname(cache_dir)
    if name == "Cache":                              # (in the project: its own)
        return cache_dir
    if os.path.basename(parent) == "unsaved":
        return os.path.dirname(parent)
    return parent


def _is_own(cache_dir):
    """Whether cache_dir is a project's own Cache/ (its top_of: the kinds are right in it), not a folder in a cache base."""
    return top_of(cache_dir) == os.path.abspath(cache_dir)


def _named(folder, pattern):
    """The folders in folder whose whole name is as pattern."""
    try:
        with os.scandir(folder) as it:
            return [e.path for e in it if pattern.fullmatch(e.name) and e.is_dir(follow_symlinks=False)]
    except OSError:                                  # (not there, or not to be read: nothing of it can go)
        return []


def _kind_dirs(top, own):
    """The folders of KINDS under top, only where the program makes them: in top itself when it is a project's own Cache/, else
    in <project>/ and unsaved/<key>/. Nothing else in top is looked through (it can be a whole disk of the user's)."""
    homes = [top] if own else _named(top, _PROJECT) + _named(os.path.join(top, "unsaved"), _UNSAVED)
    dirs = [os.path.join(home, kind) for home in homes for kind in KINDS]
    return [d for d in dirs if not os.path.islink(d)]


def _units(top, busy=(), own=False):
    """[(last used, size, [files])] of what can go: each file of KINDS (a proxy video with its parts and notes as one)."""
    units = {}
    for dirpath, _dirs, files in (step for d in _kind_dirs(top, own) for step in os.walk(d)):
        for name in files:
            path = os.path.join(dirpath, name)
            if name.endswith(".part") or path in busy:
                continue
            m = _FAMILY.match(name)
            key = os.path.join(dirpath, m.group(1)) if m else path
            try:
                st = os.stat(path)
            except OSError:
                continue
            u = units.setdefault(key, [0.0, 0, []])
            u[0], u[1] = max(u[0], st.st_mtime), u[1] + st.st_size
            u[2].append(path)
    return [tuple(u) for u in units.values()]


def _unfinished(path):
    """Whether this cache file is a sound still being filled (audiomix: its header says no samples yet)."""
    if not path.endswith(".npy"):
        return False
    from . import audiomix
    return not audiomix._samples_in(path)


def total(top, own=False):
    return sum(u[1] for u in _units(top, own=own))


def free_up(top, need, busy=(), spare_recent=True, own=False):
    """Remove least recently used files until the caches under top take at most need bytes less than they do (or, with
    spare_recent, until that much is gone or only what was used lately is left). own: top is a project's own Cache/. The bytes freed."""
    now = time.time()
    freed = 0
    for used, size, files in sorted(_units(top, busy, own)):
        if freed >= need:
            break
        if spare_recent and now - used < RECENT_S:
            continue
        if any(_unfinished(f) for f in files if f.endswith(".npy")) and now - used < 120:
            continue
        gone = 0
        for f in files:
            try:
                n = os.path.getsize(f)
                os.remove(f)
                gone += n
            except OSError:                          # (in use on Windows, or gone)
                pass
        freed += gone
    return freed


def trim(top, limit=None, own=False):
    """Bring the caches under top down to the limit. The bytes freed."""
    limit = limit_bytes if limit is None else limit
    if limit <= 0 or not os.path.isdir(top):
        return 0
    over = total(top, own) - limit
    return free_up(top, over, own=own) if over > 0 else 0


def maybe_trim(cache_dir, force=False):
    """trim() the caches around cache_dir in the background, when it is time for it."""
    global _last
    if limit_bytes <= 0:
        return
    with _lock:
        now = time.monotonic()
        if not force and now - _last < EVERY_S:
            return
        _last = now
    top, own = top_of(cache_dir), _is_own(cache_dir)
    threading.Thread(target=lambda: trim(top, own=own), daemon=True, name="cachelimit").start()


def make_room(cache_dir, need, warn=True):
    """Before writing need bytes into cache_dir: when the disk would be left with less than MARGIN, remove the least recently
    used cache files (of any project) for it. True when there is room (when there is not: said, see say, if warn)."""
    try:
        os.makedirs(cache_dir, exist_ok=True)
        free = shutil.disk_usage(cache_dir).free
    except OSError:
        return True                                  # (cannot tell: let the write find out)
    short = need + MARGIN - free
    if short > 0:
        free_up(top_of(cache_dir), short, spare_recent=False, own=_is_own(cache_dir))
        free = shutil.disk_usage(cache_dir).free
    if free >= need + (MARGIN >> 4):
        return True
    if warn and say is not None:
        say(tr("緩存放不下（硬碟剩 {v}，還需要 {need}）：這段聲音先沒有，可以到 設定 > 緩存位置 換一個大的磁碟，或清除專案緩存")
            .format(v=sysmem.gb(free), need=sysmem.gb(need)))
    return False
