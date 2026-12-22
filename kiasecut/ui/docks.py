"""The main window's panels: each is a Dock (a widget holding one panel), put in groups of tabs, the groups side by side in splitters,
or floating in windows of their own. What is where is a tree (dockmodel.py, no Qt): every change is made there and the widgets are
made again from it, so the window and what is saved (JSON, in Layout files and the settings) cannot disagree.

Dragging a group's title bar, a tab (taken out of its bar) or the empty part of a tab bar (the whole group) drags the panels inside
the window: a ghost follows the pointer and the drop targets light up (DropOverlay: a cross of buttons in the group under the
pointer - its tabs, or beside it - and one at each edge of the window, as Kdenlive's; the strip along an edge of a group or of the
window is a target too, as Premiere's). Let go on one and the panels go there; over none, they float in a window. A floating window
is moved by the strip along its top (the system moves it, so it goes to any screen) and resized by its edges; 放回 or a double-click
puts it back. Its group's title bar (the whole group), a tab, or the empty part of its tab bar is dragged with Qt's drag and drop (under Wayland only that tells
the window the pointer comes to where it is): the drop targets are up in the main window and in the other floating windows (their tabs).

Panels arranges them (the built-in layouts), keeps which side panel was used last (`active`: the one whose tab was switched to, that
was clicked in or the pointer came into; an effect's 編輯位置 / 編輯遮罩 in the 效果 panel works while it is the one in use). Every
panel's tab stays where it is whatever is selected (set_usable): one the selection has no use for says so (its NOTES) instead of going
away. A panel closed on purpose (its X, or the 視窗 menu) stays closed.

鎖定版面 (Panels.set_locked, kept per set of panels in the settings: remember_lock): the user's hands are off the arrangement - no
panel is dragged out (no drop target comes up), floated, put back or closed, and no tab is moved in its bar; the title bars say so with a
faint padlock where their buttons were. The splitters still resize (as Premiere's locked panels), a floating window is still moved and
resized as a window, another layout is still switched to, and a panel is still opened (視窗, or the program showing one). What the
program itself does (float_dock, dock_back, close, show: the 聲音 page's node graph) is not held back: the lock is on the user's gestures.
"""
import sys

import shiboken6
from PySide6.QtCore import QCoreApplication, QEvent, QMimeData, QObject, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QDrag, QGuiApplication, QIcon, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QBoxLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSplitter, QStackedWidget, QTabBar,
                               QVBoxLayout, QWidget)

from ..i18n import N_, tr
from .. import shortcuts
from . import appevents, dockmodel, escapekey, icons
from .dockmodel import H, ROOT, V, Group, Layout, Split
from .menukeys import Menu

LEFT = ("library", "assets", "vfx", "compounds", "transitions", "soundlib")    # the browsers by kind (browsers.py): 本專案 / 我的 Library / 內建 in each
SIDE = ("inspector", "effects", "mask", "beats", "subtitles", "curves", "rack")
TOOLS = ("tools",)                                    # the tool bar (toolstrip.py): the 製圖 layout's, a panel to open in the others
WITH_TIMELINE = ("nodes", "keysheet", "subtitle_list")  # side panels that sit with the timeline: they want room
VIEWS = ("scopes", "track")                          # opened when wanted (示波器 scopes_panel.py, 追蹤 track_panel.py): they come back with the side panels
TITLES = {"library": N_("素材"), "assets": N_("基礎物件"), "vfx": "VFX", "compounds": N_("複合片段"), "transitions": N_("轉場"),
          "preview": N_("預覽"), "tools": N_("工具"), "layers": N_("圖層"), "inspector": N_("屬性"), "effects": N_("效果"), "soundlib": N_("聲音效果預設"), "mask": N_("遮罩"), "beats": N_("節拍"),
          "subtitles": N_("字幕"), "curves": N_("關鍵幀曲線"), "rack": N_("全局參數架"), "nodes": N_("節點"), "keysheet": N_("關鍵幀"), "subtitle_list": N_("字幕列表"), "scopes": N_("示波器"), "track": N_("追蹤"), "timeline": N_("時間線")}
ORDER = LEFT + ("preview",) + TOOLS + SIDE + VIEWS + WITH_TIMELINE + ("layers", "timeline")
USED = SIDE + WITH_TIMELINE                  # the panels the one in use (Panels.active) can be
NOTES = {"compounds": N_("這個專案沒有複合片段"), "layers": N_("開啟靜態片段（一張圖片）才有圖層"),
         "effects": N_("選取的片段沒有效果可用"), "soundlib": N_("選取一個有聲音的片段"), "mask": N_("選取的片段不能加遮罩"), "beats": N_("選取一個有聲音的片段"),
         "subtitles": N_("選取文字片段"), "curves": N_("選取一個片段"), "nodes": N_("選取有節點效果的片段"), "keysheet": N_("選取一個片段")}
FAMILIES = (LEFT, SIDE + VIEWS, WITH_TIMELINE + ("layers", "timeline"))
SASH = 6
GRIP = 12                                    # (a tool bar's grip)
BAR_MAX = 52                                 # (and how thick a tool bar can be)


class Spec:
    """Which panels a set of them (Panels) has, what they are called, which ones the one in use can be, which tabs a closed one
    comes back into, and how the built-in arrangement puts them. The main window's is MAIN, the 聲音 page's is in audio_page.py."""

    def __init__(self, order, titles, notes=None, used=(), families=(), arrange=None, beside=None, active=None, optional=(), bars=()):
        self.bars = tuple(bars)                 # tool bars: a group of one of them is a strip along the picture, lying or standing by where it is
        self.optional = tuple(optional)         # panels a layout saved without them leaves closed (they were never in it)
        self.order, self.titles, self.notes = tuple(order), titles, notes or {}
        self.used, self.families, self.beside = tuple(used), tuple(families), beside or {}
        self.arrange = arrange                  # arrange(ident) -> (root node, keys closed)
        self.active = active

    def family(self, key):
        """The panels of the kind of `key` (those whose tabs it joins when it comes back), in order."""
        for f in self.families:
            if key in f:
                return [k for k in f if k != key]
        return []


def _arrange_main(ident):
    if ident == "design":                     # as the design programs have it: the picture big in the middle with the tool bar lying above it and the
        closed = ("curves", "beats", "subtitles", "timeline", "keysheet", "subtitle_list", "transitions") + VIEWS    # nodes below, the browsers on the left, properties and layers on the
        #                                                           right (no timeline: it would hold the column as wide as itself; 視窗 opens it)
        browsers = Split(V, [Group(["assets", "library", "vfx"], "assets"), Group(["compounds"])], [530, 350])
        middle = Split(V, [Group(["tools"]), Group(["preview"]), Group(["nodes"])], [54, 642, 187])
        right = Split(V, [Group([k for k in SIDE if k not in closed], "inspector"), Group(["layers"])], [443, 437])
        root = Split(H, [browsers, middle, right], [350, 1118, 440])
    else:                                     # 一般剪片: the panels around the preview, the timeline below
        closed = ("tools", "layers") + VIEWS               # (the layers of a picture take the timeline's place there; the 製圖 page has them as a panel)
        root = Split(V, [Split(H, [Group(list(LEFT), "library"), Group(["preview"]), Group(list(SIDE), "inspector")], [360, 840, 420]),
                         Group(["timeline", *WITH_TIMELINE], "timeline")], [560, 360])
    return root, closed


MIME = "application/x-kiasecut-panels"     # what Qt's drag of panels out of a floating window carries (their keys)


def wayland():
    return QGuiApplication.platformName().lower().startswith("wayland")


def family(key):
    """The panels of the kind of `key` (those whose tabs it joins when it comes back), in order."""
    for f in FAMILIES:
        if key in f:
            return [k for k in f if k != key]
    return []


MAIN = Spec(ORDER, TITLES, NOTES, USED, FAMILIES, _arrange_main, beside={"tools": ("preview", "left")}, active="inspector",
            optional=TOOLS + VIEWS + ("soundlib", "subtitle_list"), bars=TOOLS)


class Dock(QWidget):
    """One panel: its widget, and the page that says why it has nothing to show."""
    visibilityChanged = Signal(bool)

    def __init__(self, key, widget, parent=None, spec=MAIN):
        super().__init__(parent)
        self.key, self.spec = key, spec
        self.setObjectName("dock_" + key)
        self.setWindowTitle(tr(spec.titles[key], "tab"))       # (its tab's words: seven share the side; 視窗's menu says them whole)
        self.user_closed = False             # closed on purpose
        self.panels = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        self.stack.addWidget(widget)
        note = QLabel(tr(spec.notes.get(key, "")))
        note.setAlignment(Qt.AlignCenter)
        note.setObjectName("viewer")
        self.stack.addWidget(note)
        lay.addWidget(self.stack)
        self.setMinimumHeight(20 if key in spec.bars else 60)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Ignored)   # (its contents do not hold its height up: 關鍵幀 asked for 636 px)

    def widget(self):
        return self.stack.widget(0)

    def full_title(self):
        return tr(self.spec.titles[self.key])

    def isFloating(self):
        g = self.panels.layout.group_of(self.key) if self.panels is not None else None
        return g is not None and self.panels.layout.float_of(g) is not None

    def showEvent(self, e):
        super().showEvent(e)
        self.visibilityChanged.emit(True)

    def hideEvent(self, e):
        super().hideEvent(e)
        self.visibilityChanged.emit(False)


class TitleBar(QWidget):
    """A group's title bar: the name of the panel in front, 浮動 / 放回, close; dragged, it takes the whole group."""

    def __init__(self, group):
        super().__init__(group)
        self.gw = group
        self.setObjectName("docktitle")
        self.setAttribute(Qt.WA_StyledBackground)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 1, 2, 1)
        lay.setSpacing(0)
        self.label = QLabel()
        self.label.setObjectName("docklabel")
        lay.addWidget(self.label)
        lay.addStretch()
        self.lock = QLabel()                           # (while the layout is locked: a faint padlock where the buttons were)
        self.lock.setObjectName("docklock")
        self.lock.setPixmap(icons.icon("lock").pixmap(QSize(11, 11), QIcon.Disabled))
        self.lock.setContentsMargins(0, 0, 4, 0)
        self.lock.setToolTip(tr("版面已鎖定"))
        self.lock.hide()
        lay.addWidget(self.lock)
        self.buttons = {}
        for name, tip, fn in (("float", N_("浮動視窗 / 放回主視窗（也可以雙擊標題）"), group.toggle_float),
                              ("close", N_("關閉（視窗選單可以再打開）"), group.close_front)):
            b = self.buttons[name] = QPushButton()
            b.setObjectName("tool")
            b.setIcon(icons.icon(name))
            b.setIconSize(QSize(12, 12))
            b.setFixedSize(18, 18)
            b.setProperty("touchKeep", True)                # (Android too: the user wants the desktop's title bar)
            b.setToolTip(tr(tip))
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(fn)
            lay.addWidget(b)
        b = self.buttons["back"] = QPushButton()          # (only while the panel fills the window)
        b.setObjectName("tool")
        b.setText("←")
        b.setFixedSize(26, 18)
        b.setProperty("touchKeep", True)
        b.setToolTip(tr("返回原本版面"))
        b.setFocusPolicy(Qt.NoFocus)
        b.clicked.connect(group.panels.restore_fullscreen)
        b.hide()
        lay.addWidget(b)
        self.press = None
        self.custom = False
        self.grip = False

    def set_grip(self, on, wide):
        """A tool bar's group has no title: a narrow grip to drag it by (and to right-click), across the top of a standing strip (wide) or
        down the left of a lying one."""
        self.grip = on
        self.label.setVisible(not on)
        for name, b in self.buttons.items():
            b.setVisible(not on and name != "back")
        self.gw.update_title()                               # (which buttons show also depends on a full-screen panel)
        big = 16777215
        self.setMinimumSize(0, 0)
        self.setMaximumSize(big, big)
        if on:
            self.setFixedHeight(GRIP) if wide else self.setFixedWidth(GRIP)
        self.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.grip:
            p = QPainter(self)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 70))
            wide = self.height() <= self.width()
            for i in (-1, 0, 1):
                c = self.rect().center()
                p.drawEllipse(c + (QPoint(i * 6, 0) if wide else QPoint(0, i * 6)), 1, 1)

    def sizeHint(self):
        return QSize(80, self._tall())

    def minimumSizeHint(self):
        return QSize(40, self._tall())

    @staticmethod
    def _tall():
        """22 px (on Android too: the user chose the desktop's title bar there, 2026-12-11)."""
        return 22

    def mousePressEvent(self, e):
        self.press = e.position().toPoint() if e.button() == Qt.LeftButton else None

    def mouseMoveEvent(self, e):
        if self.custom:
            self.gw.drag_by(self, e)
        elif self.press is not None and e.buttons() & Qt.LeftButton and self.gw.panels._maximized is None \
                and (e.position().toPoint() - self.press).manhattanLength() > QApplication.startDragDistance():
            self.press = None
            self.custom = self.gw.start_drag(self, e)

    def mouseReleaseEvent(self, e):
        if self.custom:
            self.custom = False
            self.gw.drag_by(self, e)
        self.press = None

    def mouseDoubleClickEvent(self, e):
        self.gw.toggle_float()

    def contextMenuEvent(self, e):
        self.gw.panels.show_menu(self.gw.front(), e.globalPos())


class GroupWidget(QWidget):
    """A Group as widgets: title bar, tabs (when there are several panels), the panel in front."""

    def __init__(self, panels, group, window=None):
        super().__init__()
        self.panels, self.group, self.window_ = panels, group, window          # window: the FloatWindow it is in, or None
        self.press = None                      # (where, key or None) of a press on the tab bar
        self.dragging = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.title = TitleBar(self)
        lay.addWidget(self.title)
        self.bar = QTabBar()
        self.bar.setObjectName("docktabs")
        self.bar.setDrawBase(False)
        self.bar.setExpanding(False)
        self.bar.setMovable(not panels.locked)
        self.bar.setUsesScrollButtons(True)
        self.bar.setElideMode(Qt.ElideNone)
        self.bar.setFocusPolicy(Qt.NoFocus)
        self.bar.installEventFilter(self)
        lay.addWidget(self.bar)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.bar.currentChanged.connect(self._tab)
        self.bar.tabMoved.connect(self._moved)

    def sync(self):
        """The tabs and the panels as the Group has them now (the panels already here stay where they are: moving a panel's widget
        costs, the preview and the node editor most)."""
        want, bar = list(self.group.panels), self.bar
        bar.blockSignals(True)
        for i in reversed(range(bar.count())):
            if bar.tabData(i) not in want:
                self.stack.removeWidget(self.panels.docks[bar.tabData(i)])
                bar.removeTab(i)
        for pos, k in enumerate(want):
            have = self.keys()
            if k in have:
                if have.index(k) != pos:
                    bar.moveTab(have.index(k), pos)
            else:
                d = self.panels.docks[k]
                bar.insertTab(pos, d.windowTitle())
                bar.setTabData(pos, k)
                self.stack.addWidget(d)
        bar.blockSignals(False)
        bar.setVisible(len(want) > 1)
        self.select(self.group.current, quiet=True)

    def fit_bar(self):
        """A group of one tool bar (Spec.bars) is a strip: standing in a column (beside others), lying in a row (above or below others),
        never thicker than BAR_MAX; it asks the bar to stand or lie. Anywhere else (tabbed, floating, alone) it is as other groups are."""
        keys = self.group.panels
        bar = len(keys) == 1 and keys[0] in self.panels.spec.bars and self.window_ is None
        parent = self.panels.layout.parent_of(self.group) if bar else None
        orient = parent.orient if isinstance(parent, Split) else None
        lying = orient == V
        big = 16777215
        self.setMinimumSize(0, 0)
        self.setMaximumSize(big, big)
        lay = self.layout()
        lay.setDirection(QBoxLayout.LeftToRight if lying else QBoxLayout.TopToBottom)
        self.title.set_grip(bar, not lying)
        if bar and orient is not None:
            self.setMaximumHeight(BAR_MAX) if lying else self.setMaximumWidth(BAR_MAX)
        if keys:
            w = self.panels.docks[keys[0]].widget()
            if hasattr(w, "set_lying"):
                w.set_lying(lying)

    def keys(self):
        return [self.bar.tabData(i) for i in range(self.bar.count())]

    def front(self):
        return self.panels.docks.get(self.group.current)

    def select(self, key, quiet=False):
        if key in self.keys():
            self.bar.blockSignals(quiet)
            self.bar.setCurrentIndex(self.keys().index(key))
            self.bar.blockSignals(False)
            self.stack.setCurrentWidget(self.panels.docks[key])
            self.group.current = key
        self.update_title()

    def update_title(self):
        f = self.front()
        self.title.label.setText(f.full_title() if f is not None else "")
        full, locked = self.panels._maximized is not None, self.panels.locked
        for name, b in self.title.buttons.items():           # full screen: only the way back is left; locked: neither float nor close
            b.setVisible(not full and not self.title.grip and not locked if name != "back" else full)
        self.title.lock.setVisible(locked and not full and not self.title.grip)
        self.title.buttons["float"].setToolTip(tr("放回主視窗") if self.window_ is not None else tr("浮動視窗 / 放回主視窗（也可以雙擊標題）"))

    def show_lock(self):
        """As the layout's lock is now: the tabs stay where they are, the title bar has its padlock."""
        self.bar.setMovable(not self.panels.locked)
        self.update_title()

    def _tab(self, i):
        k = self.bar.tabData(i)
        if k is not None:
            self.stack.setCurrentWidget(self.panels.docks[k])
            self.group.current = k
            self.update_title()
            self.panels.current_changed(k)

    def _moved(self, _a, _b):
        self.group.panels = self.keys()

    def toggle_float(self):
        if self.panels._maximized is not None or self.panels.locked:           # (a full-screen panel only goes back; a locked layout stays)
            return
        if self.window_ is not None:
            self.panels.dock_back(self.group)
        else:
            self.panels.float_group(self.group)

    def close_front(self):
        f = self.front()
        if f is not None and not self.panels.locked:
            self.panels.close(f.key)

    def start_drag(self, src, e):
        """Dragged by its title: the whole group to a drop target (out of a floating window by Qt's drag: it is over when this returns)."""
        if self.window_ is not None:
            self.panels.drag_out(self.group.front_first(), src)
            return False
        return self.panels.begin_drag(self.group.front_first(), src, e)

    def drag_by(self, src, e):
        if self.window_ is None:
            self.panels.drag_event(src, e)

    # the tab bar: a tab taken out of it, or the empty part of it, is a drag
    def eventFilter(self, bar, e):
        t = e.type()
        if t == QEvent.ContextMenu:
            i = bar.tabAt(e.pos())
            self.panels.show_menu(self.panels.docks.get(bar.tabData(i)) if i >= 0 else self.front(), e.globalPos())
            return True
        if self.dragging and t in (QEvent.MouseMove, QEvent.MouseButtonRelease):
            if t == QEvent.MouseButtonRelease:
                self.dragging = False
            self.panels.drag_event(bar, e)
            return True
        if t == QEvent.MouseButtonPress and e.button() == Qt.LeftButton:
            pos = e.position().toPoint()
            i = bar.tabAt(pos)
            if self.panels.locked:                     # (locked: a tab is only switched to, nothing is dragged)
                self.press = None
                return i < 0
            self.press = (pos, bar.tabData(i) if i >= 0 else None)
            return i < 0
        if t == QEvent.MouseMove and self.press is not None and e.buttons() & Qt.LeftButton:
            pos, key = self.press
            here = e.position().toPoint()
            if key is None:
                if (here - pos).manhattanLength() > QApplication.startDragDistance():
                    self.press = None
                    if self.window_ is not None:
                        self.panels.drag_out(self.group.front_first(), bar)
                    else:
                        self.dragging = self.panels.begin_drag(self.group.front_first(), bar, e)
                return True
            if not bar.rect().adjusted(-4, -4, 4, 4).contains(here):          # (out of its bar: no longer a tab moved there)
                self.press = None
                QApplication.sendEvent(bar, QMouseEvent(QEvent.MouseButtonRelease, e.position(), e.globalPosition(), Qt.LeftButton,
                                                        Qt.NoButton, e.modifiers()))
                if self.window_ is not None:
                    self.panels.drag_out([key], bar)
                else:
                    self.dragging = self.panels.begin_drag([key], bar, e)
                return True
        elif t == QEvent.MouseButtonRelease and self.press is not None:
            had = self.press[1]
            self.press = None
            return had is None
        return False


class MoveStrip(QWidget):
    """The strip along the top of a floating window: dragged, the window moves (to any screen); double-clicked, it goes back."""

    def __init__(self, fw):
        super().__init__(fw)
        self.fw = fw
        self.setObjectName("movestrip")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setFixedHeight(12)
        self.setCursor(Qt.SizeAllCursor)
        self.moving = False

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.moving = self.fw.start_move(e)

    def mouseMoveEvent(self, e):
        if self.moving:
            self.fw.moved_by(e)

    def mouseReleaseEvent(self, _e):
        self.moving = False
        self.fw.manual = None

    def mouseDoubleClickEvent(self, _e):
        if self.fw.gw is not None and not self.fw.panels.locked:
            self.fw.panels.dock_back(self.fw.gw.group)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setPen(Qt.NoPen)
        p.setBrush(QGuiApplication.palette().mid().color())
        c = self.rect().center()
        for dx in range(-12, 13, 6):
            p.drawEllipse(QPoint(c.x() + dx, c.y()), 1, 1)


class FloatWindow(QWidget):
    """A group of panels in a window of its own (frameless: its title bar is the group's), over the main window; the system moves and
    resizes it (so it goes to any screen, and it works under Wayland, which gives the program no pointer while a window is moved)."""
    EDGE = 5
    MIN = QSize(360, 240)

    def __init__(self, panels, parent):
        super().__init__(parent, Qt.Tool | Qt.FramelessWindowHint)
        self.panels = panels
        self.float = None                      # its dockmodel.Float
        self.setObjectName("floatpane")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setMouseTracking(True)
        self.setMinimumSize(self.MIN)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(self.EDGE, 0, self.EDGE, self.EDGE)
        lay.setSpacing(0)
        self.strip = MoveStrip(self)
        lay.addWidget(self.strip)
        self.gw = None
        self.manual = None

    def set_group(self, gw):
        if self.gw is not None:
            self.layout().removeWidget(self.gw)
            self.gw.setParent(None)
            self.gw.deleteLater()
        self.gw = gw
        self.layout().addWidget(gw)

    def start_move(self, e):
        """True when the mouse events have to move it (the system could not)."""
        h = self.windowHandle()
        if h is not None and h.startSystemMove():
            return False                       # (the system has the pointer now)
        self.manual = e.globalPosition().toPoint() - self.pos()
        return True

    def moved_by(self, e):
        if self.manual is not None:
            self.move(e.globalPosition().toPoint() - self.manual)

    def edges_at(self, p):
        e, r = self.EDGE + 1, self.rect()
        ed = Qt.Edges()
        if p.x() < e:
            ed |= Qt.LeftEdge
        if p.x() > r.width() - e:
            ed |= Qt.RightEdge
        if p.y() < e:
            ed |= Qt.TopEdge
        if p.y() > r.height() - e:
            ed |= Qt.BottomEdge
        return ed

    def mouseMoveEvent(self, e):
        ed = self.edges_at(e.position().toPoint())
        left, right, top, bottom = (bool(ed & x) for x in (Qt.LeftEdge, Qt.RightEdge, Qt.TopEdge, Qt.BottomEdge))
        self.setCursor(Qt.SizeFDiagCursor if (left and top) or (right and bottom) else Qt.SizeBDiagCursor if (right and top) or (left and bottom)
                       else Qt.SizeHorCursor if left or right else Qt.SizeVerCursor if top or bottom else Qt.ArrowCursor)

    def mousePressEvent(self, e):
        ed = self.edges_at(e.position().toPoint())
        if e.button() == Qt.LeftButton and ed and self.windowHandle() is not None:
            self.windowHandle().startSystemResize(ed)

    def moveEvent(self, e):
        super().moveEvent(e)
        self.remember()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.remember()

    def remember(self):
        if self.float is not None and self.isVisible():
            g = self.geometry()
            self.float.geom = [g.x(), g.y(), g.width(), g.height()]


class DropOverlay(QWidget):
    """Over the main window while panels are dragged (as Kdenlive's and Premiere's drop targets): a cross of five buttons in the group
    under the pointer (above, left, right, below, into its tabs) and one at each edge of the window; the pointer on one lights the place
    the panels go. The strip along an edge of a group docks to that side and the strip along the window's edge at its edge; the
    middle of a group off the buttons is its tabs; dropped outside the window the panels float where they are."""
    SIZE, GAP, BAND = 36, 4, 20

    def __init__(self, win):
        super().__init__(win)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.rects = {}                       # Group -> its rectangle in the window
        self.bound = QRect()                  # the whole of them
        self.target = None                    # the Group under the pointer
        self.hover = None                     # (zone, Group or ROOT): zone top left center right bottom, or "edge-" + side
        self.panels = None                    # set while it takes Qt's drops (Panels.drag_out)
        self.center_only = False              # over a floating window: only into its tabs
        self.hide()

    def take_drops(self, panels, center_only):
        self.panels, self.center_only = panels, center_only
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        self.setAcceptDrops(True)

    def _ours(self, e):
        return self.panels is not None and self.panels.dnd is not None and e.mimeData().hasFormat(MIME)

    def dragEnterEvent(self, e):
        if self._ours(e):
            e.acceptProposedAction()
            self.update_pointer(e.position().toPoint())
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if not self._ours(e):
            e.ignore()
            return
        self.update_pointer(e.position().toPoint())
        if self.hover is not None:
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragLeaveEvent(self, _e):
        self.target = self.hover = None
        self.update()

    def dropEvent(self, e):
        if not self._ours(e):
            e.ignore()
            return
        self.update_pointer(e.position().toPoint())
        if self.hover is None:
            e.ignore()
            return
        self.panels.dnd["to"] = self.hover
        e.acceptProposedAction()

    def setup(self, widgets):
        """widgets: {Group: GroupWidget} of the window, as they are now."""
        win = self.parentWidget()
        self.setGeometry(win.rect())
        self.rects = {g: QRect(w.mapTo(win, QPoint(0, 0)), w.size()) for g, w in widgets.items() if w.isVisible()}
        self.bound = QRect()
        for r in self.rects.values():
            self.bound = self.bound.united(r)
        self.target = self.hover = None

    def cross(self, r):
        n = self.SIZE + self.GAP
        c = r.center()
        return {zone: QRect(c.x() - self.SIZE // 2 + dx, c.y() - self.SIZE // 2 + dy, self.SIZE, self.SIZE)
                for zone, dx, dy in (("center", 0, 0), ("left", -n, 0), ("right", n, 0), ("top", 0, -n), ("bottom", 0, n))}

    def edges(self):
        b, s, m = self.bound, self.SIZE, 6
        if b.isEmpty() or self.center_only:
            return {}
        return {"top": QRect(b.center().x() - s // 2, b.top() + m, s, s), "bottom": QRect(b.center().x() - s // 2, b.bottom() - s - m, s, s),
                "left": QRect(b.left() + m, b.center().y() - s // 2, s, s), "right": QRect(b.right() - s - m, b.center().y() - s // 2, s, s)}

    def group_at(self, p):
        return next((g for g, r in self.rects.items() if r.contains(p)), None)

    def update_pointer(self, p):
        old = (self.target, self.hover)
        self.target = self.group_at(p)
        self.hover = None
        if QGuiApplication.keyboardModifiers() & Qt.ShiftModifier:          # (Shift held: no target, the panels float where they are let go)
            self.target = None
            if old != (self.target, self.hover):
                self.update()
            return
        if self.center_only:
            self.hover = ("center", self.target) if self.target is not None else None
            if old != (self.target, self.hover):
                self.update()
            return
        for side, r in self.edges().items():
            if r.contains(p):
                self.hover = ("edge-" + side, ROOT)
        if self.target is not None and self.hover is None:
            for zone, r in self.cross(self.rects[self.target]).items():
                if r.contains(p):
                    self.hover = (zone, self.target)
            if self.hover is None:
                self.hover = self.band_at(p) or ("center", self.target)         # (the middle of a group: its tabs)
        if old != (self.target, self.hover):
            self.update()

    def band_at(self, p):
        b = self.bound
        near = {"left": p.x() - b.left(), "right": b.right() - p.x(), "top": p.y() - b.top(), "bottom": b.bottom() - p.y()}
        side = min(near, key=near.get)
        if near[side] < self.BAND:
            return ("edge-" + side, ROOT)
        r = self.rects[self.target]
        bw, bh = max(30, r.width() // 5), max(30, r.height() // 5)
        near = {"left": (p.x() - r.left()) / bw, "right": (r.right() - p.x()) / bw, "top": (p.y() - r.top()) / bh, "bottom": (r.bottom() - p.y()) / bh}
        side = min(near, key=near.get)
        return (side, self.target) if near[side] < 1 else None

    def lit(self):
        if self.hover is None:
            return None
        zone, g = self.hover
        if g is ROOT:
            b, side = self.bound, zone[5:]
            return {"left": QRect(b.left(), b.top(), b.width() // 4, b.height()), "right": QRect(b.right() - b.width() // 4, b.top(), b.width() // 4 + 1, b.height()),
                    "top": QRect(b.left(), b.top(), b.width(), b.height() // 4), "bottom": QRect(b.left(), b.bottom() - b.height() // 4, b.width(), b.height() // 4 + 1)}[side]
        r = self.rects[g]
        return {"center": r, "left": QRect(r.left(), r.top(), r.width() // 2, r.height()), "right": QRect(r.center().x(), r.top(), r.width() // 2 + 1, r.height()),
                "top": QRect(r.left(), r.top(), r.width(), r.height() // 2), "bottom": QRect(r.left(), r.center().y(), r.width(), r.height() // 2 + 1)}[zone]

    SIDE_NAMES = {"top": "up", "bottom": "down", "left": "left", "right": "right"}

    def picture(self, zone):
        """The button's drawing: icon/drop-cross/ (full: into the tabs; edge-<side>: beside a group; win-edge-<side>: at the window's edge)."""
        if zone not in self._pictures:
            if zone == "center":
                name = "full"
            elif zone.startswith("edge-"):
                name = "win-edge-" + self.SIDE_NAMES[zone[5:]]
            else:
                name = "edge-" + self.SIDE_NAMES[zone]
            self._pictures[zone] = icons.picture("drop-cross-" + name, self.SIZE, self.SIZE)
        return self._pictures[zone]

    _pictures = {}

    def paintEvent(self, _e):
        p = QPainter(self)
        lit = self.lit()
        if lit is not None:
            p.setPen(QPen(QColor("#e6e6e6"), 1, Qt.DashLine))               # (the look of a selection box: a dashed white edge, a faint white fill)
            p.setBrush(QColor(255, 255, 255, 35))
            p.drawRect(lit.adjusted(0, 0, -1, -1))
        buttons = [("edge-" + s, r) for s, r in self.edges().items()]
        if self.target is not None:
            buttons += [(z, r) for z, r in self.cross(self.rects[self.target]).items() if z == "center" or not self.center_only]
        for zone, r in buttons:
            on = self.hover is not None and self.hover[0] == zone and (zone.startswith("edge-") or self.hover[1] is self.target)
            p.setPen(QPen(QColor(255, 255, 255, 255 if on else 0x88), 1))        # (the button is drawn here, not by its icon: #606060a0, #808080b0 when pointed at, under a white edge)
            p.setBrush(QColor(0x80, 0x80, 0x80, 0xB0) if on else QColor(0x60, 0x60, 0x60, 0xA0))
            p.drawRect(r.adjusted(0, 0, -1, -1))
            p.drawPixmap(r.topLeft(), self.picture(zone))


class Junctions(QObject):
    """Where lines between panels meet (a T, a cross) one drag moves all of them: a press on a line near another line takes both."""
    TOL = SASH + 2

    def __init__(self, panels):
        super().__init__(panels)
        self.panels = panels
        self.drag = None                      # [(splitter, index, start pos), ...], the press' global point

    def watch(self, sp):
        for i in range(1, sp.count()):
            h = sp.handle(i)
            if not h.property("junctions"):
                h.setProperty("junctions", True)
                h.setMouseTracking(True)
                h.installEventFilter(self)

    def near(self, h, g):
        """The other lines within reach of the global point g, (handle, splitter, index)."""
        out = []
        for sp in self.panels.splitw.values():
            if not shiboken6.isValid(sp) or not sp.isVisible():
                continue
            for i in range(1, sp.count()):
                o = sp.handle(i)
                if o is h or not o.isVisible():
                    continue
                r = QRect(o.mapToGlobal(QPoint(0, 0)), o.size()).adjusted(-self.TOL, -self.TOL, self.TOL, self.TOL)
                if r.contains(g):
                    out.append((o, sp, i))
        return out

    def eventFilter(self, h, e):
        t = e.type()
        if t not in (QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease) or not shiboken6.isValid(h):
            return False
        sp = h.splitter()
        horiz = sp.orientation() == Qt.Horizontal
        g = e.globalPosition().toPoint()
        if t == QEvent.MouseMove and self.drag is None:
            junction = any(o.splitter().orientation() != sp.orientation() for o, _s, _i in self.near(h, g))
            h.setCursor(Qt.SizeAllCursor if junction else (Qt.SplitHCursor if horiz else Qt.SplitVCursor))
            return False
        if t == QEvent.MouseButtonPress and e.button() == Qt.LeftButton:
            others = self.near(h, g)
            if not any(o.splitter().orientation() != sp.orientation() for o, _s, _i in others):
                return False
            self.drag = (g, [(s, i, (s.handle(i).x() if s.orientation() == Qt.Horizontal else s.handle(i).y()))
                             for s, i in [(sp, next(i for i in range(1, sp.count()) if sp.handle(i) is h))] + [(s, i) for _o, s, i in others]])
            return True
        if self.drag is None:
            return False
        if t == QEvent.MouseMove:
            d = g - self.drag[0]
            for s, i, p0 in self.drag[1]:
                if shiboken6.isValid(s):
                    s.moveSplitter(p0 + (d.x() if s.orientation() == Qt.Horizontal else d.y()), i)
            return True
        if t == QEvent.MouseButtonRelease:
            self.drag = None
            return True
        return False


class Panels(QObject):
    """The panels of a QMainWindow (see the module notes)."""
    activeChanged = Signal(str)               # the side panel used last
    changed = Signal()                        # a panel shown, hidden, moved, floated
    maximizedChanged = Signal(str, bool)      # a panel temporarily shown full screen
    lockedChanged = Signal(bool)              # 鎖定版面 on or off

    def __init__(self, win, widgets, spec=MAIN, host=None):
        """win: the widget the panels lie in (the main window; the 聲音 page), host: the layout the panels' container goes in
        (the main window's central widget when None)."""
        super().__init__(win)
        self.win, self.spec = win, spec
        self.restoring = False
        self._maximized = None                # (key, the layout to come back to, the panels closed then, in place: see toggle_fullscreen)
        self._max_hidden = []                 # (the widgets an in-place full-screen panel hid)
        self.active = spec.active
        self.locked = False                   # 鎖定版面 (see the module notes): the user's, not the layout's
        self._lock_store = None               # (settings(), the key) the lock is kept under: remember_lock
        self.layout = Layout()
        self.hints = {}                       # panel -> a panel it was beside when it was closed
        self.windows = {}                     # dockmodel.Float -> FloatWindow
        self.groupw = {}                      # dockmodel.Group -> GroupWidget
        self.splitw = {}                      # dockmodel.Split -> QSplitter
        self.junctions = Junctions(self)
        self.drag = None                      # (keys, overlay, ghost, source) while panels are dragged
        self.dnd = None                       # {"keys", "overlays", "to"} while panels are dragged out of a floating window
        self.drag_timer = QTimer(self, interval=150)
        self.drag_timer.timeout.connect(self._drag_alive)
        self.holder = QWidget(win)            # (where the panels wait while the widgets are made again)
        self.holder.hide()
        self.container = QWidget()
        QVBoxLayout(self.container).setContentsMargins(0, 0, 0, 0)
        if host is None:
            win.setCentralWidget(self.container)
        else:
            host.addWidget(self.container)
        self.root_widget = None
        self.docks = {}
        for key in spec.order:
            d = Dock(key, widgets[key], self.holder, spec)
            d.panels = self
            d.visibilityChanged.connect(lambda on, k=key: self._visibility(k, on))
            self.docks[key] = d
        # (the pointer coming into a panel: not on Android, where a finger is no pointer)
        appevents.watch(self, (QEvent.MouseButtonPress,) if sys.platform == "android" else (QEvent.MouseButtonPress, QEvent.Enter), self.eventFilter)
        appevents.watch(self, (QEvent.KeyPress,), self._esc, first=True)          # (Esc while panels are dragged: they stay where they were)

    def __getitem__(self, key):
        return self.docks[key]

    # -- which side panel is in use ---------------------------------------------------------------
    def _visibility(self, key, on):
        if self.restoring:
            return
        self.changed.emit()
        if on and key in self.spec.used and self.tabbed(key):
            self.set_active(key)
        elif key in self.spec.used:
            self.activeChanged.emit(self.active)        # (it may have gone away)

    def current_changed(self, key):
        """A tab was switched to (by the user)."""
        if not self.restoring:
            self.changed.emit()

    def set_active(self, key):
        if key != self.active:
            self.active = key
        self.activeChanged.emit(key)

    def is_active(self, key):
        return self.active == key and self.docks[key].isVisible()

    def eventFilter(self, obj, e):
        # a click in a panel, or the pointer coming into it (as Blender: the area under the pointer is the one in use)
        if e.type() in (QEvent.MouseButtonPress, QEvent.Enter) and isinstance(obj, QWidget):
            if e.type() == QEvent.Enter and (QApplication.mouseButtons() != Qt.NoButton or QApplication.activePopupWidget() is not None
                                             or QApplication.activeModalWidget() is not None or escapekey.typing() is not None):
                return False                       # (a drag, a menu, a dialog or typing going on)
            w = obj
            while w is not None and not isinstance(w, Dock):
                w = w.parentWidget()
            if w is not None and w.key in self.spec.used and w.key != self.active and w in self.docks.values():
                self.set_active(w.key)
        return False

    def tabbed(self, key):
        g = self.layout.group_of(key)
        return g is not None and len(g.panels) > 1

    # -- building the widgets from the tree -----------------------------------------------------------
    def sync_sizes(self):
        """The proportions the user dragged the splitters to, into the tree."""
        if self._in_place():
            return                               # (the splitters squeezed round a full-screen panel are not the user's)
        def walk(w):
            if isinstance(w, QSplitter) and getattr(w, "node", None) is not None:
                sizes = w.sizes()
                if len(sizes) == len(w.node.sizes) and sum(sizes) > 0:
                    w.node.sizes = [s / sum(sizes) for s in sizes]
                    w.node.normalize_sizes()
                for i in range(w.count()):
                    walk(w.widget(i))
        if self.root_widget is not None and shiboken6.isValid(self.root_widget):
            walk(self.root_widget)

    def rebuild(self):
        """The widgets brought to what the tree says. What did not change stays as it is (a panel's widget is moved only when its group
        changes: moving the preview or the node editor costs)."""
        self.sync_sizes()
        was = self.restoring
        self.restoring = True
        self.win.setUpdatesEnabled(False)
        try:
            live = {id(g) for g in self.layout.all_groups()}
            self._orphans = [gw for g, gw in self.groupw.items() if id(g) not in live and gw.window_ is None]
            root = self._reconcile(self.layout.root) if self.layout.root is not None else None
            if root is not self.root_widget:
                lay = self.container.layout()
                if root is not None:
                    lay.addWidget(root)
                    root.show()
                old, self.root_widget = self.root_widget, root
                if old is not None and old is not root:
                    lay.removeWidget(old)
            for f in self.layout.floats:
                w = self.windows.get(f)
                new = w is None
                if new:
                    w = self.windows[f] = FloatWindow(self, self.win)
                    w.float = f
                gw = self._reconcile(f.group, w)
                if w.gw is not gw:
                    w.set_group(gw)
                if new:
                    g = f.geom or self._default_geom()
                    w.resize(max(g[2], FloatWindow.MIN.width()), max(g[3], FloatWindow.MIN.height()))
                    if not wayland():
                        w.move(g[0], g[1])
                w.show()
            # the panels into their groups, now that the groups are where they are to be (a widget put into a parent is styled again with
            # all its children, so a panel is moved once, into its place, not with its group on the way)
            for gw in self.groupw.values():
                gw.sync()
                gw.fit_bar()
            # the panels not in a group wait out of the way (before the widgets that held them go)
            for k, d in self.docks.items():
                g = self.layout.group_of(k)
                gw = self.groupw.get(g) if g is not None else None
                if gw is None and d.parentWidget() is not self.holder:
                    d.setParent(self.holder)
            self._orphans = []
            live = set(self.layout.all_groups())
            for g in [g for g in self.groupw if g not in live]:
                gw = self.groupw.pop(g)
                gw.hide()
                gw.setParent(None)
                gw.deleteLater()
            splits = set()

            def walk(n):
                if isinstance(n, Split):
                    splits.add(n)
                    for c in n.children:
                        walk(c)
            if self.layout.root is not None:
                walk(self.layout.root)
            for n in [n for n in self.splitw if n not in splits]:
                sp = self.splitw.pop(n)
                sp.hide()
                sp.setParent(None)
                sp.deleteLater()
            for f in [f for f in self.windows if f not in self.layout.floats]:
                w = self.windows.pop(f)
                w.hide()
                w.setParent(None)
                w.deleteLater()
            if self._in_place():
                if self.layout.group_of(self._maximized[0]) is None:
                    self._maximized = None       # (the full-screen panel was closed meanwhile)
                    self._show_again()
                else:
                    self._show_only()
            elif self._max_hidden:               # (restore() / arrange() over a full-screen panel)
                self._show_again()
        finally:
            self.win.setUpdatesEnabled(True)
            self.restoring = was
        self.changed.emit()

    def _default_geom(self):
        c = self.win.mapToGlobal(self.win.rect().center())
        return [c.x() - 240, c.y() - 180, 480, 360]

    def _reconcile(self, node, window=None):
        """The widget for a node, the one it had if it still can be."""
        if isinstance(node, Group):
            gw = self.groupw.get(node)
            if gw is None and window is None:
                gw = self._adopt(node)
            if gw is None:
                gw = self.groupw[node] = GroupWidget(self, node, window)
            else:
                gw.window_ = window
            return gw
        sp = self.splitw.get(node)
        if sp is None:
            sp = self.splitw[node] = QSplitter(Qt.Horizontal if node.orient == H else Qt.Vertical)
            sp.node = node
            sp.setHandleWidth(SASH)
            sp.setChildrenCollapsible(False)
            sp.splitterMoved.connect(lambda *_a: self._later())
        kids = [self._reconcile(c) for c in node.children]
        for i, k in enumerate(kids):
            if i >= sp.count() or sp.widget(i) is not k:
                sp.insertWidget(i, k)
        sp.setSizes([max(1, round(x * 100000)) for x in node.sizes])
        self.junctions.watch(sp)
        return sp

    def _adopt(self, node):
        """A group of a tree just put in place takes over the widget of a gone one that had the same front panel, or the same panels
        (another layout, the 製圖 page): its panels need not move, and no new widget is made."""
        orphans = getattr(self, "_orphans", [])
        gw = next((w for w in orphans if w.group.current == node.current and node.current is not None), None) \
            or next((w for w in orphans if set(w.group.panels) == set(node.panels)), None)
        if gw is None:
            return None
        orphans.remove(gw)
        self.groupw.pop(gw.group, None)
        gw.group = node
        self.groupw[node] = gw
        return gw

    def _later(self):
        if not self.restoring:
            self.changed.emit()

    # -- showing -------------------------------------------------------------------------------------
    def show(self, key, raise_=True):
        """Open the panel (closed or not) and bring it to the front."""
        d = self.docks[key]
        d.user_closed = False
        g = self.layout.group_of(key)
        if g is None:
            self._reopen(key)
            self.rebuild()
        else:
            gw = self.groupw.get(g)
            if gw is not None:
                gw.select(key)
                if gw.window_ is not None and raise_:
                    gw.window_.show()
                    gw.window_.raise_()
        if key in self.spec.used:
            self.set_active(key)
        self.changed.emit()

    def _reopen(self, key):
        """A closed panel back: in the tabs of the one it was beside, else of its kind, else at the window's edge."""
        if key in self.spec.beside and self.hints.get(key) is None:          # (a panel with a place of its own to open in)
            other, zone = self.spec.beside[key]
            g = self.layout.group_of(other)
            if g is not None:
                self.layout.put([key], g, zone)
                return
        near = [self.hints.get(key)] + self.spec.family(key)
        target = next((g for k in near if k and (g := self.layout.group_of(k)) is not None), None)
        if target is not None:
            target.panels.append(key)
            target.current = key
        elif self.layout.root is None:
            self.layout.root = Group([key])
        else:
            self.layout.put([key], ROOT, "right")

    def close(self, key):
        d = self.docks[key]
        g = self.layout.group_of(key)
        if g is not None:
            self.hints[key] = next((k for k in g.panels if k != key), None)
        d.user_closed = True
        self.layout.remove([key])
        self.rebuild()
        self.activeChanged.emit(self.active)

    def closed(self):
        return [k for k, d in self.docks.items() if d.user_closed]

    def set_usable(self, key, on):
        """Whether the selection has use for the panel: if not, it shows its note. Its tab stays."""
        self.docks[key].stack.setCurrentIndex(0 if on else 1)

    # -- floating and back ----------------------------------------------------------------------------
    def float_group(self, group):
        self.layout.float_out(group.front_first(), None)
        self.rebuild()

    def float_dock(self, dock):
        """One panel floating, alone."""
        self.layout.float_out([dock.key], None)
        self.rebuild()

    def dock_back(self, group):
        self.layout.dock_back(group, self.spec.family(group.front_first()[0]))
        self.rebuild()
        self.activeChanged.emit(self.active)

    # -- dragging panels inside the window ---------------------------------------------------------------
    def begin_drag(self, keys, src, e):
        """The panels `keys` (the front one first) are dragged by the mouse from widget src: a ghost follows the pointer over the window with
        the drop targets up. False when it cannot start."""
        if self.drag is not None or self._maximized is not None or self.locked or not keys or self.root_widget is None:
            return False
        ov = DropOverlay(self.win)
        ov.setup({g: w for g, w in self.groupw.items() if w.window_ is None})
        ghost = QLabel(" · ".join(self.docks[k].windowTitle() for k in keys[:3]) + (" …" if len(keys) > 3 else ""))
        ghost.setWindowFlags(Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowTransparentForInput)       # (a window of its own: it may leave the main window)
        ghost.setAttribute(Qt.WA_TransparentForMouseEvents)
        ghost.setAttribute(Qt.WA_ShowWithoutActivating)
        ghost.setStyleSheet("border: 1px solid #888; background: #333; color: #eee; padding: 3px 10px;")
        ghost.adjustSize()
        ov.show()
        ov.raise_()
        ghost.show()
        self.drag = (list(keys), ov, ghost, src)
        self.drag_event(src, e)
        self.drag_timer.start()
        return True

    def drag_event(self, src, e):
        if self.drag is None:
            return
        keys, ov, ghost, _src = self.drag
        p = src.mapTo(self.win, e.position().toPoint())
        ov.update_pointer(p)
        gp = e.globalPosition().toPoint()
        ghost.move(gp - QPoint(ghost.width() // 2, 10))
        if e.type() == QEvent.MouseButtonRelease:
            hover = ov.hover
            self.end_drag()
            if hover is not None:
                zone, target = hover
                self.drop(keys, target, zone.replace("edge-", ""))
            else:
                g = e.globalPosition().toPoint()
                self.layout.float_out(keys, [g.x() - 240, g.y() - 10, 480, 360])        # (outside the window: they float there)
                self.rebuild()

    def drop(self, keys, target, zone):
        self.layout.put(keys, target, zone)
        for k in keys:
            self.docks[k].user_closed = False
        self.rebuild()
        if keys[0] in self.spec.used:
            self.set_active(keys[0])

    def _esc(self, _obj, e):
        """Esc takes back a drag of panels (the one by the mouse here; the one of Qt's drag and drop cancels itself, and is told so)."""
        if e.key() != Qt.Key_Escape or e.modifiers():
            return False
        if self.drag is not None:
            self.end_drag()                   # (the release that follows finds no drag and does nothing)
            return True
        if self.dnd is not None:
            self.dnd["cancelled"] = True
        return False

    def end_drag(self, *_a):
        if self.drag is None:
            return
        _keys, ov, ghost, _src = self.drag
        self.drag = None
        self.drag_timer.stop()
        for w in (ov, ghost):
            w.hide()
            w.deleteLater()

    # -- dragging panels out of a floating window (Qt's drag and drop) -------------------------------------------
    def tag(self, keys):
        t = QLabel(" · ".join(self.docks[k].windowTitle() for k in keys[:3]) + (" …" if len(keys) > 3 else ""))
        t.setStyleSheet("border: 1px solid #888; background: #333; color: #eee; padding: 3px 10px;")
        t.adjustSize()
        return t

    def drag_out(self, keys, src):
        """The panels `keys` dragged from src in a floating window: the drop targets go up in the main window and in the other floating
        windows, and Qt's drag runs (it returns when the button is let go). Dropped on a target they go there; a tab dropped on none
        floats in a window of its own (a whole group stays where it is)."""
        if self.drag is not None or self.dnd is not None or self._maximized is not None or self.locked or not keys:
            return
        self.targets_up(keys, src.window())
        drag = QDrag(src)
        mime = QMimeData()
        mime.setData(MIME, ",".join(keys).encode())
        drag.setMimeData(mime)
        drag.setPixmap(self.tag(keys).grab())
        # Esc: where Qt runs the drag itself its own filter eats the key, so ours goes up after it started (a filter put on later is asked
        # first); where the system runs it (Windows) the key state is asked now and then
        watch = QTimer(self, interval=20)
        if sys.platform == "win32":
            import ctypes
            watch.timeout.connect(lambda: self.dnd is not None and ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000
                                  and self.dnd.__setitem__("cancelled", True))
            watch.start()
        QTimer.singleShot(0, appevents.first_in_line)
        drag.exec(Qt.MoveAction)
        watch.stop()
        QTimer.singleShot(0, self.targets_down)           # (after the event that started it: the source may go away)

    def targets_up(self, keys, source=None):
        ovs = []
        if self.root_widget is not None:
            ov = DropOverlay(self.win)
            ov.setup({g: w for g, w in self.groupw.items() if w.window_ is None})
            ov.take_drops(self, False)
            ovs.append(ov)
        for fw in self.windows.values():
            if fw is not source and fw.gw is not None:
                ov = DropOverlay(fw)
                ov.setup({fw.gw.group: fw.gw})
                ov.take_drops(self, True)
                ovs.append(ov)
        for ov in ovs:
            ov.show()
            ov.raise_()
        self.dnd = {"keys": list(keys), "overlays": ovs, "to": None}

    def targets_down(self):
        if self.dnd is None:
            return
        d, self.dnd = self.dnd, None
        for ov in d["overlays"]:
            if shiboken6.isValid(ov):
                ov.hide()
                ov.deleteLater()
        keys = [k for k in d["keys"] if self.layout.group_of(k) is not None]
        if not keys or d.get("cancelled"):
            return
        if d["to"] is not None:
            zone, target = d["to"]
            if target is ROOT or any(target is g for g in self.layout.all_groups()):
                self.drop(keys, target, zone.replace("edge-", ""))
            return
        g = self.layout.group_of(keys[0])
        if set(keys) != set(g.panels):
            c = QCursor.pos()
            self.layout.float_out(keys, [c.x() - 240, c.y() - 10, 480, 360])
            self.rebuild()

    def _drag_alive(self):
        if self.drag is not None and QApplication.mouseButtons() == Qt.NoButton:
            self.end_drag()                   # (the release went elsewhere)
        elif self.drag is not None:
            self.drag[1].update_pointer(self.win.mapFromGlobal(QCursor.pos()))        # (Shift pressed or let go without moving)

    # -- 鎖定版面 -----------------------------------------------------------------------------------------------
    def set_locked(self, on, keep=True):
        """Lock the arrangement against the user's drags, floats, closes and tab moves (or let it go again); keep: into the settings
        remember_lock named. A drag going on when it locks is taken back."""
        on = bool(on)
        if on:
            self.end_drag()
            if self.dnd is not None:
                self.dnd["cancelled"] = True
        was, self.locked = self.locked, on
        for gw in self.groupw.values():
            gw.show_lock()
        if keep and self._lock_store is not None:
            settings, key = self._lock_store
            s = settings()
            if dockmodel.as_flag(s.value(key, False)) != on:
                s.setValue(key, on)
        if was != on:
            self.lockedChanged.emit(on)

    def toggle_locked(self):
        self.set_locked(not self.locked)

    def remember_lock(self, settings, window):
        """Keep the lock in the settings (settings: a callable giving a QSettings, or anything with value / setValue) under this set of
        panels' name (window: "main", "audio", ...: each window has its own), and take it as it was kept."""
        key = dockmodel.lock_key(window)
        self._lock_store = (settings, key)
        self.set_locked(dockmodel.as_flag(settings().value(key, False)), keep=False)

    # -- panel menu, maximize -----------------------------------------------------------------------------
    def show_menu(self, dock, pos):
        """The panel's menu (right-click on its title bar or tab): float, maximize, close."""
        if dock is None:
            return
        m = Menu(self.win)
        full = self._maximized is not None
        g = self.layout.group_of(dock.key)
        floating = g is not None and self.layout.float_of(g) is not None
        a = m.addAction(tr("放回主視窗") if floating else tr("浮動面板"), lambda: self.dock_back(g) if floating else self.float_dock(dock))
        a.setEnabled(not full and not self.locked and g is not None)
        a = m.addAction(tr("還原面板大小") if full else tr("最大化面板"), lambda: self.toggle_maximized(dock))
        shortcuts.hint(a, "window.panel_maximize").setEnabled(full or dock.key not in self.spec.bars)
        m.addSeparator()
        m.addAction(tr("關閉面板"), lambda: self.close(dock.key)).setEnabled(not full and not self.locked)
        mates = [k for k in (g.panels if g is not None else []) if k != dock.key]
        if mates:
            m.addAction(tr("關閉其他分頁"), lambda: [self.close(k) for k in mates]).setEnabled(not full and not self.locked)
        m.exec(pos)

    def dock_under(self, pos=None):
        """The panel at the pointer (or the one holding the keyboard focus), or None."""
        w = QApplication.widgetAt(pos or QCursor.pos())
        if w is None:
            w = QApplication.focusWidget()
        while w is not None and not isinstance(w, Dock):
            w = w.parentWidget()
        return w if w in self.docks.values() else None

    def toggle_maximized(self, dock=None):
        """Premiere's ` : the panel under the pointer fills the window, again: back as it was."""
        if self._maximized is not None:
            self.restore_fullscreen()
            return
        dock = dock or self.dock_under()
        if dock is not None and dock.key not in self.spec.bars:        # (a tool bar is no panel to fill the window)
            self.toggle_fullscreen(dock.key)

    def toggle_fullscreen(self, key):
        """Temporarily let one panel fill the whole window (the others hidden), keeping the layout to come back to.
        A panel in the main window's tree is not moved: the branches beside it are only hidden (moving a panel's widget restyles it
        and its children, and a GL view - the preview, the node editor - makes its context again), so going back is only showing them."""
        if self._maximized is not None:
            if self._maximized[0] == key:
                self.restore_fullscreen()
                return
            self.restore_fullscreen()
        self.sync_sizes()
        g = self.layout.group_of(key)
        if g is not None and self.layout.float_of(g) is None and g in self.groupw:
            self._maximized = (key, self.layout, self.closed(), True)
            self._show_only()
            self.changed.emit()                  # (as rebuild() says it)
        else:                                    # (a floating or closed panel: into a layout of its own, as before)
            self._maximized = (key, self.layout, self.closed(), False)
            self.layout = Layout(Group([key]))
            self.docks[key].user_closed = False
            self.rebuild()
        self.maximizedChanged.emit(key, True)

    def maximized_key(self):
        """The panel filling the window (toggle_fullscreen), or None."""
        return self._maximized[0] if self._maximized is not None else None

    def _in_place(self):
        """Whether the panel filling the window does so in place (toggle_fullscreen): its layout is the one in use."""
        return self._maximized is not None and self._maximized[3]

    def _show_only(self):
        """Hide all but the path from the root to the maximized panel's group (and in that group, all but that panel)."""
        key = self._maximized[0]
        g = self.layout.group_of(key)
        chain, n = set(), g
        while n is not None:
            chain.add(id(n))
            n = self.layout.parent_of(n)
        self.win.setUpdatesEnabled(False)
        try:
            for sp in self.splitw.values():
                for i in range(sp.count()):
                    w = sp.widget(i)
                    node = getattr(w, "node", None) or getattr(w, "group", None)
                    if id(node) not in chain and not w.isHidden():
                        w.hide()
                        self._max_hidden.append(w)
            for w in self.windows.values():
                if not w.isHidden():
                    w.hide()
                    self._max_hidden.append(w)
            for gw in self.groupw.values():
                gw.update_title()
            gw = self.groupw[g]
            gw.bar.hide()
            gw.stack.setCurrentWidget(self.docks[key])           # (not select(): the group's own front tab is what is saved)
            gw.title.label.setText(self.docks[key].full_title())
        finally:
            self.win.setUpdatesEnabled(True)

    def _show_again(self):
        """What _show_only hid, back (the splitters at the sizes the tree keeps)."""
        hidden, self._max_hidden = self._max_hidden, []
        for w in hidden:
            if shiboken6.isValid(w):
                w.show()
        if hidden:
            for sp in self.splitw.values():
                QCoreApplication.sendPostedEvents(sp, QEvent.LayoutRequest)    # (a splitter takes sizes for a child shown again only once it has laid it out)
                sp.setSizes([max(1, round(x * 100000)) for x in sp.node.sizes])

    def restore_fullscreen(self):
        """Return from a temporary full-screen panel to the exact previous arrangement."""
        if self._maximized is None:
            return
        key, lay, closed, in_place = self._maximized
        self._maximized = None
        if in_place:
            self.win.setUpdatesEnabled(False)
            try:
                self._show_again()
                for gw in self.groupw.values():
                    gw.sync()                    # (the tab bars, each group's own front panel and title)
            finally:
                self.win.setUpdatesEnabled(True)
            self.changed.emit()
        else:
            self.layout = lay
            for k, d in self.docks.items():
                d.user_closed = k in closed
            self.rebuild()
        self.maximizedChanged.emit(key, False)

    # -- layouts ---------------------------------------------------------------------------------------------
    def state(self):
        """The layout as bytes (the tree as JSON); a maximized panel is saved as it was before."""
        if self._maximized is not None:
            return dockmodel.dumps(self._maximized[1])
        self.sync_sizes()
        return dockmodel.dumps(self.layout)

    def arrange(self, ident):
        """Put the panels as the built-in layout ident (layouts.BUILTIN) has them."""
        root, closed = self.spec.arrange(ident)
        self._maximized = None
        self.layout = Layout(root)
        for k, d in self.docks.items():
            d.user_closed = k in closed
        self.hints = {}
        self.rebuild()
        self.active = self.spec.active
        self.activeChanged.emit(self.active)

    def restore(self, state, closed):
        """A saved layout (state(), closed()); False when the state could not be used (the panels stay as they were)."""
        raw = bytes(state)
        if raw[:1] in (b"\x00", b"\xff"):
            return True                           # (one of Qt's own, from before the panels were a tree: the panels stay as arranged)
        try:
            lay = dockmodel.loads(raw, set(self.docks))
        except ValueError:
            return False
        self._maximized = None
        self.layout = lay
        for k in closed:
            if k in self.docks:
                lay.remove([k])
        for k, d in self.docks.items():
            d.user_closed = k in closed
            if not d.user_closed and lay.group_of(k) is None:       # a panel the layout was saved without: in its kind's tabs
                if k in self.spec.optional:
                    d.user_closed = True                             # (one it never had: it stays closed until opened)
                else:
                    self._reopen(k)
        self.rebuild()
        self.active = self.spec.active
        self.activeChanged.emit(self.active)
        return True
