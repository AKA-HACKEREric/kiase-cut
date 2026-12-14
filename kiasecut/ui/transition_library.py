"""The 轉場 browser's pages: KiaseCut's own transitions (built-in: transitions.BUILTINS) and this project's (本專案: its
transition compounds - the built-ins it has used, and those made or changed here), each with a picture of itself part
way through. One is dragged onto a junction of the timeline (TRANSITION_MIME carries "builtin:<key>" or the compound's
id); a double-click asks for it on the junction that is picked (chosen). A transition is edited as a compound opened in a
tab of its own (editRequested: a built-in is put into the project first, and that copy is edited)."""
import json

from PySide6.QtCore import QMimeData, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QHBoxLayout, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget

from .. import edit, render, transitions, userlib
from ..i18n import tr
from .menukeys import Menu
from .timeline import TRANSITION_MIME

THUMB = (96, 54)
SHOWN_AT = 0.35                    # how far through the transition its picture is
ROLE_REF = Qt.UserRole


def picture(comp, compounds=None, size=THUMB):
    """Transition compound comp part way through, between two plain colours (compounds: the project's, for what it
    shows of them)."""
    view = transitions.sample(comp, compounds=compounds)
    return render.Renderer().render(view, round(view["fps"] * SHOWN_AT), *size)


def thumbnail(key, size=THUMB):
    """The picture of built-in transition key."""
    return picture(transitions.builtin(key, edit.new_clip_id), size=size)


class TransitionList(QListWidget):
    menuRequested = Signal(str, object)          # the item's reference, the global position

    def __init__(self):
        super().__init__()
        self.setViewMode(QListWidget.IconMode)
        self.setIconSize(QSize(*THUMB))
        self.setGridSize(QSize(THUMB[0] + 18, THUMB[1] + 34))
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setWordWrap(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)

    def _menu(self, pos):
        it = self.itemAt(pos)
        self.menuRequested.emit(it.data(ROLE_REF) if it else "", self.viewport().mapToGlobal(pos))

    def mimeTypes(self):
        return [TRANSITION_MIME]

    def mimeData(self, items):
        md = QMimeData()
        refs = [i.data(ROLE_REF) for i in items if i.data(ROLE_REF)]
        if refs:
            md.setData(TRANSITION_MIME, refs[0].encode("utf-8"))
        return md


class TransitionLibrary(QWidget):
    """內建: the built-in transitions."""
    chosen = Signal(str)               # a transition reference ("builtin:<key>"): double-clicked
    editRequested = Signal(str)        # "builtin:<key>": 打開來改 (the project's copy of it)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.list = TransitionList()
        for key, (name, _make) in transitions.BUILTINS.items():
            it = QListWidgetItem(tr(name, "transition"))
            it.setData(ROLE_REF, transitions.BUILTIN + key)
            try:
                it.setIcon(QIcon(QPixmap.fromImage(thumbnail(key))))
            except Exception:                   # (a picture that cannot be drawn: the name alone)
                pass
            self.list.addItem(it)
        self.list.itemDoubleClicked.connect(lambda it: self.chosen.emit(it.data(ROLE_REF)))
        self.list.menuRequested.connect(self._menu)
        lay.addWidget(self.list)

    def _menu(self, ref, at):
        if not ref:
            return
        m = Menu(self)
        m.addAction(tr("套用到選取的接點")).triggered.connect(lambda: self.chosen.emit(ref))
        m.addAction(tr("打開來改（改的是這個專案的）")).triggered.connect(lambda: self.editRequested.emit(ref))
        m.exec(at)


class ProjectTransitions(QWidget):
    """本專案: the project's transition compounds, with what can be done to them."""
    chosen = Signal(str)               # a transition compound's id: double-clicked
    editRequested = Signal(str)        # its id: open it in a tab
    newRequested = Signal()
    duplicateRequested = Signal(str)
    renameRequested = Signal(str)
    deleteRequested = Signal(str)
    saveRequested = Signal(str)        # its id: 存到 Library

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sig = None
        self.pictures = {}                       # (compound id, its signature) -> QIcon
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        row = QHBoxLayout()
        add = QPushButton(tr("＋ 新增轉場"))
        add.setToolTip(tr("新的空白轉場：A 在下、B 在上，打開來在上面做動畫"))
        add.clicked.connect(self.newRequested.emit)
        row.addWidget(add)
        row.addStretch(1)
        lay.addLayout(row)
        self.list = TransitionList()
        self.list.itemDoubleClicked.connect(lambda it: self.chosen.emit(it.data(ROLE_REF)))
        self.list.menuRequested.connect(self._menu)
        lay.addWidget(self.list, 1)

    def set_project(self, proj):
        """Show the transitions of project proj (None: none). Only redrawn when they changed."""
        comps = (proj or {}).get("compounds") or {}
        mine = {k: c for k, c in comps.items() if transitions.is_transition(c)}
        try:
            sig = json.dumps(mine, sort_keys=True, default=str)
        except (TypeError, ValueError):
            sig = None
        if sig is not None and sig == self.sig:
            return
        self.sig = sig
        self.list.clear()
        for kid, comp in sorted(mine.items(), key=lambda kv: (kv[1].get("name") or "", kv[0])):
            it = QListWidgetItem(tr(comp.get("name") or tr("轉場"), "transition"))
            it.setData(ROLE_REF, kid)
            try:
                one = json.dumps(comp, sort_keys=True, default=str)
                icon = self.pictures.get((kid, one))
                if icon is None:
                    icon = self.pictures[(kid, one)] = QIcon(QPixmap.fromImage(picture(comp, comps)))
                it.setIcon(icon)
            except Exception:
                pass
            self.list.addItem(it)

    def _menu(self, kid, at):
        m = Menu(self)
        if kid:
            m.addAction(tr("套用到選取的接點")).triggered.connect(lambda: self.chosen.emit(kid))
            m.addAction(tr("編輯")).triggered.connect(lambda: self.editRequested.emit(kid))
            m.addAction(tr("重新命名")).triggered.connect(lambda: self.renameRequested.emit(kid))
            m.addAction(tr("建立副本")).triggered.connect(lambda: self.duplicateRequested.emit(kid))
            m.addAction(tr("存到 Library")).triggered.connect(lambda: self.saveRequested.emit(kid))
            m.addSeparator()
            m.addAction(tr("刪除")).triggered.connect(lambda: self.deleteRequested.emit(kid))
            m.addSeparator()
        m.addAction(tr("＋ 新增轉場")).triggered.connect(self.newRequested.emit)
        m.exec(at)


LIB = "lib:"                       # a transition saved in the Library: "lib:<its file>" (what TRANSITION_MIME carries)


class LibraryTransitions(QWidget):
    """我的 Library: the transitions saved in the Library (userlib.transition_files), for every project."""
    chosen = Signal(str)               # "lib:<file>": double-clicked
    editRequested = Signal(str)        # "lib:<file>": into the project and opened
    renameRequested = Signal(str)      # the file
    deleteRequested = Signal(str)      # the file
    folderRequested = Signal()         # 在檔案管理員中顯示

    def __init__(self, parent=None):
        super().__init__(parent)
        self.root = None
        self.sig = None
        self.pictures = {}                       # (file, size, time) -> QIcon
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.list = TransitionList()
        self.list.itemDoubleClicked.connect(lambda it: self.chosen.emit(it.data(ROLE_REF)))
        self.list.menuRequested.connect(self._menu)
        lay.addWidget(self.list, 1)

    def set_root(self, root):
        """The Library's folder (None: none); its transitions are listed again."""
        self.root = root
        self.refresh()

    def showEvent(self, e):
        self.refresh()                           # (saved from another window, copied in by hand)
        super().showEvent(e)

    def refresh(self):
        import os
        files = userlib.transition_files(self.root) if self.root else []
        sig = [(f, os.path.getsize(f), os.path.getmtime(f)) for f in files if os.path.exists(f)]
        if sig == self.sig:
            return
        self.sig = sig
        self.list.clear()
        for path, size, when in sig:
            try:
                pack = userlib.load_compound(path)
            except (OSError, ValueError):
                continue
            comp = pack["compounds"][pack["root"]]
            if not transitions.is_transition(comp):
                continue
            it = QListWidgetItem(pack.get("name") or comp.get("name") or os.path.basename(path))
            it.setData(ROLE_REF, LIB + path)
            it.setToolTip(path)
            try:
                icon = self.pictures.get((path, size, when))
                if icon is None:
                    icon = self.pictures[(path, size, when)] = QIcon(QPixmap.fromImage(picture(comp, pack["compounds"])))
                it.setIcon(icon)
            except Exception:
                pass
            self.list.addItem(it)

    def _menu(self, ref, at):
        m = Menu(self)
        if ref:
            path = ref[len(LIB):]
            m.addAction(tr("套用到選取的接點")).triggered.connect(lambda: self.chosen.emit(ref))
            m.addAction(tr("打開來改（改的是這個專案的）")).triggered.connect(lambda: self.editRequested.emit(ref))
            m.addAction(tr("重新命名")).triggered.connect(lambda: self.renameRequested.emit(path))
            m.addSeparator()
            m.addAction(tr("刪除")).triggered.connect(lambda: self.deleteRequested.emit(path))
            m.addSeparator()
        m.addAction(tr("在檔案管理員中顯示")).triggered.connect(self.folderRequested.emit)
        m.exec(at)
