"""The main window's part for transitions (轉場): put between clips, made, kept in the project and in the Library. One of
MainWindow's bases (main_window.py); it has no state of its own."""
import json
import os

from PySide6.QtCore import QFile
from PySide6.QtWidgets import QInputDialog, QMessageBox

from .. import assets, edit, library, project, transitions, userlib, workspace
from ..i18n import tr
from . import ask as questions
from .window_common import _changes_open


class TransitionsWindow:
    @_changes_open
    def on_transition_dropped(self, ref, cid):
        """A transition of the Library dropped on the junction clip cid starts at."""
        look = self.transition_look() if isinstance(ref, str) and ref.startswith(transitions.BUILTIN) else None
        if isinstance(ref, str) and ref.startswith("lib:"):                 # 我的 Library: into the project first (once per file)
            pack = self.library_pack(ref)
            if pack is None:
                return
            done = self.apply("加入轉場", lambda lvl: edit.add_transition(lvl, cid, edit.add_library_compound(edit._root(lvl), pack)))
            if done is not None:
                self.timeline.pick_transition(cid)
            return
        if self.apply("加入轉場", edit.add_transition, cid, ref, None, "center", look) is not None:
            self.timeline.pick_transition(cid)

    def transition_look(self):
        """{"a", "b": picture item}: KiaseCut's own A and B pictures (images/transition-*.png) in the project's Media, what a
        transition put into the project shows on its placeholders while it is edited; None when they cannot be copied."""
        try:
            return {w: assets.transition_item(self.asset_media_dir(), w) for w in ("a", "b")}
        except OSError:
            return None

    def new_transition(self):
        """轉場 ▸ 本專案 ▸ 新增轉場: a blank transition, opened in a tab of its own to be made."""
        if not self.proj:
            return
        kid = self.apply_root("新增轉場", edit.new_transition, None, self.transition_look())
        if kid:
            self.open_in_tab(kid)

    def edit_transition(self, ref):
        """Open a transition in a tab of its own: the project's compound of it (a built-in is put into the project first)."""
        if not self.proj:
            return
        kid = ref
        if isinstance(ref, str) and ref.startswith("lib:"):
            pack = self.library_pack(ref)
            if pack is None:
                return
            kid = self.apply_root("加入轉場", edit.add_library_compound, pack)
        elif isinstance(ref, str) and ref.startswith(transitions.BUILTIN):
            kid = "tx_" + ref[len(transitions.BUILTIN):]
            if not transitions.is_transition(self.proj.get("compounds", {}).get(kid)):
                look = self.transition_look()
                kid = self.apply_root("加入轉場", lambda root: transitions.ensure(root, ref, edit.new_clip_id, look))
        if kid and transitions.is_transition(self.proj.get("compounds", {}).get(kid)):
            self.open_in_tab(kid)

    def library_pack(self, ref):
        """The pack of a transition saved in the Library ("lib:<file>", userlib.load_compound), or None (said in the status bar)."""
        try:
            pack = userlib.load_compound(ref[4:])
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(str(exc), 5000)
            return None
        if not transitions.is_transition(pack["compounds"][pack["root"]]):
            self.statusBar().showMessage(tr("這不是轉場"), 5000)
            return None
        return pack

    def save_transition_to_library(self, kid):
        """轉場 ▸ 本專案 ▸ 存到 Library: the transition as a file of the Library's transitions/, for every project."""
        comp = self.proj and self.proj.get("compounds", {}).get(kid)
        if not comp or not self.ulib:
            return
        name, ok = QInputDialog.getText(self, tr("存到 Library"), tr("名稱"), text=comp.get("name") or tr("轉場"))
        if not ok or not name.strip():
            return
        try:
            userlib.save_transition(self.ulib.root, name.strip(), self.proj, kid)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("存到 Library"), str(exc))
            return
        if self.library_transitions_page.widget is not None:
            self.library_transitions_page.widget.refresh()
        self.statusBar().showMessage(tr("已存到 Library > 轉場：{v}").format(v=name.strip()), 4000)

    def rename_library_transition(self, path):
        """A transition file of the Library renamed (the name it shows: the file's own name too)."""
        try:
            with open(path, encoding="utf-8") as fh:
                pack = json.load(fh)
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(str(exc), 5000)
            return
        name, ok = QInputDialog.getText(self, tr("重新命名"), tr("名稱"), text=pack.get("name") or "")
        if not ok or not name.strip() or name.strip() == pack.get("name"):
            return
        pack["name"] = name.strip()
        folder = os.path.dirname(path)
        dst = os.path.join(folder, library.unique_name(folder, workspace.safe_name(name.strip(), "轉場") + userlib.COMPOUND_EXT))
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(pack, fh, ensure_ascii=False, indent=1)
            os.replace(path, dst)
        except OSError as exc:
            QMessageBox.warning(self, tr("重新命名"), str(exc))
        if self.library_transitions_page.widget is not None:
            self.library_transitions_page.widget.refresh()

    def delete_library_transition(self, path):
        """A transition file of the Library to the system's trash (it can be taken back from there); projects that used it keep
        their own copy."""
        if not questions.question(self, "delete_library_transition", tr("刪除轉場"),
                                  tr("把「{name}」移到垃圾桶？用過它的專案有自己的一份，不受影響。").format(name=os.path.basename(path))):
            return
        if not QFile.moveToTrash(path):
            QMessageBox.warning(self, tr("刪除轉場"), tr("無法移到垃圾桶：{path}").format(path=path))
        if self.library_transitions_page.widget is not None:
            self.library_transitions_page.widget.refresh()

    def rename_transition(self, kid):
        comp = self.proj and self.proj.get("compounds", {}).get(kid)
        if not comp:
            return
        name, ok = QInputDialog.getText(self, tr("重新命名"), tr("名稱"), text=comp.get("name") or "")
        if ok and name.strip() and name != comp.get("name"):
            self.apply_root("重新命名", edit.rename_compound, kid, name)

    def delete_transition(self, kid):
        """A transition of the project goes, and with it from every junction that uses it (the clips stay)."""
        comp = self.proj and self.proj.get("compounds", {}).get(kid)
        if not comp:
            return
        uses = sum(1 for c in project.all_clips(self.proj) if (c.get(transitions.KEY) or {}).get("id") == kid)
        msg = tr("刪除「{name}」？").format(name=comp.get("name") or tr("轉場")) + \
            (tr("\n有 {n} 個接點在使用它，那些轉場也會拿掉（片段不動）。").format(n=uses) if uses else "")
        if questions.question(self, "delete_transition", tr("刪除轉場"), msg):
            self.apply_root("刪除轉場", edit.delete_compound, kid)

    def use_transition(self, ref):
        """A transition double-clicked in the Library: onto the junction whose block is picked, or the one the selected clip
        starts at."""
        cid = self.timeline.picked_transition or self.timeline.selected_id
        if not cid:
            self.statusBar().showMessage(tr("把轉場拖到兩個片段的接點上"), 5000)
            return
        self.on_transition_dropped(ref, cid)

    def on_transition_action(self, action, cid, value):
        if action == "duration":
            self.apply("轉場長度", edit.set_transition_duration, cid, int(value), merge=f"transition:length:{cid}")
        elif action == "align":
            self.apply("轉場對齊", edit.set_transition_align, cid, value)
        elif action == "sound":
            self.apply("轉場的聲音", edit.set_transition_sound, cid, value)
        elif action == "param":
            self.apply("轉場參數", edit.set_transition_param, cid, value[0], value[1], merge=f"transition:param:{cid}:{value[0]}")
        elif action == "remove":
            self.apply("移除轉場", edit.remove_transition, cid)
        elif action == "edit":
            self.edit_transition(value)
        elif action == "replace":
            self.on_transition_dropped(value, cid)

    def show_transition_props(self):
        """The inspector shows the transition whose block is picked on the timeline, in place of the clips' form."""
        got = self.timeline.picked_join() if self.proj else None
        j = got[1] if got else None
        comp = (self.proj.get("compounds") or {}).get(j.tr.get("id")) if j else None
        panel = self.inspector.show_transition(j, comp, self.fps)
        if panel is not None and not getattr(panel, "wired", False):
            panel.wired = True
            panel.lengthChosen.connect(lambda cid, us: self.on_transition_action("duration", cid, us))
            panel.alignChosen.connect(lambda cid, align: self.on_transition_action("align", cid, align))
            panel.fadeChosen.connect(lambda cid, fade: self.on_transition_action("sound", cid, fade))
            panel.paramChosen.connect(lambda cid, pid, v: self.on_transition_action("param", cid, (pid, v)))
