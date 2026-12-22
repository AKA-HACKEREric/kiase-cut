"""The browser panels by kind (問17, 2026-11-24): 素材, 基礎物件, VFX and 複合片段 each show their things from wherever they
come from - 本專案 (this project's), 我的 Library (the user's own folder, every project's) and 內建 (KiaseCut's) - picked
with the row of buttons at the top. A kind that has nothing from one of the three has no button for it. The source picked
last is remembered per panel. The pages themselves are the panels there were before (library.LibraryPanel, assets_panel,
vfx_panel, vfxnodes, compounds and the Library's category trees); `mine_page` puts the Library's path and its 設定… above
the user's own ones, with tabs when a kind has several of the Library's categories (videos, images, sounds)."""
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QStackedWidget, QTabWidget, QVBoxLayout,
                               QWidget)
from ..i18n import N_, tr
from .segtabs import SegTabs

SOURCES = (("project", N_("本專案")), ("mine", N_("我的 Library")), ("builtin", N_("內建")))


class SourceBrowser(QWidget):
    """One kind of thing; pages {source: widget} for the sources it has."""
    sourceChanged = Signal(str)

    def __init__(self, key, pages, store=None, default=None, parent=None):
        super().__init__(parent)
        self.key, self.store = key, store              # store: (get(name, default), set(name, value)) to remember the source
        self.pages = {s: pages[s] for s, _t in SOURCES if s in pages}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        row = QHBoxLayout()
        row.setContentsMargins(6, 4, 6, 4)
        tips = {"project": tr("這個專案裡的"), "mine": tr("你自己的 Library：每個專案都能用"), "builtin": tr("KiaseCut 本身帶的")}
        self.seg = SegTabs([(s, tr(title)) for s, title in SOURCES if s in self.pages])
        self.seg.setToolTip(" / ".join(tips[s] for s in self.pages))
        self.seg.changed.connect(self.set_source)
        self.buttons = self.seg.buttons                 # (the buttons of the sources, by source)
        row.addWidget(self.seg)
        self.row = QWidget()
        self.row.setLayout(row)
        lay.addWidget(self.row)                         # (first: shown without a parent it was a window of its own, 180 ms at start on Windows)
        self.row.setVisible(len(self.pages) > 1)
        self.stack = QStackedWidget()
        for w in self.pages.values():
            self.stack.addWidget(w)
        lay.addWidget(self.stack, 1)
        first = default if default in self.pages else next(iter(self.pages))
        saved = store[0]("browser_source/" + key, first) if store else first
        self.set_source(saved if saved in self.pages else first, remember=False)

    def source(self):
        return next((s for s, w in self.pages.items() if w is self.stack.currentWidget()), None)

    def set_source(self, source, remember=True):
        if source not in self.pages:
            return
        self.stack.setCurrentWidget(self.pages[source])
        self.seg.set_current(source)
        if remember and self.store:
            self.store[1]("browser_source/" + self.key, source)
        self.sourceChanged.emit(source)


class LazyPage(QWidget):
    """A page made the first time it is shown, or asked for with get(): the built-in VFX and 素材 pages take ~0.5 s to
    make (every filter's and shape's item and picture), and most starts never show them."""

    def __init__(self, make, parent=None):
        super().__init__(parent)
        self._make, self.widget = make, None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

    def get(self):
        if self.widget is None:
            self.widget = self._make()
            self.layout().addWidget(self.widget)
        return self.widget

    def showEvent(self, e):
        self.get()
        super().showEvent(e)


class ElidedLabel(QLabel):
    """A one-line label that shortens its text with … in the middle when it does not fit; the whole text is its tooltip."""

    def __init__(self, parent=None):
        super().__init__("", parent)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def set_full(self, text, tip=None):
        self._full = text
        self.setToolTip(tip if tip is not None else text)
        self.update()

    def text(self):
        return self._full

    def minimumSizeHint(self):
        return QSize(20, super().minimumSizeHint().height())

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(self.rect(), Qt.AlignLeft | Qt.AlignVCenter, self.fontMetrics().elidedText(self._full, Qt.ElideMiddle, self.width()))


class MinePage(QWidget):
    """The user's own things of a kind: the Library's path and 設定… above them; tabs when there are several categories."""

    def __init__(self, panels, settings_cb, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        head.setContentsMargins(6, 2, 4, 0)
        self.head = ElidedLabel()
        self.head.setStyleSheet("color: #9a9aa0;")
        gear = QPushButton(tr("設定…"))
        gear.setToolTip(tr("Library 的位置和其他設定"))
        gear.clicked.connect(settings_cb)
        head.addWidget(self.head, 1)
        head.addWidget(gear)
        lay.addLayout(head)
        self.panels = dict(panels)                     # {category key: (title, panel)}
        if len(self.panels) == 1:
            self.tabs = None
            only = next(iter(self.panels.values()))[1]
            lay.addWidget(only, 1)
            only.show()                                # (it came from a tab of the old Library panel, which hid it)
        else:
            self.tabs = QTabWidget()
            self.tabs.tabBar().setUsesScrollButtons(False)
            self.tabs.tabBar().setExpanding(True)
            for _key, (title, panel) in self.panels.items():
                self.tabs.addTab(panel, title)
            lay.addWidget(self.tabs, 1)

    def set_root(self, root):
        self.head.set_full(tr("Library：{root}").format(root=root), root)

    def show_category(self, key):
        if self.tabs is not None and key in self.panels:
            self.tabs.setCurrentWidget(self.panels[key][1])


# where each of the Library's categories is shown: (browser key, its order there)
CATEGORY_BROWSER = {"videos": "library", "images": "library", "sounds": "library", "soundpresets": "library", "textstyles": "assets",
                    "filters": "vfx", "presets": "vfx", "compounds": "compounds", "shapes": "assets"}
