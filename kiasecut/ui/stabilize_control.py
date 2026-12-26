"""防手震… of the main window: the clip's camera path is worked out behind a progress window (stabilize_dialog.py) and put into its 防手震
effect, in the timeline or compound the clip is in - the user may have opened another one meanwhile, and there the whole analysis was lost
("防手震：clip c12 not found")."""
import copy

from PySide6.QtCore import QObject

from .. import edit, project, stabilize
from ..i18n import tr
from .autosub_control import level_of
from .stabilize_dialog import StabilizeDialog


class Stabilizing(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win

    def say(self, text, ms=6000):
        self.win.statusBar().showMessage(text, ms)

    def open(self, cid):
        win = self.win
        try:
            clip = copy.deepcopy(edit.find(win.container(), cid)[1])
        except edit.EditError:
            return
        if clip.get("type") != "video":
            self.say(tr("防手震只能用在影片片段"))
            return
        kid, fps = win.level_key(), win.fps
        dlg = StabilizeDialog(clip, fps, win)
        dlg.analysed.connect(lambda path, error: self.put(kid, cid, fps, path, error))
        dlg.start()

    def put(self, kid, cid, fps, path, error):
        """path into clip cid of level kid (one undo step; its settings are then the effect's, in the 效果 panel), whichever is open."""
        win = self.win
        if path is None:
            self.say(error or tr("防手震沒有做好"), 8000)
            return
        level = level_of(win.proj, kid) if win.proj else None
        try:
            edit.find(level or {"tracks": []}, cid)
        except edit.EditError:
            self.say(tr("防手震分析好了，但原本的片段已經不在，沒有放進去"), 10000)
            return
        if win.apply_root("防手震", lambda root: stabilize.put_effect(level_of(root, kid), cid, path, fps)) is None:
            return                                       # (why is said there)
        if kid == win.level_key():
            self.say(tr("防手震好了"))
        else:
            self.say(tr("防手震好了，放在「{name}」裡的片段上").format(name=project.timeline(win.proj, kid).get("name") or tr("複合片段")), 10000)
