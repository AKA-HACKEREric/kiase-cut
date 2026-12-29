"""A menu of choices in groups side by side (menugroups.of): a header over each column, the choices under it. In the window (winmenu.Dropdown): a click picks,
Esc or a click elsewhere closes it. preview(name): the choice the mouse rests on is shown (not chosen yet); cancel(): it closed with no choice
after one was shown."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QAbstractItemView, QFrame, QHBoxLayout, QLabel, QListWidget, QVBoxLayout, QWidget

from .dropdown import Dropdown


class GroupMenu(Dropdown):
    def __init__(self, parent, groups, current, pick, preview=None, cancel=None):
        from .bigcombo import HOVER_MS
        super().__init__(parent)
        self.setObjectName("groupmenu")
        self.setFrameShape(QFrame.StyledPanel)
        self.pick = pick
        self.preview, self.cancel = preview, cancel
        self.chosen, self.shown, self.resting = False, None, None
        self.mouse_at = QCursor.pos()
        self.hover = QTimer(self)                  # (shown once the mouse rests a moment: not every choice it sweeps over)
        self.hover.setSingleShot(True)
        self.hover.setInterval(HOVER_MS)
        self.hover.timeout.connect(self._show)
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 4, 4, 4)
        row.setSpacing(8)
        self.lists = []
        for title, names in groups:
            col = QVBoxLayout()
            col.setSpacing(2)
            head = QLabel(title)
            head.setStyleSheet("font-weight: 600; padding: 2px 4px; border-bottom: 1px solid #4d4d4d;")
            col.addWidget(head)
            lst = QListWidget()
            lst.setFrameShape(QFrame.NoFrame)
            lst.setFocusPolicy(Qt.NoFocus)
            lst.setMouseTracking(True)
            lst.setUniformItemSizes(True)
            lst.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            lst.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            lst.setSelectionMode(QAbstractItemView.NoSelection)
            lst.addItems(names)
            for i, n in enumerate(names):
                if n == current:
                    lst.item(i).setSelected(True)
                    lst.setSelectionMode(QAbstractItemView.SingleSelection)
                    lst.setCurrentRow(i)
            lst.setFixedWidth(max(lst.sizeHintForColumn(0), head.sizeHint().width()) + 24)
            lst.setFixedHeight(len(names) * lst.sizeHintForRow(0) + 4)
            lst.clicked.connect(lambda index: self.choose(index.data()))      # (no item is held while the choice is acted on: searchbox.py)
            if preview is not None:
                lst.entered.connect(self._entered)
            col.addWidget(lst)
            col.addStretch(1)
            holder = QWidget()
            holder.setLayout(col)
            col.setContentsMargins(0, 0, 0, 0)
            row.addWidget(holder)
            self.lists.append(lst)

    def choose(self, name):
        self.chosen = True
        self.close()
        self.pick(name)

    def _entered(self, index):
        at = QCursor.pos()
        if at == self.mouse_at:                    # (opened under a mouse that has not moved yet)
            return
        self.mouse_at = at
        self.resting = index.data()
        self.hover.start()

    def _show(self):
        if not self.closing and self.resting is not None and self.resting != self.shown:
            self.shown = self.resting
            self.preview(self.shown)

    def close(self):
        self.hover.stop()
        if not self.closing and self.shown is not None and not self.chosen and self.cancel is not None:
            self.cancel()
        return super().close()

    def show_at(self, pos):
        """Open with its top left corner at the global point `pos` (kept inside the window)."""
        self.open(pos)
