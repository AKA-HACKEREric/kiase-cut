"""The 時間 nodes: timecodes, seconds, frames and dates, each turned into the others and reckoned with (value nodes as valuenodes.py's,
worked out on the CPU).

Two things go through the links, both plain words or numbers any other node takes too:
a time    how long - seconds as a number, or words: 01:02:03:15 (the last part frames), 01:02:03;15 (drop-frame), 1:02:03.5, 1:23.45,
          12.5, 90f (frames). Where a node takes one, both may be linked in (read_time)
a date    2026-12-10 21:30:00, as 日期時間 writes it (valuenodes.parse_date); one that cannot be read gives "" and zeros

A timecode counts the frames there are: at 29.97 thirty of them to a "second", as the timeline does."""
import calendar
import datetime
import math
import re

from .. import fx, textvars
from ..i18n import N_
from . import graph as G
from . import kinds as K
from . import values
from . import valuenodes as V

CATEGORY = N_("時間")
REFS, _N = [], fx.BUILTIN + "nodes/"
MOST_S = 1e10                                # (a time no longer than this, s)
_PARTS = re.compile(r"^(\d+(?:[:;]\d+){0,3})(\.\d+)?$")


# -- timecode ---------------------------------------------------------------------------------------------------------------------
def nominal(fps):
    """How many frames a timecode counts to a second: 24 for 23.976, 30 for 29.97."""
    return max(1, int(round(fps)))


def dropped(fps):
    """How many frame numbers a drop-frame timecode leaves out each minute but every tenth; 0 where there is no such timecode."""
    n = nominal(fps)
    return n // 15 if n % 30 == 0 and abs(fps - n) > 1e-6 else 0


def frames_of(h, m, s, f, fps, drop=False):
    """The frame a timecode names."""
    n, d = nominal(fps), dropped(fps) if drop else 0
    minutes = h * 60 + m
    return (minutes * 60 + s) * n + f - d * (minutes - minutes // 10)


def tc_parts(frames, fps, drop=False):
    """(h, m, s, f) of a frame's timecode (frames: not negative)."""
    n, d = nominal(fps), dropped(fps) if drop else 0
    if d:
        tens, rest = divmod(frames, n * 600 - 9 * d)
        frames += 9 * d * tens + (d * ((rest - d) // (n * 60 - d)) if rest > d else 0)
    s = frames // n
    return s // 3600, s // 60 % 60, s % 60, frames % n


def tc_text(frames, fps, drop=False):
    h, m, s, f = tc_parts(abs(frames), fps, drop)
    wide = max(2, len(str(nominal(fps) - 1)))
    return f"{'-' if frames < 0 else ''}{h:02d}:{m:02d}:{s:02d}{';' if drop and dropped(fps) else ':'}{f:0{wide}d}"


def read_time(words, fps):
    """The seconds a time in words says; None: it says none."""
    w = str(words).strip().replace("；", ";").replace("：", ":")
    neg = w.startswith("-")
    w = w.lstrip("+-").strip()
    if re.fullmatch(r"\d+\s*[fF格]", w):
        t = int(re.match(r"\d+", w)[0]) / fps
    else:
        m = _PARTS.match(w) or re.match(r"^()(\.\d+)$", w)
        if not m:
            return None
        parts = [int(x) for x in re.split("[:;]", m[1])] if m[1] else [0]
        if len(parts) == 4:
            if m[2]:
                return None
            t = frames_of(*parts, fps, ";" in w) / fps
        else:
            t = 0.0
            for x in parts:
                t = t * 60 + x
            t += float(m[2] or 0)
    return max(-MOST_S, min(MOST_S, -t if neg else t))


# -- dates ------------------------------------------------------------------------------------------------------------------------
def date_text(d):
    return "" if d is None else f"{d.year:04d}-{d.month:02d}-{d.day:02d} {d.hour:02d}:{d.minute:02d}:{d.second:02d}"


def moved(d, years=0, months=0, **more):
    """Date d moved on (days, hours, minutes, seconds in more); a month that has no such day: its last. None past the calendar."""
    try:
        y, m = divmod(d.year * 12 + d.month - 1 + int(years) * 12 + int(months), 12)
        d = d.replace(year=y, month=m + 1, day=min(d.day, calendar.monthrange(y, m + 1)[1]))
        return d + datetime.timedelta(**more)
    except (OverflowError, ValueError):
        return None


def from_unix(seconds, offset_h=None):
    """The date at `seconds` since 1970 (UTC), by the computer's time zone, or offset_h hours ahead of UTC; None past the calendar."""
    try:
        if offset_h is None:
            return datetime.datetime.fromtimestamp(seconds)
        return datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=seconds + offset_h * 3600)
    except (OverflowError, ValueError, OSError):
        return None


def to_unix(d):
    try:
        return d.timestamp()
    except (OverflowError, ValueError, OSError):
        return (d - datetime.datetime(1970, 1, 1)).total_seconds()


def day_seconds(d):
    return d.hour * 3600 + d.minute * 60 + d.second + d.microsecond / 1e6


# -- the nodes ----------------------------------------------------------------------------------------------------------------------
def _fps(name="rate", label=N_("影格率")):
    return fx.Param(name, "float", 0.0, 0.0, 1000.0, label)


def _drop():
    return fx.Param("drop", "bool", False, label=N_("丟格"))


def _menu(name, label, items):
    return fx.Param(name, "menu", items[0], label=label, items=list(items))


def _seconds(name="seconds", label=N_("秒"), default=0.0):
    return fx.Param(name, "float", default, -MOST_S, MOST_S, label)


def node(name, title, about, params, outputs, work, times=(), rates=("rate",)):
    """Register a node of this set. work(s, v) -> {output: value} (or the one value), s = {parameter: value now}: those of `times` in
    seconds (None: not a time), those of `rates` a frame rate, the project's for 0."""
    d = V.define(name, title, about, params, outputs, lambda s, out: None, category=CATEGORY)
    kinds = {o: kind for o, kind, _label in outputs}
    rates = [r for r in rates if any(p.name == r for p in params)]

    def run(v, nid, _node, out):
        s = v.filter_values(nid, d, strict=True)
        for r in rates:
            s[r] = float(s[r]) if s[r] > 0 else float(v.fps)
        for t in times:
            link = v.feed(nid, G.PARAM + t)
            got = v.out(*link) if link is not None else None
            if got is not None and got[0] in (K.FLOAT, K.INT):     # (a number is seconds, all its decimals)
                s[t] = max(-MOST_S, min(MOST_S, float(got[1]))) if math.isfinite(got[1]) else 0.0
            else:
                s[t] = read_time(s[t], s[rates[0]] if rates else float(v.fps))
        o = out if out in kinds else outputs[0][0]
        got = work(s, v)
        got = got[o] if isinstance(got, dict) else got
        kind = kinds[o]
        return kind, {K.STRING: str, K.INT: int, K.BOOL: bool, K.FLOAT: float}[kind](got)
    values.FILTERS[name] = run
    REFS.append(_N + name)
    return d


def _tc(seconds, s, rate=None):
    """{"": the timecode, seconds, frame} of a time (None: 0)."""
    fps = rate or s["rate"]
    n = int(round((seconds or 0.0) * fps))
    return {"": tc_text(n, fps, s.get("drop")), "seconds": seconds or 0.0, "frame": n}


TC_OUT = [("", "string", N_("時間碼")), ("seconds", "float", N_("秒")), ("frame", "int", N_("影格"))]
ZERO = "00:00:00:00"

# 時間碼
node("tc_read", N_("時間碼轉秒"), N_("節點用：把打成字的時間讀成秒數和第幾格。看得懂 01:02:03:15（最後是格）、01:02:03;15（丟格）、1:02:03.5、1:23.45、12.5（秒）、90f（格）。讀不懂就是 0，「讀得懂」是假。影格率 0 是照專案的"),
     [V.text("code", N_("時間碼"), ZERO), _fps()],
     [("seconds", "float", N_("秒")), ("frame", "int", N_("影格")), ("good", "bool", N_("讀得懂"))],
     lambda s, v: {"seconds": s["code"] or 0.0, "frame": round((s["code"] or 0.0) * s["rate"]), "good": s["code"] is not None}, times=("code",))
node("tc_write", N_("秒轉時間碼"), N_("節點用：把秒數寫成時間碼（時:分:秒:格）。影格率可以和專案不同；29.97 和 59.94 可以寫成丟格的（最後用 ; 隔開），長時間下來和實際的時間對得上。影格率 0 是照專案的"),
     [_seconds(), _fps(), _drop()], TC_OUT[:1] + TC_OUT[2:], lambda s, v: _tc(s["seconds"], s))


def _split_tc(s, v):
    t = s["code"] or 0.0
    n = int(round(abs(t) * s["rate"]))
    h, m, sec, f = tc_parts(n, s["rate"], s["drop"])
    ms = int(round(abs(t) * 1000)) % 1000
    return {"h": h, "m": m, "s": sec, "f": f, "ms": ms, "frame": -n if t < 0 else n, "neg": t < 0}


node("tc_split", N_("分離時間碼"), N_("節點用：把時間碼拆成時、分、秒、格，各是一個整數，另外給毫秒、總共第幾格，和是不是負的。也可以直接接秒數。影格率 0 是照專案的"),
     [V.text("code", N_("時間碼"), ZERO), _fps(), _drop()],
     [("h", "int", N_("時")), ("m", "int", N_("分")), ("s", "int", N_("秒")), ("f", "int", N_("格")), ("ms", "int", N_("毫秒")),
      ("frame", "int", N_("總格數")), ("neg", "bool", N_("是負的"))], _split_tc, times=("code",))


def _join_tc(s, v):
    n = frames_of(0, 0, s["hours"] * 3600 + s["minutes"] * 60 + s["secs"], s["frames"], s["rate"])
    if s["drop"] and min(s["hours"], s["minutes"], s["secs"], s["frames"]) >= 0:
        rate = nominal(s["rate"])
        total = s["hours"] * 3600 + s["minutes"] * 60 + s["secs"] + s["frames"] // rate            # (75 s: a minute more, which leaves numbers out too)
        n = frames_of(total // 3600, total // 60 % 60, total % 60, s["frames"] % rate, s["rate"], True)
    return dict(_tc(n / s["rate"], s), frame=n)


node("tc_join", N_("組合時間碼"), N_("節點用：把時、分、秒、格合成一個時間碼，也給秒數和總共第幾格。超過的會進位：75 秒就是 1 分 15 秒。影格率 0 是照專案的"),
     [V.whole("hours", N_("時")), V.whole("minutes", N_("分")), V.whole("secs", N_("秒"), 0, -10 ** 9, 10 ** 9), V.whole("frames", N_("格"), 0, -10 ** 9, 10 ** 9),
      _fps(), _drop()], TC_OUT, _join_tc)

TC_OPS = (N_("相加"), N_("相減"), N_("相差"), N_("較早的"), N_("較晚的"))


def _tc_math(s, v):
    a, b = s["a"] or 0.0, s["b"] or 0.0
    return _tc({TC_OPS[0]: a + b, TC_OPS[1]: a - b, TC_OPS[2]: abs(a - b), TC_OPS[3]: min(a, b)}.get(s["op"], max(a, b)), s)


node("tc_math", N_("時間碼運算"), N_("節點用：兩個時間相加、相減、差多少，或挑較早、較晚的那個。A 和 B 可以是時間碼，也可以是秒數。影格率 0 是照專案的"),
     [_menu("op", N_("運算"), TC_OPS), V.text("a", "A", ZERO), V.text("b", "B", ZERO), _fps(), _drop()], TC_OUT, _tc_math, times=("a", "b"))

KEEP = (N_("時間不變"), N_("格數不變"))


def _tc_rate(s, v):
    t = s["code"] or 0.0
    return _tc(t if s["keep"] == KEEP[0] else round(t * s["rate"]) / s["rate2"], s, s["rate2"])


node("tc_rate", N_("換影格率"), N_("節點用：把一個影格率的時間碼換成另一個影格率的。「時間不變」：同一個時刻，格的數字不同；「格數不變」：同樣是第幾格，播的時間變長或變短（24 格的片子用 25 播就是這樣）。影格率 0 是照專案的"),
     [V.text("code", N_("時間碼"), ZERO), _menu("keep", N_("方式"), KEEP), _fps(label=N_("原影格率")), _fps("rate2", N_("新影格率")), _drop()],
     TC_OUT, _tc_rate, times=("code",), rates=("rate", "rate2"))

UNITS = (N_("秒"), N_("毫秒"), N_("分"), N_("時"), N_("天"), N_("影格"), N_("拍"))
_UNIT_S = dict(zip(UNITS, (1.0, 0.001, 60.0, 3600.0, 86400.0)))


def _convert(s, v):
    one = lambda u: _UNIT_S.get(u) or (1.0 / s["rate"] if u == UNITS[5] else 60.0 / max(s["bpm"], 1e-6))
    return s["amount"] * one(s["unit"]) / one(s["unit2"])


_units = [fx.Param("amount", "float", 1.0, -1e12, 1e12, N_("數值")), _menu("unit", N_("從"), UNITS), _menu("unit2", N_("換算成"), UNITS[5:6] + UNITS[:5] + UNITS[6:]),
          _fps(), fx.Param("bpm", "float", 120.0, 1.0, 1000.0, "BPM")]
node("time_convert", N_("時間換算"), N_("節點用：把一段時間從一個單位換成另一個：毫秒、秒、分、時、天、影格、拍。影格照影格率算，拍照 BPM 算。影格率 0 是照專案的"),
     _units, [("", "float", N_("數值"))], _convert)


def _range(s, v):
    t, a, b = (s[k] or 0.0 for k in ("moment", "start", "stop"))
    if b < a:                                                      # (22:00:00 - 06:00:00: over midnight)
        b += 86400.0
        t += 86400.0 if t < a else 0.0
    return {"inside": a <= t < b, "amount": min(1.0, max(0.0, (t - a) / (b - a))) if b > a else float(t >= a)}


node("time_range", N_("時間區間"), N_("節點用：時間在不在「開始」和「結束」之間，還有走到哪裡了（開始是 0，結束是 1）。三個都可以是時間碼或秒數。結束比開始早就是跨過午夜：22:00:00 到 06:00:00。影格率 0 是照專案的"),
     [V.text("moment", N_("時間"), "00:00:00"), V.text("start", N_("開始"), "00:00:00"), V.text("stop", N_("結束"), "00:00:10"), _fps()],
     [("inside", "bool", N_("在區間裡")), ("amount", "float", N_("進度"))], _range, times=("moment", "start", "stop"))

# 日期
ZONES = (N_("電腦的時區"), N_("自己設定"))


def _now(s, v):
    t = textvars.now() + s["add"]
    d = from_unix(t, None if s["zone"] == ZONES[0] else s["ahead"])
    return {"": date_text(d), "today": day_seconds(d) if d else 0.0, "unix": t}


_ahead = fx.Param("ahead", "float", 8.0, -14.0, 14.0, N_("比 UTC 快幾小時"))
_ahead.show = [("zone", False, [ZONES[1]])]
node("time_now", N_("系統時間"), N_("節點用：電腦的時鐘現在的日期時間、今天過了幾秒，和 1970 年起的秒數。時區可以自己設定，拿來顯示別的地方的時間。匯出的影片從開始匯出的那一刻起一秒一秒走"),
     [_menu("zone", N_("時區"), ZONES), _ahead, _seconds("add", N_("加秒數"))],
     [("", "string", N_("日期時間")), ("today", "float", N_("今天過了幾秒")), ("unix", "float", N_("1970 年起的秒數"))], _now)

TIME_SOURCES = (N_("系統時間"), N_("持續時間"), N_("從「開始」起算"), N_("停在「開始」"))
TIME_PARTS = [("year", "int", N_("年")), ("month", "int", N_("月")), ("day", "int", N_("日")), ("weekday", "int", N_("星期（1–7）")),
              ("hour", "int", N_("時（0–23）")), ("hour12", "int", N_("時（1–12）")), ("minute", "int", N_("分")), ("second", "int", N_("秒")),
              ("exact", "float", N_("秒（含小數）")), ("half", "string", "AM / PM"), ("part", "float", N_("一天過了多少（0–1）"))]


def _split_date(s, v):
    """持續時間 has no date: its 日 are the whole days gone by."""
    source, clip_s, add = s["origin"], v.t / 1_000_000, float(s["add"])
    if source == TIME_SOURCES[1]:
        days, rest = divmod(max(0.0, round(clip_s + add, 6)), 86400.0)                  # (a frame's time may be a hair short of its second)
        at, date = datetime.datetime(2000, 1, 1) + datetime.timedelta(seconds=rest), (0, 0, int(days), 0)
    else:
        if source in TIME_SOURCES[2:]:
            at = moved(V.parse_date(s["start"]) or V.parse_date(V.DATE_START), seconds=add + (clip_s if source == TIME_SOURCES[2] else 0.0))
        else:
            at = from_unix(textvars.now() + add)
        date = (at.year, at.month, at.day, at.isoweekday()) if at else (0, 0, 0, 0)
        at = at or datetime.datetime(2000, 1, 1)
    return dict(zip(("year", "month", "day", "weekday"), date), hour=at.hour, hour12=at.hour % 12 or 12, minute=at.minute, second=at.second,
                exact=at.second + at.microsecond / 1e6, half="AM" if at.hour < 12 else "PM", part=day_seconds(at) / 86400.0)


def _date_in(name="date", label=N_("日期時間")):
    return V.text(name, label, V.DATE_START)


_start = _date_in("start", N_("開始"))
_start.show = [("origin", False, list(TIME_SOURCES[2:]))]
node("time_split", N_("分離時間"), N_("節點用：把日期時間拆成一個一個數值：年、月、日、星期（一是 1，日是 7）、時、分、秒、AM / PM，還有一天過了多少（0 是午夜，0.5 是中午）。時間可以是電腦的時鐘、片段出現後過了多久（這時沒有年月，「日」是過了幾天）、從自己打的日期時間起算，或就停在那個日期時間（別的節點算出來的日期接到「開始」）。「加秒數」可以往前或往後推"),
     [_menu("origin", N_("時間"), TIME_SOURCES), _start, _seconds("add", N_("加秒數"))], TIME_PARTS, _split_date)


def _join_date(s, v):
    d = moved(datetime.datetime(2000, 1, 1), years=s["years"] - 2000, months=s["months"] - 1, days=s["days"] - 1, hours=s["hours"], minutes=s["minutes"], seconds=s["secs"])
    return date_text(d)


node("date_join", N_("組合日期"), N_("節點用：把年、月、日、時、分、秒合成一個日期時間。超過的會進位：13 月就是明年 1 月，32 日就是下個月"),
     [V.whole("years", N_("年"), 2026, 1, 9999), V.whole("months", N_("月"), 1), V.whole("days", N_("日"), 1), V.whole("hours", N_("時")), V.whole("minutes", N_("分")),
      _seconds("secs")], [("", "string", N_("日期時間"))], _join_date)
node("date_add", N_("日期加減"), N_("節點用：把日期時間往後推幾年、幾月、幾天、幾小時…，負的往前。那個月沒有那一天就用最後一天：1 月 31 日加一個月是 2 月底"),
     [_date_in(), V.whole("years", N_("年")), V.whole("months", N_("月")), _seconds("days", N_("天")), _seconds("hours", N_("時")), _seconds("minutes", N_("分")), _seconds("secs")],
     [("", "string", N_("日期時間"))],
     lambda s, v: date_text((lambda d: d and moved(d, s["years"], s["months"], days=s["days"], hours=s["hours"], minutes=s["minutes"], seconds=s["secs"]))(V.parse_date(s["date"])) or None))


def _date_diff(s, v):
    a, b = V.parse_date(s["date"]), V.parse_date(s["date2"])
    t = (b - a).total_seconds() if a and b else 0.0
    n = int(abs(t))
    return {"total": t, "d": n // 86400, "h": n // 3600 % 24, "m": n // 60 % 60, "s": n % 60, "past": t < 0}


node("date_diff", N_("日期相差"), N_("節點用：從一個日期時間到另一個差多久：總秒數（到得比較早就是負的），和拆開的幾天、幾小時、幾分、幾秒"),
     [_date_in("date", N_("從")), _date_in("date2", N_("到"))],
     [("total", "float", N_("總秒數")), ("d", "int", N_("天")), ("h", "int", N_("時")), ("m", "int", N_("分")), ("s", "int", N_("秒")), ("past", "bool", N_("已經過了"))], _date_diff)


def _date_format(s, v):
    d = V.parse_date(s["date"])
    return textvars.format_date(d, s["shape"]) if d else ""


node("date_format", N_("日期格式"), N_("節點用：照自己打的格式寫日期時間。yyyy MM dd：年月日，M d：不補 0，W：星期（一到日），ddd：星期（英文），MMM：月份（英文），HH mm ss：時分秒，h 加 tt 或 A：十二小時制（上午／下午或 AM / PM）"),
     [_date_in(), V.text("shape", N_("格式"), "yyyy/MM/dd HH:mm")], [("", "string", N_("字串"))], _date_format)


def _date_info(s, v):
    d = V.parse_date(s["date"])
    if d is None:
        return dict.fromkeys(("yday", "week", "days", "leap", "today", "unix"), 0)
    return {"yday": d.timetuple().tm_yday, "week": d.isocalendar()[1], "days": calendar.monthrange(d.year, d.month)[1], "leap": calendar.isleap(d.year),
            "today": day_seconds(d), "unix": to_unix(d)}


node("date_info", N_("日期資訊"), N_("節點用：一個日期時間是那一年的第幾天、第幾週（ISO，週一開始）、那個月有幾天、是不是閏年、那一天過了幾秒，和 1970 年起的秒數"),
     [_date_in()], [("yday", "int", N_("一年的第幾天")), ("week", "int", N_("第幾週")), ("days", "int", N_("這個月有幾天")), ("leap", "bool", N_("閏年")),
                    ("today", "float", N_("當天過了幾秒")), ("unix", "float", N_("1970 年起的秒數"))], _date_info)
node("date_unix", N_("秒轉日期"), N_("節點用：把 1970 年起的秒數（Unix 時間）換成日期時間，照電腦的時區"),
     [_seconds("seconds", N_("1970 年起的秒數"))], [("", "string", N_("日期時間"))], lambda s, v: date_text(from_unix(s["seconds"])))

TIMED = (_N + "time_split", _N + "time_now")      # (what they give moves with the time: never still)


def reads_clock(ref, origin):
    """Whether a node shows the computer's clock (origin(): what its 時間 is set to)."""
    return ref == _N + "time_now" or (ref == _N + "time_split" and origin() not in TIME_SOURCES[1:])
