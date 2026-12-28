"""The main window's part for playing: the player's pictures shown, the play buttons, the timebase and the preview's size.
One of MainWindow's bases (main_window.py); it has no state of its own."""
import os
import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QComboBox

from ..i18n import tr
from . import escapekey, icons, popover
from .player import RATES
from .preview import FullscreenPreview
from .timebase import button_text, edit_timebase
from .timeline import time_text, timecode, US
from .window_common import OVERFLOW


class PlayWindow:
    # -- playback ---------------------------------------------------------------------------------
    def on_loaded(self, info):
        self.length = info["length"]
        if self.seek_when_loaded is not None:
            frame, self.seek_when_loaded = self.seek_when_loaded, None
            self.seek(frame)
        if self.audio_page_open():
            self.audio_page.refresh()                   # (it arrives after every change of what is shown)
        if not self.statusBar().currentMessage():        # (it arrives after every edit: never hide what an edit said)
            fine = tr("，時間線每秒 {fps:g} 格").format(fps=self.fps) if self.fps != self.proj["fps"] else ""
            self.statusBar().showMessage(tr("{width}×{height} {fps:g}fps{fine}，長度 {v}").format(width=info['width'], height=info['height'], fps=self.proj['fps'], fine=fine, v=timecode(self.length / self.fps * US, self.fps)), 3000)

    def on_frame(self, img, pos):
        if self.proj is None:                            # (one that was on its way as the project was closed)
            return
        if self.preview_lock.on:                         # (one that was on its way as the lock went on: not shown)
            self.after_frame(None, pos)
            return
        if self.player.worker.small is None:             # (one drawn for the 聲音 page's small view: not the editor's)
            self.preview.show_image(img)
            self.scopes.frame_shown()
        self.after_frame(img, pos)

    def on_skipped(self, pos):
        """The playhead is at pos and no picture was computed for it (預覽鎖定): all else goes on as with one."""
        self.after_frame(None, pos)

    def on_preview_lock(self, on):
        """預覽鎖定 went on or off: every view of the picture says so and keeps the one it has; the player computes
        none (off again: the frame at the playhead at once)."""
        for view in self.picture_views():
            view.set_locked(on)
        self.player.worker.set_locked(on)
        if getattr(self, "android_bar", None):
            self.android_bar.refresh()
        if getattr(self, "status", None):
            self.status.refresh()

    def toggle_preview_lock(self):
        """The button's way to 預覽鎖定 (Android's top bar)."""
        self.preview_lock.toggle()
        if getattr(self, "android_bar", None):            # (also when nothing changed: the button shows what is)
            self.android_bar.refresh()

    def picture_views(self):
        """What shows the preview picture, with a mark of its own while it is locked."""
        views = [self.preview]
        if self.fullscreen:
            views.append(self.fullscreen.canvas)
        if getattr(self, "audio_page", None) is not None:
            views.append(self.audio_page.picture)
        if self.export_panel is not None:
            views.append(self.export_panel)
        return views

    def on_texture(self, frame, pos):
        """A frame that stays in the GPU (sharedgl.py): the preview, and the fullscreen one, draw its texture; a picture is
        read back only for what shows one (the node editor's backdrop, the audio page's)."""
        if self.preview_lock.on:
            self.after_frame(None, pos)
            return
        self.preview.show_texture(frame)
        self.scopes.frame_shown()
        if self.fullscreen:                          # (read back and sent up again for it, a 1080p picture held every frame up ~12 ms)
            self.fullscreen.canvas.show_texture(frame)
        seen = (self.nodes.view.backdrop_visible and self.nodes.view.isVisible()) \
            or (self.audio_page_open() and self.audio_page.wants_picture())
        self.after_frame(self.preview.image() if seen else None, pos)

    def on_preview_failed(self, message):
        """The player's error, never modal. A method, not a lambda: a lambda ran on the player's thread and made the status bar's
        label there (Qt: "Cannot create children for a parent that is in a different thread")."""
        self.close_compile_progress()                      # (no picture is coming to close it)
        self.statusBar().showMessage(tr("預覽錯誤：{message}").format(message=message), 10000)

    def texture_failed(self, why):
        self.statusBar().showMessage(tr("預覽直接用 GPU 貼圖失敗，改用一般方式：{why}").format(why=why), 10000)
        self.seek(self.pos)                              # (the frame again, as a picture)

    def after_frame(self, img, pos):
        self.pos = pos
        self.sync.frame(pos)                         # (a recording takes the values of this frame)
        if self.sound_auto.tracks:
            self.sound_auto.sample()
        self.show_master(moved=True)
        if self.compile_dialog is not None and self.compile_seen:
            self.close_compile_progress()
        self.show_rack()
        if img is not None:
            self.nodes.view.set_backdrop(img)
        if self.fullscreen:
            if img is not None:
                self.fullscreen.canvas.show_image(img)
            self.fullscreen.set_position(pos, self.length, self.fps)
        self.timeline.set_position(pos, follow=self.playing or getattr(self, "follow", True), playing=self.playing)
        self.show_time()
        if self.subtitle_list.isVisible():
            self.subtitle_list.set_playhead(round(self.playhead_us()))
        if self.track_panel.isVisible():
            self.track_control.refresh()
        self.text_nodes.refresh()
        if self.page_rules.reading_layers():
            self.layers.set_time(round(self.playhead_us()))
        if self.audio_page_open():
            self.audio_page.after_frame(img)
        sel = self.timeline.selected
        if sel is not None:
            if not self.playing:
                stamp = self._props_stamp()
                if stamp is None or stamp != getattr(self, "_props_shown", None):   # (the frame of an edit just shown: its panels already are - a second
                    self.show_selection_props()                                      # time took ~150 ms with a node effect of a thousand nodes)
            elif not self.props_timer.isActive():     # (every frame cost playing its frame rate)
                self.props_timer.start()
            stale = getattr(self, "_key_panels_stale", ())
            if "curves" not in stale:                  # (a hidden one is filled, at this time, when it is shown: fill_key_panels)
                self.curves.set_time(sel, self.clip_time(sel["id"]))
            if "keysheet" not in stale:
                self.keysheet.set_time(sel, self.clip_time(sel["id"]))
            held = getattr(self, "_key_panels", None)
            if stale and held is not None and held[1] is not None and held[1]["id"] == sel["id"]:
                (c, _t, fps), was = held
                self._key_panels = ((c, self.clip_time(sel["id"]), fps), was)
        self.preview.set_scene(self.preview_view(), self.playhead_us(),
                               sel["id"] if sel else None, self.timeline.selected_ids)

    def on_state(self, playing):
        self.playing = playing
        if self.audio_page_open():
            self.audio_page.set_playing(playing)
        self.play_btn.setIcon(icons.icon("pause" if playing else "play"))
        if self.fullscreen:
            self.fullscreen.set_playing(playing)
        if playing:
            self.hear_timer.start()
        else:
            self.hear_timer.stop()
            self.nodes.hear_at(None)
        if not playing:
            self.sync.cut()                          # (a recording ends where playing did)
            self.sound_auto.cut()
        if not playing and self.props_timer.isActive():
            self.props_timer.stop()
            self._playing_props()                     # (where playing stopped)

    def _playing_props(self):
        if self.proj is not None and self.timeline.selected is not None:
            self.show_selection_props()
        if self.sync.holds.values:
            self.show_rack()

    def set_play_rate(self, rate):
        """播放速度 of the preview (remembered for the next time)."""
        self.player.worker.set_rate(rate)
        self.settings().setValue("play_rate", rate)
        if self.rate_box.currentData() != rate:
            self.rate_box.setCurrentIndex(max(0, self.rate_box.findData(rate)))

    def set_preview_volume(self, v):
        """預覽音量 (percent), remembered for the next time; the export never hears it."""
        self.player.worker.set_volume(v / 100)
        self.vol_lbl.setText(f"{v}%")
        self.settings().setValue("preview_volume", v)
        self._refresh_play_menu()

    def open_play_settings(self):
        """播放設定: the Popover under its button."""
        pop = popover.Popover(self.play_btn_menu, content=self.play_panel)
        pop.place(self.play_btn_menu, self.play_btn_menu.rect())
        pop.run(self.vol_slider)

    def _refresh_play_menu(self):
        """播放設定 button shows when it is not at its defaults."""
        odd = self.rate_box.currentData() != 1.0 or self.vol_slider.value() != 100
        self.play_btn_menu.setText(tr("播放設定") + (" •" if odd else ""))

    def set_keep_pitch(self, on):
        """保持音高 at other 播放速度 (remembered for the next time)."""
        self.player.worker.set_keep_pitch(on)
        self.settings().setValue("keep_pitch", bool(on))

    def toggle_play(self):
        """Space: play, or stop - where playback is, or (播放模式 回到開始處) back where it began."""
        if self.proj is None or (self.editing_static() and not self.player.worker.playing):
            return
        if self.record.busy():                     # (錄音: space stops it, or the count-in)
            self.record.toggle()
            return
        self.settle()                              # (what is being changed is an edit before playback starts or stops)
        w = self.player.worker
        if not w.playing:                          # (the player's own state: the UI's lags a moment)
            self.play_from = self.pos
            w.set_playing(True)
        elif self.play_mode.currentData() == "return" and getattr(self, "play_from", None) is not None:
            self.seek(self.play_from)
        else:
            w.set_playing(False)

    def _editing_shortcut_field(self):
        """Bare J / K / L must not steal letters from a text or number field."""
        if escapekey.typing() is not None:               # (a node's words too, inside the node editor's view)
            return True
        return isinstance(QApplication.focusWidget(), QComboBox)

    def pause_playback(self):
        if self.proj is not None:
            self.player.worker.set_playing(False)

    def cycle_play_rate(self, direction):
        if self.proj is None:
            return
        rate = float(self.rate_box.currentData() or 1.0)
        try:
            i = RATES.index(rate)
        except ValueError:
            i = min(range(len(RATES)), key=lambda n: abs(RATES[n] - rate))
        i = max(0, min(len(RATES) - 1, i + direction))
        self.set_play_rate(RATES[i])
        self.statusBar().showMessage(tr("播放速度：{rate}×").format(rate=RATES[i]), 2000)

    def play_mark_range(self):
        """播放入出點區段，並停留在區段內循環。"""
        if self.proj is None:
            return
        tl = self.timeline
        if tl.mark_in is None and tl.mark_out is None:
            self.statusBar().showMessage(tr("請先設定入點或出點"), 3000)
            return
        a = tl.mark_in or 0
        b = tl.mark_out if tl.mark_out is not None else max(a, self.length - 1)
        if b < a:
            b = a
        self.seek(a)
        self.marks_changed()
        self.player.worker.set_playing(True)

    def show_time(self):
        """The playhead's time as the timebase counts it (and, on a BPM one, in seconds too)."""
        us = self.pos / self.fps * US
        self.time_lbl.setText(time_text(us, self.fps, self.timebase))
        clock = timecode(us, self.fps) + "　" if self.timebase["kind"] == "bpm" else ""
        self.dur_lbl.setText(clock + tr("長度") + " " + timecode(self.length / self.fps * US, self.fps))

    def per_beat(self):
        """精度 on a BPM timebase: the editor's frames per beat."""
        return self.fps * 60 / self.timebase["bpm"]

    def show_edit_fps(self):
        """精度 as the timebase counts it: frames a second, or on a BPM one frames a beat
        (0: 跟專案, the project's frame rate)."""
        box, bpm = self.edit_fps_box, self.timebase["kind"] == "bpm"
        box.blockSignals(True)
        box.setSuffix(tr(" 格/拍") if bpm else tr(" 格/秒"))
        box.setRange(0, int(1000 * 60 / self.timebase["bpm"]) if bpm else 1000)
        own = self.proj is not None and self.fps != self.proj["fps"]
        box.setValue(round(self.per_beat() if bpm else self.fps) if own else 0)
        box.blockSignals(False)

    def on_edit_fps_box(self, v):
        if self.timebase["kind"] == "bpm":
            self.set_edit_fps(v * self.timebase["bpm"] / 60 if v else None)
        else:
            self.set_edit_fps(v or None)

    def set_timebase(self, tb, edited=True):
        """時基: how the ruler and the time readout count (timeline.timebase_of), for the open
        level (each timeline and compound has its own, level_key). Only shown, not an edit;
        saved with the view. On a BPM one 精度 counts frames a beat, and a new BPM keeps their
        number (the frames a second follow it)."""
        old, self.timebase = self.timebase, tb
        if self.tb_key is not None:
            self.timebases[self.tb_key] = tb
        if (edited and self.proj is not None and self.fps != self.proj["fps"] and old["kind"] == tb["kind"] == "bpm"
                and old["bpm"] != tb["bpm"]):
            self.set_edit_fps(min(1000, max(1, round(self.fps * 60 / old["bpm"])) * tb["bpm"] / 60))
        self.show_edit_fps()
        self.timeline.timebase = tb if tb["kind"] == "bpm" else None
        self.timeline.update()
        self.timebase_btn.setText(button_text(tb))
        if self.proj is not None:
            self.show_time()
            if edited:
                self.dirty = True
                self._update_title()

    def edit_timebase(self):
        if self.proj is None:
            return
        c = self.placed(self.timeline.selected)            # (a group's clip: its start on the timeline)
        edit_timebase(self.timebase_btn, self.timebase, self.playhead_us(),
                      c if c is not None and c.get("beat") else None, self.set_timebase)

    def set_edit_fps(self, rate):
        """時間線精度: the editor's frames per second (rate None: the project's). The playhead,
        time selection and saved positions are kept where they are in time. Not an edit and
        not part of the export, which uses the project's frame rate."""
        if not self.proj:
            return
        rate = float(rate or self.proj["fps"])
        if abs(rate - self.fps) < 1e-9:
            return
        k = rate / self.fps
        tl = self.timeline
        for v in self.tl_views.values():
            if isinstance(v.get("pos"), (int, float)):
                v["pos"] = round(v["pos"] * k)
        if tl.mark_in is not None:
            tl.mark_in = round(tl.mark_in * k)
        if tl.mark_out is not None:
            tl.mark_out = max(tl.mark_in or 0, round((tl.mark_out + 1) * k) - 1)
        if getattr(self, "play_from", None) is not None:
            self.play_from = round(self.play_from * k)
        pos = round(self.pos * k)
        self.fps = rate
        tl.edit_fps = rate if rate != self.proj["fps"] else None
        tl.fps = rate
        tl.px_per_s = min(tl.px_per_s, tl.max_zoom())
        self.player.worker.set_playing(False)
        self.pending_seek = pos
        self.rebuild()
        self.marks_changed()
        self.seek(pos)
        self.dirty = True
        self._update_title()

    def seek(self, frame, follow=True):
        if self.proj is not None:
            self.settle()                            # (at the time they were made)
            self.follow = follow
            if self.player.worker.playing:
                self.player.worker.set_playing(False)
            self.player.worker.request_seek(frame)

    def step(self, d):
        self.seek(self.pos + d)

    def toggle_guides(self):
        on = self.guides_btn.isChecked()
        self.preview.set_show_guides(on)
        self.settings().setValue("show_guides", "true" if on else "false")

    def toggle_overflow(self):
        on = self.overflow_btn.isChecked()
        self.player.worker.set_overflow(OVERFLOW if on or self.preview.view3d_on else 0.0)
        self.settings().setValue("show_outside", "true" if on else "false")

    def toggle_fullscreen(self):
        if self.fullscreen:
            self.fullscreen.close()
            return
        fs = FullscreenPreview(self if sys.platform == "android" or os.environ.get("KIASECUT_FULLSCREEN_COVER") else None)
        fs.canvas.W, fs.canvas.H = self.preview.W, self.preview.H
        fs.canvas.show_image(self.preview.image())
        fs.canvas.set_locked(self.preview_lock.on)
        fs.togglePlay.connect(self.toggle_play)
        fs.step.connect(self.step)
        fs.seekRequested.connect(self.seek)
        fs.canvas.renderWidth.connect(lambda w: self.set_render_width("full", w))
        fs.canvas.textureFailed.connect(self.texture_failed)
        fs.closed.connect(self._fullscreen_closed)
        fs.bar.clock = lambda frame, fps: time_text(frame / fps * US, fps, self.timebase)
        fs.set_position(self.pos, self.length, self.fps)
        fs.set_playing(self.playing)
        self.fullscreen = fs
        self.sync_picture_size()                     # (from the 聲音 page: whole pictures again)
        fs.present()
        if fs.isWindow() and fs.screen() == self.screen():
            self.setUpdatesEnabled(False)            # (all of it is covered; painted behind the fullscreen window, pictures came in bunches)

    def _fullscreen_closed(self):
        fs, self.fullscreen = self.fullscreen, None
        self.setUpdatesEnabled(True)
        self.set_render_width("full", 0)
        self.sync_picture_size()
        if fs is not None:
            # (closed from its own closeEvent, or from the double click on its canvas: dropping the last reference here deleted the window
            # - and the canvas - under the code that was still running in them, which ends the program on Android; deleted a turn later)
            QTimer.singleShot(0, lambda fs=fs: fs.deleteLater())

    def set_preview_quality(self, q):
        self.player.worker.set_quality(q)
        self.settings().setValue("preview_quality", q if q else 0)

    def set_render_width(self, who, w):
        """The preview (or the fullscreen one) shows frames w px wide: draw them that size."""
        self.render_w[who] = w
        if not hasattr(self, "player"):                  # (the preview reports its size while the window is still being built)
            return
        if not self._render_w_due:                       # (a layout being changed resizes the preview many times: only where it ends counts)
            self._render_w_due = True
            QTimer.singleShot(0, self._send_render_width)

    def _send_render_width(self):
        """Bigger at once; smaller only once it has stayed so a moment (panels shown again pass through small sizes on the way to
        their own: a frame a little too big looks right meanwhile, one drawn small and then big again costs two)."""
        self._render_w_due = False
        w = max(self.render_w.values(), default=0)
        if w <= 0:                                       # (nothing shows the picture - a panel filling the window over the preview: the
            return                                       #  size stays)
        if w >= self.player.worker.render_w - 8:
            self._render_shrink.stop()
            self.player.worker.set_render_width(w)
        else:
            self._render_shrink.start()

    def _send_smaller_width(self):
        w = max(self.render_w.values(), default=0)
        if w > 0:
            self.player.worker.set_render_width(w)

    def set_follow_play(self, on):
        self.timeline.follow_play = on
        self.statusBar().showMessage(tr("跟隨播放頭：開") if on else tr("跟隨播放頭：關"), 2000)
        if on and self.playing:
            self.timeline.set_position(self.timeline.pos, follow=True, playing=True)
