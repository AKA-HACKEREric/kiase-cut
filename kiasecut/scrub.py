"""Dragging over a long-GOP video: where its key frames are, and the pictures already decoded.

Showing one frame of a camera's or a phone's file means decoding from the key frame before it - up to seconds of pictures
for one (a 4K HEVC with a key frame every 4 s: 150 ms on average from the engine, 2 s at worst). While the playhead, a clip or
a number is dragged the preview therefore shows the key frame before the frame asked for - one picture to decode - and the
frame itself once the drag rests (ui/player.py; videoreader.Readers.scrub). Where there is a preview proxy the frame itself is
quick and is shown.

Key frames (times()): read from the file's packets in the background (ffprobe, no decoding: 0.7 s for 5 min of 1080p), kept in
memory and, with a folder to keep them in (the preview proxies' folder), on disk under the file's proxies.key - a file that
changed is read again. The same packets tell whether the file's rate varies anywhere in it (varies()).

Where a stream begins (begin()): an MPEG-TS or MPEG-PS has no list of its key frames, and ffmpeg has to be told where one is.

Kept pictures (Kept): source pictures at the size the preview reads them - the key frames shown while dragging and the frames
decoded for a stopped playhead - so that dragging back and forth over the same stretch decodes nothing again. Apart from the
RAM preview (framecache.py), which keeps frames as they are composited, but out of the same share of memory: the player gives
this a part of that limit and the RAM preview the rest.
"""
import bisect
import collections
import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time

from . import proxies
from .build import find_ffprobe
from .framecount import irregular, unlisted

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
US = 1_000_000

_lock = threading.Lock()
_times = {}                   # path -> sorted key frame times in microseconds / None (could not be read)
_varies = {}                  # (path, its size and date) -> whether its rate varies: varies()
_begins = {}                  # path -> (its size and date, [(from, to, [(time, decoding time)] of the key frames there)]): begin()
_late = {}                    # path -> (its size and date, when: time.monotonic()) of the files begin() got no answer about
_queue = []                   # [(path, folder, its rate or None: only the key frames are asked for, whether its container lists none)] to be read
_pending = set()              # (path, whether its rate is asked about too): asked for and not read yet
_running = [False]


def _file(folder, path):
    try:
        return os.path.join(folder, f"keys-{proxies.key(path)}.json") if folder else None
    except OSError:
        return None


def _packets(path, span=None, idle=False, wait=600):
    """([(time, flags, decoding time)] of the packets of the file's picture stream, in the order they are in the file; ffprobe's name of its
    container). Times are as ffmpeg's -ss takes them: microseconds from the file's start, each rounded up from the packet's own time - a time
    just under it would have ffmpeg start from the key frame before, and decode a whole GOP for the same picture. flags: ffprobe's ("K..": a key frame, ".D.": not to be shown).
    span: only from the key frame at or before one time (as far as the file can be searched) to another, in seconds as the file itself
    counts them. idle: leave the processor to others. wait: seconds, at most. A time is None where the file has none for that packet (MPEG-PS, AVI). (None, ""):
    ffprobe could not."""
    cmd = [find_ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts,dts,flags:stream=time_base:format=format_name,start_time",
           "-of", "csv=p=1", *(["-read_intervals", "%.6f%%%.6f" % span] if span else []), path]
    if idle and shutil.which("nice"):
        cmd = ["nice", "-n", "15"] + cmd
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=wait, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError, TypeError):
        return None, ""
    ticks, num, den, start, container = [], 1, 0, 0, ""         # (the unit of time comes after the packets: without it, ffprobe was ended half way)
    for line in r.stdout.splitlines():
        kind, _, rest = line.partition(",")
        try:
            if kind == "packet":
                pts, dts, flags = rest.split(",")[:3]        # (fewer: the last line, cut off where ffprobe was ended)
                ticks.append((*(None if t == "N/A" else int(t) for t in (pts, dts)), flags))
            elif kind == "stream":
                n, _, d = rest.partition(",")[0].partition("/")          # (6.1 puts a comma after a turned file's: proxies.key_frame_gap)
                num, den = int(n), int(d)
            elif kind == "format":
                container, _, began = rest.rpartition(",")
                start = round(float(began) * US)
        except ValueError:
            pass
    if den <= 0:
        return None, ""
    us = lambda t: None if t is None else max(0, -((-t * num * US) // den) - start)
    return [(us(t), flags, us(dts)) for t, dts, flags in ticks], container


def read(path, rate=None):
    """(the times of the key frames of the file's picture stream, in order (_packets), or None: ffprobe could not; whether the pictures of the
    file are not `rate` a second all through, None without one). A file that could not be read is taken for one that varies: what follows
    from that is slower, but right for either. One that does not give every picture a time tells nothing: not varying, as its first ones said."""
    return _read(path, rate)[:2]


def _read(path, rate=None):
    """read(), and begin()'s key frames of a file whose container does not list them (else None), which it knows from now on."""
    stamp, (got, container) = _stamp(path), _packets(path, idle=True)
    begins = _seekable(got) if got and unlisted(container) else None
    if begins is not None:
        _know_all(path, stamp, begins)
    keys = sorted({us for us, flags, _dts in got or () if us is not None and flags.startswith("K")}) or None
    if rate is None:
        return keys, None, begins
    shown = [us for us, flags, _dts in got or () if "D" not in flags]
    return keys, not shown or (None not in shown and irregular([us / US for us in shown], rate)), begins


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
        got = [(t, flags) for t, flags, _dts in _packets(path, span)[0] or () if t is not None and "D" not in flags]
        if got and max(got)[0] >= us + (LAST_S - 1) * US:
            return None
        keys = [t for t, flags in got if flags.startswith("K")]
        if keys:
            return max(got)[0], max(keys)
        if since <= 0:
            return None
        back = max(2 * US, back * 2)


def over(path, us, start=0):
    """Whether source time us is after the file's last picture, by its packets near it. (last() says nothing of an MPEG-TS whose only key frame is
    its first packet: ffprobe, sent to the time that one has, begins after it.)"""
    back = 2 * US
    while True:
        since = max(0, us - back)
        got = [t for t, _flags, _dts in _packets(path, ((since + start) / US, (us + start) / US + LAST_S))[0] or () if t is not None]
        if got or since <= 0:
            return bool(got) and max(got) < us
        back *= 2


LOOK_S = 3.0                  # begin() looks for a key frame this far before the place first
FRONT_S = 0.5                 # up to here a file is read from its beginning: that is as quick as looking
LOOK_WAIT_S = 10.0            # ... and waits no longer than this for an answer: a picture is waited for
LATE_S = 60.0                 # a file that gave none is not asked again for so long: every cut of an export would wait
SPANS = 64                    # so many places of a file are kept
BEGINS_BYTES = 16 << 20       # what is known of all files together takes no more than this ...
KEY_BYTES = 128               # ... a key frame (two numbers) being so many bytes


def _seekable(packets):
    """[(time, decoding time)] of the key frames among all of a file's packets, in order, for begin(). None at all where a key frame is shown
    before one that comes earlier in the file: a place cannot be searched for by its time then. (None: there is no key frame.)"""
    keys = [(t, dts) for t, flags, dts in packets if flags.startswith("K") and t is not None and dts is not None]
    if not keys:
        return None
    return [] if any(b[0] < a[0] for a, b in zip(keys, keys[1:])) else sorted(keys)


def _know(path, stamp, since, to, keys):
    """begin() knows from now on that keys are all the key frames from since to `to` (math.inf: all of the file's; none: it is read from the
    beginning for every place)."""
    with _lock:
        known = _begins.pop(path, None)
        if known is None or known[0] != stamp:
            known = (stamp, [])
        _begins[path] = known                                # (the one asked about last is the last)
        if to == math.inf:
            known[1][:] = [(since, to, keys)]
        elif not any(end == math.inf for _since, end, _keys in known[1]):        # (else more is known than these)
            known[1].insert(0, (since, to, keys))
            del known[1][SPANS:]
        # (of a file whose times go back nothing is let go: it takes no room, and would not be found out again)
        big = {p: n for p, (_stamp, spans) in _begins.items() if (n := sum(len(ks) for _s, _t, ks in spans) * KEY_BYTES)}
        total = sum(big.values())
        for p, n in big.items():
            if total <= BEGINS_BYTES:
                break
            if p != path:
                del _begins[p]
                total -= n


def _know_all(path, stamp, keys):
    if not keys:
        print(f"kiasecut: {path}: its times go back on the way (recordings put one after the other?). It is read from the beginning for every "
              "place in it, and what has a time that was there before is left out", file=sys.stderr)
    _know(path, stamp, 0, math.inf, keys)


def begin(path, us, start=0):
    """Where ffmpeg is to be sent (-ss) in a file whose container does not list its key frames (framecount.unlisted) for its pictures from
    source time us on: the decoding time of the last key frame that is shown at or before us - that is what such a file is searched by, and
    from there on that key frame is read whole. 0: from the beginning, also when nothing can be found out: slow in a long file, but
    right. start: the time the file itself begins at. Known once the file has been read for its key frames (times(), varies()), in this run
    or an earlier one; until then the packets before us are looked at (60 ms), once for each place."""
    if us <= FRONT_S * US:
        return 0
    stamp, back = _stamp(path), LOOK_S * US
    with _lock:
        known = _begins.get(path)
        if known is not None:
            _begins[path] = _begins.pop(path)                # (the one asked about last is the last to go: _know)
        for since, to, keys in known[1] if known is not None and known[0] == stamp else ():
            if since <= us <= to:
                i = bisect.bisect_right(keys, (us, math.inf)) - 1
                return keys[i][1] if i >= 0 else 0
        late = _late.get(path)
        if late is not None and late[0] == stamp and time.monotonic() - late[1] < LATE_S:
            return 0
    while True:
        since = max(0, us - back)
        got, _container = _packets(path, ((since + start) / US, (us + start) / US + 0.001), wait=LOOK_WAIT_S)      # (up to the packet at us, that one too)
        if got is None:
            print(f"kiasecut: {path}: where its key frames are could not be found out; it is read from the beginning", file=sys.stderr)
            with _lock:
                _late[path] = stamp, time.monotonic()
            return 0
        keys = sorted((t, dts) for t, flags, dts in got if flags.startswith("K") and t is not None and dts is not None and t <= us)
        if keys:
            _know(path, stamp, since if since <= 0 else keys[0][0], us, keys)
            return keys[-1][1]
        if since <= 0:
            return 0
        back *= 4


def _load(keep, unlisted_):
    """(the key frames' times, whether the rate varies, begin()'s key frames) kept in the file by an earlier run; None for what is not there -
    and nothing at all of a file whose container lists none, kept before begin()'s were with it: that is read again."""
    try:
        with open(keep, encoding="utf-8") as fh:
            said = json.load(fh)
        varied = begins = None
        if isinstance(said, dict):                           # (before varies() there were only the times in it)
            varied = said["varies"]
            if unlisted_:
                begins = [(int(t), int(dts)) for t, dts in said["begins"]]
            said = said["keys"]
        return [int(t) for t in said], varied, begins
    except (OSError, ValueError, TypeError, KeyError, OverflowError):         # (OverflowError: an Infinity in it)
        return None, None, None


def _work():
    while True:
        with _lock:
            if not _queue:
                _running[0] = False
                return
            path, folder, rate, unlisted_ = _queue.pop(0)
        keep, stamp = _file(folder, path), _stamp(path)
        got = varied = begins = None
        if keep:
            got, varied, begins = _load(keep, unlisted_)
        if begins is not None:
            _know_all(path, stamp, begins)
        if got is None or (rate is not None and varied is None) or (unlisted_ and begins is None):
            got, varied, begins = _read(path, rate)
            if got and keep:
                said = {"keys": got, "varies": varied, "begins": begins} if unlisted_ else got if varied is None else {"keys": got, "varies": varied}
                try:
                    os.makedirs(os.path.dirname(keep), exist_ok=True)
                    with open(keep + ".part", "w", encoding="utf-8") as fh:
                        json.dump(said, fh)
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


def _ask(path, folder, rate=None, unlisted_=False):
    """Have the file read in the background (_lock is held)."""
    if (path, rate is not None) not in _pending:
        _pending.add((path, rate is not None))
        _queue.append((path, folder, rate, unlisted_))
    if not _running[0]:
        _running[0] = True
        threading.Thread(target=_work, name="key-frames", daemon=True).start()


def times(path, folder=None, unlisted_=False):
    """The file's key frame times (microseconds, in order), or None while they are not known: they are read in the background
    the first time they are asked for (folder: where they are kept between runs; unlisted_: videoreader.info's word on
    the file's container)."""
    with _lock:
        if path in _times:
            return _times[path]
        _ask(path, folder, None, unlisted_)
    return None


def varies(path, rate, folder=None, unlisted_=False):
    """Whether the file's pictures are not `rate` a second all through it (framecount.irregular), or None while that is not known: all of its
    packets are read for it, in the background, with the key frames' times."""
    stamp = _stamp(path)
    with _lock:
        if (path, stamp) not in _varies:
            _ask(path, folder, rate, unlisted_)
            return None
        return _varies[path, stamp]


def before(path, us, folder=None, unlisted_=False):
    """The time of the key frame at or before source time us (the first one for a time before it), or None while the file's key
    frames are not known."""
    ts = times(path, folder, unlisted_)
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
