"""Compound browser: the project's compounds (reusable like media) - what were timelines among them (version 6: a timeline
is a compound with fit, project.timelines; it opens in a tab of its own and can be dragged into another like any compound).

Each compound is listed once with how many clips show it; under it, where it is used.
Static compounds (◧ 靜態片段) are pictures built in the editor: their clips show one moment
of the content and can be any length; components (❖ 元件) are static compounds with
parameters - live ones and static ones (靜態元件) - which each clip showing one sets for
itself (componentRequested turns a compound into one and back). A compound whose content all
lasts its whole length (edit.steady) can be turned into a static one (staticRequested).
Static ones, several selected at once too, can be saved as picture files (匯出靜態片段圖片, exportRequested).
On the 製圖 page (set_pictures_only) only the static ones are listed, whatever is open, and only they are offered new.
Drag a compound onto the timeline to place another clip showing it (every clip shows the
same content, so editing one edits all). Click a use to select it on its timeline,
double-click a use to open it there. Double-click a compound that no clip shows (or pick
進入編輯 on any compound) to edit it by itself (entryRequested). Right-click to rename, copy
(建立副本, cloneRequested: a compound of its own) or delete a compound (with the clips that
show it) or a timeline, or to delete one use, and anywhere in
the list to add a timeline, a compound or a static compound (createRequested: "timeline" /
"compound" / "static" / "component" / "static_component"; a new compound starts empty and opens by itself).
Compounds can be kept in folders (新資料夾, newFolderRequested; root["compound_folders"], edit.add_compound_folder): drag a compound
or a folder onto a folder (or a gap, for the top) to move it there (moveRequested), or pick 移到資料夾. A folder is renamed and
deleted like a compound (its contents move up).
"""
from PySide6.QtCore import QEvent, QMimeData, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QHBoxLayout, QLabel, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from .. import components, edit, features, project, shortcuts
from ..i18n import tr
from .library import MIME
from . import inplace
from .dupkey import DuplicateKey
from .menukeys import Menu
from .viewmode import TreeView

US = 1_000_000
PREFIX = "cmp:"                # in the media drag format: "cmp:<compound id>"
FOLDER_MIME = "application/x-kiasecut-compound-folder"      # (folder ids dragged inside the list)


def stamp(us):
    s = us / US
    return f"{int(s // 60):02d}:{s % 60:05.2f}"


class CompoundTree(QTreeWidget):
    moved = Signal(str, object)      # compound or folder id, target folder id or None (the top)

    def __init__(self):
        super().__init__()
        self.setHeaderLabels([tr("名稱"), tr("位置", "inspector"), tr("長度")])
        self.setColumnWidth(0, 160)
        self.setColumnWidth(1, 64)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)       # (columns wider than a narrow panel: they are cut, not scrolled)
        self.header().setStretchLastSection(True)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)      # (匯出圖片 takes several)

    def mimeTypes(self):
        return [MIME, FOLDER_MIME]

    def mimeData(self, items):
        ids = [it.data(0, Qt.UserRole)[1] for it in items if it.data(0, Qt.UserRole)[0] == "def"]
        folders = [it.data(0, Qt.UserRole)[1] for it in items if it.data(0, Qt.UserRole)[0] == "folder"]
        md = QMimeData()
        md.setData(MIME, ",".join(PREFIX + k for k in ids).encode())
        if folders:
            md.setData(FOLDER_MIME, ",".join(folders).encode())
        return md

    def _folder_at(self, pos):
        """The folder a drop at pos lands in: the one under it, the one a compound under it is in, else the top."""
        it = self.itemAt(pos)
        while it is not None:
            d = it.data(0, Qt.UserRole)
            if d[0] == "folder":
                return d[1]
            if d[0] == "def":
                it = it.parent()
                continue
            return None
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
        folder = self._folder_at(e.position().toPoint())
        md = e.mimeData()
        ids = [x[len(PREFIX):] for x in bytes(md.data(MIME)).decode().split(",") if x.startswith(PREFIX)]
        ids += bytes(md.data(FOLDER_MIME)).decode().split(",") if md.hasFormat(FOLDER_MIME) else []
        for ident in ids:
            if ident and ident != folder:
                self.moved.emit(ident, folder)
        e.ignore()


class CompoundPanel(QWidget):
    showRequested = Signal(str, list, str)       # timeline id, parent path (clip ids), clip id
    openRequested = Signal(str, list)            # timeline id, path of the compound clip to open
    renameRequested = Signal(str)                # compound id
    deleteRequested = Signal(str)                # compound id
    timelineRequested = Signal(str)              # timeline id to open
    useDeleteRequested = Signal(str, list, str)  # timeline id, parent path, clip id: delete that clip
    createRequested = Signal(str)                # "timeline", "compound", "static" or "component": a new empty one
    componentRequested = Signal(str, bool)       # compound id, on: make it a component (元件) / a static one again
    staticRequested = Signal(str)                # compound id: 轉為靜態複合片段 (a steady one, edit.steady)
    entryRequested = Signal(str)                 # compound id: edit it by itself (no clip needed)
    tabRequested = Signal(str)                   # compound or timeline id: open it in a tab of its own
    libraryRequested = Signal(str)               # compound id: save it in the user's Library
    cloneRequested = Signal(str)                 # compound or timeline id: a copy of it of its own
    thumbnailRequested = Signal(str)             # compound id (_thumbnail): 套用縮圖
    sizeRequested = Signal(str)                  # compound id: 解析度… (edit.resize_compound)
    exportRequested = Signal(list)               # [(compound id, clip or None)]: 匯出圖片 of static ones
    designRequested = Signal(str, str)           # compound id (linked to a .kdesign), "edit" / "relink" / "unlink"
    newFolderRequested = Signal(object)          # parent folder id or None: a new folder
    moveRequested = Signal(str, object)          # compound or folder id, folder id or None (the top)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tree = CompoundTree()
        self.tree.itemClicked.connect(self._clicked)
        DuplicateKey(self.tree, self.clone_current)
        self.tree.itemDoubleClicked.connect(self._double)
        self.tree.moved.connect(self.moveRequested)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.empty = QLabel(tr("這個專案沒有複合片段"))
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet("color: #777;")
        self.view = TreeView("compounds", self.tree, folder=lambda it: it.data(0, Qt.UserRole)[0] == "folder", menu=self._menu_for,
                             open_item=lambda it: self._double(it, 0))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        bar.setContentsMargins(6, 0, 6, 0)
        bar.addStretch(1)
        bar.addWidget(self.view.button)
        lay.addLayout(bar)
        lay.addWidget(self.view, 1)
        lay.addWidget(self.empty)
        self.open_path = []
        self.comps = {}
        self.proj = None
        self._uses = {}
        self._shown = None
        self.pictures_only = False       # only what is static is listed and made new here (the 製圖 page: page_rules.py)
        self.tl_count = 1

    @property
    def uses(self):
        """project.compound_uses of the project shown (worked out when asked for, after an edit that left the list as it was)."""
        if self._uses is None:
            self._uses = project.compound_uses(self.proj) if self.proj else {}
        return self._uses

    @staticmethod
    def shown(proj, open_path):
        """What the list is made from: the timelines and compounds (name, kind, length) and, in each, the clips that show one.
        The same as last time: the list is left as it is - every edit of the project comes through set_project, and filling
        the list again (compound_uses walks every use of every compound, nested ones once per use) took more of an edit than
        the edit."""
        if not proj:
            return None
        hidden = project.group_compounds(proj)
        holders = [(k, h) for k, h in proj.get("compounds", {}).items() if k not in hidden]
        return (tuple(open_path), proj.get("active_timeline"),
                tuple((f["id"], f.get("name"), f.get("parent")) for f in proj.get("compound_folders") or []),
                tuple((kid, h.get("name"), h.get("folder"), bool(h.get("static")), components.is_component(h), h.get("duration_us"), bool(h.get("fit")),
                       tuple((c["id"], c.get("name"), c["start_us"], c["duration_us"], project.ref_of(c))
                             for t in project.all_tracks(h["tracks"]) for c in t["clips"] if project.ref_of(c)))
                      for kid, h in holders))

    def set_project(self, proj, open_path=()):
        """Fill the list; the compound being edited (open_path) is shown in bold."""
        self.open_path = list(open_path)
        self.tl_count = len(project.timelines(proj)) if proj else 1
        self.proj = proj
        shown = self.shown(proj, open_path)
        if shown is not None:
            shown = (self.pictures_only, shown)
        if shown is not None and shown == self._shown:
            self.comps, self._uses = proj.get("compounds", {}), None      # (the project's own dicts may be new ones: an undo)
            return
        self._shown = shown
        expanded = {it.data(0, Qt.UserRole)[1] for it in self._items() if it.isExpanded()}
        self.tree.clear()
        comps = self.comps = proj.get("compounds", {}) if proj else {}
        self._uses = project.compound_uses(proj) if proj else {}
        open_ids = set()
        if self.open_path and self.open_path[0].startswith("cmp:"):          # opened by itself
            open_ids.add(self.open_path[0][4:])
        elif proj and self.open_path:
            for tl, path, c in (u for us in self.uses.values() for u in us):
                if tl == proj.get("active_timeline") and path + [c["id"]] == self.open_path:
                    open_ids.add(project.ref_of(c))
        hidden = project.group_compounds(proj) if proj else set()     # (the groups: no canvas of their own)
        rows = sorted(((k, v) for k, v in comps.items() if k not in hidden and (v.get("static") or not self.pictures_only)), key=lambda kv: (not kv[1].get("fit"), kv[1].get("name") or ""))
        folders = self._folder_items(proj, expanded)
        top = []                                            # (the folders, then the compounds outside them)
        for kid, comp in rows:
            uses = self.uses.get(kid, [])
            is_tl = bool(comp.get("fit"))                   # (what a timeline was: it opens in a tab of its own)
            static = bool(comp.get("static"))
            comp_ = components.is_component(comp)
            label = (components.ICON + " " if comp_ else "◧ " if static else "▣ ") + (comp.get("name") or tr("複合片段"))
            it = QTreeWidgetItem([label + (f"  ×{len(uses)}" if uses or not is_tl else ""), "",
                                  tr("靜態") if static else f"{(comp.get('duration_us') or 0) / US:.2f}s"])
            it.setData(0, Qt.UserRole, ("def", kid))
            it.setToolTip(0, tr("按兩下在它自己的分頁打開；拖到時間軸上使用") if is_tl
                          else tr("元件：每個使用它的片段可以在屬性裡設定自己的參數（文字、顏色、圖片、顯示）；"
                               "按兩下進入編輯") + (tr("（靜態：像圖片一樣使用）") if static else "") if comp_
                          else tr("靜態片段：像圖片一樣使用，長度隨意；按兩下進入編輯它的畫面（只會顯示第一幀）") if static
                          else tr("拖到時間軸上使用；按兩下進入編輯"))
            it.setFlags(it.flags() | Qt.ItemIsDragEnabled)
            if kid in open_ids:
                f = it.font(0)
                f.setBold(True)
                it.setFont(0, f)
            if not uses and not is_tl:
                it.setForeground(0, Qt.gray)
            names = {k: t.get("name") or "" for k, t in project.timelines(proj)}
            for tl, path, c in uses:
                where = names.get(tl, "") + ("" if not path else tr("，{n} 層內").format(n=len(path)))
                sub = QTreeWidgetItem([c.get("name") or comp.get("name") or tr("片段"), stamp(c["start_us"]),
                                       f"{c['duration_us'] / US:.2f}s"])
                sub.setData(0, Qt.UserRole, ("use", c["id"], path, tl))
                if len(names) > 1:
                    sub.setText(1, f"{stamp(c['start_us'])}")
                    sub.setToolTip(1, names.get(tl, ""))
                sub.setToolTip(0, tr("{where}：按一下選取，按兩下進入編輯").format(where=where))
                sub.setFlags(sub.flags() & ~Qt.ItemIsDragEnabled)
                it.addChild(sub)
            home = folders.get(comp.get("folder"))
            (home.addChild if home is not None else top.append)(it)
            if kid in expanded or kid in open_ids:
                it.setExpanded(True)
                p = it.parent()
                while p is not None:                         # (the compound being edited is not hidden in a folder)
                    p.setExpanded(True)
                    p = p.parent()
        roots = [it for it in folders.values() if it.parent() is None]
        tls = [it for it in top if (comps.get(it.data(0, Qt.UserRole)[1]) or {}).get("fit")]
        for it in tls + roots + [it for it in top if it not in tls]:
            self.tree.addTopLevelItem(it)
        for it in self._items():                             # (only once they are in the tree does being open stick)
            d = it.data(0, Qt.UserRole)
            if d[1] in expanded or d[0] == "def" and d[1] in open_ids:
                it.setExpanded(True)
                p = it.parent()
                while p is not None:                         # (the compound being edited is not hidden in a folder)
                    p.setExpanded(True)
                    p = p.parent()
        listed = bool(rows) or self.pictures_only and bool(proj)      # (none of them static: an empty list, a right-click there makes one)
        self.tree.setVisible(listed)
        self.empty.setVisible(not listed)

    def set_pictures_only(self, on):
        if on != self.pictures_only:
            self.pictures_only = on
            self.set_project(self.proj, self.open_path)

    def _folder_items(self, proj, expanded):
        """{folder id: item}, each inside its parent folder (a folder whose parent is gone, or loops, is at the top); the
        folders in a folder are listed before its compounds."""
        out = {}
        for f in sorted((proj or {}).get("compound_folders") or [], key=lambda f: f.get("name") or ""):
            it = QTreeWidgetItem(["📁 " + (f.get("name") or tr("資料夾")), "", ""])
            it.setData(0, Qt.UserRole, ("folder", f["id"]))
            it.setToolTip(0, tr("資料夾：把複合片段拖進來整理；按兩下展開"))
            it.setFlags(it.flags() | Qt.ItemIsDragEnabled)
            if f["id"] in expanded:
                it.setExpanded(True)
            out[f["id"]] = it
        for f in (proj or {}).get("compound_folders") or []:
            parent = out.get(f.get("parent"))
            if parent is not None and f["id"] not in self._ancestors(proj, f.get("parent")):     # (not into its own inside: a loop)
                parent.addChild(out[f["id"]])
        return out

    @staticmethod
    def _ancestors(proj, fid):
        up, seen = {g["id"]: g.get("parent") for g in proj.get("compound_folders") or []}, set()
        while fid in up and fid not in seen:
            seen.add(fid)
            fid = up[fid]
        return seen

    def _items(self):
        """The compounds' and folders' rows (not the uses under them), folders' insides too."""
        todo = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while todo:
            it = todo.pop()
            yield it
            if it.data(0, Qt.UserRole)[0] == "folder":
                todo += [it.child(i) for i in range(it.childCount())]

    def _clicked(self, it, _col):
        d = it.data(0, Qt.UserRole)
        if d[0] == "use" and not QApplication.keyboardModifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
            self.showRequested.emit(d[3], list(d[2]), d[1])        # (picking several does not jump about)

    def still_picks(self, it):
        """What 匯出圖片 on row it takes: it and, when it is one of several selected, the others - the static ones, as
        [(compound id, clip or None)]: a compound's row is the compound itself, a row under it that clip."""
        rows = self.tree.selectedItems()
        out = []
        for row in rows if it in rows else [it]:
            d = row.data(0, Qt.UserRole)
            if d[0] == "def":
                kid, clip = d[1], None
            elif d[0] == "use":
                clip = next((c for us in self.uses.values() for tl, path, c in us
                             if (c["id"], path, tl) == (d[1], d[2], d[3])), None)
                kid = project.ref_of(clip) if clip else None
            else:
                continue
            if (self.comps.get(kid) or {}).get("static"):
                out.append((kid, clip))
        return out

    def _export_action(self, menu, it):
        picks = self.still_picks(it) if it is not None else []
        if picks:
            menu.addAction(tr("匯出靜態片段圖片（{n} 張）…").format(n=len(picks)) if len(picks) > 1 else tr("匯出靜態片段圖片…"),
                           lambda: self.exportRequested.emit(picks))

    def _double(self, it, _col):
        d = it.data(0, Qt.UserRole)
        if d[0] == "folder":
            it.setExpanded(not it.isExpanded())
        elif d[0] == "use":
            self.openRequested.emit(d[3], list(d[2]) + [d[1]])
        elif (self.comps.get(d[1]) or {}).get("fit"):
            self.timelineRequested.emit(d[1])
        else:
            self.entryRequested.emit(d[1])

    def clone_current(self):
        """Shift+D: a copy of the current compound or timeline of its own."""
        it = self.tree.currentItem()
        d = it.data(0, Qt.UserRole) if it is not None and it.isSelected() else None
        if d and d[0] not in ("use", "folder"):
            self.cloneRequested.emit(d[1])

    def rename_current(self):
        """F2: rename the current compound or timeline; False when there is none."""
        it = self.tree.currentItem()
        d = it.data(0, Qt.UserRole) if it is not None and it.isSelected() else None
        if not d or d[0] == "use":
            return False
        inplace.item_hint(self.tree, it)
        self.renameRequested.emit(d[1])
        return True

    def _menu(self, pos):
        self._menu_for(self.tree.itemAt(pos), self.tree.viewport().mapToGlobal(pos))

    def _menu_for(self, it, at):
        menu = Menu(self)
        d = it.data(0, Qt.UserRole) if it is not None else None
        if it is not None:
            self._item_actions(menu, d, it)
            self._export_action(menu, it)
            menu.addSeparator()
        self._create_actions(menu)
        here = d[1] if d and d[0] == "folder" else self.tree._folder_at(self.tree.viewport().mapFromGlobal(at)) if d else None
        menu.addSeparator()
        menu.addAction(tr("新資料夾"), lambda: self.newFolderRequested.emit(here))
        menu.exec(at)

    def _create_actions(self, menu):
        for text, kind, tip in ((tr("新增時間線"), "timeline", tr("新增一條時間線（在新的分頁開啟；也可以拖進其他時間線裡）")),
                                (tr("新增複合片段"), "compound", tr("空白的複合片段，建立後在新的分頁開啟；拖到時間軸上使用")),
                                (tr("新增靜態複合片段"), "static", tr("空白的靜態片段（像圖片，只顯示第一幀），建立後在新的分頁開啟")),
                                (tr("新增元件"), "component", tr("空白的元件：帶參數的複合片段，每個使用它的片段可以設定自己的文字、"
                                                        "顏色、圖片和顯示開關")),
                                (tr("新增靜態元件"), "static_component", tr("空白的靜態元件：帶參數的靜態片段（像圖片）"))):
            if self.pictures_only and kind not in ("static", "static_component"):
                continue
            if kind == "component":
                menu.addSeparator()                      # (the components after the plain ones)
            a = menu.addAction(text, lambda k=kind: self.createRequested.emit(k))
            a.setToolTip(tip)
        menu.setToolTipsVisible(True)

    def _move_menu(self, menu, ident):
        """移到資料夾 ▸ the top and every folder (a folder not into itself)."""
        sub = menu.addMenu(tr("移到資料夾"))
        folders = (self.proj or {}).get("compound_folders") or []
        banned = edit.compound_folder_below(self.proj, ident) if ident.startswith("cf") else set()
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

    def _item_actions(self, menu, d, it=None):
        if d[0] == "folder":
            a = menu.addAction(tr("重新命名…"), lambda: (inplace.item_hint(self.tree, it), self.renameRequested.emit(d[1])))
            shortcuts.hint(a, "edit.rename")
            self._move_menu(menu, d[1])
            menu.addAction(tr("刪除資料夾（裡面的項目移到上一層）"), lambda: self.deleteRequested.emit(d[1]))
        elif d[0] == "use":
            menu.addAction(tr("選取"), lambda: self.showRequested.emit(d[3], list(d[2]), d[1]))
            menu.addAction(tr("進入編輯"), lambda: self.openRequested.emit(d[3], list(d[2]) + [d[1]]))
            menu.addSeparator()
            menu.addAction(tr("刪除這個片段"), lambda: self.useDeleteRequested.emit(d[3], list(d[2]), d[1]))
        else:
            kid = d[1]
            fit = bool((self.comps.get(kid) or {}).get("fit"))
            if features.has_design() and "kdesign" in (self.comps.get(kid) or {}):         # (linked to a KiaseDesign file: importers/kdesign.py)
                menu.addAction(tr("在 KiaseDesign 中編輯"), lambda: self.designRequested.emit(kid, "edit"))
                menu.addAction(tr("重新連結…"), lambda: self.designRequested.emit(kid, "relink"))
                menu.addAction(tr("中斷連結"), lambda: self.designRequested.emit(kid, "unlink"))
                menu.addAction(tr("還原已刪除的圖層"), lambda: self.designRequested.emit(kid, "restore"))
                menu.addSeparator()
            if fit:
                menu.addAction(tr("在新的分頁開啟"), lambda: self.tabRequested.emit(kid))
            else:
                menu.addAction(tr("進入編輯"), lambda: self.entryRequested.emit(kid))
            a = menu.addAction(tr("重新命名…"), lambda: (inplace.item_hint(self.tree, it), self.renameRequested.emit(kid)))
            shortcuts.hint(a, "edit.rename")
            menu.addAction(tr("建立副本"), lambda: self.cloneRequested.emit(kid))
            self._move_menu(menu, kid)
            menu.addAction(tr("存到 Library…"), lambda: self.libraryRequested.emit(kid))
            if features.has_design() and (self.comps.get(kid) or {}).get("static") and not fit:
                menu.addAction(tr("匯出成 KiaseDesign 設計檔…"), lambda: self.designRequested.emit(kid, "export"))
            if not fit:
                comp = self.comps.get(kid) or {}
                menu.addAction(tr("解析度…"), lambda: self.sizeRequested.emit(kid))
                if components.is_component(comp):
                    menu.addAction(tr("轉回靜態片段") if comp.get("static") else tr("轉回複合片段"),
                                   lambda: self.componentRequested.emit(kid, False))
                else:
                    menu.addAction(tr("轉為元件"), lambda: self.componentRequested.emit(kid, True))
                if comp.get("static") and comp.get("name") == project.THUMBNAIL:
                    a = menu.addAction(tr("套用縮圖"), lambda: self.thumbnailRequested.emit(kid))
                    a.setToolTip(tr("用它的畫面當專案縮圖（在專案管理器拿掉縮圖之後，用這個用回來）"))
                if not comp.get("static") and "tracks" in comp and edit.steady(comp):
                    menu.addAction(tr("轉為靜態元件") if components.is_component(comp) else tr("轉為靜態複合片段"),
                                   lambda: self.staticRequested.emit(kid))
            if fit and not self.uses.get(kid):
                a = menu.addAction(tr("刪除"), lambda: self.deleteRequested.emit(kid))
                a.setEnabled(self.tl_count > 1)
            else:
                n = len(self.uses.get(kid, []))
                menu.addAction(tr("刪除（連同 {n} 個使用的片段）").format(n=n) if n else tr("刪除"),
                               lambda: self.deleteRequested.emit(kid))
