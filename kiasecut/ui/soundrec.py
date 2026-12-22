"""The window's side of the 自動化線 (soundauto.py, autolanes.py), and 邊播邊錄: while playing, a 推桿, 聲像, slider or knob of the
sound that is dragged becomes keyframes as it goes, thinned to few points when it is let go - one undo step.

What has keyframes already is always recorded; with 錄自動化 pressed (armed) what has none is too, from the first drag on.
A control tells every move to feed() and its release to done(): when one of them says True the recording has it, and the control
makes no edit of its own.
"""
import copy

from PySide6.QtCore import QObject, QTimer

from .. import curves, edit, soundauto
from ..i18n import N_
US = 1_000_000
HEAR_MS = 40                        # the preview is given a value being dragged this often at most
BACK_US = 100_000                   # the time heard going back this much: playback jumped, or went round its loop


class SoundAuto(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.armed = False
        self.tracks = {}            # lane -> [(time, value)] recorded so far
        self.values = {}            # lane -> where the control is now
        self.path = []              # the level the recording is on
        self.skip = False           # playback jumped: the rest of this drag is not recorded
        self.pending = None         # what the preview is to hear next
        self.timer = QTimer(self, singleShot=True, interval=HEAR_MS)
        self.timer.timeout.connect(self._hear_now)
        auto = win.timeline.auto
        auto.edited.connect(self.write)
        auto.live.connect(self.hear)
        auto.keyAsked.connect(self.toggle)

    # -- reading ------------------------------------------------------------------------------------
    def param(self, lane):
        return soundauto.get(self.win.proj, self.win.container(), lane)

    def keyed(self, lane):
        try:
            return curves.is_animated(self.param(lane))
        except edit.EditError:
            return False

    def time(self, lane):
        """The playhead in the lane's own time."""
        return int(self.win.clip_time(lane[1]) if lane[0] == "clip" else self.win.playhead_us())

    def value(self, lane):
        return curves.value(self.param(lane), self.time(lane))

    # -- edits --------------------------------------------------------------------------------------
    def write(self, label, items, merge=None):
        """Lanes' new values or keyframes, as one undo step."""
        def fn(root):
            for lane, param in items:
                soundauto.put(root, self.win.container(root), lane, param)
        self._drop()
        self.win.apply_root(label, fn, merge=merge)

    def set_values(self, label, values, merge=None):
        """{lane: value}: the plain value, or the point at the playhead of one with keyframes."""
        def fn(root):
            for lane, v in values.items():
                soundauto.set_value(root, self.win.container(root), lane, v, self.time(lane))
        self._drop()
        self.win.apply_root(label, fn, merge=merge)

    def toggle(self, lane):
        """The ◆ of a lane: a point at the playhead, or the one there away. A first one opens the lane on the 聲音 page."""
        first = not self.keyed(lane)
        t = self.time(lane)
        self.win.apply_root("聲音參數關鍵幀", lambda root: soundauto.toggle_key(root, self.win.container(root), lane, t))
        if first:
            self.opened(lane)

    def opened(self, lane):
        if self.win.audio_page_open() and self.keyed(lane):
            self.win.timeline.auto.show([lane])

    def marks_mutes(self, targets):
        """Whether 靜音 of any of these channels is a keyframe now: it has some, or 錄自動化 is on while playing."""
        return self.armed and self.win.playing or any(self.keyed((*t, "muted")) for t in targets if t[0] != "master")

    def set_muted(self, targets, on, label=None, merge=None):
        """靜音 of these channels: a point where it is heard now for the ones with keyframes (and, while recording, for all)."""
        items = []
        for target in targets:
            lane = (*target, "muted")
            if target[0] == "master":
                continue
            param = copy.deepcopy(self.param(lane))
            if curves.is_animated(param) or self.armed and self.win.playing:
                t = self.time(lane) if not self.win.playing else int(self.win.heard_us())
                if not curves.is_animated(param):
                    param = {"keys": [[0, bool(param), 0.0, 0.0, 0.0, 0.0]] if t > 0 else []}
                soundauto.add_point(param["keys"], t, bool(on))
                items.append((lane, param))
            else:
                items.append((lane, bool(on)))
        self.write(label or ("靜音" if on else "取消靜音"), items, merge)
        if self.armed:
            for lane, _p in items:
                self.opened(lane)

    # -- hearing what is dragged ------------------------------------------------------------------------
    def hear(self, items):
        """The preview plays lanes with these values without the project having them yet ([]: as the project is)."""
        self.pending = items
        if not self.timer.isActive():
            self._hear_now()
            self.timer.start()

    def hear_values(self, values):
        """{lane: value} at the playhead, as set_values would write them."""
        items = []
        for lane, v in values.items():
            param = copy.deepcopy(self.param(lane))
            if curves.is_animated(param):
                i = edit.key_at(param, self.time(lane))
                if i is None:
                    soundauto.add_point(param["keys"], self.time(lane), v)
                else:
                    param["keys"][i][1] = v
            else:
                param = v
            items.append((lane, param))
        self.hear(items)

    def _hear_now(self):
        items, self.pending = self.pending, None
        if items is None or self.win.proj is None:
            return
        clips = any(lane[0] == "clip" for lane, _p in items)          # (their effects are written into: a copy of its own)
        view = self.win.snapshot(shared=not clips, known=not clips)
        try:
            for lane, param in items:
                soundauto.put(view, view, lane, copy.deepcopy(param))
        except edit.EditError:
            return
        self.win.player.worker.set_view(view, self.win.cache_dir())
        self.timer.start()

    def _drop(self):
        self.pending = None

    # -- recording ----------------------------------------------------------------------------------------
    def shown(self, lane):
        """What the control of a lane shows: where it is held while it is recorded, else the value at the playhead."""
        return self.values[lane] if lane in self.tracks else self.value(lane)

    def _heard(self, lane):
        """The time of the sound heard now, in the lane's own time; None outside its clip."""
        t = self.win.heard_us()
        if lane[0] == "clip":
            level = self.win.container()
            t -= edit.abs_start(level, lane[1])
            if not 0 <= t <= edit.find(level, lane[1])[1]["duration_us"]:
                return None
        return int(max(0, t))

    def feed(self, values):
        """Controls held by the mouse are at {lane: value}. True: they are being recorded."""
        if self.skip:
            self.hear(list(values.items()))
            return True
        if not self.tracks:
            if not self.win.playing or self.win.proj is None or not any(self.armed or self.keyed(x) for x in values):
                return False
            self.path = list(self.win.path_ids)
            self.values = {}
        changed = any(self.values.get(lane) != v for lane, v in values.items())
        self.values.update(values)
        for lane in values:
            self.tracks.setdefault(lane, [])
        self.sample()
        if changed and self.tracks:
            self.hear(list(self.values.items()))
        return True

    def sample(self):
        """Playback has gone on: where the held controls are now."""
        if not self.win.held_down():                    # (let go without a word: a knob back where it was)
            self.skip = False
            self.finish()
            return
        for lane, got in list(self.tracks.items()):
            t = self._heard(lane)
            if t is None:
                continue
            if got and t < got[-1][0] - BACK_US or self.win.path_ids != self.path:
                self.finish()
                self.skip = True
                return
            if got and t <= got[-1][0]:
                got[-1] = (got[-1][0], self.values[lane])
            else:
                got.append((t, self.values[lane]))
        self.win.timeline.auto.set_recording(self.tracks)

    def cut(self):
        """Playback stopped, jumped or the project is about to change: the recording is over, though the control may be held on."""
        if self.finish():
            self.skip = self.win.held_down()

    def done(self):
        """The control was let go. True: what it did was recorded."""
        if self.skip:
            self.skip = False
            self.win.push_view()
            return True
        return self.finish()

    def finish(self):
        """The recording as one undo step. Whether there was one."""
        if not self.tracks:
            return False
        tracks, self.tracks, self.values = self.tracks, {}, {}
        self._drop()
        self.win.timeline.auto.set_recording({})
        path, step, items = self.path, US / max(self.win.fps, 1.0), []
        level = self.win.container()
        for lane, samples in tracks.items():
            sp = soundauto.spec(level, lane)
            if samples and sp is not None and path == self.win.path_ids:
                items.append((lane, soundauto.recorded(sp, self.param(lane), samples, step)))
        if items:
            self.write(N_("錄製自動化"), items)
            for lane, _p in items:
                self.opened(lane)
        else:
            self.win.push_view()
        return True

    def clear(self):
        """Another project."""
        self.tracks, self.values, self.skip = {}, {}, False
        self._drop()
        self.win.timeline.auto.set_recording({})
