"""The main window's part for masks: the one being edited on the preview, mask pictures and videos, compounds used as masks.
One of MainWindow's bases (main_window.py); it has no state of its own."""
import os

from PySide6.QtWidgets import QFileDialog

from .. import curves, edit, library, project
from ..i18n import tr
from ..session import walk_path


class MasksWindow:
    def on_mask_kind(self, ids, kind):
        self.apply_each_timed("遮罩" if kind else "移除遮罩", edit.set_mask, ids, kind)

    def matte_target(self):
        """{clip, opacity} while the 遮罩 tab edits a compound mask that has its compound and
        預覽複合片段 is on: the preview draws that compound over the clip, at the opacity
        typed beside it."""
        sel = self.timeline.selected if self.proj else None
        m = (sel or {}).get("mask") or {}
        has = (m.get("compound_id") in self.proj.get("compounds", {}) if m.get("kind") == "compound"
               else bool(m.get(m.get("kind"))) if m.get("kind") in ("image", "video") else False)
        if not (self.preview.mask_mode and self.preview.mask_group == "mask" and has and self.mask_panel.matte_preview):
            return None
        return {"clip": sel["id"], "opacity": self.mask_panel.matte_opacity}

    def _update_matte_region(self):
        """編輯區域: the ghost of the selected clip's (live) compound mask, or its video mask's
        video, on the timeline, while the 遮罩 tab edits it with 編輯區域 on."""
        sel = self.timeline.selected if self.proj else None
        m = (sel or {}).get("mask") or {}
        self.matte_group = "mask"
        ef = self.effects
        if sel is not None and ef.source_region and self.panels.is_active("effects"):     # a colour source's
            try:
                m = edit.holder(sel, "fxsrc:{}:{}".format(*ef.source_region))
                self.matte_group = "fxsrc:{}:{}".format(*ef.source_region)
            except edit.EditError:
                m = {}
        comp = self.proj.get("compounds", {}).get(m.get("compound_id")) if self.proj else None
        if m.get("kind") == "video" and m.get("video"):
            src = {"duration_us": m.get("vid_dur") or 0, "name": os.path.basename(m["video"]), "icon": "▶"}
        else:
            src = comp if m.get("kind") == "compound" and comp is not None and not comp.get("static") else None
        on = (self.mask_panel.matte_region and self.preview.mask_mode and self.preview.mask_group == "mask"
              or self.matte_group != "mask") and src
        self.timeline.set_matte_region({"clip": sel["id"], "t_off": int(m.get("t_off", 0)),
                                        "duration": src.get("duration_us") or 0, "name": src.get("name"),
                                        "icon": src.get("icon")}
                                       if on else None)

    def mask_images(self):
        """[(path, name)] of the media library's pictures (what an image mask can cut with)."""
        return [(it["path"], it.get("name") or os.path.basename(it["path"]))
                for it in library.lib(self.proj)["items"] if it.get("kind") == "image" and it.get("path")]

    def on_matte_offset(self, cid, t_off):
        """編輯區域 dragged on the timeline: a mask's part, or a colour source's."""
        g = self.matte_group
        self.sync.release([(cid, g, "t_off")])
        if g == "mask":
            self.apply("編輯區域", edit.set_mask_offset, cid, t_off)
        else:
            eid, _, name = g[6:].partition(":")
            self.apply("編輯區域", edit.set_effect_source_offset, cid, eid, name, t_off)

    def on_fx_source_media(self, ids, eid, name, value):
        """What a colour source shows (of effect eid and the alike ones of the other clips ids): a
        picture / video of the media library's, a compound, or ("") a file picked now."""
        try:
            kind = edit.holder(edit.find(self.container(), ids[0])[1], f"fxsrc:{eid}:{name}")["kind"]
        except (edit.EditError, IndexError):
            return
        if kind == "compound":
            comp = self.proj.get("compounds", {}).get(value)
            self.fx_each("效果來源", ids, eid, lambda lvl, cid, e: edit.set_effect_source_media(
                lvl, cid, e, name, compound=(value, comp)))
            return
        if kind == "track":
            size = self.level_size()
            self.fx_each("效果來源", ids, eid, lambda lvl, cid, e: edit.set_effect_source_media(
                lvl, cid, e, name, track=(value, size)))
            return
        if not value:
            svg = False
            try:
                svg = bool(self.container() and edit.find(self.container(), ids[0])[1] and
                           next(e for e in edit.find(self.container(), ids[0])[1]["effects"] if e["id"] == eid)["graph"]["nodes"][name].get("svg"))
            except (KeyError, StopIteration, TypeError, edit.EditError):
                pass
            what = tr("SVG 向量圖 (*.svg)") if svg else tr("圖片 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.svg)") if kind == "image" else \
                tr("影片 (*.mp4 *.mov *.mkv *.webm *.avi *.m4v *.gif)")
            value, _ = QFileDialog.getOpenFileName(self, tr("效果來源"), self.root or "", what)
            if not value:
                self.refresh_inspector()
                return
            value = value.replace("\\", "/")
        try:
            info = library.probe(value)
        except Exception:
            info = {}
        if info.get("kind") != kind or not info.get("width"):
            self.statusBar().showMessage(tr("讀不到這個檔案"), 4000)
            self.refresh_inspector()
            return
        media = {"image": (value, info["width"], info["height"])} if kind == "image" else \
            {"video": (value, info["width"], info["height"], info.get("duration_us"))}
        self.fx_each("效果來源", ids, eid, lambda lvl, cid, e: edit.set_effect_source_media(lvl, cid, e, name, **media))

    def mask_videos(self):
        """[(path, name)] of the media library's videos (what a video mask can play)."""
        return [(it["path"], it.get("name") or os.path.basename(it["path"]))
                for it in library.lib(self.proj)["items"] if it.get("kind") == "video" and it.get("path")]

    MASK_MEDIA = ("image", "img_w", "img_h", "video", "vid_w", "vid_h", "vid_dur", "compound_id", "w", "h", "turn", "as_stored")

    def preview_mask_media(self, ids, kind, path):
        """The image / video / compound mask of clips ids shown with the file at path (a compound: its id) - its list stepped through,
        the mouse resting on one: held, not an edit; cancel_live("panel") puts it back, the edit (on_mask_image, ...) lets it go."""
        cache = self.__dict__.setdefault("_mask_probed", {})
        if kind != "compound" and path not in cache:          # (a video is probed once, not each time the mouse comes back to it)
            try:
                cache[path] = library.probe(path) if os.path.exists(path) else {}
            except Exception:
                cache[path] = {}
        info, level, items = cache.get(path, {}), self.container(), []
        if kind == "video" and info.get("kind") != "video":
            return
        for cid in ids:
            try:
                c = edit.find(level, cid)[1]
                if (c.get("mask") or {}).get("kind") != kind:
                    continue
                fields = edit.mask_compound_fields(c, path, self.proj["compounds"].get(path)) if kind == "compound" else \
                    edit.mask_media_fields(c, kind, path, info.get("width"), info.get("height"), info.get("duration_us"))
            except edit.EditError:
                continue
            items += [(cid, "mask", k, v) for k, v in fields.items()]
        if items:
            self.sync.hold_whole(items, "panel")
            self.push_view()
            self.show_held()

    def _release_mask_media(self, ids):
        self.sync.release([(cid, "mask", k) for cid in ids for k in self.MASK_MEDIA])

    def on_mask_video(self, ids, path):
        """A video mask's video: one of the library's, or ("") a file picked now."""
        self._release_mask_media(ids)
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, tr("遮罩影片"), self.root or "",
                                                  tr("影片 (*.mp4 *.mov *.mkv *.webm *.avi *.m4v *.gif)"))
            if not path:
                self.refresh_inspector()
                return
            path = path.replace("\\", "/")
        try:
            info = library.probe(path)
        except Exception:
            info = {}
        if info.get("kind") != "video":
            self.statusBar().showMessage(tr("讀不到這個影片"), 4000)
            self.refresh_inspector()
            return
        self.apply_each("遮罩影片", lambda lvl, cid: edit.set_mask_video(
            lvl, cid, path, info["width"], info["height"], info.get("duration_us")), ids)

    def on_mask_image(self, ids, path):
        """An image mask's picture: one of the library's, or ("") a file picked now."""
        self._release_mask_media(ids)
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, tr("遮罩圖片"), self.root or "",
                                                  tr("圖片 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.svg)"))
            if not path:
                self.refresh_inspector()
                return
            path = path.replace("\\", "/")
        info = library.probe(path) if os.path.exists(path) else {}
        w, h = info.get("width"), info.get("height")
        self.apply_each("遮罩圖片", lambda lvl, cid: edit.set_mask_image(lvl, cid, path, w, h), ids)

    def _matte_preview_changed(self, force=False):
        """Draw the frame again when what matte_target() or ghost_target() shows has changed."""
        if self.proj is not None and (force or self.matte_target() != getattr(self, "_matte_shown", None)
                                      or self.ghost_target() != getattr(self, "_ghost_shown", None)):
            self.rebuild()

    def ghost_target(self):
        """{clip, opacity, effect} while a mask of the selected clip is edited (編輯遮罩: its own, effect None, or an effect's)
        and 顯示被遮住的部分 is on: the preview draws what the mask takes away, faint (add_mask_ghost)."""
        sel = self.timeline.selected if self.proj else None
        group = self.preview.mask_group
        if sel is None or not self.preview.mask_mode or not self.mask_panel.mask_ghost or self.mask_panel.ghost_opacity <= 0:
            return None
        if group == "mask":
            eid, m = None, sel.get("mask")
        elif group.startswith("fxmask:"):
            eid = group[7:]
            m = next((e.get("mask") for e in sel.get("effects") or () if e.get("id") == eid and e.get("enabled", True)), None)
        else:
            return None
        if not m or not curves.on(m.get("enabled", True), self.clip_time(sel["id"])):
            return None
        return {"clip": sel["id"], "opacity": self.mask_panel.ghost_opacity, "effect": eid}

    def set_mask_ghost(self, on, opacity):
        """顯示被遮住的部分 changed in the 遮罩 tab or the 效果 one: both have it so, and the frame is drawn again."""
        for panel in (self.mask_panel, self.effects):
            panel.mask_ghost, panel.ghost_opacity = bool(on), float(opacity)
        w = self.mask_panel.widgets
        if "mask_ghost" in w:
            w["mask_ghost"].blockSignals(True)
            w["mask_ghost"].setChecked(bool(on))
            w["mask_ghost"].blockSignals(False)
        self._matte_preview_changed(force=True)

    def mask_tracks(self):
        """[(id, name)] of the open level's picture tracks (what a 軌道 source can show)."""
        return [(t["id"], t.get("name") or t["id"]) for t in reversed(self.container()["tracks"]) if t["kind"] != "audio"]

    def mask_compounds(self):
        """[(id, name)] of the compounds a clip of the open level can be masked with: not one
        that shows this level (it would cut with itself)."""
        def look():
            steps = walk_path(self.proj, self.path_ids)      # (the open level: the last compound's content)
            here = steps[-1][2] if steps else self.proj["active_timeline"]
            around = project.holders_of(self.proj, here) | project.group_compounds(self.proj)     # (nor a group: no canvas of its own)
            return [(kid, ("◧ " if comp.get("static") else "") + (comp.get("name") or kid))
                    for kid, comp in self.proj.get("compounds", {}).items() if kid not in around]
        return list(self.kept("mask compounds", look))

    def toggle_mask_edit(self):
        """Shift+M: 編輯遮罩 of the selected clip on or off (the 遮罩 panel comes up when it is not showing)."""
        c = self.timeline.selected
        if c is None or c["type"] not in edit.MASKABLE or len(self.timeline.selected_ids) != 1:
            if not self.mask_panel.mask_edit:
                self.statusBar().showMessage(tr("先選一個畫面片段"), 4000)
            self.mask_panel.set_mask_edit(False)
            return
        if not self.panels.docks["mask"].isVisible():
            self.panels.show("mask")
        self.mask_panel.set_mask_edit(not self.mask_panel.mask_edit)
