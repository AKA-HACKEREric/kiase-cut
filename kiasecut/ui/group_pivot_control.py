"""The 中心點 of a group in the main window (grouppivot.py), each one undo step: 中心點移到內容中央, the button of the inspector for the
groups picked, and the ring dragged on the canvas - the picture stays where it is, also while it is dragged."""
from PySide6.QtCore import QEvent, QObject

from .. import edit, grouppivot, project
from ..i18n import N_, tr

LABEL, DRAGGED = N_("中心點移到內容中央"), N_("中心點")


class GroupPivotControl(QObject):
    def __init__(self, win, inspector):
        super().__init__(win)
        self.win = win
        self.held = (None, None)                 # ((the project's state, a group), grouppivot.holds() of it): asked once for a drag
        inspector.pivot_control = self           # (it asks for the button's tooltip here)
        inspector.pivotMiddleRequested.connect(self.to_middle)

    def eventFilter(self, button, e):
        """The tooltip of the button, worked out when it is to be shown: whether the picture moves at other times."""
        if e.type() == QEvent.ToolTip:
            level = self.win.container()
            says = tr("以播放頭這一格看到的內容為準，播放頭這一格不會動")
            if any(project.is_group(c) and grouppivot.swings(level, c["id"]) for c in self.win.timeline.selected_clips()):
                says += "\n" + tr("旋轉或縮放會隨時間變：其他時間的位置會改變")
            button.setToolTip(says)
        return False

    def to_middle(self, ids):
        t = self.win.playhead_us()

        def fn(root):
            level = self.win.container(root)
            for cid in ids:
                if project.is_group(edit.find(level, cid)[1]):
                    grouppivot.to_middle(root, level, cid, t)
        self.win.apply_root(LABEL, fn)

    # -- the ring ----------------------------------------------------------------------------------------------------------
    def takes(self, cid, group, values):
        """Whether what was dragged on the canvas is the pivot of a group."""
        return group == "transform" and "pivot_x" in values and project.is_group(edit.find(self.win.container(), cid)[1])

    def numbers(self, cid, values):
        """The group's own numbers for its pivot dragged to values; EditError when it cannot be."""
        win = self.win
        root, level, key = win.proj, win.container(), (win.content_stamp(), cid)
        if self.held[0] != key:
            self.held = (key, grouppivot.holds(root, level, cid))
        return grouppivot.numbers(root, level, cid, (values["pivot_x"], values["pivot_y"]), win.playhead_us(), self.held[1])

    def shown(self, cid):
        """The transform group cid will have when the ring that is dragged is let go, or None when it is not being dragged: its keyframes
        go along with it then, they do not get one at the playhead."""
        win = self.win
        held = {key: h.value for (k, group, key), h in win.sync.holds.values.items() if k == cid and group == "transform" and h.source == "preview"}
        if not self.takes(cid, "transform", held):
            return None
        level = win.container()
        return grouppivot.shown(win.proj, level, edit.find(level, cid)[1], held, win.playhead_us())

    def dropped(self, cid, values):
        """The ring was let go."""
        win, t = self.win, self.win.playhead_us()
        try:
            items = win.canvas_items(cid, "transform", values)
        except edit.EditError:                   # (nothing was shown of it: the edit says why)
            items = []
        if items and win.take_commit(items, "preview"):
            return
        at = values["pivot_x"], values["pivot_y"]
        win.apply_root(DRAGGED, lambda root: grouppivot.move(root, win.container(root), cid, at, t))
