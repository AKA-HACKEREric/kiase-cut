"""Monochrome icons: icon(name) -> QIcon. Those in look/glyphs/<name>.svg (drawn in Lunacy: white shapes on a 128 x 128 board with a
translucent black background square) are drawn from the file, the white replaced by the ink; the rest with QPainter on a 24-unit grid.

In the UI's light grey, with a dimmer copy for disabled buttons and a dark copy for checked (light) buttons.
"""
import os
import re

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtSvg import QSvgRenderer

INK, DIM, DARK = "#ffffff", "#80ffffff", "#151517"      # (disabled: white at half strength)
_cache = {}
GLYPHS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "look", "glyphs")
_svg = {}


def _glyph(name):
    """The text of look/glyphs/<name>.svg without its background square, or None."""
    if name not in _svg:
        try:
            with open(os.path.join(GLYPHS, name + ".svg"), encoding="utf-8") as fh:
                _svg[name] = re.sub(r'<rect[^>]*fill="#000000"[^>]*/>', "", fh.read())
        except OSError:
            _svg[name] = None
    return _svg[name]


def picture(name, width, height):
    """look/glyphs/<name>.svg as it is drawn (its own colours; a picture, not an ink glyph), at width x height."""
    pm = QPixmap(width, height)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    QSvgRenderer(os.path.join(GLYPHS, name + ".svg")).render(p, QRectF(0, 0, width, height))
    p.end()
    return pm


def _draw_glyph(p, text, ink, size):
    """The glyph over (0, 0, size, size); its white is the ink, a QColor (what lies out of the board is cut, as the board does)."""
    p.save()
    p.setClipRect(QRectF(0, 0, size, size))
    p.setOpacity(ink.alphaF())
    QSvgRenderer(QByteArray(text.replace("#FFFFFF", ink.name()).encode())).render(p, QRectF(0, 0, size, size))
    p.restore()


def _poly(p, pts):
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))


def _draw(p, name):
    pen = p.pen()
    if name == "play":
        _poly(p, [(7, 5), (19, 12), (7, 19)])
    elif name == "pause":
        p.drawRect(QRectF(7, 5, 3.5, 14))
        p.drawRect(QRectF(13.5, 5, 3.5, 14))
    elif name in ("prev", "next"):
        s = 1 if name == "next" else -1
        _poly(p, [(12 - 5 * s, 6), (12 + 4 * s, 12), (12 - 5 * s, 18)])
        p.drawRect(QRectF(12 + 4.5 * s - (0 if s > 0 else 2), 6, 2, 12))
    elif name in ("start", "end"):
        s = 1 if name == "end" else -1
        for dx in (-4, 3):
            _poly(p, [(12 + (dx - 3) * s, 6), (12 + (dx + 4) * s, 12), (12 + (dx - 3) * s, 18)])
        p.drawRect(QRectF(12 + 7.5 * s - (0 if s > 0 else 2), 6, 2, 12))
    elif name == "guides":                              # (the frame and handles drawn over the picture)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 1.6, Qt.DashLine))
        p.drawRect(QRectF(5, 6, 14, 12))
        p.setPen(Qt.NoPen)
        p.setBrush(pen.color())
        for x, y in ((5, 6), (19, 6), (5, 18), (19, 18)):
            p.drawRect(QRectF(x - 2, y - 2, 4, 4))
    elif name == "outside":                             # (a picture running over the edge of the canvas frame)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 1.6))
        p.drawRect(QRectF(7, 7, 10, 10))
        p.setPen(QPen(pen.color(), 1.6, Qt.DashLine))
        p.drawRect(QRectF(3, 3, 18, 18))
    elif name == "fullscreen":
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 2))
        for x, y, dx, dy in ((4, 4, 1, 1), (20, 4, -1, 1), (4, 20, 1, -1), (20, 20, -1, -1)):
            p.drawPolyline(QPolygonF([QPointF(x, y + 5 * dy), QPointF(x, y), QPointF(x + 5 * dx, y)]))
    elif name == "leave_fullscreen":                       # (the corners turned inwards)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 2))
        for x, y, dx, dy in ((9, 9, -1, -1), (15, 9, 1, -1), (9, 15, -1, 1), (15, 15, 1, 1)):
            p.drawPolyline(QPolygonF([QPointF(x, y + 5 * dy), QPointF(x, y), QPointF(x + 5 * dx, y)]))
    elif name in ("undo", "redo"):
        s = 1 if name == "redo" else -1
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 2))
        path = QPainterPath(QPointF(12 + 6 * s, 10))
        path.cubicTo(QPointF(12 + 2 * s, 5), QPointF(12 - 7 * s, 6), QPointF(12 - 7 * s, 13))
        path.cubicTo(QPointF(12 - 7 * s, 18), QPointF(12 - 2 * s, 19), QPointF(12 + 1 * s, 19))
        p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(pen.color())
        _poly(p, [(12 + 9 * s, 11), (12 + 7 * s, 4), (12 + 2 * s, 9.5)])
    elif name == "lock":                                   # a padlock
        p.drawRoundedRect(QRectF(5.5, 10.5, 13, 10), 1.5, 1.5)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 2.2))
        shackle = QPainterPath(QPointF(8.2, 10.5))
        shackle.lineTo(8.2, 8)
        shackle.cubicTo(8.2, 2.8, 15.8, 2.8, 15.8, 8)
        shackle.lineTo(15.8, 10.5)
        p.drawPath(shackle)
    elif name == "save":                                   # a floppy disk
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 2))
        p.drawPolygon(QPolygonF([QPointF(5, 4), QPointF(16, 4), QPointF(20, 8), QPointF(20, 20), QPointF(5, 20)]))
        p.drawRect(QRectF(8, 4, 7, 5))                    # the shutter
        p.drawRect(QRectF(8, 13, 8, 7))                   # the label
    elif name == "blade":                                  # razor blade (split)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 2))
        p.drawLine(QPointF(12, 3), QPointF(12, 21))
        p.setPen(Qt.NoPen)
        p.setBrush(pen.color())
        _poly(p, [(6, 7), (11, 9.5), (6, 12)])
        _poly(p, [(18, 12), (13, 14.5), (18, 17)])
    elif name == "trash":
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 2))
        p.drawLine(QPointF(5, 7), QPointF(19, 7))
        p.drawLine(QPointF(10, 4.5), QPointF(14, 4.5))
        p.drawPolyline(QPolygonF([QPointF(7, 7), QPointF(8, 20), QPointF(16, 20), QPointF(17, 7)]))
        p.drawLine(QPointF(10.5, 10), QPointF(10.5, 17))
        p.drawLine(QPointF(13.5, 10), QPointF(13.5, 17))
    elif name == "clock":
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawEllipse(QRectF(4, 4, 16, 16))
        p.drawPolyline(QPolygonF([QPointF(12, 7.5), QPointF(12, 12), QPointF(15.2, 14)]))
    elif name == "source":                                 # (a camera: a picture that comes from outside)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawRoundedRect(QRectF(3.5, 7, 11.5, 10), 2, 2)
        p.drawPolyline(QPolygonF([QPointF(15, 11), QPointF(20.5, 8), QPointF(20.5, 16), QPointF(15, 13)]))
    elif name == "text":
        p.drawRect(QRectF(5, 5, 14, 3))
        p.drawRect(QRectF(10.5, 5, 3, 14))
    elif name.startswith("shape:"):                        # a built-in shape (assets.py), as its own outline
        more = name.endswith("+")                          # (+: with a corner that says there is more to choose from: a tool's)
        _draw_shape(p, name[6:].rstrip("+"), 14 if more else 16, 10.5 if more else 12)
        if more:
            p.setPen(Qt.NoPen)
            p.setBrush(pen.color())
            _poly(p, [(22.5, 22.5), (22.5, 16), (16, 22.5)])
    elif name == "select":                                 # the arrow of the selection tool
        p.setBrush(pen.color())
        _poly(p, [(7, 4), (7, 19), (11, 15), (14, 21), (16.5, 20), (13.5, 14), (19, 14)])
    elif name == "shape":                                  # a square and a circle
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(4, 4, 10, 10))
        p.drawEllipse(QRectF(10, 10, 10, 10))
    elif name == "mask":                                   # a dashed frame round a picture
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 1.6, Qt.DashLine))
        p.drawRect(QRectF(4, 4, 16, 16))
        p.setPen(pen)
        p.drawEllipse(QRectF(8.5, 8.5, 7, 7))
    elif name == "magnet":                                 # snapping
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 3.2, Qt.SolidLine, Qt.FlatCap))
        path = QPainterPath(QPointF(6.5, 5))
        path.lineTo(6.5, 12)
        path.arcTo(QRectF(6.5, 6.5, 11, 11), 180, 180)
        path.lineTo(17.5, 5)
        p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(pen.color())
        p.drawRect(QRectF(4.9, 3, 3.2, 3))
        p.drawRect(QRectF(15.9, 3, 3.2, 3))
    elif name == "plus":
        p.drawRect(QRectF(11, 5, 2.4, 14))
        p.drawRect(QRectF(5, 10.8, 14, 2.4))
    elif name == "close":
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 2.2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(7, 7), QPointF(17, 17))
        p.drawLine(QPointF(17, 7), QPointF(7, 17))
    elif name == "float":                                  # a window over another (a floating panel)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 2))
        p.drawRect(QRectF(9, 4, 11, 10))
        p.drawPolyline(QPolygonF([QPointF(6, 9), QPointF(4, 9), QPointF(4, 20), QPointF(15, 20), QPointF(15, 17)]))
    elif name == "back":
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 2))
        p.drawPolyline(QPolygonF([QPointF(11, 6), QPointF(5, 12), QPointF(11, 18)]))
        p.drawLine(QPointF(5, 12), QPointF(19, 12))
    elif name == "height":                                 # track height
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 2))
        p.drawLine(QPointF(12, 4), QPointF(12, 20))
        p.drawPolyline(QPolygonF([QPointF(8, 8), QPointF(12, 4), QPointF(16, 8)]))
        p.drawPolyline(QPolygonF([QPointF(8, 16), QPointF(12, 20), QPointF(16, 16)]))
    elif name == "link":                                   # two chain links (X / Y scale linked)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 2))
        p.translate(12, 12)
        p.rotate(-45)
        p.drawRoundedRect(QRectF(-9, -3.2, 10, 6.4), 3.2, 3.2)
        p.drawRoundedRect(QRectF(-1, -3.2, 10, 6.4), 3.2, 3.2)
    elif name.startswith("text_"):                        # text alignment: lines of a paragraph
        how = name[5:]
        for i, (y, w) in enumerate(((6, 16), (10, 11), (14, 16), (18, 9))):
            if how == "justify":
                w = 9 if i == 3 else 16
            x = {"left": 4, "justify": 4, "right": 20 - w}.get(how, 12 - w / 2)
            p.drawRect(QRectF(x, y - 1, w, 2))
    elif name.startswith("valign_"):                      # vertical text alignment: arrows to a line (Lunacy's)
        how = name[7:]
        y = {"top": 4, "middle": 12, "bottom": 20}[how]
        p.drawRect(QRectF(5, y - 1, 14, 2))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 1.6))
        ends = {"top": ((20, 7),), "middle": ((3, 9), (21, 15)), "bottom": ((4, 17),)}[how]
        for y0, y1 in ends:                               # a stem from y0, its head at y1
            d = 1 if y1 > y0 else -1
            p.drawLine(QPointF(12, y0), QPointF(12, y1))
            p.drawPolyline(QPolygonF([QPointF(9, y1 - 3 * d), QPointF(12, y1), QPointF(15, y1 - 3 * d)]))
    elif name.startswith("align_"):                       # Lunacy's align buttons: a line, two bars
        how = name[6:]
        if how in ("left", "hcenter", "right"):
            x = {"left": 4, "hcenter": 12, "right": 20}[how]
            p.drawRect(QRectF(x - 1, 3, 2, 18))
            for y, w in ((6, 13), (14, 8)):
                x0 = {"left": 6, "hcenter": 12 - w / 2, "right": 18 - w}[how]
                p.drawRect(QRectF(x0, y, w, 4))
        else:
            y = {"top": 4, "vcenter": 12, "bottom": 20}[how]
            p.drawRect(QRectF(3, y - 1, 18, 2))
            for x, h in ((6, 13), (14, 8)):
                y0 = {"top": 6, "vcenter": 12 - h / 2, "bottom": 18 - h}[how]
                p.drawRect(QRectF(x, y0, 4, h))
    elif name == "spacing":                                # bars with even gaps between them
        for x in (3, 10.5, 18):
            p.drawRect(QRectF(x, 6, 3, 12))
        p.setPen(QPen(pen.color(), 1.4))
        for x in (7.5, 15):
            p.drawLine(QPointF(x - 1.2, 12), QPointF(x + 1.2, 12))
    elif name == "follow":                                 # the playhead and an arrow along: the view goes with it
        p.drawRect(QRectF(4.5, 4, 2.4, 16))
        p.drawRect(QRectF(9.5, 10.8, 6, 2.4))
        _poly(p, [(14.5, 7), (21, 12), (14.5, 17)])
    elif name == "timeline":
        for y, x0, x1 in ((6, 4, 14), (11, 8, 20), (16, 4, 17)):
            p.drawRoundedRect(QRectF(x0, y - 1.6, x1 - x0, 3.2), 1, 1)


def icon(name, size=24, on=INK):
    """The icon name; on: its ink while the button is checked - light for the tool buttons (their checked
    background is dark), DARK for a plain button (its checked background is light)."""
    key = (name, size, on)
    if key in _cache:
        return _cache[key]
    ic = QIcon()
    for mode, color in ((QIcon.Normal, INK), (QIcon.Disabled, DIM), (QIcon.Selected, DARK)):
        for state in (QIcon.Off, QIcon.On):
            pm = QPixmap(size * 2, size * 2)              # drawn at 2x for high-dpi screens
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            ink = QColor(on if state == QIcon.On and mode == QIcon.Normal else color)
            glyph = _glyph(name)
            if glyph:
                _draw_glyph(p, glyph, ink, size * 2)
            else:
                p.scale(size * 2 / 24, size * 2 / 24)
                p.setPen(QPen(ink, 1))
                p.setBrush(ink)
                _draw(p, name)
            p.end()
            pm.setDevicePixelRatio(2)
            ic.addPixmap(pm, mode, state)
    _cache[key] = ic
    return ic


def _draw_shape(p, key, size=16, centre=12):
    """The 內建素材 shape `key` small, on the 24 grid: its outline filled, or only outlined when the shape is a frame."""
    from .. import assets, vector
    pen = p.pen()
    a = assets.get("shape." + key)
    if a is None or a.family == "grid":
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 1.4))
        o = centre - size / 2
        p.drawRect(QRectF(o, o, size, size))
        for i in (o + size / 3, o + size * 2 / 3):
            p.drawLine(QPointF(i, o), QPointF(i, o + size))
            p.drawLine(QPointF(o, i), QPointF(o + size, i))
        return
    q = assets.at(assets.make(a, "#ffffff", "#000000", 1080, 1080), 0)
    w, h = (200.0, 200.0) if key not in ("line", "arrow", "parallelogram") else (200.0, 200.0 if key != "line" else 24.0)
    path = vector.parse_d(assets.outline_d(q, w, h))
    box = path.boundingRect()
    if box.isEmpty():
        return
    k = size / max(box.width(), box.height())
    p.save()
    p.translate(centre, centre)
    p.scale(k, k)
    p.translate(-box.center())
    if q.get("fill", True) and not q.get("stroke_on"):
        p.setBrush(pen.color())
        p.setPen(Qt.NoPen)
    else:
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pen.color(), 1.6 / k))
    p.drawPath(path)
    p.restore()


def _diamond(p, state):
    """A keyframe on the 24 grid: an outline with ＋ (none here: click adds one), filled (one
    here), or its left half filled (some of the selected clips have one)."""
    ink = p.pen().color()
    pts = [(12, 3), (21, 12), (12, 21), (3, 12)]
    if state == "on":
        p.setPen(Qt.NoPen)
        _poly(p, pts)
        return
    if state == "some":
        p.setPen(Qt.NoPen)
        _poly(p, [(12, 3), (12, 21), (3, 12)])
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(ink, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    _poly(p, [(12, 4), (20, 12), (12, 20), (4, 12)])
    if state == "off":
        p.drawLine(QPointF(12, 8.5), QPointF(12, 15.5))
        p.drawLine(QPointF(8.5, 12), QPointF(15.5, 12))


def key_icon(state, color=INK, size=16):
    """The ◆ button of an animatable value: state "off" / "on" / "some" (_diamond), in color
    (dim when the button is disabled)."""
    key = ("key", state, color, size)
    if key in _cache:
        return _cache[key]
    ic = QIcon()
    for mode, ink in ((QIcon.Normal, color), (QIcon.Disabled, DIM)):
        pm = QPixmap(size * 2, size * 2)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        glyph = _glyph("keyframe-" + state)
        if glyph:
            _draw_glyph(p, glyph, QColor(ink), size * 2)
        else:
            p.scale(size * 2 / 24, size * 2 / 24)
            p.setPen(QPen(QColor(ink), 1))
            p.setBrush(QColor(ink))
            _diamond(p, state)
        p.end()
        pm.setDevicePixelRatio(2)
        ic.addPixmap(pm, mode)
    _cache[key] = ic
    return ic


def marker_icon(kind, at_start=False, width=40, height=16):
    """A line with end mark `kind` (dashes.MARKERS key) on it, as the 起點端點 / 終點端點 lists show it: the mark at the right
    (the end) or at the left (`at_start`)."""
    key = ("marker", kind, at_start, width, height)
    if key in _cache:
        return _cache[key]
    from .. import vector
    from PySide6.QtGui import QPainterPathStroker
    ic = QIcon()
    for mode, color in ((QIcon.Normal, INK), (QIcon.Disabled, DIM), (QIcon.Selected, DARK)):
        k = 2
        pm = QPixmap(width * k, height * k)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(k, k)
        line = QPainterPath(QPointF(4.0, height / 2))
        line.lineTo(QPointF(width - 4.0, height / 2))
        body, heads = vector.ends_of(line, kind if at_start else "none", "none" if at_start else kind, 110.0, 110.0, 2.0)
        st = QPainterPathStroker()
        st.setWidth(2.0)
        st.setCapStyle(Qt.FlatCap)
        p.fillPath(st.createStroke(body), QColor(color))
        p.fillPath(heads, QColor(color))
        p.end()
        pm.setDevicePixelRatio(k)
        ic.addPixmap(pm, mode, QIcon.Off)
    _cache[key] = ic
    return ic


def marker_choice_icon(q, choice):
    """The icon of choice `choice` of menu parameter q when q is a list of end marks (箭頭端點's 起點 / 終點), else None."""
    from .. import dashes
    names = dict(dashes.MARKERS)
    if not q.items or list(q.items) != list(names):
        return None
    return marker_icon(names.get(choice, "none"), str(q.name).split(".")[-1] == "start")
