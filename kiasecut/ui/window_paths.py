"""The main window's part for drawn paths: the pen, the pencil and the shape tool, shapes combined and cut by each other.
One of MainWindow's bases (main_window.py); it has no state of its own."""
import copy
import json

from PySide6.QtWidgets import QInputDialog, QMessageBox

from .. import assets, edit, fx, library, project, render, textvars, userlib, vector
from ..i18n import tr
from ..importers import svg as svgfile
from . import pentool
from .window_common import _changes_open, many


class PathsWindow:
    def toggle_pen(self):
        """The 鋼筆 button: start drawing a path, or end the tool (an open path is kept as it is)."""
        if self.pen_btn.isChecked():
            if not self.preview.pen_begin():
                if not self.preview.pen_edit():
                    self.pen_btn.setChecked(False)
        elif self.preview.pen is not None:
            self.preview._pen_finish() if self.preview.pen["edit"] is None else self.preview.pen_end()

    def toggle_pencil(self):
        """The 鉛筆 button: start the pencil, or end the tool."""
        if self.pencil_btn.isChecked():
            if not self.preview.pencil_begin():
                self.pencil_btn.setChecked(False)
        else:
            self.preview.pencil_end()

    def on_pencil_toggled(self, on):
        """The pencil started or ended (a key, a button, another tool): its button and the tool strip follow."""
        self.pencil_btn.setChecked(on)
        if on and not self.guides_btn.isChecked():
            self.guides_btn.setChecked(True)
            self.toggle_guides()
        if getattr(self, "tool_strip", None) is not None:
            self.tool_strip.sync()

    @_changes_open
    def on_shape_drawn(self, key, rect):
        """A shape dragged out on the picture (形狀工具): a new shape clip of that size, where it was drawn, at the playhead."""
        if not self.ensure_project():
            return
        made = self.new_asset(assets.ident(key, *self.assets.colors))
        if made is None:
            return
        params = dict(made[0], w=max(1, round(rect.width())), h=max(1, round(rect.height())))
        path = self.store_asset(params)
        if not path:
            return
        level = self.container()
        W, H = level.get("width") or self.proj["width"], level.get("height") or self.proj["height"]
        start = self.edge_us()

        def fn(lvl):
            c = library.place_item(lvl, assets.item(params, path), None, start)
            c["asset"] = params
            tf = c.setdefault("transform", {})
            tf["x"], tf["y"] = round((rect.center().x() - W / 2) / (W / 2), 5), round((H / 2 - rect.center().y()) / (H / 2), 5)
            return c
        self.apply("加入內建素材", fn, select=lambda c: c["id"])

    def on_pen_toggled(self, on):
        """The pen tool started or ended: its points are drawn with the preview's guides, so starting it turns them on."""
        self.pen_btn.setChecked(on)
        if on and not self.guides_btn.isChecked():
            self.guides_btn.setChecked(True)
            self.toggle_guides()

    def on_pen_finished(self, paths):
        """A path drawn with the pen tool: a new 路徑 clip at the playhead, as big as the path, where it was drawn."""
        self.add_path_clip(paths, "鋼筆路徑")

    def add_path_clip(self, paths, label, color="#ffffff", remove=(), keep=None, blend=None, look=None, into=None, swap=None):
        """A new 路徑 clip of paths (canvas px) at the playhead, where they are (remove: clips taken away in the same undo step;
        into: the id of a group it goes into, on a new track on top of its clips - paths in that group's canvas; swap: the id
        of a clip it takes the place of, on that clip's track - paths in the canvas of the level or group that clip is in)."""
        self.add_path_clips([(paths, color, look)], label, remove, keep, blend, into, swap)

    @_changes_open
    def add_path_clips(self, items, label, remove=(), keep=None, blend=None, into=None, swap=None):
        """add_path_clip of every (paths, color, look) of items, in one undo step (the last one selected)."""
        if not self.ensure_project():
            return
        made = []
        for paths, color, paint in items:
            params, centre = assets.path_params(paths, color)
            if paint:                                    # (a vector layer's own paint)
                params = assets.normalize(dict(params, **paint))
            path = self.store_asset(params)
            if path:
                made.append((params, centre, path))
        if not made:
            return
        level = self.container()
        W, H = level.get("width") or self.proj["width"], level.get("height") or self.proj["height"]
        start = self.edge_us()

        if into is not None:                             # (a group's clips are timed from its content's start)
            try:
                start -= edit.abs_start(level, into) - edit.find(level, into)[1].get("source_start_us", 0)
            except edit.EditError:
                return

        def fn(lvl):
            spot = None
            if swap is not None:                         # (its track and place there: what it is drawn over stays so)
                t, old = edit.find(lvl, swap)
                spot = (t, t["clips"].index(old))
            if remove:
                edit.delete_many(lvl, list(remove))
            for params, (cx, cy), path in made:
                if spot is not None:
                    c = library.clip_from(assets.item(params, path), start)
                    spot[0]["clips"].insert(spot[1], c)
                else:
                    holder = edit.find(lvl, into)[1] if into is not None else lvl
                    c = library.place_item(holder, assets.item(params, path), None, start)
                c["asset"] = params
                for k, v in (keep or {}).items():
                    c[k] = copy.deepcopy(v)
                if blend and blend[0]:
                    c["blend"] = blend[0]
                tf = c.setdefault("transform", {})
                tf["x"], tf["y"] = round((cx - W / 2) / (W / 2), 5), round((H / 2 - cy) / (H / 2), 5)
                if blend and blend[1] is not None:
                    tf["opacity"] = blend[1]
            return c
        self.apply(label, fn, select=lambda c: c["id"])

    SHAPE_FAMILIES_NOT = project.BOOLEAN_NOT

    def _outline_of(self, box):
        """(QPainterPath in canvas px, colour #rrggbb[aa]) of a shape clip's or text clip's outline as drawn at the playhead, or None."""
        c = box.clip
        if c.get("asset") and c["asset"].get("family") not in self.SHAPE_FAMILIES_NOT:
            q = assets.at(c["asset"], box.t)
            qp = vector.parse_d(assets.outline_d(q, q["w"], q["h"]))
            qp.translate(-q["w"] / 2, -q["h"] / 2)
            return box.xf().map(qp), q.get("color") or "#ffffff"
        if c["type"] == "text":
            spec = textvars.clip_spec(c, box.t, render.TEXT_FIELDS)
            layers = vector.text_layers(spec, box.H)
            if layers:
                col = assets.hex_of(layers[0].fill) if layers[0].fill else "#ffffff"
                return box.xf().map(layers[0].path), col
        return None

    def to_path(self, boxes):
        """轉成路徑: shapes and texts become 路徑 clips (same place in time, mask, effects, blend, opacity), the old ones go."""
        done = 0
        for b in boxes:
            got = self._outline_of(b)
            if got is None:
                continue
            paths = pentool.paths_of_qpath(got[0])
            if not paths:
                continue
            old = b.clip
            keep = {k: copy.deepcopy(old[k]) for k in ("mask", "effects", "start_us", "duration_us") if old.get(k) is not None}
            blend = (old.get("blend"), (old.get("transform") or {}).get("opacity"))
            # (a clip inside a group - a boolean group's operand too - stays in it, where it was among its clips: its outline
            # is in that group's canvas, b being measured there)
            swap = old["id"] if getattr(b, "lifted", False) else None
            self.add_path_clip(paths, "轉成路徑", got[1], remove=[old["id"]], keep=keep, blend=blend, swap=swap)
            done += 1
        if not done:
            self.statusBar().showMessage(tr("轉成路徑：只能轉形狀和文字"), 4000)

    def expand_svg(self, cid=None):
        """展開 SVG: the selected clips that show an SVG file (cid: the clip right-clicked - all the selected ones when it is one of
        them) each become a group of its shapes, in their place (importers/svg.py). What stays a picture is said in the status bar."""
        ids = [c["id"] for c in self.selected_clips_of(svgfile.can_expand)]
        if cid is not None and cid not in ids:
            ids = [cid]
        if not self.proj or not ids:
            self.statusBar().showMessage(tr("先選取 SVG 圖片"), 3000)
            return
        done = self.apply_root("展開 SVG", lambda root: svgfile.expand_many(root, self.container(root), ids, self.asset_media_dir()))
        if not done:
            return
        groups, kept, left = done
        self._select_new(groups)
        say = []
        if kept:
            say.append(tr("{n} 個部分不能變成形狀，留成圖片（{why}）").format(n=len(kept), why=tr("、").join(dict.fromkeys(why for _n, why in kept))))
        if left:
            say.append(tr("群組沒有這些，沒有帶過去：{what}").format(what=tr("、").join(left)))
        self.statusBar().showMessage(tr("已展開。{notes}").format(notes=tr("；").join(say)), 9000 if say else 3000)

    def path_boolean(self, op, name):
        """路徑運算 (非破壞性): the selected shapes / texts / boolean groups (two or more) go into a new boolean group, drawn
        as one path - 聯集, 差集 (the lowest one minus the others), 交集 or 排除 - painted as the lowest; they stay as they are
        inside it, so they can still be moved, turned and animated, and a boolean group among them is combined as the one
        path it draws (nested: a boolean of booleans). One boolean group selected alone changes its operation instead.
        轉成路徑 makes it a path of its own (to_path)."""
        done = [c for c in self.selected_clips_of(lambda c: project.is_group(c) and (c.get("matte") or {}).get("boolean"))]
        if len(done) == 1 and len(self.timeline.selected_ids) == 1:
            self.apply("路徑運算：{name}".format(name=name), lambda lvl: [edit.set_group_boolean(lvl, g["id"], op) for g in done])
            return
        picked = self.selected_clips_of(project.boolean_operand)
        inside = {k["id"] for c in picked if project.is_group(c) for k in project.walk_clips(c["tracks"])}
        ids = [c["id"] for c in picked if c["id"] not in inside]     # (an operand of a boolean group picked with it: the group)
        if len(ids) < 2:
            self.statusBar().showMessage(tr("路徑運算：先選兩個以上的形狀、文字或布林群組（Shift+點）"), 5000)
            return

        def fn(root):
            level = self.container(root)
            g = edit.make_group(root, level, ids)
            edit.set_group_boolean(level, g["id"], op)
            g["name"] = tr("路徑運算：{name}").format(name=tr(name))
            return g
        g = self.apply_root("路徑運算：{name}".format(name=name), fn, select=lambda g: g["id"])
        if g:
            self.timeline.open_groups.add(g["id"])
            self.timeline._layout()
            self.timeline.update()

    def flatten_booleans(self, groups):
        """轉成路徑 of boolean groups: each becomes a 路徑 clip of what it draws now (same place in time, mask, effects, blend,
        opacity), the group and its shapes go."""
        W, H = self.level_size()
        fps = self.proj["fps"]
        done = 0
        for g in groups:
            t = min(max(self.edge_us() - g["start_us"], 0), g["duration_us"])
            got = render.boolean_path(render.group_content(g, W, H), project.source_time(g, t), W, H, fps)
            if not got:
                continue
            world = render.clip_world(g, t, W, H)
            paths = pentool.paths_of_qpath(world.map(got[0].translated(-W / 2, -H / 2)))
            if not paths:
                continue
            keep = {k: copy.deepcopy(g[k]) for k in ("mask", "effects", "start_us", "duration_us") if g.get(k) is not None}
            self.add_path_clip(paths, "轉成路徑", got[1], remove=[g["id"]], keep=keep,
                               blend=(g.get("blend"), (g.get("transform") or {}).get("opacity")))
            done += 1
        if not done:
            self.statusBar().showMessage(tr("轉成路徑：這個布林群組現在沒有東西"), 4000)

    def mask_by_shape(self):
        """選取一個內建形狀或鋼筆路徑，再加選要被切的片段：它們用那個形狀當遮罩（形狀本身只當遮罩、不畫出來；它的軌道不變）。"""
        tl = self.timeline
        if not self.proj or not tl.selected_ids:
            return
        clips = {c["id"]: c for c in project.walk_clips(self.container()["tracks"]) if c["id"] in tl.selected_ids}
        shapes = [c for c in clips.values() if c.get("asset") and c["asset"].get("family") not in ("solid", "gradient", "empty", "grid")]
        shape = next((c for c in shapes if c["asset"].get("family") == "path"), shapes[0] if shapes else None)
        others = [i for i in clips if shape is None or i != shape["id"]]
        if shape is None or not others:
            self.statusBar().showMessage(tr("先選一個形狀或鋼筆路徑，再加選要被它切的片段（Ctrl+點）"), 5000)
            return
        size = self.level_size()
        self.apply("用路徑當遮罩", lambda lvl: edit.mask_by_shape(lvl, shape["id"], others, size))

    def cut_by_shapes(self):
        """用形狀切開: the one selected clip that is not a shape, cut into a piece for each selected shape (edit.cut_by_shapes)."""
        tl = self.timeline
        if not self.proj or not tl.selected_ids:
            return
        clips = [c for c in project.walk_clips(self.container()["tracks"]) if c["id"] in tl.selected_ids]
        shapes = [c for c in clips if c.get("asset") and c["asset"].get("family") not in ("solid", "gradient", "empty", "grid")]
        others = [c for c in clips if c not in shapes]
        if not shapes or len(others) != 1:
            self.statusBar().showMessage(tr("選一個要切的片段，再加選幾個形狀或鋼筆路徑（Ctrl+點）：每個形狀切出一片"), 5000)
            return
        size = self.level_size()
        self.apply("用形狀切開", lambda lvl: edit.cut_by_shapes(lvl, others[0]["id"], [c["id"] for c in shapes], size))

    def path_presets(self):
        """[(name, path)] of the Library's 效果預設 that hold a 路徑效果 (the path effect menu's 我的預設)."""
        out = []
        for it in sorted(self.ulib.lib("presets")["items"], key=lambda i: i["name"].lower()):
            try:
                with open(it["path"], encoding="utf-8") as fh:
                    if fx.PATHFX in {e.get("filter") for e in json.load(fh).get("effects") or []}:
                        out.append((it["name"], it["path"]))
            except (OSError, ValueError, AttributeError):
                continue
        return out

    def use_preset_on(self, ids, path):
        """A 效果預設's effects put on clips ids, one undo step."""
        try:
            effects = userlib.load_preset(path)
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(tr("讀不到效果預設：{exc}").format(exc=exc), 5000)
            return
        self.apply(tr("套用效果預設") + many(ids), lambda lvl: [edit.put_effect(lvl, cid, e) for cid in ids for e in effects])

    def save_selected_shape(self, folder):
        """The Library's 存選取的路徑: the selected path clip's drawing, as a 向量圖形."""
        clip = next((c for c in self.timeline.selected_clips_primary_first()
                     if (c.get("asset") or {}).get("family") == "path"), None)
        if clip is None or not self.ulib:
            self.statusBar().showMessage(tr("先在時間軸選一個路徑片段（用鋼筆工具畫的曲線或線）"), 5000)
            return
        name, ok = QInputDialog.getText(self, tr("存成向量圖形"), tr("名稱"), text=clip.get("name") or tr("我的路徑"))
        if not ok or not name.strip():
            return
        base = library.folder_dir(self.ulib.proj("shapes"), self.ulib.mirror("shapes"), folder)
        try:
            userlib.save_shape(base, name.strip(), clip["asset"])
        except OSError as exc:
            QMessageBox.warning(self, tr("向量圖形"), str(exc))
            return
        self.ul_epoch += 1
        self.request_ul_sync(0)
        self.show_library_category("shapes")
        self.statusBar().showMessage(tr("已存到 Library > 向量圖形：{v}").format(v=name.strip()), 4000)

    @_changes_open
    def place_library_shape(self, path, track_id="", start_us=None):
        """A 向量圖形 of the Library as a new 路徑 clip, in the middle of the canvas."""
        try:
            params = userlib.load_shape(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("向量圖形"), tr("讀不到向量圖形：{exc}").format(exc=exc))
            return
        if not self.ensure_project():
            return
        file = self.store_asset(params)
        if not file:
            return
        start = self.edge_us() if start_us is None else round(start_us)

        def fn(lvl):
            c = library.place_item(lvl, assets.item(params, file), track_id or None, start)
            c["asset"] = params
            return c
        self.apply("加入路徑", fn, select=lambda c: c["id"])
