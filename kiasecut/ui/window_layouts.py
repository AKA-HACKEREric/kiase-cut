"""The main window's part for layouts (佈局): the built-in and the user's own, switched, kept and put back. One of
MainWindow's bases (main_window.py); it has no state of its own."""
import json
import os

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QInputDialog, QMessageBox

from .. import layouts
from ..i18n import tr
from . import ask as questions, inplace
from .menukeys import Menu


class LayoutsWindow:
    def layout_dir(self):
        return layouts.folder_in(self.app_root())

    def layout_keys(self):
        """The layouts of the page that is open: the built-in one and the user's (page_rules.py)."""
        return [self.page_rules.first_layout()] + [layouts.user_key(n) for n in self.page_rules.layout_names()]

    def _live_layout(self, key):
        """The panels of layout key as last left in this program, or None."""
        raw = self.settings().value("layout_live/" + key)
        if not raw:
            return None
        try:
            return layouts.unpack(json.loads(str(raw)))
        except (ValueError, TypeError):
            return None

    def keep_layout(self):
        """Remember the panels as they are now for the layout they are in (each layout keeps
        its own arrangement while switching between them, as Blender's workspaces)."""
        if self.layout_key:
            self.keep_setting("layout_live/" + self.layout_key, json.dumps(layouts.pack(self.panels.state(), self.panels.closed())))

    def start_layout(self):
        key = str(self.settings().value("layout", ""))
        self.use_layout(key if key in self.layout_keys() else layouts.builtin_key("edit"), keep=False)

    def use_layout(self, key, keep=True, fresh=False):
        """Put the panels as layout key has them: as last left (unless fresh), else as it is
        made (built in) or as its file has them (the user's)."""
        self.panels.restore_fullscreen()                 # (a maximized panel: the layout it hid is the one to keep)
        if keep:
            self.keep_layout()
        kind, _, rest = key.partition(":")
        got = None if fresh else self._live_layout(key)
        if got is None and kind == "user":
            try:
                got = layouts.read(self.layout_dir(), rest)
            except ValueError as exc:
                self.statusBar().showMessage(str(exc), 6000)
        self.panels.hints = {}
        if got is None or not self.panels.restore(*self.page_rules.layout_here(*got)):  # (straight to the kept one: arranging first moved every panel twice)
            self.panels.arrange(rest if kind == "builtin" else self.page_rules.page())
            if got is not None:
                self.statusBar().showMessage(tr("佈局「{v}」用不了，面板照預設排").format(v=layouts.title(key)), 6000)
        self.layout_key = key
        if not self.page_rules.drawing():                # (the next start opens the 剪輯 page's)
            self.keep_setting("layout", key)
        self._update_side_tabs(self.timeline.selected_clips_primary_first())
        self._fill_layout_tabs()

    def step_layout(self, d):
        keys = self.layout_keys()
        i = keys.index(self.layout_key) if self.layout_key in keys else 0
        self.use_layout(keys[(i + d) % len(keys)])

    def page_panels(self):
        """The panels of the page that is open (the 聲音 page has its own)."""
        return self.audio_page.panels if self.audio_page_open() else self.panels

    def reset_layout(self, key):
        """Layout key back as it is made (built in) or as its file has it (the user's)."""
        if self.audio_page_open():
            self.audio_page.panels.restore_fullscreen()
            self.audio_page.panels.arrange("audio")
            self.audio_page.panels.set_usable("nodes", self.audio_page.graph_shown)
            return
        self.settings().remove("layout_live/" + key)
        if key == self.layout_key:
            self.use_layout(key, keep=False, fresh=True)

    def save_layout(self):
        """The panels as they are now into the user's layout (a built-in one: into a new one)."""
        kind, _, name = (self.layout_key or "").partition(":")
        if kind != "user":
            self.save_layout_as()
            return
        self._write_layout(name)

    def save_layout_as(self):
        name, ok = QInputDialog.getText(self, tr("另存為新佈局"), tr("佈局名稱"), text=self.page_rules.free_layout_name(tr("我的佈局")))
        if not ok:
            return
        try:
            name = layouts.clean_name(name)
        except ValueError as exc:
            QMessageBox.warning(self, tr("另存為新佈局"), str(exc))
            return
        if self.page_rules.other_pages_layout(name):
            QMessageBox.warning(self, tr("另存為新佈局"), tr("「{page}」頁已經有叫「{name}」的佈局，請換一個名稱").format(
                page=tr("剪輯") if self.page_rules.drawing() else tr("製圖"), name=name))
            return
        if name in layouts.list_user(self.layout_dir()) and not questions.question(
                self, "overwrite_layout", tr("另存為新佈局"), tr("已經有叫「{name}」的佈局，要覆寫它嗎？").format(name=name)):
            return
        self.keep_layout()                               # the one left keeps its arrangement too
        self._write_layout(name)

    def _write_layout(self, name):
        try:
            path = layouts.write(self.layout_dir(), name, self.panels.state(), self.panels.closed(), self.page_rules.page())
        except OSError as exc:
            QMessageBox.warning(self, tr("儲存佈局"), tr("存不了佈局：{exc}").format(exc=exc))
            return
        key = layouts.user_key(name)
        self.settings().remove("layout_live/" + key)     # the file is now how it is
        self.layout_key = key
        if not self.page_rules.drawing():
            self.settings().setValue("layout", key)
        self._fill_layout_tabs()
        self.statusBar().showMessage(tr("已儲存佈局「{name}」：{path}").format(name=name, path=path), 5000)

    def rename_layout(self, key):
        old = key.partition(":")[2]
        i = next((k for k in range(self.layout_tabs.count()) if self.layout_tabs.tabData(k) == key), -1)
        name, ok = inplace.ask_name(self, old, (self.layout_tabs, self.layout_tabs.tabRect(i)) if i >= 0 else None)
        if not ok or name.strip() == old:
            return
        try:
            name = layouts.clean_name(name)
            layouts.rename(self.layout_dir(), old, name)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, tr("重新命名佈局"), str(exc))
            return
        new = layouts.user_key(name)
        live = self.settings().value("layout_live/" + key)
        self.settings().remove("layout_live/" + key)
        if live:
            self.settings().setValue("layout_live/" + new, live)
        if self.layout_key == key:
            self.layout_key = new
            if not self.page_rules.drawing():
                self.settings().setValue("layout", new)
        self._fill_layout_tabs()

    def delete_layout(self, key):
        name = key.partition(":")[2]
        if not questions.question(self, "delete_layout", tr("刪除佈局"), tr("刪除佈局「{name}」？\n（它的檔案會從 KiaseCut/preset/layout 移除）").format(name=name)):
            return
        try:
            layouts.remove(self.layout_dir(), name)
        except OSError as exc:
            QMessageBox.warning(self, tr("刪除佈局"), str(exc))
            return
        self.settings().remove("layout_live/" + key)
        if self.layout_key == key:
            self.use_layout(self.page_rules.first_layout(), keep=False)
        else:
            self._fill_layout_tabs()

    def reveal_layouts(self):
        where = self.layout_dir()
        os.makedirs(where, exist_ok=True)
        self.reveal_path(where)

    def _fill_layout_tabs(self):
        tabs = self.layout_tabs
        tabs.blockSignals(True)
        while tabs.count():
            tabs.removeTab(0)
        for key in self.layout_keys():
            i = tabs.addTab(layouts.title(key))
            tabs.setTabData(i, key)
            if key == self.layout_key:
                tabs.setCurrentIndex(i)
        tabs.blockSignals(False)

    def _layout_tab_switched(self, i):
        key = self.layout_tabs.tabData(i)
        if key and key != self.layout_key:
            QTimer.singleShot(0, lambda: self.use_layout(key))   # (not while the tab bar is switching)

    def _layout_actions(self, menu, key):
        user = key.startswith("user:")
        menu.addAction(tr("重設為檔案裡的排法") if user else tr("重設為預設排法"), lambda: self.reset_layout(key))
        if user:
            a = menu.addAction(tr("用目前的排法覆寫"), lambda: self._write_layout(key.partition(":")[2]))
            a.setEnabled(key == self.layout_key)
            menu.addAction(tr("重新命名…"), lambda: self.rename_layout(key))
            menu.addAction(tr("刪除…"), lambda: self.delete_layout(key))
        menu.addSeparator()
        menu.addAction(tr("另存為新佈局…"), self.save_layout_as)
        menu.addAction(tr("開啟佈局資料夾"), self.reveal_layouts)

    def _layout_tab_menu(self, pos):
        i = self.layout_tabs.tabAt(pos)
        menu = Menu(self)
        if i >= 0:
            self._layout_actions(menu, self.layout_tabs.tabData(i))
        else:
            menu.addAction(tr("另存為新佈局…"), self.save_layout_as)
            menu.addAction(tr("開啟佈局資料夾"), self.reveal_layouts)
        menu.exec(self.layout_tabs.mapToGlobal(pos))

    def _fill_layout_menu(self):
        m = self.layout_menu
        m.clear()
        keys = self.layout_keys()
        for key in keys:
            a = m.addAction(layouts.title(key), lambda k=key: k != self.layout_key and self.use_layout(k))
            a.setCheckable(True)
            a.setChecked(key == self.layout_key)
            if key.startswith("user:") and (len(m.actions()) == 1 or not keys[keys.index(key) - 1].startswith("user:")):
                m.insertSeparator(a)
        self._fill_layout_tabs()                         # (files added to the folder by hand)
