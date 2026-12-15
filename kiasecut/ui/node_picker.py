"""Node editor: the 節點選擇器, a panel on the right with every node the Add menu has (the same layout, the same search) to drag onto the graph.
It does not replace Shift + A: the menu builds the list (node_editor._add_menu_build), this shows it as a tree."""
import json
from PySide6.QtCore import QMimeData, Qt, Signal
from PySide6.QtGui import QDrag, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QLineEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from ..i18n import tr

NODE_MIME = "application/x-kiasecut-node"
SEP = " ▸ "                                            # (what the Add menu's paths are cut at)


class _Tree(QTreeWidget):
    """The tree; a node (not a category) is dragged out of it as NODE_MIME: its payload as json."""

    def mimeTypes(self):
        return [NODE_MIME]

    def mimeData(self, items):
        node = next((i.data(0, Qt.UserRole) for i in items if i.data(0, Qt.UserRole)), None)
        if node is None:
            return None
        md = QMimeData()
        md.setData(NODE_MIME, node.encode("utf-8"))
        return md

    def supportedDragActions(self):
        return Qt.CopyAction

    def startDrag(self, actions):
        """The drag shows nothing of its own: over the graph the node itself is there (NodeView.dragEnterEvent)."""
        md = self.mimeData(self.selectedItems())
        if md is None:
            return
        drag = QDrag(self)
        drag.setMimeData(md)
        blank = QPixmap(1, 1)
        blank.fill(Qt.transparent)
        drag.setPixmap(blank)
        drag.exec(Qt.CopyAction, Qt.CopyAction)


class NodePicker(QWidget):
    picked = Signal(dict)                              # a node double-clicked: it is added in the middle of the graph

    def __init__(self, parent=None):
        super().__init__(parent)
        self.box = None                                # the Add menu's SearchBox: its entries (path, name, node, words) and its ranking
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("搜尋節點…"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _t: self._show())
        self.tree = _Tree()
        self.tree.setHeaderHidden(True)
        self.tree.setDragEnabled(True)
        self.tree.setDragDropMode(QAbstractItemView.DragOnly)
        self.tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tree.setIndentation(14)
        self.tree.itemDoubleClicked.connect(self._double)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addWidget(self.search)
        lay.addWidget(self.tree, 1)
        self.setMinimumWidth(180)

    def fill(self, box):
        """Take the entries of box, the Add menu's SearchBox. A choice of a menu the search lists one by one (數學 ▸ 向下取整) is not here: it is the node."""
        self.box = box
        self._show()

    def _leaf(self, label, node):
        item = QTreeWidgetItem([label])
        item.setData(0, Qt.UserRole, json.dumps(node, sort_keys=True))
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled)
        return item

    def _show(self):
        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        box, text = self.box, self.search.text().strip().lower()
        if box is not None and text:                   # (what is typed: the matches in a list, as the menu's search)
            for label, node in box.rank(text):
                self.tree.addTopLevelItem(self._leaf(label, node))
            if self.tree.topLevelItemCount():
                self.tree.setCurrentItem(self.tree.topLevelItem(0))
        elif box is not None:
            folders = {}
            for path, name, node, words in box.entries:
                if words is not None:
                    continue
                parent, key = None, ""
                for part in [p for p in path.split(SEP) if p]:
                    key += SEP + part
                    folder = folders.get(key)
                    if folder is None:
                        folder = QTreeWidgetItem([part])
                        folder.setFlags(Qt.ItemIsEnabled)
                        (parent.addChild(folder) if parent is not None else self.tree.addTopLevelItem(folder))
                        folders[key] = folder
                    parent = folder
                leaf = self._leaf(name, node)
                parent.addChild(leaf) if parent is not None else self.tree.addTopLevelItem(leaf)
        self.tree.setUpdatesEnabled(True)

    def _double(self, item, _col):
        node = item.data(0, Qt.UserRole)
        if node:
            self.picked.emit(json.loads(node))
        else:
            item.setExpanded(not item.isExpanded())
