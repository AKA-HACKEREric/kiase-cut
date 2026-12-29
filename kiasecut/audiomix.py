"""Preview audio: decode each sounding clip's source range once, mix per frame.

Follows the export rules (build.py / MLT): a clip plays source time source_start + t,
volume and fades apply as in build.Builder.audio, and an MP3's start_time (encoder delay)
shifts its sound later. A clip with a speed (project.speed) plays its source faster or slower
- resampled, so the pitch follows, as a tape would (with 保持音高, clip["keep_pitch"], it is
time-stretched once at its own pitch instead: stretch.stretch_all, stretch_curve) - and so does everything inside a compound
clip with a speed; a frozen clip (凍結幀) is silent. Decoding runs in a background thread; clips not decoded yet are
silent until they are.

A project that processes its sound (soundfx.used: effects, buses, sends, pans) is mixed by
soundgraph.Engine, which takes each clip's sound from mix_window here and sends it through.
"""
import errno
import hashlib
import math
import os
import re
import subprocess
import sys
import threading
import time

import numpy as np

from . import cachelimit, curves, normalize, project, soundfx, soundgraph, stretch, transitions
from .build import audio_stream, audio_streams, find_ffmpeg, media_start, sound_between, sound_info, sound_input, sound_scale

RATE, CHANNELS = 48000, 2
RETRY_S = 30.0                   # a file found to have no sound is tried again this long after (Mixer.failed)
US = 1_000_000


def Source_of(clip, start_us, win, rate):
    """The Source of a clip in a processed mix (its track's gain is the engine's fader)."""
    return Source(clip, start_us, win, 1.0, rate)


class Source:
    def __init__(self, clip, start_us, win, gain=1.0, rate=1.0):
        self.clip = clip
        self.gain = gain                      # track gains (and mute / solo) above it
        self.start_us = start_us              # clip start on the mixed timeline
        self.rate = rate                      # clip time per mixed time (compounds with a speed above it)
        self.win = win                        # (lo, hi) us where it may sound
        self.pcm = None                       # int16 [n, 2] once decoded (build.sound_scale: what it is to be multiplied by)
        self.offset = 0                       # samples of leading silence (encoder delay)
        self.xfade = None                     # 轉場: the fades it is under, in mixed time (transitions.fades_of), or None
        sp = project.speed(clip)
        self.pitched = bool(clip.get("keep_pitch")) and (abs(sp - 1.0) > 1e-9 or bool(clip.get("speed_curve")))

    def key(self):
        return key_of(self.clip)

    def dkey(self):
        """What its decoded sound is kept under: the source range, and with 保持音高 the speed it
        (or 曲線變速) it was stretched to (that sound is already at the clip's pace)."""
        c = self.clip
        if self.pitched and c.get("speed_curve"):
            return self.key() + ("curve", c["duration_us"], project.curve_window(c),
                                 tuple(map(tuple, c["speed_curve"]["points"])))
        return self.key() + (("pitch", project.speed(self.clip)) if self.pitched else ())


def key_of(c):
    """(file, first source us, source us decoded, sound stream): the source range clip c plays."""
    return (c["media"]["path"], c.get("source_start_us", 0), round(c["duration_us"] * project.speed(c)),
            audio_stream(c))


def scale_of(c):
    """What the decoded samples of clip c are to be multiplied by (build.sound_scale)."""
    return sound_scale(c["media"]["path"], audio_stream(c)) if c.get("media") else 1.0


def _prefix(key):
    """What the cache names of every range of a source start with: the file as it is now, and the sound stream."""
    path, _src, _dur, stream = key
    st, inf = os.stat(path), sound_info(path, stream)
    # (sound kept of these files by an earlier version was read from another place, without its gaps, or 5.1 turned down)
    again = ("by the file's times",) if inf["timed"] else ()
    again += ("folded",) if inf["channels"] > 2 else ()
    return hashlib.sha1(repr((path, st.st_size, st.st_mtime) + ((stream,) if stream else ()) + again).encode()).hexdigest()[:16]


def cache_path(cache_dir, key):
    """The file the decoded sound of a source range (key_of) is kept in."""
    return os.path.join(cache_dir, "audio", f"{_prefix(key)}_{key[1]}_{key[2]}.npy")


def _cut(lead, held, key):
    """Where (in samples) the sound of key begins in the sound decoded for the range held = (source us, us) of the
    same file and stream, or None when that does not hold all of it."""
    _path, src_us, dur_us, _stream = key
    a, b = max(src_us / US, lead), max(held[0] / US, lead)      # where each one's sound begins
    if a < b or a + dur_us / US > b + held[1] / US + 0.001:
        return None
    return round((a - b) * RATE)


def _kept(cache_dir, key):
    """[(source us, us)] of the ranges of key's source the cache folder holds."""
    start = _prefix(key) + "_"
    try:
        names = os.listdir(os.path.join(cache_dir, "audio"))
    except OSError:
        return []
    out = []
    for n in names:
        if n.startswith(start) and n.endswith(".npy"):
            try:
                src, dur = n[len(start):-4].split("_")
                if _samples_in(os.path.join(cache_dir, "audio", n)):        # (not one still being filled: its header says 0)
                    out.append((int(src), int(dur)))
            except ValueError:
                pass
    return out


_SHAPE = re.compile(rb"'shape': \((\d+),")


def _samples_in(path):
    """The samples an .npy file of sound says it holds (0: it is still being filled, or silent), None when unreadable."""
    try:
        with open(path, "rb") as fh:
            m = _SHAPE.search(fh.read(256))
    except OSError:
        return None
    return int(m.group(1)) if m else None


def covering(cache_dir, key):
    """A range key (key_of) of the cache folder whose sound holds all of key's (key itself when that is there),
    or None."""
    kept = _kept(cache_dir, key)
    if (key[1], key[2]) in kept:
        return key
    lead = media_start(key[0], key[3])
    for held in sorted(kept, key=lambda r: r[1]):                       # (the shortest that will do)
        if _cut(lead, held, key) is not None:
            return key[0], held[0], held[1], key[3]
    return None


NPY_HEADER = 128                                # (the header of the .npy files written here: a fixed size, filled in at the end)
RAM_MAX_US = 20 * 60 * US                       # a range this short may be kept in memory when the cache folder cannot be written
KEEP_IN_RAM_BYTES = 4 << 20                      # sound up to this size (20 s) is read into memory; longer sound is read from the cache file as needed


def _open_pcm(file):
    """The sound of a cache file: small ones in memory, others as a read-only map of the file - only the parts played are read,
    so a 3 hour recording is not 2 GB of memory."""
    pcm = np.load(file, mmap_mode="r")
    return np.array(pcm) if pcm.nbytes <= KEEP_IN_RAM_BYTES else pcm


def _npy_header(n):
    """The NPY_HEADER bytes of an .npy file of n samples of s16 stereo."""
    import struct
    head = ("{'descr': '<i2', 'fortran_order': False, 'shape': (%d, %d), }" % (n, CHANNELS)).ljust(NPY_HEADER - 11) + "\n"
    return b"\x93NUMPY\x01\x00" + struct.pack("<H", NPY_HEADER - 10) + head.encode("latin1")


def _decode_to_file(cmd, dest, timeout):
    """Run ffmpeg cmd (it writes s16le stereo to its stdout) into the .npy file dest, a piece at a time: the memory used is
    one piece, not the whole sound. Returns the samples written. Raises RuntimeError when ffmpeg failed with nothing."""
    import tempfile
    n = 0
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with tempfile.TemporaryFile() as err, open(dest, "wb") as out:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        late = []
        timer = threading.Timer(timeout, lambda: (late.append(1), proc.kill()))
        timer.start()
        try:
            out.write(b"\0" * NPY_HEADER)
            rest = b""
            while True:
                buf = proc.stdout.read(1 << 20)
                if not buf:
                    break
                buf = rest + buf
                keep = len(buf) // (2 * CHANNELS) * (2 * CHANNELS)
                out.write(buf[:keep])
                n += keep // (2 * CHANNELS)
                rest = buf[keep:]
            proc.wait()
        finally:
            timer.cancel()
            proc.stdout.close()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        if late:
            raise RuntimeError("ffmpeg timed out")
        if proc.returncode != 0 and not n:
            err.seek(0)
            raise RuntimeError(err.read().decode(errors="replace")[-300:])
        out.seek(0)
        out.write(_npy_header(n))
    return n


def _touch(path):
    try:
        os.utime(path)
    except OSError:
        pass


def decode(cache_dir, key):
    """(int16 [n, 2] pcm, samples of leading silence) of a source range (key_of). The cache's audio folder keeps one
    copy of each stretch of a source: a range inside one it holds (a clip split or trimmed) is read from that, and a
    range read from the file takes the place of the ones inside it. (Every range used to be kept on its own: cutting
    a half-hour recording up filled tens of GB.) The sound of a long range is written to the cache file as it comes from
    ffmpeg and read from there as it plays (a map of the file): a 3 hour clip used to be read into memory three times over."""
    path, src_us, dur_us, stream = key
    lead = media_start(path, stream)                    # the stream's first sample time
    offset = max(0, round((lead - src_us / US) * RATE))
    with _writing_lock:
        busy = _writing.get(cache_path(cache_dir, key))
    if busy is not None:
        busy.wait(3600)                                 # (another thread is filling this very file: its sound, when it is done)
    held = covering(cache_dir, key)
    if held is not None:
        try:
            _touch(cache_path(cache_dir, held))                 # (used just now: the last to go when the caches are over their limit)
            if held == key:
                return _open_pcm(cache_path(cache_dir, key)), offset
            i = _cut(lead, held[1:3], key)
            pcm = np.load(cache_path(cache_dir, held), mmap_mode="r")
            part = pcm[i:i + round((dur_us / US + 0.1) * RATE)]
            return (np.array(part) if part.nbytes <= KEEP_IN_RAM_BYTES else part), offset
        except (OSError, ValueError):                   # gone or half written: read from the file
            pass
    start = max(src_us / US, lead)
    cmd = [find_ffmpeg(), "-v", "error", *sound_input(path, stream, start, dur_us / US + 0.1, folded=True), "-f", "s16le", "-ac", str(CHANNELS), "-ar", str(RATE), "-"]
    timeout = 120 + dur_us / US / 5                        # (an hour off a USB drive)
    cached = cache_path(cache_dir, key)
    long = dur_us > RAM_MAX_US
    if not cachelimit.make_room(cache_dir, round((dur_us / US + 0.1) * RATE) * CHANNELS * 2, warn=long) and long:
        raise OSError(errno.ENOSPC, "no room in the cache")     # (a short one is kept in memory instead)
    try:
        n = _decode_to_file(cmd, cached + ".part", timeout)
        os.replace(cached + ".part", cached)
    except OSError:                                        # the cache folder cannot be written: a short one is kept in memory
        try:
            os.remove(cached + ".part")
        except OSError:
            pass
        if dur_us > RAM_MAX_US:
            raise
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0 and not r.stdout:
            raise RuntimeError(r.stderr.decode(errors="replace")[-300:])
        pcm = np.frombuffer(r.stdout, np.int16)
        return pcm[: len(pcm) // CHANNELS * CHANNELS].reshape(-1, CHANNELS).copy(), offset
    except BaseException:
        try:
            os.remove(cached + ".part")
        except OSError:
            pass
        raise
    _forget_covered(cache_dir, key, lead)
    cachelimit.maybe_trim(cache_dir)
    if not n:
        return np.zeros((0, CHANNELS), np.int16), offset
    return _open_pcm(cached), offset


SEG_S = 300                                     # a long sound is filled in pieces of this many seconds
OVERLAP_S = 1.0                                 # each piece but the first starts this much earlier, so its start is as the whole's would be
PROGRESSIVE_US = 10 * 60 * US                   # ranges longer than this are heard while they are being filled (decode_progressive)
_writing = {}                                   # cache file -> Event set when the thread filling it is done
_writing_lock = threading.Lock()


def _set_size(fh, size):
    """Make the open file fh size bytes long, the new part reading as zeros, without writing it. On Windows truncate()
    writes every zero (2 GB for a 3 hour sound: 7 s before anything is heard) and a later write far into a file that is
    not sparse zero-fills up to it once more, so the file is marked sparse and its end set directly."""
    if os.name == "nt":
        try:
            import ctypes
            import msvcrt
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                            wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
            k32.SetFilePointerEx.argtypes = [wintypes.HANDLE, ctypes.c_longlong, ctypes.c_void_p, wintypes.DWORD]
            k32.SetEndOfFile.argtypes = [wintypes.HANDLE]
            fh.flush()
            handle = msvcrt.get_osfhandle(fh.fileno())
            got = wintypes.DWORD()
            k32.DeviceIoControl(handle, 0x900C4, None, 0, None, 0, ctypes.byref(got), None)    # FSCTL_SET_SPARSE (FAT / exFAT: refused, the size is still set)
            at = fh.tell()
            done = k32.SetFilePointerEx(handle, size, None, 0) and k32.SetEndOfFile(handle)
            fh.seek(at)
            if done:
                return
        except (OSError, AttributeError, ValueError):
            pass
    fh.truncate(size)


def _fill_piece(fh, cmd_of, k, n, start, timeout):
    """Piece k of the sound of n samples starting at source time start: ffmpeg's output into the file at its place."""
    lo = k * SEG_S * RATE
    count = min(SEG_S * RATE, n - lo)
    ov = OVERLAP_S if k else 0.0
    skip = round(ov * RATE) * CHANNELS * 2
    cmd = cmd_of(start + k * SEG_S - ov, count / RATE + ov)
    import tempfile
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        timer = threading.Timer(timeout, proc.kill)
        timer.start()
        wrote, left, at = 0, count * CHANNELS * 2, NPY_HEADER + lo * CHANNELS * 2
        try:
            while left > 0:
                buf = proc.stdout.read(1 << 20)
                if not buf:
                    break
                if skip:
                    cut = min(skip, len(buf))
                    buf, skip = buf[cut:], skip - cut
                buf = buf[:left]
                if buf:
                    fh.seek(at)
                    fh.write(buf)
                    at, left, wrote = at + len(buf), left - len(buf), wrote + len(buf)
            proc.kill() if left <= 0 else proc.wait()
        finally:
            timer.cancel()
            proc.stdout.close()
            if proc.poll() is None:
                proc.kill()
            proc.wait()
        if not wrote and proc.returncode not in (0, -9) and k == 0:
            err.seek(0)
            raise RuntimeError(err.read().decode(errors="replace")[-300:] or "ffmpeg failed")


def decode_progressive(cache_dir, key, opened, where):
    """decode() for a long range, heard while it is being filled: the cache file is made at its full size at once and
    opened(pcm, offset) is called with it - a map of the file, silent where nothing is written yet - then ffmpeg fills it a
    piece (SEG_S seconds) at a time, the piece at where() (seconds into the range) first, so a sound that has just been opened
    plays from where the playhead is at once, and a jump is waited for one piece. Returns what decode() does. The header
    says 0 samples until the end, so nothing else takes the file for a finished one."""
    path, src_us, dur_us, stream = key
    if covering(cache_dir, key) is not None:
        return decode(cache_dir, key)                    # (read from what is there already)
    cached = cache_path(cache_dir, key)
    mine = threading.Event()
    with _writing_lock:
        busy = _writing.get(cached)
        if busy is None:
            _writing[cached] = mine
    if busy is not None:
        busy.wait(3600)
        return decode(cache_dir, key)
    try:
        lead = media_start(path, stream)
        offset = max(0, round((lead - src_us / US) * RATE))
        start = max(src_us / US, lead)
        n = round((dur_us / US + 0.1) * RATE)
        os.makedirs(os.path.dirname(cached), exist_ok=True)
        if not cachelimit.make_room(cache_dir, n * CHANNELS * 2):
            raise OSError(errno.ENOSPC, "no room in the cache")
        with open(cached, "wb") as fh:
            fh.write(_npy_header(0))
            _set_size(fh, NPY_HEADER + n * CHANNELS * 2)
        pcm = np.memmap(cached, np.int16, "r", offset=NPY_HEADER, shape=(n, CHANNELS))
        opened(pcm, offset)

        def cmd_of(ss, t):
            return [find_ffmpeg(), "-v", "error", *sound_input(path, stream, ss, t + 0.1, folded=True), "-f", "s16le", "-ac", str(CHANNELS), "-ar", str(RATE), "-"]
        pieces = -(-n // (SEG_S * RATE))
        todo = set(range(pieces))
        with open(cached, "r+b", buffering=0) as fh:
            while todo:
                here = min(max(0, int(where() * RATE)) // (SEG_S * RATE), pieces - 1)
                k = min((j for j in todo if j >= here), default=min(todo))
                _fill_piece(fh, cmd_of, k, n, start, 120 + SEG_S / 5)
                todo.discard(k)
            fh.seek(0)
            fh.write(_npy_header(n))
        _forget_covered(cache_dir, key, lead)
        cachelimit.maybe_trim(cache_dir)
        return pcm, offset
    except BaseException:
        try:
            os.remove(cached)
        except OSError:
            pass
        raise
    finally:
        with _writing_lock:
            _writing.pop(cached, None)
        mine.set()


def drop_stale_parts(folder, older_s=120):
    """A .part file is a sound being written: one nobody has written to for a while is what a closed or crashed run left (a
    half-written 3 hour sound is 2 GB)."""
    try:
        names = os.listdir(folder)
    except OSError:
        return
    now = time.time()
    for n in names:
        if n.endswith(".part") or n.endswith(".npy"):
            try:
                f = os.path.join(folder, n)
                if n.endswith(".npy") and (_samples_in(f) != 0 or os.path.getsize(f) <= NPY_HEADER):
                    continue                              # (a finished sound; or a silent one, a header only)
                if now - os.stat(f).st_mtime > older_s:
                    os.remove(f)                          # (a sound filled in pieces that was never finished)
            except OSError:
                pass


def _forget_covered(cache_dir, key, lead):
    """key's sound is in the cache folder: drop the ranges of it holds all of."""
    for src, dur in _kept(cache_dir, key):
        if (src, dur) != (key[1], key[2]) and _cut(lead, key[1:3], (key[0], src, dur, key[3])) is not None:
            try:
                os.remove(cache_path(cache_dir, (key[0], src, dur, key[3])))
            except OSError:
                pass


def sources(tracks, offset_us=0, win=(0, float("inf")), gain=1.0, only=None, rate=1.0, level=(), fades=()):
    """Every clip that makes sound, compound clips included, with its timeline placement.
    only: one of tracks, to hear that track alone (as it sounds in the mix: an export's stem);
    level: the tracks 參考 tracks sound on (project.level_tracks).
    Inside a compound clip with a speed, its content's time runs rate times the mix's: a clip
    at content time s sounds at offset_us + s / rate.
    轉場: on a track with transitions the two clips of a junction reach into its overlap and fade across it
    (transitions.sounding); fades: those the clip holding these tracks is under."""
    out = []
    solo = project.any_solo(tracks, level)
    for tr in tracks:
        if only is not None and tr is not only:
            continue
        g = gain * project.sounds(tr, tracks, level, solo)
        if g <= 0:
            continue
        joined = transitions.FLAG in tr
        for c in transitions.sounding(tr) if joined else tr["clips"]:
            s = offset_us + c["start_us"] / rate
            e = s + c["duration_us"] / rate
            lo, hi = max(s, win[0]), min(e, win[1])
            if hi <= lo or project.frozen(c) is not None or c.get("silent"):            # (a frozen clip is silent; silent: unread.do_without)
                continue
            own = fades + transitions.fades_of(c, s, rate) if joined and "xfade" in c else fades
            if c["type"] in ("audio", "video") and c.get("media"):
                out.append(Source(c, s, (lo, hi), g, rate))
                if own:
                    out[-1].xfade = own
            elif project.is_group(c):                                    # a group's clips: in its content's time
                out += sources(c["tracks"], s - c.get("source_start_us", 0) / rate, (lo, hi), g, rate=rate, level=level,
                               fades=own)
            elif c["type"] == "compound" and not project.is_static(c):     # a static one is a picture
                inner = rate * project.speed(c)
                out += sources(c["compound"]["tracks"], s - c.get("source_start_us", 0) / inner, (lo, hi), g,
                               rate=inner, fades=own)
    return out


def _heard(s):
    """Whether source s can be heard at all: its volume is not 0 all along."""
    v = s.clip.get("volume", 1.0)
    return curves.is_animated(v) or v > 0


def _stamp(path):
    """(size, modified) of a file - what tells one file at a path from the next - or None when there is none."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_size, st.st_mtime


class Mixer:
    engine = None                             # soundgraph.Engine while the view processes its sound
    next_frame = None                         # the frame mix() would be asked for if the playhead went on: another is a jump
    at_us = 0.0                               # where the playhead was last heard to be
    warming = None                            # the thread reading ahead of a jump (warm)

    def __init__(self, cache_dir):
        self.cache_dir = cache_dir
        self.dir = os.path.join(cache_dir, "audio")
        os.makedirs(self.dir, exist_ok=True)
        drop_stale_parts(self.dir)
        cachelimit.maybe_trim(cache_dir)
        self.decoded = {}                     # key -> (pcm, offset)
        self.stamps = {}                      # key -> its file's stamp when it was read
        self.failed = {}                      # key -> (its file's stamp, when) of the sources whose file has no sound (a silent video)
        self.unheard = {}                     # path -> why the sound of a file that has some could not be read (it is silent)
        self.sources = []
        self.by_key = {}                      # dkey -> the sources of self.sources with it (one decoded sound feeds them all)
        self.lock = threading.Lock()
        self.queue = []
        self.decoding = False                 # one source is being decoded now
        self.thread = None
        self.master = 1.0                     # the project's master volume

    def set_view(self, view, only=None):
        """only: one of the view's tracks, to mix that track alone."""
        gain = soundfx.master_gain(view)
        self.master = 1.0 if curves.is_animated(gain) else float(gain)     # (keyframes: the engine plays them, as the level's master's)
        engine = None
        with self.lock:
            if soundfx.used(view) or view.get("meter_channels"):     # (the 聲音 page's meters need the engine)
                engine = self.engine or soundgraph.Engine(Source_of)
                engine.set_view(view, only["id"] if only is not None else None)
                srcs = engine.sources()
            else:
                srcs = sources(view["tracks"], only=only, level=project.level_tracks(view))
            self.engine = engine
            by_key = {}
            for s in srcs:
                k = s.dkey()
                by_key.setdefault(k, []).append(s)
                if k in self.decoded or self._cut_out(s):
                    s.pcm, s.offset = self.decoded[k]
                elif k in self.failed:
                    # a file with no sound in it stays silent until it is another file (or RETRY_S have gone by): every edit
                    # and every tick of a drag comes through here, and each used to start ffmpeg again for every such video
                    stamp, when = self.failed[k]
                    if stamp == _stamp(k[0]) and time.monotonic() - when < RETRY_S:
                        s.pcm, s.offset = np.zeros((0, CHANNELS), np.int16), 0
                    else:
                        del self.failed[k]
            self.sources, self.by_key = srcs, by_key
            self.queue = [s for s in srcs if s.pcm is None]
        if self.queue and (self.thread is None or not self.thread.is_alive()):
            self.thread = threading.Thread(target=self._decode_all, daemon=True)
            self.thread.start()

    def _cut_out(self, s):
        """Take s's sound from a range already read that holds all of it (a clip just split or
        trimmed plays part of what was read), so it sounds at once. Call with the lock held."""
        k = s.dkey()
        path, src_us, dur_us, stream = k[:4]
        if s.pitched and s.clip.get("speed_curve"):   # (stretched along its curve: no part of it is another clip's)
            return False
        sp = k[5] if s.pitched else 1.0               # (保持音高: the kept sound is at the clip's pace)
        for o, (pcm, offset) in self.decoded.items():
            if o[0] != path or o[3] != stream or o[4:] != k[4:] or not len(pcm):
                continue
            lead = media_start(path, stream)
            i = _cut(lead, o[1:3], k[:4])
            if i is None or self.stamps.get(o) != _stamp(path):
                continue
            i = round(i / sp)
            part = pcm[i:i + round((dur_us / US + 0.1) * RATE / sp)]      # (a view: no second copy in memory)
            self.decoded[k] = (part, round(max(0, round((lead - src_us / US) * RATE)) / sp))
            self.stamps[k] = self.stamps[o]
            return True
        return False

    def _take_in(self, k, value, stamp):
        """Remember a range just read, and forget the ones it holds all of (their clips take theirs out of it), so a
        clip dragged longer and longer does not pile up copies. Call with the lock held."""
        if len(k) == 4:
            lead = media_start(k[0], k[3])
            for o in [o for o in self.decoded if len(o) == 4 and o != k and o[0] == k[0] and o[3] == k[3]
                      and _cut(lead, k[1:3], o) is not None]:
                del self.decoded[o]
        self.decoded[k], self.stamps[k] = value, stamp

    def _read_held(self, s):
        """When the cache folder holds a longer range with s's sound in it, take that one in whole, once, and cut
        s's out of it: the pieces of a cut-up recording share it in memory too."""
        key = s.key()
        held = covering(self.cache_dir, key) if not s.pitched else None
        if held is None or held == key:
            return False
        stamp = _stamp(key[0])
        value = decode(self.cache_dir, held)
        with self.lock:
            self._take_in(held, value, stamp)
            return self._cut_out(s)

    def pending(self):
        """How many sources' sound is still to be read. Without the lock: the status bar asks while playing, and the
        lock is held through each frame's sound being mixed (a count a moment old does)."""
        return len(self.queue) + self.decoding

    def _sharing(self, s, also=False):
        """The view's sources with s's decoded sound (dkey), and s itself with also. Looked up (with the lock held): each
        source read went through every source of the view, a timeline of ten thousand clips with sound held the program
        for minutes after it opened."""
        same = self.by_key.get(s.dkey(), [])
        return same + [s] if also and not any(o is s for o in same) else same

    def _decode_all(self):
        while True:
            with self.lock:
                self.decoding = False
                if not self.queue:
                    return
                s = self.queue.pop(0)
                if s.dkey() in self.decoded or self._cut_out(s):    # (a longer range may have arrived)
                    s.pcm, s.offset = self.decoded[s.dkey()]
                    continue
                self.decoding = True
            stamp = _stamp(s.key()[0])
            try:
                if self._read_held(s):
                    with self.lock:
                        pcm, offset = self.decoded[s.dkey()]
                        for o in self._sharing(s):
                            o.pcm, o.offset = pcm, offset
                    normalize.remember(s.key(), pcm, s.clip)
                    continue
                pcm, offset = self._decode(s)
            except Exception as exc:                    # silent for now; the next set_view tries again...
                path = s.key()[0]
                mute = os.path.exists(path) and not audio_streams(path)     # ...but not a file that has no sound in it
                if os.path.exists(path) and (not mute or (s.clip["type"] == "audio" and not sound_info(path)["read"])):
                    self._tell_unheard(s, str(exc).strip() or type(exc).__name__)
                with self.lock:
                    if mute:
                        self.failed[s.dkey()] = (_stamp(path), time.monotonic())
                    for o in self._sharing(s, also=True):
                        if o.pcm is None:
                            o.pcm, o.offset = np.zeros((0, CHANNELS), np.int16), 0
                continue
            if not len(pcm) and sound_between(s.key()[0], s.key()[3], s.key()[1] / US, s.key()[2] / US):
                self._tell_unheard(s, "ffmpeg gave nothing of it")
            normalize.remember(s.key(), pcm, s.clip)
            if s.pitched:                               # 保持音高: stretched to the clip's pace once
                pcm, offset = at_own_pitch(s.clip, pcm, offset)
            with self.lock:
                self._take_in(s.dkey(), (pcm, offset), stamp)
                for o in self._sharing(s):
                    o.pcm, o.offset = pcm, offset

    def _tell_unheard(self, s, why):
        """Source s has sound that should be there and is silent: said once a file, and an export says it in the end (renderexport._unheard).
        Not when no clip that plays it can be heard."""
        path = s.key()[0]
        with self.lock:
            heard = any(map(_heard, self._sharing(s, also=True)))
        if heard and path not in self.unheard:
            self.unheard[path] = why
            print(f"kiasecut: {path}: its sound could not be read, it is silent: {why}", file=sys.stderr)

    def _decode(self, s):
        k = s.key()
        if k[2] > PROGRESSIVE_US and not s.pitched and normalize.target(s.clip) is None:
            stamp = _stamp(k[0])

            def opened(pcm, offset):                       # (heard from now on, as far as it is filled)
                with self.lock:
                    self._take_in(s.dkey(), (pcm, offset), stamp)
                    self.stamps[s.dkey()] = stamp
                    for o in self._sharing(s, also=True):
                        if o.pcm is None:
                            o.pcm, o.offset = pcm, offset
            try:
                return decode_progressive(self.cache_dir, k, opened, lambda: self._where(s))
            except BaseException:
                with self.lock:
                    self.decoded.pop(s.dkey(), None)
                    self.stamps.pop(s.dkey(), None)
                raise
        return decode(self.cache_dir, k)

    def at_frame(self, frame, fps):
        """The playhead is at frame (a jump while stopped too): the sound being filled in pieces goes there first."""
        self.at_us = frame / fps * US

    def _where(self, s):
        """Seconds into the source range of s that the playhead is at."""
        sp = 1.0 if s.pitched else project.speed(s.clip)
        return max(0.0, (self.at_us - s.start_us) * s.rate * sp / US)

    def warm(self, srcs, t_us, seconds=6.0):
        """After a jump: have the file read ahead of t_us for the sources whose sound is read from its cache file (a long
        one, see _open_pcm), so playing does not wait for the disk one frame at a time. One byte of each page of the next
        seconds is touched, on a thread of its own."""
        if self.warming is not None and self.warming.is_alive():
            return
        todo = []
        for s in srcs:
            pcm = s.pcm
            if pcm is None or pcm.nbytes <= KEEP_IN_RAM_BYTES or not (s.win[0] <= t_us < s.win[1]):
                continue
            sp = 1.0 if s.pitched else project.speed(s.clip)
            i0 = round((t_us - s.start_us) * s.rate * sp / US * RATE) - s.offset
            todo.append((pcm, max(0, i0), max(0, i0) + round(seconds * RATE * max(1.0, s.rate * sp))))
        if not todo:
            return

        def touch():
            for pcm, lo, hi in todo:
                try:
                    pcm[lo:min(hi, len(pcm)):1024].max(initial=0)       # (1024 rows of 4 bytes: a page)
                except (ValueError, OSError):
                    pass
        self.warming = threading.Thread(target=touch, daemon=True)
        self.warming.start()

    def mix(self, frame, fps):
        """PCM bytes (s16 stereo) for one frame."""
        a = round(frame * RATE / fps)
        b = round((frame + 1) * RATE / fps)
        jumped, self.next_frame = frame != self.next_frame, frame + 1
        self.at_us = frame / fps * US
        with self.lock:
            srcs = list(self.sources)
            if jumped:
                self.warm(srcs, frame / fps * US)
            if self.engine is not None:
                acc = self.engine.render(a, b) * (32768.0 * self.master)
                return np.clip(acc, -32768, 32767).astype(np.int16).tobytes()
        acc = mix_window(srcs, b - a, frame / fps * US, self.master)
        return np.clip(acc, -32768, 32767).astype(np.int16).tobytes()


def at_own_pitch(c, pcm, offset):
    """(sound, samples of silence before it) of clip c with 保持音高: its decoded sound at the clip's own pace, once."""
    sp = project.speed(c)
    if not c.get("speed_curve"):
        return stretch.stretch_all(pcm, sp), round(offset / sp)

    def place(k):
        return project.curve_source_offsets(c, np.asarray(k, float) * US / RATE) * RATE / US - offset
    return stretch.stretch_curve(pcm, math.ceil(c["duration_us"] * RATE / US) + 1, place, lambda k: project.curve_speed(c, k * US / RATE)), 0


def mix_window(srcs, n, t_us, master=1.0, plain=False):
    """n samples (float32 [n, 2], not clipped) of the decoded sources srcs starting at mixed
    time t_us: volumes, fades, speeds and 標準化 as the clips sound. plain: without the fades of transitions."""
    acc = np.zeros((n, CHANNELS), np.float32)
    t_frame = t_us
    for s in srcs:
        if s.pcm is None or not (s.win[0] <= t_frame < s.win[1]):
            continue
        if s.xfade is not None and not plain:       # 轉場: its sound as ever, under the fade's gain sample by sample
            acc += mix_window([s], n, t_us, plain=True) * transitions.ramp(s.xfade, t_us, n, RATE)[:, None]
            continue
        c = s.clip
        t = (t_frame - s.start_us) * s.rate         # time into the clip
        if not len(s.pcm):
            continue
        g = curves.value(c.get("volume", 1.0), t) * s.gain * scale_of(c)
        if normalize.target(c) is not None:         # 標準化: on top of 音量
            g *= normalize.clip_gain(c, s.key(), s.pcm)
        fi, fo, dur = c.get("fade_in_us", 0), c.get("fade_out_us", 0), c["duration_us"]
        if fi and t < fi:
            g *= max(0.0, t / fi)
        if fo and t > dur - fo:
            g *= max(0.0, (dur - t) / fo)
        if g <= 0:
            continue
        sp = 1.0 if s.pitched else project.speed(c)    # (保持音高: decoded at the clip's pace already)
        step = s.rate * sp                          # source samples per mixed sample
        if c.get("speed_curve") and not s.pitched:  # 曲線變速: each sample where the curve has got to
            pos = project.curve_source_offsets(c, t + np.arange(n) * s.rate * US / RATE) / US * RATE - s.offset
            ok = (pos >= 0) & (pos < len(s.pcm) - 1)
            if ok.any():
                i = pos[ok].astype(np.int64)
                f = (pos[ok] - i)[:, None]
                acc[ok] += (s.pcm[i] * (1 - f) + s.pcm[i + 1] * f) * g
        elif abs(step - 1.0) < 1e-9:
            i0 = round(t * sp / US * RATE) - s.offset    # sample index into the decoded range
            lo, hi = max(i0, 0), min(i0 + n, len(s.pcm))
            if hi > lo:
                acc[lo - i0:hi - i0] += s.pcm[lo:hi] * g
        else:                                       # faster / slower: resampled (pitch follows)
            pos = t * sp / US * RATE - s.offset + np.arange(n) * step
            ok = (pos >= 0) & (pos < len(s.pcm) - 1)
            if ok.any():
                i = pos[ok].astype(np.int64)
                f = (pos[ok] - i)[:, None]
                acc[ok] += (s.pcm[i] * (1 - f) + s.pcm[i + 1] * f) * g
    return acc * master


def stem_tracks(view):
    """The tracks heard in the mix (not muted, not silenced by another's solo) that have a
    clip making sound: one stem file each."""
    return [tr for tr in view["tracks"] if project.sounds(tr, view["tracks"]) > 0 and sources([tr])]
