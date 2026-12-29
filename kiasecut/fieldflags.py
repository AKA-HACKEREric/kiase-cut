"""Whether a video file that is not marked interlaced as a whole has pictures that are (framecount.mixed: it may): a recording that goes from
one programme to another, a file that says so on each picture alone.

Its pictures come right without this being known: the filter that takes the comb away leaves the others as they are (framecount.uncomb). It is
asked for what a file without any need not give up - a card's decoder, a jump by the MLT engine, the proxy it has - and for whether 不去交錯 is
offered. The key frames are decoded for it, without the parts of that which only the picture needs, up to the first one that is flagged, in the
background (6 min of 1080p: 10 s of one core for H.264, 3 s for MPEG-2), and the answer is kept with the preview proxies."""
import atexit
import json
import os
import shutil
import subprocess
import sys
import threading

from . import proxies, upright
from .build import find_ffprobe

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOW_PRIORITY = getattr(subprocess, "IDLE_PRIORITY_CLASS", 0)
MOST_S = 1800                 # a file is looked through for no longer than this

_lock = threading.Lock()
_known = {}                   # (path, its size and date) -> whether it has such pictures
_queue = []                   # [(path, its size and date, folder)] to be looked through
_running = [False]
_child = [None]               # the ffprobe at work


def _file(folder, path):
    try:
        return os.path.join(folder, f"fields-{proxies.key(path)}.json") if folder else None
    except OSError:
        return None


def look(path):
    """Whether a key frame of the file is flagged interlaced; None: it could not be found out."""
    cmd = [find_ffprobe(), "-v", "error", "-threads", "1", "-skip_frame", "nokey", "-skip_idct", "all", "-skip_loop_filter", "all", "-select_streams", "v:0",
           "-show_entries", "frame=interlaced_frame", "-of", "csv=p=0", path]
    if shutil.which("nice"):
        cmd = ["nice", "-n", "15"] + cmd
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW | LOW_PRIORITY)
    except (OSError, TypeError):                             # (TypeError: there is no ffprobe)
        return None
    _child[0] = proc
    over = threading.Timer(MOST_S, proc.kill)
    over.daemon = True
    over.start()
    seen = 0
    try:
        for line in proc.stdout:
            flag = line.partition(b",")[0].strip()           # (6.1 puts a comma after some: proxies.key_frame_gap)
            if flag == b"1":
                return True
            seen += flag == b"0"
        return False if proc.wait() == 0 and seen else None
    finally:
        over.cancel()
        proc.kill()
        proc.stdout.close()
        proc.wait()
        _child[0] = None


@atexit.register
def _stop():
    proc = _child[0]
    if proc is not None:
        proc.kill()


def _load(keep):
    try:
        with open(keep, encoding="utf-8") as fh:
            got = json.load(fh)["flagged"]
        return got if isinstance(got, bool) else None
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _save(keep, got):
    try:
        os.makedirs(os.path.dirname(keep), exist_ok=True)
        with open(keep + ".part", "w", encoding="utf-8") as fh:
            json.dump({"flagged": got}, fh)
        os.replace(keep + ".part", keep)
    except OSError as exc:
        print(f"kiasecut: {keep}: {exc}", file=sys.stderr)       # (it is found out again the next time)


def _work():
    while True:
        with _lock:
            if not _queue:
                _running[0] = False
                return
            path, stamp, folder = _queue[0]
        keep = _file(folder, path)
        got = _load(keep) if keep else None
        if got is None:
            got = look(path)
            if got is None:                                  # (taken for one that has some: slower, but right for either)
                print(f"kiasecut: {path}: whether it has interlaced pictures could not be found out", file=sys.stderr)
                got = True
            elif keep and upright.stamp(path) == stamp:
                _save(keep, got)
        with _lock:
            _known[path, stamp] = got
            _queue.pop(0)


def flagged(path, folder=None):
    """Whether the file has pictures flagged interlaced, or None while that is not known: it is being found out, in the background (folder:
    where the answer is kept between runs)."""
    stamp = upright.stamp(path)
    with _lock:
        if (path, stamp) in _known:
            return _known[path, stamp]
        if not any(q[:2] == (path, stamp) for q in _queue):
            _queue.append((path, stamp, folder))
        if not _running[0]:
            _running[0] = True
            threading.Thread(target=_work, name="field-flags", daemon=True).start()
    return None


def busy():
    with _lock:
        return _running[0]
