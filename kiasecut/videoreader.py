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
the format before it decodes. -probesize / -analyzeduration / -fflags nobuffer change nothing; -flags low_delay or slice threads
bring a start at 0 s down (HEVC 4K 600 -> 210 ms) but a start inside a GOP up (H.264 880 -> 2180 ms), so they are not used.
The card's decoder halves it (160 ms; inside a 5 s GOP 510 -> 395 ms, HEVC 4K 1950 -> 940 ms).

Starting a stream takes 100-250 ms, more than the engine needs for one picture, so a
stream is only started for a request that follows on from a recent one (playing, exporting,
dragging forward); get() returns None for a jump, and when ffmpeg cannot read the file, and
the caller then asks the engine for that one picture (where there is no engine - Android -
a jump starts a stream as well).

Seek prefetch (Readers.prefetch): when the playhead stops after a jump, the player starts the
streams it will need right there and decodes the next half second into memory, so pressing
play does not wait for ffmpeg to start (the first play after a jump stuttered).

Readers belong to one thread (the player's worker, or an export): each makes its own.
"""
import collections
import json
import math
import os
import subprocess
import sys
import threading

from PySide6.QtGui import QImage

from . import gpu, proxies
from .build import find_ffmpeg, find_ffprobe

US = 1_000_000
AHEAD_S = 2.0                 # a request this far after the stream's position reads on to it
FOLLOW_S = 0.5                # a request this soon after an earlier one (same file) starts a stream
MAX_STREAMS = 6
ENGINE = sys.platform != "android"      # (Android has no MLT engine: a jump starts a stream too)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PIPE_SIZE = 1031 if sys.platform.startswith("linux") else 0          # (fcntl's F_SETPIPE_SZ)
WIN_PIPE_MAX = 36 << 20       # the largest pipe asked of Windows (a 4K RGBA picture is 32 MB)
PUMP_AHEAD = 3                # frames a stream's thread reads ahead of the renderer

_info = {}
_info_lock = threading.Lock()


def info(path):
    """{w, h, fps, codec, pix, matrix, alpha} of a video file's first picture stream (cached), or None. pix: ffmpeg's name of
    its pixel format ("yuv420p", "yuv420p10le", ...).
    matrix is the YUV -> RGB matrix: the file's own, or for an untagged file BT.709 from 720
    lines up and BT.601 below, as MLT (the engine and the export) decides. alpha: a WebM
    stream carries transparency (its alpha_mode tag)."""
    with _info_lock:
        if path in _info:
            return _info[path]
    ffprobe = find_ffprobe()
    res = None
    try:
        r = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height,avg_frame_rate,r_frame_rate,codec_name,pix_fmt,color_space:stream_tags=alpha_mode",
                            "-of", "json", path],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, creationflags=NO_WINDOW)
        s = json.loads(r.stdout)["streams"][0]

        def rate(text):
            n, _, d = (text or "0/0").partition("/")
            return float(n) / float(d) if d and float(d) else 0.0

        fps = rate(s.get("avg_frame_rate")) or rate(s.get("r_frame_rate")) or 30.0
        tagged = s.get("color_space") not in (None, "", "unknown", "reserved")
        matrix = "auto" if tagged else ("bt709" if int(s["height"]) >= 720 else "bt601")
        res = {"w": int(s["width"]), "h": int(s["height"]), "fps": fps, "codec": s.get("codec_name", ""),
               "pix": s.get("pix_fmt", ""), "matrix": matrix, "alpha": (s.get("tags") or {}).get("alpha_mode") == "1"}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError):
        res = None
    with _info_lock:
        _info[path] = res
    return res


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
    Quick Sync wants named.

    A thread of its own reads the frames as ffmpeg sends them, straight into new pictures, and keeps up to
    `depth` of them waiting (PUMP_AHEAD; fill() asks for more): the renderer's thread only takes them. Read
    and copied there, a 1080p frame cost it ~7 ms of the frame's time."""

    def __init__(self, path, start_us, w, h, fps, hw, matrix="auto", decoder=None, codec="h264"):
        self.path, self.start_us, self.w, self.h, self.fps, self.hw = path, start_us, w, h, fps, "cuda" if hw is True else (hw or None)
        self.index = -1                      # frame last read (frame i is at start_us + i / fps)
        self.image = None
        self.used = 0
        self.ahead = collections.deque()     # pictures read ahead of index, not looked at yet
        self.read_in = -1                    # the frame (Readers.frame) it was last read for
        self.ended = False                   # ffmpeg sent its last frame (what it sent may still be in ahead)
        self.depth = PUMP_AHEAD              # how many the thread keeps waiting
        self.cv = threading.Condition()
        self.closed = False
        cmd = self.command(path, start_us, w, h, fps, hw, matrix, decoder, codec)
        self.proc, self.out = _spawn(cmd, w * h * 4)
        self.thread = threading.Thread(target=self._pump, name="video-stream", daemon=True)
        self.thread.start()

    @staticmethod
    def command(path, start_us, w, h, fps, hw=None, matrix="auto", decoder=None, codec="h264"):
        """The ffmpeg command sending the RGBA frames of `path` from start_us on, at w x h."""
        hw = "cuda" if hw is True else (hw or None)
        cmd = [find_ffmpeg(), "-v", "error", "-nostdin"]
        if hw == "cuda":
            cmd += ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"]
        elif hw:
            cmd += gpu.hw_input(hw, codec)
        if decoder:
            cmd += ["-c:v", decoder]
        cmd += ["-ss", f"{max(0, start_us) / US:.6f}", "-i", path, "-an", "-sn", "-dn"]
        to_rgb = f"in_color_matrix={matrix},format=rgba"
        vf = (f"scale_cuda=w={w}:h={h}:format=nv12,hwdownload,format=nv12,scale={to_rgb}" if hw == "cuda"
              else f"{gpu.hw_scale(hw, w, h)},scale={to_rgb}" if hw
              else f"scale={w}:{h}:flags=bicubic:{to_rgb}")
        return cmd + ["-vf", vf, "-fps_mode", "cfr", "-r", f"{fps:.6f}", "-f", "rawvideo", "-pix_fmt", "rgba", "-"]

    def _read_picture(self):
        """The next frame from ffmpeg as a new picture (read into its own memory), or None at the end."""
        img = QImage(self.w, self.h, QImage.Format_RGBA8888)
        if img.isNull():
            return None
        buf = img.bits()
        got, size, raw = 0, self.w * self.h * 4, self.out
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
        """The next picture the thread read (waiting for it), or None at the end of the file."""
        with self.cv:
            while not self.ahead and not self.ended:
                self.cv.wait()
            if not self.ahead:
                return None
            img = self.ahead.popleft()
            self.cv.notify_all()
            return img

    def index_of(self, us):
        return math.floor((us - self.start_us) * self.fps / US + 1e-3)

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
            self.out.close()
            self.proc.wait(timeout=2)
        except Exception:
            pass


class Readers:
    def __init__(self, proxy_dir=None, preview=False):
        self.preview = preview               # the preview's: pictures read smaller than the file may be scaled by the card's decoder
        self.proxy_dir = proxy_dir           # where preview proxies live (proxies.py); None: the files themselves (exports)
        self.proxied = {}                    # path -> (proxy path, its size) once it is made
        self.streams = []
        self.clock = 0
        self.no_gpu = set()                  # files the GPU could not decode: CPU from then on
        self.recent = {}                     # path -> the last few source times asked for
        self.frame = 0                       # counts the frames drawn (next_frame); 0: not counted

    def through_proxy(self, path, w, h):
        """(the file to read, whether it is a proxy): a finished preview proxy of `path` if the picture asked for fits in it."""
        if not self.proxy_dir:
            return path, False
        got = self.proxied.get(path)
        if got is None:
            inf = info(path)
            if inf is not None:
                got = proxies.request(self.proxy_dir, path, inf)
                if got is not None:
                    self.proxied[path] = got
        if got is not None and w <= got[1][0] and h <= got[1][1]:
            return got[0], True
        return path, False

    def next_frame(self):
        """A new frame is being drawn: a stream another clip read for this one is not taken on further by the next clip
        of the same file (two clips of one video a second apart took turns pulling one stream forward and starting
        another - the first frames took 250 - 500 ms)."""
        self.frame += 1

    def get(self, path, us, w, h):
        """QImage of video `path` at source time us, at least w x h (or the source size)."""
        path, proxy = self.through_proxy(path, w, h)
        inf = info(path)
        if inf is None or not find_ffmpeg():
            return None
        recent = self.recent.setdefault(path, [])
        follows = any(0 < us - t <= FOLLOW_S * US for t in recent)
        recent.append(us)
        del recent[:-4]
        sw, sh = stream_size(inf["w"], inf["h"], w, h)
        self.clock += 1
        best = None
        for s in self.streams:
            if s.path == path and (s.w, s.h) == (sw, sh):
                i = s.index_of(us)
                if self.frame and s.read_in == self.frame and i > s.index:
                    continue                         # (another clip's, this frame)
                if s.index <= i <= s.index + AHEAD_S * s.fps and (s.index >= 0 or i >= 0):
                    if best is None or i - s.index < best[1] - best[0].index:
                        best = (s, i)
        if best is not None:
            s, i = best
            img = s.read_to(i) if i > s.index else s.image
            if img is not None:
                s.used = self.clock
                s.read_in = self.frame
                return img
        if not follows and ENGINE and not proxy:     # a jump: the engine is quicker for one picture (a proxy starts in 50 ms)
            return None
        return self._start(path, us, sw, sh, inf)

    def prefetch(self, path, us, w, h, seconds=0.5, stop=lambda: False):
        """Have a stream of path at source time us (started now unless one is there) with the
        next `seconds` decoded, so playing from us reads them at once (stop(): give up)."""
        path, _proxy = self.through_proxy(path, w, h)
        inf = info(path)
        if inf is None or not find_ffmpeg() or stop():
            return
        sw, sh = stream_size(inf["w"], inf["h"], w, h)
        s = next((s for s in self.streams if s.path == path and (s.w, s.h) == (sw, sh)
                  and s.index <= s.index_of(us) <= s.index + len(s.ahead)), None)
        if s is None:
            if self._start(path, us, sw, sh, inf) is None:
                return
            s = self.streams[-1]
        self.recent.setdefault(path, []).append(us)
        s.fill(math.ceil(seconds * s.fps) + 1, stop)

    def _start(self, path, us, w, h, inf):
        decoder = alpha_decoder(inf)
        hw = (not decoder and path not in self.no_gpu
              and gpu.decode_on_gpu(inf["codec"], inf if self.preview else None, w < inf["w"]))
        while len(self.streams) >= MAX_STREAMS:
            old = min(self.streams, key=lambda s: s.used)
            old.close()
            self.streams.remove(old)
        s = Stream(path, us, w, h, inf["fps"], hw, inf["matrix"], decoder, inf["codec"])
        img = s.read_to(0)
        if img is None:
            s.close()
            if hw:                               # the card could not: the CPU does it from now on
                self.no_gpu.add(path)
                return self._start(path, us, w, h, inf)
            return None
        s.used = self.clock
        s.read_in = self.frame
        self.streams.append(s)
        return img

    def close(self):
        for s in self.streams:
            s.close()
        self.streams.clear()
