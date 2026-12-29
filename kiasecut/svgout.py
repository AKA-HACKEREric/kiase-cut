"""匯出 SVG: one moment of a level (a still clip's picture) as an SVG document that stays a vector wherever SVG can draw it.

svg_text(view, t_us) goes through the level as render.py draws it, each clip an element of its own (a <g> with the clip's name, its
place, opacity, blend mode and mask), groups and compounds as groups of theirs:

    built-in shapes     their own SVG (assets.svg: what the renderer draws them from)
    texts               the outlines of their letters, or - outlines False - words that can still be edited (<text>)
    boolean groups      the one path they make
    SVG pictures        what is in the file
    masks               a hard-edged shape: a <mask> of that shape (Qt's SVG reader, so KiaseCut itself, has no clip paths)

What SVG has nothing for - a photo, a video's picture, effects, soft or picture masks, a camera, particles... - is drawn by the
renderer as it is on the canvas and put in as a picture, that clip alone; so is what a text is decorated with that has no outline.
What works on all that is under it (an effect clip, 套用至背景, the blend mode 加亮) makes one picture of its level up to itself.
Each is told: svg_text returns (the text, [(clip name, why)]); a photo is no news and is not in the list.

The writing (path_d, inner_svg, png_uri...) is shared with KiaseDesign's vectorout.py."""
import base64
import math
import re
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

import numpy as np
from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QPainterPath, QTransform

from . import assets, camera, components, curves, dashes, lights, project, propexpr, rack, render, svgimage, textlayout, textvars, transitions, upright, vector
from .i18n import tr

US = 1_000_000
PICTURE_PX = 64_000_000         # what one picture in the file may be at most (pixels)
# the blend modes CSS (and SVG with it) has; 加亮 (add) is not one every program knows
BLENDS = {"multiply": "multiply", "screen": "screen", "overlay": "overlay", "darken": "darken", "lighten": "lighten",
          "color_dodge": "color-dodge", "color_burn": "color-burn", "hard_light": "hard-light", "soft_light": "soft-light",
          "difference": "difference", "exclusion": "exclusion"}
HEAD = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'


# -- writing -----------------------------------------------------------------------------------------------------------
def num(v, digits=3):
    return (f"{v:.{digits}f}".rstrip("0").rstrip(".") or "0") if abs(v) >= 0.5 * 10 ** -digits else "0"


def matrix(xf):
    """The transform attribute's value of QTransform xf."""
    return "matrix({})".format(" ".join([num(v, 6) for v in (xf.m11(), xf.m12(), xf.m21(), xf.m22())] + [num(xf.dx()), num(xf.dy())]))


def path_d(path):
    """A QPainterPath as SVG path data."""
    out, i, n = [], 0, path.elementCount()
    while i < n:
        e = path.elementAt(i)
        if e.type == QPainterPath.MoveToElement:
            out.append(f"M{num(e.x)} {num(e.y)}")
        elif e.type == QPainterPath.LineToElement:
            out.append(f"L{num(e.x)} {num(e.y)}")
        elif e.type == QPainterPath.CurveToElement and i + 2 < n:
            a, b = path.elementAt(i + 1), path.elementAt(i + 2)
            out.append(f"C{num(e.x)} {num(e.y)} {num(a.x)} {num(a.y)} {num(b.x)} {num(b.y)}")
            i += 2
        i += 1
    return "".join(out)


def png_uri(img):
    """A QImage as a data URI (PNG)."""
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(bytes(buf.data())).decode("ascii")


def renamed_ids(body, n):
    """The SVG elements body with the ids in it, and what names them, made its own (n: a number of the item, so the gradients of
    two never meet)."""
    body = re.sub(r'(?<![\w-])id="([^"]+)"', lambda g: f'id="k{n}-{g.group(1)}"', body)
    body = re.sub(r"url\((['\"]?|&quot;|&apos;)#([^)'\"&]+)\1\)", lambda g: f"url(#k{n}-{g.group(2)})", body)
    return re.sub(r'href="#([^"]+)"', lambda g: f'href="#k{n}-{g.group(1)}"', body)


def inner_svg(text, rect, n):
    """An asset's SVG document as a group placed in rect: its viewBox mapped there (nested <svg> elements are not SVG Tiny:
    Qt skips them), its ids made its own (renamed_ids)."""
    _head, _, rest = text.partition("<svg")
    attrs, _, body = rest.partition(">")
    body = body.rsplit("</svg>", 1)[0]
    m = re.search(r'viewBox="([^"]*)"', attrs)
    vx, vy, vw, vh = [float(x) for x in m.group(1).replace(",", " ").split()] if m else (0.0, 0.0, rect.width(), rect.height())
    tf = f"translate({num(rect.x())} {num(rect.y())}) scale({num(rect.width() / (vw or 1), 6)} {num(rect.height() / (vh or 1), 6)}) " \
         f"translate({num(-vx)} {num(-vy)})"
    return f'<g transform="{tf}">{renamed_ids(body, n)}</g>'


def ink_box(img):
    """(x, y, w, h) round what is not see-through in img, or None."""
    a = render.image_to_array(img)
    alpha = a[..., 3] if a.ndim == 3 and a.shape[2] == 4 else None
    if alpha is None:
        return 0, 0, img.width(), img.height()
    xs, ys = np.flatnonzero(alpha.any(axis=0)), np.flatnonzero(alpha.any(axis=1))
    if not len(xs):
        return None
    return int(xs[0]), int(ys[0]), int(xs[-1] - xs[0]) + 1, int(ys[-1] - ys[0]) + 1


def window_in(window, c, place, W, H):
    """What the renderer draws of the inside of group or compound clip c, in the px of its level (W x H), when it draws window (a
    QRectF) of the level c is on - place: a QTransform from the inside to that level -, or None: nothing of it. An effect's lengths
    go by the height of the picture it works on, so one drawn alone has to be drawn in the picture it is drawn in there."""
    whole = QRectF(0, 0, W, H)
    if project.is_static(c) and not project.static_live(c):
        return whole                                    # (a still: all of it, once)
    back, ok = place.inverted()
    if not ok:
        return None
    seen = back.mapRect(window)
    if c["type"] == "compound":
        seen = seen.intersected(whole)
    return seen if seen.width() > 0 and seen.height() > 0 else None


def draw_part(renderer, view, t_us, window, px):
    """(QImage, where it goes) of what view shows at t_us inside window (a QRectF in its px), drawn at px per px of it and cut to
    what is not clear; None when nothing is."""
    W, H = view["width"], view["height"]
    px = min(px, math.sqrt(PICTURE_PX / max(window.width() * window.height(), 1e-9)))
    x0, y0, x1, y1 = window.left() / W, window.top() / H, window.right() / W, window.bottom() / H
    whole = max(abs(x0), abs(y0), abs(x1 - 1), abs(y1 - 1)) < 1e-9
    # (own_frame: what is in window is drawn in a picture of its own there, too - not a part of the canvas's)
    img = renderer.render(dict(view, own_frame=True), round(t_us * view["fps"] / US), max(1, round(W * px)), max(1, round(H * px)), alpha=True,
                          region=None if whole else (x0, y0, x1, y1))
    box = ink_box(img)
    if box is None:
        return None
    kx, ky = window.width() / img.width(), window.height() / img.height()
    return img.copy(*box), QRectF(window.x() + box[0] * kx, window.y() + box[1] * ky, box[2] * kx, box[3] * ky)


def write(path, text):
    """An SVG file of text, written whole or not at all."""
    import os
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


# -- the document ------------------------------------------------------------------------------------------------------
class NoVector(Exception):
    """A clip SVG has nothing for: str() says why ("" when that is no news)."""


class _Below(Exception):
    """A clip that works on what is under it: str() says how."""


def _paint_attr(prop, rgba):
    """fill="#rrggbb" fill-opacity=... of a colour (0 - 255 RGBA)."""
    return f'{prop}="#{rgba[0]:02x}{rgba[1]:02x}{rgba[2]:02x}"' + (f' {prop}-opacity="{num(rgba[3] / 255)}"' if rgba[3] < 255 else "")


class _Writer:
    def __init__(self, view, renderer, scale, outlines, t_us):
        self.view, self.renderer, self.scale, self.outlines = view, renderer, scale, outlines
        self.fps = view["fps"]
        self.shown_on = renderer.level   # (which tracks a 參考 track shows on)
        self.names = rack.values(view, t_us)
        self.page = QRectF(0, 0, view["width"], view["height"])
        self.window = self.page          # what the renderer has a picture of on the level gone through, in its px (window_in)
        self.n = 0                       # (every item's own number: its ids)
        self.ids = set()
        self.notes = []
        self.inked = []                  # [(rect, QTransform to the page)] where the leaves draw: does a compound cut any?
        self.dur = None                  # (the outermost compound clip's length: components.content)

    def number(self):
        self.n += 1
        return self.n

    def name(self, c):
        """The id attribute that names clip c's element (design programs show it as the layer's name), one of a kind."""
        base = re.sub(r"[\x00-\x1f\x7f]+", " ", project.clip_name(c)).strip()[:80] or c["type"]
        name, n = base, 2
        while name in self.ids:
            name, n = f"{base} {n}", n + 1
        self.ids.add(name)
        return f" id={quoteattr(name)}"

    # -- a level -------------------------------------------------------------------------------------------------------
    def level(self, tracks, W, H, t_us, xf, cam=None):
        """The elements of the clips of tracks (a level of W x H px, put on the page by xf) at t_us, bottom first."""
        if camera.has_clips(tracks) or camera.on(cam, t_us):
            raise NoVector(tr("攝影機"))
        out = []
        for i, track in enumerate(tracks):
            if track["kind"] == "audio" or not project.visible(track, self.shown_on):
                continue
            if transitions.FLAG in track:                     # (轉場: two clips drawn as one)
                self.note(track.get("name") or tr("軌道"), tr("轉場"))
                out += self.picture(tracks, W, H, t_us, xf, lambda c, j, i=i: j == i)
                continue
            for c in render.clips_at(track["clips"], t_us, self.fps):
                if not render.on_frame(c, t_us, self.fps) or c.get("matte_only"):
                    continue
                kept, ids, n = len(self.notes), set(self.ids), self.n
                try:
                    out += self.clip(c, W, H, t_us, xf)
                except NoVector as why:
                    del self.notes[kept:]
                    self.ids = ids
                    if str(why):
                        self.note(project.clip_name(c), str(why))
                    out += self.picture(tracks, W, H, t_us, xf, lambda k, _j, c=c: k["id"] == c["id"], self.name(c))
                except upright.NotRead as why:                 # (a picture that fills a shape: nothing of the clip, as in Renderer.missed)
                    del self.notes[kept:]
                    self.ids = ids
                    self.renderer.unread.add(why.path)
                except _Below as why:                          # (all of the level so far, as one picture)
                    del self.notes[kept:]
                    self.ids = ids
                    self.note(project.clip_name(c), str(why))
                    out = self.picture(tracks, W, H, t_us, xf, lambda k, j, i=i, c=c: j < i or k["id"] == c["id"], self.name(c))
                self.n = max(self.n, n)
        return out

    def note(self, name, why):
        self.notes.append((name, why))

    def cut(self, path):
        """(the <mask> element, the attribute that uses it) that leaves only what is inside QPainterPath path."""
        k, b = f"k{self.number()}-cut", path.boundingRect()
        rule = "evenodd" if path.fillRule() == Qt.OddEvenFill else "nonzero"
        return (f'<mask id="{k}" maskUnits="userSpaceOnUse" x="{num(b.x())}" y="{num(b.y())}" width="{num(b.width())}" height="{num(b.height())}">'
                f'<path d="{path_d(path)}" fill="#fff" fill-rule="{rule}"/></mask>', f' mask="url(#{k})"')

    def picture(self, tracks, W, H, t_us, xf, shown, ident=""):
        """The clips of the level that shown(clip, its track's number) picks, drawn by the renderer as they are there, as one picture
        element (none when nothing of it is on the page)."""
        px = self.scale * max(math.hypot(xf.m11(), xf.m12()), math.hypot(xf.m21(), xf.m22()))
        # (the others are left out by 只當遮罩: a mask that reads their track still finds them)
        level = [dict(t, clips=[k if shown(k, j) else dict(k, matte_only=True) for k in t["clips"]]) for j, t in enumerate(tracks)]
        if any(transitions.FLAG in t for t in level):
            level = [t if transitions.FLAG not in t or any(shown(k, j) for k in t["clips"]) else dict(t, hidden=True) for j, t in enumerate(level)]
        view = dict(self.view, width=W, height=H, tracks=level, camera=None, duration_us=max(self.view.get("duration_us") or 0, int(t_us) + US))
        view.pop("shared_copy", None)
        got = draw_part(self.renderer, view, t_us, self.window, px)
        if got is None:
            return []
        img, rect = got
        self.inked.append((rect, xf))
        return [f'<image{ident} x="{num(rect.x())}" y="{num(rect.y())}" width="{num(rect.width())}" height="{num(rect.height())}" '
                f'preserveAspectRatio="none" xlink:href="{png_uri(img)}"/>']

    # -- a clip --------------------------------------------------------------------------------------------------------
    def clip(self, c, W, H, t_us, xf):
        """[the element of clip c] on its level (none: nothing to see); NoVector, _Below."""
        c = propexpr.at(c, t_us - c["start_us"], self.names)
        kind = c["type"]
        if kind == "filter":
            if not project.visual_effects(c):
                return []
            raise _Below(tr("效果片段"))
        if lights.is_clip(c) or camera.is_clip(c) or kind not in ("text", "image", "video", "compound", "group"):
            return []
        t = project.stepped(c, t_us - c["start_us"])
        tf = c.get("transform") or {}
        opacity = min(1.0, max(0.0, curves.value(tf.get("opacity", 1.0), t)))
        if project.backdrop_of(c)[0]:
            raise _Below(tr("套用至背景"))
        if opacity <= 0 or (c.get("asset") or {}).get("family") == "empty":
            return []
        blend = curves.value(c.get("blend", "normal"), t)
        if blend == "add":
            raise _Below(tr("混合模式"))
        if project.passes_through(c):
            raise _Below(tr("效果穿透"))
        if project.visual_effects(c, True) or any(project.effect_on(e) and e.get("filter") not in project.TIME_FILTERS for e in c.get("effects") or ()):
            raise NoVector(tr("粒子") if (c.get("asset") or {}).get("family") == "particles" else tr("效果"))
        if curves.on((c.get("solid") or {}).get("on"), t) or c.get("model"):
            raise NoVector(tr("立體"))
        world = render.clip_world(c, t, W, H)
        through = kind == "group" and blend == "pass_through"
        body, disp = getattr(self, "_" + ("picture_clip" if kind in ("image", "video") else kind))(c, t, W, H, world * xf)
        if not body:
            return []
        attrs, defs = self.name(c) + f' transform="{matrix(world)}"', ""
        if through and (opacity < 1 or project.active_mask(c)) and any("mix-blend-mode" in b for b in body):
            raise _Below(tr("混合模式"))
        if opacity < 1:
            attrs += f' opacity="{num(opacity)}"'
        style = f"mix-blend-mode:{BLENDS[blend]}" if blend in BLENDS else ""
        if kind in ("group", "compound") and not through and any("mix-blend-mode" in b for b in body):
            style += (";" if style else "") + "isolation:isolate"             # (its clips mix with each other, not with what is under it)
        if style:
            attrs += f' style="{style}"'
        for path in self.cuts(c, t, disp, H):
            made, use = self.cut(path)
            defs += made
            if ' mask="' in attrs:                                            # (圓角 inside the mask)
                body = [f"<g{use}>", *body, "</g>"]
            else:
                attrs += use
        return ["\n".join([f"<g{attrs}>", *([f"<defs>{defs}</defs>"] if defs else []), *body, "</g>"])]

    def cuts(self, c, t, disp, H):
        """The outlines clip c is cut to, in its own space: its mask's, its 圓角's. NoVector when its mask has no hard edge of its own."""
        out = []
        mask = project.active_mask(c)
        if mask:
            kind = curves.value(mask.get("kind", "rectangle"), t)
            if kind == "path" and not (mask.get("hair") and curves.on(mask.get("hair_on", True), t)) and not curves.on(mask.get("invert"), t):
                from . import masks
                v = lambda k, d: curves.value(mask.get(k, d), t)
                paths = curves.value(mask.get("paths"), t)
                w, h = v("w", 1.0) * disp[0], v("h", 1.0) * disp[1]
                shape = masks.qpath(paths, w, h).translated(-w / 2, -h / 2) if paths else None
                if shape is not None:
                    if not QRectF(-w / 2 - 1e-3, -h / 2 - 1e-3, w + 2e-3, h + 2e-3).contains(shape.boundingRect()):
                        raise NoVector(tr("遮罩"))                              # (cut off at its frame)
                    out.append(QTransform().translate(v("cx", 0.0) * disp[0] / 2, -v("cy", 0.0) * disp[1] / 2)
                               .rotate(v("rotation", 0.0)).map(shape))
            elif kind in ("compound", "image", "video", "track", "path"):
                raise NoVector(tr("遮罩"))
            else:
                far = 2 * max(*disp, 1.0) + 2 * max(self.page.width(), self.page.height())      # (a half plane, an inverted shape: as far as anything shows)
                box = QPainterPath()
                box.addRect(QRectF(-far, -far, 2 * far, 2 * far))
                shape = render.mask_path(mask, t, disp)
                out.append(shape if box.boundingRect().contains(shape.boundingRect()) else shape.intersected(box))
            if curves.value(mask.get("feather", 0.0), t) > 1e-3:
                raise NoVector(tr("遮罩柔邊"))
        radii = project.corner_radii(c, t, disp, H)
        if radii:
            out.append(render.rounded_path(disp, radii))
        return out

    # -- groups and compounds -------------------------------------------------------------------------------------------
    def _group(self, c, t, W, H, xf):
        at = project.source_time(c, t)
        content = render.group_content(c, W, H, at, self.fps, self.names)
        matte = project.group_matte(c, t)
        if matte.get("boolean"):
            got = render.boolean_path(content, at, W, H, self.fps, scale=max(1.0, self.scale))
            if not got:
                return [], (W, H)
            rgba = tuple(round(v * 255) for v in assets.to_rgba(got[1]))
            rule = "evenodd" if got[0].fillRule() == Qt.OddEvenFill else "nonzero"
            shape = got[0].translated(-W / 2, -H / 2)
            self.inked.append((shape.boundingRect(), xf))
            return [f'<path d="{path_d(shape)}" fill-rule="{rule}" {_paint_attr("fill", rgba)}/>'], (W, H)
        if matte.get("on") and len(project.matte_tracks(c["tracks"])) > 1:
            raise NoVector(tr("群組遮罩"))
        if curves.value(c.get("blend", "normal"), t) == "pass_through" and project.backdrop_inside(c):
            raise _Below(tr("裡面的效果作用到下面"))
        inner = QTransform().translate(-W / 2, -H / 2)
        window, self.window = self.window, window_in(self.window, c, inner * render.clip_world(c, t, W, H), W, H)
        try:
            body = self.members(c, content, at, W, H, xf, inner) if self.window is not None else []
        finally:
            self.window = window
        return ([f'<g transform="{matrix(inner)}">', *body, "</g>"] if body else []), (W, H)

    def members(self, c, content, at, W, H, xf, inner):
        """The elements of what is in group c."""
        anchor = project.anchor_of(content, at)
        cam = c.get("camera")
        if not anchor:
            body = self.level(c["tracks"], W, H, at, inner * xf, cam)
        else:                                                                 # (中心點跟隨最下層物件: those above it are moved along)
            if project.backdrop_inside(c):
                raise NoVector(tr("裡面的效果作用到下面"))
            i = next(i for i, x in enumerate(c["tracks"]) if x is anchor[0]) + 1
            move = QTransform().translate(anchor[1] * W / 2, -anchor[2] * H / 2)
            body = self.level(c["tracks"][:i], W, H, at, inner * xf, cam)
            above = self.level(c["tracks"][i:], W, H, at, move * inner * xf, cam)
            if above:
                body += [f'<g transform="{matrix(move)}">', *above, "</g>"]
        return body

    def _compound(self, c, t, W, H, xf):
        outer, self.dur = self.dur, self.dur or c.get("duration_us")
        inked = len(self.inked)
        window = self.window
        try:
            comp = components.content(c, t, self.dur, names=self.names)
            cw, ch = comp["width"], comp["height"]
            fw, fh = comp.get("fit_as") or (cw, ch)
            fit = min(W / fw, H / fh)
            cam = c["camera"] if camera.on(c.get("camera"), project.source_time(c, t)) else comp.get("camera")
            at = 0 if comp.get("static") and not project.static_live(c) else project.source_time(c, t)
            inner = QTransform(fit, 0, 0, fit, -cw * fit / 2, -ch * fit / 2)
            self.window = window_in(window, c, inner * render.clip_world(c, t, W, H), cw, ch)
            body = self.level(comp["tracks"], cw, ch, at, inner * xf, cam) if self.window is not None else []
        finally:
            self.dur, self.window = outer, window
        if not body:
            return [], (cw * fit, ch * fit)
        frame, use = "", ""
        back, ok = (inner * xf).inverted()
        room = QRectF(0, 0, cw, ch).adjusted(-0.5, -0.5, 0.5, 0.5)
        if ok and any(not room.contains((m * back).mapRect(r)) for r, m in self.inked[inked:]):     # (what is past its canvas does not show)
            shape = QPainterPath()
            shape.addRect(QRectF(0, 0, cw, ch))
            frame, use = self.cut(shape)
        return [*([f"<defs>{frame}</defs>"] if frame else []), f'<g transform="{matrix(inner)}"{use}>', *body, "</g>"], (cw * fit, ch * fit)

    # -- pictures and shapes --------------------------------------------------------------------------------------------
    def _picture_clip(self, c, t, W, H, xf):
        disp = project.picture_size(c, W, H, t=t)
        if c.get("asset"):
            q = assets.at(c["asset"], t)
            if q.get("family") == "particles":
                raise NoVector(tr("粒子"))
            if assets.fade_distance(q) and q.get("family") not in ("solid", "gradient"):
                raise NoVector(tr("邊緣淡出"))
            if disp[0] <= 0 or disp[1] <= 0:
                return [], disp
            rect = render.asset_rect(q, *disp)
            self.inked.append((QRectF(-disp[0] / 2, -disp[1] / 2, *disp) if assets.overflow(q) == 0 else rect, xf))
            return [inner_svg(assets.svg(q), rect, self.number())], disp
        path = (c.get("media") or {}).get("path")
        if c["type"] == "image" and svgimage.is_svg(path) and path not in (self.view.get("missing") or ()):
            rect = render.placed(QRectF(-disp[0] / 2, -disp[1] / 2, *disp), c.get("place"), *disp)
            got = self.svg_file(path, rect)
            if got:
                self.inked.append((rect, xf))
                return got, disp
            raise NoVector(tr("用樣式表上色的 SVG"))
        if c["type"] == "video":
            raise NoVector(tr("影片畫面"))
        raise NoVector(tr("聲音視覺化") if c.get("viz") else tr("OBS 物件") if c.get("obs") else "")

    def svg_file(self, path, rect):
        """The elements of an SVG file drawn in rect as svgimage draws it (whole, in the middle), or None when they cannot simply be
        put into another document (a style sheet or a script would work on all of it)."""
        try:
            root = ET.parse(path).getroot()
            box = svgimage.view_box(path)
        except (ET.ParseError, OSError, ValueError):
            return None
        tags = {el.tag.rpartition("}")[2] for el in root.iter() if isinstance(el.tag, str) and el is not root}
        if tags & {"style", "script", "foreignObject"} or "svg" in tags:
            return None
        if any(re.search(r"href$", k) and not str(v).startswith(("#", "data:")) for el in root.iter() for k, v in el.attrib.items()
               if isinstance(el.tag, str) and el.tag.rpartition("}")[2] in ("image", "use")):
            return None                                                       # (a file beside it: it would not be found from here)
        if box.isEmpty():
            return None
        k = min(rect.width() / box.width(), rect.height() / box.height())
        place = QTransform().translate(rect.center().x(), rect.center().y()).scale(k, k).translate(-box.center().x(), -box.center().y())
        for prefix, uri in (("", "http://www.w3.org/2000/svg"), ("xlink", "http://www.w3.org/1999/xlink")):
            ET.register_namespace(prefix, uri)
        g = ET.Element("{http://www.w3.org/2000/svg}g",                       # (what the document says for all in it goes along)
                       {a: v for a, v in root.attrib.items() if a in _INHERITED or a == "opacity" or a == "style"})
        g.extend(list(root))
        body = ET.tostring(g, encoding="unicode").strip()
        body = re.sub(r' xmlns(?::(?:xlink))?="http://www\.w3\.org/(?:2000/svg|1999/xlink)"', "", body, count=2)
        frame, use = "", ""
        ink = QRectF()
        for l in vector.parse_svg(root):
            ink = ink.united(l.path.boundingRect().adjusted(-l.width, -l.width, l.width, l.width))
        if tags & {"text", "image", "use"} or not box.adjusted(-1e-3, -1e-3, 1e-3, 1e-3).contains(ink):       # (what is past its frame does not show)
            shape = QPainterPath()
            shape.addRect(box)
            frame, use = self.cut(shape)
        return [*([f"<defs>{frame}</defs>"] if frame else []),
                f'<g transform="{matrix(place)}"{use}>{renamed_ids(body, self.number())}</g>']

    # -- texts ----------------------------------------------------------------------------------------------------------
    def _text(self, c, t, W, H, xf):
        spec = textvars.clip_spec(c, t, render.TEXT_FIELDS, self.fps)
        (bw, bh), px = textlayout.picture_size(spec, H), H / 1080
        d = {k: spec.get(k, v) for k, v in textlayout.DECOR.items()}
        if spec.get("path_pts"):
            raise NoVector(tr("路徑文字"))
        if d["ot_features"]:
            raise NoVector(tr("OpenType 特性"))
        shadow = d["shadow_on"] and textlayout._rgba(d["shadow_color"])[3] > 0
        if shadow:
            raise NoVector(tr("文字陰影"))
        borders = self.borders(spec, px)
        if any(b["feather"] > 0 for b in borders):
            raise NoVector(tr("外框柔邊"))
        fill_on = spec.get("fill", True)
        for pre, used in (("fill", fill_on), ("stroke", any(b["grad"] for b in borders))):
            if used and d[pre + "_type"] == "gradient" and d[pre + "_gtype"] in assets.RASTER_GRADIENTS:
                raise NoVector(tr("角度和菱形漸變"))
        runs, lay = vector.text_runs(spec, H)
        if lay["gstate"] and any(textlayout._changed(st) for row in lay["gstate"] for st in row):
            raise NoVector(tr("文字動畫和字元排版"))
        bold = {round(getattr(g[2], "kc_bold", 0.0), 3) for glyphs, _w in lay["lines"] for g in glyphs if g[1].strip()} or {0.0}
        thicker = max(bold)                                                   # (粗體: each letter's edge moved out this far - textlayout._BoldFont)
        if thicker and (len(bold) > 1 or any(b["align"] != "outside" or b["dash"] or b["below"] for b in borders)):
            raise NoVector(tr("粗體"))
        borders = [dict(b, width=b["width"] + thicker) for b in borders]
        disp = render.Renderer.text_disp(self.renderer, spec, H, (bw, bh), 1.0)
        stay = not self.outlines and all(b["align"] != "inside" and not b["dash"] for b in borders)    # (else an outline of the letters is needed)
        words = self.letters(spec, lay, runs, borders, fill_on, d, thicker, self.words(spec, lay, bool(thicker)) if stay else None) if runs else []
        shear = textlayout.slant_of(spec)
        reach = 2 * max([b["width"] for b in borders] + [thicker])
        lean = QTransform(1, 0, -shear, 1, 0, 0)
        for path, _rgba in runs:
            self.inked.append((path.boundingRect().adjusted(-reach, -reach, reach, reach), lean * xf))
        if words and shear:
            words = [f'<g transform="{matrix(lean)}">', *words, "</g>"]
        out = []
        if d["bg_on"]:
            pads = {k: (spec[f"bg_pad_{k}"] if f"bg_pad_{k}" in spec else d["bg_pad"]) * px for k in textlayout.PADS}
            x0, x1 = -lay["fw"] / 2 - pads["l"], lay["fw"] / 2 + pads["r"]
            y0, y1 = -lay["fh"] / 2 - pads["t"], lay["fh"] / 2 + pads["b"]
            if x1 > x0 and y1 > y0:
                self.inked.append((QRectF(x0, y0, x1 - x0, y1 - y0), xf))
                r = max(0.0, min(d["bg_radius"] * px, (x1 - x0) / 2, (y1 - y0) / 2))
                out.append(f'<rect x="{num(x0)}" y="{num(y0)}" width="{num(x1 - x0)}" height="{num(y1 - y0)}"'
                           + (f' rx="{num(r)}"' if r else "") + f' {_paint_attr("fill", textlayout._rgba(d["bg_color"]))}/>')
        return out + words, disp

    @staticmethod
    def borders(spec, px):
        """textlayout._borders with the widths not rounded to whole px (a picture's are)."""
        out = textlayout._borders(spec, 1000.0 * px)
        return [dict(b, width=b["width"] / 1000.0, feather=b["feather"] / 1000.0, dash=b["dash"] and b["dash"].scaled(1 / 1000.0)) for b in out]

    def gradient(self, spec, pre, lay):
        """(the paint attribute's value, its <defs>) of a text's fill / outline gradient, across its frame."""
        fw, fh = max(1.0, lay["fw"]), max(1.0, lay["fh"])
        gtype, geo, stops = assets.gradient_geo(textlayout.gradient_params(spec, pre), pre, fw, fh)
        gid = f"k{self.number()}-g"
        fx, fy, tx, ty, sx, sy = (v * (fw if i % 2 == 0 else fh) - (fw if i % 2 == 0 else fh) / 2 for i, v in enumerate(geo))
        body = "".join(assets._stop(num(x, 4), assets.hex_of(col)) for x, col in stops)
        if gtype == "radial":
            m = QTransform(tx - fx, ty - fy, sx - fx, sy - fy, fx, fy)
            return f"url(#{gid})", (f'<radialGradient id="{gid}" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" '
                                    f'gradientTransform="{matrix(m)}">{body}</radialGradient>')
        return f"url(#{gid})", (f'<linearGradient id="{gid}" x1="{num(fx)}" y1="{num(fy)}" x2="{num(tx)}" y2="{num(ty)}" '
                                f'gradientUnits="userSpaceOnUse">{body}</linearGradient>')

    def letters(self, spec, lay, runs, borders, fill_on, d, thicker, words):
        """The elements of a text's letters (words: how to write them as words, else outlines): the outlines behind them, the
        letters (their edge moved out by thicker) with 底線 and 刪除線, the outlines over them."""
        whole = QPainterPath()
        whole.setFillRule(Qt.WindingFill)
        for path, _rgba in runs:
            whole.addPath(path)
        d_all = path_d(whole)
        defs, fills = "", []
        paint = None
        if fill_on and d["fill_type"] == "gradient":
            value, defs = self.gradient(spec, "fill", lay)
            paint = f'fill="{value}"'
        if fill_on:
            if words:
                fills += words(paint)
            else:
                more = lambda a: f' {a.replace("fill", "stroke")} stroke-width="{num(2 * thicker)}" stroke-linejoin="round"' if thicker else ""
                for shape, a in [(d_all, paint)] if paint else [(path_d(path), _paint_attr("fill", rgba)) for path, rgba in runs]:
                    fills.append(f'<path d="{shape}" {a}{more(a)}/>')
            fills += self.lines(spec, lay, paint)
        opaque = fill_on and paint is None and all(rgba[3] == 255 for _p, rgba in runs) and not (spec.get("underline") or spec.get("strike"))
        # (all of them outside solid letters: simply behind them, twice as wide)
        simple = opaque and borders and all(b["align"] == "outside" and not b["dash"] for b in borders)
        under, over = [], []
        for b in borders:
            if b["grad"]:
                value, more = self.gradient(spec, "stroke", lay)
                defs += more
                colour = f'stroke="{value}"' + (f' stroke-opacity="{num(b["color"][3] / 255)}"' if b["color"][3] < 255 else "")
            else:
                colour = _paint_attr("stroke", b["color"])
            join = f'stroke-linejoin="{b["join"]}"'
            if words:
                wide = b["width"] * (2 if b["align"] == "outside" else 1)
                el = "\n".join(words(f'fill="none" {colour} stroke-width="{num(wide)}" {join}'))
                (over if b["align"] == "center" and not b["below"] else under).append(el)
                continue
            if b["dash"]:
                marks = dashes.svg_d(dashes.of_path(whole, b["dash"], b["width"], b["align"]))
                line, wide = f'<path d="{marks}" fill="none" stroke-linecap="{b["dash"].cap}"', b["width"]
            else:
                line, wide = f'<path d="{d_all}" fill="none"', b["width"] * (1 if b["align"] == "center" else 2)
            line += f' {colour} stroke-width="{num(wide)}" {join}'
            if b["align"] != "center" and not simple:
                if b["align"] == "inside":
                    made, use = self.cut(whole)
                    defs += made
                    line += use
                else:
                    k, box = f"k{self.number()}-side", whole.boundingRect().adjusted(-2 * wide, -2 * wide, 2 * wide, 2 * wide)
                    big = f'x="{num(box.x())}" y="{num(box.y())}" width="{num(box.width())}" height="{num(box.height())}"'
                    defs += f'<mask id="{k}" maskUnits="userSpaceOnUse" {big}><rect {big} fill="#fff"/><path d="{d_all}" fill="#000"/></mask>'
                    line += f' mask="url(#{k})"'
            (under if b["below"] or simple else over).append(line + "/>")
        return ([f"<defs>{defs}</defs>"] if defs else []) + under[::-1] + fills + over[::-1]

    @staticmethod
    def lines(spec, lay, paint):
        """底線 and 刪除線 of a text, as textlayout.render draws them."""
        if not (spec.get("underline") or spec.get("strike")):
            return []
        out, align = [], spec.get("align") or "center"
        for li, (glyphs, _lw) in enumerate(lay["lines"]):
            ox, spread = textlayout._line_x(align, lay["lines"], li, lay["fw"])
            ox += textlayout.line_slant(spec, lay, li)
            base = lay["ct"] + lay["ext_top"] + lay["lead"][li] + lay["asc"]
            bars = []                                                         # [x0, x1, font size, colour]: letters alike share one
            for gi, (gx, _ch, f, rgba, adv) in enumerate(glyphs):
                x0 = ox + gx + gi * spread
                last = gi == len(glyphs) - 1
                x1 = x0 + adv + (0.0 if last else lay["base_em"] * spec.get("letter_spacing", 0.0) + spread)
                if bars and bars[-1][2:] == [f.size, rgba] and abs(bars[-1][1] - x0) < 0.5:
                    bars[-1][1] = x1
                else:
                    bars.append([x0, x1, f.size, rgba])
            for x0, x1, size, rgba in bars:
                thick = max(1.0, size * 0.055)
                for on, y in ((spec.get("underline"), base + size * 0.1), (spec.get("strike"), base - size * 0.3 - thick / 2)):
                    if on and x1 > x0:
                        out.append(f'<rect x="{num(x0)}" y="{num(y)}" width="{num(x1 - x0)}" height="{num(thick)}" '
                                   f'{paint or _paint_attr("fill", rgba)}/>')
        return out

    @staticmethod
    def words(spec, lay, bold):
        """A function that writes the text as <text> elements, a line each, with the paint attributes given (None: the letters' own
        colours). The letters keep the distances they have here in a program that has the font."""
        align = spec.get("align") or "center"
        lines = []
        for li, (glyphs, _lw) in enumerate(lay["lines"]):
            if not any(g[1].strip() for g in glyphs):
                continue
            ox, spread = textlayout._line_x(align, lay["lines"], li, lay["fw"])
            ox += textlayout.line_slant(spec, lay, li)
            base = lay["ct"] + lay["ext_top"] + lay["lead"][li] + lay["asc"]
            gap = spec.get("letter_spacing", 0.0) * lay["base_em"] + spread
            runs = []                                                         # [the letters, their font's face, its size, colour]
            for g in glyphs:
                face = textlayout.face_name(g[2]) if g[2].path else ""
                if runs and runs[-1][1:] == [face, g[2].size, g[3]]:
                    runs[-1][0] += g[1]
                else:
                    runs.append([g[1], face, g[2].size, g[3]])
            lines.append((ox + glyphs[0][0], base, gap, runs))
        space = (spec.get("word_spacing", 0.0) or 0.0) * lay["base_em"]

        def font_of(face, size):
            raw = vector._face(face) if face else None
            if raw is None:
                return f'font-size="{num(size)}"'
            slant = ' font-style="italic"' if raw.style() != raw.style().StyleNormal else ""
            weight = max(int(raw.weight()), 700 if bold else 0)
            return f"font-family={quoteattr(raw.familyName())} font-size=\"{num(size)}\"" + (f' font-weight="{weight}"' if weight != 400 else "") + slant

        def write_words(paint):
            out = []
            for x, y, gap, runs in lines:
                spans = "".join(f"<tspan {font_of(face, size)}" + ("" if paint else " " + _paint_attr("fill", rgba)) + f">{escape(text)}</tspan>"
                                for text, face, size, rgba in runs)
                out.append(f'<text x="{num(x)}" y="{num(y)}" xml:space="preserve"' + (f' letter-spacing="{num(gap)}"' if abs(gap) > 1e-3 else "")
                           + (f' word-spacing="{num(space)}"' if abs(space) > 1e-3 else "") + (" " + paint if paint else "")
                           + ' style="font-kerning:none">' + spans + "</text>")
            return out
        return write_words


_INHERITED = ("fill", "fill-opacity", "fill-rule", "stroke", "stroke-width", "stroke-opacity", "stroke-linecap", "stroke-linejoin",
              "stroke-miterlimit", "stroke-dasharray", "stroke-dashoffset", "color", "font-family", "font-size", "font-weight",
              "font-style", "text-anchor", "letter-spacing", "clip-rule", "visibility")


def svg_text(view, t_us=0, scale=1.0, renderer=None, outlines=True, background=None):
    """(the SVG document of the picture of view - a project-like view, its clips placed (pathfollow.resolve) - at t_us, [(clip name,
    why)] of what is a picture in it). scale: px per canvas px of those pictures; outlines: the texts as outlines of their letters
    (else words); background: a QColor under it all (None: clear); renderer: what draws the pictures (a render.Renderer)."""
    W, H = view["width"], view["height"]
    renderer = renderer or render.Renderer()
    renderer.begin(view)
    w = _Writer(view, renderer, scale, outlines, t_us)
    try:
        body = w.level(view["tracks"], W, H, t_us, QTransform(), view.get("camera"))
    except NoVector as why:                                                   # (the whole level seen by a camera)
        w.notes = [(tr("整個畫面"), str(why))]
        cam = view.get("camera")
        px = min(scale, math.sqrt(PICTURE_PX / (W * H)))
        img = renderer.render(dict(view, camera=cam), round(t_us * view["fps"] / US), max(1, round(W * px)), max(1, round(H * px)), alpha=True)
        body = [f'<image width="{num(W)}" height="{num(H)}" preserveAspectRatio="none" xlink:href="{png_uri(img)}"/>']
    parts = [f'{HEAD} width="{num(W)}" height="{num(H)}" viewBox="0 0 {num(W)} {num(H)}">']
    if background is not None:
        parts.append(f'<rect width="{num(W)}" height="{num(H)}" fill="{background.name()}"/>')
    return "\n".join(parts + body + ["</svg>\n"]), w.notes
