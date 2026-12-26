"""自動字幕… of the main window: asks (autosub_dialog.py), and puts the words into the timeline or compound they were asked for in -
which need not be the one that is open once they come: 在背景下載 lets the user go on working. One at a time goes on in the background;
asked for again meanwhile, it says so and offers to stop it."""
import copy

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QMessageBox

from .. import edit, project
from ..i18n import tr
from . import ask, closedwindows
from .autosub_dialog import AutoSubDialog


def level_of(root, kid):
    """The tracks owner with the id kid (MainWindow.level_key) in project root: the project itself for the open timeline, else the
    timeline's or compound's entry; None when it is gone."""
    return root if kid == root["active_timeline"] else root["compounds"].get(kid)


class AutoSubtitles(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.dialog = None                               # the one that goes on in the background

    def say(self, text, ms=8000):
        self.win.statusBar().showMessage(text, ms)

    def open(self):
        win = self.win
        if self.dialog is not None:
            self.ask_to_stop()
            return
        clips = [c for c in win.timeline.selected_clips_primary_first() if edit.has_sound(c) and c.get("media")]
        if not win.proj or not clips:
            self.say(tr("先在時間軸上選取有聲音的片段"), 3000)
            return
        win.watch_downloads()
        kid = win.level_key()
        dlg = AutoSubDialog(clips, win.container()["tracks"], lambda ids: self.clips(kid, ids), win)
        dlg.resultReady.connect(lambda items, track: self.put(kid, items, track))
        dlg.note.connect(self.say)
        dlg.exec()
        if dlg.behind:
            self.dialog = dlg
            dlg.destroyed.connect(self._gone)
            del dlg                                      # (it may be done, and deleted, while the notice is read)
            ask.notice(win, "background_download", tr("在背景下載"),
                       tr("模型會在背景繼續下載，可以在「設定 ▸ 下載」看進度。下載好之後會自動開始辨識，做好的字幕會放到時間軸上。"))

    def _gone(self, *_):
        self.dialog = None

    def ask_to_stop(self):
        box = QMessageBox(QMessageBox.Information, tr("自動字幕"),
                          tr("已經有一個自動字幕在背景進行：{state}").format(state=self.dialog.status.text()), parent=self.win)
        stop = box.addButton(tr("停止"), QMessageBox.DestructiveRole)
        go_on = box.addButton(tr("繼續"), QMessageBox.RejectRole)
        box.setDefaultButton(go_on)
        box.setEscapeButton(go_on)
        box.exec()
        if box.clickedButton() is stop and self.dialog is not None:      # (None: it was done while this was asked)
            closedwindows.end(self.win, [self.dialog], downloads_too=True)
            self.say(tr("自動字幕停止了"), 4000)

    def clips(self, kid, ids):
        """The clips ids of level kid as they are now, copied (they are read on a thread); those that are gone are left out."""
        level = level_of(self.win.proj, kid)
        out = []
        for cid in ids if level is not None else ():
            try:
                out.append(copy.deepcopy(edit.find(level, cid)[1]))
            except edit.EditError:
                continue
        return out

    def put(self, kid, items, track):
        """The words, put into level kid (one undo step), whichever is open."""
        win = self.win
        level = level_of(win.proj, kid) if win.proj else None
        if level is None:
            self.say(tr("自動字幕做好了，但原本的時間線已經不在，沒有放進去"), 10000)
            return

        def add(root):
            node = level_of(root, kid)
            made = edit.add_subtitles(node, items, track)
            if node is not root:
                node["duration_us"] = max(node.get("duration_us") or 0, project.end_us(node["tracks"]))
            return made
        made = win.apply_root("自動字幕", add)
        if made and kid == win.level_key():
            win.subtitles_made(made)
        elif made:
            name = (project.timeline(win.proj, kid).get("name") or tr("複合片段"))
            self.say(tr("自動字幕做好了，放在「{name}」裡").format(name=name), 10000)
