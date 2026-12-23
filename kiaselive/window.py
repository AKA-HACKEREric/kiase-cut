"""LiveWindow: KiaseCut's main window as KiaseLive's editor (editor.py)."""
import json
import os

from PySide6.QtCore import QEvent, QSettings, Qt, QTimer
from PySide6.QtNetwork import QLocalServer
from PySide6.QtWidgets import QMessageBox

from kiasecut import components, project, workspace
from kiasecut.i18n import N_, tr
from kiasecut.ui.main_window import MainWindow

from . import scenes, show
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
    ask = None                             # what it is started with (editor.parse)
    _dirty = False
    _writer = None

    def settings(self):
        return LiveSettings(super().settings(), QSettings("KiaseCut", "KiaseLive"))

    # -- what is not here ---------------------------------------------------------------------------------
    def _menus(self):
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
            if not show.is_still(dict(v, tracks=tracks)):
                v["tracks"], v["live"] = tracks, True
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
