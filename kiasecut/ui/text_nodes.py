"""文字節點 in the main window: the row under a text's 內容 in the inspector - the button that opens the text's graph in the node editor
(lit while its nodes are on), the switch beside it, and while they are on a line with what the text says at the playhead: the 內容
above it holds the words before the nodes. The graph itself is textnodes.py's, its edits edit.py's."""
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QColor, QFontInfo, QPainter
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QPushButton, QToolTip, QWidget

from .. import edit, project, propexpr, rack, textnodes, textvars, theme
from ..i18n import N_, tr


class ResultLine(QWidget):
    """One line of small words, cut short where they do not fit (all of them in its tooltip). It is as big whatever it says: it changes
    with every frame played, and nothing round it is laid out again."""

    def __init__(self):
        super().__init__()
        f = self.font()
        f.setPointSizeF(max(6.0, QFontInfo(f).pointSizeF() * 0.9))
        self.setFont(f)
        self.setFixedHeight(self.fontMetrics().height() + 2)
        self.words, self.bad = "", False

    def say(self, words, bad):
        if (words, bad) != (self.words, self.bad):
            self.words, self.bad = words, bad
            self.update()

    def _cut(self):
        return self.fontMetrics().elidedText(self.words.replace("\n", " ⏎ "), Qt.ElideRight, self.width())

    def event(self, e):
        if e.type() == QEvent.ToolTip:
            QToolTip.showText(e.globalPos(), self.words if self._cut() != self.words else "", self)
            return True
        return super().event(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setPen(QColor(theme.hex("warning" if self.bad else "text_muted")))
        p.drawText(self.rect(), Qt.AlignLeft | Qt.AlignVCenter, self._cut())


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

    @property
    def line(self):
        return self.inspector.widgets["nodes_result"]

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
        self.inspector.widgets["nodes_result"] = line = ResultLine()
        form.addRow("", line)

    def show(self, clips):
        """Show the state of the selected clips: one text's; with several, neither can be pressed."""
        one = clips[0] if len(clips) == 1 else None
        self.cid = one["id"] if one else None
        on = one is not None and textnodes.is_on(one.get("text"))
        for w in (self.button, self.switch):
            w.setEnabled(one is not None)
            w.setChecked(on)
        self.line.setVisible(on)
        self.refresh()

    def refresh(self):
        """The line as the text is at the playhead in the preview (every frame played)."""
        if self.cid is None or "nodes_result" not in self.inspector.widgets or not self.line.isVisibleTo(self.inspector):
            return
        win = self.win
        try:
            t = win.clip_time(self.cid)
            c = win.sync.holds.clip(edit.find(win.container(), self.cid)[1], t)      # (with a value being dragged)
        except edit.EditError:                 # (gone since: the next selection says so)
            return
        if not textnodes.is_on(c.get("text")):
            return
        if c.get("links") or c.get("expr"):    # (as it is drawn: words or a variable that follow a global parameter)
            c = propexpr.at(c, t, rack.values(win.view(), win.playhead_us()))
        t, fps = project.stepped(c, t), win.proj["fps"]
        said, why = textnodes.result(c["text"], textvars.expand(c["text"], t, fps), t, fps, c.get("duration_us"), viewing=True)
        self.line.say(why or said, bool(why))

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
