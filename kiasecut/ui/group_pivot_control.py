"""中心點移到內容中央 in the main window: the button of the inspector for the groups picked (grouppivot.py), one undo step."""
from PySide6.QtCore import QObject

from .. import edit, grouppivot, project
from ..i18n import N_

LABEL = N_("中心點移到內容中央")


class GroupPivotControl(QObject):
    def __init__(self, win, inspector):
        super().__init__(win)
        self.win = win
        inspector.pivotMiddleRequested.connect(self.to_middle)

    def to_middle(self, ids):
        t = self.win.playhead_us()

        def fn(root):
            level = self.win.container(root)
            for cid in ids:
                if project.is_group(edit.find(level, cid)[1]):
                    grouppivot.to_middle(root, level, cid, t)
        self.win.apply_root(LABEL, fn)
