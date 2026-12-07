"""自動字幕: speech to text with whisper.cpp, offline. Chinese and English only.

The program is whisper.cpp's command line (whisper-cli): found next to the app (tools/), through KIASECUT_WHISPER, or on PATH. No
Python is involved. The models are Whisper's small and medium in whisper.cpp's quantised form; they are not packed with the
app, they are downloaded from Hugging Face the first time one is used, into the app's data folder.

A clip's sound is cut to the stretch the clip plays, made 16 kHz mono by ffmpeg, and recognised; the words come back with
times of that stretch, which timeline_times() turns into times of the timeline (the clip's start, its speed)."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request

from .build import android_program, find_ffmpeg
from .i18n import tr

US = 1_000_000
BASE_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/"
MODELS = {                                    # name: (file, bytes): the quantised ones whisper.cpp publishes
    "small": ("ggml-small-q5_1.bin", 190_085_487),
    "medium": ("ggml-medium-q5_0.bin", 539_212_467),
    "large-v3-turbo": ("ggml-large-v3-turbo-q5_0.bin", 574_041_195),
}
VAD = ("ggml-silero-v5.1.2.bin", 885_098)                   # the speech finder (whisper.cpp's own): the words are timed where there is a voice
VAD_URL = "https://huggingface.co/ggml-org/whisper-vad/resolve/main/"
LANGUAGES = ("zh", "en", "auto")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class AutoSubError(Exception):
    pass


class Cancelled(AutoSubError):
    pass


def data_dir():
    """The folder the models live in."""
    if os.environ.get("KIASECUT_WHISPER_MODELS"):
        return os.environ["KIASECUT_WHISPER_MODELS"]
    try:
        from PySide6.QtCore import QStandardPaths
        base = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
    except ImportError:
        base = ""
    return os.path.join(base or os.path.expanduser("~/.local/share/kiasecut"), "whisper")


def program():
    """whisper-cli's path, or None."""
    over = os.environ.get("KIASECUT_WHISPER")
    if over and os.path.exists(over):
        return over
    if android_program("whisper-cli"):                  # (libwhisper-cli.so in the app's native library directory)
        return android_program("whisper-cli")
    exe = ".exe" if sys.platform == "win32" else ""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for name in ("whisper-cli", "whisper-cpp"):
        for folder in (os.path.join(here, "tools"), os.path.join(here, "whisper")):
            p = os.path.join(folder, name + exe)
            if os.path.exists(p):
                return p
        found = shutil.which(name)
        if found:
            return found
    return None


def model_path(name):
    return os.path.join(data_dir(), VAD[0] if name == "vad" else MODELS[name][0])


def has_model(name):
    p = model_path(name)
    return os.path.exists(p) and os.path.getsize(p) > 1_000_000


def download_model(name, progress=None, cancelled=None):
    """Fetch a model to the data folder (progress(done, total) in bytes; cancelled() true stops it). Written to a .part
    file first, so a stopped download is never taken for a model."""
    fname, size = VAD if name == "vad" else MODELS[name]
    dst = model_path(name)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    part = dst + ".part"
    try:
        req = urllib.request.Request((VAD_URL if name == "vad" else BASE_URL) + fname, headers={"User-Agent": "kiasecut"})
        with urllib.request.urlopen(req, timeout=30) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or size)
            done = 0
            while True:
                if cancelled and cancelled():
                    raise Cancelled(tr("已取消"))
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        if done < total:
            raise AutoSubError(tr("模型下載到一半就斷了"))
        os.replace(part, dst)
    except (OSError, ValueError) as exc:
        raise AutoSubError(tr("下載模型失敗：{e}").format(e=exc)) from exc
    finally:
        if os.path.exists(part):
            os.remove(part)
    return dst


def extract_wav(path, stream, src_us, dur_us, dst):
    """The sound stream (of the file's sounds, 0 first) from src_us for dur_us, as 16 kHz mono wav."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise AutoSubError(tr("找不到 ffmpeg"))
    r = subprocess.run([ffmpeg, "-y", "-v", "error", "-ss", f"{src_us / US:.6f}", "-t", f"{dur_us / US:.6f}", "-i", path,
                        "-map", f"0:a:{stream}", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", dst],
                       capture_output=True, timeout=120 + dur_us / US / 5, creationflags=NO_WINDOW)
    if r.returncode != 0 or not os.path.exists(dst):
        raise AutoSubError(r.stderr.decode(errors="replace").strip()[-300:] or tr("讀不到聲音"))


_TIME = re.compile(r"(\d+):(\d\d):(\d\d)[,.](\d{1,3})")


def _us(s):
    h, m, sec, ms = _TIME.fullmatch(s.strip()).groups()
    return ((int(h) * 60 + int(m)) * 60 + int(sec)) * US + int(ms.ljust(3, "0")) * 1000


def parse_srt(text):
    """[(start_us, end_us, words)] of an SRT (or VTT) text."""
    out = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()):
        lines = [ln for ln in block.split("\n") if ln.strip()]
        i = next((k for k, ln in enumerate(lines) if "-->" in ln), None)
        if i is None:
            continue
        a, b = lines[i].split("-->")[:2]
        try:
            start, end = _us(a), _us(b.split()[0])
        except (AttributeError, ValueError, IndexError):
            continue
        words = " ".join(ln.strip() for ln in lines[i + 1:]).strip()
        if words:
            out.append((start, end, words))
    return out


def _stamp(us, sep):
    ms = round(us / 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}{sep}{ms % 1000:03d}"


def to_srt(items):
    return "".join(f"{i}\n{_stamp(a, ',')} --> {_stamp(b, ',')}\n{w}\n\n" for i, (a, b, w) in enumerate(items, 1))


def to_vtt(items):
    return "WEBVTT\n\n" + "".join(f"{_stamp(a, '.')} --> {_stamp(b, '.')}\n{w}\n\n" for a, b, w in items)


def recognise(wav, model, lang, cancelled=None, prompt="", vad=False):
    """[(start_us, end_us, words)] of a 16 kHz wav, by whisper-cli."""
    exe = program()
    if not exe:
        raise AutoSubError(tr("找不到 whisper.cpp 的 whisper-cli：放在程式的 tools 資料夾，或設定環境變數 KIASECUT_WHISPER。"))
    if lang not in LANGUAGES:
        raise AutoSubError(f"language {lang}")
    base = wav[:-4]
    cmd = [exe, "-m", model_path(model) if model in MODELS else model, "-f", wav, "-l", lang, "-osrt", "-of", base, "-np"]
    if vad:
        cmd += ["--vad", "-vm", model_path("vad")]
    if prompt.strip():                                  # (words to lean towards: names, terms, how it is written)
        cmd += ["--prompt", prompt.strip(), "--carry-initial-prompt"]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    err = b""
    while True:
        try:
            _, err = proc.communicate(timeout=0.3)
            break
        except subprocess.TimeoutExpired:
            if cancelled and cancelled():
                proc.kill()
                proc.communicate()
                raise Cancelled(tr("已取消"))
    if proc.returncode != 0 or not os.path.exists(base + ".srt"):
        raise AutoSubError(err.decode(errors="replace").strip()[-300:] or tr("辨識失敗"))
    with open(base + ".srt", encoding="utf-8", errors="replace") as f:
        return parse_srt(f.read())


def timeline_times(items, clip):
    """The words as (start_us, end_us, words) on the timeline: the clip's start plus the time into its stretch, over its
    speed; what falls outside the clip is cut off and a line never runs into the next one."""
    speed = float(clip.get("speed") or 1.0) or 1.0
    top = clip["start_us"] + clip["duration_us"]
    out = []
    for a, b, words in items:
        a = clip["start_us"] + round(a / speed)
        b = min(clip["start_us"] + round(b / speed), top)
        if a >= top or b <= a:
            continue
        out.append([a, b, words])
    for cur, nxt in zip(out, out[1:]):
        cur[1] = min(cur[1], nxt[0])
    return [(a, b, w) for a, b, w in out if b > a]


def transcribe_clip(clip, stream, lang, model, progress=None, cancelled=None, prompt="", vad=True):
    """Words of a sound clip's sound stream on the timeline: [(start_us, end_us, words)]. progress(text) says the step."""
    say = progress or (lambda text: None)
    for need in (model, *(["vad"] if vad else [])):
        if not has_model(need):
            say(tr("下載模型…"))
            download_model(need, lambda d, t: say(tr("下載模型… {p}%").format(p=100 * d // max(t, 1))), cancelled)
    src = clip.get("source_start_us", 0)
    speed = float(clip.get("speed") or 1.0) or 1.0
    with tempfile.TemporaryDirectory(prefix="kiasecut-sub-") as tmp:
        wav = os.path.join(tmp, "sound.wav")
        say(tr("讀出聲音…"))
        extract_wav(clip["media"]["path"], stream, src, round(clip["duration_us"] * speed), wav)
        say(tr("辨識中…"))
        items = recognise(wav, model, lang, cancelled, prompt, vad)
    return timeline_times(items, clip)
