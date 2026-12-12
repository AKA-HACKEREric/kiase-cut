"""The context tool bar: a card at the top middle of the canvas, there only while something is selected, holding what fits
the selection - 布林運算 (two or more shapes, or a boolean group), 扁平化 (shapes, texts, boolean groups: paths), 建立元件,
編輯路徑 (one shape)."""
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QToolButton

from kiasecut import project, shortcuts
from kiasecut.i18n import tr
from kiasecut.ui import pentool

from . import document
from .cards import Card, drawn_icon
from .props import is_boolean



class ContextBar(Card):
    def __init__(self, win, parent=None):
        super().__init__("context", parent)
        self.win = win
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(4)
        self.editing = QLabel()                                  # a component being edited: its name, and 完成 to go back
        lay.addWidget(self.editing)
        self.done = QPushButton(tr("完成"))
        self.done.clicked.connect(lambda: win.session.leave_component())
        lay.addWidget(self.done)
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
        self.component.clicked.connect(win.create_component)
        lay.addWidget(self.component)
        self.open_component = QPushButton(tr("編輯元件"))
        self.open_component.clicked.connect(win.edit_instance_component)
        lay.addWidget(self.open_component)
        self.path = QPushButton(tr("編輯路徑"))
        self.path.clicked.connect(win.edit_path)
        lay.addWidget(self.path)

    def sync(self, clips):
        """Show what fits clips (the selection); hidden with nothing (unless a component is being edited)."""
        s = self.win.session
        kid = s.editing() if not self.win.at_home and self.win.doc is not None else None
        self.editing.setVisible(bool(kid))
        self.done.setVisible(bool(kid))
        if kid:
            self.editing.setText("❖ " + document.label_of(s.root, kid))
        self.setVisible(bool(clips) or bool(kid))
        for w in (self.boolean, self.flatten, self.component, self.open_component, self.path):
            w.setVisible(False)
        if not clips:
            self.adjustSize()
            return
        operands = sum(1 for c in clips if project.boolean_operand(c))
        bools = [c for c in clips if is_boolean(c)]
        self.boolean.setVisible(operands >= 2 or bool(bools))
        self.flatten.setVisible(bool(bools) or any(c.get("type") == "text" or (c.get("asset") or {}).get("family") not in
                                                   (None, "path", *project.BOOLEAN_NOT) for c in clips))
        self.path.setVisible(len(clips) == 1 and bool((clips[0].get("asset") or {}).get("family")))
        self.component.setVisible(True)
        self.open_component.setVisible(len(clips) == 1 and clips[0].get("type") == "compound")
        self.adjustSize()

    def sizeHint(self):
        s = super().sizeHint()
        return QSize(max(120, s.width()), 40)
