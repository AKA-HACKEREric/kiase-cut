"""標準化 (normalize): a clip's sound brought up or down so that its loudest sample reaches a
level - measured over the part of its source the clip plays (audiomix.Source.key: from
source_start_us for the clip's length times its speed, in its sound stream), so trimming the
clip measures it again. The gain multiplies 音量 (which stays as it is, keyframes and all),
in the preview (audiomix) and in the export (build).

clip["normalize"]: the level to reach (TARGET_DB to start with); absent: off.
clip["normalize_mode"]: "lufs" - the level is the integrated loudness (LUFS, ITU-R BS.1770-4: K-weighted,
400 ms blocks every 100 ms, gated at -70 LUFS and 10 LU under the blocks' loudness), and the gain is held so
that the true peak (4 x oversampled) stays at CEILING_DBTP; absent: the level is the loudest sample (dBFS).
A real-time effect cannot know a whole clip's loudness: it is measured here, as the peak is, over the part of
its source the clip plays.
"""
import threading

import numpy as np

from .i18n import N_

TARGET_DB = -1.0
TARGET_LUFS = -14.0
CEILING_DBTP = -1.0
MODES = (("peak", N_("峰值")), ("lufs", N_("響度（LUFS）")))
PRESETS = (("YouTube / Spotify", -14.0), ("Podcast", -16.0), (N_("廣播（EBU R128）"), -23.0))   # (LUFS)
MAX_GAIN = 100.0              # +40 dB at most: a near-silent clip is not blown up into its hiss
SILENT_LUFS = -70.0

_peaks = {}                   # Source key -> peak (0 - 1)
_loud = {}                    # Source key -> (integrated loudness LUFS or None (silent), true peak 0 - ...)
_lock = threading.Lock()


def target(c):
    """The level a clip is normalized to (dBFS, or LUFS in its "lufs" mode), or None when it is not."""
    v = c.get("normalize")
    return None if v is None else float(v)


def mode(c):
    return "lufs" if c.get("normalize_mode") == "lufs" else "peak"


def gain_of(c, peak):
    """The factor that takes a clip whose loudest sample is peak (0 - 1) to its target."""
    t = target(c)
    if t is None or not peak or peak <= 1e-6:
        return 1.0
    return min(MAX_GAIN, 10 ** (t / 20) / peak)


def gain_of_loudness(c, lufs, true_peak):
    """The factor that takes a clip of integrated loudness lufs (None: silent) to its target, no further than its
    true peak reaching CEILING_DBTP."""
    t = target(c)
    if t is None or lufs is None:
        return 1.0
    g = 10 ** ((t - lufs) / 20)
    if true_peak > 1e-9:
        g = min(g, 10 ** (CEILING_DBTP / 20) / true_peak)
    return min(MAX_GAIN, g)


# -- loudness (ITU-R BS.1770-4) ----------------------------------------------------------------------
# the K-weighting at 48 kHz: a high shelf (+4 dB above about 1.7 kHz, the head), then a high pass (38 Hz)
K_WEIGHTING = ((1.53512485958697, -2.69169618940638, 1.19839281085285, -1.69065929318241, 0.73248077421585),
               (1.0, -2.0, 1.0, -1.99004745483398, 0.99007225036621))


def loudness(x, rate=48000):
    """The integrated loudness (LUFS) of float sound [n, 2], or None when it is all under the absolute gate."""
    from . import dsp
    if len(x) < rate * 0.4:
        x = np.concatenate([x, np.zeros((round(rate * 0.4) - len(x), 2), np.float32)])
    y = dsp.biquads(x, K_WEIGHTING)
    block, step = round(rate * 0.4), round(rate * 0.1)
    sq = np.concatenate([[0.0], np.cumsum(np.sum(y.astype(np.float64) ** 2, axis=1))])
    starts = np.arange(0, len(y) - block + 1, step)
    z = (sq[starts + block] - sq[starts]) / block               # (the two channels' mean squares, added)
    with np.errstate(divide="ignore"):
        lk = -0.691 + 10 * np.log10(z)
    z = z[lk > SILENT_LUFS]
    if not len(z):
        return None
    lk = -0.691 + 10 * np.log10(z)
    z = z[lk > -0.691 + 10 * np.log10(z.mean()) - 10.0]
    return float(-0.691 + 10 * np.log10(z.mean()))


def true_peak(x, chunk=1 << 16, pad=256):
    """The peak of float sound [n, 2] between its samples too (4 x oversampled, a piece at a time)."""
    x = np.asarray(x, np.float32)
    top = float(np.abs(x).max()) if len(x) else 0.0
    for a in range(0, len(x), chunk):
        lo, hi = max(0, a - pad), min(len(x), a + chunk + pad)
        part = x[lo:hi].astype(np.float64)
        n = len(part)
        if n < 4:
            continue
        up = np.fft.irfft(np.fft.rfft(part, axis=0), 4 * n, axis=0) * 4     # (the edges wrap: only the middle is kept)
        keep = up[4 * (a - lo):4 * (min(len(x), a + chunk) - lo)]
        if len(keep):
            top = max(top, float(np.abs(keep).max()))
    return top


def _scale(key):
    """What the decoded range key's samples are to be multiplied by (build.sound_scale)."""
    from .build import sound_scale                       # (it imports this module)
    return sound_scale(key[0], key[3])


def measured(key, pcm):
    """(integrated loudness LUFS or None, true peak) of the decoded range key (int16 pcm), worked out once."""
    with _lock:
        got = _loud.get(key)
    if got is None:
        from .audiomix import RATE
        x = pcm[:round(key[2] / 1_000_000 * RATE)].astype(np.float32) / 32768 * _scale(key)
        got = (loudness(x, RATE), true_peak(x))
        with _lock:
            _loud[key] = got
    return got


def clip_gain(c, key, pcm):
    """The normalizing factor of clip c from its decoded range (key, pcm), in its mode."""
    if target(c) is None:
        return 1.0
    if mode(c) == "lufs":
        return gain_of_loudness(c, *measured(key, pcm))
    return gain_of(c, peak(key, pcm))


def peak_of(pcm):
    top = 0
    for a in range(0, len(pcm), 1 << 22):                       # (a piece at a time: a long recording is not copied whole)
        part = np.asarray(pcm[a:a + (1 << 22)])
        top = max(top, int(part.max()), -int(part.min()))
    return top / 32768


def remember(key, pcm, clip=None):
    """The mixer decoded key's range (off the sound's own thread): its peak is known from now on, and for a clip
    normalized by loudness its loudness too (a long one takes a moment: not while the sound plays)."""
    if clip is not None and target(clip) is None:
        return                                         # (not normalized: reading all of a long sound for a number nobody asks for)
    peak(key, pcm)
    if clip is not None and mode(clip) == "lufs":
        measured(key, pcm)


def peak(key, pcm):
    """The peak of the decoded range key (pcm), worked out once - only over the clip's own
    length (the decode runs a little past it)."""
    with _lock:
        if key not in _peaks:
            from .audiomix import RATE
            _peaks[key] = peak_of(pcm[:round(key[2] / 1_000_000 * RATE)]) * _scale(key)
        return _peaks[key]


def gain(c, cache_dir):
    """The normalizing factor for clip c (1 when it is not normalized), decoding its range
    when the preview has not (the export of a clip never played)."""
    if target(c) is None or not c.get("media"):
        return 1.0
    from . import audiomix                               # (it imports build, which imports this)
    key = audiomix.key_of(c)
    with _lock:
        known = _peaks.get(key) if mode(c) == "peak" else _loud.get(key)
    if known is not None:
        return gain_of(c, known) if mode(c) == "peak" else gain_of_loudness(c, *known)
    try:
        pcm, _offset = audiomix.decode(cache_dir, key)
    except Exception:                                    # unreadable: left as it is
        return 1.0
    return clip_gain(c, key, pcm)
