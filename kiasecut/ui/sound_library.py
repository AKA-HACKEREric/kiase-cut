"""The 聲音 page's 效果庫: every sound effect and every preset (whole chains: the built-in ones and the user's own in the Library)
in one list with a search box; a double click puts one on what is selected (the mixer strips, or the clip)."""
import json

from PySide6.QtCore import QMimeData, Qt
from PySide6.QtWidgets import (QHBoxLayout, QLineEdit, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import i18n, soundedit, soundfx, userlib
from ..i18n import tr
from .menukeys import Menu

SFXLIB_MIME = "application/x-kiasecut-sfxlib"      # an effect or preset dragged from the 效果庫: the effect entries it makes (JSON, as add_preset takes them)
KIND = Qt.UserRole + 1          # "effect", "builtin", "mine"
DATA = Qt.UserRole + 2          # an effect kind, a built-in chain, or a preset file


def entries_of(kind, data):
    """The effect entries a library item stands for ([] when a saved preset cannot be read)."""
    if kind == "effect":
        e = soundfx.new_effect(data, "")
        e.pop("id")
        return [e]
    if kind == "builtin":
        return soundfx.preset_chain(data)
    try:
        return userlib.load_sound_preset(data)
    except (OSError, ValueError):
        return []


def entries_from(md):
    return json.loads(bytes(md.data(SFXLIB_MIME)).decode("utf-8"))


class DragTree(QTreeWidget):
    """The list, whose items can be dragged onto a chain, a mixer strip or a clip (the view's own drag, as the other browsers' lists)."""

    def mimeTypes(self):
        return [SFXLIB_MIME]

    def mimeData(self, items):
        md = QMimeData()
        entries = []
        for item in items:
            if item.data(0, KIND) is not None:
                entries += entries_of(item.data(0, KIND), item.data(0, DATA))
        if not entries:
            return None
        md.setData(SFXLIB_MIME, json.dumps(entries).encode("utf-8"))
        return md


class SoundLibrary(QWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 6)
        lay.setSpacing(4)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("搜尋聲音效果或預設…"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)
        self.tree = DragTree()
        self.tree.setDragEnabled(True)
        self.tree.setDefaultDropAction(Qt.CopyAction)
        self.tree.setDragDropMode(QTreeWidget.DragOnly)
        self.tree.setHeaderHidden(True)
        self.tree.setEditTriggers(QTreeWidget.NoEditTriggers)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemDoubleClicked.connect(lambda item, _c: self.use(item))
        self.tree.setToolTip(self.tip())
        lay.addWidget(self.tree, 1)
        row = QHBoxLayout()
        self.apply = QPushButton(tr("套用"))
        self.apply.setFocusPolicy(Qt.NoFocus)
        self.apply.clicked.connect(lambda: self.use(self.tree.currentItem()))
        self.save = QPushButton(tr("把目前的效果鏈存成預設…"))
        self.save.setFocusPolicy(Qt.NoFocus)
        self.save.clicked.connect(page.save_preset_here)
        row.addWidget(self.apply)
        row.addWidget(self.save, 1)
        lay.addLayout(row)
        self.refresh()

    # -- the list ---------------------------------------------------------------------------------------
    def refresh(self):
        """Built again (a preset was saved or deleted); what was open stays open."""
        open_ = {self.tree.topLevelItem(i).text(0) for i in range(self.tree.topLevelItemCount()) if self.tree.topLevelItem(i).isExpanded()}
        first = not self.tree.topLevelItemCount()
        self.tree.clear()
        mine = self._top(tr("我的預設（Library）"))
        folders = {"": mine}
        for name, path in userlib.sound_presets(self.page.library_root()):
            where, _, said = name.rpartition("/")
            self._leaf(self._folder(folders, where), said, "mine", path, also=where)
        if not mine.childCount():
            note = QTreeWidgetItem(mine, [tr("（用下面的「存成預設…」存一個）")])
            note.setFlags(Qt.NoItemFlags)
        builtin = self._top(tr("內建預設"))
        for category, presets in soundfx.PRESETS:
            sub = QTreeWidgetItem(builtin, [tr(category)])
            for name, chain in presets:
                self._leaf(sub, tr(name), "builtin", chain, also=f"{name} {i18n.english(name)}")
        effects = self._top(tr("效果"))
        for category, kinds in soundfx.CATEGORIES:
            sub = QTreeWidgetItem(effects, [tr(category)])
            for kind in kinds:
                self._leaf(sub, tr(soundfx.EFFECTS[kind]["title"]), "effect", kind, also=soundfx.EFFECTS[kind]["title"] + " " + i18n.english(soundfx.EFFECTS[kind]["title"]) + " " + soundfx.KEYWORDS.get(kind, ""))
        self._leaf(effects, tr(soundfx.GRAPH_TITLE), "effect", soundfx.GRAPH)
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            item.setExpanded(first and i < 2 or item.text(0) in open_)
        self._filter(self.search.text())

    def _folder(self, made, where):
        """The item of folder `where` ("a/b") under the user's own, made when it is not there yet."""
        if where not in made:
            above, _, name = where.rpartition("/")
            made[where] = QTreeWidgetItem(self._folder(made, above), [name])
        return made[where]

    def _top(self, text):
        item = QTreeWidgetItem(self.tree, [text])
        item.setFirstColumnSpanned(True)
        return item

    @staticmethod
    def _leaf(parent, text, kind, data, also=""):
        item = QTreeWidgetItem(parent, [text])
        item.setData(0, KIND, kind)
        item.setData(0, DATA, data)
        item.setData(0, Qt.UserRole, (text + " " + also).lower())
        return item

    def _filter(self, text):
        words = text.lower().split()

        def walk(item):
            if item.data(0, KIND) is not None:
                hit = all(w in item.data(0, Qt.UserRole) for w in words)
                item.setHidden(not hit)
                return hit
            shown = any([walk(item.child(i)) for i in range(item.childCount())])
            item.setHidden(bool(words) and not shown)
            if words and shown:
                item.setExpanded(True)
            return shown
        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))

    # -- using one --------------------------------------------------------------------------------------
    def use(self, item):
        if item is None or item.data(0, KIND) is None or not self.page.target:
            return
        kind, data = item.data(0, KIND), item.data(0, DATA)
        if kind == "effect":
            self.page.add_effect(data)
        elif kind == "builtin":
            self.page.apply_entries(soundfx.preset_chain(data))
        else:
            self.page.apply_preset(data)

    def tip(self):
        return tr("連按兩下套用；也可以拖到效果鏈、混音台的軌道、時間線的聲音片段上")

    def _menu(self, pos):
        item = self.tree.itemAt(pos)
        if item is None or item.data(0, KIND) is None:
            return
        menu = Menu(self)
        use = menu.addAction(tr("套用到選取的"), lambda: self.use(item))
        use.setEnabled(bool(self.page.target))
        if item.data(0, KIND) == "mine":
            menu.addAction(tr("刪除預設"), lambda: self.page.delete_preset(item.text(0), item.data(0, DATA)))
        menu.exec(self.tree.viewport().mapToGlobal(pos))
