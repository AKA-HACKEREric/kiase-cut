"""Dragging over a long-GOP video: where its key frames are, and the pictures already decoded.

Showing one frame of a camera's or a phone's file means decoding from the key frame before it - up to seconds of pictures
for one (a 4K HEVC with a key frame every 4 s: 150 ms on average from the engine, 2 s at worst). While the playhead, a clip or
a number is dragged the preview therefore shows the key frame before the frame asked for - one picture to decode - and the
frame itself once the drag rests (ui/player.py; videoreader.Readers.scrub). Where there is a preview proxy the frame itself is
quick and is shown.

Key frames (times()): read from the file's packets in the background (ffprobe, no decoding: 0.7 s for 5 min of 1080p), kept in
memory and, with a folder to keep them in (the preview proxies' folder), on disk under the file's proxies.key - a file that
changed is read again. The same packets tell whether the file's rate varies anywhere in it (varies()).

Kept pictures (Kept): source pictures at the size the preview reads them - the key frames shown while dragging and the frames
decoded for a stopped playhead - so that dragging back and forth over the same stretch decodes nothing again. Apart from the
RAM preview (framecache.py), which keeps frames as they are composited, but out of the same share of memory: the player gives
this a part of that limit and the RAM preview the rest.
"""
import bisect
import collections
import json
import os
import shutil
import subprocess
import threading

from . import proxies
from .build import find_ffprobe
from .framecount import irregular

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
US = 1_000_000

_lock = threading.Lock()
_times = {}                   # path -> sorted key frame times in microseconds / None (could not be read)
_varies = {}                  # (path, its size and date) -> whether its rate varies: varies()
_queue = []                   # [(path, folder, its rate or None: only the key frames are asked for)] to be read
_pending = set()              # (path, whether its rate is asked about too): asked for and not read yet
_running = [False]


def _file(folder, path):
    try:
        return os.path.join(folder, f"keys-{proxies.key(path)}.json") if folder else None
    except OSError:
        return None


def _packets(path, span=None, idle=False):
    """[(time, flags)] of the packets of the file's picture stream, in the order they are in the file, times as ffmpeg's -ss takes them:
    microseconds from the file's start, each rounded up from the packet's own time - a time just under it would have ffmpeg start from
    the key frame before, and decode a whole GOP for the same picture. flags: ffprobe's ("K..": a key frame, ".D.": not to be shown).
    span: only from the key frame at or before one time (as far as the file can be searched) to another, in seconds as the file itself
    counts them. idle: leave the processor to others. A time is None where the file has none for that packet (MPEG-PS, AVI). None: ffprobe
    could not."""
    cmd = [find_ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts,flags:stream=time_base:format=start_time",
           "-of", "csv=p=1", *(["-read_intervals", "%.6f%%%.6f" % span] if span else []), path]
    if idle and shutil.which("nice"):
        cmd = ["nice", "-n", "15"] + cmd
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError, TypeError):
        return None
    ticks, num, den, start = [], 1, 0, 0                     # (the unit of time comes after the packets: without it, ffprobe was ended half way)
    for line in r.stdout.splitlines():
        kind, _, rest = line.partition(",")
        try:
            if kind == "packet":
                pts, _, flags = rest.partition(",")
                ticks.append((None if pts == "N/A" else int(pts), flags))
            elif kind == "stream":
                n, _, d = rest.partition(",")[0].partition("/")          # (6.1 puts a comma after a turned file's: proxies.key_frame_gap)
                num, den = int(n), int(d)
            elif kind == "format":
                start = round(float(rest) * US)
        except ValueError:
            pass
    if den <= 0:
        return None
    return [(None if t is None else max(0, -((-t * num * US) // den) - start), flags) for t, flags in ticks]


def read(path, rate=None):
    """(the times of the key frames of the file's picture stream, in order (_packets), or None: ffprobe could not; whether the pictures of the
    file are not `rate` a second all through, None without one). A file that could not be read is taken for one that varies: what follows
    from that is slower, but right for either. One that does not give every picture a time tells nothing: not varying, as its first ones said."""
    got = _packets(path, idle=True)
    keys = sorted({us for us, flags in got or () if us is not None and flags.startswith("K")}) or None
    if rate is None:
        return keys, None
    shown = [us for us, flags in got or () if "D" not in flags]
    return keys, not shown or (None not in shown and irregular([us / US for us in shown], rate))


LAST_S = 10.0                 # pictures this long after a place: it is not near the end of them


def last(path, us, start=0):
    """(the time of the file's last picture, the time of its last key frame), us being a time after or near it; None when the pictures go
    on for LAST_S after us, or there are none. start: the time the file itself begins at (videoreader.info). Only the packets from the
    key frame before us on are read (50 ms); in a file without a list of its key frames (MPEG-TS) the search may end among the sound
    after the last picture: from further back then, twice as far each time."""
    back = 0
    while True:
        since = max(0, us - back)
        span = ((since + start) / US, (us + start) / US + LAST_S)
        got = [(t, flags) for t, flags in _packets(path, span) or () if t is not None and "D" not in flags]
        if got and max(got)[0] >= us + (LAST_S - 1) * US:
            return None
        keys = [t for t, flags in got if flags.startswith("K")]
        if keys:
            return max(got)[0], max(keys)
        if since <= 0:
            return None
        back = max(2 * US, back * 2)


def _work():
    while True:
        with _lock:
            if not _queue:
                _running[0] = False
                return
            path, folder, rate = _queue.pop(0)
        keep, stamp = _file(folder, path), _stamp(path)
        got = varied = None
        if keep:
            try:
                with open(keep, encoding="utf-8") as fh:
                    said = json.load(fh)
                if isinstance(said, dict):                   # (before varies() there were only the times in it)
                    said, varied = said["keys"], said["varies"]
                got = [int(t) for t in said]
            except (OSError, ValueError, TypeError, KeyError):
                got = None
        if got is None or (rate is not None and varied is None):
            got, varied = read(path, rate)
            if got and keep:
                try:
                    os.makedirs(os.path.dirname(keep), exist_ok=True)
                    with open(keep + ".part", "w", encoding="utf-8") as fh:
                        json.dump(got if varied is None else {"keys": got, "varies": varied}, fh)
                    os.replace(keep + ".part", keep)
                except OSError:
                    pass
        with _lock:
            _times[path] = got
            if varied is not None:
                _varies[path, stamp] = varied
            _pending.discard((path, rate is not None))


def _stamp(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_size, st.st_mtime_ns


def _ask(path, folder, rate=None):
    """Have the file read in the background (_lock is held)."""
    if (path, rate is not None) not in _pending:
        _pending.add((path, rate is not None))
        _queue.append((path, folder, rate))
    if not _running[0]:
        _running[0] = True
        threading.Thread(target=_work, name="key-frames", daemon=True).start()


def times(path, folder=None):
    """The file's key frame times (microseconds, in order), or None while they are not known: they are read in the background
    the first time they are asked for (folder: where they are kept between runs)."""
    with _lock:
        if path in _times:
            return _times[path]
        _ask(path, folder)
    return None


def varies(path, rate, folder=None):
    """Whether the file's pictures are not `rate` a second all through it (framecount.irregular), or None while that is not known: all of its
    packets are read for it, in the background, with the key frames' times."""
    stamp = _stamp(path)
    with _lock:
        if (path, stamp) not in _varies:
            _ask(path, folder, rate)
            return None
        return _varies[path, stamp]


def before(path, us, folder=None):
    """The time of the key frame at or before source time us (the first one for a time before it), or None while the file's key
    frames are not known."""
    ts = times(path, folder)
    if not ts:
        return None
    return ts[max(0, bisect.bisect_right(ts, us) - 1)]


def busy():
    with _lock:
        return _running[0]


class Kept:
    """Source pictures by (file, size and kind, frame), the least recently used going first when they take more than `limit`
    bytes. A picture is a QImage or a videoreader.YuvImage."""

    def __init__(self, limit=0):
        self.limit = limit
        self.low_memory = None                        # () -> whether the system is short of memory: half of it goes then
        self.puts = 0
        self.bytes = 0
        self.pictures = collections.OrderedDict()     # (group, frame) -> (picture, its bytes)
        self.frames = {}                              # group -> the frames kept of it, in order

    @staticmethod
    def size_of(img):
        data = getattr(img, "data", None)
        return len(data) if data is not None else img.sizeInBytes()

    def set_limit(self, limit):
        self.limit = max(0, int(limit))
        self._trim()

    def _trim(self, to=None):
        to = self.limit if to is None else to
        while self.pictures and self.bytes > to:
            (group, frame), (_img, size) = self.pictures.popitem(last=False)
            self.bytes -= size
            frames = self.frames.get(group)
            if frames:
                i = bisect.bisect_left(frames, frame)
                if i < len(frames) and frames[i] == frame:
                    del frames[i]
                if not frames:
                    del self.frames[group]

    def put(self, group, frame, img):
        size = self.size_of(img)
        if size > self.limit:
            return
        key = (group, frame)
        old = self.pictures.pop(key, None)
        if old is not None:
            self.bytes -= old[1]
        else:
            bisect.insort(self.frames.setdefault(group, []), frame)
        self.pictures[key] = (img, size)
        self.bytes += size
        self._trim()
        self.puts += 1
        if self.low_memory is not None and self.puts % 16 == 0 and self.low_memory():
            self._trim(self.bytes // 2)                   # (as the RAM preview does: framecache.FrameCache.put)

    def get(self, group, frame):
        hit = self.pictures.get((group, frame))
        if hit is None:
            return None
        self.pictures.move_to_end((group, frame))
        return hit[0]

    def nearest(self, group, first, frame):
        """(the frame, its picture): the last one kept from `first` to `frame`, or None."""
        frames = self.frames.get(group)
        if not frames:
            return None
        i = bisect.bisect_right(frames, frame) - 1
        if i < 0 or frames[i] < first:
            return None
        return frames[i], self.get(group, frames[i])

    def clear(self):
        self.pictures.clear()
        self.frames.clear()
        self.bytes = 0
