"""The main window's part for the project's media: files imported and dropped, the Media folder kept in step with the list,
files that are missing found again, and media, assets and models put on the timeline. One of MainWindow's bases
(main_window.py); it has no state of its own."""
import os
import shutil

from PySide6.QtCore import QFile, Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog, QMessageBox, QProgressDialog

from .. import (assets, camera, edit, features, library, lights, mesh, models, project, relink, textpresets, userlib,
                workspace)
from ..i18n import N_, tr
from ..importers import kdesign
from . import ask as questions, backtoclip, inplace
from .relink_dialog import DONT_OPEN, RelinkDialog
from .timeline import US
from .window_common import _adds_clips, _changes_open


class MediaWindow:
    def watch_media(self):
        old = self.watcher.directories()
        if old:
            self.watcher.removePaths(old)
        mroot = workspace.media_dir(self.root) if self.root else None
        if mroot and os.path.isdir(mroot):
            dirs = []
            for d, subs, _ in os.walk(mroot):
                subs[:] = [s for s in subs if not s.startswith(".")]     # (hidden ones are not gone into: .內建素材 may hold thousands of files)
                dirs.append(d)
            self.watcher.addPaths(dirs)

    def request_sync(self, delay=500):
        if self.root:
            self.sync_timer.start(delay)

    def sync_library(self):
        """Read the Media folder (off the UI thread: new files are probed) and make the
        library match it."""
        if not self.proj or not self.root:
            return
        if self.sync_busy:
            self.request_sync(300)
            return
        self.sync_busy, root, epoch = True, self.root, self.fs_epoch
        known = library.known_paths(self.proj)

        def done(res):
            self.sync_busy = False
            if not self.proj or self.root != root:
                return
            if epoch != self.fs_epoch:                    # our own file operation came in between
                self.request_sync(100)
                return
            if library.apply_scan(self.proj, root, res):
                self.refresh_library()
                self.rebuild()
                self.uprights.found()
            else:
                self.recheck_missing()
            self.watch_media()
            if res["failed"] and self.sync_retries < 4:   # a file still being written: look again
                self.sync_retries += 1
                self.request_sync(3000)
            else:
                if res["failed"]:
                    self.statusBar().showMessage(tr("無法讀取：{v}").format(v=os.path.basename(res['failed'][0])), 6000)
                self.sync_retries = 0

        def failed(msg):
            self.sync_busy = False
            self.statusBar().showMessage(tr("整理素材庫失敗：{msg}").format(msg=msg), 6000)

        self.run_task(tr("整理素材庫"), lambda _p: library.scan(root, known), done, failed)

    def refresh_library(self):
        """Show the project's library, and the copy button while some media sit outside Media."""
        known, self._gone_now = self._gone_now, None
        if known is not None and known[0] is self.proj:
            self.gone = known[1]
        else:
            self.gone = relink.missing(self.proj) if self.proj else set()
        if any(assets.FOLDER in p for p in self.gone):    # (.內建素材 deleted while the project is open)
            self.redraw_builtin()
            self.gone = relink.missing(self.proj)
        self.library.set_library(library.lib(self.proj) if self.proj else {}, self.gone,
                                 library.outside_items(self.proj, self.root) if self.proj and self.root else ())
        self.timeline.set_missing(*relink.broken(self.proj, self.gone) if self.gone else (set(), set()))
        self.library.set_external(library.external_count(self.proj, self.root) if self.proj and self.root else 0)

    def redraw_builtin(self):
        """Make the lost files of .內建素材 again; the undo history follows a path that changed."""
        try:
            moved = assets.restore_project(self.proj, self.asset_media_dir())
        except OSError:
            return                                       # (they stay 找不到)
        moved = {old: new for old, new in moved.items() if old and old != new}
        if moved and self.history:
            self.history.rewrite(lambda text: relink.apply_text(text, moved))
        self.fs_epoch += 1

    def paths_changed(self, pairs, label):
        """Files were renamed / moved: the undo history follows them, and the views refresh."""
        if pairs and self.history:
            def fix(text):
                for old, new, is_dir in pairs:
                    text = library.retarget_text(text, old, new, is_dir)
                return text
            self.history.rewrite(fix)
        self.fs_epoch += 1
        self.after_edit(label)
        self.request_sync(300)

    def collect_external(self, ask=True, resave=False):
        """Copy the media that sit outside the project folder into Media. resave (the first save of a project, which is what
        asked for this): the project is saved once more when the copies are made - the file just written still named the
        files where they were, and the project stayed "changed" after being saved."""
        if not self.proj or not self.root:
            return
        plan = library.external_media(self.proj, self.root)
        if not plan:
            if not resave:
                self.statusBar().showMessage(tr("所有素材都已經在專案資料夾裡了"), 4000)
            return
        if ask and not questions.question(
                self, "collect_media", tr("整理素材"),
                tr("有 {n} 個素材在專案資料夾外面。\n要把它們複製到專案的 Media 資料夾嗎？\n（原檔不會被動到）").format(n=len(plan))):
            return
        self.copy_into_media(plan, "已整理素材", resave)

    def copy_into_media(self, plan, label, resave=False):
        """Copy the files of plan {file: where its copy goes} off the UI thread, then point the
        project at the copies; label names that in the status bar. resave: and save the project then."""
        if not plan:
            return
        prog = QProgressDialog(tr("複製素材到專案資料夾…"), None, 0, 1000, self)
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(0)
        root = self.root

        def done(copied):
            prog.close()
            if self.root != root:
                return
            pairs = []
            for src, dst in copied.items():
                library.retarget(self.proj, src, dst)
                pairs.append((src, dst, False))
            self.paths_changed(pairs, label)
            if len(copied) < len(plan):
                QMessageBox.warning(self, tr("部分素材找不到"),
                                    tr("{v} 個素材的檔案不存在，沒有複製（片段保留原路徑）。").format(v=len(plan) - len(copied)))
            self.dirty = True
            if resave and self.path:
                self.save_project()

        self.run_task(tr("複製素材"), lambda progress: library.collect(plan, progress), done,
                      lambda m: (prog.close(), QMessageBox.critical(self, tr("複製失敗"), m)),
                      lambda p: prog.setValue(int(p * 1000)))

    def relink(self, proj):
        """素材找不到: when files the project being opened needs are not there, ask where they
        are (set_project goes on from there). False when the user would rather not open it."""
        self._relinked = None
        from .. import raw
        self._raw_redo = raw.to_redevelop(proj) if raw.available() else []
        every = relink.missing(proj)
        gone = every - {old for old, _src, _s in self._raw_redo}    # (RAW photos whose picture is gone: developed again, not asked for)
        if not gone:
            self._gone_now = (proj, every)               # (refresh_library, in a moment, does not look at every file again)
            return True
        waiting = self.compile_dialog                    # (the shaders' progress waits behind the question)
        if waiting is not None:
            waiting.hide()
        root = workspace.root_of(self.path) if self.path else None
        result, (found, infos, copy) = self.ask_relink(proj, gone, opening=True, can_copy=bool(root))
        if result == DONT_OPEN:
            return False
        if waiting is not None and waiting is self.compile_dialog:
            waiting.show()
        if result == QDialog.Accepted and found:
            relink.apply(proj, found, infos)
            self._relinked = (found, copy)
        return True

    def ask_relink(self, proj, gone, opening, can_copy, focus=None):
        """Show the 素材找不到 window: (its result, ({old: new}, probes, whether to copy them
        into Media))."""
        st = self.settings()
        dlg = RelinkDialog(self, proj, gone, opening=opening, can_copy=can_copy,
                           copy=st.value("relink_copy", False, type=bool), focus=focus)
        result = dlg.exec()
        out = (dict(dlg.found), dict(dlg.infos), dlg.copy())
        if result == QDialog.Accepted and can_copy:
            st.setValue("relink_copy", out[2])
        dlg.deleteLater()
        return result, out

    def relink_media(self, clip=None, item=None):
        """重新連結素材… in a project that is open: the same window, at the file of a clip or
        library item when one is given. Relinking is not a step of the edit: the undo history
        takes the new paths too."""
        if not self.proj:
            return
        self.settle()
        self.sync.finish()
        self.recheck_missing()
        if not self.gone:
            self.statusBar().showMessage(tr("沒有找不到的素材"), 4000)
            return
        focus = None
        if item is not None:
            focus = next((i["path"] for i in library.lib(self.proj)["items"] if i["id"] == item), None)
        elif clip is not None:
            focus = next((e["path"] for e in relink.entries(self.proj, self.gone)
                          if any(c["id"] == clip for _, c in e["clips"])), None)
        result, (found, infos, copy) = self.ask_relink(self.proj, set(self.gone), opening=False,
                                                       can_copy=bool(self.root), focus=focus)
        if result != QDialog.Accepted or not found:
            return
        relink.apply(self.proj, found, infos)
        if self.history:
            self.history.rewrite(lambda text: relink.apply_text(text, found, infos))
        self.fs_epoch += 1
        self.after_edit(tr("已重新連結 {fixed} 個素材").format(fixed=len(found)))
        self.uprights.found()
        self.request_sync(300)
        if copy:
            self.copy_into_media(library.plan_for(self.proj, self.root, found.values()), "已重新連結素材")

    def finish_relink(self, found, copy):
        """What follows opening a project whose files were found again: it has unsaved changes."""
        self.dirty = True
        self._update_title()
        self.statusBar().showMessage(tr("已重新連結 {fixed} 個素材").format(fixed=len(found)), 8000)
        if copy and self.root:
            self.copy_into_media(library.plan_for(self.proj, self.root, found.values()), "已重新連結素材")

    def recheck_missing(self):
        """Look again which of the project's files are there (one may have come back, or gone)."""
        if self.proj is None or relink.missing(self.proj) == self.gone:
            return
        self.refresh_library()
        self.rebuild()
        self.uprights.found()

    # -- media library ----------------------------------------------------------------------------
    def import_media(self, folder):
        if not self.ensure_project():
            return
        files, _ = QFileDialog.getOpenFileNames(self, tr("匯入素材"), "",
                                                "Media (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.svg *.mp4 *.mov *.mkv "
                                                "*.avi *.webm *.mp3 *.wav *.m4a *.aac *.flac *.ogg *.obj *.gltf *.glb" + (" *.kdesign" if features.has_design() else "") + ");;All files (*)")
        designs = [f for f in files if features.has_design() and kdesign.is_file(f)]
        if designs:
            self.design_links().import_files(designs)
            files = [f for f in files if f not in designs]
        chosen = [f for f in files if models.is_model(f)]
        if chosen:
            self.import_models(chosen, None, self.edge_us())
        files = [f for f in files if f not in chosen]
        if files:
            self.import_files(files, folder)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            e.acceptProposedAction()
            self.drop_files(paths, self.library.current_folder())

    def drop_files(self, paths, folder, place=None):
        """Files (or folders of them) dragged in: they join the media library where they are,
        and the timeline too when dropped there
        (place = (track id, start us, across): stacked, or one after another with Alt)."""
        if place is not None:
            if self.page_rules.refuse():                 # (before anything of them is kept)
                return
            self.watch_added()
        designs = [p for p in paths if features.has_design() and kdesign.is_file(p) and os.path.isfile(p)]
        if designs:                                   # KiaseDesign files: their artboards as linked static compounds
            self.design_links().import_files(designs, place)
            paths = [p for p in paths if p not in designs]
            if not paths:
                return
        saved = [p for p in paths if p.lower().endswith(userlib.COMPOUND_EXT) and os.path.isfile(p)]
        for p in saved if place is not None else ():    # compounds saved in a Library: onto the timeline
            self.place_library_compound(p, place[0], place[1])
        found = [p for p in paths if models.is_model(p) and os.path.isfile(p)]
        if found:                                     # 3D models: onto the timeline, where dropped or at the playhead
            self.import_models(found, *(place[:2] if place is not None else (None, self.edge_us())))
        files = library.media_files(paths)
        if not files and found:
            return
        if not files:
            if not saved:
                self.statusBar().showMessage(tr("沒有可以匯入的圖片、影片或音訊檔案"), 4000)
            return
        mine = [f for f in files if library.in_user_library(f)]      # in the Library: used where they are
        if mine:
            self.ul_use_files(mine, place)
            files = [f for f in files if f not in mine]
            if not files:
                return
            if place is not None:
                place = None                  # (the rest only joins the project's media library)
        self.import_files(files, folder, place)

    def import_files(self, files, folder, place=None, label=None):
        """Add the files to the library (in `folder`) where they are, without copying them (the
        library's copy button does that later) and, with place, to the timeline."""
        if place is not None and self.page_rules.refuse() or not self.ensure_project():
            return
        root, kid = self.root, self.level_key()
        self.statusBar().showMessage(tr("匯入 {n} 個檔案…").format(n=len(files)))
        job = object()
        self.status.task(job, tr("匯入中"), 0.0)

        raws = {}                                      # developed picture -> its RAW file and settings (raw.py)

        def work(progress):                            # probing reads the files: off the UI thread
            from .. import raw
            probes, bad = {}, []
            raw_files = [f for f in files if raw.is_raw(f)]
            others = [f for f in files if not raw.is_raw(f)]
            for i, f in enumerate(others):
                try:
                    probes[library.norm(f)] = library.probe(f)
                except Exception:
                    bad.append(os.path.basename(f))
                progress((i + 1) / len(files))
            if raw_files:                              # (RAW photos: developed into the project's RAW/, a few at once - that picture imported)
                done = len(others)
                made = raw.write_many([(f, raw.DEFAULT) for f in raw_files], root or self.cache_dir(),
                                      lambda p: progress((done + p * len(raw_files)) / len(files)))
                for f, m in zip(raw_files, made):
                    if isinstance(m, dict):
                        probes[library.norm(m["path"])] = {"kind": "image", "width": m["width"], "height": m["height"]}
                        raws[library.norm(m["path"])] = m["raw"]
                    else:
                        bad.append(os.path.basename(f))
            return probes, bad

        def add_and_place(proj, level, ids):
            track_id, start, across = place
            return library.place_items(level, [library.item(proj, iid) for iid in ids],
                                       track_id or None, start, across)

        def done(result):
            self.status.task_done(job)
            probes, bad = result
            if self.root != root:
                return
            before = {id(it) for it in library.lib(self.proj)["items"]}
            items = library.add_files(self.proj, list(probes), folder, probes, reuse=True)
            for it in items:
                if library.norm(it["path"]) in raws and not it.get("raw"):
                    it["raw"] = raws[library.norm(it["path"])]
                    it["name"] = os.path.basename(it["raw"]["source"])
            had = sum(1 for it in dict((id(i), i) for i in items).values() if id(it) in before)
            self.dirty = True
            self.fs_epoch += 1
            self.refresh_library()
            self.request_sync(300)                     # files already in Media go to their own folder
            self.panels.show("library")
            if items and place is not None:
                ids = [it["id"] for it in items]
                clips = backtoclip.into(self, kid, label or N_("匯入素材並加入時間軸"), lambda proj, level: add_and_place(proj, level, ids),
                                        select=lambda cs: cs[-1]["id"])
                name = backtoclip.where(self, kid) if clips else None
                if name is None:
                    self._select_new(clips)
                else:
                    self.statusBar().showMessage(tr("素材匯入好了，放在「{name}」裡").format(name=name), 8000)
            elif items:
                new = len({id(i) for i in items}) - had
                self.statusBar().showMessage(tr("已匯入 {new} 個素材").format(new=new) + (tr("（{had} 個已經在素材庫裡，沒有重複加入）").format(had=had) if had else ""),
                                             5000)
            if bad:
                from .. import raw
                why = "\n\n" + raw.missing_text() if not raw.available() and any(raw.is_raw(f) for f in bad) else ""
                QMessageBox.warning(self, tr("部分檔案無法匯入"), tr("讀不到：\n") + "\n".join(bad) + why)

        def failed(m):
            self.status.task_done(job)
            QMessageBox.critical(self, tr("匯入失敗"), m)

        def progressed(p):
            if job in self.status.tasks:                 # (a late one, after the end, would stay for good)
                self.status.task(job, tr("匯入中"), p)
            self.statusBar().showMessage(tr("匯入中… {v}%").format(v=int(p * 100)))

        self.run_task(tr("匯入素材"), work, done, failed, progressed)

    def library_do(self, label, fn):
        """A file operation on Media: it is done on the disk at once (not part of undo); clips,
        the undo history and the library follow the files."""
        if not self.proj or not self.root:
            if self.proj:
                self.statusBar().showMessage(tr("先儲存專案（Ctrl+S），才有專案資料夾可以放素材"), 6000)
            return False, None
        try:
            result = fn()
        except (edit.EditError, OSError, shutil.Error) as exc:
            QMessageBox.warning(self, label, str(exc))
            return False, None
        finally:
            self.fs_epoch += 1
            self.refresh_library()
            self.watch_media()
        return True, result

    def new_folder(self, parent):
        if not self.ensure_project():
            return
        name, ok = QInputDialog.getText(self, tr("新資料夾"), tr("名稱"), text=tr("新資料夾"))
        if ok:
            self.library_do("新資料夾", lambda: library.make_folder(self.proj, self.root, name, parent))

    def rename_library(self, ident):
        target = library.folder(self.proj, ident) if ident.startswith("f") else library.item(self.proj, ident)
        name, ok = inplace.ask_name(self, target["name"])
        if ok:
            _ok, pairs = self.library_do("重新命名", lambda: library.rename_on_disk(self.proj, self.root, ident, name))
            if pairs:
                self.paths_changed(pairs, "重新命名素材")

    def move_library(self, ident, to_folder):
        _ok, pairs = self.library_do("移動素材", lambda: library.move_on_disk(self.proj, self.root, ident, to_folder))
        if pairs:
            self.paths_changed(pairs, "移動素材")

    def trash(self, path):
        if QFile.moveToTrash(path):
            return
        if QMessageBox.question(self, tr("無法移到資源回收筒"), tr("{v}\n要直接永久刪除嗎？").format(v=os.path.basename(path))) != QMessageBox.Yes:
            raise OSError(tr("已取消"))
        shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)

    def library_link_only(self, idents):
        """Whether taking these library entries out deletes no file (all of them are links to files elsewhere)."""
        if self.proj and not self.root:
            return bool(idents)                          # (no project folder yet: nothing is in Media, all of it are links)
        return bool(self.proj and self.root and idents) and all(library.link_only(self.proj, self.root, i) for i in idents)

    def delete_library(self, idents):
        folders = any(i.startswith("f") for i in idents)
        links = sum(1 for i in idents if library.link_only(self.proj, self.root, i)) if self.root else len(idents)
        link_only = links == len(idents)
        what = tr("資料夾和裡面所有的檔案") if folders else tr("素材檔案")
        gone = set()
        for ident in idents:
            if ident.startswith("f"):
                gone |= {it["path"] for it in library.lib(self.proj)["items"] if it.get("folder") in library.descendants(self.proj, ident)}
            else:
                gone.add(library.item(self.proj, ident)["path"])
        used = sum(1 for c in project.all_clips(self.proj) if c.get("media") and c["media"]["path"] in gone)
        if used:
            note = (tr("\n\n時間軸上有 {used} 個片段用到，移除後它們會找不到素材。") if link_only
                    else tr("\n\n時間軸上有 {used} 個片段用到，刪除後它們會找不到素材。")).format(used=used)
        else:
            note = ""
        if link_only:
            text = tr("要移除這個素材嗎？") if len(idents) == 1 else tr("要移除這 {n} 個素材嗎？").format(n=len(idents))
            ask = tr("{text}只會從專案移除，原檔案不會被刪除。{note}").format(text=text, note=note)
        else:
            text = tr("要刪除這個{what}嗎？").format(what=what) if len(idents) == 1 else tr("要刪除這 {n} 個項目（{what}）嗎？").format(n=len(idents), what=what)
            mixed = tr("\n其中 {n} 個只是連到別處的檔案，只會移除連結。").format(n=links) if links else ""
            ask = tr("{text}它們會被移到資源回收筒。{mixed}{note}").format(text=text, mixed=mixed, note=note)
        if questions.question(self, "remove_media" if link_only else "delete_media", tr("移除") if link_only else tr("刪除"), ask):
            def run():
                for ident in idents:
                    if self.root:
                        library.delete_on_disk(self.proj, self.root, ident, self.trash)
                    elif any(i["id"] == ident for i in library.lib(self.proj)["items"] + library.lib(self.proj)["folders"]):
                        library.unlink(self.proj, ident)
            if self.root:
                ok, _ = self.library_do("移除" if link_only else "刪除", run)
            else:
                run()
                self.refresh_library()
                ok = True
            if ok:
                self.after_edit("移除素材" if link_only else "刪除素材")
                self.request_sync(300)

    @_adds_clips
    def place_media(self, item_id, track_id, start_us):
        if not self.proj:
            return
        if item_id.startswith("mu"):                         # an item of the user's Library
            key, it = self.ulib.find(item_id)
            if it is None:
                return
            if key == "filters":
                self.add_filter_clip(it["path"], track_id, start_us)
            elif key == "textstyles":
                self.apply_text_style(it["path"])
            elif key == "compounds":
                self.place_library_compound(it["path"], track_id, start_us)
            elif key == "presets":
                self.use_effect_preset(it["path"], track_id, start_us)
            elif key == "soundpresets":
                self.use_sound_preset(it["path"], track_id, start_us)
            elif key == "shapes":
                self.place_library_shape(it["path"], track_id, start_us)
            else:
                self.apply_root("加入素材", lambda root: library.place_item(
                    self.container(root), it, track_id or None, start_us), select=lambda c: c["id"])
            return
        self.apply_root("加入素材",
                        lambda root: library.place(self.container(root), root, item_id, track_id or None, start_us),
                        select=lambda c: c["id"])

    @_adds_clips
    def place_media_many(self, item_ids, track_id, start_us, across):
        """Several media items dragged together: stacked on tracks of their own, or (Alt,
        across) one after another; one undo step, and they end up selected."""
        if not self.proj:
            return
        items = []
        for iid in item_ids:
            if iid.startswith("mu"):                         # the user's Library: media only
                key, it = self.ulib.find(iid)
                if it is not None and key not in ("filters", "textstyles", "compounds", "presets", "soundpresets", "shapes"):
                    items.append(it)
            else:
                it = next((i for i in library.lib(self.proj)["items"] if i["id"] == iid), None)
                if it is not None:
                    items.append(it)
        if not items:
            return
        self._select_new(self.apply_root("加入素材", lambda root: library.place_items(
            self.container(root), items, track_id or None, start_us, across), select=lambda cs: cs[-1]["id"]))

    def asset_media_dir(self):
        """Where the files of built-in assets are drawn: the Media folder, or for a project not saved yet (no
        folder) the project's cache - the first 儲存 copies them into Media with the other outside files."""
        if self.root:
            return workspace.media_dir(self.root)
        return os.path.join(self.cache_dir(), "media")

    def store_asset(self, params):
        """Draw built-in asset parameters (assets.py) into the project's Media/.內建素材;
        the file's path, or None after telling the user why not."""
        try:
            return assets.store(self.asset_media_dir(), params)
        except OSError as exc:
            QMessageBox.critical(self, tr("無法建立素材"), str(exc))
            return None

    def test_picture(self, ident):
        """The picture item of a 測試用圖片 ident, its file copied into the project; None when
        there is nothing to make."""
        name = ident[len(assets.TEST_PREFIX):]
        if name not in assets.TEST_PICTURES or not self.ensure_project():
            return None
        try:
            return assets.test_item(self.asset_media_dir(), name)
        except OSError as exc:
            QMessageBox.critical(self, tr("無法建立素材"), str(exc))
            return None

    def viz_media(self):
        """The (empty) picture an Audio Visualizer clip stands on, in Media/.內建素材."""
        return assets.viz_file(self.asset_media_dir())

    @_changes_open
    def add_visualizer(self, kind, track_id=None, start_us=None):
        """新增 Audio Visualizer: at start_us (the playhead), on track_id when it has room, listening to the first
        track with sound (else nothing yet: 屬性 chooses)."""
        if not self.ensure_project():
            return
        level = self.container()
        track = next((t for t in level["tracks"] if self.sound_track(t)), None)
        start = round(self.edge_us() if start_us is None else start_us)
        if track is not None:
            source = {"type": "track", "id": track["id"]}
            dur = max(US, project.end_us([track]) - start) if project.end_us([track]) > start else 5 * US
        else:                                           # (no sound yet: the source is chosen in 屬性 afterwards)
            source, dur = {"type": "track", "id": ""}, 10 * US
        media = self.viz_media()
        w, h = level.get("width") or self.proj["width"], level.get("height") or self.proj["height"]
        self.apply("新增 Audio Visualizer", lambda lvl: edit.add_visualizer(lvl, kind, source, media, start, dur, w, h, track_id or None),
                   select=lambda c: c["id"])

    @staticmethod
    def sound_track(t):
        """Whether a track has something a visualizer can listen to."""
        return any(c["type"] in ("audio", "video") and c.get("media") or project.is_group(c) or c["type"] == "compound"
                   for c in t["clips"])

    def new_asset(self, ident):
        """(parameters, file path) of a new clip of the 內建素材 preset ident, sized for the
        open level's canvas; None when there is nothing to make."""
        got = assets.parse(ident)
        if got is None or not self.ensure_project():
            return None
        level = self.container()
        params = assets.make(*got, level.get("width") or self.proj["width"],
                             level.get("height") or self.proj["height"])
        path = self.store_asset(params)
        return (params, path) if path else None

    @_changes_open
    @_adds_clips
    def place_asset(self, ident, track_id, start_us):
        if ident.startswith(textpresets.PREFIX):           # a text preset of the 內建素材 tab: a new text clip with those looks
            style = textpresets.fields(ident)
            if style is not None and self.ensure_project():
                self.apply("加入文字", lambda lvl: edit.add_text(lvl, round(start_us), track_id=track_id or None, style=style),
                           select=lambda c: c["id"])
            return
        if ident == "scene3d:camera":                      # 相機: an object of a 3D 場景 that the scene is seen with
            if self.ensure_project():
                made = self.new_asset(assets.ident("empty.small", *self.assets.colors))
                if made is not None:
                    params, path = made
                    self.apply("加入相機", lambda lvl: edit.new_camera(lvl, params, path, round(start_us), track_id or None),
                               select=lambda c: c["id"])
            return
        if ident[8:] in lights.KINDS and ident.startswith("scene3d:"):    # 燈光: an object of a 3D 場景 that lights its solids
            if self.ensure_project():
                made = self.new_asset(assets.ident("empty.small", *self.assets.colors))
                if made is not None:
                    params, path = made
                    kind = ident[8:]
                    self.apply(tr("加入{name}").format(name=tr(lights.KINDS[kind], "inspector")), lambda lvl: edit.new_light(lvl, kind, params, path, round(start_us), track_id or None),
                               select=lambda c: c["id"])
                    if not camera.on(self.view().get("camera")) and not camera.has_clips(self.view()["tracks"]):
                        self.statusBar().showMessage(tr("燈光在 3D 場景裡才有作用：先放一台相機，或進入一個 3D 場景"), 5000)
            return
        if ident == "scene3d:model":                       # 匯入模型: an OBJ or glTF file made an object of a 3D 場景
            if self.ensure_project():
                files, _ = QFileDialog.getOpenFileNames(self, tr("匯入 3D 模型"), self.root or "",
                                                        tr("3D 模型 (*.obj *.gltf *.glb);;All files (*)"))
                if files:
                    self.import_models(files, track_id, start_us)
            return
        if ident[8:] in mesh.PRIMITIVES and ident.startswith("scene3d:"):    # 基礎物件: a basic solid of a 3D 場景
            if self.ensure_project():
                made = self.new_asset(assets.ident("empty.small", *self.assets.colors))
                if made is not None:
                    params, path = made
                    kind, color = ident[8:], self.assets.colors[0]
                    self.apply(tr("加入{name}").format(name=tr(mesh.PRIMITIVES[kind][0], "asset")),
                               lambda lvl: edit.new_primitive(lvl, kind, params, path, round(start_us), track_id or None, color),
                               select=lambda c: c["id"])
                    if not camera.on(self.view().get("camera")) and not camera.has_clips(self.view()["tracks"]):
                        self.statusBar().showMessage(tr("基礎物件在 3D 場景裡才看得到：先放一台相機，或進入一個 3D 場景"), 5000)
            return
        if ident.startswith("scene3d:"):                   # 3D 場景: a compound with a camera, entered to put clips in it
            if self.ensure_project():
                self.apply_root("加入 3D 場景", lambda root: edit.new_scene(root, self.container(root), round(start_us), track_id or None),
                                select=lambda c: c["id"])
            return
        if ident.startswith("viz:"):                       # an Audio Visualizer of the 內建素材 tab
            self.add_visualizer(ident[4:], track_id, start_us)
            return
        if ident.startswith(assets.TEST_PREFIX):
            it = self.test_picture(ident)
            if it is not None:
                self.apply("加入內建素材", lambda lvl: library.place_item(lvl, it, track_id or None, start_us), select=lambda c: c["id"])
            return
        made = self.new_asset(ident)
        if made is None:
            return
        params, path = made

        def fn(level):
            c = library.place_item(level, assets.item(params, path), track_id or None, start_us)
            c["asset"] = params
            return c
        self.apply("加入內建素材", fn, select=lambda c: c["id"])

    @_changes_open
    def import_models(self, files, track_id, start_us):
        """OBJ / glTF files: each is kept in the project as one .kmodel file (models.convert: its textures in it) and put on the
        timeline at start_us."""
        if not self.ensure_project():
            return
        made = self.new_asset(assets.ident("empty.small", *self.assets.colors))
        if made is None:
            return
        params, path = made
        root, kid, folder = self.root, self.level_key(), os.path.join(self.asset_media_dir(), assets.MODEL_FOLDER)
        self.statusBar().showMessage(tr("讀取 {n} 個模型…").format(n=len(files)))
        job = object()
        self.status.task(job, tr("讀取模型"), 0.0)

        def work(progress):                            # reading a big model takes a while: off the UI thread
            good, bad = [], []
            for i, f in enumerate(files):
                try:
                    kept, size = models.convert(f, folder)
                    good.append((os.path.splitext(os.path.basename(f))[0], kept, size))
                except (models.ModelError, OSError, MemoryError) as exc:
                    bad.append(tr("{v}：{exc}").format(v=os.path.basename(f), exc=exc))
                progress((i + 1) / len(files))
            return good, bad

        def done(result):
            self.status.task_done(job)
            good, bad = result
            if self.root != root:
                return

            def add(lvl):
                return [edit.new_model(lvl, params, path, kept, size, round(start_us), track_id or None, name)
                        for name, kept, size in good]
            if good:
                backtoclip.into(self, kid, N_("匯入模型"), lambda _root, level: add(level), select=lambda cs: cs[-1]["id"])
                if not camera.on(self.view().get("camera")) and not camera.has_clips(self.view()["tracks"]):
                    self.statusBar().showMessage(tr("模型在 3D 場景裡才看得到：先放一台相機，或進入一個 3D 場景"), 5000)
                else:
                    self.statusBar().showMessage(tr("已匯入 {n} 個模型").format(n=len(good)), 3000)
            if bad:
                QMessageBox.warning(self, tr("模型無法匯入"), "\n".join(bad))

        def failed(m):
            self.status.task_done(job)
            QMessageBox.critical(self, tr("匯入失敗"), m)

        def progressed(p):
            if job in self.status.tasks:
                self.status.task(job, tr("讀取模型"), p)
            self.statusBar().showMessage(tr("讀取模型… {v}%").format(v=int(p * 100)))

        self.run_task(tr("匯入模型"), work, done, failed, progressed)

    @_changes_open
    def replace_source(self, ident, cid):
        """Media dropped on a clip with Alt held: the clip shows (or plays) it instead, keeping
        its place, length, look and keyframes. Dropped on one of several selected clips, every
        selected clip that can take it does (批量替換), in one undo step."""
        if not self.proj:
            return
        picture, pack = True, None
        if ident.startswith(("viz:", textpresets.PREFIX)):
            self.statusBar().showMessage(tr("Audio Visualizer 和文字不能用來替換素材"), 4000)
            return
        if ident.startswith(assets.PREFIX):
            made = self.new_asset(ident)
            if made is None:
                return
            params, path = made
            one = lambda root, level, k: edit.replace_media(level, k, assets.item(params, path), params)
        elif ident.startswith(assets.TEST_PREFIX):
            it = self.test_picture(ident)
            if it is None:
                return
            one = lambda root, level, k: edit.replace_media(level, k, dict(it))
        elif ident.startswith("cmp:"):
            one = lambda root, level, k: edit.replace_with_compound(root, level, k, ident[4:])
        else:
            if ident.startswith("mu"):                     # an item of the user's Library
                key, it = self.ulib.find(ident)
                if it is None or key not in ("videos", "images", "sounds", "compounds"):
                    self.statusBar().showMessage(tr("替換素材：只能換成圖片、影片、聲音或複合片段"), 4000)
                    return
            else:
                key = None
                try:
                    it = library.item(self.proj, ident)
                except edit.EditError:
                    return
            if key == "compounds":                         # a compound kept in the Library
                try:
                    pack = userlib.load_compound(it["path"])
                except (OSError, ValueError) as exc:
                    self.statusBar().showMessage(tr("讀不到複合片段：{exc}").format(exc=exc), 5000)
                    return

                def one(root, level, k):
                    kid = edit.add_library_compound(root, pack)
                    assets.restore(project.walk_clips(root["compounds"][kid]["tracks"]), self.asset_media_dir())
                    return edit.replace_with_compound(root, level, k, kid)
            else:
                picture = it["kind"] != "audio"
                one = lambda root, level, k: edit.replace_media(level, k, dict(it))
        targets = self.replace_targets(cid, picture)

        def fn(root):
            level = self.container(root)
            return [one(root, level, k) for k in targets]
        if len(targets) == 1:
            done = self.apply_root("替換素材", fn, select=lambda cs: cs[0]["id"])
        else:                                            # (the selection stays as it was)
            done = self.apply_root(tr("替換素材（{n} 個）").format(n=len(targets)), fn)
        if pack is not None:
            self.layout_control.from_library(pack, done)
            if done:
                self.uprights.pasted(pack["turned"])

    def replace_targets(self, cid, picture):
        """The clips a source dropped on clip cid replaces: cid, and when it is selected, the
        other selected clips that can take it (pictures, videos and compounds for a picture,
        sounds for a sound) - cid first."""
        if cid not in self.timeline.selected_ids:
            return [cid]
        ok = edit.REPLACEABLE if picture else ("audio",)
        return [cid] + [c["id"] for c in self.timeline.selected_clips_primary_first()
                        if c["id"] != cid and c["type"] in ok]
