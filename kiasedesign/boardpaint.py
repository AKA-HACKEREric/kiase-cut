"""An artboard's own paint - as a layer's: its fill (a colour, a gradient or a picture), its outline (邊框) and its rounded
corners (圓角), kept on the compound as a built-in rectangle's parameters would be.

    design_fill / design_fill_on   its colour and whether it is filled (as ever: older files, KiaseCut's link read these)
    design_paint                   the rest of a 矩形's parameters (assets.FIELDS["rect"]): fill_type, fill_stops, fill_gtype,
                                   fill_ggeo, fill_image... stroke_on, stroke, stroke_color, stroke_type..., radius

params(lvl) is that as one 矩形 the artboard's size (assets.at), so the colour picker, the gradient editor and its handles,
and KiaseCut's renderer all treat it as any shape's paint. plain(lvl): a colour or nothing, no outline, square corners - drawn
as it always was (one fillRect). draw_fill / draw_stroke paint it into a rectangle of the widget or of a picture; clip_path
is the rounded outline what is in it is cut to (剪輯內容).
"""
import json

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath
from PySide6.QtSvg import QSvgRenderer

from kiasecut import assets

FILL = "#ffffff"
KEYS = tuple(k for k in assets.FIELDS["rect"] if k not in ("fill", "fade")) + ("radius",)
_SVGS = {}
_PARAMS = {}          # (what params() is made from, as JSON) -> it
_PICTURES = {}        # (a paint, fill / stroke, the size in device px) -> its picture: _draw
PICTURE_PX = 4096 * 4096


def params(lvl):
    """The artboard's paint as a 矩形's parameters at() gives (its colour, fill on / off, the rest of design_paint). (Kept
    for what it is made from: worked out at every paint, for every artboard in view, it was 0.7 ms each.)"""
    p = {"key": "shape.rect", "family": "rect", "w": lvl.get("width") or 1, "h": lvl.get("height") or 1,
         "color": lvl.get("design_fill") or FILL, "fill": bool(lvl.get("design_fill_on", True))}
    for k, v in (lvl.get("design_paint") or {}).items():
        if k in KEYS:
            p[k] = v
    try:
        key = json.dumps(p, sort_keys=True)
    except (TypeError, ValueError):
        return assets.at(assets.normalize(p), 0)
    got = _PARAMS.get(key)
    if got is None:
        if len(_PARAMS) >= 64:
            _PARAMS.pop(next(iter(_PARAMS)))
        got = _PARAMS[key] = assets.at(assets.normalize(p), 0)
    return dict(got)


def plain(lvl):
    """Whether the artboard's paint is only a colour (or none): no gradient / picture, no outline, no rounded corners."""
    d = lvl.get("design_paint") or {}
    return d.get("fill_type", "solid") == "solid" and not d.get("stroke_on") and not float(d.get("radius", 0) or 0)


def radius(lvl):
    return max(0.0, float((lvl.get("design_paint") or {}).get("radius", 0) or 0))


def clip_path(rect, lvl):
    """The artboard's outline in rect (its corners rounded as it is, scaled with it)."""
    path = QPainterPath()
    r = radius(lvl)
    if r > 0:
        k = rect.width() / max(1.0, float(lvl.get("width") or 1))
        r = min(r * k, rect.width() / 2, rect.height() / 2)
        path.addRoundedRect(rect, r, r)
    else:
        path.addRect(rect)
    return path


def _renderer(p, part):
    key = (json.dumps(p, sort_keys=True, default=str), part)
    got = _SVGS.get(key)
    if got is None:
        got = QSvgRenderer(QByteArray(assets.svg(p, part=part).encode("utf-8")))
        if len(_SVGS) >= 32:
            _SVGS.pop(next(iter(_SVGS)))
        _SVGS[key] = got
    return got


def _draw(painter, rect, p, part):
    pad = assets.overflow(p) if part == "stroke" else 0.0
    k = rect.width() / max(1e-6, p["w"])
    r = rect.adjusted(-pad * k, -pad * k, pad * k, pad * k) if pad else rect
    # On a widget the picture of it is kept, at the nearest whole device px (a pan: the same size again and again; laid
    # into the rectangle, at most half a px stretched): a gradient or a picture fill drawn from its SVG was 1 ms and more
    # at every paint, for every artboard.
    dev = painter.device()
    world = painter.worldTransform()
    dpr = dev.devicePixelRatioF() if hasattr(dev, "devicePixelRatioF") else 1.0
    w, h = r.width() * dpr, r.height() * dpr
    plainly = world.type() in (world.TransformationType.TxNone, world.TransformationType.TxTranslate) \
        and w >= 1 and h >= 1 and w * h <= PICTURE_PX and not isinstance(dev, QImage)
    if not plainly:
        _renderer(p, part).render(painter, r)
        return
    key = (json.dumps(p, sort_keys=True, default=str), part, round(w), round(h), dpr)
    pic = _PICTURES.get(key)
    if pic is None:
        pic = QImage(round(w), round(h), QImage.Format_ARGB32_Premultiplied)
        pic.fill(Qt.transparent)
        q = QPainter(pic)
        q.setRenderHint(QPainter.Antialiasing)
        _renderer(p, part).render(q, QRectF(0, 0, round(w), round(h)))
        q.end()
        while len(_PICTURES) >= 12:
            _PICTURES.pop(next(iter(_PICTURES)))
        _PICTURES[key] = pic
    painter.drawImage(r, pic)


def draw_fill(painter, rect, lvl, checker=None):
    """The artboard's fill in rect (nothing when it has none; checker: a brush shown then instead)."""
    if not lvl.get("design_fill_on", True):
        if checker is not None:
            painter.fillRect(rect, checker)
        return
    if plain(lvl):
        painter.fillRect(rect, QColor(lvl.get("design_fill") or FILL))
        return
    p = params(lvl)
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    if p.get("fill_type", "solid") == "solid":
        painter.fillPath(clip_path(rect, lvl), QColor(*[round(v * 255) for v in assets.to_rgba(p["color"])]))
    else:
        _draw(painter, rect, dict(p, stroke_on=False), "fill")
    painter.restore()


def draw_stroke(painter, rect, lvl):
    """The artboard's outline over rect, when it has one."""
    d = lvl.get("design_paint") or {}
    if not d.get("stroke_on") or not float(d.get("stroke", 0) or 0):
        return
    p = params(lvl)
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    _draw(painter, rect, p, "stroke")
    painter.restore()


def reach(lvl):
    """How far (artboard px) its outline reaches past its edge."""
    d = lvl.get("design_paint") or {}
    return assets.overflow(params(lvl)) if d.get("stroke_on") else 0.0


def opacity(lvl):
    v = lvl.get("design_opacity", 1.0)
    try:
        return min(1.0, max(0.0, float(1.0 if v is None else v)))
    except (TypeError, ValueError):
        return 1.0


def picture(lvl, img, fill=True, whole=False):
    """img (the artboard's layers, its size) laid on its fill, cut to its rounded corners, its outline over it - fill False:
    the layers alone - and at its opacity: a new QImage as big (what lies past the edge - an outline outside - is not in
    it). whole: img is all of that already (document.board_view: the artboard with its effects): only its opacity is put on."""
    from PySide6.QtGui import QImage
    if not whole:
        img = _laid(lvl, img, fill)
    k = opacity(lvl) if fill else 1.0
    if k >= 1.0:
        return img
    out = QImage(img.size(), QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setOpacity(k)
    p.drawImage(0, 0, img)
    p.end()
    return out


def _laid(lvl, img, fill=True):
    """img (the artboard's layers, its size) laid on its fill, cut to its rounded corners, its outline over it: a new
    QImage as big (what lies past the edge - an outline outside - is not in it)."""
    from PySide6.QtGui import QImage
    out = QImage(img.size(), QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.transparent)
    rect = QRectF(0, 0, img.width(), img.height())
    p = QPainter(out)
    if fill:
        draw_fill(p, rect, lvl)
    if radius(lvl) > 0 and lvl.get("design_clip", True):
        p.setClipPath(clip_path(rect, lvl))
    p.drawImage(0, 0, img)
    p.setClipping(False)
    draw_stroke(p, rect, lvl)
    p.end()
    return out
