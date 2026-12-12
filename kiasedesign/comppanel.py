"""The 元件 page of the side panel: the document's components (document.components), each with its picture and name (a
variant's: "set / variant"). Drag one onto the canvas for an instance there; double-click one to edit it (its own page:
DesignSession.edit_component); right-click: 放到畫板上, 編輯, 加入變體, 合併成變體 (several picked), 重新命名 (a variant's
name), 重新命名元件組, 刪除 (one no instance uses)."""
from PySide6.QtCore import QMimeData, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem, QMenu, QVBoxLayout, QWidget

from kiasecut.i18n import tr

from . import document

MIME = "application/x-kiasedesign-component"     # a component dragged from the list: its compound id
THUMB = 48


class ComponentList(QListWidget):
    def startDrag(self, actions):
        it = self.currentItem()
        if it is None:
            return
        md = QMimeData()
        md.setData(MIME, it.data(Qt.UserRole).encode())
        drag = QDrag(self)
        drag.setMimeData(md)
        if not it.icon().isNull():
            drag.setPixmap(it.icon().pixmap(QSize(THUMB, THUMB)))
        drag.exec(Qt.CopyAction)


class ComponentsPage(QWidget):
    placeRequested = Signal(str)                 # a component's id: an instance in the middle of the view
    editRequested = Signal(str)
    renameRequested = Signal(str)
    deleteRequested = Signal(str)
    variantRequested = Signal(str)               # 加入變體: a copy of it, another variant of its set
    combineRequested = Signal(list)              # 合併成變體: the components picked
    renameSetRequested = Signal(str)             # the set a component is a variant of: its name

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.list = ComponentList()
        self.list.setIconSize(QSize(THUMB, THUMB))
        self.list.setDragEnabled(True)
        self.list.setDragDropMode(QAbstractItemView.DragOnly)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.list.itemDoubleClicked.connect(lambda it: self.editRequested.emit(it.data(Qt.UserRole)))
        lay.addWidget(self.list, 1)
        self._shown = None                       # (what the list was filled from: the ids, names and their pictures' keys)
        self._pics = {}                          # (compound id, its content's key) -> QIcon

    def set_components(self, root, editing=None):
        """List root's components (the one being edited picked)."""
        from kiasecut.ui.layerpictures import digest
        comps = root.get("compounds") or {}
        rows = []
        for kid in document.components(root):
            comp = comps[kid]
            key = (kid, digest(comp.get("tracks"), comp.get("width"), comp.get("height")))
            if key not in self._pics:
                self._pics[key] = self._icon(root, kid)
            rows.append((kid, document.label_of(root, kid), key))
        shown = (tuple(rows), editing)
        if shown == self._shown:
            return
        self._shown = shown
        self.list.clear()
        for kid, name, key in rows:
            it = QListWidgetItem(self._pics[key], name)
            it.setData(Qt.UserRole, kid)
            it.setToolTip(name)
            self.list.addItem(it)
            if kid == editing:
                it.setSelected(True)

    @staticmethod
    def _icon(root, kid):
        img = document.picture(root, kid, THUMB * 2)
        if img is None or img.isNull():
            return QIcon()
        pm = QPixmap(img.size())
        pm.fill(QColor("#ffffff"))                       # (a component is see-through: on white, as on an artboard)
        p = QPainter(pm)
        p.drawImage(0, 0, img)
        p.end()
        return QIcon(pm)

    def _menu(self, pos):
        it = self.list.itemAt(pos)
        if it is None:
            return
        kid = it.data(Qt.UserRole)
        picked = [i.data(Qt.UserRole) for i in self.list.selectedItems()]
        m = QMenu(self)
        m.addAction(tr("放到畫板上"), lambda: self.placeRequested.emit(kid))
        m.addAction(tr("編輯元件"), lambda: self.editRequested.emit(kid))
        m.addSeparator()
        m.addAction(tr("加入變體"), lambda: self.variantRequested.emit(kid))
        if len(picked) >= 2:
            m.addAction(tr("合併成變體"), lambda: self.combineRequested.emit(picked))
        m.addSeparator()
        m.addAction(tr("重新命名"), lambda: self.renameRequested.emit(kid))
        if self.in_set(kid):
            m.addAction(tr("重新命名元件組"), lambda: self.renameSetRequested.emit(kid))
        m.addSeparator()
        m.addAction(tr("刪除"), lambda: self.deleteRequested.emit(kid))
        m.exec(self.list.viewport().mapToGlobal(pos))

    in_set = staticmethod(lambda kid: False)     # (set by the window: whether component kid is a variant)

    def content_height(self):
        return max(120, self.list.count() * (THUMB + 8) + 16)
