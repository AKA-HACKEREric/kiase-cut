"""防手震… of the main window: the clip's camera path is worked out behind a progress window (stabilize_dialog.py) and put into its 防手震
effect, in the timeline or compound the clip is in (backtoclip.py). Not when the clip was changed so that the path is another one's: it was
put there half a second off, and said to be done."""
import copy

import shiboken6
from PySide6.QtCore import QObject

from .. import edit, stabilize
from ..i18n import tr
from . import backtoclip, closedwindows
from .stabilize_dialog import StabilizeDialog


class Stabilizing(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.running = {}                                # (level, clip id) -> its window, until that is done (or gone)

    def say(self, text, ms=6000):
        self.win.statusBar().showMessage(text, ms)

    def open(self, cid):
        win = self.win
        if win.page_rules.refuse():
            return
        try:
            clip = copy.deepcopy(edit.find(win.container(), cid)[1])
        except edit.EditError:
            return
        if clip.get("type") != "video":
            self.say(tr("防手震只能用在影片片段"))
            return
        kid, fps = win.level_key(), win.fps
        self.running = {k: d for k, d in self.running.items() if shiboken6.isValid(d)}
        before = self.running.pop((kid, cid), None)
        if before is not None:                           # (asked for again: the one begun first may end last, and was put over the new one)
            closedwindows.end(win, [before])
        dlg = self.running[kid, cid] = StabilizeDialog(clip, fps, win)
        dlg.analysed.connect(lambda path, error: self.put(kid, clip, fps, path, error))
        dlg.start()

    def put(self, kid, clip, fps, path, error):
        """path into the clip, on level kid (one undo step; its settings are then the effect's, in the 效果 panel)."""
        win = self.win
        self.running.pop((kid, clip["id"]), None)
        if path is None:
            self.say(error or tr("防手震沒有做好"), 8000)
            return
        done, why = backtoclip.put(win, kid, clip, "防手震", lambda level: stabilize.put_effect(level, clip["id"], path, fps),
                                   tr("防手震分析好了，但原本的片段已經不在，沒有放進去"),
                                   tr("防手震分析好了，但片段在這期間改過（剪了開頭、變長、變速或換了素材），沒有放進去：請再做一次"))
        if not done:
            if why:
                self.say(why, 10000)
            return
        name = backtoclip.where(win, kid)
        if name is None:
            self.say(tr("防手震好了"))
        else:
            self.say(tr("防手震好了，放在「{name}」裡的片段上").format(name=name), 10000)
