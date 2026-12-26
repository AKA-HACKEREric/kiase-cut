"""The main window's part for compounds, components and groups: making, opening, resizing, sorting and expanding them. One
of MainWindow's bases (main_window.py); it has no state of its own."""
from PySide6.QtWidgets import QInputDialog, QMessageBox

from .. import camera, components, edit, library, project, userlib
from ..i18n import tr
from ..session import OPEN_PREFIX
from . import ask as questions, closedwindows, inplace
from .project_dialogs import CompoundSizeDialog
from .timeline import US
from .window_common import _adds_clips, static_label


class CompoundsWindow:
    def show_compound(self, tl_id, parent_path, cid):
        """From the compound list: open the tab holding the clip, select it, seek to it."""
        try:
            node, parent_clip = self.proj, None
            for pid in parent_path:
                parent_clip = edit.find(node, pid)[1]
                node = parent_clip["compound"]
            _, c = edit.find(node, cid)
        except edit.EditError:
            return
        if parent_clip is not None:
            ref = project.ref_of(parent_clip)
            if ref:
                self.open_in_tab(ref)
        elif tl_id:
            self.open_in_tab(tl_id)
        self._switch_level(round(c["start_us"] / US * self.fps), select=c)

    def open_compound_path(self, tl_id, path):
        """From the compound list: open that compound in a tab of its own."""
        try:
            node, c = self.proj, None
            for pid in path:
                c = edit.find(node, pid)[1]
                node = c["compound"]
        except edit.EditError:
            return
        ref = project.ref_of(c) if c else None
        if ref:
            self.open_in_tab(ref)

    def open_compound_entry(self, kid):
        """From the compound list: open compound kid in a tab of its own."""
        if not self.proj or kid not in self.proj.get("compounds", {}):
            return
        self.open_in_tab(kid)

    def enter_compound(self, cid):
        _, c = edit.find(self.container(), cid)
        ref = project.ref_of(c)
        if ref:
            self.open_in_tab(ref)

    def scene_group(self):
        """A group or compound of the open level whose own camera is on, to open the 3D 視角 in: the selected one, else the only one under
        the playhead. None when there is none (or the open level is a scene itself)."""
        if self.preview.view3d.available() or not self.proj:
            return None
        has = lambda c: c is not None and c.get("compound_id") and camera.on(c.get("camera"))
        sel = self.timeline.selected if len(self.timeline.selected_ids) == 1 else None
        if has(sel):
            return sel
        t = self.playhead_us()
        here = [c for tr in self.view()["tracks"] if tr["kind"] != "audio" for c in tr["clips"]
                if has(c) and c["start_us"] <= t < c["start_us"] + c["duration_us"]]
        return here[0] if len(here) == 1 else None

    def leave_compound(self):
        if not self.path_ids:
            if self.fullscreen:
                self.fullscreen.close()
            return
        cid = self.path_ids.pop()
        if cid.startswith(OPEN_PREFIX):                  # a compound opened by itself: back where it was opened
            self.path_ids = [p for p in getattr(self, "_return_path", []) if not p.startswith(OPEN_PREFIX)]
            try:
                self.container()
            except (edit.EditError, KeyError):
                self.path_ids = []
            self._switch_level(getattr(self, "return_pos", 0) if not self.path_ids else 0)
            return
        _, c = edit.find(self.container(), cid)
        if project.is_static(c):                         # (its time does not map onto the outer one)
            outer = round(c["start_us"] / US * self.fps)
        else:
            k = project.speed(c)                         # inner time back to outer time
            outer = round((c["start_us"] + (self.pos / self.fps * US - c.get("source_start_us", 0)) / k)
                          / US * self.fps)
        self._switch_level(max(0, outer), select=c)

    def do_make_compound(self):
        """Alt+G: the selected clips into a new compound clip."""
        ids = sorted(self.timeline.selected_ids)
        if not self.proj or not ids:
            self.statusBar().showMessage(tr("先在時間軸上選取片段"), 3000)
            return
        self.on_clip_action("make_compound", ids[0])

    def delete_compound_item(self, kid):
        """From the compound list: a fit compound (what a timeline was), or a compound with the clips that show it."""
        if self.is_fit(kid):
            self.timeline_do("delete", kid)
            return
        if kid.startswith("cf"):
            self.apply_root("刪除資料夾", edit.delete_compound_folder, kid)
            return
        n = len(project.compound_uses(self.proj).get(kid, []))
        name = self.proj["compounds"][kid].get("name") or tr("複合片段")
        msg = tr("刪除「{name}」？").format(name=name) + (tr("\n時間軸上有 {n} 個片段在使用它，會一起刪除。").format(n=n) if n else "")
        if questions.question(self, "delete_compound", tr("刪除複合片段"), msg):
            self.timeline.selected_id = None
            self.apply_root("刪除複合片段", lambda root: edit.delete_compound(root, kid, force=True))

    def clone_compound_item(self, kid):
        """From the compound list: a copy of a fit compound, or of a compound as one of its own."""
        if self.is_fit(kid):
            self.timeline_do("duplicate", kid)
        else:
            self.apply_root("建立副本", edit.clone_compound, kid)

    def create_from_panel(self, kind):
        """From the compound list's menu: a new timeline, or a new empty compound / static
        compound, opened by itself to be filled (drag it onto a timeline to use it)."""
        if not self.proj:
            return
        if kind == "timeline":
            self.blank_tab = None
            self.apply_root("新增時間線", edit.add_timeline)
            return
        component = kind in ("component", "static_component")
        static = kind in ("static", "static_component")
        label = tr("新增{kind}").format(kind=tr(edit.kind_name(static, component)))
        dlg = CompoundSizeDialog(self, edit.new_name(self.proj.get("compounds", {}), static, component),
                                 self.proj["width"], self.proj["height"], static, label)
        got = closedwindows.answer(dlg, lambda d: d.result())
        if got is None:
            return
        name, size = got

        def make(root):
            kid = edit.add_compound(root, static, size, component)
            if name:
                root["compounds"][kid]["name"] = name
            return kid
        kid = self.apply_root(label, make)
        if kid:
            self.open_compound_entry(kid)

    def resize_compound(self, kid):
        """解析度… of a compound in the compound list: the size dialog with its size first; its content is scaled to look the same."""
        comp = (self.proj.get("compounds") or {}).get(kid)
        if comp is None:
            return
        dlg = CompoundSizeDialog(self, comp.get("name", ""), self.proj["width"], self.proj["height"],
                                 title=tr("解析度：{name}").format(name=comp.get("name", "")),
                                 current=(comp.get("width") or self.proj["width"], comp.get("height") or self.proj["height"]))
        got = closedwindows.answer(dlg, lambda d: d.result())
        if got is None:
            return
        _name, size = got
        if tuple(size) != (comp.get("width"), comp.get("height")):
            self.apply_root("解析度", edit.resize_compound, kid, size, dlg.scale_fx.isChecked())

    def component_kind(self, kid, on):
        """Make a compound a component (元件), or a component a plain compound again (asking
        first when clips have set its parameters: those values go)."""
        if on:
            self.apply_root("轉為元件", edit.make_component, kid)
            return
        label = tr("轉回{kind}").format(kind=tr(edit.kind_name(self.proj["compounds"][kid].get("static"))))
        n = sum(1 for _tl, _p, c in project.compound_uses(self.proj).get(kid) or [] if c.get("params"))
        if n and not questions.question(self, "unmake_component", label, tr("有 {n} 個片段自己設定了這個元件的參數，{label}後這些設定會消失。要繼續嗎？").format(n=n, label=label)):
            return
        self.layout_control.convert(label, [kid], lambda root: edit.unmake_component(root, kid))

    def ask_lfo_kept(self, clips):
        """Turning clips into a static one: when they have LFOs, whether they stay ("keep": a static clip has no keyframes, but its LFOs
        swing as the clip made from it plays) or become the numbers they give now ("bake"). None: the user said no to all of it."""
        if not edit.has_lfo(clips):
            return "keep"
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle(tr("保留 LFO？"))
        box.setText(tr("這些片段上有 LFO。"))
        box.setInformativeText(tr("靜態片段沒有關鍵幀，但 LFO 可以留著：片段的「讀取時間」打開時（保留 LFO 會幫你打開）就會依片段的時間擺動"
                               "（在靜態片段裡面編輯時，看到的是 LFO 起點的樣子）。\n\n"
                               "「烘焙」是把 LFO 換成現在這一刻的數值，之後不會動。"))
        keep = box.addButton(tr("保留 LFO"), QMessageBox.AcceptRole)
        bake = box.addButton(tr("烘焙成現在的值"), QMessageBox.DestructiveRole)
        box.addButton(tr("取消"), QMessageBox.RejectRole)
        box.setDefaultButton(keep)
        box.exec()
        return "keep" if box.clickedButton() is keep else "bake" if box.clickedButton() is bake else None

    def compound_to_static(self, kid):
        """轉為靜態複合片段 (or 靜態元件): a compound whose content all lasts its whole length."""
        mode = self.ask_lfo_kept([c for t in self.proj["compounds"][kid]["tracks"] for c in t["clips"]])
        if mode is None:
            return
        self.apply_root(static_label(self.proj["compounds"][kid]), edit.to_static, kid, mode)

    def delete_use(self, tl_id, path, cid):
        self.timeline.selected_id = None
        self.apply_root("刪除片段", lambda root: edit.delete_use(root, tl_id, path, cid))

    def open_component(self):
        """The component being edited (its content), or None."""
        kid = self.open_kid()
        comp = self.proj["compounds"].get(kid) if kid and self.proj else None
        return comp if components.is_component(comp) else None

    def make_groups_unique(self, ids):
        """設為獨立 of the selected groups that share their content with others, one undo step."""
        def fn(root):
            level = self.container(root)
            groups = [c for c in (edit.find(level, i)[1] for i in ids) if project.is_group(c)]
            done = [edit.make_unique(root, level, c["id"]) for c in groups
                    if project.shown_by(root, c["compound_id"]) > 1]
            if groups and not done:
                edit.make_unique(root, level, groups[0]["id"])       # (says why not)
            return done
        self.apply_root("設為獨立", fn)

    def make_group(self, ids=None):
        """建立群組 (Ctrl+G): the selected picture clips into a new group, opened."""
        ids = ids if ids else sorted(self.timeline.selected_ids)
        if not self.proj or not ids:
            self.statusBar().showMessage(tr("先選取要放進群組的片段"), 3000)
            return
        told = {}
        g = self.apply_root("建立群組", lambda root: edit.make_group(root, self.container(root), ids, told=told),
                            select=lambda g: g["id"])
        if g:
            if told:
                self.group_sound.say(told)
            self.timeline.open_groups.add(g["id"])
            self.timeline._layout()
            self.timeline.update()

    def ungroup(self, gid=None):
        """解散群組 (Ctrl+Shift+G): the selected groups' clips back onto the level's tracks (gid:
        the group right-clicked - all the selected ones when it is one of them)."""
        if gid is not None and gid not in self.timeline.selected_ids:
            ids = [gid]
        else:
            ids = [c["id"] for c in self.timeline.selected_clips() if project.is_group(c)]
        if not self.proj or not ids:
            self.statusBar().showMessage(tr("先選取群組"), 3000)
            return
        self._select_new(self.apply_root("解散群組", lambda root: edit.ungroup_many(root, self.container(root), ids)))

    def expand_compound(self, cid=None):
        """展開到時間線 (Alt+Shift+G): what the selected compound clips show, back onto the level's tracks in their place
        (cid: the clip right-clicked - all the selected ones when it is one of them). What they had of their own and could not
        be put into the clips (effects, a mask...) is said in the status bar."""
        if cid is not None and cid not in self.timeline.selected_ids:
            ids = [cid]
        else:
            ids = [c["id"] for c in self.timeline.selected_clips() if c["type"] == "compound" and c.get("compound_id")]
        if not self.proj or not ids:
            self.statusBar().showMessage(tr("先選取複合片段"), 3000)
            return
        done = self.apply_root("展開複合片段到時間線", lambda root: edit.expand_compounds(root, self.container(root), ids))
        if done:
            clips, left, wider = done
            self._select_new(clips)
            say = []
            if left:
                say.append(tr("複合片段自己的這些設定沒有帶出來：{what}").format(what=tr("、").join(left)))
            if wider:
                say.append(tr("裡面的效果片段現在會作用到下面所有的軌道"))
            if say:
                self.statusBar().showMessage(tr("已展開。{notes}").format(notes=tr("；").join(say)), 9000)

    def on_freeze(self, ids, on, t):
        """凍結幀 switched, or its frame chosen (t: clip time, None: keep the one it has)."""
        level = self.container()

        def src(cid):
            c = edit.find(level, cid)[1]
            return None if t is None else project.source_time(dict(c, freeze=None), t)
        srcs = {cid: src(cid) for cid in ids}
        self.apply("凍結幀" if on else "取消凍結幀",
                   lambda lvl: [edit.set_freeze(lvl, cid, on, srcs[cid]) for cid in ids])

    def place_library_compound(self, path, track_id, start_us):
        """A compound saved in the Library: into the project (once per version of the file) and
        onto the open level, as a compound clip."""
        try:
            pack = userlib.load_compound(path)
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(tr("讀不到複合片段：{exc}").format(exc=exc), 5000)
            return

        def fn(root):
            return edit.place_library_compound(root, self.container(root), pack, track_id or None, start_us, self.asset_media_dir())
        self.layout_control.from_library(pack, self.apply_root("加入複合片段", fn, select=lambda c: c["id"]))
        self.uprights.pasted(pack["turned"])

    def save_compound_to_library(self, kid, folder=None, clip=None):
        """存到 Library: compound kid (with what it shows) as a file in the Library's 複合片段,
        to use in any project. clip: the clip it was saved from (a 3D 場景's camera is that clip's)."""
        if not self.proj or not self.ulib or kid not in self.proj.get("compounds", {}):
            return
        comp = self.proj["compounds"][kid]
        name, ok = QInputDialog.getText(self, tr("存到 Library"), tr("名稱"), text=comp.get("name") or tr("複合片段"))
        if not ok or not name.strip():
            return
        base = library.folder_dir(self.ulib.proj("compounds"), self.ulib.mirror("compounds"), folder)
        try:
            userlib.save_compound(self.ulib.root, base, name.strip(), self.proj, kid, clip)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("存到 Library"), str(exc))
            return
        self.ul_epoch += 1
        self.request_ul_sync(0)
        self.show_library_category("compounds")
        self.statusBar().showMessage(tr("已存到 Library > 複合片段：{v}").format(v=name.strip()), 4000)

    def save_selected_compound(self, folder):
        """The Library's 存選取的複合片段: the compound the selected compound clip shows."""
        c = next((k for k in self.timeline.selected_clips_primary_first() if k.get("type") == "compound" and k.get("compound_id")), None)
        if c is None:
            self.statusBar().showMessage(tr("先在時間軸選一個複合片段（或在「複合片段」分頁按右鍵 > 存到 Library）"), 5000)
            return
        self.save_compound_to_library(c["compound_id"], folder, c)

    @_adds_clips
    def place_compound(self, kid, track_id, start_us):
        if not self.proj:
            return
        self.apply_root("加入複合片段",
                        lambda root: edit.place_compound(root, self.container(root), kid, track_id or None, start_us),
                        select=lambda c: c["id"])

    def new_compound_folder(self, parent):
        if not self.proj:
            return
        name, ok = QInputDialog.getText(self, tr("新資料夾"), tr("名稱"), text=tr("新資料夾"))
        if ok:
            self.apply_root("新資料夾", edit.add_compound_folder, name, parent)

    def move_compound_item(self, ident, folder):
        self.apply_root("移到資料夾", edit.move_to_compound_folder, ident, folder)

    def rename_compound(self, kid):
        if self.is_fit(kid):                                        # (its tab shows the name being typed)
            self.timeline_do("rename", kid)
            return
        if kid.startswith("cf"):
            name, ok = inplace.ask_name(self, edit.compound_folder(self.proj, kid)["name"])
            if ok:
                self.apply_root("重新命名資料夾", edit.rename_compound_folder, kid, name)
            return
        comp = self.proj["compounds"][kid]
        name, ok = inplace.ask_name(self, comp.get("name") or "")
        if ok:
            self.apply_root("重新命名複合片段", edit.rename_compound, kid, name)
