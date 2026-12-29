"""視窗內選單 (WinMenu): the program's menus drawn inside its window, not as windows of the system.

A menu of the system is a window of its own: the window manager puts its own effects on it (a fade in KDE), it may come up from what
it drew the last time (so an animation laid over it does not run), and a program cannot say when it is on the screen. Here a menu is a
child widget of the window it opens in - an animation on it is the program's alone: it unrolls from the top,
    clip-path: polygon(0 0, 100% 0, 100% 0, 0 0)  ->  polygon(0 0, 100% 0, 100% 100%, 0 100%);  .3s cubic-bezier(0, .5, 0, 1)
and rolls up the same way played backwards.

The menus themselves stay QMenus (their actions, submenus, checks, icons, shortcuts, widget actions, aboutToShow / aboutToHide); this
only draws them and takes their mouse and keys. install() makes every way a QMenu is opened come here:
  - QMenu.exec / QMenu.popup (patched: exec waits for the choice and returns the action, as Qt's does),
  - a press on a title of a menu bar (its menus swap as the mouse moves over the titles),
  - any menu the system opens by itself (a tool button's, an Alt+letter of the bar): it is put away at once and shown here.
Not here: a combo box's list (menuanim.py), Android (the system's menus stay), a menu with no window to open in.

    winmenu.install()
    winmenu.show(menu, global_pos, blocking=False)       # -> the action chosen when blocking
"""
import math
import os
import sys
import time
import weakref

import shiboken6
from PySide6.QtCore import QEasingCurve, QEvent, QEventLoop, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QGuiApplication, QMouseEvent, QPainter, QPen
from PySide6 import QtWidgets
from PySide6.QtWidgets import (QApplication, QFrame, QGraphicsEffect, QLineEdit, QMenu, QMenuBar, QWidget, QWidgetAction)

from .. import theme
from . import appevents, inertia, inplace, look, motion
from .dropdown import CLOSE_MS, DURATION_MS, Dropdown, Unroll, curve, delete_back_at, global_pos, host_for, loop_level

PAD_V = 5                                # above and below the text of an item
PAD_LEFT = 28                            # the column of the check or icon
PAD_RIGHT = 30                           # the column of the arrow
GAP = 24                                 # between an item's text and its shortcut
SEP_H = 12                               # a separator: 2 px line, 5 above and below
MIN_W = 140
FRICTION = 9.0                           # (as the middle-button glide of the lists: middledrag.py)
MIN_SPEED = 25.0
MAX_SPEED = 4000.0
SUB_DELAY_MS = 120                       # hovering an item with a submenu: it opens after this
ENABLED = sys.platform != "android" and os.environ.get("KIASECUT_WINMENU") != "0"

STUCK_S = 1.0                            # a panel still there this long after it was closed is not rolling up any more

_session = None
_logged = [0]
_made = weakref.WeakSet()                # every panel there is
_lent = weakref.WeakSet()                # the widgets of widget actions that were in one


def note(text):
    """A line in ~/.cache/KiaseCut/menuanim.log (what the menus did: found out from it why one has no hover)."""
    from . import menuanim
    menuanim.log(None, text)


def clear_leftovers():
    """Take away what no open menu has: a panel that was not closed or stopped half way, a menu's widget shown outside of one. There should
    be none: each is noted in the log, as a fault to be found. Asked at every click, Esc and opening or closing of a menu."""
    mine = _session.panels if _session is not None else []
    for p in list(_made):
        if not shiboken6.isValid(p) or p in mine or p.closing and (p.isHidden() or time.monotonic() - p.closed_at < STUCK_S):
            continue
        note(f"left over: a panel, closing={p.closing} level={p.level} at {p.geometry().getRect()}")
        if p.closing:
            p._gone()
        else:
            p.shut(animate=False)
    for w in list(_lent):
        if shiboken6.isValid(w) and w.isVisible() and not isinstance(w.parentWidget(), (MenuPanel, QMenu)):
            note(f"left over: {type(w).__name__} on {type(w.parentWidget()).__name__} at {w.geometry().getRect()}")
            w.hide()


def plain(text):
    """An action's text as shown: no & marks, no shortcut after a tab."""
    text = text.split("\t")[0]
    out, i = "", 0
    while i < len(text):
        if text[i] == "&":
            if i + 1 < len(text) and text[i + 1] == "&":
                out += "&"
                i += 1
        else:
            out += text[i]
        i += 1
    return out


def mnemonic(text):
    """The letter after the first single & of text (lower case), or ""."""
    i = 0
    while i < len(text) - 1:
        if text[i] == "&":
            if text[i + 1] == "&":
                i += 2
                continue
            return text[i + 1].lower()
        i += 1
    return ""


def shortcut_text(action):
    keys = action.shortcut().toString(action.shortcut().SequenceFormat.NativeText) if not action.shortcut().isEmpty() else ""
    if keys:
        return keys
    parts = action.text().split("\t", 1)
    return parts[1] if len(parts) > 1 else ""


class Row:
    def __init__(self, kind, action=None, y=0, h=0, widget=None):
        self.kind, self.action, self.y, self.h, self.widget = kind, action, y, h, widget      # kind: item, sep, head, widget
        self.choose = False                           # (a press on it, waiting for its release)
        self.text, self.keys = (plain(action.text()), shortcut_text(action)) if kind in ("item", "head") else ("", "")     # (still drawn once the action is deleted)

    @property
    def alive(self):
        """Its action is still there: a menu cleared and filled again deletes them at once, the rows are made again later (rebuild) -
        or never, when the menu is already closing."""
        return shiboken6.isValid(self.action)

    @property
    def selectable(self):
        return self.kind == "item" and self.alive and self.action.isEnabled()

    @property
    def submenu(self):
        return self.action.menu() if self.alive else None


class MenuPanel(QFrame):
    """One menu (a QMenu's actions), a child of the window it opens in."""

    def __init__(self, host, menu, level, parent_panel=None):
        super().__init__(host)
        self.menu, self.level, self.parent_panel = menu, level, parent_panel
        self.setObjectName("winmenu")
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)
        self.rows, self.hot, self.sub, self.shift = [], -1, None, 0
        self.target = 0.0                             # where the wheel's glide is going
        self.at = 0.0                                 # where the wheel's glide is
        self.glide = QTimer(self)
        self.glide.setInterval(8)
        self.glide.timeout.connect(self._glide)
        self.last = time.monotonic()
        self.sub_row = -1
        self.glow = {}                                # row -> [how lit it is 0 to 1, its fade]: as a button's fill moves (motion.Fader)
        self.given = []                              # widgets of widget actions, put back when it closes
        self.pinned = []                             # those given the width of the menu (set free again with them)
        self.closing = False
        self.closed_at = 0.0                          # (time.monotonic)
        self.closed_level = 0                         # (dropdown.loop_level)
        self.anim = None
        self.fx = None
        self.sub_timer = QTimer(self)
        self.sub_timer.setSingleShot(True)
        self.sub_timer.timeout.connect(self._open_sub_now)
        self.max_h = 10 ** 6
        self.rebuild_queued = False
        self.build()
        _made.add(self)
        menu.installEventFilter(self)                 # (actions shown, hidden, added or changed while it is up: a search box showing its matches)

    @property
    def host(self):
        """The window it is in. Asked of Qt, not kept: a panel that was the last to hold a closed dialog took it along when it was
        deleted, and the dialog deleted the panel again - the program ended there."""
        return self.parentWidget()

    # -- what it is made of ----------------------------------------------------------------------------------------
    def build(self):
        fm = QFontMetrics(self.font())
        item_h = fm.height() + 2 * PAD_V
        rows, y, text_w, key_w = [], 1, 0, 0
        for a in self.menu.actions():
            if not a.isVisible():
                continue
            if isinstance(a, QWidgetAction) and a.defaultWidget() is not None:
                w = a.defaultWidget()
                if w.parentWidget() is not self:          # (set again on a rebuild it would be hidden: a search box typed in loses the focus)
                    w.setParent(self)
                self.given.append(w)
                _lent.add(w)
                h = w.sizeHint().height()
                rows.append(Row("widget", a, y, h, w))
                text_w = max(text_w, w.sizeHint().width() - PAD_LEFT - PAD_RIGHT)
                y += h
            elif a.isSeparator():
                if a.text():
                    rows.append(Row("head", a, y, item_h))
                    text_w = max(text_w, fm.horizontalAdvance(plain(a.text())))
                    y += item_h
                else:
                    rows.append(Row("sep", a, y, SEP_H))
                    y += SEP_H
            else:
                rows.append(Row("item", a, y, item_h))
                text_w = max(text_w, fm.horizontalAdvance(plain(a.text())))
                key_w = max(key_w, fm.horizontalAdvance(shortcut_text(a)))
                y += item_h
        self.rows = rows
        self.content_h = y + 1
        self.hint_w = max(MIN_W, PAD_LEFT + text_w + (GAP + key_w if key_w else 0) + PAD_RIGHT + 2)

    def eventFilter(self, obj, e):
        if obj is self.menu and e.type() in (QEvent.ActionChanged, QEvent.ActionAdded, QEvent.ActionRemoved) \
                and not self.rebuild_queued and not self.closing:
            self.rebuild_queued = True
            QTimer.singleShot(0, self.rebuild)
        return False

    def rebuild(self):
        """The menu's actions are not what it was built from: laid out again, kept where it is."""
        self.rebuild_queued = False
        if self.closing or not shiboken6.isValid(self) or not shiboken6.isValid(self.menu):       # (asking a deleted menu for its actions ends the program)
            return
        old, pinned = self.given, self.pinned
        self.given, self.pinned = [], []
        self.hot, self.shift = -1, 0
        self.build()
        for w in old:                                 # (only what is no longer in it is hidden: hiding the search box being typed in
            if shiboken6.isValid(w) and w not in self.given:      #  took the focus out of it at the first match)
                w.hide()
            if shiboken6.isValid(w) and w in pinned:
                w.setMinimumWidth(0)
                w.setMaximumWidth(16777215)
        self.fit(self.max_h)
        self.move(self.x(), max(0, min(self.y(), self.host.height() - self.height())))
        self.update()

    def fit(self, max_h):
        """Size it: all of it, or as tall as there is room (then the wheel scrolls)."""
        self.max_h = max_h
        h = min(self.content_h, max_h)
        self.resize(self.hint_w, h)
        for r in self.rows:
            if r.kind == "widget" and shiboken6.isValid(r.widget):
                w = r.widget
                if w.minimumWidth() != w.maximumWidth() or w in self.pinned:           # (its own width fixed: left as it is)
                    w.setFixedWidth(self.hint_w - 2)                                    # (a field not held to the width it is given goes back to its hint when it is drawn)
                    if w not in self.pinned:
                        self.pinned.append(w)
                w.setGeometry(1, r.y - self.shift, self.hint_w - 2, r.h)
                w.show()

    def row_at(self, pos):
        y = pos.y() + self.shift
        for i, r in enumerate(self.rows):
            if r.y <= y < r.y + r.h:
                return i
        return -1

    # -- painting ---------------------------------------------------------------------------------------------------
    def paintEvent(self, _e):
        p = QPainter(self)
        raised, frame, ink = theme.q("raised"), theme.q("frame"), theme.q("text")
        p.fillRect(self.rect(), raised)
        p.setPen(QPen(frame, 1))
        p.drawRect(QRect(0, 0, self.width() - 1, self.height() - 1))
        p.setClipRect(QRect(1, 1, self.width() - 2, self.height() - 2))
        p.translate(0, -self.shift)
        fm = p.fontMetrics()
        muted = theme.q("text_muted")
        for i, r in enumerate(self.rows):
            box = QRect(1, r.y, self.width() - 2, r.h)
            if r.kind == "sep":
                p.fillRect(QRect(8, r.y + 5, self.width() - 16, 2), theme.q("groove"))
                continue
            if r.kind == "widget":
                continue
            a = r.action
            alive = r.alive                                     # (deleted: drawn from what was kept of it, as an item that is off)
            on = r.kind == "head" or r.selectable
            lit = self.glow.get(i)
            if r.kind == "item" and on and (i == self.hot or lit is not None and lit[0] > 0.0):
                p.fillRect(box, QColor(ink.red(), ink.green(), ink.blue(), round(26 * (1.0 if lit is None else lit[0]))))
            c = QColor(ink)
            if not on:
                c.setAlpha(128)
            if r.kind == "head":
                c = muted
            p.setPen(c)
            text_box = QRect(box.left() + PAD_LEFT, box.top(), box.width() - PAD_LEFT - PAD_RIGHT, box.height())
            p.drawText(text_box, Qt.AlignLeft | Qt.AlignVCenter, plain(a.text()) if alive else r.text)
            if r.kind == "head":
                continue
            keys = shortcut_text(a) if alive else r.keys
            if keys:
                p.setPen(QColor(muted.red(), muted.green(), muted.blue(), 255 if on else 128))
                p.drawText(text_box, Qt.AlignRight | Qt.AlignVCenter, keys)
            if not alive:
                continue
            if a.menu() is not None:
                look.arrow_icon("-right").paint(p, QRect(box.right() - 18, box.center().y() - 7, 14, 14))
            elif a.isCheckable() and a.isChecked():
                p.setPen(QPen(c, 1.6))
                p.setRenderHint(QPainter.Antialiasing)
                cx, cy = box.left() + 11, box.center().y()
                p.drawPolyline([QPointF(cx - 4, cy), QPointF(cx - 1, cy + 3), QPointF(cx + 4, cy - 3)])
                p.setRenderHint(QPainter.Antialiasing, False)
            elif not a.icon().isNull():
                p.drawPixmap(box.left() + 5, box.center().y() - 8,
                             a.icon().pixmap(16, 16, a.icon().Mode.Normal if on else a.icon().Mode.Disabled))
        p.end()

    # -- the mouse ---------------------------------------------------------------------------------------------------
    def _light(self, i, on):
        """Row i lights at once, and fades out when left (the time and curve of a button's fill)."""
        g = self.glow.setdefault(i, [0.0, None])
        if g[1] is not None:
            g[1].stop()
        if on:
            g[0], g[1] = 1.0, None
            return
        anim = QVariantAnimation(self)
        anim.setStartValue(g[0])
        anim.setEndValue(0.0)
        anim.setDuration(motion.FADE_MS)
        anim.setEasingCurve(motion.out_curve())

        def step(v, g=g):
            g[0] = float(v)
            self.update()
        anim.valueChanged.connect(step)
        g[1] = anim
        anim.start()

    def set_hot(self, i):
        if i != self.hot:
            if self.hot >= 0:
                self._light(self.hot, False)
            if i >= 0:
                self._light(i, True)
            self.hot = i
            self.update()
        self.sub_timer.stop()
        if i >= 0 and self.rows[i].selectable and self.rows[i].submenu is not None:
            if self.sub is not None and self.sub_row == i:
                return
            self.sub_timer.start(SUB_DELAY_MS)
        elif self.sub is not None and (i < 0 or self.rows[i].selectable or self.rows[i].kind != "item"):
            if i >= 0:
                self.close_sub()

    def mouseMoveEvent(self, e):
        i = self.row_at(e.position().toPoint())
        if i >= 0 and not (self.rows[i].kind == "item"):
            i = -1 if self.rows[i].kind != "item" else i
        self.set_hot(i)
        e.accept()

    def leaveEvent(self, _e):
        if self.sub is None:
            self.set_hot(-1)

    def mousePressEvent(self, e):
        i = self.row_at(e.position().toPoint())
        if e.button() == Qt.LeftButton and i >= 0 and self.rows[i].kind == "item" and self.rows[i].selectable:
            if self.rows[i].submenu is not None:
                self.open_sub(i)
            else:
                self.rows[i].choose = True
        e.accept()

    def mouseReleaseEvent(self, e):
        i = self.row_at(e.position().toPoint())
        if e.button() == Qt.LeftButton and i >= 0 and self.rows[i].choose:
            self.rows[i].choose = False
            if _session is not None and self.rows[i].alive:
                _session.choose(self.rows[i].action)
        e.accept()

    def set_scroll(self, v):
        """Scroll to v px (kept in range)."""
        v = max(0, min(self.content_h - self.height(), round(v)))
        if v != self.shift:
            self.shift = v
            for r in self.rows:
                if r.kind == "widget" and shiboken6.isValid(r.widget):
                    r.widget.move(1, r.y - self.shift)
            self.update()

    def wheelEvent(self, e):
        if self.content_h > self.height():
            if not self.glide.isActive():
                self.target = float(self.shift)
            self.target = max(0.0, min(float(self.content_h - self.height()), self.target - e.angleDelta().y() / 2.0))
            if not self.glide.isActive():
                self.at = float(self.shift)
            if inertia.half_life_ms("scroll") <= 0:
                self.set_scroll(self.target)
            else:
                self.last = time.monotonic()
                self.glide.start()
        e.accept()

    def _glide(self):
        """The wheel's glide: the distance still to go halves every half-life."""
        now = time.monotonic()
        dt, self.last = now - self.last, now
        half = inertia.half_life_ms("scroll") / 1000.0
        self.at += (self.target - self.at) * (1.0 - 0.5 ** (dt / half)) if half > 0 else (self.target - self.at)
        self.set_scroll(self.at)
        if abs(self.target - self.at) < 0.5:
            self.set_scroll(self.target)
            self.glide.stop()

    def middle_area(self):
        """For middledrag.py: the middle button drags a long menu as it drags any scroll area (the pointer hidden, endless, gliding on)."""
        return MiddleArea(self) if self.content_h > self.height() else None

    # -- submenus ----------------------------------------------------------------------------------------------------
    def _open_sub_now(self):
        if 0 <= self.hot < len(self.rows):
            self.open_sub(self.hot)

    def open_sub(self, i):
        r = self.rows[i]
        if self.sub is not None and self.sub_row == i:
            return
        self.close_sub()
        sub_menu = r.submenu
        if sub_menu is None or _session is None:
            return
        sub_menu.aboutToShow.emit()
        panel = MenuPanel(self.host, sub_menu, self.level + 1, self)
        panel.fit(self.host.height() - 8)
        top = self.y() + r.y - self.shift - 1
        x = self.x() + self.width() - 2
        if x + panel.width() > self.host.width():
            x = max(0, self.x() - panel.width() + 2)
        y = max(0, min(top, self.host.height() - panel.height()))
        panel.move(x, y)
        self.sub, self.sub_row = panel, i
        _session.panels.append(panel)
        panel.open(animate=True)

    def close_sub(self):
        if self.sub is not None:
            sub, self.sub, self.sub_row = self.sub, None, -1
            sub.close_sub()
            if _session is not None and sub in _session.panels:
                _session.panels.remove(sub)
            sub.shut(animate=False)
            if shiboken6.isValid(sub.menu):
                sub.menu.aboutToHide.emit()

    # -- opening and closing -----------------------------------------------------------------------------------------
    def open(self, animate=True):
        self.show()
        self.raise_()
        if self.level == 0:
            self.setFocus(Qt.PopupFocusReason)
            field = next((w for w in self.given if isinstance(w, QLineEdit)), None)
            if field is not None:
                QTimer.singleShot(0, field.setFocus)                   # (a menu with a search box: typing goes into it at once)             # (a click on it gave it the focus, and only then did the mouse lighting its items arrive: it has it from the start)
        if not animate:
            return
        self.fx = Unroll(self)
        self.fx.t = 0.0
        self._run(lambda s: curve().valueForProgress(s), self._opened)

    def _opened(self):
        if self.fx is not None:
            self.fx.finish()
        self.fx = None

    def _run(self, shape, done, ms=DURATION_MS):
        """shape(s), s from 0 to 1 in a straight line over DURATION_MS, is the part of the menu that shows."""
        if self.anim is not None:
            self.anim.stop()
        anim = self.anim = QVariantAnimation(self)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(ms)

        def step(v):
            if self.fx is not None and shiboken6.isValid(self.fx):
                self.fx.t = shape(float(v))
                self.fx.update()
        anim.valueChanged.connect(step)
        anim.finished.connect(done)
        step(0.0)
        anim.start()

    def shut(self, animate=True):
        """Take it away: rolled up (the opening played backwards: slow first, quick at the end), or at once."""
        if self.closing:
            return
        self.closing, self.closed_at, self.closed_level = True, time.monotonic(), loop_level()
        self.sub_timer.stop()
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        if animate and self.isVisible():
            t0 = self.fx.t if self.fx is not None and shiboken6.isValid(self.fx) else 1.0
            if t0 > 0.0:
                if self.fx is None:
                    self.fx = Unroll(self)
                self._run(lambda s: t0 * curve().valueForProgress(1.0 - s), self._gone, CLOSE_MS)
                return
        self._gone()

    def _gone(self):
        if not shiboken6.isValid(self):
            return
        self.hide()
        for w in self.given:                          # (widgets of widget actions: given back to the menu, they are made once and shown many times)
            if shiboken6.isValid(w):
                w.hide()
                if w in self.pinned:
                    w.setMinimumWidth(0)
                    w.setMaximumWidth(16777215)
                w.setParent(self.menu if shiboken6.isValid(self.menu) else self.host)      # (not to the window: a closed menu that is laid out again shows them where they are)
        self.given, self.pinned = [], []
        delete_back_at(self, self.closed_level)

    # -- the keys ------------------------------------------------------------------------------------------------------
    def search_field(self):
        """The search box of a menu that has one (a SearchBox, the first widget row), else None."""
        w = next((r.widget for r in self.rows if r.kind == "widget"), None)
        return w if isinstance(w, QLineEdit) and shiboken6.isValid(w) and w.isVisible() else None

    def selectable_rows(self):
        return [i for i, r in enumerate(self.rows) if r.selectable]

    def move_hot(self, step):
        idx = self.selectable_rows()
        if not idx:
            return
        if self.hot in idx:
            at = (idx.index(self.hot) + step) % len(idx)
        else:
            at = 0 if step > 0 else len(idx) - 1
        self.set_hot(idx[at])
        self.sub_timer.stop()
        r = self.rows[idx[at]]
        if r.y - self.shift < 0 or r.y + r.h - self.shift > self.height():
            self.glide.stop()
            self.set_scroll(r.y - self.height() // 2)

    def key(self, e):
        k = e.key()
        if k == Qt.Key_Down:
            self.move_hot(1)
        elif k == Qt.Key_Up:
            self.move_hot(-1)
        elif k == Qt.Key_Home and self.selectable_rows():
            self.set_hot(self.selectable_rows()[0])
        elif k == Qt.Key_End and self.selectable_rows():
            self.set_hot(self.selectable_rows()[-1])
        elif k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space, Qt.Key_Right):
            if 0 <= self.hot < len(self.rows) and self.rows[self.hot].selectable:
                a = self.rows[self.hot].action
                if a.menu() is not None:
                    self.sub_timer.stop()
                    self.open_sub(self.hot)
                    if self.sub is not None:
                        self.sub.move_hot(1)
                elif k != Qt.Key_Right and _session is not None:
                    _session.choose(a)
                    return True
            elif k == Qt.Key_Right:
                return False
        else:
            letter = e.text().lower()
            if letter and not e.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
                found = [i for i in self.selectable_rows() if mnemonic(self.rows[i].action.text()) == letter]
                if len(found) == 1:
                    a = self.rows[found[0]].action
                    self.set_hot(found[0])
                    if a.menu() is not None:
                        self.open_sub(found[0])
                    elif _session is not None:
                        _session.choose(a)
                    return True
                if found:
                    self.set_hot(found[(found.index(self.hot) + 1) % len(found)] if self.hot in found else found[0])
        return True


class _Bar:
    """The one scroll bar of a menu, as middledrag.py reads a QScrollBar."""

    def __init__(self, panel, real):
        self.panel, self.real = panel, real

    def minimum(self):
        return 0

    def maximum(self):
        return max(0, self.panel.content_h - self.panel.height()) if self.real else 0

    def value(self):
        return self.panel.shift if self.real else 0

    def setValue(self, v):
        if self.real:
            self.panel.glide.stop()
            self.panel.set_scroll(v)

    def singleStep(self):
        return 20


class MiddleArea(QObject):
    """A menu as a scroll area for middledrag.py (the same drag as every list: pointer hidden, endless, gliding on)."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self._h, self._v = _Bar(panel, False), _Bar(panel, True)

    def viewport(self):
        return self.panel

    def horizontalScrollBar(self):
        return self._h

    def verticalScrollBar(self):
        return self._v

    def fontMetrics(self):
        return self.panel.fontMetrics()


class Session(QObject):
    """The menu open now (one at a time): its panels, the filter for what goes to them, the wait for a choice."""

    def __init__(self, menu, host, bar=None, bar_action=None, owner=None, align=None, min_width=0):
        super().__init__()
        self.menu, self.host, self.bar, self.bar_action = menu, host, bar, bar_action
        self.owner, self.align, self.min_width = owner, align, min_width      # owner: the combo box it lists; align: the action to put at pos; min_width: px
        self.drag = False                              # opened by a press that is still down: let go over an item chooses it (long press, slide, release)
        self.origin = QRect()                          # (global) the title it came from: let go over it leaves the menu open
        self.panels = []
        self.chosen = None
        self.loop = None
        self.done = False
        self.passing = False                           # a key is being handed to the search box: it comes by here once more

    def start(self, pos, animate=True):
        menu = self.menu
        clear_leftovers()
        menu.aboutToShow.emit()
        self.drag = bool(QApplication.mouseButtons() & (Qt.LeftButton | Qt.RightButton))
        self.t0 = time.monotonic()                     # (a click - down and up at once, on the spot - leaves the menu open; only a hold or a slide chooses)
        self.p0 = QCursor.pos()
        root = MenuPanel(self.host, menu, 0)
        root.hint_w = max(root.hint_w, self.min_width)
        p = self.host.mapFromGlobal(pos)
        if self.align is not None:                     # (a combo box's list: the item it shows over the box)
            row = next((r for r in root.rows if r.action is self.align), None)
            if row is not None:
                p = QPoint(p.x(), p.y() - row.y)
        below = self.host.height() - p.y() - 8
        root.fit(below if below >= min(root.content_h, 240) else self.host.height() - 8)         # (a long menu from the bar: as tall as there is room, the wheel scrolls)
        x = max(0, min(p.x(), self.host.width() - root.width()))
        y = max(0, p.y())
        if y + root.height() > self.host.height():
            y = max(0, self.host.height() - root.height())
        root.move(x, y)
        self.panels.append(root)
        if self.align is not None:
            root.hot = next((i for i, r in enumerate(root.rows) if r.action is self.align), -1)
        QApplication.instance().installEventFilter(self)
        QGuiApplication.instance().focusWindowChanged.connect(self._focus_window)
        root.open(animate)

    def _focus_window(self, w):
        """The system's popup put away (a tool button's menu) may be made the active window only after this menu is up: the keys went
        to a window no one sees. The window the menu is in is active again, and its search box (or the menu) has the keys."""
        if self.done or w is None or w.isVisible() or not shiboken6.isValid(self.host):
            return
        self.host.activateWindow()

        def back():
            panels = [p for p in self.panels if shiboken6.isValid(p) and not p.closing]
            if self.done or not panels:
                return
            field = panels[0].search_field()
            (field or panels[-1]).setFocus(Qt.PopupFocusReason)
        QTimer.singleShot(0, back)

    def choose(self, action):
        if self.done:
            return
        self.chosen = action
        self.close(True)
        menu = self.menu
        if action is not None and shiboken6.isValid(action):
            action.trigger()
            if shiboken6.isValid(action):                  # (its own handler may have filled the menu again; Qt's menu says nothing then either)
                owner = action.parent()
                for m in {menu, owner}:
                    if isinstance(m, QMenu) and shiboken6.isValid(m):
                        m.triggered.emit(action)
            if self.loop is not None:
                self.loop.quit()

    def close(self, animate=True):
        global _session
        if self.done:
            return
        self.done = True
        QApplication.instance().removeEventFilter(self)
        try:
            QGuiApplication.instance().focusWindowChanged.disconnect(self._focus_window)
        except (RuntimeError, TypeError):
            pass
        if _session is self:
            _session = None
        if self.bar is not None and shiboken6.isValid(self.bar):          # (its title lets go of the white: drawn again, it fades)
            for w in [self.bar] + self.bar.findChildren(QWidget):
                w.update()
        panels, self.panels = self.panels, []
        for p in reversed(panels):
            if shiboken6.isValid(p):
                p.shut(animate)
        for p in panels:
            if shiboken6.isValid(p) and shiboken6.isValid(p.menu):
                p.menu.aboutToHide.emit()
        if self.loop is not None:
            QTimer.singleShot(0, self.loop.quit)
        if self.owner is not None:                     # (a combo box's list was made for this opening)
            QTimer.singleShot(DURATION_MS + 100, self.menu.deleteLater)
        clear_leftovers()

    def inside(self, gp):
        for p in self.panels:
            if shiboken6.isValid(p) and not p.closing and QRect(p.mapToGlobal(QPoint(0, 0)), p.size()).contains(gp):
                return True
        return False

    def eventFilter(self, obj, e):
        if self.done:
            return False
        t = e.type()
        if t in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            gp = global_pos(obj, e)
            if self.inside(gp):
                return self._pass_on(obj, e, gp)
            bar = self.bar
            if bar is not None and shiboken6.isValid(bar) and QRect(bar.mapToGlobal(QPoint(0, 0)), bar.size()).contains(gp):
                act = bar.actionAt(bar.mapFromGlobal(gp))
                if act is not None and act.menu() is not None and act is not self.bar_action and act.isEnabled():
                    open_bar_menu(bar, act, animate=False)
                    return True
            self.close(True)
            return True                                    # (the click only closes it)
        if t == QEvent.MouseButtonRelease and self.drag:
            return self._let_go(global_pos(obj, e))
        if t == QEvent.MouseMove:
            gp = global_pos(obj, e)
            if _logged[0] < 14:
                _logged[0] += 1
                note(f"move {type(obj).__name__} gp={gp.x()},{gp.y()} inside={self.inside(gp)} bar={self.bar is not None}")
            bar = self.bar
            if bar is not None and shiboken6.isValid(bar) and not self.inside(gp) \
                    and QRect(bar.mapToGlobal(QPoint(0, 0)), bar.size()).contains(gp):
                act = bar.actionAt(bar.mapFromGlobal(gp))
                if act is not None and act.menu() is not None and act is not self.bar_action and act.isEnabled():
                    open_bar_menu(bar, act, animate=False)
                    return True
            if self.drag and e.buttons():                 # (the press that opened it is still down: it went to the title, and so do the moves)
                self._slide(gp)
                return True
            if not self.inside(gp) and isinstance(obj, QWidget) and not isinstance(obj, MenuPanel):
                return True                                # (nothing under the menus lights up)
            return self._pass_on(obj, e, gp) if self.inside(gp) else False
        if t == QEvent.MouseButtonRelease and self.inside(global_pos(obj, e)):
            return self._pass_on(obj, e, global_pos(obj, e))
        if t == QEvent.Wheel:
            return not self.inside(global_pos(obj, e))
        if t == QEvent.ShortcutOverride:
            e.accept()
            return False
        if t == QEvent.KeyPress:
            return self.key(e)
        if t == QEvent.ApplicationDeactivate or t == QEvent.Hide and obj is self.host:       # (its window closed by the title bar's X: no click of ours told)
            self.close(False)
        return False

    def _pass_on(self, obj, e, gp):
        """A mouse event over a menu that went to another widget - the button whose press opened the menu keeps the mouse (the
        system's popup opened and was put away during that press: the release never reached it), so the menu had no hover and its
        submenus did not open: it goes to what is under the pointer in the menu instead."""
        if not isinstance(obj, QWidget):
            return False
        p = self._panel_at(gp)
        if p is None:
            return False
        target = p.childAt(p.mapFromGlobal(gp)) or p
        if obj is target or obj is p or p.isAncestorOf(obj):
            return False                                   # (it is where it should be)
        ev = QMouseEvent(e.type(), QPointF(target.mapFromGlobal(gp)), QPointF(gp), e.button(), e.buttons(), e.modifiers())
        QApplication.sendEvent(target, ev)
        return True

    def _panel_at(self, gp):
        for p in reversed(self.panels):
            if shiboken6.isValid(p) and not p.closing and QRect(p.mapToGlobal(QPoint(0, 0)), p.size()).contains(gp):
                return p
        return None

    def _slide(self, gp):
        """The pointer moved with the opening press still down: the item under it lights."""
        p = self._panel_at(gp)
        if p is None:
            return
        i = p.row_at(p.mapFromGlobal(gp))
        p.set_hot(i if i >= 0 and p.rows[i].kind == "item" else -1)

    def _let_go(self, gp):
        """The opening press was let go: over an item that chooses it; over the title it came from the menu stays open; elsewhere it closes."""
        self.drag = False
        p = self._panel_at(gp)
        if time.monotonic() - self.t0 < 0.4 and (gp - self.p0).manhattanLength() < 6:
            return True                                    # (a click, not a hold: the menu stays up for the next click)
        if p is not None:
            i = p.row_at(p.mapFromGlobal(gp))
            if i >= 0 and p.rows[i].kind == "item" and p.rows[i].selectable:
                if p.rows[i].submenu is not None:
                    p.open_sub(i)
                else:
                    self.choose(p.rows[i].action)
            return True
        if self.bar is not None and not self.origin.contains(gp):
            self.close(True)
            return True
        return False

    def key(self, e):
        if self.passing:
            return False
        panels = [p for p in self.panels if shiboken6.isValid(p) and not p.closing]
        if not panels:
            return False
        top = panels[-1]
        k = e.key()
        field = QApplication.focusWidget()
        search = panels[0].search_field()
        typed = not e.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier) and k not in (Qt.Key_Escape, Qt.Key_Tab, Qt.Key_Backtab) \
            and (e.text().strip() or search is not None and search.text() and e.text() or k in (Qt.Key_Backspace, Qt.Key_Delete))
        browse = k in (Qt.Key_Up, Qt.Key_Down, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Left, Qt.Key_Right, Qt.Key_Home, Qt.Key_End)
        if k != Qt.Key_Escape and isinstance(field, QLineEdit) and any(p.isAncestorOf(field) for p in panels):
            if field is not search or search.text() or not browse:
                if field is search and len(panels) > 1 and typed:
                    panels[0].close_sub()                  # (typing a search: a submenu opened by the pointer goes away)
                return False                               # (a search box in the menu: its keys are its own; Up and Down are the box's too)
            # (an empty search box: the arrows and Enter go through the categories, as in a menu without one; letters stay a search)
        elif search is not None and (typed or search.text() and browse and k in (Qt.Key_Up, Qt.Key_Down, Qt.Key_Return, Qt.Key_Enter)):
            if len(panels) > 1:                            # a menu with a search box: what is typed is a search wherever the focus went
                panels[0].close_sub()                      #  (not the letters that choose items), and the box has the focus again
            search.setFocus(Qt.OtherFocusReason)
            self.passing = True                            # (a box that did not get the focus: the key would be handed to it again and again)
            try:
                QApplication.sendEvent(search, e)
            finally:
                self.passing = False
            return True
        if k == Qt.Key_Escape:
            if len(panels) > 1:
                panels[-2].close_sub()
                panels[-2].update()
            else:
                self.close(True)
            return True
        if k == Qt.Key_Left:
            if len(panels) > 1:
                panels[-2].close_sub()
            elif self.bar is not None:
                self._neighbour(-1)
            return True
        if k == Qt.Key_Right and top.hot >= 0 and top.rows[top.hot].kind == "item" and top.rows[top.hot].submenu is None \
                and self.bar is not None and len(panels) == 1:
            self._neighbour(1)
            return True
        if k == Qt.Key_Tab:
            return True
        return top.key(e)

    def _neighbour(self, step):
        acts = [a for a in self.bar.actions() if a.menu() is not None and a.isEnabled() and a.isVisible()]
        if self.bar_action in acts and len(acts) > 1:
            open_bar_menu(self.bar, acts[(acts.index(self.bar_action) + step) % len(acts)], animate=False)


# -- ways in -----------------------------------------------------------------------------------------------------------------------

def is_open(menu):
    """menu is open in the window now (not closing)."""
    return _session is not None and not _session.done and _session.menu is menu


def usable(menu):
    return ENABLED and menu is not None and bool(menu.actions()) and QApplication.instance() is not None


def show(menu, pos, blocking=False, bar=None, bar_action=None, animate=True, owner=None, align=None, min_width=0, origin=None):
    """Open menu with its corner at pos (screen). Blocking: waits, and returns the action chosen (None: none)."""
    global _session
    host = host_for(menu, pos)
    if host is None:
        return None if blocking else None
    if _session is not None:
        _session.close(False)
    _logged[0] = 0
    note(f"open {menu.title() or type(menu).__name__} bar={bar is not None} owner={owner is not None} host={type(host).__name__}")
    s = _session = Session(menu, host, bar, bar_action, owner, align, min_width)
    if origin is not None:
        s.origin = origin
    s.start(pos, animate)
    if blocking:
        s.loop = QEventLoop()
        s.loop.exec()
        return s.chosen
    return None


def open_bar_menu(bar, action, animate=True):
    """The menu of a title of a menu bar, under the title."""
    menu = action.menu()
    r = bar.actionGeometry(action)
    pos = bar.mapToGlobal(QPoint(r.left(), bar.height()))              # (under the bar: its titles are a little shorter than it)
    show(menu, pos, bar=bar, bar_action=action, animate=animate,
         origin=QRect(bar.mapToGlobal(r.topLeft()), r.size()))


_QMenu = QtWidgets.QMenu                    # (Qt's own; the class the program makes its menus from is Menu, put in its place in PySide6.QtWidgets below)


class _Meta(type(_QMenu)):
    """isinstance(x, QMenu) stays true for Qt's own menus too (a menu bar's, a text field's context menu)."""

    def __instancecheck__(cls, obj):
        return isinstance(obj, _QMenu) if cls is Menu else type.__instancecheck__(cls, obj)

    def __subclasscheck__(cls, sub):
        return issubclass(sub, _QMenu) if cls is Menu else type.__subclasscheck__(cls, sub)


class Menu(_QMenu, metaclass=_Meta):
    """QMenu whose exec() and popup() open it in the window (see the top of the file)."""

    def exec(self, *args):
        self.setProperty("kcRan", True)                   # (run as a context menu: thrown away once nothing holds it - closedwindows.py)
        if args and not isinstance(args[0], (QPoint, QPointF)) or not usable(self) or host_for(self) is None:
            return self._native_exec(*args)
        pos = args[0] if args else QCursor.pos()
        return show(self, QPoint(int(pos.x()), int(pos.y())), blocking=True)

    exec_ = exec

    def _native_exec(self, *args):
        """The system's own menu, run as exec() does (popup, wait until it hides, the action chosen)."""
        from PySide6.QtCore import QEventLoop
        pos = args[0] if args and isinstance(args[0], (QPoint, QPointF)) else QCursor.pos()
        chosen, loop = [], QEventLoop()
        self.triggered.connect(chosen.append)
        self.aboutToHide.connect(loop.quit)
        _QMenu.popup(self, QPoint(int(pos.x()), int(pos.y())))
        loop.exec()
        try:
            self.triggered.disconnect(chosen.append)
            self.aboutToHide.disconnect(loop.quit)
        except (RuntimeError, TypeError):
            pass
        return chosen[0] if chosen else None

    def close(self):
        if _session is not None and _session.menu is self:        # (a choice made in a widget of the menu - a search box - closes it as Qt's would)
            _session.close(True)
            return True
        return _QMenu.close(self)

    def hide(self):
        if _session is not None and _session.menu is self:
            _session.close(True)
        else:
            _QMenu.hide(self)

    def popup(self, pos, *args):
        if not usable(self) or host_for(self) is None:
            return _QMenu.popup(self, pos, *args)
        show(self, QPoint(int(pos.x()), int(pos.y())))


QtWidgets.QMenu = Menu


_QCombo = QtWidgets.QComboBox


class _ComboMeta(type(_QCombo)):
    def __instancecheck__(cls, obj):
        return isinstance(obj, _QCombo) if cls is Combo else type.__instancecheck__(cls, obj)

    def __subclasscheck__(cls, sub):
        return issubclass(sub, _QCombo) if cls is Combo else type.__subclasscheck__(cls, sub)


class Combo(_QCombo, metaclass=_ComboMeta):
    """QComboBox whose list opens in the window, over the box with the chosen item on it (as the style has it)."""

    def showPopup(self):
        if ENABLED and not self.isEditable() and self.count() and host_for(self) is not None and _session is None:
            open_combo(self)
        else:
            _QCombo.showPopup(self)

    def hidePopup(self):
        if _session is not None and _session.owner is self:
            _session.close(True)
        else:
            _QCombo.hidePopup(self)


QtWidgets.QComboBox = Combo


def open_combo(combo):
    """The items of a combo box as a menu, the chosen one over the box."""
    host = host_for(combo)
    menu = Menu(combo.window())
    menu.setProperty("kcWin", True)
    model, here = combo.model(), None
    for i in range(combo.count()):
        idx = model.index(i, combo.modelColumn(), combo.rootModelIndex())
        if combo.itemData(i, Qt.AccessibleDescriptionRole) == "separator":
            menu.addSeparator()
            continue
        a = menu.addAction(combo.itemIcon(i), combo.itemText(i))
        a.setEnabled(bool(model.flags(idx) & Qt.ItemIsEnabled))

        def pick(_c=False, i=i, text=combo.itemText(i)):
            combo.setCurrentIndex(i)
            combo.activated.emit(i)
            if shiboken6.isValid(combo):                   # (what was chosen may have made the panel it is in again)
                combo.textActivated.emit(text)
        a.triggered.connect(pick)
        if i == combo.currentIndex():
            here = a
    r = inplace.window_rect(combo, combo.rect())
    show(menu, host.mapToGlobal(r.topLeft()), owner=combo, align=here, min_width=r.width())


def install():
    """Every opening of a QMenu comes here (see the top). Called once, with the application made."""
    if not ENABLED:
        return
    def press(obj, e):
        bar = obj if isinstance(obj, QMenuBar) else obj.parent() if isinstance(obj, QWidget) and isinstance(obj.parent(), QMenuBar) else None
        if bar is None or e.button() != Qt.LeftButton:
            return False
        act = bar.actionAt(obj.mapTo(bar, e.position().toPoint()))
        if act is None or act.menu() is None or not act.isEnabled() or host_for(act.menu()) is None:
            return False
        if _session is not None and _session.bar_action is act:
            _session.close(True)
            return True
        open_bar_menu(bar, act)
        return True

    def native(obj, e):
        """A menu the system opens by itself (a tool button's, an Alt+letter of the bar): put away, shown here."""
        if isinstance(obj, QMenu) and obj.isWindow() and obj.property("kcNative") is None and not obj.property("kcWin"):
            if host_for(obj) is None:
                return False
            obj.setProperty("kcNative", True)
            pos = obj.pos()

            def swap():
                obj.setProperty("kcNative", None)
                if not shiboken6.isValid(obj) or not obj.isVisible():
                    return
                obj.hide()
                host = host_for(obj, pos)
                if host is not None and QApplication.activeWindow() is not host:
                    host.activateWindow()                  # (the popup put away stays the active window for a while: the search box could not take the focus)
                bar = obj.parent() if isinstance(obj.parent(), QMenuBar) else None
                act = next((a for a in bar.actions() if a.menu() is obj), None) if bar is not None else None
                show(obj, pos, bar=bar, bar_action=act, blocking=bar is None)    # (blocking: the hide ends Qt's exec(), and its caller - a field's createStandardContextMenu - would delete the menu under the open panel; waiting here keeps exec() from returning until it is shut)
            QTimer.singleShot(0, swap)
        return False

    def tidy(_obj, e):
        if e.type() == QEvent.MouseButtonPress or e.key() == Qt.Key_Escape:
            clear_leftovers()
        return False                                       # (the click and the key are whoever's they were)

    appevents.watch(QApplication.instance(), [QEvent.MouseButtonPress], press, first=True)
    appevents.watch(QApplication.instance(), [QEvent.MouseButtonPress, QEvent.KeyPress], tidy, first=True)
    appevents.watch(QApplication.instance(), [QEvent.Show], native, first=True)
