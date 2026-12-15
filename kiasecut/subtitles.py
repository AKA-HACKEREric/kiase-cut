"""字幕的後期編輯: a subtitle line is a text clip; this keeps the time of every one of its characters and edits lines by them.

A clip made by 自動字幕 (or 匯入字幕) carries clip["subtitle"]:

    {"text": the words those times are for, "t": [[start, end] of each character, in us], "w": [indices where a word starts]}

Times are counted from the clip's source zero (start_us - source_start_us), so they stay with the words when the clip is
moved or trimmed. When the words were changed somewhere else (屬性, the 字幕 panel) "text" no longer matches the content: the
times are matched to the new words (difflib: kept characters keep theirs, new ones share the time of what they replaced or of
the gap they went into). A text clip without any is spread evenly over its length.

The edits (each one undo step, given the open level as edit.py's are):
    split_at       one line in two before a character, at that character's time
    merge          two lines of one track into one
    explode        one line into a clip per word or per character
    regroup        the lines of a track cut again (characters per line, pause), without listening again
    replace_all    找與取代 in the words of several lines
    set_char_times 逐字時間微調
"""
import copy
import difflib
import re
import unicodedata

from . import edit
from .edit import MIN_US, EditError
from .i18n import tr

KEY = "subtitle"


def origin(c):
    return int(c["start_us"]) - int(c.get("source_start_us", 0) or 0)


def content(c):
    v = (c.get("text") or {}).get("content", "")
    return v if isinstance(v, str) else ""


def _cjk(ch):
    return ch and (unicodedata.east_asian_width(ch) in "WF" or unicodedata.category(ch).startswith("Lo") and ord(ch) > 0x2E80)


def _punct(ch):
    return unicodedata.category(ch)[0] in "PS"


def guess_words(text):
    """Word starts of words without whisper's: after a space, at every CJK character, around punctuation."""
    out = []
    for i, ch in enumerate(text):
        if ch.isspace():
            continue
        prev = text[i - 1] if i else ""
        if not prev or prev.isspace() or _cjk(ch) or _cjk(prev) or _punct(ch) != _punct(prev):
            out.append(i)
    return out


def spread(text, a, b):
    """Times of text's characters spread evenly over [a, b] (spaces get none of their own)."""
    n = sum(1 for ch in text if not ch.isspace()) or 1
    step, k, out = (b - a) / n, 0, []
    for ch in text:
        if ch.isspace():
            t = a + step * k
            out.append([round(t), round(t)])
        else:
            out.append([round(a + step * k), round(a + step * (k + 1))])
            k += 1
    return out


def realign(old, old_t, new):
    """Times for the characters of new, from those of old (old_t): what was kept keeps its time."""
    if not old_t:
        return []
    out = [None] * len(new)
    sm = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                out[j1 + k] = list(old_t[i1 + k])
        elif j2 > j1:
            if i2 > i1:                                     # (replaced: the new words take the old ones' time)
                a, b = old_t[i1][0], old_t[i2 - 1][1]
            else:                                           # (put in: the gap between its neighbours)
                a = old_t[i1 - 1][1] if i1 else old_t[0][0]
                b = old_t[i1][0] if i1 < len(old_t) else old_t[-1][1]
            out[j1:j2] = spread(new[j1:j2], a, max(a, b))
    return out


def _realign_words(old, old_w, new):
    if old == new:
        return list(old_w)
    keep, starts = set(), set(old_w)
    sm = difflib.SequenceMatcher(None, old, new, autojunk=False)
    changed = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            keep |= {j1 + k for k in range(i2 - i1) if i1 + k in starts}
        else:
            changed.append((j1, j2))
    guessed = set(guess_words(new))
    for j1, j2 in changed:                                  # (new words: where they would start by the guess)
        keep |= {j for j in guessed if j1 <= j <= j2 and j < len(new)}
    return sorted(j for j in keep if not new[j].isspace())


def times(c):
    """[[start, end]] (timeline us, the clip's own track's time) of each character of the clip's words."""
    text, sub = content(c), c.get(KEY) or {}
    o = origin(c)
    rel = sub.get("t") or []
    if sub.get("text") == text and len(rel) == len(text):
        out = [[a + o, b + o] for a, b in rel]
    elif rel and isinstance(sub.get("text"), str) and len(rel) == len(sub["text"]):
        out = [[a + o, b + o] for a, b in realign(sub["text"], rel, text)]
    else:
        out = spread(text, c["start_us"], edit.end(c))
    lo, hi = c["start_us"], edit.end(c)
    return [[min(max(a, lo), hi), min(max(b, lo), hi)] for a, b in out]


def words(c):
    """Indices where a word of the clip's words starts (whisper's, matched to the words as they are now)."""
    text, sub = content(c), c.get(KEY) or {}
    w = sub.get("w")
    if w is None or not isinstance(sub.get("text"), str):
        return guess_words(text)
    return [i for i in _realign_words(sub["text"], w, text) if i < len(text)]


def store(c, abs_times, word_starts=None):
    """Keep abs_times (one [start, end] per character of the clip's words, timeline us) and the word starts on clip c."""
    text, o = content(c), origin(c)
    if len(abs_times) != len(text):
        raise ValueError("one time per character")
    c[KEY] = {"text": text, "t": [[int(a) - o, int(b) - o] for a, b in abs_times],
              "w": sorted(set(word_starts if word_starts is not None else guess_words(text)))}


def _set_words(level, cid, new_text):
    """The clip's words become new_text; its character times and word starts follow (realign)."""
    c = edit.find(level, cid)[1]
    old, t, w = content(c), times(c), words(c)
    edit.set_text(level, cid, content=new_text)
    store(c, realign(old, t, new_text) if old else spread(new_text, c["start_us"], edit.end(c)), _realign_words(old, w, new_text))
    return c


def set_words(level, cid, new_text):
    """改一句的字 (the times follow)."""
    _text_clip(level, cid)
    return _set_words(level, cid, new_text)


def _text_clip(level, cid):
    t, c = edit.find(level, cid)
    if c.get("type") != "text":
        raise EditError(tr("不是文字片段"))
    return t, c


def _cut_time(c, i, tms):
    """Where a line is cut before character i: that character's start, kept a frame away from both ends."""
    at = tms[i][0]
    lo, hi = c["start_us"] + MIN_US, edit.end(c) - MIN_US
    if lo > hi:
        return None
    return min(max(at, lo), hi)


def _split_clip(level, c, i, at):
    """Cut clip c before character i at time at (its track's time). Returns the right-hand clip."""
    text, tms, ws = content(c), times(c), words(c)
    left_n = len(text[:i].rstrip())
    right_from = i + (len(text[i:]) - len(text[i:].lstrip()))
    shift = edit.abs_start(level, c["id"]) - c["start_us"]
    right = edit.split(level, c["id"], at + shift)
    for clip, a, b in ((c, 0, left_n), (right, right_from, len(text))):
        edit.set_text(level, clip["id"], content=text[a:b])
        lo, hi = clip["start_us"], edit.end(clip)
        store(clip, [[min(max(x, lo), hi), min(max(y, lo), hi)] for x, y in tms[a:b]], [k - a for k in ws if a <= k < b])
    return right


def split_at(level, cid, i, new_text=None):
    """一句切成兩句 before character i of its words (new_text: the words typed before the cut, put in first). Returns
    the right-hand clip."""
    _t, c = _text_clip(level, cid)
    if new_text is not None and new_text != content(c):
        _set_words(level, cid, new_text)
    text = content(c)
    if not text[:i].strip() or not text[i:].strip():
        raise EditError(tr("切開的兩邊都要有字"))
    at = _cut_time(c, i, times(c))
    if at is None:
        raise EditError(tr("這句太短，不能再切"))
    return _split_clip(level, c, i, at)


def joiner(a, b):
    """What goes between two lines put together: a space between two words of a spaced script, else nothing."""
    if not a or not b:
        return ""
    x, y = a[-1], b[0]
    return " " if x.isalnum() and y.isalnum() and not _cjk(x) and not _cjk(y) else ""


def merge(level, first_id, second_id, first_text=None):
    """兩句合併: second (later, on the same track) goes into first, which then lasts to second's end. Returns the clip."""
    t1, a = _text_clip(level, first_id)
    t2, b = _text_clip(level, second_id)
    if t1 is not t2:
        raise EditError(tr("只能合併同一條軌道上的句子"))
    if b["start_us"] < a["start_us"]:
        a, b = b, a
    if first_text is not None and first_text != content(edit.find(level, first_id)[1]):
        _set_words(level, first_id, first_text)
    ta, tb, wa, wb = times(a), times(b), words(a), words(b)
    x, y = content(a), content(b)
    sep = joiner(x, y)
    j = ta[-1][1] if ta else a["start_us"]
    new_times = ta + [[j, j]] * len(sep) + tb
    new_words = wa + [k + len(x) + len(sep) for k in wb]
    a["duration_us"] = max(edit.end(a), edit.end(b)) - a["start_us"]
    edit.delete(level, b["id"])
    edit.set_text(level, a["id"], content=x + sep + y)
    store(a, new_times, new_words)
    return a


def merge_many(level, ids):
    """Several lines of one track into the first of them."""
    clips = sorted((_text_clip(level, cid)[1] for cid in ids), key=lambda c: c["start_us"])
    if len(clips) < 2:
        raise EditError(tr("選兩句以上才能合併"))
    first = clips[0]
    for c in clips[1:]:
        first = merge(level, first["id"], c["id"])
    return first


def explode(level, cid, by="word"):
    """拆成每個詞 (by "word") / 每個字 (by "char"): a clip for each, from its first character's time to the next one's.
    Returns the clips, in order."""
    _t, c = _text_clip(level, cid)
    text = content(c)
    starts = words(c) if by == "word" else [i for i, ch in enumerate(text) if not ch.isspace()]
    starts = [i for i in starts if i > 0 and text[:i].strip() and text[i:].strip()]
    if not starts:
        raise EditError(tr("這句只有一個詞") if by == "word" else tr("這句只有一個字"))
    tms = times(c)
    cuts, last = [], c["start_us"] + MIN_US
    for i in starts:                                       # (a cut too close to the one before is left out: those stay together)
        at = tms[i][0]
        if at >= last and at <= edit.end(c) - MIN_US:
            cuts.append((i, at))
            last = at + MIN_US
    if not cuts:
        raise EditError(tr("這句太短，不能再切"))
    out, cur, done = [], c, 0
    for i, at in cuts:
        right = _split_clip(level, cur, i - done, at)
        out.append(cur)
        cur, done = right, i                                # (a cut is always at a character, never a space)
    out.append(cur)
    return out


def _tokens(clips):
    """The words of lines as tokens (start, end, words with a leading space where one was, [[start, end] per character])."""
    out = []
    for c in clips:
        text, tms = content(c), times(c)
        first = len(text) - len(text.lstrip())
        if first >= len(text):
            continue
        starts = sorted({first, *(i for i in words(c) if i > first)})
        for a, b in zip(starts, starts[1:] + [len(text)]):
            piece = text[a:b].rstrip()
            if not piece:
                continue
            spaced = a > 0 and text[a - 1].isspace() or a == first and bool(out) and bool(joiner(out[-1][2], piece))
            ct = tms[a:a + len(piece)]
            out.append((ct[0][0], ct[-1][1], (" " if spaced else "") + piece, ([[ct[0][0], ct[0][0]]] if spaced else []) + ct))
    return out


def regroup(level, ids, max_chars=None, pause_us=None):
    """重新斷句: lines ids (text clips of one track) cut again into lines of at most max_chars characters, a new line after a
    pause of pause_us, and at marks of speech (autosub.lines_of). The first line's look (style, effects, place) goes to all.
    Returns the new clips."""
    from . import autosub
    clips = sorted((_text_clip(level, cid) for cid in ids), key=lambda tc: tc[1]["start_us"])
    if not clips:
        raise EditError(tr("沒有字幕"))
    track = clips[0][0]
    if any(t is not track for t, _c in clips):
        raise EditError(tr("只能重新斷句同一條軌道上的句子"))
    clips = [c for _t, c in clips]
    lines = autosub.lines_of(_tokens(clips), max_chars or autosub.LINE_CHARS, pause_us if pause_us is not None else autosub.LINE_PAUSE_US)
    if not lines:
        raise EditError(tr("沒有字幕"))
    model = copy.deepcopy(clips[0])
    lo, hi = clips[0]["start_us"], max(edit.end(c) for c in clips)
    for c in clips:
        edit.delete(level, c["id"])
    return _place(level, track, model, lines, lo, hi)


def _place(level, track, model, lines, lo=None, hi=None):
    out = []
    lines = [list(x) for x in lines]
    for cur, nxt in zip(lines, lines[1:]):
        cur[1] = min(cur[1], nxt[0])
    for a, b, text, tms in lines:
        if lo is not None:
            a, b = max(a, lo), min(b, hi)
        if b - a < MIN_US or edit.free_range(track, int(a), int(b)) is None:
            continue
        c = copy.deepcopy(model)
        c["id"] = edit.new_clip_id(level)
        c["start_us"], c["duration_us"], c["source_start_us"] = int(a), int(b - a), 0
        c.pop(KEY, None)
        c["text"]["content"] = text
        if not c.get("named"):
            c["name"] = text[:20]
        track["clips"].append(c)
        store(c, [[min(max(x, a), b), min(max(y, a), b)] for x, y in tms])
        out.append(c)
    edit._sort(track)
    return out


def replace_all(level, ids, find, repl, regex=False, case=True):
    """找與取代 in the words of lines ids. Returns how many lines changed."""
    if not find:
        return 0
    flags = 0 if case else re.IGNORECASE
    pat = re.compile(find if regex else re.escape(find), flags)
    n = 0
    for cid in ids:
        c = _text_clip(level, cid)[1]
        try:
            new = pat.sub(repl if regex else repl.replace("\\", "\\\\"), content(c))
        except re.error as exc:
            raise EditError(str(exc)) from None
        if new != content(c):
            _set_words(level, cid, new)
            n += 1
    if not n:
        raise EditError(tr("找不到「{find}」").format(find=find))
    return n


def set_char_times(level, cid, abs_times):
    """逐字時間微調: the clip's characters get abs_times (timeline us, kept in order and inside the clip)."""
    c = _text_clip(level, cid)[1]
    if len(abs_times) != len(content(c)):
        raise EditError("one time per character")
    lo, hi = c["start_us"], edit.end(c)
    out, last = [], lo
    for a, b in abs_times:
        a = min(max(int(a), last), hi)
        b = min(max(int(b), a), hi)
        out.append([a, b])
        last = a
    store(c, out, words(c))
    return c


def lines(track):
    """The text clips of a track (its own, not inside groups), in time order."""
    return sorted((c for c in track["clips"] if c.get("type") == "text"), key=lambda c: c["start_us"])


def items(track):
    """(start, end, words) of the track's lines, for to_srt / to_vtt."""
    return [(c["start_us"], edit.end(c), content(c)) for c in lines(track) if content(c).strip()]
