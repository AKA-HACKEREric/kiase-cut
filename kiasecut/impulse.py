"""捲積混響's impulse responses: the built-in ones, and sound files.

An entry (or a graph's effect node) of the convolver holds its choice as the number parameter "ir"
(one of CHOICES) and, for the last choice, the file as entry["ir_file"] (a path like a clip's media
path: kept relative to the project on saving, relinked when missing, copied in with the media).

The built-in ones are made here, not shipped: an impulse through KiaseCut's own 混響 (wet only), so
they carry nobody's licence. A file is read with ffmpeg (any sound or video), as 48 kHz stereo, at
most MAX_S seconds of it; a mono one goes to both sides.
"""
import os
import subprocess

import numpy as np

from . import dsp

RATE = dsp.RATE
MAX_S = 10.0
FILE_KEY = "ir_file"
# (name, the 混響's settings it is made with)
BUILTIN = (("小房間", {"decay": 0.6, "room": 0.8, "damp": 9000.0}),
           ("大廳", {"decay": 2.5, "room": 4.0, "damp": 6500.0}),
           ("教堂", {"decay": 5.0, "room": 5.0, "damp": 4000.0}))
CHOICES = [name for name, _ in BUILTIN] + ["自己的檔案"]
FILE_CHOICE = len(BUILTIN)
_made = {}                      # built-in number -> its impulse
unread = set()                  # the files of those that could not be read when the sound was made (renderexport.py says so)
_read = {}                      # (path, size, mtime) -> its impulse (a few kept)


class IrError(RuntimeError):
    pass


def builtin(i):
    """Built-in impulse number i: float32 [frames, 2]."""
    if i not in _made:
        _name, settings = BUILTIN[i]
        fx = dsp.Processor("reverb")
        for k, v in dict(settings, wet=100.0, dry=0.0, pre=0.0).items():
            fx.set(k, v)
        x = np.zeros((int(RATE * min(MAX_S, settings["decay"] * 1.3 + 0.1)), 2), np.float32)
        x[0] = 1.0
        y = fx.process(x)
        fade = min(len(y), RATE // 10)                  # (no step where it is cut off)
        y[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)[:, None]
        _made[i] = y
    return _made[i]


def read_file(path):
    """The impulse a sound file holds: float32 [frames, 2] (IrError when it cannot be read)."""
    from .build import find_ffmpeg
    try:
        st = os.stat(path)
    except OSError:
        raise IrError(path) from None
    key = (path, st.st_size, st.st_mtime)
    if key not in _read:
        try:
            r = subprocess.run([find_ffmpeg(), "-v", "error", "-t", f"{MAX_S:.3f}", "-i", path, "-vn", "-f", "f32le",
                                "-ac", "2", "-ar", str(RATE), "-"], capture_output=True, timeout=60,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError) as exc:
            raise IrError(str(exc)) from None
        data = np.frombuffer(r.stdout, np.float32)
        if r.returncode != 0 or not len(data):
            raise IrError(r.stderr.decode(errors="replace")[-300:] or path)
        if len(_read) >= 4:
            _read.clear()
        _read[key] = np.ascontiguousarray(data[: len(data) // 2 * 2].reshape(-1, 2))
    return _read[key]


def chosen(entry, choice):
    """What the entry's impulse is: ("builtin", i), ("file", path) or None (a file chosen but none given)."""
    i = int(round(choice))
    if 0 <= i < FILE_CHOICE:
        return "builtin", i
    path = entry.get(FILE_KEY)
    return ("file", path) if path else None


def prepare(proc, entry, choice):
    """Give processor proc (a convolver) the impulse the entry asks for, when it does not have it yet. One that
    cannot be read: nothing (the wet sound is silent), not tried again until what is asked changes."""
    want = chosen(entry, choice)
    if getattr(proc, "impulse", ()) == want:
        return
    data = np.zeros((0, 2), np.float32)
    try:
        if want is not None:
            data = builtin(want[1]) if want[0] == "builtin" else read_file(want[1])
    except IrError:
        pass
    if want is not None and want[0] == "file":
        (unread.discard if len(data) else unread.add)(want[1])
    proc.load(data)
    proc.impulse = want
