"""自動字幕: speech to text with whisper.cpp, offline. Chinese and English only.

The program is whisper.cpp's command line (whisper-cli): found next to the app (tools/), where tools/build_whisper.py puts it (.cache/whisper/), through KIASECUT_WHISPER, or on PATH. No
Python is involved. The models are Whisper's small and medium in whisper.cpp's quantised form; they are not packed with the
app, they are downloaded from Hugging Face the first time one is used, into the app's data folder.

A clip's sound is cut to the stretch the clip plays, made 16 kHz mono by ffmpeg, and recognised; the words come back with
times of that stretch, which timeline_times() turns into times of the timeline (the clip's start, its speed)."""
import collections
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
import wave

import numpy as np

from .build import android_program, audio_streams, find_ffmpeg, media_start
from .i18n import tr

US = 1_000_000
RATE = 16000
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
        for folder in (os.path.join(here, "tools"), os.path.join(here, "whisper"), os.path.join(here, ".cache", "whisper")):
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
    size = (VAD if name == "vad" else MODELS[name])[1]
    return os.path.exists(p) and os.path.getsize(p) >= size // 2       # (the speech finder is under 1 MB)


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


def downloads():
    """What 設定 ▸ 下載 lists of this module: [(key, name, bytes, model name)]."""
    out = [("whisper:" + k, "Whisper " + k, size, k) for k, (_, size) in MODELS.items()]
    return out + [("whisper:vad", tr("人聲偵測（Silero VAD）"), VAD[1], "vad")]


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


def parse_srt(text, raw=False):
    """[(start_us, end_us, words)] of an SRT (or VTT) text. raw: the words as written (a word's leading space kept)."""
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
        words = "".join(lines[i + 1:]) if raw else " ".join(ln.strip() for ln in lines[i + 1:]).strip()
        if words.strip():
            out.append((start, end, words))
    return out


def _stamp(us, sep):
    ms = round(us / 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}{sep}{ms % 1000:03d}"


def to_srt(items):
    return "".join(f"{i}\n{_stamp(a, ',')} --> {_stamp(b, ',')}\n{w}\n\n" for i, (a, b, w) in enumerate(items, 1))


def to_vtt(items):
    return "WEBVTT\n\n" + "".join(f"{_stamp(a, '.')} --> {_stamp(b, '.')}\n{w}\n\n" for a, b, w in items)


CLAUSE_END = "，。、；：,.;:"                       # (a pause in speech: a line ends here and the mark is left off)
SENTENCE_END = "？！?!"                              # (ends a line too, and stays)
LINE_CHARS = 20                                     # (longest a line gets before it is cut at the next word)
LINE_PAUSE_US = 800_000                             # (a silence this long between two words starts a new line)
TRADITIONAL = "以下是繁體中文的句子。"                  # (the prompt that makes Chinese come out in traditional characters)


def lines_of(tokens, max_chars=LINE_CHARS, pause_us=LINE_PAUSE_US):
    """Subtitle lines [(start_us, end_us, words, [[start, end] of each character of words])] from words one by one: whisper's
    (parse_srt raw=True: (start, end, word)) or a line's own (subtitles.regroup: a fourth item, its characters' times). A
    line ends at a mark of speech, at a pause of pause_us, or when it has max_chars characters."""
    out, cur = [], []

    def chars(a, b, w, ct=None):
        if ct is not None and len(ct) == len(w):
            return [[int(x), int(y)] for x, y in ct]
        n = len(w) or 1
        return [[round(a + (b - a) * k / n), round(a + (b - a) * (k + 1) / n)] for k in range(len(w))]

    def flush():
        text = "".join(t[2] for t in cur)
        tms = [x for t in cur for x in chars(*t)]
        lead = len(text) - len(text.lstrip())
        text = text.strip()
        tms = tms[lead:lead + len(text)]
        if text:
            out.append((tms[0][0], max(y for _x, y in tms), text, tms))
        cur.clear()

    for tok in tokens:
        a, b, w = tok[:3]
        mark = w.strip()
        if mark and all(ch in CLAUSE_END + SENTENCE_END for ch in mark):
            if cur and any(ch in SENTENCE_END for ch in mark):
                e = cur[-1][1]
                cur.append((e, e, mark, [[e, e]] * len(mark)))       # (the mark stays, without a time of its own)
            if cur:
                flush()
            continue
        if cur and (a - cur[-1][1] >= pause_us or len("".join(t[2] for t in cur).strip()) + len(mark) > max_chars):
            flush()
        cur.append(tuple(tok))
    if cur:
        flush()
    return out


def group_lines(tokens):
    """lines_of without the characters' times: [(start_us, end_us, words)]."""
    return [x[:3] for x in lines_of(tokens)]


def _ansi(text):
    """Whether Windows' own code page writes this text as it is."""
    try:
        return text.encode("mbcs", "replace").decode("mbcs") == text
    except (LookupError, UnicodeError):
        return text.isascii()


def windows_path(path):
    """A file's path as whisper-cli can open it on Windows: it takes its paths in the system's code page, and a folder named
    in another script (a Chinese user name on an English Windows) is not found - then the folder's short (8.3) name."""
    if _ansi(path):
        return path
    folder, name = os.path.split(path)
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        for whole in (path, folder):                    # (the file itself when it is there, else its folder)
            if ctypes.windll.kernel32.GetShortPathNameW(whole, buf, len(buf)) and _ansi(buf.value):
                return buf.value if whole == path else os.path.join(buf.value, name)
    except (OSError, AttributeError, ValueError):
        pass
    return path


def windows_command(cmd, args_file):
    """whisper-cli's command on Windows: its arguments in a file (@file, a line each). The program reads the command line in
    the system's code page, so a prompt in Chinese came to it as other bytes and was no prompt at all (Chinese came out
    simplified, the user's 提示詞 did nothing); a file's lines are taken as they are - the prompt goes in as UTF-8, the
    paths in the code page the program opens files with."""
    after = {"-m", "-f", "-of", "-vm"}                  # (the options followed by a path)
    lines = []
    for prev, arg in zip([""] + cmd[1:], cmd[1:]):
        lines.append(windows_path(arg).encode("mbcs", "replace") if prev in after else arg.encode("utf-8"))
    with open(args_file, "wb") as f:
        f.write(b"\n".join(lines) + b"\n")
    return [cmd[0], "@" + windows_path(args_file)]


def threads():
    """How many threads whisper-cli computes with (its own default is 4)."""
    n = os.cpu_count() or 4
    return 4 if sys.platform == "android" else max(4, min(n - 2, 10))


def recognise(wav, model, lang, cancelled=None, prompt="", vad=False, progress=None):
    """[(start_us, end_us, words, character times)] of a 16 kHz wav, by whisper-cli. progress(percent) as it goes."""
    exe = program()
    if not exe:
        raise AutoSubError(tr("找不到 whisper.cpp 的 whisper-cli：放在程式的 tools 資料夾，或設定環境變數 KIASECUT_WHISPER。"))
    if lang not in LANGUAGES:
        raise AutoSubError(f"language {lang}")
    base = wav[:-4]
    cmd = [exe, "-m", model_path(model) if model in MODELS else model, "-f", wav, "-l", lang, "-osrt", "-of", base, "-np",
           "-pp", "-t", str(threads())]
    if vad:
        cmd += ["--vad", "-vm", model_path("vad")]
    cmd += ["-ml", "1"]                                 # (every word with its own time: the lines are cut by group_lines)
    words = prompt.strip()                              # (words to lean towards: names, terms, how it is written)
    if lang == "zh":
        cmd += ["--prompt", TRADITIONAL + words] + (["--carry-initial-prompt"] if words else [])
    elif words:
        cmd += ["--prompt", words, "--carry-initial-prompt"]
    if sys.platform == "win32":
        cmd = windows_command(cmd, base + ".args")
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    tail = collections.deque(maxlen=8)

    def pump():                                         # (its progress and its complaints both come on stderr)
        for raw in proc.stderr:
            line = raw.decode(errors="replace").strip()
            m = re.search(r"progress\s*=\s*(\d+)%", line)
            if m and progress:
                progress(int(m.group(1)))
            elif line:
                tail.append(line)

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    while True:
        try:
            proc.wait(timeout=0.3)
            break
        except subprocess.TimeoutExpired:
            if cancelled and cancelled():
                proc.kill()
                proc.wait()
                raise Cancelled(tr("已取消"))
    reader.join(2)
    if proc.returncode != 0 or not os.path.exists(base + ".srt"):
        raise AutoSubError("\n".join(tail)[-300:] or tr("辨識失敗"))
    with open(base + ".srt", encoding="utf-8", errors="replace") as f:
        return lines_of(parse_srt(f.read(), raw=True))


def _decode(path, stream, cancelled=None):
    """The whole sound stream as 16 kHz mono int16, and the time its first sample is at."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise AutoSubError(tr("找不到 ffmpeg"))
    proc = subprocess.Popen([ffmpeg, "-v", "error", "-i", path, "-map", f"0:a:{stream}", "-vn", "-ac", "1", "-ar", str(RATE),
                             "-f", "s16le", "-"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    while True:
        try:
            sound, said = proc.communicate(timeout=0.3)
            break
        except subprocess.TimeoutExpired:                # (hours of sound take a while)
            if cancelled and cancelled():
                proc.kill()
                proc.communicate()
                raise Cancelled(tr("已取消"))
    if proc.returncode != 0 and not sound:
        raise AutoSubError(said.decode(errors="replace").strip()[-300:] or tr("讀不到聲音"))
    return np.frombuffer(sound, np.int16), media_start(path, stream)


def mix_wav(clips, stream, dst, cancelled=None):
    """One 16 kHz mono wav of the sound of clips as they stand on the timeline (a gap is silence; a clip's speed is
    applied), starting at the first clip's start. Each file is read once, however many clips cut it up. Returns that
    start (us)."""
    t0 = min(c["start_us"] for c in clips)
    out = np.zeros(max(round((max(c["start_us"] + c["duration_us"] for c in clips) - t0) / US * RATE), 1), np.int16)
    whole = {}
    for c in clips:
        if cancelled and cancelled():
            raise Cancelled(tr("已取消"))
        path = c["media"]["path"]
        n = stream if stream < max(len(audio_streams(path)), 1) else 0     # (a file with fewer sounds: its first)
        if (path, n) not in whole:
            whole[path, n] = _decode(path, n, cancelled)
        pcm, lead = whole[path, n]
        speed = float(c.get("speed") or 1.0) or 1.0
        n_out = round(c["duration_us"] / US * RATE)
        first = round((c.get("source_start_us", 0) / US - lead) * RATE)
        want = round(n_out * speed)
        seg = pcm[max(first, 0):max(first, 0) + want + min(first, 0)] if want > 0 else pcm[:0]
        if first < 0:
            seg = np.concatenate([np.zeros(min(-first, want), np.int16), seg])
        if len(seg) and speed != 1.0:
            seg = np.interp(np.linspace(0, len(seg) - 1, n_out), np.arange(len(seg)), seg).astype(np.int16)
        at = round((c["start_us"] - t0) / US * RATE)
        seg = seg[:max(min(len(seg), len(out) - at), 0)]
        out[at:at + len(seg)] = seg
    with wave.open(dst, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(out.tobytes())
    return t0


def transcribe_clips(clips, stream, lang, model, progress=None, cancelled=None, prompt="", vad=True):
    """Words of the sound of clips (sound clips of one track, in any number) as [(start_us, end_us, words, character
    times)] on the
    timeline. The clips are joined into one sound where they stand and recognised in one go. progress(text) says the step."""
    say = progress or (lambda text: None)
    for need in (model, *(["vad"] if vad else [])):
        if not has_model(need):
            say(tr("下載模型…"))
            download_model(need, lambda d, t: say(tr("下載模型… {p}%").format(p=100 * d // max(t, 1))), cancelled)
    with tempfile.TemporaryDirectory(prefix="kiasecut-sub-") as tmp:
        wav = os.path.join(tmp, "sound.wav")
        say(tr("讀出聲音…"))
        t0 = mix_wav(clips, stream, wav, cancelled)
        say(tr("辨識中…"))
        items = recognise(wav, model, lang, cancelled, prompt, vad, lambda p: say(tr("辨識中… {p}%").format(p=p)))
    out = [[a + t0, b + t0, w, [[x + t0, y + t0] for x, y in tms]] for a, b, w, tms in items]
    for cur, nxt in zip(out, out[1:]):
        cur[1] = min(cur[1], nxt[0])                    # (a line never runs into the next)
    return [tuple(x) for x in out if x[1] > x[0]]
