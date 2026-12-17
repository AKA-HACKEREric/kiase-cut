"""A window frame for dialogs where the system gives none (Android): a title bar (after Kilo's window: the title centred, a slanted ✕
button) that closes the dialog, the bar dragged to move it, and an outline, so a question or the project manager is a window and not a patch of colour over the program.

install() watches for dialogs being made ready to show: each top-level QDialog that is not frameless already (nor a popup) is made
frameless, its contents moved down by the bar's height, and a Bar and an Outline laid over it as children (so nothing in the dialog's
own layout changes).
"""
from PySide6.QtCore import QElapsedTimer, QEvent, QObject, QPoint, QPointF, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen, QPolygon, QPolygonF, QRegion
from PySide6.QtWidgets import QApplication, QDialog, QLayout, QMessageBox, QWidget

from . import appevents

BAR_H = 32               # the title bar's height
BTN_W = 64               # the ✕ button's width at its top edge
SKEW = 0.5774            # tan 30 degrees: the button's left edge leans this far per pixel of height
OUTLINE = 2
ICON = 6                 # half the width of the ✕
GRIP = 26                # the resize handle's side at the bottom right
STEP = 8                 # the size follows the finger in steps of this many pixels (fewer sizes to lay out)
EVERY = 33               # ms: the dialog is resized at most this often while the handle is dragged (each size lays out all of its contents)


class Bar(QWidget):
    """The title bar after Kilo's window: the title centred, a slanted button at the right (it turns white under the finger or mouse)."""

    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.drag = None                                       # (global press, dialog position) while it is moved
        self.last = None                                       # the finger's last reading
        self.down = self.over = False                          # the ✕ is pressed / under the mouse
        self.setFixedHeight(BAR_H)
        self.setMouseTracking(True)
        dialog.windowTitleChanged.connect(lambda _t: self.update())

    def close_shape(self):
        h, w = self.height(), self.width()
        k = h * SKEW
        return QPolygonF([QPointF(w - BTN_W, 0), QPointF(w, 0), QPointF(w, h), QPointF(w - BTN_W + k, h)])

    def on_close(self, pos):
        return self.close_shape().containsPoint(QPointF(pos), Qt.OddEvenFill)

    def paintEvent(self, e):
        pal = self.palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), pal.color(QPalette.Window).lighter(145))
        text = pal.color(QPalette.WindowText)
        font = QFont(self.font())
        p.setFont(font)
        p.setPen(text)
        shown = QApplication.applicationDisplayName()
        title = self.dialog.windowTitle() or (shown if shown and shown != "kiasecut" else "KiaseCut")    # (kiasecut: the data folder's name, main_window.name_application)
        room = self.width() - 2 * BTN_W - 8
        p.drawText(QRect((self.width() - room) // 2, 0, room, self.height()), Qt.AlignCenter,
                   p.fontMetrics().elidedText(title, Qt.ElideRight, room))
        hot = self.down or self.over
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 255 if hot else 30))
        p.drawPolygon(self.close_shape())
        c = QPointF(self.width() - BTN_W / 2 + self.height() * SKEW / 4, self.height() / 2)
        p.setPen(QPen(QColor("#111114") if hot else text, 1.8, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(c.x() - ICON, c.y() - ICON), QPointF(c.x() + ICON, c.y() + ICON))
        p.drawLine(QPointF(c.x() - ICON, c.y() + ICON), QPointF(c.x() + ICON, c.y() - ICON))

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        if self.on_close(e.position().toPoint()):
            self.down = True
            self.update()
        else:
            self.drag, self.last = (e.globalPosition().toPoint(), self.dialog.pos()), None

    def mouseMoveEvent(self, e):
        over = self.on_close(e.position().toPoint())
        if over != self.over:
            self.over = over
            self.update()
        if self.drag is not None:
            start, pos = self.drag
            # (where the finger is comes from the window's position when the event was made, which lags the one asked for, now
            # by one step and then by none: the two last readings are averaged, or the window shakes as it follows the finger)
            g = e.globalPosition()
            seen, self.last = (g if self.last is None else (g + self.last) / 2), g
            at = pos + seen.toPoint() - start
            screen = self.dialog.screen().availableGeometry()
            at.setX(max(screen.left() - self.dialog.width() + BTN_W, min(at.x(), screen.right() - BTN_W)))
            at.setY(max(screen.top(), min(at.y(), screen.bottom() - BAR_H)))
            self.dialog.move(at)

    def leaveEvent(self, e):
        self.over = False
        self.update()

    def mouseReleaseEvent(self, e):
        closing = self.down and self.on_close(e.position().toPoint())
        self.down, self.drag = False, None
        self.update()
        if closing and e.button() == Qt.LeftButton:
            self.dialog.reject()


class Grip(QWidget):
    """The handle at the bottom right of a dialog that can be resized (a finger has no window edge to take hold of): dragged, it
    makes the dialog bigger or smaller, within what its contents need, what the dialog allows and the screen."""

    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.drag = None                                       # (global press, dialog size) while it is dragged
        self.want = None                                       # the size the finger asks for, not yet given
        self.clock = QElapsedTimer()
        self.later = QTimer(self)
        self.later.setSingleShot(True)
        self.later.timeout.connect(self.apply)
        self.setFixedSize(GRIP, GRIP)
        self.setMask(QRegion(QPolygon([QPoint(GRIP, 0), QPoint(GRIP, GRIP), QPoint(0, GRIP)])))     # (only the corner's half takes touches: a button near it stays one)
        self.setCursor(Qt.SizeFDiagCursor)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        hot = self.drag is not None
        ink = QColor(self.palette().color(QPalette.WindowText))
        ink.setAlpha(255 if hot else 150)
        p.setPen(Qt.NoPen)
        p.setBrush(ink)
        e = GRIP - OUTLINE                                     # (inside the outline)
        p.drawPolygon(QPolygonF([QPointF(e, 2), QPointF(e, e), QPointF(2, e)]))      # a filled triangle in the corner

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.drag, self.want = (e.globalPosition().toPoint(), self.dialog.size()), None
            self.update()

    def mouseMoveEvent(self, e):
        if self.drag is None:
            return
        start, size = self.drag
        d = e.globalPosition().toPoint() - start               # (the dialog's top left stays put: the reading has no lag)
        self.want = self.limit(QSize(round((size.width() + d.x()) / STEP) * STEP, round((size.height() + d.y()) / STEP) * STEP))
        if self.later.isActive():
            return
        wait = EVERY - self.clock.elapsed() if self.clock.isValid() else 0
        if wait <= 0:
            self.apply()
        else:
            self.later.start(wait)

    def apply(self):
        """Give the dialog the size asked for (once per EVERY ms: laying out its contents is the cost)."""
        want, self.want = self.want, None
        if want is not None and want != self.dialog.size():
            self.dialog.resize(want)
            self.clock.restart()

    def mouseReleaseEvent(self, e):
        self.later.stop()
        if self.drag is not None:
            self.apply()                                       # (where the finger ended)
        self.drag = None
        self.update()

    def limit(self, size):
        """size inside what the dialog may be: not smaller than its contents need, not bigger than it allows or the screen."""
        d = self.dialog
        low = d.minimumSizeHint().expandedTo(d.minimumSize())
        screen = d.screen().availableGeometry()
        high = d.maximumSize().boundedTo(screen.size())
        return size.expandedTo(low).boundedTo(high.expandedTo(low))


class Outline(QWidget):
    """The dialog's border, drawn over its contents (the mouse goes through it)."""

    def __init__(self, dialog):
        super().__init__(dialog)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setPen(QPen(QColor(255, 255, 255, 60), OUTLINE))
        p.drawRect(self.rect().adjusted(OUTLINE // 2, OUTLINE // 2, -OUTLINE // 2 - 1, -OUTLINE // 2 - 1))


class _Frame(QObject):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.bar, self.outline, self.grip = Bar(dialog), Outline(dialog), Grip(dialog)
        m = dialog.contentsMargins()
        dialog.setContentsMargins(m.left() + OUTLINE, m.top() + BAR_H, m.right() + OUTLINE, m.bottom() + OUTLINE)
        dialog.installEventFilter(self)
        self.place()

    def place(self):
        d = self.dialog
        self.bar.setGeometry(OUTLINE, OUTLINE, max(0, d.width() - 2 * OUTLINE), BAR_H - OUTLINE)
        self.outline.setGeometry(0, 0, d.width(), d.height())
        self.outline.raise_()
        self.bar.raise_()
        self.grip.setVisible(resizable(d))
        self.grip.move(d.width() - GRIP, d.height() - GRIP)
        self.grip.raise_()

    def eventFilter(self, obj, e):
        if obj is self.dialog and e.type() in (QEvent.Resize, QEvent.Show, QEvent.ChildAdded, QEvent.LayoutRequest):
            self.place()
        return False


def resizable(dialog):
    """Whether the dialog's size can change: not a fixed size, not a layout that fixes it, not a message box (those fit their text)."""
    if isinstance(dialog, QMessageBox) or dialog.minimumSize() == dialog.maximumSize():
        return False
    lay = dialog.layout()
    return lay is None or lay.sizeConstraint() != QLayout.SetFixedSize


def frame(dialog):
    """Give dialog the frame (once)."""
    if dialog.property("kcFramed"):
        return
    dialog.setProperty("kcFramed", True)
    dialog.setWindowFlag(Qt.FramelessWindowHint, True)
    _Frame(dialog)


def install():
    def polished(obj, e):
        if isinstance(obj, QDialog) and obj.isWindow() and not obj.property("kcFramed") \
                and obj.windowType() != Qt.Popup and not obj.windowFlags() & Qt.FramelessWindowHint:
            frame(obj)
        return False
    appevents.watch(QApplication.instance(), [QEvent.Polish], polished)
