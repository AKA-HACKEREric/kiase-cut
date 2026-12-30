"""The main window's part for the layers panel: what it lists, its thumbnails, and what is dragged in it, into groups and
onto the preview. One of MainWindow's bases (main_window.py); it has no state of its own."""
import json
import os
import time

from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QApplication

from .. import assets, components, curves, edit, fonts, gpu, library, project, render, textpresets, userlib
from ..i18n import tr
from . import habits, pentool
from .compounds import PREFIX as COMPOUND_PREFIX
from .library import dropped_paths
from .timeline import MEDIA_MIME, US
from .vfx_panel import dropped_fx
from .vfxnodes import dropped_vfx
from .window_common import static_label, unplaced


class LayersWindow:
    def media_at(self, gp, kinds):
        """點選來源: what is under global point gp that a picker of kinds ("image", "video",
        "compound") can use - a picture's / video's path (or a compound's id) of a clip on the
        timeline, of 專案素材 or the Library, or of the compound list; None when nothing there."""
        w = QApplication.widgetAt(gp)
        while w is not None:
            if w is self.timeline:
                _row, c, _zone = w._hit(QPointF(w.mapFromGlobal(gp)))
                if c is None:
                    return None
                if c["type"] == "compound" and "compound" in kinds and c.get("compound_id"):
                    return c["compound_id"]
                if c["type"] in kinds and c.get("media") and not c.get("asset"):
                    return c["media"]["path"]
                return None
            if isinstance(w, QAbstractItemView):
                idx = w.indexAt(w.viewport().mapFromGlobal(gp))
                md = w.model().mimeData([idx]) if idx.isValid() else None
                return self._media_of(md, kinds) if md is not None else None
            w = w.parentWidget()
        return None

    def _media_of(self, md, kinds):
        """The first path / compound id of kinds that drag data md carries (as media_at)."""
        if not md.hasFormat(MEDIA_MIME):
            return None
        for iid in bytes(md.data(MEDIA_MIME)).decode("utf-8").split(","):
            if iid.startswith(COMPOUND_PREFIX):
                if "compound" in kinds:
                    return iid[len(COMPOUND_PREFIX):]
                continue
            if iid.startswith("mu"):
                it = self.ulib.find(iid)[1] if self.ulib else None
            else:
                it = next((i for i in library.lib(self.proj)["items"] if i["id"] == iid), None) if self.proj else None
            ext = os.path.splitext((it or {}).get("path") or "")[1].lower()
            kind = "image" if ext in library.IMAGE_EXT else "video" if ext in userlib.VIDEO_EXT else None
            if kind in kinds:
                return it["path"]
        return None

    def dropped_picture(self, md):
        """The picture a drag carries: a picture of the media library or of the user's Library,
        or a picture file from the file manager (the first one); None when it carries none."""
        is_pic = lambda path: bool(path) and os.path.splitext(path)[1].lower() in library.IMAGE_EXT
        if md.hasFormat(MEDIA_MIME):
            for iid in bytes(md.data(MEDIA_MIME)).decode("utf-8").split(","):
                if iid.startswith(assets.TEST_PREFIX):
                    it = self.test_picture(iid)
                elif iid.startswith("mu"):
                    it = self.ulib.find(iid)[1] if self.ulib else None
                else:
                    it = next((i for i in library.lib(self.proj)["items"] if i["id"] == iid), None) if self.proj else None
                if it and is_pic(it.get("path")):
                    return it["path"]
            return None
        return next((path for path in dropped_paths(md) if is_pic(path) and os.path.isfile(path)), None)

    def _update_layers(self):
        """The layer panel: in the timeline's place while a static compound is open; on the 製圖 page a panel, whatever is open."""
        static = self.editing_static()
        kid = self.open_kid()
        comp = self.proj["compounds"].get(kid) if kid and self.proj else None
        live = components.is_component(comp) and not static  # (only a component has parameters; a static one's are beside its layers)
        self.tl_params.setVisible(live)
        if live:
            self.tl_params.set_component(comp)
        page = self.retouch_open
        listed = self.page_rules.layers_listed()
        self.lower_stack.setCurrentIndex(2 if self.blank_tab else 1 if static and not page else 0)
        (self.layers_dock if page else self.layers_slot).layout().addWidget(self.layers)     # (one list: where the page has it)
        panels = getattr(self, "panels", None)
        if panels is not None:
            panels.set_usable("layers", listed and page)
            if page and listed != getattr(self, "_layers_shown", False):       # (layers to list, or none any more: they, or the timeline, to the front)
                self._layers_shown = listed
                front = "layers" if listed else "timeline"
                if not panels.docks[front].user_closed:
                    panels.show(front)
        self.static_btn.setVisible(bool(comp) and not static and edit.steady(comp))
        if comp:
            self.static_btn.setText(static_label(comp))
        for k in ("split",):
            self.buttons[k].setVisible(not static)
        for w in self.time_tools:                        # (a picture has no time: no 播放, 精度 or 時基 for it)
            w.setVisible(not static)
        for b in self.transport:                        # nothing to play in one picture (the preview's quality stays: it is drawn too)
            b.setVisible(not static)
        if static and self.player.worker.playing:
            self.player.worker.set_playing(False)
        self.preview.accept_media = static              # (the layers of a static compound: groups take drops)
        if listed:
            self.layers.set_read_only(not static)
            self.layers.set_layers(self.container(), self.timeline.selected_ids, self.timeline.selected_id,
                                   None if static else self.page_rules.layers_stamp(), 0 if static else round(self.playhead_us()))
            if self._layer_thumbs_due and not self.layer_thumb_timer.isActive():         # (video pictures that came while another level was open)
                self.layer_thumb_timer.start()

    def restack_layers(self, orders):
        """{group id or "": its layers' ids, top first}: restacked in one edit (those that changed)."""
        def fn(level):
            for parent, ids in orders.items():
                holder = edit.find(level, parent)[1] if parent else level
                if [c["id"] for c in edit.layers(holder)] != ids:
                    edit.set_layer_order(level, ids, parent or None)
        self.apply("圖層順序", fn)

    def layer_thumb(self, c, level):
        """A layer's small picture: the clip alone at the picture's moment (its own start when it
        is not there), on a checkerboard; kept until the clip (or what it shows) changes. A video's picture
        is read in the background (layervideos.py): until it is there the layer has the picture it had, or one without it."""
        cache = self.__dict__.setdefault("_layer_thumbs", {})
        comps = self.proj.get("compounds", {})
        key = json.dumps([unplaced(c), level["width"], level["height"], fonts.map_key()],   # (a compound clip holds
                         sort_keys=True, default=str)                                       # what it shows)
        pix = cache.get(key)
        last = self.__dict__.setdefault("_layer_thumb_last", {})     # layer id -> the picture it last had
        if pix is not None:
            last[c["id"]] = pix
            return pix
        timer = getattr(self, "layer_thumb_timer", None)
        if timer is not None and c["id"] in last and not getattr(self, "_layer_thumbs_now", False):
            # (the layer changed: its picture is drawn - the clip rendered with its effects, the interface waiting - a moment
            #  after the last edit, not inside every one: the old picture stays till then)
            self.__dict__.setdefault("_layer_thumbs_due", set()).add(c["id"])
            timer.start()
            return last[c["id"]]
        from .layers import THUMB_H
        dpr = self.devicePixelRatioF()
        bw, bh = round(THUMB_H * 16 / 9), THUMB_H
        k = min(bw / level["width"], bh / level["height"])
        w, h = max(2, round(level["width"] * k * dpr)), max(2, round(level["height"] * k * dpr))
        at = 0 if c["start_us"] <= 0 < c["start_us"] + c["duration_us"] else c["start_us"]
        view = {"width": level["width"], "height": level["height"], "fps": self.proj["fps"],
                "duration_us": at + 1, "tracks": [{"id": "_", "kind": "video", "clips": [c]}],
                "compounds": comps}
        coming = []                                      # video pictures that are still to be read
        self.layer_videos.begin(c["id"])

        def video(*what):
            img, whole = self.layer_videos.look(c["id"], *what)
            if not whole:
                coming.append(what)
            return img

        def job():
            if getattr(self, "_thumb_renderer", None) is None:     # (one for all: its pictures are decoded once)
                self._thumb_renderer = render.Renderer(self._thumb_video)
            renderer = self._thumb_renderer
            renderer.video_frame = video
            try:
                return renderer.render(view, at / US * self.proj["fps"], w, h, alpha=True)
            finally:
                renderer.video_frame = self._thumb_video
                renderer.errors.clear()
                if coming:
                    renderer.stills.clear()                        # (static compounds drawn without them)
        if getattr(self, "_thumb_pool", None) is None:           # (a thread of its own: the filters' OpenGL context made on the UI
            from concurrent.futures.thread import ThreadPoolExecutor   # (the submodule: Python 3.15's package lazily imports it, and the name came out a 'lazy_import' object) thread, beside the preview's, crashed the card's driver when a project opened)
            self._thumb_pool = ThreadPoolExecutor(1, "layer thumbnails")
        try:
            with gpu.ui_lock:
                img = self._thumb_pool.submit(job).result()
        except Exception:
            return None
        out = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
        p = QPainter(out)
        cell = max(2, round(4 * dpr))
        for y in range(0, h, cell):
            for x in range(0, w, cell):
                p.fillRect(x, y, cell, cell, QColor("#3a3a40" if (x // cell + y // cell) % 2 else "#2a2a2f"))
        p.drawImage(0, 0, img)
        p.end()
        pix = QPixmap.fromImage(out)
        pix.setDevicePixelRatio(dpr)
        if coming:
            return last.get(c["id"]) or pix
        self.layer_videos.drawn(c["id"])
        if len(cache) > 300:
            cache.clear()
        cache[key] = pix
        if len(last) > 2000:
            last.clear()
        last[c["id"]] = pix
        return pix

    def draw_due_layer_thumbs(self):
        """The small pictures of the layers that changed since they were drawn (layer_thumb put them off), a moment later while the preview
        is drawing: its first frame of many videos takes seconds, and the interface stood still for it."""
        if self.proj and not self.page_rules.layers_listed():    # (drawn when it is open again)
            return
        if not self._layer_thumbs_due or not self.proj:
            self._layer_thumbs_due.clear()
            return
        if not self.layer_videos.take_turn():
            self.layer_thumb_timer.start()
            return
        self._layer_thumbs_now = True
        try:
            while self._layer_thumbs_due:                        # (those still to be drawn stay in it: their videos' pictures are kept)
                self.layers.remake_row(self._layer_thumbs_due.pop())
        finally:
            self._layer_thumbs_now = False
            gpu.ui_lock.release()

    def layer_action(self, action):
        """The layer panel's buttons."""
        level = self.container()
        ids = [c["id"] for t in project.all_tracks(level["tracks"]) for c in t["clips"]   # (inside groups too)
               if c["id"] in self.timeline.selected_ids]
        if action.startswith("into:"):
            self.move_into_group(ids, action[5:])
        elif action == "flatten":
            self.flatten_booleans([c for c in project.walk_clips(level["tracks"]) if c["id"] in ids and project.is_group(c)
                                   and (c.get("matte") or {}).get("boolean")])
        elif action == "expand_svg":
            self.expand_svg()
        elif action.startswith("bool:"):
            op = action[5:]
            self.path_boolean(op, next(n for n, o in pentool.OPS if o == op))
        elif action == "text":
            self.do_text()
        elif action == "delete":
            self.do_delete()
        elif action == "group":
            self.make_group(ids)
        elif action == "auto_layout":
            self.layout_control.add(ids)
        elif action == "group_matte":
            self.toggle_group_matte(ids)
        elif action == "group_invert":
            self.toggle_group_matte(ids, "invert")
        elif action == "unique":
            self.make_groups_unique(ids)
        elif action == "copy" and ids:                       # copies right above, at the same moment
            self._select_new(self.apply_root("複製圖層", lambda root: edit.duplicate_moved(
                root, self.container(root), ids, moves={}, own=self.editing_static())))
        elif action in ("up", "down") and ids:
            orders = {}                                       # each layer moves inside its own group
            step = -1 if action == "up" else 1
            for cid in ids:
                parent = edit.layer_parent(level, cid) or ""
                if parent not in orders:
                    holder = edit.find(level, parent)[1] if parent else level
                    orders[parent] = [c["id"] for c in edit.layers(holder)]
            for order in orders.values():
                for cid in [k for k in (order if step < 0 else reversed(order)) if k in ids]:
                    i = order.index(cid)
                    j = i + step
                    if 0 <= j < len(order) and order[j] not in ids:
                        order[i], order[j] = order[j], order[i]
            self.restack_layers(orders)

    def layer_drop(self, idents, paths, above, at=None, group=None):
        """Media dropped on the layer list (or the preview): new layers, `above` layers from the
        top (of the group's layers when group: they go into it), centred at transform position
        at (x, y) when given. They are placed as on the timeline (at the picture's moment, 0) and
        moved there when they come (_place_dropped_layers; files are imported first)."""
        if not self.proj:
            return
        self.layer_drop_at = (above, {c["id"] for c in edit.layers(self.container())}, time.monotonic(), at, group)
        if paths:
            self.drop_files(paths, self.library.current_folder(), ("", 0, False))
            return
        self._place_idents(idents, "", 0)
        self.layer_drop_at = None                        # (placed by now; only imports come later)

    def preview_drop(self, idents, paths, x, y, group):
        """Media dropped on the picture: layers of a static compound, else clips at the playhead
        (as dropped on the timeline there), centred at transform position x, y."""
        if not self.proj:
            return
        if self.editing_static():
            self.layer_drop(idents, paths, 0, (x, y), group or None)
            return
        if self.page_rules.refuse():                     # (before its files are imported)
            return
        before = {c["id"] for c in project.walk_clips(self.container()["tracks"])}
        self.centre_drop = (before, (x, y), time.monotonic())
        start = self.edge_us()
        if paths:
            self.drop_files(paths, self.library.current_folder(), ("", start, False))
            return
        self._place_idents(idents, "", start)
        self.centre_drop = None                          # (placed by now; only imports come later)

    def _centre_dropped(self):
        """After an edit: clips that came from a drop on the picture are centred where it was."""
        pend = self.centre_drop
        if not pend or self.editing_static():
            return
        before, (x, y), when = pend
        if time.monotonic() - when > 120:                # (an import that never came)
            self.centre_drop = None
            return
        new = [c for c in project.walk_clips(self.container()["tracks"]) if c["id"] not in before]
        if not new:
            return
        self.centre_drop = None
        for c in new:
            tf = c.get("transform")
            if tf is not None and not curves.is_animated(tf.get("x")) and not curves.is_animated(tf.get("y")):
                tf["x"], tf["y"] = x, y

    def watch_added(self):
        """Clips are about to be added (from a list, by a drop): with 加入片段後播放頭 移到新片段的結尾 (設定 ▸ 使用習慣), the playhead
        goes to the end of the new ones once they are there (after_added) - for files, after they are imported."""
        if habits.state["after_add"] == "end" and self.proj:
            self.added_watch = ({c["id"] for c in project.walk_clips(self.container()["tracks"])}, time.monotonic())

    def after_added(self):
        """After an edit: the end of the clips watch_added waits for, the playhead put there."""
        pend = self.added_watch
        if not pend:
            return
        before, when = pend
        if time.monotonic() - when > 120:                # (an import that never came)
            self.added_watch = None
            return
        level = self.container()
        new = [c for c in project.walk_clips(level["tracks"]) if c["id"] not in before]
        if not new:
            return
        self.added_watch = None
        starts = edit.abs_starts(level)
        end = max(starts.get(c["id"], c["start_us"]) + c["duration_us"] for c in new)
        self.seek_when_loaded = round(end / US * self.fps)      # (the player has the old length until the edit reaches it: on_loaded)
        self.seek(self.seek_when_loaded)

    def _place_idents(self, idents, tid, start, across=False):
        """Media / assets / compounds by their drag idents, onto the level at start."""
        media = [i for i in idents if i.startswith("m")]
        if len(media) > 1:
            self.place_media_many(media, tid, start, across)
        else:
            for ident in idents:
                if ident.startswith("cmp:"):
                    self.place_compound(ident[4:], tid, start)
                elif ident.startswith((assets.PREFIX, assets.TEST_PREFIX, "viz:", "scene3d:", textpresets.PREFIX)):
                    self.place_asset(ident, tid, start)
                elif ident.startswith("m"):
                    self.place_media(ident, tid, start)

    def layers_into_group(self, ids, gid, order):
        """Layers dragged into a group in the layer list: moved in, then stacked as dropped."""
        if not self.proj:
            return
        told = {}

        def fn(root):
            level = self.container(root)
            out = edit.move_into_group(root, level, ids, gid, told=told)
            g = edit.find(level, gid)[1]
            have = [c["id"] for c in edit.layers(g)]
            want = [i for i in order if i in have]
            if sorted(want) == sorted(have) and want != have:
                edit.set_layer_order(level, want, gid)
            return out
        if self.apply_root("移入群組", fn) is not None:
            if told:
                self.group_sound.say(told, moved_in=True)
            self.layers.opened.add(gid)
            self.timeline.open_groups.add(gid)
        self._update_layers()                            # (refused: the list as it was)

    def layers_out_of_group(self, ids, order):
        """Layers dragged out of their groups in the layer list: moved to the level, then stacked as dropped."""
        if not self.proj:
            return

        def fn(root):
            level = self.container(root)
            out = edit.move_out_of_group(root, level, ids)
            have = [c["id"] for c in edit.layers(level)]
            want = [i for i in order if i in have]
            if sorted(want) == sorted(have) and want != have:
                edit.set_layer_order(level, want)
            return out
        self.apply_root("移出群組", fn)
        self._update_layers()                            # (refused: the list as it was)

    def layers_dropped(self, ids, parent, order):
        """Layers dragged in the layer list and dropped where its line showed: into group parent ("": the level), out of
        their own groups as they must to get there, then stacked as order (parent's layers, top first) - one undo step."""
        if not self.proj:
            return
        gid, told = parent or None, {}

        def fn(root):
            level = self.container(root)
            out = [cid for cid in ids if gid is None and edit.layer_parent(level, cid) is not None]
            if out:
                edit.move_out_of_group(root, level, out)
            need = [cid for cid in ids if gid is not None and edit.layer_parent(level, cid) != gid]
            if need:
                edit.move_into_group(root, level, need, gid, told=told)
            holder = edit.find(level, gid)[1] if gid else level
            have = [c["id"] for c in edit.layers(holder)]
            want = [i for i in order if i in have]
            want += [i for i in have if i not in want]
            if want != have:
                edit.set_layer_order(level, want, gid)
            return True
        now = self.container(self.proj)
        was = {cid: edit.layer_parent(now, cid) for cid in ids}
        label = ("移入群組" if gid and any(p != gid for p in was.values()) else
                 "移出群組" if any(p != gid for p in was.values()) else "圖層順序")
        if self.apply_root(label, fn) is not None and gid:
            if told:
                self.group_sound.say(told, moved_in=True)
            self.layers.opened.add(gid)
            self.timeline.open_groups.add(gid)
        self._update_layers()                            # (refused: the list as it was)

    def move_into_group(self, ids, gid, track_id=None, start_us=None, inside=()):
        """移入群組: clips of the open level into one of its groups, one undo step. inside: see edit.move_into_group."""
        ids = [i for i in ids if i != gid]
        if not self.proj or not ids:
            return
        told = {}
        if self.apply_root("移入群組", lambda root: edit.move_into_group(
                root, self.container(root), ids, gid, track_id or None, start_us, told=told, inside=inside)) is not None:
            if told:
                self.group_sound.say(told, moved_in=True)
            self.timeline.open_groups.add(gid)
            self.layers.opened.add(gid)
            self.timeline._layout()
            self.timeline.update()

    def group_drop(self, idents, paths, gid, track_id, start, across=False):
        """Media dropped on an open group's lane: placed, then moved into the group there."""
        if not self.proj:
            return
        before = {c["id"] for c in project.walk_clips(self.container()["tracks"])}
        self.group_drop_at = (gid, track_id, start, before, time.monotonic())
        if paths:
            self.drop_files(paths, self.library.current_folder(), ("", start, across))
            return
        self._place_idents(idents, "", start, across)
        self.group_drop_at = None

    def _place_into_group(self):
        """After an edit: clips that came from a drop on a group's lane go into it."""
        pend = self.group_drop_at
        if not pend:
            return
        gid, tid, start, before, when = pend
        if time.monotonic() - when > 120:
            self.group_drop_at = None
            return
        level = self.container()
        new = [c["id"] for c in project.walk_clips(level["tracks"]) if c["id"] not in before]
        if not new:
            return
        self.group_drop_at = None
        try:                                             # (part of the same undo step)
            edit.move_into_group(self.proj, level, new, gid, tid, start)
        except edit.EditError as exc:
            self.statusBar().showMessage(tr("沒有放進群組：{exc}").format(exc=exc), 5000)
            return
        self.timeline.open_groups.add(gid)

    def _place_dropped_layers(self):
        """After an edit: layers that came from a drop on the layer list go where it was."""
        pend = self.layer_drop_at
        if not pend or not self.editing_static():
            return
        above, before, when, at, group = pend
        if time.monotonic() - when > 120:                # (an import that never came)
            self.layer_drop_at = None
            return
        level = self.container()
        order = [c["id"] for c in edit.layers(level)]
        new = [cid for cid in order if cid not in before]
        if not new:
            return
        self.layer_drop_at = None
        old = [cid for cid in order if cid in before]
        i = min(above, len(old)) if not group else 0
        if order != old[:i] + new + old[i:]:             # (part of the same undo step)
            edit.set_layer_order(level, old[:i] + new + old[i:])
        for cid in new if at else ():                    # dropped on the preview: centred there
            tf = edit.find(level, cid)[1].get("transform")
            if tf is not None and not curves.is_animated(tf.get("x")) and not curves.is_animated(tf.get("y")):
                tf["x"], tf["y"] = at
        if group:                                        # into the group, `above` of its layers from its top
            try:
                edit.move_into_group(self.proj, level, new, group)
            except edit.EditError as exc:
                self.statusBar().showMessage(tr("沒有放進群組：{exc}").format(exc=exc), 5000)
                return
            g = edit.find(level, group)[1]
            inner = [c["id"] for c in edit.layers(g) if c["id"] not in new]
            j = min(above, len(inner))
            edit.set_layer_order(level, inner[:j] + new + inner[j:], group)
            self.layers.opened.add(group)

    def layer_fx_drop(self, payload, cid, above):
        """An effect dropped on the layer list: onto the layer it landed on, or a filter layer
        between layers."""
        if cid:
            self.on_filter_dropped(payload, cid, "", 0)
            return
        top = edit.layers(self.container())[:1]
        if above == 0 and top and top[0]["type"] == "filter":      # on top of a filter layer already: stacked in it
            self.on_filter_dropped(payload, top[0]["id"], "", 0)
            return
        vid = dropped_vfx(payload)
        ref, effect, _src = ("", None, None) if vid else dropped_fx(payload)
        self.layer_drop_at = (above, {c["id"] for c in edit.layers(self.container())}, time.monotonic(), None, None)
        if vid:
            self.add_vfx_filter_clip(vid, "", 0)
        else:
            self.add_filter_clip(ref, "", 0, effect)
        self.layer_drop_at = None
