"""LiveWindow: KiaseCut's main window as KiaseLive's editor (editor.py)."""
import json
import os
import zipfile

from PySide6.QtCore import QEvent, QSettings, Qt, QTimer
from PySide6.QtNetwork import QLocalServer
from PySide6.QtGui import QAction, QCursor
from PySide6.QtWidgets import QFileDialog, QMenu, QMessageBox

from kiasecut import components, edit, project, textvars, workspace
from kiasecut.i18n import N_, tr
from kiasecut.session import OPEN_PREFIX
from kiasecut.ui.main_window import MainWindow
from kiasecut.ui.window_common import too_new_box

from . import pack, scenes, show, texts
from .editor import server_name

WRITE_MS = 250                             # an edit is written this long after the last one
# the menu items a live scene has no use for: other projects (this one is OBS's scene collection's), exports, sound (OBS gets none yet),
# and what is about time: a scene is a static compound (靜態片段), its layers have no start and no end
HIDDEN = {N_("專案管理器…"), N_("新專案…"), N_("開啟專案…"), N_("最近的專案"), N_("另存新檔…"), N_("把目前畫面設為專案縮圖"), N_("自己做縮圖"),
          N_("匯入剪映草稿…"), N_("匯出影片…"), N_("匯出目前畫面…"), N_("交換專案"), N_("匯出"), N_("自動字幕…"),
          N_("分割"), N_("波紋向左裁剪（後面的片段補上）"), N_("波紋向右裁剪（後面的片段補上）"), N_("向左裁剪（刪掉播放頭之前）"),
          N_("向右裁剪（刪掉播放頭之後）"), N_("頭尾對齊拍子"), N_("切換 BPM 對齊"), N_("進階對齊編輯器…"), N_("打亂順序"),
          N_("波紋刪除（後面的片段補上空隙）"), N_("新增 Audio Visualizer"), N_("清除空軌道"), N_("展開複合片段到時間線"), N_("新增效果片段（在播放頭）"),
          N_("儲存目前佈局"), N_("另存為新佈局…"), N_("開啟佈局資料夾"), N_("下一個佈局"), N_("上一個佈局"), N_("關閉目前分頁")}
KEPT_OF_PLAY = {N_("全螢幕預覽"), N_("返回上一層")}
TIME_PANELS = {"curves", "beats", "subtitles", "timeline", "keysheet", "subtitle_list", "transitions"}


class LiveSettings:
    """KiaseCut's settings (theme, keys, habits: the same here), but for what is about this window: that is kept apart, so that neither
    program moves the other's panels."""
    OWN = ("layout", "recent", "project_dir", "preview_", "play_", "show_", "still_spec", "export_spec", "node_export_spec")

    def __init__(self, shared, own):
        self.shared, self.own = shared, own

    def _of(self, key):
        return self.own if key.startswith(self.OWN) and key not in ("preview_gl", "preview_direct", "preview_proxy") else self.shared

    def value(self, key, *more):
        return self._of(key).value(key, *more)

    def setValue(self, key, value):
        self._of(key).setValue(key, value)

    def remove(self, key):
        self._of(key).remove(key)

    def contains(self, key):
        return self._of(key).contains(key)

    def allKeys(self):
        return [k for s in (self.shared, self.own) for k in s.allKeys() if self._of(k) is s]

    def sync(self):
        self.shared.sync()
        self.own.sync()


class LiveWindow(MainWindow):
    APP_ID = "KiaseCut.KiaseLive"          # (the task bar's: a program of its own)
    MORE_TOOLS = (("time", "clock", N_("時間：加一個會自己走的時間（系統時間、持續時間）"), "time_menu"),)       # (after the tool strip's 文字)
    ask = None                             # what it is started with (editor.parse)
    _dirty = False
    _writer = None

    def settings(self):
        return LiveSettings(super().settings(), QSettings("KiaseCut", "KiaseLive"))

    # -- what is not here ---------------------------------------------------------------------------------
    def _menus(self):
        texts.add()
        self.inspector.live = True
        super()._menus()
        hidden, kept = {tr(t) for t in HIDDEN}, {tr(t) for t in KEPT_OF_PLAY}

        def off(a):
            a.setVisible(False)
            a.setEnabled(False)            # (its key too)

        def hide(menu):
            for a in menu.actions():
                if a.text() in hidden or a.menu() is self.layout_menu:
                    off(a)
                elif a.text() == tr("播放(&P)"):
                    for b in a.menu().actions():
                        if b.text() not in kept:
                            off(b)
                elif a.menu() is not None:
                    hide(a.menu())
        hide(self.menuBar())
        m = self.menuBar().actions()[0].menu()
        first = next(a for a in m.actions() if a.text() == tr("匯入剪映草稿…"))
        for text, fn in ((N_("匯入場景…"), self.import_scene), (N_("匯出場景…"), self.export_scene)):
            a = QAction(tr(text), self)
            a.triggered.connect(lambda *_a, fn=fn: fn())
            m.insertAction(first, a)
        for menu in [a.menu() for a in self.menuBar().actions() if a.menu()]:
            after = [a for a in menu.actions() if a.text() == tr("新增文字")]
            if after:
                sub = QMenu(tr("新增時間"), menu)
                self._fill_times(sub)
                acts = menu.actions()
                menu.insertMenu(acts[acts.index(after[0]) + 1], sub)
        for a in self.page_bar.actions():                # (one page: 製圖)
            if self.page_bar.widgetForAction(a) is self.page_tabs:
                a.setVisible(False)
        self.compounds._create_actions = self._create_scene_actions
        fill = self.compounds.set_project

        def filled(proj, open_path=()):
            fill(proj, open_path)
            tree = self.compounds.tree
            for i in range(tree.topLevelItemCount()):    # (the timeline every project has: nothing is on it here)
                it = tree.topLevelItem(i)
                if self.is_fit((it.data(0, Qt.UserRole) or (None, None))[1]):
                    it.setHidden(True)
        self.compounds.set_project = filled

    def _fill_times(self, menu):
        for source in textvars.RUNNING:
            menu.addAction(tr(textvars.SOURCES[source]), lambda s=source: self.do_time(s))

    def time_menu(self):
        """The tool strip's button for 新增時間."""
        menu = QMenu(self)
        self._fill_times(menu)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(QCursor.pos())

    def do_time(self, source):
        """新增時間: a text layer that shows the computer's clock, or how long the scene has shown."""
        if self.proj:
            self.apply("新增時間", edit.add_time, self.edge_us(), source, select=lambda c: c["id"])

    def _create_scene_actions(self, menu):
        for text, kind in ((N_("新增靜態複合片段"), "static"), (N_("新增靜態元件"), "static_component")):
            menu.addAction(tr(text), lambda k=kind: self.create_from_panel(k))

    def _fill_panel_actions(self):
        super()._fill_panel_actions()
        titles = {tr(self.panels.spec.titles[k]) for k in TIME_PANELS if k in self.panels.spec.titles}
        for a in self.panel_actions:
            a.setVisible(a.text() not in titles)

    def set_page(self, _i):
        super().set_page(2)

    def restore_workspace(self, ws):
        """(The project's panels are the 製圖 page's: there is no other.)"""
        ws = dict(ws) if isinstance(ws, dict) else {}
        for k in ("layout", "page", "panels"):
            ws.pop(k, None)
        if "retouch" in ws:
            ws["panels"] = ws.pop("retouch")
        super().restore_workspace(ws)

    def _update_title(self):
        super()._update_title()
        name = workspace.title_of(self.proj, self.path) if self.proj else ""
        self.setWindowTitle("KiaseLive" + (f" — {name}" if name else ""))

    # -- the picture moves as in OBS -------------------------------------------------------------------------
    def snapshot(self, *args, **more):
        """The open scene with the time running, as a source shows it (show.view_of), when something in it moves."""
        v = super().snapshot(*args, **more)
        if self.editing_static():
            tracks = components._stretch(v["tracks"], show.ENDLESS_US)
            clocks = show.clock_texts(tracks)
            if clocks or not show.is_still(dict(v, tracks=tracks)):
                v["tracks"], v["live"] = tracks, True
                if clocks and show.is_still(dict(v, tracks=tracks), clocks):
                    v["live_fps"] = show.clock_fps(clocks)
        return v

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.WindowStateChange and getattr(self, "player", None) is not None:
            self.player.worker.set_live(not self.isMinimized())

    # -- the project ----------------------------------------------------------------------------------------
    def start(self, _argv):
        self.serve(self.ask["project"])
        self.set_page(2)
        self.show()
        QTimer.singleShot(0, lambda: self.show_scene(self.ask))
        self.start_prewarm()

    def show_scene(self, ask):
        """The scene asked for, made when the project - or it - is not there yet."""
        if self.proj is None:
            path = ask["project"]
            try:
                if not os.path.exists(path):
                    scenes.create(path, ask["scene"], ask["name"], ask["width"], ask["height"], ask["fps"])
                else:                      # (before it is opened: no undo takes the scene itself away)
                    proj = project.load(path)
                    if scenes.ready(proj, ask["scene"], ask["name"]):
                        workspace.save(proj, path)
                        scenes.write_index(proj, path)
            except Exception as exc:       # (one that cannot be read is told about as it is opened)
                if not os.path.exists(path):
                    QMessageBox.critical(self, tr("無法建立專案"), str(exc))
                    return
            if not self.open_path(path):
                return
            self.set_page(2)
        elif not (self.proj["compounds"].get(ask["scene"]) or {}).get("static"):
            self.apply_root("新增靜態複合片段", scenes.ready, ask["scene"], ask["name"])
        self.open_in_tab(ask["scene"])

    # -- a scene as a file (pack.py) ----------------------------------------------------------------------------
    def tab_scene(self):
        """The id of the scene whose tab is open (one of its layers may be open in it), or None."""
        key = self.current_tab() if self.proj else None
        kid = key[len(OPEN_PREFIX):] if isinstance(key, str) and key.startswith(OPEN_PREFIX) else None
        return kid if (self.proj or {}).get("compounds", {}).get(kid, {}).get("static") else None

    def _with_progress(self, label, work, done):
        job = object()
        self.status.task(job, label, 0.0)

        def step(p):
            if job in self.status.tasks:
                self.status.task(job, label, p)

        def end(result):
            self.status.task_done(job)
            done(result)

        def failed(message):
            self.status.task_done(job)
            QMessageBox.critical(self, label, message)
        self.run_task(work, end, failed, step)

    def export_scene(self, path=None):
        kid = self.tab_scene()
        if kid is None:
            self.statusBar().showMessage(tr("先打開要匯出的場景"), 5000)
            return
        self.settle()
        name = self.proj["compounds"][kid].get("name") or "KiaseLive"
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, tr("匯出場景"), workspace.safe_name(name) + pack.EXT, tr("KiaseLive 場景 (*.klive)"))
            if not path:
                return
            if not path.lower().endswith(pack.EXT):
                path += pack.EXT
        gathered, missing = pack.gather(self.proj, kid)

        def done(_):
            self.statusBar().showMessage(tr("已匯出場景「{name}」").format(name=name), 5000)
            if missing:
                QMessageBox.warning(self, tr("匯出場景"), tr("這些檔案找不到，沒有放進去：\n") + "\n".join(missing))
        self._with_progress(tr("匯出場景"), lambda progress: pack.write(gathered, path, progress), done)

    def import_scene(self, path=None):
        if self.proj is None:
            return
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, tr("匯入場景"), "", tr("KiaseLive 場景 (*.klive)"))
            if not path:
                return
        root, into = self.root, self.tab_scene()

        def work(progress):
            try:
                return pack.read(path, root, progress)
            except project.TooNew as exc:
                return exc
            except (pack.PackError, OSError, zipfile.BadZipFile) as exc:
                return str(exc)

        def done(got):
            if isinstance(got, project.TooNew):
                too_new_box(self, path, got)
            elif isinstance(got, str):
                QMessageBox.critical(self, tr("匯入場景"), got)
            elif self.root == root:
                kid = self.apply_root("匯入場景", pack.merge, *got, into)
                if kid:
                    self.open_in_tab(kid)
                    self.request_sync(300)       # (its files are in Media now)
                    self.statusBar().showMessage(tr("已匯入場景「{name}」").format(name=self.proj["compounds"][kid]["name"]), 5000)
        self._with_progress(tr("匯入場景"), work, done)

    def remember(self, path):
        """(Not among KiaseCut's recent projects: it is OBS's.)"""

    # -- it saves itself --------------------------------------------------------------------------------------
    @property
    def dirty(self):
        return self._dirty

    @dirty.setter
    def dirty(self, on):
        self._dirty = bool(on)
        if on:
            if self._writer is None:
                self._writer = QTimer(self, singleShot=True, interval=WRITE_MS)
                self._writer.timeout.connect(self.write_now)
            self._writer.start()

    def write_now(self):
        """The project as it is, to its file: what OBS shows follows. Whether it could be written."""
        if self._writer is not None:
            self._writer.stop()
        if self.proj is None or not self.path:
            return True
        self.proj["view"] = self.view_state()
        try:
            workspace.save(self.proj, self.path)
            scenes.write_index(self.proj, self.path)
        except OSError as exc:
            self.statusBar().showMessage(tr("儲存失敗") + "：" + str(exc), 8000)
            self._writer and self._writer.start(2000)    # (once more: another program may have had the file)
            return False
        self._dirty = False
        return True

    def save_project(self, save_as=False):
        if not self.proj:
            return False
        self.settle()
        if not self.write_now():
            return False
        self.statusBar().showMessage(tr("已儲存"), 3000)
        return True

    def maybe_save(self):
        if self._dirty and not self.save_project():
            return super().maybe_save()    # (it cannot be written: ask, as KiaseCut does)
        return True

    def closeEvent(self, e):
        if self.proj is not None:
            self.settle()
            if not self.close_project():
                e.ignore()
                return
        super().closeEvent(e)              # (without a project: the window closes, no project manager)

    # -- asked again while it is open -------------------------------------------------------------------------
    def serve(self, path):
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._asked)
        QLocalServer.removeServer(server_name(path))
        self.server.listen(server_name(path))

    def _asked(self):
        s = self.server.nextPendingConnection()

        def read():
            if not s.canReadLine():
                return
            ask = json.loads(bytes(s.readLine().data()).decode("utf-8"))
            s.write(b"ok\n")
            s.flush()
            s.disconnectFromServer()
            if self.isMinimized():
                self.showNormal()
            self.raise_()
            self.activateWindow()
            self.show_scene(ask)
        s.readyRead.connect(read)
        read()
