"""A combo box with many items (the fonts: hundreds) opens a search box over a list with a scroll bar of its own, in place of Qt's list of
every item, which has to size them all each time and scrolls by arrows only. Any combo box (not editable: those have a search of their own, the
completer) with more than BIG items, or with the property kcBigAlways (a mask's pictures: shown as the mouse rests on them); polish() in
look.py calls watch().
A combo box can show its rows while the keys step through them or the mouse rests on them: kcPreview(row) on it is called for each (shown, not chosen yet), and
kcPreviewCancel() when the list (or the groups side by side: GroupMenu) closes without a choice (Esc, a click outside) after one was shown."""
import shiboken6
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QAbstractItemView, QComboBox, QFrame, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from ..i18n import tr
from .groupmenu import GroupMenu
from .dropdown import Dropdown
from .searchbox import ALSO_ROLE

BIG = 24                                           # items: more than this opens the list below
ROWS = 14                                          # the list shows this many at a time
HOVER_MS = 60                                      # the mouse rests this long on a row: it is shown (kcPreview)


class Popup(Dropdown):
    """anchor: the field it opens from, in global coordinates (the combo box's own rectangle when None); bounds: where it has to stay
    inside, global too (the screen when None) - it opens on the side with more room and gets only as tall as that."""

    def __init__(self, combo, anchor=None, bounds=None):
        super().__init__(combo)
        self.combo = combo
        self.picked = False
        self.previewed = False                     # (a row was shown with kcPreview: put back unless one is chosen)
        self.shown = None                          # (the combo box's row shown last)
        self.mouse_at = QCursor.pos()              # (where the mouse was when it last picked a row: opened under a resting one, none yet)
        self.setObjectName("bigcombo")
        self.setFrameShape(QFrame.StyledPanel)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("搜尋…"))
        self.search.setClearButtonEnabled(True)
        lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setFocusPolicy(Qt.NoFocus)       # (the keys stay in the search box)
        self.list.setMouseTracking(True)
        self.list.setUniformItemSizes(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay.addWidget(self.list)
        model = combo.model()
        self.rows = []                             # the combo box's row of each list item
        names = []
        for i in range(combo.count()):
            names.append(combo.itemText(i))
        self.names = names
        self.also = [str(combo.itemData(i, ALSO_ROLE) or "") for i in range(combo.count())]    # (found by these too)
        self.fill("")
        self.hover = QTimer(self)                  # (the mouse over a row shows it too, once it rests a moment: not every row it sweeps over)
        self.hover.setSingleShot(True)
        self.hover.setInterval(HOVER_MS)
        self.hover.timeout.connect(self.preview)
        self.list.entered.connect(self.entered)    # (rows, not items: one held while pick()'s dialog is up outlives the list - searchbox.py)
        self.list.clicked.connect(lambda index: self.pick(index.row()))
        self.search.textChanged.connect(self.fill)
        self.search.returnPressed.connect(lambda: self.pick(self.list.currentRow()))
        self.search.installEventFilter(self)
        if anchor is None:
            anchor = QRect(combo.mapToGlobal(QPoint(0, 0)), combo.size())
        if bounds is None:
            bounds = self.bounds()                 # (the window: it opens in it)
        self.setFixedWidth(max(anchor.width(), 260))
        row = max(self.list.sizeHintForRow(0), 20)
        extra = 8 + self.search.sizeHint().height() + 8                      # (what is not the list: the search box, the margins)
        wanted = min(self.list.count(), ROWS) * row + extra
        room_below = bounds.bottom() - anchor.bottom()
        room_above = anchor.top() - bounds.top()
        below = room_below >= min(wanted, room_above)
        height = max(min(wanted, room_below if below else room_above), extra + row)
        self.setFixedHeight(height)
        x = min(anchor.left(), max(bounds.left(), bounds.right() - self.width()))
        current = combo.currentIndex()
        if current in self.rows:
            self.list.setCurrentRow(self.rows.index(current))
        self.open(QPoint(x, anchor.bottom() + 1 if below else anchor.top() - height))
        self.search.setFocus()

    def fill(self, text):
        text = text.strip().lower()
        self.rows = [i for i, n in enumerate(self.names) if not text or text in n.lower() or text in self.also[i].lower()]
        self.list.setUpdatesEnabled(False)
        self.list.clear()
        self.list.addItems([self.names[i] for i in self.rows])
        model = self.combo.model()
        for r, i in enumerate(self.rows):          # (a disabled row of the combo box stays disabled)
            if not self.combo.model().flags(model.index(i, 0)) & Qt.ItemIsEnabled:
                self.list.item(r).setFlags(Qt.NoItemFlags)
        self.list.setUpdatesEnabled(True)
        if self.rows:
            self.list.setCurrentRow(0)

    def on(self, row):
        """Whether the list has that row, and it can be chosen."""
        return 0 <= row < len(self.rows) and bool(self.list.model().flags(self.list.model().index(row, 0)) & Qt.ItemIsEnabled)

    def pick(self, row):
        if not self.on(row):
            return
        i = self.rows[row]
        self.picked = True
        self.close()
        combo, text = self.combo, self.names[i]
        combo.setCurrentIndex(i)
        combo.activated.emit(i)
        if shiboken6.isValid(combo):               # (what was chosen may have made the panel it is in again)
            combo.textActivated.emit(text)

    KEYS = (Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape)

    def entered(self, index):
        at = QCursor.pos()
        if at == self.mouse_at:                    # (the rows moved under a mouse that did not: the keys scrolled the list - they lead)
            return
        self.mouse_at = at
        self.list.setCurrentIndex(index)
        if getattr(self.combo, "kcPreview", None) is not None:
            self.hover.start()

    def preview(self):
        self.hover.stop()
        show, row = getattr(self.combo, "kcPreview", None), self.list.currentRow()
        if self.closing or show is None or not self.on(row):
            return
        i = self.rows[row]
        if i != self.shown:
            self.previewed, self.shown = True, i
            show(i)

    def close(self):
        self.hover.stop()
        if not self.closing and self.previewed and not self.picked:
            cancel = getattr(self.combo, "kcPreviewCancel", None)
            if cancel is not None:
                cancel()
        return super().close()

    def eventFilter(self, _o, ev):
        if ev.type() == QEvent.ShortcutOverride and ev.key() in self.KEYS and not ev.modifiers() & ~Qt.KeypadModifier:
            ev.accept()                            # (the search box takes them as key presses: no window shortcut - 剪輯點 ↑ ↓, 返回上一層 Esc - fires)
            return True
        if ev.type() == QEvent.KeyPress and ev.key() in (Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown):
            step = {Qt.Key_Up: -1, Qt.Key_Down: 1, Qt.Key_PageUp: -(ROWS - 1), Qt.Key_PageDown: ROWS - 1}[ev.key()]
            self.list.setCurrentRow(max(0, min(self.list.count() - 1, self.list.currentRow() + step)))
            self.list.scrollToItem(self.list.currentItem())
            self.preview()
            return True
        return super().eventFilter(_o, ev)                  # (a click outside, Esc: Dropdown's)


class Opener(QObject):
    """Watches the combo boxes: a press (or the keys that open the list) on a big one opens a Popup instead of Qt's list."""

    def eventFilter(self, o, ev):
        t = ev.type()
        if t not in (QEvent.MouseButtonPress, QEvent.KeyPress):     # (the combo is not touched for any other event: one being deleted is sent
            return False                                           #  some, and asking it for its items then is a crash - seen in a file dialog's loop)
        groups = o.property("kcGroups") if isinstance(o, QComboBox) else None
        if not isinstance(o, QComboBox) or o.isEditable() or not (groups or o.count() > BIG or o.property("kcBigAlways")) or not o.isEnabled():
            return False
        if t == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton or (
                t == QEvent.KeyPress and (ev.key() in (Qt.Key_Space, Qt.Key_F4) or ev.key() == Qt.Key_Down and ev.modifiers() & Qt.AltModifier)):
            if groups:                                  # (menugroups: the choices in groups side by side)
                show = getattr(o, "kcPreview", None)
                o.popup = GroupMenu(o, groups, o.currentText(), lambda name, o=o: (o.setCurrentIndex(o.findText(name)), o.activated.emit(o.currentIndex())),
                                    show and (lambda name, o=o, show=show: o.findText(name) >= 0 and show(o.findText(name))),
                                    getattr(o, "kcPreviewCancel", None))
                o.popup.show_at(o.mapToGlobal(QPoint(0, o.height())))
            else:
                o.popup = Popup(o)
            return True
        return False


_opener = None


def watch(widget):
    global _opener
    if isinstance(widget, QComboBox) and not widget.property("kcBig"):
        widget.setProperty("kcBig", True)
        if _opener is None:
            _opener = Opener()
        widget.installEventFilter(_opener)
