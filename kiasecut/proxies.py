"""Preview proxies (預覽代理檔): a small, short-GOP copy of a long-GOP video that the preview reads when the playhead jumps.

A camera or screen-capture file keeps one key frame every few seconds (HEVC, 2.5 s = 250 frames in a test file). Showing a frame
after a jump means decoding from the key frame before it, so scrubbing such a file costs 0.2-0.3 s a picture, however little the
timeline does with it - a cut that changes nothing about the picture does not help. A copy made once with a key frame every
10 frames, at most 540 lines, with the same frame rate and time line, takes about 0.05 s a jump.

The preview only: videoreader.Readers(proxy_dir) asks for it, exports build their readers without and read the original. A proxy
is used only where the picture asked for is no bigger than it (the 預覽畫質 1/2× and 1/4× of a 1080 file; 1× reads the file).

Which files get one: pictures of 720 lines and more whose key frames are more than a second apart (read from the first half
minute). Nothing is made when the 設定 switch is off (`enabled`) or ffmpeg cannot.

Made in parts (CHUNK_S seconds each, `video-<key>-<n>.mp4`), and a part is read as soon as it is there - a new file does not have
to be waited for. The order: the part the playhead is in and its neighbours (lookup() is told where pictures are asked for), then
what the timeline uses of the file (used()), then the rest. One ffmpeg writes part after part (its segment muxer) for as long as
the next part is the one wanted: a part started on its own decodes from the key frame before it, and making every part so took
half as long again as the whole file in one go. It is stopped, and another started where the playhead is, only when what is
wanted first is somewhere else. When every part is made they are put together, without encoding
again, into the one file `video-<key>.mp4` - what a proxy was before there were parts, so those made earlier are read as they
are - and the parts are removed. `video-<key>.json` says what the parts are while they are being made.

Not in the way of playing: nothing is encoded while the preview plays or the playhead is moved (activity(), told by the player):
the ffmpeg at work is stopped where it is (SIGSTOP; on Windows the process is suspended) and goes on REST_S after the last of it,
always at low priority.

On the graphics card where it can be (recipes()): the card's decoder scales the pictures (gpu.hwdecode, as the preview's own
streams) and its encoder writes them - h264_vaapi, h264_qsv, h264_nvenc, h264_amf, Windows' h264_mf, x264 when there is none.
Measured on an Iris Xe, all on the card against x264 on the CPU: 12 s of 4K HEVC 2.6 s against 5.5 s, 20 s of 1080p H.264 1.6 s
against 2.8 s (what is left is the decoding). A part that fails one way is made the next way (the CPU's last), and a file whose
parts were not all made the same way is not put together (its parts are read, as while they were made).
"""
import atexit
import glob
import hashlib
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import threading
import time

from . import gpu, upright
from .build import find_ffmpeg, find_ffprobe
from .framecount import CARD, INPUT, INPUT_UNLISTED, before_middle, combed, counted, early_us, uncomb

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOW_PRIORITY = getattr(subprocess, "IDLE_PRIORITY_CLASS", 0)
MAX_LINES = 540               # a proxy is at most this tall
MIN_LINES = 720               # smaller pictures decode fast enough
GOP_S = 1.0                   # key frames further apart than this make a file worth a proxy
GOP_FRAMES = 10               # the proxy's own
CHUNK_S = 4.0                 # a part's length (a whole number of frames: Job.frames)
REST_S = 1.0                  # encoding goes on this long after the preview last played or jumped
NEAR = (0, 1, -1, 2)          # the parts made first, counted from the one the playhead is in
QP = 27
enabled = True                # the 設定 switch

_lock = threading.Lock()
_wanted = {}                  # path (its name: upright.named) -> Job (queued, being made or made) / False (not worth it, or failed)
_queue = []                   # the Jobs not yet finished
_running = [False]
_active = [0.0]               # time.monotonic() of the preview's last playing or jumping
_child = [None]               # the ffmpeg at work
_focus = [0]                  # counts lookups: the Job looked at last goes first
_used = {}                    # path (its name) -> [(from, to)] source times in microseconds the timeline shows (used())


def key(path, turn=0, uneven=False, unlisted=False, interlaced=False, fields=False, flagged=False):
    path = upright.path_of(path)
    st = os.stat(path)
    turned = f"|{turn}" if turn else ""                  # (those made of a turned file before its turn was looked at are not upright)
    turned += "|counted" if uneven else ""               # (those made of a file whose rate varies before framecount.py show other pictures than it)
    turned += "|unlisted" if unlisted else ""            # (nor do those of a file without a list of its key frames: a frame late, or a key frame's picture)
    turned += "|interlaced" if interlaced else ""        # (and those of an interlaced file had its comb in them)
    turned += "|fields" if fields else ""                # (one that has it on purpose, 不去交錯: beside the other, which clips without it read)
    turned += "|flagged" if flagged else ""              # (and those of one with some interlaced pictures had the comb of these)
    return hashlib.sha1(f"{path}|{st.st_size}|{st.st_mtime_ns}{turned}".encode("utf-8")).hexdigest()[:16]


def proxy_path(proxy_dir, path, turn=0, uneven=False, unlisted=False, interlaced=False, fields=False, flagged=False):
    try:
        return os.path.join(proxy_dir, f"video-{key(path, turn, uneven, unlisted, interlaced, fields, flagged)}.mp4")
    except OSError:
        return None


def _ffprobe():
    return find_ffprobe()


def key_frame_gap(path, seconds=30):
    """The longest time between key frames in the first `seconds` of the file's picture (None: unknown)."""
    try:
        r = subprocess.run([_ffprobe(), "-v", "error", "-select_streams", "v:0", "-read_intervals", f"%+{seconds}",
                            "-skip_frame", "nokey", "-show_entries", "frame=pts_time", "-of", "csv=p=0", path],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, creationflags=NO_WINDOW)
        # (one a line. A comma follows it where the frame has more to it that was not asked for, how it is to be turned, say, or an encoder's
        # words in the first one: ffprobe 6.1 does so, and a turned file, all of whose frames have that, never got a proxy)
        ts = sorted(float(x) for x in (line.partition(",")[0].strip() for line in r.stdout.splitlines()) if x.replace(".", "", 1).replace("-", "", 1).isdigit())
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if len(ts) < 2:
        return None
    return max(b - a for a, b in zip(ts, ts[1:]))


def duration(path):
    """The length of the file's pictures in seconds - its video stream's, which a sound longer than them does not stretch
    (else the file's: a container that does not say) - None: unknown."""
    def probe(*what):
        try:
            r = subprocess.run([_ffprobe(), "-v", "error", *what, "-of", "csv=p=0", path], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60, creationflags=NO_WINDOW)
            d = float(r.stdout.strip().split()[0].rstrip(","))
            return d if d > 0 else None
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            return None
    return probe("-select_streams", "v:0", "-show_entries", "stream=duration") or probe("-show_entries", "format=duration")


def wanted(inf):
    """Whether the file (videoreader.info) gets a proxy if its key frames are far enough apart."""
    return bool(inf and not inf.get("alpha") and inf["h"] >= MIN_LINES)


def worth(inf, path):
    """Whether the file (videoreader.info) is worth a proxy."""
    if not wanted(inf):
        return False
    gap = key_frame_gap(path)
    return gap is not None and gap > GOP_S


# -- how a part is encoded ----------------------------------------------------------------------------------------------
# encoder -> its arguments for the proxy's quality (a key frame every GOP_FRAMES frames and no B frames are added to all)
ENCODERS = {
    "h264_vaapi": ["-qp", str(QP)],
    "h264_qsv": ["-preset", "veryfast", "-global_quality", str(QP)],
    "h264_nvenc": ["-preset", "p1", "-rc", "constqp", "-qp", str(QP)],
    "h264_amf": ["-usage", "transcoding", "-quality", "speed", "-rc", "cqp", "-qp_i", str(QP), "-qp_p", str(QP)],
    "h264_mf": ["-hw_encoding", "1", "-rate_control", "quality", "-quality", "60"],
    "libx264": ["-preset", "ultrafast", "-crf", str(QP)],
}
TAGS = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
# (the card's own pictures cannot take -colorspace, which would put a CPU filter in their way: the tags are written into the stream)
STREAM_TAGS = ["-bsf:v", "h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1:video_full_range_flag=0"]


def _vaapi_device():
    return (sorted(glob.glob("/dev/dri/renderD*")) or ["/dev/dri/renderD128"])[0]


def _encodes(name):
    """Whether ffmpeg encodes with `name` here (tried once on a few frames; h264_vaapi on pictures sent up to the card)."""
    if name == "libx264":
        return True
    pre, vf = [], "format=nv12"
    if name == "h264_vaapi":
        if not (sys.platform.startswith("linux") and gpu.hwdecode() == "vaapi"):
            return False
        pre, vf = ["-vaapi_device", _vaapi_device()], "format=nv12,hwupload"
    return gpu._works("enc_" + name, [*pre, "-f", "lavfi", "-i", "testsrc2=s=256x256:r=25:d=0.2", "-vf", vf, "-c:v", name,
                                      *ENCODERS[name], "-g", str(GOP_FRAMES), "-bf", "0", "-f", "null", "-"])


def encoder():
    """The H.264 encoder proxies are written with: the card's when GPU 加速 is on and one works here (found once), else x264."""
    if not gpu.enabled:
        return "libx264"
    order = (("h264_nvenc", "h264_qsv", "h264_amf", "h264_mf") if sys.platform == "win32" else
             ("h264_nvenc", "h264_vaapi", "h264_qsv", "h264_amf"))
    return next((name for name in order if _encodes(name)), "libx264")


def recipes(inf):
    """The ways a part of the file (videoreader.info) is made here, the quickest first: (how it is decoded and scaled, the encoder).
    Decoded "vaapi" / "d3d11va" / "qsv" / "cuda": on the card, which scales too (the file must be one its decoder takes), or
    None: on the CPU. The last one is always the CPU with x264. A video stored turned (upright.py) is decoded on the CPU: ffmpeg
    turns only those pictures itself, and turned by a filter instead, the proxy would still say that it is to be turned. So is an
    interlaced one (framecount.UNCOMB), with its comb or without, and one with some interlaced pictures."""
    enc = encoder()
    ways = []
    kind = None
    if gpu.enabled and not inf.get("turn") and not combed(inf) and inf.get("pix") in gpu.HW_PIXELS and inf.get("codec") in gpu.HEAVY_CODECS | {"h264"}:
        kind = "cuda" if gpu.cuda() else gpu.hwdecode()
    if kind:
        ways.append((kind, enc))
    if enc != "libx264":
        ways.append((None, enc))
    ways.append((None, "libx264"))
    return ways


def command(path, out, fps, lines, matrix, start=None, frames=None, way=(None, "libx264"), size=None, codec="h264", parts=None, unlisted=None, early=0, comb=""):
    """The ffmpeg command making the proxy: same frame rate and times, each frame the picture the file itself shows there
    (framecount.py), a key frame every GOP_FRAMES frames. start (seconds),
    frames: only that many frames of it, from the frame at `start` on; way: one of recipes(); size: the proxy's (w, h), needed
    with a card; codec: the file's (Quick Sync's decoder wants it named). parts (a part's frames, the first one's number, the
    file listing the finished ones): written as parts, `out` being their pattern (%d: the number), each with times from 0.
    unlisted: of a file without a list of its key frames (framecount.unlisted), the time it begins at, in microseconds. early, comb: of
    one with interlaced pictures, framecount.early_us and uncomb (not where a card decodes)."""
    kind, enc = way
    cmd = [find_ffmpeg(), "-v", "error", "-nostdin", "-y"]
    to709 = f"in_color_matrix={matrix}:out_color_matrix=bt709:out_range=tv"
    sent = "yuv420p" if enc == "libx264" else "nv12"
    tags = TAGS
    if kind == "vaapi" and enc == "h264_vaapi":          # the pictures never leave the card
        cmd += gpu.hw_input(kind)
        named = "" if matrix == "auto" else f"setparams=colorspace={'bt709' if matrix == 'bt709' else 'smpte170m'},"
        vf = f"{named}scale_vaapi=w={size[0]}:h={size[1]}:format=nv12:out_color_matrix=bt709:out_range=tv"
        tags = STREAM_TAGS
    elif kind:                                           # decoded and scaled on the card, then as from the CPU
        cmd += ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"] if kind == "cuda" else gpu.hw_input(kind, codec)
        scaled = (f"scale_cuda=w={size[0]}:h={size[1]}:format=nv12,hwdownload,format=nv12" if kind == "cuda"
                  else gpu.hw_scale(kind, *size))
        vf = f"{scaled},scale={to709},format={sent}"
    else:
        vf = f"scale=-2:{lines}:{to709},format={sent}"
    if enc == "h264_vaapi" and kind != "vaapi":
        cmd += ["-vaapi_device", _vaapi_device()]
        vf += ",hwupload"
    first = round((start or 0) * fps)
    cmd += [*(CARD if kind else []), *(INPUT if unlisted is None else INPUT_UNLISTED)]
    if unlisted is not None:
        from . import scrub                              # (it imports this module)
        at = scrub.begin(path, max(0, before_middle(fps, first) - early), unlisted)
        cmd += ["-ss", f"{at / 1e6:.6f}"] if at > 0 else []
    elif start is not None:
        cmd += ["-ss", f"{max(0.0, first / fps - 0.000002 - early / 1e6):.6f}"]
    vf = f"{'' if kind else comb}{counted(fps, first, unlisted or 0)},setpts=N,{vf}"          # (its times are from 0 on, a part's too)
    cmd += ["-i", path, "-map", "0:v:0", "-an", "-sn", "-dn"]
    if frames is not None:
        cmd += ["-frames:v", str(frames)]
    # (-r changes no frame here: they come at that rate already. It gives them a finer unit of time - with a frame as the unit the segment
    # muxer began a part of a 26.63 file one frame early)
    cmd += ["-vf", vf, "-fps_mode", "cfr", "-r", f"{fps:.6f}", "-c:v", enc, *ENCODERS[enc], "-g", str(GOP_FRAMES), "-bf", "0", *tags]
    if parts is None:
        return cmd + ["-movflags", "+faststart", "-f", "mp4", out]
    each, number, listing = parts
    return cmd + ["-force_key_frames", f"expr:eq(mod(n,{each}),0)", "-f", "segment", "-segment_time", f"{each / fps:.6f}",
                  "-segment_time_delta", f"{0.5 / fps:.6f}", "-reset_timestamps", "1", "-segment_start_number", str(number),
                  "-segment_format", "mp4", "-segment_format_options", "movflags=+faststart",
                  "-segment_list", listing, "-segment_list_type", "csv", out]


# -- the parts of a file -------------------------------------------------------------------------------------------------
class Job:
    """A file's proxy being made: its parts, which are there, and what is wanted first."""

    def __init__(self, path, out, inf, lines, size):
        self.name, self.path = path, upright.path_of(path)
        self.out, self.inf, self.lines, self.size = out, inf, lines, size
        self.fps = inf["fps"]
        self.unlisted = inf["start"] if inf.get("unlisted") else None                 # (command)
        self.early = early_us(inf)                               # (command)
        self.frames = max(1, round(CHUNK_S * self.fps / GOP_FRAMES)) * GOP_FRAMES     # a part's frames: whole GOPs, a part starts with a key frame
        self.count = None                                        # how many parts (None: the file has not been looked at yet)
        self.done = {}                                           # part -> the way it was made ("vaapi/h264_vaapi", "cpu/libx264", ...)
        self.missing = set()                                     # the last part when ffmpeg made nothing of it (the file's length said more than its pictures give): the file is read there
        self.near = None                                         # the part the playhead was last in
        self.asked = 0                                           # _focus when it was
        self.joined = False                                      # the proxy file is there, whole
        self.ways = None                                         # recipes(inf) still to be tried, the quickest first

    def part(self, n):
        return f"{self.out[:-4]}-{n}.mp4"

    def notes(self):
        return self.out[:-4] + ".json"

    def start(self, n):
        return n * self.frames / self.fps

    def at(self, us):
        return max(0, int(math.floor(us * self.fps / 1e6 + 1e-3)) // self.frames)

    def next(self):
        """The part to make now: near the playhead, then what the timeline uses, then the rest in order (None: all are there)."""
        left = [n for n in range(self.count) if n not in self.done and n not in self.missing]
        if not left:
            return None
        todo = set(left)
        if self.near is not None:
            for d in NEAR:
                if self.near + d in todo:
                    return self.near + d
        for a, b in _used.get(self.name, ()):
            for n in range(self.at(a), min(self.count - 1, self.at(b)) + 1):
                if n in todo:
                    return n
        return left[0]

    def rank(self, n):
        """How soon part n is wanted: 0 near the playhead, 1 shown by the timeline, 2 the rest."""
        if self.near is not None and n - self.near in NEAR:
            return 0
        if any(self.at(a) <= n <= self.at(b) for a, b in _used.get(self.name, ())):
            return 1
        return 2

    def elsewhere(self, n):
        """Whether, while part n is being written (n + 1 comes after it), a part that is wanted sooner waits somewhere else."""
        want = self.next()
        return want is not None and want not in (n, n + 1) and self.rank(want) < self.rank(n)

    def save(self):
        try:
            with open(self.notes(), "w", encoding="utf-8") as fh:
                json.dump({"frames": self.frames, "count": self.count, "done": {str(n): w for n, w in self.done.items()},
                           "missing": sorted(self.missing)}, fh)
        except OSError:
            pass

    def load(self):
        """What an earlier run made of it (the parts that are still there, cut the same way)."""
        try:
            with open(self.notes(), encoding="utf-8") as fh:
                d = json.load(fh)
            if d.get("frames") != self.frames or d.get("count") != self.count:
                return
            self.done = {int(n): w for n, w in d.get("done", {}).items() if os.path.exists(self.part(int(n)))}
            self.missing = {int(n) for n in d.get("missing", [])}
        except (OSError, ValueError, TypeError, AttributeError):
            pass


def _suspend(proc, stop):
    """Stop the process where it is (stop) or let it go on. False when this system cannot."""
    try:
        if sys.platform == "win32":
            import ctypes
            fn = ctypes.windll.ntdll.NtSuspendProcess if stop else ctypes.windll.ntdll.NtResumeProcess
            return fn(ctypes.c_void_p(int(proc._handle))) == 0
        os.kill(proc.pid, signal.SIGSTOP if stop else signal.SIGCONT)
        return True
    except (OSError, AttributeError, ValueError):
        return False


_held = [False]                  # a video is being exported: nothing is encoded till it is over (hold())


def _resting():
    return not _held[0] and time.monotonic() - _active[0] >= REST_S


def hold(on):
    """A video is being exported (on) or is over: no proxy is encoded meanwhile - one being made is stopped as when the
    preview plays."""
    _held[0] = bool(on)
    activity()


def quietly(cmd):
    """The command cmd, run so that it leaves the processor to others."""
    if sys.platform != "win32":
        if shutil.which("nice"):
            cmd = ["nice", "-n", "15"] + cmd
        if shutil.which("setpriv"):                      # (it ends with this program: a stopped ffmpeg would stay for good after a crash)
            cmd = ["setpriv", "--pdeathsig", "KILL"] + cmd
    return cmd


def attend(proc, over):
    """Wait for proc, stopped where it is while the preview plays or jumps, or a video is exported. What it ended with; None: it was ended here,
    because over(whether it is stopped), called now and then, answered True."""
    stopped = False
    try:
        while True:
            try:
                return proc.wait(timeout=0.05)
            except subprocess.TimeoutExpired:
                pass
            if over(stopped):
                if stopped:
                    _suspend(proc, False)
                proc.kill()
                proc.wait()
                return None
            rest = _resting()
            if stopped and rest:
                _suspend(proc, False)
                stopped = False
            elif not stopped and not rest:
                stopped = _suspend(proc, True)
    finally:
        if stopped and proc.poll() is None:
            _suspend(proc, False)


def _run(cmd, watch=None):
    """Run ffmpeg at low priority, stopped while the preview plays or jumps. True when it ended well. watch(): called now and
    then while it runs; when it answers True the run is ended there (and was not well)."""
    proc = subprocess.Popen(quietly(cmd), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=NO_WINDOW | LOW_PRIORITY)
    _child[0] = proc
    try:
        return attend(proc, lambda _stopped: not enabled or (watch is not None and watch())) == 0
    finally:
        _child[0] = None


@atexit.register
def _stop_child():
    proc = _child[0]
    if proc is not None and proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _frames(path):
    """How many frames an MP4's picture stream says it has (None: unknown)."""
    try:
        r = subprocess.run([_ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=nb_frames", "-of", "csv=p=0",
                            path], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, creationflags=NO_WINDOW)
        return int(r.stdout.strip().split()[0])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def _make_whole(job):
    """Make the proxy of a file of one part, in one go. False when no way worked."""
    part = job.out + ".part"
    while True:
        way = job.ways[0]
        cmd = command(job.path, part, job.fps, job.lines, job.inf["matrix"], way=way, size=job.size, codec=job.inf.get("codec", "h264"),
                      unlisted=job.unlisted, early=job.early, comb=uncomb(job.inf))
        try:
            ok = _run(cmd) and os.path.getsize(part) > 0
        except (OSError, subprocess.SubprocessError):
            ok = False
        if ok and enabled:
            os.replace(part, job.out)
            with _lock:
                job.done[0] = f"{way[0] or 'cpu'}/{way[1]}"
            return True
        _remove(part)
        if not enabled or len(job.ways) == 1:
            return False
        job.ways.pop(0)


def _make_parts(job, first):
    """Make part `first` and those after it up to the next one that is there, with one ffmpeg, each read as soon as it is written.
    It ends early when a part wanted sooner waits somewhere else, or another file was looked at. Returns how many parts it made;
    0 with job.ways down to one means nothing can make this part."""
    with _lock:
        last = first
        while last + 1 < job.count and last + 1 not in job.done and last + 1 not in job.missing:
            last += 1
    stem = job.out[:-4]
    pattern, listing = stem + "-%d.seg", stem + ".list"
    made = [0]
    way = job.ways[0]
    label = f"{way[0] or 'cpu'}/{way[1]}"
    bad = [False]

    def take():
        """Parts the listing says are finished: under their names, and read from now on."""
        try:
            with open(listing, encoding="utf-8") as fh:
                names = [line.split(",")[0] for line in fh if "," in line]
        except OSError:
            return
        for name in names[made[0]:]:
            n = first + made[0]
            seg = os.path.join(os.path.dirname(stem), name)
            if made[0] == 0 and n < job.count - 1 and _frames(seg) != job.frames:
                bad[0] = True                            # (an encoder that does not cut where it is told: its parts are no use)
                return
            if n == job.count - 1 and not _frames(seg):
                return                                   # (a file without a picture in it: the length said more than the pictures give. The original is read there)
            try:
                os.replace(seg, job.part(n))
            except OSError:
                bad[0] = True
                return
            with _lock:
                job.done[n] = label
            made[0] += 1
            job.save()

    def watch():
        take()
        if bad[0]:
            return True
        with _lock:
            other = max(_queue, key=lambda j: j.asked)
            if other is not job and (other.count is None or (other.near is not None and other.next() is not None
                                                             and other.rank(other.next()) == 0)):
                return True                              # (another file is being looked at now)
            return job.elsewhere(first + made[0])

    for old in glob.glob(glob.escape(stem) + "-*.seg") + [listing]:
        _remove(old)
    frames = (last - first + 1) * job.frames             # (the file's last picture may be there for a frame more than its length says: no part of its own)
    cmd = command(job.path, pattern, job.fps, job.lines, job.inf["matrix"], job.start(first), frames, way, job.size,
                  job.inf.get("codec", "h264"), (job.frames, first, listing), job.unlisted, job.early, uncomb(job.inf))
    try:
        _run(cmd, watch)
    except (OSError, subprocess.SubprocessError):
        pass
    if enabled and not bad[0]:
        take()                                           # (the last one, listed as ffmpeg ended)
    for old in glob.glob(glob.escape(stem) + "-*.seg") + [listing]:
        _remove(old)
    if (bad[0] or (made[0] == 0 and enabled)) and len(job.ways) > 1 and not (first == job.count - 1 and job.done):
        with _lock:
            stopped_for_other = not bad[0] and (job.elsewhere(first) or max(_queue, key=lambda j: j.asked) is not job)
        if not stopped_for_other:
            job.ways.pop(0)                              # (this way does not work for the file: the next one from here on)
    return made[0]


def _join(job):
    """Put the parts together into the proxy file, without encoding again, and remove them. Left as parts when they were not all
    made the same way (their streams differ) or ffmpeg cannot."""
    with _lock:
        ways = set(job.done.values())
        parts = [job.part(n) for n in sorted(job.done)]
    if len(ways) != 1 or not parts:
        return False
    listing = job.out[:-4] + ".txt"
    part = job.out + ".part"
    try:
        with open(listing, "w", encoding="utf-8") as fh:
            for p in parts:
                fh.write("file '" + p.replace("\\", "/").replace("'", "'\\''") + "'\n")
        ok = _run([find_ffmpeg(), "-v", "error", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", listing, "-c", "copy",
                   "-movflags", "+faststart", "-f", "mp4", part]) and os.path.getsize(part) > 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    _remove(listing)
    if not ok:
        _remove(part)
        return False
    os.replace(part, job.out)
    with _lock:
        job.joined = True
    for p in parts:
        _remove(p)
    _remove(job.notes())
    return True


def _prepare(job):
    """Look at the file: whether it is worth a proxy, and how many parts it has. False when it gets none."""
    if not worth(job.inf, job.path):
        return False
    long_ = duration(job.path)
    if not long_:
        return False
    long_ += job.inf.get("late", 0) / 1e6                # (its frames are counted from where the file begins, its sound too)
    count = max(1, math.ceil(long_ * job.fps / job.frames - 1e-6))
    ways = recipes(job.inf)
    os.makedirs(os.path.dirname(job.out), exist_ok=True)
    with _lock:
        job.count, job.ways = count, ways
        job.load()
    return True


def _work():
    while True:
        with _lock:
            if not _queue or not enabled:
                _running[0] = False
                return
            job = max(_queue, key=lambda j: j.asked)     # (the file looked at last)
        if not _resting():                               # (nothing is started while the preview plays)
            time.sleep(0.05)
            continue
        failed = False
        try:
            if job.count is None and not _prepare(job):  # (looked at here: the preview does not wait for ffprobe)
                failed = True
            elif job.count == 1:
                if _make_whole(job):
                    with _lock:
                        job.joined = True
                        _queue.remove(job)
                elif enabled:
                    failed = True
            else:
                with _lock:
                    n = job.next()
                if n is None:
                    _join(job)                            # (or it stays in parts)
                    with _lock:
                        _queue.remove(job)
                    continue
                ways = len(job.ways)
                if not _make_parts(job, n) and enabled and len(job.ways) == ways:
                    with _lock:
                        other = job.elsewhere(n) or max(_queue, key=lambda j: j.asked) is not job
                    if other:
                        continue                          # (it was only stopped for something wanted sooner)
                    if n == job.count - 1 and n > 0:      # (the file's length said more than its pictures give)
                        with _lock:
                            job.missing.add(n)
                        job.save()
                    elif ways == 1:
                        failed = True
        except (OSError, subprocess.SubprocessError):
            failed = True
        if failed:
            with _lock:
                _wanted[job.name] = False
                if job in _queue:
                    _queue.remove(job)


def _size(inf):
    lines = min(MAX_LINES, inf["h"])
    return lines, (round(inf["w"] * lines / inf["h"] / 2) * 2, lines)


def _ask(proxy_dir, path, inf):
    """(the finished proxy's path or None, the Job making it or None, the proxy's size): the proxy is made in the background if the
    file is worth one and there is none (once per file and session)."""
    if not enabled or not proxy_dir or not inf:
        return None, None, None
    if not inf.get("fields"):
        path = upright.path_of(path)                     # (nothing to keep: the same proxy)
    out = proxy_path(proxy_dir, path, inf.get("turn", 0), inf.get("uneven", False), inf.get("unlisted", False), inf.get("interlaced", False),
                     inf.get("fields", False), bool(inf.get("mixed") and inf.get("flagged")))
    if out is None:
        return None, None, None
    lines, size = _size(inf)
    with _lock:
        job = _wanted.get(path)
        if job and job.out == out:
            if _queue and not _running[0]:               # (the switch was off for a while)
                _running[0] = True
                threading.Thread(target=_work, daemon=True).start()
            return (out, None, size) if job.joined else (None, job, size)
        if job is False:
            return None, None, size
    if os.path.exists(out):
        return out, None, size
    with _lock:
        job = _wanted.get(path)
        if job is None or (job and job.out != out):
            job = Job(path, out, inf, lines, size)
            _focus[0] += 1
            job.asked = _focus[0]
            _wanted[path] = job
            _queue.append(job)
            if not _running[0]:
                _running[0] = True
                threading.Thread(target=_work, daemon=True).start()
    return None, (job or None), size


def request(proxy_dir, path, inf):
    """Make a proxy of `path` in the background if it is worth one and there is none (once per file and session).
    Returns the finished proxy's path and its (w, h), or None."""
    out, _job, size = _ask(proxy_dir, path, inf)
    return (out, size) if out else None


def lookup(proxy_dir, path, inf, us):
    """What the preview reads the picture at source time us (microseconds) from: (file, its (w, h), the source time its first frame
    is at in microseconds, whether it is the whole proxy), or None when that part of the proxy is not made (yet). The whole proxy
    when it is finished, else the part us is in - which is then the next to be made, with its neighbours."""
    out, job, size = _ask(proxy_dir, path, inf)
    if out:
        return out, size, 0, True
    if job is None:
        return None
    with _lock:
        if job.count is None:
            return None
        n = min(job.at(us), job.count - 1)
        _focus[0] += 1
        job.near, job.asked = n, _focus[0]
        if n in job.done and job.count > 1:
            return job.part(n), size, round(job.start(n) * 1e6), False
    return None


def part_after(proxy_dir, path, inf, us):
    """((file, size, start) of the part after the one source time us is in, as lookup gives it; how long until it starts, in
    microseconds): what a stream playing towards the end of a part goes on with. None when there is none (the last part, a
    finished proxy, not made yet)."""
    out, job, size = _ask(proxy_dir, path, inf)
    if out or job is None:
        return None
    with _lock:
        if job.count is None:
            return None
        n = job.at(us) + 1
        if n < job.count and n in job.done:
            start = round(job.start(n) * 1e6)
            return (job.part(n), size, start), start - us
    return None


def used(ranges):
    """The timeline shows these source times of these files ({path: [(from, to)]} in microseconds): their parts are made before
    the rest of each file."""
    with _lock:
        _used.clear()
        _used.update(ranges)


def activity():
    """The preview is playing or the playhead was moved: nothing is encoded until REST_S after the last of it."""
    _active[0] = time.monotonic()


def pending():
    """How many proxies are being made or wait to be."""
    with _lock:
        return len(_queue)


def busy():
    """Whether a proxy is being made (or waits to be)."""
    with _lock:
        return _running[0]
