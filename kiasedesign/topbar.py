"""The top bar, Lunacy v15's: the menu (檔案 編輯 圖層 文字 檢視 說明), the home button (recent files), the document tabs
(× closes, + a new document; Ctrl+Tab / Ctrl+Shift+Tab), then on the right the preview button, 更多選項 (rulers, grid, layout
grid, slices) and the zoom % menu. The tabs look as KiaseCut's timeline tabs (its own close buttons)."""
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QHBoxLayout, QMenu, QMenuBar, QPushButton, QTabBar, QToolButton, QWidget

from kiasecut.i18n import tr

from . import uprights
from .cards import glyph_icon

ZOOMS = (50, 100, 200)


class TopBar(QWidget):
    tabChosen = Signal(int)
    tabClosed = Signal(int)
    newRequested = Signal()
    homeRequested = Signal()

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("topbar")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.setSpacing(4)
        self.menus = QMenuBar()
        self.menus.setNativeMenuBar(False)
        lay.addWidget(self.menus)
        self.home = QToolButton()
        self.home.setIcon(glyph_icon("⌂"))
        self.home.setAutoRaise(True)
        self.home.setToolTip(tr("首頁"))
        self.home.setCheckable(True)
        self.home.clicked.connect(self.homeRequested)
        lay.addWidget(self.home)
        self.tabs = QTabBar()
        self.tabs.setObjectName("timelines")              # (KiaseCut's tab look: ui/motion.py's TAB_GROUND)
        self.tabs.setTabsClosable(False)                  # (KiaseCut's own X buttons: add_tab)
        self.tabs.setMovable(True)
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.tabs.currentChanged.connect(self.tabChosen)
        self.tabs.tabCloseRequested.connect(self.tabClosed)
        lay.addWidget(self.tabs)
        plus = QToolButton()
        plus.setText("+")
        plus.setAutoRaise(True)
        plus.setToolTip(tr("新增文件（Ctrl+N）"))
        plus.clicked.connect(self.newRequested)
        self.plus = plus
        lay.addWidget(plus)
        lay.addStretch(1)
        self.preview_btn = QToolButton()
        self.preview_btn.setIcon(glyph_icon("▷"))
        self.preview_btn.setCheckable(True)
        self.preview_btn.setAutoRaise(True)
        self.preview_btn.setToolTip(tr("預覽：只看畫面，不能編輯（Esc 離開）"))
        self.preview_btn.toggled.connect(win.set_previewing)
        lay.addWidget(self.preview_btn)
        self.options = QToolButton()
        self.options.setIcon(glyph_icon("⋯"))
        self.options.setAutoRaise(True)
        self.options.setToolTip(tr("更多選項"))
        self.options.setPopupMode(QToolButton.InstantPopup)
        lay.addWidget(self.options)
        self.zoom = QToolButton()
        self.zoom.setText("100%")
        self.zoom.setAutoRaise(True)
        self.zoom.setPopupMode(QToolButton.InstantPopup)
        # (a fixed size: a new % no longer asks the window to lay itself out again, which repainted all of it - the layer
        # panel's rows, every card - each notch of the wheel, 40 ms)
        self.zoom.setFixedSize(max(64, self.zoom.fontMetrics().horizontalAdvance("25600%") + 30), self.zoom.sizeHint().height())
        lay.addWidget(self.zoom)
        self._build_menus()

    def add_tab(self, title):
        """A document's tab, with KiaseCut's close button; its index."""
        from kiasecut.ui import icons
        i = self.tabs.addTab(title)
        close = QPushButton()
        close.setObjectName("tool")
        close.setIcon(icons.icon("close"))
        close.setIconSize(QSize(12, 12))
        close.setFixedSize(18, 18)
        close.setToolTip(tr("關閉分頁"))
        close.clicked.connect(lambda _=False, b=close: self._close(b))
        self.tabs.setTabButton(i, QTabBar.RightSide, close)
        return i

    def _close(self, button):
        for i in range(self.tabs.count()):
            if self.tabs.tabButton(i, QTabBar.RightSide) is button:
                self.tabs.tabCloseRequested.emit(i)
                return

    def sync_home(self, home):
        """The home tab in front or not: its button held down, what works on a document off."""
        self.home.setChecked(home)
        for b in (self.preview_btn, self.options, self.zoom):
            b.setEnabled(not home)

    def act(self, menu, text, slot, keys=None, checkable=False, enabled=True, doc=True):
        """A menu entry; keys: a command id of prefs.COMMANDS ("design.…": its keys are the user's 快速鍵, kept in step by
        shortcuts.bind) or a key sequence. doc: it works on the document in front (off while the home tab shows)."""
        a = QAction(text, self.win)
        if isinstance(keys, str) and keys.startswith("design."):
            from kiasecut import shortcuts
            shortcuts.bind(keys, a)
            a.setShortcutContext(Qt.WindowShortcut)
        elif keys:
            a.setShortcut(QKeySequence(keys))
            a.setShortcutContext(Qt.WindowShortcut)
        a.setCheckable(checkable)
        a.setEnabled(enabled)
        a.triggered.connect(slot)
        menu.addAction(a)
        self.win.addAction(a)                   # (its key works with the menu closed)
        if doc and enabled:
            self.win.doc_actions.append(a)
        return a

    def _build_menus(self):
        w = self.win
        m = self.menus.addMenu(tr("檔案"))
        self.act(m, tr("新增"), w.new_document, "design.new", doc=False)
        self.act(m, tr("開啟…"), lambda: w.open_file(), "design.open", doc=False)
        self.recent = m.addMenu(tr("最近開啟"))
        self.recent.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        self.act(m, tr("儲存"), lambda: w.save(), "design.save")
        self.act(m, tr("另存新檔…"), lambda: w.save_as(), "design.save_as")
        self.act(m, tr("關閉分頁"), lambda: w.close_document(w.current), "design.close_tab")
        m.addSeparator()
        self.act(m, tr("偏好設定…（使用習慣、快速鍵、按鍵行為）"), w.open_settings, "design.settings", doc=False)
        m.addSeparator()
        self.act(m, tr("匯出…"), lambda: w.design.tabs.setCurrentIndex(1))
        m = self.menus.addMenu(tr("編輯"))
        self.act(m, tr("復原"), w.undo, "design.undo")
        self.act(m, tr("重做"), w.redo, "design.redo")
        m.addSeparator()
        self.act(m, tr("剪下"), lambda: w.copy_layers(cut=True), "design.cut")
        self.act(m, tr("複製"), lambda: w.copy_layers(), "design.copy")
        self.act(m, tr("貼上"), lambda: w.paste_layers(), "design.paste")
        self.act(m, tr("貼在滑鼠位置"), lambda: w.paste_layers(here=True), "design.paste_here")
        self.act(m, tr("再製"), lambda: w.layer_action("copy"), "design.duplicate")
        self.act(m, tr("刪除"), lambda: w.layer_action("delete"), "design.delete")
        m.addSeparator()
        self.act(m, tr("複製樣式"), w.copy_style, "design.copy_style")
        self.act(m, tr("貼上樣式"), w.paste_style, "design.paste_style")
        self.act(m, tr("複製頁面"), lambda: w.session.duplicate_page(), "design.duplicate_page")
        m.addSeparator()
        self.act(m, tr("全選"), w.select_all, "design.select_all")
        m = self.menus.addMenu(tr("圖層"))
        self.act(m, tr("新增畫板"), lambda: w.new_artboard((w.session.level()["width"], w.session.level()["height"])
                                                        if not w.session.on_pasteboard() else w.design.new_size), "design.new_artboard")
        self.act(m, tr("群組"), lambda: w.layer_action("group"), "design.group")
        self.act(m, tr("解散群組"), w.ungroup, "design.ungroup")
        self.act(m, tr("建立元件"), w.create_component, "design.component")
        self.act(m, tr("加入自動排版"), w.add_layout, "design.autolayout")
        m.addSeparator()
        self.act(m, tr("移到最上層"), lambda: w.to_end(True), "design.front")
        self.act(m, tr("上移一層"), lambda: w.layer_action("up"), "design.up")
        self.act(m, tr("下移一層"), lambda: w.layer_action("down"), "design.down")
        self.act(m, tr("移到最下層"), lambda: w.to_end(False), "design.back")
        m.addSeparator()
        self.act(m, tr("隱藏 / 顯示"), lambda: w.toggle_layers("hidden"), "design.hide")
        self.act(m, tr("鎖定 / 解鎖"), lambda: w.toggle_layers("locked"), "design.lock")
        self.act(m, tr("重新命名"), w.rename_selected, "design.rename")
        m.addSeparator()
        sub = m.addMenu(tr("對齊"))
        from .props import ALIGN_H, ALIGN_V
        for how, name in ALIGN_H + ALIGN_V:
            self.act(sub, tr(name), lambda _=False, h=how: w.align(h), "design.align." + how)
        sub.addSeparator()
        self.act(sub, tr("水平平均分佈"), lambda: w.distribute("x"), "design.distribute.h")
        self.act(sub, tr("垂直平均分佈"), lambda: w.distribute("y"), "design.distribute.v")
        sub = m.addMenu(tr("布林運算"))
        from kiasecut.ui import pentool

        from .cards import drawn_icon
        for name, op in pentool.OPS:
            a = self.act(sub, tr(name), lambda _=False, op=op, name=name: w.boolean(op, name), "design.bool." + op)
            a.setIcon(drawn_icon("bool_" + op, ink=sub.palette().text().color().name()))
        sub = m.addMenu(tr("複製為"))
        self.act(sub, "CSS", lambda: w.copy_as("css"), "design.copy_css")
        self.act(sub, "SVG", lambda: w.copy_as("svg"), "design.copy_svg")
        a = self.act(m, tr("扁平化"), w.flatten, "design.flatten")
        a.setIcon(drawn_icon("flatten", ink=m.palette().text().color().name()))
        uprights.add_to(m, self, w)
        m = self.menus.addMenu(tr("文字"))
        self.act(m, tr("加入文字"), w.add_text)
        m = self.menus.addMenu(tr("檢視"))
        self.zoom_menu(m)
        m.addSeparator()
        self.pixel_grid = self.act(m, tr("像素格線"), w.set_pixel_grid, checkable=True, doc=False)
        self.pixel_grid.setChecked(w.pixel_grid_on())
        m = self.menus.addMenu(tr("說明"))
        self.act(m, tr("關於 KiaseDesign（實驗：見 WALLS.md）"), lambda: None, enabled=False)
        # 更多選項
        o = QMenu(self.options)
        self.rulers = self.act(o, tr("尺規"), lambda on: w.set_view("rulers", on), "design.rulers", checkable=True)
        self.grid = self.act(o, tr("格線"), lambda on: w.set_view("grid", on), "design.grid", checkable=True)
        self.layout_grids = self.act(o, tr("版面格線"), w.set_layout_grids, "design.layout_grids", checkable=True, doc=False)
        self.layout_grids.setChecked(w.layout_grids_on())
        self.slices = self.act(o, tr("切圖"), w.set_slices_shown, checkable=True, doc=False)
        self.slices.setChecked(w.slices_on())
        self.options.setMenu(o)
        z = QMenu(self.zoom)
        self.zoom_menu(z, keys=False)
        self.zoom.setMenu(z)

    def _fill_recent(self):
        """最近開啟: the recent files that are still there (prefs.recent), the latest first."""
        import os

        from . import prefs
        self.recent.clear()
        for path in prefs.recent():
            if os.path.isfile(path):
                self.recent.addAction(os.path.basename(path), lambda p=path: self.win.open_file(p)).setToolTip(path)
        self.recent.setEnabled(True)

    def zoom_menu(self, m, keys=True):
        """The zoom entries (the same actions in the 檢視 menu and the zoom % button's)."""
        if getattr(self, "zoom_actions", None) is None:
            w = self.win
            holder = QMenu(self)
            acts = []
            for p in ZOOMS:
                acts.append(self.act(holder, f"{p}%", lambda _=False, p=p: w.zoom_percent(p), "design.zoom100" if p == 100 else None))
            acts.append(None)
            acts.append(self.act(holder, tr("放大"), lambda: w.zoom_by(1.25), "design.zoom_in"))
            acts.append(self.act(holder, tr("縮小"), lambda: w.zoom_by(0.8), "design.zoom_out"))
            acts.append(None)
            acts.append(self.act(holder, tr("全部顯示"), w.fit_all, "design.fit_all"))
            acts.append(self.act(holder, tr("顯示選取"), w.fit_selection, "design.fit_selection"))
            acts.append(self.act(holder, tr("符合寬度"), lambda: w.fit_side("w"), "design.fit_width"))
            acts.append(self.act(holder, tr("符合高度"), lambda: w.fit_side("h"), "design.fit_height"))
            acts.append(None)
            self.right_pan = self.act(holder, tr("右鍵平移"), lambda on: setattr(w.nav, "right_pan", on), checkable=True, doc=False)
            self.right_pan.setChecked(w.nav.right_pan)
            self.wheel_zoom = self.act(holder, tr("滾輪縮放"), lambda on: setattr(w.nav, "wheel_zoom", on), checkable=True, doc=False)
            self.wheel_zoom.setChecked(w.nav.wheel_zoom)
            acts += [self.right_pan, self.wheel_zoom]
            self.zoom_actions = acts
        for a in self.zoom_actions:
            m.addSeparator() if a is None else m.addAction(a)

    def sizeHint(self):
        return QSize(800, 34)
