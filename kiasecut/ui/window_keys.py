"""The main window's part for keyframes: added, moved, eased and baked, of one clip or of several at once. One of
MainWindow's bases (main_window.py); it has no state of its own."""
from .. import curves, edit, keybatch, parenting, project, rack
from ..i18n import N_, tr
from .curve_editor import param_rows as curve_param_rows
from .params import clip_name
from .timeline import US
from .window_common import group_holder, same_group


class KeysWindow:
    def apply_each(self, label, fn, ids, *args, merge=None):
        """fn(level, clip id, *args) for every clip of a selection, as one undo step."""
        def each(level):
            for cid in ids:
                fn(level, cid, *args)

        return self.apply(label, each, merge=merge)

    def apply_each_timed(self, label, fn, ids, *args):
        """fn(level, clip id, *args, playhead time in that clip) for every clip of a selection
        (keyframed choices get their keyframe at the playhead)."""
        times = self.key_times(ids)
        return self.apply_each(label, lambda lvl, cid, *a: fn(lvl, cid, *a, times[cid]), ids, *args)

    def clip_time(self, cid, starts=None):
        """Playhead time relative to the start of clip cid (a group's clip: counted from where
        it is on the timeline). starts: edit.abs_starts of the open level, when at hand."""
        if starts is None and self.proj is not None:
            starts = self.kept("starts", lambda: edit.abs_starts(self.container()))
        s = starts.get(cid) if starts is not None else None
        return edit.time_in(self.playhead_us(), s if s is not None else edit.abs_start(self.container(), cid), self.fps)

    def clip_times(self, ids):
        """{clip id: clip_time} for several clips (one pass over the level)."""
        starts = self.kept("starts", lambda: edit.abs_starts(self.container()))
        return {cid: self.clip_time(cid, starts) for cid in ids}

    def placed(self, c, starts=None):
        """Clip c as the panels see it: a group's clip with its start on the timeline (a
        shallow copy; its parameters are its own)."""
        if c is None:
            return None
        if starts is None:
            starts = self.kept("starts", lambda: edit.abs_starts(self.container()))
        s = starts.get(c["id"])
        return c if s is None or s == c["start_us"] else dict(c, start_us=s)

    def on_param_edited(self, ids, group, key, value):
        """A value typed in the inspector: set on every selected clip (each at its own
        playhead time, so keyframed ones get or edit the keyframe there)."""
        if self.take_commit(self.live_items(ids, group, key, value), "panel"):
            return
        label = (tr("調整效果") if group.startswith("fx") else tr("調整素材") if group == "asset" else
                 tr("調整元件參數") if group == "params" else
                 tr("調整{name}").format(name=tr(self.PARAM_LABELS.get((group, key), N_("遮罩")), "undo")))
        times = self.key_times(ids)
        values = {i[0]: i[3] for i in self.live_items(ids, group, key, value) if i[2] == key} \
            if key in project.PIVOT_KEYS else {}
        self.apply_each(label, lambda lvl, cid: edit.set_param(
            lvl, cid, group, key, edit.pivot_value(lvl, cid, group, key, values.get(cid, value), times[cid]), times[cid]),
            ids, merge=("param", tuple(ids), group, key, round(times[ids[0]])))

    def on_key_toggled(self, ids, group, key):
        """◆ (批量): when every clip it reaches has a keyframe there, remove them; else add the
        missing ones. One of a multi-selection reaches every selected clip with that
        parameter (key_targets), each at its key_times time."""
        targets = self.key_targets(ids, group, key)
        times = self.key_times([cid for cid, _g in targets])
        level = self.container()
        targets = [(cid, g) for cid, g in targets
                   if 0 <= times[cid] <= edit.find(level, cid)[1]["duration_us"]]
        if not targets:
            self.statusBar().showMessage(tr("播放頭不在選取的片段上"), 3000)
            return

        def has(cid, g):
            c = edit.find(self.container(), cid)[1]
            return edit.key_at(group_holder(c, g).get(key), times[cid]) is not None

        todo = targets if all(has(*x) for x in targets) else [x for x in targets if not has(*x)]

        def toggle_all(lvl):
            for cid, g in todo:
                edit.toggle_key(lvl, cid, g, key, times[cid])

        self.apply(tr("關鍵幀") + (tr("（{n} 個片段）").format(n=len(todo)) if len(todo) > 1 else ""), toggle_all)
        self.fill_key_panels("curves", force=True)
        self.curves.select_param(group, key)

    def add_key_at_playhead(self, cid, params):
        """The curve editor's "add here": a keyframe holding the current value, for every
        shown parameter that has none there - in every selected clip with that parameter
        when cid is one of a multi-selection (批量, as ◆)."""
        level = self.container()
        todo = []
        for g, k in params:
            targets = self.key_targets([cid], g, k)
            times = self.key_times([c_id for c_id, _g in targets])
            for c_id, cg in targets:
                c = edit.find(level, c_id)[1]
                t = times[c_id]
                if 0 <= t <= c["duration_us"] and edit.key_at(group_holder(c, cg).get(k), t) is None:
                    todo.append((c_id, cg, k, t))
        if not todo:
            self.statusBar().showMessage(tr("播放頭上已經有關鍵幀"), 2000)
            return

        def add_all(level):
            for c_id, g, k, t in todo:
                edit.toggle_key(level, c_id, g, k, t)

        n = len({x[0] for x in todo})
        self.apply(tr("關鍵幀") + (tr("（{n} 個片段）").format(n=n) if n > 1 else ""), add_all)

    def key_targets(self, ids, group, key):
        """[(clip id, its group)] that a ◆ of group / key on clips ids reaches: those, and when
        the first is one of a multi-selection every other selected clip too (批量) - each
        that has the parameter (a filter's: the same filter at the same place, same_group)."""
        level = self.container()
        try:
            first = edit.find(level, ids[0])[1]
        except edit.EditError:
            return []
        sel = self.timeline.selected_ids
        every = list(ids) + ([i for i in sorted(sel) if i not in ids] if ids[0] in sel else [])
        out = []
        for cid in every:
            try:
                c = edit.find(level, cid)[1]
            except edit.EditError:
                continue
            g = same_group(first, c, group)
            if g is not None and edit.has_param(c, g, key):
                out.append((cid, g))
        return out

    def key_times(self, ids):
        """{clip id: the clip time a keyframe edit of it uses}: where the playhead is, for a clip
        it is over; for one it is not over (批量: copies spread along the timeline), as far
        from its start as the playhead is from the start of the main selected clip (or, when
        the playhead is not over that one, the first selected clip it is over), when that
        falls inside it."""
        if not ids:
            return {}
        level = self.container()
        starts = self.kept("starts", lambda: edit.abs_starts(level))
        durs = self.kept("durations", lambda: {c["id"]: c["duration_us"] for t in project.all_tracks(level["tracks"]) for c in t["clips"]})
        ref = None
        for c in self.timeline.selected_clips_primary_first():
            own = self.clip_time(c["id"], starts)
            if 0 <= own <= c["duration_us"]:
                ref = own
                break
        out = {}
        for cid in ids:
            own = self.clip_time(cid, starts)
            dur = durs.get(cid)
            if dur is None:
                out[cid] = own
                continue
            out[cid] = ref if not 0 <= own <= dur and ref is not None and 0 <= ref <= dur else own
        return out

    def seek_clip_time(self, t):
        c = self.placed(self.timeline.selected)
        if c is not None:
            self.seek(round((c["start_us"] + t) / US * self.fps))

    def on_curve_keys(self, cid, changes, final, src=None):
        """Curve editor edits ([(group, key, keys, value if no keys are left)]): shown live
        while dragging, one undo step when released. With 一起修改 (批量) the alike keyframes
        of the other selected clips change with them."""
        every = [(cid, *ch) for ch in changes] + self.curve_batch(cid, changes, src)
        if final:
            self.sync.release([(c_id, g, k) for c_id, g, k, _keys, _keep in every])
            def set_all(level):
                for c_id, g, k, keys, keep in every:
                    if keys:
                        edit.set_keys(level, c_id, g, k, keys)
                    else:
                        edit.clear_keys(level, c_id, g, k, keep)

            n = len({e[0] for e in every}) - 1
            label = tr("刪除關鍵幀") if all(not ch[2] for ch in changes) else tr("編輯曲線")
            self.apply(label + (tr("（另 {n} 個片段）").format(n=n) if n else ""), set_all)
            return
        self.sync.hold_whole([(c_id, g, k, {"keys": keys} if keys else keep) for c_id, g, k, keys, keep in every], "curves")
        self.push_view()
        self.show_held()

    def on_bake_expr(self, cid, g, k):
        """The key sheet's 烘焙成關鍵幀: a parameter's expression, 映射 or LFO written down as keyframes."""
        view = self.view()
        start = edit.abs_start(self.container(), cid)
        names_at = (lambda t: rack.values(view, start + t)) if rack.params(view) else None
        self.apply(tr("烘焙成關鍵幀"), lambda level: edit.bake_prop_expr(level, cid, f"{g}.{k}", self.proj["fps"], names_at))

    def on_extrap(self, cid, g, k, mode, src):
        """The key sheet's 保持 / 循環 / 乒乓 / 線性延伸 of a parameter - also of the alike parameters of the other selected
        clips with 一起修改 (批量)."""
        c, others = self._batch_clips(cid)
        todo = [(cid, g)]
        if c is not None and src.batch_on():
            todo += [(o["id"], og) for o, og, _p in self._alike(c, others, g, k)[1]]

        def set_all(level):
            for c_id, cg in todo:
                edit.set_extrap(level, c_id, cg, k, mode)

        self.apply(tr("關鍵幀外推"), set_all)

    def _batch_clips(self, cid):
        """(clip cid, [the other selected clips]) of the open level, for 批量."""
        clips = {k["id"]: k for t in project.all_tracks(self.container()["tracks"]) for k in t["clips"]}
        if cid not in clips:
            return None, []
        return clips[cid], [clips[oid] for oid in sorted(self.timeline.selected_ids - {cid}) if oid in clips]

    def _alike(self, c, others, g, k):
        """[(other clip, its group, its curve)] of others with keyframes on the parameter g / k
        of clip c, and c's curve (None when c's is not animated)."""
        mine = group_holder(c, g).get(k)
        if not curves.is_animated(mine):
            return None, []
        out = []
        for o in others:
            og = same_group(c, o, g)
            p = group_holder(o, og).get(k) if og else None
            if curves.is_animated(p):
                out.append((o, og, p))
        return mine, out

    def curve_batch(self, cid, changes, src=None):
        """批量: the curve editor's edit of clip cid done to the alike keyframes of the other
        selected clips (keybatch.carry; a typed value is set on them):
        [(clip id, group, key, keys, value if none are left)]."""
        src = src or self.curves
        if not src.batch_on():
            return []
        c, others = self._batch_clips(cid)
        out = []
        for g, k, keys, _keep in (changes if c else ()):
            mine, theirs = self._alike(c, others, g, k)
            for o, og, p in theirs:
                r = keybatch.carry(mine["keys"], keys, p["keys"], self.proj["fps"], o["duration_us"], edit.KEY_TOL_US,
                                   src.typing)
                if r is not None:
                    out.append((o["id"], og, k, r[0], r[1] if r[1] is not None else curves.value(p, 0)))
        return out

    def curve_links(self, sel):
        """批量, for the curve editor: (other clips selected, those with keyframes alike sel's,
        {(group, key): {sel's key index: how many clips have an alike one}})."""
        if sel is None or len(self.timeline.selected_ids) < 2:
            return 0, 0, {}
        c, others = self._batch_clips(sel["id"])
        if c is None:
            return 0, 0, {}
        links, linked = {}, set()
        for g, k, *_ in curve_param_rows(c, choices=True):
            mine, theirs = self._alike(c, others, g, k)
            for o, _og, p in theirs:
                for i in keybatch.match(mine["keys"], p["keys"], self.proj["fps"]):
                    links.setdefault((g, k), {}).setdefault(i, 0)
                    links[(g, k)][i] += 1
                    linked.add(o["id"])
        return len(others), len(linked), links

    def parent_choices(self, ids, primary):
        """[(id, name)] of what every selected clip can be bound to (父子綁定)."""
        ids = set(ids) | ({primary} if primary else set())
        if not ids:
            return []
        tracks = self.container()["tracks"]
        common = None
        for cid in ids:
            got = {k: c for k, c in parenting.candidates(tracks, cid) if k not in ids}
            common = got if common is None else {k: c for k, c in common.items() if k in got}
        return [(k, clip_name(c)) for k, c in (common or {}).items()]

    def bind_clips(self, ids, parent_id):
        times = self.clip_times(ids)
        names = rack.values(self.view(), self.playhead_us())
        self.apply_each("綁定父物件" if parent_id else "解除父物件",
                        lambda lvl, cid: edit.set_parent(lvl, cid, parent_id, times[cid], names), ids)

    def on_easing(self, ids, easing, groups):
        """Apply a curve preset to every parameter (of these groups) with a keyframe at the playhead."""
        times = self.key_times(ids)

        def ease_all(level):
            done = 0
            for cid in ids:
                done += ease_clip(level, cid, times[cid])
            if not done:
                raise edit.EditError(tr("需要播放頭上有關鍵幀，而且後面還有下一個"))

        def ease_clip(level, cid, t):
            c = edit.find(level, cid)[1]
            done = 0
            for g in groups:
                holder = c if g == "clip" else (c.get(g) or {})
                for k, p in list(holder.items()):
                    if g == "clip" and k != "volume":
                        continue
                    if curves.is_animated(p) and curves.discrete(p["keys"][0][1]):
                        continue                         # choices hold: no curve to shape
                    i = edit.key_at(p, t)
                    if i is not None and i + 1 < len(p["keys"]):
                        edit.set_easing(level, cid, g, k, t, easing)
                        done += 1
            return done

        self.apply("曲線", ease_all)

    def jump_key(self, direction):
        c = self.timeline.selected
        if c is None:
            self.statusBar().showMessage(tr("先在時間軸上選取片段"), 2000)
            return
        t = self.clip_time(c["id"])
        times = edit.key_times(c)
        cands = [k for k in times if (k > t + edit.KEY_TOL_US if direction > 0 else k < t - edit.KEY_TOL_US)]
        if not cands:
            self.statusBar().showMessage(tr("沒有更多關鍵幀"), 2000)
            return
        k = min(cands) if direction > 0 else max(cands)
        self.seek(round((self.placed(c)["start_us"] + k) / US * self.fps))

    def fill_key_panels(self, only=None, force=False):
        """The curve editor and the 關鍵幀 panel shown what refresh_inspector last chose - each only while it can be seen (or
        the window is not on screen, as a test's is): a clip with a node effect of a thousand nodes has thousands of rows, and
        a hidden panel filled after every edit took most of that edit's time. A panel coming into view is filled then."""
        held = getattr(self, "_key_panels", None)
        if held is None:
            return
        args, sel = held
        for key, w in (("curves", self.curves), ("keysheet", self.keysheet)):
            if key not in self._key_panels_stale or only not in (None, key):
                continue
            if self.isVisible() and not self.panels[key].isVisible() and not force:
                continue
            self._key_panels_stale.discard(key)
            w.set_clip(*args)
            w.set_links(*self.curve_links(sel))
