"""The main window's part for the project as a file: made, opened, saved, closed, kept from a crash, brought in from and
written for other programs. One of MainWindow's bases (main_window.py); it has no state of its own."""
import os
import re
import shiboken6
import sys
import time
import zipfile

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox

from .. import (androidfs, edit, interchange, library, mltlib, prewarm, project, recovery, renderexport, soundmeter, thumbnail,
                upright, videoreader, workspace)
from ..client import EngineClient
from ..i18n import tr
from ..importers import jianying, lunacy
from ..session import OPEN_PREFIX
from . import ask as questions, closedwindows, habits, missing_folder, splash
from .project_dialogs import NewProjectDialog, ProjectInfoDialog
from .project_manager import ProjectManager
from .timeline import timecode
from .window_common import newer_note, repaired_note, too_new_box


class ProjectWindow:
    def maybe_save(self):
        self.page_rules.leaving()                          # (a path that is being drawn is one of the changes)
        if not self.dirty:
            return True
        ans = QMessageBox.question(self, tr("尚未儲存"), tr("專案有未儲存的修改，要先儲存嗎？"),
                                   QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if ans == QMessageBox.Save:
            return self.save_project()
        return ans == QMessageBox.Discard

    def default_location(self):
        s = self.settings().value("project_dir")
        if s and self.app_only(str(s)):                     # (remembered before the app might use the shared storage)
            s = os.path.join(self.app_root(), "Projects").replace("\\", "/")
        if s and os.path.isdir(str(s)):
            return self.projects_root(str(s))
        docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or os.path.expanduser("~")
        old = os.path.join(docs, "tesetoa")                 # the program's earlier name
        if os.path.isdir(old) and not os.path.isdir(os.path.join(docs, "KiaseCut")) and \
                not self.settings().value("root_dir"):
            return old.replace("\\", "/")
        root = self.app_root()
        try:
            os.makedirs(root, exist_ok=True)                # (a fresh install has no Documents/KiaseCut yet: the manager and file dialogs need it)
            if not workspace.find_projects(root):           # (none beside the root folder's own: projects go in Projects, remembered, so it stays so)
                projects = os.path.join(root, "Projects").replace("\\", "/")
                os.makedirs(projects, exist_ok=True)
                self.settings().setValue("project_dir", projects)
                return projects
        except OSError:
            pass
        return root

    def app_only(self, folder):
        """Android: whether folder is a projects folder in the app's own storage (what was at hand before the user allowed
        "all files access"; Android deletes it along with the app) that the shared Documents can take the place of: it is
        empty, and the user did not choose it."""
        if sys.platform != "android" or not androidfs.documents() or \
                self.settings().value("project_dir_chosen") in (True, "true"):
            return False
        own = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
        folder = os.path.abspath(folder)
        if not own or not folder.startswith(os.path.abspath(own) + os.sep):
            return False
        return not os.path.isdir(folder) or not os.listdir(folder)

    def projects_root(self, folder):
        """The projects folder: what 設定 or the manager's ✎ chose. A folder left behind by the old way (every opened project made its folder
        the projects folder, so it drifted deeper) goes back up to its top folder under the root folder."""
        if self.settings().value("project_dir_chosen") in (True, "true"):
            return folder
        root = os.path.abspath(self.app_root())
        a = os.path.abspath(folder)
        if a.startswith(root.rstrip(os.sep) + os.sep):
            top = a[len(root.rstrip(os.sep)) + 1:].split(os.sep)[0]
            return os.path.join(root, top).replace("\\", "/")
        return folder

    def recent(self):
        v = self.settings().value("recent", [])
        v = v if isinstance(v, list) else ([v] if v else [])
        return [str(p) for p in v]

    def remember(self, path):
        s = self.settings()
        s.setValue("recent", [path] + [p for p in self.recent() if p != path][:9])

    def _fill_recent(self):
        m = self.recent_menu
        m.clear()
        have = [p for p in self.recent() if os.path.exists(p)]
        for p in have:
            m.addAction(f"{workspace.project_name(p)}    {workspace.root_of(p)}", lambda p=p: self.open_recent(p))
        if not have:
            m.addAction(tr("（沒有）")).setEnabled(False)
        else:
            m.addSeparator()
            m.addAction(tr("清除清單"), lambda: self.settings().setValue("recent", []))

    def open_recent(self, path):
        if self.maybe_save():
            return self.open_path(path)
        return False

    def start_without_file(self):
        """The program started with no project given: 開啟程式時 (設定 ▸ 一般) opens the project manager, or the last project
        of 最近 - the manager when that one is gone or does not open."""
        last = next(iter(self.recent()), "")
        if habits.state["start"] == "last" and last and os.path.isfile(last):
            if sys.platform == "android":
                self.showFullScreen()
            else:
                self.show()
            splash.finish(self)
            if self.open_recent(last):
                return
            self.hide()
        self.show_project_manager()

    def show_project_manager(self):
        """Every project with its thumbnail; open one, or start / find another. One manager at a time: while it is open, asking for
        it again (the editor window closed by hand) brings that one forward."""
        if getattr(self, "_manager", None) is not None and shiboken6.isValid(self._manager):
            self._manager.show()
            self._manager.raise_()
            self._manager.activateWindow()
            return
        # The editor window is hidden while there is no project, so the manager closing is Qt's "last window closed": the quit it
        # asks for ends the program as soon as the next loop runs - the system's file dialog of 開啟其他專案… (no Qt window) never
        # showed. Held until the editor window is shown; giving up in the manager quits by itself (below).
        quits = QApplication.quitOnLastWindowClosed()
        QApplication.setQuitOnLastWindowClosed(False)
        try:
            self._project_manager_loop()
        finally:
            QApplication.setQuitOnLastWindowClosed(quits)

    def _project_manager_loop(self):
        """show_project_manager's: the manager until a project is open, or the program is left."""
        while True:
            # (the editor window hidden - started without a project, or closed by hand - the manager is a window of its
            # own: on Windows a dialog owned by a hidden window gets no button on the task bar)
            owner = self if self.isVisible() or sys.platform == "android" else None
            dlg = ProjectManager(owner, self.default_location(), self.recent(), current=self.path,
                                 close_current=self.close_project_from_manager if self.proj else None,
                                 open_settings=self.open_settings)
            self._manager = dlg
            dlg.show()
            splash.finish(dlg)
            try:
                accepted = dlg.exec() == QDialog.Accepted
            finally:
                self._manager = None
                dlg.deleteLater()                            # (what is read of it below is Python's own)
            if dlg.new_location:                             # ✎: the projects folder changed there
                self.settings().setValue("project_dir", dlg.new_location)
                self.settings().setValue("project_dir_chosen", True)
            if dlg.moved or dlg.removed:                     # projects moved, renamed or deleted there
                moved = dict(dlg.moved)
                rec = [moved.get(p, p) for p in self.recent() if p not in dlg.removed]
                self.settings().setValue("recent", rec)
            selected = accepted and bool(dlg.choice)
            if selected:
                what = dlg.choice[0]
                if what == "open":
                    ok = self.open_recent(dlg.choice[1])
                elif what == "new":
                    ok = self.new_project(dlg.choice[1])
                else:
                    ok = self.open_project()
                if not ok and self.proj is None:
                    continue
            elif self.proj is None:
                if self.close():
                    QApplication.quit()
                return
            break
        if sys.platform == "android":
            self.showFullScreen()
        else:
            self.show()

    def close_project(self):
        """關閉專案: the editor is again as before one is opened. Whether it closed (False: the user chose to keep it,
        over unsaved changes)."""
        if self.proj is None:
            return True
        self.player.worker.set_playing(False)
        self.keep_workspace()
        if not self.maybe_save():
            return False
        closedwindows.stop(self)
        self.sync.clear()
        self.sound_auto.clear()
        self.sync_timer.stop()
        for panel in (self.inspector, self.mask_panel, self.effects):
            panel.timer.stop()
            panel.pending.clear()
        if self.fullscreen:
            self.fullscreen.close()
        self.close_compile_progress()
        if self.font_dlg is not None:
            self.font_dlg.close()
        self.font_check = None
        self.player.worker.set_loop(None)
        self.player.worker.set_view(None, None)
        self.proj = self.history = self.path = self.root = None
        self.dirty = False
        self._session(autosave=None)
        self._autosaved = self.new_location = self.pending_seek = None
        self.path_ids, self.open_tls, self.tl_views = [], None, {}
        self.drops.forget()
        self.page_rules.level_gone()
        self.nodes.reset_tabs()
        self.blank_tab = None
        self.level_zoom, self._level_key, self.timebases, self.tb_key = {}, None, {}, None
        self._thumb_renderer = None
        self._layer_thumbs_due = set()
        self.layer_videos.forget()
        self.sound_meter.forget()
        self.pos = self.length = 0
        self.time_lbl.setText(timecode(0, 30))
        self.dur_lbl.setText("")
        self.timeline.mark_in = self.timeline.mark_out = None
        self.timeline.set_project(None)
        self.watch_media()
        self.refresh_library()
        self._update_title()
        self._update_crumb()
        self._update_buttons()
        self.refresh_inspector()
        self.preview.show_image(None)
        manager = getattr(self, "_manager", None)
        if manager is not None and shiboken6.isValid(manager):       # (a project manager open meanwhile: its 關閉目前專案 has nothing to close)
            manager.project_closed()
        return True

    def close_project_from_manager(self):
        """Close the current project and hide the editor while its manager remains open."""
        if not self.close_project():
            return False
        self.hide()
        return True

    def make_thumbnail(self):
        """自己做縮圖: the _thumbnail static compound (made now, the canvas's size, when there is
        none) opened to be drawn; every save draws it into the thumbnail."""
        if not self.proj:
            return
        comp = project.thumbnail_compound(self.proj)
        if comp is None:
            if any(c.get("name") == project.THUMBNAIL for c in self.proj.get("compounds", {}).values()):
                QMessageBox.information(self, tr("自己做縮圖"), tr("已經有一個叫「{THUMBNAIL}」的複合片段，但它不是靜態的。\n把它改名，或轉為靜態複合片段。").format(THUMBNAIL=project.THUMBNAIL))
                return

            def make(root):
                kid = edit.add_compound(root, static=True)
                root["compounds"][kid]["name"] = project.THUMBNAIL
                return kid
            kid = self.apply_root("自己做縮圖", make)
        else:
            kid = next(k for k, c in self.proj["compounds"].items() if c is comp)
        if self.path:
            thumbnail.turn_on(self.path)
        if kid:
            self.open_compound_entry(kid)
            self.statusBar().showMessage(tr("在「{THUMBNAIL}」裡做縮圖：每次儲存都會用它的畫面更新縮圖").format(THUMBNAIL=project.THUMBNAIL), 6000)

    def apply_thumbnail_compound(self):
        """套用縮圖: the _thumbnail compound is the thumbnail again (after the project manager's 拿掉縮圖)."""
        if not self.path:
            QMessageBox.information(self, tr("專案縮圖"), tr("先儲存專案，才能替它做縮圖。"))
            return
        thumbnail.turn_on(self.path)
        self.update_thumbnail(said=tr("已用「{THUMBNAIL}」的畫面當專案縮圖").format(THUMBNAIL=project.THUMBNAIL))

    def update_thumbnail(self, said=None):
        """After a save: draw the _thumbnail static compound (if any) into the thumbnail."""
        try:
            what = thumbnail.wanted(self.proj, self.path)
            if what == "compound":
                self.draw_thumbnail(thumbnail.compound_view(self.proj, project.thumbnail_compound(self.proj)), 0,
                                    self.path, said, compound=True)
        except Exception as exc:                          # a thumbnail must never spoil a save
            self.statusBar().showMessage(tr("縮圖沒有更新：{exc}").format(exc=exc), 6000)
            return
        if what == "not static":
            self.statusBar().showMessage(tr("「{THUMBNAIL}」不是靜態複合片段，沒有拿來做縮圖").format(THUMBNAIL=project.THUMBNAIL), 6000)

    def draw_thumbnail(self, view, frame, path, said=None, compound=False):
        """Have frame `frame` of view drawn into the thumbnail of the project file path, on the
        preview's render thread; said: the status bar's words once it is saved. What follows a
        sound is waited for while it is being measured."""
        cache, worker = self.cache_dir(), self.player.worker

        def job(renderer):
            video = renderexport._Video(view["fps"], *thumbnail.draw_size(view))
            why = None
            try:
                img = thumbnail.draw(renderer, view, frame, video, cache)
                if compound and thumbnail.is_off(path):
                    return                             # (taken away while it was waiting)
                thumbnail.save_image(img, path)
            except Exception as exc:
                why = str(exc)
            finally:
                video.close()
            try:
                self.taskCall.emit(self._thumbnail_drawn, (why, said))
            except RuntimeError:                       # (the window is gone)
                pass

        self.thumb_waiting[path] = lambda: worker.queue_side(("thumbnail", path), job)
        meter = self.sound_meter
        if soundmeter.wanted(self.proj) and not meter.running and (meter.timer.isActive() or soundmeter.plan(self.proj).stale()):
            meter.timer.stop()
            meter.look()                               # (now, rather than once the edits have rested)
        self._thumbnails_ready()

    def _thumbnails_ready(self):
        """Hand over the thumbnails that were waiting for a sound to be measured, once none is."""
        if self.sound_meter.running and soundmeter.wanted(self.proj or {}):
            return
        waiting, self.thumb_waiting = self.thumb_waiting, {}
        for path, submit in waiting.items():
            if path == self.path:                      # (another project's sound is no longer measured)
                submit()

    def _thumbnail_drawn(self, result):
        why, said = result
        if why is not None:
            self.statusBar().showMessage(tr("縮圖沒有更新：{why}").format(why=why), 8000)
        elif said:
            self.statusBar().showMessage(said, 4000)

    def _thumb_video(self, path, us, w, h):
        """Video pictures for what is drawn while the interface waits, a clip at a time (轉成路徑片段; the layers' small pictures are read
        in the background: layervideos.py): from the media engine; without one, from a stream ended again at once."""
        inf = videoreader.info(path) or {}
        if inf.get("fields") or not upright.mlt_can(path, inf.get("turn"), True):
            video = renderexport._Video(self.proj["fps"], 1920, 1080)
            try:
                return video(path, us, w, h)
            finally:
                video.close()
        if not mltlib.ENABLED:
            if self._thumb_engine is None:
                self._thumb_engine = renderexport._Video(self.proj["fps"], 1920, 1080)
            try:
                return self._thumb_engine(path, us, w, h)
            finally:
                self._thumb_engine.readers.close()
        try:
            if self._thumb_engine is None:
                self._thumb_engine = EngineClient(1920, 1080)
            k = min(1.0, (1920 * 1080 / max(1, w * h)) ** 0.5)
            px, rw, rh = self._thumb_engine.media_frame(path, us, self.proj["fps"], max(1, int(w * k)), max(1, int(h * k)))
            return QImage(px, rw, rh, rw * 4, QImage.Format_RGBA8888).copy()
        except Exception:
            return None

    def ensure_project(self):
        """Media goes into a project folder, so there has to be a project first."""
        return bool(self.proj) or self.new_project()

    def new_project(self, location=None):
        if not self.maybe_save():
            return False
        dlg = NewProjectDialog(self, location or self.default_location(), place=False)
        values = closedwindows.answer(dlg, lambda d: d.values())
        if values is None:
            return False
        _, _, w, h, fps = values
        was, self.path = self.path, None                # nothing is written until 儲存 (Ctrl+S) asks where
        if not self.set_project(project.new(w, h, fps)):
            self.path = was
            return False
        self.new_location = location                    # (the first save offers it)
        return True

    def open_loaded(self, proj, path):
        """Whether it was opened (the user may back out when its media are missing)."""
        was, self.path = self.path, path
        if not self.set_project(proj):
            self.path = was
            return False
        self.remember(path)
        return True

    def import_draft(self):
        if not self.maybe_save():
            return
        fn, _ = QFileDialog.getOpenFileName(self, tr("匯入剪映草稿（已解密的 draft_content）"), "",
                                            "Jianying draft (*.json)")
        if fn:
            self.import_draft_file(fn)

    def import_draft_file(self, fn):
        try:
            proj, warnings = jianying.import_draft(fn)
        except Exception as exc:
            QMessageBox.critical(self, tr("匯入失敗"), str(exc))
            return
        guess = os.path.basename(os.path.dirname(os.path.abspath(fn))) or tr("剪映草稿")
        dlg = NewProjectDialog(self, self.default_location(), guess, (proj["width"], proj["height"], proj["fps"]),
                               tr("匯入剪映草稿"))
        values = closedwindows.answer(dlg, lambda d: d.values())
        if values is None:
            return
        location, name = values[:2]
        location = missing_folder.settle(self, tr("無法建立專案"), location, lambda d: os.makedirs(d, exist_ok=True)) or location
        try:
            os.makedirs(location, exist_ok=True)
            path = workspace.adopt(proj, location, name)
        except Exception as exc:
            QMessageBox.critical(self, tr("無法建立專案"), str(exc))
            return
        # pictures exported from a Lunacy design beside the draft become its frames' 靜態元件
        n, more = lunacy.swap_pictures(proj, workspace.media_dir(workspace.root_of(path)),
                                       jianying.lunacy_roots(os.path.dirname(os.path.abspath(fn))))
        warnings = list(warnings) + more
        if n:
            workspace.save(proj, path, backup=False)
        if not self.open_loaded(proj, path):
            return
        if warnings:
            QMessageBox.information(self, tr("匯入完成"), tr("部分內容無法匯入：\n") + "\n".join(sorted(set(warnings))))

        # the draft's media stay where they are: the library's copy button brings them in

    EDL_RATES = ("23.976", "24", "25", "29.97", "30", "50", "59.94", "60")

    def import_interchange(self, key):
        """交換專案 ▸ 匯入 …: another editor's timeline file (interchange.FORMATS) as a new project, made as 匯入剪映草稿 makes
        one (name and place asked, the media left where they are)."""
        if not self.maybe_save():
            return
        _, name, filt, _ext, _mod = interchange.BY_KEY[key]
        fn, _ = QFileDialog.getOpenFileName(self, tr("匯入 {name}…").format(name=name), "", filt)
        if not fn:
            return
        fps = None
        if key == "edl" and interchange.edl.stated_fps(fn) is None:      # (an EDL does not say its frame rate)
            rate, ok = QInputDialog.getItem(self, tr("EDL 的幀率"), tr("這個 EDL 是用幾 fps 剪的？"), self.EDL_RATES,
                                            self.EDL_RATES.index("30"), False)
            if not ok:
                return
            fps = float(rate)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            proj, warnings = interchange.import_file(fn, key, fps=fps)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, tr("匯入失敗"), str(exc))
            return
        QApplication.restoreOverrideCursor()
        guess = os.path.splitext(os.path.basename(fn))[0] or name
        dlg = NewProjectDialog(self, self.default_location(), guess, (proj["width"], proj["height"], proj["fps"]),
                               tr("匯入 {name}…").format(name=name))
        values = closedwindows.answer(dlg, lambda d: d.values())
        if values is None:
            return
        location, pname = values[:2]
        location = missing_folder.settle(self, tr("無法建立專案"), location, lambda d: os.makedirs(d, exist_ok=True)) or location
        try:
            os.makedirs(location, exist_ok=True)
            path = workspace.adopt(proj, location, pname)
        except Exception as exc:
            QMessageBox.critical(self, tr("無法建立專案"), str(exc))
            return
        if not self.open_loaded(proj, path):
            return
        if warnings:
            QMessageBox.information(self, tr("匯入完成"), tr("部分內容無法匯入：\n") + "\n".join(warnings))

    def export_interchange(self, key):
        """交換專案 ▸ 匯出 …: the tab shown (the timeline, or a compound open in a tab of its own) as another editor's
        timeline file; what that file cannot hold is listed afterwards."""
        if not self.proj:
            return
        _, name, filt, ext, _mod = interchange.BY_KEY[key]
        tab = self.current_tab()
        kid = tab[len(OPEN_PREFIX):] if tab.startswith(OPEN_PREFIX) else None
        comp = self.proj["compounds"].get(kid) if kid else None
        level_id = kid if comp is not None and not comp.get("static") else None
        base = workspace.project_name(self.path) if self.path else "KiaseCut"
        if level_id or len(project.timelines(self.proj)) > 1:
            base += f" - {project.timeline(self.proj, level_id).get('name') or tr('複合片段')}"
        folder = (self.default_export_dir() or workspace.exports_dir(self.root)) if self.root else os.path.expanduser("~")
        fn, _ = QFileDialog.getSaveFileName(self, tr("匯出 {name}…").format(name=name),
                                            os.path.join(folder, re.sub(r'[\\/:*?"<>|\n]+', "_", base) + ext), filt)
        if not fn:
            return
        if not os.path.splitext(fn)[1]:
            fn += ext
        try:
            left = interchange.export(self.proj, fn, key, level_id)
        except Exception as exc:
            QMessageBox.critical(self, tr("匯出失敗"), str(exc))
            return
        self.statusBar().showMessage(tr("已匯出 {path}").format(path=fn), 4000)
        if left:
            QMessageBox.information(self, tr("匯出完成"), tr("這些沒有帶過去：\n") + "\n".join(left))

    def import_lunacy(self):
        """匯入 Lunacy 設計檔: every frame of a .free file as a 靜態元件 of the project (the 複合片段 tab lists them)."""
        fn, _ = QFileDialog.getOpenFileName(self, tr("匯入 Lunacy 設計檔"), "", "Lunacy (*.free)")
        if not fn:
            return
        try:
            doc = lunacy.read(fn)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            QMessageBox.critical(self, tr("匯入失敗"), str(exc))
            return
        media = self.asset_media_dir()
        got = self.apply_root("匯入 Lunacy 設計檔", lambda root: lunacy.import_file(root, doc, media))
        ids, warnings = got or ([], [])
        self.statusBar().showMessage(tr("已匯入 {n} 個靜態元件").format(n=len(ids)), 4000)
        if warnings:
            QMessageBox.information(self, tr("匯入完成"), tr("部分內容無法匯入：\n") + "\n".join(sorted(set(warnings))))

    def design_links(self):
        """The window's link to KiaseDesign files (designlink.DesignLinks), made when first needed."""
        if self._design_links is None:
            from .designlink import DesignLinks
            self._design_links = DesignLinks(self)
        return self._design_links

    def design_link_action(self, kid, action):
        """A linked compound's 在 KiaseDesign 中編輯 ("edit"), 重新連結 ("relink"), 中斷連結 ("unlink") or 還原已刪除的圖層
        ("restore"); a static compound's 匯出成 KiaseDesign 設計檔 ("export")."""
        links = self.design_links()
        {"edit": links.edit_in_design, "relink": links.relink, "unlink": links.unlink, "restore": links.restore,
         "export": links.export}[action](kid)

    def open_project(self):
        if not self.maybe_save():
            return False
        fn, _ = QFileDialog.getOpenFileName(self, tr("開啟專案"), self.default_location(),
                                            tr("KiaseCut 專案 (*.kiasecut.json *.tesetoa.json)"))
        if fn:
            return self.open_path(fn)
        return False

    def open_path(self, fn):
        try:
            proj = project.load(fn)
        except project.TooNew as exc:
            too_new_box(self, fn, exc)
            return False
        except Exception as exc:
            QMessageBox.critical(self, tr("無法開啟專案"), f"{fn}\n{exc}")
            return False
        old_format = "info" not in proj
        workspace.opened(proj, fn)
        self.show_compile_progress(proj)
        if recovery.lies_in(self.autosave_dir, fn):
            was, self.path = self.path, None             # an autosave is an unsaved project: saved where it lies, it would be
            if not self.set_project(proj):               # removed later as an old autosave (recovery.prune)
                self.path = was
                self.close_compile_progress()
                return False
            self.dirty = True
            self._update_title()
        elif not self.open_loaded(proj, fn):
            self.close_compile_progress()
            return False
        newer_note(self, proj)
        repaired_note(self, fn)
        if old_format and self.root and library.external_media(proj, self.root):
            self.collect_external(ask=True)
        return True

    # the filters' shaders are compiled ahead by a process of their own (prewarm.py) ------------------------------------
    def start_prewarm(self):
        if not prewarm.allowed():
            return
        self.prewarm = prewarm.Prewarm(busy=self.prewarm_busy, card=lambda: self.player.worker.card)
        if self.proj is not None:
            self.prewarm.project(self.proj)
        if self.ulib:
            self.prewarm.user_filters([it["path"] for it in self.ulib.lib("filters")["items"]])
        self.prewarm.builtins()

    def save_project(self, save_as=False):
        if not self.proj:
            return False
        self.settle()
        if not self.path:
            if not self.new_location_for_unsaved():
                return False
        elif save_as:
            old = workspace.project_name(self.path)
            name, ok = QInputDialog.getText(self, tr("另存新檔"), tr("專案檔名稱"),
                                            text=old + " 2")
            name = workspace.safe_name(name, "")
            if not ok or not name:
                return False
            fn = workspace.project_file(self.root, name)
            if os.path.exists(fn) and not questions.question(self, "overwrite_project", tr("覆蓋"), tr("「{name}」已經存在，要覆蓋嗎？").format(name=name)):
                return False
            self.path = fn
        self.proj["view"] = self.view_state()
        try:
            workspace.save(self.proj, self.path)
        except OSError as exc:
            QMessageBox.critical(self, tr("儲存失敗"), str(exc))
            return False
        self.dirty = False
        self._session(autosave=None)
        self.remember(self.path)
        self._update_title()
        self.statusBar().showMessage(tr("已儲存"), 3000)
        self.update_thumbnail()
        return True

    def new_location_for_unsaved(self):
        """A project without a folder (made by a tool): ask where its folder goes."""
        dlg = NewProjectDialog(self, getattr(self, "new_location", None) or self.default_location(), tr("新專案", "name"),
                               (self.proj["width"], self.proj["height"], self.proj["fps"]), tr("儲存專案"), imported=False)
        values = closedwindows.answer(dlg, lambda d: d.values())
        if values is None:
            return False
        location, name = values[:2]
        location = missing_folder.settle(self, tr("無法建立專案"), location, lambda d: os.makedirs(d, exist_ok=True)) or location
        try:
            os.makedirs(location, exist_ok=True)
            self.path = workspace.adopt(self.proj, location, name)
        except Exception as exc:
            QMessageBox.critical(self, tr("無法建立專案"), str(exc))
            return False
        self.root = workspace.root_of(self.path)
        self.collect_external(ask=False, resave=True)
        self.watch_media()
        return True

    def show_project_info(self):
        if not self.proj:
            return
        self._tick()
        mroot = workspace.media_dir(self.root) if self.root else None
        items = library.lib(self.proj)["items"]
        n_clips = sum(1 for _ in project.all_clips(self.proj))
        size = workspace.show_size(workspace.folder_size(mroot)) if mroot and os.path.isdir(mroot) else "—"
        stats = (tr("{n} 個複合片段，{n_clips} 個片段\n素材庫 {n2} 個檔案（Media 資料夾 {size}）\n長度 {v}").format(n=len(self.proj.get('compounds') or {}), n_clips=n_clips, n2=len(items), size=size, v=timecode(self.proj['duration_us'], self.proj['fps'])))
        dlg = ProjectInfoDialog(self, self.proj, self.path, stats)
        dlg.openFolder.connect(lambda: self.reveal(None))
        dlg.exec()                                       # (closed with Esc too: the text is kept)
        info = workspace.info(self.proj)
        new = dlg.values()
        if any(info.get(k) != v for k, v in new.items()):
            info.update(new)
            self.dirty = True
            self._update_title()

    def _tick(self):
        """Every few seconds: add the time the window was in use to the project's time spent."""
        now = time.monotonic()
        dt, self._last_tick = min(now - self._last_tick, 30.0), now
        if self.proj and self.isActiveWindow():
            info = workspace.info(self.proj)
            info["time_spent_s"] = round(float(info.get("time_spent_s", 0)) + dt, 1)

    def _session(self, **fields):
        """Tell this program's session file (recovery.py) which project is open and its newest
        autosave (None: nothing unsaved to bring back)."""
        if self.autosave_dir:
            recovery.note(self.autosave_dir, project=self.path, **fields)

    def _autosave(self):
        """Every few minutes: unsaved changes go to the autosave folder (recovery.py), from
        where the next start offers them back if this program ends unexpectedly."""
        if not (self.autosave_dir and self.proj and self.dirty):
            return
        self.proj["view"] = self.view_state()
        state = project.dumps(self.proj)
        if state == self._autosaved:
            return
        try:
            recovery.autosave(self.autosave_dir, self.proj, self.path, self.autosave_limit())
            self._autosaved = state
        except OSError as exc:
            self.statusBar().showMessage(tr("自動存檔失敗：{exc}").format(exc=exc), 6000)

    def begin_session(self):
        """At start: this program's session in the autosave folder (~/Documents/KiaseCut/auto-save)."""
        self.autosave_dir = self.autosave_folder()
        try:
            recovery.begin(self.autosave_dir)
        except OSError:
            self.autosave_dir = None

    def offer_recovery(self):
        """At start: a program that ended unexpectedly left unsaved changes in an autosave;
        offer to open them (as unsaved changes of their project). Whether it was opened."""
        if not self.autosave_dir:
            return False
        found = recovery.crashed(self.autosave_dir)
        if not found:
            return False
        session, data = found[0]                         # (others are offered at the next start)
        save, path = data["autosave"], data.get("project")
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(save)))
        box = QMessageBox(QMessageBox.Warning, tr("回復自動存檔"),
                          tr("KiaseCut 上次沒有正常結束，留下了尚未儲存的修改。\n\n專案：{v}\n自動存檔時間：{when}\n\n要打開自動存檔的內容嗎？打開後記得儲存（Ctrl+S）。").format(v=recovery.stem(path), when=when), parent=self)
        yes = box.addButton(tr("回復"), QMessageBox.AcceptRole)
        box.addButton(tr("不要"), QMessageBox.RejectRole)
        box.setDefaultButton(yes)
        box.exec()
        recovery.forget(session)
        if box.clickedButton() is not yes:
            return False                                 # (the file stays in the folder, within the limit)
        try:
            there = bool(path) and os.path.exists(path)      # (an autosave: its project file is what Backup/ keeps)
            proj = project.load(save, keep_original=there, stands_for=path if there else None)
        except project.TooNew as exc:
            too_new_box(self, save, exc)
            return False
        except Exception as exc:
            QMessageBox.critical(self, tr("無法回復"), f"{save}\n{exc}")
            return False
        if path and os.path.exists(path):
            if not self.open_loaded(proj, path):
                return False
        else:                                            # its folder is gone: an unsaved project
            was, self.path = self.path, None
            if not self.set_project(proj):
                self.path = was
                return False
        self.dirty = True
        self._session(autosave=save)                     # (still unsaved: kept for another time)
        self._update_title()
        self.statusBar().showMessage(tr("；").join(w for w in (tr("已從自動存檔回復（{when}）：記得儲存").format(when=when), self.uprights.told) if w), 12000)
        newer_note(self, proj)
        return True
