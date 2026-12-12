"""The context tool bar: a card at the top middle of the canvas, there only while something is selected, holding what fits
the selection - 布林運算 (two or more shapes, or a boolean group), 扁平化 (shapes, texts, boolean groups: paths), 建立元件,
編輯路徑 (one shape)."""
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QHBoxLayout, QMenu, QPushButton, QToolButton

from kiasecut import project, shortcuts
from kiasecut.i18n import tr
from kiasecut.ui import pentool

from .cards import Card, drawn_icon
from .props import is_boolean



class ContextBar(Card):
    def __init__(self, win, parent=None):
        super().__init__("context", parent)
        self.win = win
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(4)
        self.boolean = QToolButton()
        self.boolean.setText(tr("布林運算") + " ▾")
        self.boolean.setPopupMode(QToolButton.InstantPopup)
        self.boolean.setAutoRaise(True)
        menu = QMenu(self.boolean)
        ink = menu.palette().text().color().name()
        self.actions = {}
        for name, op in pentool.OPS:
            act = QAction(drawn_icon("bool_" + op, ink=ink), tr(name), menu)
            shortcuts.bind("design.bool." + op, act)              # (shown here: the menu bar's entries do the work)
            act.setShortcutContext(Qt.WidgetShortcut)
            act.setShortcutVisibleInContextMenu(True)
            act.triggered.connect(lambda _=False, op=op, name=name: win.boolean(op, name))
            menu.addAction(act)
            self.actions[op] = act
        menu.addSeparator()
        act = QAction(drawn_icon("flatten", ink=ink), tr("扁平化"), menu)
        shortcuts.bind("design.flatten", act)
        act.setShortcutContext(Qt.WidgetShortcut)
        act.setShortcutVisibleInContextMenu(True)
        act.triggered.connect(win.flatten)
        menu.addAction(act)
        self.actions["flatten"] = act
        self.boolean.setMenu(menu)
        lay.addWidget(self.boolean)
        self.flatten = QPushButton(drawn_icon("flatten"), tr("扁平化"))
        self.flatten.clicked.connect(win.flatten)
        lay.addWidget(self.flatten)
        self.component = QPushButton(tr("建立元件"))
        self.component.setToolTip(tr("建立元件（KiaseCut 的「轉為元件」在 MainWindow 裡，尚未接上）"))
        self.component.setEnabled(False)
        lay.addWidget(self.component)
        self.path = QPushButton(tr("編輯路徑"))
        self.path.clicked.connect(win.edit_path)
        lay.addWidget(self.path)

    def sync(self, clips):
        """Show what fits clips (the selection); hidden with nothing."""
        self.setVisible(bool(clips))
        if not clips:
            return
        operands = sum(1 for c in clips if project.boolean_operand(c))
        bools = [c for c in clips if is_boolean(c)]
        self.boolean.setVisible(operands >= 2 or bool(bools))
        self.flatten.setVisible(bool(bools) or any(c.get("type") == "text" or (c.get("asset") or {}).get("family") not in
                                                   (None, "path", *project.BOOLEAN_NOT) for c in clips))
        self.path.setVisible(len(clips) == 1 and bool((clips[0].get("asset") or {}).get("family")))
        self.adjustSize()

    def sizeHint(self):
        s = super().sizeHint()
        return QSize(max(120, s.width()), 40)
