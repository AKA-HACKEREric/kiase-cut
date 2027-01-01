"""The main window's part for the settings: the folders, the caches and the 設定 window. One of MainWindow's bases
(main_window.py); it has no state of its own."""
import os
import sys

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QMessageBox

from .. import androidfs, cachelimit, library, recovery, userlib, winjob, workspace
from ..i18n import tr
from . import ask as questions


class SettingsWindow:
    def documents_dir(self):
        if sys.platform == "android" and androidfs.documents():          # (the shared Documents folder, where the user can find projects)
            return androidfs.documents()
        return QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or os.path.expanduser("~")

    def app_root(self):
        """設定 > 根資料夾: where the Library, new projects, autosaves, layouts and tools go unless
        set apart (Documents/KiaseCut to start with)."""
        s = self.settings().value("root_dir")
        return library.norm(str(s)) if s else os.path.join(self.documents_dir(), userlib.APP_FOLDER).replace("\\", "/")

    def autosave_folder(self):
        s = self.settings().value("autosave_dir")
        return library.norm(str(s)) if s else recovery.folder_in(self.app_root())

    def default_library_root(self):
        return os.path.join(self.app_root(), "Library").replace("\\", "/")

    def library_root(self):
        s = self.settings().value("library_dir")
        return library.norm(str(s)) if s else self.default_library_root()

    def default_cache_base(self):
        """Where project caches go by default (設定 > 緩存位置 > 預設): the user's cache folder."""
        base = QStandardPaths.writableLocation(QStandardPaths.GenericCacheLocation)   # (~/.cache, AppData/Local/cache)
        return os.path.join(base, "KiaseCut", "projects").replace("\\", "/")

    def cache_mode(self):
        m = str(self.settings().value("cache_mode", workspace.CACHE_DEFAULT))
        return m if m in workspace.CACHE_MODES else workspace.CACHE_DEFAULT

    def cache_custom(self):
        d = self.settings().value("cache_custom_dir")
        return library.norm(str(d)) if d else ""

    def cache_base_of(self, mode, custom):
        """The folder project caches go in for a 緩存位置 choice; None: in the project (Cache/)."""
        if mode == workspace.CACHE_PROJECT:
            return None
        return custom if mode == workspace.CACHE_CUSTOM and custom else self.default_cache_base()

    def set_cache_base(self, base):
        """Cache in a new place from now on (what was cached stays where it was)."""
        if base == self.cache_base:
            return
        self.cache_base = base
        if self.proj is not None:
            if self.timeline.peaks is not None:
                self.timeline.peaks.dir = os.path.join(self.cache_dir(), "peaks")
            self.rebuild()                            # the player's sound cache follows

    def project_cache_dirs(self):
        """Every folder the open project's cache can be in (in the project, in the default place, in the folder
        picked in 設定)."""
        if not self.root:
            return [self.cache_dir()]
        return workspace.cache_dirs(self.root, workspace.cache_id(self.proj, self.root),
                                    [self.default_cache_base(), self.cache_custom()])

    def open_cache_folder(self):
        """Show the folder the project's cache goes into now."""
        if self.proj is None:
            return
        where = self.cache_dir()
        os.makedirs(where, exist_ok=True)
        self.reveal_path(where)

    def clear_project_cache(self):
        """Delete the open project's cache wherever it is (in the project, in the default place,
        in the folder picked in 設定): it is made again when needed."""
        if self.proj is None:
            return
        dirs = self.project_cache_dirs()
        size = sum(workspace.folder_size(d) for d in dirs if os.path.isdir(d))
        if not size:
            self.statusBar().showMessage(tr("這個專案沒有緩存"), 4000)
            return
        if not questions.question(self, "clear_cache", tr("清除專案緩存"),
                            tr("要刪除這個專案的緩存（{v}）嗎？\n波形、聲音、文字和遮罩的圖片、代理圖片會在需要時重新產生，素材和專案不受影響。").format(v=workspace.show_size(size))):
            return
        freed = workspace.clear_cache(dirs)
        self.status.folder_changed()
        self.statusBar().showMessage(tr("已清除專案緩存（{v}）").format(v=workspace.show_size(freed)), 4000)

    def autosave_min(self):
        try:
            return max(1, int(self.settings().value("autosave_min", 5)))
        except (TypeError, ValueError):
            return 5

    def autosave_limit(self):
        """How many autosave files are kept."""
        try:
            return max(1, int(self.settings().value("autosave_limit", recovery.LIMIT)))
        except (TypeError, ValueError):
            return recovery.LIMIT

    def ram_cache_settings(self):
        """RAM 預覽快取 as 設定 has it: {ram_cache, ram_idle, ram_share (%), disk_cache}."""
        s = self.settings()
        on = lambda k, default=True: str(s.value(k, default)).lower() not in ("false", "0")
        try:
            share = min(75, max(5, int(s.value("ram_share", 25))))
        except (TypeError, ValueError):
            share = 25
        return {"ram_cache": on("ram_cache"), "ram_idle": on("ram_idle"), "ram_share": share,
                "disk_cache": on("disk_cache", sys.platform != "android")}

    def cache_limit_gb(self):
        """設定 > 緩存大小上限 in GB (0: none)."""
        try:
            return min(9999, max(0, int(self.settings().value("cache_limit", cachelimit.DEFAULT_GB))))
        except (TypeError, ValueError):
            return cachelimit.DEFAULT_GB

    def apply_cache_limit(self):
        cachelimit.limit_bytes = self.cache_limit_gb() << 30
        cachelimit.say = lambda text: self.taskCall.emit(lambda t: self.statusBar().showMessage(t, 15000), text)
        cachelimit.maybe_trim(self.cache_dir(), force=True)

    def apply_ram_cache(self):
        v = self.ram_cache_settings()
        self.player.worker.set_cache(v["ram_cache"], v["ram_idle"], v["ram_share"] / 100, v["disk_cache"])

    def default_export_dir(self):
        """設定 > 匯出預設位置 ("" = each project's Exports folder)."""
        return str(self.settings().value("export_dir") or "")

    def snap_default(self):
        return str(self.settings().value("snap_default", True)).lower() not in ("false", "0")

    def restart_for_scale(self):
        """界面縮放 only takes hold as the program starts: offer to start it again now, with the project that is open."""
        if self.tasks:
            QMessageBox.information(self, tr("界面縮放"), tr("有工作正在進行（匯出、載入…），所以沒有重新開啟。\n"
                                    "新的縮放比例下次開啟程式時生效。"))
            return
        ans = QMessageBox.question(self, tr("界面縮放"), tr("要現在重新開啟程式，讓新的縮放比例生效嗎？\n"
                                   "（未儲存的修改會先問你要不要儲存，開著的專案會再開起來。）"))
        if ans != QMessageBox.Yes:
            return
        if self.dirty:
            if not self.maybe_save():
                return
            self.dirty = False                           # (the answer was 不儲存: closing is not asked again)
        args = ["-m", "kiasecut"] + ([self.path] if self.path and os.path.exists(self.path) else [])
        self.close()
        if self.closing:                                 # (closed: the new program starts when this one is gone)
            winjob.start_detached(sys.executable, args)
