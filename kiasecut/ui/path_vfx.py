"""PathVfx: the window's part for the VFX Nodes that are 路徑效果, and for the cards of path effects that are dragged. One works on outlines, so it goes on shapes, texts and SVG pictures only
(edit.takes_path_effect): what else is selected is left out, and the status bar says so."""
from PySide6.QtWidgets import QInputDialog

from .. import edit, fx, vfxtree
from ..i18n import tr
from .window_common import many


class PathVfx:
    def __init__(self, win):
        self.win = win

    def owns(self, vid):
        """Whether VFX Node vid is a 路徑效果."""
        return vfxtree.is_path((self.win.proj.get("vfx_nodes") or {}).get(vid)) if self.win.proj else False

    def say(self, words):
        self.win.statusBar().showMessage(words, 6000)

    def refuses_empty(self, vid="", ref=""):
        """VFX Node vid, or an effect whose filter is ref, dropped on an empty place: a 路徑效果 has nothing to do in an effect clip."""
        if ref != fx.PATHFX and not self.owns(vid):
            return False
        if not self.win.page_rules.refuse():
            self.say(edit.only_outlines())
        return True

    def add(self, ids, vid):
        """A use of VFX Node vid on those of clips ids that have outlines. Returns whether there were any."""
        return self._add(ids, lambda root, level, cid: edit.add_vfx_effect(root, cid, vid, level=level))

    def copy(self, ids, effect):
        """A copy of path effect `effect` (its card was dragged) on those of clips ids that have outlines, as add."""
        return self._add(ids, lambda _root, level, cid: edit.put_effect(level, cid, effect), tr("複製效果"))

    def add_new(self, ids):
        """新增效果 ▸ 新增 VFX Node of the 路徑 tab: a use of a new blank one, named first."""
        w = self.win
        if not w.proj or w.page_rules.refuse():
            return
        name, ok = QInputDialog.getText(w, tr("新增 VFX Node"), tr("名稱"), text=f"VFX Node {len(w.proj.get('vfx_nodes') or {}) + 1}")
        if ok and name.strip():
            made = []

            def put(root, level, cid):
                if not made:
                    made.append(edit.new_vfx_node(root, name, path=True))
                return edit.add_vfx_effect(root, cid, made[0], level=level)
            self._add(ids, put)

    def _add(self, ids, put, label=None):
        """put(project, level, clip id) for those of clips ids that have outlines, one undo step."""
        w = self.win
        clips = [edit.find(w.container(), cid)[1] for cid in ids]
        can = [c["id"] for c in clips if edit.takes_path_effect(c)]
        left = [c for c in clips if c["id"] not in can]
        if not can:
            if not w.page_rules.refuse():
                self.say(edit.only_outlines())
            return False

        def fn(root):
            level = w.container(root)
            return [put(root, level, cid) for cid in can]
        if w.apply_root((label or tr("新增效果")) + many(can), fn) is None:
            return False
        w.effects.show_category("path")
        if left:
            self.say(tr("{why}：另外 {n} 個片段沒有加上").format(why=edit.only_outlines(), n=len(left)))
        return True
