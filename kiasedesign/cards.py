"""Cards: panels that float over the canvas with a gap round them (Lunacy v15's look; square corners, as the user wants).
The canvas fills the window behind them.

KiaseCut's dock system (ui/docks.py) has no such thing - a panel is beside the picture, never over it - so the cards are
plain child widgets of the stage (window.Stage), placed by hand in its resizeEvent (WALLS.md #1).
"""
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QApplication, QFrame, QWidget

from kiasecut import theme

RADIUS = 0
GAP = 8


class Card(QWidget):
    """A panel drawn in the theme's colours (they follow a theme change: painted, not in a style sheet)."""

    def __init__(self, name, parent=None):
        super().__init__(parent)
        self.setObjectName("card_" + name)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        # (it paints every pixel of itself: Qt then leaves it out of what the canvas under it dirties - a pan, a zoom,
        # a drag step no longer repaints the layer panel's rows and every button on the cards, 20 ms a step)
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.fillRect(r, theme.q("panel"))
        p.setPen(QPen(theme.q("border"), 1))
        p.drawRect(r)


class Grip(QWidget):
    """A strip along a card's right (or, vertical, bottom) edge: dragging it changes the card's width / height (moved(d))."""
    moved = Signal(int)

    def __init__(self, parent, vertical=False):
        super().__init__(parent)
        self.vertical = vertical
        self.setCursor(Qt.SizeVerCursor if vertical else Qt.SizeHorCursor)
        (self.setFixedHeight if vertical else self.setFixedWidth)(6)
        self._x = None

    def _pos(self, e):
        g = e.globalPosition()
        return g.y() if self.vertical else g.x()

    def mousePressEvent(self, e):
        self._x = self._pos(e)

    def mouseMoveEvent(self, e):
        if self._x is not None:
            x = self._pos(e)
            self.moved.emit(round(x - self._x))
            self._x = x

    def mouseReleaseEvent(self, e):
        self._x = None


_glyphs = {}


def glyph_icon(text, size=20):
    """An icon drawn from a character: the tools KiaseCut's icon set has none for (zoom, eyedropper, hand, slice, image, pencil...)."""
    key = (text, size, theme.hex("text"))
    if key not in _glyphs:
        ic = QIcon()
        for mode, role in ((QIcon.Normal, "text"), (QIcon.Disabled, "text_faint")):
            pm = QPixmap(size * 2, size * 2)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            f = QFont()
            f.setPixelSize(round(size * 1.5))
            p.setFont(f)
            p.setPen(QColor(theme.hex(role)))
            p.drawText(pm.rect(), Qt.AlignCenter, text)
            p.end()
            pm.setDevicePixelRatio(2)
            ic.addPixmap(pm, mode)
        _glyphs[key] = ic
    return _glyphs[key]


_drawn = {}


def drawn_icon(name, size=16, ink=None):
    """Icons drawn with lines (KiaseCut's set has none of these; LayerRow shows ● / · as text: WALLS.md #12):
    eye, eye_off, lock, unlock, trash, styles, plus, portrait, landscape, fit, corners, smooth, link, unlink, flip_h, flip_v,
    copy, expand, close, drop, solid, linear, radial, angular, diamond, image, reset, settings, bool_union, bool_subtract,
    bool_intersect, bool_xor, flatten. ink: the colour to draw it in (a menu's text colour: menus are dark), else the theme's."""
    key = (name, size, theme.hex("text"), ink)
    if key in _drawn:
        return _drawn[key]
    ic = QIcon()
    for mode, role in ((QIcon.Normal, "text"), (QIcon.Disabled, "text_faint"), (QIcon.Active, "text")):
        pm = QPixmap(size * 2, size * 2)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(size * 2 / 16, size * 2 / 16)
        col = QColor(ink) if ink is not None and role != "text_faint" else QColor(theme.hex(role))
        p.setPen(QPen(col, 1.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        _draw(p, name, col)
        p.end()
        pm.setDevicePixelRatio(2)
        ic.addPixmap(pm, mode)
    _drawn[key] = ic
    return ic


def _draw(p, name, ink):
    P = QPointF
    if name in ("eye", "eye_off"):
        path = QPainterPath(P(1.5, 8))
        path.quadTo(P(8, 1.5), P(14.5, 8))
        path.quadTo(P(8, 14.5), P(1.5, 8))
        p.drawPath(path)
        p.drawEllipse(P(8, 8), 2.2, 2.2)
        if name == "eye_off":
            p.drawLine(P(3, 13), P(13, 3))
    elif name in ("lock", "unlock"):
        p.drawRoundedRect(QRectF(3.5, 7.5, 9, 6.5), 1, 1)
        path = QPainterPath(P(5.5, 7.5))
        path.lineTo(P(5.5, 5))
        path.arcTo(QRectF(5.5, 2, 5, 5), 180, -180)
        if name == "lock":
            path.lineTo(P(10.5, 7.5))
        p.drawPath(path)
    elif name == "trash":
        p.drawLine(P(3, 4.5), P(13, 4.5))
        p.drawLine(P(6.5, 4.5), P(6.5, 2.5))
        p.drawLine(P(6.5, 2.5), P(9.5, 2.5))
        p.drawLine(P(9.5, 2.5), P(9.5, 4.5))
        p.drawPolyline(QPolygonF([P(4.5, 4.5), P(5.2, 14), P(10.8, 14), P(11.5, 4.5)]))
    elif name == "styles":
        for i in range(4):
            p.drawEllipse(P(5 + 6 * (i % 2), 5 + 6 * (i // 2)), 2.3, 2.3)
    elif name == "plus":
        p.drawLine(P(8, 3), P(8, 13))
        p.drawLine(P(3, 8), P(13, 8))
    elif name == "portrait":
        p.drawRect(QRectF(5, 2.5, 6, 11))
    elif name == "landscape":
        p.drawRect(QRectF(2.5, 5, 11, 6))
    elif name == "fit":
        for a, b, c in ((P(2.5, 6), P(2.5, 2.5), P(6, 2.5)), (P(10, 2.5), P(13.5, 2.5), P(13.5, 6)),
                        (P(13.5, 10), P(13.5, 13.5), P(10, 13.5)), (P(6, 13.5), P(2.5, 13.5), P(2.5, 10))):
            p.drawPolyline(QPolygonF([a, b, c]))
        p.drawRect(QRectF(5.5, 5.5, 5, 5))
    elif name == "corners":
        for a, b, c in ((P(2.5, 7), P(2.5, 2.5), P(7, 2.5)), (P(9, 2.5), P(13.5, 2.5), P(13.5, 7)),
                        (P(13.5, 9), P(13.5, 13.5), P(9, 13.5)), (P(7, 13.5), P(2.5, 13.5), P(2.5, 9))):
            p.drawPolyline(QPolygonF([a, b, c]))
    elif name == "smooth":
        path = QPainterPath(P(2.5, 13.5))
        path.lineTo(P(2.5, 8))
        path.cubicTo(P(2.5, 2.5), P(2.5, 2.5), P(8, 2.5))
        path.lineTo(P(13.5, 2.5))
        p.drawPath(path)
    elif name in ("link", "unlink"):
        p.drawRoundedRect(QRectF(2, 5.5, 6, 5), 2.5, 2.5)
        p.drawRoundedRect(QRectF(8, 5.5, 6, 5), 2.5, 2.5)
        if name == "unlink":
            p.drawLine(P(3, 14), P(13, 2))
    elif name == "flip_h":
        p.drawLine(P(8, 2), P(8, 14))
        p.drawPolygon(QPolygonF([P(6, 4), P(6, 12), P(2, 12)]))
        p.setBrush(ink)
        p.drawPolygon(QPolygonF([P(10, 4), P(10, 12), P(14, 12)]))
    elif name == "flip_v":
        p.drawLine(P(2, 8), P(14, 8))
        p.drawPolygon(QPolygonF([P(4, 6), P(12, 6), P(12, 2)]))
        p.setBrush(ink)
        p.drawPolygon(QPolygonF([P(4, 10), P(12, 10), P(12, 14)]))
    elif name == "copy":
        p.drawRect(QRectF(5.5, 5.5, 8, 8))
        p.drawPolyline(QPolygonF([P(3.5, 10.5), P(2.5, 10.5), P(2.5, 2.5), P(10.5, 2.5), P(10.5, 3.5)]))
    elif name == "expand":
        p.drawPolyline(QPolygonF([P(9, 2.5), P(13.5, 2.5), P(13.5, 7)]))
        p.drawPolyline(QPolygonF([P(7, 13.5), P(2.5, 13.5), P(2.5, 9)]))
        p.drawLine(P(13.5, 2.5), P(9, 7))
        p.drawLine(P(2.5, 13.5), P(7, 9))
    elif name == "close":
        p.drawLine(P(4, 4), P(12, 12))
        p.drawLine(P(12, 4), P(4, 12))
    elif name == "drop":
        path = QPainterPath(P(8, 2))
        path.cubicTo(P(13, 8), P(12, 14), P(8, 14))
        path.cubicTo(P(4, 14), P(3, 8), P(8, 2))
        p.drawPath(path)
    elif name == "solid":
        p.setBrush(ink)
        p.drawRect(QRectF(3, 3, 10, 10))
    elif name in ("linear", "radial", "angular", "diamond"):
        from PySide6.QtGui import QConicalGradient, QLinearGradient, QRadialGradient
        g = (QLinearGradient(3, 3, 13, 13) if name == "linear" else QRadialGradient(8, 8, 6) if name in ("radial", "diamond")
             else QConicalGradient(8, 8, 90))
        g.setColorAt(0, ink)
        g.setColorAt(1, QColor(0, 0, 0, 0))
        p.setBrush(g)
        if name == "diamond":
            p.drawPolygon(QPolygonF([P(8, 2), P(14, 8), P(8, 14), P(2, 8)]))
        else:
            p.drawRect(QRectF(3, 3, 10, 10))
    elif name == "image":
        p.drawRect(QRectF(2.5, 3.5, 11, 9))
        p.drawPolyline(QPolygonF([P(2.5, 11), P(6, 7.5), P(9, 10.5), P(11, 8.5), P(13.5, 11)]))
    elif name == "reset":
        path = QPainterPath()
        path.arcMoveTo(QRectF(3, 3, 10, 10), 120)
        path.arcTo(QRectF(3, 3, 10, 10), 120, 300)
        p.drawPath(path)
        p.drawPolyline(QPolygonF([P(3, 3.5), P(4.6, 6.2), P(7.3, 5)]))
    elif name == "settings":
        p.drawEllipse(P(8, 8), 2.5, 2.5)
        p.drawEllipse(P(8, 8), 5.5, 5.5)
    elif name.startswith("align_"):
        how = name[6:]
        p.setBrush(ink)
        if how in ("left", "hcenter", "right"):
            x = {"left": 2.5, "hcenter": 8, "right": 13.5}[how]
            p.drawLine(P(x, 1.5), P(x, 14.5))
            for y, w in ((3.5, 8), (9.5, 5)):
                left = {"left": 4, "hcenter": 8 - w / 2, "right": 12 - w}[how]
                p.drawRect(QRectF(left, y, w, 3))
        else:
            y = {"top": 2.5, "vcenter": 8, "bottom": 13.5}[how]
            p.drawLine(P(1.5, y), P(14.5, y))
            for x, h in ((3.5, 8), (9.5, 5)):
                top = {"top": 4, "vcenter": 8 - h / 2, "bottom": 12 - h}[how]
                p.drawRect(QRectF(x, top, 3, h))
    elif name in ("dist_h", "dist_v"):
        p.setBrush(ink)
        for k in (2.5, 13.5):
            p.drawLine(P(k, 2), P(k, 14)) if name == "dist_h" else p.drawLine(P(2, k), P(14, k))
        p.drawRect(QRectF(6.5, 4, 3, 8) if name == "dist_h" else QRectF(4, 6.5, 8, 3))
    elif name == "chevron":
        p.drawPolyline(QPolygonF([P(4, 6), P(8, 10), P(12, 6)]))
    elif name.startswith("bool_"):                       # 布林運算: the lower square and the upper one, what it keeps filled
        a, b = QPainterPath(), QPainterPath()
        a.addRect(QRectF(1.5, 1.5, 9, 9))
        b.addRect(QRectF(5.5, 5.5, 9, 9))
        keep = {"bool_union": lambda: a.united(b), "bool_subtract": lambda: a.subtracted(b),
                "bool_intersect": lambda: a.intersected(b), "bool_xor": lambda: a.united(b).subtracted(a.intersected(b))}[name]()
        p.fillPath(keep, ink)
        p.setPen(QPen(ink, 1.0))
        p.drawPath(a.united(b) if name == "bool_union" else a)
        if name != "bool_union":
            p.drawPath(b)
    elif name == "flatten":                              # 扁平化: one path, its points
        path = QPainterPath(P(2.5, 12.5))
        path.lineTo(P(5.5, 3))
        path.cubicTo(P(9, 2), P(14, 5), P(13.5, 9.5))
        path.lineTo(P(7.5, 13.5))
        path.closeSubpath()
        p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(ink)
        for q in (P(2.5, 12.5), P(5.5, 3), P(13.5, 9.5), P(7.5, 13.5)):
            p.drawRect(QRectF(q.x() - 1.5, q.y() - 1.5, 3, 3))


class Floating(QFrame):
    """A popup inside the window: a child of the main window, raised over everything, closed by a click outside it or Esc
    (and deleted then). Not a Qt.Popup window: those are separate windows the system places (on Wayland it decides
    where), and offscreen Qt closed one from inside its event loop as soon as the window was busy. KiaseCut's own
    inplace.Overlay works the same way but is modal (run() waits in an event loop of its own): WALLS.md #16."""
    closed = Signal()

    def __init__(self, anchor, name):
        win = anchor.window()
        super().__init__(win)
        self.setObjectName(name)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(theme.sheet(f"QFrame#{name} {{ background: @raised; border: 1px solid @border; }}"))
        self.anchor = anchor
        self.keep = None                # fn(global point) -> True: a click there does not close it (the gradient's handles)
        QApplication.instance().installEventFilter(self)

    def place(self, at_global):
        """Shown with its top left at global point at_global, kept inside the window."""
        win = self.parentWidget()
        self.adjustSize()
        p = win.mapFromGlobal(at_global)
        x = max(0, min(p.x(), win.width() - self.width()))
        y = max(0, min(p.y(), win.height() - self.height()))
        self.move(x, y)
        self.show()
        self.raise_()

    def place_beside(self, anchor, beside=None, gap=8):
        """Shown next to anchor: left of the widget beside (or of the anchor) with a gap, its top level with the anchor's,
        inside the window - shifted up near the bottom, flipped to the right when the left has no room."""
        win = self.parentWidget()
        self.adjustSize()
        a = QRect(anchor.mapTo(win, QPoint(0, 0)), anchor.size())
        b = QRect(beside.mapTo(win, QPoint(0, 0)), beside.size()) if beside is not None else a
        x = b.left() - gap - self.width()
        if x < gap:
            x = b.right() + gap + 1 if b.right() + gap + self.width() < win.width() - gap else gap
        y = max(gap, min(a.top(), win.height() - gap - self.height()))
        self.move(x, y)
        self.show()
        self.raise_()

    def eventFilter(self, obj, e):
        t = e.type()
        if t == QEvent.MouseButtonPress and self.isVisible() and not getattr(self, "_paused", False):
            at = e.globalPosition().toPoint()
            if not QRect(self.mapToGlobal(QPoint(0, 0)), self.size()).contains(at):
                if self.keep is not None and self.keep(at):
                    return False
                self.close()
                return True
        if t == QEvent.KeyPress and e.key() == Qt.Key_Escape and self.isVisible():
            self.close()
            return True
        return False

    def closeEvent(self, e):
        QApplication.instance().removeEventFilter(self)
        self.closed.emit()
        super().closeEvent(e)
