"""The user's Library panel: one tab for each kind of thing (videos, images, sounds, filters,
text styles, compounds), each a tree of the folders and files of that part of the Library folder."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTabWidget, QVBoxLayout, QWidget

from .. import userlib
from ..i18n import N_, tr
from .browsers import ElidedLabel
from .library import LibraryPanel

IMPORT_LABELS = {"videos": N_("加入影片"), "images": N_("加入圖片"), "sounds": N_("加入音效"), "filters": N_("加入檔案"),
                 "textstyles": N_("加入檔案"), "compounds": N_("加入檔案"), "presets": N_("加入檔案"), "soundpresets": N_("加入檔案"), "shapes": N_("加入檔案")}


class UserLibraryPanel(QWidget):
    settingsRequested = Signal()
    newFilterRequested = Signal(object)         # folder id or None
    saveStyleRequested = Signal(object)         # folder id or None
    savePresetRequested = Signal(object)        # folder id or None: the selected clip's effects as a 效果預設
    saveCompoundRequested = Signal(object)      # folder id or None
    saveShapeRequested = Signal(object)         # folder id or None: the selected path clip
    docRequested = Signal()
    checkRequested = Signal()
    saveSoundRequested = Signal()               # the selected clip's sound effects as a 聲音效果預設

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        head.setContentsMargins(6, 4, 4, 0)
        self.head = ElidedLabel()
        self.head.setStyleSheet("color: #9a9aa0;")
        gear = QPushButton(tr("設定…"))
        gear.setToolTip(tr("Library 的位置和其他設定"))
        gear.clicked.connect(self.settingsRequested)
        head.addWidget(self.head, 1)
        head.addWidget(gear)
        lay.addLayout(head)
        self.tabs = QTabWidget()
        self.tabs.setTabPosition(QTabWidget.North)
        self.tabs.tabBar().setUsesScrollButtons(False)
        self.tabs.tabBar().setExpanding(True)
        self.panels = {}
        for key, title in userlib.CATEGORIES:
            panel = LibraryPanel(import_label=IMPORT_LABELS[key], view_key="library_" + key)
            panel.head.hide()
            self.panels[key] = panel
            self.tabs.addTab(panel, tr(title, "library"))
        # things only some categories have
        f = self.panels["filters"]
        b = QPushButton(tr("新增效果檔"))
        b.setToolTip(tr("用範本建立一個新的 .glsl 效果檔"))
        b.clicked.connect(lambda: self.newFilterRequested.emit(f.current_folder()))
        f.bar2.addWidget(b)
        for text, tip, sig in ((tr("說明"), tr("效果的寫法、參數與範例"), self.docRequested),
                               (tr("檢查"), tr("編譯所有效果，列出有錯的"), self.checkRequested)):
            x = QPushButton(text)
            x.setToolTip(tip)
            x.clicked.connect(sig)
            f.bar2.addWidget(x)
        t = self.panels["textstyles"]
        b = QPushButton(tr("存目前文字"))
        b.setToolTip(tr("把選取的文字片段的字體、顏色等存成樣式"))
        b.clicked.connect(lambda: self.saveStyleRequested.emit(t.current_folder()))
        t.bar2.addWidget(b)
        k = self.panels["compounds"]
        b = QPushButton(tr("存選取的複合片段"))
        b.setToolTip(tr("把時間軸上選取的複合片段（連同它用到的東西）存進 Library，在任何專案都能用：\n"
                     "拖到時間軸上，或在「複合片段」分頁按右鍵 > 存到 Library"))
        b.clicked.connect(lambda: self.saveCompoundRequested.emit(k.current_folder()))
        k.bar2.addWidget(b)
        sh = self.panels["shapes"]
        b = QPushButton(tr("存選取的路徑"))
        b.setToolTip(tr("把時間軸上選取的路徑片段（鋼筆畫的曲線或線）存進 Library，在任何專案都能用"))
        b.clicked.connect(lambda: self.saveShapeRequested.emit(sh.current_folder()))
        sh.bar2.addWidget(b)
        f = self.panels["presets"]
        b = QPushButton(tr("存選取片段的效果"))
        b.setToolTip(tr("把時間軸上選取的片段身上所有的效果（設定、關鍵幀、範圍都一起）存成一個預設；\n"
                     "之後拖到片段上、按兩下或按右鍵就能一次套用"))
        b.clicked.connect(lambda: self.savePresetRequested.emit(f.current_folder()))
        f.bar2.addWidget(b)
        b = QPushButton(tr("存選取片段的聲音效果"))
        b.setToolTip(tr("把選取的聲音片段的效果鏈存成一個預設；之後拖到有聲音的片段上、按兩下或按右鍵套用"))
        b.clicked.connect(self.saveSoundRequested)
        self.panels["soundpresets"].bar2.addWidget(b)
        lay.addWidget(self.tabs, 1)
        self.setMinimumWidth(260)

    def set_root(self, root):
        self.head.set_full(tr("Library：{root}").format(root=root), root)

    def show_category(self, key):
        self.tabs.setCurrentWidget(self.panels[key])

    def current_key(self):
        w = self.tabs.currentWidget()
        return next((k for k, p in self.panels.items() if p is w), None)
