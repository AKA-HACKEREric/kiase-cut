"""Pictures of many small projects, drawn by the live renderer, kept and compared: what a change of the renderer must not change.

    python tools/rendercases.py list [--only WORD ...]
    python tools/rendercases.py render OUT [--only WORD ...] [--plain]         draw every case into OUT (PNG frames + manifest.json)
    python tools/rendercases.py compare A B [--tol 0] [--sheets DIR]           two folders made by render: which frames differ, by how much

Run render on the code as it is, change the renderer, run render again into another folder, compare. (The pictures depend on
the card and its driver: they are compared between two runs on one machine, not kept in the repository. Run render twice
on the same code first and compare the two: a case that differs from itself - a filter that reads the clock - is no measure.)

The cases, each a project of 480 x 270 at 30 fps drawn at a few frames (some of them at 1920 x 1080):
  asset.*      every built-in object (solids, gradients, shapes, the pen path, empties, particles), still and moving
  field.*      every parameter of every shape family: numbers keyframed between two values, colours keyframed, each choice, each tick
  tf.*         a picture's, a text's and a shape's place, size, turn, opacity, pivot, anchor, flips - keyframed, looped, stepped
  text.*       texts: styles, alignments, numbers keyframed, the animators
  blend.*      every blend mode on a picture, a shape, a text, a group and a compound; inside groups (passing through or not); nested
  mask.*       every mask shape, inverted, feathered, moving; compound masks; group mattes
  fx.*         every built-in effect on a picture smaller than the canvas, with the overscan automatic, off and at 50; on a text
               and a shape; with a number keyframed; working on the background (套用至背景); as an effect clip; on a group
  node.*       every node of the node editor's menu in a node effect; node effects under every blend mode; every choice of Mix
  group.*      groups and compounds: nested, static, faded, with effects, a camera
  trans.*      every built-in transition
  big.*        a few of the above at 1920 x 1080

--plain draws the project as it is; without it the view is marked shared_copy, as the preview's copy of a project is (the
renderer then keeps what it worked out for a clip: render.Renderer.trust).
"""
import argparse
import copy
import json
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

S = 1_000_000
W, H, FPS, DUR = 480, 270, 30.0, 4 * S
FRAMES = (9, 45, 100)                       # 0.3 s, 1.5 s, 3.33 s
BIG = (1920, 1080)
_ids = [0]


def _id(prefix="c"):
    _ids[0] += 1
    return f"{prefix}{_ids[0]}"


# -- media ---------------------------------------------------------------------------------------------------------------
def make_media(folder):
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QRadialGradient
    os.makedirs(folder, exist_ok=True)
    out = {}

    def save(name, img):
        path = os.path.join(folder, name).replace("\\", "/")
        if not os.path.exists(path):
            img.save(path)
        out[name.split(".")[0]] = path

    def photo(w, h, hue):
        img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        g = QLinearGradient(0, 0, w, h)
        g.setColorAt(0, QColor.fromHsv(hue % 360, 170, 110))
        g.setColorAt(0.5, QColor.fromHsv((hue + 60) % 360, 90, 235))
        g.setColorAt(1, QColor.fromHsv((hue + 170) % 360, 210, 200))
        p.fillRect(img.rect(), g)
        for k in range(9):
            x, y, r = (k * 389 + hue) % w, (k * 241 + hue * 3) % h, 12 + (k * 37) % (min(w, h) // 4)
            rg = QRadialGradient(QPointF(x, y), r)
            rg.setColorAt(0, QColor.fromHsv((hue + k * 40) % 360, 120, 255, 220))
            rg.setColorAt(1, QColor.fromHsv((hue + k * 40) % 360, 120, 255, 0))
            p.setBrush(rg)
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(x, y), r, r)
        p.setPen(QColor(255, 255, 255))
        f = QFont()
        f.setPixelSize(max(10, h // 6))
        p.setFont(f)
        p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, "Aa 12")
        p.setPen(QColor(0, 0, 0))
        p.drawLine(0, 0, w, h)
        p.end()
        return img

    def spot(w, h, colour):
        img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        r = QRadialGradient(QPointF(w / 2, h / 2), min(w, h) / 2)
        c = QColor(colour)
        r.setColorAt(0, c)
        c2 = QColor(colour)
        c2.setAlpha(110)
        r.setColorAt(0.6, c2)
        c3 = QColor(colour)
        c3.setAlpha(0)
        r.setColorAt(1, c3)
        p.fillRect(img.rect(), r)
        p.end()
        return img

    def logo(w, h):
        img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor("#e8590c"))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(w * 0.1, h * 0.1, w * 0.8, h * 0.8), w * 0.15, h * 0.15)
        p.setBrush(QColor(255, 255, 255, 160))
        p.drawEllipse(QPointF(w / 2, h / 2), w * 0.25, h * 0.25)
        p.end()
        return img

    save("photo0.png", photo(480, 270, 20))
    save("photo1.png", photo(480, 270, 200))
    save("photo2.png", photo(240, 180, 110))
    save("photo3.png", photo(320, 320, 300))
    save("wide.png", photo(1920, 1080, 250))
    save("huge.png", photo(3000, 2000, 60))
    save("spot0.png", spot(200, 200, "#ffdd28"))
    save("spot1.png", spot(240, 160, "#28c8ff"))
    save("logo.png", logo(160, 160))
    return out


# -- building blocks -------------------------------------------------------------------------------------------------------
PEN = [{"nodes": [[0.1, 0.8, 0, 0, 0.1, -0.3], [0.5, 0.1, -0.2, 0, 0.2, 0], [0.9, 0.8, -0.1, -0.3, 0, 0]], "closed": False}]


def tf(**kw):
    t = {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}
    t.update(kw)
    return t


def anim(a, b, dur=DUR, **more):
    """A value keyframed from a to b over dur (us), eased; more: keys of the parameter itself (extrap)."""
    num = isinstance(a, (int, float)) and not isinstance(a, bool)
    out = {"keys": [[0, a, 0, 0, dur / 3 if num else 0, 0], [dur, b, -dur / 3 if num else 0, 0, 0, 0]]}
    out.update(more)
    return out


def steps(*values, dur=DUR):
    """Keys spread over dur with straight lines between them (numbers) or holds (choices)."""
    n = max(len(values) - 1, 1)
    return {"keys": [[int(dur * i / n), v, 0, 0, 0, 0] for i, v in enumerate(values)]}


def pic(path, w=None, h=None, start=0, dur=DUR, **kw):
    if w is None:
        from PySide6.QtGui import QImageReader
        s = QImageReader(path).size()
        w, h = s.width(), s.height()
    c = {"id": _id(), "type": "image", "name": os.path.basename(path), "start_us": start, "duration_us": dur, "source_start_us": 0,
         "media": {"path": path, "width": w, "height": h}, "transform": tf()}
    c.update(kw)
    return c


def text(content="標題 Title 123", size=9.0, start=0, dur=DUR, style=None, **kw):
    from kiasecut import project
    c = {"id": _id(), "type": "text", "name": content[:12], "start_us": start, "duration_us": dur, "source_start_us": 0,
         "text": {"content": content, "font_path": project.DEFAULT_FONT, "size": size, "color": [1.0, 1.0, 1.0],
                  "letter_spacing": 0.0, "line_spacing": 0.0, "italic_deg": 0}, "transform": tf()}
    c["text"].update(style or {})
    c.update(kw)
    return c


def shape(key="shape.star", c1="#ff8800", c2="#113355", start=0, dur=DUR, params=None, **kw):
    from kiasecut import assets
    p = assets.make(assets.get(key), c1, c2, W, H)
    if p["family"] == "particles":                      # (a new particle object has none: they are added in 粒子數)
        p["pt_count"] = 150.0
    elif p["family"] == "path":                         # (a new pen path has no points yet)
        p.update(paths=copy.deepcopy(PEN), w=300, h=180, fill=False, stroke_on=True, stroke=6)
    p.update(params or {})
    w, h = assets.size_at(p, 0)
    c = {"id": _id(), "type": "image", "name": key, "start_us": start, "duration_us": dur, "source_start_us": 0,
         "media": {"path": "", "width": w, "height": h}, "asset": p, "transform": tf()}
    c.update(kw)
    return c


def effect(ref, **params):
    from kiasecut import fx
    e = fx.new_effect(ref, _id("e"))
    e["params"].update(params)
    return e


def tracks(*layers):
    return [{"id": _id("t"), "kind": "video", "name": f"v{i}", "clips": list(cl)} for i, cl in enumerate(layers)]


def group(inner_tracks, start=0, dur=DUR, **kw):
    c = {"id": _id(), "type": "group", "name": "group", "start_us": start, "duration_us": dur, "source_start_us": 0,
         "tracks": inner_tracks, "transform": tf()}
    c.update(kw)
    return c


def project_of(trs, size=(W, H)):
    from kiasecut import project
    p = project.new(size[0], size[1], FPS)
    p["tracks"][:] = list(trs)
    p["duration_us"] = DUR
    return project.link(p)


def compound_of(p, ids, **kw):
    """The clips ids of project p made a compound clip; kw goes into the clip."""
    from kiasecut import edit, project
    c = edit.make_compound(p, p, ids, **{k: kw.pop(k) for k in ("static",) if k in kw})
    c.update(kw)
    project.link(p)
    return c


# -- the cases -------------------------------------------------------------------------------------------------------------
def cases(m):
    """Yield (name, build() -> project, frames, size)."""
    from kiasecut import assets, edit, fx, glrender, project, transitions
    bg = lambda: [pic(m["photo0"])]
    blends = list(glrender.BLEND_INDEX)

    def one(name, build, frames=FRAMES, size=(W, H)):
        return name, build, frames, size

    # asset.*: every built-in object, still and moving ------------------------------------------------------------------
    for a in assets.ASSETS:
        yield one(f"asset.{a.key}.still", lambda a=a: project_of(tracks(bg(), [shape(a.key)])))
        yield one(f"asset.{a.key}.moving", lambda a=a: project_of(tracks(bg(), [shape(a.key, transform=tf(
            x=anim(-0.5, 0.5), y=anim(0.3, -0.3), scale=anim(0.5, 1.4), rotation=anim(-30, 200), opacity=anim(1.0, 0.4)))])))

    # field.*: every parameter of every family ------------------------------------------------------------------------------
    first = {}
    for a in assets.ASSETS:
        first.setdefault(a.family, a.key)
    for family, key in first.items():
        base = assets.make(assets.get(key), "#ff8800", "#113355", W, H)
        for f in assets.fields_of(family):
            info = assets.FIELD_INFO.get(f)
            if info is None:
                continue
            kind = info[1]
            name = f"field.{family}.{f}"
            if kind == "number":
                lo, hi = float(info[2]), float(info[3])
                cur = base.get(f)
                cur = float(cur) if isinstance(cur, (int, float)) and not isinstance(cur, bool) else lo
                a_, b_ = max(lo, min(cur * 0.3, cur - 40)), min(hi, max(cur * 2.5, cur + 60))
                if f in ("w", "h"):
                    a_, b_ = 30.0, 260.0
                extra = {"stroke_on": True, "stroke": 6} if f.startswith("stroke") else {}
                yield one(name + ".keyed", lambda key=key, f=f, a_=a_, b_=b_, extra=extra: project_of(tracks(
                    bg(), [shape(key, params=dict(extra, **{f: anim(a_, b_)}))])))
            elif kind == "color":
                yield one(name + ".keyed", lambda key=key, f=f: project_of(tracks(bg(), [shape(key, params={
                    "stroke_on": True, "stroke": 8, f: anim([1.0, 0.1, 0.1, 1.0], [0.1, 0.4, 1.0, 0.5])})])))
            elif kind == "choice":
                for _label, v in info[2]:
                    yield one(f"{name}.{v}", lambda key=key, f=f, v=v: project_of(tracks(bg(), [shape(key, params={
                        "stroke_on": True, "stroke": 10, "stroke_dash_len": 20, "stroke_dash_gap": 12, f: v})])), frames=(9, 100))
            elif kind == "toggle":
                for v in (True, False):
                    yield one(f"{name}.{'on' if v else 'off'}", lambda key=key, f=f, v=v: project_of(tracks(bg(), [shape(key, params={
                        "stroke_on": True, "stroke": 8, f: v})])), frames=(9,))
    yield one("field.gradient.stops", lambda: project_of(tracks([shape("gradient.0", params={
        "stops": [[0.0, "#ff0000"], [0.4, "#00ff00"], [1.0, "#0000ffaa"]], "gtype": "radial"})])))
    yield one("field.shape.fill_gradient", lambda: project_of(tracks(bg(), [shape("shape.circle", params={
        "fill_type": "gradient", "fill_color2": "#00ffcc", "fill_angle": anim(0, 180), "stroke_on": True, "stroke": 12,
        "stroke_type": "gradient", "stroke_color2": "#ffffff"})])))
    pen = [{"nodes": [[0.1, 0.8, 0, 0, 0.1, -0.3], [0.5, 0.1, -0.2, 0, 0.2, 0], [0.9, 0.8, -0.1, -0.3, 0, 0]], "closed": False}]
    pen2 = [{"nodes": [[0.2, 0.6, 0, 0, 0.2, -0.1], [0.5, 0.4, -0.1, 0.2, 0.1, 0.2], [0.8, 0.9, -0.2, -0.1, 0, 0]], "closed": False}]
    for cap in ("none", "arrow", "circle"):
        yield one(f"field.path.pen.{cap}", lambda cap=cap: project_of(tracks(bg(), [shape("path.pen", params={
            "paths": pen, "w": 300, "h": 180, "fill": False, "stroke_on": True, "stroke": 6, "stroke_start": cap, "stroke_end": cap})])))
    yield one("field.path.pen.morph", lambda: project_of(tracks(bg(), [shape("path.pen", params={
        "paths": {"keys": [[0, pen, 0, 0, 0, 0], [DUR, pen2, 0, 0, 0, 0]]}, "w": 300, "h": 180, "fill": False, "stroke_on": True,
        "stroke": anim(2, 14)})])))
    yield one("field.path.pen.closed_filled", lambda: project_of(tracks(bg(), [shape("path.pen", params={
        "paths": [dict(pen[0], closed=True)], "w": 300, "h": 180, "fill": True, "stroke_on": True, "stroke": 4, "fade": 30})])))

    # tf.*: placing ------------------------------------------------------------------------------------------------------------
    kinds = {"pic": lambda **kw: pic(m["photo2"], **kw), "text": lambda **kw: text(**kw), "shape": lambda **kw: shape("shape.star", **kw),
             "logo": lambda **kw: pic(m["logo"], **kw)}
    moves = {"x": anim(-0.8, 0.8), "y": anim(-0.7, 0.7), "scale": anim(0.2, 2.5), "rotation": anim(-90, 270), "opacity": anim(0.0, 1.0),
             "scale_y": anim(0.3, 2.0), "pivot_x": anim(-1.0, 1.0), "pivot_y": anim(-1.0, 1.0), "anchor_x": anim(-0.5, 0.5),
             "anchor_y": anim(-0.5, 0.5)}
    for kname, make in kinds.items():
        for prop, value in moves.items():
            t = tf(rotation=anim(0, 180)) if prop.startswith(("pivot", "anchor")) else tf()
            t[prop] = value
            if prop == "scale_y":
                t["scale_link"] = False
            yield one(f"tf.{kname}.{prop}", lambda make=make, t=t: project_of(tracks(bg(), [make(transform=copy.deepcopy(t))])))
        yield one(f"tf.{kname}.all", lambda make=make: project_of(tracks(bg(), [make(transform=tf(
            x=anim(-0.6, 0.5), y=anim(0.4, -0.5), scale=anim(0.4, 1.6), rotation=anim(0, 400), opacity=anim(0.3, 1.0)))])))
        for flip in ("flip_h", "flip_v"):
            yield one(f"tf.{kname}.{flip}", lambda make=make, flip=flip: project_of(tracks(bg(), [make(transform=tf(
                rotation=20.0, **{flip: True}))])), frames=(9,))
        for mode in ("loop", "pingpong", "linear"):
            yield one(f"tf.{kname}.extrap_{mode}", lambda make=make, mode=mode: project_of(tracks(bg(), [make(transform=tf(
                x=anim(-0.6, 0.0, dur=S, extrap=mode), rotation=anim(0, 60, dur=S // 2, extrap=mode)))])))
        yield one(f"tf.{kname}.stepped", lambda make=make: project_of(tracks(bg(), [make(transform=tf(
            x=steps(-0.6, 0.2, -0.1, 0.7), scale=steps(0.5, 1.5, 0.8), opacity=steps(1.0, 0.2, 1.0, 0.6, 1.0)))])))
        yield one(f"tf.{kname}.late_start", lambda make=make: project_of(tracks(bg(), [make(start=S, dur=2 * S, transform=tf(
            x=anim(-0.5, 0.5, dur=2 * S)))])), frames=(9, 29, 30, 45, 89, 90, 100))
    for r in (20, 80, 400):
        yield one(f"tf.pic.corners_{r}", lambda r=r: project_of(tracks(bg(), [pic(m["photo2"], corner_radius=r, transform=tf(
            scale=anim(0.8, 1.5), rotation=anim(0, 30)))])))
    yield one("tf.pic.huge_scaled_down", lambda: project_of(tracks([pic(m["huge"], transform=tf(scale=anim(0.3, 1.2), rotation=anim(0, 15)))])))
    yield one("tf.pic.many", lambda: project_of(tracks(bg(), *[[pic(m[f"photo{2 + i % 2}"], transform=tf(
        x=anim(-0.9 + 0.1 * i, 0.9 - 0.1 * i), y=-0.8 + 0.09 * i, scale=0.25, rotation=anim(0, 30 * i)))] for i in range(18)])))

    # text.* -------------------------------------------------------------------------------------------------------------------
    styles = {
        "plain": {}, "stroke": {"stroke_on": True, "stroke_color": [0.1, 0.2, 0.9], "stroke": 3.0},
        "stroke_outside": {"stroke_on": True, "stroke": 4.0, "stroke_align": "outside", "stroke_color": [0, 0, 0]},
        "no_fill": {"fill": False, "stroke_on": True, "stroke": 2.0, "stroke_color": [1, 1, 0]},
        "shadow": {"shadow_on": True, "shadow_color": [0, 0, 0, 0.8], "shadow_x": 6.0, "shadow_y": 6.0, "shadow_blur": 8.0},
        "bg": {"bg_on": True, "bg_color": [0.1, 0.1, 0.1, 0.7], "bg_pad": 12.0, "bg_radius": 10.0},
        "italic": {"italic_deg": 14}, "bold_underline": {"bold": True, "underline": True, "strike": True},
        "spaced": {"letter_spacing": 0.3, "line_spacing": 0.4}, "box": {"box_w": 300.0, "box_h": 160.0},
        "gradient": {"fill_type": "gradient", "fill_color2": [0.2, 1.0, 0.8], "fill_angle": 45.0},
        "caps": {"text_case": "upper", "small_caps": True}, "colour": {"color": [1.0, 0.3, 0.2]},
    }
    for sname, st in styles.items():
        yield one(f"text.style.{sname}", lambda st=st: project_of(tracks(bg(), [text("標題 Title\n第二行 line 2", style=st, transform=tf(
            rotation=anim(-5, 5)))])), frames=(9, 100))
    for al in ("left", "center", "right"):
        for val in ("top", "middle", "bottom"):
            yield one(f"text.align.{al}.{val}", lambda al=al, val=val: project_of(tracks(bg(), [text(
                "對齊 Align\n短\nlonger line here", style={"align": al, "valign": val, "box_w": 320.0, "box_h": 200.0, "bg_on": True,
                                                         "bg_color": [0, 0, 0, 0.4]})])), frames=(9,))
    keyed = {"size": anim(4.0, 16.0), "letter_spacing": anim(-0.05, 0.6), "line_spacing": anim(-0.2, 0.8), "italic_deg": anim(-20, 20),
             "stroke": anim(0.5, 8.0), "shadow_x": anim(-10.0, 10.0), "shadow_blur": anim(0.0, 20.0), "bg_pad": anim(0.0, 30.0),
             "bg_radius": anim(0.0, 30.0), "color": anim([1.0, 1.0, 1.0], [1.0, 0.2, 0.1]), "reveal": anim(0.0, 1.0),
             "box_w": anim(120.0, 400.0), "scale_h": anim(0.5, 1.6), "scale_v": anim(0.5, 1.6), "word_spacing": anim(0.0, 1.0),
             "baseline": anim(-0.3, 0.3), "fill_angle": anim(0.0, 180.0)}
    for f, v in keyed.items():
        st = {"stroke_on": True, "stroke_color": [0, 0, 0], "stroke": 2.0, "shadow_on": True, "bg_on": True, "bg_color": [0.2, 0.2, 0.5, 0.6],
              "fill_type": "gradient" if f == "fill_angle" else "solid", "fill_color2": [0.1, 0.9, 0.9], f: v}
        yield one(f"text.keyed.{f}", lambda st=st: project_of(tracks(bg(), [text("關鍵幀 Keys 字\nsecond 行", style=copy.deepcopy(st))])))
    for prop, v in (("pos_y", -40.0), ("scale", 40.0), ("rotation", 45.0), ("opacity", 0.0), ("tracking", 0.5), ("blur", 8.0)):
        yield one(f"text.animator.{prop}", lambda prop=prop, v=v: project_of(tracks(bg(), [text("逐字動畫 Animator", style={
            "an1_on": True, "an1_start": 0.0, "an1_end": anim(0.0, 100.0), "an1_" + prop: v})])))
    yield one("text.long", lambda: project_of(tracks(bg(), [text("很長的一段文字 " * 12, size=5.0, style={"box_w": 420.0, "align": "left"})])),
              frames=(9,))
    yield one("text.many", lambda: project_of(tracks(bg(), *[[text(f"字幕 {i} subtitle", size=4 + i % 4, transform=tf(
        x=anim(-0.5, 0.5), y=-0.85 + 0.12 * i, rotation=anim(0, 4 * i)))] for i in range(14)])))

    # blend.* ------------------------------------------------------------------------------------------------------------------
    tops = {"pic": lambda **kw: pic(m["photo1"], **kw), "spot": lambda **kw: pic(m["spot0"], **kw),
            "shape": lambda **kw: shape("shape.circle", **kw), "text": lambda **kw: text("混合 Blend", size=14.0, **kw)}
    for mode in blends + ["pass_through"]:
        for tname, make in tops.items():
            if mode == "pass_through":
                continue
            yield one(f"blend.{mode}.{tname}", lambda make=make, mode=mode: project_of(tracks(bg(), [pic(m["spot1"], transform=tf(x=-0.3))], [make(
                blend=mode, transform=tf(x=anim(-0.2, 0.2), opacity=0.8, scale=0.9))])), frames=(9, 100))
        yield one(f"blend.{mode}.group", lambda mode=mode: project_of(tracks(bg(), [group(tracks(
            [pic(m["photo2"], transform=tf(x=-0.3, scale=0.8))], [pic(m["spot0"], blend="multiply", transform=tf(x=0.1))],
            [shape("shape.heart", transform=tf(x=0.4, opacity=0.7))]), blend=mode, transform=tf(rotation=anim(0, 20), opacity=0.9))])),
            frames=(9, 100))
        if mode != "pass_through":
            def comp(mode=mode):
                p = project_of(tracks(bg(), [pic(m["photo2"], id="a", transform=tf(x=-0.2))], [pic(m["spot0"], id="b", transform=tf(x=0.2))]))
                compound_of(p, ["a", "b"], blend=mode)
                return p
            yield one(f"blend.{mode}.compound", comp, frames=(9, 100))
            yield one(f"blend.{mode}.inside_normal_group", lambda mode=mode: project_of(tracks(bg(), [group(tracks(
                [pic(m["photo2"], transform=tf(x=-0.2))], [pic(m["spot1"], blend=mode, transform=tf(x=0.1, opacity=0.8))]))])), frames=(9,))
            yield one(f"blend.{mode}.inside_through_group", lambda mode=mode: project_of(tracks(bg(), [group(tracks(
                [pic(m["photo2"], transform=tf(x=-0.2, opacity=0.6))], [pic(m["spot1"], blend=mode, transform=tf(x=0.1))]),
                blend="pass_through")])), frames=(9,))
            yield one(f"blend.{mode}.inside_faded_through_group", lambda mode=mode: project_of(tracks(bg(), [group(tracks(
                [pic(m["spot1"], blend=mode, transform=tf(x=0.1))], [shape("shape.star", blend=mode, transform=tf(x=-0.3))]),
                blend="pass_through", transform=tf(opacity=anim(0.2, 0.9)))])), frames=(9, 100))
            yield one(f"blend.{mode}.stack", lambda mode=mode: project_of(tracks(bg(), *[[pic(m[("spot0", "spot1", "photo2", "logo")[i % 4]],
                blend=mode, transform=tf(x=-0.6 + 0.3 * i, y=0.2 * (i % 2), opacity=0.7 + 0.05 * i))] for i in range(5)])), frames=(9,))
    yield one("blend.mixed.every_mode", lambda: project_of(tracks(bg(), *[[pic(m[("spot0", "spot1", "photo2", "photo3")[i % 4]], blend=b,
        transform=tf(x=-0.85 + 0.14 * i, y=0.3 * ((i % 3) - 1), scale=0.5, rotation=anim(0, 10 * i)))] for i, b in enumerate(blends)])))
    yield one("blend.nested.groups", lambda: project_of(tracks(bg(), [group(tracks(
        [pic(m["photo2"], transform=tf(x=-0.3))],
        [group(tracks([pic(m["spot0"], blend="screen")], [pic(m["spot1"], blend="difference", transform=tf(x=0.2))]), blend="overlay")],
        [group(tracks([shape("shape.circle", blend="multiply")], [text("巢狀 Nested", blend="add")]), blend="pass_through",
               transform=tf(x=0.3, opacity=0.8))]), blend="hard_light", transform=tf(scale=anim(0.8, 1.2)))])))

    # mask.* -------------------------------------------------------------------------------------------------------------------
    for kind in ("line", "mirror", "circle", "rectangle"):
        for inv in (False, True):
            for feather in (0.0, 0.4):
                mk = {"kind": kind, "invert": inv, "cx": anim(-0.3, 0.3), "cy": 0.1, "w": anim(0.3, 0.8), "h": 0.5,
                      "rotation": anim(0, 90), "feather": feather}
                yield one(f"mask.{kind}.{'inv' if inv else 'in'}.f{int(feather * 10)}", lambda mk=mk: project_of(tracks(
                    bg(), [pic(m["photo1"], mask=copy.deepcopy(mk), transform=tf(rotation=anim(0, 20)))])), frames=(9, 100))
        yield one(f"mask.{kind}.on_text", lambda kind=kind: project_of(tracks(bg(), [text("遮罩 MASK", size=18.0, mask={
            "kind": kind, "invert": False, "cx": 0.0, "cy": 0.0, "w": 0.5, "h": 0.5, "rotation": 30.0, "feather": 0.2})])), frames=(9,))
        yield one(f"mask.{kind}.on_group", lambda kind=kind: project_of(tracks(bg(), [group(tracks(
            [pic(m["photo1"])], [pic(m["spot0"], blend="screen")]), mask={"kind": kind, "invert": False, "cx": 0.1, "cy": 0.0, "w": 0.6,
                                                                         "h": 0.6, "rotation": 10.0, "feather": 0.3})])), frames=(9,))

    def comp_mask(invert=False, blend="normal"):
        p = project_of(tracks(bg(), [pic(m["photo1"], id="top", blend=blend)], [shape("shape.star", id="m1", transform=tf(
            scale=anim(0.5, 2.0), rotation=anim(0, 120)))], [text("遮罩", id="m2", size=20.0, transform=tf(x=0.3))]))
        c = compound_of(p, ["m1", "m2"])
        kid = c["compound_id"]
        c["transform"]["opacity"] = 0.0                      # (the compound stays in the project: only its use as a mask shows)
        edit.set_mask(p, "top", "compound")
        edit.set_mask_compound(p, "top", kid, p["compounds"][kid])
        if invert:
            edit.set_mask_invert(p, "top", True)
        return project.link(p)
    yield one("mask.compound", comp_mask)
    yield one("mask.compound.inverted", lambda: comp_mask(True))
    yield one("mask.compound.blend", lambda: comp_mask(False, "difference"))
    for on, show, inv, body in ((True, False, False, True), (True, True, False, True), (True, False, True, True), (True, True, False, False)):
        def matte(on=on, show=show, inv=inv, body=body):
            p = project_of(tracks(bg(), [group(tracks([shape("shape.circle", params={"w": 200, "h": 200})],
                                                      [pic(m["photo1"], transform=tf(x=anim(-0.3, 0.3)))],
                                                      [pic(m["spot0"], blend="screen", transform=tf(x=0.2))]), id="g")]))
            edit.set_group_matte(p, "g", on=on, show=show, invert=inv, body=body)
            return project.link(p)
        yield one(f"mask.group_matte.{'show' if show else 'hide'}.{'inv' if inv else 'in'}.{'body' if body else 'nobody'}", matte, frames=(9, 100))

    # fx.*: every built-in effect ----------------------------------------------------------------------------------------------
    refs = fx.builtin_refs()

    def small(**kw):
        kw.setdefault("transform", tf(x=anim(-0.3, 0.3), scale=0.9, rotation=15.0))
        return pic(m["photo2"], **kw)

    for ref in refs:
        short = ref.split(":", 1)[1].replace("/", "_")
        for ov in ("auto", 0, 50):
            def with_ov(ref=ref, ov=ov):
                e = effect(ref)
                if ov != "auto":
                    e["overscan"] = ov
                return project_of(tracks(bg(), [small(effects=[e])]))
            yield one(f"fx.{short}.overscan_{ov}", with_ov)
        yield one(f"fx.{short}.full", lambda ref=ref: project_of(tracks([pic(m["photo0"], effects=[effect(ref)])])), frames=(9, 100))
        yield one(f"fx.{short}.on_text", lambda ref=ref: project_of(tracks(bg(), [text("效果 Effect", size=14.0, effects=[effect(ref)],
                  transform=tf(rotation=anim(-10, 10)))])), frames=(9, 100))
        yield one(f"fx.{short}.on_shape", lambda ref=ref: project_of(tracks(bg(), [shape("shape.star", effects=[effect(ref)], transform=tf(
                  scale=anim(0.6, 1.3)))])), frames=(9, 100))
        yield one(f"fx.{short}.blend_opacity_mask", lambda ref=ref: project_of(tracks(bg(), [small(effects=[effect(ref)], blend="screen", mask={
            "kind": "circle", "invert": False, "cx": 0.0, "cy": 0.0, "w": 0.7, "h": 0.7, "rotation": 0.0, "feather": 0.3},
            transform=tf(opacity=0.7, scale=1.1))])), frames=(45,))
        nums = [q for q in fx.get(ref).params if q.type in ("float", "int") and q.hi > q.lo]
        if nums:
            q = nums[0]
            lo, hi = max(q.lo, min(float(q.default) * 0.2, float(q.default) - 1)), min(q.hi, max(float(q.default) * 3, float(q.default) + 1))
            yield one(f"fx.{short}.keyed_{q.name}", lambda ref=ref, q=q, lo=lo, hi=hi: project_of(tracks(bg(), [small(effects=[effect(
                ref, **{q.name: anim(lo, hi)})])])))

        def backdrop(ref=ref):
            p = project_of(tracks(bg(), [pic(m["spot1"], transform=tf(x=-0.3))], [shape("shape.circle", id="s", params={"w": 180, "h": 180},
                                                                                       effects=[effect(ref)], transform=tf(x=anim(-0.3, 0.3)))]))
            edit.set_backdrop(p, "s", on=True)
            return p
        yield one(f"fx.{short}.backdrop", backdrop, frames=(9, 100))

        def filter_clip(ref=ref):
            p = project_of(tracks(bg(), [pic(m["spot0"], transform=tf(x=anim(-0.4, 0.4)))]))
            edit.add_filter_clip(p, ref, S // 2, 3 * S)
            return project.link(p)
        yield one(f"fx.{short}.effect_clip", filter_clip, frames=(9, 45, 100))
        yield one(f"fx.{short}.on_group", lambda ref=ref: project_of(tracks(bg(), [group(tracks(
            [pic(m["photo2"], transform=tf(x=-0.2, scale=0.7))], [pic(m["spot0"], blend="screen", transform=tf(x=0.2))]),
            effects=[effect(ref)], transform=tf(rotation=anim(0, 15), scale=0.9))])), frames=(45,))
    yield one("fx.stack.six", lambda: project_of(tracks(bg(), [small(effects=[effect(r) for r in (
        "builtin:glow", "builtin:blur", "builtin:color_adjust", "builtin:vignette", "builtin:rgb_shift", "builtin:channel_multiply")])])))
    yield one("fx.stack.overscan_mixed", lambda: project_of(tracks(bg(), [small(effects=[
        dict(effect("builtin:blur", radius=25.0), overscan=50), dict(effect("builtin:glow"), overscan=0), effect("builtin:wave")])])))
    yield one("fx.motion_blur", lambda: project_of(tracks(bg(), *[[pic(m["photo2"], transform=tf(x=anim(-1, 1), y=-0.5 + 0.5 * i, scale=0.4,
              rotation=anim(0, 200)), effects=[effect(project.MOTION_BLUR_FILTER, shutter=180.0, samples=6)])] for i in range(3)])))
    yield one("fx.effect_mask", lambda: project_of(tracks([pic(m["photo0"], effects=[dict(effect("builtin:blur", radius=20.0), mask={
        "kind": "circle", "invert": False, "cx": anim(-0.4, 0.4), "cy": 0.0, "w": 0.5, "h": 0.5, "rotation": 0.0, "feather": 0.3})])])))

    # node.*: every node of the menu, node effects under blends ---------------------------------------------------------------
    sys.path.insert(0, os.path.join(REPO, "tests"))
    try:
        import test_every_node as ten
    except Exception:                                        # (the tests are not there: an installed copy)
        ten = None
    if ten is not None:
        ten.W, ten.H, ten.US = W, H, S
        helper = ten.Nodes()
        helper.pic = m["photo0"]

        def node_case(node):
            root, e, nid = helper.build(node)
            helper.first_shown(root, e, nid)
            root["duration_us"] = DUR
            return project.link(root)
        for label, node in ten.vfx_nodes():
            yield one("node." + label.strip("/").replace("/", ".").replace(" ", "_").replace(":", "_"), lambda node=node: node_case(node), frames=(15, 60))

        def graph(nodes, links, **params):
            g = {"nodes": {"input": {"type": "input", "x": 0.0, "y": 0.0}, "output": {"type": "output", "x": 900.0, "y": 0.0}}, "links": []}
            for k, (nid, ref) in enumerate(nodes.items()):
                g["nodes"][nid] = {"type": "filter", "ref": ref, "x": 200.0 + 150 * k, "y": 0.0}
            for f, t, socket, out in links:
                link = {"from": f, "to": t, "socket": socket}
                if out:
                    link["out"] = out
                g["links"].append(link)
            return {"id": _id("e"), "filter": fx.GRAPH, "enabled": True, "params": params, "graph": g}
        chains = {
            "blur": ({"n": "builtin:blur"}, [("input", "n", "src", None), ("n", "output", "src", None)], {"n.radius": 12.0}),
            "glare": ({"n": "builtin:blender_glare"}, [("input", "n", "src", None), ("n", "output", "src", "image")], {"n.type": "Bloom", "n.threshold": 0.5}),
            "lens": ({"n": "builtin:blender_lens_distortion"}, [("input", "n", "src", None), ("n", "output", "src", None)], {"n.distortion": -0.2, "n.dispersion": 0.05}),
            "noise_mix": ({"noise": "builtin:nodes/tex_noise", "mix": "builtin:nodes/mix"},
                          [("input", "mix", "src", None), ("noise", "mix", "b", None), ("mix", "output", "src", None)], {"mix.fac": 0.5}),
            "chain": ({"exp": "builtin:nodes/exposure", "hsv": "builtin:nodes/hue_sat_value", "blur": "builtin:blur", "bloom": "builtin:blender_glare"},
                      [("input", "exp", "src", None), ("exp", "hsv", "src", None), ("hsv", "blur", "src", None), ("blur", "bloom", "src", None),
                       ("bloom", "output", "src", "image")], {"exp.exposure": 0.4, "blur.radius": 4.0}),
        }
        for cname, (nodes, links, params) in chains.items():
            for mode in blends:
                yield one(f"node.blend.{cname}.{mode}", lambda nodes=nodes, links=links, params=params, mode=mode: project_of(tracks(
                    bg(), [pic(m["spot1"], transform=tf(x=-0.3))], [pic(m["photo2"], blend=mode, effects=[graph(nodes, links, **params)],
                                                                       transform=tf(x=anim(-0.2, 0.2), opacity=0.85, rotation=10.0))])), frames=(9, 100))
            for ov in (0, 50):
                yield one(f"node.overscan.{cname}.{ov}", lambda nodes=nodes, links=links, params=params, ov=ov: project_of(tracks(
                    bg(), [pic(m["photo2"], effects=[dict(graph(nodes, links, **params), overscan=ov)],
                               transform=tf(x=anim(-0.3, 0.3), scale=0.8, rotation=15.0))])), frames=(9, 100))
            yield one(f"node.on_group.{cname}", lambda nodes=nodes, links=links, params=params: project_of(tracks(bg(), [group(tracks(
                [pic(m["photo2"], transform=tf(x=-0.2))], [text("節點 Node", blend="add")]), effects=[graph(nodes, links, **params)],
                blend="screen")])), frames=(45,))
            yield one(f"node.on_text.{cname}", lambda nodes=nodes, links=links, params=params: project_of(tracks(bg(), [text(
                "節點效果", size=16.0, effects=[graph(nodes, links, **params)], transform=tf(rotation=anim(-8, 8)))])), frames=(9, 100))

            def backdrop_node(nodes=nodes, links=links, params=params):
                p = project_of(tracks(bg(), [shape("shape.circle", id="s", params={"w": 200, "h": 200}, effects=[graph(nodes, links, **params)],
                                                   transform=tf(x=anim(-0.3, 0.3)))]))
                edit.set_backdrop(p, "s", on=True)
                return p
            yield one(f"node.backdrop.{cname}", backdrop_node, frames=(9, 100))
        mix = fx.get("builtin:nodes/mix")
        for q in mix.params:
            if q.type == "menu":
                for item in q.items:
                    v = item if isinstance(item, str) else item[0]
                    yield one(f"node.mix.{q.name}.{v}", lambda q=q, v=v: project_of(tracks(bg(), [pic(m["photo2"], effects=[graph(
                        {"noise": "builtin:nodes/tex_noise", "mix": "builtin:nodes/mix"},
                        [("input", "mix", "src", None), ("noise", "mix", "b", None), ("mix", "output", "src", None)],
                        **{"mix.fac": 0.6, "mix." + q.name: v})])])), frames=(9,))

    # group.* ------------------------------------------------------------------------------------------------------------------
    def nested(depth, blend="normal"):
        inner = tracks([pic(m["photo2"], transform=tf(scale=0.6, x=anim(-0.2, 0.2)))], [shape("shape.heart", transform=tf(x=0.3, opacity=0.8))])
        for d in range(depth):
            inner = tracks([group(inner, blend=blend, transform=tf(scale=0.9, rotation=anim(0, 20 * (d + 1)), x=0.05 * d))],
                           [text(f"層 {d}", size=6.0, transform=tf(y=-0.6 + 0.2 * d))])
        return project_of(tracks(bg()) + inner)
    for depth in (1, 2, 4):
        yield one(f"group.nested.{depth}", lambda depth=depth: nested(depth))
        yield one(f"group.nested_through.{depth}", lambda depth=depth: nested(depth, "pass_through"))
    yield one("group.plain_aligned", lambda: project_of(tracks(bg(), [group(tracks(
        [pic(m["spot0"], transform=tf(x=-0.2))], [pic(m["spot1"], transform=tf(x=0.1))], [pic(m["logo"], transform=tf(opacity=0.6))]))])))
    yield one("group.plain_moved_half_px", lambda: project_of(tracks(bg(), [group(tracks(
        [pic(m["spot0"], transform=tf(x=-0.2))], [pic(m["spot1"], transform=tf(x=0.1))]), transform=tf(x=0.00210, y=0.0037))])), frames=(9,))
    yield one("group.faded", lambda: project_of(tracks(bg(), [group(tracks([pic(m["photo2"])], [pic(m["spot0"], transform=tf(x=0.2))]),
                                                                    transform=tf(opacity=anim(0.1, 0.9), scale=anim(0.8, 1.3)))])))

    def compound_case(static=False, **kw):
        p = project_of(tracks(bg(), [pic(m["photo2"], id="a", transform=tf(x=anim(-0.4, 0.2)))], [text("複合", id="b", size=14.0)],
                              [pic(m["spot0"], id="c", blend="screen", transform=tf(x=0.3))]))
        compound_of(p, ["a", "b", "c"], static=static, **kw)
        return p
    yield one("group.compound.plain", compound_case)
    yield one("group.compound.static", lambda: compound_case(True))
    yield one("group.compound.moved", lambda: compound_case(transform=tf(x=anim(-0.3, 0.3), scale=anim(0.5, 1.2), rotation=anim(0, 40), opacity=0.8)))
    yield one("group.compound.blend_mask", lambda: compound_case(blend="overlay", mask={
        "kind": "rectangle", "invert": False, "cx": 0.0, "cy": 0.0, "w": 0.7, "h": 0.6, "rotation": 20.0, "feather": 0.2}))
    yield one("group.compound.effects", lambda: compound_case(effects=[effect("builtin:blur", radius=6.0), effect("builtin:glow")]))
    yield one("group.compound.twice", lambda: (lambda p: (p["tracks"].append({"id": _id("t"), "kind": "video", "name": "again", "clips": [dict(
        copy.deepcopy(project.unlinked(next(c for t in p["tracks"] for c in t["clips"] if c.get("compound_id")))), id=_id(),
        transform=tf(x=0.4, y=0.4, scale=0.4))]}), project.link(p))[1])(compound_case()))
    yield one("group.camera", lambda: project_of(tracks(bg(), [group(tracks(
        [pic(m["photo2"], transform=tf(x=-0.3, z=-200.0))], [pic(m["spot0"], transform=tf(x=0.2, z=150.0))], [text("3D", transform=tf(z=0.0))]),
        camera={"on": True, "x": anim(-200.0, 200.0), "y": 0.0, "z": -800.0})])))

    # trans.* ------------------------------------------------------------------------------------------------------------------
    for key in transitions.BUILTINS:
        def trans(key=key):
            a, b = pic(m["photo0"], dur=2 * S), pic(m["photo1"], start=2 * S, dur=2 * S)
            p = project_of(tracks([a, b]))
            edit.add_transition(p, b["id"], transitions.BUILTIN + key, S)
            transitions.settle(p)
            return p
        yield one(f"trans.{key}", trans, frames=(40, 50, 60, 70, 80))

    # big.*: at 1920 x 1080 ----------------------------------------------------------------------------------------------------
    def big_of(trs):
        return project_of(trs, BIG)
    yield one("big.pictures_blends", lambda: big_of(tracks([pic(m["wide"])], *[[pic(m[("spot0", "spot1", "photo3", "logo")[i % 4]], blend=b,
        transform=tf(x=-0.85 + 0.14 * i, y=0.3 * ((i % 3) - 1), scale=anim(1.0, 2.0), rotation=anim(0, 10 * i)))] for i, b in enumerate(blends)])),
        frames=(9, 100), size=BIG)
    yield one("big.groups_plain", lambda: big_of(tracks([pic(m["wide"])], *[[group(tracks(
        [pic(m["spot0"], transform=tf(x=-0.5 + 0.1 * i, scale=2.0))], [pic(m["logo"], transform=tf(x=-0.4 + 0.1 * i, opacity=0.7))]))]
        for i in range(8)])), frames=(9,), size=BIG)
    yield one("big.through_faded_blends", lambda: big_of(tracks([pic(m["wide"])], [group(tracks(
        *[[pic(m["spot1"], blend=b, transform=tf(x=-0.6 + 0.2 * i, scale=3.0))] for i, b in enumerate(("overlay", "difference", "screen", "multiply", "add"))]),
        blend="pass_through", transform=tf(opacity=anim(0.3, 0.9)))])), frames=(9, 100), size=BIG)
    for ref in ("builtin:blur", "builtin:glow", "builtin:wave", "builtin:rgb_shift", "builtin:channel_multiply", "builtin:blender_glare"):
        short = ref.split(":", 1)[1]
        for ov in ("auto", 0, 50):
            def big_fx(ref=ref, ov=ov):
                e = effect(ref)
                if ov != "auto":
                    e["overscan"] = ov
                return big_of(tracks([pic(m["wide"])], [pic(m["photo3"], effects=[e], transform=tf(x=anim(-0.4, 0.4), scale=2.0, rotation=12.0))]))
            yield one(f"big.fx.{short}.overscan_{ov}", big_fx, frames=(9, 100), size=BIG)
    yield one("big.text_shapes", lambda: big_of(tracks([pic(m["wide"])], *[[shape(k, transform=tf(x=-0.8 + 0.2 * i, y=0.4, scale=1.5,
              rotation=anim(0, 90)))] for i, k in enumerate(("shape.star", "shape.heart", "shape.ring", "shape.grid", "shape.arrow"))],
              [text("大畫面 1080p Text", size=12.0, style={"stroke_on": True, "stroke": 3.0, "stroke_color": [0, 0, 0], "shadow_on": True},
                    transform=tf(y=-0.4, scale=anim(0.8, 1.4)))])), frames=(9, 100), size=BIG)


# -- render / compare ----------------------------------------------------------------------------------------------------------
def steady(obj, seen=None):
    """Every "seed" in a project set to one number: a new effect draws its seed at random, and the same case must be the
    same picture in every run."""
    seen = set() if seen is None else seen
    if id(obj) in seen:
        return
    seen.add(id(obj))
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str) and (k == "seed" or k.endswith(".seed") or k.endswith("_seed")) and isinstance(v, (int, float)) \
                    and not isinstance(v, bool):
                obj[k] = 7.0 if isinstance(v, float) else 7
            else:
                steady(v, seen)
    elif isinstance(obj, list):
        for v in obj:
            steady(v, seen)


def safe(name):
    return "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in name)[:150]


def wanted(name, only):
    return not only or any(w in name for w in only)


def cmd_list(a):
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])   # noqa: F841
    m = make_media(a.media)
    n = frames = 0
    by = {}
    for name, _build, fr, _size in cases(m):
        if wanted(name, a.only):
            n += 1
            frames += len(fr)
            by[name.split(".")[0]] = by.get(name.split(".")[0], 0) + 1
            if a.names:
                print(name)
    print(f"{n} cases, {frames} frames:", ", ".join(f"{k} {v}" for k, v in by.items()))


def cmd_render(a):
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])   # noqa: F841
    from kiasecut import glrender, videoreader
    os.makedirs(a.out, exist_ok=True)
    m = make_media(a.media)
    videoreader.ENGINE = False
    r = glrender.make(lambda *x: None)
    if not isinstance(r, glrender.GLRenderer):
        raise SystemExit("no OpenGL renderer here")
    r.cache_dir = os.path.join(a.media, "cache")
    os.makedirs(r.cache_dir, exist_ok=True)
    manifest_path = os.path.join(a.out, "manifest.json")
    manifest = json.load(open(manifest_path, encoding="utf-8")) if a.resume and os.path.exists(manifest_path) else {}
    began = time.perf_counter()
    done = 0
    for name, build, frames, size in cases(m):
        if not wanted(name, a.only) or name in manifest:
            continue
        entry = {"frames": [], "errors": [], "size": list(size)}
        _ids[0] = 0                                          # (the same ids whichever cases were drawn before)
        try:
            view = build()
            steady(view)
            view = dict(view)
            view["play_fps"], view["editing"] = view["fps"], False
            if not a.plain:
                view["shared_copy"] = True
            del r.errors[:]
            for f in frames:
                img = r.render(view, f, *size)
                fn = f"{safe(name)}__f{f:03d}.png"
                img.save(os.path.join(a.out, fn))
                entry["frames"].append(fn)
            entry["errors"] = sorted(set(str(e) for e in r.errors))
        except Exception as exc:                             # (a case that cannot be built or drawn: said, and it must stay so)
            entry["failed"] = f"{type(exc).__name__}: {exc}"
            if a.verbose:
                traceback.print_exc()
        manifest[name] = entry
        done += 1
        if done % 100 == 0:
            with open(manifest_path, "w", encoding="utf-8") as fh:
                json.dump(manifest, fh, ensure_ascii=False, indent=0)
            print(f"  {done} cases, {time.perf_counter() - began:.0f} s", flush=True)
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=0)
    failed = [k for k, v in manifest.items() if v.get("failed")]
    errs = [k for k, v in manifest.items() if v.get("errors")]
    print(f"{len(manifest)} cases in {a.out} ({time.perf_counter() - began:.0f} s); {len(failed)} could not be built or drawn, "
          f"{len(errs)} drew with errors said by the renderer")
    for k in failed[:15]:
        print("   failed:", k, "-", manifest[k]["failed"][:150])


def cmd_compare(a):
    import numpy as np
    from PIL import Image
    ma = json.load(open(os.path.join(a.a, "manifest.json"), encoding="utf-8"))
    mb = json.load(open(os.path.join(a.b, "manifest.json"), encoding="utf-8"))
    same = near = 0
    differ, other = [], []
    for name in sorted(set(ma) | set(mb)):
        if not wanted(name, a.only):
            continue
        x, y = ma.get(name), mb.get(name)
        if x is None or y is None:
            other.append((name, "only in " + ("A" if y is None else "B")))
            continue
        if x.get("failed") != y.get("failed"):
            other.append((name, f"failed: {x.get('failed')} / {y.get('failed')}"))
            continue
        if x.get("errors") != y.get("errors"):
            other.append((name, f"errors: {x.get('errors')} / {y.get('errors')}"))
        worst = (0, 0.0, None)
        for fa, fb in zip(x["frames"], y["frames"]):
            pa = np.asarray(Image.open(os.path.join(a.a, fa)).convert("RGBA"), np.int16)
            pb = np.asarray(Image.open(os.path.join(a.b, fb)).convert("RGBA"), np.int16)
            if pa.shape != pb.shape:
                worst = (999, 100.0, fa)
                break
            d = np.abs(pa - pb).max(axis=2)
            mx = int(d.max())
            share = float((d > a.tol).mean() * 100)
            if (mx, share) > worst[:2]:
                worst = (mx, share, fa)
        if worst[0] == 0:
            same += 1
        elif worst[0] <= a.tol or worst[1] == 0.0:
            near += 1
        else:
            differ.append((worst[1], worst[0], name, worst[2]))
    differ.sort(reverse=True)
    print(f"{same} cases the same pixel for pixel, {near} within {a.tol} levels of 255, {len(differ)} differ more, {len(other)} other")
    for share, mx, name, frame in differ[:a.show]:
        print(f"   {share:7.3f} % of pixels off by more than {a.tol} (most: {mx})  {name}  [{frame}]")
    for name, why in other[:a.show]:
        print(f"   {name}: {why[:200]}")
    if a.sheets and differ:
        os.makedirs(a.sheets, exist_ok=True)
        for share, mx, name, frame in differ[:a.show]:
            pa = Image.open(os.path.join(a.a, frame)).convert("RGB")
            pb = Image.open(os.path.join(a.b, frame)).convert("RGB")
            d = np.abs(np.asarray(pa, np.int16) - np.asarray(pb, np.int16)).max(axis=2)
            dm = Image.fromarray(np.clip(d * 16, 0, 255).astype(np.uint8)).convert("RGB")
            w, h = pa.size
            sheet = Image.new("RGB", (w * 3, h))
            for i, im in enumerate((pa, pb, dm)):
                sheet.paste(im, (i * w, 0))
            sheet.save(os.path.join(a.sheets, safe(name) + ".png"))
        print("sheets (A | B | difference x 16) in", a.sheets)
    return 1 if differ or other else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--media", default=os.path.join(os.path.expanduser("~"), ".cache", "kiasecut-rendercases"),
                    help="where the pictures the cases use are made (once) and the renderer's cache goes")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list")
    p.add_argument("--only", nargs="*", default=[])
    p.add_argument("--names", action="store_true")
    p = sub.add_parser("render")
    p.add_argument("out")
    p.add_argument("--only", nargs="*", default=[])
    p.add_argument("--plain", action="store_true")
    p.add_argument("--resume", action="store_true", help="keep the cases OUT's manifest already has")
    p.add_argument("--verbose", action="store_true")
    p = sub.add_parser("compare")
    p.add_argument("a")
    p.add_argument("b")
    p.add_argument("--only", nargs="*", default=[])
    p.add_argument("--tol", type=int, default=0)
    p.add_argument("--show", type=int, default=40)
    p.add_argument("--sheets")
    a = ap.parse_args()
    if a.cmd == "list":
        cmd_list(a)
    elif a.cmd == "render":
        cmd_render(a)
    else:
        sys.exit(cmd_compare(a))


if __name__ == "__main__":
    main()
