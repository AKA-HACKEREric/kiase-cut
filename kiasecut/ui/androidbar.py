"""KiaseCut's own status bar along the top of the window (Android): the time and date in the middle of a black bar, a thin
white line under it. Drawn after the design (the Lunacy sketch: 7 of 172 high, the line 0.5, the text 3).

Three parts: on the left the window-wide buttons (undo, redo, save) and the keys a tablet has not got - Shift, Ctrl, Alt: pressed, they
are held for the fingers (touch.set_modifiers) till they are pressed again -, the time exactly in the middle of the bar (it is
drawn from the bar's width, so what the sides hold never moves it), on the right 預覽鎖定 (previewlock.py: a desktop's
CapsLock, which a tablet has no key for).

The window is fullscreen, so Android's own bars are hidden; a swipe from an edge brings them back over this bar for a few
seconds, and then this one is hidden (androidbars.system_bars_shown is asked a few times a second), to be shown again
when theirs go. The bar floats over the top of the window, which keeps a margin of the same height so nothing sits under it.
"""
import sys
from datetime import datetime

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QRect, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QPainter, QRegion
from PySide6.QtWidgets import QToolButton, QWidget

from .. import androidbars
from ..i18n import N_, tr
from . import icons, touch

BAR_OF_WINDOW = 7 / 172            # the bar's height of the window's
LINE_OF_BAR = 0.5 / 7 / 2          # the line's of the bar's: half of the sketch's, the line is to be thinner
TEXT_OF_BAR = 3 / 7 * 4 / 5         # the text's height of the bar's: the sketch's 3 of 7, four fifths of it
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
POLL_MS = 150
# the bar goes away like the CSS clip-path from polygon(0 0, 100% 0, 100% 100%, 0 100%) to polygon(0 100%, 100% 100%, 100% 100%, 0 100%)
# (its top edge sinks to its bottom), and comes back the same way in reverse; the curves are cubic-bezier(x1, y1, x2, y2)
HIDE_MS, HIDE_CURVE = 500, (.12, .57, .61, .86)
BACK_MS, BACK_CURVE = 300, (0, .67, .14, .98)
ICON_OF_BAR = 0.62                 # a button's icon of the bar's height
LEFT_BUTTONS = (("undo", N_("復原（Ctrl+Z）"), "do_undo"), ("redo", N_("重做（Ctrl+Y）"), "do_redo"), ("save", N_("儲存專案（Ctrl+S）"), "save_project"))
RIGHT_BUTTONS = (("lock", N_("鎖定預覽（暫停更新畫面）"), "toggle_preview_lock"),)       # (from the right edge)
KEY_BUTTONS = (("shift", "Shift", Qt.ShiftModifier, N_("按住 Shift：點一下是加選，拉大小時維持比例；節點編輯器裡按住再拖是加繞線。再點一次放開")),
               ("ctrl", "Ctrl", Qt.ControlModifier, N_("按住 Ctrl：點一下是加選，拖動時不吸附；節點編輯器裡按住再拖是切斷連線。再點一次放開")),
               ("alt", "Alt", Qt.AltModifier, N_("按住 Alt：拖動時複製一份。再點一次放開")))
KEY_OF_BAR = 1.5                   # a key button's width of the bar's height
KEYS_ROOM = 24                     # (they are left out where they would come this near, in bar heights, to a narrow window's time)
KEY_STYLE = ("QToolButton{background:transparent;border:0;color:#9a9aa0;font-size:%dpx}QToolButton:pressed{background:#3a3a3a}"
             "QToolButton:checked{background:#e6e6e6;color:black}")
BUTTON_STYLE = ("QToolButton{background:transparent;border:0}QToolButton:pressed{background:#3a3a3a}"
                "QToolButton:checked{background:#c8322d}")


def stamp(now):
    """'10:24 / 2045 April 06' (months in English, whatever the language of the system)."""
    return f"{now:%H:%M} / {now.year} {MONTHS[now.month - 1]} {now.day:02d}"


class AndroidBar(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.window_ = window
        self.setAutoFillBackground(False)
        self.buttons = {}
        for key, tip, method in LEFT_BUTTONS + RIGHT_BUTTONS:
            b = QToolButton(self)
            b.setCheckable((key, tip, method) in RIGHT_BUTTONS)
            b.setStyleSheet(BUTTON_STYLE)
            b.setToolTip(tr(tip))
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, m=method: getattr(window, m)())      # (not save_project(True): the click's argument is dropped)
            self.buttons[key] = b
        self.keys = {}
        for key, name, _mod, tip in KEY_BUTTONS:
            b = QToolButton(self)
            b.setText(name)
            b.setCheckable(True)
            b.setToolTip(tr(tip))
            b.setFocusPolicy(Qt.NoFocus)
            b.toggled.connect(self.hold_keys)
            self.keys[key] = b
        self.text = ""
        self.gone = 0.0                  # 0: the whole bar shows, 1: clipped away
        self.wanted = True
        self.anim = QVariantAnimation(self, valueChanged=self.clip)
        self.bar_h = 0
        self.line_h = 1
        window.installEventFilter(self)
        self.clock = QTimer(self, interval=1000, timeout=self.tick)
        self.clock.start()
        self.watch = QTimer(self, interval=POLL_MS, timeout=self.follow_system_bars)
        if sys.platform == "android":
            self.watch.start()
        self.fit()
        self.tick()

    def hold_keys(self, *_):
        """The keys whose buttons are down are held for the fingers."""
        mods = Qt.NoModifier
        for key, _name, mod, _tip in KEY_BUTTONS:
            if self.keys[key].isChecked():
                mods |= mod
        touch.set_modifiers(mods)

    def eventFilter(self, obj, event):
        if obj is self.window_ and event.type() == QEvent.Resize:
            self.fit()
        return False

    def fit(self):
        h = max(1, round(self.window_.height() * BAR_OF_WINDOW))
        self.line_h = max(1, round(h * LINE_OF_BAR))
        if h != self.bar_h:
            self.bar_h = h
            self.window_.setContentsMargins(0, h, 0, 0)
        self.setGeometry(0, 0, self.window_.width(), h)
        places = [(key, i * h) for i, (key, _t, _m) in enumerate(LEFT_BUTTONS)]
        places += [(key, self.window_.width() - (i + 1) * h) for i, (key, _t, _m) in enumerate(RIGHT_BUTTONS)]
        for key, x in places:
            b = self.buttons[key]
            b.setIcon(icons.icon(key, on=icons.INK))
            b.setIconSize(QSize(round(h * ICON_OF_BAR), round(h * ICON_OF_BAR)))
            b.setGeometry(x, 0, h, h - self.line_h)
        for i, b in enumerate(self.keys.values()):
            b.setStyleSheet(KEY_STYLE % max(8, round(h * TEXT_OF_BAR)))
            b.setGeometry(round((len(LEFT_BUTTONS) + 0.3 + i * KEY_OF_BAR) * h), 0, round(KEY_OF_BAR * h), h - self.line_h)
            b.setVisible(self.window_.width() >= KEYS_ROOM * h)
            if not b.isVisibleTo(self):
                b.setChecked(False)
        self.raise_()
        self.clip(self.gone)
        self.update()

    def tick(self):
        text = stamp(datetime.now())
        if text != self.text:
            self.text = text
            self.update()

    def refresh(self):
        """The buttons' enabled and checked state, from the window's (its undo history, a project open, the lock)."""
        w = self.window_
        lock = getattr(w, "preview_lock", None)
        self.buttons["lock"].setChecked(bool(lock and lock.on))
        h = getattr(w, "history", None)
        self.buttons["undo"].setEnabled(bool(h and h.undo_stack))
        self.buttons["redo"].setEnabled(bool(h and h.redo_stack))
        self.buttons["save"].setEnabled(getattr(w, "proj", None) is not None)

    def follow_system_bars(self):
        self.show_bar(not androidbars.system_bars_shown())

    def show_bar(self, on):
        """The bar away (on False) or back, animated from where it is."""
        if on == self.wanted:
            return
        self.wanted = on
        ms, (x1, y1, x2, y2) = (BACK_MS, BACK_CURVE) if on else (HIDE_MS, HIDE_CURVE)
        curve = QEasingCurve(QEasingCurve.BezierSpline)
        curve.addCubicBezierSegment(QPointF(x1, y1), QPointF(x2, y2), QPointF(1, 1))
        start, end = self.gone, 0.0 if on else 1.0              # (read first: setting the animation's values moves the bar)
        self.anim.stop()
        self.anim.setEasingCurve(curve)
        self.anim.setStartValue(start)
        self.anim.setEndValue(end)
        self.anim.setDuration(max(1, round(ms * abs(end - start))))      # (from half way: the rest of the time)
        self.anim.start()

    def clip(self, gone):
        """Only the part of the bar under its sinking top edge shows (the buttons too: a mask)."""
        self.gone = float(gone)
        y = round(self.gone * self.height())
        if self.gone >= 1 or y >= self.height():
            self.hide()
            return
        self.setMask(QRegion(0, y, self.width(), self.height() - y))
        self.show()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("black"))
        p.fillRect(QRect(0, self.height() - self.line_h, self.width(), self.line_h), QColor("white"))
        font = QFont(self.font())
        font.setPixelSize(max(6, round(self.bar_h * TEXT_OF_BAR)))
        p.setFont(font)
        p.setPen(QColor("white"))
        p.drawText(QRect(0, 0, self.width(), self.height() - self.line_h), Qt.AlignCenter, self.text)


def install(window):
    """The bar over the top of `window` (kept by it)."""
    window.android_bar = AndroidBar(window)
    window.android_bar.refresh()
    return window.android_bar
