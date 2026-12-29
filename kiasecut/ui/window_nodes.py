"""The main window's part for effects made of nodes and for filters: the effects lists' menus, what is dropped on a clip, VFX Nodes
(project.py _share_vfx), and every change the node editor asks for (an undo step each). One of MainWindow's bases (main_window.py); it
has no state of its own."""
import os
import re

from PySide6.QtCore import QUrl
from PySide6.QtGui import QCursor, QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QTextBrowser, QVBoxLayout)

from .. import (assets, edit, fx, gizmos, gpu, library, nodegraph, project, render, soundmeter, textpresets, userlib,
                vfxtree, workspace)
from ..i18n import N_, tr
from . import ask as questions, inplace, node_editor, pentool, searchbox
from .menukeys import Menu
from .timeline import US
from .vfx_panel import dropped_fx
from .vfxnodes import dropped_vfx
from .window_common import many, same_group


class NodesWindow:
    def _fill_filter_menu(self, menu, fn):
        menu.clear()
        box = searchbox.install(menu, lambda ref: fn(ref), tr("搜尋效果…"))
        menu.addAction(tr("節點效果（用節點編輯器組合）"), lambda: fn(fx.GRAPH))
        menu.addSeparator()
        cats = {}
        for ref in fx.builtin_refs():
            d = fx.get(ref)
            cats.setdefault(fx.library_category(d) or N_("其他"), []).append((d.name, ref))
        for cat, items in cats.items():
            shown = tr(cat, "filter")
            sub = menu.addMenu(shown)
            for name, ref in items:
                said = fx.words(fx.get(ref), name)
                sub.addAction(said, lambda _=False, ref=ref: fn(ref))
                box.add(shown, said, ref, also=(cat, name))
        menu.addSeparator()
        mine = menu.addMenu(tr("我的效果（Library）"))
        n = 0
        for it in sorted(self.ulib.lib("filters")["items"], key=lambda i: i["name"].lower()) if self.ulib else []:
            name = fx.get(it["path"]).name
            mine.addAction(name, lambda _=False, p=it["path"]: fn(p))
            box.add(tr("我的效果"), name, it["path"], also=("我的效果", name))
            n += 1
        if not n:
            mine.addAction(tr("（Library 的「效果」頁還沒有檔案）")).setEnabled(False)
        searchbox.finish(box)

    def add_filter_clip(self, ref, track_id="", start_us=None, effect=None):
        """A filter as a clip of its own: it works on everything below it while it lasts (with
        effect: a copy of that one, settings and all)."""
        if not self.proj or self.path_vfx.refuses_empty(ref=ref):
            return
        start = self.edge_us() if start_us is None else start_us
        self.apply("新增效果片段", lambda lvl: edit.add_filter_clip(lvl, ref, start, track_id=track_id or None,
                                                                 effect=effect, own_track=self.editing_static()),
                   select=lambda c: c["id"])

    def add_vfx_filter_clip(self, vid, track_id="", start_us=None):
        """A VFX Node dropped on an empty place: a filter clip that uses it."""
        if not self.proj or self.path_vfx.refuses_empty(vid):
            return
        start = self.edge_us() if start_us is None else start_us
        self.apply_root("新增效果片段", lambda root: edit.add_vfx_filter_clip(
            root, vid, start, track_id=track_id or None, own_track=self.editing_static(), level=self.container(root)),
            select=lambda c: c["id"])

    def on_filter_dropped(self, payload, cid, track_id, start_us):
        """A filter dragged from the VFX tab, or an effect from the effects panel (a copy with
        its settings): onto a clip it joins that clip's effects (all the selected ones when it is
        one of them), elsewhere it becomes a filter clip."""
        vid = dropped_vfx(payload)
        if vid and not cid:
            self.add_vfx_filter_clip(vid, track_id, start_us)
            return
        ref, effect, _src = ("", None, None) if vid else dropped_fx(payload)
        if not cid:
            self.add_filter_clip(ref, track_id, start_us, effect)
            return
        sel = self.timeline.selected_ids
        ids = [c["id"] for c in self.timeline.selected_clips_primary_first()
               if c["type"] in edit.VISUAL] if cid in sel else [cid]
        if cid not in ids:                                   # (a selected layer inside a group is not on the level's rows:
            ids = [cid]                                      # dropping on it must not do nothing)
        if vid:
            if self.add_vfx_to(ids, vid) is not False:
                self.panels.show("effects")
            return
        if ref == fx.PATHFX:
            if self.path_vfx.copy(ids, effect):
                self.panels.show("effects")
            return
        self.apply("複製效果" if effect else "新增效果", lambda lvl: [edit.put_effect(lvl, k, effect or ref) for k in ids])
        self.panels.show("effects")

    def effect_dropped(self, ids, payload, index):
        """Something dropped among the effects of clips ids (the main one's, the others alike) at
        place index: one of its own effects moves there, any other effect is copied there, a
        filter of the VFX tab is added there - in each of them (批量)."""
        vid = dropped_vfx(payload)
        if vid:
            self.add_vfx_to(ids, vid)
            return
        ref, effect, src = dropped_fx(payload)
        try:
            c = edit.find(self.container(), ids[0])[1]
        except (edit.EditError, IndexError):
            return
        mine = [e["id"] for e in c.get("effects") or []]
        if effect and src == ids[0] and effect["id"] in mine:
            if index not in (mine.index(effect["id"]), mine.index(effect["id"]) + 1):     # (where it is)
                self.fx_each("調整效果順序", ids, effect["id"],
                             lambda lvl, cid, e: edit.move_effect_to(lvl, cid, e, index))
        elif not self.path_vfx.refuses(ids, ref):
            self.apply((tr("複製效果") if effect else tr("新增效果")) + many(ids),
                       lambda lvl: [edit.put_effect(lvl, cid, effect or ref, index) for cid in ids])

    def effect_swapped(self, ids, eid, payload):
        """A filter or an effect dropped with Alt onto effect eid of clips ids: that effect (and the
        alike ones of the others, 批量) becomes it, keeping its values when the parameters line up
        (edit.swap_filter)."""
        if dropped_vfx(payload):
            return
        ref, effect, _src = dropped_fx(payload)
        if effect and effect["id"] == eid or self.path_vfx.refuses(ids, ref):
            return
        kept = []
        self.fx_each("替換效果", ids, eid, lambda lvl, cid, e: kept.append(edit.swap_filter(lvl, cid, e, effect or ref)))
        if kept:
            self.statusBar().showMessage(tr("參數位置相同，沿用原本的參數") if all(kept) else
                                         (tr("參數不同，改用拖過來的效果的設定") if effect else tr("參數不同，改用新效果的預設值")), 4000)

    def effects_dropped(self, ids, payload):
        """A filter or an effect (a copy with its settings) dropped in the effects panel while
        the selected clips' effects are not alike: it replaces them all (add_effects_to)."""
        vid = dropped_vfx(payload)
        if vid:
            self.add_vfx_to(ids, vid)
            return
        ref, effect, _src = dropped_fx(payload)
        if not self.path_vfx.refuses(ids, ref):
            self.add_effects_to(ids, [effect or ref], "複製效果" if effect else "新增效果")

    def use_effect_preset(self, path, track_id, start_us, clip_ids=None):
        """效果預設: its effects added to the selected picture clips (clip_ids True; None: when some
        are selected and it was not dropped on a track), else a filter clip carrying them all at
        start_us (the playhead when None)."""
        try:
            effects = userlib.load_preset(path)
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(tr("讀不到效果預設：{exc}").format(exc=exc), 5000)
            return
        ids = [c["id"] for c in self.timeline.selected_clips_primary_first() if c["type"] in edit.VISUAL]
        if clip_ids is None:
            clip_ids = bool(ids) and not track_id
        if clip_ids:
            if not ids:
                self.statusBar().showMessage(tr("先在時間軸選一個畫面片段"), 4000)
                return
            if self.path_vfx.use_preset(ids, effects):
                self.panels.show("effects")
            return
        visual = [e for e in effects if e["filter"] != fx.PATHFX]
        if not visual and self.path_vfx.refuses_empty(ref=fx.PATHFX):
            return
        start = self.edge_us() if start_us is None else start_us

        def fn(lvl):
            c = edit.add_filter_clip(lvl, visual[0]["filter"], start, track_id=track_id or None, effect=visual[0],
                                     own_track=self.editing_static())
            for e in visual[1:]:
                edit.put_effect(lvl, c["id"], e)
            return c
        if self.apply("新增效果片段", fn, select=lambda c: c["id"]) is not None and len(visual) < len(effects):
            self.path_vfx.say(edit.only_outlines())

    def save_effect_preset(self, folder, effects=None, default_name=None):
        """存選取片段的效果: the selected clip's effects, as they are, as a 效果預設 in the Library (effects: these
        instead - a node effect saved from the node editor)."""
        if effects is None:
            c = next((k for k in self.timeline.selected_clips_primary_first() if k.get("effects")), None)
            if c is None:
                self.statusBar().showMessage(tr("先在時間軸選一個有效果的片段"), 5000)
                return
            effects = c["effects"]
        if not self.ulib:
            self.statusBar().showMessage(tr("先開啟專案，Library 才找得到"), 5000)
            return
        name, ok = QInputDialog.getText(self, tr("存成效果預設"), tr("名稱"), text=default_name or tr("我的效果", "name"))
        if not ok or not name.strip():
            return
        base = library.folder_dir(self.ulib.proj("presets"), self.ulib.mirror("presets"), folder)
        try:
            userlib.save_preset(base, name.strip(), effects, self.ulib.root)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("存成效果預設"), str(exc))
            return
        self.ul_epoch += 1
        self.request_ul_sync(0)
        self.show_library_category("presets")
        self.statusBar().showMessage(tr("已存到 Library > 效果預設：{v}").format(v=name.strip()), 4000)

    def save_node_preset(self, eid):
        """存成自定效果 in the node editor: this node effect (graph, settings, pictures) as a 效果預設."""
        cid = self.node_clip()
        if not cid:
            return
        e = next((x for x in edit.find(self.container(), cid)[1].get("effects") or [] if x["id"] == eid), None)
        if e is not None:
            self.save_effect_preset("", [e])

    def apply_filter_to_selected(self, ref):
        ids = [c["id"] for c in self.timeline.selected_clips_primary_first() if c["type"] in edit.VISUAL]
        if not ids:
            self.statusBar().showMessage(tr("先在時間軸選一個畫面片段（圖片、影片、文字、複合片段）"), 4000)
            return
        self.apply("新增效果", lambda lvl: [edit.add_effect(lvl, cid, ref) for cid in ids])
        self.panels.show("effects")

    # -- VFX Nodes (project.py _share_vfx): node effects many clips share ----------------------------------
    def add_vfx_to(self, ids, vid):
        """新增效果 > 節點效果 on clips ids: a use of VFX Node vid, or ("" ) of a new blank one, named first. False: none of them takes it."""
        if not self.proj:
            return
        if self.path_vfx.owns(vid):
            return self.path_vfx.add(ids, vid)
        name = None
        if not vid:
            name, ok = QInputDialog.getText(self, tr("新增 VFX Node"), tr("名稱"),
                                            text=f"VFX Node {len(self.proj.get('vfx_nodes') or {}) + 1}")
            if not ok or not name.strip():
                return

        def fn(root):
            v = vid or edit.new_vfx_node(root, name)
            level = self.container(root)
            return [edit.add_vfx_effect(root, cid, v, level=level) for cid in ids]
        self.apply_root(tr("新增效果") + many(ids), fn)

    def save_effect_as_vfx(self, eid):
        """存成 VFX Node: the selected clip's node effect eid becomes a VFX Node of the project (and this clip uses it)."""
        sel = self.timeline.selected_clips_primary_first()
        if len(sel) != 1 or not self.proj:
            return
        cid = sel[0]["id"]
        name, ok = QInputDialog.getText(self, tr("存成 VFX Node"), tr("名稱"), text=f"VFX Node {len(self.proj.get('vfx_nodes') or {}) + 1}")
        if ok and name.strip():
            vid = self.apply_root("存成 VFX Node", lambda root: edit.vfx_from_effect(root, cid, eid, name, level=self.container(root)))
            if vid:
                self.vfxnodes.show_node(vid)

    def merge_effects_dialog(self):
        """合併成節點: ask which of the selected clip's effects become one node effect."""
        sel = self.timeline.selected_clips_primary_first()
        c = sel[0] if len(sel) == 1 else None
        effects = (c or {}).get("effects") or []
        if not effects:
            self.statusBar().showMessage(tr("先選一個有效果的片段"), 4000)
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("合併成節點效果"))
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(tr("選要合併的效果：照它們現在的順序接成一個節點效果（輸入 → … → 輸出），放在第一個被選的效果的位置。")))
        boxes = []
        for e in effects:
            why = edit.merge_problem(e)
            box = QCheckBox(fx.words(fx.get(e["filter"]), fx.label(e["filter"])) + (tr("　（不能合併：{why}）").format(why=why) if why else ""))
            box.setEnabled(why is None)
            box.setChecked(why is None)
            lay.addWidget(box)
            boxes.append((box, e["id"]))
        share = QCheckBox(tr("同時存成 VFX Node（專案裡共用，之後可以直接拖到別的片段上）"))
        name = QLineEdit(f"VFX Node {len(self.proj.get('vfx_nodes') or {}) + 1}")
        name.setEnabled(False)
        share.toggled.connect(name.setEnabled)
        lay.addWidget(share)
        lay.addWidget(name)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if dlg.exec() != QDialog.Accepted:
            return
        ids = [eid for box, eid in boxes if box.isChecked()]
        if not ids:
            return
        cid = c["id"]
        if not share.isChecked():
            self.apply("合併成節點效果", lambda lvl: edit.merge_effects(lvl, cid, ids))
            return

        def fn(root):
            level = self.container(root)
            e = edit.merge_effects(level, cid, ids)
            edit.vfx_from_effect(root, cid, e["id"], name.text(), level=level)
        self.apply_root("合併成節點效果", fn)

    def selected_visual_ids(self):
        return [c["id"] for c in self.timeline.selected_clips_primary_first() if c["type"] in edit.VISUAL]

    def apply_vfx_to_selected(self, vid):
        ids = self.selected_visual_ids()
        if not ids:
            self.statusBar().showMessage(tr("先在時間軸選一個畫面片段（圖片、影片、文字、複合片段）"), 4000)
            return
        if self.add_vfx_to(ids, vid) is not False:
            self.panels.show("effects")

    def select_vfx_use(self, vid):
        """Select the first clip that uses VFX Node vid, and open the node editor on it."""
        if vfxtree.is_tree(self.proj["vfx_nodes"].get(vid)):
            return self._select_group_use(vid)
        use = next(iter(project.vfx_uses(self.proj).get(vid) or ()), None)
        if use is None:
            self.statusBar().showMessage(tr("還沒有片段在用這個 VFX Node：先套用到一個片段"), 4000)
            return
        c, e = use
        level = self.container()
        if all(k["id"] != c["id"] for k in project.walk_clips(level["tracks"])):
            self.statusBar().showMessage(tr("它用在別的時間線或複合片段裡：先打開那裡"), 5000)
            return
        self.timeline.select(c)
        self.open_node_editor(e["id"])

    def _select_group_use(self, vid):
        """A VFX Node of the group kind: select a clip with a group node of it, open the node editor there and go inside."""
        level = self.container()
        here = {k["id"] for k in project.walk_clips(level["tracks"])}
        elsewhere = False
        for c in project.all_clips(self.proj):
            for e in c.get("effects") or ():
                if e.get("graph") and not e.get("vfx"):
                    gid = next((i for i in vfxtree._tops(e["graph"]) if e["graph"]["nodes"][i]["vfx"] == vid), None)
                    if gid is None:
                        continue
                    if c["id"] not in here:
                        elsewhere = True
                        continue
                    self.timeline.select(c)
                    self.open_node_editor(e["id"])
                    self.nodes.enter(gid)
                    return
        self.statusBar().showMessage(tr("它用在別的時間線或複合片段裡：先打開那裡") if elsewhere
                                     else tr("還沒有片段在用這個 VFX Node：先套用到一個片段"), 5000)

    def rename_vfx(self, vid):
        m = (self.proj.get("vfx_nodes") or {}).get(vid)
        if m is None:
            return
        name, ok = QInputDialog.getText(self, tr("重新命名 VFX Node"), tr("名稱"), text=m["name"])
        if ok and name.strip():
            self.apply_root("重新命名 VFX Node", edit.rename_vfx_node, vid, name)

    def new_vfx_folder(self, parent):
        if not self.proj:
            return
        name, ok = QInputDialog.getText(self, tr("新資料夾"), tr("名稱"), text=tr("新資料夾"))
        if ok:
            self.apply_root("新資料夾", edit.add_vfx_folder, name, parent)

    def rename_vfx_folder(self, fid):
        name, ok = inplace.ask_name(self, edit.vfx_folder(self.proj, fid)["name"])
        if ok:
            self.apply_root("重新命名資料夾", edit.rename_vfx_folder, fid, name)

    def delete_vfx_folder(self, fid):
        f = edit.vfx_folder(self.proj, fid)
        if questions.question(self, "delete_vfx_folder", tr("刪除資料夾"),
                              tr("刪除資料夾「{name}」？\n裡面的項目會移到上一層。").format(name=f["name"])):
            self.apply_root("刪除資料夾", edit.delete_vfx_folder, fid)

    def delete_vfx(self, vid):
        n = len(project.vfx_uses(self.proj).get(vid) or ())
        if questions.question(self, "delete_vfx_node", tr("刪除 VFX Node"),
                              tr("刪除這個 VFX Node？") + (tr("\n{n} 個使用它的片段會各自留下一份節點效果。").format(n=n) if n else "")):
            self.apply_root("刪除 VFX Node", edit.delete_vfx_node, vid)

    def vfx_effect(self, vid):
        """VFX Node vid as an effect (what a 效果預設 file keeps)."""
        return edit.vfx_as_effect(self.proj, vid)

    def save_vfx_to_library(self, vid):
        m = (self.proj.get("vfx_nodes") or {}).get(vid)
        if m is not None:
            self.save_effect_preset("", [self.vfx_effect(vid)], m["name"])

    def import_vfx_from_library(self):
        """從 Library 匯入: a node effect or a 路徑效果 of a 效果預設 file becomes a VFX Node of the project."""
        if not self.ulib or not self.proj:
            self.statusBar().showMessage(tr("先開啟專案，Library 才找得到"), 5000)
            return
        items = sorted(self.ulib.lib("presets")["items"], key=lambda it: it["name"])
        if not items:
            self.statusBar().showMessage(tr("Library 的「效果預設」還沒有檔案：先在 VFX Node 上按右鍵 > 存到 Library"), 5000)
            return
        menu = Menu(self)
        for it in items:
            menu.addAction(os.path.splitext(it["name"])[0], lambda _=False, it=it: self._import_vfx(it))
        menu.exec(QCursor.pos())

    def _import_vfx(self, it):
        try:
            nodes = [e for e in userlib.load_preset(it["path"]) if e.get("filter") in fx.GRAPHS]
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(tr("讀不到效果預設：{exc}").format(exc=exc), 5000)
            return
        if not nodes:
            self.statusBar().showMessage(tr("這個預設裡沒有節點效果或路徑效果"), 4000)
            return
        base = os.path.splitext(it["name"])[0]

        def fn(root):
            for i, e in enumerate(nodes):
                edit.new_vfx_node(root, base if len(nodes) == 1 else f"{base} {i + 1}", e["graph"], e.get("sources") or {}, e["params"])
        self.apply_root("從 Library 匯入 VFX Node", fn)
        self.vfxnodes.show_kind("path" if nodes[-1]["filter"] == fx.PATHFX else "visual")
        self.panels.show("vfx")
        self.browsers["vfx"].set_source("project")

    def add_effects_to(self, ids, whats, label=N_("新增效果")):
        """Filters or effects (put_effect's) added to each of clips ids (批量: the picture clips of
        a selection), one undo step; when the clips' effects are not the same filters in the same
        order, they replace all of them."""
        level = self.container()
        if len({tuple(e["filter"] for e in edit.find(level, cid)[1].get("effects") or []) for cid in ids}) > 1:
            self.apply(tr("覆寫效果") + many(ids), lambda lvl: [edit.replace_effects(lvl, cid, whats) for cid in ids])
        else:
            self.apply(tr(label, "undo") + many(ids), lambda lvl: [edit.put_effect(lvl, cid, w) for cid in ids for w in whats])

    def fx_targets(self, ids, group):
        """[(clip id, its group)] for an effect's group (fx:<id> / fxmask:<id> / fxmix:<id>) of clip ids[0] in
        each of clips ids: the same filter at the same place (same_group), where it has it."""
        level = self.container()
        try:
            first = edit.find(level, ids[0])[1]
        except (edit.EditError, IndexError):
            return []
        out = []
        for cid in ids:
            try:
                g = same_group(first, edit.find(level, cid)[1], group)
            except edit.EditError:
                continue
            if g is not None:
                out.append((cid, g))
        return out

    def fx_each(self, label, ids, eid, fn):
        """fn(level, clip id, its effect id) for effect eid of clip ids[0] and the alike ones of
        the other clips ids (批量), as one undo step."""
        targets = self.fx_targets(ids, "fx:" + eid)

        def each(level):
            for cid, g in targets:
                fn(level, cid, g.split(":", 1)[1])

        self.apply(tr(label, "undo") + many(targets), each)

    # -- the node editor (節點): one clip's node effect, every change an undo step ------------------------
    def node_clip(self):
        """The clip the node editor shows: the only one selected."""
        sel = self.timeline.selected_clips_primary_first()
        if not sel:                                              # (nothing picked: the editor still shows its clip)
            kept = self._nodes_kept(sel)
            return kept["id"] if kept else None
        return sel[0]["id"] if self._nodes_shared(sel) else None

    def node_tab_requested(self, key):
        """A tab of the node editor: select a clip that has that graph (on the open timeline or compound) and show it."""
        found = None
        if self.proj:
            for c in project.walk_clips(self.container()["tracks"]):
                found = next(((c, e) for e in edit.graph_effects(c) if node_editor.tab_key(c, e) == key), None)
                if found:
                    break
        if found is None:
            self.statusBar().showMessage(tr("它用在別的時間線或複合片段裡：先打開那裡"), 5000)
            self.nodes.restore_tab()
            self.nodes._tabs_sig = None
            self.nodes.refresh_tabs()
            return
        c, e = found
        self.timeline.select(c)
        self.open_node_editor(e["id"])

    def node_tab_menu(self):
        """The + of the node editor's tabs: 新增 VFX Node (on the selected clips) first, then the project's VFX Nodes."""
        if not self.proj:
            return
        menu = Menu(self)
        menu.addAction(tr("新增 VFX Node"), self.new_vfx_in_editor)
        menu.addSeparator()
        for vid, m in (self.proj.get("vfx_nodes") or {}).items():
            menu.addAction(m["name"], lambda _=False, vid=vid: self.select_vfx_use(vid))
        menu.exec(self.nodes.tab_add.mapToGlobal(self.nodes.tab_add.rect().bottomLeft()))

    def new_vfx_in_editor(self):
        ids = self.selected_visual_ids()
        if not ids:
            self.statusBar().showMessage(tr("先在時間軸選一個畫面片段（圖片、影片、文字、複合片段）"), 4000)
            return
        self.add_vfx_to(ids, "")
        try:
            es = [e for e in edit.find(self.container(), ids[0])[1].get("effects") or [] if e.get("filter") == fx.GRAPH]
        except (KeyError, StopIteration, edit.EditError):
            return
        if es:
            self.open_node_editor(es[-1]["id"])

    def rename_vfx_tab(self, key):
        """Double-click on the tab of a VFX Node in the node editor: its name, one undo step."""
        vid = key[len("vfx:"):]
        m = ((self.proj or {}).get("vfx_nodes") or {}).get(vid)
        if m is None:
            return
        name, ok = inplace.ask_name(self, m["name"], self.nodes.tab_anchor(key))
        if ok and name.strip():
            self.apply_root("重新命名 VFX Node", edit.rename_vfx_node, vid, name)

    def open_node_editor(self, eid):
        self.panels.show("nodes")
        self.nodes.show_clip(self.timeline.selected_clips_primary_first()[0], eid)

    def on_node_add(self, eid, node, x, y):
        cid = self.node_clip()
        node = dict(node)
        dropped = node.pop("drop", False)                       # (from the 節點選擇器: put down where it was let go, not stuck to the pointer)
        if cid:
            made = []
            def add(lvl):
                nid = edit.add_graph_node(lvl, cid, eid, node, x, y)
                pair = edit.graph_of(lvl, cid, eid)["nodes"][nid].get("pair")
                made[:] = [nid] + ([pair] if pair else [])      # (a zone: its two ends together)
            self.apply("新增節點", add)
            if made and not dropped:
                self.nodes.carry(made)                         # (stuck to the pointer till a click, as Blender's)

    def on_node_remove(self, eid, ids):
        cid = self.node_clip()
        if cid:
            self.apply("刪除節點", lambda lvl: [edit.remove_graph_node(lvl, cid, eid, n) for n in ids
                                               if n in edit.graph_of(lvl, cid, eid)["nodes"]])     # (a zone's other end may be gone with it)

    def on_node_connect(self, eid, src, dst, socket, out=""):
        cid = self.node_clip()
        if cid:
            self.apply("連接節點", lambda lvl: edit.connect_graph(lvl, cid, eid, src, dst, socket, out))

    def on_node_relink(self, eid, src, dst, socket, out, old_dst, old_socket):
        cid = self.node_clip()
        if cid:
            self.apply("連接節點", lambda lvl: edit.relink_graph(lvl, cid, eid, src, dst, socket, out, old_dst, old_socket))

    def on_node_expose(self, eid, src, dst, socket):
        cid = self.node_clip()
        if cid:
            self.apply("新增效果參數", lambda lvl: edit.expose_graph_param(lvl, cid, eid, src, dst, socket))

    def on_node_item(self, eid, nid, action, sock, name, src, out):
        cid = self.node_clip()
        if cid:
            label = {"add": tr("新增選項"), "rename": tr("重新命名選項"), "remove": tr("刪除選項"), "insert": tr("接進列表"),
                     "place": tr("調整列表順序")}.get(action, tr("移動選項"))
            self.apply(label, lambda lvl: edit.node_item(lvl, cid, eid, nid, action, sock, name, src, out))

    def bake_vector_node(self, eid, nid):
        """轉成路徑片段: what vector node nid of node effect eid draws at the playhead becomes 路徑 clips (one for every outline it
        has, with its colours): the node graph stays as it is, the clips are real paths to edit."""
        cid = self.node_clip()
        level = self.container()
        clip = next((c for c in project.walk_clips(level["tracks"]) if c["id"] == cid), None) if cid else None
        if clip is None or not any(e.get("id") == eid for e in clip.get("effects") or ()):
            return
        W, H = level.get("width") or self.proj["width"], level.get("height") or self.proj["height"]
        t = min(max(self.edge_us() - clip["start_us"], 0), max(clip["duration_us"] - 1, 0))
        view = {"width": W, "height": H, "fps": self.proj["fps"], "duration_us": clip["start_us"] + clip["duration_us"],
                "tracks": [{"id": "_", "kind": "video", "clips": [dict(clip, start_us=0)]}], "compounds": self.proj.get("compounds", {})}

        def job():
            if getattr(self, "_thumb_renderer", None) is None:
                self._thumb_renderer = render.Renderer(self._thumb_video)
            try:
                return self._thumb_renderer.bake_vector(view, t / US * self.proj["fps"], W, H, eid, nid)
            finally:
                self._thumb_renderer.errors.clear()
        if getattr(self, "_thumb_pool", None) is None:
            from concurrent.futures.thread import ThreadPoolExecutor
            self._thumb_pool = ThreadPoolExecutor(1, "layer thumbnails")
        try:
            with gpu.ui_lock:
                got = self._thumb_pool.submit(job).result()
        except Exception:
            got = []
        items = [(paths, pentool.hex_of(lay.fill or lay.stroke), pentool.look_of(lay)) for lay, qpath in got
                 if (paths := pentool.paths_of_qpath(qpath))]
        if items:                                        # (all of them one undo step)
            self.add_path_clips(items, tr("轉成路徑"))
        else:
            self.statusBar().showMessage(tr("轉成路徑片段：這個節點現在沒有東西"), 4000)

    def on_node_add_exposed(self, eid, kind):
        cid = self.node_clip()
        if cid:
            self.apply("新增效果參數", lambda lvl: edit.add_exposed_param(lvl, cid, eid, kind))

    def on_node_remove_exposed(self, eid, name):
        cid = self.node_clip()
        if cid:
            self.apply("刪除效果參數", lambda lvl: edit.remove_exposed_param(lvl, cid, eid, name))

    def on_node_exposed_edited(self, eid, name, fields):
        cid = self.node_clip()
        if cid:
            self.apply("修改效果參數", lambda lvl: edit.edit_exposed_param(lvl, cid, eid, name, fields),
                       merge=("exposed", cid, eid, name, tuple(fields)))

    def on_node_exposed_moved(self, eid, name, delta):
        cid = self.node_clip()
        if cid:
            self.apply("移動效果參數", lambda lvl: edit.move_exposed_param(lvl, cid, eid, name, delta))

    def on_node_cut(self, eid, pairs):
        cid = self.node_clip()
        if cid:
            self.apply("切斷連線", lambda lvl: [edit.disconnect_graph(lvl, cid, eid, dst, sock) for dst, sock in pairs])

    def on_node_insert(self, eid, nid, x, y, src, dst, socket, out):
        cid = self.node_clip()
        if cid:
            def do(lvl):
                edit.move_graph_nodes(lvl, cid, eid, {nid: (x, y)})
                edit.insert_graph_node(lvl, cid, eid, nid, src, dst, socket, out)
            self.apply("把節點放進連線", do)

    def node_sounds(self):
        """[(level id, name, [(channel id, label)])] a 聲音來源 node can hear: every timeline and compound."""
        kinds = {"track": tr("軌道　"), "bus": tr("Bus　"), "master": ""}
        return [(kid, comp.get("name") or kid, [(i, kinds[kind] + name) for i, kind, name in soundmeter.channels(comp)])
                for kid, comp in (self.proj.get("compounds") or {}).items() if not comp.get("static")]

    def on_node_rack(self, eid, nid, name, kind):
        cid = self.node_clip()
        if cid:
            self.fx_each("全局參數節點", [cid], eid, lambda lvl, c, e: edit.set_graph_rack(lvl, c, e, nid, name, kind))

    def node_canvases(self):
        """[(compound id, name)] whose canvas a 畫布解析度 node can read (besides the clip's own and the project's): the compounds and timelines;
        not a group, which has no canvas of its own, nor a transition."""
        return [(kid, comp.get("name") or kid) for kid, comp in ((self.proj or {}).get("compounds") or {}).items()
                if comp.get("canvas") != "parent" and comp.get("kind") != "transition" and comp.get("width") and comp.get("height")]

    def on_node_canvas(self, eid, nid, canvas):
        cid = self.node_clip()
        if cid:
            self.fx_each("畫布解析度節點", [cid], eid, lambda lvl, c, e: edit.set_graph_canvas(lvl, c, e, nid, canvas))

    def on_node_sound(self, eid, nid, level, channel):
        cid = self.node_clip()
        if cid:
            self.fx_each("聲音來源", [cid], eid, lambda lvl, c, e: edit.set_graph_sound(lvl, c, e, nid, level, channel))
            self.sound_meter.request(now=True)

    def on_node_group_socket(self, what, fn, eid, gid, *args):
        cid = self.node_clip()
        if cid and gid:
            self.apply(what, lambda lvl: fn(lvl, cid, eid, gid, *args))

    def on_node_lfo(self, eid, nid, spec):
        cid = self.node_clip()
        if cid:
            self.fx_each("LFO", [cid], eid, lambda lvl, c, e: edit.set_graph_lfo(lvl, c, e, nid, spec))

    def on_node_meter(self, eid, nid, values):
        cid = self.node_clip()
        if cid:
            self.fx_each("框選聲音", [cid], eid, lambda lvl, c, e: edit.set_graph_meter(lvl, c, e, nid, values))
            self.sound_meter.request(now=True)

    def on_node_add_linked(self, eid, node, x, y, src, out):
        """A node added where a link was let go: that link goes into its first picture input."""
        cid = self.node_clip()
        if not cid:
            return
        made = []

        def do(lvl):
            nid = edit.add_graph_node(lvl, cid, eid, node, x, y)
            made.append(nid)
            g = next(e for e in edit.find(lvl, cid)[1]["effects"] if e["id"] == eid)["graph"]
            ins = [s for s, _ in nodegraph.sockets(g["nodes"][nid]) if not s.startswith(nodegraph.PARAM)]
            if ins:
                edit.connect_graph(lvl, cid, eid, src, nid, ins[0], out)
        self.apply("新增節點", do)
        if made:
            self.nodes.carry(made)

    def on_node_add_feeding(self, eid, node, x, y, dst, socket):
        """A node added where a link dragged out of an input was let go: its output goes into that input, a constant keeping
        the value the input had."""
        cid = self.node_clip()
        if not cid:
            return
        made = []
        self.apply("新增節點", lambda lvl: made.append(edit.add_graph_node_feeding(lvl, cid, eid, node, x, y, dst, socket)))
        if made:
            self.nodes.carry(made)

    def on_node_media(self, eid, ids, paths, x, y):
        """Pictures, videos and compounds dragged into the node editor: a source node each, showing it."""
        cid = self.node_clip()
        if not cid:
            return
        found = []                                         # [(kind, what set_effect_source_media takes)]
        for ident in ids:
            if ident.startswith(textpresets.PREFIX):           # a text preset (內建素材 > 文字): a text node set the same way
                style = textpresets.fields(ident, still=True)
                if style is not None:
                    found.append(("text", style))
                continue
            if ident.startswith(assets.PREFIX):                # a built-in shape, solid or gradient (內建素材): a shape node with all its parameters
                parsed = assets.parse(ident)
                if parsed and parsed[0].cat in assets.NODE_CATS:      # (a shape, a solid or a gradient)
                    found.append(("asset", {"key": parsed[0].key, "colors": parsed[1:3]}))
                elif parsed and parsed[0].cat == "particle":         # (a 粒子 setting: a 粒子系統 node that starts with it)
                    found.append(("filter", nodegraph.particle_node(ident)))
                continue
            if ident.startswith(assets.TEST_PREFIX):
                it = self.test_picture(ident)
                if it is not None:
                    found.append(("image", self._node_media("image", it["path"], it)))
                continue
            if ident.startswith("cmp:"):
                comp = self.proj.get("compounds", {}).get(ident[4:])
                if comp is not None:
                    found.append(("compound", {"compound": (ident[4:], comp)}))
                continue
            try:
                if ident.startswith("mu"):
                    key, it = self.ulib.find(ident)
                    if it is None or key not in ("videos", "images"):
                        continue
                    path = it["path"]
                    kind = "image" if key == "images" else "video"
                    info = library.probe(path)
                else:
                    it = library.item(self.proj, ident)
                    path, kind = it.get("path"), it.get("kind")
                    info = it if it.get("width") else library.probe(path)
            except Exception:
                continue
            if kind in ("image", "video") and path:
                found.append((kind, self._node_media(kind, path, info)))
        for path in paths:
            try:
                info = library.probe(path.replace("\\", "/"))
            except Exception:
                continue
            if info.get("kind") in ("image", "video") and info.get("width"):
                found.append((info["kind"], self._node_media(info["kind"], path.replace("\\", "/"), info)))
        if not found:
            self.statusBar().showMessage(tr("節點編輯器只收圖片、影片、複合片段、內建形狀、純色、漸變色、粒子和文字"), 4000)
            return
        made = []
        level = self.nodes.level

        def do(lvl):
            for i, (kind, media) in enumerate(found):
                if kind == "text":
                    nid = edit.add_graph_node(lvl, cid, eid, {"type": nodegraph.SOURCE, "kind": "text", "preset": media, **({"group": level} if level else {})}, x + 40 * i, y + 40 * i)
                    made.append(nid)
                    continue
                if kind == "filter":
                    made.append(edit.add_graph_node(lvl, cid, eid, {**media, **({"group": level} if level else {})}, x + 40 * i, y + 40 * i))
                    continue
                if kind == "asset":
                    nid = edit.add_graph_node(lvl, cid, eid, {"type": nodegraph.SOURCE, "kind": "shape", "asset": media, **({"group": level} if level else {})}, x + 40 * i, y + 40 * i)
                    made.append(nid)
                    continue
                nid = edit.add_graph_node(lvl, cid, eid, {"type": nodegraph.SOURCE, "kind": kind, **({"group": level} if level else {})}, x + 40 * i, y + 40 * i)
                edit.set_effect_source_media(lvl, cid, eid, nid, **media)
                made.append(nid)
        self.apply("拖入節點", do)
        if made:
            self.nodes.select(made[-1])

    @staticmethod
    def _node_media(kind, path, info):
        if kind == "image":
            return {"image": (path, info.get("width"), info.get("height"))}
        return {"video": (path, info.get("width"), info.get("height"), info.get("duration_us"))}

    def on_node_group(self, eid, ids):
        cid = self.node_clip()
        if cid:
            made = []
            self.apply("群組節點", lambda lvl: made.append(edit.group_graph_nodes(lvl, cid, eid, ids)))
            if made:
                self.nodes.select(made[0])

    def on_node_ungroup(self, eid, gid):
        cid = self.node_clip()
        if cid:
            self.apply("拆開群組", lambda lvl: edit.ungroup_graph(lvl, cid, eid, gid))

    def on_node_group_renamed(self, eid, gid, label):
        cid = self.node_clip()
        if cid:
            self.apply("群組名稱", lambda lvl: edit.rename_graph_group(lvl, cid, eid, gid, label))

    def on_node_renamed(self, eid, nid, label):
        cid = self.node_clip()
        if cid:
            self.apply("節點改名", lambda lvl: edit.rename_graph_node(lvl, cid, eid, nid, label))

    def on_node_group_port(self, eid, gid, member, socket, out, name, old_member, old_socket):
        cid = self.node_clip()
        if not cid:
            return

        def do(lvl):
            if old_member:
                edit.group_unplug(lvl, cid, eid, gid, old_member, old_socket)
            edit.group_port(lvl, cid, eid, gid, member, socket=socket or None, out=out, name=name or None)
        self.apply("群組的連線", do)

    def on_node_group_unplug(self, eid, gid, member, socket, output):
        cid = self.node_clip()
        if cid:
            self.apply("群組的連線", lambda lvl: edit.group_unplug(lvl, cid, eid, gid, member or None, socket or None, output))

    def on_node_viewer(self, eid, nid, out):
        cid = self.node_clip()
        if cid:
            self.apply("預覽節點", lambda lvl: edit.set_graph_viewer(lvl, cid, eid, nid or None, out))

    def on_node_paste(self, eid, data, x, y):
        cid = self.node_clip()
        if cid:
            made = []
            self.apply("貼上節點", lambda lvl: made.extend(edit.paste_graph_nodes(lvl, cid, eid, data, x, y, self.nodes.level or None)))
            if made:
                self.nodes.carry(made)

    def on_node_frame(self, eid, nid, change):
        cid = self.node_clip()
        if cid:
            self.apply("編輯框架", lambda lvl: edit.set_graph_frame(lvl, cid, eid, nid, **change))

    def on_node_used_only(self, eid, nid, on):
        cid = self.node_clip()
        if cid:
            self.apply("參數輸入只列出用到的參數" if on else "參數輸入列出所有參數", lambda lvl: edit.set_graph_node_used_only(lvl, cid, eid, nid, on))

    def on_node_width(self, eid, nid, width):
        cid = self.node_clip()
        if cid:
            self.apply("調整節點寬度", lambda lvl: edit.set_graph_node_width(lvl, cid, eid, nid, width))

    def on_node_lines(self, eid, nid, lines):
        cid = self.node_clip()
        if cid:
            self.apply("調整文字框高度", lambda lvl: edit.set_graph_node_lines(lvl, cid, eid, nid, lines))

    def on_node_reroute(self, eid, spots):
        cid = self.node_clip()
        if cid:
            self.apply("新增繞線點", lambda lvl: edit.add_graph_reroutes(lvl, cid, eid, spots))

    def on_node_duplicate(self, eid, ids):
        cid = self.node_clip()
        if cid:
            made = []
            self.apply("複製節點", lambda lvl: made.extend(edit.duplicate_graph_nodes(lvl, cid, eid, ids)))
            if made:
                self.nodes.carry(made, remove=False)

    def on_node_dissolve(self, eid, ids):
        cid = self.node_clip()
        if cid:
            self.apply("刪除節點（保留連線）", lambda lvl: [edit.dissolve_graph_node(lvl, cid, eid, n) for n in ids])

    def on_node_disconnect(self, eid, dst, socket):
        cid = self.node_clip()
        if cid:
            self.apply("中斷連線", lambda lvl: edit.disconnect_graph(lvl, cid, eid, dst, socket))

    def on_node_move(self, eid, positions):
        cid = self.node_clip()
        if cid:
            self.apply("移動節點", lambda lvl: edit.move_graph_nodes(lvl, cid, eid, positions))

    def on_node_mute(self, eid, ids, on):
        cid = self.node_clip()
        if cid:
            self.apply("停用節點" if on else "啟用節點", lambda lvl: [edit.mute_graph_node(lvl, cid, eid, n, on) for n in ids])

    def on_node_selected(self, eid, nid):
        """A node picked in the node editor: a picture / video / compound / track one is placed on the preview
        as a mask is (the node's own settings are in the 效果 panel)."""
        cid = self.node_clip()
        want = None
        if cid and nid:
            c = edit.find(self.container(), cid)[1]
            e = next((x for x in c.get("effects") or [] if x["id"] == eid), None)
            if e is not None and nid in (e.get("sources") or {}) and e["graph"]["nodes"].get(nid, {}).get("kind") != nodegraph.VECTOR:
                want = (eid, nid)                              # (a path node draws over the whole clip: nothing to place)
            if e is not None and gizmos.node_effect(e, nid, c) is not None:
                self.node_gizmo = (eid, nid)
            else:
                self.node_gizmo = None
        else:
            self.node_gizmo = None
        self.node_source = want
        self.node_mask_mode()

    def on_fx_param_edited(self, ids, group, key, value):
        """A value of an effect typed in the effects panel: set on the alike effect of every clip
        ids (each at its own playhead time, so keyframed ones get or edit the keyframe there)."""
        targets = self.fx_targets(ids, group)
        if not targets:
            return
        if self.take_commit([(cid, g, key, value) for cid, g in targets], "panel"):
            return
        times = self.clip_times([cid for cid, _g in targets])

        def each(level):
            for cid, g in targets:
                edit.set_param(level, cid, g, key, value, times[cid])

        self.apply(tr("調整效果") + many(targets), each, merge=("param", tuple(ids), group, key, round(times[ids[0]])))

    def on_fx_live_edit(self, ids, group, key, value):
        """An effect's value being typed or scrubbed: the preview shows it at once, on each clip."""
        self.sync.change([(cid, g, key, value) for cid, g in self.fx_targets(ids, group)], "panel")
        self.push_view()
        self.show_held()

    def on_backdrop_chosen(self, ids, on, hide):
        """套用至背景 / 隱藏本體 for clips ids (a filter clip has none)."""
        level = self.container()
        ids = [cid for cid in ids if edit.find(level, cid)[1]["type"] != "filter"]
        times = self.key_times(ids)
        self.apply((tr("套用至背景") if on else tr("取消套用至背景") if on is not None else tr("隱藏本體")) + many(ids),
                   lambda lvl: [edit.set_backdrop(lvl, cid, on, hide, times[cid]) for cid in ids])

    def browse_effect(self, ids):
        start = self.ulib.mirror("filters") if self.ulib else ""
        paths, _ = QFileDialog.getOpenFileNames(self, tr("選擇效果檔案"), str(start), tr("GLSL 效果 (*.glsl)"))
        if paths:                                   # several at once: one undo step
            self.add_effects_to(ids, [library.norm(p) for p in paths])

    def new_filter_file(self, folder):
        """A new filter file made from the template, opened in the user's editor."""
        if not self.ulib:
            return
        name, ok = QInputDialog.getText(self, tr("新增效果檔"), tr("名稱"), text=tr("我的效果", "name"))
        if not ok or not name.strip():
            return
        base = library.folder_dir(self.ulib.proj("filters"), self.ulib.mirror("filters"), folder)
        os.makedirs(base, exist_ok=True)
        dst = os.path.join(base, library.unique_name(base, workspace.safe_name(name, tr("我的效果", "name")) + ".glsl"))
        with open(fx.template_path(), encoding="utf-8") as fh:
            text = fh.read()
        text = re.sub(r"^// @filter .*", lambda _: f"// @filter {name.strip()}", text, count=1, flags=re.M)
        with open(dst, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        self.ul_epoch += 1
        self.request_ul_sync(0)
        self.show_library_category("filters")
        QDesktopServices.openUrl(QUrl.fromLocalFile(dst))
        self.statusBar().showMessage(tr("已建立效果檔，用編輯器改完存檔，預覽會自動更新（說明：Library > 效果 > 說明）"), 8000)

    def show_filter_doc(self):
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("效果寫法說明"))
        dlg.resize(760, 640)
        view = QTextBrowser()
        view.setOpenExternalLinks(True)
        try:
            with open(fx.doc_path(), encoding="utf-8") as fh:
                view.setMarkdown(fh.read())
        except OSError as exc:
            view.setPlainText(tr("找不到說明文件：{exc}").format(exc=exc))
        lay = QVBoxLayout(dlg)
        lay.addWidget(view)
        row = QHBoxLayout()
        if self.ulib:
            open_dir = QPushButton(tr("開啟 Library 的效果資料夾"))
            open_dir.clicked.connect(lambda: self.reveal_path(self.ulib.mirror("filters")))
            row.addWidget(open_dir)
        row.addStretch(1)
        close = QPushButton(tr("關閉"))
        close.clicked.connect(dlg.accept)
        row.addWidget(close)
        lay.addLayout(row)
        dlg.exec()

    def check_filters(self):
        """Compile the built-in filters and the ones in the Library; list the ones with mistakes."""
        refs = fx.builtin_refs(nodes=True) + [it["path"] for it in self.ulib.lib("filters")["items"]] if self.ulib else []
        bad = []
        for ref in refs:
            err = fx.check(ref)
            if err:
                bad.append(f"{fx.get(ref).name}\n    {err.strip().splitlines()[0] if err.strip() else err}")
        if bad:
            QMessageBox.warning(self, tr("效果檢查"), tr("{n} / {n2} 個效果有問題：\n\n").format(n=len(bad), n2=len(refs)) + "\n\n".join(bad))
        else:
            QMessageBox.information(self, tr("效果檢查"), tr("{n} 個效果都可以使用。").format(n=len(refs)))
