"""GPU acceleration: what this computer's graphics card can do for us, and the switch for it.

Two jobs go to an NVIDIA card when there is one (and `enabled` is on, the 設定 switch):
  * encoding exports with NVENC (h264_nvenc) instead of x264 - several times faster;
  * decoding and scaling heavy videos (HEVC, AV1, VP9) in videoreader.py with CUDA, where
    the CPU is slow (for H.264 the CPU is faster here, so it stays there).
Without one, the preview's videos are decoded and scaled down by whatever card there is (hwdecode()): VA-API on Linux
(Intel, AMD), Direct3D 11 or Quick Sync on Windows. Only the preview, and only pictures read smaller than the file:
the card's scaler is not ffmpeg's, so an export keeps reading on the CPU and comes out as it always did, and a picture
read at the file's own size is slower to fetch from the card than to decode on the CPU (measured on an Iris Xe: 4K HEVC
30 ms a picture against 10-17 ms, where scaled to 1080 lines on the card it is 10 ms against 15 ms and a jump into the
middle of a GOP 1.0 s against 3.0 s).
Filters already run on the GPU (fx.py). Everything falls back to the CPU on its own when
the card or its driver cannot do a job, so this never stops an export or the preview.
"""
import glob
import os
import subprocess
import sys
import tempfile
import threading

from .build import find_ffmpeg
from .i18n import tr

enabled = True                       # the user's switch (設定 > GPU 加速)
HEAVY_CODECS = {"hevc", "h265", "av1", "vp9"}
NVENC_MAX = 4096                     # NVENC's largest H.264 picture side
_lock = threading.Lock()
ui_lock = threading.RLock()          # the preview's render thread and the UI thread's own renders (layer thumbnails) take turns on the card
_found = {}                          # job -> bool, tested once per run


def _works(job, args):
    with _lock:
        if job not in _found:
            ffmpeg = find_ffmpeg()
            ok = False
            if ffmpeg:
                try:
                    r = subprocess.run([ffmpeg, "-v", "error", *args], capture_output=True, timeout=30,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    ok = r.returncode == 0
                except (OSError, subprocess.SubprocessError):
                    ok = False
            _found[job] = ok
        return _found[job]


def nvenc(codec="h264"):
    """Whether ffmpeg can encode H.264 (or codec: hevc) on an NVIDIA card here."""
    return enabled and _works("nvenc" if codec == "h264" else "nvenc_" + codec,
                              ["-f", "lavfi", "-i", "color=black:s=256x256:d=0.1", "-c:v", codec + "_nvenc",
                               "-f", "null", "-"])


def cuda():
    """Whether ffmpeg can decode and scale on an NVIDIA card here."""
    return enabled and _works("cuda", ["-init_hw_device", "cuda", "-f", "lavfi", "-i", "color=black:s=256x256:d=0.1",
                                       "-f", "null", "-"])


HW_PIXELS = {"yuv420p": 8, "yuvj420p": 8, "yuv420p10le": 10}      # what the cards' decoders take (4:2:0), and its bits
HW_H264_LINES = 1080                 # H.264 from this size up goes to the card too; smaller, the CPU is as fast
QSV_DECODERS = {"h264": "h264_qsv", "hevc": "hevc_qsv", "h265": "hevc_qsv", "av1": "av1_qsv", "vp9": "vp9_qsv"}
# kind -> (ffmpeg's arguments before -i, the filters that scale to {w} x {h} on the card and fetch NV12)
HW_KINDS = {
    "vaapi": (["-hwaccel", "vaapi", "-hwaccel_output_format", "vaapi"], "scale_vaapi=w={w}:h={h}:format=nv12,hwdownload,format=nv12"),
    "d3d11va": (["-hwaccel", "d3d11va", "-hwaccel_output_format", "d3d11"], "scale_d3d11=width={w}:height={h}:format=nv12,hwdownload,format=nv12"),
    "qsv": (["-hwaccel", "qsv", "-hwaccel_output_format", "qsv"], "scale_qsv=w={w}:h={h}:format=nv12,hwdownload,format=nv12"),
}
_sample = []                         # [the path of a tiny H.264 file the cards are tried on, or None]


def hw_input(kind, codec="h264"):
    """ffmpeg's arguments (before -i) that decode `codec` with the card's decoder `kind`. One decoding thread: the card does
    the work, and each of ffmpeg's threads keeps pictures of its own on it (a 4K HEVC stream held 900 MB with them, 440 MB
    without, and came no slower)."""
    args = ["-threads", "1", *HW_KINDS[kind][0]]
    if kind == "qsv":                                # (Quick Sync has decoders of its own)
        args += ["-c:v", QSV_DECODERS.get(codec, "h264_qsv")]
    return args


def hw_scale(kind, w, h):
    """The filters that scale a picture to w x h on the card and bring it back as NV12."""
    return HW_KINDS[kind][1].format(w=w, h=h)


def _sample_file():
    """A fifth of a second of H.264, made once: what a card's decoder is tried on."""
    with _lock:
        if not _sample:
            path, ffmpeg = os.path.join(tempfile.gettempdir(), f"kiasecut-hw-{os.getpid()}.mp4"), find_ffmpeg()
            try:
                r = subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=256x256:r=25:d=0.2", "-c:v", "libx264",
                                    "-pix_fmt", "yuv420p", path], capture_output=True, timeout=30,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                _sample.append(path if r.returncode == 0 else None)
            except (OSError, subprocess.SubprocessError, TypeError):
                _sample.append(None)
        return _sample[0]


def _decodes(kind):
    """Whether ffmpeg decodes, scales and fetches a picture with the card's decoder `kind` here (tried once on a tiny file).
    The filters take only the card's pictures: where ffmpeg quietly decodes on the CPU instead, this fails."""
    with _lock:
        if "hw_" + kind in _found:
            return _found["hw_" + kind]
    sample = _sample_file()
    if sample is None:
        with _lock:
            _found["hw_" + kind] = False
        return False
    return _works("hw_" + kind, [*hw_input(kind), "-i", sample, "-vf", hw_scale(kind, 128, 128), "-f", "null", "-"])


def hwdecode():
    """The card's decoder that scales the preview's videos here, tried in this order and found once: "vaapi" (Linux:
    Intel, AMD), "d3d11va" or "qsv" (Windows), or None. (An NVIDIA card's CUDA is cuda(): it comes first, decode_on_gpu.)"""
    if not enabled:
        return None
    kinds = (("d3d11va", "qsv") if sys.platform == "win32" else
             ("vaapi",) if sys.platform.startswith("linux") and glob.glob("/dev/dri/renderD*") else ())
    found = next((kind for kind in kinds if _decodes(kind)), None)
    with _lock:
        sample = _sample[0] if _sample else None
        if sample:                                   # (every answer is kept: the file is not needed again)
            _sample[0] = None
    if sample:
        try:
            os.remove(sample)
        except OSError:
            pass
    return found


def decode_on_gpu(codec, inf=None, scaled=False):
    """How a video of `codec` is decoded on the card: "cuda", a hwdecode() kind, or None for the CPU.
    inf: the file's videoreader.info, scaled: its pictures are read smaller than they are - the preview says both, and gets the
    card's decoder for what it is quicker at (the module's notes); without them (an export) only CUDA is used, as it always was."""
    if codec in HEAVY_CODECS and cuda():
        return "cuda"
    if inf is None or not scaled or inf.get("pix") not in HW_PIXELS:
        return None
    if codec in HEAVY_CODECS or (codec == "h264" and max(inf["h"], inf["w"] * 9 // 16) >= HW_H264_LINES):
        return hwdecode()
    return None


def cq(crf):
    """NVENC's constant quality for an x264 CRF (NVENC needs a little more for the same look)."""
    return max(0, min(51, int(crf) + 2))


def nvenc_for(size, codec="h264"):
    return max(size) <= NVENC_MAX and nvenc(codec)


def card_first(card, encode, again, check=lambda: None, made=lambda: True):
    """(what encode(card) returned, whether it was the card's encoder that did it): with the card's (NVENC) when card, and with the CPU's when there
    is none or it fails - a card that has the encoder may still refuse a job (out of memory, too many at once). Both ways of exporting go by this.
    again(exc): whether an error is one the CPU's encoder may not have; made(): whether the card's left a file (MLT's does not always say
    that it failed); check(): raises when the export is cancelled, which is no reason to try the other one."""
    for on_card in ([True] if card else []) + [False]:
        check()
        try:
            r = encode(on_card)
        except RuntimeError as exc:
            check()
            if not on_card or not again(exc):
                raise
            print(f"kiasecut: the card's encoder failed, the CPU's is used: {exc}", file=sys.stderr)
            continue
        if not on_card or made():
            return r, on_card
        print("kiasecut: the card's encoder left no file, the CPU's is used", file=sys.stderr)


def ffmpeg_video_args(opts, size, card=True):
    """ffmpeg video encoder arguments for export options {crf, preset} at size (w, h); card False: not the card's encoder."""
    crf = opts.get("crf", 18)
    if card and nvenc_for(size):
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq", "-rc", "vbr", "-cq", str(cq(crf)),
                "-b:v", "0", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-crf", str(crf), "-preset", opts.get("preset", "medium"), "-pix_fmt", "yuv420p"]


def mlt_video_opts(opts, size):
    """Encoder properties for the MLT export (engine.py) with NVENC, or None to use x264."""
    if not nvenc_for(size):
        return None
    return {"vcodec": "h264_nvenc", "preset": "p5", "rc": "vbr", "cq": cq(opts.get("crf", 18)), "vb": 0}


def describe():
    """A line for the export dialog and the settings: which jobs the GPU does."""
    if not enabled:
        return tr("GPU 加速已關閉（設定）")
    jobs = ([tr("匯出編碼 NVENC")] if nvenc() else []) + ([tr("HEVC / AV1 / VP9 解碼")] if cuda() else [])
    kind = None if cuda() else hwdecode()
    if kind:
        jobs.append(tr("預覽影片解碼 {kind}").format(kind={"vaapi": "VA-API", "d3d11va": "D3D11VA", "qsv": "Quick Sync"}[kind]))
    return tr("GPU：", "gpu") + tr("、", "list").join(jobs) if jobs else tr("沒有可用的 NVIDIA GPU：使用 CPU")
