"""Media library panel: folders and media, drag into folders or onto the timeline.

Pictures' thumbnails are made on a thread of their own (Thumbs): decoding a few dozen camera
photos took the window a second when a project opened; they show as each one is ready."""
import queue
import threading

from PySide6.QtCore import QEvent, QMimeData, QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QPushButton, QStyle,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import theme
from .. import shortcuts, svgimage
from ..i18n import N_, language, tr
from . import habits, inplace
from .menukeys import Menu
from .viewmode import TreeView

MIME = "application/x-kiasecut-media"
ROLE_ID = Qt.UserRole
ROLE_PATH = Qt.UserRole + 1          # an image row whose thumbnail is not made yet: its file
KIND_NAMES = {"image": N_("圖片"), "video": N_("影片"), "audio": N_("音訊"), "filter": N_("效果"), "textstyle": N_("文字樣式"),
              "compound": N_("複合片段"), "shape": N_("向量圖形"), "preset": N_("效果預設"), "soundpreset": N_("聲音效果預設")}


THUMB = (80, 48)


def thumb_image(path):
    """A picture file's thumbnail, at most THUMB (a null image when it cannot be read). Any
    thread may make one. A JPEG is decoded at a fraction of its size, about twice as quick as
    the whole of it."""
    tw, th = THUMB
    if svgimage.is_svg(path):
        try:
            im = svgimage.raster(path, 2 * tw)
        except ValueError:
            return QImage()
    else:
        r = QImageReader(path)
        s = r.size()
        if s.isValid() and s.width() > 2 * tw and s.height() > 2 * th:       # (twice: for the smooth scaling)
            k = max(2 * tw / s.width(), 2 * th / s.height())
            r.setScaledSize(QSize(max(1, round(s.width() * k)), max(1, round(s.height() * k))))
        from ..srgb import to_srgb
        im = to_srgb(r.read())
    return im if im.isNull() else im.scaled(tw, th, Qt.KeepAspectRatio, Qt.SmoothTransformation)


class Thumbs(QObject):
    """Pictures' thumbnails, made on a thread: get(path) is None until it is ready(path)."""
    ready = Signal(str)
    _made = Signal(str, QImage)             # from the thread

    def __init__(self):
        super().__init__()
        self.cache = {}                     # path -> QIcon (an empty one: it cannot be read)
        self.asked = set()
        self.todo = queue.Queue()
        self.thread = None
        self._made.connect(self._keep)

    def get(self, path):
        if path in self.cache:
            return self.cache[path]
        if path not in self.asked:
            self.asked.add(path)
            self.todo.put(path)
            if self.thread is None:
                self.thread = threading.Thread(target=self._run, name="library thumbnails", daemon=True)
                self.thread.start()
        return None

    def _run(self):
        while True:
            path = self.todo.get()
            try:
                img = thumb_image(path)
            except Exception:
                img = QImage()
            self._made.emit(path, img)

    def _keep(self, path, img):
        self.asked.discard(path)
        self.cache[path] = QIcon(QPixmap.fromImage(img)) if not img.isNull() else QIcon(QPixmap())
        self.ready.emit(path)


def glyph_icon(name):
    """The kind's white drawing (look/glyphs/kind-<name>.svg, 48 x 28) for items that have no picture."""
    from .icons import picture
    return QIcon(picture("kind-" + name, 48, 28))


def fmt_dur(us):
    if not us:
        return ""
    s = us / 1_000_000
    return f"{int(s // 60)}:{s % 60:04.1f}"


def dropped_paths(md):
    """Local file / folder paths in a drag from the file manager."""
    return [u.toLocalFile() for u in md.urls() if u.isLocalFile()] if md.hasUrls() else []


class PictureDrop(QObject):
    """Lets a picture be dropped on a widget (an image picker): picture_of(mime data) says which
    picture a drag carries (a path, or None: not taken), on_path(path) gets it when dropped."""

    def __init__(self, widget, picture_of, on_path, item_at=None):
        super().__init__(widget)
        self.widget, self.picture_of, self.on_path, self.item_at = widget, picture_of, on_path, item_at
        widget.setAcceptDrops(True)
        widget.installEventFilter(self)
        self.style = None

    def _takes(self, e):
        if self.picture_of(e.mimeData()) is None:
            return False
        return self.item_at is None or self.item_at(e.position().toPoint()) is not None

    def _lit(self, on):
        if on and self.style is None:
            self.style = self.widget.styleSheet()
            self.widget.setStyleSheet(self.style + theme.sheet("border: 1px solid @info;"))
        elif not on and self.style is not None:
            self.widget.setStyleSheet(self.style)
            self.style = None

    def eventFilter(self, obj, e):
        t = e.type()
        if t in (QEvent.DragEnter, QEvent.DragMove):
            ok = self._takes(e)
            e.setAccepted(ok)
            if ok:
                e.acceptProposedAction()
            self._lit(ok)
            return True
        if t == QEvent.DragLeave:
            self._lit(False)
            return True
        if t == QEvent.Drop:
            self._lit(False)
            path = self.picture_of(e.mimeData()) if self._takes(e) else None
            if path is None:
                e.ignore()
                return True
            e.acceptProposedAction()
            if self.item_at is None:
                self.on_path(path)
            else:
                self.on_path(self.item_at(e.position().toPoint()), path)
            return True
        return False


class Tree(QTreeWidget):
    moved = Signal(str, object)        # id, target folder id or None
    filesDropped = Signal(list, object)   # paths from the file manager, target folder id or None

    def __init__(self):
        super().__init__()
        self.setHeaderLabels([tr("名稱"), tr("類型"), tr("長度")])
        self.setColumnWidth(0, 180)
        self.setIconSize(QSize(40, 24))
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)     # Shift / Ctrl pick several
        self.owner = None                                # the LibraryPanel (Delete asks it)

    def event(self, e):
        # Ctrl+D (nothing selected) is this list's own while it has the focus: the window's would clear the clips
        if e.type() == QEvent.ShortcutOverride and (
                (e.key() == Qt.Key_D and e.modifiers() == Qt.ControlModifier)
                or (e.key() == Qt.Key_Delete and e.modifiers() == Qt.NoModifier and self.owner is not None)):
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_D and e.modifiers() == Qt.ControlModifier:
            self.clearSelection()
            e.accept()
        elif e.key() == Qt.Key_Delete and e.modifiers() == Qt.NoModifier and self.owner is not None:
            self.owner.delete_current()
            e.accept()
        else:
            super().keyPressEvent(e)

    def mimeTypes(self):
        return [MIME]

    def mimeData(self, items):
        """The dragged ids, in the order the list shows them (top to bottom)."""
        md = QMimeData()
        md.setData(MIME, ",".join(i.data(0, ROLE_ID) for i in self.in_order(items)).encode())
        return md

    def in_order(self, items):
        rank, stack = {}, [self.topLevelItem(i) for i in reversed(range(self.topLevelItemCount()))]
        while stack:
            n = stack.pop()
            rank[n.data(0, ROLE_ID)] = len(rank)
            stack += [n.child(i) for i in reversed(range(n.childCount()))]
        return sorted(items, key=lambda i: rank.get(i.data(0, ROLE_ID), len(rank)))

    def dragEnterEvent(self, e):
        e.acceptProposedAction() if e.mimeData().hasFormat(MIME) or e.mimeData().hasUrls() else e.ignore()

    def dragMoveEvent(self, e):
        e.acceptProposedAction() if e.mimeData().hasFormat(MIME) or e.mimeData().hasUrls() else e.ignore()

    def _folder_at(self, pos):
        target = self.itemAt(pos)
        if target is None:
            return None
        tid = target.data(0, ROLE_ID)
        return tid if tid.startswith("f") else (target.parent().data(0, ROLE_ID) if target.parent() else None)

    def dropEvent(self, e):
        """The model decides; the tree is rebuilt from it afterwards."""
        folder = self._folder_at(e.position().toPoint())
        if not e.mimeData().hasFormat(MIME):                 # files from the file manager
            paths = dropped_paths(e.mimeData())
            if paths:
                self.filesDropped.emit(paths, folder)
                e.acceptProposedAction()
            else:
                e.ignore()
            return
        for ident in bytes(e.mimeData().data(MIME)).decode().split(","):
            if ident and ident != folder:
                self.moved.emit(ident, folder)
        e.ignore()


class LibraryPanel(QWidget):
    importRequested = Signal(object)          # folder id or None
    newFolderRequested = Signal(object)       # parent folder id or None
    renameRequested = Signal(str)
    deleteRequested = Signal(list)            # item / folder ids (the whole selection when the clicked one is in it)
    moveRequested = Signal(str, object)
    addRequested = Signal(str)                # item id -> add at the playhead
    filesDropped = Signal(list, object)       # paths, folder id or None (dragged in from outside)
    revealRequested = Signal(object)          # item / folder id, or None for the Media folder itself
    collectRequested = Signal()               # copy the media from outside the Media folder into it
    relinkRequested = Signal(str)             # find an item's missing file again: item id

    def __init__(self, parent=None, import_label=N_("匯入素材"), view_key="media"):
        super().__init__(parent)
        self.extra_menu = None                  # fn(menu, ident or None): more context menu entries
        self.lost = set()                       # ids of the items whose file is not there
        self.outside = set()                    # ids of the items whose file is not in the project's Media folder (marked: not copied in yet)
        self.link_only = None                   # fn(ids) -> True when removing them deletes no file (a project's own panel)
        self.setMinimumWidth(240)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.head = QLabel("")                  # the project folder this library mirrors
        self.head.setStyleSheet(theme.sheet("color: @text_muted;"))
        self.head.hide()
        lay.addWidget(self.head)
        bar = QHBoxLayout()
        for label, fn in ((import_label, lambda: self.importRequested.emit(self.current_folder())),
                          (N_("新資料夾"), lambda: self.newFolderRequested.emit(self.current_folder())),
                          (N_("開啟資料夾"), lambda: self.revealRequested.emit(None))):
            b = QPushButton(tr(label))
            b.clicked.connect(fn)
            bar.addWidget(b)
        lay.addLayout(bar)
        self.bar = bar
        self.bar2 = QHBoxLayout()               # a second row for panels with more buttons
        lay.addLayout(self.bar2)
        self.collect_btn = QPushButton(tr("將不在素材資料夾的素材複製到素材資料夾"))
        self.collect_btn.clicked.connect(self.collectRequested)
        self.collect_btn.hide()                 # shown while some media sit elsewhere: set_external()
        lay.addWidget(self.collect_btn)
        self.tree = Tree()
        self.tree.owner = self
        self.tree.moved.connect(self.moveRequested)
        self.tree.filesDropped.connect(self.filesDropped)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemDoubleClicked.connect(lambda it, _c: self._double(it))
        self.view = TreeView(view_key, self.tree, folder=lambda it: it.data(0, ROLE_ID).startswith("f"),
                             menu=self._menu_for)
        bar.addStretch(1)
        bar.addWidget(self.view.button)
        lay.addWidget(self.view, 1)
        self.icons = {}
        self.by_path = {}
        self._shown = None                      # what set_library last showed
        self.thumbs = Thumbs()
        self.thumbs.ready.connect(self._thumb_ready)
        self.unmade = {}                        # path -> the rows waiting for that picture's thumbnail (asked for when one of them shows)
        self._ask_timer = QTimer(self)
        self._ask_timer.setSingleShot(True)
        self._ask_timer.setInterval(30)
        self._ask_timer.timeout.connect(self._ask_shown)
        for view in (self.tree, self.view.grid):          # (whatever makes rows show - a scroll, a folder opened, the panel
            view.viewport().installEventFilter(self)      #  resized or shown, the grid switched to - paints the list)

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Paint and self.unmade and not self._ask_timer.isActive():
            self._ask_timer.start()
        return False

    def _shown_rows(self):
        """The rows (QTreeWidgetItem) in sight now, and those a screen further down."""
        grid = self.view.grid
        if self.view.stack.currentWidget() is grid:
            area = grid.viewport().rect()
            area.setHeight(area.height() * 2)
            root, model = grid.rootIndex(), grid.model()
            for r in range(model.rowCount(root)):
                index = model.index(r, 0, root)
                if not grid.isRowHidden(r) and grid.visualRect(index).intersects(area):
                    node = grid.item(index)
                    if node is not None:
                        yield node
            return
        tree = self.tree
        node, bottom = tree.itemAt(0, 0), tree.viewport().height() * 2
        while node is not None and tree.visualItemRect(node).top() <= bottom:
            yield node
            node = tree.itemBelow(node)

    def _ask_shown(self):
        """Thumbnails are made for the pictures whose rows show, not for the whole library: a thousand pictures took the
        thread most of a minute after a project opened, everything else slower meanwhile."""
        if not self.unmade or not self.isVisible():
            return
        for node in self._shown_rows():
            path = node.data(0, ROLE_PATH)
            if path and path in self.unmade:
                self.thumbs.get(path)

    def set_origin(self, text, tip=""):
        self.head.setText(text)
        self.head.setToolTip(tip)

    def set_external(self, n):
        """n media files used from outside the Media folder: the copy button shows while n > 0."""
        self.collect_btn.setVisible(n > 0)
        self.collect_btn.setToolTip(tr("{n} 個素材不在素材資料夾裡（原檔不會被動到）").format(n=n))

    def current_folder(self):
        it = self.tree.currentItem()
        if it is None:
            return None
        ident = it.data(0, ROLE_ID)
        if ident.startswith("f"):
            return ident
        return it.parent().data(0, ROLE_ID) if it.parent() else None

    def _icon(self, it):
        if it["kind"] == "filter":
            return self.icons.setdefault("#filter", glyph_icon("fx"))
        if it["kind"] == "textstyle":
            return self.icons.setdefault("#textstyle", glyph_icon("text"))
        if it["kind"] == "compound":
            return self.icons.setdefault("#compound", glyph_icon("comp"))
        if it["kind"] == "shape":
            return self.icons.setdefault("#shape", glyph_icon("shape"))
        if it["kind"] == "preset":
            return self.icons.setdefault("#preset", glyph_icon("fx-preset"))
        if it["kind"] == "image":                    # (its thumbnail when it is made already; else made once its row shows: _ask_shown)
            return self.thumbs.cache.get(it["path"]) or self.style().standardIcon(QStyle.SP_FileIcon)
        return self.style().standardIcon(QStyle.SP_MediaVolume if it["kind"] in ("audio", "soundpreset") else QStyle.SP_MediaPlay)

    def _thumb_ready(self, path):
        icon = self.thumbs.get(path)
        self.unmade.pop(path, None)
        for node in self.by_path.get(path, ()):          # (not every row looked at for every picture: a thousand pictures, a million looks)
            node.setIcon(0, icon)

    def set_library(self, lib, gone=(), outside=()):
        """Show lib; gone: the paths that are not there, whose items are marked; outside: the ids of the items whose file is
        not in the project's Media folder (another mark: their words in the warning colour)."""
        self.outside = set(outside)
        self.lost = {i["id"] for i in lib.get("items", []) if i.get("path") in gone} if gone else set()
        shown = ([(f.get("id"), f.get("name"), f.get("parent")) for f in lib.get("folders", [])],
                 [(i.get("id"), i.get("name"), i.get("kind"), i.get("path"), i.get("folder"), i.get("duration_us")) for i in lib.get("items", [])],
                 self.lost, self.outside, language())
        if shown == self._shown and self.tree.topLevelItemCount():      # (asked for after every edit: the same list is not made again)
            return
        self._shown = shown
        expanded = {self.tree.topLevelItem(i).data(0, ROLE_ID) for i in range(self.tree.topLevelItemCount())
                    if self.tree.topLevelItem(i).isExpanded()}
        expanded |= self._expanded_ids()
        current = self.tree.currentItem().data(0, ROLE_ID) if self.tree.currentItem() else None
        self.tree.clear()
        nodes = {}
        tops = []                                    # (given to the tree in one go: a row at a time, everything listening to its
        self.unmade = {}
        self.by_path = {}                            # model - the grid - went through all rows for each); path -> its items' rows
        folders = sorted(lib.get("folders", []), key=lambda f: f["name"])
        pending = list(folders)
        while pending:                               # parents before children
            rest = []
            for f in pending:
                if f["parent"] is None or f["parent"] in nodes:
                    node = QTreeWidgetItem([f["name"], tr("資料夾"), ""])
                    node.setData(0, ROLE_ID, f["id"])
                    node.setIcon(0, self.style().standardIcon(QStyle.SP_DirIcon))
                    (nodes[f["parent"]].addChild(node) if f["parent"] else tops.append(node))
                    nodes[f["id"]] = node
                else:
                    rest.append(f)
            if len(rest) == len(pending):
                break
            pending = rest
        for it in sorted(lib.get("items", []), key=lambda i: i["name"]):
            node = QTreeWidgetItem([it["name"], tr(KIND_NAMES.get(it["kind"], it["kind"]), "library"), fmt_dur(it.get("duration_us"))])
            node.setData(0, ROLE_ID, it["id"])
            node.setIcon(0, self._icon(it))
            node.setToolTip(0, it["path"])
            if it["id"] not in self.lost:               # (a lost one keeps its warning sign)
                self.by_path.setdefault(it["path"], []).append(node)
                if it["kind"] == "image" and it["path"] not in self.thumbs.cache:
                    node.setData(0, ROLE_PATH, it["path"])
                    self.unmade[it["path"]] = True
            if it["id"] in self.lost:
                node.setText(1, tr("遺失"))
                node.setIcon(0, self.style().standardIcon(QStyle.SP_MessageBoxWarning))
                for col in (0, 1):
                    node.setForeground(col, QColor("#ff6b6b"))
                node.setToolTip(0, tr("找不到這個檔案：{path}").format(path=it["path"]))
            elif it["id"] in self.outside:
                for col in (0, 1):
                    node.setForeground(col, theme.q("warning"))
                node.setToolTip(0, tr("還沒複製進專案的素材資料夾（只是連到原檔）：{path}").format(path=it["path"]))
            parent = nodes.get(it.get("folder"))
            (parent.addChild(node) if parent else tops.append(node))
            nodes[it["id"]] = node
        self.tree.addTopLevelItems(tops)
        for ident, node in nodes.items():
            node.setExpanded(ident in expanded)
            if ident == current:
                self.tree.setCurrentItem(node)

    def _expanded_ids(self):
        out, stack = set(), [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            n = stack.pop()
            if n.isExpanded():
                out.add(n.data(0, ROLE_ID))
            stack += [n.child(i) for i in range(n.childCount())]
        return out

    def _double(self, node):
        ident = node.data(0, ROLE_ID)
        if not ident.startswith("f"):
            self.addRequested.emit(ident)

    def delete_targets(self, node):
        """The ids a delete started on node takes: the selection when node is in it (a picked
        folder already takes what is inside it), else node alone."""
        if node is None or not node.isSelected():
            return [node.data(0, ROLE_ID)] if node is not None else []
        picked = self.tree.selectedItems()
        out = []
        for it in picked:
            up = it.parent()
            while up is not None and up not in picked:
                up = up.parent()
            if up is None:
                out.append(it.data(0, ROLE_ID))
        return out

    def delete_current(self):
        it = self.tree.currentItem()
        if it is not None and it.isSelected():
            self.deleteRequested.emit(self.delete_targets(it))

    def rename_current(self):
        """F2: rename the current item; False when there is none."""
        it = self.tree.currentItem()
        if it is None or not it.isSelected():
            return False
        inplace.item_hint(self.tree, it)
        self.renameRequested.emit(it.data(0, ROLE_ID))
        return True

    def _menu(self, pos):
        self._menu_for(self.tree.itemAt(pos), self.tree.viewport().mapToGlobal(pos))

    def _menu_for(self, node, at):
        """The right-click menu of node (None: the empty part) at global point at."""
        menu = Menu(self)
        if node is not None:
            ident = node.data(0, ROLE_ID)
            if ident in self.lost:
                menu.addAction(tr("重新連結素材…"), lambda: self.relinkRequested.emit(ident))
                menu.addSeparator()
            if not ident.startswith("f"):
                menu.addAction(tr("加到播放頭位置") if habits.state["add_at"] != "end" else tr("接在軌道最後面"), lambda: self.addRequested.emit(ident))
            a = menu.addAction(tr("重新命名…"), lambda: (inplace.item_hint(self.tree, node), self.renameRequested.emit(ident)))
            shortcuts.hint(a, "edit.rename")
            gone = self.delete_targets(node)
            a = menu.addAction(tr("移除") if self.link_only and self.link_only(gone) else tr("刪除（移到資源回收筒）"),
                               lambda: self.deleteRequested.emit(gone))
            shortcuts.hint(a, "Delete" if self.tree.isVisibleTo(self) else None)         # (the list's own key: the icons have none)
            menu.addAction(tr("在檔案總管中顯示"), lambda: self.revealRequested.emit(ident))
            menu.addSeparator()
        shortcuts.hint(menu.addAction(tr("匯入素材…"), lambda: self.importRequested.emit(self.current_folder())), "file.import_media")
        menu.addAction(tr("新資料夾"), lambda: self.newFolderRequested.emit(self.current_folder()))
        if self.extra_menu:
            menu.addSeparator()
            self.extra_menu(menu, node.data(0, ROLE_ID) if node is not None else None)
        menu.exec(at)
