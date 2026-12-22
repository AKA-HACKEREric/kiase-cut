"""Text rendering that reproduces Jianying's layout.

Calibrated frame by frame against a Jianying export:
  * em (px) = font size * PX_PER_FONT_UNIT on a 1080-high canvas, times the clip scale
  * letter spacing adds letter_spacing * em between characters (not after the last)
  * line pitch is exactly em * (1 + line_spacing) for fonts with ascent + descent = 1 em
  * the box grows to fit glyphs above the ascent (first line) / below the descent (last)
  * lines are centred (or, by spec["align"], left / right aligned or justified: every line
    but the last spread to the widest one, as CSS does); the box centre is the clip
    position; italic shears every line about its own middle, so the lines stay aligned as
    they were (spec["italic_each"] off: the whole text about its centre, as one)
  * a 文字框 (box_w / box_h, in px of a 1080-high canvas at scale 1; 0 or none: as wide /
    as high as the text, the default) is like Lunacy's fixed-size text: lines wrap at its
    width (a Latin word goes down whole, CJK breaks anywhere) and the text sits at its top,
    middle or bottom (spec["valign"]); text that does not fit runs over it. Its centre is
    the clip position
  * text on a path (路徑文字): spec["path_pts"] [[x, y], ...] (px of a 1080-high canvas at scale 1, the polyline's bounding box centred
    on 0) sets every glyph on it, turned to the line, from spec["path_offset"] (0 - 1 of the line's length, where the text starts;
    its alignment says which end of it: the left, middle or right) - lines below the first sit under it, off the line's left. The
    image is as big as the polyline plus room for the text round it; 文字框, justify, slant and the background do not apply.
    How it is set there (PATH, every one optional): path_style - the glyphs turned to the line ("rotate"), "upright", "bend" (their
    shapes bent along it), "skew" (the baseline slopes with it, upright strokes stay upright) or "radial" (their feet to the path's
    middle); path_angle, degrees added to each glyph (not to bent ones); path_fit - "none", "fit" (spaced out or drawn together to
    fill the line) or "repeat" (the words over and over along it), both between path_margin_a and path_margin_b (0 - 1 of the
    length, left free at the start and the end); path_overflow - what is past an end: goes on straight ("extend"), comes round
    again ("wrap") or is not drawn ("hide"); path_side - the line the path is under the words: "base" (their baseline), "middle"
    or "below" (they hang under it); path_shift, px away from there (up, off the line's left); path_reverse, the line run backwards
  * a shadow (shadow_on: the drawn text and its outline in shadow_color, moved shadow_x /
    shadow_y and blurred by shadow_blur) and a background (bg_on: a rectangle in bg_color
    round the text's frame, bg_pad_l / _r / _t / _b (left, right, top, bottom) further out -
    less than 0: inside it - with corners of bg_radius; a file with only bg_pad has it on every side); lengths in px of a 1080-high canvas at scale 1, colours [r, g, b, a] (DECOR)
"""
import json
import math
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import curves, dashes, fonts, textanim

PX_PER_FONT_UNIT = 11.13
DECOR = {"shadow_on": False, "shadow_color": [0.0, 0.0, 0.0, 0.6], "shadow_x": 4.0, "shadow_y": 4.0,
         "shadow_blur": 6.0, "bg_on": False, "bg_color": [0.0, 0.0, 0.0, 0.6], "bg_pad": 12.0, "bg_radius": 0.0,
         "bg_pad_l": 12.0, "bg_pad_r": 12.0, "bg_pad_t": 12.0, "bg_pad_b": 12.0,
         "stroke_dash": "solid", "stroke_dash_len": 12.0, "stroke_dash_gap": 8.0, "stroke_dash_offset": 0.0,     # (虛線邊框, dashes.py)
         "stroke_cap": "round", "stroke_join": "round", "stroke_feather": 0.0,       # (外框轉角, 外框柔邊)
         "borders": [],                                                              # (更多外框: BORDER_DEFAULTS, below the first one in the list)
         "baseline": 0.0, "scale_h": 1.0, "scale_v": 1.0, "small_caps": False, "script": "none",      # 字元排版
         "indent": 0.0, "space_before": 0.0, "space_after": 0.0,                                      # 段落
         "bold": False,                                                                              # 粗體 (_BoldFont)
         "underline": False, "strike": False, "stroke_below": False, "autofit": False,                # 線條與裝飾, 自動縮字
         "text_case": "none", "word_spacing": 0.0, "reveal": 1.0, "max_chars": 0.0, "max_lines": 0.0, "ellipsis": True,   # (文字專屬: 大小寫, 詞距, 逐字顯示, 截斷)
         "ot_features": [], "kerning": False,     # OpenType 特性 (one letter at a time: OT_FEATURES), 字距調整 (the font's own, pair by pair)
         # 漸變: the fill / outline painted with a gradient across the text's frame, as a built-in shape's (assets.gradient_geo)
         "fill_type": "solid", "fill_gtype": "linear", "fill_stops": [], "fill_ggeo": [], "fill_angle": 0.0, "fill_color2": [0.0, 0.0, 0.0, 1.0],
         "stroke_type": "solid", "stroke_gtype": "linear", "stroke_stops": [], "stroke_ggeo": [], "stroke_angle": 0.0,
         "stroke_color2": [0.0, 0.0, 0.0, 1.0]}
DECOR.update(textanim.DEFAULTS)                  # (文字動畫器: an1_start ... an3_blur, textanim.py)
CASES = ("none", "upper", "lower", "title")
JOINS = ("round", "miter", "bevel")         # 外框轉角: a round brush, a square one (sharp corners), a cut one (an octagon)
MAX_BORDERS = 8                             # (更多外框: the ones after the first, which is the flat stroke_* fields)
# one of 更多外框 (the "borders" field), what each field is when not given: lengths in px of a 1080-high canvas at scale 1
BORDER_DEFAULTS = {"on": True, "color": [0.0, 0.0, 0.0, 1.0], "width": 2.0, "align": "outside", "join": "round", "feather": 0.0,
                   "dash": "solid", "dash_len": 12.0, "dash_gap": 8.0, "dash_offset": 0.0, "cap": "round", "below": False}


def clean_borders(value):
    """A list of 更多外框 as stored: at most MAX_BORDERS dicts with the known fields, each of a sane kind (what a file,
    a script or an undo gives is not trusted)."""
    out = []
    for b in (value if isinstance(value, (list, tuple)) else [])[:MAX_BORDERS]:
        if not isinstance(b, dict):
            continue
        q = {}
        for k, d in BORDER_DEFAULTS.items():
            v = b.get(k, d)
            if isinstance(d, bool):
                v = bool(v)
            elif isinstance(d, str):
                ok = {"align": ("inside", "center", "outside"), "join": JOINS, "dash": ("solid", "dash", "dot", "dashdot"),
                      "cap": ("round", "butt")}[k]
                v = v if v in ok else d
            elif isinstance(d, list):
                v = [min(1.0, max(0.0, float(x))) if isinstance(x, (int, float)) and math.isfinite(x) else 0.0
                     for x in (v if isinstance(v, (list, tuple)) else d)][:4]
                v += [0.0] * (3 - len(v))
                v += [1.0] * (4 - len(v))
            else:
                v = float(v) if isinstance(v, (int, float)) and math.isfinite(v) else d
                v = min(max(v, 0.0 if k != "dash_offset" else -500.0), 100.0 if k in ("width", "feather") else 500.0)
            q[k] = v
        out.append(q)
    return out
# OpenType features that work on one letter at a time - what a text laid out letter by letter can take (連字 cannot: it joins
# several); the font draws the letter it has for them, and one without them draws its own
OT_FEATURES = ("tnum", "pnum", "onum", "lnum", "smcp", "c2sc", "zero", "case", "salt", "sups", "subs", "ordn", "swsh",
               *(f"ss{i:02d}" for i in range(1, 21)))
_PAIR_OFF = ["-liga", "-clig", "-calt", "-dlig", "-rlig"]          # (a pair's 字距調整 measured without its ligature)
SCRIPTS = ("none", "super", "sub")        # (上標 / 下標: smaller, raised or lowered)
PADS = ("l", "r", "t", "b")                      # the background's padding, side by side (bg_pad: every side, older files)
FALLBACK_FONTS = [
    r"C:\Windows\Fonts\GenSekiGothic2-M.ttc", r"C:\Windows\Fonts\msjh.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/system/fonts/NotoSansCJK-Regular.ttc",       # Android
]
_fonts = {}
MAX_FONTS = 24      # a CJK face is ~10 MB in memory: a size that is animated asks for a new one every frame


def can_shape():
    """Whether OpenType features can be used here (Pillow with libraqm: HarfBuzz lays out what is drawn)."""
    if not _CAN:
        try:
            from PIL import features as pil
            _CAN.append(bool(pil.check("raqm")))
        except Exception:
            _CAN.append(False)
    return _CAN[0]


_CAN = []


class _OTFont(ImageFont.FreeTypeFont):
    """A font that draws and measures with OpenType features (kc_features) whenever it is not asked for others."""
    kc_features = None

    def getlength(self, text, mode="", direction=None, features=None, language=None):
        return super().getlength(text, mode, direction, features or self.kc_features, language)

    def getbbox(self, text, mode="", direction=None, features=None, language=None, *a, **k):
        return super().getbbox(text, mode, direction, features or self.kc_features, language, *a, **k)

    def getmask2(self, text, mode="", *a, **k):
        if not a or len(a) < 2:
            k["features"] = k.get("features") or self.kc_features
        return super().getmask2(text, mode, *a, **k)


BOLD_EM = 0.017         # 粗體: how far (of the font size) each side of a stroke is moved out - a regular face's strokes are about 0.07 em
#                         thick, a bold one's about 0.11


class _BoldFont(_OTFont):
    """A font that draws every letter thicker (粗體 for a font with no bold face to ask for, or when it is not known which is the
    bold one of this: a letter's outline moved out by kc_bold px, as browsers do for a font without a bold face). The letters'
    widths stay what the font says, so the line breaks and lengths do not change."""
    kc_bold = 0.0

    def getmask2(self, text, mode="", *a, **k):
        a = list(a)
        if len(a) >= 4:                                  # (PIL's ImageDraw asks by place: direction, features, language, stroke_width)
            if not a[3]:
                a[3] = self.kc_bold
        elif not k.get("stroke_width"):
            k["stroke_width"] = self.kc_bold
        k.setdefault("stroke_filled", True)              # (the letter and its moved-out edge, not only the ring)
        return super().getmask2(text, mode, *a, **k)


def features_of(spec):
    """The OpenType features of a text spec this computer can use: a tuple of tags (() for none)."""
    got = spec.get("ot_features") or ()
    if not got or not can_shape():
        return ()
    return tuple(t for t in dict.fromkeys(got) if t in OT_FEATURES)


def font(path, size, feats=(), bold=False):
    """The font of path at size (feats: OpenType features it draws with, features_of; bold: _BoldFont)."""
    if not isinstance(path, (str, bytes, os.PathLike)):
        path = None                             # (PIL's built-in font has no file: its .path is a BytesIO)
    size = max(size, 0.5)                       # (字號 0: FreeType wants more than nothing - 2.14 (Pillow 13) at least half a pixel, less is "invalid ppem value"; a dot at most is seen)
    # (asked for once a character: no look at the disk unless the font is not open yet - hundreds of words took a fifth of a
    # second a layout for it)
    key = (path, round(size * 100), fonts.map_key(), feats, bool(bold))
    got = _fonts.pop(key, None)
    if got is None:
        path = fonts.resolve(path)              # a font this system lacks: its stand-in (font map)
        while len(_fonts) >= MAX_FONTS:
            del _fonts[next(iter(_fonts))]
        for p in [path] + FALLBACK_FONTS:
            if p and fonts.exists(p):
                got = _open(p, size, feats, bold)
                break
        else:
            got = ImageFont.load_default(size)
    _fonts[key] = got                           # (most recently used last)
    return got


def _open(name, size, feats=(), bold=False):
    """The font a font's name ("path" or "path|N", fonts.py) stands for; its .kc_name says which
    face it is (face_name). A collection without that face any more gives its first. feats: an _OTFont drawing with them."""
    file, face = fonts.split(name)
    if bold:
        make = lambda i: _BoldFont(file, size, index=i)
    else:
        make = (lambda i: _OTFont(file, size, index=i)) if feats else (lambda i: ImageFont.truetype(file, size, index=i))
    try:
        f = make(face)
    except OSError:
        if not face:
            raise
        face, f = 0, make(0)
    f.kc_name = fonts.join(file, face)
    if feats:
        f.kc_features = list(feats)
    if bold:
        f.kc_bold = size * BOLD_EM
    return f


def face_name(f):
    """The name (file and face) of a font made by font(): what to ask for it again with. Its
    .path alone does not say the face."""
    return getattr(f, "kc_name", f.path)


def forget():
    """Drop the opened fonts (the installed ones changed)."""
    _fonts.clear()
    _pairs.clear()
    _has.clear()
    _fallbacks.clear()


_has = {}
_fallbacks = {}                                 # FALLBACK_FONTS: whether this computer has it


def has_glyph(f, ch):
    """Whether font f draws ch (a font without it draws its "missing" box, the same one it
    draws for a code point no font has)."""
    if ch.isspace() or ord(ch) < 128:
        return True
    key = (face_name(f), ch)
    if key not in _has:
        try:
            _has[key] = bytes(f.getmask(ch)) != bytes(f.getmask("\uffff"))
        except (OSError, ValueError):
            _has[key] = True
    return _has[key]


def with_fallback(f, ch, em):
    """f, or a font that has ch (a Latin-only font picked for Chinese text, say)."""
    if has_glyph(f, ch):
        return f
    for p in FALLBACK_FONTS:
        here = _fallbacks.get(p)
        if here is None:
            here = _fallbacks[p] = os.path.exists(p)
        if here and p != face_name(f):
            g = font(p, em, tuple(getattr(f, "kc_features", None) or ()), bool(f.kc_bold) if isinstance(f, _BoldFont) else False)
            if has_glyph(g, ch):
                return g
    return f


# the text fields that can have keyframes, besides the words
ANIM_FIELDS = ("size", "color", "fill", "stroke_on", "stroke_color", "stroke", "stroke_align",
               "letter_spacing", "line_spacing", "italic_deg", "italic_each", "font_path", "align", "valign",
               "box_w", "box_h", "path_offset", "path_style", "path_angle", "path_fit", "path_overflow", "path_side", "path_shift",
               "path_reverse", "path_margin_a", "path_margin_b")
# how text sits on a path (the module's docstring), and what each is when not given
PATH = {"path_style": "rotate", "path_angle": 0.0, "path_fit": "none", "path_overflow": "extend", "path_side": "base",
        "path_shift": 0.0, "path_reverse": False, "path_margin_a": 0.0, "path_margin_b": 0.0}
PATH_CHOICES = {"path_style": ("rotate", "upright", "bend", "skew", "radial"), "path_fit": ("none", "fit", "repeat"),
                "path_overflow": ("extend", "wrap", "hide"), "path_side": ("base", "middle", "below")}
MAX_COPIES = 400                    # (重複填滿 of a very short word on a very long line)
PAST_ENDS = 4000                    # (px the picture grows at most for words past the ends of their line)


def _style_at(spec, i):
    for st in spec.get("styles") or []:
        a, b = st.get("range", [0, len(spec["content"])])
        if a <= i < b:
            return st
    return {}


def boxed(tx):
    """Whether text spec tx has a fixed frame (文字框): a width it wraps in or a height it
    sits in (box_w / box_h above 0, either can have keyframes)."""
    return not tx.get("path_pts") and any(curves.max_abs(tx.get(k) or 0.0) > 0 for k in ("box_w", "box_h"))


def _wordish(ch):
    """A letter or digit of a word that wraps whole (not CJK, which breaks anywhere)."""
    return ch.isalnum() and ord(ch) < 0x2E80


def shown_text(spec):
    """The words as shown: 大小寫, 逐字顯示 (reveal) and 最多字數 (max_chars, cut with … unless ellipsis is off). Words
    being typed (spec["editing"]) are shown as they are, so the caret keeps its places."""
    text = spec["content"]
    if spec.get("editing"):
        return text
    case = spec.get("text_case", "none")
    if case in ("upper", "lower", "title"):
        f = {"upper": str.upper, "lower": str.lower, "title": str.title}[case]
        text = "".join(c2 if len(c2 := f(c)) == 1 else c for c in text) if case != "title" else f(text)
    rev = min(max(float(spec.get("reveal", 1.0) or 0.0), 0.0), 1.0)
    if rev < 1.0:
        text = text[:int(math.ceil(len(text) * rev - 1e-9))]
    cap = int(spec.get("max_chars") or 0)
    if 0 < cap < len(text.replace("\n", "")):
        cut, n = [], 0
        for ch in text:
            if ch != "\n":
                if n == cap:
                    break
                n += 1
            cut.append(ch)
        text = "".join(cut).rstrip()
        if spec.get("ellipsis", True):
            text += "\u2026"
    return text


def _layout(spec, scale, canvas_h):
    """_layout_at, with 自動縮字 (autofit): the size made smaller until the text fits its (fixed) 文字框."""
    lay = _layout_at(spec, scale, canvas_h)
    if not spec.get("autofit") or spec.get("editing") or not (spec.get("box_w") and spec.get("box_h")):
        return lay
    px = canvas_h / 1080 * scale
    fix_w, fix_h = spec["box_w"] * px, spec["box_h"] * px

    def fits(l):
        return l["content_w"] <= fix_w + 0.5 and l["content_h"] <= fix_h + 0.5

    if fits(lay):
        return lay
    lo, hi, best = 0.05, 1.0, None
    for _ in range(9):
        mid = (lo + hi) / 2
        got = _layout_at(_shrunk(spec, mid), scale, canvas_h)
        if fits(got):
            lo, best = mid, got
        else:
            hi = mid
    return best or _layout_at(_shrunk(spec, lo), scale, canvas_h)


def _shrunk(spec, k):
    out = dict(spec, size=spec.get("size", 5.0) * k)
    if spec.get("styles"):
        out["styles"] = [dict(st, **({"size": st["size"] * k} if "size" in st else {})) for st in spec["styles"]]
    return out


def _layout_at(spec, scale, canvas_h):
    text = shown_text(spec)
    editing = bool(spec.get("editing"))
    sx_h = max(float(spec.get("scale_h", 1.0) or 0.0), 0.01)
    sx_v = float(spec.get("scale_v", 1.0) or 0.0)
    script = spec.get("script", "none") if not editing else "none"
    small = bool(spec.get("small_caps")) and not editing
    ws = spec.get("word_spacing", 0.0) or 0.0
    unit = PX_PER_FONT_UNIT * canvas_h / 1080 * scale
    base_em = spec.get("size", 5.0) * unit
    ls = spec.get("letter_spacing", 0.0)
    lsp = spec.get("line_spacing", 0.0)
    path = spec.get("font_path")
    px = canvas_h / 1080 * scale
    fix_w = max(0.0, spec.get("box_w") or 0.0) * px
    fix_h = max(0.0, spec.get("box_h") or 0.0) * px
    limit = fix_w + 0.01 * base_em                # (a width measured from the text fits it again)
    indent = float(spec.get("indent") or 0.0) * px
    before, after = max(0.0, float(spec.get("space_before") or 0.0)) * px, max(0.0, float(spec.get("space_after") or 0.0)) * px
    para = [True]                                  # (does line n begin a paragraph - a "\n" - or wrap from the one before)

    def rebase(glyphs):
        x0 = glyphs[0][0] if glyphs else 0.0
        return [(g[0] - x0,) + g[1:] for g in glyphs]

    def width(glyphs):
        return glyphs[-1][0] + glyphs[-1][4] if glyphs else 0.0

    feats = features_of(spec) if not editing else ()
    kern = bool(spec.get("kerning")) and can_shape() and not editing
    lines, cur = [], []
    for i, ch in enumerate(text):
        if ch == "\n":
            lines.append(cur)
            cur = []
            para.append(True)
            continue
        st = _style_at(spec, i)
        em = st.get("size", spec.get("size", 5.0)) * unit
        if script != "none":
            em *= 0.58
        if small and ch.islower() and len(ch.upper()) == 1:
            ch, em = ch.upper(), em * 0.8
        f = with_fallback(font(st.get("font_path") or path, em, feats, bool(st.get("bold", spec.get("bold")))), ch, em)
        col = st.get("color") or spec.get("color") or [1, 1, 1]
        rgba = _rgba(col)                        # (the fill's own A: a colour with three numbers is not see-through)
        # unhinted advance: small sizes round each glyph and drift across a long line
        adv = font(face_name(f), 1000, feats).getlength(ch) / 1000 * em * sx_h
        x = width(cur) + (ls + (ws if cur[-1][1] == " " else 0.0)) * base_em if cur else 0.0
        if kern and cur and face_name(cur[-1][2]) == face_name(f) and cur[-1][2].size == f.size:     # 字距調整
            x += _pair(face_name(f), cur[-1][1], ch, feats) / 1000 * em * sx_h
        if fix_w and cur and x + adv > limit - (indent if para[len(lines)] else 0.0):      # 文字框: wrap
            para.append(False)
            if ch.isspace():
                lines.append(cur)
                cur = []
                continue
            sp = next((j for j in range(len(cur) - 1, -1, -1) if cur[j][1].isspace()), None)
            if _wordish(ch) and sp is not None and sp > 0 and all(_wordish(g[1]) for g in cur[sp + 1:]):
                lines.append(cur[:sp])             # a word goes down whole
                cur = rebase(cur[sp + 1:])
            else:
                lines.append(cur)
                cur = []
            x = width(cur) + ls * base_em if cur else 0.0
        cur.append((x, ch, f, rgba, adv))
    lines.append(cur)
    cap = int(spec.get("max_lines") or 0)
    if 0 < cap < len(lines) and not spec.get("editing"):             # 最多行數: the rest is cut, the last line ends in …
        lines, para = lines[:cap], para[:cap]
        last = lines[-1]
        while last and last[-1][1].isspace():
            last.pop()
        if spec.get("ellipsis", True) and last:
            g0 = last[-1]
            ell = with_fallback(g0[2], "\u2026", g0[2].size)
            eadv = font(face_name(ell), 1000).getlength("\u2026") / 1000 * ell.size
            while len(last) > 1 and fix_w and width(last) + ls * base_em + eadv > limit:
                last.pop()
            last.append((width(last) + ls * base_em, "\u2026", ell, g0[3], eadv))
    gstate = None if spec.get("editing") else textanim.states(spec, [(g, 0.0) for g in lines])
    if gstate:                                  # 文字動畫器: 字距 moves the letters after it, the rest is drawn by render
        for g, row in zip(lines, gstate):
            acc = 0.0
            for i, st in enumerate(row):
                if acc:
                    g[i] = (g[i][0] + acc,) + g[i][1:]
                acc += st["track"] * base_em
    if indent:                                  # 首行縮排
        lines = [[(g[0] + indent,) + g[1:] for g in line] if para[li] else line for li, line in enumerate(lines)]
    lines = [(g, width(g)) for g in lines]

    # PIL rounds metrics up to whole pixels; use exact ratios
    asc, desc = (m / 1000 * base_em for m in font(path, 1000).getmetrics())
    line_h = asc + desc
    step = line_h + lsp * base_em
    content_w = max(0.0, max(w for _, w in lines))              # (a 字距 or 首行縮排 far under 0 would make it less)

    def ink(glyphs, top):
        vals = [(-g[2].getbbox(g[1], anchor="ls")[1]) if top else g[2].getbbox(g[1], anchor="ls")[3]
                for g in glyphs if g[1].strip()]
        return max(vals, default=0)

    ext_top = max(0.0, ink(lines[0][0], True) - asc)
    ext_bot = max(0.0, ink(lines[-1][0], False) - desc)
    lead, gap = [], 0.0                          # (段前 / 段後: how far down line n starts, from the first)
    for li in range(len(lines)):
        gap += (after if li and para[li] and para[li - 1] is not None else 0.0) + (before if li and para[li] else 0.0)
        lead.append(li * step + gap)
    content_h = ext_top + line_h + lead[-1] + ext_bot
    fw, fh = fix_w or content_w, fix_h or content_h
    # where the text's top is, from the frame's centre (垂直對齊)
    ct = {"middle": -content_h / 2, "bottom": fh / 2 - content_h}.get(spec.get("valign"), -fh / 2)
    if (sx_h != 1.0 or sx_v != 1.0 or script != "none" or spec.get("baseline")) and not editing:
        shift = float(spec.get("baseline") or 0.0) + {"super": 0.38, "sub": -0.12}.get(script, 0.0) * base_em / px     # (shift: up is positive, dy: down)
        gstate = gstate or [[textanim.neutral() for _ in g] for g, _w in lines]
        for row in gstate:
            for st in row:
                st["sx"], st["sy"], st["dy"] = st["sx"] * sx_h, st["sy"] * sx_v, st["dy"] - shift
    return dict(lines=lines, gstate=gstate, content_w=content_w, content_h=content_h, lead=lead, base_em=base_em, px=px, asc=asc, desc=desc, step=step, ext_top=ext_top, fw=fw, fh=fh, ct=ct,
                half_w=max(fw / 2, content_w - fw / 2), half_h=max(fh / 2, -ct, ct + content_h))


_pairs = {}


def _pair(name, a, b, feats):
    """The font's own 字距調整 between letters a and b, in its units at size 1000 (0 for none)."""
    key = (name, a, b, feats)
    got = _pairs.get(key)
    if got is None:
        if len(_pairs) > 20000:
            _pairs.clear()
        f = font(name, 1000)
        on = list(feats) + _PAIR_OFF
        try:
            got = f.getlength(a + b, features=on) - f.getlength(a, features=on) - f.getlength(b, features=on)
        except (OSError, ValueError, KeyError):
            got = 0.0
        _pairs[key] = got = 0.0 if abs(got) < 1e-6 else got
    return got


def _line_x(align, lines, li, fw):
    """(left of line li from the frame's centre, px added between every two of its characters)."""
    glyphs, lw = lines[li]
    left = -fw / 2
    ox = {"left": left, "justify": left, "right": left + fw - lw}.get(align, -lw / 2)
    spread = 0.0
    if align == "justify" and li < len(lines) - 1 and len(glyphs) > 1:
        spread = (fw - lw) / (len(glyphs) - 1)          # between every two characters
    return ox, spread


def slant_of(spec):
    return math.tan(math.radians(spec.get("italic_deg", 0.0) or 0.0))


def line_slant(spec, lay, li):
    """px line li is moved sideways before the whole picture is slanted about its centre: what makes that a slant about the
    line's own middle (italic_each, 逐行斜; on unless turned off)."""
    if not spec.get("italic_each", True):
        return 0.0
    middle = lay["ct"] + lay["ext_top"] + lay["lead"][li] + (lay["asc"] + lay["desc"]) / 2
    return slant_of(spec) * middle


# -- words being typed: the caret and the selection are part of the picture (spec["editing"]), so every effect is on them too --------

SELECTION = (77, 163, 255, 150)
_carets = {}


def _line_spans(text, lines):
    """[(first index in text of each laid-out line, [index of each of its characters])]: a line ends at a "\\n" or where it
    wraps, and a space it wraps at is on neither line."""
    out, pos = [], 0
    for li, (glyphs, _w) in enumerate(lines):
        start, at = pos, []
        for g in glyphs:
            while pos < len(text) - 1 and text[pos] != g[1]:
                pos += 1
            at.append(pos)
            pos += 1
        out.append((at[0] if at else start, at))
        if li + 1 < len(lines) and pos < len(text):
            following = lines[li + 1][0]
            if text[pos] == "\n" or text[pos].isspace() and (not following or following[0][1] != text[pos]):
                pos += 1
    return out


def _stops(spec, lay, geo):
    """The places a caret can be, line by line: [(index in the words, its top, its bottom)], px from the picture's centre,
    before the slant."""
    lines, asc, desc = lay["lines"], lay["asc"], lay["desc"]
    align = spec.get("align") or "center"
    out = []
    for li, ((start, at), (glyphs, lw)) in enumerate(zip(_line_spans(spec["content"], lines), lines)):
        n = len(glyphs)
        index = at + [at[-1] + 1 if at else start]
        if geo:
            run = _path_run(spec, lay, geo, li)
            down = _path_down(spec, lay, li)
            stops = []
            for i, s in zip(index, run["stops"]):
                (x, y), m = _path_frame(spec, geo, run["fold"](s), down)
                stops.append((i, (x - m[1] * asc, y - m[3] * asc), (x + m[1] * desc, y + m[3] * desc)))
        else:
            ox, spread = _line_x(align, lines, li, lay["fw"])
            ox += line_slant(spec, lay, li)
            top = lay["ct"] + lay["ext_top"] + lay["lead"][li]
            xs = [ox + g[0] + j * spread for j, g in enumerate(glyphs)] + [ox + lw + max(n - 1, 0) * spread]
            stops = [(i, (x, top), (x, top + asc + desc)) for i, x in zip(index, xs)]
        out.append(stops)
    return out


def carets(spec, canvas_h=1080):
    """_stops at scale 1 as they show (slanted): for the mouse and the keys on words typed on the picture."""
    key = json.dumps([{k: v for k, v in spec.items() if k != "editing"}, canvas_h, fonts.map_key()], sort_keys=True, default=str)
    got = _carets.get(key)                      # (asked for at every move of the mouse over them)
    if got is None:
        lay = _layout(spec, 1.0, canvas_h)
        m = _margins(spec, 1.0, canvas_h, lay)
        k = m["shear"]
        got = [[(i, (a[0] - k * a[1], a[1]), (b[0] - k * b[1], b[1])) for i, a, b in line] for line in _stops(spec, lay, m["geo"])]
        if len(_carets) >= 16:
            del _carets[next(iter(_carets))]
        _carets[key] = got
    return got


def _draw_editing(spec, lay, geo, im, W, H):
    """im with the selection behind the words, a line under those the input method is still composing, and the caret."""
    ed = spec["editing"]
    text, em = spec["content"], lay["base_em"]
    lines = _stops(spec, lay, geo)
    at = lambda p: (W / 2 + p[0], H / 2 + p[1])
    lo, hi = sorted((ed.get("caret", 0), ed.get("anchor", ed.get("caret", 0))))
    if hi > lo:
        under = Image.new("RGBA", im.size, (0, 0, 0, 0))
        dr = ImageDraw.Draw(under)
        for line in lines:
            for (i, a, b), (j, c, d) in zip(line, line[1:]):
                if i >= lo and j <= hi:
                    dr.polygon([at(a), at(c), at(d), at(b)], fill=SELECTION)
            i, a, b = line[-1]
            if lo <= i < hi and i < len(text) and text[i] == "\n":           # (the line break is selected too)
                more = em * 0.3
                dr.polygon([at(a), at((a[0] + more, a[1])), at((b[0] + more, b[1])), at(b)], fill=SELECTION)
        under.alpha_composite(im)
        im = under
    color = spec.get("color") if spec.get("fill", True) else spec.get("stroke_color")
    color = tuple(int(round(v * 255)) for v in (color or [1, 1, 1])[:3]) + (255,)
    over = Image.new("RGBA", im.size, (0, 0, 0, 0))
    dr = ImageDraw.Draw(over)
    thick = max(1, int(round(em * 0.05)))
    first, last = ed.get("compose") or (0, 0)
    for line in lines:
        for (i, a, b), (j, c, d) in zip(line, line[1:]):
            if first <= i < last:
                low = lambda p, q: at((p[0] + (q[0] - p[0]) * 0.97, p[1] + (q[1] - p[1]) * 0.97))
                dr.line([low(a, b), low(c, d)], fill=color, width=thick)
    if ed.get("on", True):
        found = next((s for line in reversed(lines) for s in line if s[0] == ed.get("caret", 0)), None)
        if found:
            dr.line([at(found[1]), at(found[2])], fill=color, width=max(2, int(round(em * 0.06))))
    im.alpha_composite(over)
    return im


def frame_size(spec, canvas_h=1080, scale=1.0):
    """(w, h) of the text's frame in px: its 文字框 where fixed, else what the text takes up
    (without render's margin for overhangs and slant)."""
    lay = _layout(spec, scale, canvas_h)
    return lay["fw"], lay["fh"]


class PathGeo:
    """A polyline (points px) with its cumulative lengths: where a distance along it is, and which way it runs there (the line
    goes on straight past its ends)."""

    def __init__(self, pts):
        self.pts = [(float(x), float(y)) for x, y in pts]
        self.cum = [0.0]
        for a, b in zip(self.pts, self.pts[1:]):
            self.cum.append(self.cum[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
        self.length = self.cum[-1]
        self.closed = len(self.pts) > 2 and math.hypot(self.pts[0][0] - self.pts[-1][0], self.pts[0][1] - self.pts[-1][1]) < 0.5
        xs, ys = [p[0] for p in self.pts], [p[1] for p in self.pts]
        self.w, self.h = (max(xs) - min(xs), max(ys) - min(ys)) if self.pts else (0.0, 0.0)

    def at(self, s):
        """((x, y), degrees clockwise on a y-down canvas) at distance s."""
        pts, cum = self.pts, self.cum
        if len(pts) < 2 or self.length <= 0:
            return (pts[0] if pts else (0.0, 0.0)), 0.0
        i = 0
        if s >= self.length:
            i = len(pts) - 2
        elif s > 0:
            lo, hi = 0, len(pts) - 1
            while hi - lo > 1:
                mid = (lo + hi) // 2
                if cum[mid] <= s:
                    lo = mid
                else:
                    hi = mid
            i = lo
        a, b = pts[i], pts[i + 1]
        seg = cum[i + 1] - cum[i]
        while seg <= 1e-9 and i > 0:                      # (a point on top of the one before it has no direction)
            i -= 1
            a, b, seg = pts[i], pts[i + 1], cum[i + 1] - cum[i]
        u = (s - cum[i]) / seg if seg > 1e-9 else 0.0
        return (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u), math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))


def _on(spec, key):
    """The value of one of PATH's settings."""
    v = spec.get(key)
    return PATH[key] if v is None else v


def _path_run(spec, lay, geo, li):
    """Where line li's characters go along the path, in px from its start: spots [(glyph index, the left of one drawing of it)]
    (more than one a glyph with 重複填滿), stops (where the caret can be: before each glyph and after the last), fold(s) (a distance
    brought onto the line, round it again where it wraps), range ((lo, hi) outside which nothing is drawn, or None) and wraps."""
    glyphs, lw = lay["lines"][li]
    n = len(glyphs)
    L = geo.length
    align = spec.get("align") or "center"
    off = float(spec.get("path_offset") or 0.0) * L
    fit, over = _on(spec, "path_fit"), _on(spec, "path_overflow")
    ma, mb = (min(1.0, max(0.0, float(_on(spec, k) or 0.0))) for k in ("path_margin_a", "path_margin_b"))
    lo = ma * L if fit != "none" else 0.0
    hi = max(lo, L - mb * L) if fit != "none" else L
    room = hi - lo
    xs = [g[0] for g in glyphs]
    wraps, keep, copies = over == "wrap", (0.0, L) if over == "hide" else None, [0.0]
    if fit == "fit":
        gaps = n if geo.closed and not (ma or mb) else n - 1            # (round a closed line the last stands off the first too)
        extra = (room - lw) / gaps if gaps > 0 else 0.0
        s0 = lo + off + (0.0 if gaps > 0 else (room - lw) / 2)
        xs = [x + i * extra for i, x in enumerate(xs)]
        lw += extra * max(n - 1, 0)
    elif fit == "repeat":
        gap = 0.0 if not glyphs or glyphs[-1][1].isspace() else lay["base_em"] * (0.3 + max(spec.get("letter_spacing", 0.0), 0.0))
        unit = max(lw + gap, lay["base_em"] * 0.2, 1.0)
        s0 = {"right": hi - lw, "center": lo + (room - lw) / 2}.get(align, lo) + off
        if geo.closed and not (ma or mb):                                # (a whole number of them round, the spare room
            count = min(MAX_COPIES, max(1, int(L / unit + 0.5)))         #  shared among the characters: no seam)
            extra = (L / count - unit) / max(n, 1)
            xs = [x + i * extra for i, x in enumerate(xs)]
            lw += extra * max(n - 1, 0)
            unit = L / count
            wraps, keep = True, None
            copies = [k * unit for k in range(count)]
        else:
            wraps, keep = False, (lo, hi)
            first = math.floor((lo - s0 - lw) / unit)
            last = min(math.ceil((hi - s0) / unit), first + MAX_COPIES)
            copies = [k * unit for k in range(first, last + 1)]
    else:
        s0 = {"right": off - lw, "center": off - lw / 2}.get(align, off)

    def fold(s):
        return s % L if wraps and L > 0 and not -1e-6 <= s <= L + 1e-6 else s
    spots = [(i, s0 + c + x) for c in copies for i, x in enumerate(xs)] if n else []
    return dict(spots=spots, stops=[s0 + x for x in xs] + [s0 + lw], fold=fold, range=keep, wraps=wraps)


def _path_down(spec, lay, li):
    """px line li's baseline is off the path, down the way the glyphs stand (off the line's right)."""
    side = {"middle": (lay["asc"] - lay["desc"]) / 2, "below": lay["asc"]}.get(_on(spec, "path_side"), 0.0)
    return lay["lead"][li] + side - float(_on(spec, "path_shift") or 0.0) * lay["px"]


def _past_ends(spec, lay, geo):
    """The room round the line's own box the glyphs drawn past its ends (直線延伸) need."""
    need = 0.0
    for li, (glyphs, _lw) in enumerate(lay["lines"]):
        run = _path_run(spec, lay, geo, li)
        if run["wraps"] or run["range"] or not run["spots"]:
            continue
        down = _path_down(spec, lay, li)
        for gi, s in (run["spots"][0], run["spots"][-1]):             # (the line goes straight there: the farthest are these)
            mid = s + glyphs[gi][4] / 2
            if 0 <= mid <= geo.length:
                continue
            (x, y), _m = _path_frame(spec, geo, mid, down)
            need = max(need, abs(x) - geo.w / 2, abs(y) - geo.h / 2)
    return int(math.ceil(min(need + lay["base_em"] * 1.4, PAST_ENDS))) if need > 0 else 0


def _path_frame(spec, geo, s, down):
    """((x, y) of the baseline point at distance s, moved `down` off the line, (a, b, c, d)): how a glyph stands there - its own
    x goes to (a, c), its own y (down) to (b, d) of the picture."""
    (x, y), deg = geo.at(s)
    t = math.radians(deg)
    x, y = x - math.sin(t) * down, y + math.cos(t) * down
    style = _on(spec, "path_style")
    base = (1.0, 0.0, 0.0, 1.0)
    turn = float(_on(spec, "path_angle") or 0.0)
    if style == "rotate":
        turn += deg
    elif style == "bend":
        turn = deg
    elif style == "radial":                                  # (feet to the path's middle, which is (0, 0))
        turn += math.degrees(math.atan2(x, -y)) if x or y else 0.0
    elif style == "skew":                                    # (the baseline along the line, read left to right either way)
        c, sn = math.cos(t), math.sin(t)
        base = (max(abs(c), 0.25), 0.0, sn * (-1.0 if c < 0 else 1.0), 1.0)
    a = math.radians(turn)
    ca, sa = math.cos(a), math.sin(a)
    p, q, r, w = base
    return (x, y), (ca * p - sa * r, ca * q - sa * w, sa * p + ca * r, sa * q + ca * w)


def _put(target, tile, x, y):
    """tile on target with its top left at (x, y): over it (the picture) or the larger of the two (the outline's mask)."""
    x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + tile.width, target.width), min(y + tile.height, target.height)
    if x1 <= x0 or y1 <= y0:
        return
    tile = tile.crop((x0 - x, y0 - y, x1 - x, y1 - y))
    if target.mode == "RGBA":
        target.alpha_composite(tile, (x0, y0))
    else:
        region = target.crop((x0, y0, x1, y1))
        target.paste(Image.fromarray(np.maximum(np.asarray(region), np.asarray(tile))), (x0, y0))


def _changed(st):
    """Whether the animators / 字元排版 do something to a letter that has state st."""
    return bool(st) and bool(st["dx"] or st["dy"] or st["scale"] != 1.0 or st["sx"] != 1.0 or st["sy"] != 1.0 or st["rot"]
                             or st["alpha"] != 1.0 or st["blur"])


def _within(lo, hi, end):
    """The whole pixels from lo to hi that a picture `end` wide has: (first, last + 1), empty as (0, 0)."""
    lo, hi = max(0, math.floor(lo)), min(end, math.ceil(hi))
    return (lo, hi) if hi > lo else (0, 0)


def _resized(im, size, box, across_first):
    """box of im resized to size. Image.resize takes the two directions in the order that is quicker for the size, and rounds between
    them: a letter's edges came out up to 10 levels different as soon as it touched the picture's edge. The order is given here."""
    mode, (w, h) = im.mode, size
    if mode == "RGBA":
        im = im.convert("RGBa")
    if across_first:
        im = im.resize((w, im.height), Image.BICUBIC, box=(box[0], 0, box[2], im.height)).resize((w, h), Image.BICUBIC, box=(0, box[1], w, box[3]))
    else:
        im = im.resize((im.width, h), Image.BICUBIC, box=(0, box[1], im.width, box[3])).resize((w, h), Image.BICUBIC, box=(box[0], 0, box[2], h))
    return im.convert(mode)


def _glyph_tile(mode, ch, f, fill, st, px, lay, adv, view=None):
    """One letter changed by state st (textanim.states): drawn on a tile of its own with the middle of its line at the tile's
    centre, scaled (字寬 / 字高 too), turned, blurred and faded about it. The tile is mostly empty, and all of this used to be done to
    all of it (a tablet took 220 ms for 14 letters turning): only the part with the letter in it is made, its pixels the same.
    Returns (that part, the size of the whole tile, the part's left top in it) - _spot() places it - or None: nothing to see.
    view(w, h): the part (x0, y0, x1, y1) of a whole tile of that size that will be seen, for a letter much bigger than the picture."""
    asc, desc = lay["asc"], lay["desc"]
    sx, sy = st["sx"], st["sy"]
    T = int(math.ceil(2 * (f.size + adv / max(sx, 0.01)))) + 8
    half = (asc - desc) / 2
    adv_t = adv / max(sx, 0.01)                      # (the tile has the letter at its own width: 字寬 stretches it after)
    k = max(st["scale"], 0.0)
    w, h = (T, T) if k == 1.0 and sx == 1.0 and sy == 1.0 else (max(1, int(round(T * k * sx))), max(1, int(round(T * k * sy))))
    at = (T / 2 - adv_t / 2, T / 2 + half)
    ink = f.getbbox(ch, anchor="ls")
    room = [f.size / 8 + 4 + 3 * max(1.0, T / n) for n in (w, h)]                     # (bold made up; what the resampling reaches)
    x0, x1 = _within(at[0] + ink[0] - room[0], at[0] + ink[2] + room[0], T)
    y0, y1 = _within(at[1] + ink[1] - room[1], at[1] + ink[3] + room[1], T)
    if x1 <= x0 or y1 <= y0:
        return None
    reach = int(math.ceil(3 * (st["blur"] * px * k + 2))) if st["blur"] > 0 else 0
    seen = view(w, h) if view is not None else (0, 0, w, h)
    seen = (max(0, seen[0] - reach), max(0, seen[1] - reach), min(w, seen[2] + reach), min(h, seen[3] + reach))
    if seen[2] <= seen[0] or seen[3] <= seen[1]:
        return None
    tile = Image.new(mode, (x1 - x0, y1 - y0), (0, 0, 0, 0) if mode == "RGBA" else 0)
    ImageDraw.Draw(tile).text((at[0] - x0, at[1] - y0), ch, font=f, fill=fill, anchor="ls")
    if (w, h) != (T, T) or k != 1.0 or sx != 1.0 or sy != 1.0:
        u0, u1, v0, v1 = math.ceil(x0 * w / T), math.floor(x1 * w / T), math.ceil(y0 * h / T), math.floor(y1 * h / T)
        if not st["rot"]:
            u0, v0, u1, v1 = max(u0, seen[0]), max(v0, seen[1]), min(u1, seen[2]), min(v1, seen[3])
        if u1 <= u0 or v1 <= v0:
            return None
        box = (max(0.0, u0 * T / w - x0), max(0.0, v0 * T / h - y0), min(x1 - x0, u1 * T / w - x0), min(y1 - y0, v1 * T / h - y0))
        tile = _resized(tile, (u1 - u0, v1 - v0), box, h >= T or w <= h)
        x0, y0, x1, y1 = u0, v0, u1, v1
    if st["rot"]:
        t = math.radians(st["rot"] % 360.0)                                          # (as Image.rotate of the whole tile: out of x, y it reads ca x + sa y, ...)
        ca, sa = round(math.cos(t), 15), round(math.sin(t), 15)
        xs, ys = zip(*((w / 2 + ca * dx - sa * dy, h / 2 + sa * dx + ca * dy)
                       for dx in (x0 - w / 2, x1 - w / 2) for dy in (y0 - h / 2, y1 - h / 2)))
        u0, u1 = _within(max(min(xs) - 2, seen[0]), min(max(xs) + 2, seen[2]), w)
        v0, v1 = _within(max(min(ys) - 2, seen[1]), min(max(ys) + 2, seen[3]), h)
        if u1 <= u0 or v1 <= v0:
            return None
        ox, oy = u0 - w / 2, v0 - h / 2
        tile = tile.transform((u1 - u0, v1 - v0), Image.AFFINE, (ca, sa, ca * ox + sa * oy + w / 2 - x0, -sa, ca, ca * oy - sa * ox + h / 2 - y0),
                              resample=Image.BICUBIC)
        x0, y0, x1, y1 = u0, v0, u1, v1
    if reach:
        u0, v0, u1, v1 = max(0, x0 - reach), max(0, y0 - reach), min(w, x1 + reach), min(h, y1 + reach)
        tile = tile.crop((u0 - x0, v0 - y0, u1 - x0, v1 - y0)).filter(ImageFilter.GaussianBlur(st["blur"] * px * k))
        x0, y0 = u0, v0
    if st["alpha"] != 1.0:
        a = tile.getchannel("A") if mode == "RGBA" else tile
        a = a.point(lambda v: int(v * min(max(st["alpha"], 0.0), 1.0)))
        if mode == "RGBA":
            tile.putalpha(a)
        else:
            tile = a
    return tile, (w, h), (x0, y0)


def _spot(got, cx, cy):
    """Where the part of _glyph_tile's answer goes for the middle of the whole tile to be at (cx, cy)."""
    _tile, (w, h), (x, y) = got
    return int(round(cx - w / 2)) + x, int(round(cy - h / 2)) + y


def _put_glyph(target, ch, f, fill, st, px, lay, adv, cx, cy):
    """One letter changed by state st on target, the middle of its line at (cx, cy)."""
    def view(w, h):
        x, y = int(round(cx - w / 2)), int(round(cy - h / 2))
        return -x, -y, target.width - x, target.height - y
    got = _glyph_tile(target.mode, ch, f, fill, st, px, lay, adv, view)
    if got is not None:
        _put(target, got[0], *_spot(got, cx, cy))


def _draw_animated(im, glyph_mask, at, ch, f, rgba, st, px, lay, adv):
    """One letter changed by the animators, put on im (and its shape on the outline's mask)."""
    half = (lay["asc"] - lay["desc"]) / 2
    cx, cy = at[0] + adv / 2 + st["dx"] * px, at[1] - half + st["dy"] * px     # (where the middle of the letter goes)
    for target, fill in ((im, rgba), (glyph_mask, 255)):
        if target is not None:
            _put_glyph(target, ch, f, fill, st, px, lay, adv, cx, cy)


def _draw_on_path(spec, lay, geo, im, glyph_mask, fill_on, W, H):
    """Every glyph of the laid-out text on the polyline geo (px): a tile each, standing as path_style says, put on im (and its
    outline mask); path_style "bend" bends whole lines (_bend_line)."""
    if _on(spec, "path_style") == "bend":
        for li in range(len(lay["lines"])):
            _bend_line(spec, lay, geo, li, im, glyph_mask, fill_on, W, H)
        return
    em = lay["base_em"]
    T = int(em * 2.4) + 8
    T += T % 2
    for li, (glyphs, _lw) in enumerate(lay["lines"]):
        run = _path_run(spec, lay, geo, li)
        down = _path_down(spec, lay, li)
        for gi, left in run["spots"]:
            _gx, ch, f, rgba, adv = glyphs[gi]
            if not ch.strip():
                continue
            mid = run["fold"](left + adv / 2)
            if run["range"] and not run["range"][0] - 0.5 <= mid <= run["range"][1] + 0.5:
                continue
            (x, y), (a, b, c, d) = _path_frame(spec, geo, mid, down)
            st = lay["gstate"][li][gi] if lay["gstate"] else None
            Tg = T
            if _changed(st):                                 # (文字動畫器 / 字元排版: the letter changed on a tile of its own first)
                Tg = int(em * 2.4 * max(1.0, st["scale"] * max(st["sx"], st["sy"])) + 4 * st["blur"] * lay["px"]
                         + 2 * max(abs(st["dx"]), abs(st["dy"])) * lay["px"]) + 8
                Tg += Tg % 2
            if not (-T * 2 < W / 2 + x < W + T * 2 and -T * 2 < H / 2 + y < H + T * 2):
                continue
            turned = abs(a - d) < 1e-9 and abs(b + c) < 1e-9 and abs(a * a + c * c - 1) < 1e-9
            out = Tg if turned else int(Tg * max(1.0, abs(a) + abs(b), abs(c) + abs(d))) + 2
            out += out % 2
            for target, color in ((im, rgba if fill_on else (0, 0, 0, 0)), (glyph_mask, 255)):
                if target is None:
                    continue
                tile = Image.new(target.mode, (Tg, Tg), 0)
                if _changed(st):
                    half = (lay["asc"] - lay["desc"]) / 2
                    _put_glyph(tile, ch, f, color, st, lay["px"], lay, adv, Tg / 2 + st["dx"] * lay["px"], Tg / 2 - half + st["dy"] * lay["px"])
                else:
                    ImageDraw.Draw(tile).text((Tg / 2 - adv / 2, Tg / 2), ch, font=f, fill=color, anchor="ls")
                if turned:
                    tile = tile.rotate(-math.degrees(math.atan2(c, a)), resample=Image.BICUBIC, center=(Tg / 2, Tg / 2))
                else:                                        # (PIL asks where each pixel of the result comes from)
                    det = a * d - b * c
                    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
                    tile = tile.transform((out, out), Image.AFFINE,
                                          (ia, ib, Tg / 2 - (ia + ib) * out / 2, ic, id_, Tg / 2 - (ic + id_) * out / 2),
                                          resample=Image.BICUBIC)
                _put(target, tile, int(round(W / 2 + x - tile.width / 2)), int(round(H / 2 + y - tile.height / 2)))


def _bend_line(spec, lay, geo, li, im, glyph_mask, fill_on, W, H):
    """Line li drawn flat, then bent along the path: the flat strip is cut into narrow slices, and each goes between the two
    lines square to the path at its ends."""
    glyphs, _lw = lay["lines"][li]
    em, L = lay["base_em"], geo.length
    run = _path_run(spec, lay, geo, li)
    spots = [(gi, s) for gi, s in run["spots"] if glyphs[gi][1].strip()]
    if run["range"]:
        lo, hi = run["range"]
        spots = [(gi, s) for gi, s in spots if s + glyphs[gi][4] + em * 0.5 > lo and s - em * 0.5 < hi]
    if not spots or L <= 0:
        return
    room = textanim.pad(spec, em, lay["px"]) if lay["gstate"] else 0          # (room for what the animators move out)
    left = min(s for _g, s in spots) - em * 0.5 - room
    right = max(s + glyphs[gi][4] for gi, s in spots) + em * 0.5 + room
    right = min(right, left + L * 8 + em * 4)
    top = -int(math.ceil(lay["asc"] + em * 0.4)) - room
    bottom = int(math.ceil(lay["desc"] + em * 0.4)) + room
    size = (int(math.ceil(right - left)) + 2, bottom - top)
    strips = [(im, Image.new("RGBA", size, 0))] + ([(glyph_mask, Image.new("L", size, 0))] if glyph_mask else [])
    for target, strip in strips:
        dr = ImageDraw.Draw(strip)
        for gi, s in spots:
            _gx, ch, f, rgba, _adv = glyphs[gi]
            fill = 255 if target is glyph_mask else rgba if fill_on else (0, 0, 0, 0)
            st = lay["gstate"][li][gi] if lay["gstate"] else None
            if _changed(st):
                half = (lay["asc"] - lay["desc"]) / 2
                _put_glyph(strip, ch, f, fill, st, lay["px"], lay, _adv, s - left + _adv / 2 + st["dx"] * lay["px"], -top - half + st["dy"] * lay["px"])
                continue
            dr.text((s - left, -top), ch, font=f, fill=fill, anchor="ls")
    first, last = (max(left, run["range"][0]), min(right, run["range"][1])) if run["range"] else (left, right)
    if last <= first:
        return
    step = max(2.0, em / 16)
    knots = {first + i * step for i in range(int((last - first) / step) + 1)} | {last}
    if run["wraps"]:                                                     # (a slice never straddles the end of the line)
        knots |= {k * L for k in range(math.ceil(first / L), math.floor(last / L) + 1)}
    knots = sorted(knots)
    reach = max(step, em * 0.12)                             # (the way it runs, over a little length: corners fan out)

    def way(s):
        """The direction of the line at distance s, over `reach` either side of it (past an open end: straight on)."""
        if run["wraps"] and geo.closed:
            a, b = geo.at((s - reach) % L)[0], geo.at((s + reach) % L)[0]
        elif 0 <= s <= L:
            a, b = geo.at(max(s - reach, 0.0))[0], geo.at(min(s + reach, L))[0]
        else:
            a, b = geo.at(s - reach)[0], geo.at(s + reach)[0]
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        return ((b[0] - a[0]) / d, (b[1] - a[1]) / d) if d > 1e-9 else (1.0, 0.0)
    down = _path_down(spec, lay, li)
    edges = []                                               # (dest top, dest bottom, strip x) of each slice's two ends
    for u0, u1 in zip(knots, knots[1:]):
        if u1 - u0 < 1e-6:
            continue
        back = math.floor((u0 + u1) / 2 / L) * L if run["wraps"] else 0.0
        pair = []
        for u in (u0, u1):
            s = u - back
            (x, y), (tx, ty) = geo.at(s)[0], way(s)
            pair.append(tuple((W / 2 + x - ty * (down + v), H / 2 + y + tx * (down + v)) for v in (top, bottom)) + (u - left,))
        edges.append(pair)
    _warp(strips, edges)


def _warp(strips, edges):
    """Each (target, strip) of strips: the strip's slices (between strip x u0 and u1) drawn into the four-cornered places edges
    gives them, as two triangles each - every triangle's pixels worked out at once, and only once for all the targets."""
    if not edges:
        return
    h, w = strips[0][1].height, strips[0][1].width
    W, H = strips[0][0].size
    src = [np.asarray(strip, np.float32) for _t, strip in strips]
    src = [np.concatenate([a[..., :3] * a[..., 3:] / 255.0, a[..., 3:]], axis=2) if a.ndim == 3 else a[..., None]
           for a in src]                                     # (premultiplied while it is sampled)
    inked = np.logical_or.reduce([a[..., -1] > 0 for a in src])                  # rows x columns of the strip
    # a slice goes in pieces from top to bottom, only where it has ink: a long thin leaning triangle has a box far bigger than
    # itself, and every pixel of the box is looked at
    pieces = []                                              # (top left, top right, bottom left, bottom right, u0, u1, v0, v1)
    for (t0, b0, u0), (t1, b1, u1) in edges:
        rows = np.flatnonzero(inked[:, max(0, int(u0) - 1):int(u1) + 2].any(axis=1))
        if not len(rows):
            continue
        top, bottom = max(0, int(rows[0]) - 1), min(h, int(rows[-1]) + 2)
        n = max(1, int(math.ceil((bottom - top) / max(8.0, 2 * (u1 - u0)))))
        cut = [top + (bottom - top) * i / n for i in range(n + 1)]
        on = lambda p, q, v: (p[0] + (q[0] - p[0]) * v / h, p[1] + (q[1] - p[1]) * v / h)
        for v0, v1 in zip(cut, cut[1:]):
            pieces.append(on(t0, b0, v0) + on(t1, b1, v0) + on(t0, b0, v1) + on(t1, b1, v1) + (u0, u1, v0, v1))
    if not pieces:
        return
    e = np.array(pieces, np.float64)
    a0, a1, c0, c1 = e[:, 0:2], e[:, 2:4], e[:, 4:6], e[:, 6:8]
    u0, u1, v0, v1 = e[:, 8], e[:, 9], e[:, 10], e[:, 11]
    corner = lambda u, v: np.stack([u, v], axis=1)
    # (the two triangles of every piece: its corners in the picture, and the same ones in the strip)
    P = np.concatenate([np.stack([a0, a1, c1], axis=1), np.stack([a0, c1, c0], axis=1)])
    S = np.concatenate([np.stack([corner(u0, v0), corner(u1, v0), corner(u1, v1)], axis=1),
                        np.stack([corner(u0, v0), corner(u1, v1), corner(u0, v1)], axis=1)])
    d1, d2 = P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]
    det = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    x0 = np.clip(np.floor(P[..., 0].min(axis=1)), 0, W).astype(np.intp)
    x1 = np.clip(np.ceil(P[..., 0].max(axis=1)) + 1, 0, W).astype(np.intp)
    y0 = np.clip(np.floor(P[..., 1].min(axis=1)), 0, H).astype(np.intp)
    y1 = np.clip(np.ceil(P[..., 1].max(axis=1)) + 1, 0, H).astype(np.intp)
    bw = x1 - x0
    count = np.where(np.abs(det) > 1e-9, bw * (y1 - y0), 0)
    if not count.sum():
        return
    of = np.repeat(np.arange(len(count)), count)              # the triangle of every candidate pixel, and which of its box
    at = np.arange(len(of)) - np.repeat(np.cumsum(count) - count, count)
    ix, iy = x0[of] + at % bw[of], y0[of] + at // bw[of]
    gx, gy = ix + 0.5 - P[of, 0, 0], iy + 0.5 - P[of, 0, 1]
    l1 = (gx * d2[of, 1] - gy * d2[of, 0]) / det[of]
    l2 = (gy * d1[of, 0] - gx * d1[of, 1]) / det[of]
    inside = (l1 >= -1e-4) & (l2 >= -1e-4) & (l1 + l2 <= 1 + 1e-4)
    of, ix, iy, l1, l2 = of[inside], ix[inside], iy[inside], l1[inside], l2[inside]
    q = S[of, 0] + l1[:, None] * (S[of, 1] - S[of, 0]) + l2[:, None] * (S[of, 2] - S[of, 0])
    u, v = np.clip(q[:, 0] - 0.5, 0, w - 1.001), np.clip(q[:, 1] - 0.5, 0, h - 1.001)
    ui, vi = u.astype(np.intp), v.astype(np.intp)
    fu, fv = (u - ui).astype(np.float32)[:, None], (v - vi).astype(np.float32)[:, None]
    place = iy * W + ix
    for (target, _strip), a in zip(strips, src):
        got = (a[vi, ui] * (1 - fu) * (1 - fv) + a[vi, ui + 1] * fu * (1 - fv)
               + a[vi + 1, ui] * (1 - fu) * fv + a[vi + 1, ui + 1] * fu * fv)
        some = np.flatnonzero(got[:, -1] > 0)
        some = some[np.argsort(got[some, -1], kind="stable")]   # (where the bend folds over itself: the fuller one, written last)
        out = np.zeros((H * W, a.shape[2]), np.float32)
        out[place[some]] = got[some]
        out = out.reshape(H, W, a.shape[2])
        if a.shape[2] == 4:
            alpha = out[..., 3:]
            rgb = np.where(alpha > 0, out[..., :3] * 255.0 / np.maximum(alpha, 1e-6), 0)
            out = np.concatenate([rgb, alpha], axis=2)
        else:
            out = out[..., 0]
        _put(target, Image.fromarray(np.clip(out + 0.5, 0, 255).astype(np.uint8), target.mode), 0, 0)


def _dilate(a, r):
    """a (uint8, H x W) grown by a round brush of radius r px: every pixel takes the largest value within r."""
    if r <= 0:
        return a
    h, w = a.shape
    pad = np.pad(a, r)
    rows = [int(math.sqrt(r * r - dy * dy) + 0.5) for dy in range(-r, r + 1)]
    out = a.copy()
    wide = pad                                               # pad grown sideways by k px
    for k in range(r + 1):
        if k:
            wide = np.maximum(wide, np.maximum(np.roll(pad, k, 1), np.roll(pad, -k, 1)))
        for i, hw in enumerate(rows):
            if hw == k:
                np.maximum(out, wide[i:i + h, r:r + w], out=out)
    return out


def _run_max(a, n):
    """a (uint8) with every pixel the largest of itself and the n - 1 after it along the rows (n - 1 pixels shorter): the doubling
    trick, log n passes."""
    out, w = a, 1
    while w * 2 <= n:
        out = np.maximum(out[:, :-w], out[:, w:])
        w *= 2
    if w < n:
        out = np.maximum(out[:, :-(n - w)], out[:, n - w:])
    return out


def _dilate_square(a, r):
    """a (uint8, H x W) grown by a square brush of radius r px (sharp corners stay sharp)."""
    if r <= 0:
        return a
    n = 2 * r + 1
    return _run_max(_run_max(np.pad(a, r), n).T, n).T


def _dilate_diamond(a, r):
    """a grown by a diamond brush of radius r px (every pixel takes the largest of its four neighbours, r times)."""
    out = a
    for _ in range(r):
        n = np.pad(out, 1)
        out = np.maximum.reduce([out, n[:-2, 1:-1], n[2:, 1:-1], n[1:-1, :-2], n[1:-1, 2:]])
    return out


def _grow(a, r, join):
    """a grown by r px with the corners join says: a round brush, a square one (miter: sharp corners) or an octagon (bevel: cut)."""
    if join == "miter":
        return _dilate_square(a, r)
    if join == "bevel" and r >= 2:                  # (a square and a diamond make a regular octagon of radius r)
        s = int(round(r * (math.sqrt(2) - 1)))
        return _dilate_diamond(_dilate_square(a, s), r - s)
    return _dilate(a, r)


def _borders(spec, px):
    """Every outline of a text spec, the top of the list first: the flat stroke_* fields (its first) and then 更多外框.
    Each {width (px, whole), align, join, feather (px), dash (dashes.Dash or None), color (0 - 255 RGBA), grad (painted with the
    gradient of stroke_*), below (behind the fill)}; those that are off or have no width are left out."""
    out = []
    width = max(0, int(round(spec.get("stroke", 2.0) * px)))
    if spec.get("stroke_on", False) and width:
        join = spec.get("stroke_join", "round")
        out.append(dict(width=width, align=spec.get("stroke_align", "inside"), join=join if join in JOINS else "round",
                        feather=max(0.0, float(spec.get("stroke_feather", 0.0) or 0.0)) * px, dash=dash_of(spec, px),
                        color=_rgba(spec.get("stroke_color") or [0.0, 0.0, 0.0]), grad=spec.get("stroke_type") == "gradient",
                        below=bool(spec.get("stroke_below"))))
    for b in clean_borders(spec.get("borders")):
        width = int(round(b["width"] * px))
        if b["on"] and width:
            got = dashes.of({f"stroke_{k}": b[k] for k in ("dash", "dash_len", "dash_gap", "dash_offset", "cap")})
            out.append(dict(width=width, align=b["align"], join=b["join"], feather=b["feather"] * px,
                            dash=got and got.scaled(px), color=_rgba(b["color"]), grad=False, below=b["below"]))
    return out


def _border_alpha(g, b):
    """The coverage (uint8) of one outline round the letters' mask g."""
    if b["dash"]:
        outline = dashes.mask(g, b["dash"], b["width"], b["align"])
    else:
        radius = b["width"] if b["align"] != "center" else (b["width"] + 1) // 2
        expanded = _grow(g, radius, b["join"]) if b["align"] != "inside" else g
        contracted = 255 - _grow(255 - g, radius, b["join"]) if b["align"] != "outside" else g
        outline = np.clip(expanded.astype(np.int16) - contracted, 0, 255).astype(np.uint8)
    if b["feather"] > 0:                                    # 柔邊: the edge fades out
        outline = np.asarray(Image.fromarray(outline, "L").filter(ImageFilter.GaussianBlur(b["feather"])))
    return outline


def _margins(spec, scale, canvas_h, lay):
    """What render draws round the laid-out text, and the size (W, H) of the image it makes for that."""
    base_em = lay["base_em"]
    shear = math.tan(math.radians(spec.get("italic_deg", 0.0)))
    px = canvas_h / 1080 * scale
    borders = _borders(spec, px)
    bold = bool(spec.get("bold")) or any(st.get("bold") for st in spec.get("styles") or [])
    pad = int(base_em * (0.3 + abs(shear))) + (int(math.ceil(base_em * BOLD_EM)) + 1 if bold else 0) + max([b["width"] if b["align"] != "inside" else 0 for b in borders] + [0]) \
        + max([int(math.ceil(3 * b["feather"])) for b in borders] + [0]) + 4
    pad += textanim.pad(spec, base_em, px) if lay.get("gstate") else 0
    d = {k: spec.get(k, v) for k, v in DECOR.items()}
    shadow = d["shadow_on"] and _rgba(d["shadow_color"])[3] > 0
    sx = sy = blur = 0.0
    if shadow:                                          # room for the shadow's offset and blur
        sx, sy, blur = d["shadow_x"] * px, d["shadow_y"] * px, max(0.0, d["shadow_blur"]) * px
        pad += int(math.ceil(max(abs(sx), abs(sy)) + 2 * blur))
    pads = {k: (spec[f"bg_pad_{k}"] if f"bg_pad_{k}" in spec else d["bg_pad"]) * px for k in PADS}
    if d["bg_on"]:
        pad = max(pad, int(math.ceil(max(pads.values()))) + 2)
    geo = None
    if spec.get("path_pts"):
        pts = [(x * px, y * px) for x, y in spec["path_pts"]]
        geo = PathGeo(pts[::-1] if _on(spec, "path_reverse") else pts)
    if geo:
        d["bg_on"], shear = False, 0.0
        pad += int(base_em * 1.4)
        # room for what stands further off the line: other lines, another side of it, the distance, sloped glyphs
        pad += int(math.ceil(max(abs(_path_down(spec, lay, li)) for li in range(len(lay["lines"])))))
        if _on(spec, "path_style") == "skew":
            pad += int(base_em)
        pad = max(pad, _past_ends(spec, lay, geo))
        W, H = int(math.ceil(geo.w)) + 2 * pad, int(math.ceil(geo.h)) + 2 * pad
    else:
        W = int(math.ceil(2 * lay["half_w"])) + 2 * pad
        H = int(math.ceil(2 * lay["half_h"])) + 2 * pad
    return dict(W=W + W % 2, H=H + H % 2, shear=shear, borders=borders, px=px,
                d=d, shadow=shadow, sx=sx, sy=sy, blur=blur, pads=pads, geo=geo)


_box_sizes = {}


def _sizes(spec, canvas_h):
    """(box_size, picture_size) of spec."""
    key = json.dumps([spec, canvas_h, fonts.map_key()], sort_keys=True, default=str)
    got = _box_sizes.get(key)
    if got is None:
        lay = _layout(spec, 1.0, canvas_h)
        m = _margins(spec, 1.0, canvas_h, lay)
        drawn = m["W"], m["H"]
        if m["geo"]:
            box = drawn
        else:                                       # (no words yet: still something to take hold of)
            box = max(lay["fw"], lay["base_em"] * 0.5), lay["fh"]
        got = box, (box if boxed(spec) else drawn)
        if len(_box_sizes) > 4000:
            _box_sizes.clear()
        _box_sizes[key] = got
    return got


def box_size(spec, canvas_h=1080):
    """(w, h) in canvas px, at scale 1, of a text clip's box - the one outlined on the preview, which its 中心點 and 錨點 are
    measured in: its frame (the 文字框 where fixed, else what the words take up), without the margin render leaves round
    them; text on a path: the image render makes for it."""
    return _sizes(spec, canvas_h)[0]


def picture_size(spec, canvas_h=1080):
    """(w, h) in canvas px, at scale 1, of what a text clip's mask and effect ranges are placed in (render.text_disp): the
    文字框 when it has one, else the image render makes for it, margin included."""
    return _sizes(spec, canvas_h)[1]


SLANT_PAD = 3          # px of empty room kept around the drawn part (bicubic reads 2 px either side)
SLANT_BAND = 2         # rows _sheared works out at a time: few enough to stay in the processor's cache (a 11700 px wide title:
#                        2 rows 0.35 s, 16 rows 0.5 s, 128 rows 0.75 s; several threads were no faster)


def _slant(im, shear, H):
    """im slanted for 斜體: each row moved by shear * (y - H/2), read bicubically (as PIL's affine
    transform of the whole picture). Only the part around what is drawn is transformed and put back
    into an empty picture: the room left for the slant, the line height and shadows is mostly empty,
    and transforming all of it was most of a big text's drawing time (a 14000 x 4800 title: 3.8 s)."""
    W = im.width
    box = im.getbbox()
    if box is None:
        return im
    p = SLANT_PAD
    x0, y0, x1, y1 = max(0, box[0] - p), max(0, box[1] - p), min(W, box[2] + p), min(H, box[3] + p)
    # the output pixel x reads x + shear * (y - H/2): what lands from [x0, x1) on rows y0..y1
    moves = (-shear * (y0 - H / 2), -shear * (y1 - H / 2))
    ox0 = max(0, math.floor(x0 + min(moves)) - p)
    ox1 = min(W, math.ceil(x1 + max(moves)) + p)
    if ox1 <= ox0:
        return Image.new(im.mode, im.size, (0, 0, 0, 0))
    part = _sheared(im.crop((x0, y0, x1, y1)), shear, ox1 - ox0, ox0 - x0 + shear * (y0 - H / 2))
    out = Image.new(im.mode, im.size, (0, 0, 0, 0))
    out.paste(part, (ox0, y0))
    return out


def _sheared(part, shear, ow, off):
    """part.transform((ow, part.height), AFFINE, (1, shear, off, 0, 1, 0), BICUBIC) - output (x, y) reads part at
    x + shear * y + off of row y - worked out a row at a time: a slant only moves each row sideways, by one amount for
    the whole row, so every output pixel is four neighbours of its row with that row's four weights. PIL works the
    weights out again for every pixel (a 11700 x 1770 title: 1 s; this: 0.35 s). All of it is as PIL does it - the
    colours multiplied by the alpha first and divided after, its bicubic curve, the sum cut off and not rounded, the
    edge's pixel for a neighbour past the edge, nothing where it would read from outside - but in single precision:
    where a sum lies on a whole number a pixel in millions comes out 1 of 255 away from PIL's."""
    if part.mode != "RGBA":
        return part.transform((ow, part.height), Image.AFFINE, (1, shear, off, 0, 1, 0), resample=Image.BICUBIC)
    src = np.asarray(part.convert("RGBa"))
    h, w = src.shape[:2]
    reads = shear * (np.arange(h, dtype=np.float64) + 0.5) + off + 0.5      # part's x (pixel centres) under the output's x = 0, per row
    ix = np.floor(reads - 0.5).astype(np.int64)
    f = (reads - 0.5 - ix).astype(np.float32)
    # every row moved by its whole pixels: lined[y, x + k] is the neighbour k (0 .. 3: at ix - 1 .. ix + 2) of output (x, y);
    # a neighbour past part's edge is the edge's pixel
    lined = np.empty((h, ow + 3, 4), np.uint8)
    for rows in np.split(np.arange(h), np.flatnonzero(np.diff(ix)) + 1):       # (the rows that move by the same whole pixels)
        r0, r1 = int(rows[0]), int(rows[-1]) + 1
        c0 = int(ix[r0]) - 1                             # part's column for lined's column 0
        lo, hi = min(max(0, -c0), ow + 3), max(0, min(ow + 3, w - c0))
        if hi > lo:
            lined[r0:r1, lo:hi] = src[r0:r1, c0 + lo:c0 + hi]
            lined[r0:r1, :lo] = src[r0:r1, :1]
            lined[r0:r1, hi:] = src[r0:r1, -1:]
        else:
            lined[r0:r1] = src[r0:r1, :1] if c0 < 0 else src[r0:r1, -1:]
    out = np.empty((h, ow, 4), np.uint8)

    def band(r0):
        r1 = min(h, r0 + SLANT_BAND)
        v1, v2, v3, v4 = (lined[r0:r1, k:k + ow].astype(np.float32) for k in range(4))
        d = f[r0:r1, None, None]
        # PIL's bicubic (Geometry.c BICUBIC), summed in its order - where the four are one colour the sum is that colour
        # exactly - v2 + d * ((v3 - v1) + d * ((2 * (v1 - v2) + v3 - v4) + d * (-v1 + v2 - v3 + v4))), without a new array a step
        acc = v2 - v1
        acc -= v3
        acc += v4
        acc *= d
        v4 -= v3                                         # (v4, v1 and v3 are not needed as they were from here on)
        np.subtract(v1, v2, out=v1)
        v1 *= 2
        v1 -= v4
        acc += v1
        acc *= d
        np.subtract(v3, lined[r0:r1, 0:ow], out=v3)
        acc += v3
        acc *= d
        acc += v2
        np.clip(acc, 0, 255, out=acc)
        for r in range(r0, r1):                          # (nothing where PIL would read from outside part)
            lo, hi = max(0, math.ceil(-reads[r])), min(ow, math.ceil(w - reads[r]))
            acc[r - r0, :lo] = 0
            acc[r - r0, max(lo, hi):] = 0
        out[r0:r1] = acc                                 # (cut off, not rounded: as PIL's bicubic does)

    for r0 in range(0, h, SLANT_BAND):
        band(r0)
    return Image.fromarray(out, "RGBa").convert("RGBA")


def render(spec, scale, canvas_h=1080):
    """Render text spec at `scale` (1 = clip scale 1). Returns an RGBA image whose centre
    is the text box centre (the 文字框's, when it has one)."""
    lay = _layout(spec, scale, canvas_h)
    lines, base_em, fw = lay["lines"], lay["base_em"], lay["fw"]
    m = _margins(spec, scale, canvas_h, lay)
    W, H, shear, borders = (m[k] for k in ("W", "H", "shear", "borders"))
    px, d, shadow, sx, sy, blur, pads, geo = (m[k] for k in ("px", "d", "shadow", "sx", "sy", "blur", "pads", "geo"))
    moved = [0.0 if geo else line_slant(spec, lay, li) for li in range(len(lines))]
    extra = int(math.ceil(max(map(abs, moved)))) + 2 if any(moved) else 0      # (room at the sides until the slant is made)
    W += 2 * extra
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    glyph_mask = Image.new("L", im.size, 0) if borders else None
    mask_draw = ImageDraw.Draw(glyph_mask) if glyph_mask else None
    align = spec.get("align") or "center"
    fill_on = spec.get("fill", True)
    for li, (glyphs, lw) in enumerate([] if geo else lines):
        ox, spread = _line_x(align, lines, li, fw)
        ox += W / 2 + moved[li]
        top = H / 2 + lay["ct"] + lay["ext_top"] + lay["lead"][li]
        for gi, (gx, ch, f, rgba, _adv) in enumerate(glyphs):
            at = (ox + gx + gi * spread, top + lay["asc"])
            st = lay["gstate"][li][gi] if lay["gstate"] else None
            if _changed(st):
                _draw_animated(im, glyph_mask, at, ch, f, rgba if fill_on else (0, 0, 0, 0), st, px, lay, _adv)
                continue
            dr.text(at, ch, font=f, fill=rgba if fill_on else (0, 0, 0, 0), anchor="ls")
            if mask_draw:
                mask_draw.text(at, ch, font=f, fill=255, anchor="ls")
    if (spec.get("underline") or spec.get("strike")) and not geo and fill_on:      # 底線 / 刪除線: a bar under / through every letter's width
        for li, (glyphs, lw) in enumerate(lines):
            ox, spread = _line_x(align, lines, li, fw)
            ox += W / 2 + moved[li]
            base = H / 2 + lay["ct"] + lay["ext_top"] + lay["lead"][li] + lay["asc"]
            for gi, (gx, ch, f, rgba, adv) in enumerate(glyphs):
                x0 = ox + gx + gi * spread
                x1 = x0 + adv + (lay["base_em"] * spec.get("letter_spacing", 0.0) if gi < len(glyphs) - 1 else 0.0) + (spread if gi < len(glyphs) - 1 else 0.0)
                thick = max(1.0, f.size * 0.055)
                if spec.get("underline"):
                    y = base + f.size * 0.1
                    dr.rectangle((x0, y, x1, y + thick), fill=rgba)
                if spec.get("strike"):
                    y = base - f.size * 0.3
                    dr.rectangle((x0, y - thick / 2, x1, y + thick / 2), fill=rgba)
    if geo:
        _draw_on_path(spec, lay, geo, im, glyph_mask, fill_on, W, H)
    if fill_on and spec.get("fill_type") == "gradient":         # (the letters' coverage, painted with the gradient)
        grad = _gradient_layer(spec, "fill", lay, W, H)
        a = np.asarray(grad.getchannel("A"), dtype=np.uint16) * np.asarray(im.getchannel("A"), dtype=np.uint16) // 255
        grad.putalpha(Image.fromarray(a.astype(np.uint8), "L"))
        im = grad
    if glyph_mask:
        g = np.asarray(glyph_mask)
        over, under = [], []                                # (each top of the list first: painted from the bottom up)
        for b in borders:
            outline = _border_alpha(g, b)
            if b["grad"]:
                layer = _gradient_layer(spec, "stroke", lay, W, H)
                a = np.asarray(layer.getchannel("A"), dtype=np.uint16) * outline // 255
            else:
                layer = Image.new("RGBA", im.size, b["color"][:3] + (255,))
                a = outline.astype(np.uint16)
            if b["color"][3] < 255:                         # (the colour's own A)
                a = a * b["color"][3] // 255
            layer.putalpha(Image.fromarray(a.astype(np.uint8), "L"))
            (under if b["below"] else over).append(layer)
        for layer in reversed(over):                        # (the outline over the fill: inside and centre show)
            im = Image.alpha_composite(im, layer)
        if under:
            behind = under[-1]
            for layer in reversed(under[:-1]):
                behind = Image.alpha_composite(behind, layer)
            im = Image.alpha_composite(behind, im)
    if spec.get("editing"):                                      # (before the slant and the shadow: they are on these too)
        im = _draw_editing(spec, lay, geo, im, W, H)
    if shear:
        im = _slant(im, shear, H)
    if extra:
        W -= 2 * extra
        im = im.crop((extra, 0, extra + W, H))
    if not (shadow or d["bg_on"]):
        return im
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    if d["bg_on"]:                                      # round the frame (not slanted), bg_pad out
        x0, x1 = W / 2 - lay["fw"] / 2 - pads["l"], W / 2 + lay["fw"] / 2 + pads["r"]
        y0, y1 = H / 2 - lay["fh"] / 2 - pads["t"], H / 2 + lay["fh"] / 2 + pads["b"]
        if x1 > x0 and y1 > y0:
            r = max(0.0, min(d["bg_radius"] * px, (x1 - x0) / 2, (y1 - y0) / 2))
            ImageDraw.Draw(out).rounded_rectangle((x0, y0, x1, y1), radius=r, fill=_rgba(d["bg_color"]))
    if shadow:                                          # the drawn text's shape, moved and blurred
        col = _rgba(d["shadow_color"])
        a = im.getchannel("A")
        if blur > 0:
            a = a.filter(ImageFilter.GaussianBlur(blur))
        a = a.point(lambda v: v * col[3] // 255)
        layer = Image.new("RGBA", im.size, col[:3] + (0,))
        layer.putalpha(a)
        out.alpha_composite(layer, (int(round(sx)), int(round(sy))))
    out.alpha_composite(im)
    return out


def gradient_params(spec, pre):
    """A text spec's fill ("fill") / outline ("stroke") paint as a built-in shape's parameters (assets.gradient_geo reads)."""
    from . import assets
    col = spec.get("color") if pre == "fill" else spec.get("stroke_color")
    out = {("color" if pre == "fill" else "stroke_color"): list(col or [1, 1, 1])}
    for k in ("type", "gtype", "stops", "ggeo", "angle", "color2"):
        if spec.get(f"{pre}_{k}") not in (None, []):
            out[f"{pre}_{k}"] = spec[f"{pre}_{k}"]
    out[pre + "_ggeo"] = assets._geo(out.get(pre + "_ggeo")) if out.get(pre + "_ggeo") else None
    return out


def _gradient_layer(spec, pre, lay, W, H):
    """An RGBA picture W x H of the text's fill / outline gradient, across its frame (lay["fw"] x lay["fh"], in the middle)."""
    from . import assets
    fw, fh = max(1.0, lay["fw"]), max(1.0, lay["fh"])
    gtype, geo, stops = assets.gradient_geo(gradient_params(spec, pre), pre, fw, fh)
    x0, y0 = W / 2 - fw / 2, H / 2 - fh / 2
    a = assets.gradient_rgba(gtype, geo, stops, fw, fh, box=(-x0, -y0, float(W), float(H)), px=max(W, H))
    return Image.fromarray(a, "RGBA").resize((W, H)) if a.shape[1] != W or a.shape[0] != H else Image.fromarray(a, "RGBA")


def dash_of(spec, px):
    """The dashes of a text spec's outline (dashes.Dash, in px: px of them to a 1080-high canvas's one), or None: solid."""
    got = dashes.of({k: spec.get(k, v) for k, v in DECOR.items() if k.startswith("stroke_")})
    return got and got.scaled(px)


def _rgba(col):
    """A colour [r, g, b(, a)] (0 - 1) as 0 - 255 RGBA."""
    col = list(col or [0, 0, 0]) + [1.0] * (4 - len(col or [0, 0, 0]))
    return tuple(int(round(min(1.0, max(0.0, v)) * 255)) for v in col[:4])
