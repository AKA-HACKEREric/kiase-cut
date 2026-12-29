"""Whether a video file that is not marked interlaced as a whole has pictures that are (framecount.mixed: it may): a recording that goes from
one programme to another, a file that says so on each picture alone.

Its pictures come right without this being known: the filter that takes the comb away leaves the others as they are (framecount.uncomb). It is
asked for what a file without any need not give up - a card's decoder, a jump by the MLT engine, the proxy it has - and for whether 不去交錯 is
offered. The key frames are decoded for it, without the parts of that which only the picture needs, up to the first one that is flagged, in the
background (6 min of 1080p: 10 s of one core for H.264, 3 s for MPEG-2), and the answer is kept with the preview proxies.

A file that somebody is still writing (a recording, a copy, a download) is another one every moment. It is looked through once nobody has written to
it for a while (QUIET_S); if it changes meanwhile that is given up, and the next time it has to rest for twice as long.

As with the proxies, nothing is done while the preview plays or a video is exported (proxies.attend)."""
import atexit
import json
import os
import re
import subprocess
import sys
import threading
import time

from . import proxies, upright
from .build import find_ffmpeg

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOW_PRIORITY = getattr(subprocess, "IDLE_PRIORITY_CLASS", 0)
SILENT_S = 60                 # a file is given up when no key frame came of it for so long: others wait
QUIET_S = 2.0                 # a file is left alone until it has been the same for so long ...
QUIET_MOST_S = 60.0           # ... or, after it changed while it was looked through, longer, up to this
TICK_S = 0.05

_lock = threading.Lock()
_known = {}                   # (path, its size and date) -> whether it has such pictures
_queue = []                   # the Jobs, one for each path
_running = [False]
_child = [None]               # the ffmpeg at work
_closed = threading.Event()   # the program ends


class Job:
    """A file to be looked through."""

    def __init__(self, path, stamp, folder, stops=0):
        self.path, self.stamp, self.folder = path, stamp, folder             # (stamp: its size and date, as it was last seen)
        self.since = time.monotonic()                    # when that was seen first
        self.stops = stops                               # so often it changed while it was looked through
        self.asked = False                               # an earlier run's answer was looked for

    def now(self, stamp):
        """It is this one now."""
        if stamp != self.stamp:
            self.stamp, self.since, self.asked = stamp, time.monotonic(), False

    def rest(self):
        """How long it has to be the same (seconds)."""
        return min(QUIET_S * 2 ** min(self.stops, 16), QUIET_MOST_S)

    def quiet(self):
        """Whether nobody writes to it: by the file's own date, or because nothing changed for as long as it has been looked at."""
        return max(time.time() - self.stamp[1] / 1e9, time.monotonic() - self.since) >= self.rest()

    def kept(self):
        """What an earlier run found out, or None."""
        self.asked = True
        keep = _file(self.folder, self.path)
        return _load(keep) if keep else None


def _file(folder, path):
    try:
        return os.path.join(folder, f"fields-{proxies.key(path)}.json") if folder else None
    except OSError:
        return None


def look(path, changed=lambda: False):
    """Whether a key frame of the file is flagged interlaced; None: it could not be found out. changed(): asked now and then; when it answers True
    that is given up."""
    # (ffprobe would say it too, but in one go every few thousand key frames: ffmpeg says each as it comes)
    cmd = [find_ffmpeg(), "-hide_banner", "-nostdin", "-nostats", "-threads", "1", "-skip_frame", "nokey", "-skip_idct", "all", "-skip_loop_filter", "all", "-i", path,
           "-map", "0:v:0", "-vf", "showinfo=checksum=0", "-fps_mode", "passthrough", "-f", "null", "-"]
    try:
        proc = subprocess.Popen(proxies.quietly(cmd), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=NO_WINDOW | LOW_PRIORITY)
    except (OSError, TypeError):                             # (TypeError: there is no ffmpeg)
        return None
    _child[0] = proc
    seen, heard = [0, 0], [time.monotonic()]                 # key frames without the flag, with it; when the last one came

    def listen():
        for line in proc.stderr:
            said = re.search(rb"showinfo.* n: *\d+ .* i:([PTB]) ", line)
            if said:
                seen[said[1] != b"P"] += 1
                heard[0] = time.monotonic()

    def over(stopped):
        now = time.monotonic()
        if stopped:
            heard[0] = now                                   # (it could not say anything)
        return seen[1] or _closed.is_set() or changed() or now - heard[0] > SILENT_S

    ears = threading.Thread(target=listen, name="field-flags-words", daemon=True)
    ears.start()
    try:
        code = proxies.attend(proc, over)
        ears.join()
        return True if seen[1] else False if code == 0 and seen[0] else None
    finally:
        proc.kill()
        proc.wait()
        ears.join()
        proc.stderr.close()
        _child[0] = None


@atexit.register
def close():
    """The program ends: what is being looked through is let go of, and nothing is said about it."""
    _closed.set()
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


def _settle(job, stamp, got):
    """The file as it was with that stamp has such pictures, or not."""
    with _lock:
        _known[job.path, stamp] = got
        if job.stamp == stamp:
            _queue.remove(job)


def _next():
    """The Job to do now, or None: there is none, or each has to wait. Those an earlier run knew are settled on the way, and what is not there
    any more is let go: it is asked about again when it is."""
    ready = None
    with _lock:
        jobs = list(_queue)
    for job in jobs:
        stamp = upright.stamp(job.path)
        with _lock:
            if stamp is None:
                _queue.remove(job)
                continue
            job.now(stamp)
        if not job.asked:
            got = job.kept()
            if got is not None and upright.stamp(job.path) == stamp:
                _settle(job, stamp, got)
                continue
        if ready is None and job.quiet():
            ready = job
    return ready


def _work():
    while True:
        with _lock:
            if not _queue or _closed.is_set():
                _running[0] = False
                return
        job = _next()
        if job is None or not proxies._resting():
            time.sleep(TICK_S)
            continue
        stamp = job.stamp
        got = look(job.path, lambda: upright.stamp(job.path) != stamp)
        if _closed.is_set():
            continue
        if upright.stamp(job.path) != stamp:                 # (it was not the same file all the time: nothing is known of either)
            job.stops += 1
            continue
        if got is None:                                      # (taken for one that has some: slower, but right for either)
            print(f"kiasecut: {job.path}: whether it has interlaced pictures could not be found out", file=sys.stderr)
        elif keep := _file(job.folder, job.path):
            _save(keep, got)
        _settle(job, stamp, got is not False)


def flagged(path, folder=None):
    """Whether the file has pictures flagged interlaced, or None while that is not known: it is being found out, in the background (folder:
    where the answer is kept between runs)."""
    stamp = upright.stamp(path)
    with _lock:
        if (path, stamp) in _known:
            return _known[path, stamp]
        if stamp is None:
            return None
        job = next((j for j in _queue if j.path == path), None)
        if job is None:
            _queue.append(Job(path, stamp, folder))
        else:
            job.now(stamp)
        if not _running[0] and not _closed.is_set():
            _running[0] = True
            threading.Thread(target=_work, name="field-flags", daemon=True).start()
    return None


def busy():
    with _lock:
        return _running[0]
