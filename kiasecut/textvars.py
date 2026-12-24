"""文字變數: values a text shows that keyframes can change - text["vars"] [{name, kind, value, …}],
written into the words as {name}.

kind      value (keyframes: curves.py)          shown as
number    a whole number (eases, rounded)       12
float     a number (eases)                      3.14 - `decimals` places (definition), or
                                                {name:.Nf} for this place only
color     [r, g, b] 0 - 1 (eases)               #rrggbb (typed as HEX)
time      seconds (eases)                       by `format` (definition), or {name:format}:
                                                hh mm ss: hours, minutes, seconds (two digits;
                                                h m s: as many as they need), ff: frames (at the
                                                project's rate), SSS / SS / S: thousandths,
                                                hundredths, tenths; anything else as written
text      words (held to the next keyframe)     as typed

A time with a "source" runs by itself, value seconds ahead of it (SOURCES):
elapsed   how long the clip has shown (HH, H: as hh, h)
clock     the computer's clock, by the tokens of format_clock - the moment it is drawn; an export's runs on from
            when it began (clock_at)

\\{ shows a { as it is (so does a {name} with no such variable)."""
import functools
import re
import threading
import time
from contextlib import contextmanager

from . import curves
from .i18n import N_, tr

KINDS = {"number": "數字", "float": "浮點數", "color": "顏色", "time": "時間", "text": "文字"}
DEFAULTS = {"number": 0, "float": 0.0, "color": [1.0, 1.0, 1.0], "time": 0.0, "text": ""}
NAME = re.compile(r"^[A-Za-z_一-鿿][\w一-鿿]*$")
REF = re.compile(r"\\\{|\{([A-Za-z_一-鿿][\w一-鿿]*)(?::([^{}]*))?\}")
TIME_TOKENS = re.compile(r"hh|h|mm|m|ss|s|ff|SSS|SS|S")
SOURCES = {"": N_("自己設定"), "elapsed": N_("持續時間"), "clock": N_("系統時間")}
FORMATS = {"": ("mm:ss", "hh:mm:ss", "mm:ss.SS"), "elapsed": ("HH:mm:ss", "mm:ss", "H:mm:ss", "mm:ss.S"),
           "clock": ("HH:mm:ss", "HH:mm", "hh:mm:ss A", "tt h:mm", "yyyy/MM/dd", "yyyy-MM-dd HH:mm:ss", "M月d日 星期W", "ddd MMM d")}
CLOCK_TOKENS = re.compile(r"yyyy|yy|MMMM|MMM|MM|M|dddd|ddd|dd|d|W|HH|H|hh|h|mm|m|ss|s|SSS|SS|S|tt|A")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_here = threading.local()
_rate = [30.0]                               # the open project's frame rate (set_rate)


def default_value(kind):
    v = DEFAULTS[kind]
    return list(v) if isinstance(v, list) else v


def variables(tx):
    return tx.get("vars") or []


def find(tx, name):
    return next((v for v in variables(tx) if v["name"] == name), None)


def hex_of(rgb):
    return "#" + "".join(f"{int(round(min(1.0, max(0.0, x)) * 255)):02x}" for x in list(rgb)[:3])


def parse_hex(text):
    """[r, g, b] of #rrggbb (or rrggbb, #rgb); ValueError otherwise."""
    t = text.strip().lstrip("#")
    if len(t) == 3:
        t = "".join(ch * 2 for ch in t)
    if len(t) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in t):
        raise ValueError(tr("顏色要寫成 #rrggbb"))
    return [int(t[i:i + 2], 16) / 255 for i in (0, 2, 4)]


def format_time(seconds, fmt, fps=30.0):
    """seconds shown by fmt (the module's time tokens)."""
    neg = seconds < 0
    s = abs(seconds)
    whole = int(s)
    parts = {"h": whole // 3600, "m": whole // 60 % 60, "s": whole % 60}
    has_h = "h" in fmt
    has_m = "m" in fmt
    if not has_h:
        parts["m"] = whole // 60 if has_m else 0
    if not has_m and not has_h:
        parts["s"] = whole
    frac = s - whole

    def tok(m):
        t = m.group(0)
        if t in ("hh", "mm", "ss"):
            return f"{parts[t[0]]:02d}"
        if t in ("h", "m", "s"):
            return str(parts[t])
        if t == "ff":
            return f"{int(frac * fps + 1e-6):02d}"
        n = len(t)                                       # S / SS / SSS
        return f"{int(frac * 10 ** n + 1e-6):0{n}d}"
    return ("-" if neg else "") + TIME_TOKENS.sub(tok, fmt)


@contextmanager
def clock_at(seconds):
    """What this thread draws meanwhile shows the computer's clock as it is at `seconds` (since 1970): a picture is drawn some frames
    before it is seen."""
    was = getattr(_here, "now", None)
    _here.now = seconds
    try:
        yield
    finally:
        _here.now = was


def now():
    at = getattr(_here, "now", None)
    return time.time() if at is None else at


def format_clock(seconds, fmt):
    """The local date and time at `seconds` (since 1970) by fmt: yyyy yy, MM M (MMM MMMM: the month's English name), dd d, W (一 … 日),
    ddd dddd (the day's English name), HH H (0 - 23), hh h (1 - 12 when there is an A - AM / PM - or tt - 上午 / 下午), mm m, ss s, SSS SS S."""
    return _format(time.localtime(seconds), seconds - int(seconds), fmt)


def format_date(d, fmt):
    """The same of a datetime."""
    return _format(d.timetuple(), d.microsecond / 1e6, fmt)


def _format(d, frac, fmt):
    half = "A" in fmt or "tt" in fmt
    hour = (d.tm_hour % 12 or 12) if half else d.tm_hour
    numbers = {"H": d.tm_hour, "h": hour, "m": d.tm_min, "s": d.tm_sec, "M": d.tm_mon, "d": d.tm_mday}

    def tok(m):
        t = m.group(0)
        if t[0] == "y":
            return f"{d.tm_year:04d}" if len(t) == 4 else f"{d.tm_year % 100:02d}"
        if t in ("MMMM", "MMM"):
            return MONTHS[d.tm_mon - 1][:None if len(t) == 4 else 3]
        if t in ("dddd", "ddd"):
            return DAYS[d.tm_wday][:None if len(t) == 4 else 3]
        if t == "W":
            return "一二三四五六日"[d.tm_wday]
        if t == "A":
            return "AM" if d.tm_hour < 12 else "PM"
        if t == "tt":
            return "上午" if d.tm_hour < 12 else "下午"
        if t[0] == "S":
            return f"{int(frac * 10 ** len(t)):0{len(t)}d}"
        return f"{numbers[t[0]]:0{len(t)}d}"
    return CLOCK_TOKENS.sub(tok, fmt)


def _running(v, t, val, fmt, fps):
    """A time variable with a source, at clip time t."""
    if v["source"] == "clock":
        return format_clock(now() + val, fmt)
    return format_time(t / curves.US + val + 1e-4, fmt.replace("H", "h"), fps)       # (a frame's time may be a hair before its second)


def shown(v, t, spec=None, fps=30.0):
    """Variable v's value at clip time t as words (spec: what follows its name's colon)."""
    kind = v.get("kind", "text")
    val = curves.value(v.get("value", default_value(kind)), t)
    if kind == "number":
        return str(int(round(float(val))))
    if kind == "float":
        m = re.fullmatch(r"\.?(\d+)f?", spec.strip()) if spec else None
        places = int(m.group(1)) if m else int(v.get("decimals", 2))
        return f"{float(val):.{max(0, min(10, places))}f}"
    if kind == "color":
        return hex_of(val)
    if kind == "time":
        fmt = spec if spec else v.get("format") or "mm:ss"
        return _running(v, t, float(val), fmt, fps) if v.get("source") in RUNNING else format_time(float(val), fmt, fps)
    return str(val)


def expand(tx, t, fps=30.0):
    """A text's words at clip time t with its variables written in."""
    text = tx.get("content", "")
    vs = {v["name"]: v for v in variables(tx)}
    if not vs and "\\{" not in text:
        return text

    def sub(m):
        if m.group(0) == "\\{":
            return "{"
        v = vs.get(m.group(1))
        return m.group(0) if v is None else shown(v, t, m.group(2), fps)
    return REF.sub(sub, text)


RUNNING = ("elapsed", "clock")


def _nodes(tx):
    """The module of a text's own nodes, when tx has them on; None (nothing loaded, nothing asked) for any other text."""
    if not (tx.get("nodes") or {}).get("on"):
        return None
    from . import textnodes                      # (it is built on this module)
    return textnodes


def runs(tx):
    """Whether its words change by themselves (a time with a source)."""
    return any(v.get("kind") == "time" and v.get("source") in RUNNING for v in variables(tx or {}))


def shows_clock(tx):
    """Whether its words are of the computer's clock: other ones each time the same moment is drawn."""
    return any(v.get("kind") == "time" and v.get("source") == "clock" for v in variables(tx or {}))


def animated(tx):
    """Whether its words change along the clip (a variable with keyframes, or one that runs by itself)."""
    if runs(tx) or any(curves.is_animated(v.get("value")) for v in variables(tx)):
        return True
    own = _nodes(tx)
    return own is not None and own.moves(tx)


def set_rate(fps):
    """The frame rate of the project that is open: what rate() gives where nothing says another."""
    _rate[0] = float(fps)


def rate():
    """The frame rate words are written at here: that of the view this thread is drawing (at_view_rate), else the open project's."""
    return getattr(_here, "fps", None) or _rate[0]


@contextmanager
def rate_at(fps):
    was = getattr(_here, "fps", None)
    _here.fps = float(fps)
    try:
        yield
    finally:
        _here.fps = was


def viewing():
    """Whether a text's nodes show what their 預覽 node takes, here: True while the editor's preview is drawn (never an export), None
    where nothing is being drawn."""
    return getattr(_here, "viewing", None)


@contextmanager
def viewing_as(on):
    was = viewing()
    _here.viewing = on
    try:
        yield
    finally:
        _here.viewing = was


def at_view_rate(draw):
    """Decorator of a renderer's draw(self, view, …): meanwhile rate() is the view's (an export may have another than the project), and
    viewing() whether it is the editor's; and the 自動排版 in it are drawn as layoutrun.drawing says."""
    @functools.wraps(draw)
    def drawn(self, view, *a, **k):
        from . import layoutrun                  # (it is built on this module)
        with rate_at(view["fps"]), viewing_as(bool(view.get("editing"))), \
                layoutrun.drawing(view, self.layouts if view.get("shared_copy") or view.get("unwritten") else None):
            return draw(self, view, *a, **k)
    return drawn


def clip_spec(c, t, fields, fps=None):
    """spec_at of text clip c."""
    return spec_at(c["text"], t, fields, fps, c.get("duration_us"))


def spec_at(tx, t, fields, fps=None, length=None):
    """A text's spec at clip time t (curves.static of fields) with its variables written into its
    words, and those through its nodes (textnodes.py) - what is drawn. fps: None - rate()'s. length: the clip's, us."""
    fps = rate() if fps is None else fps
    spec = curves.static(tx, t, fields)
    own = _nodes(tx)
    spec.pop("nodes", None)                     # (what is drawn is known by the spec: the graph is no part of it)
    if tx.get("editing"):                       # (words being typed show as typed: the caret is a place in them)
        return spec
    if tx.get("vars") or "\\{" in tx.get("content", ""):
        spec["content"] = expand(tx, t, fps)
        spec.pop("vars", None)
    if own is not None:
        spec["content"] = own.result(tx, spec["content"], t, fps, length, bool(viewing()))[0]
    return spec
