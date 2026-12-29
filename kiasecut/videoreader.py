"""Video pictures for the live renderer (preview and filter export), streamed by ffmpeg.

Seeking the source for every frame (what the engine does) costs far more than decoding:
playing reads a file front to back, so a reader keeps an ffmpeg process streaming raw RGBA
frames from where it last jumped to, and only a jump starts a new one. The size asked for is
rounded up to the source's size halved a whole number of times, so zooming a clip does not
restart its reader; the painter scales the rest of the way (at most 2x, so it stays clean).
Heavy codecs are decoded and scaled on the GPU when gpu.py says it can (and fall back to
the CPU if that fails): an NVIDIA card's CUDA anywhere, and for the preview (Readers(preview=True))
the card's own decoder - VA-API, Direct3D 11, Quick Sync - where a picture is read smaller than the file.

Where a stream's first picture's time goes (measured, a 1080p60 H.264 whose key frames are 0.7 MB: 300 ms): starting ffmpeg
40 ms, reading the file's header 55 ms, and the rest decoding that key frame - twice, ffmpeg looks at the first frame to learn
the format before it decodes. A small -probesize leaves out the first of the two (little_probing: 1080p H.264 208 -> 150 ms; 4K and HEVC
the same as before); -analyzeduration / -fflags nobuffer change nothing; -flags low_delay or slice threads
bring a start at 0 s down (HEVC 4K 600 -> 210 ms) but a start inside a GOP up (H.264 880 -> 2180 ms), so they are not used.
The card's decoder halves it (160 ms; inside a 5 s GOP 510 -> 395 ms, HEVC 4K 1950 -> 940 ms).

Starting a stream takes 100-250 ms, more than the engine needs for one picture, so a
stream is only started for a request that follows on from a recent one (playing, exporting,
dragging forward); get() returns None for a jump, and when ffmpeg cannot read the file, and
the caller then asks the engine for that one picture (where there is no engine - Android,
KIASECUT_NO_MLT=1 - and in an export a jump starts a stream as well).

The next clips (Readers.expect): what plays or exports says which videos begin soon (startsahead.py), and their streams are opened on a
thread before the cut, which waited 0.2 - 0.5 s for each.

Seek prefetch (Readers.prefetch): when the playhead stops after a jump, the player starts the
streams it will need right there and decodes the next half second into memory, so pressing
play does not wait for ffmpeg to start (the first play after a jump stuttered).

YUV pictures (Readers.yuv, the preview and exports on the GL renderer): ffmpeg turning every picture into RGBA and sending 4 bytes a pixel
was most of what a stream cost (a 1080p picture: 8 MB). A 4:2:0 file's pictures are sent as they are decoded instead - NV12,
1.5 bytes a pixel - as a YuvImage, and the renderer's shader makes the colours (glrender.py). A 10-bit file's too, made 8-bit
where they are decoded, as its RGBA pictures are (sent as P010, 16 bits a value, a 4K HEVC picture took 10.5 ms where RGBA takes
10.9 and NV12 6.8, for a difference of 1 in 255 on layers that are 8-bit anyway). At the file's own size an 8-bit file's picture
is the one RGBA gives (TO_RGB); read smaller, and for a 10-bit file, colour has half the picture's detail, as in a
preview proxy, and coloured edges are a little softer.
The CPU renderer, files that are not 4:2:0 (a 4:4:4 screen recording would lose colour detail) and transparent ones
get RGBA pictures.

Dragging (Readers.scrub, scrub.py): while the playhead is dragged the preview takes the key frame before the frame asked for -
one picture decoded by an ffmpeg that goes on to the key frames round it in the background (KeyRun; where a card decodes, by one of
its own) - and pictures it already has (Readers.kept); the frame itself comes when the drag rests.

After the last picture (a recording whose sound is longer; a clip is as long as the file) the last one stays, as MLT shows it: where it is
is found out once a stream started there gives nothing, or one that ended is asked for more than AHEAD_S after it (_picture_end, once a
file), and from then on every place after it is that picture's (Readers._inside).

Readers belong to one thread (the player's worker, or an export): each makes its own. Only the streams of expect() are opened on another
one, and handed over (_arrive).
"""
import bisect
import collections
import io
import json
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time

from PySide6.QtGui import QImage

from . import fieldflags, gpu, mltlib, proxies, scrub, sysmem, upright
from .build import find_ffmpeg, find_ffprobe
from .framecount import (CARD, INPUT, INPUT_UNLISTED, LOOKED_AT, before_middle, combed, counted, early_us, interlaced, irregular, mixed, uncomb, uneven,
                         unlisted)

US = 1_000_000
STALL_S = 20.0                # ffmpeg sending no picture this long is taken as stopped (a card's decoder that hangs)
AHEAD_S = 2.0                 # a request this far after the stream's position reads on to it
FOLLOW_S = 0.5                # a request this soon after an earlier one (same file) starts a stream
MAX_STREAMS = 6
MOST_STREAMS = 24             # an export opens as many as there are videos on top of each other, up to this
ROOM_BYTES = 1 << 30          # ... and no more than MAX_STREAMS with less memory than this left in the system, none of them for a clip to come
ENGINE = mltlib.ENABLED                 # (without the MLT engine a jump starts a stream too)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PIPE_SIZE = 1031 if sys.platform.startswith(("linux", "android")) else 0          # (fcntl's F_SETPIPE_SZ)
WIN_PIPE_MAX = 36 << 20       # the largest pipe asked of Windows (a 4K RGBA picture is 32 MB)
PUMP_AHEAD = 3                # frames a stream's thread reads ahead of the renderer
PART_AHEAD_S = 0.5            # this long before the end of a part of a proxy, the next part's stream is started
AHEAD_STREAMS = 4             # clips to come whose streams are opened before they begin (Readers.expect): the nearest so many
AHEAD_BACK_S = 5.0            # after some were given up for want of memory, no more are opened for so long
IDLE_FRAMES = 15              # an export's stream not read for this many frames is closed (two clips taking turns keep theirs)
# RGBA as MLT makes it, to the value: rounded (without the last two it is cut to whole values, half a step too dark), and a colour value
# copied to the pixels it is for (bicubic goes gradually from one to the next). The place said is the middle of those pixels: H.264 files
# say its left edge, as near to the next one, which ffmpeg 9.1 then took for every other pixel
TO_RGB = "flags=neighbor+accurate_rnd+full_chroma_int:in_h_chr_pos=128:in_v_chr_pos=128"
PROBE_BYTES = 100_000         # (32, the least, gave WMV other pictures; this much gave 60 files of every kind the same ones: little_probing)
HEADED = (".mp4", ".mov", ".m4v", ".mkv")
KEYS_ON = 12                  # a key frame decoded for a drag: this many from it on are decoded by the same ffmpeg, then as many before it
SCRUB_READ_ON = 12            # while dragging, or for a clip to come (Readers.expect), a stream this few frames before the one asked for reads on to it
CHECK_S = 1.0                 # info() looks whether a file is still the one it knows no more often than this (it is asked for every frame)

PROBE_S = 30.0                # ffprobe has so long to say what a file is
RETRY_S = 60.0                # one that did not answer in time is asked about again so long after (reask(): at once)

_info = {}                    # path -> [what info() says, the file's size and time then, when that was looked at last, when ffprobe did not answer in time
                              # - else None: what it said holds for as long as the file stays the same]
_asking = {}                  # path -> the _Asking that runs: a file has one ffprobe at a time
_fields = {}                  # path with upright.FIELDS -> (what info() says of the path, what it says of this name)
_info_lock = threading.Lock()


def info(path):
    """{w, h, turn, fps, uneven, sure, codec, pix, matrix, space, full, alpha, start, late, unlisted, interlaced, mixed} of a video file's first picture stream (cached), or None. w, h: the
    right way up; turn: how its pictures are turned for that (upright.py; ffmpeg does it, a card's decoder does not). pix: ffmpeg's
    name of its pixel format ("yuv420p", "yuv420p10le", ...); space: the file's own colour matrix tag ("" without one); full: its
    values use the whole range (0-255) instead of video levels (16-235).
    matrix is the YUV -> RGB matrix: the file's own, or for an untagged file BT.709 from 720
    lines up and BT.601 below, as MLT (the engine and the export) decides. alpha: a WebM
    stream carries transparency (its alpha_mode tag). start: the time the file itself begins at, in microseconds (source times are from
    there on); late: how long after that its first picture begins. fps: the average; uneven: the rate varies (framecount.py), sure: and that is
    known of the whole file (settled). unlisted: its container has no list of its key frames (framecount.py). interlaced: its
    pictures are two fields each (framecount.interlaced), which are read without their comb. mixed: some may be, though the file is not marked
    so (framecount.mixed); flagged, once settled: whether there are any (fieldflags.py). A name with upright.AS_STORED:
    w, h are the size as it is stored, which its pictures are squeezed into. One with upright.FIELDS (不去交錯), of an interlaced file,
    or a mixed one not known to have no such pictures: fields is there, and interlaced and mixed are not - it is read as a file that is not, but for what would take its comb away or might
    (the MLT engine, a card).
    None too where ffprobe does not answer in time (unanswered): only the first who asks waits for that, and it is asked again in the background."""
    if path.endswith(upright.AS_STORED):
        inf = info(path.removesuffix(upright.AS_STORED))
        if not inf or not inf.get("turn"):
            return inf
        w, h = upright.size(inf["w"], inf["h"], inf["turn"])
        return dict(inf, w=w, h=h)
    if path.endswith(upright.FIELDS):
        inf = info(upright.path_of(path))
        if not inf or not combed(inf):
            return inf
        with _info_lock:
            known = _fields.get(path)
            if known is None or known[0] is not inf:         # (the same object for as long as the file's is: Readers.through_proxy)
                known = _fields[path] = (inf, dict(inf, interlaced=False, mixed=False, fields=True))
        return known[1]
    now = time.monotonic()
    with _info_lock:
        known = _info.get(path)
        if known is not None and now - known[2] < CHECK_S:
            return known[0]
    stamp = _stamp(path)
    if known is not None and (known[1] == stamp or stamp is None):       # (gone for now, a drive unplugged: what is known of it still holds)
        known[2] = now
        if known[3] is not None and stamp is not None and now - known[3] >= RETRY_S and path not in _asking:
            threading.Thread(target=_ask, args=(path, stamp, known), name="what kind of file", daemon=True).start()
        return known[0]
    if stamp is None:
        with _info_lock:
            _info[path] = [None, None, now, None]
        return None
    return _ask(path, stamp, known)


class _Asking:
    """An ffprobe that runs, for whoever wants to know of the file as it is now (stamp)."""

    def __init__(self, stamp):
        self.stamp, self.done, self.res = stamp, threading.Event(), None


def _ask(path, stamp, known):
    """What info() says of a file that it knows nothing of, or something old: known, its entry in _info. The ffprobe that runs already is
    waited for; else one is begun. One that does not answer says nothing: an answer that came meanwhile stays."""
    def answered():
        got = _info.get(path)
        return got is not None and got[1] == stamp and got[3] is None
    with _info_lock:
        got = _info.get(path)
        if got is not known and got is not None and got[1] == stamp:         # (it came just now)
            return got[0]
        asking = _asking.get(path)
        mine = asking is None or asking.stamp != stamp
        if mine:
            asking = _asking[path] = _Asking(stamp)
    if mine:
        try:
            late = None
            try:
                asking.res = _probe(path)
            except subprocess.TimeoutExpired:
                late = time.monotonic()
            with _info_lock:
                if _asking.get(path) is asking and (late is None or not answered()):
                    _info[path] = [asking.res, stamp, time.monotonic(), late]
        finally:
            with _info_lock:
                if _asking.get(path) is asking:
                    del _asking[path]
            asking.done.set()
    elif not asking.done.wait(PROBE_S + 5):                  # (it cannot even be ended: a drive that is gone)
        with _info_lock:
            if not answered():
                now = time.monotonic()
                _info[path] = [None, stamp, now, now]
    with _info_lock:
        got = _info.get(path)
    return got[0] if got is not None and got[1] == stamp else asking.res


def reask(path):
    """info(path) for an export, which waits for it: where ffprobe did not answer in time, it is asked again now - and once more when what
    was waited for had begun before."""
    for _ in range(2):
        with _info_lock:
            known, joined = _info.get(path), path in _asking
            if known is not None and known[3] is not None:
                del _info[path]
        inf = info(path)
        if not (joined and unanswered(path)):
            break
    return inf


def known_info(path):
    """What info(path) said when it was last asked, without a look at the file; None: nothing yet."""
    with _info_lock:
        got = _info.get(path)
    return got[0] if got is not None else None


def unanswered(path):
    """Whether info(path) is None because ffprobe did not answer in time, not because it cannot read the file."""
    with _info_lock:
        known = _info.get(upright.path_of(path))
    return known is not None and known[3] is not None


def settled(path, folder=None):
    """info(path) once it is known whether the rate varies anywhere in the file, not only in its first pictures, which is all that ffprobe
    can be asked for at once where the container counts none (MKV, WebM, ...), and whether one that may have interlaced pictures (mixed) has
    any. None: it is being found out, in the background (scrub.varies, fieldflags.flagged; folder: where that is kept between runs)."""
    inf = info(path)
    if inf is None or inf.get("sure", True):
        return inf
    whole = upright.path_of(path)
    inf = info(whole)
    if inf is None:                                          # (another file came under that name meanwhile)
        return None
    varied = inf["uneven"] if inf["timed"] else scrub.varies(whole, inf["fps"], folder, inf.get("unlisted", False))
    more = {"flagged": fieldflags.flagged(whole, folder)} if inf.get("mixed") else {}
    if varied is None or None in more.values():
        return None
    with _info_lock:
        known = _info.get(whole)
        if known is not None and known[0] and not known[0].get("sure", True):
            known[0] = dict(known[0], uneven=varied, sure=True, **more)
    return info(path)


_stamp = upright.stamp           # what tells that a file was replaced by another (None: it is not there)


def _probe(path):
    """What info() says of a file, asked of ffprobe (subprocess.TimeoutExpired: it does not answer)."""
    ffprobe = find_ffprobe()
    res = None
    counts = os.path.splitext(path)[1].lower() in (".mp4", ".mov", ".m4v")
    try:
        r = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", *(["-show_data"] if counts else ["-read_intervals", f"%+#{LOOKED_AT}"]), "-show_entries",
                            "stream=width,height,avg_frame_rate,r_frame_rate,codec_name,pix_fmt,color_space,color_range,field_order,extradata,start_time,duration:"
                            "stream_tags=alpha_mode,rotate:stream_side_data=rotation,displaymatrix:format=start_time,duration,format_name" + ("" if counts else ":packet=pts_time"),
                            "-of", "json", path],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=PROBE_S, creationflags=NO_WINDOW)
        said = json.loads(r.stdout)
        s = said["streams"][0]

        def rate(text):
            n, _, d = (text or "0/0").partition("/")
            return float(n) / float(d) if d and float(d) else 0.0

        def number(*texts):
            """The first of them that is one (ffprobe says "N/A", or nothing), else 0."""
            for text in texts:
                try:
                    return float(text)
                except (TypeError, ValueError):
                    pass
            return 0.0

        if not counts and s.get("codec_name") == "h264" and not interlaced(s) and not unlisted((said.get("format") or {}).get("format_name")):
            s = dict(s, extradata=_header(path))
        average, base, file = rate(s.get("avg_frame_rate")), rate(s.get("r_frame_rate")), said.get("format") or {}
        fps, start = average or base or 30.0, number(file.get("start_time"))
        tagged = s.get("color_space") not in (None, "", "unknown", "reserved")
        matrix = "auto" if tagged else ("bt709" if int(s["height"]) >= 720 else "bt601")
        turn = upright.video_turn(s)
        w, h = upright.size(int(s["width"]), int(s["height"]), turn)
        res = {"w": w, "h": h, "turn": turn, "fps": fps, "codec": s.get("codec_name", ""),
               "pix": s.get("pix_fmt", ""), "space": s.get("color_space") if tagged else "",
               "full": s.get("color_range") == "pc" or str(s.get("pix_fmt", "")).startswith("yuvj"), "matrix": matrix, "alpha": (s.get("tags") or {}).get("alpha_mode") == "1",
               "interlaced": interlaced(s) and not turn,         # (turned, its fields would be columns)
               "unlisted": unlisted(file.get("format_name")), "start": round(start * US), "late": max(0, round((number(s.get("start_time"), start) - start) * US)),
               "uneven": (uneven(average, base, number(s.get("duration"), file.get("duration")))
                          or irregular([float(p["pts_time"]) for p in said.get("packets") or [] if p.get("pts_time") not in (None, "N/A")], fps))}
        res["mixed"] = mixed(s, file.get("format_name")) and not turn
        res["timed"] = counts or res["uneven"]                   # (whether the rate varies is known)
        res["sure"] = res["timed"] and not res["mixed"]
    except subprocess.TimeoutExpired:
        raise
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError):
        res = None
    return res


def _header(path):
    """The codec's header of the file's picture stream, as ffprobe writes it out; "": it could not be asked for, and the file is taken for one that says
    nothing there. (Asked for by itself: with packets, ffprobe writes all of them out too, shown or not - 0.3 s for the first ones of a 20 Mbit
    recording.)"""
    try:
        return _header_of(path)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError) as exc:
        print(f"kiasecut: {path}: whether its header allows interlaced pictures could not be found out: {exc}", file=sys.stderr)
        return ""


def _header_of(path):
    r = subprocess.run([find_ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_data", "-show_entries", "stream=extradata", "-of", "json", path],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, creationflags=NO_WINDOW)
    return json.loads(r.stdout)["streams"][0].get("extradata") or ""


_ends = {}                    # path -> (the file's size and date, the time of its last picture, of its last key frame): _picture_end


def _picture_end(path, us, look):
    """(the time of the file's last picture, of its last key frame) in microseconds, or None when us is before that key frame - or it is
    not known: look: find it out then (scrub.last: 50 ms, once a file)."""
    path = upright.path_of(path)
    with _info_lock:
        known = _ends.get(path)
    if known is not None and us < known[2]:
        return None
    stamp = _stamp(path)
    if stamp is None:
        return None
    if known is None or known[0] != stamp:                   # (another file has that name now)
        end = scrub.last(path, us, (info(path) or {}).get("start", 0)) if look else None
        if end is None:
            return None
        known = (stamp, *end)
        with _info_lock:
            _ends[path] = known
    return known[1:] if us >= known[2] else None


def in_engine(path, us, fps):
    """(source time in microseconds, rate) the MLT engine is to be asked for, to give the picture a stream of the file has at source time us.
    It counts a file's pictures from the first one on, at the rate it is told, and rounds: asked by the project's rate (fps; kept for a file
    that cannot be looked at), a 29.97 file on a timeline of 30 came one picture further, and one that begins later than its sound as many
    as it is late. (Not the same where the rate varies: get() starts a stream there.)"""
    inf = info(path)
    if inf is None or not inf["fps"]:
        return us, fps
    rate = inf["fps"]
    k = math.floor(us * rate / US + 1e-3)
    i = max(0, math.ceil(k + 0.5 - inf.get("late", 0) * rate / US - 1e-3) - 1)
    return round(i * US / rate), rate


def note_proxy(path, inf, size):
    """A preview proxy (or a part of one) made of the file with info `inf` is at `path`, size (w, h): what info() says of it is known
    without asking ffprobe (30-60 ms, for every part of a proxy being made)."""
    with _info_lock:
        if path not in _info:
            _info[path] = [{"w": size[0], "h": size[1], "turn": 0, "fps": inf["fps"], "uneven": False, "late": 0, "codec": "h264", "pix": "yuv420p", "space": "bt709",
                            "full": False, "matrix": "auto", "alpha": False}, _stamp(path), time.monotonic(), None]


def stream_size(src_w, src_h, w, h):
    """The source size halved as often as it can be while staying at least w x h (even)."""
    k = 1
    while src_w / (k * 2) >= w and src_h / (k * 2) >= h and src_w / (k * 2) >= 16:
        k *= 2
    return max(2, round(src_w / k / 2) * 2), max(2, round(src_h / k / 2) * 2)


def alpha_decoder(inf):
    """The decoder that keeps a transparent WebM's alpha (ffmpeg's own VP8 / VP9 decoders,
    and the GPU's, drop it), or None."""
    if inf.get("alpha"):
        return {"vp8": "libvpx", "vp9": "libvpx-vp9"}.get(inf["codec"])
    return None


YUV_SPACES = {"bt709": "bt709", "smpte170m": "bt601", "bt470bg": "bt601", "bt2020nc": "bt2020"}     # a file's tag -> the matrix
YUV_COEFFS = {"bt601": (0.299, 0.114), "bt709": (0.2126, 0.0722), "bt2020": (0.2627, 0.0593)}        # Kr, Kb


def yuv_format(inf):
    """How the file's pictures are sent without turning them into RGBA: {matrix: "bt601" / "bt709" / "bt2020", full: whole-range
    values} - as NV12 - or None for a file that is sent as RGBA (not 4:2:0 at 8 or 10 bits, transparent, or with a colour matrix
    the shader does not know)."""
    matrix = inf["matrix"] if inf["matrix"] != "auto" else YUV_SPACES.get(inf.get("space"))
    if inf.get("pix") not in gpu.HW_PIXELS or inf.get("alpha") or matrix not in YUV_COEFFS:
        return None
    return {"matrix": matrix, "full": bool(inf.get("full"))}


def yuv_to_rgb(matrix, full):
    """(a 3 x 3 matrix as 9 numbers, row by row, and 3 offsets): rgb = M (yuv + offsets), yuv being the picture's three 8-bit
    values as a texture gives them (0-1)."""
    kr, kb = YUV_COEFFS[matrix]
    kg = 1 - kr - kb
    ys, cs, y0 = (1.0, 1.0, 0.0) if full else (255 / 219, 255 / 224, 16 / 255)
    c0 = 128 / 255
    rows = ((ys, 0.0, 2 * (1 - kr) * cs), (ys, -2 * kb * (1 - kb) / kg * cs, -2 * kr * (1 - kr) / kg * cs), (ys, 2 * (1 - kb) * cs, 0.0))
    return tuple(v for row in rows for v in row), (-y0, -c0, -c0)


class YuvImage:
    """A video picture as ffmpeg decoded it (NV12): `data` holds w x h bytes of Y, then (w / 2) x (h / 2) pairs of U, V; w and h
    even. matrix, full: yuv_format's. It answers width(), height() and isNull() as a QImage does; the GL renderer draws it
    (GL.frame_texture), toImage() is the QImage of it."""
    __slots__ = ("w", "h", "matrix", "full", "data")

    def __init__(self, w, h, matrix, full, data=None):
        self.w, self.h, self.matrix, self.full = w, h, matrix, full
        self.data = bytearray(self.size(w, h)) if data is None else data

    @staticmethod
    def size(w, h):
        return w * h * 3 // 2

    def width(self):
        return self.w

    def height(self):
        return self.h

    def isNull(self):
        return False

    def planes(self):
        """(the Y values, the U, V pairs) as parts of data."""
        view = memoryview(self.data)
        return view[:self.w * self.h], view[self.w * self.h:]

    def toImage(self):
        """The picture as an RGBA QImage (worked out here, as the shader does: for what cannot draw YUV)."""
        import numpy as np
        w, h = self.w, self.h
        a = np.frombuffer(self.data, np.uint8).astype(np.float32) / 255.0
        yuv = np.empty((h, w, 3), np.float32)
        yuv[..., 0] = a[:w * h].reshape(h, w)
        yuv[..., 1:] = a[w * h:].reshape(h // 2, w // 2, 2).repeat(2, 0).repeat(2, 1)
        m, off = yuv_to_rgb(self.matrix, self.full)
        rgb = (yuv + np.array(off, np.float32)) @ np.array(m, np.float32).reshape(3, 3).T
        img = QImage(w, h, QImage.Format_RGBA8888)
        out = np.frombuffer(img.bits(), np.uint8).reshape(h, w, 4)
        out[..., :3] = np.clip(rgb * 255.0 + 0.5, 0, 255)
        out[..., 3] = 255
        return img


def little_probing(path, codec):
    """ffmpeg's arguments that keep it from reading and decoding a whole first picture of the file, only to learn its format, before it goes
    to the place asked for: for H.264 in a container whose header says everything. What info() asks ffprobe is asked without: there a
    phone's video lost its pixel format."""
    return ["-probesize", str(PROBE_BYTES)] if codec == "h264" and os.path.splitext(upright.path_of(path))[1].lower() in HEADED else []


def _spawn(cmd, frame_bytes):
    """(the process of cmd, the unbuffered file its standard output is read from), its pipe widened for pictures of frame_bytes."""
    quiet = {"stdin": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "creationflags": NO_WINDOW}
    if sys.platform == "win32":
        # Windows hands over what is in the pipe, and ffmpeg writes ~32 KB at a time: through the default pipe a 1080p picture
        # took ~250 reads, each waiting for the interpreter's lock beside the renderer (6 ms a picture on average, 11 ms at
        # worst). Room for a whole picture: the next one is there in one read (2 ms)
        import _winapi
        import msvcrt
        r, w = _winapi.CreatePipe(None, min(frame_bytes + (1 << 16), WIN_PIPE_MAX))
        out = open(msvcrt.open_osfhandle(r, os.O_RDONLY), "rb", buffering=0)
        wfd = msvcrt.open_osfhandle(w, 0)
        try:
            return subprocess.Popen(cmd, stdout=wfd, **quiet), out
        except BaseException:
            out.close()
            raise
        finally:
            os.close(wfd)                    # (ffmpeg has its own: the end of the file is seen when it exits)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=0, **quiet)
    if PIPE_SIZE:                            # (64 KB by default: a 1080p frame took 128 trips between ffmpeg and us)
        try:
            import fcntl
            fcntl.fcntl(proc.stdout.fileno(), PIPE_SIZE, min(frame_bytes, 1 << 20))
        except (OSError, ImportError):
            pass
    return proc, proc.stdout


class Stream:
    """One ffmpeg process sending frames of `path` from start_us on, at w x h; decoder: the
    one to use instead of ffmpeg's choice (alpha_decoder). hw: how the card decodes and scales it
    (gpu.decode_on_gpu: "cuda", "vaapi", "d3d11va", "qsv"; True is "cuda"), or nothing for the CPU; codec: the file's, which
    Quick Sync wants named. yuv: yuv_format's answer - the frames are YuvImages, not turned into RGBA - or None for RGBA QImages.

    A thread of its own reads the frames as ffmpeg sends them, straight into new pictures, and keeps up to
    `depth` of them waiting (PUMP_AHEAD; fill() asks for more): the renderer's thread only takes them. Read
    and copied there, a 1080p frame cost it ~7 ms of the frame's time."""

    def __init__(self, path, start_us, w, h, fps, hw, matrix="auto", decoder=None, codec="h264", yuv=None):
        self.yuv = yuv
        self.frame_bytes = YuvImage.size(w, h) if yuv else w * h * 4
        # it starts at the beginning of the frame start_us is in: ffmpeg's frame i is then the file's frame first + i, whatever place the
        # stream was started at (counted). Frames read by streams started at different places did not agree once, and 補格 mixed two
        # copies of a frame
        self.first = math.floor(max(0, start_us) * fps / US + 1e-3) if fps > 0 else 0
        start_us = self.first * US / fps if fps > 0 else max(0, start_us)
        self.path, self.start_us, self.w, self.h, self.fps, self.hw = path, start_us, w, h, fps, "cuda" if hw is True else (hw or None)
        self.index = -1                      # frame last read (frame i is the file's frame first + i, at start_us + i / fps)
        self.image = None
        self.used = 0
        self.ahead = collections.deque()     # pictures read ahead of index, not looked at yet
        self.read_in = -1                    # the frame (Readers.frame) it was last read for
        self.held = -1                       # the frame at which it was last known that its clip will read on, though it read nothing (showing)
        self.kept = -1                       # ... that a clip to come will read on from here (Readers._waits_there)
        self.job = None                      # the _Opening it was opened for, until its first picture is read
        self.ended = False                   # ffmpeg sent its last frame (what it sent may still be in ahead)
        self.stalled = False                 # ffmpeg sent nothing for STALL_S
        self.depth = PUMP_AHEAD              # how many the thread keeps waiting
        self.cv = threading.Condition()
        self.closed = False
        cmd = self.command(path, max(0, math.floor(start_us) - 1), w, h, fps, hw, matrix, decoder, codec, yuv, self.first if fps > 0 else None)
        self.proc, self.out = _spawn(cmd, self.frame_bytes)
        self.thread = threading.Thread(target=self._pump, name="video-stream", daemon=True)
        self.thread.start()

    @staticmethod
    def command(path, start_us, w, h, fps, hw=None, matrix="auto", decoder=None, codec="h264", yuv=None, first=None):
        """The ffmpeg command sending the frames of `path` from start_us on, at w x h: RGBA, or with yuv (yuv_format) as they
        are decoded - NV12, scaled (and made 8-bit) but with their values untouched (the range is named on both sides: an older ffmpeg
        squeezed a whole-range picture into video levels on its own). first: the number of the frame start_us is in, for exactly the
        pictures of that one and the next ones (counted); without it the first is one that begins after start_us."""
        hw = "cuda" if hw is True else (hw or None)
        cmd = [find_ffmpeg(), "-v", "error", "-nostdin"]
        inf = info(path) or {}
        turn = inf.get("turn", 0) if hw else 0          # (the CPU's pictures ffmpeg turns itself)
        file, begins, odd = upright.path_of(path), inf.get("start", 0), inf.get("unlisted", False)
        cw, ch = upright.size(w, h, turn)
        comb = "" if hw else uncomb(inf, first is None)
        early = early_us(inf) if first and not hw else 0
        if hw:
            cmd.append("-noautorotate")
        if hw == "cuda":
            cmd += ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"]
        elif hw:
            cmd += gpu.hw_input(hw, codec)
        if decoder:
            cmd += ["-c:v", decoder]
        if first is not None:
            cmd += CARD if hw else []
        if odd:
            at = scrub.begin(file, max(0, start_us) if first is None else max(0, before_middle(fps, first) - early), begins)
            cmd += [*INPUT_UNLISTED, *(["-ss", f"{at / US:.6f}"] if at > 0 else [])]
        else:
            cmd += [*(INPUT if first is not None else []), *little_probing(path, codec), "-ss", f"{max(0, start_us - early) / US:.6f}"]
        cmd += ["-i", file, "-an", "-sn", "-dn"]
        rate = ["-fps_mode", "passthrough"]
        if first is not None:
            count = comb + counted(fps, first, begins if odd else 0) + ","
        elif odd:
            count = f"select=gte(t\\,{(begins + start_us) / US - 0.0005:.6f}),{comb}"
        else:
            count, rate = comb, ["-fps_mode", "cfr", "-r", f"{fps:.6f}"]
        if yuv:
            rng = "pc" if yuv["full"] else "tv"
            vf = (upright.after_card(f"scale_cuda=w={cw}:h={ch}:format=nv12,hwdownload,format=nv12", turn) if hw == "cuda"
                  else upright.after_card(gpu.hw_scale(hw, cw, ch), turn) if hw
                  else f"scale={w}:{h}:flags=bicubic:in_range={rng}:out_range={rng},format=nv12")
            return cmd + ["-vf", count + vf, *rate, "-f", "rawvideo", "-pix_fmt", "nv12", "-"]
        to_rgb = f"{TO_RGB}:in_color_matrix={matrix},format=rgba"
        vf = (upright.after_card(f"scale_cuda=w={cw}:h={ch}:format=nv12,hwdownload,format=nv12", turn) + f",scale={to_rgb}" if hw == "cuda"
              else f"{upright.after_card(gpu.hw_scale(hw, cw, ch), turn)},scale={to_rgb}" if hw
              else f"scale={w}:{h}:flags=bicubic,scale={to_rgb}")
        return cmd + ["-vf", count + vf, *rate, "-f", "rawvideo", "-pix_fmt", "rgba", "-"]

    def _read_picture(self):
        """The next frame from ffmpeg as a new picture (read into its own memory), or None at the end."""
        if self.yuv:
            img = YuvImage(self.w, self.h, self.yuv["matrix"], self.yuv["full"])
            buf = memoryview(img.data)
        else:
            img = QImage(self.w, self.h, QImage.Format_RGBA8888)
            if img.isNull():
                return None
            buf = img.bits()
        got, size, raw = 0, self.frame_bytes, self.out
        while got < size:
            n = raw.readinto(buf[got:size])           # (without the GIL)
            if not n:
                return None
            got += n
        return img

    def _pump(self):
        try:
            while True:
                with self.cv:
                    while not self.closed and len(self.ahead) >= self.depth:
                        self.cv.wait()
                    if self.closed:
                        return
                img = self._read_picture()
                with self.cv:
                    if img is None:
                        self.ended = True
                        return
                    self.ahead.append(img)
                    self.cv.notify_all()
        except (OSError, ValueError):                    # (closed under it)
            pass
        finally:
            with self.cv:
                self.ended = True
                self.cv.notify_all()

    def _take(self):
        """The next picture the thread read (waiting for it), or None at the end of the file - and when ffmpeg sends nothing
        for STALL_S (a card's decoder that hangs: stalled)."""
        with self.cv:
            until = time.monotonic() + STALL_S
            while not self.ahead and not self.ended:
                left = until - time.monotonic()
                if left <= 0:
                    self.stalled = True
                    return None
                self.cv.wait(left)
            if not self.ahead:
                return None
            img = self.ahead.popleft()
            self.cv.notify_all()
            return img

    def wanted(self):
        """The last frame (Readers.frame) that had a use for it."""
        return max(self.read_in, self.held, self.kept)

    def index_of(self, us):
        return math.floor(us * self.fps / US + 1e-3) - self.first

    def read_to(self, i):
        """The picture of frame i (i >= index); the last one at the end of the file; None when
        ffmpeg gave nothing at all."""
        while self.index < i:
            img = self._take()
            if img is None:                          # the end of the file: hold the last picture
                break
            self.index += 1
            self.image = img
        return self.image

    def read_last(self, us):
        """The last picture there is, which is the one at source time us: read up to the end, not counted (from a place inside an MPEG-TS
        ffmpeg 6.1 sends as many pictures too many first as the file's own start time is long); None when ffmpeg gave nothing at all."""
        img = self.read_to(math.inf)
        self.first += self.index_of(us) - self.index
        return img

    def died(self):
        """Whether ffmpeg stopped before the end of the file: it hangs, or it ended with an error (a card's decoder that gives
        up part way)."""
        if self.stalled:
            return True
        with self.cv:
            if self.ahead or not self.ended:
                return False
        code = self.proc.poll()
        return code is not None and code != 0

    def over(self):
        """Whether the file's pictures ended with the one last read."""
        with self.cv:
            if self.ahead or not self.ended:
                return False
        return self.index >= 0 and not self.died()

    def fill(self, n, stop=lambda: False):
        """Decode up to n frames past index into memory (stop(): give up between frames)."""
        with self.cv:
            self.depth = max(PUMP_AHEAD, n)
            self.cv.notify_all()
            while len(self.ahead) < n and not self.ended and not stop():
                self.cv.wait(0.05)
            self.depth = PUMP_AHEAD                  # (what was read stays until it is used; no more than usual after it)

    def close(self):
        with self.cv:
            self.closed = True
            self.ahead.clear()
            self.cv.notify_all()
        try:
            self.proc.kill()
            # its thread may be about to read. Closed under it, this pipe's number went to the next stream's, and the thread took the beginning
            # of that one's first picture
            self.thread.join(2)
            self.out.close()
            self.proc.wait(timeout=2)
        except Exception:
            pass


class KeyRun:
    """Key frames of a file decoded one after another by one ffmpeg, for dragging over them: starting it is nearly all that one costs
    (a tablet: 240 ms for the first, 20 for each after it). spans: [(first, last + 1), ...] indexes into `times` (scrub.times), one ffmpeg
    each, in turn; what is decoded waits in `done` for the renderer's thread (take)."""

    def __init__(self, path, times, spans, w, h, inf, yuv):
        self.path, self.times, self.spans, self.w, self.h, self.inf, self.yuv = path, times, list(spans), w, h, inf, yuv
        self.what = (path, w, h, yuv)
        self.done = collections.deque()      # (index of the key frame, its picture)
        self.span = self.spans.pop(0)        # what is being decoded: (the next one, the end)
        self.cv = threading.Condition()
        self.closed = self.ended = False
        self.proc = None
        threading.Thread(target=self._work, name="video-keys", daemon=True).start()

    @staticmethod
    def command(path, us, n, w, h, inf, yuv):
        cmd = Stream.command(path, us, w, h, inf["fps"], None, inf["matrix"], None, inf["codec"], yuv)
        at = cmd.index("-i")
        cmd[at:at] = ["-threads", "1", "-skip_frame", "nokey", "-noaccurate_seek"]
        cmd[cmd.index("-v") + 1] = "info"                        # (showinfo tells which time each picture is of)
        cmd[1:1] = ["-hide_banner", "-nostats"]
        cmd[cmd.index("-vf") + 1] += ",showinfo=checksum=0"
        at = cmd.index("-fps_mode")                              # (no picture made up for the frames left out)
        cmd[at:cmd.index("-f")] = ["-fps_mode", "passthrough", "-frames:v", str(n)]
        return cmd

    def _work(self):
        try:
            while True:
                self._run(*self.span)
                with self.cv:
                    if self.closed or not self.spans:
                        return
                    self.span = self.spans.pop(0)
        except (OSError, ValueError):                            # (closed under it; no ffmpeg)
            pass
        finally:
            with self.cv:
                self.ended = True
                self.cv.notify_all()

    @staticmethod
    def _listen(words, times):
        """Read what ffmpeg says for as long as it says something, on a thread of its own: the time of each picture (seconds) goes into
        times, None at the end. (It says a lot of some files - x265 writes its settings into every key frame, and all of it is printed.
        Read only once the picture was there, the pipe was full by then: ffmpeg waited for somebody to read on, and we for ffmpeg.)"""
        try:
            with words:
                for line in io.BufferedReader(words):
                    m = re.search(rb"pts_time:\s*(-?[\d.]+)", line)
                    if m:
                        times.put(float(m.group(1)))
        except (OSError, ValueError):                            # (closed under it)
            pass
        finally:
            times.put(None)

    def _run(self, first, end):
        size = YuvImage.size(self.w, self.h) if self.yuv else self.w * self.h * 4
        proc = subprocess.Popen(self.command(self.path, self.times[first], end - first, self.w, self.h, self.inf, self.yuv), bufsize=0,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
        with self.cv:
            self.proc = proc
            if self.closed:
                proc.kill()
        out, said, half = proc.stdout, queue.SimpleQueue(), 0.5 * US / self.inf["fps"]
        listener = threading.Thread(target=self._listen, args=(proc.stderr, said), name="video-keys-words", daemon=True)
        listener.start()
        try:
            while True:
                data = bytearray(size)
                view, got = memoryview(data), 0
                while got < size:
                    n = out.readinto(view[got:])
                    if not n:
                        return
                    got += n
                at = said.get()                                  # (said before the picture is handed over)
                if at is None:
                    return
                us = at * US + (-self.inf["start"] if self.inf.get("unlisted") else self.times[first])
                i = bisect.bisect_left(self.times, us - half)
                if not first <= i < end or abs(self.times[i] - us) > half:
                    continue                                     # (no key frame the file's index names)
                if self.yuv:
                    img = YuvImage(self.w, self.h, self.yuv["matrix"], self.yuv["full"], data)
                else:
                    img = QImage(data, self.w, self.h, self.w * 4, QImage.Format_RGBA8888).copy()
                with self.cv:
                    if self.closed:
                        return
                    self.done.append((i, img))
                    self.span = (i + 1, end)
                    self.cv.notify_all()
        finally:
            proc.kill()
            out.close()
            proc.wait()
            listener.join(1.0)                                   # (its words end with the program)

    def take(self):
        """[(time of the key frame, its picture)] decoded since the last time."""
        with self.cv:
            got = [(self.times[i], img) for i, img in self.done]
            self.done.clear()
        return got

    def coming(self, i):
        """Whether key frame i is one the ffmpeg running now gets to."""
        with self.cv:
            return not self.ended and self.span[0] <= i < self.span[1]

    def wait(self, i):
        """Until key frame i is decoded, or it is clear that it will not be. False: neither, for as long as ffmpeg is waited for."""
        until = time.monotonic() + STALL_S
        with self.cv:
            while (not self.ended and self.span[0] <= i < self.span[1] and not any(k == i for k, _img in self.done)
                   and time.monotonic() < until):
                self.cv.wait(min(0.5, STALL_S))
            return time.monotonic() < until

    def close(self):
        with self.cv:
            self.closed = True
            self.done.clear()
            if self.proc is not None:
                self.proc.kill()


class _Opening:
    """A stream opened for a clip that begins soon (Readers.expect): of file path from source time us on, for pictures of w x h."""
    __slots__ = ("path", "us", "w", "h", "seen", "stream", "begun", "done", "left")

    def __init__(self, path, us, w, h, seen):
        self.path, self.us, self.w, self.h = path, us, w, h
        self.seen = seen                     # the frame (Readers.frame) at which the clip was last said to be to come
        self.stream = None
        self.begun = False                   # the thread is at it
        self.done = threading.Event()        # it is open, or it could not be
        self.left = False                    # not wanted any more: closed as soon as it is open


class Readers:
    def __init__(self, proxy_dir=None, preview=False):
        self.preview = preview               # the preview's: pictures read smaller than the file may be scaled by the card's decoder
        self.yuv = False                     # the renderer draws YuvImages (the GL one; set by who makes it): 4:2:0 files are not turned into RGBA
        self.kept = scrub.Kept()             # source pictures of stopped and dragged playheads (nothing is kept until it gets a limit)
        self.proxy_dir = proxy_dir           # where preview proxies live (proxies.py); None: the files themselves (exports)
        self.proxied = {}                    # path -> (proxy path, its size, 0, True, the file's info) once it is made
        self.streams = []
        self.clock = 0
        self.lean = False                    # read front to back (an export): streams are open for the videos being shown, however many, and
        #                                      closed soon after; else up to MAX_STREAMS stay, for a playhead that comes back
        self.no_gpu = set()                  # files the GPU could not decode: CPU from then on
        self.recent = {}                     # path -> the last few source times asked for
        self.frame = 0                       # counts the frames drawn (next_frame); 0: not counted
        self.keys = None                     # the KeyRun of the file dragged over last
        self.no_keys = set()                 # files whose KeyRun stalled: a key frame at a time from then on (_one)
        self.opening = {}                    # (path, us, w, h) -> _Opening: clips that begin soon, until their first picture is read
        self.todo = None                     # what the thread opens next (queue.SimpleQueue)
        self.opener = None                   # that thread (None: not needed yet)
        self.lock = threading.Lock()         # (an _Opening's stream, begun and left)
        self.spared = (AHEAD_STREAMS, 0.0)   # (how many may wait for their clip, since when: time.monotonic; _ahead_most)

    def through_proxy(self, path, w, h, us=0):
        """(the file to read, whether it is a proxy, the source time in microseconds its first frame is at): the preview proxy of
        `path` - the whole one, or while it is being made the part source time us is in - if that is made and the picture asked
        for fits in it."""
        if not self.proxy_dir or path.endswith(upright.AS_STORED):         # (a proxy is upright)
            return path, False, 0
        inf = info(path)
        got = self.proxied.get(path)
        if got is None or got[4] is not inf:                 # (another file under that name has a proxy of its own)
            got = None
            if proxies.enabled and proxies.wanted(inf):
                inf = settled(path, self.proxy_dir)          # (one made of a file whose rate varies has another name)
            if inf is not None:
                got = proxies.lookup(self.proxy_dir, path, inf, us)
                if got is not None:
                    note_proxy(got[0], inf, got[1])
                    if got[3]:
                        self.proxied[path] = (*got, inf)
        if got is not None and w <= got[1][0] and h <= got[1][1]:
            return got[0], True, got[2]
        return path, False, 0

    def next_frame(self):
        """A new frame is being drawn: a stream another clip read for this one is not taken on further by the next clip
        of the same file (two clips of one video a second apart took turns pulling one stream forward and starting
        another - the first frames took 250 - 500 ms)."""
        self.frame += 1
        for key, job in list(self.opening.items()):
            if self.frame - job.seen > IDLE_FRAMES:          # (it began and drew nothing, or the playhead went elsewhere)
                self._leave(key)
        self._arrive()
        if self.lean:
            for s in [s for s in self.streams if s.job is None and self.frame - s.wanted() > IDLE_FRAMES]:
                self._drop(s)

    def showing(self, path, us):
        """A clip shows source time us of the file in this frame, whether or not it reads a picture for it: played slowly, one is kept for
        many frames (tween.Frames), and its stream is to be there for the next one."""
        for s in self.streams:
            if s.path == path and 0 <= s.index - s.index_of(us) <= 1:            # (at that picture, or at the one it is mixed with)
                s.held = self.frame

    def expect(self, coming):
        """[(path, source us, w, h)] of the videos whose first picture will be asked for soon, the next one first (startsahead.py), as it is
        known at this frame: a stream is opened for each on a thread of its own, and reads its first pictures. No more than
        _ahead_most() wait so, the nearest: a big file, opened long before it begins, gives way to what turns out to begin before it. None is
        opened where one that is open will soon be there reading on, or in place of one that is being shown. One not named any more begins
        now (get takes it), or is closed."""
        most, named = self._ahead_most(), {(path, round(us), w, h): (path, us, w, h) for path, us, w, h in coming}
        room, wanted = most - sum(k not in named and self.frame - job.seen <= 1 for k, job in self.opening.items()), []
        for key, what in named.items():
            if len(wanted) >= room:
                break
            if key in self.opening or not self._waits_there(*what):
                wanted.append(key)
        for key in [k for k in self.opening if k in named and k not in wanted]:
            self._leave(key)
        for i, key in enumerate(wanted):
            job = self.opening.get(key)
            if job is not None:
                job.seen = self.frame
                continue
            if len(self.opening) >= most:
                continue
            if len(self.opening) + sum(s.job is None and self.frame - s.wanted() <= 1 for s in self.streams) >= self._most():
                later = [k for k in wanted[i + 1:] if k in self.opening]
                if not later:
                    continue
                self._leave(later[-1])
            self._room()
            job = self.opening[key] = _Opening(*named[key], self.frame)
            self._in_order(wanted)
            if self.opener is None:
                self.todo = queue.SimpleQueue()
                self.opener = threading.Thread(target=self._open_ahead, args=(self.todo,), name="streams-ahead", daemon=True)
                self.opener.start()
            self.todo.put(job)

    def _in_order(self, keys):
        """What is opened is held in the order it begins in, keys' (before them what begins now): the last one is the furthest (_room)."""
        self.opening = {**{k: j for k, j in self.opening.items() if k not in keys}, **{k: self.opening[k] for k in keys if k in self.opening}}

    def _ahead_most(self):
        """How many streams may wait for their clip: AHEAD_STREAMS; one in a system short of memory (sysmem.low, or less than ROOM_BYTES
        left, which of 8 GB is not yet low); of an export none with less than that left - the cut opens it then, as if nothing had been
        known. (A preview has the one all the same: its RAM
        preview takes the memory down to there and lets go of its own, and it never has more than MAX_STREAMS.) Fewer at once, more again
        only after AHEAD_BACK_S: what is given up makes room, and would be opened again right away."""
        free, now = sysmem.available(), time.monotonic()
        little = free is not None and free[0] < ROOM_BYTES
        most = 0 if little and self.lean else 1 if little or sysmem.low() else AHEAD_STREAMS
        if most <= self.spared[0] or now - self.spared[1] > AHEAD_BACK_S:
            self.spared = most, now if most < AHEAD_STREAMS else 0.0
        return self.spared[0]

    def _waits_there(self, path, us, w, h):
        """Whether a stream that nothing shows now can be read on to source time us of the file (it is kept for that)."""
        rest = [s for s in self.streams if s.job is None and s.path == path and self.frame - max(s.read_in, s.held) > 1]
        inf = info(path) if rest else None                   # (known: a stream of it is open)
        if inf is None:
            return False
        size, yuv = stream_size(inf["w"], inf["h"], w, h), yuv_format(inf) if self.yuv else None
        for s in rest:
            if ((s.w, s.h) == size and s.yuv == yuv
                    and 0 <= s.index <= s.index_of(us) <= s.index + SCRUB_READ_ON):
                s.kept = self.frame
                return True
        return False

    def _open_ahead(self, todo):
        """The thread that opens them, one after the other (looking at a file, starting ffmpeg: 30 ms and more each)."""
        while (job := todo.get()) is not None:
            s = None
            with self.lock:
                job.begun = not job.left
            if job.begun:
                try:
                    path, _proxy, first = self.through_proxy(job.path, job.w, job.h, job.us)
                    inf = info(path)
                    if inf is not None and find_ffmpeg():
                        us = self._inside(path, max(0, job.us - first - US / inf["fps"]))       # (a frame early: no rounding asks for one before it)
                        s = self._new(path, us, *stream_size(inf["w"], inf["h"], job.w, job.h), inf, yuv_format(inf) if self.yuv else None)
                except OSError:                              # (ffmpeg could not be started: get() tries it itself, and says so)
                    pass
            with self.lock:
                job.stream, left = s, job.left
            job.done.set()
            if left and s is not None:
                s.close()

    def _arrive(self):
        """The streams opened meanwhile are put to the others (there is room for them: expect)."""
        for job in self.opening.values():
            if job.stream is not None and job.stream.job is None:
                job.stream.job, job.stream.used = job, self.clock
                self.streams.append(job.stream)

    def _leave(self, key, gone=False):
        """What was opened (or is being) for a clip to come is not wanted. gone: it is to be closed when this returns."""
        job = self.opening.pop(key)
        with self.lock:
            job.left, s = not (gone and job.begun), job.stream
        if not job.left:                                     # (just being opened: that is waited for, 30 ms)
            job.done.wait(STALL_S)
            with self.lock:
                job.left, s = True, job.stream
        if s is not None:
            if s in self.streams:
                self.streams.remove(s)
            s.close()

    def _begun(self, s):
        """The clip stream s was opened for has begun: it is a stream like the others."""
        self.opening = {k: j for k, j in self.opening.items() if j is not s.job}
        s.job = None

    def _take(self, src, us):
        """A picture of src at source time us is asked for: when a stream for it is just being opened, that one is waited for."""
        for job in self.opening.values():
            if job.path == src and job.seen != self.frame and -US / 10 <= us - job.us <= AHEAD_S * US:
                job.done.wait(STALL_S)
        self._arrive()

    @staticmethod
    def _inside(path, us, look=False):
        """us, or for a time after the file's last picture that picture's (as far as it is known, or found out now: look)."""
        end = _picture_end(path, us, look)
        return us if end is None else min(us, end[0])

    def get(self, path, us, w, h):
        """QImage of video `path` at source time us, at least w x h (or the source size)."""
        src, src_us = path, us
        if self.opening:
            self._take(path, us)
        path, proxy, first = self.through_proxy(path, w, h, us)
        us = self._inside(path, us - first)
        inf = info(path)
        if inf is None or not find_ffmpeg():
            return None
        recent = self.recent.setdefault(path, [])
        follows = any(0 < us - t <= FOLLOW_S * US for t in recent)
        recent.append(us)
        del recent[:-4]
        sw, sh = stream_size(inf["w"], inf["h"], w, h)
        yuv = yuv_format(inf) if self.yuv else None
        self.clock += 1
        best = None
        mine = [s for s in self.streams if s.path == path and (s.w, s.h) == (sw, sh) and s.yuv == yuv]
        if any(s.index_of(us) > s.index + AHEAD_S * s.fps and s.over() for s in mine):
            us = self._inside(path, us, look=True)           # (it holds the last picture: no other is started for the same)
        for s in mine:
            i = s.index_of(us)
            if self.frame and s.read_in == self.frame and i > s.index + 1:
                continue                             # (another clip's, this frame. The very next picture is not: a clip played backwards reads
                #                                      a stretch forwards at once, and 補格 two pictures)
            if s.job is not None and s.job.seen == self.frame:
                continue                             # (of a clip that is still to come: one played backwards came by it with its next stretch)
            if s.index <= i <= s.index + AHEAD_S * s.fps and (s.index >= 0 or i >= 0):
                if best is None or i - s.index < best[1] - best[0].index:
                    best = (s, i)
        if best is not None:
            s, i = best
            if s.job is not None:
                self._begun(s)
            img = s.read_to(i) if i > s.index else s.image
            if s.hw and s.index < i and s.died():          # (the card gave up part way: the CPU from there on, for this file)
                self.no_gpu.add(path)
                s.close()
                self.streams.remove(s)
                return self._start(path, us, sw, sh, inf, yuv)
            if img is not None:
                s.used = self.clock
                s.read_in = self.frame
                if proxy and path not in self.proxied.get(src, ()):
                    self._part_ahead(src, src_us, w, h, yuv)
                return img
        if not follows and ENGINE and not proxy and not self.lean and upright.mlt_can(path, inf.get("turn"), True) \
                and not inf.get("unlisted") and not inf.get("interlaced") and not inf.get("fields") and self._even(path):
            # a jump: the engine is quicker for one picture (a proxy starts in 50 ms). Not where the rate varies, or may: it takes another
            # picture than the stream (in_engine). Nor in an export: the next one starts a stream anyway, and the engine has other colours for
            # some files - so the first frame after a cut depended on whether its stream had been opened in time. And never of a file without a
            # list of its key frames (framecount.unlisted): it goes to a key frame after the place there as often as not. Nor of an interlaced one:
            # its picture is not the stream's (and has no comb where that is to stay)
            return None
        if self.preview and inf.get("unlisted"):
            scrub.times(upright.path_of(path), self.proxy_dir, True)             # (read in the background: where the next jumps begin is known then)
        if self.preview and inf.get("mixed"):
            inf = settled(path, self.proxy_dir) or inf       # (without interlaced pictures it may be read by the card from then on)
        return self._start(path, us, sw, sh, inf, yuv)

    def _even(self, path):
        """Whether the file is known to have a constant rate and no interlaced pictures."""
        inf = settled(path, self.proxy_dir)
        return inf is not None and not inf.get("uneven") and not combed(inf)

    def _group(self, path, inf, w, h):
        """(what kept pictures of the file at this size are filed under, the stream size, the YUV format)."""
        sw, sh = stream_size(inf["w"], inf["h"], w, h)
        yuv = yuv_format(inf) if self.yuv else None
        return (path, sw, sh, bool(yuv)), (sw, sh), yuv

    @staticmethod
    def _frame(inf, us):
        return math.floor(us * inf["fps"] / US + 1e-3)

    def keep(self, path, us, w, h, img):
        """The picture of `path` at source time us, asked for at w x h, is img (from a stream or the engine): kept for dragging
        back over it."""
        inf = info(path)
        if inf is not None and img is not None and self.kept.limit:
            self.kept.put(self._group(path, inf, w, h)[0], self._frame(inf, self._inside(path, us)), img)

    def kept_at(self, path, us, w, h):
        """The kept picture of exactly that frame, or None."""
        inf = info(path)
        if inf is None or not self.kept.limit:
            return None
        return self.kept.get(self._group(path, inf, w, h)[0], self._frame(inf, self._inside(path, us)))

    def scrub(self, path, us, w, h):
        """A picture to show at once while the playhead is dragged over source time us: (picture, whether it is that very frame),
        or None when there is none to be had quickly (the caller reads the frame as for a jump). The frame itself where it is
        kept, a stream is at it, or a preview proxy has it; else the last kept picture since the key frame before it; else that
        key frame, decoded now (and kept). None too while the file's key frames are not known yet."""
        proxied, proxy, _first = self.through_proxy(path, w, h, us)
        if proxy:
            img = self.get(path, us, w, h)                   # (a proxy starts in 50 ms)
            return (img, True) if img is not None else None
        inf = info(path)
        if inf is None or not find_ffmpeg():
            return None
        group, (sw, sh), yuv = self._group(path, inf, w, h)
        us = self._inside(path, us)
        frame = self._frame(inf, us)
        self._take_keys()
        img = self.kept.get(group, frame)
        if img is not None:
            return img, True
        for s in self.streams:                               # (dragged forwards slowly: the stream reads on)
            if s.path == path and (s.w, s.h) == (sw, sh) and s.yuv == yuv and 0 <= s.index <= s.index_of(us) <= s.index + SCRUB_READ_ON:
                img = s.read_to(s.index_of(us))
                if img is not None:
                    self.clock += 1
                    s.used = self.clock
                    self.kept.put(group, frame, img)
                    return img, True
        key_us = scrub.before(upright.path_of(path), us, self.proxy_dir, inf.get("unlisted", False))
        if key_us is None:                                   # (the file's key frames are being read: a moment later)
            return None
        first = self._frame(inf, key_us)
        keys = group + ("key",)                              # (apart from the frames: a key frame's picture may be the frame after it)
        near = self.kept.nearest(group, first, frame) or self.kept.nearest(keys, first, first)
        if near is not None:
            return near[1], False
        img = self._key(path, key_us, sw, sh, inf, yuv)
        if img is None:
            img = self._one(path, key_us, sw, sh, inf, yuv)
        if img is None:
            return None
        self.kept.put(keys, first, img)
        return img, False

    def _take_keys(self):
        """The key frames decoded meanwhile go to the kept pictures."""
        run = self.keys
        if run is not None:
            for us, img in run.take():
                self.kept.put((run.path, run.w, run.h, bool(run.yuv), "key"), self._frame(run.inf, us), img)

    def _card(self, path, inf, w):
        """How the card decodes the file at width w (gpu.decode_on_gpu); None or False: the CPU does (an interlaced file always: framecount.UNCOMB, and
        one that may have interlaced pictures; also one whose comb stays, which a card's scaler may take for two pictures)."""
        return (path not in self.no_gpu and not combed(inf) and upright.on_card(inf.get("turn", 0))
                and gpu.decode_on_gpu(inf["codec"], inf if self.preview else None, w < inf["w"]))

    def _key(self, path, us, w, h, inf, yuv):
        """The picture of the key frame at source time us, and those round it in the background (KeyRun): None where the card decodes
        the file (it is quick), or when that key frame did not come."""
        if path in self.no_keys or alpha_decoder(inf) or self._card(path, inf, w):
            return None
        times = scrub.times(upright.path_of(path), self.proxy_dir, inf.get("unlisted", False))
        if not times:
            return None
        i = min(bisect.bisect_left(times, us), len(times) - 1)
        run = self.keys
        if run is None or run.what != (path, w, h, yuv) or not run.coming(i):
            if run is not None:
                run.close()
            size = YuvImage.size(w, h) if yuv else w * h * 4
            n = max(1, min(KEYS_ON, self.kept.limit // size // 3))                   # (never so many that they push each other out)
            group = (path, w, h, bool(yuv), "key")
            have = {k for k in range(max(0, i - n), min(len(times), i + n)) if self.kept.get(group, self._frame(inf, times[k])) is not None}
            end, start = i + 1, i                                                    # (up to the first one there already, both ways)
            while end < min(len(times), i + n) and end not in have:
                end += 1
            while start > max(0, i - n) and start - 1 not in have:
                start -= 1
            run = self.keys = KeyRun(path, times, [(i, end)] + ([(start, i)] if start < i else []), w, h, inf, yuv)
        came = run.wait(i)
        self._take_keys()
        if not came:
            self.no_keys.add(path)
            run.close()
            self.keys = None
        return self.kept.get((path, w, h, bool(yuv), "key"), self._frame(inf, times[i]))

    def _one(self, path, us, w, h, inf, yuv):
        """The picture of the key frame at source time us (scrub.before's), from an ffmpeg that decodes only it; None when it
        cannot."""
        decoder = alpha_decoder(inf)
        hw = not decoder and self._card(path, inf, w)
        cmd = Stream.command(path, us, w, h, inf["fps"], hw, inf["matrix"], decoder, inf["codec"], yuv)
        cmd[cmd.index("-f"):cmd.index("-f")] = ["-frames:v", "1"]
        if not hw:                                           # (decoding on many threads, ffmpeg gives its first picture only once each has one:
            cmd[cmd.index("-i"):cmd.index("-i")] = ["-threads", "1"]       # a tablet 260 ms, this way 190)
        size = YuvImage.size(w, h) if yuv else w * h * 4
        try:
            raw = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20,
                                 creationflags=NO_WINDOW).stdout
        except (OSError, subprocess.SubprocessError):
            raw = b""
        if len(raw) < size:
            if hw:                                           # the card could not: the CPU does it from now on
                self.no_gpu.add(path)
                return self._one(path, us, w, h, inf, yuv)
            return None
        if yuv:
            return YuvImage(w, h, yuv["matrix"], yuv["full"], bytearray(raw[:size]))
        return QImage(raw, w, h, w * 4, QImage.Format_RGBA8888).copy()

    def prefetch(self, path, us, w, h, seconds=0.5, stop=lambda: False):
        """Have a stream of path at source time us (started now unless one is there) with the
        next `seconds` decoded, so playing from us reads them at once (stop(): give up)."""
        path, _proxy, first = self.through_proxy(path, w, h, us)
        us = self._inside(path, us - first)
        inf = info(path)
        if inf is None or not find_ffmpeg() or stop():
            return
        sw, sh = stream_size(inf["w"], inf["h"], w, h)
        yuv = yuv_format(inf) if self.yuv else None
        s = next((s for s in self.streams if s.path == path and (s.w, s.h) == (sw, sh) and s.yuv == yuv
                  and s.index <= s.index_of(us) <= s.index + len(s.ahead)), None)
        if s is None:
            if self._start(path, us, sw, sh, inf, yuv) is None:
                return
            s, us = self.streams[-1], self._inside(path, us)
        self.recent.setdefault(path, []).append(us)
        s.fill(math.ceil(seconds * s.fps) + 1, stop)

    def _part_ahead(self, src, us, w, h, yuv):
        """A stream reading a part of a proxy that is being made comes near the part's end: the next part's stream is started
        now, so that the picture after the last one is there when it is asked for (a stream takes 50 ms and more to start)."""
        inf = info(src)
        nxt = inf and proxies.part_after(self.proxy_dir, src, inf, us)
        if not nxt or nxt[1] > PART_AHEAD_S * US:
            return
        path, size, _first = nxt[0]
        if w > size[0] or h > size[1] or any(s.path == path for s in self.streams):
            return
        note_proxy(path, inf, size)
        sw, sh = stream_size(size[0], size[1], w, h)
        self._room()
        s = Stream(path, 0, sw, sh, inf["fps"], None, "auto", None, "h264", yuv)
        s.used = self.clock
        self.streams.append(s)

    def _drop(self, s):
        s.close()
        self.streams.remove(s)

    def _most(self):
        """How many streams there may be: a preview's few, an export's as many as it needs (in a system short of memory it goes on with
        few, slowly)."""
        if not self.lean:
            return MAX_STREAMS
        free = sysmem.available()
        return MOST_STREAMS if free is None or free[0] >= ROOM_BYTES else MAX_STREAMS

    def _room(self):
        """Room for one more stream: of MAX_STREAMS and more those go that nothing was read from for this frame or the last one, the one
        used longest ago first. Then, once there are as many as there may be, those of clips to come, the furthest first, and only then
        one that is being shown."""
        while (n := len(self.streams) + sum(j.stream is None or j.stream.job is None for j in self.opening.values())) >= MAX_STREAMS:
            idle = [s for s in self.streams if s.job is None and self.frame - s.wanted() > 1]        # (n: with those just being opened)
            if not idle:
                if n < self._most():
                    return
                if self.opening:
                    self._leave(next(reversed(self.opening)), gone=True)
                    continue
                idle = self.streams
            self._drop(min(idle, key=lambda s: s.used))

    def _start(self, path, us, w, h, inf, yuv=None):
        """The picture at source time us from a stream started there; None when there is none to be had."""
        img, end = None, _picture_end(path, us, look=False)
        if end is None or us < end[0]:
            img = self._stream(path, us, us, w, h, inf, yuv)
            if img is None:
                end = _picture_end(path, us, look=True)
        if img is None and end is not None:
            last, key = end
            if us >= last:                       # nothing comes after the last picture: that one stays
                img = self._stream(path, last, last, w, h, inf, yuv, True)
            if img is None:                      # from the key frame before it: ffmpeg finds none after it in an MPEG-TS, and the end of a
                img = self._stream(path, key, min(us, last), w, h, inf, yuv, us >= last)     # recording that was cut off cannot be decoded
        if img is not None:                                                                  # (the last one that can)
            return img
        if not alpha_decoder(inf) and self._card(path, inf, w):
            self.no_gpu.add(path)                # the card could not: the CPU does it from now on
            return self._start(path, us, w, h, inf, yuv)
        return None

    def _new(self, path, us, w, h, inf, yuv):
        """A stream of the file from source time us on."""
        decoder = alpha_decoder(inf)
        hw = not decoder and self._card(path, inf, w)
        return Stream(path, us, w, h, inf["fps"], hw, inf["matrix"], decoder, inf["codec"], yuv)

    def _stream(self, path, start_us, us, w, h, inf, yuv, last=False):
        """The picture at source time us (last: the file's last one) from a stream started at start_us, which stays; None when nothing came."""
        self._room()
        s = self._new(path, start_us, w, h, inf, yuv)
        img = s.read_last(us) if last else s.read_to(max(0, s.index_of(us)))
        if img is None or (last and s.hw and s.died()):            # (the card gave up before it got to the last one)
            s.close()
            return None
        s.used = self.clock
        s.read_in = self.frame
        self.streams.append(s)
        return img

    def close(self):
        for key in list(self.opening):
            self._leave(key)
        if self.opener is not None:
            self.todo.put(None)
            self.opener.join(STALL_S)
            self.opener = None
        if self.keys is not None:
            self.keys.close()
            self.keys = None
        for s in self.streams:
            s.close()
        self.streams.clear()
