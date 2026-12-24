"""文字節點 in the main window: the row under a text's 內容 in the inspector - the button that opens the text's graph in the node editor
(lit while its nodes are on) and the switch beside it. The graph itself is textnodes.py's, its edits edit.py's."""
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QPushButton, QWidget

from .. import edit, textnodes
from ..i18n import N_, tr


class TextNodes(QObject):
    def __init__(self, win, inspector):
        super().__init__(win)
        self.win, self.inspector = win, inspector
        self.cid = None                        # the text the row is of (None: none, or several)
        inspector.text_nodes = self

    @property
    def button(self):                          # (the inspector keeps the forms it made: these are of the one it shows)
        return self.inspector.widgets["nodes_button"]

    @property
    def switch(self):
        return self.inspector.widgets["nodes_switch"]

    def build(self, form):
        """The row, into the inspector's form."""
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        button, switch = QPushButton(tr("文字節點…")), QCheckBox(tr("啟用"))
        button.setCheckable(True)
        button.clicked.connect(self.open)
        switch.clicked.connect(self.set_on)
        self.inspector.widgets.update(nodes_button=button, nodes_switch=switch)
        lay.addWidget(button)
        lay.addWidget(switch)
        lay.addStretch(1)
        form.addRow("", row)

    def show(self, clips):
        """Show the state of the selected clips: one text's; with several, neither can be pressed."""
        one = clips[0] if len(clips) == 1 else None
        self.cid = one["id"] if one else None
        on = one is not None and textnodes.is_on(one.get("text"))
        for w in (self.button, self.switch):
            w.setEnabled(one is not None)
            w.setChecked(on)

    def _nodes(self):
        try:
            return textnodes.of(edit.find(self.win.container(), self.cid)[1].get("text")) if self.cid else None
        except edit.EditError:                 # (gone since)
            return None

    def set_on(self, on):
        if self.cid:
            self.win.apply(N_("開啟文字節點") if on else N_("關閉文字節點"), edit.set_text_nodes, self.cid, bool(on))

    def open(self):
        """The button: the text's graph in the node editor, its nodes on."""
        if self.cid is None:
            return
        if not (self._nodes() or {}).get("on"):
            self.set_on(True)
        self.button.setChecked(True)           # (a press never turns them off)
        e = self._nodes()
        if e is not None:
            self.win.open_node_editor(e["id"])
