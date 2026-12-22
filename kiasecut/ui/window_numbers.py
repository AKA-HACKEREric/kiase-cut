"""The main window's part for numbers that follow something: the rack (全局參數架), expressions, LFOs and links, and a
component's parameters. One of MainWindow's bases (main_window.py); it has no state of its own."""
import os

from PySide6.QtWidgets import QFileDialog, QInputDialog

from .. import assets, components, curves, edit, fx, lfo, liveedit, mapping, project, rack, racklinks, tracking
from ..i18n import tr
from ..session import walk_path
from . import ask as questions, exprdialog, followmenu, inplace, lfodialog, mapdialog, sounddialog
from .colorpick import pick_color, qcolor, rgba
from .params import clip_name
from .timeline import US
from .window_common import _ClipNumber, _Transport


class NumbersWindow:
    def number_menu(self, menu, ids, prop):
        """What a number's right-click menu adds (the inspector's, the mask panel's, a filter's): 表達式,
        a global parameter of the rack (or a new one made from its value), and in a component its parameters."""
        if not self.proj:
            return
        try:
            c = edit.find(self.container(), ids[0])[1]
        except edit.EditError:
            return
        if racklinks.kinds(c, prop):                   # (words, a colour, a font, a switch, a menu, a vector: linked)
            self.link_menu(menu, ids, prop, c)
        if components.is_check_prop(prop) or components.is_inst_prop(prop):       # (a filter's on / off or a check box of it, a nested component's text / colour...: only a component's parameter)
            comp = self.open_component()
            if comp is not None and prop in components.props_of(c):
                sub = menu.addMenu(tr("設為元件參數"))
                sub.addAction(tr("新參數"), lambda: self.layer_param_bind("", prop, ids))
                checks = [p for p in components.params(comp) if p["kind"] == components.prop_kind(prop)]
                if checks:
                    sub.addSeparator()
                for p in checks:
                    sub.addAction(tr("交給「{name}」").format(name=p['name']), lambda pid=p["id"]: self.layer_param_bind(pid, prop, ids))
                pairs = self.bind_pairs(ids, prop)
                mine = [p for cid, pr0 in pairs for p, pr in components.bound(comp).get(cid, ()) if pr == pr0]
                if mine:
                    menu.addAction(tr("解除元件參數「{names}」").format(names=tr("、", "list").join(dict.fromkeys(p["name"] for p in mine))),
                                   lambda: self.unbind_params(pairs))
            return
        if prop not in components.number_props_of(c) + components.instance_props(c):
            return
        menu.addSeparator()
        followmenu.add_items(menu, self.proj, _ClipNumber(self, ids, prop, (c.get("expr") or {}).get(prop)))
        comp = self.open_component()
        if comp is not None:
            sub = menu.addMenu(tr("設為元件參數"))
            sub.addAction(tr("新參數"), lambda: self.layer_param_bind("", prop, ids))
            nums = [p for p in components.params(comp) if p["kind"] == "number"]
            if nums:
                sub.addSeparator()
            for p in nums:
                sub.addAction(tr("交給「{name}」").format(name=p['name']), lambda pid=p["id"]: self.layer_param_bind(pid, prop, ids))
            pairs = self.bind_pairs(ids, prop)
            mine = [(cid, p) for cid, pr0 in pairs for p, pr in components.bound(comp).get(cid, ()) if pr == pr0]
            if mine:
                menu.addAction(tr("解除元件參數「{names}」").format(names=tr("、", "list").join(dict.fromkeys(p["name"] for _c, p in mine))),
                               lambda: self.unbind_params(pairs))

    def same_props(self, ids, prop):
        """[(clip id, its prop)] of number prop of clip ids[0] on each of clips ids that has it (an effect's: the one at the same place in
        each chain, whose id is another)."""
        level = self.container()
        c0 = edit.find(level, ids[0])[1]
        out = []
        for cid in ids:
            c = edit.find(level, cid)[1]
            mine = components.prop_in(c0, prop, c)
            if mine is not None and mine in components.number_props_of(c) + components.instance_props(c):
                out.append((cid, mine))
        return out

    def set_prop_exprs(self, label, ids, prop, text):
        """text (an expression, a 映射, an LFO; "": none) is what number prop of clips ids follows."""
        pairs = self.same_props(ids, prop)
        self.apply(label, lambda level: [edit.set_prop_expr(level, cid, pr, text) for cid, pr in pairs])

    def link_pairs(self, ids, prop):
        """[(clip id, its prop)] of prop of clip ids[0] on each of clips ids (a filter's: the one at the same place in each chain)."""
        level = self.container()
        c0 = edit.find(level, ids[0])[1]
        out = []
        for cid in ids:
            mine = racklinks.prop_in(c0, prop, edit.find(level, cid)[1])
            if mine is not None:
                out.append((cid, mine))
        return out

    def set_links(self, pairs, name):
        self.apply("綁定全局參數" if name else "解除全局參數",
                   lambda level: [edit.set_prop_link(level, cid, pr, name) for cid, pr in pairs])

    def link_menu(self, menu, ids, prop, c):
        """綁定全局參數 of a value that is no number (racklinks.py): the parameters of a fitting kind."""
        menu.addSeparator()
        have = (c.get("links") or {}).get(prop)
        sub = menu.addMenu(tr("綁定全局參數（{have}）").format(have=have) if have else tr("綁定全局參數"))
        sub.addAction(tr("新增全局參數並綁定…"), lambda: self.new_rack_and_link(ids, prop))
        kinds = racklinks.kinds(c, prop)
        fit = [p for p in rack.params(self.proj) if rack.kind_of(p) in kinds]
        if fit:
            sub.addSeparator()
        for p in fit:
            a = sub.addAction(tr("{name}（{v}）").format(name=p['name'], v=tr(rack.KINDS[rack.kind_of(p)], "rack")),
                              lambda n=p["name"]: self.set_links(self.link_pairs(ids, prop), n))
            a.setCheckable(True)
            a.setChecked(p["name"] == have)
        if have:
            menu.addAction(tr("解除全局參數「{have}」").format(have=have), lambda: self.set_links(self.link_pairs(ids, prop), ""))

    def new_rack_and_link(self, ids, prop):
        """新增全局參數並綁定: a parameter of the field's kind with what it holds now, and the field follows it."""
        c = edit.find(self.container(), ids[0])[1]
        got = racklinks.current(c, prop, self.key_times(ids)[ids[0]])
        if got is None:
            return
        kind, value, items = got
        name = self.ask_rack_name(kind)
        if not name:
            return
        pairs = self.link_pairs(ids, prop)

        def fn(root):
            edit.add_rack_param(root, name, value, kind, items or None)
            level = self.container(root)
            for cid, pr in pairs:
                edit.set_prop_link(level, cid, pr, name)
        self.apply_root("新增全局參數並綁定", fn)

    def field_range(self, c, prop):
        """(lo, hi) a number usually runs between: what its field drags across (a mapping's output at first)."""
        from .inspector import PARAMS, PLACE_ROWS
        g, k = prop.split(".", 1)
        if g.startswith("fxmix:"):
            return 0.0, 100.0
        if g.startswith(("fxmask:", "fxsrc:", "place:")):
            k = prop.rpartition(".")[2]
            return next(((float(r[2]), float(r[3])) for r in (PLACE_ROWS if g.startswith("place:") else PARAMS["mask"]) if r[0] == k), (-1.0, 1.0))
        for r in PARAMS.get(g, ()):
            if r[0] == k:
                return float(r[2]), float(r[3])
        try:
            if g == "asset":
                info = assets.FIELD_INFO[k]
                return float(info[2]), float(info[3])
            if g.startswith("fx:"):
                e = next(e for e in c.get("effects") or [] if e["id"] == g[3:])
                q = next(q for q in fx.def_of(e).params if q.name == k)
                return float(q.lo), float(q.hi)
        except (KeyError, StopIteration, IndexError, TypeError):
            pass
        return 0.0, 100.0

    def bind_rack(self, ids, prop, name):
        """綁定全局參數: the number follows rack parameter `name`, through a 映射 asked for now."""
        c = edit.find(self.container(), ids[0])[1]
        have = (c.get("expr") or {}).get(prop)
        m = have if mapping.is_mapping(have) and have.get("src") == name else mapping.make(src=name)
        vals = rack.values(self.proj, self.playhead_us())
        x = vals.get(name)
        out = mapdialog.ask_mapping(self, tr("綁定：{v}").format(v=components.prop_label(c, prop)), m, tr("全局參數「{name}」").format(name=name),
                                    None if x is None else float(x), vals, self.field_range(c, prop))
        if out is not None:
            self.set_prop_exprs("綁定全局參數", ids, prop, out)

    def new_rack_and_bind(self, ids, prop):
        """新增全局參數並綁定: a rack parameter with the number's value now, and the number follows it."""
        c = edit.find(self.container(), ids[0])[1]
        t = self.key_times(ids)[ids[0]]
        cur = components.number_at(c, prop, t)
        taken = {p["name"] for p in rack.params(self.proj)}
        name, k = "param", 1
        while f"{name}{k}" in taken:
            k += 1
        name, ok = QInputDialog.getText(self, tr("新增全局參數"), tr("名稱（在表達式裡直接寫它；英文字母、數字、_）："), text=f"{name}{k}")
        name = name.strip()
        if not ok or not name:
            return
        why = rack.name_problem(self.proj, name)
        if why:
            self.statusBar().showMessage(why, 5000)
            return

        out = mapdialog.ask_mapping(self, tr("綁定：{v}").format(v=components.prop_label(c, prop)), mapping.make(src=name),
                                    tr("新的全局參數「{name}」").format(name=name), cur, {name: cur}, self.field_range(c, prop))
        if out is None:
            return
        pairs = self.same_props(ids, prop)

        def fn(root):
            edit.add_rack_param(root, name, cur)
            level = self.container(root)
            for cid, pr in pairs:
                edit.set_prop_expr(level, cid, pr, out)
        self.apply_root("新增全局參數並綁定", fn)

    def ask_prop_expr(self, ids, prop):
        """表達式…: the expression a clip's number follows, asked for now (on every clip selected)."""
        c = edit.find(self.container(), ids[0])[1]
        label = components.prop_label(c, prop)
        have = (c.get("expr") or {}).get(prop, "")
        text = exprdialog.ask_expression(
            self, tr("表達式：{label}").format(label=label), have if isinstance(have, str) else "",       # (an LFO or a 映射 there: no words to start from)
            {"value": components.number_at(c, prop, 0), "time": 0.0, "progress": 0.0, "duration": 1.0,
             **rack.values(self.proj, self.playhead_us())},
            default="value",
            note=tr("value 是這個數字原本的值（關鍵幀的結果）；time 是片段內的秒數、progress 是 0–1 的進度；"
                 "全局參數直接寫名字。例：value + wiggle(2, 30)、100 * Math.abs(Math.sin(time))。"))
        if text is not None:
            self.set_prop_exprs("表達式", ids, prop, "" if text == "value" else text)

    def ask_prop_lfo(self, ids, prop):
        """LFO…: the number swings along a wave of its own (lfo.py), asked for now. Several clips: a field they do
        not agree on shows "--", and only the fields changed are written (each keeps its own for the rest)."""
        specs, pairs = [], self.same_props(ids, prop)
        ids = [cid for cid, _pr in pairs]
        for cid, pr in pairs:
            c = edit.find(self.container(), cid)[1]
            have = (c.get("expr") or {}).get(pr)
            lo, hi = self.field_range(c, pr)
            specs.append(have if lfo.is_lfo(have) else lfo.make(offset=components.number_at(c, pr, 0), amp=(hi - lo) / 10))
        c = edit.find(self.container(), ids[0])[1]
        seconds = project.expr_time(c, prop, 0, c["duration_us"])[1] / US

        def now():
            t = self.clip_time(ids[0])
            return project.expr_time(c, prop, t, c["duration_us"])[0] / US if 0 <= t <= c["duration_us"] else None

        out = self.while_live("lfo", lambda live: lfodialog.ask_lfo_each(
            self, tr("LFO：{v}").format(v=components.prop_label(c, prop)), specs,
            tr("這個數字會跟著低頻振盪器擺動（時間是片段內的秒數）：數字 = 偏移 ± 振幅 × 波形。"), clip=True,
            live=lambda got: live([(cid, "expr", pr, sp) for (cid, pr), sp in zip(pairs, got)]), seconds=seconds, now=now,
            transport=self.dialog_transport(), beats=lambda: self.lfo_beats(ids), controls=self.lfo_controls(),
            by=rack.Moments(self.view(), edit.abs_start(self.container(), ids[0]) - project.expr_time(c, prop, 0, 0)[0])))
        if out is not None:
            self.apply("LFO", lambda level: [edit.set_prop_expr(level, cid, pr, sp) for (cid, pr), sp in zip(pairs, out)])

    def copy_prop_lfo(self, cid, prop):
        c = edit.find(self.container(), cid)[1]
        lo, hi = self.field_range(c, prop)
        lfodialog.copy_lfo(c["expr"][prop], hi - lo, (self.level_key(), edit.abs_start(self.container(), cid) / US))
        self.statusBar().showMessage(tr("已複製 LFO：在別的數字上按右鍵 ▸ 貼上 LFO"), 4000)

    def paste_prop_lfo(self, ids, prop):
        """The LFO copied, on this number of clips ids: about where each one's number is, as far of its range as it went of its own."""
        pairs = self.same_props(ids, prop)

        def paste(level):
            for cid, pr in pairs:
                c = edit.find(level, cid)[1]
                have = (c.get("expr") or {}).get(pr)
                centre = have["offset"] if lfo.is_lfo(have) and not have.get("rel") else components.number_at(c, pr, 0)
                lo, hi = self.field_range(c, pr)
                edit.set_prop_expr(level, cid, pr, lfodialog.paste_lfo(centre, hi - lo, True, (self.level_key(), edit.abs_start(level, cid) / US)))

        self.apply("貼上 LFO", paste)

    def lfo_controls(self, but=None):
        """The names of the global parameters that can control an LFO's amplitude and speed: for the one of parameter `but`, those
        that do not follow it."""
        def follows(p, seen=()):
            return p is but or any(q["name"] in rack.refs(self.proj, p) and q["name"] not in seen and follows(q, (*seen, p["name"]))
                                   for q in rack.params(self.proj))

        ps = [p for p in rack.params(self.proj) if rack.kind_of(p) in rack.NUMERIC and not (but is not None and follows(p))]
        return {"amp": [p["name"] for p in ps], "rate": [p["name"] for p in ps if rack.kind_of(p) in rack.DRIVEN and not rack.driven(p)]}

    def lfo_beats(self, ids):
        """edit.beats_for the clips ids of the open level: where the beats of its sounds are on each one's own clock."""
        return edit.beats_for(self.container(), [edit.abs_start(self.container(), cid) for cid in ids], ids=True)

    def dialog_transport(self):
        """The preview's playback, for a dialog that lets it go on."""
        return _Transport(self)

    def open_rack(self):
        """工具 > 全局參數架: the panel, brought to the front."""
        self.panels.show("rack")
        self.show_rack()

    def show_rack(self):
        """Keep the rack panel in step with the project and the playhead."""
        if self.proj and self.panels["rack"].isVisible():
            t = self.playhead_us()
            self.rack_panel.fill(self.sync.holds.rack_root(self.proj, t), t)

    def ask_rack_name(self, kind="number"):
        """The name of a new global parameter of kind, asked for now ("" : given up, or not usable)."""
        taken = {p["name"] for p in rack.params(self.proj)}
        k = 1
        while f"param{k}" in taken:
            k += 1
        name, ok = QInputDialog.getText(self, tr("新增全局參數（{v}）").format(v=tr(rack.KINDS[kind], "rack")),
                                        tr("名稱（在表達式裡直接寫它；英文字母、數字、_）："), text=f"param{k}")
        name = name.strip()
        why = rack.name_problem(self.proj, name) if ok and name else None
        if why:
            self.statusBar().showMessage(why, 5000)
        return name if ok and not why else ""

    def ask_rack_items(self, title, items):
        """A menu parameter's choices, one a line (None: given up, or none left)."""
        text, ok = QInputDialog.getMultiLineText(self, title, tr("選項（一行一個）："), "\n".join(items))
        got = rack.clean_items(text.split("\n")) if ok else []
        if ok and not got:
            self.statusBar().showMessage(tr("選單至少要有一個選項"), 5000)
        return got or None

    def add_rack_param(self, kind="number"):
        name = self.ask_rack_name(kind)
        if not name:
            return
        items = None
        if kind == "menu":
            items = self.ask_rack_items(tr("{name} 的選項").format(name=name), rack.DEFAULT_ITEMS)
            if items is None:
                return
        self.apply_root("新增全局參數", edit.add_rack_param, name, None, kind, items)

    def on_rack_action(self, rid, action, arg):
        p = rack.find(self.proj, rid)
        if p is None:
            return
        t = self.playhead_us()
        if action == "value":
            if self.take_commit([(liveedit.RACK, rid, "value", arg)], "rack"):
                self.show_rack()
                return
            self.apply_root("調整全局參數", edit.set_rack_value, rid, arg, t, merge=("rack", rid, round(t)))
        elif action == "key":
            self.apply_root("全局參數關鍵幀", edit.toggle_rack_key, rid, t)
        elif action == "easing":
            self.apply_root("全局參數曲線", edit.set_rack_easing, rid, t, arg)
        elif action in ("up", "down"):
            self.apply_root("全局參數順序", edit.move_rack_param, rid, -1 if action == "up" else 1)
        elif action == "items":
            items = self.ask_rack_items(tr("{name} 的選項").format(name=p['name']), p.get("items") or [])
            if items is not None:
                self.apply_root("全局參數選項", edit.set_rack_items, rid, items)
        elif action == "rename":
            name, ok = QInputDialog.getText(self, tr("重新命名全局參數"), tr("名稱："), text=p["name"])
            if ok and name.strip() != p["name"]:
                self.apply_root("重新命名全局參數", edit.rename_rack_param, rid, name)
        elif action == "expr":
            others = {q["name"]: v for q, v in ((q, rack.values(self.proj, t).get(q["name"], 0.0))
                                                 for q in rack.params(self.proj)) if q is not p}
            text = exprdialog.ask_expression(
                self, tr("表達式：{name}").format(name=p['name']), p.get("expr", ""), {"input": float(curves.value(p.get("value", 0.0), t)),
                                                                 "time": t / US, **others},
                note=tr("input 是這個參數自己的值；time 是時間線的秒數；其他全局參數直接寫名字（不能繞一圈讀回自己）。"))
            if text is not None:
                self.apply_root("全局參數表達式", edit.set_rack_expr, rid, "" if text == "input" else text)
        elif action == "lfo":
            out = self.while_live("lfo", lambda live: lfodialog.ask_lfo(
                self, tr("LFO：{name}").format(name=p['name']), p.get("lfo") or lfo.make(offset=float(curves.value(p.get("value", 0.0), t))),
                tr("這個全局參數會是低頻振盪器的輸出（時間是時間線的秒數）：值 = 偏移 ± 振幅 × 波形；"
                   "原本的值不再用，表達式的 input 會是 LFO 的輸出。"),
                live=lambda got: live([(liveedit.RACK, rid, "lfo", got[0])]), now=lambda: self.playhead_us() / US,
                transport=self.dialog_transport(), beats=lambda: edit.beats_for(self.proj, [0], ids=True),
                controls=self.lfo_controls(p), by=rack.Moments(self.proj, 0)))
            if out is not None:
                self.apply_root("全局參數 LFO", edit.set_rack_lfo, rid, out)
        elif action == "lfo_copy":
            if lfo.is_lfo(p.get("lfo")):
                lfodialog.copy_lfo(p["lfo"], None, (self.proj["active_timeline"], 0.0))
                self.statusBar().showMessage(tr("已複製 LFO：在別的數字上按右鍵 ▸ 貼上 LFO"), 4000)
        elif action == "lfo_paste":
            centre = p["lfo"]["offset"] if lfo.is_lfo(p.get("lfo")) else float(curves.value(p.get("value", 0.0), t))
            got = lfodialog.paste_lfo(centre, None, False, (self.proj["active_timeline"], 0.0))
            if got is not None:
                self.apply_root("貼上 LFO", edit.set_rack_lfo, rid, got)
        elif action == "lfo_off":
            self.apply_root("取消全局參數 LFO", edit.set_rack_lfo, rid, None)
        elif action == "sound":
            steps = walk_path(self.proj, self.path_ids)
            level = steps[-1][2] if steps else self.proj["active_timeline"]
            out = sounddialog.ask_sound(self, tr("聲音來源：{name}").format(name=p['name']), self.proj, p.get("sound"), level,
                                        self.cache_dir(), t, self.dialog_transport())
            if out is not None:
                self.apply_root("全局參數聲音來源", edit.set_rack_sound, rid, out)
        elif action == "sound_off":
            self.apply_root("取消全局參數聲音來源", edit.set_rack_sound, rid, None)
        elif action == "track_ref":
            found = tracking.find_clip(self.proj, (p.get("track") or {}).get("clip"))
            if found is not None:
                self.apply_root("追蹤的中心點", tracking.set_rack_ref, rid, round(t - found[2]))
        elif action == "track_ref_first":
            self.apply_root("追蹤的中心點", tracking.set_rack_ref, rid, None)
        elif action == "track_off":
            self.apply_root("取消追蹤來源", tracking.set_rack_track, rid, None)
        elif action == "delete":
            n = rack.users(self.proj, p["name"])
            if n and not questions.question(self, "delete_rack", tr("刪除全局參數"), tr("有 {n} 個片段用到「{name}」，刪除後它們會讀不到這個名字（欄位維持原樣）。要繼續嗎？").format(n=n, name=p['name'])):
                return
            self.apply_root("刪除全局參數", edit.delete_rack_param, rid)

    def import_rack(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("匯入全局參數"), self.app_root(), tr("全局參數架 (*.json)"))
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as fh:
                items = rack.parse_import(fh.read())
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(tr("匯入失敗：{exc}").format(exc=exc), 5000)
            return
        self.apply_root("匯入全局參數", edit.import_rack, items)

    def export_rack(self):
        if not rack.params(self.proj):
            self.statusBar().showMessage(tr("還沒有全局參數可以匯出"), 3000)
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("匯出全局參數"), os.path.join(self.app_root(), tr("參數架") + ".json"),
                                              tr("全局參數架 (*.json)"))
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(rack.export_text(self.proj))
            self.statusBar().showMessage(tr("已匯出 {path}").format(path=path), 4000)

    def layer_param_expr(self, pid, cid, prop):
        """The 映射 a number parameter sets a layer's prop through, asked for now."""
        self.ask_bind_mapping(pid, [cid], prop)

    def ask_bind_mapping(self, pid, ids, prop):
        """映射: how component parameter pid's value becomes prop of layers ids (the first one's is shown)."""
        kid = self.open_kid()
        comp = self.open_component()
        p = components.param(comp, pid) if comp else None
        if p is None or p["kind"] != "number":
            return
        c = edit.find(comp, ids[0])[1]
        have = components.expr_of(p, ids[0], prop)
        if mapping.is_mapping(have):
            m = have
        elif have != "input":                              # (an expression written before: as it was)
            m = mapping.make(mode="js", js=have)
        else:
            m = mapping.make()
        cur = components.default(comp, p)
        out = mapdialog.ask_mapping(self, tr("映射：{name} → {v}").format(name=p['name'], v=components.prop_label(c, prop)), m,
                                    tr("元件參數「{name}」").format(name=p['name']), cur, {}, self.field_range(c, prop))
        if out is not None:
            self.apply_root("參數映射", lambda root: [edit.set_bind_expr(root, kid, pid, cid, pr, out) for cid, pr in self.bind_pairs(ids, prop)])

    def bind_pairs(self, ids, prop):
        """[(layer id, its prop)] of prop of layer ids[0] on each of layers ids (a filter's: the one at the same place in each chain)."""
        comp = self.open_component()
        if comp is None:
            return []
        c0 = edit.find(comp, ids[0])[1]
        out = []
        for cid in ids:
            mine = components.prop_in(c0, prop, edit.find(comp, cid)[1])
            if mine is not None:
                out.append((cid, mine))
        return out

    def unbind_params(self, binds):
        if self.open_kid():
            self.apply_root("解除參數", edit.unbind_param, self.open_kid(), binds)

    def layer_param_bind(self, pid, prop, ids):
        """設為參數: prop of layers ids set by parameter pid, or ("") by a new one (named now)."""
        kid = self.open_kid()
        comp = self.proj["compounds"].get(kid) if kid else None
        if not components.is_component(comp):
            return
        binds = self.bind_pairs(ids, prop)
        if not binds:
            return
        if pid:
            self.apply_root("設為參數", edit.bind_param, kid, pid, binds)
        else:
            c = edit.find(comp, ids[0])[1]
            label = components.prop_label(c, prop)
            name, ok = QInputDialog.getText(self, tr("新參數"), tr("參數名稱："),
                                            text=label if len(ids) > 1 else f"{clip_name(c)} {label}")
            if not ok:
                return
            made = self.apply_root("新增參數", edit.add_param, kid, components.prop_kind(prop), name, binds)
            pid = made["id"] if made else None
        if pid and components.prop_kind(prop) == "number":
            self.ask_bind_mapping(pid, ids, prop)

    def layer_param_add(self, kind):
        """新增參數: a parameter of the open compound made by hand, of kind (the compound becomes a component if it is not one)."""
        kid = self.open_kid()
        comp = self.proj["compounds"].get(kid) if kid and self.proj else None
        if comp is None:
            return
        name, ok = QInputDialog.getText(self, tr("新參數"), tr("參數名稱："), text=components.KINDS[kind])
        if ok:
            self.apply_root("新增參數", lambda root: edit.add_param(root, kid, kind, name, [], make=True))

    def layer_param_action(self, action, pid):
        """The 參數 list: set a parameter's default, rename, restack or delete it."""
        kid = self.open_kid()
        comp = self.proj["compounds"].get(kid) if kid else None
        p = components.param(comp, pid)
        if p is None:
            return
        if action.startswith("kind:"):
            self.apply_root("改參數種類", edit.set_param_kind, kid, pid, action[5:])
        elif action == "rename":
            name, ok = inplace.ask_name(self, p["name"])
            if ok:
                self.apply_root("重新命名參數", edit.rename_param, kid, pid, name)
        elif action in ("up", "down"):
            self.apply_root("參數順序", edit.move_param, kid, pid, -1 if action == "up" else 1)
        elif action == "delete":
            n = sum(1 for _tl, _p, c in project.compound_uses(self.proj).get(kid) or []
                    if pid in (c.get("params") or {}))
            if n and not questions.question(self, "delete_param", tr("刪除參數"), tr("有 {n} 個片段自己設定了「{name}」，刪除後這些設定會消失。要繼續嗎？").format(n=n, name=p['name'])):
                return
            self.apply_root("刪除參數", edit.delete_param, kid, pid)
        elif action == "default":
            v = components.default(comp, p)
            if p["kind"] == "text":
                v, ok = QInputDialog.getMultiLineText(self, p["name"], tr("預設的文字："), v)
            elif p["kind"] == "color":
                col = pick_color(self, qcolor(assets.hex_of(v)), p["name"])
                v, ok = (rgba(col), True) if col is not None else (None, False)
            elif p["kind"] == "number":
                v, ok = QInputDialog.getDouble(self, p["name"], tr("預設的值："), float(v), -1e9, 1e9, 4)
            elif p["kind"] == "image":
                v, _ = QFileDialog.getOpenFileName(self, p["name"], self.root or "",
                                                   tr("圖片 (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff *.svg)"))
                v, ok = v.replace("\\", "/"), bool(v)
            else:
                v, ok = not v, True
            if ok:
                self.apply_root("參數預設值", edit.set_param_default, kid, pid, v)

    def param_default_dropped(self, pid, path):
        """A picture dropped on a picture parameter in the 參數 list: its new default."""
        kid = self.open_kid()
        if kid and components.param(self.proj["compounds"].get(kid), pid) is not None:
            self.apply_root("參數預設值", edit.set_param_default, kid, pid, path.replace("\\", "/"))
