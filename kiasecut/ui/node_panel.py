"""Node editor: the parameter side panel (split from node_editor.py)."""
import json
import os
from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QTextBlockFormat, QTextCursor
from PySide6.QtWidgets import QComboBox, QFrame, QPlainTextEdit, QTextEdit, QLineEdit, QHBoxLayout, QLabel, QCheckBox, QColorDialog, QDoubleSpinBox, QMenu, QPushButton, QScrollArea, QVBoxLayout, QWidget

from .. import nodegraph as ng
from ..i18n import N_, tr

class _RenameKeys(QObject):
    """Esc on a name box puts the name back; leaving the box keeps what was typed."""
    def __init__(self, edit, end):
        super().__init__(edit)
        self.end = end

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.KeyPress and ev.key() == Qt.Key_Escape:
            self.end(False)
            return True
        if ev.type() == QEvent.FocusOut:
            self.end(True)
        return False


class WordsEdit(QPlainTextEdit):
    """The box words are typed in inside a node: Enter keeps them, Shift+Enter starts a new line, Esc puts them back."""
    confirmed = Signal()
    cancelled = Signal()
    lost = Signal()

    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.NoFrame)
        self.document().setDocumentMargin(3)
        self.setStyleSheet("QPlainTextEdit { padding: 0; }")
        self.setTabChangesFocus(True)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers() & Qt.ShiftModifier:
            self.confirmed.emit()
        elif e.key() == Qt.Key_Escape:
            self.cancelled.emit()
        else:
            super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.lost.emit()


class FieldWords(QTextEdit):
    """WordsEdit for a node's field, laid out as the node draws the words (`row`: one line every row px, each in the middle of
    row - 6 px from the box's top, 6 px in from the left, not wrapped). Plain text only (a QPlainTextEdit cannot space its lines).
    It is 6 px taller than the field (extra_h: its last line is a whole row); the room under the box is see-through."""
    confirmed = Signal()
    cancelled = Signal()
    lost = Signal()
    extra_h = 6

    def __init__(self, row):
        super().__init__()
        self.row = row
        self.setAcceptRichText(False)
        self.setFrameShape(QFrame.NoFrame)
        self.setLineWrapMode(QTextEdit.NoWrap)
        self.setTabChangesFocus(True)
        self.document().setDocumentMargin(0)

    def setFont(self, font):
        super().setFont(font)
        self.document().setDefaultFont(font)
        lead = QFontMetrics(font).height()
        self.setViewportMargins(6, max(0, round((self.row - 6 - lead) / 2)), 6, 0)

    def setPlainText(self, text):
        super().setPlainText(text)
        self._space()

    def _space(self):
        c = QTextCursor(self.document())
        c.select(QTextCursor.Document)
        f = QTextBlockFormat()
        fm = QFontMetrics(self.font())                   # (a line is the font's height and its leading - not 0 in every font)
        f.setLineHeight(max(0, self.row - max(fm.height(), fm.lineSpacing())), 4)   # (QTextBlockFormat.LineDistanceHeight: the gap under a line)
        c.mergeBlockFormat(f)

    def insertFromMimeData(self, source):               # (pasted words come as plain text, spaced as the rest)
        self.insertPlainText(source.text())
        self._space()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers() & Qt.ShiftModifier:
            self.confirmed.emit()
        elif e.key() == Qt.Key_Escape:
            self.cancelled.emit()
        else:
            super().keyPressEvent(e)
            if e.key() in (Qt.Key_Return, Qt.Key_Enter):
                self._space()

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.lost.emit()


class ParamPanel(QWidget):
    """The 參數 panel (N), as Blender's group interface: the effect's own parameters in a list - name, type (a number: 浮點 /
    整數), range and default - to edit, move up / down and delete. Dragging a link out of a 參數輸入 socket still adds one."""
    edited = Signal(str, dict)                              # parameter name, what changed (label / type / lo / hi / default)
    moved = Signal(str, int)                                # parameter name, -1 up / 1 down
    removed = Signal(str)                                   # parameter name
    added = Signal(str)                                     # type of a parameter to make by hand (新增參數)
    TYPES = (("float", N_("浮點")), ("int", N_("整數")))
    KINDS = {"bool": N_("開關"), "color": N_("顏色"), "menu": N_("選單"), "curve": N_("曲線"), "gradient": N_("漸層"), "vec2": N_("二維向量"),
             "vec3": N_("三維向量"), "string": N_("字串"), "font": N_("字體"), "sound": N_("聲音來源"),
}
    group = False                                           # (listing a group's inputs and outputs, not the effect's parameters)
    fonts = ()                                              # the installed fonts, [{"name", "path"}] (the node editor's)
    sounds = ()                                             # what a 聲音來源 can hear (the node editor's)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(180)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.title = title = QLabel(tr("效果參數（N 開關）"))
        title.setStyleSheet("font-weight: bold; padding: 2px 4px;")
        lay.addWidget(title)
        add = QPushButton(tr("＋ 新增參數"))
        add.setToolTip(tr("自己新增一個參數並選它的種類；再從「參數輸入」節點拉線到同種類的插槽"))
        menu = QMenu(add)
        for t, (text, *_rest) in ng.MANUAL_TYPES.items():
            menu.addAction(tr(text), lambda t=t: self.added.emit(t))
        add.setMenu(menu)
        lay.addWidget(add)
        self.add_btn = add
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        lay.addWidget(self.scroll, 1)
        self.sig = None
        self.fill([])

    def fill_group(self, xs):
        """Show the interface of a group: its inputs and outputs ({name "input:<n>" / "output:<n>", label, type "input" / "output" or a
        number input's float / int with lo, hi, default}) - renamed, moved, taken away; a number's range and default set."""
        self.group = True
        self.title.setText(tr("群組介面（N 開關）"))
        self.add_btn.hide()
        self._fill(xs)

    def fill(self, xs):
        """Show parameters xs (graph["exposed"]); nothing is rebuilt while they are the same."""
        self.group = False
        self.title.setText(tr("效果參數（N 開關）"))
        self.add_btn.show()
        self._fill(xs)

    def _fill(self, xs):
        sig = json.dumps([self.group, xs, len(self.fonts), self.sounds if any(x["type"] == "sound" for x in xs) else None], sort_keys=True)
        if sig == self.sig:
            return
        self.sig = sig
        body = QWidget()
        col = QVBoxLayout(body)
        col.setContentsMargins(4, 4, 4, 4)
        for i, x in enumerate(xs):
            if self.group:                                  # (inputs and outputs each move among their own)
                same = [y for y in xs if y["name"].split(":", 1)[0] == x["name"].split(":", 1)[0]]
                if x is same[0] and x["name"].startswith("output:") and i:
                    col.addWidget(QLabel(tr("輸出")))
                elif i == 0 and x["name"].startswith("input:"):
                    col.addWidget(QLabel(tr("輸入")))
                col.addWidget(self.row(x, same.index(x), len(same)))
            else:
                col.addWidget(self.row(x, i, len(xs)))
        col.addStretch()
        old = self.scroll.takeWidget()                      # (not deleted at once: a number's Enter or a field losing the focus rebuilds the
        if old is not None:                                 #  panel from inside that widget's own event, and Qt used it after that: a crash)
            old.hide()
            old.deleteLater()
        self.scroll.setWidget(body)

    def row(self, x, i, n):
        name = x["name"]
        box = QFrame()
        box.setFrameShape(QFrame.StyledPanel)
        v = QVBoxLayout(box)
        v.setContentsMargins(4, 4, 4, 4)
        top = QHBoxLayout()
        label = QLineEdit(x["label"])
        label.setToolTip(tr("插槽的名字（顯示在群組節點上）") if self.group else tr("參數的名字（顯示在效果面板和節點上）"))
        label.editingFinished.connect(lambda: label.text().strip() != x["label"] and self.edited.emit(name, {"label": label.text()}))
        top.addWidget(label, 1)
        for text, tip, delta in (("▲", N_("上移"), -1), ("▼", N_("下移"), 1)):
            b = QPushButton(text)
            b.setFixedWidth(26)
            b.setToolTip(tr(tip))
            b.setEnabled(0 <= i + delta < n)
            b.clicked.connect(lambda _c=False, d=delta: self.moved.emit(name, d))
            top.addWidget(b)
        gone = QPushButton("✕")
        gone.setFixedWidth(26)
        gone.setToolTip(tr("刪除這個插槽（經過它的連線會斷，裡面的節點留著）") if self.group else tr("刪除這個參數（接上它的連線也會斷）"))
        gone.clicked.connect(lambda: self.removed.emit(name))
        top.addWidget(gone)
        v.addLayout(top)
        if x["type"] in ng.MANUAL_TYPES and not self.group:        # (the type is the user's to define)
            kind = QComboBox()
            for t, (text, *_rest) in ng.MANUAL_TYPES.items():
                kind.addItem(tr(text), t)
            kind.setCurrentIndex(list(ng.MANUAL_TYPES).index(x["type"]))
            kind.activated.connect(lambda _i: self.edited.emit(name, {"type": kind.currentData()}))
            v.addWidget(kind)
        if x["type"] in ("float", "int"):
            row = QHBoxLayout()                                 # (a label above each number: they share the width)
            for key, text in (("lo", N_("最小")), ("hi", N_("最大")), ("default", N_("預設"))):
                col = QVBoxLayout()
                col.setSpacing(0)
                col.addWidget(QLabel(tr(text)))
                col.addWidget(self.number(x, key, name))
                row.addLayout(col, 1)
            v.addLayout(row)
        elif x["type"] == "color":
            b = QPushButton(tr("預設顏色"))
            col = x["default"]
            b.setStyleSheet("background: rgb(%d,%d,%d);" % tuple(round(max(0.0, min(1.0, c)) * 255) for c in col[:3]))
            b.clicked.connect(lambda: self.pick_color(name, x["default"]))
            v.addWidget(b)
        elif x["type"] in ("vec2", "vec3"):
            row = QHBoxLayout()
            for i in range(2 if x["type"] == "vec2" else 3):
                sp = QDoubleSpinBox()
                sp.setRange(-1e9, 1e9)
                sp.setDecimals(3)
                sp.setButtonSymbols(QDoubleSpinBox.NoButtons)
                sp.setMinimumWidth(30)
                sp.setValue(float(x["default"][i]))
                sp.editingFinished.connect(lambda i=i, sp=sp: sp.value() != float(x["default"][i]) and
                                           self.edited.emit(name, {"default": [sp.value() if j == i else c for j, c in enumerate(x["default"])]}))
                row.addWidget(sp, 1)
            v.addLayout(row)
        elif x["type"] == "bool":
            on = QCheckBox(tr("預設：開"))
            on.setChecked(bool(x["default"]))
            on.toggled.connect(lambda c: self.edited.emit(name, {"default": bool(c)}))
            v.addWidget(on)
        elif x["type"] == "string":                             # (Enter keeps them, Shift+Enter a new line, as in a node)
            v.addWidget(QLabel(tr("預設文字")))
            words = WordsEdit()
            words.setPlainText(str(x["default"]))
            words.setFixedHeight(58)

            sent = [x["default"]]

            def keep(words=words, sent=sent):                   # (Enter and then leaving: asked once)
                if words.toPlainText() != sent[0]:
                    sent[0] = words.toPlainText()
                    self.edited.emit(name, {"default": sent[0]})
            words.confirmed.connect(keep)
            words.lost.connect(keep)
            words.cancelled.connect(lambda words=words: words.setPlainText(str(x["default"])))
            v.addWidget(words)
        elif x["type"] == "sound":
            from .effects_panel import show_sound
            v.addWidget(QLabel(tr("預設來源")))
            sound = QComboBox()
            sound.setMinimumWidth(30)
            sound.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            show_sound(sound, self.sounds, str(x["default"]))
            sound.activated.connect(lambda i, sound=sound: self.edited.emit(name, {"default": sound.itemData(i)}))
            v.addWidget(sound)
        elif x["type"] == "font":
            v.addWidget(QLabel(tr("預設字體")))
            font = QComboBox()
            for f in self.fonts:
                font.addItem(f["name"], f["path"])
            at = font.findData(x["default"])
            if at < 0:                                      # (a file not in the list)
                font.insertItem(0, os.path.splitext(os.path.basename(x["default"] or ""))[0] or tr("（預設字體）"), x["default"])
                at = 0
            font.setCurrentIndex(at)
            font.setMinimumWidth(30)
            font.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            font.activated.connect(lambda i, font=font: self.edited.emit(name, {"default": font.itemData(i)}))
            v.addWidget(font)
        elif not self.group:                                    # (a group's: the 輸入 / 輸出 heading says it)
            v.addWidget(QLabel(tr("種類：") + tr(self.KINDS.get(x["type"], x["type"]))))
        return box

    def pick_color(self, name, current):
        c = QColorDialog.getColor(QColor.fromRgbF(*[max(0.0, min(1.0, v)) for v in current[:4]]), self, tr("預設顏色"),
                                  QColorDialog.ShowAlphaChannel)
        if c.isValid():
            self.edited.emit(name, {"default": [c.redF(), c.greenF(), c.blueF(), c.alphaF()]})

    def number(self, x, key, name):
        sp = QDoubleSpinBox()
        sp.setRange(-1e9, 1e9)
        sp.setDecimals(0 if x["type"] == "int" else 3)
        sp.setButtonSymbols(QDoubleSpinBox.NoButtons)
        sp.setValue(float(x[key]))
        sp.setMinimumWidth(30)
        sp.editingFinished.connect(lambda: sp.value() != float(x[key]) and self.edited.emit(name, {key: sp.value()}))
        return sp
