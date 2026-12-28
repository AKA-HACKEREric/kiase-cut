"""Export formats: containers, codecs and what each can carry (a picture with alpha, sound).

Every format but the default MP4 / H.264 is encoded by ffmpeg from frames of the live
renderer (renderexport.py); MP4 / H.264 keeps the MLT export when the project allows it.
A format is a row of FORMATS; its video and audio encoder arguments come from video_args
and audio_args. Quality is the export dialog's {crf, preset}: each codec maps it its way.
"""
import subprocess

from . import gpu
from .i18n import N_, tr
from .build import find_ffmpeg

STEM_FORMATS = ("wav", "flac", "mp3", "m4a")      # what a stem file (one track's sound) can be


class Format:
    def __init__(self, key, label, ext, kind="video", alpha=None, audio=None, quality=True, gpu_codec=None):
        """kind: video, audio (sound only), gif or sequence (a folder of pictures).
        alpha: None when the format has no alpha, else whether transparency is on by default.
        audio: the audio codec in this container (None: the format has no sound)."""
        self.key, self.label, self.ext, self.kind = key, label, ext, kind
        self.alpha, self.audio, self.quality, self.gpu_codec = alpha, audio, quality, gpu_codec

    @property
    def has_video(self):
        return self.kind != "audio"

    @property
    def can_alpha(self):
        return self.alpha is not None

    @property
    def multitrack(self):
        """Whether the container holds several sound streams (each track's, besides the mix)."""
        return self.kind == "video" and self.audio is not None


FORMATS = (
    Format("mp4_h264", N_("MP4 · H.264（最通用）"), ".mp4", audio="aac", gpu_codec="h264_nvenc"),
    Format("mp4_h265", N_("MP4 · H.265 / HEVC（檔案較小）"), ".mp4", audio="aac", gpu_codec="hevc_nvenc"),
    Format("mov_prores", N_("MOV · ProRes 422（剪輯用）"), ".mov", audio="pcm_s16le"),
    Format("mov_prores4444", N_("MOV · ProRes 4444（透明）"), ".mov", alpha=True, audio="pcm_s16le", quality=False),
    Format("mov_qtrle", N_("MOV · Animation（透明，無損）"), ".mov", alpha=True, audio="pcm_s16le", quality=False),
    Format("mov_png", N_("MOV · PNG（透明，無損）"), ".mov", alpha=True, audio="pcm_s16le", quality=False),
    Format("webm_vp9", N_("WebM · VP9（網頁用，可透明）"), ".webm", alpha=False, audio="libopus"),
    Format("mkv_ffv1", N_("MKV · FFV1（無損封存）"), ".mkv", alpha=False, audio="flac", quality=False),
    Format("gif", N_("GIF 動圖"), ".gif", kind="gif", quality=False),
    Format("png_seq", N_("PNG 圖片序列（透明）"), ".png", kind="sequence", alpha=True, quality=False),
    Format("wav", N_("WAV 音訊（無損）"), ".wav", kind="audio", audio="pcm_s16le", quality=False),
    Format("flac", N_("FLAC 音訊（無損壓縮）"), ".flac", kind="audio", audio="flac", quality=False),
    Format("mp3", N_("MP3 音訊"), ".mp3", kind="audio", audio="libmp3lame", quality=False),
    Format("m4a", N_("M4A / AAC 音訊"), ".m4a", kind="audio", audio="aac", quality=False),
)
BY_KEY = {f.key: f for f in FORMATS}
DEFAULT = "mp4_h264"
EXTS = sorted({f.ext for f in FORMATS})


# the encoders a format cannot do without (one of them): this ffmpeg may be built without some (Android's has no x265)
NEEDS = {"mp4_h265": ("libx265", "hevc_nvenc"), "webm_vp9": ("libvpx-vp9",), "mp3": ("libmp3lame",),
         "mov_prores": ("prores_ks",), "mov_prores4444": ("prores_ks",)}
_encoders = []


def encoders():
    """The names of the encoders of this computer's ffmpeg (None when it cannot be asked)."""
    if not _encoders:
        found = None
        ffmpeg = find_ffmpeg()
        if ffmpeg:
            try:
                out = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
                found = {line.split()[1] for line in out.splitlines() if line.startswith(" V") or line.startswith(" A")}
            except (OSError, subprocess.SubprocessError):
                found = None
        _encoders.append(found)
    return _encoders[0]


def usable(fmt):
    """Whether this computer's ffmpeg can make the format (True when that cannot be told)."""
    need, have = NEEDS.get(fmt.key), encoders()
    return not need or have is None or any(e in have for e in need)


def get(key):
    return BY_KEY.get(key) or BY_KEY[DEFAULT]


def audio_args(codec):
    """ffmpeg arguments for a sound stream encoded with codec."""
    if codec == "aac":
        return ["-c:a", "aac", "-b:a", "320k"]
    if codec == "libmp3lame":
        return ["-c:a", "libmp3lame", "-b:a", "320k"]
    if codec == "libopus":
        return ["-c:a", "libopus", "-b:a", "256k"]
    return ["-c:a", codec]                     # pcm_s16le, flac: lossless


def stem_codec(ext):
    """The audio codec of a stem file with extension ext (wav, flac, mp3, m4a)."""
    return get(ext.lstrip(".")).audio


BT709 = ("-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv")


def bt709(args):
    """args, with the picture turned from RGB to its YUV pixel format the BT.709 way, and the file saying so. Left to
    itself ffmpeg uses BT.601's numbers and says nothing: a player takes an unmarked HD file for BT.709, and shows every
    colour a little off (a pure green came out darker and bluer). RGB formats are as they were."""
    if "-pix_fmt" not in args or not args[args.index("-pix_fmt") + 1].startswith("yuv"):
        return args
    i = args.index("-pix_fmt")
    how = (f"scale=out_color_matrix=bt709:out_range=tv,format={args[i + 1]},"
           "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv")
    return [*args[:i], "-vf", how, *args[i:], *BT709]


def video_args(fmt, opts, size, alpha, card=True):
    """ffmpeg arguments that encode the picture (rgba frames in) as fmt; alpha: keep transparency; card False: not with the card's encoder."""
    return bt709(_video_args(fmt, opts, size, alpha, card))


def on_card(fmt, size):
    """Whether the card's encoder makes the picture of fmt here (video_args)."""
    return fmt.key in ON_CPU and gpu.nvenc_for(size, "h264" if fmt.key == "mp4_h264" else "hevc")


def on_cpu(fmt):
    """Whether this ffmpeg has the CPU's encoder of a format the card may make."""
    have = encoders()
    return have is None or ON_CPU[fmt.key] in have


ON_CPU = {"mp4_h264": "libx264", "mp4_h265": "libx265"}


def _video_args(fmt, opts, size, alpha, card=True):
    crf = int(opts.get("crf", 18))
    k = fmt.key
    if k == "mp4_h264":
        return gpu.ffmpeg_video_args(opts, size, card)
    if k == "mp4_h265":
        if card and gpu.nvenc_for(size, "hevc"):
            return ["-c:v", "hevc_nvenc", "-preset", "p5", "-tune", "hq", "-rc", "vbr", "-cq", str(gpu.cq(crf) + 2),
                    "-b:v", "0", "-pix_fmt", "yuv420p", "-tag:v", "hvc1"]
        return ["-c:v", "libx265", "-crf", str(crf + 4), "-preset", opts.get("preset", "medium"),
                "-pix_fmt", "yuv420p", "-tag:v", "hvc1", "-x265-params", "log-level=error"]
    if k == "mov_prores":
        profile = 3 if crf <= 16 else 2 if crf <= 20 else 1         # HQ, 422, LT
        return ["-c:v", "prores_ks", "-profile:v", str(profile), "-vendor", "apl0", "-pix_fmt", "yuv422p10le"]
    if k == "mov_prores4444":
        return ["-c:v", "prores_ks", "-profile:v", "4", "-vendor", "apl0",
                *(["-pix_fmt", "yuva444p10le", "-alpha_bits", "16"] if alpha else ["-pix_fmt", "yuv444p10le"])]
    if k == "mov_qtrle":
        return ["-c:v", "qtrle", "-pix_fmt", "argb" if alpha else "rgb24"]
    if k == "mov_png":
        return ["-c:v", "png", "-pix_fmt", "rgba" if alpha else "rgb24"]
    if k == "webm_vp9":
        return ["-c:v", "libvpx-vp9", "-crf", str(round(crf * 1.25 + 8)), "-b:v", "0", "-row-mt", "1",
                "-deadline", "good", "-cpu-used", "2", "-pix_fmt", "yuva420p" if alpha else "yuv420p"]
    if k == "mkv_ffv1":
        return ["-c:v", "ffv1", "-level", "3", "-pix_fmt", "bgra" if alpha else "yuv444p"]
    if k == "gif":
        return ["-filter_complex", "[0:v]split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=sierra2_4a",
                "-loop", "0"]
    if k == "png_seq":
        return ["-c:v", "png", "-pix_fmt", "rgba" if alpha else "rgb24", "-start_number", "0"]
    raise ValueError(f"not a picture format: {k}")


def encoder_name(fmt, size, card=True):
    """For the export's report: which encoder made the picture; card False: the card's did not."""
    if fmt.key == "mp4_h264":
        return "NVENC (GPU)" if card and gpu.nvenc_for(size) else "x264 (CPU)"
    if fmt.key == "mp4_h265":
        return "NVENC HEVC (GPU)" if card and gpu.nvenc_for(size, "hevc") else "x265 (CPU)"
    return tr(fmt.label).split("（")[0].split(" (")[0]
