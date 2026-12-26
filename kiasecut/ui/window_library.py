"""The main window's part for the user's Library (userlib.py): its folder read and watched, and its files added, renamed,
moved, deleted and used. One of MainWindow's bases (main_window.py); it has no state of its own."""
import os
import shutil
import subprocess
import sys

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox, QProgressDialog

from .. import edit, fx, library, project, userlib
from ..i18n import N_, tr
from . import ask as questions, inplace, missing_folder
from .browsers import CATEGORY_BROWSER as BROWSER_OF


class LibraryWindow:
    def show_library_category(self, key):
        """Show the user's Library things of category key (videos, filters ...): the browser panel of their kind, on 我的 Library."""
        where = BROWSER_OF.get(key)
        if where is None:
            return
        self.panels.show(where)
        self.browsers[where].set_source("mine")
        self.mine_pages[where].show_category(key)

    def change_library_root(self, new, copy):
        old = self.ulib.root if self.ulib else None
        if copy and old and library.within(new, old):
            QMessageBox.warning(self, "Library", tr("新的位置不能放在目前的 Library 資料夾裡面。"))
            return
        prog = None
        if copy and old and os.path.isdir(old):
            prog = QProgressDialog(tr("複製 Library…"), None, 0, 0, self)
            prog.setWindowModality(Qt.WindowModal)
            prog.setMinimumDuration(0)

        def work(_progress):
            if prog is not None:
                shutil.copytree(old, new, copy_function=library.copy_whole, dirs_exist_ok=True)

        self.library_moving = new                        # (a second 套用 while it copies does not start it again)

        def done(_r):
            self.library_moving = None
            if prog is not None:
                prog.close()
            self.settings().setValue("library_dir", new)
            was = self.ulib.root if self.ulib else None
            if not self.apply_library_root(new):
                return
            new_ = self.ulib.root                  # (the folder 選擇其他目錄… chose, if the one asked for was not there)
            if was and self.proj:                  # clips that use Library files follow it
                library.retarget(self.proj, was, new_, True)
                self.paths_changed([(was, new_, True)], "變更 Library 位置")
            self.statusBar().showMessage(tr("Library 已改為 {new}").format(new=new_), 5000)

        def failed(msg):
            self.library_moving = None
            if prog is not None:
                prog.close()
            QMessageBox.critical(self, tr("無法複製 Library"), msg)

        self.run_task(tr("複製 Library"), work, done, failed)

    # -- the user's Library -----------------------------------------------------------------------
    def apply_library_root(self, root):
        def attempt(folder):
            os.makedirs(folder, exist_ok=True)
            userlib.ensure_layout(folder)

        root = missing_folder.settle(self, "Library", library.norm(root), attempt)
        if root is None:
            return False
        if root != library.norm(self.library_root()):        # (another folder chosen: it becomes the Library)
            self.settings().setValue("library_dir", root)
        project.LIBRARY_ROOT = root
        self.ulib = userlib.UserLibrary(root)
        self.ul_prober = userlib.Prober(root)
        self.ulpanel.set_root(root)
        for page in self.mine_pages.values():
            page.set_root(root)
        os.makedirs(userlib.transitions_dir(root), exist_ok=True)
        if self.library_transitions_page.widget is not None:
            self.library_transitions_page.widget.set_root(root)
        for key, _ in userlib.CATEGORIES:
            self.ulpanel.panels[key].set_library(self.ulib.lib(key))
        self.refresh_user_filters()
        self.watch_userlib()
        self.request_ul_sync(0)
        return True

    def watch_userlib(self):
        old = self.ul_watcher.directories()
        if old:
            self.ul_watcher.removePaths(old)
        if self.ulib and os.path.isdir(self.ulib.root):
            root = self.ulib.root
            dirs = [d for d, _, _ in os.walk(root) if not any(p.startswith(".") for p in d[len(root):].split(os.sep))]
            self.ul_watcher.addPaths(dirs)

    def request_ul_sync(self, delay=500):
        if self.ulib:
            self.ul_timer.start(delay)

    def sync_userlib(self):
        """Read the Library folder (off the UI thread) and make the panel match it."""
        if not self.ulib:
            return
        if self.ul_busy:
            self.request_ul_sync(300)
            return
        self.ul_busy, ulib, epoch, prober = True, self.ulib, self.ul_epoch, self.ul_prober
        known = {key: library.known_paths(ulib.proj(key)) for key, _ in userlib.CATEGORIES}

        def work(_p):
            return {key: ulib.scan(key, prober, known[key]) for key, _ in userlib.CATEGORIES}

        def done(res):
            self.ul_busy = False
            if self.ulib is not ulib:
                return
            if epoch != self.ul_epoch:                    # one of our own file operations came in between
                self.request_ul_sync(100)
                return
            for key, r in res.items():
                if ulib.apply(key, r):
                    self.ulpanel.panels[key].set_library(ulib.lib(key))
                    if key == "soundpresets":
                        self.refresh_sound_presets()
            self.refresh_user_filters()
            self.watch_userlib()

        def failed(msg):
            self.ul_busy = False
            self.statusBar().showMessage(tr("整理 Library 失敗：{msg}").format(msg=msg), 6000)

        self.run_task(tr("整理 Library"), work, done, failed)

    def refresh_user_filters(self):
        if not self.ulib:
            return
        mine = []
        for it in sorted(self.ulib.lib("filters")["items"], key=lambda i: i["name"].lower()):
            mine.append((fx.get(it["path"]).name or it["name"], it["path"]))
        self.effects.set_user_filters(mine)
        self.effects.set_path_presets(self.path_presets())
        self.nodes.set_user_filters(mine)
        self._user_filters = mine
        if self.vfx_page.widget is not None:
            self.vfx.set_user_filters(mine)
        if self.prewarm is not None:
            self.prewarm.user_filters([path for _name, path in mine])

    def ul_item(self, key, ident):
        return next((it for it in self.ulib.lib(key)["items"] if it["id"] == ident), None)

    def ul_do(self, key, fn, label):
        """A file operation in the Library: done on the disk at once (not part of undo)."""
        try:
            result = fn()
        except (edit.EditError, OSError, shutil.Error) as exc:
            QMessageBox.warning(self, label, str(exc))
            return False, None
        finally:
            self.ul_epoch += 1
            self.ulpanel.panels[key].set_library(self.ulib.lib(key))
            if key == "soundpresets":
                self.refresh_sound_presets()
            self.refresh_user_filters()
            self.watch_userlib()
        return True, result

    def ul_paths_changed(self, pairs, label):
        """Library files were renamed / moved: clips that use them follow."""
        if not pairs:
            return
        if self.proj:
            for old, new, is_dir in pairs:
                library.retarget(self.proj, old, new, is_dir)
            self.paths_changed(pairs, label)
        self.request_ul_sync(300)

    def ul_new_folder(self, key, parent):
        name, ok = QInputDialog.getText(self, tr("新資料夾"), tr("名稱"), text=tr("新資料夾"))
        if ok:
            self.ul_do(key, lambda: library.make_folder(self.ulib.proj(key), self.ulib.mirror(key), name, parent), "新資料夾")

    def ul_rename(self, key, ident):
        proj = self.ulib.proj(key)
        target = library.folder(proj, ident) if ident.startswith("f") else library.item(proj, ident)
        name, ok = inplace.ask_name(self, target["name"])
        if ok:
            _ok, pairs = self.ul_do(key, lambda: library.rename_on_disk(proj, self.ulib.mirror(key), ident, name), "重新命名")
            self.ul_paths_changed(pairs, "重新命名 Library 檔案")

    def ul_move(self, key, ident, to_folder):
        proj = self.ulib.proj(key)
        _ok, pairs = self.ul_do(key, lambda: library.move_on_disk(proj, self.ulib.mirror(key), ident, to_folder), "移動")
        self.ul_paths_changed(pairs, "移動 Library 檔案")

    def ul_delete(self, key, idents):
        proj = self.ulib.proj(key)
        folders = any(i.startswith("f") for i in idents)
        what = tr("資料夾和裡面所有的檔案") if folders else tr("檔案")
        gone = set()
        for ident in idents:
            if ident.startswith("f"):
                gone |= {it["path"] for it in library.lib(proj)["items"] if it.get("folder") in library.descendants(proj, ident)}
            else:
                gone.add(library.item(proj, ident)["path"])
        used = 0
        if self.proj:
            for c in project.all_clips(self.proj):
                used += bool(c.get("media") and c["media"]["path"] in gone)
                used += sum(1 for e in c.get("effects") or [] if e["filter"] in gone)
        note = tr("\n\n目前的專案有 {used} 個地方用到，刪除後它們會找不到檔案。").format(used=used) if used else ""
        text = tr("要刪除這個{what}嗎？").format(what=what) if len(idents) == 1 else tr("要刪除這 {n} 個項目（{what}）嗎？").format(n=len(idents), what=what)
        if not questions.question(self, "delete_library", tr("刪除"), tr("{text}它們會被移到資源回收筒。\n（Library 是所有專案共用的）{note}").format(text=text, note=note)):
            return

        def run():
            for ident in idents:
                library.delete_on_disk(proj, self.ulib.mirror(key), ident, self.trash)
        ok, _ = self.ul_do(key, run, "刪除")
        if ok:
            if self.proj:
                self.after_edit("刪除 Library 檔案")
            self.request_ul_sync(300)

    def ul_reveal(self, key, ident):
        target = self.ulib.mirror(key)
        select = False
        if ident:
            proj = self.ulib.proj(key)
            if ident.startswith("f"):
                target = library.folder_dir(proj, self.ulib.mirror(key), ident)
            else:
                target, select = library.item(proj, ident)["path"], True
        self.reveal_path(target, select)

    def reveal_path(self, target, select=True):
        """Show a file in the file manager (a folder: open it)."""
        if not os.path.exists(target):
            return
        if os.path.isdir(target):
            QDesktopServices.openUrl(QUrl.fromLocalFile(target))
        elif select and sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", target.replace("/", "\\")])
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(target)))

    IMPORT_FILTERS = {
        "videos": N_("影片 (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.flv *.wmv *.ts *.mts)"),
        "images": N_("圖片 (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff *.svg)"),
        "sounds": N_("音效 (*.mp3 *.wav *.m4a *.aac *.flac *.ogg *.opus *.wma)"),
        "filters": N_("GLSL 效果 (*.glsl)"), "textstyles": N_("文字樣式 (*.json)"), "compounds": N_("複合片段 (*.kccomp)"),
        "presets": N_("效果預設 (*.kcfx)"), "soundpresets": N_("聲音效果預設 (*.kcsfx)"), "shapes": N_("向量圖形 (*.kcpath)")}

    def ul_import(self, key, folder):
        files, _ = QFileDialog.getOpenFileNames(self, tr("加入 Library"), "", self.IMPORT_FILTERS[key] + ";;All files (*)")
        if files:
            self.ul_add_files(key, files, folder)

    def ul_drop(self, key, paths, folder):
        self.ul_add_files(key, userlib.expand(paths), folder)

    def ul_add_files(self, key, files, folder):
        """Copy files into the Library (sorted into their own category; into `folder` of the open
        tab's category). Files that are already in the Library stay where they are."""
        todo = {}
        for f in files:
            cat = userlib.category_for(f, prefer=key)
            if cat is not None and not userlib.inside(f, self.ulib.root):
                todo.setdefault(cat, []).append(f)
        if not todo:
            self.statusBar().showMessage(tr("沒有可以加入的檔案（或它們已經在 Library 裡了）"), 4000)
            return
        ulib = self.ulib
        dests = {cat: library.folder_dir(ulib.proj(cat), ulib.mirror(cat), folder if cat == key else None)
                 for cat in todo}

        def work(progress):
            n = sum(len(v) for v in todo.values())
            done = 0
            for cat, fs in todo.items():
                library.import_copy(ulib.mirror(cat), fs, dests[cat])
                done += len(fs)
                progress(done / n)
            return True

        def done(_r):
            self.ul_epoch += 1
            self.request_ul_sync(0)
            self.show_library_category(key if key in todo else next(iter(todo)))
            self.statusBar().showMessage(tr("已加入 {v} 個檔案到 Library").format(v=sum(len(v) for v in todo.values())), 4000)

        self.run_task(tr("加入 Library"), work, done, lambda m: QMessageBox.critical(self, tr("加入失敗"), m),
                      lambda p: self.statusBar().showMessage(tr("複製中… {v}%").format(v=int(p * 100))))

    def ul_use_files(self, files, place):
        """Files that are in the Library are used where they are: onto the timeline when
        dropped there (place = (track id, start us, across)), else just shown in the Library."""
        items = []
        for f in files:
            it = self.ulib.item_for_path(f)
            if it["kind"] in ("image", "video", "audio"):
                items.append(it)
        if not items:
            return
        cat = userlib.category_of(items[0]["path"], self.ulib.root)
        if cat in dict(userlib.CATEGORIES):
            self.show_library_category(cat)
        if place is None:
            self.statusBar().showMessage(tr("{n} 個檔案已經在 Library 裡，不需要複製到專案").format(n=len(items)), 5000)
            return
        track_id, start, across = place
        self._select_new(self.apply_root("加入 Library 素材", lambda root: library.place_items(
            self.container(root), items, track_id or None, start, across), select=lambda cs: cs[-1]["id"]))

    def ul_menu(self, key, menu, ident):
        if not ident or ident.startswith("f"):
            return
        it = self.ul_item(key, ident)
        if it is None:
            return
        if key == "filters":
            menu.addAction(tr("放成效果片段（播放頭位置）"), lambda: self.add_filter_clip(it["path"]))
            menu.addAction(tr("套用到選取的片段"), lambda: self.apply_filter_to_selected(it["path"]))
            menu.addAction(tr("用編輯器開啟（改完存檔就會更新）"), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(it["path"])))
        elif key == "compounds":
            menu.addAction(tr("放到播放頭"), lambda: self.place_library_compound(it["path"], "", self.edge_us()))
        elif key == "presets":
            menu.addAction(tr("套用到選取的片段"), lambda: self.use_effect_preset(it["path"], "", None, clip_ids=True))
            menu.addAction(tr("放成效果片段（播放頭位置）"), lambda: self.use_effect_preset(it["path"], "", self.edge_us(),
                                                                                  clip_ids=False))
        elif key == "soundpresets":
            menu.addAction(tr("套用到選取的片段"), lambda: self.use_sound_preset(it["path"]))
        elif key == "shapes":
            menu.addAction(tr("放到播放頭"), lambda: self.place_library_shape(it["path"], "", self.edge_us()))
        elif key == "textstyles":
            menu.addAction(tr("套用到選取的文字"), lambda: self.apply_text_style(it["path"], new_if_none=False))
            menu.addAction(tr("用這個樣式新增文字"), lambda: self.apply_text_style(it["path"], force_new=True))
