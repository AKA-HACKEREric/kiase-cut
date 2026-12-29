"""The VFX Node panel: the project's shared node effects (project.py _share_vfx), the picture ones and the 路徑效果 on a tab each. Many clips can use one VFX Node - one node
graph, so editing it in the node editor changes every use, while each clip keeps its own parameter values. The list says how
many clips use each; right-click (or the buttons) to apply one to the selected clips, rename, copy, keep it in the user's Library
(a 效果預設 file with the node effect) or delete it (the clips keep the effect as a copy of their own).
"""
import json

from PySide6.QtCore import QMimeData, Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QHBoxLayout, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from .. import edit, shortcuts, vfxtree
from ..i18n import N_, tr
from . import inplace
from .dupkey import DuplicateKey
from .menukeys import Menu
from .segtabs import SegTabs

FX_MIME = "application/x-kiasecut-fx"                # (as vfx_panel: the effects drag format - here carrying {"vfx": id})


def dropped_vfx(payload):
    """The VFX Node id a dragged FX_MIME payload carries, else None (a filter, or an effect of a clip)."""
    if payload.startswith('{"vfx"'):
        return json.loads(payload)["vfx"]
    return None


FOLDER_MIME = "application/x-kiasecut-vfx-folder"          # (folder ids dragged inside the list)


class VfxNodeList(QTreeWidget):
    """The VFX Nodes and their folders: drag a VFX Node onto a clip (a use of it joins its effects) or an empty place on the
    timeline (a filter clip), or onto a folder (or a gap, for the top) of this list to put it there."""
    moved = Signal(str, object)      # VFX Node or folder id, target folder id or None (the top)

    def __init__(self):
        super().__init__()
        self.setHeaderHidden(True)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)

    def mimeTypes(self):
        return [FX_MIME, FOLDER_MIME]

    def mimeData(self, items):
        md = QMimeData()
        for it in items:
            kind, ident = it.data(0, Qt.UserRole)
            if kind == "folder":
                md.setData(FOLDER_MIME, ident.encode())
            elif not md.hasFormat(FX_MIME):
                md.setData(FX_MIME, json.dumps({"vfx": ident}).encode("utf-8"))
        return md

    def folder_at(self, pos):
        """The folder a drop at pos lands in: the one under it, the one a VFX Node under it is in, else the top."""
        it = self.itemAt(pos)
        while it is not None:
            kind, ident = it.data(0, Qt.UserRole)
            if kind == "folder":
                return ident
            it = it.parent()
        return None

    def dragEnterEvent(self, e):
        e.acceptProposedAction() if e.source() is self else e.ignore()

    def dragMoveEvent(self, e):
        e.acceptProposedAction() if e.source() is self else e.ignore()

    def dropEvent(self, e):
        """The model decides; the list is made again from it afterwards."""
        if e.source() is not self:
            e.ignore()
            return
        folder = self.folder_at(e.position().toPoint())
        md = e.mimeData()
        ids = []
        if md.hasFormat(FX_MIME):
            ids.append(dropped_vfx(bytes(md.data(FX_MIME)).decode()))
        if md.hasFormat(FOLDER_MIME):
            ids.append(bytes(md.data(FOLDER_MIME)).decode())
        for ident in ids:
            if ident and ident != folder:
                self.moved.emit(ident, folder)
        e.ignore()


KINDS = (("visual", N_("視覺")), ("path", N_("路徑")))      # (as the effects panel's)


def kind_of(m):
    """The tab VFX Node m is on."""
    return "path" if vfxtree.is_path(m) else "visual"


def folders_shown(proj, kind):
    """The ids of the folders the tab `kind` lists: those with a VFX Node of that kind somewhere inside, and those with none of either
    kind - unless they are in a folder that is not listed."""
    folders = {f["id"]: f for f in proj.get("vfx_folders") or []}
    kinds = {fid: set() for fid in folders}
    for m in (proj.get("vfx_nodes") or {}).values():
        if m.get("folder") in kinds:
            kinds[m["folder"]].add(kind_of(m))
    within = {fid: set().union(*(kinds[f] for f in edit.vfx_folder_below(proj, fid) if f in kinds)) for fid in folders}

    def listed(fid, seen=()):
        up = folders[fid].get("parent")
        return kind in within[fid] or not within[fid] and (up not in folders or up in seen or listed(up, seen + (fid,)))
    return {fid for fid in folders if listed(fid)}


class VfxNodePanel(QWidget):
    applyRequested = Signal(str)                 # VFX Node id: put a use of it on the selected clips
    selectRequested = Signal(str)                # id: select the first clip that uses it (to edit it in the node editor)
    renameRequested = Signal(str)
    copyRequested = Signal(str)
    deleteRequested = Signal(str)
    libraryRequested = Signal(str)               # id: keep it in the user's Library
    importRequested = Signal()                   # take one from the Library into the project
    newFolderRequested = Signal(object)          # parent folder id or None: a new folder
    moveRequested = Signal(str, object)          # VFX Node or folder id, folder id or None (the top)
    folderRenameRequested = Signal(str)
    folderDeleteRequested = Signal(str)

    def __init__(self, store=None, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.store = store                       # (get(name, default), set(name, value)) to remember the tab, as the browsers' source
        self.tabs = SegTabs([(k, tr(name)) for k, name in KINDS], store[0]("vfx_kind", "visual") if store else None)
        self.tabs.changed.connect(self.show_kind)
        lay.addWidget(self.tabs)
        self.uses = {}
        self.listed = self.tabs.current          # the kind the list shows (while the tab is changed: the one before)
        self.picked = {}                         # kind -> the data of the item picked on its tab
        self.open = set()                        # the ids of the folders that are open, on either tab
        self.list = VfxNodeList()
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.list.itemDoubleClicked.connect(self._double)
        self.list.moved.connect(self.moveRequested)
        self.proj = None
        DuplicateKey(self.list, lambda: self.current() and self.copyRequested.emit(self.current()))
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        use = QPushButton(tr("套用到選取的片段"))
        use.setToolTip(tr("在選取的片段上加一個用這個 VFX Node 的節點效果"))
        use.clicked.connect(lambda: self.current() and self.applyRequested.emit(self.current()))
        row.addWidget(use)
        lib = QPushButton(tr("從 Library 匯入"))
        lib.setToolTip(tr("把 Library「效果預設」裡的節點效果拿進這個專案，成為一個 VFX Node"))
        lib.clicked.connect(self.importRequested)
        row.addWidget(lib)
        lay.addLayout(row)

    def show_kind(self, kind):
        """The tab of the picture VFX Nodes ("visual") or of the 路徑效果 ("path")."""
        self.tabs.set_current(kind)
        if self.store:
            self.store[1]("vfx_kind", kind)
        self.set_project(self.proj, self.uses)

    def show_node(self, vid):
        """VFX Node vid picked in the list, on its tab."""
        kind = kind_of(self.proj["vfx_nodes"][vid])
        self.show_kind(kind)
        for it in self._items():
            if it.data(0, Qt.UserRole) == ("vfx", vid):
                self.list.setCurrentItem(it)
                self.list.scrollToItem(it)               # (its folder opens)

    def current(self):
        """The id of the VFX Node selected (None: nothing, or a folder)."""
        it = self.list.currentItem()
        kind, ident = it.data(0, Qt.UserRole) if it else (None, None)
        return ident if kind == "vfx" else None

    def _items(self):
        out, todo = [], [self.list.topLevelItem(i) for i in range(self.list.topLevelItemCount())]
        while todo:
            it = todo.pop()
            out.append(it)
            todo += [it.child(i) for i in range(it.childCount())]
        return out

    def set_project(self, proj, uses):
        """Fill the list (uses: project.vfx_uses) with the kind the tab says: the folders, then the VFX Nodes outside them; what was open
        stays open."""
        self.proj, self.uses = proj, uses
        kind = self.tabs.current
        self.picked[self.listed] = self.list.currentItem().data(0, Qt.UserRole) if self.list.currentItem() else None
        self.listed, keep = kind, self.picked.get(kind)
        for it in self._items():
            (self.open.add if it.isExpanded() else self.open.discard)(it.data(0, Qt.UserRole)[1])
        shown = folders_shown(proj, kind) if proj else ()
        self.list.clear()
        folders = {}
        for f in sorted((f for f in (proj or {}).get("vfx_folders") or [] if f["id"] in shown), key=lambda f: f.get("name") or ""):
            it = QTreeWidgetItem(["📁 " + (f.get("name") or tr("資料夾"))])
            it.setData(0, Qt.UserRole, ("folder", f["id"]))
            it.setToolTip(0, tr("資料夾：把 VFX Node 拖進來整理；按兩下展開"))
            it.setFlags(it.flags() | Qt.ItemIsDragEnabled)
            folders[f["id"]] = it
        up = {f["id"]: f.get("parent") for f in (proj or {}).get("vfx_folders") or []}
        for fid, it in folders.items():
            seen, p = {fid}, up.get(fid)
            while p in up and p not in seen:                # (a folder in its own inside is at the top)
                seen.add(p)
                p = up[p]
            if up.get(fid) in folders and p not in seen:
                folders[up[fid]].addChild(it)
            else:
                self.list.addTopLevelItem(it)
        for it in [x for x in folders.values() if x.parent() is None and x.treeWidget() is None]:
            self.list.addTopLevelItem(it)
        for vid, m in (proj.get("vfx_nodes") or {}).items() if proj else ():
            if kind_of(m) != kind:
                continue
            n = len(uses.get(vid, ()))
            it = QTreeWidgetItem([f"{m['name']}  ×{n}"])
            it.setData(0, Qt.UserRole, ("vfx", vid))
            it.setToolTip(0, (tr("{n} 個片段在用；按兩下選取第一個來編輯").format(n=n) if n else tr("還沒有片段在用")) +
                          (tr("；拖到片段上套用") if kind == "path" else tr("；拖到片段上套用，拖到時間軸空的地方會變成效果片段")))
            (folders.get(m.get("folder")) or self.list.invisibleRootItem()).addChild(it)
        for it in self._items():
            it.setExpanded(it.data(0, Qt.UserRole)[1] in self.open)       # (once in the tree)
            if keep and it.data(0, Qt.UserRole) == tuple(keep):
                self.list.setCurrentItem(it)

    def rename_current(self):
        """F2: rename the current VFX Node or folder; False when there is none."""
        it = self.list.currentItem()
        if it is None or not it.isSelected():
            return False
        kind, ident = it.data(0, Qt.UserRole)
        inplace.item_hint(self.list, it)
        (self.folderRenameRequested if kind == "folder" else self.renameRequested).emit(ident)
        return True

    def _double(self, it, _col):
        kind, ident = it.data(0, Qt.UserRole)
        if kind == "folder":
            it.setExpanded(not it.isExpanded())
        else:
            self.selectRequested.emit(ident)

    def _move_menu(self, menu, ident):
        """移到資料夾 ▸ the top and every folder (a folder not into itself)."""
        sub = menu.addMenu(tr("移到資料夾"))
        folders = (self.proj or {}).get("vfx_folders") or []
        banned = edit.vfx_folder_below(self.proj, ident) if ident.startswith("vf") else set()
        by_parent = {}
        for f in sorted(folders, key=lambda f: f.get("name") or ""):
            by_parent.setdefault(f.get("parent"), []).append(f)
        sub.addAction(tr("（最外層）"), lambda: self.moveRequested.emit(ident, None))

        def walk(parent, depth, seen):
            for f in by_parent.get(parent, []):
                if f["id"] in seen:
                    continue
                a = sub.addAction("　" * depth + "📁 " + (f.get("name") or tr("資料夾")), lambda fid=f["id"]: self.moveRequested.emit(ident, fid))
                a.setEnabled(f["id"] not in banned)
                walk(f["id"], depth + 1, seen | {f["id"]})
        walk(None, 0, set())

    def _menu(self, pos):
        it = self.list.itemAt(pos)
        menu = Menu(self)
        kind, ident = it.data(0, Qt.UserRole) if it is not None else (None, None)
        if kind == "folder":
            a = menu.addAction(tr("重新命名…"), lambda: (inplace.item_hint(self.list, it), self.folderRenameRequested.emit(ident)))
            shortcuts.hint(a, "edit.rename")
            self._move_menu(menu, ident)
            menu.addAction(tr("刪除資料夾（裡面的項目移到上一層）"), lambda: self.folderDeleteRequested.emit(ident))
        elif kind == "vfx":
            for text, sig in ((N_("套用到選取的片段"), self.applyRequested), (N_("選取第一個使用它的片段"), self.selectRequested),
                              (N_("重新命名"), self.renameRequested), (N_("建立副本"), self.copyRequested)):
                a = menu.addAction(tr(text), lambda _=False, sig=sig: sig.emit(ident))
                shortcuts.hint(a, "edit.rename" if sig is self.renameRequested else None)
            self._move_menu(menu, ident)
            for text, sig in ((N_("存到 Library"), self.libraryRequested), (N_("刪除（使用它的片段保留成各自的副本）"), self.deleteRequested)):
                menu.addAction(tr(text), lambda _=False, sig=sig: sig.emit(ident))
        if it is not None:
            menu.addSeparator()
        here = ident if kind == "folder" else self.list.folder_at(pos)
        menu.addAction(tr("新資料夾"), lambda: self.newFolderRequested.emit(here))
        menu.exec(self.list.viewport().mapToGlobal(pos))
