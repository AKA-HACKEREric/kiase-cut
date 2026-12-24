"""What becomes of the sound of tracks whose clips go into a group (edit.py: _channel), in the main window: said in the status bar when
it is not seen where it was any more, and 取消群組裡的靜音 of a group's menu - its tracks have no buttons of their own."""
from PySide6.QtCore import QObject

from .. import edit, project, soundauto
from ..i18n import N_, tr

UNMUTE = N_("取消群組裡的靜音")


class GroupSoundControl(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win

    def say(self, told, moved_in=False):
        """told: what edit.make_group / move_into_group (moved_in) say of the sound; nothing when that is nothing."""
        said = []
        if told.get("moved"):
            said.append(tr("軌道的音量、聲像等設定已移進群組，解散時會放回"))
        if told.get("solo"):
            said.append(tr("群組所在的軌道已設為獨奏，整組都會有聲音"))
        if "bus" in told:
            names = tr("、").join(soundauto.channel_name(self.win.container(), i) for i in told["bus"])
            said.append((tr("移入的片段改送到「{name}」") if moved_in else tr("整組改送到「{name}」")).format(name=names) if names else
                        tr("群組所在的軌道沒有接到任何輸出，整組不會有聲音"))
        if told.get("expr"):
            said.append(tr("推桿有 LFO 或表達式，組成群組後聲音可能會變"))
        if said:
            self.win.statusBar().showMessage(tr("；").join(said), 4000 + 3000 * len(said))

    def unmute(self, cid):
        """Of group cid, and of the others picked when it is one of them."""
        win = self.win
        ids = [c["id"] for c in win.timeline.selected_clips() if project.is_group(c)]
        ids = ids if cid in ids else [cid]
        win.apply(UNMUTE, lambda level: edit.unmute_inside(level, ids))
