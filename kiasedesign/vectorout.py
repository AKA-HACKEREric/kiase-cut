"""輸出 SVG / PDF that stay vectors (規格: 輸出規則): a level's layers as a plan of what to draw, bottom first -

    ("svg", svg text, rect, transform, opacity)     a built-in shape: its own SVG (assets.svg - what the renderer draws it
                                                     from) in rect of its own space, put on the canvas by transform
    ("path", QPainterPath, QColor, opacity)          a text's glyph outlines, a boolean group's combined outline (canvas px)
    ("image", QImage, rect, transform, opacity)      a picture, or a layer that cannot stay a vector (raster(): drawn as it is
                                                     drawn on the canvas, at the dpi asked for)

Groups and component instances are gone into (their transform and opacity carried down) while nothing in them needs a
picture; else the whole of it is one picture (a group with an effect: all of it). What turns into a picture and why is
told (Plan.rasters: [(layer id, name, why, kind)]) so the export can say so first. Kept vectors: shapes (their fill, outline,
dashes, gradients: their SVG), paths, texts (as outlines: they cannot be selected in the file), boolean groups, opacity.
Not kept (pictures): effects, masks, blend modes, 邊緣淡出, 3D, a text with a shadow, anything else."""
import math

from PySide6.QtCore import QByteArray, QMarginsF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QPageSize, QPainter, QPdfWriter, QTransform
from PySide6.QtSvg import QSvgRenderer

from kiasecut import assets, components, curves, gpu, project, render, svgout, textvars, vector
from kiasecut.i18n import tr
from kiasecut.svgout import inner_svg, matrix, num, path_d

PICTURE_MARGIN = 0.5            # a layer drawn as a picture: this much of the canvas round it too (an effect reaching out)
PICTURE_PX = 64_000_000         # what such a picture may be at most (pixels, margin included): a high dpi on a big artboard is
#                                 drawn finer only as far as that (64 M px: 256 MB)


class Plan:
    def __init__(self, width, height, fill=None):
        self.width, self.height, self.fill = width, height, fill    # fill: the artboard's colour (a QColor), the artboard
        #                                                           itself (its compound: its own paint - boardpaint) or None
        self.items = []
        self.rasters = []        # [(layer id, its name, why, "group" / "text" / its type)] of the layers that become pictures
        #                          (a photo is no news)


def _why_not_vector(c):
    """Why clip c cannot stay a vector (a reason to tell), "" when it can, None when it is a picture anyway (a photo)."""
    if any(project.effect_on(e) for e in c.get("effects") or []):
        return tr("效果")
    if project.active_mask(c):
        return tr("遮罩")
    if project.shadow_effect(c):
        return tr("陰影")
    if project.has_corners(c) and c["type"] == "compound":
        return tr("圓角")
    if c.get("blend", "normal") != "normal":
        return tr("混合模式")
    if c.get("solid") or c.get("camera") or c.get("light"):
        return tr("立體")
    a = c.get("asset")
    if a:
        if a.get("family") in ("particles",):
            return tr("粒子")
        if float(a.get("fade", 0) or 0) > 0:
            return tr("邊緣淡出")
        return ""
    if c["type"] == "text":
        t = c.get("text") or {}
        if t.get("shadow_on") or t.get("fill_type", "solid") != "solid" or t.get("animators") or t.get("bg_on") \
                or t.get("underline") or t.get("strike") or t.get("stroke_below") \
                or t.get("stroke_on") and t.get("stroke_dash", "solid") != "solid" \
                or any(s.get("color") and s.get("color") != t.get("color") for s in t.get("styles") or [] if isinstance(s, dict)):
            return tr("文字效果")                        # (the outlines are one colour, the plain letters: vector.text_layers)
        if t.get("ot_features"):
            return tr("OpenType 特性")                  # (the outlines are the plain letters: vector.text_layers)
        return ""
    if project.is_group(c):
        m = c.get("matte") or {}
        if m.get("on") and not m.get("boolean"):
            return tr("遮罩")
        if project.group_anchor(c):
            return tr("中心點跟隨最下層物件")
        tf = c.get("transform") or {}
        if (curves.is_animated(tf.get("opacity")) or float(tf.get("opacity", 1.0)) < 1) and not m.get("boolean") \
                and sum(len(t.get("clips") or []) for t in c.get("tracks") or [] if not t.get("hidden")) > 1:
            return tr("群組透明度")                      # (each of them see-through on its own would show the others through)
        return ""
    if c["type"] == "compound":
        return ""
    if c["type"] == "image" and not c.get("asset"):
        return None
    return tr("不是向量")


def _opacity(c, t):
    return max(0.0, min(1.0, float(curves.value((c.get("transform") or {}).get("opacity", 1.0), t))))


def plan(root, level, clips=None, t_us=0, fill=None, dpi=144, draw=True):
    """The plan of level (a compound: an artboard, a component) - or of only those of its own layers - at time t_us. draw
    False: only what would become pictures is found (Plan.rasters), nothing is drawn."""
    from . import document
    if isinstance(fill, dict) and document.board_fx(fill) and clips is None:      # (an artboard with effects: one picture)
        return _board_picture(root, level, t_us, dpi, draw)
    out = Plan(level["width"], level["height"], fill)
    tracks = level["tracks"]
    if clips is not None:
        ids = {c["id"] for c in clips}
        tracks = [dict(tr_, clips=[c if c["id"] in ids else dict(c, matte_only=True) for c in tr_["clips"]]) for tr_ in tracks]
    _walk(root, out, tracks, level["width"], level["height"], t_us, QTransform(), 1.0, dpi if draw else 0)
    return out


def _board_picture(root, level, t_us, dpi, draw):
    """The plan of an artboard with effects of its own: all of it one picture (document.board_view) at dpi."""
    from . import boardpaint, document
    out = Plan(level["width"], level["height"], None)
    kid = next((k for k, v in root["compounds"].items() if v is level), None)
    out.rasters.append((None, level.get("name") or "", tr("畫板的效果"), "artboard"))
    if not draw or kid is None:
        return out
    W, H = level["width"], level["height"]
    k = min(dpi / 96.0, math.sqrt(PICTURE_PX / max(1.0, W * H)))
    was = gpu.enabled
    gpu.enabled = False
    try:
        img = render.Renderer().render(document.board_view(root, kid), round(t_us * root.get("fps", 30) / 1_000_000),
                                       max(1, round(W * k)), max(1, round(H * k)), alpha=True)
    finally:
        gpu.enabled = was
    out.items.append(("image", img, QRectF(0, 0, W, H), QTransform(), boardpaint.opacity(level)))
    return out


def _walk(root, out, tracks, W, H, t_us, xf, opacity, dpi, window=None):
    """window: what the renderer has a picture of on this level (svgout.window_in; None: its canvas)."""
    window = window or QRectF(0, 0, W, H)
    fps = root.get("fps", 30)
    for tr_ in tracks:
        if tr_.get("kind") == "audio" or tr_.get("hidden"):
            continue
        for c in sorted(tr_["clips"], key=lambda k: k["start_us"]):
            if c.get("matte_only") or c["type"] == "filter" or not render.on_frame(c, t_us, fps):
                continue
            t = project.stepped(c, t_us - c["start_us"])
            op = opacity * _opacity(c, t)
            why = _why_not_vector(c)
            if why is None or why or not _inside_ok(c):
                if why or (why == "" and not _inside_ok(c)):
                    out.rasters.append((c["id"], project.clip_name(c), why or tr("裡面有效果"),
                                        "group" if project.is_group(c) or c["type"] == "compound" else c["type"]))
                _picture(root, out, c, tracks, W, H, t_us, xf, opacity, dpi, window)
                continue
            here = render.clip_world(c, t, W, H)
            world = here * xf
            if project.is_group(c) and (c.get("matte") or {}).get("boolean"):
                got = render.boolean_path(render.group_content(c, W, H), project.source_time(c, t), W, H, fps)
                if got:
                    out.items.append(("path", world.map(got[0].translated(-W / 2, -H / 2)), QColor(assets.hex_of(got[1])), op))
            elif project.is_group(c):
                inside = QTransform().translate(-W / 2, -H / 2)
                _walk(root, out, c["tracks"], W, H, project.source_time(c, t), inside * world, op, dpi,
                      svgout.window_in(window, c, inside * here, W, H))
            elif c["type"] == "compound":
                comp = components.content(c, t)
                w2, h2 = comp["width"], comp["height"]
                k = min(W / w2, H / h2)                            # (fitted into its level at scale 1: canvasgeo.base_size)
                inside = QTransform().translate(-w2 / 2, -h2 / 2) * QTransform().scale(k, k)
                _walk(root, out, comp["tracks"], w2, h2, project.source_time(c, t), inside * world, op, dpi,
                      svgout.window_in(window, c, inside * here, w2, h2))
            elif c.get("asset"):
                q = assets.at(c["asset"], t)
                ov = assets.overflow(q)
                rect = QRectF(-(q["w"] / 2 + ov), -(q["h"] / 2 + ov), q["w"] + 2 * ov, q["h"] + 2 * ov)
                out.items.append(("svg", assets.svg(q), rect, world, op))
            elif c["type"] == "text":
                for layer in vector.text_layers(textvars.spec_at(c["text"], t, render.TEXT_FIELDS, fps), H):
                    for path, colour in _layer_paths(layer):
                        out.items.append(("path", world.map(path), colour, op))


def _inside_ok(c):
    """Whether what is inside group / instance c can stay vectors (its own way is told by _why_not_vector)."""
    if project.is_group(c):
        tracks = c.get("tracks") or []
    elif c["type"] == "compound":
        tracks = (c.get("compound") or {}).get("tracks") or []
    else:
        return True
    for tr_ in tracks:
        for k in tr_.get("clips") or []:
            if k.get("matte_only") or tr_.get("hidden") or k["type"] == "filter":
                continue
            w = _why_not_vector(k)
            if w or not _inside_ok(k):
                return False
    return True


def _layer_paths(layer):
    """[(QPainterPath, QColor)] that paint a vector.Layer: its fill, then its outline as a filled outline of its own (on the
    side its align says)."""
    out = []
    if layer.fill is not None and not hasattr(layer.fill, "style"):
        out.append((layer.path, QColor.fromRgbF(*layer.fill)))
    if layer.stroke is not None and not hasattr(layer.stroke, "style") and layer.width > 0:
        from PySide6.QtGui import QPainterPathStroker
        st = QPainterPathStroker()
        st.setJoinStyle({"round": Qt.RoundJoin, "bevel": Qt.BevelJoin}.get(layer.join, Qt.MiterJoin))
        st.setWidth(layer.width * (1 if layer.align == "center" else 2))
        ring = st.createStroke(layer.path)
        if layer.align == "inside":
            ring = ring.intersected(layer.path)
        elif layer.align == "outside":
            ring = ring.subtracted(layer.path)
        out.append((ring, QColor.fromRgbF(*layer.stroke)))
    return out


def _picture(root, out, c, tracks, W, H, t_us, xf, opacity, dpi, window=None):
    """Clip c (one of tracks, its level of W x H, put on the page by xf) drawn as it is drawn, at dpi, as one picture item (dpi 0:
    nothing drawn). window: what of the level is drawn there (None: its canvas) - an effect is as big as it is only in that; one
    without any is drawn with room round it (PICTURE_MARGIN), so that nothing past the canvas is missing. The other clips are 只當遮罩 for it: not drawn, but there for a mask that is one of them (用形狀當遮罩)."""
    if not dpi:
        return
    window = window or QRectF(0, 0, W, H)
    if not _any_effect(c):
        m = PICTURE_MARGIN
        window = window.united(QRectF(-m * W, -m * H, W * (1 + 2 * m), H * (1 + 2 * m)))
    view = {"width": W, "height": H, "fps": root.get("fps", 30), "duration_us": max(1, c["start_us"] + c["duration_us"]),
            "compounds": root.get("compounds", {}), "rack": root.get("rack") or [],
            "tracks": [dict(t, clips=[k if k is c else dict(k, matte_only=True) for k in t["clips"]]) for t in tracks]}
    was = gpu.enabled
    gpu.enabled = False
    try:
        got = svgout.draw_part(render.Renderer(), view, t_us, window, dpi / 96.0)
    finally:
        gpu.enabled = was
    if got is not None:
        out.items.append(("image", *got, xf, opacity))


def _any_effect(c):
    """Whether clip c, or anything in it, has an effect or a shadow."""
    if project.visual_effects(c, True):
        return True
    tracks = c.get("tracks") if project.is_group(c) else (c.get("compound") or {}).get("tracks")
    return any(_any_effect(k) for t in tracks or [] for k in t.get("clips") or [])


# -- writing it --------------------------------------------------------------------------------------------------------
def _paint(p, plan, page):
    """Draw plan with painter p, page: canvas px -> the painter's."""
    board = plan.fill if isinstance(plan.fill, dict) else None
    whole = QRectF(0, 0, plan.width, plan.height)
    if board is not None:
        from . import boardpaint
        p.setTransform(page)
        boardpaint.draw_fill(p, whole, board)
        if boardpaint.radius(board) > 0 and board.get("design_clip", True):
            p.setClipPath(page.map(boardpaint.clip_path(whole, board)))
    elif plan.fill is not None:
        p.setTransform(page)
        p.fillRect(whole, plan.fill)
    for item in plan.items:
        kind = item[0]
        if kind == "svg":
            _, text, rect, xf, op = item
            p.setTransform(xf * page)
            p.setOpacity(op)
            QSvgRenderer(QByteArray(text.encode("utf-8"))).render(p, rect)
        elif kind == "path":
            _, path, colour, op = item
            p.setTransform(page)
            p.setOpacity(op)
            p.fillPath(path, colour)
        else:
            _, img, rect, xf, op = item
            p.setTransform(xf * page)
            p.setOpacity(op)
            p.drawImage(rect, img)
    p.setOpacity(1.0)
    if board is not None:
        p.setClipping(False)
        p.setTransform(page)
        boardpaint.draw_stroke(p, whole, board)


def write_pdf(path, plan, crop=None):
    """plan as a one-page PDF as big as its canvas (or crop of it: a QRectF in canvas px), 1 canvas px = 1 CSS px."""
    import os
    crop = crop or QRectF(0, 0, plan.width, plan.height)
    tmp = f"{path}.{os.getpid()}.tmp"               # (whole or not at all)
    w = QPdfWriter(tmp)
    w.setPageSize(QPageSize(QSizeF(crop.width() * 0.75, crop.height() * 0.75), QPageSize.Point, "", QPageSize.ExactMatch))
    w.setPageMargins(QMarginsF(0, 0, 0, 0))
    w.setCreator("KiaseDesign")
    p = QPainter()
    if not p.begin(w):
        raise OSError(tr("無法寫入 PDF：{path}").format(path=path))
    try:
        try:
            p.setRenderHint(QPainter.Antialiasing)
            s = w.width() / crop.width()
            _paint(p, plan, QTransform().translate(-crop.x(), -crop.y()) * QTransform().scale(s, s))
        finally:
            p.end()
        del w
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return True


def write_svg(path, plan, crop=None):
    """plan as an SVG file as big as its canvas (or crop of it) - written whole or not at all."""
    svgout.write(path, svg_text(plan, crop))
    return True


def svg_text(plan, crop=None):
    """plan as an SVG document (its text), as big as its canvas (or crop of it)."""
    crop = crop or QRectF(0, 0, plan.width, plan.height)
    w, h = crop.width(), crop.height()
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{num(w)}" '
             f'height="{num(h)}" viewBox="{num(crop.x())} {num(crop.y())} {num(w)} {num(h)}">']
    board = plan.fill if isinstance(plan.fill, dict) else None
    tail = []
    if board is not None:
        from . import boardpaint
        q = boardpaint.params(board)
        whole = QRectF(0, 0, plan.width, plan.height)
        if board.get("design_fill_on", True):
            parts.append(inner_svg(assets.svg(dict(q, stroke_on=False), part="fill"), whole, "fill"))
        if boardpaint.radius(board) > 0 and board.get("design_clip", True):
            parts.append(f'<clipPath id="kboard"><path d="{path_d(boardpaint.clip_path(whole, board))}"/></clipPath>'
                         '<g clip-path="url(#kboard)">')
            tail.append("</g>")
        if board.get("design_paint", {}).get("stroke_on"):
            pad = assets.overflow(q)
            tail.append(inner_svg(assets.svg(q, part="stroke"), whole.adjusted(-pad, -pad, pad, pad), "stroke"))
    elif plan.fill is not None:
        parts.append(f'<rect width="{num(plan.width)}" height="{num(plan.height)}" fill="{plan.fill.name()}"/>')
    for n, item in enumerate(plan.items):
        kind = item[0]
        if kind == "svg":
            _, text, rect, xf, op = item
            parts.append(f'<g transform="{matrix(xf)}"' + (f' opacity="{num(op)}"' if op < 1 else "") + ">"
                         + inner_svg(text, rect, n) + "</g>")
        elif kind == "path":
            _, qpath, colour, op = item
            rule = "evenodd" if qpath.fillRule() == Qt.OddEvenFill else "nonzero"
            a = colour.alphaF() * op
            parts.append(f'<path d="{path_d(qpath)}" fill="{colour.name()}" fill-rule="{rule}"'
                         + (f' fill-opacity="{num(a)}"' if a < 1 else "") + "/>")
        else:
            _, img, rect, xf, op = item
            parts.append(f'<g transform="{matrix(xf)}"' + (f' opacity="{num(op)}"' if op < 1 else "") + ">"
                         f'<image x="{num(rect.x())}" y="{num(rect.y())}" width="{num(rect.width())}" '
                         f'height="{num(rect.height())}" preserveAspectRatio="none" '
                         f'xlink:href="{svgout.png_uri(img)}"/></g>')
    parts += tail
    parts.append("</svg>\n")
    return "\n".join(parts)

