"""Words of a text being typed, shown in the picture as they are typed: the caret, the selection and what the input method is
still composing are drawn with the words (textlayout, spec["editing"]), so the clip's effects are on them too.

Caret watches a QPlainTextEdit the words are typed in (the box on the preview, the 內容 box of the properties) and tells what
shows now; apply() writes that into a copy of the project the renderer draws - never into the project."""
from PySide6.QtCore import QEvent, QObject, QTimer, Signal
from PySide6.QtGui import QInputMethodEvent
from PySide6.QtWidgets import QApplication

from .. import curves, edit


def to_index(text, pos):
    """The character of text at Qt's cursor position pos (which counts UTF-16 units: an emoji is two)."""
    units = 0
    for i, ch in enumerate(text):
        if units >= pos:
            return i
        units += 2 if ord(ch) > 0xFFFF else 1
    return len(text)


def to_position(text, index):
    """Qt's cursor position of character index of text."""
    return sum(2 if ord(ch) > 0xFFFF else 1 for ch in text[:index])


class Caret(QObject):
    changed = Signal()

    def __init__(self, box):
        super().__init__(box)
        self.box = box
        self.compose, self.compose_at = "", 0        # the input method's unfinished words, and the caret's place in them
        self.on = True                               # (the caret blinks)
        self.blink = QTimer(self, interval=max(200, QApplication.cursorFlashTime() // 2 or 530))
        self.blink.timeout.connect(self._blink)
        self.soon = QTimer(self, singleShot=True, interval=0)         # (one report for the several signals of a key)
        self.soon.timeout.connect(self.changed)
        box.textChanged.connect(self.moved)
        box.cursorPositionChanged.connect(self.moved)
        box.selectionChanged.connect(self.moved)
        box.installEventFilter(self)
        if box.hasFocus():
            self.blink.start()

    def eventFilter(self, obj, e):
        t = e.type()
        if t == QEvent.InputMethod:
            self.compose = e.preeditString()
            self.compose_at = next((a.start for a in e.attributes() if a.type == QInputMethodEvent.Cursor), len(self.compose))
            self.moved()
        elif t == QEvent.FocusIn:
            self.moved()
        elif t == QEvent.FocusOut:
            self.compose = ""
            self.blink.stop()
            self.soon.start()
        return False

    def moved(self):
        """Something was typed or the caret moved: it shows at once, and blinks on from there."""
        self.on = True
        if self.box.hasFocus():
            self.blink.start()
        self.soon.start()

    def _blink(self):
        self.on = not self.on
        self.changed.emit()

    def state(self):
        """(the words as they show, {caret, anchor, compose, on})."""
        text = self.box.toPlainText()
        cur = self.box.textCursor()
        caret, anchor = to_index(text, cur.position()), to_index(text, cur.anchor())
        compose = (0, 0)
        if self.compose:
            text = text[:caret] + self.compose + text[caret:]
            compose = (caret, caret + len(self.compose))
            caret = anchor = caret + to_index(self.compose, self.compose_at)
        return text, {"caret": caret, "anchor": anchor, "compose": compose, "on": self.on}


def apply(view, clip_id, source, words, editing, t=0.0):
    """Write words being typed into view (a private copy of the project): into text clip clip_id, or - source (effect id,
    node id) - into a text node of its effect. editing: Caret.state()'s (None: only the words show). False when there is no such clip, or its words have keyframes."""
    try:
        c = edit.find(view, clip_id)[1]
        if source is None:
            spec = c["text"]
        else:
            spec = edit.holder(c, "fxmix:" + source[0]).setdefault("sources", {}).setdefault(source[1], {})
    except (edit.EditError, KeyError, TypeError):
        return False
    if curves.is_animated(spec.get("content")):
        return False
    old = dict(spec)
    spec["content"] = words
    if editing is not None:
        spec["editing"] = editing
    if source is None:                          # (the words grow away from the side 對齊 holds, as the stored edit will)
        edit.keep_aligned_edge(view, clip_id, old, t)
    view["typing"] = True
    return True
