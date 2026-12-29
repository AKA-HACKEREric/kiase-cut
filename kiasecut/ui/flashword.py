"""A word in big letters over a widget, for a moment: what was just tried there cannot be done (只讀). Nothing under it is held up: the
mouse goes through it."""
from PySide6.QtCore import QEvent, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter
from PySide6.QtWidgets import QWidget

from . import motion

HOLD_MS = 700                                # how long it stands before it fades
SHADE = 170                                  # how dark it makes what is under it (0..255)
BIG, SMALL = 34, 12                          # px: the letters, as big as the widget has room for
SPACING = 0.18                               # between the letters, of their size


class FlashWord(QWidget):
    def __init__(self, over):
        super().__init__(over)
        self.word = ""
        self.level = 0.0                     # how much of it is there (0..1)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.NoFocus)
        self.hold = QTimer(self, singleShot=True, interval=HOLD_MS)
        self.fade = QVariantAnimation(self)
        self.fade.setStartValue(1.0)
        self.fade.setEndValue(0.0)
        self.fade.setDuration(motion.FADE_MS)
        self.fade.setEasingCurve(motion.out_curve())
        self.fade.valueChanged.connect(self._at)
        self.hold.timeout.connect(self.fade.start)
        over.installEventFilter(self)
        self.hide()

    def show_word(self, word):
        """Show it now, whole; again while it is there: it stands from the start."""
        self.fade.stop()
        self.word = word
        self.setGeometry(self.parentWidget().rect())
        self._at(1.0)
        self.show()
        self.raise_()
        self.hold.start()

    def _at(self, level):
        self.level = float(level)
        if self.level <= 0.0:
            self.hide()
        self.update()

    def eventFilter(self, over, e):
        if e.type() == QEvent.Resize and self.isVisible():
            self.setGeometry(over.rect())
        return False

    def _font(self):
        """The letters as big as fit in the width."""
        f = QFont(self.font())
        f.setBold(True)
        for px in range(BIG, SMALL - 1, -2):
            f.setPixelSize(px)
            f.setLetterSpacing(QFont.AbsoluteSpacing, px * SPACING)
            if QFontMetricsF(f).horizontalAdvance(self.word) <= self.width() * 0.9:
                break
        return f

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setOpacity(self.level)
        p.fillRect(self.rect(), QColor(0, 0, 0, SHADE))
        f = self._font()
        p.setFont(f)
        p.setPen(Qt.white)
        p.drawText(self.rect().adjusted(round(f.letterSpacing()), 0, 0, 0), Qt.AlignCenter, self.word)     # (the space after the last letter)
        p.end()
