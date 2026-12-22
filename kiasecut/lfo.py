"""LFO (低頻振盪器): a number that swings along a wave over time. Three places hold one:

    a global parameter of the rack (rack.py):  p["lfo"] = spec     the parameter is the LFO's output (time: the timeline)
    a clip's own number (propexpr.py):         clip["expr"][prop] = spec   (time: seconds into the clip)

spec {wave, unit, rate, amp, offset, phase, fade, fade_out, loop, width, bezier, curve, bipolar, rel, seed}
  wave     sine / triangle / saw / square / bezier (a CSS cubic-bezier over one cycle) / curve (a curve of any
           number of keys over one cycle, curves.unit_value) / random (a new value each cycle) / noise (smooth)
  unit     "hz": `rate` is cycles per second;  "sec": `rate` is the seconds one cycle lasts;  "beat": the beats one cycle lasts
  bpm      beats a minute (unit "beat" only)
  beat_of  the id of the sound clip whose beats it keeps time with ("": none, bpm and beat0 are the user's own): after every edit
           edit.sync_beats writes that clip's BPM and beat into bpm and beat0, which are all that is read when it is worked out
  beat0    where a beat is on the LFO's own clock, in seconds (unit "beat"; None: nowhere) - a cycle starts there, whatever `rate` is
  amp      how far the wave swings either way (bipolar) - its height (not bipolar)
  offset   the centre it swings about (the value of the wave's 0)
  phase    degrees into the cycle at time 0
  fade     seconds the swing takes to grow from nothing to `amp` (0: at once)
  fade_out seconds the swing takes to shrink to nothing, counted back from where the motion ends: the end of the clip, less `hold` (a clip's number only; 0: no fade)
  ramp     seconds the speed takes to grow from `ramp_from` (a share of `rate`, slow) to `rate` (0: at full speed at once)
  ramp_out seconds the speed takes to slow back down to `ramp_from` × `rate`, counted back from the end of the clip (0: no slowing)
  predelay seconds the swing stands still at the start (everything else - fade-in, ramp, phase - begins after it)
  hold     seconds the swing stands still at the very end of the clip (it stops that long before the end; the speed's slowing and the fade-out are over by then)
  loop     repeat: each cycle runs the wave from its start; mirror: forward, then back (saw, square, bezier, curve)
  width    the share of a square wave's cycle that is high
  smooth   0 - 1: how much of the way a square wave's edges take, and of a random one's cycle the change to its new value (0: at once)
  amp_by   the name of a global parameter `amp` is multiplied by, as it is at the moment ("": none)
  rate_by  the name of one the speed is multiplied by: by its own value and keyframes (not what an expression, an LFO or a sound
           makes of it) - the cycles gone by are the speed's integral, so all of its past counts, not only the moment
  bipolar  the wave runs -1 - 1 (else 0 - 1); the curves are drawn 0 - 1 either way
  rel      for a clip's number: offset is added to the number as it is (keyframes included) instead of replacing it

value(spec, t) = (number as it is, when rel) + offset + amp * wave * fade-in * fade-out.
`by` in the functions below gives the global parameters (rack.Clock): value(name, t), own(name, t) at t seconds of the LFO's clock,
keys(name, t) the seconds of its keyframes up to t; None from value and own for a parameter there is not, which then changes nothing.
The cycles gone by at t are the speed's integral: a ramping speed grows linearly, so x = f0 t + (f1 - f0) t² / 2T up to T.
"""
import copy
import math

from . import curves, expr
from .i18n import N_, tr

WAVES = (("sine", "正弦"), ("triangle", "三角"), ("saw", "鋸齒"), ("square", "方波"), ("bezier", "cubic-bezier 曲線"),
         ("curve", "自訂曲線（多個點）"), ("random", "隨機（每週期換一個）"), ("noise", "平滑雜訊"))
LOOPS = (("repeat", "重複"), ("mirror", "鏡像"))
UNITS = (("hz", "頻率（每秒幾次）"), ("sec", "週期（一次幾秒）"), ("beat", "節拍（一次幾拍）"))
BPM = 120.0
MIRRORABLE = ("saw", "square", "bezier", "curve")
DEFAULT_BEZIER = (0.42, 0.0, 0.58, 1.0)
DEFAULT_CURVE = [[0.0, 0.0, 0.0, 0.0, 0.0, 0.0], [1.0, 1.0, 0.0, 0.0, 0.0, 0.0]]


def make(wave="sine", unit="hz", rate=1.0, amp=1.0, offset=0.0, phase=0.0, fade=0.0, fade_out=0.0, ramp=0.0, ramp_out=0.0, hold=0.0, predelay=0.0, ramp_from=0.2, loop="repeat", width=0.5,
         bezier=DEFAULT_BEZIER, curve=None, bipolar=True, rel=False, seed=0, bpm=BPM, beat0=None, smooth=0.0, amp_by="", rate_by="", beat_of=""):
    return {"wave": wave, "unit": unit, "rate": float(rate), "amp": float(amp), "offset": float(offset),
            "phase": float(phase), "fade": float(fade), "fade_out": float(fade_out), "ramp": float(ramp), "ramp_out": float(ramp_out), "hold": float(hold), "predelay": float(predelay), "ramp_from": float(ramp_from), "loop": loop, "width": float(width),
            "bezier": [float(x) for x in bezier], "curve": copy.deepcopy(curve or DEFAULT_CURVE),
            "bipolar": bool(bipolar), "rel": bool(rel), "seed": int(seed),
            "bpm": float(bpm), "beat0": None if beat0 is None else float(beat0),
            "smooth": float(smooth), "amp_by": str(amp_by or ""), "rate_by": str(rate_by or ""),
            "beat_of": str(beat_of or "")}


def clean(s):
    """s with every field a spec has: what an older one lacks as it was then; what this program does not know left out."""
    known = make()
    return make(**{k: v for k, v in s.items() if k in known})


def is_lfo(x):
    return isinstance(x, dict) and "wave" in x


def check(s):
    """None when the spec is usable, else why not."""
    if s.get("wave") not in dict(WAVES):
        return tr("不認得的波形")
    if s.get("unit") not in dict(UNITS) or s.get("loop") not in dict(LOOPS):
        return tr("不認得的單位或循環方式")
    nums = [s.get(k) for k in ("rate", "amp", "offset", "phase", "fade", "width")] + [s.get("fade_out", 0.0), s.get("ramp", 0.0), s.get("ramp_out", 0.0), s.get("hold", 0.0), s.get("predelay", 0.0), s.get("ramp_from", 0.2), s.get("bpm", BPM), s.get("beat0") or 0.0, s.get("smooth", 0.0)] + list(s.get("bezier") or [])
    if len(s.get("bezier") or []) != 4 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in nums):
        return tr("數字要是有限的")
    if s["unit"] == "sec" and s["rate"] <= 0:
        return tr("週期要大於 0 秒")
    if s["unit"] == "beat" and (s["rate"] <= 0 or s.get("bpm", BPM) <= 0):
        return tr("拍數和 BPM 要大於 0")
    if s["rate"] < 0 or s["fade"] < 0 or s.get("fade_out", 0.0) < 0 or s.get("ramp", 0.0) < 0 or s.get("ramp_out", 0.0) < 0 or s.get("hold", 0.0) < 0 or s.get("predelay", 0.0) < 0:
        return tr("頻率和漸入不能是負的")
    if not 0.0 <= s.get("ramp_from", 0.2) <= 1.0:
        return tr("起始速度要在 0 到 100% 之間")
    if not 0.0 <= s.get("smooth", 0.0) <= 1.0:
        return tr("平滑要在 0 到 1 之間")
    if s["wave"] == "bezier" and not (0.0 <= s["bezier"][0] <= 1.0 and 0.0 <= s["bezier"][2] <= 1.0):
        return tr("cubic-bezier 的 x1、x2 要在 0 到 1 之間")
    keys = s.get("curve")
    if keys is not None and not (isinstance(keys, list) and keys and all(
            isinstance(k, (list, tuple)) and len(k) == 6 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in k)
            for k in keys)):
        return tr("曲線的點要是有限的數字")
    return None


def hz(s):
    """Cycles per second."""
    if s["unit"] == "beat":
        return s.get("bpm", BPM) / 60.0 / s["rate"] if s["rate"] else 0.0
    return s["rate"] if s["unit"] == "hz" else (1.0 / s["rate"] if s["rate"] else 0.0)


def _speed(s, t, dur):
    """The speed at t as a share of rate: up from ramp_from over `ramp`, down to it over the last `ramp_out` seconds."""
    lo, T, To = s.get("ramp_from", 0.2), s.get("ramp", 0.0), s.get("ramp_out", 0.0)
    k = 1.0 if T <= 0 or t >= T else lo + (1 - lo) * t / T
    if dur is not None and To > 0 and t > dur - To:
        k *= 1.0 - (1 - lo) * min(1.0, (t - (dur - To)) / To)
    return k


def names(s):
    """The global parameters the LFO reads."""
    return {n for n in (s.get("amp_by"), s.get("rate_by")) if n}


def renamed(s, old, new):
    return dict(s, **{k: new for k in ("amp_by", "rate_by") if s.get(k) == old}) if old in names(s) else s


def _swept(s, t, dur, by, name, pre):
    """The cycles gone by at t with the speed multiplied by a global parameter that has keyframes: Simpson's rule on each piece
    between the corners of the two."""
    def f(x):
        return _speed(s, x, dur) * by.own(name, x + pre)

    corners = [s.get("ramp", 0.0), *(k - pre for k in by.keys(name, t + pre))]
    if dur is not None:
        corners += [dur - s.get("ramp_out", 0.0), dur]
    cuts = sorted({0.0, t, *(c for c in corners if 0.0 < c < t)})
    total, n, tiny = 0.0, 8, min(2e-6, t / 4)            # (beside the corners: a repeated curve jumps at them)
    for a, b in zip(cuts, cuts[1:]):
        key = (name, a, b, pre, dur)
        got = by.memo.get(key)                           # (the pieces behind t are the same for every t after them)
        if got is None:
            h = (b - a) / n
            got = by.memo[key] = h / 3 * (f(a + tiny) + f(b - tiny) + 4 * sum(f(a + h * i) for i in range(1, n, 2)) + 2 * sum(f(a + h * i) for i in range(2, n, 2)))
        total += got
    return hz(s) * total


def cycles(s, t, dur=None, by=None, pre=0.0):
    """Cycles gone by t seconds in (the speed grows from ramp_from × rate to rate over `ramp` seconds, then stays; with `ramp_out`
    it slows again over the clip's last seconds - the two multiply, each piece between their corners is a quadratic: Simpson is exact).
    pre: how much later than the LFO's clock t is counted (its predelay), for what `by` gives."""
    f1, T = hz(s), s.get("ramp", 0.0)
    if dur is not None and s.get("hold", 0.0) > 0:
        dur = max(0.0, dur - s["hold"])                  # (the motion is over `hold` seconds before the clip is)
        t = min(t, dur)
    name = s.get("rate_by")
    if name and by is not None and by.own(name, 0.0) is not None:
        return _swept(s, t, dur, by, name, pre)
    if dur is not None and s.get("ramp_out", 0.0) > 0:
        cuts = sorted({0.0, t, *(c for c in (T, dur - s["ramp_out"], dur) if 0.0 < c < t)})
        return f1 * sum((b - a) / 6 * (_speed(s, a, dur) + 4 * _speed(s, (a + b) / 2, dur) + _speed(s, b, dur))
                        for a, b in zip(cuts, cuts[1:]))
    if T <= 0:
        return f1 * t
    f0 = f1 * s.get("ramp_from", 0.2)
    if t < T:
        return f0 * t + (f1 - f0) * t * t / (2 * T)
    return f0 * T + (f1 - f0) * T / 2 + f1 * (t - T)


def _ease(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def unit_wave(s, x):
    """The wave 0 - 1 at x cycles in (x: any number - its whole part is the cycle, for the ones that change by cycle)."""
    cycle = math.floor(x)
    p = x - cycle
    w = s["wave"]
    if s["loop"] == "mirror" and w in MIRRORABLE:
        p = 2 * p if p < 0.5 else 2 * (1 - p)
    if w == "sine":
        return 0.5 + 0.5 * math.sin(2 * math.pi * p)
    if w == "triangle":
        return abs(((p + 0.75) % 1.0) * 2 - 1)
    if w == "saw":
        return p
    soft = s.get("smooth", 0.0)
    if w == "square":
        width = s["width"]
        e = soft * min(width, 1.0 - width)               # (each edge as wide, about where the hard one is: the share that is high stays)
        if e <= 0:
            return 1.0 if p < width or width >= 1 else 0.0           # (p is 1 where a mirrored one turns)
        if s["loop"] == "mirror" or width / 2 <= p <= (1 + width) / 2:
            return 1.0 - _ease((p - width) / e + 0.5)
        return _ease((p if p < width else p - 1.0) / e + 0.5)
    if w == "bezier":
        return expr._bezier_y(*s["bezier"], p)
    if w == "curve":
        return curves.unit_value(s.get("curve") or DEFAULT_CURVE, p)
    if w == "random":
        a, b = (expr._hash(c * 7919 + s.get("seed", 0) * 104729) for c in (cycle - 1, cycle))
        return b if p >= soft else a + (b - a) * _ease(p / soft)
    return 0.5 + 0.5 * expr.noise(x, s.get("seed", 0))                # noise: one step of x a cycle


def wave(s, x):
    """The wave as the spec has it (bipolar: -1 - 1) at x cycles in."""
    u = unit_wave(s, x)
    return 2 * u - 1 if s["bipolar"] else u


def value(s, t, cur=0.0, dur=None, by=None):
    """The LFO's number t seconds in (cur: the number as it is, which a `rel` one adds itself to; dur: seconds the clip lasts, for the fade-out)."""
    amp = s["amp"]
    if s.get("amp_by") and by is not None:
        k = by.value(s["amp_by"], t)
        amp *= 1.0 if k is None else k
    pre = s.get("predelay", 0.0)
    if pre > 0:                                          # (the whole thing starts `pre` seconds late)
        t, dur = max(0.0, t - pre), None if dur is None else dur - pre
    x = cycles(s, t, dur, by, pre) + s["phase"] / 360.0
    if s["unit"] == "beat" and s.get("beat0") is not None:
        x -= (s["beat0"] - pre) * hz(s)
    if dur is not None and s.get("hold", 0.0) > 0:       # (nothing of it moves in the hold: the fades are over too)
        dur = max(0.0, dur - s["hold"])
        t = min(t, dur)
    grow = 1.0 if s["fade"] <= 0 else min(1.0, max(0.0, t / s["fade"]))
    out = s.get("fade_out", 0.0)
    if dur is not None and out > 0:
        grow *= min(1.0, max(0.0, (dur - t) / out))
    return (cur if s.get("rel") else 0.0) + s["offset"] + amp * wave(s, x) * grow


def safe(s, t, cur=0.0, dur=None, by=None):
    """value(), or cur when the spec cannot be worked out."""
    try:
        return value(s, t, cur, dur, by) if check(s) is None else cur
    except (ArithmeticError, ValueError, TypeError, KeyError):
        return cur


def points(s, seconds, n=160, start=0.0, dur=None, by=None):
    """[(t, number)] over `seconds` from `start` (what the dialog's preview draws; dur: where the clip ends, for the fade-outs)."""
    return [(start + seconds * i / n, safe(s, start + seconds * i / n, 0.0, dur, by)) for i in range(n + 1)]


# -- presets, copy and paste -------------------------------------------------------------------------
SHAPE = ("wave", "unit", "rate", "phase", "fade", "fade_out", "ramp", "ramp_out", "hold", "predelay", "ramp_from", "loop", "width",
         "smooth", "bezier", "curve", "bipolar", "seed")        # what a preset sets: how it swings - how far and about what are the number's own

PRESETS = (
    (N_("呼吸"), {"wave": "sine", "unit": "sec", "rate": 4.0, "phase": -90.0}),
    (N_("搖擺"), {"wave": "sine", "unit": "sec", "rate": 2.0}),
    (N_("飄動"), {"wave": "noise", "unit": "hz", "rate": 0.4}),
    (N_("抖動"), {"wave": "noise", "unit": "hz", "rate": 10.0}),
    (N_("閃爍（不規則）"), {"wave": "random", "unit": "hz", "rate": 12.0, "bipolar": False}),
    (N_("閃燈（一亮一暗）"), {"wave": "square", "unit": "hz", "rate": 3.0, "bipolar": False}),
    (N_("心跳"), {"wave": "curve", "unit": "sec", "rate": 1.0, "bipolar": False, "curve": [
        [0.0, 0.0, 0.0, 0.0, 0.03, 0.0], [0.1, 1.0, -0.04, 0.0, 0.04, 0.0], [0.22, 0.05, -0.04, 0.0, 0.03, 0.0],
        [0.32, 0.65, -0.04, 0.0, 0.05, 0.0], [0.5, 0.0, -0.08, 0.0, 0.1, 0.0], [1.0, 0.0, -0.1, 0.0, 0.0, 0.0]]}),
    (N_("彈跳"), {"wave": "bezier", "unit": "sec", "rate": 0.8, "loop": "mirror", "bezier": [0.33, 0.67, 0.67, 1.0], "bipolar": False}),
    (N_("一直往上再回到底"), {"wave": "saw", "unit": "sec", "rate": 2.0, "bipolar": False}),
)


def shape_of(s):
    """What a preset keeps of a spec."""
    s = clean(s)
    return {k: copy.deepcopy(s[k]) for k in SHAPE}


def clean_shape(x):
    """A preset's stored fields, those that are known and make an LFO (the ones it has not are the plain LFO's); None when they
    do not."""
    if not isinstance(x, dict) or "wave" not in x:
        return None
    try:
        s = make(**{k: v for k, v in x.items() if k in SHAPE})
        return shape_of(s) if check(s) is None else None
    except (TypeError, ValueError, AttributeError):
        return None


def pasted(s, centre, scale=1.0, clip=True, later=None, controls=True):
    """LFO s for another number: it swings about that number's own centre, `scale` times as far (numbers of different kinds have
    different ranges). clip: a clip's number (only one of those can be added to). later: how many seconds after the clock it was
    on the other number's starts, for one on the beat (None: not known - it begins with its clip then).
    controls: whether global parameters can control it there (not in a node)."""
    s = clean(s)
    s["amp"] *= scale
    if s["rel"] and clip:
        s["offset"] *= scale
    else:
        s["rel"], s["offset"] = False, float(centre)
    if not controls:
        s["amp_by"] = s["rate_by"] = ""
    if s["beat0"] is not None:
        s["beat0"] = None if later is None else s["beat0"] - later
    if later is None:
        s["beat_of"] = ""                                # (on another level: the sound is not on it)
    return s


# -- in an expression ------------------------------------------------------------------------------
PLAIN = ("sine", "triangle", "saw", "square", "random", "noise")     # (the waves that need nothing drawn)


def simple(seconds, freq, amp, wave_name="sine", phase=0.0):
    """lfo(freq, amp, wave, phase) of an expression (expr.py): the wave -amp - amp, `freq` times a second."""
    s = make(wave_name, phase=0.0)
    return amp * wave(s, seconds * freq + phase / 360.0)


def label(s):
    """A short description (for menus and tooltips)."""
    rate = f"{s['rate']:g} Hz" if s["unit"] == "hz" else tr("{s} 秒一次").format(s=f"{s['rate']:g}") if s["unit"] == "sec" else \
        tr("{n} 拍一次（{bpm} BPM）").format(n=f"{s['rate']:g}", bpm=f"{s.get('bpm', BPM):g}")
    return f"LFO　{tr(dict(WAVES).get(s['wave'], s['wave']))}　{rate}　{s['offset']:g} ± {s['amp']:g}"
