"""The main window's part for sound: the 聲音 page, sound effects dropped on clips, the beats. One of MainWindow's bases
(main_window.py); it has no state of its own."""
import json

from .. import curves, edit, soundedit, userlib
from ..i18n import tr
from ..soundauto import MASTER_LANE
from . import beat_dialog
from .audio_page import AudioPage


class SoundWindow:
    def on_sound_measured(self):
        """The global parameters that follow a sound read new numbers (or cannot be measured): draw with them."""
        if not self.proj:
            return
        self.rack_panel.problems = dict(self.sound_meter.problems)
        self.nodes.sound_problems = dict(self.sound_meter.problems)
        self.rebuild(changed=False)
        self.refresh_inspector()
        self.show_rack()
        if self.audio_page_open():
            self.audio_page.refresh()

    def do_snap_beats(self):
        """Alt+Q: the selected clips' starts and ends trimmed to the nearest beats."""
        ids = [c["id"] for c in self.timeline.selected_clips()]
        if not self.proj or not ids:
            self.statusBar().showMessage(tr("先在時間軸上選取片段"), 3000)
            return
        self.apply("頭尾對齊拍子", edit.snap_to_beats, ids)

    def do_toggle_beat(self):
        """Alt+B: BPM alignment of the selected sound clips switched together - all to the opposite of the first one's."""
        clips = [c for c in self.timeline.selected_clips_primary_first() if edit.has_sound(c)]
        if not self.proj or not clips:
            self.statusBar().showMessage(tr("先在時間軸上選取有聲音的片段"), 3000)
            return
        on = not (clips[0].get("beat") or {}).get("on")
        ids = [c["id"] for c in clips]
        self.apply("啟用 BPM 對齊" if on else "關閉 BPM 對齊",
                   lambda level: [edit.set_beat(level, cid, on=on) for cid in ids])

    def do_open_beat_editor(self):
        """Alt+Shift+B: the 進階對齊編輯器 for the selected sound clip (the primary one when several)."""
        clips = [c for c in self.timeline.selected_clips_primary_first() if edit.has_sound(c)]
        if not self.proj or not clips:
            self.statusBar().showMessage(tr("先在時間軸上選取有聲音的片段"), 3000)
            return
        self.open_beat_editor(clips[0]["id"])

    def open_beat_editor(self, cid):
        win = getattr(self, "beat_editor", None)
        if win is not None and win.clip_id != cid:
            win.close()
            win = None
        if win is None:
            win = self.beat_editor = beat_dialog.BeatDialog(cid, self)
            win.destroyed.connect(lambda *_: setattr(self, "beat_editor", None))
            win.beatEdited.connect(self.on_beat_edited)
            win.pointEdited.connect(self.on_beat_point)
            self.timeline.peaksReady.connect(win.peaks_ready)
        if not win.show_clip(self.container(self.proj), self.timeline.peaks):
            win.close()
            return
        win.show()
        win.raise_()
        win.activateWindow()

    def audio_page_open(self):
        page = getattr(self, "audio_page", None)
        return page is not None and not page.isHidden()

    def set_audio_page(self, on):
        """Show the 聲音 page over the panels, with the editor's timeline in it; or put it all back."""
        if on == self.audio_page_open():
            return
        if on and self.retouch_open:
            self.set_retouch_page(False, 1)
        if self.page_tabs.currentIndex() != int(on):
            self.page_tabs.blockSignals(True)
            self.page_tabs.setCurrentIndex(int(on))
            self.page_tabs.blockSignals(False)
        if on:
            self.page_rules.leave_picture()
        tl = self.timeline
        self.layout_tabs.setVisible(not on and not self.retouch_open)    # (the editor's layouts: the 聲音 page has its own panels, in 視窗)
        self.layout_plus.setVisible(not on and not self.retouch_open)
        if on:
            if getattr(self, "audio_page", None) is None:
                self.audio_page = AudioPage(self)
                self.audio_page.panels.lockedChanged.connect(lambda _on: self._show_lock())
                self.audio_page.picture.set_locked(self.preview_lock.on)
            self._tl_sizes = self.tl_split.sizes()
            self.audio_page.timeline_slot.addWidget(tl)
            tl.audio_mode = True
            tl.show()
            self.audio_page.open()
        else:
            self.audio_page.close_page()
            self.tl_split.insertWidget(0, tl)
            self.tl_split.setStretchFactor(0, 1)
            self.tl_split.setSizes(self._tl_sizes)
            tl.audio_mode = False
            tl.show()
        tl._layout()
        tl.update()
        self.sync_picture_size()
        self._show_lock()                               # (the page's own lock)
        if self.proj is not None:
            self.rebuild()                              # (the page's meters need the mix made channel by channel)
            self.seek(self.pos)
        if not on:
            self.page_rules.sound_page_left()

    def on_volume_line(self, cid, vol):
        """The timeline's volume line was dragged: the clip's whole volume (or its keyframes)."""
        def set_vol(level):
            if curves.is_animated(vol):
                edit.set_keys(level, cid, "clip", "volume", vol["keys"])
            else:
                edit.set_param(level, cid, "clip", "volume", round(vol, 5))

        self.apply("調整音量", set_vol)

    def on_master(self, gain, final):
        """The meter's fader (and the 混音台's Master): heard at once, one undo step per drag; keyframes: the one at the playhead."""
        if self.proj is None:
            return
        lane, auto = MASTER_LANE, self.sound_auto
        if auto.done() if final else auto.feed({lane: gain}):
            return
        keyed = auto.keyed(lane)
        if final:
            if abs(gain - auto.value(lane)) > 1e-6:
                auto.set_values("主音量", {lane: gain}, merge=("master",))
        elif keyed:
            auto.hear_values({lane: gain})
        if not keyed and self.player.worker.mixer is not None:
            self.player.worker.mixer.master = gain

    def show_master(self, moved=False):
        """The meter's fader where the output's volume is (moved: only the playhead did)."""
        if self.proj is not None and not self.meter.fader.isSliderDown() and (not moved or self.sound_auto.keyed(MASTER_LANE)):
            self.meter.set_gain(self.sound_auto.shown(MASTER_LANE))

    def on_beat_edited(self, cid, fields):
        if "on" in fields:
            label = tr("啟用 BPM 對齊") if fields["on"] else tr("關閉 BPM 對齊")
        else:
            label = tr("調整 BPM") if "bpm" in fields else tr("BPM 細分") if "div" in fields else tr("調整起頭偏移")
        self.apply(label, lambda level: edit.set_beat(level, cid, **fields), merge=None if "on" in fields else ("beat", cid, tuple(fields)))

    def on_beat_point(self, cid, op, args):
        """The 進階對齊編輯器's change points (變速點 / 變拍點): op is add / move / set / remove."""
        fn, label = {"add": (edit.add_beat_point, tr("新增變速點")), "move": (edit.move_beat_point, tr("移動變速點")),
                     "set": (edit.set_beat_point, tr("改變速點")), "remove": (edit.remove_beat_point, tr("刪除變速點"))}[op]
        self.apply(label, lambda level: fn(level, cid, **args),
                   merge=("beatpt", cid, op, args["index"]) if op in ("move", "set") else None)

    # -- filters ----------------------------------------------------------------------------------

    def on_sound_fx_dropped(self, payload, cid):
        """A sound effect or preset from the 聲音效果預設 panel dropped on a clip with sound: added to its own effects (all the selected ones when
        it is one of them)."""
        try:
            entries = json.loads(payload)
        except ValueError:
            return
        ids = list(self.timeline.selected_ids) if cid in self.timeline.selected_ids else [cid]
        targets = [("clip", i) for i in ids if soundedit.sounding(edit.find(self.container(), i)[1])]
        if targets:
            self.apply("套用聲音效果預設", soundedit.add_presets, targets, entries)

    def use_sound_preset(self, path, track_id="", start_us=None):
        """A 聲音效果預設 of the Library: its effects added to the clip with sound it was dropped on (track_id, start_us), else to the
        selected ones."""
        level = self.container()
        hit = next((c for t in level["tracks"] if track_id and t["id"] == track_id for c in t["clips"]
                    if start_us is not None and c["start_us"] <= start_us < edit.end(c)), None)
        chosen = self.timeline.selected_clips_primary_first()
        clips = chosen if hit is None or any(c["id"] == hit["id"] for c in chosen) else [hit]
        targets = [("clip", c["id"]) for c in clips if soundedit.sounding(c)]
        if not targets:
            self.statusBar().showMessage(tr("先在時間軸選一個有聲音的片段"), 4000)
            return
        try:
            entries = userlib.load_sound_preset(path)
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(tr("讀不了這個預設：{why}").format(why=exc), 6000)
            return
        self.apply("套用聲音效果預設", soundedit.add_presets, targets, entries)
        self.panels.show("effects")

    def refresh_sound_presets(self, changed=False):
        """The lists of 聲音效果預設 read the Library again (changed: from here - the Library's own list as well)."""
        for page in (self.clip_sound, getattr(self, "audio_page", None)):
            if page is not None:
                page.library.refresh()
        if changed:
            self.ul_epoch += 1
            self.request_ul_sync(0)
