"""Animatable parameters.

A parameter is either a plain number or {"keys": [[t, v, ldt, ldv, rdt, rdv], ...]}:
t is microseconds from the clip's start on the timeline, v the value, and (ldt, ldv) /
(rdt, rdv) the left/right bezier handle offsets, exactly as Jianying stores them.
Zero handles give a straight line; before the first and after the last key the value holds.

A parameter can also go on after its last key (and before its first) by itself: p["extrap"] "loop" (the keys again and
again), "pingpong" (forwards, backwards, ...) or "linear" (on along the end's slope); without it the value holds.

A key can also hold a choice instead of a number (a font file, a mask shape, a blend mode,
on / off): such a value cannot blend, so it holds from its key until the next one.
"""

import bisect
import copy
from .i18n import tr

US = 1_000_000


def is_animated(p):
    return isinstance(p, dict) and bool(p.get("keys"))


def discrete(v):
    """Whether v is a choice (text, true / false or nothing) rather than a number: its keys
    hold until the next key instead of blending into it."""
    return v is None or isinstance(v, (str, bool))


def _key_time(k):
    return k[0]


def value(p, t):
    """Value of parameter p at t (us from clip start)."""
    if not isinstance(p, dict):                         # (a plain value, as most are: a frame asks for thousands of them)
        return p
    keys = p.get("keys")
    if not keys:
        return p.get("value", 0.0)
    if (t < keys[0][0] or t > keys[-1][0]) and p.get("extrap") in EXTRAPS and len(keys) > 1:
        t, more = _extrapolate(keys, t, p["extrap"])
        if more is not None:
            return more
    if t <= keys[0][0]:
        return keys[0][1]
    if t >= keys[-1][0]:
        return keys[-1][1]
    # the first pair of keys t is between: found by halving (keys are kept in order of time) - going through them, with a
    # copy of the list each time, was a tenth of a frame's time with a camera of 1 700 keys
    j = bisect.bisect_left(keys, t, 1, len(keys), key=_key_time)
    a, b = keys[j - 1], keys[min(j, len(keys) - 1)]
    if not a[0] <= t <= b[0]:                           # (keys out of order: looked through, as before)
        for a, b in zip(keys, keys[1:]):
            if a[0] <= t <= b[0]:
                break
    if discrete(a[1]):
        return b[1] if t >= b[0] else a[1]
    x0, x3 = a[0], b[0]
    x1, x2 = x0 + a[4], x3 + b[2]
    s = _solve(x0, x1, x2, x3, t)

    def bez(y0, y1, y2, y3):
        return (1 - s) ** 3 * y0 + 3 * (1 - s) ** 2 * s * y1 + 3 * (1 - s) * s * s * y2 + s ** 3 * y3

    if isinstance(a[1], list):          # colours, a path mask's parts: each number follows the same timing,
        return blend(a[1], b[1], bez(0.0, 0.0, 1.0, 1.0))      # with flat handles
    return bez(a[1], a[1] + a[5], b[1] + b[3], b[1])


def on(p, t=None):
    """Whether switch p (true / false, or keyframes of it) is on at t. Without a time a keyframed one counts as on: it may be."""
    return bool(value(p, t)) if t is not None else bool(p)


EXTRAPS = ("loop", "pingpong", "linear")


def _extrapolate(keys, t, mode):
    """(t inside the keys, None) for loop and pingpong; (t, value) for linear (the value, or None when the keys are not
    numbers: it holds)."""
    first, last = keys[0][0], keys[-1][0]
    span = last - first
    if span <= 0:                        # (keys all at one time - two keys stacked on a frame: nothing to repeat, it holds)
        return t, None
    if mode == "loop":
        return first + (t - first) % span, None
    if mode == "pingpong":
        m = (t - first) % (2 * span)
        return (first + m if m <= span else first + 2 * span - m), None
    if any(discrete(k[1]) or isinstance(k[1], list) for k in keys):
        return t, None
    if t > last:
        k, prev = keys[-1], keys[-2]
        slope = k[3] / k[2] if k[2] else (k[1] - prev[1]) / max(k[0] - prev[0], 1)
        return t, k[1] + slope * (t - k[0])
    k, nxt = keys[0], keys[1]
    slope = k[5] / k[4] if k[4] else (nxt[1] - k[1]) / max(nxt[0] - k[0], 1)
    return t, k[1] + slope * (t - k[0])


def blend(x, y, f):
    """x and y mixed f of the way (0 - 1): numbers in between, lists and dicts part by part (a path's nodes); parts that
    do not line up (another number of nodes, a choice) hold x until y's key."""
    if isinstance(x, bool) or isinstance(y, bool) or isinstance(x, str) or x is None:
        return y if f >= 1.0 else x
    if isinstance(x, (int, float)) and isinstance(y, (int, float)):
        return x + (y - x) * f
    if isinstance(x, list) and isinstance(y, list) and len(x) == len(y):
        return [blend(p, q, f) for p, q in zip(x, y)]
    if isinstance(x, dict) and isinstance(y, dict) and x.keys() == y.keys():
        if any(len(x[k]) != len(y[k]) for k in x if isinstance(x[k], list) and isinstance(y[k], list)):
            return y if f >= 1.0 else x
        return {k: _blend_nodes(x[k], y[k], f) if k == "nodes" else blend(x[k], y[k], f) for k in x}
    return y if f >= 1.0 else x


def _blend_nodes(xs, ys, f):
    """A path's nodes mixed: where they are and their handles; what a point is (its 7th value, which not every node has) is x's
    until y's key."""
    if not (isinstance(xs, list) and isinstance(ys, list)):
        return blend(xs, ys, f)
    return [blend(p[:6], q[:6], f) + (q if f >= 1.0 else p)[6:] if isinstance(p, list) and isinstance(q, list) else blend(p, q, f)
            for p, q in zip(xs, ys)]


def _solve(x0, x1, x2, x3, t):
    """The s (0 - 1) at which the bezier x0 x1 x2 x3 reaches t. Where it only grows (one s for each t) Newton's steps
    find it, usually in 2 - 4 (48 halvings took ~5 us, ~15 ms a frame for 200 animated clips); elsewhere, or when they
    stray, halving as ever."""
    a, b, c = x1 - x0, x2 - x1, x3 - x2
    span = x3 - x0
    if span > 0 and a >= 0 and c >= 0 and (b >= 0 or b * b <= a * c):
        s = (t - x0) / span
        for _ in range(12):
            u = 1 - s
            err = u * u * u * x0 + 3 * u * u * s * x1 + 3 * u * s * s * x2 + s * s * s * x3 - t
            if abs(err) <= 1e-10 * span:
                return s
            d = 3 * (u * u * a + 2 * u * s * b + s * s * c)
            if d <= 0:
                break
            s -= err / d
            if not 0.0 <= s <= 1.0:
                break
    lo, hi = 0.0, 1.0
    for _ in range(48):
        s = (lo + hi) / 2
        x = (1 - s) ** 3 * x0 + 3 * (1 - s) ** 2 * s * x1 + 3 * (1 - s) * s * s * x2 + s ** 3 * x3
        lo, hi = (s, hi) if x < t else (lo, s)
    return (lo + hi) / 2


def unit_value(keys, x):
    """The value at x (0 - 1) of a curve of keys [[x, y, left dx, left dy, right dx, right dy], ...] in fx.curve_keys's shape:
    the value holds before its first key and after its last; no usable keys are a straight line."""
    try:
        ks = sorted(([float(a) for a in k][:6] for k in keys), key=lambda k: k[0])
        if len(ks) < 1 or any(len(k) != 6 for k in ks):
            raise ValueError
    except (TypeError, ValueError):
        return min(1.0, max(0.0, float(x)))
    return float(value({"keys": [[k[0] * US, k[1], k[2] * US, k[3], k[4] * US, k[5]] for k in ks]}, float(x) * US))


def span(p):
    """(first, last) key time, or None for a constant."""
    if not is_animated(p):
        return None
    return p["keys"][0][0], p["keys"][-1][0]


def max_abs(p):
    if not is_animated(p):
        return abs(value(p, 0))
    return max(abs(k[1]) for k in p["keys"])


def static(spec, t, fields):
    """Copy of dict spec with the listed animated fields evaluated at t."""
    out = dict(spec)
    for k in fields:
        if k in out:
            out[k] = value(out[k], t)
    return out


def from_jianying(kf_list, shift_us):
    """Jianying keyframe_list -> parameter; shift_us moves its time base to the clip start."""
    keys = []
    for k in kf_list:
        lc, rc = k.get("left_control", {}), k.get("right_control", {})
        keys.append([k.get("time_offset", 0) + shift_us, k["values"][0],
                     lc.get("x", 0.0), lc.get("y", 0.0), rc.get("x", 0.0), rc.get("y", 0.0)])
    keys.sort(key=lambda k: k[0])
    return {"keys": keys}


# -- motion recording (ui/livesync.py): a value changed while playing becomes keys --------------------
RECORD_ERROR = 0.005               # the simplified keys stray this much of the recorded range at most


def split_at(keys, t, tol):
    """Add a key at t to keys (changed in place) without changing the curve; nothing when one is within tol of t."""
    if not keys or any(abs(k[0] - t) <= tol for k in keys):
        return
    at = next((i for i, k in enumerate(keys) if k[0] > t), len(keys))
    v = value({"keys": keys}, t)
    new = [int(t), list(v) if isinstance(v, list) else v, 0.0, 0.0, 0.0, 0.0]
    if at == 0:                                          # before the first key: the same value, a straight line to it
        keys[0][2] = keys[0][3] = 0.0
    elif at == len(keys):
        keys[-1][4] = keys[-1][5] = 0.0                  # (after the last: its handle out did nothing)
    elif not discrete(keys[at - 1][1]):                  # de Casteljau: both halves keep the shape
        a, b = keys[at - 1], keys[at]
        number = not isinstance(a[1], (list, dict))      # (colours, paths: only the timing has handles)
        xs = (a[0], a[0] + a[4], b[0] + b[2], b[0])
        ys = (a[1], a[1] + a[5], b[1] + b[3], b[1]) if number else (0.0, 0.0, 1.0, 1.0)
        s = _solve(*xs, t)

        def halves(p0, p1, p2, p3):
            mix = lambda m, n: m + (n - m) * s
            q0, q1, q2 = mix(p0, p1), mix(p1, p2), mix(p2, p3)
            r0, r1 = mix(q0, q1), mix(q1, q2)
            return q0, r0, mix(r0, r1), r1, q2

        x, y = halves(*xs), halves(*ys)
        a[4], b[2] = x[0] - a[0], x[4] - b[0]
        new[2], new[4] = x[1] - x[2], x[3] - x[2]
        if number:
            a[5], b[3] = y[0] - a[1], y[4] - b[1]
            new[3], new[5] = y[1] - y[2], y[3] - y[2]
        else:
            a[5] = b[3] = 0.0
    keys.insert(at, new)


def _numbers(v):
    """The numbers of a value (a colour's, a vector's) as a flat list, or None (a choice, a path's parts)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return [v]
    if isinstance(v, list):
        out = [_numbers(x) for x in v]
        return None if any(x is None for x in out) else [n for x in out for n in x]
    return None


def simplify(samples, error=RECORD_ERROR):
    """The samples [(t, value)] that are needed as keys joined by straight lines: numbers stray at most `error` of the
    range they moved through; a choice keeps where it changes. The first and the last always stay."""
    n = len(samples)
    if n <= 2:
        return list(samples)
    rows = [_numbers(v) for _t, v in samples]
    if any(r is None or len(r) != len(rows[0]) for r in rows):
        if all(discrete(v) for _t, v in samples):
            return [s for i, s in enumerate(samples) if i in (0, n - 1) or s[1] != samples[i - 1][1]]
        return [s for i, s in enumerate(samples)                     # (the ends of every stretch that holds still)
                if i in (0, n - 1) or s[1] != samples[i - 1][1] or s[1] != samples[i + 1][1]]
    width = len(rows[0])
    allow = max([(max(r[j] for r in rows) - min(r[j] for r in rows)) * error for j in range(width)] + [1e-6])
    keep, todo = {0, n - 1}, [(0, n - 1)]
    while todo:                                                      # Ramer - Douglas - Peucker, by value
        i, j = todo.pop()
        t0, t1 = samples[i][0], samples[j][0]
        worst, far = None, allow
        for k in range(i + 1, j):
            f = (samples[k][0] - t0) / (t1 - t0)
            off = max(abs(rows[k][c] - (rows[i][c] + (rows[j][c] - rows[i][c]) * f)) for c in range(width))
            if off > far:
                worst, far = k, off
        if worst is not None:
            keep.add(worst)
            todo += [(i, worst), (worst, j)]
    return [samples[i] for i in sorted(keep)]


def record(keys, samples, step, back, duration, tol):
    """The keys after the samples [(t, value)] (in time order) were recorded over them: the part from the first
    sample to the last is the samples (simplified); before the step ahead of it the curve is what it was, and so
    it is again from `back` after it (or from an old key sooner than that), the value going there in a straight
    line. t in us from the clip's start, 0 - duration."""
    out = copy.deepcopy(keys)
    first, last = samples[0][0], samples[-1][0]
    lead, tail = first - step, min(last + back, duration)
    if lead >= 0:
        split_at(out, lead, tol)
    returns = any(last + tol < k[0] <= tail for k in out)           # (an old key soon enough: go back there)
    if not returns and tail > last + tol:
        split_at(out, tail, tol)
    head = [k for k in out if k[0] < first - tol]
    rest = [k for k in out if k[0] > last + tol]
    new = [[int(t), copy.deepcopy(v), 0.0, 0.0, 0.0, 0.0] for t, v in simplify(samples)]
    if head:
        head[-1][4] = head[-1][5] = 0.0
    if rest:
        rest[0][2] = rest[0][3] = 0.0
    return head + new + rest


# -- CSS cubic-bezier <-> Jianying handles ---------------------------------------------------------
def segment_bezier(a, b):
    """The segment from key a to key b as CSS cubic-bezier(x1, y1, x2, y2).
    y is relative to the value change; a flat segment (no change, or colours) gives y1=0,
    y2=1 since its handles cannot be expressed that way."""
    dt = b[0] - a[0] or 1
    x1, x2 = a[4] / dt, 1 + b[2] / dt
    dv = None if isinstance(a[1], list) or discrete(a[1]) or discrete(b[1]) else b[1] - a[1]
    if not dv:
        return x1, 0.0, x2, 1.0
    return x1, a[5] / dv, x2, 1 + b[3] / dv


def apply_bezier(a, b, x1, y1, x2, y2):
    """Shape the segment a -> b (key lists, changed in place) like CSS cubic-bezier.
    x is clamped to 0..1 so time keeps moving forward; y may overshoot."""
    x1, x2 = min(1.0, max(0.0, x1)), min(1.0, max(0.0, x2))
    dt = b[0] - a[0]
    dv = 0.0 if isinstance(a[1], list) or discrete(a[1]) or discrete(b[1]) else b[1] - a[1]
    a[4], a[5] = x1 * dt, y1 * dv
    b[2], b[3] = (x2 - 1) * dt, (y2 - 1) * dv


def parse_bezier(text):
    """'cubic-bezier(0.42, 0, 0.58, 1)' or '0.42 0 0.58 1' -> four floats."""
    t = text.strip().lower()
    if t.startswith("cubic-bezier"):
        t = t[len("cubic-bezier"):]
    nums = [x for x in t.replace("(", " ").replace(")", " ").replace(",", " ").split() if x]
    if len(nums) != 4:
        raise ValueError(tr("需要四個數字：x1, y1, x2, y2"))
    return tuple(float(n) for n in nums)
