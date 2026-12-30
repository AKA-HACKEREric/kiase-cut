"""A search box at the top of a menu with many entries: what is typed narrows them to a list with a scroll bar of its own, in place of
the categories (hundreds of menu actions made a menu taller than the screen and slow to lay out at every key).

    box = SearchBox(menu, pick)             # first: it adds the box (and the hidden list) to the menu
    box.add("色彩 ▸ 調整", "曝光", payload)   # every entry the search looks through (path, name, payload; a dict's ref, or the payload itself when it is a ref, is searched too)
    box.groups.append(action)               # what is hidden while a search is typed (the categories, the separators)
pick(payload) hears a choice (click, Enter on the highlighted one); Up / Down in the box move along the matches."""
import json
import re
import weakref

import shiboken6
from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QAbstractItemView, QApplication, QFrame, QLineEdit, QListWidget, QListWidgetItem, QWidgetAction

from . import winmenu
from .. import i18n
from ..i18n import N_, tr

ROWS = 12                                          # the list shows this many matches at a time


# how much lower an English name's match is in the Chinese interface: after what the Chinese finds ("mul": 數學 ▸ 相乘 before Multiple outlines)
ENGLISH_LATER = 1.5

# an item's data with what it is also found by: its own (Chinese) word, when what is shown is a translation
ALSO_ROLE = Qt.UserRole + 7


def key_of(payload):
    """What of a payload is searched besides its name: a node's filter ref (or shape), a ref given as it is, and the words nodemenu.ALIASES
    gives it (a node that is no filter: only the words nodemenu.node_aliases gives it)."""
    from .. import nodemenu        # (here, not at the top: the node menu brings the node system and numpy in)
    ref = str(payload.get("ref", payload.get("shape", ""))) if isinstance(payload, dict) else str(payload)
    if isinstance(payload, dict) and not ref:
        return (" " + nodemenu.node_aliases(payload)).lower()
    return (ref + " " + nodemenu.aliases_of(ref)).lower()


def squash(text):
    """text without its spaces and marks: "brightness/contrast" is "Brightness / Contrast", "colorramp" "Color Ramp"."""
    return re.sub(r"[\W_]+", "", text)


def score(text, path, name, payload, words):
    """How well an entry fits what is typed, lower is better (None: not at all). An entry with its own words (a choice of a menu: 數學 ▸
    向下取整) goes by those: a word that is it, or starts with it, comes first. A node: what is typed being its whole name, its file
    name or a word it is also called by first; then its name's start (spaces and marks aside too), its file name's, a part of its name,
    the words it is also called by, its menu; last, every word typed somewhere in all of these."""
    if words is not None:
        w = words.lower()
        parts = w.split()
        if text in parts:
            return 1.0
        if any(x.startswith(text) for x in parts):
            return 1.2
        if text in w:
            return 2.0
        return 5.0 if every_word(text, w + " " + name.lower()) else None
    n = name.lower()
    ref = key_of(payload)
    own = ref.split(" ", 1)[0]                                    # (the filter's file name, before its added words)
    extra = ref[len(own):]
    if n == text:
        return -1.0
    if own.rsplit("/", 1)[-1] == text:                            # (Blender's RGB is the constant, before RGB Curves)
        return -0.6
    if text in extra.split():                                     # (a word it is called by, whole: Blender's Image is the 圖片 node)
        return -0.3
    if n.startswith(text):
        return 0.0
    tight, tight_n = squash(text), squash(n)
    if tight and tight_n.startswith(tight):
        return 0.1
    if own.rsplit("/", 1)[-1].startswith(text):
        return 0.5
    if text in n:
        return 1.5
    if tight and tight in tight_n:
        return 1.6
    if text in own:
        return 2.5
    if any(x.startswith(text) for x in extra.split()):
        return 3.0
    if text in extra:
        return 3.5
    if text in path.lower():
        return 4.0
    return 5.0 if every_word(text, f"{n} {ref} {path.lower()}") else None


def every_word(text, where):
    """Whether what is typed is several words, each the start of a word of where ("mix color": 混合, in 色彩; "item 5" not Item 15)."""
    parts = [p for p in re.split(r"[\W_]+", text) if p]
    words = [w for w in re.split(r"[\W_]+", where) if w]
    return len(parts) > 1 and all(any(w.startswith(p) for w in words) for p in parts)


class Steer(QObject):
    """Up and Down in the search box move along the matches."""

    def __init__(self, box):
        super().__init__(box.search)
        self.box = box

    def eventFilter(self, _o, ev):
        box = vars(self).get("box")
        if box is None or "search" not in vars(box):        # (being let go of: Python's collector has emptied one of them, Qt still sends what happens)
            return False
        if ev.type() == QEvent.FocusOut:
            QTimer.singleShot(0, self.box.take_focus)       # (the menu moved the focus off the box, to its list or itself: back at once)
        if _o is self.box.menu:                             # a key the menu got because the focus was elsewhere: the box takes it (while it is
            # open: the Enter that chose what opened a dialog came by here from the box, the menu's again by then, and chose it once more, for ever)
            if ev.type() == QEvent.KeyPress and self.box.search.isVisible() and ev.key() not in (Qt.Key_Escape, Qt.Key_Tab, Qt.Key_Backtab, Qt.Key_Left, Qt.Key_Right) \
                    and not ev.modifiers() & (Qt.ControlModifier | Qt.AltModifier) and not self.box.search.hasFocus():
                self.box.take_focus()
                QApplication.sendEvent(self.box.search, ev)
                return True
            return False
        if ev.type() == QEvent.KeyPress and ev.key() in (Qt.Key_Up, Qt.Key_Down) and self.box.shown.isVisible():
            res = self.box.results
            row = res.currentRow() + (1 if ev.key() == Qt.Key_Down else -1)
            res.setCurrentRow(max(0, min(res.count() - 1, row)))
            return True
        return False


class SearchBox:
    def __init__(self, menu, pick, placeholder=N_("搜尋…")):
        self._menu, self.pick = weakref.ref(menu), pick        # (not the menu itself: its own search box would hold it for good - closedwindows.py)
        self.entries, self.groups = [], []
        # the payload of each row of the list (None: 沒有符合的項目). Not its items: the list makes and deletes them in C++ and PySide is not
        # told, so a kept one stood for an address that something else was made at later - deleting that ended the program
        self.found = []
        self.also = {}                          # {entry: (path, name) it is found by as well}
        self.english = {}                       # {entry: (path, name) in English}: the Chinese interface finds the English names too
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr(placeholder))
        self.search.setClearButtonEnabled(True)
        self.box = QWidgetAction(menu)
        self.box.setDefaultWidget(self.search)
        menu.addAction(self.box)
        res = self.results = QListWidget()
        res.setFrameShape(QFrame.NoFrame)
        res.setFocusPolicy(Qt.NoFocus)             # (the keys stay in the search box)
        res.setMouseTracking(True)
        res.setUniformItemSizes(True)
        res.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        res.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        res.setFixedWidth(max(320, self.search.sizeHint().width()))
        res.entered.connect(res.setCurrentIndex)
        res.clicked.connect(self.clicked)          # (not itemClicked: its item would be held for as long as pick() runs)
        self.shown = res                          # (what Steer asks whether the list is up)
        self.shown_action = QWidgetAction(menu)
        self.shown_action.setDefaultWidget(res)
        self.shown_action.setVisible(False)
        menu.addAction(self.shown_action)
        self.search.textChanged.connect(self.refresh)
        self.search.returnPressed.connect(self.first)
        steer = Steer(self)
        self.search.installEventFilter(steer)
        menu.installEventFilter(steer)
        self._steer = steer

    @property
    def menu(self):
        return self._menu()

    def add(self, path, name, payload, words=None, also=None):
        """words: what this entry alone is found by (its name's words in other languages); None: its name, its path and its payload's.
        also: (path, name) it is found by as well - as written in Chinese, when the menu shows a translation."""
        if also and tuple(also) != (path, name):
            self.also[len(self.entries)] = tuple(also)
        if also and i18n.language() == i18n.SOURCE:          # (the Chinese interface: found by the English name too, as one would type Blender's)
            said = (i18n.english(also[0]), i18n.english(also[1]))
            if said != tuple(also):
                self.english[len(self.entries)] = said
        self.entries.append((path, name, payload, words))

    def reset(self, focus=False):
        """Back to the categories (the menu is about to be shown)."""
        self.search.clear()
        if focus:
            QTimer.singleShot(0, self.search.setFocus)

    def rank(self, text):
        """[(the line shown, payload)] of the entries that fit `text` (lower case), the best first."""
        ranked, seen = [], set()
        for i, (path, name, payload, words) in enumerate(self.entries):
            at = score(text, path, name, payload, words)
            for other, later in ((self.also, 0.0), (self.english, ENGLISH_LATER)):
                if i in other:
                    there = score(text, *other[i], payload, words)
                    there = None if there is None else there + later
                    at = there if at is None else at if there is None else min(at, there)
            if at is None:
                continue
            same = json.dumps(payload, sort_keys=True, default=str)       # (a node in several menus is one match: the first)
            if same in seen:
                continue
            seen.add(same)
            ranked.append((at, i, f"{name}　（{path}）" if path else name, payload))
        return [(t, p) for _, _, t, p in sorted(ranked, key=lambda r: r[:2])]

    def refresh(self, text):
        self.found.clear()
        self.results.clear()
        text = text.strip().lower()
        for act in self.groups:
            if act.isVisible() == bool(text):
                act.setVisible(not text)
        if not text:
            self.shown_action.setVisible(False)
            self.results.hide()                    # (the widget of a hidden action stays up, over the categories, when it is not hidden itself)
            self.menu.adjustSize()
            self._keep_focus()
            return
        names = self.rank(text)
        res = self.results
        res.setUpdatesEnabled(False)
        if names:
            res.addItems([t for t, _ in names])
            self.found.extend(p for _, p in names)
            res.setCurrentRow(0)
        else:
            none = QListWidgetItem(tr("沒有符合的項目"))
            none.setFlags(Qt.NoItemFlags)
            res.addItem(none)
            self.found.append(None)
        res.setUpdatesEnabled(True)
        res.setFixedHeight(min(len(self.found), ROWS) * res.sizeHintForRow(0) + 2 * res.frameWidth() + 2)
        if not self.shown_action.isVisible():      # (hidden and shown again at every key took the focus out of the box)
            self.results.show()
            self.shown_action.setVisible(True)     # (the menu lays itself out again when an action appears, not when a widget is resized)
        self.menu.adjustSize()
        self._keep_focus()

    def _keep_focus(self):
        """The menu moves the focus when its actions change: the box keeps it, so typing goes on."""
        self.take_focus()
        QTimer.singleShot(0, self.take_focus)

    def take_focus(self):
        if "search" in vars(self) and shiboken6.isValid(self.search) and (self.menu.isVisible() or winmenu.is_open(self.menu)) and not self.search.hasFocus():
            self.menu.setActiveAction(self.box)
            self.search.setFocus(Qt.OtherFocusReason)

    def clicked(self, index):
        self.choose(index.row())

    def choose(self, row):
        payload = self.found[row] if 0 <= row < len(self.found) else None
        if payload is not None:
            self.menu.close()
            self.pick(payload)

    def first(self):
        self.choose(max(0, self.results.currentRow()))


def install(menu, pick, placeholder=None):
    """A SearchBox for a menu that is cleared and filled again as it is about to be shown (call it right after menu.clear()): a new
    one each time, so back to the categories, and it takes the keys."""
    box = menu._search_box = SearchBox(menu, pick, placeholder or tr("搜尋…"))       # (kept: the box is the menu's)
    QTimer.singleShot(0, lambda: shiboken6.isValid(box.search) and box.search.setFocus())
    return box


def finish(box):
    """Call it when the menu is filled: everything but the box is what a search hides."""
    own = (box.box, box.shown_action)
    box.groups.extend(a for a in box.menu.actions() if a not in own and a not in box.groups)
